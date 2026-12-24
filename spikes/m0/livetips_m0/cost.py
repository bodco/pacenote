"""Token pricing and spending guard.

Prices in USD per million tokens, from https://platform.claude.com/docs/en/about-claude/pricing
(checked 2026-10-21). Keep the date when updating.
"""
import json
import os
import re
import threading
import time
from pathlib import Path

PRICES_CHECKED = "2026-10-21"
# family substring -> (input, cache_write_5m, cache_write_1h, cache_read, output)
PRICES = [
    # OpenAI standard pricing checked 2026-11-04: developers.openai.com/api/docs/pricing (cached input = cache read)
    # 0.9.3: GPT-6 and 6.1 charge cache writes like Claude: 1.25x the input rate for 30 minutes (the 5m column), 2.5x
    # for 12 hours (the 1h column); developers.openai.com/api/docs/pricing, checked 2026-11-04.
    ("gpt-6-astra", (10.0, 12.5, 25.0, 1.0, 50.0)),
    ("gpt-6.1-sol", (2.0, 2.5, 5.0, 0.10, 10.0)),
    ("gpt-6.1-terra", (1.0, 1.25, 2.5, 0.05, 5.0)),
    ("gpt-6-luna", (0.10, 0.125, 0.25, 0.01, 0.50)),
    ("gpt-5.4-mini", (0.75, 0.0, 0.0, 0.075, 4.50)),
    # 0.9.3: Gemini paid tier, standard, checked 2026-11-04: ai.google.dev/gemini-api/docs/pricing. Caching is implicit:
    # no write charge (the 5m and 1h columns stay 0), cache read in the fourth column. Output includes thinking.
    # Google announced rises: see PRICE_CHANGES below.
    ("gemini-4-argon", (2.0, 0.0, 0.0, 0.10, 10.0)),
    ("gemini-3.8-flash", (0.75, 0.0, 0.0, 0.075, 3.75)),
    ("gemini-3.6-flash", (0.75, 0.0, 0.0, 0.075, 3.75)),
    ("gemini-3.5-flash-lite", (0.30, 0.0, 0.0, 0.03, 2.50)),
    ("gemini-3.1-flash-lite", (0.25, 0.0, 0.0, 0.025, 1.50)),
    ("haiku-5-5", (0.10, 0.125, 0.20, 0.01, 0.50)),     # prompts up to 100K tokens
    ("sonnet-5-5", (2.0, 2.5, 4.0, 0.10, 10.0)),
    ("opus-5-5", (4.0, 5.0, 8.0, 0.20, 20.0)),
    ("sonnet-5", (2.0, 2.5, 4.0, 0.20, 10.0)),
    ("opus-5", (5.0, 6.25, 10.0, 0.50, 25.0)),
    ("haiku-4-5", (1.0, 1.25, 2.0, 0.10, 5.0)),
    ("sonnet-4", (3.0, 3.75, 6.0, 0.30, 15.0)),
]


# (family substring, first day of the new price, prices): announced rises, checked 2026-11-04 on the same page.
PRICE_CHANGES = [
    ("gemini-4-argon", "2026-12-01", (4.0, 0.0, 0.0, 0.20, 20.0)),
    ("gemini-3.8-flash", "2027-01-01", (1.50, 0.0, 0.0, 0.15, 7.50)),
    ("gemini-3.6-flash", "2027-01-01", (1.50, 0.0, 0.0, 0.15, 7.50)),
]


def price_for(model: str, today=None):
    """The prices of a model on `today` (YYYY-MM-DD, default: today): an announced rise applies from its first day."""
    m = model.lower()
    today = today or time.strftime("%Y-%m-%d")
    for key, p in PRICES:
        if key in m:
            for fam, since, new in PRICE_CHANGES:
                if fam == key and today >= since:
                    return new
            return p
    return None


PLAN_PAID = ("agy/", "codex/", "claude-code/")    # Includes the retired Gemini account for historical usage.


def cost_usd(model, input_tokens, cache_write_5m, cache_write_1h, cache_read, output_tokens):
    if str(model or "").startswith(PLAN_PAID):
        return None
    p = price_for(model)
    if not p:
        return None
    return (input_tokens * p[0] + cache_write_5m * p[1] + cache_write_1h * p[2] + cache_read * p[3]
            + output_tokens * p[4]) / 1e6


