"""PB-15 A10 (spec docs/specs/PB-15-call-analysis-presets.md, section 9 "Quality replay", task A10): the bench's budget
guard and judge harness on two synthetic calls, with stub providers (no model call, no spend). Also the prompt parity
table: the replay sends byte for byte the prompt of the app's job (CoreChecks callAnalysisPromptPB15 reads the same
Fixtures/call_analysis_prompt_cases.json). Synthetic data only, never real calls; names Mike and Emily."""
import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from livetips_m0 import call_analysis as CA
from livetips_m0.providers import Completion, FakeProvider

ROOT = Path(__file__).resolve().parents[3]
BENCH = Path(__file__).resolve().parents[1] / "bench" / "call_analysis"
ANALYZER = "api:claude-sonnet-5-5"
JUDGES = ["api:claude-opus-5-5", "openai:gpt-6.1-sol"]


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("call_analysis_replay", BENCH / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def calls(bench):
    return bench.load_calls(bench.load_key())


# --- stub answers ----------------------------------------------------------------------------------------------------

def _first_quote(call, prefer_me=True):
    """A real line of the call, at most 12 words (a quote the validator finds)."""
    ln = next(ln for ln in call["lines"] if ln["me"] == prefer_me)
    return " ".join(ln["text"].split()[:12]), ln["t"]


def key_answer(call, shift=0, na_on=None, invent=False, better="Next time say who owns it and by when."):
    """An analysis answer that gives the key's levels (each numeric level moved by `shift`, clamped to 0..2), a found
    quote for every level 1 or 2, "na" on `na_on` (a misuse when the key does not allow it), and an invented quote on
    the first criterion when `invent`."""
    q, t = _first_quote(call)
    out = []
    for i, (k, row) in enumerate(call["key"].items()):
        lv = row["level"]
        if isinstance(lv, int):
            lv = max(0, min(2, lv + shift))
        if k == na_on:
            lv = "na"
        ev = [{"quote": q, "t": t}] if lv in (1, 2) else []
        if invent and i == 0:
            ev.append({"quote": "we never said these words at all", "t": t})
        out.append({"criterion": k, "level": lv, "explanation": "Because of the line quoted.", "evidence": ev,
                    "better": "" if lv in (2, "na") else better})
    return json.dumps({"criteria": out, "summary": "A short call.", "went_well": [], "next_time": []})


def judge_answer(user, usable=True, supported=True):
    keys = re.findall(r"^- criterion: (\S+)", user, re.M)
    return json.dumps({"items": [{"criterion": k, "usable": usable, "supported": supported} for k in keys]})


class Stub(FakeProvider):
    """One FakeProvider per route; the analyzer and the judges are told apart by model."""

    def __init__(self, analysis, judge=None):
        def respond(model, user):
            if model == "claude-sonnet-5-5":
                return analysis(user)
            return (judge or judge_answer)(user)
        super().__init__(respond)

    def complete(self, **kw):
        c = super().complete(**kw)
        c.route = "openai" if kw["model"].startswith("gpt") else "api"
        return c


def providers(analysis, judge=None):
    s = Stub(analysis, judge)
    return {"api": s, "openai": s}, s


def answers_by_call(calls, **kw):
    """The analysis stub: the key answer of the call whose transcript is in the prompt."""
    by_line = {c["lines"][0]["text"]: c for c in calls}

    def analysis(user):
        call = next(c for first, c in by_line.items() if first in user)
        return key_answer(call, **kw)
    return analysis


# --- synthetic only ----------------------------------------------------------------------------------------------------

def test_two_synthetic_calls_with_a_full_draft_key(bench, calls):
    key = bench.load_key()
    assert key["status"] == "draft"                          # never approved by an agent
    assert [c["id"] for c in calls] == ["regular-weekly-beta", "support-export-uk"]
    presets = bench.load_presets()
    for c in calls:
        assert c["synthetic"] is True and not c["too_short"]
        crit = [x for x in presets[c["preset"]]["criteria"] if x.get("kind") != "flag"]
        assert list(c["key"]) == [x["key"] for x in crit]    # every scored criterion, in file order
        for x in crit:
            row = c["key"][x["key"]]
            assert row["level"] in (0, 1, 2, "na", "not_observed")
            if row["level"] == "na":
                assert x.get("na_allowed") is True            # the key never says na where the preset forbids it
    assert {c["lang"] for c in calls} == {"en", "uk"}


def test_only_the_benchs_own_synthetic_calls_are_read(bench, tmp_path):
    good = bench.load_key()["calls"][0]
    for bad in ({**good, "synthetic": False}, {**good, "file": "../../../../Fixtures/bench/bench-status-sync.md"},
                {**good, "file": str(tmp_path / "x.md")}, {**good, "synthetic": "yes"}):
        with pytest.raises(ValueError):
            bench.load_calls({"status": "draft", "calls": [bad]})
    import inspect
    assert "--calls" not in inspect.getsource(bench.main) and "--key" not in inspect.getsource(bench.main)


def test_bench_files_have_no_long_dash(bench):
    for p in sorted(BENCH.rglob("*")):
        if p.suffix in (".md", ".yaml", ".py"):
            assert chr(0x2014) not in p.read_text(encoding="utf-8"), p


def test_a_sales_call_gets_its_methods_criteria_first(bench):
    """The next calls include two Sales calls: their criteria come from rules/sales.yaml as the app gets them
    (CallAnalysisService: key, name, explain in the call's language), with keys method.<method>.<key>."""
    presets = bench.load_presets()
    sales = yaml.safe_load((ROOT / "rules/sales.yaml").read_text(encoding="utf-8"))
    for method in ("general", "spiced"):
        for lang in ("en", "uk"):
            m = bench.method_criteria(method, lang)
            src = sales["methods"][method]["criteria"]
            assert [c["key"] for c in m] == [c["key"] for c in src] and all(c["name"] and c["explain"] for c in m)
            assert m[0]["name"] == src[0]["name"][lang]
            its = CA.items(presets["sales"], method, m, lang)
            assert [i["key"] for i in its][:len(m)] == ["method.{}.{}".format(method, c["key"]) for c in src]
            assert [i["key"] for i in its][len(m):] == [c["key"] for c in presets["sales"]["criteria"]]
            assert all(i["weight"] == 3 for i in its[:len(m)])
    assert CA.items(presets["sales"], "", [], "en") is None       # never a Sales run without its method


def test_bench_provider_pins_the_route_and_the_model(bench, monkeypatch):
    import os
    from livetips_m0 import routing
    seen = []
    monkeypatch.setattr(routing, "provider_from_env", lambda **kw: seen.append(
        {k: os.environ.get(k) for k in ("LT_AI_ROUTE", "LT_AI_AUTO", "LT_AI_CHAIN", "LT_OPENAI_MODEL")}) or object())
    monkeypatch.delenv("LT_OPENAI_MODEL", raising=False)
    bench.bench_provider("openai:gpt-6.1-sol")
    assert seen[0] == {"LT_AI_ROUTE": "openai", "LT_AI_AUTO": "0", "LT_AI_CHAIN": "openai", "LT_OPENAI_MODEL": "gpt-6.1-sol"}
    assert "LT_OPENAI_MODEL" not in os.environ                   # the environment is given back


# --- prompt parity -----------------------------------------------------------------------------------------------------

def test_prompt_is_the_apps_byte_for_byte():
    table = json.loads((ROOT / "Fixtures/call_analysis_prompt_cases.json").read_text(encoding="utf-8"))
    rules = {p["key"]: p for p in yaml.safe_load(table["rules"])["presets"]}
    assert len(table["cases"]) >= 4
    for c in table["cases"]:
        e = c["expect"]
        lang = CA.transcript_lang(c["lines"])
        its = CA.items(rules[c["preset"]], c["method_key"], c["method"], lang)
        assert lang == e["lang"] and [i["key"] for i in its] == e["keys"], c["name"]
        p = CA.prompt(rules[c["preset"]], its, c["lines"])
        assert p == {"system": e["system"], "user": e["user"], "sent": e["sent"]}, c["name"]


def test_a_call_over_the_cap_is_refused_not_cut():
    lines = [{"t": "10:00:00", "text": "x" * 100, "me": True, "lang": "en"}] * 300
    preset = {"name_en": "P", "criteria": [{"key": "a", "weight": 1, "name_en": "A"}]}
    with pytest.raises(ValueError):
        CA.prompt(preset, CA.items(preset), lines)


# --- budget guard ------------------------------------------------------------------------------------------------------

def test_dry_run_is_the_default_and_sends_nothing(bench, calls):
    pv, s = providers(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, JUDGES, providers=pv, max_usd=5.0)
    assert res["state"] == "dry_run" and res["requests_sent"] == 0 and s.calls == []
    # worst case per call: the analysis twice (one retry) and each judge once
    assert res["plan"]["requests"] == len(calls) * (2 + len(JUDGES)) and res["plan"]["usd"] > 0


def test_over_the_cap_is_refused_before_any_request(bench, calls):
    pv, s = providers(answers_by_call(calls))
    plan = bench.plan(calls, ANALYZER, JUDGES)
    res = bench.run(calls, ANALYZER, JUDGES, providers=pv, max_usd=plan["usd"] * 0.9, live=True)
    assert res["state"] == "refused" and res["why"] == "over_budget" and s.calls == []
    res = bench.run(calls, ANALYZER, JUDGES, providers=pv, max_usd=5.0, max_requests=plan["requests"] - 1, live=True)
    assert res["state"] == "refused" and res["why"] == "too_many_requests" and s.calls == []


def test_an_unpriced_model_on_a_metered_route_is_refused(bench, calls):
    pv, s = providers(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, ["api:claude-unknown-9"], providers=pv, max_usd=100.0, live=True)
    assert res["state"] == "refused" and res["why"] == "unpriced" and res["unpriced"] == ["claude-unknown-9"]
    assert s.calls == []
    # an account route has no spend: only the request cap guards it
    plan = bench.plan(calls, "code:claude-sonnet-5-5", ["code:claude-unknown-9"])
    assert plan["usd"] == 0.0 and plan["unpriced"] == []


def test_the_run_stops_when_the_spend_reaches_the_cap(bench, calls):
    class Costly(Stub):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.input_tokens, c.output_tokens = 2_500_000, 0      # $5 a request on Sonnet, far over the estimate
            return c
    s = Costly(answers_by_call(calls))
    plan = bench.plan(calls, ANALYZER, JUDGES)
    assert plan["usd"] < 4.5
    res = bench.run(calls, ANALYZER, JUDGES, providers={"api": s, "openai": s}, max_usd=4.5, live=True)
    # the spend is counted from what the route reports, and nothing more is sent once it is over the cap
    assert res["state"] == "stopped" and res["why"] == "budget"
    assert res["requests_sent"] == len(s.calls) == 1 and abs(res["usd"] - 5.0) < 1e-6
    assert res["bar"]["met"] is False


def test_a_route_error_stops_the_run_and_is_not_scored(bench, calls):
    class Rejected(Stub):
        def complete(self, **kw):
            c = super().complete(**kw)
            if kw["model"] == "gpt-6.1-sol":
                c.text, c.error = "", "HTTP 401: invalid api key"
            return c
    s = Rejected(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, JUDGES, providers={"api": s, "openai": s}, max_usd=5.0, live=True)
    # the first call's analysis and judge A, then judge B is rejected: nothing more is sent, no retry
    assert res["state"] == "stopped" and res["why"] == "route" and res["route_error"] == "auth"
    assert len(s.calls) == res["requests_sent"] == 3 and res["bar"]["met"] is False
    # an error on the analysis is not a malformed answer: no retry either
    s = Rejected(lambda user: "x")
    res = bench.run(calls, "openai:gpt-6.1-sol", ["api:claude-opus-5-5"], providers={"api": s, "openai": s},
                    max_usd=5.0, live=True)
    assert res["state"] == "stopped" and len(s.calls) == 1 and res["metrics"]["failed_runs"] == 0


def test_an_answer_from_another_route_or_model_stops_the_run(bench, calls):
    class Switched(Stub):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.route, c.switched_from = "code", "api"
            return c
    s = Switched(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, JUDGES, providers={"api": s, "openai": s}, max_usd=5.0, live=True)
    assert res["state"] == "stopped" and res["route_error"] == "route_mismatch" and len(s.calls) == 1

    class OtherModel(Stub):
        def complete(self, **kw):
            c = super().complete(**kw)
            if kw["model"].startswith("gpt"):
                c.model = "gpt-6-luna"                           # the After the call model answered, not the judge's
            return c
    s = OtherModel(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, JUDGES, providers={"api": s, "openai": s}, max_usd=5.0, live=True)
    assert res["state"] == "stopped" and res["route_error"] == "model_mismatch" and len(s.calls) == 3


# --- judge harness and the bar -----------------------------------------------------------------------------------------

def run_live(bench, calls, analysis, judge=None, **kw):
    pv, s = providers(analysis, judge)
    res = bench.run(calls, ANALYZER, JUDGES, providers=pv, max_usd=5.0, live=True, **kw)
    return res, s


def test_answers_that_match_the_key_pass_every_quality_check(bench, calls):
    res, s = run_live(bench, calls, answers_by_call(calls))
    m = res["metrics"]
    assert res["state"] == "done" and res["requests_sent"] == len(s.calls) == len(calls) * 3
    assert m["agreement"] == 1.0 and m["na_misuse"] == 0 and m["invented_quotes"] == 0 and m["failed_runs"] == 0
    assert m["better_due"] > 0 and m["better_usable"] == 1.0
    assert m["judges"]["api:claude-opus-5-5"]["usable"] == 1.0 and m["judges_agree"] == 1.0
    checks = res["bar"]["checks"]
    assert checks["agreement"] and checks["na"] and checks["quotes"] and checks["better"] and checks["no_failed_runs"]
    # two draft calls are never a go: the bar needs 12 calls, 2 per preset, and an approved key
    assert checks["twelve_calls"] is False and checks["key_approved"] is False and res["bar"]["met"] is False


def test_the_bar_is_met_only_with_twelve_calls_two_per_preset_and_an_approved_key(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls))
    presets = ["regular", "sales", "project", "cs", "recruiting", "support"]
    full = [{"id": "{}-{}".format(p, i), "preset": p} for p in presets for i in (1, 2)]
    assert bench.bar(res["metrics"], full, "approved", "done")["met"] is True
    assert bench.bar(res["metrics"], full, "draft", "done")["met"] is False
    assert bench.bar(res["metrics"], full[:-1], "approved", "done")["met"] is False
    assert bench.bar(res["metrics"], full[:-1] + [{"id": "x", "preset": "regular"}], "approved", "done")["met"] is False
    assert bench.bar(res["metrics"], full, "approved", "stopped")["met"] is False


