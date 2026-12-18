#!/usr/bin/env python3
"""Local semantic layer for live-tips: Ollama embeddings (bge-m3 by default), an LRU cache,
cosine top-k, a rolling "live topic" vector and the project index (PB-168: under Application Support, index_dir).

Everything stays on this Mac: the only network call goes to the local Ollama server
(http://127.0.0.1:11434 by default, never through a proxy). Every public entry point degrades
gracefully: when Ollama is not running, the model is not pulled or a call times out, callers get
a SemanticError (or `health()` returns (False, reason)) and keep their keyword behaviour.

Imported by src/transcriber.py (live matching, SOS, background indexing) and bin/lt
(`lt index`, `lt search`). Needs only numpy and the standard library.
"""

from __future__ import annotations

import collections
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

import rehearsal_memory

try:
    import fcntl
except ImportError:  # pragma: no cover (not on macOS / Linux)
    fcntl = None

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "bge-m3"
INDEX_DIR = ".livetips-index"          # PB-168: the old place inside the project folder, read only (never written)
INDEX_VERSION = 1

# Short neutral sentences (small talk, call logistics) in the call languages. The highest cosine
# of an entry to these is its "noise floor": a line must beat the floor by a margin to count as
# a semantic hit. This cancels the language bias of an embedding model (Ukrainian small talk is
# closer to a Ukrainian fact than to an English one) and makes thresholds less model-specific.
NEUTRAL_ANCHORS = [
    "Hello, can you hear me?", "Добрий день, мене чути?", "Hola, ¿me escuchan?",
    "Let me share my screen.", "Зараз покажу екран.", "Déjame compartir mi pantalla.",
    "Sorry, I was on mute.", "Вибачте, у мене був вимкнений мікрофон.", "Perdón, estaba en silencio.",
    "Okay, sounds good, thank you.", "Так, добре, дякую.", "Vale, perfecto, gracias.",
    "The weather is nice today.", "Сьогодні гарна погода.", "Hoy hace buen tiempo.",
    "See you next week, bye.", "До зустрічі, бувайте.", "Nos vemos la próxima semana, chao.",
    "One moment, my internet is slow.", "Хвилинку, щось інтернет гальмує.",
    "How was your weekend?", "Як пройшли вихідні?",
    "Let's wait a minute for the others to join.", "Почекаємо ще хвилину, поки всі підключаться.",
]


# 0.24.1 (F1): Pacenote's own meaning search model (bge-m3) is served on this port by the app (LocalAI.swift builtinPort).
BUILTIN_PORT = 11435

# PB-166 (owner, 02.12): `lt index` runs gently. A copy of rules/index.yaml > gentle > pass and > yield (this module
# reads no yaml; spikes/m0/tests/test_gentle_pb166.py pins the copy). Core config.json `index_gentle` overrides a key.
# PB-273: cpu_pct is gentle > budget > indexer_cpu_pct; settle_s and settle_max_wait_s are gentle > pass.
GENTLE = {"batch": 8, "pause_s": 1.0, "nice": 10, "background": True, "io_throttle": True,
          "load_per_core": 0.6, "resume_load_per_core": 0.4, "check_s": 5, "max_wait_s": 1800,
          "cpu_pct": 15, "settle_s": 120, "settle_max_wait_s": 600}


def gentle_settings(cfg: "dict | None" = None) -> dict:
    out = dict(GENTLE)
    over = (cfg or {}).get("index_gentle")
    if isinstance(over, dict):
        out.update({k: v for k, v in over.items() if k in GENTLE})
    return out


def lower_priority(g: dict, libc=None) -> dict:
    """This process: nice up to g["nice"], the macOS background band and low-priority disk IO (PB-166)."""
    done = {"nice": None, "background": None, "io_throttle": None}
    try:
        cur = os.nice(0)
        done["nice"] = os.nice(int(g["nice"]) - cur) if int(g.get("nice") or 0) > cur else cur
    except OSError:
        pass
    c = libc
    if c is None and os.uname().sysname == "Darwin":
        import ctypes
        import ctypes.util
        try:
            c = ctypes.CDLL(ctypes.util.find_library("c") or "libc.dylib", use_errno=True)
        except OSError:
            c = None
    if c is not None:
        if g.get("background"):
            done["background"] = c.setpriority(4, 0, 0x1000) == 0          # PRIO_DARWIN_PROCESS, PRIO_DARWIN_BG
        if g.get("io_throttle"):
            done["io_throttle"] = c.setiopolicy_np(0, 0, 3) == 0           # IOPOL_TYPE_DISK, SCOPE_PROCESS, THROTTLE
    return done


def load_yield(g: dict, loadavg=None, cores: "int | None" = None, clock=time.monotonic, on_wait=None):
    """should_yield for ProjectIndex.update: True from load per core above load_per_core until it falls under
    resume_load_per_core; after max_wait_s of waiting one batch goes anyway (the index lock is not held forever).
    on_wait() is called on every check while it waits (lt index: a keepalive, so the embedding server does not quit
    and get woken again by this niced process, which it would inherit)."""
    la = loadavg or (lambda: os.getloadavg()[0])
    n = max(1, int(cores or os.cpu_count() or 1))
    state = {"since": None}

    def should_yield() -> bool:
        y = _should_yield()
        if y and on_wait is not None:
            on_wait()
        return y

    def _should_yield() -> bool:
        try:
            per = la() / n
        except OSError:
            return False
        if state["since"] is None:
            if per <= float(g["load_per_core"]):
                return False
            state["since"] = clock()
            return True
        if per <= float(g["resume_load_per_core"]) or clock() - state["since"] >= float(g["max_wait_s"]):
            state["since"] = None
            return False
        return True
    return should_yield


