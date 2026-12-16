"""PB-174 (first tip): the app starts the tips engine while the recorder loads its speech model (9 s on the tester's
call); the recorder writes the transcript header only after the model is loaded. The engine waited for that file
and only then built the call context (the PM's note, `lt search` and `lt digest`, up to 35 s), so the context could
not use the model load and the first lines waited for it. The context needs no transcript, so it is now built while
the engine waits for the file. Synthetic call only (Mike and Emily); the lt runs are a stand-in script that sleeps."""
import datetime as dt
import json
import sys
import threading
import time

from livetips_m0 import context, latency_audit
from livetips_m0.live import now_sod, run
from livetips_m0.providers import FakeProvider
from test_engine import CFG, responder

LT_S = 0.5          # each stand-in lt run (search, digest); the real ones have timeouts of 25 s and 10 s
FAKE_LT = """import sys, time
time.sleep({s})
if sys.argv[1] == "digest":
    print("Emily asked about the rollout plan on the last call.")
""".format(s=LT_S)


def test_call_context_is_built_while_the_recorder_loads_its_model(tmp_path, monkeypatch):
    lt = tmp_path / "fake_lt.py"
    lt.write_text(FAKE_LT, encoding="utf-8")
    proj = tmp_path / "proj"
    (proj / "_notion").mkdir(parents=True)
    (proj / "_notion" / "current-state.md").write_text("Pilot for the support team starts on 15.01.", encoding="utf-8")
    md = tmp_path / "live-call.md"
    started = threading.Event()
    real_build = context.build

    def build(*a, **k):
        started.set()
        return real_build(*a, **k)
    monkeypatch.setattr(context, "build", build)
    seen = {}

    def recorder():
        # the model load: the transcript file does not exist yet. Before PB-174 nothing started the context here, so
        # this waits out its 5 s and the file appears with the context not begun.
        seen["before_file"] = started.wait(5)
        tmp = tmp_path / "live-call.md.part"
        tmp.write_text("# Live transcript: live-call\n\n", encoding="utf-8")
        tmp.replace(md)                     # the header right after the model load, as the recorder's Writer does
        time.sleep(0.3)                     # the first speech and its segment
        now = dt.datetime.now()
        start = now - dt.timedelta(seconds=3)
        (tmp_path / "live-call.md.timing.jsonl").write_text(json.dumps(
            {"t": start.strftime("%H:%M:%S"), "ch": "them", "seg_end": now.strftime("%H:%M:%S.%f")[:-3],
             "written": now.strftime("%H:%M:%S.%f")[:-3]}) + "\n", encoding="utf-8")
        seen["line_at"] = now_sod()         # before the append: the engine may read the line at once
        with md.open("a", encoding="utf-8") as f:
            f.write("[{}] Other (en): Hi Mike, what would a rollout look like for our team?\n"
                    .format(start.strftime("%H:%M:%S")))

    th = threading.Thread(target=recorder)
    th.start()
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), project_root=str(proj),
               call_context="Rollout plan for the support team", lt_cmd=[sys.executable, str(lt)])
    run(cfg, md, tmp_path / "out", idle_min=0.03, provider=FakeProvider(responder, 0.01, 0.02), max_s=6,
        from_start=True)
    th.join()
    assert seen["before_file"], "the call context waited for the transcript file"
    out = tmp_path / "out"
    rows = [json.loads(x) for x in (out / "live-call.app.timing.jsonl").read_text(encoding="utf-8").splitlines()]
    ready = next(r for r in rows if r.get("outcome") == "engine_ready")
    assert ready["context_s"] >= LT_S - 0.1, "the lt runs ran"
    # the stand-in search prints no hits: engine_ready says the search part is missing, the digest came back
    assert ready["context_search"] is False and ready["context_digest"] is True
    first = next(r for r in rows if r.get("outcome") == "first_line")
    assert first["line_id"] == 0 and first["available_at"] >= seen["line_at"]
    ctx = (out / "live-call.app.context.md").read_text(encoding="utf-8")
    # the same context as before: the PM's note, the project state, the digest
    assert "Rollout plan for the support team" in ctx and "Pilot for the support team" in ctx
    assert "Emily asked about the rollout plan" in ctx
    ft = latency_audit.first_tip(rows)
    assert ft["speech_to_first_line_read_s"] is not None and ft["engine_start"]["context_s"] == ready["context_s"]
    assert ft["first_line_written_to_read_s"] is not None


