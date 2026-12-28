"""SX3 workspace manifest (PB-122 engine-T7, spec sections 4 and 4.2).

In storage modes M2 and M3 the Mac keeps Pacenote's data only in a temporary workspace. This module is the manifest of
that workspace and the only code that wipes it. One rule outranks every other: **a `pending` file is the only copy of
the person's data and is never removed.** Everything here fails closed: when in doubt, a file stays.

States of a file (per path inside the workspace root):
    downloaded  a wipeable copy of a server object
    pending     new or changed, the server has not confirmed it; never wiped, never overwritten by a download
    confirmed   the server confirmed the checksum; wipeable

Stable API (other SX3 tasks import it; keep the names and signatures):
    Workspace(root, workspace_max_days=7.0)
    .entries() -> dict                    copy of {rel: entry}; raises ManifestError when the manifest is unreadable
    .mark_pending(rel, call=None, now=None)       call BEFORE the bytes are written (recorder, brief save)
    .write_bytes(rel, data, hmac_plain=None)      atomic write of a pending file; records its hmac_plain
    .stamp(rel, hmac_plain, size=None, mtime_ns=None)  record the hmac_plain of a pending file written by someone else
    .confirm(rel, hmac_plain, object_id, verified_at=None) -> bool  pending -> confirmed only if hmac_plain is still the current one
    .add_downloaded(rel, data_or_path, hmac_plain, object_id, call=None, now=None) -> bool
    .note_upload(rel, kind, call_id, reason, retry_at, tries) -> bool   PB-332: why a pending file did not go (UPLOAD_NOTE)
    .wipe_call(call) / .wipe_expired(now) / .wipe_app_start(now, needed_calls)  -> report dict
Report keys: wiped, blocked, failed, reclaimed, dropped, missing_pending (lists of rel paths).

Manifest file `<root>/manifest.json`: {"version": 1, "entries": {rel: {state, hmac_plain, object_id, call,
prepared_at, updated_at, rev, size, mtime_ns}}}. `rel` is a POSIX path inside the root, for example
`<project_id>/live/<date>-<title>/notes.md`. The manifest is written atomically (temp file in the same folder, fsync,
`os.replace`) and every change runs under one lock (`filelock.locked` on `<root>/manifest.lock`), so a crash leaves
the old or the new manifest, never half of one. The root must never be inside a cloud-synced folder (the caller picks it).

Rules that keep a pending file safe:
- Wipe deletes only paths that have an entry in `downloaded` or `confirmed`. A file without an entry (a recording
  that is about to be registered), an entry with an unknown state (a newer app wrote it) and every path when the
  manifest cannot be read are left alone. An unreadable manifest is never reset: it raises `ManifestError`.
- `mark_pending` clears `hmac_plain`; only `write_bytes` or `stamp` sets it again. `confirm` needs the current value,
  so a file edited during its upload stays pending.
- A downloaded or confirmed file whose size or mtime no longer match what the manifest recorded was changed by
  someone else: it is turned into `pending` instead of being wiped.
- On a case-insensitive disk `Notes.md` and `notes.md` are one file: a case twin that is not wipeable blocks the wipe.
- Wipe unlinks first and drops the entry afterwards. A failed unlink keeps the entry and is reported.
- `wipe_call` follows spec 4.2 item 3: it wipes nothing for a call while any file of that call is not wipeable,
  including a file found changed behind the manifest in a check that runs before any unlink. A failed unlink or a
  blocking case twin found during the wipe itself can still leave part of a call; those files are reported.
- Data writes keep their temp file in the reserved folder `<root>/.sx3-tmp/` under a random name, never next to the
  data. The app-start wipe empties that folder under the lock, so a killed write leaves nothing behind for long, and
  no file next to the data is ever removed because of its name.
- PB-367: a recorded call (its key is its transcript's path, `<project>/live/.../<stem>.md`) is wiped only once its
  `<stem>.quality.json` is in the manifest as `confirmed` (`quality_rel`): the quality run starts in the background after
  the call and reads the transcript, so a wipe before it would leave its file with no copy on the server. Every wipe
  (`wipe_call`, `wipe_expired`, `wipe_app_start`) keeps such a call whole, and the quality file of a call goes last. A
  call of only server copies (prepared material, a restored call: entries made by `add_downloaded`, marked `from_server`)
  is not held by this rule. Round 2: the quality judge writes the file again after the call, so the confirmed copy must
  also be unchanged on the disk and have the judge's final state (`quality_final`); a copy the judge rewrote after its
  confirm turns pending and goes up first. After `QUALITY_WAIT` a call whose judge never finished, or whose quality file
  was never written, is let go; a pending or changed quality file always holds.
- PB-367: `forget_gone_calls` drops the entries of a recorded call that is no longer on the disk at all (deleted, or
  moved to another project): its transcript and every file it listed are gone, so nothing of it is uploaded later and
  it no longer counts as waiting. It never removes a file, and a call with any file still on the disk keeps every entry.
  The decision is made per file by its name (`call_key`, `foreign_key`, as `CallReassign.key` and `belongs`): a file
  named for call B but registered under call A (two calls of one series folder) is given to B's registered transcript,
  or to no call, once A's transcript is gone, so it is sent and wiped with B and never dropped or held with A.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
import unicodedata
from pathlib import Path

from .. import call_layout, filelock

MANIFEST_VERSION = 1
MANIFEST_NAME = "manifest.json"
LOCK_NAME = "manifest.lock"
TMP_DIR = ".sx3-tmp"            # reserved folder under the root for temp files of data writes; never a workspace path
DAY = 86400.0
LOCK_TIMEOUT = 30.0

DOWNLOADED, PENDING, CONFIRMED = "downloaded", "pending", "confirmed"
STATES = (DOWNLOADED, PENDING, CONFIRMED)
WIPEABLE = (DOWNLOADED, CONFIRMED)

# PB-332: what the last upload pass learned about a pending file, kept on its entry as `upload`:
# {"kind", "call_id", "reason", "retry_at", "tries"}. Never a file name, a title or content. A pending entry with no
# `reason` waits (the next pass sends it); one with a reason is held: a reason in NOT_SENT_REASONS means it must not go
# up (it is not counted at all), any other reason means it keeps failing and shows as not synced, retried at `retry_at`.
# The state stays `pending` either way, so the wipe rules still keep the file. WorkspaceService.swift has the same rule.
UPLOAD_NOTE = "upload"
# `not_in_archive`: a file in a call's `.work/` that is not Pacenote's, so no call archive holds it (decision PB-332: it
# stays on this Mac like a voice print; it is not retried and not shown, and it keeps its call from being wiped)
NOT_SENT_REASONS = frozenset(("never_sent", "no_call_folder", "link", "missing", "not_in_archive"))
RETRY_FIRST = 300.0
RETRY_MAX = 3600.0


QUALITY_SUFFIX = ".quality.json"
FROM_SERVER = "from_server"     # PB-367: set by add_downloaded; kept when the copy turns pending after an edit


def quality_rel(call):
    """PB-367: the workspace path of a recorded call's quality file, or None when `call` is not a call's transcript
    path (`<project>/live/<file>.md` or `<project>/live/<folder>/<file>.md`; a RemoteOpen key `open/...` is not one)."""
    if not isinstance(call, str) or not call.endswith(".md") or "\\" in call or call.startswith("/"):
        return None
    parts = call.split("/")
    if len(parts) not in (3, 4) or parts[1] != "live" or any(p in ("", ".", "..") for p in parts):
        return None
    return call_layout.sidecar_of(call, QUALITY_SUFFIX).as_posix()


def call_key(path):
    """PB-367: the call a file is named for (`call_layout.parse`, the same key as `CallReassign.key` in Swift:
    `.../2026-12-17-1354-weekly-sync.app.md`, `.../.work/2026-12-17-1354-weekly-sync.app.quality.json` and
    `video/2026-12-17-1354-weekly-sync.recording.m4a` -> `2026-12-17-1354-weekly-sync`), or None for a name of no call."""
    p = call_layout.parse(path.rsplit("/", 1)[-1]) if isinstance(path, str) else None
    return p["key"] if p else None


def foreign_key(rel: str, call: str):
    """PB-367: the key of the other call a workspace file belongs to when it is registered under `call` but named for
    another call of the folder (two calls of one series folder: the app registers the folder's files under one call's
    key). None when the file is the call's own, or either name names no call (the file stays with `call`)."""
    own, k = call_key(call), call_key(rel)
    return k if own is not None and k is not None and k != own else None


