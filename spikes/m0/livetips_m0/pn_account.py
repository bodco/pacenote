"""W12 (parity G1, G3; slice 5): the Pacenote account of the Windows client, in the core.

The Mac does this in Swift (`LiveTipsCore/PacenoteServer.swift`, `EmailAuth.swift`, `TwoFactor.swift`,
`Entitlements.swift`, `LiveTips/PacenoteAccount.swift`, `EntitlementsStore.swift`). Windows keeps the logic here, so
the shell only stores the session in Credential Manager and runs this module:

    python -m livetips_m0.pn_account --api https://<line server> [--keys '<kid -> key json>']

One JSON request on stdin, one JSON answer on stdout. The Windows shell keeps the refresh token to itself: only op
`refresh` gets it, any other op asks the shell for an access token (shell_access). Secrets travel only over stdin and
are never printed or logged. Requests: `{"op": ..., ...}`; the shell adds `session` (the saved one, if any),
`device_name` and `app_version`.

ops: methods, login, two_factor, register, verify, resend, forgot, reset, status, rights, logout, console_handoff,
google, google_link;
W15 (G2), two-factor sign-in in Settings: two_factor_status, two_factor_setup, two_factor_confirm,
two_factor_recovery, two_factor_off; refresh (only the shell's session.rs: a new token pair).

The answer: `{"ok": bool, ...}`. `session` in an answer is the new session to save (the refresh token rotates on every
use), `ended: true` means forget the saved session (signed out, or the server ended it). `error` is
`{"key": <i18n key>, "args": {...}, "type": <server type>, "status": <HTTP status>}`. Everything else is for the page.

Sign-in is email and password (server 0.13.0, B13) or Google (parity G1, PacenoteAccount.finishSignIn): the shell gets
Google's ID token with `livetips_m0.gcal idtoken` (only `openid email profile`, apart from the calendar's Google
accounts) and sends it here once as `id_token` (op google, POST /v1/auth/google). A 409 `link_required` (the address
has a password account) answers `link` (id, email, expires_in); op google_link sends that id with the password
(POST /v1/auth/google/link) and signs in. The ID token is never kept or printed. Entitlements are the server's signed records (Ed25519, `kid` keys of the build variant,
`app/variants/<id>.json > entitlementKeys`), checked on every read, cached in `<data>/state/entitlements.json` in the
Mac's format; offline never takes anything away (spec 6.3).
"""
import argparse
import base64
import json
import math
import os
import re
import secrets
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import ed25519_pure, shell_access

PROBLEMS_HEADER = ("Pacenote-Problems", "2")
REFRESH_EVERY_S = 6 * 3600
# The server's DeviceInfo.platform. A server before the Windows value (0.21.0 and older) knows only macos and web; the
# client then says web, the closest true answer (not a Mac).
PLATFORM = "windows"
PLATFORM_FALLBACK = "web"

# Catalog version 1 (server catalog.yaml), as `Entitlements.builtInCatalog` on the Mac: id -> (kind, levels, default,
# available). Local modules open at their default, server and metered ones closed.
ON = ["off", "on"]
BUILT_IN_CATALOG = {
    "live_tips": ("local", ON, "on", True), "meeting_sheet": ("local", ["off", "quick", "expert"], "expert", True),
    "presentation": ("local", ON, "on", True), "recording": ("local", ["off", "audio", "video"], "video", True),
    "drive": ("local", ON, "on", True), "transcribe": ("local", ON, "on", True), "search": ("local", ON, "on", True),
    "series": ("local", ON, "on", True), "followup": ("local", ON, "on", True), "registers": ("local", ON, "on", True),
    "notion": ("local", ["off", "read", "write"], "write", True), "sales": ("local", ["off", "bant", "full"], "full", True),
    "learning": ("local", ON, "on", True), "call_agent": ("local", ON, "on", True),
    "server_sync": ("server", ON, "off", True), "teams": ("server", ON, "off", True),
    "manager_view": ("server", ON, "off", True), "c_level": ("server", ON, "off", True),
    "org_projects": ("server", ON, "off", True), "project_context": ("server", ["off", "shared", "index"], "off", True),
    "org_policy": ("server", ["off", "basic", "full"], "off", True),
    "pacenote_ai_tips": ("metered", ON, "off", False), "server_prep": ("metered", ON, "off", False),
}
QUOTA_MODULE = {"seats": "teams", "storage_mb": "server_sync", "history_months": "server_sync",
                "tip_minutes": "pacenote_ai_tips", "server_prep": "server_prep",
                "index_sources": "project_context", "org_projects_max": "org_projects"}


# MARK: small helpers

def unb64url(s: str) -> Optional[bytes]:
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except (ValueError, TypeError):
        return None


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: Any) -> Optional[float]:
    if not isinstance(s, str) or not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def clean_email(s: str) -> str:
    return (s or "").strip()


