"""PB-262: End call ends the call at once. The recorder puts what it still has to transcribe (the tail) on disk under the
app's state/tails/, frees the call slot (status stopped + finishing, control/active.json and state/pid gone) and only then
transcribes the tail; a live call of another recorder makes the tail release its speech model and wait. What a quit leaves
in the spool is finished at the next launch (finish_tails). The live capture needs the Mac's audio, so the stop path is
driven through its own functions with a fake recorder: a queue of 60 s of segments and a slow fake Whisper."""
import importlib.util
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb262", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb262"] = mod
    spec.loader.exec_module(mod)
    return mod


def _segs(T, n=12, secs=5.0):
    """n segments of `secs` each (12 x 5 s = 60 s behind), alternating channels, in time order."""
    t0 = 1_800_000_000.0
    rng = np.random.default_rng(7)
    out = []
    for i in range(n):
        a = (rng.standard_normal(int(T.SR * secs)) * 0.05).astype(np.float32)
        out.append(T.Segment("them" if i % 2 else "me", t0 + i * secs, t0 + (i + 1) * secs, a, voiced_s=secs - 0.5))
    return out


@pytest.fixture
def slot(tmp_path):
    state, control = tmp_path / "state", tmp_path / "control"
    state.mkdir()
    control.mkdir()
    out = tmp_path / "proj" / "live" / "2026-12-14-weekly-sync" / "2026-12-14-1000-weekly-sync.app.md"
    out.parent.mkdir(parents=True)
    out.write_text("# Live transcript: Weekly sync\n\n", encoding="utf-8")
    (control / "active.json").write_text("{}", encoding="utf-8")
    (control / "stop").write_text("", encoding="utf-8")
    (state / "pid").write_text("1", encoding="utf-8")
    return state, control, out


def _sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])


def test_end_call_is_saved_at_once_and_a_second_call_can_start_tail_completes(T, slot):
    state, control, out = slot
    segq: "queue.Queue" = queue.Queue()
    segs = _segs(T)
    for s in segs:
        segq.put(s)
    status = {"state": "stopping", "pid": 4242, "file": str(out), "lines": 3, "seq": 5}
    writes = []

    def put_status():
        writes.append(dict(status))
        T.write_json_atomic(state / "status.json", status)

    t0 = time.monotonic()
    spool, items = T.tail_begin(state, control, out, segq, None, status, put_status, cfg={"model": "fake", "langs": ["en"]},
                                pid=4242)
    took = time.monotonic() - t0
    assert took < 5.0
    st = json.loads((state / "status.json").read_text("utf-8"))
    assert st["state"] == "stopped" and st["finishing"] is True and st["tail"] == spool.key
    assert not (control / "active.json").exists() and not (control / "stop").exists() and not (state / "pid").exists()
    # the audio is on disk under the app's state folder, never next to the transcript
    assert len(spool.pending()) == 12 and spool.dir.parent == state / "tails"
    assert not any(p.suffix == ".npz" for p in out.parent.rglob("*"))
    rec = json.loads(spool.record.read_text("utf-8"))
    assert rec["state"] == "finishing" and rec["pending"] == 12 and rec["file"] == str(out) and rec["model"] is True

    # a second call starts: its recorder owns status.json now, the tail yields (model released) and resumes after it
    live = _sleeper()
    try:
        T.write_json_atomic(state / "status.json", {"state": "loading_model", "pid": live.pid, "file": "other.md"})
        done_lines, released, reloaded = [], [], []

        def handle(seg):
            time.sleep(0.05)              # a slow fake Whisper
            done_lines.append((seg.channel, round(seg.t_start, 1)))

        run = T.TailRun(spool, handle, live=lambda: T.tail_other_live(state, 4242),
                        release=lambda: released.append(1), reload=lambda: reloaded.append(1),
                        abort=threading.Event(), poll_s=0.05)
        th = threading.Thread(target=run.run, args=(items,), daemon=True)
        th.start()
        deadline = time.monotonic() + 5
        while not released and time.monotonic() < deadline:
            time.sleep(0.02)
        assert released and done_lines == []      # nothing transcribed while the live call runs
        rec = json.loads(spool.record.read_text("utf-8"))
        assert rec["state"] == "paused" and rec["model"] is False
        assert T.asr_busy(state, live.pid) is False     # the new call may load its model
        T.write_json_atomic(state / "status.json", {"state": "stopped", "pid": live.pid, "file": "other.md"})
        th.join(10)
        assert not th.is_alive()
    finally:
        live.kill()
        live.wait()
    assert reloaded == [1]
    assert done_lines == [(s.channel, round(s.t_start, 1)) for s in segs]     # complete, in order
    assert spool.pending() == []
    spool.finish(lines=15)
    rec = json.loads(spool.record.read_text("utf-8"))
    assert rec["state"] == "done" and rec["lines"] == 15 and not spool.dir.exists()


def test_a_paused_tail_waits_for_the_next_calls_own_tail(T, slot):
    """The next call ended with a tail of its own: that tail holds the model, the older one stays paused."""
    state, _control, _out = slot
    other = _sleeper()
    try:
        (state / "tails").mkdir()
        T.write_json_atomic(state / "tails" / "b.json", {"file": "b.md", "state": "finishing", "model": True, "pid": other.pid})
        T.write_json_atomic(state / "status.json", {"state": "stopped", "pid": other.pid, "finishing": True})
        assert T.tail_other_live(state, 4242) is True
        T.write_json_atomic(state / "tails" / "b.json", {"file": "b.md", "state": "done", "model": False, "pid": other.pid})
        assert T.tail_other_live(state, 4242) is False
    finally:
        other.kill()
        other.wait()


