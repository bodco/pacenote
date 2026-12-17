"""PB-130 (Continue call): the first tips engine of a continued part reads the earlier parts as context only. The real
Engine with a fake model, through LiveRun(context_marker=n, context_prior=True): part 1 lines are in the history and in
the call picture's context, never in its NEW LINES, and nothing (tip, card, answer, search) starts from them; part 1's
cards, Sales tips, deal and picture are seeded from the call's tips file. A dead-engine restart keeps today's behavior."""
import json
import time

import pytest

from livetips_m0 import call_layout
from livetips_m0.live import LiveRun, marker_anchor
from livetips_m0.providers import FakeProvider
from livetips_m0.replay import build_engine
from livetips_m0.transcript import hms_to_s
from test_engine import CFG

ME = "Me"
PART1 = [("me" if i % 2 == 0 else "them", "14:30:%02d" % (i * 2), "part one line %d" % i) for i in range(20)]
PART1[11] = ("them", "14:30:22", "Olivia Brooks here: can you send us the rollout timeline?")
PART2 = [("me", "14:52:05", "we are back on"), ("them", "14:52:09", "good, let us go on"),
         ("me", "14:52:14", "the pricing page is next")]
RYAN = ("them", "14:52:30", "Ryan Hayes: what is the price for twenty seats?")


def _row(ch, t, text):
    return "[{}] {} ({}): {}".format(t, ME if ch == "me" else "Other", "en", text)


def _tip_reply(model, user):
    """Classify never asks for a tip, so a tip comes only from an ask of the call picture."""
    if "ROLE classify" in user:
        return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
    return json.dumps({"gist": "Answer the seat price", "level": "red", "phrase": "Twenty seats are on the price sheet.",
                       "topic": "price"})


class Call:
    def __init__(self, tmp_path, markers=1, part3=False):
        self.dir = tmp_path / "live" / "2026-11-26-weekly-sync"
        self.dir.mkdir(parents=True)
        self.md = self.dir / "2026-11-26-1430-weekly-sync.app.md"
        # the timing file the engine tails (LiveRun.t_tm); the recorder's own name drops ".md" (a separate finding)
        self.tm = call_layout.sidecar(str(self.md), ".timing.jsonl")
        self.tips = call_layout.sidecar_of(self.md, ".tips.jsonl")
        self.tm.parent.mkdir(parents=True, exist_ok=True)
        self.seq = 0
        self.md.write_text("# Live transcript: Weekly sync with Northwind\n\n- Start: 2026-11-26 14:30:00\n\n", encoding="utf-8")
        self.tm.write_text("", encoding="utf-8")
        for r in PART1:
            self.row(*r)
        self.translated(3, "part one line 2 (translated)")      # written at part 1's close, after its last row event
        self.append_md("\n--- end of recording 14:40:00 ---\n")
        if markers:
            self.marker(1, "14:52:00")

    def append_md(self, s):
        with self.md.open("a", encoding="utf-8") as f:
            f.write(s)

    def append_tm(self, d):
        with self.tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(d) + "\n")

    def row(self, ch, t, text, timing=True):
        self.seq += 1
        self.append_tm({"event": "row", "seq": self.seq, "t": t, "ch": ch, "text": text})
        self.append_md(_row(ch, t, text) + "\n")
        if timing:
            self.append_tm({"t": t, "ch": ch, "seg_end": t + ".500", "written": t + ".900", "seq": self.seq})
        return self.seq

    def translated(self, seq, text):
        self.append_tm({"event": "translated", "seq": seq, "t": "14:30:04", "ch": "me", "translated_from": "fr",
                        "original": "part one line 2", "text": text})

    def marker(self, n, t):
        self.append_md("\n--- call continued {} ---\n".format(t))
        self.append_tm({"event": "resumed", "n": n, "after_seq": self.seq, "t": t})

    def tip_lines(self):
        return [json.loads(l) for l in self.tips.read_text(encoding="utf-8").splitlines()] if self.tips.exists() else []


def _engine(call, tmp_path, **extra):
    # ask_ttl_s: a part 1 ask is still "fresh" for the picture, so only the PB-130 guard can stop it
    cfg = dict(CFG, situation=True, deep_lookup=True, hedge={"enabled": False}, tips_out=str(call.tips), ask_ttl_s=7200,
               budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), **extra)
    clock = {"t": hms_to_s("14:52:20")}
    eng, _ = build_engine(cfg, call.md, tmp_path / "out", lambda: clock["t"], FakeProvider(_tip_reply, 0.0, 0.0))
    started = []
    eng._maybe_situation = lambda *a, **k: None        # the test runs each call picture round itself
    eng._start_deep = lambda q, kind, **k: started.append((q, kind))
    eng._maybe_proactive = lambda q, who="": started.append((q, "proactive")) or False
    return eng, clock, cfg, started


