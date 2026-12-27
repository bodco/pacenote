"""PB-440: the live tips engine follows the transcript by offset while the call ends. A row it has read stays read
after the end-of-call time order (poll-then-close); a mic line released by close itself and moved above a read row is
the known edge, pinned as xfail until LiveRun matches consumed rows by seq (a follow-up outside this card)."""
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


LIVE_SKIP = ("PB-440 follow-up: after the end-of-call rewrite LiveRun skips the first rows_seen rows by count, so a "
             "row it had not read yet that the time order lifts above a read row (a mic line released by close itself) "
             "never reaches the engine; LiveRun should match the consumed rows by seq")


@pytest.mark.parametrize("poll_between", [
    pytest.param(False, id="close-before-poll", marks=pytest.mark.xfail(strict=True, reason=LIVE_SKIP)),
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
    w.add(T.Line("them", t0 + 2.5, "en", A, seq=2, end=t0 + 4))  # written at once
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
    assert sorted(texts) == sorted([Q, A]), texts
