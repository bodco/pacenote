"""PB-162 T15 (docs/specs/PB-162-ai-routes-v1.md 4.1, 4.4, 5.3, 6.1, 6.2, 8.2): the executor's link to the server,
against a fake server of the T5 wire on 127.0.0.1: one WebSocket on GET /v1/ai/executor with the JSON text frames of
the server's openapi/v1-ai.yaml (hello, ask, routes, revoked, cancel, pong; result, problem, routes, status, ping) and
its close codes (4401, 4403, 4409). The fake refuses an unmasked client frame, as a real server does.

Connect with the account's access token; one ask relayed end to end through the seal, the record and the gate; a local
ask during a fake call, preparation or Meeting Sheet build is executor_busy (a cloud ask still answers); switching off
closes the socket within 5 s; a dropped socket comes back with backoff; the queue of 5; the signed routes; revoked,
cancel, ping and pong; what the record or the run raises is a sealed answer of 6.2; usage.cost_usd is the ask's ledger
sum; no key, token, proof, prompt or answer in a log line. Keys are made at run time, never written here."""
import base64
import json
import logging
import os
import queue
import re
import socket
import struct
import threading
import time
from datetime import datetime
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
PROOF = "canary-cancel-proof-5e2b"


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

REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")           # the server's relay.py: a frame that fails is closed 1008
BUSY = re.compile(r"^[a-z_]{1,32}$")


def malformed(frame):
    """Why the server (relay._handle, accept_routes) would close the socket with 1008 for this frame, else None."""
    t = frame.get("type")
    rid = frame.get("request_id")
    rid_ok = isinstance(rid, str) and bool(REQUEST_ID.match(rid))
    if t == "status":
        busy = frame.get("busy")
        return None if busy is None or (isinstance(busy, str) and BUSY.match(busy)) else "busy"
    if t == "result":
        st = frame.get("outer_status")
        ok = rid_ok and isinstance(st, int) and not isinstance(st, bool) and 100 <= st <= 599
        return None if ok and isinstance(frame.get("sealed"), str) else "result"
    if t == "problem":
        when = frame.get("executor_time")
        ok = rid_ok and isinstance(frame.get("problem"), str) and (when is None or isinstance(when, str))
        return None if ok else "problem"
    if t == "routes":
        text = frame.get("body")
        if not rid_ok or not isinstance(text, str) or len(text.encode()) > 64 * 1024:
            return "routes"
        try:
            body = json.loads(text)
        except ValueError:
            return "routes"
        ok = isinstance(body, dict) and isinstance(body.get("as_of"), str) and isinstance(body.get("signature"), str)
        return None if ok else "routes"
    return None


class FakeConn:
    """One accepted socket on the server side: frames to the executor are unmasked, frames from it must be masked."""

    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()
        self.buf = b""
        self.pongs = queue.Queue()

    def raw(self, data):
        with self.lock:
            self.sock.sendall(data)

    def send(self, frame):
        self.raw(L.ws_frame(0x1, json.dumps(frame).encode(), None))

    def send_fragmented(self, frame, cut):
        data = json.dumps(frame).encode()
        first = bytes([0x01, 126]) + struct.pack(">H", cut) + data[:cut] if cut >= 126 else None
        assert first is not None
        rest = data[cut:]
        n = len(rest)
        head = bytes([0x80, 126]) + struct.pack(">H", n) if n < 65536 else bytes([0x80, 127]) + struct.pack(">Q", n)
        self.raw(first + head + rest)

    def ping(self, payload):
        self.raw(L.ws_frame(0x9, payload, None))

    def close(self, code):
        try:
            self.raw(L.ws_frame(0x8, struct.pack(">H", code), None))
        except OSError:
            pass

    def read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


