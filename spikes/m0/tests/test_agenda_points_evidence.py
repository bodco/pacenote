"""PB-253-B: agenda items that are lists show their points, the strip does not flicker (one change per item per
120 s), and an item or point is done only with a quote of its outcome found in the call (rules/agenda.yaml)."""
from livetips_m0 import agenda
from livetips_m0.providers import FakeProvider
from livetips_m0.replay import build_engine
from livetips_m0.transcript import parse_line
from conftest import FIX
from test_engine import CFG, responder

LIST_BRIEF = ("## Checklist\n"
              "- [ ] **Scope:** 3 points to confirm <!-- agenda:f_scope -->\n"
              "  - [ ] Export to CSV <!-- agenda:f_scope.1 -->\n"
              "  - [x] Single sign-on <!-- agenda:f_scope.2 -->\n"
              "  - [ ] Audit log <!-- agenda:f_scope.3 -->\n"
              "- [ ] Release date <!-- agenda:f_date -->\n")


def _engine(tmp_path):
    clock = {"t": 36000.0}
    eng, _ = build_engine(CFG, FIX / "demo-call.md", tmp_path / "out", lambda: clock["t"], FakeProvider(responder))
    return eng, clock


def _say(eng, *texts):
    eng.history = [parse_line("[10:00:{:02d}] Other (en): {}".format(i, t), i + 1, "Me") for i, t in enumerate(texts)]


def test_sub_lines_are_points_of_the_item_above():
    assert agenda.full_items(LIST_BRIEF) == [("Scope: 3 points to confirm", False), ("Release date", False)]
    assert agenda.points(LIST_BRIEF) == [[("Export to CSV", False), ("Single sign-on", True), ("Audit log", False)], []]
    assert agenda.marked_ids(LIST_BRIEF, agenda.full_items(LIST_BRIEF)) == ["f_scope", "f_date"]
    # a checklist without sub-lines behaves as before, an evenly indented one too (its lines stay items)
    flat = "- [ ] One\n- [ ] Two\n"
    assert agenda.full_items(flat) == [("One", False), ("Two", False)] and agenda.points(flat) == [[], []]
    even = "  - [ ] One\n  - [ ] Two\n"
    assert agenda.full_items(even) == [("One", False), ("Two", False)] and agenda.points(even) == [[], []]
    # points never count toward max_items
    many = "".join("- [ ] Item {}\n  - [ ] a\n  - [ ] b\n".format(i) for i in range(3))
    assert len(agenda.full_items(many, max_items=3)) == 3


def test_quote_found_in_the_call():
    lines = ["We can ship on the 14th, that is agreed.", "Next topic."]
    assert agenda.quote_found("ship on the 14th, that is agreed", lines)
    assert agenda.quote_found("We can ship on 14th that is agreed", lines)          # close match
    assert not agenda.quote_found("we will ship next month for sure", lines)
    assert not agenda.quote_found("agreed", lines)                                  # too short to be evidence
    assert not agenda.quote_found("", lines)
    assert not agenda.quote_found("ship on the 14th", []) and not agenda.quote_found("ship on the 14th", ["", "..."])


def test_a_quote_with_a_different_key_word_is_no_evidence():
    # review r1: a char-level close match let the opposite outcome count as evidence
    assert not agenda.quote_found("we will ship on monday", ["we will ship on friday"])
    assert not agenda.quote_found("the budget is approved", ["the budget is not approved"])
    assert not agenda.quote_found("the budget is not approved", ["the budget is approved"])
    assert not agenda.quote_found("ship on the 14th of May", ["ship on the 15th of May"])
    assert not agenda.quote_found("we need two more weeks", ["we need six more weeks"])
    assert not agenda.quote_found("the audit log is in", ["the audit log is out"])
    assert not agenda.quote_found("we are able to ship", ["we are unable to ship"])
    assert not agenda.quote_found("we approved the budget", ["we approved half the budget"])
    assert not agenda.quote_found("we can ship it", ["we can't ship it"])
    assert agenda.quote_found("Mike confirmed the export to CSV", ["Mike has confirmed the export to CSV, fine."])
    assert agenda.quote_found("Emily approves the new pricing plan", ["Emily approves the new pricing plans"])


def test_a_negation_just_before_the_quote_is_no_evidence():
    # review r2: the exact match found "approved the budget" inside "we have not approved the budget"
    assert not agenda.quote_found("approved the budget", ["we have not approved the budget"])
    assert not agenda.quote_found("approved the budget", ["we have not yet approved the budget"])
    assert not agenda.quote_found("approved the new budget", ["we never approved the new budgets"])   # close match
    assert not agenda.quote_found("затвердили бюджет на квартал", ["ми не затвердили бюджет на квартал"])
    assert agenda.quote_found("approved the budget", ["we have not approved the budget", "ok, we approved the budget"])
    assert agenda.quote_found("approved the budget", ["after all we approved the budget"])
    assert agenda.quote_found("not approved the budget", ["we have not approved the budget"])


