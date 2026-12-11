"""SX3 deterministic `.work` archive (spec 2.4, 2.3): one archive per call, built from the call folder's `.work/`.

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

ARCHIVE_NAME = ".work.zip"          # rel path of the archive object next to the call folder's `.work/` (contract-T1 may rename)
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
    rel: str                                 # path inside the project folder (the archive: `<call folder>/.work.zip`)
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


def build_work_archive(root, call_folder: str) -> ArchiveResult:
    """The archive of `<root>/<call_folder>/.work/` (`call_folder` like `live/2026-11-18-pacenote-sync`)."""
    rel_dir = _call_dir(root, call_folder)
    work = os.path.join(os.fspath(root), *rel_dir.split("/"), CL.WORK_DIR)
    entries: Dict[str, bytes] = {}
    residue: Dict[str, S.Residue] = {}
    skipped: List[Tuple[str, str]] = []
    stripped = False
    for name in _regular_files(work):
        info = C.classify(f"{rel_dir}/{CL.WORK_DIR}/{name}")
        if info.kind != "work_archive" or info.origin != C.ORIGIN_PACENOTE or info.sidecar_class != C.CLASS_UPLOAD:
            continue
        try:
            with open(os.path.join(work, name), "rb") as f:
                raw = f.read()
        except OSError as e:
            skipped.append((name, "unreadable: %s" % type(e).__name__))
            continue
        if info.needs_split:
            try:
                raw, res = S.split_speakers_bytes(raw)
            except ValueError as e:
                skipped.append((name, str(e)))
                continue
            residue[name] = res
            stripped = True
        entries[name] = raw
    names = tuple(sorted(entries, key=lambda n: n.encode("utf-8")))
    return ArchiveResult(pack(entries) if entries else None, names, stripped, residue, tuple(skipped))


def upload_objects(root, call_folder: str) -> List[UploadObject]:
    """Every object of one call, as the Mac uploads it: the visible call files and the researched pages byte for byte,
    and the `.work` archive. Files with origin `own` are not objects of the call. Sorted by path."""
    rel_dir = _call_dir(root, call_folder)
    base = os.path.join(os.fspath(root), *rel_dir.split("/"))
    out: List[UploadObject] = []
    for name in _regular_files(base):
        info = C.classify(f"{rel_dir}/{name}")
        if info.origin == C.ORIGIN_PACENOTE and info.kind != "work_archive":
            with open(os.path.join(base, name), "rb") as f:
                out.append(UploadObject(f"{rel_dir}/{name}", info.kind, f.read(), False))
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
                    out.append(UploadObject(rel, "web_pages", f.read(), False))
    built = build_work_archive(root, call_folder)
    if built.data is not None:
        out.append(UploadObject(f"{rel_dir}/{ARCHIVE_NAME}", "work_archive", built.data, built.stripped))
    return sorted(out, key=lambda o: o.rel.encode("utf-8"))
