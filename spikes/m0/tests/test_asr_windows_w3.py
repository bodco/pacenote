"""W3 (cross-platform plan): the speech model on Windows follows the same rules as on the Mac (PB-263, PB-271).

One decision logic (asr_choice.pick, resolve, Backlog), two model lists: MLX on the Mac, faster-whisper on Windows.
The thresholds are shared objects, so a change of first_run or backlog moves both platforms. The live default on
Windows is Small (the only model a CPU keeps up with) and is never swapped for a lighter one by itself (owner rule
05.12, PB-271): a computer too slow for it gets a lagging transcript, not a worse model. A file is transcribed with
Medium. No faster-whisper needed: the measures are numbers."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import asr_choice as AC  # noqa: E402

W = AC.RULES_WIN
MEDIUM = "Systran/faster-whisper-medium"
SMALL = "Systran/faster-whisper-small"


def test_windows_rules_mirror_the_yaml():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))["windows"]
    for k in ("backend", "compute", "models", "file_model", "max_wer"):
        assert doc[k] == W[k], k


def test_one_set_of_thresholds_for_both_platforms():
    assert W["first_run"] is AC.RULES["first_run"]
    assert W["backlog"] is AC.RULES["backlog"]


def test_platform_picks_its_model_list():
    assert AC.rules_for("win32") is W
    assert AC.rules_for("darwin") is AC.RULES


def test_the_live_default_meets_the_quality_bar_in_every_language():
    for lang, bar in W["max_wer"].items():
        assert W["models"][0]["ref_wer"][lang] <= bar, lang
        assert W["file_model"]["ref_wer"][lang] <= W["models"][0]["ref_wer"][lang] + 0.5, lang


def test_too_slow_keeps_the_default_and_says_it_lags():
    # i7-10700 in the W2 spike: small about 4 s per phrase, below real time with two channels
    m = {SMALL: {"power": 0.8}}
    assert AC.pick(m, False, W) == SMALL and AC.pick(m, True, W) == SMALL
    assert AC.keeps_up(m, SMALL, False, W) is False          # the client shows the lag
    assert AC.keeps_up({SMALL: {"power": 9.0}}, SMALL, False, W) is True
    assert AC.keeps_up({}, SMALL, False, W) is None
    assert AC.resolve(None, {"measured": m}, False, lambda x: True, W) == {"model": SMALL, "source": "measured",
                                                                            "wanted": None}


def test_file_transcription_takes_the_heavier_model():
    assert AC.resolve_file(None, {}, lambda x: True, W) == {"model": MEDIUM, "source": "default", "wanted": None}
    assert AC.resolve_file(None, {}, lambda x: x == SMALL, W) == {"model": SMALL, "source": "default",
                                                                 "wanted": MEDIUM}


def test_mac_file_transcription_is_unchanged():
    dflt = AC.default_repo()
    assert AC.resolve_file(None, {}, lambda x: True) == {"model": dflt, "source": "default", "wanted": None}


def test_windows_power_status():
    assert AC.parse_power_status(0) is True
    assert AC.parse_power_status(1) is False
    assert AC.parse_power_status(255) is None


def test_ctranslate2_snapshot_counts_as_installed(tmp_path):
    snap = tmp_path / "models--Systran--faster-whisper-small" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    assert not AC.installed(SMALL, tmp_path)
    (snap / "model.bin").write_bytes(b"x")
    assert AC.installed(SMALL, tmp_path)


def test_sapi_text_never_goes_through_the_command_line():
    assert "ReadAllText($env:PN_SAPI_IN)" in AC._SAPI_PS and "Speak('" not in AC._SAPI_PS
