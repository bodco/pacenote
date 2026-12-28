"""Outlook calendar for the Windows client (PB-456, parity D7): Microsoft Graph with Calendars.Read and offline_access
only, the event rules by fixtures (time zones, all-day, cancelled, declined, private, recurring, Teams links), the
same row shape as Google's, one combined read with gcal, rotated refresh tokens and a whole loopback sign-in with
Microsoft faked. Nothing reaches Microsoft."""
import json
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from livetips_m0 import calendar_share as CSH
from livetips_m0 import gcal as G
from livetips_m0 import mscal as M

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
ME = "mike@example.com"


def graph_time(dt):
    """Graph's dateTimeTimeZone with Prefer outlook.timezone="UTC": no offset, seven fractional digits."""
    return {"dateTime": dt.strftime("%Y-%m-%dT%H:%M:%S") + ".0000000", "timeZone": "UTC"}


def ev(i, start, minutes=30, **kw):
    o = {"id": f"AAMk{i}/x+y=", "iCalUId": f"040000008200E000{i}", "subject": f"Call {i}",
         "start": graph_time(start), "end": graph_time(start + timedelta(minutes=minutes)),
         "isAllDay": False, "isCancelled": False, "type": "singleInstance", "sensitivity": "normal",
         "responseStatus": {"response": "accepted"},
         "organizer": {"emailAddress": {"name": "Emily", "address": "Emily@Example.com"}},
         "attendees": [{"type": "required", "emailAddress": {"name": "Mike", "address": "Mike@Example.com"}}]}
    o.update(kw)
    return o


def test_the_sign_in_asks_for_calendars_read_and_offline_access_only():
    assert M.SCOPES == ["https://graph.microsoft.com/Calendars.Read", "offline_access"]
    url = M.auth_url("cid", "http://127.0.0.1:5000", "st", "ch", hint=ME)
    assert url.startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["scope"][0].split() == M.SCOPES
    assert q["code_challenge_method"] == ["S256"] and q["response_type"] == ["code"]
    assert q["prompt"] == ["select_account"] and q["login_hint"] == [ME]
    assert "client_secret" not in url


def test_graph_times_with_seven_digits_and_zones():
    assert M.parse_time({"dateTime": "2026-12-18T10:00:00.0000000", "timeZone": "UTC"}) == NOW
    assert M.parse_time({"dateTime": "2026-12-18T11:00:00", "timeZone": "Europe/Paris"}) == NOW
    assert M.parse_time({"dateTime": "2026-12-18T10:00:00Z", "timeZone": "UTC"}) == NOW
    assert M.parse_time({"dateTime": "2026-12-18T05:00:00-05:00"}) == NOW
    # a Windows zone name Graph gives without the Prefer header: refused, never read as UTC by mistake
    assert M.parse_time({"dateTime": "2026-12-18T10:00:00", "timeZone": "Pacific Standard Time"}) is None
    assert M.parse_time({"dateTime": "bad"}) is None and M.parse_time(None) is None


def test_an_event_has_the_shape_of_a_google_row():
    start = NOW + timedelta(hours=1)
    teams = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0?context=x"
    row = M.parse_event(ev("A", start, onlineMeeting={"joinUrl": teams}), ME, "cal-1")
    g = G.parse_event({"id": "a", "summary": "x", "start": {"dateTime": "2026-12-18T11:00:00Z"},
                       "end": {"dateTime": "2026-12-18T11:30:00Z"}}, ME, "primary")
    assert set(row) == set(g) | {"provider"}
    assert row["provider"] == "microsoft" and row["account"] == ME and row["calendar"] == "cal-1"
    assert row["title"] == "Call A" and row["start"] == "2026-12-18T11:00:00Z" and row["end"] == "2026-12-18T11:30:00Z"
    assert row["link"] == teams and row["meet"] is None and row["recurring"] is False
    assert row["uid"] == "040000008200E000A" and row["key"] == f"040000008200e000a@{int(start.timestamp())}"
    # me is left out by address (Graph has no self flag); the organizer counts as another person
    assert row["people"] == [{"name": "Emily", "email": "emily@example.com"}]


def test_skipped_events_as_on_google():
    start = NOW + timedelta(hours=1)
    assert M.parse_event(ev("D", start, isAllDay=True), ME, "c") is None
    assert M.parse_event(ev("C", start, isCancelled=True), ME, "c") is None
    assert M.parse_event(ev("N", start, responseStatus={"response": "declined"}), ME, "c") is None
    bad = ev("Z", start)
    bad["start"] = {"dateTime": "x", "timeZone": "UTC"}
    assert M.parse_event(bad, ME, "c") is None
    assert M.parse_event({"subject": "no id"}, ME, "c") is None


