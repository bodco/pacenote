"""The Notion local copy (mirror) for the Windows client (parity F3), in the core.

The Mac (PB-167, NotionMirror.swift and LiveTipsCore/NotionMirrorBuiltin.swift) runs the bundled notion-mirror/mirror.py
itself, with its config, state and logs in the app's own folder and the Notion connection the app already has, every
2 hours from 7:00 to 21:59, at background priority and never while a call or a preparation runs. Windows does the same
from the shell's timer: these are the same rules and the run, so the shell only asks "tick" every 10 minutes.

Pacenote mode only (INT5): the config's "pacenote" section names Pacenote's root page and the databases chosen in
Settings; the copy goes to <work>/_notion/ (the work folder of projects.default_folder, ~/work or ~/Pacenote Projects).
Taking over a mirror the person already ran by hand is a Mac thing (its launchd job); Windows never had one.

The Notion token comes in NOTION_TOKEN of this process only (the shell reads it from Credential Manager) and goes to
the mirror child in its environment; it is never written, printed or logged.

    python -m livetips_m0.notion_mirror status --data <dir>
    python -m livetips_m0.notion_mirror setup  --data <dir>         stdin {"section"}    (discover, then a full run)
    python -m livetips_m0.notion_mirror run    --data <dir> [--full] stdin {"section"}
    python -m livetips_m0.notion_mirror tick   --data <dir> [--busy] stdin {"section"}   (runs when due; without
                                                    NOTION_TOKEN it only answers {"due": true} and the shell runs "run")
    python -m livetips_m0.notion_mirror off    --data <dir>          (the schedule stops; the copy stays)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

from . import projects

FOLDER = "notion-mirror"
LAST_RUN = "last-run.json"
MANAGED_BY = "live-tips"
EVERY_S = 2 * 3600
HOURS = range(7, 22)
LOCKED_LINE = "another run is in progress"
NO_SCRIPT = "notion-mirror script missing from the app"
CANNOT_START = "could not start the mirror: "
RUN_TIMEOUT_S = 3 * 3600


# ---------------------------------------------------------------- pure rules (NotionMirrorBuiltin)

def due(now: float, last_finished: Optional[float], hour: int) -> bool:
    if hour not in HOURS:
        return False
    if last_finished is None:
        return True
    return now - last_finished >= EVERY_S or now < last_finished


def section(root: Optional[str], meetings: str = "", tasks: str = "", decisions: str = "", risks: str = "") -> dict:
    """NotionMirrorPacenote.section: Pacenote's root page and the chosen databases (empty ones left out)."""
    dbs = {k: v.strip() for k, v in (("meetings", meetings), ("tasks", tasks), ("decisions", decisions),
                                      ("risks", risks)) if (v or "").strip()}
    o: dict = {"databases": dbs}
    if root:
        o["root_page_id"] = root
    return o


def parse_status(text: str) -> dict:
    """MirrorStatus.parse of MIRROR_STATUS.md: result, last_run_utc (epoch seconds), pages, mode, errors."""
    kv, errors = {}, []
    for raw in (text or "").split("\n"):
        line = raw.strip()
        if not line.startswith("- ") or ":" not in line:
            continue
        k, v = line[2:].split(":", 1)
        k, v = k.strip(), v.strip()
        kv[k] = v
        if k == "error":
            errors.append(v)
    t = None
    if kv.get("last_run_utc"):
        try:
            t = dt.datetime.fromisoformat(kv["last_run_utc"].replace("Z", "+00:00")).timestamp()
        except ValueError:
            t = None
    pages = int(kv["pages_in_mirror"]) if kv.get("pages_in_mirror", "").isdigit() else None
    return {"result": kv.get("result", ""), "last_run_utc": t, "pages": pages, "mode": kv.get("mode", ""), "errors": errors}


def outcome(code: int, output: str, status: dict, started: float, finished: float) -> dict:
    """NotionMirrorBuiltin.outcome: what a finished run means. A status older than the run belongs to an earlier one."""
    if LOCKED_LINE in (output or ""):
        return {"result": "SKIPPED", "finished_at": finished, "errors": [], "mode": ""}
    t = status.get("last_run_utc")
    if t is not None and t >= started - 5:
        r = (status.get("result") or "").upper()
        res = "PARTIAL" if r.startswith("PARTIAL") else ("OK" if r == "OK" else "FAILED")
        if res == "OK" and code != 0:
            res = "FAILED"
        o = {"result": res, "finished_at": finished, "errors": status.get("errors") or [], "mode": status.get("mode") or ""}
        if status.get("pages") is not None:
            o["pages"] = status["pages"]
        return o
    lines = [x.strip() for x in (output or "").split("\n") if x.strip()]
    return {"result": "FAILED", "finished_at": finished, "errors": [lines[-1][:300] if lines else f"exit {code}"], "mode": ""}


