"""PB-122 engine-T5/T6 (SX3): upload of one object (single PUT or multipart) and the download into the workspace
(contract 6).

Upload of one file: seal -> `init` -> one PUT to the presigned URL (or the parts, see below) -> `confirm`. Rules that
matter (spec 3.1, 4.3, 7, 8.3):

- The source file is never changed, moved or deleted here. Every non-success leaves it `pending` in the manifest.
- A `confirm` that answers `checksum_mismatch` is a failed revision: the count is stored in the manifest first, then the
  file is sealed again as a new revision (new `object_id`, new key, new nonce prefix; `replaces` stays the real
  current revision). The third failure on a path sets `flagged` beside `state: pending`, keeps the file, tells the host
  and stops: a flagged file is never retried by itself.
- 401, 402, 403, 404, 410, 426 and an API 503 are not retried here: the outcome says why and the file stays pending. Only a missing answer (network error, 5xx other than the API's 503, a busy storage 5xx) is
  retried, with a growing pause.
- A confirm that answered 202 and did not finish while polled keeps `awaiting_object_id`; `check_verification` looks
  again later and handles a failed read-back like a mismatch, and a deleted or vanished object by no longer waiting.
- Download: the object is fetched, its length and hash are checked against the API values, decrypted into a temp file
  next to the destination and moved into place only after the last chunk verified. A `pending` file is never
  overwritten, and a path that leaves the workspace is refused.

- Multipart (engine-T6): when `init` answers `multipart`, the object key, nonce prefix and totals go to the upload
  journal (`parts.py`) before the first part is sent. A restart seals the same bytes again from the journal, skips
  `init`, asks the bucket which parts it holds (`GET parts`, the bucket is the truth) and sends only the missing or
  wrong-sized ones. `confirm` is called only after a fresh listing shows every part at its exact size, so a half
  object is never confirmed. A source that changed since the journal was written abandons it: a new revision starts
  and no failure is counted. The journal is dropped when the revision is dead (mismatch, expired or deleted session,
  changed source) or done; it is kept on offline, 402, 503, 401 and other waits.
- Single PUT (PB-421): the same journal is written after `init` answers `single` and before the PUT. A restart reads
  the object back first: a confirm that went through but whose answer was lost ends confirmed on the object already
  sent; otherwise the same `init` (same id, key and fields, so idempotent) signs a new PUT for the same bytes. Without
  this a lost 200 confirm answer left nothing to resume and the next revision was refused as `replaces_stale`.

The manifest file itself belongs to engine-T7: this module talks to the manifest only through the small
`ManifestPort`.
"""
from __future__ import annotations

import base64
import binascii
import io
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, BinaryIO, Callable, Dict, Optional

try:                                    # Protocol exists from Python 3.8
    from typing import Protocol
except ImportError:                     # pragma: no cover
    Protocol = object                   # type: ignore

from . import api as A
from . import crypto
from . import parts as PT

MAX_MISMATCHES = 3          # the third checksum mismatch on one path flags the file (spec 7)
MAX_RESTARTS = 3            # restarts that are not mismatches (expired session, taken id) per call
MAX_PART_ROUNDS = 3         # listings that may still show a missing part after the parts were sent
_TMP_DIR = ".sx3-tmp"
_DEAD_REASONS = frozenset(("gone", "not_found", "invalid", "conflict", "replaces_stale"))   # the journal is dropped


class ManifestPort(Protocol):
    """What the transfer needs from the workspace manifest (engine-T7 provides the file-backed one).

    An entry is a dict. Fields used here: `state` (`pending`, `downloaded`, `confirmed`), `object_id`, `rev`,
    `hmac_plain`, `confirm_failures`, `flagged` (a boolean beside `state: pending`, never a state of its own, so the
    wipe rule that protects `pending` still protects a flagged file), `awaiting_object_id`, `verified_at`,
    `local_delete_ok`. `update` merges the given fields and must be atomic and durable. The key is the file's
    workspace-relative POSIX path (what `download` derives); T7 must normalize it (case, Unicode form) so the
    `pending` guard of a download matches the upload's entry."""

    def get(self, key: str) -> Optional[Dict[str, Any]]: ...

    def update(self, key: str, **fields: Any) -> None: ...


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 4               # tries of one request that got no answer (network, 5xx)
    base_delay: float = 1.0         # pause before the second try, doubling
    max_delay: float = 30.0
    poll_attempts: int = 5          # polls of `GET /v1/objects/{id}` after a 202
    poll_delay: float = 2.0


