"""PB-150: rerank the related evidence of a preparation by how close each item is to the call (preparation only).

    order(items, sims, weight) -> (items, info)        pure: the new order from given similarities
    similarities(store, items, query_vec) -> {...}     cosine of the call's query vector with each item's stored vectors
    apply(store, items, query_vec, P) -> (items, info) what related.select runs between its sort and its cut

Local only and model-free at this step: it reuses the query vector related.select already asked the bundled bge-m3
server for (the text search's vector) and the snippet vectors the ingest stored, so no text leaves the Mac and no new
model call is made. A claim or an edge takes the best cosine of the snippets all its passing quotes come from, also
quotes the item does not show in the block (it only orders, so no content or access changes); a topic sentence has no vector and keeps a neutral score. The similarity moves a scored item's rank by at most `weight`/2
up or down. The ranks of `related._score` are not tiered (the 3/2/1 base for seed, hop1 and hop2 gets recency, open,
confirmation and derived bonuses on top), so this is the real limit: two scored items more than `weight` apart never
swap, and a scored item and one without a vector never swap when they are more than `weight`/2 apart. Closer items
can swap whatever their kind, so a one-hop item can pass a seed claim that was less than `weight` above it.

Silent fallback: no query vector (the embed server is down, vectors are off), no stored vectors, or any error ->
the items come back in the same order, the same list. The live path never calls this (related.select runs only in
the preparation build, the bench and the CLI preview). The setting is `rules/evidence.yaml` `prep.rerank` (team
default) and the request's `features.evidence_rerank` (true or false), which wins (related.for_build; the app does
not send that key yet).
"""
from __future__ import annotations

import struct
import time
from typing import Dict, List, Optional, Tuple

from . import store as S


def _cos(q: List[float], qn: float, blob) -> Optional[float]:
    if not blob:
        return None
    v = struct.unpack("<{}e".format(len(blob) // 2), blob)
    if len(v) != len(q):
        return None
    vn = sum(x * x for x in v) ** 0.5
    if not vn:
        return None
    return sum(a * b for a, b in zip(q, v)) / (qn * vn)


def similarities(store: S.Store, items: List[dict], query_vec) -> Dict[int, float]:
    """{index in items: cosine} for the items with a stored vector. Only snippets the access tables pass are read
    (the `_snip` table of the request's prepared context, as search reads them)."""
    q = [float(x) for x in query_vec]
    qn = sum(x * x for x in q) ** 0.5
    if not qn:
        return {}
    out: Dict[int, float] = {}
    for n, it in enumerate(items):
        k = it.get("kind")
        if k == "snippet":
            rows = store.q("SELECT sn.vec FROM snippet sn JOIN _snip x ON x.sid=sn.id AND x.cls='pass' AND x.tok=1"
                           " WHERE sn.id=? AND sn.vec IS NOT NULL", (it.get("id"),))
        elif k in ("claim", "edge"):
            rows = store.q("SELECT sn.vec FROM evidence ev JOIN _snip x ON x.sid=ev.snippet_id AND x.cls='pass'"
                           " AND x.tok=1 JOIN snippet sn ON sn.id=ev.snippet_id WHERE ev.target=? AND ev.target_id=?"
                           " AND sn.vec IS NOT NULL", (k, it.get("id")))
        else:
            continue
        cs = [c for c in (_cos(q, qn, r[0]) for r in rows) if c is not None]
        if cs:
            out[n] = round(max(cs), 6)
    return out


def _sort_key(it: dict):
    # related.select's own order: rank down, then newest first, then the item key
    return (-it["rank"], "".join(chr(0x10FFFF - ord(c)) for c in str(it.get("said_at") or "")), it["item_key"])


def order(items: List[dict], sims: Dict[int, float], weight: float) -> Tuple[List[dict], dict]:
    """The items in the new order. Each item with a similarity gets weight * (its min-max share among the scored items
    - 0.5) added to its rank (so between -weight/2 and +weight/2); an item without one gets nothing. Fewer than two
    scored items, a flat set or weight 0: the same list, unchanged."""
    info = {"used": False, "scored": len(sims)}
    if not items or len(sims) < 2 or weight <= 0:
        info["why"] = "empty" if not items else "no vectors" if len(sims) < 2 else "weight 0"
        return items, info
    lo, hi = min(sims.values()), max(sims.values())
    if hi - lo <= 1e-9:
        info["why"] = "flat"
        return items, info
    out = []
    for n, it in enumerate(items):
        it = dict(it)
        if n in sims:
            it["rank_before"] = it["rank"]
            it["rank"] = round(it["rank"] + weight * ((sims[n] - lo) / (hi - lo) - 0.5), 6)
        out.append(it)
    out.sort(key=_sort_key)
    info["used"] = True
    info["moved"] = sum(1 for a, b in zip(items, out) if a["item_key"] != b["item_key"])
    return out, info


def apply(store: Optional[S.Store], items: List[dict], query_vec, P: dict) -> Tuple[List[dict], dict]:
    """The rerank step of related.select: never raises, never changes the items' content, only their order."""
    t0 = time.monotonic()
    if not items:
        return items, {"used": False, "why": "empty", "ms": 0.0}
    if query_vec is None or store is None:
        return items, {"used": False, "why": "no query vector", "ms": 0.0}
    try:
        sims = similarities(store, items, query_vec)
        out, info = order(items, sims, float(P.get("rerank_weight") or 0.0))
    except Exception as e:  # noqa: BLE001  a store or vector problem: the selection goes on in its own order
        out, info = items, {"used": False, "why": "error ({})".format(type(e).__name__)}
    info["ms"] = round((time.monotonic() - t0) * 1000, 1)
    return out, info