class FakeServer:
    """The server's /v1/ai/executor. `plan` lists how the next connects go: None (accepted), an HTTP status (refused
    before the upgrade), "drop" (the TCP connection closes with no answer), ("close", code) (accepted, then closed).
    `frames` holds what the executor sent (result, problem, routes); `statuses` its status frames; `pings` its pings."""

    def __init__(self):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.url = "http://127.0.0.1:%d" % self.srv.getsockname()[1]
        self.plan = []
        self.gets = []                     # (authorization, query) per connect
        self.frames = queue.Queue()
        self.statuses = queue.Queue()
        self.pings = 0
        self.bad = []                      # protocol faults of the client (an unmasked frame)
        self.conn = None
        self.connected = threading.Event()
        self.disconnected = threading.Event()
        self.close_frames = []
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._closed:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = c.recv(4096)
            if not chunk:
                c.close()
                return
            data += chunk
        top, rest = data.split(b"\r\n\r\n", 1)
        lines = top.decode("latin-1").split("\r\n")
        target = lines[0].split(" ")[1]
        h = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            h[k.strip().lower()] = v.strip()
        u = urlsplit(target)
        self.gets.append((h.get("authorization"), parse_qs(u.query)))
        f = self.plan.pop(0) if self.plan else None
        if u.path != "/v1/ai/executor" or h.get("upgrade", "").lower() != "websocket":
            f = 404
        if f == "drop":
            c.shutdown(socket.SHUT_RDWR)
            c.close()
            return
        if isinstance(f, int):
            c.sendall(("HTTP/1.1 %d No\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % f).encode())
            c.close()
            return
        accept = L.ws_accept(h["sec-websocket-key"])
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
        conn = FakeConn(c)
        conn.buf = rest
        if isinstance(f, tuple) and f[0] == "close":
            conn.close(f[1])
            time.sleep(0.2)
            c.close()
            return
        conn.send({"type": "hello", "executor_id": "ex_01", "server_time": "2026-12-24T10:00:00+00:00"})
        self.conn = conn
        self.disconnected.clear()
        self.connected.set()
        try:
            self._read(conn)
        except (EOFError, OSError):
            pass
        finally:
            self.disconnected.set()
            try:
                c.close()
            except OSError:
                pass

    def _read(self, conn):
        while True:
            b0, b1 = conn.read(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", conn.read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", conn.read(8))[0]
            if not b1 & 0x80:
                self.bad.append("unmasked")
                conn.close(1002)
                return
            mask = conn.read(4)
            payload = L.ws_mask(conn.read(n), mask)
            if op == 0x8:
                self.close_frames.append(struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else None)
                return
            if op == 0xA:
                conn.pongs.put(payload)
                continue
            if op != 0x1:
                self.bad.append("opcode %d" % op)
                return
            frame = json.loads(payload)
            why = malformed(frame) if isinstance(frame, dict) else "not an object"
            if why is not None:
                self.bad.append(why)
                conn.close(1008)
                return
            t = frame.get("type")
            if t == "ping":
                self.pings += 1
                conn.send({"type": "pong"})
            elif t == "status":
                self.statuses.put(frame)
            else:
                self.frames.put(frame)

    def push(self, frame):
        assert self.connected.wait(10)
        self.conn.send(frame)

    def reply(self, timeout=10):
        return self.frames.get(timeout=timeout)

    def close(self):
        self._closed = True
        try:
            self.srv.close()
        except OSError:
            pass
        if self.conn is not None:
            try:
                self.conn.sock.close()
            except OSError:
                pass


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
        self.ai_asks = 0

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
        self.ai_asks += 1
        return {"cfg": {}, "model": MODEL, "chain": self.chain, "chosen_ask": self.chosen, "connected": self.chain,
                "local_model": "gemma4:26b", "caps": self.caps}

    def provider(self, req, recorder, gate, ai):
        assert ai["model"] == MODEL           # the settings asked before the started line, not asked again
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
    return b64(sealed), reply_sk


def open_reply(frame, reply_sk):
    assert frame["type"] == "result", frame
    return json.loads(ac.open_sealed(base64.b64decode(frame["sealed"]), reply_sk, "result", "tok_01", "ex_01"))


class Running:
    def __init__(self, tmp_path, host=None, fake=None, sleep=None, ping_every_s=25.0, **kw):
        self.fake = fake or FakeServer()
        self.host = host or FakeHost(tmp_path, **kw)
        self.access_asks = []
        self.events = []

        def access(stale):
            self.access_asks.append(stale)
            return ACCESS
        self.transport = L.WsTransport(self.fake.url, "ex_01", access, "0.36.1")
        self.link = L.Link(self.transport, L.Executor(self.host, rules()), rules(), sleep=sleep,
                           on_event=self.events.append, ping_every_s=ping_every_s, status_every_s=0.05)
        self.link.start()

    def ask_frame(self, token_id="tok_01", **kw):
        sealed, sk = client_request(self.host, **kw)
        rid = "req_" + os.urandom(4).hex()
        return {"type": "ask", "request_id": rid, "token_id": token_id, "sealed": sealed}, sk

    def ask(self, **kw):
        f, sk = self.ask_frame(**kw)
        self.fake.push(f)
        return f["request_id"], sk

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
    for r in made:
        assert r.fake.bad == []          # never a frame the server would close the socket for


def until(fn, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


# --- RFC 6455 known values (so the client and the fake cannot share a bug) ----------------------------------------

def test_the_websocket_accept_key_and_a_masked_frame_match_rfc_6455():
    assert L.ws_accept("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
    assert L.ws_frame(0x1, b"Hello", bytes.fromhex("37fa213d")) == bytes.fromhex("818537fa213d7f9f4d5158")
    assert L.ws_frame(0x1, b"Hello", None) == bytes.fromhex("810548656c6c6f")
    assert L.ws_frame(0x2, b"x" * 256, None)[:4] == bytes.fromhex("827e0100")
    assert L.ws_frame(0x2, b"x" * 65536, None)[:10] == bytes.fromhex("827f0000000000010000")


# --- connect ------------------------------------------------------------------------------------------------------

def test_the_link_opens_one_websocket_with_the_account_access_token(run):
    r = run()
    assert until(lambda: r.link.up)
    auth, query = r.fake.gets[0]
    assert auth == "Bearer " + ACCESS
    assert query["executor_id"] == ["ex_01"]
    assert len(r.fake.gets) == 1 and r.fake.bad == []
    assert r.fake.statuses.get(timeout=5) == {"type": "status", "busy": None}   # said once after hello


def test_the_transport_refuses_a_plain_server_that_is_not_local():
    for url in ("http://pacenote.example.com", "ws://pacenote.example.com", ""):
        with pytest.raises(ValueError):
            L.WsTransport(url, "ex_01", lambda s: ACCESS)


# --- one ask, end to end ------------------------------------------------------------------------------------------

def test_one_ask_is_relayed_end_to_end_and_sealed_to_its_reply_key(run, caplog, capsys, tmp_path):
    caplog.set_level(logging.DEBUG)
    r = run()
    rid, sk = r.ask()
    frame = r.fake.reply()
    assert frame["request_id"] == rid and frame["outer_status"] == 200 and set(frame) == {"type", "request_id",
                                                                                         "outer_status", "sealed"}
    out = open_reply(frame, sk)
    assert out["status"] == "answered" and out["answer"]["text"] == CANARY_A
    assert out["route"]["used"] == "local" and out["executor"]["id"] == "ex_01"
    assert out["limits"]["executor"]["id"] == "ex_01"          # the ask's limits are the routes object of 6.1
    assert out["usage"]["cost_usd"] == 0.0 and out["usage"]["billed"] is False
    assert r.host.legs["local"].calls == 1
    assert r.host.ai_asks == 1                                  # the AI settings are asked once per ask
    rec = (tmp_path / "ai-asks.jsonl").read_text(encoding="utf-8")
    assert CANARY_Q not in rec and CANARY_A not in rec
    assert until(lambda: "reply sent (status 200)" in caplog.text)
    seen = caplog.text + "".join(capsys.readouterr())
    for canary in (CANARY_Q, CANARY_A, ACCESS, "canary", b64(r.host.secrets["tok_01"]), b64(r.host.keys["tok_01"][0]),
                   b64(r.host.keys["tok_01"][1]), b64(r.host.enc_sk), b64(r.host.sign_seed)):
        assert canary not in seen


def test_a_large_ask_arrives_whole_over_a_64_bit_length(run):
    r = run()
    rid, sk = r.ask(content="Mike " * 11000)                    # about 55,000 characters: a frame over 64 KiB
    out = open_reply(r.fake.reply(), sk)
    assert out["status"] == "answered"


def test_a_fragmented_ask_frame_is_put_together(run):
    r = run()
    f, sk = r.ask_frame()
    assert r.fake.connected.wait(10)
    r.fake.conn.send_fragmented(f, 300)
    out = open_reply(r.fake.reply(), sk)
    assert out["status"] == "answered"


def test_a_refused_request_goes_back_as_a_clear_problem_with_no_call(run):
    r = run()
    f, _ = r.ask_frame(token_id="tok_99")
    r.fake.push(f)
    frame = r.fake.reply()
    assert frame == {"type": "problem", "request_id": f["request_id"], "problem": "request_unauthenticated"}
    assert r.host.legs["local"].calls == 0


def test_an_expired_request_says_the_executor_time_with_an_offset(run):
    r = run()
    rid, _ = r.ask(issued_at="2026-01-01T00:00:00Z")
    frame = r.fake.reply()
    assert frame["type"] == "problem" and frame["problem"] == "request_expired"
    assert datetime.fromisoformat(frame["executor_time"]).tzinfo is not None
    assert frame["executor_time"].endswith("+00:00")


# --- busy during a call, a preparation or a Meeting Sheet build ---------------------------------------------------

@pytest.mark.parametrize("hold", ["call-active.json", "index-hold.json"])
def test_a_local_ask_while_the_app_holds_the_model_is_executor_busy(run, tmp_path, hold):
    (tmp_path / hold).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r = run()
    rid, sk = r.ask()
    frame = r.fake.reply()
    assert frame["outer_status"] == 503                         # sealed: made after the seal, the proof, the skew
    out = open_reply(frame, sk)
    assert out["type"] == "executor_busy" and out["retry_after"] == 60
    assert [(a["route"], a["result"], a["reason"]) for a in out["attempts"]] == [("local", "refused", "executor_busy")]
    assert r.host.legs["local"].calls == 0


def test_the_server_is_told_the_busy_word_when_it_changes(run, tmp_path):
    p = tmp_path / "call-active.json"
    p.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r = run()
    assert r.fake.statuses.get(timeout=5) == {"type": "status", "busy": "call"}
    p.unlink()
    assert r.fake.statuses.get(timeout=5) == {"type": "status", "busy": None}
    time.sleep(0.3)
    assert r.fake.statuses.empty()                              # only when it changes


def test_a_cloud_ask_during_a_call_still_answers_and_leaves_the_local_model_alone(run, tmp_path):
    (tmp_path / "call-active.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r = run(chain=("code", "local"), chosen="code", switches={"code": True})
    rid, sk = r.ask()
    frame = r.fake.reply()
    out = open_reply(frame, sk)
    assert frame["outer_status"] == 200 and out["route"]["used"] == "code"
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

def test_switching_off_closes_the_socket_within_5_seconds(run):
    r = run()
    assert until(lambda: r.link.up)
    t0 = time.monotonic()
    assert r.link.stop() is True
    assert time.monotonic() - t0 < L.STOP_WITHIN_S
    assert r.fake.disconnected.wait(L.STOP_WITHIN_S)
    assert r.fake.close_frames == [1000]                        # a clean close, not a dropped socket
    n = len(r.fake.gets)
    time.sleep(0.3)
    assert len(r.fake.gets) == n                                # no reconnect after the stop


@pytest.mark.parametrize("code,why", [(4403, "consent_revoked"), (4409, "replaced")])
def test_the_server_closing_for_the_switch_or_a_newer_socket_stops_the_link(run, code, why):
    r = run(sleep=lambda s: None)
    assert until(lambda: r.link.up) and r.fake.connected.wait(10)  # the fake has marked the connection it closes
    r.fake.conn.close(code)
    assert until(lambda: r.link.stopped)
    assert r.link.why_stopped == why and {"event": "stopped", "why": why} in r.events
    time.sleep(0.3)
    assert len(r.fake.gets) == 1                                # never a reconnect that fights it


def test_a_switch_that_is_off_at_connect_stops_the_link(run):
    fake = FakeServer()
    fake.plan = [("close", 4403)]
    r = run(fake=fake, sleep=lambda s: None)
    assert until(lambda: r.link.stopped)
    assert r.link.why_stopped == "consent_revoked" and not r.link.up and len(fake.gets) == 1


def test_a_signed_out_close_asks_for_a_fresh_access_token(run):
    waits = []
    r = run(sleep=waits.append)
    # the link is up on the hello, a moment before the fake marks the connection: wait for both, or the clear below
    # can come first and the first connection would count as the reconnect
    assert until(lambda: r.link.up) and r.fake.connected.wait(10)
    r.fake.connected.clear()
    r.fake.conn.close(4401)
    assert r.fake.connected.wait(10) and until(lambda: r.link.up)
    assert waits == [1] and r.access_asks == [False, True]


# --- reconnect with backoff ---------------------------------------------------------------------------------------

def test_a_dropped_connection_comes_back_with_backoff(run):
    fake = FakeServer()
    fake.plan = ["drop", 503, "drop", 502]
    waits = []
    r = run(fake=fake, sleep=waits.append)
    assert until(lambda: r.link.up)
    assert waits == [1, 2, 4, 8] and r.link.backoffs == [1, 2, 4, 8]
    _, sk = r.ask()
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"


def test_a_socket_dropped_after_hello_reconnects(run):
    waits = []
    r = run(sleep=waits.append)
    assert until(lambda: r.link.up) and r.fake.connected.wait(10)  # as above: the fake has marked the first connection
    r.fake.connected.clear()
    r.fake.conn.sock.shutdown(socket.SHUT_RDWR)
    assert r.fake.connected.wait(10)
    assert until(lambda: r.link.up) and waits == [1] and len(r.fake.gets) == 2
    _, sk = r.ask()
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"


def test_a_refused_upgrade_asks_for_a_fresh_access_token_once(run):
    fake = FakeServer()
    fake.plan = [403]
    waits = []
    r = run(fake=fake, sleep=waits.append)
    assert until(lambda: r.link.up)
    assert r.access_asks[:2] == [False, True] and waits == []


def test_the_backoff_stops_growing_at_60_seconds(run):
    fake = FakeServer()
    fake.plan = [503] * 9
    waits = []
    r = run(fake=fake, sleep=waits.append)
    assert until(lambda: r.link.up)
    assert waits == [1, 2, 4, 8, 16, 30, 60, 60, 60]


# --- ping and pong ------------------------------------------------------------------------------------------------

def test_the_link_pings_and_answers_a_protocol_ping(run):
    r = run(ping_every_s=0.2)
    assert until(lambda: r.link.up)
    assert until(lambda: r.fake.pings >= 2)                     # app-level pings; the server's pongs are taken
    r.fake.conn.ping(b"are-you-there")
    assert r.fake.conn.pongs.get(timeout=5) == b"are-you-there"
    assert r.fake.bad == [] and r.link.up and len(r.fake.gets) == 1


# --- one ask at a time, a queue of 5 ------------------------------------------------------------------------------

def test_one_ask_runs_at_a_time_with_a_queue_of_5(run):
    r = run()
    leg = r.host.legs["local"]
    leg.hold = threading.Event()
    r.ask(crid="c0")
    assert leg.started.wait(10)
    sks = {}
    for i in range(1, 7):                # 5 fit in the queue, the 6th does not
        rid, sk = r.ask(crid="c%d" % i)
        sks[rid] = sk
    busy = r.fake.reply()
    assert busy["outer_status"] == 503 and open_reply(busy, sks[busy["request_id"]])["type"] == "executor_busy"
    assert leg.calls == 1                # still one at a time
    leg.hold.set()
    done = [r.fake.reply() for _ in range(6)]
    assert sorted(f["outer_status"] for f in done) == [200] * 6
    assert leg.calls == 6


# --- revoked and cancel -------------------------------------------------------------------------------------------

def test_a_revoked_token_is_refused_and_the_app_is_told(run):
    r = run()
    assert until(lambda: r.link.up)
    r.fake.push({"type": "revoked", "token_id": "tok_01"})
    assert until(lambda: {"event": "revoked", "token_id": "tok_01"} in r.events)
    f, _ = r.ask_frame()
    r.fake.push(f)
    assert r.fake.reply() == {"type": "problem", "request_id": f["request_id"], "problem": "request_unauthenticated"}
    r.fake.push({"type": "routes", "request_id": "req_r", "token_id": "tok_01"})
    with pytest.raises(queue.Empty):
        r.fake.reply(timeout=0.5)        # no routes for a revoked token
    assert r.host.legs["local"].calls == 0


def test_a_queued_ask_of_a_token_revoked_meanwhile_does_not_run(run):
    r = run()
    leg = r.host.legs["local"]
    leg.hold = threading.Event()
    r.ask(crid="c0")
    assert leg.started.wait(10)
    r.ask(crid="c1")                     # waits in the queue
    time.sleep(0.2)
    r.fake.push({"type": "revoked", "token_id": "tok_01"})
    assert until(lambda: "tok_01" in r.link.executor.revoked)
    leg.hold.set()
    assert r.fake.reply()["outer_status"] == 200
    time.sleep(0.3)
    assert leg.calls == 1 and r.fake.frames.empty()


def test_a_cancel_is_not_acted_on_and_its_proof_is_never_logged(run, caplog):
    caplog.set_level(logging.DEBUG)
    r = run()
    leg = r.host.legs["local"]
    leg.hold = threading.Event()
    rid, sk = r.ask()
    assert leg.started.wait(10)
    r.fake.push({"type": "cancel", "request_id": rid, "token_id": "tok_01", "proof": PROOF})
    time.sleep(0.2)
    leg.hold.set()
    frame = r.fake.reply()
    assert frame["request_id"] == rid and open_reply(frame, sk)["status"] == "answered"
    assert r.link.up and PROOF not in caplog.text


def test_an_unknown_frame_type_is_ignored(run):
    r = run()
    r.fake.push({"type": "something_new", "x": 1})
    _, sk = r.ask()
    assert open_reply(r.fake.reply(), sk)["status"] == "answered" and len(r.fake.gets) == 1


# --- GET /v1/ai/routes ---------------------------------------------------------------------------------------------

def test_the_routes_are_answered_signed_for_the_token(run, tmp_path):
    r = run()
    r.fake.push({"type": "routes", "request_id": "req_r", "token_id": "tok_01"})
    frame = r.fake.reply()
    assert frame["type"] == "routes" and frame["request_id"] == "req_r" and isinstance(frame["body"], str)
    body = AR.verify_routes(json.loads(frame["body"]), r.host.sign_pk, "tok_01", "ex_01")
    assert body is not None and body["executor"]["busy"] is None
    assert [x["route"] for x in body["routes"]][0] == "local"
    (tmp_path / "call-active.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    r.fake.push({"type": "routes", "request_id": "req_r2", "token_id": "tok_01"})
    body = AR.verify_routes(json.loads(r.fake.reply()["body"]), r.host.sign_pk, "tok_01", "ex_01")
    assert body["executor"]["busy"] == "call"


@pytest.mark.parametrize("token_id", ["tok_99", "", None])
def test_routes_for_a_token_the_executor_did_not_make_send_nothing(run, token_id):
    r = run()
    r.fake.push({"type": "routes", "request_id": "req_r", "token_id": token_id})
    with pytest.raises(queue.Empty):
        r.fake.reply(timeout=0.5)        # the server takes only a signed body; it answers executor_offline itself
    assert r.link.up and len(r.fake.gets) == 1


# --- what handle or the record raises -----------------------------------------------------------------------------

def test_a_run_that_raises_is_the_sealed_ask_outcome_unknown_of_its_retries(run, caplog):
    caplog.set_level(logging.DEBUG)
    r = run()
    r.host.raise_in_provider = True
    _, sk = r.ask()
    frame = r.fake.reply()
    out = open_reply(frame, sk)
    assert frame["outer_status"] == 409 and out["type"] == "ask_outcome_unknown" and out["billed_possible"] is False
    _, sk2 = r.ask()                     # its retry gets the same row
    assert open_reply(r.fake.reply(), sk2)["type"] == "ask_outcome_unknown"
    assert CANARY_Q not in caplog.text


def test_an_ask_record_that_cannot_be_written_is_executor_busy_with_no_call(run, tmp_path):
    (tmp_path / "ai-asks.jsonl").mkdir()
    r = run()
    _, sk = r.ask()
    frame = r.fake.reply()
    assert frame["outer_status"] == 503 and open_reply(frame, sk)["type"] == "executor_busy"
    assert r.host.legs["local"].calls == 0


def test_the_worker_lives_on_when_sealing_the_busy_answer_raises(run, monkeypatch):
    r = run()
    seal = r.link.executor.seal

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(seal, "answer", boom)
    monkeypatch.setattr(seal, "busy", boom)
    r.ask(crid="c0")
    time.sleep(0.3)
    monkeypatch.undo()
    _, sk = r.ask(crid="c1")
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"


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
             "app_version": "0.36.1"})
    done = {}
    t = threading.Thread(target=lambda: done.setdefault("rc", L.serve(inp, out)), daemon=True)
    t.start()
    need = out.lines.get(timeout=10)
    assert need == {"need": "access", "stale": False}
    inp.put({"access_token": ACCESS, "for": 840})
    assert out.lines.get(timeout=10) == {"event": "up"}
    assert fake.gets[0][0] == "Bearer " + ACCESS
    t0 = time.monotonic()
    inp.put({"stop": True})
    t.join(L.STOP_WITHIN_S + 1)
    assert not t.is_alive() and done["rc"] == 0
    assert time.monotonic() - t0 < L.STOP_WITHIN_S + 0.5
    assert fake.disconnected.wait(2)
    fake.close()


def test_serve_ends_when_the_server_turns_the_switch_off(tmp_path):
    fake = FakeServer()
    fake.plan = [("close", 4403)]
    inp, out = _Pipe(), _Out()
    inp.put({"server_url": fake.url, "executor_id": "ex_01", "state_dir": str(tmp_path), "platform": "macos"})
    done = {}
    t = threading.Thread(target=lambda: done.setdefault("rc", L.serve(inp, out)), daemon=True)
    t.start()
    assert out.lines.get(timeout=10) == {"need": "access", "stale": False}
    inp.put({"access_token": ACCESS, "for": 840})
    assert out.lines.get(timeout=10) == {"event": "stopped", "why": "consent_revoked"}
    t.join(5)
    assert not t.is_alive() and done["rc"] == 0
    fake.close()


def test_serve_refuses_a_start_without_an_executor(tmp_path):
    inp, out = _Pipe(), _Out()
    inp.put({"server_url": "https://x"})
    assert L.serve(inp, out) == 2
    assert out.lines.get(timeout=1)["event"] == "stopped"


def test_a_start_without_a_platform_is_no_mac(tmp_path):
    host = L.PipeHost({"executor_id": "ex_01", "state_dir": str(tmp_path)}, _Pipe(), _Out())
    assert host.platform == ""           # 11.2: plan routes are refused unless the app says macos
    assert L.Host.platform == ""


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
    assert frame["outer_status"] == 503 and out["type"] == "executor_busy"
    assert [(a["route"], a["result"]) for a in out["attempts"]] == [("codex", "out"), ("local", "refused")]
    assert r.host.legs["local"].calls == 0


def test_a_plan_route_on_an_executor_that_is_not_a_mac_is_refused(run):
    r = run(chain=("code",), chosen="code", switches={"code": True})
    r.host.platform = ""
    _, sk = r.ask()
    out = open_reply(r.fake.reply(), sk)
    assert out.get("status") != "answered" and r.host.legs["code"].calls == 0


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
    assert frame["outer_status"] == 503 and open_reply(frame, sk)["type"] == "executor_busy"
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


# --- PB-412 (T20): the token's daily number of asks on the executor ---------------------------------------------------

def _tok(n):
    return {"routes": list(R.ROUTES), "app_ceiling": 0, "apps_may_use_keys": False, "daily_asks": n}


def test_the_daily_number_of_asks_refuses_the_next_ask_with_a_sealed_rate_limited(run, caplog):
    caplog.set_level(logging.DEBUG)
    r = run(token=_tok(2))
    answers = []
    for crid in ("c-one", "c-two", "c-three"):
        _, sk = r.ask(crid=crid)
        frame = r.fake.reply()
        answers.append((frame, open_reply(frame, sk)))
    assert [a["status"] for _, a in answers[:2]] == ["answered", "answered"]
    frame, out = answers[2]
    assert frame["outer_status"] == 429                          # sealed: the executor made it after the seal
    assert out["type"] == "rate_limited" and out["status"] == 429 and out["scope"] == "day"
    assert isinstance(out["retry_after"], int) and 0 < out["retry_after"] <= 86400
    assert r.host.legs["local"].calls == 2                       # the refused ask called nothing
    assert CANARY_Q not in caplog.text and "tok_01" not in caplog.text and "c-three" not in caplog.text


def test_a_retry_of_a_known_ask_over_the_daily_number_still_gets_its_held_answer(run):
    r = run(token=_tok(1))
    _, sk = r.ask(crid="first")
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"
    _, sk2 = r.ask(crid="second")
    assert open_reply(r.fake.reply(), sk2)["type"] == "rate_limited"
    _, sk3 = r.ask(crid="first")                                 # a retry is not a new ask: no count, no refusal
    assert open_reply(r.fake.reply(), sk3)["status"] == "answered"
    assert r.host.legs["local"].calls == 1


def test_a_refused_daily_ask_burns_no_id_and_the_count_survives_a_restart(run, tmp_path):
    r = run(token=_tok(1))
    _, sk = r.ask(crid="first")
    assert open_reply(r.fake.reply(), sk)["status"] == "answered"
    r.close()
    r2 = run(token=_tok(1))                                      # a new process, the same state folder
    _, sk2 = r2.ask(crid="second")
    assert open_reply(r2.fake.reply(), sk2)["type"] == "rate_limited"
    lines = [json.loads(x) for x in (tmp_path / "ai-asks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["crid"] for x in lines if x["event"] == "started"] == ["first"]     # the refusal wrote no started line


@pytest.mark.parametrize("setting,want", [(None, 500), (0, 500), (-3, 500), (True, 500), ("5", 500), (2.5, 500),
                                          (3, 3), (10 ** 9, 500)])
def test_the_daily_number_is_the_token_setting_never_above_the_rule_and_never_unlimited(setting, want):
    tok = {} if setting is None else {"daily_asks": setting}
    assert L.daily_limit(rules(), tok) == want
    assert L.daily_limit(rules(), None) == 500
