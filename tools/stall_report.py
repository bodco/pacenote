#!/usr/bin/env python3
"""PB-164 (acceptance 6): main thread stalls in app.log, per screen, for a time window.

The app writes one line per stall over 250 ms (StallMeter.line):
    2026-12-01 10:42:07 +0200 stall: main thread busy 812 ms (screen home)

Usage:
    python3 tools/stall_report.py <path to logs/app.log> [--since "2026-12-02 10:00"] [--until "2026-12-02 10:10"]

Prints, per screen and in total: stalls, how many were 250 ms or longer, 5 s or longer, the longest and the sum.
Measure before and after on the same machine: run the old build and the new one the same way (10 minutes at rest on
Home, 10 minutes on the Transcribe window) and compare the two reports. The app logs only stalls of 250 ms or longer,
so this covers the at-rest criterion; "each of 20 call switches under 200 ms" needs its own timing (a stall line on
the call page shows a switch over 250 ms, no line does not prove under 200 ms).
"""
import argparse
import re
import sys
from datetime import datetime

LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} stall: main thread busy (\d+) ms \(screen ([^)]*)\)")


def parse(lines, since=None, until=None):
    rows = []
    for line in lines:
        m = LINE.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if since and at < since or until and at > until:
            continue
        rows.append((at, int(m.group(2)), m.group(3) or "?"))
    return rows


def summary(rows):
    out = {}
    for _, ms, screen in rows:
        for key in (screen, "total"):
            s = out.setdefault(key, {"stalls": 0, "over_250ms": 0, "over_5s": 0, "max_ms": 0, "sum_ms": 0})
            s["stalls"] += 1
            s["over_250ms"] += ms >= 250
            s["over_5s"] += ms >= 5000
            s["max_ms"] = max(s["max_ms"], ms)
            s["sum_ms"] += ms
    return out


def when(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M") if text else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("log")
    p.add_argument("--since")
    p.add_argument("--until")
    a = p.parse_args(argv)
    with open(a.log, encoding="utf-8", errors="replace") as f:
        s = summary(parse(f, when(a.since), when(a.until)))
    if not s:
        print("no stalls in the window")
        return 0
    print(f"{'screen':<20} {'stalls':>7} {'>=250ms':>8} {'>=5s':>6} {'max ms':>8} {'sum s':>8}")
    for key in sorted(k for k in s if k != "total") + ["total"]:
        r = s[key]
        print(f"{key:<20} {r['stalls']:>7} {r['over_250ms']:>8} {r['over_5s']:>6} {r['max_ms']:>8} {r['sum_ms'] / 1000:>8.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
