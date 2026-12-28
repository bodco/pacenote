"""Calendars shared from this PC (Windows parity G5 and H20): the Mac's LiveTipsCore/TeamCalendar.swift and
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

H20 (PB-29 P1, the Mac's LiveTipsCore/PhoneCalendar.swift and LiveTips/PhoneCalendarSync.swift): the same sync also
uploads, owner only, the events of the calendars ticked under Show on my phone (off until turned on) to PUT
/v1/me/events (the whole set, with an opaque event key and the project id of a project that syncs and is not private by
default), and for an upcoming event with a prepared Meeting Sheet in that project, that sheet (as the call sync sends
it, PUT /v1/me/events/<key>/sheet); a sheet the person took back is deleted there (DELETE). Windows has one current
project (`project` in the request, from projects.json); SX3 modes are not on Windows yet, so every project acts as M1.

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

from . import call_sync as CSY
from . import server_step as SS
from . import shell_access
from . import team_calls as TC

OPS = ("settings", "set", "sync", "signout", "home")
SHARE_PATH = "/v1/calendar/shared"
FIELDS = ("title", "start", "end", "attendees", "link")
CALL_HOSTS = ("meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com")
PAST, AHEAD = 3 * 3600, 36 * 3600            # the team calendar (Home, the lead's view), as the Mac's CalendarService
# PB-453 (PB-384 on the Mac, PhoneCalendar.aheadWindow and maxEvents): the phone calendar reads 7 days ahead, so a call can
# be asked for on the phone with this PC off; the server refuses a set of more than 300 events, so the nearest 300 go
PHONE_AHEAD = 7 * 86400
PHONE_MAX = 300
READ_AHEAD_H = PHONE_AHEAD // 3600           # the calendar read the shell makes for this module (gcal events ahead_h)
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


def cal_key(account: str, calendar: str, provider: Any = None) -> str:
    """A calendar's key: Google's `g:` (the Mac's TeamCalendar.googleKey), `m:` for an Outlook calendar (PB-456), so
    one address with a Google and a Microsoft account keeps two calendars apart."""
    if provider == "microsoft":
        return "m:" + (account or "") + "|" + (calendar or "")
    return google_key(account, calendar)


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
    keys = row.get("calendars") if isinstance(row.get("calendars"), list) else [cal_key(row.get("account", ""), row.get("calendar", ""), row.get("provider"))]
    people = row.get("people") if isinstance(row.get("people"), list) else []
    att = row.get("attendees") if isinstance(row.get("attendees"), int) else len(people)
    return {"title": (row.get("title") or "").strip(), "start": s, "end": e, "attendees": max(0, att),
            "link": row.get("link"), "calendars": [k for k in keys if isinstance(k, str)], "hidden": row.get("hidden") is True,
            "uid": row.get("uid") or row.get("id") or ""}


def shares(e: dict, ticks: List[str]) -> bool:
    return not e["hidden"] and any(k in ticks for k in e["calendars"])


def team_window(e: dict, now: _dt.datetime) -> bool:
    """The calendar read already starts 3 hours back; the team's set ends 36 hours ahead (the phone's read goes 7 days)."""
    return e["start"] <= now + _dt.timedelta(seconds=AHEAD)


def select(rows: List[dict], on: bool, ticks: List[str], now: Optional[_dt.datetime] = None) -> List[dict]:
    """The team's set. PB-453: the shell reads 7 days for the phone; the lead still sees 36 hours (`now` given)."""
    return [e for e in rows if shares(e, ticks) and (now is None or team_window(e, now))] if on else []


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
    at = _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
    rows = select([e for e in map(source, rows_in or []) if e], on, ticked(st, me), at)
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
            "calls_failed": calls_failed, "failed": cal_failed, "me": my_id,
            "sharing": [o["id"] for o in orgs if o["sharing"]]}       # where a call's page has comments and access


