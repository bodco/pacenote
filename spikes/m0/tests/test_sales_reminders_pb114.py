"""PB-114 (SX7, rules/sales.yaml > tips > qualify): live reminders about open criteria. A reminder comes when the
client touches a criterion's topic, at a pause or at the 25/50/75% windows (planned criteria only); never in the first
3 minutes, at most one per 5 minutes; the old "after 40% or 10 minutes before the end" rule is gone; one final card
5 minutes before the end lists what is still open."""
from livetips_m0.rules import Rules
from livetips_m0.sales import SalesTracker
from livetips_m0.situation import next_situation


def tracker(method="bant", lang="en", planned=1800, plan=None):
    t = SalesTracker(Rules().sales, method, lang, [], planned)
    t.plan = plan
    return t


def qualify(t, sit, at, pause=False):
    return [x for x in t.tips(sit, at, pause=pause) if x["sales"] == "qualify"]


def test_the_rule_numbers_live_in_the_rules():
    q = Rules().sales["tips"]["qualify"]
    assert q["quiet_s"] == 180 and q["gap_s"] == 300 and q["windows"] == [0.25, 0.5, 0.75]
    assert "40%" not in q["when"]


def test_no_reminder_in_the_first_3_minutes_even_on_a_topic():
    t = tracker()
    assert not qualify(t, {"adjacent": ["timeline"]}, 179, pause=True)
    q = qualify(t, {"adjacent": ["timeline"]}, 181)
    assert q and q[0]["gist"] == "Not clear yet: Timeline", "the client touched the timeline: it goes first"


def test_the_topic_reminder_comes_for_any_open_criterion_not_only_the_plan():
    t = tracker(plan=["budget"])
    q = qualify(t, {"adjacent": ["authority"]}, 200)
    assert q and q[0]["uid"] == "sales-qualify-authority"


def test_a_covered_or_skipped_criterion_is_never_reminded():
    t = tracker()
    t.update({"deal": [{"criterion": "timeline", "state": "known", "what": "Q2"}]})
    t.fix("budget", "skip")
    assert not qualify(t, {"adjacent": ["timeline", "budget"]}, 200)


def test_a_pause_reminds_a_planned_criterion_only():
    t = tracker(plan=["timeline"])
    assert not qualify(t, {}, 200), "no topic, no pause, no window: quiet"
    q = qualify(t, {}, 200, pause=True)
    assert q and q[0]["uid"] == "sales-qualify-timeline"
    empty = tracker(plan=[])
    assert not qualify(empty, {}, 200, pause=True), "an empty plan: a pause reminds nothing"


def test_without_a_prep_plan_every_criterion_is_planned():
    t = tracker(plan=None)
    q = qualify(t, {}, 200, pause=True)
    assert q and q[0]["uid"] == "sales-qualify-budget"


def test_at_most_one_reminder_per_5_minutes():
    t = tracker(planned=3600)          # the first window at 900 s
    assert qualify(t, {"adjacent": ["budget"]}, 200)
    assert not qualify(t, {"adjacent": ["need"]}, 499, pause=True)
    q = qualify(t, {"adjacent": ["need"]}, 500)
    assert q and q[0]["uid"] == "sales-qualify-need"
    assert not qualify(t, {"adjacent": ["budget"]}, 850), "each criterion once"


def test_the_windows_at_25_50_75_percent():
    t = tracker(planned=2400)          # windows at 600, 1200, 1800 s
    assert not qualify(t, {}, 599)
    assert [x["uid"] for x in qualify(t, {}, 600)] == ["sales-qualify-budget"]
    assert not qualify(t, {}, 1000), "the 25% window is used up"
    assert [x["uid"] for x in qualify(t, {}, 1200)] == ["sales-qualify-authority"]
    assert [x["uid"] for x in qualify(t, {}, 1800)] == ["sales-qualify-need"]
    assert not qualify(t, {}, 1850), "no fourth window"


def test_a_late_first_step_gives_one_reminder_not_a_burst():
    t = tracker(planned=2400)
    assert len(qualify(t, {}, 1300)) == 1, "25% and 50% passed: one reminder"
    assert not qualify(t, {}, 1700), "both windows used up"
    assert qualify(t, {}, 1800)


def test_a_window_held_by_the_limit_waits():
    t = tracker(planned=2400)
    assert qualify(t, {"adjacent": ["timeline"]}, 500)
    assert not qualify(t, {}, 650), "the 25% window is held by the 5 minutes"
    assert [x["uid"] for x in qualify(t, {}, 800)] == ["sales-qualify-budget"]


def test_the_windows_count_planned_criteria_only():
    t = tracker(planned=2400, plan=["need"])
    assert [x["uid"] for x in qualify(t, {}, 600)] == ["sales-qualify-need"]
    assert not qualify(t, {}, 1200), "the plan is covered by reminders; the others stay quiet"


