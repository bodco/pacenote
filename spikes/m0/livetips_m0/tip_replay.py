"""PB-248: replay the live card gate over recorded calls, before and after, numbers only.

    PACENOTE_CALLS_DIR=<folder with the calls> python -m livetips_m0.tip_replay [--keep keep.json] [--json] <call>...

A <call> is the transcript path (<stem>.app.md) relative to PACENOTE_CALLS_DIR (or absolute). For each call the
saved cards (<stem>.tips.jsonl, as the call showed them) go through today's gate, without a model:

1. the topic gate (topic_gate.replay, rules/diet.yaml > topic_gate: one card per topic in 10 minutes; a re-ask
   updates the topic's card, it is counted once),
2. risk cards (tip_filter.RiskGate: project risks only, one per topic in 5 minutes, none on a daily or a stand-up),
3. "❓" markers (the recorder's question_item on the marker's line: questions only),
4. project search cards (heard): a work question only, never a "No direct answer in the project" card,
5. late tips whose talk moved on (tip_filter.topic_left on the saved call picture; a direct question is kept, late).

A card that makes the same point as one shown in the 10 minutes before it (topic_gate.TopicGate.updates, by the
gists' words here: the embedding model runs on the Mac only) takes that card's place and is counted once.

It also counts the cards whose gist is in the other alphabet than their trigger line's language (wrong_script); it
does not drop them (fix round 3: on the 24.11 rehearsal, whose line languages are known to be wrong, that rule lost
two useful tips). --names (or PACENOTE_NAME_ALIASES) gives the PM's name aliases to the "❓" check, as the recorder
has them. The numbers are printed with and without the "❓" rows (the Mac window does not show those rows).

Repeats are measured apart from the gate (its own matcher would grade itself): a card repeats when its content words
(5-letter prefixes of words of 4+ letters of its gist and topic, the emoji and the "Risk:" label left out) share at
least REPEAT_JACCARD with a card shown in the REPEAT_WINDOW_S before it. Every visible kind counts: tip, answer,
risk, question, card, fact.

--keep: a JSON file {"<call>": ["HH:MM:SS", ...]} of the useful cards (their shown time); the replay says which of
them the gate would lose. It is call data: keep it out of the repository, as the calls themselves.

The output has numbers, kinds, times and reasons only, never a card's or a line's text.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from . import call_layout, call_mode, tip_filter, topic_gate
from .situation import hms_to_s

VISIBLE = ("tip", "answer", "risk", "question", "card", "fact")
REPEAT_WINDOW_S = 300
REPEAT_JACCARD = 0.3
LABEL = re.compile(r"^\W*(?:risk|ризик)\s*:\s*", re.I)
WORD = re.compile(r"[^\W\d_]{4,}", re.U)


def content(card: dict) -> set:
    g = LABEL.sub("", re.sub(r"^[^\w«“\"]+", "", str(card.get("gist") or "")))
    return {w.lower()[:5] for w in WORD.findall(g + " " + str(card.get("topic") or ""))}


def _at(r: dict) -> Optional[float]:
    return hms_to_s(str(r.get("at") or r.get("t") or "")[:8])


def visible(rows: List[dict]) -> List[dict]:
    """The cards a call showed, once each: a uid once (its partial rows and its update fold into it), a row without
    a uid once per kind, time and gist. HELP NOW and the wrap-up are the PM's own asks, not counted."""
    seen, out = set(), []
    for r in rows:
        if r.get("kind") not in VISIBLE or r.get("partial"):
            continue
        uid = str(r.get("uid") or "")
        if uid.startswith(("sos", "wrap")) or (r.get("kind") == "answer" and topic_gate.is_gated(r) == "typed"):
            continue
        key = ("uid", uid) if uid else (r.get("kind"), r.get("at"), r.get("gist"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def window_draws(card: dict) -> bool:
    """False for the rows the Mac window never draws (feed.js: case 'question', and case 'fact' without q)."""
    kind = card.get("kind")
    return kind != "question" and not (kind == "fact" and not card.get("q"))


def repeats(cards: List[dict], pairs: Optional[list] = None) -> int:
    """Cards that repeat one shown in the REPEAT_WINDOW_S before them. pairs: (kind, at, kind, at) of each repeat."""
    n, prev = 0, []
    for c in cards:
        at, words = _at(c), content(c)
        if at is None or not words:
            continue
        hit = next((p for p in prev if at - p[0] <= REPEAT_WINDOW_S and len(words & p[1]) / len(words | p[1]) >= REPEAT_JACCARD), None)
        if hit:
            n += 1
            if pairs is not None:
                pairs.append((hit[2].get("kind"), hit[2].get("at"), c.get("kind"), c.get("at")))
        prev.append((at, words, c))
    return n


def _title(md: Path) -> str:
    head = md.read_text(encoding="utf-8", errors="replace")[:400] if md.exists() else ""
    m = re.search(r"^#\s*[^:\n]*:\s*(.+)$", head, re.M)
    return m.group(1).strip() if m else md.stem


def _transcriber():
    root = Path(__file__).resolve().parents[3] / "recorder" / "src"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import transcriber
    return transcriber


def after_gate(recs: List[dict], lines: list, team: set, title: str, why: Dict[str, int],
               names: Optional[List[str]] = None) -> List[dict]:
    """The rows today's gate would have shown (see the module doc), with why each dropped card went. names: the PM's
    name aliases, as the recorder passes them to question_item (a line that names the PM and asks)."""
    cur: dict = {}

    def drop(reason):
        why[reason] = why.get(reason, 0) + 1
        why.setdefault("_at", []).append((str(cur.get("at") or "")[:8], reason))
    cfg = topic_gate.load_rules()
    stale_q = float(dict(topic_gate.DEFAULTS, **cfg)["question_stale_s"])
    rows, dropped = topic_gate.replay(recs, lines, team, cfg)
    for d in dropped:
        cur = d
        drop(d["_why"])
    # a heard card whose search found nothing (the replay folds its answer row into the heard card by uid)
    not_found = {str(r.get("uid")) for r in recs if r.get("trigger") == "heard_answer" and r.get("uid")
                 and topic_gate.NOT_FOUND.match(str(r.get("gist") or ""))}
    T = _transcriber()
    by_t: Dict[str, list] = {}
    for ln in lines:
        by_t.setdefault(ln.t, []).append(ln)
    risk = tip_filter.RiskGate(tip_filter.load_rules())
    meta = {"title": title}
    sit = [(hms_to_s(str(r.get("at") or "")[:8]), str(r.get("topic") or "")) for r in recs if r.get("kind") == "situation"]
    sit = [(a, tp) for a, tp in sit if a is not None and tp]

    def topic_at(s: float) -> str:
        return next((tp for a, tp in reversed(sit) if a <= s), "")
    gone_uid, out = set(), []
    for r in rows:
        cur = r
        kind, uid = r.get("kind"), str(r.get("uid") or "")
        if uid and uid in gone_uid and kind != "retract":
            continue
        at = _at(r)
        if kind == "risk" and at is not None:
            w = risk.why_not(LABEL.sub("", str(r.get("gist") or "")), at, meta)
            if w:
                drop(w)
                continue
        if kind == "question":
            src = [ln for ln in by_t.get(str(r.get("src") or ""), []) if ln.speaker != "me"]
            if src and not any(T.question_item(ln.text, ln.t, ln.t, list(names or [])) for ln in src):
                drop("question_not_a_question")
                continue
        if kind == "answer" and r.get("trigger") == "heard" and not tip_filter.work_question(str(r.get("q") or "")):
            drop("search_not_work_question")
            gone_uid.add(uid)
            continue
        if kind == "answer" and uid in not_found:
            drop("search_not_found")
            gone_uid.add(uid)
            out = [x for x in out if not (uid and x.get("uid") == uid)]     # the heard card goes with it
            continue
        if (kind == "tip" and not r.get("partial") and at is not None and topic_gate.is_gated(r) == "tip"
                and topic_gate.TopicGate().gated(r.get("trigger") or "none")):
            src_s = hms_to_s(str(r.get("src") or "")[:8])
            if src_s is not None and tip_filter.topic_left(str(r.get("topic") or r.get("gist") or ""), topic_at(src_s), topic_at(at)):
                if str(r.get("trigger") or "") in topic_gate.DIRECT and at - src_s <= stale_q:
                    r = dict(r, late=True)      # a direct question still open, at most question_stale_s old
                else:
                    drop("stale_topic_changed")
                    gone_uid.add(uid)
                    out = [x for x in out if not (uid and x.get("uid") == uid)]
                    continue
        out.append(r)
    return out


def mode_gate(rows: List[dict], lines: list, mode: str, why: Dict[str, int], names: Optional[List[str]] = None) -> List[dict]:
    """PB-250: the rows a call in `mode` (listener, quiet) shows, through the engine's own check (call_mode.shows); the
    moments the PM was addressed come from the transcript lines and the PM's name aliases, as the engine hears them."""
    from .rules import Rules
    from .signals import Detector
    det = Detector(Rules(), list(names or []))
    asked = [s for s in (hms_to_s(ln.t) for ln in lines if ln.speaker == "them" and call_mode.pm_asked(det.detect(ln)))
             if s is not None]
    out = []
    for r in rows:
        w = call_mode.shows(mode, r, asked)
        if w:
            why[w] = why.get(w, 0) + 1
            why.setdefault("_at", []).append((str(r.get("at") or "")[:8], w))
            continue
        out.append(r)
    return out


def slots(rows: List[dict]) -> List[dict]:
    """Visible cards, an update folded into the card it replaced (one place on screen)."""
    cards = visible(rows)
    replaced = {u for c in cards for u in (c.get("_update_of") or [])}
    upd = [c for c in cards if c.get("_update_of")]
    return [c for c in cards if c not in upd] if replaced else cards


def _numbers(before: List[dict], after: List[dict]) -> dict:
    rb, ra = repeats(before), repeats(after)
    return {"before": len(before), "after": len(after), "fewer_pct": round(100 * (len(before) - len(after)) / max(1, len(before)), 1),
            "repeats_before": rb, "repeats_after": ra, "repeat_pct_before": round(100 * rb / max(1, len(before)), 1),
            "repeat_pct_after": round(100 * ra / max(1, len(after)), 1)}


def one_call(md: Path, keep: List[str], names: Optional[List[str]] = None, mode: str = "") -> dict:
    from .report import jl
    from .transcript import load_call
    tips = call_layout.sidecar_of(md, ".tips.jsonl")
    spk = call_layout.sidecar_of(md, ".speakers.json")
    speakers = json.loads(spk.read_text(encoding="utf-8")) if spk.exists() else {}
    recs = jl(tips)
    me = topic_gate.me_label(md)
    lines = load_call(md, me)
    why: Dict[str, int] = {}
    names = list(names or []) + ([me] if me and me != "Me" else [])
    after_rows = after_gate(recs, lines, topic_gate.team_names(speakers), _title(md), why, names)
    if mode in ("listener", "quiet"):
        after_rows = mode_gate(after_rows, lines, mode, why, names)
    before, after = visible(recs), slots(after_rows)
    # the Mac window does not show "❓" rows, nor a fact row without the PM's question (q) (app/Resources/tips/feed.js):
    # the numbers without them too
    no_q = _numbers([c for c in before if window_draws(c)], [c for c in after if window_draws(c)])
    # a kept card that an update took the place of: still on screen, with the newer text
    upd_of = {u: str(c.get("at") or "")[:8] for c in visible(after_rows) for u in (c.get("_update_of") or [])}
    at_uid = {str(r.get("at") or "")[:8]: str(r.get("uid")) for r in recs if r.get("uid") and r.get("kind") in VISIBLE}
    # time of the kept card -> (time of the card that took its place, whether that one is on the keep list too)
    updated = {t: (upd_of[at_uid[t]], upd_of[at_uid[t]] in keep) for t in keep if at_uid.get(t) in upd_of}
    kinds = lambda cs: {k: sum(1 for c in cs if c.get("kind") == k) for k in VISIBLE if any(c.get("kind") == k for c in cs)}
    # a card is still shown when any row of its uid is (a heard card and its answer share one place on screen)
    alive = {str(c.get("uid")) for c in visible(after_rows) if c.get("uid")}
    shown_after = {str(r.get("at") or "")[:8] for r in after_rows if r.get("kind") in VISIBLE and
                   (not r.get("uid") or str(r.get("uid")) in alive)}
    shown_after |= {str(r.get("at") or "")[:8] for r in recs if r.get("uid") and str(r.get("uid")) in alive}
    lost = [t for t in keep if t not in shown_after]
    lost_why = {t: next((w for a, w in why.get("_at", []) if a == t), "?") for t in lost}
    minutes = max(1.0, (max((_at(c) or 0) for c in before) - min((_at(c) or 0) for c in before)) / 60) if before else 1.0
    pairs: list = []
    langs = [str(getattr(ln, "lang", "") or "")[:2] for ln in lines if getattr(ln, "lang", None)]
    lang = max(set(langs), key=langs.count) if langs else "en"
    by_t = {ln.t: str(getattr(ln, "lang", "") or "")[:2] for ln in lines if getattr(ln, "lang", None)}
    # each card against its trigger line's language (as the engine's _say_lang), else the call's main one
    script = lambda cs: sum(1 for c in cs if tip_filter.wrong_script(str(c.get("gist") or ""), by_t.get(str(c.get("src") or "")) or lang))
    rb, ra = repeats(before), repeats(after, pairs)
    return {"call": md.stem, "minutes": round(minutes),
            "before": {"cards": len(before), "repeats": rb, "repeat_pct": round(100 * rb / max(1, len(before)), 1),
                       "kinds": kinds(before), "wrong_script": script(before)},
            "after": {"cards": len(after), "repeats": ra, "repeat_pct": round(100 * ra / max(1, len(after)), 1),
                      "kinds": kinds(after), "wrong_script": script(after), "updates": sum(1 for c in visible(after_rows) if c.get("_update_of"))},
            "fewer_pct": round(100 * (len(before) - len(after)) / max(1, len(before)), 1),
            "dropped": {k: v for k, v in why.items() if k != "_at"}, "keep": len(keep), "keep_lost": lost_why,
            "keep_updated": updated, "no_question_rows": no_q, "repeat_pairs": pairs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("calls", nargs="+", help="<stem>.app.md, relative to PACENOTE_CALLS_DIR or absolute")
    ap.add_argument("--keep", help="JSON {call stem: [HH:MM:SS shown time of a useful card, ...]} (keep it off the repo)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pairs", action="store_true", help="also list the repeats after the gate (kinds and times only)")
    ap.add_argument("--names", help="the PM's name aliases, comma separated (else PACENOTE_NAME_ALIASES), as the "
                                    "recorder's name_aliases: a line that names the PM and asks gets its marker")
    ap.add_argument("--mode", choices=("full", "listener", "quiet"), default="full",
                    help="PB-250: the call mode the cards go through after the gate (listener for stand-ups and dailies)")
    a = ap.parse_args(argv)
    base = Path(os.environ.get("PACENOTE_CALLS_DIR") or ".")
    keep = json.loads(Path(a.keep).read_text(encoding="utf-8")) if a.keep else {}
    names = [n.strip() for n in (a.names or os.environ.get("PACENOTE_NAME_ALIASES") or "").split(",") if n.strip()]
    res = []
    for c in a.calls:
        md = Path(c) if Path(c).is_absolute() else base / c
        res.append(one_call(md, list(keep.get(md.stem) or []), names, a.mode))
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
        return 0
    for r in res:
        b, f, q = r["before"], r["after"], r["no_question_rows"]
        print("{call}: {min} min | cards {bc} -> {ac} ({fp}% fewer, {up} updates) | repeats {bp}% -> {ap}% | "
              "kept {k}/{kn} | dropped {d}".format(call=r["call"], min=r["minutes"], bc=b["cards"], ac=f["cards"],
                                                 fp=r["fewer_pct"], up=f["updates"], bp=b["repeat_pct"], ap=f["repeat_pct"],
                                                 k=r["keep"] - len(r["keep_lost"]), kn=r["keep"], d=r["dropped"]))
        print("    without question rows: cards {} -> {} ({}% fewer) | repeats {}% -> {}%".format(
            q["before"], q["after"], q["fewer_pct"], q["repeat_pct_before"], q["repeat_pct_after"]))
        print("    before {} | after {} | lost {} | kept as an update {} | other alphabet {} -> {}".format(
            b["kinds"], f["kinds"], r["keep_lost"], r["keep_updated"], b["wrong_script"], f["wrong_script"]))
        if a.pairs:
            print("    repeats after (kind, at -> kind, at): {}".format(r["repeat_pairs"]))
    for label, get in (("all cards", lambda r: (r["before"]["cards"], r["after"]["cards"], r["before"]["repeats"], r["after"]["repeats"])),
                       ("without question rows", lambda r: (r["no_question_rows"]["before"], r["no_question_rows"]["after"],
                                                            r["no_question_rows"]["repeats_before"], r["no_question_rows"]["repeats_after"]))):
        bc, ac, rb, ra = (sum(get(r)[i] for r in res) for i in range(4))
        print("TOTAL {}: cards {} -> {} ({}% fewer) | repeats {}% -> {}%".format(
            label, bc, ac, round(100 * (bc - ac) / max(1, bc), 1), round(100 * rb / max(1, bc), 1), round(100 * ra / max(1, ac), 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
