"""The talk of a Presentation call and its rehearsal (rules/presentation.yaml, rules/rehearsal.yaml), the logic of
LiveTips/Talk.swift (TalkSlide), LiveTips/Rehearsal.swift (steps, last result, Apply to talk) and
LiveTipsCore/Presentation.swift (TalkTime, TalkMerge.list) re-homed in the core for the Windows client. The file is
<base>.slides.json; the recorder, the tips window and the rehearsal read the same file. The rehearsal's questions and
score are livetips_m0.rehearse (AI); this module only reads and writes files.

  python -m livetips_m0.talk show --base <base> --support <dir>
  python -m livetips_m0.talk edit --base <base> --n 3 --set '{"say": "...", "sec": 90, "skip": true}'
  python -m livetips_m0.talk result --base <base> --support <dir> --actual '{"1": 80}' --scored <file>
      the rehearsal is over: the score, the slides that ran over, the proposal for the talk; the last result is kept
  python -m livetips_m0.talk apply --base <base> --proposal <file>     the PM saved the proposal after reviewing it
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import call_layout


def num(s: dict) -> Optional[int]:
    v = s.get("n")
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def secs(s: dict) -> int:
    try:
        return int(float(s.get("sec", 60)))
    except (TypeError, ValueError):
        return 60


def clock(seconds: int) -> str:
    s = abs(int(seconds))
    h, m, r = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"


def short_list(ns: List[int]) -> str:
    """ "3, 6-8": a short list of slide numbers (TalkMerge.list)."""
    s = sorted(set(ns))
    parts, i = [], 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1:
            j += 1
        parts.append(f"{s[i]}-{s[j]}" if j - i >= 2 else ", ".join(str(x) for x in s[i:j + 1]))
        i = j + 1
    return ", ".join(parts)


def path(base: str) -> Path:
    return Path(call_layout.sidecar(base, ".slides.json"))


def load(base: str) -> dict:
    try:
        d = json.loads(path(base).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(base: str, d: dict) -> None:
    p = path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# ---------- one slide as "Your talk" shows it (TalkSlide) ----------

def view(d: dict, index: int) -> dict:
    says, rest = [], []
    for b in d.get("body") or []:
        if isinstance(b, str):
            says.append(b)
        elif isinstance(b, dict) and isinstance(b.get("t"), str):
            (says if (b.get("k") or "p") == "p" else rest).append(b["t"] if (b.get("k") or "p") == "p" else {"k": b.get("k"), "t": b["t"]})
    qa = [{"q": x["q"], "a": str(x.get("a") or "")} for x in d.get("qa") or [] if isinstance(x, dict) and isinstance(x.get("q"), str)]
    return {"n": num(d) or index + 1, "title": str(d.get("title") or ""), "who": str(d.get("who") or "me"),
            "speaker": str(d.get("speaker") or ""), "sec": secs(d), "say": "\n".join(says),
            "numbers": [x for x in d.get("numbers") or [] if isinstance(x, str)], "qa": qa,
            "skip": bool(d.get("skip")), "short": str(d.get("short") or ""), "edited": bool(d.get("edited")), "other": rest,
            "mine": str(d.get("who") or "me") != "other"}


def keywords(q: str) -> List[str]:
    out: List[str] = []
    for w in re.split(r"[^\w]+", q.lower()):
        if len(w) >= 4 and not w.isdigit() and w not in out:
            out.append(w)
    return out[:5]


def merged(v: dict, d: dict) -> dict:
    """The edited view written back into the slide's dict (TalkSlide.merged): other fields kept."""
    m = dict(d)
    m.update(n=v["n"], title=v["title"], sec=int(v["sec"]), skip=bool(v["skip"]), short=v["short"], edited=bool(v["edited"]))
    m["numbers"] = [x for x in v.get("numbers") or [] if str(x).strip()]
    says = [l.strip() for l in str(v.get("say") or "").split("\n") if l.strip()]
    m["body"] = [{"k": "p", "t": s} for s in says] + list(v.get("other") or [])
    old = [x for x in d.get("qa") or [] if isinstance(x, dict)]
    qa = []
    for x in v.get("qa") or []:
        if not str(x.get("q") or "").strip():
            continue
        o = dict(next((y for y in old if y.get("q") == x["q"]), {}))
        o["q"], o["a"] = x["q"], str(x.get("a") or "")
        if not o.get("keywords"):          # a question the PM added needs trigger words, or the recorder drops it
            o["keywords"] = keywords(x["q"])
        qa.append(o)
    m["qa"] = qa
    return m


