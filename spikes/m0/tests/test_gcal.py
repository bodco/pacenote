"""Google Calendar for the Windows client (parity D7, D8): read-only scopes, the event rules, merge, Up next places,
the empty causes and a whole sign-in through the loopback listener, with Google faked."""
import base64
import json
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from livetips_m0 import gcal as G

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


def iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


def item(i, start, minutes=30, **kw):
    o = {"id": i, "iCalUID": f"{i}@google.com", "summary": f"Call {i}",
         "start": {"dateTime": iso(start)}, "end": {"dateTime": iso(start + timedelta(minutes=minutes))}}
    o.update(kw)
    return o


def id_token(email):
    body = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"h.{body}.s"


def test_the_sign_in_asks_for_read_only_scopes_only():
    assert G.is_read_only(G.SCOPES)
    assert not G.is_read_only(G.SCOPES + ["https://www.googleapis.com/auth/drive.file"])
    url = G.auth_url("cid", "http://127.0.0.1:5000", "st", "ch", hint="mike@example.com")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["scope"][0].split() == G.SCOPES
    assert q["code_challenge_method"] == ["S256"] and q["access_type"] == ["offline"]
    assert q["login_hint"] == ["mike@example.com"]


def test_callback_checks_the_state():
    assert G.callback("/?state=a&code=c1", "a") == ("code", "c1")
    assert G.callback("/?state=b&code=c1", "a") == ("bad", "")
    assert G.callback("/?state=a&error=access_denied", "a") == ("denied", "access_denied")


def test_events_skip_all_day_cancelled_and_declined():
    ok = G.parse_event(item("a", NOW, hangoutLink="https://meet.google.com/abc-defg-hij",
                            attendees=[{"email": "Emily@Example.com", "displayName": "Emily"},
                                       {"email": "me@example.com", "self": True},
                                       {"email": "room@resource", "resource": True}]), "me@example.com", "primary")
    assert ok["meet"] == "abc-defg-hij" and ok["people"] == [{"name": "Emily", "email": "emily@example.com"}]
    assert ok["start"] == "2026-12-18T10:00:00Z" and ok["key"] == f"a@google.com@{int(NOW.timestamp())}"
    assert G.parse_event({"id": "d", "start": {"date": "2026-12-18"}, "end": {"date": "2026-12-19"}}, "m", "p") is None
    assert G.parse_event(item("c", NOW, status="cancelled"), "m", "p") is None
    declined = item("x", NOW, attendees=[{"email": "me@example.com", "self": True, "responseStatus": "declined"}])
    assert G.parse_event(declined, "m", "p") is None


def test_one_meeting_in_two_accounts_shows_once():
    a = G.parse_event(item("a", NOW), "one@example.com", "primary")
    b = G.parse_event(item("a", NOW), "two@example.com", "primary")
    link = "https://meet.google.com/abc-defg-hij"
    c = G.parse_event(item("c1", NOW + timedelta(hours=1), hangoutLink=link), "one@example.com", "primary")
    d = G.parse_event(item("c2", NOW + timedelta(hours=1), hangoutLink=link), "two@example.com", "primary")
    rows = G.merge([c, b, a, d])
    assert [(r["id"], r["account"]) for r in rows] == [("a", "two@example.com"), ("c1", "one@example.com")]


def test_up_next_places_follow_the_mac_rule():
    s = NOW
    assert G.place(s + timedelta(hours=1), s + timedelta(hours=2), False, NOW) == "up_next"
    assert G.place(s - timedelta(minutes=5), s + timedelta(minutes=25), False, NOW) == "now"
    # no end known: an hour (UpNextWindow.fallbackMinutes)
    assert G.place(s - timedelta(minutes=50), None, False, NOW) == "now"
    # PB-197: missed for 2 h after the end without a recording, then gone
    assert G.place(s - timedelta(hours=2), s - timedelta(hours=1), False, NOW) == "missed"
    assert G.place(s - timedelta(hours=4), s - timedelta(hours=2, minutes=1), False, NOW) == "gone"
    # a call that was started: its recording takes over 30 min after the start
    assert G.place(s - timedelta(minutes=20), s + timedelta(minutes=10), True, NOW) == "now"
    assert G.place(s - timedelta(minutes=31), s + timedelta(minutes=10), True, NOW) == "recent"


