"""Built-in local embedding engine for Live Tips (bge-m3 int8, ONNX Runtime, CPU).

Serves the small part of the Ollama HTTP API the recorder core and `lt` use, so the core needs no
code change: it only points `ollama_url` at this server.

  GET  /api/version   -> {"version": "livetips-embedded-1"}
  GET  /api/tags      -> {"models": [{"name": "bge-m3:latest"}]}
  GET  /api/ps        -> {"models": [{"name": "bge-m3", "size": <rss bytes>}]}
  GET  /api/keepalive -> {"ok": true}   (0.26.3: counts as use; lt index sends it while it waits)
  GET  /api/priority?mode=interactive|background -> {"ok": true, "priority": mode}   (PB-166)
  GET  /api/release?after=40 -> {"ok", "released_s"}   (PB-272: the call ended, quit after 40 s without use)
  GET  /api/hold      -> {"ok": true, "released_s": null}   (PB-272: a call holds it; PB-474: the call's quiet time)
  POST /api/embed     {"model", "input": str | [str]} -> {"model", "embeddings": [[...]]}
  POST /api/embeddings {"model", "prompt": str}      -> {"embedding": [...]}

Listens on 127.0.0.1 only. Text in, vectors out; nothing leaves the Mac.

  python -m livetips_m0.embed_server --model-dir <dir with model_quantized.onnx and tokenizer.json> [--port 11435]
                                     [--idle-exit <seconds>]

0.26.3 (owner, 20.11): with --idle-exit the server quits after that many seconds without an embedding request or a
keepalive (status calls such as /api/version do not count), so the model does not hold memory and CPU for days after a
call. It binds the port before it loads the model: a second copy started at the same moment exits at once instead of
loading the model twice. The app and the recorder core start it again when they need it (semantic.wake_builtin).

PB-166 (owner, 02.12): bge-m3 ran at 184% CPU for 2.5 h and the Mac froze. The server now takes its threads, the
macOS background band and low-priority disk IO from rules/index.yaml > gentle > embed_server whoever starts it (the
app, the core's launcher, the skill); idle ONNX threads no longer spin, and the model lock is taken per batch of 16.
While a call, a preparation or a Meeting Sheet build needs it, the app lifts the band (/api/priority).

PB-273 (owner, 15.12): on the tester's MacBook Air the CPU model embedded 0.1-0.2 chunks a second. On Apple Silicon the
server can run the same bge-m3 through CoreML (Neural Engine or GPU, rules/index.yaml > gentle > embed_server >
backend). It always starts on the CPU model (as before, so a live line never waits for a CoreML compile), then loads
models/bge-m3-int8/model_fp16.onnx through ONNX Runtime's CoreML provider in the background and moves to it only when
the probe texts (CHECK: short lines and long synthetic texts reaching every bucket) give the same vectors as the CPU
model (each cosine at least accel_min_cosine, every pair score within accel_max_pair_diff, overall and per bucket), so
the vectors already in every index stay valid. A CoreML error at run time goes back to the CPU model for the rest of
the server's life and prints one JSON line (the error class only). Every /api/embed reply and /api/version carry "backend" and "cpu_s" (the
server's CPU seconds so far): the passes use it for the indexer CPU budget (gentle > budget > indexer_cpu_pct).

PB-473 (30.12): on the owner's M1 Max the int8 CPU session rests at about 940 MB and ONNX Runtime keeps the largest
model call's buffers for the server's life (one request of 16 texts of 512 tokens: about 1.71 GB). A call on the CPU
model now holds at most MAX_CALL_TOKENS padded tokens (texts x the longest of them): that request peaks at about
1.32 GB in the same time. Up to 8 texts (live lines, the index pass) and up to 16 texts of at most 256 tokens are one
call as before, so their vectors are the same (int8 vectors move a little with what shares the call).

PB-474 (31.12): a call's hold no longer counts as use. The recorder holds every 30 s and the Mac app sent a keepalive a
minute, so the engine stayed for the whole of every Full call, also when the call had nothing to match. Now the first
hold of a call counts as use, later holds only say the call is on, and the engine quits after the call's quiet time
without an embedding request (rules/index.yaml > call_quiet: longer when its own start was slow). The next request
starts it again through the core's launcher (semantic.wake_builtin) and the recorder keeps its lines meanwhile.
"""
from __future__ import annotations

import time

T_IMPORT = time.monotonic()         # PB-474: the start counts from here (numpy and the runtime are imported below)

import argparse
import json
import os
import platform as _platform
try:
    import resource
except ImportError:                 # Windows
    resource = None
import select
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer as _ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

try:
    from . import gentle as G
except ImportError:                 # run as a plain script
    from livetips_m0 import gentle as G

VERSION = "livetips-embedded-4"     # 2: /api/version gives pid and idle_exit_s, /api/keepalive; 3 (PB-166): /api/priority
                                    # 4 (PB-272): /api/release, /api/hold
MODEL_NAME = "bge-m3"
BATCH = 16
MAX_TOKENS = 512                    # the tokenizer cuts every text here
MAX_CALL_TOKENS = 8 * MAX_TOKENS    # PB-473: padded tokens of one CPU model call (texts x the longest of them)


