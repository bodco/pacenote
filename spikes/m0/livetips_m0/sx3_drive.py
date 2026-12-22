"""Where a project is kept, on Windows (parity G8, G9): one SX3 op per run, the Mac's SX3Service in the core.

The Mac keeps one `sx3.worker` process for its whole run and answers its `need_token` and `mode` events from Swift. The
Windows shell stays thin: it runs this module for one op; the module runs the same `sx3.worker.Worker` in this process
and plays the app's part itself.

    python -m livetips_m0.sx3_drive --api <server> --app-version <v>
    stdin  {op, slug, session, dedup_key, args}
    stdout one JSON line per progress event ({"event": ...}), then the answer as the last line

- The server project id comes from the call sync's registration (`POST /v1/projects`, the organization rule of a call of
  the project, D5), the graph's organization and store from the project (`evidence_uid`), so the worker moves the graph
  with the files (PB-285).
- `need_token` is answered with a fresh access token of the saved session; `mode` (D4) writes `storage_mode` of the
  project into projects.json, reads it back and acks what it read. Nothing else here writes the mode.
- The dedup key (32 bytes, base64) comes from the shell, which keeps it in Credential Manager; the token and the key
  never reach a line this module prints.

ops (`mint` makes a new dedup key for the shell to keep, nothing else): `plan {to}` (what a switch from the current mode is, with the dry run or the switch plan), `start {target,
dry_run}` (M1 to the server), `switch {to, plan_id}` (M2 and M3 to each other, or back to M1), `after_call` (M3:
the mirror check; M2: the workspace upload; then the graph of the new calls), `backfill` (the 90-day backfill), `graph`
(the graph upload), `export {dest}` (a zip of my calls and files of the project, built from the server).
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import call_sync as CS
from . import server_step as SS

OPS = ("plan", "start", "switch", "after_call", "backfill", "graph", "export")
MODES = ("local", "server", "server_copy")
WIRE = {"local": "m1", "server": "m2", "server_copy": "m3"}
FROM_WIRE = {v: k for k, v in WIRE.items()}
# the event that answers each worker op (an `error` with the op's id answers any of them)
ANSWERS = {"start": ("dry_run", "state"), "switch": ("state",), "switch_plan": ("switch_plan",), "upload_pending": ("pending",),
           "mirror_check": ("mirror",), "graph_upload": ("graph",), "graph_backfill": ("graph",)}
QUIET = ("progress", "graph_progress", "state", "needs_fetch", "restored", "log")


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def mode_of(p: dict) -> str:
    """StorageMode.parse: a name the app does not know is M1."""
    m = p.get("storage_mode")
    return m if m in MODES else "local"


def kind_of(frm: str, to: str) -> Optional[str]:
    """StorageSwitchKind.of."""
    return {("local", "server"): "m1_to_m2", ("local", "server_copy"): "m1_to_m3", ("server", "server_copy"): "m2_to_m3",
            ("server_copy", "server"): "m3_to_m2", ("server", "local"): "to_m1", ("server_copy", "local"): "to_m1"}.get((frm, to))


def write_mode(data: Path, slug: str, wire: str) -> Optional[str]:
    """D4: set the project's mode as the worker set it on the server, then read it back from the file."""
    from . import projects
    mode = FROM_WIRE.get(str(wire or "").lower())
    if mode is None:
        return None
    reg = projects.Registry(data)
    p = reg.by_slug(slug)
    if p is None:
        return None
    if mode == "local":
        p.pop("storage_mode", None)
    else:
        p["storage_mode"] = mode
    reg.save()
    back = projects.Registry(data).by_slug(slug)
    return WIRE[mode_of(back)] if back else None


class Host:
    """The app's side of the worker protocol for one op."""

    def __init__(self, api: CS.Api, data: Path, slug: str, emit: Callable[[dict], None]):
        self.api, self.data, self.slug, self.emit = api, data, slug, emit
        self.lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self.events: List[dict] = []

    def stdin(self):
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line

    def send(self, op: dict) -> None:
        self.lines.put(json.dumps(op))

    def write(self, line: str) -> None:
        for raw in line.splitlines():
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if isinstance(e, dict):
                self.on_event(e)

    def flush(self) -> None:
        pass

    def on_event(self, e: dict) -> None:
        name = e.get("event")
        if name == "need_token":
            self.api.access = None
            try:
                self.send({"op": "token", "token": self.api.token()})
            except (CS.NotSignedIn, CS.Offline, CS.ServerError):
                pass                                            # the worker times out and answers unauthorized
            return
        if name == "mode":
            back = write_mode(self.data, self.slug, e.get("mode"))
            self.send({"op": "mode_ack", "project": e.get("project"), "mode": back or "", "ok": back == e.get("mode")})
            self.emit({"event": "mode", "mode": FROM_WIRE.get(back or "", "")})
            return
        if name == "ready":
            return
        self.events.append(e)
        if name in QUIET:
            self.emit(e)


