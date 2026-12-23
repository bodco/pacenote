"""The PM's Notion and HubSpot tasks for a client without Swift (the Windows client; parity E4). The Mac's
NotionTasksCore, NotionTasks, CRMTasks and CRMTaskFlow (rules/notion-tasks.yaml, rules/hubspot-tasks.yaml): which tasks
are read, how a task is shown, a tick and its Undo, Remove, the offline queue, and a register item linked to a task
following Notion or HubSpot both ways. Nothing is written to Notion or HubSpot without the PM's action; transcript
text is never sent.

The settings are the Mac's keys of settings.json: `notionTasks` and `crm.tasks` (with `crm.ownerId`, the Matching
owner). The caches are the Mac's files: <data>/state/notion-tasks.json and <data>/state/hubspot-tasks.json.

  python -m livetips_m0.task_sources view|sync --data <data> --folder <project>/live      stdin {"notion_token"?,
         "hubspot_key"?, "emails"?}                       -> {"ok", "notion": {...}, "hubspot": {...}}
  python -m livetips_m0.task_sources act --data <data> --source notion|hubspot --op tick|untick|remove|restore
         --id <task id> [--value <before>] [--portal <portal>]                       -> {"ok", "note"?, "undo"?, ...}
  python -m livetips_m0.task_sources setup --data <data> --source notion|hubspot   stdin {..., "patch": {...}}
         -> the settings and the view (a Notion database gets the Mac's defaults from its properties)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import app_settings, commitments, register_view
from .gdrive import _http, _json

Http = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, Dict[str, str], bytes]]

NOTION = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"   # notion_link, wrapup_notion and the Mac's NotionAPI
HUBSPOT = "https://api.hubapi.com"
N_CACHE = "state/notion-tasks.json"
H_CACHE = "state/hubspot-tasks.json"
N_MAX = 1000
H_MAX = 500
LINKS_MAX = 80
REPORT_AFTER = 6           # a queued write that keeps failing is reported after 6 syncs
H_CLOSED = ("COMPLETED", "DEFERRED")
H_PROPS = ["hs_task_subject", "hs_task_status", "hs_timestamp", "hs_task_priority", "hs_task_type", "hubspot_owner_id",
           "hs_queue_membership_ids", "hs_createdate"]
ID_RX = re.compile(r"^[0-9A-Za-z-]{1,64}$")


class ApiError(Exception):
    def __init__(self, status: int, message: str = ""):
        super().__init__(message or f"HTTP {status}")
        self.status, self.message = status, message or f"HTTP {status}"


# ---------------------------------------------------------------- settings

N_DEFAULTS = dict(enabled=False, database="", databaseName="", personProperty="", personId="", personName="",
                  conditions=[], tickProperty="", tickType="", tickValue="", dueProperty="", projectProperty="",
                  projectType="", projectMap={}, workspaceProperty="", workspaceType="", workspaceMap={},
                  sourceProperty="", autoAdd=False, periodDays="all")
H_DEFAULTS = dict(enabled=False, whose="me", whoseName="", queueId="", queueName="", type="TODO", priority="NONE",
                  dueDays=1, autoAdd=False, destination="notion")


def _settings_path(data) -> Path:
    return Path(data) / "settings.json"


def _raw_settings(data) -> dict:
    try:
        o = json.loads(_settings_path(data).read_text(encoding="utf-8"))
        return o if isinstance(o, dict) else {}
    except (OSError, ValueError):
        return {}


def n_settings(st: dict) -> dict:
    """NotionTasksSettings as the Mac decodes it: every key has a default; a wrong type falls back to it."""
    raw = st.get("notionTasks") if isinstance(st.get("notionTasks"), dict) else {}
    out = {}
    for k, d in N_DEFAULTS.items():
        v = raw.get(k, d)
        out[k] = v if isinstance(v, type(d)) else (json.loads(json.dumps(d)))
    out["conditions"] = [{"property": str(c.get("property", "")), "type": str(c.get("type", "")),
                          "values": [str(v) for v in c.get("values") or []]}
                         for c in out["conditions"] if isinstance(c, dict)]
    out["projectMap"] = {str(k): [str(v) for v in vs] for k, vs in out["projectMap"].items() if isinstance(vs, list)}
    return out


def h_settings(st: dict) -> dict:
    crm = st.get("crm") if isinstance(st.get("crm"), dict) else {}
    raw = crm.get("tasks") if isinstance(crm.get("tasks"), dict) else {}
    out = {k: (raw.get(k, d) if isinstance(raw.get(k, d), type(d)) else d) for k, d in H_DEFAULTS.items()}
    out["dueDays"] = max(0, out["dueDays"])
    out["destination"] = "hubspot" if out["destination"] == "hubspot" else "notion"
    return out


def n_ready(s: dict) -> bool:
    return bool(s["enabled"] and s["database"])


def by_person(s: dict) -> bool:
    return bool(s["personProperty"] and s["personId"])


def owner_filter(s: dict, matching: str) -> str:
    """CRMTasksSettings.ownerFilter: "" = anyone; "me" = the Matching owner; else the chosen owner."""
    w = s.get("whose") or "me"
    return "" if w == "anyone" else matching if w == "me" else w


# ---------------------------------------------------------------- Notion (NotionTasksCore)

def condition(c: dict) -> Optional[dict]:
    if not c.get("property") or not c.get("values"):
        return None
    def one(v):
        t = c.get("type")
        if t == "status":
            return {"property": c["property"], "status": {"equals": v}}
        if t == "multi_select":
            return {"property": c["property"], "multi_select": {"contains": v}}
        if t == "checkbox":
            return {"property": c["property"], "checkbox": {"equals": v == "true"}}
        return {"property": c["property"], "select": {"equals": v}}
    parts = [one(v) for v in c["values"]]
    return parts[0] if len(parts) == 1 else {"or": parts}


def n_filter(s: dict, now: Optional[datetime] = None) -> dict:
    """The query filter: the person, every condition (AND) and the period (NotionTasksCore.filter without a scope:
    Home's All projects reads every task)."""
    ands = [{"property": s["personProperty"], "people": {"contains": s["personId"]}}] if by_person(s) else []
    ands += [f for f in (condition(c) for c in s["conditions"]) if f]
    if str(s.get("periodDays", "")).isdigit() and int(s["periodDays"]) > 0:
        since = (now or datetime.now(timezone.utc)) - timedelta(days=int(s["periodDays"]))
        ands.append({"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": since.strftime("%Y-%m-%d")}})
    return {} if not ands else ands[0] if len(ands) == 1 else {"and": ands}


