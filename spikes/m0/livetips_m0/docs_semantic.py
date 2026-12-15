"""PB-193 T5: the optional bge-m3 semantic search of Help > Ask about Pacenote (spec section 8).

An enhancement, never a dependency and never a gate. The bundled embedding server (embed_server.py, 127.0.0.1 only,
`POST /api/embed`) is asked, when it is already running, for the vectors of the docs map entries (title, path, label,
the words of a card in both languages: about 230 short public strings, never the guide text) and of the question. The
ranking by cosine serves four places in docs_ask: the hint for step 1, the fallback picker, the order of the parts of an
expanded heading, the cosine half of the off-topic recheck, and the no-AI card choice.

Rules this module keeps:
- It never starts the server and never retries in a loop (PB-166: bge-m3 at 184 percent CPU froze the Mac). One
  connection attempt with a 0.3 s probe; any error means "absent" for the rest of the question.
- One wall-clock budget per question, EMBED_DEADLINE, for the question vector and all missing map batches together. A
  server that answers slowly or trickles bytes is abandoned on a daemon thread.
- The vectors are cached in `<support>/help/map-vectors.json`, keyed by the map key (guide text, cards file, model
  name), saved after every batch of BATCH strings (atomic replace), so a cold start spreads over a few questions. A
  corrupt, foreign or half-written file is treated as empty.
- A half-filled index is not used: the ranking would look only at a prefix of the guide and bias the pick. Until the
  cache is complete every question behaves as if the server were absent, while the filling goes on.
- Standard library only, no `fcntl` (W2).
"""
from __future__ import annotations

import json
import math
import os
import re
import socket
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional

EMBED_PORT = 11435
EMBED_DEADLINE = 6.0        # seconds one question may spend on embedding (probe, question vector, missing batches)
PROBE_TIMEOUT = 0.3         # connect timeout of the one probe
BATCH = 32                  # strings per request, and per cache save
HINT_IDS = 6                # ids that go into step 1 as the hint (spec 8 a)
# The top cosine at which a semantic candidate counts as strong: it reopens a step-1 "offtopic" for one read by step 2
# (spec 4.2), and it is the bar for the no-AI card (a card with no bar would answer anything). Never a gate on a model
# call. Not measured yet: the live run of T7 reports the cosines so the value can be set from data, not from a question.
OFFTOPIC_COSINE = 0.5
FOLLOW_UP_WORDS = 4         # a question of fewer words is read together with the previous one (as lexical_pick does)
TEXT_CHARS = 300
HINT_LABEL = "Nearest by meaning, ranked by a local search; it may be wrong, so use it or ignore it:"

Embedder = Callable[[List[str], float], Optional[list]]


def _loopback(port: int) -> Embedder:
    def embed(texts: List[str], timeout: float) -> Optional[list]:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=min(PROBE_TIMEOUT, timeout)):
                pass
            body = json.dumps({"model": "bge-m3", "input": texts}).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:{}/api/embed".format(port), data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8")).get("embeddings")
        except (OSError, ValueError, AttributeError):
            return None
    return embed


def _vector(v) -> Optional[List[float]]:
    if not isinstance(v, list) or not v:
        return None
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            return None
        out.append(float(x))
    return out


