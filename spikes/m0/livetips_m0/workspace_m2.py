"""G8 (Windows): the temporary workspace of a project kept on the Pacenote server alone (M2), as the Mac's
WorkspaceService.swift does it. The manifest and every wipe rule stay in `sx3.workspace`; this module is the part the
Mac keeps in Swift: where a call records, which files are a call's, which project a workspace path belongs to, the
registration of a call's files as `pending`, and the list of calls whose local files are gone (`state/m2-calls.json`).

The rule that outranks the rest: a `pending` file is the only copy of the person's data and is never removed. A file
goes only after the server confirmed it and read it back (`verified_at`), and right before it goes its bytes are hashed
again (`Workspace(verify=...)`, the worker's keyed hash): an edit after the upload is never lost. Every failure here
(an unreadable manifest, a path outside the workspace) removes nothing.

Nothing here waits on the network: a call starts and ends with the server down, and everything it writes stays
`pending` until a later pass (after the call, at app start, every 5 minutes while anything waits) uploads it.

    python -m livetips_m0.workspace_m2      stdin {op, ...}, data folder LT_SUPPORT_DIR, prints one JSON line
ops: `place {slug}` (the folder a call of the project records into, created for M2), `register {md}` (the call's
files are pending), `known` (every call in the workspace is registered: the crash scan, before each pass and at app
start), `of_path {path}` (the project of a call file), `waiting {slug?}` (what waits for the server).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import call_layout, projects
from .sx3.workspace import ManifestError, Workspace

WS_DIR = "workspace"
INDEX = "m2-calls.json"
SKIP_NAMES = (".DS_Store", "desktop.ini", "Thumbs.db")
OK_ID = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def project_id(p: dict) -> str:
    """WorkspaceService.projectID: `evidence_uid`, else the slug; letters, digits, `-` and `_` only, at most 80."""
    raw = str(p.get("evidence_uid") or p.get("evidenceUid") or "") or str(p.get("slug") or "")
    pid = "".join(c for c in raw if c in OK_ID)[:80]
    return "project" if not pid or set(pid) <= {"-", "_"} else pid


def ws_root(data) -> Path:
    return Path(data) / WS_DIR


def project_dir(data, p: dict) -> Path:
    return ws_root(data) / project_id(p)


def has_entries(data, p: dict) -> bool:
    """Files of this project are in the workspace (any state): a project that left M2 still has a call there to drain."""
    root = ws_root(data)
    if not (root / "manifest.json").exists():
        return False
    pre = project_id(p) + "/"
    try:
        return any(r.startswith(pre) for r in Workspace(root).entries())
    except (ManifestError, OSError, ValueError):
        return False


def is_m2(p: Optional[dict]) -> bool:
    return isinstance(p, dict) and p.get("storage_mode") == "server"


def m2_projects(data) -> list:
    return [p for p in projects.Registry(data).projects if is_m2(p)]


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def of_path(data, path) -> Optional[dict]:
    """WorkspaceService.project(ofDir:) for any file of a call: the project whose root holds it (the longest root),
    else the project whose workspace folder (`<data>/workspace/<projectID>`) holds it. String compares only."""
    f = _norm(path)
    best, size = None, -1
    reg = projects.Registry(data)
    for p in reg.projects:
        root = str(p.get("root") or "")
        if root and (f == _norm(root) or f.startswith(_norm(root).rstrip("\\/") + os.sep)) and len(root) > size:
            best, size = p, len(root)
    if best is not None:
        return best
    ws = _norm(ws_root(data))
    if not f.startswith(ws + os.sep):
        return None
    name = f[len(ws) + 1:].split(os.sep)[0]
    return next((p for p in reg.projects if os.path.normcase(project_id(p)) == name), None) or \
        next((p for p in reg.projects if os.path.normcase(project_id({"slug": p.get("slug")})) == name), None)


def rel(root, path) -> Optional[str]:
    """`path` as a workspace path (POSIX, relative to `root`), None outside the workspace."""
    r, f = _norm(root), _norm(path)
    if not f.startswith(r + os.sep):
        return None
    parts = f[len(r) + 1:].split(os.sep)
    if not parts or any(x in ("", ".", "..") for x in parts):
        return None
    return "/".join(Path(os.path.abspath(str(path))).parts[-len(parts):])


def is_transcript(name: str) -> bool:
    """calls.rs is_transcript: the call's transcript, not its notes, brief or sheet."""
    return name.endswith(".md") and not name.startswith("prep-") and \
        not any(name.endswith(s) for s in (".notes.md", ".brief.md", ".sheet.md"))


