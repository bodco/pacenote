"""One call at a time per meeting, across host apps (parity row D2), re-homed from the Mac's Swift
PacenoteCalls/MeetingCallLock.swift for a client without it.

The key is the calendar event's id (trimmed; none means no lock, as on the Mac). The lock file is
<support>/call-locks/<sha256 of the key>.lock, so no event id shows in a file name. The lock is an OS file lock (the
whole file on POSIX, the first byte on Windows, filelock.py), dropped by the OS when the holder ends; the file is
never deleted. The holder's name is in <hash>.holder beside it, since on Windows a locked first byte cannot be read.

  python -m livetips_m0.call_lock hold --support <dir> --key <event id> --holder <app name>
      prints {"held": true} and keeps the lock until its standard input closes (the shell ends the call or quits; the
      job object ends this process with the shell), or {"held": false, "holder": <name or null>} and exits 3
  python -m livetips_m0.call_lock probe --support <dir> --key <event id>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from . import filelock

FOLDER = "call-locks"


def key_of(event_id) -> str:
    return (event_id or "").strip()


def path_for(support, key: str) -> Path:
    return Path(support) / FOLDER / (hashlib.sha256(key.encode("utf-8")).hexdigest() + ".lock")


def holder_of(lock_path: Path):
    try:
        first = lock_path.with_suffix(".holder").read_text(encoding="utf-8")[:512].splitlines()
        name = first[0].strip() if first else ""
        return name or None
    except OSError:
        return None


class Lock:
    """An acquired lock; release() (or the process ending) frees it."""

    def __init__(self, f, path: Path):
        self.f, self.path = f, path

    @property
    def held(self) -> bool:
        return self.f is not None

    def release(self):
        if self.f is None:
            return
        try:
            self.path.with_suffix(".holder").write_text("", encoding="utf-8")
        except OSError:
            pass
        try:
            filelock.unlock(self.f)
        except OSError:
            pass
        self.f.close()
        self.f = None


def acquire(support, event_id, holder: str):
    """(Lock, None) when taken or when there is nothing to lock; (None, holder name or None) when another app holds
    the meeting's call. Only a busy lock refuses; any other failure lets the call start, as on the Mac."""
    key = key_of(event_id)
    if not key:
        return Lock(None, Path()), None
    p = path_for(support, key)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        f = open(p, "a+b")
    except OSError:
        return Lock(None, p), None
    try:
        taken = filelock.try_lock(f)
    except OSError:
        f.close()
        return Lock(None, p), None
    if not taken:
        f.close()
        return None, holder_of(p)
    try:
        p.with_suffix(".holder").write_text(f"{holder}\n{os.getpid()}\n", encoding="utf-8")
    except OSError:
        pass
    return Lock(f, p), None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.call_lock")
    ap.add_argument("cmd", choices=["hold", "probe"])
    ap.add_argument("--support", required=True)
    ap.add_argument("--key", default="")
    ap.add_argument("--holder", default="Pacenote")
    a = ap.parse_args(argv)
    lock, other = acquire(a.support, a.key, a.holder)
    if lock is None:
        print(json.dumps({"held": False, "holder": other}, ensure_ascii=False), flush=True)
        return 3
    if a.cmd == "probe":
        lock.release()
        print(json.dumps({"held": True, "free": True}), flush=True)
        return 0
    print(json.dumps({"held": True, "locked": lock.held}), flush=True)
    try:
        sys.stdin.read()
    except (OSError, KeyboardInterrupt):
        pass
    lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
