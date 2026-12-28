"""PB-193 T2: the docs map (spec 3.1, 7.3, 12.1). Pure, no model, no network.

The real guide is read from the repo (docs/en and docs/uk); synthetic guides in tmp_path cover the cases the real one
does not hold (a code fence in a large heading, one very long line, a missing guide, a map over its cap).
"""
import json
import re
from pathlib import Path

import pytest

from livetips_m0 import docs_ask, docs_map

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tools" / "tests" / "fixtures" / "help_questions_live.json"
QUESTIONS = json.loads(FIXTURE.read_text(encoding="utf-8"))["questions"]


def _norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


@pytest.fixture(scope="module")
def real():
    return docs_map.build_map(ROOT)


def _repo(tmp_path, en=None, uk=None, cards=None):
    for lang, text in (("en", en), ("uk", uk)):
        if text is not None:
            d = tmp_path / "docs" / lang
            d.mkdir(parents=True, exist_ok=True)
            (d / "live-tips.md").write_text(text, encoding="utf-8")
    if cards is not None:
        (tmp_path / "rules").mkdir(exist_ok=True)
        (tmp_path / "rules" / "help_cards.yaml").write_text(cards, encoding="utf-8")
    return tmp_path


def _line(n, width=70):
    return ("Line {} ".format(n) + "word " * 20)[:width] + "\n"


# ---------------------------------------------------------------- the real guide

def test_88_en_and_88_uk_headings_are_aligned_and_uk_anchor_is_total(real):
    en = docs_ask.load_pieces(ROOT, "en")
    uk = docs_ask.load_pieces(ROOT, "uk")
    assert len(en) == len(uk) == 89     # 89 since PB-371 added 14.1z21 (the name stays: PB-193 spec cites it)
    assert len([e for e in real.entries if e["kind"] == "guide"]) == 89
    for e, u in zip(en, uk):
        assert docs_map.uk_anchor(e["anchor"], ROOT) == u["anchor"]
    assert docs_map.uk_aligned(ROOT) is True


def test_uk_anchor_of_an_unknown_anchor_is_itself(real):
    assert docs_map.uk_anchor("no-such-anchor", ROOT) == "no-such-anchor"


def test_parts_of_a_heading_concatenate_to_its_exact_text(real):
    pieces = docs_ask.load_pieces(ROOT, "en")
    assert len(pieces) == 89
    checked = 0
    for n, p in enumerate(pieces, 1):
        gid = "s{}".format(n)
        parts = [e for e in real.entries if e["kind"] == "part" and e["parent"] == gid]
        if not parts:
            assert len(p["text"]) <= docs_map.PART_SPLIT
            continue
        assert "".join(real.text_of(e["id"]) for e in parts) == p["text"]
        checked += 1
    assert checked >= 10


def test_no_part_is_cut_inside_a_code_fence_and_the_largest_part_is_reported(real, capsys):
    parts = [e for e in real.entries if e["kind"] == "part"]
    assert parts
    for e in parts:
        text = real.text_of(e["id"])
        fences = [l for l in text.splitlines() if re.match(r"^\s*(```+|~~~+)", l)]
        assert len(fences) % 2 == 0, e["id"]
    largest = max(e["chars"] for e in parts)
    assert largest <= int(docs_map.PART_TARGET * 1.3) + 1
    with capsys.disabled():
        print("\nPB-193 T2 real map: headings={} parts={} cards={} largest_part={} map_chars={}".format(
            real.stats["headings"], len(parts), real.stats["cards"], largest, len(real.text)))


def test_a_large_heading_is_not_pickable_and_its_parts_are(real):
    big = [e for e in real.entries if e["kind"] == "guide" and e["chars"] > docs_map.PART_SPLIT]
    assert len(big) >= 10
    for e in big:
        assert e["pickable"] is False
        parts = [p for p in real.entries if p["kind"] == "part" and p["parent"] == e["id"]]
        assert len(parts) >= 2
        assert all(p["pickable"] is True for p in parts)
        assert re.search(r"parts: {}-{}\b".format(re.escape(parts[0]["id"]), re.escape(parts[-1]["id"])), real.text)
    small = [e for e in real.entries if e["kind"] == "guide" and e["chars"] <= docs_map.PART_SPLIT]
    assert small and all(e["pickable"] is True for e in small)
    assert all(e["pickable"] is True for e in real.entries if e["kind"] == "card")


