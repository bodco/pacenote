"""PB-162 T12 (docs/specs/PB-162-ai-routes-v1.md 6.1, 9, 11.2): limits as data. The routes object of GET /v1/ai/routes
(also `limits` of an ask result, 5.5), built from state/ai-routes.json (RouteState), state/ai-accounts.json and the spend
book (6.4), and signed with the executor's Ed25519 key.

  build(inp) -> dict                    pure: the input of Fixtures/pb162_routes_fixtures.json (already parsed state)
  snapshot(state_dir, ...) -> dict      reads the state files and the spend book, then build()
  sign_routes(obj, seed, token_id)      {"token_id", "executor_id", "body", "signature"}: the body is the exact bytes
  verify_routes(wire, public_key, token_id, executor_id) -> dict | None
  free_retry_at(limits) -> str | None   6.2: the earliest retry_at of the free routes (paid_fallback_not_allowed)

Built by allow-list: only the named numbers and words of each source are read, so a key, an account's email, an error
text or a ledger line never reaches the answer. The Swift side is LiveTipsCore/AppsRoutes.swift (same fixtures)."""
import base64
import datetime as _dt
import json
import math
import re
import struct
import time
from typing import Optional

from . import apps_crypto, apps_rules
from .cost import ROUTE_PROVIDER
from .routing import CHAIN_DEFAULT, PROBE_EVERY_S, ROUTES

LABEL = "pacenote/v1/ai/routes"
PLAN = apps_rules.PLAN_ROUTES                     # code, codex
KEY = ("api", "openai", "gemini")
FREE = ("code", "codex", "local")                 # 6.3
OUT_WORDS = ("auth", "limit", "credit", "quota", "no_key", "missing")     # routing.OUT_REASONS words, no new ones
NEAR_ACCOUNT_PERCENT = 95.0                       # AIStatus.nearAccountPercent: an account at 95% or more is `alert`
USABLE = ("ok", "alert")
WINDOW_NAME = re.compile(r"^(five_hour|seven_day|[0-9]{1,6}m)$")      # the account window names the engine writes


def _num(v) -> Optional[float]:
    """A JSON number (never a bool or a string)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _num_or_text(v) -> Optional[float]:
    """As AIAccountUsage.num in Swift: a number, or a string holding one (ai-accounts.json only)."""
    if isinstance(v, str):
        try:
            f = float(v)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return _num(v)


def _r6(x: float) -> float:
    return round(float(x), 6)


def iso(t: float) -> str:
    """UTC, whole seconds, Z (the seconds are cut, never rounded up)."""
    return _dt.datetime.fromtimestamp(math.floor(t), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def month_end(now: float, tz: Optional[str] = None) -> float:
    """6.1 cap.resets_at: the first instant of the next local calendar month in the executor's time zone (`tz`, an IANA
    name; None or an unknown name is this computer's zone), as epoch seconds. The offset is the one at the month end, not at `now`."""
    z = None
    if tz:
        try:
            from zoneinfo import ZoneInfo
            z = ZoneInfo(tz)
        except Exception:  # noqa: BLE001  an unknown zone (or no tz database): this computer's zone, as in Swift
            z = None
    if z is not None:
        local = _dt.datetime.fromtimestamp(now, z)
        y, m = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
        return _dt.datetime(y, m, 1, tzinfo=z).timestamp()
    local = time.localtime(now)
    y, m = (local.tm_year + 1, 1) if local.tm_mon == 12 else (local.tm_year, local.tm_mon + 1)
    return time.mktime((y, m, 1, 0, 0, 0, 0, 0, -1))


def _account(u, now: float) -> Optional[dict]:
    """AIAccountUsage.current: windows past their reset are dropped; a reached limit holds until `until`, or without one
    while a window it was reported with is current."""
    if not isinstance(u, dict) or _num_or_text(u.get("at")) is None:
        return None
    ws = []
    for w in u.get("windows") or []:
        if not isinstance(w, dict) or not isinstance(w.get("name"), str) or not WINDOW_NAME.match(w["name"]):
            continue
        used = _num_or_text(w.get("used_percent"))
        if used is None:
            continue
        resets = _num_or_text(w.get("resets_at"))
        if resets is not None and resets <= now:
            continue
        ws.append({"name": w["name"], "used_percent": float(used), "resets_at": resets})
    limited = u.get("limited") is True
    until = _num_or_text(u.get("until"))
    if until is not None:
        limited = limited and until > now
        if until <= now:
            until = None
    elif not ws:
        limited = False
    top = max(ws, key=lambda w: w["used_percent"]) if ws else None
    return {"windows": ws, "limited": limited, "until": until, "max_used": top["used_percent"] if top else 0.0,
            "reset_of_max": top["resets_at"] if top else None}


