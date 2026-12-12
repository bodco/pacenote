#!/usr/bin/env python3
"""PB-122 contract-T1: reference implementation and golden vectors of the SX3 object format.

TEST REFERENCE ONLY. This file is the executable form of docs/specs/PB-122-object-contract.md, section 2. It is
written with the standard library alone (a small AES-256 and GCM) so that it runs on every host of the team with no
dependency. It is slow and not constant-time: never use it to protect real data. The production writers and readers
are the engine (`sx3/crypto.py`), the server and CryptoKit, and each of them must reproduce Fixtures/sx3/vectors.json
byte for byte.

Everything here is deterministic: keys, ids and nonce prefixes are fixed, visibly synthetic test values. A real
object gets a fresh random key and nonce prefix from a CSPRNG (contract section 2.5).

    python tools/sx3_vectors.py --write    # regenerate Fixtures/sx3/vectors.json
    python tools/sx3_vectors.py --check    # exit 1 when the file on disk differs from a fresh build

Python 3.9 compatible.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional

MAGIC = b"PNOB"
VERSION = 1
HEADER_LEN = 28          # magic 4, version 1, flags 1, chunk_log2 1, reserved 1, object_id 16, nonce_prefix 4
TAG_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
CHUNK_LOG2_MIN = 6       # readers accept 2^6 (64 B) ...
CHUNK_LOG2_MAX = 26      # ... to 2^26 (64 MiB). Writers use 20 (1 MiB) except in vectors.
CHUNK_LOG2_DEFAULT = 20

VECTORS_PATH = Path(__file__).resolve().parents[1] / "Fixtures" / "sx3" / "vectors.json"


class SX3Error(Exception):
    """A reader refuses an object. `code` is one of bad_length, bad_header, wrong_object, auth_failed."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code + (": " + detail if detail else ""))
        self.code = code


# ---------------------------------------------------------------- AES-256 (encrypt direction only)

def _build_sbox() -> List[int]:
    sbox = [0] * 256
    p = q = 1
    while True:
        p = (p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        if q & 0x80:
            q ^= 0x09
        rot = lambda v, n: ((v << n) | (v >> (8 - n))) & 0xFF
        sbox[p] = (q ^ rot(q, 1) ^ rot(q, 2) ^ rot(q, 3) ^ rot(q, 4) ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_SBOX = _build_sbox()


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x11B) & 0xFF if a & 0x80 else a << 1


def _expand_key(key: bytes) -> List[List[int]]:
    assert len(key) == 32
    w = [list(key[4 * i:4 * i + 4]) for i in range(8)]
    rcon = 1
    for i in range(8, 60):
        t = list(w[i - 1])
        if i % 8 == 0:
            t = [_SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        elif i % 8 == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - 8][j] ^ t[j] for j in range(4)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(15)]


def _aes_block(rk: List[List[int]], block: bytes) -> bytes:
    s = [b ^ k for b, k in zip(block, rk[0])]
    for rnd in range(1, 15):
        s = [_SBOX[b] for b in s]
        s = [s[r + 4 * ((c + r) % 4)] for c in range(4) for r in range(4)]   # ShiftRows, column-major
        if rnd != 14:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                out += [
                    _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3,
                    a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3,
                    a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3),
                    (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3),
                ]
            s = out
        s = [b ^ k for b, k in zip(s, rk[rnd])]
    return bytes(s)


# ---------------------------------------------------------------- GCM (96-bit nonce, 128-bit tag)

_R = 0xE1 << 120


