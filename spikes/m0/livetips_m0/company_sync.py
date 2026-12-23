"""The Company playbook's copy on Windows (parity G4): the Mac's CompanyPlaybook.swift and CompanyPlaybookSync
(CompanyPlaybookSection.swift). The engine side (`company.py`) only searches the copy.

The playbook lives on the Pacenote server, one per team organization. This PC keeps a text copy per organization in
`<data>/company/<org>` (one .md per file or link), synced in the background and never during a call; the sync state is
`<data>/company/.sync/<org>.json` (outside the copy, so the engine never searches it). The server never opens a link and
sends nothing to an AI; Pacenote does not open a link either (a link is kept as its name and address).

    python -m livetips_m0.company_sync --api <server> --app-version <v>     stdin {op, session, ...}, stdout one JSON

ops:
  sync      every team organization of the account (GET /v1/me), the copies of the others removed; stops before any
            request while a call runs (call-active.json), so the next sync goes on. 304: nothing to do. 404/410: no
            playbook for this person, the copy goes. A network, plan (403) or server error keeps the copy.
  status    per team organization: files, unreadable files, when synced (no request but /v1/me)
Signing out removes `<data>/company` in the shell (company.rs).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import server_step as SS
from . import shell_access

OPS = ("sync", "status")
TEXT_TYPES = {"md", "markdown", "txt", "csv"}
LAST_DEFAULT = "last-default.json"


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def key(org: Optional[str]) -> str:
    """The folder key of the organization: its id with only ASCII letters, digits, "-" and "_"."""
    return "".join(c for c in (org or "") if c.isascii() and (c.isalnum() or c in "-_"))[:64]


def root(data) -> Path:
    return Path(data) / "company"


def folder(data, org: str) -> Path:
    return root(data) / key(org)


def manifest_path(data, org: str) -> Path:
    return root(data) / ".sync" / (key(org) + ".json")


def has_files(d) -> bool:
    """True when the copy holds at least one text copy (a sync keeps only the server items' files there)."""
    try:
        return any(not n.startswith(".") and n != "README.md" for n in os.listdir(d))
    except OSError:
        return False


def org_for(home_org: str, default_org: str) -> str:
    """CompanyPlaybook.org on Windows: where the project's calls go (its linked or own organization), else the one new
    calls went to when the account was last read (an offline start)."""
    o = home_org or default_org
    return o if key(o) else ""


def sidecar_block(data, org: str) -> Optional[dict]:
    """The call's `company_playbook` config; None when the organization has no copy here or its copy is empty."""
    if not key(org):
        return None
    d = folder(data, org)
    return {"dir": str(d), "org": key(org)} if has_files(d) else None


def last_default(data) -> str:
    try:
        return _s(json.loads((root(data) / ".sync" / LAST_DEFAULT).read_text(encoding="utf-8")).get("org"))
    except (OSError, ValueError, AttributeError):
        return ""


def _write(p: Path, text: str) -> bool:
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".{}.tmp".format(os.getpid()))
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, p)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- the server's list

def items(o: Any) -> Optional[List[dict]]:
    """The live items of GET /v1/orgs/{org}/playbook (tombstones are left out: what is not live is removed here)."""
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    out = []
    for i in o["items"]:
        if not isinstance(i, dict) or not isinstance(i.get("id"), str) or not key(i["id"]):
            continue
        v = i.get("version")
        if not isinstance(v, int) or isinstance(v, bool):
            continue
        if i.get("deleted") is True or i.get("tombstone") is True:
            continue
        out.append({"id": i["id"], "kind": _s(i.get("kind")) or "file", "name": _s(i.get("name")), "version": v,
                    "url": _s(i.get("url"))})
    return out


def file_name(i: dict) -> str:
    """The text copy's name: the item's name without its type, safe characters only, never hidden, with the id's start
    so two items of one name never share a file. The engine cites it as "Company playbook › <file>"."""
    stem = i["name"] if i["kind"] == "link" else os.path.splitext(i["name"])[0]
    stem = "".join(c if c.isalnum() or c in " -_" else "_" for c in stem).strip(" _-.")
    if not stem:
        stem = "link" if i["kind"] == "link" else "file"
    return stem[:80] + "-" + key(i["id"])[:8] + ".md"


