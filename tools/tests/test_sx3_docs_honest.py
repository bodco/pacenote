"""PB-284 (SX3 F6): CHANGELOG, README and the user docs say only what users can see.

While `features.sx3` is off (every released build), storage modes are coming, not shipped: no storage settings, every
project stays on this Mac. These checks read text only; they never start the app or the engine.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
DOCS = {"en": ROOT / "docs" / "en" / "live-tips.md", "uk": ROOT / "docs" / "uk" / "live-tips.md"}
READMES = {"en": ROOT / "README.md", "uk": ROOT / "README.uk.md"}


def section(text, head):
    m = re.search(r"^## " + re.escape(head) + r".*?(?=^## |\Z)", text, re.S | re.M)
    assert m, head
    return m.group(0)


def bullets(sec):
    return [b for b in re.split(r"(?m)^(?=- \*\*)", sec) if b.startswith("- **")]


def storage_bullets(sec):
    return [b for b in bullets(sec) if "where each project is kept" in b]


def test_released_0_33_0_no_longer_promises_storage_modes():
    rel = section(CHANGELOG, "0.33.0")
    assert not storage_bullets(rel)
    assert "read-only copy" not in rel and "single source of truth" not in rel


def test_unreleased_has_one_single_line_storage_entry_naming_the_followups():
    got = storage_bullets(section(CHANGELOG, "Unreleased"))
    assert len(got) == 1
    entry = got[0].rstrip("\n")
    assert "\n" not in entry, "one line"
    for n in ("PB-279", "PB-283", "features.sx3", "PB-122"):
        assert n in entry
    assert "not" in entry.lower() and "this Mac" in entry


def test_the_too_old_server_entry_stays_released():
    assert "Update Pacenote" in section(CHANGELOG, "0.33.0")


def test_user_docs_state_the_modes_are_coming_in_en_and_uk():
    en = DOCS["en"].read_text(encoding="utf-8")
    uk = DOCS["uk"].read_text(encoding="utf-8")
    a = en[en.index("### 14.1z3"):][:6000]
    b = uk[uk.index("### 14.1z3"):][:6000]
    for text in (a, b):
        assert "features.sx3" in text
        assert "PB-279" in text and "PB-283" in text
    assert "coming" in a.lower() and "not available" in a.lower()
    assert "незабаром" in b.lower() and "недоступн" in b.lower()
    assert "this Mac only" in a and "лише на цьому Маку" in b


def test_readmes_say_coming_in_en_and_uk():
    en = READMES["en"].read_text(encoding="utf-8")
    uk = READMES["uk"].read_text(encoding="utf-8")
    assert "coming" in en[:2500].lower() and "features.sx3" not in en       # the flag is a developer detail
    assert "незабаром" in uk[:2800].lower()


def test_no_em_dash_in_the_files_this_task_touches():
    for p in [ROOT / "CHANGELOG.md", *DOCS.values(), *READMES.values(),
              ROOT / "docs" / "specs" / "PB-241-release-matrix.md"]:
        assert chr(0x2014) not in p.read_text(encoding="utf-8"), p.name
