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

Privacy rule (spec 6 items 1 and 5): a `.work` file never reaches the uploader as a raw file. This follows the path,
not only the classifier: any file with a `.work` folder in its path, any `.speakers.json` and anything of kind
`work_archive` or `needs_split` is a `.work` file, even when engine-T4 calls it `project_file` (a renamed call folder,
a folder that is not a call, an unknown suffix). It is uploaded only inside what `build_archives(root, call_folder)`
returns for the folder that holds its `.work/` (engine-T2: one `.work` archive per call with the speakers split
applied; researched pages come back as their own built objects). A file the builder does not pack stays `pending` with
`not_packed`; one with no such folder stays `pending` with `no_call_folder`; without a builder they stay `pending` with
`no_builder`. A voice print (`sidecar_class` `mac_only`, or any `.voices.json` by name) is never listed. The check is
repeated before every raw upload, so an entry an older run recorded as a raw file is never sent either.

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
The local evidence store (spec 6 item 3) is graph-T10's step, not this loop's.

Verify and the flip signal (engine-T9, spec 8.2 steps 3 and 4): `Migration.verify(status, graph_counts_match)`. The
host's `status(object_id)` is the server's answer for one object (a mapping with `verified_at`, `wrapped_key`,
`flagged_at`; `backup_verified_at` is read only by `sx3.localdelete`). The project may flip to M2 or M3 only when a
fresh scan finds nothing new or changed, nothing is pending, flagged, refused or waiting for a fetch, every object
(each archive behind a `.work` member included) has `verified_at` and a `wrapped_key`, and the graph ingest counts
match. An unknown answer, an exception or a missing `graph_counts_match` blocks (fail closed). The flip does not wait
for the backup copy. On success the mark is written into the migration manifest and `sx3.migrate.flip_ready` is
emitted; the host flips the mode, this module never does. Local delete is `sx3.localdelete`.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .. import call_layout as CL
from .. import filelock
from . import classify as C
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
EVENT_BAD_METADATA = "sx3.migrate.bad_metadata"
EVENT_FLIP_READY = "sx3.migrate.flip_ready"
VOICE_SUFFIX = ".voices.json"
SPLIT_SUFFIX = ".speakers.json"
FROM_SERVER = " (from server)"               # the tag of the copy a switch to M1 lands next to a differing file (switch.py)
_SERVER_TWIN = re.compile(r" \(from server(?: \d+)?\)(?:\.[^.]*)?$")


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
# PB-122-int-F: a call file whose call has no server row yet (the call sync never ran for it). Per file, never a stop.
CALL_NOT_SYNCED = "call_not_synced"


@dataclass
class RunResult:
    status: str                                # done | paused | stopped | incomplete | busy
    reason: Optional[str] = None               # paused: call, battery, metered, conditions_unknown; stopped: STOP_REASONS
    confirmed: List[str] = field(default_factory=list)
    pending: List[str] = field(default_factory=list)
    needs_fetch: List[str] = field(default_factory=list)
    flagged: List[str] = field(default_factory=list)
    refused: List[str] = field(default_factory=list)   # unusable inventory paths and unreadable Pacenote metadata
                                                        # ("<rel> (unreadable metadata)"); never `done` with any
    call_not_synced: List[str] = field(default_factory=list)   # pending call files whose call has no server row
    kept_here: List[str] = field(default_factory=list)  # PB-438: .work files with a name Pacenote does not know
    kept_calls: List[str] = field(default_factory=list)  # PB-438: files of calls the person keeps here (Don't sync)
    passes: int = 0


# PB-438: why a move stopped, for the words of the window (never a bare code). Folder reasons stop the run at once.
FOLDER_MISSING, FOLDER_UNREADABLE = "folder_missing", "folder_unreadable"
CALLS_NOT_SYNCED, FILES_NOT_FETCHED, FILES_NOT_UPLOADED = "calls_not_synced", "files_not_fetched", "files_not_uploaded"
_REC_STEM = re.compile(r"^(\d{4}-\d{2}-\d{2})-\d{4}-([^./]+)\.")


def folder_problem(root: Path, pending: bool = False) -> Optional[str]:
    """None when the project folder can be read now; `folder_missing` (not there: an unmounted disk) or
    `folder_unreadable` (cannot be listed, or lists as empty while files of it wait: a cloud folder that is offline).
    Fails closed: the gone-file rule below only runs when this is None."""
    try:
        if not os.path.isdir(root):
            return FOLDER_MISSING
        with os.scandir(root) as it:
            empty = next(iter(it), None) is None
    except OSError:
        return FOLDER_UNREADABLE
    return FOLDER_UNREADABLE if empty and pending else None