class CpuBudget:
    """PB-273: the indexer's CPU budget for lt index (rules/index.yaml > gentle > budget > indexer_cpu_pct, percent of
    one core). meter() is the CPU seconds the embedding server and this process used so far (None: unknown, then no
    budget). after_batch() sleeps until the stretch since the previous batch used at most that share of the time, so a
    pass at 200-400 % CPU per batch averages the budget. (The owner's 4157 "budget 15% OVER" lines are the app's own
    CPU, "gentle: app cpu", not this budget.) CoreML work on the Neural Engine or the GPU is not CPU time: there the
    pass seldom sleeps. pace() (review r1) says whether to sleep: lt index paces only while an accelerated backend
    answers; on the CPU model a batch of 8 costs 80-160 CPU seconds and the budget would make indexing about 12 times
    slower than the PB-166 pacing, so there it is measured and logged only. Once every log_every_s log() gets one line:
    "gentle: indexer cpu 9.8% (budget 15%), slept 41 s, backend coreml"."""

    def __init__(self, pct: float, meter, clock=time.monotonic, sleep=time.sleep, log=None, log_every_s: float = 60.0,
                 backend=None, max_sleep_s: float = 1800.0, pace=None):
        self.frac = max(0.0, float(pct)) / 100.0
        self.pct = float(pct)
        self.meter, self.clock, self.sleep, self.log = meter, clock, sleep, log
        self.log_every_s, self.backend, self.max_sleep_s = float(log_every_s), backend, float(max_sleep_s)
        self.pace = pace
        self.mark = None                 # (cpu, clock) where the current stretch started
        self.win = None                  # (start clock, cpu seconds, seconds slept) of the log window

    def _read(self):
        try:
            v = self.meter()
        except Exception:  # noqa: BLE001
            return None
        return None if v is None else float(v)

    def after_batch(self) -> float:
        """Sleeps what the last stretch owes; returns the seconds slept."""
        cpu = self._read()
        if cpu is None or self.frac <= 0:
            return 0.0
        t = self.clock()
        if self.mark is None or cpu < self.mark[0]:        # the first batch, or the server started again
            self.mark = (cpu, t)
            if self.win is None:
                self.win = (t, 0.0, 0.0)
            return 0.0
        spent = cpu - self.mark[0]
        need = min(spent / self.frac - (t - self.mark[1]), self.max_sleep_s)
        paced = True
        if self.pace is not None:
            try:
                paced = bool(self.pace())
            except Exception:  # noqa: BLE001
                paced = False
        slept = 0.0
        if need > 0 and paced:
            self.sleep(need)
            slept = need
            t = self.clock()
        self.mark = (cpu, t)
        w0, wc, ws = self.win or (t, 0.0, 0.0)
        self.win = (w0, wc + spent, ws + slept)
        if self.log is not None and t - w0 >= self.log_every_s:
            share = self.win[1] / (t - w0) * 100
            if paced:
                note = f"budget {self.pct:.0f}%" + (" OVER" if share > self.pct + 0.05 else "")
            else:
                note = f"budget {self.pct:.0f}% not paced on the cpu model"
            be = self.backend() if callable(self.backend) else self.backend
            self.log(f"gentle: indexer cpu {share:.1f}% ({note}), slept {self.win[2]:.0f} s"
                     + (f", backend {be}" if be else ""))
            self.win = (t, 0.0, 0.0)
        return slept


def accelerated(backend) -> bool:
    """Review r1: the indexer CPU budget paces only while the server answers on the Neural Engine or the GPU."""
    return bool(backend) and str(backend) != "cpu"


def sliced_sleep(stop=None, slice_s: float = 5.0, on_wait=None, clock=time.monotonic, wait=None):
    """A sleep for lt index's budget and settle waits: in slices of slice_s, so SIGTERM (`stop`: battery, quit) ends it
    within a slice, and on_wait() (a throttled keepalive) runs every slice, so the embedding server does not quit and
    load the model again for every batch."""
    def nap(seconds: float) -> None:
        end = clock() + float(seconds)
        while True:
            left = end - clock()
            if left <= 0 or (stop is not None and stop.is_set()):
                return
            if on_wait is not None:
                on_wait()
            (wait or (stop.wait if stop is not None else time.sleep))(min(float(slice_s), left))
    return nap


def indexer_meter(client, own=time.process_time):
    """CPU seconds of the indexer: the embedding server's (from its last reply, OllamaClient.server_cpu_s; Ollama and
    older servers send none) plus this process."""
    def meter():
        s = getattr(client, "server_cpu_s", None)
        return own() + (float(s) if s is not None else 0.0)
    return meter


def update_settled(run, settle_max_wait_s: float = 600.0, sleep=time.sleep, clock=time.monotonic, stop=None) -> dict:
    """PB-273: lt index runs update() (`run`) and, while a file is still being written (summary "unsettled"), waits
    until it settles and runs once more, up to settle_max_wait_s. The app clears its change mark when lt index starts,
    so without this wait a skipped file would wait for the next unrelated change. `stop` (SIGTERM, battery) ends the
    wait at once."""
    res = run()
    t0 = clock()
    while res.get("unsettled") and not (stop is not None and stop.is_set()):
        wait = float(res.get("settle_in_s") or 0) + 1.0
        if wait > settle_max_wait_s - (clock() - t0):
            break
        sleep(wait)
        if stop is not None and stop.is_set():
            break
        res = run()
    return res


def keepalive(url: str, every_s: float = 60.0, clock=time.monotonic, get=None):
    """A throttled GET <url>/api/keepalive (the built-in server counts it as use; anything else ignores it)."""
    last = {"t": -1e18}

    def ping() -> None:
        if clock() - last["t"] < every_s:
            return
        last["t"] = clock()
        try:
            (get or (lambda u: urllib.request.urlopen(u, timeout=1.0).read()))(url.rstrip("/") + "/api/keepalive")
        except Exception:  # noqa: BLE001
            pass
    return ping


def builtin_reason(root: "str | None" = None) -> str:
    """Why the built-in meaning search model does not answer: not installed, or installed and still starting."""
    import os
    base = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    onnx = os.path.join(base, "models", "bge-m3-int8", "model_quantized.onnx")
    if not os.path.isfile(onnx):
        return "The meaning search model is not installed (Settings > Components installs it)"
    return "The meaning search model is starting"


# 0.26.3 (owner, 20.11): the built-in server quits after some idle minutes (embed_server --idle-exit). The app writes how
# to start it into <app folder>/state/embed-server.json: {"python", "cwd", "args", "log"}. When the port refuses, the
# core (recorder, `lt index`, the Cowork skill) starts it from that file and waits for it, instead of failing.
_WAKE_LOCK = threading.Lock()
_WAKE_LAST = [0.0]
WAKE_EVERY_S = 30.0          # at most one start attempt per process in this window


def launcher_path(root: "str | None" = None) -> str:
    env = os.environ.get("LT_EMBED_LAUNCHER")
    if env:
        return env
    base = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "state", "embed-server.json")


