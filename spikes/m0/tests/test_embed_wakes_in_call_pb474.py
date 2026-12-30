"""PB-474: the first use after the engine rested in a Full call is answered late, never lost.

The engine quits after a quiet stretch of the call (test_embed_quiet_pb474); the next batch finds the port closed and
the client starts it (semantic.wake_builtin, one start in 30 s, waits up to 12 s). Before: a batch the engine did not
answer in that time turned the matching off for 30 s, and the batch and every line of those 30 s were dropped. Now the
batch goes back to the front of the queue, new lines keep coming in, and all of them are matched once it answers;
only an engine that is still gone after semantic_wake_wait_s turns the matching off, as before."""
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
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb474", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb474"] = mod
    spec.loader.exec_module(mod)
    return mod


def vec(i):
    v = np.zeros(8, dtype=np.float32)
    v[i] = 1.0
    return v


class WakingClient:
    """The built-in engine that rested: refused until `up_after` requests have been tried, then it answers."""
    model = "fake"
    url = "http://127.0.0.1:%d" % SEM.BUILTIN_PORT

    def __init__(self, up_after=None):
        self.up_after = up_after          # None: never comes back
        self.tries = 0
        self.answered: list = []
        self.calls = 0
        self.awake = True                 # at the call start it is up (the probe), then it rests

    def _builtin(self):
        return True

    def health(self, force=False):
        return True, "ok"

    def mark_down(self, reason):
        pass

    def version(self):
        return "0"

    def model_memory(self):
        return None

    def hold(self):
        return True

    def stats(self):
        return {"calls": self.calls, "texts": 0, "cached": 0, "errors": 0}

    def embed(self, texts, timeout=None, use_cache=True):
        if not any(t.startswith("LINE") for t in texts):
            return np.stack([vec(0) for _ in texts])                  # the cards' own vectors at the start
        self.tries += 1
        if self.up_after is None or self.tries <= self.up_after:
            raise SEM.SemanticError("Pacenote's embedding engine is starting", refused=True)
        self.calls += 1
        self.answered.extend(texts)
        return np.stack([vec(0) if "phase" in t.lower() else vec(1) for t in texts])


class NoFacts:
    facts: list = []
    last: dict = {}


class PhaseCards:
    mtime = 1.0
    sheet_key = None

    def __init__(self):
        self.fired = []

    def snapshot(self):
        return [{"id": "phase2", "gist": "Phase 2 plan", "triggers": ["phase two", "second phase"]}]

    def fire_semantic(self, cid, line, score):
        self.fired.append(cid)
        return None


def live(T, tmp_path, client, **cfg):
    sl = T.SemanticLive(dict({"semantic_batch_s": 0.05}, **cfg), tmp_path / "call.txt", tmp_path / "tips.jsonl",
                        NoFacts(), PhaseCards(), {}, client)
    sl.start()
    end = time.time() + 10
    while sl.state != "on" and time.time() < end:
        time.sleep(0.01)
    assert sl.state == "on"
    return sl


def line(T, i):
    return T.Line("them", 1_700_000_000.0 + i * 3, "en", f"LINE {i} about the second phase of work")


def wait(cond, s=8.0):
    end = time.time() + s
    while not cond() and time.time() < end:
        time.sleep(0.01)
    return cond()


def test_a_batch_made_while_the_engine_starts_is_answered_late_not_lost(T, tmp_path):
    c = WakingClient(up_after=3)          # three tries find it still starting
    sl = live(T, tmp_path, c, semantic_wake_wait_s=30)
    try:
        for i in range(3):
            sl.submit(line(T, i), False)
        assert wait(lambda: c.tries >= 1)
        for i in range(3, 5):             # lines of the call go on while it starts
            sl.submit(line(T, i), False)
        assert wait(lambda: len(c.answered) >= 5), c.answered
        assert sorted(c.answered) == sorted(f"LINE {i} about the second phase of work" for i in range(5))
        assert sl.state == "on" and sl.tot["off_events"] == 0, "the matching never went off"
        assert sl.tot["dropped"] == 0
        assert sl.tot.get("waited_for_engine", 0) >= 1
    finally:
        sl.stop()


def test_a_timeout_while_the_engine_loads_after_the_wake_also_waits(T, tmp_path):
    # the client's own wake gave up after 12 s (refused); the engine has bound its port and loads its model, so the next
    # tries time out (or are reset) until it answers: the batch still waits
    c = WakingClient(up_after=3)
    errors = iter([SEM.SemanticError("Pacenote's embedding engine is starting", refused=True),
                   SEM.SemanticError("Ollama timeout after 2 s (/api/embed)", timeout=True),
                   SEM.SemanticError("Ollama not reachable at x (Connection reset by peer)")])
    up = c.embed

    def embed(texts, timeout=None, use_cache=True):
        if any(t.startswith("LINE") for t in texts):
            e = next(errors, None)
            if e is not None:
                c.tries += 1
                raise e
            c.up_after = 0
        return up(texts, timeout, use_cache)
    c.embed = embed
    sl = live(T, tmp_path, c, semantic_wake_wait_s=30)
    try:
        for i in range(3):
            sl.submit(line(T, i), False)
        assert wait(lambda: len(c.answered) >= 3), c.answered
        assert sl.state == "on" and sl.tot["off_events"] == 0 and sl.tot["timeouts"] == 0
    finally:
        sl.stop()


