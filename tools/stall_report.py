#!/usr/bin/env python3
"""PB-164 (acceptance 6): main thread stalls in app.log, per screen, for a time window.

The app writes one line per stall over 250 ms (StallMeter.line):
    2026-12-01 10:42:07 +0200 stall: main thread busy 812 ms (screen home)

Since fix round 8 the app also writes one line per call page switch (SwitchTiming.line), from the click to the
moment the page shows that call's data:
    2026-12-01 10:42:09 +0200 call page: switch 84 ms

Usage:
    python3 tools/stall_report.py <path to logs/app.log> [--since "2026-12-02 10:00"] [--until "2026-12-02 10:10"]
    python3 tools/stall_report.py <app.log> --rest --since ... --until ...      # 10 minutes at rest on one screen
    python3 tools/stall_report.py <app.log> --switches --since ... --until ...  # 20 switches on the call page

Prints, per screen and in total: stalls, how many were 250 ms or longer, 5 s or longer, the longest and the sum.
--rest: PASS when the window has no stall of 250 ms or longer (acceptance 6, Home and the Transcribe window).
--switches: every switch in the window; PASS when there are at least 20 and each is under 200 ms.
Measure before and after on the same machine: run the old build and the new one the same way and keep both reports.
"""
import argparse
import re
import sys
from datetime import datetime

LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} stall: main thread busy (\d+) ms \(screen ([^)]*)\)")
SWITCH = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} call page: switch (\d+) ms")
REST_MS = 250
SWITCH_MS = 200
SWITCHES = 20


def switches(lines, since=None, until=None):
    out = []
    for line in lines:
        m = SWITCH.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if since and at < since or until and at > until:
            continue
        out.append(int(m.group(2)))
    return out


def rest_verdict(rows):
    """(passed, stalls of 250 ms or longer) for a window at rest."""
    bad = [ms for _, ms, _ in rows if ms >= REST_MS]
    return not bad, bad


def switch_verdict(times):
    """(passed, switches of 200 ms or longer) for a window of call page switches."""
    slow = [ms for ms in times if ms >= SWITCH_MS]
    return len(times) >= SWITCHES and not slow, slow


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
    p.add_argument("--rest", action="store_true", help="PASS when no stall of 250 ms or longer in the window")
    p.add_argument("--switches", action="store_true", help="PASS when 20 or more call page switches, each under 200 ms")
    a = p.parse_args(argv)
    with open(a.log, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    if a.rest or a.switches:
        if not (a.since and a.until):
            print("--rest and --switches need --since and --until (the measured window)")
            return 2
        ok = True
        if a.rest:
            passed, bad = rest_verdict(parse(lines, when(a.since), when(a.until)))
            print(f"rest {a.since} .. {a.until}: {len(bad)} stalls of {REST_MS} ms or longer"
                  + (f", longest {max(bad)} ms" if bad else "") + (" PASS" if passed else " FAIL"))
            ok = ok and passed
        if a.switches:
            times = switches(lines, when(a.since), when(a.until))
            passed, slow = switch_verdict(times)
            print(f"switches {a.since} .. {a.until}: {len(times)} (need {SWITCHES}), longest {max(times) if times else 0} ms, "
                  f"{len(slow)} of {SWITCH_MS} ms or longer" + (" PASS" if passed else " FAIL"))
            print("each ms: " + " ".join(str(t) for t in times))
            ok = ok and passed
        return 0 if ok else 1
    s = summary(parse(lines, when(a.since), when(a.until)))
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
