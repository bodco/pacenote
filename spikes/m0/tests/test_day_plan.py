"""PB-449 (parity E9): the Day screen's rules in the core for the Windows client. The same vectors as the Mac's
app/Sources/CoreChecks/DayPlanChecks.swift, one test per check, in the same order, so the two can be read side by side."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from livetips_m0 import day_plan as dp
from livetips_m0.day_plan import Choices, ProjectColours, Recording, Slot

KYIV = ZoneInfo("Europe/Kyiv")


def at(d, h, m=0, month=11):
    return datetime(2026, month, d, h, m, tzinfo=KYIV)


def s(i, h, m, h2, m2, day=18):
    return Slot(i, at(day, h, m), at(day, h2, m2))


def days(ds):
    return [d.astimezone(KYIV).day for d in ds]


# days

def test_the_day_the_clock_goes_back_has_25_hours():
    b = dp.bounds(at(25, 12, month=10), KYIV)
    assert (b[1] - b[0]).total_seconds() == 25 * 3600


def test_the_strip_is_monday_to_friday():
    assert days(dp.strip(at(18, 15), tz=KYIV)) == [16, 17, 18, 19, 20]


def test_a_sunday_belongs_to_the_week_before_it_and_shows_only_when_it_is_open():
    assert days(dp.strip(at(22, 9), tz=KYIV)) == [16, 17, 18, 19, 20, 22]


def test_a_saturday_with_a_call_shows():
    assert len(dp.strip(at(18, 9), [s("sat", 10, 0, 11, 0, day=21)], tz=KYIV)) == 6


NIGHT = Slot("n", at(18, 23, 30), at(19, 0, 30))


def test_a_call_over_midnight_is_on_the_day_it_starts():
    assert len(dp.on(at(18, 1), [NIGHT], KYIV)) == 1 and dp.on(at(19, 1), [NIGHT], KYIV) == []


def test_hours_of_a_day():
    assert dp.hours(at(18, 1), [], KYIV) == (9, 17)                                           # an empty day shows 9 to 17
    assert dp.hours(at(18, 1), [s("a", 7, 30, 8, 0), s("b", 18, 0, 19, 15)], KYIV) == (7, 20)  # early and late calls fit
    assert dp.hours(at(18, 1), [NIGHT], KYIV) == (9, 24)                                      # over midnight ends at 24


# tasks by the day they are due (18.11.2026 is a Wednesday)

WED = at(18, 15)


def due(d, done=False, now=None):
    return dp.due_of(d, done, now or WED, KYIV)


def test_tasks_yesterday_is_overdue_today_is_today_at_any_hour():
    assert due(at(17, 23, 59)) == "overdue" and due(at(18, 9)) == "today" and due(at(18, 23)) == "today"


def test_tasks_this_week_ends_on_sunday():
    assert due(at(19, 0)) == "week" and due(at(22, 23)) == "week" and due(at(23, 0)) == "later"


def test_tasks_on_sunday_the_next_week_is_later():
    assert due(at(23, 9), False, at(22, 9)) == "later" and due(at(22, 9), False, at(22, 9)) == "today"


def test_tasks_no_date_has_its_group_a_done_task_is_never_overdue():
    assert due(None) == "none" and due(at(1, 9), True) == "done" and due(None, True) == "done"


# side by side

A, B, C, D = s("a", 10, 0, 11, 0), s("b", 10, 30, 11, 30), s("c", 11, 0, 12, 0), s("d", 12, 0, 13, 0)


def test_calls_joined_through_a_third_one_share_two_columns_and_back_to_back_is_no_overlap():
    lanes = dp.lanes([D, C, B, A])
    assert lanes["a"] == (0, 2) and lanes["b"] == (1, 2) and lanes["c"] == (0, 2)
    assert lanes["d"] == (0, 1)
    assert dp.lanes([]) == {}


def test_the_longer_of_two_calls_that_start_together_takes_the_first_column():
    long, short = s("z", 10, 0, 12, 0), s("y", 10, 0, 10, 30)
    assert dp.lanes([short, long]) == {"z": (0, 2), "y": (1, 2)}


# which one are you joining

def test_which_call_the_pm_joins():
    ch, day = Choices(), [A, B, C, D]
    assert dp.standing(D, day, ch) == ("alone",)                                     # nothing at the same time
    assert dp.standing(A, day, ch) == ("ask", ["b"]) and dp.standing(B, day, ch) == ("ask", ["a", "c"])
    ch.join(A, day)
    assert dp.standing(A, day, ch) == ("joined", ["b"]) and dp.standing(B, day, ch) == ("left", "a")
    assert dp.standing(C, day, ch) == ("alone",)                                     # overlaps only a left one
    ch.join(B, day)
    assert sorted(ch.joined) == ["b"] and dp.standing(A, day, ch) == ("left", "b")   # a swap takes the first back
    moved = Slot("b2", at(18, 10, 15), at(18, 11, 15))
    assert dp.standing(A, [A, moved], ch) == ("ask", ["b2"])                         # a moved meeting asks again
    back = Choices.from_json(json.loads(json.dumps(ch.to_json())))
    assert back == ch                                                                # survives a restart
    ch.prune(at(18, 12) + timedelta(days=31))
    assert ch.joined == {}                                                           # older than a month go


def test_the_choices_file_holds_the_macs_dates():
    """Foundation's JSONEncoder writes a Date as seconds since 2001-01-01 UTC; the file reads the same on both."""
    ch = Choices()
    ch.join(A, [A])
    raw = ch.to_json()
    assert raw == {"joined": {"a": (A.start - datetime(2001, 1, 1, tzinfo=ZoneInfo("UTC"))).total_seconds()}}


