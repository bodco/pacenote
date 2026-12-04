"""PB-169: the ANSWER card on a Ukrainian call (tips language uk) is Ukrainian whole: the question line, the headline,
the explanation and the bullets, also when the model works from an English source and writes in English.

Synthetic data only (Mike, Emily). The transcript is Ukrainian, the sources and the model's text are English."""
import json
import time

from livetips_m0 import codriver, say_lang
from livetips_m0.engine import point_text
from livetips_m0.transcript import parse_line
from test_say_lang_pb106 import CFG, call_md, feed, make, rows

QLINE = "[19:40:10] Other [S2] (uk): Emily, коли ми плануємо реліз експорту?"
UK_START = ["[19:39:02] Me (uk): Привіт, почнемо зі статусу.", "[19:39:30] Other [S2] (uk): Добре, я на зв'язку."]

EN_ANSWER = {"gist": "🟠 Mike asks: «When do we plan the export release?»", "level": "orange", "topic": "export release",
             "why": "The release plan says the export ships after the second test round.",
             "items": ["Release plan: Friday after QA", "The owner is Emily, the demo is on Monday"],
             "phrase": "Реліз плануємо на п'ятницю, після другого раунду тестів.",
             "note": "Source: Q4 Release Plan (English title)"}


def english_model(tip):
    def resp(model, user):
        u = user if isinstance(user, str) else " ".join(p["text"] for p in user)
        if "ROLE classify" in u:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "export release"})
        return json.dumps(tip)
    return resp


def card_text_fields(c):
    out = [c.get("gist") or "", c.get("why") or "", c.get("detail") or "", c.get("note") or ""]
    return out + [point_text(i) for i in (c.get("items") or [])]


def run_call(tmp_path, tip, **extra):
    eng, clock = make(tmp_path, english_model(tip), answer_any=True, **extra)
    for n, raw in enumerate(UK_START + [QLINE], 1):
        feed(eng, clock, raw, n)
    eng.drain(5)
    return eng, rows(tmp_path, "tips")


def test_question_any_tip_on_a_ukrainian_call_is_ukrainian_whole(tmp_path):
    eng, tips = run_call(tmp_path, EN_ANSWER)
    shown = [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]
    assert shown, tips
    for c in shown:
        for f in card_text_fields(c):
            assert not say_lang.off_line(f, "uk"), (f, c)
        assert "When do we plan" not in c["gist"], c            # the question line is what was said, not a translation
        assert "Release plan: Friday" not in json.dumps(c.get("items"), ensure_ascii=False)


def test_heard_card_quotes_the_question_as_it_was_said(tmp_path):
    tip = {"skip": True, "reason": "not in context", "heard": "When do we plan the export release?", "who": "Mike",
           "search": "export release date"}
    eng, clock = make(tmp_path, english_model(tip), answer_any=True, deep_lookup=True)
    eng._start_deep = lambda q, kind: None
    for n, raw in enumerate(UK_START + [QLINE], 1):
        feed(eng, clock, raw, n)
    eng.drain(5)
    heard = [t for t in rows(tmp_path, "tips") if t.get("trigger") == "heard"]
    assert len(heard) == 1, rows(tmp_path, "tips")
    assert "коли ми плануємо реліз" in heard[0]["gist"] and "When do we plan" not in heard[0]["gist"]
    assert "When do we plan" not in heard[0].get("q", "")


def test_deep_answer_on_an_english_source_is_ukrainian_whole(tmp_path):
    eng, clock = make(tmp_path, english_model({"skip": True}), answer_any=True)
    for n, raw in enumerate(UK_START + [QLINE], 1):
        feed(eng, clock, raw, n)
    asked = []

    class Agent:
        def ask(self, question, tail, lang, background=False, who=""):
            asked.append(lang)
            return {"answered": True, "gist": "Release is planned for Friday after the second test round",
                    "phrase": "Реліз плануємо на п'ятницю.", "items": ["Release plan: Friday after QA", "Demo on Monday, owner Emily"],
                    "sources": ["docs/Q4 Release Plan.md"], "cost_usd": 0.0}

        def call_budget_left(self):
            return True
    eng._call_agent = lambda: Agent()
    eng._run_deep("Emily, коли ми плануємо реліз експорту?", "ask", [])
    answers = [t for t in rows(tmp_path, "tips") if t.get("kind") == "answer"]
    assert answers, rows(tmp_path, "tips")
    for c in answers:
        for f in card_text_fields(c):
            assert not say_lang.off_line(f, "uk"), (f, c)
        assert c["note"].startswith("Джерела: ") and "Q4 Release Plan" in c["note"]     # the title is quoted as is
    assert "Ukrainian" in asked[0]


def test_every_request_names_the_tips_language_for_every_field():
    ev = codriver.event_for("question_any", who="Mike", lang="Ukrainian")
    tail = ev.split("Write ")[-1]
    assert "'asks' in Ukrainian" in tail and "why, items and note in Ukrainian" in ev and "never translated" in tail
    assert "'asks'" not in codriver.event_for("reflect", who="Mike", lang="Ukrainian")
    assert "English source" in ev and "as they are" in ev
    assert "in the language it was said (never translated)" in codriver.QUESTION_ANY_EVENT   # the heard question
    from livetips_m0 import agent, deep
    for s in (deep.SYSTEM, deep.LOCAL_SYSTEM, agent.SYSTEM):
        assert "another language" in s.split("Write gist")[-1][:400] and "as they are" in s


