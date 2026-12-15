"""PB-253-C: the call's real time budget and the time coach.

The engine knew only cfg.planned_min (30 by default) and fired "the call may be ending" on "anything else?" 8 minutes
in, whatever the planned time was. Here one resolver says how long the call is planned to take and where that comes
from, in this order:

  1. sheet.planned: an internal decision applied to the Meeting Sheet (sheet/sameday.py set_planned);
  2. a line said on the call: "we have 20 minutes", "I need to leave at 3", "у нас є 30 хвилин";
  3. the calendar event: meeting_ref.calendar_end (or end) minus start;
  4. cfg.planned_min, when the config sets it;
  5. the built-in default (DEFAULT_MIN). This one is a guess: the budget is "unknown" and nothing is gated on it.

"I have some time" / "I'm not in a hurry" / "я не поспішаю", said by the other side as a statement (not a question,
not "when I have some time"), adds EXTEND_MIN on top of whichever budget won (counted from the moment it was said when
the budget is already over); a guessed budget becomes a said one. A budget said later drops the extension.

The engine uses it for three things (engine.py keeps only small hooks):
  - wrap_allowed: the "may be ending" wrap check waits for WRAP_FRACTION of a known budget, unless both sides said
    goodbye in the last GOODBYE_RECENT_S;
  - minutes_left / status: the budget for the window (on the situation record);
  - the owner and date card: once per call, between ASK_WINDOW of a known budget, the goals and agenda items that still
    have no owner or no date (agenda, the promises heard on the call, the Sheet's open action items). No card when every
    item has both.

No model call, no transcript text in logs: timing rows carry the source and minutes only.
"""
import datetime as _dt
import math
import re
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from .call_lists import is_nothing

DEFAULT_MIN = 30.0
EXTEND_MIN = 15.0               # "I have some time": the call may run this much past the moment it was said
WRAP_FRACTION = 0.85            # the "may be ending" wrap check not before this share of a known budget
ASK_WINDOW = (0.60, 0.70)       # the owner and date card
GOODBYE_RECENT_S = 120.0        # both sides said goodbye within this many seconds
SHEET_EVERY_S = 30.0            # the Meeting Sheet is read again at most this often (tick runs every 0.15 s)
MIN_MIN, MAX_MIN = 5, 480       # a said or planned budget outside this range is ignored
CARD_UID = "timecoach-owner-date"
CARD_ITEMS = 5

_MIN = r"(?:min(?:ute)?s?|хв\.?|хвилин\w*)(?!\w)"
SAID_MINUTES = re.compile(
    r"\b(?:(?:we|i)\s*(?:'ve|have|'ve got|have got|got|only have|still have|have only|just have)\s+"
    r"(?:only\s+|just\s+|about\s+|another\s+|maybe\s+|roughly\s+)?(\d{1,3})\s*(?:more\s+)?" + _MIN + r"|"
    r"(\d{1,3})\s*(?:more\s+)?" + _MIN + r"\s+left|"
    r"hard stop in\s+(\d{1,3})\s*" + _MIN + r"|"
    r"(?:маємо|маю|є|залишилось|залишилося|лишилось|лишилося|в мене|у мене|в нас|у нас)\s+"
    r"(?:ще\s+|є\s+|десь\s+|лише\s+|тільки\s+)?(\d{1,3})\s*" + _MIN + r")", re.I | re.U)
SAID_AT = re.compile(
    r"\b(?:(?:need|have|got)\s+to\s+(?:leave|go|drop(?:\s+off)?|run|jump(?:\s+off)?)|hard stop|must leave|"
    r"(?:маю|мушу|треба|потрібно)\s+(?:піти|бігти|вийти|йти|закінчити|відключитись|відключитися))\s+"
    r"(?:at|by|о|до)\s+(\d{1,2})(?:[:.](\d{2}))?(?!\d)\s*(a\.?m\.?|p\.?m\.?)?(?!\w)", re.I | re.U)
SOME_TIME = re.compile(      # fix round 1: only plain statements about this call's time (no "take your time")
    r"\b(?:i(?:'ve| have)?\s+(?:got\s+)?(?:some|plenty of|extra)\s+time|no rush(?!\s+(?:on|with|for|to)\b)|"
    r"i(?:'m| am) (?:not in a|in no) (?:rush|hurry)|we can (?:go|run) (?:longer|over time)|"
    r"(?:я\s+)?маю\s+(?:ще\s+)?час|(?:в|у) мене є (?:ще\s+)?час|не поспішаю(?!\s+з\b)|можемо довше)(?!\w)", re.I | re.U)
