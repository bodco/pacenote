"""PB-162 T15 (docs/specs/PB-162-ai-routes-v1.md 4.1, 4.4, 5.3, 6.1, 6.2, 8.4): the executor's link to the server.

While the person is signed in, the computer is awake and "Let apps use my AI routes" is on, the app runs ONE process
of this module (`python -m livetips_m0.apps_link serve`). It keeps one outbound connection to the server (a long poll
of GET /v1/ai/executor, no inbound port), takes the requests the server relays and answers them:

- an ask (kind `ask`): the seal, the proof and the skew of 8.3 (apps_seal.Executor.admit) before anything else; a
  trusted ask waits in a queue of `queue` (rules/apps.yaml) and runs on ONE worker thread through the ask record
  (apps_seal.Executor.answer, AskRecord) behind the call gate and the spend book. One ask at a time on the executor
  keeps every route at concurrency 1 (`concurrency_per_route`), since the route an ask ends on is known only during
  its walk. A full queue is executor_busy, sealed. This process is separate from the app and the tips engine, so the
  live path is untouched; it holds the ask record's answers in its memory for ask_result_hold (5.6).
- the routes (kind `routes`): GET /v1/ai/routes answered from apps_routes.snapshot for the token, signed (6.1); the
  same unsigned object is the ask's `limits`.

While a live call, a preparation or a Meeting Sheet build runs (state/call-active.json, the PB-166 hold file), the
local model is theirs: the call gate refuses `local` and an ask that had nothing else answers executor_busy (4.4).
Cloud routes still answer.

The wire (assumed here, to be matched with the server's T5 and T6; see the T15 row of the spec):
    GET  /v1/ai/executor?executor_id=<id>&wait=<s>    Bearer: the account's access token
         200 {"items": [{"request_id", "kind": "ask", "envelope": {...5.1 outer...}} |
                        {"request_id", "kind": "routes", "token_id"}]}      204: nothing within `wait`
    POST /v1/ai/executor  {"executor_id", "replies": [{"request_id", "status", "clear", "sealed"} |
                                                     {"request_id", "status": 200, "routes": {...signed 6.1...}}]}

The process never holds the refresh token and keeps no key on disk: the parent (the app) answers its needs over the
pipes, one JSON line each (`serve`). Logs carry event names, counts, statuses and error type names only: never a
key, a token, a prompt, an answer or an error's text (AC7)."""
from __future__ import annotations

import base64
import http.client
import json
import logging
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable, List, Optional

log = logging.getLogger("livetips_m0.apps_link")

PATH = "/v1/ai/executor"
POLL_WAIT_S = 25                     # one long poll; the server answers 204 when nothing came within it
BACKOFF_S = (1, 2, 4, 8, 16, 30, 60)  # after a failed poll, then 60 s until it works again
STOP_WITHIN_S = 5.0                  # 8.2: switching off closes the connection within 5 s
NEED_WAIT_S = 10.0                   # the parent answers a need within this or the need fails


from .apps_seal import KeysUnavailable


class NeedFailed(KeysUnavailable):
    """The app did not answer a need of the link (or the link is stopping): nothing is assumed in its place."""


class LinkDown(Exception):
    """The poll or a send failed: `why` is a word (offline, signed_out, closed, status), `code` the HTTP status."""

    def __init__(self, why: str, code: Optional[int] = None):
        super().__init__(why)
        self.why, self.code = why, code


# --- the transport --------------------------------------------------------------------------------------------------

