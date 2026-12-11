"""PB-122 engine-T12 (SX3): Export, a zip in the folder layout built from the server (spec 4.5).

In M2 the server holds the only copy, so Export is the way to keep anything past retention. It is built client-side from
`GET /v1/objects` and the download of engine-T5 (contract section 7: no export route).

Rules kept here:
- Layout: every entry is `<project folder name>/<rel_path>`, the path inside the project folder (spec 2.3), so the zip
  opens like the old project folder. An object with no usable `rel_path` is not dropped: it goes under
  `<folder>/_unplaced/<call id or project>/<kind>-<object id start>` and is listed in `ExportResult.unplaced`.
  No server field reaches a name unchecked: `rel_path` must be relative with no `..`, drive or control character,
  `call_id` and `object_id` must be uuids (written in canonical form), `kind` a plain word, otherwise a fixed word.
  Cells of `missing.txt` carry no tab or line break. A project folder never takes the report's folder name.
- Nothing is silently absent. Every listed object that did not reach the zip (expired, deleted, purged, not yet
  verified, hash or key problem, a path the server sent that is unsafe) is a row in `ExportResult.missing` with a reason,
  and the zip carries the same list as `_pacenote-export/missing.txt`. A zip with a row there is `incomplete`.
- Scope: the list gives everything the viewer may see, but the export is "the person's calls and project files"
  (4.5), so `owner_id` is required and only that person's objects go in. An object whose owner the list does not say
  is not guessed: it is a missing row (`owner_unknown`). `text_extract` (server index text) is never exported.
- A throttle (429, uploads paused) on a download or a list call is waited out once, as long as the server says up to
  a minute, then the export stops.
- Pages are followed to the end. A repeated cursor is an error, never a silent cut.
- A problem of the whole session (offline, 401, 426, not enabled, a server error that outlasted the retries) stops
  the export with state `failed` and no zip: a half export that looks like a finished one is worse than none.
- Plaintext lives on disk only for the time one object is being added: each object is staged under an object-id name,
  copied into the zip and deleted at once; the staging folder is removed in every case. The zip is written under a
  temporary name and moved into place at the end; an existing file is never replaced.
- The transfer gets a private in-memory manifest, never the workspace one.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import unicodedata
import urllib.parse
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional

from . import api as A
from .transfer import RetryPolicy, Transfer, _reason_of

REPORT_NAME = "_pacenote-export/missing.txt"
UNPLACED = "_unplaced"
_PAGE_LIMIT = 500                       # contract maximum of `limit`
_MAX_PAGES = 10000
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)      # fixed stamp: the same objects give the same zip
_STORED_KINDS = {"recording"}           # already compressed
DERIVED_KINDS = {"text_extract"}        # server-built index text: not a file of the person, never exported
# Problems of the whole session: stop with no zip. `server_error` is here on purpose: the transfer already retried it,
# and a server that keeps failing should not turn a whole export into a list of missing rows.
_ABORT = {"offline", "unauthorized", "upgrade_required", "not_enabled", "server_error", "rate_limited",
          "uploads_paused"}
_THROTTLE = {"rate_limited", "uploads_paused"}
_DEFAULT_WAIT = 5.0
_MAX_WAIT = 60.0
_COPY = 1 << 20
_KIND = re.compile(r"[a-z][a-z0-9_]{0,31}")

ListPage = Callable[[Dict[str, Any]], Dict[str, Any]]


@dataclass(frozen=True)
class ExportProject:
    project_id: str
    folder: str                         # the project folder's name: the first part of every zip entry


@dataclass(frozen=True)
class MissingItem:
    object_id: Optional[str]
    kind: str
    name: str                           # where it would have been in the zip
    reason: str                         # expired, deleted, purged, gone, not_ready, bad_item, or a transfer reason
    expires_at: Optional[str] = None


@dataclass(frozen=True)
class ExportResult:
    """`state`: `complete`, `incomplete` (zip written, `missing` is not empty), `empty` (nothing listed, no zip) or
    `failed` (no zip; `reason` says why, for example offline, unauthorized, destination_exists, bad_page).
    Carries no key, token or URL."""
    state: str
    reason: Optional[str] = None
    path: Optional[Path] = None
    written: List[str] = field(default_factory=list)
    missing: List[MissingItem] = field(default_factory=list)
    unplaced: List[str] = field(default_factory=list)
    renamed: List[str] = field(default_factory=list)


class _Scratch:
    """The private manifest of the transfer: the download writes its entries here, not into the workspace's."""

    def __init__(self) -> None:
        self._entries: Dict[str, Dict[str, Any]] = {}

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self._entries.get(key)

    def update(self, key: str, **fields: Any) -> None:
        self._entries.setdefault(key, {}).update(fields)


