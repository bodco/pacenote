"""PB-130 on Windows (W15, parity A16): continue an ended call with live tips, the Mac's ResumableCallCore.swift rules
that a Windows call has (no Notion add to hold, no calendar lock yet).

The last ended call can be continued for 60 minutes while no other call started: its state is
`<data>/state/resumable-call.json` (the part 1 start request with the title given during the call, the transcript,
the parts). Continue starts the recorder with the stored request plus `resume_file`; the recorder checks the file
(transcriber.resume_target) and appends a `--- call continued HH:MM:SS ---` marker.

  python -m livetips_m0.resumable_call ended --data D [--now ISO]   stdin: {"file", "request", "started", "lines", "renamed"}
  python -m livetips_m0.resumable_call offer --data D [--now ISO] [--page FILE]
  python -m livetips_m0.resumable_call start --data D [--now ISO]   prints the start request (with resume_file)
  python -m livetips_m0.resumable_call clear --data D --why other_start|hidden_or_deleted|expired
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

WINDOW = dt.timedelta(minutes=60)
FILE = "resumable-call.json"


def _path(data: Path) -> Path:
    return Path(data) / "state" / FILE


def _iso(t: dt.datetime) -> str:
    return t.replace(microsecond=0).isoformat()


def load(data: Path) -> dict | None:
    try:
        s = json.loads(_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict) or not s.get("file") or not isinstance(s.get("request"), dict) or not s.get("ended_at"):
        return None
    return s


def save(data: Path, s: dict | None) -> None:
    p = _path(data)
    if s is None:
        try:
            p.unlink()
        except OSError:
            pass
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def until(s: dict) -> dt.datetime:
    return dt.datetime.fromisoformat(s["ended_at"]) + WINDOW


def at_part_end(previous: dict | None, file: str, ended_at: dt.datetime, request: dict, started: dt.datetime | None,
                lines: int = 0, renamed: str | None = None) -> dict:
    """ResumableCall.atPartEnd: the part 1 request (a renamed title applied), the parts adding up across continues."""
    prev = previous if previous and previous.get("file") == file else None
    req = dict(prev["request"] if prev else request)
    req.pop("resume_file", None)
    if renamed and renamed.strip():
        req["title"] = renamed.strip()[:200]
    part = {"started": _iso(started or ended_at), "ended": _iso(ended_at), "lines": int(lines or 0)}
    return {"file": file, "ended_at": _iso(ended_at), "request": req, "parts": (prev["parts"] if prev else []) + [part]}


def offer(data: Path, now: dt.datetime, page: str | None = None) -> dict | None:
    """The Continue button (Home, or the call page of this call), or None. An expired state or a transcript that is gone
    ends the offer here (the Mac's cleanup)."""
    s = load(data)
    if not s:
        return None
    if page is not None and os.path.normcase(page) != os.path.normcase(s["file"]):
        return None
    if now >= until(s):
        save(data, None)
        return None
    if not Path(s["file"]).is_file():
        save(data, None)
        return None
    return {"file": s["file"], "title": s["request"].get("title") or "", "until": _iso(until(s)),
            "parts": len(s.get("parts") or [])}


def start_request(data: Path, now: dt.datetime) -> dict:
    """AC17: the stored part 1 request, unchanged, plus resume_file. Raises ValueError when there is nothing to go on."""
    o = offer(data, now)
    if not o:
        raise ValueError("nothing to continue")
    req = dict(load(data)["request"])
    req["resume_file"] = o["file"]
    writable_again(Path(o["file"]))
    return req


def writable_again(md: Path) -> None:
    """The call goes on: its files are written again. In a project kept on the server with a copy they may be read-only
    (an older version marked them); the next pass takes them out of the copy until the call is done
    (`sx3_drive.CopyHold`)."""
    import stat
    from . import call_layout as CL
    m = CL.parse(md.name)
    if not m:
        return
    for d in (md.parent, md.parent / CL.WORK_DIR):
        for f in d.iterdir() if d.is_dir() else ():
            n = CL.parse(f.name)
            try:
                if n and not n["prep"] and n["key"] == m["key"] and f.is_file() and not f.is_symlink() and not os.access(f, os.W_OK):
                    os.chmod(f, f.stat().st_mode | stat.S_IWUSR)
            except OSError:
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["ended", "offer", "start", "clear"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--now")
    ap.add_argument("--page")
    ap.add_argument("--why", default="other_start")
    a = ap.parse_args(argv)
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now()
    data = Path(a.data)
    try:
        if a.op == "ended":
            m = json.loads(sys.stdin.read() or "{}")
            if not m.get("file") or not isinstance(m.get("request"), dict):
                raise ValueError("file and request are needed")
            started = dt.datetime.fromisoformat(m["started"]) if m.get("started") else None
            s = at_part_end(load(data), str(m["file"]), now, m["request"], started, m.get("lines") or 0, m.get("renamed"))
            save(data, s)
            out = {"ok": True, "offer": offer(data, now)}
        elif a.op == "offer":
            out = {"ok": True, "offer": offer(data, now, a.page)}
        elif a.op == "start":
            out = {"ok": True, "request": start_request(data, now)}
        else:
            save(data, None)
            out = {"ok": True}
    except (ValueError, KeyError, TypeError) as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