def _gmul(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        v = (v >> 1) ^ _R if v & 1 else v >> 1
    return z


def _ghash(h: int, aad: bytes, ct: bytes) -> int:
    def blocks(data: bytes):
        for i in range(0, len(data), 16):
            yield int.from_bytes(data[i:i + 16].ljust(16, b"\0"), "big")
    y = 0
    for b in list(blocks(aad)) + list(blocks(ct)) + [(len(aad) * 8 << 64) | (len(ct) * 8)]:
        y = _gmul(y ^ b, h)
    return y


def _gctr(rk, counter0: bytes, data: bytes) -> bytes:
    out = bytearray()
    ctr = int.from_bytes(counter0[12:], "big")
    for i in range(0, len(data), 16):
        ctr = (ctr + 1) & 0xFFFFFFFF
        ks = _aes_block(rk, counter0[:12] + ctr.to_bytes(4, "big"))
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
    return bytes(out)


def gcm_seal(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes) -> bytes:
    """AES-256-GCM. Returns ciphertext || 16-byte tag."""
    assert len(nonce) == NONCE_LEN
    rk = _expand_key(key)
    h = int.from_bytes(_aes_block(rk, bytes(16)), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    ct = _gctr(rk, j0, plaintext)
    tag = (_ghash(h, aad, ct) ^ int.from_bytes(_aes_block(rk, j0), "big")).to_bytes(16, "big")
    return ct + tag


def gcm_open(key: bytes, nonce: bytes, sealed: bytes, aad: bytes) -> Optional[bytes]:
    """Returns the plaintext, or None when the tag does not match."""
    if len(sealed) < TAG_LEN:
        return None
    ct, tag = sealed[:-TAG_LEN], sealed[-TAG_LEN:]
    rk = _expand_key(key)
    h = int.from_bytes(_aes_block(rk, bytes(16)), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    want = (_ghash(h, aad, ct) ^ int.from_bytes(_aes_block(rk, j0), "big")).to_bytes(16, "big")
    if not hmac.compare_digest(want, tag):
        return None
    return _gctr(rk, j0, ct)


# ---------------------------------------------------------------- the object format (contract section 2)

def make_header(object_id: bytes, nonce_prefix: bytes, chunk_log2: int) -> bytes:
    assert len(object_id) == 16 and len(nonce_prefix) == 4
    assert CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX
    return MAGIC + bytes([VERSION, 0, chunk_log2, 0]) + object_id + nonce_prefix


def chunk_nonce(header: bytes, index: int) -> bytes:
    return header[24:28] + struct.pack(">Q", index)


def chunk_aad(header: bytes, index: int, final: bool) -> bytes:
    return header + struct.pack(">Q", index) + (b"\x01" if final else b"\x00")


def seal(plaintext: bytes, key: bytes, object_id: bytes, nonce_prefix: bytes,
         chunk_log2: int = CHUNK_LOG2_DEFAULT) -> bytes:
    """The whole object: header, then the sealed chunks. An empty plaintext is one tag-only chunk."""
    assert len(key) == KEY_LEN
    header = make_header(object_id, nonce_prefix, chunk_log2)
    size = 1 << chunk_log2
    pieces = [plaintext[i:i + size] for i in range(0, len(plaintext), size)] or [b""]
    out = [header]
    for i, piece in enumerate(pieces):
        out.append(gcm_seal(key, chunk_nonce(header, i), piece, chunk_aad(header, i, i == len(pieces) - 1)))
    return b"".join(out)


def open_object(obj: bytes, key: bytes, expected_object_id: bytes) -> bytes:
    """Decrypt a whole object or raise SX3Error. The total length is trusted only as far as the format allows."""
    if len(obj) < HEADER_LEN + TAG_LEN:
        raise SX3Error("bad_length", "shorter than header plus one tag")
    header = obj[:HEADER_LEN]
    if header[:4] != MAGIC or header[4] != VERSION or header[5] != 0 or header[7] != 0:
        raise SX3Error("bad_header", "magic, version, flags or reserved")
    chunk_log2 = header[6]
    if not CHUNK_LOG2_MIN <= chunk_log2 <= CHUNK_LOG2_MAX:
        raise SX3Error("bad_header", "chunk size out of range")
    if header[8:24] != expected_object_id:
        raise SX3Error("wrong_object", "object id differs from the one asked for")
    stride = (1 << chunk_log2) + TAG_LEN
    body = obj[HEADER_LEN:]
    count = -(-len(body) // stride)
    last_len = len(body) - (count - 1) * stride
    if last_len < TAG_LEN or (count > 1 and last_len == TAG_LEN):
        raise SX3Error("bad_length", "last chunk too short or empty after a full chunk")
    out = []
    for i in range(count):
        sealed = body[i * stride:(i + 1) * stride]
        plain = gcm_open(key, chunk_nonce(header, i), sealed, chunk_aad(header, i, i == count - 1))
        if plain is None:
            raise SX3Error("auth_failed", "chunk %d" % i)
        out.append(plain)
    return b"".join(out)


def sha256_cipher(obj: bytes) -> str:
    return hashlib.sha256(obj).hexdigest()


def hmac_plain(dedup_key: bytes, plaintext: bytes) -> str:
    return hmac.new(dedup_key, plaintext, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- the golden vectors

def _synthetic(label: bytes) -> bytes:
    """32 visibly synthetic bytes: the label padded with dots. Test-only, never a real key."""
    return label.ljust(32, b".")[:32]


KEY = _synthetic(b"TEST-ONLY-OBJECT-KEY-")
DEDUP_KEY = _synthetic(b"TEST-ONLY-DEDUP-KEY-")
WRONG_KEY = _synthetic(b"TEST-ONLY-WRONG-KEY-")


def _object_id(n: int) -> bytes:
    """Case n (1 to 9, or 14 for "another object"): the hex digit n repeated, so the anonymity check sees a made-up id."""
    return bytes.fromhex(("%x" % n) * 32)


def _pattern(n: int) -> bytes:
    return bytes((i * 7 + 3) & 0xFF for i in range(n))


# name, chunk_log2, plaintext
_CASES = [
    ("empty", 6, b""),
    ("text_one_chunk", 6, b"Mike and Emily agreed on the Friday demo.\n"),
    ("exact_one_chunk", 6, _pattern(64)),
    ("one_chunk_plus_one", 6, _pattern(65)),
    ("exact_two_chunks", 6, _pattern(128)),
    ("three_chunks_partial", 6, _pattern(150)),
    ("production_chunk_size", CHUNK_LOG2_DEFAULT, _pattern(100)),
]


def _positive(index: int, name: str, chunk_log2: int, plain: bytes) -> Dict[str, object]:
    oid = _object_id(index + 1)
    prefix = bytes([0x54, 0x45, 0x53, index + 1])           # "TES" + case number
    obj = seal(plain, KEY, oid, prefix, chunk_log2)
    header = obj[:HEADER_LEN]
    size = 1 << chunk_log2
    count = max(1, -(-len(plain) // size))
    return {
        "name": name,
        "chunk_log2": chunk_log2,
        "object_id": str(_uuid(oid)),
        "nonce_prefix_hex": prefix.hex(),
        "key_hex": KEY.hex(),
        "dedup_key_hex": DEDUP_KEY.hex(),
        "plaintext_hex": plain.hex(),
        "chunks": count,
        "header_hex": header.hex(),
        "chunk0_nonce_hex": chunk_nonce(header, 0).hex(),
        "chunk0_aad_hex": chunk_aad(header, 0, count == 1).hex(),
        "object_hex": obj.hex(),
        "bytes": len(obj),
        "sha256_cipher": sha256_cipher(obj),
        "hmac_plain": hmac_plain(DEDUP_KEY, plain),
    }


def _uuid(raw: bytes) -> str:
    h = raw.hex()
    return "%s-%s-%s-%s-%s" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])


def _flip(data: bytes, pos: int) -> bytes:
    return data[:pos] + bytes([data[pos] ^ 0x01]) + data[pos + 1:]


def _chunks_of(obj: bytes, chunk_log2: int) -> List[bytes]:
    stride = (1 << chunk_log2) + TAG_LEN
    body = obj[HEADER_LEN:]
    return [body[i:i + stride] for i in range(0, len(body), stride)]


def _negatives(positives: Dict[str, Dict[str, object]]) -> List[Dict[str, object]]:
    def base(name):
        p = positives[name]
        return bytes.fromhex(p["object_hex"]), p["chunk_log2"], bytes.fromhex(p["key_hex"]), str(p["object_id"])

    out: List[Dict[str, object]] = []

    def add(name, from_vector, obj, error, key=None, object_id=None):
        _o, _l, k, oid = base(from_vector)
        out.append({
            "name": name, "from": from_vector, "object_hex": obj.hex(),
            "key_hex": (key or k).hex(), "expected_object_id": object_id or oid, "error": error,
        })

    obj, lg, _k, _oid = base("three_chunks_partial")
    ch = _chunks_of(obj, lg)
    hdr = obj[:HEADER_LEN]
    add("flip_header_magic", "three_chunks_partial", _flip(obj, 0), "bad_header")
    add("flip_object_id_in_header", "three_chunks_partial", _flip(obj, 8), "wrong_object")
    add("flip_nonce_prefix", "three_chunks_partial", _flip(obj, 24), "auth_failed")
    add("flip_body_byte", "three_chunks_partial", _flip(obj, HEADER_LEN + 5), "auth_failed")
    add("flip_tag_byte", "three_chunks_partial", _flip(obj, HEADER_LEN + len(ch[0]) - 1), "auth_failed")
    add("drop_middle_chunk", "three_chunks_partial", hdr + ch[0] + ch[2], "auth_failed")
    add("drop_last_chunk", "three_chunks_partial", hdr + ch[0] + ch[1], "auth_failed")
    add("drop_first_chunk", "three_chunks_partial", hdr + ch[1] + ch[2], "auth_failed")
    add("swap_first_two_chunks", "three_chunks_partial", hdr + ch[1] + ch[0] + ch[2], "auth_failed")
    add("append_copy_of_chunk", "three_chunks_partial", obj + ch[1], "auth_failed")
    add("truncate_inside_last_chunk", "three_chunks_partial", obj[:-3], "auth_failed")
    add("truncate_to_header_only", "three_chunks_partial", hdr, "bad_length")
    add("wrong_key", "three_chunks_partial", obj, "auth_failed", key=WRONG_KEY)
    add("wrong_expected_object_id", "three_chunks_partial", obj, "wrong_object",
        object_id=_uuid(_object_id(14)))

    eobj, elg, _k2, _o2 = base("exact_two_chunks")
    ech = _chunks_of(eobj, elg)
    add("exact_multiple_drop_last", "exact_two_chunks", eobj[:HEADER_LEN] + ech[0], "auth_failed")
    add("exact_multiple_swap", "exact_two_chunks", eobj[:HEADER_LEN] + ech[1] + ech[0], "auth_failed")

    emp, _l3, _k3, _o3 = base("empty")
    add("empty_flip_tag", "empty", _flip(emp, len(emp) - 1), "auth_failed")
    add("empty_header_only", "empty", emp[:HEADER_LEN], "bad_length")

    bad_version = bytearray(obj)
    bad_version[4] = 2
    add("unknown_version", "three_chunks_partial", bytes(bad_version), "bad_header")
    bad_size = bytearray(obj)
    bad_size[6] = CHUNK_LOG2_MAX + 1
    add("chunk_size_out_of_range", "three_chunks_partial", bytes(bad_size), "bad_header")
    return out


def build_vectors() -> Dict[str, object]:
    positives = {name: _positive(i, name, lg, pl) for i, (name, lg, pl) in enumerate(_CASES)}
    return {
        "format": "pacenote-sx3-object-vectors",
        "version": 1,
        "note": "TEST ONLY. Every key, id and nonce prefix here is synthetic. Regenerate with tools/sx3_vectors.py "
                "--write. The contract is docs/specs/PB-122-object-contract.md.",
        "constants": {
            "magic_hex": MAGIC.hex(), "format_version": VERSION, "header_len": HEADER_LEN, "tag_len": TAG_LEN,
            "nonce_len": NONCE_LEN, "key_len": KEY_LEN, "chunk_log2_min": CHUNK_LOG2_MIN,
            "chunk_log2_max": CHUNK_LOG2_MAX, "chunk_log2_default": CHUNK_LOG2_DEFAULT,
        },
        "vectors": list(positives.values()),
        "negatives": _negatives(positives),
    }


def render(vectors: Dict[str, object]) -> bytes:
    """Canonical bytes: sorted keys, two-space indent, ASCII, LF line ends, one trailing newline."""
    return (json.dumps(vectors, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="regenerate Fixtures/sx3/vectors.json")
    g.add_argument("--check", action="store_true", help="exit 1 when the file differs from a fresh build")
    args = ap.parse_args(argv)
    fresh = render(build_vectors())
    if args.write:
        VECTORS_PATH.parent.mkdir(parents=True, exist_ok=True)
        VECTORS_PATH.write_bytes(fresh)
        print("wrote %s (%d bytes)" % (VECTORS_PATH, len(fresh)))
        return 0
    on_disk = VECTORS_PATH.read_bytes().replace(b"\r\n", b"\n") if VECTORS_PATH.exists() else b""
    if on_disk != fresh:
        print("vectors.json differs from a fresh build", file=sys.stderr)
        return 1
    print("vectors.json is byte-identical to a fresh build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
