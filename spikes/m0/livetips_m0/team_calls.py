"""The Team tab for a lead (Windows parity E7): the Mac's LiveTipsCore/TeamCalls.swift and TeamTab.swift's requests
in the core. Who gets the tab, the periods, the request paths and the answers are pure here; `run` makes the requests
with the account's session (server_step). Nothing of the team's calls is stored on the PC (D47.9): every answer goes
to the window and is gone when it closes.

    python -m livetips_m0.team_calls --api <server> --app-version <v>     stdin {op, session, ...}, stdout one JSON

ops: orgs (GET /v1/me: the organizations whose team the person sees), people {org} (GET /v1/team/people),
calls {org, filter, cursor?} (GET /v1/calls scope=team, a page), overview {org, filter, level?} (GET /v1/team/overview),
search {org, q, filter} (GET /v1/team/search), call {org, id} (GET /v1/calls/{id}, read only), views (GET
/v1/me/call-views?days=90: who opened my calls), analysis {org, id, level, private} (C13: GET /v1/calls/{id}/analysis,
only at `scores` or `evidence` and never for a private call, so a served read is one "Who viewed" line).
C13: `orgs` gives each organization's `analysis_level` (call_analysis_team.level), a list item its `call_analysis`
summary (numbers only) and `overview` its Average score by person (`averages`) at the level the page passes.

`filter`: {period: days7|days30|days90|quarter|custom|exact, from?, to? (custom, ISO dates; exact, ISO instants: the
window's day, week or month with its own time zone), people? (several persons; none = everyone), person? (one), team?,
project?, type?, recorded_only?, series?, scope?: team|shared (calls of others opened to me)}. `calls` with `all: true`
loads every page of the period, at most MAX_PAGES (`capped` says there is more).

Access and comments (api-contract v1, only where GET /v1/me gives the organization `call_sharing: true`; livetips_m0.call_share):
sharing {org, id} (is it on for my own call, and its parts), comments {org, id}, comment_add, comment_edit,
comment_delete, access {org, id}, access_set {org, id, rev, team_level, people}, item_edit {org, id, kind, item, rev,
changes}, item_add {org, id, kind, client_id, text, assignee?, due_date?}. A server without them answers `off: true`,
never an error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from . import call_analysis_team as CAT
from . import call_share as SH
from . import lead_items as LI
from . import team_call_notes as TN
from . import server_step as SS
from . import shell_access

PERIODS = ("days7", "days30", "days90", "quarter", "custom", "exact")
OPS = ("orgs", "people", "calls", "overview", "search", "call", "views", "analysis") + SH.OPS + LI.OPS
MAX_PEOPLE = 50          # the server's limit of `owners` and `people` in one query
MAX_PAGES = 10           # 100 calls a page: a day, week or month shows at most 1000 calls and says so


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date(s: Any) -> Optional[_dt.datetime]:
    if not isinstance(s, str) or not s:
        return None
    try:
        t = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


# ---------------------------------------------------------------- who gets the tab (D47.1, D47.2)

def manages_someone(o: dict) -> bool:
    """Leads a team or is C-level in a team organization: may see other people's calls there."""
    return o.get("kind") == "team" and (o.get("c_level") is True or bool(o.get("leads_teams")))


def orgs(me: Any) -> List[dict]:
    """The organizations of GET /v1/me whose team the person sees."""
    return [o for o in tab_orgs(me) if o["lead"]]


def tab_orgs(me: Any) -> List[dict]:
    """The organizations that get the Team tab: whose team the person sees (`lead`), and any other team organization
    where calls can be opened to people (`sharing`): there the tab shows Shared with me only."""
    out = []
    my_id = SH.user_id(me)
    for g in (me.get("organizations") or []) if isinstance(me, dict) else []:
        if isinstance(g, dict) and isinstance(g.get("id"), str) and (manages_someone(g) or SH.sharing_on(g)):
            pol = g.get("policy") if isinstance(g.get("policy"), dict) else {}
            out.append({"id": g["id"].lower(), "name": g.get("name") or "",
                        "allow_local_only": pol.get("allow_local_only", True) is not False,
                        "analysis_level": CAT.level(g, True) if manages_someone(g) else None,
                        "lead": manages_someone(g), "sharing": SH.sharing_on(g), "me": my_id})
    return out


