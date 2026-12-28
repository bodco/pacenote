"""Prepare my call from the phone on Windows (parity H21 and H22, PB-453): the Mac's LiveTipsCore/PhonePrep.swift and
LiveTips/PhonePrepSync.swift in the core. The same routes, bodies and codes as the Mac, so the phone and the server
cannot tell which computer took a request.

    python -m livetips_m0.phone_prep --api <server> --app-version <v>     stdin {op, session, ...}, stdout one JSON

The shell (win/app/src-tauri/src/phoneprep.rs) drives one pass at a time, outside a call, signed in and only with Show
my calls on the phone on for this account:

    poll {state}                         GET /v1/prep-requests?pending; the next interval, the requests this PC may
                                         take (not seen in this run, not chosen for the server) and `server_preps`
    claim {id, event_key, state, events} POST .../claim {device}; when won, the event of the request (from the 7-day
                                         calendar read) as the prepare arguments, and the phone sheet's record before
    report {id, outcome, cause?, event_key?, sheet_before?}
                                         POST .../complete {ran_on, local_only} or .../failed {reason}, once more on no
                                         answer or a 5xx
    notices {server_preps, items}        no request: which Up next rows or call pages show "A preparation from the
                                         phone exists", with the address Open goes to

`state` is the shell's memory of this run ({seen, failures, poll_s, delay}), handed back on every answer. Nothing here
sends or logs a title, a link or a sheet: the request bodies hold ids and codes only, the log lines statuses only.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import calendar_share as CSH
from . import server_step as SS
from . import shell_access

OPS = ("poll", "claim", "report", "notices")

PENDING_PATH = "/v1/prep-requests?pending"


def claim_path(rid: str) -> str:
    return "/v1/prep-requests/" + rid + "/claim"


def complete_path(rid: str) -> str:
    return "/v1/prep-requests/" + rid + "/complete"


def failed_path(rid: str) -> str:
    return "/v1/prep-requests/" + rid + "/failed"


# ---------------------------------------------------------------- the cadence (PhonePrep.Cadence)

DEFAULT_POLL_S, MIN_POLL_S, MAX_POLL_S = 10, 5, 300
SLOW_S = 600                       # the feature off or an older server: one question in 10 minutes
ENV_NAME = "PN_PWA_MAC_POLL_S"
SEEN_CAP = 500


def poll_s(server: Any, env: Optional[str]) -> int:
    """The server's `poll_s` wins, then the environment, then 10 s; kept inside 5 to 300 s."""
    v = None
    if isinstance(server, (int, float)) and not isinstance(server, bool):
        v = int(server)
    elif env is not None:
        try:
            v = int(str(env).strip())
        except ValueError:
            v = None
    return min(MAX_POLL_S, max(MIN_POLL_S, DEFAULT_POLL_S if v is None else v))


def backoff(every: int, failures: int) -> int:
    s = every
    for _ in range(max(0, min(failures, 6))):
        s = min(MAX_POLL_S, s * 2)
    return s


def fresh_state(every: Optional[int] = None) -> dict:
    p = poll_s(None, os.environ.get(ENV_NAME)) if every is None else every
    return {"seen": [], "failures": 0, "poll_s": p, "delay": p}


def state_of(v: Any) -> dict:
    """The shell's state, made safe (an older or broken one starts fresh)."""
    s = fresh_state()
    if isinstance(v, dict):
        if isinstance(v.get("seen"), list):
            s["seen"] = [x for x in v["seen"] if isinstance(x, str)][-SEEN_CAP:]
        for k in ("failures", "poll_s", "delay"):
            if isinstance(v.get(k), int) and not isinstance(v.get(k), bool) and v[k] >= 0:
                s[k] = v[k]
    return s


def may_poll(call_on: bool, signed_in: bool, device_id: Any, phone_on: bool) -> bool:
    """Never in a live call, never signed out, never without a device id to claim with, and on Windows never with Show
    my calls on the phone off (nothing of this account is on the phone to ask for)."""
    return not call_on and signed_in and isinstance(device_id, str) and bool(device_id) and phone_on


# ---------------------------------------------------------------- what the server says (PhonePrep.parse)

