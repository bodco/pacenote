"""PB-176 (tester 04.12): on an impulsive question the HELP NOW answer still takes 2-3 s and the PM fills the silence.
A holding line that fits the question ("Good question, let me check that") shows at once, chosen by the rules
(rules/diet.yaml > help_now_hold) with no model call, in the call language; the answer replaces it by its uid. It is
its own kind ("hold"), never a tip or an answer, and it is not shown when the answer is already there (a card)."""
import json
import re
import time

from conftest import FIX
from livetips_m0.engine import help_now_hold
from livetips_m0.providers import FakeProvider
from livetips_m0.replay import build_engine
from livetips_m0.rules import Rules
from livetips_m0.transcript import parse_line

CARDS = """## Price is too high
Orbit pays back in 4 months for a team of 20; we can start with a pilot.
Tags: price, objection
"""

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Mike"], "langs": ["en"], "tips_lang": "en",
       "active_rate_seconds": 45, "periodic_classify_s": 999, "situation": False, "speech_card": False,
       "hedge": {"enabled": False}, "deep_lookup": False,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}

SLOW_S = 0.6


def answered(model, user):
    return json.dumps({"gist": "🆘 A seat is 40 USD a month", "level": "red",
                       "phrase": "A seat is 40 USD a month, billed yearly.", "answered": True})


def engine(tmp_path, sales=False, total=SLOW_S, responder=answered, clock=None, **extra):
    proj = tmp_path / "proj"
    (proj / "pacenote").mkdir(parents=True)
    (proj / "pacenote" / "answer-cards.md").write_text(CARDS, encoding="utf-8")
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), project_dir=str(proj), **extra)
    if sales:
        cfg["sales"] = {"enabled": True, "method": "bant"}
    clock = clock if clock is not None else {"t": 36000.0}
    prov = FakeProvider(responder, ttft=total / 2, total=total)
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "out", lambda: clock["t"], prov)
    return eng, prov, tmp_path / "out"


def rows(out, name):
    p = out / ("demo-call.app." + name + ".jsonl")
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def say(eng, raw, n):
    eng.history.append(parse_line(raw, n, "Me"))


def rule():
    return Rules().diet["help_now_hold"]


def test_hold_line_shows_at_once_and_the_answer_replaces_it(tmp_path):
    eng, prov, out = engine(tmp_path)
    say(eng, "[10:00:00] Other (en): How much does a seat cost for a team of our size?", 1)
    t0 = time.monotonic()
    eng.on_request("sos")
    assert time.monotonic() - t0 < SLOW_S / 2, "on_request does not wait for the model"
    held = rows(out, "tips")
    assert [r["kind"] for r in held] == ["hold"], "the line is in the tips file before on_request returns"
    hold = held[0]
    assert hold["phrase"] == rule()["kinds"][0]["en"] and hold["hold"] == "number"
    assert hold["uid"].startswith("sos") and "level" not in hold and "gist" not in hold
    assert not [t for t in eng.tips if t.get("uid") == hold["uid"]], "never in the engine's tips (gate, report)"
    eng.drain(5)
    assert len(prov.calls) == 1, "the model still answers"
    tips = rows(out, "tips")
    assert [r["kind"] for r in tips] == ["hold", "tip"]
    ans = tips[1]
    assert ans["uid"] == hold["uid"] and "updated" not in ans, "the answer takes the line's place, not a card update"
    assert ans["gist"] == "🆘 A seat is 40 USD a month"
    assert [t for t in eng.tips if t.get("uid") == hold["uid"]] == [ans]
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "model" and span["hold_uid"] == hold["uid"] and span["hold"] == "number"
    assert span["first_text_at"] >= span["hold_at"], "first_text_at stays the answer's (PB-119/PB-174 numbers)"


def test_hold_line_in_ukrainian_when_the_call_is_in_ukrainian(tmp_path):
    eng, prov, out = engine(tmp_path)
    say(eng, "[10:00:00] Other (uk): Коли ви зможете почати пілот?", 1)
    eng.on_request("sos")
    hold = rows(out, "tips")[0]
    assert hold["kind"] == "hold" and hold["hold"] == "time"
    assert hold["phrase"] == next(k for k in rule()["kinds"] if k["name"] == "time")["uk"]
    assert hold["lang"] == "uk"
    eng.drain(5)
    assert rows(out, "tips")[-1]["uid"] == hold["uid"]


