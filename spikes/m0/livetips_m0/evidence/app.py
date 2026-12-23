"""Project memory, the app side for a thin shell (Windows parity B16): the rules of the Mac's EvidenceService and
LiveTipsCore/Evidence.swift in the core, so the Windows shell only starts this one-shot and shows its answer.

    python -m livetips_m0.evidence.app <op>      one JSON object on stdin, JSON lines on stdout (the answer is last)

ops:
    status                       the flag, every project with its uid, its store's status and the last pass
    tick {trigger, slug?, idle?, on_power?}
                                 mints missing uids, then runs a pass for each project the schedule allows (one at a
                                 time, never while a call runs); trigger: after_notes, folder_change, idle_hourly,
                                 index_now (Update now). Progress lines {"progress", "slug"} come first.
    changed {root}               a project folder changed: remembered, a folder_change tick 10 minutes later runs it
                                 (the tick itself also finds files newer than the last pass, for a shell without a
                                 folder watcher)
    call_start {pid}, call_end   call-active.json next to ai-state.json (a pass stops before any request while it is there)
    flag {on}                    Settings > Project memory on or off (config.json features.evidence_store)
    pause {on}                   Pause updates (config.json evidence_prefs.paused)
    delete {slug}                the project's store and the app's files of it (not while its pass runs)
    live {root | file}           the live engine's block and the notes' `--evidence` arguments of the project at root
                                 (or of the project whose folder holds file)

The rules are the Mac's: on by default (only an explicit false is off, the default is written once so the engine sees
it); a uid is a random UUID stored as `evidence_uid` in projects.json, minted only with the flag on; a pass may start
after a call's notes, 10 minutes after the last folder change, at most once an hour while idle and on power, and on
Update now; never while a call runs; Pause stops all but Update now. A busy engine ran nothing, so it neither counts
as a pass nor clears "Could not update". The engine runs in mode on_demand (LT_EVIDENCE_LIMITS) as on the Mac.

State: `<support>/evidence/app-state.json` {uid: {last_pass, last_change, failed}}; one tick at a time through
`<support>/evidence/app.lock`. Nothing here prints a key or a text of a call.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .. import filelock
from . import FLAG

DEBOUNCE_S = 600
HOURLY_S = 3600
STALE_CALL_S = 6 * 3600
TRIGGERS = ("after_notes", "folder_change", "idle_hourly", "index_now")
LIMITS = {"mode": "on_demand", "extract": True, "topics": "lazy"}
MISSING = "engine_missing"


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or "~/Library/Application Support/LiveTips").expanduser()


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s) -> Optional[_dt.datetime]:
    if not isinstance(s, str) or not s:
        return None
    try:
        t = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def _read_json(p: Path, default):
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _write_json(p: Path, v) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(v, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


# ---------------------------------------------------------------- the flag (EvidenceFlag)

def config_path(sup: Path) -> Path:
    return sup / "config.json"


def flag_on(cfg: dict) -> bool:
    """PB-158: on by default; only an explicit false is off."""
    f = cfg.get("features") if isinstance(cfg, dict) else None
    return not (isinstance(f, dict) and f.get(FLAG) is False)


def apply_default(cfg: dict) -> bool:
    """Writes the default (true) once when the key is missing, so the engine (a missing key is off there) agrees.
    An explicit false is never changed. Returns whether cfg changed."""
    f = cfg.get("features")
    if isinstance(f, dict) and FLAG in f:
        return False
    cfg["features"] = dict(f) if isinstance(f, dict) else {}
    cfg["features"][FLAG] = True
    return True


def load_config(sup: Path, write_default: bool = True) -> dict:
    p = config_path(sup)
    cfg = _read_json(p, {})
    if write_default and apply_default(cfg):
        _write_json(p, cfg)
    return cfg


def set_flag(sup: Path, on: bool) -> dict:
    cfg = _read_json(config_path(sup), {})
    f = cfg.get("features") if isinstance(cfg.get("features"), dict) else {}
    f[FLAG] = bool(on)
    cfg["features"] = f
    _write_json(config_path(sup), cfg)
    return cfg


def set_paused(sup: Path, paused: bool) -> dict:
    """Pause updates (EvidencePrefs.paused in config.json `evidence_prefs`): only Update now runs while paused."""
    cfg = _read_json(config_path(sup), {})
    prefs = dict(cfg["evidence_prefs"]) if isinstance(cfg.get("evidence_prefs"), dict) else {}
    prefs["paused"] = bool(paused)
    cfg["evidence_prefs"] = prefs
    _write_json(config_path(sup), cfg)
    return cfg


# ---------------------------------------------------------------- uids (EvidenceUID)

def projects_path(sup: Path) -> Path:
    return sup / "projects.json"


def mint(reg: dict, make: Callable[[], str] = lambda: str(uuid.uuid4())) -> bool:
    """A uid for every project without one; returns whether the registry changed (the caller saves it)."""
    changed = False
    for p in reg.get("projects") or []:
        if isinstance(p, dict) and not p.get("evidence_uid"):
            p["evidence_uid"] = make()
            changed = True
    return changed


def orphans(store_files: List[str], reg: dict) -> List[str]:
    """`<uid>.sqlite` names no project carries (listed, deleted only after the person confirms)."""
    known = {p.get("evidence_uid") for p in reg.get("projects") or [] if isinstance(p, dict)}
    out = []
    for f in store_files:
        n = os.path.basename(f)
        if n.endswith(".sqlite") and ".corrupt-" not in n:
            u = n[: -len(".sqlite")]
            if u and u not in known:
                out.append(u)
    return sorted(out)


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.expanduser(p or ""))).rstrip("\\/")


def registry(sup: Path, flag: bool) -> dict:
    """projects.json as {"projects", "excluded"}; with the flag on every project gets its uid, saved the way
    livetips_m0.projects saves the registry (nothing is written when no uid was missing)."""
    from .. import projects as PJ
    r = PJ.Registry(sup)
    reg = {"projects": r.projects, "excluded": r.excluded}
    if flag and projects_path(sup).exists() and mint(reg):
        r.save()
    return reg


def by_root(reg: dict, root: str) -> Optional[dict]:
    r = _norm(root)
    for p in reg.get("projects") or []:
        if isinstance(p, dict) and r and _norm(p.get("root") or "") == r:
            return p
    return None


def by_file(reg: dict, file: str) -> Optional[dict]:
    """The project whose folder holds this file (the longest matching root)."""
    f = _norm(file)
    best = None
    for p in reg.get("projects") or []:
        r = _norm((p or {}).get("root") or "") if isinstance(p, dict) else ""
        if r and (f == r or f.startswith(r + os.sep)) and (best is None or len(r) > len(_norm(best.get("root") or ""))):
            best = p
    return best


def by_slug(reg: dict, slug: str) -> Optional[dict]:
    for p in reg.get("projects") or []:
        if isinstance(p, dict) and p.get("slug") == slug:
            return p
    return None


# ---------------------------------------------------------------- live and notes (EvidenceLive)

def live_block(flag: bool, reg: dict, root: str) -> Optional[dict]:
    """What the live engine's config gets so it finds the call's project memory; None with the flag off or no uid."""
    if not flag or not root:
        return None
    p = by_root(reg, root)
    uid = (p or {}).get("evidence_uid")
    return {"features": {FLAG: True}, "evidence": {"uid": uid}} if uid else None


def notes_args(flag: bool, reg: dict, root: str) -> List[str]:
    b = live_block(flag, reg, root)
    return ["--evidence", json.dumps(b, sort_keys=True)] if b else []


def apply_prep(req: dict, sup: Path) -> dict:
    """EvidencePrep.apply for a preparation request: with the flag on and the project's uid, `features` and
    `project.evidence_uid` are set and an `evidence` field the request lacks becomes the default choices; otherwise all
    three are removed, so a request file written with the flag on and sent again later changes nothing."""
    on = flag_on(load_config(sup))
    proj = req.get("project") if isinstance(req.get("project"), dict) else {}
    p = by_root(registry(sup, on), str(proj.get("root") or "")) if on else None
    uid = (p or {}).get("evidence_uid")
    if not uid:
        req.pop("features", None)
        req.pop("evidence", None)
        if "evidence_uid" in proj:
            proj = dict(proj)
            proj.pop("evidence_uid")
            req["project"] = proj
        return req
    f = dict(req["features"]) if isinstance(req.get("features"), dict) else {}
    f[FLAG] = True
    req["features"] = f
    req["project"] = dict(proj, evidence_uid=uid)
    if not isinstance(req.get("evidence"), dict):
        req["evidence"] = {"exclude_paths": [], "exclude_items": []}
    return req


# ---------------------------------------------------------------- call-active.json (CallActive)

def call_active_path(state_file: Path) -> Path:
    return state_file.parent / "call-active.json"


def call_start(state_file: Path, pid: int, now: Optional[_dt.datetime] = None) -> None:
    _write_json(call_active_path(state_file), {"started_at": _iso(now or _now()), "pid": int(pid)})


def call_end(state_file: Path) -> None:
    try:
        call_active_path(state_file).unlink()
    except FileNotFoundError:
        pass


def call_active(state_file: Path, now: Optional[_dt.datetime] = None,
                alive: Callable[[int], bool] = filelock.pid_alive) -> bool:
    """A call runs: the file is there, younger than 6 hours and its pid alive. A stale file is removed here."""
    p = call_active_path(state_file)
    if not p.exists():
        return False
    v = _read_json(p, {})
    t = _parse(v.get("started_at"))
    pid = v.get("pid")
    stale = t is None or ((now or _now()) - t).total_seconds() > STALE_CALL_S or not (isinstance(pid, int) and alive(pid))
    if stale:
        call_end(state_file)
        return False
    return True


# ---------------------------------------------------------------- the schedule (EvidenceSchedule)

def counts_as_pass(out: dict) -> bool:
    """A busy engine (its worker or project lock held) or a missing one ran nothing."""
    return out.get("status") not in ("busy", MISSING)


def failed_after(out: dict, was: bool) -> bool:
    if out.get("ok") is True:
        return False
    return True if counts_as_pass(out) else was


def should_run(trigger: str, now: _dt.datetime, last_pass: Optional[_dt.datetime], last_change: Optional[_dt.datetime],
               call: bool, idle: bool, on_power: bool, paused: bool) -> bool:
    if call:
        return False
    if trigger == "index_now":
        return True
    if paused:
        return False
    if trigger == "after_notes":
        return True
    if trigger == "folder_change":
        return last_change is not None and (now - last_change).total_seconds() >= DEBOUNCE_S
    if trigger == "idle_hourly":
        return idle and on_power and (last_pass is None or (now - last_pass).total_seconds() >= HOURLY_S)
    return False


SKIP_DIRS = {".work", ".git", "video", "__pycache__", "node_modules"}


def newest_change(root: str, since: Optional[_dt.datetime], limit: int = 20000) -> Optional[_dt.datetime]:
    """The newest file time under root after `since` (None when nothing changed): the Windows stand-in for the Mac's
    FSEvents watcher, run on the 10-minute folder_change tick. Work folders and videos are skipped; at most `limit`
    files are looked at."""
    best = None
    seen = 0
    floor = since.timestamp() if since else 0.0
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        for f in files:
            seen += 1
            if seen > limit:
                return best
            try:
                m = os.stat(os.path.join(d, f)).st_mtime
            except OSError:
                continue
            if m > floor and (best is None or m > best.timestamp()):
                best = _dt.datetime.fromtimestamp(m, _dt.timezone.utc)
    return best


# ---------------------------------------------------------------- running the engine

def state_path(sup: Path) -> Path:
    return sup / "evidence" / "app-state.json"


def engine_env(sup: Path, ai_state: Path, uid: str, base: Optional[dict] = None) -> dict:
    """The environment of one engine run (EvidenceCommand.env): the store under the support folder, the state file for
    call-active.json, the project uid, the on_demand limits; LT_EVIDENCE is for tests only."""
    e = dict(base if base is not None else os.environ)
    e.update(LT_SUPPORT_DIR=str(sup), LT_AI_STATE=str(ai_state), LT_PROJECT_UID=uid,
             LT_EVIDENCE_LIMITS=json.dumps(LIMITS, sort_keys=True), PYTHONDONTWRITEBYTECODE="1")
    e.pop("LT_EVIDENCE", None)
    return e


def base_args(cmd: str, p: dict, sup: Path) -> List[str]:
    return ["-m", "livetips_m0.evidence", cmd, "--project-uid", p["evidence_uid"], "--root", p.get("root") or "",
            "--slug", p.get("slug") or "", "--config", str(config_path(sup))]


def pass_args(p: dict, sup: Path, hidden=(), revoked=(), web_dirs=()) -> List[str]:
    j = lambda v: json.dumps(list(v), sort_keys=True)  # noqa: E731
    return base_args("pass", p, sup) + ["--hidden-calls", j(hidden), "--revoked", j(revoked), "--web-dirs", j(web_dirs),
                                        "--progress"]


def run_engine(args: List[str], env: dict, on_line: Callable[[dict], None] = lambda _: None,
               python: str = sys.executable, cwd: Optional[str] = None) -> dict:
    """One engine process; its JSON lines go to on_line, the last one is the answer. A missing program is MISSING."""
    try:
        pr = subprocess.Popen([python] + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              env=env, cwd=cwd or str(Path(__file__).resolve().parents[2]), text=True, encoding="utf-8")
    except OSError:
        return {"ok": False, "status": MISSING}
    last: dict = {}
    assert pr.stdout is not None
    for line in pr.stdout:
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict):
            on_line(v)
            last = v
    pr.wait()
    return last or {"ok": False, "status": "failed", "code": pr.returncode}


class App:
    def __init__(self, sup: Optional[Path] = None, ai_state: Optional[Path] = None,
                 run: Callable[..., dict] = run_engine, now: Callable[[], _dt.datetime] = _now,
                 alive: Callable[[int], bool] = filelock.pid_alive, emit: Callable[[dict], None] = lambda _: None):
        self.sup = sup or support()
        self.ai_state = ai_state or Path(os.environ.get("LT_AI_STATE") or (self.sup / "state" / "ai-state.json"))
        self.run, self.now, self.alive, self.emit = run, now, alive, emit

    # state
    def _state(self) -> dict:
        return _read_json(state_path(self.sup), {})

    def _save(self, st: dict) -> None:
        _write_json(state_path(self.sup), st)

    def _cfg(self) -> dict:
        return load_config(self.sup)

    def paused(self, cfg: dict) -> bool:
        prefs = cfg.get("evidence_prefs") if isinstance(cfg.get("evidence_prefs"), dict) else {}
        return bool(prefs.get("paused"))

    # ops
    def status(self) -> dict:
        cfg = self._cfg()
        on = flag_on(cfg)
        reg = registry(self.sup, on)
        st = self._state()
        rows = []
        excluded = set(reg.get("excluded") or [])
        for p in reg.get("projects") or []:
            if not isinstance(p, dict) or p.get("slug") in excluded:
                continue
            uid = p.get("evidence_uid") or ""
            row = {"slug": p.get("slug"), "name": p.get("name"), "uid": uid,
                   "last_pass": (st.get(uid) or {}).get("last_pass"), "failed": bool((st.get(uid) or {}).get("failed"))}
            if on and uid and (self.sup / "evidence" / f"{uid}.sqlite").exists():
                s = self.run(base_args("status", p, self.sup), engine_env(self.sup, self.ai_state, uid))
                row["store"] = {k: s.get(k) for k in ("ok", "sources", "revisions", "entities", "claims", "last_pass",
                                                      "pending_extraction", "coverage", "today", "error") if k in s}
            rows.append(row)
        files = [str(f) for f in (self.sup / "evidence").glob("*.sqlite")] if (self.sup / "evidence").is_dir() else []
        return {"ok": True, "on": on, "paused": self.paused(cfg), "projects": rows, "orphans": orphans(files, reg),
                "call_active": call_active(self.ai_state, self.now(), self.alive)}

    def changed(self, root: str) -> dict:
        cfg = self._cfg()
        if not flag_on(cfg):
            return {"ok": True, "status": "off"}
        p = by_root(registry(self.sup, True), root)
        if not p:
            return {"ok": True, "status": "not a project"}
        st = self._state()
        st.setdefault(p["evidence_uid"], {})["last_change"] = _iso(self.now())
        self._save(st)
        return {"ok": True, "status": "noted", "slug": p.get("slug")}

    def tick(self, trigger: str, slug: str = "", idle: bool = False, on_power: bool = True) -> dict:
        if trigger not in TRIGGERS:
            return {"ok": False, "error": f"unknown trigger {trigger}"}
        cfg = self._cfg()
        if not flag_on(cfg):
            return {"ok": True, "status": "off", "ran": []}
        reg = registry(self.sup, True)
        with filelock.locked(self.sup / "evidence" / "app.lock", timeout=0) as h:
            if h is None:
                return {"ok": True, "status": "busy", "ran": []}
            return self._tick(reg, cfg, trigger, slug, idle, on_power)

    def _tick(self, reg: dict, cfg: dict, trigger: str, slug: str, idle: bool, on_power: bool) -> dict:
        ran = []
        excluded = set(reg.get("excluded") or [])
        for p in reg.get("projects") or []:
            if not isinstance(p, dict) or p.get("slug") in excluded or not p.get("evidence_uid"):
                continue
            if slug and p.get("slug") != slug:
                continue
            uid = p["evidence_uid"]
            st = self._state()
            e = st.get(uid) or {}
            now = self.now()
            if trigger == "folder_change" and not e.get("last_change") and e.get("last_pass") and p.get("root"):
                t = newest_change(p["root"], _parse(e.get("last_pass")))
                if t is not None:
                    e["last_change"] = _iso(min(t, now))
                    st[uid] = e
                    self._save(st)
            if not should_run(trigger, now, _parse(e.get("last_pass")), _parse(e.get("last_change")),
                              call_active(self.ai_state, now, self.alive), idle, on_power, self.paused(cfg)):
                continue
            s = p.get("slug")
            out = self.run(pass_args(p, self.sup), engine_env(self.sup, self.ai_state, uid),
                           lambda v, s=s: self.emit({"progress": v["progress"], "slug": s}) if "progress" in v else None)
            st = self._state()
            e = st.setdefault(uid, {})
            if counts_as_pass(out):
                e["last_pass"] = _iso(self.now())
                if trigger == "folder_change":
                    e.pop("last_change", None)
            e["failed"] = failed_after(out, bool(e.get("failed")))
            self._save(st)
            ran.append({"slug": s, "status": out.get("status"), "ok": bool(out.get("ok"))})
        return {"ok": True, "status": "done", "ran": ran}

    def delete(self, slug: str) -> dict:
        cfg = self._cfg()
        reg = registry(self.sup, flag_on(cfg))
        p = by_slug(reg, slug)
        if not p or not p.get("evidence_uid"):
            return {"ok": False, "error": "no such project"}
        uid = p["evidence_uid"]
        with filelock.locked(self.sup / "evidence" / "app.lock", timeout=0) as h:
            if h is None:
                return {"ok": False, "status": "busy", "error": "a pass runs"}
            out = self.run(base_args("delete", p, self.sup), engine_env(self.sup, self.ai_state, uid))
        if out.get("ok"):
            st = self._state()
            st.pop(uid, None)
            self._save(st)
            for f in (self.sup / "evidence").glob(f"{uid}.app-*"):
                f.unlink(missing_ok=True)
        return out

    def live(self, root: str = "", file: str = "") -> dict:
        """The live engine's block and the notes' arguments of the project at root, or of the one holding file."""
        on = flag_on(self._cfg())
        reg = registry(self.sup, on)
        if not root and file:
            root = ((by_file(reg, file) or {}).get("root") or "")
        if not root and file:                        # G8 (M2): a call in the temporary workspace, as project(ofDir:)
            from .. import workspace_m2
            root = str((workspace_m2.of_path(self.sup, file) or {}).get("root") or "")
        return {"ok": True, "block": live_block(on, reg, root), "notes_args": notes_args(on, reg, root)}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    op = argv[0] if argv else ""
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        req = json.loads(raw) if raw.strip() else {}
    except ValueError:
        req = {}

    def emit(v: dict) -> None:
        print(json.dumps(v, ensure_ascii=False), flush=True)

    app = App(emit=emit)
    if op == "status":
        out = app.status()
    elif op == "tick":
        out = app.tick(str(req.get("trigger") or ""), str(req.get("slug") or ""), bool(req.get("idle")),
                       req.get("on_power") is not False)
    elif op == "changed":
        out = app.changed(str(req.get("root") or ""))
    elif op == "call_start":
        call_start(app.ai_state, int(req.get("pid") or os.getppid()))
        out = {"ok": True}
    elif op == "call_end":
        call_end(app.ai_state)
        out = {"ok": True}
    elif op == "flag":
        set_flag(app.sup, bool(req.get("on")))
        out = {"ok": True, "on": bool(req.get("on"))}
    elif op == "pause":
        set_paused(app.sup, bool(req.get("on")))
        out = {"ok": True, "paused": bool(req.get("on"))}
    elif op == "delete":
        out = app.delete(str(req.get("slug") or ""))
    elif op == "live":
        out = app.live(str(req.get("root") or ""), str(req.get("file") or ""))
    else:
        out = {"ok": False, "error": f"unknown op {op!r}"}
    emit(out)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