def test_levels_off_by_two_steps_break_agreement(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls, shift=-2))
    m = res["metrics"]
    assert m["agreement"] < 0.8 and res["bar"]["checks"]["agreement"] is False
    assert m["disagreements"] and set(m["disagreements"][0]) == {"call", "criterion", "key", "model"}
    res, _ = run_live(bench, calls, answers_by_call(calls, shift=-1))
    assert res["metrics"]["agreement"] >= 0.8                 # within one step agrees


def test_na_where_the_key_does_not_allow_it_is_counted(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls, na_on="goal"))
    m = res["metrics"]
    assert m["na_misuse"] == 1 and res["bar"]["checks"]["na"] is False
    # the validator already turns it into not_observed (goal has no na_allowed); the misuse is the model's raw answer
    assert {"call": "regular-weekly-beta", "criterion": "goal", "key": 2, "model": "not_observed"} in m["disagreements"]


def test_invented_quotes_are_counted_on_the_raw_answer(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls, invent=True))
    m = res["metrics"]
    assert m["invented_quotes"] == len(calls) and m["quotes"] > m["invented_quotes"]
    assert res["bar"]["checks"]["quotes"] is False
    assert m["agreement"] == 1.0                              # the validator dropped them, the levels still stand


def test_better_phrase_usable_needs_both_judges_and_a_phrase(bench, calls):
    class Split(Stub):                                        # judge A says yes, judge B says no
        def complete(self, **kw):
            c = super().complete(**kw)
            if kw["model"] == "gpt-6.1-sol":
                c.text = judge_answer(kw["user"], usable=False)
            return c
    s = Split(answers_by_call(calls))
    res = bench.run(calls, ANALYZER, JUDGES, providers={"api": s, "openai": s}, max_usd=5.0, live=True)
    m = res["metrics"]
    assert m["judges"]["api:claude-opus-5-5"]["usable"] == 1.0 and m["judges"]["openai:gpt-6.1-sol"]["usable"] == 0.0
    assert m["better_usable"] == 0.0 and m["judges_agree"] == 0.0 and res["bar"]["checks"]["better"] is False
    # an empty phrase where one is due is never usable, whatever the judges say
    res, _ = run_live(bench, calls, answers_by_call(calls, better=""))
    assert res["metrics"]["better_due"] > 0 and res["metrics"]["better_usable"] == 0.0