def plan_calls(lengths, batch: int = BATCH, max_tokens: "int | None" = MAX_CALL_TOKENS) -> list:
    """PB-473: positions of `lengths` (token counts, in request order) grouped into model calls of at most `batch`
    texts and, when max_tokens is set, at most max_tokens padded tokens (texts x the longest in the call). One text
    always makes a call."""
    groups, cur, top = [], [], 0
    for i, n in enumerate(lengths):
        n = max(1, int(n))
        if cur and (len(cur) >= batch or (max_tokens and (len(cur) + 1) * max(top, n) > max_tokens)):
            groups.append(cur)
            cur, top = [], 0
        cur.append(i)
        top = max(top, n)
    if cur:
        groups.append(cur)
    return groups


class ClientLeft(Exception):
    """PB-350: the client of this request closed its connection (it timed out); the rest of the work is not done."""


_probe = threading.local()          # the request thread's "has the client left" check (set by the handler)


def check_client() -> None:
    """Raises ClientLeft when the request being served by this thread has no client any more. Called before each model
    batch, the point where it can be known; no probe (a script, a test) never raises."""
    fn = getattr(_probe, "fn", None)
    if fn is not None and fn():
        raise ClientLeft()


class Engine:
    max_call_tokens: "int | None" = MAX_CALL_TOKENS     # PB-473: the int8 session keeps its largest call's buffers

    def __init__(self, model_dir: Path, threads: int = 0, inter_op: int = 1, spinning: bool = False):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        model = model_dir / "model_quantized.onnx"
        if not model.exists():
            raise SystemExit(f"model not found: {model}")
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if threads:
            so.intra_op_num_threads = threads
        # PB-166: one inter-op thread, and idle threads sleep instead of spinning on a core between requests
        if inter_op:
            so.inter_op_num_threads = inter_op
        if not spinning:
            so.add_session_config_entry("session.intra_op.allow_spinning", "0")
            so.add_session_config_entry("session.inter_op.allow_spinning", "0")
        self.sess = ort.InferenceSession(str(model), so, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(max_length=512)
        self.tok.enable_padding()
        self.inputs = [i.name for i in self.sess.get_inputs()]
        self.lock = threading.Lock()

    def _run(self, texts: list[str]) -> np.ndarray:
        enc = self.tok.encode_batch(texts)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        out = self.sess.run(None, feed)[0]
        v = (out[:, 0, :] if out.ndim == 3 else out).astype(np.float32)   # bge-m3 dense = CLS token
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)

    def token_counts(self, texts: list[str]) -> list[int]:
        """Tokens of each text after truncation (PB-273: which BUCKETS the probe reaches)."""
        return [int(sum(e.attention_mask)) for e in self.tok.encode_batch(texts)]

    def embed(self, texts: list[str]) -> np.ndarray:
        # Short texts first in each batch keeps padding small (live queries are one short line).
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        res: list[np.ndarray | None] = [None] * len(texts)
        budget = self.max_call_tokens
        if budget and len(order) * MAX_TOKENS > budget:     # PB-473: up to 8 texts always fit, no tokenizer pass
            counts = self.token_counts([texts[i] or " " for i in order])
        else:
            counts = [1] * len(order)
        for g in plan_calls(counts, BATCH, budget):
            idx = [order[k] for k in g]
            with self.lock:                 # PB-166: per batch, so a live or preparation line never waits for a bulk request
                check_client()              # PB-350: the client may have timed out while this waited for the lock
                vec = self._run([texts[i] or " " for i in idx])
            for j, i in enumerate(idx):
                res[i] = vec[j]
        return np.stack(res) if res else np.zeros((0, 1024), dtype=np.float32)


class ThreadingHTTPServer(_ThreadingHTTPServer):
    # W3: on Windows SO_REUSEADDR lets a second copy bind a port that is in use; the port check below relies on the bind
    # failing, as it does on macOS
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        # PB-350: a client that left (timeout) is not an error worth a traceback; others keep the default report
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            GONE.count("late")
            return
        super().handle_error(request, client_address)