def plain(rich) -> str:
    return "".join(str(r.get("plain_text", "")) for r in rich or [] if isinstance(r, dict))


def values(prop) -> List[str]:
    if not isinstance(prop, dict):
        return []
    t = prop.get("type")
    v = prop.get(t)
    if t in ("status", "select"):
        return [v["name"]] if isinstance(v, dict) and v.get("name") else []
    if t == "multi_select":
        return [o["name"] for o in v or [] if isinstance(o, dict) and o.get("name")]
    if t == "relation":
        return [o["id"] for o in v or [] if isinstance(o, dict) and o.get("id")]
    if t == "checkbox":
        return ["true" if v is True else "false"]
    if t == "date":
        return [str(v["start"])[:10]] if isinstance(v, dict) and v.get("start") else []
    if t in ("title", "rich_text"):
        return [plain(v)]
    return []


def is_open(props: dict, s: dict) -> bool:
    if s["tickProperty"] and s["tickValue"] and s["tickValue"] in values(props.get(s["tickProperty"])):
        return False
    for c in s["conditions"]:
        if c["property"] and c["values"] and not set(values(props.get(c["property"]))) & set(c["values"]):
            return False
    return True


def n_task(page: dict, s: dict) -> Optional[dict]:
    if not isinstance(page, dict) or not page.get("id"):
        return None
    props = page.get("properties") if isinstance(page.get("properties"), dict) else {}
    title = next((plain(p.get("title")) for p in props.values() if isinstance(p, dict) and p.get("type") == "title"), "")
    status_prop = next((c["property"] for c in s["conditions"] if c["type"] in ("status", "select")), s["tickProperty"])
    first = lambda k: (values(props.get(k)) or [""])[0]
    return {"id": page["id"], "title": title.strip() or "Untitled", "url": str(page.get("url") or ""),
            "status": first(status_prop), "due": first(s["dueProperty"]),
            "projectValues": values(props.get(s["projectProperty"])), "workspaceValues": values(props.get(s["workspaceProperty"])),
            "open": is_open(props, s) and page.get("in_trash") is not True and page.get("archived") is not True,
            "tickBefore": first(s["tickProperty"]), "created": str(page.get("created_time") or "")}


def targets(t: dict, s: dict) -> List[str]:
    out = [k for k, vals in s["projectMap"].items() if set(vals) & set(t.get("projectValues") or [])]
    out += ["workspace:" + w for w, page in s["workspaceMap"].items() if page in (t.get("workspaceValues") or [])]
    return sorted(out)


def for_call(tasks: List[dict], s: dict, project: Optional[str], workspace_projects: List[str] = (),
             workspace: Optional[str] = None) -> List[dict]:
    if project is None and workspace is None:
        return []
    want = set(([project] if project else []) + list(workspace_projects) + (["workspace:" + workspace] if workspace else []))
    return [t for t in tasks if t.get("open") and set(targets(t, s)) & want]


def tick_patch(s: dict, value: str) -> dict:
    if s["tickType"] == "checkbox":
        return {s["tickProperty"]: {"checkbox": value == "true"}}
    if s["tickType"] == "status":
        return {s["tickProperty"]: {"status": {"name": value}}}
    return {s["tickProperty"]: {"select": {"name": value}}}


def untick_value(s: dict, before: str) -> str:
    """The value Undo (or a reopen) writes: the one before the tick, else the first value of Show only when."""
    if before and before != s["tickValue"]:
        return before
    return next((c["values"][0] for c in s["conditions"] if c["values"]), "")


def status_groups(prop: dict) -> Tuple[List[str], List[str]]:
    st = prop.get("status") if isinstance(prop.get("status"), dict) else {}
    by_id = {o.get("id"): o.get("name") for o in st.get("options") or [] if isinstance(o, dict)}
    complete = []
    for g in st.get("groups") or []:
        if isinstance(g, dict) and str(g.get("name", "")).lower() == "complete":
            complete = [by_id[i] for i in g.get("option_ids") or [] if by_id.get(i)]
    every = [o.get("name") for o in st.get("options") or [] if isinstance(o, dict) and o.get("name")]
    return [n for n in every if n not in complete], complete


def _key(s: str) -> str:
    return re.sub(r"[^\w]|_", "", unicodedata.normalize("NFKC", s).lower())


def auto_match(projects: List[dict], options: List[dict]) -> Dict[str, List[str]]:
    """NotionTasksCore.autoMatch: a Pacenote project and a Notion value of the same name (or slug)."""
    out = {}
    for p in projects:
        o = next((o for o in options if _key(o["name"]) in (_key(p["name"]), _key(p["slug"]))), None)
        if o:
            out[p["slug"]] = [o["value"]]
    return out


