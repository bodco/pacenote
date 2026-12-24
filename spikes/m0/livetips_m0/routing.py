"""AI routes (Pacenote 0.8.2): which way each job reaches Claude, and the automatic switch.

Available routes:
- "api": the Claude API key (Settings > AI), billed per token, the fastest.
- "code": the PM's Claude account through Claude Code (`claude -p`), from the plan's limits, no key.
- "local": Ollama on this Mac for preparation and after-call jobs.
- "openai": OpenAI API key, GPT-5.4 mini for tips and after-call jobs; no automatic provider switch.
- "gemini": Gemini API key (paid tier), a Gemini model per job. 0.9.3 (owner, 04.11): it is also the opt-in plan B
  (LT_GEMINI_FALLBACK=1): when the chosen way is out (no credit, plan limit, bad key) the job goes to Gemini.

Three jobs: "prep" (the app runs Claude Code itself; here only the route state is shared), "tips" (during the
call) and "after" (summary, follow-up email, call memory, rehearsal, the judge).

Auto-switch (on by default): when the chosen route is out (API: no credit or a bad key, or the app's own
monthly limit; Claude Code: the plan limit, signed out, not installed), the work goes to the other route. The
out route is checked again before the next job (during a call: in the background, every 2 minutes), and the
job goes back to it as soon as it answers. The app, the tips engine and the one-off jobs share the state in one
small file (state/ai-routes.json), so Settings > AI can show it.

0.10.0 (AI chain, owner 12.11; rules/ai.yaml > chain): with a chain from the app (LT_AI_CHAIN, sidecar ai.chain) every
job, whatever AI it chose, goes down one chain on an outage: the chosen AI, then the connected AIs in the PM's order,
the model on this Mac last (never for tips). The out AI is marked until its reset time when the error names
one (else checked again every 15 minutes) and every switch is a line in state/ai-switches.jsonl. Without a chain (an
older app) the rules above apply unchanged.
"""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Optional

from .filelock import is_program, kill_tree
from .providers import AnthropicProvider, Completion, Provider, gist_closed, user_text

ROUTES = ("api", "code", "local", "openai", "codex", "gemini")   # 0.8.5: "local" = a model on this Mac (rules/ai.yaml)
# PB-103 (GraphRAG G2 S3b, behind the flag evidence_store): "evidence" is the project memory's extraction job; its
# chain steps only to the model on this Mac, never to another cloud AI (rules/ai.yaml > chain, evidence)
# PB-162 T2: "ask" is a question a client app sends through /v1 (docs/specs/PB-162-ai-routes-v1.md 5.2); it follows prep
JOBS = ("prep", "tips", "after", "evidence", "ask")
# 0.10.0 (AI chain, owner 12.11): an AI out without a known reset time is checked again every 15 minutes
PROBE_EVERY_S = 900
# 0.10.0 (AI chain, owner 12.11): one fallback chain for every job (LiveTipsCore/AIChain.swift, rules/ai.yaml > chain):
# The job's AI goes first, then the connected AIs in the PM's order. The model on this Mac goes last
# for preparation and after-call jobs. Live tips use cloud AIs.
CHAIN_DEFAULT = ("code", "codex", "api", "openai", "gemini", "local")
PING_MODEL = {"codex": "codex/default", "openai": "gpt-6-luna", "gemini": "gemini-3.5-flash-lite", "api": "claude-haiku-5-5", "code": "haiku", "local": os.environ.get("LT_LOCAL_MODEL", "gemma4:26b")}


def other(route: str) -> str:
    return route if route in ("openai", "codex", "gemini") else "code" if route == "api" else "api"


# PB-162 T10 (6.4): the gate words of a spend refusal (the ask's spend book), answered as a refused attempt
SPEND_REFUSALS = ("monthly_cap_reached", "app_ceiling_reached")


def ledger_row(job: str, route: str, c) -> dict:
    """One spend-ledger line for completion `c` (PB-162 T10: the ask's spend book writes the same row)."""
    from .cost import cost_usd
    g = lambda k: int(getattr(c, k, 0) or 0)  # noqa: E731
    usd = cost_usd(c.model, g("input_tokens"), g("cache_write_5m"), g("cache_write_1h"), g("cache_read"), g("output_tokens")) \
        if route in ("api", "openai", "gemini") else (0.0 if route == "local" else getattr(c, "equiv_usd", None))
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": os.environ.get("LT_AI_STAGE") or job, "route": route,
           "model": c.model, "input": g("input_tokens"), "output": g("output_tokens"), "cache_read": g("cache_read"),
           "cache_write": g("cache_write_5m") + g("cache_write_1h"), "usd": round(usd, 6) if usd is not None else None,
           "error": bool(getattr(c, "error", None))}
    if os.environ.get("LT_CALL"):       # PB-127: the call's tag (a short hash, never its name), set by the app
        row["call"] = os.environ["LT_CALL"]
    return row