_IF_ASK = re.compile(r"\b(?:if|when|коли|якщо|чи)\b[^.!?]*$", re.I | re.U)
# fix round 1: "I have some time on Friday", "no rush, send it next week" are about another day, not this call
_OTHER_DAY = re.compile(
    r"\b(?:tomorrow|tonight|later|next\s+(?:week|month|time|call|meeting|day|year|sprint)|"
    r"this (?:week|afternoon|evening)|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"завтра|післязавтра|пізніше|наступн\w*\s+(?:тижн|місяц|раз|дзвін|зустріч|дня|рок)\w*|вихідн\w*|понеділ\w*|"
    r"вівтор\w*|серед[ауиі]|четвер\w*|п[ʼ'’]?ятниц\w*|субот\w*|неділ\w*)(?!\w)", re.I | re.U)
GOODBYE = re.compile(
    r"\b(?:bye|goodbye|good bye|talk (?:to you )?soon|see you|have a (?:good|great|nice) (?:day|one|weekend|evening)|"
    r"take care(?!\s+of)|до побачення|бувай|бувайте|до зв[ʼ'’]?язку|гарного (?:дня|вечора|тижня)|на зв[ʼ'’]?язку|па-па)(?!\w)",
    re.I | re.U)
_WORD = re.compile(r"[\w'ʼ’]+", re.U)
_STOP = {"with", "that", "this", "from", "have", "will", "what", "when", "were", "they", "them", "their", "about", "into",
         "after", "before", "should", "would", "could", "який", "яка", "яке", "щодо", "після", "перед", "буде", "треба"}


@dataclass(frozen=True)
class Budget:
    total_s: float
    source: str                 # sheet | said | calendar | config | default

    @property
    def known(self) -> bool:
        return self.source != "default"

    @property
    def minutes(self) -> int:
        return int(round(self.total_s / 60.0))


def _iso(s) -> Optional[_dt.datetime]:
    try:
        d = _dt.datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d.replace(tzinfo=None) if d.tzinfo is None else d


def calendar_minutes(sheet: Optional[dict]) -> Optional[float]:
    """The calendar event's length: calendar_end (kept when an internal decision moved end) or end, minus start."""
    mr = (sheet or {}).get("meeting_ref") or {}
    start, end = _iso(mr.get("start")), _iso(mr.get("calendar_end") or mr.get("end"))
    if start is None or end is None:
        return None
    try:
        m = (end - start).total_seconds() / 60.0
    except TypeError:                  # one with an offset, one without
        m = (end.replace(tzinfo=None) - start.replace(tzinfo=None)).total_seconds() / 60.0
    return m if MIN_MIN <= m <= MAX_MIN else None


def planned_minutes(sheet: Optional[dict]) -> Optional[float]:
    p = (sheet or {}).get("planned") or {}
    try:
        m = float(p.get("minutes"))
    except (TypeError, ValueError, AttributeError):
        return None
    return m if MIN_MIN <= m <= MAX_MIN else None


def said_end_s(text: str, line_s: Optional[float], elapsed_s: float) -> Optional[float]:
    """The call's end in elapsed seconds from a line, or None. line_s is the line's time of day in seconds."""
    m = SAID_MINUTES.search(text or "")
    if m:
        n = int(next(g for g in m.groups() if g))
        return elapsed_s + n * 60.0 if MIN_MIN <= n <= MAX_MIN else None
    m = SAID_AT.search(text or "")
    if m and line_s is not None:
        h, mm, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if h > 23 or mm > 59:
            return None
        if ampm.startswith("p") and h < 12:
            h += 12
        elif ampm.startswith("a") and h == 12:
            h = 0
        target = h * 3600 + mm * 60
        if target <= line_s and not ampm and h < 12:
            target += 12 * 3600          # "leave at 3" said at 14:20 is 15:00
        gap = target - line_s
        return elapsed_s + gap if 0 < gap <= MAX_MIN * 60 else None
    return None


def says_some_time(text: str) -> bool:
    """"I have some time" as a statement about this call: not inside a question ("... ?"), a condition ("when I have
    some time") or a sentence about another day ("I have some time on Friday")."""
    text = text or ""
    for m in SOME_TIME.finditer(text):
        rest = re.split(r"[.!?]", text[m.end():] + ".", maxsplit=1)
        asked = text[m.end():m.end() + len(rest[0]) + 1].endswith("?")
        before = re.split(r"[.!?]", text[:m.start()])[-1]
        if not asked and not _IF_ASK.search(text[:m.start()]) and not _OTHER_DAY.search(before + " " + rest[0]):
            return True
    return False


def _words(s: str) -> set:
    """Word stems (the first 5 letters, as engine.decided_on), so "релізу" and "реліз" or "accounts" and "account" meet."""
    return {w.lower()[:5] for w in _WORD.findall(str(s or "")) if len(w) >= 4 and w.lower() not in _STOP}


def _matches(goal: str, what: str) -> bool:
    g, w = _words(goal), _words(what)
    if not g or not w:
        return False
    return len(g & w) >= min(2, len(g))