def _route(route: str) -> dict:
    kind = "plan_account" if route in PLAN else "local_model" if route == "local" else "api_key"
    return {"route": route, "kind": kind, "connected": True, "usable": True, "state": "ok", "reason": None,
            "retry_at": None, "windows": [], "cap": None, "app_ceiling": None, "model": None, "rejected_status": None}


def _ceiling(c) -> dict:
    """The token's app_ceiling on a key route. None (no ceiling given) is a ceiling of 0, as the spend book and the call
    gate read it (8.2: no paid use), so a key route is never usable where the book refuses."""
    if not isinstance(c, dict):
        c = {}
    m, s, r = (_num(c.get(k)) or 0.0 for k in ("monthly_usd", "spent_usd", "reserved_usd"))
    return {"monthly_usd": float(m), "spent_usd": _r6(s), "reserved_usd": _r6(r), "left_usd": _r6(max(0.0, m - s - r))}


def _known(routes) -> list:
    seen = []
    for r in routes or []:
        if r in ROUTES and r not in seen:
            seen.append(r)
    return seen


def _order(chain) -> list:
    """The person's chain first, then every other route in the default order: all six are always listed."""
    return _known(list(chain or []) + list(CHAIN_DEFAULT))


def build(inp: dict) -> dict:
    """The routes object of 6.1. Input (all parsed, numbers in epoch seconds): now, tz, executor {id, platform, busy},
    chain, chosen_ask, connected, local_model, route_state (ai-routes.json), accounts (ai-accounts.json), caps
    {provider: {monthly_usd, alert_percent}}, spend {provider: {spent_usd, reserved_usd}} (the spend book, 6.4),
    app_ceiling {monthly_usd, spent_usd, reserved_usd} of the token (None: a ceiling of 0, no paid use), release {code, codex} (rules/apps.yaml) and
    switches {code, codex} (the person's, off when missing).

    State of a route, first match: not_connected (unsupported_platform: a plan route off the Mac that is not connected,
    section 9), not_offered (provider_terms: apps_plan_accounts off, 11.2, which is also every connected plan route
    off the Mac, as the call gate says), not_connected (no_key or missing), key_rejected (401 or
    403 on a key route), out (RouteState, until a named reset has passed), out (an account at its limit), capped (cap
    minus spent minus reserved at 0), alert (the cap's alert share, or an account at 95%), ok. `usable`: ok or alert,
    and for a key route also room left under the token's app_ceiling."""
    now = float(inp["now"])
    tz = inp.get("tz")
    ex = inp.get("executor") or {}
    platform = ex.get("platform")
    connected = set(inp.get("connected") or [])
    rstate = inp.get("route_state") if isinstance(inp.get("route_state"), dict) else {}
    accounts = inp.get("accounts") if isinstance(inp.get("accounts"), dict) else {}
    caps = inp.get("caps") if isinstance(inp.get("caps"), dict) else {}
    spend = inp.get("spend") if isinstance(inp.get("spend"), dict) else {}
    release = inp.get("release") if isinstance(inp.get("release"), dict) else {}
    rules = {"apps_plan_accounts": {r: {"release": release.get(r) is True, "person_default": False} for r in PLAN}}
    ceiling = _ceiling(inp.get("app_ceiling"))
    resets = None
    as_of = iso(now)
    routes = []
    for name in _order(inp.get("chain")):
        o = _route(name)
        if name == "local":
            o["model"] = inp.get("local_model") or None
        if name in KEY:
            o["app_ceiling"] = ceiling
        routes.append(o)
        if name in PLAN and platform != apps_rules.PLAN_PLATFORM and name not in connected:
            o.update(connected=False, state="not_connected", reason="unsupported_platform")
            continue
        if name in PLAN and not apps_rules.plan_account_offered(rules, name, inp.get("switches"), platform):
            o.update(connected=name in connected, state="not_offered", reason="provider_terms")
            continue
        if name not in connected:
            o.update(connected=False, state="not_connected", reason="no_key" if name in KEY else "missing")
            continue
        acc = _account(accounts.get(name), now) if name in PLAN else None
        if acc is not None:
            o["windows"] = [{"name": w["name"], "used_percent": w["used_percent"],
                             "resets_at": iso(w["resets_at"]) if w["resets_at"] is not None else None}
                            for w in acc["windows"]]
        cap = None
        p = ROUTE_PROVIDER.get(name)
        c = caps.get(p) if p else None
        if _num(c) is not None:                       # the engine's provider_caps form: {"claude": 50}
            c = {"monthly_usd": c, "alert_percent": None}
        c = c if isinstance(c, dict) else {}
        monthly = _num(c.get("monthly_usd")) or 0.0
        if p and monthly > 0:
            s = spend.get(p) if isinstance(spend.get(p), dict) else {}
            spent, reserved = _num(s.get("spent_usd")) or 0.0, _num(s.get("reserved_usd")) or 0.0
            if resets is None:
                resets = iso(month_end(now, tz))
            alert = c.get("alert_percent")
            alert = alert if _num(alert) is not None else None
            cap = {"scope": "executor", "monthly_usd": float(monthly), "spent_usd": _r6(spent),
                   "reserved_usd": _r6(reserved), "left_usd": _r6(max(0.0, monthly - spent - reserved)),
                   "alert_percent": alert, "resets_at": resets}
            o["cap"] = cap
        st = rstate.get(name) if isinstance(rstate.get(name), dict) else {}
        until = _num(st.get("until"))
        if st.get("down") is True and not (until is not None and now >= until):
            base = until if until is not None else _num(st.get("checked"))
            if base is None:
                base = _num(st.get("since"))
            retry = until if until is not None else (base + PROBE_EVERY_S if base is not None else None)
            o["retry_at"] = iso(retry) if retry is not None else None
            rej = st.get("rejected")
            if name in KEY and not isinstance(rej, bool) and rej in (401, 403):
                o.update(state="key_rejected", reason="rejected", rejected_status=int(rej))
            else:
                reason = st.get("reason")
                o.update(state="out", reason=reason if reason in OUT_WORDS else None)
        elif acc is not None and (acc["limited"] or acc["max_used"] >= 100):
            t = acc["until"] if acc["until"] is not None else (acc["reset_of_max"] if acc["max_used"] >= 100 else None)
            o.update(state="out", reason="limit", retry_at=iso(t) if t is not None else None)
        elif cap is not None and cap["left_usd"] <= 0:
            o.update(state="capped", retry_at=cap["resets_at"])
        elif cap is not None and cap["alert_percent"] is not None and \
                cap["spent_usd"] + cap["reserved_usd"] >= cap["monthly_usd"] * float(cap["alert_percent"]) / 100:
            o["state"] = "alert"
        elif acc is not None and acc["max_used"] >= NEAR_ACCOUNT_PERCENT:
            o["state"] = "alert"
    for o in routes:
        # usable for this token: a key route whose app_ceiling is used up is not, whatever its state (8.2, 6.4)
        spent_out = o["app_ceiling"] is not None and o["app_ceiling"]["left_usd"] <= 0
        o["usable"] = o["state"] in USABLE and not spent_out
    return {"as_of": as_of,
            "executor": {"id": ex.get("id"), "platform": platform, "online": True, "busy": ex.get("busy"),
                         "last_seen_at": as_of},
            "chain": _known(inp.get("chain")),
            "chosen": {"ask": inp.get("chosen_ask") if inp.get("chosen_ask") in ROUTES else None},
            "routes": routes}


