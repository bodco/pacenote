"""SX3 switch data movement between storage modes (PB-122 engine-T10, spec 1A.3, 1A.4, 8.3, 4.6, owner answer 6).

M1 > M2 and M1 > M3 are the migration of engine-T8 and T9 (`sx3.migrate`, `sx3.localdelete`). This module moves the data
of the four other switches, and `adopt_copy` turns a finished M1 > M3 migration into the M3 copy. Every switch is
resumable (every step is idempotent and the state lives in a manifest outside the project folder), shows what moves
before it starts (`plan`), and leaves the project in its old mode until its last safe step has succeeded: the module
never changes the mode itself, the host's `set_mode(project_id, mode)` does, and it must answer exactly `True`.

    M2 > M3  `to_copy`   download the Pacenote data the person owns into the folder in today's layout, check each file
                         against its `hmac_plain`, mark it read-only, record it in the copy manifest, then flip to M3.
                         A file already there with the right hash is adopted, never downloaded again. A file there with
                         another hash is a conflict: nothing is overwritten and the switch stays in M2 (`blocked`).
    M3 > M2  `to_server` remove the copy files Pacenote wrote, then flip to M2. A copy file is removed only when it
                         equals a confirmed server object (`hmac_plain`) whose answer has `verified_at`, a `wrapped_key`
                         and, as for every local delete (answer 6), `backup_verified_at`; one that differs is saved aside
                         first (`aside_dir`, named by its content hash), and is removed only after the saved copy checks
                         out. Only files of the copy manifest with `origin = pacenote` in a fresh inventory are
                         touched; own files, voice prints, a `.speakers.json` without a proven voice store and a
                         cloud-synced folder stay (4.6). Every file is checked before the first one is removed: a file
                         whose backup copy is not there yet makes the run `waiting` and a file that must stay for
                         another reason makes it `blocked`; either way nothing is removed, the switch stays in M3 and a
                         later run finishes it.
    M2 or M3 > M1 `to_local`
                         Refused (nothing written, nothing deleted) when the organization forbids M1, when another Mac
                         still has `pending` files of the project, when this Mac does, or when any of those answers is
                         unknown. Then: download every object the person owns that has not expired (own graph items
                         through `restore_graph`), never overwriting (a differing file lands next to it as
                         "name (from server).ext"), require every part of every such object on disk (an archive that
                         unpacks to nothing is a failure, not "nothing to keep"), check every file on disk against its
                         object, re-list the server and require the same objects with the same `hmac_plain`, persist
                         the verified object ids, flip to M1, make the files writable, and only then delete exactly
                         those objects on the server. A kill or an error before the flip keeps the project in its mode
                         (M3 copy files stay read-only) and deletes nothing on the server; a kill after the flip
                         resumes into the same after-flip steps and the server delete.
                         Expired recordings are counted, not an error. Colleagues' material (`mine` not `True`) is
                         never downloaded and never listed for deletion.

The person's own folder files are never deleted, moved or overwritten by any of it. Download fragments live in
`tmp_dir/switch-<project>` (a host folder on the same disk, outside the project; wiped at the start of each run), or,
without `tmp_dir`, in the reserved `.sx3-tmp` folder under the project, which the inventory and the watcher must then
skip. A voice print never comes from the server and is never written. A `.speakers.json` that is already on disk and
differs from the archive's copy (the archive has the voice vectors split out, the local file still has them, or the
server has a newer revision) is never overwritten. In M2 > M3 it is left as it is (no conflict, no twin, `kept` says
`local_speakers_kept`, not a copy file; the archive stays on the server). On the way to M1 the archive is deleted on the
server, so its copy lands next to the original as "name.speakers (from server).json" (a later move
to the server leaves it here, `migrate.is_server_twin`). The copy manifest also carries
the switch state (`doc["switch"]`).

Host ports (all injected, none implemented here; the object contract and crypto live in other tasks):
`server.objects()` (objects as mappings or objects: `object_id`, `rel`, `kind`, `origin`, `hmac_plain`, `size`,
`mine`, `expired`, `confirmed`), `server.download(obj, dest_path)` (writes the decrypted bytes), `server.delete(ids)`,
`server.pending_elsewhere()`, `server.org_forbids_m1()`, `hmac_file(path)`, `set_mode`, `status(object_id)` (T9's shape),
`unpack(obj, path)` for `work_archive` objects (list of `(rel, bytes)`), `inventory(root)` (T4), `is_cloud_synced(path)`,
`voice_store_has(rel)`, `pending_here()`, `restore_graph(project_id)`.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .. import filelock
from .migrate import (CONFIRMED, FROM_SERVER, SOURCE_ARCHIVE, MigrationManifest, _attr, _safe_rel, is_voice_print,
                      server_blockers, SPLIT_SUFFIX)
from .workspace import TMP_DIR

M1, M2, M3 = "M1", "M2", "M3"
WORK_ARCHIVE = "work_archive"
EVENT_FLIPPED = "sx3.switch.flipped"
EVENT_SERVER_DELETED = "sx3.switch.server_deleted"
EVENT_REFUSED = "sx3.switch.refused"
WAITING = "no_backup_copy"
# kept for a reason that does not block the flip (the file simply stays where it is)
LEFT_BEHIND = frozenset(("cloud_synced", "not_pacenote", "voice_print", "voice_store_not_proven"))

PH_DOWNLOAD, PH_VERIFIED, PH_FLIPPING, PH_FLIPPED, PH_DONE = "download", "verified", "flipping", "flipped", "done"


# --------------------------------------------------------------------------------------------- file operations
# Small wrappers so that a test can stand in for a kill between any two of them.

def _make_writable(p) -> None:
    with contextlib.suppress(OSError):
        os.chmod(p, os.stat(p).st_mode | stat.S_IWUSR)


def _make_read_only(p) -> None:
    os.chmod(p, os.stat(p).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def _move_in(src, dst) -> None:
    os.replace(src, dst)


def _remove_file(p) -> None:
    _make_writable(p)
    os.unlink(p)


# ------------------------------------------------------------------------------------------------------ results

@dataclass
class SwitchPlan:
    """What a switch would do, for the confirmation dialog (count and size first, recordings included)."""
    kind: str
    count: int = 0
    size: int = 0
    expired: List[str] = field(default_factory=list)       # recordings gone by retention: cannot come back
    changed: List[str] = field(default_factory=list)       # M3 > M2: copy files that differ and are saved aside
    blockers: List[str] = field(default_factory=list)


@dataclass
class SwitchResult:
    status: str        # done | refused | blocked | incomplete | waiting | delete_pending | busy
    reason: Optional[str] = None
    written: List[str] = field(default_factory=list)       # rels written or adopted into the folder
    removed: List[str] = field(default_factory=list)       # rels removed from the folder (M3 > M2)
    aside: Dict[str, str] = field(default_factory=dict)    # rel -> where the differing version was saved
    kept: Dict[str, str] = field(default_factory=dict)     # rel -> why it stays
    expired: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    failed: Dict[str, str] = field(default_factory=dict)   # rel -> reason (hmac_mismatch, download_failed, ...)
    deleted_on_server: List[str] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)


def _stamp(p) -> Optional[Tuple[int, int]]:
    try:
        st = os.stat(p)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _revisions(objs: Iterable[Any]) -> set:
    return {(_attr(o, "object_id"), _attr(o, "hmac_plain")) for o in objs}


def _truthy_list(v: Any) -> Optional[List[Any]]:
    """The answer as a list, or None when it is not one (an unknown answer is never 'nothing')."""
    return list(v) if isinstance(v, (list, tuple, set, frozenset)) else None


# ---------------------------------------------------------------------------------------------------- the switch

class Switcher:
    def __init__(self, project_id: str, root, state: MigrationManifest, *, mode: str, server: Any,
                 hmac_file: Callable[[Any], str], set_mode: Callable[[str, str], Any],
                 status: Optional[Callable[[str], Any]] = None,
                 inventory: Optional[Callable[[Path], Iterable[Any]]] = None,
                 is_cloud_synced: Optional[Callable[[str], Any]] = None,
                 voice_store_has: Optional[Callable[[str], bool]] = None,
                 unpack: Optional[Callable[[Any, Any], Iterable[Tuple[str, bytes]]]] = None,
                 pending_here: Optional[Callable[[], Any]] = None,
                 restore_graph: Optional[Callable[[str], Any]] = None,
                 aside_dir=None, tmp_dir=None, events: Optional[Callable[..., None]] = None,
                 before_object: Optional[Callable[[], bool]] = None):
        self.project_id = project_id
        self.root = Path(root)
        self.state = state
        self.mode = mode
        self.server = server
        self.hmac_file = hmac_file
        self.set_mode = set_mode
        self.status = status
        self.inventory = inventory
        self.is_cloud_synced = is_cloud_synced
        self.voice_store_has = voice_store_has
        self.unpack = unpack
        self.pending_here = pending_here
        self.restore_graph = restore_graph
        self.aside_dir = Path(aside_dir) if aside_dir is not None else None
        self._events = events
        # PB-279: called before each object is downloaded and before each local file is removed (never inside one). It
        # may block while a pause (call, battery, metered network) lasts and returns True if it waited; it raises to
        # end the run (a stop), which leaves the switch resumable like a kill
        self.before_object = before_object
        # fragments of a download: a host folder on the same disk but outside the project (a decrypted half recording
        # must not sit where the own-file watcher or a cloud sync can see it); the reserved folder under the project
        # is only the fallback, and the inventory and the watcher must then skip it
        self._frag = (Path(tmp_dir) / ("switch-" + project_id)) if tmp_dir is not None else self.root / TMP_DIR
        self._member_rels: set = set()                           # rels that came out of a `.work` archive this run
        self._complete: set = set()                              # object ids whose every part is on disk this run

    # ---- small helpers -------------------------------------------------------------------------------------------

    def _event(self, name: str, **fields: Any) -> None:
        if self._events is None:
            return
        try:
            self._events(name, project_id=self.project_id, **fields)
        except Exception:
            pass

    @property
    def _tmp(self) -> Path:
        return self._frag

    def _clean_tmp(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _tmp_path(self, tag: str) -> Path:
        self._tmp.mkdir(parents=True, exist_ok=True)
        return self._tmp / "{}-{}.tmp".format(os.getpid(), tag)

    def _target(self, rel: Any) -> Optional[Path]:
        """The path for a server rel inside the project, or None (unsafe name, link, outside, voice print, reserved)."""
        r = _safe_rel(rel)
        if r is None or is_voice_print(r) or r.split("/", 1)[0] == TMP_DIR:
            return None
        p = self.root / r
        try:
            root = os.path.realpath(self.root)
            if os.path.islink(p) or os.path.commonpath([root, os.path.realpath(p.parent)]) != root:
                return None
        except (OSError, ValueError):
            return None
        return p

    def _hash(self, p) -> Optional[str]:
        try:
            h = self.hmac_file(p)
        except Exception:
            return None
        return h if isinstance(h, str) and h else None

    def _mine(self) -> Optional[List[Any]]:
        """The person's own objects of the project (colleagues' never), or None when the server cannot answer."""
        try:
            objs = _truthy_list(self.server.objects())
        except Exception:
            return None
        if objs is None:
            return None
        return [o for o in objs if _attr(o, "mine") is True]

    def _sw(self) -> dict:
        with self.state.txn() as doc:
            s = doc.get("switch")
            return dict(s) if isinstance(s, dict) else {}

    def _set_sw(self, **fields: Any) -> None:
        with self.state.txn() as doc:
            s = doc.get("switch")
            s = dict(s) if isinstance(s, dict) else {}
            s.update(fields)
            doc["switch"] = s
            self.state.save(doc)

    def _flip(self, to: str) -> bool:
        try:
            ok = self.set_mode(self.project_id, to) is True
        except Exception:
            return False
        if ok:
            self._event(EVENT_FLIPPED, mode=to)
        return ok

    @contextlib.contextmanager
    def _run_lock(self):
        with filelock.locked(str(self.state.path) + ".run", timeout=0) as f:
            yield f is not None

    # ---- landing a server object in the folder -------------------------------------------------------------------

    def _expected(self, o: Any) -> Optional[Tuple[str, str]]:
        oid, h = _attr(o, "object_id"), _attr(o, "hmac_plain")
        return (oid, h) if isinstance(oid, str) and oid and isinstance(h, str) and h else None

    def _free_name(self, p: Path, h: str) -> Tuple[Optional[Path], bool]:
        """`name (from server).ext` (then 2, 3, ...): (path, already_there_with_this_hash). Never an existing file with
        other bytes."""
        for n in range(1, 50):
            tag = FROM_SERVER if n == 1 else " (from server {})".format(n)
            q = p.with_name(p.stem + tag + p.suffix)
            if not os.path.lexists(q):
                return q, False
            if os.path.isfile(q) and not os.path.islink(q) and self._hash(q) == h:
                return q, True
        return None, False

    def _place(self, tmp: Path, rel: str, h: str, *, keep_both: bool, res: SwitchResult) -> Optional[str]:
        """Move a checked fragment to its path. Returns the rel it landed at, or None (conflict or failure, noted in
        `res`). An existing file is never replaced."""
        p = self._target(rel)
        if p is None:
            res.failed[rel] = "unsafe_path"
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(p):
            _move_in(tmp, p)
            return rel
        if os.path.isfile(p) and not os.path.islink(p) and self._hash(p) == h:
            return rel                                         # already there, same bytes
        if not keep_both:
            res.conflicts.append(rel)
            return None
        q, there = self._free_name(p, h)
        if q is None:
            res.failed[rel] = "no_free_name"
            return None
        if not there:
            _move_in(tmp, q)
        return q.relative_to(self.root).as_posix()

    def _land(self, o: Any, *, keep_both: bool, res: SwitchResult) -> List[Tuple[str, str, str]]:
        """Bring one object into the folder. Returns `[(rel, object_id, hmac_plain)]` of what is on disk and checked
        (several for a `.work` archive). Failures and conflicts are noted in `res`; nothing is overwritten."""
        exp = self._expected(o)
        rel = _attr(o, "rel")
        if exp is None or not isinstance(rel, str):
            res.failed[str(rel)] = "bad_object"
            return []
        oid, want = exp
        kind = _attr(o, "kind")
        if kind != WORK_ARCHIVE:
            p = self._target(rel)
            if p is None:
                res.failed[rel] = "unsafe_path"
                return []
            if os.path.isfile(p) and not os.path.islink(p) and self._hash(p) == want:
                self._complete.add(oid)
                return [(rel, oid, want)]                      # the copy file is the object: no download
            if os.path.lexists(p) and not keep_both:
                res.conflicts.append(rel)
                return []
        tmp = self._tmp_path("o")
        try:
            self.server.download(o, tmp)
            if self._hash(tmp) != want:
                res.failed[rel] = "hmac_mismatch"
                return []
            if kind == WORK_ARCHIVE:
                return self._land_members(o, tmp, oid, keep_both=keep_both, res=res)
            landed = self._place(tmp, rel, want, keep_both=keep_both, res=res)
            if landed is None:
                return []
            self._complete.add(oid)
            return [(landed, oid, want)]
        except Exception:
            res.failed[rel] = "download_failed"
            return []
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)

    def _land_members(self, o: Any, archive: Path, oid: str, *, keep_both: bool,
                      res: SwitchResult) -> List[Tuple[str, str, str]]:
        rel = _attr(o, "rel")
        if self.unpack is None:
            res.failed[rel] = "no_unpacker"
            return []
        out = []
        members = 0
        complete = True
        for i, (mrel, data) in enumerate(self.unpack(o, archive)):
            members += 1
            frag = self._tmp_path("m{}".format(i))
            try:
                frag.write_bytes(data)
                h = self._hash(frag)
                if h is None:
                    res.failed[mrel] = "hash_failed"
                    complete = False
                    continue
                q = self._target(mrel)
                if not keep_both and q is not None and mrel.lower().endswith(SPLIT_SUFFIX) and os.path.isfile(q) \
                        and not os.path.islink(q) and self._hash(q) != h:
                    res.kept[mrel] = "local_speakers_kept"    # the local file still holds the voice vectors the
                    continue                                   # archive had split out: it is the fuller one. The
                    # server keeps the archive in M3; on the way to M1 (keep_both) the archive's copy lands as a twin
                landed = self._place(frag, mrel, h, keep_both=keep_both, res=res)
                if landed is not None:
                    out.append((landed, oid, h))
                    self._member_rels.add(landed)
                else:
                    complete = False
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(frag)
        if members == 0:
            res.failed[rel] = "empty_archive"                  # never taken as "nothing to keep"
            complete = False
        if complete:
            self._complete.add(oid)
        return out

    def _gate(self) -> bool:
        """PB-279: True if the host held the run back (a pause) before the next object."""
        return bool(self.before_object()) if self.before_object is not None else False

    def _land_all(self, objs: List[Any], *, keep_both: bool, res: SwitchResult) -> List[Tuple[str, str, str]]:
        landed: List[Tuple[str, str, str]] = []
        for o in sorted(objs, key=lambda x: str(_attr(x, "rel"))):
            self._gate()
            landed += self._land(o, keep_both=keep_both, res=res)
        return landed

    def _verify_disk(self, landed: List[Tuple[str, str, str]], res: SwitchResult) -> bool:
        """Every landed file is on disk and hashes to what the server's object (or its archive) says."""
        ok = True
        for rel, _oid, h in landed:
            p = self.root / rel
            if not (os.path.isfile(p) and not os.path.islink(p)) or self._hash(p) != h:
                res.failed[rel] = "verify_failed"
                ok = False
        return ok

    # ---- plan ----------------------------------------------------------------------------------------------------

    def plan(self, to: str) -> SwitchPlan:
        """Count and size of what the switch to `to` moves, recordings included; expired recordings listed. Writes
        nothing and asks the server only for its object list."""
        p = SwitchPlan(kind="to_" + to)
        if to == M2:
            for rel, e in self.state.entries().items():
                if isinstance(e, dict) and os.path.isfile(self.root / rel):
                    p.count += 1
                    p.size += int(e.get("size") or 0)
                    h = self._hash(self.root / rel)
                    if h != e.get("hmac_plain"):
                        p.changed.append(rel)
            return p
        if to == M3 and self.mode == M2:
            why = self._pending_block()
            if why:
                p.blockers.append(why)               # QA live (0.36.1): a call still waiting here would be stranded
        objs = self._mine()
        if objs is None:
            p.blockers.append("server_unreadable")
            return p
        for o in objs:
            if to == M3 and _attr(o, "origin") != "pacenote":
                continue
            if _attr(o, "expired") is True:
                p.expired.append(str(_attr(o, "rel")))
                continue
            p.count += 1
            p.size += int(_attr(o, "size") or 0)
        return p

    # ---- M2 > M3 -------------------------------------------------------------------------------------------------

    def to_copy(self) -> SwitchResult:
        """M2 > M3: download Pacenote's own data into the folder, hash-check, read-only, copy manifest, flip."""
        with self._run_lock() as got:
            if not got:
                return SwitchResult("busy")
            self._clean_tmp()
            try:
                return self._to_copy()
            finally:
                self._clean_tmp()

    def _to_copy(self) -> SwitchResult:
        res = SwitchResult("incomplete")
        sw = self._sw()
        if self.mode == M3 and sw.get("to") == M3 and sw.get("phase") in (PH_FLIPPING, PH_DONE):   # a restart after it
            self._set_sw(phase=PH_DONE)
            return SwitchResult("done")
        if self.mode != M2:
            return SwitchResult("refused", "not_m2")
        why = self._pending_block()
        if why:
            # QA live (0.36.1): a call whose files still wait in the workspace (a quit before its upload) has no server
            # copy to bring into the folder, and after the flip no M2 pass would send it: it would be stranded
            return SwitchResult("refused", why)
        objs = self._mine()
        if objs is None:
            return SwitchResult("blocked", "server_unreadable", blockers=["server_unreadable"])
        wanted = []
        for o in objs:
            if _attr(o, "origin") != "pacenote":
                continue                                         # own files are already in the folder
            if _attr(o, "expired") is True:
                res.expired.append(str(_attr(o, "rel")))
                continue
            wanted.append(o)
        self._set_sw(**{"from": M2, "to": M3, "phase": PH_DOWNLOAD})
        self._record_landed(self._land_all(wanted, keep_both=False, res=res), res)
        if res.failed or res.conflicts:
            res.status = "blocked" if res.conflicts and not res.failed else "incomplete"
            res.reason = "conflict" if res.conflicts and not res.failed else "download_failed"
            return res
        self._set_sw(phase=PH_FLIPPING)
        if not self._flip(M3):
            res.reason = "flip_failed"
            return res
        self._set_sw(phase=PH_DONE)
        res.status = "done"
        return res

    def _record_landed(self, landed, res: SwitchResult, hold: Optional[Callable[[str], bool]] = None) -> None:
        """Each landed file hash-checked, made read-only and recorded in the copy manifest (origin pacenote)."""
        for rel, oid, h in landed:
            if hold is not None and hold(rel):
                continue
            p = self.root / rel
            try:
                if self._hash(p) != h:
                    res.failed[rel] = "verify_failed"
                    continue
                _make_read_only(p)
                st = os.stat(p)
                self.state.update(rel, hmac_plain=h, object_id=oid, size=st.st_size, mtime_ns=st.st_mtime_ns,
                                  origin="pacenote", member=rel in self._member_rels, written_at=time.time())
                res.written.append(rel)
            except OSError:
                res.failed[rel] = "read_only_failed"

    def give_back(self, is_open: Callable[[str], bool]) -> List[str]:
        """The copy's files of a call that is not done on this PC: writable again and out of the copy manifest. Their
        bytes are not touched. A busy copy gives back on the next pass."""
        with self._run_lock() as got:
            out = [r for r, e in self.state.entries().items() if isinstance(e, dict) and e.get("origin") == "pacenote"
                   and is_open(r)] if got else []
            for rel in out:
                p = self._target(rel)
                if p is not None and os.path.isfile(p):
                    _make_writable(p)
                self._forget(rel)
            return out

    def catch_up(self, hold: Optional[Callable[[str], bool]] = None) -> SwitchResult:
        """M3: Pacenote's own server files that the copy does not hold yet land in the folder, as `to_copy` lands them
        (QA live, 0.36.1: a call a quit left waiting in the M2 workspace was sent only after the project moved to M3,
        so the switch never brought it into the folder). A path the copy manifest knows is never touched; a file of the
        person at that path is a conflict and stays. No flip; nothing is deleted. `hold(rel)`: a file of a call in the
        folder that is not done on this PC is neither brought nor made read-only."""
        with self._run_lock() as got:
            if not got:
                return SwitchResult("busy")
            self._clean_tmp()
            try:
                if self.mode != M3:
                    return SwitchResult("refused", "not_m3")
                res = SwitchResult("incomplete")
                objs = self._mine()
                if objs is None:
                    return SwitchResult("blocked", "server_unreadable", blockers=["server_unreadable"])
                ents = self.state.entries()
                # by object id: a call's .work archive is recorded under its members' paths with the archive's id
                known = {e.get("object_id") for e in ents.values() if isinstance(e, dict)} | set(ents)
                wanted = []
                for o in objs:
                    exp = self._expected(o)
                    if _attr(o, "origin") != "pacenote" or _attr(o, "expired") is True or exp is None:
                        continue
                    if exp[0] not in known and str(_attr(o, "rel")) not in known \
                            and not (hold is not None and hold(str(_attr(o, "rel")))):
                        wanted.append(o)
                self._record_landed(self._land_all(wanted, keep_both=False, res=res), res, hold)
                if res.failed or res.conflicts:
                    res.status = "blocked" if res.conflicts and not res.failed else "incomplete"
                    res.reason = "conflict" if res.conflicts and not res.failed else "download_failed"
                    return res
                res.status = "done"
                return res
            finally:
                self._clean_tmp()

    def adopt_copy(self, migration, hold: Optional[Callable[[str], bool]] = None) -> List[str]:
        """After M1 > M3 (nothing removed): record every confirmed Pacenote file that is still the file that was
        uploaded in the copy manifest and mark it read-only. Own files and archives are not copy files. A `.work`
        member records the hash of the file on disk. `hold(rel)`: a file of a call that is not done on this PC stays
        writable and out of the copy; a file the copy already has from the same object is left as it is."""
        done = []
        known = self.state.entries()
        for rel, e in sorted(migration.manifest.entries().items()):
            if not isinstance(e, dict) or e.get("state") != CONFIRMED or e.get("source") == SOURCE_ARCHIVE \
                    or e.get("origin") != "pacenote" or is_voice_print(rel):
                continue
            p = self._target(rel)
            if p is None or not os.path.isfile(p):
                continue
            st = os.stat(p)
            if (st.st_size, st.st_mtime_ns) != (e.get("size"), e.get("mtime_ns")):
                continue                                         # changed since upload: not the uploaded file
            oid = e.get("object_id")
            if not oid:
                for a in e.get("archive") or ():
                    oid = (migration.manifest.get(a) or {}).get("object_id") or oid
            if oid and (known.get(rel) or {}).get("object_id") == oid or hold is not None and hold(rel):
                continue
            h = self._hash(p)
            if not oid or h is None:
                continue
            try:
                _make_read_only(p)
            except OSError:
                continue
            self.state.update(rel, hmac_plain=h, object_id=oid, size=st.st_size, mtime_ns=st.st_mtime_ns,
                              origin="pacenote", member=bool(e.get("archive")))
            done.append(rel)
        return done

    # ---- M3 > M2 -------------------------------------------------------------------------------------------------

    def to_server(self) -> SwitchResult:
        """M3 > M2: remove matching copy files (a differing one saved aside first), then flip."""
        with self._run_lock() as got:
            if not got:
                return SwitchResult("busy")
            return self._to_server()

    def _origins(self) -> Optional[Dict[str, Any]]:
        if self.inventory is None:
            return None
        try:
            return {_attr(e, "rel"): _attr(e, "origin") for e in self.inventory(self.root)}
        except Exception:
            return None

    def _synced(self, path) -> bool:
        if self.is_cloud_synced is None:
            return True
        try:
            for p in {str(path), os.path.realpath(path)}:
                if self.is_cloud_synced(p) is not False:
                    return True
            return False
        except Exception:
            return True

    def _save_aside(self, rel: str, p: Path, h: str) -> Optional[str]:
        """Copy the differing file into the aside folder under a name made from its hash, verify, return the path."""
        if self.aside_dir is None:
            return None
        dest = self.aside_dir / (rel + "." + h[:16])
        try:
            if os.path.isfile(dest) and self._hash(dest) == h:
                return str(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            frag = dest.with_name(dest.name + ".part")
            shutil.copyfile(p, frag)
            _move_in(frag, dest)
            if self._hash(dest) != h:
                with contextlib.suppress(OSError):
                    os.unlink(dest)
                return None
            return str(dest)
        except OSError:
            return None

    def _to_server(self) -> SwitchResult:
        res = SwitchResult("incomplete")
        sw = self._sw()
        if self.mode == M2 and sw.get("to") == M2 and sw.get("phase") in (PH_FLIPPING, PH_DONE):   # a restart after it
            for rel in list(self.state.entries()):
                self._forget(rel)
            self._set_sw(phase=PH_DONE)
            return SwitchResult("done")
        if self.mode != M3:
            return SwitchResult("refused", "not_m3")
        objs = self._mine()
        if objs is None or self.status is None:
            return SwitchResult("blocked", "server_unreadable", blockers=["server_unreadable"])
        confirmed = {_attr(o, "object_id"): _attr(o, "hmac_plain") for o in objs if _attr(o, "confirmed") is True}
        origins = self._origins()
        if origins is None:
            return SwitchResult("blocked", "inventory_unreadable", blockers=["inventory_unreadable"])
        self._set_sw(**{"from": M3, "to": M2, "phase": PH_DOWNLOAD})
        hard = False
        doomed: List[Tuple[str, Tuple[int, int]]] = []
        for rel, e in sorted(self.state.entries().items()):     # first look at every file, remove nothing yet
            if not isinstance(e, dict):
                continue
            p = self.root / rel
            if not os.path.lexists(p):
                self._forget(rel)                                # removed already (or by the person): nothing to do
                continue
            why = self._why_kept(rel, e, p, origins, confirmed)
            if why == "changed":
                h = self._hash(p)
                a = self._save_aside(rel, p, h) if h else None
                if a is None:
                    res.kept[rel] = "aside_failed"
                    hard = True
                    continue
                res.aside[rel] = a
                why = None
            if why is not None:
                res.kept[rel] = why
                hard = hard or why not in LEFT_BEHIND and why != WAITING
                continue
            doomed.append((rel, _stamp(p)))                      # what was checked (and saved aside, if it differed)
        if hard:                                                 # the copy stays whole while the switch cannot finish
            res.status, res.reason = "blocked", "kept_files"
            return res
        if any(v == WAITING for v in res.kept.values()):
            res.status, res.reason = "waiting", WAITING
            return res
        recheck, stale = False, False                            # after a pause the facts above may be hours old
        for rel, seen in doomed:
            if self._gate():                                     # PB-279: held back by a pause, then released
                recheck = True
                objs, origins = self._mine(), self._origins()
                stale = objs is None or origins is None
                confirmed = {} if stale else {_attr(o, "object_id"): _attr(o, "hmac_plain") for o in objs
                                              if _attr(o, "confirmed") is True}
            if recheck and (stale or self._kept_after_pause(rel, origins, confirmed, res)):
                res.kept[rel] = "changed_since_check"            # not proven now: look again next run, remove nothing
                hard = True
                continue
            if seen is None or _stamp(self.root / rel) != seen:
                res.kept[rel] = "changed_since_check"            # edited after the check: look again next run
                hard = True
                continue
            try:
                _remove_file(self.root / rel)
            except OSError:
                res.kept[rel] = "unlink_failed"
                hard = True
                continue
            res.removed.append(rel)
            self._forget(rel)
        if hard:
            res.status, res.reason = "blocked", "kept_files"
            return res
        self._set_sw(phase=PH_FLIPPING)
        if not self._flip(M2):
            res.reason = "flip_failed"
            return res
        for rel in list(self.state.entries()):
            if rel in res.kept:
                self._forget(rel)                                # left in place as ordinary files in M2
        self._set_sw(phase=PH_DONE)
        res.status = "done"
        return res

    def _kept_after_pause(self, rel: str, origins: Dict[str, Any], confirmed: Dict[Any, Any], res: SwitchResult) -> bool:
        """The same look as before the pause, on fresh server facts. A file saved aside before the pause differs from
        the server's bytes by design: it stays removable (the stamp check still guards it)."""
        why = self._why_kept(rel, self.state.entries().get(rel) or {}, self.root / rel, origins, confirmed)
        return why is not None and not (why == "changed" and rel in res.aside)

    def _forget(self, rel: str) -> None:
        with self.state.txn() as doc:
            if rel in doc["entries"]:
                del doc["entries"][rel]
                self.state.save(doc)

    def _why_kept(self, rel: str, e: dict, p: Path, origins: Dict[str, Any], confirmed: Dict[Any, Any]) -> Optional[str]:
        """None: remove it. "changed": save aside first, then remove. Anything else: why it stays."""
        if is_voice_print(rel):
            return "voice_print"
        if rel.rsplit("/", 1)[-1].lower().endswith(SPLIT_SUFFIX):
            try:
                if not (self.voice_store_has is not None and self.voice_store_has(rel) is True):
                    return "voice_store_not_proven"
            except Exception:
                return "voice_store_not_proven"
        if e.get("origin") != "pacenote" or origins.get(rel) != "pacenote":
            return "not_pacenote"
        if os.path.islink(p) or not os.path.isfile(p) or self._target(rel) is None:
            return "unsafe_path"
        if self._synced(self.root) or self._synced(p):
            return "cloud_synced"
        oid = e.get("object_id")
        if oid not in confirmed:
            return "not_confirmed"
        blockers = [b.split(":", 1)[0] for b in server_blockers(self.status, oid, backup=True)]
        hard = [b for b in blockers if b != WAITING]
        if hard:
            return hard[0]
        h = self._hash(p)
        if h is None:
            return "hash_failed"
        same = (h == confirmed[oid]) if not e.get("member") else (h == e.get("hmac_plain"))
        if not same:
            return "changed"
        return WAITING if blockers else None

    # ---- M2 or M3 > M1 -------------------------------------------------------------------------------------------

    def to_local(self) -> SwitchResult:
        """M2 or M3 > M1: refusals, download, verify, flip, then the server delete of exactly those objects."""
        with self._run_lock() as got:
            if not got:
                return SwitchResult("busy")
            self._clean_tmp()
            try:
                return self._to_local()
            finally:
                self._clean_tmp()

    def _pending_block(self) -> Optional[str]:
        """`pending_here` while files of this project wait here for the server, `pending_unknown` when that cannot be
        told, else None (the switches away from M2 and to M1)."""
        try:
            here = _truthy_list(self.pending_here()) if self.pending_here is not None else None
        except Exception:
            here = None
        if here is None:
            return "pending_unknown"
        return "pending_here" if here else None

    def _refusal(self) -> Optional[str]:
        try:
            forbids = self.server.org_forbids_m1()
        except Exception:
            return "org_policy_unknown"
        if forbids is not False:
            return "org_forbids_m1" if forbids is True else "org_policy_unknown"
        try:
            elsewhere = _truthy_list(self.server.pending_elsewhere())
        except Exception:
            elsewhere = None
        if elsewhere is None:
            return "pending_unknown"
        if elsewhere:
            return "other_mac_pending"
        return self._pending_block()

    def _to_local(self) -> SwitchResult:
        sw = self._sw()
        if self.mode == M1:                                      # resume after the flip: only the server delete is left
            if sw.get("phase") in (PH_VERIFIED, PH_FLIPPED) and sw.get("to") == M1:
                return self._server_delete(SwitchResult("incomplete"), self._after_m1_flip())
            if sw.get("phase") == PH_DONE and sw.get("to") == M1:
                return SwitchResult("done")                      # a restart after everything finished
            return SwitchResult("refused", "already_m1")
        if self.mode not in (M2, M3):
            return SwitchResult("refused", "bad_mode")
        why = self._refusal()
        if why is not None:
            self._event(EVENT_REFUSED, reason=why)
            return SwitchResult("refused", why, blockers=[why])
        res = SwitchResult("incomplete")
        objs = self._mine()
        if objs is None:
            return SwitchResult("blocked", "server_unreadable", blockers=["server_unreadable"])
        wanted = []
        for o in objs:
            if _attr(o, "expired") is True:
                res.expired.append(str(_attr(o, "rel")))
            else:
                wanted.append(o)
        self._set_sw(**{"from": self.mode, "to": M1, "phase": PH_DOWNLOAD})
        landed = self._land_all(wanted, keep_both=True, res=res)
        for o in wanted:                                         # every part of every object on disk, or no flip
            if _attr(o, "object_id") not in self._complete:
                res.failed.setdefault(str(_attr(o, "rel")), "not_landed")
        if res.failed or res.conflicts:
            res.reason = "download_failed"
            return res
        if not self._graph_back(res):
            return res
        again = self._mine()                                     # the server must still hold exactly what we fetched,
        if again is None or _revisions(again) != _revisions(objs):     # same ids and same bytes (no newer revision)
            res.reason = "server_changed"
            return res
        if not self._verify_disk(landed, res):                   # the last look at the disk, right before the flip
            res.reason = "verify_failed"
            return res
        # the delete covers the person's objects only: what was downloaded and what already expired (no bytes left)
        why = self._refusal()                                    # a long download: ask again right before the flip
        if why is not None:
            self._event(EVENT_REFUSED, reason=why)
            res.status, res.reason, res.blockers = "refused", why, [why]
            return res
        oids = sorted({oid for _r, oid, _h in landed} | {_attr(o, "object_id") for o in objs
                                                          if _attr(o, "expired") is True})
        files = {rel: [oid, h] for rel, oid, h in landed}
        res.written = sorted(files)
        self._set_sw(phase=PH_VERIFIED, oids=oids, files=files, **{"to": M1})
        if not self._flip(M1):
            res.reason = "flip_failed"
            return res
        self._set_sw(phase=PH_FLIPPED)
        return self._server_delete(res, self._after_m1_flip())

    def _after_m1_flip(self) -> dict:
        """In M1 (also on a resume after a kill): the files are the person's again, the copy manifest is gone. Before
        the flip the copy files stay read-only, so a refusal or a failed flip leaves a proper M3 copy."""
        sw = self._sw()
        files = sw.get("files") if isinstance(sw.get("files"), dict) else {}
        for rel in list(files) + list(self.state.entries()):   # a copy file that got a twin is the person's too
            if self._target(rel) is not None and os.path.isfile(self.root / rel):
                _make_writable(self.root / rel)
        for rel in list(self.state.entries()):
            self._forget(rel)
        return sw

    def _graph_back(self, res: SwitchResult) -> bool:
        if self.restore_graph is None:
            res.reason, res.blockers = "graph_restore_missing", ["graph_restore_missing"]
            res.status = "blocked"
            return False
        try:
            ok = self.restore_graph(self.project_id) is True
        except Exception:
            ok = False
        if not ok:
            res.reason, res.blockers = "graph_not_restored", ["graph_not_restored"]
            return False
        return True

    def _server_delete(self, res: SwitchResult, sw: dict) -> SwitchResult:
        oids = [o for o in sw.get("oids") or () if isinstance(o, str)]
        files = sw.get("files") if isinstance(sw.get("files"), dict) else {}
        missing = [rel for rel in files if not os.path.lexists(self.root / rel)]
        if missing:                                              # never delete the server copy of what is not here
            res.status, res.reason, res.blockers = "blocked", "local_file_missing", ["missing:" + r for r in missing]
            return res
        try:
            ok = self.server.delete(oids) is True
        except Exception:
            ok = False
        if not ok:
            res.status, res.reason = "delete_pending", "server_delete_failed"
            return res
        self._set_sw(phase=PH_DONE)
        res.deleted_on_server = oids
        res.written = sorted(files)
        res.status = "done"
        self._event(EVENT_SERVER_DELETED, count=len(oids))
        return res
