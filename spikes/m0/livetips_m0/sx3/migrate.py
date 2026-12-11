"""SX3 one-time migration upload loop per project (PB-122 engine-T8, spec 8.2 steps 1-2, spec 6 items 1, 2 and 5).

A project moving from M1 to M2 or M3 uploads its folder once. This module is the loop around the per-file pieces:

1. **Inventory and merge.** `inventory(root)` lists what goes to the server (engine-T4 `build_inventory(...).upload`:
   objects with `rel`, `size`, `kind`, `origin`, `sidecar_class`, `needs_split`; dicts with those keys work too). Each
   file gets an entry in the migration manifest, `pending` until the server confirms it. A confirmed file whose size or
   mtime changed goes back to `pending`.
2. **Drive fallback (spec 8.2 item 2).** A recording listed in a call's `video/<stem>.recording.json` (`parts[].file`
   with `driveID`) or a transcript with a Drive copy in its `<stem>.drive.json` (`fileID`) that is gone locally is
   emitted as the event `sx3.migrate.needs_fetch` for the host (app-T14) and stays `pending` with `needs_fetch`. It is
   never skipped and never an error. The host downloads it into the workspace and hands the path back with
   `Migration.fetched(rel, path)`; the next run uploads that file and the server confirms it. Nothing in Drive is
   deleted here and no Drive token is ever seen.
3. **Upload in order.** Text before recordings; inside each, files of upcoming calls first. `order_projects` puts the
   projects with upcoming calls first (soonest first). Before every file the pause hook is asked: a call is active, the
   Mac runs on battery under 20%, or the network is metered; an unreadable condition pauses too (fail closed). The
   same check is handed to the uploader as `item.should_pause` for checks between parts.
4. **Files added while it runs.** When the queue is empty the folder is scanned again; new or changed files join the
   manifest and are uploaded, until a scan finds nothing new (at most `max_passes` scans).
5. **Resume.** Every change of the manifest is one atomic write under a lock, so a kill at any point leaves the old or
   the new manifest. A restart runs the same steps; a file whose upload was confirmed by the server but not yet
   recorded here is uploaded again, and the server's dedup by `hmac_plain` (spec 6 item 6) stops a second object.

Privacy rule (spec 6 items 1 and 5): a `.work` file (kind `work_archive`, or `needs_split` such as `.speakers.json`)
never reaches the uploader as a raw file. It is uploaded only inside the per-call archive returned by
`build_archives(root, call_folder)` (engine-T2: one `.work` archive per call with the speakers split applied). Without a
builder those files stay `pending` with the reason `no_builder`. A `mac_only` file (voice prints) is never listed.

Why a manifest of its own and not the T7 workspace manifest: the workspace manifest owns the temporary M2/M3 workspace
and may wipe what it lists, while these are the person's original project files, which this loop must never delete. The
migration manifest uses the same state names (`pending`, `confirmed`), the same atomic write and the same file lock,
and it is the `ManifestPort` (`get`, `update`) of engine-T6, so `Transfer` records its progress in it directly. Its
path must be outside the project folder (it would be uploaded as a project file otherwise).

Wiring (by the host): `inventory=lambda root: build_inventory(root, exclusions).upload` (T4),
`build_archives=<adapter over archive.build_folder_archives>` (T2, objects with `rel`, `kind`, `data`, `stripped` and
`members`, the project paths packed in it), `uploader=<adapter over Transfer>` (T6, it gets an `UploadItem` and
returns an object with `state`, `reason`, `object_id`; an archive comes as bytes in `data`). The uploader keeps T6's
host rule: when `item.awaiting_object_id` is set it calls `check_verification(item.key)`, not `upload`, so a resumed
run never starts a new revision of a recording that is waiting for its read-back. A reason in `STOP_REASONS` (quota,
offline, sign-in and the like) stops the run with status `stopped`: every other file would get the same answer.
The adapters are not part of this module yet: they are written when T2, T4 and T6 are merged into this branch.
The local evidence store (spec 6 item 3) is graph-T10's step, not this loop's. Verify, flip and local delete are
engine-T9.
"""
from __future__ import annotations

import contextlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .. import filelock
from .workspace import CONFIRMED, PENDING, ManifestError, _atomic_write

MANIFEST_VERSION = 1
LOCK_TIMEOUT = 30.0
BATTERY_MIN_PERCENT = 20
MAX_PASSES = 5
WORK_DIR = ".work"
RECORDING_KINDS = frozenset(("recording",))
WORK_KIND = "work_archive"
MAC_ONLY = "mac_only"
SOURCE_FILE, SOURCE_WORK, SOURCE_ARCHIVE = "file", "work", "archive"
EVENT_NEEDS_FETCH = "sx3.migrate.needs_fetch"
EVENT_PAUSED = "sx3.migrate.paused"


# ---------------------------------------------------------------------------------------------------------- manifest

class MigrationManifest:
    """The per-project migration manifest: `{"version": 1, "entries": {rel: entry}}` at `path`.

    It implements engine-T6's `ManifestPort` (`get`, `update`). Every change is one transaction under
    `<path>.lock` and one atomic write, so a kill leaves the old or the new file. An unreadable manifest raises
    `ManifestError` and is never reset."""

    def __init__(self, path, project_root=None):
        self.path = Path(path)
        if project_root is not None:
            root = os.path.realpath(project_root)
            here = os.path.realpath(self.path)
            if os.path.commonpath([root, here]) == root:
                raise ValueError("the migration manifest must live outside the project folder")

    def _load(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"version": MANIFEST_VERSION, "entries": {}}
        except OSError as e:
            raise ManifestError("migration manifest cannot be read: {}".format(e.__class__.__name__)) from e
        try:
            doc = json.loads(raw)
        except ValueError as e:
            raise ManifestError("migration manifest is not valid JSON") from e
        if not isinstance(doc, dict) or not isinstance(doc.get("entries"), dict) or not isinstance(doc.get("version"), int):
            raise ManifestError("migration manifest has an unexpected shape")
        if doc["version"] > MANIFEST_VERSION:
            raise ManifestError("migration manifest was written by a newer app")
        return doc

    def _save(self, doc: dict) -> None:
        for t in self.path.parent.glob(self.path.name + ".tmp-*"):      # fragments of a killed write
            with contextlib.suppress(OSError):
                os.unlink(t)
        _atomic_write(self.path, json.dumps(doc, sort_keys=True, indent=1).encode("utf-8"))

    @contextlib.contextmanager
    def txn(self):
        """Lock and load; the body changes `doc["entries"]` and calls `save(doc)` when it changed something."""
        with filelock.locked(str(self.path) + ".lock", timeout=LOCK_TIMEOUT) as f:
            if f is None:
                raise ManifestError("migration manifest is busy")
            yield self._load()

    def save(self, doc: dict) -> None:
        self._save(doc)

    def entries(self) -> Dict[str, dict]:
        with self.txn() as doc:
            return json.loads(json.dumps(doc["entries"]))

    # ManifestPort (engine-T6)
    def get(self, key: str) -> Optional[Dict[str, Any]]:
        with self.txn() as doc:
            e = doc["entries"].get(key)
            return json.loads(json.dumps(e)) if isinstance(e, dict) else None

    def update(self, key: str, **fields: Any) -> None:
        with self.txn() as doc:
            e = doc["entries"].get(key)
            e = dict(e) if isinstance(e, dict) else {}
            e.update(fields)
            doc["entries"][key] = e
            self._save(doc)


# ------------------------------------------------------------------------------------------------------- helpers

@dataclass(frozen=True)
class UploadItem:
    """One object for the uploader. Exactly one of `source` (a file on disk) and `data` (built bytes) is set."""
    key: str                                   # the migration manifest key (ManifestPort key)
    rel: str                                   # path inside the project folder (an archive: its archive path)
    kind: str
    origin: str
    source: Optional[Path] = None
    data: Optional[bytes] = None
    stripped: bool = False
    replaces: Optional[str] = None             # object_id of the confirmed revision this one replaces
    awaiting_object_id: Optional[str] = None   # set: engine-T6 host rule, call `check_verification`, not `upload`
    should_pause: Callable[[], Optional[str]] = lambda: None