def read_launcher(path: str) -> "dict | None":
    """The start command written by the app, or None when it is missing or not usable."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    py, args, cwd = d.get("python"), d.get("args"), d.get("cwd")
    if not (isinstance(py, str) and py and isinstance(args, list) and all(isinstance(a, str) for a in args)):
        return None
    if not os.path.isfile(py) or (cwd is not None and not (isinstance(cwd, str) and os.path.isdir(cwd))):
        return None
    log = d.get("log")
    return {"python": py, "args": args, "cwd": cwd, "log": log if isinstance(log, str) and log else None}


def wake_builtin(url: str, root: "str | None" = None, wait_s: float = 12.0, spawn=None, ping=None) -> bool:
    """Starts the built-in server from the launcher file and waits until it answers. True when it answers."""
    def _ping() -> bool:
        try:
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with op.open(url.rstrip("/") + "/api/version", timeout=1.0) as r:
                return r.status == 200
        except Exception:  # noqa: BLE001
            return False
    ping = ping or _ping
    with _WAKE_LOCK:
        if ping():
            return True
        now = time.monotonic()
        if _WAKE_LAST[0] and now - _WAKE_LAST[0] < WAKE_EVERY_S:
            return False
        _WAKE_LAST[0] = now
        launch = read_launcher(launcher_path(root))
        if not launch:
            return False
        try:
            if spawn:
                spawn(launch)
            else:
                import subprocess  # noqa: PLC0415
                out = open(launch["log"], "ab") if launch["log"] else subprocess.DEVNULL   # noqa: SIM115
                env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
                subprocess.Popen([launch["python"]] + launch["args"], cwd=launch["cwd"], stdout=out, stderr=out,
                                 stdin=subprocess.DEVNULL, env=env, start_new_session=True)
        except OSError:
            return False
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if ping():
                return True
            time.sleep(0.25)
        return False


class SemanticError(Exception):
    """An embedding call failed. `reason` is a short human-readable cause for status.json."""

    def __init__(self, reason: str, status: int | None = None, body: str = "", refused: bool = False,
                 timeout: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.body = body
        self.refused = refused          # nothing listens on the port (0.26.3: the built-in server may be asleep)
        self.timeout = timeout or "timeout" in reason.lower()   # PB-258: the server is there but slow (busy), not gone


# --------------------------------------------------------------------------- math helpers

def l2norm(m) -> np.ndarray:
    """L2-normalised float32 rows (a 1-D vector is treated as one row and stays 1-D)."""
    a = np.asarray(m, dtype=np.float32)
    one = a.ndim == 1
    a = a.reshape(1, -1) if one else a
    n = np.linalg.norm(a, axis=1, keepdims=True)
    a = a / np.maximum(n, 1e-12)
    return a[0] if one else a


def cosine_scores(q, mat, block: int = 8192) -> np.ndarray:
    """Cosine of a normalised query to every normalised row of `mat` (float16 or float32)."""
    if mat is None or len(mat) == 0:
        return np.zeros(0, dtype=np.float32)
    q = np.asarray(q, dtype=np.float32)
    out = np.empty(len(mat), dtype=np.float32)
    for i in range(0, len(mat), block):
        out[i:i + block] = np.asarray(mat[i:i + block], dtype=np.float32) @ q
    return out


def topk(q, mat, k: int = 5, min_score: float | None = None) -> list[tuple[int, float]]:
    """Indices and scores of the k best rows, best first."""
    s = cosine_scores(q, mat)
    if not len(s):
        return []
    k = min(k, len(s))
    idx = np.argpartition(-s, k - 1)[:k]
    idx = idx[np.argsort(-s[idx])]
    return [(int(i), float(s[i])) for i in idx if min_score is None or s[i] >= min_score]


def text_hash(text: str, model: str = "") -> str:
    return hashlib.sha1((model + "\x00" + (text or "")).encode("utf-8")).hexdigest()


class LRU:
    """A small thread-safe LRU cache (text hash -> vector)."""

    def __init__(self, maxlen: int = 1024):
        self.maxlen = max(1, int(maxlen))
        self.d: "collections.OrderedDict[str, np.ndarray]" = collections.OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: str):
        with self.lock:
            v = self.d.get(key)
            if v is not None:
                self.d.move_to_end(key)
            return v

    def put(self, key: str, v) -> None:
        with self.lock:
            self.d[key] = v
            self.d.move_to_end(key)
            while len(self.d) > self.maxlen:
                self.d.popitem(last=False)

    def __len__(self) -> int:
        return len(self.d)


# --------------------------------------------------------------------------- Ollama client

class OllamaClient:
    """Minimal client for the local Ollama embedding API.

    POST /api/embed {"model", "input": [...]} -> {"embeddings": [[...], ...]} (Ollama 0.3.4+);
    older servers only have POST /api/embeddings {"model", "prompt"} -> {"embedding": [...]},
    used automatically when /api/embed answers 404 for the route (not for a missing model).
    """

    def __init__(self, url: str = DEFAULT_URL, model: str = DEFAULT_MODEL, timeout: float = 2.0,
                 health_ttl: float = 30.0, keep_alive: str | None = "30m", cache_size: int = 1024,
                 batch: int = 32):
        self.url = (url or DEFAULT_URL).rstrip("/")
        self.model = model or DEFAULT_MODEL
        self.timeout = float(timeout)
        self.health_ttl = float(health_ttl)
        self.keep_alive = keep_alive
        self.batch = max(1, int(batch))
        self.cache = LRU(cache_size)
        self.legacy = False
        self.dim: int | None = None
        self._health: tuple[float, bool, str] | None = None
        self.server_cpu_s: float | None = None   # PB-273: from the built-in server's replies (Ollama sends none)
        self.server_backend: str | None = None   # PB-273: "coreml" or "cpu"
        self._lock = threading.Lock()
        # Never route localhost through HTTP(S)_PROXY from the environment.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.calls = 0          # HTTP embedding requests sent
        self.texts = 0          # texts embedded by the server
        self.cached = 0         # texts answered from the LRU cache
        self.errors = 0
        self.ms: "collections.deque[float]" = collections.deque(maxlen=200)

    # ---- HTTP
    def _req(self, path: str, payload: dict | None, timeout: float) -> dict:
        try:
            return self._req_once(path, payload, timeout)
        except SemanticError as e:
            # 0.26.3: the built-in server sleeps after idle minutes; start it and try once more
            if e.refused and self._builtin() and wake_builtin(self.url):
                self._health = None
                return self._req_once(path, payload, timeout)
            raise

    def _req_once(self, path: str, payload: dict | None, timeout: float) -> dict:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url + path, data=data, method="GET" if data is None else "POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            try:
                txt = e.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001
                txt = ""
            raise SemanticError(f"HTTP {e.code} from Ollama {path}: {txt or e.reason}", e.code, txt) from None
        except (TimeoutError, OSError, urllib.error.URLError) as e:
            r = getattr(e, "reason", e)
            if isinstance(r, (TimeoutError,)) or "timed out" in str(r):
                raise SemanticError(f"Ollama timeout after {timeout:g} s ({path})", timeout=True) from None
            if isinstance(r, ConnectionRefusedError) or "refused" in str(r).lower():
                if self._builtin():
                    # 0.24.1 (F1): the port of Pacenote's own bge-m3 server, not Ollama; say what is really wrong.
                    raise SemanticError(builtin_reason(), refused=True) from None
                raise SemanticError(f"Ollama is not running at {self.url} (open the Ollama app, or see Settings > Components)",
                                    refused=True) from None
            raise SemanticError(f"Ollama not reachable at {self.url} ({r})") from None
        try:
            return json.loads(body.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise SemanticError(f"Ollama {path}: invalid JSON") from None

    def _builtin(self) -> bool:
        return self.url.rstrip("/").endswith(":%d" % BUILTIN_PORT)

    # ---- PB-272: the built-in server's lifetime (never wakes a server that sleeps; Ollama: nothing is sent)
    def release(self, after_s: float = 40.0) -> bool:
        """The call ended: the built-in server may quit after `after_s` s without use. True when it took it."""
        return self._life("/api/release?after=%g" % max(0.0, float(after_s)))

    def hold(self) -> bool:
        """A call uses the built-in server: its normal idle limit again (undoes a release of an earlier call)."""
        return self._life("/api/hold")

    def _life(self, path: str) -> bool:
        if not self._builtin():
            return False
        try:
            return bool(self._req_once(path, None, 1.0).get("ok"))
        except SemanticError:
            return False

    @staticmethod
    def _model_missing(e: SemanticError) -> bool:
        b = (e.body or str(e)).lower()
        return "model" in b and ("not found" in b or "pull" in b)

    # ---- health
    def health(self, force: bool = False) -> tuple[bool, str]:
        """(ok, reason). Cached for `health_ttl` s (a failure for at most 10 s)."""
        h = self._health
        if h and not force:
            age = time.time() - h[0]
            if age < (self.health_ttl if h[1] else min(10.0, self.health_ttl)):
                return h[1], h[2]
        ok, reason = self._probe()
        self._health = (time.time(), ok, reason)
        return ok, reason

    def mark_down(self, reason: str) -> None:
        self._health = (time.time(), False, reason)

    def _probe(self) -> tuple[bool, str]:
        try:
            tags = self._req("/api/tags", None, min(self.timeout, 2.0))
        except SemanticError as e:
            return False, e.reason
        names = [str(m.get("name") or m.get("model") or "") for m in (tags.get("models") or []) if isinstance(m, dict)]
        want = self.model if ":" in self.model else self.model + ":latest"
        if not any(n == self.model or n == want for n in names):
            return False, f"model {self.model} is not installed at {self.url} (Settings > Components)"
        return True, "ok"

    def version(self) -> str | None:
        """Ollama server version (GET /api/version), None when unknown."""
        try:
            return str(self._req("/api/version", None, 1.5).get("version") or "") or None
        except SemanticError:
            return None

    def model_memory(self) -> dict | None:
        """Memory the loaded model takes in Ollama: {"size_mb", "vram_mb", "source"}, or None.
        GET /api/ps first; else `ollama ps` (2 s timeout). Optional and cheap."""
        try:
            for m in self._req("/api/ps", None, 1.5).get("models") or []:
                name = str(m.get("name") or m.get("model") or "")
                if name.split(":")[0] == self.model.split(":")[0]:
                    return {"size_mb": round(int(m.get("size") or 0) / 2**20), "vram_mb": round(int(m.get("size_vram") or 0) / 2**20),
                            "source": "api/ps"}
        except (SemanticError, TypeError, ValueError):
            pass
        try:
            import subprocess  # noqa: PLC0415
            out = subprocess.run(["ollama", "ps"], capture_output=True, text=True, timeout=2, encoding="utf-8").stdout
            for ln in out.splitlines()[1:]:
                parts = ln.split()
                if parts and parts[0].split(":")[0] == self.model.split(":")[0] and len(parts) >= 4:
                    num, unit = float(parts[2]), parts[3].upper()
                    mb = num * (1024 if unit.startswith("G") else 1 if unit.startswith("M") else 1 / 1024)
                    return {"size_mb": round(mb), "vram_mb": None, "source": "ollama ps"}
        except Exception:  # noqa: BLE001
            pass
        return None

    # ---- embeddings
    def embed(self, texts: list[str], timeout: float | None = None, use_cache: bool = True) -> np.ndarray:
        """L2-normalised float32 matrix, one row per text. Raises SemanticError."""
        texts = [t if isinstance(t, str) else str(t) for t in texts]
        if not texts:
            return np.zeros((0, self.dim or 0), dtype=np.float32)
        keys = [text_hash(t, self.model) for t in texts]
        out: list = [None] * len(texts)
        missing: list[int] = []
        for i, k in enumerate(keys):
            v = self.cache.get(k) if use_cache else None
            if v is None:
                missing.append(i)
            else:
                out[i] = v
                self.cached += 1
        for j in range(0, len(missing), self.batch):
            part = missing[j:j + self.batch]
            vecs = self._embed_raw([texts[i] for i in part], self.timeout if timeout is None else timeout)
            for i, v in zip(part, vecs):
                out[i] = v
                if use_cache:
                    self.cache.put(keys[i], v)
        return np.stack(out).astype(np.float32)

    def embed_one(self, text: str, timeout: float | None = None) -> np.ndarray:
        return self.embed([text], timeout)[0]

    def _embed_raw(self, texts: list[str], timeout: float) -> np.ndarray:
        t0 = time.time()
        try:
            vecs = None
            if not self.legacy:
                payload = {"model": self.model, "input": texts}
                if self.keep_alive:
                    payload["keep_alive"] = self.keep_alive
                try:
                    r = self._req("/api/embed", payload, timeout)
                    self.calls += 1
                    vecs = r.get("embeddings")
                    if isinstance(r.get("cpu_s"), (int, float)):     # PB-273: the built-in server's CPU so far
                        self.server_cpu_s = float(r["cpu_s"])
                    if isinstance(r.get("backend"), str):
                        self.server_backend = r["backend"]
                except SemanticError as e:
                    if e.status == 404 and not self._model_missing(e):
                        self.legacy = True       # an older Ollama without /api/embed
                    else:
                        raise
            if self.legacy:
                vecs = []
                for t in texts:
                    payload = {"model": self.model, "prompt": t}
                    if self.keep_alive:
                        payload["keep_alive"] = self.keep_alive
                    r = self._req("/api/embeddings", payload, timeout)
                    self.calls += 1
                    vecs.append(r.get("embedding"))
            if not isinstance(vecs, list) or len(vecs) != len(texts) or not all(isinstance(v, list) and v for v in vecs):
                raise SemanticError("Ollama returned no embeddings (is the model an embedding model?)")
            arr = l2norm(np.asarray(vecs, dtype=np.float32))
        except SemanticError as e:
            self.errors += 1
            if self._model_missing(e):
                self.mark_down(f"model {self.model} is not pulled (run: ollama pull {self.model})")
                raise SemanticError(f"model {self.model} is not pulled (run: ollama pull {self.model})", e.status) from None
            raise
        self.dim = arr.shape[1]
        self.texts += len(texts)
        self.ms.append(1000 * (time.time() - t0))
        return arr

    def stats(self) -> dict:
        ms = sorted(self.ms)
        return {"calls": self.calls, "texts": self.texts, "cached": self.cached, "errors": self.errors,
                "ms_p50": round(ms[len(ms) // 2]) if ms else None,
                "ms_p95": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))]) if ms else None}


def client_from_cfg(cfg: dict, timeout: float | None = None, **kw) -> OllamaClient:
    return OllamaClient(url=str(cfg.get("ollama_url") or DEFAULT_URL), model=str(cfg.get("semantic_model") or DEFAULT_MODEL),
                        timeout=float(timeout if timeout is not None else cfg.get("semantic_timeout_s", 2.0)), **kw)


# --------------------------------------------------------------------------- vector cache on disk

def load_vec_cache(path: Path, model: str) -> dict[str, np.ndarray]:
    """{text hash: vector} from <stem>.semantic.npz; empty when missing, broken or another model."""
    try:
        with np.load(path, allow_pickle=False) as z:
            if str(z["model"]) != model:
                return {}
            return {str(h): v for h, v in zip(z["h"], z["v"].astype(np.float32))}
    except Exception:  # noqa: BLE001
        return {}


def save_vec_cache(path: Path, model: str, cache: dict[str, np.ndarray]) -> None:
    if not cache:
        return
    keys = sorted(cache)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp.npz")
    try:
        np.savez(tmp, model=np.array(model), h=np.array(keys), v=np.stack([cache[k] for k in keys]).astype(np.float32))
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001
        try:
            tmp.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- live topic

class LiveTopic:
    """A decayed mean of the line vectors of the last `window` s (both channels)."""

    def __init__(self, window: float = 60.0, tau: float = 30.0):
        self.window, self.tau = float(window), float(tau)
        self.items: "collections.deque[tuple[float, np.ndarray]]" = collections.deque()
        self.lock = threading.Lock()

    def add(self, t: float, vec) -> None:
        with self.lock:
            self.items.append((t, np.asarray(vec, dtype=np.float32)))
            self._trim(t)

    def _trim(self, t_now: float) -> None:
        while self.items and t_now - self.items[0][0] > self.window:
            self.items.popleft()

    def vector(self, t_now: float | None = None) -> np.ndarray | None:
        with self.lock:
            if not self.items:
                return None
            t_now = self.items[-1][0] if t_now is None else t_now
            self._trim(t_now)
            if not self.items:
                return None
            w = np.array([np.exp(-max(0.0, t_now - t) / self.tau) for t, _ in self.items], dtype=np.float32)
            m = np.stack([v for _, v in self.items])
            return l2norm((w[:, None] * m).sum(0))

    def __len__(self) -> int:
        return len(self.items)


# --------------------------------------------------------------------------- project index: files and chunks

TEXT_EXT = {".md", ".txt", ".csv", ".json"}
SKIP_DIRS = {".git", "node_modules", "repos", "_archived", INDEX_DIR, "__pycache__", ".venv", "venv",
             ".idea", ".vscode", ".Trash", ".cache",
             # never index secrets, deleted or archived material (2026-10-21)
             "Secrets", "secrets", "_to_delete", "_archive", "_Archive",
             # 0.9.6: generated noise, never project knowledge: benchmark runs, judge packets, worktree copies (2026-11-09)
             "runs", "_judge", "worktrees"}
SKIP_DIR_GLOBS = ("wt-*",)                    # git worktree copies by naming convention
IGNORE_FILE = ".livetipsignore"               # 0.9.6: per-folder ignore list (project root and each extra folder)
SECRET_NAME = re.compile(r"(secret|credential|password|token|\.env$|apikey|api_key)", re.I)
MAX_BYTES = 2 * 1024 * 1024
JSON_MAX = 256 * 1024
CSV_ROWS = 30
FRONT_KEYS = re.compile(r"^\s*(last[_ ]?edited(?:[_ ]time)?|last[_ ]?modified|updated(?:[_ ]at)?|modified|date)\s*:\s*(.+?)\s*$",
                        re.I | re.M)
DATE_RX = re.compile(r"(\d{4}-\d{2}-\d{2})")


def skip_dir(name: str) -> bool:
    """Folders the walk never enters (rules/index.yaml > skip_dirs, skip_dir_globs, skip_hidden)."""
    return name in SKIP_DIRS or name.startswith(".") or any(fnmatch.fnmatchcase(name, g) for g in SKIP_DIR_GLOBS)


def load_ignore(base: Path) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]]]:
    """<folder>/.livetipsignore, a small subset of .gitignore: one pattern per line, # comments.
    `name` or `name/` (glob allowed) matches that file or folder name at any depth; a trailing slash means
    folders only. A pattern with a slash inside (or a leading one) is anchored to the folder: `private/`
    matches any `private` folder, `/private/` and `docs/old/*` only from the top. No negation.
    Returns (unanchored, anchored) lists of (pattern, folders_only)."""
    names: list[tuple[str, bool]] = []
    anchored: list[tuple[str, bool]] = []
    try:
        lines = (Path(base) / IGNORE_FILE).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return names, anchored
    for ln in lines:
        pat = ln.strip()
        if not pat or pat.startswith("#") or pat.startswith("!"):
            continue
        dir_only = pat.endswith("/")
        pat = pat.rstrip("/")
        lead = pat.startswith("/")
        pat = pat.lstrip("/")
        if not pat:
            continue
        (anchored if lead or "/" in pat else names).append((pat, dir_only))
    return names, anchored


def ignored_rel(rel_parts: tuple[str, ...], is_dir: bool, ignore) -> bool:
    """True when a path (relative to its watched folder) matches the folder's .livetipsignore."""
    names, anchored = ignore
    if not rel_parts or not (names or anchored):
        return False
    name = rel_parts[-1]
    for pat, dir_only in names:
        if (is_dir or not dir_only) and fnmatch.fnmatchcase(name, pat):
            return True
    rel = "/".join(rel_parts)
    for pat, dir_only in anchored:
        if (is_dir or not dir_only) and fnmatch.fnmatchcase(rel, pat):
            return True
    return False