def settings_view(st: dict, me: str, calendars: Any) -> dict:
    cals = []
    for c in calendars if isinstance(calendars, list) else []:
        if isinstance(c, dict) and isinstance(c.get("account"), str) and isinstance(c.get("id"), str):
            k = cal_key(c["account"], c["id"], c.get("provider"))
            cals.append({"key": k, "account": c["account"], "name": c.get("name") or c["id"], "team": k in ticked(st, me),
                         "phone": k in phone_ticked(st, me)})
    return {"ok": True, "email": owner(me), "team": {"on": enabled(st, me), "ticked": ticked(st, me), "notice_seen": notice_seen(st, me)},
            "phone": {"on": phone_enabled(st, me), "ticked": phone_ticked(st, me)}, "calendars": cals}


# ---------------------------------------------------------------- H20: the phone calendar (owner only)

EVENTS_PATH = "/v1/me/events"   # PB-384: the server's upload route (bearer); /v1/m/... is the phone's own reading side
# PB-384: the names of the server's EventIn (PUT /v1/me/events refuses any other field), not the team calendar's
PHONE_FIELDS = ("event_key", "title", "starts_at", "ends_at", "attendee_count", "link", "project_id")


def sheet_path(key: str) -> str:
    return EVENTS_PATH + "/" + key + "/sheet"


def phone_enabled(st: dict, me: str) -> bool:
    """Off until the person turns it on (per account)."""
    m = owner(me)
    e = _part(st, "phone").get("enabled")
    return bool(m) and isinstance(e, dict) and e.get(m) is True


def phone_ticked(st: dict, me: str) -> List[str]:
    m = owner(me)
    t = _part(st, "phone").get("calendars")
    v = t.get(m) if m and isinstance(t, dict) else None
    return sorted(x for x in v if isinstance(x, str)) if isinstance(v, list) else []


def set_phone(st: dict, me: str, on: Optional[bool] = None, ticks: Optional[List[str]] = None) -> dict:
    m = owner(me)
    if not m:
        return st
    ph = _part(st, "phone")
    if on is not None:
        e = ph.get("enabled") if isinstance(ph.get("enabled"), dict) else {}
        if on:
            e[m] = True
        else:
            e.pop(m, None)
        ph["enabled"] = e
    if ticks is not None:
        c = ph.get("calendars") if isinstance(ph.get("calendars"), dict) else {}
        keys = sorted({k for k in ticks if isinstance(k, str) and 0 < len(k) <= 600})
        if keys:
            c[m] = keys
        else:
            c.pop(m, None)
        ph["calendars"] = c
    return st


def phone_state(st: dict, me: str) -> dict:
    a = _part(st, "phone").get("accounts")
    if not isinstance(a, dict):
        a = _part(st, "phone")["accounts"] = {}
    v = a.get(owner(me))
    if not isinstance(v, dict):
        v = a[owner(me)] = {}
    v.setdefault("sheets", {})
    return v


def event_key(user_id: str, source_key: str, start: _dt.datetime) -> str:
    """Opaque and stable: the same occurrence keeps it on every PC and Mac of the account; it says nothing about the
    event. PB-384: the whole SHA-256, 64 lowercase hex characters, the only form the server takes (`^[0-9a-f]{64}$`)."""
    s = "pn-event|" + user_id + "|" + source_key + "|" + iso(start)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def in_window(e: dict, now: _dt.datetime) -> bool:
    return now - _dt.timedelta(seconds=PAST) <= e["start"] <= now + _dt.timedelta(seconds=PHONE_AHEAD)


def phone_select(rows: List[dict], on: bool, ticks: List[str], now: _dt.datetime) -> List[dict]:
    """From 3 hours ago to 7 days ahead, at most PHONE_MAX, the nearest first (by start, ties by the source key and the
    title, so the same rows always give the same set, PhoneCalendar.select); the order of the rest is kept."""
    if not on:
        return []
    inside = [e for e in rows if shares(e, ticks) and in_window(e, now)]
    if len(inside) <= PHONE_MAX:
        return inside
    keep = set(sorted(range(len(inside)), key=lambda i: (inside[i]["start"], inside[i]["uid"], inside[i]["title"], i))[:PHONE_MAX])
    return [e for i, e in enumerate(inside) if i in keep]


