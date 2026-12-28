"""W15 (parity C10): call sync to the Pacenote server for the Windows client, in the core.

A port of the Mac's pure rules (`LiveTipsCore/CallSyncCore.swift`, enum CallSync) and of the request flow of its
service (`LiveTips/CallSyncService.swift`: sync, run, push, projectID, deleteFromServer). The shell keeps the session in
Credential Manager and runs this module; nothing here stores a secret.

What a call sends (D27): metadata, the call notes as the summary, decisions, tasks, risks, the Meeting Sheet (by the
PB-37 allowlist), the consent record and the call's numbers. Never audio, video, the transcript, speaker names from the
transcript, participants' emails or tip texts. The PC stays the source of truth: every request replaces the server's
copy, and a part is sent again only when its body changed (SHA-256 of the body, kept in `<stem>.sync.json`).

The state file is the Mac's (`CallSync.State`, the same keys), so a project folder shared by a Mac and this PC keeps one
state per call. A state file that is there but cannot be read or decoded is never written over and nothing is sent
(PB-164). Unknown keys in it are kept.

Requests (base URL = the line's server; headers: Accept and Content-Type application/json, `Pacenote-Problems: 2`,
`Authorization: Bearer <access>`, `User-Agent: Pacenote-Windows/<version>`):
  POST /v1/auth/refresh                          {"refresh_token"} -> new token pair (the session to save comes back)
  GET  /v1/me                                    the call's organization (D36) and its private-calls policy
  POST /v1/projects                              {"name", "local_slug", "org_id"?, "org_project_id"?} -> {"id"}, once
                                                 per account, organization, slug and link (<data>/server-projects.json)
  PUT  /v1/calls/{client_call_id}                the call row (callBody) -> {"id", "version"}
  PUT  /v1/calls/{id}/{part}[?org_id=]           summary, decisions, tasks, risks, sheet (only the changed ones, in
                                                 that order); item parts answer {"count", "items": [{"id", "rev"}]}
  GET  /v1/calls/{id}[?org_id=]                  after an item answer ahead of the rev sent: whose values the server has
  DELETE /v1/calls/{id}[?org_id=]                "Delete from server" (op remove)
A 401 gets one token refresh and one retry. Answers (CallSync.outcome): 200/201 ok; 410 deleted on another device
(marked, never re-sent by itself); 409 "another organization" goes home; 422 "private calls are off" holds the call,
any other 422 on the call row forgets the project id; 404 on a part forgets the server copy (sent anew next time);
404/405 on risks skips the part quietly; 426 "Update Pacenote"; 0, 408, 429, 5xx wait for the next time; 402 storage
quota says so. There is no If-Match: the call's `version` is kept but never sent (as on the Mac), so no 412.

Left out (Windows does not have the data or the service yet; Swift refs are CallSyncService.swift unless named):
  - assets: recording and transcript links in Google Drive (CallSyncCore 625-642, service 705-706; RecordingMeta and
    DriveTranscriptMeta, no Drive upload on Windows). Never sent, so a copy the Mac sent is kept on the server.
  - sales: the scorecard part (CallSyncCore 463-472, SalesScore.teamBody, service 709-711); no Python teamBody yet.
  - analysis part: PUT/DELETE /v1/calls/{id}/analysis by CallAnalysisRevoke (service 736-766), with the lead-view
    policy, epoch, evidence notice and presets. The state's analysis* keys are kept as they are.
  - series_key: TeamCalls.seriesKey needs the per-user salt in the Mac Keychain (service 388-400); never sent.
  - talk share comes from call_stats.metrics (the Mac's CallMetrics) with the transcript's "me" label.
  - the project move (783-821), the deletion ledger gate (CallWriteGate, PB-6), the wiped-files rule of M2/M3
    (448-452): the shell decides when to call `sync`.
The pull of changes made on the phone or by a colleague (/v1/sync, CallPullCore) and the launch sweep of the last 30
days (102-148) are `livetips_m0.call_pull`.
  - Notion and HubSpot: nothing in the sync itself uses them (a task's notion_url goes only when the register has it).

  python -m livetips_m0.call_sync status --file <transcript>
  python -m livetips_m0.call_sync sync   --file <transcript> --api <server> [--app-version V]   (stdin: request JSON)
  python -m livetips_m0.call_sync skip   --file <transcript> [--allow]
  python -m livetips_m0.call_sync remove --file <transcript> --api <server>                     (stdin: request JSON)
  python -m livetips_m0.call_sync project --slug <project> [--on | --off]   the project's "Sync to Pacenote server"
  python -m livetips_m0.call_sync event  --file <transcript>     (stdin: {"event": {"uid", "start_ms"}}, PB-388: kept at
                                                                  the call's start, no session, nothing sent)
`--slug` with status and sync names the call's project in <data>/projects.json (status then says `syncs`, sync takes
the project's entry from there when the request has none).
stdin for sync and remove: {"session": {...}, "project": {<projects.json entry>}, "meta": {...}?, "me_label": "Me"?,
"my_name": ""?, "device_name": ""?, "sx3": false?, "event": {"uid", "start_ms"}?}. Data folder: LT_SUPPORT_DIR. Prints one
JSON line. PB-388: `event` is the calendar event the call was started from; its uid and start stay in the state's meta
and only its `event_key` (calendar_share.event_key, the key the phone calendar upload makes) goes with the call row.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import call_layout, call_lists, call_stats, commitments, filelock
from . import pn_account, shell_access

PROBLEMS_HEADER = ("Pacenote-Problems", "2")
UPDATE_REQUIRED_TEXT = "Update Pacenote"
ITEM_PARTS = ("decisions", "tasks", "risks")
TEXTS = {   # app/Resources/i18n/en.json, so a state the Mac reads shows the same words
    "private_off": "Not synced: private calls are off in {org}. Turn Private off or keep this call off the server.",
    "quota": "server storage is full (plan limit {limit} MB)",
    "not_on_org_project": "you are not on the organization project this project is linked to. Ask its owner to add you, "
                          "or unlink it in Settings > Projects > Organization",
    "owner_other": "this call belongs to another Pacenote account that was signed in on this co"
                   "mputer. Sign in with that account to sync it.",
}


# MARK: JSON and hashes as the Mac makes them

def _norm(o: Any) -> Any:
    """NSNumber writes a whole double as an integer (1.0 -> 1)."""
    if isinstance(o, bool) or o is None:
        return o
    if isinstance(o, float):
        return int(o) if math.isfinite(o) and o == int(o) else o
    if isinstance(o, dict):
        return {str(k): _norm(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_norm(v) for v in o]
    return o


def json_bytes(o: Any) -> bytes:
    """CallSync.json: JSONSerialization with sortedKeys and withoutEscapingSlashes: compact, keys sorted, UTF-8 as is."""
    return json.dumps(_norm(o), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def hash_of(d: bytes) -> str:
    return hashlib.sha256(d).hexdigest()


def iso(ts: float) -> str:
    """ISO8601DateFormatter with withInternetDateTime: UTC, whole seconds."""
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: Any) -> Optional[float]:
    if not isinstance(s, str) or not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# MARK: the state, <stem>.sync.json (CallSync.State)

def new_state() -> dict:
    return {"schema": 1, "callID": "", "clientCallID": "", "version": "", "hashes": {}, "meta": {}, "skip": False,
            "deletedElsewhere": False, "removed": False, "error": "", "syncedAt": None, "orgID": "", "ownerID": "", "isPrivate": False,
            "serverPrivate": False, "items": {}, "analysisRev": None, "analysisEpoch": None, "analysisPrivate": False,
            "analysisHeld": None, "analysisScoresOnly": False, "analysisRefusedRun": None}


STR_KEYS = ("callID", "clientCallID", "version", "error", "orgID", "ownerID")
BOOL_KEYS = ("skip", "deletedElsewhere", "removed", "isPrivate", "serverPrivate", "analysisPrivate", "analysisScoresOnly")
OPT_INT = ("analysisRev", "analysisEpoch")
OPT_STR = ("analysisHeld", "analysisRefusedRun")


def decode_state(o: dict) -> dict:
    """State.init(from:): every key may be missing or of the wrong type (then its default); unknown keys are kept."""
    st = dict(o)
    st.update({k: v for k, v in new_state().items() if k not in o})
    for k in STR_KEYS:
        st[k] = o[k] if isinstance(o.get(k), str) else ""
    for k in BOOL_KEYS:
        st[k] = o[k] if isinstance(o.get(k), bool) else False
    for k in OPT_INT:
        st[k] = o[k] if isinstance(o.get(k), int) and not isinstance(o.get(k), bool) else None
    for k in OPT_STR:
        st[k] = o[k] if isinstance(o.get(k), str) else None
    st["schema"] = o["schema"] if isinstance(o.get("schema"), int) and not isinstance(o.get("schema"), bool) else 1
    for k in ("hashes", "meta"):
        v = o.get(k)
        st[k] = dict(v) if isinstance(v, dict) and all(isinstance(x, str) for x in v.values()) else {}
    st["syncedAt"] = o["syncedAt"] if parse_iso(o.get("syncedAt")) is not None else None
    items = {}
    if isinstance(o.get("items"), dict):
        for part, refs in o["items"].items():
            if not isinstance(refs, dict):
                items = {}
                break
            items[part] = {k: r for k, r in refs.items() if isinstance(r, dict) and isinstance(r.get("id"), str)}
    st["items"] = items
    return st


def read_state(path) -> Tuple[str, Optional[dict], bool]:
    """State.readTelling: ("missing" | "state" | "failed", state, damaged). Missing only when the file is not there;
    a file there that cannot be read now (a cloud folder syncing it, no permission) or does not decode is failed."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return "missing", None, False
    except OSError:
        return "failed", None, False
    try:
        o = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return "failed", None, True
    if not isinstance(o, dict):
        return "failed", None, True
    return "state", decode_state(o), False


