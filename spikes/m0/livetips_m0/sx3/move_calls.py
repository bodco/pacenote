"""PB-438: before a move to the server, the calls of the project that have no row there are registered first.

The migration sends a call's files (transcript, notes, recording) only with the server id of their call (host.py
CALL_KINDS). With "Sync to Pacenote server" off (the default) no call of the project ever got a row, and the launch
sweep takes only 30 days, so the move stopped with every call file pending. This module is the step before the upload:

- `project_calls(root)`: the transcripts of the project's calls (`live/<date>-<slug>/<key>.md` or `.app.md`, and the old
  flat `live/<key>.md`), oldest first, whatever their age. Only this project's folder is read.
- `needs_row(t)`: the call has no server id yet and may be sent. A call the person keeps here (Don't sync), removed
  from the server or deleted on another device is never sent (`kept_here`); a sync record that cannot be read is
  neither sent nor dropped: it waits and is named (fail closed).
- `register(calls, send_one, ...)`: one call after the other, in order, with progress. A per-call answer (refused, too
  large, private calls off) is kept and the next call goes on; an answer that holds for every call (offline, signed
  out, Update Pacenote) stops the pass. Every call that did not get its id is named in `waiting` with its code, so the
  window can say which calls wait and what to do, and Continue tries only those again (the others have their id).

Safe on a stop or a quit at any point: the client call id is `<device>-<stem>`, so a call sent again after a kill
between the server's answer and the record lands on the same row; nothing here writes or removes a file of the
person (the call sync writes only its own `<stem>.sync.json`). Call names go to the window, never to a log line.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .. import call_layout as CL

TRANSCRIPTS = (".md", ".app.md")
# Answers that hold for every call of the pass: the next call would get the same one (call_sync outcome and error codes)
STOP_CODES = frozenset(("offline", "not_signed_in", "no_server", "update_required"))   # other_account: per call
KEPT, WAITS, SEND = "kept_here", "waits", "send"


def project_calls(root) -> List[Path]:
    """The transcripts of the project's calls, oldest first (by the call's key, then the file name). An app transcript
    and a plain one of the same call are one call: the app's (`.app.md`) is taken, as the call page does."""
    live = Path(root) / "live"
    found: Dict[str, Path] = {}
    try:
        folders = [live] + sorted(d for d in live.iterdir() if d.is_dir() and not d.name.startswith("."))
    except OSError:
        return []
    for d in folders:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            p = CL.parse(n)
            if not p or p["prep"] or p["rest"] not in TRANSCRIPTS:
                continue
            if d != live and d.name != CL.folder_name(p["date"], p["slug"]):
                continue                                        # a renamed folder: not a call of the layout
            f = d / n
            if not f.is_file() or os.path.islink(f):
                continue
            key = (d.name if d != live else "") + "/" + p["key"]
            if key not in found or p["rest"] == ".app.md":
                found[key] = f
    return [found[k] for k in sorted(found, key=lambda k: (k.rsplit("/", 1)[-1], k))]


def state_path(transcript) -> Path:
    t = str(transcript)
    return CL.sidecar(t[:-3] if t.endswith(".md") else t, ".sync.json")


def call_state(transcript) -> str:
    """`send` (no server id yet, may go), `kept_here` (Don't sync, removed from the server, deleted elsewhere), `waits`
    (the record cannot be read: never sent, never dropped) or `synced` (it has its id)."""
    p = state_path(transcript)
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        return SEND
    except OSError:
        return WAITS
    try:
        st = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return WAITS
    if not isinstance(st, dict):
        return WAITS
    if st.get("skip") is True or st.get("removed") is True or st.get("deletedElsewhere") is True:
        return KEPT
    cid = st.get("callID")
    return "synced" if isinstance(cid, str) and cid else SEND


def needs_row(transcript) -> bool:
    return call_state(transcript) == SEND


def call_name(transcript) -> str:
    """The name the window shows: the call folder (`2026-11-05-weekly-sync`), or the flat file's key."""
    t = Path(transcript)
    p = CL.parse(t.name)
    return CL.folder_name(p["date"], p["slug"]) if p else t.name


def _kept_record(p: Path) -> Optional[bool]:
    """True: the record says the call stays here; False: it does not, or it cannot be read (fail closed: the file
    stays pending and named); None: no record there."""
    if os.path.islink(p) or not p.is_file():
        return None
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(st, dict) and any(st.get(k) is True for k in ("skip", "removed", "deletedElsewhere"))