def skip_file(path: Path, rel_parts: tuple[str, ...]) -> bool:
    """Files that never go into the index (besides size and binary checks)."""
    name = path.name
    if path.suffix.lower() not in TEXT_EXT or name.startswith("."):
        return True
    if SECRET_NAME.search(name):
        return True
    if ".timing" in name or name.endswith(".semantic.jsonl"):
        return True
    if name == rehearsal_memory.LESSONS or any(rehearsal_memory.is_rehearsal(x) for x in rel_parts[:-1]):
        return True                                 # PB-247: a rehearsal's folder at any depth, the coach's lessons
    if "live" in rel_parts[:-1]:
        # Call artefacts: keep only the transcripts themselves (not tips, state, prep or named copies).
        if path.suffix.lower() != ".md" or name.endswith(".named.md") or name.endswith(".clean.md"):
            return True
        if rehearsal_memory.is_rehearsal(path):     # PB-247: a rehearsal's role play never answers a live question
            return True
    return False


# 0.8.7 (H5, rules/index.yaml > answer_cards): the answer cards are always a document source of the index
ANSWER_CARDS = ("pacenote", "answer-cards.md")


def answer_card_files(roots: list[tuple[Path, str]]):
    """(abs path str, display rel, stat) of the answer cards file of each root that has one."""
    for base, prefix in roots:
        p = Path(base).joinpath(*ANSWER_CARDS)
        try:
            st = p.stat()
        except OSError:
            continue
        if p.is_file() and 0 < st.st_size <= MAX_BYTES:
            yield str(p), (prefix + "/" if prefix else "") + "/".join(ANSWER_CARDS), st


