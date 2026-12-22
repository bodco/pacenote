"""Move a call to another project on this computer (W15, parity D14; the Mac's LiveTipsCore/CallReassign.swift and
CommitmentRegister.moveCall, same rules):

- the call's files are the names that start with the call's key and a dot (call_files.belongs): in its call folder,
  the folder's .work/, the flat live/ of the older layout, and in video/ only its recordings (`<key>.recording*`);
- they go to the same places in the new project (the same call folder name); nothing is copied and nothing is deleted;
- a name that already exists in the new project stops the move before anything moves (`collision`);
- if one move fails, the ones already done go back, and the step fails;
- a call folder left empty goes away (only empty folders);
- the call's items in the commitments register go with it (the register next to the call: its call folder, or live/
  for a flat call): their events are appended to the same place in the new project with the new project, the old
  register gets an op "move" per item (append-only on both sides);
- the call leaves its series (call-series.json), as CallSeriesBook.forget.

  python -m livetips_m0.call_move plan --file <transcript> --to <project root>
  python -m livetips_m0.call_move move --file <transcript> --to <project root> --project <name> [--title <title>]
  python -m livetips_m0.call_move move --file <transcript> --slug <project slug> --support <data> [--title <title>]
Prints one JSON line: plan {ok, key, new_file, moves, collisions, same_project, can_apply};
move {ok, new_file, moved, register, project} or {ok: false, code, error}. Codes: same_project, collision, nothing,
move_failed, unknown_project (a slug not in projects.json, or a project without a folder).
The Mac's change during a call (move after the call, sweeps for late files) is not here: the shell refuses a live call.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import call_files, call_layout, commitments

IGNORED = call_files.IGNORED


def root_of(transcript) -> Path:
    """The project folder of a transcript (<root>/live/<file> or <root>/live/<date-slug>[/.work]/<file>)."""
    return call_layout.live_folder(transcript).parent


def register_dir(transcript) -> Path:
    """Where the call wrote its commitments register, as on main: its call folder, or live/ for a flat call."""
    folder = call_files.call_folder(transcript)
    return folder if folder is not None else call_layout.live_folder(transcript)


def places(transcript, to_root) -> list:
    """[(from dir, to dir, is_video)]: the call folder and its .work/ (or the flat live/), then video/."""
    fr = root_of(transcript)
    to = Path(to_root)
    folder = call_files.call_folder(transcript)
    out = []
    if folder is not None:
        out.append((folder, to / "live" / folder.name, False))
        out.append((folder / call_layout.WORK_DIR, to / "live" / folder.name / call_layout.WORK_DIR, False))
    else:
        out.append((fr / "live", to / "live", False))
    out.append((fr / "video", to / "video", True))
    return out


def _same(a, b) -> bool:
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except OSError:
        return str(a) == str(b)


def plan(transcript, to_root) -> dict:
    """What would move, without touching anything."""
    t = Path(transcript)
    k = call_files.key(t)
    fr = root_of(t)
    folder = call_files.call_folder(t)
    new_dir = Path(to_root) / "live"
    if folder is not None:
        new_dir = new_dir / folder.name
        if t.parent.name == call_layout.WORK_DIR:
            new_dir = new_dir / call_layout.WORK_DIR
    out = {"key": k, "from_root": str(fr), "to_root": str(to_root), "new_file": str(new_dir / t.name),
           "moves": [], "collisions": [], "same_project": _same(fr, to_root)}
    if not out["same_project"] and k:
        for src, dst, video in places(t, to_root):
            try:
                names = sorted(os.listdir(src))
            except OSError:
                continue
            for n in names:
                if n in IGNORED or not call_files.belongs(n, k, video):
                    continue
                m = {"from": str(Path(src) / n), "to": str(Path(dst) / n)}
                if os.path.exists(m["to"]):
                    out["collisions"].append(m["to"])
                out["moves"].append(m)
    out["can_apply"] = not out["same_project"] and not out["collisions"] and bool(out["moves"])
    return out


def _remove_empty(moves: list) -> None:
    dirs = set()
    for m in moves:
        d = Path(m["from"]).parent
        if d.name == call_layout.WORK_DIR or call_layout.is_call_folder(d):
            dirs.add(d)
    for d in sorted(dirs, key=lambda p: len(str(p)), reverse=True):     # .work/ before its folder
        for x in ([d, d.parent] if d.name == call_layout.WORK_DIR else [d]):
            try:
                left = [n for n in os.listdir(x) if n not in IGNORED]
            except OSError:
                continue
            if not left and (x.name == call_layout.WORK_DIR or call_layout.is_call_folder(x)):
                for n in os.listdir(x):
                    try:
                        os.remove(x / n)                                  # only desktop.ini and the like
                    except OSError:
                        pass
                try:
                    os.rmdir(x)
                except OSError:
                    pass


def apply(p: dict, mover=shutil.move) -> list:
    """Moves every file of the plan. One failure puts the done ones back and raises."""
    if p["same_project"]:
        raise MoveError("same_project", "the call is already in this project")
    if p["collisions"]:
        raise MoveError("collision", "already in the new project: " + ", ".join(Path(c).name for c in p["collisions"]))
    if not p["moves"]:
        raise MoveError("nothing", "no files of this call were found")
    done = []
    for m in p["moves"]:
        try:
            Path(m["to"]).parent.mkdir(parents=True, exist_ok=True)
            mover(m["from"], m["to"])
            done.append(m)
        except OSError as e:
            for d in reversed(done):
                try:
                    shutil.move(d["to"], d["from"])
                except OSError:
                    pass
            raise MoveError("move_failed", "could not move %s: %s" % (Path(m["from"]).name, e)) from e
    _remove_empty(done)
    return done


class MoveError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def move_register(call: str, from_live, to_live, project: str, title: str = "") -> int:
    """CommitmentRegister.moveCall: the call's items go to the new register with the new project; the old register
    gets an op "move" per item. Append-only on both sides. Returns the number of items moved."""
    if _same(commitments.path_for(from_live), commitments.path_for(to_live)):
        return 0
    events = commitments.read_events(from_live)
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
    ids = {c for c, i in last_add.items() if last_move.get(c, -1) < i}
    if not ids:
        return 0
    out = []
    for i, e in enumerate(events):
        cid = e.get("id")
        if cid not in ids or e.get("op") == "move" or i <= last_move.get(cid, -1):
            continue
        e = {k: v for k, v in e.items() if k != "v"}
        if e.get("op") == "add":
            e["project"] = project
            if title:
                e["series"] = commitments.series_key(project, title)
            c = e.get("call")
            if isinstance(c, str) and ("/" in c or "\\" in c):
                e["call"] = str(Path(to_live) / Path(c).name)
        out.append(e)
    commitments.append(to_live, out)
    at = commitments.now_iso()
    commitments.append(from_live, [{"op": "move", "id": c, "to": project, "at": at} for c in sorted(ids)])
    return len(ids)


def forget_series(file: str) -> bool:
    """CallSeriesBook.forget: the moved call leaves every series and the alone list. True when the book changed."""
    from . import call_series
    k = commitments.call_key(file)
    book = call_series.load()
    before = json.dumps(book, sort_keys=True)
    for s in book["series"]:
        s["calls"] = [c for c in s["calls"] if c != k]
    book["alone"] = [a for a in book["alone"] if not a.endswith("|" + k)]
    if json.dumps(book, sort_keys=True) == before:
        return False
    call_series.save(book)
    return True


def target(support, slug: str):
    """(root, name) of a project in <support>/projects.json, ("", "") when it is not there or has no folder."""
    from . import projects
    p = projects.Registry(support).by_slug(slug)
    if not p or not p.get("root") or p.get("status") == "archived":
        return "", ""
    return projects.norm(p["root"]), p["name"]


def move(transcript, to_root, project: str, title: str = "") -> dict:
    p = plan(transcript, to_root)
    try:
        done = apply(p)
    except MoveError as e:
        return {"ok": False, "code": e.code, "error": str(e)}
    register = 0
    try:
        folder = call_files.call_folder(transcript)
        to_reg = Path(to_root) / "live" / folder.name if folder is not None else Path(to_root) / "live"
        register = move_register(str(transcript), register_dir(transcript), to_reg, project, title)
    except OSError:
        pass                                       # the files moved; the register is the step's only loss
    try:
        forget_series(str(transcript))
    except OSError:
        pass
    return {"ok": True, "new_file": p["new_file"], "moved": len(done), "register": register}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["plan", "move"])
    ap.add_argument("--file", required=True)
    ap.add_argument("--to", default="")
    ap.add_argument("--project", default="")
    ap.add_argument("--slug", default="")
    ap.add_argument("--support", default="")
    ap.add_argument("--title", default="")
    a = ap.parse_args(argv)
    try:
        to, name = a.to, a.project
        if a.slug:
            to, name = target(a.support, a.slug)
        if not to:
            out = {"ok": False, "code": "unknown_project", "error": "this project is not on the list"}
        elif a.op == "plan":
            out = {"ok": True, **plan(a.file, to)}
        else:
            out = {**move(a.file, to, name, a.title), "project": name}
    except Exception as e:  # noqa: BLE001 (one line the shell can show)
        out = {"ok": False, "code": "move_failed", "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