def call_name(rel: str) -> Optional[str]:
    """The call a file belongs to, as the window names it: its call folder (`2026-11-05-weekly-sync`); a recording in
    `video/` by its stem's date and title. None for a file of no call."""
    folder = call_folder_of(rel)
    if folder is not None:
        return folder.split("/", 1)[1]
    m = _REC_STEM.match(rel.rsplit("/", 1)[-1]) if rel.startswith("video/") else None
    return CL.folder_name(m.group(1), m.group(2)) if m else None


def report(r: "RunResult") -> Dict[str, Any]:
    """PB-438: the stop of a run in counts, for the words of the window. `reason` is the first of: the folder,
    calls not on the server yet, files from Drive that did not arrive, files that did not upload; None when done.
    `calls` are call names (shown to the person, never written to a log), `call_files` their pending files, `fetch`
    the files waiting for Drive, `upload` every other pending or refused file, `kept_here` the unknown .work files."""
    calls = set(r.call_not_synced)
    fetch = set(r.needs_fetch) - calls
    upload = [k for k in r.pending if k not in calls and k not in fetch] + list(r.refused)
    names = sorted({n for n in (call_name(k) for k in calls) if n})
    kept_calls = sorted({n for n in (call_name(k) for k in r.kept_calls) if n})
    if r.status in ("stopped", "paused", "busy") and r.reason in (FOLDER_MISSING, FOLDER_UNREADABLE):
        why: Optional[str] = r.reason
    elif r.status == "done":
        why = None
    elif calls:
        why = CALLS_NOT_SYNCED
    elif fetch:
        why = FILES_NOT_FETCHED
    elif upload:
        why = FILES_NOT_UPLOADED
    else:
        why = r.reason or r.status
    return {"reason": why, "calls": names, "call_files": len(calls), "fetch": len(fetch), "upload": len(upload),
            "kept_here": len(r.kept_here), "kept_calls": kept_calls}


@dataclass
class VerifyResult:
    ready: bool                                # step 3 is true for every object: the project may flip
    blockers: List[str] = field(default_factory=list)
    objects: int = 0                           # distinct server objects that were checked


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


def _gone(path: Path) -> bool:
    """True only when the file is surely not there (no such file or folder). Any other error (no permission, an
    offline cloud folder) is a doubt, and a doubt keeps the entry."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def _never_on_server(e: Any) -> bool:
    """A pending entry of a local file that no run ever sent: no object, no revision it replaces, no read-back in
    flight, no Drive copy owed, no fetched copy waiting, not removed by a local delete."""
    if not isinstance(e, dict) or e.get("state") == CONFIRMED or e.get("source") not in (SOURCE_FILE, SOURCE_WORK):
        return False
    if any(e.get(k) for k in ("object_id", "replaces", "archive", "awaiting_object_id", "needs_fetch",
                              "local_deleted_at")):
        return False
    fetched = e.get("fetched_path")
    return not (fetched and os.path.isfile(fetched))


def _safe_rel(rel: Any) -> Optional[str]:
    """A relative POSIX path inside the project. `:` and `\\` are legal in macOS file names and stay allowed."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\x00" in rel:
        return None
    if any(p in ("", ".", "..") for p in rel.split("/")):
        return None
    return rel


def is_voice_print(rel: str) -> bool:
    """A voice print by name (`.voices.json`, `.app.voices.json`), wherever it is: it never leaves the Mac."""
    return rel.rsplit("/", 1)[-1].lower().endswith(VOICE_SUFFIX)


def is_work_path(rel: str) -> bool:
    """A file that goes only inside a built `.work` object, never raw: a `.work` folder in its path or a speakers file."""
    parts = rel.split("/")
    return any(p.lower() == WORK_DIR for p in parts[:-1]) or parts[-1].lower().endswith(SPLIT_SUFFIX)


def is_work_lock(rel: str) -> bool:
    """PB-122-int-F: a writer's lock file in a call's `.work/` (`<name>.lock`): a service file with no data, never sent
    and never pending. So is the lock of a call's recording record, `video/<call>.recording.json.lock`
    (call_layout.update_recording_meta, the app's RecordingMeta.update; the Mac's WorkspaceService.callFiles leaves it
    out too; QA on Dev: it was uploaded and stayed on the server after Delete everywhere). A `.lock` file elsewhere (a
    person's `yarn.lock`) is the person's own file and goes as one."""
    parts = rel.split("/")
    name = parts[-1].lower()
    if not name.endswith(".lock"):
        return False
    return work_unit(rel) is not None or (len(parts) >= 2 and parts[-2].lower() == "video"
                                         and name.endswith(".recording.json.lock"))


