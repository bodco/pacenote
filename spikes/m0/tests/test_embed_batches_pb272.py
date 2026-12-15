"""PB-272: call lines are embedded only when there is something to match, in batches; the server goes after the call.

Before: every 3+ word line was one embedding request (plus one more per `them` line for the window) even when the
call had no fact and no card to match, and the built-in server idled for 600 s (~730 MB) after the call."""
import importlib.util
import sys
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))
import semantic as SEM  # noqa: E402


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb272", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb272"] = mod
    spec.loader.exec_module(mod)
    return mod


def vec(i: int) -> np.ndarray:
    v = np.zeros(8, dtype=np.float32)
    v[i] = 1.0
    return v


class CountingClient:
    """Fake embedding client: records every request (a list of texts). Card texts and lines about the phase -> axis 0."""
    model = "fake"
    url = "http://127.0.0.1:11434"

    def __init__(self):
        self.requests: list = []
        self.timeouts: list = []
        self.calls = 0
        self.delay = None                         # fix r1: texts -> seconds a request takes

    def health(self, force=False):
        return True, "ok"

    def mark_down(self, reason):
        pass

    def version(self):
        return "0"

    def model_memory(self):
        return None

    def stats(self):
        return {"calls": self.calls, "texts": sum(len(r) for r in self.requests), "cached": 0, "errors": 0}

    def embed(self, texts, timeout=None, use_cache=True):
        self.requests.append(list(texts))
        self.timeouts.append(timeout)
        self.calls += 1
        if self.delay is not None:
            time.sleep(self.delay(texts))
        return np.stack([vec(0) if "phase" in t.lower() else vec(1) for t in texts])

    def line_requests(self):
        return [r for r in self.requests if any(t.startswith("LINE") for t in r)]


class NoFacts:
    facts: list = []
    last: dict = {}


class NoCards:
    mtime = 1.0
    sheet_key = None

    def snapshot(self):
        return []


class PhaseCards(NoCards):
    def __init__(self):
        self.fired = []

    def snapshot(self):
        return [{"id": "phase2", "gist": "Phase 2 plan", "triggers": ["phase two", "second phase"]}]

    def fire_semantic(self, cid, line, score):
        self.fired.append(cid)
        return None


def live(T, tmp_path, client, cards, **cfg):
    sl = T.SemanticLive(cfg, tmp_path / "call.txt", tmp_path / "tips.jsonl", NoFacts(), cards, {}, client)
    sl.start()
    deadline = time.time() + 10
    while sl.state != "on" and time.time() < deadline:
        time.sleep(0.01)
    assert sl.state == "on"
    return sl


def line(T, i, text=None, ch="them"):
    return T.Line(ch, 1_700_000_000.0 + i * 3, "en", text or f"LINE {i} about the second phase of work")


def wait(cond, s=5.0):
    end = time.time() + s
    while not cond() and time.time() < end:
        time.sleep(0.01)
    return cond()


# -- AC1: nothing to match, nothing embedded; HELP NOW embeds the recent window on demand ----------------------------

def test_no_facts_no_cards_no_embedding_during_the_call(T, tmp_path):
    client = CountingClient()
    sl = live(T, tmp_path, client, NoCards(), semantic_batch_s=0.05)
    for i in range(6):
        sl.submit(line(T, i, f"LINE {i} we talk about something else entirely"), False)
    time.sleep(0.6)
    sl.stop()
    sl.join(5)
    assert client.requests == []                  # not the lines, not even the small-talk anchors
    assert sl.n_lines == 0
    res = sl.summary(tmp_path / "call.txt", tmp_path / "tips.jsonl")
    assert res["totals"]["lines_skipped_nothing_to_match"] == 6 and res["totals"]["batches"] == 0
    assert client.requests == []


def test_help_now_embeds_the_recent_window_on_demand(T, tmp_path):
    client = CountingClient()
    sl = live(T, tmp_path, client, NoCards(), semantic_batch_s=0.05)
    for i in range(4):
        sl.submit(line(T, i, f"LINE {i} we talk about the budget for next quarter"), False)
    time.sleep(0.3)
    assert client.requests == []
    texts = [f"LINE {i} we talk about the budget for next quarter" for i in range(4)]
    sem = sl.sos_context(texts)
    sl.stop()
    sl.join(5)
    assert sem is not None
    # the joined window first (as before, its own timeout), then the 4 waiting lines in one request of short texts
    assert [len(r) for r in client.requests] == [1, 4]
    assert client.requests[0][0] == " ".join(texts)


def test_help_now_still_answers_when_the_recent_lines_time_out(T, tmp_path):
    client = CountingClient()
    sl = live(T, tmp_path, client, NoCards(), semantic_batch_s=0.05)
    for i in range(3):
        sl.submit(line(T, i, f"LINE {i} we talk about the budget for next quarter"), False)
    real = client.embed

    def slow(texts, timeout=None, use_cache=True):
        if len(texts) > 1:
            raise SEM.SemanticError("Ollama timeout after 2 s (/api/embed)")
        return real(texts, timeout, use_cache)
    client.embed = slow
    sem = sl.sos_context(["LINE 0 we talk about the budget"])
    sl.stop()
    sl.join(5)
    assert sem is not None