def test_first_tip_summary_from_timing_rows():
    rows = [{"outcome": "engine_ready", "ready_at": 36002.0, "md_wait_s": 9.0, "context_s": 12.0,
             "context_wait_s": 0.0, "build_s": 0.4},
            {"outcome": "first_line", "line_id": 0, "src": "10:00:00", "written": 36006.0, "available_at": 36006.5},
            {"outcome": "first_line", "line_id": 0, "src": "10:00:30", "available_at": 36031.0},   # a restarted engine
            {"line_id": 2, "src": "10:00:05", "available_at": 36011.0, "outcome": "emitted", "emit_at": 36019.0},
            {"line_id": 3, "src": "10:00:09", "request": "sos", "outcome": "emitted", "emit_at": 36012.0}]
    ft = latency_audit.first_tip(rows)
    assert ft["first_speech_at"] == 36000.0, "the first line counts even when it started nothing"
    assert ft["speech_to_engine_ready_s"] == 2.0 and ft["speech_to_first_line_read_s"] == 6.5
    assert ft["speech_to_first_line_written_s"] == 6.0 and ft["first_line_written_to_read_s"] == 0.5
    early = [dict(rows[0], ready_at=35990.0)] + rows[1:]
    assert latency_audit.first_tip(early)["speech_to_engine_ready_s"] == -10.0
    assert ft["speech_to_first_card_s"] == 19.0, "HELP NOW is a press, not the first automatic card"
    assert ft["target_met"] is True and ft["engine_start"]["context_s"] == 12.0
    # a card the timing log has no emit_at for comes from the tips file, as the app counts it
    tips = [{"kind": "tip", "uid": "a1-1", "partial": True, "at": "10:00:08"},
            {"kind": "answer", "uid": "sos-1", "at": "10:00:09"},
            {"kind": "notice", "uid": "n1", "at": "10:00:10"},
            {"kind": "card", "uid": "ask-1", "at": "10:00:15"}]
    assert latency_audit.first_tip(rows, tips)["speech_to_first_card_s"] == 15.0
    assert latency_audit.first_tip([])["first_speech_at"] is None


# PB-174, the first card: the engine reads no line before the call context is built, and a line older than
# stale_after_s (20 s) starts no automatic tip (historical_line). `lt search` (up to 25 s) and `lt digest` (up to 10 s)
# ran one after the other, so a question asked in the first seconds of the call was read too late and dropped; the
# first card waited for the next trigger. Scaled down here: each stand-in lt run takes E2E_LT_S, the stale window is
# E2E_STALE_S. One after the other (2 x 3 s) the question is read about 6 s after it was said: dropped. At the same
# time (3 s) it is read in time and the card follows. The slack goes to the new code's side (a loaded test machine).
E2E_LT_S = 3.0
E2E_STALE_S = 5.5
E2E_LT = """import json, sys, time
time.sleep(%s)
if sys.argv[1] == "digest":
    print("Emily asked when payment retries ship on the last call.")
else:
    print(json.dumps({"hits": [{"rel": "notes/retries.md", "preview": "Payment retries ship in 2.4."}]}))
""" % E2E_LT_S


def e2e_responder(model, user):
    if "direct_question" in user or "your_turn" in user:      # no number: the number check has no fact book here
        return json.dumps({"gist": "🎯 Payment retries timing", "level": "red", "topic": "payment retries",
                           "phrase": "Let me confirm the release date with the team and send it to you today."})
    return responder(model, user)


