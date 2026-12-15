"""Found while tracing PB-245, not its root cause (the cause is still open, see test_them_lines_pb245.py). In standby
(the app's default start) the recorder waits for standby_auto_s of the other side's speech inside a 30 s window; every
segment that counted toward it, and the owner's lines in the same span, must be transcribed at the switch, not only
the last 20 s. The owner's own voice in the room never starts the call (docs/en/live-tips.md, Standby start); PB-268:
on an online meeting it does, and the buffer keeps 120 s (test_standby_pm_speech_pb268.py)."""
import importlib.util
import queue
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
T0 = 1_700_000_000.0


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb245", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb245"] = mod
    spec.loader.exec_module(mod)
    return mod


def seg(T, ch, t_end, speech_s):
    audio = np.zeros(int(speech_s * T.SR), dtype=np.float32)
    return T.Segment(ch, t_end - speech_s, t_end, audio, voiced_s=speech_s)


def gate(T):
    return {"on": True, "heard": [], "buf": []}


def test_every_segment_that_counted_toward_the_start_is_transcribed(T):
    """Client: 2 s at +0, 1 s at +24, 2.5 s at +28. The third one reaches 5 s at +28: the +0 segment is 27 s old, it
    counted, so it must be in the buffer (the old 20 s buffer had already dropped it)."""
    st = gate(T)
    first = seg(T, "them", T0 + 2, 2.0)
    mid = seg(T, "them", T0 + 25, 1.0)
    last = seg(T, "them", T0 + 29, 2.5)
    assert not T.standby_observe(st, first, T0 + 2)
    assert not T.standby_observe(st, mid, T0 + 25)
    assert T.standby_observe(st, last, T0 + 29)           # 2 + 1 + 2.5 s of the client's speech within 30 s
    assert st["buf"] == [first, mid, last]


def test_owner_speech_never_starts_the_call_but_is_kept_for_the_switch(T):
    st = gate(T)
    me = seg(T, "me", T0 + 6, 4.0)
    assert not T.standby_observe(st, me, T0 + 6)           # the owner talking in the room: still waiting
    assert not T.standby_observe(st, seg(T, "me", T0 + 12, 5.0), T0 + 12)
    them = seg(T, "them", T0 + 20, 5.0)
    assert T.standby_observe(st, them, T0 + 20)
    assert [s.channel for s in st["buf"]] == ["me", "me", "them"]


def test_speech_older_than_the_window_does_not_count_but_is_kept(T):
    st = gate(T)
    old = seg(T, "them", T0 + 2, 4.0)
    assert not T.standby_observe(st, old, T0 + 2)
    late = seg(T, "them", T0 + 40, 3.0)                    # 4 s of speech is 38 s old: 3 s alone is not enough
    assert not T.standby_observe(st, late, T0 + 40)
    assert st["buf"] == [old, late]                        # PB-268: the buffer keeps 120 s, the count stays 30 s


def test_progress_is_the_seconds_counted_so_far(T):
    st = gate(T)
    T.standby_observe(st, seg(T, "them", T0 + 3, 2.0), T0 + 3)
    T.standby_observe(st, seg(T, "me", T0 + 5, 3.0), T0 + 5)
    assert T.standby_heard_s(st, T0 + 6) == pytest.approx(2.0)
    assert T.standby_heard_s(st, T0 + 40) == 0.0           # expired


def test_real_segmenters_system_first_mic_silent_then_mic(T):
    """A slow opening with the production segmenters: the call channel carries speech, the mic is digital silence
    for the first 30 s, then the owner speaks. Nothing from the mic is needed for the switch or for the buffer."""
    q = queue.Queue()
    cfg = dict(T.DEFAULTS)
    them, me = T.Segmenter("them", cfg, q), T.Segmenter("me", cfg, q)
    for s in (them, me):
        s.vad.is_speech = lambda f: float(np.max(np.abs(f))) > 0.004     # deterministic VAD
    voice = np.full(int(2.0 * T.SR) // T.FRAME * T.FRAME, 0.2, dtype=np.float32)
    quiet = lambda s: np.zeros(int(s * T.SR), dtype=np.float32)
    # the segmenters stamp segments with the wall clock: the call side is fed in steps, the clock is moved by hand
    clock = [T0]
    real_now = T.now
    T.now = lambda: clock[0]
    try:
        stream = [("them", voice), ("them", quiet(10.0)), ("them", voice), ("them", quiet(10.0)),
                  ("them", voice), ("them", quiet(1.0))]
        segs, st = [], gate(T)
        fired = []
        for _ch, audio in stream:
            them.feed(audio)
            clock[0] += len(audio) / T.SR
            me.feed(quiet(len(audio) / T.SR))             # the owner's mic is digital silence the whole time
            while not q.empty():
                s = q.get_nowait()
                segs.append(s)
                fired.append(T.standby_observe(st, s, clock[0]))
        assert [s.channel for s in segs] == ["them", "them", "them"]
        assert fired == [False, False, True]              # 6 s of speech over 27 s: the switch is at the third phrase
        assert st["buf"] == segs                          # the first phrase is 27 s old: kept, so it is transcribed
        # then the owner speaks: it neither starts anything (already started) nor is it lost
        me.feed(voice)
        me.feed(quiet(1.0))
        mine = q.get_nowait()
        assert mine.channel == "me" and not T.standby_observe({"heard": [], "buf": []}, mine, clock[0])
    finally:
        T.now = real_now
