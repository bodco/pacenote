"""PB-267: when the speech is in a language the call does not allow, the tips window offers to add it or switch to it.

The detector and the offer logic live in recorder/src/language_offer.py; transcriber.py only hooks it into the segment
path, the tips-window language switch (call_lang, the path PB-266 remembers per project) and the ASR worker (redo of
the lines heard since the mismatch)."""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src"
sys.path.insert(0, str(SRC))

import language_offer as LO  # noqa: E402

SR = 16000


class Seg:
    """The fields of transcriber.Segment the offer reads."""

    def __init__(self, t, secs=5.0, channel="them"):
        self.channel, self.t_start, self.t_end = channel, t, t + secs
        self.audio = np.full(int(secs * SR), 0.05, dtype=np.float32)
        self.speech_s = secs


class Line:
    def __init__(self, seq, text="Good afternoon, let us start", lang="en"):
        self.seq, self.text, self.lang, self.translated_from = seq, text, lang, None
        self.credit = (lang, 5.0)


def cfg(langs=("en",), me="en"):
    langs = list(langs)
    return {"langs": langs, "me_lang": me, "me_langs": langs if len(langs) > 1 else [me], "lang_foreign_min": 0.5}


def uk_detector(calls):
    def detect(audio):
        calls.append(len(audio))
        return {"uk": 0.9, "en": 0.05}
    return detect


def feed(offer, c, n, t0=1000.0, secs=5.0, detector=None, text="Good afternoon, let us start", tf=None, channel="them"):
    """n segments of `secs` each; -> the offers that fired (None for a segment that fired nothing)."""
    out = []
    for i in range(n):
        seg = Seg(t0 + i * secs, secs, channel)
        out.append(offer.observe(seg, Line(i + 1, text), (text, c["langs"][0], tf), c, detector))
    return out


def test_a_fake_detector_hearing_uk_in_an_en_only_call_offers_it_once_and_add_is_en_uk():
    c, calls = cfg(), []
    offer = LO.LanguageOffer(c)
    fired = [o for o in feed(offer, c, 12, detector=uk_detector(calls)) if o]
    assert len(fired) == 1, fired                       # once, even with 60 s of Ukrainian
    o = fired[0]
    assert o["lang"] == "uk" and o["add"] == "en+uk" and o["switch"] == "uk"
    assert o["heard_s"] >= 20 and calls                 # the detector ran: a one-language call has no detection of its own
    assert offer.offer == o                             # still shown until answered


def test_the_offer_waits_for_about_20_s_of_the_other_language():
    c = cfg()
    offer = LO.LanguageOffer(c)
    assert not any(feed(offer, c, 3, detector=uk_detector([])))       # 15 s: not yet
    assert any(feed(offer, c, 1, t0=1015.0, detector=uk_detector([])))  # 20 s: offered


def test_the_other_language_must_dominate_the_recent_speech():
    c = cfg()
    offer = LO.LanguageOffer(c)
    en = lambda a: {"en": 0.9, "uk": 0.05}
    t = 1000.0
    for i in range(10):                                  # 25 s of uk inside 50 s of en: never the main language
        det = uk_detector([]) if i % 2 else en
        assert offer.observe(Seg(t, 5.0), Line(i), ("Hello there", "en", None), c, det) is None
        t += 5.0
        assert offer.observe(Seg(t, 5.0), Line(i), ("Hello there", "en", None), c, en) is None
        t += 5.0


def test_not_now_hides_it_for_the_call_and_it_is_asked_at_most_once_per_language():
    c = cfg()
    offer = LO.LanguageOffer(c)
    assert any(feed(offer, c, 5, detector=uk_detector([])))
    offer.answer("not_now", "uk")
    assert offer.offer is None
    assert not any(feed(offer, c, 20, t0=2000.0, detector=uk_detector([])))   # minutes more of Ukrainian: not asked again
    assert offer.pending() == 0                                               # Not now: nothing is transcribed again
    pl = lambda a: {"pl": 0.9, "en": 0.05}
    assert any(feed(offer, c, 5, t0=3000.0, detector=pl))                     # another language is its own question


