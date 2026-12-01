"""PB-153: the agreement check compares fields the after-call notes recorded (op terms); no regular expression decides a
kind or a condition, an item without terms gives no card, and the live path calls no model."""
import json
from pathlib import Path

import pytest

from livetips_m0 import agreement as A
from livetips_m0 import callnotes as C
from livetips_m0 import commitments as R
from test_engine import _feed, _meeting_engine, _out

CALL1 = "2026-11-20-1000-weekly-sync.md"          # Friday 20.11.2026
QUOTE = "I can send the API docs by Friday if we get the API credentials"


def _quiet(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
    return json.dumps({"skip": True, "reason": "nothing"})


def _live(tmp_path, actions, terms=None):
    live = tmp_path / "live"
    R.record_call(live, call=CALL1, project="orbit", title="Weekly sync", people={}, actions=actions, theirs=[])
    if terms:
        notes = "## Meeting notes\n### Action items\n" + "".join(
            "- [10:00:0{}] **Me**: {}\n".format(i, a["what"]) for i, a in enumerate(actions))
        R.record_notes(live, call=CALL1, notes=notes, people={}, terms=terms)
    return live


def _index(live):
    return A.Index(A.project_items(live))


def _engine(tmp_path, live):
    return _meeting_engine(tmp_path, _quiet, situation=False, proactive=False, register_dir=str(live),
                           agreement_check=True)


def _cards(tmp_path):
    tips, _timing = _out(tmp_path)
    return [t for t in tips if t.get("kind") == "agreement_mismatch"]


COND = {1: {"kind": "decision", "condition": "if we get the API credentials", "due_date": "2026-11-27", "quote": QUOTE}}


def test_conditional_agreement_from_the_notes_terms_gives_one_card(tmp_path):
    live = _live(tmp_path, [{"what": "send the API docs by Friday", "due": "Friday"}], COND)
    assert any(e.get("op") == "terms" for e in R.read_events(live))
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    _feed(eng, clock, "[10:03:05] Other (en): Again, we agreed the API docs by Friday.", 2, 36185.0)
    cards = _cards(tmp_path)
    assert len(cards) == 1 and cards[0]["reason"] == "condition", cards
    assert cards[0]["items"][1] == "Condition: if we get the API credentials (not confirmed)"


def test_old_record_with_an_if_in_its_text_gives_no_card(tmp_path):
    # fail-before: main read the condition from the item's own words and gave a condition card
    live = _live(tmp_path, [{"what": "send the pricing page if Mike approves the budget", "due": ""}])
    assert _index(live).check("You promised the pricing page by Friday, we need it.") is None


def test_pb149_shaped_add_with_kind_and_condition_gives_no_card(tmp_path):
    # fail-before: main took the add line's own condition and kind
    live = tmp_path / "live"
    R.append(live, [{"op": "add", "id": "c1", "text": "send the API docs", "owner": "me", "call": CALL1,
                     "created": "2026-11-20T10:00:00", "due": "Friday", "kind": "target",
                     "condition": "if we get the API credentials"}])
    idx = _index(live)
    assert idx.check("We agreed the API docs would be ready by Friday.") is None
    assert idx.check("You promised the API docs by Monday, we need them.") is None


@pytest.mark.parametrize("what,line", [
    ("ask Mike if the budget is approved for the pricing page", "We agreed the pricing page budget by Friday."),
    ("deploy the billing service in the staging environment", "Ви обіцяли billing service у середовищі staging."),
    ("finish the billing service report", "Ви обіцяли billing service report до середини місяця."),
    ("finish the billing service report", "Ви обіцяли billing service report до четвертого числа, нам треба."),
    ("review the pricing page decisions", "You promised the pricing page review by 3 decisions."),
])
def test_golden_pb149_review_cases_give_no_card(tmp_path, what, line):
    # due Friday: a misread "середовищі" (Wednesday), "четвертого" (Thursday) or "3 decisions" (a date) would differ
    due = "" if what.startswith("ask") else "2026-11-27"
    terms = {1: {"kind": "decision", "condition": "", "due_date": due, "quote": "agreed " + what}}
    live = _live(tmp_path, [{"what": what, "due": ""}], terms)
    assert _index(live).check(line) is None


def test_field_mismatches_target_and_date(tmp_path):
    live = _live(tmp_path, [{"what": "ship the beta release build", "due": ""},
                            {"what": "send the invoice draft", "due": ""}],
                 {1: {"kind": "target", "condition": "", "due_date": "", "quote": "we aim for the beta release"},
                  2: {"kind": "decision", "condition": "", "due_date": "2026-11-27", "quote": "invoice draft by Friday"}})
    idx = _index(live)
    assert idx.check("We agreed the beta release build would ship.")["reason"] == "target"
    assert idx.check("You promised the invoice draft by Monday, we need it.")["reason"] == "date"
    assert idx.check("You promised the invoice draft by Friday, we need it.") is None
    assert idx.check("You promised the invoice draft by 27.11, we need it.") is None


def _cond_item(tmp_path, what, cond):
    return _index(_live(tmp_path, [{"what": what, "due": ""}],
                        {1: {"kind": "decision", "condition": cond, "due_date": "", "quote": what}}))


@pytest.mark.parametrize("cond", ["If we get the API credentials", "if we get  the API credentials.",
                                  "if we get the api credentials"])
def test_condition_in_the_item_text_in_another_case_or_spacing(tmp_path, cond):
    # fail-before: the condition was cut from the item's text only when it was an exact, case-sensitive substring, so
    # its words stayed in the match (the item was not found) and none were its own (saying it hid nothing)
    idx = _cond_item(tmp_path, "send the API docs if we get the API credentials", cond)
    hit = idx.check("You promised the API docs by Friday, we need them.")
    assert hit is not None and hit["reason"] == "condition", hit
    assert idx.check("You promised the API docs by Friday once we get the API credentials.") is None


def test_condition_in_the_item_text_under_another_connector(tmp_path):
    idx = _cond_item(tmp_path, "send the API docs once we get the API credentials", "if we get the API credentials")
    assert idx.check("You promised the API docs by Friday, we need them.")["reason"] == "condition"
    assert idx.check("You promised the API docs by Friday once we get the API credentials.") is None


def test_condition_not_in_the_item_text_still_gives_its_card(tmp_path):
    idx = _cond_item(tmp_path, "send the API docs", "if we get the API credentials")
    assert idx.check("You promised the API docs by Friday, we need them.")["reason"] == "condition"
    assert idx.check("You promised the API docs by Friday once we get the API credentials.") is None


def test_proposal_reply_and_recorded_due_on_the_card(tmp_path):
    live = _live(tmp_path, [{"what": "ship the beta release build", "due": ""},
                            {"what": "send the invoice draft", "due": ""}],
                 {1: {"kind": "proposal", "condition": "", "due_date": "", "quote": "we could ship the beta release"},
                  2: {"kind": "decision", "condition": "", "due_date": "2026-11-27", "quote": "invoice draft by Friday"}})
    idx = _index(live)
    hit = idx.check("We agreed the beta release build would ship.")
    assert hit["reason"] == "target" and hit["kind"] == "proposal"
    assert "as a proposal" in A.reply(hit, "en") and "як пропозицію" in A.reply(hit, "uk")
    hit = idx.check("You promised the invoice draft by Monday, we need it.")
    assert "2026-11-27" in A.reply(hit, "en")
    c = A.card(hit, t="00:00:05", src="00:00:05", who="Other", ui_lang="en", call_lang="en", uid="u1")
    assert "(2026-11-27)" in c["items"][0], c


def test_take_terms_stops_at_coverage():
    notes = ("## Meeting notes\n### Action items\n- [10:00:01] **Me**: send the API docs\n### Agreement terms\n"
             '- {"n": 1, "kind": "decision", "condition": "", "due": "", "quote": "send the API docs"}\n'
             "Coverage: 100%\n")
    out, terms = C.take_terms(notes, "[10:00:01] Me: I'll send the API docs.")
    assert "Coverage: 100%" in out and 1 in terms


def test_take_terms_validates_and_leaves_the_notes():
    notes = ("## Meeting notes\n### Action items\n- [10:00:01] **Me**: send the API docs\n### Agreement terms\n"
             '- {"n": 1, "kind": "decision", "condition": "if we get the API credentials", "due": "2026-11-27", '
             '"quote": "send the API docs by Friday if we get the API credentials"}\n'
             '- {"n": 2, "kind": "promise", "condition": "if Mike approves", "due": "2026-02-30", "quote": "never said on this call"}\n')
    out, terms = C.take_terms(notes, "[10:00:01] Me: I'll send the API docs by Friday if we get the API credentials.")
    assert "Agreement terms" not in out and "send the API docs" in out
    assert terms == {1: {"kind": "decision", "condition": "if we get the API credentials", "due_date": "2026-11-27",
                         "quote": "send the API docs by Friday if we get the API credentials"}}


def test_terms_prompt_only_with_the_setting_on(tmp_path):
    seen = []
    md = tmp_path / CALL1
    C.make_meeting(md, "notes", "t", "en", lambda s, u, n: seen.append(s) or "## Meeting notes", agreements=False)
    C.make_meeting(md, "notes", "t", "en", lambda s, u, n: seen.append(s) or "## Meeting notes", agreements=True)
    assert "### Agreement terms" not in seen[0] and "### Agreement terms" in seen[1] and "2026-11-27 Friday" in seen[1]


def test_rewrite_writes_terms_once(tmp_path):
    live = _live(tmp_path, [{"what": "send the API docs by Friday", "due": "Friday"}], COND)
    n = len(R.read_events(live))
    R.record_notes(live, call=CALL1, notes="## Meeting notes\n### Action items\n- [10:00:00] **Me**: send the API docs by Friday\n",
                   people={}, terms=COND)
    assert len(R.read_events(live)) == n


def test_the_live_path_makes_no_model_call(tmp_path):
    calls = []

    def resp(model, user):
        calls.append(user)
        return _quiet(model, user)
    live = _live(tmp_path, [{"what": "send the API docs by Friday", "due": "Friday"}], COND)
    eng, clock = _meeting_engine(tmp_path, resp, situation=False, proactive=False, register_dir=str(live),
                                 agreement_check=True)
    from livetips_m0.transcript import parse_line
    line = parse_line("[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, "Me")
    eng._agreement_card(line, 36005.0)
    assert calls == [] and len(_cards(tmp_path)) == 1
    src = Path(A.__file__).read_text(encoding="utf-8")
    assert "provider" not in src and "complete(" not in src and "import requests" not in src


@pytest.mark.parametrize("what,cond,said", [
    ("send the API docs if approved", "if approved", "You promised the API docs by Friday if approved."),
    ("надіслати API docs якщо погодять", "якщо погодять", "Ви обіцяли API docs до п'ятниці, якщо погодять."),
])
def test_one_word_condition_in_the_item_text(tmp_path, what, cond, said):
    # fail-before (review r6, 1): a one-content-word condition was never cut from the item's text, so it had no own
    # words and saying it again still gave a condition card
    idx = _cond_item(tmp_path, what, cond)
    assert idx.check(said) is None
    hit = idx.check(said.replace(" if approved", "").replace(", якщо погодять", ""))
    assert hit is not None and hit["reason"] == "condition", hit


def _add(cid, call, text="send the API docs"):
    return {"op": "add", "id": cid, "text": text, "owner": "me", "call": call, "created": call[:10] + "T10:00:00",
            "due": ""}


TERMS = {"kind": "decision", "condition": "if we get the API credentials", "due_date": "", "quote": QUOTE}
CALL2 = "2026-11-24-1000-weekly-sync.md"


def _terms_ev(cid, at):
    return dict({"op": "terms", "id": cid, "at": at}, **TERMS)


def test_join_keeps_the_newer_mentions_terms_and_split_gives_them_back():
    # fail-before (review r6, 2): op same parked the newer item with its terms and the older item had none. The split
    # and the move are guards: both refold without the same, so the older item never keeps the newer one's terms
    ev = [_add("c1", CALL1), _add("c2", CALL2), _terms_ev("c2", "2026-11-24T11:00:00"),
          {"op": "same", "id": "c2", "to": "c1", "at": "2026-11-24T11:00:01"}]
    joined = R.fold(ev)
    assert len(joined) == 1 and A.terms_of(joined[0])["condition"] == TERMS["condition"]
    split = {it["id"]: it for it in R.fold(ev + [{"op": "split", "id": "c2", "at": "2026-11-24T11:00:02"}])}
    assert not split["c1"].get("terms") and A.terms_of(split["c2"])["condition"] == TERMS["condition"]
    moved = {it["id"]: it for it in R.fold(ev + [{"op": "move", "id": "c2", "at": "2026-11-24T11:00:02"}])}
    assert list(moved) == ["c1"] and not moved["c1"].get("terms")
    assert not [k for it in list(split.values()) + list(moved.values()) for k in it if k.startswith("_")]


@pytest.mark.parametrize("with_terms", ["live", "folder"])
def test_same_id_in_two_registers_keeps_the_terms(tmp_path, with_terms):
    # fail-before (review r6, 3) for "folder": the project's register copy without terms won the merge by id
    live = tmp_path / "live"
    folder = live / CALL1[:-3]
    folder.mkdir(parents=True)
    terms = [_terms_ev("c1", "2026-11-20T11:00:00")]
    R.append(live, [_add("c1", CALL1)] + (terms if with_terms == "live" else []))
    R.append(folder, [_add("c1", CALL1)] + (terms if with_terms == "folder" else []))
    items = A.project_items(live)
    assert len(items) == 1 and A.terms_of(items[0])["condition"] == TERMS["condition"]
    assert A.Index(items).check("You promised the API docs by Friday, we need them.")["reason"] == "condition"


def test_kind_only_copy_wins_over_an_earlier_copy_without_terms():
    # fail-before (review r6, 3): the earlier copy without terms was kept and the target never gave a card
    old = dict(_add("c1", CALL1, "ship the beta release build"), status="open", terms={})
    new = dict(_add("c9", CALL2, "ship the beta release build"), status="open",
               terms={"kind": "target", "condition": "", "due_date": "", "quote": "we aim for the beta release"})
    merged = A._merge_copies([old, new])
    assert len(merged) == 1
    assert A.Index(merged).check("We agreed the beta release build would ship.")["reason"] == "target"
