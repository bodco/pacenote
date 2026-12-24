"""PB-162 T8 (docs/specs/PB-162-ai-routes-v1.md 5.4, 5.6, 8.3, 11.2): the named parameters of /v1 asks and
`apps_plan_accounts`, read from rules/apps.yaml.

  load(rules_dir=None) -> dict                       {"limits": {...}, "apps_plan_accounts": {route: {...}}}; strict:
                                                     a missing file, block, key or a wrong type raises AppsRulesInvalid
  plan_account_offered(rules, route, switches, platform) -> bool
                                                     11.2, defined once: release value AND the person's switch, on
                                                     the person's own Mac only; never for any route but code and codex
  input_chars(messages) -> int                       characters (code points) over the content of all messages
  check_input(messages, rules) -> dict | None        the 6.2 problem input_too_large over max_input_chars, else None

No defaults in code on purpose: a copy of the values here would hide a missing one, and an unreadable file would turn
a plan route on that a release turned off."""
import copy
from pathlib import Path
from typing import Optional

RULES_DIR = Path(__file__).resolve().parents[3] / "rules"
FILE = "apps.yaml"
LIMIT_KEYS = ("rate_per_minute", "rate_per_day", "concurrency_per_route", "queue", "max_input_chars",
              "default_output_tokens", "ask_dedup_window_s", "ask_result_hold_s", "ask_clock_skew_s",
              "relay_queued_s", "relay_unread_s", "busy_retry_after_s")
PLAN_ROUTES = ("code", "codex")          # 11.2: no gemini plan route
PLAN_FIELDS = ("release", "person_default")
PLAN_PLATFORM = "macos"                  # 11.2 and section 9: the person's own Mac only


class AppsRulesInvalid(ValueError):
    """rules/apps.yaml is missing, or a value in it is missing or malformed; the message names the key."""


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise AppsRulesInvalid(what)


def _exact_keys(d, keys, what: str) -> None:
    _need(isinstance(d, dict), what)
    for k in keys:
        _need(k in d, f"{what}.{k} missing")
    extra = sorted(set(d) - set(keys), key=str)
    _need(not extra, f"{what}: unknown key " + ",".join(map(str, extra)))


def load(rules_dir: Optional[Path] = None) -> dict:
    import yaml
    p = Path(rules_dir or RULES_DIR) / FILE
    try:
        doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise AppsRulesInvalid(f"{FILE} unreadable: {type(e).__name__}") from None
    _need(isinstance(doc, dict), FILE)
    _need(doc.get("schema_version") == 1, "schema_version")
    for block in ("limits", "apps_plan_accounts"):
        _need(block in doc, f"{block} missing")
    lim = doc["limits"]
    _exact_keys(lim, LIMIT_KEYS, "limits")
    for k in LIMIT_KEYS:
        v = lim[k]
        _need(type(v) is int and v > 0, f"limits.{k} must be a positive integer")
    plans = doc["apps_plan_accounts"]
    _exact_keys(plans, PLAN_ROUTES, "apps_plan_accounts")
    for route in PLAN_ROUTES:
        _exact_keys(plans[route], PLAN_FIELDS, f"apps_plan_accounts.{route}")
        for f in PLAN_FIELDS:
            _need(type(plans[route][f]) is bool, f"apps_plan_accounts.{route}.{f} must be true or false")
        _need(plans[route]["person_default"] is False, f"apps_plan_accounts.{route}.person_default must be false")
    return {"limits": dict(lim), "apps_plan_accounts": copy.deepcopy(plans)}


def plan_account_offered(rules: dict, route: str, switches: Optional[dict], platform: Optional[str]) -> bool:
    """11.2: a plan route is offered to apps only when the release value is on, the person's own switch for that
    route is on (a missing or non-bool switch is off) and the executor is the person's Mac."""
    if route not in PLAN_ROUTES or platform != PLAN_PLATFORM:
        return False
    entry = (rules.get("apps_plan_accounts") or {}).get(route) or {}
    if not isinstance(switches, dict):
        switches = {}
    person = switches.get(route, entry.get("person_default", False))
    return entry.get("release") is True and person is True


def input_chars(messages: list) -> int:
    return sum(len(m.get("content") or "") for m in messages)


def check_input(messages: list, rules: dict) -> Optional[dict]:
    """5.4 and 6.2: None when the messages fit, else the problem body (no text of the ask in it)."""
    limit = rules["limits"]["max_input_chars"]
    if input_chars(messages) <= limit:
        return None
    return {"type": "input_too_large", "title": "Input too large", "status": 413, "limit": limit}
