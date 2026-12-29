"""Settings > Team (PB-15 A19, parity C13): who sets what for call analysis in an organization, and the requests behind
it. The rules are the Mac's CallAnalysisTeamSettings.swift; the steps run through `server_step` with the account's
session (`OPS`), nothing is stored on the PC and nothing here writes a log.

  - an owner, an admin or a C-level person sets the level of the lead's view (off, scores, evidence), the organization's
    default type of call and the type of every team;
  - a team lead sets the type of their own teams only; a member and a personal space get no control;
  - `evidence` is sent only with a confirmed tick (`evidence_consent`);
  - PB-451 (Mac PB-330): the owner of a team organization has the switch "Leads can add tasks and comments to members' calls"
    (`lead_items` of GET and PATCH /v1/orgs/{id}/policy); a server whose answer has no such key shows no row.

Which plan the organization is on is not known here (the rights of /v1/me name it for the default organization only), so
the page offers every level and the server's 403 `plan` answer says it in words (`team.err.plan`).
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from typing import Any, List, Optional

from . import call_analysis as CA
from . import call_analysis_run as CAR
from . import call_sync as CS
from . import lead_items as LI
from . import server_step as SS
from . import shell_access

OPS = ("orgs", "view", "set_level", "set_default", "set_team", "lead_items", "set_lead_items")
LEVELS = ("off", "scores", "evidence")
MANAGER_ROLES = ("owner", "admin")


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _id(v: Any) -> Optional[str]:
    try:
        return str(uuid.UUID(v)) if isinstance(v, str) else None
    except ValueError:
        return None


def _led(org: dict) -> List[str]:
    out = []
    for t in org.get("leads_teams") or []:
        i = _id(t.get("id") if isinstance(t, dict) else t)
        if i:
            out.append(i)
    return out


# ---------------------------------------------------------------- who sees what

def controls(org: Any) -> dict:
    none = {"all_teams": False, "led_teams": [], "org_default": False, "lead_view": False, "any": False}
    if not isinstance(org, dict) or org.get("kind") != "team":
        return none
    flags = org.get("flags")
    teams_on = isinstance(flags, dict) and flags.get("teams") is True      # a missing flag is off, as PacenoteServer.Org.teams
    manager = org.get("org_role") in MANAGER_ROLES or org.get("c_level") is True
    c = dict(none)
    if manager:
        c.update(all_teams=teams_on, org_default=True, lead_view=True)
    else:
        c["led_teams"] = _led(org)
    c["any"] = bool(c["all_teams"] or c["led_teams"] or c["org_default"] or c["lead_view"])
    return c


def sets_team(c: dict, team: Any) -> bool:
    i = _id(team)
    return bool(i) and (c["all_teams"] or i in c["led_teams"])


def orgs_of(me: Any) -> List[dict]:
    orgs = me.get("organizations") if isinstance(me, dict) else None
    out = []
    for g in orgs if isinstance(orgs, list) else []:
        c = controls(g)
        i = _id(g.get("id")) if isinstance(g, dict) else None
        if i and c["any"]:
            out.append({"id": i, "name": _s(g.get("name")), "controls": c})
    return out


def teams_of(raw: Any, c: dict) -> List[dict]:
    out = []
    for t in raw if isinstance(raw, list) else []:
        i = _id(t.get("id")) if isinstance(t, dict) else None
        if i and sets_team(c, i):
            tt = t.get("team_type")
            out.append({"id": i, "name": _s(t.get("name")), "team_type": tt if isinstance(tt, str) and tt else None})
    return sorted(out, key=lambda t: (t["name"].casefold(), t["id"]))


# ---------------------------------------------------------------- levels and bodies

def choices(current: str, plan_open: bool) -> List[dict]:
    cur = LEVELS.index(current) if current in LEVELS else 0
    return [{"level": lv, "enabled": plan_open or i <= cur} for i, lv in enumerate(LEVELS)]


def step(current: str, to: str, plan_open: bool) -> str:
    if to not in LEVELS or to == current:
        return "nothing"
    cur = LEVELS.index(current) if current in LEVELS else 0
    if LEVELS.index(to) > cur and not plan_open:
        return "needs_plan"
    return "confirm" if to == "evidence" else "send"


def toggled(on: bool, current: str) -> str:
    """The switch of the lead's view: on starts at scores, never at evidence; off is off."""
    if not on:
        return "off"
    return "scores" if current == "off" else current


def policy_body(level: Any, confirmed: bool) -> Optional[dict]:
    if level == "evidence":
        return {"policy": "evidence", "evidence_consent": True} if confirmed else None
    return {"policy": level} if level in LEVELS else None


def presets(lang: str = "en") -> List[dict]:
    rules = CAR.presets()
    return [{"key": p["key"], "name": CA._text(p, "name", lang), "when": CA._text(p, "when", lang)}
            for p in rules.get("presets") or [] if isinstance(p, dict) and isinstance(p.get("key"), str)]


