"""PB-162 T9 (docs/specs/PB-162-ai-routes-v1.md 6.3, 11.2, 13): the call gate in front of every leg.complete of an
ask. Counted on the calls themselves (fake legs that count `complete`), not on an empty ledger. Fake legs only."""
import json
import time

import pytest

from livetips_m0 import apps_ask as A
from livetips_m0 import apps_rules
from livetips_m0 import routing as R
from livetips_m0.ask_gate import AskGate
from livetips_m0.ask_spend import SpendBook
from livetips_m0.providers import Completion, Provider

CANARY = "sk-canary-0000-not-a-key"
LIMIT = "You've hit your limit"


class Leg(Provider):
    def __init__(self, text="Ask Mike about the pilot.", error=None):
        self.text, self.error, self.calls = text, error, 0

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        return Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic(),
                          text="" if self.error else self.text, error=self.error)


def rules(code=True, codex=True):
    r = apps_rules.load()
    r["apps_plan_accounts"]["code"]["release"] = code
    r["apps_plan_accounts"]["codex"]["release"] = codex
    return r


def gate(mode="free_only", switches=None, platform="macos", **kw):
    return AskGate(mode=mode, rules=kw.pop("rules", None) or rules(), plan_switches=switches, platform=platform, **kw)


def paid(tmp_path):
    """T10: a paid call of an ask needs the spend book (6.4) with an app ceiling above 0."""
    return SpendBook(str(tmp_path), caps={}, token_id="tok_01", app_ceiling=1.0)


def asker(tmp_path, preferred, legs, chain, g):
    rec = R.CallRecorder()
    rp = R.RoutedProvider("ask", preferred, legs, state=R.RouteState(str(tmp_path / "ai-routes.json")), chain=chain,
                          recorder=rec, gate=g)
    return rp, rec


def ask(rp, rec):
    return A.run(A.parse_request({
        "token_id": "tok_01", "executor_id": "ex_01", "client_request_id": "b3a0c1d2", "issued_at": "2026-12-03T10:15:00Z",
        "reply_key": "rk", "job": "ask", "messages": [{"role": "user", "content": "What should I ask Emily Clark?"}],
        "max_output_tokens": 800, "fallback": {"mode": "free_only"}, "routes": None, "proof": "p"}),
        rp, rec, model="claude-sonnet-5-5", ask_id="ask_01", limits={"as_of": "2026-12-03T10:15:03Z", "routes": []},
        executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)


def state_bytes(tmp_path):
    p = tmp_path / "ai-routes.json"
    return p.read_bytes() if p.exists() else b""


def mark(tmp_path, route, reason, due):
    st = R.RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down(route, reason)
    d = st.read()
    d[route]["checked"] = time.time() - (2 * R.PROBE_EVERY_S if due else 10)
    st.path.write_text(json.dumps(d), encoding="utf-8")


def rows(rec):
    return [(a["route"], a["kind"], a["result"], a["reason"]) for a in rec.attempts]


# --- paths (a) to (d): a non-chosen paid leg gets 0 calls ------------------------------------------------------------

@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_a_pick_chain_starts_later(tmp_path, mode):
    """(a): the chosen route is out (check not due), so the app's own job would start at api: the ask makes no call."""
    mark(tmp_path, "code", "limit", due=False)
    code, api = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"], gate(mode, {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert code.calls == 0 and api.calls == 0
    assert out["type"] == "paid_fallback_not_allowed" and out["status"] == 409 and out["would_use"] == "api"
    assert rows(rec) == [("api", "answer", "refused", "paid_fallback_not_allowed")]
    assert state_bytes(tmp_path) == before and "api" not in rp.state.read()


def test_a_pick_chain_starts_later_goes_on_to_a_free_route(tmp_path):
    mark(tmp_path, "code", "limit", due=False)
    code, api, local = Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api, "local": local}, ["code", "api", "local"],
                    gate("free_only", {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert code.calls == 0 and api.calls == 0 and out["route"]["used"] == "local"
    assert rows(rec) == [("api", "answer", "refused", "paid_fallback_not_allowed"), ("local", "answer", "answered", None)]
    assert state_bytes(tmp_path) == before


@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_b_outage_switch(tmp_path, mode):
    code, api = Leg(error=LIMIT), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"], gate(mode, {"code": True}))
    out = ask(rp, rec)
    assert code.calls == 1 and api.calls == 0 and out["would_use"] == "api"
    assert out["type"] == "paid_fallback_not_allowed" and out["status"] == 409
    assert rows(rec) == [("code", "answer", "out", "limit"), ("api", "answer", "refused", "paid_fallback_not_allowed")]
    assert "api" not in rp.state.read() and R.RouteState(str(tmp_path / "ai-routes.json")).is_down("code")


def test_b_chosen_only_never_switches_to_a_free_route(tmp_path):
    """6.3: under chosen_only even a free route that is not the chosen one is refused (free_only would take it)."""
    code, local = Leg(error=LIMIT), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "local": local}, ["code", "local"],
                    gate("chosen_only", {"code": True}))
    out = ask(rp, rec)
    assert code.calls == 1 and local.calls == 0 and out["status"] == "error" and "would_use" not in out
    assert rows(rec) == [("code", "answer", "out", "limit"), ("local", "answer", "refused", "not_allowed")]


