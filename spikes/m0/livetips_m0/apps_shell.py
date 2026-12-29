"""PB-454 (parity H23, gap M18): Ask your computer on Windows, the rules the Mac keeps in LiveTipsCore (AppsSettings.swift,
AppsTokens.swift, AppsLinkService.aiAnswer) for the thin Windows shell. The shell (win/app/src-tauri/src/apps.rs) runs
the link process (`livetips_m0.apps_link serve`), keeps the executor's keys and the request keys in Credential Manager
and answers the link's needs; everything it decides with comes from here.

    python -m livetips_m0.apps_shell --api <url> --app-version <v>        one JSON request on stdin, one answer

Local ops (no server, no session): `settings` (the state, the release values, the asks of the last 24 hours),
`change` (one change of the settings), `answers` (the link's `plan_switches` and `token` answers), `ai` (the link's
`ai` answer from Settings > AI), `new_executor` (fresh keys, only when the shell has none), `clear_holds`.
Server ops (through `server_step` with the account's session): `consent`, `set_consent`, `tokens`, `create`, `revoke`.

The settings live in `<data>/state/apps-settings.json` with the Mac's field names: switches, route names and a dollar
ceiling per token id; never a token, a secret, a key or any text of an ask. Everything is off by default, and a missing
or damaged file reads as everything off. The executor's keys and a new token's request key travel only on this
process's pipes: they are never written to a file or a log here, and no error carries one.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

from . import apps_crypto as AC
from . import apps_rules

FILE = "apps-settings.json"
PLAN_ROUTES = tuple(apps_rules.PLAN_ROUTES)            # code, codex
KEY_ROUTES = ("api", "openai", "gemini")
ALL_ROUTES = ("code", "codex", "api", "openai", "gemini", "local")
SCOPES = ("ai:ask", "ai:read")
NAME_LIMIT = 80
STRING_PREFIX = "pnat1."
ASKS_WINDOW_S = 24 * 3600
PLATFORM = "windows"
LOCAL_OPS = ("settings", "change", "answers", "ai", "new_executor", "clear_holds")
SERVER_OPS = ("consent", "set_consent", "tokens", "create", "revoke")


# --- the settings (AppsSettings) -------------------------------------------------------------------------------------

def default_state() -> dict:
    return {"enabled": False, "explanationSeen": False, "planRoutes": {r: False for r in PLAN_ROUTES},
            "appsMayUseKeys": False, "tokens": {}}


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalized_token(t: Any) -> dict:
    """Known routes only, once each, in the default order; a ceiling that is not a finite number above 0 is 0; a key
    route needs a ceiling above 0 (8.2)."""
    t = t if isinstance(t, dict) else {}
    c = _num(t.get("appCeiling"))
    c = math.floor(c * 100 + 0.5) / 100 if c is not None and math.isfinite(c) and c > 0 else 0.0
    routes = t.get("routes") if isinstance(t.get("routes"), list) else []
    keep = [r for r in ALL_ROUTES if r in routes and (c > 0 or r not in KEY_ROUTES)]
    return {"routes": keep, "appCeiling": c}


def decode(raw: Any) -> dict:
    """AppsSettings.decode: anything that is not the object is everything off; an unknown plan route is dropped."""
    s = default_state()
    if not isinstance(raw, dict):
        return s
    for k in ("enabled", "explanationSeen", "appsMayUseKeys"):
        s[k] = raw.get(k) is True
    plan = raw.get("planRoutes") if isinstance(raw.get("planRoutes"), dict) else {}
    s["planRoutes"] = {r: plan.get(r) is True for r in PLAN_ROUTES}
    toks = raw.get("tokens") if isinstance(raw.get("tokens"), dict) else {}
    s["tokens"] = {i: normalized_token(t) for i, t in toks.items() if isinstance(i, str) and i}
    return s


def path_of(data: Path) -> Path:
    return Path(data) / "state" / FILE


def read(data: Path) -> dict:
    try:
        return decode(json.loads(path_of(data).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return default_state()


def write(data: Path, s: dict) -> None:
    p = path_of(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(decode(s), sort_keys=True))
    os.replace(tmp, p)


def changed(s: dict, ch: Any) -> dict:
    """One change from the screen. Anything unknown changes nothing; there is no plan switch for Gemini."""
    out = decode(s)
    ch = ch if isinstance(ch, dict) else {}
    what = ch.get("what")
    if what == "enabled":
        out["enabled"] = ch.get("on") is True
    elif what == "explained":
        out["explanationSeen"] = True
    elif what == "plan" and ch.get("route") in PLAN_ROUTES:
        out["planRoutes"][ch["route"]] = ch.get("on") is True
    elif what == "keys":
        out["appsMayUseKeys"] = ch.get("on") is True
    elif what == "token" and isinstance(ch.get("id"), str) and ch["id"]:
        out["tokens"][ch["id"]] = normalized_token({"routes": ch.get("routes"), "appCeiling": ch.get("appCeiling")})
    elif what == "add_token" and isinstance(ch.get("id"), str) and ch["id"]:
        out["tokens"].setdefault(ch["id"], {"routes": ["local"], "appCeiling": 0.0})     # 8.2: the local model, no money
    elif what == "remove_token":
        out["tokens"].pop(ch.get("id"), None)
    elif what == "prune" and isinstance(ch.get("keep"), list):
        out["tokens"] = {i: t for i, t in out["tokens"].items() if i in ch["keep"]}
    return out


def plan_switches_answer(s: dict) -> dict:
    """The link's `plan_switches`: code and codex only, never gemini."""
    s = decode(s)
    return {r: s["planRoutes"][r] is True for r in PLAN_ROUTES}


