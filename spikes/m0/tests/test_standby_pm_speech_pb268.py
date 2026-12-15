"""PB-268: a call where only the PM talks never started. Standby waited for the other side, and the PM's own speech
was dropped once it was older than the 30 s window. Now the PM's speech also starts the call when the call is a
meeting (the calendar event has a meeting link, or another app held the mic at the start), the standby buffer keeps
the last 120 s of both channels, and the seconds the PM spoke are in the status (the window asks after 30 s)."""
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
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb268", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb268"] = mod
    spec.loader.exec_module(mod)
    return mod


def seg(T, ch, t_end, speech_s):
    audio = np.zeros(int(speech_s * T.SR), dtype=np.float32)
    return T.Segment(ch, t_end - speech_s, t_end, audio, voiced_s=speech_s)


def feed_mic(T, st, seconds, cfg):
    """`seconds` of the PM's speech through the production mic segmenter (deterministic VAD, a hand-moved clock),
    no system audio at all. Returns the segments and what standby_observe said for each."""
    q = queue.Queue()
    me = T.Segmenter("me", dict(T.DEFAULTS), q)
    me.vad.is_speech = lambda f: float(np.max(np.abs(f))) > 0.004
    phrase = np.full(int(8.0 * T.SR) // T.FRAME * T.FRAME, 0.2, dtype=np.float32)
    pause = np.zeros(int(2.0 * T.SR), dtype=np.float32)
    clock = [T0]
    real_now = T.now
    T.now = lambda: clock[0]
    segs, fired = [], []
    st["written"] = []
    try:
        for _ in range(int(seconds // 10)):         # 8 s phrase + 2 s pause = 10 s of mic audio
            for audio in (phrase, pause):
                me.feed(audio)
                clock[0] += len(audio) / T.SR
                while not q.empty():
                    s = q.get_nowait()
                    segs.append(s)
                    if not st["on"]:                # live: the recorder transcribes it at once
                        st["written"].append(s)
                        continue
                    fired.append(T.standby_observe(st, s, clock[0], float(cfg.get("standby_auto_s", 5))))
                    if fired[-1]:                   # go_live: the buffer goes to transcription
                        st["written"] += st["buf"]
                        st["buf"], st["on"] = [], False
    finally:
        T.now = real_now
    return segs, fired, clock[0]


def test_pm_alone_on_a_calendar_call_starts_it_and_nothing_is_lost(T, tmp_path):
    """Acceptance 1: 60 s of mic speech, no system speech, the call has a calendar event. Before the fix nothing ever
    started (every mic segment returned False) and so nothing was written. Now the first phrase starts the call and
    every mic segment heard is in the buffer that go_live transcribes."""
    cfg = {"standby": True, "meeting_event": True, "standby_auto_s": 5}
    st = T.standby_begin(cfg, tmp_path)
    segs, fired, _ = feed_mic(T, st, 60, cfg)
    assert segs and all(s.channel == "me" for s in segs)
    assert any(fired), "the PM's own speech on a meeting never started the call"
    assert not st["on"]
    assert st["written"] == segs                    # every phrase of the 60 s is transcribed, none lost
    assert sum(s.speech_s for s in st["written"]) >= 45


def test_pm_in_the_room_without_a_meeting_never_starts_it(T, tmp_path):
    """Acceptance 2: in-room chatter before an in-person meeting (no event, no link, no meeting app) still waits."""
    cfg = {"standby": True, "standby_auto_s": 5}
    st = T.standby_begin(cfg, tmp_path)
    _, fired, _ = feed_mic(T, st, 60, cfg)
    assert not any(fired)


def test_the_buffer_keeps_the_last_120_s_of_both_channels(T, tmp_path):
    """Acceptance 3: 60 s of the PM talking in the room, then the client speaks: all of it is transcribed on go live
    (the old 30 s buffer dropped the first half)."""
    cfg = {"standby": True, "standby_auto_s": 5}
    st = T.standby_begin(cfg, tmp_path)
    segs, _, t = feed_mic(T, st, 60, cfg)
    them = seg(T, "them", t + 3, 5.0)
    assert T.standby_observe(st, them, t + 3)
    assert st["buf"] == segs + [them]
    old = seg(T, "me", T0 + 5, 4.0)
    st2 = T.standby_begin(cfg, tmp_path)
    T.standby_observe(st2, old, T0 + 5)
    late = seg(T, "them", T0 + 130, 1.0)
    T.standby_observe(st2, late, T0 + 130)
    assert st2["buf"] == [late]                     # 125 s old: past the 120 s buffer


def test_pm_speech_seconds_for_the_window_ask(T, tmp_path):
    """Acceptance 4: the status carries how long the PM spoke in standby; the window asks at 30 s."""
    st = T.standby_begin({"standby": True}, tmp_path)
    for k in range(4):
        T.standby_observe(st, seg(T, "me", T0 + 10 * (k + 1), 8.0), T0 + 10 * (k + 1))
    assert T.standby_me_s(st, T0 + 41) == pytest.approx(32.0)
    assert T.standby_me_s(st, T0 + 41) >= T.STANDBY_ME_ASK_S
    assert T.standby_heard_s(st, T0 + 41) == 0.0     # the PM's voice is never the other side's


def test_a_meeting_app_holding_the_mic_lets_the_pm_start_it(T, tmp_path):
    """Another app held the microphone when the call was started (the app checks it before the recorder opens it)."""
    st = T.standby_begin({"standby": True, "meeting_app": True}, tmp_path)
    assert not T.standby_observe(st, seg(T, "me", T0 + 3, 3.0), T0 + 3)       # 3 of 5 s
    assert T.standby_observe(st, seg(T, "me", T0 + 6, 2.0), T0 + 6)


def test_the_pm_counts_inside_the_30_s_window_like_the_other_side(T, tmp_path):
    st = T.standby_begin({"standby": True, "meeting_event": True}, tmp_path)
    assert not T.standby_observe(st, seg(T, "me", T0 + 4, 4.0), T0 + 4)
    assert not T.standby_observe(st, seg(T, "me", T0 + 40, 2.0), T0 + 40)     # the 4 s are 36 s old
    assert len(st["buf"]) == 2                                                # but both are kept


def test_start_request_signal(T):
    assert T.standby_pm_signal({"meeting_event": True})
    assert T.standby_pm_signal({"meeting_app": True})
    assert not T.standby_pm_signal({})
    assert not T.standby_pm_signal({"meeting_event": False, "meeting_app": False})
    assert not T.standby_pm_signal({"meeting_event": "yes"})                  # only a real boolean from the app


def test_buffered_speech_is_not_counted_as_transcription_lag():
    src = SRC.read_text(encoding="utf-8")
    assert 'standby["flushed_to"] = max(' in src
    assert 'if seg.t_end > standby.get("flushed_to", 0.0):' in src
