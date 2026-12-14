"""PB-162 T2 (engine spike, docs/specs/PB-162-ai-routes-v1.md 5.2, 5.3, 5.5): the job `ask` follows the `prep` order,
and a per-request recorder sees every `leg.complete` of one ask (answer calls, probes and the `quota_error` pass) as
`attempts[]` entries. Fake legs only, no network, no CLI."""
import json
import time

import pytest

from livetips_m0 import routing as R
from livetips_m0.providers import Completion, Provider
from livetips_m0.routing import CallRecorder, RouteState, RoutedProvider, chain_order, out_reason

ALL = {"code", "codex", "api", "openai", "gemini", "local"}
CHAIN = ["code", "codex", "api", "openai", "gemini", "local"]
ENTRY_KEYS = {"route", "kind", "result", "reason", "at", "paid"}


class Leg(Provider):
    """A fake route: answers `text`, or fails with `error`; counts its calls."""

    def __init__(self, text="answer", error=None):
        self.text, self.error, self.calls = text, error, 0

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        return Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic(),
                          text="" if self.error else self.text, error=self.error)


def asker(tmp_path, preferred, legs, chain, **kw):
    rec = CallRecorder()
    rp = RoutedProvider("ask", preferred, legs, state=RouteState(str(tmp_path / "ai-routes.json")), chain=chain,
                        recorder=rec, **kw)
    return rp, rec


def complete(rp):
    return rp.complete(model="claude-sonnet-5-5", system=[{"text": "You answer in one sentence."}],
                       user="What should I ask Emily Clark about the pilot?", max_tokens=50, cache_ttl=None)


def switches(tmp_path):
    p = tmp_path / "ai-switches.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


# --- the job name -----------------------------------------------------------------------------------------------

def test_ask_is_a_job():
    assert "ask" in R.JOBS


@pytest.mark.parametrize("chosen", CHAIN)
@pytest.mark.parametrize("chain,connected", [
    (CHAIN, ALL),
    (["local", "gemini", "api"], ALL),
    (CHAIN, {"api", "local"}),
    (CHAIN, {"code", "codex"}),
    ([], ALL),
])
@pytest.mark.parametrize("auto", [True, False])
def test_ask_order_equals_prep(chosen, chain, connected, auto):
    assert chain_order("ask", chosen, chain, connected, auto) == chain_order("prep", chosen, chain, connected, auto)


@pytest.mark.parametrize("route", CHAIN)
def test_ask_allows_what_prep_allows(route):
    assert R.chain_allowed(route, "ask") == R.chain_allowed(route, "prep")
    assert R.chain_allowed("local", "ask")       # unlike tips, the model on this Mac is allowed, and last


# --- the recorder: answer calls and outages ---------------------------------------------------------------------

def _out_cases():
    """Every phrase of OUT_REASONS on a route where it is the first matching rule."""
    cases = []
    for only, reason, words in R.OUT_REASONS:
        for w in words:
            routes = [only] if only else [r for r in ("api", "code", "codex", "openai", "gemini", "local")
                                          if out_reason(r, w) == reason]
            if routes and out_reason(routes[0], w) == reason:
                cases.append((routes[0], reason, w))
    return cases


OUT_CASES = _out_cases()


def test_every_out_reason_phrase_has_a_case():
    phrases = {w for _, _, words in R.OUT_REASONS for w in words}
    assert {w for _, _, w in OUT_CASES} == phrases


@pytest.mark.parametrize("route,reason,phrase", OUT_CASES)
def test_each_out_reason_moves_on_and_is_recorded(tmp_path, route, reason, phrase):
    nxt_route = "local" if route != "local" else "code"
    first, nxt = Leg(error="Provider: " + phrase), Leg(text="Ask whether the pilot accounts are open.")
    rp, rec = asker(tmp_path, route, {route: first, nxt_route: nxt}, [route, nxt_route])
    c = complete(rp)
    assert c.error is None and c.route == nxt_route and first.calls == 1 and nxt.calls == 1
    assert [(a["route"], a["kind"], a["result"], a["reason"]) for a in rec.attempts] == [
        (route, "answer", "out", reason), (nxt_route, "answer", "answered", None)]
    assert [a["paid"] for a in rec.attempts] == [route in R.KEY_ROUTES, nxt_route in R.KEY_ROUTES]
    assert rp.state.read()[route]["reason"] == reason
    assert switches(tmp_path)[-1]["from"] == route and switches(tmp_path)[-1]["to"] == nxt_route


def test_entries_hold_no_text(tmp_path):
    """An entry is numbers and words of the engine only: never the error text, the question or the answer (the
    attempts go into the ask record later, 5.6)."""
    first = Leg(error="Claude AI usage limit reached|1793731185 What should I ask Emily Clark")
    rp, rec = asker(tmp_path, "code", {"code": first, "api": Leg(text="Ask Mike.")}, ["code", "api"])
    complete(rp)
    for a in rec.attempts:
        assert set(a) == ENTRY_KEYS
        assert "Emily" not in json.dumps(a) and "Mike" not in json.dumps(a)
        assert a["at"].endswith("Z") and "T" in a["at"]