def token_answer(s: dict, token_id: str) -> Optional[dict]:
    """The link's `token`; None for a token with no setting: it may use no route."""
    s = decode(s)
    t = s["tokens"].get(token_id)
    if t is None:
        return None
    return {"routes": list(t["routes"]), "app_ceiling": t["appCeiling"], "apps_may_use_keys": s["appsMayUseKeys"]}


def release_values(rules: Optional[dict] = None) -> dict:
    try:
        plans = (rules or apps_rules.load())["apps_plan_accounts"]
    except Exception:                      # noqa: BLE001 (a rules file that does not load: every plan route off)
        return {r: False for r in PLAN_ROUTES}
    return {r: (plans.get(r) or {}).get("release") is True for r in PLAN_ROUTES}


def plan_route_state(s: dict, route: str, release: dict, platform: str = PLATFORM) -> str:
    """`unavailable` off the person's Mac (11.2, rules/apps.yaml: plan routes on a Windows executor stay off) or when
    the release value is off; else the person's switch."""
    if route not in PLAN_ROUTES or release.get(route) is not True or platform != apps_rules.PLAN_PLATFORM:
        return "unavailable"
    return "on" if decode(s)["planRoutes"][route] else "off"


def ask_rows(jsonl: str, now: float, limit: int = 200) -> list:
    """AppsSettings.askRows: the asks that started in the last 24 hours, newest first, from the record's `started`,
    `call` and `finished` lines. Never a text, a client request id or a hash: the record holds none."""
    started, order, finished, last_call = {}, [], {}, {}
    for line in (jsonl or "").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict) or not isinstance(o.get("ask_id"), str) or not o["ask_id"]:
            continue
        i, ev = o["ask_id"], o.get("event")
        if ev == "started":
            at = _num(o.get("at"))
            if at is None:
                continue
            if i not in started:
                order.append(i)
            started[i] = (o.get("token") if isinstance(o.get("token"), str) else "", at)
        elif ev == "call" and isinstance(o.get("route"), str):
            last_call[i] = o["route"]
        elif ev == "finished":
            finished[i] = o
    rows = []
    for i in order:
        tok, at = started[i]
        if at < now - ASKS_WINDOW_S or at > now + 300:
            continue
        f = finished.get(i)
        if f is None:
            rows.append({"ask_id": i, "token_id": tok, "at": at, "route": last_call.get(i), "status": "unfinished",
                         "input_tokens": None, "output_tokens": None, "cost_usd": None, "billed": False, "switched": False})
            continue
        u = f.get("usage") if isinstance(f.get("usage"), dict) else {}
        n = lambda k: int(_num(u.get(k))) if _num(u.get(k)) is not None else None      # noqa: E731
        att = f.get("attempts") if isinstance(f.get("attempts"), list) else []
        rows.append({"ask_id": i, "token_id": tok, "at": at,
                     "route": f.get("route") if isinstance(f.get("route"), str) else None,
                     "status": f.get("status") if isinstance(f.get("status"), str) else "unknown",
                     "input_tokens": n("input_tokens"), "output_tokens": n("output_tokens"), "cost_usd": _num(u.get("cost_usd")),
                     "billed": f.get("billed") is True,
                     "switched": len({a.get("route") for a in att if isinstance(a, dict) and isinstance(a.get("route"), str)}) > 1})
    rows.sort(key=lambda r: r["at"], reverse=True)
    return rows[:limit]


# --- the executor's keys and the token string (AppsTokens, AppsKeyVault) ----------------------------------------------