def _known(key: Any) -> bool:
    return isinstance(key, str) and CAR.preset_of(CAR.presets(), key) is not None


def team_type_body(key: Any) -> Optional[dict]:
    return {"team_type": None} if key is None else ({"team_type": key} if _known(key) else None)


def default_body(key: Any) -> Optional[dict]:
    return {"default_preset": key} if _known(key) else None


def state_of(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or o.get("policy") not in LEVELS:
        return None
    ep = o.get("epoch")
    return {"policy": o["policy"], "default_preset": _s(o.get("default_preset")) or "regular",
            "evidence_since": _s(o.get("evidence_since")) or None,
            "epoch": ep if isinstance(ep, int) and not isinstance(ep, bool) else 0}


def problem_key(code: int, o: Any) -> Optional[str]:
    if 200 <= code < 300:
        return None
    if code == 403:
        return "team.err.plan" if isinstance(o, dict) and o.get("type") == "plan" else "team.only_leads"
    return "team.err.server"


# ---------------------------------------------------------------- the steps

def _read_teams(api: "CS.Api", org: str) -> list:
    code, d = api.call("GET", "/v1/orgs/" + org + "/teams")
    o = SS.obj(d) if code == 200 else None
    return o if isinstance(o, list) else (o.get("items") if isinstance(o, dict) and isinstance(o.get("items"), list) else [])


def _patch(api: "CS.Api", path: str, body: dict) -> tuple:
    code, d = api.call("PATCH", path, CS.json_bytes(body))
    o = SS.obj(d) if d else None
    key = problem_key(code, o)
    if key:
        return None, {"ok": False, "problem": key, "code": code}
    return o, None


def step_of(api: "CS.Api", req: dict) -> dict:
    a = SS.fields(req)
    op = a.get("op", req.get("op"))
    me = SS.get_json(api, "/v1/me")
    if op == "orgs":
        return {"ok": True, "orgs": orgs_of(me)}
    org = _id(a.get("org"))
    mine = next((g for g in orgs_of(me) if g["id"] == org), None)
    if mine is None:
        return {"ok": False, "error": "not_allowed"}
    c = mine["controls"]
    base = "/v1/orgs/" + org
    if op == "view":
        state = state_of(SS.get_json(api, base + "/analysis"))
        if state is None:
            return {"ok": False, "error": "bad_answer"}
        teams = teams_of(_read_teams(api, org), c) if c["all_teams"] or c["led_teams"] else []
        return {"ok": True, "state": state, "teams": teams, "controls": c, "presets": presets(_s(a.get("lang")))}
    if op == "set_level":
        level = a.get("level")
        if level not in LEVELS:
            return {"ok": False, "error": "bad_level"}
        if not c["lead_view"]:
            return {"ok": False, "error": "not_allowed"}
        body = policy_body(level, a.get("confirmed") is True)
        if body is None:
            return {"ok": False, "error": "needs_confirm"}
        o, bad = _patch(api, base + "/analysis", body)
        return bad or {"ok": True, "state": state_of(o)}
    if op == "set_default":
        if not c["org_default"]:
            return {"ok": False, "error": "not_allowed"}
        body = default_body(a.get("preset"))
        if body is None:
            return {"ok": False, "error": "bad_preset"}
        o, bad = _patch(api, base + "/analysis", body)
        return bad or {"ok": True, "state": state_of(o)}
    if op == "set_team":
        team = _id(a.get("team"))
        if not team or not sets_team(c, team):
            return {"ok": False, "error": "not_allowed"}
        body = team_type_body(a.get("preset"))
        if body is None:
            return {"ok": False, "error": "bad_preset"}
        o, bad = _patch(api, base + "/teams/" + team, body)
        return bad or {"ok": True}
    if op in ("lead_items", "set_lead_items"):
        raw = next((g for g in me.get("organizations") or [] if isinstance(g, dict) and _id(g.get("id")) == org), None) if isinstance(me, dict) else None
        if not LI.owns_switch(raw):
            return {"ok": False, "error": "not_allowed"}
        if op == "lead_items":
            code, d = api.call("GET", base + "/policy")
            on = LI.policy_on(SS.obj(d)) if code == 200 else None
            return {"ok": True, "shown": on is not None, "on": on is True}
        if not isinstance(a.get("on"), bool):
            return {"ok": False, "error": "bad_value"}
        o, bad = _patch(api, base + "/policy", {LI.POLICY_KEY: a["on"]})
        return bad or {"ok": True, "shown": True, "on": a["on"]}
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.team_settings")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()
    except ValueError:
        req = {}
    if not isinstance(req, dict) or SS.fields(req).get("op", req.get("op")) not in OPS:
        out = {"ok": False, "error": "unknown op"}
    else:
        out = SS.run_step(req, a.api, a.app_version, step_of)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
