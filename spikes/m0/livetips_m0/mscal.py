"""Outlook calendar for the Windows client (PB-456, parity D7): Microsoft accounts read through Microsoft Graph.

The shape is gcal's (rules/microsoft.yaml): a public client (no secret) of the Pacenote app registration, the system
browser, a one-shot listener on 127.0.0.1 (random port), PKCE S256, and only the delegated scopes Calendars.Read and
offline_access. Calendars.Read gives no ID token and no /me, so the account's address is the owner of its default
calendar. Nothing is written to Microsoft and the Pacenote server is not involved.

The rows of `read_account` have the shape of gcal.parse_event's (plus "provider": "microsoft"), so Up next, the
meeting offer, the team calendar and the phone calendar take them as they take Google's. `gcal events` reads both:
its request carries a `microsoft` part {"client": {"client_id"}, "accounts": [...]}.

Secrets never touch a file here: the shell passes the client id and the refresh tokens on stdin and keeps the refresh
tokens in Windows Credential Manager. Microsoft hands out a new refresh token on every refresh; `gcal events` returns
those under "renew" for the shell to keep, and the shell takes them out before anything reaches the page.

    python -m livetips_m0.mscal signin    stdin {"client": {"client_id"}, "hint": email?}
                                          stdout {"open": url} then the result
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import gcal as G

AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
TOKEN = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
API = "https://graph.microsoft.com/v1.0"

CALENDAR = "https://graph.microsoft.com/Calendars.Read"
SCOPES = [CALENDAR, "offline_access"]
# a refresh that answers one of these needs the person to sign in again (the access ended or needs consent)
RECONNECT = ("invalid_grant", "interaction_required", "consent_required", "login_required")
UTC_NAMES = ("utc", "etc/utc", "gmt", "etc/gmt", "tzone://microsoft/utc")
PAGES = 5   # @odata.nextLink pages per list, 100 rows each

SELECT = ("id,iCalUId,subject,start,end,isAllDay,isCancelled,responseStatus,sensitivity,type,seriesMasterId,"
          "onlineMeeting,onlineMeetingUrl,location,attendees,organizer")


def has_calendar(scopes) -> bool:
    """Graph names a scope with or without its resource prefix."""
    return any(s == CALENDAR or s.lower() == "calendars.read" for s in scopes or [])


def auth_url(client_id: str, redirect: str, state: str, challenge: str, hint: str | None = None) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "response_mode": "query",
         "scope": " ".join(SCOPES), "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
         "prompt": "select_account"}
    if hint:
        q["login_hint"] = hint
    return AUTH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def _get(url: str, token: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise G.GoogleError(e.code, "") from None


def owner_of(token: str, get=_get) -> str | None:
    """The account's address: the owner of its default calendar (no openid, no User.Read)."""
    o = get(API + "/me/calendar?$select=owner", token).get("owner") or {}
    a = o.get("address")
    return a.strip().lower() if isinstance(a, str) and a.strip() else None


def exchange(client: dict, code: str, verifier: str, redirect: str, post=G._post, get=_get) -> dict:
    o = post(TOKEN, {"client_id": client["client_id"], "code": code, "code_verifier": verifier, "redirect_uri": redirect,
                     "grant_type": "authorization_code", "scope": " ".join(SCOPES)})
    scopes = [s for s in (o.get("scope") or "").split() if s]
    if not o.get("access_token") or not o.get("refresh_token"):
        return {"ok": False, "error": "exchange_failed"}
    try:
        email = owner_of(o["access_token"], get=get)
    except (G.GoogleError, OSError, ValueError):
        email = None
    if not email:
        return {"ok": False, "error": "exchange_failed"}
    return {"ok": True, "email": email, "refresh_token": o["refresh_token"], "scopes": scopes,
            "calendar": has_calendar(scopes)}


