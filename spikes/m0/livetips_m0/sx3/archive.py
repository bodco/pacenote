"""SX3 deterministic `.work` archive (spec 2.4, 2.3): one archive per call, built from the call folder's `.work/`.
Two calls of one day with one title share a folder; each still gets its own archive with only its own files (_owners).

What goes in is decided only by `classify.classify`: a file of kind `work_archive`, origin `pacenote` and class `upload`.
`mac_only` files (`.voices.json`) and every file with no class (`own`) stay out. `.speakers.json` and `.app.speakers.json`
go in after `speakers.split_speakers_bytes`; one that cannot be parsed stays out and is reported in `skipped`, never
packed as it is.

The archive is a ZIP with every entry stored (no compression: deflate bytes can differ between zlib builds, and the
bytes are compared by `hmac_plain` across machines), entries sorted by name, one fixed timestamp, fixed permissions and
creator. File times, owners and the order files were created in do not change a byte. Compression, if wanted, belongs
to the layer above (encryption and transport), which sees the same bytes on every machine.

Building reads files only; it writes nothing. The residue of the split is returned for the host to keep in the voice
store (`speakers.save_residue`).
"""
from __future__ import annotations

import io
import os
import zipfile
from typing import Dict, List, Mapping, NamedTuple, Optional, Tuple

from .. import call_layout as CL
from . import classify as C
from . import speakers as S

ARCHIVE_SUFFIX = ".work.zip"        # archive object `<call folder>/<call>.work.zip`, one per call (contract-T1 may rename)
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_FILE_MODE = 0o100644 << 16
_UNIX = 3


class ArchiveResult(NamedTuple):
    data: Optional[bytes]                    # None when the call has no file to upload
    entries: Tuple[str, ...]                 # names inside the archive, sorted
    stripped: bool                           # an entry differs from its local file on purpose (objects.stripped)
    residue: Dict[str, S.Residue]            # per speakers file name: what the allowlist dropped (for the voice store)
    skipped: Tuple[Tuple[str, str], ...]     # (file name, reason) for upload files left out


class UploadObject(NamedTuple):
    rel: str                                 # path inside the project folder (the archive: archive_rel)
    kind: str                                # an `objects.kind` of spec 2.3
    data: bytes                              # the bytes to upload (before encryption)
    stripped: bool


def _check_name(name: str) -> None:
    parts = name.split("/") if isinstance(name, str) else []
    if not name or "\\" in name or name.startswith("/") or any(p in ("", ".", "..") for p in parts) or "\x00" in name:
        raise ValueError("unsafe archive entry name: %r" % (name,))


def pack(entries: Mapping[str, bytes]) -> bytes:
    """The deterministic ZIP of `entries` (name -> bytes): sorted by name, stored, fixed time, mode and creator."""
    for n in entries:
        _check_name(n)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(entries, key=lambda n: n.encode("utf-8")):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = _UNIX
            info.external_attr = _FILE_MODE
            info.flag_bits = 0x800 if not name.isascii() else 0
            info.extra = b""
            info.comment = b""
            z.writestr(info, bytes(entries[name]))
    return buf.getvalue()


def unpack(data: bytes) -> Dict[str, bytes]:
    """Entries of an archive in name order (name -> bytes). The plaintext, for tests and for the download side."""
    out: Dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            _check_name(info.filename)
            out[info.filename] = z.read(info)
    return out


def _call_dir(root, call_folder: str) -> str:
    rel = call_folder.replace("\\", "/") if isinstance(call_folder, str) else ""
    parts = rel.split("/")
    if not rel or rel.startswith("/") or any(p in ("", ".", "..") for p in parts) or ":" in parts[0]:
        raise ValueError("call folder must be a relative path inside the project folder")
    return rel


def _regular_files(directory: str) -> List[str]:
    try:
        names = sorted(os.listdir(directory))
    except (FileNotFoundError, NotADirectoryError):
        return []
    return [n for n in names if os.path.isfile(os.path.join(directory, n)) and not os.path.islink(os.path.join(directory, n))]


