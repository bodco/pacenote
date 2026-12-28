"""Owed notes: a call whose run ended before its notes were written (QA live on 0.36.1 e9f7b76d; the Mac's PB-377).

The app marks a call as soon as its transcript is known (during the call), and the mark is cleared once the call has its
notes, or when they can never be made. A mark therefore exists only for a call of a run that stopped between the
transcript and the notes (a quit right after Stop, while the tail or the notes were written, the process killed): an
update never starts AI work over the history, and an old call without notes, or notes the person deleted later, never
gets one. At start the app asks which owed calls to write now (`due`), writes them one at a time and never during a
call, and notes a failed try (`tried`). After MAX_TRIES failed starts it stops trying by itself; the call page still
offers to write them. In a project on the Pacenote server alone the call stays on this PC while it is owed
(`workspace_m2.hold_of`), and the person can send it without notes (`clear --why declined`). A mark older than
OWED_MAX_S is dropped, so a call whose notes can never be made (no AI set up for a month) leaves in the end.

One file per call in `<data>/state/notes-owed/`, named by the SHA-256 of the transcript's normalized absolute path
(first 32 hex digits) + `.json`:
  {"version": 1, "file": "<transcript, absolute>", "at": <epoch s, first mark>, "tries": <failed starts>,
   "last_try": <epoch s or null>, "last_error": "<text or null>"}
Platform-neutral (pathlib, os.path only); the Mac takes this file as it is.

  python -m livetips_m0.notes_owed mark   --data D --file F         {"ok": true, "owed": true}
  python -m livetips_m0.notes_owed clear  --data D --file F --why notes|declined|deleted|no_speech|expired
                                                                     {"ok": true, "cleared": bool}
  python -m livetips_m0.notes_owed tried  --data D --file F --error E   {"ok": true, "tries": n}
  python -m livetips_m0.notes_owed status --data D --file F         {"ok": true, "owed": bool, "tries": n,
                                                                      "last_error": str|null, "stopped": bool}
  python -m livetips_m0.notes_owed due    --data D                  {"ok": true, "write": [F...], "stopped": [F...],
                                                                      "wait_until": epoch|null, "cleared": [{file, why}]}
`--now` (epoch seconds) is for tests. Example people: Mike, Emily.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

FOLDER = ("state", "notes-owed")
MAX_TRIES = 3                       # failed starts before the automatic try stops (the page's button still works)
OWED_MAX_S = 30 * 24 * 3600.0       # a mark older than this is dropped: the call leaves without notes in the end
WHYS = ("notes", "declined", "deleted", "no_speech", "expired")
# a transcript line with speech (callnotes.LINE): "[10:00:01] Mike (en): text"
SPEECH = re.compile(r"^\[\d\d:\d\d:\d\d\]\s+[^:(\[]+?(?:\s*\[S\d+\])?(?:\s*\([\w+-]+\))?:\s*\S")


def _norm(file) -> str:
    return os.path.normcase(os.path.abspath(str(file)))


def folder(data) -> Path:
    return Path(data).joinpath(*FOLDER)


def path_of(data, file) -> Path:
    return folder(data) / (hashlib.sha256(_norm(file).encode("utf-8")).hexdigest()[:32] + ".json")


def _read(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("file"), str) else None


def _write(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def get(data, file) -> Optional[dict]:
    return _read(path_of(data, file))


def mark(data, file, now: Optional[float] = None) -> dict:
    """The call's notes are owed from now; a second mark of the same call keeps the first one (its tries too)."""
    p = path_of(data, file)
    d = _read(p)
    if d is None:
        d = {"version": 1, "file": os.path.abspath(str(file)), "at": time.time() if now is None else now,
             "tries": 0, "last_try": None, "last_error": None}
        _write(p, d)
    return d


def clear(data, file, why: str) -> bool:
    if why not in WHYS:
        raise ValueError(why)
    try:
        path_of(data, file).unlink()
        return True
    except FileNotFoundError:
        return False


