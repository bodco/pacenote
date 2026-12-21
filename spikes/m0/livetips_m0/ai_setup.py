"""The AI side of the Windows client (parity B2, B3, F6, F7, F9): which AI each job runs on, what is connected, the
health of each way, the accounts and the model lists. The Mac keeps this in Swift (AppConfig.AIRoutes, AIDefaults,
AIChain, AIRoute.env, ModelCatalog, IntegrationHealth); here it is one core module the shell calls with one JSON
request on stdin and one JSON answer on stdout:

    python -m livetips_m0.ai_setup --data <line folder>        {"op": "plan" | "status" | "set" | "catalog" | "ping" | "alerts"}

The keys (CLAUDE_API, OPENAI_API_KEY, GEMINI_API_KEY) come in the child's environment only, from Windows Credential
Manager; an answer never holds a key, only whether there is one. The settings live in <data>/state/ai-settings.json
with the Mac's field names (prep, tips, after, autoSwitch, chain, openaiPrep, ...). `plan` writes
<data>/state/ai-plan.json: per job the environment the shell gives a child (LT_AI_ROUTE, LT_AI_AUTO, LT_AI_CHAIN, the
OpenAI, Gemini and local models), and the `ai` block of the tips engine's sidecar-config.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from . import routing

ROUTES = ("api", "code", "codex", "openai", "gemini", "local")
NAMES = {"api": "Claude API", "code": "Claude account (Claude Code)", "codex": "ChatGPT account (Codex)",
         "openai": "OpenAI API", "gemini": "Gemini API", "local": "Local model (Ollama)"}
KEY_ENV = {"api": "CLAUDE_API", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
DEFAULT_ORDER = ["code", "codex", "api", "openai", "gemini", "local"]   # AIChain.defaultOrder
ACCOUNTS = ["code", "codex"]                                            # AIDefaults.accounts
JOBS = ("tips", "prep", "after", "ask", "evidence")

DEFAULTS = {
    "prep": "code", "tips": "api", "after": "code", "autoSwitch": True, "localFallback": True,
    "openaiPrep": "gpt-6.1-sol", "openaiTips": "gpt-6-luna", "openaiAfter": "gpt-6.1-sol",
    "geminiPrep": "gemini-3.8-flash", "geminiTips": "gemini-3.5-flash-lite", "geminiAfter": "gemini-3.8-flash",
    "geminiFallback": False, "localModel": "gemma4:26b", "seen": None,
}


# --- settings ------------------------------------------------------------------------------------------------------

def settings_path(data: Path) -> Path:
    return data / "state" / "ai-settings.json"


def normalized_chain(chain, local_on: bool = True) -> list:
    """AIChain.normalized: unknown routes dropped, the first of a duplicate kept, a missing route added (on)."""
    out, seen = [], set()
    for e in chain or []:
        r = e.get("route") if isinstance(e, dict) else None
        if r in DEFAULT_ORDER and r not in seen:
            seen.add(r)
            out.append({"route": r, "on": bool(e.get("on", True))})
    for r in DEFAULT_ORDER:
        if r not in seen:
            out.append({"route": r, "on": local_on if r == "local" else True})
    return out


def normalize(raw) -> dict:
    s = dict(DEFAULTS)
    raw = raw if isinstance(raw, dict) else {}
    for k, d in DEFAULTS.items():
        v = raw.get(k, d)
        if k in ("prep", "tips", "after"):
            s[k] = v if v in ROUTES else d
        elif isinstance(d, bool):
            s[k] = bool(v)
        elif k == "seen":
            s[k] = [r for r in v if r in ROUTES] if isinstance(v, list) else None
        else:
            s[k] = v.strip() if isinstance(v, str) and v.strip() else d
    if s["tips"] == "local":            # live tips never run on the local model (routing.chain_allowed)
        s["tips"] = DEFAULTS["tips"]
    s["chain"] = normalized_chain(raw.get("chain"), s["localFallback"])
    return s


def read_settings(data: Path) -> dict:
    try:
        return normalize(json.loads(settings_path(data).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return normalize({})


def write_settings(data: Path, s: dict) -> None:
    p = settings_path(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


def patched(s: dict, patch: dict) -> dict:
    """A change from Settings: only known fields; a route the job may not use is refused (tips never local)."""
    out = dict(s)
    for k, v in (patch or {}).items():
        if k == "chain":
            out["chain"] = v
        elif k in DEFAULTS and k != "seen":
            out[k] = v
    return normalize(out)


# --- what is connected (AIRoute.available, AIDefaults, AIChain) -----------------------------------------------------

def claude_signed_in(home: Optional[str] = None) -> bool:
    """Claude Code keeps its sign-in in ~/.claude/.credentials.json on Windows and Linux (the macOS keychain on a Mac).
    Only whether the file is there: it is never read."""
    home = home or os.path.expanduser("~")
    return Path(home, ".claude", ".credentials.json").is_file()


def codex_signed_in(cli: Optional[str], home: Optional[str] = None) -> Optional[bool]:
    """ChatGPT account through the Codex CLI: its auth file (~/.codex/auth.json) is there; None without the CLI."""
    if not cli:
        return None
    home = home or os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return Path(home, "auth.json").is_file()


def rejected_routes(state: dict) -> set:
    """PB-97: a key the provider rejected is not there until it is checked again."""
    return {r for r, v in (state or {}).items() if isinstance(v, dict) and v.get("rejected") is not None
            and v.get("down")}


def connected(env, clis: dict, local_models: list, state: dict) -> set:
    """The AIs a job can use now: a key, a CLI that is signed in, a downloaded local model; minus rejected keys."""
    out = {r for r, k in KEY_ENV.items() if (env.get(k) or "").strip()}
    if clis.get("code") and clis.get("code_signed_in", True):
        out.add("code")
    if clis.get("codex") and clis.get("codex_signed_in", True):
        out.add("codex")
    if local_models:
        out.add("local")
    return out - rejected_routes(state)


def preference(job: str) -> list:
    """AIDefaults.preference: tips on the fast keys first, the other jobs on the accounts first."""
    return ["api", "openai", "gemini", "code", "codex"] if job == "tips" else ["code", "codex", "api", "openai", "gemini", "local"]


def pick(job: str, chosen: str, conn: set) -> str:
    if chosen in conn and routing.chain_allowed(chosen, job):
        return chosen
    return next((r for r in preference(job) if r in conn and routing.chain_allowed(r, job)), chosen)


def adopt(s: dict, conn: set) -> dict:
    """AIDefaults.apply (without the unchecked wait): an account connected since the last look becomes the
    preparation and after-the-call AI; a job whose AI is not connected moves to one that is; `seen` follows."""
    out = dict(s)
    if out.get("seen") is not None:
        seen = set(out["seen"])
        acc = next((a for a in ACCOUNTS if a in conn and a not in seen), None)
        if acc:
            out["prep"] = acc
            out["after"] = acc
    for job in ("prep", "after", "tips"):
        out[job] = pick(job, out[job], conn)
    out["seen"] = [r for r in DEFAULT_ORDER if r in conn]
    return out


def route_of(s: dict, job: str) -> str:
    return s["prep"] if job == "prep" else s["tips"] if job == "tips" else s["after"]


def model_of(s: dict, provider: str, job: str) -> str:
    j = "Prep" if job == "prep" else "Tips" if job == "tips" else "After"
    return s[provider + j]


def enabled_chain(s: dict, local_models: list) -> list:
    return [e["route"] for e in s["chain"] if e["on"] and (e["route"] != "local" or local_models)]


def job_env(s: dict, job: str, local_models: list, provider_caps: Optional[dict] = None) -> dict:
    """AIRoute.env without the keys and the CLIs (the shell adds those): what a child of this job gets."""
    extra = {"LT_PROVIDER_CAPS": json.dumps(provider_caps, sort_keys=True)} if provider_caps else {}
    return {**extra, "LT_AI_ROUTE": route_of(s, job), "LT_AI_AUTO": "1" if s["autoSwitch"] else "0",
            "LT_AI_CHAIN": json.dumps(enabled_chain(s, local_models)),
            "LT_OPENAI_MODEL": model_of(s, "openai", job), "LT_GEMINI_MODEL": model_of(s, "gemini", job),
            "LT_GEMINI_FALLBACK": "1" if s["geminiFallback"] else "0", "LT_LOCAL_MODEL": s["localModel"],
            "LT_LOCAL_FALLBACK": "1" if job != "tips" and s["localFallback"] else "0"}


def sidecar_block(s: dict, local_models: list, state_path: str, claude_cli: Optional[str]) -> dict:
    """AIRoute.sidecarBlock: the `ai` part of the tips engine's sidecar-config.json."""
    return {"routes": {"prep": s["prep"], "tips": s["tips"], "after": s["after"]}, "auto": s["autoSwitch"],
            "state": state_path, "chain": enabled_chain(s, local_models),
            "openai_models": {j: model_of(s, "openai", j) for j in ("prep", "tips", "after")},
            "gemini_models": {j: model_of(s, "gemini", j) for j in ("prep", "tips", "after")},
            "gemini_fallback": s["geminiFallback"], "claude_cli": claude_cli or ""}


