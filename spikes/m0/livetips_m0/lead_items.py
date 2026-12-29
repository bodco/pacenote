"""PB-451 (parity E7, M20; Mac PB-330): a team lead adds tasks and comments to a member's call; the member's own text
stays as it is. The rules are the Mac's LeadItems.swift; the steps run inside livetips_m0.team_calls (`OPS`) with the
account's session. Nothing is stored on the PC and nothing here writes a log.

The server's contract (additive):
  GET   /v1/calls/{id}/lead-items            -> {enabled, can_add, items: [...]}  (the call's owner and its lead)
  POST  the same path {id, kind, task_id?, text, assignee?, due_date?}  (the id is made by the window, so a retry adds nothing twice)
  PATCH /v1/calls/{id}/lead-items/{item} {rev, text?, assignee?, due_date?, status?, state?}   (a stale rev is 409 with `current`)
A switched-off right answers 403 `lead_items_off`. Who may do what is the server's (`can_edit`, `can_decline`); nothing
here widens it. Any answer but a readable 200 to the GET is "nothing to show": an older server, a call this person may not
see, a gone call. The window then shows no control and no error.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from . import call_share as SH
from . import call_sync as CS
from . import server_step as SS

OPS = ("lead_list", "lead_add", "lead_edit")
OFF_CODE = "lead_items_off"
POLICY_KEY = "lead_items"
MAX_TEXT = 4000                 # the server's own limit, so nothing is cut before it
KINDS = ("task", "comment")
_SAFE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_ORG = re.compile(r"^[0-9A-Fa-f-]{36}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def safe_id(v: Any) -> bool:
    """An id that can go into a request path: ASCII letters, digits and dashes (a server call id)."""
    return isinstance(v, str) and bool(_SAFE.match(v))


def is_day(v: Any) -> bool:
    return isinstance(v, str) and bool(_DAY.match(v))


# ---------------------------------------------------------------- paths

def _org_query(org: Any) -> str:
    return "?org_id=" + org if isinstance(org, str) and _ORG.match(org) else ""


def path(call: str, org: str = "") -> Optional[str]:
    return "/v1/calls/" + call + "/lead-items" + _org_query(org) if safe_id(call) else None


def item_path(call: str, item: str, org: str = "") -> Optional[str]:
    return "/v1/calls/" + call + "/lead-items/" + item + _org_query(org) if safe_id(call) and safe_id(item) else None


# ---------------------------------------------------------------- answers

def parse_item(x: Any) -> Optional[dict]:
    if not isinstance(x, dict) or not _s(x.get("id")) or x.get("kind") not in KINDS:
        return None
    a = x.get("author") if isinstance(x.get("author"), dict) else {}
    kind = x["kind"]
    return {"id": x["id"], "kind": kind, "task_id": (_s(x.get("task_id")) or None) if kind == "comment" else None,
            "text": _s(x.get("text")), "assignee": _s(x.get("assignee")), "due_date": _s(x.get("due_date")),
            "status": "done" if x.get("status") == "done" else "open", "state": "declined" if x.get("state") == "declined" else "active",
            "author": {"user_id": _s(a.get("user_id")), "name": _s(a.get("name"))}, "created_at": _s(x.get("created_at")),
            "rev": x["rev"] if isinstance(x.get("rev"), int) and not isinstance(x.get("rev"), bool) else 0,
            "can_edit": x.get("can_edit") is True, "can_decline": x.get("can_decline") is True}


def rights(it: dict, me: str) -> dict:
    """What this person may change on an item: the server's flags are the limit. Nobody edits another person's comment."""
    task = it["kind"] == "task"
    own = (not task) and bool(me) and it["author"]["user_id"].lower() == me.lower()
    return {"text": it["can_edit"] and (task or own), "fields": it["can_edit"] and task,
            "tick": it["can_decline"] and task, "decline": it["can_decline"]}


def shown(it: dict, me: str) -> dict:
    return dict(it, rights=rights(it, me))


def list_of(o: Any, me: str = "") -> Optional[dict]:
    """The GET answer as the window shows it; None for anything that is not a list."""
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    items = [shown(i, me) for i in map(parse_item, o["items"]) if i]
    enabled, can_add = o.get("enabled") is True, o.get("can_add") is True
    return {"enabled": enabled, "can_add": can_add, "offers_add": enabled and can_add, "items": items}


def is_off(code: int, o: Any) -> bool:
    """The 403 of a switched-off right (`type`, `code` or `error` ending in it, or the `detail` naming it)."""
    if code != 403 or not isinstance(o, dict):
        return False
    return any(_s(o.get(k)).endswith(OFF_CODE) for k in ("type", "code", "error")) or OFF_CODE in _s(o.get("detail"))


# ---------------------------------------------------------------- a new item

def draft(req: dict) -> Optional[dict]:
    """A new task or comment: None for empty text, a comment without a real task id, a bad id or a bad kind."""
    text = _s(req.get("text")).strip()[:MAX_TEXT]
    kind, cid = req.get("kind"), req.get("client_id")
    if not text or kind not in KINDS or not safe_id(cid):
        return None
    d: Dict[str, Any] = {"id": cid, "kind": kind, "text": text, "task_id": None, "assignee": "", "due_date": ""}
    if kind == "comment":
        if not safe_id(req.get("task_id")):
            return None
        d["task_id"] = req["task_id"]
    else:
        due = _s(req.get("due_date")).strip()
        d.update(assignee=_s(req.get("assignee")).strip()[:200], due_date=due if is_day(due) else "")
    return d


def post_body(d: dict) -> dict:
    o: Dict[str, Any] = {"id": d["id"], "kind": d["kind"], "text": d["text"]}
    if d["kind"] == "comment" and d["task_id"]:
        o["task_id"] = d["task_id"]
    if d["assignee"]:
        o["assignee"] = d["assignee"]
    if d["due_date"]:
        o["due_date"] = d["due_date"]
    return o


def sent_post(code: int, o: Any) -> dict:
    """What a POST came to: done (the server has it), later (kept, sent again with the same id), off, refused."""
    if code in (200, 201):
        return {"state": "done", "item": parse_item(o)}
    if code == 409:                                  # the call's limit has no item: only an answer that carries it counts as sent
        it = parse_item(o)
        return {"state": "done", "item": it} if it else {"state": "refused", "code": 409}
    if is_off(code, o):
        return {"state": "off"}
    if code in (408, 429) or 500 <= code <= 599:
        return {"state": "later"}
    return {"state": "refused", "code": code}


def sent_patch(code: int, o: Any) -> dict:
    if code in (200, 201):
        return {"state": "done", "item": parse_item(o)}
    if code == 409:
        cur = o.get("current") if isinstance(o, dict) and isinstance(o.get("current"), dict) else (o.get("item") if isinstance(o, dict) else None)
        return {"state": "stale", "item": parse_item(cur) or parse_item(o)}
    if is_off(code, o):
        return {"state": "off"}
    if code in (408, 429) or 500 <= code <= 599:
        return {"state": "later"}
    return {"state": "refused", "code": code}


# ---------------------------------------------------------------- a change

def patch_body(it: dict, ch: Any, me: str) -> Optional[dict]:
    """The item's rev and only what this person may change, so a window can never send more than the rights allow."""
    if not isinstance(ch, dict):
        return None
    r, o = rights(it, me), {"rev": it["rev"]}
    if "text" in ch and r["text"]:
        t = _s(ch["text"]).strip()[:MAX_TEXT]
        if t and t != it["text"]:
            o["text"] = t
    if "assignee" in ch and r["fields"] and _s(ch["assignee"]) != it["assignee"]:
        o["assignee"] = _s(ch["assignee"]).strip()[:200]
    if "due_date" in ch and r["fields"] and _s(ch["due_date"]) != it["due_date"] and (not ch["due_date"] or is_day(ch["due_date"])):
        o["due_date"] = ch["due_date"] or None           # no day is null: the server refuses an empty string
    if ch.get("status") in ("open", "done") and r["tick"] and ch["status"] != it["status"]:
        o["status"] = ch["status"]
    if ch.get("state") in ("active", "declined") and r["decline"] and ch["state"] != it["state"]:
        o["state"] = ch["state"]
    return o if len(o) > 1 else None