def list_page_of(api: A.SX3Api) -> ListPage:
    """`GET /v1/objects` over the client's session. `SX3Api` has no list call yet (a follow-up for engine-T5's file);
    this goes through its one JSON seam."""
    def page(params: Dict[str, Any]) -> Dict[str, Any]:
        query = urllib.parse.urlencode({k: ("true" if v is True else "false" if v is False else v)
                                        for k, v in params.items() if v is not None})
        return api._json("GET", "/v1/objects?" + query)[1]
    return page


def _is_control(c: str) -> bool:
    """A control character or a Unicode line or paragraph break (U+0085, U+2028, U+2029 split lines too)."""
    return unicodedata.category(c) in ("Cc", "Zl", "Zp")


def _has_control(text: str) -> bool:
    return any(_is_control(c) for c in text)


def _safe_parts(rel_path: Any) -> Optional[List[str]]:
    """The parts of a server-supplied relative path, or None when it is empty, absolute, has a drive, `..` or a
    control character."""
    if not isinstance(rel_path, str) or not rel_path.strip() or _has_control(rel_path):
        return None
    for flavour in (PurePosixPath(rel_path), PureWindowsPath(rel_path)):
        if flavour.is_absolute() or flavour.anchor or flavour.drive or ".." in flavour.parts:
            return None
    parts = [p for p in PurePosixPath(rel_path.replace("\\", "/")).parts if p not in (".", "")]
    return parts if parts and ".." not in parts else None


def _folder_name(project: ExportProject) -> str:
    parts = _safe_parts(project.folder)
    return parts[0] if parts and len(parts) == 1 else "project-" + str(project.project_id)[:8]


def _entry_name(folder: str, item: Dict[str, Any]) -> "tuple[str, bool]":
    """(zip name, placed). `placed` is False when the object had no usable path."""
    parts = _safe_parts(item.get("rel_path"))
    if parts:
        return "/".join([folder] + parts), True
    # Every server field that becomes a name part is checked: a uuid in its canonical form, a kind of safe letters.
    call_id = item.get("call_id")
    owner = str(uuid.UUID(call_id)) if _is_uuid(call_id) else "project"
    oid = item.get("object_id")
    leaf = "{}-{}".format(_safe_kind(item.get("kind")), str(uuid.UUID(oid))[:8] if _is_uuid(oid) else "bad")
    return "/".join([folder, UNPLACED, owner, leaf]), False


def _safe_kind(kind: Any) -> str:
    """The server's `kind` when it is a plain word (contract enum style), otherwise `object`."""
    return kind if isinstance(kind, str) and _KIND.fullmatch(kind) else "object"


def _unique(name: str, taken: Dict[str, str]) -> str:
    """Never two entries with one name (a case-insensitive disk would merge them): add ` (2)`, ` (3)`."""
    if name.lower() not in taken:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot or "/" in ext:
        stem, ext, dot = name, "", ""
    n = 2
    while True:
        candidate = "{} ({}){}{}".format(stem, n, dot, ext)
        if candidate.lower() not in taken:
            return candidate
        n += 1


def _unique_folder(name: str, taken: set) -> str:
    """Two projects with one folder name stay apart in the zip."""
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = "{} ({})".format(name, n)
        n += 1
    taken.add(candidate.lower())
    return candidate


def _reason_of_gone(problem: Optional[A.ApiError]) -> str:
    reason = getattr(problem, "reason", "") if isinstance(problem, A.ObjectGone) else ""
    return reason if reason in ("deleted", "expired", "purged") else "gone"


