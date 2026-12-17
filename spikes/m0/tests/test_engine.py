import json
import time

from conftest import FIX
from livetips_m0.providers import FakeProvider, gist_closed

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Alex"], "langs": ["en"], "tips_lang": "en",
       "active_rate_seconds": 45, "periodic_classify_s": 999,
       # The original routing (questions to the PM by name, turn tips); the 2026-10-23 defaults are tested below.
       "answer_any": False, "turn_tips": True, "speech_card": False, "situation": False, "proactive": True, "red_burst_s": 0, "phrase_repeat_min": 1.1,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}


def responder(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "add_fact", "topic": "release date", "reason": "fact"})
    if "pm_commitment" in user:
        return 'not json at all'
    if "new_requirement" in user:
        return json.dumps({"gist": "🔴 New requirement", "level": "red", "phrase": "Good idea. I will write it down.", "topic": "csv download"})
    if "your_turn" in user or "direct_question" in user:
        return json.dumps({"gist": "🎯 Payment retries status", "level": "red", "phrase": "Retries ship in 2.4.", "topic": "payment retries", "fact_ids": ["F1"]})
    return json.dumps({"skip": True, "reason": "nothing"})


SPEED = 40       # call seconds per second of the fake model's latency (the old replay ran 40x wall time)


def run(tmp_path, cfg=CFG, prov=None):
    """The demo call through the engine on an injected call clock (PB-43, like PB-5's golden harness): each line
    arrives at its `written` time, the fake model's latency moves the call clock instead of sleeping, and the work a
    line starts runs in order before the next line. A loaded machine no longer ages lines or spreads the tips."""
    from types import SimpleNamespace
    from unittest.mock import patch
    import livetips_m0.engine as engine_mod
    import livetips_m0.providers as providers_mod
    from golden_harness import DeferredPool, _deferred_threading
    from livetips_m0.replay import build_engine, select_lines
    from livetips_m0.transcript import load_call
    # hedging waits on wall time for a second request; it is not what these tests check
    cfg = dict(cfg, hedge={"enabled": False}, budget=dict(cfg["budget"], ledger=str(tmp_path / "spend.json")))
    prov = prov or FakeProvider(responder, ttft=0.01, total=0.02)
    lines, t0 = select_lines(load_call(FIX / "demo-call.md", cfg["me_label"]))
    clock = {"t": t0}

    def wait(s):
        clock["t"] += s * SPEED
    pool = DeferredPool()
    with patch.object(providers_mod, "time", SimpleNamespace(monotonic=lambda: clock["t"], sleep=wait)), \
            patch.object(engine_mod, "threading", _deferred_threading(pool)):
        eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "out", lambda: clock["t"], prov)
        eng.pool.shutdown(wait=False)
        eng.pool = pool
        pool.run_all()
        for ln in lines:
            clock["t"] = max(clock["t"], ln.written)
            eng.on_line(ln)
            pool.run_all()
        eng.drain(1)
    tf = tmp_path / "out" / "demo-call.app.timing.jsonl"
    timing = [json.loads(l) for l in tf.read_text(encoding="utf-8").splitlines()] if tf.exists() else []
    tips = [json.loads(l) for l in (tmp_path / "out" / "demo-call.app.tips.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (tmp_path / "out" / "demo-call.app.tips.jsonl").exists() else []
    return eng, timing, tips, prov


def test_direct_route_emits_red_without_classify(tmp_path):
    eng, timing, tips, prov = run(tmp_path)
    red = [t for t in tips if t["level"] == "red"]
    assert {t["src"] for t in red} == {"10:00:12", "10:00:24"}
    span = next(s for s in timing if s["src"] == "10:00:12")
    assert span["route"] == "direct" and "classify_ms" not in span and span["outcome"] == "emitted"
    assert span["e2e_s"] > 0


def test_invalid_model_output_is_not_shown(tmp_path):
    eng, timing, tips, prov = run(tmp_path)
    span = next(s for s in timing if s["src"] == "10:00:31")
    assert span["outcome"] == "tip_invalid"
    assert all(t["src"] != "10:00:31" for t in tips)


def test_classified_question_goes_to_tip(tmp_path):
    eng, timing, tips, prov = run(tmp_path)
    spans = [s for s in timing if s["src"] == "10:00:47"]
    cls = next(s for s in spans if "classify" in s)
    assert cls["route"] in ("classify", "parallel") and cls["classify"]["need_tip"] is True
    tip = [s for s in spans if str(s.get("outcome", "")).startswith(("skip", "emitted", "diet_", "stale_", "classify_vetoed"))]
    assert tip, spans


def test_tip_items_match_window_schema(tmp_path):
    import jsonschema
    from livetips_m0.rules import Rules
    eng, timing, tips, prov = run(tmp_path)
    v = jsonschema.Draft202012Validator(Rules().tip_schema)
    for t in tips:
        assert not list(v.iter_errors(t)), t
    assert any(t.get("uid") for t in tips)


def test_budget_hard_stop(tmp_path):
    cfg = dict(CFG, budget=dict(CFG["budget"], call_hard_usd=0.0))
    eng, timing, tips, prov = run(tmp_path, cfg)
    assert prov.calls == [] and tips == []


def test_diet_rate_blocks_second_orange(tmp_path):
    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "add_fact", "topic": "x"})
        return json.dumps({"gist": "🟠 Add a fact " + str(time.monotonic()), "level": "orange", "topic": "topic " + str(time.monotonic())})
    # PB-43: on the injected call clock the oranges are seconds apart, so the usual 45 s rate window holds
    # (PB-37 had raised it to an hour while the replay clock ran 40x wall time)
    cfg = dict(CFG, direct_route=False, periodic_classify_s=0)
    eng, timing, tips, prov = run(tmp_path, cfg, FakeProvider(resp, 0.0, 0.0))
    assert len([t for t in tips if t.get("level") == "orange" and not t.get("partial")]) == 1
    assert any(s.get("outcome") in ("diet_rate", "diet_pm_speaking") for s in timing)


def test_gist_closed_streaming():
    assert not gist_closed('{"gist": "🔴 New req')
    assert gist_closed('{"gist": "🔴 New \\"req\\"", "lev')


def test_speaker_names_from_speakers_json(tmp_path):
    from livetips_m0.engine import SpeakerNames
    from livetips_m0.transcript import parse_line
    p = tmp_path / "call.speakers.json"
    p.write_text(json.dumps({"clusters": {"S2": {"name": "Emily Carter"}, "S3": {}},
                             "merged": {"S4": "S2"}, "overrides": {"10:00:09": "S2"}}), encoding="utf-8")
    sp = SpeakerNames(p)
    named = parse_line("[10:00:05] Other [S4] (en): Can we ship on Friday?", 1, "Me")
    unnamed = parse_line("[10:00:07] Other [S3] (en): And the price?", 2, "Me")
    fixed = parse_line("[10:00:09] Other [S3] (en): Thanks.", 3, "Me")
    me = parse_line("[10:00:08] Me (en): Yes, on Friday.", 4, "Me")
    assert sp.who(named) == "Emily Carter"
    assert sp.who(unnamed) == "Other [S3]"
    assert sp.who(fixed) == "Emily Carter"
    assert sp.who(me) == "Me"
    assert SpeakerNames(None).who(unnamed) == "Other [S3]"


