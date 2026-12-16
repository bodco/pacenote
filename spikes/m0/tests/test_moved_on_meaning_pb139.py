"""PB-139: the moved-on rule (rules/diet.yaml > moved_on) asks the local embedding model whether the talk is still on
the tip's subject in other words before it drops a late tip. The model is faked here by concepts (no real port): the
fake proves the plumbing, not that bge-m3 sees "money" as "pricing" (that is what livetips_m0.moved_on_bench measures)."""
import json
import socket
import time

from conftest import FIX
from livetips_m0 import moved_on_bench, topic_meaning
from livetips_m0.rules import Rules
from test_help_now_speed_pb119 import CODRIVER, CFG, LATE, R5_PROBES, build_engine, moved_on_engine, rows, run_of, \
    say, talk, FakeProvider, parse_line, sos_answer

CONCEPTS = [("pric", "money", "cost", "seat", "spend", "budget", "pilot", "ціна", "гроші", "кошт", "пілот"),
            ("secur", "complian", "records", "access", "безпек", "захист", "доступ"),
            ("live", "march", "schedule", "onboarding", "rollout", "days", "запуск", "берез", "графік", "онбординг",
             "тижн"),
            ("billing", "invoic", "export")]


class Concepts:
    """A fake embedder: one dimension per concept, so the same subject in other words is close and others are not."""

    def __init__(self):
        self.calls = 0

    def __call__(self, texts):
        self.calls += 1
        return [[float(sum(f in t.lower() for f in c)) for c in CONCEPTS] for t in texts]


def with_meaning(eng, embedder, **cfg):
    eng.topic_meaning = topic_meaning.MeaningCheck(cfg, embedder=embedder)
    return eng


def test_same_subject_in_other_words_is_kept_and_was_dropped_before(tmp_path):
    """The bug: "Let us talk about money" after a pricing tip was dropped by the word rule. Fails before PB-139."""
    for i, (lang, first, later, obj) in enumerate(R5_PROBES[:2]):
        eng, clock, _ = moved_on_engine(tmp_path / str(i))
        q = talk(eng, lang, first, later)
        clock["t"] = LATE
        eng.topic_meaning = None                       # the words alone, as before PB-139
        assert eng._tip_stale(run_of(q, CODRIVER, dict(obj, level="orange"))) == "stale_topic_moved_on", first
        with_meaning(eng, Concepts())
        r = run_of(q, CODRIVER, dict(obj, level="orange"))
        assert eng._tip_stale(r) is None, first
        assert r.span["moved_on_meaning"]["verdict"] == "same" and r.span["moved_on_meaning"]["sim"] >= 0.6


