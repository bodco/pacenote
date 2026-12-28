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
G8: `mirror {trigger}` (M3: one pass of the copy, the folder watcher's and the app start's, under the same pauses as the
upload after a call), and the local ops `exclusions {action, ...}`, `copy`, `own_keep {rel}`, `notice_dismiss {file}`
(`sx3_local`: the project's exclusion list, sent with every worker op, and the copy's removed list and notices).
G8 (M3): `delete_call {file}`, the local step of Delete everywhere in a copy on this PC (see `delete_call`); also for a call
still in the folder of a project on the server alone (M2), whose files were not removed yet.
G8 QA: `server_objects {calls}`, a read-only look at what the server keeps of the project (see `server_objects`).
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import call_sync as CS
from . import server_step as SS
from . import shell_access
from . import sx3_local as L
from . import workspace_m2 as W

OPS = ("plan", "start", "switch", "after_call", "backfill", "graph", "export", "mirror",
       "exclusions", "copy", "own_keep", "notice_dismiss", "workspace_start", "delete_call",
       "server_objects", "org_mode", "set_org_mode", "status", "move_drop")
LOCAL_OPS = ("exclusions", "copy", "own_keep", "notice_dismiss", "status", "move_drop")      # nothing is asked of the server
NO_SESSION_OPS = ("workspace_start",)                    # G8 (M2): the crash scan and the start cleanup need no account
TRIGGERS = ("watcher", "app_start", "before_preparation")
MODES = ("local", "server", "server_copy")
from .storage_prefs import OFFERED as SP_OFFERED  # noqa: E402  the modes this PC lets a project move to
WIRE = {"local": "m1", "server": "m2", "server_copy": "m3"}
FROM_WIRE = {v: k for k, v in WIRE.items()}
# the event that answers each worker op (an `error` with the op's id answers any of them)
ANSWERS = {"start": ("dry_run", "state"), "switch": ("state",), "switch_plan": ("switch_plan",), "upload_pending": ("pending",),
           "mirror_check": ("mirror",), "mirror_sweep": ("mirror",), "graph_upload": ("graph",), "graph_backfill": ("graph",),
           "copy_catch_up": ("catch_up",), "copy_upload": ("copy_upload",)}
QUIET = ("progress", "graph_progress", "state", "needs_fetch", "restored", "log")


# ---------------------------------------------------------------- PB-279: the pause conditions of this PC
# The worker pauses on a reason the host sends (the Mac's SX3Service does the same): a call, battery under 20%, a metered
# network, in this order. A condition that cannot be read costs "run", never a crash.
BATTERY_FLOOR = 20
WATCH_S = 3.0                                                   # a call has no event to hear, so it is read every 3 s
METERED_TTL_S = 60.0


def pause_reason_of(c: dict) -> Optional[str]:
    """SX3Engine.pauseReason: call first, then battery (on battery, level known and under 20%), then a metered network."""
    if c.get("call"):
        return "call"
    p = c.get("percent")
    if c.get("on_battery") and isinstance(p, int) and p < BATTERY_FLOOR:
        return "battery"
    if c.get("metered"):
        return "metered"
    return None


def battery_of(ac_line_status: int, percent: int) -> tuple:
    """(on battery, level) from SYSTEM_POWER_STATUS: ACLineStatus 0 is offline, BatteryLifePercent 255 is unknown."""
    return ac_line_status == 0, (percent if 0 <= percent <= 100 else None)


def metered_of(text: str) -> bool:
    """`<NetworkCostType>|<Roaming>|<OverDataLimit>` of the internet connection profile: Fixed and Variable are metered."""
    return str(text or "").split("|", 1)[0].strip() in ("Fixed", "Variable")


def read_battery() -> tuple:
    if os.name != "nt":
        return False, None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                    ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    st = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):  # type: ignore[attr-defined]
        return False, None
    return battery_of(st.ACLineStatus, st.BatteryLifePercent)


_COST = ("[void][Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime];"
         "$p=[Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile();"
         "if($p){$c=$p.GetConnectionCost();\"$($c.NetworkCostType)|$($c.Roaming)|$($c.OverDataLimit)\"}")


class Metered:
    """The connection cost, read through Windows PowerShell (no window, 8 s at most) and kept for a minute."""

    def __init__(self) -> None:
        self.at, self.value = 0.0, False

    def __call__(self) -> bool:
        if os.name != "nt":
            return False
        now = time.monotonic()
        if self.at and now - self.at < METERED_TTL_S:
            return self.value
        self.at = now
        try:
            out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _COST], capture_output=True,
                                 text=True, timeout=8, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            self.value = metered_of(out.strip())
        except Exception:                                       # unknown costs run
            self.value = False
        return self.value


def windows_conditions(data: Path) -> Callable[[], dict]:
    """The reader of this PC: a call (state/call-active.json, as project memory reads it), the power, the network."""
    metered = Metered()

    def read() -> dict:
        c: Dict[str, Any] = {"call": False, "on_battery": False, "percent": None, "metered": False}
        try:
            c["call"] = _call_running(data)                     # unsure: the upload waits, as during a call
        except Exception:
            pass
        try:
            c["on_battery"], c["percent"] = read_battery()
        except Exception:
            pass
        try:
            c["metered"] = bool(metered())
        except Exception:
            pass
        return c
    return read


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
        self.sent = self.handled = 0
        self.cond = threading.Condition()

    def stdin(self):
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line
            with self.cond:                                     # the reader asks for the next line: this one is applied
                self.handled += 1
                self.cond.notify_all()

    def send(self, op: dict) -> None:
        with self.cond:
            self.sent += 1
        self.lines.put(json.dumps(op))

    def send_applied(self, op: dict, timeout: float = 2.0) -> None:
        """Send and wait until the worker's reader has applied it, so the op that follows sees the pause."""
        self.send(op)
        end = time.monotonic() + timeout
        with self.cond:
            while self.handled < self.sent and time.monotonic() < end:
                self.cond.wait(0.1)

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
            self.api.access = None                              # a 401: refresh, or on Windows ask the shell (shell_access)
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


