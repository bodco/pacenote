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
    # fix round 2: an oracle that is not the checker itself: the model's exact Ukrainian text is nowhere the PM or the
    # model sees it again (the window file, the engine's tips, the ask log)
    raw = (tmp_path / "out" / "call-2411.app.tips.jsonl").read_text(encoding="utf-8")
    assert "Реліз плануємо" not in raw
    assert not any("Реліз плануємо" in str(t.get("phrase") or "") for t in eng.tips)
    assert not any("Реліз плануємо" in a["a"] for a in eng.ask_log)
    # each of the 7 moments got a card, or was held only as a repeat of the same red card (never on language)
    shown = {t.get("src") for t in tips}
    held = {s.get("src") for s in timing if s.get("outcome") == "diet_red_repeat"}
    assert len(shown & set(ASKED)) >= 4 and set(ASKED) <= shown | held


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


def test_switch_moment_drops_a_ukrainian_phrase(tmp_path):
    """Fix round 1: 12 Ukrainian lines, then the client asks in English at 19:30:00 and the model answers in Ukrainian.
    The phrase language of the moment is English and only English is accepted: the Ukrainian phrase never shows
    (before the fix the Ukrainian majority of recent lines let it through)."""
    def resp(model, user):
        u = user if isinstance(user, str) else " ".join(p["text"] for p in user)
        if "ROLE classify" in u:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "release"})
        return json.dumps(UK_TIP)
    eng, clock = make(tmp_path, resp)
    for n in range(1, 13):
        feed(eng, clock, "[19:{:02d}:00] Other [S1] (uk): Добре, рухаємося далі по плану номер {}.".format(10 + n, n), n)
    feed(eng, clock, "[19:30:00] Other [S2] (en): Alex, when is the release planned?", 13)
    tips = [t for t in rows(tmp_path, "tips") if t.get("src") == "19:30:00" and not t.get("partial")]
    assert tips and all("phrase" not in t for t in tips)
    assert not eng._say_ok(UK_TIP["phrase"], eng.history[-1])


def test_backstop_judges_a_card_by_its_own_line(tmp_path):
    """A card in flight: the client asked in English, then spoke Ukrainian before the card was written. The card's
    own line (its src) decides, so the right English phrase stays and a Ukrainian one goes."""
    eng, clock = make(tmp_path, ukrainian_model([]))
    feed(eng, clock, "[19:30:00] Other [S2] (en): Alex, when is the release planned?", 1)
    feed(eng, clock, "[19:30:05] Other [S1] (uk): І ще питання про бюджет, будь ласка.", 2)
    eng.out_tips.write({"kind": "tip", "uid": "f1", "src": "19:30:00", "gist": "🎯 Реліз", "phrase": "Friday, after the tests."})
    eng.out_tips.write({"kind": "tip", "uid": "f2", "src": "19:30:00", "gist": "🎯 Реліз", "phrase": "У п'ятницю, після тестів."})
    by = {t["uid"]: t for t in rows(tmp_path, "tips") if t.get("uid") in ("f1", "f2")}
    assert by["f1"]["phrase"] == "Friday, after the tests." and "phrase" not in by["f2"]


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


