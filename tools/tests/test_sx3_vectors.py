"""PB-122 contract-T1: the SX3 object format vectors regenerate byte-identical, and every tampering fails.

The reference is tools/sx3_vectors.py (standard library only). Later tests of the engine, the server and the
Swift checks read the same Fixtures/sx3/vectors.json.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import sx3_vectors as sv

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "Fixtures" / "sx3" / "vectors.json"
DOC = ROOT / "docs" / "specs" / "PB-122-object-contract.md"


def _load():
    return json.loads(VECTORS.read_text(encoding="utf-8"))


def _vec(name):
    return next(v for v in _load()["vectors"] if v["name"] == name)


def _oid(v):
    return bytes.fromhex(v["object_id"].replace("-", ""))


def test_vectors_regenerate_byte_identical():
    fresh = sv.render(sv.build_vectors())
    on_disk = VECTORS.read_bytes().replace(b"\r\n", b"\n")      # a CRLF checkout on Windows is not a change
    assert on_disk == fresh


def test_check_mode_of_the_script_passes():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "sx3_vectors.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_every_vector_roundtrips_with_its_hashes():
    for v in _load()["vectors"]:
        obj = bytes.fromhex(v["object_hex"])
        key = bytes.fromhex(v["key_hex"])
        assert sv.open_object(obj, key, _oid(v)) == bytes.fromhex(v["plaintext_hex"]), v["name"]
        assert v["bytes"] == len(obj)
        assert sv.sha256_cipher(obj) == v["sha256_cipher"]
        assert sv.hmac_plain(bytes.fromhex(v["dedup_key_hex"]), bytes.fromhex(v["plaintext_hex"])) == v["hmac_plain"]


def test_shapes_of_the_vectors():
    """Chunk counts and lengths follow the canonical form of the contract (empty = one tag-only chunk)."""
    expect = {"empty": 1, "text_one_chunk": 1, "exact_one_chunk": 1, "one_chunk_plus_one": 2,
              "exact_two_chunks": 2, "three_chunks_partial": 3, "production_chunk_size": 1}
    for v in _load()["vectors"]:
        assert v["chunks"] == expect[v["name"]], v["name"]
    assert _vec("empty")["bytes"] == sv.HEADER_LEN + sv.TAG_LEN
    assert _vec("exact_two_chunks")["bytes"] == sv.HEADER_LEN + 2 * (64 + 16)
    assert _vec("production_chunk_size")["chunk_log2"] == 20


def test_stored_negatives_each_fail_with_their_code():
    negs = _load()["negatives"]
    assert len(negs) >= 15
    for n in negs:
        with pytest.raises(sv.SX3Error) as e:
            sv.open_object(bytes.fromhex(n["object_hex"]), bytes.fromhex(n["key_hex"]),
                           bytes.fromhex(n["expected_object_id"].replace("-", "")))
        assert e.value.code == n["error"], n["name"]


def test_flipped_byte_fails_at_every_position():
    v = _vec("three_chunks_partial")
    obj, key = bytes.fromhex(v["object_hex"]), bytes.fromhex(v["key_hex"])
    for pos in range(len(obj)):
        bad = obj[:pos] + bytes([obj[pos] ^ 0x80]) + obj[pos + 1:]
        with pytest.raises(sv.SX3Error):
            sv.open_object(bad, key, _oid(v))


def _chunks(v):
    obj = bytes.fromhex(v["object_hex"])
    stride = (1 << v["chunk_log2"]) + sv.TAG_LEN
    body = obj[sv.HEADER_LEN:]
    return obj[:sv.HEADER_LEN], [body[i:i + stride] for i in range(0, len(body), stride)]


def _fails(v, data):
    with pytest.raises(sv.SX3Error):
        sv.open_object(data, bytes.fromhex(v["key_hex"]), _oid(v))


def test_dropped_chunk_fails_middle_last_and_first():
    v = _vec("three_chunks_partial")
    h, c = _chunks(v)
    _fails(v, h + c[0] + c[2])
    _fails(v, h + c[0] + c[1])      # only the final-chunk flag in the AAD catches this one
    _fails(v, h + c[1] + c[2])


def test_swapped_chunk_fails():
    v = _vec("exact_two_chunks")
    h, c = _chunks(v)
    assert len(c[0]) == len(c[1])
    _fails(v, h + c[1] + c[0])
    v3 = _vec("three_chunks_partial")
    h3, c3 = _chunks(v3)
    _fails(v3, h3 + c3[1] + c3[0] + c3[2])


def test_appended_chunk_fails():
    v = _vec("exact_one_chunk")
    h, c = _chunks(v)
    _fails(v, h + c[0] + c[0])


def test_truncation_at_every_length_fails():
    v = _vec("three_chunks_partial")
    obj = bytes.fromhex(v["object_hex"])
    for n in range(len(obj)):
        _fails(v, obj[:n])


def test_wrong_key_and_wrong_object_id_fail():
    v = _vec("text_one_chunk")
    obj = bytes.fromhex(v["object_hex"])
    with pytest.raises(sv.SX3Error) as e:
        sv.open_object(obj, sv.WRONG_KEY, _oid(v))
    assert e.value.code == "auth_failed"
    with pytest.raises(sv.SX3Error) as e:
        sv.open_object(obj, bytes.fromhex(v["key_hex"]), bytes(16))
    assert e.value.code == "wrong_object"


def test_header_ranges():
    v = _vec("text_one_chunk")
    obj = bytearray.fromhex(v["object_hex"])
    for pos, val in [(4, 2), (5, 1), (7, 1), (6, sv.CHUNK_LOG2_MIN - 1), (6, sv.CHUNK_LOG2_MAX + 1)]:
        bad = bytearray(obj)
        bad[pos] = val
        _fails(v, bytes(bad))


def test_seal_is_deterministic_and_nonce_differs_per_chunk():
    v = _vec("three_chunks_partial")
    again = sv.seal(bytes.fromhex(v["plaintext_hex"]), bytes.fromhex(v["key_hex"]), _oid(v),
                    bytes.fromhex(v["nonce_prefix_hex"]), v["chunk_log2"])
    assert again.hex() == v["object_hex"]
    h = bytes.fromhex(v["header_hex"])
    assert len({sv.chunk_nonce(h, i) for i in range(50)}) == 50


def test_aes_gcm_known_answers():
    """NIST GCM test cases 13 and 14 (AES-256, zero key, zero nonce)."""
    key, nonce = bytes(32), bytes(12)
    assert sv.gcm_seal(key, nonce, b"", b"").hex() == "530f8afbc74536b9" "a963b4f1c4cb738b"
    # case 14: only the ciphertext block is pinned here; the tag is covered by the `cryptography` cross-check below
    assert sv.gcm_seal(key, nonce, bytes(16), b"")[:16].hex() == "cea7403d4d606b6e" "074ec5d3baf39d18"


def test_crosscheck_with_cryptography_library():
    aead = pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    for v in _load()["vectors"]:
        obj, key = bytes.fromhex(v["object_hex"]), bytes.fromhex(v["key_hex"])
        header, chunks = _chunks(v)
        out = b""
        for i, c in enumerate(chunks):
            out += aead.AESGCM(key).decrypt(sv.chunk_nonce(header, i), c, sv.chunk_aad(header, i, i == len(chunks) - 1))
        assert out == bytes.fromhex(v["plaintext_hex"]), v["name"]


def test_no_em_dash_and_no_real_looking_secrets_in_the_deliverables():
    for p in (VECTORS, DOC, ROOT / "tools" / "sx3_vectors.py"):
        text = p.read_text(encoding="utf-8")
        assert chr(0x2014) not in text, p.name
    assert "TEST ONLY" in VECTORS.read_text(encoding="utf-8")


@pytest.mark.parametrize("needle", [
    "/v1/objects/init", "/v1/objects/{object_id}/parts", "/v1/objects/{object_id}/confirm",
    "/v1/objects/{object_id}/download", "/v1/objects/lookup", "/v1/objects/{object_id}", "/v1/objects:",
    "/v1/search", "/v1/retrieve", "/v1/graph/slice", "/v1/graph/ingest", "/v1/graph/changes",
    "/v1/projects/{project_id}/storage", "/v1/me/storage", "/v1/me/call-views",
    "sha256_cipher", "hmac_plain", "problem_quota", "problem_gone", "problem_upgrade", "problem_retry_later",
    "Not covered",
])
def test_contract_doc_names_every_route_and_error_shape(needle):
    assert needle in DOC.read_text(encoding="utf-8")