def _norm(v: List[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


class Semantic:
    """One per question. `prepare(question, history)` fills the index and the question vector within the deadline and
    says whether the ranking is usable; every other method answers empty until it is."""

    def __init__(self, dmap, support_dir, port: Optional[int] = None, embedder: Optional[Embedder] = None,
                 deadline: float = EMBED_DEADLINE, clock: Callable[[], float] = time.monotonic):
        self.dmap = dmap
        self.file = Path(support_dir) / "help" / "map-vectors.json" if support_dir is not None else None
        self.embedder = embedder or _loopback(int(port or os.environ.get("LT_EMBED_PORT") or EMBED_PORT))
        self.deadline, self.clock = float(deadline), clock
        self.units = [e for e in dmap.entries if e["kind"] != "guide" or e["pickable"]]
        self.ready = False
        self._dead = False
        self._q: Optional[List[float]] = None
        self._vecs: dict = {}
        self._norms: dict = {}

    # ------------------------------------------------------------ the index

    def _text(self, e: dict) -> str:
        if e["kind"] == "card":
            words = " ".join(w for lang in (e.get("words") or []) for w in lang)
            text = "{}. {}".format(e["title"], words)
        elif e["kind"] == "part":
            text = "{} - {}".format(e["path"], e["label"])
        else:
            text = e["path"]
        return text[:TEXT_CHARS]

    def _load(self) -> dict:
        """The cached vectors of the current map, or {} for a missing, corrupt, foreign or inconsistent file."""
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8")) if self.file else None
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict) or raw.get("key") != self.dmap.key or raw.get("model") != _model():
            return {}
        stored = raw.get("vectors")
        if not isinstance(stored, dict):
            return {}
        ids = {e["id"] for e in self.units}
        out = {}
        for ident, v in stored.items():
            vec = _vector(v)
            if ident in ids and vec is not None:
                out[ident] = vec
        if len({len(v) for v in out.values()}) > 1:
            return {}
        return out

    def _save(self, vecs: dict) -> None:
        if self.file is None:
            return
        tmp = self.file.with_name("{}.{}.{}.tmp".format(self.file.name, os.getpid(), threading.get_ident()))
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            data = {"key": self.dmap.key, "model": _model(),
                    "vectors": {i: [round(x, 5) for x in v] for i, v in vecs.items()}}
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.file)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _embed(self, texts: List[str], end: float) -> Optional[List[List[float]]]:
        """One request inside what is left of the deadline; a late or broken answer is None and the server is treated
        as absent for the rest of the question."""
        remaining = end - self.clock()
        if self._dead or remaining <= 0.05:
            self._dead = True
            return None
        box: list = []

        def run():
            try:
                box.append(self.embedder(texts, remaining))
            except Exception:  # noqa: BLE001
                box.append(None)
        t = threading.Thread(target=run, daemon=True, name="docs-semantic")
        t.start()
        t.join(remaining)
        got = box[0] if box else None
        vecs = [_vector(v) for v in got] if isinstance(got, list) and len(got) == len(texts) else None
        if vecs is None or any(v is None for v in vecs) or len({len(v) for v in vecs}) > 1:
            self._dead = True
            return None
        return vecs

    def prepare(self, question: str, history=None) -> bool:
        self.ready, self._q = False, None
        if self._dead:
            return False
        text = (question or "").strip()
        if len(re.findall(r"\w+", text)) < FOLLOW_UP_WORDS:
            prev = [t for t in (history or []) if isinstance(t, dict) and str(t.get("q") or "").strip()]
            if prev:
                text = "{} {}".format(str(prev[-1]["q"]).strip(), text)
        end = self.clock() + self.deadline
        q = self._embed([text[:600]], end)
        if not q:
            return False
        vecs = self._load()
        need = [e for e in self.units if e["id"] not in vecs]
        last = 0.0
        for i in range(0, len(need), BATCH):
            if last and end - self.clock() <= last:          # a batch that cannot finish is only wasted server work
                break
            batch = need[i:i + BATCH]
            started = self.clock()
            got = self._embed([self._text(e) for e in batch], end)
            last = self.clock() - started
            if got is None:
                break
            for e, v in zip(batch, got):
                vecs[e["id"]] = v
            self._save(vecs)
        dims = {len(v) for v in vecs.values()} | {len(q[0])}
        if len(dims) > 1 or any(e["id"] not in vecs for e in self.units):
            return False                                    # half-filled or inconsistent: behave as absent
        self._q, self._vecs = q[0], vecs
        self._norms = {i: _norm(v) for i, v in vecs.items()}
        self.ready = bool(self.units) and _norm(q[0]) > 0
        return self.ready

    # ------------------------------------------------------------ the ranking

    def rank(self, among=None) -> List[dict]:
        """[{id, kind, score}] by cosine, best first (ties keep the document order); `among` limits it to those ids."""
        if not self.ready:
            return []
        qn = _norm(self._q)
        rows = []
        for order, e in enumerate(self.units):
            if among is not None and e["id"] not in among:
                continue
            n = self._norms.get(e["id"], 0.0)
            if not n:
                continue
            dot = sum(a * b for a, b in zip(self._q, self._vecs[e["id"]]))
            rows.append((-dot / (qn * n), order, {"id": e["id"], "kind": e["kind"], "score": round(dot / (qn * n), 4)}))
        rows.sort(key=lambda r: (r[0], r[1]))
        return [r[2] for r in rows]

    def top_score(self) -> float:
        rows = self.rank()
        return rows[0]["score"] if rows else 0.0

    def picks(self, cards: int = 3, sections: int = 4) -> List[dict]:
        """The fallback picker's rows: the top cards, then the top sections and parts, as ranked."""
        rows = self.rank()
        return [r for r in rows if r["kind"] == "card"][:cards] + [r for r in rows if r["kind"] != "card"][:sections]

    def hint(self, n: int = HINT_IDS) -> str:
        """The `hint_data` of step 1: the top ids by meaning, one per line, for the model to use or ignore."""
        lines = [HINT_LABEL]
        for r in self.rank()[:n]:
            e = self.dmap.get(r["id"])
            title = e["title"] if e["kind"] != "part" else "{} - {}".format(e["title"], e["label"])
            lines.append("{} | {}".format(r["id"], title))
        return "\n".join(lines) if len(lines) > 1 else ""


def _model() -> str:
    from .docs_map import EMBED_MODEL
    return EMBED_MODEL


def default(dmap, support_dir) -> Semantic:
    """The real thing: the local server on LT_EMBED_PORT (default 11435)."""
    return Semantic(dmap, support_dir)
