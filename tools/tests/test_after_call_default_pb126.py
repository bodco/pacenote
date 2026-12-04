"""PB-126-A: a fresh install writes the after-call notes with Sonnet; Opus stays a choice in Settings.

Reads the default straight from Settings.swift (no Swift needed), so it runs on any computer.
"""
import re
from pathlib import Path

SETTINGS = Path(__file__).resolve().parents[2] / "app" / "Sources" / "LiveTipsCore" / "Settings.swift"


def _swift():
    return SETTINGS.read_text(encoding="utf-8")


def test_fresh_install_after_call_model_is_sonnet_from_the_known_list():
    src = _swift()
    m = re.search(r'public var analysis = "([^"]+)"', src)
    assert m, "models.analysis default not found"
    default = m.group(1)
    known = re.search(r"fallbackModels = \[([^\]]*)\]", src).group(1)
    assert f'"{default}"' in known, "the default must be a model of the existing list"
    assert "sonnet" in default, f"after-call default is {default}"


def test_opus_is_still_a_choice():
    src = _swift()
    known = re.search(r"fallbackModels = \[([^\]]*)\]", src).group(1)
    assert "opus" in known
