"""PB-91 (CQ2 of docs/specs/PB-90-cq1-call-quality.md, section 5): the local quality numbers of one call, from the
call's own files, with no model and no network. They are the "before" numbers for the live tips work: how late the
tips came (lag p50 and p90), how often a topic came back (repeats), what the PM did with the tips (adoption) and the
questions to the PM (asks). PB-257: with --said (the app passes it) it also asks the built-in bge-m3 server on 127.0.0.1 which tips the PM
said within 60 s (local.said, used_any); nothing leaves the Mac and a server that is down leaves said_status unavailable.

    python -m livetips_m0.quality --md <call>.app.md            # prints {"call": ..., "local": ...}
    python -m livetips_m0.quality --md <call>.app.md --write    # also merges them into <call>.app.quality.json

Inputs, all next to the transcript (CallLayout sidecars): the transcript (lines, the other side's lines, PB-104 muted
spans), `.tips.jsonl` (cards, retractions, situation rows with asks), `.inbox.jsonl` (the PM's typed questions,
HELP NOW and ratings as tip_feedback settings, the last per card wins) and `.actions.jsonl` (hide and pin in the tips
window, PB-91). The same files give the same numbers, so a saved call or a replayed one is measured the same way.
Thresholds: rules/quality.yaml > local; topic sameness: rules/diet.yaml > topic_similarity_min (as the engine).

What each number covers (the notes that rules/quality.yaml > local leaves to this file):
- tips_shown, by_kind and lag_* cover every shown card (tips_shown equals call_ended.tips).
- tip_lag_* and repeats cover only tip, fact and answer: not an answer to a typed question, not HELP NOW's answer, not
  a tip without a uid and not the wrap-up (uid wrap<src>). Fact cards can come without a uid, so they are read from
  the tips file directly, as livetips_m0.report. A retracted card still counts. This is the baseline for the live
  tips work.
- Shown time is the card's first row, the streamed gist when there is one, as the window keeps it.
- Repeats use the engine's topic sameness (rules/diet.yaml > topic_similarity_min).
- Adoption reads the inbox (ratings, the last per card) and .actions.jsonl (hide and pin, written by the tips window:
  a short hash of every card id, never the text).
- asks are questions to the PM, from the situation rows (asks_open and asks_muted from the last one, as the call
  page; call_ended.asks is the same count, PB-177). typed is the PM's own typed questions (the ask_typed events):
  the inbox lines the engine takes as an ask or a find, without the app's "refresh context", the old "off topic" and Shorter, which is counted as shorter
  (request_kind, checked against live.py).
- With --write it merges format_version, rules_version, app_version, call and local into the quality file; the
  sections other steps own (eligibility, judge, sent) are kept as they are. It writes no eligibility, so main's
  CallQualityEvents (PB-93) does not count the file as final and sends no call_quality for it yet.
"""
import argparse
import datetime as _dt
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from . import call_layout
from .report import jl, pct
from .situation import WORD
from .transcript import load_call, hms_to_s, muted_spans

RULES = Path(__file__).resolve().parents[3] / "rules"
FORMAT_VERSION = 1
NOT_CARDS = {"retract", "context_reset", "notice"}          # AnalyticsTracker.notCards: not a card the PM saw
# rules/analytics.yaml > values > tip_shown.kind, used when the catalog cannot be read (never an empty list: 0 tips)
SHOWN_KINDS = {"tip", "answer", "agenda", "coach_money", "coach_question", "commitment_done", "decision_conflict",
               "interviewer_clarify", "observer_question", "presentation_qa", "risk", "speech", "wrapup",
               "agreement_mismatch"}
TIP_KINDS = ("tip", "fact", "answer")       # judge.shown_tip: the tips the engine offers by itself from a trigger line
VERDICTS = ("used", "partly", "not_useful")
DAY = 86400
STORAGE_MODES = ("local", "server", "server_copy")     # rules/analytics.yaml > enums > storage_mode
DEFAULT_STORAGE_MODE = "local"                          # M1 is the only mode the app has until the server modes ship