def signin(client: dict, hint: str | None, say, open_wait: float = G.SIGNIN_WAIT_S, post=G._post, get=_get) -> dict:
    """One sign-in through the default browser; the listener answers the one redirect and closes."""
    return G._browser_code(client, hint, say, open_wait, None, None,
                           ("Outlook is connected. You can close this tab and go back to Pacenote.",
                            "Outlook was not connected. You can close this tab."),
                           lambda code, verifier, redirect: exchange(client, code, verifier, redirect, post=post, get=get),
                           make_url=lambda redirect, state, challenge: auth_url(client["client_id"], redirect, state, challenge, hint))


def access_token(client: dict, refresh_token: str, post=G._post) -> tuple[str, str | None]:
    """A new access token and the new refresh token Microsoft hands out with it (None when it gave none)."""
    o = post(TOKEN, {"client_id": client["client_id"], "grant_type": "refresh_token", "refresh_token": refresh_token,
                     "scope": " ".join(SCOPES)})
    rt = o.get("refresh_token")
    return o["access_token"], (rt if isinstance(rt, str) and rt and rt != refresh_token else None)


# ---------------------------------------------------------------- events

def parse_time(o) -> datetime | None:
    """Graph's dateTimeTimeZone. Pacenote asks for UTC (Prefer: outlook.timezone="UTC"); an IANA zone is read too.
    A Windows zone name ("Pacific Standard Time") is refused rather than guessed."""
    if not isinstance(o, dict) or not isinstance(o.get("dateTime"), str):
        return None
    s = o["dateTime"].strip()
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?", s)
    if not m:
        return None
    try:
        base = datetime.fromisoformat(m.group(1))
    except ValueError:
        return None
    off = m.group(2)
    if off == "Z":
        return base.replace(tzinfo=timezone.utc)
    if off:
        return datetime.fromisoformat(m.group(1) + off).astimezone(timezone.utc)
    tz = (o.get("timeZone") or "UTC").strip()
    if tz.lower() in UTC_NAMES:
        return base.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return base.replace(tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)
    except Exception:  # noqa: BLE001  (an unknown zone, or no tz database on this PC)
        return None


def _https(u) -> str | None:
    return u.strip() if isinstance(u, str) and u.strip().lower().startswith("https://") else None


def _addr(p) -> tuple[str, str]:
    e = (p or {}).get("emailAddress") or {}
    return (e.get("name") or "").strip(), (e.get("address") or "").strip().lower()


def parse_event(o: dict, account: str, calendar: str) -> dict | None:
    """One calendarView item (occurrences already expanded), or None for one Up next does not show: all-day,
    cancelled or declined by me (rules/microsoft.yaml > calendar.skip, the same as Google's)."""
    if not isinstance(o, dict) or not o.get("id"):
        return None
    start, end = parse_time(o.get("start")), parse_time(o.get("end"))
    if not start or not end:
        return None
    if o.get("isAllDay") or o.get("isCancelled") or ((o.get("responseStatus") or {}).get("response") == "declined"):
        return None
    link = (_https((o.get("onlineMeeting") or {}).get("joinUrl")) or _https(o.get("onlineMeetingUrl"))
            or _https((o.get("location") or {}).get("locationUri")))
    me = (account or "").lower()
    people, seen = [], {me}
    for p in [o.get("organizer")] + list(o.get("attendees") or []):
        if (p or {}).get("type") == "resource":
            continue
        name, email = _addr(p)
        if not email or email in seen:
            continue
        seen.add(email)
        people.append({"name": name, "email": email})
    uid = o.get("iCalUId") or o["id"]
    safe = re.sub(r"[/\\\s]", "_", uid)
    return {
        "key": f"{safe.lower()}@{int(start.timestamp())}",
        "id": o["id"], "uid": uid, "account": account, "calendar": calendar,
        "title": (o.get("subject") or "").strip(),
        "start": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "end": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "link": link, "meet": G.meet_code(link), "recurring": o.get("type") in ("occurrence", "exception"),
        "people": people[:30], "provider": "microsoft",
    }


