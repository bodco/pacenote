"""PB-162 T1: the crypto of the AI routes for other apps (spec 8.1, 8.3) in the Python reference client.

One shared vector file, Fixtures/pb162_crypto_vectors.json, is read here and by CoreChecks (AppsCryptoChecks.swift):
Python seals and Swift opens, Swift seals and Python opens, a changed byte fails, a wrong token or executor id fails.
The Python part of the file is made by pb162_vector_gen.py, an RFC 9180 seal written by hand and checked against the
RFC's own vector, so it does not rest on the module under test.
"""
import base64
import hashlib
import json

import pytest

import pb162_vector_gen as gen
from livetips_m0 import apps_crypto as ac

V = json.loads(gen.VECTORS.read_text(encoding="utf-8"))
b = bytes.fromhex
K = V["keys"]
P = V["proof"]


def _proof_args(**over):
    a = dict(token_id=P["token_id"], executor_id=P["executor_id"], client_request_id=P["client_request_id"],
             issued_at=P["issued_at"], reply_key=P["reply_key"], body_rest=P["body_rest"].encode())
    a.update(over)
    return a


def _flip(data, i):
    out = bytearray(data)
    out[i] ^= 0x01
    return bytes(out)


def _recipient_sk(entry):
    return b(K["executor_enc_sk"] if entry["recipient"] == "executor_enc" else K["reply_sk"])


# ---------------------------------------------------------------- the file itself

def test_hand_reference_matches_rfc9180_a21():
    r = V["rfc9180_a21"]
    enc, shared, key, nonce = gen.rfc9180_context(b(r["skEm"]), b(r["pkRm"]), b(r["info"]))
    assert enc.hex() == r["pkEm"] and shared.hex() == r["shared_secret"]
    assert key.hex() == r["key"] and nonce.hex() == r["base_nonce"]
    sealed = gen.rfc9180_seal(b(r["skEm"]), b(r["pkRm"]), b(r["info"]), b(r["aad"]), b(r["pt"]))
    assert sealed[32:].hex() == r["ct"]
    assert gen.rfc9180_open(b(r["skRm"]), b(r["pkEm"]) + b(r["ct"]), b(r["info"]), b(r["aad"])) == b(r["pt"])


def test_vector_file_is_what_the_generator_makes():
    made = gen.make(V)
    assert made == V, "Fixtures/pb162_crypto_vectors.json drifted from pb162_vector_gen.py make"


def test_suite_is_the_one_in_the_spec():
    s = V["suite"]
    assert (s["kem_id"], s["kdf_id"], s["aead_id"], s["mode"]) == (0x0020, 0x0001, 0x0003, "base")
    assert (ac.KEM_ID, ac.KDF_ID, ac.AEAD_ID, ac.ENC_LENGTH) == (0x0020, 0x0001, 0x0003, 32)
    assert ac.LABELS == V["labels"]


# ---------------------------------------------------------------- HKDF split, HMAC proof

def test_token_secret_splits_into_bearer_and_request_key():
    t = V["token"]
    bearer, request_key = ac.split_token_secret(b(t["secret"]))
    assert bearer.hex() == t["server_bearer"] and request_key.hex() == t["request_key"]
    assert bearer != request_key and len(bearer) == len(request_key) == 32
    with pytest.raises(ValueError):
        ac.split_token_secret(b"short")


def test_proof_matches_the_vector():
    rk = b(V["token"]["request_key"])
    assert hashlib.sha256(P["body_rest"].encode()).hexdigest() == P["body_rest_sha256"]
    assert ac.proof_input(**_proof_args()).hex() == P["input"]
    assert ac.proof(rk, **_proof_args()).hex() == P["proof"]
    assert ac.proof_ok(b(P["proof"]), rk, **_proof_args())


@pytest.mark.parametrize("field,value", [
    ("token_id", "tok_02"), ("executor_id", "ex_02"), ("client_request_id", "b3a0c1d3"),
    ("issued_at", "2026-12-03T10:15:01Z"), ("reply_key", "AAAA"), ("body_rest", b'{"job":"ask"}'),
])
def test_proof_fails_when_any_field_changes(field, value):
    rk = b(V["token"]["request_key"])
    assert not ac.proof_ok(b(P["proof"]), rk, **_proof_args(**{field: value}))


def test_proof_fails_with_the_server_bearer_or_a_changed_proof():
    t = V["token"]
    assert not ac.proof_ok(b(P["proof"]), b(t["server_bearer"]), **_proof_args())
    assert not ac.proof_ok(_flip(b(P["proof"]), 31), b(t["request_key"]), **_proof_args())
    assert not ac.proof_ok(b(P["proof"])[:16], b(t["request_key"]), **_proof_args())


def test_proof_fields_cannot_slide_into_each_other():
    rk = b(V["token"]["request_key"])
    a = ac.proof(rk, **_proof_args(token_id="tok_0", executor_id="1ex_01"))
    assert a != ac.proof(rk, **_proof_args(token_id="tok_01", executor_id="ex_01"))