def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: Any) -> Optional[bytes]:
    try:
        return base64.b64decode(s.encode("ascii"), validate=True) if isinstance(s, str) and s else None
    except ValueError:
        return None


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def new_executor(make_id: Optional[Callable[[], str]] = None) -> dict:
    """The executor's record, made once: an id and two private keys (X25519 for the seal, the Ed25519 seed for the
    signed routes answer), standard base64 as the Mac's AppsKeyVault.Record keeps them."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
    raw = (Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    eid = make_id() if make_id else "ex_" + os.urandom(8).hex()
    return {"executorID": eid, "encKey": _b64(X25519PrivateKey.generate().private_bytes(*raw)),
            "signSeed": _b64(Ed25519PrivateKey.generate().private_bytes(*raw))}


def identity(rec: Any) -> Optional[dict]:
    """The public side of a record (what goes into every token string); None for a record that is not whole."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    rec = rec if isinstance(rec, dict) else {}
    eid, enc, seed = rec.get("executorID"), _unb64(rec.get("encKey")), _unb64(rec.get("signSeed"))
    if not isinstance(eid, str) or not eid or not enc or not seed or len(enc) != 32 or len(seed) != 32:
        return None
    try:
        epk = X25519PrivateKey.from_private_bytes(enc).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        spk = AC.signing_public_key(seed)
    except ValueError:
        return None
    return {"executor_id": eid, "enc_pk": epk, "sign_pk": spk}


