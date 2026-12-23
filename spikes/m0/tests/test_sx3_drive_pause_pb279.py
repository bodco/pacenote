"""PB-279 (Windows half): livetips_m0.sx3_drive feeds the SX3 worker its pause conditions (a call, battery under 20%, a
metered network) as the Mac's SX3Service does. The worker is a fake that speaks the pause/resume protocol; no network."""
import json
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import sx3_drive as D  # noqa: E402


def cond(call=False, battery=False, percent=None, metered=False):
    return {"call": call, "on_battery": battery, "percent": percent, "metered": metered}


def test_the_pause_reason_is_the_macs_order_and_thresholds():
    assert D.pause_reason_of(cond()) is None
    assert D.pause_reason_of(cond(call=True, battery=True, percent=5, metered=True)) == "call"
    assert D.pause_reason_of(cond(battery=True, percent=19, metered=True)) == "battery"
    assert D.pause_reason_of(cond(battery=True, percent=20)) is None          # 20% runs
    assert D.pause_reason_of(cond(battery=True, percent=None)) is None        # unknown level runs
    assert D.pause_reason_of(cond(battery=False, percent=3)) is None          # a desktop or mains runs
    assert D.pause_reason_of(cond(battery=True, percent=50, metered=True)) == "metered"
    assert D.pause_reason_of({}) is None


def test_the_windows_power_status_and_cost_are_read_without_guessing():
    assert D.battery_of(0, 55) == (True, 55)
    assert D.battery_of(1, 55) == (False, 55)
    assert D.battery_of(0, 255) == (True, None)                                # percent unknown
    assert D.battery_of(255, 255) == (False, None)
    assert D.metered_of("Fixed|False|False") is True
    assert D.metered_of("Variable|False|False") is True
    assert D.metered_of("Unrestricted|False|False") is False
    assert D.metered_of("") is False and D.metered_of("garbage") is False


class PausingWorker:
    """Runs one op in steps; a pause holds it between steps, a resume goes on. Records what it was told."""

    def __init__(self, host, data):
        self.host, self._jobs, self.told, self.paused = host, queue.Queue(), [], None
        self.resumed = threading.Event()
        self.waited = []

    def say(self, **e):
        self.host.write(json.dumps(e) + "\n")

    def hello(self, op):
        self.say(event="ready", v=1)
        return True

    def reader(self):
        for raw in self.host.stdin():
            op = json.loads(raw)
            self.told.append(op["op"] + (":" + op["reason"] if op.get("reason") else ""))
            if op["op"] == "pause":
                self.paused = op["reason"]
                self.resumed.clear()
            elif op["op"] == "resume":
                self.paused = None
                self.resumed.set()

    def hold(self, oid):
        if self.paused:
            self.waited.append(self.paused)
            self.say(event="state", id=oid, state="paused", reason=self.paused)
            assert self.resumed.wait(5), "never resumed"

    def run_op(self, op):
        for i in range(3):
            self.hold(op["id"])
            self.say(event="progress", id=op["id"], files_done=i + 1, files_total=3)
        self.say(event="state", id=op["id"], state="done")


class SlowWorker(PausingWorker):
    def run_op(self, op):
        for _ in range(60):                                                    # long enough for a call to start and end
            self.hold(op["id"])
            time.sleep(0.01)
        self.say(event="state", id=op["id"], state="done")


class PendingWorker(PausingWorker):
    """upload_pending as the real worker answers a pause: files stay pending, `paused` on the answer."""

    def run_op(self, op):
        e = {"event": "pending", "id": op["id"], "files": 2, "calls": 1, "confirmed": 0, "oldest": 1.0, "reported": True}
        if self.paused:
            e["paused"] = self.paused
        self.say(**e)


class Api:
    def token(self):
        return "t"


def feed(states):
    """A conditions reader that walks `states`, then stays on the last one."""
    box = list(states)

    def read():
        return box.pop(0) if len(box) > 1 else box[0]
    return read


