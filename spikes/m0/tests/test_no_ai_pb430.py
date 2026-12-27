"""PB-430 (QA 27.12, Dev 0.36.3): with the components installed and no AI signed in, the windows showed the raw
"Codex: not logged in with ChatGPT" (Call memory, an answer in the tips window), "The notes for this call could not be
written ... logs/notes.log" after End call, and Ask about Pacenote said "The answer is not available right now" under
its promise of a built-in help card. The core now names this state with one code, `no_ai`, and keeps the raw text in
the log; a real failure of a signed-in AI keeps its own words.
"""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from livetips_m0 import callnotes, deep, docs_ask, engine, memory, prepfail, thread_agent
from livetips_m0.providers import Completion

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CASES = json.loads((HERE / "fixtures" / "no_ai_cases_pb430.json").read_text(encoding="utf-8"))
QA_TEXT = "Codex: not logged in with ChatGPT"


@pytest.mark.parametrize("route,text,expected", CASES)
def test_the_shared_rule_names_only_a_signed_out_ai(route, text, expected):
    """The same cases run in CoreChecks on LiveTipsCore NoAIGate.matches: a limit, credit, a rejected key, a quota, a
    timeout or a server error is never "no AI signed in" (criterion 3)."""
    assert prepfail.no_ai(text, route) is expected


def test_call_memory_answers_no_ai_without_the_raw_text(monkeypatch, capsys, tmp_path):
    def signed_out(*a, **k):
        raise RuntimeError("model request failed: " + QA_TEXT)
    monkeypatch.setattr(memory, "ask", signed_out)
    monkeypatch.setenv("LT_AI_ROUTE", "codex")
    assert memory.main(["--root", str(tmp_path), "--q", "What did we agree about the export?"]) == 1
    out, err = capsys.readouterr()
    obj = json.loads(out.strip().splitlines()[-1])
    assert obj == {"ok": False, "error": "", "code": "no_ai"}
    assert QA_TEXT in err                          # the raw text goes to the log (stderr is after-call.log)


def test_call_memory_keeps_a_real_failure(monkeypatch, capsys, tmp_path):
    def limited(*a, **k):
        raise RuntimeError("model request failed: You've hit your usage limit")
    monkeypatch.setattr(memory, "ask", limited)
    monkeypatch.setenv("LT_AI_ROUTE", "codex")
    memory.main(["--root", str(tmp_path), "--q", "What did we agree about the export?"])
    obj = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert obj["ok"] is False and "code" not in obj


def _notes_run(tmp_path, monkeypatch, capsys, error: str) -> dict:
    md = tmp_path / "2026-12-27 10-00 Weekly sync.md"
    md.write_text("[10:00:01] Me: hello\n", encoding="utf-8")

    def fails(*a, **k):
        raise RuntimeError("model request failed: " + error)
    monkeypatch.setattr(callnotes, "make_notes", fails)
    monkeypatch.setenv("LT_AI_ROUTE", "codex")
    a = SimpleNamespace(md=str(md), model="m", lang="auto", aliases="", project_config="", meeting=False,
                        rewrite=False, evidence="", agreements=False)
    assert callnotes._run(a, 0.0) == 1
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_the_notes_say_no_ai_with_a_code_the_app_reads(tmp_path, monkeypatch, capsys):
    res = _notes_run(tmp_path, monkeypatch, capsys, QA_TEXT)
    assert res["ok"] is False and res["code"] == "no_ai"


def test_notes_that_failed_for_another_reason_have_no_code(tmp_path, monkeypatch, capsys):
    res = _notes_run(tmp_path, monkeypatch, capsys, "the call agent failed: TimeoutError")
    assert res["ok"] is False and "code" not in res


@pytest.mark.parametrize("uk", [False, True])
def test_the_tips_window_card_says_the_shared_sentence(uk):
    body = engine.deep_item({"error": QA_TEXT}, uk)
    assert body["no_ai"] is True and body["gist"] == engine.NO_AI_SENTENCE["uk" if uk else "en"]
    assert "Codex" not in body["gist"] and "logged" not in body["gist"]
    # a real failure keeps its own card (not named as not signed in)
    other = engine.deep_item({"error": "no project folder for this call"}, uk)
    assert "no_ai" not in other and "no project folder" in other["gist"]


