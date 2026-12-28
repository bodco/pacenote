"""PB-450 (Windows, Daybook lists): the Calls screen by day, Done and All in the Tracker, the Statistics chart by project
and the page of a series. The Mac's DayCalls, DayTasks, DayStats and DaySeries rules, read from the core."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from livetips_m0 import call_series as S, call_stats as cs, commitments, day_plan as dp, task_flow as F

NOW = dt.datetime(2026, 12, 17, 15, 0)  # a Thursday


@pytest.fixture
def support(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    (tmp_path / "support").mkdir()
    (tmp_path / "support" / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Orbit Launch", "slug": "orbit", "root": str(tmp_path / "orbit"), "workspace": "Client A"},
        {"name": "Northwind Studio", "slug": "northwind", "root": str(tmp_path / "northwind"), "workspace": "Client B"}],
        "workspaces": [{"name": "Client A", "root": str(tmp_path / "a"), "projects": []},
                       {"name": "Client B", "root": str(tmp_path / "b"), "projects": []}]}), encoding="utf-8")
    return tmp_path / "support"


def _calls():
    return [
        {"id": "2026-12-17-1000-orbit-launch-weekly.app.md", "title": "Orbit Launch weekly", "date": "2026-12-17", "time": "10:00", "minutes": 30, "hasNotes": True},
        {"id": "2026-12-17-1400-standup.app.md", "title": "Standup", "date": "2026-12-17", "time": "14:00", "minutes": 15, "hasNotes": False},
        {"id": "2026-12-16-0900-northwind-studio-review.app.md", "title": "Northwind Studio review", "date": "2026-12-16", "time": "09:00", "minutes": 45, "hasNotes": True},
        {"id": "2026-12-10-1000-old.app.md", "title": "Old call", "date": "2026-12-10", "time": "10:00", "minutes": None, "hasNotes": True},
    ]


# ---------------------------------------------------------------- Calls: by day, search, filters, colours

def test_calls_come_by_day_newest_first_each_in_its_projects_colour(support):
    got = dp.day_op("calls", {"now": NOW.isoformat(), "calls": _calls(), "default_project": "orbit"})
    assert got["ok"] and got["total"] == 4 and got["shown"] == 4
    assert [(d["day"], d["kind"]) for d in got["days"]] == [("2026-12-17", "today"), ("2026-12-16", "yesterday"), ("2026-12-10", "date")]
    today = got["days"][0]["calls"]
    assert [c["time"] for c in today] == ["14:00", "10:00"], "the newest first inside a day"
    by_id = {c["id"]: c for c in sum((d["calls"] for d in got["days"]), [])}
    orbit, north = by_id["2026-12-17-1000-orbit-launch-weekly.app.md"], by_id["2026-12-16-0900-northwind-studio-review.app.md"]
    assert orbit["project"] == "project:orbit" and isinstance(orbit["slot"], int)
    assert north["project"] == "project:northwind" and north["slot"] != orbit["slot"]
    # a title that names no project takes the window's own project and its colour
    assert by_id["2026-12-17-1400-standup.app.md"]["project"] == "project:orbit"
    assert by_id["2026-12-17-1400-standup.app.md"]["slot"] == orbit["slot"]


def test_a_call_without_any_project_is_grey(support):
    got = dp.day_op("calls", {"now": NOW.isoformat(), "calls": _calls()})
    standup = next(c for d in got["days"] for c in d["calls"] if c["title"] == "Standup")
    assert standup["project"] is None and standup["slot"] is None


def test_the_search_and_the_project_filter_narrow_the_list_and_total_stays(support):
    base = {"now": NOW.isoformat(), "calls": _calls(), "default_project": "orbit"}
    found = dp.day_op("calls", {**base, "q": "  STANDUP "})
    assert [c["id"] for d in found["days"] for c in d["calls"]] == ["2026-12-17-1400-standup.app.md"]
    assert found["total"] == 4 and found["shown"] == 1, "total lets the window tell 'no calls yet' from 'no call matches'"
    by_project = dp.day_op("calls", {**base, "project": "project:northwind"})
    assert [c["title"] for d in by_project["days"] for c in d["calls"]] == ["Northwind Studio review"]
    assert [p["name"] for p in by_project["projects"]] == ["Northwind Studio", "Orbit Launch"], "the filter lists every project that has calls"
    by_date = dp.day_op("calls", {**base, "q": "2026-12-10"})
    assert [c["title"] for d in by_date["days"] for c in d["calls"]] == ["Old call"]
    assert dp.day_op("calls", {**base, "q": "nothing like this"})["days"] == []


def test_bad_calls_are_skipped_and_the_time_is_needed(support):
    got = dp.day_op("calls", {"now": NOW.isoformat(), "calls": [{"id": "x", "title": "No date"}, "junk", {"title": "No id", "date": "2026-12-17"},
                                                                    {"id": "ok.md", "title": "Fine", "date": "2026-12-17"}]})
    assert got["total"] == 1 and got["days"][0]["calls"][0]["id"] == "ok.md"
    assert dp.day_op("calls", {})["ok"] is False


# ---------------------------------------------------------------- Tasks: Done and All

CALL = "2026-12-20-1000-weekly.md"


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    proj = tmp_path / "Atlas"
    (proj / "live").mkdir(parents=True)
    (d / "state").mkdir(parents=True)
    (d / "projects.json").write_text(json.dumps({"projects": [{"name": "Atlas", "slug": "atlas", "root": str(proj)}]}), encoding="utf-8")
    (proj / "live" / CALL).write_text("# Live transcript: Weekly sync\n- Start: 2026-12-20 10:00:00\n\n[10:01] Mike: plan\n", encoding="utf-8")
    return d


def _live(data) -> Path:
    return Path(json.loads((data / "projects.json").read_text())["projects"][0]["root"]) / "live"


def _add(data, cid, text, owner="me"):
    commitments.append(_live(data), [{"op": "add", "id": cid, "text": text, "owner": owner, "project": "atlas", "call": CALL,
                                      "created": "2026-12-20T10:00:00", "due": ""}])


def test_a_ticked_task_kept_here_stays_with_its_done_day_and_source(data):
    _add(data, "c-1", "Book the venue")
    _add(data, "c-2", "Send the budget")
    commitments.append(_live(data), [{"op": "done", "id": "c-2", "at": "2026-12-22T09:30:00", "source": "manual", "call": CALL}])
    rows = {r["id"]: r for r in F.tracker(data)["items"]}
    assert set(rows) == {"c:c-1", "c:c-2"}, "the ticked one is no longer dropped"
    assert rows["c:c-1"]["done"] is False and rows["c:c-1"]["status"] == "Open" and rows["c:c-1"]["doneDay"] == ""
    done = rows["c:c-2"]
    assert done["done"] is True and done["status"] == "done" and done["local"] is True
    assert done["doneDay"] == "2026-12-22" and done["doneSource"] == "manual"
    assert done["callTitle"] == "Weekly sync" and done["project"] == "Atlas"


def test_a_ticked_item_linked_to_hubspot_or_notion_stays_with_those_rows(data):
    _add(data, "c-3", "Call Emily")
    commitments.append(_live(data), [{"op": "crm_link", "id": "c-3", "crm_task": "77", "crm_portal": "4711", "at": "1"},
                                     {"op": "done", "id": "c-3", "at": "2026-12-22T09:30:00", "source": "manual", "call": CALL}])
    _add(data, "c-4", "Fix the login")
    commitments.append(_live(data), [{"op": "link", "id": "c-4", "notion_page": "page-a", "at": "1"},
                                     {"op": "done", "id": "c-4", "at": "2026-12-22T09:30:00", "source": "manual", "call": CALL}])
    assert F.tracker(data)["items"] == []


# ---------------------------------------------------------------- Statistics: minutes by project, scope

def _call(root, name):
    live = root / "live" / name[:-3]
    live.mkdir(parents=True, exist_ok=True)
    (live / name).write_text("# Live transcript: x\n[10:00:00] Me (en): hi\n", encoding="utf-8")


def test_the_bars_split_the_minutes_by_project_and_the_legend_orders_them(tmp_path):
    for n in ("2026-12-15-1000-a.app.md", "2026-12-15-1100-b.app.md", "2026-12-16-0900-c.app.md"):
        _call(tmp_path, n)
    calls = [{"id": "2026-12-15-1000-a.app.md", "date": "2026-12-15", "time": "10:00", "title": "A", "minutes": 30, "project": "project:orbit"},
             {"id": "2026-12-15-1100-b.app.md", "date": "2026-12-15", "time": "11:00", "title": "B", "minutes": 20, "project": ""},
             {"id": "2026-12-16-0900-c.app.md", "date": "2026-12-16", "time": "09:00", "title": "C", "minutes": 60, "project": "project:north"}]
    r = cs.compute(calls, tmp_path, "week", NOW.date(), NOW, names={"project:orbit": "Orbit Launch", "project:north": "Northwind Studio"})
    tue = next(b for b in r["bars"] if b["date"] == "2026-12-15")
    assert sorted((p["key"], p["minutes"]) for p in tue["parts"]) == [("", 20.0), ("project:orbit", 30.0)] and tue["minutes"] == 50.0
    assert [(x["key"], x["name"]) for x in r["legend"]] == [("project:north", "Northwind Studio"), ("project:orbit", "Orbit Launch"), ("", "")], "biggest first, the rest last"
    assert {c["id"]: c["project"] for c in r["calls"]}["2026-12-16-0900-c.app.md"] == "project:north"


def test_a_scope_keeps_one_project_or_the_projects_of_a_workspace(tmp_path, support):
    for n in ("2026-12-15-1000-orbit-launch.app.md", "2026-12-16-0900-northwind-studio.app.md"):
        _call(tmp_path, n)
    calls = [{"id": "2026-12-15-1000-orbit-launch.app.md", "date": "2026-12-15", "time": "10:00", "title": "Orbit Launch sync", "minutes": 30},
             {"id": "2026-12-16-0900-northwind-studio.app.md", "date": "2026-12-16", "time": "09:00", "title": "Northwind Studio review", "minutes": 60}]
    for scope, want in (("p:orbit", ["Orbit Launch sync"]), ("w:Client B", ["Northwind Studio review"]), ("", ["Orbit Launch sync", "Northwind Studio review"])):
        rows, keep, names = cs.with_projects(calls, "", scope)
        out = cs.compute(rows, tmp_path, "week", NOW.date(), NOW, scope=keep, names=names)
        assert sorted(c["title"] for c in out["calls"]) == sorted(want), scope
    sc = cs.scopes_of()
    assert [p["name"] for p in sc["projects"]] == ["Northwind Studio", "Orbit Launch"] and "Client A" in sc["workspaces"]


# ---------------------------------------------------------------- the page of a series

def _series_project(tmp_path, support):
    root = tmp_path / "Weekly"
    live = root / "live"
    live.mkdir(parents=True)
    names = ["2026-12-03-1000-weekly-sync.app.md", "2026-12-10-1000-weekly-sync.app.md", "2026-12-17-1000-weekly-sync.app.md",
             "2026-12-12-1000-kickoff.app.md"]
    for n in names:
        folder = live / n[:-7]
        folder.mkdir()
        (folder / n).write_text("# Live transcript: %s\n- Start: %s 10:00:00\n" % ("Kickoff" if "kickoff" in n else "Weekly sync", n[:10]), encoding="utf-8")
    return root, live


def test_the_page_of_a_series_has_what_is_left_what_changed_and_the_past_calls(tmp_path, support):
    root, live = _series_project(tmp_path, support)
    first = live / "2026-12-03-1000-weekly-sync" / "2026-12-03-1000-weekly-sync.app.md"
    second = live / "2026-12-10-1000-weekly-sync" / "2026-12-10-1000-weekly-sync.app.md"
    commitments.append(live / "2026-12-03-1000-weekly-sync", [
        {"op": "add", "id": "p1", "text": "Mike sends the budget", "owner": "Mike", "project": "weekly", "call": str(first), "created": "2026-12-03T10:50:00"},
        {"op": "add", "id": "p2", "text": "Draft the plan", "owner": "me", "project": "weekly", "call": str(first), "created": "2026-12-03T10:51:00"},
        {"op": "add", "id": "p3", "text": "Book the room", "owner": "me", "project": "weekly", "call": str(first), "created": "2026-12-03T10:52:00"}])
    commitments.append(live / "2026-12-03-1000-weekly-sync", [      # a tick goes to the register that holds the item
        {"op": "done", "id": "p3", "at": "2026-12-11T09:00:00", "source": "manual", "call": str(second)}])
    got = S.page(root, "2026-12-17-1000-weekly-sync.app.md")
    assert got["ok"] and got["name"] == "Weekly sync" and got["project"] == "Weekly"
    assert [c["date"] for c in got["calls"]] == ["2026-12-17", "2026-12-10", "2026-12-03"], "the series, newest first; the kickoff is not in it"
    assert [(x["text"], x["who"]) for x in got["left"]] == [("Draft the plan", "me"), ("Mike sends the budget", "Mike")], "the PM's own first"
    plan = got["left"][0]
    assert plan["since"] == "2026-12-03" and plan["n"] == 3, "open for the three calls since it was made"
    assert [(x["text"], x["kind"]) for x in got["changed"]] == [("Book the room", "closed")], "closed after the call before the last"
    assert got["titles"] == ["weeklysync"] and got["force"] == []


def test_the_decisions_in_force_come_from_the_projects_snapshot(tmp_path, support):
    root, live = _series_project(tmp_path, support)
    (root / "pacenote").mkdir()
    (root / "pacenote" / "decisions.md").write_text("# Decisions\n- 2026-12-01 | Ship in May | Emily | Plan\n- junk\n", encoding="utf-8")
    got = S.page(root, "2026-12-17-1000-weekly-sync.app.md")
    assert got["force"] == [{"title": "Ship in May", "date": "2026-12-01"}]
    assert S.page(root, "2026-01-01-1000-nothing.app.md")["ok"] is False