def _recorded(entries: dict, call) -> bool:
    """A call this Mac recorded: one of its entries is pending or confirmed and was not a server copy."""
    return any(isinstance(e, dict) and e.get("call") == call and e.get("state") in (PENDING, CONFIRMED)
               and not e.get(FROM_SERVER) for e in entries.values())


def quality_held(entries: dict, call) -> bool:
    """PB-367: True while a recorded call has no confirmed quality file: none of its files may be wiped yet. The manifest
    part of the rule only; `Workspace` also waits for the judge's final state in the file (`Workspace._quality_held`)."""
    q = quality_rel(call)
    if q is None or not _recorded(entries, call):
        return False
    e = entries.get(q)
    return not (isinstance(e, dict) and e.get("state") == CONFIRMED)


# PB-367 round 2: the quality judge writes the same quality file again after the call (queued, then its result), so a
# confirmed copy is the last one only once the judge has a final state. The same rule as `analytics.is_final` and
# `quality_judge.FINAL_STATES` (copied, so the workspace does not load the judge; a test keeps them equal).
JUDGE_FINAL = ("done", "partial", "failed", "expired", "not_eligible")
# Team decision: a call whose judge never finishes, or whose quality run never writes the file, is kept at most this
# long, counted from the call's newest first registration. It is longer than the judge's longest expiry (the night
# queue's 72 h), so the judge's own `expired` normally closes the call first.
QUALITY_WAIT = 4 * 86400.0


