"""The rest of the PM's tasks for a client without Swift (the Windows client; parity E4, part 2): what the Mac's
NotionTasks, HubSpotTasks, CRMTaskFlow, Tracker and OnYouView do on top of livetips_m0.task_sources.

- Add to Notion tasks / Add to HubSpot tasks on a register item owned by me (a twin with 60% of the words is linked
  instead of created; rules/notion-tasks.yaml > after_call, rules/hubspot-tasks.yaml > after_call).
- The automatic add after a call: only with the switch on (notionTasks.autoAdd, crm.tasks.autoAdd, both off by
  default as on the Mac) and to one destination when both are set up (crm.tasks.destination). Undo of what it made.
- A tick or Remove on a register item linked to a task, wherever it is shown and whether the task is in the list or
  not (HubSpot: the saved task id and portal; Notion: the page when it is in the list, else the register alone).
- The call window's On me groups (Prompter's setOnYou payload) and its ticks and Removes by id.
- The Tracker's rows: local items, the Notion copy's tasks, decisions and risks (`_notion/` of the work folder and of
  the projects), the HubSpot tasks; colleagues' items of organization projects come from org_projects in the window.

Nothing is written to Notion or HubSpot without the PM's action or the PM's switch; transcript text is never sent.

  python -m livetips_m0.task_flow choices --data <data> --source notion|hubspot       stdin {"notion_token"|"hubspot_key"}
  python -m livetips_m0.task_flow add --data <data> --folder <live> --id <item> --source notion|hubspot [--lang en|uk]
  python -m livetips_m0.task_flow after_call --data <data> --file <transcript> [--lang en|uk]
  python -m livetips_m0.task_flow undo_adds --data <data> --source notion|hubspot --file <transcript>   stdin {..., "ids"}
  python -m livetips_m0.task_flow item --data <data> --folder <live> --id <item> --op done|reopen|drop
  python -m livetips_m0.task_flow call_payload --data <data> --file <transcript> [--lang en|uk]
  python -m livetips_m0.task_flow call_action --data <data> --file <transcript> --id <id> --op tick|untick|remove
  python -m livetips_m0.task_flow tracker --data <data> [--notion-on]
  python -m livetips_m0.task_flow new_task --data <data> --project <slug>          stdin {"text"}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import app_settings, call_layout, callinfo, commitments, register_view
from . import task_sources as TS
from .call_sync import due_date
from .gdrive import _http

FROM_CALL = {"en": "From the call {title}, {date}", "uk": "\u0417 \u0434\u0437\u0432\u0456\u043d\u043a\u0430 {title}, {date}"}
H_STATUS = {
    "en": {"NOT_STARTED": "Not started", "IN_PROGRESS": "In progress", "WAITING": "Waiting", "COMPLETED": "Completed",
           "DEFERRED": "Deferred"},
    "uk": {"NOT_STARTED": "\u041d\u0435 \u0440\u043e\u0437\u043f\u043e\u0447\u0430\u0442\u043e",
           "IN_PROGRESS": "\u0423 \u0440\u043e\u0431\u043e\u0442\u0456", "WAITING": "\u041e\u0447\u0456\u043a\u0443\u0454",
           "COMPLETED": "\u0412\u0438\u043a\u043e\u043d\u0430\u043d\u043e",
           "DEFERRED": "\u0412\u0456\u0434\u043a\u043b\u0430\u0434\u0435\u043d\u043e"},
}
MONTHS = {"en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
          "uk": ["\u0441\u0456\u0447.", "\u043b\u044e\u0442.", "\u0431\u0435\u0440.", "\u043a\u0432\u0456\u0442.",
                 "\u0442\u0440\u0430\u0432.", "\u0447\u0435\u0440\u0432.", "\u043b\u0438\u043f.", "\u0441\u0435\u0440\u043f.",
                 "\u0432\u0435\u0440.", "\u0436\u043e\u0432\u0442.", "\u043b\u0438\u0441\u0442.", "\u0433\u0440\u0443\u0434."]}
TASK_ASSOC = {"deals": 216, "companies": 192, "contacts": 204}
OPEN_MAX, NOTION_MAX, HUBSPOT_MAX = 20, 30, 30
MIRROR_KINDS = {"tasks": "task", "decisions": "decision", "risks": "risk"}
SKIP_DIRS = {"node_modules", "_archived", "_to_delete", "live"}
DONE_WORDS = {"done", "closed", "resolved", "superseded", "cancelled", "canceled", "mitigated", "dropped", "reverted",
              "\u0433\u043e\u0442\u043e\u0432\u043e", "\u0437\u0430\u043a\u0440\u0438\u0442\u043e"}


# ---------------------------------------------------------------- the register

def _lang(lang: str) -> str:
    return "uk" if lang == "uk" else "en"


def all_items(data, folder="") -> List[dict]:
    """Every register item of every project (a dropped one too), one per id, with the folders that hold it."""
    by_id: Dict[str, dict] = {}
    for live in TS._lives(data, folder):
        for reg in register_view.registers(live):
            try:
                items = commitments.load_real(reg)
            except (OSError, ValueError):
                continue
            for i in items:
                k = i["id"]
                if k in by_id:
                    by_id[k]["folders"].append(str(reg))
                else:
                    by_id[k] = {**i, "folders": [str(reg)], "live": str(live)}
    return list(by_id.values())


def find_item(data, folder, iid: str) -> Optional[dict]:
    return next((i for i in all_items(data, folder) if i["id"] == iid or iid in (i.get("ids") or [])), None)


def _mine(i: dict) -> bool:
    return (i.get("owner") or "me").strip().lower() == "me"


def _created(i: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(i.get("created") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def transcript(i: dict) -> Optional[Path]:
    """Register.transcript: the call file next to the item's register, in a call folder or in live/."""
    call = str(i.get("call") or "")
    if not call:
        return None
    p = Path(call)
    if p.is_absolute() and p.is_file():
        return p
    for f in i.get("folders") or []:
        for d in (Path(f), Path(i.get("live") or f)):
            q = d / p.name
            if q.is_file():
                return q
    return None


