"""PB-193 T6: the app bundle carries the user guides next to the engine, so Help > Ask about Pacenote can read them.

Reads the text of app/buildtools/bundle.sh (nothing is built): both guides are copied into $ENG/docs/<lang>/, and the
help cards file stays copied with the rules/ folder.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "app" / "buildtools" / "bundle.sh"


def code() -> str:
    return "\n".join(ln.strip() for ln in BUNDLE.read_text(encoding="utf-8").splitlines() if not ln.strip().startswith("#"))


def test_both_guides_are_copied_into_the_engine_docs_folder():
    text = code()
    for lang in ("en", "uk"):
        assert re.search(rf'(cp|rsync)[^\n]*docs/{lang}/live-tips\.md[^\n]*\$ENG/docs/{lang}/', text), \
            f"docs/{lang}/live-tips.md is not copied to $ENG/docs/{lang}/"


def test_the_docs_folders_are_created():
    text = code()
    for lang in ("en", "uk"):
        assert re.search(rf'mkdir -p[^\n]*\$ENG/docs/{lang}', text), f"$ENG/docs/{lang} is not created"


def test_the_rules_folder_with_help_cards_is_still_copied():
    assert (ROOT / "rules" / "help_cards.yaml").is_file()
    text = code()
    assert re.search(r'rsync[^\n]*/\.\./rules/"\s+"\$ENG/rules/"', text), "the rules/ copy (with help_cards.yaml) is missing"
    assert "help_cards" not in " ".join(re.findall(r'--exclude\s+\S+', text)), "help_cards.yaml must not be excluded"


def test_the_two_guides_exist_in_the_repo():
    for lang in ("en", "uk"):
        assert (ROOT / "docs" / lang / "live-tips.md").is_file()
