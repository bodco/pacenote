"""PB-352 (research 4.6, P-14): small steady costs during a call.

1. The recorder asked audiocap for the input list every 4 s (about 600 processes in a 40 min call), only for the
   window's Mic menu. Now: at the start, every 30 s, and soon after a microphone device event.
2. The tips engine read and parsed status.json on every 0.15 s loop (about 7 times a second); the recorder writes it
   every 2 s. Now: on a changed file or once a second, and the stop decision still follows the clock."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import transcriber as T  # noqa: E402
from livetips_m0 import live  # noqa: E402


# ------------------------------------------------------------------ the input list (recorder)

class FakeStop:
    """A stop event over a fake clock: wait() moves the clock, hooks fire at their time, is_set() after `until`."""

    def __init__(self, clock, until, hooks=None):
        self.clock, self.until, self.hooks = clock, until, sorted(hooks or [])

    def is_set(self):
        return self.clock[0] >= self.until

    def wait(self, s):
        end = self.clock[0] + s
        while self.hooks and self.hooks[0][0] <= end:
            at, fn = self.hooks.pop(0)
            self.clock[0] = max(self.clock[0], at)
            fn()
        self.clock[0] = end
        return self.is_set()


def run_poller(monkeypatch, until, hooks=None):
    clock, runs = [0.0], []
    monkeypatch.setattr(T, "now", lambda: clock[0])

    def fake_run(cmd, **kw):
        assert cmd[-1] == "--list-inputs"
        runs.append(clock[0])
        return SimpleNamespace(returncode=0, stdout=json.dumps([{"uid": "u1", "name": "Mike's headset"}, {"x": 1}]))
    monkeypatch.setattr(T.subprocess, "run", fake_run)
    monkeypatch.setattr(T, "MIC_INPUTS", [[]])
    wake = getattr(T, "MIC_INPUTS_WAKE", None)    # absent before PB-352: the count assert fails, not this line
    if wake is not None:
        wake.set()                                 # a stale wake from an earlier call is not a device event
    T.mic_inputs_poller(FakeStop(clock, until, hooks))
    return runs


def test_input_list_is_asked_at_most_every_30_s(monkeypatch):
    runs = run_poller(monkeypatch, 120)
    assert runs[0] == 0                            # the menu has its list at the start of the call
    assert len(runs) <= 5, runs                    # was 30 (every 4 s)
    assert all(b - a >= 30 for a, b in zip(runs, runs[1:])), runs
    assert T.MIC_INPUTS[0] == [{"uid": "u1", "name": "Mike's headset"}]


def test_a_device_event_refreshes_the_list_soon_and_once_more(monkeypatch):
    runs = run_poller(monkeypatch, 80, hooks=[(40.0, T.MIC_INPUTS_WAKE.set)])
    assert any(40 <= r <= 42 for r in runs), runs              # right after the event
    assert any(44 <= r <= 47 for r in runs), runs              # once more when the system list has settled


def test_a_capture_crash_loop_does_not_spawn_more_often(monkeypatch):
    hooks = [(10 + 0.5 * i, T.MIC_INPUTS_WAKE.set) for i in range(60)]   # a wake every 0.5 s for 30 s
    runs = run_poller(monkeypatch, 40, hooks=hooks)
    assert all(b - a >= 5 for a, b in zip(runs, runs[1:])), runs    # was 4 s apart
    assert len(runs) <= 8, runs


def test_a_mic_audiocap_exit_wakes_the_poller(monkeypatch, tmp_path):
    monkeypatch.setattr(T, "LOGS", tmp_path)
    T.MIC_INPUTS_WAKE.clear()
    state = {"waits": 0}

    class Proc:
        stdout = SimpleNamespace(read=lambda n: b"")

        def wait(self, timeout=None):
            return 1

        def poll(self):
            return 1

    monkeypatch.setattr(T.subprocess, "Popen", lambda *a, **k: Proc())

    class Stop:
        def is_set(self):
            return state["waits"] > 0

        def wait(self, s):
            state["waits"] += 1
            return True

    cap = T.Capture("mic", SimpleNamespace(feed=lambda x: None), Stop())
    cap.run()
    assert T.MIC_INPUTS_WAKE.is_set()
    T.MIC_INPUTS_WAKE.clear()
    state["waits"] = 0
    T.Capture("system", SimpleNamespace(feed=lambda x: None), Stop()).run()
    assert not T.MIC_INPUTS_WAKE.is_set()          # the system audio tap is not the Mic menu


# ------------------------------------------------------------------ status.json (tips engine)

class Eng:
    def __init__(self):
        self.meetings = []

    def set_meeting(self, ch):
        self.meetings.append(ch)
        return True


def write_status(path: Path, data: dict) -> None:
    """Like the recorder's write_json_atomic: a new file replaces the old one."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def make_run(tmp_path, monkeypatch):
    md = tmp_path / "c.md"
    md.write_text("# Live transcript: c\n", encoding="utf-8")
    (tmp_path / "c.md.timing.jsonl").write_text("", encoding="utf-8")
    clock = [1000.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: clock[0])
    eng = Eng()
    lr = live.LiveRun({"me_label": "Me"}, eng, md, None, from_start=True)
    reads = []
    real = Path.read_text

    def counting(self, *a, **k):
        if self.name == "status.json":
            reads.append(clock[0])
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", counting)
    return lr, eng, clock, reads, md


def test_status_is_read_on_change_or_once_a_second(tmp_path, monkeypatch):
    lr, eng, clock, reads, md = make_run(tmp_path, monkeypatch)
    st = tmp_path / "status.json"
    write_status(st, {"state": "recording", "file": md.name, "audience": "team"})
    for _ in range(20):                            # 3 s of the engine's 0.15 s loop, the file unchanged
        assert lr.follow_status(st) is False
        clock[0] += 0.15
    assert len(reads) <= 4, reads                  # was 20
    assert eng.meetings[-1] == {"audience": "team"}
    write_status(st, {"state": "recording", "file": md.name, "audience": "client", "seq": 2})
    n = len(reads)
    lr.follow_status(st)                           # a change is seen on the very next loop, no later tip
    assert len(reads) == n + 1 and eng.meetings[-1] == {"audience": "client"}


def test_the_stop_follows_the_clock_on_an_unchanged_file(tmp_path, monkeypatch):
    lr, eng, clock, reads, md = make_run(tmp_path, monkeypatch)
    st = tmp_path / "status.json"
    write_status(st, {"state": "stopped", "file": md.name})
    lr.last_new = clock[0] - 4.9                   # the last line came 4.9 s ago: not quiet yet
    assert lr.follow_status(st) is False
    clock[0] += 0.2                                # the file is the same, no re-read is due
    n = len(reads)
    assert lr.follow_status(st) is True            # quiet now: the engine ends without waiting for a new write
    assert len(reads) == n


def test_a_missing_or_broken_status_is_retried(tmp_path, monkeypatch):
    lr, eng, clock, reads, md = make_run(tmp_path, monkeypatch)
    st = tmp_path / "status.json"
    assert lr.follow_status(st) is False
    st.write_text("{bad", encoding="utf-8")
    assert lr.follow_status(st) is False
    n = len(reads)
    assert lr.follow_status(st) is False and len(reads) == n + 1   # a broken file is read again, not cached
    write_status(st, {"state": "stopped", "file": md.name})
    lr.last_new = clock[0] - 10
    assert lr.follow_status(st) is True
