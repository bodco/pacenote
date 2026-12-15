"""PB-250 (owner 15.12): call modes by call type. Plain checks, no model, no files.

The call type (`call_kind`) comes from the series (a pick remembered in the tips window for the meeting series) or from
the calendar (the event title, the audience and the people), and can be changed in the tips window. It sets the mode
(`tips_mode`), rules/meeting.yaml > call_modes:

- full: client call, rehearsal, and any call of no listed type. Unchanged.
- listener: client stand-up, internal daily, PM stand-up. A live card only when the PM is addressed or it is the
  PM's turn (a line of the other side that names the PM or asks the PM, in the LISTENER_WINDOW_S before the card);
  never a risk, decision, agreement, "Done?" or "?" question card. Everything else still runs for the notes.
- quiet: 1:1. No live cards; the speech card, the agenda and HELP NOW (asked by the PM) stay.

The engine (engine.py, the tips file writer) and the replay (tip_replay.py --mode) share `shows`. A card of the engine
the mode does not show is written to <stem>.app.held.jsonl with its reason, never to the window's tips file: the
situation, agenda, register and wrap-up passes keep running, so the notes lose nothing. The recorder writes its own
cards (prepared cards, Meeting Sheet, slide Q&A; no `engine` stamp) straight to the tips file: they stay there and the
window holds them (feed.js recorderHeld, the same rule as `shows`); HELP NOW (sos) stays, and listener keeps the PM's
turn in a presentation (handoff-N).
"""
import re
from typing import Iterable, Optional, Tuple

KINDS = ("client_call", "client_standup", "internal_daily", "pm_standup", "one_on_one", "rehearsal")
MODES = ("full", "listener", "quiet")
MODE_OF = {"client_call": "full", "rehearsal": "full", "client_standup": "listener", "internal_daily": "listener",
           "pm_standup": "listener", "one_on_one": "quiet"}
LISTENER_WINDOW_S = 60

# rules/meeting.yaml > call_modes > titles: the same patterns
STANDUP = re.compile(r"stand[\s-]?up|daily|scrum|дейлі|стендап|щоденн|планерк", re.I)
ONE_ON_ONE = re.compile(r"(?<!\d)1\s*(?::|-|on|x|на|/)\s*1(?!\d)|one[\s-]on[\s-]one|\bo2o\b|один на один|тет-а-тет", re.I)
REHEARSAL = re.compile(r"rehears\w*|репетиц\w*|dry[\s-]?run", re.I)
PM_TITLE = re.compile(r"\bPMs?\b|project manag\w*|delivery manag\w*|\bПМ\w*|проджект\w*", re.I)

# Always shown: the PM's own asks and answers, the speech card, the agenda and the window's service rows.
SERVICE = {"speech", "agenda", "notice", "ack", "context_reset", "retract", "thread", "thread_ref", "hold", "wrapup",
           "wrap", "situation", "deal", "call_mode", "status", "typed", "over_limit"}
# Never shown in listener mode: risks and question markers (rules/meeting.yaml > call_modes > listener)
LISTENER_NEVER = {"risk", "decision_conflict", "agreement_mismatch", "commitment_done", "question"}


def clean_kind(value) -> str:
    """A call type as one of KINDS, else "" (auto: worked out from the calendar)."""
    v = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return v if v in KINDS else ""


def infer(title: str = "", audience: str = "", participants: Iterable = (), call_type: str = "",
          preset: str = "") -> Tuple[str, str]:
    """(call_kind, source) from the calendar: the event title, the audience, the people of the call. "" for a call of
    no listed type (full mode, as before)."""
    t = str(title or "")
    ct, aud = str(call_type or "").lower(), str(audience or "").lower()
    if ct == "rehearsal" or REHEARSAL.search(t):
        return "rehearsal", "title" if ct != "rehearsal" else "type"
    if ONE_ON_ONE.search(t):
        return "one_on_one", "title"
    if str(preset or "") == "standup" or ct == "standup" or STANDUP.search(t):
        if aud == "client":
            return "client_standup", "title"
        if PM_TITLE.search(t):
            return "pm_standup", "title"
        return "internal_daily", "title"
    # the people are not counted: the app's participants hold the series' earlier calls too, so a count would mute a
    # normal call (1:1 comes from the title, or from the PM's pick kept for the series)
    if aud == "client" and ct in ("", "auto", "sales"):
        return "client_call", "audience"
    return "", "default"


def resolve(chosen, meta: Optional[dict]) -> Tuple[str, str, str]:
    """(call_kind, tips_mode, source): the series' or the window's pick wins over the calendar."""
    k = clean_kind(chosen)
    if k:
        return k, MODE_OF[k], "series"
    m = meta or {}
    k, _ = infer(m.get("title", ""), m.get("audience", ""), m.get("participants") or [], m.get("call_type", ""),
                 m.get("preset") or m.get("sheet_preset") or "")
    return k, MODE_OF.get(k, "full"), "calendar" if k else "default"


def _hms(t) -> Optional[int]:
    try:
        h, m, s = (int(v) for v in str(t or "")[:8].split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def pm_asked(sig) -> bool:
    """A line of the other side addressed to the PM or giving the PM the turn (signals.Signals)."""
    if sig is None:
        return False
    if getattr(sig, "direct", False):
        return True
    return bool(getattr(sig, "name_vocative", False) or
                (getattr(sig, "name_mention", False) and not getattr(sig, "third_person", False)))


def own_ask(obj: dict) -> bool:
    """HELP NOW (a tip without a uid, or "sos..."), the wrap-up, and the answer to a question the PM typed."""
    kind, uid = obj.get("kind") or "tip", str(obj.get("uid") or "")
    if kind == "tip" and (not uid or uid.startswith(("sos", "wrap"))):
        return True
    if kind == "answer" and obj.get("trigger") not in ("heard", "heard_answer") and not obj.get("auto") \
            and not str(obj.get("gist") or "").startswith("🔎"):
        return True
    return bool(obj.get("typed"))


def shows(mode: str, obj: dict, asked_at: Iterable[int] = (), window_s: int = LISTENER_WINDOW_S) -> Optional[str]:
    """None: the window shows the row. Else why the mode holds it (mode_listener_risk, mode_listener_not_asked,
    mode_quiet). asked_at: when (seconds of the call day) a line addressed the PM or gave the PM the turn."""
    if mode not in ("listener", "quiet") or not isinstance(obj, dict):
        return None
    kind = obj.get("kind") or "tip"
    if kind in SERVICE or own_ask(obj):
        return None
    if kind == "card" and not obj.get("engine"):
        # the recorder's own card (prepared, Meeting Sheet, slide Q&A): the window holds it as feed.js recorderHeld
        if obj.get("sos") or str(obj.get("gist") or "").lstrip().startswith("\U0001F198"):
            return None
        if mode == "listener" and str(obj.get("card") or "").startswith("handoff-"):
            return None
        return "mode_quiet" if mode == "quiet" else "mode_listener_recorder"
    if mode == "quiet":
        return "mode_quiet"
    if kind in LISTENER_NEVER:
        return "mode_listener_risk" if kind != "question" else "mode_listener_question"
    at = _hms(obj.get("src")) if obj.get("src") else None
    at = at if at is not None else _hms(obj.get("at") or obj.get("t"))
    if at is not None and any(0 <= at - a <= window_s for a in asked_at):
        return None
    return "mode_listener_not_asked"