def title_from_file(call: str) -> str:
    """TrackerModel.titleFromCallFile: the file name without the date and time, dashes as spaces, a capital first."""
    n = Path(call or "").name
    for suf in (".app.md", ".md"):
        if n.endswith(suf):
            n = n[: -len(suf)]
            break
    n = re.sub(r"^\d{4}-\d{2}-\d{2}-\d{4}-", "", n)
    w = n.replace("-", " ").strip()
    return w[:1].upper() + w[1:]


def call_title(i: dict) -> str:
    md = transcript(i)
    if md is not None:
        try:
            t = callinfo.header(md).get("title") or ""
            if t and t != md.stem:
                return t
        except OSError:
            pass
    return title_from_file(i.get("call") or "")


def day_text(d: Optional[date], lang: str) -> str:
    """The medium date of the Mac's DateFormatter, without the locale tables: "Dec 23, 2026", "23 груд. 2026"."""
    if d is None:
        return ""
    m = MONTHS[_lang(lang)][d.month - 1]
    return f"{m} {d.day}, {d.year}" if _lang(lang) == "en" else f"{d.day} {m} {d.year}"


def due_text(due: str, lang: str) -> str:
    """Register.dueText: an ISO day as "Dec 23", anything else as it was said."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (due or "").strip())
    if not m:
        return due or ""
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return due
    mo = MONTHS[_lang(lang)][d.month - 1]
    return f"{mo} {d.day}" if _lang(lang) == "en" else f"{d.day} {mo}"


def item_due(i: dict) -> Optional[date]:
    c = _created(i)
    return due_date(i.get("due") or "", (c.astimezone() if c else datetime.now().astimezone()).date())


def _registry(data):
    from .projects import Registry
    try:
        return Registry(data)
    except Exception:  # noqa: BLE001 - a broken projects.json maps nothing, never an error
        return None


def project_name(data, slug: str) -> str:
    return next((p["name"] for p in TS._projects(data) if p.get("slug") == slug), slug or "")


def _link_event(item: dict, e: dict) -> None:
    for f in item.get("folders") or []:
        commitments.append(f, [{**e, "id": item["id"], "at": commitments.now_iso()}])


def _settings(data) -> Tuple[dict, dict, dict]:
    st = TS._raw_settings(data)
    return st, TS.n_settings(st), TS.h_settings(st)


def destination(n_ready: bool, h_ready: bool, choice: str) -> Optional[str]:
    """CRMTasks.destination: nil when neither is set up; the PM's choice when both are."""
    if n_ready and h_ready:
        return "hubspot" if choice == "hubspot" else "notion"
    return "notion" if n_ready else "hubspot" if h_ready else None


# ---------------------------------------------------------------- Notion: a new page

def project_values(s: dict, slug: str, reg) -> Optional[List[str]]:
    """NotionTasks.projectValues: [] when the tasks have no project property; None when the project is not mapped."""
    if not s["projectProperty"]:
        return []
    v = s["projectMap"].get(slug)
    if v:
        return v
    for w in (reg.workspaces if reg else []):
        if (w.get("name") == slug or slug == "workspace:" + w.get("name", "")) and s["projectMap"].get("workspace:" + w["name"]):
            return s["projectMap"]["workspace:" + w["name"]]
    return None


def workspace_values(s: dict, slug: str, reg) -> List[str]:
    if not s["workspaceProperty"] or reg is None:
        return []
    p = next((x for x in reg.projects if x.get("slug") == slug), None)
    name = (p or {}).get("workspace") or ""
    w = next((x for x in reg.workspaces if x.get("name") == (name or slug) or "workspace:" + x.get("name", "") == slug), None)
    if w is None:
        return []
    page = (s.get("workspaceMap") or {}).get(w["name"])
    if page:
        return [page]
    return [x.strip() for x in str(w.get("notionValue") or w["name"]).split(",") if x.strip()]


def workspace_prop(s: dict, values: List[str]) -> Optional[dict]:
    vs = [v.strip() for v in values if v.strip()]
    ids = [v for v in vs if re.fullmatch(r"[0-9a-fA-F-]{32,36}", v)]
    t = s.get("workspaceType") or ""
    names = [v for v in vs if v not in ids]
    if t in ("", "relation"):
        return {"relation": [{"id": i} for i in ids]} if ids else None
    if t == "multi_select":
        return {"multi_select": [{"name": n} for n in names]} if names else None
    if t == "select":
        return {"select": {"name": names[0]}} if names else None
    if t == "rich_text":
        return {"rich_text": [{"type": "text", "text": {"content": names[0]}}]} if names else None
    return None


def _text(s: str, n: int) -> list:
    return [{"type": "text", "text": {"content": s[:n]}}]