def test_talk_that_left_the_subject_is_still_dropped(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    with_meaning(eng, Concepts())
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
    clock["t"] = LATE
    r = run_of(q, CODRIVER)
    assert eng._tip_stale(r) == "stale_topic_moved_on"
    assert r.span["moved_on_meaning"]["verdict"] == "moved"


def test_no_model_keeps_the_tip(tmp_path):
    """Down (None), broken (raises) or a wrong answer: the check never drops a tip."""
    def broken(texts):
        raise RuntimeError("model crashed")
    for i, emb in enumerate((lambda t: None, broken, lambda t: [[1.0]])):
        eng, clock, q = moved_on_engine(tmp_path / str(i))
        with_meaning(eng, emb)
        say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
        say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
        clock["t"] = LATE
        r = run_of(q, CODRIVER)
        assert eng._tip_stale(r) is None
        assert r.span["moved_on_meaning"]["verdict"] == "unavailable"


def test_closed_port_answers_none_at_once():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    t0 = time.monotonic()
    assert topic_meaning.loopback_embedder(port, 0.5)(["pricing"]) is None
    assert time.monotonic() - t0 < 1.0


def test_rule_off_runs_no_meaning_check(tmp_path):
    """moved_on.enabled false (the shipped rules): no embedding request at all, even on a moved-on talk."""
    eng, clock, q = moved_on_engine(tmp_path)
    emb = Concepts()
    with_meaning(eng, emb)
    eng.moved_on = dict(eng.moved_on, enabled=False)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
    clock["t"] = LATE
    r = run_of(q, CODRIVER)
    assert eng._tip_stale(r) is None and emb.calls == 0 and "moved_on_meaning" not in r.span


def test_words_on_topic_need_no_meaning_check(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    emb = Concepts()
    with_meaning(eng, emb)
    say(eng, "[10:00:06] Other (en): And the billing numbers, do they match?", 2)
    say(eng, "[10:00:12] Other (en): Who checks them on your side?", 3)
    clock["t"] = LATE
    assert eng._tip_stale(run_of(q, CODRIVER)) is None and emb.calls == 0


def test_verdict_is_cached_per_run_until_a_new_line(tmp_path):
    """The early gist and the full tip ask twice: one model call; a new line after it asks again."""
    eng, clock, q = moved_on_engine(tmp_path)
    emb = Concepts()
    with_meaning(eng, emb)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
    clock["t"] = LATE
    r = run_of(q, CODRIVER)
    assert eng._moved_on(r, r.obj) == "topic_moved_on" and eng._moved_on(r, r.obj) == "topic_moved_on"
    assert emb.calls == 1
    say(eng, "[10:00:14] Other (en): Can we look at the invoices again?", 4)
    assert eng._moved_on(r, r.obj) is None and emb.calls == 2, "the new line is on the subject: kept"


def test_streamed_gist_verdict_is_not_reused_for_the_full_tip(tmp_path):
    """Advisor: the streamed gist has no topic yet; its "moved" verdict must not drop the full tip whose topic is still
    the subject of a later line."""
    eng, clock, q = moved_on_engine(tmp_path)
    emb = Concepts()
    with_meaning(eng, emb)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:12] Other (en): Who sends the invoices on your side?", 3)
    clock["t"] = LATE
    r = run_of(q, CODRIVER, {"gist": "Ready in 2.4", "level": "orange"})
    r.line = parse_line("[10:00:00] Other (en): We need this to work with our ERP.", 1, "Me")
    eng.history[0] = r.line
    assert eng._moved_on(r, r.obj) == "topic_moved_on", "partial tip: nothing ties it to the later lines"
    full = {"gist": "Ready in 2.4", "level": "orange", "topic": "billing"}
    assert eng._moved_on(r, full) is None and emb.calls == 2, "the full tip is judged again with its topic"


def test_meaning_verdict_in_the_timing_row(tmp_path):
    """End to end: the late co-driver card is dropped by a "moved" verdict and its timing row carries the check."""
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), stream_gist=False)
    clock = {"t": 36010.0}

    def tip(model, user):
        clock["t"] = LATE
        return json.dumps({"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export",
                           "phrase": "The billing export ships in 2.4."})
    out = tmp_path / "o"
    eng, _ = build_engine(cfg, FIX / "demo-call.md", out, lambda: clock["t"], FakeProvider(tip))
    eng.moved_on = dict(eng.moved_on, enabled=True)
    with_meaning(eng, Concepts())
    q = parse_line("[10:00:00] Other (en): We need the export to work with the billing system.", 1, "Me")
    eng.history.append(q)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:09] Other (en): Who joins the team in January?", 3)
    eng._run_tip(q, CODRIVER, {"line_id": 1, "src": "10:00:00"})
    row = rows(out, "timing")[-1]
    assert row["outcome"] == "stale_topic_moved_on" and not rows(out, "tips")
    assert row["moved_on_meaning"]["verdict"] == "moved" and row["moved_on_meaning"]["ms"] >= 0
    assert moved_on_bench.checks_per_hour([out / "demo-call.app.timing.jsonl"])["checks"] == 1


