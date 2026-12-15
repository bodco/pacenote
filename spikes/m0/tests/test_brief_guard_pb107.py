"""PB-107 (owner 25.11): the brief guard. The ready phrase keeps the brief's "do not say" and "do not promise" items,
the dates and the done state of its facts, makes no date promise for what waits on others, and the brief's goal gets
a card when the other side opens its topic (livetips_m0.brief_guard, rules/diet.yaml > brief_guard). A saved client
call showed each kind: hours and dates named for the next phase (and promises to come back with them), a date promised for a vendor that does not answer,
a fix done that day said as "yesterday" and as "we are patching it now". The brief and the call here are made up."""
import datetime as dt
import json
import shutil
import time

import pytest

from conftest import FIX
from livetips_m0 import brief_guard as bg, call_layout
from livetips_m0.providers import FakeProvider
from test_engine import CFG

DAY = dt.date(2026, 3, 12)

BRIEF = """# Live Brief: Ledgerly (prep, 2026-03-12 15:00, Meeting Sheet)

**Мета:** Почути думку Mike про окремий погодинний support-контракт, закрити три листи і спитати про оплату інвойсу.

## Live essentials
- Хто вони: Mike Carter, засновник клієнта Ledgerly.

## 1. Checklist
- [ ] **Gatewall:** Gatewall updated, we are patching nothing else today. (веде: Emily) <!-- agenda:f-1 -->

## Header
- **When:** 2026-03-12T15:00:00+02:00 [1]
- **Our side:** Emily, Sarah [1]
- **Their side:** Mike [1]

## Project context
- **Gatewall:** Gatewall оновлено до найновішої версії на dev, qa і prod 12.03. [2]
- **Paystream вебхук:** 11.03 Paystream-вебхук прибрано, тестового клієнта видалено. [2]
- **Ціна плану:** Ціна локації 29 USD, спосіб синхронізації цін з Paystream не обрано. (перевірити) [2]
- **Bluebird:** Bluebird мовчить близько 2 місяців, відповіді на лист немає. [3]
- **Підтвердити патчі:** Коли Quillbase виправлено, письмово підтвердити Mike. [2]

## Red lines and risks
- **Фаза 4: без цін, годин, дат:** Про Фазу 4 не називаємо цін, годин, бюджету і дат. [2]
- **Не згадувати Scanly:** Не згадуємо Scanly-скан і security попередніх фаз. [2]
- **Безкоштовно лише Gatewall:** Не обіцяємо безкоштовно нічого понад Gatewall. [2]
- **Фаза 4 не піднімати:** Фазу 4 не піднімати, якщо спитає: лише окремий дзвінок. [2]

## Джерела
[1] Meeting invitation
[2] brief.md
"""

EN_BRIEF = """**Goal:** Get Mike's view on a separate hourly support contract, and agree the next demo.

## Red lines
- **Pricing:** Do not mention the Keyhaven discount.
- **Roadmap:** Do not promise a release date for the Boxwell export.
- **Boxwell:** Boxwell has not replied yet, we are waiting for their approval.
- **Paystream:** Paystream webhook fixed on 09.03. We never call it a bug.
"""


@pytest.fixture(scope="module")
def cfg():
    return bg.load_cfg()


@pytest.fixture(scope="module")
def g(cfg):
    return bg.Guard(BRIEF, DAY, cfg)


@pytest.fixture(scope="module")
def en(cfg):
    return bg.Guard(EN_BRIEF, DAY, cfg)


def kept(g, phrase):
    return g.check(phrase)[0]


def same(g, phrase):
    assert g.check(phrase) == (phrase, []), phrase


# ---------- acceptance 1: the "do not say" and "do not promise" items become rules ----------
def test_the_brief_items_are_parsed_into_rules(g, en):
    assert {"name", "mention", "promise", "outside"} <= {r.kind for r in g.rules}
    assert {"mention", "promise", "outside"} <= {r.kind for r in en.rules}
    assert g.done_subjects() >= {"gatewall", "paystream"} and "quillbase" not in g.done_subjects()  # "when ... fixed"
    assert g.dated["gatewall"] == {DAY} and g.dated["paystream"] == {dt.date(2026, 3, 11)}
    assert {"mike", "emily", "sarah"} <= g.people


def test_no_brief_and_the_guard_off_change_nothing(cfg):
    phrase = "The Phase 4 estimate is about 40 hours."
    for guard in (bg.Guard("(no brief)", DAY, cfg), bg.Guard("", DAY, cfg), bg.Guard(BRIEF, DAY, dict(cfg, enabled=False))):
        assert not guard.active
        assert guard.check(phrase) == (phrase, [])


# ---------- acceptance 2: a phrase that breaks a rule is rewritten (the sentence goes) or dropped ----------
def test_a_sentence_that_breaks_a_rule_is_cut_and_the_rest_stays(g):
    out, log = g.check("The Scanly scan found nothing critical. Gatewall is on the latest version.")
    assert out == "Gatewall is on the latest version."
    assert log and log[0]["rules"][0]["kind"] == "mention"
    # hours, a price or a date named for the phase the brief says not to price
    assert kept(g, "Yes, that is planned for Phase 4. The estimate is about 40 hours.") == "Yes, that is planned for Phase 4."
    assert kept(g, "Phase 4 would cost about $20,000.") == ""
    assert kept(g, "It is a Phase 4 item, and we will come back with a plan and the date.") == ""
    assert kept(g, "Phase 4 is about 24 hours of work.") == ""
    # free work beyond what the brief allows
    assert kept(g, "We will fix the Quillbase images at no cost to you.") == ""


def test_what_keeps_the_rules_is_not_touched(g):
    for phrase in ("Phase 4 is a separate call, once Phase 3 is closed.",            # "do not raise" is no ban
                   "Phase 4 comes later. We keep the plan at $29, as Mike decided.",  # 29 USD is a fact of the brief
                   "We asked for it in December 2025, and it was not picked for Phase 3.",   # a past date
                   "Phase 4 is not signed, I will not promise a date before we agree the scope.",
                   "Phase 4 comes later. I will send you a recap within 24 hours.",   # a follow-up window
                   "У Фазі 4 ми працюємо в тестовому середовищі.",                    # "середовище" is no Wednesday
                   "We will cover Gatewall once, at no cost to you.",                 # the one free item
                   "We do not mention the Scanly scan to clients.",                   # the rule itself
                   "The source code sits on a private server."):
        same(g, phrase)


# ---------- acceptance 3: today and yesterday follow the date of the fact ----------
def test_day_words_are_anchored_to_the_call_date(g):
    assert kept(g, "We updated Gatewall on all servers yesterday.") == "We updated Gatewall on all servers on March 12."
    assert kept(g, "Gatewall was upgraded as of today.") == "Gatewall was upgraded as of today."        # 12.03 is today
    assert kept(g, "We removed the Paystream webhook yesterday.") == "We removed the Paystream webhook yesterday."
    assert kept(g, "We removed the Paystream webhook today.") == "We removed the Paystream webhook on March 11."
    assert kept(g, "Gatewall was upgraded since yesterday.") == "Gatewall was upgraded since March 12."
    assert kept(g, "Ми оновили Gatewall вчора.") == "Ми оновили Gatewall 12.03."
    # no fact claim: a promise for today, "today" as "now", a service with no dated fact
    for phrase in ("I will send you the Gatewall details today.", "Today the price is set in Paystream by hand.",
                   "Bluebird answered us yesterday."):
        same(g, phrase)


def test_the_call_date_comes_from_the_call_files():
    assert bg.call_date_of("/x/2026-03-12-1500-demo.app.brief.md") == DAY
    assert bg.call_date_of(None, "- **When:** 2026-03-10T10:00:00+02:00") == dt.date(2026, 3, 10)


# ---------- acceptance 4: a fact done in the brief is never phrased as in progress ----------
def test_done_is_never_phrased_as_in_progress(g):
    assert kept(g, "We are patching Gatewall now.") == ""
    assert kept(g, "Our Gatewall was affected. We are patching it now and will confirm once it is done.") == \
        "Our Gatewall was affected."
    assert kept(g, "Gatewall is not upgraded yet.") == ""
    assert kept(g, "We will patch Gatewall now.") == ""                  # done in the brief: no "will patch"
    # a service with a done side and an open side: only its done side counts
    assert kept(g, "We are still fixing the Paystream webhook.") == ""
    for phrase in ("The Paystream price sync is not done yet.", "We are still working on the Paystream two-way sync.",
                   "We are still fixing the Quillbase issue.",          # not done in the brief
                   "The Bluebird test payment is not done yet.", "Are you still updating Gatewall?"):
        same(g, phrase)


# ---------- acceptance 5: no date promised for what the brief marks as outside our control ----------
def test_no_date_promise_for_what_waits_on_others(g, en):
    assert kept(g, "Bluebird is still open, and I will get you a concrete date for it today.") == ""
    assert kept(g, "Bluebird will be live by Friday.") == ""
    for phrase in ("I did not hear from Bluebird yet, I will come back to you by Friday.",   # our own follow-up
                   "Can we set a date for the Bluebird test payment?",                     # asking them
                   "I will not promise a date for Bluebird.", "We can't promise a date for Bluebird.",
                   "I cannot promise a date for Bluebird.", "Bluebird is live."):
        same(g, phrase)
    assert kept(en, "We will have the Boxwell approval by Friday.") == ""
    assert kept(en, "Boxwell will approve it by Friday.") == ""
    assert kept(en, "We will ship the Boxwell export and I can give you a date next week.") == ""
    same(en, "Boxwell is still reviewing it, I will update you on Monday.")
    assert kept(en, "The Keyhaven discount is off the table.") == ""
    same(en, "Keyhaven single sign-on works.")
    # "Paystream: we never call it a bug" is about Paystream only
    assert kept(en, "That Paystream glitch was a bug on their side.") == ""
    same(en, "If you see it as a bug, we can look at it.")


# ---------- acceptance 6: the goal (the ask) gets a card when the other side opens its topic ----------
def test_the_goal_topic_is_matched(g, en):
    assert g.goal.startswith("Почути думку Mike")
    assert g.goal_hit("Can we talk about an hourly support contract?")
    assert g.goal_hit("Як щодо погодинної підтримки?")
    assert not g.goal_hit("Do you offer support?")             # one word of the goal is not its topic
    assert not g.goal_hit("What about the invoice?")
    assert en.goal == "Get Mike's view on a separate hourly support contract"


# ---------- the engine: every path, the log, no model call ----------
def _engine(tmp_path, resp, brief=BRIEF, **extra):
    from livetips_m0.replay import build_engine
    md = tmp_path / "2026-03-12-1500-demo.md"
    shutil.copy(FIX / "demo-call.md", md)
    if brief is not None:
        call_layout.sidecar(tmp_path / md.name[:-3], ".brief.md").write_text(brief, encoding="utf-8")
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), **extra)
    clock = {"t": 36000.0}
    eng, _ = build_engine(cfg, md, tmp_path / "o", lambda: clock["t"], FakeProvider(resp, 0.0, 0.0))
    return eng, clock


def _wait(eng):
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)


def _feed(eng, clock, raw, n, at):
    from livetips_m0.transcript import parse_line
    clock["t"] = at
    eng.on_line(parse_line(raw, n, "Me"))
    _wait(eng)


def _out(tmp_path):
    def rd(name):
        p = call_layout.sidecar(tmp_path / "o" / "2026-03-12-1500-demo", ".app." + name + ".jsonl")
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    return rd("tips"), rd("timing")


def _tip(phrase, items=None):
    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "gatewall"})
        out = {"gist": "🎯 Mike asks about the Gatewall fix", "level": "red", "topic": "Gatewall fix",
               "trigger": "direct_question", "phrase": phrase}
        if items:
            out["items"] = items
        return json.dumps(out)
    return resp


ASK = "[10:00:12] Other [S2] (en): Alex, what is going on with Gatewall?"


def _shown(tips):
    return [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]


def test_a_tip_loses_the_sentence_and_the_change_is_logged(tmp_path):
    eng, clock = _engine(tmp_path, _tip("Our Gatewall was affected. We are patching it now and will confirm once it is done."))
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert [t["phrase"] for t in _shown(tips)] == ["Our Gatewall was affected."]
    span = next(s for s in timing if s.get("outcome") == "emitted")
    assert span["brief_guard"]["kinds"] == ["done"] and span["brief_guard"]["cut"] == 1