def health(last: Optional[dict], now: float) -> str:
    """ok, partial, failed, skipped, stale (OK but older than 24 h), none (never ran)."""
    if not last:
        return "none"
    r = str(last.get("result") or "").upper()
    if r == "OK":
        t = last.get("finished_at")
        return "failed" if t is None else ("stale" if now - t > 24 * 3600 else "ok")
    if r.startswith("PARTIAL"):
        return "partial"
    return "skipped" if r == "SKIPPED" else "failed"


def plain(raw: str) -> dict:
    """NotionMirrorBuiltin.plain: one error line as an i18n key with its arguments (the raw line stays in the log)."""
    m = raw.lower()
    head = raw.split(":", 1)[0]
    db = head.split(" ")[0] if head else head

    def code(c):
        return f"http {c}" in m
    if raw.startswith(NO_SCRIPT):
        return {"key": "nm.noMirror", "args": {}}
    if raw.startswith(CANNOT_START):
        return {"key": "nmb.err.start", "args": {"text": raw[len(CANNOT_START):][:160]}}
    if "no notion token" in m:
        return {"key": "nmb.err.noToken", "args": {}}
    if code("401"):
        return {"key": "nmb.err.auth", "args": {}}
    if code("403") or code("404") or "no projects database visible" in m:
        return {"key": "nmb.err.noAccess", "args": {"db": "projects" if "no projects database" in m else db}}
    if code("429"):
        return {"key": "nmb.err.rate", "args": {}}
    if any(f"http 5{a}{b}" in m for a in "0123456789" for b in "0123456789"):
        return {"key": "nmb.err.notion", "args": {}}
    if code("0") or "urlopen error" in m or "timed out" in m or "getaddrinfo failed" in m or "nodename nor servname" in m:
        return {"key": "nmb.err.offline", "args": {}}
    if any(w in m for w in ("write failed", "permission denied", "access is denied", "no space left", "read-only file system")):
        return {"key": "nmb.err.disk", "args": {}}
    if "path collision" in m:
        return {"key": "nmb.err.collision", "args": {"db": db}}
    if "config.json missing" in m:
        return {"key": "nmb.err.config", "args": {}}
    return {"key": "nmb.err.other", "args": {"text": raw[:160]}}


def plain_errors(raw: List[str], limit: int = 3) -> List[dict]:
    out: List[dict] = []
    for r in raw:
        p = plain(r)
        if p not in out:
            out.append(p)
        if len(out) == limit:
            break
    return out


# ---------------------------------------------------------------- files

def home_dir(data) -> Path:
    return Path(data) / FOLDER


def config_path(data) -> Path:
    return home_dir(data) / "mirror.config.json"


def script_path() -> Path:
    """notion-mirror/mirror.py at the core's root: the repo, or the copy stage-core.mjs puts next to the core."""
    return Path(__file__).resolve().parents[3] / "notion-mirror" / "mirror.py"


def work_root(data, home=None) -> str:
    return str(projects.default_folder(projects.work_root(data), home or str(Path.home())).get("root") or "")


def _read(p: Path) -> Optional[dict]:
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
        return o if isinstance(o, dict) else None
    except (OSError, ValueError):
        return None


