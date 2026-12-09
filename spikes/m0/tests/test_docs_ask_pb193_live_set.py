"""PB-193 T1: the live regression set played through `docs_ask.ask` with a deterministic FakeProvider.

The fixture is tools/tests/fixtures/help_questions_live.json (36 realistic questions in uk, en, de, it, es, pl, fr, each
with the guide sections that a good answer reads, as heading anchor plus a phrase). The responder is honest: step 1 (the
prompt with `map_data`) names the sections of the fixture, or says offtopic; step 2 returns a canned valid answer.

One test function per group (reach, material, schema, lexical independence, follow-up), so each engine task removes only
its own xfail markers. A case that fails on the code of PB-178 carries `xfail(strict=True)`: the gate stays green and a
case that starts to pass makes the run fail until the task that fixed it deletes the id from its constant.

To list the red cases of a branch (to maintain the constants): run this file with `pytest --runxfail -rf` (the xfail
markers are ignored then and the failing ids are the list).

Anti-tuning (spec 12.1, criterion 8): no question of the set, in any language, may appear in the engine code or in
`rules/`: nothing is tuned to one example question.
"""
import json
import re
from pathlib import Path

import pytest

from livetips_m0 import docs_ask
from livetips_m0.providers import FakeProvider

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tools" / "tests" / "fixtures" / "help_questions_live.json"
QUESTIONS = json.loads(FIXTURE.read_text(encoding="utf-8"))["questions"]
BY_ID = {q["id"]: q for q in QUESTIONS}
IN_SCOPE = [q for q in QUESTIONS if q["in_scope"]]
FOLLOWUPS = [q for q in QUESTIONS if q["type"] == "followup"]
SPEC_MATERIAL_CHARS = 26000          # spec 3.2: the material budget of the new flow (MATERIAL_CHARS from T3a on)

# Ids that fail on the code of PB-178 (run recorded in the T1 note). Each engine task deletes its own ids.
# No model call carries the question: the lexical gate (docs_ask.py, `mat["confident"]`) stops it before any call (every
# de, it, es, pl, fr question and the uk and en ones with no confident lexical match), or an off-topic question
# ends in a gap, not in a one-line off-topic answer. The 11 that pass today (q01, q06, q07, q11, q13, q14, q17, q26, q27,
# q31, q32: uk and en questions whose words the cards or the guide carry) carry no marker.
XFAIL_STEP1 = {
    "q02", "q03", "q04", "q05", "q08", "q09", "q10", "q12", "q15", "q16", "q18", "q19", "q20", "q21", "q22", "q23",
    "q24", "q25", "q28", "q29", "q30", "q33", "q34", "q35", "q36",
}
# The material the model reads misses a picked section. Reasons seen on this code: no model call at all; the uk
# interface reads the Ukrainian guide and cards, never the English section (q01, q06, q11, q13, q17, q27, q32);
# the top pieces are other ones, cut to 1800 characters (q07, q26). q14 and q31 pass today (their phrases are in
# the top pieces), so they carry no marker.
XFAIL_MATERIAL = {
    "q01", "q02", "q03", "q04", "q05", "q06", "q07", "q08", "q09", "q10", "q11", "q12", "q13", "q15", "q16", "q17",
    "q18", "q19", "q20", "q21", "q22", "q23", "q24", "q25", "q26", "q27", "q28", "q29", "q30", "q32", "q33",
}
# The answer has no `blocks`, no `verdict`, so the canned steps answer cannot survive validation (T4).
XFAIL_SCHEMA = {
    "q01", "q02", "q03", "q04", "q05", "q06", "q07", "q08", "q09", "q10", "q11", "q12", "q13", "q14", "q15", "q16",
    "q17", "q18", "q19", "q20", "q21", "q22", "q23", "q24", "q25", "q26", "q27", "q28", "q29", "q30", "q31", "q32",
    "q33",
}
# The calls depend on the lexical ranking (T3a removes the gate).
XFAIL_LEXICAL = {
    "q01", "q02", "q03", "q04", "q05", "q06", "q07", "q08", "q09", "q10", "q11", "q12", "q13", "q14", "q15", "q16",
    "q17", "q18", "q19", "q20", "q21", "q22", "q23", "q24", "q25", "q26", "q27", "q28", "q29", "q30", "q31", "q32",
    "q33",
}
# No `standalone_data` in the prompt and the thread does not always reach the first call (T3a).
XFAIL_FOLLOWUP = {
    "q31", "q32", "q33",
}