# ---------------------------------------------------------------- periods

def period_range(p: str, now: _dt.datetime, custom: Optional[Tuple[_dt.datetime, _dt.datetime]] = None) -> Tuple[_dt.datetime, _dt.datetime]:
    """From and to. Quarter: from the first day of this calendar quarter (local). Custom: whole days, at most 366
    days back from `to`, as the server allows."""
    if p == "days7":
        return now - _dt.timedelta(days=7), now
    if p == "days90":
        return now - _dt.timedelta(days=90), now
    if p == "quarter":
        loc = now.astimezone()
        m = (loc.month - 1) // 3 * 3 + 1
        return loc.replace(month=m, day=1, hour=0, minute=0, second=0, microsecond=0), now
    if p == "custom" and custom:
        a, b = sorted(custom)
        fr = a.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        to = b.astimezone().replace(hour=0, minute=0, second=0, microsecond=0) + _dt.timedelta(days=1)
        return max(fr, to - _dt.timedelta(days=366)), to
    if p == "exact" and custom:
        fr, to = sorted(custom)
        return max(fr, to - _dt.timedelta(days=366)), to
    return now - _dt.timedelta(days=30), now


def filter_of(f: Any, now: _dt.datetime) -> dict:
    f = f if isinstance(f, dict) else {}
    p = f.get("period") if f.get("period") in PERIODS else "days30"
    custom = None
    if p in ("custom", "exact"):
        a, b = _date(f.get("from")), _date(f.get("to"))
        custom = (a, b) if a and b else None
    fr, to = period_range(p, now, custom)
    s = lambda k: str(f.get(k) or "")  # noqa: E731
    ps = [x for x in f.get("people") or [] if isinstance(x, str) and x] if isinstance(f.get("people"), list) else []
    people_ = list(dict.fromkeys(ps or ([s("person")] if s("person") else [])))
    return {"from": fr, "to": to, "people": people_, "scope": "shared" if f.get("scope") == "shared" else "team", "team": s("team"), "project": s("project"), "type": s("type"),
            "recorded_only": f.get("recorded_only") is True, "series": s("series")}


# ---------------------------------------------------------------- requests

def query(items: List[Tuple[str, str]]) -> str:
    """One query string, every value percent-encoded (a search may hold &, + or #); empty values left out."""
    return "&".join(k + "=" + urllib.parse.quote(v, safe="-._~") for k, v in items if v)


def _base(org: str, f: dict) -> List[Tuple[str, str]]:
    return [("org_id", org), ("from", _iso(f["from"])), ("to", _iso(f["to"]))]


def _people(f: dict, one: str, many: str) -> List[Tuple[str, str]]:
    """One person goes in the old field, which every server knows; several in the new repeated one. More than the
    server takes in one query: nothing is sent and the answer is filtered here (`chosen`)."""
    ps = f.get("people") or []
    if len(ps) == 1:
        return [(one, ps[0])]
    return [(many, x) for x in ps] if len(ps) <= MAX_PEOPLE else []


def chosen(f: dict, uid: str) -> bool:
    """An older server ignores several people: the answer is filtered here too."""
    ps = f.get("people") or []
    return not ps or any(SH.same_id(uid, x) for x in ps)


def list_path(org: str, f: dict, cursor: Optional[str] = None, limit: int = 100) -> str:
    q = _base(org, f) + [("scope", f.get("scope") or "team"), ("limit", str(limit))] + _people(f, "owner", "owners")
    for k, name in (("team", "team"), ("project", "project"), ("type", "type")):
        if f.get(k):
            q.append((name, f[k]))
    if f.get("recorded_only"):
        q.append(("has_recording", "true"))
    if f.get("series"):
        q.append(("series", f["series"]))
    if cursor:
        q.append(("cursor", cursor))
    return "/v1/calls?" + query(q)


