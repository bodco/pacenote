"""PB-337: live translation when a way fails. No local model: asked once per call. Route exit 1 logs a code (no text).
A project that allows only local AI never reaches an API. No way at all: one quiet note (`unavailable`)."""
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).absolute().parents[3] / "recorder" / "src"))
sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
import translate as TR  # noqa: E402
from livetips_m0 import translate_text as TT  # noqa: E402


def no_model(tr):
    probes = []

    def opener(url, timeout=None):
        probes.append(1)
        return io.BytesIO(json.dumps({"models": [{"name": "other:latest"}]}).encode())

    tr._opener = type("O", (), {"open": staticmethod(opener)})()
    return probes


def boom(*a, **k):
    raise OSError("down")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("LT_TRANSLATE_ROUTE", "LT_AI_ROUTE"):
        monkeypatch.delenv(k, raising=False)


def test_no_local_model_is_checked_once_per_call_on_power(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(TR.time, "monotonic", lambda: t[0])
    tr = TR.Translator({"on_battery": False})
    probes = no_model(tr)
    for _ in range(5):
        assert tr.translate("Bonjour", "fr", "en") is None
        t[0] += 120
    assert len(probes) == 1
    tr2 = TR.Translator({})                  # a new call builds a new Translator and asks again
    probes2 = no_model(tr2)
    tr2.translate("Bonjour", "fr", "en")
    assert len(probes2) == 1


def test_route_exit_logs_its_code_not_content(monkeypatch):
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    logs = []
    tr = TR.Translator({"translate_cmd": ["x"]}, log=logs.append)
    tr._ollama_up = lambda: False
    out = subprocess.CompletedProcess(["x"], 1, stdout='{"error": "request_failed"}\n', stderr="secret text Bonjour")
    monkeypatch.setattr(TR.subprocess, "run", lambda *a, **k: out)
    assert tr.translate("Bonjour", "fr", "en") is None
    assert logs == ["translate: route: exit 1 (request_failed)"]
    out2 = subprocess.CompletedProcess(["x"], 1, stdout="Bonjour secret", stderr="")
    monkeypatch.setattr(TR.subprocess, "run", lambda *a, **k: out2)
    logs.clear()
    tr.translate("Bonjour", "fr", "en")
    assert logs == ["translate: route: exit 1"]             # an unknown or older output: no code, no content


def test_local_failure_goes_to_the_route_once(monkeypatch):
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    tr = TR.Translator({"translate_cmd": ["x"]})
    tr._ollama_up = lambda: True
    calls = []

    def local(*a):
        calls.append("local")
        raise OSError("down")

    tr._ollama = local
    tr._route = lambda *a: calls.append("route") or "Good evening"
    assert tr.translate("Bonsoir", "fr", "en") == "Good evening"
    assert calls == ["local", "route"] and tr.unavailable is False


def test_local_only_project_never_runs_the_route_command(monkeypatch):
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    monkeypatch.setenv("LT_AI_ROUTE", "local")
    ran = []
    monkeypatch.setattr(TR.subprocess, "run", lambda *a, **k: ran.append(a))
    tr = TR.Translator({"translate_cmd": ["x"]})
    assert tr.cmd == []
    tr._ollama_up = lambda: True
    tr._ollama = boom
    assert tr.translate("Bonsoir", "fr", "en") is None
    assert tr.translate("Bonsoir", "fr", "en") is None
    assert ran == [] and tr.unavailable is True


def test_local_only_command_builds_no_provider_and_asks_no_api(monkeypatch, capsys):
    """The most important check: LT_AI_ROUTE=local with API keys in the environment never reaches an API."""
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    monkeypatch.setenv("LT_AI_ROUTE", "local")
    for k in ("CLAUDE_API", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "x")
    from livetips_m0 import routing
    built = []
    monkeypatch.setattr(routing, "provider_from_env", lambda *a, **k: built.append(1))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"text": "Bonsoir", "src": "fr", "dst": "en"})))
    assert TT.main() == 1
    assert built == []
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"error": "local_only"}


def test_command_codes_not_allowed_and_bad_input(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"text": "Bonsoir", "src": "fr", "dst": "en"})))
    assert TT.main() == 1                                   # no LT_TRANSLATE_ROUTE
    assert json.loads(capsys.readouterr().out)["error"] == "not_allowed"
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert TT.main() == 1
    assert json.loads(capsys.readouterr().out)["error"] == "bad_input"


def test_request_failed_code():
    class P:
        preferred = None

        def complete(self, **k):
            return type("C", (), {"error": "boom Bonsoir", "text": ""})()

    with pytest.raises(TT.Refused) as e:
        TT.translate("Bonsoir", "fr", "en", provider=P())
    assert e.value.code == "request_failed"


def test_no_way_for_two_lines_in_a_row_sets_the_note_and_an_answer_clears_it():
    tr = TR.Translator({})
    tr._ollama_up = lambda: False
    assert tr.translate("Bonjour", "fr", "en") is None and tr.unavailable is False     # one line: no note yet
    assert tr.translate("Bonjour", "fr", "en") is None and tr.unavailable is True
    tr._ollama_up = lambda: True
    tr._ollama = lambda *a: "Hello"
    assert tr.translate("Bonjour", "fr", "en") == "Hello" and tr.unavailable is False


def test_one_route_failure_between_answers_never_shows_the_note(monkeypatch):
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    tr = TR.Translator({"translate_cmd": ["x"]})
    tr._ollama_up = lambda: False
    seen = []
    for ok in (True, False, True, False, True):
        tr._route = (lambda *a: "Good evening") if ok else boom
        tr.translate("Bonsoir", "fr", "en")
        seen.append(tr.unavailable)
    assert seen == [False] * 5


def test_a_rejected_answer_is_not_a_missing_way():
    tr = TR.Translator({})
    tr._ollama_up = lambda: True
    tr._ollama = lambda *a: "Bonsoir"           # repeats the text: rejected, but the way works
    for _ in range(3):
        assert tr.translate("Bonsoir", "fr", "en") is None
    assert tr.unavailable is False


@pytest.mark.parametrize("flag", [None, "0"])
@pytest.mark.parametrize("local", ["missing", "raises", "rejected"])
def test_without_the_call_permission_a_stale_command_never_runs(monkeypatch, flag, local):
    """The state the app really makes for a project that allows only local AI: no flag (or 0), API keys stripped, but a
    stale translate_cmd may still sit in config.json. Whatever the local way does, nothing starts a command."""
    if flag is not None:
        monkeypatch.setenv("LT_TRANSLATE_ROUTE", flag)
    for k in ("CLAUDE_API", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "x")
    ran = []
    monkeypatch.setattr(TR.subprocess, "run", lambda *a, **k: ran.append(a))
    tr = TR.Translator({"translate_cmd": ["python", "-m", "livetips_m0.translate_text"], "translate_dir": "d"})
    assert tr.cmd == []
    tr._ollama_up = lambda: local != "missing"
    tr._ollama = boom if local == "raises" else (lambda *a: "Bonsoir")
    for _ in range(3):
        assert tr.translate("Bonsoir", "fr", "en") is None
    assert ran == []


def test_same_is_not_a_failure():
    tr = TR.Translator({})
    tr._ollama_up = lambda: True
    tr._ollama = lambda *a: "SAME"
    assert tr.translate("Hello", "en", "en") is None and tr.unavailable is False
