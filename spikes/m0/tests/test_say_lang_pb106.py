"""PB-106: a ready phrase for the other side is in the call's output language, not the tips language.

The run of 24.11 (19:16): the call went English from 19:27, tips were in Ukrainian, and 7 phrases to the client came in
Ukrainian. The replay below is that call's shape (synthetic lines, no real text): an English part after a Ukrainian
start, the client's questions at the 7 times of the run, and a model that answers in Ukrainian."""
import json
import time

from livetips_m0 import call_language, codriver, say_lang
from livetips_m0.engine import TipRun, no_ready_answer
from livetips_m0.providers import FakeProvider
from livetips_m0.replay import build_engine
from livetips_m0.transcript import parse_line

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Alex"], "langs": ["uk", "en"], "tips_lang": "uk",
       "active_rate_seconds": 0, "periodic_classify_s": 999, "speech_card": False, "situation": False,
       "red_burst_s": 0, "phrase_repeat_min": 1.1, "hedge": {"enabled": False}, "deep_lookup": False,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}

UK_START = ["[19:17:02] Me (uk): Привіт, почнемо з короткого статусу.",
            "[19:17:30] Other [S1] (uk): Добре, я тільки підключився.",
            "[19:18:10] Me (uk): Зараз підключиться Mike, далі англійською."]
EN_PART = ["[19:27:05] Other [S2] (en): Hi all, sorry I am late.",
           "[19:27:40] Me (en): No worries, we just started the release topic.",
           "[19:28:30] Other [S2] (en): Good, I have a few questions about the plan.",
           "[19:30:12] Me (en): Sure, go ahead.",
           "[19:31:44] Other [S2] (en): We looked at the staging build last week.",
           "[19:33:05] Me (en): Great, the team fixed the export issue there."]
# the 7 times a phrase to the client came in Ukrainian in the run
ASKED = ["19:34:54", "19:35:40", "19:36:05", "19:38:02", "19:38:21", "19:38:29", "19:39:20"]
QUESTIONS = ["Alex, when is the release planned?", "Alex, who owns the payment retries?",
             "Alex, can you share the test plan?", "Alex, what is the budget left?",
             "Alex, is the CSV export in scope?", "Alex, when do we see the demo?", "Alex, what blocks the rollout?"]

UK_TIP = {"gist": "🎯 Mike питає про термін релізу", "level": "red", "topic": "термін релізу",
          "phrase": "Реліз плануємо на п'ятницю, після другого раунду тестів.", "trigger": "direct_question"}


def call_md(tmp_path):
    md = tmp_path / "call-2411.md"
    md.write_text("# Live transcript: call-2411\n\n- Project: demo\n\n", encoding="utf-8")
    return md


def make(tmp_path, responder, **extra):
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), **extra)
    clock = {"t": 19 * 3600 + 17 * 60.0}
    eng, _ = build_engine(cfg, call_md(tmp_path), tmp_path / "out", lambda: clock["t"], FakeProvider(responder, 0.0, 0.0))
    return eng, clock


def feed(eng, clock, raw, n):
    ln = parse_line(raw, n, "Me")
    clock["t"] = ln.t_s + 1.0
    eng.on_line(ln)
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)


def rows(tmp_path, name):
    p = tmp_path / "out" / ("call-2411.app." + name + ".jsonl")
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def ukrainian_model(seen):
    def resp(model, user):
        seen.append(user if isinstance(user, str) else " ".join(p["text"] for p in user))
        if "ROLE classify" in seen[-1]:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "release"})
        return json.dumps(dict(UK_TIP, topic="термін релізу " + str(len(seen))))
    return resp


def replay_2411(tmp_path):
    seen = []
    eng, clock = make(tmp_path, ukrainian_model(seen))
    n = 0
    for raw in UK_START + EN_PART:
        n += 1
        feed(eng, clock, raw, n)
    for t, q in zip(ASKED, QUESTIONS):
        n += 1
        feed(eng, clock, "[{}] Other [S2] (en): {}".format(t, q), n)
    eng.on_request("sos")                    # HELP NOW: the answer path, the same Ukrainian model
    eng.drain(5)
    return eng, seen


