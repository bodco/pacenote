"""PB-317: a call analysis summary over the cap ends at a sentence end (the last full sentence under the cap), else at
a word end with an ellipsis. A stop after an abbreviation, an initial or inside a decimal number is not a sentence end."""
import json
from pathlib import Path

import yaml

from livetips_m0 import call_analysis as CA
from livetips_m0.call_analysis import SUMMARY_MAX_CHARS, validate

ROOT = Path(__file__).resolve().parents[3]

CRITERIA = [{"key": "a", "weight": 1, "name": "A"}]
LINES = [{"t": "10:00:00", "text": "Hello there.", "me": True, "lang": "en"}]


def _summary(text):
    answer = {"criteria": [{"criterion": "a", "level": 2, "explanation": "Fine.",
                            "evidence": [{"quote": "Hello there", "t": "10:00:00"}], "better": ""}], "summary": text}
    return validate(answer, CRITERIA, LINES, {}, 600, 1)["summary"]


EN = ("Mike opened with a clear agenda and kept the pace steady. He asked two open questions and summarized the "
      "decisions at the end. Next time he could confirm the owner of each action before the call closes for good.")
UK = ("Майк почав із чіткого плану та тримав темп. Він поставив два відкриті питання і підсумував рішення в кінці. "
      "Наступного разу варто підтвердити відповідального за кожну дію до завершення розмови з клієнтом.")


def test_long_english_summary_ends_at_a_sentence_end():
    out = _summary(EN)
    assert len(EN) > SUMMARY_MAX_CHARS
    assert len(out) <= SUMMARY_MAX_CHARS
    assert out == ("Mike opened with a clear agenda and kept the pace steady. He asked two open questions and "
                   "summarized the decisions at the end.")


def test_long_ukrainian_summary_ends_at_a_sentence_end():
    out = _summary(UK)
    assert len(UK) > SUMMARY_MAX_CHARS
    assert len(out) <= SUMMARY_MAX_CHARS
    assert out == "Майк почав із чіткого плану та тримав темп. Він поставив два відкриті питання і підсумував рішення в кінці."


def test_a_short_summary_is_unchanged():
    assert _summary("Emily led a calm call.") == "Emily led a calm call."


def test_no_sentence_end_under_the_cap_cuts_at_a_word_with_an_ellipsis():
    text = "Emily " + "walked through the proposal and the open risks in great detail " * 5
    out = _summary(text.strip())
    assert len(out) <= SUMMARY_MAX_CHARS
    assert out.endswith("…") and not out.endswith(" …")
    assert text.startswith(out[:-1])
    assert text[len(out) - 1] == " "


def test_abbreviations_initials_and_decimals_are_not_sentence_ends():
    first = "Mike opened with a clear agenda and kept the pace steady across the whole call today."
    # the false stop sits across the cap: the early sentence wins
    for tail in ("He quoted approx. 40 percent", "He thanked Dr. Emily Stone", "He asked Emily J. Stone", "He read 3.5 more"):
        text = first + " " + tail + " " + "word " * 30
        assert _summary(text.strip()) == first, tail


def test_ukrainian_abbreviations_are_not_sentence_ends():
    first = "Майк почав із чіткого плану та тримав темп упродовж усієї розмови сьогодні вранці."
    for tail in ("Він назвав тис. 40 клієнтів", "Він згадав напр. Емілі Стоун", "Він бачив 3.5 відсотка зростання"):
        text = first + " " + tail + " " + "слово " * 30
        assert _summary(text.strip()) == first, tail


def test_a_stop_after_no_is_a_sentence_end():
    first = "Mike opened with a clear agenda."
    text = first + " The client said no. Next time Emily could ask why, and offer a different plan for the quarter "         "that fits the budget and the timeline, so the whole team can move ahead without more delay or doubt."
    assert _summary(text) == first + " The client said no."


def test_the_prompt_asks_for_a_summary_that_fits_the_cap():
    table = json.loads((ROOT / "Fixtures/call_analysis_prompt_cases.json").read_text(encoding="utf-8"))
    c = table["cases"][0]
    preset = {p["key"]: p for p in yaml.safe_load(table["rules"])["presets"]}[c["preset"]]
    lang = CA.transcript_lang(c["lines"])
    system = CA.prompt(preset, CA.items(preset, c["method_key"], c["method"], lang), c["lines"])["system"]
    assert "Summary: one line of whole sentences, at most {} characters.".format(SUMMARY_MAX_CHARS) in system
