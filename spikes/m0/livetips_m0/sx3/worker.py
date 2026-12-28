"""SX3 worker (PB-122-int-E, integration decision D1): `python -u -m livetips_m0.sx3.worker`, one per app run.

Protocol v1, one JSON object per line (docs/specs/PB-122-int-integration.md section 3; LiveTipsCore/SX3Engine.swift).
stdin carries the app's ops, stdout carries only the worker's JSON events (anything else printed goes to stderr), and
nothing secret is ever written to either: the session token and the dedup key arrive only in `hello` and `token`, are
held in memory and never echoed, and error events carry a code and an exception class name, never a server body, a
URL or a key.

    first line   hello{v, api, token, dedup_key}  -> ready{v}
    control      token{token}, pause{reason}, resume, stop, mode_ack{project, mode, ok}, fetched{id, ref, path, project}
                 (applied at once, also while an op runs)
    work         start, delete_plan, delete_apply, switch_plan, switch, upload_pending, fetch, mirror_check,
                 mirror_sweep, graph_upload, graph_backfill (run one after another; every answer carries the op's `id`)

The graph (PB-285): an op that names `org_id` (the server organization) and `uid` (the project's evidence store) switches
the project's graph on; both are kept under `sx3/<project>/graph.json`. Then the verify before a flip also moves the local
graph to the server and checks its counts, `upload_pending` follows the calls' files with the graph, `start` queues the
90-day backfill once the move is done, and `graph_upload` / `graph_backfill` can be asked for directly. Events: `graph`
(counts and codes of one pass) and `graph_progress` (phase, calls_done, calls_total), never a text of a call.

A 401 emits `need_token` and waits for a `token` op, then the op runs again (every op is resumable). `sx3_not_enabled`
and network errors become `error` events and the worker keeps running. A kill at any point is safe: every module keeps
its state in an atomic manifest under `LT_SUPPORT_DIR/sx3/<project>/`, and the same op sent again resumes.

Optional `hello` fields (tests and the smoke run): `retry` {attempts, base_delay, poll_attempts, poll_delay},
`verify_poll_s`, `verify_wait_s`, `ack_timeout_s`, `token_timeout_s`, `fetch_wait_s`. None of them carries a secret.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import api as A
from . import inventory as INV
from .host import FolderMissing, Session, decode_dedup_key, engine_mode, wire_mode
from .migrate import EVENT_BAD_METADATA, EVENT_NEEDS_FETCH, SOURCE_ARCHIVE, pause_reason
from .mirror import EVENT_RESTORED, MirrorResult
from .switch import M1, M2, M3, PH_DONE, PH_FLIPPED
from .transfer import RetryPolicy
from .workspace import CONFIRMED, ManifestError

PROTOCOL = 1
LOOPBACK = ("127.0.0.1", "localhost", "::1")
WORK_OPS = ("start", "delete_plan", "delete_apply", "switch_plan", "switch", "upload_pending", "fetch", "mirror_check",
            "mirror_sweep", "graph_upload", "graph_backfill", "copy_catch_up", "copy_upload")
_PAUSE = {"call": {"call_active": True}, "metered": {"metered": True},
          "battery": {"battery_percent": 0, "on_battery": True}}


class _Stopping(Exception):
    pass


class NeedToken(Exception):
    """The server said 401: ask the app for a fresh token, then run the op again."""


def _words(mig, r) -> tuple:
    """PB-438: (reason, counts) of a stopped move for the window's words (`migrate.report`). The call names go only
    to the app on stdout, never to a log line."""
    rep = dict(mig.report(r))
    return rep.pop("reason") or "incomplete", rep


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, f))


def api_base_ok(base: Any) -> Optional[bool]:
    """None: refused. True: http on loopback (a local test server, storage over http allowed). False: https."""
    if not isinstance(base, str):
        return None
    u = urllib.parse.urlsplit(base)
    if u.scheme == "https" and u.hostname:
        return False
    if u.scheme == "http" and u.hostname in LOOPBACK:
        return True
    return None


class Worker:
    def __init__(self, stdin, stdout, support: Optional[str]):
        self._in = stdin
        self._out = stdout
        self._out_lock = threading.Lock()
        self.support = support
        self._token = ""
        self._token_lock = threading.Lock()
        self._token_event = threading.Event()
        self._paused: Optional[str] = None
        self._graph_owed: set = set()                           # PB-279: files confirmed in a pass a pause ended
        self._resumed = threading.Event()
        self._stopping = threading.Event()
        self._acks: Dict[str, dict] = {}
        self._ack_cond = threading.Condition()
        self._fetched_event = threading.Event()
        self._jobs: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._bf_lock = threading.Lock()
        self._bf_queued: set = set()                             # projects with a graph_backfill in the queue or running
        self._problems: set = set()                              # seen by the API observer during the op in hand
        self._problems_lock = threading.Lock()
        self.session: Optional[Session] = None
        self._last_project: Optional[dict] = None
        self.ack_timeout = 60.0
        self.token_timeout = 120.0
        self.verify_poll = 30.0
        self.verify_wait = 1800.0
        self.fetch_wait = 1800.0

    # ---- output --------------------------------------------------------------------------------------------------

    def emit(self, event: str, **fields: Any) -> None:
        line = json.dumps(dict(event=event, **fields), separators=(",", ":"), default=str)
        with self._out_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def error(self, code: str, message: str = "", **fields: Any) -> None:
        self.emit("error", code=code, message=message[:200], **fields)

    # ---- secrets -------------------------------------------------------------------------------------------------

    def token(self) -> str:
        with self._token_lock:
            return self._token

    def _set_token(self, t: Any) -> None:
        if isinstance(t, str) and t:
            with self._token_lock:
                self._token = t
            self._token_event.set()

    def _wait_token(self) -> bool:
        """Ask for a fresh token and wait for it. False on timeout or stop."""
        self._token_event.clear()
        self.emit("need_token")
        end = time.time() + self.token_timeout
        while not self._stopping.is_set():
            if self._token_event.wait(min(0.5, max(0.0, end - time.time()))):
                with self._problems_lock:
                    self._problems.discard("unauthorized")
                return True
            if time.time() >= end:
                return False
        return False

    # ---- what the API saw (engine modules turn an exception into "unknown"; the worker must still act on it) ------

    def _observe(self, err: Exception) -> None:
        code = ("unauthorized" if isinstance(err, A.Unauthorized) else "not_enabled" if isinstance(err, A.NotEnabled)
                else "offline" if isinstance(err, A.NetworkError) else None)
        if code:
            with self._problems_lock:
                self._problems.add(code)

    def _problem_check(self, op: dict, degraded: bool) -> None:
        """Before an answer: a 401 seen anywhere asks for a token and runs the op again; not-enabled is an error; a
        missing answer is reported when the result is worse because of it."""
        with self._problems_lock:
            seen = set(self._problems)
            self._problems.discard("offline")
        if "unauthorized" in seen:
            raise NeedToken()
        if "not_enabled" in seen:
            raise A.NotEnabled(503, "not_enabled", "sx3_not_enabled", "")
        if degraded and "offline" in seen:
            self.error("offline", "the server cannot be reached", id=op.get("id"))

    # ---- hello ---------------------------------------------------------------------------------------------------

    def hello(self, op: Any) -> bool:
        if not isinstance(op, dict) or op.get("op") != "hello":
            self.error("no_hello", "the first line must be hello")
            return False
        if op.get("v") != PROTOCOL:
            self.error("bad_version", "protocol version {} is not supported".format(PROTOCOL))
            return False
        insecure = api_base_ok(op.get("api"))
        if insecure is None:
            self.error("bad_api", "the server base must be https")
            return False
        key = decode_dedup_key(op.get("dedup_key"))
        if key is None:
            self.error("bad_dedup_key", "the dedup key must be 32 bytes in base64")
            return False
        if not self.support or not os.path.isabs(self.support):
            self.error("no_support", "LT_SUPPORT_DIR is not set")
            return False
        self._set_token(op.get("token"))
        r = op.get("retry") if isinstance(op.get("retry"), dict) else {}
        d = RetryPolicy()
        retry = RetryPolicy(attempts=int(_num(r.get("attempts"), 1, 6, d.attempts)),
                            base_delay=_num(r.get("base_delay"), 0, 30, d.base_delay), max_delay=d.max_delay,
                            poll_attempts=int(_num(r.get("poll_attempts"), 1, 10, d.poll_attempts)),
                            poll_delay=_num(r.get("poll_delay"), 0, 10, d.poll_delay))
        self.verify_poll = _num(op.get("verify_poll_s"), 0.01, 300, self.verify_poll)
        self.verify_wait = _num(op.get("verify_wait_s"), 0, 7200, self.verify_wait)
        self.ack_timeout = _num(op.get("ack_timeout_s"), 0.1, 600, self.ack_timeout)
        self.token_timeout = _num(op.get("token_timeout_s"), 0.1, 600, self.token_timeout)
        self.fetch_wait = _num(op.get("fetch_wait_s"), 0, 7200, self.fetch_wait)
        api = A.SX3Api(op["api"], A.UrllibTransport(), self.token, user_agent="Pacenote-SX3-worker",
                       allow_insecure_storage=insecure)
        api.observer = self._observe
        self.session = Session(api, key, self.support, retry=retry, set_mode=self.set_mode)
        self.emit("ready", v=PROTOCOL)
        return True

    # ---- control ops (reader thread) -----------------------------------------------------------------------------

    def _control(self, op: dict) -> bool:
        """Apply a control op at once. False: not a control op (it goes to the job queue)."""
        name = op.get("op")
        if name == "token":
            self._set_token(op.get("token"))
        elif name == "pause":
            self._paused = str(op.get("reason") or "call")
            self._resumed.clear()
        elif name == "resume":
            self._paused = None
            self._resumed.set()
        elif name == "stop":
            self._stopping.set()
            self._resumed.set()
            with self._ack_cond:
                self._ack_cond.notify_all()
        elif name == "mode_ack":
            with self._ack_cond:
                self._acks[str(op.get("project"))] = dict(op)
                self._ack_cond.notify_all()
        elif name == "fetched":
            self._fetched(op)
        else:
            return False
        return True

    def _fetched(self, op: dict) -> None:
        ok = False
        try:
            p = self._project_of(op if op.get("project") else (self._last_project or {}))
            ok = p.migration().fetched(str(op.get("ref") or ""), str(op.get("path") or ""))
        except Exception as e:                                   # never stops the reader
            self.error("fetched_failed", type(e).__name__, id=op.get("id"))
        self.emit("fetched", id=op.get("id"), ref=op.get("ref"), ok=ok)
        if ok:
            self._fetched_event.set()

    def reader(self) -> None:
        for raw in self._in:
            raw = raw.strip()
            if not raw:
                continue
            try:
                op = json.loads(raw)
            except ValueError:
                self.error("bad_line", "a line is not JSON")
                continue
            if not isinstance(op, dict) or not isinstance(op.get("op"), str):
                self.error("bad_line", "a line has no op")
                continue
            if op["op"] == "hello":
                self.error("hello_again", "hello is only the first line")
                continue
            if not self._control(op):
                self._jobs.put(op)
        self._stopping.set()                                     # stdin closed: the app is gone
        self._resumed.set()
        with self._ack_cond:
            self._ack_cond.notify_all()
        self._jobs.put(None)

    # ---- the mode handshake (D4) ---------------------------------------------------------------------------------

    def set_mode(self, project_id: str, mode: str) -> bool:
        """PUT the mode on the server, tell the app, wait for its ack with the value it read back."""
        wire = wire_mode(mode)
        for _ in range(2):
            try:
                self.session.api.set_project_storage(project_id, wire)
                break
            except A.Unauthorized:
                if not self._wait_token():
                    return False
            except (A.ApiError, A.NetworkError) as e:
                self.error(getattr(e, "code", "") or "offline", "the mode was not set on the server",
                           project=project_id)
                return False
        else:
            return False
        with self._ack_cond:
            self._acks.pop(project_id, None)
        self.emit("mode", project=project_id, mode=wire)
        end = time.time() + self.ack_timeout
        with self._ack_cond:
            while project_id not in self._acks and not self._stopping.is_set():
                left = end - time.time()
                if left <= 0:
                    return False
                self._ack_cond.wait(min(left, 0.5))
            ack = self._acks.pop(project_id, None)
        ok = isinstance(ack, dict) and ack.get("ok") is True and str(ack.get("mode") or "").lower() == wire
        if ok:
            self.session.save_mode(project_id, wire)
        return ok

    # ---- the job loop --------------------------------------------------------------------------------------------

    def jobs(self) -> None:
        while True:
            op = self._jobs.get()
            if op is None or self._stopping.is_set():
                return
            self.run_op(op)

    def run_op(self, op: dict) -> None:
        name = op["op"]
        oid = op.get("id")
        fn: Optional[Callable[[dict], None]] = getattr(self, "op_" + name, None) if name in WORK_OPS else None
        if fn is None:
            self.error("unknown_op", "unknown op", id=oid)
            return
        for _ in range(3):
            with self._problems_lock:
                self._problems.clear()
            try:
                fn(op)
                return
            except NeedToken:
                if not self._wait_token():
                    self.error("unauthorized", "no fresh token", id=oid)
                    self._end_failed(op, "unauthorized")
                    return
            except _Stopping:
                return
            except A.Unauthorized:
                if not self._wait_token():
                    self.error("unauthorized", "no fresh token", id=oid)
                    self._end_failed(op, "unauthorized")
                    return
            except A.NotEnabled:
                self.error("sx3_not_enabled", "SX3 is not enabled on this server", id=oid)
                self._end_failed(op, "sx3_not_enabled")
                return
            except A.NetworkError:
                self.error("offline", "the server cannot be reached", id=oid)
                self._end_failed(op, "offline")
                return
            except A.ApiError as e:
                self.error(e.code or "server_error", "{} {}".format(e.status, type(e).__name__), id=oid)
                self._end_failed(op, e.code or "server_error")
                return
            except ManifestError as e:
                self.error("manifest", type(e).__name__, id=oid)
                self._end_failed(op, "manifest")
                return
            except FolderMissing:                                # PB-438: an unmounted disk is named, not bad_op
                self.error("folder_missing", "the project folder is missing", id=oid)
                self._end_failed(op, "folder_missing")
                return
            except ValueError as e:
                self.error("bad_op", str(e)[:120], id=oid)
                self._end_failed(op, "bad_op")
                return
            except Exception as e:                               # the worker keeps running; no body, no traceback
                self.error("internal", type(e).__name__, id=oid)
                self._end_failed(op, "internal")
                return
        self.error("unauthorized", "the token was refused again", id=oid)
        self._end_failed(op, "unauthorized")

    def _end_failed(self, op: dict, reason: str) -> None:
        if op.get("op") in ("start", "switch"):
            self.emit("state", id=op.get("id"), project=op.get("project"), state="failed", reason=reason)

    def _project_of(self, op: dict):
        if self.session is None:
            raise ValueError("no hello")
        return self.session.project(str(op.get("project") or ""), op.get("root"), slug=op.get("slug"),
                                    workspace=op.get("workspace"), exclusions=op.get("exclusions"),
                                    cloud_synced=op.get("cloud_synced") is True, graph_org=op.get("org_id"),
                                    graph_uid=op.get("uid"))

    def _conditions(self) -> dict:
        if self._stopping.is_set():
            raise _Stopping()                                    # fail closed: the migration pauses, then returns
        return dict(_PAUSE.get(self._paused, {"call_active": True})) if self._paused else {}

    def _sleep(self, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            if self._stopping.is_set():
                raise _Stopping()
            time.sleep(min(0.2, max(0.0, end - time.time())))

    # ---- start (migration M1 -> M2 or M3, and its dry run) -------------------------------------------------------

    def op_start(self, op: dict) -> None:
        oid, ph = op.get("id"), self._project_of(op)
        target = engine_mode(op.get("target") or "m2")
        if target not in (M2, M3):
            raise ValueError("target must be m2 or m3")
        self._last_project = {k: op.get(k) for k in ("project", "root", "slug")}
        if op.get("dry_run"):
            inv = INV.build_inventory(ph._need_root(), ph.exclusions)
            removable = inv.removable_m2 if target == M2 and not ph.cloud_synced else None
            self.emit("dry_run", id=oid, project=ph.project_id, files=inv.upload_total.count,
                      bytes=inv.upload_total.bytes, recording_bytes=inv.recordings.bytes,
                      excluded=[{"rule": k, "files": v.count, "bytes": v.bytes} for k, v in inv.excluded.items()],
                      remove_files=removable.count if removable else 0,
                      remove_bytes=removable.bytes if removable else 0,
                      synced_folders=[str(ph.root)] if (inv.cloud or ph.cloud_synced) else [])
            return
        last = [0.0]
        mig = None

        def progress(force: bool = False) -> None:
            if not force and time.time() - last[0] < 0.2:
                return
            last[0] = time.time()
            ents = [e for e in mig.manifest.entries().values() if isinstance(e, dict)
                    and e.get("source") != SOURCE_ARCHIVE]
            done = [e for e in ents if e.get("state") == CONFIRMED]
            self.emit("progress", id=oid, project=ph.project_id, files_done=len(done), files_total=len(ents),
                      bytes_done=sum(int(e.get("size") or 0) for e in done),
                      bytes_total=sum(int(e.get("size") or 0) for e in ents))

        def events(name: str, **f: Any) -> None:
            if name == EVENT_NEEDS_FETCH:
                self.emit("needs_fetch", id=oid, project=ph.project_id, ref=f.get("rel"),
                          drive_file_id=f.get("drive_file_id"), kind=f.get("kind"))
            elif name == EVENT_BAD_METADATA:
                self.emit("log", message="unreadable call metadata: {}".format(f.get("rel")))

        mig = ph.migration(conditions=self._conditions, events=events, after_upload=progress)
        self.emit("state", id=oid, project=ph.project_id, state="running", reason=None)
        for _round in range(5):
            if not self._migrate_until_done(op, mig, progress):
                return
            self.emit("state", id=oid, project=ph.project_id, state="running", reason="finishing")
            verdict = self._verify(op, ph, mig)
            if verdict == "rerun":
                continue
            if verdict != "ready":
                return
            break
        else:
            self._fail(op, "not_settled")
            return
        if not ph.set_mode(ph.project_id, target):
            self._fail(op, "mode_not_set")
            return
        if target == M3:
            ph.switcher(M3).adopt_copy(mig, hold=self._adopt_hold(ph))
        self.emit("state", id=oid, project=ph.project_id, state="done", reason=None, mode=wire_mode(target),
                  kept_here=len(mig.kept_here()), kept_calls=mig.kept_calls())
        self._queue_backfill(ph, "{}.graph".format(oid) if oid else None)

    def _fail(self, op: dict, reason: str, **extra: Any) -> None:
        self.emit("state", id=op.get("id"), project=op.get("project"), state="failed", reason=reason, **extra)

    def _migrate_until_done(self, op: dict, mig, progress) -> bool:
        oid = op.get("id")
        while True:
            if self._stopping.is_set():
                raise _Stopping()
            self._fetched_event.clear()
            r = mig.run()
            progress(True)
            if r.status == "done":
                return True
            if r.status == "busy":
                self._fail(op, "busy")
                return False
            if r.status == "paused":
                if self._stopping.is_set():
                    raise _Stopping()
                self.emit("state", id=oid, project=op.get("project"), state="paused", reason=r.reason)
                while self._paused and not self._stopping.is_set():
                    self._resumed.wait(0.5)
                if self._stopping.is_set():
                    raise _Stopping()
                self.emit("state", id=oid, project=op.get("project"), state="running", reason=None)
                continue
            if r.status == "stopped":
                if r.reason == "unauthorized":
                    raise NeedToken()
                if r.reason == "not_enabled":
                    raise A.NotEnabled(503, "not_enabled", "sx3_not_enabled", "")
                self.error(r.reason or "stopped", "the upload stopped", id=oid)
                self._fail(op, r.reason or "stopped", pending=len(r.pending))
                return False
            if r.needs_fetch and not r.flagged and not r.refused:
                self.emit("state", id=oid, project=op.get("project"), state="running", reason="needs_fetch",
                          refs=r.needs_fetch)
                end = time.time() + self.fetch_wait
                while not self._fetched_event.wait(0.5):
                    if self._stopping.is_set():
                        raise _Stopping()
                    if time.time() >= end:
                        self._fail(op, "needs_fetch", refs=r.needs_fetch, **_words(mig, r)[1])
                        return False
                continue
            why, rep = _words(mig, r)                            # PB-438: the reason in counts, never "incomplete"
            self._fail(op, why, pending=len(r.pending), flagged=len(r.flagged), refused=len(r.refused), **rep)
            return False

    def _verify(self, op: dict, ph, mig) -> str:
        """`ready`, `rerun` (the folder changed: upload again) or `failed` (state event sent)."""
        end = time.time() + self.verify_wait
        while True:
            v = mig.verify(ph.status, ph.graph_counts_match)
            if v.ready:
                return "ready"
            with self._problems_lock:
                seen = set(self._problems)
                self._problems.discard("offline")
            if "not_enabled" in seen:
                raise A.NotEnabled(503, "not_enabled", "sx3_not_enabled", "")
            if "unauthorized" in seen:                          # the token expired while the read-back runs
                if not self._wait_token():
                    self._fail(op, "unauthorized")
                    return "failed"
                continue
            codes = sorted({b.split(":", 1)[0] for b in v.blockers})
            if any(c in ("second_scan_found_changes", "pending") for c in codes):
                return "rerun"
            waitable = {"not_verified", "awaiting_read_back", "status_unknown", "busy"}
            if not set(codes) <= waitable or time.time() >= end:
                self._fail(op, codes[0] if codes else "not_verified", blockers=codes)
                return "failed"
            self._sleep(self.verify_poll)

    # ---- local delete (M2) ---------------------------------------------------------------------------------------

    @staticmethod
    def _mode_of(ph, op: dict) -> Optional[str]:
        """The mode the app acked for the project (D4), else the op's own `mode`; None: unknown, the op is refused."""
        return ph.acked_mode() or engine_mode(op.get("mode"))

    def op_delete_plan(self, op: dict) -> None:
        ph = self._project_of(op)
        mode = self._mode_of(ph, op)
        if mode is None:
            self.emit("delete_plan", id=op.get("id"), project=ph.project_id, plan_id=None, files=0, bytes=0,
                      now_files=0, now_bytes=0, waiting=0, kept=0, blockers=["mode_unknown"])
            return
        plan = ph.local_delete(mode).plan()
        self._problem_check(op, bool(plan.blockers))
        self.emit("delete_plan", id=op.get("id"), project=ph.project_id, plan_id=plan.plan_id,
                  files=plan.confirm_count, bytes=plan.confirm_size, now_files=plan.count, now_bytes=plan.size,
                  waiting=len(plan.waiting), kept=len(plan.kept),
                  blockers=sorted({b.split(":", 1)[0] for b in plan.blockers}))

    def op_delete_apply(self, op: dict) -> None:
        ph = self._project_of(op)
        mode = self._mode_of(ph, op)
        if mode is None:
            self.emit("deleted", id=op.get("id"), project=ph.project_id, status="blocked", files=0, bytes=0,
                      waiting=0, blockers=["mode_unknown"])
            return
        ld = ph.local_delete(mode)
        sizes = {r: int(e.get("size") or 0) for r, e in ld.m.manifest.entries().items() if isinstance(e, dict)}
        res = ld.apply(op.get("plan_id") or None)
        if not res.deleted:
            self._problem_check(op, bool(res.blockers))
        self.emit("deleted", id=op.get("id"), project=ph.project_id, status=res.status, files=len(res.deleted),
                  bytes=sum(sizes.get(r, 0) for r in res.deleted), waiting=len(res.waiting),
                  blockers=sorted({b.split(":", 1)[0] for b in res.blockers}))

    # ---- switches (M2 <-> M3, back to M1) ------------------------------------------------------------------------

    @staticmethod
    def _plan_id(plan) -> str:
        return hashlib.sha256(json.dumps([plan.kind, plan.count, plan.size, sorted(plan.expired),
                                          sorted(plan.changed)]).encode("utf-8")).hexdigest()

    def _switch_plan(self, op: dict):
        ph = self._project_of(op)
        frm, to = engine_mode(op.get("from")), engine_mode(op.get("to"))
        if frm is None or to is None:
            raise ValueError("from and to must be m1, m2 or m3")
        sw = ph.switcher(frm)
        plan = sw.plan(to)
        if to == M1 and frm != M1:
            why = sw._refusal()
            if why:
                plan.blockers.append(why)
        return ph, sw, frm, to, plan

    def op_switch_plan(self, op: dict) -> None:
        ph, _sw, _frm, _to, plan = self._switch_plan(op)
        self._problem_check(op, bool(plan.blockers))
        self.emit("switch_plan", id=op.get("id"), project=ph.project_id, plan_id=self._plan_id(plan),
                  files=plan.count, bytes=plan.size, expired=len(plan.expired), changed=len(plan.changed),
                  blockers=sorted(set(plan.blockers)))

    def op_switch(self, op: dict) -> None:
        oid = op.get("id")
        ph, sw, frm, to, plan = self._switch_plan(op)
        state = sw._sw()
        resuming = state.get("to") == to and state.get("phase") not in (None, PH_DONE)
        if to == M1 and state.get("to") == M1 and state.get("phase") == PH_FLIPPED and frm != M1:
            frm = M1                                             # acked M1 already: only the server delete is left
        if not resuming and op.get("plan_id") != self._plan_id(plan):
            self._fail(op, "plan_changed")
            return
        done = [0]

        def on_download() -> None:
            done[0] += 1
            self.emit("progress", id=oid, project=ph.project_id, files_done=done[0], files_total=plan.count,
                      bytes_done=0, bytes_total=plan.size)

        def before_object() -> bool:
            """PB-279: between objects, never inside one. Same events as `start`; the run lock stays held (a mirror
            op for this project answers busy meanwhile, as during any switch); a stop ends the wait."""
            if self._stopping.is_set():
                raise _Stopping()
            why = pause_reason(self._conditions)                 # the one rule: an unreadable condition pauses too
            if why is None:
                return False
            self.emit("state", id=oid, project=ph.project_id, state="paused", reason=why)
            while not self._stopping.is_set() and pause_reason(self._conditions) is not None:
                self._resumed.wait(0.5)
            if self._stopping.is_set():
                raise _Stopping()
            self.emit("state", id=oid, project=ph.project_id, state="running", reason=None)
            return True

        sw = ph.switcher(frm, on_download=on_download, before_object=before_object)
        self.emit("state", id=oid, project=ph.project_id, state="running", reason=None)
        if to == M3 and frm == M2:
            res = sw.to_copy()
        elif to == M2 and frm == M3:
            res = sw.to_server()
        elif to == M1:
            res = sw.to_local()
        else:
            self._fail(op, "bad_switch")
            return
        self._problem_check(op, res.status != "done")
        extra = dict(status=res.status, blockers=sorted(set(res.blockers)), written=len(res.written),
                     removed=len(res.removed), expired=len(res.expired), conflicts=len(res.conflicts),
                     failed=len(res.failed), kept=len(res.kept), aside=len(res.aside),
                     deleted_on_server=len(res.deleted_on_server))
        if res.status == "done":
            if to == M1:
                ph.retire_migration()
            self.emit("state", id=oid, project=ph.project_id, state="done", reason=None, mode=wire_mode(to), **extra)
        else:
            self._fail(op, res.reason or res.status, **extra)

    # ---- the per-call upload (D6) and the prep download (D8) -----------------------------------------------------

    def op_upload_pending(self, op: dict) -> None:
        ph = self._project_of(op)
        if not op.get("workspace"):
            raise ValueError("workspace is required")
        ph.pending_conditions = self._conditions                 # PB-279: the pass reads the pauses before each file
        ph.workspace_hold = getattr(self, "workspace_hold", None)  # G8 (Windows): calls kept although confirmed
        r = ph.upload_pending(op["workspace"])
        if self._stopping.is_set():
            raise _Stopping()                                    # a stop ends the pass; a pause is not an answer then
        if r.get("stopped") == "unauthorized":
            raise NeedToken()
        if r.get("stopped") == "not_enabled":
            raise A.NotEnabled(503, "not_enabled", "sx3_not_enabled", "")
        reported = True
        try:
            self.session.api.report_pending(ph.project_id, r["files"], r["calls"], r["oldest"])
        except A.Unauthorized:
            raise NeedToken()
        except (A.ApiError, A.NetworkError):
            reported = False                                    # the next pass reports again
        self.emit("pending", id=op.get("id"), project=ph.project_id, files=r["files"], calls=r["calls"],
                  confirmed=r["confirmed"], oldest=r["oldest"], reported=reported,
                  **({"paused": r["paused"]} if r.get("paused") else {}))
        if r.get("paused"):
            # PB-279: a pause (call, battery, metered network) is an answer, not an error. The app asks again when it ends
            # (and every 5 minutes); the graph of files confirmed before the pause follows in that pass, not now.
            if r.get("confirmed"):
                self._graph_owed.add(ph.project_id)
            return
        if r.get("stopped"):
            self.error("offline" if r["stopped"] == "offline" else r["stopped"], "files stay pending",
                       id=op.get("id"))
        else:
            if r.get("confirmed") or ph.project_id in self._graph_owed:
                self._graph_owed.discard(ph.project_id)
                self._graph_after(op, ph)
            # a backfill that never ran (the store was busy, the app closed before it started, the project moved before
            # PB-285) or stopped (the allowance, a call) is queued again by every upload pass until it is done
            self._queue_backfill(ph, None)

    # ---- the graph (PB-285): the call's graph after its files, the backfill, the migration check ---------------------

    def _graph_report(self, op: dict, ph, res: dict) -> None:
        ov = res.get("overrides") or {}
        self.emit("graph", id=op.get("id"), project=ph.project_id, phase="upload", status=res.get("status"),
                  verified=bool(res.get("verified")), pending=len(res.get("pending") or []),
                  rejected=len(res.get("rejects") or []), mismatched=len(res.get("mismatches") or []),
                  overrides_sent=ov.get("sent", 0), overrides_pending=ov.get("pending", 0),
                  overrides_unplaced=ov.get("unplaced", 0), unmapped=len(res.get("unmapped") or []))

    def op_graph_upload(self, op: dict) -> None:
        ph = self._project_of(op)
        g = ph.graph()
        if g is None:
            raise ValueError("org_id and uid are required")
        if op.get("config_only") is True:                        # the app tells the worker which graph a project has
            self.emit("graph", id=op.get("id"), project=ph.project_id, phase="config", status="configured")
            return
        res = g.delta()
        self._problem_check(op, bool(res.get("pending")) or not res.get("ok"))
        self._graph_report(op, ph, res)

    def _graph_after(self, op: dict, ph) -> None:
        """After a call's files: its graph follows (D6 pending manifest, then the confirm, then the ingest). A failure here
        never fails the upload op: the graph is sent again by the next pass."""
        g = ph.graph()
        if g is None or not g.has_store():
            return
        self._problem_check(op, False)                           # a 401 seen during the files' upload is handled first
        try:
            res = g.delta()
        except (A.Unauthorized, A.NotEnabled):
            raise
        except (A.ApiError, A.NetworkError, OSError) as e:
            self.error("graph_failed", type(e).__name__, id=op.get("id"))
            return
        self._problem_check(op, False)
        self._graph_report(op, ph, res)

    def _queue_backfill(self, ph, oid: Optional[str]) -> None:
        """Queue the 90-day backfill of a project on the server (M2 or M3 acked) whose backfill is not done yet. Once per
        project in the queue; a project in M1 never gets it (no AI read before the move)."""
        if ph.acked_mode() not in (M2, M3):
            return
        g = ph.graph()
        if g is None or g.backfill_state().get("state") == "done" or not g.has_store():
            return
        with self._bf_lock:
            if ph.project_id in self._bf_queued:
                return
            self._bf_queued.add(ph.project_id)
        self._jobs.put({"op": "graph_backfill", "id": oid or "graph-{}".format(int(time.time())),
                        "project": ph.project_id, "root": str(ph.root) if ph.root else None})

    def op_graph_backfill(self, op: dict) -> None:
        oid = op.get("id")
        try:
            ph = self._project_of(op)
            g = ph.graph()
            if g is None:
                raise ValueError("org_id and uid are required")

            def progress(d: dict) -> None:
                self.emit("graph_progress", id=oid, project=ph.project_id, phase="backfill", **d)

            res = g.backfill(progress=progress, settings=op.get("settings") if isinstance(op.get("settings"), dict) else None)
            self._problem_check(op, False)
            self.emit("graph", id=oid, project=ph.project_id, phase="backfill", status=res.get("status"),
                      again=bool(res.get("again")), why=res.get("why"), calls_done=res.get("calls_done", 0),
                      calls_total=res.get("calls_total", 0))
        finally:
            with self._bf_lock:
                self._bf_queued.discard(str(op.get("project") or ""))

    def op_fetch(self, op: dict) -> None:
        ph = self._project_of(op)
        items = op.get("items") if isinstance(op.get("items"), list) else []
        r = ph.fetch(items, op.get("dest") or "", op.get("call"), str(op.get("purpose") or "prep"))
        if any(f.get("code") == "unauthorized" for f in r["failed"]):
            raise NeedToken()
        self._problem_check(op, bool(r["failed"]))
        self.emit("fetched_items", id=op.get("id"), project=ph.project_id, done=r["done"], failed=r["failed"])

    # ---- M3 mirror (D9) ------------------------------------------------------------------------------------------

    def _mirror_events(self, op: dict) -> Callable[..., None]:
        def events(name: str, **f: Any) -> None:
            if name == EVENT_RESTORED:
                self.emit("restored", id=op.get("id"), project=op.get("project"), rel=f.get("rel"),
                          kind=f.get("kind"), aside=f.get("aside"))
        return events

    def _mirror_answer(self, op: dict, res) -> None:
        self.emit("mirror", id=op.get("id"), project=op.get("project"), status=res.status, reason=res.reason,
                  restored=sorted(res.restored),
                  overwritten=[{"rel": r, "aside": a} for r, a in sorted(res.aside.items())],
                  own_new=list(res.uploaded), own_removed=list(res.own_still_on_server),
                  failed=[{"rel": r, "code": c} for r, c in sorted(res.failed.items())], swept=list(res.swept))

    def op_mirror_check(self, op: dict) -> None:
        ph = self._project_of(op)
        mode = self._mode_of(ph, op)
        if mode is None:
            self._mirror_answer(op, MirrorResult("refused", "mode_unknown"))
            return
        if mode == M3 and not ph.manifest("switch.json").entries():
            mig = ph.migration()
            if mig.flip_mark() is not None:                      # a kill between the M3 ack and adopt_copy
                ph.switcher(M3).adopt_copy(mig, hold=self._adopt_hold(ph))
        m = ph.mirror(mode, events=self._mirror_events(op))
        if mode == M3 and getattr(self, "copy_hold", None) is not None:
            self._give_back(ph)
            m.hold = self.copy_hold.now().keep
        res = m.check()
        self._problem_check(op, res.status != "done" or bool(res.failed) or bool(res.own_failed))
        self._mirror_answer(op, res)

    def op_copy_catch_up(self, op: dict) -> None:
        """M3: the project's own server files the copy does not hold yet land in the folder (`Switcher.catch_up`)."""
        ph = self._project_of(op)
        if self._mode_of(ph, op) != M3:
            self.emit("catch_up", id=op.get("id"), project=ph.project_id, status="refused", reason="not_m3", written=0, failed=0)
            return
        c = getattr(self, "copy_hold", None)
        res = ph.switcher(M3).catch_up(hold=c.now().keep if c is not None else None)
        self._problem_check(op, res.status != "done")
        self.emit("catch_up", id=op.get("id"), project=ph.project_id, status=res.status, reason=res.reason,
                  written=len(res.written), failed=len(res.failed), conflicts=len(res.conflicts))

    def _adopt_hold(self, ph) -> Optional[Callable[[str], bool]]:
        """Windows: which files stay out of the read-only copy, asked file by file at the moment they join it
        (`copy_hold` of the host, `sx3_drive.CopyHold`). None: the host holds nothing (the Mac)."""
        c = getattr(self, "copy_hold", None)
        return c.now().hold if c is not None else None

    def _give_back(self, ph) -> None:
        """Windows: files the copy has of a call that is not done (an older version marked them while the call started, or
        the call was continued) are ordinary writable files again and join when the call is done. Before a mirror check,
        so it never puts the server's older file over them."""
        ph.switcher(M3).give_back(self.copy_hold.now().is_open)

    def op_copy_upload(self, op: dict) -> None:
        """M3 (Windows): the calls recorded into the project folder go to the server, then join the copy (read-only).
        `hold` names the calls (transcript stems) not done on this PC yet: they are sent, but join the copy later.
        Under the copy's run lock, so a mirror pass, a switch and Delete everywhere never run beside it."""
        ph = self._project_of(op)

        def tell(status: str, reason: Optional[str] = None, **f: Any) -> None:
            self.emit("copy_upload", id=op.get("id"), project=ph.project_id, status=status, reason=reason,
                      **{"files": 0, "not_synced": 0, "confirmed": 0, "adopted": 0, **f})

        if self._mode_of(ph, op) != M3:
            tell("refused", "not_m3")
            return
        sw = ph.switcher(M3)
        with sw._run_lock() as got:
            if not got:
                tell("busy")
                return
            mig = ph.copy_calls(conditions=self._conditions)
            r = mig.run()
            if self._stopping.is_set():
                raise _Stopping()
            if r.reason == "unauthorized":
                raise NeedToken()
            if r.reason == "not_enabled":
                raise A.NotEnabled(503, "not_enabled", "sx3_not_enabled", "")
            held = [h for h in op.get("hold") or [] if isinstance(h, str) and h]
            now = self._adopt_hold(ph)                           # read after the upload: a call may have started since
            adopted = sw.adopt_copy(mig, hold=lambda rel: any(rel.rsplit("/", 1)[-1].startswith(h) for h in held)
                                    or now is not None and now(rel))
            here = {k for k in r.pending if (ph.root / k).is_file()}          # a deleted call's leftovers wait for nothing
            no_record = here & set(r.call_not_synced)
        tell(r.status, r.reason, files=len(here - no_record), not_synced=len(no_record), confirmed=len(r.confirmed),
             adopted=len(adopted), **({"paused": r.reason} if r.status == "paused" else {}))

    def op_mirror_sweep(self, op: dict) -> None:
        ph = self._project_of(op)
        self._mirror_answer(op, ph.mirror(self._mode_of(ph, op) or M1).sweep())   # any mode: only the keep time

    # ---- main ----------------------------------------------------------------------------------------------------

    def main(self) -> int:
        first = self._in.readline()
        try:
            op = json.loads(first) if first.strip() else None
        except ValueError:
            op = None
        if not self.hello(op):
            return 2
        t = threading.Thread(target=self.reader, name="sx3-reader", daemon=True)
        t.start()
        j = threading.Thread(target=self.jobs, name="sx3-jobs", daemon=True)
        j.start()
        while j.is_alive():
            j.join(0.5)
            if self._stopping.is_set():
                j.join(15)                                       # the op in hand ends at its next safe step
                break
        return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):         # the app writes UTF-8 (a project path may not be ASCII)
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    out = sys.stdout
    sys.stdout = sys.stderr                                      # a stray print never breaks the JSON lines
    w = Worker(sys.stdin, out, os.environ.get("LT_SUPPORT_DIR"))
    return w.main()


if __name__ == "__main__":
    sys.exit(main())