# a colour per project

def test_projects_take_the_palette_in_order():
    p = ProjectColours()
    assert p.assign(["orbit", "northwind", ""]) and p.slot("orbit") == 0 and p.slot("northwind") == 1 and len(p.slots) == 2
    assert not p.assign(["northwind", "orbit"])                                      # a known project is left alone
    p.set("orbit", 5); p.set("orbit", 99); p.set("orbit", 4)
    p.assign(["hiring"])
    assert p.slot("orbit") == 5 and p.slot("northwind") == 1 and p.slot("hiring") == 0
    p.assign([f"x{i}" for i in range(8)])
    assert set(p.slots.values()) == set(ProjectColours.AUTOMATIC) and 4 not in p.slots.values() and 6 not in p.slots.values()
    assert p.slot(None) is None and p.slot("unknown") is None                        # no project, no colour


def test_a_projects_colour_is_the_pms_choice():
    q = ProjectColours()
    q.assign(["project:orbit", "project:northwind"])
    q.set("project:orbit", 7)
    assert q.slot("project:orbit") == 7 and q.is_chosen("project:orbit") and q.slot("project:northwind") == 1
    q.set("project:orbit", 4); q.set("project:orbit", 6); q.set("project:orbit", -1)
    assert q.slot("project:orbit") == 7                                              # second blue, second green not offered
    q.assign(["project:a", "project:b", "project:c", "project:d", "project:e"])
    assert "project:orbit" in q.slots and q.slot("project:orbit") == 7               # a new project never changes a choice
    q.set("project:orbit", None)
    assert not q.is_chosen("project:orbit") and q.slot("project:orbit") in ProjectColours.AUTOMATIC
    first_six = ProjectColours()
    first_six.assign([f"p{i}" for i in range(1, 7)])
    assert [first_six.slot(f"p{i}") for i in range(1, 7)] == [0, 1, 2, 3, 5, 7]
    assert ProjectColours.AUTOMATIC == [0, 1, 2, 3, 5, 7]


REG_P = [("orbit", "Orbit Launch"), ("northwind", "Northwind Studio")]
REG_W = ["Mike Workspace"]


