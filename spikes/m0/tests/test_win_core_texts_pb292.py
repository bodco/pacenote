"""PB-292 (W6-C): the core speaks Windows. On Windows the live transcript names Windows inputs, not the Mac (the Mac
text stays byte for byte), and gentle.on_battery reads GetSystemPowerStatus instead of /usr/bin/pmset."""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import transcriber as T  # noqa: E402
from livetips_m0 import gentle as G  # noqa: E402


# ---------------------------------------------------------------- transcript header and markers

@pytest.mark.parametrize("plat", ["darwin", "linux"])
def test_mac_header_microphone_words_are_unchanged(plat):
    assert T.header_mic("builtin", "en", plat) == "the Mac built-in microphone"
    assert T.header_mic("default", "en", plat) == "system default input (headset or Mac)"
    assert T.header_mic("builtin", "uk", plat) == "вбудований мікрофон Мака"
    assert T.header_mic("default", "uk", plat) == "системний вхід за замовчуванням (навушники або Мак)"


def test_windows_header_names_windows_inputs():
    assert T.header_mic("builtin", "en", "win32") == "the built-in microphone"
    assert T.header_mic("default", "en", "win32") == "Windows default input (follows a plugged-in headset)"
    assert T.header_mic("builtin", "uk", "win32") == "вбудований мікрофон"
    assert T.header_mic("default", "uk", "win32") == "вхід Windows за замовчуванням (перемикається на підключену гарнітуру)"
    for lang in ("en", "uk"):
        for dev in ("builtin", "default"):
            assert "Mac" not in T.header_mic(dev, lang, "win32") and "Мак" not in T.header_mic(dev, lang, "win32")


def test_header_follows_this_platform_by_default(monkeypatch):
    monkeypatch.setattr(T.sys, "platform", "win32")
    assert T.header_mic("default", "en") == "Windows default input (follows a plugged-in headset)"
    monkeypatch.setattr(T.sys, "platform", "darwin")
    assert T.header_mic("default", "en") == "system default input (headset or Mac)"


def test_builtin_mic_marker_words():
    # the transcript markers when the mic is switched to the built-in one (by hand or by the watchdog)
    assert T.builtin_mic_word("darwin") == ("Мак", "the Mac's")
    assert T.builtin_mic_word("win32") == ("вбудований", "the built-in")
    assert T.switched_builtin_marker("darwin") == ("мікрофон: перемкнув на мікрофон Мака",
                                                   "microphone: switched to the Mac's microphone")
    assert T.switched_builtin_marker("win32") == ("мікрофон: перемкнув на вбудований мікрофон",
                                                  "microphone: switched to the built-in microphone")


def test_transcriber_has_no_inline_mac_microphone_words_left():
    """The header and the markers go through the helpers, so a new Mac-only literal does not slip back."""
    src = (REPO / "recorder" / "src" / "transcriber.py").read_text(encoding="utf-8")
    assert src.count("headset or Mac") == 1 and src.count("перемкнув на мікрофон Мака") == 1


# ---------------------------------------------------------------- battery

def _no_override(monkeypatch):
    monkeypatch.delenv("LT_INDEX_ON_BATTERY", raising=False)


def test_windows_battery_reads_the_ac_line_status(monkeypatch):
    _no_override(monkeypatch)
    pmset = lambda: (_ for _ in ()).throw(AssertionError("pmset is never asked on Windows"))   # noqa: E731
    assert G.on_battery(run=pmset, platform="win32", win_ac_line=lambda: 0) is True
    assert G.on_battery(run=pmset, platform="win32", win_ac_line=lambda: 1) is False
    assert G.on_battery(run=pmset, platform="win32", win_ac_line=lambda: 255) is False      # unknown counts as power
    assert G.on_battery(run=pmset, platform="win32", win_ac_line=lambda: None) is False     # the call failed
    assert G.on_battery(run=pmset, platform="win32",
                        win_ac_line=lambda: (_ for _ in ()).throw(OSError())) is False


def test_windows_battery_honors_the_app_override(monkeypatch):
    monkeypatch.setenv("LT_INDEX_ON_BATTERY", "1")
    assert G.on_battery(platform="win32", win_ac_line=lambda: 0) is False


def test_mac_battery_still_reads_pmset(monkeypatch):
    _no_override(monkeypatch)
    win = lambda: (_ for _ in ()).throw(AssertionError("no Windows call on the Mac"))   # noqa: E731
    assert G.on_battery(run=lambda: "Now drawing from 'Battery Power'", platform="darwin", win_ac_line=win) is True
    assert G.on_battery(run=lambda: "Now drawing from 'AC Power'", platform="darwin", win_ac_line=win) is False


def test_windows_default_reader_is_portable():
    # the real reader: a number or None on Windows, None elsewhere (no windll); it never raises
    v = G._win_ac_line()
    assert v is None or isinstance(v, int)
    if sys.platform != "win32":
        assert v is None