def _owners(names: List[str]) -> Dict[str, str]:
    """The call each file belongs to (file name -> call), for the Pacenote file names of one call folder.

    A call is the stem `YYYY-MM-DD-HHMM-<slug>` of its transcript and sidecars (`call_layout.parse(...)["key"]`). A
    preparation file (`prep-<stem>.*`) belongs to the call of the same folder whose start is nearest to the
    preparation's time; a tie goes to the later call (a preparation is made before its call). The app copies the
    adopted preparation's brief and sheet under the call's own name (CallEngine.adoptPrep, `lt prep-check --adopt-prep`),
    so this name rule only decides where the `prep-` originals go; it never puts one file into two calls. It does not
    copy `lt`'s adopt rule: that one reads file times and the clock, which would make the archive differ by machine. A folder with preparations and no
    call yet: each preparation is its own unit, named `prep-<stem>`.
    Every name that call_layout cannot parse is left out (it is never an upload file)."""
    parsed = {n: CL.parse(n) for n in names}
    calls = sorted({p["key"] for p in parsed.values() if p and not p["prep"]})

    def minutes(key: str) -> int:
        hhmm = key[11:15]
        return int(hhmm[:2]) * 60 + int(hhmm[2:])

    out: Dict[str, str] = {}
    for n, p in parsed.items():
        if not p:
            continue
        if not p["prep"]:
            out[n] = p["key"]
        elif not calls:
            out[n] = "prep-" + p["key"]
        else:
            t = minutes(p["key"])
            out[n] = min(calls, key=lambda c: (abs(minutes(c) - t), -minutes(c), c))
    return out


def _work_names(root, rel_dir: str) -> List[str]:
    work = os.path.join(os.fspath(root), *rel_dir.split("/"), CL.WORK_DIR)
    out = []
    for name in _regular_files(work):
        info = C.classify(f"{rel_dir}/{CL.WORK_DIR}/{name}")
        if info.kind == "work_archive" and info.origin == C.ORIGIN_PACENOTE and info.sidecar_class == C.CLASS_UPLOAD:
            out.append(name)
    return out


def _top_names(root, rel_dir: str) -> List[str]:
    base = os.path.join(os.fspath(root), *rel_dir.split("/"))
    out = []
    for name in _regular_files(base):
        info = C.classify(f"{rel_dir}/{name}")
        if info.origin == C.ORIGIN_PACENOTE and info.kind != "work_archive":
            out.append(name)
    return out


class _Folder(NamedTuple):
    top: List[str]                 # Pacenote files on top of the call folder (transcript, notes, brief, `.sheet.md`)
    work: List[str]                # upload files in `.work/`
    owners: Dict[str, str]         # file name -> call, from top and `.work/` together (one binding for every caller)


def _scan(root, rel_dir: str) -> _Folder:
    top, work = _top_names(root, rel_dir), _work_names(root, rel_dir)
    return _Folder(top, work, _owners(top + work))


def calls(root, call_folder: str) -> Tuple[str, ...]:
    """The calls of one call folder (see _owners), sorted. Two calls of one day with one title share a folder."""
    return tuple(sorted(set(_scan(root, _call_dir(root, call_folder)).owners.values())))


def _pick_call(folder: _Folder, call: Optional[str]) -> Optional[str]:
    found = sorted(set(folder.owners.values()))
    if call is None:
        if len(found) > 1:
            raise ValueError("the folder holds %d calls: name the call" % len(found))
        return found[0] if found else None
    if call not in found:
        raise ValueError("no call %r in this folder" % (call,))
    return call


def _build(root, rel_dir: str, folder: _Folder, call: Optional[str]) -> ArchiveResult:
    work = os.path.join(os.fspath(root), *rel_dir.split("/"), CL.WORK_DIR)
    names, owners = folder.work, folder.owners
    entries: Dict[str, bytes] = {}
    residue: Dict[str, S.Residue] = {}
    skipped: List[Tuple[str, str]] = []
    stripped = False
    for name in names:
        if call is None or owners.get(name) != call:
            continue
        info = C.classify(f"{rel_dir}/{CL.WORK_DIR}/{name}")
        try:
            with open(os.path.join(work, name), "rb") as f:
                raw = f.read()
        except OSError as e:
            skipped.append((name, "unreadable: %s" % type(e).__name__))
            continue
        if info.needs_split:
            try:
                up, res = S.split_speakers_bytes(raw)
            except ValueError as e:
                skipped.append((name, str(e)))
                continue
            residue[name] = res
            stripped = stripped or up != raw
            raw = up
        entries[name] = raw
    names_out = tuple(sorted(entries, key=lambda n: n.encode("utf-8")))
    return ArchiveResult(pack(entries) if entries else None, names_out, stripped, residue, tuple(skipped))


