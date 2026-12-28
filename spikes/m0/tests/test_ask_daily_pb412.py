"""PB-412 (docs/specs/PB-162-ai-routes-v1.md T20, 8.2, 6.2): the daily number of asks of a token on the ask record.
The day is the record's rolling window (ask_dedup_window_s, 24 h); counted from the `started` lines on disk, per token."""
import json

from livetips_m0 import apps_rules
from livetips_m0.ask_record import AskRecord

WINDOW_S = 86400


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def req(crid, token="tok_01", text="Ask Emily about the pilot."):
    return {"token_id": token, "executor_id": "ex_01", "client_request_id": crid, "job": "ask",
            "messages": [{"role": "user", "content": text}], "max_output_tokens": 800,
            "fallback": {"mode": "free_only"}, "routes": None}


def answered(ask_id, on_call):
    on_call("local", "complete")
    return {"ask_id": ask_id, "status": "answered", "answer": {"text": "ok", "finish": "stop"},
            "route": {"used": "local", "model": "m", "chosen": "local"}, "attempts": [],
            "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": None, "billed": False}}


def record(tmp_path, clock):
    return AskRecord(str(tmp_path), apps_rules.load(), clock=clock, timer=lambda d, f: None)


def test_the_ask_over_the_daily_number_is_rate_limited_with_the_time_the_oldest_leaves_the_day(tmp_path):
    clock = Clock()
    rec = record(tmp_path, clock)
    calls = []

    def go(ask_id, on_call):
        calls.append(ask_id)
        return answered(ask_id, on_call)
    assert rec.ask(req("a"), go, daily_limit=2)["status"] == "answered"
    clock.t += 3600
    assert rec.ask(req("b"), go, daily_limit=2)["status"] == "answered"
    clock.t += 3600
    out = rec.ask(req("c"), go, daily_limit=2)
    assert out == {"type": "rate_limited", "title": "Rate limited", "status": 429, "scope": "day",
                   "retry_after": WINDOW_S - 7200}
    assert len(calls) == 2


def test_a_lowered_number_waits_until_enough_asks_leave_the_day(tmp_path):
    """Three asks counted and the number lowered to 1: the next place opens only when all three have left the window,
    so retry_after follows the newest ask, not the oldest."""
    clock = Clock()
    rec = record(tmp_path, clock)
    for crid in ("a", "b", "c"):
        assert rec.ask(req(crid), answered)["status"] == "answered"
        clock.t += 3600
    out = rec.ask(req("d"), answered, daily_limit=1)
    assert out["type"] == "rate_limited"
    # the asks are 3 h, 2 h and 1 h old: a place opens when the 1 h one leaves the day (the old code said the 3 h one)
    assert out["retry_after"] == WINDOW_S - 3600


def test_the_day_rolls_over_and_other_tokens_have_their_own_count(tmp_path):
    clock = Clock()
    rec = record(tmp_path, clock)
    assert rec.ask(req("a"), answered, daily_limit=1)["status"] == "answered"
    assert rec.ask(req("a", token="tok_02"), answered, daily_limit=1)["status"] == "answered"
    assert rec.ask(req("b"), answered, daily_limit=1)["type"] == "rate_limited"
    clock.t += WINDOW_S + 1
    assert rec.ask(req("b"), answered, daily_limit=1)["status"] == "answered"     # the refusal burned no id


def test_a_refusal_writes_no_line_and_a_missing_limit_is_the_old_behaviour(tmp_path):
    clock = Clock()
    rec = record(tmp_path, clock)
    for crid in ("a", "b", "c"):
        assert rec.ask(req(crid), answered)["status"] == "answered"
    assert rec.ask(req("d"), answered, daily_limit=3)["type"] == "rate_limited"
    lines = [json.loads(x) for x in (tmp_path / "ai-asks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(x["crid"] for x in lines if x["event"] == "started") == ["a", "b", "c"]
