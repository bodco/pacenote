"""PB-132 (owner 26.11): an AI with no credit or quota is told from a rejected key and from a passing error, from the
providers' own error bodies (tests/fixtures/provider_errors_pb132.json) through each provider to out_reason; the
check at launch never marks a route down for a passing error; the notes say which AI made them."""
import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

from livetips_m0 import callnotes
from livetips_m0.gemini_provider import GeminiProvider, error_codes
from livetips_m0.openai_provider import OpenAIProvider
from livetips_m0.providers import Completion
from livetips_m0.routing import RoutedProvider, RouteState, out_reason

FIX = json.loads((Path(__file__).parent / "fixtures" / "provider_errors_pb132.json").read_text(encoding="utf-8"))
SECRET = "test-key-sk-0000"


def http_error(code, body):
    return urllib.error.HTTPError("https://x", code, "err " + SECRET, {}, io.BytesIO(json.dumps(body).encode()))


def complete(p):
    return p.complete(model="m", system=[{"text": "s"}], user="the prompt text", max_tokens=5, cache_ttl=None)


def cases(provider):
    return [(k, v) for k, v in FIX[provider].items()]


@pytest.mark.parametrize("name,case", cases("openai"))
def test_openai_body_to_state(monkeypatch, name, case):
    def fail(*a, **k):
        raise http_error(case["status"], case["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    c = complete(OpenAIProvider(SECRET))
    assert out_reason("openai", c.error) == case["expect"], (name, c.error)
    # only codes leave the provider: never the message, the key or the prompt
    assert case["body"]["error"]["message"] not in c.error and SECRET not in c.error and "prompt" not in c.error


def test_openai_no_credit_was_a_passing_error_before_pb132(monkeypatch):
    """The bug: a 429 kept only "HTTP 429", so insufficient_quota never switched the job or showed a state."""
    def fail(*a, **k):
        raise http_error(429, FIX["openai"]["insufficient_quota"]["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    c = complete(OpenAIProvider(SECRET))
    assert c.error == "OpenAI: HTTP 429 (insufficient_quota)"
    assert out_reason("openai", "OpenAI: HTTP 429") is None        # what the old text gave


@pytest.mark.parametrize("name,case", cases("gemini"))
def test_gemini_body_to_state(monkeypatch, name, case):
    def fail(*a, **k):
        raise http_error(case["status"], case["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    c = complete(GeminiProvider(SECRET))
    assert out_reason("gemini", c.error) == case["expect"], (name, c.error)
    msg = case["body"]["error"]["message"]
    assert msg not in c.error and SECRET not in c.error and "prompt" not in c.error.lower().replace("prepayment", "")


def test_gemini_codes_are_short_and_fixed():
    e = FIX["gemini"]["prepaid_credit_depleted"]["body"]["error"]
    assert error_codes(e) == "RESOURCE_EXHAUSTED credits_depleted"
    assert error_codes(FIX["gemini"]["daily_quota"]["body"]["error"]) == "RESOURCE_EXHAUSTED quota_exceeded"
    assert error_codes(FIX["gemini"]["per_minute_rate_limit"]["body"]["error"]) == "RESOURCE_EXHAUSTED"
    assert error_codes({"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}, {"reason": "has spaces in it"}]}) \
        == "INVALID_ARGUMENT API_KEY_INVALID"
    assert error_codes(None) == "" and error_codes({"details": "odd"}) == ""


def test_gemini_stream_error_reads_the_same_codes():
    from livetips_m0.gemini_provider import chunk_error
    assert chunk_error({"error": FIX["gemini"]["prepaid_credit_depleted"]["body"]["error"]}) == "Gemini: RESOURCE_EXHAUSTED credits_depleted"
    assert out_reason("gemini", chunk_error({"error": FIX["gemini"]["prepaid_credit_depleted"]["body"]["error"]})) == "credit"


@pytest.mark.parametrize("name,case", cases("anthropic"))
def test_anthropic_body_to_state(name, case):
    """The real SDK (anthropic 0.125.0) on a mock transport: its exception text is what the engine classifies."""
    anthropic = pytest.importorskip("anthropic")
    httpx = pytest.importorskip("httpx")
    from livetips_m0.providers import AnthropicProvider

    def handler(request):
        return httpx.Response(case["status"], json=case["body"])
    p = AnthropicProvider(SECRET, timeout=5)
    p.client = anthropic.Anthropic(api_key=SECRET, max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    c = complete(p)
    assert c.error, name
    assert out_reason("api", c.error) == case["expect"], (name, c.error)
    assert SECRET not in c.error


@pytest.mark.parametrize("route,provider", [("code", "claude_account"), ("codex", "chatgpt_account")])
def test_account_texts_to_state(route, provider):
    for name, case in FIX[provider].items():
        assert out_reason(route, case["text"]) == case["expect"], name


class Leg:
    def __init__(self, error=None, text="OK"):
        self.error, self.text, self.calls = error, text, 0

    def complete(self, **kw):
        self.calls += 1
        c = Completion(model=kw.get("model", "m"), t_start=0.0, t_done=0.0, error=self.error)
        c.text = "" if self.error else self.text
        return c


def routed(tmp_path, legs, preferred="gemini", chain=None):
    return RoutedProvider("after", preferred, legs, state=RouteState(str(tmp_path / "ai-routes.json")),
                          chain=chain if chain is not None else ["gemini", "code"])


def test_precheck_writes_no_credit(tmp_path):
    p = routed(tmp_path, {"gemini": Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credits_depleted)")})
    assert p.probe("gemini", precheck=True) is False
    st = p.state.read()["gemini"]
    assert st["down"] is True and st["reason"] == "credit" and "rejected" not in st


def test_precheck_never_marks_a_passing_error(tmp_path):
    p = routed(tmp_path, {"gemini": Leg("URLError: timed out")})
    assert p.probe("gemini", precheck=True) is False
    assert not p.state.is_down("gemini")                 # an offline launch moves nothing
    p.probe("gemini")                                    # the old recheck still marks it, as before
    assert p.state.read()["gemini"]["reason"] == "error"


def test_a_timeout_on_a_recheck_keeps_no_credit(tmp_path):
    p = routed(tmp_path, {"gemini": Leg("URLError: timed out")})
    p.state.mark_down("gemini", "credit", error="Gemini: HTTP 402")
    assert p.probe("gemini") is False
    assert p.state.read()["gemini"]["reason"] == "credit"


def test_precheck_without_a_leg_writes_nothing(tmp_path):
    p = routed(tmp_path, {"gemini": None})
    assert p.probe("gemini", precheck=True) is False and p.state.read() == {}


def test_precheck_pass_clears_a_credit_outage(tmp_path):
    p = routed(tmp_path, {"gemini": Leg()})
    p.state.mark_down("gemini", "credit", error="Gemini: HTTP 402")
    assert p.probe("gemini", precheck=True) is True and not p.state.is_down("gemini")


def test_no_credit_during_a_job_switches_like_a_rejected_key(tmp_path, monkeypatch):
    """Acceptance 4: the notes go on the next AI of the chain, the switch is written with reason credit."""
    monkeypatch.setenv("LT_AI_STAGE", "after_notes")
    gem, code = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credits_depleted)"), Leg(text="notes")
    p = routed(tmp_path, {"gemini": gem, "code": code})
    c = complete(p)
    assert c.error is None and c.route == "code" and c.switched_from == "gemini"
    assert p.state.read()["gemini"]["reason"] == "credit"
    row = json.loads((tmp_path / "ai-switches.jsonl").read_text().splitlines()[-1])
    assert (row["job"], row["from"], row["to"], row["reason"]) == ("after_notes", "gemini", "code", "credit")


def test_rate_limit_does_not_switch(tmp_path):
    gem, code = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED)"), Leg(text="notes")
    c = complete(routed(tmp_path, {"gemini": gem, "code": code}))
    assert c.error and code.calls == 0


def test_notes_written_after_a_switch_name_the_ai_that_took_over(tmp_path):
    """Acceptance 4 end to end: the notes' AI has no credit, the chain moves to the Claude account, and the notes file
    (which the call page reads) says the Claude account made them."""
    md = tmp_path / "2026-11-26-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Mike: Let us ship on Friday.\n[10:00:09] Emily: Agreed.\n")
    gem = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credits_depleted)")
    code = Leg(text="## Summary\nShip on Friday.\n## Topics\n- release")
    res = callnotes.make_notes(md, "m", "en", provider=routed(tmp_path, {"gemini": gem, "code": code}))
    assert res["ok"] and gem.calls == 1 and code.calls >= 2
    text = Path(res["path"]).read_text(encoding="utf-8")
    assert " via code." in text and "via gemini" not in text


def test_notes_say_which_ai_made_them():
    assert callnotes.made_line("claude-sonnet-5-5", {"route": "code", "model": "claude-code/sonnet"}).endswith(
        "by claude-code/sonnet via code.")
    assert callnotes.made_line("claude-sonnet-5-5", {}).endswith("by claude-sonnet-5-5.")
    assert time.strftime("%Y-%m-%d") in callnotes.made_line("m", {})