def _write(p: Path, o: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(o, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


def last_run(data) -> Optional[dict]:
    return _read(home_dir(data) / LAST_RUN)


def write_config(data, sec: dict, work: str) -> dict:
    """The built-in config: the example's options, what an earlier run found (--discover), the current "pacenote"
    section and the work folder; never a secrets file (the token comes from the app)."""
    ex = _read(script_path().parent / "mirror.config.example.json") or {}
    cfg = dict(ex)
    cfg.update(_read(config_path(data)) or {})
    cfg.update({"work_root": work, "secrets_file": "", "token_env": "NOTION_TOKEN", "managed_by": MANAGED_BY,
                "pacenote": sec, "configs_dir": cfg.get("configs_dir") if cfg.get("configs_dir") and
                not str(cfg.get("configs_dir")).startswith("/Users/you") else ""})
    _write(config_path(data), cfg)
    return cfg


def _priority_flags() -> int:
    if os.name == "nt":
        return 0x00004000 | 0x08000000      # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
    return 0


def launch(data, args: List[str], env: dict, python: str = sys.executable, runner=subprocess.run,
           clock=time.time) -> dict:
    """One run of mirror.py: output to a file (a full run prints a lot), the outcome in last-run.json."""
    d = home_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    script = script_path()
    started = clock()
    discover = args[:1] == ["--discover"]
    out_p = d / ("discover.out" if discover else "run.out")
    if not script.is_file():
        last = {"result": "FAILED", "finished_at": started, "errors": [NO_SCRIPT], "mode": ""}
        _write(d / LAST_RUN, last)
        return last
    child_env = {k: v for k, v in env.items() if k not in ("PN_GOOGLE",)}
    child_env["NOTION_MIRROR_CONFIG"] = str(config_path(data))
    child_env["PYTHONIOENCODING"] = "utf-8"
    try:
        with open(out_p, "w", encoding="utf-8", newline="") as fh:
            r = runner([python, str(script)] + args, cwd=str(d), env=child_env, stdout=fh, stderr=subprocess.STDOUT,
                       timeout=RUN_TIMEOUT_S, creationflags=_priority_flags())
        code = r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        last = {"result": "FAILED", "finished_at": clock(), "errors": [CANNOT_START + str(e)[:200]], "mode": ""}
        _write(d / LAST_RUN, last)
        return last
    output = out_p.read_text(encoding="utf-8", errors="replace") if out_p.exists() else ""
    if discover:
        return {"result": "OK" if code == 0 else "FAILED", "output": "\n".join(output.splitlines()[-6:])}
    cfg = _read(config_path(data)) or {}
    st_p = Path(cfg.get("work_root") or "") / "_notion" / "MIRROR_STATUS.md"
    status = parse_status(st_p.read_text(encoding="utf-8", errors="replace")) if st_p.is_file() else {}
    last = outcome(code, output, status, started, clock())
    _write(d / LAST_RUN, last)
    return last


def view(data, now: Optional[float] = None) -> dict:
    cfg = _read(config_path(data))
    last = last_run(data)
    on = bool(cfg) and not (cfg or {}).get("off")
    work = (cfg or {}).get("work_root") or ""
    return {"set_up": bool(cfg), "on": on, "folder": str(Path(work) / "_notion") if work else "",
            "last": last, "health": health(last, now or time.time()),
            "errors": plain_errors((last or {}).get("errors") or [])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.notion_mirror")
    ap.add_argument("cmd", choices=["status", "setup", "run", "tick", "off"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--busy", action="store_true")
    a = ap.parse_args(argv)

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)
    if a.cmd == "status":
        say(view(a.data))
        return 0
    if a.cmd == "off":
        cfg = _read(config_path(a.data))
        if cfg:
            cfg["off"] = True
            _write(config_path(a.data), cfg)
        say(view(a.data))
        return 0
    req = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
    env = dict(os.environ)
    token = env.get("NOTION_TOKEN", "")
    os.environ.pop("NOTION_TOKEN", None)
    if a.cmd == "tick":
        cfg = _read(config_path(a.data))
        last = last_run(a.data) or {}
        now = time.time()
        if not cfg or cfg.get("off") or a.busy or not due(now, last.get("finished_at"), dt.datetime.now().hour):
            say({"ran": False, **view(a.data)})
            return 0
        if not token:                    # due: the shell fetches a token and asks for "run"
            say({"ran": False, "due": True, **view(a.data)})
            return 0
    if not token:
        last = {"result": "FAILED", "finished_at": time.time(), "errors": ["no Notion token"], "mode": ""}
        _write(home_dir(a.data) / LAST_RUN, last)
        say({"ran": False, **view(a.data)})
        return 0
    work = work_root(a.data)
    if not work:
        say({"ran": False, "error": "no_work_folder", **view(a.data)})
        return 0
    cfg = write_config(a.data, req.get("section") or {}, work)
    if a.cmd == "setup":
        cfg.pop("off", None)
        _write(config_path(a.data), cfg)
        found = launch(a.data, ["--discover"], env)
        if found.get("result") != "OK":
            say({"ran": False, "error": "discover", "output": found.get("output", ""), **view(a.data)})
            return 0
        launch(a.data, ["--full"], env)
    else:
        launch(a.data, ["--full"] if a.full else [], env)
    from .evidence import app as EVA                  # B16: pages the mirror lost join the projects' revoked lists
    EVA.after("mirror_finished")
    say({"ran": True, **view(a.data)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