def phone_event(e: dict, user_id: str) -> dict:
    t = event(e)
    o = {"event_key": event_key(user_id, e["uid"], e["start"]), "title": t["title"], "starts_at": t["start"],
         "ends_at": t["end"], "attendee_count": t["attendees"], "link": t["link"]}
    if e.get("project_id"):
        o["project_id"] = e["project_id"]
    return o


def phone_body(rows: List[dict], user_id: str) -> dict:
    evs = sorted(rows, key=lambda e: (e["start"], e["title"], event_key(user_id, e["uid"], e["start"])))
    out, seen = [], set()
    for e in evs:   # PB-384: one event per event_key (the server refuses the set otherwise); one event in two calendars
        o = phone_event(e, user_id)
        if o["event_key"] not in seen:
            seen.add(o["event_key"])
            out.append(o)
    return {"events": out}


def project_goes(syncs: bool, private_by_default: bool) -> bool:
    """Decision 7a: an event's project (and its sheet) goes only for a project that syncs and is not private by default."""
    return syncs and not private_by_default


def sheet_bytes(raw: Optional[bytes]) -> Optional[bytes]:
    """The sheet as the call sync sends it (no Verbatim block, no researched page); None for no sheet."""
    b = CSY.sheet_body(raw)
    return dumps(b) if b is not None else None


def fate(key: str, rows: List[dict], user_id: str, on: bool, ticks: List[str], now: _dt.datetime) -> str:
    """keep or drop a sheet the server took from here: dropped when off, the event left the window or the calendar
    read, its calendar is unticked, its project no longer goes, or (PB-453) the 300 cap left it out of the set."""
    if not on:
        return "drop"
    r = next((e for e in phone_select(rows, on, ticks, now) if event_key(user_id, e["uid"], e["start"]) == key), None)
    return "keep" if r is not None and r.get("project_id") else "drop"


def phone_sync(api, st: dict, me: str, rows: List[dict], user_id: str, sheets: Dict[str, bytes], now: _dt.datetime,
               off: bool = False) -> List[str]:
    """One pass (PhoneCalendar.run): the sheets taken back are deleted first, then the set (when it changed), then the
    sheets, only while the server holds a set. A refusal holds that kind of request (TeamCalendar.hold). `off`: the
    sign-out's pass, where the switch counts as off (it stays as the person set it)."""
    on, ticks, t = phone_enabled(st, me) and not off, phone_ticked(st, me), now.timestamp()
    ps = phone_state(st, me)
    did = []
    for k in sorted(k for k in ps["sheets"] if fate(k, rows, user_id, on, ticks, now) == "drop"):
        h = hash_of(("drop|" + k).encode("utf-8"))
        if held(ps.get("drop_hold"), me, h, t):
            continue
        code, d = api.call("DELETE", sheet_path(k))
        if 200 <= code < 300 or code in (404, 410):
            ps.pop("drop_hold", None)
            ps["sheets"].pop(k, None)
            did.append("sheet dropped")
            continue
        ps["drop_hold"] = hold_after(code, SS.obj(d), me, h, t)
        did.append(f"sheet delete {code}")
        if held(ps.get("drop_hold"), me, h, t):
            break
    sel = phone_select(rows, on, ticks, now)
    b = phone_body(sel, user_id)
    h = hash_of(b)
    sent = ps.get("sent") if isinstance(ps.get("sent"), dict) else None
    go = (bool(sel) and not (sent and sent.get("hash") == h and t - float(sent.get("at") or 0) < SAME_AGAIN)) or (not sel and sent is not None)
    if go and not held(ps.get("hold"), me, h, t):
        code, d = api.call("PUT", EVENTS_PATH, dumps(b))
        if 200 <= code < 300:
            ps.pop("hold", None)
            if sel:
                ps["sent"] = {"hash": h, "at": t}
            else:
                ps.pop("sent", None)
                ps.pop("sheet_hold", None)
            did.append("events sent" if sel else "events emptied")
        else:
            ps["hold"] = hold_after(code, SS.obj(d), me, h, t)
            did.append(f"events {code}")
    if ps.get("sent"):
        for e in sorted((e for e in sel if _date(iso(e["end"])) > now and e.get("project_id")), key=lambda e: e["start"]):
            k = event_key(user_id, e["uid"], e["start"])
            sb = sheet_bytes(sheets.get(k))
            if sb is None:
                continue
            sh = hash_of(sb)
            if ps["sheets"].get(k) == sh or held(ps.get("sheet_hold"), me, sh, t):
                continue
            code, d = api.call("PUT", sheet_path(k), sb)
            if 200 <= code < 300:
                ps.pop("sheet_hold", None)
                ps["sheets"][k] = sh
                did.append("sheet sent")
            else:
                ps["sheet_hold"] = hold_after(code, SS.obj(d), me, sh, t)
                did.append(f"sheet {code}")
                if held(ps.get("sheet_hold"), me, sh, t):
                    break
    return did