def test_every_part_of_a_large_heading_has_a_non_empty_label(real):
    for e in real.entries:
        if e["kind"] == "part":
            assert e["label"].strip(), e["id"]
            assert "|" not in e["label"] and "\n" not in e["label"]


def test_the_map_is_within_its_cap_on_the_real_guide(real):
    assert len(real.text) <= docs_map.MAP_MAX_CHARS == 24000
    assert real.stats["headings"] == 89
    assert real.stats["cards"] >= 60


def test_ids_are_short_positional_and_rebuilt_the_same_every_time(real):
    again = docs_map.build_map(ROOT)
    assert [e["id"] for e in again.entries] == [e["id"] for e in real.entries]
    assert again.text == real.text and again.key == real.key
    ids = [e["id"] for e in real.entries]
    assert len(ids) == len(set(ids))
    assert real.entries[0]["id"] == "s1" and "s89" in ids and "c1" in ids
    assert all(re.fullmatch(r"s\d+(\.\d+)?|c\d+", i) for i in ids)
    pieces = docs_ask.load_pieces(ROOT, "en")
    for n, p in enumerate(pieces, 1):
        e = real.get("s{}".format(n))
        assert e["anchor"] == p["anchor"] and e["title"] == p["title"]


def test_the_map_text_does_not_carry_anchors(real):
    for p in docs_ask.load_pieces(ROOT, "en")[:89]:
        if "-" in p["anchor"] and len(p["anchor"]) > 25:
            assert p["anchor"] not in real.text


def test_cards_are_in_the_map_with_the_words_of_both_languages(real):
    cards = [e for e in real.entries if e["kind"] == "card"]
    assert len(cards) == len(docs_ask.load_cards(ROOT, "en"))
    raw_en = docs_ask.load_cards(ROOT, "en")[0]
    raw_uk = docs_ask.load_cards(ROOT, "uk")[0]
    line = [l for l in real.text.splitlines() if l.startswith("c1 |")][0]
    assert raw_en["title"] in line
    assert raw_en["words"][0] in line and raw_uk["words"][0] in line


def test_every_fixture_ref_resolves_to_a_pickable_id_holding_its_phrase(real):
    bad = []
    for q in QUESTIONS:
        for s in q["sections"]:
            i = docs_map.resolve_ref(s["anchor"], s["phrase"], ROOT)
            if not i:
                bad.append((q["id"], s["anchor"][:20], s["phrase"]))
                continue
            e = real.get(i)
            if not e["pickable"]:
                bad.append((q["id"], i, "not pickable"))
            if _norm(s["phrase"]) not in _norm(real.text_of(i) + " " + e["title"]) and e["kind"] != "card":
                bad.append((q["id"], i, "phrase not in the text"))
    assert not bad, bad


def test_resolve_ref_returns_the_part_that_holds_the_phrase(real):
    guide = {p["anchor"]: p for p in docs_ask.load_pieces(ROOT, "en")}
    seen = 0
    for q in QUESTIONS:
        for s in q["sections"]:
            h = guide.get(s["anchor"])
            if h is None or len(h["text"]) <= docs_map.PART_SPLIT:
                continue
            i = docs_map.resolve_ref(s["anchor"], s["phrase"], ROOT)
            assert re.fullmatch(r"s\d+\.\d+", i), i
            assert _norm(s["phrase"]) in _norm(real.text_of(i))
            seen += 1
    assert seen >= 3


