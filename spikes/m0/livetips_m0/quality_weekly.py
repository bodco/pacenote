"""PB-257: the weekly quality line for the owner's digest and the app, from the calls' own <stem>.quality.json.

Per call type over the last 7 days (rules/quality.yaml > weekly): calls, judged calls, the useful average of the
judge (weighted by judged tips, the current rubric version only: two versions are never averaged), the repeat share
(engine tips that repeated a topic, local.repeats over local.topics + repeats) and the used share (engine tips the PM
rated used or said, local.used_any over local.tip_cards, only calls whose said check ran). A rehearsal is its own type.
The summary goes to state/quality-weekly.json next to the cap slots, with a one-line text; numbers and codes only.

    python -m livetips_m0.quality_weekly --state-dir <app>/state <project>/live ...
"""
import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import List, Optional

from . import call_layout
from .quality_judge import _atomic, _now, is_rehearsal, load_rules, read_quality

JUDGED = ("done", "partial")


def _files(lives: List[Path], first: str, last: str) -> List[Path]:
    """The calls' quality files dated first..last (inclusive), not the macOS ._ copies."""
    out, seen = [], set()
    for live in lives:
        live = Path(live)
        dirs = [live]
        for p in (sorted(live.iterdir()) if live.is_dir() else []):
            if p.is_dir() and "." not in p.name and re.match(r"^\d{4}-\d{2}-\d{2}-", p.name) \
                    and first <= p.name[:10] <= last:
                dirs += [p, p / call_layout.WORK_DIR]
        for d in dirs:
            for q in (sorted(d.glob("*.quality.json")) if d.is_dir() else []):
                meta = call_layout.parse(q.name)
                if q.name.startswith("._") or not meta or not first <= meta["date"] <= last or q.name in seen:
                    continue
                seen.add(q.name)
                out.append(q)
    return out


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else "{}%".format(int(round(100 * x)))


def weekly(lives: List[Path], state_dir: Path, now: Optional[_dt.datetime] = None, rules: Optional[dict] = None) -> dict:
    rules = rules or load_rules()
    cfg = rules.get("weekly") or {}
    days = int(cfg.get("days", 7))
    rubric = (rules.get("rubric") or {}).get("version", "v2")
    now = (now or _now()).astimezone()
    first = (now.date() - _dt.timedelta(days=days - 1)).isoformat()
    acc = {}
    for q in _files(lives, first, now.date().isoformat()):
        d = read_quality(q)
        call = d.get("call") if isinstance(d.get("call"), dict) else {}
        ctype = "rehearsal" if is_rehearsal(q) else (call.get("type") or "general")
        a = acc.setdefault(ctype, {"calls": 0, "judged": 0, "u_sum": 0.0, "u_n": 0, "rep": 0, "rep_of": 0,
                                   "used": 0, "used_of": 0, "used_checked": 0})
        a["calls"] += 1
        j = d.get("judge") if isinstance(d.get("judge"), dict) else {}
        avg, n = _num((j.get("summary") or {}).get("useful_avg")), _num(j.get("tips_judged"))
        if j.get("state") in JUDGED and j.get("rubric") == rubric and avg is not None and n:
            a["judged"] += 1
            a["u_sum"] += avg * n
            a["u_n"] += int(n)
        loc = d.get("local") if isinstance(d.get("local"), dict) else {}
        rep, top = _num(loc.get("repeats")), _num(loc.get("topics"))
        if rep is not None and top is not None:
            a["rep"] += int(rep)
            a["rep_of"] += int(rep + top)
        used, cards = _num(loc.get("used_any")), _num(loc.get("tip_cards"))
        if loc.get("said_status") == "ok" and used is not None and cards is not None:
            a["used"] += int(used)
            a["used_of"] += int(cards)
            a["used_checked"] += 1
    by_type = {}
    for t, a in acc.items():
        by_type[t] = {"calls": a["calls"], "judged": a["judged"],
                      "useful_avg": round(a["u_sum"] / a["u_n"], 2) if a["u_n"] else None,
                      "repeat_share": round(a["rep"] / a["rep_of"], 3) if a["rep_of"] else None,
                      "used_share": round(a["used"] / a["used_of"], 3) if a["used_of"] else None,
                      "used_checked": a["used_checked"]}
    parts = []
    for t in sorted(by_type, key=lambda k: (-by_type[k]["calls"], k)):
        b = by_type[t]
        parts.append("{} {} call{}, useful {} ({} judged), repeats {}, used {} ({} checked)".format(
            t, b["calls"], "" if b["calls"] == 1 else "s", "n/a" if b["useful_avg"] is None else b["useful_avg"],
            b["judged"], _pct(b["repeat_share"]), _pct(b["used_share"]), b["used_checked"]))
    line = "Week to {}: {}".format(now.date().isoformat(), "; ".join(parts) if parts else "no calls")
    out = {"schema": 1, "week_to": now.date().isoformat(), "days": days, "rubric": rubric, "by_type": by_type,
           "line": line, "written": now.isoformat(timespec="seconds")}
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    _atomic(state_dir / Path(cfg.get("file", "state/quality-weekly.json")).name, json.dumps(out, indent=1))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote weekly quality line (PB-257)")
    ap.add_argument("--state-dir", type=Path, required=True)
    ap.add_argument("lives", nargs="+", type=Path, help="the projects' live folders")
    a = ap.parse_args(argv)
    print(weekly(a.lives, a.state_dir)["line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
