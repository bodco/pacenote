"""PB-162 T10 (docs/specs/PB-162-ai-routes-v1.md 6.3, 6.4, 13 AC1 and AC2): the spend book of an ask. Before a paid
call the executor locks the book, reads the ledger fresh, adds the open reservations and reserves the call's worst
case; after the call it writes the ledger row and drops the reservation. Counted on the calls themselves (fake legs
that count `complete`). Fake legs only; the other process and the killed process are real subprocesses."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from livetips_m0 import apps_ask as A
from livetips_m0 import apps_rules
from livetips_m0 import routing as R
from livetips_m0.ask_gate import AskGate
from livetips_m0.ask_spend import SpendBook, clear_reservations
from livetips_m0.cost import ProviderCaps
from livetips_m0.providers import Completion, Provider

MODEL = "claude-sonnet-5-5"
QUESTION = "What should I ask Emily Clark?"
PKG_ROOT = str(Path(__file__).resolve().parents[1])


class Leg(Provider):
    def __init__(self, text="Ask Mike about the pilot.", error=None, hold=None, tokens=(40, 12)):
        self.text, self.error, self.hold, self.tokens, self.calls = text, error, hold, tokens, 0
        self.started = threading.Event()

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        return Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic(),
                          text="" if self.error else self.text, error=self.error,
                          input_tokens=self.tokens[0], output_tokens=self.tokens[1])


def rules():
    r = apps_rules.load()
    r["apps_plan_accounts"]["code"]["release"] = True
    r["apps_plan_accounts"]["codex"]["release"] = True
    return r


def book(tmp_path, cap=0.0, ceiling=10.0, token="tok_01"):
    return SpendBook(str(tmp_path), caps={"claude": cap}, token_id=token, app_ceiling=ceiling)


def asker(tmp_path, legs, spend, chain=("api",), preferred="api", mode="free_only"):
    rec = R.CallRecorder()
    g = AskGate(mode=mode, rules=rules(), plan_switches={}, platform="macos", spend=spend)
    rp = R.RoutedProvider("ask", preferred, legs, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                          chain=list(chain), recorder=rec, gate=g)
    return rp, rec


def ask(rp, rec, model=MODEL):
    return A.run(A.parse_request({
        "token_id": "tok_01", "executor_id": "ex_01", "client_request_id": "b3a0c1d2", "issued_at": "2026-12-03T10:15:00Z",
        "reply_key": "rk", "job": "ask", "messages": [{"role": "user", "content": QUESTION}],
        "max_output_tokens": 800, "fallback": {"mode": "free_only"}, "routes": None, "proof": "p"}),
        rp, rec, model=model, ask_id="ask_01", limits={"as_of": "2026-12-03T10:15:03Z", "routes": []},
        executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)


def worst(tmp_path):
    return book(tmp_path).worst("api", MODEL, [], QUESTION, 800)


def ledger(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def reservations(tmp_path):
    p = tmp_path / "ai-reservations.json"
    return json.loads(p.read_text(encoding="utf-8"))["reservations"] if p.exists() else []


def rows(rec):
    return [(a["route"], a["kind"], a["result"], a["reason"]) for a in rec.attempts]


def env():
    e = dict(os.environ)
    e["PYTHONPATH"] = PKG_ROOT + os.pathsep + e.get("PYTHONPATH", "")
    return e


# --- two asks, one fits ---------------------------------------------------------------------------------------------

def test_two_asks_against_a_cap_with_room_for_one(tmp_path):
    """AC2: ask 1 holds its reservation while its call runs; ask 2 sees it and makes no call."""
    cap = 1.5 * worst(tmp_path)
    gate1 = threading.Event()
    leg1, leg2 = Leg(hold=gate1), Leg()
    rp1, rec1 = asker(tmp_path, {"api": leg1}, book(tmp_path, cap=cap))
    rp2, rec2 = asker(tmp_path, {"api": leg2}, book(tmp_path, cap=cap))
    out1 = {}
    t = threading.Thread(target=lambda: out1.update(ask(rp1, rec1)))
    t.start()
    assert leg1.started.wait(10)
    assert len(reservations(tmp_path)) == 1
    out2 = ask(rp2, rec2)
    gate1.set()
    t.join(10)
    assert (leg1.calls, leg2.calls) == (1, 0)
    assert out1["status"] == "answered" and out1["usage"]["billed"] is True
    assert out2["type"] == "monthly_cap_reached" and out2["status"] == 429
    assert out2["cap"]["monthly_usd"] == cap and out2["cap"]["scope"] == "executor"
    assert rows(rec2) == [("api", "answer", "refused", "monthly_cap_reached")]
    assert "api" not in rp2.state.read()                 # a refusal never marks the route
    assert reservations(tmp_path) == []
    assert [(r["job"], r["route"], r["token"]) for r in ledger(tmp_path)] == [("ask", "api", "tok_01")]


def test_two_asks_at_once_one_paid_call(tmp_path):
    """Both start together; the winner's call is held until the loser has finished, so exactly one paid call."""
    cap = 1.5 * worst(tmp_path)
    hold = threading.Event()
    legs = [Leg(hold=hold), Leg(hold=hold)]
    start = threading.Barrier(2)
    outs = [None, None]

    def go(i):
        rp, rec = asker(tmp_path, {"api": legs[i]}, book(tmp_path, cap=cap))
        start.wait(10)
        outs[i] = ask(rp, rec)

    ts = [threading.Thread(target=go, args=(i,)) for i in (0, 1)]
    for t in ts:
        t.start()
    end = time.monotonic() + 10
    while not any(leg.started.is_set() for leg in legs) and time.monotonic() < end:
        time.sleep(0.01)
    winner = 0 if legs[0].started.is_set() else 1
    ts[1 - winner].join(10)
    hold.set()
    for t in ts:
        t.join(10)
    assert (legs[winner].calls, legs[1 - winner].calls) == (1, 0)
    assert outs[winner]["status"] == "answered" and outs[1 - winner]["type"] == "monthly_cap_reached"
    assert len(ledger(tmp_path)) == 1 and reservations(tmp_path) == []