def _z(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _list(url: str, token: str, get, headers: dict | None = None) -> list:
    out = []
    for _ in range(PAGES):
        o = get(url, token, headers) if headers else get(url, token)
        out += o.get("value") or []
        url = o.get("@odata.nextLink")
        if not isinstance(url, str) or not url.startswith(API + "/"):
            break
    return out


def read_account(client: dict, acc: dict, now: datetime, get=_get, post=G._post, ahead=None) -> tuple[dict, list[dict], str | None]:
    """One account's calendars, the events of the ticked ones in the window, and a rotated refresh token for the
    shell to keep (None when there is none). Never raises."""
    email = acc.get("email", "")
    view = {"email": email, "status": "ok", "calendars": [], "provider": "microsoft"}
    if not has_calendar(acc.get("scopes") or [CALENDAR]):
        view["status"] = "no_scope"
        return view, [], None
    if not acc.get("refresh_token"):
        view["status"] = "reconnect"
        return view, [], None
    try:
        token, renewed = access_token(client, acc["refresh_token"], post=post)
    except G.GoogleError as e:
        view["status"] = "reconnect" if e.kind in RECONNECT else "error"
        return view, [], None
    except (OSError, KeyError, ValueError):
        view["status"] = "error"
        return view, [], None
    events: list[dict] = []
    try:
        cals = _list(API + "/me/calendars?$select=id,name,isDefaultCalendar&$top=100", token, get)
        q = urllib.parse.urlencode({"startDateTime": _z(now - G.BEFORE), "endDateTime": _z(now + (ahead or G.AHEAD)),
                                    "$top": "100", "$orderby": "start/dateTime", "$select": SELECT})
        for c in cals:
            cal = {"id": c.get("id", ""), "name": c.get("name") or c.get("id", ""), "primary": bool(c.get("isDefaultCalendar"))}
            if not cal["id"]:
                continue
            cal["on"] = G.calendar_on(cal, acc.get("calendars") or {})
            view["calendars"].append(cal)
            if not cal["on"]:
                continue
            url = f"{API}/me/calendars/{urllib.parse.quote(cal['id'], safe='')}/calendarView?{q}"
            for o in _list(url, token, get, {"Prefer": 'outlook.timezone="UTC"'}):
                ev = parse_event(o, email, cal["id"])
                if ev:
                    events.append(ev)
    except G.GoogleError as e:
        view["status"] = "no_scope" if e.status == 403 else "reconnect" if e.status == 401 else "error"
    except (OSError, ValueError):
        view["status"] = "error"
    view["calendars"].sort(key=lambda c: (not c["primary"], c["name"].lower()))
    return view, events, renewed


def read_part(part: dict, now: datetime, get=None, post=None, ahead=None) -> tuple[list[dict], list[dict], list[dict]]:
    """The `microsoft` part of a `gcal events` request: views, rows and the rotated tokens."""
    client = part.get("client") or {}
    views, events, renew = [], [], []
    if not client.get("client_id"):
        return views, events, renew
    for acc in part.get("accounts") or []:
        v, ev, rt = read_account(client, acc, now, get=get or _get, post=post or G._post, ahead=ahead)
        views.append(v)
        events += ev
        if rt:
            renew.append({"email": acc.get("email", ""), "refresh_token": rt})
    return views, events, renew


def run(cmd: str, req: dict, say) -> dict | None:
    if cmd == "signin":
        client = req.get("client") or {}
        if not client.get("client_id"):
            return {"ok": False, "error": "no_client"}
        return signin(client, req.get("hint"), say)
    return None


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    req = json.loads(sys.stdin.read() or "{}")

    def say(o):
        print(json.dumps(o), flush=True)

    out = run(cmd, req, say)
    if out is None:
        print("usage: python -m livetips_m0.mscal signin (JSON on stdin)", file=sys.stderr)
        return 2
    say(out)
    return 2 if out.get("error") == "no_client" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
