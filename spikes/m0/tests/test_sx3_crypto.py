"""PB-122 engine-T3: object crypto of SX3 against the golden vectors of contract-T1.

The vectors (Fixtures/sx3/vectors.json) come from the stdlib reference script, so these tests prove that the production
code (AES-GCM from `cryptography`) reproduces the contract byte for byte, and refuses every damaged object.
"""
import hashlib
import hmac
import io
import json
import uuid

import pytest

from conftest import FIX
from livetips_m0.sx3 import crypto

VECTORS = json.loads((FIX / "sx3" / "vectors.json").read_text(encoding="ascii"))
POSITIVES = {v["name"]: v for v in VECTORS["vectors"]}
NEGATIVES = VECTORS["negatives"]


def _oid(text):
    return uuid.UUID(text).bytes


class Trickle(io.RawIOBase):
    """A source that returns at most `step` bytes per read, like a socket or a pipe."""

    def __init__(self, data, step):
        self._buf = io.BytesIO(data)
        self._step = step

    def readable(self):
        return True

    def read(self, n=-1):
        return self._buf.read(self._step if n < 0 else min(n, self._step))


def _seal_vector(v, source=None):
    plain = bytes.fromhex(v["plaintext_hex"])
    out = io.BytesIO()
    res = crypto.seal_stream(
        source or io.BytesIO(plain), out, bytes.fromhex(v["key_hex"]), _oid(v["object_id"]),
        bytes.fromhex(v["nonce_prefix_hex"]), v["chunk_log2"], dedup_key=bytes.fromhex(v["dedup_key_hex"]))
    return out.getvalue(), res


def _open_all(data, key, object_id, step=None):
    src = Trickle(data, step) if step else io.BytesIO(data)
    return b"".join(crypto.open_stream(src, key, object_id))


def test_constants_match_the_contract():
    c = VECTORS["constants"]
    assert crypto.HEADER_LEN == c["header_len"] == 28
    assert crypto.TAG_LEN == c["tag_len"] == 16
    assert crypto.CHUNK_LOG2_DEFAULT == c["chunk_log2_default"] == 20
    assert (crypto.CHUNK_LOG2_MIN, crypto.CHUNK_LOG2_MAX) == (c["chunk_log2_min"], c["chunk_log2_max"])


@pytest.mark.parametrize("name", list(POSITIVES))
def test_writer_reproduces_the_golden_object_byte_for_byte(name):
    v = POSITIVES[name]
    obj, res = _seal_vector(v)
    assert obj.hex() == v["object_hex"]
    assert res.bytes == v["bytes"] == len(obj)
    assert res.sha256_cipher == v["sha256_cipher"]
    assert res.hmac_plain == v["hmac_plain"]
    assert res.chunks == v["chunks"]


@pytest.mark.parametrize("name", list(POSITIVES))
@pytest.mark.parametrize("step", [None, 1, 7])
def test_writer_is_the_same_for_a_source_that_returns_short_reads(name, step):
    v = POSITIVES[name]
    plain = bytes.fromhex(v["plaintext_hex"])
    obj, res = _seal_vector(v, Trickle(plain, step) if step else None)
    assert obj.hex() == v["object_hex"]
    assert res.sha256_cipher == v["sha256_cipher"]


@pytest.mark.parametrize("name", list(POSITIVES))
@pytest.mark.parametrize("step", [None, 1, 5, 17])
def test_reader_opens_every_golden_object(name, step):
    v = POSITIVES[name]
    got = _open_all(bytes.fromhex(v["object_hex"]), bytes.fromhex(v["key_hex"]), _oid(v["object_id"]), step)
    assert got.hex() == v["plaintext_hex"]


@pytest.mark.parametrize("name", list(POSITIVES))
def test_header_nonce_and_aad_of_chunk_zero_match(name):
    v = POSITIVES[name]
    header = bytes.fromhex(v["header_hex"])
    assert crypto.chunk_nonce(header, 0).hex() == v["chunk0_nonce_hex"]
    assert crypto.chunk_aad(header, 0, v["chunks"] == 1).hex() == v["chunk0_aad_hex"]
    assert crypto.make_header(_oid(v["object_id"]), bytes.fromhex(v["nonce_prefix_hex"]), v["chunk_log2"]).hex() \
        == v["header_hex"]