def current_project(data: Path) -> Optional[dict]:
    """Windows' current project (projects.json lastUsed), the one Prepare and the calls use."""
    from . import projects
    reg = projects.Registry(data)
    return reg.by_slug(reg.last_used) if reg.last_used else None


def phone_due(st: dict, me: str) -> bool:
    ps = phone_state(st, me)
    return phone_enabled(st, me) or bool(ps.get("sent")) or bool(ps["sheets"])


def project_of(api, project: Any, me_obj: Any, data: Optional[Path]) -> Optional[str]:
    """The server id of the current project when it goes (registered as a call sync registers it); None otherwise."""
    if not isinstance(project, dict) or not project.get("slug"):
        return None
    if not project_goes(CSY.project_syncs(project), project.get("privateByDefault") is True):
        return None
    me = CSY.parse_me(me_obj)
    org = CSY.org_for_call("", False, CSY.home_org(project), me)
    o = CSY.me_org(me, org)
    body_org = "" if (o is None or o.get("kind") == "personal") else org
    c = CSY.Ctx("", project, api, data, "", "", "", "", False, 0.0)
    try:
        return CSY.project_id(c, body_org, not body_org)
    except (CSY.ServerError, CSY.Offline, OSError):
        return None


def read_sheets(rows: List[dict], user_id: str, root: str, now: _dt.datetime) -> Dict[str, bytes]:
    """The prepared sheet of each upcoming event with a project, found as Prepare finds it (title and local day)."""
    from . import sheetcall
    out: Dict[str, bytes] = {}
    if not root:
        return out
    for e in rows:
        if not e.get("project_id") or e["end"] <= now:
            continue
        p = sheetcall.find(root, e["title"], e["start"].astimezone().strftime("%Y-%m-%d"))
        if p:
            try:
                out[event_key(user_id, e["uid"], e["start"])] = Path(p).read_bytes()
            except OSError:
                pass
    return out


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
        ph = req.get("phone") if isinstance(req.get("phone"), dict) else {}
        set_phone(st, me, ph.get("on") if isinstance(ph.get("on"), bool) else None,
                  ph.get("ticked") if isinstance(ph.get("ticked"), list) else None)
        save(st, path)
        return settings_view(st, me, req.get("calendars"))
    signing_out = op == "signout"
    out = sync(api, st, me, req.get("events") or [], now.timestamp(), signing_out=signing_out)
    save(st, path)
    ps = phone_state(st, me)
    if phone_due(st, me) and not (signing_out and not ps.get("sent") and not ps["sheets"]):
        me_obj = SS.get_json(api, "/v1/me")
        user_id = (((me_obj or {}).get("user") or {}).get("id") or "") if isinstance(me_obj, dict) else ""
        if user_id:
            rows = [e for e in map(source, req.get("events") or []) if e]
            data = path.parent if path else Path(os.environ.get("LT_SUPPORT_DIR") or ".")
            project = req.get("project") if isinstance(req.get("project"), dict) else current_project(data)
            pid = project_of(api, project, me_obj, data)
            sel_keys = {id(e) for e in phone_select(rows, phone_enabled(st, me), phone_ticked(st, me), now)}
            for e in rows:
                if id(e) in sel_keys and pid:
                    e["project_id"] = pid
            root = str((project or {}).get("root") or "")
            sheets = {} if signing_out else read_sheets(rows, user_id, root, now)
            out["phone"] = ",".join(phone_sync(api, st, me, rows, user_id, sheets, now, off=signing_out)) or "none"
        save(st, path)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.calendar_share")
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