def copy_text(i: dict, body: str) -> Optional[str]:
    """A title, then the readable text (the reader's first line with its state is dropped); a link is its name and
    address. None when there is no readable text (the item is counted, not searched)."""
    if i["kind"] == "link":
        return "# {}\n\nLink: {}\n".format(i["name"], i["url"])
    b = body
    if b.startswith("<!-- pacenote-read "):
        b = b.split("\n", 1)[1] if "\n" in b else ""
    b = b.strip()
    return "# {}\n\n{}\n".format(i["name"], b) if b else None


# ---------------------------------------------------------------- the copy on this PC

def manifest(data, org: str) -> Optional[dict]:
    try:
        m = json.loads(manifest_path(data, org).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict):
        return None
    its = {k: v for k, v in (m.get("items") or {}).items() if isinstance(v, dict)} if isinstance(m.get("items"), dict) else {}
    return {"etag": _s(m.get("etag")), "items": its, "synced": _s(m.get("synced"))}


def save(m: dict, data, org: str) -> bool:
    return _write(manifest_path(data, org), json.dumps(m, indent=2, sort_keys=True, ensure_ascii=False))


def counts(m: Optional[dict]) -> Tuple[int, int]:
    its = (m or {}).get("items") or {}
    return sum(1 for e in its.values() if e.get("file")), sum(1 for e in its.values() if not e.get("file"))


def remove(data, org: str) -> None:
    if not key(org):
        return
    shutil.rmtree(folder(data, org), ignore_errors=True)
    try:
        manifest_path(data, org).unlink()
    except OSError:
        pass


def prune(data, keep) -> None:
    """Removes the copies of organizations not in `keep` (left the organization, or signed out with `keep` empty)."""
    r, kept = root(data), {key(k) for k in keep}
    try:
        names = os.listdir(r)
    except OSError:
        return
    for n in names:
        if not n.startswith(".") and n not in kept:
            shutil.rmtree(r / n, ignore_errors=True)
    s = r / ".sync"
    try:
        names = os.listdir(s)
    except OSError:
        return
    for n in names:
        if n == LAST_DEFAULT and kept:
            continue
        if n.endswith(".json") and n[:-5] in kept:
            continue
        p = s / n
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else _unlink(p)