def test_the_sentence_is_the_apps_one_in_en_and_uk():
    """One shared sentence: the engine's card, the tips page and the Mac's i18n ai.none say the same."""
    page = (REPO / "app" / "Resources" / "tips" / "tips.js").read_text(encoding="utf-8")
    for lang in ("en", "uk"):
        t = json.loads((REPO / "app" / "Resources" / "i18n" / (lang + ".json")).read_text(encoding="utf-8"))
        s = engine.NO_AI_SENTENCE[lang]
        assert t["ai.none"] == s and "noAI: { text: '" + s + "'" in page
        assert "\u2014" not in s and not re.search(r"\.log|python|code \d", s)


def test_a_question_in_the_tips_window_ends_as_no_ai(tmp_path, monkeypatch):
    from test_ask_threads_b1 import engine as make_engine, events, settle
    eng, _, out = make_engine(tmp_path)
    monkeypatch.setattr(thread_agent, "search", lambda *a, **k: {"answered": False, "error": QA_TEXT, "cost_usd": 0.0})
    monkeypatch.setattr(deep, "thread_lookup", lambda *a, **k: {"error": QA_TEXT, "cost_usd": 0.0})
    eng.on_thread("t1", "Was Stripe in Phase 2?", None)
    settle(eng)
    fin = [e for e in events(out, "t1") if e["event"] == "final"][-1]
    assert fin["answered"] is False and fin["error"] == "no_ai"
    assert events(out, "t1")[-1]["status"] == "failed"


class SignedOut:
    """A provider whose every request fails as the signed-out Codex does."""

    def __init__(self, error: str = QA_TEXT):
        self.error, self.calls = error, 0

    def complete(self, model, system, user, max_tokens=1000, cache_ttl=None, **kw):
        self.calls += 1
        return Completion(model=model, t_start=0.0, t_done=0.0, text="", error=self.error)


EXAMPLES = [("how do I turn on follow-up emails?", "en"), ("як увімкнути листи після дзвінка?", "uk")]


@pytest.mark.parametrize("question,lang", EXAMPLES)
def test_ask_about_pacenote_says_no_ai_for_its_example_question(question, lang, tmp_path):
    """The window's own example question ends with the no-AI reason (the app shows the shared sentence and Settings >
    AI), with a built-in card when one matches, never the bare "not available right now" (verdict unavailable without
    a reason). The second step is not tried once the first said no AI is signed in."""
    prov = SignedOut()
    res = docs_ask.ask(question, lang, [], repo_root=REPO, provider=prov, model="m", support_dir=tmp_path)
    assert res["reason"] == "no_ai" and res.get("gap") is False
    assert (res["answered"] is True and res["source"] == "card") or res.get("verdict") == "unavailable", res
    assert prov.calls == 1


def test_a_matching_card_still_answers_and_says_no_ai(tmp_path):
    res = docs_ask.ask("як увімкнути листи після дзвінка?", "uk", [], repo_root=REPO, provider=SignedOut(), model="m",
                       support_dir=tmp_path)
    assert res["answered"] is True and res["source"] == "card" and res["reason"] == "no_ai"


def test_ask_about_pacenote_without_any_ai_way_says_no_ai(tmp_path):
    res = docs_ask.ask("how do I turn on follow-up emails?", "en", [], repo_root=REPO, provider=None, support_dir=tmp_path)
    assert res["reason"] == "no_ai"


def test_ask_about_pacenote_keeps_a_real_failure(tmp_path):
    res = docs_ask.ask("zzqx unrelated words", "en", [], repo_root=REPO, provider=SignedOut("Claude: HTTP 500"),
                       model="m", support_dir=tmp_path)
    assert res.get("reason") != "no_ai"
