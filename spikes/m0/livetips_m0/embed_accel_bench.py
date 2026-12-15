"""PB-273 Mac step: bge-m3 on the CPU model against CoreML (Neural Engine, GPU), on the tester's MacBook Air.

For each backend it loads the engine in this process, checks the vectors against the CPU model (the same rule as the
server: embed_server.same_space with rules/index.yaml > gentle > embed_server), then embeds chunks built from the
anonymized fixtures (Fixtures/bench and the g0 northpoint project; never call text, and no text is printed or
written) and records chunks per second, CPU seconds per chunk, one-line latency, load time and, when run with sudo,
energy per chunk from powermetrics (CPU, GPU and ANE power).

  # once: the half precision model next to the int8 one (about 1.1 GB, Xenova/bge-m3 onnx/model_fp16.onnx); the script
  # prints its sha256 so setup.sh can pin it
  python -m livetips_m0.embed_accel_bench --model-dir "<app>/models/bge-m3-int8" --download
  # the measurement (sudo only for powermetrics; without sudo the energy columns say "not measured")
  sudo -E python -m livetips_m0.embed_accel_bench --model-dir "<app>/models/bge-m3-int8" --chunks 64 \
      --out runs/pb273-bench.json

Expected output: one JSON line per backend, then a summary, for example (numbers are placeholders, not measurements):
  {"backend": "cpu", "units": null, "ok": true, "load_s": 4.1, "chunks_per_s": 0.2, "cpu_s_per_chunk": 9.8,
   "line_ms_p50": 180, "energy_mj_per_chunk": 41000, "check": {"cos_min": 1.0, ...}}
  {"backend": "coreml", "units": "ALL", "ok": true, "load_s": 95.0, "chunks_per_s": 2.4, "cpu_s_per_chunk": 0.3,
   "check": {"cos_min": 0.995, "missing_buckets": [], "buckets": {"64": ..., "512": ...}, ...},
   "chunks_check": {"cos_min": 0.993, "pair_diff_max": 0.01, "ok": true}, ...}
ok needs both: the probe (short lines and long synthetic texts reaching every bucket, as the server checks) and the
fixture chunks embedded by this backend against the CPU model's vectors of the same chunks.
  {"summary": {"best": "coreml/ALL", "speedup_vs_cpu": 12.0, "energy_ratio_vs_cpu": 0.2, "criterion_1": "met"}}
criterion_1 is "met" when the best backend that passed the vector check, paced to the indexer CPU budget (15% of one
core: budget / CPU seconds per chunk when that is lower than its own rate), is at least 5 times today's CPU chunks per
second and uses less energy per chunk; "not measured" when powermetrics did not run.
Note: --download puts model_fp16.onnx into the folder given; when that is the app's own model folder, the app's
server moves to CoreML at its next start (rules/index.yaml > gentle > embed_server > backend: auto).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

try:
    from . import embed_server as E
    from . import gentle as G
except ImportError:                 # run as a plain script
    from livetips_m0 import embed_server as E
    from livetips_m0 import gentle as G

REPO = Path(__file__).resolve().parents[3]
FIXTURES = [REPO / "Fixtures" / "bench", REPO / "spikes" / "m0" / "bench" / "g0" / "fixtures" / "northpoint"]
FP16_URL = "https://huggingface.co/Xenova/bge-m3/resolve/main/onnx/model_fp16.onnx"
VARIANTS = [("cpu", None), ("coreml", "ALL"), ("coreml", "CPUAndNeuralEngine"), ("coreml", "CPUAndGPU")]
POWER_RX = re.compile(r"^(CPU|GPU|ANE) Power:\s*([\d.]+)\s*mW", re.M)


def fixture_chunks(n: int, size: int = 1000) -> list[str]:
    """n chunks of about `size` characters from the anonymized fixtures (repeated with a counter when they run out)."""
    text = []
    for base in FIXTURES:
        for p in sorted(base.rglob("*.md")):
            try:
                text.append(p.read_text(encoding="utf-8"))
            except OSError:
                pass
    blob = "\n\n".join(text) or "Mike and Emily planned the Orbit pilot. " * 50
    parts = [blob[i:i + size] for i in range(0, len(blob), size)]
    return [("[%d] " % k if k >= len(parts) else "") + parts[k % len(parts)] for k in range(n)]


def download(model_dir: Path) -> dict:
    out = Path(model_dir) / E.ACCEL_FILES[0]
    if not out.is_file():
        part = Path(model_dir) / (E.ACCEL_FILES[0] + ".part")
        subprocess.run(["/usr/bin/curl", "-fL", "--retry", "3", "-o", str(part), FP16_URL], check=True)
        os.replace(part, out)
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return {"file": str(out), "bytes": out.stat().st_size, "sha256": h.hexdigest()}


class Power:
    """powermetrics in the background (root only): mean CPU + GPU + ANE power in mW over a stretch."""

    def __init__(self):
        self.p = None
        self.lines: list[tuple[float, float]] = []

    def start(self) -> bool:
        if getattr(os, "geteuid", lambda: 1)() != 0 or not os.path.exists("/usr/bin/powermetrics"):
            return False
        self.p = subprocess.Popen(["/usr/bin/powermetrics", "--samplers", "cpu_power,gpu_power,ane_power", "-i", "500"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def _read(self):
        buf = ""
        for line in self.p.stdout:
            buf += line
            if line.startswith("ANE Power"):
                mw = sum(float(v) for _k, v in POWER_RX.findall(buf))
                self.lines.append((time.monotonic(), mw))
                buf = ""

    def mean_mw(self, t0: float, t1: float):
        xs = [mw for t, mw in self.lines if t0 <= t <= t1]
        return statistics.mean(xs) if xs else None

    def stop(self):
        if self.p:
            self.p.terminate()


def make(model_dir: Path, backend: str, units, cache: Path):
    if backend == "cpu":
        es = G.load()["embed_server"]
        return E.Engine(model_dir, int(es.get("threads") or 2), int(es.get("inter_op_threads") or 1), False)
    return E.CoreMLEngine(model_dir, units=units, cache_dir=cache / units)


def check_row(ref, got, ref_chunks, got_chunks, counts, min_cos: float, max_pair_diff: float) -> dict:
    """The server's rule (SwitchEngine: every bucket reached and matching) on the probe, plus the same check on the
    fixture chunks against the CPU model's vectors of the same chunks (review r1: index chunks are long)."""
    sw = E.SwitchEngine(lambda: None, min_cos, max_pair_diff)
    probe = sw._compare(ref, got, counts)
    out = {"check": probe}
    ok = bool(probe["ok"])
    if ref_chunks is not None:
        cok, cst = E.same_space(ref_chunks, got_chunks, min_cos, max_pair_diff)
        out["chunks_check"] = dict(cst, ok=cok)
        ok = ok and cok
    out["ok"] = ok
    return out