def _unlink(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def to_text(src: str, out: str) -> bool:
    """A downloaded file to its text in `out`; the download is deleted in any case (sheet/readers.extract)."""
    try:
        from .sheet import readers
        return readers.extract(src, out).get("ok") is True
    except Exception:       # a reader that cannot run is tried again next time
        _unlink(Path(src))
        return False


Get = Callable[[str, Optional[str]], Tuple[int, bytes, Dict[str, str]]]


def sync(org: str, data, get: Get, in_call: Callable[[], bool], text_of: Callable[[str, str], bool] = to_text,
         now: Optional[str] = None) -> str:
    """One sync of an organization's playbook: "unchanged", "updated", "removed", "failed" or "stopped_for_call"."""
    if not key(org):
        return "failed"
    if in_call():
        return "stopped_for_call"
    d = folder(data, org)
    had = manifest(data, org)
    m = had or {"etag": "", "items": {}, "synced": ""}
    base = "/v1/orgs/{}/playbook".format(org)
    ask = m["etag"] if had is not None and d.is_dir() and m["etag"] else None
    code, body, hdr = get(base, ask)
    if code == 304:
        return "unchanged"
    if code in (404, 410):
        remove(data, org)
        return "removed"
    live = items(SS.obj(body)) if code == 200 else None
    if live is None:
        return "failed"
    d.mkdir(parents=True, exist_ok=True)
    ids = {i["id"] for i in live}
    for iid in [k for k in m["items"] if k not in ids]:        # deleted on the server: the copy goes
        f = m["items"][iid].get("file")
        if f:
            _unlink(d / f)
        del m["items"][iid]
    m["etag"] = ""
    save(m, data, org)
    complete = True
    for i in live:
        name, old = file_name(i), m["items"].get(i["id"])
        if old and old.get("version") == i["version"] and (not old.get("file") or (d / old["file"]).exists()):
            continue
        if in_call():
            save(m, data, org)
            return "stopped_for_call"
        text = ""
        if i["kind"] != "link":
            c, raw, _h = get(base + "/" + i["id"], None)
            if c != 200:
                complete = False
                continue
            ext = os.path.splitext(i["name"])[1].lower().lstrip(".")
            if ext in TEXT_TYPES:
                text = raw.decode("utf-8", "replace")
            else:
                tmp = root(data) / ".sync" / ("tmp-" + uuid.uuid4().hex)
                try:
                    tmp.mkdir(parents=True, exist_ok=True)
                    src = tmp / (key(i["id"]) + ("." + key(ext) if ext else ""))
                    out = tmp / (key(i["id"]) + ".md")
                    src.write_bytes(raw)
                    read = text_of(str(src), str(out))
                    if read:
                        text = out.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    read = False
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)      # the download never stays, also when unread
                if not read:
                    complete = False
                    continue
        if old and old.get("file") and old["file"] != name:
            _unlink(d / old["file"])
        t = copy_text(i, text)
        if t is not None:
            if not _write(d / name, t):
                complete = False
                continue
            m["items"][i["id"]] = {"name": i["name"], "version": i["version"], "file": name}
        else:
            m["items"][i["id"]] = {"name": i["name"], "version": i["version"], "file": ""}
    named = {e.get("file") for e in m["items"].values()}
    for f in os.listdir(d):         # an older sync's leftover is never searched
        if f not in named:
            p = d / f
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else _unlink(p)
    if complete:
        m["etag"] = _s((hdr or {}).get("etag"))
    m["synced"] = now or _now()
    save(m, data, org)
    return "updated" if complete else "failed"


# ---------------------------------------------------------------- the step

def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def in_call(data) -> bool:
    from .evidence import app as EVA
    return EVA.call_active(Path(data) / "state" / "ai-state.json")


def teams(me: Any) -> Tuple[List[dict], str]:
    if not isinstance(me, dict):
        return [], ""
    out = []
    for g in me.get("organizations") or []:
        if isinstance(g, dict) and isinstance(g.get("id"), str) and _s(g.get("kind")) != "personal":
            out.append({"id": g["id"].lower(), "name": _s(g.get("name")), "role": _s(g.get("role"))})
    return out, _s(me.get("default_org_id")).lower()


def row(data, g: dict, outcome: str = "") -> dict:
    m = manifest(data, g["id"])
    files, unreadable = counts(m)
    return {"id": g["id"], "name": g["name"], "manage": g["role"] in ("owner", "admin"), "synced": (m or {}).get("synced") or "",
            "files": files, "unreadable": unreadable, "empty": m is not None and not m["items"], "outcome": outcome}


def step(api, req: dict, data: Optional[Path] = None) -> dict:
    data = Path(data or support())
    ts, default = teams(SS.get_json(api, "/v1/me"))
    _write(root(data) / ".sync" / LAST_DEFAULT, json.dumps({"org": default}))
    if req.get("op") == "status":
        return {"ok": True, "orgs": [row(data, g) for g in ts], "in_call": in_call(data)}
    prune(data, [g["id"] for g in ts])

    def get(path, etag):
        code, d = api.call("GET", path, headers={"If-None-Match": etag} if etag else None)
        return code, d, getattr(api, "last_headers", {}) or {}

    rows, stopped = [], False
    for g in ts:
        if stopped:
            rows.append(row(data, g))
            continue
        out = sync(g["id"], data, get, lambda: in_call(data))
        stopped = out == "stopped_for_call"
        rows.append(row(data, g, out))
    return {"ok": True, "orgs": rows, "in_call": stopped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.company_sync")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()
    except ValueError:
        req = {}
    if not isinstance(req, dict) or req.get("op") not in OPS:
        out = {"ok": False, "error": "unknown op"}
    else:
        out = SS.run_step(req, a.api, a.app_version, step)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