# ---------------------------------------------------------------- HPKE seal and open

@pytest.mark.parametrize("i", [0, 1])
def test_python_vectors_open(i):
    e = V["sealed"][i]
    pt = ac.open_sealed(base64.b64decode(e["sealed_b64"]), _recipient_sk(e), e["purpose"], e["token_id"], e["executor_id"])
    assert pt == e["plaintext"].encode()


def test_module_seal_opens_with_the_hand_reference_and_back():
    pt = "What should I ask Emily about the pilot?".encode()
    pk = b(K["executor_enc_pk"])
    sealed = ac.seal(pt, pk, "ask", "tok_01", "ex_01")
    assert len(sealed) == ac.ENC_LENGTH + len(pt) + 16
    info = gen.info_bytes(V["labels"]["ask_info"], "tok_01", "ex_01")
    assert gen.rfc9180_open(b(K["executor_enc_sk"]), sealed, info) == pt     # RFC layout, empty associated data
    assert ac.open_sealed(sealed, b(K["executor_enc_sk"]), "ask", "tok_01", "ex_01") == pt
    assert ac.seal(pt, pk, "ask", "tok_01", "ex_01")[:32] != sealed[:32], "a fresh ephemeral key per message"


@pytest.mark.parametrize("where", ["enc", "ciphertext", "tag"])
def test_a_changed_byte_fails(where):
    e = V["sealed"][0]
    raw = base64.b64decode(e["sealed_b64"])
    i = {"enc": 3, "ciphertext": 40, "tag": len(raw) - 1}[where]
    with pytest.raises(ac.OpenFailed):
        ac.open_sealed(_flip(raw, i), _recipient_sk(e), e["purpose"], e["token_id"], e["executor_id"])


@pytest.mark.parametrize("change", [{"token_id": "tok_02"}, {"executor_id": "ex_02"}, {"purpose": "result"}])
def test_wrong_associated_data_fails(change):
    e = dict(V["sealed"][0], **change)
    with pytest.raises(ac.OpenFailed):
        ac.open_sealed(base64.b64decode(V["sealed"][0]["sealed_b64"]), b(K["executor_enc_sk"]),
                       e["purpose"], e["token_id"], e["executor_id"])


def test_wrong_key_short_input_and_unknown_purpose_fail():
    raw = base64.b64decode(V["sealed"][0]["sealed_b64"])
    with pytest.raises(ac.OpenFailed):
        ac.open_sealed(raw, b(K["reply_sk"]), "ask", "tok_01", "ex_01")
    with pytest.raises(ac.OpenFailed):
        ac.open_sealed(raw[:40], b(K["executor_enc_sk"]), "ask", "tok_01", "ex_01")
    with pytest.raises(ValueError):
        ac.info("routes", "tok_01", "ex_01")


# ---------------------------------------------------------------- Ed25519

def test_ed25519_vector_signs_and_verifies():
    s = V["signed"][0]
    seed = b(K["executor_sign_seed"])
    assert ac.signing_public_key(seed).hex() == K["executor_sign_pk"]
    assert ac.sign(seed, s["message"].encode()).hex() == s["signature"]       # Ed25519 here is deterministic
    assert ac.verify(b(K["executor_sign_pk"]), s["message"].encode(), b(s["signature"]))
    assert not ac.verify(b(K["executor_sign_pk"]), s["message"].encode() + b" ", b(s["signature"]))
    assert not ac.verify(b(K["executor_sign_pk"]), s["message"].encode(), _flip(b(s["signature"]), 0))
    assert not ac.verify(b(K["executor_sign_pk"])[:31], s["message"].encode(), b(s["signature"]))


# ---------------------------------------------------------------- Swift seals, Python opens (recorded on the Mac)

def test_swift_vectors_are_recorded():
    sw = V["swift"]
    assert sw["sealed"] and sw["signed"], ("no Swift-made vectors yet: run CoreChecks on the Mac and record its "
                                           "PB162_SWIFT_VECTORS line with pb162_vector_gen.py record")


def test_swift_sealed_opens_in_python():
    for e in V["swift"]["sealed"]:
        pt = ac.open_sealed(base64.b64decode(e["sealed_b64"]), _recipient_sk(e), e["purpose"], e["token_id"], e["executor_id"])
        assert pt == e["plaintext"].encode()
        with pytest.raises(ac.OpenFailed):
            ac.open_sealed(_flip(base64.b64decode(e["sealed_b64"]), 40), _recipient_sk(e), e["purpose"], e["token_id"],
                           e["executor_id"])


def test_swift_signatures_verify_in_python():
    for s in V["swift"]["signed"]:
        assert ac.verify(b(K["executor_sign_pk"]), s["message"].encode(), b(s["signature"]))
        assert not ac.verify(b(K["executor_sign_pk"]), s["message"].encode() + b"x", b(s["signature"]))


def test_the_library_is_a_named_requirement():
    req = (gen.VECTORS.parents[1] / "spikes" / "m0" / "requirements.txt").read_text(encoding="utf-8")
    assert "cryptography>=47" in req
