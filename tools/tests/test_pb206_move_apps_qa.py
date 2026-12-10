"""PB-206 QA: texts and wiring of Move to Applications and the Screen Recording relaunch (no Swift needed)."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources"
NEW_FILES = ["LiveTips/MoveToApplications.swift", "LiveTips/ScreenGrantFlow.swift", "LiveTips/PermissionsStep.swift"]
PREFIXES = ("move.", "screenGrant.", "onboarding.permissions.screenRelaunch", "onboarding.permissions.reopened")


def cat(lang):
    return json.loads((I18N / (lang + ".json")).read_text(encoding="utf-8"))


def ph(s):
    return sorted(re.findall(r"\{\w+\}", s))


def test_catalogs_same_keys_and_placeholders():
    en, uk = cat("en"), cat("uk")
    assert set(en) == set(uk)
    assert [k for k in en if ph(en[k]) != ph(uk[k])] == []


def test_new_keys_have_no_long_dash():
    for lang in ("en", "uk"):
        bad = [k for k, v in cat(lang).items() if k.startswith(PREFIXES) and "—" in v]
        assert bad == []


def test_every_static_key_used_by_new_code_exists():
    en, uk = cat("en"), cat("uk")
    for f in NEW_FILES:
        text = (SRC / f).read_text(encoding="utf-8")
        for key in re.findall(r'\bL\("([A-Za-z0-9_.]+)"', text):
            assert key in en and key in uk, f"{f}: {key}"


@pytest.mark.xfail(strict=True, reason="PB-206 finding F2: move.failed.body needs {app} but both call sites pass only why")
def test_placeholders_used_by_move_texts_are_passed():
    text = (SRC / "LiveTips/MoveToApplications.swift").read_text(encoding="utf-8")
    en = cat("en")
    for name, args in re.findall(r'\bL\("(move\.[A-Za-z0-9_.]+)"(?:, \[([^\]]*)\])?', text):
        passed = set(re.findall(r'"(\w+)":', args or ""))
        needed = {p.strip("{}") for p in ph(en[name])}
        assert needed <= passed, f"{name}: needs {needed - passed}"


def test_original_is_never_deleted():
    move = (SRC / "LiveTips/MoveToApplications.swift").read_text(encoding="utf-8")
    assert "removeItem(at: source" not in move and "removeItem(at: dest" not in move
    assert "trashItem" in move


@pytest.mark.xfail(strict=True, reason="PB-206 finding F1: a normal Quit while the marker is armed is reopened by the watcher")
def test_quit_disarms_the_relaunch_marker():
    # The watcher cannot tell macOS's Quit & Reopen from the person's own Quit, so a deliberate Quit while armed
    # (up to five minutes) brings the app back. The app must clear the marker on a deliberate Quit.
    menu = (SRC / "LiveTips/MenuBar.swift").read_text(encoding="utf-8")
    assert "ScreenGrantFlow.disarm()" in menu
