"""W2 spike only: a minimal `fcntl.flock` for Windows on msvcrt.locking, so the unchanged core can be imported and run.

The core (spikes/m0/livetips_m0: call_language, prompt_additions, evidence/store; recorder/src: call_layout, semantic)
imports fcntl for advisory whole-file locks. The real fix belongs in the core (one small cross-platform lock helper,
plan W4); this shim only lets the spike measure everything else. Semantics covered: LOCK_EX, LOCK_SH (taken as
exclusive), LOCK_NB, LOCK_UN on a file object or descriptor. Windows releases the lock when the file is closed.
"""
from __future__ import annotations

import msvcrt
import os
import time

LOCK_SH = 1
LOCK_EX = 2
LOCK_NB = 4
LOCK_UN = 8


def _fd(f) -> int:
    return f if isinstance(f, int) else f.fileno()


def flock(f, op: int) -> None:
    fd = _fd(f)
    pos = os.lseek(fd, 0, os.SEEK_CUR)
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        if op & LOCK_UN:
            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if op & LOCK_NB:
                    raise BlockingIOError(11, "Resource temporarily unavailable")
                time.sleep(0.05)
    finally:
        os.lseek(fd, pos, os.SEEK_SET)


def lockf(f, op: int, *_a) -> None:
    flock(f, op)
