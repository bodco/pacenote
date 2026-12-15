"""PB-15 A7 (spec docs/specs/PB-15-call-analysis-presets.md, 5.1, 5.4): the one request of the call analysis job. The
app's job (LiveTipsCore CallAnalysisJob, CoreChecks callAnalysisJobPB15) plans the routes, retries and caps; this side
sends exactly one request on the pinned route and reports the text or the AI's own error, never retrying itself."""
import json

from livetips_m0.call_analysis import ask_once, main
from livetips_m0.providers import Completion, FakeProvider


class _Failing:
    def __init__(self, error):
        self.error = error
        self.calls = 0

    def complete(self, **kw):
        self.calls += 1
        return Completion(model=kw["model"], error=self.error)


def test_one_request_returns_the_text():
    p = FakeProvider(lambda model, user: '{"criteria": []}')
    r = ask_once("sys", "the transcript", "claude-sonnet-5-5", provider=p)
    assert r["ok"] is True and r["text"] == '{"criteria": []}' and r["model"] == "claude-sonnet-5-5"
    assert len(p.calls) == 1 and p.calls[0]["user"] == "the transcript"
    assert r["route"] == "api" and r["usd"] is not None and r["usd"] > 0    # a metered route reports its cost


def test_an_error_is_passed_on_once_without_retry():
    p = _Failing("HTTP 401: invalid x-api-key")
    r = ask_once("sys", "u", "claude-sonnet-5-5", provider=p)
    assert r == {"ok": False, "error": "HTTP 401: invalid x-api-key"} and p.calls == 1


def test_an_account_route_has_no_spend():
    class _Account(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.route = "code"
            return c
    r = ask_once("sys", "u", "claude-sonnet-5-5", provider=_Account(lambda m, u: "x"))
    assert r["ok"] is True and r["route"] == "code" and r["usd"] is None


def test_command_line(tmp_path, capsys):
    f = tmp_path / "prompt.json"
    f.write_text(json.dumps({"system": "s", "user": "Привіт"}), encoding="utf-8")
    p = FakeProvider(lambda model, user: "answer " + user)
    assert main(["--ask", "--prompt", str(f), "--model", "m"], provider=p) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["text"] == "answer Привіт"
    assert main(["--ask", "--prompt", str(tmp_path / "missing.json")], provider=p) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "prompt not read" in out["error"] and len(p.calls) == 1
