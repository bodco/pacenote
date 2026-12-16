#!/usr/bin/env python3
"""PB-272: one-by-one against batched embedding on the reference calls (Fixtures/demo-call, Fixtures/golden-call,
anonymized). Prints counts only, never transcript text.

  python3 tools/bench_embed_batches_pb272.py                       # fake embedder (any machine, a logic check)
  python3 tools/bench_embed_batches_pb272.py --model-dir <app root>/models/bge-m3-int8   # the real int8 model (Mac)

Per call and mode: lines, embedding requests, padded characters (the model's work), local shows (facts and cards),
semantic shows, and whether batched
shows the same items as one by one. Exit code 1 when batched shows fewer items than one by one on any call."""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import replay_local as R  # noqa: E402

CALLS = ("demo-call", "golden-call")


def fake_embed(texts):
    """Bag of word stems hashed into 256 buckets (as tools/tests/test_replay_local.py)."""
    out = np.zeros((len(texts), 256), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"\w{3,}", t.lower()):
            out[i, zlib.crc32(w[:5].encode()) % 256] += 1.0
        out[i, 0] += 0.05
    return out


def padded_chars(texts, group: int = 16) -> int:
    """The model work of one request as the built-in engine does it (embed_server.Engine.embed): texts sorted by
    length, groups of 16, each group padded to its longest text. Characters stand in for tokens."""
    n = sorted(len(t) for t in texts)
    return sum(len(n[i:i + group]) * max(n[i:i + group]) for i in range(0, len(n), group))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir")
    ap.add_argument("--batch-s", type=float, default=6.0)
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    a = ap.parse_args(argv)
    embed, engine = fake_embed, "fake"
    if a.model_dir:
        sys.path.insert(0, str(REPO / "spikes" / "m0"))
        from livetips_m0.embed_server import Engine
        embed, engine = Engine(Path(a.model_dir).expanduser()).embed, "bge-m3 int8 (in-process)"
    cfg = R.build_cfg(None, a.set)
    worse = False
    print(f"engine: {engine}, batch_s {a.batch_s:g}")
    for name in CALLS:
        md = REPO / "Fixtures" / f"{name}.md"
        tm = REPO / "Fixtures" / f"{name}.md.timing.jsonl"
        facts = REPO / "Fixtures" / f"{name}.facts.json"
        lines = R.load_lines(md, tm if tm.exists() else None)
        got = {}
        for b in (0.0, a.batch_s):
            work = [0]

            def counted(texts, _w=work):
                _w[0] += padded_chars(texts)
                return embed(texts)
            c = R.ReplayClient(counted)
            with tempfile.TemporaryDirectory() as d:
                p = R.run(lines, facts, None, cfg, c, Path(d), "call", batch_s=b)
                sh = R.shows(p["tips"], R._title_ids(facts))
            got[b] = sorted((x["kind"], x["key"]) for x in sh)
            print(f"{name}: {'batched' if b else 'one by one'}: lines {len(lines)}, requests {c.calls}, "
                  f"padded chars {work[0]}, shows {len(sh)}, semantic {sum(1 for x in sh if x['path'] == 'semantic')}")
        same = got[0.0] == got[a.batch_s]
        print(f"{name}: same items {'yes' if same else 'no'}")
        worse = worse or len(got[a.batch_s]) < len(got[0.0])
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