def run_one(model_dir: Path, backend: str, units, chunks, ref, power: Power, cache: Path, counts=None,
            ref_chunks=None):
    """One backend: (row, the vectors of the chunks). ok needs the probe and the chunks to match the CPU model."""
    es = G.load()["embed_server"]
    row = {"backend": backend, "units": units}
    t0 = time.monotonic()
    try:
        eng = make(model_dir, backend, units, cache)
        eng.embed(["warm up"])
    except Exception as e:  # noqa: BLE001
        return dict(row, ok=False, error="%s: %s" % (type(e).__name__, str(e)[:200])), None
    row["load_s"] = round(time.monotonic() - t0, 1)
    if counts is None:
        counts = eng.token_counts(E.CHECK)
    probe = E.embed_by_bucket(eng, E.CHECK, counts)       # every bucket at its own padded shape
    lat = []
    for line in E.PROBE[:12]:
        t = time.monotonic()
        eng.embed([line])
        lat.append((time.monotonic() - t) * 1000)
    row["line_ms_p50"] = round(statistics.median(lat))
    c0, t0 = time.process_time(), time.monotonic()
    vecs = [eng.embed(chunks[i:i + 8]) for i in range(0, len(chunks), 8)]   # the pass's batch
    c1, t1 = time.process_time(), time.monotonic()
    vecs = np.concatenate(vecs) if vecs else None
    row.update(check_row(ref, probe, ref_chunks, vecs, counts, float(es["accel_min_cosine"]),
                         float(es["accel_max_pair_diff"])))
    row["chunks"] = len(chunks)
    row["seconds"] = round(t1 - t0, 1)
    row["chunks_per_s"] = round(len(chunks) / (t1 - t0), 3)
    row["cpu_s_per_chunk"] = round((c1 - c0) / len(chunks), 3)
    row["cpu_pct_unpaced"] = round((c1 - c0) / (t1 - t0) * 100, 1)
    mw = power.mean_mw(t0, t1)
    row["energy_mj_per_chunk"] = round(mw * (t1 - t0) / len(chunks)) if mw is not None else "not measured"
    del eng
    return row, vecs


