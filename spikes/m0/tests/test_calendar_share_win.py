"""Windows parity G5: the team calendar's rules and sync in the core (livetips_m0.calendar_share), the Mac's
TeamCalendar.swift and TeamCalendarSync.swift. Fake HTTP only: nothing reaches a server."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import calendar_share as CSH  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
SESSION = {"refresh_token": "r1", "email": "Mike@Example.com"}
ME = {"user": {"id": "u-me", "email": "mike@example.com"}, "organizations": [
    {"id": "ORG-A", "name": "Northwind", "kind": "team", "visible_to": ["team_lead"]},
    {"id": "org-p", "name": "Mine", "kind": "personal", "visible_to": ["team_lead"]}]}
CAL = "g:mike@example.com|primary"


# PB-384: the server's event_key pattern, as pacenote-server's openapi.yaml states it (pwa.py EVENT_KEY, migrations 0053, 0064)
SERVER_EVENT_KEY = re.compile(r"^[0-9a-f]{64}$")
# PB-384: one test vector shared with the Mac's CoreChecks (phoneCalendarPB384): a Mac and a PC of one account make one key
VECTOR = ("user-mike-1", "uid-a", dt.datetime(2027, 1, 15, 8, 0, tzinfo=UTC),
          "f1c7b4032cfd4bcbaffea7cb96ed30058f1025c39c1f6a1f5d9f3a2483b21241")


# PB-384: the fields of the server's EventIn (pwa.py, extra fields forbidden); the first two are required
SERVER_EVENT_FIELDS = {"event_key", "title", "starts_at", "ends_at", "attendee_count", "link", "project_id"}


def bad_event_key(path, body):
    """The fake server refuses what the real one refuses (422): a key off the pattern in the set or in a sheet path,
    a field EventIn does not have or a missing one, or one event_key twice in the set."""
    if not path.startswith("/v1/me/events"):
        return False
    if path != "/v1/me/events":
        return not SERVER_EVENT_KEY.match(path.split("/")[4])
    evs = (body or {}).get("events", [])
    keys = [e.get("event_key") for e in evs]
    return (not all(isinstance(k, str) and SERVER_EVENT_KEY.match(k) for k in keys) or len(set(keys)) != len(keys)
            or not all(set(e) <= SERVER_EVENT_FIELDS and {"event_key", "title", "starts_at", "ends_at"} <= set(e) for e in evs))


class Fake:
    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        b = json.loads(body) if body else None
        self.seen.append((method, path, b))
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        for pre, ans in self.routes.items():
            # a route is its path (with a query) or, ending in "/", everything under it: "/v1/me" is not "/v1/me/events"
            if path.startswith(pre) and (pre.endswith("/") or path[len(pre):len(pre) + 1] in ("", "?")) \
                    and (len(ans) == 2 or ans[2] == method):
                if ans[0] < 300 and bad_event_key(path, b):
                    return 422, json.dumps({"detail": "event_key"}).encode(), {}
                return ans[0], json.dumps(ans[1]).encode(), {}
        return 404, b"{}", {}


def run(req, routes, tmp, now=NOW):
    f = Fake(routes)
    out = SS.run_step(dict(req, session=SESSION), "https://api.example.test", "test",
                      lambda a, r: CSH.step(a, r, now, tmp / "calendar-share.json"), http=f)
    return out, f


def row(title="Pricing", start="2026-12-21T13:00:00Z", cal="primary", link="https://zoom.us/j/123?pwd=secret#x", people=2):
    return {"account": "mike@example.com", "calendar": cal, "title": title, "start": start, "end": "2026-12-21T14:00:00Z",
            "link": link, "people": [{"name": "Emily", "email": "emily@example.com"}] * people, "id": "e1", "uid": "u1"}


def test_the_switch_is_on_and_nothing_is_ticked_until_the_person_ticks_per_account(tmp_path):
    st = {}
    assert CSH.enabled(st, "mike@example.com") and not CSH.enabled(st, "")
    assert CSH.ticked(st, "mike@example.com") == []
    CSH.set_team(st, "Mike@example.com", on=False, ticks=[CAL])
    assert not CSH.enabled(st, "mike@example.com") and CSH.enabled(st, "emily@example.com")
    assert CSH.ticked(st, "mike@example.com") == [CAL] and CSH.ticked(st, "emily@example.com") == []
    CSH.set_team(st, "mike@example.com", on=True, notice=True)
    assert CSH.enabled(st, "mike@example.com") and CSH.notice_seen(st, "MIKE@example.com")


def test_only_five_fields_leave_the_pc_and_the_link_loses_its_query():
    e = CSH.source(row())
    out = CSH.event(e)
    assert set(out) == set(CSH.FIELDS)
    assert out == {"title": "Pricing", "start": "2026-12-21T13:00:00Z", "end": "2026-12-21T14:00:00Z", "attendees": 2,
                   "link": "https://zoom.us/j/123"}
    assert CSH.sent_link("https://evil.example/zoom.us") is None and CSH.sent_link("http://meet.google.com/abc") is None
    assert CSH.sent_link("https://us02web.zoom.us:8443/j/1") == "https://us02web.zoom.us/j/1"
    assert "emily" not in json.dumps(CSH.body([e], "org-a"))


def test_nothing_is_requested_while_nothing_is_shared_and_the_server_holds_nothing(tmp_path):
    out, f = run({"op": "sync", "events": [row()]}, {"/v1/me": (200, ME)}, tmp_path)
    assert out == {"ok": True, "did": "none"} and f.seen == []


def test_a_ticked_calendar_goes_once_and_again_only_after_six_hours(tmp_path):
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    routes = {"/v1/me": (200, ME), "/v1/calendar/shared": (200, {})}
    out, f = run({"op": "sync", "events": [row(), row("Other", cal="work")]}, routes, tmp_path)
    assert out["did"] == "sent"
    put = [b for m, p, b in f.seen if m == "PUT"]
    assert put == [{"org_id": "org-a", "events": [CSH.event(CSH.source(row()))]}]
    out, f = run({"op": "sync", "events": [row()]}, routes, tmp_path, now=NOW + dt.timedelta(hours=1))
    assert out["did"] == "none" and not [s for s in f.seen if s[0] == "PUT"]
    out, f = run({"op": "sync", "events": [row()]}, routes, tmp_path, now=NOW + dt.timedelta(hours=7))
    assert out["did"] == "sent"


def test_switching_off_sends_the_empty_set_once_then_nothing(tmp_path):
    routes = {"/v1/me": (200, ME), "/v1/calendar/shared": (200, {})}
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    run({"op": "sync", "events": [row()]}, routes, tmp_path)
    run({"op": "set", "on": False}, {}, tmp_path)
    out, f = run({"op": "sync", "events": [row()]}, routes, tmp_path)
    assert out["did"] == "emptied" and [b for m, p, b in f.seen if m == "PUT"] == [{"org_id": "org-a", "events": []}]
    out, f = run({"op": "sync", "events": [row()]}, routes, tmp_path)
    assert out["did"] == "none" and f.seen == []


def test_a_server_without_the_endpoint_holds_six_hours_and_two_factor_holds_nothing(tmp_path):
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    out, f = run({"op": "sync", "events": [row()]}, {"/v1/me": (200, ME), "/v1/calendar/shared": (404, {})}, tmp_path)
    assert out["did"] == "server 404"
    out, f = run({"op": "sync", "events": [row()]}, {"/v1/me": (200, ME)}, tmp_path, now=NOW + dt.timedelta(hours=1))
    assert out["did"] == "held" and not [s for s in f.seen if s[0] == "PUT"]
    assert CSH.hold_after(403, {"type": "x/two_factor_enrollment_required"}, "m", "h", 0) is None
    assert CSH.hold_after(422, {}, "M", "h", 0) == {"account": "m", "hash": "h", "until": 3600}
    assert CSH.hold_after(503, {}, "m", "h", 0) is None


def test_the_old_organization_is_cleared_before_the_new_one_gets_the_set(tmp_path):
    routes = {"/v1/me": (200, ME), "/v1/calendar/shared": (200, {})}
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    run({"op": "sync", "events": [row()]}, routes, tmp_path)
    me2 = {"user": ME["user"], "organizations": [{"id": "org-b", "kind": "team", "visible_to_manager": True}]}
    out, f = run({"op": "sync", "events": [row()]}, {"/v1/me": (200, me2), "/v1/calendar/shared": (200, {})}, tmp_path)
    assert out["did"] == "cleared,sent"
    puts = [b["org_id"] + ":" + str(len(b["events"])) for m, p, b in f.seen if m == "PUT"]
    assert puts == ["org-a:0", "org-b:1"]


def test_lead_org_is_the_one_team_org_where_someone_sees_my_calls():
    assert CSH.lead_org(ME) == "org-a"
    two = {"organizations": ME["organizations"] + [{"id": "org-c", "kind": "team", "visible_to": ["c_level"]}]}
    assert CSH.lead_org(two) is None and CSH.lead_org({}) is None


def test_sign_out_empties_what_the_server_holds(tmp_path):
    routes = {"/v1/me": (200, ME), "/v1/calendar/shared": (200, {})}
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    run({"op": "sync", "events": [row()]}, routes, tmp_path)
    out, f = run({"op": "signout"}, routes, tmp_path)
    assert out["did"] == "emptied"


def test_the_leads_home_has_the_teams_calls_and_shared_events_without_their_own(tmp_path):
    lead = {"user": {"id": "u-me"}, "organizations": [{"id": "org-a", "name": "N", "kind": "team", "leads_teams": ["t"]}]}
    cal = {"items": [
        {"owner_id": "u-1", "owner_name": "Emily", "title": "Review", "start": "2026-12-21T15:00:00Z", "end": "2026-12-21T16:00:00Z",
         "attendees": 3, "link": "https://meet.google.com/abc-defg-hij"},
        {"owner_id": "U-ME", "owner_name": "Mike", "title": "Mine", "start": "2026-12-21T15:00:00Z", "end": "2026-12-21T16:00:00Z"},
        {"owner_id": "u-1", "title": "Over", "start": "2026-12-21T09:00:00Z", "end": "2026-12-21T10:00:00Z"},
        {"owner_id": "u-2", "title": "Bad link", "start": "2026-12-21T17:00:00Z", "end": "2026-12-21T18:00:00Z", "link": "https://evil.example"}]}
    calls = {"items": [{"id": "c1", "owner_id": "u-1", "owner_name": "Emily", "title": "Pricing", "started_at": "2026-12-20T10:00:00Z"},
                       {"id": "c2", "owner_id": "u-me", "title": "Mine"}]}
    out, f = run({"op": "home"}, {"/v1/me": (200, lead), "/v1/team/calendar": (200, cal), "/v1/calls": (200, calls)}, tmp_path)
    assert out["lead"] and [c["id"] for c in out["calls"]] == ["c1"] and out["calls"][0]["org_id"] == "org-a"
    assert [r["title"] for r in out["shared"]] == ["Review", "Bad link"]
    assert out["shared"][1]["link"] is None and not out["failed"]
    q = [p for m, p, b in f.seen if p.startswith("/v1/team/calendar")][0]
    assert q == "/v1/team/calendar?org_id=org-a&from=2026-12-21T09%3A00%3A00Z&to=2026-12-23T00%3A00%3A00Z"
    out, _ = run({"op": "home"}, {"/v1/me": (200, lead), "/v1/calls": (200, calls)}, tmp_path)
    assert not out["failed"]                                        # an older server without the team calendar: no error
    out, _ = run({"op": "home"}, {"/v1/me": (200, lead), "/v1/team/calendar": (500, {}), "/v1/calls": (200, calls)}, tmp_path)
    assert out["failed"]


def test_settings_list_the_google_calendars_with_their_keys(tmp_path):
    run({"op": "set", "ticked": [CAL]}, {}, tmp_path)
    out, f = run({"op": "settings", "calendars": [{"account": "mike@example.com", "id": "primary", "name": "Mike"},
                                                  {"account": "mike@example.com", "id": "work", "name": "Work"}]}, {}, tmp_path)
    assert [(c["key"], c["team"]) for c in out["calendars"]] == [(CAL, True), ("g:mike@example.com|work", False)]
    assert out["team"] == {"on": True, "ticked": [CAL], "notice_seen": False} and f.seen == []
    out, f = run({"op": "settings", "check_lead": True}, {"/v1/me": (200, ME)}, tmp_path)
    assert out["lead_org"] is True


# ---------------------------------------------------------------- H20: the phone calendar

ME_P = {"user": {"id": "u-me", "email": "mike@example.com"}, "default_org_id": "org-p",
        "organizations": [{"id": "org-p", "kind": "personal", "name": "Mike"}]}
PROJECT = {"name": "Northwind", "slug": "northwind", "serverSync": True}


def phone_routes(extra=None):
    r = {"/v1/me": (200, ME_P), "/v1/projects": (201, {"id": "srv-p1"}), "/v1/me/events/": (200, {}), "/v1/me/events": (200, {})}
    r.update(extra or {})
    return r


def sheet_file(root, title="Pricing", day="2026-12-21"):
    work = root / "live" / ".work"
    work.mkdir(parents=True, exist_ok=True)
    p = work / f"prep-{day}-1300-{title.lower()}.sheet.json"
    p.write_text(json.dumps({"blocks": [{"id": "agenda", "kind": "agenda", "items": ["Price"]}]}), encoding="utf-8")
    return p


def test_the_phone_is_off_until_turned_on_and_its_ticks_are_apart(tmp_path):
    st = {}
    assert not CSH.phone_enabled(st, "mike@example.com")
    CSH.set_phone(st, "mike@example.com", on=True, ticks=[CAL])
    assert CSH.phone_enabled(st, "MIKE@example.com") and CSH.phone_ticked(st, "mike@example.com") == [CAL]
    assert CSH.ticked(st, "mike@example.com") == [] and not CSH.phone_enabled(st, "emily@example.com")
    out, f = run({"op": "sync", "events": [row()]}, phone_routes(), tmp_path)
    assert "phone" not in out and f.seen == []                    # off: nothing read, nothing sent


def test_the_event_key_is_opaque_and_stable_per_occurrence():
    s = dt.datetime(2026, 12, 21, 13, tzinfo=UTC)
    k = CSH.event_key("u-me", "u1", s)
    assert k == CSH.event_key("u-me", "u1", s) and "u1" not in k
    assert k != CSH.event_key("u-me", "u1", s + dt.timedelta(days=7)) and k != CSH.event_key("u-2", "u1", s)


def test_the_event_key_is_the_whole_sha256_the_server_takes_and_the_mac_makes():
    # PB-384: the server takes only 64 lowercase hex characters (a 32 character key got 422 for every set)
    user, src, start, want = VECTOR
    k = CSH.event_key(user, src, start)
    assert SERVER_EVENT_KEY.match(k) and len(k) == 64
    assert k == want                                              # the same vector as the Mac's CoreChecks
    assert CSH.event_key(user, src, start.astimezone(dt.timezone(dt.timedelta(hours=2)))) == want   # any time zone


def test_the_paths_are_the_servers_and_a_set_held_after_a_refusal_goes_again(tmp_path):
    # PB-384: the Mac and the PC upload to /v1/me/events (the phone reads /v1/m/...); a set refused (422) while the key
    # was short is held by its hash only, so the set with the right key goes at once
    assert CSH.EVENTS_PATH == "/v1/me/events" and CSH.sheet_path("k") == "/v1/me/events/k/sheet"
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    p = tmp_path / "calendar-share.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    CSH.phone_state(st, "mike@example.com")["hold"] = CSH.hold_after(422, {}, "mike@example.com", "old-short-key-set",
                                                                      NOW.timestamp())
    p.write_text(json.dumps(st), encoding="utf-8", newline="")
    out, f = run({"op": "sync", "events": [row()]}, phone_routes(), tmp_path)
    assert out["phone"] == "events sent" and [x[1] for x in f.seen if x[0] == "PUT"] == ["/v1/me/events"]


def test_the_fake_server_refuses_a_short_key_like_the_real_one():
    assert bad_event_key("/v1/me/events", {"events": [{"event_key": "ab" * 16}]})
    assert bad_event_key("/v1/me/events/" + "ab" * 16 + "/sheet", None)
    good = {"event_key": VECTOR[3], "title": "Pricing", "starts_at": "2027-01-15T08:00:00Z", "ends_at": "2027-01-15T09:00:00Z"}
    assert not bad_event_key("/v1/me/events", {"events": [good]})
    assert bad_event_key("/v1/me/events", {"events": [dict(good, start="x")]})                 # a field EventIn forbids
    assert bad_event_key("/v1/me/events", {"events": [good, good]})                            # one key twice


def test_an_uploaded_event_has_the_servers_field_names():
    # PB-384: the server's EventIn takes starts_at, ends_at and attendee_count (extra fields are refused)
    e = CSH.phone_event(dict(row(), start=dt.datetime(2026, 12, 21, 13, tzinfo=UTC), end=dt.datetime(2026, 12, 21, 14, tzinfo=UTC),
                             attendees=2, project_id="srv-p1"), "u-me")
    assert set(e) == set(CSH.PHONE_FIELDS) == SERVER_EVENT_FIELDS
    assert e["starts_at"] == "2026-12-21T13:00:00Z" and e["ends_at"] == "2026-12-21T14:00:00Z" and e["attendee_count"] == 2
    two = [dict(row(), start=dt.datetime(2026, 12, 21, 13, tzinfo=UTC), end=dt.datetime(2026, 12, 21, 14, tzinfo=UTC), attendees=2,
                calendar=c) for c in ("primary", "team")]
    assert len(CSH.phone_body(two, "u-me")["events"]) == 1          # one event in two calendars: one key, sent once


def test_ticked_events_go_with_the_project_and_the_upcoming_sheet(tmp_path):
    root = tmp_path / "northwind"
    sheet_file(root)
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    out, f = run({"op": "sync", "events": [row(), row("Far", start="2026-12-28T13:00:00Z")], "project": dict(PROJECT, root=str(root))},
                 phone_routes(), tmp_path)
    assert out["phone"] == "events sent,sheet sent"
    puts = [(p, b) for m, p, b in f.seen if m == "PUT"]
    (p1, events), (p2, sheet) = puts
    k = CSH.event_key("u-me", "u1", dt.datetime(2026, 12, 21, 13, tzinfo=UTC))
    assert p1 == "/v1/me/events" and [e["title"] for e in events["events"]] == ["Pricing"]        # Far is past 7 days (PB-453)
    assert set(events["events"][0]) == set(CSH.PHONE_FIELDS) and events["events"][0]["project_id"] == "srv-p1"
    assert events["events"][0]["event_key"] == k and events["events"][0]["link"] == "https://zoom.us/j/123"
    assert p2 == f"/v1/me/events/{k}/sheet" and "sheet" in sheet
    out, f = run({"op": "sync", "events": [row()], "project": dict(PROJECT, root=str(root))}, phone_routes(), tmp_path)
    assert out["phone"] == "none" and not [s for s in f.seen if s[0] == "PUT"]


def test_a_private_or_unsynced_project_sends_the_event_without_project_or_sheet(tmp_path):
    root = tmp_path / "northwind"
    sheet_file(root)
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    for p in (dict(PROJECT, privateByDefault=True), dict(PROJECT, serverSync=False)):
        (tmp_path / "calendar-share.json").unlink()
        run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
        out, f = run({"op": "sync", "events": [row()], "project": dict(p, root=str(root))}, phone_routes(), tmp_path)
        assert out["phone"] == "events sent"
        ev = [b for m, path, b in f.seen if m == "PUT"][0]["events"][0]
        assert "project_id" not in ev and not [s for s in f.seen if s[1] == "/v1/projects"]


def test_turning_the_phone_off_deletes_the_sheet_and_empties_the_set(tmp_path):
    root = tmp_path / "northwind"
    sheet_file(root)
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    run({"op": "sync", "events": [row()], "project": dict(PROJECT, root=str(root))}, phone_routes(), tmp_path)
    run({"op": "set", "phone": {"on": False}}, {}, tmp_path)
    out, f = run({"op": "sync", "events": [row()], "project": dict(PROJECT, root=str(root))}, phone_routes(), tmp_path)
    assert out["phone"] == "sheet dropped,events emptied"
    assert [(m, b) for m, p, b in f.seen if m in ("PUT", "DELETE")] == [("DELETE", None), ("PUT", {"events": []})]
    out, f = run({"op": "sync", "events": [row()]}, phone_routes(), tmp_path)
    assert "phone" not in out and f.seen == []


def test_a_server_without_the_phone_routes_is_held(tmp_path):
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    out, _ = run({"op": "sync", "events": [row()], "project": PROJECT}, {"/v1/me": (200, ME_P), "/v1/projects": (201, {"id": "p"})}, tmp_path)
    assert out["phone"] == "events 404"
    out, f = run({"op": "sync", "events": [row()], "project": PROJECT}, {"/v1/me": (200, ME_P)}, tmp_path, now=NOW + dt.timedelta(hours=1))
    assert out["phone"] == "none" and not [s for s in f.seen if s[0] == "PUT"]


def test_sign_out_revokes_the_sheets_and_empties_the_set_and_keeps_the_switch(tmp_path):
    root = tmp_path / "northwind"
    sheet_file(root)
    run({"op": "set", "phone": {"on": True, "ticked": [CAL]}}, {}, tmp_path)
    run({"op": "sync", "events": [row()], "project": dict(PROJECT, root=str(root))}, phone_routes(), tmp_path)
    out, f = run({"op": "signout"}, phone_routes(), tmp_path)
    assert out["phone"] == "sheet dropped,events emptied"
    st = json.loads((tmp_path / "calendar-share.json").read_text(encoding="utf-8"))
    assert CSH.phone_enabled(st, "mike@example.com")
