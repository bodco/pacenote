"""Windows parity E7: the Team tab's rules and requests in the core (livetips_m0.team_calls), the Mac's TeamCalls.swift.
Fake HTTP only: nothing reaches a server."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import team_calls as TC  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
SESSION = {"refresh_token": "r1", "email": "mike@example.com"}


class Fake:
    """A fake server: refresh gives a new pair, then the routes answer from `routes` by path prefix."""
    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def __call__(self, method, url, body, headers):
        path = url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path
        self.seen.append((method, path, headers.get("Authorization", "")))
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        for pre, (code, o) in self.routes.items():
            if path.startswith(pre):
                return code, json.dumps(o).encode(), {}
        return 404, b"{}", {}


def run(req, routes):
    f = Fake(routes)
    out = SS.run_step(dict(req, session=SESSION), "https://api.example.test", "test", lambda a, r: TC.step(a, r, NOW), http=f)
    return out, f


ME = {"user": {"id": "u-me", "email": "mike@example.com"}, "organizations": [
    {"id": "ORG-A", "name": "Northwind", "kind": "team", "leads_teams": ["t1"], "policy": {"allow_local_only": False}},
    {"id": "org-b", "name": "Contoso", "kind": "team", "c_level": True},
    {"id": "org-c", "name": "Solo", "kind": "personal", "c_level": True},
    {"id": "org-d", "name": "Fabrikam", "kind": "team"}]}


def test_the_tab_lists_the_orgs_where_the_person_leads_or_is_c_level():
    out, f = run({"op": "orgs"}, {"/v1/me": (200, ME)})
    assert out["ok"] and [o["id"] for o in out["orgs"]] == ["org-a", "org-b"]
    assert out["orgs"][0]["allow_local_only"] is False and out["orgs"][1]["allow_local_only"] is True
    assert out["session"]["refresh_token"] == "r2"                 # the turned-over session goes back to the shell
    assert ("GET", "/v1/me", "Bearer a2") in f.seen


def test_periods_are_the_macs():
    assert TC.period_range("days7", NOW) == (NOW - dt.timedelta(days=7), NOW)
    assert TC.period_range("unknown", NOW)[0] == NOW - dt.timedelta(days=30)
    q0, _ = TC.period_range("quarter", NOW)
    assert (q0.month, q0.day, q0.hour) == (10, 1, 0)
    a, b = TC.period_range("custom", NOW, (dt.datetime(2025, 1, 1, tzinfo=UTC), dt.datetime(2026, 12, 20, tzinfo=UTC)))
    assert (b - a).days == 366


def test_list_path_encodes_every_value_and_names_the_filters_as_the_server_does():
    f = TC.filter_of({"period": "days7", "person": "p 1", "team": "t&1", "recorded_only": True, "series": "s#"}, NOW)
    p = TC.list_path("org-a", f, cursor="c+1")
    assert p.startswith("/v1/calls?org_id=org-a&from=2026-12-14T12%3A00%3A00Z&to=2026-12-21T12%3A00%3A00Z&scope=team&limit=100")
    assert "team=t%261" in p and "owner=p%201" in p and "has_recording=true" in p and "series=s%23" in p and p.endswith("cursor=c%2B1")


def test_search_follows_the_servers_rule():
    assert not TC.searchable("a") and TC.searchable("rollout plan") and not TC.searchable(" ".join(["w"] * 9))
    out, f = run({"op": "search", "org": "org-a", "q": "x"}, {})
    assert out["ok"] is False and out["key"] == "team.search.rule"
    assert not any(p.startswith("/v1/team/search") for _, p, _ in f.seen)


def test_a_page_of_team_calls_with_the_sales_trend():
    items = [{"id": "c1", "owner_id": "p1", "owner_name": "Emily", "title": "Pricing", "started_at": "2026-12-15T10:00:00Z",
              "duration_s": 1800, "sales_plan_share": 0.5},
             {"id": "c2", "owner_id": "p1", "owner_name": "Emily", "started_at": "2026-12-08T10:00:00Z", "sales_plan_share": 1},
             {"id": "c3", "owner_id": "p2", "is_private": True}, {"no": "id"}]
    out, _ = run({"op": "calls", "org": "org-a", "filter": {"period": "days30"}},
                 {"/v1/calls": (200, {"items": items, "next_cursor": "n2"})})
    assert [i["id"] for i in out["items"]] == ["c1", "c2", "c3"] and out["next"] == "n2"
    assert out["sales"] == [{"owner_id": "p1", "name": "Emily", "calls": 2, "share": 0.75,
                             "weeks": [{"week": "2026-W50", "share": 1.0}, {"week": "2026-W51", "share": 0.5}]}]
    assert TC.title(out["items"][2], "Private call", "Untitled") == "Private call"


def test_people_overview_and_views_are_read_as_the_mac_reads_them():
    out, _ = run({"op": "people", "org": "org-a"}, {"/v1/team/people": (200, {
        "people": [{"user_id": "p1", "name": "Emily", "team_ids": ["t1"]}], "teams": [{"id": "t1", "name": "Sales", "i_lead": True}],
        "whole_org": False})})
    assert out["people"][0]["name"] == "Emily" and out["teams"][0]["i_lead"] is True
    out, _ = run({"op": "overview", "org": "org-a"}, {"/v1/team/overview": (200, {
        "people": [{"user_id": "p1", "name": "Emily", "calls": 3, "sheet_topics_hit": 1, "sheet_topics_total": 4}],
        "team": {"calls": 5, "hours": 2.5}, "weeks": [{"week": "2026-W51", "calls": 2}]})})
    assert out["people"][0]["n"]["topics_share"] == 0.25 and out["team"]["hours"] == 2.5 and out["weeks"][0]["n"]["calls"] == 2
    out, _ = run({"op": "views"}, {"/v1/me/call-views": (200, {"items": [
        {"call_id": "c1", "title": "Pricing", "viewer_email": "emily@example.com", "reason": "manager", "at": "2026-12-20T10:00:00Z"}]})})
    assert out["views"][0]["viewer"] == "emily@example.com" and out["views"][0]["reason_key"] == "views.reason.lead"


def test_a_colleagues_call_is_read_only_and_opens_only_drive_links():
    out, f = run({"op": "call", "org": "org-a", "id": "c1"}, {"/v1/calls/c1": (200, {
        "id": "c1", "title": "Pricing", "summary": {"body_md": "We agreed."},
        "decisions": [{"text": "Go", "made_by": "Emily"}], "tasks": [{"id": "t", "text": "Send", "assignee": "Mike", "due_date": "2027-01-15"}],
        "assets": [{"kind": "video", "web_view_link": "https://drive.google.com/file/d/x"},
                   {"kind": "transcript_md", "web_view_link": "https://evil.example.com/x"}],
        "analysis": {"tips_rated_useful": 3, "tips_not_useful": 1}})})
    c = out["call"]
    assert c["summary"] == "We agreed." and c["decisions"][0]["who"] == "Emily" and c["tasks"][0]["due"] == "2027-01-15"
    assert c["recording"].startswith("https://drive.google.com/") and c["transcript"] is None
    assert c["analysis"]["useful_share"] == 0.75
    assert f.seen[-1][1] == "/v1/calls/c1?org_id=org-a"
    assert run({"op": "call", "org": "org-a", "id": "../x"}, {})[0]["ok"] is False


def test_without_a_session_nothing_is_sent_and_an_ended_session_is_forgotten():
    f = Fake({})
    assert SS.run_step({"op": "orgs"}, "https://api.example.test", "t", TC.step, http=f)["signed_in"] is False and f.seen == []

    def refused(method, url, body, headers):
        return 401, b"{}", {}
    out = SS.run_step({"op": "orgs", "session": SESSION}, "https://api.example.test", "t", TC.step, http=refused)
    assert out["ended"] is True and out["signed_in"] is False and "session" not in out


def test_a_server_refusal_says_why():
    out, _ = run({"op": "people", "org": "org-a"}, {"/v1/team/people": (403, {"title": "Your plan does not include the team view"})})
    assert out["ok"] is False and out["code"] == 403 and "plan" in out["error"]
