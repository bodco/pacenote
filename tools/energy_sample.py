#!/usr/bin/env python3
"""PB-274 (acceptance 5): the energy impact Activity Monitor shows, sampled from `top` on the Mac, for the before/after
numbers of the PR. It only reads: it never starts, stops or clicks anything (start the app and the call yourself).

    python3 tools/energy_sample.py --label idle-home --minutes 10      # Pacenote running, Home open, no call
    python3 tools/energy_sample.py --label call --minutes 10           # during a 10 minute call

One JSON line per run, for example
    {"label": "idle-home", "samples": 59, "every_s": 10, "app": {"power_avg": 1.8, "cpu_avg": 0.9},
     "recorder": {"power_avg": 0.0, "cpu_avg": 0.0}, "on_battery": true}
"power" is Activity Monitor's Energy Impact column (top's POWER), "cpu" is %CPU. Run it once on the build before the
change and once after, on the same Mac, the same power source and with the same windows open.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys


def parse_top(text: str, pids: dict[str, set[int]]) -> dict[str, dict[str, float]]:
    """`top -l N -stats pid,power,cpu` output -> per group the average POWER and %CPU. The first sample is skipped
    (top has no earlier one to compare with, so it shows 0 there); a group's processes add up within one sample."""
    samples: list[dict[str, list[float]]] = []
    cur: dict[str, list[float]] | None = None
    for line in text.splitlines():
        cols = line.split()
        if cols[:1] == ["PID"]:
            cur = {g: [0.0, 0.0] for g in pids}
            samples.append(cur)
            continue
        if cur is None or len(cols) < 3 or not cols[0].isdigit():
            continue
        pid = int(cols[0])
        try:
            power, cpu = float(cols[1]), float(cols[2])
        except ValueError:
            continue
        for g, members in pids.items():
            if pid in members:
                cur[g][0] += power
                cur[g][1] += cpu
    used = samples[1:]
    out = {}
    for g in pids:
        n = len(used)
        out[g] = {"power_avg": round(sum(s[g][0] for s in used) / n, 2) if n else 0.0,
                  "cpu_avg": round(sum(s[g][1] for s in used) / n, 2) if n else 0.0}
    out["samples"] = len(used)
    return out


def _pgrep(*args: str) -> set[int]:
    p = subprocess.run(["/usr/bin/pgrep", *args], capture_output=True, text=True)
    return {int(x) for x in p.stdout.split() if x.isdigit()}


def _on_battery() -> bool:
    out = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True).stdout
    return "'Battery Power'" in out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--label", required=True)
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--every", type=int, default=10, help="seconds between samples")
    a = ap.parse_args(argv)
    groups = {"app": _pgrep("-x", "LiveTips") | _pgrep("-x", "Pacenote"),
              "recorder": _pgrep("-f", "recorder/src/transcriber.py") | _pgrep("-f", "livetips_m0")}
    if not groups["app"]:
        print("Pacenote is not running", file=sys.stderr)
        return 2
    n = max(2, int(a.minutes * 60 / a.every) + 1)
    pid_args = [x for pid in sorted(groups["app"] | groups["recorder"]) for x in ("-pid", str(pid))]
    top = subprocess.run(["/usr/bin/top", "-l", str(n), "-s", str(a.every), "-stats", "pid,power,cpu", *pid_args],
                         capture_output=True, text=True).stdout
    r = parse_top(top, groups)
    print(json.dumps({"label": a.label, "samples": r.pop("samples"), "every_s": a.every, **r, "on_battery": _on_battery()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