def iter_files(roots: list[tuple[Path, str]], exclude: set[str] | None = None):
    """Yield (abs path str, display rel, stat) for every indexable file under the roots.
    roots: [(dir, display prefix)], the prefix is "" for the project root."""
    exclude = exclude or set()
    seen = set()
    for base, prefix in roots:
        base = Path(base)
        if not base.is_dir():
            continue
        ignore = load_ignore(base)
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dp = Path(dirpath)
            try:
                rel_dir = dp.relative_to(base).parts
            except ValueError:
                continue
            dirnames[:] = [d for d in dirnames if not skip_dir(d) and not ignored_rel(rel_dir + (d,), True, ignore)]
            for fn in filenames:
                p = dp / fn
                try:
                    rel = p.relative_to(base)
                except ValueError:
                    continue
                if skip_file(p, rel.parts) or ignored_rel(rel.parts, False, ignore):
                    continue
                ap = str(p)
                if ap in seen or ap in exclude or any(ap.startswith(x[:-1]) for x in exclude if x.endswith("*")):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size > MAX_BYTES or st.st_size == 0:
                    continue
                seen.add(ap)
                yield ap, (prefix + "/" if prefix else "") + rel.as_posix(), st
    for ap, rel, st in answer_card_files(roots):      # 0.8.7 (H5): even when its folder is skipped or excluded
        if ap not in seen:
            seen.add(ap)
            yield ap, rel, st


