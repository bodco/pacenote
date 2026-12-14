"""PB-162 T1: the shared crypto test vectors (Fixtures/pb162_crypto_vectors.json), made independently of the code they test.

The HPKE seal here is written by hand from RFC 9180 (base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256,
ChaCha20-Poly1305) on the primitives of `cryptography`, with a fixed ephemeral key so the bytes are reproducible. The
same function is checked against the RFC's own vector A.2.1 (test_apps_crypto_pb162.py), so the file does not rest on
livetips_m0.apps_crypto, which uses the library's HPKE.

    python pb162_vector_gen.py make            # rewrite the Python part of the file (keeps the "swift" part)
    python pb162_vector_gen.py record LOG      # copy the PB162_SWIFT_VECTORS line of a CoreChecks log into "swift"

Every key in the file is a test key derived from a public label; none is used anywhere else.
"""
import base64
import hashlib
import hmac
import json
import struct
import sys
from pathlib import Path

VECTORS = Path(__file__).absolute().parents[3] / "Fixtures" / "pb162_crypto_vectors.json"

KEM_ID, KDF_ID, AEAD_ID = 0x0020, 0x0001, 0x0003
MODE_BASE = 0


# ---------------------------------------------------------------- RFC 9180 by hand (test reference only)

def _extract(salt, ikm):
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def _expand(prk, info, length):
    out, t, i = b"", b"", 1
    while len(out) < length:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        out += t
        i += 1
    return out[:length]


def _labeled_extract(suite_id, salt, label, ikm):
    return _extract(salt, b"HPKE-v1" + suite_id + label + ikm)


def _labeled_expand(suite_id, prk, label, info, length):
    return _expand(prk, struct.pack(">H", length) + b"HPKE-v1" + suite_id + label + info, length)


def _x25519(sk, pk):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    return X25519PrivateKey.from_private_bytes(sk).exchange(X25519PublicKey.from_public_bytes(pk))


def x25519_public(sk):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return X25519PrivateKey.from_private_bytes(sk).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def rfc9180_context(sk_e, pk_r, info):
    """(enc, shared_secret, key, base_nonce) of a base-mode sender with the ephemeral private key sk_e."""
    kem_suite = b"KEM" + struct.pack(">H", KEM_ID)
    enc = x25519_public(sk_e)
    dh = _x25519(sk_e, pk_r)
    eae_prk = _labeled_extract(kem_suite, b"", b"eae_prk", dh)
    shared = _labeled_expand(kem_suite, eae_prk, b"shared_secret", enc + pk_r, 32)
    suite = b"HPKE" + struct.pack(">HHH", KEM_ID, KDF_ID, AEAD_ID)
    psk_id_hash = _labeled_extract(suite, b"", b"psk_id_hash", b"")
    info_hash = _labeled_extract(suite, b"", b"info_hash", info)
    ctx = bytes([MODE_BASE]) + psk_id_hash + info_hash
    secret = _labeled_extract(suite, shared, b"secret", b"")
    key = _labeled_expand(suite, secret, b"key", ctx, 32)
    nonce = _labeled_expand(suite, secret, b"base_nonce", ctx, 12)
    return enc, shared, key, nonce


def rfc9180_open(sk_r, sealed, info, aad=b""):
    """Single-shot open (sequence 0) of enc || ciphertext; raises on any change."""
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    kem_suite = b"KEM" + struct.pack(">H", KEM_ID)
    enc, ct = sealed[:32], sealed[32:]
    pk_r = x25519_public(sk_r)
    eae_prk = _labeled_extract(kem_suite, b"", b"eae_prk", _x25519(sk_r, enc))
    shared = _labeled_expand(kem_suite, eae_prk, b"shared_secret", enc + pk_r, 32)
    suite = b"HPKE" + struct.pack(">HHH", KEM_ID, KDF_ID, AEAD_ID)
    ctx = bytes([MODE_BASE]) + _labeled_extract(suite, b"", b"psk_id_hash", b"") + _labeled_extract(suite, b"", b"info_hash", info)
    secret = _labeled_extract(suite, shared, b"secret", b"")
    key = _labeled_expand(suite, secret, b"key", ctx, 32)
    nonce = _labeled_expand(suite, secret, b"base_nonce", ctx, 12)
    return ChaCha20Poly1305(key).decrypt(nonce, ct, aad or None)


