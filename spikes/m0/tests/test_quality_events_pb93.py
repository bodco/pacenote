"""PB-93 (CQ4, spec docs/specs/PB-90-cq1-call-quality.md 8): call_quality and tip_scored in the analytics catalog
(rules/analytics.yaml; the server's analytics_events.yaml is its byte copy), sent by the app from quality.json, and
named in PRIVACY and TERMS (EN and UK). The server check below mirrors analytics.check_value for the types these
events use, so the events the app builds would be accepted and a bad reason dropped."""
import hashlib
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CAT_FILE = ROOT / "rules" / "analytics.yaml"
CAT = yaml.safe_load(CAT_FILE.read_text(encoding="utf-8"))
SRC = ROOT / "app" / "Sources"

ENUMS = {
    "quality_skip": ["judged", "off", "analytics_off", "call_type", "short", "no_brief", "few_tips", "few_lines",
                     "one_sided", "muted", "day_cap", "week_cap", "local_route", "no_route", "economy", "near_limit",
                     "budget", "expired", "failed", "partial"],
    "quality_correct": ["yes", "no", "unknown"],
    "quality_reason": ["good", "generic", "redundant", "off_topic", "late", "wrong_fact", "too_long", "noise", "unclear"],
    "quality_rated": ["none", "used", "partly", "not_useful"],
    "quality_tip_kind": ["tip", "fact", "answer"],
}


def server_check(event: str, param: str, v) -> bool:
    """analytics.check_value of the server for one parameter (enum, bool, int and pattern types)."""
    tname = CAT["events"][event].get(param)
    if tname is None:
        return False
    t = CAT["types"].get(tname)
    if t is None:
        return isinstance(v, str) and v in CAT["enums"].get(tname, [])
    if t["kind"] == "bool":
        return type(v) is bool
    if t["kind"] == "int":
        return type(v) is int and t["min"] <= v <= t["max"]
    if t["kind"] in ("pattern", "code"):
        return isinstance(v, str) and re.fullmatch(t["re"], v) is not None
    return False


def test_catalog_has_the_quality_enums_as_strings():
    for name, values in ENUMS.items():
        assert CAT["enums"][name] == values, name   # quoted off, yes, no: safe_load keeps them strings


def test_catalog_has_both_events_with_closed_types_only():
    cq, ts = CAT["events"]["call_quality"], CAT["events"]["tip_scored"]
    assert cq["why"] == "quality_skip" and cq["useful_avg"] == "score" and cq["model"] == "model" and cq["judged"] == "bool"
    assert ts["reason"] == "quality_reason" and ts["correct"] == "quality_correct" and ts["rated"] == "quality_rated"
    assert ts["useful"] == "small" and ts["kind"] == "quality_tip_kind"
    for ev in (cq, ts):
        for p, t in ev.items():
            assert t in CAT["enums"] or (t in CAT["types"] and CAT["types"][t]["kind"] != "code"), p
    assert "quality" in CAT["screens"]["console_analytics"]


def test_catalog_equals_the_cq1_draft_when_present():
    # rules/quality.yaml comes with CQ1 (PB-90); once it is here the catalog must carry exactly its draft
    draft_file = ROOT / "rules" / "quality.yaml"
    if not draft_file.exists():
        pytest.skip("rules/quality.yaml is not merged yet (PB-90)")
    draft = yaml.safe_load(draft_file.read_text(encoding="utf-8"))
    for name, values in draft["new_enums"].items():
        assert CAT["enums"][name] == values, name
    for ev, params in draft["events"].items():
        # storage_mode came later (PB-122 graph-T12b, SX3 5.6): the draft does not list it
        assert {k: v for k, v in CAT["events"][ev].items() if k != "storage_mode"} == params, ev


def test_embedded_catalog_is_current():
    swift = (SRC / "LiveTipsCore" / "AnalyticsCatalog.swift").read_text(encoding="utf-8")
    assert hashlib.sha256(CAT_FILE.read_bytes()).hexdigest() in swift, "run tools/gen_analytics_catalog.py"


