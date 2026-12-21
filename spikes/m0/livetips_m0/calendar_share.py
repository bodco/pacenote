"""Calendars shared from this PC (Windows parity G5): the Mac's LiveTipsCore/TeamCalendar.swift and
LiveTips/TeamCalendarSync.swift in the core. A person ticks, calendar by calendar, what their team lead sees; a ticked
calendar shares all its events (title, start, end, the number of other people and a Meet, Zoom or Teams link, nothing
else), an unticked one nothing. The lead sees the shared events and the team's recent calls on Home, in memory only.

    python -m livetips_m0.calendar_share --api <server> --app-version <v>     stdin {op, session, ...}, stdout one JSON

ops: settings {calendars, check_lead?} (the switch, the ticks and the Home line of this account; a request only with
check_lead: is there a team lead who sees my calls), set {on?, ticked?,
notice?}, sync {events} (the 5-minute sync: PUT /v1/calendar/shared only when the set changed, after 6 hours, or to
empty it; no request at all while nothing is shared and the server holds nothing from here), signout (the empty set for
the organization the server holds events for), home (the lead's Home: GET /v1/team/calendar and the team's calls of
the last 14 days).

`events` are the rows of `gcal events` (account, calendar, title, start, end, link, people): the calendar key of a row
is `g:<account>|<calendar id>`, the Mac's TeamCalendar.googleKey. The state (switch, ticks, the record of what the
server holds and the holds after a refusal) is `<LT_SUPPORT_DIR>/state/calendar-share.json`, per Pacenote account.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import server_step as SS
from . import team_calls as TC

OPS = ("settings", "set", "sync", "signout", "home")
SHARE_PATH = "/v1/calendar/shared"
FIELDS = ("title", "start", "end", "attendees", "link")
CALL_HOSTS = ("meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com")
PAST, AHEAD = 3 * 3600, 36 * 3600
SAME_AGAIN = 6 * 3600


# ---------------------------------------------------------------- the state file

def state_path() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".") / "state" / "calendar-share.json"


def load(p: Optional[Path] = None) -> dict:
    try:
        d = json.loads((p or state_path()).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(st: dict, p: Optional[Path] = None) -> None:
    p = p or state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(st, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


def owner(email: Any) -> str:
    return email.strip().lower() if isinstance(email, str) else ""


def _part(st: dict, part: str) -> dict:
    d = st.get(part)
    if not isinstance(d, dict):
        d = st[part] = {}
    return d


# ---------------------------------------------------------------- the setting (per Pacenote account)

def enabled(st: dict, me: str) -> bool:
    """The team switch: on when never set; off when signed out (no email)."""
    m = owner(me)
    if not m:
        return False
    v = _part(st, "team").get("enabled", {}).get(m) if isinstance(_part(st, "team").get("enabled"), dict) else None
    return True if v is None else v is True


def ticked(st: dict, me: str) -> List[str]:
    """The calendars `me` ticked; none for another account or signed out. A calendar that shows up later starts off."""
    m = owner(me)
    t = _part(st, "team").get("calendars")
    v = t.get(m) if m and isinstance(t, dict) else None
    return sorted(x for x in v if isinstance(x, str)) if isinstance(v, list) else []


def notice_seen(st: dict, me: str) -> bool:
    m = owner(me)
    return bool(m) and owner(_part(st, "team").get("notice")) == m


def set_team(st: dict, me: str, on: Optional[bool] = None, ticks: Optional[List[str]] = None, notice: bool = False) -> dict:
    """The stored value after `me` changed the switch, the ticks or answered the Home line; other accounts stay."""
    m = owner(me)
    if not m:
        return st
    t = _part(st, "team")
    if on is not None:
        e = t.get("enabled") if isinstance(t.get("enabled"), dict) else {}
        if on:
            e.pop(m, None)
        else:
            e[m] = False
        t["enabled"] = e
    if ticks is not None:
        c = t.get("calendars") if isinstance(t.get("calendars"), dict) else {}
        keys = sorted({k for k in ticks if isinstance(k, str) and 0 < len(k) <= 600})
        if keys:
            c[m] = keys
        else:
            c.pop(m, None)
        t["calendars"] = c
    if notice:
        t["notice"] = m
    return st


def google_key(account: str, calendar: str) -> str:
    return "g:" + (account or "") + "|" + (calendar or "")


# ---------------------------------------------------------------- which events go, and what leaves the PC

def _date(s: Any) -> Optional[_dt.datetime]:
    return TC._date(s)


def iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def call_url(s: Any) -> Optional[urllib.parse.SplitResult]:
    """Only https call links of Meet, Zoom or Teams."""
    if not isinstance(s, str):
        return None
    try:
        u = urllib.parse.urlsplit(s.strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme != "https" or not host:
        return None
    return u if any(host == h or host.endswith("." + h) for h in CALL_HOSTS) else None


def sent_link(s: Any) -> Optional[str]:
    """The call link as it leaves the PC: https, the host and the path only (no query, fragment, user name or port: a
    Zoom pwd=, a Google authuser= email, a Teams context with tenant ids never go). None for any other link."""
    u = call_url(s)
    return "https://" + (u.hostname or "").lower() + (u.path or "") if u else None


def source(row: dict) -> Optional[dict]:
    """One `gcal events` row as the rules need it: title, start, end, the other people, the link, its calendar keys."""
    if not isinstance(row, dict):
        return None
    s, e = _date(row.get("start")), _date(row.get("end"))
    if not s or not e:
        return None
    keys = row.get("calendars") if isinstance(row.get("calendars"), list) else [google_key(row.get("account", ""), row.get("calendar", ""))]
    people = row.get("people") if isinstance(row.get("people"), list) else []
    att = row.get("attendees") if isinstance(row.get("attendees"), int) else len(people)
    return {"title": (row.get("title") or "").strip(), "start": s, "end": e, "attendees": max(0, att),
            "link": row.get("link"), "calendars": [k for k in keys if isinstance(k, str)], "hidden": row.get("hidden") is True,
            "uid": row.get("uid") or row.get("id") or ""}


def shares(e: dict, ticks: List[str]) -> bool:
    return not e["hidden"] and any(k in ticks for k in e["calendars"])


def select(rows: List[dict], on: bool, ticks: List[str]) -> List[dict]:
    return [e for e in rows if shares(e, ticks)] if on else []


def event(e: dict) -> dict:
    return {"title": e["title"], "start": iso(e["start"]), "end": iso(e["end"]), "attendees": max(0, e["attendees"]),
            "link": sent_link(e.get("link"))}


def dumps(o: Any) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def body(rows: List[dict], org: str) -> dict:
    evs = [event(e) for e in sorted(rows, key=lambda e: (e["start"], e["title"]))]
    return {"org_id": org, "events": evs}


def hash_of(b: Any) -> str:
    return hashlib.sha256(b if isinstance(b, bytes) else dumps(b)).digest()[:12].hex()


# ---------------------------------------------------------------- the lead's organization, refusals and holds

def lead_org(me: Any) -> Optional[str]:
    """The one team organization where someone sees my calls (a team lead or C-level); none or several: None."""
    out = []
    for g in (me.get("organizations") or []) if isinstance(me, dict) else []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or g.get("kind") != "team":
            continue
        vis = [v for v in (g.get("visible_to") or []) if v in ("team_lead", "c_level")] if isinstance(g.get("visible_to"), list) else []
        if not vis and g.get("visible_to_manager") is True:
            vis = ["team_lead"]
        if vis:
            out.append(g["id"].lower())
    return out[0] if len(out) == 1 else None


def not_there_yet(status: int) -> bool:
    return status in (404, 405, 501)


def two_factor_hold(b: Any) -> bool:
    if not isinstance(b, dict):
        return False
    t = b.get("type") or b.get("code") or ""
    return isinstance(t, str) and t.split("/")[-1] == "two_factor_enrollment_required"


def hold_after(status: int, b: Any, account: str, h: str, now: float) -> Optional[dict]:
    """A server without the endpoint holds every sync of this account for 6 hours; another refusal for good (4xx other
    than 401, 408, 429) holds that same body for an hour. A 403 asking for two-factor setup holds nothing."""
    if status == 403 and two_factor_hold(b):
        return None
    if not_there_yet(status):
        return {"account": owner(account), "hash": None, "until": now + 6 * 3600}
    if 400 <= status < 500 and status not in (401, 408, 429):
        return {"account": owner(account), "hash": h, "until": now + 3600}
    return None


def held(hd: Any, account: str, h: str, now: float) -> bool:
    if not isinstance(hd, dict) or not hd.get("account") or hd.get("account") != owner(account):
        return False
    if not isinstance(hd.get("until"), (int, float)) or now >= hd["until"]:
        return False
    return hd.get("hash") is None or hd.get("hash") == h


def cleared(status: int, b: Any = None) -> bool:
    """An old organization's set is gone on success, and when it is refused for good (the person left it)."""
    if status == 403 and two_factor_hold(b):
        return False
    return 200 <= status < 300 or (400 <= status < 500 and status not in (401, 408, 429))