def is_server_twin(rel: str) -> bool:
    """The server's copy of a differing `.work/` file, landed beside the original by a switch to M1 ("<name> (from
    server).json", then "(from server 2)"). No archive takes it (its name is not of the call layout), so listed it stayed
    pending and the project could never move to the server again (QA live, 0.36.1). It stays on this computer, never sent
    and never pending; the original goes as before. Outside `.work/` such a copy is an ordinary file and goes as one."""
    return work_unit(rel) is not None and _SERVER_TWIN.search(rel.rsplit("/", 1)[-1]) is not None


def is_unknown_work(rel: str) -> bool:
    """PB-438: a file in a call's `.work/` whose name is not of the call layout, so engine-T2 never packs it (a note the
    person put there, a file of another tool). Listed it stayed pending as `not_packed` and the move never ended. It
    stays on this computer, never sent, never pending, and is counted (`RunResult.kept_here`). By name only: a direct
    child of `.work/` is known when `call_layout` parses it and its suffix is a sidecar of ours (such a sidecar T2
    cannot pack, as in a renamed call folder, stays pending and is named, never kept silently); a file deeper in
    `.work/` is known only when `classify` calls it a researched page, the very test `archive.upload_objects` packs by
    (round 4: the person's own file in `.work/web/<host>/` stayed pending for ever). `_scan` keeps a file here only
    when T4 gives it no sidecar class too, so a file the inventory calls ours is always packed and sent. A builder
    that fails is never read as this."""
    unit = work_unit(rel)
    if unit is None:
        return False
    tail = rel.split("/")[len(unit.split("/")) + 1:]
    if len(tail) == 1:
        p = CL.parse(tail[0])
        return not (p and not CL.visible(tail[0]) and C.sidecar_class(p["rest"]) is not None)
    return C.classify(rel).kind != "web_pages"


def _stays_here(rel: str) -> bool:
    """Never sent and never pending, by name: a voice print, a writer's lock, a server copy beside its original."""
    return is_voice_print(rel) or is_work_lock(rel) or is_server_twin(rel)


def _never_raw(rel: str) -> bool:
    return is_voice_print(rel) or is_work_path(rel)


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
    low = [p.lower() for p in parts[:-1]]
    if WORK_DIR not in low:
        return None
    i = low.index(WORK_DIR)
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


_GONE = object()
# A Pacenote call stem `YYYY-MM-DD-HHMM-<slug>` (engine-T4 `_STEM`): only such metadata files can block `done`;
# a person's own file with a similar suffix never does.
_PACENOTE_STEM = re.compile(r"^(?:prep-)?\d{4}-\d{2}-\d{2}-\d{4}-[^./]+$")