def load_state(path) -> Optional[dict]:
    kind, st, _ = read_state(path)
    return st if kind == "state" else None


def save_state(st: dict, path) -> bool:
    """State.save: pretty, keys sorted, written atomically. nil values are left out, as the Swift encoder does."""
    out = {k: v for k, v in st.items() if v is not None}
    p = Path(path)
    tmp = p.with_name(p.name + ".{}.tmp".format(os.getpid()))
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(_norm(out), indent=2, sort_keys=True, ensure_ascii=False))
        call_layout.replace_service(tmp, p)             # M3's copy is read-only, and Windows never replaces such a file
        return True
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return False


def forget_analysis_server(st: dict) -> None:
    st.update(analysisRev=None, analysisEpoch=None, analysisHeld=None, analysisScoresOnly=False, analysisRefusedRun=None)


def keeping_user_choices(st: dict, latest: Optional[dict]) -> dict:
    """The PM's own choices made while a sync waited (Private, Don't sync) and the call's details come from disk."""
    if latest is None:
        return st
    o = copy.deepcopy(st)
    if o["isPrivate"] != latest["isPrivate"]:
        o["isPrivate"] = latest["isPrivate"]
        if not latest["isPrivate"] and "private" in o["error"].lower():
            o["error"] = ""
    o["skip"] = latest["skip"]
    o["ownerID"] = o["ownerID"] or latest["ownerID"]
    m = dict(o["meta"])
    m.update(latest["meta"])        # the disk wins
    o["meta"] = m
    return o


def update(path, change: Callable[[dict], None]) -> Tuple[Optional[dict], Optional[dict]]:
    """CallSync.update: (saved, on disk). An unreadable state is never replaced by a blank one."""
    kind, disk, _ = read_state(path)
    if kind == "failed":
        return None, None
    st = copy.deepcopy(disk) if disk is not None else new_state()
    change(st)
    return (st, st) if save_state(st, path) else (None, disk)


def commit(st: dict, path, started: dict) -> Tuple[Optional[dict], bool]:
    """CallSync.commit: the sync's state with the PM's latest choices; (saved, choices changed meanwhile)."""
    kind, latest, _ = read_state(path)
    if kind == "failed":
        return None, False
    merged = keeping_user_choices(st, latest)
    changed = merged["isPrivate"] != started["isPrivate"] or merged["skip"] != started["skip"]
    return (merged if save_state(merged, path) else None), changed


def may_keep_sending(path, is_private: bool) -> bool:
    kind, s, _ = read_state(path)
    if kind == "failed":
        return False
    if kind == "missing":
        return True
    return not s["skip"] and not s["removed"] and not s["deletedElsewhere"] and s["isPrivate"] == is_private


# MARK: items with stable ids (B6b contract 9)

def item_key(text: str) -> str:
    return " ".join((text or "").lower().split())


def with_ids(rows: List[dict], part: str, state: dict, new_id: Callable[[], str] = lambda: str(uuid.uuid4())) -> List[dict]:
    known = state["items"].get(part) or {}
    seen: Dict[str, int] = {}
    out = []
    for r in rows:
        o = dict(r)
        base = item_key(r.get("text") if isinstance(r.get("text"), str) else "")
        seen[base] = seen.get(base, 0) + 1
        key = base + "#{}".format(seen[base]) if seen[base] > 1 else base
        o["id"] = (known.get(key) or {}).get("id") or new_id()
        o["_key"] = key
        out.append(o)
    return out


def strip_keys(rows: List[dict]) -> List[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]


def with_revs(rows: List[dict], part: str, state: dict) -> List[dict]:
    known = state["items"].get(part) or {}
    out = []
    for r in rows:
        key = r.get("_key") if isinstance(r.get("_key"), str) else ""
        mine = r.get("_mine") is True
        o = strip_keys([r])[0]
        ref = known.get(key) or {}
        rev = ref.get("rev")
        if isinstance(rev, int) and rev >= 1:
            o["rev"] = rev
        if part != "tasks" and ref.get("status"):
            o["status"] = ref["status"]
        if part == "tasks" and mine and ref.get("assignee"):
            o["assignee"] = ref["assignee"]
        out.append(o)
    return out


def remember_items(rows: List[dict], part: str, response: bytes, state: dict) -> bool:
    """Each sent item's id and rev. The server answers its own rev whether it took these values or kept a newer change
    (the phone, a colleague), so an answer ahead of the rev sent keeps the rev sent and gives True: the caller reads the
    call again (adopt_confirmed). As CallSync.rememberItems (PB-321)."""
    try:
        o = json.loads(response.decode("utf-8")) if response else {}
    except (ValueError, UnicodeDecodeError):
        o = {}
    revs = {}
    for i in (o.get("items") if isinstance(o, dict) and isinstance(o.get("items"), list) else []):
        if isinstance(i, dict) and isinstance(i.get("id"), str) and isinstance(i.get("rev"), int) and not isinstance(i.get("rev"), bool):
            revs[i["id"].lower()] = i["rev"]
    old = state["items"].get(part) or {}
    nxt, ahead = {}, False
    for r in rows:
        key, rid = r.get("_key"), r.get("id")
        if not isinstance(key, str) or not isinstance(rid, str):
            continue
        prev = old.get(key) or {}
        same = prev.get("id") == rid
        ref = {"id": rid}
        rev = revs.get(rid.lower(), prev.get("rev") if same else None)
        had = prev.get("rev") if same else None
        if isinstance(had, int) and isinstance(rev, int) and rev > had:
            rev, ahead = had, True
        if rev is not None:
            ref["rev"] = rev
        for k in ("status", "assignee"):
            if same and prev.get(k) is not None:
                ref[k] = prev[k]
        nxt[key] = ref
    if nxt:
        state["items"][part] = nxt
    else:
        state["items"].pop(part, None)
    return ahead


# the server's status of an item sent without one (calls.py Decision, Risk, Task)
_STATUS = {"decisions": "made", "risks": "open", "tasks": "open"}
_WHO = {"decisions": "made_by", "risks": "said_by", "tasks": "assignee"}


def _signature(part: str, o: dict) -> tuple:
    due = str(o.get("due_date") or "")[:10] if part == "tasks" else ""
    return (str(o.get("text") or "").strip(), o.get("status") or _STATUS[part],
            str(o.get(_WHO[part]) or "").strip().lower(), due)


def adopt_confirmed(sent: List[dict], part: str, call: dict, state: dict) -> None:
    """After an answer ahead: an item the server holds exactly as sent takes the server's rev. Any other one was changed
    on the phone or by a colleague and keeps the old rev, so the next send never writes over that change."""
    remote = {str(i.get("id")).lower(): i for i in (call.get(part) or []) if isinstance(i, dict)}
    mine = {str(r.get("id")).lower(): r for r in sent}
    for ref in (state["items"].get(part) or {}).values():
        i = str(ref.get("id")).lower()
        there, r = remote.get(i), mine.get(i)
        if there and r and isinstance(there.get("rev"), int) and _signature(part, there) == _signature(part, r):
            ref["rev"] = there["rev"]


# MARK: paths and ids

def stem(t: str) -> str:
    t = str(t)
    return t[:-3] if t.endswith(".md") else t


def state_path(t) -> Path:
    return call_layout.sidecar(stem(t), ".sync.json")


def sheet_path(t) -> Path:
    return call_layout.sidecar(stem(t), ".sheet.json")


def inbox_path(t) -> Path:
    return call_layout.sidecar(stem(t), ".inbox.jsonl")


def sheet_check_path(t) -> Path:
    return call_layout.sidecar(stem(t), ".sheet-check.json")


def _ascii_safe(s: str, repl: str) -> str:
    return "".join(ch if (ch.isascii() and ch.isalnum()) or ch in "._-" else repl for ch in s)


def client_call_id(device: str, transcript: str) -> str:
    """"<device>-<file stem>": the same call from two computers stays two calls, a repeat from one stays one."""
    base = os.path.basename(stem(transcript).replace("\\", "/"))
    return _ascii_safe(device[:36] + "-" + base, "_")[:200]


def local_slug(slug: str) -> str:
    s = _ascii_safe(slug or "", "-")
    return (s or "project")[:100]


def duration_s(recorded_seconds: Optional[float], minutes: Optional[float], start: float, end: Optional[float]) -> int:
    if recorded_seconds is not None:
        return int(math.floor(recorded_seconds + 0.5))
    if minutes is not None:
        return int(minutes * 60)
    return int(end - start) if end is not None else 0


def org_query(org_id: str) -> str:
    return "?org_id=" + org_id if re.fullmatch(r"[0-9A-Fa-f-]{36}", org_id or "") else ""


def project_body(name: str, slug: str, org_id: str, org_project_id: Optional[str]) -> dict:
    o = {"name": (name or "")[:200], "local_slug": local_slug(slug)}
    if org_id:
        o["org_id"] = org_id
    if org_project_id is not None:
        o["org_project_id"] = org_project_id or None
    return o


def project_key(email: str, org_id: str, personal: bool, slug: str, link: str) -> str:
    return (email if personal or not org_id else email + "|" + org_id) + "|" + local_slug(slug) + ("|" + link if link else "")


