"""PB-162 T13 (docs/specs/PB-162-ai-routes-v1.md 8.3, 5.6, 6.2): the seal and the proof on the executor.

One request from the relay goes through these checks in this order, and only a request that passes all of them reaches
the ask record (ask_record.AskRecord, T11) and so a provider:

1. the outer envelope names this executor and a token this executor made (it has the token's request key);
2. the seal opens with the executor's key for that token and executor (apps_crypto, purpose `ask`);
3. the plaintext is an ask of 5.1 whose own token_id and executor_id equal the outer ones (HPKE base mode does not
   authenticate the sender, so this is what binds the request to one token), with a usable reply_key;
4. the proof (HMAC-SHA256 with that token's request key) holds over the proof fields and `body_rest`;
5. issued_at is within ask_clock_skew of the executor's clock, both ways (rules/apps.yaml, no default here).

Any failure of 1 to 4 is `request_unauthenticated`, 5 is `request_expired` with `executor_time`; both in clear, with no
detail beyond 6.2, because there is no trusted reply_key yet. Everything after them (the 5.6 table, every 6.2 problem
of the ask, `input_too_large` by characters, the result) is sealed to the request's reply_key (purpose `result`), so a
retry gets its answer sealed to its own reply_key. A byte-for-byte replay inside the skew is a retry of a known id (the
record answers it, no provider call); outside the skew it is `request_expired`.

Keys are given by the caller (the Keychain is T14). `cryptography` is imported inside apps_crypto's functions only."""
import base64
import json
import struct
from datetime import datetime, timezone
from typing import Callable, Optional

from . import apps_ask as A
from . import apps_crypto as ac
from . import apps_rules

UNAUTHENTICATED = {"type": "request_unauthenticated", "title": "Request unauthenticated", "status": 401}
REPLY_KEY_LENGTH = 32


def _u32(n: int) -> bytes:
    return struct.pack(">I", n)


def _s(text: str) -> bytes:
    return ac.lp(text.encode("utf-8"))           # a lone surrogate raises: such a request cannot be proved


def body_rest(req: dict) -> bytes:
    """8.3: the canonical bytes of the rest of the body, the ask fields of 5.6 of a parsed request, each string as
    UTF-8 with a 4-byte big-endian length (apps_crypto.lp):
    lp(job) || u32(count of messages) || per message lp(role) lp(content) || lp(max_output_tokens as ASCII decimal) ||
    lp(fallback.mode) || routes: 0x00 for null, else 0x01 || u32(count) || lp(route) per route.
    An omitted fallback is parsed as free_only, so it proves the same as an explicit one; null and [] differ."""
    out = _s(req["job"]) + _u32(len(req["messages"]))
    for m in req["messages"]:
        out += _s(m["role"]) + _s(m["content"])
    out += _s(str(int(req["max_output_tokens"]))) + _s(req["fallback"]["mode"])
    routes = req["routes"]
    if routes is None:
        return out + b"\x00"
    return out + b"\x01" + _u32(len(routes)) + b"".join(_s(r) for r in routes)


def _proof_fields(req: dict) -> dict:
    return dict(token_id=req["token_id"], executor_id=req["executor_id"], client_request_id=req["client_request_id"],
                issued_at=req["issued_at"], reply_key=req["reply_key"], body_rest=body_rest(req))


def request_proof(request_key: bytes, req: dict) -> bytes:
    """The proof a client app puts in `proof` (base64): over the parsed request's fields, as the executor checks it."""
    req = dict({"fallback": {"mode": "free_only"}, "routes": None}, **req)     # 5.1 defaults of the optional fields
    return ac.proof(request_key, **_proof_fields(req))