def merged(server: dict, local: dict) -> dict:
    """A 409's current item has no text, owner or author: the shown ones stay; rev, status, state and date are the server's."""
    x = dict(server)
    for k in ("text", "assignee", "created_at"):
        if not x.get(k):
            x[k] = local.get(k, "")
    if not x.get("author") or x["author"] == {"user_id": "", "name": ""}:
        x["author"] = local["author"]
    if x.get("task_id") is None:
        x["task_id"] = local.get("task_id")
    return x


def task_id(row: Any, index: int) -> Optional[str]:
    """The server id of a task the page shows; None where it has none (a fallback "tasks-N"): such a row gets no Comment button."""
    i = _s(row.get("id")) if isinstance(row, dict) else ""
    return None if not safe_id(i) or i == f"tasks-{index}" else i


# ---------------------------------------------------------------- the owner's switch (Settings > Team)

def owns_switch(o: Any) -> bool:
    return isinstance(o, dict) and o.get("kind") == "team" and o.get("org_role") == "owner"


def policy_on(o: Any) -> Optional[bool]:
    """The policy answer's switch; None when the answer has no such key (an older server: the row is not shown)."""
    v = o.get(POLICY_KEY) if isinstance(o, dict) else None
    return v if isinstance(v, bool) else None


# ---------------------------------------------------------------- the steps

