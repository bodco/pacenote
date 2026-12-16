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

    def fake(a, provider, rules=None, now=None, restore=True):
        captured["a"] = a
        return {"state": "x"}
    qj.run = fake
    try:
        qj.main(argv, provider=object())
    finally:
        qj.run = orig
    return captured["a"]


def _q(md):
    return json.loads((md.parent / (md.name[:-3] + ".quality.json")).read_text(encoding="utf-8"))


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
    (tmp_path / "quality-slots.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert _run(_args(b, tmp_path), FakeProvider(_answer))["why"] == "week_cap"
    # a queued row older than expire_hours is an expired call: no slot
    rows = [{"stem": "q", "decided": (NOW - dt.timedelta(hours=30)).isoformat(), "state": "queued"}]
    (tmp_path / "quality-slots.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert _run(_args(b, tmp_path), FakeProvider(_answer))["state"] == "done"


def test_expired_call_is_not_judged_and_holds_no_slot(tmp_path):
    md, _ = _call(tmp_path)
    j = _run(_args(md, tmp_path, "--ended", (NOW - dt.timedelta(hours=25)).isoformat()), FakeProvider(_answer))
    assert j["why"] == "expired"
    assert not (tmp_path / "quality-slots.jsonl").read_text(encoding="utf-8").strip()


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
        + json.dumps({"at": "2026-11-03T10:00:00+0200", "job": "after", "route": "api", "usd": 5}) + "\n", encoding="utf-8")
    assert _run(_args(md, tmp_path), FakeProvider(_answer))["why"] == "budget"


def test_unpriced_model_on_a_metered_route_does_not_run(tmp_path):
    md, _ = _call(tmp_path)
    rules = qj.load_rules()
    rules["judge"]["models"]["api"] = "mystery-model-1"
    prov = FakeProvider(_answer)
    assert qj.run(_parse(_args(md, tmp_path)), prov, rules=rules, now=NOW)["why"] == "budget" and prov.calls == []


def test_plan_route_has_no_usd_cap(tmp_path):
    md, _ = _call(tmp_path)
    (tmp_path / "spend-ledger.jsonl").write_text(json.dumps({"at": "2026-11-03", "job": "judge", "usd": 9}) + "\n", encoding="utf-8")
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
    j = qj.run(_parse(_args(md, tmp_path)), Switched(_answer), rules=_sending(), now=NOW)  # send would be on
    assert j["state"] == "failed" and j["error"] == "route_mismatch" and j["send"] is False


def _failing(err, good_first=0):
    """Answers the first `good_first` requests, then every request comes back with `err`."""
    class P(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            if len(self.calls) > good_first:
                c.error, c.text = err, ""
            return c
    return P(_answer)


def test_route_out_ends_the_run_at_the_first_request(tmp_path):
    md, _ = _call(tmp_path, n_tips=20, n_lines=320)
    prov = _failing("HTTP 401 authentication_error: invalid x-api-key")
    j = _run(_args(md, tmp_path), prov)
    assert len(prov.calls) == 1 and "missed" not in j                    # no further tips, no missed-moments pass
    assert j["state"] == "failed" and j["stopped_by"] == "route" and j["route_error"] == "auth"


def test_two_errors_in_a_row_end_the_run(tmp_path):
    md, _ = _call(tmp_path, n_tips=20, n_lines=320)
    prov = _failing("HTTP 401")                                          # not an out reason on api: the streak ends it
    j = _run(_args(md, tmp_path), prov)
    assert len(prov.calls) == 2 and j["state"] == "failed" and j["route_error"] == "errors"


def test_route_failing_after_scored_tips_is_partial(tmp_path):
    md, _ = _call(tmp_path, n_tips=20, n_lines=320)
    prov = _failing("credit balance is too low", good_first=2)
    j = qj.run(_parse(_args(md, tmp_path)), prov, rules=_sending(), now=NOW)
    assert len(prov.calls) == 3 and j["state"] == "partial" and len(j["tips"]) == 2 and "missed" not in j
    assert j["send"] is True and j["route_error"] == "credit"


def test_missed_moments_list_every_shown_card_not_only_the_sampled_tips(tmp_path):
    md, tips = _call(tmp_path, n_tips=30, n_lines=320)
    extra = [{"engine": "app", "kind": "agenda", "uid": "a1", "src": "10:31:10", "at": "10:31:10", "gist": "x"},
             {"engine": "app", "kind": "tip", "uid": "r1", "src": "10:31:40", "at": "10:31:40", "gist": "y"},
             {"kind": "retract", "uid": "r1", "at": "10:31:45"}]
    with tips.open("a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in extra))
    prov = FakeProvider(_answer)
    rules = qj.load_rules()
    rules["judge"]["budget"]["per_call_usd"] = 5.0
    rules["judge"]["budget"]["per_month_usd"] = 5.0
    j = qj.run(_parse(_args(md, tmp_path)), prov, rules=rules, now=NOW)
    missed = [c["user"] for c in prov.calls if "HINTS SHOWN AT" in c["user"]]
    assert len(prov.calls) - len(missed) == 20 and len(missed) == 1 and j["state"] == "done"
    shown = missed[0].split("\n", 1)[0][len("HINTS SHOWN AT: "):].split(", ")
    assert len(shown) == 31 and "10:31:10" in shown and "10:31:40" not in shown   # 30 tips and the agenda card


def test_rows_that_are_not_cards_never_count_as_shown(tmp_path):
    """Review r1 B1: the call picture (`situation`, written on every change, every 10 s at most) and `consent` rows
    are not cards. They must not inflate tips_shown nor fill the hint list, or the missed pass finds nothing."""
    md, tips = _call(tmp_path, n_tips=8, n_lines=400)
    extra = []
    for k in range(60):                                        # a call picture change every 40 s over 40 minutes
        s = 10 + k * 40
        t = "10:{:02d}:{:02d}".format(s // 60, s % 60)
        extra.append({"t": t, "decisions": ["d{}".format(k)], "schema_version": 1, "engine": "app",
                      "kind": "situation", "at": t})
        extra.append({"kind": "deal", "method": "bant", "schema_version": 1, "engine": "app", "t": t, "at": t})
    extra.append({"kind": "consent", "mode": "said", "at": "2026-11-26T10:00:05Z", "recorded": True, "source": "app"})
    extra.append({"engine": "app", "kind": "ack", "at": "10:20:00"})
    with tips.open("a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in extra))
    recs = [json.loads(x) for x in tips.read_text(encoding="utf-8").splitlines()]
    assert qj.shown_count(recs) == 8
    assert qj.shown_times(recs) == [i * 60 + 30 + 36000 for i in range(8)]
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path), prov)
    assert j["state"] == "done" and _q(md)["eligibility"]["facts"]["tips_shown"] == 8
    missed = [c["user"] for c in prov.calls if "HINTS SHOWN AT" in c["user"]]
    shown = missed[0].split("\n", 1)[0][len("HINTS SHOWN AT: "):].split(", ")
    assert shown == ["10:0{}:30".format(i) for i in range(8)]


def test_card_kinds_follow_the_analytics_catalog(tmp_path):
    import yaml
    cat = yaml.safe_load((qj.RULES / "analytics.yaml").read_text(encoding="utf-8"))["values"]["tip_shown.kind"]
    assert qj.CARD_KINDS == (set(cat) - qj.NOT_CARDS) | set(qj.JUDGED_KINDS)
    assert set(qj._CARD_KINDS_FALLBACK) == set(cat) - qj.NOT_CARDS          # the fallback mirrors the catalog
    assert qj.card_kinds(tmp_path) == frozenset(qj._CARD_KINDS_FALLBACK) | set(qj.JUDGED_KINDS)   # no file: fallback
    assert qj.is_card({"kind": "coachMoney"}) and not qj.is_card({"kind": "situation"})
    assert not qj.is_card({"kind": "tip", "partial": True}) and not qj.is_card({"kind": "notice"})


@pytest.mark.parametrize("route,env,want", [
    ("api", {}, "claude-sonnet-5-5"),
    ("code", {}, "sonnet"),
    ("openai", {"LT_OPENAI_MODEL": "gpt-6-luna", "OPENAI_API_KEY": "test-not-a-key"}, "gpt-6-luna"),
    ("gemini", {"LT_GEMINI_MODEL": "gemini-3.5-flash-lite", "GEMINI_API_KEY": "test-not-a-key"},
     "gemini-3.5-flash-lite"),
])
def test_per_route_model_choice(monkeypatch, tmp_path, route, env, want):
    """Spec section 7: the judge sends judge.models.api of rules/quality.yaml; api runs it as is, code maps it with
    cc_model (sonnet), OpenAI and Gemini keep the user's saved After the call model of the pinned environment."""
    from livetips_m0 import routing
    monkeypatch.setenv("LT_AI_ROUTE", route)
    monkeypatch.setenv("LT_AI_AUTO", "0")
    monkeypatch.setenv("LT_AI_CHAIN", json.dumps([route]))
    monkeypatch.setenv("LT_AI_STATE", str(tmp_path / "ai-routes.json"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    models = qj.load_rules()["judge"]["models"]
    assert models["api"] == "claude-sonnet-5-5"
    p = routing.provider_from_env(job="after")
    assert p.describe(models["api"])["model"] == want


@pytest.mark.parametrize("route", ["api", "code"])
def test_few_judgeable_tips_skip_as_few_tips_on_every_route(tmp_path, route):
    md, tips = _call(tmp_path, n_tips=1)
    with tips.open("a", encoding="utf-8") as f:
        for i in range(5):
            f.write(json.dumps({"engine": "app", "kind": "agenda", "uid": "a{}".format(i), "src": "10:0{}:10".format(i),
                                "at": "10:0{}:10".format(i), "gist": "x"}) + "\n")
    a = _args(md, tmp_path)
    a[a.index("--route") + 1] = route
    prov = FakeProvider(_answer)
    j = _run(a, prov)
    assert j["why"] == "few_tips" and j["state"] == "not_eligible" and prov.calls == []
    assert _q(md)["eligibility"]["why"] == "few_tips"
    slots = tmp_path / "quality-slots.jsonl"
    assert not slots.exists() or '"running"' not in slots.read_text(encoding="utf-8")


def _stopping(sig, after):
    class P(FakeProvider):
        def complete(self, **kw):
            if len(self.calls) == after:
                signal.raise_signal(sig)      # in-process on every OS (os.kill on Windows terminates pytest)
            return super().complete(**kw)
    return P(_answer)


def test_call_start_requeues_once_with_exit_75(tmp_path):
    md, _ = _call(tmp_path)
    assert qj.main(_args(md, tmp_path), provider=_stopping(signal.SIGINT, 2)) == qj.REQUEUE_EXIT
    j = _q(md)["judge"]
    assert j["state"] == "queued" and j["stops"] == 1 and len(j["tips"]) == 2
    assert '"queued"' in (tmp_path / "quality-slots.jsonl").read_text(encoding="utf-8")       # the slot is kept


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
    j = qj.run(_parse(_args(md, tmp_path)), _stopping(signal.SIGTERM, 2), rules=_sending(), now=NOW)  # send would be on
    assert j["state"] == "partial" and j["send"] is False and len(j["tips"]) == 2
    assert qj.main(_args(md, tmp_path, "--mark", "off")) == 0
    q = _q(md)["judge"]
    assert q["why"] == "off" and q["send"] is False and q["state"] == "partial"
    slots = (tmp_path / "quality-slots.jsonl").read_text(encoding="utf-8")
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
    qp.write_text(json.dumps({"format_version": 1, "call": {"minutes": 42}, "local": {"tips_shown": 6}, "sent": {"x": 1}}), encoding="utf-8")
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


# --- review r2 B1: spec 4.5, no score leaves the Mac before the replay; non-blocking 1: an odd answer ---------------

def _sending():
    """The shipped rules with judge.send_scores on (what the 4.5 replay task will turn on)."""
    r = qj.load_rules()
    r["judge"] = dict(r["judge"], send_scores=True)
    return r


def test_shipped_rules_hold_the_scores_until_the_replay():
    assert qj.load_rules()["judge"]["send_scores"] is False


@pytest.mark.parametrize("value", [None, "false", "true", 1])
def test_send_scores_only_a_strict_true_sends(tmp_path, value):
    md, _ = _call(tmp_path)
    r = qj.load_rules()
    r["judge"] = {k: v for k, v in r["judge"].items() if k != "send_scores"}
    if value is not None:
        r["judge"]["send_scores"] = value
    j = qj.run(_parse(_args(md, tmp_path)), FakeProvider(_answer), rules=r, now=NOW)
    assert j["state"] == "done" and j["send"] is False and j["send_held"] == "not_validated"


def test_done_run_is_not_sent_with_the_flag_off_and_sent_with_it_on(tmp_path):
    md, _ = _call(tmp_path)
    j = _run(_args(md, tmp_path), FakeProvider(_answer))
    assert j["state"] == "done" and j["why"] == "judged" and len(j["tips"]) == 6
    assert j["send"] is False and j["send_held"] == "not_validated"
    q = _q(md)["judge"]
    assert q["send"] is False and q["send_held"] == "not_validated"
    md2, _ = _call(_sub(tmp_path, "on"))
    j2 = qj.run(_parse(_args(md2, _sub(tmp_path, "s2"))), FakeProvider(_answer), rules=_sending(), now=NOW)
    assert j2["state"] == "done" and j2["send"] is True and "send_held" not in j2


@pytest.mark.parametrize("sending", [False, True])
def test_resumed_run_skipped_keeps_send_off_while_the_flag_is_off(tmp_path, sending):
    md, _ = _call(tmp_path)
    qpath = md.parent / (md.name[:-3] + ".quality.json")
    qj.write_quality(qpath, {"judge": {"state": "queued", "stops": 1, "requests": 2, "decided": qj._iso(NOW),
                                       "tips": [dict(GOOD, uid="t0", kind="tip", at="10:00:30", lag_s=0)]}})
    j = qj.run(_parse(_args(md, tmp_path, "--app-why", "economy")), FakeProvider(_answer),
               rules=_sending() if sending else None, now=NOW)
    assert j["why"] == "economy" and j["state"] == "partial" and j["send"] is sending


def test_unhashable_answer_counts_as_an_error_and_the_run_goes_on(tmp_path):
    md, _ = _call(tmp_path)
    bad = dict(GOOD, correct=["yes"])
    n = {"i": 0}

    def answer(model, user):
        if "HINTS SHOWN AT" in user:
            return _answer(model, user)
        n["i"] += 1
        return json.dumps(bad if n["i"] == 1 else GOOD)
    rubric = qj.load_rules()["rubric"]
    assert qj.parse_v2(json.dumps(bad), rubric) is None
    assert qj.parse_v2(json.dumps(dict(GOOD, reason_code={"a": 1})), rubric) is None
    j = _run(_args(md, tmp_path), FakeProvider(answer))
    assert j["errors"] == 1 and len(j["tips"]) == 5 and j["state"] == "partial" and j["requests"] == 7


def test_exception_during_the_run_ends_it_failed_not_running(tmp_path):
    md, _ = _call(tmp_path)

    class Boom(FakeProvider):
        def complete(self, **kw):
            if len(self.calls) == 1:
                raise RuntimeError("provider bug")
            return super().complete(**kw)
    j = qj.run(_parse(_args(md, tmp_path)), Boom(_answer), rules=_sending(), now=NOW)
    assert j["state"] == "failed" and j["error"] == "RuntimeError" and j["send"] is False and j["requests"] == 1
    assert _q(md)["judge"]["state"] == "failed"
    slots = [json.loads(x) for x in (tmp_path / "quality-slots.jsonl").read_text(encoding="utf-8").splitlines()]
    assert slots[-1]["state"] == "failed"


def test_failure_log_names_the_code_but_never_the_message(tmp_path, capsys):
    md, _ = _call(tmp_path)

    class Leaky(FakeProvider):
        def complete(self, **kw):
            raise ValueError("Mike said the budget is 40k")   # a message that could carry call words
    j = _run(_args(md, tmp_path), Leaky(_answer))
    err = capsys.readouterr().err
    assert j["error"] == "ValueError"
    assert "judge failed: ValueError at test_quality_judge_pb92.py:" in err and "quality_judge.py:" in err
    assert "Mike" not in err and "budget" not in err


# --- every live call reaches a final state (review round 5, B1) ----------------------------------------------------------

def _final(q):
    """CallQualityEvents.isFinal of CQ4 (main): the judge's state is final, or CQ2's decision says not eligible."""
    j = q.get("judge") or {}
    if j.get("state"):
        return j["state"] in qj.FINAL_STATES
    return (q.get("eligibility") or {}).get("eligible") is False


def test_project_with_the_ai_off_gets_a_final_skip_and_no_request(tmp_path):
    md, _ = _call(tmp_path)
    qp = md.parent / (md.name[:-3] + ".quality.json")
    qp.write_text(json.dumps({"format_version": 1, "call": {"minutes": 42}, "local": {"tips_shown": 6}}), encoding="utf-8")
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path, "--app-why", "no_route"), prov)
    q = _q(md)
    assert prov.calls == [] and j["state"] == "not_eligible" and j["why"] == "no_route"
    assert _final(q) and q["call"] == {"minutes": 42} and q["local"] == {"tips_shown": 6}


def test_failure_before_the_first_write_ends_failed_and_gives_the_slot_back(tmp_path, capsys, monkeypatch):
    md, _ = _call(tmp_path)

    def broken(*a, **kw):
        raise OSError("disk said no about Sarah's call")
    monkeypatch.setattr(qj, "load_call", broken)
    assert qj.main(_args(md, tmp_path), provider=FakeProvider(_answer)) == 1
    j = _q(md)["judge"]
    assert j["state"] == "failed" and j["why"] == "failed" and j["error"] == "OSError" and _final(_q(md))
    slots = tmp_path / "quality-slots.jsonl"
    assert not slots.exists() or md.name[:-3] not in slots.read_text(encoding="utf-8")      # nothing was sent: no slot held
    err = capsys.readouterr().err
    assert "judge failed: OSError" in err and "Sarah" not in err


def test_failure_does_not_overwrite_a_final_state(tmp_path):
    md, _ = _call(tmp_path)
    _run(_args(md, tmp_path), FakeProvider(_answer))
    assert _q(md)["judge"]["state"] == "done"
    qj.fail(_parse(_args(md, tmp_path)), RuntimeError("late"))
    assert _q(md)["judge"]["state"] == "done"


def test_signals_are_ignored_after_the_run_until_main_ends(tmp_path):
    md, _ = _call(tmp_path)
    before = signal.getsignal(signal.SIGINT)
    j = qj.run(_parse(_args(md, tmp_path)), FakeProvider(_answer), now=NOW, restore=False)
    try:
        assert j["state"] == "done" and signal.getsignal(signal.SIGINT) is signal.SIG_IGN    # a late SIGINT is harmless
        signal.raise_signal(signal.SIGINT)     # in-process on every OS (os.kill on Windows terminates pytest)
        assert _q(md)["judge"]["state"] == "done"
    finally:
        signal.signal(signal.SIGINT, before)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
    assert qj.main(_args(md, tmp_path), provider=FakeProvider(_answer)) == 0
    assert signal.getsignal(signal.SIGINT) is before                                       # main() puts them back


def _qfile(d, stem, body):
    d.mkdir(parents=True, exist_ok=True)
    (d / (stem + ".quality.json")).write_text(json.dumps(body), encoding="utf-8")


def test_leftovers_at_launch(tmp_path):
    live = tmp_path / "live"
    call = live / "2026-11-25-weekly"
    work = call / ".work"
    now = dt.datetime(2026, 11, 26, 15, 0, tzinfo=dt.timezone.utc)
    call.mkdir(parents=True)
    for stem in ("2026-11-25-1000-a.app", "2026-11-25-1100-b.app", "2026-11-25-1200-c.app", "2026-11-25-1300-d.app",
                 "2026-11-25-1400-e.app"):
        (call / (stem + ".md")).write_text("# Live transcript\n", encoding="utf-8")
    _qfile(work, "2026-11-25-1000-a.app", {"format_version": 1, "local": {}, "call": {
        "ended": "2026-11-25T10:40:00Z", "minutes": 42, "type": "sales", "brief": "chosen", "sheet": "quick"}})
    _qfile(work, "2026-11-25-1100-b.app", {"format_version": 1, "judge": {"state": "done"}})
    _qfile(work, "2026-11-25-1200-c.app", {"format_version": 1, "eligibility": {"eligible": False, "why": "short"}})
    _qfile(work, "2026-11-25-1300-d.app", {"format_version": 1, "judge": {
        "state": "running", "decided": "2026-11-25T13:50:00Z", "started": "2026-11-25T13:50:00Z", "requests": 2}})
    _qfile(work, "2026-11-25-1400-e.app", {"format_version": 1, "judge": {"state": "queued", "stops": 1},
                                           "call": {"ended": "2026-11-25T14:30:00Z"}})
    _qfile(work, "2026-11-25-1600-gone.app", {"format_version": 1})                   # no transcript: left alone
    _qfile(live, "2026-11-01-0900-old.app", {"format_version": 1})                    # older than 14 days: not read
    (live / "2026-11-01-0900-old.app.md").write_text("x", encoding="utf-8")
    out = qj.leftovers([live, tmp_path / "missing"], tmp_path, now=now)
    got = {os.path.basename(r["md"]): r["ended"] for r in out}
    assert got == {"2026-11-25-1000-a.app.md": "2026-11-25T10:40:00Z", "2026-11-25-1400-e.app.md": "2026-11-25T14:30:00Z"}
    a = next(r for r in out if r["md"].endswith("1000-a.app.md"))
    assert (a["minutes"], a["type"], a["brief"]) == (42, "sales", "chosen") and "sheet" not in a   # CQ2's call facts
    d = json.loads((work / "2026-11-25-1300-d.app.quality.json").read_text(encoding="utf-8"))["judge"]
    assert d["state"] == "failed" and d["send"] is False and _final({"judge": d})       # a run the quit cut off
    assert '"failed"' in (tmp_path / "quality-slots.jsonl").read_text(encoding="utf-8")                # it sent requests: slot kept


def test_leftover_cli_prints_the_list(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(qj, "_now", lambda: dt.datetime(2026, 11, 26, 15, 0, tzinfo=dt.timezone.utc))  # fixed clock
    live = tmp_path / "live"
    _qfile(live, "2026-11-26-1000-x.app", {"format_version": 1})
    (live / "2026-11-26-1000-x.app.md").write_text("x", encoding="utf-8")
    assert qj.main(["--leftover", str(live), "--state-dir", str(tmp_path)]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [os.path.basename(r["md"]) for r in rows] == ["2026-11-26-1000-x.app.md"] and rows[0]["ended"]


def test_leftover_queued_again_after_expire_hours_is_closed_as_expired(tmp_path):
    md, _ = _call(tmp_path)
    prov = FakeProvider(_answer)
    j = _run(_args(md, tmp_path, "--ended", "2026-11-25T10:00:00Z"), prov)
    assert prov.calls == [] and j["why"] == "expired" and _final(_q(md))


def test_cq2_file_to_a_final_judge_state(tmp_path):
    """CQ2 (PB-91, main) writes the file with no eligibility; the judge's skip makes it final for CQ4 (PB-93).
    Skipped on this branch alone: livetips_m0.quality comes with main."""
    quality = pytest.importorskip("livetips_m0.quality")
    md, _ = _call(tmp_path)
    assert quality.main(["--md", str(md), "--write", "--minutes", "42", "--brief", "chosen"]) == 0
    q = _q(md)
    assert "eligibility" not in q and not _final(q)                 # CQ2 alone: CQ4 would wait
    _run(_args(md, tmp_path, "--app-why", "no_route"), FakeProvider(_answer))
    q = _q(md)
    assert _final(q) and q["judge"]["why"] == "no_route" and "local" in q and q["call"]["minutes"] == 42
