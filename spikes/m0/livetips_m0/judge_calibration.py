"""PB-95 (CQ6): how far the judge can be trusted. A golden set of labelled hints, the product judge (rubric v2 of
livetips_m0.quality_judge, the same prompt, request and parser) run on it per judge model, and the agreement report.

Golden set, two sources kept apart (the report never mixes them):
    g0      bench/g0/judge_golden.yaml: invented hints on the G0 target calls, labelled by the team (labeller team)
    owner   the owner's own calls: tip_rating rows of the app's edits.jsonl (used, partly, not_useful) and a manual
            labels file (useful 1 to 5, timely); read from paths on this Mac, never copied into the repo

    python -m livetips_m0.judge_calibration golden [--edits <edits.jsonl>] [--labels <labels.jsonl>] --out golden.jsonl
    python -m livetips_m0.judge_calibration run --golden golden.jsonl --model claude-haiku-5-5 --out runs/haiku.json
    python -m livetips_m0.judge_calibration report --golden golden.jsonl --runs runs/*.json --out report.md
    python -m livetips_m0.judge_calibration check          # the rubric fingerprint against rules/quality.yaml
    python -m livetips_m0.judge_calibration binary --labels <labels.json> --key <key.json>   # owner +/- vs judge 1-5

`run` builds the provider with routing.provider_from_env(job="after"): set LT_AI_ROUTE (api, code, openai, codex)
and the route's own credentials the way the app does; the secret is read from the environment by its variable name.

The rule (rules/quality.yaml > calibration): every rubric change (the prompt, the call-type parts, the rubric block, the
window) changes the fingerprint; the version is bumped with it and the golden set is run again on every judge model
before the console compares numbers across versions. A run carries the fingerprint it was made with; the report
marks a run of another fingerprint as stale.
"""
import argparse
import datetime as _dt
import hashlib
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from . import call_layout
from . import judge as _judge
from .judge import INTERVIEW, PRESENTATION
from .quality_judge import JUDGED_KINDS, RULES, SYSTEM_V2, _route_mismatch, parse_v2, system_v2, tip_user
from .quality_judge import load_rules as _judge_rules
from .report import jl
from .transcript import hms_to_s, load_call

G0_GOLDEN = Path(__file__).resolve().parents[1] / "bench" / "g0" / "judge_golden.yaml"
VERDICTS = ("used", "partly", "not_useful")