def _xf(ids, reason):
    def mark(q):
        if q["id"] in ids:
            return pytest.param(q, id=q["id"], marks=pytest.mark.xfail(strict=True, reason=reason))
        return pytest.param(q, id=q["id"])
    return mark


def _norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------------------------------------------------------- the responder

def _resolve_ref(anchor, phrase):
    """Placeholder (T1): no map ids yet, which today's code never reaches because it has no step 1. T2 replaces the
    body with `docs_map.resolve_ref(anchor, phrase)` (a top-level import, no lazy one) in this same file.

    For T2: `anchor` is a heading anchor of docs/en/live-tips.md or a help card id (a card ref goes to `sections` too,
    the fake sends `cards: []`); `phrase` is matched after collapsing whitespace, and for a heading over 6,000 characters
    it occurs exactly once and inside one line (a test below pins it), so it names one part unambiguously."""
    return None


def _question_of(user):
    m = re.search(r"<question_data>\n(.*?)\n</question_data>", user, re.S)
    return (m.group(1) if m else "").strip()


def _entry_for(user):
    text = _question_of(user)
    for q in QUESTIONS:
        if q["q"].strip()[:600] == text:
            return q
    return None


def standalone_of(q):
    """What the fake step 1 returns as `question_standalone`: a follow-up is rewritten with the previous question."""
    if q.get("history"):
        return "{} ({})".format(q["history"][-1]["q"], q["q"])
    return q["q"]


def respond(model, user):
    q = _entry_for(user)
    if q is None:
        return json.dumps({"answered": False})
    if "<map_data>" in user:                                  # step 1: classify and pick
        if not q["in_scope"]:
            return json.dumps({"type": "offtopic", "language": q["lang"], "question_standalone": q["q"],
                               "sections": [], "cards": [], "offtopic_reply": "This field is about Pacenote only."})
        ids = [i for i in (_resolve_ref(s["anchor"], s["phrase"]) for s in q["sections"]) if i]
        return json.dumps({"type": q["type"], "language": q["lang"], "question_standalone": standalone_of(q),
                           "sections": ids, "cards": [], "offtopic_reply": ""})
    if not q["in_scope"]:                                      # step 2 of an out-of-scope question (a recheck)
        return json.dumps({"answered": False, "verdict": "offtopic", "type": "offtopic", "language": q["lang"],
                           "blocks": [{"kind": "p", "text": "This field is about Pacenote only."}], "missing": []})
    return json.dumps({"verdict": "full", "type": q["type"], "language": q["lang"],
                       "blocks": [{"kind": "steps", "title": "Set up once", "items": ["Open Settings.", "Turn it on."]},
                                  {"kind": "p", "text": "That is all."}],
                       "missing": [], "setting_ids": ["invented.setting.id"],
                       "docs": [{"anchor": "no-such-anchor", "title": "Nothing"}]})


def play(q, tmp_path):
    prov = FakeProvider(respond)
    res = docs_ask.ask(q["q"], "uk" if q["lang"] == "uk" else "en", history=q.get("history"), repo_root=ROOT,
                       provider=prov, model="claude-sonnet-5-5", support_dir=tmp_path)
    return res, prov


def _tag_body(user, tag):
    m = re.search(r"<{0}>\n(.*?)\n</{0}>".format(tag), user, re.S)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- the fixture against the real guide and cards

def _guide():
    pieces = docs_ask.load_pieces(ROOT, "en")
    return {p["anchor"]: p for p in pieces}, pieces


def _cards():
    return {c["id"]: c for c in docs_ask.load_cards(ROOT, "en")}


def _card_text(c):
    return _norm(" ".join([c["title"], c["what"], c["how"], c["where"], c["limits"], " ".join(c["words"])]))


def _release(title, anchor):
    m = re.match(r"^(\d+(?:\.\d+)*[a-z]?\d*)\b", title)
    return m.group(1) if m else anchor