def test_no_hold_line_when_the_answer_card_is_already_there(tmp_path):
    """The fast answer: a matching answer card shows at once, so no holding line is written before or after it."""
    eng, prov, out = engine(tmp_path, sales=True, total=0.02)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert "hold" not in [r.get("kind") for r in rows(out, "tips")]
    assert rows(out, "tips")[0]["source"] == "Answer card: Price is too high"


def test_no_hold_line_when_no_answer_will_follow(tmp_path):
    """The API limit stops the model: a holding line would promise an answer that never comes."""
    eng, prov, out = engine(tmp_path, total=0.02)
    eng.budget.state = lambda: "hard"
    say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert prov.calls == [] and rows(out, "tips") == []


def test_no_hold_line_in_a_language_without_lines(tmp_path):
    eng, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (de): Wie viel kostet ein Platz?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert "hold" not in [r.get("kind") for r in rows(out, "tips")]


def test_hold_line_switched_off_in_the_rules(tmp_path):
    eng, prov, out = engine(tmp_path, total=0.02)
    eng.rules.diet = dict(eng.rules.diet, help_now_hold=dict(rule(), enabled=False))
    say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert [r["kind"] for r in rows(out, "tips")] == ["tip"]


def test_hold_line_is_taken_back_when_the_answer_fails(tmp_path):
    """No answer ever replaces the line (an error in the request): it is retracted, never left on screen."""
    eng, prov, out = engine(tmp_path, total=0.02)

    def boom(*a, **k):
        raise RuntimeError("broken")
    eng._request_answer = boom
    say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
    eng.on_request("sos")
    eng.drain(5)
    tips = rows(out, "tips")
    assert [r["kind"] for r in tips] == ["hold", "retract"] and tips[1]["uid"] == tips[0]["uid"]


def test_model_without_an_answer_still_replaces_the_line(tmp_path):
    """"answered": false is the model's bridge answer (with the search note when on): it takes the line's place too."""
    eng, prov, out = engine(tmp_path, total=0.02, responder=lambda m, u: json.dumps(
        {"gist": "🆘 Let me check", "level": "red", "phrase": "Let me confirm after the call.", "answered": False}))
    say(eng, "[10:00:00] Other (en): Can you connect to our SAP system?", 1)
    eng.on_request("sos")
    eng.drain(5)
    tips = rows(out, "tips")
    assert [r["kind"] for r in tips] == ["hold", "tip"] and tips[0]["uid"] == tips[1]["uid"]
    assert tips[0]["hold"] == "question"


def test_no_hold_line_when_the_answers_of_this_call_come_under_a_second(tmp_path):
    """skip_under_s: the model's last HELP NOW answer on this call came in 0.4 s (press to the answer in the window), so
    the next press shows no line, the answer will be there first. A slow answer (2.5 s) keeps the line on."""
    for took, second in ((0.4, []), (2.5, ["hold"])):
        clock = {"t": 36000.0}

        def responder(model, user, took=took, clock=clock):
            clock["t"] += took            # the model's time on the engine's clock
            return answered(model, user)
        eng, prov, out = engine(tmp_path / str(took), total=0.0, responder=responder, clock=clock)
        say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
        eng.on_request("sos")
        end = time.monotonic() + 5                   # wait for the answer without drain (it shuts the pool down)
        while any(not f.done() for f in eng.futures) and time.monotonic() < end:
            time.sleep(0.02)
        assert [r["kind"] for r in rows(out, "tips")] == ["hold", "tip"], "the first press of a call shows the line"
        eng2_rows = len(rows(out, "tips"))
        say(eng, "[10:00:20] Other (en): And when can you start?", 2)
        eng.on_request("sos")
        eng.drain(5)
        later = [r["kind"] for r in rows(out, "tips")[eng2_rows:]]
        assert later == second + ["tip"], (took, later)
        spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
        assert (spans[-1].get("hold_skipped") == "fast") == (took < 1.0)


