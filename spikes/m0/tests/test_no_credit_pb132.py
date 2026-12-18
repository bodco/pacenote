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

RAW = json.loads((Path(__file__).parent / "fixtures" / "provider_errors_pb132.json").read_text(encoding="utf-8"))
# fix round 8: the bodies the providers really send ("recorded", each with its source) and the hand-written rule
# checks ("regression") run the same way; only "recorded" is evidence of provider wording
FIX = {k: {**RAW["recorded"].get(k, {}), **RAW["regression"].get(k, {})} for k in set(RAW["recorded"]) | set(RAW["regression"])}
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
    assert error_codes(e) == "RESOURCE_EXHAUSTED credit-depleted"
    assert error_codes(FIX["gemini"]["daily_quota"]["body"]["error"]) == "RESOURCE_EXHAUSTED daily-quota"
    assert error_codes(FIX["gemini"]["per_minute_rate_limit"]["body"]["error"]) == "RESOURCE_EXHAUSTED per-minute"
    # fix round 7: Gemini CLI 0.58.0's rules (googleQuotaErrors.ts): "limit: 0" first, a "Daily" quotaId is daily
    assert error_codes(FIX["gemini"]["zero_limit_per_minute"]["body"]["error"]) == "RESOURCE_EXHAUSTED zero-quota"
    # fix round 8: Google's real bodies: the prepaid credit (429, and 402 with no status) and a quota reached
    assert error_codes(FIX["gemini"]["prepaid_credit_depleted_402"]["body"]["error"]) == "credit-depleted"
    assert error_codes(FIX["gemini"]["quota_exceeded"]["body"]["error"]) == "RESOURCE_EXHAUSTED quota-reached"
    assert error_codes(FIX["gemini"]["daily_named_daily"]["body"]["error"]) == "RESOURCE_EXHAUSTED daily-quota"
    assert error_codes({"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "limit: 0.5"}) == "RESOURCE_EXHAUSTED"
    assert error_codes({"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "limit: 05"}) == "RESOURCE_EXHAUSTED"
    assert error_codes({"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}, {"reason": "has spaces in it"}]}) \
        == "INVALID_ARGUMENT"
    assert error_codes(None) == "" and error_codes({"details": "odd"}) == ""


def test_gemini_stream_error_reads_the_same_codes():
    from livetips_m0.gemini_provider import chunk_error
    assert chunk_error({"error": FIX["gemini"]["prepaid_credit_depleted"]["body"]["error"]}) == "Gemini: RESOURCE_EXHAUSTED credit-depleted"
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
    p = routed(tmp_path, {"gemini": Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)")})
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
    gem, code = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)"), Leg(text="notes")
    p = routed(tmp_path, {"gemini": gem, "code": code})
    c = complete(p)
    assert c.error is None and c.route == "code" and c.switched_from == "gemini"
    assert p.state.read()["gemini"]["reason"] == "credit"
    row = json.loads((tmp_path / "ai-switches.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert (row["job"], row["from"], row["to"], row["reason"]) == ("after_notes", "gemini", "code", "credit")


@pytest.mark.parametrize("err", ["Gemini: HTTP 429 (RESOURCE_EXHAUSTED per-minute)", "Gemini: RESOURCE_EXHAUSTED per-minute",
                                 "OpenAI: HTTP 429 (rate_limit_exceeded)"])
def test_rate_limit_does_not_switch(tmp_path, err):
    """A known short rate limit (a Gemini per-minute violation, OpenAI rate_limit_exceeded) never switches
    (rules/ai.yaml) and is not marked out."""
    route = "openai" if err.startswith("OpenAI") else "gemini"
    nxt = Leg(text="notes")
    p = RoutedProvider("after", route, {route: Leg(err), "code": nxt}, state=RouteState(str(tmp_path / "ai-routes.json")),
                       chain=[route, "code"])
    c = complete(p)
    assert c.error and nxt.calls == 0 and not p.state.is_down(route)


def test_quota_error_without_a_violation_moves_but_is_not_marked(tmp_path, monkeypatch):
    """Fix round 7 changes the 0.10.0 rule for Gemini only: a RESOURCE_EXHAUSTED with no QuotaFailure (this fixture
    case, a Google reason QUOTA_EXCEEDED and no violation) cannot be told from no credit, so the one request moves on;
    the key is not marked out and no switch is written."""
    def fail(*a, **k):
        raise http_error(429, FIX["gemini"]["per_minute_reason_quota_exceeded"]["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    code = Leg(text="notes")
    p = routed(tmp_path, {"gemini": GeminiProvider(SECRET), "code": code})
    c = complete(p)
    assert c.error is None and c.route == "code" and code.calls == 1
    assert not p.state.is_down("gemini") and not (tmp_path / "ai-switches.jsonl").exists()


def test_per_minute_body_gets_the_marker(monkeypatch):
    def fail(*a, **k):
        raise http_error(429, FIX["gemini"]["per_minute_rate_limit"]["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    assert complete(GeminiProvider(SECRET)).error == "Gemini: HTTP 429 (RESOURCE_EXHAUSTED per-minute)"


@pytest.mark.parametrize("body", [
    # the owner's case if Google's real prepaid wording differs from the sample: words no rule knows, no violation
    {"error": {"code": 429, "message": "Something about your account we have not seen.", "status": "RESOURCE_EXHAUSTED"}},
    {"error": {"code": 429, "message": "Resource has been exhausted (e.g. check quota).", "status": "RESOURCE_EXHAUSTED"}},
])
def test_unknown_quota_error_still_makes_the_notes(tmp_path, monkeypatch, body):
    """Fix round 7, root cause of the repeated docs blocker: a Gemini quota error the rules do not read as no credit
    made no notes (the chain returned the error). Now the next AI of the chain gets the request, through the real
    Gemini provider. Fails before the fix."""
    def fail(*a, **k):
        raise http_error(429, body)
    monkeypatch.setattr("urllib.request.urlopen", fail)
    md = tmp_path / "2026-11-26-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Mike: Let us ship on Friday.\n[10:00:09] Emily: Agreed.\n", encoding="utf-8")
    code = Leg(text="## Summary\nShip on Friday.\n## Topics\n- release")
    p = routed(tmp_path, {"gemini": GeminiProvider(SECRET), "code": code})
    res = callnotes.make_notes(md, "m", "en", provider=p)
    assert res["ok"] and code.calls >= 1
    assert " via code." in Path(res["path"]).read_text(encoding="utf-8")
    assert not p.state.is_down("gemini") and not (tmp_path / "ai-switches.jsonl").exists()


def anthropic_leg(status, body):
    """The real Anthropic SDK on a mock transport, as test_anthropic_body_to_state."""
    anthropic = pytest.importorskip("anthropic")
    httpx = pytest.importorskip("httpx")
    from livetips_m0.providers import AnthropicProvider
    p = AnthropicProvider(SECRET, timeout=5)
    p.client = anthropic.Anthropic(api_key=SECRET, max_retries=0, http_client=httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body))))
    return p


@pytest.mark.parametrize("route,status,body", [
    # OpenAI: a 429 whose code no rule knows, and one whose body gave no code
    ("openai", 429, {"error": {"message": "Your account is not active.", "type": "x", "param": None, "code": "account_deactivated_x"}}),
    ("openai", 429, {"oops": True}),
])
def test_unknown_billing_error_on_a_key_still_makes_the_notes(tmp_path, monkeypatch, route, status, body):
    """Fix round 8, root cause of the repeated docs blocker (the provider wording cannot be checked against its docs
    from the team's steps): an OpenAI or Claude API key error in words no rule reads as no credit made no notes (the
    chain returned the error). Now that one request goes to the next AI, through the real provider; the key is not
    marked out and no switch is written. Fails before the fix."""
    if route == "openai":
        def fail(*a, **k):
            raise http_error(status, body)
        monkeypatch.setattr("urllib.request.urlopen", fail)
        leg = OpenAIProvider(SECRET)
    else:
        leg = anthropic_leg(status, body)
    code = Leg(text="notes")
    p = RoutedProvider("after", route, {route: leg, "code": code}, state=RouteState(str(tmp_path / "ai-routes.json")),
                       chain=[route, "code"])
    c = complete(p)
    assert c.error is None and c.route == "code" and code.calls == 1, c.error
    assert not p.state.is_down(route) and not (tmp_path / "ai-switches.jsonl").exists()


@pytest.mark.parametrize("route,status,body", [
    ("openai", 429, FIX["openai"]["rate_limit_exceeded"]["body"]),
    ("api", 429, FIX["anthropic"]["rate_limit_error"]["body"]),
    # fix round 8: a Claude API 400 without "credit balance is too low" is a request error (Anthropic's verified
    # wording), even when it names billing; the previous round handed it to the next AI
    ("api", 400, FIX["anthropic"]["bad_request_naming_billing"]["body"]),
    ("api", 400, {"type": "error", "error": {"type": "invalid_request_error", "message": "prompt is too long: 300000 tokens"}}),
])
def test_known_passing_error_on_a_key_does_not_move(tmp_path, monkeypatch, route, status, body):
    """The fall-through of fix round 8 stays narrow: a known rate limit and a plain bad request are not handed on."""
    if route == "openai":
        def fail(*a, **k):
            raise http_error(status, body)
        monkeypatch.setattr("urllib.request.urlopen", fail)
        leg = OpenAIProvider(SECRET)
    else:
        leg = anthropic_leg(status, body)
    code = Leg(text="notes")
    p = RoutedProvider("after", route, {route: leg, "code": code}, state=RouteState(str(tmp_path / "ai-routes.json")),
                       chain=[route, "code"])
    c = complete(p)
    assert c.error and code.calls == 0 and not p.state.is_down(route)


def test_quota_error_after_a_partial_answer_does_not_move(tmp_path):
    """The text already shown would repeat on the next AI."""
    gem, code = Leg("Gemini: RESOURCE_EXHAUSTED"), Leg(text="notes")
    orig = gem.complete

    def partial(**kw):
        c = orig(**kw)
        c.text = "half a tip"
        return c
    gem.complete = partial
    c = complete(routed(tmp_path, {"gemini": gem, "code": code}))
    assert c.error and code.calls == 0


def test_account_rate_limit_still_does_not_move(tmp_path):
    """Only an OpenAI or Gemini key: a Claude account rate limit passes as before."""
    cc, api = Leg("ClaudeCode: API Error: 429 rate limit reached"), Leg(text="notes")
    c = complete(routed(tmp_path, {"code": cc, "api": api}, preferred="code", chain=["code", "api"]))
    assert c.error and api.calls == 0


def test_notes_written_after_a_switch_name_the_ai_that_took_over(tmp_path):
    """Acceptance 4 end to end: the notes' AI has no credit, the chain moves to the Claude account, and the notes file
    (which the call page reads) says the Claude account made them."""
    md = tmp_path / "2026-11-26-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Mike: Let us ship on Friday.\n[10:00:09] Emily: Agreed.\n", encoding="utf-8")
    gem = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)")
    code = Leg(text="## Summary\nShip on Friday.\n## Topics\n- release")
    res = callnotes.make_notes(md, "m", "en", provider=routed(tmp_path, {"gemini": gem, "code": code}))
    assert res["ok"] and gem.calls == 1 and code.calls >= 2
    text = Path(res["path"]).read_text(encoding="utf-8")
    assert " via code." in text and "via gemini" not in text


@pytest.mark.parametrize("text", [
    "Gemini: HTTP 429 (RESOURCE_EXHAUSTED RESOURCE_QUOTA_EXCEEDED)",      # the review's two cases, fix round 1
    "Gemini: HTTP 429 (RESOURCE_EXHAUSTED QUOTA_EXCEEDED)",
    "Gemini: HTTP 429 (RESOURCE_EXHAUSTED)",
    "Gemini: RESOURCE_EXHAUSTED",
])
def test_gemini_rate_limit_with_a_google_reason_is_a_passing_error(text):
    """Fix round 1: a working paid key on a per-minute limit must not show "no credit or quota"."""
    assert out_reason("gemini", text) is None


def test_gemini_reasons_never_reach_the_error_text():
    """Fix round 1: only the status and the app's own markers leave the provider; the markers carry a hyphen, which no
    Google status or reason has, so a Google token can never match them."""
    assert error_codes(FIX["gemini"]["per_minute_with_reason"]["body"]["error"]) == "RESOURCE_EXHAUSTED per-minute"
    assert error_codes(FIX["gemini"]["per_minute_reason_quota_exceeded"]["body"]["error"]) == "RESOURCE_EXHAUSTED"


def test_routing_ping_precheck_end_to_end(tmp_path, monkeypatch, capsys):
    """Fix round 1: the command the app runs (`routing ping --route gemini --precheck`) writes no credit to the shared
    state file, and an offline answer leaves the file untouched."""
    from livetips_m0 import routing
    state = tmp_path / "ai-routes.json"
    monkeypatch.setenv("LT_AI_STATE", str(state))
    legs = {"gemini": Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)")}
    monkeypatch.setattr(routing, "make_legs", lambda *a, **k: legs)
    assert routing.main(["ping", "--route", "gemini", "--precheck"]) == 0
    st = json.loads(state.read_text(encoding="utf-8"))["gemini"]
    assert st["down"] is True and st["reason"] == "credit"
    assert SECRET not in capsys.readouterr().out
    legs["gemini"] = Leg("URLError: timed out")
    state.unlink()
    # fix round 2: no answer exits 3, so the app checks again at the next trigger instead of waiting 30 minutes
    assert routing.main(["ping", "--route", "gemini", "--precheck"]) == routing.PRECHECK_NO_ANSWER == 3
    assert not RouteState(str(state)).is_down("gemini")         # offline: nothing marked down
    legs["gemini"] = Leg()
    assert routing.main(["ping", "--route", "gemini", "--precheck"]) == 0
    legs["gemini"] = Leg("URLError: timed out")
    assert routing.main(["ping", "--route", "gemini"]) == 0     # a plain ping (PB-98 Check) keeps its exit status


@pytest.mark.parametrize("status,state", [(400, "INVALID_ARGUMENT"), (503, "UNAVAILABLE")])
def test_gemini_credit_words_count_only_on_a_quota_error(status, state):
    """Fix round 2 (review blocker 1): a bad-argument or server error whose message speaks of billing or a prepaid
    credit is not "no credit or quota"; the same message on a 429 RESOURCE_EXHAUSTED is."""
    msg = "Your prepayment credits are depleted. Please go to AI Studio to manage your project and billing."
    codes = error_codes({"code": status, "status": state, "message": msg})
    assert codes == state
    assert out_reason("gemini", "Gemini: HTTP " + str(status) + " (" + codes + ")") is None
    assert error_codes({"code": 429, "status": "RESOURCE_EXHAUSTED", "message": msg}) == "RESOURCE_EXHAUSTED credit-depleted"


def test_gemini_per_minute_with_billing_words_is_a_passing_error():
    """Fix round 3 (review round 2, blocker 2): a per-minute violation stops before the message words are read; a
    daily violation next to it is still a daily quota."""
    e = FIX["gemini"]["per_minute_with_billing_words"]["body"]["error"]
    assert error_codes(e) == "RESOURCE_EXHAUSTED per-minute"
    assert out_reason("gemini", "Gemini: HTTP 429 (" + error_codes(e) + ")") is None
    mixed = FIX["gemini"]["daily_and_per_minute"]["body"]["error"]
    assert error_codes(mixed) == "RESOURCE_EXHAUSTED daily-quota"
    assert out_reason("gemini", "Gemini: HTTP 429 (" + error_codes(mixed) + ")") == "quota"


@pytest.mark.parametrize("text", ["ClaudeCode: API Error: 429 rate limit exceeded", "ClaudeCode: prompt is too long: context limit",
                                  'ClaudeCode: API Error: 429 {"type":"rate_limit_error"}',
                                  # fix round 3 (review round 2, 65): the reviewer's texts, other limits than the plan's
                                  "ClaudeCode: output token limit exceeded", "ClaudeCode: file size limit",
                                  "ClaudeCode: max turns limit reached", "ClaudeCode: Request exceeds the 20 MB limit"])
def test_claude_account_rate_limit_is_not_the_plan_limit(text):
    """Fix round 2 (review, 70): a short rate limit or a context limit on the Claude account is a passing error.
    Fix round 3: the plan limit only by its own phrases (routing.PLAN_LIMIT_WORDS), never the bare word "limit"."""
    assert out_reason("code", text) is None


@pytest.mark.parametrize("text", ["ClaudeCode: 429 Claude usage limit reached. Your limit will reset at 5pm",
                                  "ClaudeCode: weekly limit reached", "ClaudeCode: 5-hour limit reached|1764291429",
                                  "ClaudeCode: You've hit your limit · resets 3pm (Europe/Kyiv)", "ClaudeCode: Claude usage limit reached",
                                  "ClaudeCode: weekly limit", "ClaudeCode: 5-hour limit", "ClaudeCode: Opus weekly limit reached",
                                  "ClaudeCode: Claude AI usage limit reached|1793977200"])
def test_claude_account_plan_limit_still_counts_with_a_429(text):
    assert out_reason("code", text) == "limit"


def test_plan_limit_words_match_the_swift_list():
    """Fix round 3: the Python and Swift lists of the plan-limit phrases are the same (LiveTipsCore AICredit)."""
    import re
    from livetips_m0.routing import PLAN_LIMIT_WORDS
    swift = (Path(__file__).parents[3] / "app" / "Sources" / "LiveTipsCore" / "AICredit.swift").read_text(encoding="utf-8")
    m = re.search(r"planLimitWords = \[([^\]]*)\]", swift)
    assert m and tuple(re.findall(r'"([^"]*)"', m.group(1))) == PLAN_LIMIT_WORDS


def test_no_credit_during_the_tips_switches(tmp_path, monkeypatch):
    """Fix round 1: the tips job switches on no credit like the notes do, with reason credit."""
    monkeypatch.setenv("LT_AI_STAGE", "tips")
    gem, api = Leg("Gemini: HTTP 429 (RESOURCE_EXHAUSTED credit-depleted)"), Leg(text="a tip")
    p = RoutedProvider("tips", "gemini", {"gemini": gem, "api": api}, state=RouteState(str(tmp_path / "ai-routes.json")),
                       chain=["gemini", "api"])
    c = complete(p)
    assert c.error is None and c.route == "api" and c.switched_from == "gemini"
    row = json.loads((tmp_path / "ai-switches.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert (row["job"], row["from"], row["to"], row["reason"]) == ("tips", "gemini", "api", "credit")


def test_notes_say_which_ai_made_them():
    assert callnotes.made_line("claude-sonnet-5-5", {"route": "code", "model": "claude-code/sonnet"}).endswith(
        "by claude-code/sonnet via code.")
    assert callnotes.made_line("claude-sonnet-5-5", {}).endswith("by claude-sonnet-5-5.")
    assert time.strftime("%Y-%m-%d") in callnotes.made_line("m", {})


SHARED = json.loads((Path(__file__).parent / "fixtures" / "out_reason_cases_pb132.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("route,text,want", SHARED["cases"])
def test_shared_out_reason_cases(route, text, want):
    """Fix round 5 (review, 50): the cases CoreChecks also runs on LiveTipsCore AICredit.outReason; a Claude plan-limit
    phrase such as "session limit" is not a Codex limit."""
    assert out_reason(route, text) == want


def test_codex_limit_words_match_the_swift_list():
    import re
    from livetips_m0.routing import CODEX_LIMIT_WORDS
    swift = (Path(__file__).parents[3] / "app" / "Sources" / "LiveTipsCore" / "AICredit.swift").read_text(encoding="utf-8")
    m = re.search(r"codexLimitWords = \[([^\]]*)\]", swift)
    assert m and tuple(re.findall(r'"([^"]*)"', m.group(1))) == CODEX_LIMIT_WORDS


class ModelLeg(Leg):
    """Fails only on one model: a daily quota of the notes model while a small model still answers."""
    def __init__(self, bad_model, error):
        super().__init__()
        self.bad_model, self.bad_error, self.models = bad_model, error, []

    def complete(self, **kw):
        self.models.append(kw.get("model"))
        self.error = self.bad_error if kw.get("model") == self.bad_model else None
        return super().complete(**kw)


def test_precheck_asks_the_notes_model_and_a_failure_stays(tmp_path, monkeypatch):
    """Fix round 5 (review, 60): `ping --precheck --job after=<model>` asks the model the notes use on a Gemini key, so a
    daily quota on it is not cleared by a pass on a smaller model; the first failure stops the check."""
    from livetips_m0 import routing
    state = tmp_path / "ai-routes.json"
    monkeypatch.setenv("LT_AI_STATE", str(state))
    leg = ModelLeg("gemini-3.8-flash", "Gemini: HTTP 429 (RESOURCE_EXHAUSTED daily-quota)")
    monkeypatch.setattr(routing, "make_legs", lambda *a, **k: {"gemini": leg})
    RouteState(str(state)).mark_down("gemini", "credit", error="Gemini: HTTP 429")
    args = ["ping", "--route", "gemini", "--precheck", "--job", "tips=gemini-3.5-flash-lite", "--job", "after="]
    assert routing.main(args) == 0
    assert leg.models == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]      # the notes' default model is asked
    st = json.loads(state.read_text(encoding="utf-8"))["gemini"]
    assert st["down"] is True and st["reason"] == "quota"
    leg.bad_model = None
    assert routing.main(["ping", "--route", "gemini", "--precheck", "--job", "after=gemini-3.8-flash"]) == 0
    assert not RouteState(str(state)).is_down("gemini")


class CutLeg(Leg):
    """A reasoning model that thinks past the check's output limit: the answer is cut (incomplete max_output_tokens)."""
    def __init__(self):
        super().__init__()
        self.extras = []

    def complete(self, **kw):
        self.extras.append(kw.get("extra"))
        self.error = "OpenAI: max_output_tokens"
        c = super().complete(**kw)
        c.incomplete = "max_output_tokens"
        return c


def test_precheck_cut_answer_is_a_pass_in_one_request(tmp_path, monkeypatch):
    """Fix round 6 (review, 45): on gpt-6.1-sol the check's few tokens may all go to reasoning. A cut answer means the
    key answered (it has credit): the check passes, clears an old "no credit", asks once (single_request) and exits 0."""
    from livetips_m0 import routing
    state = tmp_path / "ai-routes.json"
    monkeypatch.setenv("LT_AI_STATE", str(state))
    leg = CutLeg()
    monkeypatch.setattr(routing, "make_legs", lambda *a, **k: {"openai": leg})
    RouteState(str(state)).mark_down("openai", "credit", error="OpenAI: HTTP 429 (insufficient_quota)")
    assert routing.main(["ping", "--route", "openai", "--precheck", "--job", "after="]) == 0
    assert leg.extras == [{"single_request": True}]
    assert not RouteState(str(state)).is_down("openai")


def test_precheck_models_only_for_key_routes_that_pick_a_model():
    from livetips_m0.routing import precheck_models
    assert precheck_models("gemini", ["after=", "tips=gemini-x"]) == ["gemini-3.8-flash", "gemini-x"]
    assert precheck_models("openai", ["after=gpt-q"]) == ["gpt-q"]
    assert precheck_models("code", ["after=sonnet"]) == [] and precheck_models("api", ["after="]) == []


def test_recorded_bodies_cite_their_source():
    """Fix round 8 (review blocker: hand-written bodies, no citations): every recorded body is verified and names its
    source; the hand-written rule checks are kept apart and never count as provider wording."""
    for prov, group in RAW["recorded"].items():
        for name, case in group.items():
            assert case["verified"] is True, (prov, name)
            assert "https://" in case["source"] or "Claude Code CLI" in case["source"], (prov, name)
    for prov, group in RAW["regression"].items():
        assert all("verified" not in c and "source" not in c for c in group.values()), prov


@pytest.mark.parametrize("word", ["prepaid", "credit balance", "billing account", "credits are depleted"])
def test_gemini_guessed_credit_words_are_gone(word):
    """Fix round 8: only Google's recorded wording ("prepayment credits are depleted") means no credit; the guessed
    words of earlier rounds stay an unknown error, which marks nothing (fails before the fix: they gave credit)."""
    msg = "Something about the " + word + " here."
    assert error_codes({"code": 429, "status": "RESOURCE_EXHAUSTED", "message": msg}) == "RESOURCE_EXHAUSTED"


def test_gemini_quota_reached_is_apart_from_no_credit(tmp_path, monkeypatch):
    """Fix round 8: Google's "exceeded your current quota" 429 is "quota", not "credit"; the job switches as on no
    credit and the switch says quota (fails before the fix: no rule read it, the key was never marked)."""
    def fail(*a, **k):
        raise http_error(429, FIX["gemini"]["quota_exceeded"]["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    code = Leg(text="notes")
    p = routed(tmp_path, {"gemini": GeminiProvider(SECRET), "code": code})
    c = complete(p)
    assert c.error is None and c.route == "code"
    assert p.state.read()["gemini"]["reason"] == "quota"
    row = json.loads((tmp_path / "ai-switches.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["reason"] == "quota"


@pytest.mark.parametrize("name", ["credit_balance_exhausted", "organization_usage_limit_exceeded"])
def test_openai_no_credit_by_type_whatever_the_code(monkeypatch, name):
    """Fix round 8: these OpenAI codes carry type insufficient_quota; the type is passed on (fails before the fix:
    only param and code were, so this no credit was missed)."""
    def fail(*a, **k):
        raise http_error(429, FIX["openai"][name]["body"])
    monkeypatch.setattr("urllib.request.urlopen", fail)
    c = complete(OpenAIProvider(SECRET))
    assert c.error == "OpenAI: HTTP 429 (" + name + " insufficient_quota)"
    assert out_reason("openai", c.error) == "credit"