def quality_final(data) -> bool:
    """The quality file's judge is done with it: a final `judge.state`, or the call is not eligible."""
    if not isinstance(data, dict):
        return False
    j = data.get("judge")
    if isinstance(j, dict) and isinstance(j.get("state"), str):
        return j["state"] in JUDGE_FINAL
    e = data.get("eligibility")
    return isinstance(e, dict) and e.get("eligible") is False


def upload_note(e) -> dict:
    n = e.get(UPLOAD_NOTE) if isinstance(e, dict) else None
    return n if isinstance(n, dict) else {}


def held_reason(e):
    """The reason a pending entry is held by the last pass, or None when it waits."""
    r = upload_note(e).get("reason")
    return r if isinstance(r, str) and r else None


def is_waiting(e) -> bool:
    """Pending and not held: the next upload pass sends it. Every waiting count uses this."""
    return isinstance(e, dict) and e.get("state") == PENDING and held_reason(e) is None


def is_not_synced(e) -> bool:
    """Pending and held for a reason that is not `must not go up`: it keeps failing, the person sees it as not synced."""
    r = held_reason(e) if isinstance(e, dict) and e.get("state") == PENDING else None
    return r is not None and r not in NOT_SENT_REASONS


def retry_delay(tries: int) -> float:
    """5, 10, 20, 40 minutes, then every hour."""
    return min(RETRY_MAX, RETRY_FIRST * (2 ** max(0, int(tries) - 1)))


class ManifestError(RuntimeError):
    """The manifest cannot be read or the workspace is busy. Nothing was changed and nothing may be wiped."""


def _empty_report() -> dict:
    return {"wiped": [], "blocked": [], "failed": [], "reclaimed": [], "dropped": [], "missing_pending": []}


def _replace(src, dst, tries: int = 6) -> None:
    """os.replace with a short retry: on Windows a scanner or an open handle can refuse it for a moment."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05 * (i + 1))


def _atomic_write(path: Path, data: bytes, tmp_dir: Path | None = None) -> None:
    """Write to a temp file, fsync, move it in. `tmp_dir` (same disk) holds the temp file instead of the target's
    folder; its name is random, so a fragment left by a killed process never carries the file name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if tmp_dir is None:
        tmp = path.with_name("{}.tmp-{}-{}".format(path.name, os.getpid(), secrets.token_hex(4)))
    else:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / "{}-{}.tmp".format(os.getpid(), secrets.token_hex(8))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    if os.name != "nt":
        with contextlib.suppress(OSError):
            fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


