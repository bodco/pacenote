"""PB-92 (CQ3): the selective judge v2: eligibility and skip reasons, cap slots, rubric v2 with wrong_fact, missed
moments, the budget guard (per call, month, unpriced, during the run), stops (call start, Privacy switch), the merge
into quality.json, and the provider pinned to one route."""
import datetime as dt
import json
import os
import signal

import pytest

from livetips_m0 import quality_judge as qj
from livetips_m0.providers import Completion, FakeProvider

NOW = dt.datetime(2026, 11, 26, 15, 0, tzinfo=dt.timezone.utc)
GOOD = {"useful": 4, "timely": True, "correct": "yes", "concrete": True, "redundant": False, "reason_code": "good",
        "reason": "Gave the renewal date before Emily asked twice."}


def _answer(model, user):
    if "HINTS SHOWN AT" in user:
        return json.dumps({"missed": [{"at": "10:05:00", "need": "number", "reason": "David asked for the price"}]})
    return json.dumps(GOOD)


def _call(tmp_path, n_lines=120, n_tips=6, mute=None, stem="2026-11-26-1000-weekly.app"):
    md = tmp_path / (stem + ".md")
    rows = ["# Live transcript: weekly", ""]
    for i in range(n_lines):
        rows.append("[10:{:02d}:{:02d}] {} (en): line {}".format(i * 6 // 60, i * 6 % 60, "Me" if i % 2 else "Mike", i))
    if mute:
        rows += mute
    md.write_text("\n".join(rows) + "\n", encoding="utf-8")
    tips = tmp_path / (stem + ".tips.jsonl")
    recs = []
    for i in range(n_tips):
        t = "10:{:02d}:{:02d}".format(i, 30)
        recs.append({"engine": "app", "kind": "tip", "uid": "t{}".format(i), "src": t, "at": t, "gist": "g{}".format(i),
                     "phrase": "p"})
    tips.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    return md, tips


def _args(md, state, *extra, minutes="42", brief="chosen"):
    return ["--md", str(md), "--minutes", minutes, "--brief", brief, "--type", "sales", "--state-dir", str(state),
            "--route", "api"] + list(extra)


def _run(argv, prov, now=NOW):
    """main() parses the arguments, run() takes them with a fixed clock."""
    return qj.run(_parse(argv), prov, now=now)


def _sub(tmp_path, name):
    d = tmp_path / name
    d.mkdir()
    return d


def _parse(argv):
    captured = {}
    orig = qj.run

    def fake(a, provider, rules=None, now=None):
        captured["a"] = a
        return {"state": "x"}
    qj.run = fake
    try:
        qj.main(argv, provider=object())
    finally:
        qj.run = orig
    return captured["a"]


def _q(md):
    return json.loads((md.parent / (md.name[:-3] + ".quality.json")).read_text())


@pytest.fixture(autouse=True)
def _no_route_env(monkeypatch):
    for k in ("LT_AI_ROUTE", "LT_AI_STATE"):
        monkeypatch.delenv(k, raising=False)


def test_eligible_call_is_judged_with_rubric_v2_and_missed_moments(tmp_path):
    md, _ = _call(tmp_path)
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path), prov)
    assert j["state"] == "done" and j["why"] == "judged" and j["rubric"] == "v2"
    assert len(j["tips"]) == 6 and len(prov.calls) == 7                     # 6 tips and one missed-moments request
    t = j["tips"][0]
    assert set(t) >= {"uid", "kind", "at", "lag_s", "useful", "timely", "correct", "concrete", "redundant",
                      "reason_code", "reason"}
    assert j["missed"] == [{"at": "10:05:00", "need": "number", "reason": "David asked for the price"}]
    assert j["summary"]["useful_avg"] == 4 and j["summary"]["correct_pct"] == 100
    q = _q(md)
    assert q["eligibility"]["eligible"] is True and q["eligibility"]["why"] == "judged"
    assert {c["model"] for c in prov.calls} == {"claude-sonnet-5-5"}
    assert "wrong_fact" in qj.SYSTEM_V2


