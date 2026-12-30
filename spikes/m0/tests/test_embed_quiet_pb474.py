"""PB-474: in a Full call the built-in embedding engine rests after a quiet stretch, and the next use starts it again.

Before: the call's hold (the recorder's GET /api/hold every 30 s, on the Mac also the app's keepalive every 60 s) counted
as use, so the engine (up to 0.94 GB) stayed for the whole call, also in calls with nothing to match (3 of the owner's 9
Full calls on 28-29.12, 100 of 313 minutes, made no embedding request at all). Now a hold only says a call is on: the
engine quits after the call's quiet time (rules/index.yaml > call_quiet, longer when its own start was slow) without an
embedding request; the first hold of a call and every embedding request count as use; the end of the call releases it
as before (PB-272), and a Light call as before (PB-462)."""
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


class FakeEngine:
    def embed(self, texts):
        return np.array([[float(len(t)), 1.0] for t in texts], dtype=np.float32)


def _serve(activity):
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(FakeEngine(), activity))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]

    def get(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    return srv, get


def _ticks(a, seconds, every=30):
    """The recorder's hold every 30 s over `seconds` of a call without an embedding request."""
    for _ in range(int(seconds // every)):
        a.last -= every
        a.hold()


# -- a quiet stretch ----------------------------------------------------------------------------------------------

def test_a_quiet_stretch_lets_the_engine_go_while_the_call_still_holds_it():
    a = E.Activity(600, call_quiet_s=600)
    a.hold()                                        # the call starts
    _ticks(a, 570)
    assert not a.expired()                          # 9.5 minutes without a request: still there
    _ticks(a, 30)
    assert a.expired(), "the hold ticks alone must not keep the engine for the whole call"


def test_the_first_hold_of_a_call_counts_as_use():
    a = E.Activity(600, call_quiet_s=600)
    a.last -= 590                                   # idle since a brief 10 minutes ago
    a.hold()
    assert a.idle_for() < 1 and not a.expired(), "a call never starts with an engine about to quit"


def test_the_call_quiet_time_is_the_limit_while_a_call_holds():
    a = E.Activity(600, call_quiet_s=1200)
    a.hold()
    assert a.limit() == 1200
    _ticks(a, 900)
    assert not a.expired()                          # a slow start: it waits longer before it rests
    _ticks(a, 300)
    assert a.expired()


# -- the first use after it ---------------------------------------------------------------------------------------

def test_an_embedding_request_starts_the_quiet_time_again_and_a_hold_does_not():
    act = E.Activity(600, call_quiet_s=600)
    srv, get = _serve(act)
    try:
        get("/api/hold")
        act.last -= 500
        get("/api/hold")                            # a hold tick of the same call
        assert act.idle_for() >= 500
        assert len(get("/api/embed", {"model": "bge-m3", "input": ["a line"]})["embeddings"]) == 1
        assert act.idle_for() < 5 and not act.expired()
    finally:
        srv.shutdown()


def test_uses_closer_than_the_quiet_time_never_stop_the_engine():
    # the owner's active Full calls: every 5-minute window had use (11 to 34 batches, 1 in a 7-minute call), so no gap reached 10 minutes
    a = E.Activity(600, call_quiet_s=600)
    a.hold()
    for _ in range(12):                             # two hours, one request every 9.5 minutes, holds in between
        _ticks(a, 570)
        assert not a.expired()
        a.begin(); a.end()
    assert not a.expired()


# -- the end of a call --------------------------------------------------------------------------------------------

def test_the_end_of_a_call_releases_as_before_and_a_new_call_holds_again():
    a = E.Activity(600, call_quiet_s=1200)
    a.hold()
    assert a.release(40) is True and a.limit() == 40
    a.last -= 41
    assert a.expired()                              # PB-272: 40 s after the call
    a.hold()                                        # the next call (or Light turned Full, PB-462)
    assert a.limit() == 1200 and a.idle_for() < 1 and not a.expired()


def test_outside_a_call_the_idle_limit_is_unchanged():
    a = E.Activity(600, call_quiet_s=1200)
    assert a.limit() == 600                         # an index or a brief woke it: 10 minutes, as before
    a.last -= 30
    a.touch()                                       # lt index's keepalive is still use
    assert a.idle_for() < 1


def test_never_quit_stays_never_in_a_call():
    a = E.Activity(0, call_quiet_s=600)
    a.hold()
    a.last -= 10_000
    assert not a.expired()


# -- the rule -----------------------------------------------------------------------------------------------------

def test_the_quiet_time_comes_from_rules_index_yaml():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "index.yaml").read_text(encoding="utf-8"))
    assert doc["call_quiet"] == E.CALL_QUIET, "embed_server.CALL_QUIET is a copy of rules/index.yaml > call_quiet"
    assert E.load_call_quiet() == E.CALL_QUIET


def test_a_missing_rules_file_keeps_the_defaults(tmp_path):
    assert E.load_call_quiet(tmp_path / "missing") == E.CALL_QUIET


def test_a_slow_start_gives_a_longer_quiet_time():
    r = {"quiet_s": 600, "slow_start_s": 10, "slow_quiet_s": 1200}
    assert E.call_quiet_for(1.5, r) == 600
    assert E.call_quiet_for(6.1, r) == 600          # this Windows PC, cold
    assert E.call_quiet_for(10.0, r) == 1200
    assert E.call_quiet_for(25.0, r) == 1200


def test_the_quiet_time_is_never_shorter_than_two_log_windows():
    # the owner's log counts per 5 minutes: two windows with use are less than 10 minutes apart, never more
    assert E.CALL_QUIET["quiet_s"] >= 600
    assert E.CALL_QUIET["slow_quiet_s"] > E.CALL_QUIET["quiet_s"]


def test_version_says_the_start_and_the_quiet_time():
    act = E.Activity(600, call_quiet_s=1200)
    act.start_s = 12.3
    srv, get = _serve(act)
    try:
        v = get("/api/version")
        assert v["call_quiet_s"] == 1200 and v["start_s"] == 12.3
    finally:
        srv.shutdown()


def test_the_server_sets_the_quiet_time_from_its_own_start():
    import inspect
    src = inspect.getsource(E.main)
    assert "activity.start_s = round(time.monotonic() - T_IMPORT, 2)" in src
    assert "activity.call_quiet_s = call_quiet_for(activity.start_s, load_call_quiet())" in src
    assert E.T_IMPORT <= time.monotonic()


# -- the Mac app no longer holds it by itself ---------------------------------------------------------------------

def test_the_mac_app_sends_no_keepalive_and_never_restarts_the_engine_in_a_call():
    lai = (REPO / "app" / "Sources" / "LiveTips" / "LocalAI.swift").read_text(encoding="utf-8")
    hold = lai[lai.index("func holdForCall("):lai.index("private(set) var lightCall")]
    assert "/api/keepalive" not in hold and "ensureInBackground" not in hold and "scheduledTimer" not in hold
    assert "lightCall = false" in hold
