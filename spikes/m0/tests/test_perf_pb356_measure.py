"""PB-356: the measurement script (perf_pb356_measure.py) runs end to end on a fake faster_whisper, reports the threads
it passed, and its queue numbers tell a model that keeps up from one that falls behind."""
import json
import sys
import types
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE))
import perf_pb356_measure as M  # noqa: E402


def _fake(monkeypatch, decode_s: float):
    seen = {"detect": 0, "calls": 0}

    class Seg:
        text, no_speech_prob, avg_logprob, compression_ratio = "", 0.0, 0.0, 1.0

    class WM:
        def __init__(self, repo, **kw):
            seen.update(kw)

        def transcribe(self, audio, **kw):
            seen["calls"] += 1
            if seen["calls"] > 1:             # the first call is the warm-up, free
                M.time.sleep(decode_s)
            return iter([Seg()]), types.SimpleNamespace(language=kw.get("language") or "en")

        def detect_language(self, audio):
            seen["detect"] += 1
            return "en", 1.0, [("en", 0.9), ("uk", 0.1)]

    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = WM
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    return seen


def _wav(path: Path, seconds: float) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(M.FW.SR)
        w.writeframes(np.zeros(int(seconds * M.FW.SR), dtype=np.int16).tobytes())
    return path


def _run(capsys, *args):
    assert M.main(list(args)) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_keeps_up_when_decode_is_faster_than_the_segments(monkeypatch, tmp_path, capsys):
    seen = _fake(monkeypatch, 0.05)
    monkeypatch.setattr(M.FW, "physical_cores", lambda: 8)
    out = _run(capsys, "--wav", str(_wav(tmp_path / "a.wav", 3.0)), "--seg-s", "1", "--hub", str(tmp_path),
               "--threads", "cap", "--priority", "normal")
    assert seen["cpu_threads"] == 4 and out["cpu_threads"] == 4
    assert out["queue_peak_segments"] <= 1 and not out["fell_behind"]
    assert seen["detect"] == 3            # uk,en: the detector runs on every segment, as in a call
    assert out["audio_s"] == 3.0


def test_falls_behind_when_decode_is_slower_than_the_segments(monkeypatch, tmp_path, capsys):
    seen = _fake(monkeypatch, 3.0)
    out = _run(capsys, "--wav", str(_wav(tmp_path / "b.wav", 4.0)), "--seg-s", "1", "--hub", str(tmp_path),
               "--threads", "0", "--priority", "normal", "--langs", "en")
    assert seen["cpu_threads"] == 0       # main's behaviour: 0 is passed raw to the library
    assert out["fell_behind"] and out["queue_peak_segments"] > 1
    assert out["lag_after_end_s"] > 1.0
    assert seen["detect"] == 0            # one language: no detector


def test_deadline_stops_a_run_that_falls_far_behind_and_still_reports(monkeypatch, tmp_path, capsys):
    _fake(monkeypatch, 2.0)
    out = _run(capsys, "--wav", str(_wav(tmp_path / "c.wav", 6.0)), "--seg-s", "1", "--hub", str(tmp_path),
               "--threads", "2", "--priority", "normal", "--langs", "en", "--deadline-s", "2.5")
    assert out["stopped_early"] and out["fell_behind"]
    assert out["segments_total"] == 6 and 1 <= out["segments_done"] < 6
    assert out["behind_at_end_s"] > 0.5
    assert out["wall_s"] < 8.0            # without the deadline this run takes about 13 s


def test_reference_is_tiled_to_the_exact_length():
    a = np.arange(10, dtype=np.float32)
    out = M.tile_to(a, 25 / M.FW.SR)
    assert len(out) == 25 and out[10] == 0 and out[24] == 4
    assert len(M.tile_to(np.ones(M.FW.SR * 3, dtype=np.float32), 1.0)) == M.FW.SR


def test_reference_text_is_neutral_and_the_tts_writes_16k_mono(tmp_path):
    assert "Mike" in M.REF_TEXT and "Emily" in M.REF_TEXT and chr(0x2014) not in M.REF_TEXT
    cmd = M.tts_command(tmp_path / "t.txt", tmp_path / "o.wav")
    assert cmd[0] == "powershell.exe" and "SpeechAudioFormatInfo(16000" in cmd[-1] and "::Mono" in cmd[-1]
    assert str(tmp_path / "o.wav") in cmd[-1]


def test_a_silent_or_tiny_reference_is_refused():
    import pytest
    with pytest.raises(SystemExit):
        M.check_speech(np.zeros(M.FW.SR * 20, dtype=np.float32))
    with pytest.raises(SystemExit):
        M.check_speech(np.full(M.FW.SR * 5, 0.3, dtype=np.float32))
    speech = np.sin(np.arange(M.FW.SR * 12) / 8.0).astype(np.float32) * 0.3
    assert len(M.check_speech(speech)) == M.FW.SR * 12


def test_all_runs_main_branch_and_four_core_setups_in_order(monkeypatch, tmp_path, capsys):
    calls = []

    def child(argv):
        calls.append(argv)
        return json.dumps({"cpu_threads": 0 if "0" in argv else 4, "queue_peak_segments": 1, "fell_behind": False})

    monkeypatch.setattr(M, "_child", child)
    wav = str(_wav(tmp_path / "d.wav", 1.0))
    assert M.main(["--all", "--wav", wav, "--hub", str(tmp_path)]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.strip().splitlines()]
    assert [x.get("setup") for x in lines[:3]] == ["main", "branch", "four_core_pc"]
    assert set(lines[3]["summary"]) == {"main", "branch", "four_core_pc"} and lines[3]["reference"] == "file"
    for argv, (_, setup) in zip(calls, M.SETUPS):
        assert argv[:2] == ["--wav", wav] and argv[-6:-2] == setup and "--hub" in argv
        assert argv[-2:] == ["--deadline-s", "0.0"]      # a given file keeps no limit