def plan(rows: int, h: str, org: Optional[str], last: Optional[dict], now: float) -> dict:
    """The one decision of every sync: none, clear an organization that is no longer the one, or send the set."""
    if last and last.get("org") != org:
        return {"do": "clear", "org": last.get("org")}
    if not org:
        return {"do": "none"}
    if rows == 0:
        return {"do": "none"} if last is None else {"do": "send", "org": org, "empty": True}
    if last and last.get("hash") == h and now - float(last.get("at") or 0) < SAME_AGAIN:
        return {"do": "none"}
    return {"do": "send", "org": org, "empty": False}


def sent_of(st: dict, me: str) -> Optional[dict]:
    v = (_part(st, "team").get("sent") or {}).get(owner(me)) if isinstance(_part(st, "team").get("sent"), dict) else None
    return v if isinstance(v, dict) and v.get("hash") and v.get("org") else None


def set_sent(st: dict, me: str, v: Optional[dict]) -> None:
    t = _part(st, "team")
    s = t.get("sent") if isinstance(t.get("sent"), dict) else {}
    if v:
        s[owner(me)] = v
    else:
        s.pop(owner(me), None)
    t["sent"] = s


# ---------------------------------------------------------------- the requests

def _put(api, b: dict):
    code, d = api.call("PUT", SHARE_PATH, dumps(b))
    return code, SS.obj(d)


