"""PB-382: project memory passes whose app is gone (`evidence reap`, also before a pass finds worker.lock taken).

A pass started by an earlier run of the app outlived it (parent pid 1) and held worker.lock and the project lock for a
day, so no newer pass ever ran. This finds such passes of THIS data folder and ends them: TERM, and KILL when one is
still there after wait_s seconds.

    candidates(rows, support, config, me, alive, owner, lock_held) -> [{"pid", "why"}]   pure, a process table given
    reap(support=None, config="", ...) -> {"ok", "ended", "killed", "pids"}

A process is ended only when all of these hold:
  - it runs a pass of project memory (livetips_m0.evidence pass, ingest, topics or meeting, or the backfill or worker
    module), read from its command line; or it holds this folder's worker.lock (its pid in worker.lock.owner);
  - it belongs to this data folder: its command line names this folder's config.json (`--config`) or a path inside the
    folder, or it is the holder of this folder's worker.lock. Pacenote and Pacenote Dev have different folders, so the
    passes of the other app are never touched;
  - the app that started it is gone: its parent is pid 1 or no longer alive, or the app pid recorded when it took the
    lock is not alive;
  - it is not this process or the one that started this process, and its command line still says the same just before
    each signal (a pid reused by another program is left alone).
Never deletes a file; the stores stay as they are (SQLite rolls back what the ended pass had not committed).
"""
from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .. import filelock
from . import store as S

PASS_MARKS = ("livetips_m0.evidence pass", "livetips_m0.evidence ingest", "livetips_m0.evidence topics",
              "livetips_m0.evidence meeting", "livetips_m0.evidence rebuild", "livetips_m0.evidence.backfill",
              "livetips_m0.evidence.worker")
WAIT_S = 10.0

Row = Tuple[int, int, str]          # pid, parent pid, command line


def is_pass(cmd: str) -> bool:
    c = " ".join((cmd or "").split())
    return any(m in c for m in PASS_MARKS)


def of_folder(cmd: str, support: str, config: str) -> bool:
    """The command line names this folder's config.json or a path inside the folder (paths may hold spaces, so this
    is a substring check on the whole line)."""
    cmd = cmd or ""
    if config and ("--config " + config) in cmd:
        return True
    sup = str(support or "").rstrip("/\\")
    return bool(sup) and any((sup + sep) in cmd for sep in ("/", "\\"))


def ps_rows() -> List[Row]:
    """The process table: pid, parent pid and command line of every process (POSIX `ps`; Windows: none, only the
    lock holder is found there)."""
    if sys.platform == "win32":
        return []
    try:
        out = filelock.run_output(["ps", "-A", "-ww", "-o", "pid=,ppid=,command="], timeout=10)
    except Exception:  # noqa: BLE001
        return []
    rows: List[Row] = []
    for ln in out.splitlines():
        parts = ln.strip().split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
    return rows


def lock_held(folder: Path) -> bool:
    """Someone holds this folder's worker.lock now (taken and dropped again at once when it is free)."""
    p = Path(folder) / "worker.lock"
    if not p.exists():
        return False
    try:
        with open(p, "a+", encoding="utf-8") as f:
            if filelock.try_lock(f):
                filelock.unlock(f)
                return False
            return True
    except OSError:
        return False


def candidates(rows: List[Row], support: str, config: str, me: Tuple[int, int],
               alive: Callable[[int], bool], owner: Optional[dict] = None, lock_is_held: bool = False) -> List[dict]:
    """The passes to end. me: (this pid, its parent pid), never ended. owner: worker.lock.owner of this folder."""
    keep = {p for p in me if p and p > 0}
    out: Dict[int, str] = {}
    by_pid = {r[0]: r for r in rows}
    owner = owner or {}
    try:
        opid, oapp = int(owner.get("pid") or 0), int(owner.get("app") or 0)
    except (TypeError, ValueError):
        opid, oapp = 0, 0
    for pid, ppid, cmd in rows:
        if pid in keep or not is_pass(cmd) or not of_folder(cmd, support, config):
            continue
        if ppid <= 1 or not alive(ppid):
            out[pid] = "parent gone"
        elif pid == opid and oapp > 1 and ppid != oapp:
            out[pid] = "parent changed"             # adopted by another process since it took the lock
    # the holder of this folder's worker.lock, also where the process table is not read (Windows)
    if lock_is_held and opid > 0 and opid not in keep and opid not in out and alive(opid):
        r = by_pid.get(opid)
        if r is not None:
            if is_pass(r[2]) and (r[1] <= 1 or not alive(r[1]) or (oapp > 1 and not alive(oapp))):
                out[opid] = "holds the lock, app gone"
        elif not rows and oapp > 1 and not alive(oapp):
            out[opid] = "holds the lock, app gone"
    return [{"pid": p, "why": w} for p, w in sorted(out.items())]


def _signal(pid: int, sig) -> None:
    try:
        if sys.platform == "win32":
            os.kill(pid, signal.SIGTERM)            # TerminateProcess; never os.kill(pid, 0)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _same(pid: int, rows_now: List[Row], was: Optional[str]) -> bool:
    if was is None:                                 # no process table (Windows): the lock holder check stands
        return True
    return any(r[0] == pid and r[2] == was for r in rows_now)


def reap(support: Optional[str] = None, config: str = "", rows_fn: Callable[[], List[Row]] = ps_rows,
         alive: Callable[[int], bool] = filelock.pid_alive, send: Callable[[int, object], None] = _signal,
         sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
         wait_s: float = WAIT_S, log: Optional[Callable[[str], None]] = None,
         me: Optional[Tuple[int, int]] = None) -> dict:
    support = str(support or S.support_dir())
    folder = Path(support) / "evidence"
    me = me or (os.getpid(), os.getppid())
    rows = rows_fn()
    found = candidates(rows, support, config, me, alive, S.read_owner(folder), lock_held(folder))
    cmd_of = {r[0]: r[2] for r in rows}
    ended, killed = [], []
    for c in found:
        pid = c["pid"]
        if not alive(pid) or not _same(pid, rows_fn(), cmd_of.get(pid)):
            continue
        send(pid, signal.SIGTERM)
        ended.append(pid)
    t0 = clock()
    left = [p for p in ended if alive(p)]
    while left and clock() - t0 < wait_s:
        sleep(0.2)
        left = [p for p in left if alive(p)]
    for pid in left:
        if _same(pid, rows_fn(), cmd_of.get(pid)):
            send(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            killed.append(pid)
    if ended and log is not None:
        log("project memory: ended {} pass(es) left running by an earlier app run ({} after {:.0f} s)".format(
            len(ended), "{} killed".format(len(killed)) if killed else "none killed", wait_s))
    return {"ok": True, "ended": len(ended), "killed": len(killed), "pids": ended,
            "why": [c["why"] for c in found if c["pid"] in ended]}
