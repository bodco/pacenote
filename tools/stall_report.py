#!/usr/bin/env python3
"""PB-164 (acceptance 6): main thread stalls in app.log, per screen, for a time window.

The app writes one line per stall over 250 ms (StallMeter.line):
    2026-12-01 10:42:07 +0200 stall: main thread busy 812 ms (screen home)
PB-264: the line also names the last action before the stall, so a report names the culprit:
    2026-12-14 14:18:01 +0200 stall: main thread busy 612 ms (screen settings, last action update.live_check 598 ms)

Since review round 10 the stall watch also writes a heartbeat once a minute, with the longest wait since the last one
and the screen shown, so a quiet window is told apart from a window where the app did not run:
    2026-12-01 10:43:07 +0200 watch: alive, longest wait 31 ms (screen home)

Since fix round 8 the app also writes one line per call page switch (SwitchTiming.line), from the click to the
moment the page shows that call's data:
    2026-12-01 10:42:09 +0200 call page: switch 84 ms

PB-470: the line may end with the main thread's own CPU time during the wait, so a stall where the main thread worked
(busy) is told apart from one where it was not given the CPU or waited (waiting):
    2026-12-29 10:00:00 +0200 stall: main thread busy 1300 ms (screen home, last action tick.index 1200 ms, main cpu 1250 ms)
A wait that crossed a sleep of the Mac is no stall line but this one:
    2026-12-29 18:00:05 +0200 watch: a wait of 41000 ms crossed sleep (40 s asleep), not a stall
--groups: the stalls of --min-ms or longer (1000) by screen, hour, last action ("name (after)" when the action had
ended before the wait, "N s ago"), main cpu, in or outside a call and, with --pmset (the lines of `pmset -g log`),
closeness to Sleep, DarkWake and Wake; and each "stalled for 30 s" stack with the stall it belongs to.
PB-472: a single wait of 1 s also writes the main thread's stack while it waits (once per wait, rate limited), with the
main thread's run state, how late the watch's own ticks came, the page-ins in the wait and the Mac's load:
    2026-12-31 15:33:40 +0200 stall: main thread waiting 1003 ms (state waiting, watch late 4 ms, pageins 0, load 3.1 of 10), top frames: libsystem_kernel.dylib`read+8 < ... < LiveTips`...
--groups then also counts these stacks by top frames (the leaf and the first LiveTips frame, offsets dropped) and by
the main thread's state. Each belongs to the next stall line (one probe is in flight at a time). State waiting with the
watch on time is a wait of the app's own (a lock, a read, a child process; the frames name it); state running with a
main cpu near 0 is a Mac that did not give the app a core. A late watch fits the latter but is only a hint (it runs at
utility priority); many page-ins point to memory, none does not rule it out (compressed memory may not count).
Release builds may name the app's own frames only as "LiveTips`_mh_execute_header+N": the offset is kept there, and
atos with that build names the place.

Usage:
    python3 tools/stall_report.py <path to logs/app.log> [--since "2026-12-02 10:00"] [--until "2026-12-02 10:10"]
    python3 tools/stall_report.py <app.log> --groups [--pmset pmset.log] [--min-ms 1000]
    python3 tools/stall_report.py <app.log> --rest --screen home --since ... --until ...  # 10 minutes at rest
    python3 tools/stall_report.py <app.log> --switches --since ... --until ...  # 20 switches on the call page

Prints, per screen and in total: stalls, how many were 250 ms or longer, 5 s or longer, the longest and the sum.
--rest: PASS when the window is at least 10 minutes, the app's heartbeat covers it (no gap over 2 minutes, every
heartbeat on --screen) and it has no stall of 250 ms or longer (acceptance 6, Home and the Transcribe window).
A window with no heartbeat (an empty log, the app not running, an older build) is NO DATA, never PASS.
--switches: every switch in the window; PASS when there are at least 20 and each is under 200 ms.
Measure before and after on the same machine: run the old build and the new one the same way and keep both reports.
"""
import argparse
import re
import sys
from datetime import datetime, timedelta

LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} stall: main thread busy (\d+) ms \(screen ([^,)]*)"
                  r"(?:, last action ([^)]*?))?(?:, main cpu (\d+) ms)?\)")
STACK = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} stall: main thread stalled for \d+ s, top frames: (\S+)")
SLEPT = re.compile(r"^\S+ \S+ [+-]\d{4} watch: a wait of \d+ ms crossed sleep")
WAIT_STACK = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} stall: main thread waiting (\d+) ms \(state ([^,]*), "
                        r"watch late (\d+) ms, pageins (\d+|\?), load ([^)]*)\), top frames: (.*)$")
OFFSET = re.compile(r"\+\d+$")
APP_FRAME = "LiveTips"       # Swift symbols carry their module (LiveTips, LiveTipsCore), whatever the image is called
CALL = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} call: (start|ended)\b")
# pmset -g log: the event column exactly ("Wake Requests", "WakeDetails" and "WakeTime" are no wake)
PMSET = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} (Sleep|DarkWake|Wake)\s{2,}")
POWER_KINDS = {"Sleep": "sleep", "DarkWake": "dark_wake", "Wake": "wake"}
NEAR_S = 60          # a stall this close to a power event (before its start or after its end) is "near" it
GROUP_MS = 1000
BEAT = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} watch: alive, longest wait (\d+) ms \(screen ([^)]*)\)")
SWITCH = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4} call page: switch (\d+) ms")
REST_MS = 250
REST_MINUTES = 10
BEAT_GAP_S = 120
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


def beats(lines, since=None, until=None):
    out = []
    for line in lines:
        m = BEAT.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if since and at < since or until and at > until:
            continue
        out.append((at, int(m.group(2)), m.group(3) or "?"))
    return out


def rest_verdict(rows):
    """(passed, stalls of 250 ms or longer) for a window at rest (the stalls only; see rest_evidence)."""
    bad = [ms for _, ms, _ in rows if ms >= REST_MS]
    return not bad, bad


def rest_evidence(heartbeats, since, until, screen):
    """None when the heartbeats prove the app ran on `screen` across the whole window, else why not."""
    if (until - since).total_seconds() < REST_MINUTES * 60:
        return f"window shorter than {REST_MINUTES} minutes"
    if not heartbeats:
        return "no heartbeat in the window (app not running, or a build without the heartbeat)"
    other = sorted({s for _, _, s in heartbeats if s != screen})
    if other:
        return f"heartbeats on another screen: {', '.join(other)}"
    marks = [since] + [at for at, _, _ in heartbeats] + [until]
    gap = max((b - a).total_seconds() for a, b in zip(marks, marks[1:]))
    if gap > BEAT_GAP_S:
        return f"a gap of {int(gap)} s with no heartbeat"
    return None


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


def culprits(lines, since=None, until=None):
    """PB-264: stalls per (screen, last action). The action is the name before its time ("update.live_check 598 ms");
    "?" for a line from a build that names none."""
    out = {}
    for line in lines:
        m = LINE.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if since and at < since or until and at > until:
            continue
        action = (m.group(4) or "?").split(" ")[0] or "?"
        c = out.setdefault((m.group(3) or "?", action), {"stalls": 0, "max_ms": 0})
        c["stalls"] += 1
        c["max_ms"] = max(c["max_ms"], int(m.group(2)))
    return out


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