def email_looks_valid(s: str) -> bool:
    e = clean_email(s)
    return len(e) <= 254 and re.fullmatch(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+", e) is not None


def password_problem(s: str) -> Optional[str]:
    """The local part of the server's rule: 10 to 128 code points after NFKC. None when fine, else the reason."""
    n = len(unicodedata.normalize("NFKC", s or ""))
    return "too_short" if n < 10 else "too_long" if n > 128 else None


def code_digits(s: str, n: int = 8) -> str:
    return "".join(ch for ch in (s or "") if ch in "0123456789")[:n]


def mail_locale(ui: str) -> str:
    return "uk" if (ui or "").lower().startswith("uk") else "en"


def device_info(name: str, version: str, platform: str = PLATFORM) -> dict:
    n = (name or "").strip()[:100]
    return {"name": n or "Windows PC", "platform": platform, "app_version": (version or "dev")[:40]}


def access_identity(token: str) -> Optional[Tuple[str, str]]:
    """The user and device ids inside the server's access token (`pna_` + base64url `user|device|exp`). Not a check
    of the token (the server does that); only who this session is, for the entitlements cache."""
    if not isinstance(token, str) or not token.startswith("pna_"):
        return None
    raw = unb64url(token[4:].split(".", 1)[0])
    try:
        parts = raw.decode("utf-8").split("|") if raw else []
    except UnicodeDecodeError:
        return None
    if len(parts) != 3 or len(parts[0]) < 32 or len(parts[1]) < 32:
        return None
    return parts[0].lower(), parts[1].lower()


def tokens(o: dict, now: float) -> Optional[dict]:
    """A TokenPair from a sign-in or /v1/auth/refresh. The access token counts as expired a minute early."""
    a, r = o.get("access_token"), o.get("refresh_token")
    if not isinstance(a, str) or not a or not isinstance(r, str) or not r:
        return None
    ae = o.get("access_expires_in") if isinstance(o.get("access_expires_in"), int) else 900
    re_ = o.get("refresh_expires_in") if isinstance(o.get("refresh_expires_in"), int) else 60 * 24 * 3600
    return {"access": a, "access_expires": now + max(ae - 60, 30), "refresh": r, "refresh_expires": now + re_}


def session_from(t: dict, email: str, name: str, now: float, old: Optional[dict] = None) -> dict:
    """What the shell keeps in Credential Manager: the refresh token, who signed in, and the ids of the access token."""
    s = dict(old or {})
    s.update({"refresh_token": t["refresh"], "refresh_expires": iso(t["refresh_expires"])})
    if email:
        s["email"] = clean_email(email)
    if name:
        s["name"] = name
    s.setdefault("email", "")
    s.setdefault("name", "")
    s.setdefault("signed_in", iso(now))
    ident = access_identity(t["access"])
    if ident:
        s["user_id"], s["device_id"] = ident
    return s


# MARK: server answers

def problem_of(status: int, body: Any, retry_after: Optional[str] = None) -> dict:
    """An error answer of the sign-in routes (RFC 9457 with a short `type`)."""
    o = body if isinstance(body, dict) else {}
    t = o.get("type") if isinstance(o.get("type"), str) else ""
    if "/" in t:
        t = t.rsplit("/", 1)[-1]
    wait = None
    if retry_after and retry_after.strip().isdigit():
        wait = int(retry_after.strip())
    elif isinstance(o.get("retry_after"), int):
        wait = o["retry_after"]
    return {"status": status, "type": t, "attempts_left": o.get("attempts_left") if isinstance(o.get("attempts_left"), int) else None,
            "retry_after": max(1, wait) if wait is not None else None, "reason": o.get("reason") or "",
            "detail": str(o.get("detail") or o.get("title") or "")[:160] if isinstance(o.get("detail") or o.get("title"), str) else ""}


def countdown(seconds: Optional[int]) -> str:
    s = max(0, int(seconds or 0))
    return "{}:{:02d}".format(s // 60, s % 60)


WEAK = {"too_long": "account.err.weakLong", "common": "account.err.weakCommon", "contains_email": "account.err.weakEmail"}


def message(p: dict, context: str = "signIn") -> dict:
    """The page's words for an answer: an i18n key of the Windows window and its values (EmailAuth.authMessage)."""
    t, st = p.get("type", ""), p.get("status", 0)
    time_ = countdown(p.get("retry_after"))
    keys = {
        "locked": ("account.err.locked", {"time": time_}), "code_limit": ("account.err.codeLimit", {}),
        "resend_wait": ("account.err.resendWait", {"time": time_}), "code_expired": ("account.err.codeExpired", {}),
        "challenge_expired": ("account.err.codeExpired", {}),
        "invalid_email": ("account.err.emailFormat", {}), "undeliverable": ("account.err.undeliverable", {}),
        "email_signin_off": ("account.err.off", {}), "email_taken": ("account.err.emailTaken", {}),
        "link_required": ("account.err.linkRequired", {}),
        "link_expired": ("account.err.linkExpired", {}), "google_taken": ("account.err.googleTaken", {}),
    }
    if context == "google" and t == "email_taken":
        # the Google route's email_taken: the address belongs to an account of another Google account (D48.6)
        key, args = "account.err.googleEmailTaken", {}
    elif context == "google" and st == 401:
        key, args = "account.err.googleRefused", {}
    elif t == "invalid_credentials":
        key, args = "account.err.credentials", {}
    elif t == "invalid_code":
        n = p.get("attempts_left")
        key, args = ("account.err.codeSpent", {}) if n is not None and n <= 0 else ("account.err.code", {"n": n if n is not None else 0})
    elif t == "weak_password":
        key, args = WEAK.get(p.get("reason", ""), "account.err.weakShort"), {}
    elif t in keys:
        key, args = keys[t]
    elif st == 429:
        key, args = "account.err.locked", {"time": time_}
    elif st == 503:
        key, args = "account.err.off", {}
    elif st == 426:
        key, args = "account.err.update", {}
    else:
        key, args = "account.err.server", {"code": st, "msg": p.get("detail") or "HTTP {}".format(st)}
    return {"key": key, "args": args, "type": t, "status": st}


def two_factor_challenge(status: int, body: Any, now: float) -> Optional[dict]:
    """401 `two_factor_required` after a right password: the code comes next (TwoFactor.challenge)."""
    if status not in (200, 401, 403) or not isinstance(body, dict):
        return None
    t = str(body.get("type") or "").rsplit("/", 1)[-1]
    cid = body.get("challenge_id")
    if t != "two_factor_required" or not isinstance(cid, str) or not cid:
        return None
    life = max(60, body.get("expires_in") if isinstance(body.get("expires_in"), int) else 300)
    return {"challenge_id": cid, "expires": iso(now + life)}


def proof(s: str) -> Optional[dict]:
    """A code from the authenticator app (six digits) or a recovery code (letters and digits, at least one letter)."""
    digits = code_digits(s, 6)
    alnum = [ch for ch in (s or "") if ch.isascii() and ch.isalnum()]
    if len(digits) == 6 and len(alnum) == 6:
        return {"code": digits}
    r = "".join(ch for ch in (s or "").lower() if ch.isascii() and ch.isalnum())[:32]
    return {"recovery_code": r} if len(r) >= 8 and any(ch.isalpha() for ch in r) else None


def me_summary(o: dict) -> Optional[dict]:
    """GET /v1/me as the page needs it (PacenoteServer.me)."""
    u = o.get("user") if isinstance(o, dict) else None
    if not isinstance(u, dict) or not isinstance(u.get("email"), str):
        return None
    orgs = []
    for g in o.get("organizations") or []:
        if isinstance(g, dict) and isinstance(g.get("id"), str):
            orgs.append({"id": g["id"].lower(), "name": g.get("name") or "", "kind": g.get("kind") or "",
                         "role": g.get("org_role") or "", "plan": g.get("plan") or "",
                         "etag": g.get("entitlements_etag") or "",
                         # W15 (G6): Org.canManage (B6b contract 6), for where the console opens
                         "manages": (g.get("kind") == "team") and ((g.get("org_role") in ("owner", "admin"))
                                                                    or g.get("c_level") is True or bool(g.get("leads_teams")))})
    personal = next((g for g in orgs if g["kind"] == "personal"), None)
    default = (o.get("default_org_id") or "").lower()
    if not any(g["id"] == default for g in orgs):
        default = personal["id"] if personal else (orgs[0]["id"] if orgs else "")
    return {"email": u["email"], "name": u.get("name") or "", "user_id": (u.get("id") or "").lower(), "orgs": orgs,
            "default_org": default, "pending_invites": o.get("pending_invites") if isinstance(o.get("pending_invites"), int) else 0}


# MARK: entitlements (Entitlements.swift)

def verify_jws(token: str, keys: Dict[str, str]) -> Optional[dict]:
    """The payload of a JWS compact token signed (EdDSA) by one of `keys` (kid -> raw 32 bytes base64url)."""
    if not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    hd, bd, sig = (unb64url(x) for x in parts)
    if hd is None or bd is None or sig is None:
        return None
    try:
        head = json.loads(hd)
    except ValueError:
        return None
    if not isinstance(head, dict) or head.get("alg") != "EdDSA" or head.get("kid") not in keys:
        return None
    pub = unb64url(keys[head["kid"]])
    if pub is None or not ed25519_pure.verify(pub, (parts[0] + "." + parts[1]).encode("ascii"), sig):
        return None
    try:
        p = json.loads(bd)
    except ValueError:
        return None
    return p if isinstance(p, dict) else None


def record(p: dict) -> Optional[dict]:
    """A verified payload as one organization's record; None when a required field is missing."""
    pl = p.get("plan")
    if not all(isinstance(p.get(k), str) for k in ("org_id", "sub", "device_id")) or num(p.get("iat")) is None \
            or num(p.get("exp")) is None or not isinstance(pl, dict):
        return None
    trial = None
    t = pl.get("trial")
    if isinstance(t, dict) and parse_iso(t.get("ends_at")) is not None:
        trial = {"ends_at": parse_iso(t["ends_at"]), "state": "ended" if t.get("state") == "ended" else "active"}
    mods = {k: v["level"] for k, v in (p.get("modules") or {}).items() if isinstance(v, dict) and isinstance(v.get("level"), str)}
    quotas = {k: {"limit": num(v.get("limit")), "used": num(v.get("used")) or 0.0, "state": v.get("state") or "ok",
                  "period": v.get("period") if isinstance(v.get("period"), str) else None,
                  "resets_at": v.get("resets_at") if parse_iso(v.get("resets_at")) is not None else None}
              for k, v in (p.get("quotas") or {}).items() if isinstance(v, dict)}
    return {"org_id": p["org_id"].lower(), "sub": p["sub"].lower(), "device_id": p["device_id"].lower(),
            "iat": num(p["iat"]), "exp": num(p["exp"]),
            # a hidden plan (Internal) has no id and says "Custom" in display_as
            "plan": pl.get("display_as") or pl.get("name") or "Custom",
            "trial": trial, "modules": mods, "quotas": quotas, "plan_id": pl.get("id") if isinstance(pl.get("id"), str) else None,
            "can_request_plan": p.get("can_request_plan") is True,
            # G7 (D45, server 0.11.0): the organization's analytics policy, `on` or `member_choice`; None otherwise
            "usage_analytics": p.get("usage_analytics") if p.get("usage_analytics") in ("on", "member_choice") else None,
            "required_plan": {k: v.get("required_plan") for k, v in (p.get("modules") or {}).items()
                              if isinstance(v, dict) and v.get("required_plan")}}


def catalog_of(p: dict) -> Optional[dict]:
    """A verified GET /v1/catalog payload: id -> (kind, levels, default, available), plus the Solo fallback."""
    if num(p.get("catalog_version")) is None or not isinstance(p.get("modules"), list):
        return None
    mods = {}
    for m in p["modules"]:
        if isinstance(m, dict) and isinstance(m.get("id"), str) and isinstance(m.get("levels"), list) and m["levels"]:
            mods[m["id"]] = (m.get("kind") or "local", m["levels"], m.get("default") or m["levels"][0], m.get("available", True) is not False)
    fb = p.get("fallback") if isinstance(p.get("fallback"), dict) else {}
    qm = {q["id"]: q.get("module") or "" for q in p.get("quotas") or [] if isinstance(q, dict) and isinstance(q.get("id"), str)}
    return {"modules": mods, "fallback": fb.get("modules") if isinstance(fb.get("modules"), dict) else {}, "quota_module": qm,
            "fallback_quotas": {k: (v or {}).get("limit") for k, v in (fb.get("quotas") or {}).items() if isinstance(v, dict)}
            if isinstance(fb.get("quotas"), dict) else {}}


def cache_path(data: Path) -> Path:
    return data / "state" / "entitlements.json"


def read_cache(data: Path) -> dict:
    try:
        c = json.loads(cache_path(data).read_text(encoding="utf-8"))
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


CACHE_RETRY_S = 1.0


def write_cache(data: Path, c: dict) -> None:
    """Two `pn_account` processes may write at once (status and steps side by side): each write has its own temp file,
    a replace Windows refuses (the other writer or a reader has the file open) is tried again for a moment, and then
    the old cache stays. A cache write never fails the op; the next op writes it again."""
    p = cache_path(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("{}.{}-{}.tmp".format(p.name, os.getpid(), secrets.token_hex(4)))
    try:
        tmp.write_text(json.dumps(c, indent=2, sort_keys=True), encoding="utf-8")
        end = time.monotonic() + CACHE_RETRY_S
        while True:
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                if time.monotonic() >= end:
                    return
                time.sleep(0.05)
    except OSError:
        return
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def cache_from(o: dict, etag: str, now: float, old: dict) -> dict:
    """The cache from a 200 of GET /v1/entitlements; the records are not trusted here, `resolve` checks them."""
    c = dict(old)
    c.update({"schema": 1, "fetched_at": iso(now), "etag": etag,
              "orgs": [g["signed"] for g in o.get("orgs") or [] if isinstance(g, dict) and isinstance(g.get("signed"), str)],
              "org_etags": {g["org_id"].lower(): g["etag"] for g in o.get("orgs") or []
                            if isinstance(g, dict) and isinstance(g.get("org_id"), str) and isinstance(g.get("etag"), str)},
              "offline_grace_days": int(num(o.get("offline_grace_days")) or 14)})
    b = o.get("beta") if isinstance(o.get("beta"), dict) else {}
    c["all_plans_free"] = b.get("all_plans_free", True) is not False
    return c


def due(c: dict, now: float, me_etags: Dict[str, str]) -> bool:
    """Ask again: never fetched, 6 hours, or an `entitlements_etag` in /v1/me the cache does not have."""
    at = parse_iso(c.get("fetched_at"))
    if at is None or not c.get("orgs"):
        return True
    cached = c.get("org_etags") or {}
    return now - at >= REFRESH_EVERY_S or any(v and cached.get(k.lower()) != v for k, v in me_etags.items())


def resolve(c: dict, user_id: Optional[str], device_id: Optional[str], now: float, keys: Dict[str, str],
            org: str = "") -> dict:
    """What applies now (spec 6.3), for the page: basis, the plan of `org` (or the first record), every module's
    level and which modules the plan keeps closed. A record counts only when its signature, person and device match."""
    cat = None
    if c.get("catalog"):
        p = verify_jws(c["catalog"], keys)
        cat = catalog_of(p) if p else None
    modules = (cat or {}).get("modules") or BUILT_IN_CATALOG
    fallback = (cat or {}).get("fallback") or {}
    basis, stale_days, recs = "signedOut", 0, {}
    if user_id:
        dev = (device_id or "").lower()
        for s in c.get("orgs") or []:
            p = verify_jws(s, keys)
            r = record(p) if p else None
            if r and r["sub"] == user_id.lower() and dev and r["device_id"] == dev:
                recs[r["org_id"]] = r
        if not recs or len(recs) != len(c.get("orgs") or []):
            basis = "soloFallback"
        elif now <= min(r["exp"] for r in recs.values()):
            basis = "live"
        else:
            since = parse_iso(c.get("fetched_at")) or min(r["iat"] for r in recs.values())
            basis, stale_days = "stale", max(1, int((now - since) / 86400))
    rec = recs.get(org.lower()) if org and org.lower() in recs else (recs[sorted(recs)[0]] if recs else None)
    levels, locked = {}, []
    for m, (_kind, lv, default, available) in modules.items():
        if not available:
            level = "off"
        elif basis in ("live", "stale") and rec is not None:
            x = rec["modules"].get(m)
            level = x if x in lv else ("off" if x is not None else default)
        elif basis == "soloFallback" and m in fallback:
            level = fallback[m]
        else:
            level = default
        levels[m] = level
        if available and level == "off" and default != "off":
            locked.append(m)
    exhausted = sorted(q for q, v in (rec or {}).get("quotas", {}).items() if v.get("state") == "exhausted")
    trial_left = None
    if rec and rec.get("trial") and rec["trial"]["state"] == "active":
        trial_left = max(0, math.ceil((rec["trial"]["ends_at"] - now) / 86400))
    out = {"basis": basis, "stale_days": stale_days, "org": rec["org_id"] if rec else "",
           "plan": rec["plan"] if rec else "", "trial_days_left": trial_left, "levels": levels,
           "locked": sorted(locked), "quotas_exhausted": exhausted, "all_plans_free": c.get("all_plans_free", True) is not False}
    # G3 (ModuleGate, Entitlements.Rights.state): what a closed entry needs to say, for the page's gates
    known = basis in ("live", "stale") and rec is not None
    qmod = (cat or {}).get("quota_module") or QUOTA_MODULE
    quotas = {}
    if known:
        quotas = {q: v for q, v in rec.get("quotas", {}).items() if q in qmod}
    elif basis == "soloFallback":
        fq = ((cat or {}).get("fallback_quotas") or {})
        quotas = {q: {"limit": num(l), "used": 0.0, "state": "ok", "period": None, "resets_at": None} for q, l in fq.items() if q in qmod}
    out.update({"ranks": {m: lv for m, (_k, lv, _d, _a) in modules.items()},
                "required_plan": dict(rec.get("required_plan") or {}) if known else {},
                "can_request_plan": bool(rec.get("can_request_plan")) if known else False,
                "plan_id": rec.get("plan_id") if known else None,
                "quotas": quotas, "quota_module": {q: m for q, m in qmod.items() if m}})
    # G7 (Rights.analyticsPolicy, AnalyticsOrgLine): from the verified records only, never from /v1/me
    policy = {o: r["usage_analytics"] for o, r in recs.items() if r.get("usage_analytics")} if basis in ("live", "stale") else {}
    names = c.get("org_names") if isinstance(c.get("org_names"), dict) else {}
    dorg = (org or (c.get("default_org") if isinstance(c.get("default_org"), str) else "") or "").lower() if basis != "signedOut" else ""
    out.update({"analytics_policy": policy, "default_org": dorg,
                "analytics_orgs": sorted(str(names[o]) for o, v in policy.items() if v == "on" and names.get(o))})
    return out


# MARK: network

class Offline(Exception):
    pass


class Server:
    def __init__(self, api: str, version: str = "dev", timeout: float = 20.0):
        api = (api or "").strip().rstrip("/")
        if not re.match(r"^https://[^/]+", api) and not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", api):
            raise ValueError("this build has no Pacenote server")
        self.api, self.version, self.timeout = api, version, timeout

    def call(self, method: str, path: str, body: Optional[dict] = None, token: str = "",
             headers: Optional[dict] = None) -> Tuple[int, Any, dict]:
        data = json.dumps(body, sort_keys=True).encode("utf-8") if body is not None else None
        h = {"Accept": "application/json", PROBLEMS_HEADER[0]: PROBLEMS_HEADER[1],
             "User-Agent": "Pacenote-Windows/{}".format(self.version)}
        if data is not None:
            h["Content-Type"] = "application/json"
        if token:
            h["Authorization"] = "Bearer " + token
        h.update(headers or {})
        req = urllib.request.Request(self.api + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw, status, hd = r.read(), r.status, {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            raw, status, hd = e.read(), e.code, {k.lower(): v for k, v in (e.headers or {}).items()}
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise Offline(str(getattr(e, "reason", e))[:200])
        try:
            o = json.loads(raw) if raw else {}
        except ValueError:
            o = {}
        return status, o, hd

    def sign_in(self, path: str, body: dict, device_name: str) -> Tuple[int, Any, dict]:
        """A sign-in route with the device: `windows`, or `web` for a server that does not know it yet."""
        st, o, h = self.call("POST", path, dict(body, device=device_info(device_name, self.version)))
        if st == 422 and "platform" in json.dumps(o):
            st, o, h = self.call("POST", path, dict(body, device=device_info(device_name, self.version, PLATFORM_FALLBACK)))
        return st, o, h


# MARK: the ops

def fail(st: int, o: Any, h: dict, context: str = "signIn") -> dict:
    return {"ok": False, "error": message(problem_of(st, o, h.get("retry-after")), context)}


def local_error(key: str, **args) -> dict:
    return {"ok": False, "error": {"key": key, "args": args, "type": "", "status": 0}}


def adopt(srv: Server, data: Path, keys: dict, o: dict, email: str, now: float) -> dict:
    """A new token pair from a sign-in: the session to save, then the account and its rights."""
    t = tokens(o, now)
    if t is None:
        return local_error("account.err.server", code=200, msg="no tokens")
    s = session_from(t, email, "", now)
    out = account_and_rights(srv, data, keys, t["access"], s, now)
    out["session"] = out.get("session") or s
    return out


def account_and_rights(srv: Server, data: Path, keys: dict, access: str, s: dict, now: float) -> dict:
    st, o, _ = srv.call("GET", "/v1/me", token=access)
    if st != 200 or me_summary(o) is None:
        return {"ok": True, "session": s, "account": {"email": s.get("email", ""), "name": s.get("name", ""), "orgs": []},
                "rights": resolve(read_cache(data), s.get("user_id"), s.get("device_id"), now, keys)}
    me = me_summary(o)
    s = dict(s, email=me["email"], name=me["name"])
    if me["user_id"]:
        s["user_id"] = me["user_id"]
    try:  # C13: the trimmed /v1/me call analysis reads offline (CallAnalysisMeCache), bound to this person
        from . import call_analysis_team as CAT
        CAT.write_cache(data / "state", o)
    except OSError:
        pass
    c = read_cache(data)
    # a fresh cache of the last sign-in (it ended without Sign out) is signed for another device or person: read again
    ours = resolve(c, s.get("user_id"), s.get("device_id"), now, keys)["basis"] in ("live", "stale")
    if not ours or due(c, now, {g["id"]: g["etag"] for g in me["orgs"]}):
        c = fetch_entitlements(srv, data, keys, access, c, s, now)
    # G7: the default organization and the team names, for the analytics policy when the window asks offline (op rights)
    names = {g["id"]: g["name"] for g in me["orgs"] if g["kind"] != "personal" and g["name"]}
    if c and (c.get("default_org") != me["default_org"] or c.get("org_names") != names):
        c = dict(c, default_org=me["default_org"], org_names=names)
        write_cache(data, c)
    return {"ok": True, "session": s, "account": me,
            "rights": resolve(c, s.get("user_id"), s.get("device_id"), now, keys, me["default_org"])}


def fetch_entitlements(srv: Server, data: Path, keys: dict, access: str, c: dict, s: dict, now: float) -> dict:
    c = dict(c)
    hdr = {"If-None-Match": c["catalog_etag"]} if c.get("catalog") and c.get("catalog_etag") else {}
    st, o, h = srv.call("GET", "/v1/catalog", token=access, headers=hdr)
    if st == 200 and isinstance(o, dict) and verify_jws(o.get("signed"), keys) is not None:
        c["catalog"], c["catalog_etag"] = o["signed"], h.get("etag", "")
    st, o, h = srv.call("GET", "/v1/entitlements", token=access)
    if st == 200 and isinstance(o, dict):
        n = cache_from(o, h.get("etag", ""), now, c)
        # a record that does not verify for this person and device is never cached over a good one
        if resolve(n, s.get("user_id"), s.get("device_id"), now, keys)["basis"] == "live":
            c = n
    elif st == 304:
        c["fetched_at"] = iso(now)
    write_cache(data, c)
    return c


def turn_over(srv: Server, s: dict, now: float) -> Tuple[Optional[dict], Optional[dict]]:
    """Spends the refresh token: (the new token pair, answer to return instead). 401 ends the session."""
    st, o, h = srv.call("POST", "/v1/auth/refresh", {"refresh_token": s["refresh_token"]})
    if st == 401:
        return None, {"ok": True, "signed_in": False, "ended": True}
    t = tokens(o, now) if st == 200 and isinstance(o, dict) else None
    return (t, None) if t is not None else (None, fail(st, o, h))


def refreshed(srv: Server, s: Optional[dict], now: float, stale: bool = False) -> Tuple[Optional[dict], Optional[str], Optional[dict]]:
    """(new session, access token, answer to return instead). 401 ends the session; anything else keeps it.
    A session whose refresh token the Windows shell keeps (shell_access) is never refreshed here: the shell is asked,
    and the session stays as it is. `stale`: the server refused the last access token."""
    if shell_access.held(s):
        a = shell_access.ask(stale)
        if a.get("access_token"):
            return s, a["access_token"], None
        if a.get("ended"):
            return None, None, {"ok": True, "signed_in": False, "ended": True}
        if a.get("signed_in") is False:
            return None, None, {"ok": True, "signed_in": False}
        if a.get("offline"):
            raise Offline(str(a["offline"])[:200])
        if isinstance(a.get("answer"), dict):
            return None, None, a["answer"]
        return None, None, local_error("account.err.server", code=0, msg=str(a.get("error") or "")[:200])
    if not s or not s.get("refresh_token"):
        return None, None, {"ok": True, "signed_in": False}
    t, early = turn_over(srv, s, now)
    if early is not None:
        return None, None, early
    return session_from(t, "", "", now, s), t["access"], None


def refresh_op(srv: Server, data: Path, s: Optional[dict], now: float) -> dict:
    """Op `refresh`, only for the shell (session.rs), which runs one at a time and saves the session at once: the new
    session, an access token and for how many seconds it is good. `offline`: nothing was refreshed as far as we know."""
    if not s or not s.get("refresh_token"):
        return {"ok": True, "signed_in": False}
    try:
        t, early = turn_over(srv, s, now)
    except Offline as e:
        return {"ok": False, "offline": str(e) or "offline"}
    if early is not None:
        if early.get("ended"):
            forget_rights(data)
        return early
    return {"ok": True, "session": session_from(t, "", "", now, s), "access_token": t["access"],
            "for": int(t["access_expires"] - now)}


def forget_rights(data: Path) -> None:
    """The session is over: its cached rights go too."""
    try:
        cache_path(data).unlink()
    except OSError:
        pass


def console_path(me: Optional[dict]) -> str:
    """Me.consolePath: the default organization when the person runs it, else the first one they run, else /me."""
    orgs = (me or {}).get("orgs") or []
    d = next((g for g in orgs if g["id"] == (me or {}).get("default_org") and g.get("manages")), None)
    d = d or next((g for g in orgs if g.get("manages")), None)
    return "/org/" + d["id"] if d else "/me"


def safe_next(p: str) -> str:
    """A console page by its path (the server's safe_next rule): one leading slash, no scheme, no host."""
    p = (p or "").strip()
    return p if p.startswith("/") and not p.startswith("//") and "\\" not in p and len(p) <= 300 else ""


def console_handoff(srv: "Server", s: Optional[dict], nxt: str, console: str, now: float) -> dict:
    """W15 (parity G6): the Console window's one-time link (ConsoleSession.open: POST /v1/console/handoff with the
    app's access token, 60 s, one use). The refreshed session always comes back to be saved (the refresh token turns
    over), so a refusal is `console_error`, never ok false. Only a link on the line's console host is given."""
    s2, access, early = refreshed(srv, s, now)
    if early is not None:
        return early
    page = safe_next(nxt)
    if not page:
        st, o, _ = srv.call("GET", "/v1/me", token=access)
        page = console_path(me_summary(o) if st == 200 else None)
    st, o, _ = srv.call("POST", "/v1/console/handoff", {"next": page}, token=access)
    url = o.get("url") if st == 200 and isinstance(o, dict) else None
    host = urllib.parse.urlparse(console or "").hostname or ""
    u = urllib.parse.urlparse(url) if isinstance(url, str) else None
    if u and u.scheme == "https" and host and (u.hostname or "").lower() == host.lower():
        return {"ok": True, "session": s2, "url": url}
    if st == 200:
        return {"ok": True, "session": s2, "console_error": {"key": "console.failed", "args": {}}}
    return {"ok": True, "session": s2, "console_error": {"key": "console.err.old", "args": {}} if st == 404
            else {"key": "console.err.server", "args": {"code": str(st)}}}


# MARK: W15 (parity G2): two-factor sign-in in Settings (TwoFactor.swift, TwoFactorSettings.swift)

TF_SETUP = "/v1/me/two-factor/setup"
TF_CONFIRM = "/v1/me/two-factor/confirm"
TF_RECOVERY = "/v1/me/two-factor/recovery-codes"
TF_DISABLE = "/v1/me/two-factor"
TF_ISSUER = "Pacenote"


def two_factor_state(o: Any) -> Optional[dict]:
    """/v1/me `auth.two_factor` (TwoFactor.state). None: a server without two-factor sign-in (the section stays hidden).
    `prompt` is TwoFactor.prompt: none, offer (after a support reset) or required (an organization asks for it)."""
    if not isinstance(o, dict) or not isinstance(o.get("enabled"), bool):
        return None
    left = o.get("recovery_codes_left")
    st = {"enabled": o["enabled"], "required": o.get("required") is True, "offer": o.get("offer") is True,
          "recovery_left": max(0, left) if isinstance(left, int) and not isinstance(left, bool) else 0,
          "enabled_at": o.get("enabled_at") if parse_iso(o.get("enabled_at")) is not None else ""}
    st["prompt"] = "none" if st["enabled"] else "required" if st["required"] else "offer" if st["offer"] else "none"
    return st


def base32_clean(s: Any) -> Optional[str]:
    """A Base32 secret uppercased without spaces, dashes or padding; None when it holds anything else or is shorter
    than 80 bits (TwoFactor.base32Clean)."""
    if not isinstance(s, str):
        return None
    t = "".join(ch for ch in s.upper() if ch not in " =-")
    return t if len(t) >= 16 and all(("A" <= ch <= "Z") or ("2" <= ch <= "7") for ch in t) else None


def otpauth_uri(secret: str, account: str) -> str:
    """The standard key URI every authenticator app reads (TwoFactor.otpauthURI)."""
    label = TF_ISSUER + ":" + urllib.parse.quote(account or "", safe="-._~")
    return ("otpauth://totp/" + label + "?secret=" + secret + "&issuer=" + TF_ISSUER
            + "&algorithm=SHA1&digits=6&period=30")


def uri_valid(s: Any, secret: str) -> bool:
    """otpauth://totp with the same secret, and SHA1 / 6 / 30 s when it says anything else (TwoFactor.uriValid)."""
    if not isinstance(s, str) or not s:
        return False
    u = urllib.parse.urlsplit(s)
    if u.scheme != "otpauth" or u.netloc != "totp":
        return False
    q = {k.lower(): v for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)}
    if base32_clean(q.get("secret", "")) != secret:
        return False
    return (q.get("algorithm", "SHA1").upper() == "SHA1" and q.get("digits", "6") == "6"
            and q.get("period", "30") == "30")


def grouped_key(secret: str) -> str:
    """The key as typed into an app by hand: groups of 4."""
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))


def two_factor_setup_of(o: Any, account: str) -> Optional[dict]:
    """POST /v1/me/two-factor/setup as the page needs it (TwoFactor.setup): the id for confirm, the URI for the QR
    (the server's when it is valid, else built here), the key in groups for typing."""
    if not isinstance(o, dict) or not isinstance(o.get("setup_id"), str) or not o["setup_id"]:
        return None
    secret = base32_clean(o.get("secret"))
    if secret is None:
        return None
    given = o.get("otpauth_uri")
    uri = given if uri_valid(given, secret) else otpauth_uri(secret, account)
    return {"setup_id": o["setup_id"], "otpauth_uri": uri, "secret": secret, "secret_grouped": grouped_key(secret)}


def recovery_codes(o: Any) -> list:
    return [c for c in ((o or {}).get("recovery_codes") or []) if isinstance(c, str) and c] if isinstance(o, dict) else []


def two_factor_error(st: int, o: Any, h: dict) -> dict:
    """A refused Settings call (TwoFactor.messageKey with settings: true, then the general texts)."""
    p = problem_of(st, o, h.get("retry-after"))
    keys = {"invalid_code": "account.2fa.err.code", "code_expired": "auth.2fa.err.expired",
            "challenge_expired": "auth.2fa.err.expired", "two_factor_required_by_org": "account.2fa.err.required",
            "two_factor_off": "account.2fa.err.off"}
    if p["type"] in keys:
        n = p.get("attempts_left")
        return {"key": keys[p["type"]], "args": {"n": n if n is not None else 0}, "type": p["type"], "status": st}
    return message(p, "methods")


def authed(srv: "Server", s: Optional[dict], now: float, method: str, path: str, body: Optional[dict] = None):
    """An authorized call with a fresh access token; a 401 gets one more refresh and one retry (PacenoteAccount.call).
    (session to save, (status, body, headers), answer to return instead). Every answer after a turned-over refresh
    carries that session, also when the network drops afterwards."""
    s2, access, early = refreshed(srv, s, now)
    if early is not None:
        if early.get("ok"):      # signed out, or the server ended the session
            early = dict(early, ok=False, error={"key": "account.err.notSignedIn", "args": {}, "type": "", "status": 0})
        return None, None, early
    try:
        r = srv.call(method, path, body, token=access)
        if r[0] == 401:
            s3, access, early = refreshed(srv, s2, now, stale=True)
            if early is not None:
                if early.get("ended"):
                    return None, None, dict(early, ok=False, error={"key": "account.err.notSignedIn", "args": {},
                                                                    "type": "", "status": 0})
                return s2, None, dict(early, session=s2)
            s2 = s3
            r = srv.call(method, path, body, token=access)
    except Offline as e:
        return s2, None, dict(local_error("account.err.network", msg=str(e)), session=s2)
    return s2, r, None


def me_two_factor(srv: "Server", s: dict, now: float) -> Tuple[dict, Optional[dict], Optional[bool]]:
    """GET /v1/me after a change: (session, two_factor state, password sign-in on). The state is None when the
    server has no two-factor sign-in or the read failed (the page keeps what it had)."""
    s2, r, early = authed(srv, s, now, "GET", "/v1/me")
    if early is not None or r is None or r[0] != 200 or not isinstance(r[1], dict):
        return (s2 or s), None, None
    auth = r[1].get("auth") if isinstance(r[1].get("auth"), dict) else {}
    pw = auth.get("password") if isinstance(auth.get("password"), bool) else None
    return s2, two_factor_state(auth.get("two_factor")), pw


def two_factor_settings(op: str, req: dict, srv: "Server", s: Optional[dict], now: float) -> dict:
    """The Settings ops of two-factor sign-in. Each answer has the session to save (the refresh token turns over).
    The secret and the recovery codes are only in the answer, never in an error text."""
    if op == "two_factor_status":
        s2, r, early = authed(srv, s, now, "GET", "/v1/me")
        if early is not None:
            return early
        st, o, h = r
        if st != 200 or not isinstance(o, dict):
            return {"ok": False, "session": s2, "error": two_factor_error(st, o, h)}
        auth = o.get("auth") if isinstance(o.get("auth"), dict) else {}
        return {"ok": True, "session": s2, "two_factor": two_factor_state(auth.get("two_factor")),
                "password": auth.get("password") if isinstance(auth.get("password"), bool) else None}
    raw_proof = req.get("proof") if isinstance(req.get("proof"), str) else ""
    pr = proof(raw_proof) if raw_proof.strip() else None
    if op in ("two_factor_recovery", "two_factor_off") or (op == "two_factor_setup" and (req.get("replace") or raw_proof.strip())):
        if pr is None:
            return local_error("account.2fa.proof.bad")
    if op == "two_factor_setup":
        s2, r, early = authed(srv, s, now, "POST", TF_SETUP, pr or {})
        if early is not None:
            return early
        st, o, h = r
        if st not in (200, 201):
            return {"ok": False, "session": s2, "error": two_factor_error(st, o, h)}
        setup = two_factor_setup_of(o, (s2 or {}).get("email", ""))
        if setup is None:
            return {"ok": False, "session": s2, "error": {"key": "account.err.server", "args": {"code": st, "msg": "setup"},
                                                          "type": "", "status": st}}
        return {"ok": True, "session": s2, "setup": setup}
    if op == "two_factor_confirm":
        digits = code_digits(req.get("code", ""), 6)
        if len(digits) != 6:
            return local_error("auth.2fa.code.field")
        sid = req.get("setup_id") if isinstance(req.get("setup_id"), str) else ""
        if not sid:
            return local_error("account.err.badRequest")
        call = ("POST", TF_CONFIRM, {"setup_id": sid, "code": digits})
    elif op == "two_factor_recovery":
        call = ("POST", TF_RECOVERY, pr)
    else:      # two_factor_off
        call = ("DELETE", TF_DISABLE, pr)
    s2, r, early = authed(srv, s, now, *call)
    if early is not None:
        return early
    st, o, h = r
    if st not in (200, 201, 204):
        return {"ok": False, "session": s2, "error": two_factor_error(st, o, h)}
    out = {"ok": True}
    if op != "two_factor_off":
        # the first confirm and every new set bring 10 codes; a replaced phone brings none ([]: the page says done)
        out["recovery_codes"] = recovery_codes(o)
    try:
        s2, state, pw = me_two_factor(srv, s2, now)
    except Offline:
        state, pw = None, None
    out["session"] = s2
    if state is not None:
        out["two_factor"] = state
    if pw is not None:
        out["password"] = pw
    return out


TWO_FACTOR_OPS = ("two_factor_status", "two_factor_setup", "two_factor_confirm", "two_factor_recovery", "two_factor_off")


def run(req: dict, api: str, keys: dict, data: Path, version: str, now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    op = req.get("op", "")
    s = req.get("session") if isinstance(req.get("session"), dict) else None
    if op == "rights":
        return {"ok": True, "rights": resolve(read_cache(data), (s or {}).get("user_id"), (s or {}).get("device_id"), now, keys)}
    try:
        srv = Server(api, version)
    except ValueError:
        return local_error("account.err.noServer")
    dev = req.get("device_name") or ""
    email = clean_email(req.get("email", ""))
    try:
        if op == "methods":
            st, o, _ = srv.call("GET", "/v1/auth/methods")
            o = o if st == 200 and isinstance(o, dict) else {}
            return {"ok": True, "google": o.get("google", True) is not False, "email": o.get("email") is True}
        if op in ("login", "register") and not email_looks_valid(email):
            return local_error("account.err.emailFormat")
        if op == "login":
            st, o, h = srv.sign_in("/v1/auth/email/login", {"email": email, "password": req.get("password", "")}, dev)
            ch = two_factor_challenge(st, o, now)
            if ch:
                return {"ok": True, "two_factor": ch}
            return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h)
        if op == "two_factor":
            pr = proof(req.get("code", ""))
            if pr is None:
                return local_error("account.err.twoFactorFormat")
            st, o, h = srv.call("POST", "/v1/auth/two-factor/verify", dict(pr, challenge_id=req.get("challenge_id", "")))
            return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h, "code")
        if op == "register":
            why = password_problem(req.get("password", ""))
            if why:
                return local_error(WEAK.get(why, "account.err.weakShort"))
            body = {"email": email, "password": req["password"], "locale": mail_locale(req.get("locale", ""))}
            name = (req.get("name") or "").strip()[:100]
            if name:
                body["name"] = name
            st, o, h = srv.call("POST", "/v1/auth/email/register", body)
            return code_started(st, o, h, "signup_id")
        if op == "verify":
            st, o, h = srv.sign_in("/v1/auth/email/verify", {"signup_id": req.get("signup_id", ""), "code": code_digits(req.get("code", ""))}, dev)
            return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h, "code")
        if op == "resend":
            body = {"signup_id": req["signup_id"]} if req.get("signup_id") else {"reset_id": req.get("reset_id", "")}
            st, o, h = srv.call("POST", "/v1/auth/email/resend", body)
            return code_started(st, o, h, "signup_id" if req.get("signup_id") else "reset_id", req.get("signup_id") or req.get("reset_id"))
        if op == "forgot":
            if not email_looks_valid(email):
                return local_error("account.err.emailFormat")
            st, o, h = srv.call("POST", "/v1/auth/password/forgot", {"email": email, "locale": mail_locale(req.get("locale", ""))})
            return code_started(st, o, h, "reset_id")
        if op == "reset":
            why = password_problem(req.get("new_password", ""))
            if why:
                return local_error(WEAK.get(why, "account.err.weakShort"))
            st, o, h = srv.sign_in("/v1/auth/password/reset", {"reset_id": req.get("reset_id", ""), "code": code_digits(req.get("code", "")),
                                                                "new_password": req["new_password"]}, dev)
            ch = two_factor_challenge(st, o, now)
            if ch:
                return {"ok": True, "two_factor": ch}
            return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h, "reset")
        if op == "refresh":
            return refresh_op(srv, data, s, now)
        if op == "status":
            s2, access, early = refreshed(srv, s, now)
            if early is not None:
                if early.get("ended"):
                    forget_rights(data)
                return early
            out = account_and_rights(srv, data, keys, access, s2, now)
            out["signed_in"] = True
            return out
        if op in TWO_FACTOR_OPS:
            return two_factor_settings(op, req, srv, s, now)
        if op in ("plans", "choose_plan", "start_team"):
            return plan_ops(op, req, srv, s, data, now)
        if op == "console_handoff":
            return console_handoff(srv, s, req.get("next", ""), req.get("console", ""), now)
        if op == "google":
            return google_sign_in(srv, data, keys, req, now)
        if op == "google_link":
            return google_link(srv, data, keys, req, now)
        if op == "logout":
            try:
                s2, access, _ = refreshed(srv, s, now)
                if access:
                    srv.call("POST", "/v1/auth/logout", {"everywhere": False}, token=access)
            finally:
                try:
                    cache_path(data).unlink()
                except OSError:
                    pass
                from . import call_analysis_team as CAT
                CAT.remove_cache(data / "state")
            return {"ok": True, "signed_in": False, "ended": True}
    except Offline as e:
        if op == "status" and s:
            # offline never takes anything away: the cached rights of this session, the same session kept
            return {"ok": True, "signed_in": True, "offline": True,
                    "account": {"email": s.get("email", ""), "name": s.get("name", ""), "orgs": []},
                    "rights": resolve(read_cache(data), s.get("user_id"), s.get("device_id"), now, keys)}
        if op == "logout":
            return {"ok": True, "signed_in": False, "ended": True}
        return local_error("account.err.network", msg=str(e))
    return local_error("account.err.unknownOp", op=str(op)[:40])


