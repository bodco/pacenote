"""An organization's project on Windows (parity G4): the Mac's ProjectOrgSection (OrgViews.swift), OrgProjectCard.swift
with OrgCardViews.swift, and OrgRegisters.swift with OrgRegisterViews.swift in the core. Invites and the rest of an
organization are the web console's (the Console window, G6).

    python -m livetips_m0.org_projects --api <server> --app-version <v>     stdin {op, session, ...}, stdout one JSON

ops (every one names the PC project by `slug`, from <LT_SUPPORT_DIR>/projects.json):
  section            the project's organization part: where its new calls go, the organization projects it may be linked
                     to (GET /v1/me, GET /v1/orgs/{org}/projects for each organization with org projects), the link and
                     the private default
  link {org, id}     link to an organization project the person is on (re-read from the server, never taken from the
                     page); linking turns the server sync on (D40.6). {id: ""} unlinks (the sync stays as it is).
  private {on}       the project's calls are private by default (refused where the organization does not allow it)
  card               GET /v1/orgs/{org}/projects/{id}: the shared card, its version and the people on the project
  card_save {base, draft}   PATCH .../card with only the changed fields and If-Match on the base version; on 409 or
                     428 the newer card with my edits on top, field by field (nothing is sent until I save again)
  registers          my colleagues' decisions, tasks and risks of the organization project (GET .../registers)
  register_change {item, change}, register_delete {item}   PATCH or DELETE one item with If-Match on its rev
  move {org}         the project with its calls to another organization (POST /v1/projects/{id}/move for its copy in
                     every other organization; the target merges a project of the same local slug). My calls on this PC
                     follow (their next sync goes there, `resync` lists them); the project's new calls go there too, and
                     a link to an organization project of another organization is dropped. Safe to run again after an
                     interruption: what moved already is no longer listed in the other organizations.
  card_local         "Copy from this PC": this PC's card as a start for the shared one (only what it has room for)
  card also says `changed_by`: who else changed the card after my last prep of this project (note_prep)
  state, state_save {base, body}, state_suggest {decisions, risks, day}   the current state (org_context.py)
  sources, source_add {input, title, note}, source_remove {id}            the map of sources
  index, index_search {text}, index_remove {ref}                          the file index (words; no vector here)
  history, restore {id, old}                                              history with Restore
  A project may be named by `root` instead of `slug` (the call page).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import call_sync as CSY
from . import org_context as OC
from . import server_step as SS
from . import shell_access

OPS = ("section", "link", "private", "card", "card_save", "registers", "register_change", "register_delete", "move",
       "card_local", "state", "state_save", "state_suggest", "sources", "source_add", "source_remove", "index",
       "index_search", "index_remove", "history", "restore")
PREP_FILE = "org-card-prep.json"
LIMITS = {"description": 2000, "goal": 1000, "people": 50, "glossary": 300, "rules": 50, "rule": 500, "languages": 10}
FIELDS = ("description", "goal", "client", "people", "glossary", "rules", "languages", "audience")
KINDS = ("decision", "task", "risk")
STATUSES = {"decision": ["made", "proposed", "reverted"], "task": ["open", "done", "dropped"], "risk": ["open", "closed"]}
ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


# ---------------------------------------------------------------- the organizations of /v1/me

def me_of(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("user"), dict):
        return None
    orgs = []
    for g in o.get("organizations") or []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str):
            continue
        pol = g.get("policy") if isinstance(g.get("policy"), dict) else {}
        fl = g.get("flags") if isinstance(g.get("flags"), dict) else {}
        kind = _s(g.get("kind"))
        orgs.append({"id": g["id"].lower(), "name": _s(g.get("name")), "kind": kind, "personal": kind == "personal",
                     "allow_private": pol.get("allow_private_calls") is not False,
                     "org_projects": fl.get("org_projects") is True and kind == "team"})
    return {"user_id": _s(o["user"].get("id")).lower(), "orgs": orgs, "default_org": _s(o.get("default_org_id")).lower()}


def org(me: dict, oid: str) -> Optional[dict]:
    return next((g for g in me["orgs"] if g["id"] == (oid or "").lower()), None) if oid else None


def target_org(me: dict, p: dict) -> Optional[dict]:
    """Where the project's new calls go: its linked organization project's organization (or its own), else the default."""
    return org(me, CSY.home_org(p)) or org(me, me["default_org"]) or next((g for g in me["orgs"] if g["personal"]), None)


def org_projects(a: Any, user_id: str) -> List[dict]:
    """PacenoteServer.orgProjects: only the projects I am on, not archived, by name."""
    out = []
    for p in a if isinstance(a, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or p.get("archived") is True:
            continue
        members = [m.lower() for m in p.get("member_ids") or [] if isinstance(m, str)]
        if user_id and user_id.lower() not in members:
            continue
        out.append({"id": p["id"].lower(), "name": _s(p.get("name"))})
    return sorted(out, key=lambda x: x["name"].lower())


# ---------------------------------------------------------------- the shared card (OrgCard)

def empty_card() -> dict:
    return {"description": "", "goal": "", "client_name": "", "client_site": "", "people": [], "glossary": [], "rules": [],
            "languages": [], "audience": ""}


def parse_shared(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("id"), str):
        return None
    k = o.get("card") if isinstance(o.get("card"), dict) else {}
    cl = k.get("client") if isinstance(k.get("client"), dict) else {}
    card = {"description": _s(k.get("description")), "goal": _s(k.get("goal")), "audience": _s(k.get("audience")),
            "client_name": _s(cl.get("name")), "client_site": _s(cl.get("site")),
            "people": [{"name": _s(p.get("name")), "role": _s(p.get("role")), "side": _s(p.get("side")) or "client",
                        "note": _s(p.get("note"))} for p in k.get("people") or [] if isinstance(p, dict) and _s(p.get("name"))],
            "glossary": [{"term": _s(g.get("term")), "note": _s(g.get("note"))} for g in k.get("glossary") or []
                         if isinstance(g, dict) and _s(g.get("term"))],
            "rules": [r for r in k.get("rules") or [] if isinstance(r, str)],
            "languages": [x for x in k.get("languages") or [] if isinstance(x, str)]}
    v = k.get("version")
    by = k.get("updated_by") if isinstance(k.get("updated_by"), dict) else {}
    return {"id": o["id"].lower(), "org_id": _s(o.get("org_id")).lower(), "name": _s(o.get("name")), "archived": o.get("archived") is True,
            "card": card, "version": v if isinstance(v, str) else str(v) if isinstance(v, int) else "0",
            "updated_by_id": _s(by.get("id")).lower(), "updated_by_name": _s(by.get("name")), "updated_at": _s(k.get("updated_at")),
            "members": [{"id": _s(p.get("user_id")).lower(), "name": _s(p.get("name"))} for p in o.get("people") or []
                        if isinstance(p, dict) and isinstance(p.get("user_id"), str)],
            "changed": [x for x in o.get("changed") or [] if isinstance(x, str)]}


def value(c: dict, field: str) -> Any:
    """A field as the server takes it, within its limits."""
    if field == "description":
        return _s(c.get("description"))[:LIMITS["description"]]
    if field == "goal":
        return _s(c.get("goal"))[:LIMITS["goal"]]
    if field == "client":
        return {"name": _s(c.get("client_name"))[:200], "site": _s(c.get("client_site"))[:300]}
    if field == "people":
        return [{"name": _s(p.get("name"))[:200], "role": _s(p.get("role"))[:200],
                 "side": p.get("side") if p.get("side") in ("client", "team", "other") else "client", "note": _s(p.get("note"))[:300]}
                for p in (c.get("people") or [])[:LIMITS["people"]] if isinstance(p, dict)]
    if field == "glossary":
        return [{"term": _s(g.get("term"))[:100], "note": _s(g.get("note"))[:300]}
                for g in (c.get("glossary") or [])[:LIMITS["glossary"]] if isinstance(g, dict)]
    if field == "rules":
        return [_s(r)[:LIMITS["rule"]] for r in (c.get("rules") or [])[:LIMITS["rules"]]]
    if field == "languages":
        return [_s(x) for x in (c.get("languages") or [])[:LIMITS["languages"]]]
    return _s(c.get("audience"))[:50]


def same(a: dict, b: dict, field: str) -> bool:
    return json.dumps(value(a, field), sort_keys=True) == json.dumps(value(b, field), sort_keys=True)


def edited(base: dict, draft: dict) -> List[str]:
    return [f for f in FIELDS if not same(base, draft, f)]


def card_patch(base: dict, draft: dict) -> dict:
    """Only the fields I changed (the server writes one history row per field)."""
    return {f: value(draft, f) for f in edited(base, draft)}


SETS = {"description": ("description",), "goal": ("goal",), "client": ("client_name", "client_site"), "people": ("people",),
        "glossary": ("glossary",), "rules": ("rules",), "languages": ("languages",), "audience": ("audience",)}


def rebase(base: dict, draft: dict, server: dict) -> Tuple[dict, List[str]]:
    """After a 409: my edits on top of the newer card, field by field. `conflicts`: both of us changed it differently."""
    out, conflicts = json.loads(json.dumps(server)), []
    for f in edited(base, draft):
        if not same(base, server, f) and not same(server, draft, f):
            conflicts.append(f)
        for k in SETS[f]:
            out[k] = draft.get(k)
    return out, conflicts


def if_match(version: Any) -> str:
    return '"' + str(version or "0").strip('"') + '"'


def is_plan(code: int, d: bytes) -> bool:
    o = SS.obj(d)
    t = (o.get("type") or "") if isinstance(o, dict) else ""
    return code == 402 or (code == 403 and isinstance(t, str) and t.split("/")[-1] == "plan")


def outcome(code: int, d: bytes) -> str:
    """saved, newer, read_only, gone, plan, invalid or failed (OrgCard.outcome; 204 is a register delete)."""
    if code in (200, 204):
        return "saved"
    if code in (409, 428):
        return "newer"
    if is_plan(code, d):
        return "plan"
    return {403: "read_only", 404: "gone", 422: "invalid"}.get(code, "failed")


def problem_key(code: int, d: bytes) -> str:
    """OrgCardStore.problemText's word key."""
    if is_plan(code, d):
        return "orgcard.err.plan"
    return {403: "orgcard.err.noAccess", 404: "orgcard.err.gone"}.get(code, "orgcard.err.other")