class Watch:
    """Sends the worker `pause {reason}` or `resume` when the pause reason of this PC changes (read every `every` s).
    The first state is applied before the first op. A read that fails counts as "run"; the thread never dies."""

    def __init__(self, host: Host, read: Callable[[], dict], every: float) -> None:
        self.host, self.read, self.every, self.reason = host, read, every, None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, name="sx3-drive-conditions", daemon=True)

    def now(self) -> Optional[str]:
        try:
            return pause_reason_of(self.read() or {})
        except Exception:
            return None

    def tick(self, wait: bool = False) -> None:
        why = self.now()
        if why == self.reason:
            return
        self.reason = why
        op = {"op": "pause", "reason": why} if why else {"op": "resume"}
        if wait:
            self.host.send_applied(op)
        else:
            self.host.send(op)

    def loop(self) -> None:
        while not self.stop.wait(self.every):
            try:
                self.tick()
            except Exception:
                pass

    def end(self) -> None:
        self.stop.set()
        self.thread.join(2)


def drive(api: CS.Api, api_url: str, data: Path, slug: str, key: str, ops: List[dict],
          emit: Callable[[dict], None], worker_of: Callable[[Host, Path], Any] = make_worker,
          conditions: Optional[Callable[[], dict]] = None, watch_s: float = WATCH_S,
          hold: Optional[Callable[[str], bool]] = None, copy_hold: Optional[Any] = None) -> List[dict]:
    """Run `ops` in one in-process worker; the answers in order (None where an op had none). G8: `hold` keeps a
    workspace call from the worker's own wipe after its upload (`workspace_m2.hold_of`).
    PB-279: with `conditions` the worker is told the pause reason of this PC, before the first op and on every change."""
    host = Host(api, data, slug, emit)
    w = worker_of(host, data)
    if hold is not None:
        w.workspace_hold = hold
    if copy_hold is not None:
        w.copy_hold = copy_hold
    if not w.hello({"op": "hello", "v": 1, "api": api_url, "token": api.token(), "dedup_key": key}):
        return [{"event": "error", "code": (host.events[-1] if host.events else {}).get("code") or "no_worker"}]
    t = threading.Thread(target=w.reader, name="sx3-drive-reader", daemon=True)
    t.start()
    out = []
    watch = Watch(host, conditions, watch_s) if conditions else None
    try:
        if watch:
            watch.tick(wait=True)
            watch.thread.start()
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
        if watch:
            watch.end()
            if watch.reason:
                host.send({"op": "resume"})                     # never leave a worker waiting for a resume that cannot come
        host.lines.put(None)
        t.join(5)
    return out


# ---------------------------------------------------------------- the project and its server id

def context(api: CS.Api, data: Path, slug: str, register: bool = True):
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
    sid = CS.project_id(c, body_org, not body_org, register=register)
    return p, me, org, sid


def org_storage(api: CS.Api, sid: str) -> dict:
    """PB-331: the organization's mode of a project (`org_mode` of GET /v1/projects/{id}/storage) and whether this
    account may set it. Unknown (no answer, a personal project) is {"org_mode": None, "may_set": False}."""
    from . import storage_prefs as SP
    out = {"org_mode": None, "may_set": False, "unknown": False}
    if not sid or not callable(getattr(api, "call", None)):     # no server to ask (a check before any request)
        return out
    try:
        code, body = api.call("GET", SP.project_path(sid))
        o = json.loads(body or b"{}") if code == 200 else None
    except (CS.Offline, CS.ServerError, ValueError):
        o = None
    if not isinstance(o, dict):
        return {**out, "unknown": True}     # could not be read: never taken as "no organization mode"
    if isinstance(o, dict):
        out.update(org_mode=SP.wire_mode(o.get("org_mode")), may_set=o.get("may_set_org_mode") is True)
    return out


def why_paused(res: List[Optional[dict]]) -> Optional[str]:
    return next((a.get("paused") for a in res if a and a.get("paused")), None)


def org_allows(org: dict, cur: str, to: str) -> bool:
    """ProjectModeChoice.offered (PB-331): with an organization mode set, a member's project moves only to that mode (or
    stays). A person with `may_set_org_mode` may choose every mode the policy allows: the choice sets it for everyone
    (`set_org_mode`, and after a done switch `org_set`)."""
    om = org.get("org_mode")
    return om is None or org.get("may_set") is True or to in (om, cur)


def put_org_mode(api: CS.Api, sid: str, mode: str) -> bool:
    """PB-331 (StorageServerSync.projectBody(_, orgMode:)): the mode becomes the organization's for everyone. False when
    the server did not take it (offline, 403 for a person who may no more, any other answer)."""
    from . import storage_prefs as SP
    try:
        code, _ = api.call("PUT", SP.project_path(sid), CS.json_bytes({"mode": WIRE[mode], "org_mode": WIRE[mode]}))
    except (CS.Offline, CS.ServerError):
        return False
    return code == 200


def end_of_move(api: CS.Api, data: Path, me: Optional[dict], slug: str, sid: str, cur: str, to: str,
                om: Optional[dict], out: dict) -> None:
    """The end of a move or a switch (StorageSwitchWindow.ended): a done one by a person who may set the organization's
    mode sets it for everyone (`org_set`, True or False when the server did not take it; the move stays done), and the
    end is kept as a failure or cleared (`record_end`). The first-start list never comes here: that is the person's own
    default."""
    if out.get("ok") and om and om.get("may_set") is True and om.get("org_mode") != to:
        out["org_set"] = put_org_mode(api, sid, to)
    record_end(data, me, slug, cur, to, out)


def record_end(data: Path, me: Optional[dict], slug: str, cur: str, to: str, out: dict) -> None:
    """PB-331: a move that stopped is kept with its step code (Settings > Storage shows it with Try again); a done one
    clears it. A refused check, or a plan that changed, began nothing and is no failure (move_end's rule)."""
    from . import storage_prefs as SP
    a = out.get("answer") or {}
    acct = SP.account_of(me)
    if out.get("ok"):
        SP.clear_failure(data, acct, slug)
    elif a.get("state") != "refused" and "plan_changed" not in (a.get("reason"), a.get("code")) and out.get("error") not in ("org_mode", "org_mode_unknown"):
        reason = str(a.get("reason") or a.get("code") or out.get("error") or "")
        SP.set_failure(data, acct, slug, to, kind_of(cur, to) or "", reason, time.time())


def base_op(p: dict, sid: str, org: str, name: str, oid: str, **extra: Any) -> dict:
    op = {"op": name, "id": oid, "project": sid, "root": p.get("root") or p.get("path"), "slug": p.get("slug")}
    if p.get("evidence_uid") and CS.org_query(org):
        op.update(org_id=org, uid=p["evidence_uid"])
    op.update({k: v for k, v in extra.items() if v is not None})
    return op