def goals(agenda: Iterable[tuple], sheet: Optional[dict]) -> List[dict]:
    """The items that need an owner and a date: agenda items (text, state) not skipped by the PM, then the Sheet's
    open action items with the owner and due they already have."""
    out = [{"what": str(t), "who": "", "due": ""} for t, st in agenda if str(t).strip() and st != "skip"]
    for b in (sheet or {}).get("blocks") or []:
        if not isinstance(b, dict) or b.get("type") != "action_items" or b.get("visible") is False:
            continue
        for f in b.get("facts") or []:
            if not isinstance(f, dict) or not str(f.get("text") or "").strip() or f.get("status") in ("gone", "removed"):
                continue
            v = f.get("value") if isinstance(f.get("value"), dict) else {}
            out.append({"what": str(f["text"]), "who": str(v.get("owner") or ""), "due": str(v.get("due") or "")})
    return out


def promises(sit: Optional[dict]) -> List[dict]:
    """What the call picture heard: their promises (who, what, due) and the PM's actions (the PM owns them)."""
    sit = sit or {}
    out = [{"who": str(t.get("who") or ""), "what": str(t.get("what") or ""), "due": str(t.get("due") or "")}
           for t in sit.get("theirs") or [] if isinstance(t, dict)]
    out += [{"who": "PM", "what": str(a.get("what") or ""), "due": str(a.get("due") or "")}
            for a in sit.get("actions") or [] if isinstance(a, dict)]
    return out


def missing(items: List[dict], heard: List[dict]) -> List[dict]:
    """Each item without an owner or without a date after the promises that match it: {what, owner, date} (bools:
    True = it has one)."""
    out = []
    for it in items:
        who, due = bool(it["who"].strip()), bool(it["due"].strip())
        for p in heard:
            if (who and due) or not _matches(it["what"], p["what"]):
                continue
            who = who or bool(p["who"].strip())
            due = due or bool(p["due"].strip())
        if not (who and due):
            out.append({"what": it["what"], "owner": who, "date": due})
    return out


def card_texts(gaps: List[dict], uk: bool, say_uk: Optional[bool] = None) -> dict:
    """The card's gist and items in the window language (uk), the phrase in the call language (say_uk)."""
    say_uk = uk if say_uk is None else say_uk
    def why(g):
        if not g["owner"] and not g["date"]:
            return "немає власника і дати" if uk else "no owner, no date"
        return ("немає власника" if uk else "no owner") if not g["owner"] else ("немає дати" if uk else "no date")
    gist = ("⏱ Ще без власника чи дати: {}" if uk else "⏱ No owner or date yet: {}").format(len(gaps))
    items = ["{} ({})".format(g["what"][:80], why(g)) for g in gaps[:CARD_ITEMS]]
    first = gaps[0]["what"][:80]
    phrase = ("Поки є час: хто бере \"{}\" і до якої дати?" if say_uk
              else "While we have time: who takes \"{}\" and by when?").format(first)
    return {"gist": gist, "items": items, "phrase": phrase}


CLOSING_UID = "closing-promises"     # PB-252: never "wrap...", the wrap checkpoint's uids
CLOSING_BEFORE_S = 300.0             # 5 minutes before the end of a known budget
CLOSING_MIN_S = 600.0                # never in the first 10 minutes (a goodbye 4 minutes in is no end)
CLOSING_ITEMS = 10


def best_points(sheet: Optional[dict]) -> List[str]:
    """The Sheet's best outcome points (visible, not replaced)."""
    out = []
    for b in (sheet or {}).get("blocks") or []:
        if not isinstance(b, dict) or b.get("type") != "best_outcome" or b.get("visible") is False:
            continue
        for f in b.get("facts") or []:
            if isinstance(f, dict) and str(f.get("text") or "").strip() and not f.get("superseded_by") \
                    and f.get("status") not in ("not_found", "gone", "removed"):
                out.append(str(f["text"]).strip())
    return out