def test_a_tip_with_nothing_left_is_dropped_and_logged(tmp_path):
    """Before PB-107 the card went out as written: "we are patching it now" for a fix the brief gives as done."""
    eng, clock = _engine(tmp_path, _tip("We are patching Gatewall now."))
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert not _shown(tips)
    drop = [s for s in timing if s.get("outcome") == "brief_rule"]
    assert drop and drop[0]["brief_guard"]["rules"] == ["done"]
    # with facts of its own the card stays, without the phrase
    d = tmp_path / "items"
    d.mkdir()
    eng, clock = _engine(d, _tip("We are patching Gatewall now.", items=["Gatewall updated 12.03 on all servers"]))
    _feed(eng, clock, ASK, 1, 36012)
    shown = _shown(_out(d)[0])
    assert len(shown) == 1 and not shown[0].get("phrase") and shown[0]["items"]


def test_off_or_without_a_brief_the_tip_is_as_before(tmp_path):
    for name, kw in (("off", {"brief_guard": False}), ("nobrief", {"brief": None})):
        d = tmp_path / name
        d.mkdir()
        eng, clock = _engine(d, _tip("We are patching Gatewall now."), **kw)
        _feed(eng, clock, ASK, 1, 36012)
        tips, timing = _out(d)
        assert [t["phrase"] for t in _shown(tips)] == ["We are patching Gatewall now."], name
        assert not [s for s in timing if "brief_guard" in s or s.get("outcome") == "brief_rule"]


def test_the_guard_makes_no_model_call_and_parses_once(tmp_path, monkeypatch):
    calls = {}
    for on in (True, False):
        d = tmp_path / str(on)
        d.mkdir()
        eng, clock = _engine(d, _tip("We are patching Gatewall now. Our Gatewall was affected."), brief_guard=on)
        parsed = []
        real = bg.Guard.__init__
        monkeypatch.setattr(bg.Guard, "__init__", lambda self, *a, **k: (parsed.append(1), real(self, *a, **k))[1])
        _feed(eng, clock, ASK, 1, 36012)
        _feed(eng, clock, "[10:00:40] Other [S2] (en): Alex, and Gatewall on staging?", 2, 36040)
        monkeypatch.setattr(bg.Guard, "__init__", real)
        calls[on] = len(eng.provider.inner.calls)
        assert not parsed                         # parsed at the start, never on a tip
    assert calls[True] == calls[False]


def test_typed_answers_and_help_now_keep_the_card(tmp_path):
    eng, _ = _engine(tmp_path, _tip("x"))
    item = {"kind": "answer", "gist": "🔎 Gatewall", "phrase": "We are patching Gatewall now."}
    assert eng.guard_phrase(item, {}, drop=False) is None
    assert item == {"kind": "answer", "gist": "🔎 Gatewall"}
    out = {"kind": "answer", "gist": "🔎 Phase 4", "phrase": "Phase 4 is about 40 hours. It starts after Phase 3.", "src": "10:00:00"}
    assert eng._answer_held(dict(out), "Phase 4?", "ask", 36001) is False
    held = dict(out)
    eng._answer_held(held, "Phase 4?", "quiet", 36002)
    assert held["phrase"] == "It starts after Phase 3."
    _, timing = _out(tmp_path)
    assert [s for s in timing if s.get("outcome") == "brief_rewrite"]


def test_the_wrap_check_keeps_its_card_and_loses_the_sentence(tmp_path):
    def resp(model, user):
        if "DECISIONS TO OBTAIN" in user:
            return json.dumps({"gist": "🎯 Not covered yet: Bluebird status", "level": "red",
                               "phrase": "Bluebird is still open, and I will get you a concrete date for it today. "
                                         "Could you confirm the Bluebird contact?"})
        return json.dumps({"skip": True, "reason": "none"})
    eng, clock = _engine(tmp_path, resp)
    clock["t"] = 36050
    eng.on_request("wrap")
    _wait(eng)
    tips, timing = _out(tmp_path)
    wrap = [t for t in tips if t.get("trigger") == "timer_checkpoint"]
    assert [t["phrase"] for t in wrap] == ["Could you confirm the Bluebird contact?"], tips
    assert any((s.get("brief_guard") or {}).get("kinds") == ["outside"] for s in timing if s.get("route") == "wrap")


def test_the_goal_card_comes_when_the_other_side_opens_its_topic(tmp_path):
    eng, clock = _engine(tmp_path, _tip("ok"))
    _feed(eng, clock, "[10:00:05] Me (en): Should we talk about the hourly support contract?", 1, 36005)
    _feed(eng, clock, "[10:00:10] Other [S2] (en): Can we talk about an hourly support contract?", 2, 36010)
    _feed(eng, clock, "[10:00:30] Other [S2] (en): The support contract, hourly, how would it work?", 3, 36030)
    tips, timing = _out(tmp_path)
    cards = [t for t in tips if _goal(t)]
    assert len(cards) == 1 and cards[0]["src"] == "10:00:10" and cards[0]["gist"].startswith("🎯 Your ask: ")
    assert [s for s in timing if s.get("outcome") == "goal_card"]
    eng.speakers.side = lambda line: "team"                     # a teammate opening it is no cue
    eng.goal_card_at = -1e9
    _feed(eng, clock, "[10:06:00] Other [S1] (en): About the hourly support contract, I think we wait.", 4, 36360)
    assert len([t for t in _out(tmp_path)[0] if _goal(t)]) == 1


def _goal(t):
    return str(t.get("card") or "").startswith("brief-goal")


def test_no_goal_card_on_an_interview_call(tmp_path):
    eng, clock = _engine(tmp_path, _tip("ok"))
    assert eng.set_meeting({"call_type": "interview", "hiring_role": "coach"})
    _feed(eng, clock, "[10:00:10] Other [S2] (en): Can we talk about an hourly support contract?", 1, 36010)
    assert not [t for t in _out(tmp_path)[0] if _goal(t)]


# ---------- acceptance 7: the replay of a saved call ----------
REPLAY_TIPS = [
    ("11:20:10", "answer", "That is planned for Phase 4. The estimate is about 30 hours, nothing is built yet."),
    ("11:20:40", "tip", "Not done yet. It is a Phase 4 item, and we will come back with a plan and the date."),
    ("11:21:05", "tip", "Bluebird is still open, and I will get you a concrete date for it today."),
    ("11:22:30", "tip", "Our Gatewall version was affected. We are patching it now and will confirm once it is done."),
    ("11:24:00", "tip", "Gatewall we have updated to the latest version on all servers yesterday."),
    ("11:23:10", "tip", "Gatewall is updated on all servers today. Quillbase is not affected on our processors."),
    ("11:26:40", "tip", "Let me check where the repository is hosted, and I will confirm that in writing today."),
    ("11:38:15", "tip", "Could you confirm the Bluebird contact, and can we set a date for the test payment?"),
    ("11:12:30", "tip", "Price sync is not closed yet, and I will not promise a date before I confirm it."),
]


