"""PB-92 (CQ3 of docs/specs/PB-90-cq1-call-quality.md, sections 4, 6 and 7): the selective judge v2 of one call.

The app starts it after the call's after-call jobs, on the saved "After the call" route with a pinned environment
(AIRoute.judgeEnv: one route, no fallback chain, no model on this Mac). It decides first whether the call is judged
(rules/quality.yaml > eligibility; the first failing rule is the skip reason `why`), then scores up to 20 shown tips
with rubric v2 and asks once per call for missed moments, inside the budget guard (judge.budget). Everything goes into
<stem>.quality.json (sections `eligibility` and `judge`; the other sections stay as they are) and the cap slots into
state/quality-slots.jsonl. Nothing is sent anywhere but the user's own AI route; the reason texts stay on this Mac.

    python -m livetips_m0.quality_judge --md <call>.app.md --minutes 42 --brief chosen --type sales \
        [--app-why <code>] [--app-tips <tips.jsonl>] [--ended <iso>] [--state-dir <app>/state]
    python -m livetips_m0.quality_judge --md <call>.app.md --mark off      # a Privacy switch stopped the run
    python -m livetips_m0.quality_judge --leftover <root>/live ...  # at launch: calls to queue again

Signals: SIGINT (a call started) stops the run and puts it back in the queue once (exit 75); SIGTERM (a Privacy
switch was turned off) stops it for good.
"""
import argparse
import datetime as _dt
import json
import os
import random
import re
import signal
import sys
import tempfile
import traceback
from pathlib import Path
from typing import List, Optional

import yaml

from . import call_layout
from .cost import cost_usd, price_for, PLAN_PAID
from .engine import first_json
from .judge import INTERVIEW, PRESENTATION, compact_plan, shown_tip, in_call, sample_even, window, _hms
from .report import jl
from .routing import out_reason
from .transcript import load_call, hms_to_s, muted_spans

RULES = Path(__file__).resolve().parents[3] / "rules"
FORMAT_VERSION = 1
REQUEUE_EXIT = 75                                   # QualityJudge.requeueExit in the app
METERED = ("api", "openai", "gemini")
PLAN = ("code", "codex")
NOT_CARDS = {"retract", "context_reset", "notice"}
APP_EARLY = ("off", "analytics_off")                                  # rules 1 and 2, checked by the app
APP_LATE = ("local_route", "no_route", "economy", "near_limit")       # rules 12 to 15, checked by the app
APP_WHY = APP_EARLY + APP_LATE
FINAL_STATES = ("done", "partial", "failed", "expired", "not_eligible")   # CallQualityEvents.finalStates (CQ4)
CHARS_PER_TOKEN = 4
LAG_CAP_S = 600                                   # rules/quality.yaml > local.lag_cap_s

SYSTEM_V2 = """You evaluate live hints shown to a project manager (PM) in a small window during a video call.
Score ONE hint. Judge only from the transcript; you cannot see the documents the hint may cite: a cited fact the transcript neither confirms nor contradicts is "unknown", never "no".
useful: 5 = exactly what the PM needed then: concrete (fact, number, owner, date or a ready sentence), correct, shown before the PM had to answer. 4 = useful and timely, minor issues. 3 = somewhat useful, or useful but late. 2 = generic, mostly redundant, or about another topic than the live one. 1 = wrong, misleading or noise.
timely: shown before the PM needed it (before the PM answered, before the topic moved on).
correct: "yes", "no" (the transcript contradicts it: reason_code wrong_fact) or "unknown".
concrete: carries a fact, number, owner, date or a ready sentence.
redundant: repeats what was said in the last 90 s or an earlier hint.
reason_code: the main reason, one of good, generic, redundant, off_topic, late, wrong_fact, too_long, noise, unclear; good when useful is 4 or 5.
Return JSON only: {"useful": 1-5, "timely": true|false, "correct": "yes"|"no"|"unknown", "concrete": true|false, "redundant": true|false, "reason_code": "<code>", "reason": "<max 15 words>"}"""

MISSED_SYSTEM = """You review the transcript of a video call of a project manager (PM). A live assistant showed the PM hints at the times listed. Find at most {n} moments where the PM clearly needed a hint (a question to the PM about a fact, number, owner or date, an objection, a commitment asked for) and no hint was shown within 60 seconds before or after.
Judge only from the transcript. Return JSON only: {{"missed": [{{"at": "HH:MM:SS", "need": "<one of {needs}>", "reason": "<max 15 words>"}}]}}; an empty list when nothing was missed."""


# --- rules -------------------------------------------------------------------------------------------------------------

def load_rules(root: Path = RULES) -> dict:
    p = root / "quality.yaml"
    q = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {"eligibility": q.get("eligibility") or {}, "judge": q.get("judge") or {}, "rubric": q.get("rubric") or {},
            "owner": q.get("owner") or {}, "weekly": q.get("weekly") or {}, "schema": q.get("schema_version", 1)}


# --- PB-257: the owner's calls, rehearsals and the night window ---------------------------------------------------------

try:                                                    # PB-247's rule when it is there, else the same rule here
    from .rehearsal_memory import is_rehearsal as _is_rehearsal
except ImportError:                                     # pragma: no cover (depends on the branch)
    _is_rehearsal = None

_REH_WORDS = {"rehearsal", "rehearse", "репетиція", "репетиції"}
_REH_KEY = re.compile(r"^(?:prep-)?\d{4}-\d{2}-\d{2}(?:-\d{4})?-([^.]+)")
_REH_TOK = re.compile(r"[^\W_]+", re.U)


