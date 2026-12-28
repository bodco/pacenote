"""PB-162 T11 (docs/specs/PB-162-ai-routes-v1.md 5.6, 8.4): the ask record and the answer hold of the executor.

state/ai-asks.jsonl, keyed by (token_id, client_request_id), holds no text: per ask a `started` line (ids and the hash
of the ask fields), written and flushed to disk before the first provider call; a `call` line (route, kind, paid)
right before each leg.complete, so a crash still tells the last route and whether a paid call began; and a `finished`
line (status, route, attempts, usage, billed). Lines are kept for ask_dedup_window (rules/apps.yaml) and survive a
restart; older ones are dropped from the file. The result itself is held only in this process's memory for
ask_result_hold (a timer per answer drops it, with or without a later ask), so a retry can be answered (T13 seals it to the retry's reply_key). A retry never makes a provider call.

The caller hands over a request that passed the seal, the proof and the clock skew (8.3, T13); this module comes after
those checks, never before them."""
import copy
import hashlib
import json
import math
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from . import filelock
from . import apps_ask as A
from .routing import KEY_ROUTES

LOCK_WAIT_S = 10.0
CONFLICT = {"type": "idempotency_conflict", "title": "Idempotency conflict", "status": 422}


def ask_hash(req: dict) -> str:
    """SHA-256 of the ask fields of a parsed request (5.6: job, messages, max_output_tokens, fallback, routes; never
    issued_at, reply_key or proof). A local canonical JSON, so an omitted fallback equals free_only; this is not the
    byte form the T13 proof covers."""
    raw = json.dumps(A.ask_fields(req), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class Pending:
    """5.6 row "started, still running": the retry joins the running ask (the server answers 202 with the new POST's
    request_id); wait() gives the same result as the running ask once it finishes, None while it still runs."""
    status = 202

    def __init__(self, ask_id: str, slot: "_Slot"):
        self.ask_id = ask_id
        self._slot = slot

    def wait(self, timeout: Optional[float] = None):
        if not self._slot.done.wait(timeout):
            return None
        return copy.deepcopy(self._slot.result)


class _Slot:
    def __init__(self):
        self.done = threading.Event()
        self.result = None


def _seconds(lim: dict, name: str) -> int:
    v = lim[name]
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        raise ValueError(name)
    return v


def _daemon_timer(delay: float, fn: Callable[[], None]) -> None:
    """Run fn once after delay seconds on a daemon thread, so a held answer never keeps the process alive."""
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()


def _billed(attempts: list) -> bool:
    return any(a.get("paid") and a.get("result") != "refused" for a in attempts or [])


class AskRecord:
    """One per executor process. `rules` is apps_rules.load(); `clock` gives epoch seconds (a fake one in tests).
    `timer(delay, fn)` runs fn once after delay seconds; each held answer gets one, so it leaves memory after
    ask_result_hold even when no other ask comes (8.4). An ask also drops every held answer past the hold on `clock`."""

    def __init__(self, state_dir: str, rules: dict, clock: Callable[[], float] = time.time,
                 timer: Callable[[float, Callable[[], None]], None] = _daemon_timer):
        lim = rules["limits"]
        self.window_s = _seconds(lim, "ask_dedup_window_s")
        self.hold_s = _seconds(lim, "ask_result_hold_s")
        d = Path(os.path.expanduser(str(state_dir)))
        self.path = d / "ai-asks.jsonl"
        self.lock_path = d / "ai-asks.lock"
        self.clock = clock
        self.timer = timer
        self._mem = threading.Lock()
        self._running: dict = {}      # key -> (ask_id, _Slot), asks this process is running now
        self._held: dict = {}         # key -> (expires, ask_id, result), memory only (AC3)

    # --- the file -----------------------------------------------------------------------------------------------

    def _lines(self) -> list:
        """The lines of asks started within the window; a torn or foreign line is skipped."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        out = []
        for s in raw.splitlines():
            try:
                o = json.loads(s)
            except ValueError:
                continue
            if isinstance(o, dict) and isinstance(o.get("ask_id"), str) and isinstance(o.get("at"), (int, float)):
                out.append(o)
        since = self.clock() - self.window_s
        live = {o["ask_id"] for o in out if o.get("event") == "started" and o["at"] >= since}
        return [o for o in out if o["ask_id"] in live]

    def _rewrite(self, lines: list) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(json.dumps(o) + "\n" for o in lines))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        if hasattr(os, "O_DIRECTORY"):                  # make the rename itself durable where the OS allows it
            fd = os.open(str(self.path.parent), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def _append(self, line: dict) -> None:
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                raise TimeoutError("ask record is locked")
            with open(self.path, "a", encoding="utf-8", newline="\n") as out:
                out.write(json.dumps(line) + "\n")
                out.flush()
                os.fsync(out.fileno())

    # --- the 5.6 table ------------------------------------------------------------------------------------------

    def _gone(self, ask_id: str, fin: dict) -> dict:
        return {"type": "ask_result_gone", "title": "Ask result gone", "status": 409, "ask_id": ask_id,
                "ask_status": fin.get("status"), "route": fin.get("route"), "attempts": fin.get("attempts") or [],
                "usage": fin.get("usage"), "billed": bool(fin.get("billed"))}

    @staticmethod
    def _unknown(ask_id: str, lines: list) -> dict:
        calls = [o for o in lines if o["ask_id"] == ask_id and o.get("event") == "call"]
        return {"type": "ask_outcome_unknown", "title": "Ask outcome unknown", "status": 409, "ask_id": ask_id,
                "route": calls[-1].get("route") if calls else None,
                "billed_possible": any(bool(o.get("paid")) for o in calls)}

    def _purge(self) -> None:
        """Drop answers past ask_result_hold (8.4: memory only, 10 min); the caller holds self._mem."""
        now = self.clock()
        for k in [k for k, v in self._held.items() if v[0] <= now]:
            del self._held[k]

    def _expire(self, key: tuple, ask_id: str) -> None:
        """The hold timer of one answer: drop it whatever the clock says, unless the key now holds a newer ask."""
        with self._mem:
            held = self._held.get(key)
            if held is not None and held[1] == ask_id:
                del self._held[key]

    def _retry(self, key: tuple, h: str, started: dict, lines: list):
        if started.get("hash") != h:
            return dict(CONFLICT)
        ask_id = started["ask_id"]
        with self._mem:
            self._purge()
            run = self._running.get(key)
            if run is not None and run[0] == ask_id:
                return Pending(ask_id, run[1])
            held = self._held.get(key)
            if held is not None and held[1] == ask_id:
                return copy.deepcopy(held[2])
        fin = next((o for o in lines if o["ask_id"] == ask_id and o.get("event") == "finished"), None)
        return self._gone(ask_id, fin) if fin is not None else self._unknown(ask_id, lines)

    def known(self, req: dict):
        """T15: the 5.6 row of an ask this record already has (Pending, the held result or a 409 or 422 problem),
        else None; never starts an ask. The server link answers with it when `ask` raised, so a raising run gets the
        same ask_outcome_unknown its retries get. Raises like `ask` when the record cannot be read."""
        key = (req["token_id"], req["client_request_id"])
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                raise TimeoutError("ask record is locked")
            lines = self._lines()
            started = next((o for o in reversed(lines) if o.get("event") == "started"
                            and (o.get("token"), o.get("crid")) == key), None)
            return None if started is None else self._retry(key, ask_hash(req), started, lines)

    def ask(self, req: dict, go: Callable[[str, Callable[[str, str], None]], dict], daily_limit: Optional[int] = None):
        """Answer one trusted request (5.6). A retry of a known (token_id, client_request_id) gets the row of the table:
        Pending, the held result, or a 409 or 422 problem, with no provider call. A new ask gets an ask_id and its
        `started` line on disk, then runs `go(ask_id, on_call)`; `go` builds the ask's CallRecorder with `on_call`.
        If the record cannot be written, nothing is called (the OSError or TimeoutError is raised).
        PB-412 (8.2, T20): `daily_limit` is the token's daily number of asks. A new ask over it is the sealed 429
        `rate_limited` with `retry_after`, answered before any `started` line, so it calls nothing, counts for nothing
        and does not burn its id; a retry of a known id is answered as 5.6 says whatever the count is."""
        key = (req["token_id"], req["client_request_id"])
        h = ask_hash(req)
        with self._mem:
            self._purge()
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                raise TimeoutError("ask record is locked")
            lines = self._lines()
            started = next((o for o in reversed(lines) if o.get("event") == "started"
                            and (o.get("token"), o.get("crid")) == key), None)
            if started is not None:
                return self._retry(key, h, started, lines)
            if daily_limit is not None:
                mine = [o["at"] for o in lines if o.get("event") == "started" and o.get("token") == key[0]]
                if len(mine) >= daily_limit:
                    # the day is a rolling window of ask_dedup_window_s: a place opens when enough asks have left it to
                    # bring the count under the number (the oldest one when the count is at the number, later when the
                    # number was lowered below the count)
                    wait = sorted(mine)[len(mine) - daily_limit] + self.window_s - self.clock()
                    return {"type": "rate_limited", "title": "Rate limited", "status": 429, "scope": "day",
                            "retry_after": max(1, int(math.ceil(wait)))}
            ask_id = "ask_" + uuid.uuid4().hex[:16]
            self._rewrite(lines + [{"event": "started", "ask_id": ask_id, "token": key[0], "crid": key[1],
                                    "hash": h, "at": self.clock()}])
            slot = _Slot()
            with self._mem:
                self._running[key] = (ask_id, slot)

        def on_call(route: str, kind: str) -> None:
            self._append({"event": "call", "ask_id": ask_id, "route": route, "kind": kind,
                          "paid": route in KEY_ROUTES, "at": self.clock()})

        try:
            result = go(ask_id, on_call)
            if "type" in result:          # a 6.2 problem is a finished ask too
                fin = {"status": result["type"], "route": None, "attempts": result.get("attempts") or [],
                       "usage": None, "billed": _billed(result.get("attempts"))}
            else:
                fin = {"status": result["status"], "route": result["route"], "attempts": result["attempts"],
                       "usage": result["usage"], "billed": bool(result["usage"]["billed"])}
        except BaseException:
            # a raising run (or one that returned no result) may have billed: no finished line, so every retry is
            # ask_outcome_unknown, and a waiting retry is released with it
            try:
                with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S):
                    unknown = self._unknown(ask_id, self._lines())
            except Exception:  # noqa: BLE001  the record is unreadable: still release the waiters
                unknown = self._unknown(ask_id, [])
            with self._mem:
                self._running.pop(key, None)
            slot.result = unknown
            slot.done.set()
            raise
        try:
            self._append(dict({"event": "finished", "ask_id": ask_id, "at": self.clock()}, **fin))
        except (OSError, TimeoutError):
            pass  # the result is still held; after the hold a retry gets ask_outcome_unknown, never a second call
        with self._mem:
            self._purge()
            self._held[key] = (self.clock() + self.hold_s, ask_id, copy.deepcopy(result))
            self._running.pop(key, None)
        slot.result = copy.deepcopy(result)
        slot.done.set()
        try:
            self.timer(self.hold_s, lambda: self._expire(key, ask_id))     # key and ask_id only, never the answer
        except Exception:  # noqa: BLE001  no timer, no hold: a retry gets ask_result_gone, the text never lingers
            self._expire(key, ask_id)
        return result
