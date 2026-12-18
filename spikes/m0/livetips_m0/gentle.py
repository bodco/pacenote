"""PB-166 (owner, 02.12): project memory runs gently (rules/index.yaml > gentle).

The embedding server and every index pass take the background band of macOS and low-priority disk IO, work in small
batches with a pause after each, wait while the Mac is under load and while the app holds them (a call, a preparation,
a Meeting Sheet build) and on battery (lt index is stopped by the app; an evidence pass stops embedding and fills the
vectors on power). Slower is fine; the PM must not feel it.

  load(rules_dir=None) -> dict              the gentle table, defaults where the rules folder lacks a key
  apply_priority(nice, background, io)     this process: nice (one way), background band and IO policy (both ways)
  load_high(per_core, ...) -> bool         1-minute load average per core above the threshold
  hold_active(path) -> bool                 the app's hold file exists, is fresh and its writer is alive
  on_battery() -> bool                      pmset (Windows: GetSystemPowerStatus) says battery (LT_INDEX_ON_BATTERY=1 from the app: never)
  Pacer(cfg, hold_path).go() -> bool        before every batch of an evidence pass: the pause, then stop on hold,
                                            battery or load; decided again on every call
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
                     "interactive_when": ["call", "preparation", "meeting_sheet"],
                     "backend": "auto", "accel_min_cosine": 0.98, "accel_max_pair_diff": 0.03},
    "pass": {"batch": 8, "pause_s": 1.0, "nice": 10, "background": True, "io_throttle": True,
             "settle_s": 120, "settle_max_wait_s": 600, "budget_max_sleep_s": 30},
    "yield": {"load_per_core": 0.6, "resume_load_per_core": 0.4, "check_s": 5, "max_wait_s": 1800},
    "hold_when": ["call", "preparation", "meeting_sheet", "battery"],
    "hold_file": "index-hold.json",
    "budget": {"main_thread_stall_ms": 250, "app_cpu_pct": 15, "indexer_cpu_pct": 15, "log_every_s": 60},
}

# <sys/resource.h> on macOS: setpriority(PRIO_DARWIN_PROCESS) and setiopolicy_np
PRIO_DARWIN_PROCESS = 4
PRIO_DARWIN_BG = 0x1000
IOPOL_TYPE_DISK = 0
IOPOL_SCOPE_PROCESS = 0
IOPOL_DEFAULT = 0
IOPOL_THROTTLE = 3
HOLD_STALE_S = 6 * 3600
# Windows (W3): SetPriorityClass on this process. Background mode lowers CPU, disk IO and memory priority together.
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000
PROCESS_MODE_BACKGROUND_END = 0x00200000
ERROR_PROCESS_NOT_IN_BACKGROUND_MODE = 402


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


def _win_priority_class(flag: int) -> bool:
    """SetPriorityClass on this process (Windows only); False when it is refused or this is not Windows."""
    if sys.platform != "win32":
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        if k32.SetPriorityClass(k32.GetCurrentProcess(), flag):
            return True
        # leaving background mode when it was never entered is not a failure
        return flag == PROCESS_MODE_BACKGROUND_END and ctypes.get_last_error() == ERROR_PROCESS_NOT_IN_BACKGROUND_MODE
    except (OSError, AttributeError):
        return False


def set_band(background: bool, io_throttle: bool = True, libc=None) -> dict:
    """The macOS background band and the disk IO policy of this process, on or off (both reversible). On Windows
    the process background mode stands for both (it lowers the disk IO priority with the CPU one)."""
    c = libc if libc is not None else _libc()
    done = {"background": None, "io_throttle": None}
    if c is None:
        if libc is None and sys.platform == "win32":
            ok = _win_priority_class(PROCESS_MODE_BACKGROUND_BEGIN if background else PROCESS_MODE_BACKGROUND_END)
            done["background"] = ok
            done["io_throttle"] = ok if background and io_throttle else None
        return done
    done["background"] = c.setpriority(PRIO_DARWIN_PROCESS, 0, PRIO_DARWIN_BG if background else 0) == 0
    done["io_throttle"] = c.setiopolicy_np(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS,
                                           IOPOL_THROTTLE if (background and io_throttle) else IOPOL_DEFAULT) == 0
    return done


def apply_priority(nice: int = 0, background: bool = True, io_throttle: bool = True, libc=None) -> dict:
    """Lowers this process: nice up to `nice` (a process started under `nice -n 10` is not lowered twice; nice cannot
    be undone without root), then the band and the IO policy."""
    done = {"nice": 0}
    if hasattr(os, "nice"):
        try:
            cur = os.nice(0)
            done["nice"] = os.nice(int(nice) - cur) if nice and int(nice) > cur else cur
        except OSError:
            pass
    elif nice and int(nice) > 0 and _win_priority_class(BELOW_NORMAL_PRIORITY_CLASS):
        done["nice"] = int(nice)     # Windows has no nice: below normal priority class stands for it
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
    if pid > 0 and not _pid_alive(pid):     # never os.kill(pid, 0): on Windows it terminates the process
        return False
    return True


def _pid_alive(pid: int) -> bool:
    try:
        from . import filelock
    except ImportError:                     # loaded as a top-level module
        import filelock
    return filelock.pid_alive(pid)


def _pmset() -> str:
    import subprocess
    return subprocess.run(["/usr/bin/pmset", "-g", "ps"], capture_output=True, text=True, timeout=2, encoding="utf-8").stdout


def _win_ac_line() -> Optional[int]:
    """PB-292: ACLineStatus of GetSystemPowerStatus (0 battery, 1 power, 255 unknown); None off Windows or on failure."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None

    class _PowerStatus(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    st = _PowerStatus()
    try:
        if not windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return None
    except (OSError, AttributeError):
        return None
    return int(st.ACLineStatus)


def on_battery(run: Callable[[], str] = _pmset, platform: Optional[str] = None,
               win_ac_line: Callable[[], Optional[int]] = _win_ac_line) -> bool:
    """The computer draws from its battery now: pmset on the Mac, GetSystemPowerStatus on Windows (PB-292). Unknown
    counts as power (same as IndexService.onACPower). The app passes LT_INDEX_ON_BATTERY=1 when the defaults key
    indexOnBattery allows battery."""
    if os.environ.get("LT_INDEX_ON_BATTERY") == "1":
        return False
    if (platform or sys.platform) == "win32":
        try:
            return win_ac_line() == 0
        except Exception:  # noqa: BLE001
            return False
    try:
        return "'Battery Power'" in (run() or "")
    except Exception:  # noqa: BLE001
        return False


class Pacer:
    """Paces the embedding of an evidence pass: call go() before every batch. It pauses after each batch that went
    (not before the first) and says False while the app holds project memory, the Mac is on battery (when "battery" is
    in hold_when) or under load: the caller then stops that source and keeps what it has (the rest stays NULL,
    embed_missing catches up). go() decides again on every call, so the next source of the same pass embeds once the
    hold, the battery or the load is over (load: under resume_load_per_core). It never waits for a hold to end: the
    pass holds the worker and project locks, and maybe an open SQLite write."""

    def __init__(self, cfg: Optional[dict] = None, hold_path=None, sleep: Callable[[float], None] = time.sleep,
                 load_high_fn: Optional[Callable[[float], bool]] = None,
                 on_battery_fn: Optional[Callable[[], bool]] = None, clock: Callable[[], float] = time.monotonic,
                 cpu_meter: Optional[Callable[[], Optional[float]]] = None):
        g = cfg or DEFAULTS
        y = g.get("yield") or {}
        self.pause_s = float((g.get("pass") or {}).get("pause_s", 1.0))
        # PB-273: the indexer's CPU budget. cpu_meter() is the CPU seconds of the embedding server plus this process so
        # far (None: unknown, no budget). After a batch go() sleeps until that stretch used at most cpu_pct of one core;
        # it sleeps at most budget_max_sleep_s (the pass may hold its locks and an open write), then stops the source.
        self.cpu_meter = cpu_meter
        self.cpu_frac = float((g.get("budget") or {}).get("indexer_cpu_pct", 15)) / 100.0
        self.max_budget_sleep = float((g.get("pass") or {}).get("budget_max_sleep_s", 30))
        self._mark = None                            # (cpu seconds, clock) at the end of the last paid stretch
        self.per_core = float(y.get("load_per_core", 0.6))
        self.resume_per_core = float(y.get("resume_load_per_core", self.per_core))
        self.check_s = float(y.get("check_s", 5))
        self.battery_rule = "battery" in (g.get("hold_when") or [])
        self.hold_path = hold_path
        self.sleep = sleep
        self.clock = clock
        self.load_high = load_high_fn or (lambda per_core: load_high(per_core))
        self.on_battery = on_battery_fn or on_battery
        self._battery = (False, None)                # (answer, when): pmset at most every check_s
        self.sent = False                            # the last go() said True (a batch went): pause before the next
        self.stopped = ""                            # "hold", "battery" or "load" while go() says False

    def _battery_now(self) -> bool:
        t = self.clock()
        if self._battery[1] is None or t - self._battery[1] >= self.check_s:
            self._battery = (bool(self.on_battery()), t)
        return self._battery[0]

    def _cpu(self) -> Optional[float]:
        if self.cpu_meter is None:
            return None
        try:
            v = self.cpu_meter()
        except Exception:  # noqa: BLE001
            return None
        return None if v is None else float(v)

    def _owed(self) -> float:
        """Seconds still to wait so the stretch since the last mark used at most cpu_frac of one core."""
        cpu = self._cpu()
        if cpu is None or self.cpu_frac <= 0:
            return 0.0
        if self._mark is None or cpu < self._mark[0]:    # the first batch, or the server started again
            self._mark = (cpu, self.clock())
            return 0.0
        return (cpu - self._mark[0]) / self.cpu_frac - (self.clock() - self._mark[1])

    def go(self) -> bool:
        if self.sent and self.pause_s > 0:
            self.sleep(self.pause_s)
        was = self.stopped
        owed = 0.0
        held = hold_active(self.hold_path)           # a call, a preparation or a Meeting Sheet build
        battery = not held and self.battery_rule and self._battery_now()
        if not held and not battery:                 # a hold or the battery is seen at once, never after a budget sleep
            owed = self._owed()
            if owed > 0 and was != "budget":         # after a budget stop the next sources do not sleep again
                self.sleep(min(owed, self.max_budget_sleep))
                owed = self._owed()
                held = hold_active(self.hold_path)   # a call may have started during the sleep
        if held:
            self.stopped = "hold"
        elif battery:
            self.stopped = "battery"
        elif self.load_high(self.resume_per_core if was == "load" else self.per_core):
            self.stopped = "load"
        elif owed > 0:
            self.stopped = "budget"
        else:
            self.stopped = ""
        self.sent = not self.stopped
        if self.sent:
            cpu = self._cpu()
            self._mark = None if cpu is None else (cpu, self.clock())   # the stretch of this batch starts here
        return self.sent