def test_the_old_40_percent_rule_is_gone():
    t = tracker(planned=3600)          # 25% = 900 s; the old rule waited until 40% = 1440 s
    assert qualify(t, {}, 900), "the first reminder comes at 25%, not at 40%"
    t = tracker(planned=1800)          # windows at 450 and 900 s, both used up
    assert qualify(t, {}, 450) and qualify(t, {}, 900)
    assert not qualify(t, {}, 1250), "10 minutes before the end is no trigger any more"
    assert not qualify(t, {}, 1290), "nor every step after 40%"


def test_no_qualify_reminder_in_the_last_5_minutes_only_the_final_card():
    t = tracker(planned=1800)
    tips = t.tips({"adjacent": ["budget"]}, 1560, pause=True)
    assert not [x for x in tips if x["sales"] == "qualify"]
    final = [x for x in tips if x["sales"] == "next_step"]
    assert len(final) == 1
    assert final[0]["gist"] == "Not covered: Budget, Authority, Need, Timeline. And a next step with a date"
    assert final[0]["phrase"] == "Propose a concrete step and a date now."
    assert not [x for x in t.tips({}, 1600) if x["sales"] == "next_step"], "the final card comes once"


def test_the_final_card_with_a_step_set_asks_the_first_open_criterion():
    t = tracker(planned=1800, plan=["budget", "timeline"])
    t.update({"next_step": {"what": "Demo", "due": "Friday", "owner": "me"},
              "deal": [{"criterion": "budget", "state": "known"}]})
    final = [x for x in t.tips({}, 1560) if x["sales"] == "next_step"]
    assert final and final[0]["gist"] == "Not covered: Timeline"
    assert final[0]["phrase"].endswith("?")


def test_the_final_card_without_open_criteria_is_the_next_step_card():
    t = tracker(planned=1800, plan=[])
    final = [x for x in t.tips({}, 1560) if x["sales"] == "next_step"]
    assert final and final[0]["gist"] == "No next step with a date yet"


def test_ukrainian_texts():
    t = tracker(lang="uk", planned=1800)
    q = qualify(t, {"adjacent": ["budget"]}, 200)
    assert q and q[0]["gist"].startswith("Ще не зʼясовано: ")
    final = [x for x in t.tips({}, 1560) if x["sales"] == "next_step"]
    assert final and final[0]["gist"].startswith("Не покрито: ") and final[0]["gist"].endswith(". І наступний крок з датою")
    assert final[0]["phrase"] == "Запропонуйте конкретний крок і дату зараз."


def test_challenger_reminds_a_step_not_done():
    t = SalesTracker(Rules().sales, "challenger", "en", [], 1800)
    q = qualify(t, {}, 200, pause=True)
    assert q and q[0]["gist"] == "Not done yet: Teach"


def test_the_situation_keeps_adjacent_for_this_step_only():
    s = next_situation({"adjacent": ["timeline", 7, "", "budget"]}, {}, 0, 0)
    assert s["adjacent"] == ["timeline", "budget"]
    assert "adjacent" not in next_situation({}, s, 0, 0), "never kept from the previous step"


def test_the_call_picture_asks_the_model_for_adjacent():
    t = tracker()
    key, rule = t.extra()
    assert '"adjacent"' in key and "adjacent =" in rule


def test_the_engine_passes_a_pause_when_the_pm_has_the_floor():
    """The engine's sales step: the last line heard is the PM's = a pause (the client finished)."""
    import threading
    from types import SimpleNamespace
    from livetips_m0.engine import Engine
    written = []
    e = Engine.__new__(Engine)
    e.sales, e.lock, e.t_started, e.paused = tracker(plan=["timeline"]), threading.RLock(), 0.0, False
    e.out_tips = SimpleNamespace(write=written.append)
    e.meta, e.tips_off = (lambda: {}), (lambda: False)
    e.history = [SimpleNamespace(speaker="them", text="We are looking at options")]
    e._sales_step({}, 200.0)
    assert not [x for x in written if x.get("sales") == "qualify"], "the client still has the floor"
    e.history.append(SimpleNamespace(speaker="me", text="Got it"))
    e._sales_step({}, 210.0)
    assert [x["uid"] for x in written if x.get("sales") == "qualify"] == ["sales-qualify-timeline"]


def test_a_pm_monologue_is_no_pause():
    import threading
    from types import SimpleNamespace
    from livetips_m0.engine import Engine
    written = []
    e = Engine.__new__(Engine)
    e.sales, e.lock, e.t_started, e.paused = tracker(plan=None), threading.RLock(), 0.0, False
    e.out_tips = SimpleNamespace(write=written.append)
    e.meta, e.tips_off = (lambda: {}), (lambda: False)
    e.history = [SimpleNamespace(speaker="me", text=w) for w in ("Let me show", "the dashboard", "and the export")]
    for at in (200.0, 300.0, 440.0):      # before the 25% window (450 s)
        e._sales_step({}, at)
    assert not [x for x in written if x.get("sales") == "qualify"], "the PM keeps the floor: no pause"