@pytest.mark.parametrize("extra,kw,why", [
    (["--app-why", "off"], {}, "off"),
    (["--app-why", "analytics_off"], {}, "analytics_off"),
    ([], {"minutes": "8"}, "short"),
    ([], {"brief": "none"}, "no_brief"),
    (["--app-why", "local_route"], {}, "local_route"),
    (["--app-why", "no_route"], {}, "no_route"),
    (["--app-why", "economy"], {}, "economy"),
    (["--app-why", "near_limit"], {}, "near_limit"),
])
def test_skip_reasons_are_recorded_and_nothing_is_requested(tmp_path, extra, kw, why):
    md, _ = _call(tmp_path)
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path, *extra, **kw), prov)
    assert j["why"] == why and j["state"] == "not_eligible" and prov.calls == []
    assert _q(md)["eligibility"]["why"] == why


def test_rule_order_first_failing_rule_wins(tmp_path):
    md, _ = _call(tmp_path)
    # short (rule 4) comes before economy (rule 14); off (rule 1) before short
    assert _run(_args(md, tmp_path, "--app-why", "economy", minutes="5"), FakeProvider(_answer))["why"] == "short"
    assert _run(_args(md, tmp_path, "--app-why", "off", minutes="5"), FakeProvider(_answer))["why"] == "off"