def test_a_timeout_alone_is_a_busy_engine_and_skips_the_batch_as_before(T, tmp_path):
    c = WakingClient(up_after=0)
    up = c.embed
    first = [True]

    def embed(texts, timeout=None, use_cache=True):
        if any(t.startswith("LINE") for t in texts) and first[0]:
            first[0] = False
            raise SEM.SemanticError("Ollama timeout after 2 s (/api/embed)", timeout=True)
        return up(texts, timeout, use_cache)
    c.embed = embed
    sl = live(T, tmp_path, c, semantic_wake_wait_s=30)
    try:
        sl.submit(line(T, 0), False)
        assert wait(lambda: sl.tot["timeouts"] == 1)
        assert sl.tot.get("waited_for_engine", 0) == 0 and sl.state == "on"   # PB-258, unchanged
    finally:
        sl.stop()


def test_the_real_client_gets_its_answer_from_an_engine_that_comes_back_late(T, tmp_path, monkeypatch):
    import socket
    import threading
    from livetips_m0 import embed_server as E

    seen = []

    class Engine:
        def embed(self, texts):
            seen.extend(texts)
            return np.array([[1.0, float(len(t) % 7)] for t in texts], dtype=np.float32)

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    def serve():
        srv = E.ThreadingHTTPServer(("127.0.0.1", port), E.make_handler(Engine(), E.Activity(600)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    monkeypatch.setattr(SEM, "BUILTIN_PORT", port)
    woke = []

    def late_wake(url, *a, **k):
        # the client's wake: it starts the engine but gives up before it answers (a start slower than 12 s)
        if not woke:
            woke.append(threading.Timer(1.5, lambda: woke.append(serve())))
            woke[0].start()
        return False
    monkeypatch.setattr(SEM, "wake_builtin", late_wake)
    first = serve()                                  # up at the call start
    c = SEM.OllamaClient(url="http://127.0.0.1:%d" % port, timeout=2.0)
    sl = live(T, tmp_path, c, semantic_wake_wait_s=30)
    try:
        first.shutdown()
        first.server_close()                         # it rested in a quiet stretch
        for i in range(2):
            sl.submit(line(T, i), False)
        assert wait(lambda: sum(t.startswith("LINE") for t in seen) >= 2, s=15), seen
        assert sl.state == "on" and sl.tot["off_events"] == 0 and sl.tot["waited_for_engine"] == 1
        assert len(woke) == 2, "one start for the quiet stretch"
    finally:
        sl.stop()
        if len(woke) == 2:
            woke[1].shutdown()


def test_the_end_of_a_call_never_starts_an_engine_that_rested(T, tmp_path, monkeypatch):
    # review r1: the stop summary compared a hit with the tips after it by vectors and asked the model's memory, both
    # through the client's wake, so a call that ended in a quiet stretch started the engine again only to release it
    import json
    import socket
    import threading
    from livetips_m0 import embed_server as E

    class Engine:
        def embed(self, texts):
            return np.array([[1.0, float(len(t) % 7)] for t in texts], dtype=np.float32)

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setattr(SEM, "BUILTIN_PORT", port)
    woke = []
    monkeypatch.setattr(SEM, "wake_builtin", lambda url, *a, **k: woke.append(url) or False)
    srv = E.ThreadingHTTPServer(("127.0.0.1", port), E.make_handler(Engine(), E.Activity(600)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = SEM.OllamaClient(url="http://127.0.0.1:%d" % port, timeout=2.0)
    sl = live(T, tmp_path, c)
    try:
        assert sl._engine_asleep() is False          # up: the summary still compares by vectors then
        srv.shutdown()
        srv.server_close()                           # it rested in the quiet end of the call
        assert sl._engine_asleep() is True
        with sl.acct_lock:                           # a card hit earlier in the call, a tip on it 30 s later
            sl.hit_list.append({"key": "phase2", "kind": "card", "t": "10:00:00", "gist": "Budget review",
                                "text": "the budget review of the second quarter"})
        (tmp_path / "tips.jsonl").write_text(json.dumps({"kind": "tip", "t": "10:00:30",
                                                         "gist": "budget review numbers for the quarter"}) + "\n",
                                             encoding="utf-8")
        res = sl.summary(tmp_path / "call.txt", tmp_path / "tips.jsonl")
        assert c.release(40) is False                # the release finds it gone and never starts it either
        assert woke == [], "the end of the call started the engine"
        assert res["hits"]["list"][0]["followed"] == "same_topic", "matched by shared words instead"
    finally:
        sl.stop()


def test_an_engine_that_does_not_come_back_turns_the_matching_off_as_before(T, tmp_path):
    c = WakingClient(up_after=None)
    sl = live(T, tmp_path, c, semantic_wake_wait_s=0.3)
    try:
        sl.submit(line(T, 0), False)
        assert wait(lambda: sl.state == "off")
        assert sl.tot["off_events"] == 1 and c.answered == []
    finally:
        sl.stop()


def test_a_server_that_is_not_the_builtin_one_goes_off_at_once_as_before(T, tmp_path):
    c = WakingClient(up_after=None)
    c._builtin = lambda: False            # the user's Ollama: nothing of ours to wait for
    sl = live(T, tmp_path, c, semantic_wake_wait_s=30)
    try:
        sl.submit(line(T, 0), False)
        assert wait(lambda: sl.state == "off", s=3.0)
    finally:
        sl.stop()


def test_the_wait_is_a_core_default(T):
    # a minute covers the slowest start seen (6.1 s on a Windows PC, cold) many times over, on a loaded machine too
    assert T.DEFAULTS["semantic_wake_wait_s"] == 60