def people_path(org: str) -> str:
    return "/v1/team/people?" + query([("org_id", org)])


def overview_path(org: str, f: dict) -> str:
    return "/v1/team/overview?" + query(_base(org, f) + [("team", f["team"])] + _people(f, "person", "people"))


def search_path(org: str, q: str, f: dict) -> str:
    return "/v1/team/search?" + query(_base(org, f) + [("q", q.strip()), ("team", f["team"])] + _people(f, "person", "people"))


def searchable(q: str) -> bool:
    """The server's rule: 2 to 200 characters, 1 to 8 words."""
    t = (q or "").strip()
    return 2 <= len(t) <= 200 and 1 <= len(t.split()) <= 8


# ---------------------------------------------------------------- answers

def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int(v: Any) -> int:
    n = _num(v)
    return int(n) if n is not None else 0


def item(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("id"), str):
        return None
    return {"id": o["id"], "owner_id": o.get("owner_id") or "", "owner_name": o.get("owner_name") or "",
            "project_id": o.get("project_id") or "", "project_name": o.get("project_name") or "",
            "title": o.get("title") if isinstance(o.get("title"), str) else None,
            "start": o.get("started_at") if _date(o.get("started_at")) else None, "duration_s": _int(o.get("duration_s")),
            "call_type": o.get("call_type") or "", "is_private": o.get("is_private") is True,
            "has_summary": o.get("has_summary") is True, "has_sheet": o.get("has_sheet") is True,
            "has_recording": o.get("has_recording") is True, "has_transcript": o.get("has_transcript") is True,
            "series_key": o.get("series_key") or "", "sales_share": _num(o.get("sales_plan_share")),
            "comment_count": _int(o.get("comment_count")), "shared": o.get("shared") is True,
            "call_analysis": CAT.summary(o.get("call_analysis"))}