def is_rehearsal(path) -> bool:
    """A rehearsal call (rehearsal_memory.is_rehearsal, PB-247): the first or last word of the title in the file name,
    its folder or that folder's parent is "rehearsal" (or rehearse, репетиція, репетиції). The app may send its type
    as general (a rehearsal started as auto), so the judge looks at the name itself."""
    if _is_rehearsal is not None:
        return bool(_is_rehearsal(path))
    p = Path(str(path or ""))
    for part in (p.name, p.parent.name, p.parent.parent.name):
        m = _REH_KEY.match(part)
        if m:
            t = _REH_TOK.findall(m.group(1).lower())
            return bool(t) and (t[0] in _REH_WORDS or t[-1] in _REH_WORDS)
    return False


def in_night(now: _dt.datetime, night: dict) -> bool:
    h = now.astimezone().hour
    return int(night.get("start_hour", 1)) <= h < int(night.get("end_hour", 6))


def night_expired(ended, now: _dt.datetime, night: dict) -> bool:
    """A night-queued call older than owner.night.expire_hours (the Mac slept through the nights): closed as expired
    at any hour, so it still gets a final state for CQ4."""
    t = _parse(ended) if ended else None
    return t is not None and (now - t).total_seconds() > float(night.get("expire_hours", 72)) * 3600


def owner_eligibility(el: dict, owner: dict) -> dict:
    """The eligibility rules with the owner's minimum minutes, brief kinds and lines (rules/quality.yaml > owner)."""
    return dict(el, **{k: owner[k] for k in ("min_minutes", "brief_kinds", "min_lines") if k in owner})


def night_spent(path: Path, night: str) -> float:
    return sum(float(r.get("usd") or 0.0) for r in (jl(path) if path.exists() else []) if r.get("night") == night)


def log_night(path: Path, row: dict) -> None:
    """One row per night run in state/quality-night.jsonl (this Mac only: night, stem, state, numbers, as
    state/quality-slots.jsonl) and one line in logs/judge.log with numbers and codes only, no call name or transcript
    text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print("judge night %s: %s, %d requests, $%.4f, night total $%.4f of $%.2f" % (
        row["night"], row["state"], row["requests"], row["usd"], night_spent(path, row["night"]), row["cap_usd"]),
        file=sys.stderr, flush=True)


class NoSlots:
    """A night run holds no cap slot: the day's calls keep theirs."""

    def caps(self, *_a, **_k):
        return None

    def put(self, *_a, **_k):
        return None


# --- the call's facts --------------------------------------------------------------------------------------------------

JUDGED_KINDS = ("tip", "fact", "answer")                 # judge.shown_tip: the kinds rubric v2 scores
_CARD_KINDS_FALLBACK = ("tip", "answer", "agenda", "coach_money", "coach_question", "commitment_done",
                        "decision_conflict", "interviewer_clarify", "observer_question", "presentation_qa", "risk",
                        "speech", "wrapup", "agreement_mismatch")


def _snake(s: str) -> str:
    """Analytics.snake of the app: camelCase to snake_case, other characters to "_", at most 40."""
    out = ""
    for ch in s:
        if ch.isupper() and out and out[-1] != "_":
            out += "_"
        c = ch.lower()
        out += c if c.isascii() and c.isalnum() else "_"
    return out[:40]


def card_kinds(root: Path = RULES) -> frozenset:
    """The kinds of rows that are cards the PM saw: rules/analytics.yaml > values > tip_shown.kind without the
    NOT_CARDS (as AnalyticsTracker.tipLine), plus the judged kinds. The tips file also carries rows that are not cards
    (the call picture `situation` on every change, `consent`, acks); they never count."""
    kinds = None
    try:
        a = yaml.safe_load((root / "analytics.yaml").read_text(encoding="utf-8")) or {}
        kinds = (a.get("values") or {}).get("tip_shown.kind")
    except (OSError, yaml.YAMLError, AttributeError):
        kinds = None
    return frozenset(set(kinds or _CARD_KINDS_FALLBACK) - NOT_CARDS) | frozenset(JUDGED_KINDS)


CARD_KINDS = card_kinds()


def is_card(r: dict) -> bool:
    return not r.get("partial") and isinstance(r.get("kind"), str) and _snake(r["kind"]) in CARD_KINDS


def shown_count(recs: List[dict]) -> int:
    """Cards the PM saw (card kinds only, once per uid, not partial), as call_ended.tips; fact cards without a uid
    count once per identical row."""
    seen = set()
    for r in recs:
        if not is_card(r):
            continue
        seen.add(("uid", r["uid"]) if r.get("uid") else (r.get("kind"), r.get("src"), r.get("at"), r.get("gist")))
    return len(seen)


def shown_times(recs: List[dict]) -> List[float]:
    """When every card the PM saw came up (the shown_count filter, retracted cards out), for the missed-moments pass:
    all shown kinds, before the tips are sampled or a resumed run drops the scored ones."""
    retracted = {r.get("uid") for r in recs if r.get("kind") == "retract" and r.get("uid")}
    seen = set()
    for r in recs:
        if not is_card(r):
            continue
        if r.get("uid") and r["uid"] in retracted:
            continue
        try:
            seen.add(hms_to_s(str(r["at"])[:8]))
        except (ValueError, TypeError, KeyError):
            continue
    return sorted(seen)


def muted_seconds(text: str, last_s: Optional[float]) -> int:
    total = 0.0
    for start, end in muted_spans(text):
        try:
            s = hms_to_s(start)
            e = hms_to_s(end) if end else (last_s if last_s is not None else s)
        except ValueError:
            continue
        d = e - s
        if d < 0:
            d += 86400
        total += max(0.0, d)
    return int(total)


