"""PB-162 T13 (docs/specs/PB-162-ai-routes-v1.md 8.3, 5.6, 6.2; 13 AC3 request origin row): the executor's seal and
proof. Order: open the seal, check the proof, check issued_at against ask_clock_skew, then the ask record. Every origin
case is refused before the record and before any provider call (fake legs that count `complete`, and no `started`
line in state/ai-asks.jsonl). Keys are made at run time, never written here."""
import base64
import json
import threading
from datetime import datetime, timezone

import pytest

from livetips_m0 import apps_ask as A
from livetips_m0 import apps_crypto as ac
from livetips_m0 import apps_rules
from livetips_m0 import apps_seal as S
from livetips_m0 import routing as R
from livetips_m0.ask_gate import AskGate
from livetips_m0.ask_record import AskRecord
from livetips_m0.providers import Completion, Provider

MODEL = "claude-sonnet-5-5"
NOW = datetime(2026, 12, 3, 10, 15, 0, tzinfo=timezone.utc).timestamp()
CANARY_Q = "canary-question-5e21 What should I ask Emily Clark?"
CANARY_A = "canary-answer-0c4d Ask Mike about the pilot."


def b64(x):
    return base64.b64encode(x).decode()


def _x25519():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
    sk = X25519PrivateKey.generate()
    return (sk.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()),
            sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Leg(Provider):
    def __init__(self, hold=None):
        self.calls, self.hold = 0, hold
        self.started = threading.Event()

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        self.calls += 1
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        return Completion(model=model, t_start=0.0, t_done=0.0, text=CANARY_A, input_tokens=40, output_tokens=12)


class World:
    """One executor `ex_01` with two tokens it made (tok_01, tok_02), the client app's secrets, a fake clock and a
    free `local` leg that counts its calls."""

    def __init__(self, tmp_path):
        import os
        self.tmp = tmp_path
        self.enc_sk, self.enc_pk = _x25519()
        self.secrets = {t: os.urandom(32) for t in ("tok_01", "tok_02")}
        self.keys = {t: ac.split_token_secret(s) for t, s in self.secrets.items()}   # (server bearer, request key)
        self.clock = Clock()
        self.leg = Leg()
        self.rules = apps_rules.load()
        self.record = AskRecord(str(tmp_path), self.rules, clock=self.clock, timer=lambda d, fn: None)
        self.ex = S.Executor("ex_01", self.enc_sk, lambda t: self.keys[t][1] if t in self.keys else None,
                             self.record, self.rules, clock=self.clock)

    def go(self, req):
        def run(ask_id, on_call):
            rec = R.CallRecorder(on_call=on_call)
            g = AskGate(mode=req["fallback"]["mode"], rules=self.rules, plan_switches={}, platform="macos")
            rp = R.RoutedProvider("ask", "local", {"local": self.leg}, state=R.RouteState(str(self.tmp / "ai-routes.json")),
                                  chain=["local"], recorder=rec, gate=g)
            return A.run(req, rp, rec, model=MODEL, ask_id=ask_id, limits={"as_of": "2026-12-03T10:15:03Z", "routes": []},
                         executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)
        return run

    def handle(self, envelope):
        return self.ex.handle(envelope, self.go)

    def started_lines(self):
        p = self.tmp / "ai-asks.jsonl"
        if not p.exists():
            return []
        return [o for o in (json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()) if o["event"] == "started"]


def plain(token_id="tok_01", executor_id="ex_01", crid="b3a0c1d2", issued_at="2026-12-03T10:15:00Z", reply_pk=None,
          content=CANARY_Q, **over):
    d = {"token_id": token_id, "executor_id": executor_id, "client_request_id": crid, "issued_at": issued_at,
         "reply_key": b64(reply_pk) if reply_pk is not None else "", "job": "ask",
         "messages": [{"role": "user", "content": content}], "max_output_tokens": 800,
         "fallback": {"mode": "free_only"}, "routes": None}
    d.update(over)
    return d