def _hidden(hidden: Optional[Callable[[Path], bool]], t: Path) -> bool:
    try:
        return hidden is not None and hidden(t) is True
    except Exception:                                       # fail closed: the call's files stay pending and named
        return False


class KeptHere:
    """For the migration (`Migration(call_kept_here=...)`): `kept(rel)` says `rel` is a file of a call the person
    keeps on this computer (Don't sync, removed from the server, deleted elsewhere, or removed from the list of calls:
    `hidden`, the one rule of both platforms, as `register` never sends such a call). Such a call is never sent, so
    none of its files is pending: its transcript, notes and recording, and its `.work/` files (they would go in the
    call's archive). A call folder holds one call, so a file in it follows the folder's sync record.

    Review r3: the project's calls are listed once per scan (`begin_scan`, called by `Migration._scan`) and each call
    folder's verdict is kept for that scan, not walked again for every file (that was quadratic: 80 s a scan for 300
    calls). The next scan lists again, so a record changed during a pause is seen. Without `begin_scan` the first
    call lists. Every fail-closed branch is the per-file rule's."""

    def __init__(self, root, hidden: Optional[Callable[[Path], bool]] = None):
        self.root, self.hidden = Path(root), hidden
        self.begin_scan()

    def begin_scan(self) -> None:
        self._by_folder: Optional[Dict[Path, List[Path]]] = None
        self._folders: Dict[str, bool] = {}
        self._hid: Dict[Path, bool] = {}
        self._flat: Optional[Dict[str, List[Path]]] = None

    def _calls(self) -> Dict[Path, List[Path]]:
        if self._by_folder is None:
            by: Dict[Path, List[Path]] = {}
            for t in project_calls(self.root):
                by.setdefault(t.parent, []).append(t)
            self._by_folder = by
        return self._by_folder

    def _hidden_send(self, t: Path) -> bool:
        if t not in self._hid:
            self._hid[t] = _hidden(self.hidden, t) and call_state(t) == SEND
        return self._hid[t]

    def _folder_kept(self, folder: str) -> bool:
        calls = self._calls().get(self.root / folder, [])
        if calls and all(_kept_record(state_path(t)) is True or self._hidden_send(t) for t in calls):
            return True
        work = self.root / folder / CL.WORK_DIR
        try:
            recs = sorted(work.glob("*.sync.json"))
        except OSError:
            return False
        got = [_kept_record(p) for p in recs]
        return bool(got) and all(g is True for g in got if g is not None) and any(g is True for g in got)

    def __call__(self, rel: str) -> bool:
        from .host import _sync_records                     # the same records the uploader reads the call id from
        from .migrate import call_folder_of
        folder = call_folder_of(rel)
        if folder is not None:
            if folder not in self._folders:
                self._folders[folder] = self._folder_kept(folder)
            return self._folders[folder]
        for p in _sync_records(self.root, rel):
            got = _kept_record(p)
            if got is not None:
                return got
        m = CL.parse(Path(rel).name)
        if self.hidden is not None and m and not m["prep"]:
            if self._flat is None:
                self._flat = {}
                for t in self._calls().get(self.root / "live", []):
                    self._flat.setdefault(CL.parse(t.name)["key"], []).append(t)
            flat = self._flat.get(m["key"], [])
            return bool(flat) and all(self._hidden_send(t) for t in flat)
        return False


def kept_here(root, rel: str, hidden: Optional[Callable[[Path], bool]] = None) -> bool:
    """One file's answer (`KeptHere` for a whole scan)."""
    return KeptHere(root, hidden)(rel)


def _wait(t: Path, why: str) -> Dict[str, str]:
    """A call that waits: its folder name, the code, and its transcript's name (`file`, Windows' `calls_left`)."""
    return {"call": call_name(t), "why": why, "file": Path(t).name}


