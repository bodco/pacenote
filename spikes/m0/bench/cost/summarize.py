#!/usr/bin/env python3
"""PB-157: the doc's tables from the results of memory_cost.py and three_ways.py (no measurement, arithmetic only).

    python3 bench/cost/summarize.py        # prints the tables, writes results/summary.json

Plan shares rest on two ASSUMED anchors already in the repo (nothing here is a measured plan reading):
  per_request  the engine's `pct_per_request_assumed` (rules/evidence extract rules): 0.5% of a 5-hour window per
               request, the figure a pass counts on a plan account that reports no usage (one part = one request)
  per_token    spec PB-52 section 9: one Codex preparation took 4% of a 5-hour window and is assumed to be 250K
               tokens, so 1% = 62,500 tokens (input plus output)
No anchor exists for a weekly limit or for Claude Max in tokens; the weekly share is left as a formula.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
sys.path.insert(0, str(HERE.parents[1]))

from livetips_m0.evidence import extract as X  # noqa: E402

PCT_PER_REQUEST = float(X.load_rules().get("pct_per_request_assumed", 0.5))
TOKENS_PER_PCT = 250000 / 4.0


def load(name: str) -> dict:
    return json.loads((RES / name).read_text(encoding="utf-8"))


def shares(e: dict) -> dict:
    """One estimate row (a route of memory_cost.estimates) as plan shares under both anchors and USD."""
    tok = (e["tokens_in"] or 0) + (e["tokens_out_typical"] or 0)
    return {"parts": e["segments"], "tokens_in": e["tokens_in"], "tokens_out": e["tokens_out_typical"],
            "pct_5h_per_request": round(e["segments"] * PCT_PER_REQUEST, 1),
            "pct_5h_per_token": round(tok / TOKENS_PER_PCT, 1),
            "usd_typical": e.get("usd_typical"), "usd_cap": e.get("usd_cap")}


def main() -> int:
    sd = load("size-daily-2026-11-30.json")
    cs = load("call-size-2026-12-01.json")
    local = load("three-ways-local-novec-2026-11-30.json")["local_passes"][0]
    tps = (local["in_tokens"] + local["out_tokens"]) / local["seconds"]          # this Mac's model, measured
    out = {"anchors": {"pct_per_request": PCT_PER_REQUEST, "tokens_per_pct": TOKENS_PER_PCT},
           "local_tokens_per_second": round(tps), "rows": {}}

    def row(name, ests):
        r = {"api": shares(ests["api"]), "openai": shares(ests["openai"]), "codex": shares(ests["codex"]),
             "code": shares(ests["code"]),
             "local_hours": round(((ests["local"]["tokens_in"] or 0) + (ests["local"]["tokens_out_typical"] or 0))
                                  / tps / 3600, 2)}
        out["rows"][name] = r

    row("repo first read", sd["size"]["repo"]["estimate"])
    row("bench first read", sd["size"]["bench"]["estimate"])
    days = sd["daily"]["days"]
    by_parts = sorted(days, key=lambda d: d["estimate"]["api"]["segments"])
    row("repo median day ({})".format(by_parts[len(days) // 2]["day"]), by_parts[len(days) // 2]["estimate"])
    row("repo busiest day ({})".format(by_parts[-1]["day"]), by_parts[-1]["estimate"])
    # the bench fixture's typical day: its call days (files do not change by day in the fixture), the mean parts of a
    # call day at this route's mean input per part on the fixture (text plus the fixed instructions and the catalog)
    bench = load("bench-2026-12-01.json")
    cd = bench["calls_by_day"]["call_day_mean"]
    day = {}
    for route in ("api", "openai", "code", "codex", "local"):
        e = bench["estimate"][route]
        f = cd["parts"] / e["segments"]
        day[route] = {"segments": cd["parts"], "tokens_in": round(e["tokens_in"] * f),
                      "tokens_out_typical": round(e["tokens_out_typical"] * f),
                      "usd_typical": None if e.get("usd_typical") is None else round(e["usd_typical"] * f, 4),
                      "usd_cap": None if e.get("usd_cap") is None else round(e["usd_cap"] * f, 4)}
    row("bench call day ({} calls)".format(cd["calls"]), day)
    row("one call, 45,000 chars", cs["45000"])
    row("one call, 60,000 chars", cs["60000"])
    out["days"] = [{"day": d["day"], "changed_files": d["changed_files"], "documents": d["estimate"]["api"]["documents"],
                    "parts": d["estimate"]["api"]["segments"], "tokens_in": d["estimate"]["api"]["tokens_in"],
                    "usd_typical": d["estimate"]["api"]["usd_typical"], "usd_cap": d["estimate"]["api"]["usd_cap"]}
                   for d in days]
    out["median_day_parts"] = statistics.median(d["parts"] for d in out["days"])
    m = sd["size"]["repo"]
    e = m["estimate"]["api"]
    text = sum(b["text_tokens"] for b in m["breakdown"].values())
    cat = e["segments"] * e["catalog_tokens"]
    out["repo_tokens_in_split"] = {"text": text, "catalog": cat, "prefix": e["tokens_in"] - cat - text}
    # the owner's direction: about 2 to 3 percent of a 5-hour limit a day
    out["budget_3pct"] = {"parts_per_request_anchor": 3 / PCT_PER_REQUEST,
                          "tokens_per_token_anchor": 3 * TOKENS_PER_PCT}
    (RES / "summary.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("| What | Parts | Tokens in / out (Claude estimate) | % of 5h, 0.5%/request | % of 5h, 62.5K tokens/% | USD Haiku 5.5 | USD GPT-6 Luna | Hours on this Mac |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for k, r in out["rows"].items():
        a, o, c = r["api"], r["openai"], r["codex"]
        print("| {} | {:,} | {:,} / {:,} | {} | {} | ${} to ${} | ${} to ${} | {} |".format(
            k, a["parts"], a["tokens_in"], a["tokens_out"], a["pct_5h_per_request"], c["pct_5h_per_token"],
            a["usd_typical"], a["usd_cap"], o["usd_typical"], o["usd_cap"], r["local_hours"]))
    print(json.dumps({k: out[k] for k in ("anchors", "local_tokens_per_second", "median_day_parts",
                                           "repo_tokens_in_split", "budget_3pct")}, indent=1))
    for d in out["days"]:
        print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
