"""Compare pipeline clocks without conflating first gist, final response and UI paint.

python -m livetips_m0.latency_audit /path/to/*.timing.jsonl
Legacy e2e values without seg_end are not audio latency. UI paint is unmeasured.
PB-119 (SX10): help_now is HELP NOW from the engine reading the press (available_at) to the answer written to the
tips file (first_text_at), p50 and p95, per route: card (a prepared answer card, target p95 under 2 s) and model;
update is the model's answer that replaces a card (not counted as a press; a model that kept the card is left out). Not
in it: the click to the engine reading the inbox (the engine polls it every 0.15 s) and the window's paint.
PB-174: first_tip is, per call, the first speech to the engine ready, to the first line read and to the first finished
card (target 30 s).
"""
import argparse
import json
from pathlib import Path
from .report import jl, pct


def elapsed(end, start):
    if not isinstance(end, (int, float)) or not isinstance(start, (int, float)):
        return None
    delta = end - start
    return delta + 86400 if delta < -43200 else (delta if delta >= 0 else None)


HELP_NOW_TARGET_S = 2.0      # PB-119: p95 of a HELP NOW answer from a prepared card


def stat(v):
    return {"n": len(v), "p50_s": pct(v, .5), "p90_s": pct(v, .9), "p95_s": pct(v, .95),
            "max_s": max(v) if v else None, "over_20s": sum(x > 20 for x in v)}


def help_now(rows):
    """PB-119: HELP NOW press to first text, all and per route, and whether the card answers meet the target."""
    by = {"all": [], "card": [], "model": [], "update": []}
    for row in rows:
        if row.get("request") != "sos":
            continue
        value = elapsed(row.get("first_text_at", row.get("emit_at")), row.get("available_at"))
        if value is None:
            continue
        if row.get("route") == "update":     # review r6: the model's answer after a card; the press is the card's row
            if row.get("outcome") != "card_kept":     # review r7: a model that kept the card showed nothing new
                by["update"].append(value)
            continue
        by["all"].append(value)
        if row.get("route") in by:
            by[row["route"]].append(value)
    out = {k: stat(v) for k, v in by.items()}
    p95 = out["card"]["p95_s"]
    out["card_target_s"] = HELP_NOW_TARGET_S
    out["card_target_met"] = None if p95 is None else p95 < HELP_NOW_TARGET_S
    return out


def _hms(v):
    try:
        h, m, s = (float(x) for x in str(v).split(":"))
    except (ValueError, AttributeError):
        return None
    return h * 3600 + m * 60 + s


ASK_STAGES = ("speech_and_asr", "wait_for_picture", "picture_to_asks", "queue_to_tip", "tip_to_first_gist",
              "line_to_shown")


def asks(rows):
    """PB-174: where an answer to an ask from the call picture (route situation) spends its time, in order:
    speech_and_asr (the line's start, its src, to the line in the engine), wait_for_picture (to the picture's model
    call: its interval, or a call still running), picture_to_asks (the call until its asks are complete: the stream
    when sit_early, the whole answer otherwise), queue_to_tip (to the tip request), tip_to_first_gist (to the first
    text on screen) and line_to_shown (src to first text, what quality.py counts as the card's lag)."""
    by = {k: [] for k in ASK_STAGES}
    early = 0
    for row in rows:
        if row.get("route") != "situation" or "sit_start" not in row:
            continue
        early += bool(row.get("sit_early"))
        shown = row.get("shown_at", row.get("emit_at"))
        src = _hms(row.get("src"))
        pairs = {"speech_and_asr": (row.get("written"), src), "wait_for_picture": (row.get("sit_start"), row.get("written")),
                 "picture_to_asks": (row.get("sit_asks_at"), row.get("sit_start")),
                 "queue_to_tip": (row.get("tip_start"), row.get("sit_asks_at")),
                 "tip_to_first_gist": (shown, row.get("tip_start")), "line_to_shown": (shown, src)}
        for key, pair in pairs.items():
            value = elapsed(*pair)
            if value is None and all(isinstance(x, (int, float)) for x in pair) and -0.5 < pair[0] - pair[1] < 0:
                value = 0.0                     # a replay's clock read a few ms before the line's written time
            if value is not None:
                by[key].append(value)
    return dict({k: stat(v) for k, v in by.items()}, early=early)