def suggest(props: dict, projects: List[dict], related: List[dict] = ()) -> dict:
    """The Mac's defaults for a new tasks database (rules/notion-tasks.yaml > settings): the first person property,
    Show only when = every value of the status but its Complete group, the tick = the first Complete value, the first
    date property as Due, and the project property matched to Pacenote projects by name."""
    of = lambda *types: [(k, p) for k, p in sorted(props.items()) if isinstance(p, dict) and p.get("type") in types]
    out: dict = {"personProperty": next((k for k, _ in of("people")), ""), "conditions": [], "tickProperty": "",
                 "tickType": "", "tickValue": "", "dueProperty": next((k for k, _ in of("date")), ""),
                 "projectProperty": "", "projectType": "", "projectMap": {}}
    status = next(((k, p) for k, p in of("status")), None)
    if status:
        opn, done = status_groups(status[1])
        if opn:
            out["conditions"] = [{"property": status[0], "type": "status", "values": opn}]
        if done:
            out.update(tickProperty=status[0], tickType="status", tickValue=done[0])
    if not out["tickProperty"]:
        box = next(((k, p) for k, p in of("checkbox") if _key(k) in ("done", "complete", "completed")), None)
        if box:
            out.update(tickProperty=box[0], tickType="checkbox", tickValue="true")
    cand = of("relation", "select", "multi_select")
    proj = next(((k, p) for k, p in cand if _key(k) in ("project", "projects")), None) or next(((k, p) for k, p in of("relation")), None)
    if proj:
        k, p = proj
        out.update(projectProperty=k, projectType=p["type"])
        if p["type"] == "relation":
            options = list(related)
        else:
            options = [{"value": o["name"], "name": o["name"]} for o in (p.get(p["type"]) or {}).get("options") or []
                       if isinstance(o, dict) and o.get("name")]
        out["projectMap"] = auto_match(projects, options)
    return out


# ---------------------------------------------------------------- HubSpot (CRMTasks)

def search_body(owner: str, queue: str, after: str = "", limit: int = 100) -> dict:
    f = [{"propertyName": "hs_task_status", "operator": "NOT_IN", "values": sorted(H_CLOSED)}]
    if owner:
        f.append({"propertyName": "hubspot_owner_id", "operator": "EQ", "value": owner})
    if queue:
        f.append({"propertyName": "hs_queue_membership_ids", "operator": "CONTAINS_TOKEN", "value": queue})
    b = {"filterGroups": [{"filters": f}], "properties": H_PROPS,
         "sorts": [{"propertyName": "hs_timestamp", "direction": "ASCENDING"}], "limit": limit}
    if after:
        b["after"] = after
    return b


def _hp(o: dict, k: str) -> str:
    v = (o.get("properties") or {}).get(k)
    return "" if v is None else str(v)


def h_task(o: dict) -> Optional[dict]:
    tid = str(o.get("id") or "") if isinstance(o, dict) else ""
    if not tid:
        return None
    title = _hp(o, "hs_task_subject").strip()
    return {"id": tid, "title": title or "Untitled", "status": _hp(o, "hs_task_status") or "NOT_STARTED",
            "due": _hp(o, "hs_timestamp")[:10], "priority": _hp(o, "hs_task_priority"), "type": _hp(o, "hs_task_type"),
            "owner": _hp(o, "hubspot_owner_id"), "companyIds": [], "dealIds": [], "contactIds": [],
            "created": _hp(o, "hs_createdate")}


def h_open(t: dict) -> bool:
    return t.get("status") not in H_CLOSED


def h_url(portal: str, region: str, tid: str) -> str:
    if not portal:
        return ""
    host = "app-eu1.hubspot.com" if str(region).lower().startswith("eu") else "app.hubspot.com"
    return f"https://{host}/tasks/{portal}/view/all/task/{tid}"


def sync_op(status: str, done_source: str, task: Optional[dict]) -> Optional[str]:
    """CRMTasks.syncOp: what a sync does with a register item linked to a HubSpot task (None = HubSpot said 404)."""
    if task is None:
        return "crm_unlink"
    if status == "open" and not h_open(task):
        return "done"
    if status == "done" and h_open(task) and done_source == "hubspot":
        return "reopen"
    return None


def h_for_call(tasks: List[dict], refs: List[Tuple[str, str]]) -> List[dict]:
    deals = {i for t, i in refs if t == "deals"}
    cos = {i for t, i in refs if t == "companies"}
    people = {i for t, i in refs if t == "contacts"}
    if not (deals or cos or people):
        return []
    return [t for t in tasks if h_open(t) and (deals & set(t["dealIds"]) or cos & set(t["companyIds"]) or people & set(t["contactIds"]))]


# ---------------------------------------------------------------- caches and the register