def _list_once(list_page: ListPage, params: Dict[str, Any], sleep: Callable[[float], None]) -> Any:
    """One list call. A throttle is waited out once, like a download; a second one goes up as it is."""
    try:
        return list_page(params)
    except A.RetryLater as e:
        sleep(float(min(max(e.retry_after_s or _DEFAULT_WAIT, 0), _MAX_WAIT)))
    return list_page(params)


def _collect(list_page: ListPage, project: ExportProject, owner_id: str, page_limit: int,
             seen: set, sleep: Callable[[float], None]) -> "List[Dict[str, Any]]":
    items: List[Dict[str, Any]] = []
    cursor: Optional[str] = None
    cursors: set = set()
    for _ in range(_MAX_PAGES):
        body = _list_once(list_page, {"project_id": project.project_id, "current_only": True, "limit": page_limit,
                                      "cursor": cursor}, sleep)
        page = body.get("items") if isinstance(body, dict) else None
        if not isinstance(page, list):
            raise _Failed("bad_page")
        for item in page:
            if not isinstance(item, dict) or not isinstance(item.get("object_id"), (str, type(None))):
                items.append({"object_id": None, "kind": "unknown", "_bad": True, "_project": project})
                continue
            # the server's own index text, not a file of the person
            if _safe_kind(item.get("kind")) in DERIVED_KINDS:
                continue
            owner = item.get("owner_id")
            if owner is not None and owner != owner_id:     # a colleague's object is not "the person's"
                continue
            oid = item.get("object_id")
            if oid is not None and oid in seen:
                continue
            seen.add(oid)
            items.append(dict(item, _project=project, _owner_unknown=owner is None))
        cursor = body.get("next_cursor")
        if not cursor:
            return items
        if not isinstance(cursor, str) or cursor in cursors:    # never loop, never cut quietly
            raise _Failed("bad_page")
        cursors.add(cursor)
    raise _Failed("bad_page")


class _Failed(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def export_zip(api: A.SX3Api, projects: List[ExportProject], dest_zip: Path, *, owner_id: str,
               list_page: Optional[ListPage] = None, retry: Optional[RetryPolicy] = None,
               sleep: Callable[[float], None] = time.sleep, staging_dir: Optional[Path] = None,
               page_limit: int = _PAGE_LIMIT, emit: Optional[Callable[[dict], None]] = None) -> ExportResult:
    """Build `dest_zip` from the server for the given projects. See the module text for the rules."""
    if not isinstance(owner_id, str) or not owner_id:       # fail closed: no owner, no export
        return ExportResult("failed", "owner_required")
    dest = Path(dest_zip)
    event = emit or (lambda e: None)
    if dest.exists():
        return ExportResult("failed", "destination_exists")
    lister = list_page or list_page_of(api)
    try:
        planned = _plan(lister, projects, owner_id, min(max(int(page_limit), 1), _PAGE_LIMIT), sleep)
    except _Failed as f:
        return ExportResult("failed", f.reason)
    except A.NetworkError:
        return ExportResult("failed", "offline")
    except A.ApiError as e:
        return ExportResult("failed", _reason_of(e))
    if not planned:
        return ExportResult("empty", "nothing_to_export")

    part = dest.with_name("{}.{}.part".format(dest.name, uuid.uuid4().hex[:8]))   # same folder: the move is atomic
    work: Optional[Path] = None
    written: List[str] = []
    missing: List[MissingItem] = []
    unplaced: List[str] = []
    renamed: List[str] = []
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".sx3-export-", dir=str(staging_dir or dest.parent)))
        transfer = Transfer(api, _Scratch(), retry=retry, sleep=sleep, emit=lambda e: None, tmp_dir=work / "t")
        with zipfile.ZipFile(str(part), "w", allowZip64=True) as zf:
            for name, placed, renamed_from, item in planned:
                if renamed_from:
                    renamed.append(name)
                if not placed:
                    unplaced.append(name)
                oid, kind = item.get("object_id"), str(item.get("kind") or "")
                state = item.get("state")
                if item.get("_bad") or not _is_uuid(oid):
                    missing.append(MissingItem(None, kind, name, "bad_item"))
                    continue
                oid = str(uuid.UUID(oid))                   # the canonical form names the staged file
                if item.get("_owner_unknown"):              # not proven to be the person's: neither in nor dropped
                    missing.append(MissingItem(oid, kind, name, "owner_unknown", item.get("expires_at")))
                    continue
                if state == "deleted":
                    missing.append(MissingItem(oid, kind, name, "deleted", item.get("expires_at")))
                    continue
                if state not in (None, "confirmed"):
                    missing.append(MissingItem(oid, kind, name, "not_ready", item.get("expires_at")))
                    continue
                out = _download(transfer, oid, work, sleep)
                staged = work / (oid + ".bin")
                try:
                    if out.state != "downloaded":
                        if out.reason in _ABORT:
                            return ExportResult("failed", out.reason)
                        reason = _reason_of_gone(out.problem) if out.reason == "gone" else str(out.reason)
                        missing.append(MissingItem(oid, kind, name, reason, item.get("expires_at")))
                        continue
                    _add(zf, name, staged, kind)
                    written.append(name)
                finally:
                    _remove(staged)
            if missing:
                zf.writestr(_info(REPORT_NAME), _report(missing).encode("utf-8"))
        if dest.exists():                                   # someone made it while we worked: never replace it
            return ExportResult("failed", "destination_exists")
        os.replace(str(part), str(dest))
    except OSError:                                         # disk full, a folder that cannot be written
        return ExportResult("failed", "cannot_write")
    finally:
        if work is not None:
            shutil.rmtree(str(work), ignore_errors=True)
        _remove(part)
    event({"event": "sx3.export.done", "written": len(written), "missing": len(missing)})
    state = "incomplete" if missing else "complete"
    return ExportResult(state, "missing_items" if missing else None, dest, written, missing, unplaced, renamed)