def client_request(w, *, proof_key=None, seal_to=None, outer_token=None, outer_executor=None, **kw):
    """What the reference client sends: the plaintext with its proof, sealed to the executor, in the outer envelope.
    Returns (envelope, reply secret key)."""
    reply_sk, reply_pk = _x25519()
    d = plain(reply_pk=reply_pk, **kw)
    key = proof_key if proof_key is not None else w.keys[d["token_id"]][1]
    d["proof"] = b64(S.request_proof(key, d))
    tok, ex = outer_token or d["token_id"], outer_executor or d["executor_id"]
    sealed = ac.seal(json.dumps(d).encode(), seal_to or w.enc_pk, "ask", tok, ex)
    return {"token_id": tok, "executor_id": ex, "sealed": b64(sealed), "stream": False}, reply_sk


def open_reply(reply, reply_sk, token_id="tok_01", executor_id="ex_01"):
    return json.loads(ac.open_sealed(base64.b64decode(reply.sealed), reply_sk, "result", token_id, executor_id))


UNAUTH = {"type": "request_unauthenticated", "title": "Request unauthenticated", "status": 401}


def assert_refused_before_the_record(w, reply, problem=UNAUTH):
    assert reply.sealed is None
    assert reply.clear == problem
    assert reply.status == problem["status"]
    assert w.leg.calls == 0
    assert w.started_lines() == []


# --- the happy path ---------------------------------------------------------------------------------------------------

def test_a_valid_request_is_answered_and_sealed_to_its_reply_key(tmp_path):
    w = World(tmp_path)
    env, reply_sk = client_request(w)
    reply = w.handle(env)
    assert reply.clear is None and reply.status == 200
    out = open_reply(reply, reply_sk)
    assert out["status"] == "answered" and out["answer"]["text"] == CANARY_A
    assert w.leg.calls == 1 and len(w.started_lines()) == 1
    # the sealed result opens only with the reply key and only for this token and executor
    other_sk, _ = _x25519()
    with pytest.raises(ac.OpenFailed):
        open_reply(reply, other_sk)
    with pytest.raises(ac.OpenFailed):
        open_reply(reply, reply_sk, token_id="tok_02")
    assert CANARY_A.encode() not in base64.b64decode(reply.sealed)


# --- the request origin rows of 13 (AC3) ------------------------------------------------------------------------------

def test_a_token_the_executor_never_made_is_unauthenticated(tmp_path):
    import os
    w = World(tmp_path)
    w.keys["tok_99"] = ac.split_token_secret(os.urandom(32))   # the client has keys, the executor does not know them
    env, _ = client_request(w, token_id="tok_99")
    del w.keys["tok_99"]
    assert_refused_before_the_record(w, w.handle(env))


def test_a_relay_with_the_server_bearer_but_no_request_key_is_unauthenticated(tmp_path):
    w = World(tmp_path)
    bearer = w.keys["tok_01"][0]
    env, _ = client_request(w, proof_key=bearer)               # sealed right, proved with the only key the relay has
    assert_refused_before_the_record(w, w.handle(env))


@pytest.mark.parametrize("where", [0, 31, 32, 40, -1])
def test_one_changed_byte_of_the_sealed_body_is_unauthenticated(tmp_path, where):
    w = World(tmp_path)
    env, _ = client_request(w)
    raw = bytearray(base64.b64decode(env["sealed"]))
    raw[where] ^= 0x01
    env["sealed"] = b64(bytes(raw))
    assert_refused_before_the_record(w, w.handle(env))


@pytest.mark.parametrize("outer", [{"outer_token": "tok_02"}, {"outer_executor": "ex_02"}])
def test_a_request_re_addressed_by_the_relay_is_unauthenticated(tmp_path, outer):
    w = World(tmp_path)
    env, _ = client_request(w)
    env.update({"token_id": outer.get("outer_token", env["token_id"]),
                "executor_id": outer.get("outer_executor", env["executor_id"])})
    assert_refused_before_the_record(w, w.handle(env))