# --- passing errors never switch ---------------------------------------------------------------------------------

@pytest.mark.parametrize("route,error", [
    ("code", "ClaudeCode: TimeoutExpired: timed out after 90 s"),
    ("api", "Anthropic: APITimeoutError: Request timed out."),
    ("openai", "OpenAI: HTTP 429 rate_limit_exceeded"),
    ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED per-minute)"),
])
def test_timeout_and_short_429_do_not_switch(tmp_path, route, error):
    first, nxt = Leg(error=error), Leg()
    rp, rec = asker(tmp_path, route, {route: first, "local": nxt}, [route, "local"])
    c = complete(rp)
    assert c.error == error and first.calls == 1 and nxt.calls == 0
    assert [(a["route"], a["kind"], a["result"], a["reason"]) for a in rec.attempts] == [(route, "answer", "error", None)]
    assert not rp.state.is_down(route) and switches(tmp_path) == []


# --- the quota_error pass ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route,error", [
    ("openai", "OpenAI: HTTP 429"),
    ("gemini", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED)"),
])
def test_quota_error_pass_is_recorded(tmp_path, route, error):
    """The one-request hop of PB-132: the hop's call is the `quota_pass` entry; the key is not marked out and no switch
    line is written, so the attempts are the only place the hop is visible."""
    first, nxt = Leg(error=error), Leg()
    rp, rec = asker(tmp_path, route, {route: first, "local": nxt}, [route, "local"])
    c = complete(rp)
    assert c.error is None and c.route == "local" and nxt.calls == 1
    assert [(a["route"], a["kind"], a["result"], a["reason"], a["paid"]) for a in rec.attempts] == [
        (route, "answer", "error", None, True), ("local", "quota_pass", "answered", None, False)]
    assert not rp.state.is_down(route) and switches(tmp_path) == []


# --- probes ---------------------------------------------------------------------------------------------------------

def _down(tmp_path, route, reason):
    st = RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down(route, reason)
    d = st.read()
    d[route]["checked"] = time.time() - 2 * R.PROBE_EVERY_S        # the recheck is due
    st.path.write_text(json.dumps(d), encoding="utf-8")


def test_probe_that_answers_is_recorded(tmp_path):
    _down(tmp_path, "code", "limit")
    code, local = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "local": local}, ["code", "local"])
    c = complete(rp)
    assert c.route == "code" and code.calls == 2 and local.calls == 0
    assert [(a["route"], a["kind"], a["result"]) for a in rec.attempts] == [
        ("code", "probe", "answered"), ("code", "answer", "answered")]


def test_paid_probe_that_fails_is_recorded(tmp_path):
    _down(tmp_path, "api", "credit")
    api, local = Leg(error="Anthropic: Your credit balance is too low to access the Anthropic API."), Leg()
    rp, rec = asker(tmp_path, "api", {"api": api, "local": local}, ["api", "local"])
    c = complete(rp)
    assert c.route == "local" and api.calls == 1 and local.calls == 1
    assert [(a["route"], a["kind"], a["result"], a["reason"], a["paid"]) for a in rec.attempts] == [
        ("api", "probe", "out", "credit", True), ("local", "answer", "answered", None, False)]


def test_a_later_route_out_and_due_gets_the_real_request_not_a_probe(tmp_path):
    """Only the chosen route is ever probed (_recheck). A later route of the order that is out with its check due gets
    the ask's real request directly (_try_now), so it is an `answer` entry: the gate (T9) must judge it as an answer
    call (spec 5.3 findings, row (d) of the gate test)."""
    st = RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down("code", "limit")                                    # chosen, out, check not due yet
    _down(tmp_path, "api", "credit")                                 # later, out, check due
    code, api = Leg(), Leg(text="Ask Mike about the pilot.")
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"])
    c = complete(rp)
    assert c.route == "api" and code.calls == 0 and api.calls == 1
    assert [(a["route"], a["kind"], a["result"], a["paid"]) for a in rec.attempts] == [
        ("api", "answer", "answered", True)]


def test_a_route_without_a_leg_is_not_an_attempt(tmp_path):
    """A chosen route with no leg is skipped by _pick_chain while another route is usable: no call, no entry, no mark
    and no switch line (spec 5.3 findings)."""
    local = Leg()
    rp, rec = asker(tmp_path, "api", {"api": None, "local": local}, ["api", "local"])
    c = complete(rp)
    assert c.route == "local" and c.switched_from == "api" and local.calls == 1
    assert [(a["route"], a["kind"], a["result"]) for a in rec.attempts] == [("local", "answer", "answered")]
    assert "api" not in rp.state.read() and switches(tmp_path) == []


def test_no_recorder_changes_nothing(tmp_path):
    """The app's own jobs build RoutedProvider without a recorder: same answer, same state, same switch lines."""
    first, nxt = Leg(error="You've hit your limit"), Leg()
    rp = RoutedProvider("prep", "code", {"code": first, "local": nxt}, state=RouteState(str(tmp_path / "ai-routes.json")),
                        chain=["code", "local"])
    c = complete(rp)
    assert c.route == "local" and rp.state.is_down("code") and len(switches(tmp_path)) == 1