def paced(row: dict, budget_pct: float) -> float:
    """Chunks per second the indexer CPU budget allows: the unpaced rate, or budget / CPU seconds per chunk if lower."""
    rate = float(row.get("chunks_per_s") or 0)
    cpu = row.get("cpu_s_per_chunk")
    if isinstance(cpu, (int, float)) and cpu > 0:
        rate = min(rate, budget_pct / 100.0 / cpu)
    return round(rate, 4)


def summary(rows: list[dict], budget_pct: float = 15.0) -> dict:
    """Criterion 1 is judged on the paced rate (with the 15% budget held) of the best accelerated backend against
    today's CPU rate (unpaced, as the owner measured 0.1-0.2), and on energy per chunk."""
    cpu = next((r for r in rows if r["backend"] == "cpu" and r.get("ok")), None)
    acc = [r for r in rows if r["backend"] != "cpu" and r.get("ok") and r.get("chunks_per_s")]
    if not cpu or not acc:
        return {"best": None, "criterion_1": "not met (no accelerated backend passed the vector check)"}
    best = max(acc, key=lambda r: paced(r, budget_pct))
    out = {"best": "%s/%s" % (best["backend"], best["units"]),
           "speedup_vs_cpu": round(best["chunks_per_s"] / cpu["chunks_per_s"], 1),
           "paced_chunks_per_s": paced(best, budget_pct), "cpu_paced_chunks_per_s": paced(cpu, budget_pct),
           "paced_speedup_vs_cpu_today": round(paced(best, budget_pct) / cpu["chunks_per_s"], 1)}
    e_cpu, e_best = cpu.get("energy_mj_per_chunk"), best.get("energy_mj_per_chunk")
    if isinstance(e_cpu, (int, float)) and isinstance(e_best, (int, float)) and e_cpu:
        out["energy_ratio_vs_cpu"] = round(e_best / e_cpu, 2)
        out["criterion_1"] = "met" if out["paced_speedup_vs_cpu_today"] >= 5 and e_best < e_cpu else "not met"
    else:
        out["criterion_1"] = "not measured (energy: run with sudo for powermetrics)"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True, type=Path)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--chunks", type=int, default=64)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.download:
        print(json.dumps(download(a.model_dir)), flush=True)
        return 0
    chunks = fixture_chunks(a.chunks)
    power = Power()
    started = power.start()
    rows = []
    cache = Path(tempfile.mkdtemp(prefix="pb273-coreml-"))
    try:
        es = G.load()["embed_server"]
        cpu = E.Engine(a.model_dir, int(es.get("threads") or 2), 1, False)
        counts = cpu.token_counts(E.CHECK)
        ref = E.embed_by_bucket(cpu, E.CHECK, counts)
        del cpu
        # numbers only: the real token count of each probe text (the server needs every bucket reached)
        print(json.dumps({"probe_tokens": counts, "missing_buckets": E.missing_buckets(counts)}), flush=True)
        ref_chunks = None
        for backend, units in VARIANTS:            # the cpu row first: its chunk vectors are the reference
            row, vecs = run_one(a.model_dir, backend, units, chunks, ref, power, cache, counts, ref_chunks)
            if backend == "cpu" and vecs is not None:
                ref_chunks = vecs
            rows.append(row)
            print(json.dumps(row), flush=True)
    finally:
        power.stop()
    s = {"summary": summary(rows, float(G.load()["budget"].get("indexer_cpu_pct") or 15)), "powermetrics": started,
         "machine": platform.machine()}
    print(json.dumps(s), flush=True)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({"rows": rows, **s}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