def load_rules(root: Path = RULES) -> dict:
    """The judge's rules (quality_judge.load_rules) plus rules/quality.yaml > calibration."""
    r = _judge_rules(root)
    p = root / "quality.yaml"
    r["calibration"] = ((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("calibration") or {}) if p.exists() else {}
    return r


# --- the rubric fingerprint (the recalibration rule) -------------------------------------------------------------------

def rubric_fingerprint(rules: Optional[dict] = None) -> str:
    """sha256 (first 16 hex) of everything that decides a score: the v2 prompt, its call-type parts, the rubric block
    (without its version), the code that builds the request and reads the answer (judge.window, which cuts the
    transcript, tip_user, system_v2, parse_v2) and the judge's window and answer size settings."""
    rules = rules or load_rules()
    rubric = {k: v for k, v in (rules.get("rubric") or {}).items() if k != "version"}
    jr = rules.get("judge") or {}
    blob = json.dumps({"system": SYSTEM_V2, "presentation": PRESENTATION, "interview": INTERVIEW, "rubric": rubric,
                       "window": [jr.get("window_before_s"), jr.get("window_after_s")],
                       "max_output_tokens": jr.get("max_output_tokens"),
                       "code": [inspect.getsource(f) for f in (_judge.window, tip_user, system_v2, parse_v2)]},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def check(rules: Optional[dict] = None) -> Optional[str]:
    """None when rules/quality.yaml > calibration.fingerprints holds the current fingerprint for the current rubric
    version; otherwise what to do."""
    rules = rules or load_rules()
    version = (rules.get("rubric") or {}).get("version")
    known = ((rules.get("calibration") or {}).get("fingerprints") or {})
    fp = rubric_fingerprint(rules)
    if known.get(version) == fp:
        return None
    if fp in known.values():
        return "fingerprint {} belongs to another rubric version than {}".format(fp, version)
    return ("the rubric changed (fingerprint {}, recorded {} for {}): bump rubric.version, add the new version with this "
            "fingerprint to calibration.fingerprints and run the golden set on every judge model".format(
                fp, known.get(version), version))


# --- the golden set ------------------------------------------------------------------------------------------------------

def band(score) -> Optional[str]:
    """The owner's three-level rating as a band of the 1 to 5 scale (rules/quality.yaml > calibration.bands)."""
    if score is None:
        return None
    return "used" if score >= 4 else "partly" if score == 3 else "not_useful"


def g0_items(path: Path = G0_GOLDEN) -> List[dict]:
    d = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent / "fixtures"
    out = []
    for c in d["calls"]:
        md = base / c["call"]
        for h in c["hints"]:
            e = h["expect"]
            out.append({"id": "g0:" + h["id"], "source": "g0", "labeller": h.get("labeller", d.get("labeller", "team")),
                        "md": str(md), "me_label": c.get("me_label", d["me_label"]), "call_type": "auto",
                        "kind": h["kind"], "src": h["src"], "at": h["at"], "gist": h["gist"], "phrase": h.get("phrase", ""),
                        "items": [], "label": {"useful": e["useful"], "timely": e["timely"], "reason": e.get("reason"),
                                               "rated": band(e["useful"])}})
    return out


def _tip_for_key(recs: List[dict], key: str) -> Optional[dict]:
    """The tips.jsonl record of a rating key. tips.js cardKey is `<card id>|<card time>|<gist, first 60 characters>`;
    the gist decides, the time breaks a tie (it is the shown or the trigger time). Only the kinds the product judges
    (tip, fact, answer; not partial, not retracted): a rating on an agenda or coach card is not a golden hint."""
    parts = key.split("|", 2)
    if len(parts) < 3:
        return None
    t, gist60 = parts[1][:8], parts[2]
    retracted = {r.get("uid") for r in recs if r.get("kind") == "retract" and r.get("uid")}
    hits = [r for r in recs if r.get("gist") and str(r["gist"])[:60] == gist60 and r.get("kind") in JUDGED_KINDS
            and not r.get("partial") and not (r.get("uid") and r["uid"] in retracted)]
    if len(hits) > 1:
        hits = [r for r in hits if t and t in (str(r.get("at", ""))[:8], str(r.get("src", ""))[:8])] or hits[-1:]
    return hits[-1] if hits else None


def _uid(r: dict) -> str:
    return r.get("uid") or "{}|{}|{}".format(r.get("kind"), r.get("src"), r.get("gist"))


def owner_items(edits: Optional[Path] = None, labels: Optional[Path] = None, me_label: str = "Me") -> Tuple[List[dict], int]:
    """The owner's labels: tip_rating rows of edits.jsonl (the last row per call and key wins, as in the engine) and
    the manual labels file (one JSON object per line: md, uid, useful 1 to 5, timely, optional me_label and call_type).
    Returns (hints, missing): a rating or label whose call or tip cannot be found is skipped and counted."""
    rows: Dict[tuple, dict] = {}
    for r in (jl(edits) if edits and Path(edits).exists() else []):
        if r.get("kind") != "tip_rating" or r.get("verdict") not in VERDICTS or not r.get("file") or not r.get("key"):
            continue
        rows[(str(r["file"]) + ".md", r["key"])] = r
    out: Dict[tuple, dict] = {}
    missing = 0
    cache: Dict[str, List[dict]] = {}

    def recs_of(md: str) -> List[dict]:
        if md not in cache:
            p = call_layout.sidecar(md[:-3], ".tips.jsonl")
            cache[md] = jl(Path(p)) if Path(p).exists() else []
        return cache[md]

    def item(md: str, t: dict, ml: str, ctype: str) -> dict:
        return {"id": "owner:{}:{}".format(Path(md).name, _uid(t)), "source": "owner", "labeller": "owner", "md": md,
                "me_label": ml, "call_type": ctype, "kind": t.get("kind"), "src": str(t.get("src", ""))[:8],
                "at": str(t.get("at", ""))[:8], "gist": t.get("gist", ""), "phrase": t.get("phrase", ""),
                "items": t.get("items", []), "label": {}}

    for (md, key), r in rows.items():
        t = _tip_for_key(recs_of(md), key) if Path(md).exists() else None
        if t is None:
            missing += 1
            continue
        it = out.setdefault((md, _uid(t)), item(md, t, me_label, "auto"))
        it["label"]["rated"] = r["verdict"]
        if "late" in (r.get("reasons") or []):
            it["label"]["timely"] = False            # the owner said late; "used" alone does not say on time
    for r in (jl(labels) if labels and Path(labels).exists() else []):
        md = str(r.get("md", ""))
        t = next((x for x in recs_of(md) if _uid(x) == r.get("uid") and x.get("kind") in JUDGED_KINDS),
                 None) if Path(md).exists() else None
        if t is None:
            missing += 1
            continue
        it = out.setdefault((md, _uid(t)), item(md, t, r.get("me_label", me_label), r.get("call_type", "auto")))
        u = r.get("useful")
        if isinstance(u, int) and not isinstance(u, bool) and 1 <= u <= 5:
            it["label"]["useful"] = u
            it["label"].setdefault("rated", band(u))
        if isinstance(r.get("timely"), bool):
            it["label"]["timely"] = r["timely"]
    return list(out.values()), missing


# --- a judge run ---------------------------------------------------------------------------------------------------------

def run(items: List[dict], provider, model: str, rules: Optional[dict] = None, route: str = "") -> dict:
    """Every golden hint scored once by the product judge (one request per hint, the same system prompt, request and
    parser as quality_judge.run). Returns {meta, results}; a failed or unparsable answer is kept with `error`."""
    rules = rules or load_rules()
    rubric = rules["rubric"]
    out_t = int((rules.get("judge") or {}).get("max_output_tokens", 300))
    real = provider.describe(model)["model"] if hasattr(provider, "describe") else model
    lines_of: Dict[tuple, list] = {}
    results = []
    for it in items:
        k = (it["md"], it["me_label"])
        if k not in lines_of:
            lines_of[k] = load_call(Path(it["md"]), it["me_label"])
        u = tip_user(lines_of[k], {"src_s": hms_to_s(it["src"]), "at_s": hms_to_s(it["at"]), "gist": it["gist"],
                                   "phrase": it.get("phrase", ""), "items": it.get("items", [])})
        c = provider.complete(model=model, system=[{"text": system_v2(it.get("call_type", "auto")), "cache": True}],
                              user=u, max_tokens=out_t, cache_ttl="5m")
        v = None if c.error or _route_mismatch(c, route) else parse_v2(c.text, rubric)
        row = {"id": it["id"], "source": it["source"]}
        if _route_mismatch(c, route):
            row["error"] = "route_mismatch"                      # another AI answered: never counted for this model
        elif v is None:
            row["error"] = str(c.error or "unparsable")[:120]
        else:
            row.update({k2: v[k2] for k2 in ("useful", "timely", "correct", "concrete", "redundant", "reason_code")})
        results.append(row)
        real = getattr(c, "model", None) or real
    return {"meta": {"model": real, "requested_model": model, "route": route or getattr(provider, "name", ""),
                     "rubric": rubric.get("version"), "fingerprint": rubric_fingerprint(rules),
                     "items": len(items), "at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
            "results": results}


# --- agreement -----------------------------------------------------------------------------------------------------------

def _pct(k: int, n: int) -> Optional[float]:
    return round(100.0 * k / n, 1) if n else None


def agreement(items: List[dict], results: List[dict]) -> dict:
    """Judge against the label, over the hints both have. n is given beside every share."""
    lab = {it["id"]: it["label"] for it in items}
    num, bands, tim, errors = [], [], [], 0
    for r in results:
        L = lab.get(r["id"])
        if L is None:
            continue
        if "error" in r:
            errors += 1
            continue
        if L.get("useful") is not None:
            num.append((r["useful"], L["useful"]))
        if L.get("rated"):
            bands.append(band(r["useful"]) == L["rated"])
        if isinstance(L.get("timely"), bool):
            tim.append(r["timely"] == L["timely"])
    n = len(num)
    return {"scored": len([r for r in results if r["id"] in lab and "error" not in r]), "errors": errors,
            "n_useful": n, "exact_pct": _pct(sum(1 for j, h in num if j == h), n),
            "within1_pct": _pct(sum(1 for j, h in num if abs(j - h) <= 1), n),
            "bias": round(sum(j - h for j, h in num) / n, 2) if n else None,
            "n_band": len(bands), "band_pct": _pct(sum(bands), len(bands)),
            "n_timely": len(tim), "timely_pct": _pct(sum(tim), len(tim)),
            "timely_labels_true": sum(1 for r in results if isinstance((lab.get(r["id"]) or {}).get("timely"), bool)
                                      and "error" not in r and lab[r["id"]]["timely"])}


def correction(stats: dict, min_n: int) -> dict:
    """A correction offset (added to the model's useful score) only from enough owner labels; otherwise a note."""
    n = stats.get("n_useful") or 0
    if n < min_n or stats.get("bias") is None:
        return {"offset": None, "note": "no factor: {} owner scores, {} needed; compare this model's numbers only with "
                                         "themselves".format(n, min_n)}
    return {"offset": round(-stats["bias"], 2), "note": "add {:+.2f} to useful before comparing with other models".format(
        -stats["bias"])}


def report(items: List[dict], runs: List[dict], rules: Optional[dict] = None) -> dict:
    """Per run (model and rubric version) and per source: the agreement and, from owner labels only, the correction."""
    rules = rules or load_rules()
    cal = rules.get("calibration") or {}
    min_n = int(cal.get("min_owner_scores", 30))
    fp = rubric_fingerprint(rules)
    by_src: Dict[str, List[dict]] = {}
    for it in items:
        by_src.setdefault(it["source"], []).append(it)
    rows = []
    for rn in runs:
        m = rn["meta"]
        row = {"model": m["model"], "requested_model": m.get("requested_model", m["model"]), "route": m.get("route", ""), "rubric": m.get("rubric"),
               "fingerprint": m.get("fingerprint"), "stale": m.get("fingerprint") != fp, "sources": {}}
        for src, its in sorted(by_src.items()):
            row["sources"][src] = agreement(its, rn["results"])
        row["correction"] = correction(row["sources"].get("owner") or {}, min_n)
        rows.append(row)
    counts = {src: {"hints": len(its), "with_useful": sum(1 for i in its if i["label"].get("useful") is not None),
                    "with_rating": sum(1 for i in its if i["label"].get("rated")),
                    "with_timely": sum(1 for i in its if isinstance(i["label"].get("timely"), bool)),
                    "timely_true": sum(1 for i in its if i["label"].get("timely") is True)}
              for src, its in sorted(by_src.items())}
    return {"rubric": (rules.get("rubric") or {}).get("version"), "fingerprint": fp, "golden": counts, "runs": rows,
            "min_owner_scores": min_n}


def _cell(v, n) -> str:
    return "n/a (n=0)" if v is None else "{}% (n={})".format(v, n)


def markdown(rep: dict, models: List[str]) -> str:
    """The report table: one row per judge model and source; a model with no run says `not run`."""
    out = ["Rubric {} (fingerprint {}).".format(rep["rubric"], rep["fingerprint"]), "",
           "| Source | Hints | With a 1 to 5 score | With a rating | With timely (true) |", "|---|---|---|---|---|"]
    for src, c in rep["golden"].items():
        out.append("| {} | {} | {} | {} | {} ({}) |".format(src, c["hints"], c["with_useful"], c["with_rating"],
                                                           c["with_timely"], c["timely_true"]))
    out += ["", "| Judge model | Source | Scored | Exact | Within 1 | Band | Timely | Bias | Correction |",
            "|---|---|---|---|---|---|---|---|---|"]
    ran = set()
    for r in rep["runs"]:
        ran.update((r["model"], r["requested_model"]))
        for src, s in r["sources"].items():
            corr = r["correction"]["note"] if src == "owner" else "team labels: no factor"
            out.append("| {}{} | {} | {} ({} errors) | {} | {} | {} | {} | {} | {} |".format(
                r["model"], " (stale)" if r["stale"] else "", src, s["scored"], s["errors"],
                _cell(s["exact_pct"], s["n_useful"]), _cell(s["within1_pct"], s["n_useful"]),
                _cell(s["band_pct"], s["n_band"]), _cell(s["timely_pct"], s["n_timely"]),
                "n/a" if s["bias"] is None else "{:+.2f}".format(s["bias"]), corr))
    for m in models:
        if m not in ran:
            out.append("| {} | all | not run | | | | | | not calibrated: do not compare with other models |".format(m))
    return "\n".join(out) + "\n"


# --- the owner's binary labels (+ / -, late) against the 1 to 5 judge score ---------------------------------------------
#
# A labels file {"labels": [{"n", "owner": "+"|"-", "late": bool, "comment"}], ...} and a key file [{"n", "day", "src",
# "kind", "judge": 1-5 or null, "timely": bool or null}] that the owner keeps off the repository (they hold call data).
# A binary label is not a 1 to 5 score: it never counts toward min_owner_scores and never makes a correction offset.

def useful_threshold(rules: Optional[dict] = None) -> int:
    """The lowest judge score that means useful: the bottom of calibration.bands.used (4 in rules/quality.yaml)."""
    rules = rules or load_rules()
    return min(((rules.get("calibration") or {}).get("bands") or {}).get("used") or [4])


def binary_items(labels: dict, key: list, exclude=()) -> Tuple[List[dict], dict]:
    """Owner labels joined to the key by n. Returns (rows, skipped): a mark other than + or -, a label without a key
    row, a key row without a label and an excluded n are skipped and counted."""
    keys = {k.get("n"): k for k in key if isinstance(k, dict)}
    skipped = {"bad_mark": 0, "no_key": 0, "no_label": 0, "excluded": 0}
    rows, seen = [], set()
    for lb in labels.get("labels") or []:
        n = lb.get("n")
        if n in exclude:
            skipped["excluded"] += 1
            continue
        seen.add(n)
        if lb.get("owner") not in ("+", "-"):
            skipped["bad_mark"] += 1
            continue
        k = keys.get(n)
        if k is None:
            skipped["no_key"] += 1
            continue
        j =k.get("judge")
        rows.append({"n": n, "day": k.get("day"), "kind": k.get("kind"), "owner": lb["owner"], "late": lb.get("late") is True,
                     "judge": j if isinstance(j, int) and not isinstance(j, bool) and 1 <= j <= 5 else None,
                     "judge_timely": k.get("timely") if isinstance(k.get("timely"), bool) else None})
    skipped["no_label"] = sum(1 for n in keys if n not in seen and n not in exclude)
    return rows, skipped


def binary_agreement(rows: List[dict], threshold: int) -> dict:
    """Judge 1 to 5 against the owner's +/- and late, over the rows the judge scored. Every share has its n; a share
    that the labels cannot measure is None with a limit note."""
    judged = [r for r in rows if r["judge"] is not None]
    plus = [r for r in judged if r["owner"] == "+"]
    minus = [r for r in judged if r["owner"] == "-"]
    tim = [r for r in judged if r["judge_timely"] is not None]
    late = [r for r in tim if r["late"]]
    dist = {s: sum(1 for r in plus if r["judge"] == s) for s in range(1, 6)}
    limits = []
    if not minus:
        limits.append("no owner '-' label: how well the judge catches bad tips is not measured")
    if not late:
        limits.append("no owner 'late' mark: timely agreement only shows how often the judge says on time on tips "
                      "the owner found in place; how well it catches late tips is not measured")
    return {"labels": len(rows), "judged": len(judged), "unjudged": len(rows) - len(judged), "threshold": threshold,
            "n_plus": len(plus), "n_minus": len(minus), "n_late": len(late),
            "plus_useful_pct": _pct(sum(1 for r in plus if r["judge"] >= threshold), len(plus)),
            "plus_partly_pct": _pct(sum(1 for r in plus if r["judge"] >= 3), len(plus)),
            "plus_mean": round(sum(r["judge"] for r in plus) / len(plus), 2) if plus else None,
            "plus_dist": dist,
            "minus_low_pct": _pct(sum(1 for r in minus if r["judge"] < threshold), len(minus)),
            "n_timely": len(tim),
            "timely_pct": _pct(sum(1 for r in tim if r["judge_timely"] == (not r["late"])), len(tim)),
            "late_caught_pct": _pct(sum(1 for r in late if r["judge_timely"] is False), len(late)),
            "limits": limits}


def binary_report(rows: List[dict], threshold: int) -> dict:
    """binary_agreement over all rows and per call day."""
    days = sorted({r["day"] for r in rows if r["judge"] is not None and r["day"]})
    return {"all": binary_agreement(rows, threshold),
            "days": {d: binary_agreement([r for r in rows if r["day"] == d], threshold) for d in days}}


def binary_markdown(rep: dict) -> str:
    a = rep["all"]
    t = a["threshold"]
    out = ["Owner binary labels: {} rows, {} scored by the judge, {} not scored.".format(a["labels"], a["judged"],
                                                                                         a["unjudged"]), "",
           "| Set | Judged | Owner + | Owner - | Owner late | + scored >= {} | + scored >= 3 | Mean on + | "
           "Scores 1/2/3/4/5 on + | Timely agrees | - scored < {} |".format(t, t),
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, s in [("all", a)] + list(rep["days"].items()):
        out.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            name, s["judged"], s["n_plus"], s["n_minus"], s["n_late"], _cell(s["plus_useful_pct"], s["n_plus"]),
            _cell(s["plus_partly_pct"], s["n_plus"]), "n/a" if s["plus_mean"] is None else s["plus_mean"],
            "/".join(str(s["plus_dist"][k]) for k in range(1, 6)), _cell(s["timely_pct"], s["n_timely"]),
            _cell(s["minus_low_pct"], s["n_minus"])))
    out += [""] + ["Limit: " + x + "." for x in a["limits"]]
    return "\n".join(out) + "\n"


# --- CLI -----------------------------------------------------------------------------------------------------------------

def _write_jsonl(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main(argv=None, provider=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote judge calibration (PB-95, CQ6)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("golden", help="build the golden set (G0 plus the owner's labels)")
    g.add_argument("--edits", type=Path, help="the app's edits.jsonl (tip_rating rows)")
    g.add_argument("--labels", type=Path, help="manual labels, one JSON object per line")
    g.add_argument("--me-label", default="Me")
    g.add_argument("--no-g0", action="store_true")
    g.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("run", help="score the golden set with one judge model")
    r.add_argument("--golden", type=Path, required=True)
    r.add_argument("--model", required=True, help="the model id sent to the route (e.g. claude-haiku-5-5)")
    r.add_argument("--source", default="", help="only this source (g0 or owner)")
    r.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("report", help="the agreement report")
    p.add_argument("--golden", type=Path, required=True)
    p.add_argument("--runs", type=Path, nargs="*", default=[])
    p.add_argument("--out", type=Path)
    p.add_argument("--json", type=Path)
    sub.add_parser("check", help="the rubric fingerprint against rules/quality.yaml > calibration")
    b = sub.add_parser("binary", help="the owner's +/- and late labels against the judge scores of a key file")
    b.add_argument("--labels", type=Path, required=True, help="owner labels JSON ({labels: [{n, owner, late}]})")
    b.add_argument("--key", type=Path, required=True, help="key JSON ([{n, day, judge, timely}])")
    b.add_argument("--exclude", type=int, nargs="*", default=[], help="label numbers left out (a sensitivity run)")
    b.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    rules = load_rules()
    if a.cmd == "binary":
        rows, skipped = binary_items(json.loads(a.labels.read_text(encoding="utf-8")),
                                     json.loads(a.key.read_text(encoding="utf-8")), set(a.exclude))
        md = binary_markdown(binary_report(rows, useful_threshold(rules)))
        md += "Skipped: {}.\n".format(", ".join("{} {}".format(v, k) for k, v in skipped.items()))
        if a.out:
            a.out.write_text(md, encoding="utf-8")
        print(md)
        return 0
    if a.cmd == "check":
        msg = check(rules)
        print(msg or "ok: rubric {} fingerprint {}".format(rules["rubric"]["version"], rubric_fingerprint(rules)))
        return 1 if msg else 0
    if a.cmd == "golden":
        owner, missing = owner_items(a.edits, a.labels, a.me_label)
        items = ([] if a.no_g0 else g0_items()) + owner
        _write_jsonl(a.out, items)
        print(json.dumps({"hints": len(items), "owner_missing": missing,
                          "by_source": {s: sum(1 for i in items if i["source"] == s) for s in ("g0", "owner")}}))
        return 0
    items = jl(a.golden)
    if a.cmd == "run":
        if a.source:
            items = [i for i in items if i["source"] == a.source]
        route = os.environ.get("LT_AI_ROUTE", "")
        if provider is None:
            if route not in ("api", "code", "openai", "gemini", "codex"):
                print("set LT_AI_ROUTE to api, code, openai, gemini or codex (never local)", file=sys.stderr)
                return 2
            # one route, no fallback: a calibration row must be the model it names (as AIRoute.judgeEnv pins the judge)
            os.environ.update(LT_AI_AUTO="0", LT_LOCAL_FALLBACK="0", LT_GEMINI_FALLBACK="0", LT_AI_CHAIN=route)
            from .routing import provider_from_env
            provider = provider_from_env(job="after", background=False)
        res = run(items, provider, a.model, rules, route=route)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"model": res["meta"]["model"], "items": len(items),
                          "errors": sum(1 for x in res["results"] if "error" in x)}))
        return 0
    runs = [json.loads(Path(x).read_text(encoding="utf-8")) for x in a.runs]
    rep = report(items, runs, rules)
    md = markdown(rep, list((rules.get("calibration") or {}).get("models") or []))
    if a.out:
        a.out.write_text(md, encoding="utf-8")
    if a.json:
        a.json.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