def test_add_queues_the_lines_heard_since_the_mismatch_and_the_redo_writes_them_in_the_new_language():
    c = cfg()
    offer = LO.LanguageOffer(c)
    # 10 s of English first: those lines are not part of the mismatch
    en = lambda a: {"en": 0.9, "uk": 0.05}
    offer.observe(Seg(990.0, 5.0), Line(100), ("Hello", "en", None), c, en)
    offer.observe(Seg(995.0, 5.0), Line(101), ("Hello", "en", None), c, en)
    assert any(feed(offer, c, 5, detector=uk_detector([])))
    offer.answer("add", "uk")
    assert offer.offer is None
    n = offer.on_switch(["en", "uk"])                   # the call_lang "en+uk" the window sent (the PB-266 path)
    # with English only before, the detector samples every third segment: the first uk segment fell between two
    # samples, the next four were heard as uk and are the lines since the mismatch
    assert n == 4 and offer.pending() == 4
    decoded, written = [], []

    def decode(audio, lang):
        decoded.append(lang)
        return "Добрий день, почнемо"

    def write(line, text, lang):
        written.append((line.seq, text, lang))

    while offer.redo_next(decode, write):
        pass
    assert decoded == ["uk"] * 4
    assert [w[0] for w in written] == [2, 3, 4, 5] and all(w[2] == "uk" for w in written)
    assert offer.pending() == 0


def test_switch_from_the_menu_also_redoes_and_withdraws_the_offer():
    c = cfg()
    offer = LO.LanguageOffer(c)
    assert any(feed(offer, c, 5, detector=uk_detector([])))
    assert offer.on_switch(["uk"]) == 5                 # Switch (or the chip menu) to Ukrainian
    assert offer.offer is None


def test_an_empty_redo_keeps_the_old_row():
    c = cfg()
    offer = LO.LanguageOffer(c)
    feed(offer, c, 5, detector=uk_detector([]))
    offer.on_switch(["en", "uk"])
    written = []
    while offer.redo_next(lambda a, l: "", lambda *a: written.append(a)):
        pass
    assert written == []


def test_the_offer_withdraws_when_the_language_is_allowed_by_hand():
    c = cfg()
    offer = LO.LanguageOffer(c)
    assert any(feed(offer, c, 5, detector=uk_detector([])))
    c2 = cfg(["en", "uk"])
    offer.observe(Seg(2000.0), Line(9), ("Hello", "en", None), c2, None)
    assert offer.offer is None


def test_cyrillic_text_in_an_en_only_call_counts_as_ukrainian_without_a_detector():
    c = cfg()
    offer = LO.LanguageOffer(c)
    fired = [o for o in feed(offer, c, 5, text="Добрий день, почнемо нараду", detector=None) if o]
    assert len(fired) == 1 and fired[0]["lang"] == "uk"


def test_russian_is_never_offered():
    c = cfg()
    offer = LO.LanguageOffer(c)
    assert not any(feed(offer, c, 8, text="Это очень хорошо, давайте начнём", detector=None))
    ru = lambda a: {"ru": 0.9, "en": 0.05}
    assert not any(feed(offer, c, 8, t0=2000.0, detector=ru))
    # Ukrainian heard as ru with uk close behind counts as Ukrainian (PB-30: the detector mixes them up)
    close = lambda a: {"ru": 0.55, "uk": 0.4, "en": 0.05}
    fired = [o for o in feed(offer, c, 5, t0=3000.0, detector=close) if o]
    assert len(fired) == 1 and fired[0]["lang"] == "uk"


def test_a_multi_language_call_uses_the_foreign_language_the_decoder_already_found():
    c = cfg(["uk", "en"], me="uk")
    offer = LO.LanguageOffer(c)
    calls = []
    fired = [o for o in feed(offer, c, 5, tf="pl", detector=uk_detector(calls)) if o]
    assert len(fired) == 1 and fired[0]["lang"] == "pl" and fired[0]["add"] == "uk+en+pl"
    assert calls == []                                  # choose() already ran the detector: not run again


