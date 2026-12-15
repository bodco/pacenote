"""PB-206 QA: texts and wiring of Move to Applications and the Screen Recording relaunch (no Swift needed)."""
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources"
NEW_FILES = ["LiveTips/MoveToApplications.swift", "LiveTips/ScreenGrantFlow.swift", "LiveTips/PermissionsStep.swift"]
PREFIXES = ("move.", "onboarding.permissions.screenRelaunch", "onboarding.permissions.reopened")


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
        bad = [k for k, v in cat(lang).items() if k.startswith(PREFIXES) and "\u2014" in v]
        assert bad == []


def test_every_static_key_used_by_new_code_exists():
    en, uk = cat("en"), cat("uk")
    for f in NEW_FILES:
        text = (SRC / f).read_text(encoding="utf-8")
        for key in re.findall(r'\bL\("([A-Za-z0-9_.]+)"', text):
            assert key in en and key in uk, f"{f}: {key}"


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


def test_quit_disarms_the_relaunch_marker():
    # The watcher cannot tell macOS's Quit & Reopen from the person's own Quit, so a deliberate Quit while armed
    # (up to five minutes) brings the app back. The app must clear the marker on a deliberate Quit.
    menu = (SRC / "LiveTips/MenuBar.swift").read_text(encoding="utf-8")
    assert "ScreenGrantFlow.disarm()" in menu


def test_no_nsalert_in_new_ui():
    # PB-206 design r1: the owner rule is no NSAlert; the move questions and the Screen Recording warning are own UI
    for f in ("LiveTips/MoveToApplications.swift", "LiveTips/ScreenGrantFlow.swift"):
        assert "NSAlert()" not in (SRC / f).read_text(encoding="utf-8"), f


def test_calls_step_has_the_relaunch_caption():
    onb = (SRC / "LiveTips/Onboarding.swift").read_text(encoding="utf-8")
    assert "onboarding.permissions.screenRelaunch" in onb


def test_onboarding_texts_take_the_app_name():
    # QA minor: a Volya build must not say "Pacenote" in the relaunch texts
    for lang in ("en", "uk"):
        c = cat(lang)
        for k in ("onboarding.permissions.screenRelaunch", "onboarding.permissions.reopened"):
            assert "Pacenote" not in c[k] and "{app}" in c[k], (lang, k)