def _read_json(path: Path) -> Any:
    """The JSON object at `path`; `_GONE` when the file is not there any more; None when it cannot be read or parsed."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _GONE
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def drive_listed(root: Path, rels: Iterable[str], unreadable: Optional[List[str]] = None) -> List[tuple]:
    """(rel, drive_file_id, kind) for every Drive copy named by a call's metadata among `rels`. A malformed file is
    never raised; a name with a path separator is refused. A Pacenote metadata file (`video/*.recording.json`, or a
    `.drive.json` in a `.work/` folder) that cannot be read or parsed is added to `unreadable`: it may name a file that
    exists only in Drive, so the caller must not treat the project as complete."""
    out = []
    for rel in sorted(set(rels)):
        p = PurePosixPath(rel)
        if rel.endswith(".recording.json") and p.parent.name == "video":
            doc = _read_json(root / rel)
            if doc is None and unreadable is not None and _PACENOTE_STEM.match(p.name[:-len(".recording.json")]):
                unreadable.append(rel)
            doc = doc if isinstance(doc, dict) else None
            parts = doc.get("parts") if doc else None
            for part in parts if isinstance(parts, list) else []:
                if not isinstance(part, dict):
                    continue
                name, did = _bare_name(part.get("file")), part.get("driveID")
                if name and isinstance(did, str) and did:
                    out.append((str(p.parent / name), did, "recording"))
        elif rel.endswith(".drive.json"):
            doc = _read_json(root / rel)
            if doc is None and unreadable is not None and p.parent.name.lower() == WORK_DIR \
                    and _PACENOTE_STEM.match(p.name[:-len(".drive.json")]):
                unreadable.append(rel)
            doc = doc if isinstance(doc, dict) else None
            did = doc.get("fileID") if doc else None
            stem = p.name[:-len(".drive.json")]
            if not (isinstance(did, str) and did and _bare_name(stem)):
                continue
            folder = p.parent.parent if p.parent.name == WORK_DIR else p.parent
            out.append((str(folder / (stem + ".md")), did, "transcript"))
    return out


def server_blockers(status: Callable[[str], Any], oid: str, backup: bool = False) -> List[str]:
    """Why the server's answer for object `oid` is not good enough (empty: it is). Fails closed: no answer, an
    exception or a missing field blocks. `backup` also needs `backup_verified_at` (spec answer 6, local delete only)."""
    try:
        s = status(oid)
    except Exception:
        return ["status_unknown:" + oid]
    if not isinstance(s, Mapping):
        return ["status_unknown:" + oid]
    out = []
    if s.get("flagged_at"):
        out.append("object_flagged:" + oid)
    if not s.get("verified_at"):
        out.append("not_verified:" + oid)
    if not s.get("wrapped_key"):
        out.append("no_wrapped_key:" + oid)
    if backup and not s.get("backup_verified_at"):
        out.append("no_backup_copy:" + oid)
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
                 max_passes: int = MAX_PASSES,
                 call_kept_here: Optional[Callable[[str], bool]] = None):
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
        self._bad_meta: set = set()                     # unreadable Pacenote metadata, as of the last scan
        self._kept_here: set = set()                    # PB-438: unknown .work names, as of the last scan
        self.call_kept_here = call_kept_here            # PB-438: a file of a call the person keeps here (Don't sync)
        self._kept_calls: set = set()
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
            gone = self._folder_problem()
            if gone is not None:                        # PB-438: never read an absent folder as "every file is gone"
                return self._result("stopped", gone, 0)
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
        r = RunResult(status or "incomplete", reason, passes=passes, refused=sorted(self._refused | self._bad_meta),
                      kept_here=sorted(self._kept_here), kept_calls=sorted(self._kept_calls))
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
                if e.get("last_reason") == CALL_NOT_SYNCED:
                    r.call_not_synced.append(key)
        if status is None and not r.pending and not r.refused:
            r.status = "done"
        return r

    @staticmethod
    def report(r: RunResult) -> Dict[str, Any]:
        return report(r)

    def kept_here(self) -> List[str]:
        return sorted(self._kept_here)

    def kept_calls(self) -> List[str]:
        return sorted({n for n in (call_name(k) for k in self._kept_calls) if n})

    def _folder_problem(self) -> Optional[str]:
        pending = any(isinstance(e, dict) and e.get("state") != CONFIRMED and e.get("source") != SOURCE_ARCHIVE
                      for e in self.manifest.entries().values())
        return folder_problem(self.root, pending)

    # ---- verify and the flip signal (engine-T9) ----------------------------------------------------------------

    @contextlib.contextmanager
    def exclusive(self):
        """The run lock, for the callers that rescan or delete: yields False when a run (or another caller) holds it."""
        with filelock.locked(str(self.manifest.path) + ".run", timeout=0) as f:
            yield f is not None

    def rescan(self) -> int:
        """One more scan of the folder (caller holds `exclusive()`): how many entries are new or changed."""
        return self._scan()

    def refused(self) -> List[str]:
        return sorted(self._refused | self._bad_meta)

    def flip_mark(self) -> Optional[dict]:
        with self.manifest.txn() as doc:
            m = doc.get("flip")
            return dict(m) if isinstance(m, dict) else None

    def verify(self, status: Callable[[str], Any],
               graph_counts_match: Optional[Callable[[], bool]] = None) -> VerifyResult:
        """Spec 8.2 step 3 for this project; on success writes the flip mark and emits `sx3.migrate.flip_ready`."""
        with self.exclusive() as got:
            if not got:
                return VerifyResult(False, ["busy"])
            gone = self._folder_problem()
            if gone is not None:                                  # PB-438: an absent folder never verifies
                return VerifyResult(False, [gone])
            blockers: List[str] = []
            if self._scan():
                blockers.append("second_scan_found_changes")      # new or changed files: the next run uploads them
            blockers += ["refused:" + r for r in self.refused()]
            ents = self.manifest.entries()
            oids: Dict[str, List[str]] = {}
            for key, e in sorted(ents.items()):
                why = ("pending" if e.get("state") != CONFIRMED else "flagged" if e.get("flagged")
                       else "needs_fetch" if e.get("needs_fetch")
                       else "awaiting_read_back" if e.get("awaiting_object_id") else None)
                if why is not None:
                    blockers.append("{}:{}".format(why, key))
                    continue
                mine = [e.get("object_id")] if e.get("object_id") else []
                for a in e.get("archive") or ():
                    ae = ents.get(a)
                    if a != key and isinstance(ae, dict) and ae.get("object_id"):
                        mine.append(ae["object_id"])
                if not mine:
                    blockers.append("no_object:" + key)
                for oid in mine:
                    oids.setdefault(oid, []).append(key)
            for oid in sorted(oids):
                blockers += server_blockers(status, oid)
            if graph_counts_match is None:
                blockers.append("graph_ingest_not_checked")        # no silent pass: graph-T10 wires the check
            else:
                try:
                    got = graph_counts_match()
                    if got == "wait":                              # PB-285: a call's object is not confirmed yet, so its
                        blockers.append("awaiting_read_back:graph")  # graph part waits (the worker polls, like a read-back)
                    elif got is not True:
                        blockers.append("graph_ingest_mismatch")
                except Exception:
                    blockers.append("graph_ingest_unknown")
            res = VerifyResult(not blockers, blockers, len(oids))
            if res.ready:
                with self.manifest.txn() as doc:
                    doc["flip"] = {"at": time.time(), "objects": len(oids)}
                    self.manifest.save(doc)
                self._event(EVENT_FLIP_READY, objects=len(oids))
            return res

    # ---- inventory, merge and the Drive fallback --------------------------------------------------------------

    def _scan(self) -> int:
        """Merge the inventory into the manifest and mark missing Drive-listed files. Returns how many entries are
        new or changed (a scan that returns 0 found nothing new)."""
        listed = []
        kept: set = set()
        kept_calls: set = set()
        self._begin_kept_scan()
        for e in self.inventory(self.root):
            if _attr(e, "sidecar_class") == MAC_ONLY:
                continue                                # voice prints never leave the Mac
            if _safe_rel(_attr(e, "rel")) is None:
                self._refused.add(repr(_attr(e, "rel")))   # reported, and the run is never `done` with it
                continue
            if _stays_here(_attr(e, "rel")):
                continue                                # by name too: T4 calls an unknown one `project_file`
            if is_unknown_work(_attr(e, "rel")) and _attr(e, "sidecar_class") is None:
                kept.add(_attr(e, "rel"))               # PB-438: T4 gives it no class and T2 never packs its name:
                continue                                # it stays on this computer, counted, never pending
            if self.call_kept_here is not None and self._call_kept(_attr(e, "rel")):
                kept_calls.add(_attr(e, "rel"))         # PB-438: its call is kept here (Don't sync): never sent,
                continue                                # named, never pending
            listed.append(e)
        self._kept_here = kept
        self._kept_calls = kept_calls
        rels = [_attr(e, "rel") for e in listed]
        bad_meta: List[str] = []
        fetch = drive_listed(self.root, rels, bad_meta)
        # PB-438: a pending entry whose file is gone may be dropped only when the folder itself reads now and no
        # unreadable metadata may name a Drive copy of it
        can_drop = not bad_meta and self._folder_problem() is None
        here = set(rels) | {rel for rel, _did, _kind in fetch}
        labels = {rel + " (unreadable metadata)" for rel in bad_meta}   # recomputed: a repaired file stops counting
        for rel in sorted(bad_meta):
            if rel + " (unreadable metadata)" not in self._bad_meta:
                self._event(EVENT_BAD_METADATA, rel=rel)
        self._bad_meta = labels
        changed = 0
        notices = []
        with self.manifest.txn() as doc:
            ents = doc["entries"]
            for key in [k for k, v in ents.items() if (_stays_here(k) or k in kept or k in kept_calls)
                        and not (isinstance(v, dict) and (v.get("state") == CONFIRMED
                                                          or v.get("source") == SOURCE_ARCHIVE))]:
                del ents[key]                           # listed by an older run: never uploaded, never pending
                changed += 1
            if can_drop:
                for key in [k for k, v in ents.items() if k not in here and _never_on_server(v)
                            and _gone(self.root / k)]:
                    del ents[key]                       # PB-438: the person removed it before it ever went up
                    changed += 1
                units = {v.get("unit") for v in ents.values() if isinstance(v, dict) and v.get("source") == SOURCE_WORK}
                for key in [k for k, v in ents.items() if isinstance(v, dict) and v.get("source") == SOURCE_ARCHIVE
                            and v.get("state") != CONFIRMED and v.get("unit") not in units
                            and not v.get("object_id") and not v.get("awaiting_object_id")
                            and not v.get("replaces")]:
                    del ents[key]                       # a never-sent archive of a call folder that is gone
                    changed += 1
            for e in listed:
                rel = _attr(e, "rel")
                kind = _attr(e, "kind") or "project_file"
                work = kind == WORK_KIND or bool(_attr(e, "needs_split")) or is_work_path(rel)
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
                if work and cur.get("source") == SOURCE_FILE:
                    unit = work_unit(rel)                # recorded as a raw file by an older run: archive only now
                    cur.update(source=SOURCE_WORK, unit=unit, last_reason="no_call_folder" if unit is None else None)
                    changed += 1
                if cur.get("needs_fetch"):
                    cur.update(needs_fetch=False, fetched_path=None)   # the local file is back
                    changed += 1
                if cur.get("size") != size or cur.get("mtime_ns") != mtime:
                    if cur.get("state") == CONFIRMED:
                        cur["replaces"] = cur.get("object_id")
                    # new bytes: a revision still awaiting its read-back is dead, upload instead of checking it
                    cur.update(state=PENDING, size=size, mtime_ns=mtime, flagged=False, confirm_failures=0,
                               awaiting_object_id=None)
                    changed += 1
            for rel, did, kind in fetch:
                if _never_raw(rel) or os.path.lexists(self.root / rel):
                    continue                            # a voice print or a .work file is never fetched to go raw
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

    def _begin_kept_scan(self) -> None:
        """Review r3: the predicate lists the project's calls once per scan (`move_calls.KeptHere.begin_scan`)."""
        self._kept_off = False
        begin = getattr(self.call_kept_here, "begin_scan", None)
        if begin is not None:
            try:
                begin()
            except Exception:
                self._kept_off = True                   # fail closed: no answer of an older scan, files stay listed

    def _call_kept(self, rel: str) -> bool:
        """Fails closed to "send": a predicate that breaks keeps the file listed (pending, named), never dropped."""
        if getattr(self, "_kept_off", False):
            return False
        try:
            return self.call_kept_here(rel) is True
        except Exception:
            return False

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
            if src != SOURCE_FILE or _never_raw(key):
                continue                                # a .work file or a voice print never goes raw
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
                                 last_reason=None, awaiting_object_id=None, **extra)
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
        if _never_raw(key):                             # the last guard before a raw file reaches the uploader
            return
        e = self.manifest.get(key) or {}
        source = self._source(key, e)
        before = _fingerprint(source)
        item = UploadItem(key=key, rel=key, kind=e.get("kind") or "project_file", origin=e.get("origin") or "pacenote",
                          source=source, replaces=e.get("replaces"),
                          awaiting_object_id=e.get("awaiting_object_id"), should_pause=self._should_pause)
        out = self.uploader(item)
        if _attr(out, "state") == CONFIRMED and before != _fingerprint(source):
            # changed during the upload: the server holds the old bytes, so the file stays pending and goes again
            self.manifest.update(key, state=PENDING, replaces=_attr(out, "object_id"), awaiting_object_id=None,
                                 last_reason="changed_during_upload")
            return
        self._record(key, out)

    def _upload_work(self, unit: str) -> None:
        """One call folder's `.work` files go only inside the archive(s) of `build_archives`."""
        members = {k: e for k, e in self.manifest.entries().items()
                   if e.get("source") == SOURCE_WORK and e.get("unit") == unit}
        pending = [k for k, e in members.items() if e.get("state") != CONFIRMED]
        if pending and any(e.get("local_deleted_at") for e in members.values()):
            # engine-T9 removed some originals after the server verified this archive: a rebuilt archive would lack
            # them and replace the complete revision. Nothing is built or uploaded; the file stays pending.
            for k in pending:
                self.manifest.update(k, last_reason="archive_members_deleted_locally")
            return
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
            if rel in members:
                # a built copy of one member (T2's researched pages): the entry stays the member's, so the result
                # lists it and a later edit sends it again
                self.manifest.update(rel, state=PENDING)
            else:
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
