"""Cross-platform advisory file locks and a process liveness check.

The engine ran on macOS only and used `fcntl.flock` and `os.kill(pid, 0)` directly. Neither works on Windows:
`fcntl` does not exist there, and `os.kill(pid, 0)` terminates the process instead of probing it. Everything that
needs a lock or a liveness check goes through this module.

Stable API (team tasks import it; keep the names and signatures):
    try_lock(f) -> bool        exclusive, non-blocking; True when taken
    lock(f, timeout=None)      exclusive; waits (forever when timeout is None); returns True or False on timeout
    unlock(f)                  releases; closing the file releases too
    locked(path, timeout=None) context manager: opens path (mode "a+"), locks it, yields the file (None on timeout)
    pid_alive(pid) -> bool     True when the process exists (also when we may not signal it); never touches it
    is_program(path) -> bool   a file this OS can start as a program (POSIX: executable bit; Windows: .exe/.cmd/...)
    run_output(args, timeout)  stdout of a short command, its whole tree ended at the timeout (TimeoutExpired)
    kill_tree(proc)            ends a Popen child; on Windows its whole tree (a .cmd shim leaves its program running)

The lock is the whole file on POSIX (`flock`) and the first byte on Windows (`msvcrt.locking`); both are held per
open file and dropped when the file is closed or the process ends. Use a dedicated lock file, not the data file.
"""
from __future__ import annotations

import contextlib
import errno
import os
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
    fcntl = None
else:
    import fcntl
    msvcrt = None

_BUSY = (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK, errno.EDEADLK)


def try_lock(f) -> bool:
    """Take an exclusive lock on the open file `f` without waiting. True when taken, False when someone holds it."""
    try:
        if msvcrt is not None:
            f.flush()
            fd = f.fileno()
            pos = os.lseek(fd, 0, os.SEEK_CUR)
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            finally:
                os.lseek(fd, pos, os.SEEK_SET)
        else:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in _BUSY or isinstance(e, PermissionError):
            return False
        raise


def lock(f, timeout: float | None = None, poll: float = 0.02) -> bool:
    """Exclusive lock on `f`, waiting for it. `timeout=None` waits forever. Returns False only on timeout."""
    if msvcrt is None and timeout is None:
        fcntl.flock(f, fcntl.LOCK_EX)
        return True
    end = None if timeout is None else time.monotonic() + max(0.0, timeout)
    while True:
        if try_lock(f):
            return True
        if end is not None and time.monotonic() >= end:
            return False
        time.sleep(poll)


def unlock(f) -> None:
    """Release the lock on `f` (harmless when it is not held)."""
    try:
        if msvcrt is not None:
            fd = f.fileno()
            pos = os.lseek(fd, 0, os.SEEK_CUR)
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.lseek(fd, pos, os.SEEK_SET)
        else:
            fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def locked(path, timeout: float | None = None):
    """Open `path` (created with its folder when missing), lock it, yield the open file; None when the timeout ran
    out. Unlocks and closes on exit."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    f = open(p, "a+", encoding="utf-8")
    try:
        if not lock(f, timeout):
            yield None
            return
        try:
            yield f
        finally:
            unlock(f)
    finally:
        f.close()


def pid_alive(pid: int) -> bool:
    """Does process `pid` exist? Never signals or stops it (on Windows `os.kill(pid, 0)` would terminate it)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5           # ERROR_ACCESS_DENIED: it exists, we just may not open it
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259                      # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def is_program(path) -> bool:
    """Can this OS start `path` as a program? os.access(X_OK) is always true on Windows, where only PATHEXT
    extensions (.exe, .cmd, .bat, .com) start; a script without one fails with "not a valid Win32 application"."""
    if not path or not os.path.isfile(path):
        return False
    if sys.platform == "win32":
        exts = [e.lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        return os.path.splitext(str(path))[1].lower() in exts
    return os.access(path, os.X_OK)


def kill_tree(proc) -> None:
    """Ends the Popen `proc`. On Windows also every process it started: codex.cmd and claude.cmd are cmd.exe shims, and
    killing only the shim leaves the real CLI running with the pipes and the working folder held."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        import subprocess
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_output(args, timeout: float, **kw) -> str:
    """subprocess.run(args, capture_output=True, text=True, timeout=...).stdout, except that at the timeout the whole
    tree is ended: on Windows subprocess.run kills only a .cmd shim and then waits for the real CLI to close its pipes."""
    import subprocess
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                          errors="replace", **kw) as p:
        try:
            out, _err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p)
            if sys.platform == "win32":
                p.communicate()      # as subprocess.run: drain the pipes, the tree is gone after taskkill /T
            else:
                p.wait()             # as subprocess.run on POSIX: a grandchild may still hold the pipes
            raise
    return out or ""
