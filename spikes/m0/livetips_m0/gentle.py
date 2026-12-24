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
  PassLimits(cfg, hold_path)                PB-347: one evidence pass's hold check, wall and CPU budget and its
                                            start, progress and end lines (evidence.log); PB-382: attach(conn) and
                                            watch() end any statement at a hold, the wall time or when the app is gone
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
    "evidence_pass": {"max_wall_s": 1800, "max_cpu_s": 900, "hold_check_s": 1.0, "checkpoint_every_s": 30},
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
        # PB-347: a pass's PassLimits.held; when set, the budget sleep is cut into steps of at most 1 s and ends at a hold
        self.stop: Optional[Callable[[], bool]] = None

    def _budget_sleep(self, s: float) -> None:
        if self.stop is None:
            self.sleep(s)
            return
        left = s
        while left > 0 and not self.stop():
            step = min(1.0, left)
            self.sleep(step)
            left -= step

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
                self._budget_sleep(min(owed, self.max_budget_sleep))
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


def _stderr_line(line: str) -> None:
    """One line on stderr, which the app appends to logs/evidence.log."""
    try:
        sys.stderr.write("{} {}\n".format(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line))
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


class PassLimits:
    """PB-347: the limits of one evidence pass (rules/index.yaml > gentle > evidence_pass).

    held()      the app's hold file, read at most every hold_check_s (a call, a preparation, a Meeting Sheet build)
    stop()      between two units of work: "hold" at once, "budget" once the wall time or the CPU budget is spent and at
                least one unit is done (so every pass moves forward), "" to go on; once set the reason stays
    done(n)     n units finished (a file read in, a chunk of vectors written)
    cpu_s()     the CPU seconds of this process and of the embedding server (server_cpu: its cumulative cpu_s) since
                the start, on the CPU model too (the Pacer's per-batch budget paces only on CoreML)
    sql_guard   a long SQLite statement (the integrity check, topic facts) ends with OperationalError at a hold
    start, progress, end   the lines of evidence.log: counts and phases only, never a file name
    """

    def __init__(self, cfg: Optional[dict] = None, hold_path=None, clock: Callable[[], float] = time.monotonic,
                 cpu: Callable[[], float] = time.process_time, log: Optional[Callable[[str], None]] = None,
                 server_cpu: Optional[Callable[[], Optional[float]]] = None):
        g = cfg or DEFAULTS
        e = dict(DEFAULTS["evidence_pass"], **(g.get("evidence_pass") or {}))
        self.max_wall = float(e.get("max_wall_s") or 0)
        self.max_cpu = float(e.get("max_cpu_s") or 0)
        self.hold_check_s = float(e.get("hold_check_s", 1.0) or 0.0)
        self.sql_every = 20000              # SQLite steps between two hold checks inside a long statement
        self.checkpoint_every = float(e.get("checkpoint_every_s") or 0)
        self.log_every = float((g.get("budget") or {}).get("log_every_s", 60) or 60)
        self.hold_path, self.clock, self.cpu = hold_path, clock, cpu
        self.server_cpu = server_cpu
        self.log = log or _stderr_line
        self.t0, self.cpu0 = clock(), cpu()
        self._srv_last: Optional[float] = None
        self._srv_spent = 0.0
        self._held = (False, None)
        self._last_log: Optional[float] = None
        self._last_ckpt = self.t0
        self.units = 0
        self.reason = ""
        self._watch_init()

    def held(self) -> bool:
        t = self.clock()
        if self._held[1] is None or t - self._held[1] >= self.hold_check_s:
            self._held = (hold_active(self.hold_path), t)
        return self._held[0]

    def _server(self) -> float:
        v = None
        if self.server_cpu is not None:
            try:
                v = self.server_cpu()
            except Exception:  # noqa: BLE001
                v = None
        if v is not None:
            v = float(v)
            if self._srv_last is not None:
                self._srv_spent += v - self._srv_last if v >= self._srv_last else v    # lower: the server started again
            self._srv_last = v
        return self._srv_spent

    def cpu_s(self) -> float:
        return max(0.0, self.cpu() - self.cpu0) + self._server()

    def wall_s(self) -> float:
        return self.clock() - self.t0

    def over(self) -> bool:
        return bool((self.max_wall > 0 and self.wall_s() >= self.max_wall)
                    or (self.max_cpu > 0 and self.cpu_s() >= self.max_cpu))

    def stop(self) -> str:
        if getattr(self, "parent_gone", False):
            self.reason = "parent"          # PB-382: the app is gone; this wins over any earlier reason
        if not self.reason:
            if self.held():
                self.reason = "hold"
            elif self.units >= 1 and self.over():
                self.reason = "budget"
        return self.reason

    def done(self, n: int = 1) -> None:
        self.units += n

    def checkpoint_due(self) -> bool:
        """Between units: true at most every checkpoint_every_s (the caller checkpoints the WAL then)."""
        t = self.clock()
        if self.checkpoint_every > 0 and t - self._last_ckpt >= self.checkpoint_every:
            self._last_ckpt = t
            return True
        return False

    def _left(self) -> str:
        wall = "{:.0f} s".format(max(0.0, self.max_wall - self.wall_s())) if self.max_wall > 0 else "no limit"
        cpu = "{:.0f} s".format(max(0.0, self.max_cpu - self.cpu_s())) if self.max_cpu > 0 else "no limit"
        return "budget left wall {}, cpu {}".format(wall, cpu)

    def start(self) -> None:
        self.log("evidence pass: start, budget wall {:.0f} s, cpu {:.0f} s".format(self.max_wall, self.max_cpu))

    def progress(self, phase: str, n: int, total: int) -> None:
        """At most one line per log_every_s: the phase, n of N, the CPU so far and the budget left."""
        t = self.clock()
        if self._last_log is not None and t - self._last_log < self.log_every:
            return
        self._last_log = t
        self.log("evidence pass: {} {} of {}, cpu {:.0f} s, {}".format(phase, n, total, self.cpu_s(), self._left()))

    def end(self, status: str, **counts) -> None:
        bits = ", ".join("{} {}".format(k, v) for k, v in counts.items())
        self.log("evidence pass: end, {}, {} units, wall {:.0f} s, cpu {:.0f} s{}".format(
            status, self.units, self.wall_s(), self.cpu_s(), ", " + bits if bits else ""))

    class _Guard:
        def __init__(self, limits: "PassLimits", conn, every: int):
            self.limits, self.conn, self.every = limits, conn, every

        def __enter__(self):
            self.conn.set_progress_handler(lambda: 1 if (self.limits.cut or self.limits.held()) else 0, self.every)
            return self

        def __exit__(self, *_exc):
            self.limits.restore(self.conn)      # PB-382: the pass-wide handler again (none outside a watched pass)
            return False

    def sql_guard(self, conn, every: Optional[int] = None) -> "PassLimits._Guard":
        return PassLimits._Guard(self, conn, int(every or self.sql_every))

    # ---- PB-382: every statement of a pass ends at a hold, at the wall time and when the app that started it is gone

    WATCH_STEPS = 10000                     # SQLite steps between two reads of the cut flag inside one statement

    def attach(self, conn) -> None:
        """The pass-wide progress handler on this connection: any statement of it ends (OperationalError
        "interrupted") once the watcher set `cut`. It reads one attribute; the watcher thread does the file reads."""
        if conn not in self.conns:
            self.conns.append(conn)
        self.restore(conn)

    def detach(self) -> None:
        """The handlers off again and the watcher stopped (the pass's own end writes must not be cut)."""
        self._stop_watch.set()
        for c in self.conns:
            try:
                c.set_progress_handler(None, 0)
            except Exception:  # noqa: BLE001  a closed connection
                pass
        self.conns = []

    def restore(self, conn) -> None:
        if conn in self.conns:
            conn.set_progress_handler(lambda: 1 if self.cut else 0, self.WATCH_STEPS)
        else:
            conn.set_progress_handler(None, 0)

    def _watch_init(self) -> None:
        import threading
        self.conns: list = []
        self.cut = ""                       # "hold", "budget" or "parent" once a statement must end
        self.sql_hold = True                # False while the extraction runs (it waits a hold out between requests)
        self.parent_gone = False
        self.on_gone: list = []             # callables run once when the app is gone (the request child is ended)
        self._stop_watch = threading.Event()
        self._watch_t0 = time.monotonic()   # real time: a test's fake clock never moves the watcher

    def cut_reason(self, real_wall: float) -> str:
        """What ends a statement now: the app gone, the app's hold (unless sql_hold is off) or the wall time (at the
        limit once a unit is done, so a pass still moves forward; at twice the limit always)."""
        if self.parent_gone:
            return "parent"
        if self.sql_hold and hold_active(self.hold_path):
            return "hold"
        if self.max_wall > 0 and (real_wall >= 2 * self.max_wall or (real_wall >= self.max_wall and self.units >= 1)):
            return "budget"
        return ""

    def watch(self, ppid: Optional[Callable[[], int]] = None, alive: Optional[Callable[[int], bool]] = None,
              poll: float = 0.5, grace: float = 30.0, exit_fn: Callable[[int], None] = os._exit) -> None:
        """A daemon thread, every `poll` seconds: the app that started this process is gone when the parent pid
        changed or is no longer alive (getppid stays put on Windows). Then, and at a hold or the wall time, `cut` is
        set and every attached connection is interrupted, again on every round until the pass ends (an interrupt
        between two statements is lost; the progress handler catches the next one). The app gone also sets the
        reason "parent", runs on_gone once and, when the pass has not ended `grace` seconds later (a request or a
        wait outside SQLite), ends this process: SQLite rolls back what was not committed, the locks go with it."""
        import threading
        ppid = ppid or os.getppid
        alive = alive or _pid_alive
        start = ppid()

        def gone() -> bool:
            now = ppid()
            return now != start or (start > 1 and not alive(start))

        def run() -> None:
            gone_at = None
            while not self._stop_watch.wait(poll):
                if not self.parent_gone and gone():
                    self.parent_gone = True
                    gone_at = time.monotonic()
                    self.log("evidence pass: the app that started it is gone, ending the pass")
                    for fn in list(self.on_gone):
                        try:
                            fn()
                        except Exception:  # noqa: BLE001
                            pass
                why = self.cut or self.cut_reason(time.monotonic() - self._watch_t0)
                if why:
                    self.cut = why
                    if not self.reason:
                        self.reason = why
                    for c in list(self.conns):
                        try:
                            c.interrupt()
                        except Exception:  # noqa: BLE001
                            pass
                if gone_at is not None and time.monotonic() - gone_at >= grace:
                    exit_fn(3)
                    return

        threading.Thread(target=run, name="evidence-pass-watch", daemon=True).start()


def pass_limits(log: Optional[Callable[[str], None]] = None) -> PassLimits:
    """The limits of a real pass: rules/index.yaml > gentle and the app's hold file next to call-active.json."""
    try:
        from . import routing as R
    except ImportError:                     # loaded as a top-level module
        import routing as R
    cfg = load()
    hold = Path(R.default_state_path()).with_name(str(cfg.get("hold_file") or "index-hold.json"))
    return PassLimits(cfg, hold_path=hold, log=log)