def new_page(s: dict, title: str, pv: List[str], due: str, source: str, title_prop: str, wv: List[str] = ()) -> dict:
    """NotionTasksCore.newPage: the title, the person, the project, the workspace, the due day, the first open status
    of the conditions, the source line; the body is the source line (never transcript text)."""
    props: dict = {title_prop: {"title": _text(title, 200)}}
    if s["personProperty"] and s["personId"]:
        props[s["personProperty"]] = {"people": [{"id": s["personId"]}]}
    if s["projectProperty"] and pv:
        t = s.get("projectType") or ""
        props[s["projectProperty"]] = ({"relation": [{"id": v} for v in pv]} if t == "relation"
                                       else {"multi_select": [{"name": v} for v in pv]} if t == "multi_select"
                                       else {"select": {"name": pv[0]}})
    if s["workspaceProperty"]:
        w = workspace_prop(s, list(wv))
        if w:
            props[s["workspaceProperty"]] = w
    if s["dueProperty"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", due or ""):
        props[s["dueProperty"]] = {"date": {"start": due}}
    c = next((c for c in s["conditions"] if c["type"] in ("status", "select") and c["values"]), None)
    if c:
        props[c["property"]] = {"status": {"name": c["values"][0]}} if c["type"] == "status" else {"select": {"name": c["values"][0]}}
    if s.get("sourceProperty"):
        props[s["sourceProperty"]] = {"rich_text": _text(source, 300)}
    children = [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": _text(source, 1900)}}]
    return {"parent": {"type": "data_source_id", "data_source_id": s["database"]}, "properties": props, "children": children}


def n_add(data, item: dict, token: str, lang: str = "en", http=_http) -> dict:
    st, s, _h = _settings(data)
    # NotionTasks.add: mine and unlinked (the Mac asks no status here; its HubSpot add does)
    if not (TS.n_ready(s) and token and _mine(item) and not item.get("notion_page") and not item.get("crm_task")):
        return {"ok": False, "error": "not_ready"}
    pv = project_values(s, item.get("project") or "", _registry(data))
    if pv is None:
        return {"ok": False, "error": "not_mapped", "project": project_name(data, item.get("project") or "")}
    path = Path(data) / TS.N_CACHE
    cache = TS._read(path)
    twin = next((t for t in cache.get("tasks") or [] if commitments.similar(t["title"], item.get("text", ""))
                 and (not pv or set(pv) & set(t.get("projectValues") or []))), None)
    if twin:
        _link_event(item, {"op": "link", "notion_page": twin["id"]})
        return {"ok": True, "id": twin["id"], "created": False}
    try:
        r = TS.n_call(token, "GET", f"/data_sources/{s['database']}", None, http)
        props = r.get("properties") if isinstance(r.get("properties"), dict) else {}
        title_prop = next((k for k, v in props.items() if isinstance(v, dict) and v.get("type") == "title"), "Name")
        c = _created(item)
        source = FROM_CALL[_lang(lang)].format(title=call_title(item), date=day_text(c.astimezone().date() if c else None, lang))
        due = item_due(item)
        body = new_page(s, item.get("text", ""), pv, due.isoformat() if due else "", source, title_prop,
                        workspace_values(s, item.get("project") or "", _registry(data)))
        page = TS.n_call(token, "POST", "/pages", body, http)
    except TS.ApiError as e:
        return {"ok": False, "error": "offline" if e.status == 0 else "refused", "reason": e.message}
    pid = str(page.get("id") or "")
    if not pid:
        return {"ok": False, "error": "refused", "reason": ""}
    _link_event(item, {"op": "link", "notion_page": pid})
    t = TS.n_task(page, s)
    if t:
        cache["tasks"] = (cache.get("tasks") or []) + [t]
        TS._write(path, cache)
    return {"ok": True, "id": pid, "created": True}


# ---------------------------------------------------------------- HubSpot: a new task

def call_link(md: Optional[Path]) -> Tuple[List[Tuple[str, str]], str, str]:
    """CRMTasks.callLink: the call's deal, companies and contacts from <stem>.crm.json, the portal of those ids and the
    deal's (else the company's) name."""
    if md is None:
        return [], "", ""
    try:
        o = json.loads(call_layout.sidecar_of(md, ".crm.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], "", ""
    if not isinstance(o, dict):
        return [], "", ""
    r: List[Tuple[str, str]] = []
    if o.get("dealId") and o["dealId"] != "none":
        r.append(("deals", str(o["dealId"])))
    for co in [o.get("companyId")] + list(o.get("companyIds") or []):
        if co and ("companies", str(co)) not in r:
            r.append(("companies", str(co)))
    r += [("contacts", str(c)) for c in o.get("contactIds") or [] if c]
    return r, str(o.get("portalId") or ""), str(o.get("dealName") or o.get("companyName") or "")


def h_twin(tasks: List[dict], text: str, refs: List[Tuple[str, str]]) -> Optional[dict]:
    """CRMTasks.twin: an open task with 60% of the words on the call's deal or company (its contact when the call has
    neither). A call without a CRM link has no twin."""
    deals = {i for t, i in refs if t == "deals"}
    cos = {i for t, i in refs if t == "companies"}
    people = {i for t, i in refs if t == "contacts"}
    for t in tasks:
        if not TS.h_open(t) or not commitments.similar(t["title"], text):
            continue
        if deals or cos:
            if deals & set(t.get("dealIds") or []) or cos & set(t.get("companyIds") or []):
                return t
        elif people and people & set(t.get("contactIds") or []):
            return t
    return None


def due_iso(due: Optional[date], days: int, now: Optional[datetime] = None) -> str:
    """CRMTasks.dueDate: the item's own day (its start, local), else the settings' days from today at 09:00 local."""
    now = (now or datetime.now()).astimezone()
    if due is not None:
        d = datetime(due.year, due.month, due.day).astimezone()
    else:
        d = datetime(now.year, now.month, now.day).astimezone() + timedelta(days=max(0, days), hours=9)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def task_body(title: str, when: str, link: str = "") -> str:
    b = "From the call " + _esc(title) + (", " + _esc(when) if when else "")
    if link:
        b += f'<br>Call page: <a href="{_esc(link)}">{_esc(link)}</a>'
    return b


def new_task(h: dict, title: str, due: str, body: str) -> dict:
    p = {"hs_task_subject": title[:250], "hs_task_status": "NOT_STARTED", "hs_timestamp": due, "hs_task_body": body,
         "hs_task_type": h.get("type") or "TODO", "hs_task_priority": h.get("priority") or "NONE"}
    if h.get("queueId"):
        p["hs_queue_membership_ids"] = h["queueId"]
    return p


def _assoc(key: str, tasks: List[dict], http) -> None:
    for to, field in (("deals", "dealIds"), ("companies", "companyIds"), ("contacts", "contactIds")):
        by = {t["id"]: t for t in tasks}
        r = TS.h_call(key, "POST", f"/crm/v4/associations/tasks/{to}/batch/read", {"inputs": [{"id": x} for x in by]}, http)
        for row in r.get("results") or []:
            t = by.get(str((row.get("from") or {}).get("id") or ""))
            if t:
                t[field] = [str(x.get("toObjectId")) for x in row.get("to") or [] if x.get("toObjectId")]


def h_add(data, item: dict, key: str, lang: str = "en", http=_http) -> dict:
    """CRMTaskFlow.add: the call's refs only when its link was made in the key's portal; a twin linked after a fresh
    read of its associations; else a new task with the settings' type, priority, queue and due days."""
    st, _n, h = _settings(data)
    if not (h["enabled"] and key and _mine(item) and not item.get("notion_page") and not item.get("crm_task")
            and item.get("status") == "open"):
        return {"ok": False, "error": "not_ready"}
    md = transcript(item)
    refs, link_portal, _name = call_link(md)
    path = Path(data) / TS.H_CACHE
    cache = TS._read(path)
    try:
        portal, _region = TS._portal(key, http)
        if refs and (not link_portal or link_portal != portal):
            return {"ok": False, "error": "relink_call"}
        cand = h_twin(cache.get("tasks") or [], item.get("text", ""), refs) if cache.get("portal") == portal else None
        if cand:
            try:
                fresh = TS.h_task(TS.h_call(key, "GET", f"/crm/v3/objects/tasks/{cand['id']}?properties=" + ",".join(TS.H_PROPS), None, http))
            except TS.ApiError as e:
                if e.status != 404:
                    raise
                fresh = None
            if fresh:
                _assoc(key, [fresh], http)
                if h_twin([fresh], item.get("text", ""), refs):
                    _link_event(item, {"op": "crm_link", "crm_task": fresh["id"], "crm_portal": portal})
                    return {"ok": True, "id": fresh["id"], "created": False, "portal": portal}
        c = _created(item)
        when = day_text(c.astimezone().date() if c else None, "en")
        props = new_task(h, item.get("text", ""), due_iso(item_due(item), int(h["dueDays"])), task_body(call_title(item), when))
        owner = str((st.get("crm") or {}).get("ownerId") or "")
        if owner:
            props["hubspot_owner_id"] = owner
        o = TS.h_call(key, "POST", "/crm/v3/objects/tasks", {
            "properties": props,
            "associations": [{"to": {"id": i}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_ASSOC[t]}]}
                             for t, i in refs if t in TASK_ASSOC]}, http)
    except TS.ApiError as e:
        return {"ok": False, "error": "offline" if e.status == 0 else "refused", "reason": e.message}
    t = TS.h_task(o)
    if not t:
        return {"ok": False, "error": "refused", "reason": ""}
    if t["title"] == "Untitled":
        t["title"] = props["hs_task_subject"]
    t["due"] = t["due"] or props["hs_timestamp"][:10]
    for kind, field in (("deals", "dealIds"), ("companies", "companyIds"), ("contacts", "contactIds")):
        t[field] = [i for k, i in refs if k == kind]
    _link_event(item, {"op": "crm_link", "crm_task": t["id"], "crm_portal": portal})
    if cache.get("portal") in ("", None, portal):
        cache["tasks"] = (cache.get("tasks") or []) + [t]
        cache["portal"] = portal
        TS._write(path, cache)
    return {"ok": True, "id": t["id"], "created": True, "portal": portal, "revision": str(o.get("updatedAt") or ""),
            "subject": props["hs_task_subject"], "md": str(md) if md else ""}


def add(data, folder, iid: str, source: str, token: str, key: str, lang: str = "en", http=_http) -> dict:
    item = find_item(data, folder, iid)
    if item is None:
        return {"ok": False, "error": "no_item"}
    return n_add(data, item, token, lang, http) if source == "notion" else h_add(data, item, key, lang, http)


# ---------------------------------------------------------------- after a call

def _log_tasks(md: Path, made: List[dict], portal: str) -> bool:
    """H6: one line per new task in the call's sync log (source auto), so Delete call's HubSpot extras see it."""
    from . import hubspot as H
    try:
        log = H._read(H.log_path(md), [])
        log = log if isinstance(log, list) else []
        at = time.time()
        batch = int(max([x.get("batch", 0) for x in log if isinstance(x, dict)] or [0])) + 1
        lines = [{"at": at, "object": "tasks", "action": "create", "id": m["id"], "portal": portal, "old": {}, "result": "ok",
                  "source": "auto", "batch": batch, **({"revision": m["revision"]} if m.get("revision") else {}),
                  "label": m.get("subject", "")[:120]} for m in made]
        H._write(H.log_path(md), log + lines)
        return True
    except OSError:
        return False


HIDDEN_CALLS = ("state", "hidden-calls.json")   # B16's list (evidence.app.hidden_path), read here, never a second list


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.expanduser(p or ""))).rstrip("\\/")


