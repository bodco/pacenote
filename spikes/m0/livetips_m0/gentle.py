"""PB-166 (owner, 02.12): project memory runs gently (rules/index.yaml > gentle).

The embedding server and every index pass take the background band of macOS and low-priority disk IO, work in small
batches with a pause after each, wait while the Mac is under load and while the app holds them (a call, a preparation,
a Meeting Sheet build; battery stops lt index, project memory keeps its battery rule from before). Slower is fine;
the PM must not feel it.

  load(rules_dir=None) -> dict              the gentle table, defaults where the rules folder lacks a key
  apply_priority(nice, background, io)     this process: nice (one way), background band and IO policy (both ways)
  load_high(per_core, ...) -> bool         1-minute load average per core above the threshold
  hold_active(path) -> bool                 the app's hold file exists, is fresh and its writer is alive
  Pacer(cfg, hold_path).go() -> bool        before every batch of an evidence pass: the pause, then stop on hold or load
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

RULES_DIR = Path(__file__).resolve().parents[3] / "rules"

DEFAULTS: dict = {
    "embed_server": {"threads": 2, "inter_op_threads": 1, "spinning": False, "tokenizer_threads": 1,
                     "background": True, "io_throttle": True, "nice": 0,
                     "interactive_when": ["call", "preparation", "meeting_sheet"]},
    "pass": {"batch": 8, "pause_s": 1.0, "nice": 10, "background": True, "io_throttle": True},
    "yield": {"load_per_core": 0.6, "resume_load_per_core": 0.4, "check_s": 5, "max_wait_s": 1800},
    "hold_when": ["call", "preparation", "meeting_sheet", "battery"],
    "hold_file": "index-hold.json",
    "budget": {"main_thread_stall_ms": 250, "app_cpu_pct": 15, "log_every_s": 60},
}

# <sys/resource.h> on macOS: setpriority(PRIO_DARWIN_PROCESS) and setiopolicy_np
PRIO_DARWIN_PROCESS = 4
PRIO_DARWIN_BG = 0x1000
IOPOL_TYPE_DISK = 0
IOPOL_SCOPE_PROCESS = 0
IOPOL_DEFAULT = 0
IOPOL_THROTTLE = 3
HOLD_STALE_S = 6 * 3600


def load(rules_dir: Optional[Path] = None) -> dict:
    """rules/index.yaml > gentle over DEFAULTS (a missing file, key or yaml module keeps the default)."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    try:
        import yaml
        doc = yaml.safe_load((Path(rules_dir or RULES_DIR) / "index.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return out
    g = doc.get("gentle") if isinstance(doc, dict) else None
    if not isinstance(g, dict):
        return out
    for k, v in g.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    return out


def _libc():
    if sys.platform != "darwin":
        return None
    try:
        return ctypes.CDLL(ctypes.util.find_library("c") or "libc.dylib", use_errno=True)
    except OSError:
        return None


def set_band(background: bool, io_throttle: bool = True, libc=None) -> dict:
    """The macOS background band and the disk IO policy of this process, on or off (both reversible)."""
    c = libc if libc is not None else _libc()
    done = {"background": None, "io_throttle": None}
    if c is None:
        return done
    done["background"] = c.setpriority(PRIO_DARWIN_PROCESS, 0, PRIO_DARWIN_BG if background else 0) == 0
    done["io_throttle"] = c.setiopolicy_np(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS,
                                           IOPOL_THROTTLE if (background and io_throttle) else IOPOL_DEFAULT) == 0
    return done


def apply_priority(nice: int = 0, background: bool = True, io_throttle: bool = True, libc=None) -> dict:
    """Lowers this process: nice up to `nice` (a process started under `nice -n 10` is not lowered twice; nice cannot
    be undone without root), then the band and the IO policy."""
    done = {"nice": 0}
    try:
        cur = os.nice(0)
        done["nice"] = os.nice(int(nice) - cur) if nice and int(nice) > cur else cur
    except OSError:
        pass
    done.update(set_band(background, io_throttle, libc=libc))
    return done


def load_high(per_core: float, load1: Optional[float] = None, cores: Optional[int] = None) -> bool:
    if per_core is None or per_core <= 0:
        return False
    try:
        la = os.getloadavg()[0] if load1 is None else float(load1)
    except OSError:
        return False
    return la / max(1, int(cores or os.cpu_count() or 1)) > float(per_core)


def hold_active(path, now: Optional[float] = None) -> bool:
    """The app writes the hold file while a call, a preparation or a Meeting Sheet build holds project memory (battery
    is never written). Older than 6 hours or with a dead writer: stale (same rule as call-active.json)."""
    if not path:
        return False
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return False
    if (now if now is not None else time.time()) - st.st_mtime > HOLD_STALE_S:
        return False
    try:
        pid = int(json.loads(p.read_text(encoding="utf-8") or "{}").get("pid") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        pid = 0
    if pid > 0:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
    return True


class Pacer:
    """Paces the embedding of an evidence pass: call go() before every batch. It pauses after each batch (not before
    the first) and says False while the app holds project memory or the Mac is under load: the caller then stops and
    keeps what it has (the rest stays NULL, embed_missing catches up on a later pass). It never sleeps through a hold:
    the pass holds the worker and project locks, and maybe an open SQLite write."""

    def __init__(self, cfg: Optional[dict] = None, hold_path=None, sleep: Callable[[float], None] = time.sleep,
                 load_high_fn: Optional[Callable[[float], bool]] = None):
        g = cfg or DEFAULTS
        self.pause_s = float((g.get("pass") or {}).get("pause_s", 1.0))
        self.per_core = float((g.get("yield") or {}).get("load_per_core", 0.6))
        self.hold_path = hold_path
        self.sleep = sleep
        self.load_high = load_high_fn or (lambda per_core: load_high(per_core))
        self.started = False
        self.stopped = ""                            # "hold" or "load" once go() said False

    def go(self) -> bool:
        if self.started and self.pause_s > 0:
            self.sleep(self.pause_s)
        self.started = True
        if hold_active(self.hold_path):              # a call, a preparation or a Meeting Sheet build
            self.stopped = "hold"
        elif self.load_high(self.per_core):
            self.stopped = "load"
        return not self.stopped