def test_private_recurring_and_other_links():
    start = NOW + timedelta(hours=2)
    # private: shown as Google shows a private event of my own calendar (no rule of its own)
    p = M.parse_event(ev("P", start, sensitivity="private"), ME, "c")
    assert p and p["title"] == "Call P"
    for kind in ("occurrence", "exception"):
        assert M.parse_event(ev("R", start, type=kind, seriesMasterId="m"), ME, "c")["recurring"] is True
    old = M.parse_event(ev("O", start, onlineMeetingUrl="https://teams.live.com/meet/123"), ME, "c")
    assert old["link"] == "https://teams.live.com/meet/123"
    zoom = M.parse_event(ev("Q", start, location={"locationUri": "https://us02web.zoom.us/j/1"}), ME, "c")
    assert zoom["link"] == "https://us02web.zoom.us/j/1"
    meet = M.parse_event(ev("M", start, onlineMeeting={"joinUrl": "https://meet.google.com/abc-defg-hij"}), ME, "c")
    assert meet["meet"] == "abc-defg-hij"
    assert M.parse_event(ev("X", start, onlineMeeting={"joinUrl": "javascript:alert(1)"}), ME, "c")["link"] is None
    # an id with path characters never reaches the event key (the shell refuses one with / or \)
    noical = ev("I", start)
    noical.pop("iCalUId")
    k = M.parse_event(noical, ME, "c")["key"]
    assert "/" not in k and "\\" not in k


class FakeGraph:
    def __init__(self, calendars, events, token_error=None, cal_status=None):
        self.calendars, self.events, self.token_error, self.cal_status = calendars, events, token_error, cal_status
        self.posts, self.gets = [], []

    def post(self, url, form):
        self.posts.append((url, form))
        if self.token_error:
            raise G.GoogleError(400, self.token_error)
        return {"access_token": "at", "refresh_token": "rt-new", "scope": "https://graph.microsoft.com/Calendars.Read"}

    def get(self, url, token, headers=None):
        self.gets.append((url, headers or {}))
        assert token == "at"
        if self.cal_status:
            raise G.GoogleError(self.cal_status, "")
        if "/calendarView" in url:
            cid = urllib.parse.unquote(url.split("/me/calendars/")[1].split("/calendarView")[0])
            return {"value": self.events.get(cid, [])}
        return {"value": self.calendars}


CALS = [{"id": "def/1", "name": "Calendar", "isDefaultCalendar": True, "owner": {"address": ME}},
        {"id": "other", "name": "Birthdays", "isDefaultCalendar": False}]


def acc(**kw):
    a = {"email": ME, "scopes": ["https://graph.microsoft.com/Calendars.Read", "offline_access"], "calendars": {},
         "refresh_token": "rt-old"}
    a.update(kw)
    return a


def test_read_account_default_calendar_on_and_utc_window():
    fake = FakeGraph(CALS, {"def/1": [ev("A", NOW + timedelta(hours=1))], "other": [ev("B", NOW)]})
    view, rows, renewed = M.read_account({"client_id": "cid"}, acc(), NOW, get=fake.get, post=fake.post)
    assert view["status"] == "ok" and view["provider"] == "microsoft"
    assert [(c["name"], c["on"], c["primary"]) for c in view["calendars"]] == [("Calendar", True, True), ("Birthdays", False, False)]
    assert [r["title"] for r in rows] == ["Call A"] and renewed == "rt-new"
    url, headers = fake.gets[1]
    assert "/me/calendars/def%2F1/calendarView?" in url
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["startDateTime"] == ["2026-12-18T07:00:00Z"] and q["endDateTime"] == ["2026-12-19T22:00:00Z"]
    assert headers.get("Prefer") == 'outlook.timezone="UTC"'
    # a public client: no secret in the refresh
    assert "client_secret" not in fake.posts[0][1] and fake.posts[0][1]["grant_type"] == "refresh_token"


def test_read_account_statuses():
    f = FakeGraph(CALS, {})
    assert M.read_account({"client_id": "c"}, acc(refresh_token=""), NOW, get=f.get, post=f.post)[0]["status"] == "reconnect"
    assert M.read_account({"client_id": "c"}, acc(scopes=["offline_access"]), NOW, get=f.get, post=f.post)[0]["status"] == "no_scope"
    for kind in ("invalid_grant", "interaction_required"):
        f = FakeGraph(CALS, {}, token_error=kind)
        assert M.read_account({"client_id": "c"}, acc(), NOW, get=f.get, post=f.post)[0]["status"] == "reconnect"
    f = FakeGraph(CALS, {}, token_error="temporarily_unavailable")
    assert M.read_account({"client_id": "c"}, acc(), NOW, get=f.get, post=f.post)[0]["status"] == "error"
    f = FakeGraph(CALS, {}, cal_status=403)
    assert M.read_account({"client_id": "c"}, acc(), NOW, get=f.get, post=f.post)[0]["status"] == "no_scope"
    f = FakeGraph(CALS, {}, cal_status=500)
    assert M.read_account({"client_id": "c"}, acc(), NOW, get=f.get, post=f.post)[0]["status"] == "error"