def test_two_asks_against_the_app_ceiling(tmp_path):
    ceiling = 1.5 * worst(tmp_path)
    gate1 = threading.Event()
    leg1, leg2 = Leg(hold=gate1), Leg()
    rp1, rec1 = asker(tmp_path, {"api": leg1}, book(tmp_path, ceiling=ceiling))
    rp2, rec2 = asker(tmp_path, {"api": leg2}, book(tmp_path, ceiling=ceiling))
    t = threading.Thread(target=lambda: ask(rp1, rec1))
    t.start()
    assert leg1.started.wait(10)
    out2 = ask(rp2, rec2)
    gate1.set()
    t.join(10)
    assert (leg1.calls, leg2.calls) == (1, 0)
    assert out2["type"] == "app_ceiling_reached" and out2["status"] == 429
    assert out2["app_ceiling"]["monthly_usd"] == ceiling and out2["app_ceiling"]["reserved_usd"] > 0
    assert rows(rec2) == [("api", "answer", "refused", "app_ceiling_reached")]


def test_the_ceiling_is_per_token(tmp_path):
    """Another token's spend counts for the provider cap, never for this token's ceiling."""
    ceiling = 1.5 * worst(tmp_path)
    (tmp_path / "spend-ledger.jsonl").write_text(json.dumps(
        {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": "ask", "route": "api", "model": MODEL, "input": 1,
         "output": 1, "usd": 5.0, "error": False, "token": "tok_02"}) + "\n", encoding="utf-8")
    leg = Leg()
    rp, rec = asker(tmp_path, {"api": leg}, book(tmp_path, ceiling=ceiling))
    assert ask(rp, rec)["status"] == "answered" and leg.calls == 1


# --- app_ceiling 0 (AC1) --------------------------------------------------------------------------------------------

def test_app_ceiling_zero_means_no_paid_use(tmp_path):
    api, local = Leg(), Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=0.0))
    out = ask(rp, rec)
    assert api.calls == 0 and out["type"] == "app_ceiling_reached" and out["status"] == 429
    assert rows(rec) == [("api", "answer", "refused", "app_ceiling_reached")]
    assert ledger(tmp_path) == [] and reservations(tmp_path) == []
    rp, rec = asker(tmp_path, {"api": api, "local": local}, book(tmp_path, ceiling=0.0), chain=("api", "local"))
    out = ask(rp, rec)
    assert api.calls == 0 and out["route"]["used"] == "local"


def test_no_spend_book_means_no_paid_use(tmp_path):
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, None)
    out = ask(rp, rec)
    assert api.calls == 0 and out["type"] == "app_ceiling_reached"


def test_answers_within_the_ceiling(tmp_path):
    """AC1: only a key route chosen, ticked for the token with a ceiling above 0: an answer under free_only."""
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=1.0))
    out = ask(rp, rec)
    assert out["status"] == "answered" and api.calls == 1
    rows_ = ledger(tmp_path)
    assert len(rows_) == 1 and rows_[0]["job"] == "ask" and rows_[0]["input"] == 40 and rows_[0]["usd"] > 0