def at_of(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def power_events(lines):
    """PB-470: (time, sleep | dark_wake | wake) from the lines of `pmset -g log`."""
    out = []
    for line in lines:
        m = PMSET.match(line)
        if m:
            out.append((at_of(m.group(1)), POWER_KINDS[m.group(2)]))
    return out


def closeness(at, ms, events, near_s=NEAR_S):
    """PB-470: the power event nearest to the stall's interval (it began `ms` before `at`, the time of its line):
    sleep, then dark_wake, then wake; "awake" when none is within `near_s` seconds of it."""
    start = at - timedelta(milliseconds=ms) - timedelta(seconds=near_s)
    end = at + timedelta(seconds=near_s)
    kinds = {k for t, k in events if start <= t <= end}
    for k in ("sleep", "dark_wake", "wake"):
        if k in kinds:
            return k
    return "awake"


def action_key(action):
    """"tick.index 9717 ms" -> tick.index (the wait was inside it); "menu_bar.refresh 2 s ago" -> "menu_bar.refresh
    (after)" (the action had ended; the work in the wait has no name); none -> "?"."""
    if not action:
        return "?"
    name = action.split(" ")[0] or "?"
    return name + " (after)" if action.endswith(" ago") else name


def stall_row(m, in_call):
    return {"at": at_of(m.group(1)), "ms": int(m.group(2)), "screen": m.group(3) or "?", "action": action_key(m.group(4)),
            "cpu_ms": int(m.group(5)) if m.group(5) else None, "in_call": in_call}


def stalls(lines, since=None, until=None):
    """PB-470: every stall line as a dict (at, ms, screen, action, cpu_ms or None, in_call)."""
    out, in_call = [], False
    for line in lines:
        c = CALL.match(line)
        if c:
            in_call = c.group(2) == "start"
            continue
        m = LINE.match(line)
        if not m:
            continue
        s = stall_row(m, in_call)
        if since and s["at"] < since or until and s["at"] > until:
            continue
        out.append(s)
    return out


def wait_stacks(lines, since=None, until=None):
    """PB-472: every "main thread waiting" stack as a dict (at, ms, state, late_ms, pageins or None, load, frames,
    stall). `stall` is the next stall line (the wait's own: one probe is in flight at a time), None when a crossed
    sleep line or the end of the log comes first."""
    out, cur, in_call = [], None, False
    for line in lines:
        c = CALL.match(line)
        if c:
            in_call = c.group(2) == "start"
            continue
        w = WAIT_STACK.match(line)
        if w:
            at = at_of(w.group(1))
            cur = None
            if since and at < since or until and at > until:
                continue
            frames = [] if w.group(7) == "none readable" else w.group(7).split(" < ")
            cur = {"at": at, "ms": int(w.group(2)), "state": w.group(3), "late_ms": int(w.group(4)),
                   "pageins": None if w.group(5) == "?" else int(w.group(5)), "load": w.group(6), "frames": frames,
                   "stall": None}
            out.append(cur)
            continue
        if cur is None:
            continue
        if SLEPT.match(line):
            cur = None
            continue
        m = LINE.match(line)
        if m:
            cur["stall"] = stall_row(m, in_call)
            cur = None
    return out


def frame_name(frame):
    """A frame without its offset, except a frame of the app named only by the nearest exported symbol (a release
    build: "LiveTips`_mh_execute_header+81234"): there the offset is the place, and atos with that build names it."""
    image, _, sym = frame.partition("`")
    if image == APP_FRAME and APP_FRAME not in sym:
        return frame
    return OFFSET.sub("", frame)


def frame_key(frames):
    """PB-472: where the main thread waited: the leaf frame and the first Pacenote frame under it, offsets dropped
    (the leaf alone is nearly always a kernel wait)."""
    if not frames:
        return "none readable"
    names = [frame_name(f) for f in frames]
    own = next((n for n in names if APP_FRAME in n), None)
    return names[0] if own is None or own == names[0] else names[0] + " < " + own


def wait_groups(lines, since=None, until=None):
    """PB-472: the stalls that have a stack, by top frames and by the main thread's state (ms: the stall's)."""
    out = {"frames": {}, "state": {}}
    for w in wait_stacks(lines, since, until):
        s = w["stall"]
        if not s:
            continue
        for g, key in (("frames", frame_key(w["frames"])), ("state", w["state"])):
            r = out[g].setdefault(key, {"stalls": 0, "max_ms": 0, "sum_ms": 0})
            r["stalls"] += 1
            r["max_ms"] = max(r["max_ms"], s["ms"])
            r["sum_ms"] += s["ms"]
    return out


def cpu_key(s):
    """busy: the main thread itself ran for at least half the wait; waiting: it did not (not given the CPU, or it
    waited for a lock or a file); "?": a line from a build without the main cpu."""
    if s["cpu_ms"] is None:
        return "?"
    return "busy" if s["cpu_ms"] * 2 >= s["ms"] else "waiting"


GROUP_KEYS = {
    "screen": lambda s, ev: s["screen"],
    "hour": lambda s, ev: s["at"].strftime("%H"),
    "action": lambda s, ev: s["action"],
    "power": lambda s, ev: closeness(s["at"], s["ms"], ev),
    "call": lambda s, ev: "in_call" if s["in_call"] else "outside",
    "cpu": lambda s, ev: cpu_key(s),
}


def groups(lines, pm_lines=(), since=None, until=None, min_ms=GROUP_MS):
    """PB-470: the stalls of `min_ms` or longer counted by screen, hour, last action, sleep and wake, call and cpu."""
    events = power_events(pm_lines)
    out = {g: {} for g in GROUP_KEYS}
    for s in stalls(lines, since, until):
        if s["ms"] < min_ms:
            continue
        for g, key in GROUP_KEYS.items():
            r = out[g].setdefault(key(s, events), {"stalls": 0, "max_ms": 0, "sum_ms": 0})
            r["stalls"] += 1
            r["max_ms"] = max(r["max_ms"], s["ms"])
            r["sum_ms"] += s["ms"]
    return out


def stack_owners(lines):
    """PB-470: each "stalled for 30 s" stack with the stall whose interval holds it: ((at, ms, screen, action), top
    frame). The stall line comes after its stack (it is written when the wait ends)."""
    rows = [(s["at"], s["ms"], s["screen"], s["action"]) for s in stalls(lines)]
    out = []
    for line in lines:
        m = STACK.match(line)
        if not m:
            continue
        t = at_of(m.group(1))
        owner = next((r for r in rows if r[0] >= t and r[0] - timedelta(milliseconds=r[1]) <= t), None)
        if owner:
            out.append((owner, m.group(2)))
    return out


GROUP_TITLES = {"screen": "by screen", "hour": "by hour", "action": "by last action", "power": "by sleep and wake",
                "call": "by call", "cpu": "by main cpu"}


def print_groups(lines, pm_lines, since, until, min_ms):
    g = groups(lines, pm_lines, since, until, min_ms)
    for name, title in GROUP_TITLES.items():
        if name == "power" and not pm_lines:
            continue
        print(f"{title} (stalls of {min_ms} ms or longer)")
        print(f"  {'':<34} {'stalls':>7} {'max ms':>8} {'sum s':>8}")
        order = (lambda kv: kv[0]) if name == "hour" else (lambda kv: -kv[1]["sum_ms"])
        for k, r in sorted(g[name].items(), key=order):
            print(f"  {k:<34} {r['stalls']:>7} {r['max_ms']:>8} {r['sum_ms'] / 1000:>8.1f}")
        print()
    owners = stack_owners(lines)
    print(f"stacks of 30 s runs: {len(owners)}")
    for (at, ms, screen, action), frame in owners:
        print(f"  {at:%Y-%m-%d %H:%M:%S} {ms} ms, screen {screen}, last action {action}: {frame}")
    print_wait_stacks(lines, since, until, min_ms)
    print(f"waits that crossed sleep: {sum(1 for line in lines if SLEPT.match(line))}")


def print_wait_stacks(lines, since, until, min_ms):
    """PB-472: the stacks of 1 s waits, grouped, each listed with its stall, and the stalls that have none."""
    ws = wait_stacks(lines, since, until)
    g = wait_groups(lines, since, until)
    print()
    for name, title in (("frames", "by top frames (stacks of waits of 1 s or longer)"),
                        ("state", "by main thread state (stacks of waits of 1 s or longer)")):
        print(title)
        print(f"  {'stalls':>7} {'max ms':>8} {'sum s':>8}  key")
        for k, r in sorted(g[name].items(), key=lambda kv: -kv[1]["sum_ms"]):
            print(f"  {r['stalls']:>7} {r['max_ms']:>8} {r['sum_ms'] / 1000:>8.1f}  {k}")
        print()
    owned = [w for w in ws if w["stall"]]
    print(f"stacks of 1 s waits: {len(ws)}")
    for w in owned:
        s = w["stall"]
        pi = "?" if w["pageins"] is None else w["pageins"]
        print(f"  {s['at']:%Y-%m-%d %H:%M:%S} {s['ms']} ms, main cpu {s['cpu_ms']} ms, last action {s['action']}; state {w['state']},"
              f" watch late {w['late_ms']} ms, pageins {pi}, load {w['load']}: {frame_key(w['frames'])}")
    long_ones = [s for s in stalls(lines, since, until) if s["ms"] >= min_ms]
    with_stack = {(w["stall"]["at"], w["stall"]["ms"]) for w in owned if w["stall"]["ms"] >= min_ms}
    print(f"stalls of {min_ms} ms or longer without a stack: {len(long_ones) - len(with_stack)} of {len(long_ones)}"
          " (rate limited, or a build before PB-472)")
    print(f"stacks with no stall (crossed sleep or cut off): {len(ws) - len(owned)}")


def when(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M") if text else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("log")
    p.add_argument("--since")
    p.add_argument("--until")
    p.add_argument("--rest", action="store_true", help="PASS when no stall of 250 ms or longer in a 10 minute window the heartbeat covers")
    p.add_argument("--screen", help="--rest: the screen measured (home, transcribe_window)")
    p.add_argument("--switches", action="store_true", help="PASS when 20 or more call page switches, each under 200 ms")
    p.add_argument("--groups", action="store_true", help="PB-470: stalls by screen, hour, last action, sleep and wake, call, cpu")
    p.add_argument("--pmset", help="--groups: a file with the lines of `pmset -g log` (the Mac's sleep and wake)")
    p.add_argument("--min-ms", type=int, default=GROUP_MS, help="--groups: the shortest stall counted (1000)")
    a = p.parse_args(argv)
    with open(a.log, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    if a.groups:
        pm = []
        if a.pmset:
            with open(a.pmset, encoding="utf-8", errors="replace") as f:
                pm = f.read().splitlines()
        print_groups(lines, pm, when(a.since), when(a.until), a.min_ms)
        return 0
    if a.rest or a.switches:
        if not (a.since and a.until):
            print("--rest and --switches need --since and --until (the measured window)")
            return 2
        ok = True
        if a.rest:
            if not a.screen:
                print("--rest needs --screen (home or transcribe_window)")
                return 2
            since, until = when(a.since), when(a.until)
            hb = beats(lines, since, until)
            missing = rest_evidence(hb, since, until, a.screen)
            passed, bad = rest_verdict(parse(lines, since, until))
            print(f"rest {a.screen} {a.since} .. {a.until}: {len(hb)} heartbeats, {len(bad)} stalls of {REST_MS} ms or longer"
                  + (f", longest {max(bad)} ms" if bad else "")
                  + (f" NO DATA ({missing})" if missing else (" PASS" if passed else " FAIL")))
            ok = ok and passed and missing is None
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
    c = culprits(lines, when(a.since), when(a.until))
    if any(act != "?" for _, act in c):
        print()
        print(f"{'screen':<20} {'last action':<32} {'stalls':>7} {'max ms':>8}")
        for (screen, act), r in sorted(c.items(), key=lambda kv: -kv[1]["stalls"]):
            print(f"{screen:<20} {act:<32} {r['stalls']:>7} {r['max_ms']:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
