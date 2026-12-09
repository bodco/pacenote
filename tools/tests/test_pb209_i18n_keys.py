"""PB-209 QA: every literal L("key") in the Swift files this task touches resolves in en.json and uk.json."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources" / "LiveTips"
FILES = ["HomeWindow.swift", "Volya/VolyaHome.swift", "CalendarService.swift", "Onboarding.swift"]
KEY = re.compile(r'\bL\("([A-Za-z0-9_.]+)"')


def _load(name):
    return json.loads((RES / name).read_text(encoding="utf-8"))


def test_removed_home_nocal_meta_is_not_used():
    en = _load("en.json")
    used = [f for f in FILES if '"home.nocal.meta"' in (SRC / f).read_text(encoding="utf-8")]
    assert not used or "home.nocal.meta" in en, f"home.nocal.meta used in {used} but missing from en.json"


def test_all_literal_keys_resolve():
    en, uk = _load("en.json"), _load("uk.json")
    missing = []
    for f in FILES:
        for k in set(KEY.findall((SRC / f).read_text(encoding="utf-8"))):
            if k not in en or k not in uk:
                missing.append((f, k))
    assert not missing, missing
