"""The own calls of a project kept on the Pacenote server alone that are no longer on this PC (parity G8, M2 on
Windows; the Mac's CallsStore over the workspace and RemoteOpen.openOwn).

After a verified upload the call's files leave this PC (`workspace_m2.wipe_confirmed`) and the call stays in the list
through the index `state/m2-calls.json`. The index is a cache: `rebuild` reads the project's objects on the server
(`GET /v1/objects`, metadata only) and adds every call whose transcript is there, so a lost or broken index never
drops a call from the list for good. `open` downloads the call's text files (transcript, notes, the call's JSON)
into the workspace as `downloaded`, through `remote_open` (purpose `open`, `.open/<call>/<name>`): the call page,
the notes and the follow-up read them there, and the next start's sweep removes them again.

    python -m livetips_m0.m2_calls --api <server> --app-version <v>
    stdin {op, args}; stdout one JSON answer. Ops: rebuild {slug}, open {slug, id, session}.

The access token stays in this process; the answer never carries a key, a token or a URL. A failure names its
`stage` (context, list, index, call_list, pick, fetch, open) and only codes and counts, for the shell's log (QA of
7736983c: both ops failed on the live server with nothing logged).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import call_sync as CS
from . import remote_open as RO
from . import server_step as SS
from . import shell_access
from . import workspace_m2 as W

OPS = ("rebuild", "open")
MAX_PAGES = 40
TEXT = (".md", ".json")


def support() -> Path:
    return RO.support()


def project_path(project: str, cursor: Optional[str] = None) -> Optional[str]:
    """All current objects of one project (the call list's rebuild), page by page."""
    if not RO.safe_id(project):
        return None
    q = [("project_id", project), ("current_only", "true")] + ([("cursor", cursor)] if cursor else [])
    return "/v1/objects?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def server_objects(api, project: str) -> dict:
    out: List[dict] = []
    cursor, whole = None, False
    for _ in range(MAX_PAGES):
        path = project_path(project, cursor)
        if path is None:
            return {"ok": False, "error": "bad_id"}
        try:
            code, body = api.call("GET", path)
        except CS.Offline:
            return {"ok": True, "down": True}
        if code >= 500:
            return {"ok": True, "down": True}
        try:
            p = RO.page(json.loads(body or b"{}")) if 200 <= code < 300 else None
        except ValueError:
            p = None
        if p is None:
            return {"ok": False, "error": f"http_{code}", "code": code}
        out += p[0]
        cursor = p[1]
        if not cursor:
            whole = True
            break
    return {"ok": True, "items": out, "whole": whole}


def transcript_rows(items: List[dict]) -> Dict[str, dict]:
    """{project path: {id, call}} of the transcripts among the objects: a call's `live/.../<stem>.md`."""
    out: Dict[str, dict] = {}
    for it in items:
        rel, call = it.get("rel_path"), it.get("call_id")
        if not (isinstance(rel, str) and rel.startswith("live/") and RO.safe_id(call)):
            continue
        parts = rel.split("/")
        if any(x in ("", ".", "..") or x.startswith(".") for x in parts):
            continue
        if W.is_transcript(parts[-1]):
            out[rel] = {"id": parts[-1], "call": call}
    return out


def merge(data: Path, slug: str, found: Dict[str, dict]) -> dict:
    """Add the server's calls to the index: a call not on this PC is `removed`, one already known gets its server
    call id. Rows of other projects and the titles kept are left as they are."""
    doc = W.read_index(data)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pid = W.project_id(_project(data, slug) or {"slug": slug})
    added = 0
    for rel, f in found.items():
        key = pid + "/" + rel                       # the index is keyed by the path in the workspace, the server by the project's
        row = doc["calls"].get(key)
        here = (W.ws_root(data) / key).is_file()
        if row is None:
            doc["calls"][key] = {"slug": slug, "id": f["id"], "title": "", "date": f["id"][:10] if f["id"][:10].count("-") == 2 else "",
                                 "removed": None if here else now, "call": f["call"]}
            added += 1
        elif row.get("slug") == slug and row.get("call") != f["call"]:
            row["call"] = f["call"]
    W.write_index(data, doc)
    return {"added": added}


def prune(data: Path, slug: str, items: List[dict], found: Dict[str, dict], since: str) -> int:
    """Rows of calls the server no longer has (deleted here, on the phone or on another PC) leave the list. Only on a
    whole listing, only a call whose files had left this PC before the listing began, and never one that still has
    any object there."""
    doc = W.read_index(data)
    ids, live = {f["id"] for f in found.values()}, {it.get("call_id") for it in items}
    gone = [k for k, r in doc["calls"].items() if r.get("slug") == slug and isinstance(r.get("removed"), str)
            and r["removed"] and r["removed"] < since and r.get("id") not in ids and not (r.get("call") and r["call"] in live)]
    if gone:
        for k in gone:
            doc["calls"].pop(k)
        W.write_index(data, doc)
    return len(gone)


def _project(data: Path, slug: str) -> Optional[dict]:
    from . import projects
    return projects.Registry(data).by_slug(slug)


def server_project(api, data: Path, slug: str) -> str:
    from . import sx3_drive
    return sx3_drive.context(api, data, slug)[3]


def _at(stage: str, r: dict) -> dict:
    return r if r.get("ok") and not r.get("down") else {**r, "stage": stage}


def _project_id(api, data: Path, slug: str):
    """The server's project id, or the failure (stage `context`): GET /v1/me, then this PC's project ids."""
    try:
        sid = server_project(api, data, slug)
    except SS.StepError as e:
        return None, {"ok": False, "error": e.text, "code": e.code, "stage": "context"}
    except CS.ServerError as e:
        return None, {"ok": False, "error": "server", "code": getattr(e, "code", None), "stage": "context"}
    if not RO.safe_id(sid):
        return None, {"ok": False, "error": "no_project_id", "stage": "context"}
    return sid, None


def rebuild(api, data: Path, slug: str) -> dict:
    if _project(data, slug) is None:
        return {"ok": False, "error": "unknown_project", "stage": "context"}
    sid, bad = _project_id(api, data, slug)
    if bad:
        return bad
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    r = _at("list", server_objects(api, sid))
    if not r.get("ok") or r.get("down"):
        return r
    rows = transcript_rows(r["items"])
    try:
        # a project that left M2 lists its calls from its own folder: only what is gone leaves its rows here
        m = merge(data, slug, rows) if W.is_m2(_project(data, slug) or {}) else {"added": 0}
        m["gone"] = prune(data, slug, r["items"], rows, since) if r.get("whole") else 0
    except OSError:
        return {"ok": False, "error": "index_write", "stage": "index"}
    return {"ok": True, "down": False, "objects": len(r["items"]), "transcripts": len(rows), **m}


def row_of(data: Path, slug: str, md_id: str) -> Optional[dict]:
    for rel, row in W.read_index(data)["calls"].items():
        if row.get("slug") == slug and row.get("id") == md_id:
            return {**row, "key": rel}
    return None


def open_call(api, data: Path, slug: str, md_id: str, session: str, fetch: Optional[RO.Fetch] = None, api_url: str = "") -> dict:
    """Bring the text of one own call back from the server; {ok, path} names the transcript on this PC."""
    if not (W.is_transcript(md_id) and "/" not in md_id and "\\" not in md_id) or not RO.safe_id(session):
        return {"ok": False, "error": "bad_id", "stage": "open"}
    if _project(data, slug) is None:
        return {"ok": False, "error": "unknown_project", "stage": "context"}
    project, bad = _project_id(api, data, slug)
    if bad:
        return bad
    row = row_of(data, slug, md_id)
    if row is None or not RO.safe_id(row.get("call")):
        r = rebuild(api, data, slug)
        if not r.get("ok") or r.get("down"):
            return r
        row = row_of(data, slug, md_id)
    if row is None or not RO.safe_id(row.get("call")):
        return {"ok": False, "error": "not_on_server", "stage": "index", "row": row is not None}
    r = _at("call_list", RO.server_items(api, project, row["call"]))
    if not r.get("ok") or r.get("down"):
        return r
    items = r["items"]
    picks = RO.picks(items, row["call"])
    ids = [p["id"] for p in picks if not p["media"] and p["name"].lower().endswith(TEXT)]
    if not any(p["name"] == md_id for p in picks if p["id"] in ids):
        # counts only: how many objects the call has, how many could be opened, how many are its text files
        return {"ok": False, "error": "not_on_server", "stage": "pick", "objects": len(items), "picks": len(picks),
                "text": len(ids), "named": sum(1 for it in items if it.get("rel_path"))}
    out = RO.open_files(data, session, project, row["call"], ids, items, fetch or RO.core_fetch(api, api_url))
    if not out.get("ok") or out.get("down"):
        return {**out, "stage": "fetch", "reasons": sorted({str(v) for v in (out.get("failed") or {}).values()})}
    name_of = {p["id"]: p["name"] for p in picks}
    path = next((f for i, f in out["files"].items() if name_of.get(i) == md_id), None)
    if path is None:
        return {"ok": False, "error": "not_opened", "stage": "fetch",
                "reasons": sorted({str(v) for v in (out.get("failed") or {}).values()})}
    _title_from(data, row["key"], Path(path))
    return {"ok": True, "down": False, "path": path}


def _title_from(data: Path, key: str, md: Path) -> None:
    """QA live (0.36.1): a row the rebuild added has no title, so the list showed one made from the file name ("m2
    call 1"); the call's real title is in its transcript's first line, read once it is opened. Never fatal."""
    try:
        doc = W.read_index(data)
        row = doc["calls"].get(key)
        title = W._title(md)
        if row is None:
            return
        notes = W._has_notes(md)                                      # the opened copy holds the notes when there are any
        if (not row.get("title") and title) or row.get("notes") is not notes:
            row["title"] = row.get("title") or title
            row["notes"] = notes
            W.write_index(data, doc)
    except OSError:
        pass


def step(api, req: dict, api_url: str, data: Optional[Path] = None, fetch: Optional[RO.Fetch] = None) -> dict:
    data = data or support()
    a: Dict[str, Any] = SS.fields(req)
    slug = str(a.get("slug") or "")
    if req.get("op") == "rebuild":
        return rebuild(api, data, slug)
    if req.get("op") == "open":
        return open_call(api, data, slug, str(a.get("id") or ""), SS.page_of(a), fetch, api_url)
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.m2_calls")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()       # the shell keeps stdin open for the access token (session.rs)
    except ValueError:
        req = {}
    if not isinstance(req, dict) or req.get("op") not in OPS:
        out = {"ok": False, "error": "unknown op"}
    else:
        out = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r, a.api))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
