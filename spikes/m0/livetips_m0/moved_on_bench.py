"""PB-139: measure the moved-on rule with its meaning check before turning it on (rules/diet.yaml > moved_on).

Labeled cases (Fixtures/moved-on-cases.jsonl): a trigger line, the late tip, the lines after it and a label,
"same" (the same subject in other words) or "moved" (the talk left the subject). Every case goes through the real
Engine._moved_on 28 s after its line, once with the words alone and once per same_topic_min with the meaning check.

  false drops   "same" cases dropped (must be near zero before the rule is turned on)
  kept late     "moved" cases kept (late tips still shown; the cost of a low threshold)
  by_lang       both per language (UK apart from EN)
  by_split      both per split: "tune" (the first 16 cases) and "holdout" (32 cases added in fix r2, written before
                their similarities were seen). A threshold picked on all cases has no unseen cases left.
  latency       time of one meaning check (p50, p95, max), cost per call hour (local model: $0)
  replays       with --timing: timing files of replays run with the rule on (python -m livetips_m0.replay
                --moved-on): meaning checks per call hour (hours summed per file), verdicts (same, moved,
                unavailable) and the live check time p50, p95. Replays have no labels: false drops and kept
                late tips are measured on the labeled cases only.

  python -m livetips_m0.moved_on_bench --cases ../../Fixtures/moved-on-cases.jsonl \
      [--port 11435 | --model-dir <dir with model_quantized.onnx>] [--min 0.5 0.55 0.6 0.65 0.7] \
      [--timing runs/r1/<stem>.app.timing.jsonl ...] [--out runs/moved-on.json]

Nothing is written unless --out is given. Without a model (server down, no --model-dir) every case is "unavailable"
and the report says so: no false-drop number is made up.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import topic_meaning
from .engine import TipRun
from .providers import FakeProvider
from .replay import build_engine
from .transcript import parse_line

FIX = Path(__file__).absolute().parents[3] / "Fixtures"
LATE_S = 28.0          # past stale_after_s: only a red tip or a co-driver card is still shown this late
CFG = {"variant": "moved-on-bench", "models": {"classify": "fake", "tip": "fake"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": [], "langs": ["en", "uk"], "tips_lang": "en",
       "active_rate_seconds": 45, "periodic_classify_s": 999, "situation": False, "speech_card": False,
       "hedge": {"enabled": False}, "deep_lookup": False,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}


def load_cases(path: Path) -> List[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _pct(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(round(q * (len(s) - 1))))], 1)


def judge(case: dict, tmp: Path, meaning: Optional[topic_meaning.MeaningCheck]) -> Optional[str]:
    """The real Engine._moved_on on one case: "topic_moved_on" (dropped) or None (kept)."""
    clock = {"t": 36000.0}
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp / "spend.json")))
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp / "out", lambda: clock["t"], FakeProvider(lambda m, u: "{}"))
    eng.moved_on = dict(eng.moved_on, enabled=True)
    eng.topic_meaning = meaning
    lang = case.get("lang", "en")
    q = parse_line("[10:00:00] Other ({}): {}".format(lang, case["line"]), 1, "Me")
    eng.history[:] = [q]
    for n, a in enumerate(case["after"]):
        eng.history.append(parse_line("[10:00:{:02d}] {} ({}): {}".format(4 + 4 * n, a.get("who", "Other"), lang,
                                                                         a["text"]), 2 + n, "Me"))
    clock["t"] = 36000.0 + LATE_S
    run = TipRun(q, case.get("trigger", "question_any"), {}, None, "bench-" + case["id"])
    run.obj = dict(case["tip"], level=case["tip"].get("level", "orange"))
    case["_span"] = run.span
    return eng._moved_on(run, run.obj)


def _file_hours(path: Path, rows: List[dict]) -> float:
    """One replay's length: call_span_s from its <stem>.app.summary.json when there is one (timing rows cover only
    the tip runs), else the spread of its own timing rows. Every replay clock starts near the same value, so the
    files are never pooled (fix r1: pooled max minus min undercounted the hours of two or more files)."""
    name = path.name
    if name.endswith(".app.timing.jsonl"):
        try:
            span = json.loads(path.with_name(name[:-len(".app.timing.jsonl")] + ".app.summary.json")
                              .read_text(encoding="utf-8")).get("call_span_s")
            if isinstance(span, (int, float)) and span > 0:
                return float(span) / 3600.0
        except (OSError, ValueError):
            pass
    times = [float(r[k]) for r in rows for k in ("available_at", "seg_end", "emit_at") if isinstance(r.get(k), (int, float))]
    return (max(times) - min(times)) / 3600.0 if len(times) > 1 else 0.0


def checks_per_hour(paths: List[Path]) -> Optional[dict]:
    """Replays run with the rule on (python -m livetips_m0.replay --moved-on): how many meaning checks a call hour
    makes, their verdicts (an "unavailable" one kept its tip because the model was down or late) and their live time.
    Replays carry no labels: false drops and kept late tips come only from the labeled cases."""
    hours, checks = 0.0, []
    for p in paths:
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        hours += _file_hours(p, rows)
        checks += [r["moved_on_meaning"] for r in rows if isinstance(r.get("moved_on_meaning"), dict)]
    verdicts = {v: sum(c.get("verdict") == v for c in checks) for v in ("same", "moved", "unavailable")}
    ms = [float(c["ms"]) for c in checks if c.get("ms") is not None]
    return {"files": len(paths), "checks": len(checks), "hours": round(hours, 3),
            "per_hour": round(len(checks) / hours, 2) if hours > 0 else None, "verdicts": verdicts,
            "ms_p50": _pct(ms, 0.5), "ms_p95": _pct(ms, 0.95)}


def run_bench(cases: List[dict], embedder: Callable, mins: List[float], timeout_s: float = 0.5,
              wait_s: float = 5.0) -> dict:
    # every check sends the live request ([tip] + lines in one call): the model quantizes a request as a whole.
    # The bench waits up to wait_s (a cold model) so every case gets a verdict; a check over timeout_s would keep
    # its tip live, and over_live_timeout counts those.
    emb = embedder
    wait = max(timeout_s, wait_s)
    with tempfile.TemporaryDirectory() as td:
        words = {c["id"]: judge(c, Path(td) / ("w-" + c["id"]), None) for c in cases}
        lat, avail = [], set()
        for c in cases:                       # first pass: the latency of one check per case
            judge(c, Path(td) / ("l-" + c["id"]), topic_meaning.MeaningCheck(
                {"same_topic_min": 1.1, "timeout_s": wait}, embedder=emb))
            m = c["_span"].get("moved_on_meaning")
            if m and m.get("verdict") != "unavailable":
                avail.add(c["id"])
                lat.append(float(m["ms"]))
        per_min = []
        for t in mins:
            got = {c["id"]: judge(c, Path(td) / "m{}-{}".format(t, c["id"]), topic_meaning.MeaningCheck(
                {"same_topic_min": t, "timeout_s": wait}, embedder=emb)) for c in cases}
            per_min.append(dict(_score(cases, got), same_topic_min=t, **_groups(cases, got)))
    sims = {c["id"]: (c["_span"].get("moved_on_meaning") or {}).get("sim") for c in cases}
    return {"cases": len(cases), "same": sum(c["label"] == "same" for c in cases),
            "moved": sum(c["label"] == "moved" for c in cases), "meaning_available": len(avail),
            "words": dict(_score(cases, words), **_groups(cases, words)),
            # an unanswered check keeps every tip: with no model at all those zeros would be no measurement
            "meaning": per_min if avail else None, "meaning_unavailable": len(cases) - len(avail),
            "latency_ms": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95), "max": max(lat) if lat else None,
                           # the bench waits for the model; live gives up after timeout_s and keeps the tip
                           "over_live_timeout": sum(x > timeout_s * 1000 for x in lat)},
            "cost_usd_per_call_hour": 0.0, "sims": sims}


def _groups(cases: List[dict], got: Dict[str, Optional[str]]) -> dict:
    """Fix r2: the same score per language (UK apart from EN) and per split ("tune": the first 16 cases, "holdout": the
    cases added later, written before their similarities were seen), so a threshold fitted to one split shows how it
    does on the other."""
    def by(field: str, default: str) -> dict:
        keys = sorted({c.get(field, default) for c in cases})
        return {k: {n: v for n, v in _score([c for c in cases if c.get(field, default) == k], got).items()
                    if not n.endswith("_ids")} for k in keys}
    return {"by_lang": by("lang", "en"), "by_split": by("split", "tune")}


def _score(cases: List[dict], got: Dict[str, Optional[str]]) -> dict:
    same = [c for c in cases if c["label"] == "same"]
    moved = [c for c in cases if c["label"] == "moved"]
    fd = [c["id"] for c in same if got[c["id"]]]
    kept = [c["id"] for c in moved if not got[c["id"]]]
    return {"false_drops": len(fd), "false_drop_ids": fd, "false_drop_rate": round(len(fd) / len(same), 3) if same else None,
            "moved_dropped": len(moved) - len(kept), "kept_late": len(kept), "kept_late_ids": kept}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cases", type=Path, default=FIX / "moved-on-cases.jsonl")
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--model-dir", type=Path)
    ap.add_argument("--timeout-s", type=float, default=0.5)
    ap.add_argument("--min", type=float, nargs="+", default=[0.5, 0.55, 0.6, 0.65, 0.7])
    ap.add_argument("--timing", type=Path, nargs="*", default=[])
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.model_dir:
        from .embed_server import Engine as Onnx
        model = Onnx(a.model_dir)
        embedder = lambda texts: model.embed(texts).tolist()          # noqa: E731
        source = "model-dir"
    else:
        embedder = topic_meaning.loopback_embedder(a.port, max(a.timeout_s, 5.0))   # the bench waits for a cold model
        source = "127.0.0.1:{}".format(a.port)
    rep = dict(run_bench(load_cases(a.cases), embedder, a.min, a.timeout_s), embedder=source)
    if a.timing:
        rep["replays"] = checks_per_hour(a.timing)
    if not rep["meaning_available"]:
        rep["note"] = "no embedding model answered: meaning numbers are not measured"
    text = json.dumps(rep, ensure_ascii=False, indent=2)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