class BudgetGuard:
    """Soft and hard limits per call and a hard monthly cap kept in a small ledger file."""

    def __init__(self, ledger: str, call_soft_usd: float, call_hard_usd: float, monthly_hard_usd: float):
        self.ledger = Path(os.path.expanduser(ledger))
        self.call_soft = call_soft_usd
        self.call_hard = call_hard_usd
        self.monthly_hard = monthly_hard_usd
        self.call_spent = 0.0
        self._mem = {}                         # this process's adds per month, used while the file is not a counter
        self.warned = False
        self._lock = threading.Lock()          # ask threads (07.12): parallel searches add at once (one .tmp file)

    def _month(self):
        return time.strftime("%Y-%m")

    def _read(self):
        """The counter {"YYYY-MM": usd}: {} when there is no file, None when the file is there but is not a counter
        (usage lines, a broken write): such a file is never replaced (PB-360)."""
        try:
            text = self.ledger.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError:
            return None
        if not text.strip():
            return {}
        try:
            data = json.loads(text)
        except ValueError:
            return None
        ok = isinstance(data, dict) and all(
            re.fullmatch(r"\d{4}-\d{2}", str(k)) and isinstance(v, (int, float)) and not isinstance(v, bool)
            for k, v in data.items())
        return data if ok else None

    def _ledger(self) -> dict:
        data = self._read()
        return {} if data is None else data

    def month_spent(self) -> float:
        data = self._read()
        if data is None:                       # not a counter: the count of this process only
            return float(self._mem.get(self._month(), 0.0))
        return float(data.get(self._month(), 0.0))

    def add(self, usd: float) -> None:
        with self._lock:
            try:
                self._add(usd)
            except Exception:                  # a tip is never lost to the counter
                pass

    def _add(self, usd: float) -> None:
        self.call_spent += usd or 0.0
        month = self._month()
        self._mem[month] = round(self._mem.get(month, 0.0) + (usd or 0.0), 6)
        data = self._read()
        if data is None:                       # unreadable file: keep the count in memory, never overwrite it
            return
        data[month] = round(float(data.get(month, 0.0)) + (usd or 0.0), 6)
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ledger.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.ledger)

    def state(self) -> str:
        """'ok', 'soft' (warn once) or 'hard' (model tips off)."""
        if self.call_spent >= self.call_hard or self.month_spent() >= self.monthly_hard:
            return "hard"
        if self.call_spent >= self.call_soft:
            return "soft"
        return "ok"


ROUTE_PROVIDER = {"api": "claude", "openai": "openai", "gemini": "gemini"}


class ProviderCaps:
    """0.9.6 (owner, 2026-11-06): a monthly limit per AI provider with a key (Settings > AI > Spending limits):
    Claude, OpenAI and Gemini apart. The month's spend is the sum of state/spend-ledger.jsonl (the lines Settings >
    Usage shows; the accounts paid by a plan are not there). A limit of 0 means none. Read at most every `ttl` s."""

    def __init__(self, caps: dict, ledger_path, ttl: float = 30.0, clock=time.monotonic):
        self.caps = {p: float(v or 0) for p, v in (caps or {}).items() if p in ROUTE_PROVIDER.values()}
        self.path = Path(os.path.expanduser(str(ledger_path))) if ledger_path else None
        self.ttl = ttl
        self.clock = clock
        self._at = None
        self._spent = {}

    @classmethod
    def from_cfg(cls, cfg: dict, state_path=None):
        """cfg["provider_caps"] = {"claude": usd, ...} (sidecar-config) or LT_PROVIDER_CAPS (one-off jobs, JSON);
        the ledger next to the routes' state file. None when no limit is set."""
        caps = cfg.get("provider_caps")
        if caps is None and os.environ.get("LT_PROVIDER_CAPS"):
            try:
                caps = json.loads(os.environ["LT_PROVIDER_CAPS"])
            except ValueError:
                caps = None
        if not caps or not any(float(v or 0) > 0 for v in caps.values()):
            return None
        st = state_path or (cfg.get("ai") or {}).get("state") or os.environ.get("LT_AI_STATE")
        return cls(caps, Path(os.path.expanduser(st)).with_name("spend-ledger.jsonl") if st else None)

    def month_spent(self) -> dict:
        now = self.clock()
        if self._at is not None and now - self._at < self.ttl:
            return self._spent
        month, spent = time.strftime("%Y-%m"), {}
        if self.path is not None:               # PB-341: the current file from the last offset, plus the archives
            for (route, _job, _token), usd in month_sums(self.path, month).items():
                p = ROUTE_PROVIDER.get(route)
                if p:
                    spent[p] = spent.get(p, 0.0) + usd
        self._at, self._spent = now, spent
        return spent

    def invalidate(self) -> None:
        """PB-162 T10 (6.4): drop the snapshot after a ledger write of this process, so the next check reads fresh."""
        self._at = None

    def capped(self, provider: str) -> bool:
        cap = self.caps.get(provider, 0.0)
        return cap > 0 and self.month_spent().get(provider, 0.0) >= cap

    def capped_route(self, route: str) -> bool:
        p = ROUTE_PROVIDER.get(route)
        return bool(p) and self.capped(p)