def summarize(rows):
    stages = {k: [] for k in ("audio_to_transcript", "transcript_to_engine", "audio_to_first_gist", "audio_to_final", "tip_request_to_final")}
    missing = 0
    for row in rows:
        end = row.get("seg_end")
        missing += end is None
        pairs = {"audio_to_transcript": (row.get("written"), end),
                 "transcript_to_engine": (row.get("available_at"), row.get("written")),
                 "audio_to_first_gist": (row.get("shown_at"), end),
                 "audio_to_final": (row.get("emit_at"), end),
                 "tip_request_to_final": (row.get("emit_at"), row.get("tip_start"))}
        for key, pair in pairs.items():
            value = elapsed(*pair)
            if value is not None:
                stages[key].append(value)
    return {"events": len(rows), "missing_audio_end": missing, "ui_paint": "not measured",
            "stages": {k: stat(v) for k, v in stages.items()}, "help_now": help_now(rows), "asks": asks(rows)}


def _hms(v):
    try:
        h, m, s = str(v).split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return None


FIRST_CARD = ("emitted", "goal_card")     # a finished automatic card; HELP NOW (request "sos") is a press, not counted
FIRST_TIP_TARGET_S = 30.0                 # PB-174: the first card within 30 s of the first speech


NOT_CARDS = ("retract", "context_reset", "notice")     # as the app's AnalyticsTracker.notCards


def _signed(end, start):
    if not isinstance(end, (int, float)) or not isinstance(start, (int, float)):
        return None
    delta = end - start
    return delta + 86400 if delta < -43200 else (delta - 86400 if delta > 43200 else delta)


def first_tip(rows, tips=()):
    """PB-174: the start of one call, in seconds from the first speech (the segment start of the first line the engine
    read, its first_line row): when the engine was ready (engine_ready, written by live.run), when it read that first
    line, and when the first finished card came. A card is a timing row emitted (not HELP NOW, a press) or goal_card, or
    a row of the tips file `tips` the app counts for first_tip (finished, with a uid not "sos..."; its time to the
    second). The app's first_tip timer starts at Start call and adds the recorder's start."""
    # the first first_line row in file order (a restarted engine numbers its lines from 0 again)
    first = next((r for r in rows if r.get("outcome") == "first_line" and _hms(r.get("src")) is not None), None)
    if first is None:
        lines = [r for r in rows if r.get("line_id") is not None and _hms(r.get("src")) is not None]
        if not lines:
            return {"first_speech_at": None}
        first = min(lines, key=lambda r: r["line_id"])
    speech = _hms(first["src"])
    ready = next((r for r in rows if r.get("outcome") == "engine_ready"), None)
    cards = [r["emit_at"] for r in rows if r.get("outcome") in FIRST_CARD and r.get("request") != "sos"
             and isinstance(r.get("emit_at"), (int, float))]
    cards += [t for t in (_hms(d.get("at") or d.get("t")) for d in tips
                          if not d.get("partial") and str(d.get("uid") or "") and not str(d["uid"]).startswith("sos")
                          and d.get("kind") not in NOT_CARDS) if t is not None]
    out = {"first_speech_at": speech,
           # signed: below 0 the engine was ready before anyone spoke (the normal case)
           "speech_to_engine_ready_s": _signed(ready.get("ready_at"), speech) if ready else None,
           "speech_to_first_line_written_s": elapsed(first.get("written"), speech),
           "first_line_written_to_read_s": elapsed(first.get("available_at"), first.get("written")),
           "speech_to_first_line_read_s": elapsed(first.get("available_at"), speech),
           "speech_to_first_card_s": elapsed(min(cards), speech) if cards else None,
           "engine_start": {k: ready.get(k) for k in ("md_wait_s", "context_s", "context_wait_s", "build_s")}
           if ready else None}
    v = out["speech_to_first_card_s"]
    out["target_s"] = FIRST_TIP_TARGET_S
    out["target_met"] = None if v is None else v <= FIRST_TIP_TARGET_S
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--tips", nargs="*", type=Path, default=[],
                    help="PB-174: the calls' tips files, in the order of the timing files (cards without an emit_at)")
    args = ap.parse_args()
    rows = {p: jl(p) for p in args.files}
    out = summarize([r for p in args.files for r in rows[p] if r.get("outcome") == "emitted"])
    tips = dict(zip(args.files, args.tips))
    out["first_tip"] = {str(p): first_tip(rows[p], jl(tips[p]) if p in tips else ()) for p in args.files}   # PB-174
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