# ---------------------------------------------------------------- the registers (OrgRegister)

def parse_items(a: Any) -> Optional[List[dict]]:
    if not isinstance(a, list):
        return None
    out = []
    for o in a:
        if not isinstance(o, dict) or o.get("kind") not in KINDS or not isinstance(o.get("id"), str):
            continue
        text = o.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        k = o["kind"]
        who = _s(o.get("made_by")) if k == "decision" else _s(o.get("said_by")) if k == "risk" else _s(o.get("assignee"))
        au = o.get("call_author") if isinstance(o.get("call_author"), dict) else {}
        out.append({"kind": k, "id": o["id"].lower(), "text": text, "who": who, "status": _s(o.get("status")),
                    "rev": o.get("rev") if isinstance(o.get("rev"), int) else 0, "edited_by": _s(o.get("edited_by")).lower(),
                    "edited_at": _s(o.get("edited_at")), "call_date": _s(o.get("call_date")),
                    "author_id": _s(au.get("id")).lower(), "author_name": _s(au.get("name")), "mine": o.get("mine") is True,
                    "can_edit": o.get("can_edit") is True, "can_delete": o.get("can_delete") is True,
                    "due": _s(o.get("due_date"))[:10], "owner_user_id": _s(o.get("owner_user_id")).lower()})
    return out