def test_b_outage_switch_goes_on_to_a_free_route(tmp_path):
    code, api, local = Leg(error=LIMIT), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api, "local": local}, ["code", "api", "local"],
                    gate("free_only", {"code": True}))
    out = ask(rp, rec)
    assert out["status"] == "answered" and out["route"]["used"] == "local" and api.calls == 0
    assert rows(rec) == [("code", "answer", "out", "limit"), ("api", "answer", "refused", "paid_fallback_not_allowed"),
                         ("local", "answer", "answered", None)]


@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_c_quota_error_pass(tmp_path, mode):
    openai, gemini = Leg(error="OpenAI: HTTP 429"), Leg()
    rp, rec = asker(tmp_path, "openai", {"openai": openai, "gemini": gemini}, ["openai", "gemini"], gate(mode, spend=paid(tmp_path)))
    out = ask(rp, rec)
    assert openai.calls == 1 and gemini.calls == 0 and out["would_use"] == "gemini"
    assert "gemini" not in rp.state.read()


def test_c_quota_error_pass_to_local(tmp_path):
    openai, gemini, local = Leg(error="OpenAI: HTTP 429"), Leg(), Leg()
    rp, rec = asker(tmp_path, "openai", {"openai": openai, "gemini": gemini, "local": local},
                    ["openai", "gemini", "local"], gate(spend=paid(tmp_path)))
    out = ask(rp, rec)
    assert out["route"]["used"] == "local" and gemini.calls == 0
    assert rows(rec)[-1] == ("local", "quota_pass", "answered", None)


@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_d_paid_route_out_with_its_recheck_due(tmp_path, mode):
    """(d): api is out with its check due, so the app's own job would send it the request: the ask makes no call."""
    mark(tmp_path, "code", "limit", due=False)
    mark(tmp_path, "api", "credit", due=True)
    code, api = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"], gate(mode, {"code": True}))
    before, api_before = state_bytes(tmp_path), rp.state.read()["api"]
    out = ask(rp, rec)
    assert api.calls == 0 and code.calls == 0
    assert out["type"] == "paid_fallback_not_allowed" and out["status"] == 409 and out["would_use"] == "api"
    assert state_bytes(tmp_path) == before and rp.state.read()["api"] == api_before


def test_d_paid_route_out_with_its_recheck_due_goes_on_to_a_free_route(tmp_path):
    mark(tmp_path, "code", "limit", due=False)
    mark(tmp_path, "api", "credit", due=True)
    code, api, local = Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api, "local": local}, ["code", "api", "local"],
                    gate("free_only", {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert api.calls == 0 and code.calls == 0 and out["route"]["used"] == "local"
    assert state_bytes(tmp_path) == before


def test_d_a_direct_probe_of_a_refused_route_is_no_call(tmp_path):
    mark(tmp_path, "api", "credit", due=True)
    api = Leg()
    rp, rec = asker(tmp_path, "code", {"code": Leg(), "api": api}, ["code", "api"], gate())
    before = state_bytes(tmp_path)
    assert rp.probe("api") is False and api.calls == 0 and state_bytes(tmp_path) == before
    assert rows(rec) == [("api", "probe", "refused", "paid_fallback_not_allowed")]


def test_no_chain_takes_the_gated_chain_not_the_old_switch(tmp_path):
    """chain=None would take pick()/other(): other("code") is api, a silent paid switch."""
    code, api = Leg(error=LIMIT), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, None, gate("free_only", {"code": True}))
    ask(rp, rec)
    assert api.calls == 0


def test_chosen_key_route_answers_under_free_only(tmp_path):
    api = Leg()
    rp, rec = asker(tmp_path, "api", {"api": api, "local": Leg()}, ["api", "local"], gate(spend=paid(tmp_path)))
    out = ask(rp, rec)
    assert out["route"]["used"] == "api" and api.calls == 1 and out["usage"]["billed"] is True


# --- provider terms (11.2) ------------------------------------------------------------------------------------------

def test_person_switch_is_off_by_default(tmp_path):
    code, codex, api, local = Leg(), Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "codex": codex, "api": api, "local": local},
                    list(R.CHAIN_DEFAULT), gate())
    out = ask(rp, rec)
    assert (code.calls, codex.calls, api.calls) == (0, 0, 0) and out["route"]["used"] == "local"
    assert rows(rec) == [("code", "answer", "refused", "provider_terms"), ("codex", "answer", "refused", "provider_terms"),
                         ("api", "answer", "refused", "paid_fallback_not_allowed"), ("local", "answer", "answered", None)]


