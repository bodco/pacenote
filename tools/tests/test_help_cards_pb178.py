"""PB-178: rules/help_cards.yaml, the cards behind Help > Ask about Pacenote.

Every SettingsSearch entry is covered, every card has all fields in English and Ukrainian, every anchor is a
GitHub heading slug in docs/<lang>/live-tips.md, no em dash. The same rules run in CoreChecks (HelpCardsChecks.swift).
"""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).absolute().parents[2]
CARDS = ROOT / "rules" / "help_cards.yaml"
SEARCH = ROOT / "app" / "Sources" / "LiveTipsCore" / "SettingsSearch.swift"
LANGS = ("en", "uk")
TEXT_FIELDS = ("title", "what", "how", "where", "limits")
I18N = ROOT / "app" / "Resources" / "i18n"


def _panes(lang):
    d = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
    return tuple(v for k, v in d.items() if k.startswith("settings.tab."))


PANES = {lang: _panes(lang) for lang in LANGS}


def github_slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, drop everything but letters, digits, spaces, hyphens, underscores."""
    s = heading.strip().lower().replace("`", "")
    s = re.sub(r"[^\w\- ]", "", s, flags=re.UNICODE)
    return s.replace(" ", "-")


def heading_slugs(lang: str) -> set:
    seen, out, fence = {}, set(), False
    for line in (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if not m:
            continue
        slug = github_slug(m.group(1))
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        out.add(slug if n == 0 else f"{slug}-{n}")
    return out


def cards():
    data = yaml.safe_load(CARDS.read_text(encoding="utf-8"))
    assert isinstance(data, list) and data, "help_cards.yaml must be a non-empty list"
    return data


def search_ids():
    return re.findall(r'\.init\("([^"]+)",\s*"', SEARCH.read_text(encoding="utf-8"))


def test_github_slug_rules():
    assert github_slug("14.1z13 Notices and questions inside the app (0.26, beta)") == \
        "141z13-notices-and-questions-inside-the-app-026-beta"
    assert github_slug("5.1 During the call") == "51-during-the-call"
    assert github_slug("9. `settings.yaml`") == "9-settingsyaml"


def test_card_ids_unique_and_nonempty():
    ids = [c["id"] for c in cards()]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[a-z0-9][a-z0-9.\-]*", i) for i in ids)


def test_every_card_has_every_field_in_both_languages():
    for c in cards():
        assert isinstance(c.get("setting_ids"), list), c["id"]
        for f in TEXT_FIELDS + ("anchor",):
            for lang in LANGS:
                v = (c.get(f) or {}).get(lang)
                assert isinstance(v, str) and v.strip(), f"{c['id']}.{f}.{lang}"
        for lang in LANGS:
            w = (c.get("words") or {}).get(lang)
            assert isinstance(w, list) and w and all(isinstance(x, str) and x.strip() for x in w), f"{c['id']}.words.{lang}"


def test_every_setting_id_exists_and_every_entry_is_covered():
    known = set(search_ids())
    assert len(known) > 80
    used = set()
    for c in cards():
        for sid in c["setting_ids"]:
            assert sid in known, f"{c['id']}: unknown setting id {sid}"
            used.add(sid)
    assert not (known - used), f"SettingsSearch entries without a card: {sorted(known - used)}"


def test_every_anchor_is_a_github_heading_slug():
    for lang in LANGS:
        slugs = heading_slugs(lang)
        for c in cards():
            assert c["anchor"][lang] in slugs, f"{c['id']}: {lang} anchor {c['anchor'][lang]} is not a heading"


SETTINGS = {"en": "Settings > ", "uk": "Налаштування > "}
PLACES = {"en": ("Home", "Start call", "The call window", "The call page", "The menu bar", "Help and About"),
          "uk": ("Home", "Start call", "Вікно дзвінка", "Сторінка дзвінка", "Рядок меню", "Довідка і про застосунок")}


def test_where_names_a_real_pane_or_place():
    for c in cards():
        for lang in LANGS:
            w = c["where"][lang]
            if w.startswith(SETTINGS[lang]):
                rest = w[len(SETTINGS[lang]):]
                assert any(rest.startswith(p) for p in PANES[lang]), f"{c['id']}.where.{lang}: no pane in {w}"
            else:
                assert any(w.startswith(p) for p in PLACES[lang]), f"{c['id']}.where.{lang}: {w}"
        if c["setting_ids"]:
            assert c["where"]["en"].startswith(SETTINGS["en"]), f"{c['id']}: a setting card points to Settings"


def test_fields_are_short():
    for c in cards():
        for f in ("what", "how", "where", "limits"):
            for lang in LANGS:
                assert len(c[f][lang]) <= 420, f"{c['id']}.{f}.{lang} is too long"


def test_no_em_dash():
    assert chr(0x2014) not in CARDS.read_text(encoding="utf-8")


def ordered_slugs(lang):
    seen, out, fence = {}, [], False
    for line in (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            slug = github_slug(m.group(1))
            n = seen.get(slug, 0)
            seen[slug] = n + 1
            out.append(slug if n == 0 else f"{slug}-{n}")
    return out


def test_en_and_uk_anchor_point_at_the_same_section():
    en, uk = ordered_slugs("en"), ordered_slugs("uk")
    assert len(en) == len(uk), "the two docs must keep the same headings in the same order"
    for c in cards():
        assert en.index(c["anchor"]["en"]) == uk.index(c["anchor"]["uk"]), f"{c['id']}: EN and UK anchors differ in section"


def test_what_how_limits_are_one_or_two_sentences():
    for c in cards():
        for f in ("what", "how", "limits"):
            for lang in LANGS:
                n = len(re.findall(r"[.!?](?:\s|$)", c[f][lang]))
                assert 1 <= n <= 2, f"{c['id']}.{f}.{lang} has {n} sentences"


LINE_FORMS = (r"# .*|#|", r"- id: \"[a-z0-9.\-]+\"", r"  setting_ids: \[(\"[a-z.A-Z]+\"(, \"[a-z.A-Z]+\")*)?\]",
              r"  anchor: \{en: \"[^\"]+\", uk: \"[^\"]+\"\}",
              r"  (title|what|how|where|limits): \{en: \"[^\"]+\", uk: \"[^\"]+\"\}",
              r"  words: \{en: \[(\"[^\"]+\"(, )?)+\], uk: \[(\"[^\"]+\"(, )?)+\]\}")


def test_file_keeps_the_regular_shape_the_swift_check_reads():
    for n, line in enumerate(CARDS.read_text(encoding="utf-8").splitlines(), 1):
        assert any(re.fullmatch(f, line) for f in LINE_FORMS), f"line {n} breaks the shape: {line[:80]}"
