"""PB-162 T10 (docs/specs/PB-162-ai-routes-v1.md 6.4): the spend book of an ask, the only authority for every paid
call an ask makes on this executor: the provider cap (scope executor, the same limits as Settings > AI > Spending
limits) and the token's own monthly `app_ceiling` (0 = no paid use by that app).

Before a paid call: take the lock (state/ai-reservations.lock), read state/spend-ledger.jsonl fresh (never the 30 s
ProviderCaps snapshot), add the open reservations of this month and reserve the call's worst case; refuse when
spent + reserved + worst passes the cap or the ceiling. After the call: write the ledger row with the real cost
(job "ask", the token id) and drop the reservation, in the same lock. Reservations live in state/ai-reservations.json
(ids, route, token id and numbers; no text). One left by a crash, a raising leg or a failed ledger write keeps
counting at its worst case until the month ends or the person clears it (clear_reservations, Settings > Usage).
The app's own jobs do not use the book (6.4, "What still overshoots")."""
import json
import os
import time
import uuid
from pathlib import Path
from typing import Optional, Tuple

from . import filelock
from .cost import ROUTE_PROVIDER, append_ledger, month_sums, price_for
from .gemini_provider import THINKING_ROOM

LOCK_WAIT_S = 10.0
# 6.3 problem words of a spend refusal (also the `reason` of the refused attempt)
CAP = "monthly_cap_reached"
CEILING = "app_ceiling_reached"
# The Claude API key leg runs its SDK with max_retries=1: one leg.complete can be two billed requests. The OpenAI and
# Gemini legs of an ask get single_request (RoutedProvider._call), so they make one.
REQUESTS = {"api": 2, "openai": 1, "gemini": 1}
GEMINI_THINKING_ROOM = max(THINKING_ROOM.values())     # the Gemini leg adds this to maxOutputTokens at most
MESSAGE_OVERHEAD_TOKENS = 64


def _month() -> str:
    return time.strftime("%Y-%m")


class BookUnreadable(Exception):
    """state/ai-reservations.json exists but cannot be read: no paid call (it is never overwritten blind)."""