def test_gist_in_the_wrong_language_is_not_shown(tmp_path):
    """Acceptance 2: the gist stays in the tips language: not mixing two in one line, not wholly the other one. A plain
    tip goes; a red card or a question to the PM gets the engine's own gist in the tips language (never lost)."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    ln = parse_line("[19:59:06] Other [S2] (en): Alex, what is the status of the rollout?", 1, "Me")
    mixed = dict(UK_TIP, gist="🟠 Mike asks about the rollout status і що блокує", level="orange",
                 phrase="The rollout waits for the security review.")
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="t3", obj=dict(mixed))
    assert eng._tip_lang(run) == "gist_language"
    english = dict(mixed, gist="🟠 Mike asks what blocks the rollout")       # the 19:39:51 symptom, wholly English
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="t6", obj=dict(english))
    assert eng._tip_lang(run) == "gist_language" and run.span["gist_lang"] == "other"
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t5", obj=dict(mixed, level="red"))
    assert eng._tip_lang(run) is None and run.span["gist_lang"] == "mixed_rewritten"
    assert run.obj["gist"] == "🟠 Other [S2] питає: «Alex, what is the status of the rollout?»"
    assert not say_lang.off_line(run.obj["gist"], "uk")
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="t7", obj=dict(english, level="red"))
    assert eng._tip_lang(run) is None and run.obj["gist"] == "🟠 Готова фраза нижче"
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t4",
                 obj=dict(UK_TIP, gist="🎯 Mike питає про Phase 4 і API", phrase="Phase 4 ships on Friday."))
    assert eng._tip_lang(run) is None and run.obj["phrase"] == "Phase 4 ships on Friday."
    assert run.obj["gist"] == "🎯 Mike питає про Phase 4 і API"        # English terms in a Ukrainian gist are fine


def test_replay_193951_question_cards_keep_a_ukrainian_gist(tmp_path):
    """The 19:39:51 symptom end to end: the client asks, the model writes the gist in English (and an English detail)
    on a direct question; the card shows with a gist in the tips language and no English detail (an orange tip with
    such a gist does not show at all: test_gist_in_the_wrong_language_is_not_shown)."""
    def resp(model, user):
        u = user if isinstance(user, str) else " ".join(p["text"] for p in user)
        if "ROLE classify" in u:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "rollout"})
        return json.dumps({"gist": "🎯 Mike asks what blocks the rollout", "level": "red", "topic": "rollout",
                           "detail": "the security review is still open", "trigger": "direct_question",
                           "phrase": "The rollout waits for the security review, we expect it on Monday."})
    eng, clock = make(tmp_path, resp)
    for n, raw in enumerate(EN_PART, 1):
        feed(eng, clock, raw, n)
    feed(eng, clock, "[19:39:51] Other [S2] (en): Alex, what blocks the rollout?", 20)
    tips = [t for t in rows(tmp_path, "tips") if t.get("kind") == "tip"]
    assert tips and all(not say_lang.off_line(t.get("gist") or "", "uk") for t in tips)
    final = [t for t in tips if t.get("src") == "19:39:51" and not t.get("partial")]
    # PB-248: a cluster tag on a card becomes "the client" (names only from the speaker map)
    assert final and final[-1]["gist"] == "🎯 Клієнт питає: «Alex, what blocks the rollout?»"
    assert final[-1]["phrase"].startswith("The rollout waits") and "detail" not in final[-1]


def test_answers_and_searches_get_the_same_gist_check(tmp_path):
    """Acceptance 2 on the answer paths: Help now, a typed question, a project search, a deep lookup. The PM asked,
    so the card shows, with the engine's gist; a quiet card nobody asked for in the wrong language is not shown."""
    def resp(model, user):
        u = user if isinstance(user, str) else " ".join(p["text"] for p in user)
        if "ROLE classify" in u:
            return json.dumps({"skip": True})
        return json.dumps({"gist": "🆘 The budget left is 40 hours", "phrase": "We have about 40 hours left.",
                           "note": "from the budget sheet of last week", "answered": True})
    eng, clock = make(tmp_path, resp)
    for n, raw in enumerate(EN_PART, 1):
        feed(eng, clock, raw, n)
    eng.on_request("sos")
    eng.on_request("ask", "скільки годин лишилось?")
    eng.drain(5)
    cards = [t for t in rows(tmp_path, "tips") if t.get("kind") in ("tip", "answer")]
    assert len(cards) >= 2 and all(not say_lang.off_line(c.get("gist") or "", "uk") for c in cards)
    assert all("note" not in c and c["phrase"] == "We have about 40 hours left." for c in cards)
    assert any(c.get("gist") == "🆘 Готова фраза нижче" for c in cards)
    assert any(c.get("gist") == "🆘 Питання: «скільки годин лишилось?»" for c in cards)
    # a deep lookup result and a quiet one
    res = {"gist": "Rollout waits for review", "phrase": "Monday.", "items": ["Review: Monday"]}
    assert eng._helper_lang(res, True, q="what blocks the rollout?") == "other"
    assert res["gist"] == "Питання: «what blocks the rollout?»"
    assert eng._helper_lang({"gist": "Rollout waits for review"}, False) == "other"


