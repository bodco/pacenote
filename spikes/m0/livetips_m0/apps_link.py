"""PB-162 T15 (docs/specs/PB-162-ai-routes-v1.md 4.1, 4.4, 5.3, 6.1, 6.2, 8.4): the executor's link to the server.

While the person is signed in, the computer is awake and "Let apps use my AI routes" is on, the app runs ONE process
of this module (`python -m livetips_m0.apps_link serve`). It keeps one outbound WebSocket to the server
(GET /v1/ai/executor, the server's T5 contract in openapi/v1-ai.yaml of the server repository; no inbound port), takes
the frames the server relays and answers them:

- an ask (`ask`): the seal, the proof and the skew of 8.3 (apps_seal.Executor.admit) before anything else; a trusted
  ask waits in a queue of `queue` (rules/apps.yaml) and runs on ONE worker thread through the ask record
  (apps_seal.Executor.answer, AskRecord) behind the call gate and the spend book. One ask at a time on the executor
  keeps every route at concurrency 1 (`concurrency_per_route`), since the route an ask ends on is known only during
  its walk. A full queue is executor_busy, sealed. This process is separate from the app and the tips engine, so the
  live path is untouched; it holds the ask record's answers in its memory for ask_result_hold (5.6).
- the routes (`routes`): GET /v1/ai/routes answered from apps_routes.snapshot for the token, signed (6.1); the same
  unsigned object is the ask's `limits`.
- `revoked`: that app token's asks are refused from now on in this process, and the app is told (it deletes the key).
- `cancel`: not acted on yet (8.3 has no cancel proof bytes and the ask record no cancel); the ask's result says that
  it ran. The proof is never logged.

While a live call, a preparation or a Meeting Sheet build runs (state/call-active.json, the PB-166 hold file), the
local model is theirs: the call gate refuses `local` and an ask that had nothing else answers executor_busy (4.4).
Cloud routes still answer. The link also tells the server (`status` frame) so it can show `busy`.

The wire (server openapi/v1-ai.yaml, /v1/ai/executor), JSON text frames with a `type`:
    server -> executor  hello {executor_id, server_time} first; ask {request_id, token_id, sealed};
                        routes {request_id, token_id}; revoked {token_id}; cancel {request_id, token_id, proof}; pong
    executor -> server  result {request_id, outer_status, sealed}; problem {request_id, problem, executor_time?}
                        (only request_unauthenticated and request_expired, in clear); routes {request_id, body: the
                        signed JSON text}; status {busy}; ping
    close codes         4401 signed_out (a fresh access token, then backoff), 4403 consent_revoked and 4409 replaced
                        (the link stops: reconnecting would fight the switch or the newer socket), others: backoff.

The process never holds the refresh token and keeps no key on disk: the parent (the app) answers its needs over the
pipes, one JSON line each (`serve`). Logs carry event names, counts, statuses and error type names only: never a
key, a token, a prompt, an answer or an error's text (AC7)."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import queue
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable, List, Optional, Tuple

log = logging.getLogger("livetips_m0.apps_link")

PATH = "/v1/ai/executor"
BACKOFF_S = (1, 2, 4, 8, 16, 30, 60)  # after a failed connect or a dropped socket, then 60 s until it works again
STOP_WITHIN_S = 5.0                  # 8.2: switching off closes the connection within 5 s
NEED_WAIT_S = 10.0                   # the parent answers a need within this or the need fails
PING_EVERY_S = 25.0                  # an app-level `ping`: the server's `pong` shows the socket is alive
READ_IDLE_S = 75.0                   # nothing read for this long (three pings unanswered): the socket is dead
STATUS_EVERY_S = 1.0                 # how often the busy word is looked at; a `status` frame only when it changes
ROUTES_AT_ONCE = 4                   # routes answers in flight; more are dropped (the server answers executor_offline)
STABLE_S = 30.0                      # a socket that lived this long resets the backoff (not one closed at once)
STOP_CODES = {4403: "consent_revoked", 4409: "replaced"}
REFRESH_CODES = (4401,)

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_IN_MESSAGE = 4 << 20             # an ask is about 1 MB at most (max_sealed_bytes); more is a broken server
MAX_HEADER = 16 * 1024


from .apps_seal import KeysUnavailable


class NeedFailed(KeysUnavailable):
    """The app did not answer a need of the link (or the link is stopping): nothing is assumed in its place."""


class LinkDown(Exception):
    """The connect or the socket failed: `why` is a word (offline, signed_out, refused, closed, status, protocol),
    `code` the HTTP status of a refused upgrade or the WebSocket close code."""

    def __init__(self, why: str, code: Optional[int] = None):
        super().__init__(why)
        self.why, self.code = why, code


# --- WebSocket frames (RFC 6455, client side) -----------------------------------------------------------------------

def ws_accept(key: str) -> str:
    """The Sec-WebSocket-Accept a server must give for this Sec-WebSocket-Key."""
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


def ws_mask(data: bytes, mask: bytes) -> bytes:
    n = len(data)
    if not n:
        return b""
    k = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big")


def ws_frame(opcode: int, payload: bytes, mask: Optional[bytes]) -> bytes:
    """One final frame. A client masks every frame (`mask` 4 bytes); a server does not (`mask` None)."""
    n = len(payload)
    bit = 0x80 if mask is not None else 0
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([bit | n])
    elif n < 65536:
        head += bytes([bit | 126]) + struct.pack(">H", n)
    else:
        head += bytes([bit | 127]) + struct.pack(">Q", n)
    return head + payload if mask is None else head + mask + ws_mask(payload, mask)


class WsTransport:
    """The one outbound WebSocket (wss://; ws://127.0.0.1 or localhost only for tests and a local server), on the
    standard library. `access(stale)` gives the account's access token (stale: the last one was refused), or None when
    signed out. `connect` opens the socket and returns the `hello` frame; `recv` gives the next JSON frame (protocol
    pings are answered here); `send` writes one frame; `drop` closes the socket for a reconnect; `close` closes it for
    good, so a `recv` blocked in another thread ends at once."""

    def __init__(self, server_url: str, executor_id: str, access: Callable[[bool], Optional[str]], version: str = "dev",
                 connect_timeout: float = 15.0, idle_s: float = READ_IDLE_S):
        u = urllib.parse.urlsplit((server_url or "").strip().rstrip("/"))
        local = u.scheme in ("http", "ws") and u.hostname in ("127.0.0.1", "localhost")
        if not u.hostname or (u.scheme not in ("https", "wss") and not local):
            raise ValueError("this build has no Pacenote server")
        self.tls = u.scheme in ("https", "wss")
        self.host = u.hostname
        self.port = u.port or (443 if self.tls else 80)
        self.prefix = u.path or ""
        self.executor_id = executor_id
        self.access = access
        self.version = version
        self.connect_timeout, self.idle_s = connect_timeout, idle_s
        self._lock = threading.Lock()
        self._send_lock = threading.RLock()     # held by connect until hello: no frame goes into the handshake
        self._sock = None
        self._buf = b""
        self._closed = False

    # --- the socket ---------------------------------------------------------------------------------------------------

    def _gone(self) -> LinkDown:
        return LinkDown("closed" if self._closed else "offline")

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            sock = self._sock
            if sock is None:
                raise self._gone()
            try:
                chunk = sock.recv(65536)
            except (OSError, ValueError):
                raise self._gone() from None
            if not chunk:
                raise self._gone()
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_raw(self, opcode: int, payload: bytes) -> None:
        data = ws_frame(opcode, payload, os.urandom(4))
        with self._send_lock:
            sock = self._sock
            if sock is None:
                raise self._gone()
            try:
                sock.sendall(data)
            except (OSError, ValueError):
                raise self._gone() from None

    def _shut(self, sock) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass
        try:
            sock.close()
        except OSError:
            pass

    def connect(self, stale: bool = False) -> dict:
        token = self.access(stale)
        if not token:
            raise LinkDown("signed_out")
        try:
            raw = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
        except OSError:
            raise LinkDown("offline") from None
        try:
            sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host) if self.tls else raw
        except (OSError, ssl.SSLError):
            self._shut(raw)
            raise LinkDown("offline") from None
        with self._send_lock:
            return self._upgrade(sock, token)

    def _upgrade(self, sock, token: str) -> dict:
        with self._lock:
            if self._closed:
                self._shut(sock)
                raise LinkDown("closed")
            old, self._sock, self._buf = self._sock, sock, b""
        if old is not None:
            self._shut(old)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host = self.host if self.port in (80, 443) else "%s:%d" % (self.host, self.port)
        q = urllib.parse.urlencode({"executor_id": self.executor_id})
        head = ("GET {p}?{q} HTTP/1.1\r\nHost: {h}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: {k}\r\nSec-WebSocket-Version: 13\r\nAuthorization: Bearer {t}\r\n"
                "User-Agent: Pacenote-Executor/{v}\r\n\r\n").format(p=self.prefix + PATH, q=q, h=host, k=key, t=token,
                                                                    v=self.version)
        try:
            sock.sendall(head.encode("latin-1"))
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = sock.recv(4096)
                if not chunk or len(data) > MAX_HEADER:
                    raise LinkDown("offline")
                data += chunk
        except (OSError, ValueError, UnicodeError):
            self.drop()
            raise self._gone() from None
        except LinkDown:
            self.drop()
            raise
        top, rest = data.split(b"\r\n\r\n", 1)
        lines = top.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        if status != 101:
            self.drop()
            raise LinkDown("refused" if status in (401, 403) else "status", status)
        if headers.get("upgrade", "").lower() != "websocket" or headers.get("sec-websocket-accept") != ws_accept(key):
            self.drop()
            raise LinkDown("protocol", 101)
        with self._lock:
            self._buf = rest
        try:
            sock.settimeout(self.idle_s)
        except OSError:
            pass
        hello = self.recv()
        if hello.get("type") != "hello":
            self.drop()
            raise LinkDown("protocol")
        return hello

    def recv(self) -> dict:
        """The next JSON text frame of the server. A close frame raises LinkDown("closed" or "server", its code)."""
        while True:
            msg, op = b"", None
            while True:
                b0, b1 = self._read(2)
                fin, opcode, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._read(8))[0]
                if n > MAX_IN_MESSAGE:
                    self.drop()
                    raise LinkDown("protocol", 1009)
                mask = self._read(4) if b1 & 0x80 else None
                payload = self._read(n) if n else b""
                if mask is not None:
                    payload = ws_mask(payload, mask)
                if opcode == 0x9:                       # a protocol ping: a pong with the same bytes
                    self._send_raw(0xA, payload)
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x8:
                    code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 1005
                    try:
                        self._send_raw(0x8, payload[:2])
                    except LinkDown:
                        pass
                    closed = self._closed
                    self.drop()
                    raise LinkDown("closed" if closed else "server", code)
                if opcode in (0x1, 0x2) and op is None:
                    op, msg = opcode, payload
                elif opcode == 0x0 and op is not None:
                    msg += payload
                else:
                    self.drop()
                    raise LinkDown("protocol", 1002)
                if len(msg) > MAX_IN_MESSAGE:
                    self.drop()
                    raise LinkDown("protocol", 1009)
                if fin:
                    break
            if op != 0x1:
                continue                                # not in this contract: skipped
            try:
                o = json.loads(msg.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(o, dict) and isinstance(o.get("type"), str):
                return o

    def send(self, frame: dict) -> None:
        self._send_raw(0x1, json.dumps(frame).encode("utf-8"))

    def drop(self) -> None:
        with self._lock:
            sock, self._sock, self._buf = self._sock, None, b""
        if sock is not None:
            self._shut(sock)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            sock = self._sock
        if sock is not None:
            if self._send_lock.acquire(timeout=1.0):
                try:
                    sock.settimeout(1.0)
                    sock.sendall(ws_frame(0x8, struct.pack(">H", 1000), os.urandom(4)))
                except (OSError, ValueError):
                    pass
                finally:
                    self._send_lock.release()
        self.drop()


# --- what the app gives the executor ------------------------------------------------------------------------------

def busy_word(state_dir: str) -> Optional[str]:
    """4.4: `call` while a live call runs (call-active.json), `preparation` while the app holds project memory for a
    preparation or a Meeting Sheet build (the PB-166 hold file, rules/index.yaml > gentle > hold_file), else None."""
    from . import gentle as GT
    from .evidence.worker import call_active
    d = Path(os.path.expanduser(str(state_dir)))
    if call_active(d / "call-active.json"):
        return "call"
    if GT.hold_active(d / str(GT.load().get("hold_file") or "index-hold.json")):
        return "preparation"
    return None


class Host:
    """What the app gives the link. Every key is asked for when it is needed and never cached here (a revoked
    token's request key is gone at the next ask, 8.3). Subclassed by PipeHost (the app over the pipes) and tests."""

    executor_id = ""
    platform = ""                        # 11.2: plan routes only where this says macos; unknown refuses them
    app_version = "dev"
    state_dir = ""
    tz: Optional[str] = None

    def enc_private_key(self) -> bytes:
        raise NotImplementedError

    def signing_seed(self) -> bytes:
        raise NotImplementedError

    def request_key(self, token_id: str) -> Optional[bytes]:
        raise NotImplementedError

    def token(self, token_id: str) -> Optional[dict]:
        """The token's settings (8.2): {"routes": [...], "app_ceiling": usd, "apps_may_use_keys": bool}."""
        raise NotImplementedError

    def plan_switches(self) -> dict:
        """The person's switch per plan route on this executor (11.2); off when missing."""
        return {}

    def ai(self) -> dict:
        """{"cfg": the core's AI config, "model", "chain", "chosen_ask", "connected", "local_model",
        "caps": {provider: {"monthly_usd", "alert_percent"}}} as the app's Settings say now."""
        raise NotImplementedError

    def secret(self, name: str) -> str:
        return ""

    def provider(self, req: dict, recorder, gate, ai: dict):
        """The ask's RoutedProvider (apps_ask.ask_provider) from the AI settings asked before the `started` line;
        tests give fake legs."""
        from . import apps_ask as A
        return A.ask_provider(ai["cfg"], self.secret, recorder, gate)


def _monthly(caps: Optional[dict]) -> dict:
    out = {}
    for p, c in (caps or {}).items():
        v = c.get("monthly_usd") if isinstance(c, dict) else c
        out[p] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return out


class Executor:
    """The executor side of one link: the 8.3 checks, the ask's go (gate, spend book, record, run) and the routes.
    `revoked` holds the app tokens the server said were revoked: from then on this process has no key for them."""

    def __init__(self, host: Host, rules: dict, clock: Callable[[], float] = time.time, record=None):
        from . import apps_seal as S
        from .ask_record import AskRecord
        self.host, self.rules, self.clock = host, rules, clock
        self.revoked: set = set()
        self.record = record or AskRecord(host.state_dir, rules, clock=clock)
        # the X25519 key is asked per request (apps_seal takes a callable): nothing of it is kept here
        self.seal = S.Executor(host.executor_id, host.enc_private_key, self.request_key, self.record, rules,
                               clock=clock)

    def request_key(self, token_id: str) -> Optional[bytes]:
        if token_id in self.revoked:
            return None
        return self.host.request_key(token_id)

    def _executor(self, busy: Optional[str]) -> dict:
        return {"id": self.host.executor_id, "platform": self.host.platform, "online": True, "busy": busy,
                "last_seen_at": _iso(self.clock())}

    def routes(self, token_id: str, tok: Optional[dict] = None, ai: Optional[dict] = None,
               switches: Optional[dict] = None) -> dict:
        """The routes object of 6.1 for this token, unsigned (the ask's `limits`)."""
        from . import apps_routes as AR
        ai = ai if ai is not None else self.host.ai()
        tok = tok if tok is not None else (self.host.token(token_id) or {})
        switches = switches if switches is not None else self.host.plan_switches()
        return AR.snapshot(self.host.state_dir, now=self.clock(), tz=self.host.tz,
                           executor=self._executor(busy_word(self.host.state_dir)), chain=ai.get("chain"),
                           chosen_ask=ai.get("chosen_ask"), connected=ai.get("connected"),
                           local_model=ai.get("local_model"), caps=ai.get("caps") or {}, token_id=token_id,
                           app_ceiling=tok.get("app_ceiling"), release=AR.release_of(self.rules),
                           switches=switches)

    def routes_frame(self, request_id: str, token_id) -> Optional[dict]:
        """GET /v1/ai/routes: the `routes` frame, signed, for a token this executor made. None (nothing is sent; the
        server answers executor_offline after 5 s) for a token it does not know, a revoked one, or when the app did
        not answer: the server takes only a signed body, anything else would close the socket (1008)."""
        from . import apps_routes as AR
        if not isinstance(token_id, str) or not token_id:
            return None
        try:
            if not self.request_key(token_id):
                return None
            obj = self.routes(token_id)
            signed = AR.sign_routes(obj, self.host.signing_seed(), token_id)
        except Exception as e:  # noqa: BLE001  an unreadable spend book is never shown as room to spend
            log.warning("routes not answered (%s)", type(e).__name__)
            return None
        # the server takes a body with a string `as_of` and `signature` only; the T12 wire signs `body`, so this copy of
        # its as_of is unsigned and a client reads the signed one (verify_routes ignores it)
        signed["as_of"] = obj["as_of"]
        return {"type": "routes", "request_id": request_id, "body": json.dumps(signed)}

    def go_for(self, req: dict):
        from . import apps_ask as A
        from . import routing as R
        from .ask_gate import AskGate
        from .ask_spend import SpendBook
        host, rules = self.host, self.rules
        # asked before the record's `started` line: an app that does not answer is a sealed executor_busy the client
        # may retry with the same id (Executor.answer), never a burned ask_outcome_unknown
        tok = host.token(req["token_id"])
        # T14 keeps the token's settings; a token without them, or without a list of routes, may use no route
        # (fail closed: token_routes None would mean every route)
        tok = dict(tok) if isinstance(tok, dict) else {}
        if not isinstance(tok.get("routes"), list):
            tok["routes"] = []
        ai = host.ai()
        switches = host.plan_switches()

        def go(ask_id: str, on_call):
            book = SpendBook(host.state_dir, caps=_monthly(ai.get("caps")), token_id=req["token_id"],
                             app_ceiling=tok.get("app_ceiling"))
            gate = AskGate(mode=req["fallback"]["mode"], rules=rules, plan_switches=switches,
                           platform=host.platform, token_routes=tok.get("routes"), request_routes=req["routes"],
                           apps_may_use_keys=tok.get("apps_may_use_keys") is True, spend=book,
                           local_busy=lambda: busy_word(host.state_dir) is not None,
                           busy_retry_after=rules["limits"]["busy_retry_after_s"])
            rec = R.CallRecorder(on_call=on_call)
            limits = self.routes(req["token_id"], tok, ai, switches)
            out = A.run(req, host.provider(req, rec, gate, ai), rec, model=ai.get("model") or "", ask_id=ask_id,
                        limits=limits, executor={"id": host.executor_id, "platform": host.platform,
                                                 "app_version": host.app_version}, cost_usd=None)
            if isinstance(out.get("usage"), dict):
                out["usage"]["cost_usd"] = book.cost_usd      # 5.5: the sum of this ask's ledger rows (T11 open item)
            return out
        go.daily_limit = daily_limit(rules, tok)
        return go


def daily_limit(rules: dict, tok: Optional[dict]) -> int:
    """PB-412 (8.2, T20): the daily number of asks of a token on this executor: the person's `daily_asks` for the token,
    never above `rate_per_day` of rules/apps.yaml. A missing or malformed setting is the rule's number, never no limit."""
    top = rules["limits"]["rate_per_day"]
    n = (tok or {}).get("daily_asks")
    if isinstance(n, int) and not isinstance(n, bool) and n > 0:
        return min(n, top)
    return top


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def reply_frame(rid: str, reply) -> Optional[dict]:
    """A Reply of apps_seal as the frame the server takes: the two clear 401s of 8.3 as `problem` (executor_time with
    an offset), everything else as `result` with the outer status and the sealed body."""
    if reply.clear is not None:
        kind = reply.clear.get("type")
        if kind not in ("request_unauthenticated", "request_expired"):
            return None
        f = {"type": "problem", "request_id": rid, "problem": kind}
        when = reply.clear.get("executor_time")
        if isinstance(when, str):
            f["executor_time"] = when[:-1] + "+00:00" if when.endswith("Z") else when
        return f
    if not isinstance(reply.sealed, str):
        return None
    return {"type": "result", "request_id": rid, "outer_status": int(reply.status), "sealed": reply.sealed}


# --- the link -------------------------------------------------------------------------------------------------------

class Link:
    """One outbound socket and its asks. `start()` runs it on daemon threads; `stop()` closes it within
    STOP_WITHIN_S (the transport is closed, so a blocked read ends at once). `sleep(s)` waits between failed connects
    (it returns early when the link stops); `backoffs` lists the waits taken; `why_stopped` is set when the server
    ended the link (consent_revoked, replaced)."""

    def __init__(self, transport, executor: Executor, rules: dict, *, sleep: Optional[Callable[[float], None]] = None,
                 on_event: Optional[Callable[[dict], None]] = None, ping_every_s: float = PING_EVERY_S,
                 status_every_s: float = STATUS_EVERY_S):
        lim = rules["limits"]
        for k in ("queue", "concurrency_per_route", "ask_result_hold_s"):
            v = lim[k]
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError(k)
        self.transport, self.executor, self.rules = transport, executor, rules
        self._stop = threading.Event()
        self.sleep = sleep or (lambda s: self._stop.wait(s))
        self.on_event = on_event or (lambda e: None)
        self.ping_every_s, self.status_every_s = ping_every_s, status_every_s
        self._q: queue.Queue = queue.Queue(maxsize=lim["queue"])
        self.hold_s = lim["ask_result_hold_s"]
        self.backoffs: List[float] = []
        self.up = False
        self.why_stopped: Optional[str] = None
        self._routes = threading.BoundedSemaphore(ROUTES_AT_ONCE)
        self._busy_sent: Tuple[bool, Optional[str]] = (False, None)
        self._status_lock = threading.Lock()
        self.ended = threading.Event()        # set after the `stopped` event is written
        self._threads: List[threading.Thread] = []

    # --- life -------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        for name, fn in (("apps-link-socket", self._run), ("apps-link-ask", self._work), ("apps-link-beat", self._beat)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = STOP_WITHIN_S) -> bool:
        """Close the connection; True when the socket thread ended within `timeout`. A running ask finishes in this
        process (its answer is lost with the socket; the client app reads `expired` and retries, 5.6); queued asks are
        dropped (the server drops an ask whose socket closed)."""
        self._stop.set()
        try:
            self.transport.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass
        end = time.monotonic() + timeout
        run = self._threads[0] if self._threads else None
        if run is not None and run is not threading.current_thread():
            run.join(max(0.0, end - time.monotonic()))
        ok = run is None or not run.is_alive() or run is threading.current_thread()
        if not self.ended.is_set():
            self._event(dict({"event": "stopped"}, **({"why": self.why_stopped} if self.why_stopped else {})))
            self.ended.set()
        return ok

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _event(self, e: dict) -> None:
        try:
            self.on_event(e)
        except Exception:  # noqa: BLE001
            pass

    # --- the socket -------------------------------------------------------------------------------------------------

    def _backoff(self, fails: int, why: str, code: Optional[int]) -> None:
        delay = BACKOFF_S[min(fails, len(BACKOFF_S) - 1)]
        self.backoffs.append(delay)
        log.info("link down (%s%s), next try in %d s", why, " %d" % code if code else "", delay)
        self._event({"event": "down", "why": why, "retry_in": delay})
        self.sleep(delay)

    def _run(self) -> None:
        fails, stale, since = 0, False, 0.0
        while not self._stop.is_set():
            try:
                try:
                    self.transport.connect(stale)
                except LinkDown as e:
                    if e.why != "refused" or stale or self._stop.is_set():
                        raise
                    stale = True                      # a refused upgrade: one fresh access token at once
                    self.transport.connect(True)
                stale = False
                with self._status_lock:
                    self._busy_sent = (False, None)
                self.up = True
                since = time.monotonic()
                log.info("link up")
                self._event({"event": "up"})
                self._send_status()
                while not self._stop.is_set():
                    self._dispatch(self.transport.recv())
            except LinkDown as e:
                if self.up and time.monotonic() - since >= STABLE_S:
                    fails = 0
                self.up = False
                self.transport.drop()
                if self._stop.is_set():
                    break
                if e.code in STOP_CODES:
                    self.why_stopped = STOP_CODES[e.code]
                    log.info("link closed by the server (%s); the link stops", self.why_stopped)
                    self.stop()
                    break
                stale = e.why == "refused" or e.code in REFRESH_CODES
                self._backoff(fails, e.why, e.code)
                fails += 1
            except Exception as e:  # noqa: BLE001  never let the link die on one bad frame
                if self.up and time.monotonic() - since >= STABLE_S:
                    fails = 0
                self.up = False
                try:
                    self.transport.drop()
                except Exception:  # noqa: BLE001
                    pass
                if self._stop.is_set():
                    break
                log.warning("link failed (%s)", type(e).__name__)
                self._backoff(fails, "error", None)
                fails += 1

    def _send(self, frame: Optional[dict]) -> None:
        if frame is None:
            return
        try:
            self.transport.send(frame)
            if frame.get("type") == "result":
                log.info("reply sent (status %d)", int(frame.get("outer_status") or 0))
            elif frame.get("type") != "ping":
                log.info("%s sent", frame.get("type"))
        except LinkDown as e:
            log.info("frame not sent (%s)", e.why)
        except Exception as e:  # noqa: BLE001
            log.warning("frame not sent (%s)", type(e).__name__)

    def _send_status(self) -> None:
        try:
            busy = busy_word(self.executor.host.state_dir)
        except Exception as e:  # noqa: BLE001  a busy word that cannot be read is said as busy
            log.warning("busy not read (%s)", type(e).__name__)
            busy = "call"
        with self._status_lock:
            if self._busy_sent != (True, busy):
                self._busy_sent = (True, busy)
                self._send({"type": "status", "busy": busy})

    def _beat(self) -> None:
        """The busy word when it changes, and an app-level ping every ping_every_s while the socket is up."""
        last_ping = time.monotonic()
        while not self._stop.wait(self.status_every_s):
            if not self.up:
                last_ping = time.monotonic()
                continue
            self._send_status()
            if time.monotonic() - last_ping >= self.ping_every_s:
                last_ping = time.monotonic()
                self._send({"type": "ping"})

    def _dispatch(self, f: dict) -> None:
        kind = f.get("type")
        if kind == "ask":
            rid, tid, sealed = f.get("request_id"), f.get("token_id"), f.get("sealed")
            if not all(isinstance(x, str) and x for x in (rid, tid, sealed)):
                log.info("ask frame without its fields skipped")
                return
            self._ask(rid, {"token_id": tid, "executor_id": self.executor.host.executor_id, "sealed": sealed,
                            "stream": False})
        elif kind == "routes":
            rid, tid = f.get("request_id"), f.get("token_id")
            if not isinstance(rid, str) or not rid or not isinstance(tid, str) or not tid:
                return
            if not self._routes.acquire(blocking=False):
                log.info("routes question dropped (%d in flight)", ROUTES_AT_ONCE)
                return

            def answer():
                try:
                    self._send(self.executor.routes_frame(rid, tid))
                finally:
                    self._routes.release()
            threading.Thread(target=answer, name="apps-link-routes", daemon=True).start()
        elif kind == "revoked":
            tid = f.get("token_id")
            if isinstance(tid, str) and tid:
                self.executor.revoked.add(tid)
                log.info("an app token was revoked; its asks are refused")
                self._event({"event": "revoked", "token_id": tid})
        elif kind == "cancel":
            log.info("cancel not acted on; the ask's result says it ran")
        # hello, pong and a type this executor does not know: nothing to do

    def _ask(self, rid: str, envelope: dict) -> None:
        try:
            reply, req = self.executor.seal.admit(envelope)
        except Exception as e:  # noqa: BLE001  the app gave no key: no verdict, nothing sent (the server times it out)
            log.warning("ask not admitted (%s)", type(e).__name__)
            return
        if reply is not None:
            self._send(reply_frame(rid, reply))
            return
        try:
            self._q.put_nowait((rid, req))
        except queue.Full:
            log.info("ask queue full (%d waiting)", self._q.maxsize)
            self._send(reply_frame(rid, self.executor.seal.busy(req)))

    # --- the asks ---------------------------------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            item = self._q.get()
            if item is None or self._stop.is_set():
                return
            try:
                rid, req = item
                if req["token_id"] in self.executor.revoked:
                    log.info("a queued ask of a revoked token dropped")
                    continue
                try:
                    reply = self.executor.seal.answer(req, self.executor.go_for)
                except Exception as e:  # noqa: BLE001  answer maps what it can; this is the last guard
                    log.warning("ask failed (%s)", type(e).__name__)
                    reply = self.executor.seal.busy(req)
                if reply.status == 202:
                    threading.Thread(target=self._later, args=(rid, reply), name="apps-link-wait", daemon=True).start()
                else:
                    self._send(reply_frame(rid, reply))
            except Exception as e:  # noqa: BLE001  the worker never dies: the next ask still runs
                log.warning("ask not answered (%s)", type(e).__name__)

    def _later(self, rid: str, reply) -> None:
        try:
            done = reply.wait(self.hold_s)
            if done is not None:
                self._send(reply_frame(rid, done))
        except Exception as e:  # noqa: BLE001
            log.warning("ask not answered (%s)", type(e).__name__)


# --- the app over the pipes (`serve`) -------------------------------------------------------------------------------

class PipeHost(Host):
    """The app answers the link's needs, one JSON line each way:

        link -> app (stdout)  {"need": "access", "stale": false}          app -> link {"access_token": "...", "for": s} | {}
                              {"need": "keys"}                                        {"enc_private_key": b64, "signing_seed": b64}
                              {"need": "request_key", "token_id": "..."}               {"request_key": b64 | null}
                              {"need": "token", "token_id": "..."}                     {"token": {...} | null}
                              {"need": "plan_switches"}                                {"plan_switches": {...}}
                              {"need": "ai"}                                           {"ai": {...}}
                              {"need": "secret", "name": "CLAUDE_API"}                 {"value": "..."}
        link -> app           {"event": "up" | "down" | "revoked" | "stopped", ...}  (revoked: delete that token's key;
                              stopped with why consent_revoked or replaced: the server ended the link)
        app -> link           {"stop": true}  (or the pipe closes): the link stops within 5 s

    The first stdin line is the start: {"server_url", "executor_id", "state_dir", "platform", "app_version", "tz"}.
    A start without `platform` is no Mac: plan routes are refused (11.2).
    Nothing here is written to a file or a log; a key lives in this process only while it is used."""

    def __init__(self, start: dict, inp, out):
        self.server_url = str(start.get("server_url") or "")
        self.executor_id = str(start.get("executor_id") or "")
        self.state_dir = str(start.get("state_dir") or "")
        self.platform = str(start.get("platform") or "")
        self.app_version = str(start.get("app_version") or "dev")
        self.tz = start.get("tz") if isinstance(start.get("tz"), str) else None
        self._in, self._out = inp, out
        self._answers: queue.Queue = queue.Queue()
        self._ask_lock = threading.Lock()
        self._out_lock = threading.Lock()
        self.stop_asked = threading.Event()
        self._token_lock = threading.Lock()
        self._token: Optional[str] = None
        self._token_until = 0.0

    def reader(self) -> None:
        """The stdin thread: stop lines set stop_asked, everything else answers the need in flight."""
        while True:
            raw = self._in.readline()
            if not raw:
                self.stop_asked.set()
                self._answers.put(None)
                return
            try:
                o = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("stop") is True:
                self.stop_asked.set()
                self._answers.put(None)
                return
            self._answers.put(o if isinstance(o, dict) else {})

    def write(self, o: dict) -> None:
        with self._out_lock:
            self._out.write(json.dumps(o) + "\n")
            self._out.flush()

    def need(self, kind: str, **kw) -> dict:
        """One need and its answer. Answers carry no id, so a need the app did not answer within NEED_WAIT_S stops
        the link (a late answer would be read as the answer of the next need); a stopped link answers no need."""
        with self._ask_lock:
            if self.stop_asked.is_set():
                raise NeedFailed(kind)
            self.write(dict({"need": kind}, **kw))
            try:
                a = self._answers.get(timeout=NEED_WAIT_S)
            except queue.Empty:
                log.warning("the app did not answer a need (%s); the link stops", kind)
                self.stop_asked.set()
                raise NeedFailed(kind) from None
            if not isinstance(a, dict):
                raise NeedFailed(kind)
            return a

    def field(self, kind: str, key: str, **kw):
        """The answer's `key`, which must be there (null is an answer, a missing key is not)."""
        a = self.need(kind, **kw)
        if key not in a:
            raise NeedFailed(kind)
        return a[key]

    @staticmethod
    def _bytes(v) -> Optional[bytes]:
        if not isinstance(v, str) or not v:
            return None
        try:
            return base64.b64decode(v.encode("ascii"), validate=True)
        except ValueError:
            return None

    def access(self, stale: bool) -> Optional[str]:
        """The account's access token, kept in memory for the `for` seconds the app gave (as shell_access does), so
        a reconnect does not ask every time; asked again when it ran out or the server refused it (stale)."""
        with self._token_lock:
            if not stale and self._token and time.monotonic() < self._token_until:
                return self._token
            try:
                a = self.need("access", stale=bool(stale))
            except NeedFailed:
                raise LinkDown("signed_out") from None
            t = a.get("access_token")
            if isinstance(t, str) and t:
                secs = a.get("for")
                ok = isinstance(secs, (int, float)) and not isinstance(secs, bool) and secs > 0
                self._token, self._token_until = t, time.monotonic() + (float(secs) if ok else 60.0)
                return t
            self._token, self._token_until = None, 0.0
            return None

    def enc_private_key(self) -> bytes:
        k = self._bytes(self.field("keys", "enc_private_key"))
        if not k:
            raise NeedFailed("keys")
        return k

    def signing_seed(self) -> bytes:
        k = self._bytes(self.field("keys", "signing_seed"))
        if not k:
            raise NeedFailed("keys")
        return k

    def request_key(self, token_id: str) -> Optional[bytes]:
        return self._bytes(self.field("request_key", "request_key", token_id=token_id))

    def token(self, token_id: str) -> Optional[dict]:
        t = self.field("token", "token", token_id=token_id)
        return t if isinstance(t, dict) else None

    def plan_switches(self) -> dict:
        s = self.field("plan_switches", "plan_switches")
        return s if isinstance(s, dict) else {}

    def ai(self) -> dict:
        a = self.field("ai", "ai")
        if not isinstance(a, dict):
            raise NeedFailed("ai")
        return a

    def secret(self, name: str) -> str:
        v = self.field("secret", "value", name=name)
        return v if isinstance(v, str) else ""


def serve(inp=None, out=None, transport_factory=None) -> int:
    from . import apps_rules
    inp = inp or getattr(sys.stdin, "buffer", None) or sys.stdin
    out = out or sys.stdout
    try:
        first = inp.readline()
        start = json.loads((first.decode("utf-8") if isinstance(first, bytes) else first) or "{}")
    except ValueError:
        start = None
    if not isinstance(start, dict) or not start.get("executor_id") or not start.get("state_dir"):
        out.write(json.dumps({"event": "stopped", "error": "bad start"}) + "\n")
        out.flush()
        return 2
    host = PipeHost(start, inp, out)
    rules = apps_rules.load()
    make = transport_factory or (lambda h: WsTransport(h.server_url, h.executor_id, h.access, h.app_version))
    try:
        transport = make(host)
    except ValueError:
        host.write({"event": "stopped", "error": "no server"})
        return 2
    link = Link(transport, Executor(host, rules), rules, on_event=host.write)
    threading.Thread(target=host.reader, name="apps-link-stdin", daemon=True).start()
    # PB-385: the app's crash closes stdin (the reader stops the link); a parent that is gone stops it too, in case
    # another process still holds the pipe. On Windows the parent id never changes, so this never fires there.
    parent = os.getppid() if hasattr(os, "getppid") else None
    link.start()
    while not host.stop_asked.wait(0.2):
        if link.ended.wait(0):                 # the server ended it (consent_revoked, replaced); `stopped` is written
            return 0
        if parent is not None and parent > 1 and os.getppid() != parent:
            log.info("the app is gone; the link stops")
            break
    link.stop()
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["serve"]:
        rc = serve()
        # PB-385: the stdin reader is a daemon thread that may still block in readline (the server ended the link);
        # a normal interpreter shutdown then aborts on stdin's lock (SIGABRT, a crash report on the Mac). Everything is
        # written: flush and leave at once.
        try:
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        logging.shutdown()
        os._exit(rc)
    sys.stderr.write("usage: python -m livetips_m0.apps_link serve\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