def not_on_org_project(status: int, problem: str) -> bool:
    p = (problem or "").lower()
    return status == 422 and "invalid fields" in p and "org_project_id" in p


def private_refused(status: int, problem: str) -> bool:
    return status == 422 and "private calls are off" in (problem or "").lower()


def part_missing(name: str, status: int) -> bool:
    """A server without the risks (before 0.4.0), sales or analysis part answers 404 or 405: skipped quietly."""
    return name in ("risks", "sales", "analysis") and status in (404, 405)


# MARK: the bodies

EVENT_KEYS = ("event_uid", "event_start")     # PB-388: the call's calendar event in the state's meta, this PC only
_KEY = re.compile(r"[0-9a-f]{64}")


def event_meta(ev: Any) -> dict:
    """PB-388: what a call keeps of the calendar event it was started from: the event's uid (the key's source) and its
    start in the form the key hashes. `ev` is the shell's {"uid", "start_ms"} (or "start" as ISO); {} without both."""
    if not isinstance(ev, dict) or not isinstance(ev.get("uid"), str) or not ev["uid"]:
        return {}
    ms = ev.get("start_ms")
    if isinstance(ms, (int, float)) and not isinstance(ms, bool) and math.isfinite(ms):
        ts: Optional[float] = math.floor(ms / 1000)
    else:
        ts = parse_iso(ev.get("start"))
    if ts is None:
        return {}
    try:
        return {"event_uid": ev["uid"][:600], "event_start": iso(ts)}
    except (OverflowError, OSError, ValueError):
        return {}


def merge_meta(old: dict, new: dict) -> dict:
    """The call's details at its end: the latest wins, except the event kept first (a continued part, a moved or
    deleted event never changes it). Half an event is never kept."""
    o = {k: v for k, v in old.items()}
    o.update({k: v for k, v in new.items() if k not in EVENT_KEYS and isinstance(v, str) and v})
    if not all(old.get(k) for k in EVENT_KEYS) and all(isinstance(new.get(k), str) and new.get(k) for k in EVENT_KEYS):
        o.update({k: new[k] for k in EVENT_KEYS})
    return o


def event_key_of(meta: dict, user_id: str, private_project: bool = False, private_call: bool = False) -> Optional[str]:
    """PB-388: the call's event_key, the phone calendar upload's key of its event (calendar_share.event_key, the same
    account id); None without a kept event or an account id, and for a private project or call."""
    uid, start = meta.get("event_uid"), parse_iso(meta.get("event_start"))
    if private_project or private_call or not user_id or not isinstance(uid, str) or not uid or start is None:
        return None
    from . import calendar_share       # it imports this module
    return calendar_share.event_key(user_id, uid, dt.datetime.fromtimestamp(start, dt.timezone.utc))


def call_body(project_id: str, title: str, start: float, dur_s: int, meta: dict, app_version: str,
              consent: Optional[dict] = None, analysis: Optional[dict] = None, org_id: str = "",
              is_private: bool = False, series_key: Optional[str] = None, event_key: Optional[str] = None) -> dict:
    """PUT /v1/calls/{client_call_id}. No participants: their names wait for the lawyer and emails are never sent."""
    def m(k, n):
        return str(meta.get(k) or "")[:n]
    o = {"project_id": project_id, "title": (title or "")[:300], "started_at": iso(start), "duration_s": max(0, dur_s),
         "call_type": m("call_type", 50), "audience": m("audience", 50), "language": m("language", 10),
         "app_version": (app_version or "")[:40]}
    if consent is not None:
        o["consent"] = consent
    if analysis is not None:
        o["analysis"] = analysis
    if org_id:
        o["org_id"] = org_id
    if is_private:
        o["is_private"] = True
    if isinstance(series_key, str) and re.fullmatch(r"[0-9a-f]{64}", series_key):
        o["series_key"] = series_key
    if isinstance(event_key, str) and _KEY.fullmatch(event_key):    # PB-388: only the key, never the event itself
        o["event_key"] = event_key
    return o


def _objects(text: str) -> List[dict]:
    out = []
    for ln in (text or "").split("\n"):
        if not ln:
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict):
            out.append(o)
    return out


def consent_state(tips_text: str) -> dict:
    """CallConsent.read: the earliest said or posted wins; then none; unknown without consent lines."""
    ev = []
    for o in _objects("\n".join(l for l in (tips_text or "").split("\n") if "consent" in l)):
        if o.get("kind") != "consent" or o.get("mode") not in ("said", "posted", "none"):
            continue
        at = parse_iso(o.get("at"))
        if at is not None:
            ev.append((o["mode"], at))

    def first(m):
        ts = [a for k, a in ev if k == m]
        return min(ts) if ts else None
    given = [(m, d) for m, d in (("said", first("said")), ("posted", first("posted"))) if d is not None]
    if given:
        m, d = min(given, key=lambda x: x[1])
        return {"mode": m, "at": d}
    n = first("none")
    return {"mode": "none", "at": n} if n is not None else {"mode": "unknown", "at": None}


def consent_body(s: dict) -> dict:
    o = {"mode": s["mode"]}
    if s.get("at") is not None:
        o["at"] = iso(s["at"])
    return o


def _round2(x: float) -> float:
    return math.floor(x * 100 + 0.5) / 100          # Swift rounded(): half away from zero (x >= 0 here)


