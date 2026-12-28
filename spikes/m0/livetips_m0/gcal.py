"""Google Calendar for the Windows client (parity D7, D8): sign-in, calendars, events and the Up next list.

Windows has no EventKit, so the calendar comes from Google itself, the same way the Mac reads a Google account it
connected in Pacenote (rules/google.yaml, GoogleCalendarOffer): OAuth for installed apps with the Pacenote Desktop
client, the system browser, a one-shot listener on 127.0.0.1, PKCE S256, and only the read-only scopes identity +
calendar.calendarlist.readonly + calendar.events.readonly. The Pacenote server is not involved and nothing is written
to Google. Only when the person turns on something that needs more (the recording's Drive copy and the Google Doc
export: drive.file; Google links in the brief: the read-only Docs, Sheets and Slides scopes) the same sign-in asks for
that group too (`extra`), with include_granted_scopes so the calendar access stays.

Secrets never touch a file here: the shell passes the client and the refresh tokens on stdin and keeps the refresh
tokens in Windows Credential Manager; access tokens live only in this process. Output is JSON on stdout, without any
token except the one `signin` hands back to the shell.

    python -m livetips_m0.gcal signin    stdin {"client": {...}, "hint": email?, "extra": ["drive", "links", "meet"]?}
                                         stdout {"open": url} then the result
    python -m livetips_m0.gcal events    stdin {"client", "accounts": [...], "started": [...], "now"?,
                                                "microsoft"?: {"client", "accounts"}}  (PB-456, mscal)
    python -m livetips_m0.gcal revoke    stdin {"token"}
    python -m livetips_m0.gcal idtoken   stdin {"client": {...}, "hint": email?}
                                         stdout {"open": url} then {"ok", "id_token", "email"}

`idtoken` (parity G1) is the sign-in to the Pacenote account with Google, apart from the calendar consent as on the
Mac (PacenoteAccount.startSignIn): only `openid email profile`, no offline access and no refresh token, so it never
touches the Google accounts of the calendar. The ID token goes back to the shell once, which hands it straight to
`livetips_m0.pn_account` (op google) for POST /v1/auth/google; it is never kept.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/calendar/v3"

IDENTITY = ["openid", "https://www.googleapis.com/auth/userinfo.email"]
CALENDAR = ["https://www.googleapis.com/auth/calendar.calendarlist.readonly",
            "https://www.googleapis.com/auth/calendar.events.readonly"]
SCOPES = IDENTITY + CALENDAR
# GoogleScopes.signIn on the Mac (server ADR 5.1): signing in to Pacenote asks for nothing else
SIGN_IN = ["openid", "email", "profile"]
# Extra groups asked only when the person turns on what needs them (a second consent with include_granted_scopes, so
# the calendar stays): "drive" for the recording's copy and the Google Doc export (rules/google.yaml > scopes.export),
# "links" for reading Google links of the call context into the brief (scopes.links), "meet" for the Google Meet
# record after a call (scopes.meet). Never the restricted ones.
EXTRA = {
    "drive": ["https://www.googleapis.com/auth/drive.file"],
    "links": ["https://www.googleapis.com/auth/documents.readonly",
              "https://www.googleapis.com/auth/spreadsheets.readonly",
              "https://www.googleapis.com/auth/presentations.readonly"],
    # C9: the Google Meet record after a call (rules/google.yaml > scopes.meet, GoogleScopes.meet on the Mac)
    "meet": ["https://www.googleapis.com/auth/meetings.space.readonly"],
}

# rules/google.yaml > calendar.window, the same as EventKit on the Mac
BEFORE = timedelta(hours=3)
AHEAD = timedelta(hours=36)
# PB-453: the phone calendar's read (calendar_share READ_AHEAD_H, 7 days) asks `ahead_h`; Up next keeps 36 hours. A read
# that does not end inside PAGES pages of a calendar is not complete: the account says "error" (nothing is revoked then).
MAX_AHEAD_H = 7 * 24
PAGES = 8


def ahead_of(req: dict) -> timedelta:
    """The window ahead of a request: `ahead_h` (1 to 168 hours) or Up next's 36 hours."""
    h = req.get("ahead_h")
    if isinstance(h, int) and not isinstance(h, bool) and h > 0:
        return timedelta(hours=min(h, MAX_AHEAD_H))
    return AHEAD