def stem_of(md) -> str:
    """RecordingFiles.stem: the transcript's name without `.md`, `.app` and `.named`."""
    n = Path(md).name
    for s in (".md", ".named", ".app"):
        if n.endswith(s):
            n = n[:-len(s)]
    return n


def is_voice_print(path) -> bool:
    return Path(path).name.lower().endswith(".voices.json")


def call_files(md) -> list:
    """WorkspaceService.callFiles: the call folder (`.work/` included) or, in the flat layout, the files of `live/`
    that start with the call's stem; and its recordings in `video/`. Never voice prints or service files."""
    md = Path(md)
    d = md.parent.parent if md.parent.name == call_layout.WORK_DIR else md.parent
    out = []
    if call_layout.is_call_folder(d):
        for base, _dirs, files in os.walk(d):
            out += [Path(base) / f for f in files]
    else:
        stem = md.name[:-3] if md.name.endswith(".md") else md.name
        out += [f for f in d.iterdir() if f.is_file() and f.name.startswith(stem + ".")] if d.is_dir() else []
    video = call_layout.live_folder(md).parent / "video"
    if video.is_dir():
        out += [f for f in video.iterdir() if f.is_file() and f.name.startswith(stem_of(md) + ".recording")]
    keep = [f for f in out if not f.name.endswith(".lock") and f.name not in SKIP_NAMES
            and not f.name.startswith("._") and not f.name.startswith(".quality-") and not is_voice_print(f)]
    return sorted(set(keep))


def _changed(ws: Workspace, r: str, e: dict) -> bool:
    try:
        st = os.stat(ws.root / r)
    except OSError:
        return False
    return (e.get("size") is not None and e["size"] != st.st_size) or \
        (e.get("mtime_ns") is not None and e["mtime_ns"] != st.st_mtime_ns)


def register(data, md, now: Optional[float] = None, any_mode: bool = False) -> dict:
    """Every file of the call is pending (only paths the manifest does not know yet; a confirmed or downloaded file
    rewritten since is pending again). The call is added to the index. {ok, call, added, reclaimed} or {ok False}.
    `any_mode`: a project that has left M2 still registers what is left in its workspace (review of 18e09be9)."""
    p = of_path(data, md)
    if p is None or (not any_mode and not is_m2(p)):
        return {"ok": True, "skipped": "not_m2"}
    root = ws_root(data)
    call = rel(root, md)
    if call is None:
        return {"ok": True, "skipped": "not_in_workspace"}
    ws = Workspace(root)
    try:
        have = ws.entries()
        added, reclaimed = [], []
        for f in call_files(md):
            r = rel(root, f)
            if r is None:
                continue
            e = have.get(r)
            if r not in have:
                ws.mark_pending(r, call=call, now=now)
                added.append(r)
            elif isinstance(e, dict) and e.get("state") in ("confirmed", "downloaded") and _changed(ws, r, e):
                ws.mark_pending(r, call=call, now=now)
                reclaimed.append(r)
    except (ManifestError, ValueError, OSError) as e:
        return {"ok": False, "error": "manifest", "detail": e.__class__.__name__}
    remember(data, p, md, call)
    return {"ok": True, "call": call, "added": added, "reclaimed": reclaimed}


def transcripts(d: Path) -> list:
    """The transcripts under a workspace project folder's `live/`: in call folders and in the flat layout."""
    live = d / "live"
    out = []
    for x in sorted(live.iterdir()) if live.is_dir() else []:
        if x.is_file() and is_transcript(x.name):
            out.append(x)
        elif x.is_dir():
            out += [f for f in sorted(x.iterdir()) if f.is_file() and is_transcript(f.name)]
    return out


def known(data, active=(), now: Optional[float] = None) -> dict:
    """The crash scan (PB-122-int-F registerKnownCalls, extended): every transcript in the workspace of every M2
    project is registered with its files (a call the app quit during, a file the after-call work wrote later), and
    every confirmed file rewritten since is pending again (`refresh`). A call that still records (`active`) waits."""
    act = {_norm(a) for a in active}
    added, reclaimed, errors = [], [], []
    for p in m2_projects(data):
        for md in transcripts(project_dir(data, p)):
            if _norm(md) in act or written_since(md, call_since(data)):
                continue
            r = register(data, md, now=now)
            if not r.get("ok"):
                errors.append(r.get("error"))
                continue
            added += r.get("added", [])
            reclaimed += r.get("reclaimed", [])
    root = ws_root(data)
    if (root / "manifest.json").exists():
        ws = Workspace(root)
        try:
            for r, e in sorted(ws.entries().items()):
                if isinstance(e, dict) and e.get("state") == "confirmed" and _changed(ws, r, e):
                    ws.mark_pending(r)
                    reclaimed.append(r)
        except (ManifestError, ValueError, OSError):
            errors.append("manifest")
    return {"ok": not errors, "added": added, "reclaimed": reclaimed, **({"errors": errors} if errors else {})}