def analysis(tips: str, inbox: str, talk_share: Optional[float], sheet_check: Optional[bytes]) -> Optional[dict]:
    """The call's numbers, never a text (CallSync.analysis)."""
    t = _objects(tips)
    retracted = {o.get("uid") for o in t if o.get("kind") == "retract" and isinstance(o.get("uid"), str)}
    seen, shown = set(), 0
    for i, o in enumerate(t):
        if o.get("kind") not in ("tip", "fact", "answer", "card") or o.get("partial") is True:
            continue
        uid = o.get("uid") if isinstance(o.get("uid"), str) else ""
        if uid and uid in retracted:
            continue
        key = uid or "#{}".format(i)
        if key not in seen:
            seen.add(key)
            shown += 1
    verdicts, help_now = {}, 0
    for o in _objects(inbox):
        if o.get("kind") == "setting":
            v = o.get("value")
            if o.get("key") != "tip_feedback" or not isinstance(v, str):
                continue
            parts = v.split("|", 1)
            if len(parts) != 2 or parts[0] not in ("used", "partly", "not_useful"):
                continue
            rest = parts[1]
            for mark in ("|c=", "|r="):
                i = rest.rfind(mark)
                if i >= 0:
                    rest = rest[:i]
            verdicts[rest] = parts[0]
        elif "kind" not in o and str(o.get("text") if isinstance(o.get("text"), str) else "").strip(" \t").lower() == "sos":
            help_now += 1
    hit = total = 0
    if sheet_check is not None:
        try:
            sc = json.loads(sheet_check.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            sc = None
        if isinstance(sc, dict):
            qs = sc.get("questions") if isinstance(sc.get("questions"), list) and all(isinstance(q, dict) for q in sc["questions"]) else []
            total = len(qs)
            hit = len([q for q in qs if q.get("status") in ("answered", "partly")])
    if shown == 0 and not verdicts and help_now == 0 and talk_share is None and total == 0:
        return None
    a = {"tips_shown": shown, "tips_rated_useful": len([v for v in verdicts.values() if v == "used"]),
         "tips_not_useful": len([v for v in verdicts.values() if v == "not_useful"]),
         "ask_now_count": help_now, "sheet_topics_hit": hit, "sheet_topics_total": total}
    if talk_share is not None:
        a["talk_ratio_me"] = _round2(min(1.0, max(0.0, float(talk_share))))
    return a


def summary_body(notes: Optional[str]) -> Optional[dict]:
    n = (notes or "").strip()
    if not n:
        return None
    return {"body_md": n[:200_000], "model": "claude-sonnet"}


def decisions(lists: dict) -> List[dict]:
    out = []
    for i in (lists.get("decision_items") or [])[:200]:
        o = {"text": i["text"][:2000]}
        if i.get("by"):
            o["made_by"] = i["by"][:200]
        out.append(o)
    return out


def risks(lists: dict) -> List[dict]:
    return [{"text": r[:2000]} for r in (lists.get("risks") or [])[:200]]


_DAYS = ((0, ("monday", "понеділ")), (1, ("tuesday", "вівтор")), (2, ("wednesday", "серед")), (3, ("thursday", "четвер")),
         (4, ("friday", "п'ятниц", "пʼятниц", "пятниц")), (5, ("saturday", "субот")), (6, ("sunday", "неділ")))


def _months_back(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    nxt = dt.date(y + (m + 1) // 12, (m + 1) % 12 + 1, 1)
    return dt.date(y, m + 1, min(d.day, (nxt - dt.timedelta(days=1)).day))


def due_date(text: str, start: dt.date) -> Optional[dt.date]:
    """CommitmentRegister.dueDate: an ISO date, "31.10", "31.10.2026", "10/31", a weekday (the next one from `start`,
    that day included), "today", "tomorrow". None when the text names no day."""
    t = (text or "").lower().strip()
    if not t:
        return None
    m = re.search(r"\d{4}-\d{2}-\d{2}", t)
    if m:
        try:
            return dt.date.fromisoformat(m.group(0))
        except ValueError:
            return None
    m = re.search(r"\b\d{1,2}[./]\d{1,2}([./]\d{2,4})?\b", t)
    if m:
        parts = [int(x) for x in re.split(r"[./]", m.group(0)) if x]
        slash = "/" in m.group(0)
        day, month = (parts[1], parts[0]) if slash else (parts[0], parts[1])
        year = start.year
        if len(parts) > 2:
            year = 2000 + parts[2] if parts[2] < 100 else parts[2]
        try:
            d = dt.date(year, month, day)
        except ValueError:
            d = None
        if d is not None:
            if len(parts) < 3 and d < _months_back(start, 6):
                try:
                    return d.replace(year=d.year + 1)
                except ValueError:
                    return d + dt.timedelta(days=365)
            return d
    if "today" in t or "сьогодні" in t:
        return start
    if "tomorrow" in t or "завтра" in t:
        return start + dt.timedelta(days=1)
    for wd, names in _DAYS:
        if any(n in t for n in names):
            return start + dt.timedelta(days=(wd - start.weekday()) % 7)
    return None


def _created_day(c: dict) -> dt.date:
    ts = parse_iso(c.get("created"))
    if ts is None:
        return dt.date.today()
    try:
        return dt.datetime.fromisoformat(c["created"].replace("Z", "+00:00")).astimezone().date()
    except (ValueError, OSError):
        return dt.date.today()


def tasks(register: List[dict], lists: dict, me: str) -> List[dict]:
    """The call's tasks from the commitments register (text, owner, status, due), else by the one rule (CallLists)."""
    def row(text, owner, mine, due, frm, status, notion, cid=""):
        t = (text or "").strip()
        if not t or call_lists.is_nothing(t):
            return None
        o = {"text": t[:2000], "status": status, "_mine": mine}
        if cid:
            o["_cid"] = cid
        who = me if mine else owner
        if who:
            o["assignee"] = who[:200]
        if due:
            d = due_date(due, frm)
            if d is not None:
                o["due_date"] = d.isoformat()
        if notion.startswith("https://www.notion.so/") or notion.startswith("https://notion.so/"):
            o["notion_url"] = notion
        return o
    if register:
        out = []
        for c in register[:200]:
            owner = str(c.get("owner") or "")
            r = row(c.get("text", ""), owner, not owner or owner.lower() == "me", str(c.get("due") or ""), _created_day(c),
                    c.get("status") if c.get("status") in ("open", "done", "dropped") else "open",
                    str(c.get("notion_page") or ""), str(c.get("id") or ""))
            if r:
                out.append(r)
        return out
    out = []
    for k in (lists.get("tasks") or [])[:200]:
        mine = k.get("mine") if isinstance(k.get("mine"), bool) else not k.get("owner")
        r = row(k.get("text", ""), k.get("owner") or "", mine, "", dt.date.today(), "open", "")
        if r:
            out.append(r)
    return out


# The Meeting Sheet allowlist (PB-37, PB-101, PB-102, PB-116): MeetingSheet.swift CodingKeys
SHEET_TOP = {"schema", "id", "title", "mode", "preset", "language", "route", "project", "audience", "participants", "goal",
             "blocks", "sources", "readiness", "versions", "diff", "meeting_ref", "call_type", "size_report", "built_at",
             "refreshed_at", "deleted_facts"}
SHEET_BLOCK = {"id", "type", "title", "visible", "order", "method", "facts", "only_if_data", "edited_by_user"}
SHEET_FACT = {"id", "label", "text", "locator", "status", "origin", "value", "diff", "source_ids", "checked_at",
              "conflict_with", "superseded_by"}
SHEET_SOURCE = {"id", "n", "type", "uri", "path", "title", "chars", "access", "used", "reason", "pass", "auto", "why", "deck",
                "parent", "days", "folder", "block", "readiness", "size_tokens", "access_reason", "fix_action",
                "modified_at", "item_id", "item_kind", "said_at", "removed_facts"}
WEB_SOURCE = {"id", "n", "type", "parent", "access", "used"}
_URL_OK = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]*$")


def bare_link(s: str) -> str:
    """A link without its query, fragment, user or password (a text that is not a link stays as it is)."""
    if not isinstance(s, str) or not _URL_OK.match(s):
        return s
    u = urllib.parse.urlsplit(s)
    if not u.scheme:
        return s
    net = u.netloc.rsplit("@", 1)[-1] if "@" in u.netloc else u.netloc
    return urllib.parse.urlunsplit((u.scheme, net, u.path, "", ""))


def _host(s: Any) -> str:
    if not isinstance(s, str) or not _URL_OK.match(s):
        return ""
    return (urllib.parse.urlsplit(s).hostname or "").lower()


def _dicts(v) -> List[dict]:
    return v if isinstance(v, list) and all(isinstance(x, dict) for x in v) else []


def _strs(v) -> List[str]:
    return v if isinstance(v, list) and all(isinstance(x, str) for x in v) else []


def synced_sheet(raw: dict) -> dict:
    """CallSync.syncedSheet: what of the sheet goes to the server (researched web content stays on this PC)."""
    def only(o, keys):
        return {k: v for k, v in o.items() if k in keys}
    o = only(raw, SHEET_TOP)
    sources = _dicts(o.get("sources"))
    web = {s["id"] for s in sources if s.get("type") == "web_page" and isinstance(s.get("id"), str)}
    own = {s["id"] for s in sources if isinstance(s.get("block"), str) and s["block"] and isinstance(s.get("id"), str)}
    own |= {s["id"] for s in sources if s.get("parent") in own and isinstance(s.get("id"), str)}
    if "sources" in o:
        out = []
        for s in sources:
            if s.get("id") in own:
                c = only(s, WEB_SOURCE)
                c["title"] = ""
                out.append(c)
            elif s.get("type") != "web_page":
                k = only(s, SHEET_SOURCE)
                if isinstance(k.get("uri"), str):
                    u = k["uri"]
                    bare = bare_link(u)
                    if k.get("title") == u:
                        k["title"] = bare
                    k["uri"] = bare
                out.append(k)
            else:
                w = only(s, WEB_SOURCE)
                w["title"] = _host(s.get("uri"))
                out.append(w)
        o["sources"] = out
    known = {s["id"] for s in sources if isinstance(s.get("id"), str)}
    blocks = [only(b, SHEET_BLOCK) for b in _dicts(o.get("blocks")) if b.get("type") != "verbatim"]
    all_facts = [f for b in blocks for f in _dicts(b.get("facts"))]

    def researched(f):
        return f.get("from_web") is True or any(x in web or x not in known for x in _strs(f.get("source_ids")))
    from_web = {f["id"] for f in all_facts if researched(f) and isinstance(f.get("id"), str)}

    def copies_web(f):
        return f.get("about") in from_web
    dropped = from_web | {f["id"] for f in all_facts if copies_web(f) and isinstance(f.get("id"), str)}
    for b in blocks:
        if not isinstance(b.get("facts"), list) or not all(isinstance(f, dict) for f in b["facts"]):
            continue
        b["facts"] = [only(f, SHEET_FACT) for f in b["facts"] if not researched(f) and not copies_web(f)]
    if dropped:
        for b in blocks:
            if not isinstance(b.get("facts"), list) or not all(isinstance(f, dict) for f in b["facts"]):
                continue
            for f in b["facts"]:
                cw = f.get("conflict_with")
                if isinstance(cw, list) and all(isinstance(x, str) for x in cw):
                    left = [x for x in cw if x not in dropped]
                    f["conflict_with"] = left
                    if not left and f.get("status") == "conflict":
                        f["status"] = "needs_check"
                if isinstance(f.get("superseded_by"), str) and f["superseded_by"] in dropped:
                    del f["superseded_by"]
        r = o.get("readiness")
        if isinstance(r, dict) and _dicts(r.get("gaps")) == r.get("gaps") and isinstance(r.get("gaps"), list):
            r = dict(r)
            r["gaps"] = [g for g in r["gaps"] if g.get("fact") not in dropped]
            o["readiness"] = r
    if "blocks" in o:
        o["blocks"] = blocks
    if (web or from_web) and isinstance(o.get("goal"), str):
        hg = next((f for b in blocks for f in _dicts(b.get("facts")) if f.get("id") == "f-header-goal"), None)
        if (hg or {}).get("text") != o["goal"]:
            del o["goal"]
    return o


def sheet_body(data: Optional[bytes]) -> Optional[dict]:
    if data is None or len(data) >= 1_000_000:
        return None
    try:
        raw = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return {"sheet": synced_sheet(raw)} if isinstance(raw, dict) else None


def changed(bodies: List[Tuple[str, bytes]], state: dict) -> List[Tuple[str, bytes]]:
    return [(n, b) for n, b in bodies if state["hashes"].get(n) != hash_of(b)]


# MARK: what a state means

def status(st: Optional[dict], syncing: bool = False) -> dict:
    """The call page's line (CallSync.status): syncing, synced(at), waiting, failed(why), skipped, deletedElsewhere, removed."""
    if st is None:
        return {"kind": "syncing" if syncing else "waiting"}
    if st["removed"]:
        return {"kind": "removed"}
    if st["deletedElsewhere"]:
        return {"kind": "deletedElsewhere"}
    if st["skip"]:
        return {"kind": "skipped"}
    if syncing:
        return {"kind": "syncing"}
    if st["error"]:
        return {"kind": "failed", "error": st["error"]}
    if st["syncedAt"] and st["callID"]:
        return {"kind": "synced", "at": st["syncedAt"]}
    return {"kind": "waiting"}


def sends(st: dict) -> bool:
    return not st["skip"] and not st["removed"] and not st["deletedElsewhere"]


def can_delete(st: Optional[dict]) -> bool:
    return bool(st) and bool(st["callID"]) and not st["removed"] and not st["deletedElsewhere"]


def after_delete(st: dict, code: int, problem: str = "") -> Tuple[dict, Optional[str]]:
    if code not in (200, 204, 404, 410):
        return st, problem or "HTTP {}".format(code)
    s = copy.deepcopy(st)
    s.update(removed=True, callID="", version="", hashes={}, items={}, error="", syncedAt=None)
    forget_analysis_server(s)
    return s, None


def outcome(code: int, problem: str = "") -> Tuple[str, str]:
    """("ok" | "deleted" | "stop" | "retry", why)."""
    if code in (200, 201):
        return "ok", ""
    if code == 410:
        return "deleted", ""
    if code == 426:
        return "stop", UPDATE_REQUIRED_TEXT if not problem or problem == "HTTP 426" else problem
    if code in (0, 408, 429) or 500 <= code <= 599:
        return "retry", problem or "HTTP {}".format(code)
    return "stop", problem or "HTTP {}".format(code)


def _json_obj(d: bytes) -> dict:
    try:
        o = json.loads(d.decode("utf-8")) if d else {}
    except (ValueError, UnicodeDecodeError):
        return {}
    return o if isinstance(o, dict) else {}


def problem(d: bytes, code: int) -> str:
    o = _json_obj(d)
    s = o.get("detail") if isinstance(o.get("detail"), str) else (o.get("title") if isinstance(o.get("title"), str) else "")
    if not s and code == 426:
        return UPDATE_REQUIRED_TEXT
    return s[:160] if s else "HTTP {}".format(code)


def problem_text(d: bytes, code: int) -> str:
    """The server's reason in words; a full storage quota (402) says so with the plan's limit."""
    o = _json_obj(d)
    if code == 402 and o.get("quota") == "storage_mb":
        lim = o.get("limit") if isinstance(o.get("limit"), int) else 0
        return TEXTS["quota"].format(limit=lim)
    p = problem(d, code)
    return TEXTS["not_on_org_project"] if not_on_org_project(code, p) else p


# MARK: the account (/v1/me) and the project

def parse_me(o: Any) -> Optional[dict]:
    """PacenoteServer.me, the parts the sync needs."""
    if not isinstance(o, dict) or not isinstance(o.get("user"), dict) or not isinstance(o["user"].get("email"), str):
        return None
    u = o["user"]
    orgs = []
    for g in o.get("organizations") or []:
        if isinstance(g, dict) and isinstance(g.get("id"), str):
            pol = g.get("policy") if isinstance(g.get("policy"), dict) else {}
            orgs.append({"id": g["id"], "name": g.get("name") or "", "kind": g.get("kind") or "",
                         "allow_private": pol.get("allow_private_calls") is not False})
    return {"email": u["email"], "name": u.get("name") or "", "user_id": u.get("id") or "", "orgs": orgs,
            "default_org": o.get("default_org_id") or ""}


def me_org(me: Optional[dict], oid: str) -> Optional[dict]:
    if not me or not oid:
        return None
    return next((g for g in me["orgs"] if g["id"] == oid), None)


def me_personal(me: Optional[dict]) -> Optional[dict]:
    return next((g for g in (me or {}).get("orgs") or [] if g["kind"] == "personal"), None)


def org_for_call(stored: str, on_server: bool, linked_org: str, me: Optional[dict]) -> str:
    """D36: a call on the server stays in its organization while the person is there; one who left takes it home; a new
    call goes where its project is linked, else where new calls go now. "" when the account is not known."""
    if me is None:
        return stored
    personal = (me_personal(me) or {}).get("id", "")
    if stored:
        return stored if me_org(me, stored) else personal
    if on_server:
        return personal
    linked = me_org(me, linked_org)
    if linked:
        return linked["id"]
    d = me_org(me, me["default_org"]) or me_personal(me)
    return d["id"] if d else ""


def private_allowed(org: Optional[dict], already_private: bool) -> bool:
    return already_private or (org or {}).get("allow_private", True)


def home_org(p: dict) -> str:
    """Project.homeOrg: the linked organization project's organization, else the project's own organization."""
    linked = bool(p.get("orgProjectID")) and bool(p.get("orgProjectOrg"))
    return str(p.get("orgProjectOrg") or "") if linked else str(p.get("orgID") or "")


SAMPLE = {"name": "Sample project",
          "about": "A made-up project to try Pacenote on: a new booking page for Brightline Bikes, a bike rental shop.",
          "client": "Brightline Bikes (brightline.example)", "goal": "Launch the new booking page before the spring season.",
          "glossary": ["Brightline", "booking page", "e-bike", "deposit"]}


def pristine_sample(p: dict) -> bool:
    """SampleProject.blocksSync: the untouched sample never syncs (its people are not compared here)."""
    if p.get("sample") is not True:
        return False
    return all(p.get(k) == v for k, v in SAMPLE.items()) and not p.get("links")


def storage_on_server(p: dict, sx3: bool) -> bool:
    return bool(sx3) and p.get("storage_mode") in ("server", "server_copy")


def project_syncs(p: Optional[dict], sx3: bool = False) -> bool:
    """CallSync.syncs and CallSyncService.project(for:): the project's "Sync to Pacenote server" (projects.json key
    `serverSync`, off by default) or a server storage mode, and never the untouched sample."""
    if not isinstance(p, dict):
        return False
    return (storage_on_server(p, sx3) or p.get("serverSync") is True) and not pristine_sample(p)


# MARK: network

class Offline(Exception):
    pass


class NotSignedIn(Exception):
    pass


class Held(Exception):
    """A request held back: the PM's choices on disk changed (Private, Don't sync) or the call was deleted."""


class ServerError(Exception):
    def __init__(self, code: int, why: str):
        super().__init__(why)
        self.code, self.why = code, why


Http = Callable[[str, str, Optional[bytes], Dict[str, str]], Tuple[int, bytes, Dict[str, str]]]


def urllib_http(timeout: float = 30.0) -> Http:
    def send(method, url, body, headers):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            return e.code, e.read(), {k.lower(): v for k, v in (e.headers or {}).items()}
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise Offline(str(getattr(e, "reason", e))[:200])
    return send


class Api:
    """The account's authorized requests (PacenoteAccount.api with CallSync.authorizedSend): the access token comes
    from the saved session's refresh token (it rotates; `session` is the one to save), one refresh and one retry on 401."""

    def __init__(self, server_url: str, session: Optional[dict], http: Http, version: str = "dev", now: float = None):
        base = (server_url or "").strip().rstrip("/")
        if not re.match(r"^https://[^/]+", base) and not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", base):
            raise ValueError("this build has no Pacenote server")
        self.base, self.http, self.version = base, http, version
        self.session = dict(session) if isinstance(session, dict) else None
        self.access: Optional[str] = None
        self.asked = False              # the shell gave this step an access token before: no token now means a 401
        self.ended = False
        self.last_headers: Dict[str, str] = {}
        self.now = now if now is not None else time.time()

    def headers(self, token: Optional[str], body: bool) -> Dict[str, str]:
        h = {"Accept": "application/json", PROBLEMS_HEADER[0]: PROBLEMS_HEADER[1],
             "User-Agent": "Pacenote-Windows/{}".format(self.version)}
        if token:
            h["Authorization"] = "Bearer " + token
        if body:
            h["Content-Type"] = "application/json"
        return h

    def raw(self, method: str, path: str, body: Optional[bytes], token: Optional[str],
            extra: Optional[Dict[str, str]] = None) -> Tuple[int, bytes]:
        h = self.headers(token, body is not None)
        h.update(extra or {})
        code, d, hdr = self.http(method, self.base + path, body, h)
        self.last_headers = {str(k).lower(): v for k, v in (hdr or {}).items()}     # the playbook's ETag (G4)
        if code == 426:
            d = json_bytes({"status": 426, "title": UPDATE_REQUIRED_TEXT, "detail": UPDATE_REQUIRED_TEXT})
        return code, d

    def token(self) -> str:
        if self.access and not (shell_access.held(self.session) and shell_access.expired()):
            return self.access
        s = self.session
        if shell_access.held(s) and not self.ended:
            return self.from_shell()
        if not s or not s.get("refresh_token") or self.ended:
            raise NotSignedIn()
        code, d = self.raw("POST", "/v1/auth/refresh", json_bytes({"refresh_token": s["refresh_token"]}), None)
        if code == 401:
            self.ended, self.session = True, None
            raise NotSignedIn()
        t = pn_account.tokens(_json_obj(d), self.now) if code == 200 else None
        if t is None:
            raise ServerError(code, problem_text(d, code))
        self.session = pn_account.session_from(t, "", "", self.now, s)
        self.access = t["access"]
        return self.access

    def from_shell(self) -> str:
        """The refresh token stays with the Windows shell (shell_access): it gives the access token, also the next one
        when a long step outlives the first."""
        a = shell_access.ask(stale=self.asked and self.access is None)
        self.access = a.get("access_token") or None
        if self.access:
            self.asked = True
            return self.access
        if a.get("ended") or a.get("signed_in") is False:
            self.ended, self.session = bool(a.get("ended")), None
            raise NotSignedIn()
        if a.get("offline"):
            raise Offline(str(a["offline"])[:200])
        e = a["answer"].get("error") if isinstance(a.get("answer"), dict) else None
        code = e.get("status") if isinstance(e, dict) and isinstance(e.get("status"), int) else 0
        raise ServerError(code, problem_text(b"", code) if code else str(a.get("error") or "server"))

    def call(self, method: str, path: str, body: Optional[bytes] = None,
             allowed: Optional[Callable[[], bool]] = None, headers: Optional[Dict[str, str]] = None) -> Tuple[int, bytes]:
        """`headers`: extra request headers (If-Match of the organization card and registers, G4)."""
        tok = self.token()
        if allowed is not None and not allowed():
            raise Held()
        code, d = self.raw(method, path, body, tok, headers)
        if code != 401:
            return code, d
        self.access = None
        tok = self.token()
        if allowed is not None and not allowed():
            raise Held()
        return self.raw(method, path, body, tok, headers)


# MARK: the sync (CallSyncService.sync, run, push)

class Ctx:
    def __init__(self, transcript: str, project: dict, api: Api, data: Optional[Path], device: str, app_version: str,
                 me_label: str, my_name: str, sx3: bool, now: float):
        self.t, self.p, self.api, self.data = str(transcript), project, api, data
        self.device, self.app_version, self.me_label, self.my_name = device, app_version, me_label, my_name
        self.sx3, self.now = sx3, now
        self.path = state_path(self.t)
        self.sent: List[str] = []
        self.code: Optional[int] = None
        self.ahead: Optional[str] = None        # the organization to read the call in again: the server holds newer items


@contextlib.contextmanager
def call_lock(data: Optional[Path], transcript, timeout: Optional[float]):
    """One step at a time on a call's server record: a send, a delete or the pull (the Mac's `running`). Gives False when
    another one still holds it after `timeout` seconds."""
    if data is None:
        yield True
        return
    name = hash_of(os.path.normcase(os.path.abspath(state_path(transcript))).encode("utf-8", "replace"))[:32]
    with filelock.locked(Path(data) / "state" / "sync-locks" / (name + ".lock"), timeout) as f:
        yield f is not None


def device_key(data: Optional[Path]) -> str:
    """This PC's part of every client call id: 8 hex characters made once (<data>/state/sync-device.txt), never the
    hardware id (the Mac keeps its own in UserDefaults `pacenoteSyncDevice`)."""
    p = (Path(data) / "state" / "sync-device.txt") if data else None
    if p is not None:
        try:
            v = p.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[0-9a-f]{8}", v):
                return v
        except OSError:
            pass
    v = uuid.uuid4().hex[:8]
    if p is not None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(v + "\n")
        except OSError:
            pass
    return v


def _projects_path(data: Optional[Path]) -> Optional[Path]:
    return Path(data) / "server-projects.json" if data else None


def _read_project_ids(data) -> Dict[str, str]:
    p = _projects_path(data)
    try:
        o = json.loads(p.read_text(encoding="utf-8")) if p else {}
    except (OSError, ValueError):
        o = {}
    return {k: v for k, v in o.items() if isinstance(v, str)} if isinstance(o, dict) else {}


def _write_project_ids(data, ids: Dict[str, str]) -> None:
    p = _projects_path(data)
    if p is None:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".{}.tmp".format(os.getpid()))
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(ids, indent=2, sort_keys=True))
        os.replace(tmp, p)
    except OSError:
        pass