def google_sign_in(srv: "Server", data: Path, keys: dict, req: dict, now: float) -> dict:
    """POST /v1/auth/google with Google's ID token (parity G1). 409 link_required: nothing is merged silently, the page
    asks for the account's password (op google_link)."""
    tok = req.get("id_token") if isinstance(req.get("id_token"), str) else ""
    if not tok or len(tok) > 4096 or tok.count(".") != 2:
        return local_error("account.err.badRequest")
    email = google_email(tok)
    st, o, h = srv.sign_in("/v1/auth/google", {"id_token": tok}, req.get("device_name") or "")
    if st == 409:
        p = problem_of(st, o, h.get("retry-after"))
        lid = o.get("link_id") if isinstance(o, dict) else None
        if p["type"] == "link_required" and isinstance(lid, str) and lid:
            exp = o.get("expires_in") if isinstance(o.get("expires_in"), int) else 600
            return {"ok": True, "link": {"id": lid, "email": email, "expires_in": max(60, exp)}}
    ch = two_factor_challenge(st, o, now)
    if ch:
        return {"ok": True, "two_factor": ch}
    return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h, "google")


def google_link(srv: "Server", data: Path, keys: dict, req: dict, now: float) -> dict:
    """POST /v1/auth/google/link after link_required: the password joins Google to the account and signs in."""
    lid = req.get("link_id") if isinstance(req.get("link_id"), str) else ""
    if not lid:
        return local_error("account.err.linkExpired")
    email = clean_email(req.get("email", ""))
    st, o, h = srv.sign_in("/v1/auth/google/link", {"link_id": lid[:100], "password": req.get("password", "")},
                           req.get("device_name") or "")
    ch = two_factor_challenge(st, o, now)
    if ch:
        return {"ok": True, "two_factor": ch}
    return adopt(srv, data, keys, o, email, now) if st == 200 else fail(st, o, h, "link")