def test_resolve_ref_of_a_card_id_and_a_small_heading_and_a_miss(real):
    cards = docs_ask.load_cards(ROOT, "en")
    first = cards[0]
    assert docs_map.resolve_ref(first["id"], first["words"][0], ROOT) == "c1"
    assert docs_map.resolve_ref(first["id"], "", ROOT) == "c1"
    small = next(e for e in real.entries if e["kind"] == "guide" and e["pickable"] and e["chars"] > 200)
    word = _norm(real.text_of(small["id"]))[:40]
    assert docs_map.resolve_ref(small["anchor"], word, ROOT) == small["id"]
    assert docs_map.resolve_ref(small["anchor"], "zzz not in the text zzz", ROOT) is None
    assert docs_map.resolve_ref("no-such-anchor", "x", ROOT) is None


def test_the_cache_key_changes_when_the_guide_the_cards_or_the_model_change(tmp_path):
    cards = 'x'
    a = docs_map.build_map(_repo(tmp_path / "a", "# T\n\n## One\n\ntext\n", "# T\n\n## One\n\ntext\n", cards))
    b = docs_map.build_map(_repo(tmp_path / "b", "# T\n\n## One\n\ntext!\n", "# T\n\n## One\n\ntext\n", cards))
    c = docs_map.build_map(_repo(tmp_path / "c", "# T\n\n## One\n\ntext\n", "# T\n\n## One\n\ntext\n", "y"))
    assert len({a.key, b.key, c.key}) == 3
    assert docs_map.map_key("g", "c", "bge-m3") != docs_map.map_key("g", "c", "other")
    assert docs_map.build_map(tmp_path / "a").key == a.key


# ---------------------------------------------------------------- synthetic guides

def test_a_missing_guide_gives_a_cards_only_map(tmp_path):
    cards = (ROOT / "rules" / "help_cards.yaml").read_text(encoding="utf-8")
    m = docs_map.build_map(_repo(tmp_path, cards=cards))
    assert m.missing == ["guide"]
    assert m.entries and all(e["kind"] == "card" for e in m.entries)
    assert m.stats["headings"] == 0 and m.text
    assert docs_map.resolve_ref("anything", "x", tmp_path) is None


def test_a_missing_guide_and_cards_gives_an_empty_map(tmp_path):
    m = docs_map.build_map(tmp_path)
    assert m.entries == [] and m.missing == ["guide", "cards"] and m.text == ""


def test_the_guide_without_cards_says_cards_are_missing(tmp_path):
    m = docs_map.build_map(_repo(tmp_path, "# T\n\n## One\n\ntext\n"))
    assert m.missing == ["cards"] and len(m.entries) == 2


def test_parts_never_split_a_code_fence_and_rebuild_the_text(tmp_path):
    fence = "```\n" + "".join(_line(i) for i in range(120)) + "```\n"      # about 8,400 characters in one fence
    text = "intro\n\n" + "".join(_line(i) for i in range(80)) + "\n" + fence + "\n" + "".join(_line(i) for i in range(60))
    guide = "# Top\n\n## Big\n\n" + text
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert len(parts) >= 3
    assert "".join(m.text_of(e["id"]) for e in parts) == docs_ask.split_docs(guide)[1]["text"]
    for e in parts:
        body = m.text_of(e["id"])
        assert len([l for l in body.splitlines() if l.startswith("```")]) % 2 == 0
    assert any(e["chars"] > docs_map.PART_TARGET * 1.3 for e in parts)    # the fence part may exceed the cap


def test_a_single_line_over_the_cap_is_cut_at_a_sentence_end(tmp_path):
    sentence = "This is a sentence of about sixty characters, no more than that. "
    guide = "# Top\n\n## Big\n\n" + sentence * 200 + "\n"
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert len(parts) >= 2
    assert "".join(m.text_of(e["id"]) for e in parts) == docs_ask.split_docs(guide)[1]["text"]
    for e in parts[:-1]:
        assert e["chars"] <= docs_map.PART_TARGET * 1.3
        assert m.text_of(e["id"]).rstrip().endswith("that.")


