"""The files of one call, and Delete call on this computer (W15, parity C11; PB-6 local step, the Mac's
CallDeleteLocal.swift and CallReassign.belongs, same rules):

- a call's files are the names that start with the call's key and a dot, in its call folder, the folder's .work/, the
  flat live/ of the older layout, and in video/ only its recordings (`<key>.recording*`);
- the call folder goes as one item only when, at the moment of the delete, it holds nothing but this call;
- the files go to the Recycle Bin (the Trash on a Mac): nothing is ever erased. A computer without one fails the step;
- the call's items leave the commitments register (an op "move" with an empty `to` and reason "deleted", append-only).

  python -m livetips_m0.call_files select --file <transcript>
  python -m livetips_m0.call_files delete --file <transcript>
Prints one JSON line: select {ok, key, files, folder, bytes}; delete {ok, state: deleted|already_gone, moved, register}.
Notion (call_delete_notion), the server copy (call_sync remove) and HubSpot are the other delete steps; on Windows
HubSpot waits for that integration.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import call_layout, commitments

IGNORED = {".DS_Store", "desktop.ini", "Thumbs.db"}
NOT_OF_CALL = "not a file of this call"
NO_TRASH = "cannot move to the Recycle Bin"
UNREACHABLE = "cannot reach the call's folder"


def key(transcript) -> str:
    """'<dir>/2026-12-04-1000-weekly-sync.app.md' (or its '.named' form) -> '2026-12-04-1000-weekly-sync'."""
    n = Path(transcript).name
    for suf in (".md", ".app"):
        if n.endswith(suf):
            n = n[: -len(suf)]
    return n[:-6] if n.endswith(".named") else n


def belongs(name: str, k: str, video: bool = False) -> bool:
    if not k:
        return False
    return name.startswith(k + ".recording") if video else name.startswith(k + ".")


def call_folder(transcript) -> Path | None:
    d = Path(transcript).parent
    if d.name == call_layout.WORK_DIR:
        d = d.parent
    return d if call_layout.is_call_folder(d) else None


def places(transcript, k: str):
    """(folder or None, [(dir, is_video)]). A transcript outside a project's live/ has only itself."""
    live = call_layout.live_folder(transcript)
    if live.name != "live":
        return None, []
    root = live.parent
    dirs = []
    folder = call_folder(transcript)
    if folder is None:
        p = call_layout.parse(k + ".md")
        if p:
            cand = live / call_layout.folder_name(p["date"], p["slug"])
            folder = cand if cand.is_dir() else None
    if folder is not None and folder.is_dir():
        dirs += [(folder, False), (folder / call_layout.WORK_DIR, False)]
    else:
        folder = None
    dirs += [(live, False), (root / "video", True)]
    return folder, dirs


def only_this_call(folder: Path, k: str) -> bool:
    try:
        top = os.listdir(folder)
    except OSError:
        return False
    for n in top:
        if n in IGNORED:
            continue
        if n == call_layout.WORK_DIR:
            try:
                inner = os.listdir(folder / n)
            except OSError:
                return False
            if any(i not in IGNORED and not belongs(i, k) for i in inner):
                return False
        elif not belongs(n, k):
            return False
    return True


def _bytes(p: Path) -> int:
    try:
        if p.is_file():
            return p.stat().st_size
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except OSError:
        return 0


STORAGE_MODES = ("local", "server", "server_copy")


def storage_mode(transcript) -> str:
    """G8 (SX3Delete.needsChoice): the mode of the call's project in projects.json; M1 when unknown or unreadable."""
    try:
        from . import projects
        data = Path(os.environ.get("LT_SUPPORT_DIR") or ".")
        p = projects.Registry(data).by_root(str(call_layout.live_folder(transcript).parent))
        m = (p or {}).get("storage_mode")
    except Exception:  # noqa: BLE001 (a delete never fails on the mode: it then asks nothing more than on this PC only)
        return "local"
    return m if m in STORAGE_MODES else "local"


def select(transcript) -> dict:
    k = key(transcript)
    out = {"key": k, "files": [], "folder": None, "bytes": 0, "mode": storage_mode(transcript)}
    if not k:
        return out
    folder, dirs = places(transcript, k)
    files = set()
    if not dirs and Path(transcript).exists():
        files.add(str(Path(transcript)))
    for d, video in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        files |= {str(Path(d) / n) for n in names if belongs(n, k, video)}
    out["files"] = sorted(files)
    if folder is not None and any(Path(f).parent in (folder, folder / call_layout.WORK_DIR) for f in files) and only_this_call(folder, k):
        out["folder"] = str(folder)
    out["bytes"] = sum(_bytes(Path(f)) for f in out["files"])
    return out


