"""Windows parity C13 (PB-15 A13, A17, A18): call analysis in an organization, as pure data. The Mac's
CallAnalysisTeamType.Block and CallAnalysisJob.autoDefault (the after-call switch's default), CallAnalysisMeCache (the
last `/v1/me` for an offline PC), TeamCallAnalysis (the lead's row chip and the colleague's Analysis tab) and
TeamAnalysisAverages (Average score by person in the Team tab's Overview).

The lead sees a call's analysis only while the organization's lead-view policy in `/v1/me` is `scores` or `evidence`
and they lead a team or are C-level there (`team_calls.manages_someone`); an owner or admin by role, the policy `off`
or no block (an older server) show nothing and send no request. A private call never shows its analysis. The
explanation, quotes and better phrase show only at `evidence` and only when the answer's `detail` is `evidence`.
Never a summary, went well or next time line, a name or a hard flag, also when an answer would hold one.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

POLICIES = ("off", "scores", "evidence")
STATES = ("scored", "too_short", "thin_evidence", "no_applicable")
KEY_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
TIME_RE = re.compile(r"[0-9]{2}:[0-5][0-9]:[0-5][0-9]")
MAX_EVIDENCE = 2
CACHE = "me-analysis.json"
CACHE_VERSION = 1
QUIET = (403, 404, 405, 410)


def whole(v: Any) -> Optional[int]:
    """A whole number of a JSON answer (never a bool; 78.0 is 78)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return None


def is_key(s: Any) -> bool:
    return isinstance(s, str) and KEY_RE.fullmatch(s) is not None


def is_time(s: Any) -> bool:
    return isinstance(s, str) and TIME_RE.fullmatch(s) is not None


# ---------------------------------------------------------------- the /v1/me block (A13)

def block(v: Any) -> Optional[dict]:
    """CallAnalysisTeamType.block: an organization's `analysis` in `/v1/me`; None when there is none. `evidence`
    without a readable `evidence_since` reads as `scores` (no text is ever shared on a guess)."""
    if not isinstance(v, dict):
        return None
    teams = [t["team_type"] for t in v.get("team_types") or [] if isinstance(t, dict) and isinstance(t.get("team_type"), str)]
    projects: Dict[str, str] = {}
    for e in v.get("project_types") or []:
        if isinstance(e, dict) and isinstance(e.get("project_id"), str) and e["project_id"] and isinstance(e.get("team_type"), str) and e["team_type"]:
            projects.setdefault(e["project_id"].lower(), e["team_type"])
    policy = v.get("policy") if v.get("policy") in POLICIES else "off"
    since = v.get("evidence_since") if isinstance(v.get("evidence_since"), str) and v.get("evidence_since") else None
    if policy == "evidence" and since is None:
        policy = "scores"
    epoch = whole(v.get("epoch"))
    return {"policy": policy, "evidence_since": since if policy == "evidence" else None, "epoch": max(epoch or 0, 0),
            "default_preset": v.get("default_preset") if isinstance(v.get("default_preset"), str) else "",
            "preset": v.get("preset") if isinstance(v.get("preset"), str) else "",
            "preset_source": v.get("preset_source") if isinstance(v.get("preset_source"), str) else "",
            "team_types": teams, "project_types": projects}


def sets_standard(b: dict) -> bool:
    """Decision 6 (a): the organization has set a team type, an organization default or a project's type. A team whose
    type equals the default, and a default of Regular, count as not set."""
    d = b.get("default_preset") or "regular"
    return d != "regular" or any(t != d for t in b.get("team_types") or []) or bool(b.get("project_types"))


def _orgs(me: Any) -> List[dict]:
    return [g for g in (me.get("organizations") or []) if isinstance(g, dict)] if isinstance(me, dict) else []