def _email(c: Ctx) -> str:
    return str((c.api.session or {}).get("email") or "")


def forget_project(c: Ctx, org_id: str) -> None:
    ids = _read_project_ids(c.data)
    prefix = project_key(_email(c), org_id, not org_id, local_slug(c.p.get("slug") or ""), "")
    for k in [k for k in ids if k == prefix or k.startswith(prefix + "|")]:
        del ids[k]
    _write_project_ids(c.data, ids)


def project_id(c: Ctx, org_id: str, personal: bool, register: bool = True) -> str:
    """POST /v1/projects once per account, organization and link (a repeat changes nothing on the server). With
    `register` False (a read, G8's server_objects) a project this PC never registered is "" and nothing is sent."""
    p = c.p
    slug = local_slug(p.get("slug") or "")
    linked = bool(p.get("orgProjectID")) and bool(p.get("orgProjectOrg"))
    link = None if personal else (p.get("orgProjectID") if linked and p.get("orgProjectOrg") == org_id else "")
    key = project_key(_email(c), org_id, personal, slug, link or "")
    ids = _read_project_ids(c.data)
    if key in ids:
        return ids[key]
    if not register:
        return ""
    body = json_bytes(project_body(p.get("name") or "", slug, org_id, link))
    code, d = c.api.call("POST", "/v1/projects", body)
    pid = _json_obj(d).get("id")
    if code not in (200, 201) or not isinstance(pid, str):
        raise ServerError(code, problem_text(d, code))
    ids[key] = pid
    _write_project_ids(c.data, ids)
    return pid


