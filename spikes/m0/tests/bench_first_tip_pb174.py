"""PB-174 bench: from the first speech to the first card, before and after the first-tip fix, on a synthetic call.

Not collected by the default suite (the file name does not start with test_): the four scenarios sleep about
nine minutes in total (pick one with -k). Run it from spikes/m0:

    python -m pytest tests/bench_first_tip_pb174.py -q -rP

Each scenario prints one row per mode with `speech_to_first_card_s` and `target_met` (30 s) from
latency_audit.first_tip, plus the context build time and the number of lines dropped as stale (historical_line).

Modes (the same committed code; the old behaviour is emulated in the bench, the product has no switch for it):
  main     the engine as on main: the call context starts only when the transcript file appears, and `lt search` and
           `lt digest` run one after the other
  early    the context starts with the engine (during the model load), the two lt runs still one after the other
  fixed    PB-174: the context starts with the engine and the two lt runs run at the same time

Everything is invented: Mike is the PM, the lt runs are a stand-in script that sleeps, the model is FakeProvider with a
fixed latency. The zero point (the first line's `src`) has a resolution of 1 s, so the numbers are good to about 1 s.
"""
import datetime as dt
import json
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path

import pytest

from livetips_m0 import context, latency_audit, live
from livetips_m0 import replay as replay_mod
from livetips_m0.providers import FakeProvider
from test_engine import CFG, responder

FAKE_LT = """import json, sys, time
time.sleep({search} if sys.argv[1] == "search" else {digest})
if sys.argv[1] == "digest":
    print("Emily asked when payment retries ship on the last call.")
else:
    print(json.dumps({{"hits": [{{"rel": "notes/retries.md", "preview": "Payment retries ship in 2.4."}}]}}))
"""
Q1 = "Mike, when do payment retries ship?"
Q2 = "Mike, and when does the CSV export ship?"
MODES = ("main", "early", "fixed")


def bench_responder(model, user):
    if "direct_question" in user or "your_turn" in user:      # no number: the number check has no fact book here
        csv = "CSV export" in user
        return json.dumps({"gist": "🎯 CSV export timing" if csv else "🎯 Payment retries timing", "level": "red",
                           "topic": "csv export" if csv else "payment retries",
                           "phrase": "Let me confirm the date with the team and send it to you today."})
    return responder(model, user)


class _Inline:
    """A stand-in for ThreadPoolExecutor that runs each call at submit: the two lt runs one after the other."""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def submit(self, fn, *a, **k):
        f = Future()
        f.set_result(fn(*a, **k))
        return f

    def shutdown(self, wait=True):
        pass


def run_call(tmp: Path, mode: str, *, load_s: float, search_s: float, digest_s: float, project: bool = True,
             questions=((1.0, Q1),), stale_s: float = None, model_s=(1.0, 2.0), max_s: float = None) -> dict:
    """One synthetic call through live.run. `questions`: (seconds after the transcript file appears, text), each a
    1 s line of the other side. Returns the first_tip summary, the context time and the stale drops."""
    assert mode in MODES
    tmp.mkdir(parents=True, exist_ok=True)
    md = tmp / "live-call.md"
    lt = tmp / "fake_lt.py"
    lt.write_text(FAKE_LT.format(search=search_s, digest=digest_s), encoding="utf-8")
    proj = tmp / "proj"
    (proj / "_notion").mkdir(parents=True, exist_ok=True)
    (proj / "_notion" / "current-state.md").write_text("Payment retries are planned for release 2.4.", encoding="utf-8")
    saved = (context.ThreadPoolExecutor, live._timed_context, replay_mod.Engine)
    if mode == "main":
        orig_timed = live._timed_context

        def late(cfg):                       # main: live.run called wait_for(md) and only then built the context
            while not md.exists():
                time.sleep(0.5)
            return orig_timed(cfg)
        live._timed_context = late
    if mode in ("main", "early"):
        context.ThreadPoolExecutor = _Inline
    if stale_s is not None:
        base = replay_mod.Engine

        class ScaledEngine(base):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.stale_s = stale_s
        replay_mod.Engine = ScaledEngine

    def recorder():
        time.sleep(load_s)                   # the model load: no transcript file yet
        part = tmp / "live-call.md.part"
        part.write_text("# Live transcript: live-call\n\n", encoding="utf-8")
        part.replace(md)
        t_file = time.monotonic()
        for after_s, text in questions:
            time.sleep(max(0.0, t_file + after_s - time.monotonic()))
            now = dt.datetime.now()
            start = now - dt.timedelta(seconds=1)
            with (tmp / "live-call.md.timing.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": start.strftime("%H:%M:%S"), "ch": "them",
                                    "seg_end": now.strftime("%H:%M:%S.%f")[:-3],
                                    "written": now.strftime("%H:%M:%S.%f")[:-3]}) + "\n")
            with md.open("a", encoding="utf-8") as f:
                f.write("[{}] Other (en): {}\n".format(start.strftime("%H:%M:%S"), text))

    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp / "spend.json")), name_aliases=["Mike"],
               call_context="When payment retries ship", lt_cmd=[sys.executable, str(lt)])
    if project:
        cfg["project_root"] = str(proj)
    if max_s is None:                         # live.run counts max_s from the engine ready, after the context
        max_s = load_s + max(q for q, _ in questions) + model_s[1] + 6
    th = threading.Thread(target=recorder)
    th.start()
    try:
        # idle_min 0 as in the app: the run ends at max_s, not after a quiet gap between the questions
        live.run(cfg, md, tmp / "out", idle_min=0, provider=FakeProvider(bench_responder, *model_s), max_s=max_s,
                 from_start=True)
    finally:
        th.join()
        context.ThreadPoolExecutor, live._timed_context, replay_mod.Engine = saved
    rows = [json.loads(x) for x in (tmp / "out" / "live-call.app.timing.jsonl").read_text(encoding="utf-8").splitlines()]
    ready = next(r for r in rows if r.get("outcome") == "engine_ready")
    card = next((r for r in rows if r.get("outcome") == "emitted"), None)
    ft = latency_audit.first_tip(rows)
    return {"mode": mode, "context_s": ready["context_s"], "context_wait_s": ready["context_wait_s"],
            "historical": sum(1 for r in rows if r.get("outcome") == "historical_line"),
            "first_card_line": card["line_id"] if card else None, "first_tip": ft, "rows": rows,
            "out": tmp / "out"}


