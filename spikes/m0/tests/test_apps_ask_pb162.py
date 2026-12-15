"""PB-162 T7 (docs/specs/PB-162-ai-routes-v1.md 5.1, 5.2, 5.3, 5.5): the engine entry of `ask`. The request and the
result JSON round-trip on the shared fixtures (Fixtures/pb162_ask_fixtures.json, CoreChecks aiRoutesPB162 reads the same
file), the order of `ask` equals `prep`, and the ask provider takes the `prep` route and models. Fake legs only."""
import copy
import json
import time
from pathlib import Path

import pytest

from livetips_m0 import apps_ask as A
from livetips_m0 import routing as R
from livetips_m0.providers import Completion, Provider

FIX = json.loads((Path(__file__).resolve().parents[3] / "Fixtures" / "pb162_ask_fixtures.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("req", FIX["requests"])
def test_request_round_trip(req):
    parsed = A.parse_request(req)
    assert A.dump_request(parsed) == req
    assert json.loads(json.dumps(A.dump_request(A.parse_request(json.loads(json.dumps(req)))))) == req


def test_envelope_round_trip():
    assert A.dump_envelope(A.parse_envelope(FIX["envelope"])) == FIX["envelope"]


def test_fallback_defaults_to_free_only_and_routes_to_null():
    req = copy.deepcopy(FIX["requests"][0])
    del req["fallback"], req["routes"]
    out = A.dump_request(A.parse_request(req))
    assert out["fallback"] == {"mode": "free_only"} and out["routes"] is None


@pytest.mark.parametrize("case", FIX["invalid_requests"], ids=lambda c: c["why"])
def test_invalid_request_is_refused(case):
    req = copy.deepcopy(FIX["requests"][0])
    req.update(case.get("change", {}))
    req.pop(case.get("drop", ""), None)
    with pytest.raises(A.AskInvalid):
        A.parse_request(req)


def test_ask_fields_are_the_hashed_fields():
    """5.6: the ask fields (hash and proof body) are job, messages, max_output_tokens, fallback, routes only."""
    req = A.parse_request(FIX["requests"][1])
    assert set(A.ask_fields(req)) == {"job", "messages", "max_output_tokens", "fallback", "routes"}
    retry = dict(FIX["requests"][1], issued_at="2026-12-03T10:20:00Z", reply_key="bmV3", proof="bmV3")
    assert A.ask_fields(A.parse_request(retry)) == A.ask_fields(req)


@pytest.mark.parametrize("res", FIX["results"])
def test_result_round_trip(res):
    assert A.dump_result(A.parse_result(res)) == res
    assert json.loads(json.dumps(A.dump_result(A.parse_result(res)))) == res


def test_unanswered_result_keeps_its_nulls_and_answered_needs_an_answer():
    res = FIX["results"][-1]
    out = A.dump_result(A.parse_result(res))
    assert out["status"] == "error" and out["answer"] is None and out["route"]["used"] is None
    with pytest.raises(A.AskInvalid):
        A.parse_result(dict(copy.deepcopy(res), status="answered"))


def test_result_with_unknown_attempt_kind_is_refused():
    res = copy.deepcopy(FIX["results"][0])
    res["attempts"][0]["kind"] = "background"
    with pytest.raises(A.AskInvalid):
        A.parse_result(res)


@pytest.mark.parametrize("case", FIX["order_cases"])
def test_order_of_ask_equals_prep_and_the_fixture(case):
    args = (case["chosen"], case["chain"], set(case["connected"]), case["auto"])
    assert R.chain_order("ask", *args) == R.chain_order("prep", *args) == case["expected"]


# --- the provider of an ask ----------------------------------------------------------------------------------------

class Leg(Provider):
    def __init__(self, text="Ask whether the pilot accounts are open.", error=None):
        self.text, self.error, self.calls = text, error, []

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls.append({"model": model, "system": system, "user": user, "max_tokens": max_tokens})
        c = Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic(),
                       text="" if self.error else self.text, error=self.error)
        c.input_tokens, c.output_tokens = 41, 18
        return c


def _gate(tmp_path=None):
    """T9: an ask always has its call gate; both plan routes switched on by the person, on a Mac. T10: a paid call
    needs the spend book with an app ceiling above 0 (6.4)."""
    from livetips_m0 import apps_rules
    from livetips_m0.ask_gate import AskGate
    from livetips_m0.ask_spend import SpendBook
    return AskGate(mode="free_only", rules=apps_rules.load(), plan_switches={"code": True, "codex": True},
                   platform="macos",
                   spend=SpendBook(str(tmp_path), caps={}, token_id="tok_01", app_ceiling=1.0) if tmp_path else None)


def _cfg(tmp_path):
    return {"ai": {"routes": {"prep": "code", "tips": "api"}, "auto": True, "state": str(tmp_path / "ai-routes.json"),
                   "openai_models": {"prep": "gpt-custom-prep"}, "chain": ["code", "codex", "api", "local"]}}


def test_ask_provider_takes_the_prep_route_and_models(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setenv("LT_AI_ROUTE", "api")                 # names another job's route: never the ask's
    monkeypatch.setattr(R, "make_legs", lambda *a, **kw: seen.update(kw) or {"code": Leg(), "local": Leg()})
    rec = R.CallRecorder()
    rp = A.ask_provider(_cfg(tmp_path), lambda name: "", rec, _gate())
    assert rp.job == "ask" and rp.preferred == "code" and rp.recorder is rec and not rp.background
    assert seen["openai_model"] == "gpt-custom-prep"
    from livetips_m0.gemini_provider import job_model as gemini_job_model
    assert seen["gemini_model"] == gemini_job_model("prep", None) != gemini_job_model("ask", None)


def test_run_maps_the_completion_and_the_recorder_to_the_result(tmp_path):
    rec = R.CallRecorder()
    code, local = Leg(error="You've hit your limit"), Leg()
    rp = R.RoutedProvider("ask", "code", {"code": code, "local": local},
                          state=R.RouteState(str(tmp_path / "ai-routes.json")), chain=["code", "local"], recorder=rec, gate=_gate())
    req = A.parse_request(FIX["requests"][0])
    out = A.run(req, rp, rec, model="claude-sonnet-5-5", ask_id="ask_01", limits=FIX["results"][0]["limits"],
                executor=FIX["results"][0]["executor"], cost_usd=None)
    assert A.dump_result(A.parse_result(out)) == out
    assert out["status"] == "answered" and out["answer"]["text"] == "Ask whether the pilot accounts are open."
    assert out["route"] == {"used": "local", "model": out["route"]["model"], "chosen": "code"}
    assert [(a["route"], a["result"]) for a in out["attempts"]] == [("code", "out"), ("local", "answered")]
    assert set(out["attempts"][0]) == set(FIX["results"][0]["attempts"][0])   # a real recorder entry has the fixture keys
    assert out["usage"] == {"input_tokens": 41, "output_tokens": 18, "cost_usd": None, "billed": False}
    assert code.calls[0]["system"] == [{"text": "You answer in one sentence."}]
    assert code.calls[0]["user"] == "What should I ask Emily Clark about the pilot?" and code.calls[0]["max_tokens"] == 800


def test_run_unanswered_and_multi_turn(tmp_path):
    """Provisional (6.2 replaces it in T9 to T11): no answer is status "error" with answer null; turns after the system
    messages go to the provider as one labeled text."""
    rec = R.CallRecorder()
    leg = Leg(error="ClaudeCode: TimeoutExpired: timed out after 90 s")
    rp = R.RoutedProvider("ask", "code", {"code": leg}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                          chain=["code"], recorder=rec, gate=_gate())
    req = A.parse_request(dict(FIX["requests"][0], messages=[
        {"role": "user", "content": "Who leads the pilot?"}, {"role": "assistant", "content": "Mike."},
        {"role": "user", "content": "And Emily?"}]))
    out = A.run(req, rp, rec, model="claude-sonnet-5-5", ask_id="ask_03", limits=FIX["results"][1]["limits"],
                executor=FIX["results"][0]["executor"], cost_usd=None)
    assert A.dump_result(A.parse_result(out)) == out and out["status"] == "error" and out["answer"] is None
    assert out["route"] == FIX["results"][-1]["route"]   # the shape of the unanswered fixture: used and model null
    assert leg.calls[0]["user"] == "User: Who leads the pilot?\n\nAssistant: Mike.\n\nUser: And Emily?"


def test_run_billed_when_a_paid_route_was_called(tmp_path):
    rec = R.CallRecorder()
    rp = R.RoutedProvider("ask", "api", {"api": Leg()}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                          chain=["api"], recorder=rec, gate=_gate(tmp_path))
    out = A.run(A.parse_request(FIX["requests"][0]), rp, rec, model="claude-sonnet-5-5", ask_id="ask_02",
                limits={"as_of": "2026-12-03T10:15:03Z", "routes": []}, executor=FIX["results"][0]["executor"],
                cost_usd=0.001)
    assert out["usage"]["billed"] is True and out["route"]["used"] == "api"
