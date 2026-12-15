"""W2 spike: score a run of run_live.py against the synthetic reference.

  python score.py out/en/run-loopback-small

Prints and writes <run>/score.json:
  wer.me / wer.them     word error rate of each channel (all lines of the channel against all turns of it)
  latency               from the recorder's timing file: written - seg_end (seconds a line appears after the
                        phrase ended), p50/p90/max, and ASR real-time factor (asr_s / dur)
  speakers              for "them" lines with an S tag: each line is matched to the reference turn with the most
                        similar text; purity = share of lines whose S tag is the majority tag of their real speaker
"""
from __future__ import annotations

import collections
import datetime as dt
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?)(?: \[(S\d+)\])? \((\w+)\): (.*)$")


def norm(t: str) -> list[str]:
    t = unicodedata.normalize("NFKC", t).lower().replace("’", "'").replace("ʼ", "'")
    t = re.sub(r"[^\w' ]+", " ", t)
    return [w.strip("'") for w in t.split() if w.strip("'")]


def wer(ref: list[str], hyp: list[str]) -> float:
    d = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, h in enumerate(hyp, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r != h))
            prev, d[j] = d[j], cur
    return d[len(hyp)] / max(1, len(ref))


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))], 2)


def secs(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def score(run: Path) -> dict:
    res = json.loads((run / "result.json").read_text(encoding="utf-8"))
    call = run.parent
    ref = json.loads((call / "reference.json").read_text(encoding="utf-8"))
    md = Path(res["transcripts"][0])
    me_label = None
    lines = []
    for raw in md.read_text(encoding="utf-8").splitlines():
        m = LINE.match(raw)
        if m:
            lines.append({"t": m[1], "label": m[2], "sid": m[3], "lang": m[4], "text": m[5]})
    labels = collections.Counter(l["label"] for l in lines)
    cfg = json.loads((Path(res["runtime"]) / "config.json").read_text(encoding="utf-8"))
    me_label = cfg.get("me_label", "Я")
    for l in lines:
        l["ch"] = "me" if l["label"] == me_label else "them"

    out: dict = {"run": run.name, "asr": res.get("asr", "fw"), "model": res["model"], "mode": res["mode"], "lang": ref["lang"],
                 "audio_s": res["audio_s"], "lines": len(lines), "labels": dict(labels), "wer": {}}
    for ch in ("me", "them"):
        r = [w for t in ref["turns"] if t["ch"] == ch for w in norm(t["text"])]
        h = [w for l in lines if l["ch"] == ch for w in norm(l["text"])]
        out["wer"][ch] = round(wer(r, h), 3)
    r = [w for t in ref["turns"] for w in norm(t["text"])]
    h = [w for l in lines for w in norm(l["text"])]
    out["wer"]["all"] = round(wer(r, h), 3)

    # latency from the timing file (next to the md or in .work/)
    timing = [p for p in md.parent.rglob("*.timing.jsonl") if p.name in (md.name + ".timing.jsonl", md.stem + ".timing.jsonl")]
    lat, rtf, asr = [], [], []
    if timing:
        for raw in timing[0].read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(raw)
                lat.append(secs(e["written"]) - secs(e["seg_end"]))
                if e.get("dur"):
                    rtf.append(e["asr_s"] / e["dur"])
                asr.append(e["asr_s"])
            except (ValueError, KeyError, TypeError):
                continue
    out["latency"] = {"timing_file": str(timing[0]) if timing else None, "n": len(lat),
                      "written_after_end_p50": pct(lat, .5), "p90": pct(lat, .9), "max": pct(lat, 1.0),
                      "asr_s_p50": pct(asr, .5), "asr_rtf_p50": pct(rtf, .5), "asr_rtf_p90": pct(rtf, .9)}

    # speakers on the "them" channel
    them_turns = [t for t in ref["turns"] if t["ch"] == "them"]
    tagged = [l for l in lines if l["ch"] == "them" and l["sid"]]
    if tagged:
        pairs = []
        for l in tagged:
            best = max(them_turns, key=lambda t: difflib.SequenceMatcher(None, norm(t["text"]), norm(l["text"])).ratio())
            pairs.append((best["speaker"], l["sid"]))
        by_spk = collections.defaultdict(collections.Counter)
        for spk, sid in pairs:
            by_spk[spk][sid] += 1
        majority = sum(c.most_common(1)[0][1] for c in by_spk.values())
        out["speakers"] = {"tagged_lines": len(tagged), "clusters": len({s for _, s in pairs}),
                           "real": len(by_spk), "purity": round(majority / len(pairs), 3),
                           "map": {k: dict(v) for k, v in by_spk.items()}}
    else:
        out["speakers"] = {"tagged_lines": 0}
    return out


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    s = score(run)
    (run / "score.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(s, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