_LINE = re.compile(r"^\[\d\d:\d\d:\d\d\]", re.M)


def call_start(t: str) -> Optional[float]:
    """The call's start from its file name (YYYY-MM-DD-HHMM-<slug>, local time)."""
    m = call_layout.parse(os.path.basename(t))
    if not m:
        return None
    try:
        d = dt.datetime.strptime(m["key"][:15], "%Y-%m-%d-%H%M")
    except ValueError:
        return None
    return d.timestamp()


def _read(p) -> Optional[str]:
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _read_bytes(p) -> Optional[bytes]:
    try:
        return Path(p).read_bytes()
    except OSError:
        return None


def tips_text(t: str) -> str:
    return "\n".join(x for x in (_read(p) for p in call_lists.tips_paths(Path(t))) if x is not None)


def register_items(t: str) -> List[dict]:
    """The call's items of the project's commitments register (<project>/live/commitments.jsonl)."""
    folder = call_layout.live_folder(t)
    k = commitments.call_key(t)
    return [i for i in commitments.load(str(folder)) if commitments.call_key(i.get("call", "")) == k]


def _push(c: Ctx, st: dict, me: Optional[dict], title: Optional[str], start: Optional[float],
          minutes: Optional[float], recorded: Optional[float]) -> None:
    sent_private = st["isPrivate"]

    def allowed():
        return may_keep_sending(c.path, sent_private)
    st["orgID"] = org_for_call(st["orgID"], bool(st["callID"]), home_org(c.p), me)
    org = me_org(me, st["orgID"])
    body_org = "" if org is None or org["kind"] == "personal" else st["orgID"]
    org_name = (org or {}).get("name", "")
    if st["isPrivate"] and not private_allowed(org, st["serverPrivate"]):
        st["error"] = TEXTS["private_off"].format(org=org_name)
        return
    pid = project_id(c, body_org, not body_org)
    t = c.t
    start = start if start is not None else (call_start(t) or c.now)
    mins = minutes if minutes is not None else (call_stats.duration_min(Path(t)) or None)
    dur = duration_s(recorded, mins, start, None)
    title = title or os.path.basename(stem(t).replace("\\", "/"))
    tips = tips_text(t)
    inbox = _read(inbox_path(t)) or ""
    talk = call_stats.metrics(Path(t), c.me_label).get("talk_share")
    numbers = analysis(tips, inbox, talk, _read_bytes(sheet_check_path(t)))
    # PB-388: the call's calendar event as the phone knows it (the account id of /v1/me, as the phone calendar upload)
    ek = event_key_of(st["meta"], str((me or {}).get("user_id") or ""), c.p.get("privateByDefault") is True, st["isPrivate"])
    call = json_bytes(call_body(pid, title, start, dur, st["meta"], c.app_version, consent_body(consent_state(tips)),
                                numbers, body_org, st["isPrivate"], None, ek))
    if not st["callID"] or st["hashes"].get("call") != hash_of(call):
        c.sent.append("call")
        code, d = c.api.call("PUT", "/v1/calls/" + urllib.parse.quote(st["clientCallID"], safe="._-"), call, allowed)
        c.code = code
        kind, why = outcome(code, problem_text(d, code))
        if kind == "ok":
            o = _json_obj(d)
            st["callID"] = o["id"] if isinstance(o.get("id"), str) else st["callID"]
            st["version"] = o["version"] if isinstance(o.get("version"), str) else st["version"]
            st["hashes"]["call"] = hash_of(call)
            st["serverPrivate"] = st["isPrivate"]
            if st["isPrivate"]:
                st["analysisPrivate"] = True
        elif kind == "deleted":
            st["deletedElsewhere"], st["error"] = True, ""
            return
        else:
            if private_refused(code, why):
                st["error"] = TEXTS["private_off"].format(org=org_name)
                return
            home = (me_personal(me) or {}).get("id")
            if code == 409 and "another organization" in why and home and st["orgID"] != home:
                st.update(orgID=home, hashes={}, items={}, error="")
                forget_analysis_server(st)
                return
            if code == 422:
                forget_project(c, body_org)
            st["error"] = why
            return
    if not st["callID"]:
        return
    lists = call_lists.read(Path(t))
    parts: List[Tuple[str, bytes]] = []
    item_rows: Dict[str, List[dict]] = {}

    def items(name, rows):
        r = with_ids(rows, name, st)
        item_rows[name] = r
        parts.append((name, json_bytes(strip_keys(r))))
    s = summary_body(_read(call_lists.notes_path(Path(t))))
    if s is not None:
        parts.append(("summary", json_bytes(s)))
    if lists.get("decisions_from", "none") != "none" or "decisions" in st["hashes"]:
        items("decisions", decisions(lists))
    tk = tasks(register_items(t), lists, c.my_name)
    if tk or "tasks" in st["hashes"]:
        items("tasks", tk)
    if lists.get("risks_from", "none") != "none" or "risks" in st["hashes"]:
        items("risks", risks(lists))
    sh = sheet_body(_read_bytes(sheet_path(t)))
    if sh is not None:
        parts.append(("sheet", json_bytes(sh)))
    todo = changed(parts, st)
    q = org_query(body_org)
    for name, body in todo:
        if not allowed():
            return
        c.sent.append(name)
        rows = item_rows.get(name)
        send = json_bytes(with_revs(rows, name, st)) if rows is not None else body
        code, d = c.api.call("PUT", "/v1/calls/{}/{}{}".format(st["callID"], name, q), send, allowed)
        c.code = code
        if part_missing(name, code):
            continue
        kind, why = outcome(code, problem_text(d, code))
        if kind == "ok":
            st["hashes"][name] = hash_of(body)
            if rows is not None and remember_items(rows, name, d, st):
                got, now = c.api.call("GET", "/v1/calls/{}{}".format(st["callID"], q), None, allowed)
                if got == 200:
                    adopt_confirmed(json.loads(send), name, _json_obj(now), st)
                    c.ahead = body_org
                else:
                    st["hashes"].pop(name, None)     # not known whose values won: sent and asked again next time
            continue
        if kind == "deleted":
            st["deletedElsewhere"] = True
            return
        if code == 404:     # the server copy is gone (server data deleted, another account): sent anew next time
            st.update(callID="", version="", hashes={}, items={})
            forget_analysis_server(st)
        st["error"] = why
        return
    st["error"] = ""
    st["syncedAt"] = iso(c.now)


