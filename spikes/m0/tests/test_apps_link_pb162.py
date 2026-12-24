"""PB-162 T15 (docs/specs/PB-162-ai-routes-v1.md 4.1, 4.4, 5.3, 6.1, 6.2, 8.2): the executor's link to the server,
against a fake server of the T5 wire on 127.0.0.1 (the long poll of GET /v1/ai/executor, replies on POST).

Connect with the account's access token; one ask relayed end to end through the seal, the record and the gate; a local
ask during a fake call, preparation or Meeting Sheet build is executor_busy (a cloud ask still answers); switching off
closes the connection within 5 s; a dropped connection comes back with backoff; the queue of 5; the signed routes;
what the record or the run raises is a sealed answer of 6.2; usage.cost_usd is the ask's ledger sum; no key, token,
prompt or answer in a log line. Keys are made at run time, never written here."""
import base64
import json
import logging
import os
import queue
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from livetips_m0 import apps_crypto as ac
from livetips_m0 import apps_link as L
from livetips_m0 import apps_routes as AR
from livetips_m0 import apps_rules
from livetips_m0 import apps_seal as S
from livetips_m0 import routing as R
from livetips_m0.providers import Completion, Provider

MODEL = "claude-sonnet-5-5"
CANARY_Q = "canary-question-7f3a What should I ask Emily Clark?"
CANARY_A = "canary-answer-91be Ask Mike about the pilot."
ACCESS = "canary-access-token-4d1c"


def b64(x):
    return base64.b64encode(x).decode()


def _x25519():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
    sk = X25519PrivateKey.generate()
    return (sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()),
            sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def _ed25519():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
    sk = Ed25519PrivateKey.generate()
    return (sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()),
            sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


# --- the fake server of the T5 wire -------------------------------------------------------------------------------

class FakeServer:
    """GET /v1/ai/executor holds until an item is pushed or `wait` ends (204); POST /v1/ai/executor takes replies.
    `fail` lists how the next polls fail: 503 (a status) or "drop" (the connection closes with no answer)."""

    def __init__(self):
        self.items = queue.Queue()
        self.replies = queue.Queue()
        self.gets = []                     # (authorization, query) per poll
        self.fail = []
        self.polling = threading.Event()   # a poll is held open now
        self.disconnected = threading.Event()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _answer(self, code, obj=None):
                body = b"" if obj is None else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urlsplit(self.path)
                if u.path != "/v1/ai/executor":
                    return self._answer(404)
                fake.gets.append((self.headers.get("Authorization"), parse_qs(u.query)))
                if fake.fail:
                    f = fake.fail.pop(0)
                    if f == "drop":
                        self.close_connection = True
                        self.connection.shutdown(socket.SHUT_RDWR)
                        return
                    return self._answer(f, {"type": "x", "status": f})
                wait = float(parse_qs(u.query).get("wait", ["25"])[0])
                end = time.monotonic() + wait
                fake.polling.set()
                try:
                    while time.monotonic() < end:
                        try:
                            first = fake.items.get(timeout=0.05)
                        except queue.Empty:
                            r, _, _ = select.select([self.connection], [], [], 0)
                            if r and not self.connection.recv(1, socket.MSG_PEEK):
                                fake.disconnected.set()
                                self.close_connection = True
                                return
                            continue
                        batch = [first]
                        while True:
                            try:
                                batch.append(fake.items.get_nowait())
                            except queue.Empty:
                                break
                        return self._answer(200, {"items": batch})
                    return self._answer(204)
                finally:
                    fake.polling.clear()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                d = json.loads(self.rfile.read(n) or b"{}")
                for r in d.get("replies") or []:
                    fake.replies.put(r)
                self._answer(204)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def reply(self, timeout=10):
        return self.replies.get(timeout=timeout)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


# --- the executor's side ------------------------------------------------------------------------------------------