def _obj(body: Any) -> Any:
    if isinstance(body, (bytes, bytearray)):
        try:
            return json.loads(body or b"null")
        except ValueError:
            return None
    return body


def parse(status: Optional[int], body: Any) -> dict:
    """{"kind": "requests", "items": [{id, event_key, chosen_server}], "poll_s"} or {"kind": "off" | "not_there" |
    "trouble"}."""
    if status is None:
        return {"kind": "trouble"}
    if status in (404, 405, 501, 503):
        return {"kind": "not_there"}
    if not 200 <= status < 300:
        return {"kind": "trouble"}
    o = _obj(body)
    if not isinstance(o, dict):
        return {"kind": "trouble"}
    if o.get("enabled") is False:
        return {"kind": "off"}
    out, seen = [], set()
    for r in o.get("items") if isinstance(o.get("items"), list) else []:
        if not isinstance(r, dict):
            continue
        rid, key = r.get("id"), r.get("event_key")
        if not isinstance(rid, str) or not rid or len(rid) > 80 or "/" in rid or "?" in rid:
            continue
        if not isinstance(key, str) or not key:
            continue
        if isinstance(r.get("kind"), str) and r["kind"] != "sheet":
            continue                                   # only the Meeting Sheet is asked for (P3)
        if rid in seen:
            continue
        seen.add(rid)
        out.append({"id": rid, "event_key": key, "chosen_server": r.get("state") == "running_server"})
    p = o.get("poll_s")
    return {"kind": "requests", "items": out, "poll_s": int(p) if isinstance(p, (int, float)) and not isinstance(p, bool) else None}


EVENT_KEY = re.compile(r"^[0-9a-f]{64}$")


def is_event_key(s: Any) -> bool:
    return isinstance(s, str) and bool(EVENT_KEY.match(s))


def call_id_of(s: Any) -> Optional[str]:
    if not isinstance(s, str):
        return None
    try:
        return str(uuid.UUID(s)) if len(s) == 36 else None
    except ValueError:
        return None


def parse_time(s: Any) -> Optional[_dt.datetime]:
    """A time as the server writes it (Z, +00:00, a fraction) or as a sheet keeps it (also a bare date); the fraction
    is dropped. None for anything else. One parser for both sides of `notice_shows`."""
    if not isinstance(s, str) or not s.strip():
        return None
    t = re.sub(r"\.\d+", "", s.strip(), count=1)
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        if len(t) == 10:
            d = _dt.datetime.strptime(t, "%Y-%m-%d")
        else:
            d = _dt.datetime.fromisoformat(t)
    except ValueError:
        return None
    return d.replace(tzinfo=_dt.timezone.utc) if d.tzinfo is None else d


def parse_server_preps(status: Optional[int], body: Any) -> List[dict]:
    """PB-365 (P4): the server's own preparations from the pending answer, ids and a time only. None for a status that
    is not 2xx, the feature off, the P4 switch said off, a broken answer, or an entry without a well-formed id."""
    if status is None or not 200 <= status < 300:
        return []
    o = _obj(body)
    if not isinstance(o, dict) or o.get("enabled") is False or o.get("server_prep_enabled") is False:
        return []
    out = []
    for r in o.get("server_preps") if isinstance(o.get("server_preps"), list) else []:
        if not isinstance(r, dict):
            continue
        key = r.get("event_key") if is_event_key(r.get("event_key")) else None
        call = call_id_of(r.get("call_id"))
        if key is None and call is None:
            continue
        made = parse_time(r.get("made_at"))
        out.append({"event_key": key, "call_id": call, "made_at": made.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if made else None})
    return out


def notice_shows(prep: dict, own: Optional[_dt.datetime]) -> bool:
    """4.4 step 8: shown until this computer has a preparation of its own made at or after the server's one. Without
    the server's time, an own preparation wins; with no own one, show."""
    if own is None:
        return True
    made = parse_time(prep.get("made_at"))
    if made is None:
        return False
    return own < made