def test_the_tail_yields_while_the_next_call_is_stopping(T, slot):
    """Review r1: a next call that is stopping still transcribes with its model until its own saved moment."""
    state, _control, _out = slot
    other = _sleeper()
    try:
        T.write_json_atomic(state / "status.json", {"state": "stopping", "pid": other.pid, "file": "b.md"})
        assert T.tail_other_live(state, 4242) is True
    finally:
        other.kill()
        other.wait()


def test_a_model_that_fails_to_load_keeps_the_spool(T, slot):
    """Review r1: the finisher cannot load the speech model: every segment stays for the next launch, none is lost."""
    state, control, out = slot
    segq: "queue.Queue" = queue.Queue()
    for s in _segs(T, n=4):
        segq.put(s)
    status = {"state": "stopping", "file": str(out)}
    dead = _sleeper()
    dead_pid = dead.pid
    dead.kill()
    dead.wait()
    spool, _ = T.tail_begin(state, control, out, segq, None, status,
                            lambda: T.write_json_atomic(state / "status.json", status),
                            cfg={"model": "fake", "langs": ["en"], "me_lang": "en"}, pid=dead_pid)

    def broken(_cfg):
        raise RuntimeError("load")

    assert T.finish_tails(state, whisper_factory=broken, live=lambda: False) == 0
    assert len(spool.pending()) == 4
    rec = json.loads(spool.record.read_text("utf-8"))
    assert rec["state"] == "finishing" and rec["pending"] == 4 and rec["pid"] == 0
    # the next launch with a working model writes all four rows
    assert T.finish_tails(state, whisper_factory=lambda cfg: T.FakeWhisper(cfg), live=lambda: False) == 1
    assert out.read_text("utf-8").count("(5.0s)") == 4


def test_the_segment_in_hand_is_spooled_and_done_once(T, slot):
    state, control, out = slot
    segq: "queue.Queue" = queue.Queue()
    a, b = _segs(T, n=2)
    segq.put(b)
    inflight = T.TailInflight()
    inflight.take(a)
    status = {"state": "stopping", "file": str(out)}
    spool, items = T.tail_begin(state, control, out, segq, inflight, status,
                                lambda: T.write_json_atomic(state / "status.json", status), cfg={}, pid=1)
    assert [s.t_start for _, s in items] == [b.t_start] and len(spool.pending()) == 2
    inflight.finish(spool)            # the worker wrote its line: its spool entry goes
    assert len(spool.pending()) == 1


def test_a_quit_keeps_the_spool_and_the_next_launch_finishes_it(T, slot, tmp_path):
    state, control, out = slot
    segq: "queue.Queue" = queue.Queue()
    segs = _segs(T, n=6)
    for s in segs:
        segq.put(s)
    status = {"state": "stopping", "file": str(out)}
    dead = _sleeper()
    dead_pid = dead.pid
    spool, items = T.tail_begin(state, control, out, segq, None, status,
                                lambda: T.write_json_atomic(state / "status.json", status),
                                cfg={"model": "fake", "langs": ["en"], "me_lang": "en"}, pid=dead_pid)
    abort = threading.Event()
    seen = []

    def handle(seg):
        seen.append(seg.t_start)
        if len(seen) == 2:
            abort.set()               # the app quit: SIGTERM during the tail

    assert T.TailRun(spool, handle, live=lambda: False, release=lambda: None, reload=lambda: None, abort=abort).run(items) is False
    assert len(spool.pending()) == 4
    dead.kill()
    dead.wait()
    # next launch: the finisher takes the spool of the dead recorder and writes the rest into the same transcript
    n = T.finish_tails(state, whisper_factory=lambda cfg: T.FakeWhisper(cfg), live=lambda: False)
    assert n == 1
    body = out.read_text("utf-8")
    assert body.count("(5.0s)") == 4                       # the 4 segments the quit left, one row each
    assert body.rstrip().endswith("---") and "end of recording" in body or "кінець запису" in body
    rec = json.loads(spool.record.read_text("utf-8"))
    assert rec["state"] == "done" and not spool.dir.exists()
    assert T.finish_tails(state, whisper_factory=lambda cfg: T.FakeWhisper(cfg), live=lambda: False) == 0


def test_the_engine_waits_for_the_tail_and_ignores_the_next_calls_status(tmp_path):
    from livetips_m0 import live as LV
    state = tmp_path / "state"
    (state / "tails").mkdir(parents=True)
    md = tmp_path / "2026-12-14-1000-weekly-sync.app.md"
    rec = state / "tails" / "abc.json"
    rec.write_text(json.dumps({"file": str(md), "state": "finishing"}), encoding="utf-8")
    status = state / "status.json"
    status.write_text(json.dumps({"state": "stopped", "finishing": True, "file": str(md)}), encoding="utf-8")
    assert LV.tail_done(state / "tails", md) is False
    status.write_text(json.dumps({"state": "recording", "file": str(tmp_path / "next.app.md"), "call_type": "sales"}),
                      encoding="utf-8")
    assert LV.status_is_foreign(json.loads(status.read_text(encoding="utf-8")), md) is True
    rec.write_text(json.dumps({"file": str(md), "state": "done"}), encoding="utf-8")
    assert LV.tail_done(state / "tails", md) is True
