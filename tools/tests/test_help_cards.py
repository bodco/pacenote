"""PB-178 (spec 3, 9): the help cards, their generator and their build check.

tools/check_help_cards.py and tools/gen_help_cards.py are tested on a small tree built here around
fixtures/help_cards_sample.yaml (each negative case of spec 9 must fail), then on the real repository: the real cards are
green and app/Sources/LiveTipsCore/HelpCatalog.swift is current.
"""
import hashlib
import json
import pathlib
import re
import shutil
import sys

import pytest
import yaml

TOOLS = pathlib.Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_help_cards as chk  # noqa: E402
import gen_help_cards as gen  # noqa: E402

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "help_cards_sample.yaml"

SEARCH = '''public enum SettingsSearch {
    public static let entries: [SettingsSearchEntry] = [
        .init("gen.name", "general", title: "set.name", words: "name alias"),
        .init("gen.hide", "general", adv("general"), title: "set.hide", words: "hide tips window"),
        .init("gen.lang", "general", title: "set.lang", words: "language window"),
        .init("rec.mode", "recording", adv("recording"), title: "set.rec", words: "record mode"),
    ]
}
'''
DOCS = {
    "en": "# Pacenote\n\n## 1. General\n\nText.\n\n```\n# not a heading\n```\n\n## The tips window\n\n### Details\n\n"
          "## The tips window\n",
    "uk": "# Pacenote\n\n## 1. Загальне\n\nТекст.\n\n```\n# не заголовок\n```\n\n## Вікно підказок\n\n### Деталі\n\n"
          "## Вікно підказок\n",
}
STRINGS = {
    "en": {"settings.tab.general": "General", "settings.tab.recording": "Call recording", "set.advanced": "Advanced",
           "set.name": "Your name", "set.hide": "Hide the tips window", "set.lang": "Interface language",
           "set.rec": "Recording", "help.ask.title": "Ask about Pacenote"},
    "uk": {"settings.tab.general": "Загальні", "settings.tab.recording": "Запис дзвінка", "set.advanced": "Додатково",
           "set.name": "Ваше імʼя", "set.hide": "Сховати вікно підказок", "set.lang": "Мова інтерфейсу",
           "set.rec": "Запис", "help.ask.title": "Запитати про Pacenote"},
}


def make_tree(tmp: pathlib.Path) -> pathlib.Path:
    (tmp / "docs" / "help").mkdir(parents=True)
    shutil.copy(FIXTURE, tmp / chk.CARDS_REL)
    (tmp / chk.SEARCH_REL).parent.mkdir(parents=True)
    (tmp / chk.SEARCH_REL).write_text(SEARCH, encoding="utf-8")
    (tmp / chk.I18N_REL).mkdir(parents=True)
    for lang in chk.LANGS:
        (tmp / "docs" / lang).mkdir(parents=True)
        (tmp / "docs" / lang / "live-tips.md").write_text(DOCS[lang], encoding="utf-8")
        (tmp / chk.I18N_REL / f"{lang}.json").write_text(json.dumps(STRINGS[lang], ensure_ascii=False), encoding="utf-8")
    assert gen.main(["--root", str(tmp)]) == 0
    return tmp


@pytest.fixture
def tree(tmp_path):
    return make_tree(tmp_path)


def edit_cards(root, fn):
    p = root / chk.CARDS_REL
    cards = yaml.safe_load(p.read_text(encoding="utf-8"))
    fn(cards)
    p.write_text(yaml.safe_dump(cards, allow_unicode=True, sort_keys=False), encoding="utf-8")


def errors(root):
    return "\n".join(chk.check(root, freshness=False))


# ---- the anchor rule (spec 3.3); docs_ask.py must give the same slugs ----

def test_slugify_vectors():
    assert chk.slugify("14.1z13 Notices and questions inside the app (0.26, beta)") == \
        "141z13-notices-and-questions-inside-the-app-026-beta"
    assert chk.slugify("5.1 During the call") == "51-during-the-call"
    assert chk.slugify("9. `settings.yaml`") == "9-settingsyaml"
    assert chk.slugify("Don't stop") == "dont-stop"
    assert chk.slugify("Pacenote 0.8.6: зобовʼязання") == "pacenote-086-зобовʼязання"
    assert chk.slugify("14. Застосунок Pacenote (бета)") == "14-застосунок-pacenote-бета"


def test_headings_skip_code_fences_and_count_repeats():
    hs = chk.headings(DOCS["en"])
    assert [h["slug"] for h in hs] == ["pacenote", "1-general", "the-tips-window", "details", "the-tips-window-1"]
    assert [h["level"] for h in hs] == [1, 2, 2, 3, 2]
    assert chk.headings(DOCS["en"].replace("\n", "\r\n")) == hs


# ---- the sample tree: green, then each negative case of spec 9 fails ----

def test_sample_tree_is_green_and_the_catalog_is_current(tree):
    assert chk.check(tree) == []
    assert (tree / chk.CATALOG_REL).read_text(encoding="utf-8") == gen.render(tree)