# A pass that refused did nothing; a call left for one of STAYS stays on this PC by a choice, so nobody asks again.
REFUSABLE = ("mirror", "catch_up", "copy_upload")
STAYS = ("hidden", "skipped", "removed", "deleted_elsewhere", "other_account", "empty")


def remember_mode(data: Path, sid: str, cur: str) -> None:
    """The engine runs a project in the mode a move acked (`sx3/<id>/mode.json`). A project that never moved (the wizard
    made it on the server, or it took the server's mode with an empty folder) had none, so every check was refused as
    `mode_unknown` and nothing went up (QA live, 53ddc1eb). projects.json is the mode the app holds: it is written
    there when it differs. A project on this PC only is left to its move."""
    from .sx3 import host as H
    if sid and cur != "local" and H.stored_mode(data, sid) != WIRE[cur]:
        H.store_mode(data, sid, WIRE[cur])


def org_policy(me: dict, org: str) -> dict:
    return (me.get("policies") or {}).get(org) or {}


def step(api: CS.Api, req: dict, api_url: str, data: Optional[Path] = None,
         emit: Callable[[dict], None] = lambda e: None, worker_of=make_worker,
         conditions: Optional[Callable[[], dict]] = None) -> dict:
    data = data or support()
    slug, args, key = str(req.get("slug") or ""), req.get("args") if isinstance(req.get("args"), dict) else {}, str(req.get("dedup_key") or "")
    op = req.get("op")
    if op in LOCAL_OPS:
        return local_step(data, slug, op, args)
    if op == "workspace_start":                                 # G8, M2: the crash scan and the start cleanup, offline
        return {"ok": True, **W.app_start(data, verify_of(key), active=active_calls(data), recording=recording_calls(data))}
    if op in ("after_call", "graph", "backfill", "mirror") and mode_of(_reload(data, slug)) == "local":
        return {"ok": True, "skipped": "local"}                # a project on this PC only asks the server nothing
    if op == "server_objects":
        names = args.get("calls") if isinstance(args.get("calls"), list) else []
        if len(names) > 20 or not all(isinstance(n, str) and CALL_NAME.fullmatch(n) for n in names):
            return {"ok": False, "error": "bad_calls"}
        _p, _me, _org, sid = context(api, data, slug, register=False)
        if not sid:
            return {"ok": False, "error": "not_on_server"}
        return server_objects(api, sid, names)
    if op in ("plan", "start", "switch") and args.get("to") == "server" and "server" not in SP_OFFERED:
        # G8: "only on the server" is not offered on Windows until it passed live (storage_prefs.OFFERED); a project
        # already kept so (moved by another computer) stays server-only and is never moved here
        return {"ok": False, "error": "m2_later"}
    if op == "org_mode":                                       # PB-331: what the project's card says and offers
        p, me, org, sid = context(api, data, slug, register=False)
        o = CS.me_org(me, org)
        name = "" if (o is None or o.get("kind") == "personal") else str(o.get("name") or "")
        return {"ok": True, "org_name": name, **org_storage(api, sid)}
    if op == "set_org_mode":
        # PB-331 (StorageServerSyncService.setOrgMode): a person with `may_set_org_mode` chose the mode the project already
        # has; it becomes the organization's for everyone at once (no switch runs, so `org_set` never fires for it)
        p, me, org, sid = context(api, data, slug, register=False)
        cur, to, om = mode_of(_reload(data, slug)), args.get("to"), org_storage(api, sid)
        if om["unknown"]:
            return {"ok": False, "error": "org_mode_unknown", "mode": cur}
        if om["may_set"] is not True:
            return {"ok": False, "error": "not_allowed", "mode": cur}
        if to != cur or to not in MODES:
            return {"ok": False, "error": "not_current", "mode": cur}
        if om["org_mode"] == to:
            return {"ok": True, "org_mode": to, "mode": cur, "unchanged": True}
        if not put_org_mode(api, sid, to):
            return {"ok": False, "error": "org_mode_not_saved", "mode": cur}
        return {"ok": True, "org_mode": to, "mode": cur}
    p, me, org, sid = context(api, data, slug)
    cur = mode_of(p)
    om: Optional[dict] = None
    if op in ("plan", "start", "switch") and args.get("to") in MODES:
        om = org_storage(api, sid)
        o = CS.me_org(me, org)
        if om["unknown"] and o is not None and o.get("kind") != "personal" and args["to"] != cur:
            # review of 53f7eb92: an organization project never moves while its mode cannot be read; try again later
            if op == "plan":
                return {"ok": True, "mode": cur, "kind": kind_of(cur, args["to"]), "refused": "org_mode_unknown"}
            return {"ok": False, "error": "org_mode_unknown", "mode": cur}
        if not org_allows(om, cur, args["to"]):
            # PB-331: never stored or moved against the organization's mode; the files stay as they are
            if op == "plan":
                return {"ok": True, "mode": cur, "kind": kind_of(cur, args["to"]), "refused": "org_mode", "org_mode": om["org_mode"]}
            return {"ok": False, "error": "org_mode", "mode": cur, "org_mode": om["org_mode"]}
    remember_mode(data, sid, cur)
    ex = L.exclusions(data, slug)                               # G8: the engine applies the list to every op
    bop = lambda name, oid, **e: base_op(p, sid, org, name, oid, exclusions=ex, **e)
    # PB-279: the pauses hold for the move, the switch and the upload after a call; a check (plan) never waits on them
    joining = CopyHold(data, p)                                 # before any long step: the calls that are done now
    run = lambda ops, feed=conditions, hold=None: drive(api, api_url, data, slug, key, ops, emit, worker_of, feed, hold=hold,
                                                          copy_hold=joining)
    if op == "plan":
        to = args.get("to")
        k = kind_of(cur, to) if to in MODES else None
        if k is None:
            return {"ok": False, "error": "bad_switch", "mode": cur}
        if to == "local" and org_policy(me, org).get("allow_local_only") is False:
            return {"ok": True, "mode": cur, "kind": k, "refused": "org_no_local"}
        extra = {}
        if k in ("m1_to_m2", "m1_to_m3"):
            a = run([bop("start", "plan", target=WIRE[to], dry_run=True)], None)[0]
            extra["unsynced_calls"] = unsynced_calls(data, p)    # G8: the confirm says these calls are sent too
        else:
            why = leave_m2(data, p) if cur == "server" else None
            # QA live (0.36.1): the project's own workspace folder, so only its own waiting files block its switch
            a = run([bop("switch_plan", "plan", workspace=str(W.project_dir(data, p)), **{"from": WIRE[cur], "to": WIRE[to]})], None)[0]
            if why and isinstance(a, dict) and a.get("event") != "error":
                a = {**a, "blockers": [why] + [b for b in (a.get("blockers") or []) if b != why]}
        return {"ok": a is not None and a.get("event") != "error", "mode": cur, "kind": k, "plan": a, **extra}
    if op == "start":
        to = args.get("to")
        if cur != "local" or to not in ("server", "server_copy"):
            return {"ok": False, "error": "bad_switch", "mode": cur}
        move_begin(data, slug, cur, to)
        from .sx3 import move_calls as MC                       # PB-438, G8: only now, the move was confirmed
        reg_of = lambda: MC.register_project(api, data, p, emit, conditions, active=active_calls(data),
                                             tails=W.finishing_names(data), app_version=getattr(api, "version", "dev"))
        reg = reg_of()                                          # the project's calls get their rows first, oldest first
        a = run([bop("start", "move", target=WIRE[to], dry_run=False)])[0]
        if a and a.get("reason") == "calls_not_synced":         # a call ended meanwhile, or one is still refused
            reg = reg_of()
            if reg["registered"]:
                a = run([bop("start", "move", target=WIRE[to], dry_run=False)])[0]
        out = {"ok": bool(a) and a.get("state") == "done", "answer": a, "mode": mode_of(_reload(data, slug))}
        move_end(data, slug, out)
        end_of_move(api, data, me, slug, sid, cur, to, om, out)
        if reg["waiting"] and not out["ok"]:
            out["calls_left"] = [{"call": w["file"], "why": w["why"]} for w in reg["waiting"]]   # each, in order
        return out
    if op == "switch":
        to = args.get("to")
        if kind_of(cur, to) in (None, "m1_to_m2", "m1_to_m3"):
            return {"ok": False, "error": "bad_switch", "mode": cur}
        why = leave_m2(data, p) if cur == "server" else None
        if why:
            return {"ok": False, "error": why, "answer": {"state": "refused", "reason": why}, "mode": cur}
        move_begin(data, slug, cur, to)
        a = run([bop("switch", "switch", plan_id=str(args.get("plan_id") or ""), workspace=str(W.project_dir(data, p)),
                         **{"from": WIRE[cur], "to": WIRE[to]})])[0]
        out = {"ok": bool(a) and a.get("state") == "done", "answer": a, "mode": mode_of(_reload(data, slug))}
        move_end(data, slug, out)
        end_of_move(api, data, me, slug, sid, cur, to, om, out)
        return out
    if op in ("after_call", "graph", "backfill"):
        if cur == "local":
            return {"ok": True, "skipped": "local"}
        ops = []
        late = op == "after_call" and cur != "server" and (W.has_entries(data, p) or W.has_calls(data, p))
        # QA live (53ddc1eb): a call with no server record gets one first, so its files can go at all
        left = sync_workspace(api, api_url, data, p, conditions) if late or (op == "after_call" and cur == "server") else {}
        if late:
            # review of 18e09be9: what the manifest does not know yet (a call never registered, notes written after
            # the switch) is registered first, so nothing of a call is removed around a file that was never sent
            out_known = W.register_project(data, p, active=recording_calls(data))
            # QA live (0.36.1): a call a quit left waiting in the workspace of a project that has left M2 since: it is
            # sent (nothing wiped yet), landed in the copy, and only then removed from the workspace
            ops.append(bop("upload_pending", "pending", workspace=str(W.project_dir(data, p))))
            if cur == "server_copy":
                ops.append(bop("copy_catch_up", "catch_up"))
        held: List[str] = []
        if op == "after_call" and cur == "server_copy":
            # QA live (53ddc1eb): the calls recorded into the project folder go up too; the check runs first, so a file
            # changed outside Pacenote is the server's again before anything is sent
            held = unfinished_calls(data, p)
            left = {**sync_copy(api, api_url, data, p, conditions), **left}
            ops += [bop("mirror_check", "mirror"), bop("copy_upload", "copy", hold=held)]
        if op == "after_call" and cur == "server":
            # G8: the call's files are registered again first (the notes and links the after-call work wrote)
            known = W.known(data, active=recording_calls(data))
            ops.append(bop("upload_pending", "pending", workspace=str(args.get("workspace") or W.project_dir(data, p))))
        if op != "backfill" and (op == "graph" or cur == "server_copy"):
            g = bop("graph_upload", "graph")
            if op == "graph" or g.get("uid"):                   # no project memory yet: nothing to send, not a failure
                ops.append(g)
        if op == "backfill":
            ops.append(bop("graph_backfill", "backfill"))
        if not any(o.get("uid") for o in ops) and op != "after_call":
            return {"ok": True, "skipped": "no_graph"}
        res = run(ops, conditions if op == "after_call" else None,
                  W.hold_of(data, lambda: active_calls(data)) if op == "after_call" and cur == "server"
                  else (lambda call: True) if late else None)
        out = {"ok": all(a is not None and a.get("event") != "error" for a in res), "answers": res, "mode": cur}
        if late:
            up, caught = res[0], (res[1] if cur == "server_copy" else None)
            verify = verify_of(key)
            landed = caught is not None and caught.get("event") == "catch_up" and caught.get("status") == "done"
            if not why_paused(res) and up and up.get("event") == "pending" and landed and verify is not None:
                out["workspace"] = W.wipe_confirmed(data, p, verify, active=lambda: active_calls(data))
            out["late"] = {"pending": up, "catch_up": caught, "known": out_known}
            # the app asks again (every 5 minutes) until the workspace of this project is empty, as for M2 below
            out["waiting"] = {**W.waiting(data, slug), "held": len(W.transcripts(W.project_dir(data, p)))}
            res = res[2 if cur == "server_copy" else 1:]
        refused = next((a for a in res if a and a.get("status") == "refused" and a.get("event") in REFUSABLE), None)
        if refused is not None:                                 # never a silent ok: logged and asked again (m2.rs)
            out.update(ok=False, error="{} refused {}".format(refused["event"], refused.get("reason") or "").strip())
        if op == "after_call" and cur == "server_copy":
            sent = next((a for a in res if a and a.get("event") == "copy_upload"), None) or {}
            w = out.get("waiting") or {"files": 0, "calls": 0, "oldest": None, "held": 0}
            busy = sent.get("status") == "busy"                  # another pass holds the copy: asked again
            again = sum(1 for x in left.values() if x not in STAYS)
            out["waiting"] = {**w, "files": w["files"] + int(sent.get("files") or 0),
                              "held": w["held"] + max(len(held), again) + (1 if busy else 0)}
        if left:
            out["calls_left"] = [{"call": n, "why": w} for n, w in sorted(left.items())]
        if op == "after_call" and cur == "server_copy":
            out["copy"] = L.apply_pass(data, slug, res[0])
        why = next((a.get("paused") for a in res if a and a.get("paused")), None)
        if why:
            out["paused"] = why                                 # files stay pending; the app asks again (sx3.rs)
        if op == "after_call" and cur == "server":
            up = next((a for a in res if a and "files" in a), None)
            verify = verify_of(key)
            if not why and up is not None and up.get("stopped") is None and verify is not None:
                out["workspace"] = W.wipe_confirmed(data, p, verify, active=lambda: active_calls(data))
            out["known"] = known
            # the app asks again while anything waits, or a confirmed call stays only for its Continue offer
            out["waiting"] = {**W.waiting(data, slug), "held": W.held_calls(data, slug, active_calls(data))}
        if op == "after_call":
            waits_note(data, slug, out)
        return out
    if op == "mirror":
        if cur != "server_copy":
            return {"ok": True, "skipped": "not_m3", "mode": cur}
        trig = args.get("trigger") if args.get("trigger") in TRIGGERS else "watcher"
        try:
            why = pause_reason_of(conditions() or {}) if conditions else None
        except Exception:
            why = None
        if why:                                                  # PB-279: a pass uploads own files, so it waits too
            return {"ok": False, "paused": why, "mode": cur, "trigger": trig, "copy": L.view(data, slug)}
        ops = [bop("mirror_check", "mirror")]
        if trig == "app_start":
            ops.append(bop("mirror_sweep", "sweep"))            # old saved-aside versions, as M3Host at app start
        a = run(ops, None)[0]
        return {"ok": a is not None and a.get("event") != "error", "mode": cur, "trigger": trig, "answer": a,
                "copy": L.apply_pass(data, slug, a)}
    if op == "export":
        return export(api, api_url, p, sid, me, str(args.get("dest") or ""))
    if op == "delete_call":
        if cur not in ("server_copy", "server"):              # M2: a call still in the project folder (moved, not wiped)
            return {"ok": False, "error": "not_m3", "mode": cur}
        return delete_call(api, data, p, sid, Path(str(args.get("file") or "")), uid=str((me or {}).get("user_id") or ""))
    return {"ok": False, "error": "unknown op"}