def test_english_tips_language_stays_english(tmp_path):
    en = dict(EN_ANSWER, phrase="We plan the release for Friday.", note="Source: Q4 Release Plan")
    eng, clock = make(tmp_path, english_model(en), answer_any=True, tips_lang="en", output_language="en")
    for n, raw in enumerate(["[19:39:02] Me (en): Hi, let us start with the status.",
                             "[19:40:10] Other [S2] (en): Emily, when do we plan the export release?"], 1):
        feed(eng, clock, raw, n)
    eng.drain(5)
    shown = [t for t in rows(tmp_path, "tips") if t.get("kind") == "tip" and not t.get("partial")]
    assert shown and "When do we plan the export release?" in shown[0]["gist"]
    assert shown[0]["items"] == EN_ANSWER["items"]


def test_a_quoted_source_title_in_the_gist_is_kept_and_asks_is_in_the_tips_language(tmp_path):
    eng, clock = make(tmp_path, english_model({"skip": True}), answer_any=True)
    ln = parse_line(QLINE, 1, "Me")
    obj = {"gist": "🟠 Mike asks: «When do we plan the export release?» see «Q4 Release Plan»"}
    eng._requote(obj, ln)
    assert obj["gist"] == "🟠 Mike питає: «Emily, коли ми плануємо реліз експорту?» see «Q4 Release Plan»"


# r1: bullets with English terms stay; only an answer card loses a bullet wholly in English
TERM_BULLETS = ["Ліміт rate limit per user погоджено","Перенести rollout на staging після review sign-off та smoke tests",
                "Звіт у docs/Q4 Release Plan.md"]


def test_ukrainian_bullets_with_english_terms_stay_on_an_answer_card(tmp_path):
    tip = dict(EN_ANSWER, items=TERM_BULLETS + ["The owner is Emily, the demo is on Monday"])
    eng, tips = run_call(tmp_path, tip)
    shown = [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]
    assert shown, tips
    assert [point_text(i) for i in shown[0]["items"]] == TERM_BULLETS, shown[0]
    assert say_lang.off_line(TERM_BULLETS[1], "uk") == "mixed"          # the round-0 check dropped this bullet
    assert say_lang.other_bullet("Release plan: Friday after QA", "uk")  # deliberate: 2+ English words, no Cyrillic


def test_other_card_kinds_keep_their_bullets(tmp_path):
    eng, clock = make(tmp_path, english_model({"skip": True}), answer_any=True)
    obj = {"gist": "Ризик: реліз зсувається", "items": ["Release plan: Friday after QA", "Ліміт rate limit 500 req/min"]}
    eng._helper_lang(obj, True)                                        # a red wrap card, a find card: as on main
    assert obj["items"] == ["Release plan: Friday after QA", "Ліміт rate limit 500 req/min"]
    eng._helper_lang(obj, True, items=True)                            # an answer card: the English bullet goes
    assert obj["items"] == ["Ліміт rate limit 500 req/min"]


# r1: on a long line the quote keeps the question, not the preamble
LONG_Q = ("[19:40:10] Other [S2] (uk): Дивіться, ми вчора довго обговорювали з командою дизайну нові макети для "
          "мобільної версії, і загалом все виглядає добре, хоча лишилось кілька дрібних правок по кольорах. "
          "Emily, коли ми плануємо реліз експорту для всіх клієнтів?")


def test_quote_of_a_long_line_keeps_the_question(tmp_path):
    from livetips_m0.engine import question_said
    eng, clock = make(tmp_path, english_model({"skip": True}), answer_any=True)
    ln = parse_line(LONG_Q, 1, "Me")
    obj = {"gist": "🟠 Mike asks: «When do we plan the export release for all clients?»"}
    eng._requote(obj, ln)
    assert obj["gist"] == "🟠 Mike питає: «Emily, коли ми плануємо реліз експорту для всіх клієнтів?»", obj
    assert "?" not in ln.text[:100]                                     # the round-0 head cut lost the question
    long_one = "Emily, " + "дуже " * 40 + "коли реліз?"
    said = question_said(long_one)
    assert said.startswith("…") and said.endswith("коли реліз?") and len(said) <= 100
    assert question_said("Добре, дякую. Emily, коли ми плануємо реліз експорту? Так?") == \
        "Emily, коли ми плануємо реліз експорту? Так?"                  # a tag question keeps the question before it
    assert question_said("коли реліз експорту") == "коли реліз експорту"   # no "?": the line (its tail when long)


def test_heard_card_on_a_long_line_quotes_the_question(tmp_path):
    tip = {"skip": True, "reason": "not in context", "heard": "When do we plan the export release for all clients?",
           "who": "Mike", "search": "export release date"}
    eng, clock = make(tmp_path, english_model(tip), answer_any=True, deep_lookup=True)
    eng._start_deep = lambda q, kind: None
    for n, raw in enumerate(UK_START + [LONG_Q], 1):
        feed(eng, clock, raw, n)
    eng.drain(5)
    heard = [t for t in rows(tmp_path, "tips") if t.get("trigger") == "heard"]
    assert len(heard) == 1, rows(tmp_path, "tips")
    assert "коли ми плануємо реліз експорту для всіх клієнтів?" in heard[0]["gist"], heard[0]
    assert "Дивіться" not in heard[0]["gist"]
    assert "When do we plan" not in heard[0].get("q", "")
