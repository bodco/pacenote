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
