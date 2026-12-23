"""Team calls (contract v1, 2026-12-23): several people, a whole period, access to one call, comments and the edit of
items in the core (livetips_m0.team_calls with livetips_m0.call_share). Fake HTTP only: nothing reaches a server."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import call_share as SH  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402
from livetips_m0 import team_calls as TC  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=dt.timezone.utc)
UID = "0b7a1c1e-6d0f-4a55-9d1b-1f6a3f0c2b11"
ME = {"user": {"id": "u-me", "email": "mike@example.com"}, "organizations": [
    {"id": "org-a", "name": "Northwind", "kind": "team", "leads_teams": ["t1"], "call_sharing": True},
    {"id": "org-b", "name": "Contoso", "kind": "team", "c_level": True},
    {"id": "org-c", "name": "Solo", "kind": "personal", "call_sharing": True},
    {"id": "org-d", "name": "Fabrikam", "kind": "team", "call_sharing": True},
    {"id": "org-e", "name": "Tailspin", "kind": "team"}]}
CALL = {"id": "c1", "owner_id": "p1", "title": "Pricing", "tasks": [{"id": "t1", "text": "Send", "assignee": "Mike", "rev": 4}],
        "access": {"level": "comment", "can_comment": True, "can_edit": False, "can_set": True}, "comment_count": 2}


class Fake:
    """Answers `route(method, path, body)`; the refresh gives a new pair."""
    def __init__(self, route):
        self.route, self.seen = route, []

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        o = json.loads(body) if body else None
        self.seen.append((method, path, o))
        code, answer = self.route(method, path, o)
        return code, b"" if answer is None else json.dumps(answer).encode(), {}


def run(req, route):
    f = Fake(route if callable(route) else lambda *_: route)
    out = SS.run_step(dict(req, org="org-a", session={"refresh_token": "r1"}), "https://api.example.test", "test",
                      lambda a, r: TC.step(a, r, NOW), http=f)
    return out, f.seen


def test_the_tab_comes_with_shared_calls_without_a_team_to_lead():
    out, _ = run({"op": "orgs"}, (200, ME))
    assert [(o["id"], o["lead"], o["sharing"], o["me"]) for o in out["orgs"]] == [
        ("org-a", True, True, "u-me"), ("org-b", True, False, "u-me"), ("org-d", False, True, "u-me")]


def test_several_people_go_in_the_new_field_and_one_in_the_old():
    f = TC.filter_of({"people": ["p1", "p2", "p1"]}, NOW)
    p = TC.list_path("org-a", f)
    assert "owners=p1&owners=p2" in p and "owner=" not in p.replace("owners=", "")
    assert "people=p1&people=p2" in TC.overview_path("org-a", f) and "people=p1&people=p2" in TC.search_path("org-a", "plan", f)
    one = TC.filter_of({"people": ["p1"]}, NOW)
    assert "owner=p1" in TC.list_path("org-a", one) and "person=p1" in TC.overview_path("org-a", one)
    many = TC.filter_of({"people": [f"p{i}" for i in range(51)]}, NOW)
    assert "owner" not in TC.list_path("org-a", many) and TC.chosen(many, "p50") and not TC.chosen(many, "p51")


def test_a_period_of_the_window_is_taken_as_it_is():
    f = TC.filter_of({"period": "exact", "from": "2026-11-30T22:00:00.000Z", "to": "2026-12-31T22:00:00.000Z"}, NOW)
    p = TC.list_path("org-a", f)
    assert "from=2026-11-30T22%3A00%3A00Z&to=2026-12-31T22%3A00%3A00Z" in p


def test_an_older_server_that_ignores_several_people_is_filtered_here():
    items = [{"id": "c1", "owner_id": "p1"}, {"id": "c2", "owner_id": "p2"}, {"id": "c3", "owner_id": "p3"}]
    out, _ = run({"op": "calls", "filter": {"people": ["p1", "p3"]}}, (200, {"items": items}))
    assert [i["id"] for i in out["items"]] == ["c1", "c3"]
    ov = {"people": [{"user_id": "p1", "name": "Emily", "calls": 3}, {"user_id": "p2", "calls": 1}], "team": {"calls": 4},
          "weeks": [{"week": "2026-W51", "calls": 4}]}
    out, _ = run({"op": "overview", "filter": {"people": ["p1", "p3"]}}, (200, ov))
    assert [p["id"] for p in out["people"]] == ["p1"] and out["team"] is None and out["weeks"] == []


def test_every_page_of_a_period_is_read_up_to_the_cap():
    def route(_m, path, _b):
        n = int(path.rsplit("cursor=", 1)[1]) if "cursor=" in path else 0
        return 200, {"items": [{"id": f"c{n}"}, {"id": f"c{n + 1}"}], "next_cursor": str(n + 1) if n < last else None}
    last = 2
    out, seen = run({"op": "calls", "all": True}, route)
    assert [i["id"] for i in out["items"]] == ["c0", "c1", "c2", "c3"] and out["capped"] is False and len(seen) == 3
    last = 99
    out, seen = run({"op": "calls", "all": True}, route)
    assert out["capped"] is True and len(seen) == TC.MAX_PAGES


def test_shared_with_me_uses_its_scope_and_is_quiet_on_an_older_server():
    out, seen = run({"op": "calls", "filter": {"scope": "shared"}}, (200, {"items": [{"id": "c1", "shared": True, "comment_count": 3}]}))
    assert "scope=shared" in seen[-1][1] and out["items"][0]["shared"] is True and out["items"][0]["comment_count"] == 3
    for code in (404, 422, 503):
        out, _ = run({"op": "calls", "filter": {"scope": "shared"}}, (code, {}))
        assert out["ok"] and out["off"] and out["items"] == []
    assert run({"op": "calls"}, (422, {}))[0]["ok"] is False


def test_a_call_tells_what_i_may_do_and_an_older_server_nothing():
    out, _ = run({"op": "call", "id": "c1"}, (200, CALL))
    assert out["call"]["access"]["can_comment"] is True and out["call"]["tasks"][0]["rev"] == 4 and out["call"]["owner_id"] == "p1"
    out, _ = run({"op": "call", "id": "c1"}, (200, {"id": "c1"}))
    assert out["call"]["access"] is None and out["call"]["comment_count"] == 0


def test_my_own_call_asks_for_its_parts_only_where_sharing_is_on():
    out, seen = run({"op": "sharing", "id": "c1"}, lambda m, p, b: (200, ME if p == "/v1/me" else CALL))
    assert out["ok"] and out["call"]["access"]["can_set"] and out["me"] == "u-me" and len(seen) == 2
    old = {"organizations": [{"id": "org-a", "kind": "team"}]}
    out, seen = run({"op": "sharing", "id": "c1"}, (200, old))
    assert out == {"ok": True, "off": True, "session": out["session"]} and len(seen) == 1
    out, _ = run({"op": "sharing", "id": "c1"}, lambda m, p, b: (200, ME) if p == "/v1/me" else (404, {}))
    assert out["ok"] and out["off"]


def test_a_read_is_quiet_where_the_server_has_no_sharing():
    for op in ("comments", "access"):
        for code in (404, 405, 503):
            out, _ = run({"op": op, "id": "c1"}, (code, {"detail": "call_sharing_not_enabled"}))
            assert out["ok"] and out["off"], (op, code)
        assert run({"op": op, "id": "c1"}, (500, {}))[0]["code"] == 500


def test_comments_are_read_and_written_by_the_contract():
    raw = {"id": "k1", "author": {"id": "p1", "name": "Emily"}, "text": "Good", "visible_to": "author", "mine": True,
           "anchor": {"kind": "moment", "at_s": 754}, "parent_id": None, "created_at": "2026-12-21T10:00:00Z", "edited_at": None}
    out, seen = run({"op": "comments", "id": "c1"}, (200, {"items": [raw, {"no": "id"}]}))
    assert seen[-1][1] == "/v1/calls/c1/comments?org_id=org-a"
    assert len(out["comments"]) == 1 and out["comments"][0]["anchor"] == {"kind": "moment", "at_s": 754}
    add = {"op": "comment_add", "id": "c1", "client_id": UID, "text": "  Good ", "visible_to": "author", "anchor": {"kind": "task", "ref": "t1"}}
    out, seen = run(add, (201, raw))
    assert out["comment"]["id"] == "k1"
    assert seen[-1] == ("POST", "/v1/calls/c1/comments?org_id=org-a",
                        {"client_id": UID, "text": "Good", "visible_to": "author", "anchor": {"kind": "task", "ref": "t1"}})
    _, seen = run(dict(add, parent_id="k0"), (200, raw))
    assert seen[-1][2] == {"client_id": UID, "text": "Good", "visible_to": "author", "parent_id": "k0"}
    _, seen = run({"op": "comment_edit", "id": "c1", "comment_id": "k1", "text": "Better"}, (200, raw))
    assert seen[-1] == ("PATCH", "/v1/calls/c1/comments/k1?org_id=org-a", {"text": "Better"})
    out, seen = run({"op": "comment_delete", "id": "c1", "comment_id": "k1"}, (204, None))
    assert out["ok"] and seen[-1] == ("DELETE", "/v1/calls/c1/comments/k1?org_id=org-a", None)


def test_a_bad_comment_never_reaches_the_server():
    ok = {"op": "comment_add", "id": "c1", "client_id": UID, "text": "x", "visible_to": "me"}
    for ch in ({"text": "  "}, {"text": "x" * 4001}, {"client_id": "1"}, {"visible_to": "world"}):
        out, seen = run(dict(ok, **ch), (201, {}))
        assert out["ok"] is False and seen == [], ch
    assert run(dict(ok, id="../x"), (201, {}))[1] == []
    assert run({"op": "comment_delete", "id": "c1", "comment_id": "a/b"}, (204, None))[1] == []


def test_a_write_says_what_went_wrong():
    add = {"op": "comment_add", "id": "c1", "client_id": UID, "text": "x", "visible_to": "me"}
    for why in ("comments_full", "items_full", "has_replies"):
        out, _ = run(add, (409, {"type": "conflict", "code": why, "detail": "words", "current": {"count": 500}}))
        assert out["error"] == why and "conflict" not in out
    out, _ = run(add, (409, {"code": "conflict", "current": {"rev": 5}}))
    assert out["conflict"]
    assert run(add, (404, {}))[0]["gone"] is True
    assert run(add, (503, {}))[0]["off"] is True
    assert run(add, (403, {"detail": "no"}))[0]["code"] == 403


ACCESS = {"rev": 3, "can_set": True, "is_private": False, "team_level": "none", "people": [
    {"user_id": "p1", "name": "Emily", "level": "edit", "reason": "author", "locked": True},
    {"user_id": "u-me", "name": "Mike", "level": "comment", "reason": "lead", "locked": True},
    {"user_id": "p2", "name": "James", "level": "open", "reason": "granted", "locked": False}],
    "candidates": [{"user_id": "p3", "name": "Sarah"}]}


def test_access_is_read_saved_whole_and_a_stale_save_brings_the_current_one():
    out, _ = run({"op": "access", "id": "c1"}, (200, ACCESS))
    assert [p["reason"] for p in out["access"]["people"]] == ["author", "lead", "granted"] and out["access"]["rev"] == 3
    put = {"op": "access_set", "id": "c1", "rev": 3, "team_level": "open", "people": [{"id": "p2", "level": "none"}, {"id": "p3", "level": "comment"}]}
    out, seen = run(put, (200, dict(ACCESS, rev=4)))
    assert out["access"]["rev"] == 4
    assert seen[-1] == ("PUT", "/v1/calls/c1/access?org_id=org-a", {"rev": 3, "team_level": "open", "people": [{"user_id": "p3", "level": "comment"}]})
    out, _ = run(put, (409, {"detail": "conflict", "current": dict(ACCESS, rev=9)}))
    assert out["ok"] is False and out["conflict"] and out["current"]["rev"] == 9
    assert run(dict(put, people=[{"id": f"p{i}", "level": "open"} for i in range(51)]), (200, ACCESS))[1] == []


def test_items_are_changed_and_added_by_an_editor():
    item = {"id": "t1", "text": "Send it", "assignee": "Emily", "due_date": "2027-01-15", "status": "open", "rev": 5}
    out, seen = run({"op": "item_edit", "id": "c1", "item": "t1", "rev": 4, "changes": {"text": " Send it ", "assignee": "", "status": "done"}}, (200, item))
    assert seen[-1] == ("PATCH", "/v1/calls/c1/items/t1?org_id=org-a", {"rev": 4, "text": "Send it", "assignee": None, "status": "done"})
    assert out["item"] == {"id": "t1", "text": "Send it", "who": "Emily", "status": "open", "due": "2027-01-15", "rev": 5}
    out, _ = run({"op": "item_edit", "id": "c1", "item": "t1", "rev": 4, "changes": {"text": "x"}}, (409, {"current": item}))
    assert out["conflict"] and out["current"]["rev"] == 5
    assert run({"op": "item_edit", "id": "c1", "item": "t1", "rev": 4, "changes": {}}, (200, item))[1] == []
    out, seen = run({"op": "item_add", "id": "c1", "kind": "risk", "client_id": UID, "text": "Late", "assignee": ""}, (201, {"id": "r1", "text": "Late", "rev": 1}))
    assert seen[-1][2] == {"client_id": UID, "kind": "risk", "text": "Late"} and out["item"]["id"] == "r1"


def test_every_step_is_one_the_module_takes():
    assert set(SH.OPS) <= set(TC.OPS)
    rust = (Path(__file__).resolve().parents[3] / "win/app/src-tauri/src/server.rs").read_text(encoding="utf-8")
    assert all(f'"{op}"' in rust for op in TC.OPS)