def test_unknown_setting_id_fails(tree):
    edit_cards(tree, lambda cs: cs[0]["settings"].append("gen.nothing"))
    assert "card your_name: unknown setting id gen.nothing" in errors(tree)


def test_dead_docs_slug_fails_with_the_nearest(tree):
    edit_cards(tree, lambda cs: cs[1]["docs"][0].update(slug="the-tip-window"))
    assert "card tips_window: dead docs anchor the-tip-window (nearest: the-tips-window)" in errors(tree)


def test_stub_in_the_chips_fails(tree):
    edit_cards(tree, lambda cs: cs[2].update(chip=2))
    assert "card rec_mode: a stub is never shown, so it cannot be a first-view chip" in errors(tree)


def test_en_uk_heading_mismatch_fails(tree):
    p = tree / "docs" / "uk" / "live-tips.md"
    p.write_text(DOCS["uk"] + "\n## Зайвий розділ\n", encoding="utf-8")
    assert "docs/live-tips.md: EN has 5 headings, UK has 6; first unmatched: Зайвий розділ" in errors(tree)
    p.write_text(DOCS["uk"].replace("### Деталі", "## Деталі"), encoding="utf-8")
    assert "heading 4 is level 3 in EN (Details) and level 2 in UK (Деталі)" in errors(tree)


@pytest.mark.parametrize("change, message", [
    (lambda c: c.update(id="Your-Name"), "id must match"),
    (lambda c: c.update(topic="weather"), "topic 'weather' is not one of"),
    (lambda c: c.update(status="draft"), "status must be stub or reviewed"),
    (lambda c: c.update(needs=["linux"]), "needs values must come from"),
    (lambda c: c.update(chip=9), "chip must be a number from 1 to 6"),
    (lambda c: c["what"].pop("uk"), "card your_name: what.uk is empty"),
    (lambda c: c["toggle"].update(en="x" * 321), "toggle.en has 321 characters, at most 320"),
    (lambda c: c["limits"].update(en="Short " + chr(0x2014) + " long."), "limits.en has an em dash"),
    (lambda c: c["what"].update(en=chk.UA_NAMES[0] + " sees it."), "uses the name " + chk.UA_NAMES[0]),
    (lambda c: c["where"].update(en="Settings > General, see `gen.name`"), "where.en has code, a file name or markdown"),
    (lambda c: c["limits"].update(en="Read help_cards for more."), "limits.en has code, a file name or markdown"),
    (lambda c: c["what"].update(en="Your name on calls is shown."), "what.en starts with the card title"),
    (lambda c: c["where"].update(en="Settings > Nowhere"), "where.en does not start with Settings and a pane"),
    (lambda c: c.update(settings=["gen.name", "gen.hide", "gen.lang", "rec.mode"]), "settings has 4 entries, at most 3"),
])
def test_card_shape_rules(tree, change, message):
    edit_cards(tree, lambda cs: change(cs[0]))
    assert message in errors(tree)


def test_duplicate_id_and_shared_chip_fail(tree):
    edit_cards(tree, lambda cs: cs[1].update(id="your_name", chip=1))
    e = errors(tree)
    assert "card your_name: id is used twice" in e and "chips: two cards share a chip number" in e


def test_help_ask_string_in_one_language_fails(tree):
    p = tree / chk.I18N_REL / "en.json"
    p.write_text(json.dumps({**STRINGS["en"], "help.ask.clear": "Clear"}), encoding="utf-8")
    assert "strings: help.ask.clear exists in one language only" in errors(tree)


def test_old_catalog_fails(tree):
    edit_cards(tree, lambda cs: cs[0]["toggle"].update(en="Type your name."))
    assert chk.check(tree) == [f"{chk.CATALOG_REL} is older than its inputs: run python3 tools/gen_help_cards.py"]


def test_a_heading_rename_alone_makes_the_catalog_old(tree):
    p = tree / "docs" / "en" / "live-tips.md"
    p.write_text(DOCS["en"].replace("### Details", "### More details"), encoding="utf-8")
    assert any("is older than its inputs" in e for e in chk.check(tree))


# ---- the generated catalog ----

def catalog_parts(text):
    blocks = re.findall(r'#"""\n(.*?)\n"""#', text, flags=re.S)
    assert len(blocks) == 1
    sha = re.search(r'cardsSHA256 = "([0-9a-f]{64})"', text).group(1)
    docs = dict(re.findall(r'"([a-z0-9-]+:(?:en|uk))": "([0-9a-f]{64})"', text))
    return json.loads(blocks[0]), docs, sha