# ---------------------------------------------------------------- G8 QA: what the server still keeps of a project
# Read-only: GET /v1/me and GET /v1/objects (which never lists a deleted or expired object), no registration, no other
# method. The answer names only the calls asked for, by object id prefix and kind, and counts the rest.
CALL_NAME = __import__("re").compile(r"\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,100}")
OBJECT_PAGES = 50


def server_objects(api, sid: str, names: List[str]) -> dict:
    """`names` given: the objects of those calls (an empty list for a call the server no longer keeps). None given:
    every call that still has an object, by its file name's call key (Settings > Storage, What the server keeps)."""
    import urllib.parse
    from . import call_files as F
    from . import call_layout as CL
    calls: Dict[str, List[dict]] = {n: [] for n in names}
    total = others = 0
    cursor = None
    for _ in range(OBJECT_PAGES):
        q = [("project_id", sid), ("current_only", "false"), ("limit", "500")] + ([("cursor", cursor)] if cursor else [])
        page = SS.get_json(api, "/v1/objects?" + urllib.parse.urlencode(q))
        items = page.get("items") if isinstance(page, dict) else None
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            total += 1
            base = str(it.get("rel_path") or "").rsplit("/", 1)[-1]
            if names:
                hit = next((n for n in names if F.belongs(base, n)), None)
            else:
                m = CL.parse(base[:-len(".work.zip")] + ".md" if base.endswith(".work.zip") else base)
                hit = m["key"] if m and not base.startswith("prep-") else None
                if hit is not None:
                    calls.setdefault(hit, [])
            if hit is None:
                others += 1
            else:
                calls[hit].append({"id": str(it.get("object_id") or it.get("id") or "")[:8], "kind": str(it.get("kind") or "")})
        cursor = page.get("next_cursor") if isinstance(page, dict) else None
        if not cursor:
            break
    else:
        return {"ok": True, "objects": total, "others": others, "calls": calls, "cut": True}
    return {"ok": True, "objects": total, "others": others, "calls": calls}


