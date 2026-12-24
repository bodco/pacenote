"""PB-356 (P-22): the speech model takes min(4, max(3, physical cores - 2)) threads in a call, from rules/asr.yaml.
Measured 24.12: 2 threads fall behind, 6 use more CPU than main (library default 4).
A fake faster_whisper captures cpu_threads; before the fix load_model passed 0 (the library default)."""
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402


def _fake(monkeypatch):
    seen = {}

    class WM:
        def __init__(self, repo, **kw):
            seen.update(kw)

    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = WM
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    return seen


def test_rule_matches_the_yaml():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))["windows"]
    assert doc["call_threads"] == FW.CALL_THREADS


@pytest.mark.parametrize("cores,want", [(2, 3), (4, 3), (6, 4), (8, 4), (16, 4), (1, 3), (5, 3)])
def test_cores_minus_reserve_between_min_and_max(cores, want):
    assert FW.call_threads(cores) == want


def test_load_model_passes_the_cap_not_zero(monkeypatch):
    seen = _fake(monkeypatch)
    monkeypatch.setattr(FW, "physical_cores", lambda: 4)
    FW.load_model("repo", "hub")
    assert seen["cpu_threads"] == 3
    monkeypatch.setattr(FW, "physical_cores", lambda: 16)
    FW.load_model("repo", "hub")
    assert seen["cpu_threads"] == 4


def test_explicit_threads_win(monkeypatch):
    seen = _fake(monkeypatch)
    monkeypatch.setattr(FW, "physical_cores", lambda: 8)
    FW.load_model("repo", "hub", threads=3)
    assert seen["cpu_threads"] == 3


def test_physical_cores_is_sane_here():
    assert 1 <= FW.physical_cores() <= 512
