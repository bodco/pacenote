"""SX3 object crypto (PB-122 engine-T3). Contract: docs/specs/PB-122-object-contract.md, section 2.

One object is a 28-byte header followed by sealed chunks (AES-256-GCM, 96-bit nonce, 128-bit tag). Everything here is
streaming: a file is read in pieces of one chunk and never held whole. The golden vectors in Fixtures/sx3/vectors.json
are the proof that this module and the reference script agree byte for byte.

This is the only module that imports `cryptography` (the AES-GCM primitive); if the dependency is ever refused, the
fallback of the breakdown (CryptoKit in Swift) replaces this one file.

Secrets: keys are arguments and never appear in a message, a log or a repr. Nothing here prints or logs.

Python 3.9 compatible.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import struct
from typing import BinaryIO, Iterator, NamedTuple, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"PNOB"
VERSION = 1
HEADER_LEN = 28
TAG_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
OBJECT_ID_LEN = 16
NONCE_PREFIX_LEN = 4
CHUNK_LOG2_MIN = 6
CHUNK_LOG2_MAX = 26
CHUNK_LOG2_DEFAULT = 20
_IO_STEP = 1 << 20


class SX3CryptoError(Exception):
    """A reader refuses an object. `code` is bad_length, bad_header, wrong_object or auth_failed (contract 2.8)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code + (": " + detail if detail else ""))
        self.code = code


class SealResult(NamedTuple):
    bytes: int                 # length of the whole object (what `init` and `confirm` carry)
    chunks: int
    sha256_cipher: str         # lowercase hex of the whole object
    hmac_plain: Optional[str]  # lowercase hex, or None when no dedup key was given


class Layout(NamedTuple):
    """Chunk geometry of an object of `bytes` total length (contract 2.2, 2.7)."""
    bytes: int
    chunk_log2: int
    chunks: int
    plain_len: int

    @property
    def stride(self) -> int:
        return (1 << self.chunk_log2) + TAG_LEN

    def chunk_span(self, index: int) -> Tuple[int, int]:
        """Byte range [start, end) of sealed chunk `index` in the object (for an HTTP range request)."""
        if not 0 <= index < self.chunks:
            raise IndexError("chunk index out of range")
        start = HEADER_LEN + index * self.stride
        return start, min(start + self.stride, self.bytes)


# ---------------------------------------------------------------- randomness

def new_object_key() -> bytes:
    """A fresh 32-byte object key from the OS CSPRNG. One per object revision."""
    return os.urandom(KEY_LEN)


def new_nonce_prefix() -> bytes:
    """A fresh 4-byte nonce prefix from the OS CSPRNG. One per object revision."""
    return os.urandom(NONCE_PREFIX_LEN)


# ---------------------------------------------------------------- format primitives

def _check_len(name: str, value: bytes, size: int) -> None:
    if not isinstance(value, (bytes, bytearray)) or len(value) != size:
        raise ValueError("%s must be %d bytes" % (name, size))


def make_header(object_id: bytes, nonce_prefix: bytes, chunk_log2: int = CHUNK_LOG2_DEFAULT) -> bytes:
    _check_len("object_id", object_id, OBJECT_ID_LEN)
    _check_len("nonce_prefix", nonce_prefix, NONCE_PREFIX_LEN)
    if not CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX:
        raise ValueError("chunk_log2 must be %d to %d" % (CHUNK_LOG2_MIN, CHUNK_LOG2_MAX))
    return MAGIC + bytes([VERSION, 0, chunk_log2, 0]) + bytes(object_id) + bytes(nonce_prefix)


def chunk_nonce(header: bytes, index: int) -> bytes:
    return bytes(header[24:28]) + struct.pack(">Q", index)


def chunk_aad(header: bytes, index: int, final: bool) -> bytes:
    return bytes(header) + struct.pack(">Q", index) + (b"\x01" if final else b"\x00")


def parse_header(header: bytes, expected_object_id: bytes) -> bytes:
    """Validate a 28-byte header (contract 2.8 steps 2 and 3) and return it. Raises SX3CryptoError."""
    if len(header) != HEADER_LEN:
        raise SX3CryptoError("bad_length", "header is not %d bytes" % HEADER_LEN)
    if header[:4] != MAGIC or header[4] != VERSION or header[5] != 0 or header[7] != 0:
        raise SX3CryptoError("bad_header", "magic, version, flags or reserved")
    if not CHUNK_LOG2_MIN <= header[6] <= CHUNK_LOG2_MAX:
        raise SX3CryptoError("bad_header", "chunk size out of range")
    if bytes(header[8:24]) != bytes(expected_object_id):
        raise SX3CryptoError("wrong_object", "object id differs from the one asked for")
    return bytes(header)


def _chunk_log2_of(header: bytes) -> int:
    return header[6]


