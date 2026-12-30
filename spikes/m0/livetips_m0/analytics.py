"""W15 (parity G7): product analytics v2 for the Windows client, in the core.

A port of the Mac's `LiveTipsCore/Analytics.swift` (catalog check, sessions, D45, the batch, the queue, answers),
`CallQualityEvents.swift` (PB-93 call_quality and tip_scored), `CallUsageEvents.swift` (PB-170 call_usage), the
`CallAsks` count (PB-177) and the flow of `LiveTips/AnalyticsTracker.swift` (track, screen_view and its action, launch
and quit facts, flush, switch off, sign-out). The catalog is the same file the Mac embeds: rules/analytics.yaml, read
here with the normalisation of tools/gen_analytics_catalog.py. No event name or value is copied into this file.

What never leaves the PC: the words of a call, names of people, projects, clients or files, titles, emails, ids of
content, error messages or any free text. Every parameter is one of the catalog's types (no free string type); an
unknown event is refused, a parameter outside its type loses only itself (as the server does).

Consent (the Mac: AppConfig.shareUsage && usageLog, Settings > General > Privacy > Help improve Pacenote, ON by default
there since 0.10.1, D15). Windows follows D15: the same rule and the same default, on. `consent --off` writes shareUsage false, forgets the install id (telemetry.json reset, as
TelemetrySender.setOn(false)) and clears the queue unless an organization's signed policy keeps analytics on (D45).

Files under LT_SUPPORT_DIR (the Mac's names under its app root):
  usage/queue/open.jsonl             events as they happen (each with `_auth`: signed in when tracked)
  usage/queue/<ms13>-<uuid>.json     sealed batches {"route": "events"|"batch", "body": <the body as it goes>}
  usage/next-batch.json              Show what is sent (op preview)
  state/telemetry.json               {"install", "month", "since", "sent_until", "sent_at"} (install id)
  state/analytics.json               the Mac's UserDefaults keys analytics.lastVersion, analytics.cleanQuit,
                                     analytics.snapshotAt, plus what the Mac keeps in memory: the session, the last
                                     screen, the send failures and the next try
  state/analytics.lock               the lock for the queue and the state (livetips_m0.filelock)
  usage/YYYY-MM.jsonl                the local usage log of schema 1 (UsageLog, rules/usage.yaml), with usageLog on:
                                     every tracked event the schema 1 list has, with only its schema 1 parameters

The weekly schema 1 batch (TelemetrySender.tick while `sendsSchema1`, G7): op weekly, once every 7 days, the complete
days since the last batch from that log (Telemetry.batch: days instead of times), POST <api>/v1/telemetry/batch, no
account; the Mac's Cloudflare Worker fallback goes only when the shell passes --worker.

Sends (Analytics.outcome): signed in, POST <api>/v1/telemetry/events with the account's headers (Bearer, as
pn_account.Server: Accept, Content-Type application/json, Pacenote-Problems: 2, User-Agent Pacenote-Windows/<v>);
anonymous, POST <api>/v1/telemetry/batch with Content-Type application/json and User-Agent Pacenote (the Mac's).
200/202 done; 400/413 dropped; 403/404/405/410/422 skipped for good (PB-199: newer batches still go, the batch goes
after 14 days); anything else (offline, 401, 429, 5xx) stops the send and waits. PB-338: the server's Retry-After
(seconds or an HTTP date, kept between 1 minute and 6 hours; a 429 without it waits an hour) holds every send, a forced
one too, and is kept in state/analytics.json (`hold_until`) across a restart; any other failure waits 1, 2, 4 ...
minutes up to an hour. A sign-out under a hold still seals and drops what waits for the account.

  python -m livetips_m0.analytics consent --get | --on | --off   [--policy JSON]
  python -m livetips_m0.analytics weekly --api <url> [--worker <url>]
  python -m livetips_m0.analytics tips --file <call>.tips.jsonl
  python -m livetips_m0.analytics snapshot --props '{"google": true, "notion": false, "hubspot": false, "calendars": 2}' [--force]
  python -m livetips_m0.analytics track --event NAME [--props JSON] [--scr S] [--ms N] [--org ID] [--signed-in]
  python -m livetips_m0.analytics call --file <transcript .md> [--ended JSON] [--org ID] [--signed-in]
  python -m livetips_m0.analytics call --live <project live folder> [--org ID] [--signed-in]
  python -m livetips_m0.analytics flush --api <server> [--force] [--sign-out]          (stdin: {"session": {...}})
  python -m livetips_m0.analytics launch --app-version V [--ms-to-ready N]
  python -m livetips_m0.analytics quit | clean [--off] | preview
Common: --policy '{"<org id>": "on"}' (the signed `usage_analytics` policies, D45), --default-org ID (the person's
default organization when it is not personal), --app-version, --build, --ui-lang, --line (the header at sealing).
Prints one JSON answer: {"ok": bool, ...}; `session` in a flush answer is the turned-over session to save, `ended`
true means forget it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import hashlib
import json
import math
import os
import platform
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from . import call_layout, filelock, shell_access

RULES = Path(__file__).resolve().parents[3] / "rules"
PLATFORM = "windows"

IDLE_S = 30 * 60                  # Sessions.idle
MAX_EVENTS = 5000                 # Analytics.maxEvents
MAX_BYTES = 480 * 1024            # Analytics.maxBytes (under the server's 512 KiB)
MAX_QUEUE_BYTES = 30 * 1024 * 1024
SEND_EVERY_S = 3600               # Analytics.sendEvery: the shell's timer
SKIP_KEEP_S = 14 * 86400          # PB-199: a skipped batch is kept at most 14 days
SETTLE_S = 30 * 60                # CallUsageEvents.settleSeconds
SWEEP_DAYS = 14                   # CallQualityEvents.sweepDays
MAX_TIPS = 20                     # CallQualityEvents.maxTips
QUALITY_SUFFIX = ".quality.json"
PREP_SUFFIX = ".prep-usage.json"
ROLES = ["prep", "classify", "tips", "picture", "hedge", "wrapup"]
NOT_CARDS = {"retract", "context_reset", "notice"}          # AnalyticsTracker.notCards
DIRECT = {"call_started", "call_ended", "prepare_run"}

# AnalyticsTracker.actionFor: the button behind a feature event, tracked as `action {scr, name}` on the last screen
ACTION_FOR = {
    "call_started": "start_call",
    "followup_written": "followup_write", "followup_copied": "followup_copy", "followup_open_mail": "followup_mail",
    "search_calls": "search", "rehearsal_started": "rehearsal_start", "presentation_mode_on": "presentation_on",
    "feature_try_it": "feature_try_it", "google_connect": "connect_google", "plan_request_opened": "request_plan",
    "plan_chosen": "change_plan", "org_team_started": "start_team", "console_platform": "open_platform",
    "calendar_refresh": "refresh_calendars", "speakers_merged": "merge_speakers", "risk_added": "add_risk",
    "decision_added": "add_decision", "rec_started": "record_start", "rec_paused": "record_pause",
    "rec_uploaded": "upload_drive", "project_wizard": "add_project", "project_removed": "remove_project",
    "component_removed": "remove_component", "call_reassign": "change_project", "google_export": "export",
    "sign_in": "sign_in", "sign_out": "sign_out", "org_setup_invites": "invite"}


# MARK: the local usage log of schema 1 (UsageLog.swift, rules/usage.yaml)

_USAGE: Dict[str, Any] = {"path": None, "events": None}
USAGE_KEEP_MONTHS = 12
WEEK_DAYS = 7                     # Telemetry.everyDays


def usage_events() -> Dict[str, List[str]]:
    p = Path(RULES) / "usage.yaml"
    if _USAGE["path"] != str(p):
        y = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        _USAGE.update(path=str(p), events={str(k): [str(x) for x in (v or [])] for k, v in (y.get("events") or {}).items()})
    return _USAGE["events"]


def usage_line(e: str, p: Optional[dict], now: float, subset: bool = False) -> Optional[dict]:
    """UsageLog.line: the event of the schema 1 list and its listed parameters (strings up to 80 characters, numbers,
    booleans). `subset` (an event tracked with its v2 parameters): parameters outside the list are left out instead
    of refusing the line."""
    allowed = usage_events().get(e)
    if allowed is None:
        return None
    out = {}
    for k, v in (p or {}).items():
        ok = k in allowed and isinstance(v, (str, int, float, bool)) and not (isinstance(v, str) and len(v) > 80)
        if not ok:
            if subset:
                continue
            return None
        out[k] = round(v, 1) if isinstance(v, float) else v
    return {"t": iso(now), "e": e, "p": out}


def usage_dir(data: Path) -> Path:
    return Path(data) / "usage"


def usage_write(data: Path, rec: Optional[dict], now: float) -> bool:
    """The line into usage/YYYY-MM.jsonl, only with Settings' usageLog on; monthly files past 12 months go."""
    if not rec or not settings(data)["usageLog"]:
        return False
    d = usage_dir(data)
    month = rec["t"][:7]
    try:
        d.mkdir(parents=True, exist_ok=True)
        with open(d / (month + ".jsonl"), "a", encoding="utf-8", newline="") as f:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
        y, m = int(month[:4]), int(month[5:7])
        cut = "%04d-%02d" % (((y * 12 + m - 1) - USAGE_KEEP_MONTHS) // 12, ((y * 12 + m - 1) - USAGE_KEEP_MONTHS) % 12 + 1)
        for f in d.glob("*.jsonl"):
            if re.match(r"^\d{4}-\d{2}\.jsonl$", f.name) and f.name[:7] < cut:
                f.unlink()
    except OSError:
        return False
    return True


def local_day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def next_day(day: str) -> str:
    try:
        t = time.mktime(time.strptime(day, "%Y-%m-%d"))
    except ValueError:
        return day
    return local_day(t + 86400 + 3600)


def week_due(s: dict, now: float) -> Optional[Tuple[str, str]]:
    """Telemetry.due: from the day after the last batch (never before sharing was on) to yesterday, once a week."""
    if not s.get("since"):
        return None
    to = local_day(now - 86400)
    frm = s["since"] if not s.get("sent_until") else max(s["since"], next_day(s["sent_until"]))
    if frm > to:
        return None
    last = parse_iso(s.get("sent_at")) if s.get("sent_at") else None
    if last is not None and now - last < WEEK_DAYS * 86400:
        return None
    return frm, to


def week_batch(data: Path, frm: str, to: str, install: str, app_version: str, ui_lang: str) -> dict:
    """Telemetry.batch: the usage log lines of those days, checked again against the list, with days for times."""
    from . import ai_setup
    events = []
    names = sorted(f.name for f in usage_dir(data).glob("*.jsonl") if re.match(r"^\d{4}-\d{2}\.jsonl$", f.name))
    for n in names:
        if not (frm[:7] <= n[:7] <= to[:7]):
            continue
        for o in rows(usage_dir(data) / n):
            ts, e = o.get("t"), o.get("e")
            if not isinstance(ts, str) or not isinstance(e, str):
                continue
            d = ts[:10]
            ln = usage_line(e, o.get("p") if isinstance(o.get("p"), dict) else {}, 0) if frm <= d <= to else None
            if ln is not None:
                events.append({"d": d, "e": e, "p": ln["p"]})
    try:
        ai = ai_setup.read_settings(data)
    except Exception:
        ai = {}
    routes = {j: str(ai.get(k) or "") for j, k in (("prep", "prep"), ("tips", "tips"), ("after", "after"))}
    return {"schema": 1, "install": install, "app_version": version_or(app_version, "dev"), "rules_version": rules_version() or "",
            "ui_lang": (ui_lang or settings(data)["uiLanguage"])[:8], "routes": routes, "from": frm, "to": to, "events": events}


def weekly(data: Path, api: str, app_version: str, ui_lang: str = "", worker: str = "", now: Optional[float] = None,
           post: Optional[Callable[[str, bytes], int]] = None) -> dict:
    """TelemetrySender.tick (schema 1, while the Mac still sends it): the server first (202), the Worker when the server
    is down (0 or 5xx) and a Worker is given, 4xx waits for the next check. Help improve Pacenote must be on."""
    now = time.time() if now is None else now
    post = post or post_anonymous
    if not personal_on(data):
        return {"ok": True, "sent": False, "why": "off"}
    with filelock.locked(lock_path(data)):
        s = ensured(telemetry_state(data), now)
        if not s["since"]:
            s["since"] = local_day(now)
        save_telemetry(data, s)
    w = week_due(s, now)
    if w is None:
        return {"ok": True, "sent": False, "why": "not_due"}
    base = _valid_api(api)
    if not base:
        return {"ok": False, "sent": False, "error": "no_server"}
    b = week_batch(data, w[0], w[1], s["install"], app_version, ui_lang)
    body = json.dumps(b, sort_keys=True).encode("utf-8")
    to = "server"
    st = post(base + "/v1/telemetry/batch", body)
    if st not in (200, 202):
        wk = worker if re.match(r"^https://[^/\s]+/", worker or "") else ""
        if not (st == 0 or 500 <= st <= 599) or not wk:
            return {"ok": True, "sent": False, "why": "later", "status": st}
        st = post(wk, body)
        if st not in (200, 202):
            return {"ok": True, "sent": False, "why": "later", "status": st}
        to = "worker"
    with filelock.locked(lock_path(data)):
        s2 = telemetry_state(data)
        s2["sent_until"], s2["sent_at"] = w[1], iso(now)
        save_telemetry(data, s2)
    usage_write(data, usage_line("telemetry_sent", {"lines": len(b["events"]), "to": to}, now), now)
    return {"ok": True, "sent": True, "to": to, "from": w[0], "until": w[1], "lines": len(b["events"])}


# MARK: the catalog (rules/analytics.yaml, as tools/gen_analytics_catalog.py embeds it for the Mac)

_CAT: Dict[str, Any] = {"path": None, "cat": None}


def catalog() -> dict:
    p = Path(RULES) / "analytics.yaml"
    if _CAT["path"] != str(p):
        c = yaml.safe_load(p.read_text(encoding="utf-8"))
        c["screens"] = {k: [str(x) for x in (v or [])] for k, v in c["screens"].items()}
        c["events"] = {k: (v or {}) for k, v in c["events"].items()}
        c["values"] = c.get("values") or {}
        c["actions"] = list(c.get("actions") or [])
        _CAT.update(path=str(p), cat=c)
    return _CAT["cat"]


def rules_version() -> Optional[str]:
    try:
        return (Path(RULES) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def valid(event: str, param: str, typ: str, v: Any, scr: Optional[str] = None) -> bool:
    """Analytics.valid (the server's check_value): True when `v` is a value of the parameter's type."""
    cat = catalog()
    t = cat["types"].get(typ)
    if t is None:
        return isinstance(v, str) and v in (cat["enums"].get(typ) or [])
    kind = t.get("kind")
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "int":
        return _is_int(v) and _is_int(t.get("min")) and _is_int(t.get("max")) and t["min"] <= v <= t["max"]
    if kind == "enum":
        return isinstance(v, str) and v in (t.get("values") or [])
    if kind in ("pattern", "code"):
        if not isinstance(v, str) or not isinstance(t.get("re"), str) or re.fullmatch(t["re"], v) is None:
            return False
        closed = cat["values"].get(f"{event}.{param}")
        return v in closed if closed is not None else True
    if kind == "list":
        if not isinstance(v, str):
            return False
        of = t.get("of")
        if of == "screens":
            return v in cat["screens"]
        if of == "screens.sub":
            return scr is not None and v in cat["screens"].get(scr, [])
        if of == "actions":
            return v in cat["actions"]
    return False


def clean(e: str, p: dict, scr: Optional[str] = None) -> Optional[Tuple[dict, List[str]]]:
    """Analytics.clean: the parameters that pass and the names dropped; None when the event itself is not sent
    (unknown, a screen not in the catalog, or a screen event without a screen)."""
    cat = catalog()
    spec = cat["events"].get(e)
    if spec is None:
        return None
    if scr is not None and scr not in cat["screens"]:
        return None
    if e in ("screen_view", "action") and scr is None:
        return None
    out, dropped = {}, []
    for k, v in (p or {}).items():
        typ = spec.get(k)
        if typ is None or not valid(e, k, typ, v, scr):
            dropped.append(k)
            continue
        out[k] = v
    return out, sorted(dropped)


def snake(s: str) -> str:
    """Analytics.snake: camelCase to snake_case, anything outside [a-z0-9_] to "_", at most 40."""
    out = ""
    for ch in s:
        if ch.isupper() and out and out[-1] != "_":
            out += "_"
        c = ch.lower()
        out += c if c.isascii() and c.isalnum() else "_"
    return out[:40]


def v2(e: str, p: dict) -> Tuple[str, dict]:
    """AnalyticsTracker.fromUsageLog and .v2: schema 1 names and values as v2 takes them."""
    q = dict(p or {})
    if e.startswith("provider_limit_"):
        q["level"] = e[len("provider_limit_"):]
        e = "provider_limit"
    spec = catalog()["events"].get(e) or {}
    for k, v in list(q.items()):
        if spec.get(k) != "code" or not isinstance(v, str):
            continue
        if not v:
            if e == "plan_chosen" and k == "from":
                q[k] = "none"
            else:
                q.pop(k)
            continue
        q[k] = snake(v)
    if e == "provider_limit" and isinstance(q.get("provider"), str) and provider(q["provider"]) != "none":
        q["provider"] = provider(q["provider"])
    return e, q


def call_type(raw: Optional[str]) -> str:
    v = (raw or "auto").lower()
    if v in ("auto", "", "general"):
        return "general"
    if v in ("presentation", "interview", "transcript", "sales", "standup", "rehearsal"):
        return v
    return "other"


def provider(route: Optional[str]) -> str:
    r = (route or "").lower()
    for names, out in ((("code", "plan", "claude"), "claude"), (("api", "claude_api"), "claude_api"),
                       (("codex", "chatgpt"), "codex"), (("openai", "openai_api"), "openai_api"),
                       (("gemini",), "gemini"), (("local", "ollama"), "local")):
        if r in names:
            return out
    return "none"


def bucket(n: int) -> str:
    return "0" if n < 1 else "1" if n == 1 else "2-5" if n <= 5 else "6-20" if n <= 20 else "21-100" if n <= 100 else "100+"


def bucket_pct(p: float) -> str:
    return "0-25" if p < 25 else "25-50" if p < 50 else "50-75" if p < 75 else "75-100"


def error_code(message: str) -> str:
    """Analytics.errorCode(message:): a code from the fixed list for an error that only comes as a message. The
    message is read here and never sent."""
    m = (message or "").lower()

    def has(*w):
        return any(x in m for x in w)
    for words, code in (
            (("no module named", "modulenotfounderror", "importerror", "cannot import name"), "module_missing"),
            (("model is not installed", "model not found", "no whisper model", "model is missing"), "model_missing"),
            (("is not installed", "not installed yet", "command not found"), "not_installed"),
            (("no database", "no destination", "no meetings database", "notion is off", "no notion token"), "no_destination"),
            (("python 3.15", "requires-python", "no matching distribution", "python is too new", "unsupported python"), "python_unsupported"),
            (("timed out", "timeout"), "timeout"),
            (("rate limit", "rate_limit", "429", "too many requests"), "rate_limit"),
            (("quota", "usage limit", "credit"), "quota"),
            (("api key", "invalid key", "invalid_api_key", "invalid x-api-key"), "key_invalid"),
            (("401", "unauthorized", "unauthenticated", "token expired", "expired token", "sign in again"), "auth_expired"),
            (("permission", "not permitted", "not authorized", "denied", "tcc"), "permission"),
            (("no space", "disk full", "out of space"), "disk_full"),
            (("offline", "not connected to the internet", "network connection was lost"), "offline"),
            (("could not connect", "connection refused", "network"), "network"),
            (("not found", "no such file", "404"), "not_found"),
            (("cancelled", "canceled"), "cancelled"),
            (("unsupported", "not supported"), "unsupported"),
            (("too large", "too long", "413"), "too_large"),
            (("crash", "exited with", "signal"), "crashed"),
            (("500", "502", "503", "504", "overloaded", "internal server error"), "server_5xx")):
        if has(*words):
            return code
    return "other"


# MARK: small helpers

def iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: Any) -> Optional[float]:
    if not isinstance(s, str) or not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _round(x: float) -> int:
    """Swift's rounded(): half away from zero (Python's round() is half to even)."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _int(v: Any) -> Optional[int]:
    n = _num(v)
    return None if n is None or math.isnan(n) or math.isinf(n) else _round(n)


def _bool(v: Any) -> Optional[bool]:
    return v if isinstance(v, bool) else None


def _clamp(i: int, hi: int) -> int:
    return min(max(i, 0), hi)


def _put(p: dict, k: str, v: Any, hi: int) -> None:
    i = _int(v)
    if i is not None:
        p[k] = _clamp(i, hi)


def jdump(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def atomic_write(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + "-", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path) -> Optional[dict]:
    try:
        o = json.loads(Path(path).read_bytes().decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    return o if isinstance(o, dict) else None


def rows(path: Path) -> List[dict]:
    """JSON object lines; a line that is not an object (a half-written last line) is skipped; no file is []."""
    try:
        text = Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for ln in text.splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict):
            out.append(o)
    return out


# MARK: places

def data_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def queue_dir(data: Path) -> Path:
    return Path(data) / "usage" / "queue"


def state_path(data: Path) -> Path:
    return Path(data) / "state" / "analytics.json"


def telemetry_path(data: Path) -> Path:
    return Path(data) / "state" / "telemetry.json"


def lock_path(data: Path) -> Path:
    p = Path(data) / "state" / "analytics.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load_state(data: Path) -> dict:
    return read_json(state_path(data)) or {}


def save_state(data: Path, st: dict) -> None:
    atomic_write(state_path(data), (json.dumps(st, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


# MARK: consent

def settings(data: Path) -> dict:
    """The raw settings.json keys this module reads, with the Mac's AppConfig defaults for missing keys."""
    raw = read_json(Path(data) / "settings.json") or {}
    out = {"shareUsage": True, "usageLog": True, "shareQuality": True, "uiLanguage": "en"}
    for k in ("shareUsage", "usageLog", "shareQuality"):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    if isinstance(raw.get("uiLanguage"), str):
        out["uiLanguage"] = raw["uiLanguage"]
    return out


def telemetry_state(data: Path) -> dict:
    s = read_json(telemetry_path(data)) or {}
    return {k: s.get(k) if isinstance(s.get(k), str) else "" for k in ("install", "month", "since", "sent_until", "sent_at")}


def save_telemetry(data: Path, s: dict) -> None:
    atomic_write(telemetry_path(data), (json.dumps(s, sort_keys=True) + "\n").encode("utf-8"))


def personal_on(data: Path) -> bool:
    """Help improve Pacenote: shareUsage and usageLog (the Mac's rule, on by default, D15)."""
    s = settings(data)
    return bool(s["shareUsage"] and s["usageLog"])


def quality_on(data: Path) -> bool:
    return settings(data)["shareQuality"]


def ensured(s: dict, now: float) -> dict:
    """Telemetry.ensured: one random install id, made when sharing is on, forgotten when it goes off."""
    s = dict(s)
    if not s.get("install"):
        s["install"] = str(uuid.uuid4())
        s["month"] = iso(now)[:7]
    return s


def may_go(o: Optional[str], default_org: Optional[str], personal: bool, policy: Dict[str, str]) -> bool:
    """Analytics.mayGo (D45)."""
    if personal:
        return True
    org = (o or default_org or "").lower()
    if not org:
        return False
    return {k.lower(): v for k, v in policy.items()}.get(org) == "on"


def any_policy_on(policy: Dict[str, str]) -> bool:
    return any(v == "on" for v in policy.values())


def _set_settings(data: Path, patch: dict) -> None:
    from . import app_settings
    app_settings.set_values(patch, Path(data) / "settings.json")


def consent(data: Path, change: Optional[bool], policy: Dict[str, str], default_org: Optional[str],
            header: dict, now: float) -> dict:
    if change is True:
        _set_settings(data, {"shareUsage": True, "usageLog": True})
        s = ensured(telemetry_state(data), now)
        if not s["since"]:
            s["since"] = iso(now)[:10]
        save_telemetry(data, s)
    elif change is False:
        _set_settings(data, {"shareUsage": False})
        save_telemetry(data, {"install": "", "month": "", "since": "", "sent_until": "", "sent_at": ""})
        with filelock.locked(lock_path(data)):
            if any_policy_on(policy):
                keep_only_org_shared(data, policy, default_org, header, now)
            else:
                clear_queue(data)
    s = settings(data)
    return {"ok": True, "on": personal_on(data), "default": True,
            "share_usage": s["shareUsage"], "usage_log": s["usageLog"], "share_quality": s["shareQuality"],
            "since": telemetry_state(data)["since"], "org_shared": sorted(k for k, v in policy.items() if v == "on"),
            "waiting": len(batches(data))}


# MARK: the batch

def version_or(s: Optional[str], fallback: Optional[str]) -> Optional[str]:
    return s if isinstance(s, str) and re.fullmatch(r"\d{1,3}(\.\d{1,3}){0,3}", s) else fallback


def os_version() -> str:
    """Windows as the server's version pattern takes it (at most 3 digits a part): 11.0 or 10.0."""
    try:
        parts = platform.version().split(".")
        build = int(parts[2]) if len(parts) > 2 else 0
        return "11.0" if build >= 22000 else "10.0"
    except (ValueError, IndexError):
        return "10.0"


def arch() -> str:
    m = platform.machine().lower()
    return "arm64" if m in ("arm64", "aarch64") else "x86_64"


def header_of(data: Path, app_version: str = "dev", build: str = "", ui_lang: str = "", line: str = "",
              now: Optional[float] = None) -> dict:
    """The batch header (AnalyticsTracker.header): the install id is made here when missing, as the Mac does."""
    now = time.time() if now is None else now
    s = telemetry_state(data)          # an empty install id is made by seal(), only when there is something to seal
    lang = ui_lang or settings(data)["uiLanguage"]
    return {"install": s["install"], "machine": None, "app_version": app_version, "build": build or None,
            "os_version": os_version(), "arch": arch(), "ui_lang": "uk" if lang.startswith("uk") else "en",
            "rules_version": rules_version(), "line": line or None}


def body(h: dict, batch: str, events: List[dict], sent_at: float) -> dict:
    """Analytics.body: a batch the server's validate_header takes, plus `platform` and `line` (the server ignores
    keys it does not know)."""
    o = {"schema": 2, "batch": batch, "install": h["install"], "app_version": version_or(h.get("app_version"), "0.0.0"),
         "os_version": version_or(h.get("os_version"), "10.0"),
         "arch": h.get("arch") if h.get("arch") in ("arm64", "x86_64") else "x86_64",
         "ui_lang": h.get("ui_lang") if h.get("ui_lang") in ("en", "uk") else "en", "sent_at": iso(sent_at),
         "events": events, "platform": PLATFORM}
    m = h.get("machine")
    if isinstance(m, str) and re.fullmatch(r"[0-9a-f]{64}", m):
        o["machine"] = m
    b = h.get("build")
    if isinstance(b, str) and re.fullmatch(r"[0-9A-Za-z.]{1,20}", b):
        o["build"] = b
    r = version_or(h.get("rules_version"), None)
    if r:
        o["rules_version"] = r
    ln = h.get("line")
    if isinstance(ln, str) and re.fullmatch(r"[a-z0-9_-]{1,20}", ln):
        o["line"] = ln
    return o


def chunks(events: List[dict]) -> List[List[dict]]:
    out, cur, size = [], [], 0
    for e in events:
        n = len(json.dumps(e, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
        if cur and (len(cur) >= MAX_EVENTS or size + n > MAX_BYTES):
            out.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        out.append(cur)
    return out


def outcome(status: int) -> str:
    """Analytics.outcome: done, drop, skip (PB-199) or retry."""
    if status in (200, 202):
        return "done"
    if status in (400, 413):
        return "drop"
    if status in (403, 404, 405, 410, 422):
        return "skip"
    return "retry"


def stale(name: str, now: float) -> bool:
    try:
        ms = float(name[:13])
    except ValueError:
        return False
    return now - ms / 1000 > SKIP_KEEP_S


def backoff(failures: int) -> float:
    return min(3600.0, 60.0 * 2 ** max(0, failures - 1))


RETRY_MIN_S = 60.0                # PB-338: the shortest and the longest wait the server's Retry-After may set
RETRY_MAX_S = 6 * 3600.0


def retry_wait(status: int, retry_after: Optional[str], failures: int, now: float) -> float:
    """Analytics.retryWait (PB-338): how long to wait after a refused send. `Retry-After` (seconds, or an HTTP date)
    wins, kept between 1 minute and 6 hours; a 429 without a usable one waits an hour (what the server asks); any other
    failure keeps the 1, 2, 4 ... minutes."""
    raw = (retry_after or "").strip()
    secs: Optional[float] = None
    if raw:
        try:
            n = float(raw)
            secs = n if n >= 0 and math.isfinite(n) else None
        except ValueError:
            try:
                secs = email.utils.parsedate_to_datetime(raw).timestamp() - now
            except (TypeError, ValueError, IndexError):
                secs = None
    if secs is not None:
        return min(max(secs, RETRY_MIN_S), RETRY_MAX_S)
    return 3600.0 if status == 429 else backoff(failures)


# MARK: the queue on disk (call these under the lock)

def append(data: Path, ev: dict, signed_in: bool) -> None:
    q = queue_dir(data)
    q.mkdir(parents=True, exist_ok=True)
    with open(q / "open.jsonl", "a", encoding="utf-8", newline="") as f:
        f.write(jdump(dict(ev, _auth=bool(signed_in))) + "\n")


def batches(data: Path) -> List[Path]:
    q = queue_dir(data)
    try:
        return sorted((p for p in q.iterdir() if p.suffix == ".json" and p.is_file()), key=lambda p: p.name)
    except OSError:
        return []


def read_batch(p: Path) -> Optional[Tuple[str, dict]]:
    o = read_json(p)
    if not o or not isinstance(o.get("route"), str) or not isinstance(o.get("body"), dict):
        return None
    return o["route"], o["body"]


def seal(data: Path, h: dict, now: float) -> int:
    """Queue.seal: the open events become batch files, split by route, then the open file goes."""
    op = queue_dir(data) / "open.jsonl"
    try:
        text = op.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return 0
    signed, anon = [], []
    for ln in text.splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        auth = o.pop("_auth", None) is True
        if auth:
            signed.append(o)
        else:
            o.pop("o", None)
            anon.append(o)
    if (signed or anon) and not h.get("install"):
        t = ensured(telemetry_state(data), now)
        save_telemetry(data, t)
        h = dict(h, install=t["install"])
    n = 0
    stamp = "%013d" % int(round(now * 1000))
    for route, evs in (("events", signed), ("batch", anon)):
        for c in chunks(evs):
            bid = str(uuid.uuid4())
            f = {"route": route, "body": body(h, bid, c, now)}
            atomic_write(queue_dir(data) / f"{stamp}-{bid}.json", jdump(f).encode("utf-8"))
            n += 1
    try:
        op.unlink()
    except OSError:
        pass
    trim(data)
    return n


def trim(data: Path) -> None:
    allb = [(p, p.stat().st_size) for p in batches(data)]
    total = sum(s for _, s in allb)
    while total > MAX_QUEUE_BYTES and allb:
        p, s = allb.pop(0)
        p.unlink(missing_ok=True)
        total -= s


def clear_queue(data: Path) -> int:
    n = len(batches(data))
    q = queue_dir(data)
    if q.exists():
        for p in q.iterdir():
            try:
                p.unlink()
            except OSError:
                pass
    return n


def filter_queue(data: Path, keep: Callable[[str, dict], bool]) -> int:
    """Queue.filter: keeps only the sealed events `keep` says yes to; a batch left empty goes."""
    dropped = 0
    for p in batches(data):
        b = read_batch(p)
        if b is None:
            p.unlink(missing_ok=True)
            continue
        route, bd = b
        evs = bd.get("events") if isinstance(bd.get("events"), list) else []
        kept = [e for e in evs if isinstance(e, dict) and keep(route, e)]
        dropped += len(evs) - len(kept)
        if not kept:
            p.unlink(missing_ok=True)
        elif len(kept) != len(evs):
            atomic_write(p, jdump({"route": route, "body": dict(bd, events=kept)}).encode("utf-8"))
    return dropped


def needs_personal(ev: dict) -> bool:
    """CallQualityEvents.needsPersonal: events only Help improve Pacenote allows (an org policy does not cover them)."""
    e = ev.get("e")
    if e in ("tip_scored", "call_usage"):
        return True
    if e == "call_quality":
        return _bool((ev.get("p") or {}).get("judged")) is True
    return False


def kept_when_switched_off(route: str, ev: dict, on: set, default_org: Optional[str]) -> bool:
    if route != "events" or needs_personal(ev):
        return False
    o = ev.get("o") if isinstance(ev.get("o"), str) and ev.get("o") else default_org
    return bool(o) and o.lower() in on


def keep_only_org_shared(data: Path, policy: Dict[str, str], default_org: Optional[str], h: dict, now: float) -> int:
    seal(data, h, now)
    on = {k.lower() for k, v in policy.items() if v == "on"}
    d = default_org.lower() if default_org else None
    return filter_queue(data, lambda r, ev: kept_when_switched_off(r, ev, on, d))


# MARK: track

def _session(st: dict, now: float) -> Tuple[str, int]:
    """Sessions.next: a new session after 30 minutes without an event (and at launch); seq from 1."""
    s = st.get("session") if isinstance(st.get("session"), dict) else {}
    last = _num(s.get("last"))
    if not s.get("id") or last is None or now - last > IDLE_S or (_int(s.get("seq")) or 0) >= 1_000_000:
        s = {"id": str(uuid.uuid4()), "seq": 0, "started": now}
    s["seq"] = (_int(s.get("seq")) or 0) + 1
    s["last"] = now
    st["session"] = s
    return s["id"], s["seq"]


def _record(data: Path, st: dict, e: str, p: dict, scr: Optional[str], ms: Optional[int], o: Optional[str],
            signed_in: bool, policy: Dict[str, str], default_org: Optional[str], now: float) -> dict:
    if not may_go(o, default_org, personal_on(data), policy):
        return {"queued": False, "why": "consent_off"}
    c = clean(e, p, scr)
    if c is None:
        return {"queued": False, "why": "unknown_event" if e not in catalog()["events"] else "bad_screen"}
    params, dropped = c
    s, seq = _session(st, now)
    ev = {"e": e, "t": iso(now), "s": s, "seq": seq}
    if scr is not None:
        ev["scr"] = scr
    if params:
        ev["p"] = params
    if ms is not None:
        ev["ms"] = min(max(int(ms), 0), 3_600_000)
    if o:
        ev["o"] = o.lower()
    append(data, ev, signed_in)
    return {"queued": True, "dropped": dropped}


def track(data: Path, e: str, p: Optional[dict] = None, scr: Optional[str] = None, ms: Optional[int] = None,
          o: Optional[str] = None, signed_in: bool = False, policy: Optional[Dict[str, str]] = None,
          default_org: Optional[str] = None, now: Optional[float] = None) -> dict:
    """AnalyticsTracker.track (+ screen() for screen_view): one event, then the action behind it. Nothing is queued
    while the switch is off and no organization's policy covers the event."""
    now = time.time() if now is None else now
    policy = policy or {}
    o = o or None
    # the local usage log keeps its schema 1 line (UsageLog.log, then the tracker), whatever the switch says
    usage_write(data, usage_line(e, p or {}, now, subset=True), now)
    e, p = v2(e, p or {}) if e not in DIRECT else (e, dict(p or {}))
    if e not in catalog()["events"]:
        return {"ok": False, "error": "unknown_event", "queued": False}
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        if e == "screen_view":
            if not scr:
                return {"ok": False, "error": "no_screen", "queued": False}
            if isinstance(p.get("sub"), str):
                p["sub"] = snake(p["sub"])
            lv = st.get("last_view") if isinstance(st.get("last_view"), dict) else {}
            # SwiftUI can show one view twice: the same screen and part within 2 seconds is one view
            if lv.get("scr") == scr and lv.get("sub") == p.get("sub") and now - (_num(lv.get("at")) or 0) < 2:
                return {"ok": True, "queued": False, "why": "same_view"}
            st["last_view"] = {"scr": scr, "sub": p.get("sub"), "at": now}
            p.setdefault("from", st.get("last_screen") or "launch")
            st["last_screen"] = scr
        if e == "settings_snapshot":
            st["analytics.snapshotAt"] = now
        out = _record(data, st, e, p, scr, ms, o, signed_in, policy, default_org, now)
        a = ACTION_FOR.get(e)
        if out["queued"] and a and not (e == "rec_uploaded" and p.get("auto") is True):
            _record(data, st, "action", {"name": a}, st.get("last_screen") or "launch", None, o, signed_in, policy,
                    default_org, now)
            out["action"] = a
        save_state(data, st)
    return dict(out, ok=True)


# MARK: launch and quit (the Mac's UserDefaults keys analytics.lastVersion, analytics.cleanQuit, analytics.snapshotAt)

def snapshot_due(last: Optional[float], now: float) -> bool:
    if last is None:
        return True
    a, b = dt.datetime.fromtimestamp(last).date(), dt.datetime.fromtimestamp(now).date()
    return a != b and now > last


def launch(data: Path, app_version: str, ms_to_ready: Optional[int], signed_in: bool, policy: Dict[str, str],
           default_org: Optional[str], now: Optional[float] = None) -> dict:
    """AnalyticsTracker.launchFacts: a new session; app_launch, perf app_ready, app_update, crash_prev_session."""
    now = time.time() if now is None else now
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        last_v, clean_q = st.get("analytics.lastVersion"), st.get("analytics.cleanQuit")
        st["session"] = {"id": str(uuid.uuid4()), "seq": 0, "started": now, "last": now}
        st["last_screen"] = "launch"
        st["analytics.lastVersion"] = app_version
        st["analytics.cleanQuit"] = False
        save_state(data, st)
    frm = last_v if (isinstance(last_v, str) and last_v != app_version and version_or(last_v, None)
                     and version_or(app_version, None)) else None
    kw = dict(signed_in=signed_in, policy=policy, default_org=default_org, now=now)
    p = {"cold": True, "after_update": frm is not None}
    if ms_to_ready is not None and 0 <= ms_to_ready <= 3_600_000:
        p["ms_to_ready"] = ms_to_ready
    sent = [track(data, "app_launch", p, **kw)]
    if "ms_to_ready" in p:
        sent.append(track(data, "perf", {"what": "app_ready", "ok": True}, ms=ms_to_ready, **kw))
    if frm:
        sent.append(track(data, "app_update", {"from": frm, "to": app_version}, **kw))
    if clean_q is False:
        sent.append(track(data, "crash_prev_session", {}, **kw))
    return {"ok": True, "queued": sum(1 for x in sent if x.get("queued")), "updated_from": frm,
            "crashed": clean_q is False, "snapshot_due": snapshot_due(_num(st.get("analytics.snapshotAt")), now)}


def snapshot_props(data: Path, facts: dict, ui_lang: str = "") -> dict:
    """AnalyticsTracker.snapshotIfDue: how the app is set up, as types and buckets (spec 6.2). The shell adds only
    what lives in Credential Manager or its own files, as yes or no and counts (`facts`): google, notion, hubspot,
    calendars. Never a name, a key or an address."""
    from . import ai_setup, recording, projects
    ai = ai_setup.read_settings(data)
    raw = read_json(Path(data) / "settings.json") or {}
    try:
        rec = recording.load(data)
    except Exception:
        rec = {}
    try:
        reg = projects.Registry(data).projects
    except Exception:
        reg = []
    ent = read_json(Path(data) / "state" / "entitlements.json") or {}
    chain = [e for e in ai.get("chain") or [] if isinstance(e, dict) and e.get("on", True) is not False]
    theme = raw.get("appearance") if raw.get("appearance") in ("system", "light", "dark") else "system"
    lang = ui_lang or settings(data)["uiLanguage"]
    n = lambda k: facts.get(k) if isinstance(facts.get(k), int) and not isinstance(facts.get(k), bool) else 0
    return {"route_prep": provider(ai.get("prep")), "route_live": provider(ai.get("tips")),
            "route_notes": provider(ai.get("after")), "route_sheet": provider(ai.get("prep")),
            "fallback_chain": min(len(chain), 100) if ai.get("autoSwitch") else 0,
            "tracker_on": raw.get("moduleTracker") is not False,
            "recording_auto": rec.get("auto") is True,
            "server_sync": any(p.get("serverSync") is True for p in reg),
            "local_llm": ai.get("localFallback") is True,
            "theme": theme, "ui_lang": "uk" if lang.startswith("uk") else "en",
            "projects": bucket(sum(1 for p in reg if not p.get("sample"))),
            "orgs": bucket(len(ent.get("orgs") or []) if isinstance(ent.get("orgs"), list) else 0),
            "google": facts.get("google") is True, "notion": facts.get("notion") is True,
            "hubspot": facts.get("hubspot") is True, "calendars": bucket(n("calendars"))}


def snapshot(data: Path, facts: dict, ui_lang: str, signed_in: bool, policy: Dict[str, str], default_org: Optional[str],
             force: bool = False, now: Optional[float] = None) -> dict:
    """settings_snapshot once a day at the first launch of the day (or `force`: after an install or an AI change)."""
    now = time.time() if now is None else now
    if not force and not snapshot_due(_num(load_state(data).get("analytics.snapshotAt")), now):
        return {"ok": True, "queued": False, "why": "not_due"}
    return track(data, "settings_snapshot", snapshot_props(data, facts, ui_lang), signed_in=signed_in, policy=policy,
                 default_org=default_org, now=now)


def mark_clean(data: Path, clean: bool = True) -> dict:
    """PB-471: only the clean-quit mark, no event, no session, no network. The Windows shell writes it right before the
    updater's installer ends the app (no Exit event comes then) and at Exit when the `quit` step failed, and takes it
    back (`clean=False`) when an install failed and the app goes on. A killed process writes nothing, so the next
    launch still says crash."""
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        st["analytics.cleanQuit"] = bool(clean)
        save_state(data, st)
    return {"ok": True, "clean": bool(clean)}


def quit_app(data: Path, h: dict, signed_in: bool, policy: Dict[str, str], default_org: Optional[str],
             now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    st = load_state(data)
    started = _num((st.get("session") or {}).get("started")) if isinstance(st.get("session"), dict) else None
    mins = int((now - started) / 60) if started else 0
    r = track(data, "app_quit", {"session_min": min(max(mins, 0), 1440)}, signed_in=signed_in, policy=policy,
              default_org=default_org, now=now)
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        st["analytics.cleanQuit"] = True
        save_state(data, st)
        n = seal(data, h, now)
    return {"ok": True, "queued": bool(r.get("queued")), "sealed": n}


# MARK: a call's events (CallAsks, CallQualityEvents, CallUsageEvents)

def call_asks(tips_file: Path) -> int:
    """PB-177: the asks of a whole tips file, counted by the same function that writes the quality file's asks."""
    from . import quality
    return quality.asks(rows(tips_file))["asks"]


def shown_tips(tips_file: Path) -> int:
    """call_ended.tips when the shell has no count: the cards of the tips file by tipLine's rule."""
    from . import quality
    kinds = set(catalog()["values"].get("tip_shown.kind") or []) - NOT_CARDS
    return len(quality.shown_cards(rows(tips_file), kinds))


def tips_shown(data: Path, tips_file: Path, o: Optional[str] = None, signed_in: bool = False,
               policy: Optional[Dict[str, str]] = None, default_org: Optional[str] = None,
               now: Optional[float] = None) -> dict:
    """AnalyticsTracker.tipLine for the Windows tips window: tip_shown {kind, provider} once per card of the tips file
    (the rule of shown_cards, so the count equals call_ended.tips), never its text. The shell runs it while a call
    shows new lines and once at its end; the cards already counted are kept per tips file in the state."""
    from . import ai_setup, quality
    now = time.time() if now is None else now
    kinds = set(catalog()["values"].get("tip_shown.kind") or []) - NOT_CARDS
    cards = quality.shown_cards(rows(tips_file), kinds)
    try:
        prov = provider(ai_setup.read_settings(data).get("tips"))
    except Exception:
        prov = "none"
    key = Path(tips_file).name
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        seen_all = st.get("tips_seen") if isinstance(st.get("tips_seen"), dict) else {}
        seen = set(seen_all.get(key) or [])
    new = [c for c in cards if str(c["uid"]) not in seen]
    queued = 0
    for c in new:
        r = track(data, "tip_shown", {"kind": snake(str(c["kind"])), "provider": prov}, o=o, signed_in=signed_in,
                  policy=policy, default_org=default_org, now=now)
        queued += 1 if r.get("queued") else 0
    with filelock.locked(lock_path(data)):
        st = load_state(data)
        seen_all = st.get("tips_seen") if isinstance(st.get("tips_seen"), dict) else {}
        seen_all[key] = sorted(set(seen_all.get(key) or []) | {str(c["uid"]) for c in new})
        # the last 5 calls are enough: a tips file only grows while its call runs
        st["tips_seen"] = dict(list(seen_all.items())[-5:])
        save_state(data, st)
    return {"ok": True, "cards": len(cards), "new": len(new), "queued": queued}


def call_ended_params(minutes: int, tips: int, rated: int, asks: int, recorded: bool, lines: Optional[int] = None,
                      stop_ms: Optional[int] = None, brief: Optional[str] = None, resumed: int = 0,
                      load: Optional[dict] = None) -> dict:
    """Analytics.callEnded (+ callEndedResumed, callEndedLoad)."""
    p = {"minutes": _clamp(minutes, 1440), "tips": tips, "rated": rated, "asks": _clamp(asks, 100_000),
         "recorded": recorded}
    if brief:
        p["brief"] = brief
    if lines is not None:
        p["lines"] = _clamp(lines, 100_000)
    if stop_ms is not None:
        p["stop_ms"] = _clamp(stop_ms, 3_600_000)
    if resumed > 0:
        p["resumed"] = min(resumed, 100)
    if load:
        p.update(call_load_params(load))
    return p


# PB-465: call_ended's load (rules/analytics.yaml, the same block as the server's). Mirror of Analytics.callLoad (Swift);
# spikes/m0/tests/fixtures/call_load_pb465.json holds the vectors both run. What is not known is left out.
LOAD_REASONS = ("manual", "benchmark", "battery", "thermal", "memory")       # transcriber.load_decision's reasons
SPEECH_MODELS = {"mlx-community/whisper-large-v3-turbo": "turbo", "mlx-community/whisper-large-v3-turbo-q4": "turbo_q4"}


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        return None
    return float(v)


def bucket_rtf(x: float) -> str:
    return "0-0.5" if x < 0.5 else "0.5-1" if x < 1 else "1-2" if x < 2 else "2+"


def bucket_queue(n: int) -> str:
    return "0" if n == 0 else "1" if n == 1 else "2-5" if n <= 5 else "6-20" if n <= 20 else "21+"


def energy_level(mw: float) -> str:
    return "low" if mw < 300 else "medium" if mw <= 1000 else "high"


def bucket_swap(mb: float) -> str:
    return "0" if mb <= 0 else "0-1" if mb < 1024 else "1-4" if mb < 4096 else "4-8" if mb < 8192 else "8+"


def mem_class(nbytes: float) -> str:
    gb = int(nbytes // 2 ** 30)
    return "8" if gb < 16 else "16" if gb < 24 else "24" if gb < 32 else "32" if gb < 64 else "64+"


def bucket_batt_hour(per_hour: float) -> str:
    return "0" if per_hour <= 0 else "0-10" if per_hour < 10 else "10-25" if per_hour < 25 else \
        "25-50" if per_hour < 50 else "50+"


def call_load_params(f: dict) -> dict:
    """The raw facts of one call (the shell's `load` block of call --ended) -> call_ended's load buckets."""
    f = f if isinstance(f, dict) else {}
    p: Dict[str, str] = {}
    rtf = _num(f.get("asr_rtf"))
    if rtf is not None and rtf >= 0:
        p["asr_rtf"] = bucket_rtf(rtf)
    q = _num(f.get("queue_peak"))
    if q is not None and q >= 0:
        p["queue_peak"] = bucket_queue(int(q))
    share = _num(f.get("battery_share"))
    if share is not None and 0 <= share <= 1:
        p["on_battery"] = bucket_pct(share * 100)
    mw = _num(f.get("energy_mw"))
    if mw is not None and mw >= 0:
        p["energy"] = energy_level(mw)
    if f.get("mem_pressure") in ("normal", "warn", "critical"):
        p["mem_pressure"] = f["mem_pressure"]
    sw = _num(f.get("swap_mb"))
    if sw is not None and sw >= 0:
        p["swap_peak"] = bucket_swap(sw)
    mem = _num(f.get("mem_bytes"))
    if mem is not None and mem > 0:
        p["mem_class"] = mem_class(mem)
    if f.get("load_mode") in ("full", "light"):
        p["load_mode"] = f["load_mode"]
        r = f.get("load_reason")
        p["load_reason"] = "none" if r is None else r if r in LOAD_REASONS else "other"
    model = f.get("asr_model")
    if isinstance(model, str) and model:
        p["speech_model"] = SPEECH_MODELS.get(model, "other")
    mins, a, b = _num(f.get("minutes")), _num(f.get("batt_start")), _num(f.get("batt_end"))
    if f.get("all_battery") is True and mins is not None and mins >= 5 and a is not None and b is not None \
            and 0 <= b <= a <= 100:
        p["battery_per_hour"] = bucket_batt_hour((a - b) / (mins / 60))
    return p


def is_final(q: dict) -> bool:
    j = q.get("judge")
    if isinstance(j, dict) and isinstance(j.get("state"), str):
        return j["state"] in ("done", "partial", "failed", "expired", "not_eligible")
    e = q.get("eligibility")
    if isinstance(e, dict) and _bool(e.get("eligible")) is not None:
        return not e["eligible"]
    return False


def _sent(q: dict) -> dict:
    return q.get("sent") if isinstance(q.get("sent"), dict) else {}


def judged(q: dict) -> bool:
    j = q.get("judge")
    if not isinstance(j, dict) or j.get("state") not in ("done", "partial"):
        return False
    if _bool(j.get("send")) is False:
        return False
    return not (isinstance(j.get("why"), str) and j["why"] in ("off", "analytics_off"))


def why_of(q: dict) -> Optional[str]:
    j = q.get("judge") if isinstance(q.get("judge"), dict) else None
    s = j.get("state") if j else None
    if judged(q):
        return "partial" if s == "partial" else "judged"
    jw = j.get("why") if j else None
    if isinstance(jw, str) and jw and jw != "judged":
        return jw
    if s in ("partial", "failed", "expired"):
        return s
    el = q.get("eligibility") if isinstance(q.get("eligibility"), dict) else {}
    ew = el.get("why") if isinstance(el.get("why"), str) else None
    return None if ew == "judged" else ew


def storage_mode(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return "local" if v is None else None
    return v if valid("call_quality", "storage_mode", "storage_mode", v) else None


def is_scored_tip(t: Any) -> bool:
    return (isinstance(t, dict) and t.get("kind") in (catalog()["enums"].get("quality_tip_kind") or [])
            and _int(t.get("useful")) is not None)


def call_quality_params(q: dict, personal: bool, quality: bool) -> dict:
    call = q.get("call") if isinstance(q.get("call"), dict) else {}
    local = q.get("local") if isinstance(q.get("local"), dict) else {}
    is_j = personal and quality and judged(q)
    p: Dict[str, Any] = {"judged": is_j}
    m = storage_mode(call.get("storage_mode"))
    if m:
        p["storage_mode"] = m
    w = why_of(q)
    j = q.get("judge") if isinstance(q.get("judge"), dict) else {}
    if j.get("state") in ("done", "partial") and not (personal and quality) and not (w in ("off", "analytics_off")):
        p["why"] = "off" if personal else "analytics_off"
    elif w:
        p["why"] = w
    if isinstance(call.get("type"), str):
        p["type"] = call_type(call["type"])
    if isinstance(call.get("brief"), str):
        p["brief"] = call["brief"]
    _put(p, "minutes", call.get("minutes"), 1440)
    for k, src in (("tips", "tips_shown"), ("late", "late"), ("retracted", "retracted"), ("rated", "rated"),
                   ("used", "used"), ("not_useful", "not_useful"), ("asks", "asks"), ("asks_open", "asks_open")):
        _put(p, k, local.get(src), 100_000)
    _put(p, "lag_p50", local.get("lag_p50_s"), 86_400)
    _put(p, "lag_p90", local.get("lag_p90_s"), 86_400)
    if not is_j:
        return p
    tips = [t for t in (j.get("tips") if isinstance(j.get("tips"), list) else []) if is_scored_tip(t)]
    _put(p, "scored", j.get("tips_judged") if j.get("tips_judged") is not None else len(tips), 100_000)
    s = j.get("summary") if isinstance(j.get("summary"), dict) else {}
    u = _num(s.get("useful_avg"))
    if u is not None:
        p["useful_avg"] = _clamp(_round(u * 20), 100)
    for k in ("timely_pct", "correct_pct", "concrete_pct"):
        _put(p, k, s.get(k), 100)
    p["provider"] = provider(j.get("route") if isinstance(j.get("route"), str) else None)
    if isinstance(j.get("model"), str) and valid("call_quality", "model", "model", j["model"]):
        p["model"] = j["model"]
    _put(p, "judge_s", j.get("seconds"), 86_400)
    return p


def tip_scored_params(q: dict) -> List[dict]:
    j = q.get("judge") if isinstance(q.get("judge"), dict) else None
    if not j:
        return []
    call = q.get("call") if isinstance(q.get("call"), dict) else {}
    prov = provider(j.get("route") if isinstance(j.get("route"), str) else None)
    out = []
    for t in [t for t in (j.get("tips") if isinstance(j.get("tips"), list) else []) if is_scored_tip(t)][:MAX_TIPS]:
        p: Dict[str, Any] = {"kind": t.get("kind") or "", "provider": prov,
                             "rated": t["rated"] if isinstance(t.get("rated"), str) else "none"}
        if isinstance(call.get("type"), str):
            p["type"] = call_type(call["type"])
        if isinstance(call.get("brief"), str):
            p["brief"] = call["brief"]
        m = storage_mode(call.get("storage_mode"))
        if m:
            p["storage_mode"] = m
        _put(p, "useful", t.get("useful"), 5)
        for k in ("timely", "concrete", "redundant"):
            if _bool(t.get(k)) is not None:
                p[k] = t[k]
        if isinstance(t.get("correct"), str):
            p["correct"] = t["correct"]
        if isinstance(t.get("reason_code"), str):
            p["reason"] = t["reason_code"]          # the code only; `reason` (text) never leaves
        _put(p, "lag", t.get("lag_s"), 86_400)
        out.append(p)
    return out


def quality_events(q: dict, personal: bool, quality: bool) -> List[Tuple[str, dict]]:
    """CallQualityEvents.events: call_quality, then tip_scored for a judged call with both switches."""
    if _int(q.get("format_version")) != 1 or not is_final(q) or "call_quality" in _sent(q):
        return []
    out = [("call_quality", call_quality_params(q, personal, quality))]
    if personal and quality and judged(q):
        out += [("tip_scored", p) for p in tip_scored_params(q)]
    return out


def _write_if_same(path: Path, before: bytes, out: dict) -> bool:
    """`sent` is written only while the file is still the bytes that were read (CQ2 or the judge may rewrite it)."""
    try:
        if Path(path).read_bytes() != before:
            return False
        atomic_write(path, (json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        return True
    except OSError:
        return False


def quality_send_once(path: Path, personal: bool, quality: bool, may: bool, now: float,
                      track_fn: Callable[[str, dict], None]) -> int:
    try:
        d = Path(path).read_bytes()
        q = json.loads(d.decode("utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(q, dict):
        return 0
    evs = quality_events(q, personal, quality)
    if not evs:
        return 0
    out = dict(q)
    sent = dict(_sent(q))
    sent["call_quality"] = iso(now)
    sent["tip_scored"] = len(evs) - 1 if may else 0
    out["sent"] = sent
    if not _write_if_same(path, d, out) or not may:
        return 0
    for e, p in evs:
        track_fn(e, p)
    return len(evs)


def call_tag(stem: str) -> str:
    """CallTag.of(stem:): the first 6 bytes of SHA-256 of the stem, hex."""
    return hashlib.sha256(stem.encode("utf-8")).hexdigest()[:12]


def stem_of(quality_path: Path) -> str:
    s = Path(quality_path).name[:-len(QUALITY_SUFFIX)]
    return s[:-len(".named")] if s.endswith(".named") else s


def _nat(v: Any) -> int:
    n = _num(v)
    return 0 if n is None or math.isnan(n) or math.isinf(n) else max(0, _round(n))


def _live_role(role: Any) -> Optional[str]:
    return {"classify": "classify", "tip": "tips", "situation": "picture", "hedge_extra": "hedge"}.get(role)


def _add(s: dict, i: int, o: int, cr: int, cw: int, model: Any) -> None:
    s["req"] += 1
    s["in"] += i
    s["out"] += o
    s["cr"] += cr
    s["cw"] += cw
    if isinstance(model, str) and valid("call_usage", "classify_model", "model", model):
        s["models"][model] = s["models"].get(model, 0) + 1


def usage_params(prep: Optional[dict], llm: List[dict], ledger: List[dict], tag: str, minutes: Optional[int]) -> dict:
    """CallUsageEvents.params: per role req, in, out, cr, cw and the model used most; only integers and model ids."""
    def new():
        return {"req": 0, "in": 0, "out": 0, "cr": 0, "cw": 0, "models": {}}
    sums: Dict[str, dict] = {}
    if isinstance(prep, dict) and _nat(prep.get("runs")) > 0:
        s = new()
        _add(s, _nat(prep.get("input")), _nat(prep.get("output")), _nat(prep.get("cache_read")),
             _nat(prep.get("cache_write")), prep.get("model"))
        s["req"] = _nat(prep.get("runs"))
        sums["prep"] = s
    for r in llm:
        role = _live_role(r.get("role"))
        if role:
            _add(sums.setdefault(role, new()), _nat(r.get("input")), _nat(r.get("output")), _nat(r.get("cache_read")),
                 _nat(r.get("cache_write_5m")) + _nat(r.get("cache_write_1h")), r.get("model"))
    for r in ledger:
        if r.get("call") == tag and isinstance(r.get("job"), str) and r["job"].startswith("after"):
            _add(sums.setdefault("wrapup", new()), _nat(r.get("input")), _nat(r.get("output")),
                 _nat(r.get("cache_read")), _nat(r.get("cache_write")), r.get("model"))
    p: Dict[str, Any] = {}
    if minutes is not None:
        p["minutes"] = _clamp(minutes, 1440)
    for role in ROLES:
        s = sums.get(role)
        if not s or s["req"] <= 0:
            continue
        p[role + "_req"] = min(s["req"], 100_000)
        p[role + "_in"], p[role + "_out"], p[role + "_cr"], p[role + "_cw"] = s["in"], s["out"], s["cr"], s["cw"]
        if s["models"]:
            p[role + "_model"] = sorted(s["models"].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return p


def usage_send_once(path: Path, ledger: Callable[[], List[dict]], personal: bool, may: bool, now: float,
                    track_fn: Callable[[str, dict], None]) -> bool:
    """CallUsageEvents.sendOnce: call_usage of one final quality file at most once, 30 minutes after the call."""
    try:
        d = Path(path).read_bytes()
        q = json.loads(d.decode("utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(q, dict) or _int(q.get("format_version")) != 1 or not is_final(q) or "call_usage" in _sent(q):
        return False
    ended = parse_iso((q.get("call") or {}).get("ended")) if isinstance(q.get("call"), dict) else None
    if ended is not None and now - ended < SETTLE_S:
        return False
    go = personal and may
    p: dict = {}
    if go:
        stem = stem_of(path)
        minutes = _int((q.get("call") or {}).get("minutes")) if isinstance(q.get("call"), dict) else None
        p = usage_params(read_json(Path(path).parent / (stem + PREP_SUFFIX)), rows(Path(path).parent / (stem + ".llm.jsonl")),
                         ledger(), call_tag(stem), minutes)
    out = dict(q)
    sent = dict(_sent(q))
    sent["call_usage"] = iso(now)
    out["sent"] = sent
    if not _write_if_same(path, d, out):
        return False
    if not go or not any(p.get(r + "_req") is not None for r in ROLES):
        return False
    track_fn("call_usage", p)
    return True


def recent_files(live: Path, now: float, days: int = SWEEP_DAYS) -> List[Path]:
    """CallQualityEvents.recentFiles: the quality files of a live folder's recent calls, both layouts."""
    cutoff = dt.datetime.fromtimestamp(now - days * 86400).strftime("%Y-%m-%d")

    def recent(n: str) -> bool:
        return re.match(r"^\d{4}-\d{2}-\d{2}-", n) is not None and n[:10] >= cutoff
    out: List[Path] = []
    try:
        names = sorted(os.listdir(live))
    except OSError:
        return out
    for n in names:
        if not recent(n):
            continue
        p = Path(live) / n
        if n.endswith(QUALITY_SUFFIX):
            out.append(p)
            continue
        if "." in n or not p.is_dir():
            continue
        for d in (p, p / call_layout.WORK_DIR):
            try:
                kids = sorted(os.listdir(d))
            except OSError:
                continue
            out += [d / c for c in kids if c.endswith(QUALITY_SUFFIX) and recent(c)]
    return out


def call_events(data: Path, md: Optional[Path] = None, live: Optional[Path] = None, ended: Optional[dict] = None,
                o: Optional[str] = None, signed_in: bool = False, policy: Optional[Dict[str, str]] = None,
                default_org: Optional[str] = None, now: Optional[float] = None) -> dict:
    """call_ended (with `ended`, at the call's end), then the sweep of the call's quality file (or of a live folder):
    call_quality, tip_scored and call_usage once the file is final, each once."""
    now = time.time() if now is None else now
    policy = policy or {}
    kw = dict(o=o, signed_in=signed_in, policy=policy, default_org=default_org, now=now)
    out: Dict[str, Any] = {"ok": True, "queued": []}

    def tr(e: str, p: dict) -> None:
        r = track(data, e, p, **kw)
        if r.get("queued"):
            out["queued"].append(e)
    if md is not None and ended is not None:
        tips_file = call_layout.sidecar_of(md, ".tips.jsonl")
        # the cards the window showed that the last run during the call did not count yet (tipLine)
        out["tips_shown"] = tips_shown(data, tips_file, **kw)["queued"] if tips_file.exists() else 0
        asks = call_asks(tips_file)
        tips = _int(ended.get("tips"))
        # without "recorded" the call's recording metadata says it (the Windows shell does not know it)
        recorded = ended.get("recorded") is True if "recorded" in ended else call_layout.recording_meta(md).exists()
        p = call_ended_params(minutes=_int(ended.get("minutes")) or 0,
                              tips=tips if tips is not None else shown_tips(tips_file),
                              rated=_int(ended.get("rated")) or 0, asks=asks, recorded=recorded,
                              lines=_int(ended.get("lines")), stop_ms=_int(ended.get("stop_ms")),
                              brief=ended.get("brief") if isinstance(ended.get("brief"), str) else None,
                              resumed=_int(ended.get("resumed")) or 0,
                              load=ended.get("load") if isinstance(ended.get("load"), dict) else None)   # PB-465
        out["asks"] = asks
        tr("call_ended", p)
    files = recent_files(live, now) if live is not None else (
        [call_layout.sidecar_of(md, QUALITY_SUFFIX)] if md is not None else [])
    personal, quality = personal_on(data), quality_on(data)
    may = may_go(o, default_org, personal, policy)
    cache: Dict[str, List[dict]] = {}

    def ledger() -> List[dict]:
        if "rows" not in cache:
            # PB-341: the archives of last month too (a call that crossed the month)
            from .cost import ledger_files, shift_month
            cache["rows"] = [r for p in ledger_files(Path(data) / "state" / "spend-ledger.jsonl",
                                                     shift_month(time.strftime("%Y-%m"), -1)) for r in rows(p)]
        return cache["rows"]
    for f in files:
        if Path(f).exists():
            quality_send_once(Path(f), personal, quality, may, now, tr)
            usage_send_once(Path(f), ledger, personal, may, now, tr)
    out["files"] = len(files)
    return out


# MARK: flush

def _valid_api(api: str) -> Optional[str]:
    api = (api or "").strip().rstrip("/")
    if re.match(r"^https://[^/]+", api) or re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", api):
        return api
    return None


def post_anonymous_h(url: str, data: bytes, timeout: float = 20.0) -> Tuple[int, Optional[str]]:
    """TelemetrySender/AnalyticsTracker.post: Content-Type and User-Agent Pacenote, no account. (status, Retry-After):
    0 when offline."""
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "Pacenote"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Retry-After")
    except urllib.error.HTTPError as e:
        return e.code, (e.headers.get("Retry-After") if e.headers else None)
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return 0, None


def post_anonymous(url: str, data: bytes, timeout: float = 20.0) -> int:
    return post_anonymous_h(url, data, timeout)[0]


class _Account:
    """The signed-in route: one refresh for the whole flush, one more after a 401 (PacenoteAccount.call)."""

    def __init__(self, api: str, version: str, session: Optional[dict], now: float):
        from . import pn_account
        self.pn, self.now = pn_account, now
        self.srv = pn_account.Server(api, version)
        self.session, self.access, self.ended = session, None, False
        self.retry_after: Optional[str] = None        # PB-338: the Retry-After of the last answer

    def signed_in(self) -> bool:
        return not self.ended and shell_access.signed(self.session)

    def _refresh(self, stale: bool = False) -> bool:
        try:
            s2, access, early = self.pn.refreshed(self.srv, self.session, self.now, stale)
        except self.pn.Offline:
            return False
        if early is not None:
            if early.get("ended") or early.get("signed_in") is False:
                self.ended, self.session = bool(early.get("ended")), None
            return False
        self.session, self.access = s2, access
        return True

    def post(self, b: dict) -> int:
        if not self.access and not self._refresh():
            return 0
        self.retry_after = None
        try:
            st, _, hd = self.srv.call("POST", "/v1/telemetry/events", b, token=self.access)
            if st == 401:
                self.access = None
                if not self._refresh(stale=True):
                    return 401
                st, _, hd = self.srv.call("POST", "/v1/telemetry/events", b, token=self.access)
            self.retry_after = (hd or {}).get("retry-after")
            return st
        except self.pn.Offline:
            return 0


def flush(data: Path, api: str, session: Optional[dict], h: dict, version: str = "dev", force: bool = False,
          sign_out: bool = False, policy: Optional[Dict[str, str]] = None, default_org: Optional[str] = None,
          now: Optional[float] = None) -> dict:
    """AnalyticsTracker.flush: seals the open events and sends the batches, oldest first; stops at the first
    failure and waits unless `force`. `sign_out` (signingOut): after the send, what waits for this account goes."""
    now = time.time() if now is None else now
    policy = policy or {}
    force = force or sign_out
    base = _valid_api(api)
    with open(lock_path(data).with_name("analytics-flush.lock"), "a+") as fl:
        if not filelock.try_lock(fl):
            return {"ok": True, "busy": True, "sent": 0}
        with filelock.locked(lock_path(data)):
            st = load_state(data)
            # PB-338: the server's "not before" (Retry-After) holds every send, `force` included; it is kept in the state
            # file, so a restart reads it. A sign-out still seals and drops what waits for the account (below).
            hold = _num(st.get("hold_until")) or 0
            held = now < hold
            if hold and not held:
                st.pop("hold_until", None)
                save_state(data, st)
            if held and not sign_out:
                return {"ok": True, "sent": 0, "held": "retry_after", "retry_in": int(math.ceil(hold - now)),
                        "waiting": len(batches(data))}
            nt = _num(st.get("next_try")) or 0
            if not force and now < nt and not held:
                return {"ok": True, "sent": 0, "held": "backoff", "retry_in": int(nt - now),
                        "waiting": len(batches(data))}
            seal(data, h, now)
            personal = personal_on(data)
            if not personal and not any_policy_on(policy):
                # nothing may go and nothing is kept for later (the switch is off, no organization asks for it)
                return {"ok": True, "sent": 0, "cleared": clear_queue(data), "waiting": 0}
            if not personal:
                keep_only_org_shared(data, policy, default_org, h, now)
            todo = [] if held else batches(data)
        if base is None:
            return {"ok": False, "error": "no_server", "sent": 0, "waiting": len(todo)}
        acct = _Account(base, version, session, now)
        res: Dict[str, Any] = {"ok": True, "sent": 0, "events_sent": 0, "dropped": 0, "skipped": 0, "signed_out": 0,
                               "sends": []}
        failed = False
        for u in todo:
            b = read_batch(u)
            if b is None:
                with filelock.locked(lock_path(data)):
                    u.unlink(missing_ok=True)
                continue
            route, bd = b
            count = len(bd.get("events") or [])
            if route == "events":
                if not acct.signed_in():
                    res["signed_out"] += 1          # waits for sign-in (spec 8.1)
                    continue
                status = acct.post(bd)
                if not acct.signed_in():            # the session ended or was signed out: the batch waits for a sign-in
                    res["signed_out"] += 1
                    continue
                retry_after = acct.retry_after
            else:
                status, retry_after = post_anonymous_h(base + "/v1/telemetry/batch", jdump(bd).encode("utf-8"))
            oc = outcome(status)
            res["sends"].append({"route": route, "status": status, "events": count, "outcome": oc,
                                 "host": urllib.parse.urlsplit(base).hostname or "?"})
            with filelock.locked(lock_path(data)):
                st = load_state(data)
                if oc in ("done", "drop"):
                    u.unlink(missing_ok=True)
                    st["failures"], st["next_try"] = 0, 0
                    st.pop("hold_until", None)
                    res["sent" if oc == "done" else "dropped"] += 1
                    if oc == "done":
                        res["events_sent"] += count
                elif oc == "skip":
                    # PB-199: refused for good by this server; the newer batches still go, this one after 14 days
                    res["skipped"] += 1
                    if stale(u.name, now):
                        u.unlink(missing_ok=True)
                else:
                    st["failures"] = (_int(st.get("failures")) or 0) + 1
                    wait = retry_wait(status, retry_after, st["failures"], now)
                    st["next_try"] = now + wait
                    if status == 429 or retry_after:          # PB-338: the server's word is kept on disk
                        st["hold_until"] = now + wait
                    res["retry_in"] = int(wait)
                    failed = True
                save_state(data, st)
            if failed:
                break
        with filelock.locked(lock_path(data)):
            if sign_out:
                seal(data, h, now)
                res["dropped_signed_in"] = filter_queue(data, lambda r, _e: r != "events")
            res["waiting"] = len(batches(data))
    if acct.session is not None and acct.session is not session:
        res["session"] = acct.session
    if acct.ended:
        res["ended"] = True
    return res


def preview(data: Path, h: dict, now: Optional[float] = None) -> dict:
    """Show what is sent: the batches waiting and the open events as they will go (usage/next-batch.json)."""
    now = time.time() if now is None else now
    with filelock.locked(lock_path(data)):
        seal(data, h, now)
        waiting = []
        for p in batches(data):
            b = read_batch(p)
            if b:
                waiting.append({"route": "/v1/telemetry/events (signed in)" if b[0] == "events"
                                else "/v1/telemetry/batch (anonymous)", "body": b[1]})
    o = {"note": "Pacenote analytics v2: the batches waiting to go, as they will go. Never the words of a call, names, "
                 "titles or files.", "batches": waiting}
    # TelemetrySender.showWhatIsSent: and the weekly count of schema 1, while it still goes
    s = telemetry_state(data)
    w = week_due(s, now + WEEK_DAYS * 86400) or (local_day(now - WEEK_DAYS * 86400), local_day(now - 86400))
    o["weekly_counts"] = week_batch(data, w[0], w[1], s.get("install") or "", h.get("app_version") or "dev", h.get("ui_lang") or "")
    path = Path(data) / "usage" / "next-batch.json"
    atomic_write(path, (json.dumps(o, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return {"ok": True, "path": str(path), "batches": len(waiting)}


# MARK: CLI

def _obj(s: str) -> Optional[dict]:
    try:
        o = json.loads(s) if s else {}
    except ValueError:
        return None
    return o if isinstance(o, dict) else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote product analytics for the Windows client: one JSON answer")
    ap.add_argument("op", choices=("consent", "track", "call", "flush", "launch", "quit", "clean", "preview", "snapshot", "weekly", "tips"))
    ap.add_argument("--get", action="store_true")
    ap.add_argument("--on", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--event", default="")
    ap.add_argument("--props", default="{}")
    ap.add_argument("--scr", default=None)
    ap.add_argument("--ms", type=int, default=None)
    ap.add_argument("--org", default="")
    ap.add_argument("--signed-in", action="store_true")
    ap.add_argument("--policy", default="{}", help='the signed usage_analytics policies: {"<org id>": "on"}')
    ap.add_argument("--default-org", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--live", default="")
    ap.add_argument("--ended", default="", help="call_ended facts at the call's end (JSON)")
    ap.add_argument("--api", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--worker", default="", help="the line's Worker for the weekly batch when the server is down")
    ap.add_argument("--sign-out", action="store_true")
    ap.add_argument("--app-version", default="dev")
    ap.add_argument("--build", default="")
    ap.add_argument("--ui-lang", default="")
    ap.add_argument("--line", default="")
    ap.add_argument("--ms-to-ready", type=int, default=None)
    a = ap.parse_args(argv)
    data = data_dir()
    policy = _obj(a.policy)
    props = _obj(a.props)
    if policy is None or props is None:
        sys.stdout.write(json.dumps({"ok": False, "error": "bad_request"}) + "\n")
        return 2
    policy = {str(k): v for k, v in policy.items() if isinstance(v, str)}
    dorg = a.default_org or None
    now = time.time()

    def hdr() -> dict:
        return header_of(data, a.app_version, a.build, a.ui_lang, a.line, now)
    if a.op == "consent":
        out = consent(data, True if a.on else False if a.off else None, policy, dorg,
                      hdr() if a.off else {}, now)
    elif a.op == "track":
        out = track(data, a.event, props, scr=a.scr, ms=a.ms, o=a.org or None, signed_in=a.signed_in, policy=policy,
                    default_org=dorg, now=now)
    elif a.op == "call":
        ended = _obj(a.ended) if a.ended else None
        if (a.ended and ended is None) or not (a.file or a.live):
            out = {"ok": False, "error": "bad_request"}
        else:
            out = call_events(data, Path(a.file) if a.file else None, Path(a.live) if a.live else None, ended,
                              o=a.org or None, signed_in=a.signed_in, policy=policy, default_org=dorg, now=now)
    elif a.op == "flush":
        try:
            req = shell_access.read_request()
        except ValueError:
            req = None
        if not isinstance(req, dict):
            sys.stdout.write(json.dumps({"ok": False, "error": "bad_request"}) + "\n")
            return 2
        s = req.get("session") if isinstance(req.get("session"), dict) else None
        out = flush(data, a.api, s, hdr(), a.app_version, a.force, a.sign_out, policy, dorg, now)
    elif a.op == "launch":
        out = launch(data, a.app_version, a.ms_to_ready, a.signed_in, policy, dorg, now)
    elif a.op == "quit":
        out = quit_app(data, hdr(), a.signed_in, policy, dorg, now)
    elif a.op == "clean":
        out = mark_clean(data, not a.off)
    elif a.op == "weekly":
        out = weekly(data, a.api, a.app_version, a.ui_lang, a.worker, now)
    elif a.op == "tips":
        out = tips_shown(data, Path(a.file), o=a.org or None, signed_in=a.signed_in, policy=policy, default_org=dorg,
                         now=now) if a.file else {"ok": False, "error": "bad_request"}
    elif a.op == "snapshot":
        out = snapshot(data, props, a.ui_lang, a.signed_in, policy, dorg, force=a.force, now=now)
    else:
        out = preview(data, hdr(), now)
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