def test_a_refused_chosen_plan_route_out_and_due_is_not_probed(tmp_path):
    mark(tmp_path, "code", "limit", due=True)
    code, local = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "local": local}, ["code", "local"], gate())
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert code.calls == 0 and out["route"]["used"] == "local" and state_bytes(tmp_path) == before


def test_switch_on_for_code_only(tmp_path):
    code, codex = Leg(error=LIMIT), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "codex": codex, "local": Leg()}, ["code", "codex", "local"],
                    gate("free_only", {"code": True}))
    out = ask(rp, rec)
    assert code.calls == 1 and codex.calls == 0 and out["route"]["used"] == "local"
    assert ("codex", "answer", "refused", "provider_terms") in rows(rec)


def test_switch_on_plan_route_answers(tmp_path):
    """13: with the person's switch on (and the release value on, on the Mac), the code route itself answers."""
    code, codex, local = Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "codex": codex, "local": local}, ["code", "codex", "local"],
                    gate("free_only", {"code": True}))
    out = ask(rp, rec)
    assert out["status"] == "answered" and out["route"]["used"] == "code"
    assert (code.calls, codex.calls, local.calls) == (1, 0, 0)
    assert rows(rec) == [("code", "answer", "answered", None)]


def test_release_value_off_overrides_the_person_switch(tmp_path):
    code = Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "local": Leg()}, ["code", "local"],
                    gate("free_only", {"code": True}, rules=rules(code=False)))
    assert ask(rp, rec)["route"]["used"] == "local" and code.calls == 0


def test_plan_routes_only_on_the_mac(tmp_path):
    code = Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "local": Leg()}, ["code", "local"],
                    gate("free_only", {"code": True}, platform="windows"))
    assert ask(rp, rec)["route"]["used"] == "local" and code.calls == 0


def test_no_gemini_plan_route(tmp_path):
    g = gate("free_only", {"gemini": True, "code": True})
    assert g.reason("gemini", "answer", "code") == "paid_fallback_not_allowed"
    assert not apps_rules.plan_account_offered(rules(), "gemini", {"gemini": True}, "macos")


def test_no_credential_in_any_payload(tmp_path, monkeypatch):
    legs = {"code": Leg(error=LIMIT), "api": Leg(), "local": Leg()}
    monkeypatch.setattr(R, "make_legs", lambda *a, **kw: dict(legs))
    rec = R.CallRecorder()
    cfg = {"ai": {"routes": {"prep": "code"}, "state": str(tmp_path / "ai-routes.json"), "chain": ["code", "api", "local"]}}
    g = gate("free_only", {"code": True})
    rp = A.ask_provider(cfg, lambda name: CANARY, rec, g)
    out = ask(rp, rec)
    assert out["route"]["used"] == "local" and legs["api"].calls == 0
    assert CANARY not in json.dumps(out) and CANARY not in json.dumps(vars(g), default=str)
    for f in tmp_path.iterdir():
        assert CANARY not in f.read_text(encoding="utf-8")


def test_an_ask_needs_its_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "make_legs", lambda *a, **kw: {"local": Leg()})
    with pytest.raises(ValueError):
        A.ask_provider({"ai": {"state": str(tmp_path / "s.json")}}, lambda n: "", R.CallRecorder(), None)
    rp, rec = asker(tmp_path, "local", {"local": Leg()}, ["local"], None)
    with pytest.raises(ValueError):
        ask(rp, rec)


def test_app_prep_job_is_unchanged(tmp_path):
    code = Leg()
    rp = R.RoutedProvider("prep", "code", {"code": code, "api": Leg()},
                          state=R.RouteState(str(tmp_path / "ai-routes.json")), chain=["code", "api"])
    c = rp.complete(model="m", system=[], user="u", max_tokens=5, cache_ttl=None)
    assert c.route == "code" and code.calls == 1


# --- mode chain ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("setting,calls", [(True, 1), (False, 0)])
def test_mode_chain_with_the_token_setting(tmp_path, setting, calls):
    code, api = Leg(error=LIMIT), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"],
                    gate("chain", {"code": True}, apps_may_use_keys=setting, spend=paid(tmp_path)))
    out = ask(rp, rec)
    assert api.calls == calls
    if setting:
        assert out["route"]["used"] == "api" and rec.attempts[-1]["paid"] is True
    else:
        assert out["type"] == "paid_fallback_not_allowed"


def test_token_and_request_routes_narrow(tmp_path):
    local = Leg()
    rp, rec = asker(tmp_path, "local", {"local": local}, ["local"], gate(token_routes=["api"]))
    out = ask(rp, rec)
    assert local.calls == 0 and out["status"] == "error"
    assert gate(request_routes=["local"]).reason("codex", "answer", "local") == "provider_terms"
    assert gate(request_routes=["local"], switches={"codex": True}).reason("codex", "answer", "local") == "not_allowed"