def recycle(path: str) -> None:
    """The one place a delete touches anything: the Recycle Bin (SHFileOperationW with undo), the Trash on a Mac.
    Raises OSError when there is none; nothing is ever erased."""
    if os.name == "nt":
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
        FOF_WANTNUKEWARNING = 0x4000  # never erase silently: a drive without a Recycle Bin aborts instead
        op = SHFILEOPSTRUCTW(None, FO_DELETE, str(Path(path).resolve()) + "\0", None,
                             FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI | FOF_WANTNUKEWARNING, False, None, None)
        r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if r != 0 or op.fAnyOperationsAborted or Path(path).exists():
            raise OSError(NO_TRASH)
        return
    if sys.platform == "darwin":
        import subprocess  # noqa: PLC0415
        p = subprocess.run(["osascript", "-e", f'tell application "Finder" to delete POSIX file "{Path(path).resolve()}"'],
                           capture_output=True)
        if p.returncode != 0:
            raise OSError(NO_TRASH)
        return
    raise OSError(NO_TRASH)


def _listable(file: Path) -> bool:
    d = file.parent
    while len(d.parts) > 1 and d.name not in ("live", "video"):
        d = d.parent
    base = d.parent if len(d.parts) > 1 else file.parent
    try:
        os.listdir(base)
        return True
    except OSError:
        return False


def delete(transcript, files=None, trash=recycle) -> dict:
    """Moves the call's files (the selection, or `files` from an earlier select) to the Recycle Bin, then takes the
    call's items out of its commitments register. One failure does not stop the rest; it is the step's error."""
    k = key(transcript)
    if not k:
        return {"ok": False, "error": NOT_OF_CALL}
    files = list(files) if files is not None else select(transcript)["files"]
    moved, failure, done = 0, None, set()
    for f in files:
        p = Path(f)
        if not belongs(p.name, k, video=p.parent.name == "video"):
            failure = failure or NOT_OF_CALL
            continue
        folder = call_folder(p)
        if folder is not None and folder in done:
            continue
        if not p.exists():
            if not _listable(p):
                failure = failure or UNREACHABLE
            continue
        target = p
        if folder is not None and only_this_call(folder, k):
            done.add(folder)
            target = folder
        try:
            trash(str(target))
            moved += 1
        except OSError:
            failure = NO_TRASH
    register = 0
    live = call_layout.live_folder(transcript)
    if live.name == "live":
        register = remove_from_register(live, str(transcript))
    if failure:
        return {"ok": False, "error": failure, "moved": moved, "register": register}
    return {"ok": True, "state": "deleted" if moved else "already_gone", "moved": moved, "register": register}


def remove_from_register(folder, call: str) -> int:
    """PB-6 T6 (CommitmentRegister.removeCall): an op "move" with an empty `to` per item of the call."""
    events = commitments.read_events(folder)
    ck = commitments.call_key(call)
    last_add, last_move = {}, {}
    for i, e in enumerate(events):
        cid = e.get("id")
        if not cid:
            continue
        if e.get("op") == "add" and commitments.call_key(e.get("call") or "") == ck:
            last_add[cid] = i
        if e.get("op") == "move":
            last_move[cid] = i
    ids = sorted(c for c, i in last_add.items() if last_move.get(c, -1) < i)
    if ids:
        at = commitments.now_iso()
        commitments.append(folder, [{"op": "move", "id": c, "to": "", "reason": "deleted", "at": at} for c in ids])
    return len(ids)


def forget_row(file: str) -> None:
    """The deleted call's row in the list of calls kept on the server (`state/m2-calls.json`, G8). Never fatal."""
    try:
        from . import m2_calls
        from . import workspace_m2 as W
        data = m2_calls.support()
        p = W.of_path(data, file)
        if p:
            W.forget_call(data, str(p.get("slug") or ""), Path(file).name)
    except Exception:  # noqa: BLE001 (the files are deleted; the list is a cache)
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["select", "delete"])
    ap.add_argument("--file", required=True)
    a = ap.parse_args(argv)
    try:
        out = {"ok": True, **select(a.file)} if a.op == "select" else delete(a.file)
    except Exception as e:  # noqa: BLE001 (one line the shell can show)
        out = {"ok": False, "error": str(e)}
    if a.op == "delete" and out.get("ok"):            # B16 (PB-6 T6): the call leaves project memory too
        from .evidence import app as EVA
        EVA.after("forget", file=a.file)
        forget_row(a.file)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
