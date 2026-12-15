"""PB-162 T1: the crypto of the AI routes for other apps (spec docs/specs/PB-162-ai-routes-v1.md, 8.1 and 8.3), Python side.

This is the Python reference client's half; the executor's half is LiveTipsCore/AppsCrypto.swift. Both read the same
vectors (Fixtures/pb162_crypto_vectors.json).

- Seal: HPKE (RFC 9180) base mode, DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20-Poly1305, single shot, a fresh
  ephemeral key per message. Wire: enc (32 bytes) || ciphertext. `token_id` and `executor_id` are bound through the HPKE
  info (label || lp(token_id) || lp(executor_id)); the AEAD associated data is empty, because the single-shot HPKE of
  `cryptography` takes none. A message re-addressed to another token, executor or purpose does not open.
- Token split: HKDF-SHA256 of the 32-byte token secret, empty salt, two labels: the server bearer and the request key.
- Proof: HMAC-SHA256 with the request key over the length-prefixed fields and SHA-256 of the rest of the body (bytes;
  its canonical encoding is apps_seal.body_rest, T13).
- Ed25519 signing of the routes answer (6.1).

Library: `cryptography` 47.0.0 or later (its HPKE module first appears in 47.0.0). Imported inside the functions, so the
engine never needs it.
"""
import hashlib
import hmac
import struct

KEM_ID, KDF_ID, AEAD_ID = 0x0020, 0x0001, 0x0003
ENC_LENGTH = 32
SECRET_LENGTH = 32
LABELS = {
    "ask_info": "pacenote/v1/ai/ask",
    "result_info": "pacenote/v1/ai/result",
    "server_bearer": "pacenote/v1/ai/token/server-bearer",
    "request_key": "pacenote/v1/ai/token/request-key",
    "proof": "pacenote/v1/ai/proof",
}
PURPOSES = {"ask": LABELS["ask_info"], "result": LABELS["result_info"]}


class OpenFailed(Exception):
    """The seal did not open: wrong key, a changed byte, or another token, executor or purpose. No detail on purpose."""


def lp(data):
    """4-byte big-endian length, then the bytes: no field can slide into the next."""
    return struct.pack(">I", len(data)) + data


def info(purpose, token_id, executor_id):
    if purpose not in PURPOSES:
        raise ValueError("unknown purpose: %r" % (purpose,))
    return PURPOSES[purpose].encode() + lp(token_id.encode()) + lp(executor_id.encode())


def _suite():
    from cryptography.hazmat.primitives import hpke
    return hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)


def seal(plaintext, public_key, purpose, token_id, executor_id):
    """enc || ciphertext for the X25519 public key (32 raw bytes)."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    return _suite().encrypt(plaintext, X25519PublicKey.from_public_bytes(public_key), info(purpose, token_id, executor_id))


def open_sealed(sealed, private_key, purpose, token_id, executor_id):
    """The plaintext, or OpenFailed. private_key: 32 raw bytes of X25519."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    i = info(purpose, token_id, executor_id)
    if len(sealed) < ENC_LENGTH + 16:
        raise OpenFailed()
    try:
        return _suite().decrypt(sealed, X25519PrivateKey.from_private_bytes(private_key), i)
    except Exception as e:  # noqa: BLE001 (InvalidTag, a malformed key: all the same answer)
        raise OpenFailed() from e


def _hkdf(secret, label):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=label.encode()).derive(secret)


def split_token_secret(secret):
    """(server bearer, request key). The server keeps only a hash of the bearer; the request key never leaves."""
    if len(secret) != SECRET_LENGTH:
        raise ValueError("the token secret is %d bytes" % SECRET_LENGTH)
    return _hkdf(secret, LABELS["server_bearer"]), _hkdf(secret, LABELS["request_key"])


def proof_input(token_id, executor_id, client_request_id, issued_at, reply_key, body_rest):
    fields = (token_id, executor_id, client_request_id, issued_at, reply_key)
    return (LABELS["proof"].encode() + b"".join(lp(f.encode()) for f in fields)
            + lp(hashlib.sha256(body_rest).digest()))


def proof(request_key, **fields):
    return hmac.new(request_key, proof_input(**fields), hashlib.sha256).digest()


def proof_ok(given, request_key, **fields):
    return hmac.compare_digest(given, proof(request_key, **fields))


def signing_public_key(seed):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def sign(seed, message):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.from_private_bytes(seed).sign(message)


def verify(public_key, message, signature):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
        return True
    except (InvalidSignature, ValueError):
        return False
