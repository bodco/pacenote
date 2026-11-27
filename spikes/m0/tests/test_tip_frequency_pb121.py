"""PB-121 (SX12): Tip frequency = Off starts the recorder's call with the Tips switch off (its own cards too)."""
import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb121", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb121"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_only_off_starts_the_call_with_tips_off(T):
    assert T.tips_freq_off({"tip_frequency": "off"}) and T.tips_freq_off({"tip_frequency": "OFF"})
    for v in ("normal", "fewer", "more", "", None, "loud"):
        assert not T.tips_freq_off({"tip_frequency": v})
    assert not T.tips_freq_off({})
