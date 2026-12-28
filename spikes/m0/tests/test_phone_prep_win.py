"""PB-453 (parity H21, H22): Prepare my call from the phone on Windows, the Mac's PhonePrep.swift in the core
(livetips_m0.phone_prep), and the phone calendar's 7-day window (calendar_share, gcal). Fake HTTP only: nothing reaches
a server."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import calendar_share as CSH  # noqa: E402
from livetips_m0 import phone_prep as PP  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
DEV_A = "device-mike-a"
DEV_B = "device-mike-b"
CAL = "g:mike@example.com|primary"
START = dt.datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
KEY = CSH.event_key("u-me", "uid-pricing", START)


def session(device=DEV_A):
    return {"refresh_token": "r1", "email": "Mike@Example.com", "user_id": "u-me", "device_id": device}


def row(title="Pricing", start=START, uid="uid-pricing", cal="primary"):
    return {"account": "mike@example.com", "calendar": cal, "title": title, "id": "gid-" + uid, "uid": uid,
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": (start + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "link": "https://meet.google.com/abc-defg-hij?authuser=mike@example.com", "people": []}


class Server:
    """One fake Pacenote server shared by every computer of the account: the first device that claims a request wins
    (the server's single UPDATE), another device gets 409, the same one again 200; only the claimer may report."""

    def __init__(self, items=None, extra=None, claim_status=None, report_status=None):
        self.items = items if items is not None else [{"id": "r1", "event_key": KEY, "kind": "sheet", "state": "pending"}]
        self.extra, self.claimed, self.seen = dict(extra or {}), {}, []
        self.claim_status, self.report_status = claim_status, list(report_status or [])
        self.me = {"user": {"id": "u-me", "email": "mike@example.com"}, "default_org_id": "org-p",
                   "organizations": [{"id": "org-p", "kind": "personal", "name": "Mike"}]}

    def http(self, device):
        def call(method, url, body, headers):
            path = "/" + url.split("://", 1)[1].split("/", 1)[1]
            b = json.loads(body) if body else None
            self.seen.append((device, method, path, b))
            if path == "/v1/auth/refresh":
                return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
            if path == PP.PENDING_PATH:
                ans = {"enabled": True, "poll_s": 15, "items": [i for i in self.items if i["id"] not in self.claimed]}
                ans.update(self.extra)
                return 200, json.dumps(ans).encode(), {}
            if path == "/v1/me":
                return 200, json.dumps(self.me).encode(), {}
            if path == "/v1/projects":
                return 201, json.dumps({"id": "srv-p1"}).encode(), {}
            parts = path.split("/")
            if len(parts) == 5 and parts[1:3] == ["v1", "prep-requests"]:
                rid, what = parts[3], parts[4]
                if what == "claim":
                    if self.claim_status:
                        return self.claim_status, b"{}", {}
                    assert set(b) == {"device"} and b["device"] == device
                    holder = self.claimed.setdefault(rid, device)
                    return (200, b"{}", {}) if holder == device else (409, b'{"type": "already_claimed"}', {})
                if self.claimed.get(rid) != device:
                    return 409, b"{}", {}
                if self.report_status:
                    return self.report_status.pop(0), b"{}", {}
                return 200, b"{}", {}
            return 404, b"{}", {}
        return call


def step(srv, req, tmp, device=DEV_A):
    return SS.run_step(dict(req, session=session(device)), "https://api.example.test", "test",
                       lambda a, r: PP.step(a, r, "https://api.example.test", tmp / "calendar-share.json"), http=srv.http(device))


def phone_on(tmp, ticks=(CAL,)):
    st = CSH.load(tmp / "calendar-share.json")
    CSH.set_phone(st, "mike@example.com", on=True, ticks=list(ticks))
    CSH.save(st, tmp / "calendar-share.json")


def shell_pass(srv, tmp, device, prepared, state=None, events=None, busy=False):
    """The shell's order of one pass (phoneprep.rs `pass`): poll, the first candidate's claim, then prepare and report."""
    p = step(srv, {"op": "poll", "state": state}, tmp, device)
    state = p["state"]
    if not p["candidates"]:
        return state
    c = p["candidates"][0]
    a = step(srv, {"op": "claim", "id": c["id"], "event_key": c["event_key"], "state": state, "events": events or [row()]}, tmp, device)
    state = a["state"]
    if a["claim"] != "won":
        return state
    if busy:
        step(srv, {"op": "report", "id": c["id"], "outcome": "busy"}, tmp, device)
        return state
    prepared.append((device, a["args"]))
    step(srv, {"op": "report", "id": c["id"], "outcome": "failed", "cause": "other"}, tmp, device)
    return state


# ---------------------------------------------------------------- the contract (PhonePrepChecks)

def test_the_routes_and_bodies_are_the_macs_and_carry_ids_and_codes_only():
    assert PP.PENDING_PATH == "/v1/prep-requests?pending"
    assert PP.claim_path("r1") == "/v1/prep-requests/r1/claim" and PP.complete_path("r1") == "/v1/prep-requests/r1/complete"
    assert PP.failed_path("r1") == "/v1/prep-requests/r1/failed"
    assert PP.claim_body(DEV_A) == ('{"device":"%s"}' % DEV_A).encode()
    assert PP.complete_body(False) == b'{"local_only":false,"ran_on":"mac"}'      # the server takes ran_on "mac" only
    assert PP.complete_body(True) == b'{"local_only":true,"ran_on":"mac"}'
    for code in PP.FAILURES:
        assert PP.failed_body(code) == ('{"reason":"%s"}' % code).encode()
    assert PP.failed_body("anything else") == b'{"reason":"error"}'
    assert set(PP.FAILURES) == {"needs_setup", "no_credit", "busy", "not_signed_in", "error"}


def test_the_prepfail_causes_become_the_phones_codes():
    assert PP.failure_of("quota") == "no_credit"
    for c in ("no_key", "bad_key", "no_openai_key", "no_gemini_key", "no_claude_code", "no_codex", "no_project"):
        assert PP.failure_of(c) == "needs_setup", c
    assert PP.failure_of("not_signed_in") == "needs_setup"         # Claude Code signed out is a setup, not the account
    assert PP.failure_of("account_signed_out") == "not_signed_in"
    assert PP.failure_of("busy") == "busy"
    for c in ("network", "other", "no_title", None, "junk"):
        assert PP.failure_of(c) == "error"


def test_the_cadence_is_the_macs():
    assert PP.poll_s(None, None) == 10 and PP.poll_s(None, "20") == 20 and PP.poll_s(30, "20") == 30
    assert PP.poll_s(0, None) == 5 and PP.poll_s(99999, None) == 300 and PP.poll_s(None, "junk") == 10
    assert PP.backoff(10, 0) == 10 and PP.backoff(10, 2) == 40 and PP.backoff(10, 9) == 300


def test_nothing_polls_signed_out_in_a_call_without_a_device_or_with_the_phone_off():
    assert PP.may_poll(False, True, DEV_A, True)
    assert not PP.may_poll(True, True, DEV_A, True)                # a live call
    assert not PP.may_poll(False, False, DEV_A, True)              # signed out
    assert not PP.may_poll(False, True, "", True) and not PP.may_poll(False, True, None, True)
    assert not PP.may_poll(False, True, DEV_A, False)              # Show my calls on the phone off


def test_claim_answers_are_won_lost_or_not_decided():
    for code in (404, 410, 403, 409):
        assert PP.claim_of(code) == "lost"
    for code in (401, 408, 429, 500, 503, None):
        assert PP.claim_of(code) == "unreachable"
    assert PP.claim_of(200) == "won" and PP.claim_of(204) == "won"


# ---------------------------------------------------------------- poll

def test_poll_takes_the_servers_interval_and_lists_what_this_pc_may_take(tmp_path):
    srv = Server(items=[{"id": "r1", "event_key": KEY, "kind": "sheet", "state": "pending"},
                        {"id": "r2", "event_key": KEY, "kind": "sheet", "state": "running_server"},
                        {"id": "r3", "event_key": KEY, "kind": "other", "state": "pending"},
                        {"id": "r/4", "event_key": KEY, "state": "pending"}])
    out = step(srv, {"op": "poll", "state": {"seen": ["r9"]}}, tmp_path)
    assert out["candidates"] == [{"id": "r1", "event_key": KEY}]   # the server's choice, another kind, a bad id: never
    assert out["state"]["poll_s"] == 15 and out["state"]["delay"] == 15 and out["state"]["seen"] == ["r9"]
    out = step(srv, {"op": "poll", "state": {"seen": ["r1"]}}, tmp_path)
    assert out["candidates"] == []                                 # a request already taken or lost is not claimed again


def test_an_older_server_or_the_feature_off_asks_every_ten_minutes(tmp_path):
    for extra in ({"enabled": False},):
        out = step(Server(extra=extra), {"op": "poll"}, tmp_path)
        assert out["candidates"] == [] and out["state"]["delay"] == PP.SLOW_S and out["server_preps"] == []
    assert PP.parse(404, b"{}") == {"kind": "not_there"} and PP.parse(503, b"") == {"kind": "not_there"}
    assert PP.parse(500, b"")["kind"] == "trouble" and PP.parse(401, b"")["kind"] == "trouble"
    assert PP.parse(200, b"nope")["kind"] == "trouble" and PP.parse(None, b"")["kind"] == "trouble"


def test_a_failed_poll_backs_off_and_keeps_the_notices_known(tmp_path):
    srv = Server()

    def down(method, url, body, headers):
        if url.endswith("/v1/auth/refresh"):
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        return 500, b"", {}
    out = SS.run_step(dict({"op": "poll", "state": {"poll_s": 10}}, session=session()), "https://api.example.test", "test",
                      lambda a, r: PP.step(a, r, "https://api.example.test", tmp_path / "calendar-share.json"), http=down)
    assert out["state"]["failures"] == 1 and out["state"]["delay"] == 20 and out["server_preps"] is None
    assert out["log"] == ["poll 500"]
    assert srv.seen == []


# ---------------------------------------------------------------- claim, and two computers

def test_a_won_claim_gives_the_events_prepare_arguments(tmp_path):
    srv = Server()
    out = step(srv, {"op": "claim", "id": "r1", "event_key": KEY, "events": [row("Other", uid="uid-x"), row()]}, tmp_path)
    assert out["claim"] == "won" and out["state"]["seen"] == ["r1"]
    a = out["args"]
    assert a["title"] == "Pricing" and a["event"] == {"id": "gid-uid-pricing", "start": "2026-12-23T09:00:00Z", "end": "2026-12-23T10:00:00Z"}
    assert a["when"] == START.astimezone().strftime("%Y-%m-%dT%H:%M")              # the local start, as Prepare names it
    claims = [s for s in srv.seen if s[1] == "POST" and "prep-requests" in s[2]]
    assert claims == [(DEV_A, "POST", "/v1/prep-requests/r1/claim", {"device": DEV_A})]


def test_the_user_id_is_the_servers_as_the_upload_keys_events_and_the_projects_languages_go(tmp_path):
    srv = Server()
    srv.me["user"]["id"] = "u-server"
    key = CSH.event_key("u-server", "uid-pricing", START)
    project(tmp_path)
    reg = json.loads((tmp_path / "projects.json").read_text(encoding="utf-8"))
    reg["projects"][0]["defaultLanguage"] = "uk,en"
    (tmp_path / "projects.json").write_text(json.dumps(reg), encoding="utf-8")
    out = step(srv, {"op": "claim", "id": "r1", "event_key": key, "events": [row()]}, tmp_path)
    assert out["args"]["title"] == "Pricing" and out["args"]["languages"] == ["uk", "en"]


def test_a_won_claim_without_its_event_has_no_arguments(tmp_path):
    out = step(Server(), {"op": "claim", "id": "r1", "event_key": KEY, "events": [row("Other", uid="uid-x")]}, tmp_path)
    assert out["claim"] == "won" and out["args"] is None


def test_a_lost_claim_is_quiet_and_an_undecided_one_is_tried_again(tmp_path):
    out = step(Server(claim_status=409), {"op": "claim", "id": "r1", "event_key": KEY, "events": [row()]}, tmp_path)
    assert out["claim"] == "lost" and out["state"]["seen"] == ["r1"] and "args" not in out
    out = step(Server(claim_status=503), {"op": "claim", "id": "r1", "event_key": KEY, "events": [row()]}, tmp_path)
    assert out["claim"] == "unreachable" and out["state"]["seen"] == []


def test_without_a_device_id_nothing_is_claimed(tmp_path):
    srv = Server()
    out = SS.run_step(dict({"op": "claim", "id": "r1", "event_key": KEY}, session=dict(session(), device_id="")),
                      "https://api.example.test", "test", lambda a, r: PP.step(a, r, "", tmp_path / "x.json"), http=srv.http(DEV_A))
    assert out["claim"] == "none" and not [s for s in srv.seen if s[1] == "POST" and "prep-requests" in s[2]]


def test_two_computers_never_prepare_one_request_twice(tmp_path):
    srv = Server()
    prepared = []
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    a_dir.mkdir()
    b_dir.mkdir()
    sa = sb = None
    for _ in range(3):                                             # both keep polling, in turns
        sa = shell_pass(srv, a_dir, DEV_A, prepared, sa)
        sb = shell_pass(srv, b_dir, DEV_B, prepared, sb)
    assert [d for d, _ in prepared] == [DEV_A]                     # one preparation, on the computer that won the claim
    reports = [(d, p) for d, m, p, _ in srv.seen if m == "POST" and p.endswith(("/complete", "/failed"))]
    assert reports == [(DEV_A, "/v1/prep-requests/r1/failed")]     # the loser sent nothing but its claim


def test_two_computers_polling_at_the_same_time_still_prepare_once(tmp_path):
    srv = Server()
    pa = step(srv, {"op": "poll"}, tmp_path, DEV_A)
    pb = step(srv, {"op": "poll"}, tmp_path, DEV_B)
    assert pa["candidates"] == pb["candidates"] == [{"id": "r1", "event_key": KEY}]   # both see it pending
    ca = step(srv, {"op": "claim", "id": "r1", "event_key": KEY, "events": [row()]}, tmp_path, DEV_A)
    cb = step(srv, {"op": "claim", "id": "r1", "event_key": KEY, "events": [row()]}, tmp_path, DEV_B)
    assert ca["claim"] == "won" and cb["claim"] == "lost" and "args" not in cb


# ---------------------------------------------------------------- report

def test_a_failed_preparation_sends_the_code_only(tmp_path):
    for cause, code in (("quota", "no_credit"), ("no_key", "needs_setup"), ("network", "error")):
        srv = Server()
        srv.claimed["r1"] = DEV_A
        out = step(srv, {"op": "report", "id": "r1", "outcome": "failed", "cause": cause}, tmp_path)
        assert (out["sent"], out["code"], out["log"]) == ("failed", code, [])
        assert srv.seen[-1][2:] == ("/v1/prep-requests/r1/failed", {"reason": code})
    for outcome, code in (("busy", "busy"), ("no_event", "error")):
        srv = Server()
        srv.claimed["r1"] = DEV_A
        assert step(srv, {"op": "report", "id": "r1", "outcome": outcome}, tmp_path)["code"] == code


def test_a_preparation_of_a_project_that_does_not_sync_is_complete_and_local_only(tmp_path):
    phone_on(tmp_path)
    srv = Server()
    srv.claimed["r1"] = DEV_A
    out = step(srv, {"op": "report", "id": "r1", "outcome": "prepared", "event_key": KEY}, tmp_path)
    assert out["sent"] == "complete" and out["local_only"] is True
    assert srv.seen[-1][2:] == ("/v1/prep-requests/r1/complete", {"ran_on": "mac", "local_only": True})


def project(tmp, sync=True):
    (tmp / "projects.json").write_text(json.dumps({"lastUsed": "project:northwind", "projects": [
        {"slug": "northwind", "name": "Northwind", "root": str(tmp / "northwind"), "serverSync": sync}]}), encoding="utf-8")


def test_a_syncing_project_is_complete_only_when_its_sheet_reached_the_phone(tmp_path):
    phone_on(tmp_path)
    project(tmp_path)
    srv = Server()
    srv.claimed["r1"] = DEV_A
    out = step(srv, {"op": "report", "id": "r1", "outcome": "prepared", "event_key": KEY, "sheet_before": None}, tmp_path)
    assert out["sent"] == "failed" and out["code"] == "error"      # the sheet did not go up: not claimed as done
    st = CSH.load(tmp_path / "calendar-share.json")
    CSH.phone_state(st, "mike@example.com")["sheets"][KEY] = "old"
    CSH.save(st, tmp_path / "calendar-share.json")
    out = step(srv, {"op": "report", "id": "r1", "outcome": "prepared", "event_key": KEY, "sheet_before": "old"}, tmp_path)
    assert out["code"] == "error"                                  # an older sheet the server already held is not done
    st["phone"]["accounts"]["mike@example.com"]["sheets"][KEY] = "new"
    CSH.save(st, tmp_path / "calendar-share.json")
    out = step(srv, {"op": "report", "id": "r1", "outcome": "prepared", "event_key": KEY, "sheet_before": "old"}, tmp_path)
    assert out["sent"] == "complete" and out["local_only"] is False


def test_a_lost_report_is_sent_once_more_and_a_refused_one_is_not(tmp_path):
    srv = Server(report_status=[503, 503])
    srv.claimed["r1"] = DEV_A
    out = step(srv, {"op": "report", "id": "r1", "outcome": "busy"}, tmp_path)
    assert out["log"] == ["failed 503", "failed 503"]
    assert len([s for s in srv.seen if s[2].endswith("/failed")]) == 2
    srv = Server(report_status=[409])
    srv.claimed["r1"] = DEV_A
    out = step(srv, {"op": "report", "id": "r1", "outcome": "busy"}, tmp_path)
    assert out["log"] == ["failed 409"] and len([s for s in srv.seen if s[2].endswith("/failed")]) == 1


def test_no_title_link_or_text_leaves_in_a_prep_request(tmp_path):
    srv = Server()
    prepared = []
    phone_on(tmp_path)
    shell_pass(srv, tmp_path, DEV_A, prepared)
    bodies = [json.dumps(b) for _, m, p, b in srv.seen if "prep-requests" in p and b is not None]
    assert bodies and all("Pricing" not in b and "meet.google" not in b and "title" not in b for b in bodies)


# ---------------------------------------------------------------- H22: a preparation the server made

K2 = "b" * 64
CALL = "6F9619FF-8B86-D011-B42D-00C04FC964FF"


def test_server_preps_are_ids_and_a_time_and_only_when_on():
    b = json.dumps({"enabled": True, "items": [], "server_preps": [
        {"event_key": KEY, "made_at": "2027-01-15T08:00:00.123456+00:00"}, {"call_id": CALL}, {"event_key": "short"},
        {"event_key": K2, "call_id": CALL, "made_at": "2027-01-15T10:00:00+02:00"}]}).encode()
    got = PP.parse_server_preps(200, b)
    assert got == [{"event_key": KEY, "call_id": None, "made_at": "2027-01-15T08:00:00Z"},
                   {"event_key": None, "call_id": CALL.lower(), "made_at": None},
                   {"event_key": K2, "call_id": CALL.lower(), "made_at": "2027-01-15T08:00:00Z"}]
    assert PP.parse_server_preps(503, b) == [] and PP.parse_server_preps(200, b"junk") == []
    off = json.loads(b)
    off["server_prep_enabled"] = False
    assert PP.parse_server_preps(200, json.dumps(off).encode()) == []
    assert PP.parse_server_preps(200, json.dumps({"enabled": False, "server_preps": [{"event_key": KEY}]}).encode()) == []


def test_the_poll_hands_the_server_preps_to_the_shell(tmp_path):
    out = step(Server(extra={"server_preps": [{"event_key": KEY, "made_at": "2027-01-15T08:00:00Z"}]}), {"op": "poll"}, tmp_path)
    assert out["server_preps"] == [{"event_key": KEY, "call_id": None, "made_at": "2027-01-15T08:00:00Z"}]


def test_the_line_hides_once_this_pc_prepared_later():
    p = {"event_key": KEY, "made_at": "2027-01-15T08:00:00Z"}
    assert PP.notice_shows(p, None)
    assert PP.notice_shows(p, PP.parse_time("2027-01-15T07:59:00Z"))
    assert not PP.notice_shows(p, PP.parse_time("2027-01-15T08:05:00+00:00"))
    assert not PP.notice_shows({"event_key": KEY, "made_at": None}, PP.parse_time("2027-01-15"))
    assert PP.sheet_time(b'{"built_at": "2027-01-15T07:00:00Z", "refreshed_at": "2027-01-15T08:00:00Z"}') == PP.parse_time("2027-01-15T08:00:00Z")
    assert PP.sheet_time(b'{"built_at": "2027-01-15T08:00:00Z"}') == PP.parse_time("2027-01-15T08:00:00Z")
    assert PP.parse_time("junk") is None and PP.parse_time("") is None and PP.parse_time(None) is None


def test_open_goes_to_the_phone_apps_page_a_call_first():
    base = "https://api.example.test/"
    assert PP.open_url(base, {"event_key": KEY}) == "https://api.example.test/m/#/event/" + KEY
    assert PP.open_url(base, {"event_key": KEY, "call_id": CALL}) == "https://api.example.test/m/#/call/" + CALL.lower()
    assert PP.open_url(base, {"event_key": "x"}) is None and PP.open_url("file:///x", {"event_key": KEY}) is None


def test_notices_match_up_next_rows_and_call_pages_and_hide_after_an_own_sheet(tmp_path):
    project(tmp_path)
    preps = [{"event_key": KEY, "call_id": None, "made_at": "2026-12-22T08:00:00Z"},
             {"event_key": None, "call_id": CALL.lower(), "made_at": "2026-12-22T08:00:00Z"}]
    items = [{"id": "row1", "uid": "uid-pricing", "start": "2026-12-23T09:00:00Z", "title": "Pricing"},
             {"id": "row2", "uid": "uid-other", "start": "2026-12-23T09:00:00Z", "title": "Other"},
             {"id": "page", "call_id": CALL, "title": "Retro", "start": "2026-12-20T09:00:00Z"}]
    srv = Server()
    out = step(srv, {"op": "notices", "server_preps": preps, "items": items}, tmp_path)
    assert out["notices"] == {"row1": "https://api.example.test/m/#/event/" + KEY,
                              "page": "https://api.example.test/m/#/call/" + CALL.lower()}
    assert {s[2] for s in srv.seen} <= {"/v1/auth/refresh", "/v1/me"}  # no prep request, nothing sent
    work = tmp_path / "northwind" / "live" / ".work"
    work.mkdir(parents=True)
    day = START.astimezone().strftime("%Y-%m-%d")
    hm = START.astimezone().strftime("%H%M")
    (work / f"prep-{day}-{hm}-pricing.sheet.json").write_text(json.dumps({"built_at": "2026-12-22T09:00:00Z", "blocks": []}), encoding="utf-8")
    out = step(srv, {"op": "notices", "server_preps": preps, "items": items}, tmp_path)
    assert "row1" not in out["notices"] and "page" in out["notices"]   # this PC prepared later: the line goes
