"""PB-179, skill part: ask threads in a Cowork call, where there is no Pacenote engine. The skill answers the thread
itself and writes the same events the engine writes (spikes/m0/livetips_m0/engine.py _thread_event, on_thread):
<call>.threads.jsonl next to the tips file the window reads (status searching, final, clarify) and one thin
thread_ref row in tips.jsonl. read_delta prints an inbox line of kind thread as @@THREAD and never an empty @@ASK."""
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from livetips_m0.rules import Rules

HERE = Path(__file__).absolute()
REPO = HERE.parents[3]
RD = REPO / "recorder" / "bin" / "read_delta.py"


def run_rd(tmp_path, inbox_lines, emit="", tips_name="call.app.tips.jsonl"):
    d = tmp_path / "c"
    d.mkdir(exist_ok=True)
    md = d / "call.md"
    md.write_text("", encoding="utf-8")
    inbox = d / "call.inbox.jsonl"
    inbox.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in inbox_lines), encoding="utf-8")
    tips = d / tips_name
    r = subprocess.run([sys.executable, str(RD), str(md), "0", "--wait", "1", "--settle", "0", "--tips", str(tips),
                        "--inbox", str(inbox), "--inbox-offset", "0", "--emit-stdin"],
                       input=emit, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout, tips


def rows(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def test_thread_line_prints_thread_not_empty_ask(tmp_path):
    out, _ = run_rd(tmp_path, [
        {"t": "10:00:01", "kind": "thread", "id": "q1", "text": "Was Stripe in Phase 2?"},
        {"t": "10:00:05", "kind": "thread", "id": "q2", "text": "and the price?", "parent": "q1"}])
    assert "@@THREAD [10:00:01] id=q1 parent=- Was Stripe in Phase 2?" in out
    assert "@@THREAD [10:00:05] id=q2 parent=q1 and the price?" in out
    assert "@@ASK" not in out


def test_old_ask_line_stays_and_unknown_kinds_never_print_empty_ask(tmp_path):
    out, _ = run_rd(tmp_path, [
        {"t": "10:00:01", "text": "catch me up"},
        {"t": "10:00:02", "kind": "context_restore_agenda"},
        {"t": "10:00:03", "kind": "something_new", "x": 1},
        {"t": "10:00:03", "kind": "other_kind", "text": "hello"},
        {"t": "10:00:04", "kind": "thread", "text": "no id"},
        {"t": "10:00:05", "kind": "thread", "id": "q9", "text": "  "},
        {"t": "10:00:06", "text": "  "}])
    asks = [x for x in out.splitlines() if x.startswith("@@ASK")]
    assert asks == ["@@ASK [10:00:01] catch me up", "@@ASK [10:00:03] hello"]
    assert "@@THREAD" not in out


def test_window_commands_typed_as_threads_stay_ask(tmp_path):
    """The window sends every Enter as kind thread (tips.js askThread), so a command typed in the input ("стоп",
    "фокус: X", "онови спіч", "find: X", the quick asks) must still reach the skill as @@ASK, @@SOS or @@OFFTOPIC."""
    cmds = ["стоп", "Stop", "все", "кінець дзвінка", "end live", "фокус: billing", "Focus: Stripe", "онови спіч",
            "refresh speech", "find: Stripe price", "refresh context", "catch me up", "what was decided"]
    lines = [{"t": "10:00:%02d" % i, "kind": "thread", "id": "c%d" % i, "text": c} for i, c in enumerate(cmds)]
    lines += [{"t": "10:01:00", "kind": "thread", "id": "s1", "text": "SOS"},
              {"t": "10:01:01", "kind": "thread", "id": "o1", "text": "off topic"}]
    out, tips = run_rd(tmp_path, lines)
    assert "@@THREAD" not in out
    asks = [x for x in out.splitlines() if x.startswith("@@ASK")]
    assert asks == ["@@ASK [10:00:%02d] %s" % (i, c) for i, c in enumerate(cmds)]
    assert "@@SOS [10:01:00]" in out and "@@OFFTOPIC [10:01:01]" in out
    assert rows(tips) == [] and not tips.with_name("call.app.threads.jsonl").exists()


def test_questions_that_only_mention_a_command_stay_threads(tmp_path):
    out, _ = run_rd(tmp_path, [
        {"t": "10:00:01", "kind": "thread", "id": "q1", "text": "Should we stop the Stripe work?"},
        {"t": "10:00:02", "kind": "thread", "id": "q2", "text": "what is the focus of phase 2?"},
        {"t": "10:00:03", "kind": "thread", "id": "q3", "text": "стоп", "parent": "q1"},     # a follow-up is a question
        {"t": "10:00:04", "kind": "thread", "id": "q4", "text": "все про оплату Stripe?"}])
    assert [x for x in out.splitlines() if x.startswith("@@THREAD")] == [
        "@@THREAD [10:00:01] id=q1 parent=- Should we stop the Stripe work?",
        "@@THREAD [10:00:02] id=q2 parent=- what is the focus of phase 2?",
        "@@THREAD [10:00:03] id=q3 parent=q1 стоп",
        "@@THREAD [10:00:04] id=q4 parent=- все про оплату Stripe?"]
    assert "@@ASK" not in out


def _final_line(**kw):
    d = {"kind": "thread", "thread": "q1", "event": "final", "answered": True,
         "short": "Yes, Stripe subscriptions were in Phase 2",
         "say": "Yes, Stripe subscriptions were part of Phase 2.",
         "details": "The automatic price sync moved to Phase 3.",
         "facts": [{"text": "Stripe subscriptions in Phase 2", "owner": "Mike"}],
         "sources": [{"ref": "decisions/phase-2.md", "quote": "Stripe subscriptions: in"}]}
    d.update(kw)
    return json.dumps(d)


def test_emit_thread_events_go_to_threads_file_and_ref_to_tips(tmp_path):
    emit = "\n".join([
        json.dumps({"kind": "thread", "thread": "q1", "event": "status", "status": "searching",
                    "q": "Was Stripe in Phase 2?"}),
        json.dumps({"kind": "thread_ref", "thread": "q1", "q": "Was Stripe in Phase 2?", "t": "10:00:01",
                    "src": "10:00:01"}),
        json.dumps({"kind": "thread_ref", "thread": "q1", "q": "again"}),       # once per thread
        _final_line(),
    ]) + "\n"
    out, tips = run_rd(tmp_path, [], emit)
    assert "@@EMITTED 3" in out and "@@EMIT_ERROR" not in out
    th = tips.with_name("call.app.threads.jsonl")             # the window reads it next to the tips file
    ev = rows(th)
    assert [e["event"] for e in ev] == ["status", "final", "status"]
    assert ev[2]["status"] == "found"                  # the closing status row comes from read_delta
    for e in ev:
        assert e["schema_version"] == 1 and e["kind"] == "thread" and e["thread"] == "q1"
        assert e["step"] == "q1" and e["at"] and e["engine"] == "skill"
    fin = ev[1]
    assert fin["answered"] is True and fin["short"].startswith("Yes") and fin["sources"][0]["ref"]
    assert "details" in fin and "say" in fin and fin["facts"][0]["text"]
    tr = rows(tips)
    assert [t["kind"] for t in tr] == ["thread_ref"]          # never a kind: answer, never an event in the feed
    assert len(tr) == 1 and tr[0]["thread"] == "q1" and tr[0]["q"] and tr[0]["t"] == "10:00:01" and tr[0]["at"] and tr[0]["src"]


def test_final_is_normalized_like_the_engine(tmp_path):
    emit = _final_line(details="", facts=[], error=None,
                       sources=["notes/a.md", {"ref": ""}, {"ref": "b.md", "quote": "q" * 400}],
                       step="q2", parent="q1") + "\n"
    out, tips = run_rd(tmp_path, [], emit)
    e = rows(tips.with_name("call.app.threads.jsonl"))[0]
    assert "details" not in e and "facts" not in e and "error" not in e      # empty fields are dropped, as the engine does
    assert e["sources"] == [{"ref": "notes/a.md", "quote": ""}, {"ref": "b.md", "quote": "q" * 300}]
    assert e["step"] == "q2"


def test_clarify_has_at_most_three_options(tmp_path):
    emit = json.dumps({"kind": "thread", "thread": "q1", "event": "clarify", "options": ["a", "b", "c", "d", " "]}) + "\n"
    out, tips = run_rd(tmp_path, [], emit)
    assert rows(tips.with_name("call.app.threads.jsonl"))[0]["options"] == ["a", "b", "c"]


@pytest.mark.parametrize("bad", [
    {"kind": "thread", "event": "final", "answered": True, "short": "x"},                      # no thread id
    {"kind": "thread", "thread": "q1", "event": "dance"},                                        # unknown event
    {"kind": "thread", "thread": "q1", "event": "status", "status": "wandering"},               # unknown status
    {"kind": "thread", "thread": "q1", "event": "final", "answered": True},                      # an answer says nothing
    {"kind": "thread", "thread": "q1", "event": "clarify", "options": []},
    {"kind": "thread_ref", "thread": "q1"},                                                      # no question
])
def test_bad_thread_lines_are_reported_and_not_written(tmp_path, bad):
    out, tips = run_rd(tmp_path, [], json.dumps(bad) + "\n")
    assert "@@EMIT_ERROR" in out and "@@EMITTED 0" in out
    assert not tips.with_name("call.app.threads.jsonl").exists() and rows(tips) == []


def test_threads_file_follows_the_window_rule(tmp_path):
    out, tips = run_rd(tmp_path, [], _final_line() + "\n", tips_name="call.tips.jsonl")
    assert rows(tips.with_name("call.threads.jsonl"))[0]["event"] == "final"


def test_thread_constraints_do_not_touch_other_kinds():
    v = jsonschema.Draft202012Validator(Rules().tip_schema)
    other = {"kind": "answer", "gist": "x", "src": "10:00:00", "q": "y", "sources": ["a.md"],
             "facts": ["f%d" % i for i in range(20)], "status": 1, "event": "x", "options": "z"}
    assert not list(v.iter_errors(other))


def test_schema_has_thread_events():
    r = Rules()
    v = jsonschema.Draft202012Validator(r.tip_schema)
    ok = [
        {"schema_version": 1, "engine": "skill", "kind": "thread_ref", "thread": "q1", "q": "Was Stripe in Phase 2?",
         "t": "10:00:01", "at": "10:00:01", "src": "10:00:01"},
        {"schema_version": 1, "engine": "app", "kind": "thread", "thread": "q1", "step": "q1", "event": "status",
         "status": "searching", "q": "x", "at": "10:00:01"},
        {"schema_version": 1, "engine": "app", "kind": "thread", "thread": "q1", "step": "q1", "event": "final",
         "answered": True, "short": "Yes", "say": "Yes.", "details": "d", "facts": [{"text": "f"}],
         "sources": [{"ref": "a.md", "quote": ""}], "route": "claude", "model": "m", "replaces": "preliminary",
         "at": "10:00:02"},
        {"schema_version": 1, "engine": "app", "kind": "thread", "thread": "q1", "step": "q1", "event": "clarify",
         "options": ["a", "b"], "at": "10:00:02"},
    ]
    for x in ok:
        assert not list(v.iter_errors(x)), x
    bad = [{"kind": "thread", "thread": "q1", "step": "q1", "at": "x"},                  # no event
           {"kind": "thread", "step": "q1", "event": "final"},                           # no thread
           {"kind": "thread", "thread": "q1", "step": "q1", "event": "dance"},
           {"kind": "thread_ref", "thread": "q1"}]
    for x in bad:
        assert list(v.iter_errors(x)), x


def test_not_found_final_keeps_answered_false(tmp_path):
    emit = json.dumps({"kind": "thread", "thread": "q1", "event": "final", "answered": False}) + "\n"
    out, tips = run_rd(tmp_path, [], emit)
    ev = rows(tips.with_name("call.app.threads.jsonl"))
    assert ev[0]["answered"] is False and "short" not in ev[0]
    assert ev[1]["status"] == "not_found"


def test_caps_match_the_engine(tmp_path):
    emit = _final_line(facts=["f%d" % i for i in range(20)], sources=[{"ref": "s%d.md" % i} for i in range(12)]) + "\n"
    out, tips = run_rd(tmp_path, [], emit)
    e = rows(tips.with_name("call.app.threads.jsonl"))[0]
    assert len(e["facts"]) == 12 and e["facts"][0] == {"text": "f0"} and len(e["sources"]) == 8


def test_thread_ref_not_repeated_across_calls(tmp_path):
    ref = json.dumps({"kind": "thread_ref", "thread": "q1", "q": "x"}) + "\n"
    run_rd(tmp_path, [], ref)
    out, tips = run_rd(tmp_path, [], ref)
    assert len(rows(tips)) == 1
