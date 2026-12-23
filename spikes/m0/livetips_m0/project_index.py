"""The project index behind Ask for a thin shell (Windows parity C6, B16): the Mac's IndexService and IndexRetry
(PB-191) in the core, so the Windows shell only starts this one-shot.

    python -m livetips_m0.project_index <op>      one JSON object on stdin, one JSON line on stdout

ops:
    status {root}                       whether the project has an index (<support>/index/<key>) and its retry state
    run {root, lt: [python, lt], components?, reset?}
                                        `lt index <root>` (incremental) unless a call runs or the retry rule says wait
    lt {root, lt}                       the `--lt` arguments Ask passes to livetips_m0.memory: only when the index exists

The rules are the Mac's: never during a call (call-active.json next to ai-state.json); a run that fails with the same
error waits 30 s, 1 min and 5 min, then stops until the installed components change (`components`, a key the shell
gives) or the PM asks again (`reset`, Reindex); a different error starts the count again. The index lives under
<support>/index/<key> (recorder/src/semantic.py index_key, pinned here), never in the project folder.
State: <support>/state/index-retry.json {root: {signature, failures, next_at, components}}.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Callable, List, Optional

from .evidence import app as EVA

DELAYS = (30, 60, 300)


def support() -> Path:
    return EVA.support()


def index_key(root) -> str:
    """semantic.index_key: `<safe folder name>-<12 hex of sha256(real path, NFC)>`."""
    real = unicodedata.normalize("NFC", os.path.realpath(os.path.expanduser(str(root))))
    digest = hashlib.sha256(real.encode("utf-8")).hexdigest()[:12]
    base = unicodedata.normalize("NFC", os.path.basename(real.rstrip("/")))
    safe = "".join(c if (c.isascii() and (c.isalnum() or c in "._-")) else "_" for c in base).lstrip(".")[:40]
    return f"{safe or 'project'}-{digest}"


def index_dir(root, sup: Optional[Path] = None) -> Path:
    base = os.environ.get("LT_INDEX_DIR")
    return (Path(base).expanduser() if base else (sup or support()) / "index") / index_key(root)


def has_index(root, sup: Optional[Path] = None) -> bool:
    d = index_dir(root, sup)
    return d.is_dir() and any(d.iterdir())


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- IndexRetry

def verdict(st: dict, root: str, components: str, now: _dt.datetime) -> dict:
    """run, wait {until} or stopped. A changed components key lifts a stop and clears the wait."""
    s = st.get(root)
    if not isinstance(s, dict):
        return {"verdict": "run"}
    if s.get("components") != components:
        st.pop(root, None)
        return {"verdict": "run"}
    if int(s.get("failures") or 0) > len(DELAYS):
        return {"verdict": "stopped", "signature": s.get("signature")}
    nxt = EVA._parse(s.get("next_at"))
    if nxt is None or now >= nxt:
        return {"verdict": "run"}
    return {"verdict": "wait", "until": s.get("next_at")}


def failed(st: dict, root: str, signature: Optional[str], components: str, now: _dt.datetime) -> Optional[str]:
    """A run failed with `signature` (its last error line): the one log line for the new state, None when already
    stopped. No line captured counts as the error before."""
    s = st.get(root) if isinstance(st.get(root), dict) else None
    sig = signature or (s or {}).get("signature") or "unknown error"
    if s is None or s.get("signature") != sig or s.get("components") != components:
        s = {"signature": sig, "failures": 0, "next_at": _iso(now), "components": components}
    if s["failures"] > len(DELAYS):
        return None
    s["failures"] += 1
    if s["failures"] > len(DELAYS):
        st[root] = s
        return f"index stopped after {len(DELAYS) + 1} failures with the same error, waits for a component change: {sig}"
    wait = DELAYS[s["failures"] - 1]
    s["next_at"] = _iso(now + _dt.timedelta(seconds=wait))
    st[root] = s
    return f"index failed ({s['failures']}), next try in {wait} s: {sig}"


def last_error_line(text: str) -> Optional[str]:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    for x in reversed(lines):
        if not x.startswith("[") and not x.startswith("  ["):
            return x[:300]
    return lines[-1][:300] if lines else None


def run_lt(args: List[str], timeout: float = 3600.0) -> dict:
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except OSError as e:
        return {"code": -1, "out": str(e)}
    except subprocess.TimeoutExpired:
        return {"code": -2, "out": "the index run took too long"}
    return {"code": r.returncode, "out": (r.stdout or "") + "\n" + (r.stderr or "")}


class Index:
    def __init__(self, sup: Optional[Path] = None, ai_state: Optional[Path] = None,
                 run: Callable[[List[str]], dict] = run_lt, now: Callable[[], _dt.datetime] = EVA._now,
                 alive=None):
        self.sup = sup or support()
        self.ai_state = ai_state or Path(os.environ.get("LT_AI_STATE") or (self.sup / "state" / "ai-state.json"))
        self.run, self.now = run, now
        self.alive = alive or EVA.filelock.pid_alive

    def _path(self) -> Path:
        return self.sup / "state" / "index-retry.json"

    def _state(self) -> dict:
        return EVA._read_json(self._path(), {})

    def status(self, root: str) -> dict:
        st = self._state()
        return {"ok": True, "root": root, "index": has_index(root, self.sup), "retry": st.get(root) or None}

    def lt_args(self, root: str, lt: List[str]) -> dict:
        ok = bool(root) and len(lt) == 2 and all(lt) and Path(lt[1]).exists() and has_index(root, self.sup)
        return {"ok": True, "args": ["--lt", lt[0], lt[1]] if ok else []}

    def index(self, root: str, lt: List[str], components: str = "", reset: bool = False) -> dict:
        if not root or not Path(root).is_dir():
            return {"ok": False, "status": "no_folder"}
        if len(lt) != 2 or not all(lt) or not Path(lt[1]).exists():
            return {"ok": False, "status": "no_lt"}
        if EVA.call_active(self.ai_state, self.now(), self.alive):
            return {"ok": True, "status": "call"}
        st = self._state()
        if reset:
            st.pop(root, None)
        v = verdict(st, root, components, self.now())
        EVA._write_json(self._path(), st)
        if v["verdict"] != "run":
            return {"ok": True, "status": v["verdict"], **{k: v[k] for k in ("until", "signature") if k in v}}
        out = self.run([lt[0], lt[1], "index", root])
        st = self._state()
        if out.get("code") == 0:
            st.pop(root, None)
            EVA._write_json(self._path(), st)
            return {"ok": True, "status": "done", "index": has_index(root, self.sup)}
        line = failed(st, root, last_error_line(out.get("out") or ""), components, self.now())
        EVA._write_json(self._path(), st)
        return {"ok": False, "status": "failed", "log": line, "retry": st.get(root)}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    op = argv[0] if argv else ""
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    try:
        req = json.loads(raw) if raw.strip() else {}
    except ValueError:
        req = {}
    ix = Index()
    root = str(req.get("root") or "")
    lt = [str(x) for x in req.get("lt") or []]
    if op == "status":
        out = ix.status(root)
    elif op == "run":
        out = ix.index(root, lt, str(req.get("components") or ""), bool(req.get("reset")))
    elif op == "lt":
        out = ix.lt_args(root, lt)
    else:
        out = {"ok": False, "error": f"unknown op {op!r}"}
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
