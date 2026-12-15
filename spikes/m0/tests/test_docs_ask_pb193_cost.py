"""PB-193 T7: cost logging of Help > Ask about Pacenote (spec 9.2) and the total deadline (spec 9.3).

Every model call (both steps and any retry) is billed once into the ledger; the per-question total goes to the local
`<support>/help/ask-cost.jsonl` (no question text, bounded) and to the CLI output as `cost_usd` and `model`. A real way
is a plain stub (not a FakeProvider, which is never billed)."""
import json
from types import SimpleNamespace

import pytest

from livetips_m0 import docs_ask
from livetips_m0.providers import FakeProvider
from test_docs_ask_pb193 import ANSWER, EN_ANSWER, UK_ANSWER, SMALL_GUIDE, _write, pick, v2   # noqa: F401

STEP1 = (3000, 200)         # input and output tokens of a step 1 call
STEP2 = (5000, 800)
RETRY2 = (5200, 700)        # the language retry of step 2 (a longer system text)


def usd(*calls, model="claude-sonnet-5-5"):
    """Sonnet 5.5 prices (2.0 in, 10.0 out per million, cost.py) for the (input, output) token pairs."""
    return sum(i * 2.0 + o * 10.0 for i, o in calls) / 1e6


class Priced:
    """A real-looking provider (not a FakeProvider): the answer by step and the tokens a billed call carries."""

    def __init__(self, step1, step2, model="claude-sonnet-5-5", error_on=None, on_call=None):
        self.step1, self.step2, self.model, self.error_on = list(step1), list(step2), model, error_on
        self.on_call, self.calls = on_call, []

    def complete(self, **kw):
        user, system = kw["user"], kw["system"][0]["text"]
        one = "<map_data>" in user
        retry2 = not one and "Write every block in" in system
        seq = self.step1 if one else self.step2
        out = seq.pop(0) if len(seq) > 1 else seq[0]
        i, o = STEP1 if one else (RETRY2 if retry2 else STEP2)
        self.calls.append("1" if one else ("2r" if retry2 else "2"))
        if self.on_call:
            self.on_call(len(self.calls))
        err = "no credit" if self.error_on == len(self.calls) else None
        return SimpleNamespace(text=out if isinstance(out, str) else json.dumps(out, ensure_ascii=False), error=err,
                               model=self.model, input_tokens=i, output_tokens=o, cache_write_5m=0, cache_write_1h=0,
                               cache_read=0)


@pytest.fixture
def repo(tmp_path):
    return _write(tmp_path, SMALL_GUIDE)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    p = tmp_path / "ledger" / "spend.json"
    monkeypatch.setenv("LT_LEDGER", str(p))
    return p


def spent(p):
    return sum(json.loads(p.read_text(encoding="utf-8"))[k] for k in json.loads(p.read_text(encoding="utf-8"))) if p.exists() else 0.0


def run(repo, prov, q="why is my transcript behind, the delay?", lang="en", model="claude-sonnet-5-5"):
    dbg = {}
    r = docs_ask.ask(q, lang, repo_root=repo, provider=prov, model=model, support_dir=repo / "support", debug=dbg)
    return r, dbg


def cost_rows(repo):
    f = repo / "support" / "help" / "ask-cost.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


# ---------------------------------------------------------------- every call is billed once

def test_two_calls_are_billed_once_each_and_cost_usd_is_the_ledger_delta(repo, ledger):
    prov = Priced([pick()], [ANSWER])
    r, dbg = run(repo, prov)
    assert prov.calls == ["1", "2"]
    want = usd(STEP1, STEP2)
    assert spent(ledger) == pytest.approx(want, abs=1e-6)
    assert dbg["cost"]["usd"] == pytest.approx(want, abs=1e-6) and dbg["cost"]["steps"] == 2
    assert dbg["cost"]["input_tokens"] == 8000 and dbg["cost"]["output_tokens"] == 1000


def test_the_step_one_retry_is_billed_too(repo, ledger):
    prov = Priced(["not json", pick()], [ANSWER])
    r, dbg = run(repo, prov)
    assert prov.calls == ["1", "1", "2"]
    assert spent(ledger) == pytest.approx(usd(STEP1, STEP1, STEP2), abs=1e-6)
    assert dbg["cost"]["steps"] == 3 and dbg["cost"]["usd"] == pytest.approx(spent(ledger), abs=1e-6)