def auto_default(me: Any) -> bool:
    """CallAnalysisJob.autoDefault: on when an organization of the person (not the personal space) has set a standard;
    an organization with no block (a server before S2) counts as set; a personal space alone, or no account known, is
    off."""
    for g in _orgs(me):
        if g.get("kind") == "personal":
            continue
        b = block(g.get("analysis"))
        if b is None or sets_standard(b):
            return True
    return False


def auto_on(setting: Any, me: Any) -> bool:
    """`analysisAuto` as the person left it, else the default."""
    return setting if isinstance(setting, bool) else auto_default(me)


# ---------------------------------------------------------------- the cache of /v1/me (CallAnalysisMeCache)

def cache_body(me: Any) -> Optional[dict]:
    """Trimmed on purpose: the person's id, the default organization and per organization its id, kind and block."""
    if not isinstance(me, dict):
        return None
    u = me.get("user") if isinstance(me.get("user"), dict) else {}
    uid = u.get("id") if isinstance(u.get("id"), str) else ""
    if not uid:
        return None
    return {"v": CACHE_VERSION, "user_id": uid, "default_org_id": me.get("default_org_id") or "",
            "organizations": [{"id": g.get("id") or "", "kind": g.get("kind") or "", "analysis": g.get("analysis")} for g in _orgs(me)]}