def test_one_key_per_project_the_name_or_the_slug():
    k = ProjectColours.key
    assert k("Orbit Launch", REG_P, REG_W) == "project:orbit" and k("orbit", REG_P, REG_W) == "project:orbit"
    assert k("ORBIT-launch", REG_P, REG_W) == "project:orbit"
    assert k("Mike Workspace", REG_P, REG_W) == "workspace:Mike Workspace"
    assert k("Emily Side Gig", REG_P, REG_W) == "name:emilysidegig" and k("", REG_P, REG_W) is None
    assert ProjectColours.key_of_project_key("orbit") == "project:orbit" and ProjectColours.key_of_project_key("other:x") == "name:x"
    twin = [("volt", "Volt Internal"), ("lumen-app", "Lumen")]
    assert k("Volt", twin, ["Volt"]) == "workspace:Volt" and k("volt", twin, ["Volt"]) == "project:volt"
    assert k("Lumen", twin, ["Volt"]) == "project:lumen-app" and k("VOLT", twin, ["Volt"]) == "project:volt"


def test_a_colour_taken_by_hand_frees_itself_from_the_project_that_had_it():
    h = ProjectColours()
    h.assign(["project:a", "project:b"])
    h.set("project:a", 1)
    assert h.slot("project:a") == 1 and h.slot("project:b") == 0 and not h.is_chosen("project:b")
    h.set("project:c", 1)
    assert h.slot("project:a") == 1 and h.slot("project:b") == 0                    # two choices of one colour both stay
    full = ProjectColours()
    full.assign([f"p{i}" for i in range(1, 7)])
    full.set("p1", 1); full.set("p7", 2)
    assert full.slot("p2") == 0 and full.slot("p3") == 2                            # no free colour: the automatic one stays


OLD = {"slots": {"project:orbit": 0, "name:orbit": 4, "name:Northwind Studio": 1, "project:northwind": 2, "name:solo": 6,
                 "project:late": 3, "name:Emily Side Gig": 7}}


def canon(key):
    return ProjectColours.canonical(key, REG_P, REG_W)


def test_an_old_file_is_folded_once():
    f = ProjectColours.from_json(OLD)
    assert f.version == 1                                                           # no version is the old file
    assert f.fold(canon)
    assert sorted(f.slots) == ["name:emilysidegig", "name:solo", "project:late", "project:northwind", "project:orbit"]
    assert f.slot("project:orbit") == 0 and f.slot("project:northwind") == 2       # the key written now keeps its colour
    assert 4 not in f.slots.values() and 6 not in f.slots.values() and f.slot("name:solo") is not None
    again = f.copy()
    assert not f.fold(canon) and f == again                                         # folding again changes nothing
    keep = ProjectColours(slots={"project:orbit": 6}, chosen={"project:northwind": 6})
    keep.fold(canon)
    assert keep.slot("project:northwind") == 6 and keep.slot("project:orbit") != 6  # a choice is never changed by the fold
    back = ProjectColours.from_json(json.loads(json.dumps(f.to_json())))
    assert back == f and back.version == ProjectColours.CURRENT_VERSION             # the file survives a restart
    assert ProjectColours.from_json({"slots": {"a": 42, "b": 2}}).slots == {"b": 2}  # a colour not in the palette is dropped


# what was recorded, and the call the screen opens on

CALLS = [(s("sync", 9, 0, 9, 30), "team-sync"), (s("a", 10, 0, 11, 0), "orbit-review"), (s("b", 10, 30, 11, 30), "northwind")]


def test_a_recording_joins_its_call():
    got = dp.recordings([Recording("1", "team-sync", at(18, 9, 2)), Recording("2", "orbit-review", at(18, 9, 45)),
                         Recording("3", "renamed", at(18, 10, 40))], CALLS)
    assert got == {"sync": "1", "a": "2"}                         # by title; a renamed one inside an overlap is not guessed
    assert dp.recordings([Recording("4", "renamed", at(18, 9, 5))], CALLS) == {"sync": "4"}
    twice = dp.recordings([Recording("5", "team-sync", at(18, 9, 20)), Recording("6", "team-sync", at(18, 9, 1))], CALLS)
    assert twice == {"sync": "6"}                                 # the nearest to its start is the call's