def test_call_rules_few_tips_lines_one_sided_muted_call_type(tmp_path):
    el = qj.load_rules()["eligibility"]
    base = {"minutes": 42, "type": "sales", "brief": "auto", "lines": 120, "other_lines": 60, "muted_s": 0, "tips_shown": 6}
    assert qj.call_rule(base, el) is None
    assert qj.call_rule(dict(base, type="rehearsal"), el) == "call_type"
    assert qj.call_rule(dict(base, tips_shown=2), el) == "few_tips"
    assert qj.call_rule(dict(base, lines=59), el) == "few_lines"
    assert qj.call_rule(dict(base, other_lines=19), el) == "one_sided"
    assert qj.call_rule(dict(base, muted_s=42 * 60 // 3), el) == "muted"


def test_muted_spans_are_counted(tmp_path):
    md, _ = _call(tmp_path, mute=["--- microphone muted 10:00:00 ---", "--- microphone on 10:05:00 ---"])
    j = _run(_args(md, tmp_path, minutes="20"), FakeProvider(_answer))          # 5 of 20 minutes muted
    assert j["why"] == "judged" and _q(md)["eligibility"]["facts"]["muted_s"] == 300
    md2, _ = _call(_sub(tmp_path, "x"), mute=["--- microphone muted 10:00:00 ---", "--- microphone on 10:06:00 ---"])
    assert _run(_args(md2, _sub(tmp_path, "s2"), minutes="12"), FakeProvider(_answer))["why"] == "muted"


def test_day_and_week_caps_count_slots_and_expired_gives_back(tmp_path):
    a, _ = _call(_sub(tmp_path, "a"))
    b, _ = _call(_sub(tmp_path, "b"), stem="2026-11-26-1400-review.app")
    assert _run(_args(a, tmp_path), FakeProvider(_answer))["state"] == "done"
    j = _run(_args(b, tmp_path), FakeProvider(_answer))
    assert j["why"] == "day_cap"
    # three slots in the last 7 days on other days: week_cap
    rows = [{"stem": "s{}".format(i), "decided": (NOW - dt.timedelta(days=i + 1)).isoformat(), "state": "done"}
            for i in range(3)]
    (tmp_path / "quality-slots.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert _run(_args(b, tmp_path), FakeProvider(_answer))["why"] == "week_cap"
    # a queued row older than expire_hours is an expired call: no slot
    rows = [{"stem": "q", "decided": (NOW - dt.timedelta(hours=30)).isoformat(), "state": "queued"}]
    (tmp_path / "quality-slots.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert _run(_args(b, tmp_path), FakeProvider(_answer))["state"] == "done"


def test_expired_call_is_not_judged_and_holds_no_slot(tmp_path):
    md, _ = _call(tmp_path)
    j = _run(_args(md, tmp_path, "--ended", (NOW - dt.timedelta(hours=25)).isoformat()), FakeProvider(_answer))
    assert j["why"] == "expired"
    assert not (tmp_path / "quality-slots.jsonl").read_text().strip()


def test_wrong_fact_parse_and_validation():
    r = qj.load_rules()["rubric"]
    v = qj.parse_v2(json.dumps(dict(GOOD, useful=1, correct="no", reason_code="wrong_fact")), r)
    assert v["reason_code"] == "wrong_fact" and v["correct"] == "no"
    assert qj.parse_v2(json.dumps(dict(GOOD, useful=6)), r) is None
    assert qj.parse_v2(json.dumps(dict(GOOD, reason_code="made_up")), r) is None
    assert qj.parse_v2(json.dumps(dict(GOOD, correct="maybe")), r) is None
    assert qj.parse_v2("not json", r) is None
    assert qj.parse_v2(json.dumps(dict(GOOD, useful=2, reason_code="good")), r)["reason_code"] == "unclear"
    long = qj.parse_v2(json.dumps(dict(GOOD, reason=" ".join(["word"] * 30))), r)
    assert len(long["reason"].split()) == 15


def test_budget_samples_fewer_tips_then_skips(tmp_path):
    md, _ = _call(tmp_path, n_tips=20)
    rules = qj.load_rules()
    rules["judge"]["budget"]["per_call_usd"] = 0.012
    prov = FakeProvider(_answer)
    j = qj.run(_parse(_args(md, tmp_path)), prov, rules=rules, now=NOW)
    assert j["why"] == "judged" and 3 <= len(j["tips"]) < 20
    assert "missed" not in j                                    # the missed-moments pass is dropped first
    rules["judge"]["budget"]["per_call_usd"] = 0.0001
    md2, _ = _call(_sub(tmp_path, "b"), n_tips=20)
    j2 = qj.run(_parse(_args(md2, _sub(tmp_path, "s2"))), FakeProvider(_answer), rules=rules, now=NOW)
    assert j2["why"] == "budget"


def test_month_cap_from_the_ledger(tmp_path):
    md, _ = _call(tmp_path)
    (tmp_path / "spend-ledger.jsonl").write_text(
        json.dumps({"at": "2026-11-03T10:00:00+0200", "job": "judge", "route": "api", "usd": 0.99}) + "\n"
        + json.dumps({"at": "2026-11-03T10:00:00+0200", "job": "after", "route": "api", "usd": 5}) + "\n")
    assert _run(_args(md, tmp_path), FakeProvider(_answer))["why"] == "budget"


def test_unpriced_model_on_a_metered_route_does_not_run(tmp_path):
    md, _ = _call(tmp_path)
    rules = qj.load_rules()
    rules["judge"]["models"]["api"] = "mystery-model-1"
    prov = FakeProvider(_answer)
    assert qj.run(_parse(_args(md, tmp_path)), prov, rules=rules, now=NOW)["why"] == "budget" and prov.calls == []


def test_plan_route_has_no_usd_cap(tmp_path):
    md, _ = _call(tmp_path)
    (tmp_path / "spend-ledger.jsonl").write_text(json.dumps({"at": "2026-11-03", "job": "judge", "usd": 9}) + "\n")
    a = _args(md, tmp_path)
    a[a.index("--route") + 1] = "code"

    class Code(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.route = "code"
            return c
    j = qj.run(_parse(a), Code(_answer), now=NOW)
    assert j["state"] == "done" and j["cost_usd"] == 0


def test_cap_reached_during_the_run_is_partial(tmp_path):
    md, _ = _call(tmp_path)
    rules = qj.load_rules()

    class Pricey(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.input_tokens = 40000                  # far more than the estimate: $0.08 a request on Sonnet
            return c
    j = qj.run(_parse(_args(md, tmp_path)), Pricey(_answer), rules=rules, now=NOW)
    assert j["state"] == "partial" and j["stopped_by"] == "budget" and 1 <= len(j["tips"]) < 6


def test_another_route_answering_fails_the_run_and_nothing_is_sent(tmp_path):
    md, _ = _call(tmp_path)

    class Switched(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.route = "local"
            return c
    j = _run(_args(md, tmp_path), Switched(_answer))
    assert j["state"] == "failed" and j["error"] == "route_mismatch" and j["send"] is False


def _stopping(sig, after):
    class P(FakeProvider):
        def complete(self, **kw):
            if len(self.calls) == after:
                os.kill(os.getpid(), sig)
            return super().complete(**kw)
    return P(_answer)


def test_call_start_requeues_once_with_exit_75(tmp_path):
    md, _ = _call(tmp_path)
    assert qj.main(_args(md, tmp_path), provider=_stopping(signal.SIGINT, 2)) == qj.REQUEUE_EXIT
    j = _q(md)["judge"]
    assert j["state"] == "queued" and j["stops"] == 1 and len(j["tips"]) == 2
    assert '"queued"' in (tmp_path / "quality-slots.jsonl").read_text()       # the slot is kept


def test_resume_scores_only_unscored_tips_and_keeps_its_slot(tmp_path):
    md, _ = _call(tmp_path)
    j = _run(_args(md, tmp_path), _stopping(signal.SIGINT, 2))
    assert j["state"] == "queued"
    prov = FakeProvider(_answer)
    j2 = _run(_args(md, tmp_path), prov)                       # the call's own slot does not count for day_cap
    assert j2["state"] == "done" and len(j2["tips"]) == 6
    assert len([c for c in prov.calls if "HINTS SHOWN AT" not in c["user"]]) == 4


def test_second_stop_ends_partial(tmp_path):
    md, _ = _call(tmp_path)
    _run(_args(md, tmp_path), _stopping(signal.SIGINT, 2))
    j = _run(_args(md, tmp_path), _stopping(signal.SIGINT, 1))
    assert j["state"] == "partial" and j["stops"] == 2


def test_switch_off_during_run_stops_and_marks_not_sent(tmp_path):
    md, _ = _call(tmp_path)
    j = _run(_args(md, tmp_path), _stopping(signal.SIGTERM, 2))
    assert j["state"] == "partial" and j["send"] is False and len(j["tips"]) == 2
    assert qj.main(_args(md, tmp_path, "--mark", "off")) == 0
    q = _q(md)["judge"]
    assert q["why"] == "off" and q["send"] is False and q["state"] == "partial"
    slots = (tmp_path / "quality-slots.jsonl").read_text()
    assert '"partial"' in slots                                 # requests were sent: the slot is kept


def test_switch_off_while_queued_sends_no_request(tmp_path):
    md, _ = _call(tmp_path)
    _run(_args(md, tmp_path), _stopping(signal.SIGINT, 0))      # stopped before its first answer
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path, "--app-why", "off"), prov)
    assert prov.calls == [] and j["why"] == "off"


def test_merge_keeps_other_sections(tmp_path):
    md, _ = _call(tmp_path)
    qp = md.parent / (md.name[:-3] + ".quality.json")
    qp.write_text(json.dumps({"format_version": 1, "call": {"minutes": 42}, "local": {"tips_shown": 6}, "sent": {"x": 1}}))
    _run(_args(md, tmp_path), FakeProvider(_answer))
    q = _q(md)
    assert q["call"] == {"minutes": 42} and q["local"] == {"tips_shown": 6} and q["sent"] == {"x": 1}
    assert q["judge"]["state"] == "done"


def test_provider_from_env_is_pinned_to_one_route(monkeypatch, tmp_path):
    """The env AIRoute.judgeEnv builds: auto off and a one-route chain, even with a sidecar-config chain and auto on
    elsewhere; a route that cannot run fails, never another AI or the model on this Mac."""
    from livetips_m0 import routing
    monkeypatch.setenv("LT_AI_ROUTE", "openai")
    monkeypatch.setenv("LT_AI_AUTO", "0")
    monkeypatch.setenv("LT_AI_CHAIN", '["openai"]')
    monkeypatch.setenv("LT_LOCAL_FALLBACK", "0")
    monkeypatch.setenv("LT_GEMINI_FALLBACK", "0")
    monkeypatch.setenv("LT_AI_STATE", str(tmp_path / "ai-routes.json"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    p = routing.provider_from_env(job="after")
    assert p.auto is False and p.chain == ["openai"] and not p.gemini_fallback() and not p.local_fallback()
    c = p.complete(model="claude-sonnet-5-5", system=[{"text": "s"}], user="u", max_tokens=10, cache_ttl="5m")
    assert c.error and c.route == "openai"                       # no key: fails on its own route