# --- health (IntegrationHealth, KeyRejectedAlert, NoCreditAlert) ------------------------------------------------------

def health(s: dict, conn: set, state: dict, now: Optional[float] = None, spend: Optional[list] = None) -> dict:
    """One level for the window's icon (ok, warn, bad) and the reasons, each with its route. A rejected key and no
    credit on a way a job uses are `bad`; another way that is out, or a job with no AI at all, too; out on a way no
    job uses is `warn`."""
    now = now or time.time()
    used = {route_of(s, j) for j in ("prep", "tips", "after")}
    items = []
    for r, v in (state or {}).items():
        if r not in ROUTES or not isinstance(v, dict) or not v.get("down"):
            continue
        reason = "key_rejected" if v.get("rejected") is not None else "no_credit" if v.get("reason") == "credit" \
            else "limit" if v.get("reason") in ("limit", "quota") else "signed_out" if v.get("reason") == "auth" else "out"
        until = v.get("until")
        if reason == "limit" and until and float(until) <= now:
            continue
        items.append({"route": r, "reason": reason, "until": until, "used": r in used})
    for row in spend or []:            # F8: a provider at its alert share or its monthly limit
        if row["level"] != "ok":
            items.append({"route": row["route"], "reason": "spend_capped" if row["level"] == "capped" else "spend_alert",
                          "spent": row["spent"], "cap": row["monthlyUSD"], "pct": row["alertPercent"], "used": row["route"] in used})
    for j in ("prep", "tips", "after"):
        if not any(routing.chain_allowed(r, j) for r in conn):
            items.append({"route": None, "reason": "no_ai", "job": j, "used": True})
    bad = any(i["used"] and i["reason"] in ("key_rejected", "no_credit", "no_ai", "signed_out", "spend_capped") for i in items)
    level = "bad" if bad else "warn" if items else "ok"
    return {"level": level, "items": items}