def _section_heading(ref, guide, cards):
    """The heading a section lives in (a card names its own anchor)."""
    if ref["anchor"] in guide:
        return ref["anchor"]
    return cards[ref["anchor"]]["anchor"]


def test_every_section_anchor_and_phrase_exists_in_the_real_guide_or_cards():
    guide, _ = _guide()
    cards = _cards()
    assert len(guide) > 80 and len(cards) > 50
    bad = []
    for q in QUESTIONS:
        for s in q["sections"]:
            if s["anchor"] in guide:
                text = _norm(guide[s["anchor"]]["text"])
            elif s["anchor"] in cards:
                text = _card_text(cards[s["anchor"]])
            else:
                bad.append((q["id"], s["anchor"], "no such heading anchor or card id"))
                continue
            if _norm(s["phrase"]) not in text:
                bad.append((q["id"], s["anchor"], s["phrase"]))
            if s["anchor"] in cards and cards[s["anchor"]]["anchor"] not in guide:
                bad.append((q["id"], s["anchor"], "the card anchor is not a heading"))
    assert not bad, bad


def test_a_phrase_in_a_large_heading_is_unique_and_on_one_line():
    """T2's resolve_ref must find one part from a phrase: in a heading over PART_SPLIT (6,000) characters the phrase
    occurs once and never across a line break, so a cut at a line cannot split it."""
    guide, _ = _guide()
    bad = []
    for q in QUESTIONS:
        for s in q["sections"]:
            h = guide.get(s["anchor"])
            if h is None or len(h["text"]) <= 6000:
                continue
            if _norm(h["text"]).count(_norm(s["phrase"])) != 1:
                bad.append((q["id"], s["anchor"][:12], s["phrase"], "not exactly once"))
            if not any(s["phrase"] in line for line in h["text"].splitlines()):
                bad.append((q["id"], s["anchor"][:12], s["phrase"], "across a line break"))
    assert not bad, bad


def test_howto_questions_read_three_sections_of_two_headings_of_different_releases():
    guide, _ = _guide()
    cards = _cards()
    howtos = [q for q in QUESTIONS if q["type"] == "howto"]
    assert len(howtos) == 7
    for q in howtos:
        heads = {_section_heading(s, guide, cards) for s in q["sections"]}
        releases = {_release(guide[h]["title"], h) for h in heads}
        assert len(q["sections"]) >= 3 and len(heads) >= 2 and len(releases) >= 2, (q["id"], heads)


def test_guide_text_of_every_section_is_not_the_question():
    """A fixture question is realistic phrasing of a user, not a heading copied (spec 12.1)."""
    guide, pieces = _guide()
    titles = {_norm(p["title"]).lower() for p in pieces}
    for q in QUESTIONS:
        assert _norm(q["q"]).lower().rstrip("?") not in titles, q["id"]


# ---------------------------------------------------------------- anti-tuning lint (criterion 8)

def _words(s):
    return re.findall(r"\w+", (s or "").lower())


def _grams(words, n=5):
    if len(words) < n:
        return {tuple(words)} if words else set()
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _lint_files():
    files = [ROOT / "spikes" / "m0" / "livetips_m0" / "docs_ask.py", ROOT / "spikes" / "m0" / "livetips_m0" / "docs_map.py"]
    files = [f for f in files if f.exists()]
    for f in sorted((ROOT / "rules").rglob("*")):
        if f.is_file() and f.suffix.lower() in (".yaml", ".yml", ".json", ".md", ".txt", ".py"):
            files.append(f)
    return files


def test_no_fixture_question_is_written_into_the_engine_or_the_rules():
    texts = {}
    for q in QUESTIONS:
        texts[q["id"]] = q["q"]
        for i, t in enumerate(q.get("history") or []):
            texts["{}.h{}".format(q["id"], i)] = t["q"]
    hits = []
    for f in _lint_files():
        body = _words(f.read_text(encoding="utf-8", errors="ignore"))
        have = set(tuple(body[i:i + 5]) for i in range(max(0, len(body) - 4)))
        for qid, text in texts.items():
            w = _words(text)
            if not w:
                continue
            if len(w) >= 5:
                if _grams(w) & have:
                    hits.append((qid, f.name))
            else:
                n = len(w)
                if any(body[i:i + n] == w for i in range(len(body) - n + 1)):
                    hits.append((qid, f.name))
    assert not hits, hits


