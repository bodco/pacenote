"""PB-272: after a call the built-in embedding server quits within 60 s unless something still uses it.

Before: it idled for --idle-exit 600 s (~730 MB) after every call. Now the recorder sends GET /api/release?after=40 at
the end of the call: from then on 40 s without use is enough (a post-call user such as quality or project memory keeps
it up while it works), a call's hold (GET /api/hold) brings the normal limit back, and a request still running is never
cut off."""
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
from livetips_m0 import embed_server as E  # noqa: E402

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import semantic as SEM  # noqa: E402


class FakeEngine:
    def __init__(self, delay=0.0):
        self.delay = delay

    def embed(self, texts):
        time.sleep(self.delay)
        return np.array([[float(len(t)), 1.0] for t in texts], dtype=np.float32)


def _serve(activity, engine=None):
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(engine or FakeEngine(), activity))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]

    def get(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    return srv, get, base


def test_release_shortens_the_idle_limit():
    a = E.Activity(600)
    a.last -= 100
    assert not a.expired()
    assert a.release(40) is True
    assert a.limit() == 40
    assert not a.expired()                          # fix r1: the 40 s start at the release
    a.last -= 41
    assert a.expired()


def test_use_after_the_release_keeps_the_short_limit():
    a = E.Activity(600)
    a.release(40)
    a.touch()                                       # quality or project memory embeds after the call
    assert not a.expired() and a.limit() == 40
    a.last -= 41
    assert a.expired()                              # 40 s after its last request, not 600 s


def test_a_hold_brings_the_normal_limit_back():
    a = E.Activity(600)
    a.release(40)
    a.hold()                                        # a new call
    assert a.limit() == 600
    a.last -= 100
    assert not a.expired()


def test_never_quit_stays_never():
    a = E.Activity(0)
    assert a.release(40) is False
    a.last -= 10_000
    assert not a.expired()


def test_a_running_request_is_never_cut_off():
    a = E.Activity(600)
    a.release(1)
    a.begin()
    a.last -= 100
    assert not a.expired()                          # a long batch still running
    a.end()
    a.last -= 100
    assert a.expired()


def test_http_release_hold_and_version():
    act = E.Activity(600)
    srv, get, _ = _serve(act)
    try:
        assert get("/api/release?after=40")["released_s"] == 40
        v = get("/api/version")
        assert v["version"] == E.VERSION and v["released_s"] == 40 and v["idle_exit_s"] == 600
        act.last -= 30
        get("/api/keepalive")                       # a keepalive is use, it does not undo the release
        assert act.limit() == 40
        assert get("/api/hold")["released_s"] is None
        assert act.limit() == 600
    finally:
        srv.shutdown()


def test_the_server_lives_the_release_time_even_when_it_was_idle():
    # fix r1: a call with no fact and no card used it last 20-30 s before the end; the quality check comes up to
    # 30 s after it. The 40 s count from the release, so the check still finds the server (45 s worst case).
    act = E.Activity(600)
    srv, get, _ = _serve(act)
    try:
        act.last -= 50
        get("/api/release?after=40")
        assert act.idle_for() < 5 and not act.expired()
        act.last -= 41
        assert act.expired()
    finally:
        srv.shutdown()


def test_the_server_quits_soon_after_a_release():
    act = E.Activity(600)
    srv, get, _ = _serve(act)
    get("/api/release?after=0.2")
    t = E.watch_idle(srv, act, check_s=0.05)
    t.join(timeout=3)
    assert not t.is_alive()


def test_the_idle_check_is_frequent_enough_for_60_s():
    import inspect
    check = inspect.signature(E.watch_idle).parameters["check_s"].default
    assert 40 + check <= 60


# -- the core's client ---------------------------------------------------------------------------------------------

def test_client_release_and_hold_reach_the_builtin_server(monkeypatch):
    act = E.Activity(600)
    srv, _, base = _serve(act)
    try:
        monkeypatch.setattr(SEM, "BUILTIN_PORT", srv.server_address[1])
        c = SEM.OllamaClient(url=base)
        assert c.release(40) is True and act.limit() == 40
        assert c.hold() is True and act.limit() == 600
    finally:
        srv.shutdown()


def test_client_release_never_wakes_a_sleeping_server(monkeypatch):
    woke = []
    monkeypatch.setattr(SEM, "wake_builtin", lambda *a, **k: woke.append(1) or True)
    c = SEM.OllamaClient(url="http://127.0.0.1:%d" % SEM.BUILTIN_PORT)
    monkeypatch.setattr(c, "_req_once", lambda *a, **k: (_ for _ in ()).throw(SEM.SemanticError("x", refused=True)))
    assert c.release(40) is False and woke == []


def test_client_release_is_a_no_op_for_ollama():
    c = SEM.OllamaClient(url=SEM.DEFAULT_URL)
    c._req_once = lambda *a, **k: pytest.fail("no request to Ollama")
    assert c.release(40) is False and c.hold() is False
