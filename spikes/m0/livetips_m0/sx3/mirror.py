"""SX3 M3 mirror logic (PB-122 engine-T11, spec 1A.4 and 1A.5).

In M3 the project folder holds a read-only copy of Pacenote's own data. `Mirror.check()` is one pass of the three
triggers the spec names (a watcher event, the check at app start, the check before a preparation; the host calls it,
this module has no watcher). It compares the copy manifest (`MigrationManifest`, the file `sx3.switch` writes, entries
with `hmac_plain`, `object_id`, `origin = pacenote`, `member`) with the disk, then looks at the rest of the folder:

* A Pacenote file that was **changed**, **deleted** or **renamed** outside Pacenote is restored from the server at its
  manifest path. Before a changed file is replaced, the changed version is saved in `overwritten_dir` (the host passes
  the per-project folder `Application Support/Pacenote/overwritten/<project_id>/`) and kept `overwritten_keep_days`
  (default 30, counted from the day it was saved, not from the file's own mtime). The notice `storage.m3.restored` goes
  through the `events` port. A renamed copy is a deleted copy plus a new file of another app: the original path comes
  back and the renamed file stays as the person's own file.
* A file that is in the folder and not in the copy manifest is the person's **own** file, whatever its folder (a file
  another app creates in a call folder included): it is uploaded through the `upload_own` port by the rules of 1A.5 (the inventory
  already drops the exclusions) when it is new or its hash changed. Nothing here deletes or overwrites an own file, and
  there is no delete port; a recorded own file that is gone locally is only listed as still on the server.

Restore order, so that a failure at any point leaves the edited file where it was: download to a fragment on the same
disk and check its hash; save the edited version aside and check that copy; look at the file once more (it must still
be the file that was hashed); make it writable, replace it, make it read-only, update the manifest.

Only what can be proven is restored: the server object must be the person's (`mine`), `confirmed`, carry the entry's
`object_id` and, for a plain file, the entry's `hmac_plain`; a `.work` member needs the archive verified against its own
`hmac_plain` and the unpacked member to equal the entry. A server revision that differs is reported (`server_newer`),
never forced onto the disk: updating the copy to a newer revision is the copy update of Pacenote's own edits, not this
module. A file the copy never held in full (a `.speakers.json`, a file recorded with the hash of a stripped upload that
the server does not hold) simply fails the proof and is left alone. A `.speakers.json` is never replaced at all.

PB-122-int-I (BUG P): a service file of a call inside its `.work/` folder (`<stem>.app.quality.json`, the judge's file:
a sidecar name the classifier knows) is written by Pacenote itself, often after the copy landed (a judge pass over the
calls of the folder). A changed one is the app's own write, not an outside edit: it is not restored, nothing is saved aside
and nothing is told to the person. The copy manifest records the new bytes (`app_hmac_plain`, `app_written_at`) and the file
stays as the app left it (writable: the app writes it again). The server still holds the older revision, so a deleted one
still comes back from the server. Visible files (transcript, notes, sheet) and every other file keep the rule above.

Never handed to `upload_own`: a voice print, a `.speakers.json`, anything inside a `.work` folder, `live/graph/`, the
reserved tmp folder, an inventory item with `needs_split` or `sidecar_class = mac_only`, a Pacenote-kind file (not
`origin = own`, not `project_file`) that the copy manifest does not know (listed in `own_failed`), a link, a file that
is not a regular file, and nothing at all while a switch to M1 is unfinished (its "(from server)" twins are not own
files) or outside M3. Restores still run during such a switch. The first pass sends every existing own file (nothing
is seeded): `upload_own` must dedup by `hmac_plain`, as the server does. Whoever writes a new copy file must record it
in the manifest under the `<state>.run` lock, or this pass takes it for an own file. `sweep()` alone applies the keep
time in any mode.

Host ports (injected): `server.objects()` (as in `sx3.switch`), `server.download(obj, dest_path)`, `hmac_file(path)`,
`inventory(root)` (T4 `.upload` shape: `rel`, `kind`, `origin`, `needs_split`, `sidecar_class`), `upload_own(rel, path)` (answers exactly `True` on success),
`unpack(obj, path)` for `work_archive` objects, `events(name, **fields)`, `now()` (seconds, for tests), `tmp_dir`.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .. import call_layout as CL
from .. import filelock
from .classify import CLASS_UPLOAD, sidecar_class
from .migrate import MAC_ONLY, MigrationManifest, SPLIT_SUFFIX, WORK_DIR, _attr, _safe_rel, is_voice_print, is_work_lock
from .switch import (M3, PH_DONE, WORK_ARCHIVE, _make_read_only, _make_writable, _move_in, _stamp, _truthy_list)
from .workspace import TMP_DIR

EVENT_RESTORED = "storage.m3.restored"
KEEP_DAYS_DEFAULT = 30
GRAPH_DIR = "live/graph/"
DAY = 86400.0


@dataclass
class MirrorResult:
    status: str                                                # done | refused | busy
    reason: Optional[str] = None
    restored: Dict[str, str] = field(default_factory=dict)     # rel -> changed | deleted | renamed
    aside: Dict[str, str] = field(default_factory=dict)        # rel -> where the changed version was saved
    failed: Dict[str, str] = field(default_factory=dict)       # rel -> why it was not restored (the file is untouched)
    renamed_to: Dict[str, str] = field(default_factory=dict)   # rel -> where the renamed copy is now (kept as own)
    uploaded: List[str] = field(default_factory=list)          # own files sent
    own_failed: Dict[str, str] = field(default_factory=dict)   # own file -> why it was not sent (retried next pass)
    own_still_on_server: List[str] = field(default_factory=list)   # recorded own files that are gone locally
    swept: List[str] = field(default_factory=list)             # saved-aside versions older than the keep time, removed


class Mirror:
    def __init__(self, project_id: str, root, state: MigrationManifest, *, mode: str, server: Any,
                 hmac_file: Callable[[Any], str], inventory: Callable[[Path], Iterable[Any]],
                 upload_own: Optional[Callable[[str, Path], Any]] = None,
                 unpack: Optional[Callable[[Any, Any], Iterable[Tuple[str, bytes]]]] = None,
                 overwritten_dir=None, overwritten_keep_days: float = KEEP_DAYS_DEFAULT, tmp_dir=None,
                 events: Optional[Callable[..., None]] = None, now: Callable[[], float] = time.time):
        self.project_id = project_id
        self.root = Path(root)
        self.state = state
        self.mode = mode
        self.server = server
        self.hmac_file = hmac_file
        self.inventory = inventory
        self.upload_own = upload_own
        self.unpack = unpack
        self.overwritten_dir = Path(overwritten_dir) if overwritten_dir is not None else None
        self.keep_days = overwritten_keep_days
        self._events = events
        self._now = now
        self.hold: Optional[Callable[[str], bool]] = None        # Windows: a file of a call that goes on (asked live)
        self._frag = (Path(tmp_dir) / ("mirror-" + project_id)) if tmp_dir is not None else self.root / TMP_DIR
        self._objs: Optional[Dict[Any, Any]] = None              # the server's listing, read once per pass
        self._unpacked: Dict[Any, Optional[Dict[str, bytes]]] = {}   # archive object id -> members, once per pass

    # ---- small helpers -------------------------------------------------------------------------------------------

    def _held(self, rel: str) -> bool:
        return self.hold is not None and self.hold(rel)

    def _event(self, name: str, **fields: Any) -> None:
        if self._events is None:
            return
        try:
            self._events(name, project_id=self.project_id, **fields)
        except Exception:
            pass

    def _hash(self, p) -> Optional[str]:
        try:
            h = self.hmac_file(p)
        except Exception:
            return None
        return h if isinstance(h, str) and h else None

    def _target(self, rel: Any) -> Optional[Path]:
        """The path for a rel inside the project, or None (unsafe name, outside the folder, voice print, reserved)."""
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

    def _doc(self) -> dict:
        with self.state.txn() as doc:
            m = doc.get("mirror")
            return m if isinstance(m, dict) else {}

    def _set_mirror(self, mutate: Callable[[dict], None]) -> None:
        with self.state.txn() as doc:
            m = doc.get("mirror")
            m = m if isinstance(m, dict) else {}
            mutate(m)
            doc["mirror"] = m
            self.state.save(doc)

    def _uploads_held(self) -> bool:
        """A switch to M1 that has not finished: its "(from server)" twins are not own files and must not go up."""
        with self.state.txn() as doc:
            s = doc.get("switch")
        return isinstance(s, dict) and s.get("to") == "M1" and s.get("phase") != PH_DONE

    @contextlib.contextmanager
    def _run_lock(self):
        with filelock.locked(str(self.state.path) + ".run", timeout=0) as f:   # the switcher's lock: never both at once
            yield f is not None

    def _tmp_path(self, tag: str) -> Path:
        self._frag.mkdir(parents=True, exist_ok=True)
        return self._frag / "{}-{}.tmp".format(os.getpid(), tag)

    # ---- the pass ------------------------------------------------------------------------------------------------

    def check(self) -> MirrorResult:
        """One pass: restore what changed outside Pacenote, upload new own files, sweep old saved-aside versions."""
        with self._run_lock() as got:
            if not got:
                return MirrorResult("busy")
            if self.mode != M3:
                return MirrorResult("refused", "not_m3")
            self._objs, self._unpacked = None, {}
            shutil.rmtree(self._frag, ignore_errors=True)
            res = MirrorResult("done")
            try:
                entries = {r: e for r, e in sorted(self.state.entries().items())
                           if isinstance(e, dict) and e.get("origin") == "pacenote"}
                self._restore_all(entries, res)
                self._flush_notices(entries)
                if self._uploads_held():
                    res.reason = "own_upload_held"
                else:
                    self._own_files(entries, res)
                self._sweep(res)
            finally:
                shutil.rmtree(self._frag, ignore_errors=True)
            return res

    # ---- restore -------------------------------------------------------------------------------------------------

    def _server_objs(self) -> Optional[Dict[Any, Any]]:
        if self._objs is None:
            try:
                objs = _truthy_list(self.server.objects())
            except Exception:
                objs = None
            if objs is None:
                return None
            self._objs = {_attr(o, "object_id"): o for o in objs if _attr(o, "mine") is True}
        return self._objs

    def _restore_all(self, entries: Dict[str, dict], res: MirrorResult) -> None:
        missing: List[str] = []
        changed: List[Tuple[str, str, Optional[Tuple[int, int]]]] = []
        for rel, e in entries.items():
            p = self._target(rel)
            if p is None or self._held(rel):
                continue
            if not os.path.lexists(p):
                missing.append(rel)
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                res.failed[rel] = "unsafe_path"
                continue
            before = _stamp(p)                                      # taken before the hash: an edit after it shows
            h = self._hash(p)
            if h is None:
                res.failed[rel] = "hash_failed"
            elif self._app_written(rel) and h == e.get("app_hmac_plain"):
                continue                                            # the app's own newer bytes, already taken
            elif h == e.get("hmac_plain"):
                with contextlib.suppress(OSError):
                    if not self._held(rel):
                        _make_read_only(p)                          # a watcher event may only be a permission change
            elif self._app_written(rel):
                self._adopt_app_write(rel, p, h, before)
            else:
                changed.append((rel, h, before))
        moved = self._find_renamed(entries, missing)
        for rel, h, before in changed:
            self._restore(rel, entries[rel], h, "changed", res, before)
        for rel in missing:
            kind = "renamed" if rel in moved else "deleted"
            if self._restore(rel, entries[rel], None, kind, res) and rel in moved:
                res.renamed_to[rel] = moved[rel]

    @staticmethod
    def _app_written(rel: str) -> bool:
        """A service file of a call (inside `.work/`, a sidecar name of the call layout that the classifier knows as
        `upload`): Pacenote's own, written by the app after the copy landed. The person's files and the pages the
        research saved (`.work/web/...`) do not parse as one."""
        parts = rel.split("/")
        meta = CL.parse(parts[-1]) if WORK_DIR in parts[:-1] else None
        return meta is not None and not CL.visible(parts[-1]) and sidecar_class(meta["rest"]) == CLASS_UPLOAD

    def _adopt_app_write(self, rel: str, p: Path, h: str, before: Optional[Tuple[int, int]]) -> None:
        """Take the app's own newer bytes as the copy's state (BUG P): no restore, no aside, no notice."""
        if before is None or _stamp(p) != before:
            return                                                  # still being written: the next pass looks again
        st = _stamp(p)                                              # left writable: the app writes it again
        if st is None:
            return
        self.state.update(rel, size=st[0], mtime_ns=st[1], app_hmac_plain=h, app_written_at=self._now())

    def _flush_notices(self, entries: Dict[str, dict]) -> None:
        """A kill between the replace and the notice: the file is right, the notice was not sent. Send it now (at
        least once). A notice whose file is not the restored one is dropped (a later restore records it again)."""
        pending = self._doc().get("notice")
        if not isinstance(pending, dict):
            return
        for rel, note in sorted(pending.items()):
            p, e = self._target(rel), entries.get(rel)
            if p is not None and e is not None and os.path.isfile(p) and self._hash(p) == e.get("hmac_plain") \
                    and isinstance(note, dict):
                self._event(EVENT_RESTORED, rel=rel, kind=note.get("kind"), aside=note.get("aside"))
            self._set_mirror(lambda m, r=rel: m.get("notice", {}).pop(r, None))

    def _find_renamed(self, entries: Dict[str, dict], missing: List[str]) -> Dict[str, str]:
        """rel -> where a missing copy file went: a file the manifest does not know, with the same size and hash."""
        if not missing:
            return {}
        wanted: Dict[Tuple[int, str], str] = {}
        for rel in missing:
            e = entries[rel]
            if isinstance(e.get("size"), int) and isinstance(e.get("hmac_plain"), str):
                wanted[(e["size"], e["hmac_plain"])] = rel
        found: Dict[str, str] = {}
        for rel in self._inventory_rels():
            if rel in entries or not wanted:
                continue
            p = self.root / rel
            try:
                size = os.stat(p).st_size
            except OSError:
                continue
            if not any(k[0] == size for k in wanted):
                continue
            h = self._hash(p)
            hit = wanted.get((size, h)) if h else None
            if hit is not None:
                found[hit] = rel
        return found

    def _inventory_items(self) -> Dict[str, Any]:
        try:
            return {r: i for i in self.inventory(self.root) for r in [_attr(i, "rel")] if isinstance(r, str)}
        except Exception:
            return {}

    def _inventory_rels(self) -> List[str]:
        return sorted(self._inventory_items())

    def _fetch(self, rel: str, e: dict, tmp: Path, kind: str) -> Tuple[bool, str]:
        """Bring the server's bytes for `rel` into `tmp`, proven equal to the manifest entry. (ok, reason)."""
        want = e.get("hmac_plain")
        oid = e.get("object_id")
        objs = self._server_objs()
        if objs is None:
            return False, "server_unreadable"
        o = objs.get(oid)
        if o is None or _attr(o, "confirmed") is not True:
            return False, "not_on_server"
        if kind == "changed" and rel.rsplit("/", 1)[-1].lower().endswith(SPLIT_SUFFIX):
            return False, "speakers_never_replaced"       # never overwritten; a deleted one is only put back
        if _attr(o, "kind") == WORK_ARCHIVE or e.get("member"):
            return self._fetch_member(rel, o, want, tmp)
        if _attr(o, "hmac_plain") != want:
            return False, "server_newer"                           # not this module's job: never force an old/other revision
        try:
            self.server.download(o, tmp)
        except Exception:
            return False, "download_failed"
        return (True, "") if self._hash(tmp) == want else (False, "hmac_mismatch")

    def _fetch_member(self, rel: str, o: Any, want: Any, tmp: Path) -> Tuple[bool, str]:
        oid = _attr(o, "object_id")
        if oid not in self._unpacked:
            members: Optional[Dict[str, bytes]] = None
            if self.unpack is not None:
                arch = self._tmp_path("a")
                try:
                    self.server.download(o, arch)
                    if self._hash(arch) == _attr(o, "hmac_plain"):
                        members = {m: d for m, d in self.unpack(o, arch)}
                except Exception:
                    members = None
                finally:
                    with contextlib.suppress(OSError):
                        os.unlink(arch)
            self._unpacked[oid] = members
        members = self._unpacked[oid]
        if members is None:
            return False, "archive_unavailable"
        if rel not in members:
            return False, "not_in_archive"
        tmp.write_bytes(members[rel])
        return (True, "") if self._hash(tmp) == want else (False, "server_newer")

    def _save_aside(self, rel: str, p: Path, h: str) -> Optional[str]:
        """Copy the edited version into the overwritten folder (named by its hash), verify, record the save time."""
        if self.overwritten_dir is None:
            return None
        dest = self.overwritten_dir / (rel + "." + h[:16])
        try:
            if not (os.path.isfile(dest) and self._hash(dest) == h):
                dest.parent.mkdir(parents=True, exist_ok=True)
                frag = dest.with_name(dest.name + ".part")
                shutil.copyfile(p, frag)
                _move_in(frag, dest)
                if self._hash(dest) != h:
                    with contextlib.suppress(OSError):
                        os.unlink(dest)
                    return None
            key = os.path.relpath(dest, self.overwritten_dir).replace(os.sep, "/")
            now = self._now()
            self._set_mirror(lambda m: m.setdefault("aside", {}).__setitem__(key, now))
            return str(dest)
        except OSError:
            return None

    def _restore(self, rel: str, e: dict, edited_hash: Optional[str], kind: str, res: MirrorResult,
                 before: Optional[Tuple[int, int]] = None) -> bool:
        p = self._target(rel)
        if p is None:
            return False
        tmp = self._tmp_path("r")
        try:
            ok, why = self._fetch(rel, e, tmp, kind)
            if not ok:
                res.failed[rel] = why                                  # the file stays exactly as it is
                return False
            if self._held(rel):                                        # Continue call during the download
                return False
            if edited_hash is not None:
                a = self._save_aside(rel, p, edited_hash)
                if a is None:
                    res.failed[rel] = "aside_failed"
                    return False
                res.aside[rel] = a
            if kind == "changed" and (before is None or _stamp(p) != before):   # not the file that was hashed and saved
                res.failed[rel] = "changed_since_check"                 # edited again: look again next pass
                res.aside.pop(rel, None)
                return False
            if kind != "changed" and os.path.lexists(p):
                res.failed[rel] = "appeared_again"                      # the person put something there: never replace
                return False
            p.parent.mkdir(parents=True, exist_ok=True)
            note = {"kind": kind, "aside": res.aside.get(rel)}
            self._set_mirror(lambda m: m.setdefault("notice", {}).__setitem__(rel, note))   # survives a kill
            if os.path.lexists(p):
                _make_writable(p)                                       # replacing a read-only file fails on Windows
            _move_in(tmp, p)
            _make_read_only(p)
            st = os.stat(p)
            self.state.update(rel, size=st.st_size, mtime_ns=st.st_mtime_ns, restored_at=self._now())
            res.restored[rel] = kind
            self._event(EVENT_RESTORED, rel=rel, kind=kind, aside=res.aside.get(rel))
            self._set_mirror(lambda m: m.get("notice", {}).pop(rel, None))
            return True
        except OSError:
            res.failed[rel] = "restore_failed"
            return False
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)

    # ---- own files -----------------------------------------------------------------------------------------------

    def _is_own_candidate(self, rel: str, item: Any) -> Optional[str]:
        """None: it may go up as an own file. Otherwise why not ("" = not even worth a line). Fail closed: a file the
        inventory calls the person's own (`origin = own`, spec 4.6: anything unknown is own) or a plain `project_file`
        goes up; a file of a Pacenote kind that the copy manifest does not know (changed since its upload, a stripped
        kind such as a sheet with Verbatim text) is Pacenote's, held back and reported, and so is the graph file."""
        r = _safe_rel(rel)
        if r is None or is_voice_print(r) or is_work_lock(r) or r.lower().endswith(SPLIT_SUFFIX):
            return ""
        parts = r.split("/")
        if WORK_DIR in parts or parts[0] == TMP_DIR or r.startswith(GRAPH_DIR):
            return ""
        if self._target(r) is None:
            return ""
        if _attr(item, "needs_split") or _attr(item, "sidecar_class") == MAC_ONLY:
            return ""
        if _attr(item, "origin") != "own" and _attr(item, "kind") != "project_file":
            return "pacenote_file_not_in_copy"
        return None

    def _own_files(self, entries: Dict[str, dict], res: MirrorResult) -> None:
        own = self._doc().get("own") if isinstance(self._doc().get("own"), dict) else {}
        seen = set()
        for rel, item in sorted(self._inventory_items().items()):
            if rel in entries:
                continue
            why = self._is_own_candidate(rel, item)
            if why is not None:
                if why:
                    res.own_failed[rel] = why
                continue
            seen.add(rel)
            p = self.root / rel
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            st = _stamp(p)
            rec = own.get(rel) if isinstance(own.get(rel), dict) else {}
            if st is None or (rec.get("uploaded") and (rec.get("size"), rec.get("mtime_ns")) == st):
                continue                                                # nothing new since the last upload
            h = self._hash(p)
            if h is None:
                res.own_failed[rel] = "hash_failed"
                continue
            if rec.get("uploaded") and rec.get("hmac_plain") == h:       # touched, same bytes: just refresh the stamp
                self._own_record(rel, h, st)
                continue
            if self.upload_own is None:
                res.own_failed[rel] = "no_uploader"
                continue
            try:
                ok = self.upload_own(rel, p) is True
            except Exception:
                ok = False
            if ok and _stamp(p) == st:
                self._own_record(rel, h, st)
                res.uploaded.append(rel)
            else:
                res.own_failed[rel] = "upload_failed" if not ok else "changed_during_upload"
        res.own_still_on_server = sorted(r for r, v in own.items()
                                         if isinstance(v, dict) and v.get("uploaded") and r not in seen
                                         and not is_work_lock(r)
                                         and not os.path.lexists(self.root / r))

    def _own_record(self, rel: str, h: str, st: Tuple[int, int]) -> None:
        self._set_mirror(lambda m: m.setdefault("own", {}).__setitem__(
            rel, {"hmac_plain": h, "size": st[0], "mtime_ns": st[1], "uploaded": True}))

    # ---- the overwritten folder ----------------------------------------------------------------------------------

    def sweep(self) -> MirrorResult:
        """Remove saved-aside versions kept longer than `overwritten_keep_days`. Callable in any mode (the folder also
        holds what `Switcher` saved on the way to M2, and a project that left M3 still owes the keep time)."""
        with self._run_lock() as got:
            if not got:
                return MirrorResult("busy")
            res = MirrorResult("done")
            self._sweep(res)
            return res

    def _sweep(self, res: MirrorResult) -> None:
        """Only this project's overwritten folder is looked at. A version counts from the time recorded when it was
        saved; one with no record (a kill between the copy and the record, a fragment, a version the switch saved) falls
        back to its own mtime, which a copy sets at save time."""
        if self.overwritten_dir is None or not self.overwritten_dir.is_dir():
            return
        saved = self._doc().get("aside")
        saved = saved if isinstance(saved, dict) else {}
        limit = self._now() - self.keep_days * DAY
        base = os.path.realpath(self.overwritten_dir)
        for f in sorted(self.overwritten_dir.rglob("*")):
            try:
                if os.path.islink(f) or not f.is_file() or os.path.commonpath([base, os.path.realpath(f)]) != base:
                    continue
                key = f.relative_to(self.overwritten_dir).as_posix()
                at = saved.get(key)
                at = at if isinstance(at, (int, float)) else os.stat(f).st_mtime
                if at > limit:
                    continue
                _make_writable(f)
                os.unlink(f)
            except (OSError, ValueError):
                continue
            self._set_mirror(lambda m, k=key: m.get("aside", {}).pop(k, None))
            res.swept.append(key)
