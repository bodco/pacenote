#!/usr/bin/env python3
"""PB-157: the doc's tables from the results of memory_cost.py and three_ways.py (no measurement, arithmetic only).

    python3 bench/cost/summarize.py        # prints the tables, writes results/summary.json

Plan shares rest on two ASSUMED anchors already in the repo (nothing here is a measured plan reading):
  per_request  the engine's `pct_per_request_assumed` (rules/evidence.yaml): 0.5% of a 5-hour window per
               request, the figure a pass counts on a plan account that reports no usage (one part = one request)
  per_token    spec PB-52 section 9: one Codex preparation took 4% of a 5-hour window and is assumed to be 250K
               tokens, so 1% = 62,500 tokens (input plus output)
measured_cloud: the cloud runs' 5-hour and weekly readings (usage probe before and after), upper bounds per run.
pct_5h_measured / pct_week_measured: parts times the ChatGPT Plus run's per-request 5-hour share (rounded to 0.23%,
               as the doc states it); weekly = 5-hour / 7 (that run's weekly move was about one seventh of its 5-hour move).
pct_week_claude_max_at_most: parts times the Claude Max run's weekly ceiling per request. Its week moved under one whole
               point in 61 requests, so a request takes at most 1/61 point of the week (unrounded, about 1.64 per 100);
               an upper bound, not a measurement.
usd_haiku_at_measured_out: the USD upper figure at the Claude Max run's measured output per part instead of the cap.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
REPO = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1]))


def _load_pct_per_request() -> float:
    try:
        from livetips_m0.evidence import extract as X
        return float(X.load_rules().get("pct_per_request_assumed", 0.5))
    except ImportError:
        text = (REPO / "rules" / "evidence.yaml").read_text(encoding="utf-8")
        m = re.search(r"(?m)^pct_per_request_assumed:\s*([0-9.]+)", text)
        return float(m.group(1)) if m else 0.5


PCT_PER_REQUEST = _load_pct_per_request()
TOKENS_PER_PCT = 250000 / 4.0
CATALOG_TOKENS = 2000
TYPICAL_OUT = 500
CAP_OUT = 2000
# Fixed extraction prompt prefix tokens per route (rules/evidence.yaml + rules/evidence_schema.json + rules/ai.yaml)
PREFIX_TOKENS = {"api": 1801, "code": 1801, "openai": 1384, "codex": 1384, "local": 1420}
# Cheapest API pricing in cost.py (haiku-5-5 and gpt-6-luna): $0.10/1M input, $0.125/1M 5m cache write, $0.50/1M output
USD_IN = 0.10
USD_PRE = 0.125
USD_OUT = 0.50


OWNER_FILE = "owner-size-2026-12-01.json"     # the owner's run; its date ends the last-days window
MEASURED_PCT_PER_REQUEST = 0.0                 # set in main() from the ChatGPT Plus run
CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST = None     # set in main() from the Claude Max run (unrounded ceiling)
LOCAL_RUN ="three-ways-local-novec-2026-12-02.json"       # this Mac's speed (the rerun on the same store state)
# the measured cloud runs of the invented bench text, with the usage probe's readings before and after (PB-157 round 2)
CLOUD_RUNS = ("three-ways-cloud-codex-novec-2026-12-02.json", "three-ways-cloud-code-novec-2026-12-02.json")


def load(name: str) -> dict:
    return json.loads((RES / name).read_text(encoding="utf-8"))


def ceil2(x: float) -> float:
    """An upper bound to 2 decimals, rounded up so it is never understated (1e-9 absorbs float noise)."""
    return math.ceil(x * 100 - 1e-9) / 100


def window(reading: dict, name: str):
    for w in (reading or {}).get("windows") or []:
        if w.get("name") == name:
            return w.get("used_percent")
    return None


def measured_cloud() -> dict:
    """Per cloud run: requests, tokens and the 5-hour and weekly percent read before and after (None when the probe's
    reading holds no such window). The percent moves in whole steps and other work on the same account in that time is
    counted too, so a delta is an upper bound for the run, and a delta of 0 means under 1 point."""
    out = {}
    for name in CLOUD_RUNS:
        if not (RES / name).is_file():
            continue
        d = load(name)
        p = (d.get("local_passes") or [{}])[0]
        u = d.get("usage_probe") or {}
        row = {"route": d.get("route"), "requests": p.get("requests"), "in_tokens": p.get("in_tokens"),
               "out_tokens": p.get("out_tokens"), "catalog_tokens": p.get("catalog_tokens"),
               "minutes": round((p.get("seconds") or 0) / 60, 1), "status": p.get("status"),
               "hop_C": d["hop_facts"]["C"], "v1_C": (d.get("v1") or {}).get("C")}
        for w in ("five_hour", "seven_day"):
            b, a = window(u.get("before"), w), window(u.get("after"), w)
            row[w] = {"before": b, "after": a, "delta": None if a is None or b is None else round(a - b, 1)}
            if row[w]["delta"] is not None and p.get("requests"):
                row[w]["per_100_requests_at_most"] = ceil2(max(row[w]["delta"], 1.0) * 100 / p["requests"])
        out[d.get("route")] = row
    return out


def week_ceiling_per_request(run: dict):
    """Upper bound of the weekly percent one request takes, from a run's seven_day reading: a delta under one whole
    point counts as one point (the reading moves in whole steps). Not rounded, so the ceiling is never understated.
    None when the run has no weekly reading or no requests: unknown, never shown as 0."""
    w = run.get("seven_day") or {}
    if w.get("delta") is None or not run.get("requests"):
        return None
    return max(w["delta"], 1.0) / run["requests"]


def unknown(v):
    """A table cell: a missing reading prints as "unknown", not 0."""
    return "unknown" if v is None else v


def keep_up(ceiling_pct: float, pct_per_request: float, parts_per_call: float, parts_per_day=()) -> dict:
    """What a daily ceiling keeps up with: one request reads one part, so the ceiling buys ceiling / pct requests a
    day. Calls a day it can read, days one call day takes, and how fast the queue grows for each daily load."""
    requests = ceiling_pct / pct_per_request
    return {"requests_per_day": round(requests, 1), "calls_per_day": round(requests / parts_per_call, 2),
            "days_per_call_day": round(parts_per_call / requests, 1),
            "queue_growth_parts_per_day": {str(p): round(max(0.0, p - requests), 1) for p in parts_per_day}}


def usd_unseen_cache(tokens_in: float, segments: float, route: str, out_tokens: float) -> float:
    pre = segments * PREFIX_TOKENS[route]
    fresh = tokens_in - pre
    return (fresh * USD_IN + pre * USD_PRE + out_tokens * USD_OUT) / 1e6


def shares(e: dict) -> dict:
    """One estimate row (a route of memory_cost.estimates) as plan shares under both anchors and USD."""
    tok = (e["tokens_in"] or 0) + (e["tokens_out_typical"] or 0)
    return {"parts": round(e["segments"], 1) if isinstance(e["segments"], float) else e["segments"],
            "tokens_in": e["tokens_in"], "tokens_out": e["tokens_out_typical"],
            "pct_5h_per_request": round(e["segments"] * PCT_PER_REQUEST, 1),
            "pct_5h_per_token": round(tok / TOKENS_PER_PCT, 1),
            "pct_5h_measured": round(e["segments"] * MEASURED_PCT_PER_REQUEST, 1),
            "pct_week_measured": round(e["segments"] * MEASURED_PCT_PER_REQUEST / 7, 2),
            "pct_week_claude_max_at_most": None if CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST is None
            else ceil2(e["segments"] * CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST),
            "usd_typical": e.get("usd_typical"), "usd_cap": e.get("usd_cap")}


def owner_call_estimates(parts: float, text_tokens_api: float, r_openai: float, r_local: float) -> dict:
    """Expand calls_by_day (parts + api text_tokens) to full per-route estimates with catalog and fixed prefix."""
    out_typ = round(parts * TYPICAL_OUT)
    out_cap = round(parts * CAP_OUT)
    est = {}
    for route, ratio, priced in (("api", 1.0, True), ("openai", r_openai, True),
                                 ("code", 1.0, False), ("codex", r_openai, False), ("local", r_local, False)):
        t_in = round(text_tokens_api * ratio + parts * (CATALOG_TOKENS + PREFIX_TOKENS[route]))
        est[route] = {
            "segments": parts,
            "tokens_in": t_in,
            "tokens_out_typical": out_typ,
            "tokens_out_cap": out_cap,
            "usd_typical": round(usd_unseen_cache(t_in, parts, route, out_typ), 4) if priced else None,
            "usd_cap": round(usd_unseen_cache(t_in, parts, route, out_cap), 4) if priced else None,
        }
    return est


def main() -> int:
    global MEASURED_PCT_PER_REQUEST, CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST
    own = load(OWNER_FILE)
    sd = load("size-daily-2026-11-30.json")
    local = load(LOCAL_RUN)["local_passes"][0]
    tps = (local["in_tokens"] + local["out_tokens"]) / local["seconds"]          # this Mac's model, measured
    cloud = measured_cloud()
    cx, cc = cloud["codex"], cloud["code"]
    MEASURED_PCT_PER_REQUEST = round(cx["five_hour"]["delta"] / cx["requests"], 2)   # 14 points / 61 requests -> 0.23
    CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST = week_ceiling_per_request(cc)           # under 1 point / 61 requests
    out_per_part = cc["out_tokens"] / cc["requests"]                                # Claude Max run (`code`, no cap)
    out = {"anchors": {"pct_per_request": PCT_PER_REQUEST, "tokens_per_pct": TOKENS_PER_PCT,
                       "measured_pct_per_request_chatgpt_plus": MEASURED_PCT_PER_REQUEST,
                       "claude_max_week_pct_per_request_at_most": None if CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST is None
                       else round(CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST, 5),
                       "measured_out_per_part_claude_max": round(out_per_part)},
           "local_tokens_per_second": round(tps), "rows": {}}

    def row(name, ests):
        r = {"api": shares(ests["api"]), "openai": shares(ests["openai"]), "codex": shares(ests["codex"]),
             "code": shares(ests["code"]),
             "local_hours": round(((ests["local"]["tokens_in"] or 0) + (ests["local"]["tokens_out_typical"] or 0))
                                  / tps / 3600, 2)}
        out["rows"][name] = r

    # Owner's real Pacenote project folder (2026-12-01)
    fr = own["first_read"]
    segs = fr["segments"]
    own_first = {
        "api": {"segments": segs, "tokens_in": fr["api_haiku-5-5"]["tokens_in"],
                "tokens_out_typical": fr["api_haiku-5-5"]["tokens_out_typical"],
                "usd_typical": fr["api_haiku-5-5"]["usd_typical"], "usd_cap": fr["api_haiku-5-5"]["usd_cap"]},
        "openai": {"segments": segs, "tokens_in": fr["openai_gpt-6-luna"]["tokens_in"],
                   "tokens_out_typical": fr["api_haiku-5-5"]["tokens_out_typical"],
                   "usd_typical": fr["openai_gpt-6-luna"]["usd_typical"], "usd_cap": fr["openai_gpt-6-luna"]["usd_cap"]},
        "code": {"segments": segs, "tokens_in": fr["api_haiku-5-5"]["tokens_in"],
                 "tokens_out_typical": fr["api_haiku-5-5"]["tokens_out_typical"]},
        "codex": {"segments": segs, "tokens_in": fr["openai_gpt-6-luna"]["tokens_in"],
                  "tokens_out_typical": fr["api_haiku-5-5"]["tokens_out_typical"]},
        "local": {"segments": segs, "tokens_in": fr["local_gemma4:26b"]["tokens_in"],
                  "tokens_out_typical": fr["api_haiku-5-5"]["tokens_out_typical"]},
    }
    row("owner project first read", own_first)

    own_text_api = sum(v[2] for k, v in own["breakdown_text_tokens"].items() if k != "_columns")
    own_text_oai = fr["openai_gpt-6-luna"]["tokens_in"] - segs * (CATALOG_TOKENS + PREFIX_TOKENS["openai"])
    own_text_loc = fr["local_gemma4:26b"]["tokens_in"] - segs * (CATALOG_TOKENS + PREFIX_TOKENS["local"])
    r_oai = own_text_oai / own_text_api
    r_loc = own_text_loc / own_text_api

    by_day = own["calls_by_day"]["by_day"]
    call_days = len(by_day)
    call_parts_mean = sum(d["parts"] for d in by_day.values()) / call_days
    call_text_mean = sum(d["text_tokens"] for d in by_day.values()) / call_days
    row("owner project call day (1 call)", owner_call_estimates(call_parts_mean, call_text_mean, r_oai, r_loc))

    # the owner's window, as memory_cost.py counts it: the last `last_days` days before the day of the run (file date)
    n_days = own["calls_by_day"]["last_days"]
    run_day = dt.date.fromisoformat(re.search(r"\d{4}-\d{2}-\d{2}", OWNER_FILE).group(0))
    lo, hi = (run_day - dt.timedelta(days=n_days)).isoformat(), run_day.isoformat()
    last7_days = [v for k, v in by_day.items() if lo <= k < hi]
    last7_parts = sum(d["parts"] for d in last7_days) / n_days
    last7_text = sum(d["text_tokens"] for d in last7_days) / n_days
    row("owner project last 7 days mean (calls)", owner_call_estimates(last7_parts, last7_text, r_oai, r_loc))

    # Code repository (reference for daily changed files) and bench fixture
    row("repo first read", sd["size"]["repo"]["estimate"])
    days = sd["daily"]["days"]
    by_parts = sorted(days, key=lambda d: d["estimate"]["api"]["segments"])
    row("repo median day ({})".format(by_parts[len(days) // 2]["day"]), by_parts[len(days) // 2]["estimate"])
    row("repo busiest day ({})".format(by_parts[-1]["day"]), by_parts[-1]["estimate"])

    row("bench first read", sd["size"]["bench"]["estimate"])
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

    out["days"] = [{"day": d["day"], "changed_files": d["changed_files"], "documents": d["estimate"]["api"]["documents"],
                    "parts": d["estimate"]["api"]["segments"], "tokens_in": d["estimate"]["api"]["tokens_in"],
                    "usd_typical": d["estimate"]["api"]["usd_typical"], "usd_cap": d["estimate"]["api"]["usd_cap"]}
                   for d in days]
    out["median_day_parts"] = statistics.median(d["parts"] for d in out["days"])

    own_cat = segs * CATALOG_TOKENS
    out["owner_tokens_in_split"] = {"text": own_text_api, "catalog": own_cat,
                                    "prefix": fr["api_haiku-5-5"]["tokens_in"] - own_cat - own_text_api}
    res = own["breakdown_text_tokens"]["research/"]
    out["owner_research_share"] = {"documents": res[0], "documents_total": fr["documents"],
                                   "parts": res[1], "parts_total": segs,
                                   "text_tokens": res[2], "text_tokens_total": own_text_api}

    m = sd["size"]["repo"]
    e = m["estimate"]["api"]
    text = sum(b["text_tokens"] for b in m["breakdown"].values())
    cat = e["segments"] * e["catalog_tokens"]
    out["repo_tokens_in_split"] = {"text": text, "catalog": cat, "prefix": e["tokens_in"] - cat - text}
    # the owner's direction: about 2 to 3 percent of a 5-hour limit a day
    out["budget_3pct"] = {"parts_per_request_anchor": 3 / PCT_PER_REQUEST,
                          "tokens_per_token_anchor": 3 * TOKENS_PER_PCT}
    # does 3% a day keep up with calls? the owner's 7-day mean, and a client project of 2 to 3 calls (20 to 30 parts)
    loads = (round(last7_parts, 1), 20, 30)
    out["budget_3pct"]["keep_up"] = {
        "parts_per_call": round(call_parts_mean, 1),
        "app_count": keep_up(3, PCT_PER_REQUEST, call_parts_mean, loads),
        "measured_chatgpt_plus": keep_up(3, MEASURED_PCT_PER_REQUEST, call_parts_mean, loads)}
    out["measured_cloud"] = cloud
    # Output above the cap: `code` sets no output limit and the Claude Max run wrote more than 2,000 tokens a part. On an
    # API key the cap holds per request, but a cut answer is split and read again, so this is what a Haiku 5.5 read
    # costs if its answers run as long (same input; the extra requests of split re-reads are not counted).
    fr_api = fr["api_haiku-5-5"]
    extra = {"owner project first read": usd_unseen_cache(fr_api["tokens_in"], segs, "api", segs * out_per_part)}
    for d in days:
        e = d["estimate"]["api"]
        extra["repo day " + d["day"]] = usd_unseen_cache(e["tokens_in"], e["segments"], "api",
                                                         e["segments"] * out_per_part)
    out["usd_haiku_at_measured_out"] = {k: round(v, 2) for k, v in extra.items()}
    (RES / "summary.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("| What | Parts | Tokens in / out (Claude estimate) | % of 5h, 0.5%/request | % of 5h, 62.5K tokens/% "
          "| % of 5h, ChatGPT Plus measured | % of week, ChatGPT Plus measured | % of week, Claude Max at most "
          "| USD Haiku 5.5 | USD GPT-6 Luna | Hours on this Mac |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for k, r in out["rows"].items():
        a, o, c = r["api"], r["openai"], r["codex"]
        print("| {} | {:,} | {:,} / {:,} | {} | {} | {} | {} | {} | ${} to ${} | ${} to ${} | {} |".format(
            k, a["parts"], a["tokens_in"], a["tokens_out"], a["pct_5h_per_request"], c["pct_5h_per_token"],
            c["pct_5h_measured"], c["pct_week_measured"], unknown(r["code"]["pct_week_claude_max_at_most"]),
            a["usd_typical"], a["usd_cap"], o["usd_typical"], o["usd_cap"], r["local_hours"]))
    print(json.dumps({k: out[k] for k in ("anchors", "local_tokens_per_second", "median_day_parts",
                                           "owner_tokens_in_split", "owner_research_share",
                                           "repo_tokens_in_split", "budget_3pct", "measured_cloud",
                                           "usd_haiku_at_measured_out")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
