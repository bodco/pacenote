"""PB-280 (SX3 F2): the live fallback. An uncovered question asks the server (`mode=live`, 800 ms), a failure falls back
to the local material, the timing is logged, and with the flag off or no session there is no request and no import.
No network: a fake transport. Invented names only (Mike, Emily; Acme)."""
import json
import sys
import threading
from pathlib import Path

import pytest

from livetips_m0.sx3 import live_retrieve as LR
from livetips_m0.sx3.api import NetworkError, Response

ORG = "11111111-1111-1111-1111-111111111111"
PROJ = "22222222-2222-2222-2222-222222222222"
ENV = {LR.ENV_BASE: "https://server.invalid", LR.ENV_ORG: ORG, LR.ENV_PROJECT: PROJ, LR.ENV_TOKEN: "pna_TEST-ONLY"}


class Fake:
    def __init__(self, status=200, body=None, raises=None):
        self.calls, self.status, self.raises = [], status, raises
        self.body = body if body is not None else {"items": [
            {"kind": "snippet", "text": "Emily said the Acme pilot starts in January.", "from": {"said_at": "2026-12-01T10:00:00Z"}}]}

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        self.calls.append((method, url, headers, json.loads(body.decode()) if body else None, timeout))
        if self.raises:
            raise self.raises
        return Response(self.status, {}, json.dumps(self.body).encode())


def make(tmp_path, fake, **kw):
    return LR.LiveRetrieve.from_env(ENV, log_dir=tmp_path, transport=fake, **kw)


def test_mode_words_are_the_routes():
    assert (LR.MODE_PREPARE, LR.MODE_LIVE) == ("prepare", "live")


def test_no_environment_no_object():
    assert LR.LiveRetrieve.from_env({}) is None
    for k in ENV:
        assert LR.LiveRetrieve.from_env({a: b for a, b in ENV.items() if a != k}) is None
    assert LR.LiveRetrieve.from_env({**ENV, LR.ENV_BASE: "http://evil.example"}) is None     # no plain http off the loopback


def test_request_shape_and_answer(tmp_path):
    f = Fake()
    out = make(tmp_path, f).query("What did Emily say\nabout the pilot?")
    method, url, headers, body, timeout = f.calls[0]
    assert method == "POST" and url == "https://server.invalid/v1/retrieve?org_id=" + ORG
    assert body == {"mode": "live", "project_id": PROJ, "as_of": body["as_of"], "query": "What did Emily say about the pilot?"}
    assert headers["Authorization"] == "Bearer pna_TEST-ONLY" and timeout == pytest.approx(0.8)
    assert out and out[0]["source"] == "server" and out[0]["date"] == "2026-12-01" and "Acme" in out[0]["text"]
    assert "pna_TEST-ONLY" not in repr(make(tmp_path, f))


@pytest.mark.parametrize("fake,outcome", [
    (Fake(raises=NetworkError("TimeoutError")), "timeout"),
    (Fake(raises=NetworkError("URLError")), "offline"),
    (Fake(status=401, body={}), "401"),
    (Fake(status=422, body={}), "422"),
    (Fake(status=503, body={}), "503"),
    (Fake(body={"items": []}), "empty"),
    (Fake(body={"nope": 1}), "empty"),
])
def test_every_failure_is_a_quiet_empty_answer_with_an_outcome(tmp_path, fake, outcome):
    assert make(tmp_path, fake).query("Who owns the renewal?") == []
    rows = [json.loads(x) for x in (tmp_path / LR.LOG_NAME).read_text().splitlines()]
    assert rows[-1]["outcome"] == outcome and rows[-1]["n"] == 0


def test_bad_body_and_a_raising_token_do_not_raise(tmp_path):
    class Bad(Fake):
        def request(self, *a, **k):
            return Response(200, {}, b"<html>")
    assert make(tmp_path, Bad()).query("question") == []
    lr = LR.LiveRetrieve("https://server.invalid", ORG, PROJ, lambda: 1 / 0, transport=Fake(), log_dir=tmp_path)
    assert lr.query("question") == []


def test_a_late_answer_is_dropped(tmp_path):
    ticks = iter([0.0, 1.5, 1.5, 1.5])
    lr = LR.LiveRetrieve("https://server.invalid", ORG, PROJ, lambda: "t", transport=Fake(), log_dir=tmp_path,
                         clock=lambda: next(ticks))
    assert lr.query("question") == []
    assert json.loads((tmp_path / LR.LOG_NAME).read_text().splitlines()[-1])["outcome"] == "late"