_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)     # the C loader reads the catalog in ms, not half a second


def _y(root: Path, name: str) -> dict:
    p = root / name
    return (yaml.load(p.read_text(encoding="utf-8"), Loader=_LOADER) or {}) if p.exists() else {}


def load_rules(root: Path = RULES) -> dict:
    """The few numbers this module needs, with the defaults of rules/quality.yaml when a file is missing."""
    q = _y(root, "quality.yaml").get("local") or {}
    cat = _y(root, "analytics.yaml")
    kinds = ((cat.get("values") or {}).get("tip_shown.kind")) or []
    version = (root / "VERSION").read_text(encoding="utf-8").strip() if (root / "VERSION").exists() else ""
    said_cfg = dict(SAID_DEFAULTS, **(q.get("said") or {}))
    return {"lag_cap_s": int(q.get("lag_cap_s", 600)), "late_lag_s": int(q.get("late_lag_s", 20)),
            "topic_sim": float(_y(root, "diet.yaml").get("topic_similarity_min", 0.5)),
            "shown_kinds": (set(kinds) - NOT_CARDS) or set(SHOWN_KINDS), "rules_version": version, "said": said_cfg}


# PB-257: rules/quality.yaml > local.said, used when the file has no such block
SAID_DEFAULTS = {"enabled": True, "window_s": 60, "min_similarity": 0.75, "timeout_s": 30, "port": 11435}


def _secs(v) -> Optional[float]:
    try:
        return hms_to_s(str(v)[:8])
    except (ValueError, AttributeError):
        return None


def _lag(src, at, cap: int) -> Optional[int]:
    """Shown time (the first time the card was on screen, see first_shown) minus trigger line time in whole seconds
    (over midnight too), capped; None when unknown."""
    a, s = _secs(at), _secs(src)
    if a is None or s is None:
        return None
    d = a - s
    if d < -DAY / 2:
        d += DAY
    if d < 0:
        return None
    return int(min(d, cap))


def first_shown(recs: List[dict]) -> Dict[str, str]:
    """uid -> the time the PM first saw the card. The engine streams the gist first (engine._show_early: a partial
    row with the uid and its own `at`), the full tip replaces it under the same uid later, and the window keeps the
    card's first time (feed.js put: the earlier `at`). So: the first row of the uid in file order (not the smallest
    time, a call can go over midnight) with a readable `at` (or, on a partial row, `t`: the window reads at or t)."""
    out: Dict[str, str] = {}
    for r in recs:
        uid = r.get("uid")
        if not uid or r.get("kind") in NOT_CARDS or uid in out:
            continue
        at = r.get("at") or (r.get("t") if r.get("partial") else None)   # a full row without `at`: no lag, as before
        if _secs(at) is not None:
            out[uid] = at
    return out


def card_lag(c: dict, first: Dict[str, str], cap: int) -> Optional[int]:
    """Lag of one card to the moment it was first shown (its partial gist when there was one); the card's own `at`
    when that gives no lag (a first time before the trigger line)."""
    lag = _lag(c.get("src"), first.get(c.get("uid")), cap) if c.get("uid") in first else None
    return lag if lag is not None else _lag(c.get("src"), c.get("at"), cap)


def shown_cards(recs: List[dict], kinds: set) -> List[dict]:
    """Cards the PM saw, once per uid, in file order (the rule of AnalyticsTracker.tipLine, so the count equals
    call_ended.tips): not partial, a kind of the catalog's tip_shown list, a uid. A card retracted later still counts."""
    seen, out = set(), []
    for r in recs:
        kind, uid = r.get("kind"), r.get("uid")
        # PB-119 review r8: a HELP NOW card and its update ("sos...") are left out, as tipLine does (Analytics.shownTipUid)
        if r.get("partial") or not uid or str(uid).startswith("sos") or kind not in kinds or uid in seen:
            continue
        seen.add(uid)
        out.append(r)
    return out