# ---------------------------------------------------------------- G8 (M3): Delete everywhere in a copy on this PC
# QA on Dev: after the server delete the copy's watcher brought the call's `.work` files back. Its archive object has no
# call id (the server's call delete does not mark it) and the copy manifest still listed the call's files, so the mirror
# restored every missing one. This step deletes every object of the call on the server, then, under the copy's run lock
# (the mirror's), drops the call's entries and moves its files to the Recycle Bin. Any server failure changes nothing
# here; a second run finishes (an object already gone, 404 or 410, counts as gone).
DELETE_WAIT_S = 30


def _call_rels(entries: Dict[str, dict], root: Path, k: str) -> List[str]:
    from . import call_files as F
    out = []
    for rel in entries:
        parts = rel.split("/")
        name = parts[-1]
        if parts[0] == "video" and len(parts) == 2:
            ok = F.belongs(name, k, video=True)
        else:
            ok = parts[0] == "live" and F.belongs(name, k)
        if ok:
            out.append(rel)
    return out


def _call_objects(api, sid: str, root: Path, k: str, uid: str) -> Optional[set]:
    """Every object of the call the server still lists, every revision (`current_only=false`, all pages), the person's
    own only; matched by rel_path with the copy's rule (`_call_rels`: another call of the folder, a `-2` call or a
    preparation never matches). None when the list could not be read whole (no network, a refusal, cut at OBJECT_PAGES):
    then nothing is deleted. QA on Dev (7736983c): the copy manifest has only the newest revision, so the replaced
    `.work.zip` (call text) and the older revisions stayed alive after Delete everywhere."""
    import urllib.parse
    ids: set = set()
    cursor = None
    for _ in range(OBJECT_PAGES):
        q = [("project_id", sid), ("current_only", "false"), ("limit", "500")] + ([("cursor", cursor)] if cursor else [])
        try:
            page = SS.get_json(api, "/v1/objects?" + urllib.parse.urlencode(q))
        except (CS.Offline, CS.ServerError, SS.StepError, ValueError):
            return None
        items = page.get("items") if isinstance(page, dict) else None
        if not isinstance(items, list):
            return None
        for it in items:
            if not isinstance(it, dict):
                continue
            rel = str(it.get("rel_path") or "")
            owner = it.get("owner_id")
            if owner is not None and uid and not CS.same_account(str(owner), uid):
                continue                                        # a colleague's object is never the person's to delete
            oid = str(it.get("object_id") or it.get("id") or "")
            if oid and _call_rels({rel: {}}, root, k):
                ids.add(oid)
        cursor = page.get("next_cursor")
        if not cursor:
            return ids
    return None