EDITABLE = ("title", "sec", "say", "numbers", "qa", "skip", "short")


def edit(base: str, n: int, change: dict) -> dict:
    d = load(base)
    slides = d.get("slides") or []
    for i, s in enumerate(slides):
        if isinstance(s, dict) and (num(s) or i + 1) == n:
            v = view(s, i)
            for k in EDITABLE:
                if k in change:
                    v[k] = change[k]
            v["sec"] = max(10, min(3600, int(v["sec"])))
            v["edited"] = True
            slides[i] = merged(v, s)
            _save(base, d)
            return view(slides[i], i)
    raise ValueError(f"no slide {n}")


# ---------- the rehearsal (Rehearsal.swift) ----------

def steps(base: str) -> List[dict]:
    """The PM's steps: the slides (who me or shared) or the outline sections not a colleague's."""
    slides = [view(s, i) for i, s in enumerate(load(base).get("slides") or []) if isinstance(s, dict)]
    if slides:
        return [{"n": v["n"], "title": v["title"], "say": [l for l in v["say"].split("\n") if l], "secs": v["sec"],
                 "numbers": v["numbers"]} for v in slides if v["mine"]]
    try:
        o = json.loads(Path(call_layout.sidecar(base, ".outline.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for i, sec in enumerate(o.get("sections") or []):
        if isinstance(sec, dict) and sec.get("who") != "other":
            out.append({"n": i + 1, "title": str(sec.get("title") or ""), "say": [str(x) for x in (sec.get("points") or [])[:3]],
                        "secs": secs(sec), "numbers": [str(x) for x in sec.get("numbers") or []]})
    return out


def last_path(support: str, base: str) -> Path:
    return Path(support) / "rehearsals" / (os.path.basename(base) + ".json")


def last(support: str, base: str) -> Optional[dict]:
    try:
        d = json.loads(last_path(support, base).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def talk_mtime(base: str) -> Optional[float]:
    try:
        return path(base).stat().st_mtime
    except OSError:
        return None


def entry(support: str, base: str) -> dict:
    """The entry line: the last result (marked "before update" when the talk changed after it), or the time a
    rehearsal takes (the plan plus 4 minutes of questions)."""
    l = last(support, base)
    if l:
        def ts(s):
            try:
                return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
            except ValueError:
                return 0.0
        mt = talk_mtime(base)
        ref = ts(l.get("talkAt") or l.get("date"))
        return {"last": l, "before_update": bool(mt and mt - ref > 60), "minutes": None}
    mins = max(5, (sum(s["secs"] for s in steps(base)) + 4 * 60) // 60)
    return {"last": None, "before_update": False, "minutes": mins}


def average(scored: List[dict]) -> float:
    s = [int(a.get("score") or 0) for a in scored if int(a.get("score") or 0) > 0]
    return 0.0 if not s else math.floor(sum(s) / len(s) * 2 + 0.5) / 2


def over_slides(st: List[dict], actual: Dict[int, int]) -> List[int]:
    """Up to 3 slides that ran over their budget by more than 15 s, the worst first, then in order."""
    over = [s for s in st if actual.get(s["n"], 0) > s["secs"] + 15]
    over.sort(key=lambda s: -(actual.get(s["n"], 0) - s["secs"]))
    return sorted(s["n"] for s in over[:3])


def proposal(st: List[dict], actual: Dict[int, int], scored: List[dict]) -> dict:
    """Apply to talk: shorter text on the slides that ran over (as many sentences as the budget allows) and the
    better answers (score under 4) into the Q&A of their slide. Nothing is saved here."""
    over = over_slides(st, actual)
    say: Dict[str, str] = {}
    for s in st:
        if s["n"] not in over:
            continue
        ratio = s["secs"] / max(1, actual.get(s["n"], s["secs"]))
        sentences = [x.strip() for line in s["say"] for x in line.split(". ") if x.strip()]
        keep = max(1, int(len(sentences) * ratio))
        if keep < len(sentences):
            say[str(s["n"])] = "\n".join(x if x.endswith((".", "?")) else x + "." for x in sentences[:keep])
    qa: Dict[str, List[dict]] = {}
    for a in scored:
        n, b, q = a.get("slide"), str(a.get("better") or ""), str(a.get("q") or "")
        if isinstance(n, int) and b and q and int(a.get("score") or 5) < 4:
            qa.setdefault(str(n), []).append({"q": q, "a": b})
    return {"say": say, "qa": qa, "slides": sorted({int(k) for k in list(say) + list(qa)})}


def result(support: str, base: str, actual: Dict[int, int], scored: List[dict], overall: str = "") -> dict:
    st = steps(base)
    avg = average(scored)
    plan = sum(s["secs"] for s in st)
    ran = sum(actual.values())
    now = datetime.now(timezone.utc).timestamp()
    mt = talk_mtime(base)
    rec = {"date": _iso(now), "score": avg, "seconds": {str(k): int(v) for k, v in actual.items()}}
    if mt:
        rec["talkAt"] = _iso(mt)
    p = last_path(support, base)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    over = over_slides(st, actual)
    return {"ok": True, "score": avg, "overall": overall, "plan": plan, "ran": ran, "over": over,
            "over_list": short_list(over), "over_by": clock(ran - plan) if ran > plan else "",
            "proposal": proposal(st, actual, scored)}


def apply(base: str, prop: dict) -> dict:
    d = load(base)
    slides = d.get("slides") or []
    changed = []
    for i, s in enumerate(slides):
        if not isinstance(s, dict):
            continue
        v = view(s, i)
        key = str(v["n"])
        hit = False
        if key in (prop.get("say") or {}):
            v["say"] = prop["say"][key]
            hit = True
        for x in (prop.get("qa") or {}).get(key) or []:
            j = next((k for k, y in enumerate(v["qa"]) if y["q"] == x["q"]), None)
            if j is None:
                v["qa"].append({"q": x["q"], "a": x["a"]})
            else:
                v["qa"][j]["a"] = x["a"]
            hit = True
        if hit:
            v["edited"] = True
            slides[i] = merged(v, s)
            changed.append(v["n"])
    if changed:
        _save(base, d)
    return {"ok": True, "changed": changed}


def show(base: str, support: str) -> dict:
    d = load(base)
    slides = [view(s, i) for i, s in enumerate(d.get("slides") or []) if isinstance(s, dict)]
    mine = sum(s["sec"] for s in slides if s["mine"])
    return {"ok": True, "exists": path(base).exists(), "title": d.get("title", ""), "talk_min": d.get("talk_min"),
            "qa_min": d.get("qa_min"), "slides": slides, "mine_sec": mine, "total_sec": sum(s["sec"] for s in slides),
            "steps": steps(base), "rehearsal": entry(support, base)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.talk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--base", required=True)
    s.add_argument("--support", required=True)
    e = sub.add_parser("edit")
    e.add_argument("--base", required=True)
    e.add_argument("--n", type=int, required=True)
    e.add_argument("--set", required=True)
    r = sub.add_parser("result")
    r.add_argument("--base", required=True)
    r.add_argument("--support", required=True)
    r.add_argument("--actual", default="{}")
    r.add_argument("--scored", default="")
    r.add_argument("--overall", default="")
    a = sub.add_parser("apply")
    a.add_argument("--base", required=True)
    a.add_argument("--proposal", required=True)
    x = ap.parse_args(argv)
    try:
        if x.cmd == "show":
            out = show(x.base, x.support)
        elif x.cmd == "edit":
            out = {"ok": True, "slide": edit(x.base, x.n, json.loads(x.set))}
        elif x.cmd == "result":
            actual = {int(k): int(v) for k, v in json.loads(x.actual).items()}
            scored = json.loads(Path(x.scored).read_text(encoding="utf-8")) if x.scored else []
            out = result(x.support, x.base, actual, scored if isinstance(scored, list) else [], x.overall)
        else:
            out = apply(x.base, json.loads(Path(x.proposal).read_text(encoding="utf-8")))
    except (OSError, ValueError) as err:
        out = {"ok": False, "error": str(err)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
