"""PB-162 T11 (docs/specs/PB-162-ai-routes-v1.md 5.6, 8.4, 13 AC2 retry row): the ask record state/ai-asks.jsonl and
the answer hold. Every retry is a fresh request (new issued_at, reply_key and proof) with the same client_request_id
and ask fields; the provider call count stays 1 and the ledger has one row in every row of the 5.6 table. Counted on
the calls themselves (fake legs that count `complete`). The crash is a real killed subprocess."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from livetips_m0 import apps_ask as A
from livetips_m0 import apps_rules
from livetips_m0 import routing as R
from livetips_m0.ask_gate import AskGate
from livetips_m0.ask_record import AskRecord, Pending, ask_hash
from livetips_m0.ask_spend import SpendBook
from livetips_m0.providers import Completion, Provider

MODEL = "claude-sonnet-5-5"
CANARY_Q = "canary-question-7f3a What should I ask Emily Clark?"
CANARY_A = "canary-answer-91bd Ask Mike about the pilot."
PKG_ROOT = str(Path(__file__).resolve().parents[1])
HOLD_S = 600
WINDOW_S = 86400


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Leg(Provider):
    def __init__(self, text=CANARY_A, hold=None, seen=None):
        self.text, self.hold, self.calls, self.seen = text, hold, 0, seen
        self.started = threading.Event()

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        if self.seen is not None:
            self.seen()
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        return Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic(), text=self.text,
                          input_tokens=40, output_tokens=12)


def rules():
    return apps_rules.load()


def request(crid="b3a0c1d2", content=CANARY_Q, n=1, **over):
    d = {"token_id": "tok_01", "executor_id": "ex_01", "client_request_id": crid,
         "issued_at": "2026-12-03T10:15:0{}Z".format(n), "reply_key": "rk{}".format(n), "job": "ask",
         "messages": [{"role": "user", "content": content}], "max_output_tokens": 800,
         "fallback": {"mode": "free_only"}, "routes": None, "proof": "p{}".format(n)}
    d.update(over)
    return A.parse_request(d)


def record(tmp_path, clock=None):
    """A record on a fake clock; its hold timers never fire (the hold is checked on the clock, the timers separately)."""
    return AskRecord(str(tmp_path), rules(), clock=clock or Clock(), timer=lambda delay, fn: None)


def runner(tmp_path, leg, req):
    """The callable an ask runs once its record says it is new: the T10 path on a paid `api` leg with a book."""
    def go(ask_id, on_call):
        rec = R.CallRecorder(on_call=on_call)
        b = SpendBook(str(tmp_path), caps={"claude": 0}, token_id=req["token_id"], app_ceiling=1.0)
        g = AskGate(mode=req["fallback"]["mode"], rules=rules(), plan_switches={}, platform="macos", spend=b)
        rp = R.RoutedProvider("ask", "api", {"api": leg}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                              chain=["api"], recorder=rec, gate=g)
        return A.run(req, rp, rec, model=MODEL, ask_id=ask_id, limits={"as_of": "2026-12-03T10:15:03Z", "routes": []},
                     executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)
    return go


def ask(tmp_path, rec, leg, req):
    return rec.ask(req, runner(tmp_path, leg, req))


def lines(tmp_path):
    p = tmp_path / "ai-asks.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def ledger(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def env():
    e = dict(os.environ)
    e["PYTHONPATH"] = PKG_ROOT + os.pathsep + e.get("PYTHONPATH", "")
    return e


# --- not in the record: a new ask -----------------------------------------------------------------------------------

def test_a_new_ask_runs_once_and_is_recorded(tmp_path):
    leg = Leg()
    out = ask(tmp_path, record(tmp_path), leg, request())
    assert out["status"] == "answered" and out["answer"]["text"] == CANARY_A and out["ask_id"].startswith("ask_")
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1
    ev = [x["event"] for x in lines(tmp_path)]
    assert ev == ["started", "call", "finished"]
    fin = lines(tmp_path)[-1]
    assert fin["ask_id"] == out["ask_id"] and fin["status"] == "answered" and fin["billed"] is True
    assert fin["route"] == {"used": "api", "model": MODEL, "chosen": "api"}
    assert fin["attempts"] == out["attempts"] and fin["usage"] == out["usage"]


def test_started_is_on_disk_before_the_first_call(tmp_path):
    seen = []
    leg = Leg(seen=lambda: seen.append([x["event"] for x in lines(tmp_path)]))
    ask(tmp_path, record(tmp_path), leg, request())
    assert seen == [["started", "call"]]                 # no finished line while the call runs


def test_no_text_in_the_record(tmp_path):
    """AC3 (8.4): ids, the hash, status, route, attempts, usage; never the question, the answer or the request keys."""
    ask(tmp_path, record(tmp_path), Leg(), request())
    raw = (tmp_path / "ai-asks.jsonl").read_text(encoding="utf-8")
    for s in ("canary-question", "canary-answer", "Emily", "Mike", "rk1", "p1", "2026-12-03T10:15:01Z"):
        assert s not in raw


def test_the_hash_covers_the_ask_fields_only():
    a = ask_hash(request(n=1))
    assert a == ask_hash(request(n=2))                    # new issued_at, reply_key, proof: the same ask
    assert a != ask_hash(request(content="Something else"))
    assert a != ask_hash(request(max_output_tokens=801))
    assert a != ask_hash(request(fallback={"mode": "chain"}))
    assert a != ask_hash(request(routes=["api"]))
    d = request()
    no_fb = A.parse_request({k: v for k, v in A.dump_request(d).items() if k != "fallback"})
    assert ask_hash(no_fb) == a                           # an omitted fallback is free_only


# --- finished, answer still held ------------------------------------------------------------------------------------

def test_a_retry_within_the_hold_gets_the_same_result(tmp_path):
    leg, clock = Leg(), Clock()
    rec = record(tmp_path, clock)
    first = ask(tmp_path, rec, leg, request(n=1))
    clock.t += HOLD_S - 1
    again = ask(tmp_path, rec, leg, request(n=2))
    assert again == first and again is not first
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1
    assert [x["event"] for x in lines(tmp_path)] == ["started", "call", "finished"]


def test_a_problem_result_is_held_and_replayed_too(tmp_path):
    """A 6.2 problem (here app_ceiling_reached on a book with no room) is a finished ask; its retry gets it again."""
    rec = record(tmp_path)
    leg = Leg()

    def go(ask_id, on_call):
        r = R.CallRecorder(on_call=on_call)
        b = SpendBook(str(tmp_path), caps={}, token_id="tok_01", app_ceiling=0.0)
        g = AskGate(mode="free_only", rules=rules(), plan_switches={}, platform="macos", spend=b)
        rp = R.RoutedProvider("ask", "api", {"api": leg}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                              chain=["api"], recorder=r, gate=g)
        return A.run(request(), rp, r, model=MODEL, ask_id=ask_id, limits={"as_of": "x", "routes": []},
                     executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)

    first = rec.ask(request(n=1), go)
    again = rec.ask(request(n=2), go)
    assert first["type"] == "app_ceiling_reached" and again == first and leg.calls == 0
    fin = lines(tmp_path)[-1]
    assert fin["event"] == "finished" and fin["status"] == "app_ceiling_reached" and fin["billed"] is False
    assert [x["event"] for x in lines(tmp_path)] == ["started", "finished"]      # no call line: no call made


# --- finished, answer gone ------------------------------------------------------------------------------------------

def test_after_the_hold_the_result_is_gone(tmp_path):
    leg, clock = Leg(), Clock()
    rec = record(tmp_path, clock)
    first = ask(tmp_path, rec, leg, request(n=1))
    clock.t += 11 * 60
    out = ask(tmp_path, rec, leg, request(n=2))
    assert out["type"] == "ask_result_gone" and out["status"] == 409
    assert out["ask_id"] == first["ask_id"] and out["ask_status"] == "answered"
    assert out["route"] == first["route"] and out["attempts"] == first["attempts"]
    assert out["usage"] == first["usage"] and out["billed"] is True
    assert "answer" not in out
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1


def test_after_a_restart_the_result_is_gone(tmp_path):
    leg = Leg()
    first = ask(tmp_path, record(tmp_path), leg, request(n=1))
    out = ask(tmp_path, record(tmp_path), leg, request(n=2))          # a new process: memory is empty
    assert out["type"] == "ask_result_gone" and out["status"] == 409 and out["billed"] is True
    assert out["ask_id"] == first["ask_id"]
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1


# --- started, still running ------------------------------------------------------------------------------------------

def test_a_retry_while_running_joins_the_running_ask(tmp_path):
    hold = threading.Event()
    leg = Leg(hold=hold)
    rec = record(tmp_path)
    out1 = {}
    t = threading.Thread(target=lambda: out1.update(ask(tmp_path, rec, leg, request(n=1))))
    t.start()
    assert leg.started.wait(10)
    pend = ask(tmp_path, rec, leg, request(n=2))
    assert isinstance(pend, Pending) and pend.status == 202
    started = [x for x in lines(tmp_path) if x["event"] == "started"]
    assert pend.ask_id == started[0]["ask_id"]
    assert pend.wait(0.05) is None                        # still running
    hold.set()
    t.join(10)
    got = pend.wait(10)
    assert got == out1 and got["ask_id"] == pend.ask_id
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1


# --- started with no finished: a crash ------------------------------------------------------------------------------

def test_a_crash_after_started_gives_outcome_unknown(tmp_path):
    """A real process starts the ask, makes its paid call and is killed before `finished`."""
    code = ("import sys,threading\n"
            "from livetips_m0 import apps_ask as A, apps_rules\n"
            "from livetips_m0.ask_record import AskRecord\n"
            "rec = AskRecord(sys.argv[1], apps_rules.load())\n"
            "req = A.parse_request(__import__('json').loads(sys.argv[2]))\n"
            "def go(ask_id, on_call):\n"
            "    on_call('api', 'answer')\n"
            "    print('calling', flush=True)\n"
            "    threading.Event().wait(60)\n"
            "rec.ask(req, go)\n")
    body = json.dumps(A.dump_request(request(n=1)))
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), body], stdout=subprocess.PIPE, text=True,
                         env=env(), encoding="utf-8")
    try:
        assert p.stdout.readline().strip() == "calling"
    finally:
        p.kill()
        p.wait(10)
    leg = Leg()
    out = ask(tmp_path, record(tmp_path, clock=time.time), leg, request(n=2))     # the restart: the real clock
    assert out["type"] == "ask_outcome_unknown" and out["status"] == 409
    assert out["route"] == "api" and out["billed_possible"] is True
    assert leg.calls == 0 and ledger(tmp_path) == []


def test_a_crash_before_any_call_is_unknown_and_not_billed(tmp_path):
    rec = record(tmp_path)

    def boom(ask_id, on_call):
        raise RuntimeError("killed")

    with pytest.raises(RuntimeError):
        rec.ask(request(n=1), boom)
    leg = Leg()
    out = ask(tmp_path, rec, leg, request(n=2))           # the same process: the mark was dropped
    assert out["type"] == "ask_outcome_unknown" and out["route"] is None and out["billed_possible"] is False
    assert leg.calls == 0


def test_a_raising_run_releases_its_waiters(tmp_path):
    hold = threading.Event()
    rec = record(tmp_path)
    started = threading.Event()

    def go(ask_id, on_call):
        on_call("code", "answer")
        started.set()
        assert hold.wait(10)
        raise RuntimeError("leg raised")

    errs = []

    def first():
        try:
            rec.ask(request(n=1), go)
        except RuntimeError as e:
            errs.append(e)

    t = threading.Thread(target=first)
    t.start()
    assert started.wait(10)
    pend = rec.ask(request(n=2), go)
    hold.set()
    t.join(10)
    got = pend.wait(10)
    assert errs and got["type"] == "ask_outcome_unknown" and got["route"] == "code" and got["billed_possible"] is False


# --- same id, other ask fields --------------------------------------------------------------------------------------

def test_the_same_id_with_other_fields_is_a_conflict(tmp_path):
    leg = Leg()
    rec = record(tmp_path)
    ask(tmp_path, rec, leg, request(n=1))
    out = ask(tmp_path, rec, leg, request(n=2, content="What should I ask Mike?"))
    assert out == {"type": "idempotency_conflict", "title": "Idempotency conflict", "status": 422}
    assert leg.calls == 1 and len(ledger(tmp_path)) == 1


def test_a_conflict_wins_over_a_running_ask(tmp_path):
    hold = threading.Event()
    leg = Leg(hold=hold)
    rec = record(tmp_path)
    t = threading.Thread(target=lambda: ask(tmp_path, rec, leg, request(n=1)))
    t.start()
    assert leg.started.wait(10)
    out = ask(tmp_path, rec, leg, request(n=2, max_output_tokens=10))
    hold.set()
    t.join(10)
    assert out["type"] == "idempotency_conflict" and leg.calls == 1


def test_the_key_is_token_and_client_request_id(tmp_path):
    leg = Leg()
    rec = record(tmp_path)
    ask(tmp_path, rec, leg, request(n=1))
    out = ask(tmp_path, rec, leg, request(n=2, token_id="tok_02"))      # another token, the same id: a new ask
    assert out["status"] == "answered" and leg.calls == 2
    out = ask(tmp_path, rec, leg, request(crid="c4d5", n=3))            # a new id: a new, visible ask
    assert out["status"] == "answered" and leg.calls == 3


# --- the dedup window -----------------------------------------------------------------------------------------------

def test_the_record_keeps_24_hours(tmp_path):
    leg, clock = Leg(), Clock()
    ask(tmp_path, record(tmp_path, clock), leg, request(n=1))
    clock.t += WINDOW_S - 60
    assert ask(tmp_path, record(tmp_path, clock), leg, request(n=2))["type"] == "ask_result_gone"
    clock.t += 120
    out = ask(tmp_path, record(tmp_path, clock), leg, request(n=3))
    assert out["status"] == "answered" and leg.calls == 2
    assert {x["ask_id"] for x in lines(tmp_path)} == {out["ask_id"]}  # older lines are dropped from the file


def test_a_torn_last_line_is_skipped(tmp_path):
    leg = Leg()
    first = ask(tmp_path, record(tmp_path), leg, request(n=1))
    with open(tmp_path / "ai-asks.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write('{"event": "sta')
    out = ask(tmp_path, record(tmp_path), leg, request(n=2))
    assert out["type"] == "ask_result_gone" and out["ask_id"] == first["ask_id"] and leg.calls == 1


def test_no_call_when_the_record_cannot_be_written(tmp_path, monkeypatch):
    rec = record(tmp_path)
    leg = Leg()
    monkeypatch.setattr(rec, "path", tmp_path / "no-such-dir" / "ai-asks.jsonl")
    with pytest.raises(OSError):
        ask(tmp_path, rec, leg, request())
    assert leg.calls == 0


def test_no_call_when_the_call_line_cannot_be_written(tmp_path, monkeypatch):
    """The `call` line comes before leg.complete: a failed write stops the call (on a paid route the reservation
    already taken stays and counts at its worst case, 6.4, so the cap is never passed)."""
    rec = record(tmp_path)
    leg = Leg()

    def fail(line):
        raise OSError("disk full")

    monkeypatch.setattr(rec, "_append", fail)
    with pytest.raises(OSError):
        ask(tmp_path, rec, leg, request())
    assert leg.calls == 0 and ledger(tmp_path) == []


def test_a_run_that_returns_no_result_releases_its_waiters(tmp_path):
    rec = record(tmp_path)
    with pytest.raises(TypeError):
        rec.ask(request(n=1), lambda ask_id, on_call: None)
    out = rec.ask(request(n=2), lambda ask_id, on_call: None)
    assert not isinstance(out, Pending) and out["type"] == "ask_outcome_unknown"


def test_the_next_ask_also_drops_answers_past_the_hold(tmp_path):
    """8.4: an ask drops every held answer older than ask_result_hold, not only its own."""
    leg, clock = Leg(), Clock()
    rec = record(tmp_path, clock)
    ask(tmp_path, rec, leg, request(crid="a1", n=1))
    clock.t += 11 * 60
    ask(tmp_path, rec, leg, request(crid="b2", n=2))
    assert list(rec._held) == [("tok_01", "b2")]


def test_the_answer_leaves_memory_after_the_hold_without_any_new_ask(tmp_path):
    """8.4: the answer is in executor memory for ask_result_hold only, even when nobody asks anything again. The real
    timer and the real clock, a 2 s hold, no ask() after the first one."""
    r = rules()
    r["limits"]["ask_result_hold_s"] = 2
    rec = AskRecord(str(tmp_path), r, clock=time.time)
    req = request(crid="a1", n=1)
    rec.ask(req, runner(tmp_path, Leg(), req))
    assert list(rec._held) == [("tok_01", "a1")]
    deadline = time.monotonic() + 8
    while rec._held and time.monotonic() < deadline:
        time.sleep(0.05)
    assert rec._held == {}


class Timers:
    def __init__(self):
        self.set = []

    def __call__(self, delay, fn):
        self.set.append((delay, fn))


def test_each_held_answer_gets_its_own_timer_for_the_hold(tmp_path):
    timers, clock = Timers(), Clock()
    rec = AskRecord(str(tmp_path), rules(), clock=clock, timer=timers)
    leg = Leg()
    ask(tmp_path, rec, leg, request(crid="a1", n=1))
    assert [d for d, _ in timers.set] == [HOLD_S]
    timers.set[0][1]()                      # fires by itself; the fake clock did not move
    assert rec._held == {}
    assert ask(tmp_path, rec, leg, request(crid="a1", n=2))["type"] == "ask_result_gone" and leg.calls == 1


def test_a_stale_timer_leaves_a_newer_answer_alone(tmp_path):
    timers = Timers()
    rec = AskRecord(str(tmp_path), rules(), clock=Clock(), timer=timers)
    ask(tmp_path, rec, Leg(), request(crid="a1", n=1))
    rec._held[("tok_01", "a1")] = (rec._held[("tok_01", "a1")][0], "ask_other", {"x": 1})
    timers.set[0][1]()
    assert ("tok_01", "a1") in rec._held


def test_an_answer_is_not_held_when_its_timer_cannot_be_set(tmp_path):
    def broken(delay, fn):
        raise RuntimeError("can't start new thread")
    leg = Leg()
    rec = AskRecord(str(tmp_path), rules(), clock=Clock(), timer=broken)
    out = ask(tmp_path, rec, leg, request(crid="a1", n=1))
    assert out["status"] == "answered" and rec._held == {} and rec._running == {}
    assert ask(tmp_path, rec, leg, request(crid="a1", n=2))["type"] == "ask_result_gone" and leg.calls == 1


def test_the_window_and_hold_come_from_rules(tmp_path):
    r = rules()
    r["limits"]["ask_result_hold_s"] = 5
    rec = AskRecord(str(tmp_path), r, clock=Clock())
    assert rec.hold_s == 5 and rec.window_s == WINDOW_S
    with pytest.raises((KeyError, TypeError, ValueError)):
        AskRecord(str(tmp_path), {"limits": {}}, clock=Clock())