def _step_until(lr, eng, n, limit=3.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        lr.step()
        if len(eng.history) >= n:
            break
        time.sleep(0.02)


def _wait(eng):
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)


def _part1_tips(call, extra=()):
    recs = [{"schema_version": 1, "engine": "app", "kind": "risk", "level": "info", "t": "14:31:00", "at": "14:31:00",
             "gist": "Risk: Northwind budget may slip"},
            {"schema_version": 1, "engine": "app", "kind": "situation", "t": "14:39:00", "at": "14:39:00", "topic": "Rollout",
             "asks": [{"type": "question", "t": "14:30:22", "what": "send the rollout timeline", "who": "Olivia Brooks"}]}]
    recs += list(extra)
    call.tips.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    return len(recs)


def test_context_prior_no_tips_on_part1(tmp_path):
    """T11 (AC8)."""
    call = Call(tmp_path)
    for r in PART2:
        call.row(*r)
    n0 = _part1_tips(call)
    eng, clock, cfg, started = _engine(call, tmp_path)
    lr = LiveRun(cfg, eng, call.md, from_start=False, context_marker=1, context_prior=True)
    _step_until(lr, eng, 23)
    assert [h.line_id for h in eng.history] == list(range(23))
    assert [h.text for h in eng.history[:20]] == [p[2] for p in PART1] and eng.sit_last_line == 19
    assert eng.situation.get("topic") == "Rollout" and "schema_version" not in eng.situation      # part 1's picture
    asked = []

    def ask(ctx, new):
        asked.append((ctx, new))
        return {"topic": "Rollout", "asks": [{"type": "question", "t": "14:30:22", "what": "send the rollout timeline",
                                               "who": "Olivia Brooks"},
                                              {"type": "question", "t": "14:30:22", "what": "the timeline please", "who": "Olivia Brooks"}],
                "risks": [{"what": "Northwind budget may slip", "t": "14:31:00", "who": "Olivia Brooks"},
                          {"what": "Northwind budget may slip"},
                          {"what": "Security review is late", "t": "14:30:30", "who": "Olivia Brooks"}]}
    eng._situation_ask = ask
    eng._situation_round()
    _wait(eng)
    ctx, new = asked[0]
    assert [h.line_id for h in new] == [20, 21, 22]
    assert ctx and all(h.line_id <= 19 for h in ctx)
    added = call.tip_lines()[n0:]
    assert added and {r["kind"] for r in added} == {"situation"}, added     # no tip, risk, conflict or "Done?" card
    assert not started                                                # no search, no proactive answer
    # a fresh question on a part 2 line gets exactly one tip
    s = call.row(*RYAN)
    _step_until(lr, eng, 24)
    clock["t"] = hms_to_s(RYAN[1]) + 2
    eng._situation_ask = lambda ctx, new: {"topic": "Price", "asks": [{"type": "question", "t": RYAN[1],
                                                                        "what": "price for twenty seats", "who": "Ryan Hayes"}]}
    eng._situation_round()
    _wait(eng)
    tips = [r for r in call.tip_lines()[n0:] if r.get("kind") == "tip"]
    outcomes = [json.loads(l) for l in eng.out_timing.path.read_text(encoding="utf-8").splitlines()] if eng.out_timing.path.exists() else []
    assert len({t["uid"] for t in tips}) == 1 and tips[0]["src"] == RYAN[1], (   # a streamed head and the full tip share a uid
        tips, [(o.get("line_id"), o.get("route"), o.get("outcome")) for o in outcomes])
    assert eng.history[-1].seq == s


def test_deal_record_of_a_call_without_pm_fixes_has_no_pm_fixed(tmp_path):
    """Review r8 (AC15): a normal Sales call's deal record is written as before PB-130 (no pm_fixed key); a fix adds it."""
    call = Call(tmp_path)
    eng, *_ = _engine(call, tmp_path, sales={"enabled": True}, planned_min=30)
    assert "pm_fixed" not in eng.sales.item()
    key = eng.sales.spec["criteria"][0]["key"]
    eng.sales.restore(dict(eng.sales.item(), pm_fixed=[key]))
    assert eng.sales.item().get("pm_fixed") == [key]