def _win_peak_working_set() -> int:
    """The peak working set of this process on Windows (GetProcessMemoryInfo), 0 when it cannot be read."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    try:
        c = Counters()
        c.cb = ctypes.sizeof(c)
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        fn = k32.K32GetProcessMemoryInfo
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        return int(c.PeakWorkingSetSize) if fn(k32.GetCurrentProcess(), ctypes.byref(c), c.cb) else 0
    except (OSError, AttributeError):
        return 0


# ---------------------------------------------------------------- PB-273: CoreML (Neural Engine or GPU)

ACCEL_FILES = ("model_fp16.onnx",)          # the same bge-m3 (Xenova/bge-m3 onnx/), half precision, next to the int8
BUCKETS = (64, 128, 256, 512)               # fixed sequence lengths: CoreML compiles a shape once, not every new length
# The probe of the vector check: short synthetic lines in the call languages (never call text).
PROBE = [
    "When is the release of the payment module?", "Коли буде готовий реліз платіжного модуля?",
    "¿Cuándo es el lanzamiento del módulo de pagos?", "The client asked for a demo of the dashboard on Friday",
    "Хто відповідає за міграцію бази даних?", "We need to estimate the effort for the CRM integration",
    "Бюджет на квартал вже погоджений", "Can you share the updated roadmap?", "Our velocity dropped in the last sprint",
    "Ризик: ключовий розробник іде у відпустку", "The contract renewal is due next month", "OK, thanks, bye",
    "Нам треба погодити скоуп другої фази", "Please send me the meeting notes",
    "## Risks\nThe pilot may slip a week if the vendor answers late. Emily owns the follow-up with legal.",
    "# Project Orbit\nMike leads the pilot with five seats; the review is on day ten and the budget is approved.",
]

# Review r1: index chunks are 1000-1200 characters (semantic.chunk_text), buckets 256 and 512, and the int8 CPU model
# and the fp16 CoreML model differ most on long inputs. So the check also embeds long synthetic texts, English and
# Ukrainian, about 100, 200 and 380 tokens (buckets 128, 256, 512) and one past 512 (the truncation path).
# SwitchEngine.upgrade counts their tokens with the real tokenizer and stays on the CPU model when a bucket is missed.
_EN = [
    "Mike opened the weekly review of Project Orbit with the status of the pilot.",
    "Emily said the vendor confirmed the second batch of devices for the end of the month.",
    "The integration with the billing service is blocked until the test account is approved.",
    "Mike asked who owns the data migration plan and when the dry run is scheduled.",
    "Emily will send the updated roadmap to the steering group before Thursday.",
    "The team agreed to move the reporting dashboard to the second phase of the project.",
    "Velocity dropped by a fifth in the last sprint because two engineers were on support duty.",
    "The client wants a short demo of the onboarding flow on Friday morning.",
    "Mike reminded everyone that the security review must close before the pilot starts.",
    "Emily proposed a fixed weekly slot for questions from the legal team.",
    "The budget for the next quarter is approved, but travel is limited to one trip.",
    "Risks: the vendor may answer late, and the key developer is on vacation in two weeks.",
    "Action items: Mike drafts the rollout checklist, Emily books the training rooms.",
    "The contract renewal is due next month and needs the usage report from the pilot.",
    "Everyone agreed to keep the scope of the first release small and ship it on time.",
    "The next review is on day ten of the pilot, with the numbers from the first five seats.",
]
_UK = [
    "Mike відкрив щотижневий огляд проєкту Orbit статусом пілоту.",
    "Emily сказала, що постачальник підтвердив другу партію пристроїв на кінець місяця.",
    "Інтеграція з білінгом заблокована, поки не погодять тестовий акаунт.",
    "Mike запитав, хто відповідає за план міграції даних і коли пробний запуск.",
    "Emily надішле оновлену дорожню карту керівній групі до четверга.",
    "Команда домовилася перенести дашборд звітів на другу фазу проєкту.",
    "Швидкість команди впала на п'яту частину, бо двоє інженерів були на підтримці.",
    "Клієнт хоче коротке демо онбордингу в п'ятницю зранку.",
    "Mike нагадав, що перевірка безпеки має закритися до старту пілоту.",
    "Emily запропонувала постійний щотижневий слот для питань юристів.",
    "Бюджет на наступний квартал погоджено, але поїздки обмежено однією.",
    "Ризики: постачальник може відповісти пізно, ключовий розробник іде у відпустку.",
]


def _compose(lines: list, chars: int, start: int) -> str:
    """Whole lines, at most `chars` characters (so a target in the middle of a bucket stays there)."""
    out, k, n = [], start, 0
    while n + len(lines[k % len(lines)]) + 1 <= chars:
        out.append(lines[k % len(lines)])
        n += len(out[-1]) + 1
        k += 1
    return " ".join(out)


# Targets in the middle of each bucket at about 4.5 characters a token (English) and 3.8 (Ukrainian); the server
# counts the real tokens and the Mac bench prints them (probe_tokens).
PROBE_LONG = [_compose(_EN, 420, 0), _compose(_UK, 360, 3),          # bucket 128 (about 90 tokens)
              _compose(_EN, 850, 5), _compose(_UK, 720, 7),          # bucket 256 (about 190)
              _compose(_EN, 1700, 2), _compose(_UK, 1400, 1),        # bucket 512 (about 370): an index chunk
              _compose(_EN, 3000, 9)]                                # past 512 tokens: truncated on both models
CHECK = PROBE + PROBE_LONG                  # what upgrade() and the Mac bench compare


def bucket(n: int) -> int:
    for b in BUCKETS:
        if n <= b:
            return b
    return BUCKETS[-1]


def accel_file(model_dir) -> "Path | None":
    for name in ACCEL_FILES:
        p = Path(model_dir) / name
        if p.is_file():
            return p
    return None


def pick_backend(want: str, model_dir, platform: "str | None" = None, machine: "str | None" = None,
                 accel_file=None) -> str:
    """"coreml" on Apple Silicon with the half precision model next to the int8 one, unless the rules say cpu."""
    find = accel_file or globals()["accel_file"]
    platform = platform or sys.platform
    machine = machine or _platform.machine()
    if str(want or "auto") not in ("auto", "coreml"):
        return "cpu"
    if platform != "darwin" or machine != "arm64":
        return "cpu"
    return "coreml" if find(model_dir) is not None else "cpu"


def missing_buckets(token_counts) -> list:
    """The BUCKETS no probe text falls into (token counts from the real tokenizer)."""
    hit = {bucket(int(n)) for n in token_counts}
    return [b for b in BUCKETS if b not in hit]


def embed_by_bucket(eng, texts, token_counts) -> np.ndarray:
    """Embeds texts one bucket at a time (one call per bucket, each under BATCH texts), so CoreML runs every bucket's
    own padded shape: a mixed batch is padded to its longest text and would test only the 512 shape."""
    out: list = [None] * len(texts)
    for b in BUCKETS:
        idx = [i for i, n in enumerate(token_counts) if bucket(int(n)) == b]
        for s in range(0, len(idx), BATCH):
            part = idx[s:s + BATCH]
            vec = eng.embed([texts[i] for i in part])
            for j, i in enumerate(part):
                out[i] = vec[j]
    return np.stack(out) if out else np.zeros((0, 1024), dtype=np.float32)


def same_space(ref, got, min_cos: float, max_pair_diff: float):
    """(ok, numbers): the accelerated vectors are the CPU model's within tolerance, so the stored vectors stay valid."""
    a, b = np.asarray(ref, dtype=np.float32), np.asarray(got, dtype=np.float32)
    if a.shape != b.shape or a.ndim != 2 or not len(a):
        return False, {"error": "shape %s vs %s" % (a.shape, b.shape)}
    a = a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    b = b / np.maximum(np.linalg.norm(b, axis=1, keepdims=True), 1e-12)
    cos = (a * b).sum(1)
    iu = np.triu_indices(len(a), 1)
    pair = np.abs((a @ a.T)[iu] - (b @ b.T)[iu]) if len(a) > 1 else np.zeros(1, dtype=np.float32)
    stats = {"cos_min": round(float(cos.min()), 4), "cos_mean": round(float(cos.mean()), 4),
             "pair_diff_max": round(float(pair.max()), 4), "n": int(len(a))}
    return bool(cos.min() >= min_cos and pair.max() <= max_pair_diff), stats


