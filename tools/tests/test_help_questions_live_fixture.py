"""PB-193 T1: lint of the live regression set tools/tests/fixtures/help_questions_live.json (spec 12.1).

Schema, counts by type and language, hold-out share, no long dash, American example names only. The check that every
section anchor and phrase exists in the real guide and cards lives in the engine tests
(spikes/m0/tests/test_docs_ask_pb193_live_set.py), because it needs `docs_ask.split_docs`.
"""
import json
import re
from collections import Counter
from pathlib import Path

from check_help_cards import UA_NAMES   # the one deny list of the repo (tools/check_help_cards.py, rule 5)

ROOT = Path(__file__).absolute().parents[2]
FIXTURE = ROOT / "tools" / "tests" / "fixtures" / "help_questions_live.json"
RAW = FIXTURE.read_text(encoding="utf-8")
DATA = json.loads(RAW)
QS = DATA["questions"]

TYPE_COUNTS = {"setting": 5, "howto": 7, "meaning": 4, "choice": 4, "troubleshooting": 5, "capability": 5,
               "followup": 3, "offtopic": 3}
LANG_COUNTS = {"uk": 10, "en": 9, "de": 5, "it": 5, "es": 5}
KEYS = {"id", "q", "lang", "type", "in_scope", "holdout", "tags", "sections", "facts", "must_not"}
def test_shape_and_version():
    assert DATA["version"] == 1 and "never tuned to" in DATA["_about"]
    assert len(QS) == 36
    ids = [q["id"] for q in QS]
    assert ids == ["q%02d" % i for i in range(1, 37)]
    for q in QS:
        assert set(q) - {"history"} == KEYS, q["id"]
        assert isinstance(q["q"], str) and q["q"].strip() and len(q["q"]) <= 600
        assert isinstance(q["in_scope"], bool) and isinstance(q["holdout"], bool)
        for s in q["sections"]:
            assert set(s) == {"anchor", "phrase"} and s["anchor"].strip() and s["phrase"].strip(), q["id"]
        assert all(isinstance(f, str) and f.strip() for f in q["facts"] + q["must_not"] + q["tags"])


def test_counts_by_type_and_language():
    assert Counter(q["type"] for q in QS) == TYPE_COUNTS
    langs = Counter(q["lang"] for q in QS)
    for lang, n in LANG_COUNTS.items():
        assert langs[lang] == n, (lang, langs)
    other = {k: v for k, v in langs.items() if k not in LANG_COUNTS}
    assert sum(other.values()) == 2 and len(other) == 2 and set(other) <= {"pl", "fr", "pt", "nl", "cs", "sv", "tr"}, other
    assert all(re.fullmatch(r"[a-z]{2,3}", q["lang"]) for q in QS)


def test_offtopic_followups_and_in_scope_rules():
    for q in QS:
        if q["type"] == "offtopic":
            assert q["in_scope"] is False and q["facts"] == [] and q["sections"] == [], q["id"]
        else:
            assert q["in_scope"] is True and len(q["facts"]) >= 1 and len(q["sections"]) >= 1, q["id"]
            assert q["must_not"], q["id"]
        if q["type"] == "followup":
            assert q["history"] and all(set(t) == {"q", "answer"} and t["q"] and t["answer"] for t in q["history"])
        else:
            assert "history" not in q, q["id"]
    assert sum(1 for q in QS if q["type"] == "offtopic" and "borderline" in q["tags"]) == 1


def test_tags_slang_typo_and_the_borderline_in_scope_question():
    tags = Counter(t for q in QS for t in q["tags"])
    assert tags["slang"] + tags["typo"] >= 4 and tags["typo"] >= 2
    assert set(tags) <= {"slang", "typo", "borderline"}
    assert any(q["in_scope"] and "borderline" in q["tags"] for q in QS)


def test_holdout_share_is_twelve_of_thirty_six():
    hold = [q for q in QS if q["holdout"]]
    assert len(hold) == 12
    assert {q["type"] for q in hold} >= {"howto", "troubleshooting", "capability", "meaning", "choice", "followup"}
    assert len({q["lang"] for q in hold}) >= 5


def test_the_owner_example_is_one_ukrainian_holdout_question_without_special_handling():
    hits = [q for q in QS if "підготувати сейлза" in q["q"]]
    assert len(hits) == 1 and hits[0]["lang"] == "uk" and hits[0]["holdout"] is True and hits[0]["type"] == "howto"


def test_no_long_dash_anywhere():
    assert chr(0x2014) not in RAW and chr(0x2013) not in RAW


def test_example_names_are_american_only():
    bad = [n for n in UA_NAMES if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", RAW, flags=re.IGNORECASE)]
    assert not bad, bad