def register(calls: Iterable[Path], send_one: Callable[[Path], Dict[str, Any]],
             progress: Callable[[int, int], None] = lambda done, total: None,
             should_stop: Callable[[], bool] = lambda: False,
             hold: Callable[[Path], Optional[str]] = lambda t: None) -> Dict[str, Any]:
    """Registers `calls` that need a row, in order. `send_one(t)` is the call sync of one call; it answers a dict with
    `outcome`, `error`, `code` and the saved `state` (call_sync.sync_call's answer). `hold(t)`: why a call with no row
    is not sent now: `hidden` (removed from the list of calls: kept here, as `kept_here` counts it) or another code
    (`active`: it may still be continued; it waits). Returns `registered` (a count), `waiting` ([{"call", "why"}] in
    order), `kept` (call names never sent), `stopped` (a STOP_CODES code or None)."""
    todo, kept, waiting = [], [], []
    for t in calls:
        s = call_state(t)
        h = None
        if s == SEND:
            try:
                h = hold(t)
            except Exception:                               # unsure: it waits, named
                h = "not_registered"
        if s == SEND and h == "hidden":
            kept.append(call_name(t))
        elif s == SEND and h:
            waiting.append(_wait(t, h))
        elif s == SEND:
            todo.append(t)
        elif s == KEPT:
            kept.append(call_name(t))
        elif s == WAITS:
            waiting.append(_wait(t, "state_unreadable"))
    total, done, stopped = len(todo), 0, None
    progress(0, total)
    for i, t in enumerate(todo):
        if should_stop():
            stopped = "stopped"
        if stopped is None:
            try:
                r = send_one(t) or {}
            except Exception as e:                          # one broken call never ends the pass with a crash
                r = {"outcome": "error", "error": type(e).__name__}
            if call_state(t) == "synced":
                done += 1
                progress(done, total)
                continue
            why = _code(r)
            if why in STOP_CODES:
                stopped = why
            waiting.append(_wait(t, why))
        else:
            waiting.append(_wait(t, stopped))
    return {"registered": done, "total": total, "waiting": waiting, "kept": kept, "stopped": stopped}


def register_project(api, data, project: dict, emit: Callable[[dict], None] = lambda e: None,
                     conditions: Optional[Callable[[], dict]] = None, active: Iterable = (),
                     tails: Optional[Iterable[str]] = (), app_version: str = "dev") -> Dict[str, Any]:
    """Windows (sx3_drive `start`): `register` over the core's call sync with the step's own Api, so the organization
    rule, the private-calls policy and the person's rights are the usual sync's. Progress goes to the window as
    `{"event": "register_progress", "done", "total"}`. A call that runs (`conditions()["call"]`, the shape of
    `sx3_drive.windows_conditions`) ends the pass before the next send (`call`): the move pauses for it anyway, and the
    calls it finds then go in the next pass. `active` (the call that may still be continued) and `tails` (transcript
    names still being finished; None: not known, so every call waits) are never sent now, as `sx3_drive.presync`
    holds them; a call removed from the list of calls (task_flow.hidden_call) is never sent and is kept here."""
    from .. import call_sync as CS
    from .. import task_flow
    root = project.get("root") or project.get("path") or ""
    if not root:
        return {"registered": 0, "total": 0, "waiting": [], "kept": [], "stopped": None}
    act = {os.path.normcase(os.path.abspath(str(a))) for a in active or ()}
    tail = None if tails is None else set(tails)

    def stop() -> bool:
        try:
            c = conditions() or {} if conditions else {}
            return bool(c.get("call") or c.get("call_active"))
        except Exception:
            return True                                     # unsure: nothing more is sent, as during a call

    def hold(t: Path) -> Optional[str]:
        if task_flow.hidden_call(data, t):
            return "hidden"
        if os.path.normcase(os.path.abspath(str(t))) in act or tail is None or t.name in tail:
            return "active"
        return None

    def one(t: Path) -> Dict[str, Any]:
        return CS.sync_call(str(t), project, None, "", data=Path(data), api=api, register=True, app_version=app_version)

    res = register(project_calls(root), one,
                   progress=lambda d, n: emit({"event": "register_progress", "done": d, "total": n}), should_stop=stop,
                   hold=hold)
    if res["stopped"] == "stopped":
        res["stopped"] = "call"
        res["waiting"] = [dict(w, why="call") if w["why"] == "stopped" else w for w in res["waiting"]]
    return res


def _code(r: Dict[str, Any]) -> str:
    """A short code for the window (never a server body): the call sync's outcome, else its HTTP answer."""
    out = str(r.get("outcome") or "")
    if out in STOP_CODES or out in ("refused", "too_large", "quota"):
        return out
    if out in ("not_signed_in", "no_server", "other_account", "unreadable", "not_saved", "skipped", "removed",
               "deleted_elsewhere", "no_file", "not_syncing"):
        return out
    code = r.get("code")
    if code == 0 or r.get("error") == "offline" or out == "owner_later":
        return "offline"
    if code == 426:
        return "update_required"
    if code == 402:
        return "quota"
    if code == 413:
        return "too_large"
    if code in (408, 429) or (isinstance(code, int) and code >= 500):
        return "offline"
    if isinstance(code, int) and 400 <= code < 500:
        return "refused"
    return "not_registered"