def test_hedged_provider_second_request_wins_when_first_is_slow():
    from livetips_m0.providers import Completion, HedgedProvider, Provider

    class Slow(Provider):
        def __init__(self):
            self.n = 0

        def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
            self.n += 1
            slow = self.n == 1
            c = Completion(model=model, t_start=time.monotonic())
            time.sleep(0.6 if slow else 0.05)
            c.t_first_token = c.t_done = time.monotonic()
            c.text = "slow" if slow else "fast"
            c.input_tokens, c.output_tokens = 10, 2
            return c

    extra = []
    hp = HedgedProvider(Slow(), {"m": 0.15}, on_extra=extra.append)
    c = hp.complete(model="m", system=[], user="u", max_tokens=10, cache_ttl=None)
    assert c.text == "fast" and c.hedge == "hedge"
    end = time.time() + 10                      # wait for the slow request, not a fixed 0.7 s (full-suite load)
    while not extra and time.time() < end:
        time.sleep(0.01)
    assert [x.text for x in extra] == ["slow"]
    assert hp.stats == {"calls": 1, "hedged": 1, "hedge_won": 1}
    # fast enough: one request, no hedge
    hp2 = HedgedProvider(Slow(), {"m": 2.0})
    c2 = hp2.complete(model="m", system=[], user="u", max_tokens=10, cache_ttl=None)
    assert c2.text == "slow" and c2.hedge is None and hp2.stats["hedged"] == 0


def test_hedged_provider_retries_a_fast_failure():
    from livetips_m0.providers import Completion, HedgedProvider, Provider

    class Flaky(Provider):
        def __init__(self):
            self.n = 0

        def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
            self.n += 1
            c = Completion(model=model, t_start=time.monotonic(), t_done=time.monotonic())
            if self.n == 1:
                c.error = "OverloadedError: 529"
            else:
                c.text, c.t_first_token = "ok", time.monotonic()
            return c

    c = HedgedProvider(Flaky(), {"m": 1.0}).complete(model="m", system=[], user="u", max_tokens=10, cache_ttl=None)
    assert c.text == "ok" and c.error is None and c.hedge == "hedge"


def test_streamed_gist_then_full_tip_with_same_uid(tmp_path):
    eng, timing, tips, prov = run(tmp_path)
    parts = [t for t in tips if t.get("partial")]
    assert parts, "the gist is shown before the full tip"
    for p in parts:
        full = [t for t in tips if t.get("uid") == p["uid"] and not t.get("partial")]
        retracted = [t for t in tips if t.get("kind") == "retract" and t.get("uid") == p["uid"]]
        assert full or retracted
        if full:
            assert full[0]["gist"] == p["gist"]
    span = next(s for s in timing if s["src"] == "10:00:12")
    assert span.get("e2e_shown_s") is not None and span["e2e_shown_s"] <= span["e2e_s"]


def test_replay_helper_ignores_a_slow_machine(tmp_path, monkeypatch):
    """PB-43: a loaded machine (here 0.3 s of wall time per line, 12 s of call time at the old 40x replay) aged the
    lines past stale_after_s and the streamed gist and the diet tests failed. On the call clock nothing changes."""
    from livetips_m0.engine import Engine

    def seen(timing, tips):
        return ([(s.get("src"), s.get("outcome"), s.get("e2e_s"), s.get("e2e_shown_s")) for s in timing],
                [(t.get("src"), t.get("level"), t.get("partial"), t.get("kind")) for t in tips])
    _, timing, tips, _ = run(tmp_path / "fast")
    on_line = Engine.on_line

    def slow(self, line):
        time.sleep(0.3)
        return on_line(self, line)
    monkeypatch.setattr(Engine, "on_line", slow)
    _, timing2, tips2, _ = run(tmp_path / "slow")
    assert any(t.get("partial") for t in tips2)
    assert seen(timing2, tips2) == seen(timing, tips)


def test_replay_writes_its_files_and_starts_clean(tmp_path):
    """PB-43: run() above no longer goes through replay(); this keeps the wall-time replay itself covered, with no
    timing assertions: the run and summary files are written and a folder used before starts clean."""
    from livetips_m0.replay import replay, select_lines
    from livetips_m0.transcript import load_call
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")))
    lines, _ = select_lines(load_call(FIX / "demo-call.md", cfg["me_label"]))
    out = tmp_path / "out"
    out.mkdir()
    for kind in ("tips", "timing"):
        (out / ("demo-call.app." + kind + ".jsonl")).write_text('{"left": "from an older run"}\n', encoding="utf-8")
    eng = replay(cfg, FIX / "demo-call.md", out, speed=10000, provider=FakeProvider(responder, 0.0, 0.0), verbose=False)
    summary = json.loads((out / "demo-call.app.summary.json").read_text(encoding="utf-8"))
    assert summary["lines"] == len(lines) and summary["tips"] == len(eng.tips)
    assert json.loads((out / "demo-call.app.run.json").read_text(encoding="utf-8"))["lines"] == len(lines)
    for kind in ("tips", "timing"):
        assert "from an older run" not in (out / ("demo-call.app." + kind + ".jsonl")).read_text(encoding="utf-8")


def test_partial_head_needs_gist_level_and_topic():
    from livetips_m0.engine import partial_head
    assert partial_head('{"gist": "🟠 Додай: ціна", "level": "orange"') is None
    assert partial_head('{"gist": "🟠 Додай: ціна", "level": "orange", "topic": "ціна"')["topic"] == "ціна"
    assert partial_head('{"gist": "🔴 Тебе питають", "level": "red"')["level"] == "red"
    assert partial_head('{"skip": true, "reason": "x"}') is None


def test_interview_switches_off_project_triggers():
    from livetips_m0.prompt import disabled_triggers, render_rules
    from livetips_m0.rules import Rules
    off = disabled_triggers({"call_type": "interview", "hiring_role": "observer"})
    assert {"new_requirement", "pm_commitment", "your_turn"} <= off
    assert "pm_factual_error" in disabled_triggers({"audience": "team"})
    assert disabled_triggers({"audience": "client", "turn_tips": True, "proactive": True}) == set()
    assert {"add_fact", "fix_owner_date"} <= disabled_triggers({"audience": "client", "turn_tips": True})
    assert disabled_triggers({"audience": "client"}) == {"your_turn", "add_fact", "fix_owner_date"}   # defaults: no turn tips, no proactive
    txt = render_rules(Rules(), meta={"call_type": "interview", "hiring_role": "coach", "turn_tips": True})
    assert "new_requirement" not in txt and "your_turn" in txt