def test_context_prior_sales_and_situation_seeded(tmp_path):
    """T11b (AC8): part 1's Sales tips do not fire again, the deal and the PM's fix are kept, PREVIOUS STATE is part 1's
    picture; a criterion first reached in part 2 still fires once."""
    call = Call(tmp_path)
    for r in PART2:
        call.row(*r)
    eng, clock, cfg, started = _engine(call, tmp_path, sales={"enabled": True}, planned_min=30)
    keys = [c["key"] for c in eng.sales.spec["criteria"] if c["key"] != "next_step"]
    assert len(keys) >= 3
    first, second, fixed = keys[0], keys[1], keys[2]
    deal = dict(eng.sales.item(), schema_version=1, engine="app", t="14:39:00", at="14:39:00")
    for c in deal["criteria"]:
        if c["key"] == fixed:
            c.update(state="known", what="set by the PM")
    deal.update(objections=[{"what": "Too expensive for us", "answer": "", "t": "14:35:00"}],
                stakeholders=[{"name": "Emily Carter", "role": "decider", "stance": "for", "quote": "", "t": "14:36:00"}],
                pm_fixed=[fixed])
    n0 = _part1_tips(call, [
        {"kind": "tip", "sales": "objection", "uid": "sales-objection-Too expensive for us", "gist": "Too expensive for us"},
        {"kind": "tip", "sales": "qualify", "uid": "sales-qualify-" + first, "gist": "Not clear yet", "t": "14:35:00"}, deal])
    eng.prior_seconds = 1200.0                     # part 1's recorded time: 40 % of 30 min is passed (live.run sets it
    lr = LiveRun(cfg, eng, call.md, from_start=False, context_marker=1, context_prior=True)   # before LiveRun too)
    clock["t"] = hms_to_s("14:52:20")
    eng.t_started = clock["t"]
    _step_until(lr, eng, 23)
    assert (eng.sales.q_last, eng.sales.q_window) == (960.0, 2)     # 1200 s - 4 min; past 25 and 50 % of 30 min
    seen = []

    def ask(ctx, new):
        seen.append(eng._situation_user(ctx, new))
        return {"topic": "Pricing", "objections": [{"what": "Too expensive for us", "t": "14:52:09"}],
                "deal": [{"criterion": fixed, "state": "unknown", "what": "the model moved it"}],
                "stakeholders": [{"name": "Emily Carter", "role": "decider"}]}
    eng._situation_ask = ask
    eng._situation_round()
    _wait(eng)
    assert "PREVIOUS STATE: {\"topic\": \"Rollout\"" in seen[0] and "schema_version" not in seen[0].split("\n")[0]
    added = call.tip_lines()[n0:]
    sales = [r for r in added if r.get("sales")]
    assert not [r for r in sales if r["uid"] in ("sales-objection-Too expensive for us", "sales-qualify-" + first)], sales
    deal2 = [r for r in added if r.get("kind") == "deal"][0]
    crit = {c["key"]: c for c in deal2["criteria"]}
    assert crit[fixed]["state"] == "known"                                         # the PM's fix holds
    assert deal2["objections"][0]["what"] == "Too expensive for us" and deal2["stakeholders"][0]["name"] == "Emily Carter"
    # main's PB-114 pace holds across the continue: part 1's reminder came 4 min before its end (16 min into the call,
    # past the 25 and 50 % windows), so part 2's first round at 20 min is inside its 5 min gap and those windows are
    # used up: no qualify reminder now (before this seed every Continue fired the used windows again at once)
    assert not [r for r in sales if r.get("sales") == "qualify"], sales
    # part 2 makes the first criterion known; once the gap passed, the client on the next criterion's topic gets it once
    eng.sales.deal[first]["state"] = "known"
    before = len(call.tip_lines())
    clock["t"] = hms_to_s("14:53:30")
    call.row("them", "14:53:00", "we have the budget for it")
    _step_until(lr, eng, 24)
    # main's PB-114: a qualify reminder needs the client near the criterion's topic (or a pause or a time window)
    eng._situation_ask = lambda ctx, new: {"topic": "Pricing", "deal": [{"criterion": first, "state": "known"}],
                                           "adjacent": [second]}
    eng._situation_round()
    _wait(eng)
    q = [r for r in call.tip_lines()[before:] if r.get("sales") == "qualify"]
    assert [r["uid"] for r in q] == ["sales-qualify-" + second], q