def test_a_line_the_decoder_marked_russian_still_goes_to_the_detector():
    c = cfg()
    offer = LO.LanguageOffer(c)
    fired = [o for o in feed(offer, c, 5, tf="ru", detector=uk_detector([])) if o]
    assert len(fired) == 1 and fired[0]["lang"] == "uk"


def test_english_speech_runs_the_detector_on_every_third_segment_only():
    c, calls = cfg(), []

    def en(a):
        calls.append(1)
        return {"en": 0.95, "uk": 0.01}
    offer = LO.LanguageOffer(c)
    feed(offer, c, 30, detector=en)
    assert len(calls) == 10


def test_no_detection_while_transcription_is_behind():
    c, calls = cfg(), []
    offer = LO.LanguageOffer(c)
    for i in range(6):
        offer.observe(Seg(1000.0 + 5 * i), Line(i), ("Hello", "en", None), c, uk_detector(calls), behind=True)
    assert calls == [] and offer.offer is None


def test_add_is_not_offered_past_five_languages():
    c = cfg(["en", "de", "fr", "es", "it"])
    offer = LO.LanguageOffer(c)
    fired = [o for o in feed(offer, c, 5, tf="pl") if o]
    assert fired and fired[0]["add"] is None and fired[0]["switch"] == "pl"


def test_the_audio_kept_for_a_redo_is_bounded():
    c = cfg()
    offer = LO.LanguageOffer(c, keep_audio_s=30.0)
    feed(offer, c, 40, detector=uk_detector([]))
    assert offer.on_switch(["en", "uk"]) <= 6


def test_publish_sets_and_clears_the_status_field():
    c = cfg()
    offer = LO.LanguageOffer(c)
    st = {}
    feed(offer, c, 5, detector=uk_detector([]))
    offer.publish(st)
    assert st["lang_offer"]["lang"] == "uk"
    offer.answer("not_now", "uk")
    offer.publish(st)
    assert "lang_offer" not in st


def test_parse_answer_takes_only_known_actions_and_codes():
    assert LO.parse_answer("add|uk") == ("add", "uk")
    assert LO.parse_answer("not_now|uk") == ("not_now", "uk")
    assert LO.parse_answer("drop|uk") is None
    assert LO.parse_answer("add|Ukrainian") is None
    assert LO.parse_answer(None) is None


# --------------------------------------------------------------------------- the transcriber hooks

@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb267", SRC / "transcriber.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb267"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_transcriber_loads_the_offer_module(T):
    assert T.LO is not None and T.LO.__name__ == "language_offer"


def test_a_redone_row_gets_the_new_language_tag_and_loses_the_translated_mark(T, tmp_path):
    c = {"me_label": "Me", "them_label": "Other", "echo_window": 3.0, "echo_similarity": 0.8,
         "mic_hold": 0.0, "mic_hold_window": 0.0}
    w = T.Writer(tmp_path / "call.md", c, "")
    line = T.Line("them", 1000.0, "en", "Dobryi den", translated_from="und", seq=1, credit=("en", 5.0))
    w.add(line)
    seen = []
    old = w.replace(line, "Добрий день", lambda o: seen.append(o), lang="uk", credit=("uk", 5.0))
    assert old and seen == [old] and line.lang == "uk" and line.translated_from is None
    w.close("")
    body = (tmp_path / "call.md").read_text(encoding="utf-8")
    assert "Other (uk): Добрий день" in body and "←" not in body


def test_a_held_line_redone_before_it_is_written_is_counted_in_the_new_language(T, tmp_path):
    c = {"me_label": "Me", "them_label": "Other", "echo_window": 3.0, "echo_similarity": 0.8,
         "mic_hold": 60.0, "mic_hold_window": 60.0}
    w = T.Writer(tmp_path / "call.md", c, "")
    line = T.Line("me", 1000.0, "en", "Dobryi den", seq=1, credit=("en", 5.0))
    line.row = ""
    old = w.replace(line, "Добрий день", None, lang="uk", credit=("uk", 5.0))
    assert old == "" and line.credit == ("uk", 5.0) and line.lang == "uk"