def test_help_now_waits_no_longer_than_before_on_a_slow_server(T, tmp_path):
    # fix r1: today HELP NOW makes one request with semantic_timeout_s; the waiting lines get only what is left of it
    client = CountingClient()
    sl = live(T, tmp_path, client, NoCards(), semantic_batch_s=0.05, semantic_timeout_s=1.0)
    for i in range(20):
        sl.submit(line(T, i, f"LINE {i} we talk about the budget for next quarter"), False)
    client.delay = lambda texts: 0.4 if len(texts) == 1 else 0.0
    t0 = time.monotonic()
    sem = sl.sos_context(["LINE 0 we talk about the budget"])
    took = time.monotonic() - t0
    sl.stop()
    sl.join(5)
    assert sem is not None
    assert len(client.requests) == 2
    assert client.timeouts[0] == pytest.approx(1.0)
    assert client.timeouts[1] <= 1.0 - 0.4 + 0.05     # was batch_timeout(20) = 10 s
    assert 0.4 + client.timeouts[1] <= 1.0 + 0.05 and took < 1.5     # the window's time + the lines' cap = 1 s
    assert len(client.requests[1]) <= int(T.DEFAULTS["semantic_batch_max"])   # one request, the latest lines


def test_help_now_skips_the_recent_lines_when_the_budget_is_spent(T, tmp_path):
    client = CountingClient()
    sl = live(T, tmp_path, client, NoCards(), semantic_batch_s=0.05, semantic_timeout_s=0.5)
    for i in range(3):
        sl.submit(line(T, i, f"LINE {i} we talk about the budget for next quarter"), False)
    client.delay = lambda texts: 0.45 if len(texts) == 1 else 0.0
    sem = sl.sos_context(["LINE 0 we talk about the budget"])
    sl.stop()
    sl.join(5)
    assert sem is not None and len(client.requests) == 1


# -- AC2: with something to match, lines go in batches ---------------------------------------------------------------

def test_lines_are_embedded_in_one_batch_and_the_card_still_fires(T, tmp_path):
    client = CountingClient()
    cards = PhaseCards()
    sl = live(T, tmp_path, client, cards, semantic_batch_s=0.8)
    for i in range(3):
        sl.submit(line(T, i), False)
    assert wait(lambda: sl.n_lines == 3)
    sl.stop()
    sl.join(5)
    reqs = client.line_requests()
    assert len(reqs) == 1 and len(reqs[0]) == 3   # was 3 requests of one line each
    assert cards.fired == ["phase2"] * 3          # every line still matched (the fake has no cooldown)
    assert sl.tot["batches"] == 1


def test_a_batch_waits_for_the_interval(T, tmp_path):
    client = CountingClient()
    sl = live(T, tmp_path, client, PhaseCards(), semantic_batch_s=5.0)
    sl.submit(line(T, 0), False)
    time.sleep(1.5)                               # longer than the loop's 1 s wait: the old code embedded by now
    assert client.line_requests() == []           # nothing before the batch is due
    sl.stop()
    sl.join(5)


def test_facts_arriving_mid_call_embed_the_waiting_lines(T, tmp_path):
    client = CountingClient()
    cards = PhaseCards()
    snap = {"cards": []}
    cards.snapshot = lambda: snap["cards"]
    sl = live(T, tmp_path, client, cards, semantic_batch_s=0.05)
    sl.submit(line(T, 0), False)
    time.sleep(0.4)
    assert client.requests == []
    snap["cards"] = [{"id": "phase2", "gist": "Phase 2 plan", "triggers": ["phase two", "second phase"]}]
    cards.mtime = 2.0
    assert wait(lambda: sl.n_lines == 1)
    sl.stop()
    sl.join(5)
    assert cards.fired == ["phase2"]


def test_the_batch_timeout_grows_with_the_batch(T, tmp_path):
    sl = T.SemanticLive({}, tmp_path / "c.txt", tmp_path / "t.jsonl", NoFacts(), NoCards(), {}, CountingClient())
    one = sl.batch_timeout(1)
    assert one == pytest.approx(float(T.DEFAULTS["semantic_timeout_s"]))
    assert sl.batch_timeout(8) > one
    assert sl.batch_timeout(1000) <= float(T.DEFAULTS["semantic_batch_timeout_max_s"])


def test_the_index_does_not_wait_for_lines_that_are_not_due(T, tmp_path):
    sl = T.SemanticLive({"semantic_batch_s": 6}, tmp_path / "c.txt", tmp_path / "t.jsonl", NoFacts(), NoCards(), {},
                        CountingClient())
    sl.state = "on"
    sl.submit(line(T, 0), False)
    assert len(sl.q) == 1
    assert not sl.wants_server()                  # was: any queued line paused the project index