def test_a_malformed_judge_answer_counts_as_not_usable(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls), judge=lambda user: "not json")
    m = res["metrics"]
    assert m["better_due"] > 0 and m["better_usable"] == 0.0 and m["judge_errors"] == len(calls) * len(JUDGES)


def test_a_malformed_analysis_is_asked_again_once_then_failed(bench, calls):
    res, s = run_live(bench, calls, lambda user: "not json")
    m = res["metrics"]
    assert m["failed_runs"] == len(calls) and m["agreement"] == 0.0 and res["bar"]["checks"]["no_failed_runs"] is False
    assert len(s.calls) == len(calls) * 2                     # no judge asked about a failed run


def test_thin_evidence_share_and_threshold_sweep(bench, calls):
    res, _ = run_live(bench, calls, answers_by_call(calls))
    t = res["metrics"]["thin"]
    assert set(t["sweep"]) == {"0.3", "0.4", "0.5", "0.6"} and t["threshold"] == 0.5
    assert t["share"] == t["sweep"]["0.5"] == 0.0 and len(t["observed_share"]) == len(calls)
    # every level not_observed: thin at every threshold
    def none(user):
        call = next(c for c in calls if c["lines"][0]["text"] in user)
        return json.dumps({"criteria": [{"criterion": k, "level": "not_observed"} for k in call["key"]]})
    res, _ = run_live(bench, calls, none)
    assert res["metrics"]["thin"]["share"] == 1.0 and res["metrics"]["thin"]["sweep"]["0.3"] == 1.0


def test_repeat_measures_run_to_run_stability(bench, calls):
    res, s = run_live(bench, calls, answers_by_call(calls), repeat=2)
    assert res["metrics"]["stability"] == 1.0 and len(s.calls) == len(calls) * 2 * 3
    res, _ = run_live(bench, calls, answers_by_call(calls))
    assert res["metrics"]["stability"] is None


def test_results_hold_no_call_text_and_no_paths(bench, calls, tmp_path, monkeypatch):
    res, _ = run_live(bench, calls, answers_by_call(calls))
    assert res["per_call"][0]["usd"] is not None and res["usd_per_analysis"] > 0
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    p = bench.save(res)
    again = bench.save(res)
    assert again != p and again.name.endswith("-2.json")
    text = p.read_text(encoding="utf-8")
    for c in calls:
        for ln in c["lines"]:
            words = ln["text"].split()
            for i in range(len(words) - 2):
                assert " ".join(words[i:i + 3]) not in text, ln["text"]
    assert "Because of the line" not in text and "Next time say" not in text and "A short call" not in text
    assert ":\\" not in text and "/Users/" not in text and "/home/" not in text
    assert "| Agreement within one step |" in bench.table(res)