def open_url(base: str, prep: dict) -> Optional[str]:
    """The phone app's page of that call or event (`<server>/m/#/call/<id>`, `#/event/<key>`), a call's id first."""
    if not isinstance(base, str) or not (base.startswith("https://") or base.startswith("http://")):
        return None
    b = base.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    call = call_id_of(prep.get("call_id"))
    if call:
        return b + "/m/#/call/" + call
    if is_event_key(prep.get("event_key")):
        return b + "/m/#/event/" + prep["event_key"]
    return None


def sheet_time(raw: Any) -> Optional[_dt.datetime]:
    """When an own sheet (`.sheet.json`) was last built or refreshed; None when unreadable."""
    o = _obj(raw)
    if not isinstance(o, dict):
        return None
    return parse_time(o.get("refreshed_at")) or parse_time(o.get("built_at"))


# ---------------------------------------------------------------- the codes and bodies (the only fields that leave)

FAILURES = ("needs_setup", "no_credit", "busy", "not_signed_in", "error")
# prepfail causes (PB-192) as the phone's codes: the AI out first, then a missing route, key or Claude Code, else error.
# prepfail's `not_signed_in` is Claude Code signed out (a setup), not the Pacenote account.
SETUP_CAUSES = ("no_key", "bad_key", "no_openai_key", "no_gemini_key", "no_claude_code", "no_codex", "not_signed_in",
                "no_project", "no_ai")


def failure_of(cause: Any) -> str:
    if cause == "busy":
        return "busy"
    if cause == "account_signed_out":
        return "not_signed_in"
    if cause == "quota":
        return "no_credit"
    if cause in SETUP_CAUSES:
        return "needs_setup"
    return "error"


def claim_of(status: Optional[int]) -> str:
    """2xx won; 4xx other than 401, 408, 429 lost (quietly); no answer, 5xx, 401, 408, 429 not decided."""
    if status is None:
        return "unreachable"
    if 200 <= status < 300:
        return "won"
    if 400 <= status < 500 and status not in (401, 408, 429):
        return "lost"
    return "unreachable"


def _json(o: dict) -> bytes:
    return json.dumps(o, sort_keys=True, separators=(",", ":")).encode("utf-8")


def claim_body(device_id: str) -> bytes:
    return _json({"device": device_id})


# The server's CompleteIn takes `ran_on: "mac"` only (pwa_prep.py); a PC says the same until the server adds its own value.
RAN_ON = "mac"


def complete_body(local_only: bool) -> bytes:
    return _json({"ran_on": RAN_ON, "local_only": bool(local_only)})


def failed_body(code: str) -> bytes:
    return _json({"reason": code if code in FAILURES else "error"})


def local_only(project_goes: bool, has_project_id: bool, phone_on: bool) -> bool:
    """4.4 step 5: nothing was uploaded when the event's project does not go (no project, Sync off, private by default),
    the server gave it no id, or Show on my phone is off. Windows uploads every project's sheet as M1 (calendar_share)."""
    if not project_goes or not has_project_id:
        return True
    return not phone_on


def report(send: Callable[[str, str, Optional[bytes]], Any], path: str, body: bytes, what: str) -> List[str]:
    """complete or failed: no answer or a 5xx is sent once more; a 4xx is the server's answer. The log has statuses."""
    log = []
    for _ in range(2):
        code = send("POST", path, body)
        if code is not None and 200 <= code < 300:
            return log
        log.append(what + " " + (str(code) if code is not None else "no network"))
        if code is not None and code < 500:
            return log
    return log


# ---------------------------------------------------------------- the steps

def _sender(api) -> Callable[[str, str, Optional[bytes]], Optional[int]]:
    from . import call_sync as CS

    def send(method: str, path: str, body: Optional[bytes]) -> Optional[int]:
        try:
            code, _ = api.call(method, path, body)
            return code
        except CS.Offline:
            return None
    return send


