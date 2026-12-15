"""PB-162 T9 (docs/specs/PB-162-ai-routes-v1.md 6.3, 11.2): the call gate of an ask, the only definition of what an
ask may call. RoutedProvider(gate=AskGate(...)) asks `reason(route, kind, chosen)` before every leg.complete; None
means allowed, else the word written as the `reason` of a `refused` attempt (no call is made).

Takes no credential: the plan routes run only through the official CLI the person signed in to on their own Mac
(11.2); the gate sees route names, the mode, the token's routes and the switches, nothing else. T10: `spend` is the
ask's spend book (ask_spend.SpendBook, 6.4); None means no paid use (an app_ceiling of 0)."""
from typing import Iterable, Optional

from . import apps_rules
from .apps_ask import FALLBACK_MODES

PAID = ("api", "openai", "gemini")        # 6.3: per-token key routes
FREE = ("code", "codex", "local")


class AskGate:
    def __init__(self, *, mode: str, rules: dict, plan_switches: Optional[dict], platform: Optional[str],
                 token_routes: Optional[Iterable[str]] = None, request_routes: Optional[Iterable[str]] = None,
                 apps_may_use_keys: bool = False, spend=None):
        if mode not in FALLBACK_MODES:
            raise ValueError("fallback.mode")
        self.mode = mode
        self.rules = rules
        self.plan_switches = dict(plan_switches or {})
        self.platform = platform
        self.token_routes = None if token_routes is None else set(token_routes)
        self.request_routes = None if request_routes is None else set(request_routes)
        self.apps_may_use_keys = apps_may_use_keys is True
        self.spend = spend

    def reason(self, route: str, kind: str, chosen: str) -> Optional[str]:
        """None when the call may be made; a probe follows the rule of the answer call on the same route (6.3)."""
        if route in apps_rules.PLAN_ROUTES and not apps_rules.plan_account_offered(
                self.rules, route, self.plan_switches, self.platform):
            return "provider_terms"
        if (self.token_routes is not None and route not in self.token_routes) or \
                (self.request_routes is not None and route not in self.request_routes):
            return "not_allowed"
        if route not in PAID and route not in FREE:
            return "not_allowed"
        if self.mode == "chosen_only" and route != chosen:
            return "paid_fallback_not_allowed" if route in PAID else "not_allowed"
        if route in PAID and route != chosen and not (self.mode == "chain" and self.apps_may_use_keys):
            return "paid_fallback_not_allowed"
        if route in PAID:
            # T10 (6.4): a fresh look at the spend book, no reservation (RoutedProvider._call reserves the worst
            # case right before the call). No book is an app_ceiling of 0: no paid use.
            return "app_ceiling_reached" if self.spend is None else self.spend.check(route)
        return None