def test_stale_question_after_pm_answered(tmp_path):
    from livetips_m0.replay import build_engine
    from livetips_m0.transcript import parse_line
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: 0.0, FakeProvider(responder))
    q = parse_line("[10:00:00] Other (en): Alex, when is the release?", 1, "Me")
    eng.history.append(q)
    assert eng.stale(q, "direct_question") is None
    eng.history.append(parse_line("[10:00:04] Me (en): The release is on Friday, after the QA round.", 2, "Me"))
    eng.history.append(parse_line("[10:00:09] Me (en): We also fixed the login issue yesterday.", 3, "Me"))
    assert eng.stale(q, "direct_question") == "pm_answered"
    assert eng.stale(q, "add_fact", {"topic": "release", "phrase": "Friday", "items": ["QA round 2 days"]}) is None
    eng.history.append(parse_line("[10:00:12] Other (en): So Friday, with 2 days of QA.", 4, "Me"))
    assert eng.stale(q, "add_fact", {"topic": "release", "phrase": "2 days", "items": []}) == "numbers_already_said"


def test_invented_numbers_are_dropped(tmp_path):
    from livetips_m0.replay import build_engine
    from livetips_m0.transcript import parse_line
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: 0.0, FakeProvider(responder))
    ln = parse_line("[10:00:00] Other (en): We shipped 14 fixes this week.", 1, "Me")
    eng.history.append(ln)
    obj = eng.validate_facts({"gist": "x", "items": ["14 fixes shipped", "Budget left 4200 USD"], "phrase": "We shipped 14 fixes."}, ln)
    assert obj["items"] == ["14 fixes shipped"] and obj["_dropped_items"] == 1 and "_unseen_number_in_phrase" not in obj
    obj = eng.validate_facts({"gist": "x", "items": [], "phrase": "The estimate is 37 hours."}, ln)
    assert obj.get("_unseen_number_in_phrase") is True


# ---------- meeting concept in code (2026-10-23) ----------
def _meeting_engine(tmp_path, resp, **extra):
    from livetips_m0.replay import build_engine
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), **extra)
    clock = {"t": 36000.0}
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: clock["t"], FakeProvider(resp, 0.0, 0.0))
    return eng, clock


def _feed(eng, clock, raw, n, at):
    from livetips_m0.transcript import parse_line
    clock["t"] = at
    eng.on_line(parse_line(raw, n, "Me"))
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)


def _out(tmp_path):
    def rd(name):
        p = tmp_path / "o" / ("demo-call.app." + name + ".jsonl")
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    return rd("tips"), rd("timing")


def _no_tip_classify(model, user):
    return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})


def test_observer_question_tip_is_orange_rate_exempt_and_nothing_after(tmp_path):
    n = {"i": 0}

    def resp(model, user):
        if "ROLE classify" in user:
            return _no_tip_classify(model, user)
        n["i"] += 1
        if "role observer: the other side asked" in user:
            return json.dumps({"gist": "🟠 Question {}".format(n["i"]), "level": "red", "topic": "question {}".format(n["i"]),
                               "phrase": "A strong answer names the tool, the role and the result."})
        return json.dumps({"gist": "🟠 Add fact", "level": "orange", "topic": "fact"})
    eng, clock = _meeting_engine(tmp_path, resp)
    assert eng.set_meeting({"call_type": "interview", "hiring_role": "observer"})     # window menu change
    _feed(eng, clock, "[10:00:00] Other [S1] (en): How do you design API tests?", 1, 36001)
    _feed(eng, clock, "[10:00:05] Other [S1] (en): And what about flaky tests?", 2, 36006)
    _feed(eng, clock, "[10:00:10] Other [S1] (en): How do you report bugs?", 3, 36011)
    _feed(eng, clock, "[10:00:15] Other [S2] (en): I usually start with the contract and then add negative cases, by Friday.", 4, 36016)
    _feed(eng, clock, "[10:00:20] Other [S1] (en): Alex, do you have questions?", 5, 36021)
    tips, timing = _out(tmp_path)
    full = [t for t in tips if not t.get("partial") and t.get("kind") == "tip"]
    assert [t["level"] for t in full] == ["orange", "orange"]               # forced orange, 2 per minute
    assert any(s.get("outcome") == "diet_meeting_rate" and s["src"] == "10:00:10" for s in timing)
    assert not any(s["src"] in ("10:00:15", "10:00:20") and s.get("route") for s in timing)   # nothing after the answer
    assert all("role observer: the other side asked" in c["user"] for c in eng.provider.inner.calls if "ROLE tip" in c["user"])


def test_observer_blocks_model_tips_without_meeting_route(tmp_path):
    eng, clock = _meeting_engine(tmp_path, responder, call_type="interview", hiring_role="observer")
    assert eng.meeting_block({"gist": "🟠 Add fact", "level": "orange", "topic": "x"}, "add_fact", {}) == "role_observer"
    assert eng.meeting_block({"gist": "🟠 Q", "level": "orange", "topic": "x"}, "direct_question", {"meeting": "observer_question"}) is None


def test_interviewer_one_clarify_per_long_answer_without_rate(tmp_path):
    def resp(model, user):
        if "ROLE classify" in user:
            return _no_tip_classify(model, user)
        if "role interviewer: the other person" in user:
            return json.dumps({"gist": "🟠 Уточни: own role " + str(len(user)), "level": "orange", "topic": "clarify " + str(len(user)),
                               "phrase": "What exactly was your part?"})
        return json.dumps({"skip": True, "reason": "x"})
    eng, clock = _meeting_engine(tmp_path, resp, call_type="interview", hiring_role="interviewer")
    long_a = " ".join(["we built the service together with the team and it worked well"] * 2)    # 24 words
    _feed(eng, clock, "[10:00:00] Me (en): Can you describe your last project?", 1, 36001)
    _feed(eng, clock, "[10:00:05] Other (en): " + long_a, 2, 36006)
    _feed(eng, clock, "[10:00:15] Other (en): " + long_a, 3, 36016)          # 48 words: clarify
    _feed(eng, clock, "[10:00:25] Other (en): " + long_a, 4, 36026)          # same answer: no second one
    _feed(eng, clock, "[10:00:30] Me (en): How did you test it?", 5, 36031)
    _feed(eng, clock, "[10:00:35] Other (en): " + long_a + " " + long_a, 6, 36036)   # 10 s later, no rate limit
    tips, timing = _out(tmp_path)
    full = [t for t in tips if not t.get("partial") and t.get("kind") == "tip"]
    assert [t["src"] for t in full] == ["10:00:15", "10:00:35"]
    assert all(t["gist"].startswith("🟠 Уточни") for t in full)


