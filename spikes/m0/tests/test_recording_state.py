"""rules/recording.yaml: the recorder's Mic and Call levels and silence seconds."""
import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "recorder/src/transcriber.py"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_rec", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_rec"] = mod
    spec.loader.exec_module(mod)
    return mod


class Seg:
    def __init__(self, peak, muted=False):
        self.peak, self.muted = peak, muted

    def recent_peak(self):
        return self.peak


def test_levels_and_silence(T):
    heard = {"me": 0.0, "them": 0.0}
    r = T.audio_levels({"me": Seg(0.02), "them": Seg(0.0)}, heard, 31.0)
    assert r == {"mic_level": 0.4, "mic_silent_s": 0, "call_level": 0.0, "call_silent_s": 31}
    r = T.audio_levels({"me": Seg(0.0, muted=True), "them": Seg(0.01)}, heard, 40.0)
    assert r["mic_silent_s"] == 0 and r["call_silent_s"] == 0 and r["call_level"] == 0.2


def test_tap_recovery_once_when_zeros_while_the_output_plays(T):
    """0.8.7 (rules/recording.yaml > tap_recovery): 45 s of zeros while the speakers play = rebuild the tap once."""
    asked = []

    def playing():
        asked.append(1)
        return True
    assert not T.tap_recovery(now_t=44, live=True, zero_since=0, output_playing=playing, done=False)
    assert not asked, "the output device is asked only when everything else holds"
    assert T.tap_recovery(now_t=45, live=True, zero_since=0, output_playing=playing, done=False)
    assert not T.tap_recovery(now_t=200, live=True, zero_since=0, output_playing=True, done=True), "once per call"
    assert not T.tap_recovery(now_t=100, live=True, zero_since=0, output_playing=False, done=False), "nothing plays: real silence"
    assert not T.tap_recovery(now_t=100, live=False, zero_since=0, output_playing=True, done=False), "standby is not live"
    assert not T.tap_recovery(now_t=100, live=True, zero_since=80, output_playing=True, done=False), "sound resets the clock"


def test_tap_recovery_rule_is_in_the_rules():
    import yaml
    doc = yaml.safe_load((SRC.parents[2] / "rules" / "recording.yaml").read_text(encoding="utf-8"))
    tr = doc["tap_recovery"]
    assert tr["zero_s"] == 45 and "output device" in tr["never"]


CFG = {"vad_mode": 2, "gap_resync": 1.0, "pre_roll": 0.3, "end_silence": 0.6, "max_segment": 12.0,
       "min_segment": 0.3, "min_voiced": 0.3, "min_rms": 0.004}


class Clock:
    def __init__(self, T, monkeypatch):
        self.t = 1000.0
        monkeypatch.setattr(T, "now", lambda: self.t)


def _feed(T, clock, sg, seconds, loud, chunk=0.1):
    import numpy as np
    n = int(T.SR * chunk)
    for _ in range(int(round(seconds / chunk))):
        clock.t += chunk
        sg.feed(np.full(n, 0.2 if loud else 0.0, dtype=np.float32) * (np.arange(n) % 2 * 2 - 1))


def _segs(T):
    import queue
    return {"me": T.Segmenter("me", CFG, queue.Queue()), "them": T.Segmenter("them", CFG, queue.Queue())}


def test_the_silence_counts_from_the_last_loud_frame_not_the_meters_window(T, monkeypatch):
    """QA run 47 (main b6568081): the call's sound ended at 335 s and the end question came at 377 s, because the
    silence counted from the loudest frame of the 15 s meter window. 20 s after the last loud frame it must be ~20."""
    clock = Clock(T, monkeypatch)
    segs = _segs(T)
    heard = {"me": clock.t, "them": clock.t}
    _feed(T, clock, segs["them"], 5, loud=True)
    last_loud = clock.t
    r = {}
    while clock.t < last_loud + 20 - 1e-6:
        _feed(T, clock, segs["them"], 2, loud=False)
        r = T.audio_levels(segs, heard, clock.t)
    assert 19 <= r["call_silent_s"] <= 20, r
    assert r["call_level"] == 0.0, "15 s of zeros: the meter shows nothing"


def test_frames_that_stop_arriving_count_as_silence(T, monkeypatch):
    clock = Clock(T, monkeypatch)
    segs = _segs(T)
    heard = {"me": clock.t, "them": clock.t}
    _feed(T, clock, segs["them"], 3, loud=True)
    clock.t += 25                                   # the tap stopped: no frames at all
    r = T.audio_levels(segs, heard, clock.t)
    assert r["call_silent_s"] == 25, r


def test_a_muted_mic_and_a_paused_call_are_not_silence(T, monkeypatch):
    clock = Clock(T, monkeypatch)
    segs = _segs(T)
    heard = {"me": clock.t, "them": clock.t}
    segs["me"].set_muted(True)
    segs["them"].set_paused(True)
    clock.t += 40
    r = T.audio_levels(segs, heard, clock.t)
    assert r["mic_silent_s"] == 0 and r["call_silent_s"] == 0, r


def test_an_11_s_pause_does_not_end_the_call(T, monkeypatch):
    """The other side pauses for 11 s while the meeting app has let go of the mic: no question, no stop."""
    mspec = importlib.util.spec_from_file_location("lt_meeting_end_rec", SRC.parent / "meeting_end.py")
    M = importlib.util.module_from_spec(mspec)
    sys.modules["lt_meeting_end_rec"] = M
    mspec.loader.exec_module(M)
    clock = Clock(T, monkeypatch)
    segs = _segs(T)
    heard = {"me": clock.t, "them": clock.t}
    pol = M.MeetingEndPolicy()
    for _ in range(6):                               # a meeting holds the mic for 12 s
        _feed(T, clock, segs["them"], 2, loud=True)
        pol.tick(["Zoom.exe"], T.audio_levels(segs, heard, clock.t)["call_silent_s"], clock.t)
    actions, top = [], 0
    for rnd in range(3):                             # released: talk 4 s, pause 11 s, three times
        for loud, secs in ((True, 4), (False, 11)):
            for _ in range(int(secs / 1)):
                _feed(T, clock, segs["them"], 1, loud=loud)
                if round(clock.t * 10) % 20 == 0:
                    s = T.audio_levels(segs, heard, clock.t)["call_silent_s"]
                    top = max(top, s)
                    actions.append(pol.tick([], s, clock.t).action)
    assert 9 <= top <= 11, top
    assert set(actions) == {"none"}, actions
