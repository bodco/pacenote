#!/usr/bin/env python3
"""PB-272 (Mac step): how long HELP NOW waits for the meaning search, before and after PB-272.

Before PB-272 HELP NOW made one embedding request (the last 90 s joined, semantic_timeout_s). Since PB-272 the lines
that wait for their batch (all recent ones in a call with no fact and no card) also go, in one request that only gets
what the first one left of the same semantic_timeout_s. This script times both on the running built-in server with
made-up lines (no call text): queue `--lines` lines, press HELP NOW `--runs` times.

  python3 tools/sos_latency_check_pb272.py [--port 11435] [--lines 20] [--runs 20]

Run it on the Mac with the server up (start a call or `lt index`, or the app's Local AI test), nothing else using it.
Expected output (B, A, S are this Mac's numbers, not measured yet):
  before (1 request): median B ms p90 B ms
  PB-272 (window + 12 waiting lines): median A ms p90 A ms, slowest S ms, budget 2000 ms
  OK: HELP NOW never waited longer than the 2 s budget
Pass: S <= 2300 (the 2 s budget plus 0.3 s). Otherwise the last line says FAIL and the exit code is 1."""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import semantic as SEM  # noqa: E402
import transcriber as T  # noqa: E402

TOPICS = ("the budget for the next quarter", "the delivery plan for the second phase", "the hiring of two engineers",
          "the release date of the mobile app", "the pricing of the enterprise plan", "the risks of the data migration")


class NoFacts:
    facts: list = []
    last: dict = {}


class NoCards:
    mtime = 1.0
    sheet_key = None

    def snapshot(self):
        return []


def pct(xs, p):
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(p * len(s)))]) if s else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=SEM.BUILTIN_PORT)
    ap.add_argument("--lines", type=int, default=20)
    ap.add_argument("--runs", type=int, default=20)
    a = ap.parse_args(argv)
    client = SEM.OllamaClient("http://127.0.0.1:%d" % a.port, "bge-m3")
    ok, why = client.health(force=True)
    if not ok:
        print("no embedding server on port %d (%s)" % (a.port, why))
        return 2
    budget = float(T.DEFAULTS["semantic_timeout_s"])
    before, after = [], []
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "call.txt"
        for run in range(a.runs):
            # fresh, never cached texts on every run (the client caches vectors by text)
            lines = [T.Line("them", 1_700_000_000.0 + i * 3, "en",
                            "Run %d line %d: we talk about %s" % (run, i, TOPICS[i % len(TOPICS)]))
                     for i in range(a.lines)]
            joined = " ".join(ln.text for ln in lines)[-2000:]
            t0 = time.monotonic()
            try:
                client.embed([joined + " (before)"], timeout=budget)
            except SEM.SemanticError:
                pass
            before.append(1000 * (time.monotonic() - t0))
            sl = T.SemanticLive({}, out, Path(d) / "tips.jsonl", NoFacts(), NoCards(), {}, client)
            sl.state = "on"
            for ln in lines:
                sl.submit(ln, False)
            t0 = time.monotonic()
            sl.sos_context([ln.text for ln in lines])
            after.append(1000 * (time.monotonic() - t0))
    room = min(int(T.DEFAULTS["semantic_batch_max"]), a.lines)
    print("before (1 request): median %s ms p90 %s ms" % (pct(before, 0.5), pct(before, 0.9)))
    print("PB-272 (window + %d waiting lines): median %s ms p90 %s ms, slowest %d ms, budget %d ms"
          % (room, pct(after, 0.5), pct(after, 0.9), max(after), 1000 * budget))
    if max(after) > 1000 * budget + 300:
        print("FAIL: a HELP NOW waited %d ms, over the %d ms budget" % (max(after), 1000 * budget))
        return 1
    print("OK: HELP NOW never waited longer than the %g s budget" % budget)
    return 0


if __name__ == "__main__":
    sys.exit(main())