class CoreMLEngine(Engine):
    """bge-m3 half precision through ONNX Runtime's CoreML provider (MLProgram; compute units ALL by default, so CoreML
    picks the Neural Engine or the GPU). Batches are padded to a fixed length (BUCKETS). Raises when CoreML is not
    there or does not take the model; SwitchEngine then stays on the CPU model."""
    max_call_tokens = None              # PB-473: fixed shapes (BUCKETS), calls of BATCH texts as before

    def __init__(self, model_dir: Path, units: str = "ALL", cache_dir: "Path | None" = None, threads: int = 1):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        model = accel_file(model_dir)
        if model is None:
            raise RuntimeError("no half precision model in %s" % model_dir)
        if "CoreMLExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("this ONNX Runtime has no CoreML provider")
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = max(1, int(threads or 1))
        so.inter_op_num_threads = 1
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts = {"ModelFormat": "MLProgram", "MLComputeUnits": units, "RequireStaticInputShapes": "0"}
        if cache_dir:
            Path(cache_dir).mkdir(parents=True, exist_ok=True)
            opts["ModelCacheDirectory"] = str(cache_dir)
        self.sess = ort.InferenceSession(str(model), so, providers=[("CoreMLExecutionProvider", opts),
                                                                     "CPUExecutionProvider"])
        if self.sess.get_providers()[:1] != ["CoreMLExecutionProvider"]:
            raise RuntimeError("CoreML did not take the model")
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(max_length=BUCKETS[-1])
        self.tok.no_padding()
        self.pad_id = self.tok.token_to_id("<pad>")
        self.pad_id = 1 if self.pad_id is None else int(self.pad_id)
        self.inputs = [i.name for i in self.sess.get_inputs()]
        self.lock = threading.Lock()
        self.units = units

    def _run(self, texts: list[str]) -> np.ndarray:
        enc = self.tok.encode_batch(texts)
        n = bucket(max(len(e.ids) for e in enc))
        ids = np.full((len(enc), n), self.pad_id, dtype=np.int64)
        mask = np.zeros((len(enc), n), dtype=np.int64)
        for k, e in enumerate(enc):
            ids[k, :len(e.ids)] = e.ids
            mask[k, :len(e.ids)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        out = self.sess.run(None, feed)[0]
        v = (out[:, 0, :] if out.ndim == 3 else out).astype(np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


class SwitchEngine:
    """The engine the server answers with: the CPU model first; upgrade() moves to an accelerated engine only when the
    probe reaches every bucket (BUCKETS, counted with the real tokenizer) and the vectors match, overall and inside
    every bucket; a failure of that engine at run time goes back to the CPU model, stays there and writes one line to
    log() (the error class only). After the move the CPU model is freed (about 600 MB); a fallback loads it again.
    setup_cpu_s is the CPU the upgrade itself spent (the CoreML compile): cpu_seconds() leaves it out, so the indexer
    budget does not pay for it."""

    def __init__(self, make_cpu, min_cos: float = 0.98, max_pair_diff: float = 0.03, probe=None, log=None):
        self.make_cpu = make_cpu
        self.min_cos, self.max_pair_diff = float(min_cos), float(max_pair_diff)
        self.probe = list(probe or CHECK)
        self.log = log
        self.lock = threading.Lock()
        self.cpu = make_cpu()
        self.accel = None
        self.backend = "cpu"
        self.check: "dict | None" = None
        self.fell_back: "str | None" = None
        self.setup_cpu_s = 0.0

    def _cpu(self):
        with self.lock:
            if self.cpu is None:
                self.cpu = self.make_cpu()
            return self.cpu

    def embed(self, texts):
        with self.lock:                 # fix r2: one snapshot, so a request racing the move finishes on the old
            a, cpu = self.accel, self.cpu   # CPU model instead of loading it again beside CoreML
        if a is None and cpu is not None:
            return cpu.embed(texts)
        if a is not None:
            try:
                return a.embed(texts)
            except ClientLeft:          # PB-350: not an engine failure: the CoreML engine stays
                raise
            except Exception as e:  # noqa: BLE001
                first = False
                with self.lock:
                    if self.accel is a:
                        self.accel, self.backend = None, "cpu"
                        self.fell_back = "%s: %s" % (type(e).__name__, str(e)[:200])
                        first = True
                if first and self.log is not None:
                    try:
                        self.log({"backend": "cpu", "fell_back": type(e).__name__})
                    except Exception:  # noqa: BLE001
                        pass
        return self._cpu().embed(texts)

    def _compare(self, ref, got, counts) -> dict:
        ok, stats = same_space(ref, got, self.min_cos, self.max_pair_diff)
        miss = missing_buckets(counts)
        ref, got = np.asarray(ref), np.asarray(got)
        per = {}
        for b in BUCKETS:
            idx = [i for i, n in enumerate(counts) if bucket(int(n)) == b]
            if not idx or ref.shape != got.shape:
                continue
            bok, bst = same_space(ref[idx], got[idx], self.min_cos, self.max_pair_diff)
            per[str(b)] = {"ok": bok, "n": len(idx), "cos_min": bst.get("cos_min"),
                           "pair_diff_max": bst.get("pair_diff_max")}
            ok = ok and bok
        return dict(stats, ok=bool(ok and not miss), buckets=per, missing_buckets=miss)

    def upgrade(self, name: str, make, busy=None) -> bool:
        """busy() True (a call or a preparation started, fix r2) between the compile and each check pass stops the
        upgrade: check = {"deferred": True}, the CPU model stays, the caller tries again later."""
        c0 = time.process_time()
        try:
            try:
                eng = make()
                if busy is not None and busy():
                    self.check = {"ok": False, "backend": name, "deferred": True}
                    return False
                cpu = self._cpu()
                count = getattr(eng, "token_counts", None) or getattr(cpu, "token_counts", None)
                if count is None:
                    raise RuntimeError("no tokenizer to check the probe buckets")
                counts = [int(n) for n in count(self.probe)]
                ref = embed_by_bucket(cpu, self.probe, counts)
                if busy is not None and busy():
                    self.check = {"ok": False, "backend": name, "deferred": True}
                    return False
                got = embed_by_bucket(eng, self.probe, counts)
            except Exception as e:  # noqa: BLE001
                self.check = {"ok": False, "backend": name, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
                return False
            self.check = dict(self._compare(ref, got, counts), backend=name)
            if self.check["ok"] and self.fell_back is None:
                with self.lock:
                    self.accel, self.backend, self.cpu = eng, name, None
            return bool(self.check["ok"] and self.backend == name)
        finally:
            self.setup_cpu_s += max(0.0, time.process_time() - c0)


def cpu_seconds(engine=None) -> float:
    """This process's CPU seconds so far, every thread (the indexer budget counts it), less the CPU of the CoreML
    preparation (SwitchEngine.setup_cpu_s): the compile is paid once, not by the pass that happens to run then."""
    return max(0.0, time.process_time() - float(getattr(engine, "setup_cpu_s", 0.0) or 0.0))


def rss_bytes() -> int:
    if resource is None:
        try:
            import psutil
            return int(psutil.Process().memory_info().peak_wset)
        except Exception:  # noqa: BLE001
            return _win_peak_working_set() if sys.platform == "win32" else 0
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(r if sys.platform == "darwin" else r * 1024)


class Activity:
    """When the server was last used (an embedding request or a keepalive).

    PB-272: after a call the recorder releases the server (GET /api/release?after=40): it quits once `after` seconds
    pass from the release (or from its last use after it) without use, so it does not hold ~730 MB for the full idle
    limit, and the call's quality check that starts up to 30 s later still finds it. Use after the release (the
    call's quality check, project memory) keeps it up while it works, with the short limit; a call's hold
    (GET /api/hold) brings the normal limit back. A request still running never lets it quit.

    PB-474: while a call holds it the limit is call_quiet_s (the server sets it from its own start, call_quiet_for).
    Only the first hold of a call (or the first after a release) counts as use: the recorder's hold every 30 s must
    not keep an engine the call does not use."""

    def __init__(self, idle_exit_s: float = 0.0, call_quiet_s: "float | None" = None):
        self.idle_exit_s = float(idle_exit_s or 0)
        self.call_quiet_s = self.idle_exit_s if call_quiet_s is None else float(call_quiet_s)
        self.start_s: "float | None" = None     # PB-474: from the import to the first answer (main sets it)
        self.held = False
        self.last = time.monotonic()
        self.released_s: "float | None" = None
        self.running = 0
        self._lock = threading.Lock()

    def touch(self) -> None:
        self.last = time.monotonic()

    def begin(self) -> None:
        with self._lock:
            self.running += 1
        self.touch()

    def end(self) -> None:
        with self._lock:
            self.running = max(0, self.running - 1)
        self.touch()

    def release(self, after_s: float) -> bool:
        """The short limit from now on. False (nothing changes) when the server is set to never quit."""
        if self.idle_exit_s <= 0:
            return False
        self.released_s = max(0.0, min(float(after_s), self.idle_exit_s))
        self.held = False
        self.touch()                    # fix r1: the short limit counts from the release, never from older use
        return True

    def hold(self) -> None:
        if not self.held or self.released_s is not None:
            self.touch()                # PB-474: a call never starts with an engine about to quit
        self.released_s = None
        self.held = True

    def limit(self) -> float:
        if self.released_s is not None:
            return self.released_s
        return self.call_quiet_s if self.held else self.idle_exit_s

    def idle_for(self) -> float:
        return time.monotonic() - self.last

    def expired(self) -> bool:
        return self.idle_exit_s > 0 and self.running == 0 and self.idle_for() >= self.limit()


GET_ROUTES = {
    "/api/version": lambda: {"version": VERSION},
    "/api/tags": lambda: {"models": [{"name": MODEL_NAME + ":latest", "model": MODEL_NAME + ":latest"}]},
    "/api/ps": lambda: {"models": [{"name": MODEL_NAME, "size": rss_bytes(), "size_vram": 0}]},
}


def post_reply(engine, path: str, body):
    """(HTTP code, JSON reply) for an Ollama-style embedding request."""
    if not isinstance(body, dict):
        return 400, {"error": "bad json"}
    model = str(body.get("model") or MODEL_NAME).split(":")[0]
    if model != MODEL_NAME:
        return 404, {"error": f"model \"{model}\" not found, the built-in engine has only {MODEL_NAME}"}
    if path == "/api/embed":
        inp = body.get("input")
        texts = [inp] if isinstance(inp, str) else [str(t) for t in (inp or [])]
        t0 = time.monotonic()
        v = engine.embed(texts)
        return 200, {"model": MODEL_NAME, "embeddings": v.tolist(), "total_duration": int((time.monotonic() - t0) * 1e9),
                     "backend": getattr(engine, "backend", "cpu"), "cpu_s": round(cpu_seconds(engine), 3)}   # PB-273
    if path == "/api/embeddings":
        return 200, {"embedding": engine.embed([str(body.get("prompt") or "")])[0].tolist()}
    return 404, {"error": "not found"}


class Priority:
    """PB-166: the server works in the macOS background band; a call, a preparation or a Meeting Sheet build lifts it
    (GET /api/priority?mode=interactive) and their end puts it back (mode=background)."""

    def __init__(self, cfg: "dict | None" = None, apply=None):
        c = (cfg or G.DEFAULTS)["embed_server"]
        self.background_default = bool(c.get("background", True))
        self.io_throttle = bool(c.get("io_throttle", True))
        self.apply = apply or (lambda bg: G.set_band(bg, self.io_throttle))
        self.mode = "background" if self.background_default else "interactive"

    def set(self, mode: str) -> bool:
        if mode not in ("interactive", "background"):
            return False
        self.apply(mode == "background" and self.background_default)
        self.mode = mode
        return True


def upgrade_when_quiet(sw, name: str, make, prio: Priority, activity: Activity, quiet_s: float = 30.0,
                       poll_s: float = 5.0, clock=time.monotonic, sleep=time.sleep) -> bool:
    """Fix r2: the CoreML upgrade (a compile, a second model, the CPU check pass) never competes with Whisper. It
    starts only after the server has been in the background band for quiet_s without a break (longer than the 15 s
    retry of IndexService, so a call that lifts the band a moment later is seen first) and not after the server was
    released (PB-272: it is about to quit). A call that starts during the upgrade defers it (SwitchEngine.upgrade
    busy) and the wait starts again."""
    def busy() -> bool:
        return prio.mode != "background" or activity.released_s is not None
    calm_since = None
    while True:
        now = clock()
        if busy():
            calm_since = None
        elif calm_since is None:
            calm_since = now
        if calm_since is not None and now - calm_since >= quiet_s:
            ok = sw.upgrade(name, make, busy=busy)
            if not (sw.check or {}).get("deferred"):
                return ok
            calm_since = None
        sleep(poll_s)


CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


def client_gone(sock) -> bool:
    """PB-350: True when the client closed its end (a timed-out request): a readable socket that gives no bytes.
    Never blocks and never takes a byte of a pipelined request."""
    try:
        r, _, _ = select.select([sock], [], [], 0)
        if not r:
            return False
        return sock.recv(1, socket.MSG_PEEK) == b""
    except CLIENT_GONE:
        return True
    except (OSError, ValueError):
        return False


class Gone:
    """PB-350: requests whose client left before the answer: `dropped` before the model ran, `late` when the answer
    could not be written. One summary line (summary()), not a traceback for each."""

    def __init__(self):
        self.n = {"dropped": 0, "late": 0}
        self._lock = threading.Lock()

    def count(self, kind: str) -> None:
        with self._lock:
            self.n[kind] += 1

    def summary(self) -> "dict | None":
        with self._lock:
            total = self.n["dropped"] + self.n["late"]
            return {"client_gone": total, **self.n} if total else None


GONE = Gone()


def print_gone_summary() -> None:
    s = GONE.summary()
    if s:
        print(json.dumps(s), flush=True)


def make_handler(engine, activity: "Activity | None" = None, priority: "Priority | None" = None, gone=None):
    gone = gone or GONE
    act = activity or Activity()
    prio = priority or Priority(apply=lambda bg: None)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet: no request text in logs
            pass

        def _write(self, code: int, obj: dict):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/api/keepalive":
                act.touch()
                return self._send(200, {"ok": True})
            if self.path == "/api/version":
                return self._send(200, {"version": VERSION, "pid": os.getpid(), "idle_exit_s": act.idle_exit_s,
                                        "priority": prio.mode, "released_s": act.released_s,
                                        "call_quiet_s": act.call_quiet_s, "start_s": act.start_s,
                                        "backend": getattr(engine, "backend", "cpu"),
                                        "cpu_s": round(cpu_seconds(engine), 3)})
            if self.path.startswith("/api/release"):         # PB-272: the short limit counts from now
                try:
                    after = float((parse_qs(urlparse(self.path).query).get("after") or ["40"])[0])
                except ValueError:
                    return self._send(400, {"error": "after is a number of seconds"})
                ok = act.release(after)
                return self._send(200, {"ok": ok, "released_s": act.released_s, "idle_s": round(act.idle_for(), 1)})
            if self.path == "/api/hold":
                act.hold()
                return self._send(200, {"ok": True, "released_s": act.released_s})
            if self.path.startswith("/api/priority"):
                mode = (parse_qs(urlparse(self.path).query).get("mode") or [""])[0]
                if not prio.set(mode):
                    return self._send(400, {"error": "mode is interactive or background"})
                return self._send(200, {"ok": True, "priority": prio.mode})
            get = GET_ROUTES.get(self.path)
            return self._send(200, get()) if get else self._send(404, {"error": "not found"})

        def _send(self, code: int, obj: dict):
            try:
                self._write(code, obj)
            except CLIENT_GONE:             # PB-350: the client timed out and left; nothing to tell, no traceback
                self.close_connection = True
                gone.count("late")

        def do_POST(self):
            act.begin()
            _probe.fn = lambda: client_gone(self.connection)    # PB-350: checked before every model batch
            try:
                body = self._body()
                try:
                    check_client()          # asked and left already: the model does not run for it
                    code, obj = post_reply(engine, self.path, body)
                except ClientLeft:
                    self.close_connection = True
                    gone.count("dropped")
                    return None
            finally:
                _probe.fn = None
                act.end()                   # a long batch counts until it ends (PB-272: and is never cut off)
            return self._send(code, obj)

        def _body(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")
            except Exception:  # noqa: BLE001
                return None
    return H


class _Later:
    """The engine, set after the port is bound (requests wait in the listen queue until then)."""

    def __init__(self):
        self.engine = None

    @property
    def backend(self) -> str:
        return getattr(self.engine, "backend", "cpu")

    @property
    def setup_cpu_s(self) -> float:
        return float(getattr(self.engine, "setup_cpu_s", 0.0) or 0.0)

    def embed(self, texts):
        return self.engine.embed(texts)


def watch_idle(srv, activity: Activity, check_s: float = 5.0) -> threading.Thread:
    """Stops the server once `activity` has expired (0.26.3; PB-272: checked every 5 s, so a release of 40 s ends
    the process within 45 s)."""
    def loop():
        while True:
            time.sleep(check_s)
            if activity.expired():
                print(json.dumps({"idle_exit": True, "idle_s": round(activity.idle_for()),
                                  "released": activity.released_s is not None}), flush=True)
                srv.shutdown()              # main prints the client_gone summary once, after serve_forever returns
                return
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


# PB-474: a copy of rules/index.yaml > call_quiet (pinned by tests/test_embed_quiet_pb474.py)
CALL_QUIET: dict = {"quiet_s": 600, "slow_start_s": 10, "slow_quiet_s": 1200}


def load_call_quiet(rules_dir: "Path | None" = None) -> dict:
    """rules/index.yaml > call_quiet over CALL_QUIET (a missing file, key or yaml module keeps the default)."""
    out = dict(CALL_QUIET)
    try:
        import yaml
        doc = yaml.safe_load((Path(rules_dir or G.RULES_DIR) / "index.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return out
    got = doc.get("call_quiet") if isinstance(doc, dict) else None
    if isinstance(got, dict):
        out.update({k: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else out[k]
                    for k, v in got.items() if k in out})
    return out


def call_quiet_for(start_s: float, rule: dict) -> float:
    """PB-474: seconds a call's engine waits without an embedding request before it rests; longer after a slow start."""
    slow = float(start_s or 0) >= float(rule["slow_start_s"])
    return float(rule["slow_quiet_s"] if slow else rule["quiet_s"])


def server_threads(arg: int, cfg: "dict | None" = None) -> int:
    """--threads when given (> 0), otherwise rules/index.yaml > gentle > embed_server > threads."""
    return arg if arg and arg > 0 else int(((cfg or G.DEFAULTS)["embed_server"]).get("threads") or 2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True, type=Path)
    ap.add_argument("--port", type=int, default=11435)
    # PB-166: threads and priority from rules/index.yaml > gentle > embed_server; --threads (or LT_EMBED_THREADS) wins
    ap.add_argument("--threads", type=int, default=int(os.environ.get("LT_EMBED_THREADS", "0")))
    ap.add_argument("--idle-exit", type=float, default=float(os.environ.get("LT_EMBED_IDLE_EXIT", "0")),
                    help="quit after this many seconds without use; 0 = never")
    # PB-273: auto, coreml or cpu (rules/index.yaml > gentle > embed_server > backend when not given)
    ap.add_argument("--backend", default=os.environ.get("LT_EMBED_BACKEND", ""))
    ap.add_argument("--coreml-units", default=os.environ.get("LT_EMBED_COREML_UNITS", "ALL"),
                    help="ALL, CPUAndNeuralEngine or CPUAndGPU (the Mac bench compares them)")
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    later, activity = _Later(), Activity(a.idle_exit)
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(later, activity))
    except OSError as e:            # another copy already serves the port: nothing to do
        print(json.dumps({"ready": False, "port": a.port, "error": "port in use (%s)" % e.strerror}), flush=True)
        return 0
    cfg = G.load()
    es = cfg["embed_server"]
    threads = server_threads(a.threads, cfg)
    os.environ.setdefault("RAYON_NUM_THREADS", str(int(es.get("tokenizer_threads") or 1)))   # the tokenizer's pool
    os.environ.setdefault("OMP_NUM_THREADS", str(threads))
    prio = Priority(cfg)
    G.apply_priority(int(es.get("nice") or 0), prio.background_default, prio.io_throttle)
    srv.RequestHandlerClass = make_handler(later, activity, prio)
    sw = SwitchEngine(lambda: Engine(a.model_dir, threads, int(es.get("inter_op_threads") or 1),
                                     bool(es.get("spinning", False))),
                      float(es.get("accel_min_cosine") or 0.98), float(es.get("accel_max_pair_diff") or 0.03),
                      log=lambda d: print(json.dumps(d), flush=True))    # a run time fallback: the error class only
    later.engine = sw
    later.engine.embed(["warm up"])
    activity.start_s = round(time.monotonic() - T_IMPORT, 2)
    activity.call_quiet_s = call_quiet_for(activity.start_s, load_call_quiet())
    activity.touch()
    if activity.idle_exit_s > 0:
        watch_idle(srv, activity)
    want = pick_backend(a.backend or str(es.get("backend") or "auto"), a.model_dir)
    print(json.dumps({"ready": True, "port": a.port, "load_s": round(time.monotonic() - t0, 2), "version": VERSION,
                      "start_s": activity.start_s, "call_quiet_s": activity.call_quiet_s,
                      "pid": os.getpid(), "idle_exit_s": activity.idle_exit_s, "threads": threads,
                      "priority": prio.mode, "backend": sw.backend, "accel": want}), flush=True)
    if want == "coreml":
        def upgrade():
            # never during a call, a preparation or a Meeting Sheet build: the compile and the second model would
            # compete with Whisper; it starts after 30 s in the background band (fix r2: upgrade_when_quiet)
            t = {"t1": time.monotonic()}

            def make():
                t["t1"] = time.monotonic()      # upgrade_s counts the last try, not the wait for a quiet band
                return CoreMLEngine(a.model_dir, units=a.coreml_units, cache_dir=a.model_dir / "coreml-cache")
            upgrade_when_quiet(sw, "coreml", make, prio, activity)
            t1 = t["t1"]
            # numbers only (cosines, error class), never text
            print(json.dumps({"backend": sw.backend, "check": sw.check, "units": a.coreml_units,
                              "upgrade_s": round(time.monotonic() - t1, 1)}), flush=True)
        threading.Thread(target=upgrade, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    srv.server_close()
    print_gone_summary()
    return 0


if __name__ == "__main__":
    sys.exit(main())