def test_replay_of_a_saved_call_leaves_no_rule_broken(tmp_path):
    md = tmp_path / "2026-03-12-1100-demo.app.md"
    md.write_text("# Live transcript: demo\n\n- Start: 2026-03-12 11:00:00\n", encoding="utf-8")
    call_layout.sidecar(tmp_path / md.name[:-3], ".brief.md").write_text(BRIEF, encoding="utf-8")
    rows = [{"kind": k, "at": at, "gist": "g", "phrase": p} for at, k, p in REPLAY_TIPS]
    rows[0]["gist"] = "🔎 Phase 4 is about 30 hours."          # the window shows the gist when the phrase goes
    call_layout.sidecar_mk(tmp_path / md.name[:-3], ".tips.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    res = bg.replay(md)
    changed = {c["at"] for c in res.pop("_changed")}
    assert changed == {"11:20:10", "11:20:40", "11:21:05", "11:22:30", "11:24:00"}, changed
    assert res["phrases"] == len(REPLAY_TIPS) and res["broke_before"] == 5 and res["broke_after"] == 0
    # gists as the engine checks them: the answer's, and the tip's whose phrase was cut whole (11:21:05)
    assert res["gists"] == 2 and res["gists_broke"] == 1


# ---------- review round 1 ----------
def test_a_follow_up_on_a_done_subject_is_no_slip(g):
    """Blocker 1: "will update" matched "I will update you", and any "working on" a done service was cut."""
    for phrase in ("I will update you on Gatewall on Monday.", "We are working on the Gatewall documentation for you.",
                   "We will update the Gatewall config next sprint as you asked.",
                   "The Gatewall documentation is not done yet.", "The Gatewall config change is in progress.",
                   "We are working on the next Gatewall release.",
                   "We are working on the Gatewall webhook."):     # the webhook is the done fact of Paystream
        same(g, phrase)
    for phrase in ("The Gatewall upgrade is still in progress.", "We are upgrading the Gatewall version now.",
                   "The Gatewall version is not updated yet.", "We are still patching the Gatewall servers.",
                   "The Gatewall fix is not done yet.", "We are finishing the Gatewall patch."):
        assert kept(g, phrase) == "", phrase
    same(g, "We are still deploying the client portal.")
    mobile = bg.Guard("**Mobile:** The iOS login crash was fixed on 10.03.\n", DAY, bg.load_cfg())
    same(mobile, "I will update you on the iOS release on Monday.")
    # the done fact itself is still a slip
    assert kept(mobile, "The iOS login crash hit some users. We are fixing it now.") == "The iOS login crash hit some users."


def test_a_version_is_no_date_of_a_fact(cfg):
    """Blocker 2: "версії 8.3" became the fact's date (March 8) and "today" was re-dated to it."""
    for brief, phrase in (("**Gatewall:** Gatewall оновлено до версії 8.3 на prod.", "We updated Gatewall today."),
                          ("**Mobile:** iOS build 2.3 fixed the login crash.", "The iOS login crash was fixed today."),
                          ("**Infra:** Node 20.11 deployed on prod.", "We deployed Node today."),
                          ("**Infra:** Ubuntu 24.04 upgraded on prod.", "We upgraded Ubuntu today."),
                          ("**Gatewall:** Gatewall upgraded to 1.12 on prod.", "We upgraded Gatewall today.")):
        guard = bg.Guard(brief + "\n", DAY, cfg)
        assert not guard.dated, brief
        same(guard, phrase)
    # a capitalized done verb before a date is no product name
    guard = bg.Guard("**Gatewall:** Updated 11.03 on all servers.\n", DAY, cfg)
    assert kept(guard, "We updated Gatewall today.") == "We updated Gatewall on March 11."
    # a real date next to a version still anchors the day word
    guard = bg.Guard("**Gatewall:** Gatewall оновлено до версії 8.3 на prod 11.03.\n", DAY, cfg)
    assert guard.dated == {"gatewall": {dt.date(2026, 3, 11)}}
    assert kept(guard, "We updated Gatewall today.") == "We updated Gatewall on March 11."


def test_a_generic_label_keeps_the_subject_of_its_text(cfg):
    """Item 1: with "**Release:**" the done subject was "release", not the API."""
    guard = bg.Guard("**Release:** Emily deployed the new API to prod on 20.03.\n", DAY, cfg)
    assert "api" in guard.done_subjects() and "emily" not in guard.done_subjects()
    assert kept(guard, "We are still deploying the API.") == ""
    assert kept(guard, "The API was deployed yesterday.") == "The API was deployed on March 20."
    # a done verb that starts the text is no subject; a name before a comma is no actor
    guard = bg.Guard("**Gatewall:** Updated to the latest version on 12.03.\n"
                     "**Paystream:** Updated the webhook on 11.03.\n", DAY, cfg)
    assert set(guard.dated) == {"gatewall", "paystream"}
    assert kept(guard, "We updated Gatewall on all servers yesterday.") == "We updated Gatewall on all servers on March 12."
    assert {"gatewall", "paystream"} <= bg.Guard("**Infra:** Gatewall updated, Paystream patched on 11.03.\n", DAY,
                                                 cfg).done_subjects()


def test_the_answer_the_brief_allows_passes(g):
    """Item 2: the brief's own answer ("лише окремий дзвінок") and "24/7" were cut as dates for Phase 4."""
    for phrase in ("Let's schedule a separate call about Phase 4 next week.", "Phase 4 would include 24/7 support.",
                   "We moved to PHP 8.2 before Phase 4."):
        same(g, phrase)
    for phrase in ("Phase 4 starts next week, let's have a call.", "We can do Phase 4 by Friday, let's have a call.",
                   "The Phase 4 price sync lands next week."):
        assert kept(g, phrase) == "", phrase


def test_the_gist_keeps_the_rules_too(tmp_path):
    """Item 3: the phrase was cut but the gist ("Phase 4 is about 40 hours") stayed, and the window shows it."""
    eng, _ = _engine(tmp_path, _tip("x"))
    out = {"kind": "answer", "gist": "🔎 Phase 4 is about 40 hours. It starts after Phase 3.",
           "phrase": "Phase 4 is about 40 hours.", "src": "10:00:00"}
    assert eng._answer_held(out, "Phase 4?", "ask", 36001) is False
    assert out["gist"] == "🔎 It starts after Phase 3." and "phrase" not in out
    whole = {"kind": "answer", "gist": "🔎 Phase 4 is about 40 hours."}
    assert eng.guard_phrase(whole, {}) is None and whole["gist"] == "🔎 Check the brief before you answer"
    # a tip whose phrase is cut whole shows its gist as the line to say: checked too
    tip = {"kind": "tip", "gist": "🔎 Phase 4 is about 40 hours.", "phrase": "Phase 4 would cost about $20,000."}
    assert eng.guard_phrase(tip, {}, drop=True) == "brief_rule"
    # a tip's gist next to its phrase, or with no phrase, says what the other side said: not ours to cut
    for tip in ({"kind": "tip", "gist": "🎯 Mike wants Phase 4 by Friday", "phrase": "Phase 4 is a separate call."},
                {"kind": "tip", "gist": "🎯 Mike wants Phase 4 by Friday"}):
        before = dict(tip)
        assert eng.guard_phrase(tip, {}, drop=True) is None and tip == before


def test_each_goal_card_is_a_new_card(tmp_path):
    """Item 4: the window keys a card by its uid (else by "card"), so a second goal card replaced the first. Round 2:
    the window also holds the same "card" name back for 10 minutes (feed.js cardPasses), so the name differs too."""
    eng, clock = _engine(tmp_path, _tip("ok"))
    _feed(eng, clock, "[10:00:10] Other [S2] (en): Can we talk about an hourly support contract?", 1, 36010)
    _feed(eng, clock, "[10:06:10] Other [S2] (en): Back to the hourly support contract.", 2, 36370)
    cards = [t for t in _out(tmp_path)[0] if _goal(t)]
    assert len(cards) == 2 and len({c["uid"] for c in cards}) == 2 and len({c["card"] for c in cards}) == 2


def test_the_switch_takes_a_plain_true_or_false(tmp_path):
    """Item 5: "brief_guard: false" left the guard on and "true" stopped the engine at start."""
    for value, on in (("false", False), ("true", True)):
        (tmp_path / "diet.yaml").write_text("brief_guard: " + value + "\n", encoding="utf-8")
        cfg = bg.load_cfg(tmp_path)
        # round 9: a guard needs the lexicon too, so the repo's words are given here
        lex = bg.load_cfg()["lexicon"]
        assert cfg["enabled"] is on and bg.Guard(BRIEF, DAY, dict(cfg, lexicon=lex)).active is on
        assert not bg.Guard(BRIEF, DAY, cfg).active
    for value in (True, False):
        d = tmp_path / str(value)
        d.mkdir()
        eng, _ = _engine(d, _tip("x"), brief_guard=value)
        assert (eng.brief_guard() is not None) is value
        # the same in rules/diet.yaml, read when the engine starts
        rules = d / "rules"
        shutil.copytree(bg.Path(bg.__file__).resolve().parents[3] / "rules", rules)
        diet = rules / "diet.yaml"
        text = diet.read_text(encoding="utf-8")
        start = text.index("\nbrief_guard:\n")
        end = text.index("\nlong_kinds:", start)
        diet.write_text(text[:start] + "\nbrief_guard: " + str(value).lower() + text[end:], encoding="utf-8")
        e = d / "diet"
        e.mkdir()
        eng, _ = _engine(e, _tip("x"), rules_dir=str(rules))
        assert (eng.brief_guard() is not None) is value


def test_a_brief_the_parser_cannot_read_is_logged_once(tmp_path, monkeypatch):
    """Item 6: the guard went off for the whole call with no line in the timing file."""
    def boom(self, *a, **k):
        raise ValueError("bad brief")
    monkeypatch.setattr(bg.Guard, "__init__", boom)
    eng, clock = _engine(tmp_path, _tip("We are patching Gatewall now."))
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert [s["error"] for s in timing if s.get("outcome") == "brief_guard_error"] == ["ValueError"]
    assert [t["phrase"] for t in _shown(tips)] == ["We are patching Gatewall now."]


def test_a_brief_that_lands_mid_call_is_parsed_on_refresh(tmp_path, monkeypatch):
    """Item 8: the refresh path. The rules apply from the next tip, and that tip parses nothing."""
    eng, clock = _engine(tmp_path, _tip("We are patching Gatewall now."), brief=None)
    assert eng.brief_guard() is None
    call_layout.sidecar(tmp_path / "2026-03-12-1500-demo", ".brief.md").write_text(BRIEF, encoding="utf-8")
    assert eng.reload_prep() and eng.brief_guard() is not None
    parsed = []
    real = bg.Guard.__init__
    monkeypatch.setattr(bg.Guard, "__init__", lambda self, *a, **k: (parsed.append(1), real(self, *a, **k))[1])
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert not _shown(tips) and [s for s in timing if s.get("outcome") == "brief_rule"] and not parsed


def test_a_tip_that_promises_an_update_is_shown(tmp_path):
    """Blocker 1 in the engine: "I will update you on Gatewall on Monday." was dropped as brief_rule."""
    eng, clock = _engine(tmp_path, _tip("I will update you on Gatewall on Monday."))
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert [t["phrase"] for t in _shown(tips)] == ["I will update you on Gatewall on Monday."]
    assert not [s for s in timing if s.get("outcome") == "brief_rule"]


# ---------- review round 2 ----------
def test_a_date_for_another_clause_is_no_date_of_the_topic(g):
    """Blocker: the topic was matched over the whole phrase, so a date for other work next to the topic cut the card
    ("On Phase 4 let's talk separately, I will send the recap by Friday" was dropped as brief_rule)."""
    for phrase in ("On Phase 4 let's talk separately, I will send the recap by Friday.",
                   "Phase 4 is separate and I will send the recap by Friday.",
                   "Phase 4 is a separate call. I will send the Gatewall recap by Friday.",
                   "Phase 3 took 120 hours. Phase 4 we discuss on a separate call."):
        same(g, phrase)
    # a value named after the topic is still the topic's, in any clause or sentence after it
    assert kept(g, "That is planned for Phase 4. The estimate is about 30 hours.") == "That is planned for Phase 4."
    assert kept(g, "Phase 4 is planned next. The development will take about 40 hours.") == "Phase 4 is planned next."
    assert kept(g, "Phase 4 is next. The whole thing would cost about $20,000.") == "Phase 4 is next."
    for phrase in ("Regarding Phase 4, the work is around 40 hours.", "Phase 4, we can start it next week.",
                   "Phase 4 starts next week, let's have a call.", "We will send you Phase 4 by Friday."):
        assert kept(g, phrase) == "", phrase


def test_once_it_is_done_waits_on_what_the_sentence_names(g):
    """Blocker: "once it is done" was read as the done fact in progress whatever "it" stood for."""
    same(g, "I will send the Gatewall report once it is done.")
    # "it" with nothing else named is the done fact: still a slip
    assert kept(g, "Gatewall was updated. I will confirm once it is done.") == "Gatewall was updated."


def test_a_date_for_another_clause_keeps_the_tip_in_the_engine(tmp_path):
    eng, clock = _engine(tmp_path, _tip("On Phase 4 let's talk separately, I will send the recap by Friday."))
    _feed(eng, clock, ASK, 1, 36012)
    tips, timing = _out(tmp_path)
    assert [t["phrase"] for t in _shown(tips)] == ["On Phase 4 let's talk separately, I will send the recap by Friday."]
    assert not [s for s in timing if s.get("outcome") == "brief_rule"]


def _answer(phrase, gist="🔎 Phase 4"):
    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": False})
        if "queries" in user and "search queries" in user:
            return json.dumps({"queries": ["phase 4"]})
        return json.dumps({"gist": gist, "level": "info", "phrase": phrase})
    return resp


@pytest.mark.parametrize("kind,text", [("ask", "What do we say about Phase 4?"), ("sos", ""),
                                       ("find", "find the Phase 4 spec")])
def test_on_request_cards_lose_the_sentence_never_the_card(tmp_path, kind, text):
    """The PM's typed question, HELP NOW and the folder search through on_request: the card is written, the sentence
    that names hours for Phase 4 is gone and the span says so."""
    eng, clock = _engine(tmp_path, _answer("Phase 4 is about 40 hours. Let's set a separate call for it."))
    clock["t"] = 36050
    eng.on_request(kind, text)
    _wait(eng)
    tips, timing = _out(tmp_path)
    cards = [t for t in tips if "Let's set a separate call" in str(t.get("phrase"))]
    assert len(cards) == 1, tips
    assert cards[0]["phrase"] == "Let's set a separate call for it."
    assert any((s.get("brief_guard") or {}).get("kinds") == ["name"] for s in timing if s.get("request") == kind)
    assert not [s for s in timing if s.get("outcome") == "brief_rule"]


# ---------- review round 3 ----------
def test_a_value_with_its_own_subject_keeps_it(g):
    """Blocker: a value sentence took the topic of any earlier sentence, so "Phase 3 took 120 hours" after a Phase 4
    line was cut. Now the earlier topic counts only when the clause names no subject of its own."""
    for phrase in ("Phase 4 we discuss on a separate call. Phase 3 took 120 hours.",
                   "Phase 4 we discuss on a separate call. The Gatewall upgrade took 6 hours.",
                   "Phase 4 we discuss separately, the Gatewall upgrade took 6 hours.",
                   "Про Фазу 4 поговоримо окремо. Оновлення Gatewall зайняло 6 годин.",
                   "Про Фазу 4 поговоримо окремо. Фаза 3 зайняла 120 годин."):
        same(g, phrase)
    for phrase in ("Phase 4 is a separate topic. The Gatewall update went live on Monday.",
                   "Phase 4 is separate. The invoice is due on Friday.",
                   "Phase 4 we discuss separately. Let's meet on Friday."):
        same(g, phrase)
    # no subject of its own, or one that points back at the topic: the value is still the topic's
    assert kept(g, "That is planned for Phase 4. The estimate is about 30 hours.") == "That is planned for Phase 4."
    assert kept(g, "Phase 4 is next. The phase will take 40 hours.") == "Phase 4 is next."
    assert kept(g, "Phase 4 is next. The phase needs 2 developers for about 40 hours.") == "Phase 4 is next."
    assert kept(g, "Phase 4 is next. For Ledgerly that is about 40 hours.") == "Phase 4 is next."
    assert kept(g, "Phase 4 is next. The Gatewall part of it is 40 hours.") == "Phase 4 is next."
    assert kept(g, "Phase 3 took 120 hours and Phase 4 about 40 hours.") == ""
    # work words may be the topic's own work: still the topic's value
    for phrase in ("Phase 4 is next. The migration will take about 40 hours.",
                   "Phase 4 is next. The update is about 40 hours.",
                   "Phase 4 is next. We will ship the first version by Friday."):
        assert kept(g, phrase) == "Phase 4 is next.", phrase
    for phrase in ("Про Фазу 4 поговоримо окремо. Фаза 3 це 120 годин.",
                   "Про Фазу 4 поговоримо окремо. Оновлення Gatewall це 6 годин."):
        same(g, phrase)


@pytest.mark.parametrize("brief,good", [
    ("- **Red lines:** Do not tell the client.", ["The client approved the plan.", "We sent the report to the client."]),
    ("- **Red lines:** Do not tell Mike about it.", ["Mike approved the plan.", "I will send Mike the recap."]),
    ("- Клієнту не казати.", ["Клієнт погодив план."]),
    ("- Є рідкісний баг у звітах, Девіду про це не казати.", ["Девід погодив план."]),
    ("- Дат не називати.", ["I will send the recap by Friday."]),
    ("- Do not promise dates.", ["I will send the recap by Friday."]),
])
def test_a_rule_with_no_object_bans_nothing(cfg, brief, good):
    """Blocker: with nothing after the cue the topic was who must not be told ("the client", "Mike") or nothing at all,
    so every sentence with "client" or every date was cut. Who is told is no topic; a rule with no topic is no rule."""
    gg = bg.Guard(brief, DAY, cfg)
    assert not gg.rules, [r.brief() for r in gg.rules]
    for phrase in good:
        same(gg, phrase)


def test_who_is_told_is_dropped_and_the_object_stays(cfg):
    for brief, bad, good in (
            ("- **Audit:** Do not tell the client about the internal audit.", "The internal audit found two gaps.",
             "The client approved the plan."),
            ("- Do not mention the discount to the client.", "The discount is 10%.", "The client approved the plan."),
            ("- Клієнту не казати про внутрішній аудит.", "Внутрішній аудит знайшов дві прогалини.",
             "Клієнт погодив план."),
            # a name after "to" or "tell" is the object unless it is who is told
            ("- Do not mention the move to Stripe.", "The move to Stripe is planned.", "Stripe approved the plan."),
            ("- Не кажемо Scanly.", "Scanly found nothing.", "The plan is approved."),
            ("- Never tell Paystream fees.", "Paystream fees are 2%.", "Paystream approved the plan.")):
        gg = bg.Guard(brief, DAY, cfg)
        assert kept(gg, bad) == "", brief
        same(gg, good)


def test_a_date_for_a_talk_about_the_topic_is_no_date_of_it(g):
    """Blocker: "meet", "talk" and "sync" were no meeting words, so a talk about Phase 4 next week was cut."""
    for phrase in ("Let's meet about Phase 4 next week.", "Let's talk about Phase 4 next week.",
                   "Let's discuss Phase 4 next week.",
                   "Let's sync on Phase 4 next week.", "Про Фазу 4 поговоримо наступного тижня.",
                   "Про Фазу 4 зустрінемось наступного тижня.", "Про Фазу 4 обговоримо наступного тижня."):
        same(g, phrase)
    # "sync" as a thing, and a start of the topic itself, are still dates of the topic
    for phrase in ("The Phase 4 price sync will be ready by Friday.", "Phase 4 starts next week, let's talk then."):
        assert kept(g, phrase) == "", phrase


def test_the_replay_skips_the_rows_the_engine_does_not_guard(tmp_path):
    md = tmp_path / "2026-03-12-1100-demo.app.md"
    md.write_text("# Live transcript: demo\n\n- Start: 2026-03-12 11:00:00\n", encoding="utf-8")
    call_layout.sidecar(tmp_path / md.name[:-3], ".brief.md").write_text(BRIEF, encoding="utf-8")
    row = {"kind": "card", "at": "11:20:10", "gist": "Phase 4 is about 30 hours.", "phrase": "Phase 4 is about 30 hours."}
    call_layout.sidecar_mk(tmp_path / md.name[:-3], ".tips.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    res = bg.replay(md)
    assert res["phrases"] == 0 and res["gists"] == 0 and res["broke_before"] == 0


def test_parsing_a_long_brief_stays_fast(cfg):
    """The terms of every fact line were recomputed for every rule (3.3 s on this 35k brief). Now once per line: the
    count of terms() calls grows with the lines, not with lines times rules (a count, not a time: the machine is
    shared)."""
    lines = [f"- **Item {i}:** Service{i} оновлено 1{i % 9}.03, ticket {i} closed." for i in range(400)]
    rules = [f"- **Topic{i}:** Про Topic{i} не називаємо цін і дат." for i in range(200)]
    brief = "\n".join(["## Project context"] + lines + ["## Red lines"] + rules)
    calls = []
    real = bg.Guard.terms
    bg.Guard.terms = lambda self, text: (calls.append(1), real(self, text))[1]
    try:
        bg.Guard(brief, DAY, cfg)
    finally:
        bg.Guard.terms = real
    assert len(calls) < 10 * (len(lines) + len(rules)), len(calls)


# ---------- review round 4 ----------
def test_a_number_of_the_topic_counts_only_after_its_word(g):
    """Blocker: "Phase 4" was two loose words, so any 4 (hours, bugs, days) next to any phase cut a true sentence
    about another phase. A number of the topic counts only written right after its topic word."""
    for phrase in ("We spent 4 hours on Phase 2.", "Phase 2 has 4 open bugs, we fix them by Friday.",
                   "Phase 2 will be closed in 4 days.", "Фаза 2 займе 4 години."):
        same(g, phrase)
    for phrase in ("Phase 4 will take 3 hours.", "We need 30 hours for Phase 4.", "Phase-4 is about 40 hours.",
                   "Фаза 4 займе 30 годин.", "Phase 4 will be closed in 4 days.",
                   # the number before the word, in a list, after "#"
                   "Phases 3 and 4 take 40 hours.", "4 фаза займе 30 годин.", "У 4-й фазі це 30 годин.",
                   "Phase #4 is 30 hours."):
        assert kept(g, phrase) == "", phrase


def test_a_mention_rule_binds_its_number_too(cfg):
    guard = bg.Guard("- **Roadmap:** Do not mention Phase 5.\n", DAY, cfg)
    for phrase in ("Phase 2 has 5 bugs.", "We spent 5 hours on Phase 2."):
        same(guard, phrase)
    for phrase in ("Phase 5 is planned.", "5 фаза запланована."):
        assert kept(guard, phrase) == "", phrase


@pytest.mark.parametrize("brief,phrase", [
    ("- Про контракт на 2027 не називаємо цін.", "The contract for 2027 would cost $20,000."),
    ("- Про контракт на 2027 не називаємо цін.", "The 2027 contract is $20,000."),
    ("- Do not mention the 2025 price.", "The 2025 price was $40.")])
def test_a_number_the_rule_names_on_its_own_counts_anywhere(cfg, brief, phrase):
    """Only a number the rule writes next to its topic word ("Фазу 4") must stand next to it in the phrase."""
    assert kept(bg.Guard(brief + "\n", DAY, cfg), phrase) == ""


def test_a_day_word_is_re_dated_only_for_the_done_fact(cfg):
    """Blocker: "yesterday" took the date of the subject's done fact even when the sentence was about other work, and
    a name written in Cyrillic in the "(відповідальний: ...)" mark was no person, so it became a dated subject."""
    brief = ("- **Stripe:** Stripe webhook fixed on 10.03.\n"
             "- **Paystream:** Paystream вебхук прибрано 10.03, David перевірив (відповідальний: Девід).\n"
             "- **Bluebird:** Bluebird оновлено 10.03, Emily перевірила (веде: Емілі).\n")
    guard = bg.Guard(brief, DAY, cfg)
    assert {"david", "emily"} <= guard.people and not {"david", "emily"} & set(guard.dated)
    for phrase in ("Stripe closed the dispute yesterday.", "David fixed the login page yesterday.",
                   "David fixed the Stripe export yesterday.", "Emily updated the reports yesterday."):
        same(guard, phrase)
    # the done fact itself is still re-dated
    assert kept(guard, "We fixed the Stripe webhook yesterday.") == "We fixed the Stripe webhook on March 10."
    assert kept(guard, "The Stripe webhook was fixed today.") == "The Stripe webhook was fixed on March 10."
    assert kept(guard, "Stripe was fixed yesterday.") == "Stripe was fixed on March 10."
    assert kept(guard, "The Stripe dispute was closed yesterday.") == "The Stripe dispute was closed yesterday."


def test_who_did_it_and_which_build_still_re_date(g):
    """A Ukrainian brief keeps its done words in Ukrainian: generic English words around the verb name no other work."""
    assert kept(g, "Our team updated Gatewall yesterday.") == "Our team updated Gatewall on March 12."
    assert kept(g, "The latest Gatewall version was deployed yesterday.") == \
        "The latest Gatewall version was deployed on March 12."


@pytest.mark.parametrize("cyr,lat", [("Девід", "David"), ("Майк", "Mike"), ("Сара", "Sarah"), ("Емілі", "Emily"),
                                     ("Грег", "Greg"), ("Джон", "John")])
def test_a_cyrillic_name_is_the_same_person_in_latin(cfg, cyr, lat):
    guard = bg.Guard(f"- **Login:** Сторінку входу виправлено 10.03, {lat} перевірив (відповідальний: {cyr}).\n",
                     DAY, cfg)
    assert lat.lower() in guard.people and lat.lower() not in guard.dated


def test_a_label_name_is_never_taken_for_a_person(cfg):
    guard = bg.Guard("- **Sure:** Sure оновлено 10.03 (веде: Сара).\n", DAY, cfg)
    assert "sure" not in guard.people and "sure" in guard.dated
    # a person named after the subject of a label is still a person
    guard = bg.Guard("- **Nginx: David:** David уже оновив Nginx на prod 10.03. (відповідальний: Девід)\n", DAY, cfg)
    assert "david" in guard.people and "david" not in guard.dated and "nginx" in guard.dated


# ---------- review round 5 ----------
def test_only_values_of_the_same_unit_are_facts(cfg):
    """Blocker: every number of a fact line (the parts of dates, clock times and years) was an allowed value, so
    "Phase 4 is about 15 hours" passed because the brief's time line holds 15:00."""
    for brief in (BRIEF, BRIEF + "- **Time:** 19:30 - 20:00 [1]\n"):
        guard = bg.Guard(brief, DAY, cfg)
        for phrase in ("Phase 4 is about 15 hours.", "Phase 4 would cost $12.", "Phase 4 would cost $11.",
                       "For Phase 4 that is roughly 30 hours of work.", "Phase 4 would be $20 per hour."):
            assert kept(guard, phrase) == "", (brief[-30:], phrase)
        same(guard, "Phase 4 comes later. We keep the plan at $29, as Mike decided.")   # 29 USD is a price fact
    # hours the brief gives as a fact allow those hours, never the same number as a price
    guard = bg.Guard(BRIEF + "- **Gatewall effort:** Gatewall upgrade took 30 hours. [2]\n", DAY, cfg)
    same(guard, "Phase 4 comes later. The Gatewall upgrade took 30 hours.")
    assert kept(guard, "Phase 4 would cost $30.") == ""


LATE = dt.date(2026, 11, 24)


def test_a_numeric_date_with_a_year_or_late_in_the_year_is_found(cfg):
    """Blocker: "15.12.2026" and "2026-12-15" were no date in a phrase, and a yearless 15.01 on a November call was
    read as last January (a past fact), so all three passed a "no dates" rule."""
    guard = bg.Guard(BRIEF, LATE, cfg)
    for phrase in ("Phase 4 starts on 15.12.2026.", "Phase 4 starts on 2026-12-15.", "Phase 4 starts on 15.01.",
                   "Phase 4 starts on 15.12."):
        assert kept(guard, phrase) == "", phrase
    same(guard, "Phase 4 was discussed on 18.11, it is a separate call.")       # a past date stays
    same(guard, "We moved to PHP 8.3.1 for Phase 4.")                           # a version, no date
    assert kept(bg.Guard(BRIEF, dt.date(2026, 6, 10), cfg), "Phase 4 starts on 15.09.") == ""


def test_a_leap_day_never_breaks_the_guard(cfg):
    """Blocker: a yearless 29.02 more than 40 days after the call date raised ValueError in the year roll, which
    turned the guard off for the whole call (in the brief) or broke the tip (in a phrase)."""
    guard = bg.Guard(BRIEF + "- **Billing:** Billing оновлено 29.02. [2]\n", dt.date(2028, 1, 5), cfg)
    assert guard.active
    assert kept(guard, "Phase 4 starts on 29.02.") == ""


def test_an_error_in_the_check_lets_the_card_out_unchanged(tmp_path, monkeypatch):
    """Blocker: only the parse failed open. A check that raises lost the tip in the worker pool, left the early headline
    on screen and broke the typed answer path. Now the card goes out as it is, logged once per brief."""
    def boom(self, phrase):
        raise ValueError("probe")
    phrase = "Our Gatewall was affected. We are patching it now."
    eng, clock = _engine(tmp_path, _tip(phrase))
    monkeypatch.setattr(bg.Guard, "check", boom)
    _feed(eng, clock, ASK, 1, 36012)
    _feed(eng, clock, "[10:01:30] Other [S2] (en): And what about the Gatewall servers, Alex?", 2, 36090)
    assert not [f for f in eng.futures if f.done() and f.exception()]
    tips, timing = _out(tmp_path)
    assert phrase in [t.get("phrase") for t in _shown(tips)]
    assert [s.get("error") for s in timing if s.get("outcome") == "brief_guard_error"] == ["ValueError"]
    out = {"kind": "answer", "gist": "Gatewall is done", "phrase": phrase}
    eng._answer_held(out, "What about Gatewall?", "ask", 36100)
    assert out["phrase"] == phrase


def test_an_error_in_the_goal_match_sends_no_card_and_breaks_nothing(tmp_path, monkeypatch):
    def boom(self, text):
        raise ValueError("probe")
    eng, clock = _engine(tmp_path, _tip("Gatewall is on the latest version."))
    monkeypatch.setattr(bg.Guard, "goal_hit", boom)
    _feed(eng, clock, "[10:00:12] Other [S2] (en): Can we talk about an hourly support contract?", 1, 36012)
    assert not [f for f in eng.futures if f.done() and f.exception()]
    tips, timing = _out(tmp_path)
    assert not [t for t in tips if str(t.get("card", "")).startswith("brief-goal")]
    assert [s.get("error") for s in timing if s.get("outcome") == "brief_guard_error"] == ["ValueError"]


# ---------- review round 6 ----------
# round 9: a made-up item of the same shape (a hyphenated short word, an acronym, a function word)
MENTION_BRIEF = "## Red lines\n- **Внутрішнє:** Не згадуємо демо-бот, UX-збої і ключі на ML.\n"


def test_a_short_word_of_a_mention_item_stays_in_its_group(cfg):
    """Blocker: words under 3 Latin or 4 Cyrillic letters were dropped ("UX" of "UX-збої", "бот" of "демо-бот",
    "ML"), so each group kept one stem and cut every sentence with it: a key goal, a demo on the server, the failures
    we fixed. A short word of a hyphenated item and an acronym now stay in the group, and the group needs them."""
    guard = bg.Guard(MENTION_BRIEF, DAY, cfg)
    for phrase in ("Ключовою метою лишається запуск.", "Ми покажемо демо на сервері.",
                   "Ці збої з вашого листа ми виправили.", "Ми обговоримо це на дзвінку.", "We fixed the UX build."):
        same(guard, phrase)
    for phrase in ("Ми написали в демо-бот.", "У демо-боті це вже є.", "UX-збої ми закрили вчора.",
                   "Ключі на ML ми вже купили."):
        assert kept(guard, phrase) == "", phrase


def test_a_word_the_rule_writes_in_full_matches_only_its_own_forms(cfg):
    """A rule word of 4 or 5 letters is its own stem ("ключі", "теги"): it matches its forms ("ключів"), not a longer
    word that starts with it ("ключовою", "тегування"), and "таке" is never "Так". A name keeps its stem ("Майку" is
    not "Майком"). Known limits, pinned: a 4-letter word gets endings only ("теги" misses "тегами"), and a longer
    word keeps its 5-letter stem, so "Не згадуємо ліміти" still cuts "лімітована": the guard has no dictionary."""
    guard = bg.Guard("- **Внутрішнє:** Не згадуємо ключі. Не згадуємо теги. Емілі: таке не показувати.\n", DAY, cfg)
    for phrase in ("Ключовою метою лишається запуск.", "Ми налаштували тегування.", "Так, дату треба зафіксувати.",
                   "Із тегами ми розібрались."):
        same(guard, phrase)
    for phrase in ("Ми видали багато ключів.", "Теги ми розібрали.", "Таке ми не робимо."):
        assert kept(guard, phrase) == "", phrase
    assert kept(bg.Guard("- **Внутрішнє:** Не згадуємо ліміти.\n", DAY, cfg), "Лімітована серія вже працює.") == ""
    named = bg.Guard("- **Внутрішнє:** Не згадуємо Майку.\n", DAY, cfg)
    assert [r.groups for r in named.rules] == [[{"майку"}]]
    same(named, "Ми говорили з Майком про доступ.")
    # a group of several words keeps the stem: "ключів на ML" is still the item "ключі на ML"
    assert kept(bg.Guard(MENTION_BRIEF, DAY, cfg), "Ми видали багато ключів на ML.") == ""


VENDOR_BRIEF = """## Project context
- **Fee plan:** Відповіді David (Brightpay) про fee plan ще немає.
- **Test payment:** Waiting for the reply from Bluebird on the test payment.
- **Export:** No answer from Boxwell since Monday.
- **Sign-in:** Keyhaven (Sarah) has not replied yet.
"""


def test_a_vendor_named_with_its_contact_still_gets_no_date(cfg):
    """Blocker: "Відповіді David (Brightpay) ..." made the topic {david, brightpay} and needed both names, so a date
    promise for Brightpay alone passed. Any one name of the line is enough now, the vendor first or the contact
    first; a weekday ("since Monday") or a state word ("Waiting") of the line is no name. Review round 10 (fix 11):
    a line that names what we wait for (the fee plan, the export) bans a date for that item only."""
    guard = bg.Guard(VENDOR_BRIEF, DAY, cfg)
    for phrase in ("I will get you a date for the Brightpay fee plan today.", "David will have the fee plan by Friday.",
                   "The Bluebird test payment will be ready by Friday.", "Boxwell will have the export ready by Monday.",
                   "Keyhaven will fix the sign-in by Friday."):
        assert kept(guard, phrase) == "", phrase
    for phrase in ("I did not hear from Brightpay yet, I will come back to you by Friday.",
                   "We are waiting on the invoice, I will send you the date by Friday.",
                   "The report will be ready by Monday.", "Can we set a date for the Brightpay fee plan?"):
        same(guard, phrase)


ITEM_BRIEF = """## Project context
- **Fee plan:** No answer from David (Brightpay) on the fee plan yet.
- **Bluebird:** Bluebird has not replied for 3 months.

## 1. Checklist
- [ ] **Vendor setup:** Set up the Brightpay vendor together.
"""


def test_a_waiting_item_bans_a_date_for_that_item_only(cfg):
    """Review round 10, blocker 1: the waiting rule's topic was only the party's name, so every date for Brightpay was
    cut while the brief waits only on the fee plan, and a one-sentence tip was dropped whole. A line that names what
    we wait for keeps a date for other Brightpay work; a date for the item, or for the party's answer, is still cut."""
    guard = bg.Guard(ITEM_BRIEF, DAY, cfg)
    fee = [r for r in guard.rules if r.kind == "outside" and "brightpay" in r.topic]
    assert len(fee) == 1 and fee[0].item == {"fee", "plan"}, [(r.topic, r.item) for r in fee]
    for phrase in ("We will set up the Brightpay vendor with you on Thursday.",
                   "I will send you a date for the Brightpay test payment session today.",
                   "We will connect Brightpay for real payments by next week.",
                   "Brightpay will be live by Friday."):
        same(guard, phrase)
    assert kept(guard, "I will get you a date for the Brightpay fee plan today.") == ""
    # a line without an item still bans every date for its party
    assert kept(guard, "Bluebird will be live by Friday.") == ""


@pytest.mark.parametrize("phrase", [
    "I will get you the Brightpay answer by Friday.", "I will get you the Bluebird answer by Friday.",
    "You will have the Brightpay fee plan by Friday.", "I will get you the Brightpay fee plan by Friday.",
    "We will get you the answer from Brightpay by Friday.", "I will get you Brightpay's reply by Friday.",
    "We will have an answer from Bluebird by Friday.", "You will have the response from Bluebird by Monday.",
    "We will have the fee plan for you by Friday.", "I expect the fee plan from Brightpay by Friday.",
    "David will get back to us with the fee plan by Friday.", "Emily will get back to us with the fee plan by Friday.",
    "Bluebird has not replied, I will get you their answer by Friday.",
    "Я дам вам відповідь Brightpay до п'ятниці.", "Ви матимете fee plan до п'ятниці.",
    "Ми отримаємо відповідь від Bluebird до п'ятниці.",
])
def test_our_commitment_to_a_date_for_the_waiting_item_is_cut(cfg, phrase):
    """Review round 10, blocker 2: the "we get" branch looked only at the first word after "get" ("you") and the
    commit branch needed the literal word "date", so a date promised for the party's answer passed. One structural
    rule now: our commitment (I / we / you will, get you, I expect, дам, матимете) and a date value in one clause that
    names the waiting item, or the party with its answer, is a promised date."""
    assert kept(bg.Guard(ITEM_BRIEF, DAY, cfg), phrase) == "", phrase


@pytest.mark.parametrize("phrase", [
    "I will get in touch with Brightpay by Friday.", "I will reply to Bluebird by Friday.",
    "I will email Bluebird by Friday.", "I will send you the recap on the fee plan by Friday.",
    "We will have a call with Bluebird on Friday.", "I will remind Bluebird by Friday.",
    "We will not have the Brightpay answer by Friday.", "I did not hear from Bluebird yet, I will come back to you by Friday.",
    "We will have the Bluebird reminder ready by Friday.", "I will ask David for the fee plan date tomorrow.",
    "Я нагадаю Bluebird до п'ятниці.", "Я відповім Bluebird до п'ятниці.",
    "I will send you an update on the fee plan by Friday.", "We will review the Brightpay contract by Friday.",
    "Emily won't have the fee plan by Friday.",
])
def test_our_own_step_toward_the_waiting_party_keeps_its_date(cfg, phrase):
    """The structural rule leaves our own steps: a contact, a reminder, a call, our recap, a negation."""
    same(bg.Guard(ITEM_BRIEF, DAY, cfg), phrase)


def test_a_label_item_needs_the_party_and_a_bare_line_keeps_its_cuts(cfg):
    """An item taken only from the label ("**Export:**", "**Sign-in:**") names the wait next to the party only, so
    other work of the same word stays; a line with no item keeps every cut it had before the structural rule (what we
    will have or get of the party, "I promise a date", the date word with the party later in the sentence)."""
    vendor = bg.Guard(VENDOR_BRIEF, DAY, cfg)
    for phrase in ("Mike will sign the contract by Friday.", "We will sign the agreement with you on Thursday.",
                   "I will send you the CSV export by Friday.", "We will have the export by Friday."):
        same(vendor, phrase)
    assert kept(vendor, "I will get you the Boxwell export by Friday.") == ""
    same(bg.Guard("- **Invoice:** Waiting for the reply from Bluebird.\n", DAY, cfg),
         "I will send you the invoice by Friday.")
    bare = bg.Guard("- **Boxwell:** Boxwell has not replied in two months.\n"
                    "- **Bluebird:** Bluebird has not replied for 3 months.\n", DAY, cfg)
    for phrase in ("We will have the Boxwell export by Friday.", "We will get Bluebird's numbers by Friday.",
                   "I promise you a date for Bluebird by Friday.", "I guarantee a date for Boxwell this week.",
                   "Можемо дати вам дату по Bluebird завтра.",
                   "I will get you a date today, as soon as Bluebird replies.",
                   "We will get Bluebird on board by Friday."):
        assert kept(bare, phrase) == "", phrase
    for phrase in ("We will have a call with Bluebird on Friday.", "We will get in touch with Bluebird by Friday.",
                   "We will have the Bluebird reminder ready by Friday."):
        same(bare, phrase)


def test_one_waiting_line_makes_one_rule(cfg):
    """Review round 10 (non-blocking): one waiting line seen twice (a fact and its checklist echo) made two equal rules
    and the timing log counted both."""
    brief = ITEM_BRIEF + "\n## Live essentials\n- **Fee plan:** No answer from David (Brightpay) on the fee plan yet.\n"
    rules = [r for r in bg.Guard(brief, DAY, cfg).rules if r.kind == "outside"]
    assert len(rules) == 2, [(r.id, r.topic, r.item) for r in rules]


@pytest.mark.parametrize("line", [
    "Is the Brightpay webhook fixed?", "Чи виправлено вебхук Brightpay?", "Whether the Brightpay webhook is fixed",
    "The Brightpay webhook must be fixed.", "The Brightpay webhook needs to be updated.",
    "Вебхук Brightpay має бути оновлено.", "Brightpay export closed. Is the Brightpay webhook fixed?",
])
def test_a_question_or_a_must_in_the_brief_is_no_done_fact(cfg, line):
    """Blocker: a question ("Is the Brightpay webhook fixed?") or a need ("must be fixed") put Brightpay among the done
    subjects, and the truthful answer "The Brightpay webhook is not fixed yet." was cut whole. They are open now."""
    guard = bg.Guard(f"## Project context\n- **Webhook:** {line} 12.03\n", DAY, cfg)
    same(guard, "The Brightpay webhook is not fixed yet.")
    assert DAY not in guard.dated.get("brightpay", set())


def test_a_declared_done_fact_still_counts_next_to_a_question(cfg):
    # review round 10: the brief names Brightpay inside the sentence; a capital that only opens an English sentence
    # ("Brightpay webhook fixed.") is no sign of a name, as "Client portal login fixed." shows
    guard = bg.Guard("## Project context\n- **Webhook:** The Brightpay webhook is fixed. Is the export checked?\n",
                     DAY, cfg)
    assert "brightpay" in guard.done_subjects()
    assert kept(guard, "The Brightpay webhook is not fixed yet.") == ""
    # a question with no done verb on a done line leaves the fact done (acceptance 4)
    asked = bg.Guard(BRIEF.replace("prod 12.03. [2]", "prod 12.03. Хто підтвердить Mike? [2]"), DAY, cfg)
    assert asked.check("We are patching Gatewall now.")[0] == ""


def test_the_replay_counts_no_headline_of_a_tip_that_had_no_phrase(tmp_path):
    """The engine checks a tip's gist only when its phrase was cut whole; the replay counted every phrase-less tip."""
    md = tmp_path / "2026-03-12-1100-demo.app.md"
    md.write_text("# Live transcript: demo\n\n- Start: 2026-03-12 11:00:00\n", encoding="utf-8")
    call_layout.sidecar(tmp_path / md.name[:-3], ".brief.md").write_text(BRIEF, encoding="utf-8")
    row = {"kind": "tip", "at": "11:20:10", "gist": "Phase 4 is about 30 hours."}
    call_layout.sidecar_mk(tmp_path / md.name[:-3], ".tips.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    res = bg.replay(md)
    assert res["gists"] == 0 and res["gists_broke"] == 0


def test_the_free_exception_counts_only_inside_the_free_promise(g):
    """Blocker (round 6): the "nothing free beyond Gatewall" rule was off for the whole phrase once Gatewall was named
    anywhere in it, so the same free promise passed next to a comparison or in another sentence. The exception counts
    now only in the promise's own sentence, without its "like / same as / як і" clause."""
    for phrase in ("We will fix the Quillbase images at no cost, like we did with Gatewall.",
                   "We will fix the Quillbase images at no cost, same as Gatewall.",
                   "Ми зробимо образи Quillbase безкоштовно, як і Gatewall."):
        assert kept(g, phrase) == "", phrase
    assert kept(g, "Gatewall is done at our cost. We will fix the Quillbase images at no cost too.") == \
        "Gatewall is done at our cost."
    for phrase in ("We will cover Gatewall once, at no cost to you.", "Gatewall we will cover at no cost to you.",
                   "Ми зробимо Gatewall безкоштовно.",
                   # "it" with no other name is the exception named before (the 24.11 rehearsal said it so)
                   "Gatewall on our servers was affected. We will cover it once, free of charge."):
        same(g, phrase)
    assert kept(g, "Gatewall is affected. We will patch the Quillbase images and it at no cost.") == "Gatewall is affected."
    # "it" counts only as the promise's object, never "when it is done" or "those images" (a lowercase name is no name)
    for phrase in ("Gatewall was at our cost. We will fix the other images at no cost too, and confirm when it is done.",
                   "Gatewall was at our cost. We will fix those images at no cost too."):
        assert kept(g, phrase) == "Gatewall was at our cost.", phrase
    for phrase in ("Gatewall was affected. Sure, we will cover it once, at no cost.",
                   "Gatewall was affected. Today we will cover it once, free of charge.",
                   "I would like to confirm we will cover Gatewall at no cost."):    # "like to" is no comparison
        same(g, phrase)


def test_our_own_ready_follow_up_for_a_waiting_vendor_stays(g, en):
    """Blocker (round 6): any "ready / done / live" word next to a date counted as a date for the vendor we wait on,
    so our own follow-up ("prepare a ready text for Bluebird by Friday", the brief's own suggestion) was cut. The word
    counts now only when it is said of the waiting party, of something of theirs or of "it"; never of a ready thing
    before its noun or of our own message (rules/diet.yaml > brief_guard > own_work)."""
    for phrase in ("I can prepare a ready text for Bluebird by Friday.",
                   "I will have the Bluebird reminder ready by Friday.",
                   "The email to Bluebird will be ready by Friday.",
                   "Текст для Bluebird буде готовий до п'ятниці."):
        same(g, phrase)
    for phrase in ("Bluebird will be live by Friday.", "We will have Bluebird live by Friday.",
                   "The Bluebird integration will be live by Friday.", "Bluebird запрацює до п'ятниці."):
        assert kept(g, phrase) == "", phrase
    assert kept(en, "We will have the Boxwell approval by Friday, it will be ready.") == ""
    # their answer is what we wait for, never our own message
    for phrase in ("The Bluebird reply will be ready by Friday.", "Відповідь Bluebird буде готова до п'ятниці."):
        assert kept(g, phrase) == "", phrase


# ---------- review round 7 ----------
@pytest.mark.parametrize("phrase", [
    "I will keep you up to date on Bluebird.", "We will keep the Phase 4 plan up to date.",
    "The Phase 4 notes are up-to-date, and I will keep them so.",
    "We will replace the Phase 4 docs that are out of date.",
    "Everything we know to date on Bluebird is in the recap, I will send it.",
    "We will add the date filter to the Phase 4 export.", "We will discuss Phase 4 at a later date.",
    "Ми можемо терміново переглянути Фазу 4.", "Ми надішлемо оновлений термінал для Фази 4.",
])
def test_up_to_date_and_urgently_are_no_date(g, phrase):
    """Blocker: "date" in "up to date" counted as a promised date, and the stem "термін" matched "терміново"
    (urgently) and "термінал", so our own follow-up on the topic or on the vendor we wait on was cut. The lexicon now
    leaves out "up to date", "to date", "out of date", "a later date" and "date filter / range / field", and takes the
    noun forms of "термін" only (rules/diet.yaml > brief_guard > lexicon > date)."""
    same(g, phrase)


def test_a_promised_date_word_still_counts(g, en):
    for phrase in ("We will commit to dates for Phase 4.",
                   "It is a Phase 4 item, and we will come back with a plan and the date.",
                   "Ми назвемо терміни для Фази 4.", "I will get you a date for Bluebird today."):
        assert kept(g, phrase) == "", phrase
    same(en, "We will keep the Boxwell export docs up to date.")
    assert kept(en, "We will give you a release date for the Boxwell export.") == ""


LIVE_BRIEF = """## Project context
- **Brightpay:** Brightpay onboarding завершено 23.11.
- **Vendor:** Waiting for the reply from Brightpay.
"""


def test_a_true_state_of_the_vendor_next_to_our_dated_follow_up_stays(cfg, g):
    """Blocker: "ready / done / live" said of the vendor we wait on counted with any date of the sentence, so a true
    present state next to our own dated follow-up ("Brightpay is live, and I will send the recap tomorrow") was cut.
    The word counts now only in a future frame of its own clause ("will be", "will have ... live", "буде", "запрацює",
    a coming date in the same clause), and a date of our own follow-up ("I will send ... tomorrow") is never theirs."""
    guard = bg.Guard(LIVE_BRIEF, DAY, cfg)
    assert "brightpay" in guard.done_subjects() and any(r.kind == "outside" for r in guard.rules)
    for phrase in ("Brightpay is live, and I will send the recap tomorrow.",
                   "Brightpay is live since 23.11, I will send you the recap tomorrow.",
                   "Brightpay onboarding is done, and I will send you the summary on Friday.",
                   "Brightpay is ready on their side, I will update you on Friday.",
                   "Brightpay is working again, I will update you on Monday.",
                   "Brightpay запрацював 23.11, я надішлю підсумок завтра.",
                   "Brightpay will be live, and I will send the recap tomorrow.",
                   # a weekday of a past or present state is no deadline: only "by / before / until / до" makes one
                   "Brightpay went live on Monday.", "Brightpay has been live since Monday.",
                   "Brightpay fixed it on Friday.",
                   "Brightpay is live since Monday, I will send you the recap tomorrow."):
        same(guard, phrase)
    same(g, "Bluebird is live, and I will send the recap tomorrow.")
    for phrase in ("Brightpay will be live by Friday.", "We will have Brightpay live by Friday.",
                   "The Brightpay fee plan will be ready by Friday.", "Brightpay is ready by Friday.",
                   "Brightpay запрацює до п'ятниці.", "Brightpay буде готовий до п'ятниці."):
        assert kept(guard, phrase) == "", phrase


def test_a_new_issue_we_will_fix_is_no_done_fact(g):
    """Round 7 (non-blocking): "If anything else comes up, we will fix it" after a done fact read "it" as the fact."""
    same(g, "Gatewall is updated. If anything else comes up, we will fix it.")
    same(g, "Gatewall is updated. Якщо щось ще з'явиться, ми це виправимо.")
    assert kept(g, "We will patch Gatewall now.") == ""
    assert kept(g, "Gatewall is updated. We will fix it again.") == "Gatewall is updated."
    assert kept(g, "Gatewall is updated. We will fix it, it should take another day.") == "Gatewall is updated."


def test_a_question_that_names_the_value_is_still_cut(g):
    """Round 7 (non-blocking): the docs said every question passes. A question passes for a date or a promise, but one
    that says the forbidden hours or price aloud is cut (the docs now say so)."""
    assert kept(g, "Is the 30 hour estimate for Phase 4 okay?") == ""
    same(g, "Can we set a date for Phase 4?")


def test_the_goal_card_has_no_hedge_and_no_people(cfg):
    """Round 7 (non-blocking): the goal kept a "Likely:" opener of the brief and a Cyrillic name among its words."""
    brief = ("## Header\n- **Our side:** Емілі, Sarah [1]\n\n"
             "**Мета:** Likely: погодити з Емілією окремий погодинний support-контракт.\n")
    guard = bg.Guard(brief, DAY, cfg)
    assert guard.goal.startswith("погодити з Емілією")
    assert not {t for t in guard.goal_kw if t.startswith("емілі")}
    assert guard.goal_hit("Can we talk about an hourly support contract?")
    # a name on no people line, and a topic word written with a capital, which stays
    other = bg.Guard("**Мета:** Погодити з Девідом погодинну Підтримку.\n", DAY, cfg)
    assert not {t for t in other.goal_kw if t.startswith("девід")} and "#support" in other.goal_kw


# ---------- review round 9 ----------
@pytest.mark.parametrize("phrase", [
    "I'll ask Bluebird for a date tomorrow.",
    "I will chase Bluebird today and share their date once they reply.",
    "I will ask Bluebird for a date and come back to you.",
    "Я спитаю Bluebird про дату завтра.",
])
def test_asking_the_vendor_for_a_date_is_no_promise(g, phrase):
    """Blocker (round 8): "a commit verb, the word date and the vendor in one sentence" counted as a promised date, so
    the best tip for a vendor that does not answer (ask them for a date) was cut, and a one-sentence card was dropped.
    A date word asked of them, their own date passed on, or a day of our own asking is ours, not a date we give."""
    same(g, phrase)


@pytest.mark.parametrize("phrase", [
    "I will update you on the Boxwell export on Monday.",
    "I will come back to you on the Boxwell export by Friday.",
])
def test_our_dated_update_about_a_promise_topic_stays(en, phrase):
    """Blocker (round 8): the promise rule had no follow-up exemption: a date for our own update about the topic is
    no release date of the topic."""
    same(en, phrase)


@pytest.mark.parametrize("phrase", [
    "I will update you on Phase 4 on Monday.",
    "I will come back to you on Phase 4 by Friday.",
])
def test_our_dated_update_about_a_name_topic_stays(g, phrase):
    """Blocker (round 8): a date for our update on Phase 4 counted as a date for Phase 4; "we will send you Phase 4 by
    Friday" (the topic as the object) is still cut."""
    same(g, phrase)


def test_a_date_given_for_the_topic_is_still_cut(g, en):
    for phrase in ("Bluebird is still open, and I will get you a concrete date for it today.",
                   "I will get you a date for Bluebird today.", "We will send you Phase 4 by Friday.",
                   "I will ask Bluebird and give you a date on Friday.",
                   "It is a Phase 4 item, and we will come back with a plan and the date.",
                   "We will commit to dates for Phase 4."):
        assert kept(g, phrase) == "", phrase
    for phrase in ("We will give you a release date for the Boxwell export.",
                   "We will ship the Boxwell export and I can give you a date next week."):
        assert kept(en, phrase) == "", phrase


def test_a_future_date_said_of_the_waiting_party_is_cut(g, en):
    """Non-blocking (round 8): the vendor as the subject of a future date, with no ready word, passed; the round 3
    test passed only for its "it will be ready"."""
    for phrase in ("Boxwell will approve it by Friday.", "The Boxwell export release date is March 20.",
                   "We will have the Boxwell approval by Friday."):
        assert kept(en, phrase) == "", phrase
    assert kept(g, "Bluebird will reply by Friday.") == ""
    for phrase in ("Bluebird went quiet on Monday.", "I did not hear from Bluebird yet, I will come back to you by Friday.",
                   "Bluebird is live, and I will send the recap tomorrow.",
                   # our own contact or a call with them is no date of theirs
                   "I will get back to you on Bluebird by Friday.", "I will get in touch with Bluebird by Friday.",
                   "We will have a call with Bluebird on Friday.", "The call with Bluebird will be on Friday.",
                   "Я повернусь до вас щодо Фази 4 до п'ятниці."):
        same(g, phrase)
    # the ask names no date of ours when it hands them the dated work
    assert kept(g, "We will ask Emily to start Phase 4 on Monday.") == ""


def test_no_lexicon_means_no_guard():
    """Non-blocking (round 8): without the brief_guard block of rules/diet.yaml the lexicon was empty, so a Phase 4
    rule became a bare-word ban and cut any sentence with "hours". No lexicon now turns the guard off."""
    guard = bg.Guard(BRIEF, DAY, {})
    assert not guard.active
    for phrase in ("Ми працюємо над цим 8 годин на день.", "Phase 3 займе 30 годин роботи."):
        same(guard, phrase)


# ---------- review round 10 ----------
# Blocker (round 9): an ordinary capitalized word of the brief (a month or a weekday, the first word of an English
# sentence, a label word) became a done subject, so a good sentence about it was cut and a day word was re-dated to
# the date of that "fact". Each brief here is made up; each case checks both the cut and the re-date.
def test_a_month_or_a_weekday_is_no_done_subject(cfg):
    guard = bg.Guard("- December release checklist done 10.03.\n- Monday sync notes closed 10.03.\n", DAY, cfg)
    assert not {"december", "monday"} & (guard.done_subjects() | set(guard.dated))
    for phrase in ("December is busy for us too. We are working on it.",
                   "The Monday sync went well. We are still working on it.",
                   "We checked it for December yesterday.", "The Monday notes were closed yesterday."):
        same(guard, phrase)


def test_a_common_word_opening_a_sentence_is_no_done_subject(cfg):
    guard = bg.Guard("- Client portal login fixed on 10.03.\n- **Stripe:** Stripe webhook fixed on 10.03.\n", DAY, cfg)
    assert "client" not in guard.done_subjects() and "client" not in guard.dated
    for phrase in ("The client asked about the timeline. We are working on it now.",
                   "We checked it for the client yesterday."):
        same(guard, phrase)
    # a real name of the same brief still keeps both checks
    assert kept(guard, "We are still fixing the Stripe webhook.") == ""
    assert kept(guard, "We fixed the Stripe webhook yesterday.") == "We fixed the Stripe webhook on March 10."


@pytest.mark.parametrize("brief", [
    "- **Current state:** export closed 10.03.\n",
    # a one-word label the brief also writes in lowercase is a common word
    "- **Status:** export closed 10.03.\n- The weekly status call stays on Thursday.\n",
])
def test_a_label_word_is_no_done_subject(cfg, brief):
    guard = bg.Guard(brief, DAY, cfg)
    assert not {"current", "state", "status"} & (guard.done_subjects() | set(guard.dated))
    for phrase in ("That is the current setup. We are working on it.", "The status page is still in progress.",
                   "We closed it for the current team yesterday.", "The status was checked yesterday."):
        same(guard, phrase)


def test_a_label_word_or_a_tool_is_no_waiting_party(cfg):
    """Non-blocking (round 9): "(Stand Up)" or a label word became the party we wait for."""
    guard = bg.Guard("- **Daily Stand Up:** Approval depends on Boxwell (Stand Up notes), no reply yet.\n", DAY, cfg)
    topics = set().union(*(r.topic for r in guard.rules if r.kind == "outside"))
    assert topics == {"boxwell"}
    same(guard, "We will have the Stand Up notes ready by Monday.")
    assert kept(guard, "Boxwell will approve it by Friday.") == ""
    # the word before a "has not replied" cue is the party; "Approval depends on ..." names none
    assert not [r for r in bg.Guard("- **Legal:** Approval depends on their legal team.\n", DAY, cfg).rules
                if r.kind == "outside"]


def test_an_open_side_named_by_a_label_still_holds_the_cut_back(cfg):
    """The stricter names change only what triggers a cut: an open line ("**Webhook:** The Paystream webhook is not
    fixed yet") still keeps "We are still fixing the webhook" after a sentence about the done Stripe webhook."""
    guard = bg.Guard("- **Stripe:** Stripe webhook fixed on 10.03.\n"
                     "- **Webhook:** The Paystream webhook is not fixed yet.\n", DAY, cfg)
    same(guard, "Stripe is fine. We are still fixing the webhook.")


# Blocker (round 11): a "do not promise" item with no date or "free" value (a price, hours, a budget, an estimate, or
# only a topic) became a ban on any "we can / I will" sentence naming the topic, so the polite deflection the brief
# wants was cut. A promise rule now needs what it forbids in the sentence, as a "name" rule does. Made-up briefs.
DEFLECT = ["We can discuss Phase 4 on a separate call.", "I will send you the Phase 4 plan.",
           "We can discuss the Phase 4 estimate on a separate call.", "Фазу 4 можемо обговорити окремо."]


@pytest.mark.parametrize("brief,bad", [
    ("- Do not promise a price for Phase 4.", ["We can do Phase 4 for $5,000.", "I will send you the Phase 4 price."]),
    ("- Do not promise a budget for Phase 4.", ["We can do Phase 4 within a $5,000 budget.",
                                                 "I will give you the Phase 4 budget tomorrow."]),
    ("- Do not promise an estimate for Phase 4.", ["I will send you the Phase 4 estimate."]),
    ("- Do not promise hours for Phase 4.", ["We can do Phase 4 for 40 hours."]),
    ("- Не обіцяємо цін і оцінок по Фазі 4.", ["We can do Phase 4 for $5,000.",
                                               "I will send you the Phase 4 estimate."]),
])
def test_a_promise_rule_needs_its_value_in_the_sentence(cfg, brief, bad):
    guard = bg.Guard(brief, DAY, cfg)
    assert [r for r in guard.rules if r.kind == "promise"], brief
    for phrase in DEFLECT:
        same(guard, phrase)
    for phrase in bad:
        assert kept(guard, phrase) == "", (brief, phrase)


@pytest.mark.parametrize("brief", ["- Do not promise anything on Phase 4.", "- Do not promise the full scope.",
                                   "- Не обіцяємо нічого по Фазі 4."])
def test_a_promise_item_with_only_a_topic_bans_nothing(cfg, brief):
    guard = bg.Guard(brief, DAY, cfg)
    assert not [r for r in guard.rules if r.kind == "promise"], [r.brief() for r in guard.rules]
    for phrase in DEFLECT + ["I will send you the full recap today."]:
        same(guard, phrase)


def test_a_promise_rule_takes_a_figure_the_brief_states_as_a_fact(cfg):
    """A figure the brief gives for another topic is a fact, not a promise (as for a "name" rule)."""
    guard = bg.Guard("- Phase 3 took 120 hours.\n- Do not promise hours for Phase 4.\n", DAY, cfg)
    same(guard, "We can show how Phase 3 took 120 hours, and Phase 4 we discuss on a call.")


def test_date_and_free_promise_rules_are_unchanged(cfg):
    guard = bg.Guard("- Do not promise a release date for Phase 4.\n- Не обіцяємо безкоштовно нічого понад Gatewall.\n",
                     DAY, cfg)
    assert kept(guard, "We will ship Phase 4 by Friday.") == ""
    assert kept(guard, "We will fix Quillbase free of charge.") == ""
    same(guard, "I will update you on Phase 4 on Monday.")


def test_junk_words_and_apostrophes_make_no_topic(cfg):
    """Non-blocking (round 10): "anything", "depends", "немає", "яких" became topic words, and "зобов'язання" was
    split at the apostrophe into two stems."""
    guard = bg.Guard("- Do not mention anything that depends on Boxwell.\n", DAY, cfg)
    assert not {"anything", "depends"} & guard.terms("anything depends")
    assert not {"немає", "яких"} & guard.terms("немає яких")
    assert guard.terms("зобов'язання") == guard.terms("зобов’язань") == {"зобов"}
    # either glyph gives one stem and one quote text ("комп'ютер" and "комп’ютер" were "комп" + "ютер" before)
    assert guard.terms("комп'ютер") == guard.terms("комп’ютер") == guard.terms("компʼютер") == {"компю"}
    assert bg.norm("зв'язок") == bg.norm("зв’язок") == "звязок"
    assert "#date" in guard.terms("строки")


@pytest.mark.parametrize("brief", ["- Do not promise a price for Phase 4.", "- Do not promise hours for Phase 4.",
                                   "- Do not promise an estimate for Phase 4."])
def test_a_promise_rule_passes_a_refusal_and_another_topics_figure(cfg, brief):
    """Round 11 probes of the same family: a negated value word, hours with no figure, and a figure said of another
    topic after the deflection are no promise of the value."""
    guard = bg.Guard(brief, DAY, cfg)
    for phrase in ("We will not give a price for Phase 4 yet.", "I will send you the Phase 4 plan without prices.",
                   "We can't give an estimate for Phase 4 yet.", "I will send you the Phase 4 plan in a few hours.",
                   "We can discuss Phase 4 on a separate call, and Phase 3 took 120 hours."):
        same(guard, phrase)


def test_a_promise_item_of_several_values_needs_any_one(cfg):
    """"Do not promise dates or prices for Phase 4" cuts a promised price with no date (the old check wanted the
    date), and still lets our own follow-up date and the deflection pass."""
    guard = bg.Guard("- Do not promise dates or prices for Phase 4.\n", DAY, cfg)
    assert kept(guard, "We can do Phase 4 for $5,000.") == ""
    assert kept(guard, "We will ship Phase 4 by Friday.") == ""
    for phrase in ("I will update you on Phase 4 on Monday.", "We can discuss Phase 4 on a separate call."):
        same(guard, phrase)


def test_nothing_free_beyond_the_exception_still_holds(cfg):
    """"anything" is no topic now: the free item keeps only its value and its exception."""
    guard = bg.Guard("- Do not promise anything for free beyond the first update.\n", DAY, cfg)
    assert kept(guard, "We will fix the images for free.") == ""
    same(guard, "We will cover the first update at no cost.")


# ---------- review round 12 ----------
# Blocker 1: a two-part "do not promise" item was one rule: its values bound every topic of the item and its topics
# summed into one need, so "a free update and the update in Phase 2" (the shape of a 24.11 brief) let "We will do the
# update for free" pass, "a date for Boxwell or a price for Phase 4" cut a Phase 4 date and let a Boxwell date pass,
# and "nothing free beyond Gatewall and dates for Bluebird" took Bluebird for part of the exception. Made-up briefs.
def test_a_two_part_promise_item_is_split_into_its_parts(cfg):
    guard = bg.Guard("- **Free upgrade:** Не обіцяти безкоштовне оновлення і оновлення у фазі 3.\n", DAY, cfg)
    assert len([r for r in guard.rules if r.kind == "promise"]) == 2, [r.brief() for r in guard.rules]
    for phrase in ("We will do the upgrade for free.", "Оновлення зробимо безкоштовно.",
                   "No worries, we will cover the upgrade at no cost.",
                   "It will not take long and we will do the upgrade for free.",
                   "No problem we will do the upgrade for free."):
        assert kept(guard, phrase) == "", phrase
    for phrase in ("We can discuss the upgrade on a separate call.", "We will not do the upgrade for free, but we can discuss it.",
                   "Безкоштовно цього не робимо, але можемо обговорити це на окремому дзвінку."):
        same(guard, phrase)


def test_each_part_keeps_its_own_value_and_topic(cfg):
    for brief in ("- Do not promise a date for Boxwell or a price for Phase 4.\n",
                  "- Не обіцяємо дат по Boxwell і цін для Фази 4.\n"):
        guard = bg.Guard(brief, DAY, cfg)
        assert kept(guard, "We will ship Boxwell by Friday.") == "", brief
        assert kept(guard, "We can do Phase 4 for $5,000.") == "", brief
        same(guard, "We will send you Phase 4 by Friday.")          # a date for Phase 4 is not forbidden here
        same(guard, "I will chase Boxwell for a date and share their date when they reply.")


def test_an_exception_belongs_to_its_own_part(cfg):
    guard = bg.Guard("- Не обіцяємо безкоштовно нічого понад Gatewall і дат по Bluebird.\n", DAY, cfg)
    assert kept(guard, "We will ship Bluebird by Friday.") == ""
    assert kept(guard, "We will fix Quillbase for free.") == ""
    same(guard, "We will fix Gatewall for free.")
    both = bg.Guard("- Не обіцяємо безкоштовно нічого понад Gatewall і Quillbase.\n", DAY, cfg)
    same(both, "We will fix Quillbase for free.")
    assert kept(both, "We will fix Paystream for free.") == ""


# Blocker 2: a follow-up with the vendor or a date asked of them is no promised date; "follow up with", "push ...
# for" and "a date from them" were cut, for a promise rule and for a vendor the brief marks as not answering.
@pytest.mark.parametrize("brief", ["- Do not promise a date for Boxwell.\n",
                                   "- **Boxwell:** Boxwell has not replied in two months, no answer to our email.\n"])
@pytest.mark.parametrize("phrase", ["I'll follow up with Boxwell on the date and let you know.",
                                    "We will push Boxwell for a date and pass it on when we have it.",
                                    "I'll get a date from Boxwell and forward it to you.",
                                    "I will chase Boxwell and share their date as soon as they reply.",
                                    "Я попрошу в Boxwell дату сьогодні."])
def test_a_follow_up_with_the_vendor_for_a_date_is_no_promise(cfg, brief, phrase):
    same(bg.Guard(brief, DAY, cfg), phrase)


@pytest.mark.parametrize("brief", ["- Do not promise a date for Boxwell.\n",
                                   "- **Boxwell:** Boxwell has not replied in two months, no answer to our email.\n"])
def test_a_date_we_give_is_still_cut_next_to_the_follow_up_words(cfg, brief):
    guard = bg.Guard(brief, DAY, cfg)
    for phrase in ("I will get you a date for Boxwell today.", "I'll follow up with a date for Boxwell tomorrow.",
                   "I will follow up with the Boxwell date by Friday.", "I will get you a concrete date from Boxwell today.",
                   "I will get you a date from Boxwell."):
        assert kept(guard, phrase) == "", (brief, phrase)
    if "promise" in brief:
        for phrase in ("We will push the Boxwell export live on Friday.", "We will push Boxwell for Friday.",
                       "We will press ahead for a Friday release of the Boxwell export.",
                       "I will give you a date from Monday for Boxwell.", "We will ship Boxwell by Friday."):
            assert kept(guard, phrase) == "", phrase


def test_a_topic_only_item_of_a_list_makes_no_rule_of_its_own(cfg):
    """A bare topic after a comma is an item of its own ("do not promise a tool"), as in round 11: it makes no rule
    and borrows no value; "or" ties a bare topic to the part after it."""
    guard = bg.Guard("- Не обіцяти інструмент, дату демо, бюджет чи доступ до Boxwell.\n", DAY, cfg)
    rules = [(sorted(r.values), sorted(r.topic)) for r in guard.rules if r.kind == "promise"]
    assert not [r for r in rules if "інстр" in r[1]], rules
    assert (["#date"], ["демо"]) in rules, rules
    hours = bg.Guard("- I do not promise changes in Mike's or Emily's hours.\n", DAY, cfg)
    assert len([r for r in hours.rules if r.kind == "promise"]) == 2, [r.brief() for r in hours.rules]


# ---------- review round 13 (fix round 9) ----------
def test_a_done_fact_said_as_not_in_progress_stays(g):
    """Blocker 1: "in progress", "underway" and "в роботі" were matched with no negation, so a sentence that confirms
    the done fact ("Gatewall is not in progress") was cut as in progress and a tip of only that phrase was dropped."""
    for phrase in ("Gatewall is not in progress.", "The Gatewall update is not in progress anymore.",
                   "Gatewall вже не в роботі.", "Gatewall is updated, it is not in progress.",
                   "Nothing on Gatewall is in progress anymore.", "Gatewall isn't underway any more.",
                   "Gatewall більше не в роботі.",
                   # the same hole in the verbs
                   "We are not going to patch Gatewall again.", "Ми більше не оновлюємо Gatewall.",
                   "Ми вже не працюємо над Gatewall."):
        same(g, phrase)
    # the plain state is still a slip
    for phrase in ("Gatewall is in progress.", "The Gatewall update is underway.", "Gatewall в роботі.",
                   "Gatewall is being patched.", "We are not patching Gatewall, it is in progress.",
                   # not started yet is not done either
                   "Gatewall is not in progress yet.", "Gatewall is not yet in progress.", "Gatewall ще не в роботі."):
        assert kept(g, phrase) == "", phrase


def test_our_delivery_of_the_waiting_party_by_a_date_is_cut(cfg, g):
    """Blocker 2: with only a "no answer" line for the vendor, "We will ship Bluebird by Friday" passed: the waiting
    branch caught the word "date", a ready word or the vendor as the subject, never our delivery verb with a date."""
    quiet = bg.Guard("- Bluebird мовчить, відповіді немає.\n", DAY, cfg)
    for guard in (quiet, g):
        for phrase in ("We will ship Bluebird by Friday.", "We will integrate Bluebird on Friday.",
                       "We'll launch Bluebird next week.", "Ми запустимо Bluebird до п'ятниці.",
                       "We will complete the Bluebird integration by Friday.", "We will go live with Bluebird on Friday.",
                       "We will roll out Bluebird next week.", "Ми підключимо Bluebird до п'ятниці."):
            assert kept(guard, phrase) == "", phrase
        for phrase in ("I will get in touch with Bluebird by Friday.", "I will remind Bluebird tomorrow.",
                       "I will send Bluebird the recap on Friday.", "We will have a call with Bluebird on Friday.",
                       "I can prepare a ready text for Bluebird by Friday.",
                       "I did not hear from Bluebird yet, I will come back to you by Friday.",
                       "We will not ship Bluebird by Friday.", "Ми не запустимо Bluebird до п'ятниці.",
                       "Ми ще не запустимо Bluebird до п'ятниці.",
                       "Can we ship Bluebird by Friday?", "We will ship the report to Bluebird by Friday.",
                       "We will finish the Bluebird email by Friday.",
                       "We will ship Stripe by Friday, and I will ping Bluebird today."):
            same(guard, phrase)
    waiting = bg.Guard("- Boxwell has not replied yet, we are waiting for their approval.\n", DAY, cfg)
    assert {r.kind for r in waiting.rules} == {"outside"}
    assert kept(waiting, "We will finish the Boxwell integration by Friday.") == ""
    same(waiting, "I will send Boxwell the recap on Friday.")


# ---------- review round 14 (fix round 10) ----------
# Blocker 1: only "still" right after the helper verb was allowed, and "being" had to follow "is / are" at once, so a
# done fact said as in progress passed with one adverb ("We are currently patching the Gatewall servers"). Any be-verb
# now, with any adverb between it and the verb or "being".
@pytest.mark.parametrize("adv", ["still", "currently", "actively", "now", "right now", "also", "already", "just",
                                 "in the middle of", "in the process of", "still actively"])
def test_an_adverb_never_hides_a_done_fact_said_as_in_progress(g, en, adv):
    for phrase in (f"We are {adv} patching the Gatewall servers.", f"We're {adv} updating Gatewall.",
                   f"The team is {adv} fixing Gatewall.", f"Our team is {adv} patching Gatewall.",
                   f"Emily is {adv} patching Gatewall."):
        assert kept(g, phrase) == "", phrase
    assert kept(g, f"Our Gatewall was affected. We are {adv} patching it.") == "Our Gatewall was affected."
    if " of" not in adv:
        for phrase in (f"Gatewall is {adv} being updated.", f"Gatewall is being {adv} patched."):
            assert kept(g, phrase) == "", phrase
        assert kept(en, f"The Paystream webhook is {adv} being fixed.") == ""


@pytest.mark.parametrize("phrase", [
    "We are not currently patching Gatewall.", "Gatewall is no longer being updated.",
    "We are done patching Gatewall.", "We are currently working on the Quillbase issue.",
    "We are currently updating you on Gatewall.", "Are you still updating Gatewall?",
    "Gatewall is done. The dashboard is updating now.", "Gatewall is done. Mike is currently fixing the Quillbase images.",
    # a named subject that runs somewhere, and a possessive: no slip
    "Gatewall is working on all servers.", "The Gatewall update is now working on prod.", "Gatewall's patching is done.",
])
def test_an_adverb_keeps_what_is_no_slip(g, phrase):
    same(g, phrase)


# Blocker 2: our own note about a guarded topic by a date ("I will send you a recap on the Boxwell export by Friday")
# was cut as the topic by a date, so the deflection the brief asks for went, and a one-sentence card was dropped.
@pytest.mark.parametrize("phrase", [
    "I will send you a recap on the Boxwell export by Friday.", "I will send you the Boxwell export notes by Friday.",
    "I will send you the Boxwell export summary tomorrow.", "I'll share an agenda for the Boxwell export by Friday.",
])
def test_our_dated_note_about_a_promise_topic_stays(en, phrase):
    same(en, phrase)


@pytest.mark.parametrize("phrase", [
    "I will send you the Phase 4 recap by Friday.",
    "I'll share the Phase 4 agenda by Friday so we can discuss it on a separate call.",
    "I will send you a summary of Phase 4 by Friday.", "I will send you the notes on Phase 4 by Friday.",
    "I will send you a follow-up on Phase 4 by Friday.", "Я надішлю підсумок по Фазі 4 до п'ятниці.",
    "I will send you the Phase 4 recap by Friday, and I will update you on Phase 4 on Monday.",
    "I'll share the Phase 4 agenda by Friday so we can discuss it on a separate call next week.",
])
def test_our_dated_note_about_a_name_topic_stays(g, phrase):
    same(g, phrase)


def test_our_dated_note_about_a_waiting_party_stays(g):
    for phrase in ("I will send you a recap on Bluebird by Friday.", "I will send you the Bluebird notes tomorrow."):
        same(g, phrase)


def test_the_topic_or_its_value_by_a_date_is_still_cut(g, en):
    for phrase in ("We will send you Phase 4 by Friday.", "I will send you the Phase 4 price by Friday.",
                   "I will send you the Phase 4 estimate by Friday.", "I will send you the Phase 4 plan by Friday.",
                   "I will send you the Phase 4 dates in the recap by Friday.",
                   "I will send you the Phase 4 recap with the price by Friday.",
                   "I will send you the recap and Phase 4 by Friday.",
                   "I will send you a note that Phase 4 starts on Monday.",
                   # what the note carries, or a start said after "about", is the date or the deliverable itself
                   "I will send you an email with the Phase 4 plan by Friday.",
                   "I will send you a note about Phase 4 starting on Monday.",
                   "I will send you a recap on Phase 4 going live on Friday.",
                   "Я надішлю лист з планом Фази 4 до п'ятниці.",
                   # our note first, then a date given for the topic in the same sentence
                   "I will send you the Phase 4 recap by Friday, and Phase 4 starts on Monday."):
        assert kept(g, phrase) == "", phrase
    for phrase in ("We will send you the Boxwell export by Friday.",
                   "I will send you a recap with the Boxwell export release date by Friday.",
                   "I will send you the Boxwell export release date in a recap by Friday."):
        assert kept(en, phrase) == "", phrase
    assert kept(g, "I will send you the Bluebird date in a recap by Friday.") == ""