class Leg(Provider):
    def __init__(self, hold=None, text=CANARY_A, tokens=(40, 12)):
        self.calls, self.hold, self.text, self.tokens = 0, hold, text, tokens
        self.started = threading.Event()

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        return Completion(model=model, t_start=0.0, t_done=0.0, text=self.text, input_tokens=self.tokens[0],
                          output_tokens=self.tokens[1])


class FakeHost(L.Host):
    def __init__(self, tmp_path, chain=("local",), chosen="local", switches=None, caps=None, token=None):
        self.executor_id = "ex_01"
        self.platform = "macos"
        self.app_version = "0.36.1"
        self.state_dir = str(tmp_path)
        self.tz = "UTC"
        self.enc_sk, self.enc_pk = _x25519()
        self.sign_seed, self.sign_pk = _ed25519()
        self.secrets = {"tok_01": os.urandom(32)}
        self.keys = {t: ac.split_token_secret(s) for t, s in self.secrets.items()}
        self.legs = {r: Leg() for r in R.ROUTES}
        self.chain, self.chosen = list(chain), chosen
        self.switches = switches or {}
        self.caps = caps or {}
        self.tok = token if token is not None else {"routes": list(R.ROUTES), "app_ceiling": 0,
                                                     "apps_may_use_keys": False}
        self.raise_in_provider = False

    def enc_private_key(self):
        return self.enc_sk

    def signing_seed(self):
        return self.sign_seed

    no_request_key = False               # the app does not answer the request_key need

    def request_key(self, token_id):
        if self.no_request_key:
            raise L.NeedFailed("request_key")
        return self.keys[token_id][1] if token_id in self.keys else None

    def token(self, token_id):
        return dict(self.tok) if token_id in self.keys else None

    def plan_switches(self):
        return dict(self.switches)

    def ai(self):
        return {"cfg": {}, "model": MODEL, "chain": self.chain, "chosen_ask": self.chosen, "connected": self.chain,
                "local_model": "gemma4:26b", "caps": self.caps}

    def provider(self, req, recorder, gate):
        if self.raise_in_provider:
            raise RuntimeError(CANARY_Q)
        legs = {r: self.legs[r] for r in self.chain}
        return R.RoutedProvider("ask", self.chosen, legs, state=R.RouteState(os.path.join(self.state_dir, "ai-routes.json")),
                                chain=self.chain, recorder=recorder, gate=gate)


def rules():
    return apps_rules.load()


def client_request(host, crid="b3a0c1d2", content=CANARY_Q, issued_at=None):
    reply_sk, reply_pk = _x25519()
    d = {"token_id": "tok_01", "executor_id": "ex_01", "client_request_id": crid,
         "issued_at": issued_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reply_key": b64(reply_pk),
         "job": "ask", "messages": [{"role": "user", "content": content}], "max_output_tokens": 800,
         "fallback": {"mode": "free_only"}, "routes": None}
    d["proof"] = b64(S.request_proof(host.keys["tok_01"][1], d))
    sealed = ac.seal(json.dumps(d).encode(), host.enc_pk, "ask", "tok_01", "ex_01")
    return {"token_id": "tok_01", "executor_id": "ex_01", "sealed": b64(sealed), "stream": False}, reply_sk


def open_reply(frame, reply_sk):
    return json.loads(ac.open_sealed(base64.b64decode(frame["sealed"]), reply_sk, "result", "tok_01", "ex_01"))


class Running:
    def __init__(self, tmp_path, host=None, fake=None, sleep=None, poll_wait_s=2.0, **kw):
        self.fake = fake or FakeServer()
        self.host = host or FakeHost(tmp_path, **kw)
        self.access_asks = []

        def access(stale):
            self.access_asks.append(stale)
            return ACCESS
        self.transport = L.HttpTransport(self.fake.url, "ex_01", access, "0.36.1")
        self.link = L.Link(self.transport, L.Executor(self.host, rules()), rules(), poll_wait_s=poll_wait_s,
                           sleep=sleep)
        self.link.start()

    def ask(self, **kw):
        env, sk = client_request(self.host, **kw)
        rid = "req_" + os.urandom(4).hex()
        self.fake.items.put({"request_id": rid, "kind": "ask", "envelope": env})
        return rid, sk

    def close(self):
        self.link.stop()
        self.fake.close()


