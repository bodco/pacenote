"""PB-245: the other side's lines showed only after the Mac owner began to speak (tester report 11.12, 0.32.0).

The reported order is run through the real recorder path: both Segmenters, asr_segment with LangShare (FakeWhisper
stands in for the model) and the Writer that the tips window tails. The call side speaks first while the mic is
digital silence (or muted), then the owner speaks. These are regression guards: they pass on the old code too, which
is the evidence that the recorder path after the audio does not wait for the mic. The cause was not reproduced
here; see the task page for the diagnostics asked from the testers.

The last tests cover acceptance criterion 4: a call channel that gives only exact zeros while the speakers play is
reported (status call_audio = "zeros"), in standby too."""
import importlib.util
import queue
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
T0 = 1_700_000_000.0
# the tips window's row parser (app/Resources/tips/feed.js, TR_RX)
TR_RX = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?)(?: \[(S\d+)\])? \(([\w+-]+)\): (.*)$")


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb245_order", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb245_order"] = mod
    spec.loader.exec_module(mod)
    return mod


class Rig:
    """The recorder path from the audio chunks to the transcript file, on a hand-moved clock."""

    def __init__(self, T, tmp_path, monkeypatch, mic_muted=False):
        self.T = T
        self.clock = [T0]
        monkeypatch.setattr(T, "now", lambda: self.clock[0])
        monkeypatch.setattr(T, "log", lambda msg: None)
        self.cfg = dict(T.DEFAULTS)
        self.q = queue.Queue()
        self.segs = {ch: T.Segmenter(ch, self.cfg, self.q) for ch in ("me", "them")}
        for s in self.segs.values():
            s.vad.is_speech = lambda f: float(np.max(np.abs(f))) > 0.004     # deterministic VAD
        if mic_muted:
            self.segs["me"].set_muted(True)
        self.path = tmp_path / "call.md"
        self.writer = T.Writer(self.path, self.cfg, "# call\n\n", them_speech=lambda: self.segs["them"].last_speech_at)
        self.whisper = T.FakeWhisper(self.cfg)
        self.share = T.LangShare(self.cfg["langs"])
        self.last_lang = {"me": "uk", "them": "uk"}

    def feed(self, ch: str, audio: np.ndarray) -> None:
        """`audio` on one channel; the other one gets digital silence of the same length, as audiocap sends it."""
        other = "me" if ch == "them" else "them"
        self.segs[ch].feed(audio)
        self.segs[other].feed(np.zeros(len(audio), dtype=np.float32))
        self.clock[0] += len(audio) / self.T.SR
        while not self.q.empty():
            seg = self.q.get_nowait()
            res = self.T.asr_segment(self.whisper, seg, self.cfg, self.share, self.last_lang, None, set())
            assert res is not None, f"a {seg.channel} segment left no line"
            text, lang, src = res
            self.writer.add(self.T.Line(seg.channel, seg.t_start, lang, text, translated_from=src,
                                        created=self.clock[0]))   # Line's default reads the real clock
        self.writer.tick()

    def rows(self) -> list[tuple[str, str]]:
        out = []
        for raw in self.path.read_text(encoding="utf-8").splitlines():
            m = TR_RX.match(raw)
            if m:
                out.append(("me" if m.group(2) == self.cfg["me_label"] else "them", m.group(5)))
        return out