def build_work_archive(root, call_folder: str, call: Optional[str] = None) -> ArchiveResult:
    """The archive of one call: the upload files of `<root>/<call_folder>/.work/` that belong to `call` (a stem
    `YYYY-MM-DD-HHMM-<slug>` from `calls`), never a file of another call of the same folder. `call` may be left out
    only when the folder holds at most one call; otherwise ValueError."""
    rel_dir = _call_dir(root, call_folder)
    folder = _scan(root, rel_dir)
    return _build(root, rel_dir, folder, _pick_call(folder, call))


def build_folder_archives(root, call_folder: str) -> Dict[str, ArchiveResult]:
    """One archive per call of the folder (call -> ArchiveResult). Every upload file is in exactly one of them."""
    rel_dir = _call_dir(root, call_folder)
    folder = _scan(root, rel_dir)
    return {c: _build(root, rel_dir, folder, c) for c in sorted(set(folder.owners.values()))}


class CallUpload(NamedTuple):
    objects: List[UploadObject]              # sorted by path
    archive: ArchiveResult                   # the `.work` archive as built: `residue` for the voice store, `skipped`
    unassigned: Tuple[str, ...]              # researched pages of a folder with more than one call (see upload_objects)


def archive_rel(call_folder: str, call: str) -> str:
    """Path of a call's archive object: `<call folder>/<call>.work.zip` (two calls of one folder never share it)."""
    return f"{call_folder}/{call}{ARCHIVE_SUFFIX}"


def upload_objects(root, call_folder: str, call: Optional[str] = None) -> CallUpload:
    """Every object of one call, as the Mac uploads it: the visible call files (transcript, notes, brief, the
    preparation's `.sheet.md`) and the researched pages byte for byte, and the call's `.work` archive. Files with
    origin `own` and files of another call of the same folder are not objects of this call.

    Researched pages (`.work/web/<host>/`) carry no call in their name. In a folder with one call they are that call's;
    in a folder with more calls (or none) they are returned in `unassigned` and not uploaded, since giving them to one call would
    delete them with that call while another call's sheet uses them (contract-T1 decides where they live)."""
    rel_dir = _call_dir(root, call_folder)
    folder = _scan(root, rel_dir)
    call = _pick_call(folder, call)
    base = os.path.join(os.fspath(root), *rel_dir.split("/"))
    out: List[UploadObject] = []
    owners = folder.owners
    for name in folder.top:
        if call is not None and owners.get(name) == call:
            info = C.classify(f"{rel_dir}/{name}")
            with open(os.path.join(base, name), "rb") as f:
                out.append(UploadObject(f"{rel_dir}/{name}", info.kind, f.read(), False))
    pages: List[UploadObject] = []
    web = os.path.join(base, CL.WORK_DIR, "web")
    try:
        hosts = sorted(os.listdir(web))
    except (FileNotFoundError, NotADirectoryError):
        hosts = []
    for host in hosts:
        if os.path.islink(os.path.join(web, host)) or not os.path.isdir(os.path.join(web, host)):
            continue
        for name in _regular_files(os.path.join(web, host)):
            rel = f"{rel_dir}/{CL.WORK_DIR}/web/{host}/{name}"
            info = C.classify(rel)
            if info.kind == "web_pages" and info.origin == C.ORIGIN_PACENOTE:
                with open(os.path.join(web, host, name), "rb") as f:
                    pages.append(UploadObject(rel, "web_pages", f.read(), False))
    unassigned: Tuple[str, ...] = ()
    if call is not None and len(set(owners.values())) == 1:
        out.extend(pages)
    else:
        unassigned = tuple(sorted((p.rel for p in pages), key=lambda r: r.encode("utf-8")))
    built = _build(root, rel_dir, folder, call)
    if built.data is not None:
        out.append(UploadObject(archive_rel(rel_dir, call), "work_archive", built.data, built.stripped))
    return CallUpload(sorted(out, key=lambda o: o.rel.encode("utf-8")), built, unassigned)