def drive(tmp, worker_cls, read, watch=0.02):
    made = []

    def make(host, data):
        made.append(worker_cls(host, data))
        return made[0]
    op = {"op": "start", "id": "move", "project": "p", "dry_run": False}
    out = D.drive(Api(), "https://api.example.test", tmp, "nw", "K", [op], lambda e: None, make, conditions=read, watch_s=watch)
    return out, made[0]


def test_a_call_that_is_already_running_pauses_the_move_before_it_starts(tmp_path):
    out, w = drive(tmp_path, PausingWorker, feed([cond(call=True), cond(call=True), cond()]))
    assert w.waited == ["call"] and w.told[0] == "pause:call"
    assert w.told[-1] == "resume" and out[0]["state"] == "done"


def test_a_call_that_starts_during_the_move_pauses_it_and_it_goes_on_by_itself(tmp_path):
    out, w = drive(tmp_path, SlowWorker, feed([cond()] * 3 + [cond(call=True)] * 5 + [cond()]))
    assert "pause:call" in w.told and w.told[-1] == "resume" and out[0]["state"] == "done"
    assert w.waited and set(w.waited) == {"call"}


def test_battery_under_20_and_a_metered_network_pause_and_20_percent_runs(tmp_path):
    for c, want in ((cond(battery=True, percent=19), "battery"), (cond(metered=True), "metered")):
        _, w = drive(tmp_path, PausingWorker, feed([c, c, cond()]))
        assert w.told[0] == "pause:" + want, w.told
    _, w = drive(tmp_path, PausingWorker, feed([cond(battery=True, percent=20)]))
    assert not [t for t in w.told if t.startswith("pause")]


def test_a_condition_that_cannot_be_read_costs_run_and_never_crashes(tmp_path):
    def broken():
        raise OSError("no power status")
    out, w = drive(tmp_path, PausingWorker, broken)
    assert out[0]["state"] == "done" and not [t for t in w.told if t.startswith("pause")]


def test_a_paused_upload_leaves_files_pending_and_the_step_says_so_for_a_retry(tmp_path, monkeypatch):
    p = {"slug": "nw", "storage_mode": "server", "root": str(tmp_path / "nw")}
    monkeypatch.setattr(D, "context", lambda api, data, slug: (p, {}, "org", "sid"))
    monkeypatch.setattr(D, "_reload", lambda data, slug: p)
    req = {"op": "after_call", "slug": "nw", "args": {"workspace": str(tmp_path / "ws" / "x")}}
    r = D.step(Api(), req, "https://api.example.test", tmp_path, lambda e: None, lambda h, d: PendingWorker(h, d),
               conditions=lambda: cond(call=True))
    assert r["ok"] is True and r["paused"] == "call"
    r = D.step(Api(), req, "https://api.example.test", tmp_path, lambda e: None, lambda h, d: PendingWorker(h, d),
               conditions=lambda: cond())
    assert r["ok"] is True and "paused" not in r


def test_a_call_in_state_call_active_json_is_seen_by_the_windows_reader(tmp_path):
    import os
    from livetips_m0.evidence import app as EA
    state = tmp_path / "state" / "ai-state.json"
    read = D.windows_conditions(tmp_path)
    assert read()["call"] is False
    EA.call_start(state, os.getpid())
    assert read()["call"] is True
    EA.call_end(state)
    assert read()["call"] is False


def test_the_real_worker_applies_the_first_pause_before_the_op_runs(tmp_path):
    host = D.Host(Api(), tmp_path, "nw", lambda e: None)
    w = D.make_worker(host, tmp_path)
    t = threading.Thread(target=w.reader, daemon=True)
    t.start()
    try:
        host.send_applied({"op": "pause", "reason": "battery"})
        assert w._paused == "battery"
        host.send_applied({"op": "resume"})
        assert w._paused is None
    finally:
        host.lines.put(None)
        t.join(5)
