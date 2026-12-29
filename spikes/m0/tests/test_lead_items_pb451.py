"""PB-451 (parity E7, M20): a team lead's tasks and comments on a member's call on Windows, over livetips_m0.lead_items.
Ported from the Mac's CoreChecks leadItemsPB330 (LeadItems.swift): the paths, the parse, the draft and the body, what a
POST and a PATCH came to, the rights, the stale merge, the owner's switch. Fake HTTP only. Synthetic data: Mike, Emily."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import lead_items as LI  # noqa: E402
from livetips_m0 import team_settings as TS  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402
from livetips_m0 import team_calls as TC  # noqa: E402

CALL = "33333333-3333-3333-3333-333333333333"
ORG = "77777777-7777-7777-7777-777777777777"
ME = {"user": {"id": "u-emily", "email": "emily@example.com"}, "organizations": []}


def item(**o):
    base = {"id": "li-1", "kind": "task", "task_id": None, "text": "Book the pilot kickoff", "assignee": "Mike", "due_date": "2026-12-30",
            "status": "open", "state": "active", "author": {"user_id": "u-emily", "name": "Emily"}, "created_at": "2026-12-23T09:00:00Z",
            "rev": 2, "can_edit": True, "can_decline": False}
    base.update(o)
    return base


def answer(enabled=True, can_add=True, items=None):
    return {"enabled": enabled, "can_add": can_add, "items": items if items is not None else [
        item(), item(id="li-2", kind="comment", task_id="t-1", text="Please add the date", state="declined", can_decline=True, due_date=None),
        item(id="li-3", kind="comment", task_id="gone-task", text="Old comment", can_edit=False),
        {"id": "li-4", "kind": "note", "text": "an unknown kind is skipped"}]}


class Fake:
    def __init__(self, route):
        self.route, self.seen = route, []

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        o = json.loads(body) if body else None
        self.seen.append((method, path, o))
        code, a = self.route(method, path, o)
        return code, b"" if a is None else json.dumps(a).encode(), {}


def run(req, route):
    f = Fake(route)
    out = SS.run_step(dict(req, org=ORG, session={"refresh_token": "r1"}), "https://api.example.test", "test", TC.step, http=f)
    out.pop("session", None)                                       # the turned-over session is the shell's, not the page's
    return out, f.seen


def server(list_code=200, list_body=None, write=None):
    def route(m, p, o):
        if p == "/v1/me":
            return 200, ME
        if p.startswith("/v1/calls/") and "/lead-items" in p and m == "GET":
            return list_code, list_body if list_body is not None else answer()
        return write(m, p, o) if write else (200, None)
    return route


# --- 1) the list: parse, hidden on any failure --------------------------------------------------------------------------

def test_the_list_parses_kinds_states_and_skips_an_unknown_kind():
    l = LI.list_of(answer(), "u-emily")
    assert [i["id"] for i in l["items"]] == ["li-1", "li-2", "li-3"]
    assert l["enabled"] and l["can_add"] and l["offers_add"]
    t1, c2 = l["items"][0], l["items"][1]
    assert t1["kind"] == "task" and t1["task_id"] is None and t1["assignee"] == "Mike" and t1["due_date"] == "2026-12-30" and t1["rev"] == 2
    assert c2["kind"] == "comment" and c2["task_id"] == "t-1" and c2["state"] == "declined" and c2["due_date"] == ""
    assert t1["author"] == {"user_id": "u-emily", "name": "Emily"}


def test_no_flags_or_no_right_means_no_add():
    assert LI.list_of(answer(enabled=False), "u")["offers_add"] is False
    assert LI.list_of(answer(can_add=False), "u")["offers_add"] is False
    assert LI.list_of({"items": []}, "u")["offers_add"] is False
    assert LI.list_of("x", "u") is None and LI.list_of({"items": "x"}, "u") is None


def test_an_older_server_a_call_not_seen_or_a_bad_answer_hides_the_controls_without_an_error():
    for code in (404, 405, 403, 410, 422):
        out, _ = run({"op": "lead_list", "id": CALL}, server(list_code=code, list_body={"detail": "x"}))
        assert out == {"ok": True, "off": True}, code


def test_a_failing_server_is_an_error_the_window_keeps_what_it_had():
    out, _ = run({"op": "lead_list", "id": CALL}, server(list_code=503, list_body={"detail": "down"}))
    assert out["ok"] is False and out["code"] == 503


def test_the_list_step_reads_the_call_with_the_org_and_gives_my_rights():
    out, seen = run({"op": "lead_list", "id": CALL}, server())
    assert ("GET", f"/v1/calls/{CALL}/lead-items?org_id={ORG}", None) in seen
    assert out["ok"] and out["list"]["offers_add"] and out["me"] == "u-emily"
    t1, c2, c3 = out["list"]["items"]
    assert t1["rights"] == {"text": True, "fields": True, "tick": False, "decline": False}
    assert c2["rights"] == {"text": True, "fields": False, "tick": False, "decline": True}      # my own comment
    assert c3["rights"] == {"text": False, "fields": False, "tick": False, "decline": False}


# --- 2) paths and ids ----------------------------------------------------------------------------------------------------

def test_only_a_server_id_goes_into_the_path():
    assert LI.path(CALL, ORG) == f"/v1/calls/{CALL}/lead-items?org_id={ORG}"
    assert LI.path(CALL, "") == f"/v1/calls/{CALL}/lead-items" and LI.path(CALL, "org-a") == f"/v1/calls/{CALL}/lead-items"
    assert LI.path("../x", "") is None and LI.path("", "") is None and LI.item_path(CALL, "a/b", "") is None
    assert LI.item_path(CALL, "li-1", "") == f"/v1/calls/{CALL}/lead-items/li-1"
    assert LI.safe_id("abc-123") and not LI.safe_id("é1") and not LI.safe_id("a" * 65) and not LI.safe_id("a b")
    out, seen = run({"op": "lead_list", "id": "../x"}, server())
    assert out["ok"] is False and not seen


# --- 3) a draft and its body ---------------------------------------------------------------------------------------------

def test_a_task_draft_is_trimmed_and_a_comment_carries_its_task():
    d = LI.draft({"kind": "task", "text": "  Send the deck  ", "assignee": " Mike ", "due_date": "2026-12-31", "client_id": "draft-1"})
    assert LI.post_body(d) == {"id": "draft-1", "kind": "task", "text": "Send the deck", "assignee": "Mike", "due_date": "2026-12-31"}
    assert LI.draft({"kind": "task", "text": "x", "due_date": "Friday", "client_id": "d2"})["due_date"] == ""
    assert LI.draft({"kind": "task", "text": "   ", "client_id": "d"}) is None
    assert LI.draft({"kind": "comment", "text": "ok", "client_id": "d"}) is None
    assert LI.draft({"kind": "comment", "text": "ok", "task_id": "tasks/1", "client_id": "d"}) is None
    c = LI.draft({"kind": "comment", "text": "Looks good", "task_id": "t-1", "assignee": "Mike", "due_date": "2026-12-31", "client_id": "c-9"})
    assert LI.post_body(c) == {"id": "c-9", "kind": "comment", "text": "Looks good", "task_id": "t-1"}
    assert LI.draft({"kind": "task", "text": "x" * 5000, "client_id": "d"})["text"] == "x" * 4000
    assert LI.draft({"kind": "task", "text": "x", "client_id": "bad id"}) is None


def test_a_post_sends_the_clients_id_and_returns_the_item_with_my_rights():
    def write(m, p, o):
        assert m == "POST" and p == f"/v1/calls/{CALL}/lead-items?org_id={ORG}"
        return 201, item(id=o["id"], text=o["text"])
    out, seen = run({"op": "lead_add", "id": CALL, "kind": "task", "text": "Send the deck", "client_id": "draft-1"}, server(write=write))
    assert out["ok"] and out["item"]["id"] == "draft-1" and out["item"]["rights"]["text"] is True
    assert ("POST", f"/v1/calls/{CALL}/lead-items?org_id={ORG}", {"id": "draft-1", "kind": "task", "text": "Send the deck"}) in seen


def test_what_a_post_came_to():
    ok = LI.sent_post(201, item())
    assert ok["state"] == "done" and ok["item"]["id"] == "li-1"
    assert LI.sent_post(200, None)["state"] == "done" and LI.sent_post(200, None)["item"] is None
    # a 409 is the call's limit unless it carries the item itself: the text must stay
    assert LI.sent_post(409, {"code": "lead_items_full"}) == {"state": "refused", "code": 409}
    assert LI.sent_post(409, item())["state"] == "done"
    assert LI.sent_post(403, {"type": "https://x/problems/lead_items_off"})["state"] == "off"
    assert LI.sent_post(403, {"detail": "lead_items_off"})["state"] == "off"
    assert LI.sent_post(403, {"detail": "no"}) == {"state": "refused", "code": 403}
    for c in (408, 429, 500, 503):
        assert LI.sent_post(c, None)["state"] == "later"
    assert LI.sent_post(400, None) == {"state": "refused", "code": 400}


def test_the_window_gets_off_later_and_refused_as_flags():
    out, _ = run({"op": "lead_add", "id": CALL, "kind": "task", "text": "a", "client_id": "d1"}, server(write=lambda *_: (403, {"code": "lead_items_off"})))
    assert out["ok"] is False and out["off"] is True
    out, _ = run({"op": "lead_add", "id": CALL, "kind": "task", "text": "a", "client_id": "d1"}, server(write=lambda *_: (429, None)))
    assert out["ok"] is False and out["later"] is True
    out, _ = run({"op": "lead_add", "id": CALL, "kind": "task", "text": "a", "client_id": "d1"}, server(write=lambda *_: (400, None)))
    assert out["ok"] is False and out["refused"] == 400
    out, seen = run({"op": "lead_add", "id": CALL, "kind": "comment", "text": "a", "client_id": "d1"}, server())
    assert out == {"ok": False, "error": "invalid"} and not seen


# --- 4) rights, the PATCH body, the stale merge --------------------------------------------------------------------------

def test_rights_follow_the_servers_flags_and_never_widen_them():
    t = LI.parse_item(item(can_edit=True, can_decline=True, author={"user_id": "u-mike", "name": "Mike"}))
    assert LI.rights(t, "u-emily") == {"text": True, "fields": True, "tick": True, "decline": True}
    mine = LI.parse_item(item(kind="comment", task_id="t", can_edit=True))
    other = LI.parse_item(item(kind="comment", task_id="t", can_edit=True, author={"user_id": "u-mike", "name": "Mike"}))
    assert LI.rights(mine, "u-emily")["text"] and not LI.rights(other, "u-emily")["text"] and not LI.rights(mine, "")["text"]
    assert LI.rights(mine, "U-EMILY")["text"]                                            # an id in another case
    assert LI.rights(LI.parse_item(item(can_edit=False)), "u-emily") == {"text": False, "fields": False, "tick": False, "decline": False}


def test_the_patch_carries_the_rev_and_only_what_is_allowed():
    t = LI.parse_item(item(can_edit=True, can_decline=False))
    assert LI.patch_body(t, {"text": " New text ", "assignee": "Emily", "due_date": "", "status": "done", "state": "declined"}, "u-emily") == {
        "rev": 2, "text": "New text", "assignee": "Emily", "due_date": None}          # no tick or decline without can_decline; no date is null
    assert LI.patch_body(t, {"text": "Book the pilot kickoff"}, "u-emily") is None       # nothing changed
    assert LI.patch_body(t, {"due_date": "Friday"}, "u-emily") is None
    owner = LI.parse_item(item(can_edit=False, can_decline=True))
    assert LI.patch_body(owner, {"text": "x", "status": "done", "state": "declined"}, "u-mike") == {"rev": 2, "status": "done", "state": "declined"}
    assert LI.patch_body(owner, {"status": "weird"}, "u-mike") is None


def test_the_edit_step_reads_the_item_for_its_rights_then_patches():
    def write(m, p, o):
        assert m == "PATCH" and p == f"/v1/calls/{CALL}/lead-items/li-1?org_id={ORG}" and o == {"rev": 2, "text": "Book the kickoff"}
        return 200, item(text="Book the kickoff", rev=3)
    out, _ = run({"op": "lead_edit", "id": CALL, "item": "li-1", "changes": {"text": "Book the kickoff"}}, server(write=write))
    assert out["ok"] and out["item"]["rev"] == 3 and out["item"]["text"] == "Book the kickoff"
    out, seen = run({"op": "lead_edit", "id": CALL, "item": "li-3", "changes": {"text": "x"}}, server())       # not allowed to change it
    assert out == {"ok": False, "error": "invalid"} and not [s for s in seen if s[0] == "PATCH"]
    out, _ = run({"op": "lead_edit", "id": CALL, "item": "nope", "changes": {"text": "x"}}, server())
    assert out["ok"] is False and out["gone"] is True


def test_a_stale_rev_gives_the_servers_item_merged_with_what_was_shown():
    local = LI.parse_item(item(text="Book the pilot kickoff", assignee="Mike"))
    cur = {"id": "li-1", "kind": "task", "status": "done", "state": "active", "rev": 5, "due_date": "2026-12-31"}
    s = LI.sent_patch(409, {"current": cur})
    assert s["state"] == "stale"
    m = LI.merged(s["item"], local)
    assert m["rev"] == 5 and m["status"] == "done" and m["text"] == "Book the pilot kickoff" and m["assignee"] == "Mike" and m["author"]["name"] == "Emily"
    assert LI.sent_patch(200, item())["state"] == "done" and LI.sent_patch(403, {"code": "lead_items_off"})["state"] == "off"
    assert LI.sent_patch(404, None) == {"state": "refused", "code": 404}


def test_the_edit_step_tells_a_stale_item_and_keeps_the_page_in_step():
    cur = {"id": "li-1", "kind": "task", "status": "open", "state": "active", "rev": 7}
    out, _ = run({"op": "lead_edit", "id": CALL, "item": "li-1", "changes": {"text": "x"}}, server(write=lambda *_: (409, {"current": cur})))
    assert out["ok"] is False and out["stale"] is True and out["item"]["rev"] == 7 and out["item"]["text"] == "Book the pilot kickoff"


# --- 5) which task a comment is on, and the owner's switch ---------------------------------------------------------------

def test_a_comment_button_needs_a_real_server_task_id():
    assert LI.task_id({"id": "t1"}, 0) == "t1"
    assert LI.task_id({"id": "tasks-2"}, 2) is None and LI.task_id({"id": "a/b"}, 0) is None and LI.task_id({}, 0) is None


def test_the_switch_is_for_the_owner_of_a_team_organization_and_only_where_the_server_has_the_key():
    assert LI.owns_switch({"kind": "team", "org_role": "owner"}) and not LI.owns_switch({"kind": "team", "org_role": "admin"})
    assert not LI.owns_switch({"kind": "personal", "org_role": "owner"}) and not LI.owns_switch(None)
    assert LI.policy_on({"lead_items": True}) is True and LI.policy_on({"lead_items": False}) is False
    assert LI.policy_on({"policy": "off"}) is None and LI.policy_on("x") is None            # an older server: no row
    assert LI.POLICY_KEY == "lead_items" and LI.OFF_CODE == "lead_items_off"


# --- 6) Settings > Team: the owner's switch ----------------------------------------------------------------------------------

class PolicyApi:
    def __init__(self, role="owner", kind="team", policy=None, code=200):
        g = {"id": ORG, "name": "Acme", "kind": kind, "org_role": role, "plan": "team", "flags": {"teams": True}}
        self.me = {"user": {"id": "u1"}, "organizations": [g]}
        self.policy, self.code, self.sent = {"policy": "off", "lead_items": True} if policy is None else policy, code, []

    def call(self, method, path, body=None, **kw):
        self.sent.append((method, path, json.loads(body) if body else None))
        if path == "/v1/me":
            return 200, json.dumps(self.me).encode()
        if path.endswith("/policy"):
            if method == "PATCH":
                self.policy = {**self.policy, **json.loads(body)}
            return self.code, json.dumps(self.policy).encode()
        return 404, b"{}"


def test_the_owner_sees_the_switch_and_reads_the_servers_value():
    api = PolicyApi()
    out = TS.step_of(api, {"op": "lead_items", "org": ORG})
    assert out == {"ok": True, "shown": True, "on": True} and ("GET", f"/v1/orgs/{ORG}/policy", None) in api.sent
    assert TS.step_of(PolicyApi(policy={"lead_items": False}), {"op": "lead_items", "org": ORG})["on"] is False


def test_no_switch_for_an_admin_a_personal_space_or_a_server_without_the_key():
    for api in (PolicyApi(role="admin"), PolicyApi(kind="personal")):
        out = TS.step_of(api, {"op": "lead_items", "org": ORG})
        assert out["ok"] is False and not [s for s in api.sent if s[1].endswith("/policy")]
    assert TS.step_of(PolicyApi(policy={"policy": "off"}), {"op": "lead_items", "org": ORG}) == {"ok": True, "shown": False, "on": False}
    assert TS.step_of(PolicyApi(code=404), {"op": "lead_items", "org": ORG})["shown"] is False


def test_the_switch_is_sent_as_a_policy_patch_and_moves_only_when_the_server_took_it():
    api = PolicyApi()
    out = TS.step_of(api, {"op": "set_lead_items", "org": ORG, "on": False})
    assert out == {"ok": True, "shown": True, "on": False} and ("PATCH", f"/v1/orgs/{ORG}/policy", {"lead_items": False}) in api.sent
    assert TS.step_of(api, {"op": "set_lead_items", "org": ORG, "on": "no"})["error"] == "bad_value"
    refused = PolicyApi(code=403)
    out = TS.step_of(refused, {"op": "set_lead_items", "org": ORG, "on": False})
    assert out["ok"] is False and out["code"] == 403
    admin = PolicyApi(role="admin")
    assert TS.step_of(admin, {"op": "set_lead_items", "org": ORG, "on": False})["error"] == "not_allowed" and not [s for s in admin.sent if s[0] == "PATCH"]