def test_shipped_rules_keep_the_rule_off_with_the_meaning_check_ready(tmp_path):
    mo = Rules().diet["moved_on"]
    assert mo["enabled"] is False, "on only after the bench shows false drops near zero on the real model"
    assert mo["meaning"]["enabled"] is True and 0 < mo["meaning"]["same_topic_min"] < 1
    assert mo["meaning"]["timeout_s"] <= 1.0
    eng, _ = build_engine(dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json"))),
                          FIX / "demo-call.md", tmp_path / "o", lambda: 36000.0, FakeProvider(sos_answer))
    assert eng.topic_meaning is not None and eng.topic_meaning.same_topic_min == mo["meaning"]["same_topic_min"]


def test_meaning_off_in_the_config_is_the_word_rule(tmp_path):
    rules = Rules()
    rules.diet = dict(rules.diet, moved_on=dict(rules.diet["moved_on"], meaning={"enabled": False}))
    from livetips_m0.engine import Engine
    eng, _ = build_engine(dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json"))),
                          FIX / "demo-call.md", tmp_path / "o", lambda: 36000.0, FakeProvider(sos_answer))
    eng2 = Engine(cfg=eng.cfg, rules=rules, provider=eng.provider, prompt=eng.prompt, out_dir=tmp_path / "o2",
                  stem="demo-call", clock=lambda: 36000.0, budget=eng.budget)
    assert eng2.topic_meaning is None


def test_bench_counts_false_drops_and_kept_late_tips():
    # the fake concepts know the words of the tuning cases only; the held-out ones are measured on the real model
    cases = [c for c in moved_on_bench.load_cases(FIX / "moved-on-cases.jsonl") if c.get("split", "tune") == "tune"]
    rep = moved_on_bench.run_bench(cases, Concepts(), [0.6])
    assert rep["same"] == 8 and rep["moved"] == 8
    assert rep["words"]["false_drops"] == 8, "every case passes the word rule: the meaning check is what is measured"
    m = rep["meaning"][0]
    assert m["false_drops"] == 0 and m["moved_dropped"] == 8 and m["kept_late"] == 0
    assert rep["meaning_available"] == 16 and rep["latency_ms"]["p95"] is not None
    none = moved_on_bench.run_bench(cases, lambda t: None, [0.6])
    assert none["meaning"] is None and none["meaning_unavailable"] == 16, "no model: no made-up false-drop number"


def test_every_labeled_case_reaches_the_meaning_check_and_is_scored_per_language_and_split():
    """Fix r2: 48 labeled cases (16 tuning, 32 held out, EN and UK). Every one must pass the word rule, else the meaning
    check is not what it measures; the report gives UK apart from EN and the held-out cases apart from the tuning ones."""
    cases = moved_on_bench.load_cases(FIX / "moved-on-cases.jsonl")
    assert len(cases) >= 48 and len({c["id"] for c in cases}) == len(cases)
    held = [c for c in cases if c.get("split") == "holdout"]
    assert len(held) >= 32 and {c["lang"] for c in held} == {"en", "uk"}
    assert {c["label"] for c in held} == {"same", "moved"}
    rep = moved_on_bench.run_bench(cases, lambda t: None, [0.4])
    w = rep["words"]
    assert w["false_drops"] == rep["same"] and w["moved_dropped"] == rep["moved"], (w["false_drop_ids"], w["kept_late_ids"])
    assert set(w["by_lang"]) == {"en", "uk"} and set(w["by_split"]) == {"tune", "holdout"}
    assert w["by_split"]["holdout"]["false_drops"] == sum(c["label"] == "same" for c in held)
    # a stand-in model that keeps every UK case: the UK score shows no false drop, EN shows all of its own
    uk = lambda texts: [[1.0, 0.0]] * len(texts) if any("Ѐ" <= ch <= "ӿ" for ch in texts[0]) else \
        [[1.0, 0.0]] + [[0.0, 1.0]] * (len(texts) - 1)                              # noqa: E731
    m = moved_on_bench.run_bench(cases, uk, [0.4])["meaning"][0]
    en_same = sum(c["label"] == "same" and c["lang"] == "en" for c in cases)
    assert m["by_lang"]["uk"]["false_drops"] == 0 and m["by_lang"]["en"]["false_drops"] == en_same
    assert "false_drop_ids" not in m["by_lang"]["en"]