def test_quote_lookup_stays_fast_on_a_long_call():
    import time
    lines = ["Mike said the export and the audit log and the budget for the quarter are on the table {}".format(i)
             for i in range(900)]                                        # about 16,000 words
    start = time.monotonic()
    assert not agenda.quote_found("the client approved the new pricing for the enterprise plan today", lines)
    assert time.monotonic() - start < 1.0


def test_a_refresh_that_reorders_points_keeps_each_mark_on_its_point(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items(LIST_BRIEF)
        _say(eng, "Export to CSV is in, Mike confirmed it.")
        eng._agenda_from_model({"agenda_now": 0, "agenda_done": ["0.1"], "agenda_evidence": [
            {"n": "0.1", "t": "10:00:00", "quote": "Export to CSV is in"}]})
        eng.set_agenda_items(LIST_BRIEF.replace("  - [ ] Export to CSV", "  - [ ] Data retention <!-- agenda:f_scope.4 -->\n"
                                                "  - [ ] Export to CSV"))
        pts = {p["text"]: p["covered"] for p in eng.agenda_strip()[0]["points"]}
        assert pts == {"Data retention": False, "Export to CSV": True, "Single sign-on": True, "Audit log": False}
    finally:
        eng.pool.shutdown(wait=True)


def test_model_alternating_now_changes_an_item_at_most_once_per_120_s(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Deployment blockers\n- [ ] Authorization rollout\n")
        _say(eng, "Let us talk about deployment and authorization.")
        seen, changes = [s["state"] for s in eng.agenda_strip()], {0: [], 1: []}
        for r in range(24):                       # a round every 15 s for 6 minutes, the model flips every round
            clock["t"] = 36000.0 + 15 * r
            eng._agenda_from_model({"agenda_now": r % 2, "agenda_done": []})
            now = [s["state"] for s in eng.agenda_strip()]
            for i in (0, 1):
                if now[i] != seen[i]:
                    changes[i].append(clock["t"])
            seen = now
        for i in (0, 1):
            assert changes[i], "item {} never changed".format(i)
            assert all(b - a >= 120 for a, b in zip(changes[i], changes[i][1:])), changes
        # the PM's own state is never held
        eng.set_agenda_state(eng.agenda_ids[1] + "|now")
        assert eng.agenda_strip()[1]["state"] == "now"
    finally:
        eng.pool.shutdown(wait=True)


def test_an_item_held_back_from_now_is_still_raised(tmp_path):
    # review r1: item 1 was talked about for a minute while item 0 was held, and went to the wrap-up as "Not raised"
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Deployment blockers\n- [ ] Authorization rollout\n- [ ] Budget for Q1\n")
        _say(eng, "Let us talk about deployment, authorization and the budget.")
        for t, now in [(0, 0), (45, 1), (60, 1), (75, 1), (90, 1), (105, 1), (135, 2), (150, 2), (300, 2)]:
            clock["t"] = 36000.0 + t
            eng._agenda_from_model({"agenda_now": now, "agenda_done": []})
        assert [s["state"] for s in eng.agenda_strip()] == ["raised", "raised", "now"]
    finally:
        eng.pool.shutdown(wait=True)


def test_a_held_back_item_becomes_now_after_its_own_hold(tmp_path):
    # the todo -> raised change starts the item's own hold: it becomes now 120 s after it was raised, not before
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Deployment blockers\n- [ ] Authorization rollout\n")
        _say(eng, "Let us talk about deployment and authorization.")
        states = {}
        for t in [0, 45, 120, 150, 165]:
            clock["t"] = 36000.0 + t
            eng._agenda_from_model({"agenda_now": 0 if t == 0 else 1, "agenda_done": []})
            states[t] = [s["state"] for s in eng.agenda_strip()]
        assert states[45] == ["now", "raised"]
        assert states[150] == ["now", "raised"]
        assert states[165] == ["raised", "now"]
    finally:
        eng.pool.shutdown(wait=True)


def test_done_items_are_marked_in_the_agenda_and_a_refused_one_can_be_proven_later(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Release date\n- [ ] Export spec\n")
        _say(eng, "The release date is the 14th, that works for everyone.")
        eng._agenda_from_model({"agenda_now": -1, "agenda_done": [0, 1], "agenda_evidence": [
            {"n": 0, "t": "10:00:00", "quote": "the release date is the 14th"},
            {"n": 1, "t": "10:00:00", "quote": "Mike sends the export spec on Friday"}]})
        block = eng._situation_extra_input()
        assert "0. [done] Release date" in block and "1. Export spec" in block
        eng.set_agenda_items("- [ ] Release date\n- [ ] Export spec\n- [x] Budget for Q1\n- [ ] Hiring plan\n")
        eng.set_agenda_state(eng.agenda_ids[3] + "|skip")
        block = eng._situation_extra_input()
        assert "2. [done] Budget for Q1" in block and "3. [done] Hiring plan" in block
        eng.undo_agenda_refresh()
        assert [s["state"] for s in eng.agenda_strip()] == ["done", "raised"]
        _say(eng, "The release date is the 14th, that works for everyone.", "Mike sends the export spec on Friday.")
        clock["t"] += 130                         # past the hold of its raised mark
        eng._agenda_from_model({"agenda_now": -1, "agenda_done": [0, 1], "agenda_evidence": [
            {"n": 1, "t": "10:00:01", "quote": "Mike sends the export spec on Friday"}]})
        assert [s["state"] for s in eng.agenda_strip()] == ["done", "done"]
    finally:
        eng.pool.shutdown(wait=True)


def test_evidence_beyond_four_entries_is_ignored(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("".join("- [ ] Topic {}\n".format(i) for i in range(5)))
        _say(eng, *["Topic {} is settled, we keep it as planned.".format(i) for i in range(5)])
        eng._agenda_from_model({"agenda_now": -1, "agenda_done": [0, 1, 2, 3, 4], "agenda_evidence": [
            {"n": i, "t": "10:00:00", "quote": "Topic {} is settled, we keep it".format(i)} for i in range(5)]})
        assert [s["state"] for s in eng.agenda_strip()] == ["done"] * 4 + ["raised"]
    finally:
        eng.pool.shutdown(wait=True)


def test_undo_of_a_refresh_brings_back_the_old_points(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items(LIST_BRIEF)
        eng.set_agenda_items(LIST_BRIEF.replace("Audit log", "Data retention"))
        assert [p["text"] for p in eng.agenda_strip()[0]["points"]][-1] == "Data retention"
        eng.undo_agenda_refresh()
        assert [p["text"] for p in eng.agenda_strip()[0]["points"]] == ["Export to CSV", "Single sign-on", "Audit log"]
    finally:
        eng.pool.shutdown(wait=True)


def test_done_without_a_quote_found_in_the_call_is_refused(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Release date\n- [ ] Export spec\n- [ ] Budget for Q1\n")
        _say(eng, "The release date is the 14th, that works for everyone.", "Export spec, we talked a bit.")
        eng._agenda_from_model({"agenda_now": -1, "agenda_done": [0, 1, 2], "agenda_evidence": [
            {"n": 0, "t": "10:00:00", "quote": "the release date is the 14th"},
            {"n": 1, "t": "10:00:01", "quote": "Emily will send the export spec on Friday"}]})
        st = [s["state"] for s in eng.agenda_strip()]
        assert st[0] == "done"
        assert st[1] != "done" and st[2] != "done"        # a quote not in the call, and no quote at all
    finally:
        eng.pool.shutdown(wait=True)


def test_points_are_covered_by_evidence_and_the_item_is_done_when_all_are(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items(LIST_BRIEF)
        strip = eng.agenda_strip()
        assert [p["covered"] for p in strip[0]["points"]] == [False, True, False]   # the ticked point is covered
        assert "points" not in strip[1]
        _say(eng, "Export to CSV is in, Mike confirmed it.", "The audit log stays as it is now, fine by us.")
        eng._agenda_from_model({"agenda_now": 0, "agenda_done": ["0.1"], "agenda_evidence": [
            {"n": "0.1", "t": "10:00:00", "quote": "Export to CSV is in"}]})
        strip = eng.agenda_strip()
        assert [p["covered"] for p in strip[0]["points"]] == [True, True, False] and strip[0]["state"] == "now"
        assert "0.1 [covered] Export to CSV" in eng._situation_extra_input()
        clock["t"] += 150
        eng._agenda_from_model({"agenda_now": 0, "agenda_done": ["0.3"], "agenda_evidence": [
            {"n": "0.3", "t": "10:00:01", "quote": "the audit log stays as it is"}]})
        assert eng.agenda_strip()[0]["state"] == "done"
    finally:
        eng.pool.shutdown(wait=True)


def test_a_done_inside_the_hold_waits_and_is_not_lost(tmp_path):
    eng, clock = _engine(tmp_path)
    try:
        eng.set_agenda_items("- [ ] Release date\n- [ ] Export spec\n")
        _say(eng, "The release date is the 14th, that works for everyone.")
        eng._agenda_from_model({"agenda_now": 0, "agenda_done": []})
        assert eng.agenda_strip()[0]["state"] == "now"
        clock["t"] += 30
        eng._agenda_from_model({"agenda_now": 0, "agenda_done": [0], "agenda_evidence": [
            {"n": 0, "t": "10:00:00", "quote": "the release date is the 14th"}]})
        assert eng.agenda_strip()[0]["state"] == "now"          # held: it became now 30 s ago
        clock["t"] += 100
        eng._agenda_from_model({"agenda_now": 1, "agenda_done": [0]})    # the evidence is not sent again
        assert eng.agenda_strip()[0]["state"] == "done"
        # a done still held at the end of the call reaches the final strip
        _say(eng, "The release date is the 14th, that works for everyone.", "Export spec: Mike sends it on Friday.")
        clock["t"] += 10
        eng._agenda_from_model({"agenda_now": 1, "agenda_done": [1], "agenda_evidence": [
            {"n": 1, "t": "10:00:01", "quote": "Mike sends it on Friday"}]})
        assert eng.agenda_strip()[1]["state"] == "now"
        eng._emit_agenda(final=True)
        assert eng.agenda_strip()[1]["state"] == "done"
    finally:
        eng.pool.shutdown(wait=True)