def front_date(text: str) -> str | None:
    """`last_edited` from a front matter block (or a "Last edited: ..." line near the top)."""
    head = text[:3000]
    if head.startswith("---"):
        end = head.find("\n---", 3)
        block = head[3:end] if end > 0 else head
    else:
        block = "\n".join(head.splitlines()[:30])
    for m in FRONT_KEYS.finditer(block):
        d = DATE_RX.search(m.group(2))
        if d:
            return d.group(1)
    return None


def front_end(text: str) -> int:
    """Offset just after a leading front matter block (--- ... ---), else 0."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if 0 < end < 5000:
            nl = text.find("\n", end + 4)
            return len(text) if nl < 0 else nl + 1
    return 0


def read_doc(path: str) -> str | None:
    """Text to index, or None for a binary / unreadable file. CSV: the first rows; JSON: small files."""
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None
    text = raw.decode("utf-8", errors="replace")
    ext = p.suffix.lower()
    if ext == ".csv":
        return "\n".join(text.splitlines()[:CSV_ROWS + 1])
    if ext == ".json":
        if len(raw) > JSON_MAX:
            return None
        try:
            return json.dumps(json.loads(text), ensure_ascii=False, indent=1)
        except Exception:  # noqa: BLE001
            return text
    return text


HEADING_RX = re.compile(r"^#{1,6}\s+(.+)$")


def chunk_text(text: str, target: int = 1000, max_len: int = 1200, overlap: int = 120) -> list[tuple[int, int, str]]:
    """Split into (start, end, heading) chunks of ~target chars: a new chunk at every heading,
    paragraphs packed up to max_len, long paragraphs cut at sentence ends, `overlap` chars of
    the previous chunk repeated at the start of the next one inside the same section."""
    if not text.strip():
        return []
    # Paragraph spans with the heading in force.
    spans: list[tuple[int, int, str, bool]] = []   # start, end, heading, starts_section
    heading = ""
    pos = 0
    for block in re.split(r"(\n\s*\n)", text):
        start, end = pos, pos + len(block)
        pos = end
        if not block.strip():
            continue
        first = block.strip().splitlines()[0]
        m = HEADING_RX.match(first)
        new_sec = bool(m)
        if m:
            heading = m.group(1).strip()[:120]
        # Very long paragraphs: cut at sentence ends.
        s = start
        step = max(target // 2, max_len - overlap)   # room for the overlap when pieces are packed
        while end - s > max_len:
            cut = -1
            window = text[s:s + step]
            for rx in (r"[.!?]\s", r"\n", r"[;,]\s", r"\s"):
                ms = list(re.finditer(rx, window))
                ms = [x for x in ms if x.end() >= target * 0.5]
                if ms:
                    cut = s + ms[-1].end()
                    break
            if cut <= s:
                cut = s + step
            spans.append((s, cut, heading, new_sec))
            new_sec = False
            s = cut
        spans.append((s, end, heading, new_sec))
    chunks: list[tuple[int, int, str]] = []
    cur_s = cur_e = None
    cur_h = ""
    for s, e, h, new_sec in spans:
        if cur_s is not None and (new_sec or e - cur_s > max_len or (cur_e - cur_s >= target)):
            chunks.append((cur_s, cur_e, cur_h))
            if not new_sec and overlap and cur_e - cur_s > overlap:
                ov = max(cur_s, cur_e - overlap)
                sp = text.find(" ", ov, cur_e)
                cur_s = sp + 1 if 0 <= sp < cur_e else ov
                if e - cur_s > max_len:
                    cur_s = s
            else:
                cur_s = s
            cur_e, cur_h = e, h
            continue
        if cur_s is None:
            cur_s, cur_h = s, h
        cur_e = e
    if cur_s is not None:
        chunks.append((cur_s, cur_e, cur_h))
    return [(s, e, h) for s, e, h in chunks if text[s:e].strip()]


def preview(text: str, n: int = 220) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def doc_title(rel: str) -> str:
    stem = Path(rel).stem
    stem = re.sub(r"\s+[0-9a-f]{32}$", "", stem)          # Notion export id suffix
    return stem.replace("_", " ").strip() or rel


# --------------------------------------------------------------------------- project index: storage

def support_dir() -> Path:
    """PB-168: the folder for project indexes: $LT_SUPPORT_DIR, else ~/Library/Application Support/LiveTips. Every
    build on this Mac shares one: the index is a cache of the project folder, so a side-by-side build's folder
    (LiveTips-<x>, PB-155) maps to its sibling LiveTips, and the app, the recorder, `lt` and the Cowork skill all
    find it without being told. Pinned to IndexLocation.support in LiveTipsCore."""
    d = os.environ.get("LT_SUPPORT_DIR")
    p = Path(d).expanduser() if d else Path("~/Library/Application Support/LiveTips").expanduser()
    return p.parent / "LiveTips" if p.name.startswith("LiveTips-") else p


def index_key(root) -> str:
    """PB-168: the folder name of a project's index, from its root path alone (so the app, the recorder, `lt` and the
    Cowork skill agree without a shared registry): `<safe folder name>-<12 hex of sha256(real path, NFC)>`.
    Moving the project folder gives a new key and one rebuild. Pinned to IndexLocation.key in LiveTipsCore."""
    import unicodedata
    real = unicodedata.normalize("NFC", os.path.realpath(os.path.expanduser(str(root))))
    digest = hashlib.sha256(real.encode("utf-8")).hexdigest()[:12]
    base = unicodedata.normalize("NFC", os.path.basename(real.rstrip("/")))
    safe = "".join(c if (c.isascii() and (c.isalnum() or c in "._-")) else "_" for c in base).lstrip(".")[:40]
    return f"{safe or 'project'}-{digest}"


def index_dir(root) -> Path:
    """PB-168: <support>/index/<key>, never inside the project folder (Google Drive and the like would sync it).
    $LT_INDEX_DIR replaces <support>/index (tests use it so they never touch the real support folder)."""
    base = os.environ.get("LT_INDEX_DIR")
    return (Path(base).expanduser() if base else support_dir() / "index") / index_key(root)


class IndexBusy(Exception):
    pass


class IndexLock:
    """An exclusive flock on <index>/lock, so the recorder thread and the CLI never write at once.
    wait=0: fail at once (IndexBusy) when someone else holds it."""

    def __init__(self, dirpath: Path, wait: float = 0.0):
        self.path = Path(dirpath) / "lock"
        self.wait = float(wait)
        self.f = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.path, "a+", encoding="utf-8")
        if fcntl is None:
            return self
        deadline = time.time() + self.wait
        while True:
            try:
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() >= deadline:
                    self.f.close()
                    self.f = None
                    raise IndexBusy("the project index is being updated by another process") from None
                time.sleep(0.2)

    def __exit__(self, *exc):
        if self.f is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
            finally:
                self.f.close()
                self.f = None


def _write_atomic_bytes(path: Path, write_fn) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            write_fn(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class ProjectIndex:
    """Chunk vectors of a project folder (plus optional extra dirs) under <support>/index/<key>/ (PB-168, index_dir):
      manifest.json         version, model, dim, gen, files {abs path: mtime, size, rel, n, last_edited}
      vectors-<gen>.npy     float16 [chunks, dim], rows grouped by file
      meta-<gen>.jsonl      one line per row: path, rel, start, end, heading, preview, last_edited
    A commit writes the new generation files, then replaces manifest.json (atomic), then removes
    generations older than the previous one, so a reader never sees a half-written index.
    PB-168: an old <root>/.livetips-index/ is read while the new folder has no index yet, and the first update
    starts from its rows (no new embeddings for unchanged files). The old folder is never written or deleted."""

    def __init__(self, root, extras=(), client: OllamaClient | None = None, model: str | None = None):
        self.root = Path(root).expanduser().resolve()
        self.extras = [Path(x).expanduser().resolve() for x in (extras or []) if x]
        self.dir = index_dir(self.root)
        self.legacy_dir = self.root / INDEX_DIR
        self.client = client
        self.model = model or (client.model if client else DEFAULT_MODEL)
        self.manifest: dict = {}
        self.vecs: np.ndarray | None = None
        self.meta: list[dict] = []
        self.gen_loaded = None
        self.loaded_from: Path | None = None

    def read_dir(self) -> Path:
        """The folder to read: the new one once it has a manifest, else an old <root>/.livetips-index with one."""
        if (self.dir / "manifest.json").exists() or not (self.legacy_dir / "manifest.json").exists():
            return self.dir
        return self.legacy_dir

    # ---- read side
    def roots(self) -> list[tuple[Path, str]]:
        out = [(self.root, "")]
        for x in self.extras:
            if x != self.root:
                out.append((x, x.name))
        return out

    def read_manifest(self, d: Path | None = None) -> dict:
        try:
            m = json.loads(((d or self.read_dir()) / "manifest.json").read_text(encoding="utf-8"))
            return m if isinstance(m, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def load(self, force: bool = False) -> bool:
        """Load (or reload when the generation or the folder changed). False when there is no usable index."""
        for _ in range(3):
            d = self.read_dir()
            m = self.read_manifest(d)
            if not m or m.get("version") != INDEX_VERSION:
                self.manifest, self.vecs, self.meta, self.gen_loaded, self.loaded_from = m or {}, None, [], None, None
                return False
            gen = m.get("gen")
            if gen == self.gen_loaded and d == self.loaded_from and not force:
                return True
            try:
                # Windows: read into memory, not mapped. A mapped file cannot be deleted or replaced there, so the
                # old-generation cleanup and moving or removing the index folder would fail while a reader is open.
                vecs = np.load(d / f"vectors-{gen}.npy", mmap_mode=None if os.name == "nt" else "r") if m.get("chunks") else \
                    np.zeros((0, int(m.get("dim") or 0)), dtype=np.float16)
                meta = []
                if m.get("chunks"):
                    with open(d / f"meta-{gen}.jsonl", encoding="utf-8") as f:
                        meta = [json.loads(l) for l in f if l.strip()]
                if len(meta) != len(vecs):
                    raise ValueError("meta and vectors differ")
            except Exception:  # noqa: BLE001   (a commit replaced the files under us: retry)
                time.sleep(0.1)
                continue
            self.manifest, self.vecs, self.meta, self.gen_loaded, self.loaded_from = m, vecs, meta, gen, d
            return True
        return False

    def counts(self) -> tuple[int, int]:
        m = self.manifest or self.read_manifest()
        return len(m.get("files") or {}), int(m.get("chunks") or 0)

    def search_vec(self, q, k: int = 5, min_score: float | None = None) -> list[dict]:
        if self.vecs is None or not len(self.meta):
            return []
        if self.vecs.shape[1] != len(q):
            return []
        out = []
        per_file: dict[str, int] = {}
        for i, s in topk(q, self.vecs, k * 3, min_score):
            r = dict(self.meta[i])
            if per_file.get(r["path"], 0) >= 2:       # at most 2 chunks of one file
                continue
            per_file[r["path"]] = per_file.get(r["path"], 0) + 1
            r["score"] = round(s, 4)
            out.append(r)
            if len(out) >= k:
                break
        return out

    def search(self, query: str, k: int = 5, timeout: float = 15.0) -> list[dict]:
        if not self.load():
            return []
        if self.manifest.get("model") != self.model:
            raise SemanticError(f"the index was built with {self.manifest.get('model')}, not {self.model}: run lt index --rebuild")
        q = self.client.embed([query], timeout=timeout)[0]
        return self.search_vec(q, k)

    # ---- write side
    def update(self, rebuild: bool = False, batch: int = 16, should_yield=None, yield_sleep: float = 0.5,
               pause_s: float = 0.0, max_chunks: int | None = None, stop=None, progress=None,
               lock_wait: float = 0.0, exclude: set[str] | None = None, timeout: float = 60.0,
               checkpoint_s: float = 0.0, settle_s: float = 0.0, now=None, after_batch=None) -> dict:
        """Index new and changed files (by mtime + size), drop removed ones, commit atomically.
        Files are processed newest first. Returns a summary dict; raises IndexBusy or SemanticError
        (work done before an embedding error is committed). When `stop` is set the loop ends after the
        current file and the work done so far is committed. checkpoint_s > 0 (0.9.6) also commits every
        so many seconds, so a long first build killed halfway does not start over.
        PB-273: settle_s > 0 skips a file changed less than settle_s ago (still being written: a brief, a
        transcript); it keeps its old rows, counts in "unsettled" (not in remaining_files, so a caller that loops
        on remaining_files does not spin) and "settle_in_s" says when the first of them settles (update_settled
        waits for it). now() is the wall clock for that rule. after_batch() runs after every embedding request
        (lt index: CpuBudget.after_batch)."""
        t0 = time.time()
        summary = {"new": 0, "changed": 0, "removed": 0, "chunks_added": 0, "files": 0, "chunks": 0,
                   "remaining_files": 0, "seconds": 0.0, "committed": False, "chunks_reused": 0,
                   "unsettled": 0, "settle_in_s": 0.0}
        with IndexLock(self.dir, wait=lock_wait):
            self.load(force=True)
            m = self.manifest if not rebuild else {}
            if m and (m.get("model") != self.model):
                m = {}                                   # another model: start over
            old_files: dict = dict(m.get("files") or {})
            # Current rows per file (kept until a file is re-embedded).
            rows: dict[str, tuple[list[dict], np.ndarray]] = {}
            if m and self.vecs is not None and len(self.meta):
                start = 0
                order = []
                for i, r in enumerate(self.meta):
                    if i == 0 or r["path"] != self.meta[i - 1]["path"]:
                        order.append(i)
                order.append(len(self.meta))
                for a, b in zip(order, order[1:]):
                    rows[self.meta[a]["path"]] = (self.meta[a:b], np.asarray(self.vecs[a:b], dtype=np.float16))
                del start
            # 0.16.2: vectors by the hash of the chunk's embed input, so a changed file re-embeds only the chunks
            # whose text changed and a moved or renamed file none. Rows written before 0.16.2 have no "h" and pay once.
            reuse: dict[str, np.ndarray] = {}
            for metas_, vv in rows.values():
                for r, vrow in zip(metas_, vv):
                    if r.get("h"):
                        reuse[r["h"]] = vrow
            files_now = {}
            for ap, rel, st in iter_files(self.roots(), exclude):
                files_now[ap] = (rel, st)
            removed = [p for p in old_files if p not in files_now]
            todo = []
            wall = (now or time.time)()
            settle_in = []
            for ap, (rel, st) in files_now.items():
                o = old_files.get(ap)
                if o and o.get("mtime") == st.st_mtime and o.get("size") == st.st_size:
                    continue
                age = wall - st.st_mtime
                if settle_s and -2.0 <= age < settle_s:      # still being written (a future mtime counts as settled)
                    settle_in.append(settle_s - max(0.0, age))
                    continue
                todo.append((st.st_mtime, ap, rel, st, bool(o)))
            summary["unsettled"] = len(settle_in)
            summary["settle_in_s"] = round(min(settle_in), 1) if settle_in else 0.0
            todo.sort(key=lambda x: -x[0])
            for p in removed:
                old_files.pop(p, None)
                rows.pop(p, None)
            summary["removed"] = len(removed)
            dim = int(m.get("dim") or 0) or None
            added = 0
            reused = 0
            # PB-168: rows read from an old <root>/.livetips-index are always committed to the new folder
            from_legacy = bool(self.manifest) and self.loaded_from == self.legacy_dir
            dirty = bool(removed) or (rebuild and bool(self.manifest)) or from_legacy
            done_files = 0
            last_commit = time.time()
            for n_done, (_mt, ap, rel, st, existed) in enumerate(todo):
                if stop is not None and stop.is_set():
                    break
                if max_chunks is not None and added >= max_chunks:
                    break
                text = read_doc(ap)
                info = {"mtime": st.st_mtime, "size": st.st_size, "rel": rel, "n": 0}
                if text is None:
                    old_files[ap] = info
                    rows.pop(ap, None)
                    dirty = True
                    done_files += 1
                    continue
                le = front_date(text)
                if le:
                    info["last_edited"] = le
                body = front_end(text)
                ch = [(s + body, e + body, h) for s, e, h in chunk_text(text[body:])]
                title = doc_title(rel)
                inputs = [f"{title}{' > ' + h if h else ''}\n{text[s:e].strip()}" for s, e, h in ch]
                keys = [text_hash(t, self.model) for t in inputs]
                need = [i for i, k in enumerate(keys) if k not in reuse]
                vec_parts = []
                try:
                    for j in range(0, len(need), max(1, batch)):
                        while should_yield is not None and should_yield():
                            if stop is not None and stop.is_set():
                                break
                            time.sleep(yield_sleep)
                        if stop is not None and stop.is_set():
                            break
                        vec_parts.append(self.client.embed([inputs[i] for i in need[j:j + batch]], timeout=timeout,
                                                           use_cache=False))
                        if pause_s:
                            time.sleep(pause_s)
                        if after_batch is not None:
                            after_batch()
                except SemanticError:
                    if dirty or added:
                        self._commit(old_files, rows, dim)
                    raise
                if stop is not None and stop.is_set() and len(vec_parts) * max(1, batch) < len(need):
                    break
                if ch:
                    got = np.concatenate(vec_parts).astype(np.float16) if vec_parts else None
                    fresh = {i: got[n] for n, i in enumerate(need)}
                    for i, row in fresh.items():
                        reuse[keys[i]] = row
                    v = np.stack([fresh[i] if i in fresh else reuse[keys[i]] for i in range(len(ch))]).astype(np.float16)
                    dim = v.shape[1]
                    meta = [{"path": ap, "rel": rel, "start": s, "end": e, "heading": h,
                             "preview": preview(text[s:e]), "last_edited": le, "mtime": st.st_mtime, "h": k}
                            for (s, e, h), k in zip(ch, keys)]
                    rows[ap] = (meta, v)
                else:
                    rows.pop(ap, None)
                info["n"] = len(ch)
                old_files[ap] = info
                added += len(need)                       # chunks actually embedded (the cost)
                reused += len(ch) - len(need)
                dirty = True
                done_files += 1
                summary["changed" if existed else "new"] += 1
                if progress:
                    progress(n_done + 1, len(todo), rel, len(ch))
                if checkpoint_s and time.time() - last_commit >= checkpoint_s:
                    self._commit(old_files, rows, dim)
                    last_commit = time.time()
            summary["chunks_added"] = added
            summary["chunks_reused"] = reused
            summary["remaining_files"] = len(todo) - done_files
            if dirty:
                self._commit(old_files, rows, dim)
                summary["committed"] = True
            elif not self.manifest:
                self._commit(old_files, rows, dim)       # an empty project: write an empty index
                summary["committed"] = True
            self.load(force=True)
        summary["files"], summary["chunks"] = self.counts()
        summary["seconds"] = round(time.time() - t0, 2)
        return summary

    def _commit(self, files: dict, rows: dict, dim: int | None) -> None:
        old = self.read_manifest(self.dir)               # PB-168: only the new folder is ever written
        gen = int(old.get("gen") or 0) + 1
        order = [p for p in sorted(rows, key=lambda p: files.get(p, {}).get("rel", p)) if p in files]
        metas = [r for p in order for r in rows[p][0]]
        vecs = np.concatenate([rows[p][1] for p in order]).astype(np.float16) if order else \
            np.zeros((0, dim or 0), dtype=np.float16)
        if len(vecs):
            dim = int(vecs.shape[1])
        self.dir.mkdir(parents=True, exist_ok=True)
        _write_atomic_bytes(self.dir / f"vectors-{gen}.npy", lambda f: np.save(f, vecs))
        _write_atomic_bytes(self.dir / f"meta-{gen}.jsonl",
                            lambda f: f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in metas).encode("utf-8")))
        man = {"version": INDEX_VERSION, "model": self.model, "dim": dim, "gen": gen, "root": str(self.root),
               "extras": [str(x) for x in self.extras], "chunks": len(metas), "files": files,
               "updated": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
        _write_atomic_bytes(self.dir / "manifest.json",
                            lambda f: f.write(json.dumps(man, ensure_ascii=False).encode("utf-8")))
        for p in self.dir.glob("vectors-*.npy"):
            g = p.stem.split("-")[-1]
            if g.isdigit() and int(g) < gen - 1:
                for q in (p, self.dir / f"meta-{g}.jsonl"):
                    try:
                        q.unlink()
                    except OSError:
                        pass


# --------------------------------------------------------------------------- plain text fallback

def text_search(roots: list[tuple[Path, str]], query: str, k: int = 5) -> list[dict]:
    """Substring search (no model): score = query words found, phrase bonus; newest first on ties."""
    words = [w for w in re.findall(r"[\w'’-]{3,}", query.lower())]
    phrase = query.strip().lower()
    if not words and not phrase:
        return []
    hits = []
    for ap, rel, st in iter_files(roots):
        text = read_doc(ap)
        if not text:
            continue
        low = text.lower()
        score = sum(1 for w in set(words) if w in low)
        if phrase and len(phrase) > 3 and phrase in low:
            score += 3
        if not score:
            continue
        pos = low.find(phrase) if phrase in low else min((low.find(w) for w in words if w in low), default=0)
        a = max(0, pos - 80)
        hits.append({"path": ap, "rel": rel, "score": float(score), "start": a, "end": a + 260,
                     "preview": preview(text[a:a + 260]), "last_edited": front_date(text), "mtime": st.st_mtime})
    hits.sort(key=lambda h: (-h["score"], -h["mtime"]))
    return hits[:k]


def hit_date(h: dict) -> str:
    if h.get("last_edited"):
        return str(h["last_edited"])
    try:
        return dt.datetime.fromtimestamp(float(h.get("mtime"))).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return "?"