def test_the_language_retry_is_billed_too(repo, ledger):
    prov = Priced([pick()], [EN_ANSWER, UK_ANSWER])
    r, dbg = run(repo, prov, q="Чому текст відстає?", lang="uk")
    assert prov.calls == ["1", "2", "2r"]
    assert spent(ledger) == pytest.approx(usd(STEP1, STEP2, RETRY2), abs=1e-6)
    assert dbg["cost"]["steps"] == 3


def test_a_call_that_errors_but_carries_tokens_is_still_billed_and_counted(repo, ledger):
    prov = Priced([pick()], [ANSWER], error_on=2)
    r, dbg = run(repo, prov)
    assert r["source"] == "card" and r["gap"] is False                      # step 2 failed: the card, no gap
    assert spent(ledger) == pytest.approx(usd(STEP1, STEP2), abs=1e-6)
    assert dbg["cost"]["steps"] == 2


def test_the_off_topic_end_after_one_call_costs_one_call(repo, ledger):
    off = {"type": "offtopic", "language": "en", "question_standalone": "", "sections": [], "cards": [],
           "offtopic_reply": "This field is about Pacenote only."}
    r, dbg = run(repo, Priced([off], [ANSWER]), q="write me a poem")
    assert r["verdict"] == "offtopic" and dbg["cost"]["steps"] == 1
    assert spent(ledger) == pytest.approx(usd(STEP1), abs=1e-6)


def test_a_fake_provider_is_never_billed_and_its_cost_is_unpriced(repo, ledger):
    prov = FakeProvider(lambda m, u: json.dumps(pick() if "<map_data>" in u else ANSWER))
    r, dbg = run(repo, prov)
    assert not ledger.exists() and dbg["cost"]["steps"] == 2 and dbg["cost"]["usd"] is None
    assert cost_rows(repo)[0]["usd"] is None


def test_a_plan_paid_route_has_tokens_but_no_price(repo, ledger):
    prov = Priced([pick()], [ANSWER], model="claude-code/sonnet")
    r, dbg = run(repo, prov, model="claude-code/sonnet")
    assert dbg["cost"]["usd"] is None and dbg["cost"]["steps"] == 2 and dbg["cost"]["input_tokens"] == 8000
    assert not ledger.exists()


def test_no_provider_means_no_cost_and_no_cost_line(repo, ledger):
    r, dbg = run(repo, None)
    assert dbg["cost"]["steps"] == 0 and cost_rows(repo) == []


# ---------------------------------------------------------------- the local cost file

def test_the_cost_line_has_the_spec_fields_and_no_question_text(repo, ledger):
    q = "why is my transcript behind for Mike's zebra export?"
    prov = Priced([pick(type="troubleshooting")], [v2(type="troubleshooting")])
    r, dbg = run(repo, prov, q=q)
    rows = cost_rows(repo)
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == {"t", "qhash", "model", "steps", "input_tokens", "output_tokens", "usd", "verdict", "type"}
    assert row["qhash"] == r["qhash"] and row["model"] == "claude-sonnet-5-5" and row["steps"] == 2
    assert row["input_tokens"] == 8000 and row["output_tokens"] == 1000 and row["verdict"] == "full"
    assert row["usd"] == pytest.approx(usd(STEP1, STEP2), abs=1e-6)
    raw = (repo / "support" / "help" / "ask-cost.jsonl").read_text(encoding="utf-8").lower()
    assert "zebra" not in raw and "transcript" not in raw and "mike" not in raw


def test_the_cost_file_stays_bounded(repo, ledger, monkeypatch):
    monkeypatch.setattr(docs_ask, "COST_MAX_BYTES", 10)          # every append trims
    monkeypatch.setattr(docs_ask, "COST_KEEP", 4)
    hashes = []
    for i in range(30):
        r, _ = run(repo, Priced([pick()], [ANSWER]), q="why is my transcript behind, the delay? {}".format(i))
        hashes.append(r["qhash"])
    rows = cost_rows(repo)
    assert [x["qhash"] for x in rows] == hashes[-4:] and all(x["steps"] == 2 for x in rows)


