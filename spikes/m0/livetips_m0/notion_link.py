"""Notion for the Windows client (parity F2 and C8, slice 4): Connect with Notion through the Pacenote server, the
Mac's way (NotionOAuthCore.swift, NotionAuth.swift), and the pasted integration key the Mac keeps under Advanced.

The server holds Notion's client secret and the callback (pacenote-server integrations.py). The app's loopback
receiver on 127.0.0.1 gets a sealed handoff, /claim turns it into the token pair, /refresh renews it. The pair lives
only in the shell's Credential Manager; it comes here on stdin and goes back on stdout, never into a file. After the
consent Pacenote makes (or finds) its "Pacenote" page at the top of the workspace and a Meetings database under it
(NotionBlueprint; Windows has no Tracker yet, so only Meetings).

    python -m livetips_m0.notion_link --api <server> connect     stdin {"session", "record"?}
    python -m livetips_m0.notion_link --api <server> token       stdin {"session"?, "record"?, "manual"?}
    python -m livetips_m0.notion_link key                        stdin {"token"}
    python -m livetips_m0.notion_link databases                  stdin {"token"}

`connect` prints {"open": url} for the shell to open in the browser, then one answer: {"ok", "record", "meetings_db",
"meetings_name", "workspace"} or {"ok": false, "error"}. The Pacenote session comes without its refresh token and the
access token is asked from the shell (shell_access); "ended": the session is over. Errors are short words the page
translates.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import pn_account, shell_access

NOTION = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"   # the same as wrapup_notion and the Mac's NotionAPI
START, CLAIM, REFRESH = "/v1/integrations/notion/start", "/v1/integrations/notion/claim", "/v1/integrations/notion/refresh"
LOOPBACK_PATH = "/notion"
WAIT_S = 120.0                  # NotionConnectFlow.timeout: the browser, then the claim
ROOT_TITLE = "Pacenote"
MEETINGS = {"kind": "meetings", "title": "Meetings",
            "properties": {"Meeting Name": "title", "Date": "date", "Summary": "rich_text", "Project": "select"}}


# ---------------------------------------------------------------- pure helpers (the Mac's NotionOAuthCore)

def loopback(target: str) -> tuple[str, str]:
    """The request the browser brought to 127.0.0.1: ("handoff", h), ("denied", ""), ("failed", e) or ("bad", "")."""
    u = urllib.parse.urlsplit("http://127.0.0.1" + (target if target.startswith("/") else "/" + target))
    if u.path != LOOPBACK_PATH:
        return "bad", ""
    q = dict(urllib.parse.parse_qsl(u.query))
    h = q.get("handoff", "")
    if len(h) >= 20:
        return "handoff", h
    e = q.get("error", "")
    if e == "access_denied":
        return "denied", ""
    return ("failed", e) if e else ("bad", "")


def authorize_url(o) -> str | None:
    """The authorize URL from /start, only when it goes to Notion over https (nothing else is opened)."""
    s = o.get("authorize_url") if isinstance(o, dict) else None
    if not isinstance(s, str):
        return None
    u = urllib.parse.urlsplit(s)
    h = (u.hostname or "").lower()
    return s if u.scheme == "https" and (h == "api.notion.com" or h.endswith(".notion.com")) else None


def record_from(pair, old: dict | None = None, now: float | None = None) -> dict | None:
    """NotionOAuthRecord.from(pair:keeping:): None without both tokens; a refresh of the same workspace keeps the root."""
    if not isinstance(pair, dict):
        return None
    s = lambda k: pair.get(k) if isinstance(pair.get(k), str) else ""
    if not s("access_token") or not s("refresh_token"):
        return None
    old = old or {}
    r = {"access_token": s("access_token"), "refresh_token": s("refresh_token"),
         "workspace_id": s("workspace_id") or old.get("workspace_id", ""),
         "workspace_name": s("workspace_name") or old.get("workspace_name", ""),
         "bot_id": s("bot_id") or old.get("bot_id", ""),
         "owner_user_id": pair.get("owner_user_id") or old.get("owner_user_id"),
         "connected": old.get("connected") or pn_account.iso(time.time() if now is None else now)}
    if old.get("workspace_id") and old.get("workspace_id") == r["workspace_id"] and old.get("root_page_id"):
        r["root_page_id"] = old["root_page_id"]
    return r


def reconnect_needed(status: int, o) -> bool:
    """409 `type: ...notion_reconnect` from /refresh: Notion refused the refresh token, connect again."""
    return status == 409 and isinstance(o, dict) and str(o.get("type", "")).endswith("notion_reconnect")


def clean_key(raw: str) -> str | None:
    """An internal integration secret as people paste it: trimmed, one word, ntn_ or secret_ in front."""
    t = (raw or "").strip().strip('"').strip()
    return t if re.fullmatch(r"(ntn_|secret_)[A-Za-z0-9]{20,}", t) else None


def _text(s: str) -> list:
    return [{"type": "text", "text": {"content": s}}]


def root_page_body() -> dict:
    return {"parent": {"type": "workspace", "workspace": True}, "icon": {"type": "emoji", "emoji": "\U0001F9ED"},
            "properties": {"title": {"title": _text(ROOT_TITLE)}},
            "children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": _text(
                "Pacenote keeps its meeting pages and registers here. Rename or move the databases if you like; "
                "Pacenote finds them by id.")}}]}


def database_body(db: dict, parent_page: str) -> dict:
    props = {name: {typ: {}} for name, typ in db["properties"].items()}
    return {"parent": {"type": "page_id", "page_id": parent_page}, "title": _text(db["title"]),
            "initial_data_source": {"properties": props}}


def data_source_id(o) -> str | None:
    ds = (o or {}).get("data_sources") if isinstance(o, dict) else None
    i = ds[0].get("id") if isinstance(ds, list) and ds and isinstance(ds[0], dict) else None
    return i or None


def child_databases(o) -> dict:
    """Databases already under the root (GET /blocks/{root}/children): title -> database id."""
    out: dict = {}
    for b in (o or {}).get("results") or []:
        if isinstance(b, dict) and b.get("type") == "child_database" and b.get("id"):
            t = (b.get("child_database") or {}).get("title")
            if isinstance(t, str) and t not in out:
                out[t] = b["id"]
    return out


def plain(rich) -> str:
    return "".join(x.get("plain_text", "") for x in rich or [] if isinstance(x, dict)).strip()


def root_in_search(o) -> str | None:
    """The "Pacenote" page at the top of the workspace among search results (another PC, or a lost credential)."""
    for r in (o or {}).get("results") or []:
        if not isinstance(r, dict) or r.get("object") != "page" or r.get("in_trash") or r.get("archived"):
            continue
        if (r.get("parent") or {}).get("type") != "workspace":
            continue
        title = next((plain(p.get("title")) for p in (r.get("properties") or {}).values()
                      if isinstance(p, dict) and p.get("type") == "title"), "")
        if title == ROOT_TITLE and r.get("id"):
            return r["id"]
    return None


# ---------------------------------------------------------------- Notion

class NotionError(Exception):
    def __init__(self, status: int):
        super().__init__(f"notion {status}")
        self.status = status


def _notion(method: str, path: str, token: str, body=None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    h = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}
    if data is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(NOTION + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise NotionError(e.code) from None


def setup(token: str, known_root: str | None, meetings_db: str = "", call=_notion) -> dict:
    """NotionWorkspaceSetup.run for Meetings: the root page (known, found or made), then the Meetings database under
    it (reused by title, else made). A database already chosen (`meetings_db`) is never replaced."""
    root = None
    if known_root:
        try:
            p = call("GET", f"/pages/{known_root}", token)
            if not p.get("in_trash") and not p.get("archived"):
                root = known_root
        except NotionError:
            root = None
    if not root:
        root = root_in_search(call("POST", "/search", token, {"query": ROOT_TITLE, "page_size": 20,
                                                             "filter": {"property": "object", "value": "page"}}))
    if not root:
        root = call("POST", "/pages", token, root_page_body()).get("id")
        if not root:
            raise NotionError(0)
    out = {"root": root, "meetings_db": meetings_db, "meetings_name": "", "made": False}
    if meetings_db:
        return out
    under = child_databases(call("GET", f"/blocks/{root}/children?page_size=100", token))
    ds = None
    if MEETINGS["title"] in under:
        ds = data_source_id(call("GET", f"/databases/{under[MEETINGS['title']]}", token))
    if not ds:
        ds = data_source_id(call("POST", "/databases", token, database_body(MEETINGS, root)))
        out["made"] = True
    if not ds:
        raise NotionError(0)
    out.update(meetings_db=ds, meetings_name=MEETINGS["title"])
    return out


def check_key(token: str, call=_notion) -> dict:
    try:
        me = call("GET", "/users/me", token)
    except NotionError as e:
        return {"ok": False, "error": "bad_key" if e.status in (401, 403) else "notion_error"}
    except OSError:
        return {"ok": False, "error": "offline"}
    bot = me.get("bot") or {}
    return {"ok": True, "workspace": bot.get("workspace_name") or me.get("name") or ""}


def databases(token: str, call=_notion, limit: int = 100) -> dict:
    """The data sources the token can see, newest edited first, titled (the Meetings database picker)."""
    out, cursor = [], None
    try:
        while len(out) < limit:
            body = {"filter": {"property": "object", "value": "data_source"}, "page_size": 100,
                    "sort": {"direction": "descending", "timestamp": "last_edited_time"}}
            if cursor:
                body["start_cursor"] = cursor
            r = call("POST", "/search", token, body)
            for o in r.get("results") or []:
                title = plain(o.get("title")) or plain((o.get("database_parent") or {}).get("title")) or "Untitled"
                if o.get("id"):
                    out.append({"id": o["id"], "title": title})
            cursor = r.get("next_cursor")
            if not r.get("has_more") or not cursor:
                break
    except NotionError as e:
        return {"ok": False, "error": "bad_key" if e.status in (401, 403) else "notion_error"}
    except OSError:
        return {"ok": False, "error": "offline"}
    return {"ok": True, "databases": out[:limit]}


# ---------------------------------------------------------------- the Pacenote server

def _access(srv, session, now: float, stale: bool = False) -> tuple[str | None, dict]:
    """A fresh access token of the Pacenote session, and what the answer must carry (a rotated session, or ended)."""
    s2, access, early = pn_account.refreshed(srv, session, now, stale)
    if early is not None:
        extra = {"ended": True} if early.get("ended") else {}
        return None, extra
    return access, {"session": s2} if s2 else {}


def connect(req: dict, srv, say, wait: float = WAIT_S, call=_notion, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    if not isinstance(req.get("session"), dict):
        return {"ok": False, "error": "sign_in"}
    access, extra = _access(srv, req["session"], now)
    if not access:
        return dict(extra, ok=False, error="sign_in")
    got: dict = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            kind, value = loopback(self.path)
            if kind == "bad":
                self.send_response(404)
                self.end_headers()
                return
            got["r"] = (kind, value)
            ok = kind == "handoff"
            body = ("<!doctype html><meta charset=utf-8><title>Pacenote</title><body style='font:16px system-ui;"
                    "margin:3em'>" + ("Pacenote is connected to Notion. You can close this tab and go back to Pacenote."
                                      if ok else "Notion did not connect. You can close this tab.") + "</body>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    rcv = HTTPServer(("127.0.0.1", 0), H)
    try:
        st, o, _ = srv.call("POST", START, {"port": rcv.server_address[1]}, token=access)
        url = authorize_url(o) if st == 200 else None
        if not url:
            return dict(extra, ok=False, error="server_off" if st == 503 else "server")
        say({"open": url})
        deadline = time.monotonic() + wait
        while "r" not in got:
            left = deadline - time.monotonic()
            if left <= 0:
                return dict(extra, ok=False, error="timeout")
            rcv.timeout = left
            rcv.handle_request()
    finally:
        rcv.server_close()
    kind, value = got["r"]
    if kind == "denied":
        return dict(extra, ok=False, error="denied")
    if kind != "handoff":
        return dict(extra, ok=False, error="exchange")
    st, pair, _ = srv.call("POST", CLAIM, {"handoff": value}, token=access)
    if st == 401 and shell_access.held(req["session"]):         # the token ran out while the browser was open
        access, extra = _access(srv, req["session"], now, stale=True)
        if not access:
            return dict(extra, ok=False, error="sign_in")
        st, pair, _ = srv.call("POST", CLAIM, {"handoff": value}, token=access)
    rec = record_from(pair, None, now) if st == 200 else None
    if rec is None:
        return dict(extra, ok=False, error="exchange")
    old = req.get("record") if isinstance(req.get("record"), dict) else {}
    if old.get("workspace_id") == rec["workspace_id"] and old.get("root_page_id"):
        rec["root_page_id"] = old["root_page_id"]
    out = dict(extra, ok=True, record=rec, workspace=rec["workspace_name"])
    try:
        made = setup(rec["access_token"], rec.get("root_page_id"), req.get("meetings_db") or "", call=call)
        rec["root_page_id"] = made["root"]
        out.update(meetings_db=made["meetings_db"], meetings_name=made["meetings_name"])
    except (NotionError, OSError):
        out["setup_error"] = "notion_error"     # the pair is kept; Settings offers to make the databases again
    return out


def token(req: dict, srv, call=_notion, now: float | None = None) -> dict:
    """The token a Notion step uses now (NotionOAuthCore.pick, NotionTokenCheck): the OAuth one, checked with one
    cheap call and refreshed through the server on 401, else the pasted key. {"ok", "token", "source", "record"?}."""
    now = time.time() if now is None else now
    rec = req.get("record") if isinstance(req.get("record"), dict) else None
    if rec and rec.get("access_token"):
        try:
            call("GET", "/users/me", rec["access_token"])
            return {"ok": True, "token": rec["access_token"], "source": "oauth"}
        except NotionError as e:
            if e.status != 401:
                return {"ok": False, "error": "notion_error"}
        except OSError:
            return {"ok": False, "error": "offline"}
        if not isinstance(req.get("session"), dict):
            return {"ok": False, "error": "sign_in"}
        access, extra = _access(srv, req["session"], now)
        if not access:
            return dict(extra, ok=False, error="sign_in")
        st, o, _ = srv.call("POST", REFRESH, {"refresh_token": rec.get("refresh_token", "")}, token=access)
        if reconnect_needed(st, o):
            return dict(extra, ok=False, error="reconnect")
        new = record_from(o, rec, now) if st == 200 else None
        if new is None:
            return dict(extra, ok=False, error="server")
        return dict(extra, ok=True, token=new["access_token"], source="oauth", record=new)
    key = clean_key(req.get("manual") or "")
    if key:
        return {"ok": True, "token": key, "source": "manual"}
    return {"ok": False, "error": "not_connected"}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    api = ""
    if "--api" in argv:
        i = argv.index("--api")
        api = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i:i + 2]
    cmd = argv[0] if argv else ""
    req = shell_access.read_request()

    def say(o):
        print(json.dumps(o), flush=True)

    if cmd in ("key", "databases"):
        tok = clean_key(req.get("token", "")) or (req.get("token") if req.get("oauth") else None)
        say({"ok": False, "error": "bad_format"} if not tok else check_key(tok) if cmd == "key" else databases(tok))
        return 0
    if cmd in ("connect", "token"):
        try:
            srv = pn_account.Server(api, "windows")
        except ValueError:
            srv = None
        try:
            if srv is None and (cmd == "connect" or (req.get("record") or {}).get("access_token")):
                say({"ok": False, "error": "no_server"} if cmd == "connect" else token(req, _NoServer()))
            else:
                say(connect(req, srv, say) if cmd == "connect" else token(req, srv))
        except pn_account.Offline:
            say({"ok": False, "error": "offline"})
        return 0
    print("usage: python -m livetips_m0.notion_link [--api <server>] connect|token|key|databases (JSON on stdin)",
          file=sys.stderr)
    return 2


class _NoServer:
    """A build without a Pacenote server: a token check still works, a refresh says so."""
    def call(self, *a, **k):
        raise pn_account.Offline("no server")


if __name__ == "__main__":
    sys.exit(main())