def poll(api, req: dict) -> dict:
    from . import call_sync as CS
    s = state_of(req.get("state"))
    try:
        code, d = api.call("GET", PENDING_PATH)
    except CS.Offline:
        code, d = None, b""
    a = parse(code, d)
    preps: List[dict] = []
    log = []
    cands: List[dict] = []
    if a["kind"] in ("off", "not_there"):
        s["failures"], s["delay"] = 0, SLOW_S
        if code != 200:
            log.append(f"poll {code}")
    elif a["kind"] == "trouble":
        s["failures"] += 1
        s["delay"] = backoff(s["poll_s"], s["failures"])
        log.append("poll " + (str(code) if code is not None else "no network"))
        return {"ok": True, "state": s, "candidates": [], "server_preps": None, "log": log}   # None: keep what was known
    else:
        s["failures"] = 0
        s["poll_s"] = poll_s(a["poll_s"], os.environ.get(ENV_NAME))
        s["delay"] = s["poll_s"]
        preps = parse_server_preps(code, d)
        # PB-365: a request the person chose the server for is never claimed (nor marked seen)
        cands = [{"id": r["id"], "event_key": r["event_key"]} for r in a["items"] if r["id"] not in s["seen"] and not r["chosen_server"]]
    return {"ok": True, "state": s, "candidates": cands, "server_preps": preps, "log": log}


def _user_id(api, session: Any) -> str:
    """The account's user id as the phone calendar upload keys events by it (GET /v1/me, calendar_share.step), the
    saved session's only when the server cannot say; "" when neither."""
    from . import call_sync as CS
    try:
        me = SS.get_json(api, "/v1/me")
        u = (((me or {}).get("user") or {}).get("id") or "") if isinstance(me, dict) else ""
    except (SS.StepError, CS.Offline, CS.ServerError):
        u = ""
    if isinstance(u, str) and u:
        return u
    u = (session or {}).get("user_id") if isinstance(session, dict) else None
    return u if isinstance(u, str) else ""


def languages(project: Any) -> List[str]:
    """The current project's call languages (projects.json defaultLanguage, the first is the main one)."""
    v = (project or {}).get("defaultLanguage") if isinstance(project, dict) else None
    return [x.strip().lower() for x in str(v or "").split(",") if x.strip()]


def find_event(rows: Any, key: str, user_id: str) -> Optional[dict]:
    """The calendar row of a request, by the key the phone knows it by (the phone calendar upload's event key)."""
    for e in map(CSH.source, rows if isinstance(rows, list) else []):
        if e and e["uid"] and CSH.event_key(user_id, e["uid"], e["start"]) == key:
            return e
    return None


def prepare_args(e: dict, row: Optional[dict] = None, langs: Optional[List[str]] = None) -> dict:
    """The shell's prepare arguments of an event, as Start call would give them: the title, the local start (where
    Prepare and the phone sheet upload look for the sheet) and the calendar event."""
    ev = {"start": CSH.iso(e["start"]), "end": CSH.iso(e["end"])}
    rid = (row or {}).get("id") if isinstance(row, dict) else None
    ev["id"] = rid if isinstance(rid, str) and rid else e["uid"]
    out = {"title": e["title"], "when": e["start"].astimezone().strftime("%Y-%m-%dT%H:%M"), "event": ev, "mode": "quick"}
    if langs:
        out["languages"] = langs
    return out


def claim(api, req: dict, path: Optional[Path] = None, data: Optional[Path] = None) -> dict:
    s = state_of(req.get("state"))
    session = req.get("session") if isinstance(req.get("session"), dict) else {}
    device = session.get("device_id")
    rid, key = req.get("id"), req.get("event_key")
    if not isinstance(rid, str) or not rid or "/" in rid or "?" in rid or not isinstance(key, str):
        return {"ok": False, "error": "bad request", "state": s}
    if not isinstance(device, str) or not device:
        return {"ok": True, "claim": "none", "state": s}
    code = _sender(api)("POST", claim_path(rid), claim_body(device))
    c = claim_of(code)
    if c == "unreachable":
        return {"ok": True, "claim": c, "state": s, "log": ["claim " + (str(code) if code is not None else "no network")]}
    s["seen"] = (s["seen"] + [rid])[-SEEN_CAP:]
    if c == "lost":
        return {"ok": True, "claim": c, "state": s, "log": [f"claim {code}"]}
    uid = _user_id(api, session)
    rows = req.get("events")
    e = find_event(rows, key, uid) if uid else None
    row = None
    if e:
        row = next((r for r in rows if isinstance(r, dict) and (r.get("uid") or r.get("id")) == e["uid"]), None)
    st = CSH.load(path)
    me = CSH.owner(session.get("email"))
    before = CSH.phone_state(st, me)["sheets"].get(key) if me else None
    langs = languages(CSH.current_project(data)) if (e and data) else []
    return {"ok": True, "claim": c, "state": s, "args": prepare_args(e, row, langs) if e else None, "sheet_before": before}