def _remember(path, meta: dict, project: dict, me: Optional[dict], uid: str = "") -> None:
    """CallSyncService.remember: the call's details at its end, its organization and the project's private default.
    uid: who is signed in when the call ends owns it (0.34.2), also when this sync does not get through."""
    def change(st):
        if meta and uid and not st["ownerID"] and not st["callID"]:
            st["ownerID"] = uid.lower()
        st["meta"] = merge_meta(st["meta"], meta)
        if me is not None and not st["orgID"] and not st["callID"]:
            st["orgID"] = org_for_call("", False, home_org(project), me)
            if project.get("privateByDefault") is True and private_allowed(me_org(me, st["orgID"]), False):
                st["isPrivate"] = True
    kind, _, _ = read_state(path)
    if kind != "failed":
        update(path, change)


# MARK: whose call it is (CallOwner.swift, 0.34.2)

def same_account(a: str, b: str) -> bool:
    """The token has an account id without dashes, /v1/me with them."""
    x, y = ((s or "").lower().replace("-", "") for s in (a, b))
    return bool(x) and x == y


def _settle_owner(c: Ctx, st: dict, me: Optional[dict]) -> str:
    """"mine", "other" or "later". The server keeps a call per owner, so another account's call sent from here would
    become a second call of this account. A state from before 0.34.2 has no owner: a call on the server is asked for.
    One that cannot be told is this account's: on Windows a sync runs only when its call ends or on "Sync now"."""
    uid = str((me or {}).get("user_id") or (c.api.session or {}).get("user_id") or "").lower()
    if not uid:
        return "later"
    if not st["ownerID"] and st["callID"]:
        code, d = c.api.call("GET", "/v1/calls/{}{}".format(st["callID"], org_query(st["orgID"])))
        if code == 200 and isinstance(_json_obj(d).get("owner_id"), str):
            st["ownerID"] = _json_obj(d)["owner_id"].lower()
            if not same_account(st["ownerID"], uid):
                owner = st["ownerID"]
                update(c.path, lambda s: s.update(ownerID=s["ownerID"] or owner))
        elif code not in (404, 410):
            c.code = code
            return "later"
    st["ownerID"] = st["ownerID"] or uid
    return "mine" if same_account(st["ownerID"], uid) else "other"


def _run(c: Ctx, me: Optional[dict], title, start, minutes, recorded) -> Tuple[str, Optional[dict], bool]:
    """CallSyncService.run: (outcome, saved state, send again)."""
    kind, st, _ = read_state(c.path)
    if kind == "failed":
        return "unreadable", None, False
    st = st or new_state()
    if storage_on_server(c.p, c.sx3) and st["skip"]:
        st["skip"] = False
        update(c.path, lambda s: s.update(skip=False))
    if not sends(st):
        return ("skipped" if st["skip"] else "removed" if st["removed"] else "deleted_elsewhere"), st, False
    if not st["clientCallID"]:
        st["clientCallID"] = client_call_id(c.device, c.t)
    started = copy.deepcopy(st)
    error: Optional[str] = None
    try:
        whose = _settle_owner(c, st, me)
        if whose != "mine":
            return ("other_account" if whose == "other" else "owner_later"), st if whose == "other" else started, False
        _push(c, st, me, title, start, minutes, recorded)
    except NotSignedIn:
        st["error"] = ""
        error = "not_signed_in"
    except Held:
        pass
    except ServerError as e:
        st["error"], c.code = e.why, e.code
    except Offline as e:
        st["error"] = str(e) or "offline"
        c.code = 0
    saved, again = commit(st, c.path, started)
    if saved is None:
        return "not_saved", st, False
    return (error or "done"), saved, again and not saved["skip"]


LOCK_WAIT_S = 120.0


def leaves_no_trace(transcript) -> bool:
    """PB-335 (DeadCall.leavesNoTrace): the call ended before anything was recorded: no line, no recording. The Windows
    recorder writes no reason file, so the call's own files say it. Such a call never gets a record on the server."""
    s = _read(transcript)
    return s is not None and not _LINE.search(s) and not call_layout.recording_meta(transcript).exists()


def keep_event(transcript, event: Any) -> dict:
    """PB-388: the calendar event a call was started from ({"uid", "start_ms"}), kept in the call's state as soon as its
    transcript is named (op `event`, no session, nothing sent). The first one kept wins; an unreadable state is kept as
    it is. {ok, kept}: kept is False when there was nothing to keep or it could not be written."""
    t = str(transcript)
    kept = event_meta(event)
    if not kept or not os.path.exists(t):
        return {"ok": True, "kept": False}
    saved, _ = update(state_path(t), lambda st: st.update(meta=merge_meta(st["meta"], kept)))
    return {"ok": saved is not None, "kept": saved is not None}


def sync_call(transcript, project: dict, session: Optional[dict], server_url: str, http: Optional[Http] = None,
              data: Optional[Path] = None, **kw) -> dict:
    """_sync_call with the call's lock; a pull of the same call ends first."""
    with call_lock(data, transcript, LOCK_WAIT_S) as held:
        if not held:
            st = load_state(state_path(str(transcript)))
            return {"ok": True, "sent": [], "state": st, "outcome": "busy", "status": status(st)}
        return _sync_call(transcript, project, session, server_url, http, data, **kw)


def _sync_call(transcript, project: dict, session: Optional[dict], server_url: str, http: Optional[Http] = None,
              data: Optional[Path] = None, device: str = "", app_version: str = "dev", me_label: str = "Me",
              my_name: str = "", meta: Optional[dict] = None, sx3: bool = False, title: Optional[str] = None,
              start: Optional[float] = None, minutes: Optional[float] = None, recorded_seconds: Optional[float] = None,
              now: Optional[float] = None, me: Optional[dict] = None, event: Optional[dict] = None,
              api: Optional["Api"] = None, register: bool = False) -> dict:
    """Sends the call's changed parts (`me`: a parsed /v1/me the caller has just read). Returns {ok, state, sent, status, outcome, session?, ended?, error?, code?}:
    `session` is the session to save whenever the token was refreshed (the refresh token turns over).
    `event` (PB-388): the calendar event the call was started from, {"uid", "start_ms"}, given by the shell after the
    call; kept in the state's meta first (also when the project does not sync yet), the first one kept wins.
    PB-438: `register` is the move to the server (the person confirmed it): the call goes although the project's Sync is
    off; nothing else changes (Don't sync, removed and deleted elsewhere still hold, the untouched sample never goes).
    `api` is the step's own authorized Api (sx3_drive), used instead of one made from `session`."""
    now = time.time() if now is None else now
    t = str(transcript)
    path = state_path(t)
    out: Dict[str, Any] = {"ok": False, "sent": [], "state": None}
    if event is not None:
        keep_event(t, event)

    def finish(res: dict, api: Optional[Api] = None) -> dict:
        if api is not None:
            if api.ended:
                res["ended"] = True
            elif api.session is not None and api.session != session:
                res["session"] = api.session
        st = res.get("state")
        res["status"] = status(st)
        if st is not None and st.get("error") and "error" not in res:
            res["error"] = st["error"]
        res["ok"] = not res.get("error") and res.get("outcome") not in ("unreadable", "not_saved")
        return res

    if api is None and not shell_access.signed(session):
        return finish(dict(out, outcome="not_signed_in", error="not_signed_in", state=load_state(path)))
    if not (project_syncs(project, sx3) or (register and isinstance(project, dict) and not pristine_sample(project))):
        return finish(dict(out, outcome="not_syncing", state=load_state(path)))
    if not os.path.exists(t):
        return finish(dict(out, outcome="no_file", error="no_file"))
    if api is None:
        try:
            api = Api(server_url, session, http or urllib_http(), app_version, now)
        except ValueError:
            return finish(dict(out, outcome="no_server", error="no_server", state=load_state(path)))
    kind, st0, _ = read_state(path)
    if kind == "failed":
        return finish(dict(out, outcome="unreadable", error="state_unreadable"), api)
    if st0 is not None and not sends(st0) and not (storage_on_server(project, sx3) and st0["skip"]
                                                   and not st0["removed"] and not st0["deletedElsewhere"]):
        res = dict(out, state=st0, outcome="skipped" if st0["skip"] else "removed" if st0["removed"] else "deleted_elsewhere")
        return finish(res, api)
    if (st0 is None or not st0["callID"]) and leaves_no_trace(t):
        return finish(dict(out, outcome="empty", state=st0), api)
    try:
        if me is None:
            code, d = api.call("GET", "/v1/me")
            me = parse_me(_json_obj(d)) if code == 200 else None
    except NotSignedIn:
        return finish(dict(out, outcome="not_signed_in", error="not_signed_in", state=st0), api)
    except (Offline, ServerError):
        me = None
    if meta is not None:
        _remember(path, meta, project, me, str((me or {}).get("user_id") or (api.session or {}).get("user_id") or ""))
    ctx = Ctx(t, project, api, data, device or device_key(data), app_version, me_label, my_name, sx3, now)
    result, saved = "done", st0
    for _ in range(3):              # a choice changed while the sync ran: once more with it (syncAgain)
        result, saved, again = _run(ctx, me, title, start, minutes, recorded_seconds)
        if not again:
            break
    if ctx.ahead is not None and me is not None and result == "done":
        # the server kept a newer change (the phone, a colleague): it comes over now (rereadAfterPush), else with the pull
        from . import call_pull, gmeet
        with contextlib.suppress(NotSignedIn, Offline, ServerError):
            if call_pull.merge(api, t, ctx.ahead, me, str(project.get("slug") or ""), gmeet.my_names(data)):
                out["pulled"], saved = True, load_state(path) or saved
    res = dict(out, outcome=result, state=saved, sent=ctx.sent)
    if result == "not_signed_in":
        res["error"] = "not_signed_in"
    if result == "owner_later":
        res["error"] = "offline"
    if result == "other_account":
        res = finish(dict(res, error=TEXTS["owner_other"]), api)
        return dict(res, status={"kind": "failed", "error": TEXTS["owner_other"]})
    if ctx.code is not None and saved is not None and saved.get("error"):
        res["code"] = ctx.code
    return finish(res, api)