def test_a_cut_prefers_a_bold_lead_in_and_it_names_the_part(tmp_path):
    items = []
    for k in range(30):
        items.append("- **Topic number {} (PB-{}).** {}\n".format(k, k, "detail " * 60))
    guide = "# Top\n\n## Big\n\n" + "".join(items)
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert len(parts) >= 2
    for e in parts:
        body = m.text_of(e["id"])
        assert body.startswith("- **Topic number")
        first = re.match(r"- \*\*(.+?)\.\*\*", body).group(1)
        assert e["label"] == first


_NUMBERED_LEAD = re.compile(r"^\d+[.)]\s+\*\*(.+?)\.?\*\*")


def test_a_cut_prefers_a_numbered_bold_lead_in_and_it_names_the_part(tmp_path):
    items = []
    for k in range(8, 140):   # one, two and three digit numbers, continuation lines indented, no blank lines
        items.append("{}. **Rule number {}.** {}\n   {}\n   {}\n".format(
            k, k, "detail " * 8, "more words " * 6, "and the end of it."))
    guide = "# Top\n\n## Big\n\n" + "".join(items)
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert len(parts) >= 3
    for e in parts:
        first = _NUMBERED_LEAD.match(m.text_of(e["id"]))
        assert first, e["id"]
        assert e["label"] == first.group(1)


def test_uk_anchor_follows_a_rewritten_uk_guide_on_the_same_root(tmp_path):
    en = "# Top\n\n## Settings\n\ntext\n"
    root = _repo(tmp_path, en, "# Верх\n\n## Налаштування\n\nтекст\n")
    assert docs_map.uk_anchor("settings", root) == "налаштування"
    _repo(tmp_path, uk="# Верх\n\n## Параметри застосунку\n\nінший текст\n")
    assert docs_map.uk_anchor("settings", root) == "параметри-застосунку"


def test_with_no_boundary_before_the_cap_the_part_goes_back_to_the_last_lead_in(tmp_path):
    short = "- **Short item {}.** {}\n  {}\n"
    long_item = "- **Long item.** " + "".join("  line {} of a long item.\n".format(i) for i in range(160))
    body = "".join(short.format(k, "detail " * 30, "more " * 20) for k in range(12)) + long_item
    body += "".join(short.format(k, "detail " * 30, "more " * 20) for k in range(12, 30))
    guide = "# Top\n\n## Big\n\n" + body
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert "".join(m.text_of(e["id"]) for e in parts) == docs_ask.split_docs(guide)[1]["text"]
    starts = [m.text_of(e["id"]) for e in parts]
    assert any(s.startswith("- **Long item.**") for s in starts)
    for e in parts:
        assert e["chars"] <= docs_map.PART_CAP
        assert m.text_of(e["id"]).startswith("- **") or m.text_of(e["id"]).startswith("  line ")


def test_every_part_of_the_tips_engine_heading_after_its_intro_starts_with_a_numbered_bold_item(real):
    head = next(e for e in real.entries
                if e["kind"] == "guide" and e["anchor"] == "145-how-the-tips-engine-decides-since-051")
    parts = [e for e in real.entries if e["kind"] == "part" and e["parent"] == head["id"]]
    assert len(parts) >= 2
    for e in parts[1:]:     # the first part opens with the intro prose of the heading
        first = _NUMBERED_LEAD.match(real.text_of(e["id"]))
        assert first, (e["id"], real.text_of(e["id"])[:80])
        assert e["label"] == first.group(1)


def test_a_part_with_no_bold_uses_its_first_words_and_a_later_bold(tmp_path):
    lines = "".join("Plain sentence number {} with `code` and [a link](http://x.y). \n".format(i) for i in range(120))
    guide = "# Top\n\n## Big\n\n" + lines + "**Late lead-in.** more\n"
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    parts = [e for e in m.entries if e["kind"] == "part"]
    assert parts[0]["label"].startswith("Plain sentence number 0")
    assert "`" not in parts[0]["label"] and "](" not in parts[0]["label"]
    assert "Late lead-in" in parts[-1]["label"]


