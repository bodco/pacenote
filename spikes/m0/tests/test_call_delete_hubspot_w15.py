"""W15 (parity C11): the HubSpot step of Delete call in the core (call_delete_hubspot.py; the Mac's CallDeleteHubSpot,
CallDelete.hubspotExtras and CallDeleteExtrasRun.hubspot rules, CoreChecks CallDeleteHubSpotChecks and
CallDeleteExtrasRunChecks), against a fake HubSpot (no network)."""
import io
import json

from livetips_m0 import call_delete_hubspot as dh, hubspot as H

REV = "2026-12-22T10:00:00.123Z"


class Fake:
    """HubSpot as objects by (type, id); calls found by their Pacenote key; every request kept."""

    def __init__(self, portal="4242", objs=None, found=None, fail=None):
        self.portal, self.objs, self.found, self.fail, self.sent = portal, dict(objs or {}), dict(found or {}), dict(fail or {}), []

    def __call__(self, method, url, headers, body):
        path = url.replace(H.BASE, "").split("?")[0]
        self.sent.append(f"{method} {path}")
        if f"{method} {path}" in self.fail:
            code, msg = self.fail[f"{method} {path}"]
            return code, {}, json.dumps({"message": msg}).encode()
        if path == "/account-info/v3/details":
            return 200, {}, json.dumps({"portalId": int(self.portal)}).encode()
        if path == "/crm/v3/objects/calls/search":
            key = json.loads(body)["filterGroups"][0]["filters"][0]["value"]
            hit = self.found.get(key)
            return 200, {}, json.dumps({"results": [{"id": hit}] if hit else []}).encode()
        _, _, _, _, t, oid = path.split("/")
        if (t, oid) not in self.objs:
            return 404, {}, json.dumps({"message": "Object not found"}).encode()
        if method == "GET":
            return 200, {}, json.dumps(self.objs[(t, oid)]).encode()
        del self.objs[(t, oid)]
        return 204, {}, b""


def call(tmp_path, link=None, log=None):
    md = tmp_path / "2026-12-22-1000-weekly-sync.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# Live transcript: Weekly sync\n", encoding="utf-8")
    if link is not None:
        H._write(H.link_path(md), link)
    if log is not None:
        H._write(H.log_path(md), log)
    return md


def hs(fake):
    return H.HubSpot("test-hubspot-key", http=fake, sleep=lambda s: None)


def test_the_call_goes_and_its_id_leaves_the_link(tmp_path):
    md = call(tmp_path, {"portalId": "4242", "callId": "501"})
    f = Fake(objs={("calls", "501"): {"id": "501"}})
    assert dh.delete_call(md, hs(f)) == {"state": "deleted"}
    assert "DELETE /crm/v3/objects/calls/501" in f.sent
    assert H._read(H.link_path(md), {})["callId"] == ""


def test_another_portal_sends_no_delete(tmp_path):
    md = call(tmp_path, {"portalId": "4242", "callId": "501"})
    f = Fake(portal="9999", objs={("calls", "501"): {"id": "501"}})
    assert dh.delete_call(md, hs(f)) == {"state": "failed", "error": dh.OTHER_PORTAL}
    assert not [x for x in f.sent if x.startswith("DELETE")]
    assert dh.delete_call(call(tmp_path / "x", {}), hs(f))["error"] == dh.NO_PORTAL


def test_a_404_is_gone_only_after_the_search_finds_nothing_and_a_found_call_goes_too(tmp_path):
    key = "pacenote:2026-12-22-1000-weekly-sync"
    md = call(tmp_path, {"portalId": "4242", "callId": "501"})
    assert dh.delete_call(md, hs(Fake())) == {"state": "already_gone"}
    md = call(tmp_path / "b", {"portalId": "4242", "callId": "501"})
    f = Fake(objs={("calls", "777"): {"id": "777"}}, found={key: "777"})
    assert dh.delete_call(md, hs(f)) == {"state": "deleted"} and "DELETE /crm/v3/objects/calls/777" in f.sent
    md = call(tmp_path / "c", {"portalId": "4242", "callId": ""})          # no stored id: the search finds it
    f = Fake(objs={("calls", "777"): {"id": "777"}}, found={key: "777"})
    assert dh.delete_call(md, hs(f)) == {"state": "deleted"}
    f = Fake(fail={"POST /crm/v3/objects/calls/search": (500, "boom")})
    assert dh.delete_call(call(tmp_path / "d", {"portalId": "4242", "callId": "501"}), hs(f)) == {"state": "failed", "error": "boom"}