class HttpTransport:
    """The long poll over HTTPS (http://127.0.0.1 or localhost only for tests and a local server). `access(stale)`
    gives the account's access token (stale: the last one got a 401), or None when signed out. `close()` shuts every
    open socket, so a poll blocked in a read ends at once."""

    def __init__(self, server_url: str, executor_id: str, access: Callable[[bool], Optional[str]], version: str = "dev"):
        u = urllib.parse.urlsplit((server_url or "").strip().rstrip("/"))
        local = u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")
        if not u.hostname or (u.scheme != "https" and not local):
            raise ValueError("this build has no Pacenote server")
        self.https = u.scheme == "https"
        self.host, self.port = u.hostname, u.port
        self.prefix = u.path or ""
        self.executor_id = executor_id
        self.access = access
        self.version = version
        self._lock = threading.Lock()
        self._open: set = set()
        self._closed = False

    def _conn(self, timeout: float):
        cls = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        c = cls(self.host, self.port, timeout=timeout)
        with self._lock:
            if self._closed:
                raise LinkDown("closed")
            self._open.add(c)
        return c

    def _drop(self, c) -> None:
        with self._lock:
            self._open.discard(c)
        try:
            c.close()
        except OSError:
            pass

    def _request(self, method: str, path: str, body: Optional[bytes], timeout: float):
        stale = False
        for _ in range(2):
            token = self.access(stale)
            if not token:
                raise LinkDown("signed_out")
            h = {"Accept": "application/json", "Authorization": "Bearer " + token,
                 "User-Agent": "Pacenote-Executor/{}".format(self.version)}
            if body is not None:
                h["Content-Type"] = "application/json"
            c = self._conn(timeout)
            try:
                c.request(method, self.prefix + path, body=body, headers=h)
                r = c.getresponse()
                status, data = r.status, r.read()
            except (OSError, http.client.HTTPException):
                raise LinkDown("closed" if self._closed else "offline") from None
            finally:
                self._drop(c)
            if status == 401 and not stale:
                stale = True
                continue
            return status, data
        return 401, b""

    def receive(self, wait_s: float) -> List[dict]:
        q = urllib.parse.urlencode({"executor_id": self.executor_id, "wait": int(wait_s)})
        status, data = self._request("GET", PATH + "?" + q, None, wait_s + 10)
        if status == 204:
            return []
        if status != 200:
            raise LinkDown("signed_out" if status == 401 else "status", status)
        try:
            o = json.loads(data or b"{}")
        except ValueError:
            raise LinkDown("status", status) from None
        items = o.get("items") if isinstance(o, dict) else None
        return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []

    def send(self, frame: dict) -> None:
        body = json.dumps({"executor_id": self.executor_id, "replies": [frame]}).encode("utf-8")
        status, _ = self._request("POST", PATH, body, 30.0)
        if status not in (200, 202, 204):
            raise LinkDown("status", status)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            conns = list(self._open)
        for c in conns:
            sock = getattr(c, "sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            try:
                c.close()
            except OSError:
                pass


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
    platform = "macos"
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

    def provider(self, req: dict, recorder, gate):
        """The ask's RoutedProvider (apps_ask.ask_provider); tests give fake legs."""
        from . import apps_ask as A
        return A.ask_provider(self.ai()["cfg"], self.secret, recorder, gate)


def _monthly(caps: Optional[dict]) -> dict:
    out = {}
    for p, c in (caps or {}).items():
        v = c.get("monthly_usd") if isinstance(c, dict) else c
        out[p] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return out


class Executor:
    """The executor side of one link: the 8.3 checks, the ask's go (gate, spend book, record, run) and the routes."""

    def __init__(self, host: Host, rules: dict, clock: Callable[[], float] = time.time, record=None):
        from . import apps_seal as S
        from .ask_record import AskRecord
        self.host, self.rules, self.clock = host, rules, clock
        self.record = record or AskRecord(host.state_dir, rules, clock=clock)
        # the X25519 key is asked per request (apps_seal takes a callable): nothing of it is kept here
        self.seal = S.Executor(host.executor_id, host.enc_private_key, host.request_key, self.record, rules,
                               clock=clock)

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

    def routes_frame(self, request_id: str, token_id) -> dict:
        """GET /v1/ai/routes: signed for a token this executor made; a token it does not know is unauthenticated."""
        from . import apps_routes as AR
        from .apps_seal import UNAUTHENTICATED
        try:
            known = isinstance(token_id, str) and bool(self.host.request_key(token_id))
        except Exception as e:  # noqa: BLE001  the app did not answer: not a verdict on the token
            log.warning("routes not answered (%s)", type(e).__name__)
            return {"request_id": request_id, "status": 503, "clear": None, "sealed": None}
        if not known:
            return {"request_id": request_id, "status": 401, "clear": dict(UNAUTHENTICATED), "sealed": None}
        try:
            signed = AR.sign_routes(self.routes(token_id), self.host.signing_seed(), token_id)
        except Exception as e:  # noqa: BLE001  an unreadable spend book is never shown as room to spend
            log.warning("routes not answered (%s)", type(e).__name__)
            return {"request_id": request_id, "status": 503, "clear": None, "sealed": None}
        return {"request_id": request_id, "status": 200, "routes": signed}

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
            out = A.run(req, host.provider(req, rec, gate), rec, model=ai.get("model") or "", ask_id=ask_id,
                        limits=limits, executor={"id": host.executor_id, "platform": host.platform,
                                                 "app_version": host.app_version}, cost_usd=None)
            if isinstance(out.get("usage"), dict):
                out["usage"]["cost_usd"] = book.cost_usd      # 5.5: the sum of this ask's ledger rows (T11 open item)
            return out
        return go


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# --- the link -------------------------------------------------------------------------------------------------------

class Link:
    """One outbound connection and its asks. `start()` runs it on daemon threads; `stop()` closes it within
    STOP_WITHIN_S (the transport is closed, so a blocked poll ends at once). `sleep(s)` waits between failed polls
    (it returns early when the link stops); `backoffs` lists the waits taken."""

    def __init__(self, transport, executor: Executor, rules: dict, *, poll_wait_s: float = POLL_WAIT_S,
                 sleep: Optional[Callable[[float], None]] = None, on_event: Optional[Callable[[dict], None]] = None):
        lim = rules["limits"]
        for k in ("queue", "concurrency_per_route", "ask_result_hold_s"):
            v = lim[k]
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise ValueError(k)
        self.transport, self.executor, self.rules = transport, executor, rules
        self.poll_wait_s = poll_wait_s
        self._stop = threading.Event()
        self.sleep = sleep or (lambda s: self._stop.wait(s))
        self.on_event = on_event or (lambda e: None)
        self._q: queue.Queue = queue.Queue(maxsize=lim["queue"])
        self.hold_s = lim["ask_result_hold_s"]
        self.backoffs: List[float] = []
        self.up = False
        self._threads: List[threading.Thread] = []

    # --- life -------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        for name, fn in (("apps-link-poll", self._poll), ("apps-link-ask", self._work)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = STOP_WITHIN_S) -> bool:
        """Close the connection; True when the poll thread ended within `timeout`. A running ask finishes in this
        process (its answer is sealed and sent if the process lives on); queued asks are dropped (the server drops
        them after relay_queued_s)."""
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
        poll = self._threads[0] if self._threads else None
        if poll is not None:
            poll.join(max(0.0, end - time.monotonic()))
        ok = poll is None or not poll.is_alive()
        self._event({"event": "stopped"})
        return ok

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _event(self, e: dict) -> None:
        try:
            self.on_event(e)
        except Exception:  # noqa: BLE001
            pass

    # --- the poll ---------------------------------------------------------------------------------------------------

    def _poll(self) -> None:
        fails = 0
        while not self._stop.is_set():
            try:
                items = self.transport.receive(self.poll_wait_s)
            except LinkDown as e:
                if self._stop.is_set():
                    break
                self.up = False
                delay = BACKOFF_S[min(fails, len(BACKOFF_S) - 1)]
                fails += 1
                self.backoffs.append(delay)
                log.info("link down (%s%s), next try in %d s", e.why, " %d" % e.code if e.code else "", delay)
                self._event({"event": "down", "why": e.why, "retry_in": delay})
                self.sleep(delay)
                continue
            except Exception as e:  # noqa: BLE001  never let the link die on one bad answer
                if self._stop.is_set():
                    break
                self.up = False
                delay = BACKOFF_S[min(fails, len(BACKOFF_S) - 1)]
                fails += 1
                self.backoffs.append(delay)
                log.warning("link poll failed (%s), next try in %d s", type(e).__name__, delay)
                self.sleep(delay)
                continue
            if not self.up:
                self.up = True
                log.info("link up")
                self._event({"event": "up"})
            fails = 0
            for it in items:
                if self._stop.is_set():
                    break
                self._dispatch(it)

    def _dispatch(self, it: dict) -> None:
        rid, kind = it.get("request_id"), it.get("kind")
        if not isinstance(rid, str) or not rid:
            return
        if kind == "routes":
            threading.Thread(target=lambda: self._send(self.executor.routes_frame(rid, it.get("token_id"))),
                             name="apps-link-routes", daemon=True).start()
            return
        if kind != "ask":
            log.info("link item of an unknown kind skipped")
            return
        try:
            reply, req = self.executor.seal.admit(it.get("envelope"))
        except Exception as e:  # noqa: BLE001  the app gave no key: no verdict, nothing sent (the server times it out)
            log.warning("ask not admitted (%s)", type(e).__name__)
            return
        if reply is not None:
            self._send_reply(rid, reply)
            return
        try:
            self._q.put_nowait((rid, req))
        except queue.Full:
            log.info("ask queue full (%d waiting)", self._q.maxsize)
            self._send_reply(rid, self.executor.seal.busy(req))

    # --- the asks ---------------------------------------------------------------------------------------------------

    def _work(self) -> None:
        while True:
            item = self._q.get()
            if item is None or self._stop.is_set():
                return
            rid, req = item
            try:
                reply = self.executor.seal.answer(req, self.executor.go_for)
            except Exception as e:  # noqa: BLE001  answer maps what it can; this is the last guard
                log.warning("ask failed (%s)", type(e).__name__)
                reply = self.executor.seal.busy(req)
            if reply.status == 202:
                threading.Thread(target=self._later, args=(rid, reply), name="apps-link-wait", daemon=True).start()
            else:
                self._send_reply(rid, reply)

    def _later(self, rid: str, reply) -> None:
        done = reply.wait(self.hold_s)
        if done is not None:
            self._send_reply(rid, done)

    def _send_reply(self, rid: str, reply) -> None:
        self._send({"request_id": rid, "status": reply.status, "clear": reply.clear, "sealed": reply.sealed})

    def _send(self, frame: dict) -> None:
        try:
            self.transport.send(frame)
            log.info("reply sent (status %d)", int(frame.get("status") or 0))
        except LinkDown as e:
            log.info("reply not sent (%s)", e.why)
        except Exception as e:  # noqa: BLE001
            log.warning("reply not sent (%s)", type(e).__name__)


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
        link -> app           {"event": "up" | "down" | "stopped", ...}
        app -> link           {"stop": true}  (or the pipe closes): the link stops within 5 s

    The first stdin line is the start: {"server_url", "executor_id", "state_dir", "platform", "app_version", "tz",
    "poll_wait_s" (optional, 1 to 25)}.
    Nothing here is written to a file or a log; a key lives in this process only while it is used."""

    def __init__(self, start: dict, inp, out):
        self.server_url = str(start.get("server_url") or "")
        self.executor_id = str(start.get("executor_id") or "")
        self.state_dir = str(start.get("state_dir") or "")
        self.platform = str(start.get("platform") or "macos")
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
        w = start.get("poll_wait_s")
        ok = isinstance(w, (int, float)) and not isinstance(w, bool) and 1 <= w <= POLL_WAIT_S
        self.poll_wait_s = float(w) if ok else float(POLL_WAIT_S)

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
        a poll does not ask every time; asked again when it ran out or the server refused it (stale)."""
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
    make = transport_factory or (lambda h: HttpTransport(h.server_url, h.executor_id, h.access, h.app_version))
    try:
        transport = make(host)
    except ValueError:
        host.write({"event": "stopped", "error": "no server"})
        return 2
    link = Link(transport, Executor(host, rules), rules, poll_wait_s=host.poll_wait_s, on_event=host.write)
    threading.Thread(target=host.reader, name="apps-link-stdin", daemon=True).start()
    link.start()
    host.stop_asked.wait()
    link.stop()
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["serve"]:
        return serve()
    sys.stderr.write("usage: python -m livetips_m0.apps_link serve\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