def test_the_behind_hook_delays_a_batch(T, tmp_path):
    sl = T.SemanticLive({"semantic_batch_s": 1.0}, tmp_path / "c.txt", tmp_path / "t.jsonl", NoFacts(), PhaseCards(),
                        {}, CountingClient())
    sl._sync()
    sl.state = "on"
    sl.submit(line(T, 0), False)
    sl.q[0] = sl.q[0][:2] + (time.monotonic() - 1.5,)
    assert sl.batch_due()
    sl.behind = lambda: True                      # PB-271: transcription is behind, embeddings wait
    assert not sl.batch_due()


# -- AC4: the summary line says how many batches and skipped lines ---------------------------------------------------

def test_summary_logs_batches_and_skipped_lines(T, tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(T, "log", logged.append)
    client = CountingClient()
    sl = live(T, tmp_path, client, PhaseCards(), semantic_batch_s=0.3)
    sl.submit(line(T, 0, "ok"), False)            # too short
    for i in range(1, 3):
        sl.submit(line(T, i), False)
    assert wait(lambda: sl.n_lines == 2)
    sl.stop()
    sl.join(5)
    res = sl.summary(tmp_path / "call.txt", tmp_path / "tips.jsonl")
    assert res["totals"]["batches"] == 1 and res["totals"]["lines_skipped_short"] == 1
    s = next(x for x in logged if x.startswith("semantic summary:"))
    assert "1 batches" in s and "skipped 1" in s


# -- AC3: after the call the recorder lets the built-in server go --------------------------------------------------

def test_the_recorder_releases_the_builtin_server_after_the_call(T):
    seen = []

    class C:
        url = "http://127.0.0.1:%d" % SEM.BUILTIN_PORT

        def release(self, after_s):
            seen.append(after_s)
            return True
    assert T.release_embed_server({}, client=C()) is True
    assert seen == [float(T.DEFAULTS["embed_release_s"])] and seen[0] <= 45
    assert T.release_embed_server({"semantic_enabled": True}, client=type("O", (), {"url": SEM.DEFAULT_URL})()) is False


def test_the_release_runs_after_the_semantic_summary():
    src = SRC.read_text(encoding="utf-8")
    i = src.index("sem_live.summary(out, tips_file)")
    j = src.index("release_embed_server(cfg)", i)
    assert i < j


# -- fix r1: a failed window request keeps the batch; lines left at the end are counted ----------------------------

class OneFact:
    last: dict = {}

    def __init__(self):
        self.facts = [{"id": "f1", "title": "Travel budget", "text": "the travel budget", "keywords": []}]


def test_a_failed_window_request_still_matches_the_lines(T, tmp_path):
    client = CountingClient()
    cards = PhaseCards()
    real = client.embed

    def no_windows(texts, timeout=None, use_cache=True):
        if any(t.count("LINE") > 1 for t in texts):       # a joined window of 2+ lines
            client.requests.append(list(texts))
            raise SEM.SemanticError("Ollama timeout after 2 s (/api/embed)", timeout=True)
        return real(texts, timeout, use_cache)
    client.embed = no_windows
    sl = T.SemanticLive({"semantic_batch_s": 0.8}, tmp_path / "call.txt", tmp_path / "tips.jsonl", OneFact(), cards,
                        {}, client)
    sl.start()
    assert wait(lambda: sl.state == "on")
    for i in range(3):
        sl.submit(line(T, i), False)
    assert wait(lambda: sl.n_lines == 3)
    sl.stop()
    sl.join(5)
    assert cards.fired == ["phase2"] * 3                 # before the fix: the whole batch was lost
    windows = [r for r in client.requests if any(t.count("LINE") > 1 for t in r)]
    assert len(windows) == 1                             # no window retried one by one on a slow server


def test_lines_still_waiting_at_the_end_are_counted(T, tmp_path):
    sl = T.SemanticLive({"semantic_batch_s": 60}, tmp_path / "call.txt", tmp_path / "tips.jsonl", NoFacts(),
                        PhaseCards(), {}, CountingClient())
    sl._sync()
    sl.state = "on"
    for i in range(2):
        sl.submit(line(T, i), False)
    res = sl.summary(tmp_path / "call.txt", tmp_path / "tips.jsonl")
    assert res["totals"]["lines_not_embedded_at_end"] == 2


def test_latency_stays_per_line_and_the_batch_has_its_own(T, tmp_path):
    client = CountingClient()
    client.delay = lambda texts: 0.2
    sl = live(T, tmp_path, client, PhaseCards(), semantic_batch_s=0.3)
    for i in range(4):
        sl.submit(line(T, i), False)
    assert wait(lambda: sl.n_lines == 4)
    sl.stop()
    sl.join(5)
    res = sl.summary(tmp_path / "call.txt", tmp_path / "tips.jsonl")
    assert res["batch_latency_ms"]["n"] == 1 and res["batch_latency_ms"]["median"] >= 200
    assert res["latency_ms"]["n"] == 4 and res["latency_ms"]["median"] < 150   # 200 ms over 4 lines