def write_cache(state: Path, me: Any) -> bool:
    body = cache_body(me)
    if body is None:
        return False
    p = Path(state) / CACHE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(body, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    return True


def _same(a: str, b: str) -> bool:
    x, y = ((s or "").lower().replace("-", "") for s in (a, b))
    return bool(x) and x == y


def read_cache(state: Path, user_id: str) -> Optional[dict]:
    """The cached `/v1/me` of `user_id` in the server's shape; None when missing, unreadable, of another version or of
    another person (never used signed out)."""
    try:
        o = json.loads((Path(state) / CACHE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(o, dict) or o.get("v") != CACHE_VERSION or not _same(str(o.get("user_id") or ""), user_id):
        return None
    return {"user": {"id": o["user_id"], "email": ""}, "default_org_id": o.get("default_org_id") or "",
            "organizations": [{"id": g.get("id") or "", "kind": g.get("kind") or "", "analysis": g.get("analysis")}
                              for g in o.get("organizations") or [] if isinstance(g, dict)]}


def remove_cache(state: Path) -> None:
    try:
        (Path(state) / CACHE).unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- the lead's view (A17)

def level(org: Any, manages: bool) -> Optional[str]:
    """TeamCallAnalysis.level: the level the Team tab shows analysis at for this organization; None: none at all."""
    if not manages or not isinstance(org, dict):
        return None
    b = block(org.get("analysis"))
    return b["policy"] if b and b["policy"] != "off" else None


def summary(v: Any) -> Optional[dict]:
    """A list item's `call_analysis` {preset, state, score}; None when it does not read."""
    if not isinstance(v, dict) or not is_key(v.get("preset")) or v.get("state") not in STATES:
        return None
    if v["state"] == "scored":
        n = whole(v.get("score"))
        return {"preset": v["preset"], "state": "scored", "score": n} if n is not None and 0 <= n <= 100 else None
    return {"preset": v["preset"], "state": v["state"], "score": None} if v.get("score") is None else None


def chip(item_analysis: Any, is_private: bool, lvl: Optional[str], presets: List[str]) -> Optional[dict]:
    """The row's chip: "Support 78%" or "No score"; nothing for a private call or without a level."""
    if not lvl or is_private:
        return None
    s = summary(item_analysis)
    if s is None:
        return None
    return {"preset": s["preset"], "known": s["preset"] in presets, "score": s["score"]}


def fetches(lvl: Optional[str], is_private: bool) -> bool:
    """The colleague's page asks for the analysis (a "Who viewed" line) only at scores or evidence, never for a
    private call; the page has an Analysis tab exactly then."""
    return bool(lvl) and lvl != "off" and not is_private


def quiet_miss(status: Any) -> bool:
    """Nothing to show and no error text: not served, the plan, an older server, the call is gone."""
    return status in QUIET


def shown(o: Any, lvl: Optional[str], is_private: bool, flags: List[str]) -> Optional[dict]:
    """TeamCallAnalysis.shown: the analysis as the lead's page shows it. `flags`: every hard-flag criterion key of the
    rules file, dropped whatever the answer holds."""
    if not fetches(lvl, is_private) or not isinstance(o, dict) or not is_key(o.get("preset")):
        return None
    text = lvl == "evidence" and o.get("detail") == "evidence"
    state = o.get("state") if o.get("state") in STATES else ""
    n = whole(o.get("score"))
    score = n if state == "scored" and n is not None and 0 <= n <= 100 else None
    rows, seen = [], set()
    for c in o.get("criteria") or []:
        if not isinstance(c, dict):
            continue
        key = c.get("criterion")
        if not is_key(key) or key in flags or key in seen:
            continue
        seen.add(key)
        lv = c.get("level")
        lv = lv if lv in (0, 1, 2, "na") and not isinstance(lv, bool) else None
        r = {"criterion": key, "level": lv, "code": c.get("code") if isinstance(c.get("code"), str) else ""}
        if text:
            r["explanation"] = c.get("explanation") if isinstance(c.get("explanation"), str) else ""
            ev = []
            for e in c.get("evidence") or []:
                if len(ev) >= MAX_EVIDENCE:
                    break
                if isinstance(e, dict) and isinstance(e.get("quote"), str) and e["quote"].strip():
                    ev.append({"quote": e["quote"], "t": e["t"] if is_time(e.get("t")) else ""})
            r["evidence"] = ev
            r["better"] = "" if lv in (2, "na") else (c.get("better") if isinstance(c.get("better"), str) else "")
        rows.append(r)
    return {"preset": o["preset"], "state": state, "score": score, "with_evidence": text,
            "scores_only": lvl == "evidence" and not text, "criteria": rows}


# ---------------------------------------------------------------- Average score by person (A18)

def averages(o: Any, lvl: Optional[str], presets: List[str]) -> Optional[dict]:
    """TeamAnalysisAverages.averages: one column per standard (the rules file's order), people in name order; None: no
    card. No rank, no "top" or "best", no mark of the highest or lowest person."""
    if not lvl or lvl == "off" or not isinstance(o, dict):
        return None
    b = o.get("analysis")
    if not isinstance(b, dict) or b.get("policy") not in ("scores", "evidence") or not isinstance(b.get("people"), list):
        return None

    def count(v):
        n = whole(v)
        return n if n is not None and n >= 0 else None
    rows, seen, used = [], set(), set()
    for p in b["people"]:
        if not isinstance(p, dict) or not isinstance(p.get("user_id"), str) or not p["user_id"] or p["user_id"] in seen:
            continue
        seen.add(p["user_id"])
        cells: Dict[str, dict] = {}
        for e in p.get("presets") or []:
            if not isinstance(e, dict) or not is_key(e.get("preset")) or e["preset"] in cells:
                continue
            scored, unscored = count(e.get("scored_calls")), count(e.get("unscored_calls"))
            if scored is None or unscored is None:
                continue
            avg = None
            if e.get("average") is not None:
                n = whole(e.get("average"))
                if n is None or not 0 <= n <= 100 or scored <= 0:
                    continue
                avg = n
            cells[e["preset"]] = {"average": avg, "scored": scored, "unscored": unscored}
            used.add(e["preset"])
        name = p.get("name").strip() if isinstance(p.get("name"), str) else ""
        rows.append({"id": p["user_id"], "name": name, "cells": cells})

    def at(k):
        return (presets.index(k) if k in presets else len(presets), k)
    rows.sort(key=lambda r: (1 if not r["name"] else 0, r["name"].lower(), r["id"]))
    return {"columns": [{"preset": k, "known": k in presets} for k in sorted(used, key=at)], "rows": rows}
