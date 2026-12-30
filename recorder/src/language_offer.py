"""PB-267: the speech is in a language the call does not allow: offer to add it or switch to it.

A one-language call never runs the language detector (Whisper.choose() forces the language), so a Ukrainian speaker on
an English-only call came out as English words or a translation, with nothing said. This module checks the recent
speech against all languages:
- a one-language channel: the detector of the speech model on the segment (its probabilities of every language);
- a channel with several languages: the foreign language choose() already found (the line's translated_from);
- any channel: the script of the decoded text (Cyrillic letters on an English call, Latin on a Ukrainian one).
When one language outside the call's set holds about 20 s of the last minute of speech and more than the allowed ones,
the tips window shows "Sounds like Ukrainian. Add / Switch / Not now" (status.json > lang_offer). Each language is asked
at most once per call. Add and Switch go out from the window as the usual call_lang setting (the live switch, which
PB-266 remembers for the project's next call); the lines heard in that language since the mismatch are then decoded
again in it by the ASR worker (redo_next), never while live speech waits.
Russian is never offered (PB-30: Russian is never written); Ukrainian the detector calls ru counts as Ukrainian when
uk is close behind. Logs and the status carry language codes and seconds only, never the words.
Pure standard library plus the caller's objects: the tests run without MLX."""
from __future__ import annotations

import collections
import re
import threading

THRESHOLD_S = 20.0      # seconds of the other language's speech before the offer
WINDOW_S = 60.0         # the recent speech it must dominate (call time, seconds)
MIN_SEG_S = 1.0         # shorter segments are not run through the detector (too unsure, and it costs a pass)
KEEP_AUDIO_S = 180.0    # at most this much audio per language is kept for the redo
# rules/asr.yaml > language_offer (mirrored here, spikes/m0/tests/test_language_offer_light_pb466.py keeps the two in step)
RULES: dict = {"sample_every": 3, "light_settle_s": 180.0, "light_every": 16}
SAMPLE_EVERY = RULES["sample_every"]   # with nothing foreign heard lately, the detector runs on every third segment only
MAX_LANGS = 5          # the recorder's call_lang takes up to five codes (tips.js MAX_CALL_LANGS)
CYRILLIC = ("uk", "ru", "be", "bg")
RUSSIAN_ONLY = re.compile(r"[ыэъёЫЭЪЁ]")
ACTIONS = ("add", "switch", "not_now")
_CODE = re.compile(r"[a-z]{2,3}")


def cyrillic_share(text: str) -> float | None:
    """The share of Cyrillic letters in `text`, None with fewer than 3 letters."""
    letters = re.findall(r"[^\W\d_]", text or "")
    if len(letters) < 3:
        return None
    return sum(1 for c in letters if "Ѐ" <= c <= "ӿ") / len(letters)


def parse_answer(value) -> tuple[str, str] | None:
    """The window's answer "add|uk", "switch|uk" or "not_now|uk" -> (action, language); anything else None."""
    if not isinstance(value, str):
        return None
    action, _, lang = value.partition("|")
    if action not in ACTIONS or not _CODE.fullmatch(lang):
        return None
    return action, lang


def light_offer_within_s(phrase_s: float, rules: dict | None = None) -> float:
    """PB-466: in Light after the settling, the longest wait (seconds of speech) from a change of language with no other
    sign until the offer: up to light_every checkable phrases until the next check, then THRESHOLD_S of the language."""
    r = rules or RULES
    return int(r["light_every"]) * float(phrase_s) + THRESHOLD_S


def channel_langs(cfg: dict, channel: str) -> list[str]:
    """The languages a channel is decoded in (as asr_segment): the PM's own set on the mic, else the call's."""
    if channel == "me" and cfg.get("me_lang") not in (None, "", "auto"):
        own = [l for l in cfg.get("me_langs") or [] if l]
        return own if len(own) > 1 else [cfg["me_lang"]]
    return [l for l in cfg.get("langs") or [] if l]