def from_colleagues(items: List[dict]) -> List[dict]:
    """Mine are already in this PC's own register; the organization part adds only my colleagues' items."""
    return [i for i in items if not i["mine"]]


def closed(i: dict) -> bool:
    return i.get("status") in ("done", "dropped", "reverted", "closed")


def item_patch(i: dict, c: dict) -> dict:
    """Only what changes; a decision or risk takes only the status. `due`/`owner`: "" clears, None leaves."""
    o: Dict[str, Any] = {}
    s = c.get("status")
    if isinstance(s, str) and s != i["status"] and s in STATUSES[i["kind"]]:
        o["status"] = s
    if i["kind"] != "task":
        return o
    d = c.get("due")
    if isinstance(d, str) and d != i["due"]:
        if not d:
            o["due_date"] = None
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            o["due_date"] = d
    u = c.get("owner")
    if isinstance(u, str) and u.lower() != i["owner_user_id"]:
        o["owner_user_id"] = u.lower() or None
    return o


def applied(i: dict, c: dict, ans: Any, me: str, owner_name: str = "") -> dict:
    n = dict(i)
    o = ans if isinstance(ans, dict) else {}
    if isinstance(o.get("rev"), int):
        n["rev"] = o["rev"]
    ch = {x for x in o.get("changed") or [] if isinstance(x, str)}
    if "status" in ch and isinstance(c.get("status"), str):
        n["status"] = c["status"]
    if "due_date" in ch and isinstance(c.get("due"), str):
        n["due"] = c["due"]
    if "owner_user_id" in ch and isinstance(c.get("owner"), str):
        n["owner_user_id"] = c["owner"].lower()
        n["who"] = owner_name if c["owner"] else ""
    if ch:
        n["edited_by"] = me.lower()
    return n