def test_replay_2411_shows_no_phrase_to_the_client_in_ukrainian(tmp_path):
    """Acceptance 4 (and 1, 3): zero non-English phrases addressed to the client; the cards still show."""
    eng, seen = replay_2411(tmp_path)
    tips = [t for t in rows(tmp_path, "tips") if t.get("kind") in ("tip", "answer") and not t.get("partial")]
    assert tips, "the replay shows cards"
    bad = [t for t in tips if say_lang.wrong_language(t.get("phrase") or "", "en")]
    assert bad == []
    assert any(t.get("gist", "").startswith(("🎯", "🆘")) for t in tips)
    timing = rows(tmp_path, "timing")
    dropped = [s for s in timing if (s.get("phrase_lang") or {}).get("dropped")
               or s.get("outcome") == "phrase_wrong_language"]
    assert dropped and all((s.get("phrase_lang") or s).get("want") == "en" for s in dropped)
    # acceptance 1: every tip request after the switch names English as the phrase language
    tip_prompts = [u for u in seen if "ROLE tip" in u]
    assert tip_prompts and all("Phrase language: English." in u for u in tip_prompts)


def test_say_lang_follows_the_call_and_the_pm_choice(tmp_path):
    eng, clock = make(tmp_path, ukrainian_model([]))
    for n, raw in enumerate(UK_START, 1):
        feed(eng, clock, raw, n)
    assert eng._say_lang() == "uk" and eng.prompt.say_lang == "Ukrainian"
    for n, raw in enumerate(EN_PART, 10):
        feed(eng, clock, raw, n)
    assert eng._say_lang() == "en" and eng.prompt.say_lang == "English"
    assert eng._lang_spec() == "Ukrainian (the phrase, said aloud to the other side: English)"
    # the PM's Output language choice for this call (the outlang sidecar) wins over what is spoken
    call_language.write_sidecar(eng.cfg["call_file"], output_language="uk")
    assert eng._say_lang() == "uk" and eng._lang_spec() == "Ukrainian"


def test_switch_moment_keeps_an_english_phrase_after_a_ukrainian_part(tmp_path):
    """The language of the moment: 12 Ukrainian lines, then the client asks in English. The prompt names English and
    a correct English phrase is kept (the majority of recent lines is still Ukrainian)."""
    seen = []

    def resp(model, user):
        seen.append(user if isinstance(user, str) else " ".join(p["text"] for p in user))
        if "ROLE classify" in seen[-1]:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "release"})
        return json.dumps(dict(UK_TIP, phrase="The release is planned for Friday, after the second test round."))
    eng, clock = make(tmp_path, resp)
    for n in range(1, 13):
        feed(eng, clock, "[19:{:02d}:00] Other [S1] (uk): Добре, рухаємося далі по плану номер {}.".format(10 + n, n), n)
    feed(eng, clock, "[19:30:00] Other [S2] (en): Alex, when is the release planned?", 13)
    assert eng._say_lang(eng.history[-1]) == "en" and eng.prompt.say_lang == "English"
    tips = [t for t in rows(tmp_path, "tips") if t.get("kind") == "tip" and not t.get("partial")]
    assert tips and tips[-1]["phrase"].startswith("The release is planned")
    assert [u for u in seen if "ROLE tip" in u][-1].count("Phrase language: English.") == 1
    # the PM's own line does not take the language of the moment back to the Ukrainian majority
    feed(eng, clock, "[19:30:20] Me (en): Sure, one second.", 14)
    assert eng.prompt.say_lang == "English"
    n = len(seen)
    eng.on_request("sos")                   # HELP NOW right after the PM's line
    eng.drain(5)
    assert any("Phrase language: English." in u for u in seen[n:] if "ROLE classify" not in u)