def register_project(data, p: dict, active=(), now: Optional[float] = None) -> dict:
    """Review of 18e09be9: every transcript in this project's workspace is registered with its files, whatever the
    project's mode is now (a call never registered because the app was killed in it; notes written after a switch).
    A call that still records (`active`) waits. The answer is shaped as `known`'s."""
    act = {_norm(a) for a in active}
    added, reclaimed, errors = [], [], []
    for md in transcripts(project_dir(data, p)):
        if _norm(md) in act or written_since(md, call_since(data)):
            continue
        r = register(data, md, now=now, any_mode=True)
        if not r.get("ok"):
            errors.append(r.get("error"))
            continue
        added += r.get("added", [])
        reclaimed += r.get("reclaimed", [])
    return {"ok": not errors, "added": added, "reclaimed": reclaimed, **({"errors": errors} if errors else {})}


def unfinished(data, p: dict, active=()) -> Optional[str]:
    """Review of 18e09be9: `call_unfinished` while a call in this project's workspace is not done on this PC (it may
    still be continued or records, its transcript is being finished, its notes or its rating are not written): its
    files are still to come, so the project does not leave M2 yet. None when nothing holds."""
    root = ws_root(data)
    hold = hold_of(data, active)
    for md in transcripts(project_dir(data, p)):
        call = rel(root, md)
        if call is None or hold(call):
            return "call_unfinished"
    return None


def has_calls(data, p: dict) -> bool:
    """A transcript in this project's workspace, registered or not."""
    return bool(transcripts(project_dir(data, p)))


def confirmed_calls(entries: dict, prefix: str) -> list:
    """WorkspaceService.confirmedCalls for one project: every file confirmed or downloaded, at least one confirmed."""
    group: dict = {}
    for r, e in entries.items():
        if isinstance(e, dict) and e.get("call") and r.startswith(prefix + "/"):
            group.setdefault(e["call"], []).append(e)
    return sorted(c for c, es in group.items() if all(e.get("state") in ("confirmed", "downloaded") for e in es)
                  and any(e.get("state") == "confirmed" for e in es) and not c.startswith("open/"))


def wipe_confirmed(data, p: dict, verify: Callable, active=()) -> dict:
    """After a pass that was not paused: the calls whose every file the server confirmed and read back are removed,
    each file hashed again first (`verify`). A call that still records or whose offer to continue is open (`active`,
    transcript paths) stays. {wiped: [calls], blocked: [calls]}."""
    root = ws_root(data)
    if not (root / "manifest.json").exists():
        return {"wiped": [], "blocked": []}
    ws = Workspace(root, verify=verify, hold=hold_of(data, active))
    wiped, blocked = [], []
    try:
        for call in confirmed_calls(ws.entries(), project_id(p)):
            r = ws.wipe_call(call)
            (wiped if r["wiped"] and not (r["blocked"] or r["failed"] or r["reclaimed"]) else blocked).append(call)
    except (ManifestError, ValueError, OSError):
        sync_index(data)
        return {"wiped": wiped, "blocked": blocked, "error": "manifest"}
    sync_index(data)
    return {"wiped": wiped, "blocked": blocked}


