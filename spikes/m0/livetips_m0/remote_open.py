"""Opening a colleague's call from the Pacenote server, on Windows (parity G8 and A20a; the Mac's RemoteOpen.swift).

A call page in the Team tab lists the call's files on the server (`GET /v1/objects`, metadata only: listing writes no
"who viewed" row). Opening one downloads it (`POST /v1/objects/{id}/download`, purpose `open`: the owner sees it in
"Who viewed my calls") into the workspace as `downloaded`, under `.open/<call>/<name>` with the call key
`open/<session>/<path>`. Closing the page wipes the keys of its session (`Workspace.wipe_call`); every open also wipes the
files of sessions that are no longer open, and `sweep` (the Team tab's start) wipes them all, so a crash with a page open
leaves nothing after the next start. Opened files carry a `prepared_at` older than the workspace's days, so nothing
keeps them for an upcoming call. Files are fetched into `workspace-open/<session>/` next to the workspace first and moved
in by `Workspace.add_downloaded`; a download cut off half way leaves nothing behind.

    python -m livetips_m0.remote_open --api <server> --app-version <v>
    stdin {op, session, args}; stdout one JSON answer. Ops: list {project, call}, open {session, project, call, ids},
    close {session}, sweep {}.

The access token stays in this process; the answer never carries a key, a token or a URL.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import call_sync as CS
from . import server_step as SS
from . import shell_access

OPS = ("list", "open", "close", "sweep")
PREFIX = "open/"
WORKSPACE = "workspace"
STAGING = "workspace-open"
OTHERS = ".open"
MAX_PAGES = 5
MAX_DAYS = 7.0
DOWN = ("offline", "server_error")


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def root_of(data: Path) -> Path:
    return Path(data) / WORKSPACE


def safe_id(s: Any) -> bool:
    """Letters, digits and dashes only: it goes into a request path or a folder name."""
    return isinstance(s, str) and 0 < len(s) <= 64 and all(c.isascii() and (c.isalnum() or c == "-") for c in s)


def list_path(project: str, call: str, cursor: Optional[str] = None) -> Optional[str]:
    if not (safe_id(project) and safe_id(call)):
        return None
    q = [("project_id", project), ("call_id", call), ("current_only", "true")]
    if cursor:
        q.append(("cursor", cursor))
    return "/v1/objects?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def item_name(it: dict) -> str:
    last = str(it.get("rel_path") or "").split("/")[-1]
    return last or str(it.get("kind") or "")


def page(o: Any):
    """One ObjectList page: (items, next cursor); None for a body that is not one. A row that is not current is left out."""
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    items = []
    for e in o["items"]:
        if not isinstance(e, dict) or not safe_id(e.get("object_id")) or e.get("current") is False:
            continue
        items.append({"object_id": e["object_id"], "kind": str(e.get("kind") or ""),
                      "rel_path": e.get("rel_path") if isinstance(e.get("rel_path"), str) else None,
                      "call_id": e.get("call_id") if isinstance(e.get("call_id"), str) else None})
    nxt = o.get("next_cursor")
    return items, (nxt if isinstance(nxt, str) and nxt else None)


def picks(items: List[dict], call: str) -> List[dict]:
    """What a page can open: a colleague's files go to `.open/<call>/<name>`, each path once (a case twin is one file)."""
    out, used = [], set()
    if not safe_id(call):
        return out
    for i, it in enumerate(items):
        if it.get("call_id") not in (None, call):
            continue
        n = "".join(c if (c.isalnum() or c in "-_. ") else "-" for c in item_name(it)).strip()
        if not n or n.startswith("."):
            n = f"{it.get('kind') or 'file'}-{it['object_id'][:8]}"
        rel = f"{OTHERS}/{call}/{n}"
        if rel.lower() in used:
            rel = f"{OTHERS}/{call}/{i}-{n}"
        if rel.lower() in used:
            continue
        used.add(rel.lower())
        out.append({"id": it["object_id"], "kind": it.get("kind") or "", "name": item_name(it), "file": f"f{i}", "rel": rel,
                    "media": it.get("kind") == "recording" or is_media(n)})
    return out


