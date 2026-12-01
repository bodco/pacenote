#!/usr/bin/env python3
"""PB-157: the G0 prep gold (9 hop facts, 20 v1 facts) with C's extraction from three sources, all else equal.

    python3 bench/cost/three_ways.py --mode none     # no AI: the deterministic ingest and bge-m3 vectors only
    python3 bench/cost/three_ways.py --mode local    # the model on this Mac (Ollama, rules/ai.yaml evidence local)
    python3 bench/cost/three_ways.py --mode current  # the checked-in extraction fixture (authored, the 9 of 9 runs)
    python3 bench/cost/three_ways.py --mode cloud --route codex  # a real plan route (sends the invented bench text)

The prep gold's small set only, variant C, through `run.py`'s own build and gate (`run_prep_gold`); topics are off in
every mode so the extraction source is the only difference (`--topics` keeps them in `current`, as the published
runs). Vectors: bge-m3 on a loopback port, on in every mode (`--no-vectors` turns them off). The parent process runs
under the bench's `offline()` guard; `local` sends the fixture text only to 127.0.0.1 (Ollama). Only `cloud` sends
the invented fixture text to a plan route (through the route's CLI child process, which the guard does not cover).
`--ollama-embed` takes the vectors from Ollama's bge-m3 instead (the app's int8 folder is empty on some Macs).
Writes results/three-ways-<mode>[-<tag>]-<date>.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
# the app's bge-m3 folder, read before memory_cost moves LT_SUPPORT_DIR to the scratch folder (run.py's model_dir()
# reads the support folder, so it would look in the scratch folder and find nothing)
from livetips_m0.evidence import store as _ES  # noqa: E402
os.environ.setdefault("G0_BGE_M3_DIR", str(_ES.support_dir() / "models" / "bge-m3-int8"))
sys.path.insert(0, str(HERE))
import memory_cost as MC  # noqa: E402  (sets LT_EVIDENCE and the sys.path of spikes/m0)

from livetips_m0.evidence import worker as W  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mode", choices=("none", "local", "current", "cloud"), required=True)
    ap.add_argument("--route", choices=("codex", "code"), default="codex",
                    help="cloud only: the plan route the invented bench text is sent to")
    ap.add_argument("--topics", action="store_true", help="current only: keep the topic step (as the published runs)")
    ap.add_argument("--no-vectors", action="store_true")
    ap.add_argument("--ollama-embed", action="store_true",
                    help="vectors from Ollama's bge-m3 on 127.0.0.1:11434 (same /api/embed protocol) instead of the "
                         "app's bundled int8 model folder")
    ap.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    rb = MC.g0()
    orig = rb.build_prep
    passes = []
    readings = []           # cloud: the account's windows (5-hour, weekly) each answer reported, numbers only

    class Reading:
        """W.ChildTransport that keeps the account usage of every answer (never the prompt or the reply)."""
        def __init__(self):
            self.inner = W.ChildTransport()

        def start(self, req):
            h = self.inner.start(req)
            res = h.result

            def result():
                ans = res()
                if ans.get("account_usage"):
                    readings.append(ans["account_usage"])
                return ans
            h.result = result
            return h

    transport = Reading() if a.mode == "cloud" else None

    def build_prep(base, gold, gold2, sha, extract=True, topics=True, strict=True, scale=False):
        if a.mode == "current":
            return orig(base, gold, gold2, sha, extract=extract, topics=topics and a.topics, strict=strict, scale=scale)
        ctx = orig(base, gold, gold2, sha, extract=False, topics=False, strict=strict, scale=scale)
        if a.mode in ("local", "cloud") and extract:
            t0 = time.time()
            if a.mode == "local":
                settings = {"route": "local", "extract": True, "topics": "lazy", "local_overflow": False,
                            "ceilings": {"minutes": {"pass": 100000, "day": 100000, "all_projects_day": 100000}}}
            else:
                # never the model on this Mac in place of the route asked for; the pass stops at 40% of the 5-hour
                # window it spends (the bench is about 31% at 0.5% a request) or when the window is above 70%
                settings = {"route": a.route, "extract": True, "topics": "lazy", "local_overflow": False,
                            "no_local": True,
                            "ceilings": {"pct": {"pass": 40, "day": 40, "all_projects_day": 40, "stop_above": 70},
                                         "usd": {"pass": 1, "day": 1, "all_projects_day": 1}}}
            r = W.extract_pass(ctx["store"], str(ctx["root"]), settings, transport)
            st = ctx["store"]
            items = {x["status"]: x["n"] for x in st.q("SELECT status, count(*) n FROM run_item WHERE run_id=? GROUP BY status",
                                                       (r["id"],))}
            passes.append({k: r.get(k) for k in ("status", "route", "model", "requests", "in_tokens", "out_tokens", "catalog_tokens",
                                                 "segments_done", "seconds", "error", "fallback_from")}
                          | {"items": items, "wall_s": round(time.time() - t0, 1),
                             "claims": st.one("SELECT count(*) FROM claim")[0],
                             "entities": st.one("SELECT count(*) FROM entity")[0]})
        return ctx

    rb.build_prep = build_prep
    gold, gold2 = rb.load_gold(rb.GOLD), rb.load_gold(rb.GOLD2)
    sha = hashlib.sha256(rb.GOLD2.read_bytes()).hexdigest()
    mdir = None if a.no_vectors or a.ollama_embed else rb.model_dir()
    if not (a.no_vectors or a.ollama_embed) and (mdir is None or not Path(mdir).is_dir()):
        raise SystemExit("no bge-m3 model folder: " + str(mdir))
    t0 = time.time()
    with rb.offline() as blocked, rb.site_server(rb.FIX / "site") as site, \
            tempfile.TemporaryDirectory(prefix="pb157-") as tmp, rb.store_env(Path(tmp)), rb.embed_server(mdir) as emb:
        if mdir is not None and emb is None:
            raise SystemExit("the bge-m3 embed server did not come up")
        rb.PREP_OPTS["embedder"] = MC.IG.LoopbackEmbedder(port=11434, timeout=300.0) if a.ollama_embed else emb
        res = rb.run_prep_gold(rb.variant("C"), gold, gold2, sha, Path(tmp), site, ("small",))
    bs = res.get("build_summary") or {}
    out = {"mode": a.mode, "topics": bool(a.topics and a.mode == "current"), "vectors": res.get("vectors"),
           "date": dt.date.today().isoformat(), "commit": MC.git("rev-parse", "--short", "HEAD").strip(),
           "seconds": round(time.time() - t0, 1), "blocked_connections": len(blocked),
           "hop_facts": {"C": (bs.get("C") or {}).get("hop_found"), "B": (bs.get("B") or {}).get("hop_found"),
                         "of": res.get("hop_facts"), "C_ids": (bs.get("C") or {}).get("hop_ids")},
           "reason_valid": (bs.get("C") or {}).get("reason_valid"),
           "embedder": "ollama bge-m3" if a.ollama_embed else ("app bge-m3-int8" if mdir else None),
           "v1": bs.get("v1"), "v1_missed": [{k: v for k, v in t.items() if k.endswith("_missed") or k == "id"}
                                             for t in ((res.get("build") or {}).get("v1") or {}).get("targets") or []],
           "gate": res.get("gate"), "fixture": res.get("fixture"), "local_passes": passes,
           "route": a.route if a.mode == "cloud" else None,
           "account_windows": {"first": readings[0], "last": readings[-1], "answers": len(readings)} if readings else None,
           "build_summary": bs}
    name = "three-ways-{}{}-{}.json".format(a.mode, "-" + a.tag if a.tag else "", out["date"])
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / name).write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n",
                                         encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("mode", "hop_facts", "reason_valid", "v1", "seconds", "local_passes")},
                     indent=1, default=str))
    print("wrote results/" + name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