def report(name: str, results) -> str:
    lines = ["PB-174 bench, " + name]

    def n(x):
        return "-" if x is None else "{:.1f}".format(x)
    for r in results:
        ft = r["first_tip"]
        lines.append("  {mode:<6} context_s={ctx:>5}  context_wait_s={wait:>5}  speech_to_engine_ready_s={rdy:>6}  "
                     "first_line_written_to_read_s={rd:>6}  speech_to_first_card_s={card:>6}  target_met={met}  "
                     "first_card_line={line}  historical_line={hist}".format(
                         mode=r["mode"], ctx=r["context_s"], wait=r["context_wait_s"],
                         rdy=n(ft["speech_to_engine_ready_s"]), rd=n(ft["first_line_written_to_read_s"]),
                         card=n(ft["speech_to_first_card_s"]), met=ft["target_met"], line=r["first_card_line"],
                         hist=r["historical"]))
    text = "\n".join(lines)
    print(text)
    return text


# The tester's call (04.12): model load 9 s. Stand-in lt search 15 s and lt digest 8 s (timeouts 25 s and 10 s), the
# default stale_after_s (20 s), a model answer of 2 s. Mike is asked by name 1 s after the transcript file appears,
# and again 30 s later, so a mode that drops the first question still shows when its first card came.
SCENARIOS = {
    "project_folder": dict(load_s=9.0, search_s=15.0, digest_s=8.0, questions=((1.0, Q1), (31.0, Q2))),
    # a 1 s model load: the early start alone saves little, the searches one after the other still age the question
    "project_folder_short_load": dict(load_s=1.0, search_s=15.0, digest_s=8.0, questions=((1.0, Q1), (31.0, Q2))),
    # a call without a project folder: no lt runs, the context is the PM's note only; PB-174 changes nothing here
    "no_project_folder": dict(load_s=9.0, search_s=15.0, digest_s=8.0, project=False, questions=((1.0, Q1),)),
    # small: a 3 s model load and two 1.5 s lt runs; the first line waits for the context in main only
    "small": dict(load_s=3.0, search_s=1.5, digest_s=1.5, questions=((1.0, Q1),)),
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_bench_first_tip(name, tmp_path):
    results = [run_call(tmp_path / m, m, **SCENARIOS[name]) for m in MODES]
    report(name, results)
    by = {r["mode"]: r for r in results}
    if name in ("project_folder", "project_folder_short_load"):
        assert by["main"]["historical"] >= 1, "main drops the first question as stale"
        assert by["fixed"]["first_card_line"] == 0 and by["fixed"]["first_tip"]["target_met"] is True
    if name == "no_project_folder":
        assert all(r["first_card_line"] == 0 for r in results)
