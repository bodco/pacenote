"""PB-284 (SX3 F6): CHANGELOG, README and the user docs say only what users can see.

From PB-285 `features.sx3` is on by default: storage modes are shipped, no text may call them "coming", and an existing
project stays on this Mac until the person chooses. These checks read text only; they never start the app or the engine.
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


def test_released_0_34_1_has_one_single_line_storage_entry_saying_on_by_default():
    got = storage_bullets(section(CHANGELOG, "0.34.1"))
    assert len(got) == 1
    entry = got[0].rstrip(chr(10))
    assert chr(10) not in entry, "one line"
    for n in ("PB-285", "features.sx3", "PB-122", "on by default"):
        assert n in entry
    assert "coming" not in entry.lower() and "this Mac only" in entry and "Update Pacenote" in entry


def test_the_too_old_server_entry_stays_released():
    assert "Update Pacenote" in section(CHANGELOG, "0.33.0")


def test_user_docs_say_the_modes_are_available_in_en_and_uk():
    en = DOCS["en"].read_text(encoding="utf-8")
    uk = DOCS["uk"].read_text(encoding="utf-8")
    a = en[en.index("### 14.1z3"):][:6000]
    b = uk[uk.index("### 14.1z3"):][:6000]
    assert "available, on by default" in a and "coming, not available" not in a
    assert "доступно, увімкнено за замовчуванням" in b and "незабаром, поки недоступно" not in b
    assert "this Mac only" in a and "лише на цьому Маку" in b


def test_readmes_do_not_call_the_modes_coming_in_en_and_uk():
    en = READMES["en"].read_text(encoding="utf-8")
    uk = READMES["uk"].read_text(encoding="utf-8")
    assert "coming" not in en[:2500].lower() and "features.sx3" not in en
    assert "незабаром" not in uk[:2800].lower() and "Coming with the storage" not in en
    # the whole README, not only its head: the license line used to promise the server copy "once the storage modes
    # are in the app" (PB-285 fix round 1)
    assert "once the storage modes" not in en and "will get it" not in en
    assert "з'являться в застосунку" not in uk and "потрапить зашифрованим" not in uk


def test_no_em_dash_in_the_files_this_task_touches():
    for p in [ROOT / "CHANGELOG.md", *DOCS.values(), *READMES.values(),
              ROOT / "docs" / "specs" / "PB-241-release-matrix.md"]:
        assert chr(0x2014) not in p.read_text(encoding="utf-8"), p.name
