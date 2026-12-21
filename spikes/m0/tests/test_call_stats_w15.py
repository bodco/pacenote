"""W15 (parity E3): the Statistics screen's numbers (call_stats.py; StatsScreen.swift, CallStats, CallMetrics)."""
import datetime as dt
import json

from livetips_m0 import call_layout, call_stats as cs

NOW = dt.datetime(2026, 12, 17, 15, 0)  # a Thursday


def _call(root, name, lines, brief=False, sales=None, situation=None):
    live = root / "live" / name[:-3]
    live.mkdir(parents=True, exist_ok=True)
    md = live / name
    md.write_text("# Live transcript: x\n" + "\n".join(lines) + "\n", encoding="utf-8")
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if brief:
        put(call_layout.sidecar_of(md, ".brief.md"), "brief")
    if sales is not None:
        put(call_layout.sidecar_of(md, ".sales.json"), json.dumps(sales))
    if situation is not None:
        put(call_layout.sidecar(str(md), ".tips.jsonl"), json.dumps({"kind": "situation", **situation}) + "\n")
    return md


def test_the_week_runs_monday_to_sunday_and_compares_with_the_same_days_before():
    assert cs.period_range("week", NOW.date()) == (dt.date(2026, 12, 14), dt.date(2026, 12, 21))
    assert cs.period_range("lastweek", NOW.date()) == (dt.date(2026, 12, 7), dt.date(2026, 12, 14))
    assert cs.period_range("month", NOW.date()) == (dt.date(2026, 12, 1), dt.date(2027, 1, 1))
    assert cs.period_range("30", NOW.date())[0] == dt.date(2026, 11, 18)
    assert cs.period_range("custom", NOW.date(), dt.date(2026, 12, 10), dt.date(2026, 12, 3)) == (dt.date(2026, 12, 3), dt.date(2026, 12, 11))
    assert cs.back("month", dt.date(2026, 3, 1), dt.date(2026, 4, 1), False)(dt.date(2026, 3, 31)) == dt.date(2026, 2, 28)


def test_numbers_bars_and_how_the_calls_went(tmp_path):
    talk = ["[10:00:00] Me (en): " + "word " * 30, "[10:20:00] Mike (en): " + "word " * 90]
    _call(tmp_path, "2026-12-15-1000-weekly.app.md", talk, brief=True,
          situation={"decisions": ["Ship on Friday"], "asks": [{"what": "Budget?"}, {"what": "x", "type": "update"}]})
    _call(tmp_path, "2026-12-16-0900-sales.app.md", ["[09:00:00] Emily (en): hi"],
          sales={"method": "bant", "criteria": [{"state": "known"}, {"state": "open"}]}, situation={"decisions": []})
    _call(tmp_path, "2026-12-09-1000-old.app.md", ["[10:00:00] Me (en): hi"])
    calls = [{"id": "2026-12-15-1000-weekly.app.md", "date": "2026-12-15", "time": "10:00", "title": "Weekly", "minutes": 30},
             {"id": "2026-12-16-0900-sales.app.md", "date": "2026-12-16", "time": "09:00", "title": "Sales", "minutes": None},
             {"id": "2026-12-09-1000-old.app.md", "date": "2026-12-09", "time": "10:00", "title": "Old", "minutes": 45}]
    r = cs.compute(calls, tmp_path, "week", NOW.date(), NOW, me="Me")
    assert r["this"] == {"calls": 2, "minutes": 30.0, "prepared": 1}
    assert r["prev"] == {"calls": 1, "minutes": 45.0}, "the week before up to the same Thursday afternoon"
    assert [b["calls"] for b in r["bars"]] == [0, 1, 1, 0, 0, 0, 0] and len(r["bars"]) == 7
    assert r["busiest"]["date"] == "2026-12-15"
    q = r["quality"]
    assert q["talk_share"] == 0.25 and q["no_decision"] == 1 and q["unanswered"] == 1
    assert q["per_call_prepared"] == 1.0 and q["per_call_unprepared"] == 0.0
    assert r["short"]["longest"] == {"title": "Weekly", "minutes": 30.0}
    assert r["short"]["sales"] == 1 and r["short"]["sales_known"] == {"method": "BANT", "known": 1, "total": 2}
    only = cs.compute(calls, tmp_path, "week", NOW.date(), NOW, sales_only=True)
    assert [c["id"] for c in only["calls"]] == ["2026-12-16-0900-sales.app.md"]
    one = cs.compute(calls, tmp_path, "week", NOW.date(), NOW, day=dt.date(2026, 12, 15))
    assert one["period"]["kind"] == "day" and one["this"]["calls"] == 1 and one["busiest"] is None


def test_the_month_spend_comes_from_the_engines_ledger(tmp_path):
    led = tmp_path / "spend-ledger.jsonl"
    led.write_text(json.dumps({"2026-12": 3.456, "2026-11": 9}), encoding="utf-8")
    r = cs.compute([], tmp_path, "week", NOW.date(), NOW, ledger=str(led), cap=100)
    assert r["ai"] == {"spent": 3.46, "cap": 100} and r["this"]["calls"] == 0 and r["short"]["average"] is None
    assert cs.month_spend(str(tmp_path / "none"), NOW.date()) == 0.0