def test_a_model_without_a_price_is_refused(tmp_path):
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=1.0))
    out = ask(rp, rec, model="mystery-model-1")
    assert api.calls == 0 and out["status"] == 429 and reservations(tmp_path) == []


# --- fresh reads ----------------------------------------------------------------------------------------------------

def test_a_row_written_by_another_process_is_seen(tmp_path):
    """No 30 s stale read: the ProviderCaps snapshot is warm, another process passes the cap, the next ask sees it."""
    cap = 1.0
    caps = ProviderCaps({"claude": cap}, tmp_path / "spend-ledger.jsonl")
    leg = Leg()
    rec = R.CallRecorder()
    rp = R.RoutedProvider("ask", "api", {"api": leg}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                          chain=["api"], recorder=rec, caps=caps,
                          gate=AskGate(mode="free_only", rules=rules(), plan_switches={}, platform="macos",
                                       spend=book(tmp_path, cap=cap)))
    assert ask(rp, rec)["status"] == "answered" and leg.calls == 1
    caps.month_spent()                                   # the snapshot now says: room left
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": "prep", "route": "api", "model": MODEL,
           "input": 1, "output": 1, "usd": cap, "error": False}
    code = "import json,sys\nopen(sys.argv[1],'a',encoding='utf-8').write(json.dumps(json.loads(sys.argv[2]))+'\\n')"
    subprocess.run([sys.executable, "-c", code, str(tmp_path / "spend-ledger.jsonl"), json.dumps(row)], check=True)
    rec.attempts.clear()
    out = ask(rp, rec)
    assert leg.calls == 1 and out["type"] == "monthly_cap_reached"


def test_a_reservation_from_a_killed_process_still_counts(tmp_path):
    cap = 1.5 * worst(tmp_path)
    code = ("import sys,time\nfrom livetips_m0.ask_spend import SpendBook\n"
            "b = SpendBook(sys.argv[1], caps={'claude': float(sys.argv[2])}, token_id='tok_01', app_ceiling=10.0)\n"
            "hold, why = b.reserve('api', 'answer', sys.argv[3], [], sys.argv[4], 800)\n"
            "assert hold and why is None\nprint('reserved', flush=True)\ntime.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), repr(cap), MODEL, QUESTION],
                         stdout=subprocess.PIPE, text=True, env=env(), encoding="utf-8")
    try:
        assert p.stdout.readline().strip() == "reserved"
    finally:
        p.kill()
        p.wait(10)
    assert len(reservations(tmp_path)) == 1
    leg = Leg()
    rp, rec = asker(tmp_path, {"api": leg}, book(tmp_path, cap=cap))
    out = ask(rp, rec)
    assert leg.calls == 0 and out["type"] == "monthly_cap_reached"
    clear_reservations(str(tmp_path))                     # Settings > Usage: the person clears it
    rec.attempts.clear()
    assert ask(rp, rec)["status"] == "answered" and leg.calls == 1


def test_a_reservation_of_an_earlier_month_does_not_count(tmp_path):
    cap = 1.5 * worst(tmp_path)
    (tmp_path / "ai-reservations.json").write_text(json.dumps({"reservations": [
        {"id": "r1", "route": "api", "provider": "claude", "token": "tok_01", "usd": 99.0, "month": "2000-01"}]}),
        encoding="utf-8")
    leg = Leg()
    rp, rec = asker(tmp_path, {"api": leg}, book(tmp_path, cap=cap))
    assert ask(rp, rec)["status"] == "answered" and leg.calls == 1


# --- ledger rows ----------------------------------------------------------------------------------------------------

def test_a_paid_probe_gets_a_ledger_row(tmp_path):
    """6.4: a probe of an ask on a paid route is reserved and gets a ledger row (today probe() writes none)."""
    st = R.RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down("api", "credit")
    d = st.read()
    d["api"]["checked"] = time.time() - 2 * R.PROBE_EVERY_S
    st.path.write_text(json.dumps(d), encoding="utf-8")
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=1.0))
    out = ask(rp, rec)
    assert out["status"] == "answered" and api.calls == 2
    assert rows(rec) == [("api", "probe", "answered", None), ("api", "answer", "answered", None)]
    assert [(r["job"], r["token"]) for r in ledger(tmp_path)] == [("ask", "tok_01"), ("ask", "tok_01")]
    assert reservations(tmp_path) == []


