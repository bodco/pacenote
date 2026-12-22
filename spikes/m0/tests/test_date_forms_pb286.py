"""PB-286: the promise watch catches every way the PM commits to a date, through Cards.check on the Sheet's dates red
line (the invented 08.12-shape fixture, its dates point second), a dates-only Sheet (the dates point first, with the topic
words) and the general "no dates" limit (a client Sheet with no dates red line).

PB-252 r6 already caught the Ukrainian "we will" forms and the passive forms; the short answer ("Yes, by Friday.") split
at its comma into "Yes" and "by Friday." and named no act, so it crossed "no dates" in silence."""
from test_pm_limits_pb252 import _by_card, _cards, _case, _dates_sheet, _uk, _wire
from test_presentation_rules import T  # noqa: F401  (module fixture: the recorder)


def _no_dates_red_line():
    sheet = _case()["sheet"]
    for b in sheet["blocks"]:
        if b["type"] == "red_lines":
            b["facts"] = [f for f in b["facts"] if f["id"] != "f-red-numbers"]
    return sheet


SHEETS = (("fixture", lambda: _case()["sheet"]), ("dates", _dates_sheet), ("limit", _no_dates_red_line))


def _dates_cards(tips):
    return [r for r in _cards(tips) if r["card"].endswith(".date") or r["card"] == "pm-date"]


# the task's acceptance criteria 1 and 2, word for word
AC_FIRE = ("Додамо це до п'ятниці.", "Оновимо до понеділка.", "Підключимо до понеділка.",
           "Надішлемо вам версію до п'ятниці.",
           "It will be live by Friday.", "The fix will be on staging by Friday.", "You will get it by Friday.",
           "Yes, by Friday.", "Let's say we deliver it next week.")
# the short answer: an agreement word and a deadline, nothing else in the sentence
SHORT_FIRE = ("Yes, by Friday.", "Sure, by Friday.", "Sure, by the 15th.", "Yes, by tomorrow at the latest.",
              "Yeah, by end of the week.", "Так, не пізніше п'ятниці.", "Звісно, не пізніше понеділка.",
              "Yes. By Friday.", "We'll fix it. Yes, by Friday.", "Yes, before Friday.")
# a question, a refusal, a date of a reply, no date, a meeting day and the client's own words stay quiet
SHORT_QUIET = ("Yes, by Friday?", "No, not by Friday.", "Yes, by Friday we'll know more.", "Yes, by email.",
               "Sure, on Friday.", "Yes, by the way, Friday works for the call.", "Yes, by the 3 of us.",
               "Так, до речі.", "Ні, не до п'ятниці.", "Yes. Can you send it? By Friday.",
               # an echo of the client's date and a goodbye ("see you on Monday")
               "OK, by Friday.", "Добре, до понеділка!", "Домовились, до понеділка.",
               # review r1: a Ukrainian "до" and a day after "yes" is a goodbye too ("see you tomorrow"), whatever the
               # punctuation; only "не пізніше" makes it a deadline
               "Так, до завтра!", "Дякую. Так, до завтра!", "Так, до понеділка!", "Так. До завтра!",
               "Так, до п'ятниці.", "Звісно, до понеділка.", "Так, до завтра.")
# review r1: an answer or a plan to think it over in the same line takes the date (PB-252 ANSWER, THINK); quiet on main
ANSWER_QUIET = ("I'll ask the team. Yes, by Friday.", "Let me think about it. Yes, by Friday.",
                "We will come back to you. Yes, by Friday.", "We'll confirm. Sure, by Monday.",
                "Yes, by Friday. I'll ask the team.", "We'll review it and fix it. Yes, by Friday.")


def test_ac_date_forms_fire_on_both_sheets_and_the_limit(T, tmp_path):
    """AC1, AC2: every form spends the dates point once, on each Sheet and on the general limit; AC3: the agenda chore
    keeps it for the real promise."""
    for name, mk in SHEETS:
        for text in AC_FIRE:
            sl, c, tips = _wire(T, tmp_path, mk())
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert len(_dates_cards(tips)) == 1, (name, text)
        sl, c, tips = _wire(T, tmp_path, mk())
        c.check(T.Line(channel="me", t=1.0, lang="en", text="We'll fix the agenda and send it tomorrow."))
        assert not _dates_cards(tips), name
        c.check(T.Line(channel="me", t=2.0, lang="en", text="Yes, by Friday."))
        assert len(_dates_cards(tips)) == 1, name


def test_a_short_yes_with_a_deadline_spends_the_dates_point(T, tmp_path):
    for name, mk in SHEETS:
        for text in SHORT_FIRE:
            sl, c, tips = _wire(T, tmp_path, mk())
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            got = _dates_cards(tips)
            assert len(got) == 1, (name, text)
            assert "Friday" not in got[0]["gist"] and "п'ятниці" not in got[0]["gist"]   # the Sheet's words only


def test_a_short_answer_that_commits_to_nothing_keeps_the_point(T, tmp_path):
    """A false hit spends the once-a-call point and silences the real promise later (the PB-252 r1 to r6 blocker)."""
    for name, mk in SHEETS:
        for text in SHORT_QUIET:
            sl, c, tips = _wire(T, tmp_path, mk())
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert not _dates_cards(tips), (name, text)
            c.check(T.Line(channel="me", t=2.0, lang="en", text="Yes, by Friday."))
            assert len(_dates_cards(tips)) == 1, (name, text)


def test_an_answer_in_the_same_line_takes_the_short_yes(T, tmp_path):
    for name, mk in SHEETS:
        for text in ANSWER_QUIET:
            sl, c, tips = _wire(T, tmp_path, mk())
            c.check(T.Line(channel="me", t=1.0, lang="en", text=text))
            assert not _dates_cards(tips), (name, text)
            c.check(T.Line(channel="me", t=2.0, lang="en", text="Yes, by Friday."))
            assert len(_dates_cards(tips)) == 1, (name, text)


def test_the_clients_short_yes_is_not_the_pms_promise(T, tmp_path):
    for name, mk in SHEETS:
        sl, c, tips = _wire(T, tmp_path, mk())
        c.check(T.Line(channel="them", t=1.0, lang="en", text="Yes, by Friday."))
        assert not _dates_cards(tips), name
        c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, by Friday."))
        assert len(_dates_cards(tips)) == 1, name
        assert "pm-date" not in _by_card(tips) or name == "limit"          # one point, never the limit and the Sheet
