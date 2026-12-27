"""PB-440: the live tips engine follows the transcript by offset while the call ends. It gets every line once, in time
order, also the owner's last mic line that close itself releases (review round 1: a rewrite at close moved that line
above a row the engine had read, so the engine never got it)."""
import json
import sys
import threading
from pathlib import Path

import pytest

from livetips_m0.live import LiveRun

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "recorder" / "src"))

Q = "Can we start the pilot on Monday?"
A = "Yes, that works for us."


@pytest.fixture(scope="module")
def T():
    import transcriber
    return transcriber


class Eng:
    def __init__(self):
        self.lock = threading.Lock()
        self.history = []

    def on_line(self, ln):
        with self.lock:
            self.history.append(ln)


@pytest.mark.parametrize("poll_between", [
    pytest.param(False, id="close-before-poll"),
    pytest.param(True, id="poll-then-close")])
def test_the_live_engine_gets_every_line_once(T, tmp_path, poll_between):
    md, tm = tmp_path / "c.md", tmp_path / "c.md.timing.jsonl"
    tm.write_text("", encoding="utf-8")
    eng = Eng()
    run = LiveRun({"me_label": T.DEFAULTS["me_label"]}, eng, md, from_start=True)
    w = T.Writer(md, dict(T.DEFAULTS), "# Live transcript: test\n\n", them_speech=lambda: T.now() + 10 ** 9)

    def publish(line):
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(event="row", seq=line.seq, t=T.hhmmss(line.t), ch=line.channel,
                                    text=line.text)) + "\n")
    def timing(line):                    # the recorder's timing record of a written line
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(t=T.hhmmss(line.t), ch=line.channel, seg_end="10:00:02.000",
                                    written="10:00:03.000", seq=line.seq)) + "\n")
    w.on_row = publish
    w.on_written = timing
    t0 = 1_800_000_000.0
    w.add(T.Line("me", t0, "en", Q, seq=1, end=t0 + 2))          # held
    w.add(T.Line("them", t0 + 2.5, "en", A, seq=2, end=t0 + 4))  # waits behind the held question
    for _ in range(3):
        run.step()
    if poll_between:
        w._release(force=True)
        for _ in range(3):
            run.step()
    w.close("\n--- end of recording ---\n")
    for _ in range(3):
        run.step()
    texts = [h.text for h in eng.history]
    assert texts.count(A) <= 1 and texts.count(Q) <= 1, texts      # never a line twice
    assert texts == [Q, A], texts                                   # every line, in time order


def test_the_owners_last_line_after_a_read_row_reaches_the_engine(T, tmp_path):
    """Review round 1: the call-side row is read by the engine, the owner's last mic line is still held at End call
    and released by close itself; the engine must still get it (a guard, it passes on main too)."""
    md, tm = tmp_path / "c.md", tmp_path / "c.md.timing.jsonl"
    tm.write_text("", encoding="utf-8")
    eng = Eng()
    run = LiveRun({"me_label": T.DEFAULTS["me_label"]}, eng, md, from_start=True)
    w = T.Writer(md, dict(T.DEFAULTS), "# Live transcript: test\n\n", them_speech=lambda: T.now() + 10 ** 9)

    def publish(line):
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(event="row", seq=line.seq, t=T.hhmmss(line.t), ch=line.channel,
                                    text=line.text)) + "\n")
    def timing(line):                    # the recorder's timing record of a written line
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(t=T.hhmmss(line.t), ch=line.channel, seg_end="10:00:02.000",
                                    written="10:00:03.000", seq=line.seq)) + "\n")
    w.on_row = publish
    w.on_written = timing
    t0 = 1_800_000_000.0
    last ="I'll send the plan tomorrow."
    w.add(T.Line("them", t0, "en", A, seq=1, end=t0 + 2))           # written at once
    for _ in range(3):
        run.step()
    assert [h.text for h in eng.history] == [A]
    w.add(T.Line("me", t0 + 3, "en", last, seq=2, end=t0 + 5))      # held at End call
    w.close("\n--- end of recording ---\n")
    for _ in range(3):
        run.step()
    assert [h.text for h in eng.history] == [A, last]
