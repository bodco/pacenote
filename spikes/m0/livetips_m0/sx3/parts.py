"""PB-122 engine-T6 (SX3): the state of a multipart upload (contract 2.7, decisions 4 to 6, section 6 step 4).

Three small pieces, none of them talks to the manifest:

- Geometry: parts are plain byte ranges of the finished ciphertext; the part size is the server's answer, never a
  constant here. The last part is the remainder.
- `PartsClient`: the two routes `GET` and `POST /v1/objects/{id}/parts` over the existing `SX3Api` (they would sit
  better in `api.py`; that file belongs to engine-T5, so they live here for now).
- `Journal`: one small JSON file per upload that holds what is needed to seal the same bytes again after a crash:
  `object_id`, the object key, `nonce_prefix`, and the totals of the first seal (to notice a changed source). It also
  keeps the numbers of the parts this client already sent, as a hint for progress only: the bucket decides which
  parts exist. The file holds the object key, so it is written with owner-only rights where the system has them, is
  never logged and never leaves the journal directory.

A half-written or unreadable journal counts as no journal: the upload then starts as a new revision, which is always
safe. A journal is replaced atomically (temp file, fsync, `os.replace`); no file locks are needed because one upload
of one file runs at a time.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from . import api as A
from . import crypto

MAX_PARTS_PER_SIGN = 100        # contract: `part_numbers` maxItems
MAX_PART_COUNT = 10000          # the S3 ceiling; a server that asks for more is not believed
_JOURNAL_VERSION = 1
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------- geometry

def part_count(total: int, part_size: int) -> int:
    return -(-total // part_size)


def part_range(number: int, total: int, part_size: int) -> Tuple[int, int]:
    """(offset, length) of part `number` (1-based) of an object of `total` bytes."""
    offset = (number - 1) * part_size
    return offset, min(part_size, total - offset)


def check_geometry(total: int, part_size: object, announced_count: object = None) -> int:
    """The part size must be a positive int and the count within the S3 ceiling; returns the count."""
    if not isinstance(part_size, int) or isinstance(part_size, bool) or part_size <= 0:
        raise A.ServerError(200, "", "bad_body", "part_size is missing or not a positive integer")
    count = part_count(total, part_size)
    if not 1 <= count <= MAX_PART_COUNT or (announced_count is not None and announced_count != count):
        raise A.ServerError(200, "", "bad_body", "part_count does not match bytes and part_size")
    return count


def batches(numbers: List[int], size: int = MAX_PARTS_PER_SIGN) -> Iterator[List[int]]:
    for i in range(0, len(numbers), size):
        yield numbers[i:i + size]


# ---------------------------------------------------------------- the two routes

class PartsClient:
    def __init__(self, api: A.SX3Api):
        self._api = api

    def list(self, object_id: str) -> Tuple[Optional[int], Dict[int, int]]:
        """(part_size, {part_number: bytes}) of what the bucket holds for this upload session."""
        _status, body = self._api._json("GET", "/v1/objects/{}/parts".format(object_id))
        uploaded = body.get("uploaded")
        if not isinstance(uploaded, list):
            raise A.ServerError(200, "", "bad_body", "parts answer has no list")
        have: Dict[int, int] = {}
        for item in uploaded:
            n, size = (item or {}).get("part_number"), (item or {}).get("bytes")
            if not isinstance(n, int) or not isinstance(size, int) or n < 1 or size < 0:
                raise A.ServerError(200, "", "bad_body", "parts answer has a bad item")
            have[n] = size
        size = body.get("part_size")
        return (size if isinstance(size, int) and not isinstance(size, bool) else None), have

    def sign(self, object_id: str, numbers: List[int]) -> Dict[int, dict]:
        """Presigned PUT descriptions (`url`, `method`, `headers`) for the named parts."""
        _status, body = self._api._json("POST", "/v1/objects/{}/parts".format(object_id), {"part_numbers": numbers})
        signed: Dict[int, dict] = {}
        for item in body.get("parts") or []:
            n = (item or {}).get("part_number")
            if isinstance(n, int) and item.get("url"):
                signed[n] = {"url": item["url"], "method": item.get("method") or "PUT",
                             "headers": item.get("headers") or {}}
        if any(n not in signed for n in numbers):
            raise A.ServerError(200, "", "bad_body", "parts answer does not cover the parts asked for")
        return signed


# ---------------------------------------------------------------- the journal

@dataclass
class JournalEntry:
    object_id: str
    object_key: bytes
    nonce_prefix: bytes
    chunk_log2: int
    bytes: int
    sha256_cipher: str
    hmac_plain: Optional[str]
    rev: int
    part_size: int
    parts_done: List[int] = field(default_factory=list)
    single: bool = False            # PB-421: a single-PUT session (part_size is then the whole object)

    def __repr__(self) -> str:                      # never the key
        return "JournalEntry(object_id={}, bytes={}, parts_done={})".format(self.object_id, self.bytes,
                                                                            len(self.parts_done))


def _entry_from_json(raw: object) -> Optional[JournalEntry]:
    """None for anything that is not exactly a version-1 journal."""
    if not isinstance(raw, dict) or raw.get("v") != _JOURNAL_VERSION:
        return None
    try:
        uuid.UUID(raw["object_id"])
        key = base64.b64decode(raw["object_key"], validate=True)
        prefix = base64.b64decode(raw["nonce_prefix"], validate=True)
        total, part_size, rev, log2 = raw["bytes"], raw["part_size"], raw["rev"], raw["chunk_log2"]
        done = raw.get("parts_done") or []
        hmac_plain = raw.get("hmac_plain")
        cipher_hash = raw["sha256_cipher"]
    except (KeyError, TypeError, ValueError, binascii.Error, AttributeError):
        return None
    ints = (total, part_size, rev, log2)
    if (len(key) != crypto.KEY_LEN or len(prefix) != crypto.NONCE_PREFIX_LEN
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in ints)
            or total < 1 or part_size < 1 or not 6 <= log2 <= 26
            or not isinstance(cipher_hash, str) or not _HEX64.match(cipher_hash)
            or not (hmac_plain is None or (isinstance(hmac_plain, str) and _HEX64.match(hmac_plain)))
            or not isinstance(done, list) or not all(isinstance(n, int) and n >= 1 for n in done)):
        return None
    return JournalEntry(raw["object_id"], key, prefix, log2, total, cipher_hash, hmac_plain, rev, part_size,
                        sorted(set(done)), raw.get("single") is True)


class Journal:
    """One file per manifest key inside `directory`. Subclass `_write` in a test to count or interrupt writes."""

    def __init__(self, directory: Path):
        self._dir = Path(directory)

    def path_of(self, key: str) -> Path:
        return self._dir / "up-{}.sx3j".format(hashlib.sha256(key.encode("utf-8")).hexdigest()[:32])

    def load(self, key: str) -> Optional[JournalEntry]:
        try:
            raw = json.loads(self.path_of(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):               # missing, unreadable, truncated or not JSON
            return None
        return _entry_from_json(raw)

    def save(self, key: str, entry: JournalEntry) -> None:
        doc = {"v": _JOURNAL_VERSION, "object_id": entry.object_id,
               "object_key": base64.b64encode(entry.object_key).decode("ascii"),
               "nonce_prefix": base64.b64encode(entry.nonce_prefix).decode("ascii"),
               "chunk_log2": entry.chunk_log2, "bytes": entry.bytes, "sha256_cipher": entry.sha256_cipher,
               "hmac_plain": entry.hmac_plain, "rev": entry.rev, "part_size": entry.part_size,
               "parts_done": sorted(set(entry.parts_done))}
        if entry.single:                            # only then: a multipart journal stays byte for byte as before
            doc["single"] = True
        self._write(key, json.dumps(doc, separators=(",", ":")).encode("utf-8"))

    def note_part(self, key: str, entry: JournalEntry, number: int) -> None:
        if number not in entry.parts_done:
            entry.parts_done = sorted(entry.parts_done + [number])
            self.save(key, entry)

    def drop(self, key: str) -> None:
        for path in (self.path_of(key), self.path_of(key).with_suffix(".sx3j.tmp")):
            try:
                os.unlink(path)
            except OSError:
                pass

    def _write(self, key: str, data: bytes) -> None:
        path = self.path_of(key)
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".sx3j.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(str(tmp), str(path))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def expected_sizes(total: int, part_size: int) -> Dict[int, int]:
    return {n: part_range(n, total, part_size)[1] for n in range(1, part_count(total, part_size) + 1)}


def missing_parts(total: int, part_size: int, have: Dict[int, int]) -> List[int]:
    """Part numbers the bucket does not hold at their exact size (a part of the wrong size is sent again)."""
    return [n for n, size in expected_sizes(total, part_size).items() if have.get(n) != size]