def test_first_question_gets_its_card_while_the_context_is_built(tmp_path, monkeypatch):
    import livetips_m0.replay as replay_mod

    class ScaledEngine(replay_mod.Engine):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.stale_s = E2E_STALE_S

    monkeypatch.setattr(replay_mod, "Engine", ScaledEngine)
    lt = tmp_path / "fake_lt.py"
    lt.write_text(E2E_LT, encoding="utf-8")
    proj = tmp_path / "proj"
    (proj / "_notion").mkdir(parents=True)
    (proj / "_notion" / "current-state.md").write_text("Payment retries are planned for release 2.4.", encoding="utf-8")
    md = tmp_path / "live-call.md"

    def recorder():
        time.sleep(0.2)                     # the model load
        tmp = tmp_path / "live-call.md.part"
        tmp.write_text("# Live transcript: live-call\n\n", encoding="utf-8")
        tmp.replace(md)
        now = dt.datetime.now()
        start = now - dt.timedelta(seconds=1)
        (tmp_path / "live-call.md.timing.jsonl").write_text(json.dumps(
            {"t": start.strftime("%H:%M:%S"), "ch": "them", "seg_end": now.strftime("%H:%M:%S.%f")[:-3],
             "written": now.strftime("%H:%M:%S.%f")[:-3]}) + "\n", encoding="utf-8")
        with md.open("a", encoding="utf-8") as f:
            f.write("[{}] Other (en): Mike, when do payment retries ship?\n".format(start.strftime("%H:%M:%S")))

    th = threading.Thread(target=recorder)
    th.start()
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), project_root=str(proj),
               name_aliases=["Mike"], call_context="When payment retries ship", lt_cmd=[sys.executable, str(lt)])
    run(cfg, md, tmp_path / "out", idle_min=0.03, provider=FakeProvider(e2e_responder, 0.01, 0.02), max_s=2 * E2E_LT_S + 3,
        from_start=True)
    th.join()
    out = tmp_path / "out"
    rows = [json.loads(x) for x in (out / "live-call.app.timing.jsonl").read_text(encoding="utf-8").splitlines()]
    ready = next(r for r in rows if r.get("outcome") == "engine_ready")
    ctx = (out / "live-call.app.context.md").read_text(encoding="utf-8")
    # the same context as before: the PM's note, the project state, the search hits, the digest, in that order
    assert ctx.index("When payment retries ship") < ctx.index("Payment retries are planned") \
        < ctx.index("notes/retries.md") < ctx.index("Emily asked when payment retries ship")
    assert ready["context_s"] < 2 * E2E_LT_S - 0.3, "lt search and lt digest ran one after the other"
    assert ready["context_search"] is True and ready["context_digest"] is True, "engine_ready says what came back"
    assert not [r for r in rows if r.get("outcome") == "historical_line"], "the first question aged past stale_after_s"
    card = next((r for r in rows if r.get("outcome") == "emitted"), None)
    assert card and card["line_id"] == 0, "the first question got no card"
    ft = latency_audit.first_tip(rows)
    # the card follows the engine's start at once (a loaded test machine moves both)
    assert ft["speech_to_first_card_s"] <= ft["speech_to_engine_ready_s"] + 1.0


def test_bench_main_mode_reproduces_the_dropped_first_question(tmp_path):
    """The committed bench (tests/bench_first_tip_pb174.py) emulates main in the same code; scaled down, its main mode
    must still drop the first question as stale, or its before numbers mean nothing."""
    from bench_first_tip_pb174 import report, run_call
    r = run_call(tmp_path, "main", load_s=0.2, search_s=E2E_LT_S, digest_s=E2E_LT_S, stale_s=4.0,
                 model_s=(0.01, 0.02), max_s=1.5)   # stale_after_s counts from the end of speech: about 5.5 s here
    report("smoke", [r])
    assert r["historical"] >= 1 and r["first_card_line"] is None
    assert r["context_s"] >= 2 * E2E_LT_S - 0.3, "main ran lt search and lt digest one after the other"