def _b64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def _utc(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(issued_at: str) -> Optional[float]:
    try:
        d = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.timestamp() if d.tzinfo is not None else None


class Reply:
    """What the executor hands back to the relay. `status` is the outer HTTP status the server sees; `clear` is a
    problem body the server may read (only request_unauthenticated and request_expired), else None; `sealed` is
    base64(enc || ciphertext) of the result or problem for the reply_key, else None. Status 202 (5.6 "started, still
    running") has neither: `wait(timeout)` gives the sealed Reply of the running ask once it finishes, None before."""

    def __init__(self, status: int, clear: Optional[dict] = None, sealed: Optional[str] = None, waiter=None):
        self.status, self.clear, self.sealed, self._waiter = status, clear, sealed, waiter

    def wait(self, timeout: Optional[float] = None) -> Optional["Reply"]:
        if self._waiter is None:
            return self
        return self._waiter(timeout)


class _Refused(Exception):
    pass


class KeysUnavailable(Exception):
    """T15: the app did not give a key (it did not answer); not a verdict on the request, so it is never the clear
    request_unauthenticated. Raised through `admit` and `handle`; the server link sends nothing for it."""


class Executor:
    """The executor side of 8.3. `enc_private_key`: the executor's X25519 key (32 raw bytes, or a callable that gives them
    per request, T15) whose public half is in the token string; `request_key_for(token_id)`: the request key of a token this executor made, or None (T14 keeps them
    in the Keychain; a revoked token has none); `record`: the AskRecord of this process; `rules`: apps_rules.load()."""

    def __init__(self, executor_id: str, enc_private_key, request_key_for: Callable[[str], Optional[bytes]],
                 record, rules: dict, clock: Callable[[], float]):
        skew = rules["limits"]["ask_clock_skew_s"]
        if isinstance(skew, bool) or not isinstance(skew, int) or skew <= 0:
            raise ValueError("ask_clock_skew_s")
        self.executor_id = executor_id
        self._sk = enc_private_key
        self._key_for = request_key_for
        self.record = record
        self.rules = rules
        self.skew_s = skew
        self.clock = clock

    def _trusted(self, envelope) -> dict:
        """Steps 1 to 4: the parsed request, or _Refused. Nothing here is told apart in the answer."""
        try:
            env = A.parse_envelope(envelope)
            if env["executor_id"] != self.executor_id:
                raise _Refused()
            key = self._key_for(env["token_id"])
            if not key:
                raise _Refused()
            sk = self._sk() if callable(self._sk) else self._sk      # T15: the app gives the key per request
            plaintext = ac.open_sealed(_b64(env["sealed"]), sk, "ask", env["token_id"], env["executor_id"])
            req = A.parse_request(json.loads(plaintext.decode("utf-8")))
            if (req["token_id"], req["executor_id"]) != (env["token_id"], env["executor_id"]):
                raise _Refused()
            if not ac.proof_ok(_b64(req["proof"]), key, **_proof_fields(req)):
                raise _Refused()
            reply_key = _b64(req["reply_key"])
            if len(reply_key) != REPLY_KEY_LENGTH:
                raise _Refused()
            # a 32-byte key can still be unusable (a low-order point): seal to it once now, so no ask runs whose
            # answer could not be sealed
            ac.seal(b"", reply_key, "result", req["token_id"], req["executor_id"])
            return req
        except KeysUnavailable:
            raise
        except Exception:  # noqa: BLE001  any failure before the proof and the reply key stand is one answer
            raise _Refused()

    def _seal(self, req: dict, result: dict) -> Reply:
        sealed = ac.seal(json.dumps(result).encode("utf-8"), _b64(req["reply_key"]), "result", req["token_id"],
                         req["executor_id"])
        status = int(result["status"]) if "type" in result else 200
        return Reply(status, sealed=base64.b64encode(sealed).decode("ascii"))

    def admit(self, envelope):
        """T15: the checks of 8.3 alone, so the server link takes a queue slot only for a trusted request.
        (Reply, None) when the request is refused or answered without the record (the two clear 401s, a sealed
        input_too_large); (None, req) when it may run (`answer`)."""
        try:
            req = self._trusted(envelope)
        except _Refused:
            return Reply(401, clear=dict(UNAUTHENTICATED)), None
        now = self.clock()
        at = _epoch(req["issued_at"])
        if at is None or abs(now - at) > self.skew_s:
            return Reply(401, clear={"type": "request_expired", "title": "Request expired", "status": 401,
                                     "executor_time": _utc(now)}), None
        too_large = apps_rules.check_input(req["messages"], self.rules)
        if too_large is not None:
            return self._seal(req, too_large), None
        return None, req

    def busy(self, req: dict) -> Reply:
        """T15 (4.4, 6.2): executor_busy sealed to the trusted request (a full queue, a record that cannot be
        written); the server sees only the outer 503."""
        return self._seal(req, {"type": "executor_busy", "title": "Executor busy", "status": 503,
                                "retry_after": self.rules["limits"]["busy_retry_after_s"]})

    def answer(self, req: dict, go_for: Callable[[dict], Callable]) -> Reply:
        """A trusted request (from `admit`) through the ask record. T15: whatever the record or the run raises is an
        answer of 6.2, sealed: a run that raised after its `started` line is the ask_outcome_unknown its retries get
        (5.6); a record that cannot be written or read (no call was made) is executor_busy."""
        try:
            go = go_for(req)
            # PB-412 (T20): the token's daily number of asks rides on the `go` the link built from the token's settings
            out = self.record.ask(req, go, daily_limit=getattr(go, "daily_limit", self.rules["limits"]["rate_per_day"]))
        except Exception:  # noqa: BLE001  never a raw error to the relay, never its text
            try:
                out = self.record.known(req)
            except Exception:  # noqa: BLE001
                out = None
            if out is None:
                return self.busy(req)
        if hasattr(out, "wait") and not isinstance(out, dict):        # ask_record.Pending: 202, sealed when done

            def waiter(timeout):
                done = out.wait(timeout)
                return None if done is None else self._seal(req, done)
            return Reply(202, waiter=waiter)
        return self._seal(req, out)

    def handle(self, envelope, go_for: Callable[[dict], Callable]) -> Reply:
        """One request from the relay. `go_for(req)` gives the `go` of AskRecord.ask for a trusted request; it is
        called only after every check of 8.3 passed."""
        reply, req = self.admit(envelope)
        return reply if reply is not None else self.answer(req, go_for)