class LanguageOffer:
    def __init__(self, cfg: dict, threshold_s: float = THRESHOLD_S, window_s: float = WINDOW_S,
                 min_seg_s: float = MIN_SEG_S, keep_audio_s: float = KEEP_AUDIO_S):
        self.threshold_s, self.window_s, self.min_seg_s, self.keep_audio_s = threshold_s, window_s, min_seg_s, keep_audio_s
        self.foreign_min = float(cfg.get("lang_foreign_min") or 0.5)
        self.recent: collections.deque = collections.deque()      # (t, language or "" for an allowed one, seconds)
        self.kept: dict[str, list] = {}                           # language -> [(t, line, audio, seconds)]
        self.jobs: collections.deque = collections.deque()        # (line, audio, language) to decode again
        self.asked: set[str] = set()
        self.offer: dict | None = None
        self.n = 0
        self.tick = 0
        self.t0: float | None = None       # PB-466: the first segment since the start or the last language switch
        self.light_tick = 0                # PB-466: checkable segments since the last rare check
        self.lock = threading.Lock()       # observe/redo run on the ASR worker, answer/on_switch on the main loop

    # ------------------------------------------------------------------ what was heard
    def heard(self, seg, res, cfg: dict, detector=None, behind: bool = False) -> str | None:
        """The language outside the call's set this segment was spoken in, or None."""
        text, lang, translated_from = (tuple(res) + (None, None, None))[:3]
        allowed = [l for l in cfg.get("langs") or [] if l]
        cand = None
        if translated_from and translated_from not in ("und", "ru"):
            cand = translated_from                       # choose() or the decode found it (several languages)
        elif (len(channel_langs(cfg, seg.channel)) == 1 and detector is not None and not behind
              and seg.speech_s >= self.min_seg_s):
            try:
                probs = detector(seg.audio) or {}
            except Exception:  # noqa: BLE001
                probs = {}
            if probs:
                top = max(probs, key=probs.get)
                best = max((probs.get(l, 0.0) for l in allowed), default=0.0)
                if top not in allowed and probs[top] >= self.foreign_min and probs[top] > best:
                    cand = top
                    if top == "ru":                      # PB-30: Ukrainian is often heard as ru
                        cand = "uk" if probs.get("uk", 0.0) >= 0.5 * probs["ru"] else None
        if cand is None:
            share = cyrillic_share(text)
            if share is not None and lang not in CYRILLIC and share >= 0.7:
                cand = None if RUSSIAN_ONLY.search(text or "") else "uk"
            elif share is not None and lang in CYRILLIC and share <= 0.1:
                cand = "en"
        if cand == "ru" or cand in allowed or not (isinstance(cand, str) and _CODE.fullmatch(cand)):
            return None
        return cand

    # ------------------------------------------------------------------ the segment path
    def _light_rare(self, seg, cfg: dict) -> bool:
        """PB-466: Light mode, one allowed language, light_settle_s since the start (or the last switch): rare checks."""
        allowed = [l for l in cfg.get("langs") or [] if l]
        return (cfg.get("load_mode") == "light" and len(allowed) == 1 and len(channel_langs(cfg, seg.channel)) == 1
                and self.t0 is not None and float(seg.t_start) - self.t0 >= float(RULES["light_settle_s"]))

    def _sample(self, seg=None, res=None, cfg: dict | None = None, behind: bool = False) -> bool:
        """The detector is a second encoder pass: every SAMPLE_EVERY-th segment while nothing foreign was heard in the
        recent speech, every segment once something was. PB-466, Light with one language after the settling: only every
        light_every-th segment that can be checked, and at once on a sign of another language (an unsure decode, a
        line the decode marked as translated); a line in another script puts a foreign entry in the recent speech."""
        with self.lock:
            if seg is not None and self.t0 is None:
                self.t0 = float(seg.t_start)
            if any(l for _, l, _ in self.recent):
                self.light_tick = 0
                return True
            if seg is not None and cfg is not None and self._light_rare(seg, cfg):
                if behind or float(seg.speech_s) < self.min_seg_s:
                    return False                         # never checked anyway: takes no turn
                tf = (tuple(res or ()) + (None, None, None))[2]      # translated_from
                self.light_tick += 1
                sign = bool(getattr(res, "low_conf", False) or tf)
                # a sign checks at once, but never more often than the usual every third (a noisy mic is unsure a lot)
                if (sign and self.light_tick >= SAMPLE_EVERY) or self.light_tick >= int(RULES["light_every"]):
                    self.light_tick = 0
                    return True
                return False
            self.tick += 1
            return self.tick % SAMPLE_EVERY == 1

    def observe(self, seg, line, res, cfg: dict, detector=None, behind: bool = False) -> dict | None:
        """One written segment. -> the offer when it fires now (once per language per call), else None."""
        det = detector if detector is not None and self._sample(seg, res, cfg, behind) else None
        cand = self.heard(seg, res, cfg, det, behind)
        allowed = [l for l in cfg.get("langs") or [] if l]
        secs = max(0.0, float(seg.speech_s))
        t = float(seg.t_start)
        if cand is None and det is None and detector is not None and len(channel_langs(cfg, seg.channel)) == 1:
            return None                                  # not sampled: unknown, counts for neither side
        with self.lock:
            if self.offer is not None and self.offer["lang"] in allowed:
                self.offer = None                        # the PM allowed it by hand meanwhile
            self.recent.append((t, cand or "", secs))
            while self.recent and t - self.recent[0][0] > self.window_s:
                self.recent.popleft()
            shown = self.offer["lang"] if self.offer else None
            for lang in [l for l in self.kept if l != shown]:      # the shown offer keeps its lines until answered
                self.kept[lang] = [k for k in self.kept[lang] if t - k[0] <= self.window_s]
            if cand is None or (cand in self.asked and cand != shown):
                return None
            keep = self.kept.setdefault(cand, [])
            keep.append((t, line, seg.audio, secs))
            while len(keep) > 1 and sum(k[3] for k in keep) > self.keep_audio_s:
                keep.pop(0)
            if self.offer is not None:
                return None
            mine = sum(s for _, l, s in self.recent if l == cand)
            other = sum(s for _, l, s in self.recent if l != cand)
            if mine < self.threshold_s or mine <= other:
                return None
            start = min(rt for rt, l, _ in self.recent if l == cand)
            self.kept[cand] = [k for k in keep if k[0] >= start]
            self.asked.add(cand)
            self.n += 1
            add = allowed + [cand] if len(allowed) < MAX_LANGS else None
            self.offer = {"id": self.n, "lang": cand, "add": "+".join(add) if add else None, "switch": cand,
                          "heard_s": round(mine, 1)}
            return dict(self.offer)

    def publish(self, status: dict) -> None:
        """status.json > lang_offer: the open offer, or no field."""
        with self.lock:
            o = dict(self.offer) if self.offer else None
        if o:
            status["lang_offer"] = o
        else:
            status.pop("lang_offer", None)

    # ------------------------------------------------------------------ the window's answer and the live switch
    def answer(self, action: str, lang: str) -> None:
        """Add / Switch / Not now from the window. The switch itself comes as call_lang (on_switch)."""
        with self.lock:
            self.asked.add(lang)
            if self.offer and self.offer["lang"] == lang:
                self.offer = None
            if action == "not_now":
                self.kept.pop(lang, None)

    def on_switch(self, langs: list[str]) -> int:
        """The call's languages changed (the tips-window switch): the kept lines of a language now allowed are queued
        to be decoded again in it. -> how many were queued."""
        n = 0
        with self.lock:
            self.t0, self.light_tick = None, 0       # PB-466: Light settles again in the new languages
            if self.offer and self.offer["lang"] in langs:
                self.asked.add(self.offer["lang"])
                self.offer = None
            for lang in [l for l in self.kept if l in langs]:
                for _, line, audio, _ in self.kept.pop(lang):
                    self.jobs.append((line, audio, lang))
                    n += 1
        return n

    def pending(self) -> int:
        with self.lock:
            return len(self.jobs)

    def redo_next(self, decode, write) -> bool:
        """Decode one queued line again (ASR worker only, when no live speech waits). `decode(audio, lang)` -> text;
        `write(line, text, lang)` replaces the row. An empty decode keeps the old row. -> False when nothing was queued."""
        with self.lock:
            if not self.jobs:
                return False
            line, audio, lang = self.jobs.popleft()
        text = decode(audio, lang)
        if text and text.strip():
            write(line, text, lang)
        return True
