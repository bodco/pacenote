"""W15 (A22, A25): the end of a call for the Windows shell, the rules of the Mac's CallTail.swift and DeadCall.swift.

PB-262: End call ends the call at once. The recorder saves the call (status `stopped` with `finishing`), keeps what was
still to transcribe in `state/tails/<key>.json` plus its audio spool, and transcribes it in the same process; a quit or a
crash leaves the spool and the next launch finishes it (`transcriber.py --finish-tails`). PB-172: a recorder that dies
while the speech model loads never writes `stopped`, so a live status with nothing behind it is closed at launch.

    python -m livetips_m0.call_tail launch --data <app folder>
        {"closed": bool, "finish": bool, "busy": [file, ...]}   closes a dead status; finish = start the finisher
    python -m livetips_m0.call_tail finishing --data <app folder> --file <transcript>
        {"finishing": bool, "notes": "wait" | "publish" | "skip"}

The records hold no transcript text and no audio. Nothing here signals a process (`filelock.pid_alive` only asks).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    from . import filelock
except ImportError:  # run as a file
    import filelock  # type: ignore

LIVE_STATES = ("recording", "standby", "loading_model")


def tails_dir(data: Path) -> Path:
    return Path(data) / "state" / "tails"


def _read(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def records(data: Path, alive=filelock.pid_alive) -> list[dict]:
    """Every tail record, sorted by name; a file that does not parse or names no transcript is skipped."""
    out = []
    d = tails_dir(data)
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return out
    for n in names:
        o = _read(d / n)
        if not isinstance(o, dict) or not isinstance(o.get("file"), str) or not o["file"]:
            continue
        state = str(o.get("state") or "")
        pid = o.get("pid") if isinstance(o.get("pid"), int) else 0
        running = state != "done" and pid > 0 and bool(alive(pid))
        out.append({"file": o["file"], "state": state, "pending": int(o.get("pending") or 0),
                    "lines": int(o.get("lines") or 0), "pid": pid, "running": running,
                    "leftover": state != "done" and not running})
    return out


def record(data: Path, file: str, alive=filelock.pid_alive) -> dict | None:
    """The record of one transcript, by its file name (the call folder may have moved since)."""
    name = Path(file).name
    return next((r for r in records(data, alive) if Path(r["file"]).name == name), None)


def finishing(data: Path, file: str, alive=filelock.pid_alive) -> bool:
    """The call page and Continue: this call's transcript is still being finished."""
    r = record(data, file, alive)
    return bool(r and (r["running"] or r["leftover"]))


def orphan_notes(rec: dict | None) -> str:
    """What the notes of a call do, from its own tail record: wait while the recorder runs, publish once done (or with
    no record), skip when the tail stopped early (the next launch finishes it)."""
    if rec is None:
        return "publish"
    if rec["running"]:
        return "wait"
    return "publish" if rec["state"] == "done" else "skip"


def skips_notes(lines: int) -> bool:
    """PB-172: nothing was recorded (the recorder ended in the model load): no notes, no Notion page, no judge."""
    return lines <= 0


def is_dead(state: str, engine_running: bool, recorder_pid: int | None, alive=filelock.pid_alive) -> bool:
    """The status is live but no recorder is behind it: this app's own recorder is not running and the pid the
    recorder wrote is missing or dead."""
    if state not in LIVE_STATES or engine_running:
        return False
    if recorder_pid is None:
        return True
    return not alive(recorder_pid)


def recorder_pid(data: Path) -> int | None:
    try:
        n = int((Path(data) / "state" / "pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return n if n > 1 else None


def stopped_status(o: dict, at: datetime) -> dict:
    """The status with state stopped (every other field kept), stopped_at and closed_by app."""
    out = dict(o)
    out.update(state="stopped", stopped_at=at.strftime("%H:%M:%S"), closed_by="app")
    return out


def close_if_dead(data: Path, engine_running: bool = False, now: datetime | None = None, alive=filelock.pid_alive) -> bool:
    """Rewrites state/status.json as stopped when it is live and nothing is behind it. True when it did."""
    p = Path(data) / "state" / "status.json"
    o = _read(p)
    if not isinstance(o, dict) or not isinstance(o.get("state"), str):
        return False
    if not is_dead(o["state"], engine_running, recorder_pid(data), alive):
        return False
    tmp = p.with_name("status.json.tmp")
    try:
        tmp.write_text(json.dumps(stopped_status(o, now or datetime.now()), sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        return False
    return True


def launch(data: Path, alive=filelock.pid_alive) -> dict:
    """At the shell's start: close a dead call's status, then say whether a quit left a tail to finish. `busy` names
    the transcripts still being finished (Continue waits for them)."""
    closed = close_if_dead(data, False, alive=alive)
    rs = records(data, alive)
    return {"closed": closed, "finish": any(r["leftover"] for r in rs),
            "busy": [r["file"] for r in rs if r["running"] or r["leftover"]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="call_tail")
    ap.add_argument("op", choices=["launch", "finishing"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--file", default="")
    a = ap.parse_args(argv)
    data = Path(a.data)
    if a.op == "launch":
        out = launch(data)
    else:
        r = record(data, a.file)
        out = {"finishing": bool(r and (r["running"] or r["leftover"])), "notes": orphan_notes(r)}
    sys.stdout.write(json.dumps(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