# --- spending limits (F8: ProviderLimits, SpendWatch) -----------------------------------------------------------------

PROVIDERS = ("claude", "openai", "gemini")
PROVIDER_ROUTE = {"claude": "api", "openai": "openai", "gemini": "gemini"}


def budgets(data: Path) -> dict:
    """providerBudgets of <data>/settings.json (the Mac's AppConfig names, rules/settings.schema.json)."""
    from . import app_settings
    pb = app_settings.load(data / "settings.json").get("providerBudgets") or {}
    return {p: {"monthlyUSD": float((pb.get(p) or {}).get("monthlyUSD") or 0),
                "alertPercent": float((pb.get(p) or {}).get("alertPercent") or 80)} for p in PROVIDERS}


def caps(b: dict) -> dict:
    """ProviderLimits.caps: the set limits only (LT_PROVIDER_CAPS, sidecar provider_caps)."""
    return {p: v["monthlyUSD"] for p, v in b.items() if v["monthlyUSD"] > 0}


def month_spend(data: Path) -> dict:
    """This month's API spend per provider from state/spend-ledger.jsonl (the accounts' plans are not in it)."""
    from .cost import ProviderCaps
    return ProviderCaps({p: 1.0 for p in PROVIDERS}, data / "state" / "spend-ledger.jsonl").month_spent()


def spend_level(spent: float, b: dict) -> str:
    """ProviderLimits.level: ok below the alert share, alert from it, capped at the limit; ok with no limit."""
    if b["monthlyUSD"] <= 0:
        return "ok"
    if spent >= b["monthlyUSD"]:
        return "capped"
    return "alert" if spent >= b["monthlyUSD"] * b["alertPercent"] / 100 else "ok"


def spending(data: Path, env) -> list:
    """The rows of Settings > Spending: the providers with a key, their spend this month, limit and level."""
    b, spent = budgets(data), month_spend(data)
    out = []
    for p in PROVIDERS:
        if not (env.get(KEY_ENV[PROVIDER_ROUTE[p]]) or "").strip():
            continue
        sp = round(spent.get(p, 0.0), 4)
        out.append({"provider": p, "route": PROVIDER_ROUTE[p], "spent": sp, **b[p], "level": spend_level(sp, b[p])})
    return out


def alerts_path(data: Path) -> Path:
    return data / "state" / "spend-alerts.json"


