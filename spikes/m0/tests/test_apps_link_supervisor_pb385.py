"""PB-385 (PB-162 T15): the real link process (`python -u -m livetips_m0.apps_link serve`) driven over OS pipes the
way the Mac's supervisor (LiveTipsCore/AppsLinkSupervisor.swift) drives it, against the fake server of the T5 wire.

The answers come from the shared fixture Fixtures/pb385_link_answers.json, the same lines CoreChecks
appsLinkSupervisorPB385 checks the Swift supervisor writes. The process is started with an environment that holds none
of the hidden secret names; its stdin is the only way in: the access token, the keys and the request key arrive there.
A closed stdin (the app crashed) and the stop line each end it within 5 s; a parent that is gone ends it too. Keys are
made at run time, never written here."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import test_apps_link_pb162 as T
from livetips_m0 import apps_link as L
from livetips_m0 import apps_routes as AR

M0 = Path(__file__).resolve().parents[1]
FIX = json.loads((Path(__file__).resolve().parents[3] / "Fixtures" / "pb385_link_answers.json").read_text(encoding="utf-8"))
HIDDEN = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_API", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_KEY",
          "GEMINI_API_KEY", "GOOGLE_API_KEY")


def fill(v, values):
    if isinstance(v, str) and v.startswith("<") and v.endswith(">"):
        return values[v[1:-1]]
    if isinstance(v, dict):
        return {k: fill(x, values) for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, values) for x in v]
    return v


class Parent:
    """The supervisor's side of the pipes: one answer line per need, from the fixture."""

    def __init__(self, fake, tmp_path):
        enc, _ = T._x25519()
        seed, self.sign_pk = T._ed25519()
        self.values = {"access": T.ACCESS, "enc": T.b64(enc), "seed": T.b64(seed), "request_key": T.b64(os.urandom(32)),
                       "claude_key": "canary-claude-key-0a1b", "ai": FIX["stores"]["ai"]}
        env = {k: v for k, v in os.environ.items() if k not in HIDDEN}
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"})
        self.env = env
        self.p = subprocess.Popen([sys.executable, "-u", "-m", L.__name__, "serve"], cwd=str(M0), env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.events = queue.Queue()
        self.needs = []
        self.unknown = []
        start = {"server_url": fake.url, "executor_id": FIX["stores"]["executor_id"], "state_dir": str(tmp_path),
                 "platform": "macos", "app_version": "0.36.1", "tz": "America/New_York"}
        self.write(start)
        threading.Thread(target=self._read, daemon=True).start()

    def write(self, o):
        self.p.stdin.write((json.dumps(o, sort_keys=True) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def _read(self):
        try:
            self._lines()
        except (ValueError, OSError):                                 # the test closed stdout (the crash case)
            pass

    def _lines(self):
        for raw in self.p.stdout:
            o = json.loads(raw.decode("utf-8"))
            if "need" in o:
                self.needs.append(o)
                case = next((c for c in FIX["cases"] if c["need"] == o), None)
                if case is None:
                    self.unknown.append(o)
                    self.write({})
                else:
                    self.write(fill(case["answer"], self.values))
            else:
                self.events.put(o)

    def event(self, timeout=10):
        return self.events.get(timeout=timeout)


@pytest.fixture
def fake():
    f = T.FakeServer()
    yield f
    f.close()


def _up(fake, tmp_path):
    par = Parent(fake, tmp_path)
    assert par.event() == {"event": "up"}
    assert fake.gets[0][0] == "Bearer " + T.ACCESS
    return par


def test_the_real_serve_takes_every_answer_of_the_supervisor_and_a_closed_stdin_ends_it(fake, tmp_path):
    par = _up(fake, tmp_path)
    assert not any(k in par.env for k in HIDDEN)                      # no secret reached it through the environment
    # GET /v1/ai/routes needs the request key, the token's settings, the AI settings, the plan switches and the keys
    fake.push({"type": "routes", "request_id": "req_r1", "token_id": "tok_mike"})
    frame = fake.reply()
    body = AR.verify_routes(json.loads(frame["body"]), par.sign_pk, "tok_mike", "ex_01")
    assert body is not None and body["executor"]["id"] == "ex_01" and body["executor"]["platform"] == "macos"
    assert {"request_key", "token", "ai", "plan_switches", "keys"} <= {n["need"] for n in par.needs}
    assert par.unknown == []                                          # every need had its fixture answer
    # a token this executor has no key for (null) gets nothing: the server answers executor_offline itself
    fake.push({"type": "routes", "request_id": "req_r2", "token_id": "tok_emily"})
    with pytest.raises(queue.Empty):
        fake.reply(timeout=1.0)
    # revoked: the app is told, so it deletes the key
    fake.push({"type": "revoked", "token_id": "tok_mike"})
    assert par.event() == {"event": "revoked", "token_id": "tok_mike"}
    # the app crashed: its end of stdin closes, and the process ends on its own
    t0 = time.monotonic()
    par.p.stdin.close()
    assert par.p.wait(L.STOP_WITHIN_S + 1) == 0
    assert time.monotonic() - t0 < L.STOP_WITHIN_S
    assert fake.disconnected.wait(2)


def test_the_stop_line_ends_the_real_serve_within_5_seconds(fake, tmp_path):
    par = _up(fake, tmp_path)
    t0 = time.monotonic()
    par.write({"stop": True})
    assert par.p.wait(L.STOP_WITHIN_S + 1) == 0
    assert time.monotonic() - t0 < L.STOP_WITHIN_S
    assert {"event": "stopped"} in [par.events.get_nowait() for _ in range(par.events.qsize())]
    assert fake.close_frames == [1000]


def test_the_server_ending_the_link_is_the_stopped_event_the_supervisor_holds_on(fake, tmp_path):
    fake.plan = [("close", 4409)]
    par = Parent(fake, tmp_path)
    assert par.event() == {"event": "stopped", "why": "replaced"}
    assert par.p.wait(5) == 0


def test_a_crash_that_closes_both_pipes_ends_the_real_serve(fake, tmp_path):
    par = _up(fake, tmp_path)
    t0 = time.monotonic()
    par.p.stdin.close()
    par.p.stdout.close()                                              # the app is gone: nobody reads its lines either
    assert par.p.wait(L.STOP_WITHIN_S + 1) == 0
    assert time.monotonic() - t0 < L.STOP_WITHIN_S
    assert fake.disconnected.wait(2)


def test_the_fixture_ai_config_builds_the_asks_provider(monkeypatch):
    """The `cfg` the Mac sends in the `ai` answer is what apps_ask.ask_provider takes: the `prep` route, and the Claude
    key asked by its name through the `secret` need."""
    from livetips_m0 import apps_ask as A
    from livetips_m0 import routing as R
    asked = []

    def loader(name):
        asked.append(name)
        case = next(c for c in FIX["cases"] if c["need"] == {"need": "secret", "name": name})
        return case["answer"]["value"]                                # "": Apps may use my API keys is off
    p = A.ask_provider(FIX["stores"]["ai"]["cfg"], loader, R.CallRecorder(), gate=object())
    assert asked == ["CLAUDE_API"] and p.preferred == "local" and p.job == "ask"


def test_serve_stops_when_its_parent_is_gone(tmp_path, monkeypatch):
    fake = T.FakeServer()
    inp, out = T._Pipe(), T._Out()
    inp.put({"server_url": fake.url, "executor_id": "ex_01", "state_dir": str(tmp_path), "platform": "macos"})
    parents = [4242]
    monkeypatch.setattr(L.os, "getppid", lambda: parents[0])
    done = {}
    t = threading.Thread(target=lambda: done.setdefault("rc", L.serve(inp, out)), daemon=True)
    t.start()
    assert out.lines.get(timeout=10) == {"need": "access", "stale": False}
    inp.put({"access_token": T.ACCESS, "for": 840})
    assert out.lines.get(timeout=10) == {"event": "up"}
    parents[0] = 1                                                   # the app died: launchd took the process over
    t.join(L.STOP_WITHIN_S + 1)
    assert not t.is_alive() and done["rc"] == 0
    assert fake.disconnected.wait(2)
    fake.close()