def test_dead_engine_restart_gets_no_context(tmp_path):
    """T11b/T12: without context_prior and the marker flag the tracker is fresh and the history empty (today)."""
    call = Call(tmp_path)
    for r in PART2:
        call.row(*r)
    _part1_tips(call)
    eng, clock, cfg, started = _engine(call, tmp_path, sales={"enabled": True}, planned_min=30)
    lr = LiveRun(cfg, eng, call.md, from_start=False)
    for _ in range(3):
        lr.step()
    assert eng.history == [] and eng.context_until == -1 and eng.situation in ({}, None) and not eng.sales.fired
    assert lr.t_md.pos == call.md.stat().st_size and lr.t_tm.pos == call.tm.stat().st_size


def test_marker_boundary_reads_rows_written_before_attach_and_waits_for_its_marker(tmp_path):
    """T12 (AC8): a part 2 row written after the marker but before the engine attached is live with its own seq; part 1
    rows and the part 1 translated event are not; part 3 needs marker 2 and waits until it is there."""
    call = Call(tmp_path)
    s1 = call.row(*PART2[0])
    eng, clock, cfg, started = _engine(call, tmp_path)
    lr = LiveRun(cfg, eng, call.md, from_start=False, context_marker=1, context_prior=False)
    _step_until(lr, eng, 1)
    assert [h.text for h in eng.history] == [PART2[0][2]] and eng.history[0].seq == s1 == 21
    assert not [h for h in eng.history if h.text.startswith("part one")]
    # part 3: the engine for marker 2 waits; nothing is live until marker 2 and its event are there
    eng3, _, cfg3, _ = _engine(call, tmp_path)
    lr3 = LiveRun(cfg3, eng3, call.md, from_start=False, context_marker=2, context_prior=True)
    call.row(*PART2[1])
    for _ in range(5):
        lr3.step()
    assert eng3.history == [] and lr3.anchor_wait == 2
    call.append_md("\n--- end of recording 15:00:00 ---\n")
    call.marker(2, "15:10:00")
    s3 = call.row("me", "15:10:05", "part three starts")
    _step_until(lr3, eng3, 23)
    assert [h.line_id for h in eng3.history][-1] == 22 and eng3.context_until == 21
    assert eng3.history[-1].text == "part three starts" and eng3.history[-1].seq == s3
    assert [h.text for h in eng3.history[20:22]] == [PART2[0][2], PART2[1][2]]       # part 2 is context too


def test_marker_anchor_never_takes_an_earlier_marker(tmp_path):
    call = Call(tmp_path)
    assert marker_anchor(call.md, call.tm, 2, ME) is None
    a = marker_anchor(call.md, call.tm, 1, ME)
    assert len(a["rows"]) == 20 and a["seqs"] == list(range(1, 21)) and a["tm_pos"] == call.tm.stat().st_size
    # the transcript marker is there but the timing file still lacks its event: wait
    call.append_md("\n--- call continued 15:10:00 ---\n")
    assert marker_anchor(call.md, call.tm, 2, ME) is None
    # no timing file at the engine's path: the transcript marker alone is the boundary
    call.tm.unlink()
    b = marker_anchor(call.md, call.tm, 1, ME)
    assert b["tm_pos"] == 0 and b["seqs"] == [] and len(b["rows"]) == 20


def test_context_time_span_past_midnight(tmp_path):
    """Review (non-blocking): the earlier parts' span is first to last line in call order, so a part 2 risk said after
    midnight is not taken for a part 1 one, and a span that itself crosses midnight wraps."""
    call = Call(tmp_path)
    eng, clock, cfg, started = _engine(call, tmp_path)
    eng.context_first_t, eng.context_last_t = "22:30:00", "23:50:00"
    assert eng._in_context_time("23:10:00") and not eng._in_context_time("00:10:00")
    assert not eng._in_context_time("23:55:00")
    eng._risk_cards({"risks": [{"what": "Security review is late", "t": "00:10:00", "who": "Olivia Brooks"}]})
    assert "security review is late" in eng.risks_shown
    eng.context_first_t, eng.context_last_t = "23:30:00", "00:20:00"
    assert eng._in_context_time("23:45:00") and eng._in_context_time("00:05:00")
    assert not eng._in_context_time("00:30:00")
    eng.context_first_t = eng.context_last_t = ""
    assert not eng._in_context_time("14:30:00")                    # a normal call has no context span
