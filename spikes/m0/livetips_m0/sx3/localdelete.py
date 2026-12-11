"""SX3 local delete of Pacenote's migrated originals (PB-122 engine-T9, spec 8.2 step 5, 8.3, 4.6, owner answer 6).

After a project flipped to M2 (`Migration.verify`), Pacenote's own originals leave the Mac. The module deletes a file
only when **every** rule below holds; one failed rule keeps the file, byte for byte, with a reason in the plan:

1. the project is in mode `M2` (M3 keeps everything as the read-only copy) and the flip mark is in the manifest;
2. a scan made now finds nothing new or changed and nothing is refused (the second scan of step 3);
3. the entry is `confirmed` in the migration manifest and the server's answer for its object (for a `.work` file: for
   every archive that carries it) has `verified_at` **and** `backup_verified_at` (answer 6), a `wrapped_key` and no
   `flagged_at`. No answer, an exception or a missing field keeps the file;
4. `origin = pacenote` in the manifest **and** in an inventory made now (a missing origin is `own`); the person's own
   files are never touched in any mode, wherever they sit (also under `live/sources/`, `live/google/`, `.work/`);
5. the folder is not cloud-synced (Google Drive for desktop, iCloud, a File Provider or shared folder): the host's
   `is_cloud_synced(path)` must answer exactly `False` for the project folder and for the file, each as given and by
   real path (a link into a cloud folder is synced); `True`, anything else
   or an exception counts as synced (fail closed);
6. the file is still the file that was uploaded (same size and mtime as the manifest), a regular file, not a link, and
   its real path is inside the project folder (a revision in flight keeps it);
7. the person confirmed: `plan()` gives the count and size of everything the confirmation covers (`confirm_count`,
   `confirm_size`: what goes now plus what waits for the backup copy) and a `plan_id` (4.6, one confirmation); a `.work`
   member also needs every archive entry that carries it confirmed and settled; `apply(plan_id)`
   deletes nothing when the plan computed now differs from it. The plan also covers the files that pass every rule except
   the backup copy (`waiting`; the backup runs at most a night later): the confirmation is stored with their size, mtime
   and objects, and a later `apply()` deletes from that stored set only, once `backup_verified_at` is there. A file
   made or changed after the confirmation is not in it and asks again.

Never deleted, whatever else is true: voice prints (`.voices.json`), a `.speakers.json` (the archive carries it with the
vectors split out; the vectors live only in that file until the voice-store move, spec 6 item 5 and 4.4, is proven, so
the host says so with `voice_store_has(rel)` and only then the original goes), archive entries, fetched copies, and any
directory (only files are unlinked).

`apply` is re-runnable: the backup copy of an object may lag by a night, so a later run deletes what became eligible.
A kill between the unlink and the manifest note leaves a missing file; the next run records it and deletes nothing
else. Nothing here ever deletes anything on the server or in Drive. `status(object_id)` is the host's adapter over the
server (T5a); the field names follow the SX3 spec, not yet the object contract, which had not landed when this was written.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .migrate import (CONFIRMED, SOURCE_ARCHIVE, Migration, _attr, _fingerprint, is_voice_print, server_blockers,
                      SPLIT_SUFFIX)

MODE_M2 = "M2"
EVENT_DELETED = "sx3.localdelete.deleted"
WAITING = "no_backup_copy"


@dataclass
class DeletePlan:
    mode: str
    delete: List[str] = field(default_factory=list)          # rels that would go now
    size: int = 0                                            # their total bytes
    kept: Dict[str, str] = field(default_factory=dict)       # rel -> why it stays
    waiting: List[str] = field(default_factory=list)         # pass every rule but the backup copy: go on a later run
    waiting_size: int = 0                                    # their total bytes
    blockers: List[str] = field(default_factory=list)        # project-wide reasons nothing goes
    plan_id: Optional[str] = None                            # what the person confirms; None when nothing goes

    @property
    def count(self) -> int:
        return len(self.delete)

    @property
    def confirm_count(self) -> int:
        """What one confirmation covers (4.6): the files that go now and those that go once their backup copy is there.
        The confirmation screen shows this count and `confirm_size`, never only `count` and `size`."""
        return len(self.delete) + len(self.waiting)

    @property
    def confirm_size(self) -> int:
        return self.size + self.waiting_size


@dataclass
class DeleteResult:
    status: str                                              # done | nothing | not_confirmed | plan_changed | blocked | busy
    deleted: List[str] = field(default_factory=list)
    waiting: List[str] = field(default_factory=list)
    kept: Dict[str, str] = field(default_factory=dict)
    blockers: List[str] = field(default_factory=list)


class LocalDelete:
    def __init__(self, migration: Migration, *, status: Callable[[str], Any], mode: str,
                 is_cloud_synced: Callable[[str], Any],
                 voice_store_has: Optional[Callable[[str], bool]] = None,
                 events: Optional[Callable[..., None]] = None):
        self.m = migration
        self.status = status
        self.mode = mode
        self.is_cloud_synced = is_cloud_synced
        self.voice_store_has = voice_store_has
        self._events = events

    # ---- rules ---------------------------------------------------------------------------------------------------

    def _synced(self, path) -> bool:
        """Synced unless the host answers exactly False for the path as given and for its real path (a project folder
        reached through a link into a cloud folder must not pass on its link name)."""
        try:
            for p in {str(path), os.path.realpath(path)}:
                if self.is_cloud_synced(p) is not False:
                    return True
            return False
        except Exception:
            return True

    def _voice_store_ok(self, rel: str) -> bool:
        if self.voice_store_has is None:
            return False
        try:
            return self.voice_store_has(rel) is True
        except Exception:
            return False

    def _origins(self) -> Optional[Dict[str, Any]]:
        try:
            return {_attr(e, "rel"): _attr(e, "origin") for e in self.m.inventory(self.m.root)}
        except Exception:
            return None

    def _objects(self, e: dict, ents: Dict[str, dict]) -> List[str]:
        oids = [e["object_id"]] if e.get("object_id") else []
        for a in e.get("archive") or ():
            ae = ents.get(a)
            if isinstance(ae, dict) and ae.get("object_id") and ae["object_id"] not in oids:
                oids.append(ae["object_id"])
        return oids

    def _unsafe(self, rel: str) -> bool:
        p = self.m.root / rel
        try:
            if os.path.islink(p) or not os.path.isfile(p):
                return True
            root = os.path.realpath(self.m.root)
            return os.path.commonpath([root, os.path.realpath(p)]) != root
        except (OSError, ValueError):
            return True

    def _evaluate(self) -> tuple:
        """(plan, details): everything is decided here, with a scan and the server's answers of this moment."""
        plan = DeletePlan(self.mode)
        if self.mode != MODE_M2:
            plan.blockers.append("mode_not_m2")                  # M3 keeps the copy; M1 never migrated
        if self.m.flip_mark() is None:
            plan.blockers.append("not_flipped")
        if self._synced(self.m.root):
            plan.blockers.append("cloud_synced_folder")
        if self.m.rescan():
            plan.blockers.append("second_scan_found_changes")
        plan.blockers += ["refused:" + r for r in self.m.refused()]
        origins = self._origins()
        if origins is None:
            plan.blockers.append("inventory_unreadable")
        ents = self.m.manifest.entries()
        details: Dict[str, dict] = {}
        for rel, e in sorted(ents.items()):
            if not isinstance(e, dict) or e.get("source") == SOURCE_ARCHIVE:
                continue
            if not os.path.lexists(self.m.root / rel):
                continue                                         # nothing on disk (a fetched copy is not an original)
            why = self._why_kept(rel, e, ents, origins or {})
            if why is not None and why != WAITING:
                plan.kept[rel] = why
                continue
            size, mtime = _fingerprint(self.m.root / rel)
            details[rel] = {"size": size, "mtime_ns": mtime, "oids": self._objects(e, ents),
                            "waiting": why == WAITING}
        if plan.blockers:
            for rel in details:
                plan.kept[rel] = "blocked"
            details = {}
        # the plan the person confirms covers the files that wait for the backup copy too (one confirmation, 4.6)
        plan.delete = sorted(r for r, d in details.items() if not d["waiting"])
        plan.waiting = sorted(r for r, d in details.items() if d["waiting"])
        plan.size = sum(details[r]["size"] for r in plan.delete)
        plan.waiting_size = sum(details[r]["size"] for r in plan.waiting)
        if details:
            plan.plan_id = hashlib.sha256(json.dumps(
                [[r, d["size"], d["mtime_ns"], d["oids"]] for r, d in sorted(details.items())],
                sort_keys=True).encode()).hexdigest()
        return plan, details

    def _why_kept(self, rel: str, e: dict, ents: Dict[str, dict], origins: Dict[str, Any]) -> Optional[str]:
        if is_voice_print(rel):
            return "voice_print"
        if rel.rsplit("/", 1)[-1].lower().endswith(SPLIT_SUFFIX) and not self._voice_store_ok(rel):
            return "voice_store_not_proven"
        if e.get("origin") != "pacenote" or origins.get(rel) != "pacenote":
            return "not_pacenote"
        if e.get("state") != CONFIRMED:
            return "not_confirmed"
        if e.get("needs_fetch") or e.get("flagged") or e.get("awaiting_object_id"):
            return "revision_in_flight"
        if self._unsafe(rel):
            return "unsafe_path"
        if _fingerprint(self.m.root / rel) != (e.get("size"), e.get("mtime_ns")):
            return "changed_since_upload"
        if self._synced(self.m.root / rel):
            return "cloud_synced"
        for a in e.get("archive") or ():                       # a .work member: every archive that carries it is settled
            ae = ents.get(a)
            if not isinstance(ae, dict) or ae.get("state") != CONFIRMED or ae.get("flagged") \
                    or ae.get("needs_fetch") or ae.get("awaiting_object_id"):
                return "archive_in_flight"
        oids = self._objects(e, ents)
        if not oids:
            return "no_object"
        reasons = []
        for oid in oids:
            reasons += [b.split(":", 1)[0] for b in server_blockers(self.status, oid, backup=True)]
        hard = [r for r in reasons if r != WAITING]
        if hard:
            return hard[0]
        return WAITING if reasons else None

    # ---- public --------------------------------------------------------------------------------------------------

    def plan(self) -> DeletePlan:
        """What would go now, for the confirmation screen (count and size first). Changes nothing on disk."""
        with self.m.exclusive() as got:
            if not got:
                return DeletePlan(self.mode, blockers=["busy"])
            return self._evaluate()[0]

    def apply(self, confirmed_plan_id: Optional[str] = None) -> DeleteResult:
        """Delete what the person confirmed. `confirmed_plan_id` is the `plan_id` they were shown; it is stored with the
        files it covered, so a later run (the backup copy lags a night) needs no second confirmation and deletes only
        files of that stored set whose size, mtime and objects are unchanged. Re-runnable."""
        with self.m.exclusive() as got:
            if not got:
                return DeleteResult("busy", blockers=["busy"])
            plan, details = self._evaluate()
            if plan.blockers:
                return DeleteResult("blocked", kept=plan.kept, blockers=plan.blockers)
            self._note_missing()
            if confirmed_plan_id:
                if confirmed_plan_id != plan.plan_id:
                    return DeleteResult("plan_changed", kept=plan.kept, waiting=plan.waiting)
                self._store_confirmation(plan.plan_id, details)
            stored = self._stored_confirmation()
            if stored is None:
                return DeleteResult("not_confirmed" if details else "nothing", kept=plan.kept, waiting=plan.waiting)
            res = DeleteResult("done", kept=dict(plan.kept))
            for rel in plan.delete + plan.waiting:
                d = details[rel]
                if stored.get(rel) != [d["size"], d["mtime_ns"], d["oids"]]:
                    res.kept[rel] = "not_confirmed"                 # new or changed since the person confirmed
                elif d["waiting"]:
                    res.waiting.append(rel)
            for rel in plan.delete:
                d = details[rel]
                if rel in res.kept:
                    continue
                if self._unsafe(rel) or _fingerprint(self.m.root / rel) != (d["size"], d["mtime_ns"]):
                    res.kept[rel] = "changed_since_plan"          # touched after the plan: the person's choice stands
                    continue
                try:
                    os.unlink(self.m.root / rel)
                except OSError:
                    res.kept[rel] = "unlink_failed"
                    continue
                self.m.manifest.update(rel, local_deleted_at=time.time())
                res.deleted.append(rel)
            if res.deleted:
                self._event(EVENT_DELETED, count=len(res.deleted))
            else:
                res.status = "nothing"
            return res

    def _store_confirmation(self, plan_id: str, details: Dict[str, dict]) -> None:
        files = {r: [d["size"], d["mtime_ns"], d["oids"]] for r, d in details.items()}
        with self.m.manifest.txn() as doc:
            old = doc.get("delete_confirmed")
            before = old["files"] if isinstance(old, dict) and isinstance(old.get("files"), dict) else {}
            merged = dict(before)
            merged.update(files)
            doc["delete_confirmed"] = {"plan_id": plan_id, "at": time.time(), "files": merged}
            self.m.manifest.save(doc)

    def _stored_confirmation(self) -> Optional[Dict[str, list]]:
        with self.m.manifest.txn() as doc:
            c = doc.get("delete_confirmed")
            return dict(c["files"]) if isinstance(c, dict) and isinstance(c.get("files"), dict) else None

    def _note_missing(self) -> None:
        """A kill between the unlink and the note: record the deletion that already happened. Only a file of the stored
        confirmation can have been unlinked here; a file the person removed themselves gets no `local_deleted_at`."""
        stored = self._stored_confirmation() or {}
        for rel, e in self.m.manifest.entries().items():
            if rel in stored and isinstance(e, dict) and e.get("state") == CONFIRMED \
                    and e.get("source") != SOURCE_ARCHIVE \
                    and not e.get("local_deleted_at") and e.get("size") is not None \
                    and not os.path.lexists(self.m.root / rel) and not e.get("fetched_path"):
                self.m.manifest.update(rel, local_deleted_at=time.time())

    def _event(self, name: str, **fields: Any) -> None:
        if self._events is None:
            return
        try:
            self._events(name, project_id=self.m.project_id, **fields)
        except Exception:
            pass
