"""W4 step 3: the platform layer of the core on Windows. The recorder is the same file on both platforms; only the
speech backend (faster-whisper on Windows, MLX on the Mac, from asr_choice.rules_for), the audio helper's name, the
tips window (the Windows shell's own) and the clock's zone differ. The transcript lag the panel shows comes from
status.json (queue_s, asr_behind: PB-271's flag, not a second one)."""
import os
import queue
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import asr_choice as AC  # noqa: E402
import transcriber as T  # noqa: E402

SMALL = "Systran/faster-whisper-small"


def test_windows_clock_zones_are_iana_and_unknown_ones_are_none():
    assert T.windows_timezone("FLE Standard Time") == "Europe/Kyiv"
    assert T.windows_timezone("Pacific Standard Time") == "America/Los_Angeles"
    assert T.windows_timezone(" W. Europe Standard Time ") == "Europe/Berlin"
    assert T.windows_timezone("Nowhere Standard Time") is None
    if sys.platform == "win32":
        pytest.importorskip("tzdata")   # Windows has no system zone files: the core ships tzdata (core.lock)
    zoneinfo = pytest.importorskip("zoneinfo")
    for z in T.WIN_ZONES.values():
        zoneinfo.ZoneInfo(z)      # every mapped name is a real IANA zone (tzdata on Windows)


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry")
def test_this_windows_clock_gives_a_zone_or_none():
    z = T.local_timezone()
    assert z is None or z in T.WIN_ZONES.values()


def test_the_backend_follows_the_platform(monkeypatch):
    made = []
    monkeypatch.setattr(T, "CT2Whisper", lambda cfg: made.append("ct2") or "ct2")
    monkeypatch.setattr(T, "Whisper", lambda cfg: made.append("mlx") or "mlx")
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: AC.RULES_WIN)
    assert T.new_whisper({}) == "ct2"
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: AC.RULES)
    assert T.new_whisper({}) == "mlx"
    assert made == ["ct2", "mlx"]


def test_a_windows_call_takes_its_model_from_the_windows_list(monkeypatch, tmp_path):
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: AC.RULES_WIN)
    monkeypatch.setattr(AC, "on_battery", lambda: False)
    monkeypatch.setattr(AC, "installed", lambda repo, hub=None: True)
    monkeypatch.setattr(T, "ROOT", tmp_path)
    cfg = dict(T.DEFAULTS)             # the shipped default names the Mac model: not a pin on Windows
    r = T.resolve_model(cfg)
    assert (r["model"], r["source"]) == (SMALL, "default")
    assert cfg["model"] == SMALL
    cfg = dict(T.DEFAULTS, model=SMALL)
    assert T.resolve_model(cfg)["source"] == "default"


def test_a_call_measure_is_stored_with_the_windows_rules(monkeypatch, tmp_path):
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: AC.RULES_WIN)
    cfg = {"model": SMALL, "on_battery": False, "asr_model_source": "default"}
    speed = T.record_call_speed(cfg, {"audio_s": 600, "decode_s": 300}, root=tmp_path)
    assert speed == 2.0
    st = AC.load_state(tmp_path / AC.STATE_NAME)
    assert st["measured"][SMALL]["power"] == 2.0
    assert st["pick"]["power"] == SMALL


def test_the_audio_helper_has_its_platform_name():
    assert T.BIN.name == ("audiocap.exe" if sys.platform == "win32" else "audiocap")


def test_queue_seconds_count_the_waiting_speech_and_take_nothing():
    q = queue.Queue()
    for n in (16000, 8000, 32000):
        q.put(T.Segment("them", 0.0, n / 16000, np.zeros(n, dtype=np.float32)))
    assert T.queue_audio_s(q) == 3.5
    assert q.qsize() == 3
    assert T.queue_audio_s(queue.Queue()) == 0.0
    assert T.queue_audio_s(None) == 0.0


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows shell shows the tips")
def test_no_prompter_process_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "LOGS", tmp_path)
    monkeypatch.setattr(T, "STATE", tmp_path)
    T.launch_prompter("Call with Mike", tmp_path / "tips.md", tmp_path / "inbox.md")
    assert not (tmp_path / "prompter.pid").exists()
    assert "the Windows shell shows the tips" in (tmp_path / "transcriber.log").read_text(encoding="utf-8")


def _hub():
    for h in (os.environ.get("PACENOTE_WHISPER_HUB"), str(Path(os.environ.get("APPDATA", "")) / "LiveTips-dev" / "models")):
        if h and AC.installed(SMALL, Path(h)):
            return Path(h)
    return None


@pytest.mark.skipif(sys.platform != "win32", reason="faster-whisper and Windows speech synthesis")
def test_the_recorder_transcribes_speech_on_faster_whisper(monkeypatch, tmp_path):
    """The real backend through the recorder's own Whisper.transcribe: the same decode rules as on the Mac."""
    pytest.importorskip("faster_whisper")
    hub = _hub()
    if hub is None:
        pytest.skip("no Small model in the speech model cache")
    clip = AC._sapi_clip("Hello Mike, can we move the review to Thursday afternoon?", tmp_path / "c.wav")
    if clip is None:
        pytest.skip("no speech synthesis")
    monkeypatch.setenv("PACENOTE_WHISPER_HUB", str(hub))
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: AC.RULES_WIN)
    monkeypatch.setattr(T, "LOGS", tmp_path)
    w = T.new_whisper(dict(T.DEFAULTS, model=SMALL, langs=["en", "uk"], me_lang="en"))
    assert isinstance(w, T.CT2Whisper) and w.detector is not None
    out = w.mlx_whisper.transcribe(clip, language="en")
    text = out["text"].lower()
    assert "mike" in text and "thursday" in text, text
    probs = w.detector(clip[:16000 * 5])
    assert max(probs, key=probs.get) == "en"
    T.release_whisper()
    assert w.mlx_whisper.model is None and T._CT2_LIVE is None


def test_every_whisper_of_the_core_comes_from_the_platform_factory():
    """A call, a file and the tail of an earlier call all get their model through new_whisper (a direct Whisper(cfg)
    is MLX and fails on Windows; found when the file mode did that)."""
    import re
    for f in ("transcriber.py", "fromfile.py"):
        src = (REPO / "recorder" / "src" / f).read_text(encoding="utf-8")
        direct = [m.start() for m in re.finditer(r"(?<![\w.])(?:T\.)?Whisper\(cfg\)", src)]
        allowed = src.index("def new_whisper") if f == "transcriber.py" else -1
        assert all(allowed < i < allowed + 400 for i in direct), (f, direct)


def test_no_status_field_is_given_twice_in_one_update():
    """W4 step 4 found it on a real call: a field passed by name and again by **ASR.call_numbers() stops the call at
    its first status update (TypeError). Every status.update(...) that spreads call_numbers names none of its keys."""
    import ast
    import threading
    import types

    keys = set(AC.call_numbers({}, types.SimpleNamespace(peak=0, flag=threading.Event())))
    src = Path(T.__file__).read_text(encoding="utf-8")
    spreads = 0
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "update":
            named = {k.arg for k in node.keywords if k.arg}
            if any(k.arg is None and "call_numbers" in ast.unparse(k.value) for k in node.keywords):
                spreads += 1
                assert not named & keys, sorted(named & keys)
    assert spreads >= 1