def test_a_holder_of_one_token_cannot_speak_for_another_token(tmp_path):
    """HPKE base mode does not authenticate the sender: the holder of tok_02 can seal under the outer id tok_01. The
    inner ids must equal the outer ones, and the proof is checked with the key of that one id."""
    w = World(tmp_path)
    env, _ = client_request(w, token_id="tok_02", outer_token="tok_01")
    assert_refused_before_the_record(w, w.handle(env))
    env, _ = client_request(w, token_id="tok_01", proof_key=w.keys["tok_02"][1])
    assert_refused_before_the_record(w, w.handle(env))


def test_a_request_6_minutes_old_is_expired_in_clear(tmp_path):
    w = World(tmp_path)
    env, _ = client_request(w, issued_at="2026-12-03T10:09:00Z")
    reply = w.handle(env)
    assert_refused_before_the_record(w, reply, {"type": "request_expired", "title": "Request expired", "status": 401,
                                                "executor_time": "2026-12-03T10:15:00Z"})


def test_a_request_6_minutes_in_the_future_is_expired_too(tmp_path):
    w = World(tmp_path)
    env, _ = client_request(w, issued_at="2026-12-03T10:21:00Z")
    assert w.handle(env).clear["type"] == "request_expired"
    assert w.leg.calls == 0


def test_issued_at_at_the_edge_of_the_skew_passes(tmp_path):
    w = World(tmp_path)
    env, _ = client_request(w, issued_at="2026-12-03T10:10:00Z")
    assert w.handle(env).status == 200 and w.leg.calls == 1


def test_a_byte_for_byte_replay_is_a_retry_of_a_known_id_with_no_new_call(tmp_path):
    w = World(tmp_path)
    env, reply_sk = client_request(w)
    first = open_reply(w.handle(env), reply_sk)
    w.clock.t += 60
    again = w.handle(dict(env))
    assert w.leg.calls == 1 and len(w.started_lines()) == 1
    assert open_reply(again, reply_sk) == first
    # the same bytes after the skew window are refused for age, before the record
    w.clock.t = NOW + 6 * 60
    late = w.handle(dict(env))
    assert late.clear["type"] == "request_expired" and w.leg.calls == 1


def test_a_fresh_retry_gets_the_held_answer_sealed_to_its_own_reply_key(tmp_path):
    w = World(tmp_path)
    env1, sk1 = client_request(w)
    first = open_reply(w.handle(env1), sk1)
    w.clock.t += 120
    env2, sk2 = client_request(w, issued_at="2026-12-03T10:17:00Z")
    reply = w.handle(env2)
    assert open_reply(reply, sk2) == first
    with pytest.raises(ac.OpenFailed):
        open_reply(reply, sk1)
    assert w.leg.calls == 1


def test_a_retry_while_the_ask_runs_is_202_and_resolves_sealed_to_the_retry_key(tmp_path):
    w = World(tmp_path)
    w.leg.hold = threading.Event()
    env1, sk1 = client_request(w)
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("r", w.handle(env1)))
    t.start()
    assert w.leg.started.wait(10)
    env2, sk2 = client_request(w, issued_at="2026-12-03T10:15:30Z")
    pending = w.handle(env2)
    assert pending.status == 202 and pending.sealed is None and pending.clear is None
    assert pending.wait(0.05) is None
    w.leg.hold.set()
    t.join(10)
    done = pending.wait(10)
    assert open_reply(done, sk2) == open_reply(box["r"], sk1)
    assert w.leg.calls == 1


