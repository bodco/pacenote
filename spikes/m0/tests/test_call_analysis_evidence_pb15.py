"""PB-15 A3 (spec docs/specs/PB-15-call-analysis-presets.md, 5.1 step 5, 4.3, 9): the evidence validator and the
retry-once rule. The shared table Fixtures/call_analysis_evidence_cases.json is also run by CoreChecks
(callAnalysisEvidencePB15, callAnalysisMalformedPB15) on LiveTipsCore/CallAnalysis.swift, so both agree. A level
outside the five of 4.3 on a kept criterion makes the whole answer malformed (asked again, 5.1 step 4)."""
import json

from conftest import FIX
from livetips_m0.call_analysis import (EXPLANATION_MAX_CHARS, ask_validated, normalized, parse_answer, validate)

T = json.loads((FIX / "call_analysis_evidence_cases.json").read_text(encoding="utf-8"))


def _validate(answer):
    return validate(answer, T["criteria"], T["transcript"], T["roles"], T["duration_s"], T["own_lines"])


# PB-317: Python ends a summary over the cap with no sentence end at a word with an ellipsis; Swift
# CallAnalysisValidate.cap still cuts at the word without one. Remove when the Swift port updates the shared table.
PB317_ELLIPSIS = {"cuts, names, level 0 without a quote, odd values, a hard flag"}


def test_the_shared_table_validates_like_the_app():
    assert len(T["cases"]) >= 3
    for c in T["cases"]:
        got = _validate(parse_answer(c["answer"]))
        expect = dict(c["expect"])
        if c["name"] in PB317_ELLIPSIS:
            expect["summary"] += "…"
        assert got == expect, c["name"]


def test_caps():
    for c in T["cases"]:
        for row in _validate(parse_answer(c["answer"]))["criteria"]:
            assert len(row["explanation"]) <= EXPLANATION_MAX_CHARS
            # caps count words of the normalized form too: a word joined with "-", "/" or "." is several words
            assert len(row["better"].split()) <= 25 and len(normalized(row["better"]).split()) <= 25
            assert len(row["evidence"]) <= 2
            assert all(len(e["quote"].split()) <= 20 and len(normalized(e["quote"]).split()) <= 20 for e in row["evidence"])
            assert set(row) == {"criterion", "level", "code", "explanation", "evidence", "better"}


def test_retry_once_then_failed():
    for c in T["malformed"]:
        asked = []
        answers = list(c["answers"])

        def ask():
            asked.append(1)
            return answers[len(asked) - 1]

        got = ask_validated(ask, T["criteria"], T["transcript"], T["roles"], T["duration_s"], T["own_lines"])
        e = c["expect"]
        assert len(asked) == e["attempts"], c["name"]
        if e["ok"]:
            assert got["ok"] is True and "code" not in got, c["name"]
            goal = next(r for r in got["run"]["criteria"] if r["criterion"] == "goal")
            assert goal["level"] == e["goal"], c["name"]
        else:
            # failed with a code and nothing partial: no run in the result
            assert got == {"ok": False, "code": e["code"], "attempts": e["attempts"]}, c["name"]


def test_parse_rejects_what_is_not_the_schema():
    assert parse_answer("not json") is None
    assert parse_answer('{"criteria": [{"criterion": "goal", "level": Infinity}]}') is None
    assert parse_answer('{"criteria": []}') == {"criteria": []}
    # an empty list parses but carries no known criterion: validate refuses it
    assert _validate({"criteria": []}) is None