def test_primary_is_on_others_off_until_ticked():
    assert G.calendar_on({"id": "me", "primary": True}, {})
    assert not G.calendar_on({"id": "team"}, {})
    assert G.calendar_on({"id": "team"}, {"team": True})
    assert not G.calendar_on({"id": "me", "primary": True}, {"me": False})


def test_empty_causes():
    assert G.empty_cause([]) == "no_account"
    assert G.empty_cause([{"status": "reconnect"}]) == "reconnect"
    assert G.empty_cause([{"status": "no_scope"}]) == "no_scope"
    assert G.empty_cause([{"status": "ok", "calendars": [{"on": False}]}]) == "all_off"
    assert G.empty_cause([{"status": "ok", "calendars": [{"on": True}]}]) is None
    assert G.empty_cause([{"status": "error"}]) == "error"


class FakeGoogle:
    def __init__(self, grant="ok"):
        self.grant = grant
        self.urls = []

    def post(self, url, form):
        if self.grant == "invalid_grant":
            raise G.GoogleError(400, "invalid_grant")
        return {"access_token": "at-1"}

    def get(self, url, token):
        assert token == "at-1"
        self.urls.append(url)
        if "calendarList" in url:
            return {"items": [{"id": "me@example.com", "summary": "Mike", "primary": True},
                              {"id": "team@group", "summary": "Team"}]}
        return {"items": [item("a", NOW + timedelta(hours=1)), item("b", NOW - timedelta(hours=6))]}


def test_read_all_reads_only_ticked_calendars_and_hides_tokens():
    g = FakeGoogle()
    req = {"now": iso(NOW), "client": {"client_id": "cid", "client_secret": "cs"},
           "accounts": [{"email": "me@example.com", "refresh_token": "rt-secret", "scopes": G.SCOPES, "calendars": {}}]}
    out = G.read_all(req, get=g.get, post=g.post)
    assert [u for u in g.urls if "/events?" in u and "team" in u] == []
    assert [e["id"] for e in out["events"]] == ["a"] and out["events"][0]["place"] == "up_next"
    assert out["accounts"][0]["calendars"][0] == {"id": "me@example.com", "name": "Mike", "primary": True, "on": True}
    assert out["empty"] is None
    assert "rt-secret" not in json.dumps(out) and "at-1" not in json.dumps(out)


def test_read_all_names_a_lost_access_and_a_started_call_leaves():
    out = G.read_all({"now": iso(NOW), "client": {"client_id": "c"},
                      "accounts": [{"email": "m", "refresh_token": "r"}]}, get=FakeGoogle().get,
                     post=FakeGoogle("invalid_grant").post)
    assert out["accounts"][0]["status"] == "reconnect" and out["empty"] == "reconnect"
    g = FakeGoogle()
    started = [f"a@google.com@{int((NOW + timedelta(hours=1)).timestamp())}"]
    out = G.read_all({"now": iso(NOW + timedelta(hours=1, minutes=40)), "client": {"client_id": "c"}, "started": started,
                      "accounts": [{"email": "m", "refresh_token": "r"}]}, get=g.get, post=g.post)
    assert out["events"] == []


def test_a_whole_sign_in_through_the_loopback_listener():
    said = []
    ready = threading.Event()

    def say(o):
        said.append(o)
        ready.set()

    def post(url, form):
        assert url == G.TOKEN and form["code"] == "c-1" and form["code_verifier"]
        return {"refresh_token": "rt", "id_token": id_token("Mike@Example.com"), "scope": " ".join(G.SCOPES)}

    result = {}
    t = threading.Thread(target=lambda: result.update(G.signin({"client_id": "cid"}, None, say, 10, post=post)))
    t.start()
    assert ready.wait(5)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(said[0]["open"]).query)
    back = f"{q['redirect_uri'][0]}/?state={q['state'][0]}&code=c-1"
    with urllib.request.urlopen(back, timeout=5) as r:
        assert "connected" in r.read().decode()
    t.join(5)
    assert result == {"ok": True, "email": "mike@example.com", "refresh_token": "rt", "scopes": G.SCOPES, "calendar": True,
                      "drive": False, "links": False, "meet": False}