@pytest.mark.parametrize("neg", NEGATIVES, ids=[n["name"] for n in NEGATIVES])
@pytest.mark.parametrize("step", [None, 3])
def test_every_negative_is_refused_with_its_code(neg, step):
    with pytest.raises(crypto.SX3CryptoError) as exc:
        _open_all(bytes.fromhex(neg["object_hex"]), bytes.fromhex(neg["key_hex"]),
                  _oid(neg["expected_object_id"]), step)
    assert exc.value.code == neg["error"]


def test_negatives_cover_truncation_reorder_and_wrong_key():
    names = {n["name"] for n in NEGATIVES}
    assert {"drop_last_chunk", "exact_multiple_drop_last", "swap_first_two_chunks", "wrong_key",
            "truncate_inside_last_chunk"} <= names


def test_nothing_is_released_from_a_damaged_chunk_but_verified_chunks_come_first():
    """Plaintext goes out only after its own tag verified; a later damage still fails the whole read."""
    v = POSITIVES["three_chunks_partial"]
    obj = bytearray.fromhex(v["object_hex"])
    obj[-1] ^= 1                                           # damage the last tag
    got = []
    with pytest.raises(crypto.SX3CryptoError) as exc:
        for piece in crypto.open_stream(io.BytesIO(bytes(obj)), bytes.fromhex(v["key_hex"]), _oid(v["object_id"])):
            got.append(piece)
    assert exc.value.code == "auth_failed"
    assert b"".join(got) == bytes.fromhex(v["plaintext_hex"])[:128]      # the two verified full chunks only


def test_a_stream_cut_at_a_chunk_boundary_is_a_failure_not_a_short_file():
    v = POSITIVES["exact_two_chunks"]
    obj = bytes.fromhex(v["object_hex"])
    cut = obj[:crypto.HEADER_LEN + 64 + 16]
    with pytest.raises(crypto.SX3CryptoError) as exc:
        _open_all(cut, bytes.fromhex(v["key_hex"]), _oid(v["object_id"]))
    assert exc.value.code == "auth_failed"


def test_a_stream_that_ends_inside_the_header_is_bad_length():
    v = POSITIVES["text_one_chunk"]
    with pytest.raises(crypto.SX3CryptoError) as exc:
        _open_all(bytes.fromhex(v["object_hex"])[:10], bytes.fromhex(v["key_hex"]), _oid(v["object_id"]))
    assert exc.value.code == "bad_length"


def test_a_nonzero_flags_or_reserved_byte_is_refused():
    v = POSITIVES["text_one_chunk"]
    for pos in (5, 7):
        obj = bytearray.fromhex(v["object_hex"])
        obj[pos] = 1
        with pytest.raises(crypto.SX3CryptoError) as exc:
            _open_all(bytes(obj), bytes.fromhex(v["key_hex"]), _oid(v["object_id"]))
        assert exc.value.code == "bad_header"


def test_the_reader_rejects_a_wrong_object_id_before_decrypting():
    v = POSITIVES["text_one_chunk"]
    with pytest.raises(crypto.SX3CryptoError) as exc:
        _open_all(bytes.fromhex(v["object_hex"]), bytes.fromhex(v["key_hex"]), uuid.uuid4().bytes)
    assert exc.value.code == "wrong_object"


# ---------------------------------------------------------------- ranges (recordings)

@pytest.mark.parametrize("name", list(POSITIVES))
def test_layout_from_the_api_byte_count(name):
    v = POSITIVES[name]
    lay = crypto.layout(v["bytes"], v["chunk_log2"])
    assert lay.chunks == v["chunks"]
    assert lay.plain_len == len(bytes.fromhex(v["plaintext_hex"]))