def page(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    return {"items": [i for i in map(item, o["items"]) if i], "next": o.get("next_cursor") if isinstance(o.get("next_cursor"), str) else None}


def title(i: dict, private_label: str, untitled: str) -> str:
    """Someone else's private call has no title (D47.3)."""
    if i.get("is_private") and not i.get("title"):
        return private_label
    return i.get("title") or untitled


def people(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("people"), list):
        return None
    ps = [{"id": p["user_id"], "name": p.get("name") or "", "email": p.get("email") or "",
           "team_ids": [t for t in p.get("team_ids") or [] if isinstance(t, str)]}
          for p in o["people"] if isinstance(p, dict) and isinstance(p.get("user_id"), str)]
    ts = [{"id": t["id"], "name": t.get("name") or "", "i_lead": t.get("i_lead") is True}
          for t in o.get("teams") or [] if isinstance(t, dict) and isinstance(t.get("id"), str)]
    return {"people": ps, "teams": ts, "whole_org": o.get("whole_org") is True}


NUMBER_KEYS = {"calls": "calls", "private_calls": "private_calls", "content_calls": "content_calls",
               "tips_shown": "tips_shown", "ask_now": "ask_now", "sheet_topics_hit": "topics_hit",
               "sheet_topics_total": "topics_total", "decisions": "decisions", "tasks_open": "tasks_open",
               "tasks_closed": "tasks_closed", "risks": "risks", "recorded_calls": "recorded"}


def numbers(o: dict) -> dict:
    """Counts of one person, the team or one week (no content, D47.6)."""
    n = {v: _int(o.get(k)) for k, v in NUMBER_KEYS.items()}
    n.update(hours=_num(o.get("hours")) or 0.0, sheet_share=_num(o.get("sheet_share")),
             useful_share=_num(o.get("useful_share")), talk_median=_num(o.get("talk_ratio_median")))
    n["topics_share"] = n["topics_hit"] / n["topics_total"] if n["topics_total"] > 0 else None
    return n


def overview(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("people"), list) or not isinstance(o.get("team"), dict):
        return None
    return {"people": [dict(id=p["user_id"], name=p.get("name") or "", n=numbers(p)) for p in o["people"]
                       if isinstance(p, dict) and isinstance(p.get("user_id"), str)],
            "team": numbers(o["team"]),
            "weeks": [dict(week=w["week"], n=numbers(w)) for w in o.get("weeks") or []
                      if isinstance(w, dict) and isinstance(w.get("week"), str)]}


def section(field: str) -> str:
    """The tab of the colleague's call page a search hit opens."""
    return field if field in ("decisions", "tasks", "risks") else "summary"


def search(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    hits = []
    for h in o["items"]:
        c = item(h.get("call")) if isinstance(h, dict) else None
        if c:
            f = h.get("field") or ""
            hits.append({"call": c, "field": f, "section": section(f), "snippet": h.get("snippet") or ""})
    return {"hits": hits, "truncated": o.get("truncated") is True}


def view_reason_key(reason: str) -> Optional[str]:
    return {"prep": "views.reason.prep", "manager": "views.reason.lead"}.get(reason)


def views(o: Any) -> Optional[list]:
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    out = []
    for v in o["items"]:
        if not isinstance(v, dict):
            continue
        name, mail = v.get("viewer_name") or "", v.get("viewer_email") or ""
        r = v.get("reason") or ""
        out.append({"call_id": v.get("call_id") or "", "title": v.get("title") or "", "viewer": name or mail,
                    "at": v.get("at") if _date(v.get("at")) else None, "reason": r, "reason_key": view_reason_key(r)})
    return out


def drive_url(s: Any) -> Optional[str]:
    """Only Drive links open (the server takes no other host)."""
    if not isinstance(s, str):
        return None
    u = urllib.parse.urlparse(s)
    return s if u.scheme == "https" and (u.hostname or "").lower() in ("drive.google.com", "docs.google.com") else None


def detail(o: Any) -> Optional[dict]:
    """A colleague's call, read only (D47.8) unless `access` gives more."""
    if not isinstance(o, dict) or not isinstance(o.get("id"), str):
        return None

    def lines(k: str) -> list:
        return [SH.line(x, f"{k}-{i}") for i, x in enumerate(o.get(k) or []) if isinstance(x, dict)]
    assets = [a for a in o.get("assets") or [] if isinstance(a, dict)]
    rec = next((a for a in assets if a.get("kind") in ("video", "audio")), {})
    tr = next((a for a in assets if a.get("kind") == "transcript_md"), {})
    an = None
    a = o.get("analysis")
    if isinstance(a, dict):
        useful, nope = _int(a.get("tips_rated_useful")), _int(a.get("tips_not_useful"))
        an = {"tips_shown": _int(a.get("tips_shown")), "useful_share": useful / (useful + nope) if useful + nope else None,
              "ask_now": _int(a.get("ask_now_count")), "talk_median": _num(a.get("talk_ratio_me")),
              "topics_hit": _int(a.get("sheet_topics_hit")), "topics_total": _int(a.get("sheet_topics_total"))}
    summ = o.get("summary") if isinstance(o.get("summary"), dict) else {}
    sheet = o.get("sheet").get("sheet") if isinstance(o.get("sheet"), dict) else None
    return {"id": o["id"], "title": o.get("title") if isinstance(o.get("title"), str) else None,
            "is_private": o.get("is_private") is True, "start": o.get("started_at") if _date(o.get("started_at")) else None,
            "duration_s": _int(o.get("duration_s")), "call_type": o.get("call_type") or "",
            "summary": summ.get("body_md") or "", "decisions": lines("decisions"),
            "tasks": lines("tasks"), "risks": lines("risks"),
            "owner_id": o.get("owner_id") or "", "access": SH.my_access(o.get("access")), "comment_count": _int(o.get("comment_count")),
            "participants": [{"name": p.get("display_name") or "", "seconds": _int(p.get("speaker_seconds")),
                              "internal": p.get("is_internal") is True} for p in o.get("participants") or [] if isinstance(p, dict)],
            "analysis": an, "sheet": sheet if isinstance(sheet, dict) else None,
            "recording": drive_url(rec.get("web_view_link")), "transcript": drive_url(tr.get("web_view_link"))}


def detail_with_page(raw: Any, owner: str = "") -> Optional[dict]:
    """The call and, with it, the lead's page of it in blocks (PB-329): the window needs no second request."""
    d = detail(raw)
    return None if d is None else dict(d, page=TN.page(d, owner))


def all_pages(api, org: str, f: dict) -> Optional[dict]:
    """Every page of the period, at most MAX_PAGES; `capped` when the server has more. None: not understood."""
    items: List[dict] = []
    seen, cur = set(), None
    for _ in range(MAX_PAGES):
        pg = page(SS.get_json(api, list_path(org, f, cur)))
        if pg is None:
            return None
        items += [i for i in pg["items"] if not (i["id"] in seen or seen.add(i["id"]))]
        cur = pg["next"]
        if not cur:
            break
    return {"items": items, "next": None, "capped": bool(cur)}


def week(d: _dt.datetime) -> str:
    y, w, _ = d.astimezone(_dt.timezone.utc).isocalendar()
    return f"{y:04d}-W{w:02d}"


def sales_trend(items: List[dict]) -> List[dict]:
    """Per rep: plan vs fact over the loaded sales calls (the mean share) and the mean by week, oldest first."""
    by: Dict[str, List[dict]] = {}
    for i in items:
        if i.get("sales_share") is not None:
            by.setdefault(i["owner_id"], []).append(i)

    def mean(lst: List[dict]) -> float:
        return round(sum(x["sales_share"] for x in lst) / max(1, len(lst)), 2)
    out = []
    for oid, lst in by.items():
        wk: Dict[str, List[dict]] = {}
        for x in lst:
            t = _date(x.get("start"))
            if t:
                wk.setdefault(week(t), []).append(x)
        out.append({"owner_id": oid, "name": lst[0].get("owner_name") or "", "calls": len(lst), "share": mean(lst),
                    "weeks": [{"week": k, "share": mean(wk[k])} for k in sorted(wk)]})
    return sorted(out, key=lambda r: (r["name"].lower(), r["owner_id"]))


# ---------------------------------------------------------------- the analysis standards (C13)

def _rules() -> dict:
    from . import call_analysis_run as J
    try:
        return J.presets()
    except Exception:  # noqa: BLE001  (no rules read: the columns keep the server's keys)
        return {}


def preset_keys() -> List[str]:
    return [p["key"] for p in _rules().get("presets") or [] if isinstance(p, dict) and p.get("key")]


def criterion_names(preset: str, lang: str) -> Dict[str, str]:
    """The criteria's names of a standard in the interface language, a Sales method's too (CallAnalysisSection.name)."""
    from . import call_analysis as CA
    from . import call_analysis_run as J
    p = next((x for x in _rules().get("presets") or [] if isinstance(x, dict) and x.get("key") == preset), None) or {}
    names = {c["key"]: CA._text(c, "name", lang) for c in p.get("criteria") or [] if isinstance(c, dict) and c.get("key")}
    if p.get("method_criteria"):
        for m in J._methods(lang):
            for c in m.get("criteria") or []:
                names[CA.METHOD_PREFIX + m["key"] + "." + c["key"]] = c.get("name", "")
    return names


def flag_keys() -> List[str]:
    """Every hard-flag criterion of the rules file: never shown to a lead (section 8)."""
    return [c["key"] for p in _rules().get("presets") or [] for c in p.get("criteria") or [] if c.get("kind") == "flag"]


# ---------------------------------------------------------------- the steps

def step(api, req: dict, now: Optional[_dt.datetime] = None) -> dict:
    op = req.get("op")
    now = now or _dt.datetime.now(_dt.timezone.utc)
    org = str(req.get("org") or "").lower()
    if op == "orgs":
        return {"ok": True, "orgs": tab_orgs(SS.get_json(api, "/v1/me"))}
    if op == "views":
        v = views(SS.get_json(api, "/v1/me/call-views?days=90"))
        return {"ok": v is not None, "views": v or []}
    if not org:
        return {"ok": False, "error": "no organization"}
    f = filter_of(req.get("filter"), now)
    if op == "people":
        p = people(SS.get_json(api, people_path(org)))
        return {"ok": p is not None, **(p or {})}
    if op == "calls":
        cur = req.get("cursor") if isinstance(req.get("cursor"), str) else None
        try:
            pg = all_pages(api, org, f) if req.get("all") is True else page(SS.get_json(api, list_path(org, f, cur)))
        except SS.StepError as e:
            if f["scope"] == "shared" and (e.code == 422 or SH.missing(e.code)):   # an older server has no such scope
                return {"ok": True, "off": True, "items": [], "next": None}
            raise
        if pg is None:
            return {"ok": False, "error": "the server's answer was not understood"}
        pg["items"] = [i for i in pg["items"] if chosen(f, i["owner_id"])]
        return {"ok": True, **pg, "sales": sales_trend(pg["items"]), "from": _iso(f["from"]), "to": _iso(f["to"])}
    if op == "overview":
        raw = SS.get_json(api, overview_path(org, f))
        o = overview(raw)
        lvl = req.get("level") if req.get("level") in ("scores", "evidence") else None
        avg = CAT.averages(raw, lvl, preset_keys())
        if o and any(not chosen(f, p["id"]) for p in o["people"]):      # an older server counted everyone
            o.update(people=[p for p in o["people"] if chosen(f, p["id"])], team=None, weeks=[])
            if avg:
                avg = dict(avg, rows=[x for x in avg["rows"] if chosen(f, x["id"])])
        return {"ok": o is not None, **(o or {}), "averages": avg}
    if op == "analysis":
        cid = str(req.get("id") or "")
        if not cid or "/" in cid or "?" in cid:
            return {"ok": False, "error": "no call"}
        lvl = req.get("level") if req.get("level") in ("scores", "evidence") else None
        private = req.get("private") is True
        if not CAT.fetches(lvl, private):
            return {"ok": True, "analysis": None}
        try:
            raw = SS.get_json(api, "/v1/calls/" + urllib.parse.quote(cid, safe="") + "/analysis?" + query([("org_id", org)]))
        except SS.StepError as e:
            if CAT.quiet_miss(e.code):
                return {"ok": True, "analysis": None}
            raise
        shown = CAT.shown(raw, lvl, private, flag_keys())
        if shown:
            names = criterion_names(shown["preset"], "uk" if req.get("lang") == "uk" else "en")
            for r in shown["criteria"]:
                r["name"] = names.get(r["criterion"], r["criterion"])
        return {"ok": True, "analysis": shown}
    if op == "search":
        q = str(req.get("q") or "")
        if not searchable(q):
            return {"ok": False, "error": "search", "key": "team.search.rule"}
        s = search(SS.get_json(api, search_path(org, q, f)))
        if s:
            s["hits"] = [h for h in s["hits"] if chosen(f, h["call"]["owner_id"])]
        return {"ok": s is not None, **(s or {})}
    if op == "call":
        cid = str(req.get("id") or "")
        if not cid or "/" in cid or "?" in cid:
            return {"ok": False, "error": "no call"}
        d = detail_with_page(SS.get_json(api, "/v1/calls/" + urllib.parse.quote(cid, safe="") + "?" + query([("org_id", org)])),
                             str(req.get("owner") or ""))
        return {"ok": d is not None, "call": d}
    if op in SH.OPS:
        return SH.step(api, req, org, detail)
    if op in LI.OPS:
        return LI.step(api, req, org)
    return {"ok": False, "error": f"unknown op {op!r}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.team_calls")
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
