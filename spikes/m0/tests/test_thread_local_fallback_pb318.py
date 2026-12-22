"""PB-318: a thread's search on a local way (Ollama) that is set but not running. A failed CONNECTION tries the next way
allowed in Settings > AI (ai.chain); a project that allows only local AI never goes to an API; the thread says which
way answered."""
import json

import pytest

from livetips_m0 import providers, routing
from livetips_m0.providers import Completion, OllamaProvider
from livetips_m0.routing import RoutedProvider
from test_ask_threads_b1 import FINAL_YES, engine, events, settle

ANSWER = json.dumps({k: v for k, v in FINAL_YES.items() if k != "cost_usd"})
CLOSED = "http://127.0.0.1:9"        # nothing listens here: the connection is refused


class Spy:
    """A leg that must not be reached in a local-only project; answers when it is."""
    name = "spy"

    def __init__(self, label):
        self.label, self.calls = label, 0

    def complete(self, **kw):
        self.calls += 1
        return Completion(model=kw.get("model", ""), text=ANSWER, input_tokens=10, output_tokens=10)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """An engine whose preparation way is `local` on a closed port; spies on every other way."""
    monkeypatch.setattr(providers, "ensure_ollama", lambda *a, **k: False)    # never start a real Ollama
    spies = {r: Spy(r) for r in ("api", "code", "openai", "gemini", "codex")}

    def make(ai_extra, **cfg):
        ai = dict({"routes": {"prep": "local", "tips": "api"}, "state": str(tmp_path / "ai-state.json")}, **ai_extra)
        eng, prov, out = engine(tmp_path, ai=ai, **cfg)
        legs = dict(spies, local=OllamaProvider(CLOSED, timeout=2.0))
        monkeypatch.setattr(routing, "make_legs", lambda *a, **k: dict(legs))
        eng._prepp = RoutedProvider("prep", "local", dict(legs), auto=True, chain=ai.get("chain"),
                                    state=routing.RouteState(ai["state"]))
        return eng, prov, out
    return make, spies


def final(out):
    return next(e for e in events(out, "q1") if e["event"] == "final")


def test_local_down_falls_to_the_next_allowed_way_and_says_so(world):
    make, spies = world
    eng, prov, out = make({"chain": ["local", "gemini"], "gemini_models": {"prep": "gemini-3.5-pro"}})
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    fin = final(out)
    assert fin["route"] == "gemini" and fin["switched_from"] == "local" and fin["model"] == "gemini-3.5-pro"
    assert fin["answered"] is True and spies["gemini"].calls == 1
    assert spies["api"].calls == spies["openai"].calls == spies["code"].calls == 0


def test_local_only_project_never_goes_to_an_api(world):
    """PRIVACY: the chain allows only the local AI; the API key is present and tips run on it, still no leg of any
    other way is called for the search, and the tips provider is not used for it either."""
    make, spies = world
    eng, prov, out = make({"chain": ["local"]})
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    fin = final(out)
    assert fin["route"] == "local" and not fin.get("switched_from") and fin["answered"] is False
    assert fin["error"].lower().startswith("urlerror")
    assert all(s.calls == 0 for s in spies.values())
    assert eng.provider is not None and not [c for c in prov.calls if "PASSAGES FROM THE PROJECT" in c["user"]]
    st = [e for e in events(out, "q1") if e["event"] == "status"][-1]
    assert st["status"] == "failed"


@pytest.mark.parametrize("ai_extra", [{}, {"chain": ["local", "api"], "auto": False}, {"chain": []}])
def test_no_chain_or_auto_off_means_no_other_way(world, ai_extra):
    make, spies = world
    eng, prov, out = make(ai_extra)
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    assert final(out)["route"] == "local"
    assert all(s.calls == 0 for s in spies.values())


def test_a_way_outside_the_chain_is_never_tried(world):
    make, spies = world
    eng, prov, out = make({"chain": ["local", "openai"]})
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    assert final(out)["route"] == "openai"
    assert spies["api"].calls == spies["gemini"].calls == spies["code"].calls == 0


def test_a_failure_that_is_not_a_connection_does_not_switch(world, monkeypatch):
    make, spies = world
    eng, prov, out = make({"chain": ["local", "api"]})
    monkeypatch.setattr(eng._prepp.legs["local"], "complete",
                        lambda **kw: Completion(model="m", text="not json at all"))
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    fin = final(out)
    assert fin["route"] == "local" and fin["error"] and all(s.calls == 0 for s in spies.values())


def test_a_local_way_that_cannot_be_built_never_drops_to_the_tips_way(world):
    make, spies = world
    eng, prov, out = make({"chain": ["local", "api"]})
    eng._prepp = None                       # the local provider failed to build
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    fin = final(out)
    assert fin["route"] == "local" and fin["answered"] is False and fin["error"]
    assert all(s.calls == 0 for s in spies.values())
    assert not [c for c in prov.calls if "PASSAGES FROM THE PROJECT" in c["user"]]


def test_hard_spend_limit_stops_the_paid_fallback(world):
    make, spies = world
    eng, prov, out = make({"chain": ["local", "api"]})

    class Hard:
        def state(self):
            return "hard"

        def add(self, usd):
            pass
    eng.budget = Hard()
    eng._budget_stops = lambda: False
    eng.on_thread("q1", "Was Stripe in Phase 2?")
    settle(eng)
    assert spies["api"].calls == 0
    assert [e for e in events(out, "q1") if e["event"] == "status"][-1]["status"] == "limit"