def test_catalog_ships_reviewed_cards_with_both_docs_anchors(tree):
    cards, docs, sha = catalog_parts((tree / chk.CATALOG_REL).read_text(encoding="utf-8"))
    assert [c["id"] for c in cards["cards"]] == ["your_name", "tips_window"]          # the stub is not shipped
    assert cards["chips"] == ["your_name"]
    link = cards["cards"][1]["docs"][0]
    assert link["slugs"] == {"en": "the-tips-window", "uk": "вікно-підказок"}
    assert "heading" not in link                                                       # PB-23: no heading text
    assert set(cards["cards"][0]) == set(gen.CARD_KEYS)
    hs = chk.docs_headings(tree, "live-tips")
    assert docs == {f"live-tips:{lang}": gen.headings_sha([h["slug"] for h in hs[lang]]) for lang in chk.LANGS}
    assert sha == gen.cards_sha(tree)


def assert_no_unlinked_heading(root):
    text = (root / chk.CATALOG_REL).read_text(encoding="utf-8")
    cards, _, _ = catalog_parts(text)
    linked = {s for c in cards["cards"] for d in c["docs"] for s in [d["slug"], *d["slugs"].values()]}
    body = re.findall(r'#"""\n(.*?)\n"""#', text, flags=re.S)[0]
    unlinked = [(lang, h["slug"]) for lang, hs in chk.docs_headings(root, "live-tips").items() for h in hs
                if h["slug"] not in linked and len(h["slug"]) > 12 and f'"{json.dumps(h["slug"])[1:-1]}"' in body]
    assert unlinked == []
    assert '"level"' not in text


def test_catalog_holds_no_heading_a_card_does_not_link(tree):
    """Gate deny-list (PB-143): a docs heading may name another product. The catalog carries the headings only as a
    hash, so the only slugs in it are the ones a shipped card links to."""
    assert any(h["slug"] == "вікно-підказок-1" for h in chk.docs_headings(tree, "live-tips")["uk"])
    assert_no_unlinked_heading(tree)


def test_real_catalog_holds_no_heading_a_card_does_not_link():
    assert_no_unlinked_heading(ROOT)


def test_headings_hash_is_nfc_and_order_sensitive():
    a = gen.headings_sha(["a", "зобовʼязання"])
    assert a == gen.headings_sha(["a", "зобовʼязання"])
    assert gen.headings_sha(["é"]) == gen.headings_sha(["é"])
    assert a != gen.headings_sha(["зобовʼязання", "a"])
    assert gen.headings_sha(["a", "b"]) == hashlib.sha256("a\nb".encode()).hexdigest()


def test_cards_hash_ignores_crlf(tree):
    before = gen.cards_sha(tree)
    p = tree / chk.CARDS_REL
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert gen.cards_sha(tree) == before


# ---- seed and report (spec 3.5) ----

def test_seed_adds_a_stub_per_uncovered_entry_and_report_lists_it(tree):
    r = gen.report(tree)
    assert r["settings_without_card"] == ["gen.lang", "rec.mode"] and r["stubs"] == ["rec_mode"]
    assert gen.seed(tree) == 1
    cards = yaml.safe_load((tree / chk.CARDS_REL).read_text(encoding="utf-8"))
    stub = cards[-1]
    assert stub["id"] == "gen_lang" and stub["status"] == "stub" and stub["settings"] == ["gen.lang"]
    assert stub["title"] == {"en": "Interface language", "uk": "Мова інтерфейсу"} and stub["topic"] == "general"
    text = (tree / chk.CARDS_REL).read_text(encoding="utf-8")
    assert "# where: Settings > General | Налаштування > Загальні" in text
    assert "# docs candidates: the-tips-window" in text
    assert gen.seed(tree) == 0                       # a second run adds nothing
    assert chk.check(tree, freshness=False) == []    # stubs are allowed, never shipped
    assert gen.main(["--root", str(tree)]) == 0
    assert [c["id"] for c in catalog_parts((tree / chk.CATALOG_REL).read_text(encoding="utf-8"))[0]["cards"]] == \
        ["your_name", "tips_window"]


def test_sync_writes_nothing_when_the_check_fails(tree):
    before = (tree / chk.CATALOG_REL).read_text(encoding="utf-8")
    edit_cards(tree, lambda cs: cs[0]["settings"].append("gen.nothing"))
    assert gen.main(["--root", str(tree)]) == 1
    assert (tree / chk.CATALOG_REL).read_text(encoding="utf-8") == before


# ---- the real repository ----

def test_real_cards_are_green_and_the_catalog_is_current():
    assert chk.check(ROOT) == []
    assert "bodco.pm" not in (ROOT / chk.CATALOG_REL).read_text(encoding="utf-8")   # PB-23: no site host in the app


def test_real_cards_have_six_chips():
    # coverage of new SettingsSearch entries is report-only (spec 3.5: --seed adds a stub, --report lists it)
    cards, _, _ = catalog_parts((ROOT / chk.CATALOG_REL).read_text(encoding="utf-8"))
    assert len(cards["chips"]) == 6


def test_real_heading_count_matches():
    hs = chk.docs_headings(ROOT, "live-tips")
    assert len(hs["en"]) == len(hs["uk"]) and [h["level"] for h in hs["en"]] == [h["level"] for h in hs["uk"]]