def test_one_read_with_google_merges_and_hands_back_rotated_tokens():
    """gcal events with a microsoft part: one list, one merge (an invite seen by Google and Outlook shows once), the
    empty cause over both, and the new refresh token apart from the rows for the shell to keep."""
    start = NOW + timedelta(hours=1)
    link = "https://teams.microsoft.com/l/meetup-join/1"
    fake = FakeGraph(CALS, {"def/1": [ev("A", start, onlineMeeting={"joinUrl": link})]})

    def gget(url, token):
        if "calendarList" in url:
            return {"items": [{"id": "primary", "summary": "Mike", "primary": True}]}
        return {"items": [{"id": "g1", "summary": "Call A", "hangoutLink": None, "location": link,
                           "conferenceData": {"entryPoints": [{"entryPointType": "video", "uri": link}]},
                           "start": {"dateTime": start.isoformat()}, "end": {"dateTime": (start + timedelta(minutes=30)).isoformat()}}]}

    req = {"now": "2026-12-18T10:00:00Z", "client": {"client_id": "g"},
           "accounts": [{"email": "emily@example.com", "scopes": G.CALENDAR, "refresh_token": "g-rt"}],
           "microsoft": {"client": {"client_id": "m"}, "accounts": [acc()]}}
    out = G.read_all(req, get=gget, post=lambda u, f: {"access_token": "g-at"}, ms_get=fake.get, ms_post=fake.post)
    assert [a.get("provider") for a in out["accounts"]] == [None, "microsoft"]
    assert len(out["events"]) == 1 and out["empty"] is None
    assert out["renew"] == [{"email": ME, "refresh_token": "rt-new"}]
    assert "rt-new" not in json.dumps(out["events"]) and "rt-new" not in json.dumps(out["accounts"])

    only = G.read_all({"now": "2026-12-18T10:00:00Z", "accounts": [],
                       "microsoft": {"client": {"client_id": "m"}, "accounts": [acc()]}}, ms_get=fake.get, ms_post=fake.post)
    assert len(only["events"]) == 1 and only["accounts"][0]["email"] == ME
    nothing = G.read_all({"now": "2026-12-18T10:00:00Z", "accounts": []})
    assert nothing["empty"] == "no_account" and "renew" not in nothing


def test_team_and_phone_keys_of_outlook_calendars_are_their_own():
    assert CSH.cal_key(ME, "c1") == "g:mike@example.com|c1"
    assert CSH.cal_key(ME, "c1", "microsoft") == "m:mike@example.com|c1"
    row = M.parse_event(ev("A", NOW + timedelta(hours=1)), ME, "c1")
    assert CSH.source(row)["calendars"] == ["m:mike@example.com|c1"]
    v = CSH.settings_view({}, ME, [{"account": ME, "id": "c1", "name": "Calendar", "provider": "microsoft"},
                                   {"account": ME, "id": "c1", "name": "Mike"}])
    assert [c["key"] for c in v["calendars"]] == ["m:mike@example.com|c1", "g:mike@example.com|c1"]


def test_a_whole_sign_in_through_the_loopback_listener():
    """The browser is faked: it follows the open URL's redirect_uri with a code. The account is the default calendar's
    owner (Calendars.Read gives no ID token and no /me)."""
    seen = {}

    def post(url, form):
        seen["form"] = form
        return {"access_token": "at", "refresh_token": "rt", "scope": "https://graph.microsoft.com/Calendars.Read offline_access"}

    def get(url, token, headers=None):
        seen["get"] = url
        return {"owner": {"name": "Mike", "address": "Mike@Example.com"}}

    def say(o):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(o["open"]).query)
        back = q["redirect_uri"][0] + "/?" + urllib.parse.urlencode({"code": "c0de", "state": q["state"][0]})
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=5).read(), daemon=True).start()

    r = M.signin({"client_id": "cid"}, None, say, open_wait=10, post=post, get=get)
    assert r["ok"] and r["email"] == ME and r["refresh_token"] == "rt" and r["calendar"] is True
    assert seen["form"]["grant_type"] == "authorization_code" and seen["form"]["code_verifier"]
    assert "client_secret" not in seen["form"]
    assert seen["get"].endswith("/me/calendar?$select=owner")


def test_sign_in_denied_and_no_client():
    def say(o):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(o["open"]).query)
        back = q["redirect_uri"][0] + "/?" + urllib.parse.urlencode({"error": "access_denied", "state": q["state"][0]})
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=5).read(), daemon=True).start()

    assert M.signin({"client_id": "cid"}, None, say, open_wait=10) == {"ok": False, "error": "denied"}
    assert M.run("signin", {"client": {}}, lambda o: None) == {"ok": False, "error": "no_client"}
    assert M.run("events", {}, lambda o: None) is None