def google_email(id_token: str) -> str:
    """The email claim of the ID token Google just gave this computer over TLS (the server checks the signature)."""
    try:
        part = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return ""
    e = claims.get("email") if isinstance(claims, dict) else None
    return clean_email(e) if isinstance(e, str) else ""


# MARK: plans (G3, SelfServe.swift)

ORG_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def plans_of(o: Any) -> dict:
    """GET /v1/plans: beta, and the plans people can choose in the server's order (a plan without an id is dropped)."""
    o = o if isinstance(o, dict) else {}

    def items(v):
        return [{"id": m["id"], "label": m.get("label") or m["id"], "level": m.get("level") or ""}
                for m in (v if isinstance(v, list) else []) if isinstance(m, dict) and isinstance(m.get("id"), str)]
    out = []
    for p in o.get("plans") if isinstance(o.get("plans"), list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not p["id"]:
            continue
        pr = p.get("price") if isinstance(p.get("price"), dict) else None
        price = None
        if pr and isinstance(pr.get("amount_cents"), int):
            price = {"amount_cents": pr["amount_cents"], "currency": pr.get("currency") or "USD",
                     "per": pr.get("per") or "seat_month", "min_seats": pr.get("min_seats") or 1}
        qs = [{"id": q["id"], "label": q.get("label") or q["id"], "limit": num(q.get("limit")), "period": q.get("period") or ""}
              for q in (p.get("quotas") if isinstance(p.get("quotas"), list) else []) if isinstance(q, dict) and isinstance(q.get("id"), str)]
        out.append({"id": p["id"], "name": p.get("name") or p["id"], "description": p.get("description") or "",
                    "price": price, "trial_days": p.get("trial_days") if isinstance(p.get("trial_days"), int) else 0,
                    "teams": p.get("teams") is True, "included": items(p.get("included")), "missing": items(p.get("missing")),
                    "quotas": qs})
    return {"beta": o.get("beta") is not False, "plans": out}


def misfit_of(o: Any) -> list:
    """What does not fit a downgrade (409 with `misfit`): "Seats: 3 / 1"."""
    if not isinstance(o, dict) or not isinstance(o.get("misfit"), list):
        return []
    f = lambda v: str(int(v)) if v == int(v) else f"{v:.1f}"
    return [f"{m['label']}: {f(num(m.get('used')) or 0)} / {f(num(m.get('limit')) or 0)}"
            for m in o["misfit"] if isinstance(m, dict) and isinstance(m.get("label"), str)]


def plan_ops(op: str, req: dict, srv: "Server", s: Optional[dict], data: Path, now: float) -> dict:
    """plans, choose_plan and start_team. The server decides who may switch (owner or admin) and what fits; after a
    change the cached rights are due again, so the next status fetches the new signed records."""
    if op == "plans":
        s2, r, early = authed(srv, s, now, "GET", "/v1/plans")
        if early is not None:
            return early
        st, o, h = r
        if st == 404:
            return dict(local_error("account.err.plansOld"), session=s2)
        if st != 200:
            return dict(fail(st, o, h, "plans"), session=s2)
        return dict(plans_of(o), ok=True, session=s2)
    plan = req.get("plan") if isinstance(req.get("plan"), str) else ""
    if not ORG_ID.match(plan):
        return local_error("account.err.badRequest")
    if op == "choose_plan":
        org = req.get("org") if isinstance(req.get("org"), str) else ""
        if not ORG_ID.match(org):
            return local_error("account.err.badRequest")
        s2, r, early = authed(srv, s, now, "POST", f"/v1/orgs/{org}/plan", {"plan": plan})
    else:
        name = (req.get("name") or "").strip() if isinstance(req.get("name"), str) else ""
        if not name or len(name) > 100:
            return local_error("account.err.teamName")
        s2, r, early = authed(srv, s, now, "POST", "/v1/orgs", {"name": name, "plan": plan})
    if early is not None:
        return early
    st, o, h = r
    if (op == "choose_plan" and st == 200) or (op == "start_team" and st == 201):
        c = read_cache(data)
        if c:
            c["fetched_at"] = None
            write_cache(data, c)
        out = {"ok": True, "done": True, "session": s2}
        if op == "start_team" and isinstance(o, dict) and isinstance(o.get("id"), str):
            out["org"] = o["id"]
        return out
    if op == "choose_plan" and st == 409 and misfit_of(o):
        return {"ok": False, "misfit": misfit_of(o), "error": {"key": "account.err.misfit", "args": {}, "type": "misfit", "status": 409},
                "session": s2}
    if st == 403:
        return {"ok": False, "error": {"key": "account.err.askOwner", "args": {}, "type": "forbidden", "status": 403}, "session": s2}
    return dict(fail(st, o, h, "plans"), session=s2)


def code_started(st: int, o: Any, h: dict, id_key: str, known: Optional[str] = None) -> dict:
    """202 from register, forgot or resend: the id to send back with the code, how long it lives, when to resend."""
    if st in (200, 202) and isinstance(o, dict):
        cid = o.get(id_key) or known
        if isinstance(cid, str) and cid:
            return {"ok": True, id_key: cid, "expires_in": max(60, o.get("expires_in") or 900),
                    "resend_in": max(0, o.get("resend_in") if isinstance(o.get("resend_in"), int) else 60)}
    return fail(st, o, h, "signUp")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote account for the Windows client: one JSON request on stdin")
    ap.add_argument("--api", default="")
    ap.add_argument("--keys", default="{}", help="the build variant's entitlement keys, kid -> raw key (base64url)")
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        keys = json.loads(a.keys)
        req = shell_access.read_request()
    except ValueError:
        print(json.dumps(local_error("account.err.badRequest")))
        return 2
    data = Path(os.environ.get("LT_SUPPORT_DIR") or ".")
    out = run(req if isinstance(req, dict) else {}, a.api, keys if isinstance(keys, dict) else {}, data, a.app_version)
    sys.stdout.write(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