# --- PB-341: the spend ledger by month ------------------------------------------------------------------------------
# Writers keep appending one line at a time to state/spend-ledger.jsonl (the current file). On the first check of a new
# month the current file is renamed to spend-ledger-YYYY-MM.jsonl (YYYY-MM = the month of its newest line; a taken name
# gets -2, -3, ...) and the next writer starts a new current file. Lines are never moved or rewritten, so a writer with
# an open handle still lands in the renamed file. A reader sums by the `at` month of each line, never by a file name, so
# a late line in an archive still counts. The Swift side (AIUsageCore.swift) follows the same names.
LEDGER_NAME = "spend-ledger.jsonl"
_ARCHIVE_RE = re.compile(r"^spend-ledger-(\d{4}-\d{2})(?:-(\d+))?\.jsonl$")
_LEDGER_LOCK = threading.Lock()
_CUR: dict = {}        # str(path) -> {"dev", "ino", "off", "sums": {month: {(route, job, token): usd}}}
_ARC: dict = {}        # str(path) -> (size, mtime_ns, sums); an archive does not change, so it is read once


def shift_month(m: str, d: int) -> str:
    n = int(m[:4]) * 12 + int(m[5:7]) - 1 + d
    return "%04d-%02d" % (n // 12, n % 12 + 1)


def ledger_archives(ledger, since=None) -> list:
    """The archives that can hold lines of `since` or later (their name month is `since` minus one month or later: a
    line written through a handle opened before the rename can be one month past the name), oldest first."""
    ledger = Path(ledger)
    lo = shift_month(since, -1) if since else ""
    try:
        names = sorted(os.listdir(ledger.parent))
    except OSError:
        return []
    out = []
    for n in names:
        m = _ARCHIVE_RE.match(n)
        if m and m.group(1) >= lo:
            out.append((m.group(1), int(m.group(2) or 1), ledger.parent / n))
    return [p for _m, _n, p in sorted(out)]             # by month, then the number: -2 after the plain name, -10 after -2


def _file_id(p):
    try:
        st = os.stat(p)
    except OSError:
        return None
    return (st.st_dev, st.st_ino) if st.st_ino else (str(p),)


def ledger_files(ledger, since=None) -> list:
    """Archives (oldest first) then the current file, each file once (two names of one file count once)."""
    seen, out = set(), []
    for p in ledger_archives(ledger, since) + [Path(ledger)]:
        i = _file_id(p)
        if i is not None and i not in seen:
            seen.add(i)
            out.append(p)
    return out


def iter_ledger_objects(ledger, since=None):
    """Every JSON object line of the ledger files (a half line or a line that is not an object is skipped)."""
    for p in ledger_files(ledger, since):
        try:
            data = Path(p).read_bytes()
        except OSError:
            continue
        for raw in data.split(b"\n"):
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if isinstance(o, dict):
                yield o


def _scan(lines, acc: dict) -> None:
    for raw in lines:
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        at = str(o.get("at", ""))[:7]
        if len(at) != 7:
            continue
        try:
            usd = float(o.get("usd") or 0.0)
        except (TypeError, ValueError):
            continue
        k = tuple(o.get(f) if isinstance(o.get(f), str) else None for f in ("route", "job", "token"))
        m = acc.setdefault(at, {})
        m[k] = m.get(k, 0.0) + usd


def _last_line_month(path) -> str:
    """The `at` month of the newest complete line ("" when there is none)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            data = f.read()
    except OSError:
        return ""
    for raw in reversed(data.split(b"\n")[:-1]):           # the last piece has no newline after it: a half line
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        if isinstance(o, dict) and len(str(o.get("at", ""))) >= 7:
            return str(o["at"])[:7]
    return ""


RETRY_BUSY = os.name == "nt"   # only Windows refuses an open while another process renames the file


def append_ledger(ledger, text: str, tries: int = 10) -> None:
    """Appends one ledger line. On Windows an open during another process's rename of the file is refused for a moment
    (PermissionError): it is tried again for up to about 0.1 s, so a line written at the monthly rotation lands in the
    new current file. Elsewhere, other errors and the last refusal are raised to the caller."""
    for n in range(tries if RETRY_BUSY else 1):
        try:
            with open(ledger, "a", encoding="utf-8") as f:
                f.write(text)
            return
        except PermissionError:
            if not RETRY_BUSY or n == tries - 1:
                raise
            time.sleep(0.01)


def rotate_ledger(ledger, month=None) -> bool:
    """Renames the current file to its archive when its newest line is from a month before `month`. True when there is
    nothing to do or it was done; False when the system refused (a Windows file in use): the next check tries again.
    Never overwrites an archive."""
    ledger = Path(ledger)
    month = month or time.strftime("%Y-%m")
    last = _last_line_month(ledger)
    if not last or last >= month:
        return True
    for n in range(1, 100):
        dst = ledger.with_name("spend-ledger-%s%s.jsonl" % (last, "" if n == 1 else "-%d" % n))
        if dst.exists():
            continue
        try:
            if os.name == "nt":
                os.rename(ledger, dst)                  # refuses an existing name and a file another process holds open
            else:
                before = _file_id(ledger)
                os.link(ledger, dst)                    # refuses an existing name; the data stays in one file
                if _file_id(ledger) == before:          # another rotator may have renamed it and a writer started a
                    os.unlink(ledger)                   # new current file: that one is never unlinked
            return True
        except FileExistsError:
            continue
        except FileNotFoundError:
            return True                                 # another process rotated it first
        except OSError:
            return False
    return False


def _current_id(ledger: Path):
    """The file id the current sums were read from (None when there are none): the archive under that id is skipped."""
    s = _CUR.get(str(ledger))
    if not s:
        return None
    return (s["dev"], s["ino"]) if s["ino"] else (str(ledger),)


def _current_sums(ledger: Path) -> dict:
    key = str(ledger)
    try:
        f = open(ledger, "rb")
    except FileNotFoundError:
        _CUR.pop(key, None)
        return {}
    except OSError:                                     # refused for a moment (a Windows rename): the sums read so far
        return _CUR.get(key, {}).get("sums", {})
    with f:
        try:
            st = os.fstat(f.fileno())                   # the file actually read: a rename after this keeps its id
        except OSError:
            return _CUR.get(key, {}).get("sums", {})
        s = _CUR.get(key)
        if s is None or s["ino"] != st.st_ino or s["dev"] != st.st_dev or st.st_size < s["off"]:
            s = _CUR[key] = {"dev": st.st_dev, "ino": st.st_ino, "off": 0, "sums": {}}   # new or shorter: a full pass
        if st.st_size > s["off"]:
            try:
                f.seek(s["off"])
                data = f.read(st.st_size - s["off"])
            except OSError:
                return s["sums"]
            cut = data.rfind(b"\n")                      # a half-written last line waits for its end
            if cut >= 0:
                _scan(data[:cut].split(b"\n"), s["sums"])
                s["off"] += cut + 1
    return s["sums"]


def _archive_sums(p: Path) -> dict:
    try:
        st = os.stat(p)
    except OSError:
        return {}
    c = _ARC.get(str(p))
    if c and c[0] == st.st_size and c[1] == st.st_mtime_ns:
        return c[2]
    acc: dict = {}
    try:
        _scan(p.read_bytes().split(b"\n"), acc)
    except OSError:
        return {}
    _ARC[str(p)] = (st.st_size, st.st_mtime_ns, acc)
    return acc


def month_sums(ledger, month=None) -> dict:
    """{(route, job, token): usd} of the lines of `month` (default: now), from the current file (read from where the last
    call stopped, the whole file only when it is new or shorter) and the archives (read once each). Rotates first."""
    ledger = Path(ledger)
    month = month or time.strftime("%Y-%m")
    with _LEDGER_LOCK:
        cur = _current_sums(ledger)
        if cur and max(cur) < month and rotate_ledger(ledger, month):
            cur = _current_sums(ledger)
        total, ino = {}, _current_id(ledger)
        seen = {ino} if ino else set()
        parts = []
        for a in ledger_archives(ledger, month):
            i = _file_id(a)
            if i is None or i in seen:
                continue
            seen.add(i)
            parts.append(_archive_sums(a).get(month, {}))
        parts.append(cur.get(month, {}))
        for part in parts:
            for k, v in part.items():
                total[k] = total.get(k, 0.0) + v
        return total
