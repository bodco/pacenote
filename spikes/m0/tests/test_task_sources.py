"""Parity E4 on Windows: the Notion and HubSpot task sources of On you (livetips_m0.task_sources), on recorded-shape
Notion and HubSpot answers. Nothing here reaches a real workspace: every request goes to the fake routers below."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from livetips_m0 import commitments, task_sources as T

DB = "11111111-1111-1111-1111-111111111111"
REL = "99999999-9999-9999-9999-999999999999"


def page(pid, title, status="In progress", project=(), due="", trashed=False):
    return {"id": pid, "url": f"https://www.notion.so/{pid.replace('-', '')}", "created_time": "2026-12-01T10:00:00.000Z",
            "in_trash": trashed, "properties": {
                "Name": {"type": "title", "title": [{"plain_text": title}]},
                "Status": {"type": "status", "status": {"name": status}},
                "Project": {"type": "relation", "relation": [{"id": p} for p in project]},
                "Due": {"type": "date", "date": {"start": due} if due else None},
                "Assignee": {"type": "people", "people": []}}}


SCHEMA = {"title": [{"plain_text": "Tasks"}], "properties": {
    "Name": {"type": "title", "title": {}},
    "Assignee": {"type": "people", "people": {}},
    "Due": {"type": "date", "date": {}},
    "Project": {"type": "relation", "relation": {"data_source_id": REL}},
    "Status": {"type": "status", "status": {
        "options": [{"id": "a", "name": "Not started"}, {"id": "b", "name": "In progress"}, {"id": "c", "name": "Done"}],
        "groups": [{"name": "To-do", "option_ids": ["a"]}, {"name": "In progress", "option_ids": ["b"]},
                   {"name": "Complete", "option_ids": ["c"]}]}}}}


class Router:
    """One fake service: `routes` maps (method, path prefix) to an answer or a callable; `status` forces a code."""

    def __init__(self, routes):
        self.routes, self.calls, self.status = routes, [], {}

    def __call__(self, method, url, headers, data):
        body = json.loads(data) if data else None
        self.calls.append((method, url, body))
        for (m, prefix), code in self.status.items():
            if m == method and prefix in url:
                return code, {}, json.dumps({"message": f"refused {code}"}).encode()
        for (m, prefix), ans in self.routes.items():
            if m == method and prefix in url:
                ans = ans(url, body) if callable(ans) else ans
                return 200, {}, json.dumps(ans).encode()
        return 404, {}, b'{"message": "not found"}'

    def sent(self, method, part=""):
        return [c for c in self.calls if c[0] == method and part in c[1]]


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    proj = tmp_path / "Atlas"
    (proj / "live").mkdir(parents=True)
    (d / "state").mkdir(parents=True)
    (d / "projects.json").write_text(json.dumps({"projects": [{"name": "Atlas", "slug": "atlas", "root": str(proj)}]}),
                                     encoding="utf-8")
    return d


def live(data) -> Path:
    return Path(json.loads((data / "projects.json").read_text())["projects"][0]["root"]) / "live"


def settings(data, **kw):
    st = {}
    if "notion" in kw:
        st["notionTasks"] = kw["notion"]
    if "hubspot" in kw:
        st["crm"] = {"ownerId": kw.get("owner", "77"), "tasks": kw["hubspot"]}
    (data / "settings.json").write_text(json.dumps(st), encoding="utf-8")


def add_item(data, cid, text, **links):
    events = [{"op": "add", "id": cid, "text": text, "owner": "me", "call": "2026-12-20-1000-weekly.md",
               "created": "2026-12-20T10:00:00"}]
    if links.get("notion_page"):
        events.append({"op": "link", "id": cid, "notion_page": links["notion_page"], "at": "1"})
    if links.get("crm_task"):
        events.append({"op": "crm_link", "id": cid, "crm_task": links["crm_task"], "crm_portal": links.get("portal", "4711"), "at": "1"})
    commitments.append(live(data), events)


def item(data, cid):
    return next(i for i in commitments.load_real(live(data)) if i["id"] == cid)


NS = {"enabled": True, "database": DB, "databaseName": "Tasks", "conditions": [
    {"property": "Status", "type": "status", "values": ["Not started", "In progress"]}],
      "tickProperty": "Status", "tickType": "status", "tickValue": "Done", "dueProperty": "Due",
      "projectProperty": "Project", "projectType": "relation", "projectMap": {"atlas": ["proj-atlas"]}}


def notion(pages, extra=None):
    routes = {("POST", f"/data_sources/{DB}/query"): {"results": pages, "has_more": False},
              ("PATCH", "/pages/"): {"object": "page"}, ("GET", f"/data_sources/{DB}"): SCHEMA,
              ("POST", f"/data_sources/{REL}/query"): {"results": [
                  {"id": "proj-atlas", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Atlas"}]}}}]}}
    routes.update(extra or {})
    return Router(routes)


# ---------------------------------------------------------------- the pure parts (NotionTasksCore, CRMTasks)

def test_the_filter_reads_the_person_the_conditions_and_the_period():
    s = T.n_settings({"notionTasks": {**NS, "personProperty": "Assignee", "personId": "u1", "periodDays": "7"}})
    f = T.n_filter(s)
    assert f["and"][0] == {"property": "Assignee", "people": {"contains": "u1"}}
    assert f["and"][1] == {"or": [{"property": "Status", "status": {"equals": "Not started"}},
                                  {"property": "Status", "status": {"equals": "In progress"}}]}
    assert f["and"][2]["timestamp"] == "last_edited_time"
    anyone = T.n_settings({"notionTasks": {**NS, "personProperty": "Assignee"}})      # no person: every task
    assert "people" not in json.dumps(T.n_filter(anyone))


def test_a_page_becomes_a_task_with_its_project_and_closes_by_the_tick_value():
    s = T.n_settings({"notionTasks": NS})
    t = T.n_task(page("p1", "Send the plan to Emily", project=["proj-atlas"], due="2026-12-24"), s)
    assert (t["title"], t["status"], t["due"], t["open"]) == ("Send the plan to Emily", "In progress", "2026-12-24", True)
    assert T.targets(t, s) == ["atlas"] and T.for_call([t], s, "atlas") == [t] and T.for_call([t], s, None) == []
    assert T.n_task(page("p2", "Old", status="Done"), s)["open"] is False
    assert T.n_task(page("p3", "", trashed=True), s) == {**T.n_task(page("p3", "", trashed=True), s), "title": "Untitled", "open": False}
    assert T.tick_patch(s, "Done") == {"Status": {"status": {"name": "Done"}}}
    assert T.untick_value(s, "Done") == "Not started" and T.untick_value(s, "In progress") == "In progress"


def test_a_new_database_gets_the_mac_defaults():
    out = T.suggest(SCHEMA["properties"], [{"name": "Atlas", "slug": "atlas"}], [{"value": "proj-atlas", "name": "ATLAS"}])
    assert out["conditions"] == [{"property": "Status", "type": "status", "values": ["Not started", "In progress"]}]
    assert (out["tickProperty"], out["tickValue"], out["dueProperty"], out["personProperty"]) == ("Status", "Done", "Due", "Assignee")
    assert out["projectMap"] == {"atlas": ["proj-atlas"]}


def test_hubspot_search_task_url_and_both_ways():
    b = T.search_body("77", "", "")
    assert b["filterGroups"][0]["filters"][0] == {"propertyName": "hs_task_status", "operator": "NOT_IN", "values": ["COMPLETED", "DEFERRED"]}
    assert {"propertyName": "hubspot_owner_id", "operator": "EQ", "value": "77"} in b["filterGroups"][0]["filters"]
    assert len(T.search_body("", "q1")["filterGroups"][0]["filters"]) == 2
    t = T.h_task({"id": 5, "properties": {"hs_task_subject": " Call Mike ", "hs_task_status": None, "hs_timestamp": "2026-12-24T09:00:00Z"}})
    assert (t["id"], t["title"], t["status"], t["due"]) == ("5", "Call Mike", "NOT_STARTED", "2026-12-24")
    assert T.h_url("4711", "eu1", "5") == "https://app-eu1.hubspot.com/tasks/4711/view/all/task/5"
    assert T.h_url("", "na1", "5") == ""
    assert T.sync_op("open", "", None) == "crm_unlink"
    assert T.sync_op("open", "", {**t, "status": "COMPLETED"}) == "done"
    assert T.sync_op("done", "hubspot", t) == "reopen" and T.sync_op("done", "manual", t) is None
    assert T.owner_filter({"whose": "anyone"}, "77") == "" and T.owner_filter({"whose": "me"}, "77") == "77"


# ---------------------------------------------------------------- Notion: sync, tick, Undo, Remove

def test_notion_sync_reads_open_tasks_and_names_the_project(data):
    settings(data, notion=NS)
    api = notion([page("p1", "Send the plan", project=["proj-atlas"]), page("p2", "Closed", status="Done")])
    T.n_sync(data, live(data), "tok", api)
    v = T.view(data, live(data))["notion"]
    assert [t["title"] for t in v["tasks"]] == ["Send the plan"] and v["tasks"][0]["project"] == "Atlas"
    q = api.sent("POST", "/query")[0][2]
    assert q["filter"] == T.n_filter(T.n_settings({"notionTasks": NS}))
    assert all(c[0] in ("POST", "GET") for c in api.calls)        # a sync writes nothing


def test_notion_off_reads_nothing(data):
    settings(data, notion={**NS, "enabled": False})
    api = notion([page("p1", "x")])
    T.n_sync(data, live(data), "tok", api)
    assert api.calls == [] and T.view(data, live(data))["notion"]["tasks"] == []


def test_notion_tick_sets_done_and_undo_writes_the_value_before(data):
    settings(data, notion=NS)
    add_item(data, "c1", "Send the plan", notion_page="p1")
    api = notion([page("p1", "Send the plan")])
    T.n_sync(data, live(data), "tok", api)
    r = T.n_act(data, live(data), "tick", "p1", "", "tok", api)
    assert r["ok"] and r["undo"] == {"op": "untick", "id": "p1", "value": "In progress"} and r["value"] == "Done"
    assert api.sent("PATCH")[-1][2] == {"properties": {"Status": {"status": {"name": "Done"}}}}
    assert item(data, "c1")["status"] == "done" and T.view(data, live(data))["notion"]["tasks"] == []
    T.n_act(data, live(data), "untick", "p1", "In progress", "tok", api)
    assert api.sent("PATCH")[-1][2] == {"properties": {"Status": {"status": {"name": "In progress"}}}}
    assert item(data, "c1")["status"] == "open" and [t["id"] for t in T.view(data, live(data))["notion"]["tasks"]] == ["p1"]


def test_notion_refusal_gives_the_task_back_and_offline_queues_it(data):
    settings(data, notion=NS)
    api = notion([page("p1", "Send the plan")])
    T.n_sync(data, live(data), "tok", api)
    api.status[("PATCH", "/pages/")] = 400
    r = T.n_act(data, live(data), "tick", "p1", "", "tok", api)
    assert r == {"ok": False, "error": "refused", "reason": "refused 400"}
    assert [t["id"] for t in T.view(data, live(data))["notion"]["tasks"]] == ["p1"]
    api.status[("PATCH", "/pages/")] = 0
    assert T.n_act(data, live(data), "tick", "p1", "", "tok", api)["queued"] is True
    assert T.view(data, live(data))["notion"]["waiting"] == 1
    del api.status[("PATCH", "/pages/")]
    T.n_sync(data, live(data), "tok", api)                        # Notion answers again: the tick is sent
    assert T.view(data, live(data))["notion"]["waiting"] == 0 and api.sent("PATCH")[-1][2]["properties"]["Status"]


def test_notion_remove_trashes_the_page_and_undo_brings_it_back(data):
    settings(data, notion=NS)
    add_item(data, "c1", "Send the plan", notion_page="p1")
    api = notion([page("p1", "Send the plan")])
    T.n_sync(data, live(data), "tok", api)
    r = T.n_act(data, live(data), "remove", "p1", "", "tok", api)
    assert r["undo"] == {"op": "restore", "id": "p1"} and api.sent("PATCH")[-1][2] == {"in_trash": True}
    assert item(data, "c1")["status"] == "dropped"
    T.n_act(data, live(data), "restore", "p1", "", "tok", api)
    assert api.sent("PATCH")[-1][2] == {"in_trash": False}
    assert item(data, "c1")["status"] == "open" and [t["id"] for t in T.view(data, live(data))["notion"]["tasks"]] == ["p1"]


def test_a_linked_item_follows_notion_both_ways(data):
    settings(data, notion=NS)
    add_item(data, "c1", "Closed in Notion", notion_page="p1")
    add_item(data, "c2", "Page removed", notion_page="p2")
    api = notion([], {("GET", "/pages/p1"): page("p1", "Closed in Notion", status="Done")})
    T.n_sync(data, live(data), "tok", api)
    assert item(data, "c1")["status"] == "done" and item(data, "c1")["done_source"] == "notion"
    assert item(data, "c2")["notion_page"] == "" and item(data, "c2")["status"] == "open"    # 404: unlinked, still open
    api.routes[("GET", "/pages/p1")] = page("p1", "Closed in Notion", status="In progress")
    T.n_sync(data, live(data), "tok", api)
    assert item(data, "c1")["status"] == "open"                    # reopened in Notion, reopened here


def test_notion_setup_fills_the_defaults_from_the_database(data):
    settings(data)
    api = notion([])
    assert T.n_setup(data, {"database": DB, "databaseName": "Tasks"}, "tok", api)["ok"]
    s = T.n_settings(json.loads((data / "settings.json").read_text()))
    assert (s["enabled"], s["database"], s["tickValue"], s["projectMap"]) == (True, DB, "Done", {"atlas": ["proj-atlas"]})
    assert T.n_setup(data, {"database": "../x"}, "tok", api)["error"] == "bad_database"
    assert all(c[0] != "PATCH" for c in api.calls)                 # the setup only reads Notion


# ---------------------------------------------------------------- HubSpot: sync, tick, Remove, the account

def hubspot(tasks, portal="4711", owners=None):
    def search(url, body):
        return {"results": tasks, "paging": {}}
    return Router({("GET", "/account-info/v3/details"): {"portalId": int(portal), "dataHostingLocation": "na1"},
                   ("GET", "/crm/v3/owners"): {"results": owners or []},
                   ("POST", "/crm/v3/objects/tasks/search"): search,
                   ("POST", "/crm/v4/associations/tasks/deals/batch/read"): {"results": [{"from": {"id": "5"}, "to": [{"toObjectId": 900}]}]},
                   ("POST", "/crm/v4/associations/tasks/"): {"results": []},
                   ("PATCH", "/crm/v3/objects/tasks/"): {"id": "5"}, ("DELETE", "/crm/v3/objects/tasks/"): {}})


HT = [{"id": "5", "properties": {"hs_task_subject": "Call Mike", "hs_task_status": "NOT_STARTED", "hubspot_owner_id": "77"}}]


def test_hubspot_sync_reads_my_open_tasks_with_their_deals(data):
    settings(data, hubspot={"enabled": True})
    api = hubspot(HT)
    T.h_sync(data, live(data), "key", [], api)
    v = T.view(data, live(data))["hubspot"]
    assert [(t["title"], t["owner"]) for t in v["tasks"]] == [("Call Mike", "me")]
    assert v["tasks"][0]["url"] == "https://app.hubspot.com/tasks/4711/view/all/task/5"
    body = api.sent("POST", "/search")[0][2]
    assert {"propertyName": "hubspot_owner_id", "operator": "EQ", "value": "77"} in body["filterGroups"][0]["filters"]
    assert json.loads((data / T.H_CACHE).read_text())["tasks"][0]["dealIds"] == ["900"]
    assert not api.sent("PATCH") and not api.sent("DELETE")


def test_hubspot_mine_picks_the_owner_by_email_once(data):
    (data / "settings.json").write_text(json.dumps({"crm": {"tasks": {"enabled": True}}}), encoding="utf-8")
    api = hubspot(HT, owners=[{"id": "88", "firstName": "Emily", "lastName": "Ross", "email": "emily@example.com"}])
    T.h_sync(data, live(data), "key", ["emily@example.com"], api)
    st = json.loads((data / "settings.json").read_text())
    assert (st["crm"]["ownerId"], st["crm"]["ownerName"]) == ("88", "Emily Ross")
    api2 = hubspot(HT, owners=[])
    (data / "settings.json").write_text(json.dumps({"crm": {"tasks": {"enabled": True}}}), encoding="utf-8")
    T.h_sync(data, live(data), "key", ["nobody@example.com"], api2)
    assert T.view(data, live(data))["hubspot"]["error"] == "no_owner" and not api2.sent("POST", "/search")


def test_hubspot_tick_completes_and_undo_writes_the_status_before(data):
    settings(data, hubspot={"enabled": True})
    add_item(data, "c1", "Call Mike", crm_task="5")
    api = hubspot(HT)
    T.h_sync(data, live(data), "key", [], api)
    r = T.h_act(data, live(data), "tick", "5", "", "", "key", api)
    assert r["ok"] and r["undo"] == {"op": "untick", "id": "5", "value": "NOT_STARTED", "portal": "4711"}
    assert api.sent("PATCH")[-1][2] == {"properties": {"hs_task_status": "COMPLETED"}}
    assert item(data, "c1")["status"] == "done"
    T.h_act(data, live(data), "untick", "5", "NOT_STARTED", "4711", "key", api)
    assert api.sent("PATCH")[-1][2] == {"properties": {"hs_task_status": "NOT_STARTED"}} and item(data, "c1")["status"] == "open"


def test_hubspot_undo_on_another_account_writes_nothing(data):
    settings(data, hubspot={"enabled": True})
    api = hubspot(HT, portal="9999")
    r = T.h_act(data, live(data), "untick", "5", "NOT_STARTED", "4711", "key", api)
    assert r == {"ok": False, "error": "account_changed"} and not api.sent("PATCH")


def test_hubspot_remove_deletes_and_a_refusal_gives_task_and_item_back(data):
    settings(data, hubspot={"enabled": True})
    add_item(data, "c1", "Call Mike", crm_task="5")
    api = hubspot(HT)
    T.h_sync(data, live(data), "key", [], api)
    api.status[("DELETE", "/crm/v3/objects/tasks/")] = 403
    r = T.h_act(data, live(data), "remove", "5", "", "", "key", api)
    assert r["error"] == "remove_refused" and r["url"].endswith("/task/5")
    assert item(data, "c1")["status"] == "open" and [t["id"] for t in T.view(data, live(data))["hubspot"]["tasks"]] == ["5"]
    del api.status[("DELETE", "/crm/v3/objects/tasks/")]
    assert T.h_act(data, live(data), "remove", "5", "", "", "key", api) == {"ok": True, "note": "removed"}
    assert item(data, "c1")["status"] == "dropped" and T.view(data, live(data))["hubspot"]["tasks"] == []


def test_hubspot_offline_queue_keeps_order_and_reports_refusals(data):
    settings(data, hubspot={"enabled": True})
    api = hubspot(HT)
    T.h_sync(data, live(data), "key", [], api)
    api.status[("PATCH", "/crm/v3/objects/tasks/")] = 503
    assert T.h_act(data, live(data), "tick", "5", "", "", "key", api)["queued"]
    del api.status[("PATCH", "/crm/v3/objects/tasks/")]
    tried = len(api.sent("PATCH"))                                   # the one attempt that met the 503
    r = T.h_act(data, live(data), "untick", "5", "NOT_STARTED", "4711", "key", api)
    assert r["queued"] and len(api.sent("PATCH")) == tried            # never sent before the earlier write of the task
    T.h_sync(data, live(data), "key", [], api)
    assert [c[2]["properties"]["hs_task_status"] for c in api.sent("PATCH")[tried:]] == ["COMPLETED", "NOT_STARTED"]
    assert T.view(data, live(data))["hubspot"]["waiting"] == 0


def test_hubspot_another_account_drops_the_cache_and_the_queue(data):
    settings(data, hubspot={"enabled": True})
    api = hubspot(HT)
    T.h_sync(data, live(data), "key", [], api)
    cache = json.loads((data / T.H_CACHE).read_text())
    cache["pending"] = [{"op": "status", "task": "5", "status": "COMPLETED", "portal": "4711"}]
    (data / T.H_CACHE).write_text(json.dumps(cache))
    other = hubspot([], portal="9999")
    T.h_sync(data, live(data), "key", [], other)
    c = json.loads((data / T.H_CACHE).read_text())
    assert c["portal"] == "9999" and c["pending"] == [] and c["note"] == "account_changed" and not other.sent("PATCH")


def test_a_linked_item_follows_hubspot(data):
    settings(data, hubspot={"enabled": True})
    add_item(data, "c1", "Completed in HubSpot", crm_task="6")
    add_item(data, "c2", "Deleted in HubSpot", crm_task="7")
    add_item(data, "c3", "Another account", crm_task="8", portal="1234")
    api = hubspot(HT)
    api.routes[("GET", "/crm/v3/objects/tasks/6")] = {"id": "6", "properties": {"hs_task_status": "COMPLETED"}}
    T.h_sync(data, live(data), "key", [], api)
    assert item(data, "c1")["status"] == "done" and item(data, "c1")["done_source"] == "hubspot"
    assert item(data, "c2")["crm_task"] == ""
    assert item(data, "c3")["crm_task"] == "8" and not api.sent("GET", "/tasks/8")   # links of another portal: untouched


def test_the_view_hides_nothing_when_both_are_off_and_the_cli_prints_no_keys(data, capsys, monkeypatch):
    settings(data)
    assert T.view(data, live(data))["notion"]["tasks"] == [] and T.view(data, live(data))["hubspot"]["tasks"] == []
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"notion_token": "secret-token", "hubspot_key": "secret-key"})))
    assert T.main(["view", "--data", str(data), "--folder", str(live(data))]) == 0
    out = capsys.readouterr().out
    assert "secret" not in out and json.loads(out)["ok"] is True
