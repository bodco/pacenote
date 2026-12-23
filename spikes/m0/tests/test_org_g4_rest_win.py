"""Windows parity G4, the rest: move a project to another organization, "Copy from this PC", the card's "changed since
your last prep" line, the organization project's context (state, sources, index, history) and the Company playbook's
copy (livetips_m0.org_projects, org_context, company_sync). Fake HTTP only: nothing reaches a server."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import call_sync as CSY  # noqa: E402
from livetips_m0 import company_sync as PB  # noqa: E402
from livetips_m0 import org_context as OC  # noqa: E402
from livetips_m0 import org_projects as OP  # noqa: E402
from livetips_m0 import projects  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402


def uid(n: int) -> str:
    """A server-shaped id built here, so no literal id sits in the repo."""
    return "{:08x}-0000-4000-8000-{:012x}".format(n, n)


ME_ID, EMILY = uid(1), uid(2)
PERS, ORG_A, ORG_B = uid(10), uid(11), uid(12)
SESSION = {"refresh_token": "r1", "email": "mike@example.com", "user_id": ME_ID.replace("-", "")}
ME = {"user": {"id": ME_ID, "email": "mike@example.com"}, "default_org_id": PERS, "organizations": [
    {"id": PERS, "kind": "personal", "name": "Mike"},
    {"id": ORG_A, "kind": "team", "name": "Northwind", "role": "member", "flags": {"org_projects": True}},
    {"id": ORG_B, "kind": "team", "name": "Contoso", "role": "admin", "flags": {"org_projects": True}}]}


class Fake:
    """Routes by (method, path with query); a list answers once per item; an exception in it is raised (no network)."""

    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.seen.append((method, path, json.loads(body) if body else None, dict(headers)))
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        ans = self.routes.get((method, path))
        if ans is None:
            return 404, b"{}", {}
        if isinstance(ans, list):
            ans = ans.pop(0) if len(ans) > 1 else ans[0]
        if isinstance(ans, Exception):
            raise ans
        code, o = ans[0], ans[1]
        hdr = ans[2] if len(ans) > 2 else {}
        return code, (o if isinstance(o, bytes) else json.dumps(o).encode()), hdr


def run(tmp, req, routes, handler=None):
    f = Fake(routes)
    h = handler or (lambda a, r: OP.step(a, r, tmp))
    return SS.run_step(dict(req, session=SESSION), "https://api.example.test", "test", h, http=f), f


def project(tmp, **extra):
    reg = projects.Registry(tmp)
    p = reg.add("Northwind", str(tmp / "nw"))
    p.update(extra)
    reg.save()
    return p


def call(tmp, name, **st):
    live = tmp / "nw" / "live"
    live.mkdir(parents=True, exist_ok=True)
    t = live / name
    t.write_text("# call\n", encoding="utf-8")
    s = CSY.new_state()
    s.update(st)
    CSY.save_state(s, CSY.state_path(str(t)))
    return t


def state_of(t):
    return CSY.load_state(CSY.state_path(str(t)))


def q(org):
    return "/v1/projects?org_id=" + org


# ---------------------------------------------------------------- move

def move_routes(post_a=(200, {"id": "sp-a"})):
    return {("GET", "/v1/me"): (200, ME),
            ("GET", q(PERS)): (200, [{"id": "sp-p", "local_slug": "other"}]),
            ("GET", q(ORG_A)): (200, [{"id": "sp-a", "local_slug": "nw"}]),
            ("GET", q(ORG_B)): (200, []),
            ("POST", "/v1/projects/sp-a/move"): post_a,
            ("GET", "/v1/calls/c-3?org_id=" + ORG_B): (200, {"owner_id": EMILY})}


def test_move_sends_the_project_to_the_target_and_my_calls_follow(tmp_path):
    p = project(tmp_path, orgID=ORG_A, orgProjectID="op-1", orgProjectOrg=ORG_A, orgProjectName="Website")
    CSY._write_project_ids(tmp_path, {CSY.project_key("mike@example.com", ORG_A, False, "nw", ""): "sp-a",
                                      CSY.project_key("mike@example.com", ORG_A, False, "nw", "op-1"): "sp-a2",
                                      "mike@example.com|keep|other": "x"})
    mine = call(tmp_path, "2026-12-01-1000-northwind.md", callID="c-1", orgID=ORG_A, ownerID=ME_ID)
    theirs = call(tmp_path, "2026-12-02-1000-northwind.md", callID="c-2", orgID=ORG_A, ownerID=EMILY)
    unknown = call(tmp_path, "2026-12-03-1000-northwind.md", callID="c-3", orgID=ORG_A)
    local = call(tmp_path, "2026-12-04-1000-northwind.md")
    out, f = run(tmp_path, {"op": "move", "slug": p["slug"], "org": ORG_B}, move_routes())
    assert out["outcome"] == "moved" and out["resync"] == [mine.name]
    assert [x[:3] for x in f.seen if x[1].endswith("/move")] == [("POST", "/v1/projects/sp-a/move", {"org_id": ORG_B})]
    assert state_of(mine)["orgID"] == ORG_B and state_of(theirs)["orgID"] == ORG_A and state_of(unknown)["orgID"] == ORG_A
    assert state_of(local)["orgID"] == ""
    assert CSY._read_project_ids(tmp_path) == {"mike@example.com|keep|other": "x"}
    q2 = projects.Registry(tmp_path).by_slug(p["slug"])
    assert q2["orgID"] == ORG_B and q2["orgProjectID"] == "" and q2["orgProjectOrg"] == ""


def test_a_refused_move_changes_nothing_on_this_pc(tmp_path):
    p = project(tmp_path, orgID=ORG_A)
    mine = call(tmp_path, "2026-12-01-1000-northwind.md", callID="c-1", orgID=ORG_A, ownerID=ME_ID)
    out, _ = run(tmp_path, {"op": "move", "slug": p["slug"], "org": ORG_B},
                 move_routes(post_a=(403, {"status": 403, "title": "Forbidden", "detail": "Only an owner can move it"})))
    assert out["ok"] and out["outcome"] == "failed" and out["code"] == 403 and "owner" in out["error"]
    assert state_of(mine)["orgID"] == ORG_A and projects.Registry(tmp_path).by_slug(p["slug"])["orgID"] == ORG_A


def test_a_move_without_network_changes_nothing_and_an_interrupted_one_finishes_on_the_next_try(tmp_path):
    p = project(tmp_path, orgID=ORG_A)
    mine = call(tmp_path, "2026-12-01-1000-northwind.md", callID="c-1", orgID=ORG_A, ownerID=ME_ID)
    out, _ = run(tmp_path, {"op": "move", "slug": p["slug"], "org": ORG_B}, move_routes(post_a=CSY.Offline("down")))
    assert out.get("offline") and state_of(mine)["orgID"] == ORG_A
    assert projects.Registry(tmp_path).by_slug(p["slug"])["orgID"] == ORG_A
    # the server moved it before the line dropped: the other organizations no longer list it, the PC catches up
    r = move_routes()
    r[("GET", q(ORG_A))] = (200, [])
    out, f = run(tmp_path, {"op": "move", "slug": p["slug"], "org": ORG_B}, r)
    assert out["outcome"] == "moved" and not [x for x in f.seen if x[1].endswith("/move")]
    assert state_of(mine)["orgID"] == ORG_B


def test_a_move_to_an_organization_i_am_not_in_is_refused_before_any_request(tmp_path):
    p = project(tmp_path, orgID=ORG_A)
    out, f = run(tmp_path, {"op": "move", "slug": p["slug"], "org": uid(99)}, move_routes())
    assert out["outcome"] == "failed" and out["code"] == 404
    assert [x[1] for x in f.seen if x[1] != "/v1/auth/refresh"] == ["/v1/me"]


# ---------------------------------------------------------------- card: copy from this PC, changed since my last prep

def test_copy_from_this_pc_fills_only_what_the_shared_card_has_room_for(tmp_path):
    p = project(tmp_path, about="A booking page", client="Brightline Bikes", goal="Launch", glossary=["e-bike", " "],
                defaultLanguage="en", clientLanguage="")
    out, _ = run(tmp_path, {"op": "card_local", "slug": p["slug"]}, {})
    c = out["card"]
    assert (c["description"], c["client_name"], c["goal"], c["languages"]) == ("A booking page", "Brightline Bikes", "Launch", ["en"])
    assert c["glossary"] == [{"term": "e-bike", "note": ""}] and c["people"] == [] and c["rules"] == []


def test_changed_since_my_last_prep_names_someone_else_only_after_my_prep(tmp_path):
    v = {"updated_at": "2026-12-20T10:00:00Z", "updated_by_id": EMILY, "updated_by_name": "Emily"}
    assert OP.changed_since_prep(v, "2026-12-19T09:00:00+00:00", ME_ID) == "Emily"
    assert OP.changed_since_prep(v, "2026-12-21T09:00:00+00:00", ME_ID) is None
    assert OP.changed_since_prep(dict(v, updated_by_id=ME_ID.replace("-", "").upper()), "2026-12-19T09:00:00Z", ME_ID) is None
    assert OP.changed_since_prep(v, None, ME_ID) is None
    assert OP.changed_since_prep(dict(v, updated_by_name=""), "2026-12-19T09:00:00Z", ME_ID) == "?"


def test_a_prep_notes_its_time_for_a_linked_project_and_the_card_says_who_changed_it(tmp_path):
    p = project(tmp_path, orgProjectID="op-1", orgProjectOrg=ORG_A)
    project_b = projects.Registry(tmp_path)
    other = project_b.add("Solo", str(tmp_path / "solo"))
    project_b.save()
    assert OP.note_prep(str(tmp_path / "nw"), tmp_path, now="2026-12-19T09:00:00+00:00")
    assert not OP.note_prep(other["root"], tmp_path)
    assert OP.last_preps(tmp_path) == {"op-1": "2026-12-19T09:00:00+00:00"}
    card = {"id": "op-1", "org_id": ORG_A, "name": "Website", "card": {"version": "4", "updated_at": "2026-12-20T10:00:00Z",
                                                                      "updated_by": {"id": EMILY, "name": "Emily"}}}
    out, _ = run(tmp_path, {"op": "card", "slug": p["slug"]}, {("GET", "/v1/orgs/{}/projects/op-1".format(ORG_A)): (200, card)})
    assert out["changed_by"] == "Emily"


# ---------------------------------------------------------------- the organization project's context

def test_the_state_suggestion_adds_this_calls_items_under_recent_once_and_within_8_kb():
    cur = "# Website\n\nGoing well.\n\n## Recent\n- Dec 1: Decision: Use Stripe\n\n## Later\nMore"
    new = OC.suggest(cur, "Dec 16", ["Ship the beta on Friday", "Use Stripe"], ["Northwind may slip\nthe API"])
    assert "- Dec 16: Decision: Ship the beta on Friday\n- Dec 16: Decision: Use Stripe\n- Dec 16: Risk: Northwind may slip the API\n- Dec 1:" in new
    assert new.endswith("## Later\nMore\n")
    assert OC.suggest("", "Dec 16", ["A"], []) == "## Recent\n- Dec 16: Decision: A\n"
    big = OC.suggest("x" * 8000, "Dec 16", ["y" * 300], [])
    assert OC.fits(big) and "Decision" not in big


def test_the_diff_shows_only_changed_lines_with_context():
    d = OC.diff("a\nb\nc\nd\ne\nf\ng", "a\nb\nc\nd\nE\nf\ng")
    assert ("removed", "e") in d and ("added", "E") in d
    c = OC.compact(d, context=1)
    assert c[0] is None and c[1] == ("same", "d") and c[-1] is None
    assert OC.diff("", "x") == [("added", "x")]


def test_a_pasted_source_is_recognized_and_only_https_opens():
    assert OC.recognize("https://drive.google.com/drive/folders/F1?usp=x") == ("drive_folder", "F1")
    assert OC.recognize("https://docs.google.com/document/d/D2/edit") == ("drive_file", "D2")
    assert OC.recognize("https://drive.google.com/open?id=D3") == ("drive_file", "D3")
    assert OC.recognize("https://www.notion.so/team/Page-1?v=abc")[0] == "notion_db"
    assert OC.recognize("https://team.notion.site/Page")[0] == "notion_page"
    assert OC.recognize("https://example.com/a") == ("url", "https://example.com/a")
    assert OC.recognize("http://example.com") is None and OC.recognize("notes") is None
    s = OC.source({"id": "S1", "kind": "url", "ref": "javascript:alert(1)"})
    assert s["link"] == ""
    assert OC.index_path("/b", "folder/a b?.txt") == "/b/index/folder/a%20b%3F.txt"


def test_saving_the_state_sends_if_match_after_the_first_write_and_a_newer_state_comes_back(tmp_path):
    p = project(tmp_path, orgProjectID="op-1", orgProjectOrg=ORG_A)
    b = "/v1/orgs/{}/projects/op-1".format(ORG_A)
    out, f = run(tmp_path, {"op": "state_save", "slug": p["slug"], "base": {"version": "0"}, "body": "Hello"},
                 {("PUT", b + "/state"): (201, {"body_md": "Hello", "version": "1"})})
    assert out["outcome"] == "saved" and out["state"]["version"] == "1"
    assert "If-Match" not in [x for x in f.seen if x[0] == "PUT"][0][3]
    out, f = run(tmp_path, {"op": "state_save", "slug": p["slug"], "base": {"version": "1"}, "body": "Mine"},
                 {("PUT", b + "/state"): (409, {"status": 409}), ("GET", b + "/state"): (200, {"body_md": "Theirs", "version": "2"})})
    assert out["outcome"] == "newer" and out["state"]["body"] == "Theirs" and out["body"] == "Mine"
    assert [x for x in f.seen if x[0] == "PUT"][0][3]["If-Match"] == '"1"'
    out, _ = run(tmp_path, {"op": "state_save", "slug": p["slug"], "base": {"version": "1"}, "body": "z" * 9000}, {})
    assert out["outcome"] == "too_long"


def test_the_state_suggestion_can_be_asked_for_by_the_calls_project_folder(tmp_path):
    project(tmp_path, orgProjectID="op-1", orgProjectOrg=ORG_A)
    b = "/v1/orgs/{}/projects/op-1".format(ORG_A)
    out, _ = run(tmp_path, {"op": "state_suggest", "root": str(tmp_path / "nw"), "day": "Dec 16", "decisions": ["Go"], "risks": []},
                 {("GET", b + "/state"): (200, {"body_md": "", "version": "0"})})
    assert out["changes"] and out["body"] == "## Recent\n- Dec 16: Decision: Go\n"
    assert out["diff"] == [["added", "## Recent"], ["added", "- Dec 16: Decision: Go"], ["added", ""]]


def test_sources_index_and_history_with_their_refusals(tmp_path):
    p = project(tmp_path, orgProjectID="op-1", orgProjectOrg=ORG_A)
    b = "/v1/orgs/{}/projects/op-1".format(ORG_A)
    routes = {("POST", b + "/sources"): [(201, {}), (409, {"status": 409})],
              ("DELETE", b + "/sources/s1"): (403, {"status": 403, "title": "Forbidden"}),
              ("POST", b + "/index/search"): (200, [{"source_ref": "D2", "name": "Plan", "description": "x", "score": 0.5},
                                                   {"source_ref": "D3"}]),
              ("GET", b + "/history?limit=60"): (200, [
                  {"id": 7, "entity": "source", "field": "", "old": None, "new": {"title": "Specs"}, "by": {"id": EMILY, "name": "Emily"}},
                  {"id": "8", "entity": "item", "field": "task.owner_user_id", "old": EMILY, "new": ME_ID}]),
              ("GET", b): (200, {"id": "op-1", "card": {}, "people": [{"user_id": EMILY, "name": "Emily"}, {"user_id": ME_ID, "name": "Mike"}]}),
              ("POST", b + "/history/7/restore"): (200, {})}
    out, f = run(tmp_path, {"op": "source_add", "slug": p["slug"], "input": "https://drive.google.com/drive/folders/F1"}, routes)
    assert out["outcome"] == "added" and f.seen[-1][2] == {"kind": "drive_folder", "ref": "F1", "title": "", "note": ""}
    out, _ = run(tmp_path, {"op": "source_add", "slug": p["slug"], "input": "https://example.com"}, routes)
    assert out["outcome"] == "full"
    out, _ = run(tmp_path, {"op": "source_add", "slug": p["slug"], "input": "not a link"}, routes)
    assert out["outcome"] == "bad"
    out, _ = run(tmp_path, {"op": "source_remove", "slug": p["slug"], "id": "S1"}, routes)
    assert out["outcome"] == "not_yours"
    out, f = run(tmp_path, {"op": "index_search", "slug": p["slug"], "text": "plan"}, routes)
    assert [x["ref"] for x in out["files"]] == ["D2", "D3"] and out["files"][1]["needs_reindex"] and f.seen[-1][2] == {"k": 10, "text": "plan"}
    out, _ = run(tmp_path, {"op": "history", "slug": p["slug"]}, routes)
    h = out["history"]
    assert (h[0]["verb"], h[0]["new_text"], h[0]["restorable"]) == ("added", "Specs", True)
    assert (h[1]["old_text"], h[1]["new_text"], h[1]["restorable"]) == ("Emily", "Mike", False)
    out, f = run(tmp_path, {"op": "restore", "slug": p["slug"], "id": "7", "old": True}, routes)
    assert out["outcome"] == "restored" and f.seen[-1][2] == {"value": "old"}


def test_the_context_of_an_unlinked_project_is_not_asked_for(tmp_path):
    p = project(tmp_path)
    out, f = run(tmp_path, {"op": "state", "slug": p["slug"]}, {})
    assert out["error"] == "not_linked"


# ---------------------------------------------------------------- the Company playbook's copy

LIST1 = {"items": [{"id": "it-text-0001", "kind": "file", "name": "Rates.md", "version": 1},
                   {"id": "it-link-0002", "kind": "link", "name": "Our site", "url": "https://brightline.example", "version": 1},
                   {"id": "it-pdf-00003", "kind": "file", "name": "Case study.pdf", "version": 2},
                   {"id": "it-gone-0004", "kind": "file", "name": "Old.md", "version": 1, "deleted": True}]}


class Server:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, path, etag):
        self.asked.append((path, etag))
        a = self.answers.get(path, (404, b"", {}))
        if isinstance(a, Exception):
            raise a
        return a


def pdf_to_text(src, out):
    Path(out).write_text('<!-- pacenote-read {"kind": "pdf"} -->\nWe built a bike shop site.', encoding="utf-8")
    Path(src).unlink()
    return True


def first_sync(tmp, text_of=pdf_to_text):
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): (200, json.dumps(LIST1).encode(), {"etag": '"e1"'}),
                "/v1/orgs/{}/playbook/it-text-0001".format(ORG_A): (200, b"Day rate: $900", {}),
                "/v1/orgs/{}/playbook/it-pdf-00003".format(ORG_A): (200, b"%PDF-1.4", {})})
    return PB.sync(ORG_A, tmp, s, lambda: False, text_of, now="2026-12-23T10:00:00+00:00"), s


def test_a_sync_keeps_one_text_copy_per_item_and_never_the_download(tmp_path):
    out, s = first_sync(tmp_path)
    assert out == "updated"
    d = PB.folder(tmp_path, ORG_A)
    names = sorted(p.name for p in d.iterdir())
    assert names == ["Case study-it-pdf-0.md", "Our site-it-link-.md", "Rates-it-text-.md"]
    assert (d / "Rates-it-text-.md").read_text(encoding="utf-8") == "# Rates.md\n\nDay rate: $900\n"
    assert (d / "Our site-it-link-.md").read_text(encoding="utf-8") == "# Our site\n\nLink: https://brightline.example\n"
    assert "pacenote-read" not in (d / "Case study-it-pdf-0.md").read_text(encoding="utf-8")
    assert not [p for p in (PB.root(tmp_path) / ".sync").iterdir() if p.name.startswith("tmp-")]
    assert not [a for a in s.asked if "it-link" in a[0]]       # a link is never opened
    m = PB.manifest(tmp_path, ORG_A)
    assert m["etag"] == '"e1"' and PB.counts(m) == (3, 0)
    assert PB.sidecar_block(tmp_path, ORG_A) == {"dir": str(d), "org": PB.key(ORG_A)}


def test_an_unchanged_list_asks_with_the_etag_and_a_removed_item_leaves(tmp_path):
    first_sync(tmp_path)
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): (304, b"", {})})
    assert PB.sync(ORG_A, tmp_path, s, lambda: False) == "unchanged" and s.asked == [("/v1/orgs/{}/playbook".format(ORG_A), '"e1"')]
    two = {"items": [LIST1["items"][1]]}
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): (200, json.dumps(two).encode(), {"etag": '"e2"'})})
    assert PB.sync(ORG_A, tmp_path, s, lambda: False) == "updated"
    assert [p.name for p in PB.folder(tmp_path, ORG_A).iterdir()] == ["Our site-it-link-.md"]


def test_no_access_removes_the_copy_and_a_server_error_or_no_network_keeps_it(tmp_path):
    first_sync(tmp_path)
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): (500, b"{}", {})})
    assert PB.sync(ORG_A, tmp_path, s, lambda: False) == "failed" and PB.has_files(PB.folder(tmp_path, ORG_A))
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): CSY.Offline("down")})
    try:
        PB.sync(ORG_A, tmp_path, s, lambda: False)
    except CSY.Offline:
        pass
    assert PB.has_files(PB.folder(tmp_path, ORG_A)) and PB.manifest(tmp_path, ORG_A)["etag"] == '"e1"'
    s = Server({"/v1/orgs/{}/playbook".format(ORG_A): (410, b"{}", {})})
    assert PB.sync(ORG_A, tmp_path, s, lambda: False) == "removed"
    assert not PB.folder(tmp_path, ORG_A).exists() and PB.manifest(tmp_path, ORG_A) is None


def test_a_call_stops_the_sync_before_any_request_and_an_unread_file_is_tried_again(tmp_path):
    s = Server({})
    assert PB.sync(ORG_A, tmp_path, s, lambda: True) == "stopped_for_call" and s.asked == []
    out, _ = first_sync(tmp_path, text_of=lambda src, out: (Path(src).unlink(), False)[1])
    assert out == "failed" and PB.manifest(tmp_path, ORG_A)["etag"] == ""       # the next sync asks for the whole list
    out, s = first_sync(tmp_path)
    assert out == "updated" and s.asked[0][1] is None and PB.counts(PB.manifest(tmp_path, ORG_A)) == (3, 0)
    asks = []

    def in_call():
        asks.append(1)
        return len(asks) > 1         # the call starts after the list was read
    s2 = Server({"/v1/orgs/{}/playbook".format(ORG_A): (200, json.dumps({"items": [dict(LIST1["items"][0], version=5)]}).encode(), {"etag": '"e9"'})})
    assert PB.sync(ORG_A, tmp_path, s2, in_call) == "stopped_for_call"
    assert len(s2.asked) == 1 and PB.manifest(tmp_path, ORG_A)["etag"] == ""


def test_the_step_syncs_team_orgs_prunes_the_rest_and_sign_out_removes_everything(tmp_path):
    PB.folder(tmp_path, uid(50)).mkdir(parents=True)
    (PB.folder(tmp_path, uid(50)) / "x.md").write_text("old", encoding="utf-8")
    routes = {("GET", "/v1/me"): (200, ME),
              ("GET", "/v1/orgs/{}/playbook".format(ORG_A)): (200, {"items": [LIST1["items"][1]]}, {"ETag": '"a1"'}),
              ("GET", "/v1/orgs/{}/playbook".format(ORG_B)): (404, {})}
    out, f = run(tmp_path, {"op": "sync"}, routes, handler=lambda a, r: PB.step(a, r, tmp_path))
    rows = {r["name"]: r for r in out["orgs"]}
    assert set(rows) == {"Northwind", "Contoso"} and rows["Northwind"]["files"] == 1 and rows["Contoso"]["outcome"] == "removed"
    assert rows["Contoso"]["manage"] and not rows["Northwind"]["manage"]
    assert not PB.folder(tmp_path, uid(50)).exists() and PB.manifest(tmp_path, ORG_A)["etag"] == '"a1"'
    assert PB.last_default(tmp_path) == PERS
    assert PB.org_for("", PB.last_default(tmp_path)) == PERS and PB.org_for(ORG_A, PERS) == ORG_A
    PB.prune(tmp_path, [])
    assert not PB.folder(tmp_path, ORG_A).exists() and PB.last_default(tmp_path) == ""


def test_a_playbook_copy_file_name_is_safe_and_never_hidden():
    assert PB.file_name({"kind": "file", "name": "../../etc/passwd", "id": "abc"}) == "etc_passwd-abc.md"
    assert PB.file_name({"kind": "file", "name": ".hidden.txt", "id": "abc"}) == "hidden-abc.md"
    assert PB.file_name({"kind": "link", "name": "", "id": "a/b"}) == "link-ab.md"
    assert PB.key("../x y") == "xy"