def test_no_hold_line_when_the_pm_is_not_the_one_answering(tmp_path):
    """Interview observer or coach, and Sales Coach mode: someone else answers the other side."""
    for n, extra in enumerate(({"call_type": "interview", "hiring_role": "observer"},
                               {"call_type": "interview", "hiring_role": "coach"})):
        eng, prov, out = engine(tmp_path / str(n), total=0.02, **extra)
        say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
        eng.on_request("sos")
        eng.drain(5)
        assert "hold" not in [r.get("kind") for r in rows(out, "tips")], extra
    eng, prov, out = engine(tmp_path / "sales", sales=True, total=0.02)
    eng.sales.observed = True
    say(eng, "[10:00:00] Other (en): Can you connect to our SAP system?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert "hold" not in [r.get("kind") for r in rows(out, "tips")]


def test_hold_line_goes_through_the_brief_guard(tmp_path):
    """PB-107: a line the brief rules out is not shown (the guard cuts its phrase); the answer still comes."""
    eng, prov, out = engine(tmp_path, total=0.02)
    eng.guard_phrase = lambda obj, span=None, drop=False: obj.pop("phrase", None) and None if obj.get("kind") == "hold" \
        else None
    say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert [r["kind"] for r in rows(out, "tips")] == ["tip"]


def test_hold_line_is_never_counted_as_a_tip_after_the_call(tmp_path):
    from livetips_m0.quality import SHOWN_KINDS, first_shown, is_help_now, shown_cards, tip_cards
    eng, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (en): How much does a seat cost?", 1)
    eng.on_request("sos")
    eng.drain(5)
    hold, ans = rows(out, "tips")
    assert is_help_now(ans) and not is_help_now(hold)
    assert tip_cards([hold, ans]) == [] and shown_cards([hold, ans], SHOWN_KINDS) == []
    assert first_shown([hold, ans])[hold["uid"]] == hold["at"], "the window shows the line first under this uid"


def test_hold_line_fits_the_question():
    r = rule()
    by = {k["name"]: k for k in r["kinds"]}
    for q, lang, kind in [("How much does a seat cost?", "en", "number"),
                          ("What is your pricing for 20 seats?", "en", "number"),
                          ("Скільки коштує місце на рік?", "uk", "number"),
                          ("When can you start the pilot?", "en", "time"),
                          ("How long does the rollout take?", "en", "time"),
                          ("Як довго триває впровадження?", "uk", "time"),
                          ("Why do you need admin rights?", "en", "reason"),
                          ("How does the sync work with our CRM?", "en", "reason"),
                          ("Чому вам потрібні права адміністратора?", "uk", "reason"),
                          ("Can you connect to our SAP system?", "en", "question"),
                          ("Ви підтримуєте SAP?", "uk", "question")]:
        got = help_now_hold(q, lang, r)
        want = (by[kind][lang] if kind in by else r[kind][lang])
        assert got == (kind, want), q
    for q in ["What happens to our data when the contract ends?", "Is your documentation up to date?",
              "Can you show me how it looks?", "Чи можна побачити, як це виглядає?"]:
        assert help_now_hold(q, "uk" if re.search("[а-яі]", q) else "en", r)[0] == "question", q
    for q, kind in [("Ok. So when can you start?", "time"), ("Honestly, how much is it?", "number"),
                    ("А коли ви можете почати?", "time"), ("Sounds good. Why that order?", "reason")]:
        assert help_now_hold(q, "uk" if re.search("[а-яі]", q) else "en", r)[0] == kind, q
    assert help_now_hold("", "en", r) == ("other", r["other"]["en"]), "no open question of the other side"
    assert help_now_hold("", "uk", r) == ("other", r["other"]["uk"])
    assert help_now_hold("How much?", "de", r) is None
    assert help_now_hold("How much?", "en", {}) is None


def test_every_hold_line_never_claims_an_answer():
    """Lint of the shipped lines: en and uk for every kind, no number, no yes or no, no em dash, a short sentence."""
    r = rule()
    lines = [(k["name"], k) for k in r["kinds"]] + [("question", r["question"]), ("other", r["other"])]
    claim = re.compile(r"\b(yes|no|sure|of course|definitely|так|ні|звісно|звичайно|авжеж)\b", re.I)
    for name, k in lines:
        for lang in ("en", "uk"):
            s = k[lang]
            assert s and len(s) <= 80, (name, lang)
            assert not re.search(r"\d", s) and chr(0x2014) not in s and not claim.search(s), (name, lang, s)