def _read_reservations(path: Path) -> list:
    """Only a missing file is an empty book; anything unreadable raises BookUnreadable."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as e:
        raise BookUnreadable() from e
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise BookUnreadable() from e
    rs = d.get("reservations") if isinstance(d, dict) else None
    if not isinstance(rs, list):
        raise BookUnreadable()
    return [r for r in rs if isinstance(r, dict)]


def _write_reservations(path: Path, rs: list) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"reservations": rs}), encoding="utf-8")
    os.replace(tmp, path)


def clear_reservations(state_dir: str) -> None:
    """Settings > Usage: the person clears the reservations a crash left (they count until then)."""
    d = Path(os.path.expanduser(str(state_dir)))
    with filelock.locked(d / "ai-reservations.lock", timeout=LOCK_WAIT_S) as f:
        if f is None:
            raise TimeoutError("spend book is locked")
        _write_reservations(d / "ai-reservations.json", [])


class SpendBook:
    """The book seen by one ask: the executor's state folder, its provider caps ({"claude": usd, ...}, 0 = no limit),
    the ask's token id and that token's app_ceiling (None or 0 = no paid use)."""

    def __init__(self, state_dir: str, caps: Optional[dict], token_id: str, app_ceiling: Optional[float]):
        d = Path(os.path.expanduser(str(state_dir)))
        self.ledger_path = d / "spend-ledger.jsonl"
        self.res_path = d / "ai-reservations.json"
        self.lock_path = d / "ai-reservations.lock"
        self.caps = {p: float(v or 0) for p, v in (caps or {}).items() if p in ROUTE_PROVIDER.values()}
        self.token_id = token_id
        self.app_ceiling = float(app_ceiling or 0)
        # the sum of this ask's ledger rows (5.5 usage.cost_usd); None once a row has no price
        self.cost_usd: Optional[float] = 0.0

    # --- reading --------------------------------------------------------------------------------------------------

    def _spent(self) -> Tuple[dict, float]:
        """This month's ledger: spend per provider (every job) and this token's spend on asks."""
        month, per, mine = _month(), {}, 0.0
        # PB-341: the current file from the last offset plus the archives of the month (cost.month_sums), by `at` month
        for (route, job, token), usd in month_sums(self.ledger_path, month).items():
            p = ROUTE_PROVIDER.get(route)
            if p:
                per[p] = per.get(p, 0.0) + usd
                if job == "ask" and token == self.token_id:
                    mine += usd
        return per, mine

    def _open(self) -> list:
        month = _month()
        return [r for r in _read_reservations(self.res_path) if r.get("month") == month]

    def _figures(self, route: str, per: dict, mine: float, rs: list) -> dict:
        p = ROUTE_PROVIDER.get(route)
        cap = self.caps.get(p, 0.0)
        p_res = sum(float(r.get("usd") or 0) for r in rs if r.get("provider") == p)
        t_res = sum(float(r.get("usd") or 0) for r in rs if r.get("token") == self.token_id)
        out = {"cap": None,
               "app_ceiling": {"monthly_usd": self.app_ceiling, "spent_usd": round(mine, 6),
                               "reserved_usd": round(t_res, 6),
                               "left_usd": round(max(0.0, self.app_ceiling - mine - t_res), 6)}}
        if cap > 0:
            spent = per.get(p, 0.0)
            out["cap"] = {"scope": "executor", "monthly_usd": cap, "spent_usd": round(spent, 6),
                          "reserved_usd": round(p_res, 6), "left_usd": round(max(0.0, cap - spent - p_res), 6)}
        return out

    def figures(self, route: str) -> dict:
        """{"cap": {...} or None (no limit), "app_ceiling": {...}} for a paid route, read fresh under the lock (6.1,
        6.2). Raises BookUnreadable (or TimeoutError on a held lock) when the book cannot be read."""
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                raise TimeoutError("spend book is locked")
            per, mine = self._spent()
            return self._figures(route, per, mine, self._open())

    def check(self, route: str) -> Optional[str]:
        """The gate's fresh look (no reservation): a refusal word when nothing more fits, else None. In the order
        reserve() checks: a ceiling of 0, the provider cap, the ceiling. An unreadable book refuses."""
        if self.app_ceiling <= 0:
            return CEILING
        try:
            f = self.figures(route)
        except (BookUnreadable, TimeoutError):
            return CAP
        if f["cap"] is not None and f["cap"]["left_usd"] <= 0:
            return CAP
        if f["app_ceiling"]["left_usd"] <= 0:
            return CEILING
        return None

    # --- the worst case -------------------------------------------------------------------------------------------

    @staticmethod
    def worst(route: str, model: str, system: list, user: str, max_tokens: int) -> Optional[float]:
        """The most one leg.complete of `route` can bill, in USD; None when the model has no price. Input tokens are
        bounded by the UTF-8 bytes of the prompt (a token is at least one byte) at the dearest input rate."""
        p = price_for(str(model or ""))
        if not p:
            return None
        text = "".join(str(b.get("text", "")) for b in (system or [])) + str(user or "")
        tokens_in = len(text.encode("utf-8")) + MESSAGE_OVERHEAD_TOKENS
        out = int(max_tokens)
        if route in ("openai", "gemini"):
            out = max(16, out) + (GEMINI_THINKING_ROOM if route == "gemini" else 0)
        one = (tokens_in * max(p[0], p[1], p[2]) + out * p[4]) / 1e6
        return one * REQUESTS.get(route, 2)

    # --- reserve and settle ---------------------------------------------------------------------------------------

    def reserve(self, route: str, kind: str, model: str, system: list, user: str,
                max_tokens: int) -> Tuple[Optional[str], Optional[str]]:
        """(hold id, None) when the worst case fits under the cap and the ceiling, else (None, refusal word)."""
        p = ROUTE_PROVIDER.get(route)
        if p is None or self.app_ceiling <= 0:
            return None, CEILING
        w = self.worst(route, model, system, user, max_tokens)
        if w is None:                                   # an unpriced model cannot be held under a ceiling
            return None, CEILING
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                return None, CAP
            per, mine = self._spent()
            try:
                rs = self._open()
            except BookUnreadable:
                return None, CAP
            fig = self._figures(route, per, mine, rs)
            if fig["cap"] is not None and fig["cap"]["spent_usd"] + fig["cap"]["reserved_usd"] + w > fig["cap"]["monthly_usd"]:
                return None, CAP
            a = fig["app_ceiling"]
            if a["spent_usd"] + a["reserved_usd"] + w > a["monthly_usd"]:
                return None, CEILING
            hold = uuid.uuid4().hex
            rs.append({"id": hold, "route": route, "provider": p, "token": self.token_id, "kind": kind,
                       "usd": round(w, 6), "month": _month(), "at": int(time.time())})
            _write_reservations(self.res_path, rs)
            return hold, None

    def settle(self, hold: str, route: str, c) -> None:
        """Write the ledger row with the real cost and drop the reservation, in one lock. A failed write keeps the
        reservation (it counts at its worst case, so the cap is never passed)."""
        from .routing import ledger_row
        with filelock.locked(self.lock_path, timeout=LOCK_WAIT_S) as f:
            if f is None:
                return
            row = ledger_row("ask", route, c)
            row["job"] = "ask"
            row["token"] = self.token_id
            try:
                append_ledger(self.ledger_path, json.dumps(row) + "\n")     # PB-341: survives the monthly rename
            except OSError:
                self.cost_usd = None
                return
            if self.cost_usd is not None:
                self.cost_usd = None if row["usd"] is None else round(self.cost_usd + row["usd"], 6)
            try:
                rs = self._open()
            except BookUnreadable:
                return
            _write_reservations(self.res_path, [r for r in rs if r.get("id") != hold])


def main(argv=None) -> int:
    """`python -m livetips_m0.ask_spend clear <state_dir>`: the Settings > Usage button (PB-162 T16). One JSON line."""
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] != "clear" or not argv[1]:
        sys.stderr.write("usage: python -m livetips_m0.ask_spend clear <state_dir>\n")
        return 2
    try:
        clear_reservations(argv[1])
    except (OSError, TimeoutError, ValueError):
        sys.stdout.write(json.dumps({"ok": False}) + "\n")
        return 1
    sys.stdout.write(json.dumps({"ok": True}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
