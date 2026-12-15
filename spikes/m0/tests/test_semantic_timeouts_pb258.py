"""PB-258-T1: slow bge-m3 answers (timeouts) never switch semantic matching off for the call.
Call 12-02 had 83 timeouts and 0 hits: three failed lines in a row put matching off. Now a timed-out line is
skipped without counting toward the breaker; only a refused connection or repeated hard errors take it down."""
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
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb258", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb258"] = mod
    spec.loader.exec_module(mod)
    return mod


def vec(i: int) -> np.ndarray:
    v = np.zeros(8, dtype=np.float32)
    v[i] = 1.0
    return v


class SlowClient:
    """Fake Ollama client: single-line calls fail with `fail` for the first `n_fail` lines."""
    model = "fake"
    calls = 0

    def __init__(self, n_fail: int, fail=None):
        self.n_fail, self.lines = n_fail, 0
        self.fail = fail or SEM.SemanticError("Ollama timeout after 2 s (/api/embed)")
        self.down = None

    def health(self, force=False):
        return True, "ok"

    def mark_down(self, reason):
        self.down = reason

    def version(self):
        return "0"

    def embed(self, texts, timeout=None, use_cache=True):
        if len(texts) == 1 and texts[0].startswith("LINE"):
            self.lines += 1
            if self.lines <= self.n_fail:
                raise self.fail
            return np.stack([vec(0)])
        # card texts about the phase -> axis 0, anchors -> axis 1
        return np.stack([vec(0) if "phase" in t.lower() else vec(1) for t in texts])


class FakeFacts:
    facts: list = []


class FakeCards:
    mtime = 1.0
    sheet_key = None   # Cards has it from __init__; PB-258-T2 keys the semantic index on it

    def __init__(self):
        self.fired = []

    def snapshot(self):
        return [{"id": "phase2", "gist": "Phase 2 plan", "triggers": ["phase two", "second phase"]}]

    def fire_semantic(self, cid, line, score):
        self.fired.append(cid)
        return None


def run_call(T, tmp_path, client, n_lines):
    cards = FakeCards()
    # PB-272: semantic_batch_s 0, so each line is its own batch (one request per line, as these cases were written)
    sl = T.SemanticLive({"semantic_batch_s": 0}, tmp_path / "call.txt", tmp_path / "tips.jsonl", FakeFacts(), cards, {},
                        client)
    sl.start()
    deadline = time.time() + 10
    while sl.state != "on" and time.time() < deadline:
        time.sleep(0.01)
    assert sl.state == "on"
    for i in range(n_lines):
        t0 = time.time()
        sl.submit(T.Line("them", 1_700_000_000.0 + i * 5, "en", f"LINE {i} about the second phase of work"), False)
        while (sl.q or sl.n_lines + sl.tot["timeouts"] + sl.tot["errors"] <= i) and time.time() - t0 < 5 \
                and sl.state == "on":
            time.sleep(0.002)
    sl.stop()
    sl.join(5)
    return sl, cards


def test_83_timeouts_never_switch_matching_off_and_a_later_line_fires_a_card(T, tmp_path):
    client = SlowClient(n_fail=83)
    sl, cards = run_call(T, tmp_path, client, 84)
    assert sl.tot["timeouts"] == 83
    assert sl.state == "on" and client.down is None
    assert sl.tot["off_events"] == 0
    assert cards.fired == ["phase2"]


def test_a_timeout_pauses_the_index_and_it_resumes(T, tmp_path):
    sl = T.SemanticLive({}, tmp_path / "c.txt", tmp_path / "t.jsonl", FakeFacts(), FakeCards(), {}, SlowClient(0))
    assert not sl.under_pressure()
    sl._note_timeout()
    assert sl.under_pressure()
    assert not sl.under_pressure(window=0.0)


def test_a_refused_connection_still_takes_matching_down(T, tmp_path):
    err = SEM.SemanticError("Ollama is not running", refused=True)
    client = SlowClient(n_fail=5, fail=err)
    sl, _ = run_call(T, tmp_path, client, 1)
    assert sl.state == "off" and client.down


def test_three_hard_errors_in_a_row_still_take_matching_down(T, tmp_path):
    client = SlowClient(n_fail=9, fail=SEM.SemanticError("HTTP 500 from Ollama /api/embed", 500))
    sl, _ = run_call(T, tmp_path, client, 3)
    assert sl.state == "off"
