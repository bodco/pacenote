"""PB-466: in Light mode a call with one language runs the language-offer detector rarely once it has settled.

Evidence (a tester's Mac, 17 minutes, one language): 43 detector passes took 86 s of about 512 s of model time (17
percent). The offer (PB-267) samples every third segment, which alone costs about 17.7 percent at these costs (a check
is a full encoder pass on 30 s of padded audio). Any foreign hit in the last minute (a short noisy segment the detector
guessed as another language, or a line in another script) makes it check every segment for the next 60 s: those are
the minutes with up to 7 of 8 phrases checked. Light now checks one segment in `light_every` after
the first `light_settle_s` seconds, and every segment again at once on a sign of another language. Full: unchanged.

The cost model is the evidence's own: about 2.0 s per detector pass and 3.1 s of decode per phrase."""
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src"
sys.path.insert(0, str(SRC))

import language_offer as LO  # noqa: E402

SR = 16000
DETECT_S, DECODE_S = 2.0, 3.1


class Seg:
    def __init__(self, t, secs=5.0, channel="them"):
        self.channel, self.t_start, self.t_end = channel, t, t + secs
        self.audio = np.zeros(int(secs * SR), dtype=np.float32)
        self.speech_s = secs


class Line:
    def __init__(self, seq):
        self.seq = seq


class Res(tuple):
    """A decode result that can say the decode was unsure (transcriber.Decoded.low_conf)."""
    low_conf = False

    def __new__(cls, items, low_conf=False):
        self = super().__new__(cls, items)
        self.low_conf = low_conf
        return self


def cfg(mode="light", langs=("en",)):
    langs = list(langs)
    c = {"langs": langs, "me_lang": langs[0], "me_langs": langs if len(langs) > 1 else [langs[0]],
         "lang_foreign_min": 0.5}
    if mode:
        c["load_mode"] = mode
    return c


class Det:
    """A detector that hears `lang_at(i)` for the i-th segment and records which segments it ran on."""

    def __init__(self, lang_at=lambda i: "en"):
        self.lang_at, self.ran, self.i = lang_at, [], 0

    def __call__(self, audio):
        self.ran.append(self.i)
        lang = self.lang_at(self.i)
        return {lang: 0.9, **({"en": 0.05} if lang != "en" else {"uk": 0.01})}


def run(offer, c, n, det, t0=1000.0, secs=5.0, res_at=None, start=0):
    """n segments of `secs`; -> [(index, offer or None)]."""
    out = []
    for k in range(start, start + n):
        det.i = k
        res = res_at(k) if res_at else ("Good afternoon, let us start", c["langs"][0], None)
        out.append((k, offer.observe(Seg(t0 + k * secs, secs), Line(k + 1), res, c, det)))
    return out


def share(checks: int, phrases: int) -> float:
    return checks * DETECT_S / (checks * DETECT_S + phrases * DECODE_S)


def old_sample_indices(n, foreign=()):
    """The PB-267 rule as it was: every third segment, every segment while something foreign is in the last 60 s."""
    ran, tick, recent = [], 0, []
    for k in range(n):
        t = 1000.0 + 5.0 * k
        hot = any(l for _, l in recent)                  # the window is trimmed only when a segment is added
        if not hot:
            tick += 1
        if hot or tick % 3 == 1:
            ran.append(k)
            recent.append((t, "uk" if k in foreign else ""))
            recent = [(rt, l) for rt, l in recent if t - rt <= 60.0]
    return ran


# --------------------------------------------------------------------------- the rule and its mirror

def test_the_rule_mirrors_the_yaml():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["language_offer"] == LO.RULES
    assert LO.SAMPLE_EVERY == LO.RULES["sample_every"] == 3


def test_the_light_interval_keeps_the_checks_under_5_percent_by_the_evidence_costs():
    assert share(1, LO.RULES["light_every"]) <= 0.05


# --------------------------------------------------------------------------- Light, one language

def test_light_one_language_call_checks_at_most_5_percent_of_model_time_after_3_minutes():
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 240, det)                               # 20 minutes of English, 5 s phrases
    settle = int(getattr(LO, "RULES", {}).get("light_settle_s", 180.0) / 5.0)
    later = [k for k in det.ran if k >= settle]
    assert share(len(later), 240 - settle) <= 0.05, (len(later), 240 - settle)
    assert offer.offer is None


def test_light_keeps_the_usual_sampling_during_the_first_3_minutes():
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    settle = int(LO.RULES["light_settle_s"] / 5.0)
    run(offer, c, settle, det)
    assert det.ran == old_sample_indices(settle)