@pytest.fixture
def run(tmp_path):
    made = []

    def make(**kw):
        r = Running(tmp_path, **kw)
        made.append(r)
        return r
    yield make
    for r in made:
        r.close()


def until(fn, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


# --- connect ------------------------------------------------------------------------------------------------------

def test_the_link_connects_outbound_with_the_account_access_token(run):
    r = run()
    assert until(lambda: r.fake.gets)
    auth, query = r.fake.gets[0]
    assert auth == "Bearer " + ACCESS
    assert query["executor_id"] == ["ex_01"]
    assert until(lambda: r.link.up)


def test_the_transport_refuses_a_plain_http_server_that_is_not_local():
    with pytest.raises(ValueError):
        L.HttpTransport("http://pacenote.example.com", "ex_01", lambda s: ACCESS)


# --- one ask, end to end ------------------------------------------------------------------------------------------

def test_one_ask_is_relayed_end_to_end_and_sealed_to_its_reply_key(run, caplog, capsys, tmp_path):
    caplog.set_level(logging.DEBUG)
    r = run()
    rid, sk = r.ask()
    frame = r.fake.reply()
    assert frame["request_id"] == rid and frame["status"] == 200 and frame["clear"] is None
    out = open_reply(frame, sk)
    assert out["status"] == "answered" and out["answer"]["text"] == CANARY_A
    assert out["route"]["used"] == "local" and out["executor"]["id"] == "ex_01"
    assert out["limits"]["executor"]["id"] == "ex_01"          # the ask's limits are the routes object of 6.1
    assert out["usage"]["cost_usd"] == 0.0 and out["usage"]["billed"] is False
    assert r.host.legs["local"].calls == 1
    # the record holds no text
    rec = (tmp_path / "ai-asks.jsonl").read_text(encoding="utf-8")
    assert CANARY_Q not in rec and CANARY_A not in rec
    # the server holds the reply before the link logs that it sent it
    assert until(lambda: "reply sent (status 200)" in caplog.text)
    # AC7: no key, token, prompt or answer in a log line, on stdout or stderr
    seen = caplog.text + "".join(capsys.readouterr())
    for canary in (CANARY_Q, CANARY_A, ACCESS, "canary", b64(r.host.secrets["tok_01"]), b64(r.host.keys["tok_01"][0]),
                   b64(r.host.keys["tok_01"][1]), b64(r.host.enc_sk), b64(r.host.sign_seed)):
        assert canary not in seen


def test_a_refused_request_goes_back_in_clear_with_no_call(run):
    r = run()
    env, _ = client_request(r.host)
    env["token_id"] = "tok_99"
    r.fake.items.put({"request_id": "req_1", "kind": "ask", "envelope": env})
    frame = r.fake.reply()
    assert frame["status"] == 401 and frame["clear"]["type"] == "request_unauthenticated" and frame["sealed"] is None
    assert r.host.legs["local"].calls == 0


# --- busy during a call, a preparation or a Meeting Sheet build ---------------------------------------------------

@pytest.mark.parametrize("hold", ["call-active.json", "index-hold.json"])
def test_a_local_ask_while_the_app_holds_the_model_is_executor_busy(run, tmp_path, hold):
    (tmp_path / hold).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r = run()
    rid, sk = r.ask()
    frame = r.fake.reply()
    assert frame["status"] == 503 and frame["clear"] is None        # sealed: made after the seal, the proof, the skew
    out = open_reply(frame, sk)
    assert out["type"] == "executor_busy" and out["retry_after"] == 60
    assert [(a["route"], a["result"], a["reason"]) for a in out["attempts"]] == [("local", "refused", "executor_busy")]
    assert r.host.legs["local"].calls == 0


def test_a_cloud_ask_during_a_call_still_answers_and_leaves_the_local_model_alone(run, tmp_path):
    (tmp_path / "call-active.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r = run(chain=("code", "local"), chosen="code", switches={"code": True})
    rid, sk = r.ask()
    frame = r.fake.reply()
    out = open_reply(frame, sk)
    assert frame["status"] == 200 and out["route"]["used"] == "code"
    assert r.host.legs["code"].calls == 1 and r.host.legs["local"].calls == 0


def test_a_stale_call_file_is_not_busy(run, tmp_path):
    p = tmp_path / "call-active.json"
    p.write_text("{}", encoding="utf-8")
    old = time.time() - 7 * 3600
    os.utime(p, (old, old))
    r = run()
    _, sk = r.ask()
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"


# --- switch off -------------------------------------------------------------------------------------------------

def test_switching_off_closes_the_connection_within_5_seconds(run):
    r = run(poll_wait_s=25.0)            # the server holds the poll for 25 s
    assert r.fake.polling.wait(10)
    t0 = time.monotonic()
    assert r.link.stop() is True
    assert time.monotonic() - t0 < L.STOP_WITHIN_S
    assert r.fake.disconnected.wait(L.STOP_WITHIN_S)
    n = len(r.fake.gets)
    time.sleep(0.3)
    assert len(r.fake.gets) == n         # no new poll after the stop


# --- reconnect with backoff ---------------------------------------------------------------------------------------

def test_a_dropped_connection_comes_back_with_backoff(run):
    fake = FakeServer()
    fake.fail = ["drop", 503, "drop", 502]
    waits = []
    r = run(fake=fake, sleep=waits.append)
    assert until(lambda: r.link.up)
    assert waits == [1, 2, 4, 8] and r.link.backoffs == [1, 2, 4, 8]
    _, sk = r.ask()
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"


def test_a_401_asks_for_a_fresh_access_token_once(run):
    fake = FakeServer()
    fake.fail = [401]
    r = run(fake=fake, sleep=lambda s: None)
    assert until(lambda: r.link.up)
    assert r.access_asks[:2] == [False, True]


def test_the_backoff_stops_growing_at_60_seconds(run):
    fake = FakeServer()
    fake.fail = [503] * 9
    waits = []
    r = run(fake=fake, sleep=waits.append)
    assert until(lambda: r.link.up)
    assert waits == [1, 2, 4, 8, 16, 30, 60, 60, 60]


# --- one ask at a time, a queue of 5 ------------------------------------------------------------------------------

def test_one_ask_runs_at_a_time_with_a_queue_of_5(run):
    r = run()
    leg = r.host.legs["local"]
    leg.hold = threading.Event()
    first, _ = r.ask(crid="c0")
    assert leg.started.wait(10)
    sks = {}
    for i in range(1, 7):                # 5 fit in the queue, the 6th does not
        rid, sk = r.ask(crid="c%d" % i)
        sks[rid] = sk
    busy = r.fake.reply()
    assert busy["status"] == 503 and open_reply(busy, sks[busy["request_id"]])["type"] == "executor_busy"
    assert leg.calls == 1                # still one at a time
    leg.hold.set()
    done = [r.fake.reply() for _ in range(6)]
    assert sorted(f["status"] for f in done) == [200] * 6
    assert leg.calls == 6


# --- GET /v1/ai/routes ---------------------------------------------------------------------------------------------

def test_the_routes_are_answered_signed_for_the_token(run, tmp_path):
    r = run()
    r.fake.items.put({"request_id": "req_r", "kind": "routes", "token_id": "tok_01"})
    frame = r.fake.reply()
    assert frame["status"] == 200
    body = AR.verify_routes(frame["routes"], r.host.sign_pk, "tok_01", "ex_01")
    assert body is not None and body["executor"]["busy"] is None
    assert [x["route"] for x in body["routes"]][0] == "local"
    (tmp_path / "call-active.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r.fake.items.put({"request_id": "req_r2", "kind": "routes", "token_id": "tok_01"})
    body = AR.verify_routes(r.fake.reply()["routes"], r.host.sign_pk, "tok_01", "ex_01")
    assert body["executor"]["busy"] == "call"


def test_the_routes_of_a_token_the_executor_did_not_make_are_unauthenticated(run):
    r = run()
    r.fake.items.put({"request_id": "req_r", "kind": "routes", "token_id": "tok_99"})
    frame = r.fake.reply()
    assert frame["status"] == 401 and frame["clear"]["type"] == "request_unauthenticated" and "routes" not in frame


# --- what handle or the record raises -----------------------------------------------------------------------------

def test_a_run_that_raises_is_the_sealed_ask_outcome_unknown_of_its_retries(run, caplog):
    caplog.set_level(logging.DEBUG)
    r = run()
    r.host.raise_in_provider = True
    _, sk = r.ask()
    frame = r.fake.reply()
    out = open_reply(frame, sk)
    assert frame["status"] == 409 and out["type"] == "ask_outcome_unknown" and out["billed_possible"] is False
    _, sk2 = r.ask()                     # its retry gets the same row
    assert open_reply(r.fake.reply(), sk2)["type"] == "ask_outcome_unknown"
    assert CANARY_Q not in caplog.text


def test_an_ask_record_that_cannot_be_written_is_executor_busy_with_no_call(run, tmp_path):
    (tmp_path / "ai-asks.jsonl").mkdir()
    r = run()
    _, sk = r.ask()
    frame = r.fake.reply()
    assert frame["status"] == 503 and open_reply(frame, sk)["type"] == "executor_busy"
    assert r.host.legs["local"].calls == 0


# --- usage.cost_usd ------------------------------------------------------------------------------------------------

def test_usage_cost_usd_is_the_sum_of_the_asks_ledger_rows(run, tmp_path):
    r = run(chain=("api",), chosen="api", caps={"claude": {"monthly_usd": 50.0, "alert_percent": 80}},
            token={"routes": ["api"], "app_ceiling": 5.0, "apps_may_use_keys": False})
    r.host.legs["api"].tokens = (1200, 300)
    _, sk = r.ask()
    out = open_reply(r.fake.reply(), sk)
    assert out["status"] == "answered" and out["usage"]["billed"] is True
    rows = [json.loads(x) for x in (tmp_path / "spend-ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = [x for x in rows if x.get("job") == "ask"]
    assert len(rows) == 1 and rows[0]["usd"] > 0
    assert out["usage"]["cost_usd"] == pytest.approx(rows[0]["usd"])


# --- the pipes (`serve`) -------------------------------------------------------------------------------------------

class _Pipe:
    """A blocking line pipe for serve(): the test writes lines, serve reads them."""

    def __init__(self):
        self.q = queue.Queue()

    def put(self, o):
        self.q.put(json.dumps(o) + "\n")

    def readline(self):
        return self.q.get()


class _Out:
    def __init__(self):
        self.lines = queue.Queue()

    def write(self, s):
        for x in s.splitlines():
            if x.strip():
                self.lines.put(json.loads(x))

    def flush(self):
        pass


def test_serve_asks_the_app_for_the_access_token_and_stops_on_its_word(tmp_path):
    fake = FakeServer()
    inp, out = _Pipe(), _Out()
    inp.put({"server_url": fake.url, "executor_id": "ex_01", "state_dir": str(tmp_path), "platform": "macos",
             "app_version": "0.36.1", "poll_wait_s": 1})
    done = {}
    t = threading.Thread(target=lambda: done.setdefault("rc", L.serve(inp, out)), daemon=True)
    t.start()
    need = out.lines.get(timeout=10)
    assert need == {"need": "access", "stale": False}
    inp.put({"access_token": ACCESS, "for": 840})
    assert out.lines.get(timeout=10) == {"event": "up"}
    assert until(lambda: fake.gets) and fake.gets[0][0] == "Bearer " + ACCESS
    t0 = time.monotonic()
    inp.put({"stop": True})
    t.join(L.STOP_WITHIN_S + 1)
    assert not t.is_alive() and done["rc"] == 0
    assert time.monotonic() - t0 < L.STOP_WITHIN_S + 0.5
    fake.close()


def test_serve_refuses_a_start_without_an_executor(tmp_path):
    inp, out = _Pipe(), _Out()
    inp.put({"server_url": "https://x"})
    assert L.serve(inp, out) == 2
    assert out.lines.get(timeout=1)["event"] == "stopped"


# --- review of the build step ---------------------------------------------------------------------------------------

class OutLeg(Leg):
    """A plan route that is signed out; while it is called, a call starts (the hold file appears)."""

    def __init__(self, start_call):
        super().__init__()
        self.start_call = start_call

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        self.start_call()
        return Completion(model=model, t_start=0.0, t_done=0.0, text="", error="not logged in")


def test_a_call_that_starts_during_the_ask_makes_the_local_step_executor_busy(run, tmp_path):
    r = run(chain=("codex", "local"), chosen="codex", switches={"codex": True})
    r.host.legs["codex"] = OutLeg(lambda: (tmp_path / "call-active.json").write_text(
        json.dumps({"pid": os.getpid()}), encoding="utf-8"))
    _, sk = r.ask()
    frame = r.fake.reply()
    out = open_reply(frame, sk)
    assert frame["status"] == 503 and out["type"] == "executor_busy"
    assert [(a["route"], a["result"]) for a in out["attempts"]] == [("codex", "out"), ("local", "refused")]
    assert r.host.legs["local"].calls == 0


def test_a_token_whose_settings_have_no_route_list_may_use_no_route(run):
    r = run(token={"app_ceiling": 0})
    _, sk = r.ask()
    out = open_reply(r.fake.reply(), sk)
    assert out.get("status") != "answered" and r.host.legs["local"].calls == 0


def test_a_need_the_app_does_not_answer_stops_the_link_and_a_late_answer_is_never_misread(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "NEED_WAIT_S", 0.2)
    inp, out = _Pipe(), _Out()
    host = L.PipeHost({"executor_id": "ex_01", "state_dir": str(tmp_path)}, inp, out)
    threading.Thread(target=host.reader, daemon=True).start()
    with pytest.raises(L.NeedFailed):
        host.request_key("tok_01")
    assert out.lines.get(timeout=1) == {"need": "request_key", "token_id": "tok_01"}
    assert host.stop_asked.is_set()
    inp.put({"request_key": b64(b"k" * 32)})          # the late answer of the first need
    with pytest.raises(L.NeedFailed):
        host.token("tok_01")                           # never read as this need's answer
    assert out.lines.empty()


def test_a_request_key_the_app_does_not_give_is_no_verdict_and_nothing_is_sent(run):
    r = run()
    r.host.no_request_key = True
    r.ask()
    with pytest.raises(queue.Empty):
        r.fake.reply(timeout=1.0)        # never a clear request_unauthenticated for a key the app did not give
    assert r.host.legs["local"].calls == 0


def test_token_settings_the_app_does_not_give_are_a_retryable_executor_busy(run):
    r = run()
    real = r.host.token

    def no_token(token_id):
        raise L.NeedFailed("token")
    r.host.token = no_token
    _, sk = r.ask(crid="same")
    frame = r.fake.reply()
    assert frame["status"] == 503 and open_reply(frame, sk)["type"] == "executor_busy"
    r.host.token = real
    _, sk2 = r.ask(crid="same")          # the same id is not burned: no started line was written
    assert open_reply(r.fake.reply(), sk2)["status"] == "answered"
    assert r.host.legs["local"].calls == 1


def test_a_need_answered_without_its_field_is_not_an_empty_answer(tmp_path):
    inp, out = _Pipe(), _Out()
    host = L.PipeHost({"executor_id": "ex_01", "state_dir": str(tmp_path)}, inp, out)
    threading.Thread(target=host.reader, daemon=True).start()
    inp.put({})
    with pytest.raises(L.NeedFailed):
        host.ai()
    inp.put({"token": None})
    assert host.token("tok_01") is None