def test_the_log_never_holds_the_question_or_the_token(tmp_path):
    make(tmp_path, Fake()).query("Secret pricing for Globex?")
    raw = (tmp_path / LR.LOG_NAME).read_text()
    assert "Globex" not in raw and "pna_" not in raw and "server.invalid" not in raw
    assert set(json.loads(raw.splitlines()[0])) == {"t", "outcome", "ms", "n"}


def test_empty_question_makes_no_request(tmp_path):
    f = Fake()
    assert make(tmp_path, f).query("  \n\t ") == [] and f.calls == []


def test_p95_report_and_logged_latency(tmp_path):
    log = tmp_path / LR.LOG_NAME
    rows = [{"t": 1, "outcome": "ok", "ms": ms, "n": 1} for ms in range(100, 300, 10)]       # 20 answers 100..290
    rows += [{"t": 1, "outcome": "timeout", "ms": 800, "n": 0}, {"t": 1, "outcome": "expired", "ms": 0, "n": 0}]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    rep = LR.latency_report(log)
    assert rep["answered"] == 21 and rep["p95_ms"] == 290 and rep["p50_ms"] == 200     # the timeout counts at 800 ms; expired is no request
    assert rep["fallback"] == 2 and rep["outcomes"] == {"ok": 20, "timeout": 1, "expired": 1}
    slow = tmp_path / "slow.jsonl"      # a p95 over the 800 ms goal shows, it is not hidden behind the limit
    slow.write_text("\n".join(json.dumps({"t": 1, "outcome": "timeout" if i < 3 else "ok", "ms": 800 if i < 3 else 100, "n": 0}) for i in range(20)))
    assert LR.latency_report(slow)["p95_ms"] == 800
    assert LR.latency_report(tmp_path / "none.jsonl")["p95_ms"] is None


def test_the_log_folder_comes_from_the_environment(tmp_path):
    LR.LiveRetrieve.from_env({**ENV, LR.ENV_LOG: str(tmp_path / "sx3")}, transport=Fake()).query("a question")
    assert (tmp_path / "sx3" / LR.LOG_NAME).exists()


def test_an_expired_token_makes_no_request(tmp_path):
    f = Fake()
    lr = LR.LiveRetrieve.from_env({**ENV, LR.ENV_EXPIRES: "1"}, log_dir=tmp_path, transport=f)
    assert lr.query("a question") == [] and f.calls == []
    assert json.loads((tmp_path / LR.LOG_NAME).read_text().splitlines()[-1])["outcome"] == "expired"


# ---- the engine hooks: flag off or no session = zero requests and no import of the sx3 package


def _engine(monkeypatch, env):
    from livetips_m0 import engine as E
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    e = E.Engine.__new__(E.Engine)
    e._memory = lambda: None
    return e


def test_engine_without_environment_makes_no_request_and_imports_nothing(monkeypatch):
    for m in [m for m in sys.modules if m.endswith("sx3.live_retrieve")]:
        monkeypatch.delitem(sys.modules, m)
    e = _engine(monkeypatch, {})
    assert e._server_live() is None
    assert e._memory_passages("What is the renewal date?") == []
    assert not any(m.endswith("sx3.live_retrieve") for m in sys.modules)


def test_engine_uncovered_question_asks_the_server_in_the_background_and_a_repeat_hits_the_cache(monkeypatch, tmp_path):
    e = _engine(monkeypatch, ENV)
    f = Fake()
    e._srv_live, e._srv_cache = LR.LiveRetrieve.from_env(ENV, log_dir=tmp_path, transport=f), {}
    assert e._memory_passages("What did Emily say?") == []          # the tip is not held: first ask is in the background
    for t in [t for t in threading.enumerate() if t.name == "pacenote-server-live"]:
        t.join(5)
    assert len(f.calls) == 1
    got = e._memory_passages("what did  EMILY say?")
    assert got and got[0]["source"] == "server" and len(f.calls) == 1


def test_engine_falls_back_to_the_local_snippets_when_the_server_fails(monkeypatch, tmp_path):
    e = _engine(monkeypatch, ENV)
    e._srv_live, e._srv_cache = LR.LiveRetrieve.from_env(ENV, log_dir=tmp_path, transport=Fake(raises=NetworkError("URLError"))), {}
    e._project_snippets = lambda *a, **k: [{"src": "notes.md", "text": "local note"}]
    assert e._deep_snippets("anything") == [{"src": "notes.md", "text": "local note"}]
    e._project_snippets = lambda *a, **k: []
    assert e._deep_snippets("anything") == []
