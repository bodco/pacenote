"""PB-174 bench: the notes after the call on a synthetic call (Mike and Emily, invented), with a simulated model.

  python -m bench.notes.notes_speed [--minutes 27] [--rate 70] [--scale 0.05]

No network and no real transcript. Each request "takes" START_S + output tokens / rate seconds (scaled by --scale to
run fast; the numbers printed are unscaled). Output tokens are estimated from the input: part notes 1/4 of the part,
merge and fix the size of their input (the part notes together, the merged notes), meeting notes 1,200, sheet check
600. These sizes and the rate are assumptions, not measurements: the result shows the shape of the schedule (what
runs side by side), never a real time. Real per-step times come from the "notes steps (ms)" line in logs/notes.log.

"before" is the sum of all request times with the fix as the full notes again (the old run asked them one after
another), "after" the time with at least one request in flight. The fix now answers with the added lines only (about
a line of notes per missing transcript line); "fix_full" is its fallback, the full notes again.
"""
import argparse
import json
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))

from livetips_m0 import call_layout as CLY  # noqa: E402
from livetips_m0 import callnotes as CN  # noqa: E402

START_S = 2.0


def transcript(minutes: int) -> str:
    out = ["# Live transcript: Pilot sync", "- Languages: Me = en, allowed = en"]
    for m in range(minutes):
        for s in range(0, 60, 8):          # about 160 words a minute
            who = ("Mike", "Emily", "Me")[(m + s // 8) % 3]
            out.append(f"[10:{m:02d}:{s:02d}] {who} (en): We went over the rollout plan for the pilot team and the "
                       f"dashboard for week {m + 1}, about {120 + m} active accounts so far.")
    return "\n".join(out) + "\n"


class SimProv:
    def __init__(self, rate: float, scale: float):
        self.rate, self.scale = rate, scale
        self.lock = threading.Lock()
        self.log = []
        self.spans = []         # real (start, end) of each request, for the time with a request in flight
        self.old_fix = 0.0      # what the fix took before PB-174 (the full notes again), for "before"

    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        s = system[0]["text"]
        miss = ""
        if "Meeting Sheet" in s:
            kind, out = "sheet", 600
        elif "You take notes of one part" in s:
            kind, out = "part", len(user) // 16
        elif "Answer only with the additions" in s:        # PB-174: about a line of notes per missing transcript line
            miss = user.split("## Missing details (transcript lines)\n", 1)[1].split("\n\n## The notes\n", 1)[0]
            kind, out = "fix_add", len(miss) // 4
            self.old_fix = START_S + (len(user) // 4) / self.rate
        elif s.startswith("You merge") or s.startswith("These details"):
            kind, out = ("merge" if s.startswith("You merge") else "fix_full"), len(user) // 4
        else:
            kind, out = "meeting", 1200
        secs = START_S + out / self.rate
        t = time.monotonic()
        time.sleep(secs * self.scale)
        with self.lock:
            self.log.append((kind, round(secs, 1)))
            self.spans.append((t, time.monotonic()))
        # about 4 characters a token, so the next step's input (and so its estimated output) has the real size
        if kind == "sheet":
            text = '{"questions": [], "outcome": []}'
        elif kind == "fix_add":
            text = "@@ ## Facts and numbers\n" + "\n".join("- " + x for x in miss.splitlines())
        else:
            text = "# Call notes\n## Summary\n" + "abc " * out + "\n## Facts and numbers\n- none yet"
        return types.SimpleNamespace(text=text, error=None, model=model, input_tokens=len(user) // 4, cache_write_5m=0,
                                     cache_write_1h=0, cache_read=0, output_tokens=out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=27)
    ap.add_argument("--rate", type=float, default=70.0)
    ap.add_argument("--scale", type=float, default=0.05)
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as d:
        md = Path(d) / "2026-12-06-1000-pilot-sync.md"
        md.write_text(transcript(a.minutes), encoding="utf-8")
        sheet = CLY.place("2026-12-06-1000-pilot-sync.sheet.json", Path(d))
        sheet.write_text(json.dumps({"schema": "pacenote.sheet/1", "blocks": [
            {"type": "questions", "facts": [{"id": "q1", "text": "When does the pilot start?"}]}]}), encoding="utf-8")
        prov = SimProv(a.rate, a.scale)
        res = CN.make_notes(md, "m", "en", provider=prov)
    # before: one request after another, the fix as the full notes again
    before = sum(s for k, s in prov.log if k != "fix_add") + prov.old_fix
    wall, last = 0.0, 0.0       # after: the time with a request in flight (the code between them is not scaled)
    for s0, s1 in sorted(prov.spans):
        if s1 > last:
            wall += s1 - max(s0, last)
            last = s1
    wall /= a.scale
    print(json.dumps({"simulated": True, "minutes": a.minutes, "parts": res["parts"], "requests": prov.log,
                      "old_fix_s": round(prov.old_fix, 1), "before_serial_s": round(before, 1),
                      "after_wall_s": round(wall, 1)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