def token_string(token_id: str, executor_id: str, secret: bytes, enc_pk: bytes, sign_pk: bytes) -> str:
    """8.1: `pnat1.` + base64url (no padding) of a JSON object with exactly five members, keys sorted."""
    o = {"token_id": token_id, "executor_id": executor_id, "secret": b64url(secret), "enc_pk": b64url(enc_pk),
         "sign_pk": b64url(sign_pk)}
    return STRING_PREFIX + b64url(json.dumps(o, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def bearer_text(server_bearer: bytes) -> str:
    return server_bearer.hex()


def bearer_hash(server_bearer: bytes) -> str:
    return hashlib.sha256(bearer_text(server_bearer).encode("ascii")).hexdigest()


def clean_name(name: Any) -> Optional[str]:
    n = name.strip() if isinstance(name, str) else ""
    return n if n and len(n) <= NAME_LIMIT else None


# --- the link's `ai` answer (AppsLinkService.aiAnswer, AppsLink.aiAnswer) ---------------------------------------------

def ai_answer(data: Path, plan: Optional[dict] = None) -> dict:
    """Settings > AI as the tips engine gets it (state/ai-plan.json, written by ai_setup.plan): the `prep` route, the
    chain, the models, the monthly caps. Never a key. OpenAI and Gemini are left out of `connected`: the core's legs read
    their keys from the environment, which the link never gets."""
    from . import ai_setup
    from .apiprep import DEFAULT_MODEL
    data = Path(data)
    if plan is None:
        try:
            plan = json.loads((data / "state" / "ai-plan.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            plan = {}
    plan = plan if isinstance(plan, dict) else {}
    side = plan.get("sidecar") if isinstance(plan.get("sidecar"), dict) else {}
    s = ai_setup.read_settings(data)
    b = ai_setup.budgets(data)
    caps = {p: {"monthly_usd": v["monthlyUSD"], "alert_percent": v["alertPercent"]} for p, v in b.items() if v["monthlyUSD"] > 0}
    conn = [r for r in (plan.get("connected") or []) if isinstance(r, str) and r not in ("openai", "gemini")]
    chain = side.get("chain") if isinstance(side.get("chain"), list) else ai_setup.enabled_chain(s, [])
    routes = side.get("routes") if isinstance(side.get("routes"), dict) else {}
    return {"cfg": {"api_key_env": "CLAUDE_API", "ai": side, "provider_caps": ai_setup.caps(b)},
            "model": DEFAULT_MODEL, "chain": chain, "chosen_ask": routes.get("prep") or s["prep"],
            "connected": sorted(conn), "local_model": s.get("localModel") or None, "caps": caps}


# --- the steps --------------------------------------------------------------------------------------------------------

def data_dir() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def local_step(req: dict, data: Path, now: Optional[float] = None) -> dict:
    op = req.get("op")
    if op == "settings":
        try:
            text = (data / "state" / "ai-asks.jsonl").read_text(encoding="utf-8")
        except OSError:
            text = ""
        rel = release_values()
        s = read(data)
        return {"ok": True, "state": s, "release": rel, "platform": PLATFORM,
                "plan": {r: plan_route_state(s, r, rel) for r in PLAN_ROUTES},
                "asks": ask_rows(text, time.time() if now is None else now)}
    if op == "change":
        s = changed(read(data), req.get("change"))
        write(data, s)
        return {"ok": True, "state": s}
    if op == "answers":
        s = read(data)
        return {"ok": True, "plan_switches": plan_switches_answer(s),
                "token": token_answer(s, req["token_id"]) if isinstance(req.get("token_id"), str) else None}
    if op == "ai":
        return {"ok": True, "ai": ai_answer(data)}
    if op == "new_executor":
        return {"ok": True, "executor": new_executor()}
    if op == "clear_holds":
        from . import ask_spend
        try:
            ask_spend.clear_reservations(str(data / "state"))
        except Exception as e:             # noqa: BLE001 (the error's type only)
            return {"ok": False, "error": type(e).__name__}
        return {"ok": True}
    return {"ok": False, "error": "unknown op"}


def _problem(code: int, d: bytes) -> dict:
    from . import server_step as SS
    o = SS.obj(d)
    t = o.get("type") if isinstance(o, dict) and isinstance(o.get("type"), str) and o.get("type") else None
    return {"ok": False, "error": "server", "code": code, "type": t}


def server_step(api, req: dict, secret: Optional[Callable[[], bytes]] = None) -> dict:
    from . import call_sync as CS
    from . import server_step as SS
    a = SS.fields(req)
    op = a.get("op", req.get("op"))
    if op == "consent":
        code, d = api.call("GET", "/v1/ai/consent")
        if code != 200:
            return _problem(code, d)
        o = SS.obj(d) if d else {}
        o = o if isinstance(o, dict) else {}
        return {"ok": True, "enabled": o.get("enabled") is True, "allowed_by_organization": o.get("allowed_by_organization") is not False}
    if op == "set_consent":
        code, d = api.call("PUT", "/v1/ai/consent", CS.json_bytes({"enabled": a.get("enabled") is True}))
        return {"ok": True} if 200 <= code <= 204 else _problem(code, d)
    if op == "tokens":
        code, d = api.call("GET", "/v1/ai/tokens")
        o = SS.obj(d) if code == 200 else None
        if not isinstance(o, dict) or not isinstance(o.get("items"), list):
            return _problem(code, d) if code != 200 else {"ok": False, "error": "bad_answer"}
        items = [{"id": i["id"], "name": i.get("name") if isinstance(i.get("name"), str) else "",
                  "executor_id": i.get("executor_id") if isinstance(i.get("executor_id"), str) else "",
                  "created_at": i.get("created_at") if isinstance(i.get("created_at"), str) else None,
                  "last_used_at": i.get("last_used_at") if isinstance(i.get("last_used_at"), str) else None}
                 for i in o["items"] if isinstance(i, dict) and isinstance(i.get("id"), str) and i["id"]]
        return {"ok": True, "items": items}
    if op == "create":
        name = clean_name(a.get("name"))
        if name is None:
            return {"ok": False, "error": "bad_name"}
        me = identity(a.get("executor"))
        if me is None:
            return {"ok": False, "error": "vault"}
        sec = (secret or (lambda: os.urandom(AC.SECRET_LENGTH)))()
        server_bearer, request_key = AC.split_token_secret(sec)
        body = {"name": name, "scopes": list(SCOPES), "executor_id": me["executor_id"], "bearer_hash": bearer_hash(server_bearer)}
        code, d = api.call("POST", "/v1/ai/tokens", CS.json_bytes(body))
        if code not in (200, 201):
            return _problem(code, d)
        o = SS.obj(d)
        tid = o.get("id") if isinstance(o, dict) else None
        if not isinstance(tid, str) or not tid:
            return {"ok": False, "error": "server", "code": code, "type": None}
        return {"ok": True, "token_id": tid, "request_key": _b64(request_key),
                "token_string": token_string(tid, me["executor_id"], sec, me["enc_pk"], me["sign_pk"])}
    if op == "revoke":
        tid = a.get("token_id")
        if not isinstance(tid, str) or not tid:
            return {"ok": False, "error": "bad_token"}
        import urllib.parse
        code, d = api.call("DELETE", "/v1/ai/tokens/" + urllib.parse.quote(tid, safe=""))
        return {"ok": True} if code in (204, 200, 404) else _problem(code, d)
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    from . import server_step as SS
    from . import shell_access
    ap = argparse.ArgumentParser(prog="livetips_m0.apps_shell")
    ap.add_argument("--api", default="")
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()
    except ValueError:
        req = {}
    req = req if isinstance(req, dict) else {}
    op = SS.fields(req).get("op", req.get("op"))
    if op in LOCAL_OPS:
        out = local_step(SS.fields(req), data_dir())
    elif op in SERVER_OPS:
        out = SS.run_step(req, a.api, a.app_version, server_step)
    else:
        out = {"ok": False, "error": "unknown op"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