def set_skip(transcript, skip: bool, project: Optional[dict] = None, sx3: bool = False) -> dict:
    """Don't sync this call (or allow it again). In M2 and M3 sync is always on, so skipping is refused."""
    path = state_path(str(transcript))
    if skip and project is not None and storage_on_server(project, sx3):
        return {"ok": False, "error": "skip_not_offered", "state": load_state(path)}
    saved, disk = update(path, lambda st: st.update(skip=skip))
    if saved is None:
        return {"ok": False, "error": "state_not_saved", "state": disk}
    return {"ok": True, "state": saved, "status": status(saved)}


def remove_call(transcript, session: Optional[dict], server_url: str, http: Optional[Http] = None,
                app_version: str = "dev", now: Optional[float] = None, data: Optional[Path] = None) -> dict:
    """_remove_call with the call's lock."""
    with call_lock(data, transcript, LOCK_WAIT_S) as held:
        if not held:
            st = load_state(state_path(str(transcript)))
            return {"ok": False, "error": "busy", "state": st, "status": status(st)}
        return _remove_call(transcript, session, server_url, http, app_version, now)


def _remove_call(transcript, session: Optional[dict], server_url: str, http: Optional[Http] = None,
                 app_version: str = "dev", now: Optional[float] = None) -> dict:
    """"Delete from server" (deleteFromServer, CallDeleteServer): DELETE /v1/calls/{id}[?org_id=]; 200, 204, 404 and
    410 leave the call off the server for good (removed, never sent again by itself); the files stay."""
    path = state_path(str(transcript))
    kind, st, _ = read_state(path)
    if kind != "state":
        return {"ok": False, "error": "state_unreadable" if kind == "failed" else "no_state"}
    if not can_delete(st):
        return {"ok": True, "state": st, "status": status(st)}
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", st["callID"]):
        return {"ok": False, "error": "no_call_id", "state": st}
    if os.name == "nt" and not call_layout.is_service(path) and not os.access(path, os.W_OK):
        # G8 (M3): a flat call's record in the read-only copy can never note the server's delete: ask the server nothing
        return {"ok": False, "error": "state_read_only", "state": st, "status": status(st)}
    try:
        api = Api(server_url, session, http or urllib_http(), app_version, now)
    except ValueError:
        return {"ok": False, "error": "no_server", "state": st}
    res: Dict[str, Any] = {}
    try:
        code, d = api.call("GET", "/v1/me")
        me = parse_me(_json_obj(d)) if code == 200 else None
        if me is None:
            res = {"ok": False, "error": "signed_out", "state": st}
        else:
            p = "/v1/calls/" + st["callID"]
            org = me_org(me, st["orgID"]) if st["orgID"] else None
            if (st["orgID"] and org is None) or (st["ownerID"] and not same_account(st["ownerID"], me["user_id"])):
                res = {"ok": False, "error": "other_account", "state": st}
            else:
                if org is not None and org["kind"] != "personal":
                    q = org_query(st["orgID"])
                    p = p + q if q else ""
                if not p:
                    res = {"ok": False, "error": "bad_org", "state": st}
                else:
                    code, d = api.call("DELETE", p)
                    if code in (200, 204, 404, 410):
                        kind2, now_st, _ = read_state(path)
                        if kind2 != "state":
                            res = {"ok": False, "error": "state_not_saved", "state": st}
                        elif now_st["callID"] != st["callID"]:
                            res = {"ok": True, "state": now_st}
                        else:
                            nxt, _ = after_delete(now_st, code)
                            saved, _ = commit(nxt, path, now_st)
                            res = {"ok": saved is not None, "state": saved or now_st}
                            if saved is None:
                                res["error"] = "state_not_saved"
                    else:
                        res = {"ok": False, "error": problem_text(d, code), "code": code, "state": st}
    except NotSignedIn:
        res = {"ok": False, "error": "signed_out", "state": st}
    except (Offline, ServerError) as e:
        res = {"ok": False, "error": str(e) or "offline", "state": st}
    if api.ended:
        res["ended"] = True
    elif api.session is not None and api.session != session:
        res["session"] = api.session
    res["status"] = status(res.get("state"))
    return res


# MARK: CLI

def project_entry(data: Optional[Path], slug: str) -> Optional[dict]:
    """The project's entry in <data>/projects.json (every key, `serverSync` too), None when it is not there."""
    if data is None or not slug:
        return None
    from . import projects
    p = projects.Registry(data).by_slug(slug)
    return dict(p) if p else None


def project_switch(data: Optional[Path], slug: str, on: Optional[bool]) -> dict:
    """Reads or sets the project's "Sync to Pacenote server" (`serverSync`, off by default) in projects.json; the
    other keys of the file and of the entry stay as they are (projects.Registry keeps them)."""
    if data is None or not slug:
        return {"ok": False, "error": "unknown_project"}
    from . import projects
    reg = projects.Registry(data)
    p = reg.by_slug(slug)
    if not p:
        return {"ok": False, "error": "unknown_project"}
    if on is not None:
        p["serverSync"] = bool(on)
        reg.save()
    return {"ok": True, "slug": slug, "serverSync": p.get("serverSync") is True}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote call sync for the Windows client: one JSON line out")
    ap.add_argument("op", choices=("status", "sync", "skip", "remove", "project", "event"))
    ap.add_argument("--file", default="")
    ap.add_argument("--slug", default="")
    ap.add_argument("--on", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--api", default="")
    ap.add_argument("--app-version", default="dev")
    ap.add_argument("--allow", action="store_true", help="skip: allow the call again")
    a = ap.parse_args(argv)
    data = Path(os.environ["LT_SUPPORT_DIR"]) if os.environ.get("LT_SUPPORT_DIR") else None
    req: dict = {}
    if a.op in ("sync", "remove", "event"):
        try:
            req = shell_access.read_request()
        except ValueError:
            sys.stdout.write(json.dumps({"ok": False, "error": "bad_request"}) + "\n")
            return 2
        req = req if isinstance(req, dict) else {}
    if a.op == "project":
        sys.stdout.write(json.dumps(project_switch(data, a.slug, True if a.on else False if a.off else None), sort_keys=True) + "\n")
        return 0
    if not a.file:
        sys.stdout.write(json.dumps({"ok": False, "error": "no_file"}) + "\n")
        return 2
    if a.slug and a.op == "sync" and not isinstance(req.get("project"), dict):
        req["project"] = project_entry(data, a.slug) or {}
    if a.op == "status":
        kind, st, damaged = read_state(state_path(a.file))
        out = {"ok": kind != "failed", "state": st, "status": status(st), "can_delete": can_delete(st)}
        if a.slug:
            out["syncs"] = project_syncs(project_entry(data, a.slug))
        if kind == "failed":
            out["error"] = "state_damaged" if damaged else "state_unreadable"
    elif a.op == "skip":
        out = set_skip(a.file, not a.allow)
    elif a.op == "event":
        out = keep_event(a.file, req.get("event"))
    elif a.op == "remove":
        out = remove_call(a.file, req.get("session"), a.api, app_version=a.app_version, data=data)
    else:
        out = sync_call(a.file, req.get("project") if isinstance(req.get("project"), dict) else {}, req.get("session"),
                        a.api, data=data, device=str(req.get("device") or ""), app_version=a.app_version,
                        me_label=str(req.get("me_label") or "Me"), my_name=str(req.get("my_name") or ""),
                        meta=req.get("meta") if isinstance(req.get("meta"), dict) else None, sx3=req.get("sx3") is True,
                        title=req.get("title") if isinstance(req.get("title"), str) else None,
                        event=req.get("event") if isinstance(req.get("event"), dict) else None)
    sys.stdout.write(json.dumps(out, sort_keys=True, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