@dataclass(frozen=True)
class UploadSpec:
    manifest_key: str               # the file's key in the workspace manifest
    source: Path
    project_id: str
    kind: str
    dedup_key: bytes
    call_id: Optional[str] = None
    rel_path: Optional[str] = None
    origin: str = "pacenote"
    stripped: bool = False
    replaces: Optional[str] = None  # object_id of the current confirmed revision of this path
    chunk_log2: int = crypto.CHUNK_LOG2_DEFAULT


@dataclass(frozen=True)
class UploadOutcome:
    """`state` is `confirmed`, `pending` or `flagged`. `reason` is a stable code when it is not confirmed:
    quota, unauthorized, forbidden, not_found, not_enabled, gone, upgrade_required, uploads_paused, rate_limited,
    offline, server_error, invalid, conflict, replaces_stale, parts_incomplete, verification_pending, source_missing,
    flagged, storage_refused; from `check_verification` also checksum_mismatch (upload again), object_deleted and
    nothing_awaited. Carries no key, token or URL."""
    state: str
    reason: Optional[str] = None
    object_id: Optional[str] = None
    rev: Optional[int] = None
    local_delete_ok: Optional[bool] = None
    retry_after_s: Optional[int] = None
    problem: Optional[A.ApiError] = None
    attempts: int = 0


@dataclass(frozen=True)
class DownloadOutcome:
    """`state` is `downloaded` or `failed`; `reason`: bad_path, pending_file, gone, unauthorized, forbidden, not_found,
    not_enabled,
    upgrade_required, offline, server_error, length_mismatch, hash_mismatch, bad_key, cannot_open, storage_refused."""
    state: str
    reason: Optional[str] = None
    path: Optional[Path] = None
    object_id: Optional[str] = None
    rev: Optional[int] = None
    problem: Optional[A.ApiError] = None
    detail: str = ""                # a crypto code such as auth_failed, never key material


class _Restart(Exception):
    """This revision is dead for a reason that is not a mismatch; start a new one."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _Mismatch(Exception):
    def __init__(self, failures: Optional[int], flagged: bool):
        super().__init__("checksum_mismatch")
        self.failures, self.flagged = failures, flagged


class _Stop(Exception):
    """A final non-success answer: the outcome is ready."""

    def __init__(self, outcome: UploadOutcome):
        super().__init__(outcome.reason or outcome.state)
        self.outcome = outcome


_REASONS = ((A.QuotaExceeded, "quota"), (A.UpgradeRequired, "upgrade_required"), (A.ObjectGone, "gone"),
            (A.NotEnabled, "not_enabled"), (A.NotFound, "not_found"), (A.Unauthorized, "unauthorized"),
            (A.Forbidden, "forbidden"),
            (A.Invalid, "invalid"), (A.ServerError, "server_error"), (A.StorageError, "storage_refused"))


def _reason_of(err: A.ApiError) -> str:
    if isinstance(err, A.RetryLater):
        return "uploads_paused" if err.status == 503 else "rate_limited"
    if isinstance(err, A.Conflict):
        return "replaces_stale" if err.code == "replaces_stale" else "conflict"
    for cls, reason in _REASONS:
        if isinstance(err, cls):
            return reason
    return "server_error"


def _read_back(meta: dict) -> Optional[str]:
    """What `GET /v1/objects/{id}` says about a 202 confirm: `confirmed`, `deleted`, `mismatch` or None (still
    running). Contract gap (reported): there is no `failed` state, so a failed read-back is an object that is not
    confirmed, no longer `pending_verification`, and has `confirm_failures` above zero or `flagged` set."""
    state = meta.get("state")
    if state == "confirmed" and meta.get("verified_at"):
        return "confirmed"
    if state == "deleted":
        return "deleted"
    if meta.get("flagged") or (state != "pending_verification" and int(meta.get("confirm_failures") or 0) > 0):
        return "mismatch"
    return None


def safe_destination(root: Path, rel_path: str) -> Optional[Path]:
    """`root / rel_path` if it stays inside `root`, else None. A server-supplied path is never trusted."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        return None
    for flavour in (PurePosixPath(rel_path), PureWindowsPath(rel_path)):
        if flavour.is_absolute() or flavour.anchor or flavour.drive or ".." in flavour.parts:
            return None
    parts = [p for p in PurePosixPath(rel_path.replace("\\", "/")).parts if p not in (".", "")]
    if not parts or ".." in parts:
        return None
    base = Path(root).resolve()
    dest = base.joinpath(*parts)
    try:
        dest.resolve().relative_to(base)
    except ValueError:
        return None
    return None if dest.resolve() == base else dest