def app_start(data, verify: Optional[Callable], active=(), recording=None) -> dict:
    """App start (spec 4.2 item 5): the crash scan first, then what no upcoming call needs goes; pending never does.
    Without the key (`verify` None) nothing is removed: a confirmed file is never removed unhashed on this PC.
    `active` holds the wipe; `recording` (default `active`) is what the crash scan leaves for now."""
    k = known(data, active=active if recording is None else recording)
    root = ws_root(data)
    if verify is None or not (root / "manifest.json").exists():
        return {"ok": k["ok"], "known": k, "wiped": []}
    ws = Workspace(root, verify=verify)
    try:
        ents = ws.entries()
        limit = time.time() - 7 * 86400.0
        needed = sorted({e["call"] for e in ents.values() if isinstance(e, dict) and e.get("state") == "downloaded"
                         and e.get("call") and isinstance(e.get("prepared_at"), (int, float)) and e["prepared_at"] >= limit})
        # stricter than the engine's per-file rule: a call leaves this PC whole, so a call with a file that waits stays
        needed += sorted({e["call"] for e in ents.values() if isinstance(e, dict) and e.get("call")
                          and e.get("state") not in ("confirmed", "downloaded")})
        held = hold_of(data, active)
        needed += sorted({e["call"] for e in ents.values() if isinstance(e, dict) and e.get("call") and held(e["call"])})
        r = ws.wipe_app_start(needed_calls=needed)
    except (ManifestError, ValueError, OSError):
        return {"ok": False, "known": k, "wiped": [], "error": "manifest"}
    sync_index(data)
    return {"ok": k["ok"], "known": k, "wiped": r["wiped"], "missing_pending": r["missing_pending"]}


JUDGE_FINAL = ("done", "partial", "failed", "expired", "not_eligible")   # quality_judge.FINAL_STATES
JUDGE_HOLD_S = 48 * 3600.0
def notes_pending(data, md: Path, now: Optional[float] = None) -> bool:
    """The call's notes are owed (`notes_owed`: its run stopped between the transcript and the notes): it stays on this
    PC until they are written and uploaded, the person sends it without notes, or the mark gets too old."""
    from . import notes_owed
    return notes_owed.owed(data, md, now)




def judge_pending(md: Path, now: Optional[float] = None) -> bool:
    """The call's quality file waits for the judge's verdict: the call stays on this PC until it is written and
    uploaded, so the rating is never written into a removed folder or lost. A verdict that never comes holds the call
    at most JUDGE_HOLD_S after the file was written (the judge's own expiry closes it by then)."""
    md = Path(md)
    stem = md.name[:-3] if md.name.endswith(".md") else md.stem
    q = call_layout.sidecar(md.parent / stem, ".quality.json")
    try:
        doc = json.loads(Path(q).read_text(encoding="utf-8"))
        age = (time.time() if now is None else now) - Path(q).stat().st_mtime
    except (OSError, ValueError):
        return False
    if not isinstance(doc, dict) or age > JUDGE_HOLD_S:
        return False
    j = doc.get("judge") if isinstance(doc.get("judge"), dict) else {}
    el = doc.get("eligibility") if isinstance(doc.get("eligibility"), dict) else {}
    if j.get("state") in JUDGE_FINAL or (not j.get("state") and el.get("eligible") is False):
        return False
    return True


def held_calls(data, slug: Optional[str], active=()) -> int:
    """How many calls of the project wait on this PC only for their Continue offer (`active`) or for the rest of their
    transcript (a tail record, `finishing_names`) or for its notes (`notes_pending`): every file confirmed, so
    `waiting` counts none, yet the wipe is held.
    The app asks again for them, and the pass after the offer ends or the transcript is finished uploads what changed
    and removes them (QA of 7736983c: nothing else would ask before the next call or app start)."""
    root = ws_root(data)
    if not (root / "manifest.json").exists():
        return 0
    p = projects.Registry(data).by_slug(slug) if slug else None
    pre = (project_id(p) + "/") if p else ""
    try:
        ents = Workspace(root).entries()
    except ManifestError:
        return 0
    act = {rel(root, a) for a in active}
    tails = finishing_names(data)
    return len({e["call"] for r, e in ents.items() if isinstance(e, dict) and isinstance(e.get("call"), str)
                and r.startswith(pre) and (e["call"] in act or tails is None or e["call"].rsplit("/", 1)[-1] in tails
                                           or notes_pending(data, root / e["call"]))})


def finishing_names(data) -> Optional[set]:
    """The transcript names whose last part a quit or a crash left to transcribe (call_tail: a running or a leftover
    tail record, finished by `transcriber.py --finish-tails`). None when a record cannot be read: then every call holds.
    The name, not the path, as call_tail.record matches it (the call folder may have moved since)."""
    from . import call_tail
    d = call_tail.tails_dir(data)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
    except FileNotFoundError:
        return set()
    except OSError:
        return None
    for n in names:
        o = call_tail._read(d / n)
        if not isinstance(o, dict) or not isinstance(o.get("file"), str):
            return None
    return {Path(r["file"]).name for r in call_tail.records(data) if r["running"] or r["leftover"]}