# ---------------------------------------------------------------- the project and its link

def registry(data: Path):
    from . import projects
    return projects.Registry(data)


def linked(p: dict) -> bool:
    return bool(p.get("orgProjectID")) and bool(p.get("orgProjectOrg"))


def base(p: dict) -> str:
    return "/v1/orgs/{}/projects/{}".format(p["orgProjectOrg"], p["orgProjectID"])


# ---------------------------------------------------------------- "changed since your last prep", "Copy from this PC"

def _prep_path(data: Path) -> Path:
    return Path(data) / "state" / PREP_FILE


def last_preps(data: Path) -> Dict[str, str]:
    try:
        o = json.loads(_prep_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in o.items() if isinstance(v, str)} if isinstance(o, dict) else {}


def note_prep(root: str, data: Optional[Path] = None, now: Optional[str] = None) -> bool:
    """A prep of the project at `root` finished: the time "since your last prep" counts from (per organization project)."""
    import datetime as _dt
    data = Path(data or support())
    try:
        p = registry(data).by_root(root)
    except Exception:
        return False
    if not p or not linked(p):
        return False
    preps = last_preps(data)
    preps[_s(p.get("orgProjectID")).lower()] = now or _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    path = _prep_path(data)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".{}.tmp".format(os.getpid()))
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(preps, indent=2, sort_keys=True))
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def _when(x: str):
    import datetime as _dt
    try:
        t = _dt.datetime.fromisoformat(x.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def changed_since_prep(v: dict, last_prep: Optional[str], me: str) -> Optional[str]:
    """OrgCard.changedSincePrep: the name when someone else changed the card after my last prep of this project; None
    when I changed it, nobody did, or I never prepared it."""
    p, at = _when(last_prep or ""), _when(v.get("updated_at") or "")
    if p is None or at is None or at <= p or not v.get("updated_by_id") or CSY.same_account(v["updated_by_id"], me):
        return None
    return v.get("updated_by_name") or "?"


def from_local(p: dict) -> dict:
    """OrgCard.fromLocal: this PC's card as a start for an empty shared one."""
    c = empty_card()
    c.update(description=_s(p.get("about")), goal=_s(p.get("goal")), client_name=_s(p.get("client")),
             glossary=[{"term": g, "note": ""} for g in p.get("glossary") or [] if isinstance(g, str) and g.strip()],
             languages=[x for x in (_s(p.get("defaultLanguage")), _s(p.get("clientLanguage"))) if x])
    return c


# ---------------------------------------------------------------- move to another organization

def _project_ids_forget(data: Path, email: str, org_id: str, slug: str) -> None:
    ids = CSY._read_project_ids(data)
    prefix = CSY.project_key(email, org_id, not org_id, CSY.local_slug(slug), "")
    for k in [k for k in ids if k == prefix or k.startswith(prefix + "|")]:
        del ids[k]
    CSY._write_project_ids(data, ids)


def project_calls(p: dict) -> List[Path]:
    from . import call_layout
    r = _s(p.get("root"))
    return [f for f in call_layout.files(Path(r) / "live") if f.suffix == ".md"] if r else []


def move(api, p: dict, target: str, data: Path, reg) -> dict:
    me = me_of(SS.get_json(api, "/v1/me"))
    if me is None:
        return {"ok": False, "error": "no account"}
    if org(me, target) is None:
        return {"ok": True, "outcome": "failed", "code": 404, "key": "proj.org.move.err"}
    slug = CSY.local_slug(_s(p.get("slug")))
    email = _s((api.session or {}).get("email"))
    for g in me["orgs"]:
        if g["id"] == target:
            continue
        c, d = api.call("GET", "/v1/projects" + CSY.org_query(g["id"]))
        if c != 200:
            continue
        for r in SS.obj(d) if isinstance(SS.obj(d), list) else []:
            if not isinstance(r, dict) or r.get("local_slug") != slug or not isinstance(r.get("id"), str):
                continue
            mc, md = api.call("POST", "/v1/projects/{}/move".format(r["id"]), CSY.json_bytes({"org_id": target}))
            if mc != 200:
                return {"ok": True, "outcome": "failed", "code": mc, "key": "proj.org.move.err", "error": CSY.problem_text(md, mc)}
        _project_ids_forget(data, email, "" if g["personal"] else g["id"], slug)
    # the PC follows: my calls on the server now belong to the target (a state with no owner kept is asked for)
    moved = []
    for t in project_calls(p):
        path = CSY.state_path(str(t))
        st = CSY.load_state(path)
        if st is None or not (st["callID"] or st["orgID"]):
            continue
        owner = st["ownerID"]
        if not owner and st["callID"]:
            c, d = api.call("GET", "/v1/calls/{}{}".format(st["callID"], CSY.org_query(target)))
            o = SS.obj(d)
            owner = _s(o.get("owner_id")) if c == 200 and isinstance(o, dict) else ""
        if not CSY.same_account(owner, me["user_id"]):
            continue
        saved, _disk = CSY.update(path, lambda s: s.update(orgID=target, error=""))
        if saved is not None:
            moved.append(t.name)        # the call's id in the window (its file name)
    p["orgID"] = target
    if linked(p) and _s(p.get("orgProjectOrg")).lower() != target:
        for k in ("orgProjectID", "orgProjectOrg", "orgProjectName"):
            p[k] = ""
    reg.save()
    return {"ok": True, "outcome": "moved", "org": target, "resync": moved}


# ---------------------------------------------------------------- the organization project's context

def _ctx_problem(c: int, d: bytes) -> dict:
    return {"ok": False, "code": c, "key": problem_key(c, d), "error": CSY.problem_text(d, c)}


def context(api, p: dict, op: str, req: dict) -> dict:
    b = base(p)
    if op == "state":
        c, d = api.call("GET", b + "/state")
        v = OC.state(SS.obj(d)) if c == 200 else None
        return {"ok": True, "state": v} if v else _ctx_problem(c, d)
    if op == "state_suggest":
        c, d = api.call("GET", b + "/state")
        v = OC.state(SS.obj(d)) if c == 200 else None
        if v is None:
            return _ctx_problem(c, d)
        dec = [_s(x) for x in req.get("decisions") or [] if _s(x).strip()]
        risks = [_s(x) for x in req.get("risks") or [] if _s(x).strip()]
        new = OC.suggest(v["body"], _s(req.get("day")), dec, risks)
        return {"ok": True, "state": v, "body": new, "diff": [list(x) if x else None for x in OC.compact(OC.diff(v["body"], new))],
                "changes": new != v["body"]}
    if op == "state_save":
        bv, body = req.get("base") if isinstance(req.get("base"), dict) else {}, _s(req.get("body"))
        if not OC.fits(body):
            return {"ok": True, "outcome": "too_long"}
        c, d = api.call("PUT", b + "/state", CSY.json_bytes({"body_md": body}), headers=OC.state_headers(_s(bv.get("version")) or "0"))
        out = OC.outcome(c, CSY.problem_text(d, c) if c not in (200, 201) else "")
        if out == "saved":
            return {"ok": True, "outcome": "saved", "state": OC.state(SS.obj(d)) or dict(bv, body=body)}
        if out == "newer":
            c2, d2 = api.call("GET", b + "/state")
            return {"ok": True, "outcome": "newer", "state": OC.state(SS.obj(d2)) if c2 == 200 else None, "body": body}
        return {"ok": True, "outcome": out, "code": c, "error": CSY.problem_text(d, c)}
    if op == "sources":
        c, d = api.call("GET", b + "/sources")
        v = OC.sources(SS.obj(d)) if c == 200 else None
        return {"ok": True, "sources": v} if v is not None else _ctx_problem(c, d)
    if op == "source_add":
        r = OC.recognize(_s(req.get("input")))
        if r is None:
            return {"ok": True, "outcome": "bad"}
        c, d = api.call("POST", b + "/sources", CSY.json_bytes(OC.source_body(r[0], r[1], _s(req.get("title")), _s(req.get("note")))))
        if c in (200, 201):
            return {"ok": True, "outcome": "added", "kind": r[0]}
        return {"ok": True, "outcome": "full" if c == 409 else "failed", "code": c, "error": CSY.problem_text(d, c)}
    if op == "source_remove":
        sid = _s(req.get("id")).lower()
        if not ID.match(sid):
            return {"ok": False, "error": "bad source"}
        c, d = api.call("DELETE", b + "/sources/" + sid)
        if c in (204, 404):
            return {"ok": True, "outcome": "removed"}
        return {"ok": True, "outcome": "not_yours" if c == 403 else "failed", "code": c, "error": CSY.problem_text(d, c)}
    if op == "index":
        c, d = api.call("GET", b + "/index")
        v = OC.files(SS.obj(d)) if c == 200 else None
        return {"ok": True, "files": v} if v is not None else _ctx_problem(c, d)
    if op == "index_search":
        c, d = api.call("POST", b + "/index/search", CSY.json_bytes(OC.search_body(_s(req.get("text")))))
        v = OC.files(SS.obj(d)) if c == 200 else None
        return {"ok": True, "files": v} if v is not None else _ctx_problem(c, d)
    if op == "index_remove":
        ref = _s(req.get("ref"))
        if not ref:
            return {"ok": False, "error": "bad file"}
        c, d = api.call("DELETE", OC.index_path(b, ref))
        return {"ok": True, "outcome": "removed"} if c in (204, 404) else {"ok": True, "outcome": "failed", "code": c,
                                                                           "error": CSY.problem_text(d, c)}
    if op == "history":
        c, d = api.call("GET", b + "/history?limit=60")
        v = OC.history(SS.obj(d)) if c == 200 else None
        if v is None:
            return _ctx_problem(c, d)
        c2, d2 = api.call("GET", b)
        members = ((parse_shared(SS.obj(d2)) or {}).get("members") or []) if c2 == 200 else []
        return {"ok": True, "history": [OC.row(x, members) for x in v]}
    # restore
    cid = _s(req.get("id"))
    if not re.match(r"^[A-Za-z0-9_-]{1,80}$", cid):
        return {"ok": False, "error": "bad change"}
    c, d = api.call("POST", b + "/history/{}/restore".format(cid), CSY.json_bytes({"value": "old" if req.get("old") is not False else "new"}))
    return {"ok": True, "outcome": "restored"} if c == 200 else {"ok": True, "outcome": "failed", "code": c, "error": CSY.problem_text(d, c)}


def _clean_item(i: Any) -> Optional[dict]:
    if not isinstance(i, dict) or i.get("kind") not in KINDS or not ID.match(_s(i.get("id"))):
        return None
    return {"kind": i["kind"], "id": i["id"].lower(), "status": _s(i.get("status")), "rev": i.get("rev") if isinstance(i.get("rev"), int) else 0,
            "due": _s(i.get("due")), "owner_user_id": _s(i.get("owner_user_id")).lower(), "who": _s(i.get("who")),
            "text": _s(i.get("text")), "edited_by": _s(i.get("edited_by"))}


def step(api, req: dict, data: Optional[Path] = None) -> dict:
    data = data or support()
    reg = registry(data)
    p = reg.by_slug(_s(req.get("slug"))) if _s(req.get("slug")) else reg.by_root(_s(req.get("root"))) if _s(req.get("root")) else None
    if not p:
        return {"ok": False, "error": "unknown_project"}
    op = req.get("op")
    if op == "move":
        return move(api, p, _s(req.get("org")).lower(), data, reg)
    if op == "card_local":
        return {"ok": True, "card": from_local(p)}
    if op in ("section", "link", "private"):
        me = me_of(SS.get_json(api, "/v1/me"))
        if me is None:
            return {"ok": False, "error": "no account"}
        lists = {}
        for g in me["orgs"]:
            if g["org_projects"]:
                c, d = api.call("GET", "/v1/orgs/{}/projects".format(g["id"]))
                lists[g["id"]] = org_projects(SS.obj(d), me["user_id"]) if c == 200 else None
        if op == "link":
            oid, pid = _s(req.get("org")).lower(), _s(req.get("id")).lower()
            if not pid:
                for k in ("orgProjectID", "orgProjectOrg", "orgProjectName"):
                    p[k] = ""
            else:
                op_ = next((x for x in lists.get(oid) or [] if x["id"] == pid), None)
                if op_ is None:
                    return {"ok": False, "error": "not_on_project"}
                p.update(orgProjectID=pid, orgProjectOrg=oid, orgProjectName=op_["name"], serverSync=True)
            reg.save()
        if op == "private":
            on = req.get("on") is True
            t = target_org(me, p)
            if on and t is not None and not t["personal"] and not t["allow_private"] and p.get("privateByDefault") is not True:
                return {"ok": False, "error": "private_off", "org": t["name"]}
            p["privateByDefault"] = on
            reg.save()
        t = target_org(me, p)
        known = any(x["id"] == _s(p.get("orgProjectID")).lower() for v in lists.values() if v for x in v)
        return {"ok": True, "has_orgs": any(not g["personal"] for g in me["orgs"]),
                "orgs": [{"id": g["id"], "name": g["name"], "personal": g["personal"]} for g in me["orgs"]],
                "project": _s(p.get("name")),
                "target": {"id": t["id"], "name": t["name"], "personal": t["personal"], "allow_private": t["allow_private"]} if t else None,
                "linkable": [{"id": g["id"], "name": g["name"], "projects": lists.get(g["id"]) or [], "loaded": lists.get(g["id"]) is not None}
                             for g in me["orgs"] if g["org_projects"]],
                "link": {"id": _s(p.get("orgProjectID")).lower(), "org": _s(p.get("orgProjectOrg")).lower(),
                         "name": _s(p.get("orgProjectName")), "known": known} if linked(p) else None,
                "private": p.get("privateByDefault") is True, "server_sync": p.get("serverSync") is True}
    if not linked(p):
        return {"ok": False, "error": "not_linked"}
    if op == "card":
        c, d = api.call("GET", base(p))
        v = parse_shared(SS.obj(d)) if c == 200 else None
        if not v:
            return {"ok": False, "code": c, "key": problem_key(c, d), "error": CSY.problem_text(d, c)}
        me = _s((api.session or {}).get("user_id"))
        return {"ok": True, "shared": v, "changed_by": changed_since_prep(v, last_preps(data).get(v["id"]), me)}
    if op in ("state", "state_save", "state_suggest", "sources", "source_add", "source_remove", "index", "index_search",
              "index_remove", "history", "restore"):
        return context(api, p, op, req)
    if op == "card_save":
        b, draft = req.get("base"), req.get("draft")
        if not isinstance(b, dict) or not isinstance(b.get("card"), dict) or not isinstance(draft, dict):
            return {"ok": False, "error": "bad card"}
        body = card_patch(b["card"], draft)
        if not body:
            return {"ok": True, "outcome": "saved", "shared": b}
        c, d = api.call("PATCH", base(p) + "/card", CSY.json_bytes(body), headers={"If-Match": if_match(b.get("version"))})
        out = outcome(c, d)
        if out == "saved":
            return {"ok": True, "outcome": "saved", "shared": parse_shared(SS.obj(d)) or b}
        if out == "newer":
            c2, d2 = api.call("GET", base(p))
            v = parse_shared(SS.obj(d2)) if c2 == 200 else None
            if v is None:
                return {"ok": True, "outcome": "newer", "shared": None}
            merged, conflicts = rebase(b["card"], draft, v["card"])
            return {"ok": True, "outcome": "newer", "shared": v, "draft": merged, "conflicts": conflicts}
        return {"ok": True, "outcome": out, "error": CSY.problem_text(d, c)}
    if op == "registers":
        c, d = api.call("GET", base(p) + "/registers")
        items = parse_items(SS.obj(d)) if c == 200 else None
        if items is None:
            return {"ok": False, "code": c, "key": problem_key(c, d), "error": CSY.problem_text(d, c)}
        c2, d2 = api.call("GET", base(p))
        v = parse_shared(SS.obj(d2)) if c2 == 200 else None
        me = me_of(SS.get_json(api, "/v1/me")) or {"user_id": ""}
        return {"ok": True, "items": from_colleagues(items), "members": (v or {}).get("members") or [], "me": me["user_id"]}
    i = _clean_item(req.get("item"))
    if i is None:
        return {"ok": False, "error": "bad item"}
    path = base(p) + "/registers/{}/{}".format(i["kind"], i["id"])
    if op == "register_delete":
        c, d = api.call("DELETE", path)
        return {"ok": True, "outcome": outcome(c, d), "error": "" if c in (200, 204) else CSY.problem_text(d, c)}
    ch = req.get("change") if isinstance(req.get("change"), dict) else {}
    body = item_patch(i, ch)
    if not body:
        return {"ok": True, "outcome": "saved", "item": i}
    c, d = api.call("PATCH", path, CSY.json_bytes(body), headers={"If-Match": if_match(i["rev"])})
    out = outcome(c, d)
    me = _s(req.get("me")).lower()
    return {"ok": True, "outcome": out, "item": applied(i, ch, SS.obj(d), me, _s(req.get("owner_name"))) if out == "saved" else i,
            "error": "" if out == "saved" else CSY.problem_text(d, c)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.org_projects")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()
    except ValueError:
        req = {}
    if not isinstance(req, dict) or req.get("op") not in OPS:
        out = {"ok": False, "error": "unknown op"}
    else:
        out = SS.run_step(req, a.api, a.app_version, step)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