def layout(total_bytes: int, chunk_log2: int) -> Layout:
    """Chunk count and plaintext length from the object length the API confirmed (contract 2.7, 2.8 step 4)."""
    if not CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX:
        raise SX3CryptoError("bad_header", "chunk size out of range")
    if total_bytes < HEADER_LEN + TAG_LEN:
        raise SX3CryptoError("bad_length", "shorter than header plus one tag")
    stride = (1 << chunk_log2) + TAG_LEN
    body = total_bytes - HEADER_LEN
    count = -(-body // stride)
    last = body - (count - 1) * stride
    if last < TAG_LEN or (count > 1 and last == TAG_LEN):
        raise SX3CryptoError("bad_length", "last chunk too short or empty after a full chunk")
    return Layout(total_bytes, chunk_log2, count, body - TAG_LEN * count)


def open_chunk(key: bytes, header: bytes, index: int, sealed: bytes, final: bool) -> bytes:
    """Open one sealed chunk (piece plus tag) with its own index and final flag. Raises auth_failed."""
    _check_len("key", key, KEY_LEN)
    if len(sealed) < TAG_LEN:
        raise SX3CryptoError("bad_length", "chunk shorter than a tag")
    try:
        return AESGCM(bytes(key)).decrypt(chunk_nonce(header, index), bytes(sealed), chunk_aad(header, index, final))
    except InvalidTag:
        raise SX3CryptoError("auth_failed", "chunk %d" % index) from None


def _read_full(src: BinaryIO, size: int) -> bytes:
    """Read exactly `size` bytes, fewer only at the end of the stream. Short reads (pipes, sockets) are normal."""
    parts = []
    got = 0
    while got < size:
        piece = src.read(size - got)
        if not piece:
            break
        parts.append(piece)
        got += len(piece)
    return parts[0] if len(parts) == 1 else b"".join(parts)


# ---------------------------------------------------------------- writer

def seal_stream(src: BinaryIO, dst: BinaryIO, key: bytes, object_id: bytes, nonce_prefix: bytes,
                chunk_log2: int = CHUNK_LOG2_DEFAULT, dedup_key: Optional[bytes] = None) -> SealResult:
    """Encrypt `src` into `dst` as one object, in one pass, and return its length and hashes.

    The SHA-256 of the whole object is computed on the way out, and, when `dedup_key` is given, the HMAC-SHA256 of
    the plaintext on the way in, so the file is read once. The same key, id, nonce prefix and plaintext always give
    the same bytes (the upload journal of contract decision 4 relies on it); a caller must never seal different
    plaintext under the same key.
    """
    _check_len("key", key, KEY_LEN)
    if dedup_key is not None:
        _check_len("dedup_key", dedup_key, KEY_LEN)
    header = make_header(object_id, nonce_prefix, chunk_log2)
    aead = AESGCM(bytes(key))
    size = 1 << chunk_log2
    digest = hashlib.sha256()
    mac = hmac.new(bytes(dedup_key), digestmod=hashlib.sha256) if dedup_key is not None else None
    total = 0

    def emit(data: bytes) -> None:
        nonlocal total
        dst.write(data)
        digest.update(data)
        total += len(data)

    emit(header)
    piece = _read_full(src, size)
    index = 0
    while True:
        # One piece of lookahead tells which chunk is the last one. A full last piece is read ahead as empty and
        # then ends the object there: no empty chunk after a full one (contract 2.2).
        nxt = _read_full(src, size) if len(piece) == size else b""
        final = not nxt
        if mac is not None:
            mac.update(piece)
        emit(aead.encrypt(chunk_nonce(header, index), piece, chunk_aad(header, index, final)))
        index += 1
        if final:
            break
        piece = nxt
    return SealResult(total, index, digest.hexdigest(), mac.hexdigest() if mac is not None else None)


# ---------------------------------------------------------------- reader

def open_stream(src: BinaryIO, key: bytes, expected_object_id: bytes) -> Iterator[bytes]:
    """Decrypt a whole object, yielding plaintext one verified chunk at a time.

    Each yielded piece has passed its own tag. The object as a whole is accepted only when the generator finishes
    without raising: a stream cut at a chunk boundary fails because the last chunk it holds was sealed as not final.
    A caller therefore must treat everything it received as untrusted until the generator is exhausted, and discard
    it (a temp file) when this raises. It never raises after returning a piece that failed.
    """
    _check_len("key", key, KEY_LEN)
    first = _read_full(src, HEADER_LEN + TAG_LEN)
    if len(first) < HEADER_LEN + TAG_LEN:
        raise SX3CryptoError("bad_length", "shorter than header plus one tag")
    header = parse_header(first[:HEADER_LEN], expected_object_id)
    size = 1 << _chunk_log2_of(header)
    stride = size + TAG_LEN
    # `pending` is the chunk being held while one more is read to learn whether it is the last.
    pending = first[HEADER_LEN:] + _read_full(src, stride - (len(first) - HEADER_LEN))
    index = 0
    while True:
        nxt = _read_full(src, stride) if len(pending) == stride else b""
        final = not nxt
        if final and len(pending) < TAG_LEN:
            raise SX3CryptoError("bad_length", "last chunk shorter than a tag")
        if final and index > 0 and len(pending) == TAG_LEN:
            raise SX3CryptoError("bad_length", "empty chunk after a full one")
        yield open_chunk(key, header, index, pending, final)
        index += 1
        if final:
            return
        pending = nxt


# ---------------------------------------------------------------- hashes of a file

def sha256_stream(src: BinaryIO) -> str:
    digest = hashlib.sha256()
    while True:
        piece = src.read(_IO_STEP)
        if not piece:
            return digest.hexdigest()
        digest.update(piece)


def hmac_plain_stream(src: BinaryIO, dedup_key: bytes) -> str:
    """HMAC-SHA256 of the plaintext with the person's dedup key, lowercase hex (contract 2.6)."""
    _check_len("dedup_key", dedup_key, KEY_LEN)
    mac = hmac.new(bytes(dedup_key), digestmod=hashlib.sha256)
    while True:
        piece = src.read(_IO_STEP)
        if not piece:
            return mac.hexdigest()
        mac.update(piece)
