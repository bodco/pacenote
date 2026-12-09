"""PB-203 regression guard (fix 196a6fac): the live transcriber drops prompt echoes and noise phrases and tags the
language by the script of the text.

Old code: a one or two word line made only of prompt words, "Au revoir" and "м-м-м" stayed in the transcript, and a
Cyrillic line tagged `en` stayed `en` (fix_lang_by_script did not exist). Fails on 196a6fac^, passes on the fix.
"""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

# PN_REGRESS_ROOT points at a tree of old code to prove the test fails there (see qa/regression-inventory.md)
ROOT = Path(os.environ.get("PN_REGRESS_ROOT") or Path(__file__).absolute().parents[2])
SRC = ROOT / "recorder" / "src" / "transcriber.py"


@pytest.fixture(scope="module")
def T():
    sys.path.insert(0, str(SRC.parent))
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb203", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb203"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("text", ["Au revoir.", "Наступного року", "Відповідь на екран", "м-м-м", "Мгм."])
def test_noise_phrase_alone_is_dropped(T, text):
    assert T.clean_text(text, set()) == ""


def test_noise_phrase_inside_a_sentence_is_kept(T):
    text = "We will say au revoir to the old plan on Friday."
    assert T.clean_text(text, set()) == text


def test_one_or_two_prompt_words_are_dropped(T):
    assert T.clean_text("Дзвінок.", {"дзвінок", "команди"}) == ""


def test_a_real_line_with_prompt_words_is_kept(T):
    text = "Дзвінок команди переносимо на п'ятницю"
    assert T.clean_text(text, {"дзвінок", "команди"}) == text


def test_cyrillic_text_tagged_en_becomes_uk(T):
    assert T.fix_lang_by_script("Добрий день, почнемо дзвінок", "en", ["uk", "en"]) == "uk"


def test_latin_text_tagged_uk_becomes_en(T):
    assert T.fix_lang_by_script("Good morning, let us start the call", "uk", ["uk", "en"]) == "en"


def test_short_text_keeps_its_tag(T):
    assert T.fix_lang_by_script("ok", "en", ["uk", "en"]) == "en"