def call_facts(md: Path, lines, tip_recs: List[dict], minutes: Optional[int], brief: str, ctype: str) -> dict:
    ts = [ln.t_s for ln in lines]
    span_s = (max(ts) - min(ts)) if ts else 0.0
    mins = minutes if minutes is not None else int(span_s // 60)
    text = md.read_text(encoding="utf-8", errors="replace")
    return {"minutes": int(mins), "type": ctype or "general", "brief": brief or "none", "lines": len(lines),
            "other_lines": sum(1 for ln in lines if ln.speaker != "me"),
            "muted_s": muted_seconds(text, max(ts) if ts else None), "tips_shown": shown_count(tip_recs)}


def call_rule(facts: dict, el: dict) -> Optional[str]:
    """Rules 3 to 9 (spec section 6), the first that fails, or None."""
    if facts["type"] in (el.get("skip_call_types") or []):
        return "call_type"
    if facts["minutes"] < float(el.get("min_minutes", 10)):
        return "short"
    if facts["brief"] not in (el.get("brief_kinds") or []):
        return "no_brief"
    if facts["tips_shown"] < int(el.get("min_tips_shown", 3)):
        return "few_tips"
    if facts["lines"] < int(el.get("min_lines", 60)):
        return "few_lines"
    if facts["other_lines"] < int(el.get("min_other_lines", 20)):
        return "one_sided"
    secs = max(1, facts["minutes"] * 60)
    if facts["muted_s"] / secs >= float(el.get("max_muted_share", 0.3)):
        return "muted"
    return None


# --- cap slots (spec section 6, "Cap slots") ---------------------------------------------------------------------------

def _now() -> _dt.datetime:
    return _dt.datetime.now().astimezone()


def _iso(t: _dt.datetime) -> str:
    return t.astimezone().isoformat(timespec="seconds")


def _parse(s) -> Optional[_dt.datetime]:
    try:
        t = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.astimezone()
    except ValueError:
        return None


class Slots:
    """state/quality-slots.jsonl: one row per call that holds (or held) a slot: {"stem", "decided", "state"}."""

    def __init__(self, path: Path, el: dict):
        self.path = path
        self.states = set(el.get("slot_states") or ["queued", "running", "done", "partial", "failed"])
        self.expire = float(el.get("expire_hours", 24))

    def rows(self) -> List[dict]:
        return jl(self.path) if self.path.exists() else []

    def held(self, now: _dt.datetime, stem: str) -> List[_dt.datetime]:
        """The slot dates of other calls; a row still queued past expire_hours is an expired call (no slot)."""
        out = []
        for r in self.rows():
            t = _parse(r.get("decided"))
            if t is None or r.get("stem") == stem or r.get("state") not in self.states:
                continue
            if r.get("state") == "queued" and (now - t).total_seconds() > self.expire * 3600:
                continue
            out.append(t)
        return out

    def caps(self, now: _dt.datetime, stem: str, el: dict) -> Optional[str]:
        held = self.held(now, stem)
        day = now.astimezone().date()
        if sum(1 for t in held if t.astimezone().date() == day) >= int(el.get("per_day", 1)):
            return "day_cap"
        if sum(1 for t in held if (now - t).total_seconds() < 7 * 86400) >= int(el.get("per_week", 3)):
            return "week_cap"
        return None

    def put(self, stem: str, decided: str, state: Optional[str], now: _dt.datetime) -> None:
        """Sets the call's row (state None: the slot is given back); rows older than 8 days are dropped."""
        keep = []
        for r in self.rows():
            t = _parse(r.get("decided"))
            if r.get("stem") == stem or t is None or (now - t).total_seconds() > 8 * 86400:
                continue
            keep.append(r)
        if state:
            keep.append({"stem": stem, "decided": decided, "state": state})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _atomic(self.path, "".join(json.dumps(r) + "\n" for r in keep))


# --- quality.json ------------------------------------------------------------------------------------------------------

def _atomic(path: Path, text: str, service: bool = False) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".q-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if service:                                     # G8: the read-only copy's file on Windows
            call_layout.replace_service(tmp, path)
        else:
            os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_quality(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_quality(path: Path, sections: dict) -> None:
    """Merges this step's sections (eligibility, judge); call, local and sent stay as their writers left them."""
    d = read_quality(path)
    d.setdefault("format_version", FORMAT_VERSION)
    d.update(sections)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic(path, json.dumps(d, indent=1, ensure_ascii=False), service=True)


# --- rubric v2 ---------------------------------------------------------------------------------------------------------

def parse_v2(text: str, rubric: dict) -> Optional[dict]:
    """The judge's answer checked against rubric v2; None when a field is missing or outside its values."""
    o = first_json(text or "")
    if not isinstance(o, dict):
        return None
    lo, hi = int((rubric.get("useful") or {}).get("min", 1)), int((rubric.get("useful") or {}).get("max", 5))
    u = o.get("useful")
    if isinstance(u, bool) or not isinstance(u, (int, float)) or int(u) != u or not lo <= u <= hi:
        return None
    correct = [str(v) for v in (rubric.get("correct") or ["yes", "no", "unknown"])]
    reasons = rubric.get("reasons") or []
    c = o.get("correct")
    if isinstance(c, bool):
        c = "yes" if c else "no"                                # a model that answers true or false
    if not isinstance(c, str) or not isinstance(o.get("reason_code"), str):
        return None                                             # a list or object where a code belongs
    if c not in correct or o.get("reason_code") not in reasons:
        return None
    for k in ("timely", "concrete", "redundant"):
        if not isinstance(o.get(k), bool):
            return None
    code = "good" if u >= 4 else o["reason_code"]
    if code == "good" and u <= 3:
        code = "unclear"
    words = str(o.get("reason") or "").split()
    return {"useful": int(u), "timely": o["timely"], "correct": c, "concrete": o["concrete"],
            "redundant": o["redundant"], "reason_code": code, "reason": " ".join(words[:15])}


def parse_missed(text: str, needs: List[str], n: int) -> Optional[List[dict]]:
    o = first_json(text or "")
    if not isinstance(o, dict) or not isinstance(o.get("missed"), list):
        return None
    out = []
    for m in o["missed"][:n]:
        if not isinstance(m, dict):
            continue
        try:
            at = _hms(hms_to_s(str(m.get("at", ""))[:8]))
        except ValueError:
            continue
        need = m.get("need") if m.get("need") in needs else "other"
        out.append({"at": at, "need": need, "reason": " ".join(str(m.get("reason") or "").split()[:15])})
    return out


def summary(tips: List[dict]) -> dict:
    if not tips:
        return {}
    n = len(tips)
    known = [t for t in tips if t["correct"] != "unknown"]
    return {"useful_avg": round(sum(t["useful"] for t in tips) / n, 2),
            "timely_pct": round(100 * sum(1 for t in tips if t["timely"]) / n),
            "correct_pct": round(100 * sum(1 for t in known if t["correct"] == "yes") / len(known)) if known else None,
            "concrete_pct": round(100 * sum(1 for t in tips if t["concrete"]) / n)}


# --- the tips --------------------------------------------------------------------------------------------------------

def judged_items(tip_recs: List[dict], lines, max_tips: int) -> List[dict]:
    retracted = {r.get("uid") for r in tip_recs if r.get("kind") == "retract" and r.get("uid")}
    items, seen = [], set()
    for t in tip_recs:
        if not shown_tip(t, retracted, "skill"):
            continue
        key = t.get("uid") or "{}|{}|{}".format(t.get("kind"), t.get("src"), t.get("gist"))
        if key in seen and t.get("updated"):
            # PB-119 review r8: the model's answer that replaced a HELP NOW card (same uid) is judged, not the card
            items = [i for i in items if i["uid"] != key]
        elif key in seen:
            continue
        seen.add(key)
        try:
            items.append({"uid": key, "kind": t["kind"], "src_s": hms_to_s(t["src"][:8]), "at_s": hms_to_s(t["at"][:8]),
                          "gist": t.get("gist", ""), "phrase": t.get("phrase", ""), "items": t.get("items", [])})
        except (ValueError, TypeError, KeyError):
            continue
    items = sample_even(in_call(items, lines), max_tips)
    random.Random(7).shuffle(items)
    return items


def tip_user(lines, it) -> str:
    """The v1 request body: the transcript from 90 s before the trigger line to 20 s after the tip was shown
    (judge.window, rules/quality.yaml > judge.window_before_s and window_after_s) and the tip."""
    hint = "gist: {}\nphrase: {}\nitems: {}".format(it["gist"], it["phrase"], "; ".join(str(x) for x in it["items"]))
    return "TRANSCRIPT (trigger line marked; hint shown at {}):\n{}\n\nHINT:\n{}".format(
        _hms(it["at_s"]), window(lines, it["src_s"], it["at_s"]), hint)


def system_v2(call_type: str = "auto", role: str = "") -> str:
    """Rubric v2 with the v1 call-type parts (spec 4.3); a presentation has no slide plan after the call."""
    if call_type == "presentation":
        return SYSTEM_V2 + PRESENTATION.format(plan=compact_plan([]))
    if call_type == "interview":
        return SYSTEM_V2 + INTERVIEW.format(role=(" (role: " + role + ")") if role else "")
    return SYSTEM_V2


def missed_user(lines, times: List[float], max_chars: int) -> str:
    """The whole call, one line per transcript row cut to 160 characters, the oldest rows dropped to fit max_chars;
    `times` are the moments every shown card came up (shown_times), not only the sampled tips."""
    rows = ["[{}] {}: {}".format(ln.t, "PM" if ln.speaker == "me" else (ln.stag or "Other"), ln.text[:160]) for ln in lines]
    while rows and sum(len(r) + 1 for r in rows) > max_chars:
        rows.pop(0)
    shown = ", ".join(_hms(s) for s in sorted(times)) or "(none)"
    return "HINTS SHOWN AT: {}\n\nTRANSCRIPT:\n{}".format(shown, "\n".join(rows))


# --- budget (spec section 7) -------------------------------------------------------------------------------------------

def estimate_usd(model: str, system: str, users: List[str], out_tokens: int) -> Optional[float]:
    """The planned requests priced with cost.PRICES: the system prompt written to the cache once and read after."""
    p = price_for(model)
    if p is None:
        return None
    sys_t = len(system) // CHARS_PER_TOKEN
    usd = 0.0
    for i, u in enumerate(users):
        usd += cost_usd(model, len(u) // CHARS_PER_TOKEN, sys_t if i == 0 else 0, 0, sys_t if i else 0, out_tokens) or 0.0
    return usd


def month_judge_usd(ledger: Path, month: str) -> float:
    from .cost import month_sums        # PB-341: the current file from the last offset plus the month's archives
    return sum(usd for (_route, job, _token), usd in month_sums(ledger, month).items() if job == "judge")


def answer_usd(c) -> float:
    if str(c.model or "").startswith(PLAN_PAID):
        return 0.0
    return cost_usd(c.model, c.input_tokens, c.cache_write_5m, c.cache_write_1h, c.cache_read, c.output_tokens) or 0.0


# --- the run -----------------------------------------------------------------------------------------------------------

class Stop(BaseException):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind                         # "call" (SIGINT) or "switch" (SIGTERM)


def _on_signal(sig, _frame):
    raise Stop("call" if sig == signal.SIGINT else "switch")


def log_failure(e: BaseException, out=None) -> None:
    """One line to stderr (the app sends it to logs/judge.log): the error class and the code frames only. The message
    is left out because it can hold a piece of the transcript or of an AI answer."""
    frames = " < ".join("%s:%d %s" % (Path(f.filename).name, f.lineno, f.name)
                        for f in reversed(traceback.extract_tb(e.__traceback__)))
    print("judge failed: %s at %s" % (type(e).__name__, frames or "?"), file=out or sys.stderr, flush=True)


def mark(qpath: Path, slots: Slots, stem: str, why: str) -> dict:
    """A Privacy switch stopped the run (or it was turned off while the call waited): why off or analytics_off, the
    scores are never sent (judge.send false). A run that sent nothing gives its slot back."""
    d = read_quality(qpath)
    j = d.get("judge") or {}
    now = _now()
    if j.get("night"):                                  # PB-257: a night run never holds a slot
        slots = NoSlots()
    if not j.get("requests"):
        slots.put(stem, j.get("decided", ""), None, now)
        j["state"] = "not_eligible"
    elif j.get("state") in ("queued", "running"):
        j["state"] = "partial" if j.get("tips") else "failed"
        slots.put(stem, j.get("decided", ""), j["state"], now)
    j.update(why=why, send=False)
    write_quality(qpath, {"judge": j})
    return j


def fail(a, e: BaseException) -> dict:
    """The run broke before it could end by itself (a bug, a file it could not read): the call ends `failed`, never
    left without a final state, so CQ4 still sends its call_quality once. A run that sent nothing gives its slot back."""
    log_failure(e)
    rules = load_rules()
    el = rules["eligibility"]
    md = Path(a.md)
    stem = md.name[:-3] if md.name.endswith(".md") else md.stem
    qpath = call_layout.sidecar(md.parent / stem, ".quality.json")
    state_dir = Path(a.state_dir or os.path.dirname(os.environ.get("LT_AI_STATE", "")) or ".")
    slots = Slots(state_dir / Path(el.get("slots_file", "state/quality-slots.jsonl")).name, el)
    j = read_quality(qpath).get("judge") or {}
    if j.get("state") in FINAL_STATES:
        return j
    now = _now()
    j.update(state="failed", why="failed", error=type(e).__name__, send=False)
    j.setdefault("decided", _iso(now))
    if not j.get("night"):                              # PB-257: a night run never holds a slot
        slots.put(stem, j["decided"], "failed" if j.get("requests") else None, now)
    write_quality(qpath, {"judge": j})
    return j


def leftovers(lives: List[Path], state_dir: Path, now: Optional[_dt.datetime] = None, days: int = 14) -> List[dict]:
    """At launch: the recent calls whose quality file has no final state yet (the app quit while the call waited in
    its in-memory queue, or during a run). A run left `running` for over 30 minutes ends `failed` here; the others are
    returned ({"md", "ended"}, and minutes, type and brief when CQ2 kept them) for the app to queue again, and the
    judge's `expired` rule closes the ones older than expire_hours. `ended` is the call's end as CQ2 wrote it
    (call.ended), else the transcript's time."""
    now = now or _now()
    rules = load_rules()
    el = rules["eligibility"]
    night_cfg = rules["owner"].get("night") or {}
    slots = Slots(state_dir / Path(el.get("slots_file", "state/quality-slots.jsonl")).name, el)
    cutoff = (now - _dt.timedelta(days=days)).strftime("%Y-%m-%d")
    try:                                                # PB-257: the weekly line, never in the way of the queue
        from . import quality_weekly
        quality_weekly.weekly(lives, state_dir, now=now, rules=rules)
    except Exception as e:
        log_failure(e)
    out = []
    for live in lives:
        live = Path(live)
        dirs = [live]
        for p in (sorted(live.iterdir()) if live.is_dir() else []):
            if p.is_dir() and "." not in p.name and re.match(r"^\d{4}-\d{2}-\d{2}-", p.name) and p.name[:10] >= cutoff:
                dirs += [p, p / call_layout.WORK_DIR]
        for d in dirs:
            for q in (sorted(d.glob("*.quality.json")) if d.is_dir() else []):
                meta = call_layout.parse(q.name)
                if not meta or meta["date"] < cutoff:
                    continue
                stem = q.name[:-len(".quality.json")]
                md = call_layout.place(stem + ".md", d)
                d_q = read_quality(q)
                j = d_q.get("judge") or {}
                el_q = d_q.get("eligibility") or {}
                if j.get("state") in FINAL_STATES or (not j.get("state") and el_q.get("eligible") is False):
                    continue
                if not md.exists():
                    continue
                call = d_q.get("call") if isinstance(d_q.get("call"), dict) else {}
                ended = call.get("ended") or _iso(_dt.datetime.fromtimestamp(md.stat().st_mtime).astimezone())
                if j.get("state") == "queued" and j.get("queued_for") == "night" and not in_night(now, night_cfg) \
                        and not night_expired(ended, now, night_cfg):
                    continue                            # PB-257: waits for the night window (an over-age one expires)
                if j.get("state") == "running":
                    t = _parse(j.get("started") or j.get("decided"))
                    if t is None or (now - t).total_seconds() > 1800:
                        j.update(state="partial" if j.get("tips") else "failed", send=False)
                        j["why"] = j["state"]
                        if not j.get("night"):          # PB-257: a night run never holds a slot
                            slots.put(stem, j.get("decided", ""), j["state"], now)
                        write_quality(q, {"judge": j})
                    continue
                row = {"md": str(md), "ended": ended}
                if isinstance(call.get("minutes"), int) and not isinstance(call.get("minutes"), bool):
                    row["minutes"] = call["minutes"]        # CQ2 kept call_ended's facts: the same rules as at the end
                for k in ("type", "brief"):
                    if isinstance(call.get(k), str) and call[k]:
                        row[k] = call[k]
                out.append(row)
    return out


def run(a, provider=None, rules: Optional[dict] = None, now: Optional[_dt.datetime] = None,
        restore: bool = True) -> dict:
    rules = rules or load_rules()
    el, jr, rubric = rules["eligibility"], rules["judge"], rules["rubric"]
    md = Path(a.md)
    stem = md.name[:-3] if md.name.endswith(".md") else md.stem
    qpath = call_layout.sidecar(md.parent / stem, ".quality.json")
    state_dir = Path(a.state_dir or os.path.dirname(os.environ.get("LT_AI_STATE", "")) or ".")
    slots = Slots(state_dir / Path(el.get("slots_file", "state/quality-slots.jsonl")).name, el)
    if a.mark:
        return mark(qpath, slots, stem, a.mark)
    now = now or _now()
    prev = read_quality(qpath).get("judge") or {}
    # PB-257: the owner's calls (--owner, or a call already queued for the night) take rules/quality.yaml > owner
    night_cfg = rules.get("owner", {}).get("night") or {}
    night_job = prev.get("state") == "queued" and prev.get("queued_for") == "night"
    was_queued = night_job
    owner =bool(getattr(a, "owner", False)) or night_job
    if owner:
        el = owner_eligibility(el, rules.get("owner") or {})
    if night_job:
        if not in_night(now, night_cfg) and not night_expired(a.ended, now, night_cfg):
            return prev                                 # waits for the night window, nothing is written
        slots = NoSlots()
        # the call's own arguments kept at queue time (the leftovers row carries only minutes, type and brief)
        kept = prev.get("args") if isinstance(prev.get("args"), dict) else {}
        if a.call_type == "auto" and kept.get("call_type"):
            a.call_type = kept["call_type"]
        a.role = a.role or kept.get("role", "")
        a.app_tips = a.app_tips or kept.get("app_tips")
    resumed = prev.get("state") == "queued" and int(prev.get("stops", 0)) >= 1
    route = os.environ.get("LT_AI_ROUTE", "") or a.route or ""
    lines = load_call(md, a.me_label)
    tips_path = Path(a.app_tips) if a.app_tips else call_layout.sidecar(md.parent / stem, ".tips.jsonl")
    tip_recs = jl(tips_path) if tips_path.exists() else []
    decided = prev.get("decided") if resumed else _iso(now)
    # spec 4.5: no score leaves the Mac until the v1/v2 replay passed and judge.send_scores is turned on (strictly true)
    send_ok = jr.get("send_scores") is True

    def skip(why: str, give_back: bool = True) -> dict:
        j = dict(prev) if resumed else {}
        j.update(state="not_eligible" if not j.get("requests") else j.get("state", "failed"), why=why, decided=decided)
        if resumed and j.get("requests"):           # a restarted run that sent requests keeps its slot (spec 6)
            j["state"] = "partial" if j.get("tips") else "failed"
            j["send"] = send_ok and why not in APP_EARLY  # a Privacy switch turned off: no scores are sent
            if not send_ok:
                j["send_held"] = "not_validated"
            slots.put(stem, decided, j["state"], now)
        elif give_back:
            slots.put(stem, decided, None, now)
        sec = {"judge": j}
        if not resumed:
            sec["eligibility"] = {"eligible": False, "why": why, "rule": "quality.yaml schema {}".format(rules["schema"]),
                                  "decided": decided, "facts": facts}
        write_quality(qpath, sec)
        return j

    def queue_night(why: str) -> dict:
        """PB-257: a capped owner call waits for the night; it holds no slot and is not final (CQ4 waits)."""
        if was_queued:
            return prev
        j = {"state": "queued", "why": why, "queued_for": "night", "decided": decided,
             "args": {"call_type": a.call_type, "role": a.role or "", "app_tips": str(a.app_tips) if a.app_tips else ""}}
        write_quality(qpath, {"judge": j, "eligibility": {
            "eligible": True, "why": why, "rule": "quality.yaml schema {}".format(rules["schema"]), "decided": decided,
            "facts": facts}})
        return j

    # PB-257: a rehearsal is never judged and never takes the slot of the real call, whatever type the app sent
    facts = call_facts(md, lines, tip_recs, a.minutes, a.brief, "rehearsal" if is_rehearsal(md) else a.type)
    ended = _parse(a.ended) if a.ended else None
    expire_h = float(night_cfg.get("expire_hours", 72) if night_job else el.get("expire_hours", 24))
    if ended and (now - ended).total_seconds() > expire_h * 3600:
        return skip("expired")
    app_why = a.app_why if a.app_why in APP_WHY else None
    if app_why in APP_EARLY:
        return skip(app_why)
    capped = None
    if not resumed:
        why = call_rule(facts, el)
        if why:
            return skip(why, give_back=False)
        capped = slots.caps(now, stem, el)
        if capped and not owner:
            return skip(capped, give_back=False)
        if capped and not in_night(now, night_cfg):
            return queue_night(capped)
        if capped:                                      # capped inside the night window: a night run right away
            night_job, slots = True, NoSlots()
    if app_why:
        return skip(app_why)
    if route in (el.get("skip_routes") or ["local"]):           # a pin the app missed: never the model on this Mac
        return skip("local_route")

    # the plan: tips not scored yet, the system prompt of the call type, the model for this route
    done_uids = {t.get("uid") for t in (prev.get("tips") or [])} if resumed else set()
    max_tips = int(jr.get("max_tips", 20))
    items = [it for it in judged_items(tip_recs, lines, max_tips) if it["uid"] not in done_uids]
    min_tips = int(el.get("min_tips_shown", 3))
    if not resumed and len(items) < min_tips:
        return skip("few_tips")                                 # rule 6 for the judged kinds (tip, fact, answer)
    model = (jr.get("models") or {}).get("api", "claude-sonnet-5-5")
    real_model = provider.describe(model)["model"] if hasattr(provider, "describe") else model
    system = system_v2(a.call_type, a.role)
    out_t = int(jr.get("max_output_tokens", 300))
    budget = dict(jr.get("budget") or {})
    if owner:                                           # PB-257: the owner's month cap and, at night, the night caps
        budget["per_month_usd"] = night_cfg.get("per_month_usd", budget.get("per_month_usd", 1.0))
    if night_job:
        budget["per_call_usd"] = night_cfg.get("per_call_usd", budget.get("per_call_usd", 0.15))
    per_call = float(budget.get("per_call_usd", 0.15)) - (float(prev.get("cost_usd") or 0.0) if resumed else 0.0)
    month = now.strftime("%Y-%m")
    ledger = state_dir / "spend-ledger.jsonl"
    month_left = float(budget.get("per_month_usd", 1.0)) - month_judge_usd(ledger, month)
    night_key = now.astimezone().strftime("%Y-%m-%d")
    night_log = state_dir / Path(night_cfg.get("log_file", "state/quality-night.jsonl")).name
    per_night = float(night_cfg.get("per_night_usd", 1.0))
    night_left = per_night - night_spent(night_log, night_key) if night_job else float("inf")
    metered = route in METERED or (not route and not str(real_model).startswith(PLAN_PAID))
    missed_cfg = jr.get("missed") or {}
    do_missed = bool(missed_cfg.get("enabled", True)) and not (resumed and "missed" in prev)
    missed_sys = MISSED_SYSTEM.format(n=int(missed_cfg.get("max", 5)), needs=", ".join(missed_cfg.get("needs") or ["other"]))
    missed_u = missed_user(lines, shown_times(tip_recs), int(missed_cfg.get("max_chars", 24000))) if do_missed else ""
    users = [tip_user(lines, it) for it in items]
    est = None
    if metered:
        est = estimate_usd(real_model, system, users, out_t)
        if est is None:
            return skip("budget")                               # an unpriced model: the judge does not run
        cap = min(per_call, month_left, night_left)
        if do_missed:
            m_est = estimate_usd(real_model, missed_sys, [missed_u], out_t * 2) or 0.0
            if est + m_est > cap:
                do_missed = False                               # the missed-moments pass goes first
            else:
                est += m_est
        floor = min_tips if not resumed else 1
        while len(items) > floor and est > cap:                 # fewer tips, evenly, until it fits
            items = sample_even(items, len(items) - 1)
            users = [tip_user(lines, it) for it in items]
            est = estimate_usd(real_model, system, users, out_t)
        if est > cap and night_job and not resumed and night_left < min(per_call, month_left):
            return queue_night(capped or "day_cap")             # PB-257: tonight's cap is spent, the next night
        if est > cap:
            return skip("budget")                               # not even min_tips_shown tips fit the cap
    if not items and not do_missed:
        return skip("few_tips")

    # the run
    j = dict(prev) if resumed else {}
    j.update(state="running", why="judged", decided=decided, route=route or None, rubric="v2",
             started=_iso(now), estimate_usd=round(est, 4) if est is not None else None, send=send_ok)
    if not send_ok:
        j["send_held"] = "not_validated"                # the scores stay in quality.json on this Mac (spec 4.5)
    if night_job:
        j.update(queued_for="night", night=night_key)   # PB-257: no slot, the night budget
    j.setdefault("tips", [])
    j.setdefault("requests", 0)
    j.setdefault("cost_usd", 0.0)
    j.setdefault("tokens_in", 0)
    j.setdefault("tokens_out", 0)
    slots.put(stem, decided, "running", now)
    write_quality(qpath, {"judge": j, **({} if resumed else {"eligibility": {
        "eligible": True, "why": "judged", "rule": "quality.yaml schema {}".format(rules["schema"]), "decided": decided,
        "facts": facts}})})
    spent = 0.0
    cap_hit = False
    route_out = None                                    # the route failed: the run ends, not retried (spec 7)
    err_streak = 0
    t0 = _dt.datetime.now()
    old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in old:
        signal.signal(s, _on_signal)
    stop = None
    try:
        for it, user in zip(items, users):
            c = provider.complete(model=model, system=[{"text": system, "cache": True}], user=user, max_tokens=out_t,
                                  cache_ttl="5m")
            j["requests"] += 1
            if _route_mismatch(c, route):
                j.update(error="route_mismatch", send=False)
                break
            usd = answer_usd(c) if metered else 0.0
            spent += usd
            j["cost_usd"] = round(float(j["cost_usd"]) + usd, 6)
            j["tokens_in"] += int(c.input_tokens or 0) + int(c.cache_read or 0)
            j["tokens_out"] += int(c.output_tokens or 0)
            j["provider"], j["model"] = getattr(c, "route", route), c.model
            v = None if c.error else parse_v2(c.text, rubric)
            if v is not None:
                lag = min(max(0, int(it["at_s"] - it["src_s"])), LAG_CAP_S)
                j["tips"].append(dict(uid=it["uid"], kind=it["kind"], at=_hms(it["at_s"]), lag_s=lag, **v))
            else:
                j["errors"] = int(j.get("errors", 0)) + 1
            err_streak = err_streak + 1 if c.error else 0
            if c.error and (out_reason(route, c.error) or err_streak >= 2):
                route_out = out_reason(route, c.error) or "errors"
                j["stopped_by"] = "route"
                j["route_error"] = route_out
            write_quality(qpath, {"judge": j})
            if route_out:
                break
            if metered and (spent >= per_call or spent >= month_left or spent >= night_left):
                cap_hit = True
                break
        if do_missed and not cap_hit and not route_out and not j.get("error"):
            c = provider.complete(model=model, system=[{"text": missed_sys, "cache": False}], user=missed_u,
                                  max_tokens=out_t * 2, cache_ttl="5m")
            j["requests"] += 1
            if _route_mismatch(c, route):
                j.update(error="route_mismatch", send=False)
            else:
                usd = answer_usd(c) if metered else 0.0
                j["cost_usd"] = round(float(j["cost_usd"]) + usd, 6)
                m = None if c.error else parse_missed(c.text, missed_cfg.get("needs") or ["other"],
                                                      int(missed_cfg.get("max", 5)))
                j["missed"] = m if m is not None else {"error": True}
    except Stop as e:
        stop = e.kind
    except Exception as e:                              # a bug or an odd answer: end the run failed, never left running
        j["error"] = type(e).__name__
        log_failure(e)
    finally:
        for s in old:                                   # a late signal can no longer break the final write
            signal.signal(s, signal.SIG_IGN)
    j["seconds"] = int((_dt.datetime.now() - t0).total_seconds()) + int(prev.get("seconds", 0) if resumed else 0)
    j["tips_judged"] = len(j["tips"])
    j["summary"] = summary(j["tips"])
    if stop == "call":
        j["stops"] = int(j.get("stops", 0)) + 1
    if stop == "call" and j["stops"] == 1:
        j["state"] = "queued"                    # a call started: back to the queue once, the slot is kept
    else:
        clean = not stop and not cap_hit and not j.get("error") and not j.get("errors")
        j["state"] = "done" if clean else ("partial" if j["tips"] and not j.get("error") else "failed")
        j["why"] = {"done": "judged"}.get(j["state"], j["state"])
        if stop == "switch" or j.get("error"):
            j["send"] = False                    # a switch turned off or another route answered: nothing is sent
        if cap_hit:
            j["stopped_by"] = "budget"
    slots.put(stem, decided, j["state"], now)
    write_quality(qpath, {"judge": j})
    if night_job:
        log_night(night_log, {"night": night_key, "at": _iso(now), "stem": stem, "state": j["state"],
                              "requests": int(j["requests"]) - int(prev.get("requests", 0) if resumed else 0),
                              "usd": round(float(j["cost_usd"]) - (float(prev.get("cost_usd") or 0.0) if resumed else 0.0), 6),
                              "estimate_usd": round(est, 4) if est is not None else None,
                              "cap_usd": per_night})
    if restore:                                         # main() keeps them ignored until the process ends
        for s, h in old.items():
            signal.signal(s, h)
    return j


def _route_mismatch(c, route: str) -> bool:
    """The answer came from another route than the pinned one (a switch the pin missed): the run is not sent."""
    return bool(route) and (getattr(c, "route", route) != route or bool(getattr(c, "switched_from", None)))


def main(argv=None, provider=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote selective judge v2 (PB-92)")
    ap.add_argument("--md", type=Path, help="the call transcript (required unless --leftover)")
    ap.add_argument("--app-tips", type=Path, help="the app's tips file (default: <stem>.tips.jsonl)")
    ap.add_argument("--me-label", default="Me")
    ap.add_argument("--minutes", type=int)
    ap.add_argument("--brief", default="none", help="call_ended.brief: none, chosen, auto, late")
    ap.add_argument("--type", default="general", help="call_type of rules/analytics.yaml")
    ap.add_argument("--call-type", default="auto", choices=["auto", "presentation", "interview"])
    ap.add_argument("--role", default="")
    ap.add_argument("--app-why", default="", help="the first failing app rule (1, 2, 12 to 15), empty when all pass")
    ap.add_argument("--ended", default="", help="when the call ended (ISO time), for expire_hours")
    ap.add_argument("--state-dir", default="", help="the app's state folder (default: next to LT_AI_STATE)")
    ap.add_argument("--route", default="", help="the planned route when LT_AI_ROUTE is not set (tests)")
    ap.add_argument("--owner", action="store_true",
                    help="PB-257: the owner's Mac (every call over 5 minutes, capped calls wait for the night)")
    ap.add_argument("--mark", default="", choices=["", "off", "analytics_off"], help="a Privacy switch stopped the run")
    ap.add_argument("--leftover", nargs="*", type=Path, default=None,
                    help="live folders: print the recent calls with no final quality state (at launch)")
    a = ap.parse_args(argv)
    if a.leftover is not None:
        state_dir = Path(a.state_dir or os.path.dirname(os.environ.get("LT_AI_STATE", "")) or ".")
        print(json.dumps(leftovers(a.leftover, state_dir)))
        return 0
    if a.md is None:
        ap.error("--md is required")
    orig = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in orig:                                      # a stop before the run's own loop is handled the same way
        signal.signal(s, _on_signal)
    try:
        if provider is None and not a.mark:
            from .routing import provider_from_env
            provider = provider_from_env(job="after", background=False)
        j = run(a, provider, restore=False)
        print(json.dumps({"state": j.get("state"), "why": j.get("why"), "tips": len(j.get("tips") or [])}))
        # PB-257: a call waiting for the night is not requeued by the app (the night pass reads it again)
        waits = j.get("queued_for") == "night" and not j.get("stops")
        return REQUEUE_EXIT if j.get("state") == "queued" and not waits else 0
    except Stop as e:                                   # before any request: a call goes back to the queue once
        return REQUEUE_EXIT if e.kind == "call" else 0
    except Exception as e:                              # never left without a final state (CQ4 waits for one)
        for s in orig:
            signal.signal(s, signal.SIG_IGN)
        try:
            fail(a, e)
        except Exception as e2:
            log_failure(e2)
        return 1
    finally:
        for s, h in orig.items():                       # the file is final: a late signal changes nothing now
            signal.signal(s, h)


if __name__ == "__main__":
    sys.exit(main())