def test_the_call_the_screen_opens_on():
    slots = [c for c, _ in CALLS]
    assert dp.opening(slots, Choices(), at(18, 8)) == "sync" and dp.opening(slots, Choices(), at(18, 10, 3)) == "a"
    assert dp.opening(slots, Choices(), at(18, 10, 20)) == "b" and dp.opening(slots, Choices(), at(18, 10, 50)) == "b"
    assert dp.opening(slots, Choices(), at(18, 12)) is None
    left = Choices()
    left.join(slots[1], slots)
    assert dp.opening(slots, left, at(18, 10, 20)) == "a"         # a call left for another one is not opened by itself


def test_the_line_of_people_in_the_context():
    ctx = "\nParticipants: Mike, Emily"
    assert dp.context_shown(ctx) == "" and dp.context_shown("a\n\nУчасники: Mike") == "a\n"
    assert dp.context_stored("Agree the date", ctx) == "Agree the date\nParticipants: Mike, Emily"
    assert dp.context_shown(dp.context_stored("two\n", ctx)) == "two\n"
    assert dp.context_stored("Participants: Sarah", ctx) == "Participants: Sarah" and dp.context_stored("x", "") == "x"


# the file and the command the Windows window uses (PB-449)

@pytest.fixture
def support(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Orbit Launch", "slug": "orbit", "root": str(tmp_path / "o")},
        {"name": "Northwind Studio", "slug": "northwind", "root": str(tmp_path / "n")}]}), encoding="utf-8")
    return tmp_path


def run(op, body=None):
    return dp.colours_op(op, body or {})


def test_the_colours_live_in_the_macs_file_with_the_macs_keys(support):
    got = run("get")
    assert got["ok"] and got["colours"] == {"project:orbit": 0, "project:northwind": 1} and got["chosen"] == []
    assert got["offered"] == [0, 1, 2, 3, 5, 7]
    got = run("set", {"key": "project:northwind", "slot": 7})
    assert got["colours"]["project:northwind"] == 7 and got["chosen"] == ["project:northwind"]
    on_disk = json.loads((support / "project-colours.json").read_text(encoding="utf-8"))
    assert on_disk == {"chosen": {"project:northwind": 7}, "slots": {"project:northwind": 1, "project:orbit": 0}, "version": 2}
    got = run("set", {"key": "project:northwind", "slot": None})
    assert got["chosen"] == [] and got["colours"]["project:northwind"] in ProjectColours.AUTOMATIC


def test_an_old_mac_file_is_folded_by_the_first_read(support):
    (support / "project-colours.json").write_text(json.dumps(OLD), encoding="utf-8")
    got = run("get")
    assert got["colours"]["project:orbit"] == 0 and got["colours"]["project:northwind"] == 2
    assert json.loads((support / "project-colours.json").read_text(encoding="utf-8"))["version"] == 2


def test_a_wrong_request_changes_nothing(support):
    run("get")
    before = (support / "project-colours.json").read_bytes()
    assert run("set", {"key": "project:orbit", "slot": 4})["colours"]["project:orbit"] == 0   # not offered
    assert run("set", {"key": "", "slot": 1})["ok"]
    assert (support / "project-colours.json").read_bytes() == before
    assert not run("nope")["ok"]


def test_a_broken_file_reads_as_empty(support):
    (support / "project-colours.json").write_text("{not json", encoding="utf-8")
    assert run("get")["colours"] == {"project:orbit": 0, "project:northwind": 1}


# the Day screen of the Windows window (PB-403): the whole day from the calendar's events and the recordings

def _ev(i, title, start, minutes):
    s = datetime.fromisoformat(start)
    return {"id": i, "title": title, "start": s.isoformat(), "end": (s + timedelta(minutes=minutes)).isoformat()}


def day(body):
    return dp.day_op(body.pop("op", "day"), body)