def test_coach_question_red_and_money_without_numbers(tmp_path):
    def resp(model, user):
        if "ROLE classify" in user:
            return _no_tip_classify(model, user)
        if "money, dates or scope" in user:
            return json.dumps({"gist": "🔴 Без цифр зараз", "level": "orange", "topic": "salary",
                               "phrase": "I would like to understand the scope first."})
        if "role coach: the PM is being asked" in user:
            return json.dumps({"gist": "🔴 Hard project story", "level": "orange", "topic": "hard project"})
        return json.dumps({"skip": True, "reason": "x"})
    eng, clock = _meeting_engine(tmp_path, resp, call_type="interview", hiring_role="coach")
    _feed(eng, clock, "[10:00:00] Other (en): What salary do you expect", 1, 36001)
    _feed(eng, clock, "[10:00:05] Other (en): Tell me about a hard project?", 2, 36006)
    _feed(eng, clock, "[10:00:10] Other (uk): Яка ваша дата старту і ставка?", 3, 36011)
    tips, timing = _out(tmp_path)
    full = [t for t in tips if not t.get("partial") and t.get("kind") == "tip"]
    assert {t["src"]: t["level"] for t in full} == {"10:00:00": "red", "10:00:05": "red"}   # 3rd: red_repeat of the money gist
    assert next(s for s in timing if s["src"] == "10:00:10")["meeting"] == "coach_money"
    from livetips_m0.transcript import parse_line
    ln = parse_line("[10:00:20] Other (uk): Ми цінуємо командну роботу.", 9, "Me")
    assert eng.meeting_hint(ln, eng.detector.detect(ln), 36021) is None


def test_team_audience_drops_info_and_caps_tips_per_hour(tmp_path):
    eng, clock = _meeting_engine(tmp_path, responder, audience="team")
    assert eng._diet({"gist": "🟢 x", "level": "info", "topic": "x"}, 40000) == "team_info"
    for i in range(12):
        eng.tips.append({"uid": "u%d" % i, "level": "orange", "topic": "t%d" % i, "_at": 38000 + i})
    assert eng._diet({"gist": "🟠 y", "level": "orange", "topic": "new topic"}, 40000) == "team_hour_cap"
    assert eng._diet({"gist": "🔴 z", "level": "red", "topic": "red one"}, 40000) is None
    assert eng._diet({"gist": "🟠 y", "level": "orange", "topic": "new topic"}, 38000 + 3700) is None   # an hour later
    eng.set_meeting({"audience": "client"})
    assert eng._diet({"gist": "🟢 x", "level": "info", "topic": "info topic"}, 40000) is None


def test_client_header_restricted_numbers_line_and_meeting_switch(tmp_path):
    eng, clock = _meeting_engine(tmp_path, responder)
    head = lambda: eng.prompt.blocks[1]["text"].split("BRIEF:")[0]
    assert "never stated" not in head() and "role observer" not in head()            # default unchanged
    eng.set_meeting({"audience": "client"})
    assert "restricted internal facts may shape a tip, but numbers from them are never stated" in head()
    eng.set_meeting({"call_type": "interview", "hiring_role": "observer"})
    assert "role observer" in head()
    eng.set_meeting({"call_type": "auto"})                  # hiring_role stays in meta; the note must go
    assert "role observer" not in head()
    from livetips_m0.transcript import parse_line
    ln = parse_line("[10:00:00] Other (en): How do you design API tests?", 1, "Me")
    assert eng.meeting_hint(ln, eng.detector.detect(ln), 36001) is None