def tried(data, file, error: str, now: Optional[float] = None) -> int:
    """A start's try failed (no network, no key, the AI refused): the mark stays for the next start."""
    p = path_of(data, file)
    d = _read(p)
    if d is None:
        return 0
    d["tries"] = int(d.get("tries") or 0) + 1
    d["last_try"] = time.time() if now is None else now
    d["last_error"] = (error or "")[:300]
    _write(p, d)
    return d["tries"]


def has_notes(file) -> bool:
    """`<stem>.notes.md` beside the transcript or in its call folder's `.work/` (the shell's tips::find_notes)."""
    f = Path(file)
    stem = f.name[:-3] if f.name.endswith(".md") else f.stem
    want = stem + ".notes.md"
    return (f.parent / want).exists() or (f.parent / ".work" / want).exists()


def has_speech(file) -> Optional[bool]:
    """None when the transcript cannot be read now (locked by another program): the mark stays (review of 0e8b0833)."""
    try:
        with open(file, encoding="utf-8", errors="replace") as fh:
            return any(SPEECH.match(line) for line in fh)
    except OSError:
        return None


def _roots(data) -> Optional[list]:
    """The project folders Pacenote knows (projects.json) and M2's workspace folders; None when it cannot be read
    (transcriber._tail_roots, the same rule as a left tail's)."""
    try:
        reg = json.loads((Path(data) / "projects.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        reg = {"projects": []}
    except (OSError, ValueError):
        return None
    if not isinstance(reg, dict) or not isinstance(reg.get("projects"), list):
        return None
    roots = [Path(p["root"]) for p in reg["projects"] if isinstance(p, dict) and isinstance(p.get("root"), str) and p["root"]]
    ws = Path(data) / "workspace"
    try:
        roots += sorted(d for d in ws.iterdir() if d.is_dir()) if ws.is_dir() else []
    except OSError:
        return None
    return roots


def _same_dir(a, b) -> bool:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(a)))) == os.path.normcase(os.path.normpath(os.path.abspath(str(b))))


def folder_away(data, file) -> bool:
    """The transcript's project folder is not there, yet it is still a project of Pacenote (or projects.json cannot be
    read): its drive is off, so the mark waits (transcriber.tail_folder_away). A folder that is there but has lost the
    call, or a project removed from Pacenote, means the call was deleted."""
    from . import call_layout
    root = call_layout.live_folder(Path(file)).parent
    if root.exists():
        return False
    roots = _roots(data)
    return roots is None or any(_same_dir(r, root) for r in roots)


def moved_to(data, file) -> Optional[str]:
    """The transcript at its new place after Change project: the same file name in a known project's live/ (or one of
    its call folders); None when not found or not unique (transcriber.tail_moved_to)."""
    name = Path(file).name
    found = {}                                        # by normalized path; the real spelling is kept (file names, ids)
    for r in _roots(data) or []:
        live = r / "live"
        try:
            for c in (live / name, *(d / name for d in live.iterdir() if d.is_dir())):
                if c.is_file():
                    found[_norm(c)] = str(c)
        except OSError:
            continue
    return next(iter(found.values())) if len(found) == 1 else None