def test_range_reader_opens_any_chunk_with_its_own_index_and_final_flag():
    v = POSITIVES["three_chunks_partial"]
    obj = bytes.fromhex(v["object_hex"])
    plain = bytes.fromhex(v["plaintext_hex"])
    key, oid = bytes.fromhex(v["key_hex"]), _oid(v["object_id"])
    lay = crypto.layout(len(obj), v["chunk_log2"])
    header = crypto.parse_header(obj[:crypto.HEADER_LEN], oid)
    for i in reversed(range(lay.chunks)):          # out of order on purpose
        start, end = lay.chunk_span(i)
        assert crypto.open_chunk(key, header, i, obj[start:end], i == lay.chunks - 1) == plain[i * 64:(i + 1) * 64]
    start, end = lay.chunk_span(1)
    with pytest.raises(crypto.SX3CryptoError):     # a middle chunk opened as final
        crypto.open_chunk(key, header, 1, obj[start:end], True)
    with pytest.raises(crypto.SX3CryptoError):     # a chunk opened under another index
        crypto.open_chunk(key, header, 0, obj[start:end], False)


def test_layout_refuses_impossible_byte_counts():
    for n in (0, 27, 28, 43, 28 + 64 + 16 + 16):   # none, header only, short, and an empty chunk after a full one
        with pytest.raises(crypto.SX3CryptoError) as exc:
            crypto.layout(n, 6)
        assert exc.value.code == "bad_length"


# ---------------------------------------------------------------- randomness, hashes, misuse

def test_fresh_key_and_nonce_prefix_are_random_and_the_right_size():
    keys = {crypto.new_object_key() for _ in range(20)}
    prefixes = {crypto.new_nonce_prefix() for _ in range(40)}
    assert len(keys) == 20 and all(len(k) == 32 for k in keys)
    assert len(prefixes) > 30 and all(len(p) == 4 for p in prefixes)


def test_round_trip_with_fresh_secrets_and_default_chunk_size():
    plain = bytes((i * 31) & 0xFF for i in range((1 << 20) + 5))          # one full 1 MiB chunk plus 5 bytes
    key, oid, prefix = crypto.new_object_key(), uuid.uuid4().bytes, crypto.new_nonce_prefix()
    out = io.BytesIO()
    res = crypto.seal_stream(io.BytesIO(plain), out, key, oid, prefix)
    assert res.chunks == 2 and res.bytes == 28 + len(plain) + 32
    assert res.sha256_cipher == hashlib.sha256(out.getvalue()).hexdigest()
    assert _open_all(out.getvalue(), key, oid) == plain


def test_same_inputs_give_the_same_bytes_the_resume_journal_relies_on_it():
    v = POSITIVES["three_chunks_partial"]
    a, _ = _seal_vector(v)
    b, _ = _seal_vector(v)
    assert a == b


def test_hmac_plain_streams_with_the_dedup_key_and_differs_per_key():
    data = b"Mike sent the file to Emily." * 1000
    dedup = b"TEST-ONLY-DEDUP-KEY-............"
    want = hmac.new(dedup, data, hashlib.sha256).hexdigest()
    assert crypto.hmac_plain_stream(io.BytesIO(data), dedup) == want
    assert crypto.hmac_plain_stream(Trickle(data, 13), dedup) == want
    assert crypto.hmac_plain_stream(io.BytesIO(data), b"TEST-ONLY-OTHER-KEY-............") != want


def test_sha256_stream_matches_hashlib():
    data = b"x" * 200000
    assert crypto.sha256_stream(Trickle(data, 999)) == hashlib.sha256(data).hexdigest()


def test_bad_arguments_are_refused_by_the_writer():
    ok = dict(key=b"k" * 32, object_id=b"o" * 16, nonce_prefix=b"n" * 4)
    for bad in ({"key": b"short"}, {"object_id": b"x"}, {"nonce_prefix": b"xxx"}, {"chunk_log2": 5},
                {"chunk_log2": 27}, {"dedup_key": b"short"}):
        args = dict(ok, **bad)
        with pytest.raises(ValueError):
            crypto.seal_stream(io.BytesIO(b"abc"), io.BytesIO(), **args)


def test_the_module_never_prints_or_logs_a_key():
    import inspect
    src = inspect.getsource(crypto)
    assert "print(" not in src and "import logging" not in src