def test_the_lint_itself_catches_a_copied_question(tmp_path):
    q = QUESTIONS[0]["q"]
    body = _words("some code " + q + " more code")
    assert _grams(_words(q)) & set(tuple(body[i:i + 5]) for i in range(len(body) - 4))


# ---------------------------------------------------------------- the harness: one test per group

@pytest.mark.parametrize("q", [_xf(XFAIL_STEP1, "PB-193 T3a")(q) for q in QUESTIONS])
def test_every_question_reaches_the_model_and_an_offtopic_one_ends_cleanly(q, tmp_path):
    res, prov = play(q, tmp_path)
    assert any(q["q"].strip()[:600] in c["user"] for c in prov.calls), "no model call carries the question"
    if not q["in_scope"]:
        assert res.get("verdict") == "offtopic" and res["gap"] is False


@pytest.mark.parametrize("q", [_xf(XFAIL_MATERIAL, "PB-193 T3a")(q) for q in IN_SCOPE])
def test_the_answer_step_reads_every_picked_section_within_the_budget(q, tmp_path):
    res, prov = play(q, tmp_path)
    assert prov.calls, "no model call"
    prompt = prov.calls[-1]["user"]
    assert "<docs_data>" in prompt
    material = _tag_body(prompt, "docs_data") + _tag_body(prompt, "cards_data")
    assert len(material) <= SPEC_MATERIAL_CHARS
    # Not asserted here: the 20,000 character floor of spec 12.2 item 2. It holds only when the picks are large (a
    # heading picked whole and expanded into parts), and a fake step 1 that names one part per phrase does not do that.
    flat = _norm(material)          # only the material tags: the question text in the prompt must not satisfy a phrase
    missing = [s["phrase"] for s in q["sections"] if _norm(s["phrase"]) not in flat]
    assert not missing, missing


@pytest.mark.parametrize("q", [_xf(XFAIL_SCHEMA, "PB-193 T4")(q) for q in IN_SCOPE])
def test_a_canned_steps_answer_survives_validation_and_invented_ids_do_not(q, tmp_path):
    res, _ = play(q, tmp_path)
    kinds = [b.get("kind") for b in res.get("blocks") or []]
    assert "steps" in kinds and res.get("verdict") == "full"
    assert res.get("what"), "what mirrors the first paragraph"
    assert "invented.setting.id" not in res["setting_ids"]
    assert "no-such-anchor" not in [d["anchor"] for d in res["docs"]]


@pytest.mark.parametrize("q", [_xf(XFAIL_LEXICAL, "PB-193 T3a")(q) for q in IN_SCOPE])
def test_no_lexical_score_decides_an_in_scope_question(q, tmp_path, monkeypatch):
    _, base = play(q, tmp_path)
    assert base.calls, "no model call"
    if hasattr(docs_ask, "retrieve"):
        monkeypatch.setattr(docs_ask, "retrieve", lambda *a, **k: {
            "cards": [], "pieces": [], "confident": False, "card_confident": False, "nearest": None})
    if hasattr(docs_ask, "lexical_pick"):
        monkeypatch.setattr(docs_ask, "lexical_pick", lambda *a, **k: [])
    _, forced = play(q, tmp_path)
    assert [c["user"] for c in forced.calls] == [c["user"] for c in base.calls]


@pytest.mark.parametrize("q", [_xf(XFAIL_FOLLOWUP, "PB-193 T3a")(q) for q in FOLLOWUPS])
def test_a_follow_up_sends_the_thread_first_and_the_standalone_question_to_the_answer_step(q, tmp_path):
    res, prov = play(q, tmp_path)
    assert prov.calls, "no model call"
    first = prov.calls[0]["user"]
    assert _norm(q["history"][-1]["q"]) in _norm(_tag_body(first, "history_data"))
    assert _norm(standalone_of(q)) in _norm(_tag_body(prov.calls[-1]["user"], "standalone_data"))