# LiveTipsCore/UpNextWindow.swift (PB-163, PB-197)
FALLBACK_MIN = 60
GRACE_H = 2
RECORDING_TAKES_OVER_MIN = 30

SIGNIN_WAIT_S = 300


def is_read_only(scopes: list[str]) -> bool:
    """True when no scope can change anything in Google (identity, or ends in .readonly)."""
    return all(s in IDENTITY or s.endswith(".readonly") for s in scopes)


# ---------------------------------------------------------------- OAuth

def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def pkce() -> tuple[str, str]:
    verifier = b64url(secrets.token_bytes(32))
    return verifier, b64url(hashlib.sha256(verifier.encode()).digest())


def scopes_for(extra: list[str] | None) -> list[str]:
    """The base scopes plus the known extra groups asked for; unknown names are ignored."""
    out = list(SCOPES)
    for g in extra or []:
        for s in EXTRA.get(g, []):
            if s not in out:
                out.append(s)
    return out


def auth_url(client_id: str, redirect: str, state: str, challenge: str, hint: str | None = None,
             extra: list[str] | None = None, scopes: list[str] | None = None) -> str:
    """The consent page. `scopes` set: the Pacenote sign-in (GoogleOAuth.authURL with offline false), which asks only
    for those scopes and no offline access."""
    if scopes is not None:
        q = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes),
             "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"}
        if hint:
            q["login_hint"] = hint
        return AUTH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
    scopes = scopes_for(extra)
    q = {
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes),
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent select_account",
        "include_granted_scopes": "true" if extra else "false",
    }
    if hint:
        q["login_hint"] = hint
    return AUTH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def callback(target: str, state: str) -> tuple[str, str]:
    """('code', c), ('denied', reason) or ('bad', '') for the path+query Google redirected the browser to."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
    if q.get("state", [""])[0] != state:
        return "bad", ""
    if "error" in q:
        return "denied", q["error"][0]
    code = q.get("code", [""])[0]
    return ("code", code) if code else ("bad", "")


def email_of(id_token: str) -> str | None:
    """The email claim of an ID token Google just returned over TLS (no signature check needed for that)."""
    try:
        part = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return None
    e = claims.get("email")
    return e.lower() if isinstance(e, str) and e else None


class GoogleError(Exception):
    def __init__(self, status: int, kind: str):
        super().__init__(f"google {status} {kind}")
        self.status, self.kind = status, kind


def _post(url: str, form: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            kind = json.loads(e.read() or b"{}").get("error", "")
        except ValueError:
            kind = ""
        raise GoogleError(e.code, kind if isinstance(kind, str) else "") from None


def _get(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise GoogleError(e.code, "") from None


def exchange(client: dict, code: str, verifier: str, redirect: str, post=_post) -> dict:
    o = post(TOKEN, {"client_id": client["client_id"], "client_secret": client.get("client_secret", ""), "code": code,
                     "code_verifier": verifier, "redirect_uri": redirect, "grant_type": "authorization_code"})
    email = email_of(o.get("id_token", ""))
    if not email or not o.get("refresh_token"):
        return {"ok": False, "error": "exchange_failed"}
    scopes = [s for s in o.get("scope", "").split() if s]
    return {"ok": True, "email": email, "refresh_token": o["refresh_token"], "scopes": scopes,
            "calendar": all(s in scopes for s in CALENDAR), "drive": all(s in scopes for s in EXTRA["drive"]),
            "links": all(s in scopes for s in EXTRA["links"]), "meet": all(s in scopes for s in EXTRA["meet"])}


def access_token(client: dict, refresh_token: str, post=_post) -> str:
    o = post(TOKEN, {"client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
                     "refresh_token": refresh_token, "grant_type": "refresh_token"})
    return o["access_token"]


def signin(client: dict, hint: str | None, say, open_wait: float = SIGNIN_WAIT_S, post=_post,
           extra: list[str] | None = None) -> dict:
    """One sign-in: listener on 127.0.0.1 (random port), `say({"open": url})` for the shell to open the browser, then
    the code exchange. The listener answers the one redirect and closes."""
    return _browser_code(client, hint, say, open_wait, extra, None,
                         ("Google is connected. You can close this tab and go back to Pacenote.",
                          "Google was not connected. You can close this tab."),
                         lambda code, verifier, redirect: exchange(client, code, verifier, redirect, post=post))


def id_token_signin(client: dict, hint: str | None, say, open_wait: float = SIGNIN_WAIT_S, post=_post) -> dict:
    """Parity G1: Google's ID token for the Pacenote sign-in (`openid email profile`, no refresh token). The access
    token of this exchange is not kept: Pacenote needs nothing from Google here."""
    def done(code, verifier, redirect):
        o = post(TOKEN, {"client_id": client["client_id"], "client_secret": client.get("client_secret", ""), "code": code,
                         "code_verifier": verifier, "redirect_uri": redirect, "grant_type": "authorization_code"})
        tok = o.get("id_token") if isinstance(o.get("id_token"), str) else ""
        email = email_of(tok) if tok else None
        if not tok or not email:
            return {"ok": False, "error": "exchange_failed"}
        return {"ok": True, "id_token": tok, "email": email}
    return _browser_code(client, hint, say, open_wait, None, SIGN_IN,
                         ("You are signed in to Pacenote. You can close this tab and go back to the app.",
                          "You are not signed in to Pacenote. You can close this tab."), done)


def _browser_code(client: dict, hint: str | None, say, open_wait: float, extra, scopes, pages, finish, make_url=None) -> dict:
    """The loopback sign-in of Google, and of Microsoft (mscal) with its own `make_url(redirect, state, challenge)`."""
    state = b64url(secrets.token_bytes(16))
    verifier, challenge = pkce()
    got: dict = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if not self.path.startswith("/?") and not self.path.startswith("/callback"):
                self.send_response(404)
                self.end_headers()
                return
            got["r"] = callback(self.path, state)
            ok = got["r"][0] == "code"
            body = ("<!doctype html><meta charset=utf-8><title>Pacenote</title><body style='font:16px system-ui;"
                    "margin:3em'>" + (pages[0] if ok else pages[1]) + "</body>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    srv.timeout = open_wait
    redirect = f"http://127.0.0.1:{srv.server_address[1]}"
    url = make_url(redirect, state, challenge) if make_url else auth_url(client["client_id"], redirect, state, challenge, hint, extra, scopes)
    say({"open": url})
    try:
        while "r" not in got:
            srv.handle_request()
            if "r" not in got:
                return {"ok": False, "error": "timeout"}
    finally:
        srv.server_close()
    kind, value = got["r"]
    if kind == "denied":
        return {"ok": False, "error": "denied"}
    if kind != "code":
        return {"ok": False, "error": "bad_callback"}
    try:
        return finish(value, verifier, redirect)
    except GoogleError:
        return {"ok": False, "error": "exchange_failed"}


def revoke(token: str, post=_post) -> bool:
    try:
        post(REVOKE, {"token": token})
        return True
    except (GoogleError, OSError):
        return False


# ---------------------------------------------------------------- events

def _date(o) -> tuple[datetime, bool] | None:
    if not isinstance(o, dict):
        return None
    s = o.get("dateTime")
    if isinstance(s, str):
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")), False
        except ValueError:
            return None
    d = o.get("date")
    if isinstance(d, str):
        try:
            return datetime.fromisoformat(d).astimezone(), True
        except ValueError:
            return None
    return None


def meet_code(link: str | None) -> str | None:
    import re
    m = re.search(r"meet\.google\.com/([a-z]{3}-[a-z]{4}-[a-z]{3})", link or "")
    return m.group(1) if m else None


def parse_event(o: dict, account: str, calendar: str) -> dict | None:
    """One item of events.list (singleEvents=true), or None for one Up next does not show: all-day, cancelled or
    declined by me (rules/google.yaml > calendar.skip)."""
    s, e = _date(o.get("start")), _date(o.get("end"))
    if not o.get("id") or not s or not e:
        return None
    (start, all_day), (end, _) = s, e
    people = o.get("attendees") or []
    me = next((p for p in people if p.get("self")), None)
    if all_day or o.get("status") == "cancelled" or (me or {}).get("responseStatus") == "declined":
        return None
    conf = o.get("conferenceData") or {}
    video = next((p.get("uri") for p in conf.get("entryPoints") or [] if p.get("entryPointType") == "video"), None)
    link = o.get("hangoutLink") or video
    others = [p for p in people if not p.get("self") and not p.get("resource")]
    uid = o.get("iCalUID") or o["id"]
    return {
        "key": f"{uid.lower()}@{int(start.timestamp())}",
        "id": o["id"], "uid": uid, "account": account, "calendar": calendar,
        "title": (o.get("summary") or "").strip(),
        "start": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "end": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "link": link, "meet": meet_code(link), "recurring": bool(o.get("recurringEventId")),
        "people": [{"name": p.get("displayName") or "", "email": (p.get("email") or "").lower()} for p in others][:30],
    }


def merge(events: list[dict]) -> list[dict]:
    """One row per meeting: the same UID and start (one invite seen by two accounts or calendars), or the same meeting
    link and start (rules/google.yaml > calendar.merge, 0.9.6). The first account wins; the list is sorted by start."""
    seen: set[str] = set()
    out = []
    for ev in events:
        keys = {ev["key"]}
        if ev.get("link"):
            keys.add(f"{ev['link'].lower()}@{ev['start']}")
        if keys & seen:
            continue
        seen |= keys
        out.append(ev)
    return sorted(out, key=lambda x: (x["start"], x["title"].lower()))


def _parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def window_end(start: datetime, end: datetime | None) -> datetime:
    return end if end and end > start else start + timedelta(minutes=FALLBACK_MIN)


def place(start: datetime, end: datetime | None, has_recording: bool, now: datetime) -> str:
    """LiveTipsCore/UpNextWindow.place (PB-197): 'up_next' inside the window ('now' once it started), 'missed' for
    two hours after the end without a recording, 'recent' when its recording took over, 'gone' after that."""
    if has_recording and start < now - timedelta(minutes=RECORDING_TAKES_OVER_MIN):
        return "recent"
    w = window_end(start, end)
    if w > now:
        return "now" if start <= now else "up_next"
    if now < w + timedelta(hours=GRACE_H):
        return "missed"
    return "gone"


def place_all(events: list[dict], started: list[str], now: datetime) -> list[dict]:
    """Events with their `place`, without the ones Home no longer shows. `started` holds the keys of events a call
    was started from (the shell records them), which count as having a recording."""
    out = []
    for ev in events:
        p = place(_parse_utc(ev["start"]), _parse_utc(ev["end"]), ev["key"] in started, now)
        if p in ("gone", "recent"):
            continue
        out.append({**ev, "place": p})
    return out


def calendar_on(cal: dict, choices: dict) -> bool:
    """The primary calendar of each account is on, the others are off until ticked (rules/google.yaml)."""
    v = choices.get(cal["id"])
    return bool(cal.get("primary")) if v is None else bool(v)


def empty_cause(accounts: list[dict]) -> str | None:
    """PB-209 for Windows: why Up next can be empty while nothing is wrong with Google itself. None = a real empty day.
    no_account: no Google calendar connected; no_scope: the calendar boxes were unticked on Google's screen;
    reconnect: Google ended the access (sign in again); all_off: every calendar is unticked in Pacenote."""
    if not accounts:
        return "no_account"
    ok = [a for a in accounts if a.get("status") == "ok"]
    if not ok:
        statuses = {a.get("status") for a in accounts}
        if "reconnect" in statuses:
            return "reconnect"
        if statuses == {"no_scope"}:
            return "no_scope"
        return "error"
    if not any(c["on"] for a in ok for c in a.get("calendars", [])):
        return "all_off"
    return None


def read_account(client: dict, acc: dict, now: datetime, get=_get, post=_post, ahead: timedelta = AHEAD) -> tuple[dict, list[dict]]:
    """One account's calendars and the events of the ticked ones in the window. Never raises."""
    email = acc.get("email", "")
    view = {"email": email, "status": "ok", "calendars": []}
    if not all(s in (acc.get("scopes") or CALENDAR) for s in CALENDAR):
        view["status"] = "no_scope"
        return view, []
    if not acc.get("refresh_token"):          # the shell found no token in Credential Manager
        view["status"] = "reconnect"
        return view, []
    try:
        token = access_token(client, acc["refresh_token"], post=post)
    except GoogleError as e:
        view["status"] = "reconnect" if e.kind == "invalid_grant" else "error"
        return view, []
    except (OSError, KeyError, ValueError):
        view["status"] = "error"
        return view, []
    events: list[dict] = []
    try:
        items = get(API + "/users/me/calendarList?minAccessRole=reader&maxResults=250", token).get("items") or []
        for c in items:
            cal = {"id": c.get("id", ""), "name": c.get("summaryOverride") or c.get("summary") or c.get("id", ""),
                   "primary": bool(c.get("primary"))}
            cal["on"] = calendar_on(cal, acc.get("calendars") or {})
            view["calendars"].append(cal)
            if not cal["on"]:
                continue
            q = {
                "timeMin": (now - BEFORE).isoformat().replace("+00:00", "Z"),
                "timeMax": (now + ahead).isoformat().replace("+00:00", "Z"),
                "singleEvents": "true", "orderBy": "startTime", "maxResults": "100" if ahead <= AHEAD else "250",
            }
            base = f"{API}/calendars/{urllib.parse.quote(cal['id'], safe='')}/events?"
            page = None
            for _ in range(PAGES):
                o = get(base + urllib.parse.urlencode(dict(q, **({"pageToken": page} if page else {}))), token)
                for it in o.get("items") or []:
                    ev = parse_event(it, email, cal["id"])
                    if ev:
                        events.append(ev)
                page = o.get("nextPageToken") if ahead > AHEAD else None
                if not isinstance(page, str) or not page:
                    break
            else:
                view["status"] = "error"          # PB-453: more than PAGES pages: not a complete read
    except GoogleError as e:
        view["status"] = "no_scope" if e.status == 403 else "error"
    except (OSError, ValueError):
        view["status"] = "error"
    view["calendars"].sort(key=lambda c: (not c["primary"], c["name"].lower()))
    return view, events