def _read_json(path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def snapshot(state_dir: str, *, now: float, tz: Optional[str], executor: dict, chain, chosen_ask: str, connected,
             local_model: Optional[str], caps: dict, token_id: str, app_ceiling: Optional[float], release: dict,
             switches: Optional[dict]) -> dict:
    """build() from the executor's state folder: ai-routes.json, ai-accounts.json and the spend book (spend-ledger.jsonl
    and ai-reservations.json, read fresh under its lock). `caps` {provider: {monthly_usd, alert_percent}} are the
    person's Settings > AI > Spending limits; `app_ceiling` is the token's (None or 0: no paid use, the key routes are
    not usable, as SpendBook.check says). Raises when the spend book cannot be read (an unreadable book is never shown
    as room to spend)."""
    import os
    from .ask_spend import SpendBook
    d = os.path.expanduser(str(state_dir))
    monthly = {p: (_num((c or {}).get("monthly_usd")) or 0.0) for p, c in (caps or {}).items()}
    book = SpendBook(d, caps=monthly, token_id=token_id, app_ceiling=app_ceiling)
    spend = {}
    for route in KEY:
        p = ROUTE_PROVIDER[route]
        if monthly.get(p, 0.0) > 0 and p not in spend:
            fig = book.figures(route)
            spend[p] = {"spent_usd": fig["cap"]["spent_usd"], "reserved_usd": fig["cap"]["reserved_usd"]}
    a = book.figures("api")["app_ceiling"]          # the token's ceiling (0 when None) and its spend on asks
    ceiling = {"monthly_usd": a["monthly_usd"], "spent_usd": a["spent_usd"], "reserved_usd": a["reserved_usd"]}
    return build({"now": now, "tz": tz, "executor": executor, "chain": list(chain or []), "chosen_ask": chosen_ask,
                  "connected": list(connected or []), "local_model": local_model,
                  "route_state": _read_json(os.path.join(d, "ai-routes.json")),
                  "accounts": _read_json(os.path.join(d, "ai-accounts.json")),
                  "caps": caps or {}, "spend": spend, "app_ceiling": ceiling, "release": release or {},
                  "switches": switches or {}})


def release_of(rules: dict) -> dict:
    """The release values of apps_plan_accounts from apps_rules.load()."""
    plans = (rules or {}).get("apps_plan_accounts") or {}
    return {r: (plans.get(r) or {}).get("release") is True for r in PLAN}


# --- the signature (6.1, 8.1) -----------------------------------------------------------------------------------------

def _lp(b: bytes) -> bytes:
    return struct.pack(">I", len(b)) + b


def signing_message(token_id: str, executor_id: str, body: bytes) -> bytes:
    """LABEL || lp(token_id) || lp(executor_id) || lp(body): bound to the token (app_ceiling is per token) and the
    executor, and never valid for another purpose of the same key."""
    return LABEL.encode() + _lp(token_id.encode()) + _lp(executor_id.encode()) + _lp(body)


def body_bytes(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")


def sign_routes(obj: dict, seed: bytes, token_id: str, body: Optional[bytes] = None) -> dict:
    """The signed answer: the body travels as these exact bytes (a JSON string), so no side ever re-serializes it."""
    executor_id = (obj.get("executor") or {}).get("id")
    if not isinstance(executor_id, str) or not executor_id:
        raise ValueError("executor.id")
    b = body_bytes(obj) if body is None else body
    sig = apps_crypto.sign(seed, signing_message(token_id, executor_id, b))
    return {"token_id": token_id, "executor_id": executor_id, "body": b.decode("utf-8"),
            "signature": base64.b64encode(sig).decode("ascii")}


def verify_routes(wire, public_key: bytes, token_id: str, executor_id: str) -> Optional[dict]:
    """The routes object when the signature checks out for this token and executor and the body names that executor;
    else None. The bytes are verified before they are parsed."""
    if not isinstance(wire, dict) or wire.get("token_id") != token_id or wire.get("executor_id") != executor_id:
        return None
    body, sig = wire.get("body"), wire.get("signature")
    if not isinstance(body, str) or not isinstance(sig, str):
        return None
    try:
        raw_sig = base64.b64decode(sig, validate=True)
    except ValueError:
        return None
    b = body.encode("utf-8")
    if not apps_crypto.verify(public_key, signing_message(token_id, executor_id, b), raw_sig):
        return None
    try:
        obj = json.loads(b)
    except ValueError:
        return None
    if not isinstance(obj, dict) or (obj.get("executor") or {}).get("id") != executor_id:
        return None
    return obj


def free_retry_at(limits) -> Optional[str]:
    """6.2 paid_fallback_not_allowed: `retry_at` of the free routes, the earliest one, from the routes object."""
    routes = (limits or {}).get("routes") if isinstance(limits, dict) else None
    times = [r["retry_at"] for r in routes or [] if isinstance(r, dict) and r.get("route") in FREE
             and isinstance(r.get("retry_at"), str)]
    return min(times) if times else None
