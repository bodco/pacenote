"""The Notion step of Delete call (W15, parity C11; PB-6 spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Notion),
the Mac's CallDelete.notionKind, CallDeleteNotion.journalIDs and CallDeleteNotion.run, same rules:

- the call's page is remembered after its write (`remember`, the `wrapup_notion` result line: url, page_id, created) in
  `<stem>.notion-page.json`; a later write that found the same page (created false) keeps an earlier true
  (CallDelete.keepCreated);
- own page: Pacenote created it and its id is the url's; it goes to Notion's trash (GET, then PATCH in_trash);
- section: Pacenote appended to the PM's page and its `.notion-blocks.json` is of the same page: the page itself is never
  written, only Pacenote's recorded blocks (ids, footer) are deleted and its transcript sub-pages trashed, each only
  while Notion says it still sits on that page. `legacy` ids are never touched;
- anything else is unconfirmed: nothing is sent (owner decision D4: Open in Notion only);
- a 404 is never already gone (an integration that lost access gets 404 too): it is `no_access`.
After a deleted or already gone page the record's link is cleared, so the call page shows no Notion line.

  python -m livetips_m0.call_delete_notion remember --md <transcript> --result '<wrapup_notion json line>'
  python -m livetips_m0.call_delete_notion plan --md <transcript>
  python -m livetips_m0.call_delete_notion delete --md <transcript>      (NOTION_TOKEN in the environment)
Prints one JSON line: plan {ok, exists, kind, url}; delete {ok, state: deleted|already_gone|failed, error}.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import call_language, call_layout

NOTION = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"           # wrapup_notion.NOTION_VERSION
OWN, SECTION, UNCONFIRMED = "own_page", "section", "unconfirmed"
NO_ACCESS = "no_access"                 # the page is not found or not shared with the integration (callEdit.err.noAccess)
NOT_CONNECTED = "Notion is not connected"
NO_IDS = "no Notion ids recorded for this call"
NOT_ON_PAGE = "not on the call's Notion page any more"
BAD_ANSWER = "unexpected answer from Notion"
_ID = re.compile(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")


def notion_id(ref) -> str:
    """The 32 hex characters of a Notion id or url, lower case, or ""; the last id in the text wins."""
    m = _ID.findall(ref or "") if isinstance(ref, str) else []
    return m[-1].replace("-", "").lower() if m else ""


def record_path(md) -> Path:
    return call_layout.sidecar_of(call_language._named_to_md(md), ".notion-page.json")


def blocks_path(md) -> Path:
    return call_layout.sidecar_of(call_language._named_to_md(md), ".notion-blocks.json")


def _read(p: Path):
    try:
        d = json.loads(p.read_text("utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8", newline="")
    os.replace(tmp, p)


def remember(md, result: dict) -> dict | None:
    """The page of a successful write (CallDelete.notionCapture), kept with CallDelete.keepCreated; None otherwise."""
    url = result.get("url") if isinstance(result, dict) and result.get("ok") is True else None
    if not isinstance(url, str) or not url:
        return None
    page = notion_id(result.get("page_id") or "")
    created = result.get("created") if isinstance(result.get("created"), bool) else None
    old = _read(record_path(md)) or {}
    if created is False and old.get("created") is True and page and notion_id(old.get("page_id") or "") == page:
        created = True
    d = {"url": url, "page_id": page, "created": created}
    _write(record_path(md), d)
    return d


def kind(rec, blocks) -> str:
    """CallDelete.notionKind over the page record and the blocks record."""
    if not isinstance(rec, dict):
        return UNCONFIRMED
    page = notion_id(rec.get("url") or "")
    if not page or notion_id(rec.get("page_id") or "") != page or not isinstance(rec.get("created"), bool):
        return UNCONFIRMED
    if rec["created"]:
        return OWN
    return SECTION if isinstance(blocks, dict) and notion_id(blocks.get("page_id") or "") == page else UNCONFIRMED


def journal(rec, blocks) -> dict:
    """CallDeleteNotion.journalIDs: the page, its kind, and for a section only the blocks and sub-pages of that page."""
    page = notion_id((rec or {}).get("url") or "")
    k = kind(rec, blocks)
    out = {"page": page, "kind": k, "blocks": [], "subpages": []}
    if k != SECTION:
        return out

    def ids(key):
        got = []
        for v in blocks.get(key) or []:
            i = notion_id(v) if isinstance(v, str) else ""
            if i and i != page and i not in got:
                got.append(i)
        return got
    out["blocks"] = [i for i in dict.fromkeys(ids("ids") + ids("footer"))]
    out["subpages"] = ids("transcript_pages")
    return out


def _failure(r) -> dict:
    if r[0] == "http":
        return {"state": "failed", "error": NO_ACCESS if r[1] == 404 else (r[2] or f"HTTP {r[1]}")}
    if r[0] == "transport":
        return {"state": "failed", "error": r[1] or BAD_ANSWER}
    return {"state": "failed", "error": BAD_ANSWER}


def _item(send, get: str, write: tuple, parent: str | None) -> dict:
    r = send("GET", get, None)
    if r[0] != "ok":
        return _failure(r)
    o = r[1] if isinstance(r[1], dict) else {}
    if not o.get("id"):
        return {"state": "failed", "error": BAD_ANSWER}
    if o.get("in_trash") is True or o.get("archived") is True:
        return {"state": "already_gone"}
    if parent is not None and notion_id(((o.get("parent") or {}).get("page_id")) or "") != parent:
        return {"state": "failed", "error": NOT_ON_PAGE}
    w = send(*write)
    return {"state": "deleted"} if w[0] == "ok" else _failure(w)


def run(ids: dict, send) -> dict:
    """CallDeleteNotion.run over `send(method, path, body)` -> ("ok", body) | ("http", code, msg) | ("transport", msg).
    Every object runs even after a failure; the first failure is the answer (Retry runs the list again)."""
    k, page = ids.get("kind"), ids.get("page") or ""
    if k not in (OWN, SECTION):
        return {"state": "failed", "error": "not confirmed as this call's page"}
    if len(page) != 32:
        return {"state": "failed", "error": NO_IDS}
    if k == OWN:
        return _item(send, f"/pages/{page}", ("PATCH", f"/pages/{page}", {"in_trash": True}), None)
    todo = [(i, True) for i in ids.get("blocks") or []] + [(i, False) for i in ids.get("subpages") or []]
    if not todo:
        return {"state": "failed", "error": NO_IDS}
    results = []
    for raw, is_block in todo:
        i = notion_id(raw)
        if not i or i == page:              # a section never writes the PM's page
            results.append({"state": "failed", "error": NO_IDS if not i else NOT_ON_PAGE})
            continue
        results.append(_item(send, f"/blocks/{i}", ("DELETE", f"/blocks/{i}", None), page) if is_block
                       else _item(send, f"/pages/{i}", ("PATCH", f"/pages/{i}", {"in_trash": True}), page))
    failed = next((r for r in results if r["state"] == "failed"), None)
    if failed:
        return failed
    return {"state": "deleted"} if any(r["state"] == "deleted" for r in results) else {"state": "already_gone"}


def plan(md) -> dict:
    rec = _read(record_path(md))
    if not rec or not rec.get("url"):
        return {"exists": False, "kind": None, "url": None}
    return {"exists": True, "kind": kind(rec, _read(blocks_path(md))), "url": rec["url"]}


def delete(md, send) -> dict:
    rec = _read(record_path(md))
    if not rec or not rec.get("url"):
        return {"state": "already_gone"}
    out = run(journal(rec, _read(blocks_path(md))), send)
    if out["state"] in ("deleted", "already_gone"):
        rec.update({"url": "", "cleared": True})   # the ids stay, the call page shows no Notion line
        _write(record_path(md), rec)
    return out


def live_send(token: str, timeout: float = 30.0):
    def send(method: str, path: str, body):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(NOTION + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                t = r.read()
                return ("ok", json.loads(t) if t else {})
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8", "replace")).get("message") or ""
            except (ValueError, AttributeError, OSError):
                msg = ""
            return ("http", e.code, str(msg)[:200])
        except (urllib.error.URLError, OSError, ValueError) as e:
            return ("transport", str(getattr(e, "reason", e))[:200])
    return send


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["remember", "plan", "delete"])
    ap.add_argument("--md", required=True)
    ap.add_argument("--result", default="")
    a = ap.parse_args(argv)
    try:
        if a.op == "remember":
            out = {"ok": True, "page": remember(a.md, json.loads(a.result or "{}"))}
        elif a.op == "plan":
            out = {"ok": True, **plan(a.md)}
        else:
            tok = os.environ.get("NOTION_TOKEN", "")
            out = delete(a.md, live_send(tok)) if tok else {"state": "failed", "error": NOT_CONNECTED}
            out["ok"] = out["state"] != "failed"
    except Exception as e:  # noqa: BLE001 (one line the shell can show)
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