class Workspace:
    def __init__(self, root, workspace_max_days: float = 7.0, verify=None, hold=None):
        self.root = Path(root)
        self.workspace_max_days = float(workspace_max_days)
        # G8: `verify(path, entry) -> bool` hashes a confirmed file again right before it is removed and says whether
        # it still matches the confirmed `hmac_plain` (the worker passes its keyed hash). False or an error keeps the
        # file and makes it pending: an edit that kept the size and mtime is never removed. None: size and mtime only.
        self.verify = verify
        # G8: `hold(call) -> bool` keeps a whole call although every file is confirmed (Windows: a call that may still
        # be continued, or whose quality judge has not written its verdict yet). None: nothing is held.
        self.hold = hold

    # ---- paths -----------------------------------------------------------------------------------------------

    @staticmethod
    def _check_rel(rel) -> str:
        if not isinstance(rel, str) or not rel or "\\" in rel or rel.startswith("/"):
            raise ValueError("workspace path must be a relative POSIX path: {!r}".format(rel))
        parts = rel.split("/")
        for p in parts:
            if p in ("", ".", "..") or ":" in p:           # ":" is a drive or an NTFS alternate stream on Windows
                raise ValueError("workspace path part not allowed: {!r}".format(rel))
        first = parts[0].lower()
        if first.startswith(("manifest.json", "manifest.lock")) or first.rstrip(" .") == TMP_DIR:   # Windows drops a trailing dot or space
            raise ValueError("reserved name: {!r}".format(rel))
        return rel

    @property
    def _tmp_dir(self) -> Path:
        return self.root / TMP_DIR

    def _abs(self, rel: str) -> Path:
        self._check_rel(rel)
        p = self.root / rel
        root_real = os.path.realpath(self.root)
        if os.path.commonpath([root_real, os.path.realpath(p)]) != root_real:
            raise ValueError("path leaves the workspace: {!r}".format(rel))
        return p

    # ---- manifest io -----------------------------------------------------------------------------------------

    @property
    def _manifest_path(self) -> Path:
        return self.root / MANIFEST_NAME

    def _load(self) -> dict:
        p = self._manifest_path
        try:
            raw = p.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"version": MANIFEST_VERSION, "entries": {}}
        except OSError as e:
            raise ManifestError("manifest cannot be read: {}".format(e.__class__.__name__)) from e
        try:
            doc = json.loads(raw)
        except ValueError as e:
            raise ManifestError("manifest is not valid JSON") from e
        if not isinstance(doc, dict) or not isinstance(doc.get("entries"), dict) or not isinstance(doc.get("version"), int):
            raise ManifestError("manifest has an unexpected shape")
        if doc["version"] > MANIFEST_VERSION:
            raise ManifestError("manifest was written by a newer app")
        return doc

    def _save(self, doc: dict) -> None:
        self._clean_tmp()
        _atomic_write(self._manifest_path, json.dumps(doc, sort_keys=True, indent=1).encode("utf-8"))

    def _clean_tmp(self) -> None:
        for t in self.root.glob(MANIFEST_NAME + ".tmp-*"):
            with contextlib.suppress(OSError):
                os.unlink(t)

    def _clean_data_tmp(self, entries: dict) -> None:
        """Remove fragments of data writes a killed process left in the reserved temp folder. Runs only under the
        manifest lock (every data write holds it too, so no live write is touched). Fails closed: a symlinked folder
        is left alone, only regular files directly inside it are removed, and a file that is a tracked entry under
        another name (a link or an alias into this folder) is kept."""
        d = self._tmp_dir
        if os.path.islink(d) or not d.is_dir():
            return
        try:
            items = list(os.scandir(d))
        except OSError:
            return
        tracked = {os.path.normcase(os.path.realpath(self.root / k)) for k in entries}
        for it in items:
            try:
                if os.path.normcase(os.path.realpath(it.path)) in tracked:
                    continue
                if it.is_file(follow_symlinks=False) or it.is_symlink():
                    os.unlink(it.path)
            except OSError:
                pass

    @contextlib.contextmanager
    def _txn(self):
        """Lock, load, yield the document; the caller saves what it changes. Never nested (a second handle on the same
        lock file blocks on Windows)."""
        self.root.mkdir(parents=True, exist_ok=True)
        with filelock.locked(self.root / LOCK_NAME, timeout=LOCK_TIMEOUT) as f:
            if f is None:
                raise ManifestError("workspace is busy")
            yield self._load()

    def entries(self) -> dict:
        with self._txn() as doc:
            return json.loads(json.dumps(doc["entries"]))

    # ---- state changes ---------------------------------------------------------------------------------------

    @staticmethod
    def _twins(entries: dict, rel: str):
        low = unicodedata.normalize("NFC", rel).casefold()
        return [k for k in entries if k != rel and unicodedata.normalize("NFC", k).casefold() == low]

    @staticmethod
    def _stat(path: Path):
        try:
            st = os.stat(path)
        except OSError:
            return None, None
        return st.st_size, st.st_mtime_ns

    def mark_pending(self, rel: str, call: str | None = None, now: float | None = None) -> None:
        """Register `rel` as pending. Call it BEFORE the bytes are written, so there is no moment a file is on disk
        and wipeable. Clears the recorded hash: nothing can be confirmed until `write_bytes` or `stamp` sets it."""
        self._abs(rel)
        now = time.time() if now is None else now
        with self._txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict):
                e = {"prepared_at": now}
            e.update(state=PENDING, hmac_plain=None, object_id=e.get("object_id"), updated_at=now,
                     rev=int(e.get("rev") or 0) + 1, size=None, mtime_ns=None)
            e.pop(UPLOAD_NOTE, None)                           # new bytes: the next pass tries it at once
            if call is not None:
                e["call"] = call
            e.setdefault("call", None)
            doc["entries"][rel] = e
            self._save(doc)

    def write_bytes(self, rel: str, data: bytes, hmac_plain: str | None = None) -> None:
        """Atomically write the bytes of a file that was marked pending, then record its hmac_plain (default: `local-sha256:` plus the
        SHA-256 of the bytes, never a keyed value; the upload step passes the keyed value). A crash between the two leaves the hash empty,
        which can never be confirmed."""
        import hashlib
        path = self._abs(rel)
        with self._txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict) or e.get("state") != PENDING:
                raise ValueError("mark_pending first: {!r}".format(rel))
            _atomic_write(path, bytes(data), self._tmp_dir)
            e["hmac_plain"] = hmac_plain or "local-sha256:" + hashlib.sha256(data).hexdigest()
            e["size"], e["mtime_ns"] = self._stat(path)
            e["updated_at"] = time.time()
            self._save(doc)

    def stamp(self, rel: str, hmac_plain: str, size: int | None = None, mtime_ns: int | None = None) -> None:
        """Record the hmac_plain of a pending file that the caller wrote itself (a recording). Pass the `size` and
        `mtime_ns` the caller saw when it computed the hash: if the file changed since, `confirm` refuses. Without
        them the values at the moment of `stamp` are recorded."""
        path = self._abs(rel)
        with self._txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict) or e.get("state") != PENDING:
                raise ValueError("not pending: {!r}".format(rel))
            cur_size, cur_mtime = self._stat(path)
            e["hmac_plain"] = hmac_plain
            e["size"] = cur_size if size is None else int(size)
            e["mtime_ns"] = cur_mtime if mtime_ns is None else int(mtime_ns)
            self._save(doc)

    def confirm(self, rel: str, hmac_plain: str, object_id: str, verified_at: str | None = None) -> bool:
        """The server confirmed the checksum of `hmac_plain`. True only when the entry is pending, the file is there
        and `hmac_plain` is still the current one (a file edited during the upload stays pending). G8: `verified_at`
        is when the server read the stored bytes back; with `verify` set, a confirmed file without it is never removed."""
        path = self._abs(rel)
        if not hmac_plain:
            return False
        with self._txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict) or e.get("state") != PENDING or e.get("hmac_plain") != hmac_plain:
                return False
            size, mtime = self._stat(path)
            if size is None or (e.get("size") is not None and e["size"] != size) or                     (e.get("mtime_ns") is not None and e["mtime_ns"] != mtime):
                return False                                # the bytes changed since the hash was recorded
            e.update(state=CONFIRMED, object_id=object_id, size=size, mtime_ns=mtime, updated_at=time.time(),
                     verified_at=verified_at or None)
            e.pop(UPLOAD_NOTE, None)
            self._save(doc)
            return True

    def clear_stale_holds(self) -> list:
        """PB-332: a pending file held as `missing` or `link` whose regular file is there now waits again (the recorder
        marks a path pending before its bytes exist, so a pass in between held it). Runs in the app's `refresh` before it
        picks the projects to ask for. Returns the paths it cleared; never touches a file.
        PB-367: it first forgets the calls that are gone from the disk (`forget_gone_calls`), so the app's refresh before
        every pass drops a deleted or moved call's entries."""
        self.forget_gone_calls()
        cleared = []
        with self._txn() as doc:
            left = self.left_behind_calls(doc["entries"])
            for rel, e in doc["entries"].items():
                if not (isinstance(e, dict) and e.get("state") == PENDING and held_reason(e) in ("missing", "link")):
                    continue
                if e.get("call") in left:
                    continue                                   # PB-367: what is left of a gone call stays held
                try:
                    p = self._abs(rel)
                except ValueError:
                    continue
                if not os.path.islink(p) and p.is_file():
                    e.pop(UPLOAD_NOTE, None)
                    cleared.append(rel)
            if cleared:
                self._save(doc)
        return sorted(cleared)

    def _on_disk(self, rel: str) -> bool:
        """The path is there (a link counts). An unsafe path counts as there: fail closed, its entry is kept."""
        try:
            return os.path.lexists(self._abs(rel))
        except (ValueError, OSError):
            return True

    def gone_calls(self, entries: dict) -> set:
        """PB-367: the recorded calls (transcript keys) of `entries` that are gone from the disk: their transcript is not
        there and no entry of the call has its file there. A call with an entry in a state this app does not know is
        never one."""
        group: dict = {}
        for rel, e in entries.items():
            if isinstance(e, dict) and quality_rel(e.get("call")) is not None:
                group.setdefault(e["call"], []).append((rel, e))
        out = set()
        for call, items in group.items():
            if any(e.get("state") not in STATES for _, e in items):
                continue
            if self._on_disk(call) or any(self._on_disk(rel) for rel, _ in items):
                continue
            out.add(call)
        return out

    def left_behind_calls(self, entries: dict) -> set:
        """PB-367: the recorded calls whose registered transcript is gone while a file of the call is still on the disk
        (a delete or a move that left a file behind, or a move under way). What is left is never sent: the upload pass
        holds it as `missing` and the refresh does not let it wait again. Its entries and its files stay."""
        return {c for c in {e.get("call") for e in entries.values() if isinstance(e, dict)}
                if quality_rel(c) is not None and isinstance(entries.get(c), dict) and entries[c].get("call") == c
                and not self._on_disk(c)}

    def forget_gone_calls(self, prefix: str | None = None) -> list:
        """PB-367: a waiting call that was deleted, or moved to another project, leaves no entry behind: the entries of
        every call in `gone_calls` (inside `prefix/` when given) are dropped, so nothing of it is uploaded later and it is
        not counted as waiting. No file is touched: every one of them is already gone. Returns the dropped paths."""
        with self._txn() as doc:
            ents = doc["entries"]
            moved = self._rebind_foreign(ents, prefix)
            gone = {c for c in self.gone_calls(ents) if prefix is None or c.startswith(prefix + "/")}
            dropped = sorted(r for r, e in ents.items() if isinstance(e, dict) and e.get("call") in gone)
            for r in dropped:
                del ents[r]
            if dropped or moved:
                self._save(doc)
        return dropped

    def _rebind_foreign(self, ents: dict, prefix: str | None = None) -> bool:
        """PB-367: a file named for call B but registered under call A (one series folder holds both) is B's: once A's
        transcript is off the disk, its entry is given to B's registered transcript (same project, same key; None when
        B's transcript is not registered), so it is sent and wiped with B, never dropped or held with A. Only the `call`
        field changes (and a stale `missing` hold): its state, hash and object stay. A is a recorded call only: its
        transcript is registered under its own key (an upcoming call's key names no transcript entry), and a server copy
        (downloaded, or `from_server`) keeps its call. True when something changed."""
        changed = False
        owners: dict = {}
        for k, e in ents.items():
            if isinstance(e, dict) and e.get("call") == k and quality_rel(k) is not None:
                owners.setdefault((k.split("/", 1)[0], call_key(k)), []).append(k)
        for rel, e in ents.items():
            c = e.get("call") if isinstance(e, dict) else None
            if quality_rel(c) is None or (prefix is not None and not c.startswith(prefix + "/")) or self._on_disk(c):
                continue
            if not (isinstance(ents.get(c), dict) and ents[c].get("call") == c):
                continue                                       # not a recorded call's key
            if e.get("state") == DOWNLOADED or e.get(FROM_SERVER):
                continue                                       # a server copy stays where it was put
            fk = foreign_key(rel, c)
            if fk is None:
                continue
            cands = sorted(owners.get((rel.split("/", 1)[0], fk), []))
            e["call"] = next((k for k in cands if self._on_disk(k)), cands[0] if cands else None)
            if held_reason(e) == "missing":
                e.pop(UPLOAD_NOTE, None)                       # it waits again; the next pass looks at its file
            changed = True
        return changed

    def note_upload(self, rel: str, kind=None, call_id=None, reason=None, retry_at=None, tries=None) -> bool:
        """PB-332: record what the upload pass learned about a pending file (see UPLOAD_NOTE). Only the codes and ids
        given are kept, never a path or content; a value of the wrong shape is dropped. False, writing nothing, when the
        entry is not pending or the note is unchanged. The state, the hash and the file are never touched."""
        def code(v, n):
            return v if isinstance(v, str) and 0 < len(v) <= n and all(c.isalnum() or c in "_-" for c in v) else None
        note = {"kind": code(kind, 40), "call_id": code(call_id, 80), "reason": code(reason, 40),
                "retry_at": float(retry_at) if isinstance(retry_at, (int, float)) and not isinstance(retry_at, bool) else None,
                "tries": int(tries) if isinstance(tries, int) and not isinstance(tries, bool) and tries > 0 else 0}
        self._check_rel(rel)
        with self._txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict) or e.get("state") != PENDING or e.get(UPLOAD_NOTE) == note:
                return False
            e[UPLOAD_NOTE] = note
            self._save(doc)
            return True

    def add_downloaded(self, rel: str, data, hmac_plain: str, object_id: str, call: str | None = None,
                       now: float | None = None) -> bool:
        """Put a server object into the workspace as `downloaded`. `data` is bytes, or the path of a finished temp
        file on the same disk that is moved in (the caller's temp file must not live in the reserved `TMP_DIR`,
        which the app-start wipe empties). Returns False, writing nothing, when the path is pending, a case
        twin is pending or not wipeable, an untracked file is already there, or the file was edited behind the
        manifest (the entry then becomes pending). The entry is saved before the bytes land."""
        path = self._abs(rel)
        now = time.time() if now is None else now
        with self._txn() as doc:
            ents = doc["entries"]
            cur = ents.get(rel)
            if isinstance(cur, dict) and cur.get("state") not in WIPEABLE:
                return False
            if any(not (isinstance(ents[t], dict) and ents[t].get("state") in WIPEABLE) for t in self._twins(ents, rel)):
                return False
            if cur is None and os.path.lexists(path):
                return False
            if isinstance(cur, dict) and os.path.lexists(path):
                size, mtime = self._stat(path)
                if (cur.get("size") is not None and cur["size"] != size) or                         (cur.get("mtime_ns") is not None and cur["mtime_ns"] != mtime):
                    # edited behind the manifest: keep it, mark it pending, download nothing over it
                    cur.update(state=PENDING, hmac_plain=None, rev=int(cur.get("rev") or 0) + 1, size=None, mtime_ns=None)
                    self._save(doc)
                    return False
            ents[rel] = {"state": DOWNLOADED, "hmac_plain": hmac_plain, "object_id": object_id, "call": call,
                         "prepared_at": now,                  # a fresh download starts a fresh window
                         "updated_at": now, "rev": int((cur or {}).get("rev") or 0) + 1 if isinstance(cur, dict) else 1,
                         "size": None, "mtime_ns": None, FROM_SERVER: True}
            self._save(doc)                                   # the entry first: a crash never leaves an untracked file
            if isinstance(data, (bytes, bytearray)):
                _atomic_write(path, bytes(data), self._tmp_dir)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                _replace(data, path)
            ents[rel]["size"], ents[rel]["mtime_ns"] = self._stat(path)
            self._save(doc)
            return True

    # ---- wipe ------------------------------------------------------------------------------------------------

    def _wipe(self, doc: dict, want, report: dict, now: float | None = None) -> None:
        """Wipe every wipeable entry for which `want(rel, entry)` is true. Runs inside the caller's transaction."""
        now = time.time() if now is None else now
        ents = doc["entries"]
        # PB-367: a recorded call with no confirmed final quality file keeps every file; a call's quality file goes
        # last, and only when nothing else of its call is left (a failed unlink never leaves a call without it)
        calls = {e.get("call") for e in ents.values() if isinstance(e, dict) and e.get("call")}
        changed = self._reclaim_quality(ents, calls, report)
        held = {c for c in calls if self._quality_held(ents, c, now)}
        last = {quality_rel(c): c for c in calls if c not in held and quality_rel(c) is not None and _recorded(ents, c)}
        first = [r for r in sorted(ents) if r not in last]
        try:
            for rel in first + sorted(r for r in last if r in ents):
                e = ents.get(rel)
                if not isinstance(e, dict) or e.get("state") not in WIPEABLE or not want(rel, e):
                    continue
                if e.get("call") in held:
                    report["blocked"].append(rel)
                    continue
                if rel in last and any(isinstance(o, dict) and o.get("call") == last[rel] for k, o in ents.items() if k != rel):
                    report["blocked"].append(rel)
                    continue
                if any(not (isinstance(ents[t], dict) and ents[t].get("state") in WIPEABLE) for t in self._twins(ents, rel)):
                    report["blocked"].append(rel)
                    continue
                try:
                    path = self._abs(rel)
                except ValueError:
                    report["blocked"].append(rel)
                    continue
                if not os.path.lexists(path):
                    del ents[rel]
                    changed = True
                    report["dropped"].append(rel)
                    self._prune_dirs(path.parent, ents)       # a killed download leaves its call folder behind
                    continue
                if self._unverified(e):
                    report["blocked"].append(rel)          # G8: the server has not read it back yet
                    continue
                if self._changed_on_disk(path, e):
                    # changed behind the manifest: it may be the only copy of an edit, so it becomes pending
                    self._reclaim(e)
                    changed = True
                    report["reclaimed"].append(rel)
                    continue
                try:
                    os.unlink(path)
                except OSError:
                    report["failed"].append(rel)
                    continue
                del ents[rel]
                changed = True
                report["wiped"].append(rel)
                self._prune_dirs(path.parent, ents)
        finally:
            if changed:
                self._save(doc)

    def _unverified(self, e: dict) -> bool:
        """G8, strict mode (`verify` set): a confirmed file the server has not read back (`verified_at`) stays."""
        return self.verify is not None and e.get("state") == CONFIRMED and not e.get("verified_at")

    def _changed_on_disk(self, path: Path, e: dict) -> bool:
        """The file at an existing `path` is not what the manifest recorded (a link, not a file, other size or mtime)."""
        size, mtime = self._stat(path)
        if os.path.islink(path) or not path.is_file() or \
                (e.get("size") is not None and e["size"] != size) or \
                (e.get("mtime_ns") is not None and e["mtime_ns"] != mtime):
            return True
        if self.verify is None or e.get("state") != CONFIRMED:
            return False                                        # a downloaded copy is the server's: never hashed
        try:
            return not (e.get("hmac_plain") and self.verify(path, e))
        except Exception:
            return True                                         # unreadable now: keep it, it goes up again

    @staticmethod
    def _reclaim(e: dict) -> None:
        e.update(state=PENDING, hmac_plain=None, rev=int(e.get("rev") or 0) + 1, size=None, mtime_ns=None)

    def _reclaim_quality(self, ents: dict, calls, report: dict) -> bool:
        """PB-367 round 2: a confirmed quality file the judge wrote again after its confirm becomes pending, so its new
        bytes go up before its call may be wiped. True when an entry changed (the caller saves)."""
        changed = False
        for c in sorted(calls):
            q = quality_rel(c)
            e = ents.get(q) if q is not None and _recorded(ents, c) else None
            if not (isinstance(e, dict) and e.get("state") == CONFIRMED):
                continue
            try:
                path = self._abs(q)
            except ValueError:
                continue
            if os.path.lexists(path) and self._changed_on_disk(path, e):
                self._reclaim(e)
                report["reclaimed"].append(q)
                changed = True
        return changed

    def _no_quality_due(self, call) -> bool:
        """PB-455: the call's transcript is there and has no transcript line. The after-call code runs no quality (and no
        notes) for such a call (DeadCall.skipsNotes, PB-172), so its quality file is never written and the wait for it
        would only keep the confirmed copy on this PC for QUALITY_WAIT. A transcript that is missing or cannot be read
        says nothing: the call keeps waiting as before. A call still being recorded or finished is held by `hold`."""
        from ..transcript import parse_line
        try:
            text = self._abs(call).read_bytes().decode("utf-8", errors="replace")
        except (OSError, ValueError):
            return False
        return not any(parse_line(raw, 0, "Me") for raw in text.splitlines())

    def _quality_held(self, ents: dict, call, now: float) -> bool:
        """PB-367: True while none of a recorded call's files may be wiped: its quality file is not confirmed, or the
        confirmed copy is not the judge's last word (changed since the confirm, or no final judge state). After
        QUALITY_WAIT the call is let go when its quality file is confirmed and unchanged, or was never written; a
        pending or changed quality file always holds."""
        q = quality_rel(call)
        if q is None or not _recorded(ents, call):
            return False
        try:
            path = self._abs(q)
        except ValueError:
            return True
        starts = [e.get("prepared_at") for e in ents.values() if isinstance(e, dict) and e.get("call") == call]
        starts = [t for t in starts if isinstance(t, (int, float)) and not isinstance(t, bool)]
        late = bool(starts) and now - max(starts) > QUALITY_WAIT
        e = ents.get(q)
        if not isinstance(e, dict):
            if not os.path.lexists(path) and self._no_quality_due(call):
                return False                                     # PB-455: nothing will ever write it
            return not (late and not os.path.lexists(path))     # a file on disk with no entry is registered next
        if e.get("state") != CONFIRMED:
            return True
        if not os.path.lexists(path):
            return False                                         # confirmed, and gone from the disk already
        if self._changed_on_disk(path, e):
            return True
        try:
            data = json.loads(path.read_bytes())
        except (OSError, ValueError):
            data = None
        return not (quality_final(data) or late)

    def _prune_dirs(self, d: Path, ents: dict) -> None:
        root = os.path.realpath(self.root)
        keep = {os.path.realpath(self.root / k).rsplit(os.sep, 1)[0] for k in ents}
        while os.path.realpath(d) != root and os.path.commonpath([root, os.path.realpath(d)]) == root:
            if any(k == os.path.realpath(d) or k.startswith(os.path.realpath(d) + os.sep) for k in keep):
                return                                       # a writer that marked a path pending keeps its folder
            try:
                os.rmdir(d)
            except OSError:
                return
            d = d.parent

    def wipe_call(self, call: str, now: float | None = None) -> dict:
        """After the call (spec 4.2 item 3): wipe the call's files, but only when every one of them is wipeable."""
        now = time.time() if now is None else now
        report = _empty_report()
        with self._txn() as doc:
            mine = {r: e for r, e in doc["entries"].items() if isinstance(e, dict) and e.get("call") == call}
            blocked = sorted(r for r, e in mine.items() if e.get("state") not in WIPEABLE or self._unverified(e))
            if not blocked and mine and self.hold is not None and self.hold(call):
                blocked = sorted(mine)
            if blocked:
                report["blocked"] = blocked
                return report
            if self._reclaim_quality(doc["entries"], [call], report):   # the judge wrote it again: its new bytes go first
                self._save(doc)
                report["blocked"] = list(report["reclaimed"])
                return report
            if self._quality_held(doc["entries"], call, now):   # PB-367: no confirmed final quality file yet
                report["blocked"] = [quality_rel(call)]
                return report
            # a pass before any unlink: a file changed behind the manifest becomes pending and blocks the whole call
            for r in sorted(mine):
                try:
                    path = self._abs(r)
                except ValueError:
                    report["blocked"].append(r)
                    continue
                if os.path.lexists(path) and self._changed_on_disk(path, mine[r]):
                    self._reclaim(mine[r])
                    report["reclaimed"].append(r)
            if report["reclaimed"]:
                self._save(doc)
            if report["reclaimed"] or report["blocked"]:
                report["blocked"] = sorted(set(report["blocked"]) | set(report["reclaimed"]))
                return report
            self._wipe(doc, lambda r, e: r in mine, report, now)
        return report

    def wipe_expired(self, now: float | None = None) -> dict:
        """A prepared call that never happened (spec 4.2 item 4): files older than `workspace_max_days`."""
        now = time.time() if now is None else now
        limit = self.workspace_max_days * DAY
        report = _empty_report()
        with self._txn() as doc:
            self._wipe(doc, lambda r, e: isinstance(e.get("prepared_at"), (int, float)) and now - e["prepared_at"] > limit,
                       report, now)
        return report

    def wipe_app_start(self, now: float | None = None, needed_calls=()) -> dict:
        """App start (spec 4.2 item 5): wipe every wipeable file that no upcoming call within the window needs, and
        remove the temp files a killed process left (manifest temp files and the reserved `TMP_DIR`; a file next to
        the data is never removed by its name). Pending files are reported when their bytes are gone, never touched.
        `now` is accepted for symmetry with `wipe_expired`; which calls fall inside the window is the caller's
        choice, passed as `needed_calls`."""
        needed = set(needed_calls)
        report = _empty_report()
        with self._txn() as doc:
            self._clean_tmp()
            self._clean_data_tmp(doc["entries"])
            for rel, e in sorted(doc["entries"].items()):
                if isinstance(e, dict) and e.get("state") == PENDING:
                    try:
                        if not os.path.lexists(self._abs(rel)):
                            report["missing_pending"].append(rel)
                    except ValueError:
                        report["missing_pending"].append(rel)
            self._wipe(doc, lambda r, e: e.get("call") not in needed, report, now)
        return report