BAD = {"ok": False, "error": "invalid"}


def _get(api: Any, p: str, me: str) -> Optional[dict]:
    """The list at `p`; None for anything but a readable 200 below 500. A failing server raises, so the window keeps what it had."""
    code, d = api.call("GET", p)
    if code == 200:
        return list_of(SS.obj(d), me)
    if code >= 500:
        raise SS.StepError(code, "server")
    return None


def _me(api: Any) -> str:
    return SH.user_id(SS.get_json(api, "/v1/me"))


def _outcome(s: dict, me: str) -> dict:
    it = s.get("item")
    if s["state"] == "done":
        return {"ok": True, "item": shown(it, me) if it else None}
    if s["state"] == "stale":
        return {"ok": False, "stale": True, "item": it}
    if s["state"] in ("later", "off"):
        return {"ok": False, s["state"]: True, "error": OFF_CODE if s["state"] == "off" else "later"}
    return {"ok": False, "refused": s["code"], "error": "refused", **({"gone": True} if s["code"] in (404, 410) else {})}


def step(api: Any, req: dict, org: str, _detail: Optional[Callable[[Any], Optional[dict]]] = None) -> dict:
    op, cid = req.get("op"), req.get("id")
    if not safe_id(cid):
        return dict(BAD)
    if op == "lead_list":
        me = _me(api)
        l = _get(api, path(cid, org) or "", me)
        return {"ok": True, "off": True} if l is None else {"ok": True, "list": l, "me": me}
    if op == "lead_add":
        d = draft(dict(req, client_id=req.get("client_id")))
        if d is None:
            return dict(BAD)
        code, raw = api.call("POST", path(cid, org) or "", CS.json_bytes(post_body(d)))
        return _outcome(sent_post(code, SS.obj(raw)), _me(api))
    if op == "lead_edit":
        if not safe_id(req.get("item")):
            return dict(BAD)
        me = _me(api)
        l = _get(api, path(cid, org) or "", me)
        cur = next((i for i in (l or {}).get("items", []) if i["id"] == req["item"]), None)
        if cur is None:
            return {"ok": False, "error": "not found", "gone": True}
        body = patch_body(cur, req.get("changes"), me)
        if body is None:
            return dict(BAD)
        code, raw = api.call("PATCH", item_path(cid, req["item"], org) or "", CS.json_bytes(body))
        s = sent_patch(code, SS.obj(raw))
        if s["state"] == "stale" and s.get("item"):
            s["item"] = shown(merged(s["item"], cur), me)
        return _outcome(s, me)
    return {"ok": False, "error": f"unknown op {op!r}"}


__all__: List[str] = ["OPS", "step", "list_of", "rights", "patch_body", "owns_switch", "policy_on"]