def test_light_offers_a_change_of_language_within_the_rule_time_with_no_other_sign():
    """Ukrainian from minute 5, decoded as confident English (no script or unsure sign): only the detector knows."""
    c = cfg("light")
    switch = 60
    det = Det(lambda i: "uk" if i >= switch else "en")
    offer = LO.LanguageOffer(c)
    fired = [(k, o) for k, o in run(offer, c, 120, det) if o]
    assert len(fired) == 1 and fired[0][1]["lang"] == "uk"
    waited_s = (fired[0][0] + 1 - switch) * 5.0
    assert waited_s <= LO.light_offer_within_s(5.0), waited_s


def test_light_checks_at_once_on_an_unsure_decode_and_stays_on_while_another_language_is_heard():
    c = cfg("light")
    sign = 70
    det = Det(lambda i: "uk" if i >= sign else "en")
    offer = LO.LanguageOffer(c)
    run(offer, c, sign, det)
    before = len(det.ran)
    res_at = lambda k: Res(("Good afternoon", "en", None), low_conf=True)
    fired = [(k, o) for k, o in run(offer, c, 6, det, res_at=res_at, start=sign) if o]
    assert det.ran[before:] == list(range(sign, sign + 6))           # the unsure segment, then every one
    assert fired and fired[0][0] == sign + 3                         # 20 s of Ukrainian: offered


def test_light_unsure_decodes_never_check_more_than_the_usual_every_third():
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 240, det, res_at=lambda k: Res(("Good afternoon", "en", None), low_conf=True))
    assert len(det.ran) <= len(old_sample_indices(240))


def test_light_one_unsure_decode_in_ten_stays_well_under_the_old_share():
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 240, det, res_at=lambda k: Res(("Good afternoon", "en", None), low_conf=k % 10 == 0))
    settle = int(getattr(LO, "RULES", {}).get("light_settle_s", 180.0) / 5.0)
    later = [k for k in det.ran if k >= settle]
    assert share(len(later), 240 - settle) <= 0.07, len(later)          # every third: about 17.7 percent


def test_light_a_line_in_another_script_turns_every_check_back_on():
    c = cfg("light")
    det = Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 60, det)
    cyr = lambda k: ("Добрий день, почнемо нараду", "en", None) if k == 60 else ("Good afternoon", "en", None)
    before = len(det.ran)
    run(offer, c, 5, det, res_at=cyr, start=60)
    assert det.ran[before:] == [61, 62, 63, 64]


def test_light_goes_back_to_rare_checks_once_a_false_hit_left_the_last_minute():
    c = cfg("light")
    det = Det(lambda i: "de" if i == 80 else "en")
    offer = LO.LanguageOffer(c)
    run(offer, c, 140, det, res_at=lambda k: Res(("Hi", "en", None), low_conf=k == 80))  # 80: unsure, heard as de
    after_window = [k for k in det.ran if k > 80 + 13]
    assert 80 in det.ran and 81 in det.ran                                       # every segment while de is recent
    assert len(after_window) <= 46 // LO.RULES["light_every"] + 1, det.ran
    assert offer.offer is None


def test_light_counts_only_segments_that_can_be_checked():
    """Short segments and segments while transcription is behind never take a turn of the rare check."""
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 40, det)
    before = len(det.ran)
    t = 1000.0 + 40 * 5.0
    for k in range(40, 40 + 3 * LO.RULES["light_every"]):
        det.i = k
        short = k % 2 == 0
        seg = Seg(t, 0.5 if short else 5.0)
        offer.observe(seg, Line(k), ("Okay", "en", None), c, det)
        t += seg.speech_s
    assert len(det.ran) - before >= 1


def test_light_a_language_switch_starts_the_settling_again():
    c, det = cfg("light"), Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 60, det)
    offer.on_switch(["en"])
    before = len(det.ran)
    run(offer, c, 12, det, start=60)
    assert len(det.ran) - before == 4                    # every third again, as in the first 3 minutes


def test_light_with_several_languages_is_unchanged():
    c = cfg("light", ("uk", "en"))
    det = Det()
    offer = LO.LanguageOffer(c)
    run(offer, c, 60, det, res_at=lambda k: ("Hello", "en", None))
    assert det.ran == []                                 # choose() already detects there (PB-345); never made rarer


# --------------------------------------------------------------------------- Full: no change

@pytest.mark.parametrize("mode", ["full", None])
def test_full_mode_checks_exactly_as_before(mode):
    c = cfg(mode)
    det = Det(lambda i: "uk" if i in (50, 51) else "en")
    offer = LO.LanguageOffer(c)
    run(offer, c, 240, det)
    assert det.ran == old_sample_indices(240, foreign={50, 51})
