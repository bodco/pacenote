"""Windows parity G4: an organization project's link, shared card and registers in the core (livetips_m0.org_projects),
the Mac's OrgViews, OrgProjectCard and OrgRegisters. Fake HTTP only: nothing reaches a server."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import org_projects as OP  # noqa: E402
from livetips_m0 import projects  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402

SESSION = {"refresh_token": "r1", "email": "mike@example.com"}
ME = {"user": {"id": "U-ME", "email": "mike@example.com"}, "default_org_id": "org-p", "organizations": [
    {"id": "org-p", "kind": "personal", "name": "Mike"},
    {"id": "ORG-A", "kind": "team", "name": "Northwind", "flags": {"org_projects": True}, "policy": {"allow_private_calls": False}}]}
LIST = [{"id": "OP-1", "name": "Website", "member_ids": ["u-me", "u-1"]}, {"id": "op-2", "name": "Archive", "archived": True, "member_ids": ["u-me"]},
        {"id": "op-3", "name": "Not mine", "member_ids": ["u-1"]}]
CARD = {"id": "op-1", "org_id": "org-a", "name": "Website", "card": {
    "description": "A site", "goal": "Launch", "client": {"name": "Contoso", "site": "contoso.example"},
    "people": [{"name": "Emily", "role": "CTO", "side": "client"}], "glossary": [{"term": "SLA"}], "rules": ["Be brief"],
    "languages": ["en"], "audience": "client", "version": "3", "updated_by": {"id": "u-1", "name": "Emily"}},
    "people": [{"user_id": "U-1", "name": "Emily"}, {"user_id": "u-me", "name": "Mike"}]}


class Fake:
    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.seen.append((method, path, json.loads(body) if body else None, headers.get("If-Match")))
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        for (m, pre), ans in self.routes.items():
            if m == method and path == pre:
                a = ans.pop(0) if isinstance(ans, list) and ans and isinstance(ans[0], tuple) else ans
                return a[0], json.dumps(a[1]).encode(), {}
        return 404, b"{}", {}


def setup(tmp, **extra):
    reg = projects.Registry(tmp)
    p = reg.add("Northwind", str(tmp / "nw"))
    p.update(extra)
    reg.save()
    return p["slug"]


def run(tmp, req, routes):
    f = Fake(routes)
    out = SS.run_step(dict(req, session=SESSION), "https://api.example.test", "test", lambda a, r: OP.step(a, r, tmp), http=f)
    return out, f


R = {("GET", "/v1/me"): (200, ME), ("GET", "/v1/orgs/org-a/projects"): (200, LIST)}


def test_the_section_lists_only_the_org_projects_i_am_on_and_where_new_calls_go(tmp_path):
    slug = setup(tmp_path)
    out, _ = run(tmp_path, {"op": "section", "slug": slug}, R)
    assert out["has_orgs"] and out["target"]["id"] == "org-p" and out["link"] is None
    assert out["linkable"] == [{"id": "org-a", "name": "Northwind", "projects": [{"id": "op-1", "name": "Website"}], "loaded": True}]


def test_linking_checks_the_server_list_turns_the_sync_on_and_unlinking_keeps_it(tmp_path):
    slug = setup(tmp_path)
    out, _ = run(tmp_path, {"op": "link", "slug": slug, "org": "org-a", "id": "op-3"}, R)
    assert (out["ok"], out["error"]) == (False, "not_on_project")
    out, _ = run(tmp_path, {"op": "link", "slug": slug, "org": "org-a", "id": "OP-1"}, R)
    p = projects.Registry(tmp_path).by_slug(slug)
    assert (p["orgProjectID"], p["orgProjectOrg"], p["orgProjectName"], p["serverSync"]) == ("op-1", "org-a", "Website", True)
    assert out["target"]["id"] == "org-a" and out["link"]["known"]
    run(tmp_path, {"op": "link", "slug": slug, "id": ""}, R)
    p = projects.Registry(tmp_path).by_slug(slug)
    assert p["orgProjectID"] == "" and p["serverSync"] is True


def test_private_by_default_is_refused_where_the_org_does_not_allow_it(tmp_path):
    slug = setup(tmp_path, orgProjectID="op-1", orgProjectOrg="org-a")
    out, _ = run(tmp_path, {"op": "private", "slug": slug, "on": True}, R)
    assert out["error"] == "private_off" and out["org"] == "Northwind"
    slug2 = setup(tmp_path / "b")
    out, _ = run(tmp_path / "b", {"op": "private", "slug": slug2, "on": True}, R)
    assert out["ok"] and out["private"] is True


def test_the_card_saves_only_changed_fields_with_if_match(tmp_path):
    slug = setup(tmp_path, orgProjectID="op-1", orgProjectOrg="org-a")
    routes = {("GET", "/v1/orgs/org-a/projects/op-1"): (200, CARD),
              ("PATCH", "/v1/orgs/org-a/projects/op-1/card"): (200, dict(CARD, changed=["goal"]))}
    out, _ = run(tmp_path, {"op": "card", "slug": slug}, routes)
    b = out["shared"]
    assert b["version"] == "3" and b["card"]["client_name"] == "Contoso" and b["members"][0] == {"id": "u-1", "name": "Emily"}
    draft = dict(b["card"], goal="Launch in May", description="A" * 3000)
    out, f = run(tmp_path, {"op": "card_save", "slug": slug, "base": b, "draft": draft}, routes)
    patch = [s for s in f.seen if s[0] == "PATCH"][0]
    assert patch[2] == {"goal": "Launch in May", "description": "A" * 2000} and patch[3] == '"3"'
    assert out["outcome"] == "saved"


def test_a_newer_card_keeps_my_edits_field_by_field_and_names_the_conflicts(tmp_path):
    slug = setup(tmp_path, orgProjectID="op-1", orgProjectOrg="org-a")
    newer = json.loads(json.dumps(CARD))
    newer["card"].update(goal="Ship", version="4", rules=["Be kind"])
    routes = {("GET", "/v1/orgs/org-a/projects/op-1"): (200, newer), ("PATCH", "/v1/orgs/org-a/projects/op-1/card"): (409, {})}
    b = OP.parse_shared(CARD)
    draft = dict(b["card"], goal="Launch in May", description="New")
    out, _ = run(tmp_path, {"op": "card_save", "slug": slug, "base": b, "draft": draft}, routes)
    assert out["outcome"] == "newer" and out["conflicts"] == ["goal"]
    assert out["draft"]["goal"] == "Launch in May" and out["draft"]["description"] == "New" and out["draft"]["rules"] == ["Be kind"]
    assert out["shared"]["version"] == "4"


def test_registers_add_only_my_colleagues_items_and_a_change_goes_with_its_rev(tmp_path):
    slug = setup(tmp_path, orgProjectID="op-1", orgProjectOrg="org-a")
    items = [{"kind": "task", "id": "T1", "text": "Send the deck", "assignee": "Emily", "status": "open", "rev": 2, "can_edit": True,
              "call_author": {"id": "u-1", "name": "Emily"}, "call_date": "2026-12-20T10:00:00Z", "due_date": "2026-12-24T00:00:00Z"},
             {"kind": "decision", "id": "d1", "text": "Go", "status": "made", "mine": True},
             {"kind": "risk", "id": "r1", "text": " ", "status": "open"}]
    routes = {**R, ("GET", "/v1/orgs/org-a/projects/op-1/registers"): (200, items), ("GET", "/v1/orgs/org-a/projects/op-1"): (200, CARD),
                        ("PATCH", "/v1/orgs/org-a/projects/op-1/registers/task/t1"): (200, {"rev": 3, "changed": ["status", "due_date"]}),
                        ("DELETE", "/v1/orgs/org-a/projects/op-1/registers/task/t1"): (204, {})}
    out, _ = run(tmp_path, {"op": "registers", "slug": slug}, routes)
    assert [i["id"] for i in out["items"]] == ["t1"] and out["items"][0]["due"] == "2026-12-24" and out["me"] == "u-me"
    i = out["items"][0]
    out, f = run(tmp_path, {"op": "register_change", "slug": slug, "item": i, "change": {"status": "done", "due": "", "owner": None},
                            "me": "u-me"}, routes)
    patch = [s for s in f.seen if s[0] == "PATCH"][0]
    assert patch[2] == {"status": "done", "due_date": None} and patch[3] == '"2"'
    assert out["outcome"] == "saved" and out["item"]["status"] == "done" and out["item"]["rev"] == 3 and out["item"]["edited_by"] == "u-me"
    out, _ = run(tmp_path, {"op": "register_delete", "slug": slug, "item": i}, routes)
    assert out["outcome"] == "saved"


def test_a_decision_takes_only_its_status_and_outcomes_are_the_macs():
    d = {"kind": "decision", "id": "d", "status": "made", "due": "", "owner_user_id": ""}
    assert OP.item_patch(d, {"status": "proposed", "due": "2026-12-01", "owner": "u"}) == {"status": "proposed"}
    assert OP.item_patch(d, {"status": "nonsense"}) == {}
    assert OP.outcome(428, b"{}") == "newer" and OP.outcome(403, b'{"type": "x/plan"}') == "plan"
    assert OP.outcome(403, b"{}") == "read_only" and OP.outcome(422, b"{}") == "invalid" and OP.problem_key(404, b"{}") == "orgcard.err.gone"


def test_an_unlinked_project_has_no_card_and_an_unknown_one_nothing(tmp_path):
    slug = setup(tmp_path)
    out, f = run(tmp_path, {"op": "card", "slug": slug}, R)
    assert out == {"ok": False, "error": "not_linked"}
    out, f = run(tmp_path, {"op": "card", "slug": "nope"}, R)
    assert out["error"] == "unknown_project" and f.seen == []