def test_the_day_opens_on_the_next_call_with_lanes_colours_and_the_strip(support):
    now = "2026-12-28T09:50:00"                                   # a Monday, in the computer's zone
    got = day({"now": now, "events": [_ev("a", "Orbit Launch weekly", "2026-12-28T10:00:00", 30),
                                      _ev("b", "Hiring sync", "2026-12-29T11:00:00", 60)],
               "recordings": [{"id": "r1", "title": "Standup", "start": "2026-12-28T09:00:00", "minutes": 15}]})
    assert got["ok"] and got["opening"] == "a" and got["day"] == "2026-12-28"
    assert got["strip"] == ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"]
    rows = {r["id"]: r for r in got["rows"]}
    assert set(rows) == {"a", "r1"}                               # the open day only
    assert rows["a"]["slot"] == 0 and rows["a"]["project"] == "project:orbit"   # named in the title: its colour
    assert rows["r1"]["slot"] is None and rows["r1"]["kind"] == "recording" and rows["r1"]["over"]
    assert rows["a"]["lane"] == [0, 1] and rows["a"]["standing"] == ["alone"] and not rows["a"]["over"]
    assert got["dots"]["2026-12-29"] == [None] and got["hours"] == [9, 17]
    other = day({"now": now, "day": "2026-12-29", "events": [_ev("b", "Hiring sync", "2026-12-29T11:00:00", 60)]})
    assert [r["id"] for r in other["rows"]] == ["b"] and other["day"] == "2026-12-29"


def test_two_calls_at_the_same_time_ask_and_a_join_is_kept_in_the_macs_file(support):
    now = "2026-12-28T09:00:00"
    evs = [_ev("a", "Orbit review", "2026-12-28T10:00:00", 60), _ev("b", "Northwind call", "2026-12-28T10:30:00", 30)]
    rows = {r["id"]: r for r in day({"now": now, "events": evs})["rows"]}
    assert rows["a"]["standing"] == ["ask", ["b"]] and rows["b"]["standing"] == ["ask", ["a"]]
    assert rows["a"]["lane"] == [0, 2] and rows["b"]["lane"] == [1, 2]
    got = day({"op": "join", "id": "b", "now": now, "events": evs})
    rows = {r["id"]: r for r in got["rows"]}
    assert rows["b"]["standing"] == ["joined", ["a"]] and rows["a"]["standing"] == ["left", "b"] and got["opening"] == "b"
    joined = json.loads((support / "day-choices.json").read_text(encoding="utf-8"))["joined"]
    assert list(joined) == ["b"] and isinstance(joined["b"], float)
    got = day({"op": "join", "id": "a", "now": now, "events": evs})          # Swap
    assert {r["id"]: r for r in got["rows"]}["a"]["standing"] == ["joined", ["b"]]


def test_a_recorded_call_is_over_and_the_next_call_on_another_day_comes_with_its_row(support):
    now = "2026-12-28T10:10:00"
    evs = [_ev("a", "Orbit review", "2026-12-28T10:00:00", 60), _ev("b", "Hiring sync", "2026-12-29T11:00:00", 60),
           _ev("c", "Northwind call", "2026-12-29T11:30:00", 30)]
    got = day({"now": now, "events": evs,
               "recordings": [{"id": "rec:r1", "title": "Orbit review", "start": "2026-12-28T10:01:00", "minutes": 40}]})
    rows = {r["id"]: r for r in got["rows"]}
    assert set(rows) == {"a"} and rows["a"]["over"] and rows["a"]["record"] == "rec:r1"     # one block, recorded
    assert got["opening"] == "b"                                                            # not the recorded one
    assert got["opening_row"]["id"] == "b" and got["opening_row"]["standing"] == ["ask", ["c"]]
    assert got["opening_row"]["lane"] == [0, 2]
    assert day({"now": "2027-01-10T10:00:00", "events": evs})["opening_row"] is None


def test_a_call_that_is_over_does_not_compete_and_a_bad_request_changes_nothing(support):
    now = "2026-12-28T10:40:00"
    evs = [_ev("a", "Orbit review", "2026-12-28T10:00:00", 30), _ev("b", "Late call", "2026-12-28T10:15:00", 60)]
    rows = {r["id"]: r for r in day({"now": now, "events": evs})["rows"]}
    assert rows["a"]["over"] and rows["b"]["standing"] == ["alone"]
    assert not day({"op": "join", "id": "zzz", "now": now, "events": evs})["ok"]
    assert not (support / "day-choices.json").exists()
    assert not day({"now": "yesterday"})["ok"] and not dp.day_op("nope", {})["ok"]
    assert day({"now": now, "events": [{"id": "x", "start": "bad"}, "junk"]})["rows"] == []