def test_presentation_blocks_pacing_and_routes_qa_question(tmp_path):
    from livetips_m0.transcript import parse_line
    eng, clock = _meeting_engine(tmp_path, responder, call_type="presentation")
    pacing = {"gist": "🟠 5 minutes left, skip slides", "level": "orange", "topic": "time"}
    assert eng.meeting_block(pacing, "add_fact", {}) == "presentation_timing"
    assert eng.meeting_block({"gist": "🟠 Price 120", "level": "orange", "topic": "price"}, "add_fact", {}) is None
    for i in range(10):                                      # the PM presents for 100 s
        eng.history.append(parse_line("[10:0{}:{}0] Me (en): {}".format(i // 6, i % 6, "slide text " * 20), i + 1, "Me"))
    q = parse_line("[10:01:45] Other (en): How does the pricing work?", 20, "Me")
    assert eng.meeting_hint(q, eng.detector.detect(q), 36105) is None                # still presenting
    for i, t in enumerate(["10:02:00", "10:02:15", "10:02:30", "10:02:45"]):
        eng.history.append(parse_line("[{}] Other (en): {}".format(t, "a long audience remark " * 8), 30 + i, "Me"))
    q2 = parse_line("[10:02:50] Other (en): How does the pricing work?", 40, "Me")
    eng.history.append(q2)
    mh = eng.meeting_hint(q2, eng.detector.detect(q2), 36170)
    assert mh and mh["kind"] == "presentation_qa" and mh["trigger"] == "direct_question"
    eng.set_meeting({"call_type": "auto"})
    assert eng.meeting_block(pacing, "add_fact", {}) is None
    assert eng.meeting_hint(q2, eng.detector.detect(q2), 36170) is None



def test_answer_any_routes_a_question_to_someone_else(tmp_path):
    """2026-10-23 PM sync: a question to another person may be one the PM answers or adds to."""
    from livetips_m0.engine import Engine
    from livetips_m0.prompt import PromptBuilder, ADDRESS_ANY
    from livetips_m0.rules import Rules
    from livetips_m0.providers import FakeProvider
    from livetips_m0.transcript import Line
    rules = Rules()
    cfg = dict(CFG, answer_any=True, turn_tips=False, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    meta = {"title": "t", "answer_any": True, "name_aliases": ["Alex"], "langs": ["en"]}
    pb = PromptBuilder(rules, meta)
    assert ADDRESS_ANY.split(":")[0] in pb.blocks[0]["text"]
    assert "Who was addressed does not matter" in pb.user("classify", "", [], {})
    eng = Engine(cfg=cfg, rules=rules, provider=FakeProvider(responder, 0.01, 0.02), prompt=pb,
                 out_dir=tmp_path, stem="c", clock=lambda: 36000.0)
    seen = []
    eng._submit_tip = lambda line, trig, span, level_hint=None: seen.append("tip:" + str(span.get("route")))
    eng._submit_classify = lambda line, span: seen.append("classify:" + str(span.get("route")))
    eng.on_line(Line(1, "10:00:00", "them", "Other", None, "en", "Maria, when does the release go to production?"))
    # 2026-10-26: a question to someone else goes to classify first (no parallel Sonnet call), still answered.
    assert seen == ["classify:classify"]


def test_speech_card_from_brief(tmp_path):
    from livetips_m0.engine import Engine
    from livetips_m0.prompt import PromptBuilder
    from livetips_m0.rules import Rules
    from livetips_m0.providers import FakeProvider
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    eng = Engine(cfg=cfg, rules=Rules(), provider=FakeProvider(responder, 0.01, 0.02), prompt=PromptBuilder(Rules(), {"title": "t"}),
                 out_dir=tmp_path, stem="c", clock=lambda: 36000.0)
    brief = ('# Live Brief\n\n## 6. My speech\n**🟢 Your speech: since Monday**\n"Short: release on Tuesday."\n'
             '1. Release on Tuesday\n2. Two open bugs\n\n## 7. Insight Bank\nx\n')
    item = eng.speech_card(brief)
    assert item["kind"] == "speech" and item["gist"].startswith("🟢") and "Release on Tuesday" in item["items"][0]
    assert eng.speech_card(brief) is None                     # a restarted engine does not show it twice
    assert eng.meeting_block({"gist": "🎯 Статус", "phrase": "Short: release on Tuesday."}, "direct_question", {}) == "speech_repeat"
    eng2 = Engine(cfg=cfg, rules=Rules(), provider=FakeProvider(responder, 0.01, 0.02), prompt=PromptBuilder(Rules(), {"title": "t"}),
                  out_dir=tmp_path / "b", stem="c", clock=lambda: 36000.0)
    js = '{"kind": "speech", "gist": "🟢 Your speech", "phrase": "Short.", "items": ["a", "b"]}'
    assert eng2.speech_card("# B\n\n## speech.json\n" + js + "\n")["items"] == ["a", "b"]


def test_workspace_current_states(tmp_path):
    from livetips_m0.context import build
    ws = tmp_path / "Acme"
    for name in ("Alpha", "Beta"):
        (ws / name / "_notion").mkdir(parents=True)
        (ws / name / "_notion" / "current-state.md").write_text("# " + name + " state\nrelease Tuesday", encoding="utf-8")
    (ws / "Acme General").mkdir()
    for root in (ws, ws / "Acme General"):
        out = build("", str(root))
        assert "Alpha state" in out and "Beta state" in out



def test_turn_tips_are_blocked_by_default(tmp_path):
    from livetips_m0.engine import Engine
    from livetips_m0.prompt import PromptBuilder
    from livetips_m0.rules import Rules
    from livetips_m0.providers import FakeProvider
    cfg = dict(CFG, turn_tips=False, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    eng = Engine(cfg=cfg, rules=Rules(), provider=FakeProvider(responder, 0.01, 0.02),
                 prompt=PromptBuilder(Rules(), {"title": "t"}), out_dir=tmp_path, stem="c", clock=lambda: 36000.0)
    assert eng.meeting_block({"gist": "🎯 Твоя черга: апдейт"}, "direct_question", {}) == "turn_tip"
    assert eng.meeting_block({"gist": "🟠 Пауза: можеш почати свій апдейт"}, "none", {}) == "turn_tip"
    assert eng.meeting_block({"gist": "🎯 Maria asks how the presentation went"}, "direct_question", {}) is None


def test_find_searches_the_project_folder_and_answers_with_sources(tmp_path, monkeypatch):
    # 2026-10-26: the folder button in the window: queries from the fast model, lt search, passages to the tip.
    from livetips_m0 import context
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "estimate.md").write_text("# Estimate\n\nPhase 2 pricing: 420 hours, Reports first, owner Dana.\n", encoding="utf-8")
    calls = []

    def fake_snippets(lt, root, query, k=8, timeout=25.0):
        calls.append(query)
        return [{"path": str(proj / "estimate.md"), "rel": "estimate.md", "date": "2026-10-20", "score": 0.8,
                 "preview": "Phase 2 pricing: 420 hours"}]
    monkeypatch.setattr(context, "index_snippets", fake_snippets)

    def resp(model, user):
        if "Question:" in user:
            return '{"queries": ["phase 2 pricing", "оцінка фаза 2"]}'
        assert "PASSAGES FROM THE PROJECT FOLDER" in user and "420 hours" in user
        return '{"gist": "Phase 2: 420 h", "level": "info", "topic": "pricing", "items": ["Reports first"]}'
    eng, clock = _meeting_engine(tmp_path, resp, project_root=str(proj), lt_cmd=["lt"])
    eng.on_request("find", "pricing for phase 2")
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    tips, timing = _out(tmp_path)
    ans = [t for t in tips if t.get("kind") == "answer"]
    assert ans and ans[-1]["gist"] == "🔎 Phase 2: 420 h"
    assert ans[-1]["sources"] == ["estimate.md"] and ans[-1]["q"] == "find: pricing for phase 2"
    assert calls[0] == "pricing for phase 2" and len(calls) == 3
    assert timing[-1]["find_snippets"] == 1



def test_situation_tracker_state_on_me_and_ask_tip(tmp_path):
    # 2026-10-26: a running picture of the call; an open request to the PM in the third person gets one red tip.
    def resp(model, user):
        if "PREVIOUS STATE" in user:
            return ('{"topic": "audit log retention", "owner": "Dana", "mine": true, "floor": "Dana", '
                    '"asks": [{"id": "a1", "t": "10:00:05", "who": "Dana", "what": "ask the client about log retention", "type": "request"}], '
                    '"actions": [{"id": "m1", "what": "ask the client about log retention", "due": "Friday", "from": "Dana"}], '
                    '"decisions": ["keep logs 90 days"], "speech_done": [0]}')
        if "Open request to the PM" in user:
            return '{"gist": "🎯 Retention: ask at the stand-up", "level": "red", "topic": "retention", "phrase": "I will ask them on Friday."}'
        return '{"need_tip": false, "level": "none", "trigger": "none", "topic": "x"}'
    eng, clock = _meeting_engine(tmp_path, resp, situation=True, proactive=False)
    eng.speech_items = ["Audit log is on dev", "Next: retention"]
    _feed(eng, clock, "[10:00:05] Other (en): Alex will ask the client about log retention.", 1, 36005.0)
    tips, timing = _out(tmp_path)
    sit = [t for t in tips if t.get("kind") == "situation"]
    assert sit and sit[-1]["actions"][0]["due"] == "Friday" and sit[-1]["speech_done"] == []   # the PM did not speak
    red = [t for t in tips if t.get("kind") == "tip" and t.get("level") == "red" and not t.get("partial")]
    assert len(red) == 1 and "Retention" in red[0]["gist"]


def test_speech_show_and_rewrite_in_place(tmp_path):
    def resp(model, user):
        if "asks about the speech" in user:
            return '{"gist": "🟢 Твій спіч", "phrase": "Short update.", "items": ["A", "B", "Resource call on 23.10"], "note": "added the resource call"}'
        return '{"skip": true, "reason": "x"}'
    eng, clock = _meeting_engine(tmp_path, resp, situation=False)
    eng._emit_speech({"gist": "🟢 Твій спіч", "phrase": "Short update.", "items": ["A", "B"]})
    eng.on_request("ask", "де мій спіч?")
    eng.on_request("ask", "додай у спіч resource management call")
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    tips, _ = _out(tmp_path)
    sp = [t for t in tips if t.get("kind") == "speech"]
    assert len(sp) == 3 and all(t["uid"] == "speech" for t in sp)
    assert "Resource call on 23.10" in sp[-1]["items"] and eng.speech_items[-1] == "Resource call on 23.10"


def test_final_wrapup_and_red_only_for_the_pm(tmp_path):
    eng, clock = _meeting_engine(tmp_path, lambda m, u: '{"skip": true, "reason": "x"}', situation=False, phrase_repeat_min=0.42)
    eng.speech_items = ["A", "B"]
    eng.situation = {"decisions": ["keep logs 90 days"], "actions": [{"what": "ask the client", "due": "Friday"}],
                     "asks": [{"what": "send the demo", "who": "Dana", "type": "request"}], "speech_done": [0]}
    out = eng.final_wrapup()
    assert out["kind"] == "wrapup" and any("90 days" in i for i in out["items"]) and any(i.endswith("B") for i in out["items"])
    # the same phrase in other words is noise at any level
    eng.tips.append({"phrase": "We can only speak to the gateway logs today", "_at": 36000.0, "level": "red", "gist": "x"})
    assert eng._diet({"level": "red", "gist": "y", "phrase": "We can only speak to the gateway logs here"}, 36010.0) == "phrase_repeat"


def test_speech_points_keep_their_full_text(tmp_path):
    """0.8.5 (owner): a speech point opens to its full text; "> " lines under a point in the brief carry it."""
    from livetips_m0.engine import speech_section, speech_out, speech_point, point_text
    brief = ('# Live Brief\n\n## 6. My speech\n**🟢 Your speech**\n"Short: release on Tuesday."\nDone\n'
             '1. Release on Tuesday\n   > The release goes out on Tuesday after the smoke test.\n   > Ann signs it off.\n2. Export in QA\n')
    sec = speech_section(brief, "x")
    assert sec["items"][0] == "Done"
    assert sec["items"][1] == {"text": "1. Release on Tuesday", "full": "The release goes out on Tuesday after the smoke test. Ann signs it off."}
    assert sec["items"][2] == "2. Export in QA"
    out = speech_out(sec, 10.0, "g", "")
    assert out["items"][1]["full"].startswith("The release") and out["items"][2] == "2. Export in QA"
    assert speech_point({"text": "a", "full": "a"}) == "a" and point_text({"text": "b", "full": "c"}) == "b"


def test_typed_question_uses_the_prep_model_and_searches_added_folders(tmp_path, monkeypatch):
    # 2026-11-06 (owner): a typed question sees the folders added to the call and is answered by the preparation's
    # model; with no "answered": true the deep lookup starts (here: on any AI way, not only Claude Code).
    from livetips_m0 import context
    proj, extra = tmp_path / "proj", tmp_path / "added"
    proj.mkdir(); extra.mkdir()
    (extra / "plan.md").write_text("Export: production on Tuesday after the review.\n", encoding="utf-8")
    roots = []

    def fake_snippets(lt, root, query, k=8, timeout=25.0):
        roots.append(str(root))
        if str(root) != str(extra):
            return []
        return [{"path": str(extra / "plan.md"), "rel": "plan.md", "date": "2026-10-28", "score": 0.9,
                 "preview": "Export: production on Tuesday"}]
    monkeypatch.setattr(context, "index_snippets", fake_snippets)
    tips_seen, prep_seen = [], []

    def resp(model, user):
        if "Question:" in user:
            return '{"queries": ["export date"]}'
        tips_seen.append(model)
        return '{"gist": "?", "level": "info", "topic": "ask"}'

    class Prep:
        def complete(self, **kw):
            prep_seen.append(kw["model"])
            assert "PASSAGES FROM THE PROJECT FOLDER" in str(kw["user"]) and "Tuesday" in str(kw["user"])
            from livetips_m0.providers import Completion
            c = Completion(model=kw["model"])
            c.text = '{"gist": "Tuesday", "phrase": "Production on Tuesday.", "answered": true, "level": "info", "topic": "ask"}'
            return c
    eng, clock = _meeting_engine(tmp_path, resp, project_root=str(proj), extra_dirs=[str(extra)], lt_cmd=["lt"],
                                 ai={"routes": {"prep": "openai", "tips": "openai"}}, deep_lookup=True)
    eng._prepp = Prep()
    started = []
    eng._start_deep = lambda q, kind: started.append(q)
    eng.on_request("ask", "when is the export live?")
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    tips, timing = _out(tmp_path)
    ans = [t for t in tips if t.get("kind") == "answer"]
    assert ans and ans[-1]["gist"] == "Tuesday" and prep_seen == ["claude-sonnet-5-5"]
    assert str(extra) in roots and str(proj) in roots and not started
    assert timing[-1]["ask_model"] == "prep"


def test_unanswered_ask_starts_the_deep_lookup_and_slow_prep_way_keeps_tips_model(tmp_path):
    def resp(model, user):
        if "Question:" in user:
            return '{"queries": []}'
        return '{"gist": "Not in the brief", "phrase": "Let me check.", "level": "info", "topic": "ask"}'
    proj = tmp_path / "proj"
    proj.mkdir()
    eng, clock = _meeting_engine(tmp_path, resp, project_root=str(proj), ai={"routes": {"prep": "codex", "tips": "openai"}}, deep_lookup=True)
    started = []
    eng._start_deep = lambda q, kind: started.append((q, kind))
    assert not eng._ask_on_prep()            # account calls are slower, so questions stay on the tips model
    eng.on_request("ask", "who tests the pilot?")
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    assert started == [("who tests the pilot?", "ask")]
    _, timing = _out(tmp_path)
    assert "ask_model" not in timing[-1]


# ---------- 0.9.6: the call agent behind its flag ----------
class _FakeAgent:
    def __init__(self, res):
        self.res, self.asked = res, []

    def ask(self, q, tail, lang):
        self.asked.append((q, lang))
        return dict(self.res)


def _llm(tmp_path):
    p = tmp_path / "o" / "demo-call.app.llm.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_the_call_agent_answers_the_deep_lookup(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True)
    fake = _FakeAgent({"answered": True, "gist": "42 hours", "phrase": "We have 42 hours.", "items": [], "sources": ["plan.md"],
                       "cost_usd": 0.02, "turns": 2})
    eng._call_agent = lambda: fake
    eng._run_deep("budget left?", "ask", [])
    tips, _ = _out(tmp_path)
    assert tips[-1]["kind"] == "answer" and "42 hours" in tips[-1]["gist"] and fake.asked
    row = [r for r in _llm(tmp_path) if r.get("role") == "deep_lookup"][-1]
    assert row["via"] == "agent" and row["turns"] == 2 and row["cost_usd"] == 0.02


def test_a_failed_call_agent_falls_back_to_the_lookup(tmp_path, monkeypatch):
    from livetips_m0 import deep
    proj = tmp_path / "proj"
    proj.mkdir()
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                                 ai={"routes": {"prep": "openai", "tips": "openai"}})
    eng._call_agent = lambda: _FakeAgent({"error": "the search took too long", "cost_usd": 0.05})
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: {"answered": True, "gist": "from the folders", "phrase": "p",
                                                                "items": [], "sources": [], "cost_usd": 0.01})
    eng._run_deep("budget left?", "ask", [])
    tips, _ = _out(tmp_path)
    assert tips[-1]["gist"].startswith("from the folders") or "from the folders" in json.dumps(tips[-1])
    roles = [r.get("role") for r in _llm(tmp_path)]
    assert "call_agent_error" in roles
    assert "via" not in [r for r in _llm(tmp_path) if r.get("role") == "deep_lookup"][-1]


def test_the_call_agent_gates(tmp_path, monkeypatch):
    from livetips_m0 import agent as ag
    proj = tmp_path / "proj"
    proj.mkdir()
    eco = tmp_path / "economy"
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                                 agent={"enabled": True, "economy_file": str(eco), "max_usd_per_call": 0.1})
    monkeypatch.setattr(ag, "sdk_available", lambda: True)
    eng._agent_key = lambda: "sk-test"
    a = eng._call_agent()
    assert a is not None and eng.agent_fast()
    eco.write_text("on", encoding="utf-8")
    assert eng._call_agent() is a and a.a["model"] == "claude-haiku-5-5"   # 0.9.6 Б1: economy = Haiku, also mid-call
    assert any(r.get("role") == "call_agent_profile" and r.get("economy") for r in _llm(tmp_path))
    eco.unlink()
    a.spent = 0.2
    assert eng._call_agent() is None                       # the call's agent budget is spent
    roles = [(r.get("role"), r.get("why")) for r in _llm(tmp_path)]
    assert ("call_agent_off", "call_budget") in roles
    eng2, _ = _meeting_engine(tmp_path / "b", lambda m, u: "{}", project_root=str(proj), deep_lookup=True)
    assert eng2._call_agent() is None                      # the flag is off by default
    eng.drain(1)


# ---------- 0.9.6 point 2: background searches of the call agent ----------
class _BgAgent:
    def __init__(self, res, left=True):
        self.res, self.left, self.asked = res, left, []

    def bg_budget_left(self):
        return self.left

    def ask(self, q, tail, lang, background=False, who=""):
        self.asked.append((q, background, who))
        return dict(self.res)


def _wait_bg(eng):
    end = time.monotonic() + 5
    while time.monotonic() < end and getattr(eng, "_bg_running", False):
        time.sleep(0.01)


def test_brief_covers():
    from livetips_m0.engine import brief_covers
    brief = "Export goes live on Tuesday after the review. Pilot: 5 users, names by Friday."
    assert brief_covers("When does the export go live?", brief)
    assert not brief_covers("What about the SSO integration budget?", brief)
    assert brief_covers("Коли запускається експорт?", "Запуск експорту у вівторок")     # Ukrainian endings
    assert brief_covers("ok?", brief)                                                 # nothing to search for


def test_background_search_card_and_gates(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                                 agent={"enabled": True, "proactive": True, "proactive_gap_s": 60})
    eng.prompt._brief = "Export goes live on Tuesday after the review."
    fake = _BgAgent({"answered": True, "gist": "SSO is in phase 2", "phrase": "SSO comes in phase 2.", "items": ["phase 2: May"],
                     "sources": ["roadmap.md"], "cost_usd": 0.01, "turns": 2})
    eng._call_agent = lambda: fake
    assert not eng._maybe_proactive("When does the export go live?", "Emily C.")     # the brief covers it
    assert eng._maybe_proactive("What about the SSO integration?", "Emily C.")
    _wait_bg(eng)
    tips, _ = _out(tmp_path)
    assert tips[-1]["kind"] == "answer" and tips[-1]["auto"] is True and "SSO" in tips[-1]["gist"]
    assert fake.asked == [("What about the SSO integration?", True, "Emily C.")]
    assert not eng._maybe_proactive("What about the SSO integration?", "Emily C.")    # once per question
    assert not eng._maybe_proactive("And the data migration owner?", "Emily C.")      # within the gap
    clock["t"] += 120
    fake.left = False
    assert not eng._maybe_proactive("Who owns the data migration plan?", "Emily C.")  # background share spent
    roles = [(r.get("role"), r.get("why")) for r in _llm(tmp_path)]
    assert ("proactive_skip", "in_brief") in roles and ("proactive_skip", "gap") in roles and ("proactive_skip", "budget") in roles
    assert any(r.get("role") == "proactive_lookup" and r.get("cost_usd") == 0.01 for r in _llm(tmp_path))
    eng.drain(1)


def test_background_search_is_quiet_without_an_answer_and_off_by_default(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                                 agent={"enabled": True, "proactive": True})
    eng.prompt._brief = "Export goes live on Tuesday."
    fake = _BgAgent({"answered": False, "gist": "nothing", "phrase": "Let me check.", "cost_usd": 0.004})
    eng._call_agent = lambda: fake
    n0 = len(_out(tmp_path)[0])
    assert eng._maybe_proactive("What about the SSO integration?", "Emily C.")
    _wait_bg(eng)
    assert len(_out(tmp_path)[0]) == n0                     # no "not found" card during the call
    eng2, _ = _meeting_engine(tmp_path / "b", lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                              agent={"enabled": True})
    eng2._call_agent = lambda: fake
    assert not eng2._maybe_proactive("What about the SSO integration?", "Emily C.")   # the flag is off by default
    eng3, _ = _meeting_engine(tmp_path / "c", lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                              agent={"enabled": True, "proactive": True})
    eng3._call_agent = lambda: None                         # economy, no key, Claude capped: no agent, no search
    assert not eng3._maybe_proactive("What about the SSO integration?", "Emily C.")
    eng.drain(1)


# ---------- 0.9.6 Б1: economy mode v1 ----------
def test_economy_stops_background_searches(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    eco = tmp_path / "economy"
    eco.write_text("on", encoding="utf-8")
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True,
                                 agent={"enabled": True, "proactive": True, "economy_file": str(eco)})
    eng.prompt._brief = "Export goes live on Tuesday."
    fake = _BgAgent({"answered": True, "gist": "x", "cost_usd": 0.01})
    eng._call_agent = lambda: fake
    assert not eng._maybe_proactive("What about the SSO integration?", "Emily C.") and not fake.asked
    assert ("proactive_skip", "economy") in [(r.get("role"), r.get("why")) for r in _llm(tmp_path)]
    eng.drain(1)


def test_economy_lookup_uses_the_account_then_the_tips_model(tmp_path, monkeypatch):
    from livetips_m0 import deep
    proj = tmp_path / "proj"
    proj.mkdir()
    eco = tmp_path / "economy"
    eco.write_text("on", encoding="utf-8")
    # 0.10.0 (Meeting Sheet, phase 7): Claude Code reads the folders only when deep_claude_code is on
    eng, clock = _meeting_engine(tmp_path, lambda m, u: "{}", project_root=str(proj), deep_lookup=True, deep_claude_code=True,
                                 agent={"economy_file": str(eco)}, ai={"routes": {"prep": "api", "tips": "api"}})
    eng._call_agent = lambda: None
    seen = {}
    monkeypatch.setattr(deep, "claude_path", lambda cfg: "/usr/bin/claude")
    monkeypatch.setattr(deep, "lookup", lambda cfg, q, t, lang, economy=False: seen.setdefault("eco", economy) and {"error": "not signed in"})
    monkeypatch.setattr(deep, "local_lookup", lambda prov, model, *a, **k: seen.setdefault("model", model) and
                        {"answered": True, "gist": "from the folders", "phrase": "p", "items": [], "sources": [], "cost_usd": 0.001})
    assert not eng._ask_on_prep()                           # typed questions on the tips model
    eng._run_deep("budget left?", "ask", [])
    assert seen["eco"] is True and seen["model"] == eng.models["tip"]
    rows = _llm(tmp_path)
    assert any(r.get("role") == "deep_account_error" for r in rows)
    assert [r for r in rows if r.get("role") == "deep_lookup"][-1]["economy"] is True
    eng.drain(1)


def test_deep_env_economy_has_no_key():
    from livetips_m0.deep import deep_env
    env = deep_env({"api_key_env": "CLAUDE_API"}, {"CLAUDE_API": "sk-x", "ANTHROPIC_API_KEY": "sk-y", "PATH": "/bin"}, economy=True)
    assert "ANTHROPIC_API_KEY" not in env
    assert deep_env({"api_key_env": "CLAUDE_API"}, {"CLAUDE_API": "sk-x", "PATH": "/bin"})["ANTHROPIC_API_KEY"] == "sk-x"


# ---------- PB-121 (SX12): Settings > Tips > Tip frequency ----------
def _rate(tmp_path, **extra):
    eng, _ = _meeting_engine(tmp_path, lambda m, u: '{"skip": true, "reason": "x"}', **extra)
    return eng


def test_tip_frequency_levels_scale_the_orange_gap(tmp_path):
    assert _rate(tmp_path / "a").rate_s == 45                                     # absent: today's value
    assert _rate(tmp_path / "b", tip_frequency="normal").rate_s == 45
    assert _rate(tmp_path / "c", tip_frequency="fewer").rate_s == 90
    assert _rate(tmp_path / "d", tip_frequency="more").rate_s == 22.5
    assert _rate(tmp_path / "e", tip_frequency="nonsense").rate_s == 45          # unknown reads as normal
    assert _rate(tmp_path / "f", tip_frequency="FEWER").rate_s == 90


def test_tip_frequency_scales_the_orange_rate_gate(tmp_path):
    """The rate gate itself: a second non-red tip on a new topic is held or let through by the level."""
    def held(level, after):
        eng = _rate(tmp_path / (level + str(after)), tip_frequency=level)
        eng.last_nonred_emit = 1000.0
        return eng._rate_diet({"level": "orange", "topic": "a new topic %s" % after}, 1000.0 + after) == "rate"
    assert held("fewer", 60) and not held("normal", 60)
    assert held("normal", 30) and not held("more", 30)


def _codriver_engine(tmp_path, level):
    eng, clock = _meeting_engine(tmp_path, lambda m, u: '{"skip": true, "reason": "x"}', answer_any=True, codriver=True,
                                 tip_frequency=level)
    assert eng.codriver
    return eng, clock


def test_tip_frequency_scales_the_reflect_gap(tmp_path):
    """Co-driver reflection cards (not held by the orange rate) follow the level too: 90 s on Normal."""
    from livetips_m0.transcript import parse_line
    ln = parse_line("[10:00:10] Other (en): we are thinking about the rollout", 1, "Me")

    def held(level, after):
        eng, clock = _codriver_engine(tmp_path / (level + str(after)), level)
        eng.cd_reflect_at, clock["t"] = 1000.0, 1000.0 + after
        return eng._codriver_gate(ln, {}, {"trigger": "reflect", "topic": "a new topic"}) == "reflect_gap"
    assert held("fewer", 120) and not held("normal", 120)
    assert held("normal", 60) and not held("more", 60)


def test_tip_frequency_scales_the_primer_gap_and_not_live_questions(tmp_path):
    """Topic cards follow the level (60 s on Normal); a live question to anyone keeps its own path."""
    from livetips_m0.transcript import parse_line
    ln = parse_line("[10:00:10] Other (en): let us talk about pricing", 1, "Me")

    def fired(level, after):
        eng, clock = _codriver_engine(tmp_path / (level + str(after)), level)
        eng._run_primer = lambda *a: None
        eng.cd_primer_at, eng.cd_primer_topics, eng._cd_topic_seen = 1000.0, ["old topic"], "pricing plans"
        clock["t"] = 1000.0 + after
        with eng.lock:
            eng._maybe_primer({"topic": "pricing plans"}, ln)
        return eng.cd_primer_at == clock["t"]
    assert not fired("fewer", 90) and fired("normal", 90)
    assert not fired("normal", 45) and fired("more", 45)
    eng, _ = _codriver_engine(tmp_path / "q", "fewer")
    eng.last_nonred_emit = eng.clock()
    assert eng._rate_diet({"trigger": "question_any", "level": "orange", "topic": "q"}, eng.clock()) != "rate"


def test_tip_frequency_levels_change_the_cards_written_on_the_demo_call(tmp_path):
    """The cards the engine writes, not an attribute: orange tips on new topics, the demo call through each level."""
    import itertools

    def counts(level):
        n = itertools.count()

        def resp(model, user):
            i = next(n)
            if "ROLE classify" in user:
                return json.dumps({"need_tip": True, "level": "orange", "trigger": "add_fact", "topic": "topic%d zz%d" % (i, i), "reason": "f"})
            return json.dumps({"gist": "Fact %d" % i, "level": "orange", "phrase": "Point %d." % i, "topic": "subject%d qq%d" % (i, i)})
        _, _, tips, _ = run(tmp_path / level, dict(CFG, tip_frequency=level), FakeProvider(resp, ttft=0.01, total=0.02))
        return len([t for t in tips if t.get("level") != "red"])
    fewer, normal, more, off = (counts(lv) for lv in ("fewer", "normal", "more", "off"))
    assert off == 0 < fewer <= normal < more, (fewer, normal, more, off)


def test_tip_frequency_off_with_the_codriver_writes_no_card_for_a_question(tmp_path):
    def resp(model, user):
        return '{"gist": "Retries ship in 2.4", "phrase": "Retries ship in 2.4.", "level": "orange", "topic": "retries", "heard": "when do retries ship?"}'
    for level, want in (("off", False), ("normal", True)):
        eng, clock = _meeting_engine(tmp_path / level, resp, answer_any=True, codriver=True, situation=True, tip_frequency=level)
        assert eng.codriver
        _feed(eng, clock, "[10:00:10] Other (en): When do payment retries ship?", 1, 36010.0)
        _feed(eng, clock, "[10:00:20] Other (en): And what does the rollout look like?", 2, 36020.0)
        tips, _ = _out(tmp_path / level)
        assert bool(tips) == want, (level, tips)


def test_tip_frequency_off_shows_no_automatic_tips_and_normal_does(tmp_path):
    _, _, tips, _ = run(tmp_path / "n", dict(CFG, tip_frequency="normal"))
    assert tips
    _, _, tips, _ = run(tmp_path / "o", dict(CFG, tip_frequency="off"))
    assert tips == []


def test_tip_frequency_off_still_answers_help_now_and_the_call_switch_wins(tmp_path):
    def resp(model, user):
        return '{"gist": "Retries ship in 2.4", "phrase": "Retries ship in 2.4.", "level": "info", "topic": "ask"}'
    eng, clock = _meeting_engine(tmp_path, resp, situation=False, tip_frequency="off")
    assert eng.tips_off()
    eng.on_request("ask", "when do retries ship?")
    eng.on_request("sos")                                                   # Help Now
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    tips, _ = _out(tmp_path)
    assert [t for t in tips if t.get("kind") == "answer"]
    assert len(tips) >= 2, tips                                             # the typed ask and Help Now both answered
    eng.tips_set = True                                                    # the Tips switch of the call turns them on
    assert not eng.tips_off()