def live(data, file) -> bool:
    """The call runs now (state/status.json names it with a live state and its recorder is alive) or its tail is
    still being finished: nothing is judged or written over it (review of 0e8b0833)."""
    from . import call_tail
    try:
        st = json.loads((Path(data) / "state" / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = None
    if isinstance(st, dict) and isinstance(st.get("file"), str) and st["file"] and _norm(st["file"]) == _norm(file):
        if st.get("state") in call_tail.LIVE_STATES and not call_tail.is_dead(st.get("state"), False, call_tail.recorder_pid(Path(data))):
            return True
    try:
        return call_tail.finishing(Path(data), str(file))
    except (OSError, ValueError):
        return True


def _offer_until(data, file) -> Optional[float]:
    """When the offer to continue this call ends (resumable_call), or None when it is not open: notes are never written
    over a call that may still get its second part."""
    try:
        from . import resumable_call as R
        s = R.load(Path(data))
        if not s or _norm(s["file"]) != _norm(file):
            return None
        return R.until(s).timestamp()
    except Exception:  # noqa: BLE001 (no offer state: nothing to wait for)
        return None


def _follow(data, d: dict) -> dict:
    """A mark whose transcript moved (Change project) follows it: the mark is written again under the new path."""
    if os.path.exists(d["file"]):
        return d
    new = moved_to(data, d["file"])
    if new is None:
        return d
    old = path_of(data, d["file"])
    d = {**d, "file": new}
    _write(path_of(data, new), d)
    try:
        old.unlink()
    except OSError:
        pass
    return d


def _gone_why(data, d: dict, now: float) -> Optional[str]:
    """Why the mark goes now, or None while it is owed. A call that runs or whose tail is open, a project folder that
    is away (drive off) and a transcript that cannot be read now are never judged: the mark stays."""
    f = d["file"]
    if live(data, f):
        return None
    if not os.path.exists(f):
        return None if folder_away(data, f) else "deleted"
    if has_notes(f):
        return "notes"
    if has_speech(f) is False:
        return "no_speech"
    if now - float(d.get("at") or now) > OWED_MAX_S:
        return "expired"
    return None


def _ready(data, d: dict) -> bool:
    """The notes can be written now: the call does not run, its transcript is here and readable."""
    f = d["file"]
    return not live(data, f) and os.path.exists(f) and has_speech(f) is True


def status(data, file, now: Optional[float] = None) -> dict:
    d = get(data, file)
    now = time.time() if now is None else now
    if d is None or _gone_why(data, d, now):
        return {"ok": True, "owed": False, "tries": 0, "last_error": None, "stopped": False}
    t = int(d.get("tries") or 0)
    return {"ok": True, "owed": True, "tries": t, "last_error": d.get("last_error"), "stopped": t >= MAX_TRIES}


def owed(data, file, now: Optional[float] = None) -> bool:
    """For the workspace hold: the call still waits for its notes (a mark that a pass would not clear)."""
    d = get(data, file)
    return d is not None and _gone_why(data, d, time.time() if now is None else now) is None


def due(data, now: Optional[float] = None) -> dict:
    """What a start writes now, oldest first: marks whose call is gone, has its notes, has no speech or is too old are
    cleared; a call whose Continue offer is open waits (`wait_until`); one that failed MAX_TRIES starts is `stopped`."""
    now = time.time() if now is None else now
    write, stopped, cleared, waits = [], [], [], []
    try:
        files = sorted(folder(data).glob("*.json"))
    except OSError:
        files = []
    marks = []
    for p in files:
        d = _read(p)
        if d is None:
            continue
        d = _follow(data, d)
        p = path_of(data, d["file"])
        why = _gone_why(data, d, now)
        if why:
            try:
                p.unlink()
            except OSError:
                pass
            cleared.append({"file": d["file"], "why": why})
            continue
        marks.append(d)
    for d in sorted(marks, key=lambda x: float(x.get("at") or 0)):
        if not _ready(data, d):
            continue                                  # runs, folder away or unreadable now: the next start looks again
        until = _offer_until(data, d["file"])
        if until is not None and until > now:
            waits.append(until)
        elif int(d.get("tries") or 0) >= MAX_TRIES:
            stopped.append(d["file"])
        else:
            write.append(d["file"])
    return {"ok": True, "write": write, "stopped": stopped, "wait_until": min(waits) if waits else None,
            "cleared": cleared}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.notes_owed")
    ap.add_argument("op", choices=("mark", "clear", "tried", "status", "due"))
    ap.add_argument("--data", required=True)
    ap.add_argument("--file")
    ap.add_argument("--why")
    ap.add_argument("--error", default="")
    ap.add_argument("--now", type=float)
    a = ap.parse_args(argv)
    try:
        if a.op == "due":
            out = due(a.data, a.now)
        elif not a.file:
            out = {"ok": False, "error": "no_file"}
        elif a.op == "mark":
            mark(a.data, a.file, a.now)
            out = {"ok": True, "owed": True}
        elif a.op == "clear":
            out = {"ok": True, "cleared": clear(a.data, a.file, a.why or "")}
        elif a.op == "tried":
            out = {"ok": True, "tries": tried(a.data, a.file, a.error, a.now)}
        else:
            out = status(a.data, a.file, a.now)
    except (OSError, ValueError) as e:
        out = {"ok": False, "error": str(e) or type(e).__name__}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
