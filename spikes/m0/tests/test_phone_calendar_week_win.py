"""PB-453 (parity H20, gap M17): the phone calendar's window on Windows is the Mac's PB-384: 3 hours back to 7 days
ahead, at most 300 events, the nearest first, from a 7-day calendar read; the team's set keeps 36 hours. Fake HTTP
only."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import calendar_share as CSH  # noqa: E402
from livetips_m0 import gcal as G  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
CAL = "g:mike@example.com|primary"
START = dt.datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


def row(title="Pricing", start=START, uid="uid-pricing", cal="primary"):
    return {"account": "mike@example.com", "calendar": cal, "title": title, "id": "gid-" + uid, "uid": uid,
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": (start + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "link": "https://meet.google.com/abc-defg-hij?authuser=mike@example.com", "people": []}



def rows_ahead(n, step_h=1, title="Call"):
    return [row(f"{title} {i}", start=NOW + dt.timedelta(hours=1 + i * step_h), uid=f"u{i:04d}") for i in range(n)]


def test_the_phone_calendar_goes_seven_days_ahead_and_three_hours_back():
    src = [CSH.source(r) for r in [row("Back", start=NOW - dt.timedelta(hours=2), uid="b"),
                                   row("Too old", start=NOW - dt.timedelta(hours=4), uid="o"),
                                   row("Day 6", start=NOW + dt.timedelta(days=6, hours=23), uid="d6"),
                                   row("Day 8", start=NOW + dt.timedelta(days=7, hours=1), uid="d8")]]
    got = [e["title"] for e in CSH.phone_select(src, True, [CAL], NOW)]
    assert got == ["Back", "Day 6"]


def test_at_most_300_events_go_the_nearest_first():
    src = [CSH.source(r) for r in rows_ahead(320, step_h=0.5)]
    src.reverse()                                                  # the order of the read does not decide
    got = CSH.phone_select(src, True, [CAL], NOW)
    assert len(got) == CSH.PHONE_MAX == 300
    assert max(e["start"] for e in got) < min(e["start"] for e in src if e not in got)
    assert [e["uid"] for e in got] == [e["uid"] for e in src if e in got]   # the order of the rest is kept
    body = CSH.phone_body(got, "u-me")["events"]
    assert len(body) == 300


def test_a_sheet_left_out_by_the_cap_is_taken_back():
    src = [CSH.source(r) for r in rows_ahead(301, step_h=0.5)]
    for e in src:
        e["project_id"] = "srv-p1"
    far = src[-1]
    k = CSH.event_key("u-me", far["uid"], far["start"])
    assert CSH.fate(k, src, "u-me", True, [CAL], NOW) == "drop"
    near = CSH.event_key("u-me", src[0]["uid"], src[0]["start"])
    assert CSH.fate(near, src, "u-me", True, [CAL], NOW) == "keep"


def test_the_team_calendar_keeps_its_36_hours_from_the_wider_read():
    src = [CSH.source(r) for r in [row("Soon", start=NOW + dt.timedelta(hours=5), uid="s"),
                                   row("Day 3", start=NOW + dt.timedelta(days=3), uid="d3")]]
    assert [e["title"] for e in CSH.select(src, True, [CAL], NOW)] == ["Soon"]
    assert CSH.READ_AHEAD_H == 168


def test_the_calendar_read_asks_seven_days_only_when_told_and_reads_every_page():
    seen = []

    def get(url, token):
        seen.append(url)
        if "calendarList" in url:
            return {"items": [{"id": "primary", "summary": "Mike", "primary": True}]}
        return {"items": [], "nextPageToken": "p2"} if "pageToken" not in url else {"items": []}
    post = lambda url, form: {"access_token": "t"}  # noqa: E731
    acc = {"email": "mike@example.com", "refresh_token": "r", "scopes": G.CALENDAR, "calendars": {}}
    G.read_all({"now": "2026-12-21T12:00:00Z", "accounts": [acc], "client": {"client_id": "c"}}, get=get, post=post)
    assert "2026-12-23T00%3A00%3A00Z" in seen[1] and len(seen) == 2        # Up next: 36 hours, one page
    seen.clear()
    out = G.read_all({"now": "2026-12-21T12:00:00Z", "accounts": [acc], "client": {"client_id": "c"}, "ahead_h": 168},
                     get=get, post=post)
    assert "2026-12-28T12%3A00%3A00Z" in seen[1] and "pageToken=p2" in seen[2] and out["accounts"][0]["status"] == "ok"
    assert G.ahead_of({"ahead_h": 9999}) == dt.timedelta(hours=168) and G.ahead_of({}) == G.AHEAD