def closing_texts(sit: Optional[dict], agenda: Iterable[tuple], sheet: Optional[dict], uk: bool) -> dict:
    """PB-252: the closing card: our promises with their dates ("no date" when none was said), theirs, the agenda items
    still todo and the best outcome points no decision of the call matches."""
    sit = sit or {}
    nd = "без дати" if uk else "no date"
    ours = ["{}{} ({})".format("Наше: " if uk else "Ours: ", str(a.get("what") or "")[:90], str(a.get("due") or "") or nd)
            for a in sit.get("actions") or [] if isinstance(a, dict) and not is_nothing(str(a.get("what") or ""))]
    theirs = ["{}{}{} ({})".format("Їхнє: " if uk else "Theirs: ", str(a.get("who") or "") + ": " if a.get("who") else "",
                                   str(a.get("what") or "")[:90], str(a.get("due") or "") or nd)
              for a in sit.get("theirs") or [] if isinstance(a, dict) and not is_nothing(str(a.get("what") or ""))]
    open_ = [re.sub(r"^\d+\.\s+", "", str(t).strip()) for t, st in agenda if str(t).strip() and st == "todo"]
    decided = [str(d) for d in sit.get("decisions") or [] if not is_nothing(str(d))]
    open_ += [p for p in best_points(sheet) if not any(_matches(p, d) for d in decided) and p not in open_]
    left = ["{}{}".format("Не покрито: " if uk else "Not covered: ", x[:90]) for x in open_]
    items = (ours + theirs + left)[:CLOSING_ITEMS]
    gist = "⏱ Перед завершенням: обіцянки і що не покрито" if uk else "⏱ Before you close: promises and what is not covered"
    return {"gist": gist, "items": items}


class TimeCoach:
    """The call's budget state: what was said on the call, the goodbyes, the cached sheet and the once-flag."""

    def __init__(self, planned_min=None):
        try:
            cfg_min = float(planned_min) if planned_min not in (None, "") else None
        except (TypeError, ValueError):
            cfg_min = None
        self.cfg_min = cfg_min if cfg_min and cfg_min > 0 else None
        self.said_end: Optional[float] = None       # elapsed seconds
        self.extend_at: Optional[float] = None      # elapsed seconds of the last "I have some time"
        self.bye_at = {}                            # side -> elapsed seconds of the last goodbye
        self.card_done = False
        self._sheet = None
        self._sheet_at: Optional[float] = None

    def sheet(self, loader: Callable[[], Optional[dict]], now: float) -> Optional[dict]:
        if self._sheet_at is None or now - self._sheet_at >= SHEET_EVERY_S:
            try:
                self._sheet = loader()
            except Exception:  # noqa: BLE001  (no sheet: the next sources decide)
                self._sheet = None
            self._sheet_at = now
        return self._sheet

    def hear(self, text: str, side: str, line_s: Optional[float], elapsed_s: float) -> Optional[str]:
        """A line of the call: a said budget, "I have some time", a goodbye. Returns what changed ("said", "extend")."""
        if GOODBYE.search(text or ""):
            self.bye_at[side] = elapsed_s
        end = said_end_s(text, line_s, elapsed_s)
        if end is not None:
            self.said_end = end
            self.extend_at = None               # a later said budget replaces an earlier "I have some time"
            return "said"
        if side == "them" and says_some_time(text):   # the other side's time, not the PM's
            self.extend_at = elapsed_s
            return "extend"
        return None

    def resolve(self, sheet: Optional[dict]) -> Budget:
        for src, m in (("sheet", planned_minutes(sheet)),
                       ("said", self.said_end / 60.0 if self.said_end else None),
                       ("calendar", calendar_minutes(sheet)),
                       ("config", self.cfg_min)):
            if m:
                b = Budget(m * 60.0, src)
                break
        else:
            b = Budget(DEFAULT_MIN * 60.0, "default")
        if self.extend_at is not None:           # on top: from the budget's end, or from the moment when it is past
            b = Budget(max(b.total_s, self.extend_at) + EXTEND_MIN * 60, "said" if b.source == "default" else b.source)
        return b

    @staticmethod
    def fraction(b: Budget, elapsed_s: float) -> float:
        return max(0.0, elapsed_s) / b.total_s if b.total_s > 0 else 0.0

    @staticmethod
    def minutes_left(b: Budget, elapsed_s: float) -> int:
        return max(0, int(math.ceil((b.total_s - max(0.0, elapsed_s)) / 60.0)))

    def both_said_bye(self, elapsed_s: float) -> bool:
        me, them = self.bye_at.get("me"), self.bye_at.get("them")
        return me is not None and them is not None and elapsed_s - min(me, them) <= GOODBYE_RECENT_S

    def wrap_allowed(self, b: Budget, elapsed_s: float) -> bool:
        """The "may be ending" wrap check: a known budget must be WRAP_FRACTION used, or both sides said goodbye.
        An unknown budget (the built-in default) does not gate: the old phrase rule decides as before."""
        if not b.known or self.both_said_bye(elapsed_s):
            return True
        return self.fraction(b, elapsed_s) >= WRAP_FRACTION

    def ask_due(self, b: Budget, elapsed_s: float) -> bool:
        if self.card_done or not b.known:
            return False
        lo, hi = ASK_WINDOW
        return lo <= self.fraction(b, elapsed_s) <= hi

    def status(self, b: Budget, elapsed_s: float) -> dict:
        """For the window; nothing on a guessed budget (the built-in default is no planned time)."""
        if not b.known:
            return {}
        return {"minutes_left": self.minutes_left(b, elapsed_s), "budget_min": b.minutes, "budget_from": b.source}