def voice(T, s=2.0, level=0.2):
    return np.full(int(s * T.SR) // T.FRAME * T.FRAME, level, dtype=np.float32)


def quiet(T, s):
    return np.zeros(int(s * T.SR), dtype=np.float32)


@pytest.mark.parametrize("mic_muted", [False, True])
def test_call_side_lines_are_written_before_the_owner_says_anything(T, tmp_path, monkeypatch, mic_muted):
    rig = Rig(T, tmp_path, monkeypatch, mic_muted=mic_muted)
    for _ in range(3):                                   # the client: three phrases, the owner silent (or muted)
        rig.feed("them", voice(T))
        rig.feed("them", quiet(T, 1.5))
    rows = rig.rows()
    assert [ch for ch, _ in rows] == ["them", "them", "them"]     # in the file the tips window tails, no mic needed
    if mic_muted:
        return
    rig.feed("them", quiet(T, 5.0))                      # past echo_window: FakeWhisper's texts look alike
    rig.feed("me", voice(T, level=0.3))                  # then the owner speaks
    rig.feed("me", quiet(T, 1.5))
    rig.clock[0] += rig.cfg["mic_hold"] + 0.1            # a mic line waits mic_hold at most (echo check)
    rig.writer.tick()
    assert [ch for ch, _ in rig.rows()] == ["them", "them", "them", "me"]
    assert rig.rows()[:3] == rows                        # the owner's line adds a row, it does not release old ones


def test_language_share_does_not_hold_the_call_side_until_the_mic_counts(T):
    """Candidate (c): the call side is decoded the same before and after the owner's speech is counted."""
    cfg = dict(T.DEFAULTS)
    share = T.LangShare(cfg["langs"])
    last = {"me": "uk", "them": "uk"}
    w = T.FakeWhisper(cfg)
    order = ["them", "them", "me", "them"]
    out = []
    for i, ch in enumerate(order):
        audio = np.full(int(2.0 * T.SR), 0.2 + i * 0.01, dtype=np.float32)
        seg = T.Segment(ch, T0 + 3 * i, T0 + 3 * i + 2.0, audio, voiced_s=2.0)
        out.append(T.asr_segment(w, seg, cfg, share, last, None, set()))
    assert all(r is not None for r in out)
    assert [r[1] for r in out] == ["uk", "uk", "uk", "uk"]


def test_call_audio_zeros_while_the_speakers_play_is_reported(T):
    asked = []

    def playing():
        asked.append(1)
        return True

    assert T.call_audio_state(now_t=T0 + 44, zero_since=T0, output_playing=playing, zero_s=45) == "ok"
    assert asked == []                                   # the output is asked only once the zeros are long enough
    assert T.call_audio_state(now_t=T0 + 46, zero_since=T0, output_playing=playing, zero_s=45) == "zeros"
    assert T.call_audio_state(now_t=T0 + 46, zero_since=T0, output_playing=False, zero_s=45) == "ok"   # nothing plays


def _clock(T, ep, *, last, started, now_t):
    return T.call_audio_zero_clock(last_nonzero=last, started_at=started, now_t=now_t, episode=ep)


def test_pb410_rebuild_with_only_zeros_keeps_the_warning(T):
    # zeros since T0, warning raised; the tap is rebuilt at T0+60 (started_at moves), still nothing heard
    z, ep = _clock(T, T0, last=None, started=T0 + 60, now_t=T0 + 70)
    assert (z, ep) == (T0, T0)
    assert T.call_audio_state(now_t=T0 + 70, zero_since=z, output_playing=True, zero_s=45) == "zeros"
    # zero frames only: a last_nonzero from before the episode changes nothing
    z, ep = _clock(T, T0, last=T0 - 5, started=T0 + 60, now_t=T0 + 70)
    assert z == T0 and ep == T0


def test_pb410_non_zero_samples_after_a_rebuild_clear_the_warning(T):
    z, ep = _clock(T, T0, last=T0 + 65, started=T0 + 60, now_t=T0 + 70)
    assert ep is None and z == T0 + 65
    assert T.call_audio_state(now_t=T0 + 70, zero_since=z, output_playing=True, zero_s=45) == "ok"


def test_pb410_quiet_call_that_gets_sound_clears_at_once(T):
    z, ep = _clock(T, T0, last=T0 + 80, started=T0 - 10, now_t=T0 + 81)
    assert ep is None
    assert T.call_audio_state(now_t=T0 + 81, zero_since=z, output_playing=True, zero_s=45) == "ok"


def _pass(T, st, **kw):
    r = T.call_audio_report(episode=st["ep"], prev=st["ca"], output_playing=True, zero_s=45, **kw)
    st["ep"], st["ca"] = r["episode"], r["ca"]
    return r


def test_pb410_report_passes_rebuild_with_zeros_never_says_again(T):
    st = {"ep": None, "ca": "ok"}
    r = _pass(T, st, alive=True, last_nonzero=None, started_at=T0, now_t=T0 + 50)
    assert (r["ca"], r["log"]) == ("zeros", "zeros")
    # the rebuild: process gone for a pass, then a new one that started later and still gives zeros
    r = _pass(T, st, alive=False, last_nonzero=None, started_at=T0, now_t=T0 + 60)
    assert (r["ca"], r["log"]) == ("zeros", None)
    r = _pass(T, st, alive=True, last_nonzero=None, started_at=T0 + 61, now_t=T0 + 70)
    assert (r["ca"], r["log"], r["z_since"]) == ("zeros", None, T0)
    # real sound arrives: ok, and only now "again"
    r = _pass(T, st, alive=True, last_nonzero=T0 + 75, started_at=T0 + 61, now_t=T0 + 80)
    assert (r["ca"], r["log"]) == ("ok", "again")


def test_pb410_report_quiet_call_gets_sound_clears_next_pass(T):
    st = {"ep": None, "ca": "ok"}
    _pass(T, st, alive=True, last_nonzero=None, started_at=T0, now_t=T0 + 50)
    r = _pass(T, st, alive=True, last_nonzero=T0 + 55, started_at=T0, now_t=T0 + 60)
    assert (r["ca"], r["log"], r["episode"]) == ("ok", "again", None)


def test_pb410_report_dead_tap_without_episode_stays_ok(T):
    st = {"ep": None, "ca": "ok"}
    r = _pass(T, st, alive=False, last_nonzero=None, started_at=T0, now_t=T0 + 60)
    assert (r["ca"], r["log"]) == ("ok", None)


def test_pb410_without_an_episode_the_clock_starts_at_the_tap(T):
    assert _clock(T, None, last=None, started=T0 + 60, now_t=T0 + 70) == (T0 + 60, None)