def test_every_unauthenticated_cause_gives_the_same_clear_body(tmp_path):
    w = World(tmp_path)
    bodies = []
    env, _ = client_request(w)
    bodies.append(w.handle(dict(env, sealed="not base64 !")).clear)
    bodies.append(w.handle(dict(env, sealed=b64(b"short"))).clear)
    bodies.append(w.handle({"token_id": "tok_01"}).clear)                                   # not an envelope
    bodies.append(w.handle(dict(env, token_id="tok_77")).clear)                             # unknown token
    sealed = ac.seal(b"not json", w.enc_pk, "ask", "tok_01", "ex_01")
    bodies.append(w.handle(dict(env, sealed=b64(sealed))).clear)                            # not JSON inside
    d = plain(reply_pk=_x25519()[1], job="tips")
    d["proof"] = b64(S.request_proof(w.keys["tok_01"][1], dict(d, job="ask")))
    bodies.append(w.handle(dict(env, sealed=b64(ac.seal(json.dumps(d).encode(), w.enc_pk, "ask", "tok_01",
                                                       "ex_01")))).clear)                  # not an ask of 5.1
    for bad_reply in ("", "AAAA", "!!", b64(bytes(32))):                                   # no usable reply_key
        d = plain(reply_pk=b"x" * 32)
        d["reply_key"] = bad_reply or "x"
        d["proof"] = b64(S.request_proof(w.keys["tok_01"][1], d))
        bodies.append(w.handle(dict(env, sealed=b64(ac.seal(json.dumps(d).encode(), w.enc_pk, "ask", "tok_01",
                                                           "ex_01")))).clear)
    d = plain(reply_pk=_x25519()[1])
    d["proof"] = "!!"
    bodies.append(w.handle(dict(env, sealed=b64(ac.seal(json.dumps(d).encode(), w.enc_pk, "ask", "tok_01",
                                                       "ex_01")))).clear)                  # a proof that is not base64
    assert bodies == [UNAUTH] * len(bodies)
    assert w.leg.calls == 0 and w.started_lines() == []


def test_input_too_large_by_characters_is_sealed_and_makes_no_call(tmp_path):
    w = World(tmp_path)
    env, sk = client_request(w, content="x" * (w.rules["limits"]["max_input_chars"] + 1))
    reply = w.handle(env)
    assert reply.clear is None and reply.status == 413
    assert open_reply(reply, sk)["type"] == "input_too_large"
    assert w.leg.calls == 0 and w.started_lines() == []


# --- the canonical body the proof covers (8.3) ------------------------------------------------------------------------

def test_body_rest_covers_every_ask_field_and_tells_null_from_empty():
    base = A.parse_request(dict(plain(reply_pk=b"k" * 32), proof="p"))
    body = S.body_rest(base)
    for change in ({"routes": []}, {"routes": ["local"]}, {"max_output_tokens": 801}, {"fallback": {"mode": "chain"}},
                   {"messages": [{"role": "system", "content": CANARY_Q}]},
                   {"messages": [{"role": "user", "content": CANARY_Q + " "}]},
                   {"messages": [{"role": "user", "content": "What"}, {"role": "user", "content": " should"}]}):
        assert S.body_rest(dict(base, **change)) != body, change
    # an omitted fallback is free_only (5.1), so both prove the same
    raw = plain(reply_pk=b"k" * 32)
    del raw["fallback"]
    assert S.body_rest(A.parse_request(dict(raw, proof="p"))) == body
    # issued_at, reply_key and proof are not in the rest of the body (they are proof fields of their own)
    assert S.body_rest(dict(base, issued_at="x", reply_key="y", proof="z")) == body


def test_body_rest_vector():
    """A fixed vector with non-ASCII text, a quote, a newline and a slash, so a client app in another language can
    check its encoder (8.3 states the layout)."""
    req = {"job": "ask", "messages": [{"role": "system", "content": "Be brief."},
                                       {"role": "user", "content": "Café \"Q3\"\n a/b"}],
           "max_output_tokens": 800, "fallback": {"mode": "free_only"}, "routes": ["code", "local"]}
    expected = (b"\x00\x00\x00\x03ask"
                + b"\x00\x00\x00\x02"
                + b"\x00\x00\x00\x06system" + b"\x00\x00\x00\x09Be brief."
                + b"\x00\x00\x00\x04user" + b"\x00\x00\x00\x0f" + "Café \"Q3\"\n a/b".encode("utf-8")
                + b"\x00\x00\x00\x03800"
                + b"\x00\x00\x00\x09free_only"
                + b"\x01" + b"\x00\x00\x00\x02" + b"\x00\x00\x00\x04code" + b"\x00\x00\x00\x05local")
    assert S.body_rest(req) == expected
    assert S.body_rest(dict(req, routes=None))[-1:] == b"\x00"
