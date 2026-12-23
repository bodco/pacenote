"""Access to one call and its comments (api-contract v1): the requests and the answers behind the window's comments, Who
can open it and the edit of a colleague's items. The steps run inside livetips_m0.team_calls (`OPS`), with the account's
session; nothing is stored on the PC and nothing here writes a log.

An older server (404, 405) or one with the switch off (503) answers `{"ok": true, "off": true}` for a read: the window
hides the controls. A write gives `gone` (404: the comment, the item or the call is not there any more), `conflict` with
the server's `current` (409) or the code.
"""
from __future__ import annotations

import urllib.parse
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import call_sync as CS
from . import server_step as SS

OPS = ("sharing", "comments", "comment_add", "comment_edit", "comment_delete", "access", "access_set", "item_edit", "item_add")
LEVELS = ("none", "open", "comment", "edit")
VISIBLE = ("me", "author", "all")
KINDS = ("task", "decision", "risk")
MAX_TEXT = 4000
MAX_ITEM = 2000          # the server's length of a decision, a task and a risk
MAX_GRANTS = 50


def same_id(a: Any, b: Any) -> bool:
    return CS.same_account(a if isinstance(a, str) else "", b if isinstance(b, str) else "")


def user_id(me: Any) -> str:
    u = me.get("user") if isinstance(me, dict) else None
    return u["id"] if isinstance(u, dict) and isinstance(u.get("id"), str) else ""


def sharing_on(org: Any) -> bool:
    return isinstance(org, dict) and org.get("kind") == "team" and org.get("call_sharing") is True