def sync(api, st: dict, me: str, rows_in: List[dict], now: float, signing_out: bool = False) -> dict:
    """One sync pass. Writes the state it changed into `st`; answers what it did."""
    on = enabled(st, me) and not signing_out
    rows = select([e for e in map(source, rows_in or []) if e], on, ticked(st, me))
    last = sent_of(st, me)
    if not rows and last is None:
        return {"ok": True, "did": "none"}                     # nothing shared, the server holds nothing: no request
    me_obj = SS.get_json(api, "/v1/me")
    org = lead_org(me_obj)
    did = []
    for _ in range(2):                                         # a clear of the old organization, then the new one
        b = body(rows, org or "")
        h = hash_of(b)
        p = plan(len(rows), h, org, last, now)
        if p["do"] == "none":
            break
        put = body([], p["org"]) if p["do"] == "clear" or p.get("empty") else b
        ph = hash_of(put)
        team = _part(st, "team")
        if held(team.get("hold"), me, ph, now):
            did.append("held")
            break
        code, ans = _put(api, put)
        if p["do"] == "clear":
            if not cleared(code, ans):
                did.append(f"clear {code}")
                break
            set_sent(st, me, None)
            last = None
            did.append("cleared")
            continue
        if 200 <= code < 300:
            team.pop("hold", None)
            set_sent(st, me, None if p.get("empty") else {"hash": h, "at": now, "org": p["org"]})
            did.append("emptied" if p.get("empty") else "sent")
        else:
            team["hold"] = hold_after(code, ans, me, ph, now)
            did.append(f"server {code}")
        break
    return {"ok": True, "did": ",".join(did) or "none"}