def due_alerts(data: Path, env, month: Optional[str] = None) -> list:
    """SpendWatch.check: each provider's alert once a month per level (the limit also marks its alert shown)."""
    month = month or time.strftime("%Y-%m")
    try:
        shown = set(json.loads(alerts_path(data).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        shown = set()
    out = []
    for row in spending(data, env):
        lv = row["level"]
        key = "%s.%s.%s" % (row["provider"], month, lv)
        if lv == "ok" or key in shown:
            continue
        shown.add(key)
        if lv == "capped":
            shown.add("%s.%s.alert" % (row["provider"], month))
        out.append(row)
    if out:
        p = alerts_path(data)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sorted(k for k in shown if ".%s." % month in k)), encoding="utf-8")
    return out


# --- model catalog (ModelCatalog.swift) ------------------------------------------------------------------------------

PRICED = ["gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.4-mini",
          "gemini-4-argon", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
          "haiku-5-5", "sonnet-5-5", "opus-5-5", "sonnet-5", "opus-5", "haiku-4-5", "sonnet-4"]
LABELS = {
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite · fastest · $0.30 / $2.50",
    "gemini-3.8-flash": "Gemini 3.8 Flash · balanced · $0.75 / $3.75",
    "gemini-4-argon": "Gemini 4 Argon · most capable · $2 / $10",
    "gpt-6-luna": "GPT-6 Luna · fastest, like Haiku · $0.10 / $0.50",
    "gpt-6.1-terra": "GPT-6.1 Terra · fast, between Haiku and Sonnet · $1 / $5",
    "gpt-6.1-sol": "GPT-6.1 Sol · balanced, like Sonnet · $2 / $10",
    "gpt-6-astra": "GPT-6 Astra · most capable, above Opus in price · $10 / $50",
    "gpt-5.4-mini": "GPT-5.4 mini · older · $0.75 / $4.50",
}
BUILTIN = {"gemini": ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-argon"],
           "openai": ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol", "gpt-6-astra", "gpt-5.4-mini"],
           "claude": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-sonnet-5", "claude-opus-5"]}
GEMINI_SKIP = ["embedding", "image", "tts", "audio", "live", "native", "robotics", "computer-use", "imagen", "veo", "aqa",
               "learnlm", "latest", "customtools", "deep-research"]
OPENAI_SKIP = ["embedding", "whisper", "tts", "audio", "realtime", "image", "transcribe", "moderation", "search",
               "instruct", "chat-latest", "dall", "sora", "davinci", "babbage"]
CLAUDE_FAMILIES = ["haiku", "sonnet", "opus", "fable", "mythos"]
CATALOG_MAX_AGE_S = 6 * 3600


def is_known(mid: str) -> bool:
    m = mid.lower()
    return any(f in m for f in PRICED)


def entry(mid: str, name: Optional[str] = None, created: float = 0) -> dict:
    return {"id": mid, "label": LABELS.get(mid) or (name or mid), "known": is_known(mid), "created": created}


def has_date_suffix(mid: str) -> bool:
    p = mid.split("-")
    if len(p) < 4:
        return False
    y, m, d = p[-3], p[-2], p[-1]
    return len(y) == 4 and len(m) == 2 and len(d) == 2 and (y + m + d).isdigit()


def is_gemini_text(mid: str, methods) -> bool:
    return mid.startswith("gemini-") and "generateContent" in (methods or []) and not any(s in mid for s in GEMINI_SKIP)


def is_openai_text(mid: str) -> bool:
    return mid.startswith("gpt-") and not any(s in mid for s in OPENAI_SKIP) and not has_date_suffix(mid)


def is_claude_text(mid: str) -> bool:
    return mid.startswith("claude-") and any(f in mid for f in CLAUDE_FAMILIES)


def epoch(s: Optional[str]) -> float:
    if not s:
        return 0.0
    from datetime import datetime
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def parse(provider: str, body: dict):
    """(entries, next page or None) from the provider's own model list."""
    out = []
    if provider == "gemini":
        for m in body.get("models") or []:
            raw = m.get("name") or ""
            mid = raw[7:] if raw.startswith("models/") else raw
            if raw and is_gemini_text(mid, m.get("supportedGenerationMethods")):
                out.append(entry(mid, m.get("displayName")))
        return out, (body.get("nextPageToken") or None)
    if provider == "openai":
        for m in body.get("data") or []:
            mid = m.get("id") or ""
            if is_openai_text(mid):
                out.append(entry(mid, None, float(m.get("created") or 0)))
        return out, None
    for m in body.get("data") or []:
        mid = m.get("id") or ""
        if is_claude_text(mid):
            out.append(entry(mid, m.get("display_name"), epoch(m.get("created_at"))))
    return out, (body.get("last_id") if body.get("has_more") and body.get("last_id") else None)


def version(mid: str) -> float:
    parts = []
    for c in mid.split("-"):
        try:
            float(c)
            ok = len(c) <= 4
        except ValueError:
            ok = False
        if ok:
            parts.append(c)
        elif parts:
            break
    if not parts:
        return 0.0
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit() and len(parts[1]) <= 2:
        return float(parts[0] + "." + parts[1])
    return float(parts[0])


def ordered(entries: list) -> list:
    """Newest first: by the provider's date, else by the version in the name; the same model once."""
    seen, out = set(), []
    for e in sorted(entries, key=lambda e: (-e["created"], -version(e["id"]), e["id"])):
        if e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    return out


def choices(provider: str, live: list, selected: str) -> list:
    lst = ordered(live) if live else ordered([entry(m) for m in BUILTIN[provider]])
    if selected and not any(e["id"] == selected for e in lst):
        lst.append(entry(selected))
    return lst


def cache_path(data: Path, provider: str) -> Path:
    return data / "state" / ("models-%s.json" % provider)


def load_cache(data: Path, provider: str):
    try:
        c = json.loads(cache_path(data, provider).read_text(encoding="utf-8"))
        entries = [entry(e["id"], e.get("label"), float(e.get("created") or 0)) for e in c.get("entries") or []]
        return (entries, float(c.get("fetchedAt") or 0)) if entries else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_cache(data: Path, provider: str, entries: list, now: float) -> None:
    p = cache_path(data, provider)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"fetchedAt": now, "entries": entries}), encoding="utf-8")


