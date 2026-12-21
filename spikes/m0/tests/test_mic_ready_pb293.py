"""PB-293: microphone readiness on Windows.

audiocap.exe exits with 3 when Windows blocks the microphone (privacy settings, E_ACCESSDENIED); the recorder names it
in status.json as mic_audio = "blocked". A mic channel that gives exact digital zeros for 60 s (a dead or disabled
input) is mic_audio = "zeros". A quiet room is never a warning: it still has tiny non-zero samples."""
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
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb293", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb293"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_a_blocked_microphone_is_named_on_windows_only(T):
    err, blocked = T.capture_exit_error("mic", 3, "win32")
    assert blocked and "Windows blocks the microphone" in err and "exited with 3" in err
    # the Mac audiocap uses 3 for a failed rebuild of the system tap; the system source is never "blocked"
    assert T.capture_exit_error("mic", 3, "darwin") == ("audiocap mic exited with 3 (see logs/audiocap-mic.log)", False)
    assert T.capture_exit_error("system", 3, "win32")[1] is False
    assert T.capture_exit_error("mic", 2, "win32") == ("audiocap mic exited with 2 (see logs/audiocap-mic.log)", False)


def test_zeros_for_a_minute_warn_across_stall_restarts(T):
    # the anchor is the call's start (not the audiocap process start, which a stall restart resets every 20-60 s)
    s = T.mic_audio_state(now_t=T0 + 61, since=T0, last_nonzero=None, unmuted_at=0.0, muted=False, blocked=False)
    assert s == "zeros"
    assert T.mic_audio_state(now_t=T0 + 59, since=T0, last_nonzero=None, unmuted_at=0.0, muted=False,
                             blocked=False) == "ok"
    # one non-zero sample 30 s ago: the clock starts again
    assert T.mic_audio_state(now_t=T0 + 90, since=T0, last_nonzero=T0 + 60, unmuted_at=0.0, muted=False,
                             blocked=False) == "ok"


def test_muted_and_just_unmuted_never_warn_and_blocked_wins(T):
    assert T.mic_audio_state(now_t=T0 + 600, since=T0, last_nonzero=None, unmuted_at=0.0, muted=True,
                             blocked=False) == "ok"
    assert T.mic_audio_state(now_t=T0 + 600, since=T0, last_nonzero=None, unmuted_at=T0 + 580, muted=False,
                             blocked=False) == "ok"
    assert T.mic_audio_state(now_t=T0 + 1, since=T0, last_nonzero=None, unmuted_at=0.0, muted=False,
                             blocked=True) == "blocked"


def test_a_capture_that_cannot_start_drops_a_stale_blocked_flag(T, monkeypatch, tmp_path):
    """A blocked mic, then audiocap fails to start at all: the new error is not reported as "blocked"."""
    import threading
    monkeypatch.setattr(T, "LOGS", tmp_path)
    monkeypatch.setattr(T, "log", lambda msg: None)

    def no_start(*a, **k):
        raise OSError("not found")
    monkeypatch.setattr(T.subprocess, "Popen", no_start)
    stop = threading.Event()
    cap = T.Capture("mic", None, stop)
    cap.blocked = True
    monkeypatch.setattr(stop, "wait", lambda t=None: stop.set())   # one pass, no backoff sleep
    cap.run()
    assert cap.error.startswith("cannot start audiocap") and cap.blocked is False


def test_a_quiet_room_never_warns(T, monkeypatch):
    """Two minutes of room noise far below the speech level, through the real Segmenter: never "zeros"."""
    clock = [T0]
    monkeypatch.setattr(T, "now", lambda: clock[0])
    monkeypatch.setattr(T, "log", lambda msg: None)
    seg = T.Segmenter("me", dict(T.DEFAULTS), queue.Queue())
    seg.vad.is_speech = lambda f: False
    rng = np.random.default_rng(7)
    for _ in range(1200):                          # 120 s in 0.1 s chunks
        clock[0] += 0.1
        seg.feed((rng.standard_normal(1600) * 3e-5).astype(np.float32))   # about -90 dBFS, under the "silent" level
        st = T.mic_audio_state(now_t=clock[0], since=T0, last_nonzero=seg.last_nonzero, unmuted_at=seg.unmuted_at,
                               muted=seg.muted, blocked=False)
        assert st == "ok"
    assert seg.recent_peak() < 0.001                # the old "mic silent" level: quiet, yet not a warning
    # the same two minutes of exact zeros do warn
    for _ in range(610):
        clock[0] += 0.1
        seg.feed(np.zeros(1600, dtype=np.float32))
    assert T.mic_audio_state(now_t=clock[0], since=T0, last_nonzero=seg.last_nonzero, unmuted_at=seg.unmuted_at,
                             muted=seg.muted, blocked=False) == "zeros"