def outcome_code(api, req: dict, path: Optional[Path], data: Optional[Path]) -> tuple:
    """(None, local_only) for a complete, else (code, None)."""
    out = req.get("outcome")
    if out == "busy":
        return "busy", None
    if out == "no_event":
        return "error", None
    if out != "prepared":
        return failure_of(req.get("cause")), None
    session = req.get("session") if isinstance(req.get("session"), dict) else {}
    st = CSH.load(path)
    me = CSH.owner(session.get("email"))
    on = CSH.phone_enabled(st, me)
    project = CSH.current_project(data) if data else None
    goes = isinstance(project, dict) and CSH.project_goes(CSH.CSY.project_syncs(project), project.get("privateByDefault") is True)
    pid = CSH.project_of(api, project, SS.get_json(api, "/v1/me"), data) if goes else None
    local = local_only(goes, pid is not None, on)
    if not local:
        # the new sheet is on the server (its record changed), or the preparation did not reach the phone
        now = CSH.phone_state(st, me)["sheets"].get(str(req.get("event_key") or ""))
        if now is None or now == req.get("sheet_before"):
            return "error", None
    return None, local


def report_step(api, req: dict, path: Optional[Path] = None, data: Optional[Path] = None) -> dict:
    rid = req.get("id")
    if not isinstance(rid, str) or not rid or "/" in rid or "?" in rid:
        return {"ok": False, "error": "bad request"}
    code, local = outcome_code(api, req, path, data)
    send = _sender(api)
    if code is None:
        log = report(send, complete_path(rid), complete_body(bool(local)), "complete")
        return {"ok": True, "sent": "complete", "local_only": bool(local), "log": log}
    log = report(send, failed_path(rid), failed_body(code), "failed")
    return {"ok": True, "sent": "failed", "code": code, "log": log}


def own_time(root: str, title: str, start: Optional[_dt.datetime]) -> Optional[_dt.datetime]:
    """When this computer's own sheet of that call was last built or refreshed (found as Prepare finds it)."""
    if not root or not title or start is None:
        return None
    from . import sheetcall
    p = sheetcall.find(root, title, start.astimezone().strftime("%Y-%m-%d"))
    if not p:
        return None
    try:
        return sheet_time(Path(p).read_bytes())
    except OSError:
        return None


def notices(api, req: dict, base: str, data: Optional[Path] = None) -> dict:
    preps = [p for p in req.get("server_preps") or [] if isinstance(p, dict)]
    if not preps:
        return {"ok": True, "notices": {}}
    session = req.get("session") if isinstance(req.get("session"), dict) else {}
    uid = _user_id(api, session)
    project = CSH.current_project(data) if data else None
    root = str((project or {}).get("root") or "")
    out: Dict[str, str] = {}
    for it in req.get("items") or []:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            continue
        start = CSH._date(it.get("start"))
        key = CSH.event_key(uid, it["uid"], start) if uid and isinstance(it.get("uid"), str) and it["uid"] and start else None
        call = call_id_of(it.get("call_id"))
        mine = [p for p in preps if (key and p.get("event_key") == key) or (call and p.get("call_id") == call)]
        if not mine:
            continue
        own = own_time(root, str(it.get("title") or ""), start)
        p = next((p for p in mine if notice_shows(p, own)), None)
        u = open_url(base, p) if p else None
        if u:
            out[it["id"]] = u
    return {"ok": True, "notices": out}


def step(api, req: dict, base: str = "", path: Optional[Path] = None) -> dict:
    data = path.parent if path else Path(os.environ.get("LT_SUPPORT_DIR") or ".")       # as calendar_share.step
    op = req.get("op")
    if op == "poll":
        return poll(api, req)
    if op == "claim":
        return claim(api, req, path, data)
    if op == "report":
        return report_step(api, req, path, data)
    if op == "notices":
        return notices(api, req, base, data)
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.phone_prep")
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
        out = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r, a.api))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