class Transfer:
    def __init__(self, api: A.SX3Api, manifest: ManifestPort, *, retry: Optional[RetryPolicy] = None,
                 sleep: Callable[[float], None] = time.sleep, emit: Optional[Callable[[dict], None]] = None,
                 mint_id: Callable[[], uuid.UUID] = uuid.uuid4, tmp_dir: Optional[Path] = None,
                 journal: Optional[PT.Journal] = None):
        self._api = api
        self._manifest = manifest
        self._retry = retry or RetryPolicy()
        self._sleep = sleep
        self._emit = emit or (lambda event: None)
        self._mint_id = mint_id
        self._tmp_dir = Path(tmp_dir) if tmp_dir else None
        self._journal_override = journal

    # ------------------------------------------------------------ shared plumbing

    def _call(self, fn: Callable[[], Any]) -> Any:
        """Run one request; retry only when there was no usable answer (network error, 5xx). The API's 503 is
        `RetryLater` and is never retried here; a storage 503 is a `ServerError` and is."""
        delay = self._retry.base_delay
        for attempt in range(1, self._retry.attempts + 1):
            try:
                return fn()
            except A.NetworkError:
                if attempt == self._retry.attempts:
                    raise
            except A.ServerError:
                if attempt == self._retry.attempts:
                    raise
            self._sleep(delay)
            delay = min(delay * 2, self._retry.max_delay)

    def _event(self, name: str, **fields: Any) -> None:
        self._emit(dict(event=name, **fields))

    # ------------------------------------------------------------ upload

    def _tmp_root(self, spec: UploadSpec) -> Path:
        return self._tmp_dir or Path(spec.source).parent / _TMP_DIR

    def _journal_of(self, spec: UploadSpec) -> PT.Journal:
        # Journal and temp file names depend only on the manifest key. Rule for engine-T7: every workspace gets
        # its own tmp_dir (or journal), or two workspaces with the same relative path would share one journal.
        return self._journal_override or PT.Journal(self._tmp_root(spec))

    def upload(self, spec: UploadSpec) -> UploadOutcome:
        key = spec.manifest_key
        entry = self._manifest.get(key) or {}
        if entry.get("flagged"):
            return UploadOutcome("flagged", "flagged", attempts=0)
        if not Path(spec.source).is_file():                # no manifest entry for a file that is not there
            out = UploadOutcome("pending", "source_missing")
            self._event("sx3.upload.pending", key=key, reason=out.reason, retry_after_s=None)
            return out
        self._manifest.update(key, state="pending")
        failures = int(entry.get("confirm_failures") or 0)
        restarts = 0
        attempts = 0
        journal = self._journal_of(spec)
        while True:
            attempts += 1
            try:
                out = replace(self._attempt(spec, attempts), attempts=attempts)
                if out.state == "confirmed" or out.reason == "verification_pending":
                    self._drop(journal, spec)       # after the manifest says so: a kill in between resumes safely
                return self._pending(key, out)
            except _Stop as stop:
                if stop.outcome.reason in _DEAD_REASONS:
                    self._drop(journal, spec)
                return self._pending(key, replace(stop.outcome, attempts=attempts))
            except _Mismatch as m:
                self._drop(journal, spec)
                failures, flagged = self._count_mismatch(key, failures, m)
                if flagged:
                    return UploadOutcome("flagged", "flagged", attempts=attempts)
            except _Restart as r:
                self._drop(journal, spec)
                self._manifest.update(key, awaiting_object_id=None)    # that revision is dead: nothing to wait for
                restarts += 1
                if restarts > MAX_RESTARTS:
                    return self._pending(key, UploadOutcome("pending", r.reason, attempts=attempts))

    def _drop(self, journal: PT.Journal, spec: UploadSpec) -> None:
        """Drop the journal of this key, then the own temp folder beside the source if that left it empty (a
        single-PUT journal is still there when `_attempt` tidies up)."""
        journal.drop(spec.manifest_key)
        if self._tmp_dir is None:                               # never the host's tmp_dir
            try:
                self._tmp_root(spec).rmdir()                    # only when empty
            except OSError:
                pass

    def _count_mismatch(self, key: str, known: int, m: "_Mismatch") -> "tuple[int, bool]":
        """Store one failed revision (durable before anything else happens); flag the path from the third one."""
        failures = max(known + 1, m.failures or 0)
        flagged = m.flagged or failures >= MAX_MISMATCHES
        fields: Dict[str, Any] = dict(state="pending", confirm_failures=failures, awaiting_object_id=None)
        if flagged:
            fields["flagged"] = True
        self._manifest.update(key, **fields)
        if flagged:
            self._event("sx3.upload.flagged", key=key, failures=failures)
        return failures, flagged

    def _pending(self, key: str, out: UploadOutcome) -> UploadOutcome:
        if out.state == "pending":
            self._manifest.update(key, state="pending")
            self._event("sx3.upload.pending", key=key, reason=out.reason, retry_after_s=out.retry_after_s)
        return out

    def _attempt(self, spec: UploadSpec, attempts: int) -> UploadOutcome:
        key = spec.manifest_key
        journal = self._journal_of(spec)
        resume = journal.load(key)                  # an upload that was cut off earlier; None for a fresh one
        if resume is not None:
            object_id, obj_key, prefix = uuid.UUID(resume.object_id), resume.object_key, resume.nonce_prefix
            chunk_log2 = resume.chunk_log2
        else:
            object_id = self._mint_id()
            obj_key, prefix, chunk_log2 = crypto.new_object_key(), crypto.new_nonce_prefix(), spec.chunk_log2
        own_tmp = self._tmp_dir is None
        tmp_root = self._tmp_root(spec)
        tmp_root.mkdir(parents=True, exist_ok=True)
        tmp_name = tmp_root / journal.path_of(key).with_suffix(".sx3tmp").name   # one name per file: no litter
        try:
            with open(tmp_name, "w+b") as cipher:
                try:
                    with open(spec.source, "rb") as src:
                        sealed = crypto.seal_stream(src, cipher, obj_key, object_id.bytes, prefix,
                                                    chunk_log2, spec.dedup_key)
                except FileNotFoundError:
                    raise _Stop(UploadOutcome("pending", "source_missing"))
                cipher.flush()
                request = {"object_id": str(object_id), "project_id": spec.project_id, "kind": spec.kind,
                           "bytes": sealed.bytes, "chunk_log2": chunk_log2, "hmac_plain": sealed.hmac_plain,
                           "stripped": spec.stripped, "origin": spec.origin,
                           "object_key": base64.b64encode(obj_key).decode("ascii")}
                for name, value in (("call_id", spec.call_id), ("rel_path", spec.rel_path),
                                    ("replaces", spec.replaces)):
                    if value is not None:
                        request[name] = value
                if resume is not None:
                    if (sealed.bytes, sealed.sha256_cipher, sealed.hmac_plain) != (
                            resume.bytes, resume.sha256_cipher, resume.hmac_plain):
                        raise _Restart("source_changed")        # the file is not what was sealed: a new revision
                    if resume.single:
                        return self._single_resumed(spec, request, resume, cipher, sealed)
                    return self._multipart(spec, resume, cipher, sealed, journal, resumed=True)
                init = self._init(request)
                if init.get("mode") == "multipart":
                    PT.check_geometry(sealed.bytes, init.get("part_size"), init.get("part_count"))
                    entry = PT.JournalEntry(str(object_id), obj_key, prefix, chunk_log2, sealed.bytes,
                                            sealed.sha256_cipher, sealed.hmac_plain, init["rev"], init["part_size"])
                    # Written after init answers (the contract, section 6 step 2, says before): a kill between the two
                    # leaves an orphan server session that expires; the next run mints a new id. No data is lost.
                    try:
                        journal.save(key, entry)                # durable before the first part leaves
                    except OSError:
                        raise _Stop(UploadOutcome("pending", "journal_unwritable", str(object_id), init["rev"]))
                    return self._multipart(spec, entry, cipher, sealed, journal, resumed=False)
                if init.get("mode") != "single" or sealed.bytes > int(init.get("single_put_max") or sealed.bytes):
                    raise A.ServerError(200, "", "bad_body", "init answer does not fit the object")
                # PB-421: the single-PUT session is journaled too, before the PUT, so a lost confirm answer resumes
                # this object (read back, or the same init and PUT again) instead of minting a new revision that the
                # server refuses as replaces_stale. A journal that cannot be written only loses that resume.
                try:
                    journal.save(key, PT.JournalEntry(str(object_id), obj_key, prefix, chunk_log2, sealed.bytes,
                                                      sealed.sha256_cipher, sealed.hmac_plain, init["rev"],
                                                      sealed.bytes, single=True))
                except OSError:
                    pass
                self._put(request, init, cipher, sealed.bytes)
                return self._confirm(spec, str(object_id), sealed, init)
        except A.ApiError as e:
            raise _Stop(self._outcome_of(e, str(object_id)))
        except A.NetworkError:
            raise _Stop(UploadOutcome("pending", "offline", str(object_id)))
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            if own_tmp:                                         # never the host's tmp_dir
                try:
                    tmp_root.rmdir()                            # only when empty
                except OSError:
                    pass

    # ------------------------------------------------------------ multipart (engine-T6)

    def _multipart(self, spec: UploadSpec, entry: PT.JournalEntry, cipher: BinaryIO, sealed: crypto.SealResult,
                   journal: PT.Journal, resumed: bool) -> UploadOutcome:
        key, oid = spec.manifest_key, entry.object_id
        try:
            if resumed:                                         # the confirm may have gone through before the kill
                done = self._read_back_resumed(key, entry, sealed)
                if done is not None:
                    return done
            self._send_parts(key, entry, cipher, journal)
        except A.ObjectGone as g:
            if g.reason in ("upload_expired", ""):
                raise _Restart("upload_expired")
            raise
        except A.NotFound:
            raise _Restart("session_gone")                      # the server no longer knows this session
        return self._confirm(spec, oid, sealed, {"rev": entry.rev})

    def _read_back_resumed(self, key: str, entry: PT.JournalEntry,
                           sealed: crypto.SealResult) -> Optional[UploadOutcome]:
        """What the server holds for a journaled session after a restart: an outcome when the earlier confirm went
        through (or is being read back), None when the bytes still have to be sent."""
        oid = entry.object_id
        meta = self._call(lambda: self._api.get_object(oid))
        verdict = _read_back(meta)
        if verdict == "confirmed":
            return self._confirmed(key, oid, sealed.hmac_plain, meta)
        if verdict == "deleted":
            raise _Restart("object_deleted")
        if verdict == "mismatch":
            known = int((self._manifest.get(key) or {}).get("confirm_failures") or 0)
            theirs = int(meta.get("confirm_failures") or 0)
            if theirs > known:                                  # a failure the manifest has not counted yet
                raise _Mismatch(theirs, bool(meta.get("flagged")))
            raise _Restart("revision_failed")                   # already counted (or counted per path): not twice
        if meta.get("state") == "pending_verification":         # the confirm was accepted and is being read back
            self._manifest.update(key, awaiting_object_id=oid, state="pending", hmac_plain=sealed.hmac_plain)
            done = self._poll(key, oid)                         # the contract is silent on a second confirm: wait
            if done is None:
                return UploadOutcome("pending", "verification_pending", oid, entry.rev)
            return self._confirmed(key, oid, sealed.hmac_plain, done)
        if entry.single and meta.get("state") == "confirmed":   # a 200 confirm whose read-back has not run yet
            return self._confirmed(key, oid, sealed.hmac_plain, meta)
        return None

    def _single_resumed(self, spec: UploadSpec, request: dict, entry: PT.JournalEntry, cipher: BinaryIO,
                        sealed: crypto.SealResult) -> UploadOutcome:
        """PB-421: a single-PUT session cut off after init. The object is read back first (a lost 200 confirm answer
        ends here, on the object already sent); otherwise the same init (idempotent: same id, key and fields) signs a
        fresh PUT and the same bytes are sent and confirmed. No new revision, so no replaces_stale."""
        oid = entry.object_id
        try:
            done = self._read_back_resumed(spec.manifest_key, entry, sealed)
            if done is not None:
                return done
            init = self._init(request)
        except A.ObjectGone as g:
            if g.reason in ("upload_expired", ""):
                raise _Restart("upload_expired")
            raise
        except A.NotFound:
            raise _Restart("session_gone")                      # the server no longer knows this session
        if init.get("mode") != "single":
            raise _Restart("mode_changed")                      # the server now wants parts: a new revision
        if sealed.bytes > int(init.get("single_put_max") or sealed.bytes):
            raise A.ServerError(200, "", "bad_body", "init answer does not fit the object")
        self._put(request, init, cipher, sealed.bytes)
        return self._confirm(spec, oid, sealed, init)

    def _send_parts(self, key: str, entry: PT.JournalEntry, cipher: BinaryIO, journal: PT.Journal) -> None:
        """Return only when a fresh listing shows every part at its exact size; the bucket is the truth."""
        oid = entry.object_id
        client = PT.PartsClient(self._api)
        total = PT.part_count(entry.bytes, entry.part_size)
        for round_no in range(MAX_PART_ROUNDS + 1):
            size, have = self._call(lambda: client.list(oid))
            if size is not None and size != entry.part_size:
                raise _Restart("part_size_changed")
            todo = PT.missing_parts(entry.bytes, entry.part_size, have)
            if not todo:
                return
            if round_no == MAX_PART_ROUNDS:
                break
            for batch in PT.batches(todo):
                signed = self._call(lambda: client.sign(oid, batch))
                for number in batch:
                    self._put_part(client, entry, cipher, number, signed[number])
                    try:
                        journal.note_part(key, entry, number)   # a progress hint only: the bucket listing is the truth
                    except OSError:
                        pass
                    self._event("sx3.upload.part", key=key, part=number, parts=total)
        raise _Stop(UploadOutcome("pending", "parts_incomplete", oid, entry.rev))

    def _put_part(self, client: PT.PartsClient, entry: PT.JournalEntry, cipher: BinaryIO, number: int,
                  put: dict) -> None:
        offset, length = PT.part_range(number, entry.bytes, entry.part_size)
        cipher.seek(offset)
        data = cipher.read(length)
        if len(data) != length:
            raise _Restart("cipher_truncated")                  # the temp file is damaged: seal anew as a new revision
        refreshed = False
        while True:
            try:
                self._call(lambda: self._api.put_bytes(put, io.BytesIO(data), length))
                return
            except A.StorageError:
                if refreshed:
                    raise
                refreshed = True                                # the signature may have expired: sign this part again
                put = self._call(lambda: client.sign(entry.object_id, [number]))[number]

    def _outcome_of(self, err: A.ApiError, object_id: str) -> UploadOutcome:
        after = err.retry_after_s if isinstance(err, A.RetryLater) else None
        return UploadOutcome("pending", _reason_of(err), object_id, retry_after_s=after, problem=err)

    def _init(self, request: dict) -> dict:
        try:
            _status, body = self._call(lambda: self._api.init(request))
        except A.Conflict as c:
            if c.code == "id_taken":
                raise _Restart("id_taken")
            raise
        if body.get("object_id") != request["object_id"] or not isinstance(body.get("rev"), int):
            raise A.ServerError(200, "", "bad_body", "init answer does not match the request")
        return body

    def _put(self, request: dict, init: dict, cipher: BinaryIO, size: int) -> None:
        refreshed = False
        while True:
            try:
                self._call(lambda: self._put_once(init, cipher, size))
                return
            except A.StorageError:
                if refreshed:
                    raise
                refreshed = True                                # the signature may have expired: init is idempotent
                init = self._init(request)
                if init.get("mode") != "single":
                    raise _Restart("mode_changed")              # the server now wants parts: a new revision

    def _put_once(self, init: dict, cipher: BinaryIO, size: int) -> None:
        cipher.seek(0)                                          # every try sends the object from its first byte
        self._api.put_bytes(init.get("put") or {}, cipher, size)

    def _confirm(self, spec: UploadSpec, object_id: str, sealed: crypto.SealResult, init: dict) -> UploadOutcome:
        try:
            status, state = self._call(lambda: self._api.confirm(object_id, sealed.sha256_cipher, sealed.bytes))
        except A.Conflict as c:
            if c.code == "checksum_mismatch":
                raise _Mismatch(c.failures, c.flagged)
            raise
        except A.ObjectGone as g:
            if g.reason in ("upload_expired", ""):
                raise _Restart("upload_expired")
            raise
        if status == 202 or state.get("state") == "pending_verification":
            self._manifest.update(spec.manifest_key, awaiting_object_id=object_id, state="pending",
                                  hmac_plain=sealed.hmac_plain)
            state = self._poll(spec.manifest_key, object_id)
            if state is None:
                return UploadOutcome("pending", "verification_pending", object_id, init.get("rev"))
        return self._confirmed(spec.manifest_key, object_id, sealed.hmac_plain, state)

    def _poll(self, key: str, object_id: str) -> Optional[dict]:
        """Wait for the background read-back; `_read_back` says what each answer means."""
        for n in range(self._retry.poll_attempts):
            try:
                meta = self._call(lambda: self._api.get_object(object_id))
            except (A.ObjectGone, A.NotFound):
                raise _Restart("object_deleted")
            verdict = _read_back(meta)
            if verdict == "confirmed":
                return meta
            if verdict == "mismatch":
                raise _Mismatch(int(meta.get("confirm_failures") or 0) or None, bool(meta.get("flagged")))
            if verdict == "deleted":
                raise _Restart("object_deleted")
            if n + 1 < self._retry.poll_attempts:
                self._sleep(self._retry.poll_delay)
        return None

    def _confirmed(self, key: str, object_id: str, hmac_plain: Optional[str], state: dict) -> UploadOutcome:
        self._manifest.update(key, state="confirmed", object_id=object_id, rev=state.get("rev"),
                              hmac_plain=hmac_plain, confirm_failures=0, flagged=False, awaiting_object_id=None,
                              verified_at=state.get("verified_at"), local_delete_ok=bool(state.get("local_delete_ok")))
        self._event("sx3.upload.confirmed", key=key, object_id=object_id, rev=state.get("rev"))
        return UploadOutcome("confirmed", None, object_id, state.get("rev"), bool(state.get("local_delete_ok")))

    def check_verification(self, key: str) -> UploadOutcome:
        """Look again at an upload whose confirm answered 202 and did not finish while it was polled.

        Host rule (for engine-T7): while `awaiting_object_id` is set, call this, not `upload`; `upload` would start a
        new revision and drop the awaited one. A failed read-back counts one mismatch and clears the awaited id, so
        the host then calls `upload` again (or shows the flag from the third one).

        This call does not touch the multipart journal; a journal left by a kill during the poll stays on disk until
        the next `upload` of the key, which drops it (the object reads back confirmed, or the file changed)."""
        entry = self._manifest.get(key) or {}
        object_id = entry.get("awaiting_object_id")
        if not object_id:
            return UploadOutcome("pending", "nothing_awaited")
        try:
            meta = self._call(lambda: self._api.get_object(object_id))
        except (A.ObjectGone, A.NotFound) as e:               # the revision is gone: stop waiting, upload again
            self._manifest.update(key, state="pending", awaiting_object_id=None)
            return self._pending(key, self._outcome_of(e, object_id))
        except A.ApiError as e:
            return self._outcome_of(e, object_id)
        except A.NetworkError:
            return UploadOutcome("pending", "offline", object_id)
        verdict = _read_back(meta)
        if verdict == "confirmed":
            return self._confirmed(key, object_id, entry.get("hmac_plain"), meta)
        if verdict == "mismatch":
            known = int(entry.get("confirm_failures") or 0)
            m = _Mismatch(int(meta.get("confirm_failures") or 0) or None, bool(meta.get("flagged")))
            _failures, flagged = self._count_mismatch(key, known, m)
            if flagged:
                return UploadOutcome("flagged", "flagged", object_id)
            return self._pending(key, UploadOutcome("pending", "checksum_mismatch", object_id, meta.get("rev")))
        if verdict == "deleted":
            self._manifest.update(key, state="pending", awaiting_object_id=None)
            return self._pending(key, UploadOutcome("pending", "object_deleted", object_id, meta.get("rev")))
        return UploadOutcome("pending", "verification_pending", object_id, meta.get("rev"))

    # ------------------------------------------------------------ download

    def download(self, object_id: str, root: Path, rel_path: str, purpose: str = "own",
                 dedup_key: Optional[bytes] = None) -> DownloadOutcome:
        dest = safe_destination(root, rel_path)
        if dest is None:
            return DownloadOutcome("failed", "bad_path", object_id=object_id)
        key = dest.resolve().relative_to(Path(root).resolve()).as_posix()
        if (self._manifest.get(key) or {}).get("state") == "pending":
            return DownloadOutcome("failed", "pending_file", dest, object_id)   # the only copy is never replaced
        try:
            oid_bytes = uuid.UUID(object_id).bytes
        except (ValueError, AttributeError, TypeError):
            return DownloadOutcome("failed", "bad_path", object_id=object_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        refreshed = False
        while True:
            try:
                info = self._call(lambda: self._api.download_info(object_id, purpose))
                obj_key = self._object_key(info)
                if obj_key is None:
                    return DownloadOutcome("failed", "bad_key", dest, object_id)
                return self._fetch_and_open(dest, key, object_id, oid_bytes, info, obj_key, dedup_key)
            except A.StorageError as e:
                if refreshed:
                    return DownloadOutcome("failed", "storage_refused", dest, object_id, problem=e)
                refreshed = True                                # the 5-minute URL may have expired: ask again
            except A.ApiError as e:
                return DownloadOutcome("failed", _reason_of(e), dest, object_id, problem=e)
            except A.NetworkError:
                return DownloadOutcome("failed", "offline", dest, object_id)

    @staticmethod
    def _object_key(info: dict) -> Optional[bytes]:
        try:
            raw = base64.b64decode(str(info.get("object_key") or ""), validate=True)
        except (binascii.Error, ValueError):
            return None
        return raw if len(raw) == crypto.KEY_LEN else None

    def _fetch_and_open(self, dest: Path, key: str, object_id: str, oid_bytes: bytes, info: dict, obj_key: bytes,
                        dedup_key: Optional[bytes]) -> DownloadOutcome:
        size, rev = info.get("bytes"), info.get("rev")
        if not isinstance(size, int) or not str(info.get("url") or ""):
            raise A.ServerError(200, "", "bad_body", "download answer is incomplete")
        stem = ".{}.".format(dest.name)
        cfd, cname = tempfile.mkstemp(prefix=stem, suffix=".sx3dl", dir=str(dest.parent))
        pfd, pname = tempfile.mkstemp(prefix=stem, suffix=".sx3pt", dir=str(dest.parent))
        try:
            with os.fdopen(cfd, "w+b") as cipher, os.fdopen(pfd, "wb") as plain:
                self._call(lambda: (cipher.seek(0), cipher.truncate(), self._api.get_to(info["url"], cipher)))
                cipher.flush()
                if os.fstat(cipher.fileno()).st_size != size:
                    return DownloadOutcome("failed", "length_mismatch", dest, object_id, rev)
                cipher.seek(0)
                if crypto.sha256_stream(cipher) != info.get("sha256_cipher"):
                    return DownloadOutcome("failed", "hash_mismatch", dest, object_id, rev)
                cipher.seek(0)
                try:
                    for piece in crypto.open_stream(cipher, obj_key, oid_bytes):
                        plain.write(piece)                      # to a temp file: not the destination
                except crypto.SX3CryptoError as e:
                    return DownloadOutcome("failed", "cannot_open", dest, object_id, rev, detail=e.code)
                plain.flush()
                os.fsync(plain.fileno())
            if (self._manifest.get(key) or {}).get("state") == "pending":
                return DownloadOutcome("failed", "pending_file", dest, object_id, rev)
            hmac_plain = None
            if dedup_key is not None:
                with open(pname, "rb") as done:
                    hmac_plain = crypto.hmac_plain_stream(done, dedup_key)
            os.replace(pname, dest)
            self._manifest.update(key, state="downloaded", object_id=object_id, rev=rev, hmac_plain=hmac_plain)
            return DownloadOutcome("downloaded", None, dest, object_id, rev)
        finally:
            for name in (cname, pname):
                try:
                    os.unlink(name)
                except OSError:
                    pass