def spend_ledger(job: str, route: str, c, state_path) -> None:
    """0.8.5 (owner: what each stage costs through the API): one line per model request in
    <state>/spend-ledger.jsonl; the app adds the preparation (job "prep"). Never the prompt or the reply."""
    try:
        row = ledger_row(job, route, c)
        from .cost import append_ledger             # PB-341: tried again while the monthly rotation renames the file
        append_ledger(Path(state_path).with_name("spend-ledger.jsonl"), json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001  the ledger never breaks a request
        pass


def call_model_calls(state_path, call: str) -> dict:
    """PB-127 (owner 25.11): the after-call model requests of one call, from the spend ledger rows the app tagged with
    LT_CALL: {"calls": total, "by_stage": {stage: n}}. Every request counts, a failed one or a fallback retry too (each is
    a request). Live tips are not tagged, so this is the after-call count only."""
    by: dict = {}
    from .cost import iter_ledger_objects, shift_month      # PB-341: the archives of last month too (a call over the month)
    since = shift_month(time.strftime("%Y-%m"), -1)
    for row in iter_ledger_objects(Path(state_path).with_name("spend-ledger.jsonl"), since):
        if call and row.get("call") == call:
            by[row.get("job") or "?"] = by.get(row.get("job") or "?", 0) + 1
    return {"calls": sum(by.values()), "by_stage": by}


def default_state_path() -> str:
    if os.environ.get("LT_AI_STATE"):
        return os.environ["LT_AI_STATE"]
    if os.environ.get("LT_SUPPORT_DIR"):
        return str(Path(os.environ["LT_SUPPORT_DIR"]).expanduser() / "state" / "ai-routes.json")
    return os.path.expanduser(
        "~/Library/Application Support/LiveTips/state/ai-routes.json")


def find_claude_cli(hint: Optional[str] = None) -> Optional[str]:
    """The `claude` command line tool (Claude Code), where its installers put it."""
    home = os.path.expanduser("~")
    for p in [hint, os.environ.get("LT_CLAUDE_CLI", ""), home + "/.local/bin/claude", home + "/.claude/local/claude",
              "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]:
        if is_program(p):
            return p
    return shutil.which("claude")


def cc_model(model: str) -> str:
    """Claude Code takes the family alias (always the newest of the family)."""
    m = (model or "").lower()
    for fam in ("haiku", "sonnet", "opus"):
        if fam in m:
            return fam
    return model or "sonnet"


def chain_allowed(route: str, job: str) -> bool:
    """0.10.0 (AI chain): live tips never run on the model on this Mac (19-59 s). PB-103: the evidence job steps
    only to the model on this Mac (the chosen AI still goes first). PB-162: "ask" has the rules of "prep"."""
    if job == "ask":
        job = "prep"
    if job == "evidence":
        return route == "local"
    return not (job == "tips" and route == "local")


def chain_order(job: str, chosen: str, chain, connected, auto: bool = True) -> list:
    """The order a job tries its AIs (same as AIChain.order in Swift): the chosen one first, then the connected AIs
    of `chain` (the enabled routes in the PM's order), the model on this Mac last."""
    out = [chosen]
    if not auto:
        return out
    local = False
    seen = set(out)
    for r in chain or ():
        if r in seen or r not in ROUTES or r not in connected or not chain_allowed(r, job):
            continue
        seen.add(r)
        if r == "local":
            local = True
        else:
            out.append(r)
    if local:
        out.append("local")
    return out


def chain_from(value) -> Optional[list]:
    """LT_AI_CHAIN (a JSON list) or sidecar-config ai.chain; None when the app did not send one (older app)."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return [str(r) for r in value if str(r) in ROUTES] if isinstance(value, (list, tuple)) else None


_UNIT_S = {"d": 86400, "h": 3600, "m": 60}


def reset_time(text: Optional[str], now: Optional[float] = None) -> Optional[float]:
    """0.10.0 (AI chain): the reset time an error names (same rules as AIOut.resetTime in Swift): "try again at
    12:48 PM", "resets 9am", "resets at 15:30", "try again in 2 hours 5 minutes", "resets_at": 1793731185. The next
    such local clock time after now; None when there is none."""
    import re
    import datetime as _dt
    t = (text or "").lower()
    if not t:
        return None
    now = time.time() if now is None else now
    m = re.search(r'resets?_?at"?\s*[:=]\s*(\d{9,11})', t) or re.search(r"limit reached\|(\d{9,11})", t)
    if m:
        return float(m.group(1))
    m = re.search(r"(?:try again|resets?|available again)\s+in\s+((?:\d+\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m)\b[\s,]*(?:and\s+)?)+)", t)
    if m:
        secs = sum(int(n) * _UNIT_S[u[0]] for n, u in re.findall(r"(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m)\b", m.group(1)))
        if secs:
            return now + secs
    m = re.search(r"(?:try again at|resets? at|resets|reset|available again at)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", t)
    if not m or (m.group(2) is None and m.group(3) is None):
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3) or ""
    if ap.startswith("p") and h < 12:
        h += 12
    if ap.startswith("a") and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    base = _dt.datetime.fromtimestamp(now)
    d = base.replace(hour=h, minute=mi, second=0, microsecond=0)
    if d.timestamp() <= now:
        d = d + _dt.timedelta(days=1)
    return d.timestamp()


def account_usage_claude(ev: dict, now: Optional[float] = None) -> Optional[dict]:
    """0.10.0 (AI chain): a Claude Code stream-json rate_limit_event as {"at", "limited", "windows": [{"name",
    "used_percent", "resets_at"}]} (same as AIAccountUsage.fromClaude in Swift)."""
    if not isinstance(ev, dict) or ev.get("type") != "rate_limit_event":
        return None
    info = ev.get("rate_limit_info") or {}
    ws = []
    uw = info.get("unifiedWindows")
    if isinstance(uw, dict):
        for k in ("five_hour", "seven_day"):
            w = uw.get(k) or {}
            if isinstance(w, dict) and w.get("utilization") is not None:
                ws.append({"name": k, "used_percent": round(float(w["utilization"]) * 100, 1), "resets_at": w.get("resetsAt")})
    elif info.get("utilization") is not None:
        ws.append({"name": info.get("rateLimitType") or "five_hour", "used_percent": round(float(info["utilization"]) * 100, 1),
                   "resets_at": info.get("resetsAt")})
    if not ws:
        return None
    out = {"at": time.time() if now is None else now, "limited": info.get("status") == "rejected", "windows": ws}
    if out["limited"]:                     # 0.10.0 (status fix): the limit holds until the account's reset time
        resets = [w["resets_at"] for w in ws if w.get("resets_at")]
        until = info.get("resetsAt") or (max(resets) if resets else None)
        if until:
            out["until"] = until
    return out


def account_usage_codex(rl: dict, now: Optional[float] = None) -> Optional[dict]:
    """0.10.0 (AI chain): a Codex rate_limits object (primary / secondary: used_percent, window_minutes, resets_at)."""
    if not isinstance(rl, dict):
        return None
    ws = []
    for k in ("primary", "secondary"):
        w = rl.get(k)
        if isinstance(w, dict) and w.get("used_percent") is not None:
            mins = int(w.get("window_minutes") or 0)
            ws.append({"name": "five_hour" if mins == 300 else "seven_day" if mins == 10080 else "%dm" % mins,
                       "used_percent": float(w["used_percent"]), "resets_at": w.get("resets_at")})
    if not ws:
        return None
    out = {"at": time.time() if now is None else now, "limited": False, "windows": ws}
    reached = rl.get("rate_limit_reached_type")
    full = [w for w in ws if w["used_percent"] >= 100]
    if reached is None and not full:
        return out
    # 0.10.0 (status fix, same as AIAccountUsage.fromCodex): limit reached until the window at 100% resets, else the
    # one the account names (primary = 5 hours, secondary = the week), else the later reset
    r = str(reached or "").lower()
    named = [w for w in ws if (w["name"] == "five_hour" and "primary" in r) or (w["name"] == "seven_day" and "secondary" in r)]
    pick = [w["resets_at"] for w in (full or named or ws) if w.get("resets_at")]
    out["limited"] = True
    if pick:
        out["until"] = max(pick)
    return out


def accounts_path(state_path=None) -> Path:
    return Path(state_path or default_state_path()).with_name("ai-accounts.json")


def note_account_usage(route: str, usage: Optional[dict], state_path=None) -> None:
    """The latest usage an account reported, per account, in state/ai-accounts.json (read by the app's AI status).
    Numbers only: never a key, a token or any text of the request."""
    if not usage:
        return
    p = accounts_path(state_path)
    try:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            d = d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            d = {}
        d[route] = usage
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp{}".format(os.getpid()))
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001  a hint for the UI, never a reason to fail a request
        pass


def note_switch(job: str, from_route: str, to_route: str, reason: str, state_path=None) -> None:
    """0.10.0 (AI chain): never silent. One line per switch in state/ai-switches.jsonl; the app shows the recent ones
    (Home, the tips window) and notifies the PM about a job that switched outside a call."""
    try:
        p = Path(state_path or default_state_path()).with_name("ai-switches.jsonl")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "job": os.environ.get("LT_AI_STAGE") or job, "from": from_route,
                                "to": to_route, "reason": reason}) + "\n")
    except Exception:  # noqa: BLE001
        pass


# PB-132 fix round 3: the Claude account's plan limit, by the phrases of the Claude Code texts this repo records
# ("Claude AI usage limit reached|<time>", "You've hit your limit", "5-hour limit reached", "Your limit will reset")
# plus its weekly limit. Fix round 4: "session limit" and "out of usage" ("You've hit your session limit", "You're out
# of usage credits", "Your org is out of usage") are texts of the installed Claude Code CLI 2.1.331 (its binary). The same
# list is LiveTipsCore AICredit.planLimitWords (a pytest keeps the two equal).
PLAN_LIMIT_WORDS = ("usage limit", "hit your limit", "limit will reset", "5-hour limit", "weekly limit", "session limit",
                    "out of usage")

# PB-132 fix round 5: Codex's (ChatGPT account) own limit phrases; Claude's PLAN_LIMIT_WORDS never apply to it. The
# same list is LiveTipsCore AICredit.codexLimitWords (a pytest keeps the two equal).
CODEX_LIMIT_WORDS = ("usage limit", "hit your limit", "purchase more credits")

# Why a route is out, by the words of its error. (route or None for both, reason, words); first match wins.
OUT_REASONS = [
    ("codex", "auth", ("not logged in",)),
    ("codex", "limit", CODEX_LIMIT_WORDS),
    ("openai", "auth", ("http 401", "http 403")),
    # PB-132 fix round 8: no credit is a 429 of type insufficient_quota (openai_provider.api_error passes the type);
    # a plain 429 rate_limit_exceeded is not (developers.openai.com/api/docs/guides/error-codes)
    ("openai", "credit", ("insufficient_quota", "billing_hard_limit", "exceeded your current quota")),
    # 0.9.3: Gemini: 401 a bad key, 403 no permission, 402 prepay credit gone, 400 failed_precondition billing off.
    # A plain 429 (rate_limit_exceeded) is a passing error: not listed.
    ("gemini", "auth", ("http 401", "http 403")),
    # PB-132: the provider reads the error body into safe codes (gemini_provider.error_codes). No credit: HTTP 402 or
    # "credit-depleted" (Google's "Your prepayment credits are depleted"). Fix round 8: a quota that is used up is
    # its own reason, "quota" (shown as "quota reached"): a daily QuotaFailure ("daily-quota"), "limit: 0"
    # ("zero-quota", Gemini CLI 0.58.0's rule) or "exceeded your current quota" without a per-minute violation
    # ("quota-reached"). A per-minute RESOURCE_EXHAUSTED passes. Fix round 1: not the 0.9.3 word "quota_exceeded":
    # Google's own reason RESOURCE_QUOTA_EXCEEDED (a per-minute rate limit too) contains it.
    ("gemini", "credit", ("http 402", "failed_precondition", "credit-depleted")),
    ("gemini", "quota", ("daily-quota", "zero-quota", "quota-reached")),
    (None, "no_key", ("no api key",)),
    (None, "missing", ("noroute", "not installed")),
    # PB-132 fix round 6 (review, 65): not the bare words "billing" and "insufficient" ("insufficient permissions", a
    # "billing address"). Fix round 8: Anthropic's two verified signals, HTTP 400 "Your credit balance is too low to
    # access the Anthropic API." (Claude Code's "Credit balance is too low") and the error type "billing_error" (402,
    # platform.claude.com/docs/en/api/errors); a 400 without the phrase stays a request error.
    (None, "credit", ("credit balance is too low", "billing_error", "out of credits")),
    ("api", "auth", ("authentication", "x-api-key", "permissiondenied")),
    # PB-132 fix round 3: only the phrases of the plan's limit (PLAN_LIMIT_WORDS), not the bare word "limit": a rate
    # limit, a context, output, file size or max turns limit is a passing error, not the plan limit
    ("code", "limit", PLAN_LIMIT_WORDS),
    ("code", "auth", ("login", "logged in", "oauth", "authentication", "invalid api key")),
]


# PB-132 fix round 2: `ping --precheck` exits with this when the AI gave no answer (offline, a timeout, a rate limit):
# nothing was learned about its credit, so the app does not start the 30-minute wait (LiveTipsCore AICredit).
PRECHECK_NO_ANSWER = 3

# PB-132 fix round 5: the API key routes where the jobs pick the model (Settings > AI): `ping --precheck --job
# <job>=<model>` asks each job's own model, not PING_MODEL, so a quota per model (the recorded Gemini daily quota
# names its model: GenerateRequestsPerDayPerProjectPerModel) is seen before the call. The Claude API key and the
# accounts keep the small model (PING_MODEL) as before.
PRECHECK_JOB_MODEL_ROUTES = ("openai", "gemini")


def precheck_models(route: str, jobs: list) -> list:
    """The models of `jobs` ("tips=gemini-x", "after=" for the default) on an API key route, else []."""
    if route not in PRECHECK_JOB_MODEL_ROUTES:
        return []
    if route == "gemini":
        from .gemini_provider import job_model
    else:
        from .openai_provider import job_model
    out = []
    for j in jobs or []:
        job, _, chosen = str(j).partition("=")
        out.append(job_model(job.strip(), chosen.strip()))
    return out


def quota_error(route: str, err: Optional[str]) -> bool:
    """PB-132: a 429 on an OpenAI or Gemini key that is neither a known no-credit or quota error nor a known short rate
    limit (an unknown error): that one request goes to the next AI so the notes are made, and the key is not marked
    out, so no warning or state comes from it. Gemini: a 429 or RESOURCE_EXHAUSTED without a per-minute violation;
    OpenAI: a 429 without the code rate_limit_exceeded. A known rate limit never switches (rules/ai.yaml). Fix round 8:
    no Claude API case (a 400 without "credit balance is too low" is a request error)."""
    e = (err or "").lower()
    if route == "gemini":
        return ("http 429" in e or "resource_exhausted" in e) and "per-minute" not in e
    if route == "openai":
        return "http 429" in e and "rate_limit_exceeded" not in e
    return False


def out_reason(route: str, err: Optional[str]) -> Optional[str]:
    """Why a route is out (worth switching), or None for a passing error (timeout, overload: hedging helps)."""
    e = (err or "").lower()
    if route == "api" and "claude code" in e and "not installed" in e:
        return None         # 0.24.1 (F4): a missing Claude Code says nothing about the API key
    for only, reason, words in OUT_REASONS:
        if e and only in (None, route) and any(w in e for w in words):
            return reason
    return None


# PB-97 (owner 25.11): a rejected API key. A key route out for "auth" (401 or 403) carries "rejected": <status> (0 when
# the error names none); the mark stays through any other outage and goes only with mark_up. The app disables the
# route in every AI picker, never assigns it and shows an alert (LiveTipsCore AIKeyRejected, same rules).
KEY_ROUTES = ("api", "openai", "gemini")


def rejected_status(err: Optional[str]) -> Optional[int]:
    """401 or 403 named in an error text, else None."""
    import re
    m = re.search(r"(?<!\d)(401|403)(?!\d)", err or "")
    return int(m.group(1)) if m else None


def rejected_mark(route: str, reason: str, err: Optional[str], previous) -> Optional[int]:
    if route not in KEY_ROUTES:
        return None
    prev = previous if isinstance(previous, int) and not isinstance(previous, bool) else None
    if reason == "auth":
        s = rejected_status(err)
        return s if s is not None else (prev if prev is not None else 0)
    return prev


class RouteState:
    """The shared state file: {"api": {"down": bool, "reason", "since", "checked"}, "code": {...}}."""

    def __init__(self, path: Optional[str] = None):
        self.path = Path(path or default_state_path())
        self.lock = threading.Lock()

    def read(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001  missing or half-written: nothing is down
            return {}

    def _write(self, d: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp{}".format(os.getpid()))
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:  # noqa: BLE001  the state is a hint, never a reason to fail a job
            pass

    def is_down(self, route: str) -> bool:
        return bool((self.read().get(route) or {}).get("down"))

    def due(self, route: str, every_s: float) -> bool:
        """0.10.0 (AI chain): an AI out until a known reset time is due at that time; otherwise `every_s` after the
        last check."""
        cur = self.read().get(route) or {}
        if cur.get("down") and cur.get("until"):
            return time.time() >= float(cur["until"])
        checked = cur.get("checked")
        return checked is None or time.time() - float(checked) >= every_s

    def mark_down(self, route: str, reason: str, until: Optional[float] = None, error: Optional[str] = None) -> None:
        with self.lock:
            d = self.read()
            cur = d.get(route) or {}
            now = time.time()
            d[route] = {"down": True, "reason": reason, "since": cur.get("since") if cur.get("down") else now,
                        "checked": now}
            if until and until > now:
                d[route]["until"] = float(until)        # 0.10.0 (AI chain): out until the limit resets
            rej = rejected_mark(route, reason, error, cur.get("rejected"))
            if rej is not None:
                d[route]["rejected"] = rej              # PB-97: a rejected key, kept until mark_up
            self._write(d)

    def mark_up(self, route: str) -> None:
        with self.lock:
            d = self.read()
            if (d.get(route) or {}).get("down"):
                d[route] = {"down": False, "back_at": time.time()}
                self._write(d)

    def touch(self, route: str) -> None:
        with self.lock:
            d = self.read()
            cur = d.get(route) or {}
            cur["checked"] = time.time()
            d[route] = cur
            self._write(d)


HIDDEN_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_API", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_KEY",
              "GEMINI_API_KEY", "GOOGLE_API_KEY")


def cc_args(cli: str, alias: str, system_file: str) -> list:
    """`claude -p` with no tools, no settings, no MCP servers and no saved session, streaming its events."""
    return [cli, "-p", "--model", alias, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--system-prompt-file", system_file, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
            "--no-session-persistence"]


def cc_env(environ) -> dict:
    """The child's environment without any API key: Claude Code then uses the PM's own sign-in."""
    return {k: v for k, v in environ.items() if k not in HIDDEN_ENV}


def text_delta(ev: dict) -> Optional[str]:
    """The text a stream event adds to the answer, or None for any other event."""
    e = ev.get("event") or {} if ev.get("type") == "stream_event" else {}
    d = e.get("delta") or {} if e.get("type") == "content_block_delta" else {}
    return d.get("text", "") if d.get("type") == "text_delta" else None


def cc_stream_result(stdout: str):
    """0.10.0 (status fix): the output of `claude -p --output-format stream-json --verbose` (or the older single
    `--output-format json` object): (the final result event or {}, the account's rate_limit_event as usage or None).
    Every Claude Code run of the app (prep checker, the call's lookup) passes its account report through this."""
    result, usage = {}, None
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "rate_limit_event":
            usage = account_usage_claude(ev) or usage
        elif ev.get("type") == "result" or "result" in ev and "type" not in ev:
            result = ev
    if not result:
        try:
            whole = json.loads(stdout or "{}")
            result = whole if isinstance(whole, dict) else {}
        except ValueError:
            result = {}
    return result, usage


def cc_event(c: Completion, line: str, on_text=None) -> Optional[dict]:
    """Applies one stream-json line to the completion; returns the final "result" event when this is it."""
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    if ev.get("type") == "result":
        return ev
    if ev.get("type") == "rate_limit_event":           # 0.10.0 (AI chain): the account's own limit report
        c.account_usage = account_usage_claude(ev) or c.account_usage
        return None
    piece = text_delta(ev)
    if piece is None:
        return None
    if c.t_first_token is None:
        c.t_first_token = time.monotonic()
    c.text += piece
    if c.t_gist is None and gist_closed(c.text):
        c.t_gist = time.monotonic()
    if on_text:
        on_text(c.text)
    return None


def cc_finish(c: Completion, result: Optional[dict], returncode: int, stderr: str) -> Completion:
    """Usage and errors from the final event (or from the exit code when there was none)."""
    c.t_done = time.monotonic()
    if result:
        _cc_usage(c, result)
        c.error = _cc_result_error(result)
    elif returncode != 0 or not c.text:
        c.error = "ClaudeCode: exit {} {}".format(returncode, (stderr or "").strip()[-200:])
    return c


def _cc_usage(c: Completion, result: dict) -> None:
    u = result.get("usage") or {}
    c.input_tokens = u.get("input_tokens") or 0
    c.cache_read = u.get("cache_read_input_tokens") or 0
    c.output_tokens = u.get("output_tokens") or 0
    c.equiv_usd = result.get("total_cost_usd")
    if not c.text and isinstance(result.get("result"), str):
        c.text = result["result"]


def _cc_result_error(result: dict) -> Optional[str]:
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        return "ClaudeCode: " + str(result.get("result") or result.get("subtype"))[:200]
    return None


class ClaudeCodeProvider(Provider):
    """One completion through Claude Code (`claude -p`) on the PM's Claude account.

    No tools, no settings, no MCP servers, no saved session: a plain answer to one prompt. The system prompt
    goes through a file, the request through stdin. Slower than the API (a few seconds to start, no control of
    prompt caching or of the answer length), so it is the second choice for live tips. The model name says
    "claude-code/<alias>": no API price, so nothing goes into the API spending ledger.
    """
    name = "claude_code"

    def __init__(self, cli: str, timeout: float = 90.0):
        self.cli = cli
        self.timeout = timeout
        self.cwd = tempfile.mkdtemp(prefix="pacenote-cc-")     # an empty folder: no project files, no CLAUDE.md

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        alias = cc_model(model)
        c = Completion(model="claude-code/" + alias, t_start=time.monotonic())
        c.route = "code"
        fd, sp = tempfile.mkstemp(prefix="sys-", suffix=".txt", dir=self.cwd)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n\n".join(b["text"] for b in system) or "Answer briefly.")
            return self._run(c, cc_args(self.cli, alias, sp), user_text(user), on_text)
        except Exception as e:  # noqa: BLE001  a missing tool or a broken pipe is an error of this request
            c.t_done = time.monotonic()
            c.error = "ClaudeCode: {}: {}".format(type(e).__name__, str(e)[:200])
            return c
        finally:
            os.remove(sp)

    def _run(self, c: Completion, args: list, prompt: str, on_text) -> Completion:
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, cwd=self.cwd, env=cc_env(os.environ), encoding="utf-8")
        timer = threading.Timer(self.timeout, kill_tree, (p,))      # Windows: claude.cmd is a shim over the real CLI
        timer.start()
        try:
            p.stdin.write(prompt)
            p.stdin.close()
            result = None
            for line in p.stdout:
                result = cc_event(c, line, on_text) or result
            err = p.stderr.read()
            p.wait()
        finally:
            timer.cancel()
        return cc_finish(c, result, p.returncode, err)


class CallRecorder:
    """PB-162 T2 (spec 5.3, 5.5): one ask's provider calls, in order, as `attempts[]` entries {route, kind, result,
    reason, at, paid}. kind: "answer", "probe" or "quota_pass" (the call of the quota_error hop); result: "answered",
    "out" (an out_reason) or "error" (a passing error). Words of the engine only: never the error text, the question or
    the answer. One recorder per ask (a RoutedProvider built for that ask, background off)."""

    def __init__(self, on_call: Optional[Callable[[str, str], None]] = None):
        self.attempts: list = []
        # PB-162 T11 (5.6): told (route, kind) right before each leg.complete, after the gate and the reservation;
        # the ask record writes its `call` line there, so a crash leaves the last route and whether a paid call began
        self.on_call = on_call

    def before(self, route: str, kind: str) -> None:
        if self.on_call is not None:
            self.on_call(route, kind)

    def note(self, route: str, kind: str, c: Completion) -> None:
        reason = out_reason(route, c.error) if c.error else None
        self.attempts.append({"route": route, "kind": kind,
                              "result": "answered" if not c.error else "out" if reason else "error",
                              "reason": reason, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "paid": route in KEY_ROUTES})

    def refuse(self, route: str, kind: str, reason: str) -> None:
        """PB-162 T9 (6.3): the gate said no, no call was made."""
        self.attempts.append({"route": route, "kind": kind, "result": "refused", "reason": reason,
                              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "paid": route in KEY_ROUTES})


class RoutedProvider(Provider):
    """One job's provider: the chosen route, and with auto-switch the other route when the chosen one is out."""
    name = "routed"

    def __init__(self, job: str, preferred: str, legs: Dict[str, Optional[Provider]], auto: bool = True,
                 state: Optional[RouteState] = None, probe_every: float = PROBE_EVERY_S, background: bool = False,
                 api_blocked: Optional[Callable[[], bool]] = None, gemini_fallback: bool = False, caps=None,
                 chain: Optional[list] = None, recorder: Optional[CallRecorder] = None, gate=None):
        self.job = job
        # PB-162 T9 (spec 6.3): an ask's call gate (ask_gate.AskGate); None for the app's own jobs (nothing changes)
        self.gate = gate
        self.would_use: Optional[str] = None      # T9: the paid route the gate refused where the chain ended
        self._refused: set = set()
        self.recorder = recorder      # PB-162 T2: sees every leg.complete (_call); None for the app's own jobs
        # 0.10.0 (AI chain, owner 12.11): the enabled AIs in the PM's order (LT_AI_CHAIN, sidecar ai.chain). None: an
        # older app, the switching rules of 0.9.x below. With a chain every chosen AI may switch, on its own outage.
        self.chain = list(chain) if chain is not None else None
        self.chain_auto = bool(auto)
        self.caps = caps          # 0.9.6 (owner): cost.ProviderCaps, a monthly limit per provider; None = no limits
        self.preferred = "gemini" if preferred == "agy" else preferred if preferred in ROUTES else "api"
        self.legs = dict(legs)
        self.gemini_fb = gemini_fallback
        self.auto = auto and self.preferred not in ("openai", "codex", "gemini")
        self.state = state or RouteState()
        self.probe_every = probe_every
        self.background = background
        self.api_blocked = api_blocked
        self.last_route: Optional[str] = None
        self._probing = set()
        self._plock = threading.Lock()

    def wrap(self, route: str, fn: Callable[[Provider], Provider]) -> None:
        if self.legs.get(route) is not None:
            self.legs[route] = fn(self.legs[route])

    def describe(self, model: str) -> dict:
        """The chosen route and the model it runs for `model` (auto-switch may change the route on an outage:
        run.json keeps what each request really used next to this)."""
        r = self.preferred
        leg = self.legs.get(r)
        if r in ("openai", "gemini"):
            m = leg.describe(model)["model"] if leg is not None else None
        elif r == "code":
            m = cc_model(model)
        elif r == "local":
            m = os.environ.get("LT_LOCAL_MODEL", "gemma4:26b")
        elif r == "codex":
            m = "codex/default"
        else:
            m = model
        return {"route": r, "model": m, "available": leg is not None}

    def capped(self, route: str) -> bool:
        """0.9.6: the provider of this API way reached its monthly limit (Settings > AI > Spending limits).
        PB-162 T10: for an ask the spend book of its gate is the only cap authority (6.4), not this 30 s snapshot."""
        if self.gate is not None:
            return False
        return bool(self.caps is not None and self.caps.capped_route(route))

    def usable(self, route: str) -> bool:
        if self.legs.get(route) is None or self.capped(route):
            return False
        return not (route in ("api", "openai", "gemini") and self.api_blocked and self.api_blocked())

    def can_run_without_api(self) -> bool:
        """True when the app's own API limit does not stop this job (it goes, or may go, through Claude Code)."""
        if self.preferred == "codex":
            return self.legs.get(self.preferred) is not None
        if self.preferred in ("openai", "gemini") or self.legs.get("code") is None:
            return False
        return self.preferred == "code" or self.auto

    def order(self) -> list:
        """0.10.0 (AI chain): the AIs this job tries, in order (the chosen one first)."""
        full = self.full_order()
        return [r for r in full if self._refusal(r, "answer") is None] if self.gate is not None else full

    def full_order(self) -> list:
        """The order before the call gate (the order the app's own job would use)."""
        connected = {r for r, leg in self.legs.items() if leg is not None}
        return chain_order("tips" if self.background else self.job, self.preferred, self.chain or (), connected,
                           self.chain_auto)

    def _refusal(self, route: str, kind: str) -> Optional[str]:
        return None if self.gate is None else self.gate.reason(route, kind, self.preferred)

    def _note_refused(self, upto: Optional[str]) -> None:
        """PB-162 T9: one `refused` entry per route, once per ask, for each refused route the walk passes: every one
        before `upto` in the order (all of them when None) that the app's own job would have taken (_try_now)."""
        for r in self.full_order():
            if r == upto:
                return
            why = self._refusal(r, "answer")
            if why and r not in self._refused and self._try_now(r):
                self._refused.add(r)
                if self.recorder is not None:
                    self.recorder.refuse(r, "answer", why)

    def _try_now(self, route: str) -> bool:
        """An AI of the chain worth a request now: usable, and not out (or out with its check due)."""
        return self.usable(route) and (not self.state.is_down(route) or self.state.due(route, self.probe_every))

    def _pick_chain(self) -> str:
        order = self.order()
        p = order[0]
        if self.gate is not None and p != self.preferred:
            # T9: the chosen route is refused; the first allowed route is not probed (the app would never probe it)
            return next((r for r in order if self._ready(r)), next((r for r in order if self._try_now(r)), p))
        if self._ready(p) or self._recheck(p):
            return p
        for r in order[1:]:
            if self._ready(r):
                return r
        for r in order[1:]:
            if self._try_now(r):
                return r
        return p if self.usable(p) else next((r for r in order if self.usable(r)), p)

    def _complete_chain(self, kw) -> Completion:
        """0.10.0 (AI chain): the job's AI, and on an outage (a limit, no credit, a bad key, signed out; never a plain
        rate limit or a timeout) the next AI of the chain, until one answers. The out AI is marked until its reset
        time when the error names one (else checked again in 15 minutes); every switch is written down."""
        self.would_use = None               # T9: a reused provider never returns a stale 409
        self._refused = set()
        order = self.order()
        tried = []
        if not order:                      # T9: the gate refused every route of the order: no call at all
            return self._gate_end(tried, kw)
        r = self._pick_chain()
        if self.gate is not None and not self._try_now(r) and any(
                x in KEY_ROUTES and self._refusal(x, "answer") and self._try_now(x) for x in self.full_order()):
            # T9 (6.3, paths (a) and (d)): no allowed route is worth a request, and the app's own job would send this
            # one to a refused paid route: the ask makes no call (not even a last-resort call to an out route)
            return self._gate_end(tried, kw)
        kind = "answer"
        while True:
            self._note_refused(r)
            c = self._run(r, kind, **kw)
            tried.append(r)
            if getattr(c, "refused", None):
                # T10 (6.4): the spend book refused the reservation; no call was made and the route is not marked
                nxt = next((x for x in order if x not in tried and self._try_now(x)), None)
                if nxt is None:
                    return self._gate_end(tried, kw, c)
                r, kind = nxt, "answer"
                continue
            reason = out_reason(r, c.error)
            if not reason:
                if not c.error:
                    self.state.mark_up(r)
                    if r != self.preferred:
                        c.switched_from = self.preferred
                    return c
                # PB-132 fix round 7 (root cause of the repeated docs blocker): a Gemini quota error whose words match
                # none of the rules (Google's real prepaid wording may differ from the sample) and is not a known
                # per-minute limit (quota_error) failed this request after the provider's own retries, so no notes.
                # The next AI of the chain gets this one request; the AI is not marked out and no switch is written.
                # Not after a partial answer: the text already shown would repeat.
                nxt = next((x for x in order if x not in tried and self._try_now(x)), None) \
                    if quota_error(r, c.error) and not c.text else None
                if nxt is None:
                    return self._gate_end(tried, kw, c) if quota_error(r, c.error) and not c.text else c
                r, kind = nxt, "quota_pass"
                continue
            self.state.mark_down(r, reason, c.reset_at or reset_time(c.error), error=c.error)
            nxt = next((x for x in order if x not in tried and self._try_now(x)), None)
            if nxt is None:
                return self._gate_end(tried, kw, c)
            note_switch(self.job, r, nxt, reason, self.state.path)
            r, kind = nxt, "answer"

    def _gate_end(self, tried: list, kw, c: Optional[Completion] = None) -> Completion:
        """T9: the allowed order is used up. With a gate, the refused routes the walk would still take are noted and
        `would_use` is the first paid one (a plan route never is, 6.3): the ask answers paid_fallback_not_allowed."""
        if self.gate is None:
            return c
        self._note_refused(None)
        # T10: a key route refused for its cap or the app ceiling is a 429 problem of its own (run()), not a would_use
        self.would_use = next((x for x in self.full_order() if x not in tried and x in KEY_ROUTES
                               and self._refusal(x, "answer") == "paid_fallback_not_allowed" and self._try_now(x)), None)
        if c is None:
            c = Completion(model=kw.get("model", ""), t_start=time.monotonic(), t_done=time.monotonic(),
                           error="Refused: no route the ask may use")
            c.route = None
        return c

    def pick(self) -> str:
        """The chosen route while it answers; with auto-switch the other one while it is out."""
        if self.chain is not None:
            return self._pick_chain()
        p, o = self.preferred, other(self.preferred)
        if self.gemini_fallback():
            # 0.9.3 (owner): plan B. The chosen way while it answers (an out way is checked again as before), then the
            # other Claude way when auto-switch is on, then Gemini while it answers.
            if self._ready(p) or self._recheck(p):
                return p
            if self.auto and o != p and self._ready(o):
                return o
            for b in self._plan_b():
                if self._ready(b):
                    return b
            return p if self.usable(p) else o
        if not self.auto or self._ready(p) or self._recheck(p):
            return p
        if self._ready(o):
            return o
        return p if self.usable(p) else o

    def _ready(self, route: str) -> bool:
        return self.usable(route) and not self.state.is_down(route)

    def _recheck(self, route: str) -> bool:
        """An out route due for a check: in the background during a call (this request goes the other way),
        before the job otherwise (it goes back right away when it answers)."""
        if not (self.usable(route) and self.state.due(route, self.probe_every)):
            return False
        if self.background:
            self._probe_async(route)
            return False
        return self.probe(route)

    def probe(self, route: str, precheck: bool = False, models: Optional[list] = None) -> bool:
        """A one-word request on the route: it answers, so the job may go back to it.
        PB-132 `precheck` (the app's check at launch, before a preparation and before a call): only an outage with a
        reason (no credit or quota, a limit, a bad key) is written; a passing error (offline, a timeout, a rate limit)
        leaves the state as it was, so a launch without the internet does not move the jobs.
        Fix round 5: `models` (precheck, an API key route only, PRECHECK_JOB_MODEL_ROUTES): the models the jobs use on
        this route, each asked once; the first failure stops the check, so a pass on a small model never clears a daily
        quota of the notes model (Gemini's quotas are per model)."""
        why = self._refusal(route, "probe")
        if why:                             # T9: a refused probe is no call, no touch, no mark
            if self.recorder is not None:
                self.recorder.refuse(route, "probe", why)
            return False
        leg = self.legs.get(route)
        if leg is None:
            if not precheck:
                self.state.mark_down(route, "no_key" if route in ("api", "openai") else "missing")
            return False
        self.state.touch(route)
        use = [m for m in (models or []) if m] if precheck and route in PRECHECK_JOB_MODEL_ROUTES else []
        for model in list(dict.fromkeys(use)) or [PING_MODEL[route]]:
            # PB-132 fix round 6 (review, 45): a precheck on an OpenAI or Gemini key is one billed request
            # (single_request: no second, longer ask; the Claude API key passes extra to its SDK, so not there)
            one = precheck and route in PRECHECK_JOB_MODEL_ROUTES
            c = self._call(route, "probe", leg, model=model, system=[{"text": "Reply with OK."}], user="OK?",
                           max_tokens=5, cache_ttl=None, extra={"single_request": True} if one else None)
            if getattr(c, "refused", None):     # T10: the spend book said no; no call, no mark
                return False
            note_account_usage(route, c.account_usage, self.state.path)
            # and an answer cut by the output limit (a reasoning model thinking past its 16 tokens) is an answer: the
            # key has credit
            if c.error and not (precheck and c.incomplete == "max_output_tokens"):
                why = out_reason(route, c.error)
                cur = self.state.read().get(route) or {}
                if not why and (precheck or (cur.get("down") and cur.get("reason") in ("credit", "quota", "limit"))):
                    # PB-132: a timeout on a recheck keeps "no credit or quota", the truth until it passes. Fix round 2:
                    # a precheck that got no answer says so (`ping --precheck` exits 3), so the app checks again next time
                    self.unsure = precheck
                    return False
                self.state.mark_down(route, why or "error", c.reset_at or reset_time(c.error), error=c.error)
                return False
        self.state.mark_up(route)
        return True

    def _probe_async(self, route: str) -> None:
        with self._plock:
            if route in self._probing:
                return
            self._probing.add(route)

        def run():
            try:
                self.probe(route)
            finally:
                with self._plock:
                    self._probing.discard(route)
        threading.Thread(target=run, daemon=True).start()

    def _call(self, route: str, kind: str, leg: Provider, **kw) -> Completion:
        """PB-162 T2: the one place a leg is called (an answer, a probe, the quota_error pass), so a per-request
        recorder sees every provider call; the call gate of an ask (spec 6.3, T9) goes here too."""
        why = self._refusal(route, kind)
        if why == "executor_busy":
            # PB-162 T15 (4.4): a call, a preparation or a Meeting Sheet build began after order() was taken; the
            # local model is theirs now. A refusal like the spend one: no call, no mark, the walk goes on.
            self._refused.add(route)
            if self.recorder is not None:
                self.recorder.refuse(route, kind, why)
            c = Completion(model=kw.get("model", ""), t_start=time.monotonic(), t_done=time.monotonic(),
                           error="Refused: " + why)
            c.refused = why
            return c
        if why and why not in SPEND_REFUSALS:   # T9 backstop: never reached through order(), probe() or _run
            raise RuntimeError("call gate: refused call reached _call")
        hold, book = None, None
        if self.gate is not None and route in KEY_ROUTES:
            # PB-162 T10 (6.4): reserve the worst case in the spend book before a paid call of an ask. The OpenAI
            # and Gemini legs make one billed request (single_request), so the worst case holds. The book can fill
            # up between order() and here (another ask, an app job's row): that is a refusal, not an error.
            if route in ("openai", "gemini"):
                kw = dict(kw, extra=dict(kw.get("extra") or {}, single_request=True))
            book = getattr(self.gate, "spend", None)
            model = leg.describe(kw.get("model"))["model"] if route in ("openai", "gemini") else kw.get("model")
            if not why:
                hold, why = book.reserve(route, kind, model, kw.get("system"), kw.get("user"), kw.get("max_tokens")) \
                    if book is not None else (None, "app_ceiling_reached")
            if why:
                self._refused.add(route)
                if self.recorder is not None:
                    self.recorder.refuse(route, kind, why)
                c = Completion(model=kw.get("model", ""), t_start=time.monotonic(), t_done=time.monotonic(),
                               error="Refused: " + why)
                c.refused = why
                return c
        if self.recorder is not None:
            self.recorder.before(route, kind)   # T11: a failed record write raises here, before any call
        c = leg.complete(**kw)              # a raising leg keeps its reservation: it counts at its worst case
        if hold is not None:
            book.settle(hold, route, c)
            c.booked = True
            if self.caps is not None:
                self.caps.invalidate()
        if self.recorder is not None:
            self.recorder.note(route, kind, c)
        return c

    def _run(self, route, kind: str = "answer", **kw) -> Completion:
        leg = self.legs.get(route)
        if leg is not None and self.capped(route):          # 0.9.6: never past a provider's monthly limit
            from .cost import ROUTE_PROVIDER
            c = Completion(model=kw.get("model", ""), t_start=time.monotonic(), t_done=time.monotonic(),
                           error="Limit: the monthly limit for {} is reached (Settings > AI)".format(
                               {"claude": "Claude", "openai": "OpenAI", "gemini": "Gemini"}[ROUTE_PROVIDER[route]]))
            c.route = route
            self.last_route = route
            return c
        if leg is None:
            missing = {"api": "no API key", "openai": "no API key", "gemini": "no API key",
                       "codex": "Codex CLI is not installed"}
            c = Completion(model=kw.get("model", ""), t_start=time.monotonic(), t_done=time.monotonic(),
                           error="NoRoute: " + missing.get(route, "Claude Code is not installed"))
        else:
            if route != "api":
                kw = dict(kw, extra=None)
            if route == "local":
                kw = dict(kw, model=os.environ.get("LT_LOCAL_MODEL", "gemma4:26b"))   # the Claude model name means nothing here
            c = self._call(route, kind, leg, **kw)
        c.route = route
        self.last_route = route
        if getattr(c, "refused", None):     # T10: the spend book refused; no call, no ledger row
            return c
        if leg is not None:
            if not getattr(c, "booked", False):     # T10: the spend book already wrote this call's row
                spend_ledger(self.job, route, c, self.state.path)
            note_account_usage(route, getattr(c, "account_usage", None), self.state.path)   # 0.10.0 (AI chain)
        return c

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        kw = dict(model=model, system=system, user=user, max_tokens=max_tokens, cache_ttl=cache_ttl,
                  on_text=on_text, extra=extra)
        if self.chain is not None or self.gate is not None:     # T9: an ask never takes the 0.9.x switch rules
            return self._complete_chain(kw)
        r = self.pick()
        c = self._run(r, **kw)
        if r in self._plan_b() and not c.error:
            c.switched_from = self.preferred            # plan B: the chosen way was out, Gemini answered
        reason = out_reason(r, c.error)
        if not reason:
            if not c.error:
                self.state.mark_up(r)
            return c
        self.state.mark_down(r, reason, error=c.error)
        o = other(r)
        if self.auto and self.usable(o) and not self.state.is_down(o):
            c2 = self._run(o, **kw)
            r2 = out_reason(o, c2.error)
            if r2:
                self.state.mark_down(o, r2, error=c2.error)
            if not c2.error:
                c2.switched_from = r
                return c2
        # 0.8.5 (owner, rules/ai.yaml > fallback): neither Claude way answers, so the model on this Mac takes the job
        # (the preparation and after-the-call jobs only; never the tips during a call)
        return self._fallback(r, c, kw)

    def _fallback(self, route, completion, kw):
        for b in self._plan_b():
            if b == route or not self.usable(b) or self.state.is_down(b):
                continue
            g = self._run(b, **kw)
            why = out_reason(b, g.error)
            if why:
                self.state.mark_down(b, why, error=g.error)
            if not g.error:
                g.switched_from = route
                return g
        if self.local_fallback() and route != "local" and self.preferred not in ("local", "openai", "codex", "gemini"):
            local = self._run("local", **kw)
            if not local.error:
                local.switched_from = route
                return local
        return completion

    def gemini_fallback(self) -> bool:
        """0.9.3 (owner, opt-in in Settings > AI): Gemini takes the job when the chosen way is out. Off by default:
        the text of the call goes to one more company only when the PM turned this on."""
        return bool(self._plan_b())

    def _plan_b(self) -> list:
        """Use the Gemini API key as the legacy opt-in fallback for other providers."""
        if not self.gemini_fb or self.preferred == "gemini":
            return []
        return ["gemini"] if self.legs.get("gemini") is not None else []

    def local_fallback(self) -> bool:
        return os.environ.get("LT_LOCAL_FALLBACK") == "1" and self.legs.get("local") is not None and not self.background


CODE_TIMEOUT = {True: 60.0, False: 300.0}    # during the call / any other job


def make_legs(key: str, workspace: str, cli: Optional[str], api_timeout: float, code_timeout: float,
              openai_model: Optional[str] = None, gemini_model: Optional[str] = None) -> dict:
    """Claude, OpenAI and local providers; a missing key or CLI leaves that route unavailable."""
    from .providers import OllamaProvider
    from .codex_provider import CodexProvider, find_codex_cli
    from .openai_provider import OpenAIProvider, MODEL as OPENAI_DEFAULT
    from .gemini_provider import GeminiProvider, MODEL as GEMINI_DEFAULT
    openai_key = os.environ.get("OPENAI_API_KEY", "")
    gemini_key = os.environ.get("GEMINI_API_KEY", "")
    codex = find_codex_cli()
    return {"codex": CodexProvider(codex, timeout=code_timeout) if codex else None,
            "openai": OpenAIProvider(openai_key, timeout=api_timeout, model=openai_model or OPENAI_DEFAULT) if openai_key else None,
            "gemini": GeminiProvider(gemini_key, timeout=api_timeout, model=gemini_model or GEMINI_DEFAULT) if gemini_key else None,
            "api": AnthropicProvider(key, timeout=api_timeout, workspace_id=workspace) if key else None,
            "code": ClaudeCodeProvider(cli, timeout=code_timeout) if cli else None,
            # 0.8.5 (rules/ai.yaml > routes.local): a model on this Mac, only when the PM chose it for the job
            "local": OllamaProvider(os.environ.get("LT_OLLAMA_URL", "http://127.0.0.1:11434"))}


def _secret(loader: Callable[[str], str], name: str) -> str:
    try:
        return loader(name) if name else ""
    except KeyError:
        return ""


def provider_from_env(job: Optional[str] = None, timeout: float = 120.0, background: bool = False) -> Provider:
    """`background=True`: the job follows the live tips rules (the same chain and exclusions, PB-30).
    For a one-off job started by the app: LT_AI_ROUTE (api | code), LT_AI_AUTO (1 | 0), LT_AI_STATE,
    LT_CLAUDE_CLI; the key in CLAUDE_API. Without LT_AI_ROUTE: the API key only, as before 0.8.2."""
    env = os.environ
    route = env.get("LT_AI_ROUTE", "")
    cli = find_claude_cli() if route else None
    from .openai_provider import job_model
    from .gemini_provider import job_model as gemini_job_model
    j = job or env.get("LT_AI_JOB", "after")
    legs = make_legs(env.get("CLAUDE_API", ""), env.get("CLAUDE_WORKSPACE", ""), cli, timeout, max(timeout, 300.0),
                     openai_model=job_model(j, env.get("LT_OPENAI_MODEL")),
                     gemini_model=gemini_job_model(j, env.get("LT_GEMINI_MODEL")))
    from .cost import ProviderCaps
    return RoutedProvider(j, route, legs, caps=ProviderCaps.from_cfg({}),
                          auto=bool(route) and env.get("LT_AI_AUTO", "1") == "1", state=RouteState(),
                          background=background,
                          gemini_fallback=bool(route) and env.get("LT_GEMINI_FALLBACK") == "1",
                          chain=chain_from(env.get("LT_AI_CHAIN")) if route else None)


def provider_from_cfg(cfg: dict, secret_loader: Callable[[str], str], job: Optional[str] = None,
                      env_route: bool = True) -> Provider:
    """For the tips engine and the judge: cfg["ai"] = {"routes": {job: route}, "auto": bool, "state": path,
    "claude_cli": path}, written by the app into sidecar-config.json. LT_AI_ROUTE wins (a one-off run)."""
    ai = cfg.get("ai") or {}
    job = job or ai.get("job", "tips")
    # env_route=False (2026-11-06): the tips engine builds the preparation's provider; LT_AI_ROUTE names the tips way
    route = (os.environ.get("LT_AI_ROUTE") if env_route else None) or (ai.get("routes") or {}).get(job)
    key = _secret(secret_loader, cfg.get("api_key_env", "CLAUDE_API"))
    ws = cfg.get("workspace_id") or _secret(secret_loader, cfg.get("workspace_id_env", ""))
    from .openai_provider import job_model
    from .gemini_provider import job_model as gemini_job_model
    legs = make_legs(key, ws, find_claude_cli(ai.get("claude_cli") or cfg.get("claude_cli")), 30.0, CODE_TIMEOUT[job == "tips"],
                     openai_model=job_model(job, (ai.get("openai_models") or {}).get(job)),
                     gemini_model=gemini_job_model(job, (ai.get("gemini_models") or {}).get(job)))
    from .cost import ProviderCaps
    return RoutedProvider(job, route, legs, auto=bool(ai.get("auto", True)), state=RouteState(ai.get("state")),
                          background=(job == "tips"), caps=ProviderCaps.from_cfg(cfg),
                          gemini_fallback=bool(ai.get("gemini_fallback", False)) or os.environ.get("LT_GEMINI_FALLBACK") == "1",
                          chain=chain_from(ai.get("chain")) if "chain" in ai else chain_from(os.environ.get("LT_AI_CHAIN")))


def main(argv=None) -> int:
    """`ping --route api|code`: a one-word request on that way, its state updated (Settings > AI > Check now).
    `status`: the shared state."""
    ap = argparse.ArgumentParser(description="Pacenote AI routes: check a way to Claude, show the shared state")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ping = sub.add_parser("ping")
    ping.add_argument("--route", choices=ROUTES, required=True)
    ping.add_argument("--precheck", action="store_true", help="PB-132: write only an outage with a reason (no credit, a bad key)")
    ping.add_argument("--job", action="append", default=[], help="PB-132 fix round 5, with --precheck: job=model, "
                      "the model a job uses on an OpenAI or Gemini key (empty model: the job default); each is asked")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    st = RouteState()
    if a.cmd == "ping":
        legs = make_legs(os.environ.get("CLAUDE_API", ""), os.environ.get("CLAUDE_WORKSPACE", ""), find_claude_cli(), 30.0, 60.0)
        rp = RoutedProvider("ping", a.route, legs, auto=False, state=st)
        rp.probe(a.route, precheck=a.precheck, models=precheck_models(a.route, a.job) if a.precheck else None)
        if getattr(rp, "unsure", False):
            print(json.dumps(st.read()))
            return PRECHECK_NO_ANSWER
    print(json.dumps(st.read()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
