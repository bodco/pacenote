"""PB-139: the moved-on rule asks the local embedding model whether the talk is still on the tip's subject.

The late-tip rule (rules/diet.yaml > moved_on) compares words, so the same subject in other words ("Let us talk about
money" after a pricing tip) looked like a new topic and the tip was dropped. This check only ever keeps a tip: after
the word rule said "moved on", the tip's topic, gist and trigger line are compared by meaning with every real line
after it on the built-in bge-m3 server (embed_server.py, 127.0.0.1 only, nothing leaves the Mac, no API cost). One
line at or above same_topic_min keeps the tip; a server that is down, slow or broken keeps it too.

rules/diet.yaml > moved_on > meaning: enabled, same_topic_min, timeout_s, port.
"""
from __future__ import annotations

import json
import math
import socket
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional, Sequence

# same_topic_min 0.4 (fix r2): measured on bge-m3 int8 with moved_on_bench, 48 labeled cases: 0.6 dropped 23 of 24
# same-subject tips, 0.4 dropped none and still kept 10 of 24 tips whose talk had moved on
DEFAULTS = {"enabled": True, "same_topic_min": 0.4, "timeout_s": 0.5, "port": 11435}
# shared, never closed by a with-block (its exit would wait for a slow model); 2 workers so one stuck request does
# not queue the next check behind it
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="topic-meaning")


def loopback_embedder(port: int, timeout: float) -> Callable[[List[str]], Optional[list]]:
    """The bundled bge-m3 server on 127.0.0.1. Down, slow or a bad answer: None."""
    def embed(texts: List[str]) -> Optional[list]:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=min(0.2, timeout)):
                pass
        except OSError:
            return None
        body = json.dumps({"model": "bge-m3", "input": texts}).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:{}/api/embed".format(port), data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8")).get("embeddings")
        except (OSError, ValueError):
            return None
    return embed


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


class MeaningCheck:
    """same_subject(key, lines) -> {"verdict": "same" | "moved" | "unavailable", "sim": best cosine, "ms": time}."""

    def __init__(self, cfg: Optional[dict] = None, embedder=None, clock: Callable[[], float] = time.perf_counter):
        c = dict(DEFAULTS, **(cfg or {}))
        self.same_topic_min = float(c["same_topic_min"])
        self.timeout_s = float(c["timeout_s"])
        self.embedder = embedder or loopback_embedder(int(c["port"]), self.timeout_s)
        self.clock = clock

    def similarities(self, key: str, texts: List[str]) -> Optional[List[float]]:
        """PB-248: the cosine of key with each text (the same-point update of a card), within timeout_s; None when
        the model is off, slow or broken (the caller then decides by words)."""
        if not texts:
            return None
        fut = _POOL.submit(self.embedder, [key] + list(texts))
        try:
            vecs = fut.result(timeout=self.timeout_s)
        except Exception:
            fut.cancel()
            return None
        if not vecs or len(vecs) != len(texts) + 1:
            return None
        return [_cos(vecs[0], v) for v in vecs[1:]]

    def same_subject(self, key: str, lines: List[str]) -> dict:
        """Waits at most timeout_s in all (fix r1: urlopen's timeout is per socket read and the --model-dir model had
        none): the model runs on a worker thread and a late answer is left behind, the tip kept."""
        t0 = self.clock()
        fut = _POOL.submit(self.embedder, [key] + list(lines)) if lines else None
        try:
            vecs = fut.result(timeout=self.timeout_s) if fut else None
        except Exception:                  # slow (TimeoutError) or broken: an embedder never drops a tip
            vecs = None
            fut.cancel()                   # still queued behind a stuck request: never run it
        ms = round((self.clock() - t0) * 1000, 1)
        if not vecs or len(vecs) != len(lines) + 1:
            return {"verdict": "unavailable", "sim": None, "ms": ms}
        sim = max(_cos(vecs[0], v) for v in vecs[1:])
        return {"verdict": "same" if sim >= self.same_topic_min else "moved", "sim": round(sim, 3), "ms": ms}