def is_help_now(r: dict) -> bool:
    """HELP NOW's answer as engine.request_item writes it: a red tip of the app's engine with no uid (every tip the
    engine gives from a line has one, engine.tip_item) or, PB-119, the uid sos<line>-<ms> of an answer card and the
    model's answer that replaced it. Its trigger time is the press, not a line. A tip the skill writes (engine skill)
    may have no uid and stays a tip."""
    uid = str(r.get("uid") or "")
    return r.get("kind") == "tip" and (not uid or uid.startswith("sos")) and r.get("engine") == "app" \
        and r.get("level") == "red"


def is_wrap_up(r: dict) -> bool:
    """The wrap-up as engine._run_wrap writes it (from the timer or a typed "how do we wrap up"): an app tip with the
    uid wrap<src>. Not by its trigger: timer_checkpoint is a trigger of rules/triggers.yaml an ordinary tip can carry,
    and the engine's tips from a line have uids h<line>-<ms>."""
    return r.get("engine") == "app" and str(r.get("uid") or "").startswith("wrap")


def tip_cards(recs: List[dict]) -> List[dict]:
    """The tips the engine offered by itself from a trigger line (the filter of judge.shown_tip and report.skill_tips):
    tip, fact or answer, not an answer to a typed question, not the wrap-up, not partial (a card without a trigger
    line has no lag but still has a topic for repeats). Fact cards carry no uid and no catalog kind, so this does not go through
    shown_cards: once per uid when there is one, otherwise once per identical row. A card retracted later still counts
    (as report.skill_tips)."""
    seen, out = set(), []
    for r in recs:
        if r.get("kind") not in TIP_KINDS or r.get("q") or r.get("partial"):
            continue
        if is_help_now(r) or is_wrap_up(r):
            continue
        key = ("uid", r["uid"]) if r.get("uid") else (r.get("kind"), r.get("src"), r.get("at"), r.get("gist"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _words(s: str) -> set:
    return set(WORD.findall(s.lower()))


def _jac(x: set, y: set) -> float:
    """situation.jaccard on word sets made once per card (the engine's topic sameness)."""
    return len(x & y) / len(x | y) if x and y else 0.0


def repeats(cards: List[dict], sim: float) -> dict:
    """Topics of the engine's own tips and how often one came back. A card with a topic joins the first earlier group whose topic is the
    same for the engine (token Jaccard at or above topic_similarity_min) or whose gist is identical; otherwise it
    starts a new group. repeats = cards that joined a group."""
    groups: List[List[tuple]] = []
    for c in cards:
        topic, gist = str(c.get("topic") or "").strip(), str(c.get("gist") or "").strip()
        if not topic:
            continue
        me = (_words(topic), gist)
        for g in groups:
            if any(_jac(me[0], w) >= sim or (gist and gist == og) for w, og in g):
                g.append(me)
                break
        else:
            groups.append([me])
    n = len(groups)
    rep = sum(len(g) - 1 for g in groups)
    return {"topics": n, "repeats": rep, "repeats_per_topic": round(rep / n, 2) if n else 0.0,
            "max_per_topic": max((len(g) for g in groups), default=0)}


def asks(recs: List[dict]) -> dict:
    """Questions to the PM from the situation rows (asks; an "update" is a turn, not a question). asks: distinct
    questions over the call; asks_open and asks_muted: the last row, as the call page shows it (PB-104 OpenAsks: an
    ask from a muted span is not heard, never open)."""
    rows = [r for r in recs if r.get("kind") == "situation" and isinstance(r.get("asks"), list)]
    seen = set()
    for r in rows:
        for a in r["asks"]:
            if isinstance(a, dict) and a.get("type") != "update" and str(a.get("what") or "").strip():
                seen.add(" ".join(str(a["what"]).lower().split()))
    last = [a for a in (rows[-1]["asks"] if rows else []) if isinstance(a, dict) and a.get("type") != "update"
            and str(a.get("what") or "").strip()]
    return {"asks": len(seen), "asks_open": sum(1 for a in last if a.get("unheard") is not True),
            "asks_muted": sum(1 for a in last if a.get("unheard") is True)}


SHORTER = "shorter:"        # Prompter "shorter": the window asks the engine for a shorter card, the PM typed nothing


def request_kind(text: str) -> str:
    """What one inbox text line is, by the rules of live.handle_request (the engine) plus the window's Shorter:
    sos (HELP NOW), refresh (the app or the window reloads the context), off_topic (the old Not this topic button,
    nothing for the engine), shorter, typed (a question the PM typed: an ask or a find, what the window's ask action
    writes and ask_typed counts), or "" for a line the engine drops. tests/test_quality_pb91.py checks it
    against live.handle_request."""
    low = str(text or "").strip().lower()
    if not low or (low.startswith("find:") and not low[5:].strip()):
        return ""
    if low == "sos":
        return "sos"
    if low == "refresh context":
        return "refresh"
    if low == "off topic":
        return "off_topic"
    if low.startswith(SHORTER):
        return "shorter"
    return "typed"


def ratings(inbox: List[dict]) -> Dict[str, str]:
    """card key -> verdict: tip_feedback settings, 'verdict|card key[|r=..][|c=..]', the last per card wins (as the
    engine and CallSyncCore.analysis)."""
    verdicts: Dict[str, str] = {}
    for o in inbox:
        if o.get("kind") != "setting" or o.get("key") != "tip_feedback":
            continue
        verdict, sep, rest = str(o.get("value") or "").partition("|")
        if not sep or verdict not in VERDICTS:
            continue
        for mark in ("|c=", "|r="):
            i = rest.rfind(mark)
            if i >= 0:
                rest = rest[:i]
        verdicts.pop(rest, None)
        verdicts[rest] = verdict
    return verdicts


def adoption(inbox: List[dict], actions: List[dict]) -> dict:
    """What the PM did with the tips. Ratings: `ratings` (the last per card wins); Said is a 'used'. Typed questions,
    HELP NOW and Shorter: the inbox's text lines by request_kind (the app's own lines are not the PM's questions).
    Hidden and pinned: .actions.jsonl, a card counts once; a pin taken back does not count."""
    verdicts = ratings(inbox)
    typed = help_now = shorter = 0
    for o in inbox:
        if o.get("kind") is None:
            what = request_kind(o.get("text"))
            if what == "sos":
                help_now += 1
            elif what == "shorter":
                shorter += 1
            elif what == "typed":
                typed += 1
    hidden, pins = set(), {}
    for a in actions:
        card = str(a.get("id") or "")
        if not card:
            continue
        if a.get("action") == "hide":
            hidden.add(card)
        elif a.get("action") == "pin":
            pins[card] = a.get("on") is not False
    v = list(verdicts.values())
    return {"rated": len(v), "used": v.count("used"), "partly": v.count("partly"), "not_useful": v.count("not_useful"),
            "pinned": sum(1 for on in pins.values() if on), "hidden": len(hidden), "typed": typed, "help_now": help_now,
            "shorter": shorter}


def _card_key(kind, at) -> tuple:
    return (str(kind or ""), str(at or "")[:8])


def rated_tips(recs: List[dict], verdicts: Dict[str, str]) -> set:
    """PB-257 r1: indexes into tip_cards(recs) of the engine's tips the PM rated used. The window's key is
    'card|t|gist' (tips.js cardKey): `card` is empty for the engine's tips, `t` is the row the window showed last
    (the partial gist or the full tip, feed.js put), so a rating is joined to a tip card by any time its uid had, the
    gist prefix breaking a tie. A rating on another card (an answer to a typed question, a risk) is not a tip card."""
    cards = tip_cards(recs)
    times: List[set] = []
    for c in cards:
        uid = c.get("uid")
        rows = [r for r in recs if uid and r.get("uid") == uid] or [c]
        times.append({str(r.get(k) or "")[:8] for r in rows for k in ("t", "at") if r.get(k)})
    last: Dict[int, str] = {}                           # the last verdict per tip card wins (gist and full tip: 2 keys)
    for key, verdict in verdicts.items():               # ratings() keeps the order of the last rating per key
        parts = key.split("|", 2) + ["", ""]
        t, gist = parts[1][:8], parts[2].strip()
        hits = [i for i, ts in enumerate(times) if t and t in ts]
        if len(hits) > 1 and gist:
            hits = [i for i in hits if str(cards[i].get("gist") or "").strip()[:len(gist)] == gist] or hits[:1]
        if hits:
            last.pop(hits[0], None)
            last[hits[0]] = verdict
    return {i for i, v in last.items() if v == "used"}


def said(recs: List[dict], lines, embed, cfg: dict) -> dict:
    """PB-257: the engine's own tips (tip_cards) the PM said: a line of the PM within window_s after the card was first
    shown whose bge-m3 cosine with the tip's phrase or gist is at least min_similarity. One batch request to `embed`
    (texts -> vectors, None when the server is down). said_keys: (kind, shown time) of each said card, no text."""
    status, hits = _said_hits(recs, lines, embed, cfg)
    cards = tip_cards(recs)
    keys = [list(_card_key(cards[i].get("kind"), cards[i].get("at"))) for i in hits]
    return {"said": None if status != "ok" else len(hits), "said_status": status, "said_keys": keys}


def _said_hits(recs: List[dict], lines, embed, cfg: dict):
    """(said_status, indexes into tip_cards(recs) of the said tips): the same identity as rated_tips."""
    from .topic_meaning import _cos                     # PB-139's cosine, the same vectors as the moved-on check
    window = float(cfg.get("window_s", 60))
    first = first_shown(recs)
    pm = [(ln.t_s, ln.text.strip()) for ln in lines if ln.speaker == "me" and ln.text.strip()]
    pairs = []                                          # (tip card index, tip texts, PM lines in the window)
    for i, c in enumerate(tip_cards(recs)):
        at = _secs(first.get(c.get("uid")) or c.get("at"))
        texts = [t for t in (str(c.get("phrase") or "").strip(), str(c.get("gist") or "").strip()) if t]
        if at is None or not texts:
            continue
        near = [t for s, t in pm if 0 <= (s - at) % DAY <= window]
        if near:
            pairs.append((i, texts, near))
    if not pairs:
        return "ok", []
    uniq = sorted({t for _, a, b in pairs for t in a + b})
    vecs = embed(uniq)
    if not vecs or len(vecs) != len(uniq):
        return "unavailable", []
    vec = dict(zip(uniq, vecs))
    return "ok", [i for i, texts, near in pairs
                  if max(_cos(vec[a], vec[b]) for a in texts for b in near) >= float(cfg.get("min_similarity", 0.75))]


def loopback_embed(cfg: dict):
    """The built-in bge-m3 server (topic_meaning.loopback_embedder: 127.0.0.1 only, None when it is down or slow)."""
    from .topic_meaning import loopback_embedder
    return loopback_embedder(int(cfg.get("port", 11435)), float(cfg.get("timeout_s", 30)))


def call_numbers(md: Path, me_label: str) -> dict:
    """lines, the other side's lines, muted seconds (an open span ends at the last line) and the span of the
    transcript in minutes (used when the app does not pass the call's own minutes)."""
    lines = load_call(md, me_label) if md.exists() else []
    text = md.read_text(encoding="utf-8", errors="replace") if md.exists() else ""
    times = [ln.t_s for ln in lines]
    end = times[-1] if times else None         # the last line in file order (a call over midnight: not the max)
    muted = 0
    for a, b in muted_spans(text):
        s, e = _secs(a), _secs(b) if b else end
        if s is not None and e is not None:
            d = e - s
            if d < -DAY / 2:                    # over midnight
                d += DAY
            muted += int(max(d, 0))             # an open span after the last line: 0, never almost a day
    span = 0
    if times:
        d = times[-1] - times[0]                # first to last line in file order
        if d < -DAY / 2:                        # over midnight
            d += DAY
        span = int(max(d, 0) // 60)
    return {"lines": len(lines), "other_lines": sum(1 for ln in lines if ln.speaker != "me"), "muted_s": muted,
            "span_min": span}


def compute(md: Path, tips: Optional[Path] = None, inbox: Optional[Path] = None, actions: Optional[Path] = None,
            me_label: str = "Me", rules: Optional[dict] = None, embed=None) -> dict:
    """{"call": {...}, "local": {...}} of one call. Pure: files in, numbers out. `embed` (PB-257, texts -> vectors):
    the said check; without it no server is asked and said_status is not_checked."""
    r = rules or load_rules()
    md = Path(md)
    tips = Path(tips) if tips else call_layout.sidecar_of(md, ".tips.jsonl")
    inbox = Path(inbox) if inbox else call_layout.sidecar_of(md, ".inbox.jsonl")
    actions = Path(actions) if actions else call_layout.sidecar_of(md, ".actions.jsonl")
    recs = jl(tips)
    cards = shown_cards(recs, r["shown_kinds"])
    retracted = {x.get("uid") for x in recs if x.get("kind") == "retract" and x.get("uid")}
    by_kind: Dict[str, int] = {}
    for c in cards:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    local = {"tips_shown": len(cards), "by_kind": dict(sorted(by_kind.items())),
             "retracted": sum(1 for c in cards if c["uid"] in retracted)}
    # lag_*: every shown card (the spec, equal to call_ended's scope); tip_lag_*: only the tips the engine offered from
    # a trigger line (tip, fact, answer, not an answer to a typed question). The speech, wrap-up and similar cards carry
    # their own shown time as the trigger, so they would pull the all-cards numbers down: tip_lag_* is the baseline.
    # Both count to the moment the PM first saw the card (first_shown: the streamed gist), not to the full tip.
    tips_only = tip_cards(recs)
    first = first_shown(recs)
    for prefix, group in (("", cards), ("tip_", tips_only)):
        lags = [x for x in (card_lag(c, first, r["lag_cap_s"]) for c in group) if x is not None]
        p50, p90 = pct(lags, .5), pct(lags, .9)
        local.update({prefix + "lag_n": len(lags), prefix + "lag_p50_s": None if p50 is None else int(round(p50)),
                      prefix + "lag_p90_s": None if p90 is None else int(round(p90)),
                      prefix + "late": sum(1 for x in lags if x > r["late_lag_s"])})
    local.update(repeats(tips_only, r["topic_sim"]))
    inbox_rows = jl(inbox)
    local.update(adoption(inbox_rows, jl(actions)))
    local.update(asks(recs))
    # PB-257: used_any = the engine's tips the PM rated used or said (local.used stays the ratings alone)
    local["tip_cards"] = len(tips_only)
    status, hits = "not_checked", []
    if embed is not None and r["said"].get("enabled", True) and md.exists():
        status, hits = _said_hits(recs, load_call(md, me_label), embed, r["said"])
    # one identity for both sides (the index of the tip card), so a tip rated used and said counts once and a rating
    # on another card never counts: used_any <= tip_cards (review r1)
    keys = [list(_card_key(tips_only[i].get("kind"), tips_only[i].get("at"))) for i in hits]
    local.update(said=len(hits) if status == "ok" else None, said_status=status, said_keys=keys,  # kind and time, no text
                 used_any=len(rated_tips(recs, ratings(inbox_rows)) | set(hits)))
    return {"call": call_numbers(md, me_label), "local": local}


def write(path: Path, sections: dict) -> Path:
    """Merges `sections` into the quality file: the sections other steps own (eligibility, judge, sent) stay as they
    are. Atomic: a temp file in the same folder, then a rename."""
    path = Path(path)
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(old, dict):
            old = {}
    except (OSError, ValueError):
        old = {}
    old.update(sections)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".quality-", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(old, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        call_layout.replace_service(tmp, path)          # G8: the M3 copy's file is read-only on Windows
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--md", type=Path, required=True, help="the call's transcript (<stem>.app.md)")
    ap.add_argument("--tips", type=Path, help="the tips file (default: the transcript's .tips.jsonl sidecar)")
    ap.add_argument("--inbox", type=Path, help="the window's inbox (default: the .inbox.jsonl sidecar)")
    ap.add_argument("--actions", type=Path, help="hide and pin in the window (default: the .actions.jsonl sidecar)")
    ap.add_argument("--me-label", default="Me", help="how the PM's lines are labelled in the transcript")
    ap.add_argument("--minutes", type=int, help="the call's minutes as call_ended has them (default: the transcript span)")
    ap.add_argument("--type", default="", help="call_ended's call type (rules/analytics.yaml call_type)")
    ap.add_argument("--brief", default="", help="call_ended.brief: none, chosen, auto, late")
    ap.add_argument("--sheet", default="", help="call_started.sheet: quick, expert, none")
    ap.add_argument("--storage-mode", default="", choices=["", *STORAGE_MODES],
                    help="where the project's material lives when the call ends (SX3 5.6); local when never set")
    ap.add_argument("--app-version", default="")
    ap.add_argument("--rules", type=Path, default=RULES)
    ap.add_argument("--write", action="store_true", help="merge into <stem>.quality.json next to the call")
    ap.add_argument("--said", action="store_true",
                    help="PB-257: ask the built-in bge-m3 server (127.0.0.1) which tips the PM said (local.said)")
    a = ap.parse_args(argv)
    r = load_rules(a.rules)
    res = compute(a.md, a.tips, a.inbox, a.actions, a.me_label, r,
                  embed=loopback_embed(r["said"]) if a.said and r["said"].get("enabled", True) else None)
    call = res["call"]
    span = call.pop("span_min")
    target = call_layout.sidecar_of(a.md, ".quality.json")
    # a rerun on a saved call keeps the facts the app passed at the call's end (minutes, type, brief, sheet)
    old = {}
    if a.write:
        try:
            old = json.loads(target.read_text(encoding="utf-8")).get("call") or {}
        except (OSError, ValueError, AttributeError):
            old = {}
        if not isinstance(old, dict):
            old = {}
    minutes = a.minutes if a.minutes is not None else old.get("minutes")
    call["minutes"] = minutes if isinstance(minutes, int) else span
    for k in ("type", "brief", "sheet"):
        v = getattr(a, k) or old.get(k)
        if v and isinstance(v, str):
            call[k] = v
    # SX3 5.6: always present (the server rejects an event without it); a rerun keeps the mode the call ended with
    prev = old.get("storage_mode")
    call["storage_mode"] = a.storage_mode or (prev if prev in STORAGE_MODES else DEFAULT_STORAGE_MODE)
    if a.md.exists():          # the transcript's last write is the call's end, so a saved call gets the same value
        call["ended"] = _dt.datetime.fromtimestamp(a.md.stat().st_mtime, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {"format_version": FORMAT_VERSION, "rules_version": r["rules_version"], "call": call, "local": res["local"]}
    if a.app_version:
        out["app_version"] = a.app_version
    if a.write:
        out["path"] = str(write(target, {k: v for k, v in out.items() if k != "path"}))
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