def read_all(req: dict, get=_get, post=_post, ms_get=None, ms_post=None) -> dict:
    """Every calendar of the request: the Google accounts, then the Microsoft ones of its `microsoft` part (PB-456,
    livetips_m0.mscal), in one merge, one list of places and one empty cause. "renew" (only when there is one) holds
    the refresh tokens Microsoft rotated, for the shell to keep and to take out before the page sees the answer."""
    now = _parse_utc(req["now"]) if req.get("now") else datetime.now(timezone.utc)
    client = req.get("client") or {}
    views, events, renew = [], [], []
    ahead = ahead_of(req)
    for acc in req.get("accounts") or []:
        v, ev = read_account(client, acc, now, get=get, post=post, ahead=ahead)
        views.append(v)
        events += ev
    if isinstance(req.get("microsoft"), dict):
        from . import mscal
        v, ev, renew = mscal.read_part(req["microsoft"], now, get=ms_get, post=ms_post, ahead=ahead)
        views += v
        events += ev
    rows = place_all(merge(events), list(req.get("started") or []), now)
    out = {"accounts": views, "events": rows, "empty": None if rows else empty_cause(views),
           "read_at": now.isoformat().replace("+00:00", "Z")}
    if renew:
        out["renew"] = renew
    return out


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    req = json.loads(sys.stdin.read() or "{}")

    def say(o):
        print(json.dumps(o), flush=True)

    if cmd == "signin":
        client = req.get("client") or {}
        if not client.get("client_id"):
            say({"ok": False, "error": "no_client"})
            return 2
        extra = [g for g in req.get("extra") or [] if g in EXTRA]
        say(signin(client, req.get("hint"), say, extra=extra))
        return 0
    if cmd == "idtoken":
        client = req.get("client") or {}
        if not client.get("client_id"):
            say({"ok": False, "error": "no_client"})
            return 2
        say(id_token_signin(client, req.get("hint"), say))
        return 0
    if cmd == "events":
        say(read_all(req))
        return 0
    if cmd == "revoke":
        say({"ok": revoke(req.get("token", ""))})
        return 0
    print("usage: python -m livetips_m0.gcal signin|idtoken|events|revoke (JSON on stdin)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