def _download(transfer: Transfer, oid: str, work: Path, sleep: Callable[[float], None]):
    """One download. A throttle (429, uploads paused) is waited out once through `sleep`, as long as the server says
    (at most `_MAX_WAIT`); a second one is returned as it is."""
    out = transfer.download(oid, work, oid + ".bin", purpose="own")
    if out.state != "downloaded" and out.reason in _THROTTLE:
        after = getattr(out.problem, "retry_after_s", None)
        sleep(float(min(max(after or _DEFAULT_WAIT, 0), _MAX_WAIT)))
        out = transfer.download(oid, work, oid + ".bin", purpose="own")
    return out


def _plan(list_page: ListPage, projects: List[ExportProject], owner_id: str, page_limit: int,
          sleep: Callable[[float], None]):
    """(name, placed, renamed, item) for every listed object, sorted by name."""
    seen: set = set()
    taken: Dict[str, str] = {}
    folders: set = {REPORT_NAME.split("/")[0].lower()}      # a project folder never shares the report's folder
    rows = []
    for project in projects:
        folder = _unique_folder(_folder_name(project), folders)
        for item in _collect(list_page, project, owner_id, page_limit, seen, sleep):
            name, placed = _entry_name(folder, item)
            unique = _unique(name, taken)
            taken[unique.lower()] = unique
            rows.append((unique, placed, unique != name, item))
    rows.sort(key=lambda r: r[0])
    return rows


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return isinstance(value, str)
    except (ValueError, AttributeError, TypeError):
        return False


def _info(name: str, kind: str = "") -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
    info.compress_type = zipfile.ZIP_STORED if kind in _STORED_KINDS else zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    return info


def _add(zf: zipfile.ZipFile, name: str, staged: Path, kind: str) -> None:
    with open(str(staged), "rb") as src, zf.open(_info(name, kind), "w", force_zip64=True) as dst:
        shutil.copyfileobj(src, dst, _COPY)


def _remove(path: Path) -> None:
    try:
        os.unlink(str(path))
    except OSError:
        pass


def _report(missing: List[MissingItem]) -> str:
    lines = ["These items could not be exported (reason, kind, path in this export, object id, expires_at):"]
    for m in missing:
        lines.append("\t".join(_cell(v) for v in (m.reason, m.kind, m.name, m.object_id, m.expires_at)))
    return "\n".join(lines) + "\n"


def _cell(value: Any) -> str:
    """One report cell: server text can never add a column or a line."""
    text = "-" if value is None or value == "" else str(value)
    return "".join("?" if _is_control(c) else c for c in text)