def hidden_call(data, file) -> bool:
    """CallHistory's `hidden` on the Mac: the call was removed from Home's list (Remove from this list, B16)."""
    try:
        o = json.loads(Path(data, *HIDDEN_CALLS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    calls = o.get("calls") if isinstance(o, dict) else None
    me = _norm(str(file))
    return any(isinstance(c, dict) and _norm(str(c.get("file") or "")) == me for c in calls or [])


def after_call(data, file, token: str, key: str, lang: str = "en", http=_http) -> dict:
    """rules/notion-tasks.yaml and rules/hubspot-tasks.yaml > after_call: with the PM's switch on, every open item
    owned by me of this call goes to the one destination, once. A switch off: nothing is read or written."""
    md = Path(file)
    out = {"ok": True, "notion": [], "hubspot": [], "relink": False, "mapNotice": "", "logged": True}
    if hidden_call(data, md):                # NotionAutoAdd.afterCall: never for a hidden call, Notion and HubSpot alike
        return {**out, "hidden": True}
    if not md.is_file():                     # a deleted call makes no tasks by itself (CallWriteGate.auto)
        return out
    _st, s, h = _settings(data)
    n_ok, h_ok = TS.n_ready(s) and bool(token), h["enabled"] and bool(key)
    dest = destination(TS.n_ready(s), h["enabled"], h["destination"])
    want_n = n_ok and s["autoAdd"] and dest != "hubspot"
    want_h = h_ok and h["autoAdd"] and dest == "hubspot"
    if not (want_n or want_h):
        return out
    live = call_layout.live_folder(md)
    k = commitments.call_key(md.name)
    items = [i for i in all_items(data, live) if str(i.get("live") or "").lower() == str(live).lower() and _mine(i)
             and i.get("status") == "open" and not i.get("notion_page") and not i.get("crm_task")
             and commitments.call_key(i.get("call") or "") == k]
    made = []
    for i in items:
        if want_n:
            r = n_add(data, i, token, lang, http)
            if r.get("ok") and r.get("created"):
                out["notion"].append(r["id"])
            elif r.get("error") == "not_mapped" and not out["mapNotice"]:
                out["mapNotice"] = r.get("project", "")
        else:
            r = h_add(data, i, key, lang, http)
            if r.get("ok") and r.get("created"):     # a linked twin is not undone
                out["hubspot"].append(r["id"])
                made.append(r)
            elif r.get("error") == "relink_call":
                out["relink"] = True
    if made:
        out["portal"] = made[0]["portal"]
        out["logged"] = _log_tasks(md, made, made[0]["portal"])
    out["folder"] = str(live)
    return out


def undo_adds(data, file, source: str, ids: List[str], token: str, key: str, portal: str = "", http=_http) -> dict:
    """The after-call toast's Undo: Notion pages go to the trash and their items are unlinked; a HubSpot task is
    deleted, and its item unlinked (and its log line marked undone) only once HubSpot deleted it; offline it waits."""
    md = Path(file)
    live = call_layout.live_folder(md)
    ids = [i for i in ids if TS.ID_RX.match(str(i))]
    items = all_items(data, live)
    if source == "notion":
        path = Path(data) / TS.N_CACHE
        cache = TS._read(path)
        for i in items:
            if i.get("notion_page") in ids:
                _link_event(i, {"op": "unlink", "reason": "undo"})
        cache["tasks"] = [t for t in cache.get("tasks") or [] if t["id"] not in ids]
        TS._write(path, cache)
        failed = 0
        for pid in ids:
            try:
                TS.n_call(token, "PATCH", f"/pages/{pid}", {"in_trash": True}, http)
            except TS.ApiError:
                failed += 1
        return {"ok": True, "undone": len(ids) - failed, "failed": failed}
    from . import hubspot as H
    path = Path(data) / TS.H_CACHE
    cache = TS._read(path)
    done, refused, queued, why = [], 0, 0, ""
    for i in [i for i in items if i.get("crm_task") in ids and (not portal or i.get("crm_portal") == portal)]:
        tid = i["crm_task"]
        try:
            TS.h_call(key, "DELETE", f"/crm/v3/objects/tasks/{tid}", None, http)
        except TS.ApiError as e:
            if e.status == 0 or not TS._refusal(e.status) and e.status != 404:
                cache.setdefault("pending", []).append({"op": "delete", "kind": "undo", "task": tid, "portal": portal,
                                                        "title": i.get("text", ""), "item": i["id"], "folders": i["folders"]})
                queued += 1
                continue
            if e.status != 404:
                refused, why = refused + 1, e.message
                continue
        _link_event(i, {"op": "crm_unlink"})
        done.append(tid)
    cache["tasks"] = [t for t in cache.get("tasks") or [] if t["id"] not in done]
    TS._write(path, cache)
    if done:
        log = H._read(H.log_path(md), [])
        for x in log if isinstance(log, list) else []:
            if isinstance(x, dict) and x.get("object") == "tasks" and x.get("id") in done:
                x["undone"] = True
        H._write(H.log_path(md), log)
    return {"ok": True, "undone": len(done), "queued": queued, "refused": refused, "reason": why}


# ---------------------------------------------------------------- a tick on a linked item, wherever it is

def item_act(data, folder, iid: str, op: str, key: str, http=_http) -> dict:
    """A tick ("done", "reopen") or Remove ("drop") on a register item: linked to a HubSpot task, the saved task id and
    portal (in the list or not; HubSpot off or another portal: the item alone, with the account line); else the
    register alone, a Notion page's item too: On you, the Tracker and the call page of the Mac write nothing to Notion
    (`if !htasks.mark(c, ...) { register.mark(c, ...) }`); only the call window does (call_action)."""
    if op not in ("done", "reopen", "drop"):
        return {"ok": False, "error": "unknown op"}
    item = find_item(data, folder, iid)
    if item is None:
        return {"ok": False, "error": "no_item"}
    _st, _s, h = _settings(data)
    if item.get("crm_task") and item.get("crm_portal"):
        cache = TS._read(Path(data) / TS.H_CACHE)
        portal = ""
        if h["enabled"] and key:
            try:
                portal = TS._portal(key, http)[0]
            except TS.ApiError as e:
                portal = cache.get("portal", "") if e.status == 0 else ""
        if portal and portal == item["crm_portal"]:
            hop = {"done": "tick", "reopen": "untick", "drop": "remove"}[op]
            return TS.h_act(data, folder, hop, item["crm_task"], "NOT_STARTED", item["crm_portal"], key, http)
        TS.mark(item, op)
        return {"ok": True, "note": "account_changed" if h["enabled"] else ""}
    TS.mark(item, op)
    return {"ok": True}


# ---------------------------------------------------------------- the call window (Prompter's setOnYou)

def _slug_of(data, md: Path, live: Path) -> Optional[str]:
    try:
        slug = callinfo.header(md).get("project") or ""
    except OSError:
        slug = ""
    if slug:
        return slug
    root = str(live.parent).lower()
    return next((p["slug"] for p in TS._projects(data) if str(p.get("root") or "").lower() == root), None)


def call_payload(data, file, lang: str = "en") -> dict:
    """NotionTasks.callPayload and HubSpotTasks.merge: the open register items of this call's project from earlier
    calls, its Notion tasks and the HubSpot tasks on the call's deal, company or contacts; an item shown as a task is
    shown once, as the task."""
    md = Path(file)
    live = call_layout.live_folder(md)
    k = commitments.call_key(md.name)
    _st, s, h = _settings(data)
    nc, hc = TS._read(Path(data) / TS.N_CACHE), TS._read(Path(data) / TS.H_CACHE)
    slug = _slug_of(data, md, live)
    items = [i for i in all_items(data, live) if str(i.get("live") or "").lower() == str(live).lower()
             and i.get("status") == "open" and commitments.call_key(i.get("call") or "") != k]
    items.sort(key=lambda i: commitments._neg(i.get("created", "")))
    ntasks = TS.for_call([t for t in nc.get("tasks") or [] if t.get("open", True)], s, slug) \
        if TS.n_ready(s) and nc.get("database", s["database"]) == s["database"] else []
    nids = {t["id"] for t in nc.get("tasks") or []}
    by_page = {i["notion_page"]: i for i in items if i.get("notion_page")}
    refs, link_portal, hname = call_link(md)
    mine = bool(link_portal) and link_portal == hc.get("portal")
    htasks = TS.h_for_call(hc.get("tasks") or [], refs if mine else [])[:HUBSPOT_MAX] if h["enabled"] else []
    hids = {t["id"] for t in htasks}
    by_task = {i["crm_task"]: i for i in items if i.get("crm_task")}
    open_ = []
    for i in items:
        if i.get("notion_page") and i["notion_page"] in nids or i.get("crm_task") in hids:
            continue
        open_.append({"id": i["id"], "text": i.get("text", ""), "due": due_text(i.get("due", ""), lang), "done": False,
                      "mine": _mine(i), "owner": i.get("owner") or "me", "badge": "CALL", "note": i.get("notion_note", "")})
        if len(open_) >= OPEN_MAX:
            break
    st = H_STATUS[_lang(lang)]
    out = {"open": open_, "project": project_name(data, slug or "") if slug else "",
           "notion": [{"id": t["id"], "text": t["title"], "due": due_text(t.get("due", ""), lang), "done": False, "mine": True,
                       "badge": "N", "status": t.get("status", ""), "fromCall": t["id"] in by_page} for t in ntasks[:NOTION_MAX]]}
    if h["enabled"]:
        out["hubspot"] = [{"id": "hs-" + t["id"], "text": t["title"], "due": due_text(t.get("due", ""), lang), "done": False,
                           "mine": True, "badge": "HS", "status": st.get(t["status"], t["status"]), "fromCall": t["id"] in by_task}
                          for t in htasks]
        out["hubspotProject"] = hname if mine else ""
    return out


def call_action(data, file, iid: str, op: str, token: str, key: str, http=_http, notion_write: bool = True) -> dict:
    """A tick or Remove from the call window, by id: "hs-<task>", a register id "c-..." or a Notion page id
    (NotionTasks.callAction: an item linked to a page in the list ticks that page, Remove trashes its page).
    `notion_write` False: the plan keeps the Notion tick closed (NotionTasks.tick's ModuleGate), nothing changes."""
    md = Path(file)
    live = str(call_layout.live_folder(md))
    if op not in ("tick", "untick", "remove"):
        return {"ok": False, "error": "unknown op"}
    if iid.startswith("hs-"):
        tid = iid[3:]
        hc = TS._read(Path(data) / TS.H_CACHE)
        return TS.h_act(data, live, op, tid, "NOT_STARTED", hc.get("portal", ""), key, http)
    if iid.startswith("c-"):
        item = find_item(data, live, iid)
        page = (item or {}).get("notion_page")
        listed = page and any(t["id"] == page for t in TS._read(Path(data) / TS.N_CACHE).get("tasks") or [])
        if not (page and token and TS.n_ready(_settings(data)[1]) and (listed or op == "remove")):
            return item_act(data, live, iid, {"tick": "done", "untick": "reopen", "remove": "drop"}[op], key, http)
        iid = page
    if op != "remove" and not notion_write:
        return {"ok": False, "error": "locked"}
    return TS.n_act(data, live, op, iid, "", token, http)


# ---------------------------------------------------------------- the Tracker

def _skip(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS


def parse_mirror(path: Path, kind: str) -> Optional[dict]:
    """The YAML header the Notion copy writes (notion-mirror/README.md > Layout)."""
    try:
        with open(path, "rb") as f:
            text = f.read(16000).decode("utf-8", errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    top, props, in_props = {}, {}, False
    for line in text.split("\n")[1:]:
        if line.startswith("---"):
            break
        if line.startswith("properties:"):
            in_props = True
            continue
        is_prop = line.startswith("  ")
        l = line.strip()
        m = re.search(r'": ', l) or re.search(r": ", l)
        if not m:
            continue
        k, v = l[: m.start()].strip('"'), l[m.end():].strip()
        if v.startswith("["):
            v = ", ".join(x.strip(' "') for x in v.strip("[]").split(","))
        v = v.strip('"')
        if in_props and is_prop:
            props[k] = v
        else:
            top[k] = v
            in_props = False
    nid, title = top.get("notion_id"), top.get("title")
    if not nid or not title:
        return None

    def p(*names):
        return next((props[n] for n in names if props.get(n) and props[n] != "null"), "")
    project = (p("Project").split(",")[0] if p("Project") else "").strip()
    return {"id": nid, "kind": kind, "title": title, "project": re.sub(r"^[^\w]+\s*", "", project),
            "workspace": p("Workspace"), "owner": p("Owner", "Assignee", "Stated by", "Assigned to"),
            "due": p("Due date", "Due", "Deadline"), "date": p("Date", "First Seen", "Created"), "status": p("Status"),
            "impact": p("Severity", "Impact", "Likelihood"), "url": top.get("url", ""),
            "callTitle": p("Meeting", "Meetings", "Source call"), "local": False}


def scan_mirror(roots: List[str]) -> List[dict]:
    out: Dict[str, dict] = {}
    for root in roots:
        base = Path(root)
        if not root or not base.is_dir():
            continue
        for dirpath, dirs, files in os.walk(base):
            rel = Path(dirpath).relative_to(base).parts
            if len(rel) >= 6:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not _skip(d)]
            if "_notion" not in rel or not rel or rel[-1] not in MIRROR_KINDS:
                continue
            for f in files:
                if f.endswith(".md"):
                    it = parse_mirror(Path(dirpath) / f, MIRROR_KINDS[rel[-1]])
                    if it and it["id"] not in out:
                        out[it["id"]] = it
    return list(out.values())


def _iso(s: str) -> str:
    m = re.match(r"\d{4}-\d{2}-\d{2}", s or "")
    return m.group(0) if m else ""


def tracker(data, notion_on: bool = False, lang: str = "en") -> dict:
    """TrackerModel.reload and TrackerScreen.allItems: open register items kept here (no Notion page), the Notion
    copy's rows when Notion is connected, and the HubSpot tasks (a register item shown as its task once)."""
    reg = _registry(data)
    projects = [p for p in (reg.projects if reg else []) if p.get("status") != "archived"]
    names = {p["slug"]: p for p in projects}
    items = all_items(data)
    _st, _n, h = _settings(data)
    hc = TS._read(Path(data) / TS.H_CACHE)
    me = str((_st.get("crm") or {}).get("ownerId") or "")
    by_task = {i["crm_task"]: i for i in items if i.get("crm_task")}
    rows = []
    shown = set()
    if h["enabled"]:
        st = H_STATUS[_lang(lang)]
        for t in hc.get("tasks") or []:
            c = by_task.get(t["id"])
            md = transcript(c) if c else None
            shown.add(t["id"])
            rows.append({"id": "hs:" + t["id"], "kind": "task", "title": t["title"],
                         "project": (names.get(c.get("project")) or {}).get("name", c.get("project", "")) if c else "",
                         "workspace": "", "owner": "me" if not t.get("owner") or t["owner"] == me else t["owner"],
                         "due": t.get("due", ""), "dueDay": _iso(t.get("due", "")), "status": st.get(t["status"], t["status"]),
                         "done": not TS.h_open(t),
                         "url": TS.h_url(hc.get("portal", ""), hc.get("region", ""), t["id"]), "callFile": str(md) if md else "",
                         "callTitle": call_title(c) if c else "", "crmTask": t["id"], "local": False,
                         "item": c["id"] if c else "", "live": c.get("live", "") if c else ""})
    for i in items:
        st = i.get("status")
        # PB-450: a ticked item kept here stays (Done and All); a ticked HubSpot-linked one stays with the HubSpot rows (PB-431)
        if st not in ("open", "done") or i.get("notion_page") or i.get("crm_task") in shown or (st == "done" and i.get("crm_task")):
            continue
        p = names.get(i.get("project") or "") or {}
        md = transcript(i)
        done = st == "done"
        rows.append({"id": "c:" + i["id"], "kind": "task", "title": i.get("text", ""), "project": p.get("name", i.get("project", "")),
                     "workspace": p.get("workspace", ""), "owner": "me" if _mine(i) else i.get("owner", ""), "due": i.get("due", ""),
                     "dueDay": (item_due(i) or "") and item_due(i).isoformat(),
                     "status": "done" if done else "Open", "done": done, "doneDay": _iso(i.get("done_at", "")) if done else "",
                     "doneSource": (i.get("done_source") or "") if done else "", "url": "",
                     "callFile": str(md) if md else "", "callTitle": call_title(i),
                     "crmTask": "", "local": True, "item": i["id"], "live": i.get("live", "")})
    mirror_at = 0.0
    if notion_on:
        from . import notion_mirror
        roots = {notion_mirror.work_root(data)} | {p.get("root") or "" for p in projects} | \
            {w.get("root") or "" for w in (reg.workspaces if reg else [])}
        for r in scan_mirror(sorted(x for x in roots if x)):
            r["done"] = r["status"].lower() in DONE_WORDS
            r["dueDay"] = _iso(r["due"])
            rows.append(r)
        last = notion_mirror.last_run(data) or {}
        mirror_at = float(last.get("finished_at") or 0)
    aliases = [str(a).lower() for a in (_st.get("nameAliases") or []) if str(a).strip()]
    return {"ok": True, "items": rows, "notionOn": notion_on, "mirrorAt": mirror_at, "aliases": aliases,
            "projects": [{"slug": p["slug"], "name": p["name"], "workspace": p.get("workspace", "")} for p in projects]}


def new_task_item(data, slug: str, text: str) -> dict:
    """Tracker > New task: an item of mine in the project's register (Register.add, by "app")."""
    p = next((x for x in TS._projects(data) if x.get("slug") == slug and x.get("root")), None)
    t = re.sub(r"\s+", " ", text or "").strip()[:120]
    if p is None or not t:
        return {"ok": False, "error": "no_project" if p is None else "no_text"}
    folder = Path(p["root"]) / "live"
    folder.mkdir(parents=True, exist_ok=True)
    cid = commitments.make_id("", "me", t)
    commitments.append(folder, [{"op": "add", "id": cid, "text": t, "owner": "me", "project": slug,
                                 "series": commitments.series_key(slug, ""), "call": "", "t": "", "created": commitments.now_iso(),
                                 "due": "", "by": "app"}])
    return {"ok": True, "id": cid}


# ---------------------------------------------------------------- the settings' choices

def n_choices(data, token: str, http=_http) -> dict:
    """NotionTasksSettingsModel.load: the database's properties with their types, the options of select and status
    properties (and which status values are complete), the related pages of a relation, and the people (all users,
    else the people of the database when the integration cannot read users)."""
    _st, s, _h = _settings(data)
    if not s["database"] or not token:
        return {"ok": False, "error": "not_ready"}
    try:
        r = TS.n_call(token, "GET", f"/data_sources/{s['database']}", None, http)
    except TS.ApiError as e:
        return {"ok": False, "error": "offline" if e.status == 0 else "no_access"}
    props, options, complete, related = [], {}, {}, {}
    for name, v in (r.get("properties") or {}).items():
        if not isinstance(v, dict):
            continue
        t = v.get("type") or ""
        props.append({"name": name, "type": t})
        if t in ("select", "multi_select"):
            options[name] = [o.get("name", "") for o in (v.get(t) or {}).get("options") or [] if o.get("name")]
        elif t == "status":
            options[name] = [o.get("name", "") for o in (v.get("status") or {}).get("options") or [] if o.get("name")]
            complete[name] = TS.status_groups(v)[1]
        elif t == "relation" and name in (s["projectProperty"], s["workspaceProperty"]):
            src = (v.get("relation") or {}).get("data_source_id") or ""
            if src and TS.ID_RX.match(src):
                try:
                    q = TS.n_call(token, "POST", f"/data_sources/{src}/query", {"page_size": 100}, http)
                    related[name] = [{"value": p["id"], "name": next((TS.plain(x.get("title")) for x in (p.get("properties") or {}).values()
                                                                    if isinstance(x, dict) and x.get("type") == "title"), "")}
                                     for p in q.get("results") or [] if p.get("id")]
                except TS.ApiError:
                    related[name] = []
    users = []
    try:
        cursor = ""
        while True:
            u = TS.n_call(token, "GET", "/users?page_size=100" + (f"&start_cursor={cursor}" if cursor else ""), None, http)
            users += [{"id": x["id"], "name": x.get("name") or x["id"]} for x in u.get("results") or []
                      if x.get("id") and x.get("type") != "bot"]
            cursor = str(u.get("next_cursor") or "") if u.get("has_more") else ""
            if not cursor or len(users) >= 500:
                break
    except TS.ApiError:
        users = []
    if not users:
        try:
            q = TS.n_call(token, "POST", f"/data_sources/{s['database']}/query", {"page_size": 100}, http)
            seen: Dict[str, str] = {}
            for p in q.get("results") or []:
                for v in (p.get("properties") or {}).values():
                    if isinstance(v, dict) and v.get("type") == "people":
                        for x in v.get("people") or []:
                            if x.get("id"):
                                seen[x["id"]] = x.get("name") or seen.get(x["id"]) or x["id"]
            users = [{"id": k, "name": v} for k, v in seen.items()]
        except TS.ApiError:
            pass
    reg = _registry(data)
    return {"ok": True, "properties": props, "options": options, "complete": complete, "related": related, "users": users,
            "projects": [{"key": p["slug"], "name": p["name"]} for p in (reg.projects if reg else []) if p.get("status") != "archived"]
            + [{"key": "workspace:" + w["name"], "name": w["name"], "workspace": True} for w in (reg.workspaces if reg else [])],
            "settings": s}


def h_choices(data, key: str, http=_http) -> dict:
    """HubSpotTasksSettings: the queues, types and priorities of the account (the Mac's lists when it gives none)."""
    if not key:
        return {"ok": False, "error": "not_ready"}
    out = {"ok": True, "queues": [], "types": [], "priorities": []}
    for prop, field in (("hs_queue_membership_ids", "queues"), ("hs_task_type", "types"), ("hs_task_priority", "priorities")):
        try:
            r = TS.h_call(key, "GET", f"/crm/v3/properties/tasks/{prop}", None, http)
        except TS.ApiError as e:
            if e.status == 0:
                return {"ok": False, "error": "offline"}
            continue
        out[field] = [{"value": str(o["value"]), "label": o.get("label") or str(o["value"])} for o in r.get("options") or []
                      if o.get("value") not in (None, "") and o.get("hidden") is not True]
    _st, _n, h = _settings(data)
    out["settings"] = h
    return out


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("choices", "add", "after_call", "undo_adds", "item", "call_payload", "call_action",
                                   "tracker", "new_task"))
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--folder", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--source", choices=("notion", "hubspot"), default="notion")
    ap.add_argument("--id", default="")
    ap.add_argument("--op", dest="action", default="")
    ap.add_argument("--portal", default="")
    ap.add_argument("--project", default="")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--notion-on", action="store_true")
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
    except ValueError:
        req = {}
    req = req if isinstance(req, dict) else {}
    tok, key = str(req.get("notion_token") or ""), str(req.get("hubspot_key") or "")
    try:
        if a.op in ("add", "item", "call_action") and not re.fullmatch(r"(hs-)?[0-9A-Za-z-]{1,64}", a.id):
            raise ValueError("Which item?")
        if a.op == "choices":
            out = n_choices(a.data, tok) if a.source == "notion" else h_choices(a.data, key)
        elif a.op == "add":
            out = add(a.data, a.folder, a.id, a.source, tok, key, a.lang)
        elif a.op == "after_call":
            out = after_call(a.data, a.file, tok, key, a.lang)
        elif a.op == "undo_adds":
            out = undo_adds(a.data, a.file, a.source, [str(x) for x in req.get("ids") or []][:50], tok, key, a.portal)
        elif a.op == "item":
            out = item_act(a.data, a.folder, a.id, a.action, key)
        elif a.op == "call_payload":
            out = {"ok": True, "payload": call_payload(a.data, a.file, a.lang)}
        elif a.op == "call_action":
            out = call_action(a.data, a.file, a.id, a.action, tok, key, notion_write=req.get("notion_write") is not False)
        elif a.op == "tracker":
            out = tracker(a.data, a.notion_on, a.lang)
        else:
            out = new_task_item(a.data, a.project, str(req.get("text") or ""))
    except (ValueError, OSError) as e:
        out = {"ok": False, "error": str(e)[:200]}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
