#!/usr/bin/env python3
"""What loads the computer, from a diagnostics export (Help > Export diagnostics), as one Markdown report.

Reads only these files of the export, as text, and runs nothing from it:
    versions.txt              the app version and the `hardware:` line (PB-344)
    logs/perf-calls.jsonl*    one line per call: averages and peaks per part of Pacenote (0.36.2)
    logs/perf.jsonl*          a line every 5 s in a call and 5 minutes after it, a busy minute outside a call (PB-344, 0.36.2)
    logs/recorder.log*        `perf 1m:` lines: the speech model's work per minute (PB-344)
    logs/app.log*             `stall:` lines, the main thread's frames of a long stall run, `call: energy`

Usage:
    python3 tools/perf_report.py <export folder or .zip> [--out report.md]

CPU numbers are percent of one core (a part that keeps two cores busy reads 200). The report has no call titles,
names or paths: the logs it reads hold none. An export is still a person's data: keep it and the report out of the repo.
"""
import argparse
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

MAX_BYTES = 60_000_000
WANTED = re.compile(r"(^|/)(versions\.txt|logs/(perf-calls\.jsonl|perf\.jsonl|recorder\.log|app\.log)(\.\d+)?)$")
PERF_1M = re.compile(r"perf 1m: decode ([\d.]+) s, decodes (\d+), retries temperature (\S+) language (\d+) script (\d+), "
                     r"language detector (\d+) \(([\d.]+) s\), phrases (\d+) mean ([\d.]+) s, model duty (\d+)%")
STALL = re.compile(r"stall: main thread busy (\d+) ms \(screen ([^,)]*)(?:, last action ([^)]*))?\)")
FRAMES = re.compile(r"stall: main thread stalled for (\d+) s, top frames: (.*)$")
ENERGY = re.compile(r"call: energy (\d+) mW average")


def read_export(path):
    """{kind: [text, ...]} for the files the report reads; rotated copies oldest first. kind: versions, calls, perf,
    recorder, app."""
    kinds = {"versions.txt": "versions", "perf-calls.jsonl": "calls", "perf.jsonl": "perf", "recorder.log": "recorder", "app.log": "app"}
    found = []
    p = Path(path)
    if p.is_file() and zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                if info.is_dir() or info.file_size > MAX_BYTES or not WANTED.search(name):
                    continue
                found.append((PurePosixPath(name).name, z.read(info).decode("utf-8", "replace")))
    elif p.is_dir():
        for f in sorted(p.rglob("*")):
            name = f.as_posix()
            if f.is_file() and f.stat().st_size <= MAX_BYTES and WANTED.search(name):
                found.append((f.name, f.read_text(encoding="utf-8", errors="replace")))
    else:
        raise SystemExit(f"not a folder or a zip: {path}")
    out = {k: [] for k in kinds.values()}

    def order(item):
        m = re.search(r"\.(\d+)$", item[0])
        return -(int(m.group(1)) if m else 0)       # app.log.3 is the oldest, app.log the newest

    for name, text in sorted(found, key=order):
        out[kinds[re.sub(r"\.\d+$", "", name)]].append(text)
    return out


def json_lines(texts):
    rows = []
    for text in texts:
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict):
                rows.append(o)
    return rows