def test_one_row_per_call_and_job_ask_whatever_the_stage(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_AI_STAGE", "live")
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=1.0))
    ask(rp, rec)
    assert [r["job"] for r in ledger(tmp_path)] == ["ask"]


def test_a_failed_ledger_write_keeps_the_reservation(tmp_path, monkeypatch):
    b = book(tmp_path, ceiling=1.0)
    hold, why = b.reserve("api", "answer", MODEL, [], QUESTION, 800)
    assert why is None
    monkeypatch.setattr(b, "ledger_path", tmp_path / "no-such-dir" / "spend-ledger.jsonl")
    c = Completion(model=MODEL, t_start=0.0, t_done=0.0, text="ok", input_tokens=1, output_tokens=1)
    b.settle(hold, "api", c)
    assert len(reservations(tmp_path)) == 1


def test_the_cap_filled_mid_walk_is_a_refusal_not_an_error(tmp_path):
    """The probe answers, then an app job's row fills the cap before the answer call: 429, no exception."""
    cap = 1.0
    st = R.RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down("api", "credit")
    d = st.read()
    d["api"]["checked"] = time.time() - 2 * R.PROBE_EVERY_S
    st.path.write_text(json.dumps(d), encoding="utf-8")

    class Filler(Leg):
        def complete(self, **kw):
            c = super().complete(**kw)
            with open(tmp_path / "spend-ledger.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": "prep", "route": "api",
                                    "model": MODEL, "input": 1, "output": 1, "usd": cap, "error": False}) + "\n")
            return c

    api = Filler()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, cap=cap))
    out = ask(rp, rec)
    assert api.calls == 1 and out["type"] == "monthly_cap_reached" and out["status"] == 429
    assert rows(rec) == [("api", "probe", "answered", None), ("api", "answer", "refused", "monthly_cap_reached")]


def test_an_unreadable_book_refuses_and_is_not_overwritten(tmp_path):
    (tmp_path / "ai-reservations.json").write_text("{not json", encoding="utf-8")
    api = Leg()
    rp, rec = asker(tmp_path, {"api": api}, book(tmp_path, ceiling=1.0))
    out = ask(rp, rec)
    assert api.calls == 0 and out["status"] == 429
    assert (tmp_path / "ai-reservations.json").read_text(encoding="utf-8") == "{not json"


def test_the_book_sums_this_asks_cost(tmp_path):
    b = book(tmp_path, ceiling=1.0)
    rp, rec = asker(tmp_path, {"api": Leg()}, b)
    ask(rp, rec)
    assert b.cost_usd == ledger(tmp_path)[0]["usd"] and b.cost_usd > 0


def test_app_jobs_are_unchanged(tmp_path):
    """The app's own jobs keep today's behavior: no gate, no book, their own ledger row."""
    api = Leg()
    rp = R.RoutedProvider("prep", "api", {"api": api}, state=R.RouteState(str(tmp_path / "ai-routes.json")),
                          chain=["api"])
    c = rp.complete(model=MODEL, system=[], user="u", max_tokens=5, cache_ttl=None)
    assert c.route == "api" and api.calls == 1
    assert [(r["job"], "token" in r) for r in ledger(tmp_path)] == [("prep", False)]
    assert reservations(tmp_path) == []


def test_the_usage_button_clears_holds_through_the_module_entry(tmp_path):
    """PB-162 T16: Settings > Usage runs `python -m livetips_m0.ask_spend clear <state folder>`."""
    held = {"reservations": [{"id": "r1", "route": "api", "provider": "claude", "token": "tok_01", "usd": 9.0,
                              "month": time.strftime("%Y-%m")}]}
    (tmp_path / "ai-reservations.json").write_text(json.dumps(held), encoding="utf-8")
    cmd = [sys.executable, "-m", "livetips_m0.ask_spend"]
    r = subprocess.run(cmd + ["clear", str(tmp_path)], cwd=PKG_ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and json.loads(r.stdout) == {"ok": True}
    assert reservations(tmp_path) == []
    bad = subprocess.run(cmd + ["clear"], cwd=PKG_ROOT, capture_output=True, text=True, timeout=60)
    assert bad.returncode == 2 and bad.stdout == ""
    (tmp_path / "afile").write_text("x", encoding="utf-8")          # a state folder that is a file: nothing to clear in
    gone = subprocess.run(cmd + ["clear", str(tmp_path / "afile")], cwd=PKG_ROOT, capture_output=True, text=True, timeout=60)
    assert gone.returncode == 1 and json.loads(gone.stdout) == {"ok": False}
