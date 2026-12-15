"""W2 spike: the tips engine (spikes/m0/livetips_m0) on a transcript made on Windows, without UI and without a model.

The provider is a deterministic fake (like spikes/m0/tests/test_engine.py): classify always asks for a tip, the tip
echoes the trigger that reached it. So the run shows which moments the engine's local layer (cue words, the PM's name,
questions, new requirements, commitments, frustration, diet) picks out of the Windows ASR text, and compares them with
the same engine on the exact script (reference.json turned into a transcript with the same timing shape).

  python run_engine.py out/en/run-loopback-small [--speed 20]

Writes <run>/engine/ (the engine's own sidecars) and <run>/engine.json (the comparison).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
M0 = HERE.parent.parent / "spikes" / "m0"
sys.path.insert(0, str(M0))
if sys.platform == "win32":
    sys.path.insert(0, str(HERE / "compat"))   # fcntl shim, see compat/fcntl.py

TRIGGER_RX = re.compile(r"\b(direct_question|your_turn|new_requirement|pm_commitment|frustration|add_fact|"
                        r"name_called|question|risk|decision|estimate)\b")


def responder(model: str, user: str) -> str:
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "classify", "topic": "t", "reason": "fake"})
    m = TRIGGER_RX.search(user)
    trig = m.group(1) if m else "other"
    return json.dumps({"gist": f"[{trig}]", "level": "orange", "phrase": "ok", "topic": trig})


def reference_transcript(call: Path, out: Path, me_label: str, them_label: str) -> Path:
    """reference.json -> <stem>.md + .md.timing.jsonl as the recorder writes them, lines written 1.0 s after the end."""
    ref = json.loads((call / "reference.json").read_text(encoding="utf-8"))
    t0 = dt.datetime(2026, 12, 4, 10, 0, 0)
    out.mkdir(parents=True, exist_ok=True)
    md = out / "2026-12-04-1000-reference.md"
    rows, timing = [f"# Live transcript: reference", "", "- Project: spike", "- Start: 2026-12-04 10:00:00", ""], []
    for t in ref["turns"]:
        s = t0 + dt.timedelta(seconds=t["start"])
        e = t0 + dt.timedelta(seconds=t["end"])
        label = me_label if t["ch"] == "me" else them_label
        rows.append(f"[{s:%H:%M:%S}] {label} ({ref['lang']}): {t['text']}")
        timing.append({"t": f"{s:%H:%M:%S}", "ch": t["ch"], "lang": ref["lang"], "dur": round(t["end"] - t["start"], 2),
                       "seg_end": e.strftime("%H:%M:%S.%f")[:-3],
                       "asr_s": 0.0, "written": (e + dt.timedelta(seconds=1)).strftime("%H:%M:%S.%f")[:-3]})
    md.write_text("\n".join(rows) + "\n", encoding="utf-8")
    (out / (md.name + ".timing.jsonl")).write_text("\n".join(json.dumps(x) for x in timing) + "\n", encoding="utf-8")
    return md


def run_engine(md: Path, out: Path, cfg: dict, speed: float) -> list[dict]:
    from livetips_m0 import call_layout
    from livetips_m0.providers import FakeProvider
    from livetips_m0.replay import replay
    replay(dict(cfg), md, out, speed=speed, provider=FakeProvider(responder), verbose=False)
    tips_p = call_layout.sidecar(out / md.name[:-3], ".app.tips.jsonl")
    tips = []
    for raw in tips_p.read_text(encoding="utf-8").splitlines() if tips_p.exists() else []:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if e.get("gist") or e.get("kind") in ("tip", "card"):
            tips.append({"t": e.get("t") or e.get("time"), "kind": e.get("kind"), "gist": e.get("gist"),
                         "trigger": e.get("trigger") or e.get("topic"), "line": (e.get("line") or e.get("quote") or "")[:80]})
    return tips


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--speed", type=float, default=20.0)
    a = ap.parse_args()
    run = a.run.resolve()
    res = json.loads((run / "result.json").read_text(encoding="utf-8"))
    rcfg = json.loads((Path(res["runtime"]) / "config.json").read_text(encoding="utf-8"))
    me_label, them_label = rcfg.get("me_label", "Я"), rcfg.get("them_label", "Співрозмовник")
    lang = res["lang"]
    cfg = {"provider": "fake", "models": {"classify": "fake-classify", "tip": "fake-tip"}, "cache_ttl": "5m",
           "direct_route": True, "periodic_classify_s": 20, "max_parallel_calls": 4,
           "max_tokens": {"classify": 120, "tip": 300}, "me_label": me_label, "them_label": them_label,
           "name_aliases": ["Mike", "Майк", "Майку", "Майкл"], "langs": [lang], "tips_lang": lang,
           "audience": "auto", "call_type": "auto", "lookup_prewarm": False, "speech_card": False,
           "budget": {"ledger": str(run / "engine" / "spend.json"), "call_soft_usd": 2.0, "call_hard_usd": 5.0,
                      "monthly_hard_usd": 100.0}}
    asr_md = Path(res["transcripts"][0])
    out = {"asr": run_engine(asr_md, run / "engine" / "asr", cfg, a.speed),
           "reference": run_engine(reference_transcript(run.parent, run / "engine" / "ref-src", me_label, them_label),
                                   run / "engine" / "ref", cfg, a.speed)}
    summary = {k: {"tips": len(v), "triggers": sorted({str(x["gist"]) for x in v})} for k, v in out.items()}
    (run / "engine.json").write_text(json.dumps({"summary": summary, **out}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