def answer(events: List[dict], oid: str, op: str) -> Optional[dict]:
    """The last event that answers op `oid`: a final `state` (done or failed) for a long op."""
    names = ANSWERS.get(op, ())
    for e in reversed(events):
        if e.get("id") != oid:
            continue
        if e.get("event") == "error" or (e.get("event") in names and (e.get("event") != "state" or e.get("state") in ("done", "failed"))):
            return e
    return None


def make_worker(host: Host, data: Path):
    from .sx3 import worker as W
    return W.Worker(host.stdin(), host, str(data))


def drive(api: CS.Api, api_url: str, data: Path, slug: str, key: str, ops: List[dict],
          emit: Callable[[dict], None], worker_of: Callable[[Host, Path], Any] = make_worker) -> List[dict]:
    """Run `ops` in one in-process worker; the answers in order (None where an op had none)."""
    host = Host(api, data, slug, emit)
    w = worker_of(host, data)
    if not w.hello({"op": "hello", "v": 1, "api": api_url, "token": api.token(), "dedup_key": key}):
        return [{"event": "error", "code": (host.events[-1] if host.events else {}).get("code") or "no_worker"}]
    t = threading.Thread(target=w.reader, name="sx3-drive-reader", daemon=True)
    t.start()
    out = []
    try:
        for op in ops:
            w.run_op(op)
            out.append(answer(host.events, op["id"], op["op"]))
        while True:                                             # a backfill the op queued runs now, as on the Mac
            try:
                j = w._jobs.get_nowait()
            except queue.Empty:
                break
            if j:
                w.run_op(j)
    finally:
        host.lines.put(None)
        t.join(5)
    return out


# ---------------------------------------------------------------- the project and its server id

def context(api: CS.Api, data: Path, slug: str):
    from . import projects
    p = projects.Registry(data).by_slug(slug)
    if p is None:
        raise SS.StepError(0, "unknown_project")
    raw = SS.get_json(api, "/v1/me")
    me = CS.parse_me(raw)
    if me is None:
        raise SS.StepError(0, "no account")
    pol = {str(g.get("id")): g.get("policy") for g in raw.get("organizations") or [] if isinstance(g, dict)}
    me["policies"] = {k: v for k, v in pol.items() if isinstance(v, dict)}
    org = CS.org_for_call("", False, CS.home_org(p), me)
    o = CS.me_org(me, org)
    body_org = "" if (o is None or o.get("kind") == "personal") else org
    c = CS.Ctx("", p, api, data, CS.device_key(data), "", "", "", True, 0.0)
    sid = CS.project_id(c, body_org, not body_org)
    return p, me, org, sid


def base_op(p: dict, sid: str, org: str, name: str, oid: str, **extra: Any) -> dict:
    op = {"op": name, "id": oid, "project": sid, "root": p.get("root") or p.get("path"), "slug": p.get("slug")}
    if p.get("evidence_uid") and CS.org_query(org):
        op.update(org_id=org, uid=p["evidence_uid"])
    op.update({k: v for k, v in extra.items() if v is not None})
    return op


def org_policy(me: dict, org: str) -> dict:
    return (me.get("policies") or {}).get(org) or {}