# Uploader reasons that hold for every file of the account, not for one file: the run stops at once (engine-T6 codes).
STOP_REASONS = frozenset(("quota", "unauthorized", "forbidden", "upgrade_required", "uploads_paused", "rate_limited",
                          "offline", "not_enabled"))


@dataclass
class RunResult:
    status: str                                # done | paused | stopped | incomplete | busy
    reason: Optional[str] = None               # paused: call, battery, metered, conditions_unknown; stopped: STOP_REASONS
    confirmed: List[str] = field(default_factory=list)
    pending: List[str] = field(default_factory=list)
    needs_fetch: List[str] = field(default_factory=list)
    flagged: List[str] = field(default_factory=list)
    refused: List[str] = field(default_factory=list)   # inventory paths that could not be used; never `done` with any
    passes: int = 0


def _attr(e: Any, name: str, default: Any = None) -> Any:
    if isinstance(e, Mapping):
        return e.get(name, default)
    return getattr(e, name, default)


def _fingerprint(path: Path):
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    return st.st_size, st.st_mtime_ns


def _safe_rel(rel: Any) -> Optional[str]:
    """A relative POSIX path inside the project. `:` and `\\` are legal in macOS file names and stay allowed."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\x00" in rel:
        return None
    if any(p in ("", ".", "..") for p in rel.split("/")):
        return None
    return rel


def call_folder_of(rel: str) -> Optional[str]:
    """`live/<date>-<title>/...` -> `live/<date>-<title>`; a file directly in `live/` or elsewhere has none."""
    parts = rel.split("/")
    if len(parts) >= 3 and parts[0] == "live" and parts[1] != WORK_DIR:
        return "/".join(parts[:2])
    return None


def work_unit(rel: str) -> Optional[str]:
    """The folder that holds a `.work` file's `.work/` (engine-T2's call folder): `live/<call>/.work/x` ->
    `live/<call>`, the legacy flat `live/.work/x` -> `live`. None when there is no `.work/` above it or it is at the
    project root."""
    parts = rel.split("/")
    if WORK_DIR not in parts[:-1]:
        return None
    i = parts.index(WORK_DIR)
    return "/".join(parts[:i]) or None


def pause_reason(conditions: Optional[Callable[[], Mapping[str, Any]]]) -> Optional[str]:
    """Why the upload must wait now, or None. Fails closed: a condition that cannot be read pauses."""
    if conditions is None:
        return None
    try:
        c = conditions() or {}
        if c.get("call_active"):
            return "call"
        if c.get("metered"):
            return "metered"
        pct = c.get("battery_percent")
        if pct is not None and float(pct) < BATTERY_MIN_PERCENT and c.get("on_battery") is not False:
            return "battery"
    except Exception:
        return "conditions_unknown"
    return None


def order_projects(project_ids: Sequence[str], next_call_at: Mapping[str, Optional[float]],
                   now: Optional[float] = None) -> List[str]:
    """Projects with an upcoming call first (the soonest first), then the rest in the given order."""
    now = time.time() if now is None else now
    soon = [(next_call_at[p], i, p) for i, p in enumerate(project_ids)
            if isinstance(next_call_at.get(p), (int, float)) and next_call_at[p] >= now]
    soon_ids = {p for _, _, p in soon}
    return [p for _, _, p in sorted(soon)] + [p for p in project_ids if p not in soon_ids]


def _bare_name(name: Any) -> Optional[str]:
    if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\\" in name \
            or ":" in name or "\x00" in name:
        return None
    return name


def _read_json(path: Path) -> Optional[dict]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def drive_listed(root: Path, rels: Iterable[str]) -> List[tuple]:
    """(rel, drive_file_id, kind) for every Drive copy named by a call's metadata among `rels`. A malformed or
    unreadable file is ignored, never raised; a name with a path separator is refused."""
    out = []
    for rel in sorted(set(rels)):
        p = PurePosixPath(rel)
        if rel.endswith(".recording.json") and p.parent.name == "video":
            doc = _read_json(root / rel)
            parts = doc.get("parts") if doc else None
            for part in parts if isinstance(parts, list) else []:
                if not isinstance(part, dict):
                    continue
                name, did = _bare_name(part.get("file")), part.get("driveID")
                if name and isinstance(did, str) and did:
                    out.append((str(p.parent / name), did, "recording"))
        elif rel.endswith(".drive.json"):
            doc = _read_json(root / rel)
            did = doc.get("fileID") if doc else None
            stem = p.name[:-len(".drive.json")]
            if not (isinstance(did, str) and did and _bare_name(stem)):
                continue
            folder = p.parent.parent if p.parent.name == WORK_DIR else p.parent
            out.append((str(folder / (stem + ".md")), did, "transcript"))
    return out


# --------------------------------------------------------------------------------------------------------- the loop

class Migration:
    def __init__(self, project_id: str, root, manifest: MigrationManifest, *,
                 inventory: Callable[[Path], Iterable[Any]],
                 uploader: Callable[[UploadItem], Any],
                 build_archives: Optional[Callable[[Path, str], Iterable[Any]]] = None,
                 conditions: Optional[Callable[[], Mapping[str, Any]]] = None,
                 upcoming_calls: Iterable[str] = (),
                 events: Optional[Callable[..., None]] = None,
                 max_passes: int = MAX_PASSES):
        self.project_id = project_id
        self.root = Path(root)
        self.manifest = manifest
        self.inventory = inventory
        self.uploader = uploader
        self.build_archives = build_archives
        self.conditions = conditions
        self.upcoming = set(upcoming_calls)
        self._events = events
        self.max_passes = max(1, int(max_passes))
        self._announced: set = set()                    # needs_fetch is told once per run
        self._refused: set = set()
        self._stop: Optional[str] = None

    def _event(self, name: str, **fields: Any) -> None:
        if self._events is None:
            return
        try:
            self._events(name, project_id=self.project_id, **fields)
        except Exception:                               # a broken host sink never stops the migration
            pass

    def _should_pause(self) -> Optional[str]:
        return pause_reason(self.conditions)

    # ---- run ---------------------------------------------------------------------------------------------------

    def run(self) -> RunResult:
        with filelock.locked(str(self.manifest.path) + ".run", timeout=0) as f:
            if f is None:
                return RunResult("busy")
            passes = 0
            for n in range(self.max_passes):
                passes += 1
                new = self._scan()
                if n > 0 and not new:
                    break
                why = self._drain()
                if self._stop is not None:
                    return self._result("stopped", self._stop, passes)
                if why is not None:
                    self._event(EVENT_PAUSED, reason=why)
                    return self._result("paused", why, passes)
            return self._result(None, None, passes)

    def _result(self, status: Optional[str], reason: Optional[str], passes: int) -> RunResult:
        r = RunResult(status or "incomplete", reason, passes=passes, refused=sorted(self._refused))
        for key, e in sorted(self.manifest.entries().items()):
            if e.get("source") == SOURCE_ARCHIVE:
                continue                                # the members carry the state of their archive
            if e.get("state") == CONFIRMED:
                r.confirmed.append(key)
            else:
                r.pending.append(key)
                if e.get("needs_fetch"):
                    r.needs_fetch.append(key)
                if e.get("flagged"):
                    r.flagged.append(key)
        if status is None and not r.pending and not r.refused:
            r.status = "done"
        return r

    # ---- inventory, merge and the Drive fallback --------------------------------------------------------------

    def _scan(self) -> int:
        """Merge the inventory into the manifest and mark missing Drive-listed files. Returns how many entries are
        new or changed (a scan that returns 0 found nothing new)."""
        listed = []
        for e in self.inventory(self.root):
            if _attr(e, "sidecar_class") == MAC_ONLY:
                continue                                # voice prints never leave the Mac
            if _safe_rel(_attr(e, "rel")) is None:
                self._refused.add(repr(_attr(e, "rel")))   # reported, and the run is never `done` with it
                continue
            listed.append(e)
        rels = [_attr(e, "rel") for e in listed]
        fetch = drive_listed(self.root, rels)
        changed = 0
        notices = []
        with self.manifest.txn() as doc:
            ents = doc["entries"]
            for e in listed:
                rel = _attr(e, "rel")
                kind = _attr(e, "kind") or "project_file"
                work = kind == WORK_KIND or bool(_attr(e, "needs_split"))
                size, mtime = _fingerprint(self.root / rel)
                if size is None:
                    continue                            # gone since the inventory: the next scan sees it
                cur = ents.get(rel)
                if not isinstance(cur, dict):
                    unit = work_unit(rel) if work else None
                    ents[rel] = {"state": PENDING, "kind": kind, "origin": _attr(e, "origin") or "pacenote",
                                 "source": SOURCE_WORK if work else SOURCE_FILE, "unit": unit,
                                 "call": call_folder_of(rel), "size": size, "mtime_ns": mtime,
                                 "last_reason": "no_call_folder" if work and unit is None else None}
                    changed += 1
                    continue
                if cur.get("needs_fetch"):
                    cur.update(needs_fetch=False, fetched_path=None)   # the local file is back
                    changed += 1
                if cur.get("size") != size or cur.get("mtime_ns") != mtime:
                    if cur.get("state") == CONFIRMED:
                        cur["replaces"] = cur.get("object_id")
                    cur.update(state=PENDING, size=size, mtime_ns=mtime, flagged=False, confirm_failures=0)
                    changed += 1
            for rel, did, kind in fetch:
                if os.path.lexists(self.root / rel):
                    continue
                cur = ents.get(rel)
                if isinstance(cur, dict) and cur.get("state") == CONFIRMED:
                    continue                            # already on the server: nothing to fetch
                fetched = cur.get("fetched_path") if isinstance(cur, dict) else None
                if fetched and os.path.isfile(fetched):
                    continue                            # handed back by the host, waiting for its upload
                if not isinstance(cur, dict):
                    cur = ents[rel] = {"state": PENDING, "kind": kind, "origin": "pacenote", "source": SOURCE_FILE,
                                       "unit": None, "call": call_folder_of(rel), "size": None, "mtime_ns": None}
                    changed += 1
                if not cur.get("needs_fetch") or cur.get("drive_file_id") != did:
                    changed += 1
                cur.update(state=PENDING, needs_fetch=True, drive_file_id=did, fetched_path=None)
                notices.append((rel, did, kind))
            if changed:
                self.manifest.save(doc)
        for rel, did, kind in notices:                  # after the write: the host acts on a durable entry
            if (rel, did) not in self._announced:
                self._announced.add((rel, did))
                self._event(EVENT_NEEDS_FETCH, rel=rel, drive_file_id=did, kind=kind)
        return changed

    # ---- the host hands a fetched file back ---------------------------------------------------------------------

    def fetched(self, rel: str, path) -> bool:
        """app-T14 downloaded `rel` from Drive into the workspace at `path`. The next run uploads it. False when
        `rel` is not waiting for a fetch or `path` is not a regular file."""
        p = Path(path)
        if os.path.islink(p) or not p.is_file():
            return False
        with self.manifest.txn() as doc:
            e = doc["entries"].get(rel)
            if not isinstance(e, dict) or not e.get("needs_fetch") or e.get("state") == CONFIRMED:
                return False
            size, mtime = _fingerprint(p)
            e.update(needs_fetch=False, fetched_path=str(p), size=size, mtime_ns=mtime)
            self.manifest.save(doc)
        return True

    # ---- upload -----------------------------------------------------------------------------------------------

    def _queue(self) -> List[tuple]:
        """(sort key, unit kind, key) for everything that can be uploaded now."""
        q = []
        units = set()
        for key, e in self.manifest.entries().items():
            if e.get("state") == CONFIRMED or e.get("flagged") or e.get("needs_fetch"):
                continue
            src = e.get("source")
            if src == SOURCE_WORK:
                if e.get("unit"):
                    units.add(e["unit"])
                continue                                # a .work file without a call folder is never sent raw
            if src != SOURCE_FILE:
                continue
            if not self._source(key, e).is_file():
                continue                                # stays pending; a Drive id would have set needs_fetch
            rec = e.get("kind") in RECORDING_KINDS
            q.append(((rec, e.get("call") not in self.upcoming, key.encode("utf-8")), "file", key))
        for u in units:
            q.append(((False, u not in self.upcoming, (u + "/").encode("utf-8")), "work", u))
        return sorted(q)

    def _drain(self) -> Optional[str]:
        for _, unit, key in self._queue():
            why = self._should_pause()
            if why is not None:
                return why
            if unit == "file":
                self._upload_file(key)
            else:
                self._upload_work(key)
            if self._stop is not None:
                return None
        return None

    def _record(self, key: str, out: Any, **extra: Any) -> bool:
        state = _attr(out, "state")
        if state != CONFIRMED and _attr(out, "reason") in STOP_REASONS:
            self._stop = _attr(out, "reason")           # the same answer would come for every other file
        if state == CONFIRMED:
            self.manifest.update(key, state=CONFIRMED, object_id=_attr(out, "object_id"), flagged=False,
                                 last_reason=None, **extra)
            return True
        fields: Dict[str, Any] = dict(state=PENDING, last_reason=_attr(out, "reason"), **extra)
        if state == "flagged":
            fields["flagged"] = True
        self.manifest.update(key, **fields)
        return False

    def _source(self, key: str, e: dict) -> Path:
        """The local file when it is there, else the copy the host fetched from Drive."""
        local = self.root / key
        if e.get("fetched_path") and not os.path.lexists(local):
            return Path(e["fetched_path"])
        return local

    def _upload_file(self, key: str) -> None:
        e = self.manifest.get(key) or {}
        source = self._source(key, e)
        before = _fingerprint(source)
        item = UploadItem(key=key, rel=key, kind=e.get("kind") or "project_file", origin=e.get("origin") or "pacenote",
                          source=source, replaces=e.get("replaces"),
                          awaiting_object_id=e.get("awaiting_object_id"), should_pause=self._should_pause)
        out = self.uploader(item)
        if _attr(out, "state") == CONFIRMED and before != _fingerprint(source):
            # changed during the upload: the server holds the old bytes, so the file stays pending and goes again
            self.manifest.update(key, state=PENDING, replaces=_attr(out, "object_id"),
                                 last_reason="changed_during_upload")
            return
        self._record(key, out)

    def _upload_work(self, unit: str) -> None:
        """One call folder's `.work` files go only inside the archive(s) of `build_archives`."""
        members = {k: e for k, e in self.manifest.entries().items()
                   if e.get("source") == SOURCE_WORK and e.get("unit") == unit}
        pending = [k for k, e in members.items() if e.get("state") != CONFIRMED]
        if self.build_archives is None:
            for k in pending:
                self.manifest.update(k, last_reason="no_builder")
            return
        seen = {k: (members[k].get("size"), members[k].get("mtime_ns")) for k in members}
        objs = list(self.build_archives(self.root, unit) or ())
        covered: Dict[str, List[str]] = {}
        all_ok = True
        for o in objs:
            rel = _safe_rel(_attr(o, "rel"))
            data = _attr(o, "data")
            if rel is None or not isinstance(data, (bytes, bytearray)):
                all_ok = False
                continue
            cur = self.manifest.get(rel) or {}
            self.manifest.update(rel, source=SOURCE_ARCHIVE, unit=unit, kind=_attr(o, "kind") or WORK_KIND,
                                 origin="pacenote", state=PENDING)   # new bytes in flight: never left `confirmed`
            item = UploadItem(key=rel, rel=rel, kind=_attr(o, "kind") or WORK_KIND, origin="pacenote",
                              data=bytes(data), stripped=bool(_attr(o, "stripped")),
                              replaces=cur.get("object_id"), awaiting_object_id=cur.get("awaiting_object_id"),
                              should_pause=self._should_pause)
            ok = self._record(rel, self.uploader(item))
            all_ok = all_ok and ok
            for m in _attr(o, "members") or ():
                covered.setdefault(m, []).append(rel)
            if self._stop is not None:
                break
        for k in pending:
            if not all_ok or k not in covered:
                self.manifest.update(k, last_reason="not_packed" if all_ok else "archive_pending")
                continue
            if seen[k] != _fingerprint(self.root / k):
                continue                                # changed since the scan: the next scan sends it again
            self.manifest.update(k, state=CONFIRMED, archive=sorted(covered[k]), last_reason=None)