def rfc9180_seal(sk_e, pk_r, info, aad, plaintext):
    """Single-shot seal (sequence 0): enc || ciphertext."""
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    enc, _, key, nonce = rfc9180_context(sk_e, pk_r, info)
    return enc + ChaCha20Poly1305(key).encrypt(nonce, plaintext, aad or None)


# ---------------------------------------------------------------- the Pacenote encodings, written out again

def lp(b):
    return struct.pack(">I", len(b)) + b


def info_bytes(label, token_id, executor_id):
    return label.encode() + lp(token_id.encode()) + lp(executor_id.encode())


def test_key(label):
    return hashlib.sha256(("pacenote pb162 test vector: " + label).encode()).digest()


def _hkdf(secret, label):
    return _expand(_extract(b"", secret), label.encode(), 32)


def _ed25519(seed, message):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    k = Ed25519PrivateKey.from_private_bytes(seed)
    return k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw), k.sign(message)


LABELS = {
    "ask_info": "pacenote/v1/ai/ask",
    "result_info": "pacenote/v1/ai/result",
    "server_bearer": "pacenote/v1/ai/token/server-bearer",
    "request_key": "pacenote/v1/ai/token/request-key",
    "proof": "pacenote/v1/ai/proof",
}


def make(old=None):
    h = lambda b: b.hex()   # noqa: E731
    enc_sk, reply_sk, sign_seed = test_key("executor encryption key"), test_key("reply key"), test_key("executor signing key")
    enc_pk, reply_pk = x25519_public(enc_sk), x25519_public(reply_sk)
    sign_pk, _ = _ed25519(sign_seed, b"")
    token_id, executor_id = "tok_01", "ex_01"
    secret = test_key("token secret")
    bearer, request_key = _hkdf(secret, LABELS["server_bearer"]), _hkdf(secret, LABELS["request_key"])
    reply_key = base64.b64encode(reply_pk).decode()
    body_rest = '{"job":"ask","messages":[{"role":"user","content":"Ask Emily about the pilot / the café rollout"}]}'
    body_hash = hashlib.sha256(body_rest.encode()).digest()
    fields = [token_id, executor_id, "b3a0c1d2", "2026-12-03T10:15:00Z", reply_key]
    proof_input = LABELS["proof"].encode() + b"".join(lp(f.encode()) for f in fields) + lp(body_hash)
    proof = hmac.new(request_key, proof_input, hashlib.sha256).digest()
    ask_pt = json.dumps({"token_id": token_id, "executor_id": executor_id, "client_request_id": "b3a0c1d2",
                         "messages": [{"role": "user", "content": "What should I ask Mike about the pilot?"}]})
    result_pt = json.dumps({"ask_id": "ask_01", "status": "answered", "answer": {"text": "Ask whether the pilot accounts are open."}})
    sealed = [
        {"by": "python", "purpose": "ask", "recipient": "executor_enc", "token_id": token_id, "executor_id": executor_id,
         "plaintext": ask_pt,
         "sealed_b64": base64.b64encode(rfc9180_seal(test_key("ephemeral 1"), enc_pk,
                                                     info_bytes(LABELS["ask_info"], token_id, executor_id), b"", ask_pt.encode())).decode()},
        {"by": "python", "purpose": "result", "recipient": "reply", "token_id": token_id, "executor_id": executor_id,
         "plaintext": result_pt,
         "sealed_b64": base64.b64encode(rfc9180_seal(test_key("ephemeral 2"), reply_pk,
                                                     info_bytes(LABELS["result_info"], token_id, executor_id), b"", result_pt.encode())).decode()},
    ]
    routes_body = '{"as_of":"2026-12-03T10:15:30Z","routes":[]}'
    _, sig = _ed25519(sign_seed, routes_body.encode())
    return {
        "about": "PB-162 T1 shared crypto test vectors (spec docs/specs/PB-162-ai-routes-v1.md, 8.1 and 8.3). Test keys only, "
                 "each derived from a public label. Made by spikes/m0/tests/pb162_vector_gen.py; the swift part is recorded "
                 "from a CoreChecks run on the Mac (PB162_SWIFT_VECTORS line).",
        "suite": {"mode": "base", "kem": "DHKEM(X25519, HKDF-SHA256)", "kdf": "HKDF-SHA256", "aead": "ChaCha20-Poly1305",
                  "kem_id": KEM_ID, "kdf_id": KDF_ID, "aead_id": AEAD_ID, "enc_length": 32,
                  "wire": "base64(enc || ciphertext), standard alphabet with padding",
                  "binding": "token_id and executor_id are bound through the HPKE info: label || lp(token_id) || lp(executor_id), "
                             "lp = 4-byte big-endian length then UTF-8; the AEAD associated data is empty"},
        "labels": LABELS,
        "keys": {"executor_enc_sk": h(enc_sk), "executor_enc_pk": h(enc_pk), "reply_sk": h(reply_sk), "reply_pk": h(reply_pk),
                 "executor_sign_seed": h(sign_seed), "executor_sign_pk": h(sign_pk)},
        "token": {"token_id": token_id, "executor_id": executor_id, "secret": h(secret),
                  "hkdf": "HKDF-SHA256, empty salt, info = the label, 32 bytes",
                  "server_bearer": h(bearer), "request_key": h(request_key)},
        "proof": {"token_id": token_id, "executor_id": executor_id, "client_request_id": "b3a0c1d2",
                  "issued_at": "2026-12-03T10:15:00Z", "reply_key": reply_key, "body_rest": body_rest,
                  "body_rest_sha256": h(body_hash),
                  "input": h(proof_input), "proof": h(proof),
                  "rule": "HMAC-SHA256(request_key, label || lp(token_id) || lp(executor_id) || lp(client_request_id) || "
                          "lp(issued_at) || lp(reply_key) || lp(SHA-256(body_rest))); body_rest is bytes here, its "
                          "canonical encoding is set in T13"},
        "sealed": sealed,
        "signed": [{"by": "python", "message": routes_body, "signature": h(sig)}],
        "rfc9180_a21": {
            "about": "RFC 9180 appendix A.2.1, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20Poly1305, base mode, sequence 0",
            "info": "4f6465206f6e2061204772656369616e2055726e",
            "skEm": "f4ec9b33b792c372c1d2c2063507b684ef925b8c75a42dbcbf57d63ccd381600",
            "pkEm": "1afa08d3dec047a643885163f1180476fa7ddb54c6a8029ea33f95796bf2ac4a",
            "skRm": "8057991eef8f1f1af18f4a9491d16a1ce333f695d4db8e38da75975c4478e0fb",
            "pkRm": "4310ee97d88cc1f088a5576c77ab0cf5c3ac797f3d95139c6c84b5429c59662a",
            "shared_secret": "0bbe78490412b4bbea4812666f7916932b828bba79942424abb65244930d69a7",
            "key": "ad2744de8e17f4ebba575b3f5f5a8fa1f69c2a07f6e7500bc60ca6e3e3ec1c91",
            "base_nonce": "5c4d98150661b848853b547f",
            "aad": "436f756e742d30",
            "pt": "4265617574792069732074727574682c20747275746820626561757479",
            "ct": "1c5250d8034ec2b784ba2cfd69dbdb8af406cfe3ff938e131f0def8c8b60b4db21993c62ce81883d2dd1b51a28",
        },
        "swift": (old or {}).get("swift") or {"sealed": [], "signed": []},
    }


def record(log_path):
    text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    try:
        text = json.loads(text).get("log") or ""   # the --json file of mac_build.py
    except (ValueError, AttributeError):
        pass                                       # a plain CoreChecks log
    line = next((l for l in text.splitlines() if l.startswith("PB162_SWIFT_VECTORS ")), None)
    if not line:
        sys.exit("no PB162_SWIFT_VECTORS line in " + log_path)
    data = json.loads(VECTORS.read_text(encoding="utf-8"))
    data["swift"] = json.loads(line.split(" ", 1)[1])
    VECTORS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "make":
        old = json.loads(VECTORS.read_text(encoding="utf-8")) if VECTORS.exists() else None
        VECTORS.write_text(json.dumps(make(old), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    elif len(sys.argv) == 3 and sys.argv[1] == "record":
        record(sys.argv[2])
    else:
        sys.exit(__doc__)