def step(api: CS.Api, req: dict, api_url: str, data: Optional[Path] = None,
         emit: Callable[[dict], None] = lambda e: None, worker_of=make_worker) -> dict:
    data = data or support()
    slug, args, key = str(req.get("slug") or ""), req.get("args") if isinstance(req.get("args"), dict) else {}, str(req.get("dedup_key") or "")
    op = req.get("op")
    if op in ("after_call", "graph", "backfill") and mode_of(_reload(data, slug)) == "local":
        return {"ok": True, "skipped": "local"}                # a project on this PC only asks the server nothing
    p, me, org, sid = context(api, data, slug)
    cur = mode_of(p)
    run = lambda ops: drive(api, api_url, data, slug, key, ops, emit, worker_of)
    if op == "plan":
        to = args.get("to")
        k = kind_of(cur, to) if to in MODES else None
        if k is None:
            return {"ok": False, "error": "bad_switch", "mode": cur}
        if to == "local" and org_policy(me, org).get("allow_local_only") is False:
            return {"ok": True, "mode": cur, "kind": k, "refused": "org_no_local"}
        if k in ("m1_to_m2", "m1_to_m3"):
            a = run([base_op(p, sid, org, "start", "plan", target=WIRE[to], dry_run=True)])[0]
        else:
            a = run([base_op(p, sid, org, "switch_plan", "plan", **{"from": WIRE[cur], "to": WIRE[to]})])[0]
        return {"ok": a is not None and a.get("event") != "error", "mode": cur, "kind": k, "plan": a}
    if op == "start":
        to = args.get("to")
        if cur != "local" or to not in ("server", "server_copy"):
            return {"ok": False, "error": "bad_switch", "mode": cur}
        a = run([base_op(p, sid, org, "start", "move", target=WIRE[to], dry_run=False)])[0]
        return {"ok": bool(a) and a.get("state") == "done", "answer": a, "mode": mode_of(_reload(data, slug))}
    if op == "switch":
        to = args.get("to")
        if kind_of(cur, to) in (None, "m1_to_m2", "m1_to_m3"):
            return {"ok": False, "error": "bad_switch", "mode": cur}
        a = run([base_op(p, sid, org, "switch", "switch", plan_id=str(args.get("plan_id") or ""),
                         **{"from": WIRE[cur], "to": WIRE[to]})])[0]
        return {"ok": bool(a) and a.get("state") == "done", "answer": a, "mode": mode_of(_reload(data, slug))}
    if op in ("after_call", "graph", "backfill"):
        if cur == "local":
            return {"ok": True, "skipped": "local"}
        ops = []
        if op == "after_call" and cur == "server_copy":
            ops.append(base_op(p, sid, org, "mirror_check", "mirror"))
        if op == "after_call" and cur == "server" and args.get("workspace"):
            ops.append(base_op(p, sid, org, "upload_pending", "pending", workspace=args["workspace"]))
        if op != "backfill" and (op == "graph" or cur == "server_copy"):
            ops.append(base_op(p, sid, org, "graph_upload", "graph"))
        if op == "backfill":
            ops.append(base_op(p, sid, org, "graph_backfill", "backfill"))
        if not any(o.get("uid") for o in ops) and op != "after_call":
            return {"ok": True, "skipped": "no_graph"}
        res = run(ops)
        return {"ok": all(a is not None and a.get("event") != "error" for a in res), "answers": res, "mode": cur}
    if op == "export":
        return export(api, api_url, p, sid, me, str(args.get("dest") or ""))
    return {"ok": False, "error": "unknown op"}


def _reload(data: Path, slug: str) -> dict:
    from . import projects
    return projects.Registry(data).by_slug(slug) or {}


def export(api: CS.Api, api_url: str, p: dict, sid: str, me: dict, dest: str) -> dict:
    """Export as a zip: my calls and files of the project, from the server (spec 4.5)."""
    from .sx3 import api as A
    from .sx3 import export as X
    if not dest or not os.path.isabs(dest):
        return {"ok": False, "error": "bad_dest"}
    folder = Path(str(p.get("root") or p.get("path") or p.get("name") or "Project")).name or "Project"
    sapi = A.SX3Api(api_url, A.UrllibTransport(), api.token, user_agent="Pacenote-SX3-export")
    res = X.export_zip(sapi, [X.ExportProject(sid, folder)], Path(dest), owner_id=str(me.get("user_id") or ""))
    return {"ok": res.state in ("complete", "incomplete", "empty"), "state": res.state, "reason": res.reason,
            "path": str(res.path) if res.path else None, "files": len(res.written), "missing": len(res.missing)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.sx3_drive")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    out = sys.stdout
    sys.stdout = sys.stderr                                     # a stray print never breaks the JSON lines
    lock = threading.Lock()

    def emit(e: dict) -> None:
        with lock:
            out.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")
            out.flush()
    try:
        req = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        req = {}
    if isinstance(req, dict) and req.get("op") == "mint":    # the shell keeps the key; this is only its first value
        import base64
        res = {"ok": True, "key": base64.b64encode(os.urandom(32)).decode("ascii")}
    elif not isinstance(req, dict) or req.get("op") not in OPS:
        res = {"ok": False, "error": "unknown op"}
    else:
        res = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r, a.api, emit=emit))
    res["done"] = True
    emit(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