def test_a_rewritten_gist_never_points_at_a_dropped_phrase(tmp_path):
    """The engine's gist points only at what is left: the phrase is judged first. On an English call a red tip with an
    English gist and a Ukrainian phrase has nothing left and is not shown; with a fact it points at the facts. Help
    now with the same model output says the answer came in the wrong language."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    ln = parse_line("[19:45:00] Other [S2] (en): We also looked at the retries.", 1, "Me")
    bad = {"gist": "🔴 Mike pushes for a date", "level": "red", "phrase": "Реліз у п'ятницю.", "topic": "date"}
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="r1", obj=dict(bad))
    assert eng._tip_lang(run) == "gist_language" and "phrase" not in run.obj
    run = TipRun(line=ln, trigger="add_fact", span={}, gate=None, uid="r2", obj=dict(bad, items=["Release: Friday"]))
    assert eng._tip_lang(run) is None and run.obj["gist"] == "🔴 Факти нижче"
    ans = dict(bad, gist="🆘 Mike pushes for a date")
    assert eng._helper_lang(ans, True) == "other"
    assert ans["gist"] == "🆘 Відповідь прийшла не тією мовою, спробуй ще раз"


def test_the_gist_check_needs_a_tips_language_of_the_window(tmp_path):
    """The window's tips language is uk or en; any other code is not judged against English by mistake."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en", tips_lang="ru")
    obj = {"gist": "Майк спрашивает о сроках релиза", "detail": "нужно ответить сегодня"}
    assert eng._helper_lang(obj, False) is None and obj["detail"] == "нужно ответить сегодня"


def test_a_heard_card_with_a_long_english_question_still_shows(tmp_path):
    """The heard card quotes the question in the language it was said: not a two-language line."""
    c = codriver.heard_card({"heard": "When do we see the demo of the export and the retries?", "who": "Mike"},
                            "h1", "19:38:29", "19:38:30", True, True)
    assert c["gist"] == "🔎 Mike питає: «When do we see the demo of the export and the retries?»"
    assert not say_lang.off_line(c["gist"], "uk") and not say_lang.off_line(c["note"], "uk")
    long = codriver.heard_card({"heard": "When " + "do we see the demo " * 20 + "?", "who": "Mike"}, "h2", "1", "2",
                               False, True)
    assert long["gist"].endswith("”") and len(long["gist"]) <= 160


def test_a_label_the_model_wrote_is_not_a_pass(tmp_path):
    """Only the engine labels a phrase to a teammate: a model phrase "→ Emily: ..." in Ukrainian to the client goes."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    eng.speakers.side = lambda line: "client"
    ln = parse_line("[19:40:00] Other [S2] (en): Alex, when is the release?", 1, "Me")
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t8",
                 obj=dict(UK_TIP, phrase="→ Emily: Реліз у п'ятницю."))
    assert eng._tip_lang(run) is None and "phrase" not in run.obj


def test_language_checks_by_script():
    assert say_lang.wrong_language("Реліз плануємо на п'ятницю.", "en")
    assert not say_lang.wrong_language("We ship the Phase 4 API on Friday.", "en")
    assert not say_lang.wrong_language("Sure, Майк will send it.", "en")          # one name in Cyrillic is fine
    assert say_lang.wrong_language("We ship on Friday.", "uk")
    assert not say_lang.wrong_language("Так, Phase 4 API буде в п'ятницю.", "uk")
    assert not say_lang.wrong_language("OK", "en") and not say_lang.wrong_language("Так", "xx")
    assert not say_lang.mixed_line("Mike питає про Phase 4 і API", "uk")
    assert not say_lang.mixed_line('🎯 Mike питає: "when is the release planned?"', "uk")   # a quote is not mixing
    assert not say_lang.mixed_line("🎯 Mike asks about the release date", "uk")    # wholly English: not mixed,
    assert say_lang.off_line("🎯 Mike asks about the release date", "uk") == "other"   # but not the tips language
    assert say_lang.off_line("📌 Phase 4 API rollout", "uk") is None              # terms alone are fine
    assert say_lang.off_line("Джерела: release-plan.md, api-notes.md", "uk") is None   # file names are not words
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


def test_teammate_speaking_the_call_language_gets_no_label(tmp_path):
    """Fix round 2: Emily (our side) speaks English on the English call; a Ukrainian phrase is not "to her in the tips
    language", so it gets no label and is not shown (before: labelled "→ Emily: ..." whenever the line was a teammate's)."""
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en")
    eng.speakers.side = lambda line: "team"
    eng.speakers.who = lambda line: "Emily"
    ln = parse_line("[19:40:00] Other [S3] (en): Alex, will you send them the test plan?", 1, "Me")
    run = TipRun(line=ln, trigger="direct_question", span={}, gate=None, uid="t9", obj=dict(UK_TIP))
    assert eng._tip_lang(run) is None
    assert "phrase" not in run.obj and run.span["phrase_lang"] == {"dropped": True, "want": "en"}
    eng.out_tips.write(dict(run.obj, kind="tip", uid="t9", src="19:40:00"))
    last = rows(tmp_path, "tips")[-1]
    assert last["uid"] == "t9" and "phrase" not in last and "Emily" not in json.dumps(last, ensure_ascii=False)