def test_backstop_drops_a_wrong_phrase_on_every_path(tmp_path):
    """Acceptance 3: answers, deep lookups, cards: whatever writes a card, a phrase in the wrong language never
    reaches the window; the PM's own speech card is left alone."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    eng.out_tips.write({"kind": "answer", "uid": "a1", "gist": "Відповідь з папки", "phrase": "Так, ми це зробимо."})
    eng.out_tips.write({"kind": "tip", "uid": "a2", "gist": "📌 Реліз", "phrase": "Release is on Friday."})
    eng.out_tips.write({"kind": "speech", "uid": "speech", "gist": "Твій спіч", "phrase": "Привіт усім."})
    by = {t["uid"]: t for t in rows(tmp_path, "tips")}
    assert "phrase" not in by["a1"] and by["a1"]["gist"] == "Відповідь з папки"
    assert by["a2"]["phrase"] == "Release is on Friday."
    assert by["speech"]["phrase"] == "Привіт усім."
    assert [s["uid"] for s in rows(tmp_path, "timing") if s.get("outcome") == "phrase_wrong_language"] == ["a1"]


def test_teammate_phrase_in_the_owner_language_is_labelled(tmp_path):
    """Acceptance 5: Emily (our side) asked in Ukrainian; the phrase to her stays in Ukrainian, labelled with her name."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    eng.speakers.side = lambda line: "team"
    eng.speakers.who = lambda line: "Emily"
    ln = parse_line("[19:40:00] Other [S3] (uk): Alex, ти скинеш їм план тестів?", 1, "Me")
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t1", obj=dict(UK_TIP))
    assert eng._tip_lang(run) is None
    assert run.obj["phrase"] == "→ Emily: Реліз плануємо на п'ятницю, після другого раунду тестів."
    eng.out_tips.write(dict(run.obj, kind="tip", uid="t1"))
    assert rows(tmp_path, "tips")[-1]["phrase"].startswith("→ Emily: ")
    # the same line from the client side: the Ukrainian phrase goes
    eng.speakers.side = lambda line: "client"
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t2", obj=dict(UK_TIP))
    assert eng._tip_lang(run) is None and "phrase" not in run.obj and run.span["phrase_lang"]["want"] == "en"


def test_gist_mixing_two_languages_is_not_shown(tmp_path):
    """Acceptance 2: the gist stays in the tips language and never mixes two languages in one line."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    ln = parse_line("[19:59:06] Other [S2] (en): Alex, what is the status of the rollout?", 1, "Me")
    mixed = dict(UK_TIP, gist="🟠 Mike asks about the rollout status і що блокує", level="orange")
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="t3", obj=mixed)
    assert eng._tip_lang(run) == "gist_language"
    # a red card or a question to the PM is never lost on it, only logged
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t5", obj=dict(mixed, level="red"))
    assert eng._tip_lang(run) is None and run.span["gist_lang"] == "mixed"
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t4",
                 obj=dict(UK_TIP, gist="🎯 Mike питає про Phase 4 і API", phrase="Phase 4 ships on Friday."))
    assert eng._tip_lang(run) is None and run.obj["phrase"] == "Phase 4 ships on Friday."


def test_language_checks_by_script():
    assert say_lang.wrong_language("Реліз плануємо на п'ятницю.", "en")
    assert not say_lang.wrong_language("We ship the Phase 4 API on Friday.", "en")
    assert not say_lang.wrong_language("Sure, Майк will send it.", "en")          # one name in Cyrillic is fine
    assert say_lang.wrong_language("We ship on Friday.", "uk")
    assert not say_lang.wrong_language("Так, Phase 4 API буде в п'ятницю.", "uk")
    assert not say_lang.wrong_language("OK", "en") and not say_lang.wrong_language("Так", "xx")
    assert not say_lang.mixed_line("Mike питає про Phase 4 і API", "uk")
    assert not say_lang.mixed_line('🎯 Mike питає: "when is the release planned?"', "uk")   # a quote is not mixing
    assert not say_lang.mixed_line("🎯 Mike asks about the release date", "uk")    # wholly English: not mixed
    assert not say_lang.mixed_line("🔴 Без цифр зараз", "en")                     # a red warning still shows
    assert say_lang.mixed_line("🎯 Mike asks about the rollout status і що блокує", "uk")
    assert say_lang.mixed_line("🎯 Mike питає про release", "en")
    assert not say_lang.mixed_line("🎯 Mike asks about the release", "en")


def test_no_ready_answer_and_primer_event_keep_the_phrase_in_the_call_language():
    card = no_ready_answer("sos", True, say_uk=False)
    assert card["gist"].startswith("🆘 Готової") and card["phrase"].startswith("Give me a minute")
    assert no_ready_answer("sos", True)["phrase"].startswith("Дайте")          # unchanged without the call language
    ev = codriver.event_for("topic_primer", topic="release", lang="Ukrainian")
    assert "not in Ukrainian unless they are the same" in ev