def delete_call(api, data: Path, p: dict, sid: str, md: Path, trash=None, wait: float = DELETE_WAIT_S, uid: str = "") -> dict:
    from . import call_files as F
    from . import filelock
    from .sx3.migrate import MigrationManifest
    root = Path(p.get("root") or p.get("path") or "")
    k = F.key(md)
    try:
        inside = bool(k) and str(root) and Path(os.path.realpath(md)).is_relative_to(Path(os.path.realpath(root)) / "live")
    except (OSError, ValueError):
        inside = False
    if not inside:
        return {"ok": False, "error": "not_of_project"}
    man = MigrationManifest(data / "sx3" / sid / "switch.json", root)
    with filelock.locked(str(man.path) + ".run", timeout=wait) as got:
        if got is None:
            return {"ok": False, "error": "busy"}
        try:
            entries = man.entries() if man.path.exists() else {}
        except Exception:  # noqa: BLE001 (an unreadable copy manifest deletes nothing)
            return {"ok": False, "error": "copy_unreadable"}
        rels = _call_rels(entries, root, k)
        listed = _call_objects(api, sid, root, k, uid)
        if listed is None:                                       # the server's list is not whole: nothing goes yet
            return {"ok": False, "error": "list_failed", "objects": 0}
        oids = sorted({str(entries[r]["object_id"]) for r in rels if entries[r].get("object_id")} | listed)
        for oid in oids:
            try:
                code, _ = api.call("DELETE", "/v1/objects/" + oid)
            except CS.Offline:
                return {"ok": False, "error": "offline", "objects": oids.index(oid)}
            except Exception:  # noqa: BLE001 (a refused or failed answer keeps every file)
                return {"ok": False, "error": "server", "objects": oids.index(oid)}
            if code not in (200, 204, 404, 410):
                return {"ok": False, "error": "server", "status": code, "objects": oids.index(oid)}
        # read the list again: success only when nothing of the call is left (a revision an upload added meanwhile
        # would show here; the copy's run lock held above keeps this PC's own uploads of the copy out until the end)
        again = _call_objects(api, sid, root, k, uid)
        if again is None:
            return {"ok": False, "error": "list_failed", "objects": len(oids)}
        if again:
            return {"ok": False, "error": "server_left", "objects": len(oids), "left": len(again)}
        if rels:
            try:
                with man.txn() as doc:
                    for r in rels:
                        doc["entries"].pop(r, None)
                    man.save(doc)
            except Exception:  # noqa: BLE001 (the objects are gone, the files stay listed; the next run finishes)
                return {"ok": False, "error": "busy", "objects": len(oids)}
        # the files: every other file first, the visible files of the call folder (the transcript) last, so a locked
        # file keeps the call in the list and a second Delete everywhere finishes (the server answers 410 or nothing)
        chosen = F.select(md)["files"]
        top = [f for f in chosen if Path(f).parent == md.parent]
        rest = sorted((f for f in chosen if f not in top), key=lambda f: Path(f).parent.name != "video")
        first = F.delete(md, files=rest, trash=trash or F.recycle) if rest else None
        if first is not None and not first["ok"]:
            return {**first, "stage": "files", "objects": len(oids), "entries": len(rels)}
        files = F.delete(md, files=top, trash=trash or F.recycle)
        if not files["ok"]:
            files["stage"] = "files"
        if first is not None:
            files["moved"] = files.get("moved", 0) + first.get("moved", 0)
            if files.get("state") == "already_gone" and first.get("moved"):
                files["state"] = "deleted"
    if files["ok"]:
        W.forget_call(data, str(p.get("slug") or ""), md.name)
    return {**files, "objects": len(oids), "entries": len(rels)}


def verify_of(key: str) -> Optional[Callable]:
    """G8: the worker's keyed hash of a file, for `Workspace(verify=...)`; None without a valid key (nothing goes)."""
    import base64
    from .sx3 import crypto
    try:
        k = base64.b64decode(key or "", validate=True)
    except ValueError:
        return None
    if len(k) != 32:
        return None

    def same(path, e) -> bool:
        with open(path, "rb") as f:
            return crypto.hmac_plain_stream(f, k) == e.get("hmac_plain")
    return same


def active_calls(data: Path) -> list:
    """G8: the transcripts that must stay on this PC now: the call that may still be continued (60 minutes)."""
    import datetime as dt
    from . import resumable_call
    try:
        o = resumable_call.offer(Path(data), dt.datetime.now())    # local time, as the call loop writes it
    except Exception:
        return []
    return [o["file"]] if o and o.get("file") else []


def offer_unreadable(data: Path) -> bool:
    """The record of the call that may be continued is there and cannot be read: which call it is, nobody can say."""
    from . import resumable_call
    return resumable_call._path(Path(data)).exists() and resumable_call.load(Path(data)) is None


def _call_running(data: Path) -> bool:
    from .evidence import app as EA
    try:
        return bool(EA.call_active(Path(data) / "state" / "ai-state.json") or W.live_call(data))
    except Exception:
        return True                                         # unsure: the transcript waits, as during a call


def leave_m2(data: Path, p: dict) -> Optional[str]:
    """Review of 18e09be9: before a check or a switch away from M2, the project's workspace files the manifest does
    not know yet are registered (so `pending_here` sees them), and a call there that is not done yet refuses it
    (`workspace_m2.unfinished`). The reason, or None. A file that cannot be registered refuses as `pending_unknown`."""
    r = W.register_project(data, p, active=recording_calls(data))
    if not r.get("ok"):
        return "pending_unknown"
    return W.unfinished(data, p, active_calls(data))


def recording_calls(data: Path) -> list:
    """G8: the transcripts the crash scan must not register yet: the offered call while a call runs (Continue call
    records into it). An ended call whose offer is open is registered (its notes come after the first register);
    only its wipe waits for the offer (`active_calls`, `workspace_m2.hold_of`)."""
    return active_calls(data) if _call_running(data) else []