def live_call(data) -> Optional[dict]:
    """The recorder's own word (state/status.json): the call it records now, or None. The marker call-active.json is
    taken away after six hours, and its write may fail; the recorder's process is still there. Raises when the file
    is there and cannot be read."""
    from . import filelock
    try:
        s = json.loads((Path(data) / "state" / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(s, dict) or s.get("state") in (None, "", "stopped", "error"):
        return None
    return s if isinstance(s.get("pid"), int) and filelock.pid_alive(s["pid"]) else None


def call_since(data) -> Optional[float]:
    """When the call that runs now began (state/call-active.json, written before its recorder starts), None without a
    call. A marker that cannot be read counts as a call since ever: nothing is taken from it."""
    from .evidence import app as EA
    f = Path(data) / "state" / "ai-state.json"
    try:
        if EA.call_active(f):
            t = EA._parse(EA._read_json(EA.call_active_path(f), {}).get("started_at"))
        else:
            live = live_call(data)
            if live is None:
                return None
            t = EA._parse(live.get("started_at"))
    except Exception:
        return 0.0
    return t.timestamp() if t else 0.0


def written_since(path, since: Optional[float]) -> bool:
    """The file may belong to the running call: written since it began (`call_since`), or its time cannot be read."""
    if since is None:
        return False
    try:
        return os.stat(path).st_mtime >= since - 2
    except OSError:
        return True


def hold_of(data, active=()) -> Callable[[str], bool]:
    """Which workspace calls stay although the server confirmed every file: the call Continue call may still pick up
    (`active`, transcript paths), a call whose transcript is still being finished (review of 53f7eb92: the finisher
    drops the spool of a transcript that is gone, so the call's last part would be lost) and a call whose judge has
    not written its verdict and a call whose notes are not written yet (`notes_pending`). The call key is its
    transcript's path in the workspace. Everything is read when it is asked, never when the pass begins (QA live,
    c0c67962: a call may start or end in between); `active` may be a callable for the same reason. A call that runs
    now is held too."""
    root = ws_root(data)

    def hold(call: str) -> bool:
        from .sx3_drive import offer_unreadable
        if offer_unreadable(data):
            return True
        act = {rel(root, a) for a in (active() if callable(active) else active)}
        tails = finishing_names(data)
        if call in act or tails is None or call.rsplit("/", 1)[-1] in tails or written_since(root / call, call_since(data)):
            return True
        try:
            return judge_pending(root / call) or notes_pending(data, root / call)
        except (OSError, ValueError):
            return True
    return hold


def waiting(data, slug: Optional[str] = None) -> dict:
    """D6, D7: the files and calls that wait for the server (voice prints never count), oldest first seen."""
    root = ws_root(data)
    if not (root / "manifest.json").exists():
        return {"files": 0, "calls": 0, "oldest": None}
    p = projects.Registry(data).by_slug(slug) if slug else None
    pre = (project_id(p) + "/") if p else ""
    try:
        ents = Workspace(root).entries()
    except ManifestError:
        return {"files": 0, "calls": 0, "oldest": None, "error": "manifest"}
    pend = [e for r, e in ents.items() if isinstance(e, dict) and e.get("state") == "pending"
            and r.startswith(pre) and not is_voice_print(r)]
    times = [t for e in pend for t in [e.get("updated_at") or e.get("prepared_at")] if isinstance(t, (int, float))]
    return {"files": len(pend), "calls": len({e.get("call") for e in pend if e.get("call")}),
            "oldest": min(times) if times else None}


# ---- the calls whose local files are gone (`state/m2-calls.json`) ----------------------------------------------

def _index_path(data) -> Path:
    return Path(data) / "state" / INDEX


def read_index(data) -> dict:
    """{"calls": {call_key: {slug, id, title, date, removed}}}; a missing or broken file is an empty index (it is
    rebuilt from the server's list, so a call never leaves the list for good)."""
    try:
        doc = json.loads(_index_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"calls": {}}
    calls = doc.get("calls") if isinstance(doc, dict) else None
    return {"calls": {k: v for k, v in calls.items() if isinstance(v, dict)} if isinstance(calls, dict) else {}}


def write_index(data, doc: dict) -> None:
    p = _index_path(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


def _title(md: Path) -> str:
    try:
        with open(md, encoding="utf-8", errors="replace") as f:
            line = f.readline().strip()
    except OSError:
        return ""
    for pre in ("# Live transcript:", "# Transcript:"):
        if line.startswith(pre):
            return line[len(pre):].strip()
    return ""


def remember(data, p: dict, md, call: str) -> None:
    doc = read_index(data)
    row = doc["calls"].get(call) or {}
    title = _title(Path(md)) or row.get("title") or ""
    new = {"slug": p.get("slug"), "id": Path(md).name, "title": title,
           "date": Path(md).name[:10] if Path(md).name[:10].count("-") == 2 else row.get("date", ""),
           "removed": row.get("removed"), "call": _server_call(Path(md)) or row.get("call"),
           # QA live (0.36.1): Home said "Notes ready" for every call kept on the server alone; known while it is here
           "notes": _has_notes(Path(md))}
    if new != row:
        doc["calls"][call] = new
        write_index(data, doc)


def forget_call(data, slug: str, md_id: str) -> bool:
    """QA live (53ddc1eb): a deleted call leaves the list too. Its row stayed after Delete everywhere, so Home still
    showed the call and its page could not open. Never fatal: the next rebuild drops what the server no longer has."""
    try:
        doc = read_index(data)
        keep = {k: r for k, r in doc["calls"].items() if not (r.get("slug") == slug and r.get("id") == md_id)}
        if len(keep) == len(doc["calls"]):
            return False
        doc["calls"] = keep
        write_index(data, doc)
        return True
    except OSError:
        return False


def _has_notes(md: Path) -> bool:
    from . import notes_owed
    return notes_owed.has_notes(md)


def _server_call(md: Path) -> Optional[str]:
    """The call's id on the server from its sync record (`<stem>.sync.json`, callID): `m2_calls.open` needs it once
    the call's files are gone. None before the first sync."""
    try:
        from . import call_sync as CS
        st = CS.load_state(CS.state_path(str(md)))
    except Exception:  # noqa: BLE001 (a broken record is no id)
        return None
    cid = (st or {}).get("callID")
    return cid if isinstance(cid, str) and cid else None


def sync_index(data) -> dict:
    """A call whose transcript is no longer in the workspace is marked removed (the worker removes a confirmed call
    itself after its pass, so the index follows the disk, not one wipe). A transcript back on disk is local again."""
    doc, changed = read_index(data), False
    root = ws_root(data)
    for call, row in doc["calls"].items():
        here = (root / call).is_file()
        if not here and not row.get("removed"):
            row["removed"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            changed = True
        elif here and row.get("removed"):
            row["removed"] = None
            changed = True
    if changed:
        write_index(data, doc)
    return doc


def _mint(data) -> None:
    """The project memory id (`evidence_uid`) of every project, made now when project memory is on (its default), so
    a workspace folder is never renamed under a call by an id made later."""
    try:
        from .evidence import app as EA
        EA.registry(Path(data), EA.flag_on(EA.load_config(Path(data))))
    except Exception:
        pass                                        # no id: the slug names the folder, of_path knows both


# ---- one-shot ----------------------------------------------------------------------------------------------------

def handle(data: Path, req: dict) -> dict:
    op = req.get("op")
    if op == "place":
        _mint(data)                                  # the folder is named by the project memory id: it exists first
        p = projects.Registry(data).by_slug(str(req.get("slug") or ""))
        if p is None:
            return {"ok": False, "error": "unknown_project"}
        if not is_m2(p):
            return {"ok": True, "mode": p.get("storage_mode") or "local", "dir": None}
        d = project_dir(data, p)
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            return {"ok": False, "error": "no_workspace"}
        return {"ok": True, "mode": "server", "dir": str(d), "id": project_id(p)}
    if op == "register":
        return register(data, str(req.get("md") or ""))
    if op == "known":
        return known(data, active=[str(a) for a in req.get("active") or []])
    if op == "of_path":
        p = of_path(data, str(req.get("path") or ""))
        return {"ok": True, "slug": p.get("slug") if p else None, "mode": (p or {}).get("storage_mode") or "local",
                "in_workspace": rel(ws_root(data), str(req.get("path") or "")) is not None}
    if op == "waiting":
        return {"ok": True, **waiting(data, req.get("slug"))}
    return {"ok": False, "error": "unknown op"}


def main() -> int:
    try:
        req = json.loads(sys.stdin.readline() or "{}")
    except ValueError:
        req = {}
    try:
        out = handle(support(), req if isinstance(req, dict) else {})
    except Exception as e:                                      # never a traceback for the shell to parse
        out = {"ok": False, "error": e.__class__.__name__}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