def pct(values, q):
    """The q-th percentile (0..100) by the nearest rank; 0 for no values."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(q / 100 * len(s) + 0.5)) - 1))]


def mean(values):
    return sum(values) / len(values) if values else 0.0


def role_stats(rows):
    """{role: {avg, p95, max, mem_max, mw, disk, share}} over perf.jsonl lines; avg over all lines (an absent role is 0)."""
    n = len(rows)
    per = {}
    for r in rows:
        for role, v in (r.get("roles") or {}).items():
            if isinstance(v, dict):
                per.setdefault(role, []).append(v)
    out = {}
    for role, vs in per.items():
        cpu = [float(v.get("cpu_pct") or 0) for v in vs]
        out[role] = {"avg": sum(cpu) / n, "p95": pct(cpu + [0.0] * (n - len(cpu)), 95), "max": max(cpu),
                     "mem_max": max(int(v.get("mem_mb") or 0) for v in vs),
                     "mw": sum(float(v.get("mw") or 0) for v in vs) / n,
                     "disk": sum(float(v.get("disk_mb") or 0) for v in vs), "share": len(vs) / n}
    return out


CALL_GAP = 60.0        # seconds between two call lines of a build without call_start lines: a longer pause is another call


def _seconds(at):
    """An ISO time of a line as seconds; None when it is not one."""
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def split_calls(perf):
    """perf.jsonl rows -> (calls, after, idle): each call is {"features", "rows"}; a call starts at its call_start line.
    Lines of an older build (no call_start, no phase) are split where the 5 s lines pause for over a minute. A call
    closed by a call_cancel line (a Continue the recorder refused) is no call."""
    calls, after, idle = [], [], []
    current = None
    last = None
    for r in perf:
        if r.get("event") == "call_start":
            current = {"features": r.get("features") or {}, "rows": [], "at": r.get("at", ""), "started": True}
            calls.append(current)
            last = None
            continue
        if r.get("event") == "call_cancel":
            if current is not None and current in calls:
                calls.remove(current)
            current = None
            continue
        if r.get("event"):
            continue
        phase = r.get("phase", "call")             # PB-344 lines have no phase: they were written in calls only
        if phase == "call":
            now = _seconds(r.get("at"))
            gap = now is not None and last is not None and now - last > CALL_GAP
            if current is None or (gap and not current.get("started")):
                current = {"features": {}, "rows": [], "at": r.get("at", "")}
                calls.append(current)
            current["rows"].append(r)
            last = now
        else:
            current = None
            (after if phase == "after_call" else idle).append(r)
    return [c for c in calls if c["rows"]], after, idle


def machine_stats(rows):
    def col(key):
        return [float(r[key]) for r in rows if isinstance(r.get(key), (int, float))]
    main = [float(r["roles"]["app"]["main_cpu_pct"]) for r in rows
            if isinstance((r.get("roles") or {}).get("app"), dict) and "main_cpu_pct" in r["roles"]["app"]]
    pn = [sum(float(v.get("cpu_pct") or 0) for v in (r.get("roles") or {}).values() if isinstance(v, dict)) for r in rows]
    worst = lambda key, order: max((r.get(key) for r in rows if r.get(key) in order), key=order.index, default="?")
    return {"pacenote": pn, "other": col("other_cpu_pct"), "sys": col("sys_cpu_pct"), "gpu": col("gpu_pct"), "main": main,
            "swap": col("swap_used_mb"), "load": col("load1"),
            "thermal": worst("thermal", ["nominal", "fair", "serious", "critical"]),
            "pressure": worst("mem_pressure", ["normal", "warn", "critical"]),
            "battery": mean([1.0 if r.get("power") == "battery" else 0.0 for r in rows])}


def fmt(v, digits=0):
    return f"{v:.{digits}f}"


def roles_table(stats):
    lines = ["| Part | CPU avg | CPU p95 | CPU max | Memory max, MB | Energy avg, mW | Disk, MB | Share of time |",
             "|---|---|---|---|---|---|---|---|"]
    for role, s in sorted(stats.items(), key=lambda kv: -kv[1]["avg"]):
        lines.append(f"| {role} | {fmt(s['avg'], 1)} | {fmt(s['p95'], 1)} | {fmt(s['max'], 1)} | {s['mem_max']} | "
                     f"{fmt(s['mw'])} | {fmt(s['disk'], 1)} | {fmt(s['share'] * 100)}% |")
    return lines


def machine_lines(m):
    out = [f"- Pacenote: avg {fmt(mean(m['pacenote']), 1)}, p95 {fmt(pct(m['pacenote'], 95), 1)}, max {fmt(max(m['pacenote'], default=0), 1)} (percent of one core)"]
    if m["other"]:
        out.append(f"- Everything else on the computer: avg {fmt(mean(m['other']), 1)}, max {fmt(max(m['other']), 1)}; "
                   f"whole computer avg {fmt(mean(m['sys']), 1)}")
    if m["main"]:
        out.append(f"- The app's main thread: avg {fmt(mean(m['main']), 1)}, max {fmt(max(m['main']), 1)}")
    if m["gpu"]:
        out.append(f"- GPU (whole computer): avg {fmt(mean(m['gpu']))}%, max {fmt(max(m['gpu']))}%")
    out.append(f"- Worst thermal state {m['thermal']}, worst memory pressure {m['pressure']}, swap up to {fmt(max(m['swap'], default=0))} MB, "
               f"on battery {fmt(m['battery'] * 100)}% of the time")
    return out


def recorder_stats(texts):
    rows = [PERF_1M.search(line) for text in texts for line in text.splitlines() if "perf 1m:" in line]
    rows = [m for m in rows if m]
    if not rows:
        return None
    temp = [int(m.group(3)) for m in rows if m.group(3).isdigit()]
    return {"minutes": len(rows), "decode_s": mean([float(m.group(1)) for m in rows]), "decodes": mean([int(m.group(2)) for m in rows]),
            "retries_temperature": sum(temp) if temp else None, "retries_language": sum(int(m.group(4)) for m in rows),
            "retries_script": sum(int(m.group(5)) for m in rows), "detector": sum(int(m.group(6)) for m in rows),
            "detector_s": mean([float(m.group(7)) for m in rows]), "phrase_s": mean([float(m.group(9)) for m in rows]),
            "duty_avg": mean([int(m.group(10)) for m in rows]), "duty_p95": pct([int(m.group(10)) for m in rows], 95),
            "duty_max": max(int(m.group(10)) for m in rows)}


def app_stats(texts):
    stalls, frames, energy, actions = [], [], [], {}
    for text in texts:
        for line in text.splitlines():
            if "stall:" in line:
                m = STALL.search(line)
                if m:
                    stalls.append(int(m.group(1)))
                    if m.group(3):
                        name = m.group(3).split(" ")[0]
                        actions[name] = actions.get(name, 0) + int(m.group(1))
                    continue
                m = FRAMES.search(line)
                if m:
                    frames.append(m.group(2).split(" < ")[:6])
            elif "call: energy" in line:
                m = ENERGY.search(line)
                if m:
                    energy.append(int(m.group(1)))
    return {"stalls": stalls, "frames": frames, "energy": energy, "actions": actions}


def report(data):
    out = ["# Pacenote performance report", ""]
    versions = "\n".join(data["versions"])
    hardware = next((line for line in versions.splitlines() if line.startswith("hardware:")), None)
    app = next((line for line in versions.splitlines() if re.match(r"^(app|pacenote|version)\b", line, re.I)), None)
    out += ["## Computer", "", f"- {hardware or 'hardware: not in this export (a build before PB-344)'}"]
    if app:
        out.append(f"- {app}")
    out.append("")

    totals = json_lines(data["calls"])
    out += ["## Calls (logs/perf-calls.jsonl)", ""]
    if totals:
        out += ["| Ended | Minutes | Pacenote avg / max | Else avg / max | Main thread avg / max | GPU avg / max | Thermal | Memory | Speech RTF | Heaviest parts (CPU avg) |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for t in totals:
            roles = sorted(((k, v.get("cpu_avg", 0)) for k, v in (t.get("roles") or {}).items() if isinstance(v, dict)), key=lambda kv: -kv[1])
            heavy = ", ".join(f"{k} {fmt(v, 1)}" for k, v in roles[:3])
            pair = lambda a, b: f"{t[a]} / {t[b]}" if a in t and b in t else "n/a"
            out.append(f"| {t.get('at', '?')} | {t.get('minutes', '?')} | {pair('pacenote_cpu_avg', 'pacenote_cpu_max')} | "
                       f"{pair('other_cpu_avg', 'other_cpu_max')} | {pair('main_cpu_avg', 'main_cpu_max')} | {pair('gpu_avg', 'gpu_max')} | "
                       f"{t.get('thermal_worst', '?')} | {t.get('mem_pressure_worst', '?')} | {t.get('asr_rtf', 'n/a')} | {heavy} |")
    else:
        out.append("No call totals in this export (a build before 0.36.2, or no call since the update).")
    out.append("")

    calls, after, idle = split_calls(json_lines(data["perf"]))
    out += ["## Calls in detail (logs/perf.jsonl, 5 s lines)", ""]
    if not calls:
        out += ["No 5 s lines of a call in this export.", ""]
    for i, c in enumerate(calls, 1):
        rows = c["rows"]
        feat = ", ".join(f"{k}={v}" for k, v in sorted(c["features"].items())) or "not recorded"
        out += [f"### Call {i}: from {rows[0].get('at', c['at'])}, {len(rows)} lines (about {fmt(len(rows) * 5 / 60)} min)", "",
                f"- What was on: {feat}"] + machine_lines(machine_stats(rows)) + [""] + roles_table(role_stats(rows)) + [""]

    out += ["## Right after calls (phase after_call)", ""]
    out += (machine_lines(machine_stats(after)) + [""] + roles_table(role_stats(after)) if after else ["No lines."]) + [""]

    out += ["## Outside calls (phase idle: only busy minutes and one line an hour are written)", ""]
    busy = [r for r in idle if sum(float(v.get("cpu_pct") or 0) for v in (r.get("roles") or {}).values() if isinstance(v, dict)) >= 15]
    if idle:
        out.append(f"- {len(idle)} lines, {len(busy)} of them busy minutes (Pacenote at 15% of a core or more)")
        if busy:
            out += machine_lines(machine_stats(busy)) + ["", "Busy minutes by part:", ""] + roles_table(role_stats(busy))
    else:
        out.append("No lines.")
    out.append("")

    rec = recorder_stats(data["recorder"])
    out += ["## Speech model (logs/recorder.log, perf 1m)", ""]
    if rec:
        temp = "n/a" if rec["retries_temperature"] is None else rec["retries_temperature"]
        out += [f"- {rec['minutes']} minutes measured; model busy avg {fmt(rec['duty_avg'])}%, p95 {fmt(rec['duty_p95'])}%, max {rec['duty_max']}%",
                f"- Per minute: {fmt(rec['decode_s'], 1)} s of decoding in {fmt(rec['decodes'], 1)} decodes, language detector {fmt(rec['detector_s'], 1)} s, "
                f"mean phrase {fmt(rec['phrase_s'], 1)} s",
                f"- Repeats in all: temperature {temp}, language {rec['retries_language']}, script {rec['retries_script']}; "
                f"language detector passes {rec['detector']}"]
    else:
        out.append("No perf 1m lines.")
    out.append("")

    a = app_stats(data["app"])
    out += ["## Main thread (logs/app.log)", ""]
    if a["stalls"]:
        out.append(f"- {len(a['stalls'])} stalls over 250 ms, {fmt(sum(a['stalls']) / 1000, 1)} s in all, the longest {max(a['stalls'])} ms")
        for name, ms in sorted(a["actions"].items(), key=lambda kv: -kv[1])[:5]:
            out.append(f"  - last action {name}: {fmt(ms / 1000, 1)} s")
    else:
        out.append("- No stall lines.")
    for f in a["frames"][:5]:
        out.append("- Long run, top frames: " + " < ".join(f))
    if a["energy"]:
        out.append(f"- Call energy: avg {fmt(mean(a['energy']))} mW over {len(a['energy'])} calls, max {max(a['energy'])} mW")
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("export", help="the export's folder or its .zip")
    ap.add_argument("--out", help="write the report here instead of printing it")
    args = ap.parse_args(argv)
    text = report(read_export(args.export))
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="") as f:
            f.write(text + "\n")
    else:
        sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