def fresh(fetched_at: float, now: float) -> bool:
    return now >= fetched_at and now - fetched_at < CATALOG_MAX_AGE_S


def _get(url: str, headers: dict, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310  fixed https hosts of the providers
        return json.loads(r.read().decode("utf-8"))


def fetch(provider: str, key: str, get=_get) -> list:
    """The provider's whole text-model list with the key (the key in a header, never in a log or an answer)."""
    out, page = [], None
    for _ in range(10):
        if provider == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200" + ("&pageToken=" + page if page else "")
            body = get(url, {"x-goog-api-key": key})
        elif provider == "openai":
            body = get("https://api.openai.com/v1/models", {"Authorization": "Bearer " + key})
        else:
            url = "https://api.anthropic.com/v1/models?limit=100" + ("&after_id=" + page if page else "")
            body = get(url, {"x-api-key": key, "anthropic-version": "2023-06-01"})
        got, page = parse(provider, body)
        out += got
        if not page:
            break
    return out


def catalog(data: Path, provider: str, key: str, force: bool = False, now: Optional[float] = None, get=_get) -> dict:
    """The list a picker shows: the cache while it is fresh, else the provider's list with the key, else the cache
    or the built-in list. `source` says which."""
    now = now or time.time()
    cached = load_cache(data, provider)
    if cached and not force and fresh(cached[1], now):
        return {"provider": provider, "entries": ordered(cached[0]), "source": "cache"}
    if key:
        try:
            live = fetch(provider, key, get)
            if live:
                save_cache(data, provider, live, now)
                return {"provider": provider, "entries": ordered(live), "source": "live"}
        except (urllib.error.URLError, OSError, ValueError) as e:
            err = str(getattr(e, "code", "") or type(e).__name__)
            base = ordered(cached[0]) if cached else choices(provider, [], "")
            return {"provider": provider, "entries": base, "source": "cache" if cached else "builtin", "error": err}
    return {"provider": provider, "entries": ordered(cached[0]) if cached else choices(provider, [], ""),
            "source": "cache" if cached else "builtin"}


# --- the requests ----------------------------------------------------------------------------------------------------

def facts(data: Path, env=None):
    env = os.environ if env is None else env
    from .codex_provider import find_codex_cli
    from . import local_ai
    claude = routing.find_claude_cli()
    codex = find_codex_cli()
    clis = {"code": claude, "code_signed_in": claude_signed_in() if claude else False,
            "codex": codex, "codex_signed_in": bool(codex_signed_in(codex))}
    models = local_ai.ollama_models(os.environ.get("LT_OLLAMA_URL", "http://127.0.0.1:11434"), 1.5) or []
    state_path = str(data / "state" / "ai-state.json")
    state = routing.RouteState(state_path).read()
    return clis, models, state, state_path


def plan(data: Path, env=None, clis=None, models=None, state=None, state_path=None) -> dict:
    env = os.environ if env is None else env
    if clis is None:
        clis, models, state, state_path = facts(data, env)
    s0 = read_settings(data)
    conn = connected(env, clis, models or [], state or {})
    s = adopt(s0, conn)
    if s != s0:
        write_settings(data, s)
    out = {"connected": [r for r in DEFAULT_ORDER if r in conn],
           "jobs": {j: job_env(s, j, models or [], caps(budgets(data))) for j in JOBS},
           "sidecar": sidecar_block(s, models or [], state_path or str(data / "state" / "ai-state.json"), clis.get("code")),
           "clis": {"code": clis.get("code") or "", "codex": clis.get("codex") or ""}}
    p = data / "state" / "ai-plan.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    return out


def accounts_usage(state_path: str) -> dict:
    try:
        d = json.loads(routing.accounts_path(state_path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def status(data: Path, env=None, clis=None, models=None, state=None, state_path=None, now=None) -> dict:
    env = os.environ if env is None else env
    if clis is None:
        clis, models, state, state_path = facts(data, env)
    p = plan(data, env, clis, models, state, state_path)
    s = read_settings(data)
    conn = set(p["connected"])
    usage = accounts_usage(state_path or str(data / "state" / "ai-state.json"))
    ways = []
    for r in DEFAULT_ORDER:
        st = (state or {}).get(r) or {}
        w = {"route": r, "name": NAMES[r], "connected": r in conn, "down": bool(st.get("down")),
             "reason": st.get("reason") if st.get("down") else None, "until": st.get("until"),
             "rejected": st.get("rejected") if st.get("down") else None, "checked": st.get("checked")}
        if r in KEY_ENV:
            w["kind"], w["has_key"] = "key", bool((env.get(KEY_ENV[r]) or "").strip())
        elif r in ("code", "codex"):
            w["kind"], w["installed"] = "account", bool(clis.get(r))
            w["signed_in"] = bool(clis.get(r + "_signed_in"))
            if usage.get(r):
                w["usage"] = usage[r]
        else:
            w["kind"], w["models"] = "local", list(models or [])
        ways.append(w)
    spend = spending(data, env)
    return {"ok": True, "settings": s, "ways": ways, "connected": p["connected"], "spending": spend,
            "health": health(s, conn, state or {}, now, spend)}


def ping(route: str, data: Path, run=None) -> dict:
    """Settings > Check now: routing's one-word request on that way, the state it leaves behind."""
    state_path = str(data / "state" / "ai-state.json")
    os.environ["LT_AI_STATE"] = state_path
    if run is not None:
        code = run(route)
    else:
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = routing.main(["ping", "--route", route])
    st = routing.RouteState(state_path).read().get(route) or {}
    return {"ok": True, "route": route, "answered": code == 0 and not st.get("down"), "down": bool(st.get("down")),
            "reason": st.get("reason") if st.get("down") else None}


def run(req: dict, data: Path, env=None) -> dict:
    env = os.environ if env is None else env
    op = req.get("op")
    if op == "plan":
        return {"ok": True, **plan(data, env)}
    if op == "status":
        return status(data, env)
    if op == "set":
        s = patched(read_settings(data), req.get("patch") or {})
        write_settings(data, s)
        return status(data, env)
    if op == "catalog":
        provider = req.get("provider")
        if provider not in BUILTIN:
            return {"ok": False, "error": "unknown provider"}
        key = (env.get({"claude": "CLAUDE_API", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}[provider]) or "").strip()
        s = read_settings(data)
        out = catalog(data, provider, key, bool(req.get("force")))
        if provider != "claude":
            for j in ("prep", "tips", "after"):
                sel = model_of(s, provider, j)
                if not any(e["id"] == sel for e in out["entries"]):
                    out["entries"].append(entry(sel))
        return {"ok": True, **out}
    if op == "alerts":
        return {"ok": True, "alerts": due_alerts(data, env)}
    if op == "ping":
        route = req.get("route")
        if route not in ROUTES:
            return {"ok": False, "error": "unknown route"}
        return ping(route, data)
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote AI settings for the Windows client: one JSON request on stdin")
    ap.add_argument("--data", required=True)
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        req = {}
    out = run(req if isinstance(req, dict) else {}, Path(a.data))
    sys.stdout.write(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
