"""PB-15 A2 (spec docs/specs/PB-15-call-analysis-presets.md, 4.1): a run's state and overall score, computed from the
per-criterion levels and the preset's weights, never read from the model. The same rule as
app/Sources/LiveTipsCore/CallAnalysis.swift (CallAnalysis.runScore); both run the table
Fixtures/call_analysis_score_cases.json (pytest test_call_analysis_pb15, CoreChecks callAnalysisScorePB15).
Change the rule, both and the table together."""

# too_short: under 3 minutes, or under 10 lines of the person's own speech
MIN_DURATION_S = 180
MIN_OWN_LINES = 10
# thin_evidence: observed weight under this share of the applicable weight (Decision 16 (a), tuned by the A10
# replay); a fraction so the check stays in whole numbers: O x den < A x num
THIN_NUM, THIN_DEN = 1, 2


def level_points(level):
    """0, 1 or 2 for a judged level; None for "na", "not_observed" and anything else (a boolean, a decimal, a
    numeric string, None all count as not_observed, so a stray value never raises a score)."""
    if type(level) is int and level in (0, 1, 2):
        return level
    return None


def run_score(criteria, duration_s, own_lines):
    """criteria: [{weight, level, ...}]. A weight 0 (a hard flag, section 8) is never scored.
    Order: too_short, no_applicable, thin_evidence, scored. Returns state, score (a whole percent or None),
    applicable (A), observed (O) and points (P)."""
    a = o = p = 0
    for c in criteria:
        w = c.get("weight") or 0
        if type(w) is not int or w <= 0:
            continue
        lv = c.get("level")
        if lv != "na":
            a += w
        pts = level_points(lv)
        if pts is not None:
            o += w
            p += pts * w
    if duration_s < MIN_DURATION_S or own_lines < MIN_OWN_LINES:
        state = "too_short"
    elif a == 0:
        state = "no_applicable"
    elif o * THIN_DEN < a * THIN_NUM:
        state = "thin_evidence"
    else:
        state = "scored"
    # round(100 x P / (2 x A)) half up, in whole numbers so Python and Swift agree on .5
    score = (100 * p + a) // (2 * a) if state == "scored" else None
    return {"state": state, "score": score, "applicable": a, "observed": o, "points": p}