def test_app_events_pass_the_server_and_a_bad_reason_is_dropped():
    # what CallQualityEvents builds from the CoreChecks fixture (callQualityPB93)
    call_quality = {"judged": True, "why": "judged", "type": "sales", "brief": "chosen", "minutes": 42, "tips": 17,
                    "late": 3, "lag_p50": 6, "lag_p90": 19, "retracted": 1, "rated": 4, "used": 2, "not_useful": 1,
                    "asks": 9, "asks_open": 2, "scored": 2, "useful_avg": 60, "timely_pct": 50, "correct_pct": 100,
                    "concrete_pct": 50, "provider": "claude_api", "model": "claude-sonnet-5-5", "judge_s": 71,
                    "storage_mode": "local"}
    tip = {"kind": "tip", "type": "sales", "brief": "chosen", "useful": 4, "timely": True, "correct": "yes",
           "concrete": True, "redundant": False, "reason": "good", "lag": 5, "rated": "used", "provider": "claude_api",
           "storage_mode": "local"}
    assert all(server_check("call_quality", k, v) for k, v in call_quality.items())
    assert all(server_check("tip_scored", k, v) for k, v in tip.items())
    assert set(call_quality) == set(CAT["events"]["call_quality"]) and set(tip) == set(CAT["events"]["tip_scored"])
    assert not server_check("tip_scored", "reason", "Came after the client answered")
    assert not server_check("tip_scored", "reason", "bad_reason")
    assert not server_check("tip_scored", "correct", True)          # a bare yes read as a boolean would be dropped
    assert not server_check("call_quality", "model", "codex/default")
    assert not server_check("tip_scored", "text", "anything")       # no free text parameter exists


def test_app_sends_from_quality_json():
    tracker = (SRC / "LiveTips" / "AnalyticsTracker.swift").read_text(encoding="utf-8")
    engine = (SRC / "LiveTips" / "CallEngine.swift").read_text(encoding="utf-8")
    core = (SRC / "LiveTipsCore" / "CallQualityEvents.swift").read_text(encoding="utf-8")
    assert "CallQualityEvents.sendOnce(" in tracker
    assert "func callQuality(transcript:" not in tracker          # review round 8: the dead per-call hook is gone
    # review round 7 (B1): the file turns final after the call ended, so the launch and hourly sweep sends it; the end of
    # the call is never the moment (the old hook there read the file before CQ2 had written it)
    assert "CallQualityEvents.recentFiles(" in tracker
    for why in ("hour", "launch"):
        # PB-274: the hourly tick may end its trail span between the sweep and the flush (the span never covers the await)
        assert re.search(r'AnalyticsTracker\.shared\.sweepQuality\(\); (span\.end\(\); )?await AnalyticsTracker\.shared'
                         rf'\.flush\(why: "{why}"\)', tracker), why
    assert "callQuality(" not in engine
    assert "beforeWrite()" in core and "fm.contents(atPath: path) == d" in core   # sent only over the bytes read
    assert '".quality.json"' in core and '"reason_code"' in core
    assert 'p["reason"] = t["reason"]' not in core
    # review round 8 (B2): the marker CQ3 writes for a run a Privacy switch stopped (judge.send false) is read
    assert 'bool(j["send"]) == false' in core


def test_privacy_and_terms_name_the_scores():
    for f, words in (("PRIVACY.md", "Tip quality scores"), ("PRIVACY.uk.md", "Оцінки якості підказок"),
                     ("TERMS.md", "Tip quality scoring"), ("TERMS.uk.md", "Оцінювання якості підказок")):
        text = (ROOT / f).read_text(encoding="utf-8")
        assert words in text and "Rate tips on some calls" in text, f
        assert chr(0x2014) not in text, f
    # spec 10: the Rate tips switch stops only the scoring; the counts follow product analytics; provider and model go
    en, uk = (ROOT / "PRIVACY.md").read_text(encoding="utf-8"), (ROOT / "PRIVACY.uk.md").read_text(encoding="utf-8")
    assert "stops the scoring by the AI provider only, including a scoring that is waiting or under way" in en
    assert "which AI provider and model gave the scores" in en
    assert "зупиняє лише оцінювання AI-провайдером, зокрема те, що чекає або вже йде" in uk
    assert "AI-провайдер і модель дали оцінки" in uk
    # review round 8: the UK texts say AI as spec 10 UK does, not ШІ
    for f in ("PRIVACY.uk.md", "TERMS.uk.md"):
        line = next(x for x in (ROOT / f).read_text(encoding="utf-8").splitlines() if "Rate tips on some calls" in x)
        assert "ШІ" not in line, f
    # review round 6: scores waiting to be sent are dropped when Help improve is turned off
    assert "scores still waiting to be sent are dropped" in en and "оцінки, що ще чекають на відправку, видаляються" in uk