MEDIA = (".m4a", ".mp4", ".mp3", ".wav", ".webm", ".mov", ".aac", ".ogg")


def is_media(name: str) -> bool:
    return str(name).lower().endswith(MEDIA)


def server_items(api, project: str, call: str) -> dict:
    """The call's objects: {"items"}, {"down": True} or an error. A server that answers 5xx is down for the page as
    much as one that does not answer."""
    out: List[dict] = []
    cursor = None
    for _ in range(MAX_PAGES):
        path = list_path(project, call, cursor)
        if path is None:
            return {"ok": False, "error": "bad_id"}
        try:
            code, body = api.call("GET", path)
        except CS.Offline:
            return {"ok": True, "down": True}
        if code >= 500:
            return {"ok": True, "down": True}
        try:
            p = page(json.loads(body or b"{}")) if 200 <= code < 300 else None
        except ValueError:
            p = None
        if p is None:
            return {"ok": False, "error": f"http_{code}", "code": code}
        out += p[0]
        cursor = p[1]
        if not cursor:
            break
    return {"ok": True, "items": out}


def listing(api, project: str, call: str) -> dict:
    r = server_items(api, project, call)
    if not r.get("ok") or r.get("down"):
        return {**r, "files": []}
    return {"ok": True, "down": False, "files": [{k: v for k, v in x.items() if k != "file"} for x in picks(r["items"], call)]}


# ---------------------------------------------------------------- the workspace

def _session_of(call: Any) -> Optional[str]:
    if not isinstance(call, str) or not call.startswith(PREFIX):
        return None
    return call[len(PREFIX):].split("/", 1)[0]


def staging(data: Path, session: str) -> Path:
    return Path(data) / STAGING / session


def remove_staging(data: Path, keep: List[str]) -> None:
    d = Path(data) / STAGING
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        if n not in keep:
            shutil.rmtree(d / n, ignore_errors=True)


def wipe_sessions(data: Path, want: Callable[[str], bool]) -> List[str]:
    """Wipe the files of the open sessions `want` names; a file the person changed meanwhile turns pending and stays."""
    root = root_of(data)
    if not (root / "manifest.json").exists():
        return []
    from .sx3.workspace import Workspace
    ws = Workspace(str(root), workspace_max_days=MAX_DAYS)
    calls = sorted({e.get("call") for e in ws.entries().values()
                    if isinstance(e, dict) and _session_of(e.get("call")) is not None and want(_session_of(e.get("call")))})
    gone: List[str] = []
    for c in calls:
        for k, v in ws.wipe_call(c).items():
            if k == "wiped" and isinstance(v, list):
                gone += [str(x) for x in v]
    return gone


def close(data: Path, session: str) -> dict:
    if not safe_id(session):
        return {"ok": False, "error": "bad_session"}
    shutil.rmtree(staging(data, session), ignore_errors=True)
    return {"ok": True, "wiped": wipe_sessions(data, lambda s: s == session)}


def sweep(data: Path) -> dict:
    remove_staging(data, [])
    return {"ok": True, "wiped": wipe_sessions(data, lambda s: True)}


Fetch = Callable[[List[dict], Path], Optional[List[dict]]]


def core_fetch(api, api_url: str) -> Fetch:
    """The real fetch: the core downloads and opens each object (engine-T5) with purpose `open`."""
    def fetch(items: List[dict], st: Path) -> Optional[List[dict]]:
        from .sx3 import api as A
        from .sx3.transfer import RetryPolicy, Transfer

        class Mem:
            def __init__(self):
                self.d: Dict[str, dict] = {}

            def get(self, k):
                return self.d.get(k)

            def update(self, k, **f):
                self.d.setdefault(k, {}).update(f)
        sapi = A.SX3Api(api_url, A.UrllibTransport(), api.token, user_agent="Pacenote-open")
        tr = Transfer(sapi, Mem(), retry=RetryPolicy(attempts=2, base_delay=0.5, max_delay=2.0))
        got = []
        for it in items:
            o = tr.download(it["id"], st, it["file"], purpose="open")
            got.append({"id": it["id"], "ok": o.state == "downloaded", "reason": o.reason})
        return got
    return fetch