def line(t, oid, rev=REV, at=1.0, **kw):
    return {"at": at, "object": t, "action": "create", "id": oid, "portal": "4242", "old": {}, "result": "ok",
            "batch": 1, **({"revision": rev} if rev else {}), **kw}


def test_made_from_this_call_lists_notes_and_tasks_pacenote_created(tmp_path):
    md = call(tmp_path, {"portalId": "4242"}, [
        line("notes", "11"), line("tasks", "12", label="Send the plan"), line("calls", "13"),
        line("deals", "14", action="update"), line("tasks", "15", undone=True), line("notes", "16", rev=""),
        line("tasks", "../x"), {"at": 2, "object": "tasks", "action": "failed", "id": "", "result": "boom"}])
    got = dh.plan(md)
    assert got["linked"] and not got["call"] and got["portal"] == "4242"
    assert [(x["type"], x["id"], x["ok"], x["why"]) for x in got["extras"]] == [
        ("notes", "11", True, None), ("tasks", "12", True, None), ("notes", "16", False, dh.BY_HAND), ("tasks", "", False, "no_id")]
    assert got["extras"][1]["name"] == "Send the plan"
    assert got["extras"][1]["url"] == "https://app.hubspot.com/tasks/4242/view/all/task/12"
    assert dh.plan(call(tmp_path / "x"))["extras"] == [] and not dh.plan(call(tmp_path / "x"))["linked"]


def test_ticked_extras_go_when_unchanged_and_are_never_listed_again(tmp_path):
    md = call(tmp_path, {"portalId": "4242"}, [line("notes", "11"), line("tasks", "12"), line("tasks", "17")])
    f = Fake(objs={("notes", "11"): {"id": "11", "updatedAt": "2026-12-22T10:00:00.123000Z"},
                   ("tasks", "12"): {"id": "12", "updatedAt": "2026-12-22T11:30:00Z"}})
    out = dh.delete_extras(md, hs(f))
    assert [x["state"] for x in out["items"]] == ["deleted", "failed", "already_gone"]
    assert out["state"] == "failed" and out["error"] == dh.CHANGED
    assert "DELETE /crm/v3/objects/tasks/12" not in f.sent          # changed in HubSpot: kept
    assert [x["id"] for x in dh.extras(md)] == ["12"]


def test_by_hand_and_other_portal_items_send_nothing(tmp_path):
    md = call(tmp_path, {"portalId": "4242"}, [line("notes", "16", rev="")])
    f = Fake(objs={("notes", "16"): {"id": "16", "updatedAt": REV}})
    assert dh.delete_extras(md, hs(f))["items"][0]["error"] == dh.BY_HAND
    md = call(tmp_path / "b", {"portalId": "4242"}, [line("notes", "11")])
    f = Fake(portal="9999", objs={("notes", "11"): {"id": "11", "updatedAt": REV}})
    assert dh.delete_extras(md, hs(f))["items"][0]["error"] == dh.OTHER_PORTAL
    assert not [x for x in f.sent if x.startswith(("DELETE", "GET /crm"))]


def test_the_cli_needs_a_key_and_plan_needs_none(tmp_path, capsys):
    md = call(tmp_path, {"portalId": "4242", "callId": "501"})
    assert dh.main(["call", "--md", str(md)], stdin=io.StringIO("{}")) == 1
    assert json.loads(capsys.readouterr().out) == {"state": "failed", "error": dh.NOT_CONNECTED, "ok": False}
    assert dh.main(["plan", "--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out)["call"] is True


def test_apply_logs_the_revision_and_the_task_label_and_delete_reads_them(tmp_path):
    import test_hubspot as T

    class Stamped(T.FakeHubSpot):
        def route(self, method, p, b, full):
            code, obj = super().route(method, p, b, full)
            if method == "POST" and p in ("/crm/v3/objects/notes", "/crm/v3/objects/tasks"):
                obj = {**obj, "updatedAt": REV}
            return code, obj

    md = T.call_files(tmp_path)
    f = Stamped()
    h = T.hs(f)
    H.link(md, h, ["emily@northwind.example"], {"pacenote.example"}, now=1_800_000_000)
    assert H.apply(md, h, ["note", "task"], follow_up="Send the plan", now=1_800_000_100)["ok"]
    log = H._read(H.log_path(md), [])
    note, task = (next(x for x in log if x["object"] == t) for t in ("notes", "tasks"))
    assert note["revision"] == REV and "label" not in note
    assert task["revision"] == REV and task["label"] == "Send the plan"
    assert [(x["type"], x["ok"]) for x in dh.plan(md)["extras"]] == [("notes", True), ("tasks", True)]
