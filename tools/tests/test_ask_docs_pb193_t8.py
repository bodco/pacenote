"""PB-193 T8: the user docs, the Ask help card and the CHANGELOG describe Ask about Pacenote as it now works.

Checks the shape of the text, not any single question: the 14.1z19 section (EN and UK) states any language, the answer
in the question's language, the English guide as the source, two steps, partial answers and what is sent; the Help gaps
bullet says a partial answer also records a gap and that a no-AI question never does; the card exists in both languages.
"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).absolute().parents[2]
HEADING = {"en": "### 14.1z19 ", "uk": "### 14.1z19 "}


def section(lang):
    text = (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8")
    start = text.index(HEADING[lang])
    end = text.index("\n### ", start + 5)
    return text[start:end]


def bullets(sec):
    out = {}
    for m in re.finditer(r"^- \*\*(.+?)\*\*(.*?)(?=^- \*\*|\Z)", sec, flags=re.S | re.M):
        out[m.group(1).strip(". ")] = m.group(0)
    return out


def test_section_keeps_its_bullets_in_both_languages():
    en, uk = bullets(section("en")), bullets(section("uk"))
    assert len(en) == len(uk) >= 8, (list(en), list(uk))


def test_en_section_states_the_new_behavior():
    s = " ".join(section("en").lower().split())
    for phrase in ("any language", "language of your question", "english guide", "two steps", "partial", "what is sent"):
        assert phrase in s, phrase


def test_uk_section_states_the_new_behavior():
    s = " ".join(section("uk").lower().split())
    for phrase in ("будь-якою мовою", "мовою вашого питання", "англійськ", "два кроки", "часткова", "що надсилається"):
        assert phrase in s, phrase


def test_help_gaps_bullet_covers_partial_and_no_ai():
    en = " ".join(bullets(section("en"))["Help gaps"].lower().split())
    uk = " ".join(bullets(section("uk"))["Прогалини довідки"].lower().split())
    assert "partial" in en and "no ai" in en and "never" in en
    assert "часткова" in uk and "недоступний" in uk and "ніколи" in uk
    assert "hash" in en and "хеш" in uk


def test_ask_card_exists_in_both_languages_and_points_at_the_section():
    cards = yaml.safe_load((ROOT / "rules" / "help_cards.yaml").read_text(encoding="utf-8"))
    card = next(c for c in cards if c["id"] == "ask-about-pacenote")
    assert card["setting_ids"] == []
    assert card["anchor"]["en"].startswith("141z19-")
    assert card["anchor"]["uk"].startswith("141z19-")
    for lang in ("en", "uk"):
        assert card["words"][lang]


def test_changelog_mentions_ask_reasoning_entry():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "Ask about Pacenote reasons over the guide (PB-193)" in text


def test_development_says_which_cards_file_the_model_reads():
    text = (ROOT / "DEVELOPMENT.md").read_text(encoding="utf-8")
    i = text.index("## Help cards (PB-178)")
    sec = text[i:text.index("\n## ", i + 5)]
    assert "rules/help_cards.yaml" in sec and "docs map" in sec.lower()


def test_no_em_dash_in_touched_text():
    for p in ("docs/en/live-tips.md", "docs/uk/live-tips.md", "rules/help_cards.yaml", "CHANGELOG.md", "DEVELOPMENT.md",
              "PRIVACY.md", "PRIVACY.uk.md"):
        assert "\u2014" not in (ROOT / p).read_text(encoding="utf-8"), p