class Eng:
    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.history = []

    def on_line(self, ln):
        with self.lock:
            self.history.append(ln)


def test_the_tips_engine_takes_the_redo_after_a_translation_and_after_the_end_of_call_rewrite(T, tmp_path):
    import json
    from livetips_m0.live import LiveRun
    md, tm = tmp_path / "c.md", tmp_path / "c.md.timing.jsonl"
    tm.write_text("", encoding="utf-8")
    w = T.Writer(md, dict(T.DEFAULTS), "", them_speech=lambda: None)

    def event(d):
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    w.on_row = lambda line: event({"event": "row", "seq": line.seq, "t": T.hhmmss(line.t), "ch": line.channel,
                                   "text": line.text})
    t0 = 1_700_000_000.0
    a = T.Line("them", t0, "en", "Dobryi den", seq=1, translated_from="und", credit=(None, 0.0))
    b = T.Line("them", t0 + 5, "en", "Next line", seq=2)
    for ln in (a, b):
        w.add(ln)
        event({"t": T.hhmmss(ln.t), "ch": ln.channel, "seq": ln.seq})
    eng = Eng()
    run = LiveRun({"me_label": T.DEFAULTS["me_label"]}, eng, md, from_start=True)
    run.step()
    w.replace(a, "Good day", lambda o: event({"event": "translated", "seq": 1, "t": T.hhmmss(t0), "ch": "them",
                                              "translated_from": "und", "original": "Dobryi den", "text": "Good day"}))
    w.replace(a, "Добрий день", lambda o: event({"event": "translated", "redo": True, "lang": "uk", "seq": 1,
                                                 "t": T.hhmmss(t0), "ch": "them", "translated_from": None,
                                                 "original": "Good day", "text": "Добрий день"}), lang="uk")
    run.step()
    assert [h.text for h in eng.history] == ["Добрий день", "Next line"]
    w.close("")
    assert "(uk): Добрий день" in md.read_text(encoding="utf-8")
    run.step()
    assert [h.text for h in eng.history] == ["Добрий день", "Next line"]      # the rewrite adds no line


def test_the_hooks_are_in_the_segment_switch_and_worker_paths(T):
    src = (SRC / "transcriber.py").read_text(encoding="utf-8")
    main = src[src.index("\ndef main() -> int:"):] if "\ndef main() -> int:" in src else src
    sw = main.index('log(f"languages switched in the tips window')
    assert "lang_offer.on_switch(" in main[sw - 1500:sw + 600]        # the live switch (call_lang) redoes the lines
    assert 'key == "lang_offer"' in main                               # Not now / Add / Switch answers
    assert "lang_offer.observe(" in main and "lang_offer.redo_next(" in main
    assert 'getattr(j["line"], "redone", False)' in main               # a late translation never overwrites a redo


def test_the_new_module_ships_with_the_recorder():
    assert "language_offer.py" in (REPO / "app" / "buildtools" / "bundle.sh").read_text(encoding="utf-8")


def test_the_offer_detects_through_the_production_whisper_class(T):
    """Whisper.choose() of a one-language call never runs the detector; the offer runs it itself."""
    w = object.__new__(T.Whisper)
    w.langs, w.bias, w.foreign_min = ["en"], 1.0, 0.5
    w.detector = lambda a: {"uk": 0.9, "en": 0.05}
    assert w.choose(np.zeros(SR, dtype=np.float32)) == ("en", "en", None)
    c = cfg()
    offer = LO.LanguageOffer(c)
    fired = [o for o in feed(offer, c, 5, detector=w.detector) if o]
    assert len(fired) == 1 and fired[0]["add"] == "en+uk"