def test_a_duplicate_heading_keeps_the_numbered_anchor_and_uk_follows_by_index(tmp_path):
    en = "# T\n\n## Same\n\na\n\n## Same\n\nb\n"
    uk = "# Т\n\n## Те саме\n\na\n\n## Те саме\n\nb\n"
    root = _repo(tmp_path, en, uk)
    assert docs_map.uk_anchor("same-1", root) == "те-саме-1"
    assert docs_map.uk_anchor("same", root) == "те-саме"


def test_headings_count_mismatch_returns_the_en_anchor_and_not_aligned(tmp_path):
    root = _repo(tmp_path, "# T\n\n## A\n\nx\n\n## B\n\ny\n", "# Т\n\n## А\n\nx\n")
    assert docs_map.uk_aligned(root) is False
    assert docs_map.uk_anchor("b", root) == "b"
    root2 = _repo(tmp_path / "x", "# T\n\n## A\n\nx\n")                       # no UK guide at all
    assert docs_map.uk_aligned(root2) is False
    assert docs_map.uk_anchor("a", root2) == "a"


def test_headings_in_a_code_fence_are_not_headings_for_levels_and_path(tmp_path):
    guide = "# Top\n\n## Mid\n\n```\n# not a heading\n```\n\n### Leaf\n\ntext\n"
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    leaf = m.get("s3")
    assert leaf["title"] == "Leaf" and leaf["level"] == 3
    assert leaf["path"] == "Top > Mid > Leaf" and leaf["parent"] == "s2"


def _cards_yaml(n):
    out = []
    for i in range(n):
        out.append('- id: "c%d"\n  setting_ids: []\n  anchor: {en: "a", uk: "b"}\n  title: {en: "Card %d", uk: "Card uk %d"}\n'
                   '  what: {en: "w", uk: "w"}\n  how: {en: "h", uk: "h"}\n  where: {en: "x", uk: "x"}\n'
                   '  limits: {en: "l", uk: "l"}\n  words: {en: ["alpha%d", "beta%d"], uk: ["slovo%d", "inshe%d"]}\n'
                   % (i, i, i, i, i, i, i))
    return "\n".join(out)


def test_a_map_over_the_cap_trims_the_second_language_words_first(tmp_path):
    guide = "# T\n\n" + "".join("## Heading number {}\n\ntext {}\n\n".format(i, i) for i in range(30))
    m = docs_map.build_map(_repo(tmp_path, guide, guide, _cards_yaml(450)))
    full = docs_map.render_map(m.entries)
    assert len(full) > docs_map.MAP_MAX_CHARS                       # the untrimmed map really is over the cap
    assert len(m.text) <= docs_map.MAP_MAX_CHARS
    assert "slovo1," not in m.text and "alpha1" in m.text            # the second language goes first
    assert m.stats["trimmed"] == 1


def test_a_map_still_over_the_cap_drops_part_labels_of_the_smallest_headings_first(tmp_path):
    body = "".join("- **Lead number {} describes the thing in this part of the section.** {}\n".format(k, "detail " * 130) for k in range(8))     # about 7,300 chars
    guide = "# T\n\n" + "".join("## Section {}\n\n{}\n".format(i, body) for i in range(200))
    m = docs_map.build_map(_repo(tmp_path, guide, guide))
    assert len(docs_map.render_map(m.entries)) > docs_map.MAP_MAX_CHARS
    assert len(m.text) <= docs_map.MAP_MAX_CHARS
    assert m.stats["trimmed"] == 2
    assert "parts: s2.1-s2.2" in m.text                              # the heading line itself stays
    assert re.search(r"^s2\.1 \| \d+$", m.text, re.M)                  # a dropped label leaves id and size



def test_an_indented_bold_lead_in_inside_a_list_item_is_not_a_part_boundary():
    """Integration 12.12 (PB-249 x PB-257): a part of the tips engine heading began at `   **The default projects
    folder (PB-208).**`, the continuation of item 34, so the part had no numbered lead."""
    units = docs_map._units("34. **Projects.** Plain folders work.\n   **The default folder.** Made for you.\n"
                            "35. **Next.** More.\n- **A bullet.** Text.\n")
    assert [u[2] for u in units] == [True, False, True, True]