def _read(p: Path) -> dict:
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
        return o if isinstance(o, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p: Path, o: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8", newline="")
    os.replace(tmp, p)


def _projects(data) -> List[dict]:
    from .projects import Registry
    try:
        return Registry(data).projects
    except Exception:  # noqa: BLE001 - a broken projects.json shows no names, never an error
        return []


def _lives(data, folder) -> List[Path]:
    """Every register folder of every project (the Mac's Register.folders), the current one first."""
    out, seen = [], set()
    for f in [Path(folder)] if folder else []:
        out.append(f); seen.add(str(f).lower())
    for p in _projects(data):
        if p.get("root"):
            f = Path(p["root"]) / "live"
            if str(f).lower() not in seen and f.is_dir():
                out.append(f); seen.add(str(f).lower())
    return out


def linked_items(data, folder, dropped: bool = False) -> List[dict]:
    """Register items linked to Notion pages or HubSpot tasks, one per item, with the folders that hold it (a dropped
    one only for an Undo of Remove)."""
    by_id: Dict[str, dict] = {}
    for live in _lives(data, folder):
        for reg in register_view.registers(live):
            try:
                items = commitments.load_real(reg)
            except (OSError, ValueError):
                continue
            for i in items:
                if not (i.get("notion_page") or i.get("crm_task")) or i.get("status") == "dropped" and not dropped:
                    continue
                k = i["id"]
                if k in by_id:
                    by_id[k]["folders"].append(str(reg))
                else:
                    by_id[k] = {**i, "folders": [str(reg)], "live": str(live)}
    return list(by_id.values())


def mark(item: dict, op: str, source: str = "manual") -> None:
    e = {"op": op, "id": item["id"], "at": commitments.now_iso()}
    if op == "unlink":
        e["reason"] = "removed"
    if op == "done":
        e["source"] = source
    for f in item.get("folders") or []:
        commitments.append(f, [e])


def _linked(data, folder, field: str, tid: str, portal: str = "", dropped: bool = False) -> Optional[dict]:
    return next((i for i in linked_items(data, folder, dropped) if i.get(field) == tid
                 and (field != "crm_task" or not portal or i.get("crm_portal") in ("", portal))), None)


# ---------------------------------------------------------------- the two services

def n_call(token: str, method: str, path: str, body=None, http: Http = _http) -> dict:
    h = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION, "Accept": "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    code, _h, raw = http(method, NOTION + path, h, data)
    if 200 <= code < 300:
        return _json(raw)
    msg = str(_json(raw).get("message") or "")[:200] if code else "Notion could not be reached"
    raise ApiError(code, msg)


def h_call(key: str, method: str, path: str, body=None, http: Http = _http, sleep=time.sleep) -> dict:
    from .hubspot import CRMError, HubSpot
    try:
        return HubSpot(key, http=http, sleep=sleep).call(method, path, body)
    except CRMError as e:
        raise ApiError(e.code, e.message) from None


def _refusal(status: int) -> bool:
    """A 4xx (not 404, 408, 429) is a refusal; a 5xx, 408, 429 or no answer keeps a write queued."""
    return 400 <= status < 500 and status not in (404, 408, 429)


def _ago(ts: float) -> float:
    return round(time.time() - ts, 1) if ts else -1


def n_sync(data, folder, token: str, http: Http = _http) -> dict:
    s = n_settings(_raw_settings(data))
    path = Path(data) / N_CACHE
    cache = _read(path)
    if not n_ready(s) or not token:
        return cache
    left = []
    for p in cache.get("pending") or []:
        try:
            n_call(token, "PATCH", f"/pages/{p['page']}", p.get("body") or {}, http)
        except ApiError as e:
            if e.status == 0 or not _refusal(e.status):
                left.append(p)
        except (KeyError, TypeError):
            continue
    cache["pending"] = left
    out, cursor = [], None
    try:
        while True:
            body = {"page_size": 100}
            f = n_filter(s)
            if f:
                body["filter"] = f
            if cursor:
                body["start_cursor"] = cursor
            r = n_call(token, "POST", f"/data_sources/{s['database']}/query", body, http)
            out += [t for t in (n_task(p, s) for p in r.get("results") or []) if t]
            cursor = r.get("next_cursor") if r.get("has_more") else None
            if not cursor or len(out) >= N_MAX:
                break
    except ApiError as e:
        cache["error"] = "offline" if e.status == 0 else "no_access" if e.status in (401, 403, 404) else "notion"
        _write(path, cache)
        return cache
    cache.update(tasks=[t for t in out if t["open"]][:N_MAX], synced=time.time(), error="", database=s["database"])
    _write(path, cache)
    n_links(data, folder, token, s, cache["tasks"], http)
    return cache


def n_links(data, folder, token, s, tasks, http) -> None:
    """rules/notion-tasks.yaml > both_ways: a linked item closed or reopened in Notion follows in the register; a page
    removed in Notion unlinks the item, which stays open."""
    shown = {t["id"] for t in tasks}
    for c in [i for i in linked_items(data, folder) if i.get("notion_page")][:LINKS_MAX]:
        inside = c["notion_page"] in shown
        if c["status"] == "open" and inside:
            continue
        if c["status"] == "done" and not inside and c.get("done_source") != "notion":
            continue
        try:
            p = n_call(token, "GET", f"/pages/{c['notion_page']}", None, http)
        except ApiError as e:
            if e.status == 404 and c["status"] == "open":
                mark(c, "unlink")
            continue
        if p.get("in_trash") is True or p.get("archived") is True:
            if c["status"] == "open":
                mark(c, "unlink")
            continue
        t = n_task(p, s)
        if t and c["status"] == "open" and not t["open"]:
            mark(c, "done", "notion")
        elif t and c["status"] == "done" and t["open"]:
            mark(c, "reopen")


def _portal(key: str, http: Http) -> Tuple[str, str]:
    r = h_call(key, "GET", "/account-info/v3/details", None, http)
    return str(r.get("portalId") or ""), str(r.get("dataHostingLocation") or "")


def h_owner(data, key: str, emails: List[str], http: Http) -> str:
    """The Matching owner (crm.ownerId). While the PM has not chosen one (ownerAuto), the HubSpot owner whose email is
    one of the PM's is picked and kept, as the Mac does."""
    crm = _raw_settings(data).get("crm") or {}
    if crm.get("ownerId") or crm.get("ownerAuto") is False:
        return str(crm.get("ownerId") or "")
    for e in emails or []:
        try:
            r = h_call(key, "GET", "/crm/v3/owners?email=" + _q(e) + "&limit=1", None, http)
        except ApiError:
            return ""
        o = next(iter(r.get("results") or []), None)
        if o and o.get("id"):
            name = " ".join(x for x in (o.get("firstName"), o.get("lastName")) if x) or str(o.get("email") or "")
            app_settings.set_values({"crm": {"ownerId": str(o["id"]), "ownerName": name}}, _settings_path(data))
            return str(o["id"])
    return ""


def _q(s: str) -> str:
    from urllib.parse import quote
    return quote(str(s), safe="")


def h_sync(data, folder, key: str, emails: List[str] = (), http: Http = _http) -> dict:
    st = _raw_settings(data)
    s = h_settings(st)
    path = Path(data) / H_CACHE
    cache = _read(path)
    if not s["enabled"] or not key:
        return cache
    try:
        portal, region = _portal(key, http)
    except ApiError as e:
        cache["error"] = _h_error(e)
        _write(path, cache)
        return cache
    if cache.get("portal") and cache["portal"] != portal:
        for p in cache.get("pending") or []:       # a queued Remove of the other account gives its item back
            if p.get("op") == "delete" and p.get("item"):
                it = _linked(data, folder, "crm_task", p["task"], "") or {"id": p["item"], "folders": p.get("folders") or []}
                mark(it, "reopen")
        cache = {"note": "account_changed"}
    cache.update(portal=portal, region=region)
    report = h_flush(data, folder, key, cache, http)
    owner = owner_filter(s, h_owner(data, key, emails, http))
    if s.get("whose", "me") == "me" and not owner:
        cache.update(tasks=[], synced=time.time(), error="no_owner")
        _write(path, cache)
        return cache
    out, after = [], ""
    try:
        while True:
            r = h_call(key, "POST", "/crm/v3/objects/tasks/search", search_body(owner, s["queueId"], after), http)
            out += [t for t in (h_task(o) for o in r.get("results") or []) if t]
            after = str(((r.get("paging") or {}).get("next") or {}).get("after") or "")
            if not after or len(out) >= H_MAX:
                break
        for to, field in (("deals", "dealIds"), ("companies", "companyIds"), ("contacts", "contactIds")):
            by = {t["id"]: t for t in out}
            ids = list(by)
            for i in range(0, len(ids), 100):
                r = h_call(key, "POST", f"/crm/v4/associations/tasks/{to}/batch/read",
                           {"inputs": [{"id": x} for x in ids[i:i + 100]]}, http)
                for row in r.get("results") or []:
                    t = by.get(str((row.get("from") or {}).get("id") or ""))
                    if t:
                        t[field] = [str(x.get("toObjectId")) for x in row.get("to") or [] if x.get("toObjectId")]
    except ApiError as e:
        cache["error"] = _h_error(e)
        _write(path, cache)
        return cache
    deleting = {p["task"] for p in cache.get("pending") or [] if p.get("op") == "delete"}
    cache.update(tasks=[t for t in out[:H_MAX] if h_open(t) and t["id"] not in deleting], synced=time.time(),
                 error="", refused=report)
    _write(path, cache)
    h_links(data, folder, key, cache, http)
    return cache


def _h_error(e: ApiError) -> str:
    if e.status == 0:
        return "offline"
    if e.status in (401, 403):
        return e.message
    return "hubspot"


def h_links(data, folder, key, cache, http) -> None:
    by = {t["id"]: t for t in cache.get("tasks") or []}
    portal = cache.get("portal", "")
    for c in [i for i in linked_items(data, folder) if i.get("crm_task") and i.get("crm_portal") == portal][:LINKS_MAX]:
        t = by.get(c["crm_task"])
        if t is None:
            try:
                t = h_task(h_call(key, "GET", f"/crm/v3/objects/tasks/{c['crm_task']}?properties=" + ",".join(H_PROPS), None, http))
            except ApiError as e:
                if e.status != 404:
                    continue
                t = None
        op = sync_op(c["status"], c.get("done_source", ""), t)
        if op:
            mark(c, op, "hubspot" if op == "done" else "removed")


def h_flush(data, folder, key, cache, http) -> List[dict]:
    """The queued writes in order; a refused one gives its item back and is reported; one that keeps failing stays,
    reported after 6 syncs."""
    left, report = [], []
    for p in cache.get("pending") or []:
        if p.get("portal") and p["portal"] != cache.get("portal"):
            continue
        if any(q.get("task") == p.get("task") for q in left):   # an earlier write of the same task still waits
            left.append(p)
            continue
        try:
            if p.get("op") == "delete":
                h_call(key, "DELETE", f"/crm/v3/objects/tasks/{p['task']}", None, http)
            else:
                h_call(key, "PATCH", f"/crm/v3/objects/tasks/{p['task']}", {"properties": {"hs_task_status": p["status"]}}, http)
        except ApiError as e:
            if e.status == 404:
                continue
            if _refusal(e.status):
                report.append({"title": p.get("title", ""), "reason": e.message})
                it = _linked(data, folder, "crm_task", p["task"], cache.get("portal", ""))
                if it and p.get("op") == "delete":
                    mark(it, "reopen")
                continue
            p["tries"] = int(p.get("tries") or 0) + 1
            if p["tries"] >= REPORT_AFTER:
                report.append({"title": p.get("title", ""), "reason": e.message})
            left.append(p)
        except KeyError:
            continue
    cache["pending"] = left
    return report


# ---------------------------------------------------------------- actions

def n_act(data, folder, op: str, tid: str, value: str, token: str, http: Http = _http) -> dict:
    s = n_settings(_raw_settings(data))
    path = Path(data) / N_CACHE
    cache = _read(path)
    tasks = cache.get("tasks") or []
    t = next((x for x in tasks if x["id"] == tid), None)
    item = _linked(data, folder, "notion_page", tid, dropped=op == "restore")
    if op in ("tick", "untick"):
        if not s["tickProperty"]:
            return {"ok": False, "error": "no_tick"}
        before = t["tickBefore"] if t else value
        v = s["tickValue"] if op == "tick" else untick_value(s, value)
        body = {"properties": tick_patch(s, v)}
        if op == "tick":
            cache["tasks"] = [x for x in tasks if x["id"] != tid]
        elif t is None and isinstance(cache.get("gone"), dict) and tid in cache["gone"]:
            cache["tasks"] = tasks + [cache["gone"].pop(tid)]
        if item:
            mark(item, "done" if op == "tick" else "reopen")
        try:
            n_call(token, "PATCH", f"/pages/{tid}", body, http)
        except ApiError as e:
            if e.status == 0 or not _refusal(e.status) and e.status != 404:
                cache.setdefault("pending", []).append({"page": tid, "body": body})
                _keep(cache, t, op)
                _write(path, cache)
                return {"ok": True, "queued": True}
            cache["tasks"] = tasks
            if item:
                mark(item, "reopen" if op == "tick" else "done")
            _write(path, cache)
            return {"ok": False, "error": "refused", "reason": e.message}
        _keep(cache, t, op)
        _write(path, cache)
        return {"ok": True, "note": "set_to", "title": t["title"] if t else "", "value": v,
                "undo": {"op": "untick", "id": tid, "value": before} if op == "tick" else None}
    if op in ("remove", "restore"):
        trash = op == "remove"
        if trash:
            cache["tasks"] = [x for x in tasks if x["id"] != tid]
            if item:
                mark(item, "drop")
        try:
            n_call(token, "PATCH", f"/pages/{tid}", {"in_trash": trash}, http)
        except ApiError as e:
            if trash:      # Notion refused: the item stays out of On you, the toast offers Open
                _keep(cache, t, "tick")
                _write(path, cache)
            return {"ok": False, "error": "remove_refused", "url": t["url"] if t else "", "reason": e.message}
        if trash:
            _keep(cache, t, "tick")
        else:
            back = (cache.get("gone") or {}).pop(tid, None)
            if back and not any(x["id"] == tid for x in cache.get("tasks") or []):
                cache["tasks"] = (cache.get("tasks") or []) + [back]
            if item:
                mark(item, "reopen")
        _write(path, cache)
        return {"ok": True, "note": "removed" if trash else "restored",
                "undo": {"op": "restore", "id": tid} if trash else None}
    return {"ok": False, "error": "unknown op"}


def _keep(cache: dict, t: Optional[dict], op: str) -> None:
    """A ticked or removed task is kept aside (state/notion-tasks.json > gone) so Undo can put it back."""
    gone = cache.get("gone") if isinstance(cache.get("gone"), dict) else {}
    if t and op == "tick":
        gone[t["id"]] = t
    cache["gone"] = dict(list(gone.items())[-50:])


def h_act(data, folder, op: str, tid: str, value: str, at: str, key: str, http: Http = _http) -> dict:
    path = Path(data) / H_CACHE
    cache = _read(path)
    tasks = cache.get("tasks") or []
    t = next((x for x in tasks if x["id"] == tid), None)
    try:
        portal = _portal(key, http)[0]
    except ApiError as e:
        portal = cache.get("portal", "") if e.status == 0 else ""
        if e.status != 0:
            return {"ok": False, "error": "refused", "reason": e.message}
    if at and portal and at != portal:
        return {"ok": False, "error": "account_changed"}
    item = _linked(data, folder, "crm_task", tid, portal)
    title = t["title"] if t else (item or {}).get("text", "")
    if op in ("tick", "untick"):
        before = t["status"] if t else (value or "NOT_STARTED")
        status = "COMPLETED" if op == "tick" else (value if value and value not in H_CLOSED else "NOT_STARTED")
        if op == "tick":
            cache["tasks"] = [x for x in tasks if x["id"] != tid]
            _keep(cache, t, "tick")
        else:
            back = (cache.get("gone") or {}).pop(tid, None)
            if back and not t:
                back["status"] = status
                cache["tasks"] = tasks + [back]
        if item:
            mark(item, "done" if op == "tick" else "reopen")
        queued = any(p.get("task") == tid for p in cache.get("pending") or [])
        try:
            if queued:
                raise ApiError(0)
            h_call(key, "PATCH", f"/crm/v3/objects/tasks/{tid}", {"properties": {"hs_task_status": status}}, http)
        except ApiError as e:
            if e.status == 0 or not _refusal(e.status) and e.status != 404:
                cache.setdefault("pending", []).append({"op": "status", "task": tid, "status": status, "portal": portal,
                                                        "title": title})
                _write(path, cache)
                return {"ok": True, "queued": True, "undo": _h_undo(op, tid, before, portal)}
            cache["tasks"] = tasks
            if item:
                mark(item, "reopen" if op == "tick" else "done")
            _write(path, cache)
            return {"ok": False, "error": "refused", "reason": e.message}
        _write(path, cache)
        return {"ok": True, "note": "completed" if op == "tick" else "reopened", "title": title,
                "undo": _h_undo(op, tid, before, portal)}
    if op == "remove":           # sent after the page's 8 s Undo; Undo before that writes nothing
        cache["tasks"] = [x for x in tasks if x["id"] != tid]
        if item:
            mark(item, "drop")
        try:
            h_call(key, "DELETE", f"/crm/v3/objects/tasks/{tid}", None, http)
        except ApiError as e:
            if e.status == 0 or not _refusal(e.status) and e.status != 404:
                cache.setdefault("pending", []).append({"op": "delete", "task": tid, "portal": portal, "title": title,
                                                        "item": (item or {}).get("id", ""), "folders": (item or {}).get("folders", [])})
                _write(path, cache)
                return {"ok": True, "queued": True}
            if e.status != 404:
                cache["tasks"] = tasks
                if item:
                    mark(item, "reopen")
                _write(path, cache)
                return {"ok": False, "error": "remove_refused", "reason": e.message,
                        "url": h_url(portal, cache.get("region", ""), tid)}
        _write(path, cache)
        return {"ok": True, "note": "removed"}
    return {"ok": False, "error": "unknown op"}


def _h_undo(op: str, tid: str, before: str, portal: str) -> Optional[dict]:
    return {"op": "untick", "id": tid, "value": before, "portal": portal} if op == "tick" else None


# ---------------------------------------------------------------- the view and the setup

def view(data, folder) -> dict:
    st = _raw_settings(data)
    ns, hs = n_settings(st), h_settings(st)
    nc, hc = _read(Path(data) / N_CACHE), _read(Path(data) / H_CACHE)
    projects = _projects(data)
    names = {p["slug"]: p["name"] for p in projects}
    links = linked_items(data, folder)
    by_page = {i["notion_page"]: i for i in links if i.get("notion_page")}
    by_task = {i["crm_task"]: i for i in links if i.get("crm_task") and i.get("crm_portal") in ("", hc.get("portal", ""))}

    def link(i):
        return {"id": i["id"], "call": i.get("call", ""), "live": i.get("live", "")} if i else None

    ntasks = []
    if n_ready(ns) and nc.get("database", ns["database"]) == ns["database"]:
        for t in nc.get("tasks") or []:
            ts = targets(t, ns)
            name = next((k[10:] if k.startswith("workspace:") else names.get(k, k) for k in ts), "")
            ntasks.append({"id": t["id"], "title": t["title"], "url": t.get("url", ""), "status": t.get("status", ""),
                           "due": t.get("due", ""), "project": name, "projects": ts, "tickBefore": t.get("tickBefore", ""),
                           "linked": link(by_page.get(t["id"]))})
    me = str((st.get("crm") or {}).get("ownerId") or "")
    htasks = []
    if hs["enabled"]:
        for t in hc.get("tasks") or []:
            htasks.append({"id": t["id"], "title": t["title"], "status": t["status"], "due": t.get("due", ""),
                           "owner": "me" if not t.get("owner") or t["owner"] == me else t["owner"],
                           "url": h_url(hc.get("portal", ""), hc.get("region", ""), t["id"]),
                           "linked": link(by_task.get(t["id"]))})
    return {"ok": True,
            "notion": {"enabled": ns["enabled"], "ready": n_ready(ns), "database": ns["databaseName"] or ns["database"],
                       "tickValue": ns["tickValue"], "tickProperty": ns["tickProperty"], "dueProperty": ns["dueProperty"],
                       "projectProperty": ns["projectProperty"], "mapped": len(ns["projectMap"]),
                       "conditions": ns["conditions"], "tasks": ntasks, "synced": nc.get("synced", 0),
                       "error": nc.get("error", "") if n_ready(ns) else "", "waiting": len(nc.get("pending") or []),
                       "settings": ns},
            "hubspot": {"enabled": hs["enabled"], "whose": hs["whose"], "tasks": htasks, "synced": hc.get("synced", 0),
                        "portal": hc.get("portal", ""), "error": hc.get("error", "") if hs["enabled"] else "",
                        "waiting": len(hc.get("pending") or []), "refused": hc.get("refused") or [],
                        "note": hc.get("note", ""), "settings": hs}}


def n_setup(data, patch: dict, token: str, http: Http = _http) -> dict:
    """Settings > Notion > Tasks: on, off, or a database. A new database gets the Mac's defaults from its properties."""
    clean = {k: patch[k] for k in ("enabled", "periodDays") if k in patch}
    clean.update(n_choice_patch(patch))
    if patch.get("database"):
        ds = str(patch["database"])
        if not ID_RX.match(ds):
            return {"ok": False, "error": "bad_database"}
        try:
            r = n_call(token, "GET", f"/data_sources/{ds}", None, http)
        except ApiError as e:
            return {"ok": False, "error": "offline" if e.status == 0 else "no_access"}
        props = r.get("properties") if isinstance(r.get("properties"), dict) else {}
        projects = _projects(data)
        related = []
        proj = suggest(props, projects)
        if proj["projectType"] == "relation":
            rel = (props.get(proj["projectProperty"]) or {}).get("relation") or {}
            src = rel.get("data_source_id") or ""
            if src and ID_RX.match(src):
                try:
                    q = n_call(token, "POST", f"/data_sources/{src}/query", {"page_size": 100}, http)
                    for p in q.get("results") or []:
                        t = next((plain(v.get("title")) for v in (p.get("properties") or {}).values()
                                  if isinstance(v, dict) and v.get("type") == "title"), "")
                        if p.get("id") and t:
                            related.append({"value": p["id"], "name": t})
                except ApiError:
                    pass
            proj = suggest(props, projects, related)
        clean.update(proj, database=ds, databaseName=str(patch.get("databaseName") or plain(r.get("title")) or "")[:120],
                     personId="", personName="", enabled=True)
        _write(Path(data) / N_CACHE, {})
    app_settings.set_values({"notionTasks": clean}, _settings_path(data))
    if any(k in clean for k in N_REPLACED):      # lists and maps are replaced, not merged
        st = _raw_settings(data)
        st.setdefault("notionTasks", {}).update({k: clean[k] for k in N_REPLACED if k in clean})
        _write(_settings_path(data), st)
    return {"ok": True}


N_REPLACED = ("conditions", "projectMap", "workspaceMap")
N_TEXT = ("personProperty", "personId", "personName", "tickProperty", "tickType", "tickValue", "dueProperty",
          "projectProperty", "projectType", "workspaceProperty", "workspaceType", "sourceProperty")
H_DUE_DAYS = (0, 1, 3, 7)


def _str_list(v, n: int = 50) -> List[str]:
    return [str(x)[:200] for x in v[:n]] if isinstance(v, list) else []


def n_choice_patch(patch: dict) -> dict:
    """E4 part 2: the rest of Settings > Notion > Tasks (who "On me" means, Show only when, the tick, the due date, the
    project and workspace values, the source line, the automatic add after a call), checked by type."""
    out = {k: str(patch[k])[:200] for k in N_TEXT if isinstance(patch.get(k), str)}
    if isinstance(patch.get("autoAdd"), bool):
        out["autoAdd"] = patch["autoAdd"]
    if isinstance(patch.get("conditions"), list):
        out["conditions"] = [{"property": str(c.get("property", ""))[:200], "type": str(c.get("type", ""))[:20],
                              "values": _str_list(c.get("values"))}
                             for c in patch["conditions"][:10] if isinstance(c, dict)]
    if isinstance(patch.get("projectMap"), dict):
        out["projectMap"] = {str(k)[:200]: _str_list(v) for k, v in list(patch["projectMap"].items())[:500]
                             if isinstance(v, list) and v}
    if isinstance(patch.get("workspaceMap"), dict):
        out["workspaceMap"] = {str(k)[:200]: str(v)[:200] for k, v in list(patch["workspaceMap"].items())[:200]
                               if isinstance(v, str) and v}
    return out


def h_setup(data, patch: dict) -> dict:
    """Settings > HubSpot > Tasks: on, off, whose, the queue, the type, the priority, the due days, the automatic add
    after a call and, when Notion tasks are set up too, where new tasks go."""
    clean = {}
    if "enabled" in patch:
        clean["enabled"] = bool(patch["enabled"])
    w = patch.get("whose")
    if w in ("me", "anyone") or isinstance(w, str) and re.fullmatch(r"\d{1,20}", w):
        clean["whose"] = w
        clean["whoseName"] = str(patch.get("whoseName") or "")[:120] if w not in ("me", "anyone") else ""
    if isinstance(patch.get("queueId"), str) and re.fullmatch(r"\d{0,20}", patch["queueId"]):
        clean["queueId"], clean["queueName"] = patch["queueId"], str(patch.get("queueName") or "")[:120]
    for k in ("type", "priority"):
        if isinstance(patch.get(k), str) and re.fullmatch(r"[A-Z_]{1,40}", patch[k]):
            clean[k] = patch[k]
    if patch.get("dueDays") in H_DUE_DAYS and not isinstance(patch.get("dueDays"), bool):
        clean["dueDays"] = patch["dueDays"]
    if isinstance(patch.get("autoAdd"), bool):
        clean["autoAdd"] = patch["autoAdd"]
    if patch.get("destination") in ("notion", "hubspot"):
        clean["destination"] = patch["destination"]
    app_settings.set_values({"crm": {"tasks": clean}}, _settings_path(data))
    if "whose" in clean or "queueId" in clean:      # another filter: the next sync reads the list again
        cache = _read(Path(data) / H_CACHE)
        if cache.get("tasks"):
            cache["tasks"], cache["synced"] = [], 0
            _write(Path(data) / H_CACHE, cache)
    return {"ok": True}


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("view", "sync", "act", "setup"))
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--folder", default="")
    ap.add_argument("--source", choices=("notion", "hubspot", "both"), default="both")
    ap.add_argument("--id", default="")
    ap.add_argument("--value", default="")
    ap.add_argument("--portal", default="")
    ap.add_argument("--op", dest="action", default="")
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
    except ValueError:
        req = {}
    req = req if isinstance(req, dict) else {}
    tok, key = str(req.get("notion_token") or ""), str(req.get("hubspot_key") or "")
    try:
        if a.op == "sync":
            if a.source in ("notion", "both"):
                n_sync(a.data, a.folder, tok)
            if a.source in ("hubspot", "both"):
                h_sync(a.data, a.folder, key, [str(e) for e in req.get("emails") or []][:10])
            out = view(a.data, a.folder)
        elif a.op == "act":
            if not ID_RX.match(a.id):
                raise ValueError("Which task?")
            if a.source == "notion":
                out = n_act(a.data, a.folder, a.action, a.id, a.value, tok)
            else:
                out = h_act(a.data, a.folder, a.action, a.id, a.value, a.portal, key)
        elif a.op == "setup":
            patch = req.get("patch") if isinstance(req.get("patch"), dict) else {}
            out = n_setup(a.data, patch, tok) if a.source == "notion" else h_setup(a.data, patch)
            if out.get("ok"):
                out = {**view(a.data, a.folder), "setup": True}
        else:
            out = view(a.data, a.folder)
    except (ValueError, OSError) as e:
        out = {"ok": False, "error": str(e)[:200]}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
