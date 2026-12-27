"""PB-192: a failed preparation names the real missing piece (parity row D3), re-homed from the Mac's Swift
LiveTipsCore/PrepFailure.swift and the narrow AICredit.outReason it leans on, so every client says the same thing.

  setup(route, has_key, cli_installed, signed_in)  the cause before a run, or None when the route can run
  runtime(route, text)                             the cause of a failed run from its error and log text
  key(cause)                                       the i18n key of the line the client shows

signed_in None means "not known" and counts as fine, as on the Mac. The text never goes to a ledger, only the cause.
"""
from __future__ import annotations

CAUSES = ("no_key", "bad_key", "no_openai_key", "no_gemini_key", "no_claude_code", "no_codex", "not_signed_in",
          "quota", "network", "other")

KEYS = {
    "no_key": "prep.err.noKey", "bad_key": "prep.err.badKey", "no_openai_key": "prep.err.noOpenAIKey",
    "no_gemini_key": "prep.err.noGeminiKey", "no_claude_code": "prep.err.noClaude", "no_codex": "ai.codex.missing",
    "not_signed_in": "prep.err.notSigned", "quota": "prep.err.quota", "network": "prep.err.network",
    "other": "prep.err.other",
}

KEY_ROUTES = ("api", "openai", "gemini")
QUOTA = ("usage limit", "rate limit", "rate_limit", "http 429")
AUTH = ("authenticate", "oauth", "/login", "invalid api key", "x-api-key", "authentication_error", "http 401", "http 403")
NETWORK = ("timed out", "internet connection appears to be offline", "could not connect to the server",
           "network connection was lost", "econnreset", "enotfound")
CREDIT_ANY = ("credit balance is too low", "billing_error", "out of credits")
CLI_AUTH = ("/login", "not logged in", "oauth", "authenticate")
CODEX_LIMIT = ("usage limit", "hit your limit", "purchase more credits")
CODE_LIMIT = ("usage limit", "hit your limit", "limit will reset", "5-hour limit", "weekly limit", "session limit",
              "out of usage")


def _any(e: str, words) -> bool:
    return any(w in e for w in words)


def out_reason(route: str, text: str):
    """AICredit.outReason: why a route is out ("credit", "quota", "limit", "auth") or None."""
    e = (text or "").lower()
    if _any(e, CREDIT_ANY):
        return "credit"
    if route == "gemini":
        if _any(e, ("http 401", "http 403")):
            return "auth"
        if _any(e, ("http 402", "failed_precondition", "credit-depleted")):
            return "credit"
        if _any(e, ("daily-quota", "zero-quota", "quota-reached")):
            return "quota"
        return None
    if route == "openai":
        if _any(e, ("http 401", "http 403")):
            return "auth"
        return "credit" if "insufficient_quota" in e else None
    if route == "api":
        return "auth" if _any(e, ("invalid api key", "x-api-key", "authentication_error")) else None
    limit = CODEX_LIMIT if route == "codex" else CODE_LIMIT
    if _any(e, limit):
        return "limit"
    return "auth" if _any(e, CLI_AUTH) else None


def setup(route: str, has_key: bool, cli_installed: bool, signed_in=None):
    if route == "api":
        return None if has_key else "no_key"
    if route == "openai":
        return None if has_key else "no_openai_key"
    if route == "gemini":
        return None if has_key else "no_gemini_key"
    if route == "codex":
        return None if cli_installed else "no_codex"
    if route == "local":
        return None
    if not cli_installed:
        return "no_claude_code"
    return "not_signed_in" if signed_in is False else None


def runtime(route: str, text: str) -> str:
    e = (text or "").lower()
    r = out_reason(route, text)
    if r is not None and r != "auth":
        return "quota"
    if _any(e, QUOTA):
        return "quota"
    if _any(e, AUTH):
        return "bad_key" if route in KEY_ROUTES else "not_signed_in"
    if _any(e, NETWORK):
        return "network"
    return "other"


def key(cause) -> str:
    return KEYS.get(cause or "other", KEYS["other"])


# PB-430: a failed AI request that means no AI is signed in. The words of a signed-out account (Codex's "not logged in
# with ChatGPT", Claude Code's "Please run /login") and the engine's own "no AI way" mean it on any route (a switch may
# have ended on an account); an account route's other sign-in words (out_reason "auth") too. A rejected API key, a
# limit, no credit, a used-up quota, a timeout or a server error is a real failure with its own sentence: never this.
# The same rule is LiveTipsCore NoAIGate.matches; both run on tests/fixtures/no_ai_cases_pb430.json.
NO_AI_CODE = "no_ai"
ACCOUNT_ROUTES = ("code", "codex")
NO_AI_WORDS = ("not logged in", "/login", "no ai way", "noroute")


def no_ai(text, route: str = "") -> bool:
    """True when the error text of a failed request says no AI is signed in (see NO_AI_WORDS)."""
    e = (text or "").lower()
    if not e:
        return False
    account = route in ACCOUNT_ROUTES
    reason = out_reason(route if account else "codex", text)
    if reason not in (None, "auth"):
        return False
    return _any(e, NO_AI_WORDS) or (account and reason == "auth")
