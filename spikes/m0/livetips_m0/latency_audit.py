"""Compare pipeline clocks without conflating first gist, final response and UI paint.

python -m livetips_m0.latency_audit /path/to/*.timing.jsonl
Legacy e2e values without seg_end are not audio latency. UI paint is unmeasured.
PB-119 (SX10): help_now is HELP NOW from the engine reading the press (available_at) to the answer written to the
tips file (first_text_at), p50 and p95, per route: card (a prepared answer card, target p95 under 2 s) and model;
update is the model's answer that replaces a card (not counted as a press; a model that kept the card is left out). Not
in it: the click to the engine reading the inbox (the engine polls it every 0.15 s) and the window's paint.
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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", type=Path)
    args = ap.parse_args()
    print(json.dumps(summarize([r for p in args.files for r in jl(p) if r.get("outcome") == "emitted"]), indent=2))


if __name__ == "__main__":
    main()