def missing(code: int) -> bool:
    """A server that does not have it, or has it switched off."""
    return code in (404, 405, 503)


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _n(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


# ---------------------------------------------------------------- answers

def level(v: Any) -> str:
    return v if v in LEVELS else "none"


def my_access(o: Any) -> Optional[dict]:
    """`access` of GET /v1/calls/{id}; None from an older server."""
    if not isinstance(o, dict):
        return None
    return {"level": level(o.get("level")), "can_comment": o.get("can_comment") is True,
            "can_edit": o.get("can_edit") is True, "can_set": o.get("can_set") is True}


def line(x: dict, fallback_id: str = "") -> dict:
    """One decision, task or risk: who it belongs to comes under its own name in each kind."""
    return {"id": _s(x.get("id")) or fallback_id, "text": _s(x.get("text")),
            "who": _s(x.get("assignee")) or _s(x.get("made_by")) or _s(x.get("said_by")),
            "status": _s(x.get("status")), "due": _s(x.get("due_date")), "rev": _n(x.get("rev"))}


def anchor(o: Any) -> dict:
    k = o.get("kind") if isinstance(o, dict) else None
    if k == "moment" and isinstance(o.get("at_s"), (int, float)) and not isinstance(o.get("at_s"), bool):
        return {"kind": "moment", "at_s": max(0, int(o["at_s"]))}
    if k in KINDS and _s(o.get("ref")):
        return {"kind": k, "ref": o["ref"]}
    return {"kind": "call"}


def comment(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not _s(o.get("id")):
        return None
    a = o.get("author") if isinstance(o.get("author"), dict) else {}
    return {"id": o["id"], "author_id": _s(a.get("id")), "author": _s(a.get("name")), "text": _s(o.get("text")),
            "visible_to": o.get("visible_to") if o.get("visible_to") in VISIBLE else "author", "anchor": anchor(o.get("anchor")),
            "parent_id": _s(o.get("parent_id")) or None, "created_at": _s(o.get("created_at")),
            "edited_at": _s(o.get("edited_at")) or None, "mine": o.get("mine") is True}


def access(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("people"), list):
        return None
    ps = [{"id": p["user_id"], "name": _s(p.get("name")), "level": level(p.get("level")),
           "reason": p.get("reason") if p.get("reason") in ("author", "lead") else "granted", "locked": p.get("locked") is True}
          for p in o["people"] if isinstance(p, dict) and _s(p.get("user_id"))]
    cs = [{"id": c["user_id"], "name": _s(c.get("name"))} for c in o.get("candidates") or []
          if isinstance(c, dict) and _s(c.get("user_id"))]
    return {"rev": _n(o.get("rev")), "can_set": o.get("can_set") is True, "is_private": o.get("is_private") is True,
            "team_level": level(o.get("team_level")), "people": ps, "candidates": cs}


# ---------------------------------------------------------------- requests

def path(org: str, call_id: str, *rest: str) -> str:
    parts = "".join("/" + urllib.parse.quote(p, safe="") for p in rest)
    return "/v1/calls/" + urllib.parse.quote(call_id, safe="") + parts + "?org_id=" + urllib.parse.quote(org, safe="-._~")


def bad_id(v: Any) -> bool:
    return not isinstance(v, str) or not v or any(ch in v for ch in "/?#") or v in (".", "..")


def _uuid(v: Any) -> Optional[str]:
    try:
        return str(uuid.UUID(v)) if isinstance(v, str) else None
    except ValueError:
        return None


def _text(v: Any, limit: int) -> Optional[str]:
    t = v.strip() if isinstance(v, str) else ""
    return t if 1 <= len(t) <= limit else None


def comment_body(req: dict) -> Optional[dict]:
    """POST .../comments. A reply names its parent only: the server gives it the parent's anchor and visibility."""
    t, cid = _text(req.get("text"), MAX_TEXT), _uuid(req.get("client_id"))
    vis = req.get("visible_to")
    if t is None or cid is None or vis not in VISIBLE:
        return None
    b: Dict[str, Any] = {"client_id": cid, "text": t, "visible_to": vis}
    if _s(req.get("parent_id")):
        b["parent_id"] = req["parent_id"]
    else:
        b["anchor"] = anchor(req.get("anchor"))
    return b


def comment_change(req: dict) -> Optional[dict]:
    b: Dict[str, Any] = {}
    if "text" in req:
        t = _text(req.get("text"), MAX_TEXT)
        if t is None:
            return None
        b["text"] = t
    if req.get("visible_to") in VISIBLE:
        b["visible_to"] = req["visible_to"]
    return b or None


def access_body(req: dict) -> Optional[dict]:
    """PUT .../access: the whole set of grants. `none` is no grant, so it is not sent."""
    ps = req.get("people")
    if not isinstance(ps, list) or not isinstance(req.get("rev"), int) or req.get("team_level") not in LEVELS:
        return None
    grants = {p["id"]: p["level"] for p in ps if isinstance(p, dict) and _s(p.get("id")) and p.get("level") in LEVELS[1:]}
    if len(grants) > MAX_GRANTS:
        return None
    return {"rev": req["rev"], "team_level": req["team_level"], "people": [{"user_id": k, "level": v} for k, v in grants.items()]}


def item_change(req: dict) -> Optional[dict]:
    """PATCH .../items/{id}: only what changed; an emptied person or date goes as null."""
    ch = req.get("changes")
    if not isinstance(ch, dict) or not isinstance(req.get("rev"), int):
        return None
    b: Dict[str, Any] = {"rev": req["rev"]}
    if "text" in ch:
        t = _text(ch["text"], MAX_ITEM)
        if t is None:
            return None
        b["text"] = t
    for k in ("assignee", "due_date"):
        if k in ch:
            b[k] = _s(ch[k]).strip() or None
    if _s(ch.get("status")):
        b["status"] = ch["status"]
    return b if len(b) > 1 else None


def item_new(req: dict) -> Optional[dict]:
    t, cid = _text(req.get("text"), MAX_ITEM), _uuid(req.get("client_id"))
    if t is None or cid is None or req.get("kind") not in KINDS:
        return None
    b: Dict[str, Any] = {"client_id": cid, "kind": req["kind"], "text": t}
    for k in ("assignee", "due_date"):
        if _s(req.get(k)).strip():
            b[k] = req[k].strip()
    return b


# ---------------------------------------------------------------- the steps

BAD = {"ok": False, "error": "invalid"}
REFUSED = ("comments_full", "items_full", "has_replies")   # 409 that a reload does not help


def _write(api: "CS.Api", method: str, p: str, body: Any, current: Callable[[Any], Any]) -> Tuple[Optional[Any], Optional[dict]]:
    """(the answer, None) or (None, what to tell the window)."""
    code, d = api.call(method, p, CS.json_bytes(body) if body is not None else None)
    if code in (200, 201, 204):
        return SS.obj(d) if d else {}, None
    if code == 404:
        return None, {"ok": False, "error": "not found", "code": 404, "gone": True}
    if missing(code):
        return None, {"ok": False, "error": "off", "code": code, "off": True}
    if code == 409:
        o = SS.obj(d)
        o = o if isinstance(o, dict) else {}
        # only a stale rev is a conflict to reload; a full list or a thread others replied to has its own code
        why = _s(o.get("code"))
        if why in REFUSED:
            return None, {"ok": False, "error": why, "code": 409, "refused": why}
        return None, {"ok": False, "error": _s(o.get("detail")) or "conflict", "code": 409, "conflict": True,
                      "current": current(o.get("current")) if isinstance(o.get("current"), dict) else None}
    raise SS.StepError(code, CS.problem_text(d, code))


def _read(api: "CS.Api", p: str) -> Optional[Any]:
    try:
        return SS.get_json(api, p)
    except SS.StepError as e:
        if missing(e.code):
            return None
        raise


def step(api: "CS.Api", req: dict, org: str, detail: Callable[[Any], Optional[dict]]) -> dict:
    op, cid = req.get("op"), req.get("id")
    if bad_id(cid):
        return {"ok": False, "error": "no call"}
    off = {"ok": True, "off": True}
    if op == "sharing":
        me = SS.get_json(api, "/v1/me")
        orgs = me.get("organizations") if isinstance(me, dict) else None
        if not any(isinstance(g, dict) and same_id(g.get("id"), org) and sharing_on(g) for g in orgs or []):
            return off
        d = detail(_read(api, path(org, cid)))
        return off if d is None or d["access"] is None else {"ok": True, "call": d, "me": user_id(me)}
    if op == "comments":
        o = _read(api, path(org, cid, "comments"))
        if not isinstance(o, dict) or not isinstance(o.get("items"), list):
            return off
        return {"ok": True, "comments": [c for c in map(comment, o["items"]) if c]}
    if op == "access":
        a = access(_read(api, path(org, cid, "access")))
        return off if a is None else {"ok": True, "access": a}
    if op == "comment_add":
        b = comment_body(req)
        if b is None:
            return dict(BAD)
        o, bad = _write(api, "POST", path(org, cid, "comments"), b, comment)
        return bad or {"ok": True, "comment": comment(o)}
    if op in ("comment_edit", "comment_delete"):
        if bad_id(req.get("comment_id")):
            return dict(BAD)
        p = path(org, cid, "comments", req["comment_id"])
        if op == "comment_delete":
            o, bad = _write(api, "DELETE", p, None, comment)
            return bad or {"ok": True}
        b = comment_change(req)
        if b is None:
            return dict(BAD)
        o, bad = _write(api, "PATCH", p, b, comment)
        return bad or {"ok": True, "comment": comment(o)}
    if op == "access_set":
        b = access_body(req)
        if b is None:
            return dict(BAD)
        o, bad = _write(api, "PUT", path(org, cid, "access"), b, access)
        return bad or {"ok": True, "access": access(o)}
    if op == "item_edit":
        b = item_change(req)
        if b is None or bad_id(req.get("item")):
            return dict(BAD)
        o, bad = _write(api, "PATCH", path(org, cid, "items", req["item"]), b, line)
        return bad or {"ok": True, "item": line(o) if isinstance(o, dict) else None}
    if op == "item_add":
        b = item_new(req)
        if b is None:
            return dict(BAD)
        o, bad = _write(api, "POST", path(org, cid, "items"), b, line)
        return bad or {"ok": True, "item": line(o) if isinstance(o, dict) else None}
    return {"ok": False, "error": f"unknown op {op!r}"}


__all__: List[str] = ["OPS", "step", "line", "my_access", "sharing_on", "same_id", "user_id", "missing"]