def open_files(data: Path, session: str, project: str, call: str, ids: List[str], items: List[dict], fetch: Fetch) -> dict:
    """Download the picks with `ids` and move them into the workspace for `session`. Nothing half opened stays."""
    if not (safe_id(session) and safe_id(project) and safe_id(call)):
        return {"ok": False, "error": "bad_id"}
    want = [p for p in picks(items, call) if p["id"] in set(ids)]
    remove_staging(data, [session])
    wipe_sessions(data, lambda s: s != session)                 # the files of pages no longer open
    if not want:
        return {"ok": True, "files": {}, "failed": {}}
    st = staging(data, session)
    shutil.rmtree(st, ignore_errors=True)
    st.mkdir(parents=True, exist_ok=True)
    try:
        got = fetch(want, st)
        if got is None:
            return {"ok": False, "error": "fetch"}
        if any((g.get("reason") or "") in DOWN for g in got):
            close(data, session)                                    # nothing half opened, nothing stale
            return {"ok": True, "down": True, "files": {}, "failed": {}}
        failed = {g["id"]: g.get("reason") or "failed" for g in got if not g.get("ok")}
        ok = {g["id"] for g in got if g.get("ok")}
        from .sx3.workspace import Workspace
        root = root_of(data)
        root.mkdir(parents=True, exist_ok=True)
        ws = Workspace(str(root), workspace_max_days=MAX_DAYS)
        ents = ws.entries()
        old = time.time() - (MAX_DAYS + 1) * 86400
        files: Dict[str, str] = {}
        for p in want:
            if p["id"] not in ok:
                continue
            cur = ents.get(p["rel"])
            if isinstance(cur, dict) and cur.get("state") in ("pending", "confirmed"):
                files[p["id"]] = str(root / p["rel"])                # the person's own newer copy is shown as it is
                continue
            try:
                done = ws.add_downloaded(p["rel"], str(st / p["file"]), "", p["id"], call=PREFIX + session + "/" + p["rel"], now=old)
            except (ValueError, OSError):
                done = False
            if done:
                files[p["id"]] = str(root / p["rel"])
            else:
                failed[p["id"]] = "not_opened"
        if not files and failed:
            return {"ok": False, "error": next(iter(failed.values())), "failed": failed}
        return {"ok": True, "down": False, "files": files, "failed": failed}
    finally:
        shutil.rmtree(st, ignore_errors=True)


def step(api, req: dict, api_url: str, data: Optional[Path] = None, fetch: Optional[Fetch] = None) -> dict:
    data = data or support()
    a = req.get("args") if isinstance(req.get("args"), dict) else {}
    op = req.get("op")
    if op == "list":
        return listing(api, str(a.get("project") or ""), str(a.get("call") or ""))
    if op == "open":
        project, call = str(a.get("project") or ""), str(a.get("call") or "")
        r = server_items(api, project, call)
        if not r.get("ok"):
            return r
        if r.get("down"):
            if safe_id(a.get("session")):
                close(data, str(a["session"]))
            return {"ok": True, "down": True, "files": {}, "failed": {}}
        items = r["items"]
        ids = [str(x) for x in a.get("ids") or [] if isinstance(x, str)]
        return open_files(data, str(a.get("session") or ""), project, call, ids, items, fetch or core_fetch(api, api_url))
    if op == "close":
        return close(data, str(a.get("session") or ""))
    if op == "sweep":
        return sweep(data)
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.remote_open")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()       # the shell keeps stdin open for the access token (session.rs)
    except ValueError:
        req = {}
    if not isinstance(req, dict) or req.get("op") not in OPS:
        out = {"ok": False, "error": "unknown op"}
    elif req.get("op") in ("close", "sweep"):                  # local only: no session needed
        out = step(None, req, a.api)
    else:
        out = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r, a.api))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