def test_dropped_phrase_is_not_kept_in_memory(tmp_path):
    """Fix round 2: a typed question on an English call, the model answers in Ukrainian: the phrase is dropped at the
    source, so neither the engine's tips (STATE, repeats) nor the ask log (the next ask's prompt) keep it."""
    def resp(model, user):
        u = user if isinstance(user, str) else " ".join(p["text"] for p in user)
        if "ROLE classify" in u:
            return json.dumps({"skip": True})
        return json.dumps({"gist": "Бюджет: 40 годин", "phrase": "Реліз плануємо на п'ятницю, лишилось 40 годин.",
                           "answered": True})
    eng, clock = make(tmp_path, resp, output_language="en")
    for n, raw in enumerate(EN_PART, 1):
        feed(eng, clock, raw, n)
    eng.on_request("ask", "скільки годин лишилось?")
    eng.drain(5)
    assert eng.ask_log and not any("Реліз плануємо" in a["a"] for a in eng.ask_log)
    answers = [t for t in eng.tips if t.get("kind") == "answer"]
    assert answers and not any("Реліз плануємо" in str(t.get("phrase") or "") for t in answers)
    assert "Реліз плануємо" not in (tmp_path / "out" / "call-2411.app.tips.jsonl").read_text(encoding="utf-8")


def _search(tmp_path, answer, tips_lang="uk", error=""):
    """The PM's project search with no passages; the model gives `answer` (or the call fails with `error`)."""
    from livetips_m0.providers import Completion
    tmp_path = tmp_path / "run{}".format(len(list(tmp_path.glob("run*"))))
    tmp_path.mkdir()
    eng, clock = make(tmp_path, ukrainian_model([]), output_language="en", tips_lang=tips_lang)
    for n, raw in enumerate(EN_PART, 1):
        feed(eng, clock, raw, n)
    deep = []
    eng._start_deep = lambda text, kind: deep.append(text)

    def call(role, line, event, **kw):
        c = Completion(model="fake", t_start=time.monotonic())
        c.text, c.error, c.t_done = ("" if error else answer), error, time.monotonic()
        return c
    eng._call = call
    eng._project_snippets = lambda text, **kw: []
    eng.on_request("find", "знайди тест-план")
    eng.drain(5)
    found = [t for t in rows(tmp_path, "tips") if str(t.get("q", "")).startswith("find:")]
    assert len(found) == 1
    return found[0], deep


def test_search_with_nothing_found_says_so_in_the_tips_language(tmp_path):
    """Fix round 3 (blocker 1): the engine's own "nothing found" gist on a Ukrainian window. Before: the English line
    failed the gist check and was rewritten to a quote of the question, the PM never learned nothing was found."""
    for answer in ('{"skip": true}', '{"gist": "Nothing found in the project folder"}'):
        card, deep = _search(tmp_path, answer)
        assert card["gist"] == "🔎 Нічого не знайдено в папці проєкту" and deep == ["знайди тест-план"]
    card, deep = _search(tmp_path, "", error="overloaded")
    assert card["gist"] == "🔎 Пошук не вдався, спробуй ще раз" and "overloaded" not in json.dumps(card)
    # an English window: the same lines as before the fix
    card, deep = _search(tmp_path, '{"skip": true}', tips_lang="en")
    assert card["gist"] == "🔎 Nothing found in the project folder" and deep
    card, _ = _search(tmp_path, "", tips_lang="en", error="overloaded")
    assert card["gist"] == "🔎 Search failed: overloaded"


def test_search_sources_note_in_the_tips_language():
    from livetips_m0.engine import find_item
    assert find_item({"gist": "x"}, ["a.md"], "q", "1", 0.0, uk=True)["note"] == "Джерела: a.md"
    assert find_item({"gist": "x"}, ["a.md"], "q", "1", 0.0)["note"] == "Sources: a.md"


def test_not_found_card_bridge_phrase_is_in_the_call_language():
    """Fix round 2: Ukrainian tips on an English call: the gist stays Ukrainian, the bridge phrase is English (before:
    a Ukrainian bridge that the backstop then dropped, so the PM lost it)."""
    card = codriver.not_found_card({}, True, say_uk=False)
    assert card["gist"].startswith("🔎 У проєкті") and card["phrase"].startswith("Good question")
    assert codriver.not_found_card({}, True)["phrase"].startswith("Хороше питання")     # unchanged by default
    assert codriver.not_found_card({"phrase": "Monday."}, True, say_uk=False)["phrase"] == "Monday."
