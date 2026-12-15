"""PB-15 A2 (spec docs/specs/PB-15-call-analysis-presets.md, 4.1, 9): the run's state and score from the levels and
weights. The shared table Fixtures/call_analysis_score_cases.json is also run by CoreChecks (callAnalysisScorePB15) on
LiveTipsCore/CallAnalysis.swift, so both give the same result."""
import json

from conftest import FIX
from livetips_m0.call_analysis import MIN_DURATION_S, MIN_OWN_LINES, run_score

CASES = json.loads((FIX / "call_analysis_score_cases.json").read_text(encoding="utf-8"))["cases"]


def test_the_shared_table_scores_like_the_app():
    assert len(CASES) >= 18
    for c in CASES:
        i = c["input"]
        got = run_score(i["criteria"], i["duration_s"], i["own_lines"])
        assert got == c["expect"], c["name"]


def test_the_four_worked_examples_are_in_the_table():
    by_name = {c["name"][:15]: c["expect"] for c in CASES}
    assert by_name["4.1 example 1: "]["score"] == 50
    assert by_name["4.1 example 2: "] == {"state": "thin_evidence", "score": None, "applicable": 14, "observed": 3, "points": 6}
    assert by_name["4.1 example 3: "]["state"] == "no_applicable"
    assert by_name["4.1 example 4: "]["score"] == 93


def test_thresholds_and_the_empty_run():
    assert (MIN_DURATION_S, MIN_OWN_LINES) == (180, 10)
    assert run_score([], 1800, 40) == {"state": "no_applicable", "score": None, "applicable": 0, "observed": 0, "points": 0}


def test_a_level_that_is_not_one_of_the_five_counts_as_not_observed():
    # validation (A3) normalizes the model's answer; the score still never lets a stray value raise it
    for odd in (None, 3, "2", True, 2.0, "unknown"):
        got = run_score([{"weight": 2, "level": 2}, {"weight": 2, "level": odd}], 1800, 40)
        assert got == {"state": "scored", "score": 50, "applicable": 4, "observed": 2, "points": 4}, odd