CALL_RESTS = (".md", ".app.md")


def project_calls(root) -> List[Path]:
    """The transcripts of a project's calls, both layouts (call_layout.files), preparations left out."""
    from . import call_layout as CL
    out = []
    for f in CL.files(Path(root) / "live"):
        m = CL.parse(f.name)
        if m and not m["prep"] and m["rest"] in CALL_RESTS and f.is_file():
            out.append(f)
    return out


def _no_record(root: Path, t: Path) -> bool:
    from .sx3 import host as H
    return H.server_call_id(root, t.relative_to(root).as_posix()) is None


def unsynced_calls(data: Path, p: dict) -> int:
    """How many of the project's calls a move would send first (no server record, not hidden)."""
    from . import task_flow
    root = Path(p.get("root") or p.get("path") or "")
    return sum(1 for t in project_calls(root) if _no_record(root, t) and not task_flow.hidden_call(data, t))


def sync_workspace(api, api_url: str, data: Path, p: dict, conditions=None, sync=None) -> Dict[str, str]:
    """QA live (0.36.1, 53ddc1eb): a call a quit left in the workspace before its first sync has no server record, so
    the engine holds its files as `call_not_synced` on every pass and nothing else ever made the record. Each pass
    after a call and at start makes it first, for the calls of this project's workspace only; a call that may still
    continue or whose transcript is still being finished waits (as `presync`: the record is never made for a hidden
    call). Nothing is asked of the server while a pass is paused. Returns {transcript name: why} as presync does."""
    d = W.project_dir(data, p)
    return _sync_first(api, api_url, data, p, d, W.transcripts(d), conditions, sync)


def _sync_first(api, api_url: str, data: Path, p: dict, root: Path, calls: list, conditions, sync) -> Dict[str, str]:
    try:
        if conditions and pause_reason_of(conditions() or {}):
            return {}
    except Exception:                                           # as Watch.now: an unread condition pauses nothing
        pass
    tails = W.finishing_names(data)
    wait = active_calls(data) + [str(t) for t in calls if tails is None or t.name in tails]
    return presync(api, api_url, data, p, active=wait, sync=sync, root=root, calls=calls)


def unfinished_calls(data: Path, p: dict) -> List[str]:
    """The stems of the calls in an M3 project's folder that are not done on this PC (`workspace_m2.hold_of`'s rule: may
    still be continued, the transcript is being finished, the notes or the rating are owed): they are sent, and join
    the read-only copy only when done, so nothing Pacenote still writes meets a read-only file. A read-only transcript
    is in the copy already; it is not done when this PC still has work for it (an earlier version marked it too soon).
    Its rating does not count: a call another computer recorded may wait for its own there."""
    root = Path(p.get("root") or p.get("path") or "")
    act = {os.path.normcase(os.path.abspath(str(a))) for a in active_calls(data)}
    tails = W.finishing_names(data)
    out = []
    for t in project_calls(root):
        try:
            wait = tails is None or t.name in tails or os.path.normcase(os.path.abspath(str(t))) in act \
                or W.notes_pending(data, t) or (os.access(t, os.W_OK) and W.judge_pending(t))
        except (OSError, ValueError):
            wait = True
        if wait:
            out.append(W.stem_of(t))
    return sorted(set(out))


class CopyHold:
    """QA live (c0c67962): which files of the project folder may join the read-only copy (M3). A call began while a pass
    was sending; the pass had listed the unfinished calls before that, sent the new call's first files and made them
    read-only, so the tips engine died on its first line and the call had no tips.
    The rule names the calls that are done, never the ones that are not: a file of a call joins only when the call was
    done when the step began (`done`, made before the long work) and still is when it is asked. A call the list does
    not know, or a list that cannot be read, stays writable and joins on a later pass. A file of no call is not held."""

    OLD_S = 86400.0                                             # leftovers of a call whose transcript is gone

    def __init__(self, data: Path, p: dict) -> None:
        self.data, self.p, self.root = data, p, Path(p.get("root") or p.get("path") or "")
        self.began = time.time()
        try:
            self.there = self._keys()                           # the calls with a transcript when the step began
            self.done = self.there - self.open_now()
        except Exception:
            self.there = self.done = None                       # not known: no file of a call joins in this step

    def _keys(self) -> set:
        from . import call_layout as CL
        return {CL.parse(t.name)["key"] for t in project_calls(self.root)}

    def open_now(self) -> set:
        """The keys of the folder's calls that are not done: unfinished, or written to since the running call began."""
        from . import call_layout as CL
        if offer_unreadable(self.data):
            raise ValueError("resumable-call.json")
        out = {CL.parse(s + ".md")["key"] for s in unfinished_calls(self.data, self.p)}
        since = W.call_since(self.data)
        return out | {CL.parse(t.name)["key"] for t in project_calls(self.root) if W.written_since(t, since)}

    def now(self) -> "HoldNow":
        try:
            return HoldNow(self, self.open_now(), W.call_since(self.data))
        except Exception:
            return HoldNow(self, None, None)


class HoldNow:
    """`CopyHold` at one moment. `hold(rel)`: the file stays out of the copy. `is_open(rel)`: its call is known here and not
    done, so a file of it that the copy already has is given back (an earlier version marked it, or Continue call)."""

    def __init__(self, of: CopyHold, opened: Optional[set], since: Optional[float]) -> None:
        self.of, self.opened, self.since = of, opened, since

    @staticmethod
    def _key(rel: str) -> Optional[str]:
        from . import call_layout as CL
        m = CL.parse(rel.rsplit("/", 1)[-1])
        return m["key"] if m and not m["prep"] else None

    def _continued(self, k: Optional[str]) -> bool:
        """Read now, file by file: Continue call may be pressed in the middle of a long check."""
        return k is not None and any(self._key(Path(a).name) == k for a in active_calls(self.of.data))

    def is_open(self, rel: str) -> bool:
        k = self._key(rel)
        return self.opened is not None and k in self.opened or self._continued(k)

    def keep(self, rel: str) -> bool:
        """For the check and the catch-up: a file neither replaced nor made read-only. With a list that cannot
        be read, that is every file of a call."""
        if self._key(rel) is None:
            return False
        return self.opened is None or offer_unreadable(self.of.data) or self.is_open(rel)

    def hold(self, rel: str) -> bool:
        k, f = self._key(rel), self.of.root / rel
        if k is None:
            return W.written_since(f, self.since)
        if self.opened is None or k in self.opened or self._continued(k) or W.written_since(f, self.since):
            return True
        if self.of.done is None:
            return True
        if k in self.of.there:
            return k not in self.of.done
        try:                                                    # no transcript when the step began
            return f.stat().st_mtime > self.of.began - self.of.OLD_S
        except OSError:
            return True


