"""Parity E4 part 2 on Windows (livetips_m0.task_flow): Add to Notion or HubSpot tasks, the automatic add after a
call (off unless the PM turned it on, one destination), its Undo, a tick on a linked item whose task is not in the
list, the call window's On me groups, the Tracker's rows and the settings' choices. Every request goes to a fake
router; nothing reaches a real workspace."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from livetips_m0 import app_settings, call_layout, commitments, task_flow as F, task_sources as T

DB = "11111111-1111-1111-1111-111111111111"
REL = "99999999-9999-9999-9999-999999999999"
CALL = "2026-12-20-1000-weekly.md"


class Router:
    def __init__(self, routes):
        self.routes, self.calls, self.status = routes, [], {}

    def __call__(self, method, url, headers, data):
        body = json.loads(data) if data else None
        self.calls.append((method, url, body))
        for (m, part), code in self.status.items():
            if m == method and part in url:
                return code, {}, json.dumps({"message": f"refused {code}"}).encode()
        for (m, part), ans in self.routes.items():
            if m == method and part in url:
                ans = ans(url, body) if callable(ans) else ans
                return 200, {}, json.dumps(ans).encode()
        return 404, {}, b'{"message": "not found"}'

    def sent(self, method, part=""):
        return [c for c in self.calls if c[0] == method and part in c[1]]


SCHEMA = {"title": [{"plain_text": "Tasks"}], "properties": {
    "Name": {"type": "title", "title": {}},
    "Assignee": {"type": "people", "people": {}},
    "Due": {"type": "date", "date": {}},
    "Project": {"type": "relation", "relation": {"data_source_id": REL}},
    "Kind": {"type": "select", "select": {"options": [{"name": "Bug"}, {"name": "Chore"}]}},
    "Status": {"type": "status", "status": {
        "options": [{"id": "a", "name": "Not started"}, {"id": "b", "name": "In progress"}, {"id": "c", "name": "Done"}],
        "groups": [{"name": "To-do", "option_ids": ["a"]}, {"name": "Complete", "option_ids": ["c"]}]}}}}

NS = {"enabled": True, "database": DB, "databaseName": "Tasks", "conditions": [
    {"property": "Status", "type": "status", "values": ["Not started", "In progress"]}],
      "tickProperty": "Status", "tickType": "status", "tickValue": "Done", "dueProperty": "Due",
      "projectProperty": "Project", "projectType": "relation", "projectMap": {"atlas": ["proj-atlas"]}}


def new_page_answer(url, body):
    title = body["properties"]["Name"]["title"][0]["text"]["content"]
    return {"id": "page-new", "url": "https://www.notion.so/pagenew", "properties": {
        "Name": {"type": "title", "title": [{"plain_text": title}]},
        "Status": {"type": "status", "status": {"name": "Not started"}},
        "Project": {"type": "relation", "relation": [{"id": "proj-atlas"}]}}}


def notion(extra=None):
    routes = {("GET", f"/data_sources/{DB}"): SCHEMA, ("POST", "/pages"): new_page_answer, ("PATCH", "/pages/"): {"object": "page"}}
    routes.update(extra or {})
    return Router(routes)


def hubspot(extra=None):
    routes = {("GET", "/account-info/v3/details"): {"portalId": 4711, "dataHostingLocation": "na1"}}
    routes.update(extra or {})
    routes.setdefault(("POST", "/crm/v3/objects/tasks"), lambda u, b: {"id": "901", "updatedAt": "2026-12-20T11:00:00Z",
                                                                        "properties": b["properties"]})
    routes.setdefault(("PATCH", "/crm/v3/objects/tasks/"), {"id": "x"})
    routes.setdefault(("DELETE", "/crm/v3/objects/tasks/"), {})
    return Router(routes)


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    proj = tmp_path / "Atlas"
    (proj / "live").mkdir(parents=True)
    (d / "state").mkdir(parents=True)
    (d / "projects.json").write_text(json.dumps({"projects": [{"name": "Atlas", "slug": "atlas", "root": str(proj)}]}),
                                     encoding="utf-8")
    md = proj / "live" / CALL
    md.write_text("# Live transcript: Weekly sync\n- Start: 2026-12-20 10:00:00\n\n[10:01] Mike: the secret plan\n", encoding="utf-8")
    return d


def live(data) -> Path:
    return Path(json.loads((data / "projects.json").read_text())["projects"][0]["root"]) / "live"


def md(data) -> Path:
    return live(data) / CALL


def settings(data, notion=None, hubspot=None, owner="77"):
    st = {}
    if notion is not None:
        st["notionTasks"] = notion
    if hubspot is not None:
        st["crm"] = {"ownerId": owner, "tasks": hubspot}
    (data / "settings.json").write_text(json.dumps(st), encoding="utf-8")


def add_item(data, cid, text, owner="me", call=CALL, due="", **links):
    ev = [{"op": "add", "id": cid, "text": text, "owner": owner, "project": "atlas", "call": call,
           "created": "2026-12-20T10:00:00", "due": due}]
    if links.get("notion_page"):
        ev.append({"op": "link", "id": cid, "notion_page": links["notion_page"], "at": "1"})
    if links.get("crm_task"):
        ev.append({"op": "crm_link", "id": cid, "crm_task": links["crm_task"], "crm_portal": links.get("portal", "4711"), "at": "1"})
    commitments.append(live(data), ev)


def item(data, cid):
    return next(i for i in commitments.load_real(live(data)) if i["id"] == cid)


def crm_link(data, portal="4711", deal="501"):
    call_layout.sidecar_of(md(data), ".crm.json").write_text(json.dumps(
        {"provider": "hubspot", "portalId": portal, "dealId": deal, "dealName": "Atlas renewal", "companyId": "601",
         "contactIds": ["701"]}), encoding="utf-8")


def cache(data, name, o):
    (data / name).write_text(json.dumps(o), encoding="utf-8")


# ---------------------------------------------------------------- the automatic add after a call

def test_after_the_call_nothing_is_read_or_written_while_the_switches_are_off(data):
    settings(data, notion=NS, hubspot={"enabled": True})
    add_item(data, "c-1", "Send the deck to Emily")
    n, h = notion(), hubspot()
    out = F.after_call(data, md(data), "tok", "", http=n)
    assert out["notion"] == [] and n.calls == []
    out = F.after_call(data, md(data), "", "key", http=h)
    assert out["hubspot"] == [] and h.calls == []
    assert T.N_DEFAULTS["autoAdd"] is False and T.H_DEFAULTS["autoAdd"] is False


def test_after_the_call_my_open_items_of_this_call_become_notion_pages_once(data):
    settings(data, notion={**NS, "autoAdd": True, "personProperty": "Assignee", "personId": "u1"})
    add_item(data, "c-1", "Send the deck to Emily", due="2026-12-24")
    add_item(data, "c-2", "Mike checks the budget", owner="Mike")
    add_item(data, "c-3", "Book the venue", call="2026-12-10-1000-weekly.md")
    n = notion()
    out = F.after_call(data, md(data), "tok", "", lang="en", http=n)
    assert out["notion"] == ["page-new"]
    (_m, _u, body), = n.sent("POST", "/pages")
    p = body["properties"]
    assert p["Name"]["title"][0]["text"]["content"] == "Send the deck to Emily"
    assert p["Project"] == {"relation": [{"id": "proj-atlas"}]} and p["Assignee"] == {"people": [{"id": "u1"}]}
    assert p["Due"] == {"date": {"start": "2026-12-24"}} and p["Status"] == {"status": {"name": "Not started"}}
    assert body["children"][0]["paragraph"]["rich_text"][0]["text"]["content"] == "From the call Weekly sync, Dec 20, 2026"
    assert "secret" not in json.dumps(body)
    assert item(data, "c-1")["notion_page"] == "page-new" and item(data, "c-2")["notion_page"] == ""
    assert F.after_call(data, md(data), "tok", "", http=notion())["notion"] == []     # once


def test_a_hidden_call_adds_nothing_to_notion_or_hubspot(data):
    """NotionAutoAdd.afterCall: never for a hidden call (CallHistory's `hidden`; on Windows the B16 list
    state/hidden-calls.json that Remove from this list on Home writes, matched by the normalized path)."""
    crm_link(data)
    add_item(data, "c-1", "Send the deck to Emily")
    other = str(md(data)).upper() if os.name == "nt" else str(md(data))
    (data / "state" / "hidden-calls.json").write_text(json.dumps({"calls": [{"file": other, "project": "atlas", "at": "x"}]}),
                                                      encoding="utf-8")
    settings(data, notion={**NS, "autoAdd": True})
    n = notion()
    out = F.after_call(data, md(data), "tok", "", http=n)
    assert out["notion"] == [] and out.get("hidden") is True and n.calls == []
    settings(data, notion={**NS, "autoAdd": True}, hubspot={"enabled": True, "autoAdd": True, "destination": "hubspot"})
    h = hubspot()
    assert F.after_call(data, md(data), "", "key", http=h)["hubspot"] == [] and h.calls == []
    assert item(data, "c-1")["notion_page"] == "" and item(data, "c-1")["crm_task"] == ""
    # shown again on Home: the next call's add runs as before
    (data / "state" / "hidden-calls.json").write_text(json.dumps({"calls": []}), encoding="utf-8")
    assert F.after_call(data, md(data), "", "key", http=hubspot())["hubspot"] == ["901"]


def test_a_twin_in_the_same_project_is_linked_and_an_unmapped_project_says_so(data):
    settings(data, notion={**NS, "autoAdd": True})
    cache(data, T.N_CACHE, {"database": DB, "tasks": [{"id": "page-old", "title": "Send the deck to Emily today",
                                                       "projectValues": ["proj-atlas"], "open": True}]})
    add_item(data, "c-1", "Send the deck to Emily")
    n = notion()
    out = F.after_call(data, md(data), "tok", "", http=n)
    assert out["notion"] == [] and n.sent("POST", "/pages") == [] and item(data, "c-1")["notion_page"] == "page-old"
    settings(data, notion={**NS, "autoAdd": True, "projectMap": {}})
    add_item(data, "c-9", "Write the summary")
    out = F.after_call(data, md(data), "tok", "", http=notion())
    assert out["mapNotice"] == "Atlas" and item(data, "c-9")["notion_page"] == ""


def test_with_both_set_up_only_the_chosen_destination_gets_the_tasks(data):
    crm_link(data)
    settings(data, notion={**NS, "autoAdd": True},
             hubspot={"enabled": True, "autoAdd": True, "destination": "hubspot", "type": "CALL", "priority": "HIGH",
                      "queueId": "33", "dueDays": 3})
    add_item(data, "c-1", "Send the deck to Emily")
    n, h = notion(), hubspot()
    assert F.after_call(data, md(data), "tok", "", http=n)["notion"] == [] and n.calls == []
    out = F.after_call(data, md(data), "", "key", http=h)
    assert out["hubspot"] == ["901"] and out["portal"] == "4711"
    (_m, _u, body), = h.sent("POST", "/crm/v3/objects/tasks")
    p = body["properties"]
    assert (p["hs_task_type"], p["hs_task_priority"], p["hs_queue_membership_ids"], p["hubspot_owner_id"]) == ("CALL", "HIGH", "33", "77")
    assert p["hs_task_body"] == "From the call Weekly sync, Dec 20, 2026" and p["hs_timestamp"].endswith("Z")
    assert {a["to"]["id"]: a["types"][0]["associationTypeId"] for a in body["associations"]} == {"501": 216, "601": 192, "701": 204}
    assert (item(data, "c-1")["crm_task"], item(data, "c-1")["crm_portal"]) == ("901", "4711")
    log = json.loads(call_layout.sidecar_of(md(data), ".crm-log.json").read_text(encoding="utf-8"))
    assert [(x["object"], x["action"], x["id"], x["source"], x["revision"]) for x in log] == [("tasks", "create", "901", "auto", "2026-12-20T11:00:00Z")]


def test_a_link_made_in_another_account_adds_no_task_and_asks_to_relink(data):
    crm_link(data, portal="999")
    settings(data, hubspot={"enabled": True, "autoAdd": True})
    add_item(data, "c-1", "Send the deck to Emily")
    h = hubspot()
    out = F.after_call(data, md(data), "", "key", http=h)
    assert out["relink"] and out["hubspot"] == [] and h.sent("POST", "/crm/v3/objects/tasks") == []


def test_a_hubspot_twin_is_linked_after_a_fresh_read_of_its_associations(data):
    crm_link(data)
    settings(data, hubspot={"enabled": True})
    cache(data, T.H_CACHE, {"portal": "4711", "tasks": [{"id": "88", "title": "Send the deck to Emily", "status": "NOT_STARTED",
                                                          "dealIds": ["501"], "companyIds": [], "contactIds": []}]})
    add_item(data, "c-1", "Send the deck to Emily")
    h = hubspot({("GET", "/crm/v3/objects/tasks/88"): {"id": "88", "properties": {"hs_task_subject": "Send the deck to Emily",
                                                                                   "hs_task_status": "NOT_STARTED"}},
                 ("POST", "/associations/tasks/deals/batch/read"): {"results": [{"from": {"id": "88"}, "to": [{"toObjectId": 501}]}]},
                 ("POST", "/associations/tasks/"): {"results": []}})
    out = F.add(data, live(data), "c-1", "hubspot", "", "key", http=h)
    assert out == {"ok": True, "id": "88", "created": False, "portal": "4711"}
    assert h.sent("POST", "/crm/v3/objects/tasks") == [c for c in h.calls if c[0] == "POST" and c[1].endswith("/crm/v3/objects/tasks")] == []
    assert item(data, "c-1")["crm_task"] == "88"


def test_undo_of_the_after_call_add_deletes_first_and_unlinks_only_what_hubspot_deleted(data):
    crm_link(data)
    settings(data, hubspot={"enabled": True, "autoAdd": True})
    add_item(data, "c-1", "Send the deck to Emily")
    add_item(data, "c-2", "Write the summary")
    ids = iter(["901", "902"])
    made = hubspot({("POST", "/crm/v3/objects/tasks"): lambda u, b: {"id": next(ids), "properties": b["properties"]}})
    out = F.after_call(data, md(data), "", "key", http=made)
    assert out["hubspot"] == ["901", "902"]
    h = hubspot()
    h.status[("DELETE", "/tasks/902")] = 403
    r = F.undo_adds(data, md(data), "hubspot", ["901", "902"], "", "key", "4711", http=h)
    assert (r["undone"], r["refused"]) == (1, 1)
    assert (item(data, "c-1")["crm_task"], item(data, "c-2")["crm_task"]) == ("", "902")
    log = json.loads(call_layout.sidecar_of(md(data), ".crm-log.json").read_text(encoding="utf-8"))
    assert [(x["id"], bool(x.get("undone"))) for x in log] == [("901", True), ("902", False)]


def test_undo_of_the_notion_add_trashes_the_pages_and_unlinks_without_a_removed_note(data):
    settings(data, notion={**NS, "autoAdd": True})
    add_item(data, "c-1", "Send the deck to Emily")
    F.after_call(data, md(data), "tok", "", http=notion())
    n = notion()
    F.undo_adds(data, md(data), "notion", ["page-new"], "tok", "", http=n)
    assert [c[2] for c in n.sent("PATCH", "/pages/page-new")] == [{"in_trash": True}]
    assert (item(data, "c-1")["notion_page"], item(data, "c-1")["notion_note"]) == ("", "")


# ---------------------------------------------------------------- a tick on a linked item, wherever it is

def test_a_tick_on_an_item_whose_hubspot_task_is_not_in_the_list_goes_to_the_saved_task(data):
    settings(data, hubspot={"enabled": True})
    cache(data, T.H_CACHE, {"portal": "4711", "tasks": []})
    add_item(data, "c-1", "Send the deck to Emily", crm_task="55")
    h = hubspot()
    out = F.item_act(data, live(data), "c-1", "done", "key", http=h)
    assert out["ok"] and [c[2] for c in h.sent("PATCH", "/tasks/55")] == [{"properties": {"hs_task_status": "COMPLETED"}}]
    assert item(data, "c-1")["status"] == "done"


def test_another_portal_changes_the_item_alone_and_says_the_account_changed(data):
    settings(data, hubspot={"enabled": True})
    add_item(data, "c-1", "Send the deck to Emily", crm_task="55", portal="999")
    h = hubspot()
    out = F.item_act(data, live(data), "c-1", "done", "key", http=h)
    assert out == {"ok": True, "note": "account_changed"} and h.sent("PATCH") == []
    assert item(data, "c-1")["status"] == "done"


@pytest.mark.parametrize("listed", [False, True])
def test_a_notion_linked_item_is_ticked_in_the_register_alone_in_the_list_or_not(data, listed):
    settings(data, notion=NS)
    cache(data, T.N_CACHE, {"database": DB, "tasks": [{"id": "page-x", "title": "Send the deck", "tickBefore": ""}] if listed else []})
    add_item(data, "c-1", "Send the deck to Emily", notion_page="page-x")
    n = notion()
    assert F.item_act(data, live(data), "c-1", "done", "", http=n)["ok"] and n.calls == []
    assert item(data, "c-1")["status"] == "done"


# ---------------------------------------------------------------- the call window

def test_the_call_window_groups_show_each_item_once(data):
    crm_link(data)
    settings(data, notion=NS, hubspot={"enabled": True})
    cache(data, T.N_CACHE, {"database": DB, "tasks": [{"id": "page-a", "title": "Fix the login", "projectValues": ["proj-atlas"],
                                                       "open": True, "status": "In progress", "due": "2026-12-22"}]})
    cache(data, T.H_CACHE, {"portal": "4711", "tasks": [{"id": "77", "title": "Call Emily", "status": "WAITING",
                                                          "dealIds": ["501"], "companyIds": [], "contactIds": []}]})
    old = "2026-12-10-1000-weekly.md"
    add_item(data, "c-1", "Book the venue", call=old)
    add_item(data, "c-2", "Fix the login", call=old, notion_page="page-a")
    add_item(data, "c-3", "Call Emily", call=old, crm_task="77")
    add_item(data, "c-4", "Said in this call")
    p = F.call_payload(data, md(data), "en")
    assert [o["id"] for o in p["open"]] == ["c-1"] and p["project"] == "Atlas"
    assert [(t["id"], t["badge"], t["fromCall"]) for t in p["notion"]] == [("page-a", "N", True)]
    assert [(t["id"], t["status"], t["fromCall"]) for t in p["hubspot"]] == [("hs-77", "Waiting", True)]
    assert p["hubspotProject"] == "Atlas renewal" and p["notion"][0]["due"] == "Dec 22"


def test_the_call_window_ticks_by_id(data):
    settings(data, hubspot={"enabled": True})
    cache(data, T.H_CACHE, {"portal": "4711", "tasks": [{"id": "77", "title": "Call Emily", "status": "WAITING"}]})
    add_item(data, "c-1", "Book the venue")
    h = hubspot()
    assert F.call_action(data, md(data), "hs-77", "tick", "", "key", http=h)["ok"]
    assert h.sent("PATCH", "/tasks/77")
    assert F.call_action(data, md(data), "c-1", "remove", "", "", http=h)["ok"] and item(data, "c-1")["status"] == "dropped"


def test_the_call_window_ticks_a_notion_page_unless_the_plan_keeps_it_closed(data):
    settings(data, notion=NS)
    page = {"id": "page-a", "title": "Fix the login", "projectValues": [], "open": True, "status": "In progress", "due": "", "tickBefore": ""}
    cache(data, T.N_CACHE, {"database": DB, "tasks": [page]})
    add_item(data, "c-1", "Fix the login", notion_page="page-a")
    n = notion()
    for iid in ("c-1", "page-a"):      # NotionTasks.tick: the gate stands before the page and the register item
        for op in ("tick", "untick"):
            assert F.call_action(data, md(data), iid, op, "tok", "", http=n, notion_write=False) == {"ok": False, "error": "locked"}
    assert n.calls == [] and item(data, "c-1")["status"] == "open"
    assert F.call_action(data, md(data), "c-1", "tick", "tok", "", http=n)["ok"]
    assert n.sent("PATCH", "/pages/page-a") and item(data, "c-1")["status"] == "done"


def test_remove_in_the_call_window_is_not_gated_and_trashes_a_page_out_of_the_list(data):
    settings(data, notion=NS)
    cache(data, T.N_CACHE, {"database": DB, "tasks": []})
    add_item(data, "c-1", "Fix the login", notion_page="page-a")
    n = notion()
    assert F.call_action(data, md(data), "c-1", "remove", "tok", "", http=n, notion_write=False)["ok"]
    assert [c[2] for c in n.sent("PATCH", "/pages/page-a")] == [{"in_trash": True}] and item(data, "c-1")["status"] == "dropped"


# ---------------------------------------------------------------- the Tracker

def test_the_tracker_rows_local_items_hubspot_tasks_and_the_notion_copy(data, tmp_path):
    settings(data, hubspot={"enabled": True})
    cache(data, T.H_CACHE, {"portal": "4711", "tasks": [{"id": "77", "title": "Call Emily", "status": "NOT_STARTED", "owner": "77"}]})
    add_item(data, "c-1", "Book the venue", due="tomorrow")
    add_item(data, "c-2", "Mike checks the budget", owner="Mike")
    add_item(data, "c-3", "Call Emily", crm_task="77")
    add_item(data, "c-4", "Fix the login", notion_page="page-a")
    mirror = Path(json.loads((data / "projects.json").read_text())["projects"][0]["root"]) / "_notion" / "risks"
    mirror.mkdir(parents=True)
    (mirror / "risk-1.md").write_text('---\nnotion_id: r1\ntitle: "Vendor may slip"\nurl: https://www.notion.so/r1\n'
                                     'properties:\n  "Project": ["Atlas"]\n  "Severity": "High"\n  "Status": "Open"\n---\nbody\n',
                                     encoding="utf-8")
    out = F.tracker(data, notion_on=False)
    rows = {r["id"]: r for r in out["items"]}
    assert set(rows) == {"hs:77", "c:c-1", "c:c-2"}
    assert rows["hs:77"]["owner"] == "me" and rows["hs:77"]["item"] == "c-3" and rows["hs:77"]["callTitle"] == "Weekly sync"
    assert rows["c:c-2"]["owner"] == "Mike" and rows["c:c-1"]["local"] and rows["c:c-1"]["project"] == "Atlas"
    assert rows["c:c-1"]["dueDay"] == "2026-12-21" and rows["c:c-2"]["dueDay"] == ""
    out = F.tracker(data, notion_on=True)
    r1 = next(r for r in out["items"] if r["id"] == "r1")
    assert (r1["kind"], r1["title"], r1["project"], r1["impact"], r1["done"]) == ("risk", "Vendor may slip", "Atlas", "High", False)


def test_new_task_goes_to_the_projects_register(data):
    assert F.new_task_item(data, "atlas", "  Draft the plan ")["ok"]
    i = next(i for i in commitments.load_real(live(data)) if i["text"] == "Draft the plan")
    assert (i["owner"], i["project"], i["by"]) == ("me", "atlas", "app")
    assert F.new_task_item(data, "nope", "x")["error"] == "no_project"


# ---------------------------------------------------------------- the settings

def test_the_hubspot_settings_keep_the_macs_values_only(data):
    settings(data, hubspot={"enabled": True})
    T.h_setup(data, {"queueId": "33", "queueName": "Renewals", "type": "CALL", "priority": "HIGH", "dueDays": 3,
                     "autoAdd": True, "destination": "hubspot", "whose": "4242", "whoseName": "Emily"})
    h = T.h_settings(json.loads((data / "settings.json").read_text()))
    assert (h["queueId"], h["type"], h["priority"], h["dueDays"], h["autoAdd"], h["destination"], h["whose"]) == \
        ("33", "CALL", "HIGH", 3, True, "hubspot", "4242")
    T.h_setup(data, {"dueDays": 5, "type": "drop table", "destination": "slack", "autoAdd": "yes"})
    h2 = T.h_settings(json.loads((data / "settings.json").read_text()))
    assert (h2["dueDays"], h2["type"], h2["destination"], h2["autoAdd"]) == (3, "CALL", "hubspot", True)


def test_the_notion_settings_replace_lists_and_maps(data):
    settings(data, notion={**NS, "projectMap": {"atlas": ["a"], "old": ["b"]}})
    T.n_setup(data, {"personProperty": "Assignee", "personId": "u1", "personName": "Emily", "autoAdd": True,
                     "conditions": [{"property": "Kind", "type": "select", "values": ["Bug"]}],
                     "projectMap": {"atlas": ["proj-atlas"]}}, "tok")
    s = T.n_settings(json.loads((data / "settings.json").read_text()))
    assert s["projectMap"] == {"atlas": ["proj-atlas"]} and s["conditions"][0]["values"] == ["Bug"]
    assert (s["personId"], s["autoAdd"], s["database"]) == ("u1", True, DB)


def test_the_choices_offer_people_of_the_database_when_users_cannot_be_read(data):
    settings(data, notion=NS)
    n = notion({("GET", "/users"): None, ("POST", f"/data_sources/{DB}/query"): {"results": [
        {"id": "p1", "properties": {"Assignee": {"type": "people", "people": [{"id": "u1", "name": "Emily"}]}}}]},
        ("POST", f"/data_sources/{REL}/query"): {"results": [
            {"id": "proj-atlas", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Atlas"}]}}}]}})
    n.status[("GET", "/users")] = 403
    c = F.n_choices(data, "tok", http=n)
    assert c["users"] == [{"id": "u1", "name": "Emily"}] and c["options"]["Kind"] == ["Bug", "Chore"]
    assert c["complete"]["Status"] == ["Done"] and c["related"]["Project"] == [{"value": "proj-atlas", "name": "Atlas"}]
    h = hubspot({("GET", "/properties/tasks/hs_queue_membership_ids"): {"options": [
        {"value": "33", "label": "Renewals"}, {"value": "34", "label": "Old", "hidden": True}]}})
    hc = F.h_choices(data, "key", http=h)
    assert hc["queues"] == [{"value": "33", "label": "Renewals"}] and hc["types"] == []