def test_slow_model_is_not_waited_for(tmp_path):
    """Fix r1: the live check waits timeout_s in all, whatever the embedder does (urlopen's timeout is per socket
    read, --model-dir had none). A model slower than timeout_s: the tip is judged at once and kept."""
    import threading
    gate = threading.Event()

    def slow(texts):
        gate.wait(5)                                                 # held until the check has answered
        return [[1.0, 0.0]] + [[0.0, 1.0] for _ in texts[1:]]      # would say "moved" if it were waited for
    try:
        chk = topic_meaning.MeaningCheck({"timeout_s": 0.05}, embedder=slow)
        got = chk.same_subject("pricing", ["hiring plan"])
        assert got["verdict"] == "unavailable" and not gate.is_set(), "answered while the model is still busy"
        eng, clock, q = moved_on_engine(tmp_path)
        with_meaning(eng, slow, timeout_s=0.05)
        say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
        say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
        clock["t"] = LATE
        r = run_of(q, CODRIVER)
        assert eng._tip_stale(r) is None, "late answer: the tip is kept"
        assert r.span["moved_on_meaning"]["verdict"] == "unavailable" and not gate.is_set()
    finally:
        gate.set()


def test_checks_per_hour_sums_each_replay(tmp_path):
    """Fix r1: two replays of one hour each (both clocks start near 36000) are 2 hours, not 1."""
    paths = []
    for i in range(2):
        p = tmp_path / "c{}.app.timing.jsonl".format(i)
        check = {"verdict": ("moved", "unavailable")[i], "ms": 40.0}
        p.write_text(json.dumps({"available_at": 36000.0}) + "\n"
                     + json.dumps({"available_at": 39600.0, "moved_on_meaning": check}) + "\n", encoding="utf-8")
        paths.append(p)
    got = moved_on_bench.checks_per_hour(paths)
    assert got["hours"] == 2.0 and got["per_hour"] == 1.0 and got["files"] == 2
    assert got["verdicts"] == {"same": 0, "moved": 1, "unavailable": 1} and got["ms_p95"] == 40.0
    (tmp_path / "c0.app.summary.json").write_text(json.dumps({"call_span_s": 7200}), encoding="utf-8")
    assert moved_on_bench.checks_per_hour(paths)["hours"] == 3.0, "the summary's call span wins over the tip rows"


def test_replay_flag_turns_the_rule_on(tmp_path, monkeypatch):
    """Fix r1: python -m livetips_m0.replay --moved-on, so replays record meaning checks; run.json says so. The model
    is faked (the shared machine's port is never touched)."""
    from livetips_m0 import replay as rp
    emb = Concepts()
    monkeypatch.setattr(topic_meaning, "loopback_embedder", lambda port, timeout: emb)
    real = rp.replay
    seen = {}

    def fast(cfg, md, out, minutes, start_min, speed, **k):
        k.update(provider=FakeProvider(sos_answer), verbose=False)
        seen["eng"] = real(cfg, md, out, minutes, start_min, 10000, **k)
        return seen["eng"]
    monkeypatch.setattr(rp, "replay", fast)
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    (tmp_path / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    for flag, on in (([], False), (["--moved-on"], True)):
        out = tmp_path / ("on" if on else "off")
        rp.main(["--config", str(tmp_path / "cfg.json"), "--md", str(FIX / "demo-call.md"), "--out", str(out),
                 "--minutes", "1"] + flag)
        assert seen["eng"].moved_on["enabled"] is on
        assert json.loads((out / "demo-call.app.run.json").read_text(encoding="utf-8"))["moved_on"] is on
        span = json.loads((out / "demo-call.app.summary.json").read_text(encoding="utf-8"))["call_span_s"]
        got = moved_on_bench.checks_per_hour([out / "demo-call.app.timing.jsonl"])
        assert got["hours"] == round(span / 3600.0, 3), "the bench finds the replay's own summary"