def shared(o: Any, org: str) -> Optional[List[dict]]:
    if not isinstance(o, dict) or not isinstance(o.get("items"), list):
        return None
    out = []
    for x in o["items"]:
        if not isinstance(x, dict):
            continue
        s, e = _date(x.get("start")), _date(x.get("end"))
        if not s or not e:
            continue
        u = call_url(x.get("link"))
        out.append({"org_id": org, "owner_id": x.get("owner_id") or "", "owner_name": x.get("owner_name") or "",
                    "title": x.get("title") or "", "start": iso(s), "end": iso(e),
                    "attendees": x.get("attendees") if isinstance(x.get("attendees"), int) else 0,
                    "link": urllib.parse.urlunsplit(u) if u else None})
    return out


def is_mine(owner_id: str, my_id: str) -> bool:
    return bool(my_id) and owner_id.lower() == my_id.lower()


def team_shared(rows: List[dict], my_id: str, now: _dt.datetime) -> List[dict]:
    """The team's shared events without the lead's own, the ones still under way, by start."""
    return sorted((r for r in rows if not is_mine(r["owner_id"], my_id) and _date(r["end"]) > now), key=lambda r: r["start"])


def team_path(org: str, fr: _dt.datetime, to: _dt.datetime) -> str:
    return "/v1/team/calendar?" + TC.query([("org_id", org), ("from", iso(fr)), ("to", iso(to))])


def home(api, now: _dt.datetime) -> dict:
    me = SS.get_json(api, "/v1/me")
    orgs = TC.orgs(me)
    my_id = ((me.get("user") or {}).get("id") or "") if isinstance(me, dict) and isinstance(me.get("user"), dict) else ""
    calls, rows = [], []
    calls_failed = cal_failed = False
    for o in orgs:
        f = {"from": now - _dt.timedelta(days=14), "to": now}
        c, d = api.call("GET", TC.list_path(o["id"], f, limit=10))
        p = TC.page(SS.obj(d)) if c == 200 else None
        if p is not None:
            calls += [dict(i, org_id=o["id"]) for i in p["items"] if not is_mine(i["owner_id"], my_id)]
        else:
            calls_failed = True
        c, d = api.call("GET", team_path(o["id"], now - _dt.timedelta(seconds=PAST), now + _dt.timedelta(seconds=AHEAD)))
        s = shared(SS.obj(d), o["id"]) if c == 200 else None
        if s is not None:
            rows += s
        elif not not_there_yet(c):
            cal_failed = True
    return {"ok": True, "lead": bool(orgs), "calls": calls, "shared": team_shared(rows, my_id, now),
            "calls_failed": calls_failed, "failed": cal_failed}


def settings_view(st: dict, me: str, calendars: Any) -> dict:
    cals = []
    for c in calendars if isinstance(calendars, list) else []:
        if isinstance(c, dict) and isinstance(c.get("account"), str) and isinstance(c.get("id"), str):
            k = google_key(c["account"], c["id"])
            cals.append({"key": k, "account": c["account"], "name": c.get("name") or c["id"], "team": k in ticked(st, me)})
    return {"ok": True, "email": owner(me), "team": {"on": enabled(st, me), "ticked": ticked(st, me), "notice_seen": notice_seen(st, me)},
            "calendars": cals}


def step(api, req: dict, now: Optional[_dt.datetime] = None, path: Optional[Path] = None) -> dict:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    me = owner((req.get("session") or {}).get("email"))
    op = req.get("op")
    if op == "home":
        return home(api, now)
    st = load(path)
    if op == "settings":
        out = settings_view(st, me, req.get("calendars"))
        if req.get("check_lead") is True:                     # the Home line: only for someone a lead sees (GET /v1/me)
            out["lead_org"] = lead_org(SS.get_json(api, "/v1/me")) is not None
        return out
    if op == "set":
        on = req.get("on") if isinstance(req.get("on"), bool) else None
        ticks = req.get("ticked") if isinstance(req.get("ticked"), list) else None
        set_team(st, me, on, ticks, req.get("notice") is True)
        save(st, path)
        return settings_view(st, me, req.get("calendars"))
    out = sync(api, st, me, req.get("events") or [], now.timestamp(), signing_out=op == "signout")
    save(st, path)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.calendar_share")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.read() or "{}")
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