def test_an_unwritable_support_folder_does_not_break_the_answer(repo, tmp_path, ledger):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    r = docs_ask.ask("why is my transcript behind?", "en", repo_root=repo, provider=Priced([pick()], [ANSWER]),
                     model="claude-sonnet-5-5", support_dir=blocker / "sub")
    assert r["source"] == "ai"


def test_the_ask_output_keeps_its_contract_and_the_cli_adds_cost_and_model(repo, ledger, monkeypatch, capsys):
    r, _ = run(repo, Priced([pick()], [ANSWER]))
    assert "cost_usd" not in r and "model" not in r
    monkeypatch.setenv("LT_SUPPORT_DIR", str(repo / "support"))
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    prov = Priced([pick()], [ANSWER])
    import livetips_m0.routing as routing
    monkeypatch.setattr(routing, "provider_from_env", lambda **kw: prov)
    assert docs_ask.main(["--question", "why is my transcript behind", "--lang", "en", "--repo-root", str(repo),
                          "--model", "claude-sonnet-5-5"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["model"] == "claude-sonnet-5-5"
    assert out["cost_usd"] == pytest.approx(usd(STEP1, STEP2), abs=1e-6)


def test_the_cli_reports_zero_cost_when_nothing_was_billed(repo, ledger, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(repo / "support"))
    import livetips_m0.routing as routing
    monkeypatch.setattr(routing, "provider_from_env", lambda **kw: (_ for _ in ()).throw(RuntimeError("no way")))
    assert docs_ask.main(["--question", "quantum banana", "--repo-root", str(repo)]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["cost_usd"] == 0.0 and "model" in out


# ---------------------------------------------------------------- the total deadline

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def jump(self, s):
        self.t += s


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(docs_ask, "_now", c)
    return c


def test_the_deadline_constants_are_the_spec_values():
    assert docs_ask.TOTAL_DEADLINE_S == 110.0 and docs_ask.MIN_CALL_S == 15.0 and docs_ask.CALL_CAP_S == 60.0


def test_under_fifteen_seconds_left_step_two_is_skipped_and_the_card_answers(repo, ledger, clock):
    prov = Priced([pick()], [ANSWER], on_call=lambda n: clock.jump(100.0))       # step 1 takes 100 s: 10 s left
    r, dbg = run(repo, prov, q="why is the transcript behind, the delay")
    assert prov.calls == ["1"]
    assert r["source"] == "card" and r["answered"] is True and r["topic"] == "lag" and r["gap"] is False
    assert dbg["cost"]["steps"] == 1 and gap_rows(repo) == []


def test_no_card_and_no_time_is_unavailable_with_reason_timeout_and_no_gap(repo, ledger, clock):
    prov = Priced([pick()], [ANSWER], on_call=lambda n: clock.jump(100.0))
    r, dbg = run(repo, prov, q="quantum banana recipe")
    assert prov.calls == ["1"]
    assert r["verdict"] == "unavailable" and r["reason"] == "timeout" and r["gap"] is False and gap_rows(repo) == []


def test_exactly_fifteen_seconds_left_still_calls(repo, ledger, clock):
    prov = Priced([pick()], [ANSWER], on_call=lambda n: clock.jump(95.0) if n == 1 else None)   # 15 s left
    r, _ = run(repo, prov)
    assert prov.calls == ["1", "2"] and r["source"] == "ai"


def test_a_step_one_retry_starts_only_when_it_fits(repo, ledger, clock):
    prov = Priced(["not json", pick()], [ANSWER], on_call=lambda n: clock.jump(100.0) if n == 1 else None)
    r, dbg = run(repo, prov)
    assert prov.calls == ["1"]                                  # no retry, and no step 2 either: 10 s left
    assert r["source"] == "card" and r["gap"] is False


def test_the_language_retry_starts_only_when_it_fits(repo, ledger, clock):
    prov = Priced([pick()], [EN_ANSWER, UK_ANSWER], on_call=lambda n: clock.jump(100.0) if n == 2 else None)
    r, dbg = run(repo, prov, q="Чому текст відстає?", lang="uk")
    assert prov.calls == ["1", "2"] and r["verdict"] == "full" and r["blocks"][0]["text"].startswith("The transcript")


def test_a_timeout_costs_what_was_spent_and_the_cost_line_says_so(repo, ledger, clock):
    prov = Priced([pick()], [ANSWER], on_call=lambda n: clock.jump(100.0))
    r, dbg = run(repo, prov)
    assert spent(ledger) == pytest.approx(usd(STEP1), abs=1e-6)
    row = cost_rows(repo)[0]
    assert row["steps"] == 1 and row["input_tokens"] == 3000 and row["usd"] == pytest.approx(usd(STEP1), abs=1e-6)


def gap_rows(repo):
    f = repo / "support" / "help" / "docs-gaps.jsonl"
    return f.read_text(encoding="utf-8").splitlines() if f.exists() else []


# ---------------------------------------------------------------- a call that overruns the deadline is cut

class Hanging(Priced):
    """Priced, but the call number `hang_on` blocks (in real time) until released or `block_s` pass."""

    def __init__(self, *a, hang_on=2, block_s=8.0, **kw):
        super().__init__(*a, **kw)
        import threading
        self.hang_on, self.block_s, self.release = hang_on, block_s, threading.Event()

    def complete(self, **kw):
        if len(self.calls) + 1 == self.hang_on:
            self.calls.append("hang")
            self.release.wait(self.block_s)
            raise RuntimeError("released")
        return super().complete(**kw)


@pytest.fixture
def short_deadline(monkeypatch):
    monkeypatch.setattr(docs_ask, "TOTAL_DEADLINE_S", 2.0)
    monkeypatch.setattr(docs_ask, "MIN_CALL_S", 0.05)


@pytest.fixture
def hanging():
    made = []

    def make(*a, **kw):
        p = Hanging(*a, **kw)
        made.append(p)
        return p
    yield make
    for p in made:
        p.release.set()


def test_step_two_overrunning_the_deadline_is_cut_and_the_card_answers(repo, ledger, short_deadline, hanging):
    import time
    prov = hanging([pick()], [ANSWER], hang_on=2)
    t0 = time.monotonic()
    r, dbg = run(repo, prov, q="why is the transcript behind, the delay")
    assert time.monotonic() - t0 < 5.0                          # not the 8 s the call would have taken
    assert prov.calls == ["1", "hang"]
    assert r["source"] == "card" and r["topic"] == "lag" and r["gap"] is False and gap_rows(repo) == []
    assert spent(ledger) == pytest.approx(usd(STEP1), abs=1e-6)  # the abandoned call returned no usage
    row = cost_rows(repo)[0]
    assert row["steps"] == 1 and row["usd"] == pytest.approx(usd(STEP1), abs=1e-6)


def test_step_two_overrunning_with_no_card_is_unavailable_timeout(repo, ledger, short_deadline, hanging):
    prov = hanging([pick()], [ANSWER], hang_on=2)
    r, dbg = run(repo, prov, q="quantum banana recipe")
    assert r["verdict"] == "unavailable" and r["reason"] == "timeout" and r["gap"] is False and gap_rows(repo) == []
    assert cost_rows(repo)[0]["steps"] == 1


def test_step_one_overrunning_ends_without_a_retry_or_step_two(repo, ledger, short_deadline, hanging):
    import time
    prov = hanging([pick()], [ANSWER], hang_on=1)
    t0 = time.monotonic()
    r, dbg = run(repo, prov, q="quantum banana recipe")
    assert time.monotonic() - t0 < 5.0
    assert prov.calls == ["hang"]
    assert r["verdict"] == "unavailable" and r["reason"] == "timeout" and r["gap"] is False
    assert dbg["cost"]["steps"] == 0 and not ledger.exists()


def test_one_call_is_cut_at_the_per_call_cap_and_the_next_step_still_runs(repo, ledger, monkeypatch, hanging):
    import time
    monkeypatch.setattr(docs_ask, "TOTAL_DEADLINE_S", 30.0)
    monkeypatch.setattr(docs_ask, "MIN_CALL_S", 0.05)
    monkeypatch.setattr(docs_ask, "CALL_CAP_S", 1.0)            # min(cap, time left): the cap is the smaller one
    prov = hanging([pick()], [ANSWER], hang_on=1)
    t0 = time.monotonic()
    r, dbg = run(repo, prov)
    assert time.monotonic() - t0 < 5.0
    assert prov.calls == ["hang", "2"] and r["source"] == "ai" and dbg["cost"]["steps"] == 1