def sync_copy(api, api_url: str, data: Path, p: dict, conditions=None, sync=None) -> Dict[str, str]:
    """`sync_workspace` for the calls in an M3 project's folder: a call with no server record gets one first."""
    root = Path(p.get("root") or p.get("path") or "")
    return _sync_first(api, api_url, data, p, root, project_calls(root), conditions, sync)


def presync(api, api_url: str, data: Path, p: dict, active=(), sync=None, http=None, root=None, calls=None) -> Dict[str, str]:
    """G8: before a confirmed move (M1 > M2 or M3) the project's calls with no server record get one, as the move
    uploads a call's files only under its record (host.server_call_id). The project's "Sync to Pacenote server" is
    never turned on: the call sync gets the switch on in memory only. A hidden call, a call marked not to sync, another
    account's call and a call that may still continue are left as they are. Returns {transcript name: why} for every
    call still without a record; nothing is removed here. `root` and `calls`: the workspace's (`sync_workspace`)."""
    from . import task_flow
    sync = sync or CS.sync_call
    root = Path(root or p.get("root") or p.get("path") or "")
    act = {os.path.normcase(os.path.abspath(str(a))) for a in active or ()}
    left: Dict[str, str] = {}
    for t in project_calls(root) if calls is None else calls:
        if not _no_record(root, t):
            continue
        if task_flow.hidden_call(data, t):
            left[t.name] = "hidden"
            continue
        if os.path.normcase(os.path.abspath(str(t))) in act:
            left[t.name] = "active"
            continue
        kw: Dict[str, Any] = {"data": data, "sx3": True}
        if http is not None:
            kw["http"] = http
        try:
            r = sync(str(t), dict(p, serverSync=True), getattr(api, "session", None), api_url, **kw)
        except Exception as e:                                  # one call never stops the others
            r = {"outcome": "error", "error": type(e).__name__}
        if _no_record(root, t):
            out = r.get("outcome")
            left[t.name] = str(out if out not in (None, "done") else r.get("error") or "not_synced")
    return left


# ---------------------------------------------------------------- what the project's storage card says after a restart
# QA live (53ddc1eb): a move the app's exit had cut said nothing on the next start, and files that wait for the server
# were named in the log only. `state/storage-status.json`: {slug: {"move": {from, to, pid}, "waiting": {files, held}}}.
STATUS = "storage-status.json"


def _status_read(data: Path) -> dict:
    try:
        d = json.loads((Path(data) / "state" / STATUS).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def status_set(data: Path, slug: str, key: str, value: Optional[dict]) -> None:
    """Never fatal: a status that cannot be written changes nothing of the move."""
    from . import filelock
    f = Path(data) / "state" / STATUS
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with filelock.locked(str(f) + ".lock", timeout=5) as got:
            if got is None:
                return
            d = _status_read(data)
            row = d[slug] if isinstance(d.get(slug), dict) else {}
            if row.get(key) == value:
                return
            row = {**row, key: value} if value is not None else {k: v for k, v in row.items() if k != key}
            d = {k: v for k, v in {**d, slug: row}.items() if v}
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, f)
    except OSError:
        pass


def move_begin(data: Path, slug: str, cur: str, to: str) -> None:
    status_set(data, slug, "move", {"from": cur, "to": to, "pid": os.getpid()})


def move_end(data: Path, slug: str, out: dict) -> None:
    """Done, or refused before anything began: nothing is left to continue. Any other end stays, to be continued."""
    a = out.get("answer") or {}
    if out.get("ok") or a.get("state") == "refused" or a.get("reason") == "plan_changed" or a.get("code") == "plan_changed":
        status_set(data, slug, "move", None)


def waits_note(data: Path, slug: str, out: dict) -> None:
    n = int((out.get("waiting") or {}).get("files") or 0)
    status_set(data, slug, "waiting", {"files": n} if n else None)


def status_of(data: Path, slug: str, mode: str) -> dict:
    from . import filelock
    row = _status_read(data).get(slug)
    row = row if isinstance(row, dict) else {}
    m = row.get("move") if isinstance(row.get("move"), dict) else None
    if m and (m.get("to") not in MODES or m.get("to") == mode or m.get("from") != mode):
        m = None
    if m and isinstance(m.get("pid"), int) and filelock.pid_alive(m["pid"]):
        m = None                                                # it runs right now
    w = row.get("waiting") if isinstance(row.get("waiting"), dict) and mode != "local" else {}
    return {"mode": mode, "move_to": m["to"] if m else None, "waiting": int((w or {}).get("files") or 0)}


def local_step(data: Path, slug: str, op: str, args: dict) -> dict:
    from . import projects
    p = projects.Registry(data).by_slug(slug)
    if p is None:
        return {"ok": False, "error": "unknown_project"}
    if op == "exclusions":
        return L.edit_exclusions(data, slug, args, mode_of(p), str(p.get("root") or p.get("path") or ""))
    if op == "status":
        return {"ok": True, **status_of(data, slug, mode_of(p))}
    if op == "move_drop":
        status_set(data, slug, "move", None)
        return {"ok": True}
    if op == "own_keep":
        return {"ok": True, **L.keep(data, slug, args.get("rel"))}
    if op == "notice_dismiss":
        return {"ok": True, **L.dismiss(data, slug, args.get("file"))}
    return {"ok": True, "mode": mode_of(p), **L.view(data, slug)}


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
        req = shell_access.read_request()
    except ValueError:
        req = {}
    if isinstance(req, dict) and req.get("op") == "mint":    # the shell keeps the key; this is only its first value
        import base64
        res = {"ok": True, "key": base64.b64encode(os.urandom(32)).decode("ascii")}
    elif not isinstance(req, dict) or req.get("op") not in OPS:
        res = {"ok": False, "error": "unknown op"}
    elif req.get("op") in NO_SESSION_OPS:                       # offline: runs signed out too, the shell sends no session
        res = step(None, req, a.api, emit=emit)
    else:
        res = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r, a.api, emit=emit, conditions=windows_conditions(support())))
    res["done"] = True
    emit(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
