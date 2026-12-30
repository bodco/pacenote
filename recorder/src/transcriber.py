#!/usr/bin/env python3
"""live-transcriber: mic + system audio -> local Whisper (MLX) -> append-only Markdown.

Run:
  transcriber.py --from-control                      (what the LaunchAgent / run.command does)
  transcriber.py --project-dir "$HOME/work/Acme Portal" --title "Sync" --me-lang uk --langs uk,en

The md file is written to <project-dir>/live/<YYYY-MM-DD-HHMM>-<title>.md, one line per utterance:
  [12:30:11] Я (uk): ...
  [12:30:15] Співрозмовник (ru): ...

Control (all under the tool root):
  control/start.json   request to start (written by the Cowork skill or by hand)
  control/stop         request to stop (any content)
  control/go           standby only: start recording now (start.json "standby": true opens the window first;
                       "meeting_event": true = a calendar event or meeting link, the PM's own speech starts it too)
  state/status.json    live status for the skill; `seq` grows by 1 on every write, `req_id` is
                       copied from start.json so `lt start` knows the status belongs to its request
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import difflib
import functools
import itertools
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# Optional semantic layer (Ollama embeddings). Without it everything works on keywords as before.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import asr_choice as ASR
import call_layout
import heard_variants as HV
import rehearsal_memory
import translate as TR
try:
    import language_offer as LO     # PB-267; an app folder not set up again since the update has no copy yet: no offer
except ImportError:
    LO = None
try:
    import meeting_end as MEND      # D10 (Windows): hanging up ends the call; an older app folder has no copy: no watch
except ImportError:
    MEND = None
try:
    import semantic as SEM
    SEM_ERR = None
except Exception as _e:  # noqa: BLE001
    SEM = None
    SEM_ERR = f"src/semantic.py not loaded ({_e!r})"

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / ("audiocap.exe" if sys.platform == "win32" else "audiocap")   # W4: the shell's Rust capture
CONTROL = ROOT / "control"
STATE = ROOT / "state"
LOGS = ROOT / "logs"
SR = 16000
FRAME = 480  # 30 ms at 16 kHz

DEFAULTS = {
    "model": ASR.default_repo(),   # PB-263: the call's model is resolved in load_request (rules/asr.yaml)
    "me_label": "Я",
    "them_label": "Співрозмовник",
    "me_lang": "uk",            # language of the PM's own mic; "auto" = pick from langs
    "me_langs": [],             # optional: languages the PM may switch between (e.g. uk+en); mic picks among them
    "langs": ["uk", "en"],      # allowed languages in this meeting, the first one is the main one until the warm-up ends
    "lang_bias": 2.0,           # another allowed language wins only if it is this many times likelier than the main one
    "lang_warmup_s": 60.0,      # PB-30 (D56): s of the call before the main language is the one most spoken so far
    "lang_foreign_min": 0.5,    # PB-30: a language outside the set is recognised from this detector probability
    "silence_max_s": 2.5,       # PB-30 (rules/asr_filters.yaml > silence_stop_phrases): only lines this short ...
    "silence_rms": 0.0035,      # ... whose speech frames are this quiet (well under the VAD floor) are dropped
    # PB-246: the segmenter already drops anything under min_rms (0.003), so the band above is almost empty. A closing
    # phrase (a family, see SILENCE_STOP_FAMILIES) on a line quieter than silence_family_rms is also dropped when
    # Whisper says no speech (>= silence_nsp), or decoded it unsure while the speech is under silence_share of the line.
    "silence_family_rms": 0.012,
    "silence_nsp": 0.6,         # = the no_speech_threshold the decode already uses
    "silence_share": 0.4,
    "silence_repeat_s": 60.0,   # PB-275: a subtitle credit (SUBTITLE_CREDITS) repeated this soon on a channel is dropped
    "translate": True,          # PB-30: a line Whisper wrote in another language is translated in the background
    "translate_timeout_s": 15.0,  # ... each request (local model, then the PM's AI route) has this deadline
    "translate_queue": 16,      # ... lines waiting for a translation; when behind the oldest stays marked
    "translate_drain_s": 20.0,  # ... at the end of the call the recorder waits this long for the queued ones
    "translate_model": "",      # ... local model (default: LT_LOCAL_MODEL, else gemma4:26b)
    "translate_cmd": [],        # ... the tips engine's text command, e.g. [python, "-m", "livetips_m0.translate_text"]
    "translate_dir": "",        # ... its PYTHONPATH (the folder that contains livetips_m0/)
    "vad_mode": 2,              # webrtcvad aggressiveness 0..3
    "end_silence": 0.7,         # s of silence that closes a segment
    "max_segment": 9.0,         # s, hard cut for long monologues (12 until 2026-10-23: the trigger line of
                                # most tips was a 12 s cut, so the tip waited for the cut before anything ran)
    "soft_segment": 6.0,        # s, after this a short pause (soft_silence) already closes the segment (PB-353: mirror
                                # of rules/asr.yaml > segment soft_segment, a test keeps the two in step)
    "soft_silence": 0.35,       # s
    "min_segment": 0.6,         # s, shorter segments are dropped
    "pre_roll": 0.3,            # s of audio kept before speech start
    "sticky_short": 2.0,        # s, segments shorter than this keep the channel's last language
    "echo_window": 4.0,         # s, a mic line is compared with the system lines that start within this window
    "echo_new_words": 0.25,     # ... and is an echo only when at most this share of its words is new (echo_check)
    "echo_lag": 0.9,            # ... and the same words were said at the same moment, give or take this many seconds
    "mic_hold": 3.0,            # s, mic lines wait this long for a matching system line
    "mic_hold_window": 4.0,     # s, mic lines are held only when the system channel had speech this recently
    "mic_stall_s": 12.0,        # s without any mic chunk = stalled
    "mic_zero_s": 10.0,         # s of exact digital zero on the mic (not muted) = stalled
    "prompter": True,           # open the always-on-top tips window (bin/prompter) on start
    "mic_device": "default",    # "default" = system default input (AirPods, Jabra, ...), "builtin" = the Mac's own microphone
    "gap_resync": 1.5,          # s, audio missing from a source longer than this moves its clock forward
    "min_voiced": 0.3,          # share of speech frames a segment needs; below it is noise (fan, keyboard, room)
    "min_rms": 0.003,           # mean loudness a segment needs; quieter segments are dropped as noise
    "max_no_speech": 0.85,      # Whisper's own no-speech probability above this = drop the segment
    # Speaker identification on the system channel (v37). Optional: needs sherpa-onnx and the model.
    "speakers_enabled": True,
    "speaker_model": "models/wespeaker_en_voxceleb_resnet34_LM.onnx",   # relative to the tool root
    "voices_dir": "voices",     # voice library <tool root>/voices/voices.json (never in a repo)
    "speaker_join": 0.45,       # cosine to a cluster centroid needed to join it (tuned on real speech, see README)
    "speaker_new_min_s": 1.5,   # only segments this long may open a new cluster (shorter ones are too noisy)
    "speaker_automerge": 0.6,   # two clusters whose centroids are this close are the same person (a floor, see below)
    "speaker_same_rho": 0.5,    # 0.8.5: cosine of two lines of one person (measured on the voice library: 0.44-0.79)
    "speaker_join_k": 0.85,     # 0.8.5: a line joins a speaker from this share of the cosine expected for the same person
    "speaker_merge_k": 0.9,     # 0.8.5: two speakers merge from this share of the cosine expected for the same person
    "speaker_lib_min": 0.55,    # 0.8.5: a line is another library person's only from this cosine to their voice
    "speaker_lib_margin": 0.08, # 0.8.5: ... and only when it is this much closer to them than to the cluster's own name
    "speaker_lib_learn": 0.5,   # 0.8.5: the library learns only lines this close (mean cosine) to the speaker's other lines
    "speaker_suggest": 0.5,     # library people with cosine >= this are offered as suggestions
    "speaker_auto": 0.72,       # 2026-10-26: a voice this close to a name used on this meeting series is named by itself
                                # 0.24.1 (owner): ... or to a participant of this call (Start call, the calendar event)
    "speaker_auto_s": 4.0,      # 0.24.1: s of speech before that check runs (the ask still waits for speaker_prompt_s)
    "speaker_same_top": 0.72,   # PB-254: two speakers whose top library match is one person from this cosine are merged
    "speaker_same_floor": 0.35, # PB-254: ... only when their own voices are at least this close (one line pair: ~0.5)
    "speaker_hint": 0.9,        # PB-254: confidence of the invite hint (exactly one external participant, an unknown voice)
    "speaker_hint_min": 0.85,   # PB-254: a hint this confident names the voice without asking (set above 0.9 to turn it off)
    "speaker_prompt_s": 15.0,   # 2026-10-26 (was 8: short exclamations were asked about); s of speech of an unnamed cluster before the window asks "Who is speaking?"
    "speaker_min_s": 1.0,       # s of speech a segment needs to get an embedding
    "speaker_inherit_s": 1.5,   # a segment without a usable embedding keeps the previous speaker within this gap
    "speaker_wait_s": 0,        # v37.1: never wait for the voice embedding; a late tag arrives via speakers.json
    "speaker_queue": 8,         # embedding jobs waiting; when behind, the oldest is dropped
    # Semantic layer (local Ollama embeddings). Optional: off with a reason when Ollama or the model is missing.
    "semantic_enabled": True,
    "ollama_url": "http://127.0.0.1:11434",
    "semantic_model": "bge-m3",
    "semantic_timeout_s": 2.0,  # s per live embedding call; a line that misses it is skipped
    "semantic_fact_min": 0.55,  # cosine of a `them` line to a fact needed for an automatic 📌 (bge-m3 scale)
    "semantic_card_min": 0.60,  # cosine of a line to a card (its gist or a trigger) needed to fire it
    "semantic_margin": 0.08,    # the cosine must also beat the entry's small-talk noise floor by this much
    "semantic_card_margin": 0.10,
    "semantic_sos_min": 0.45,   # SOS: semantic picks need at least this cosine to the live topic
    "semantic_index_min": 0.40, # SOS: project index snippets need at least this cosine
    "semantic_min_words": 3,    # shorter lines ("так", "ok") are not embedded
    "semantic_queue": 6,        # lines waiting for an embedding; when behind, the oldest is dropped (at least 2 batches)
    "semantic_topic_s": 60,     # s of lines in the rolling "live topic" vector
    # PB-272: lines are embedded in one request every semantic_batch_s (a full batch or a question of theirs goes at
    # once), and not at all while the call has no fact and no card to match (HELP NOW embeds the recent ones then).
    "semantic_batch_s": 6.0,
    "semantic_batch_max": 12,
    "semantic_batch_timeout_max_s": 12.0,   # a batch gets semantic_timeout_s per 2 texts, at most this
    "embed_release_s": 40,      # PB-272: after the call the built-in server quits after this many s without use
    # PB-474: the built-in engine rests in a quiet stretch of the call; a batch it does not answer while it starts again
    # waits in the queue up to this many s (then the matching goes off for 30 s, as before)
    "semantic_wake_wait_s": 60,
    # 0.9.2 (audit 04.11, rules/semantic.yaml > fact_window): the other side's argument runs 30-90 s over ~9 s ASR lines,
    # so a fact is also matched against the last semantic_topic_s of their lines joined; two windows in a row above
    # these values hold the topic (like 2 lines do).
    "semantic_window_min": 0.60,
    "semantic_window_margin": 0.12,
    "semantic_window_strong": 0.18,   # one window this far above the noise floor holds the topic at once
    # 0.9.6 (05.11 internal daily: a Spring line at 0.63, 0.19 over the floor, was dropped because the window was 0.592):
    # one of their lines at fact_min and this far above the noise floor holds the topic at once, like a strong window.
    "semantic_line_strong": 0.18,
    # PB-339: no effect any more. The recorder never indexes during a call; the app runs `lt index` after it. The key
    # stays so older config.json files keep loading.
    "index_enabled": True,
    "index_extra": [],          # extra folders the index reads (e.g. a workspace _notion mirror)
}

# PB-339 (owner, 23.12): the project index is never written during a call. It competed with Whisper for the CPU
# (a call at 1.5x instead of 4x). The call only reads the index it finds; the app updates it after End call.
INDEX_IN_CALL_REASON = "not during a call: lt index updates it after the call (the app runs it)"

# Phrases Whisper invents on silence or noise. Compared after normalisation.
HALLUCINATIONS = {
    "you", "субтитри", "субтитрування", "продовження далі",   # PB-30: "thank you", "bye", "дякую" ... are in SILENCE_STOP_PHRASES
    "спасибо за просмотр", "спасибо", "субтитры", "редактор субтитров",
    "gracias", "gracias por ver", "subtítulos", "amara.org",
}

# Whisper was trained on subtitled internet videos. On silence, music or chopped audio it "recalls"
# their credit lines ("Субтитры создавал DimaTorzok", "Редактор субтитров ...", "Продолжение
# следует..."). These are not in the audio and not a virus: they come from the model itself.
# A sentence matching any pattern is removed; a line left empty is dropped.
HALLUCINATION_PATTERNS = [re.compile(p, re.I) for p in (
    r"субтитр", r"subtit", r"dimatorzok", r"корректор", r"amara\.org",
    r"продолжение следует", r"продовження (далі|слідує)",
    r"спасибо за просмотр",
    r"подписывайтесь", r"підписуйтесь", r"ставьте лайк", r"ставте лайк",
    r"^\W*(динамичная |спокойная |веселая |тревожная )?музыка\W*$", r"^\W*музика\W*$", r"^\W*music\W*$",
    # Seen on real calls as a whole line on noise or silence (not inside a longer sentence):
    r"^\W*наступного( року)?\W*$", r"^\W*відповідь( на екран)?\W*$", r"^\W*au revoir\W*$",
    # Sound descriptions the large model writes for non-speech (163 of 401 lines on one real call):
    r"^\W*(звучить|грає|лунає|звучала|звучать)\s+\w*\s*(музика|музику|пісня|мелодія)\W*$",
    r"^\W*(звук|шум|звуки)\s+[\w\s]{0,30}\W*$", r"^\W*(закінчення|кінець( брифінгу| відео| запису)?|продовження)\W*$",
    r"^\W*\[?(music|applause|laughter|silence|noise)\]?\W*$",
    # Video-credit style lines on noise: "Олександр Григорьов, директор ...", "Редактор: ..."
    r"^(?=(?:\S+\s+){0,6}\S+\s*$)\W*[А-ЯІЇЄҐA-Z][\w'’-]+\s+[А-ЯІЇЄҐA-Z][\w'’-]+,\s*(директор|редактор|коректор|перекладач|диктор|продюсер|ведуч\w*|автор|режисер|оператор|кореспондент|director|editor|producer|translator|narrator|host)\b",
    r"^\W*(редактор|коректор|перекладач|диктор|субтитр\w*|переклад)\s*[:\-]", r"^\W*(оплески|сміх|тиша|шум)\W*$",
    # Pure fillers ("м-м-м", "мгм", "е-е"): nothing to read, only clutter.
    r"^\W*(([мме]+[\s-]*)+|мгм+|угу+|гм+|хм+)\W*$",
)]

_REPEAT = re.compile(r"((?:\w[\w'’-]*\W+){1,4}?)\1{2,}")


PROMPT_HEAD: list[str] = []   # first two words of the Whisper prompt, set in main()
GLOSSARY: list[str] = []      # 0.9.7: the call's terms added to the Whisper prompt (main(), from the brief)
DICT_RULES: list = []         # 0.10.0: the PM's dictionary, "heard as" variants -> the correct word (main())


def clean_text(text: str, prompt_words: set[str]) -> str:
    """Remove Whisper artefacts. Returns "" when nothing real is left."""
    text = (text or "").strip()
    stop = stop_kind(text) is not None             # PB-30/PB-246: a stop-phrase is judged by loudness in asr_segment()
    if not stop:
        parts = re.split(r"(?<=[.!?…])\s+", text)
        text = " ".join(p for p in parts if p and not any(rx.search(p) for rx in HALLUCINATION_PATTERNS)).strip()
    if not text or (norm(text) in HALLUCINATIONS and not stop):
        return ""
    # Repetition loop ("Маша, Льоша, Маша, Льоша, ..." or "сьому сьому сьому"): collapse repeats;
    # if the repeats were most of the line, the whole line is noise.
    collapsed = _REPEAT.sub(r"\1", text + " ").strip()
    if len(collapsed) < 0.5 * len(text):
        return ""
    text = collapsed
    words = re.findall(r"\w+", text.lower())
    if len(words) >= 8 and len(set(words)) / len(words) < 0.4:
        return ""
    raw = text.encode("utf-8")
    if len(raw) > 80 and len(raw) / max(1, len(zlib.compress(raw))) > 2.6:
        return ""
    # Prompt echo: on noise Whisper repeats the names it was given in the prompt.
    if prompt_words and len(words) >= 2 and sum(w in prompt_words for w in words) / len(words) >= 0.7:
        return ""
    # One or two words that all come from the prompt ("Дзвінок." when the prompt starts with
    # "Дзвінок команди ..."): Whisper echoes the start of the prompt on noise.
    if prompt_words and 1 <= len(words) <= 2 and all(w in prompt_words for w in words):
        return ""
    # A short line that starts like the prompt ("Дзвінок команди Санкт-Петербурга." when the
    # prompt is "Дзвінок команди Acme Portal: ..."): Whisper echoes the prompt's opening on
    # silence and garbles the rest, so the word-overlap check above misses it.
    if PROMPT_HEAD and len(words) <= 6 and words[:len(PROMPT_HEAD)] == PROMPT_HEAD:
        return ""
    # Same echo glued in front of real speech: "Дзвінок команди, а також, що це нормально..."
    if PROMPT_HEAD and words[:len(PROMPT_HEAD)] == PROMPT_HEAD:
        m = re.match(r"^\W*" + r"\W+".join(map(re.escape, PROMPT_HEAD)) + r"\s*,\s*(.+)$", text, re.I)
        if m:
            rest = m.group(1).strip()
            text = rest[:1].upper() + rest[1:]
    return text


CYRILLIC_LANGS = ("uk", "ru", "be", "bg")
NOT_ENGLISH = re.compile(r"[ąćęłńśźżčřšžěůőűßäöüåøæñçãõ]", re.I)   # Latin letters an English line never has


def fix_lang_by_script(text: str, lang: str, langs: list[str]) -> str:
    """Whisper (turbo) sometimes tags Ukrainian speech as "en" while the text is Cyrillic.
    The text is what was heard, so the tag follows the script of the text."""
    letters = re.findall(r"[^\W\d_]", text)
    if len(letters) < 3:
        return lang
    cyr = sum(1 for c in letters if "\u0400" <= c <= "\u04ff") / len(letters)
    if cyr >= 0.7 and lang not in CYRILLIC_LANGS:
        for l in langs:
            if l in CYRILLIC_LANGS:
                return l
    if cyr <= 0.1 and lang in CYRILLIC_LANGS:
        for l in langs:
            if l not in CYRILLIC_LANGS:
                return l
    return lang


RU_ONLY_LETTERS = re.compile(r"[ыэъё]", re.I)
UK_ONLY_LETTERS = re.compile(r"[іїєґ]", re.I)
RU_ONLY_WORDS = {   # common Russian words that Ukrainian does not share (PB-30: "Russian never")
    "это", "что", "как", "его", "они", "мы", "только", "есть", "был", "была", "были", "когда", "если", "уже",
    "нет", "очень", "сегодня", "хорошо", "спасибо", "привет", "здравствуйте", "можно", "нужно", "чтобы",
    "потому", "меня", "тебя", "этот", "эта", "эти", "который", "которые", "сейчас", "тоже", "ещё", "еще",
    "пока", "ладно", "пожалуйста", "конечно",
}


def is_russian(text: str) -> bool:
    """PB-30 (D56): the text is Russian: Cyrillic, and either letters only Russian has (ы э ъ ё) or enough words only
    Russian has. Ukrainian letters (і ї є ґ) with no Russian ones mean Ukrainian."""
    letters = re.findall(r"[^\W\d_]", text)
    if len(letters) < 3 or sum(1 for c in letters if "Ѐ" <= c <= "ӿ") / len(letters) < 0.7:
        return False
    words = re.findall(r"[^\W\d_]+", text.lower())
    ratio = sum(w in RU_ONLY_WORDS for w in words) / max(1, len(words))
    if RU_ONLY_LETTERS.search(text):
        return not UK_ONLY_LETTERS.search(text) or ratio >= 0.3
    hits = sum(w in RU_ONLY_WORDS for w in words)
    if len(words) <= 2 and any(w in RU_ONLY_WORDS and w != "уже" for w in words):
        return True                      # a short reply: "Пока.", "Хорошо." ("уже" is also Ukrainian)
    return ratio >= 0.2 and hits >= 2   # one hit is not enough in a longer line


PRODUCT_NAMES = {"slack", "jira", "zoom", "teams", "notion", "github", "gitlab", "confluence", "figma", "google",
                 "excel", "outlook", "salesforce", "hubspot", "trello", "asana", "linear", "pacenote"}


def script_mismatch(text: str, lang: str) -> bool:
    """The text is in another script than `lang` (Latin letters on a Cyrillic language or the other way round).
    On a line that has Cyrillic, capitalized Latin words and known product names (Slack, Jira) are not counted."""
    if lang in CYRILLIC_LANGS and re.search(r"[Ѐ-ӿ]", text):
        text = " ".join(w for w in re.findall(r"[^\W\d_]+", text)
                        if not (re.fullmatch(r"[A-Za-z]+", w) and (w[0].isupper() or w.lower() in PRODUCT_NAMES)))
    letters = re.findall(r"[^\W\d_]", text)
    if len(letters) < 3:
        return False
    cyr = sum(1 for c in letters if "Ѐ" <= c <= "ӿ") / len(letters)
    return cyr <= 0.1 if lang in CYRILLIC_LANGS else cyr >= 0.7


class LangShare:
    """PB-30 (D56): which allowed language is spoken most. The share is seconds of speech since the call start; during
    the warm-up (and with one language) the first language of the set is the main one."""

    def __init__(self, langs: list[str], warmup_s: float = 60.0):
        self.warmup_s = warmup_s
        self.total: dict[str, float] = {}       # PB-72: seconds per language of the whole call, a switch keeps them
        self.call_t0: float | None = None       # PB-72: the first segment of the call, a switch keeps it
        self.reset(langs)

    def reset(self, langs: list[str]) -> None:
        self.langs = list(langs) or ["uk"]
        self.secs: dict[str, float] = {}
        self.t0: float | None = None
        self.check = LangCheck()                # PB-345: a language switch starts the language checks again

    def add(self, lang: str | None, secs: float) -> float:
        """Credit the seconds to `lang` in the live share when it is in the set; returns the seconds credited (0.0 when
        not). The call totals are counted only when the line is written (count())."""
        if lang not in self.langs:
            return 0.0
        s = max(0.0, secs)
        self.secs[lang] = self.secs.get(lang, 0.0) + s
        return s

    def count(self, lang: str | None, secs: float) -> None:
        """PB-72: a written line adds its credited seconds to the call totals. No set check: the credit was decided when
        the line was heard, and a held line may be written after a language switch."""
        if lang and secs > 0:
            self.total[lang] = self.total.get(lang, 0.0) + secs

    def uncount(self, lang: str | None, secs: float) -> None:
        """PB-72: a line deleted at the end of the call no longer counts in the call totals."""
        if lang in self.total:
            self.total[lang] = max(0.0, self.total[lang] - max(0.0, secs))

    def spoken(self, t: float) -> tuple[dict[str, float], str | None]:
        """PB-72: (seconds per language of the whole call, the language spoken most). The language is None when no
        speech was counted or the call is still inside the warm-up: a short call is not labelled by the set's first
        language."""
        secs = {k: v for k, v in dict(self.total).items() if v > 0}   # a copy: the ASR thread may still add
        if not secs or self.call_t0 is None or t - self.call_t0 < self.warmup_s:
            return secs, None
        return secs, max(secs, key=lambda l: (secs[l], l))

    def dominant(self, t: float) -> str:
        if self.call_t0 is None:
            self.call_t0 = t
        if self.t0 is None:
            self.t0 = t
        if len(self.langs) == 1 or t - self.t0 < self.warmup_s or not any(self.secs.values()):
            return self.langs[0]
        return max(self.langs, key=lambda l: (self.secs.get(l, 0.0), -self.langs.index(l)))


# rules/asr.yaml > lang_check (mirrored here, a test keeps the two in step)
LANG_CHECK = {"sparse": False, "first_segments": 3, "pause_s": 20.0, "recheck_every": 8}


class LangCheck:
    """PB-345 (P-7): on a call with several languages the detector is one more encoder pass per segment. With the rule
    on it runs per side only on the side's first segments, after a pause over pause_s, on every recheck_every-th
    segment and when the decode in the side's current language was unsure or came out in another language or script;
    between those the side keeps its current language. Off: the detector runs on every segment, as before."""

    def __init__(self, rules: dict | None = None):
        self.seen: dict[str, int] = {}          # segments per side where the detector heard a language clearly
        self.since: dict[str, int] = {}         # segments per side since its last detection
        self.end: dict[str, float] = {}         # the end of the side's last segment
        self.ran = self.skipped = 0
        self._rules: object = ()
        self.use(rules)

    def use(self, rules: dict | None) -> "LangCheck":
        """The rule with a call's own `lang_check` (cfg) over it; read again only when that dict changes."""
        if rules is not self._rules:
            self._rules = rules
            r = dict(LANG_CHECK, **(rules or {}))
            self.sparse = bool(r["sparse"])
            self.first = int(r["first_segments"])
            self.pause_s = float(r["pause_s"])
            self.every = int(r["recheck_every"] or 0)
        return self

    def need(self, ch: str, t_start: float) -> bool:
        if not self.sparse or self.seen.get(ch, 0) < self.first or ch not in self.end:
            return True
        gap = t_start - self.end[ch]
        return gap > self.pause_s or gap < -1.0 or bool(self.every and self.since.get(ch, 0) >= self.every)

    def done(self, ch: str, t_end: float, detected: bool, heard: bool = True) -> None:
        """`heard`: the detector heard a language of the set clearly; only those count as the side's first segments
        (noise or an unclear start does not settle the side's language)."""
        if detected and heard:
            self.seen[ch] = self.seen.get(ch, 0) + 1
        self.since[ch] = 0 if detected else self.since.get(ch, 0) + 1
        self.end[ch] = max(t_end, self.end.get(ch, t_end))
        if detected:
            self.ran += 1
        else:
            self.skipped += 1
        if self.sparse and (self.ran + self.skipped) % 100 == 0:
            log(f"language check: the detector ran on {self.ran} of {self.ran + self.skipped} segments")


# rules/asr_filters.yaml > silence_stop_phrases (mirrored here, a test keeps the two in step)
SILENCE_STOP_PHRASES = {"thank you", "thanks", "bye", "дякую"}

# PB-275: subtitle credits (rules/asr_filters.yaml > subtitle_credits, mirrored here, a test keeps the two in step).
# Room noise at speech RMS 0.004-0.02 came out as a confident "Дякую за перегляд!" that no loudness rule caught, so a
# line made only of these is judged by length, decode confidence and repeats, not by loudness (see silence_stop).
SUBTITLE_CREDITS = (
    r"(?:всім |всем )?(?:дякую|дякуємо|спасибо|thank you|thanks)(?: вам| всім| всем| you all| so much| very much)? "
    r"(?:за|for) (?:перегляд|просмотр|watching|viewing)"
    r"(?: (?:цього |этого |this |the |our )?(?:відео|видео|video|ролика|каналу|канала|channel))?",
    r"(?:субтитри|субтитры) (?:зроблені|створені|зробила|зробив|сделаны|создавал|делал)(?: \w+){0,4}",
    r"(?:subtitles|captions) by(?: \w+){0,4}",
    r"(?:продовження буде|продолжение следует|to be continued)",
)
_CREDIT_RX = [re.compile(p) for p in SUBTITLE_CREDITS]
CREDIT_DROPPED = {"me": 0, "them": 0}   # PB-275: of STOP_DROPPED, the subtitle credits
CREDIT_SEEN: dict = {}                  # PB-275: channel -> call time of the last credit-only line (kept or dropped)


# PB-246: the closing and credit phrases Whisper writes on silence or noise, as families (matched on the whole line
# after norm()), in uk, en, ru, de, es, it. Mirrored in rules/asr_filters.yaml > silence_stop_families (a test keeps
# the two in step). A word list is never enough: Whisper varies the object ("за увагу", "за перегляд", "fürs Zuschauen").
_THANKS = (r"(?:дякую|дякуємо|спасибо|благодарю|thank you|thanks|danke|vielen dank|gracias|muchas gracias|grazie|"
           r"molte grazie|merci)")
SILENCE_STOP_FAMILIES = (
    # thanks for the attention / viewing / listening
    r"(?:всім |всем |to everyone )?" + _THANKS + r"(?: \w+){0,2} (?:за|for|fürs|für|por|per|pour)(?: \w+){0,3} "
    r"(?:увагу|уважність|перегляд\w*|слухання|просмотр\w*|внимание|watching|listening|attention|viewing|"
    r"zuschauen|zuhören|aufmerksamkeit|atención|atencion|ver|visione|ascolto|l?attenzione|guardare|ascoltare)"
    r"(?: \w+){0,3}",
    # goodbyes and good wishes
    r"(?:до зустрічі|до побачення|до наступного (?:разу|відео)|до скорої зустрічі|до нових зустрічей|"
    r"всього найкращого|усього найкращого|всього доброго|усього доброго|гарного дня|на все добре|бувайте|"
    r"до свидания|до встречи|до скорой встречи|всего доброго|всего хорошего|всего наилучшего|"
    r"see you(?: (?:next time|soon|later|in the next (?:video|one)))?|goodbye|bye bye|"
    r"have a (?:nice|good|great) day|all the best|auf wiedersehen|bis (?:bald|später|zum nächsten mal)|tschüss|"
    r"alles gute|hasta (?:luego|pronto|la próxima)|adiós|adios|nos vemos(?: pronto)?|a la próxima|arrivederci|"
    r"a presto|alla prossima|ciao a tutti|buona giornata)(?: a todos| allen| a tutti| всім| всем)?",
    # "that is all for today"
    r"(?:на цьому все|це все(?: на сьогодні)?|на этом вс[её]|это вс[её](?: на сегодня)?|thats all(?: for today)?|"
    r"thats it for today|that is all(?: for today)?|das wars für heute|eso es todo|è tutto per oggi|questo è tutto)",
)
_STOP_FAMILY_RX = [re.compile(p) for p in SILENCE_STOP_FAMILIES]
_SENTENCES = re.compile(r"(?<=[.!?…])\s+")
STOP_DROPPED = {"me": 0, "them": 0}   # PB-246: stop-phrases dropped in this call, per channel (status.json, diagnostics)


def stop_kind(text: str) -> str | None:
    """"family" (a closing phrase of SILENCE_STOP_FAMILIES), "plain" (an exact SILENCE_STOP_PHRASES reply such as
    "Thank you.") or None. A line counts only when every sentence of it is a stop-phrase."""
    parts = [p for p in (norm(s) for s in _SENTENCES.split((text or "").strip())) if p]
    if not parts:
        return None
    kinds = set()
    for p in parts:
        if any(rx.fullmatch(p) for rx in _STOP_FAMILY_RX):
            kinds.add("family")
        elif p in SILENCE_STOP_PHRASES:
            kinds.add("plain")
        else:
            return None
    return "family" if "family" in kinds else "plain"


def is_credit(text: str) -> bool:
    """PB-275: the line is a subtitle credit of SUBTITLE_CREDITS ("Дякую за перегляд!"): at least one sentence is a
    credit and every other one a stop-phrase ("Дякую за перегляд! До зустрічі!")."""
    parts = [p for p in (norm(s) for s in _SENTENCES.split((text or "").strip())) if p]
    credits = [any(rx.fullmatch(p) for rx in _CREDIT_RX) for p in parts]
    return any(credits) and all(c or p in SILENCE_STOP_PHRASES or any(rx.fullmatch(p) for rx in _STOP_FAMILY_RX)
                                for c, p in zip(credits, parts))


def silence_stop(text: str, speech_s: float, rms: float, cfg: dict, no_speech: float | None = None,
                 low_conf: bool = False, share: float | None = None) -> bool:
    """PB-30 (D56 point 5): a Whisper stop-phrase ("Дякую за перегляд!") on a short line in near-silence is not speech.
    `rms` is the loudness of the speech frames only. The same words in a normal voice are kept.
    PB-246: a closing phrase of a family is also dropped on a short line quieter than `silence_family_rms` when Whisper
    says no speech (`no_speech` >= silence_nsp), or decoded it unsure (`low_conf`) while the speech is a small `share`
    of the line. A missing signal (None) counts for nothing. Plain replies ("Thank you.") stay judged by loudness alone.
    PB-275: a subtitle credit is dropped on any line up to silence_max_s whatever its loudness, and on a longer line when
    the decode is unsure (`low_conf`) or Whisper says no speech."""
    if is_credit(text):
        if speech_s <= float(cfg.get("silence_max_s", 2.5)):
            return True
        return bool(low_conf) or (no_speech is not None and no_speech >= float(cfg.get("silence_nsp", 0.6)))
    kind = stop_kind(text)
    if kind is None or speech_s > float(cfg.get("silence_max_s", 2.5)):
        return False
    if rms < float(cfg.get("silence_rms", 0.0035)):
        return True
    if kind != "family" or rms >= float(cfg.get("silence_family_rms", 0.012)):
        return False
    if no_speech is not None and no_speech >= float(cfg.get("silence_nsp", 0.6)):
        return True
    # a small share of speech or an unsure decode is not enough alone: a quick real "Goodbye." has a small share too
    # (the segmenter pads every line by about 1 s), so the two must come together
    return bool(low_conf) and share is not None and share < float(cfg.get("silence_share", 0.4))


def drop_silence_stop(seg: "Segment", text: str, cfg: dict, no_speech: float | None = None,
                      low_conf: bool = False, logprob: float | None = None) -> bool:
    """True when `text` decoded from `seg` is a stop-phrase hallucination on near-silence or noise (logged at debug
    level without the text, counted per channel for the call). PB-275: a subtitle credit is also dropped when the
    channel had one less than silence_repeat_s before (`seg.t_start`, kept or dropped)."""
    rms = seg.voiced_rms if seg.voiced_rms >= 0 else (
        float(np.sqrt(np.mean(np.square(seg.audio)))) if len(seg.audio) else 0.0)
    share = seg.speech_s / seg.duration if seg.duration > 0 else None
    unsure = bool(low_conf) or (logprob is not None and logprob < LOW_CONF_LOGPROB)
    credit = is_credit(text)
    why = None
    if silence_stop(text, seg.speech_s, rms, cfg, no_speech, unsure, share):
        why = "subtitle credit" if credit else "stop-phrase"
    elif credit:
        last = CREDIT_SEEN.get(seg.channel)
        if last is not None and abs(seg.t_start - last) <= float(cfg.get("silence_repeat_s", 60.0)):
            why = "repeated subtitle credit"
    if credit:
        CREDIT_SEEN[seg.channel] = seg.t_start
    if why is None:
        return False
    count_stop_drop(seg, why, credit, rms, no_speech, logprob)
    return True


def count_stop_drop(seg: "Segment", why: str, credit: bool, rms: float | None = None, no_speech: float | None = None,
                    logprob: float | None = None) -> None:
    """PB-246, PB-275: count one dropped stop-phrase for the call and log it at debug level (signals only, no text)."""
    if rms is None:
        rms = seg.voiced_rms if seg.voiced_rms >= 0 else (
            float(np.sqrt(np.mean(np.square(seg.audio)))) if len(seg.audio) else 0.0)
    STOP_DROPPED[seg.channel] = STOP_DROPPED.get(seg.channel, 0) + 1
    if credit:
        CREDIT_DROPPED[seg.channel] = CREDIT_DROPPED.get(seg.channel, 0) + 1
    n = sum(STOP_DROPPED.values())
    lp = "unknown" if logprob is None else f"{logprob:.2f}"
    nsp = "unknown" if no_speech is None else f"{no_speech:.2f}"
    log(f"debug: dropped {why} on {seg.channel} ({seg.speech_s:.1f} s, rms {rms:.4f}, logprob {lp}, no_speech {nsp})")
    if n in (5, 20) or n % 50 == 0:
        log(f"{n} stop-phrases dropped in this call so far ({STOP_DROPPED['me']} mic, {STOP_DROPPED['them']} system)")


def reset_stop_counts() -> None:
    """PB-246, PB-275: the stop-phrase counts and the last credit per channel are per call."""
    STOP_DROPPED.update(me=0, them=0)
    CREDIT_DROPPED.update(me=0, them=0)
    CREDIT_SEEN.clear()
    ECHO_DROPPED.clear()


def stop_summary() -> str:
    """PB-275: the call summary line of the stop-phrase filter (counts only, never the text)."""
    return (f"stop-phrases dropped in this call: {sum(STOP_DROPPED.values())} ({STOP_DROPPED['me']} mic, "
            f"{STOP_DROPPED['them']} system), of them subtitle credits {sum(CREDIT_DROPPED.values())}")


class Decoded(tuple):
    """PB-30: a decode result (text, language tag, translated_from) that also says whether a kept segment was unsure
    (`low_conf`). It compares equal to the plain tuple."""
    low_conf = False
    credit = (None, 0.0)      # PB-72: (language, seconds) the line adds to the call's language totals once written
    no_speech = None          # PB-246: Whisper's lowest no_speech_prob over the segments (None = unknown)
    logprob = None            # PB-275: the lowest avg_logprob of the kept segments (None = unknown), for the drop log

    def __new__(cls, items, low_conf: bool = False, no_speech: float | None = None, logprob: float | None = None):
        self = super().__new__(cls, items)
        self.low_conf = low_conf
        self.no_speech = no_speech
        self.logprob = logprob
        return self


LOW_CONF_LOGPROB = -1.0       # a kept segment below this was decoded unsure (the hard cut is -1.25)


def asr_segment(whisper, seg: "Segment", cfg: dict, lang_share: LangShare, last_lang: dict, prompt: str | None,
                prompt_words: set[str]) -> tuple[str, str, str | None] | None:
    """PB-30 (D56): one segment -> (text, language tag, translated_from), or None when nothing real is left. A short
    segment falls back to the channel's previous language only when the detector is unsure (a short English reply
    after a Ukrainian line stays English). The seconds of speech are credited to the language that was heard, not to
    the language the decode was forced to."""
    PERF.add(phrases=1, phrase_s=seg.duration)      # PB-344: audio seconds per decoded segment (a merged chunk is one)
    me_set = cfg["me_langs"] if len(cfg["me_langs"]) > 1 else None
    main = lang_share.dominant(seg.t_start)         # the language most spoken so far is the main one
    heard = foreign = None
    short = seg.duration < cfg["sticky_short"]
    check = skip = None
    if seg.channel == "me" and cfg["me_lang"] != "auto" and not me_set:
        lang = main = heard = cfg["me_lang"]
    else:
        # The PM's mic switches only between own languages (e.g. uk <-> en), never to ru by mistake.
        allowed = me_set if seg.channel == "me" and me_set else None
        pool = allowed or getattr(whisper, "langs", None) or []
        if len(pool) > 1 and getattr(whisper, "detector", None) is not None and hasattr(lang_share, "check"):
            check = lang_share.check.use(cfg.get("lang_check"))     # PB-345: is the detector needed for this one?
            if last_lang.get(seg.channel) in pool and not check.need(seg.channel, seg.t_start):
                skip = last_lang[seg.channel]       # the side keeps its current language, the decode checks it
        if skip:
            lang = skip
        else:
            lang, heard, foreign = whisper.choose(seg.audio, allowed, main, last_lang[seg.channel] if short else main)
        if lang is None and short:
            lang = last_lang[seg.channel]           # no detector: a short segment keeps the channel's language
    auto = lang is None                             # Whisper picks the language: what it says is the evidence
    dec = whisper.decode(seg.audio, lang, prompt, main, foreign)
    if skip:
        t, tag, tr = dec
        if (getattr(dec, "low_conf", False) or tag != skip or tr or script_mismatch(t, tag)
                or not norm(clean_text(t, prompt_words))):
            # PB-345: unsure, empty, or in another language or script: the detector runs after all, and the segment is
            # decoded again only when it hears another language than the side's current one
            lang, heard, foreign = whisper.choose(seg.audio, allowed, main, skip)
            if lang != skip or foreign:
                PERF.add(language=1)                # PB-344
                dec = whisper.decode(seg.audio, lang, prompt, main, foreign)
            skip = None
        else:
            heard = skip                            # a clean decode in the side's language counts as heard in it
    if check is not None:
        check.done(seg.channel, seg.t_end, skip is None, heard is not None)
    text, lang, translated_from = dec
    low_conf = bool(getattr(dec, "low_conf", False))
    raw = text
    text = clean_text(text, prompt_words)
    if not text or not norm(text):
        if is_credit(raw):                          # PB-275: "Субтитри ...", "Subtitles by ..." go by the patterns
            count_stop_drop(seg, "subtitle credit (pattern)", True, None, getattr(dec, "no_speech", None),
                            getattr(dec, "logprob", None))
        return None
    if drop_silence_stop(seg, text, cfg, getattr(dec, "no_speech", None), low_conf, getattr(dec, "logprob", None)):
        return None                                 # "Дякую за увагу!", "Bye." on near-silence or noise
    credit_lang = None if translated_from else (heard or (lang if auto else None))
    res = Decoded((text, lang, translated_from), low_conf, getattr(dec, "no_speech", None),
                  getattr(dec, "logprob", None))
    res.credit = (credit_lang, lang_share.add(credit_lang, seg.speech_s))    # PB-72: counted when the line is written
    return res


def needs_translation(text: str, lang: str, translated_from: str | None, low_conf: bool = False) -> bool:
    """PB-30 (D56): a line marked with a known language outside the set (French decoded in English, Belarusian decoded
    in Ukrainian) is always translated in the background: script and confidence cannot tell French from English or
    Belarusian from Ukrainian, so the model checks the language and answers SAME when Whisper already wrote it in the
    target one. A line marked Russian or unknown is translated when it is Russian, in a wrong script or unsure: for
    those the script tells (clean Ukrainian heard as Russian stays as it is)."""
    if not translated_from:
        return False
    return (translated_from not in ("ru", "und") or is_russian(text) or script_mismatch(text, lang)
            or low_conf)


# PB-30 (review round 6): common words of one language that the others in this table do not use. An answer to a
# translation is rejected when it has more of another language's words than of the target's (a French paraphrase
# instead of an English translation); a short answer with none of them passes.
FUNCTION_WORDS = {
    "en": {"the", "and", "is", "are", "you", "to", "of", "we", "it", "this", "that", "with", "for", "have", "not",
           "would", "like", "please", "thank", "will", "can", "my", "your", "what", "be", "was", "i"},
    "fr": {"je", "tu", "nous", "vous", "le", "la", "les", "un", "une", "des", "est", "et", "pas", "que", "qui",
           "pour", "avec", "ce", "cette", "mais", "oui", "merci", "voudrais", "bonjour", "du", "au", "suis"},
    "de": {"der", "die", "das", "und", "ist", "ich", "nicht", "ein", "eine", "wir", "mit", "für", "auf", "danke",
           "auch", "zu", "bitte", "möchte"},
    "es": {"el", "los", "las", "del", "una", "por", "para", "con", "pero", "gracias", "hola", "está", "yo", "muy",
           "quiero", "es", "y"},
    "it": {"il", "gli", "della", "che", "sono", "per", "con", "una", "grazie", "ciao", "è", "anche", "molto",
           "vorrei"},
    "pt": {"os", "uma", "não", "você", "obrigado", "obrigada", "com", "para", "mas", "é", "muito", "eu", "gostaria"},
    "pl": {"nie", "jest", "się", "że", "na", "dziękuję", "tak", "jak", "ale", "czy", "proszę", "chciałbym"},
    "uk": {"і", "й", "та", "що", "це", "не", "на", "як", "але", "дякую", "я", "ми", "ви", "так", "вже", "є", "дуже",
           "будь", "ласка"},
    "be": {"і", "што", "гэта", "не", "на", "як", "але", "дзякуй", "я", "мы", "вы", "так", "ужо", "ёсць", "вельмі",
           "калі", "ласка", "ў"},
    "bg": {"и", "че", "това", "не", "на", "как", "но", "благодаря", "аз", "ние", "вие", "да", "много", "моля"},
}


def in_language(text: str, dst: str) -> bool:
    """False when the text has more common words of another language than of `dst` (only the words the two do not
    share count), or has letters only Belarusian has when `dst` is Ukrainian. True when `dst` is not in the table."""
    own = FUNCTION_WORDS.get(dst)
    if own is None:
        return True
    if dst == "uk" and re.search(r"[ўЎ]", text):
        return False
    raw = re.findall(r"[^\W\d_]+", text)
    words = [w.lower() for w in raw]
    # a capitalized word after the first one is a name ("Los Angeles", "Le Bistro"): not a word of another language
    plain = [w.lower() for i, w in enumerate(raw) if i == 0 or not w[0].isupper()]
    for lang, other in FUNCTION_WORDS.items():
        if lang == dst:
            continue
        mine = sum(w in own and w not in other for w in words)
        theirs = sum(w in other and w not in own for w in plain)
        if theirs > mine:
            return False
    return True


def translation_ok(new: str, dst: str) -> bool:
    """A translation is used only when it is real text in the target language, never Russian: the right script and no
    more common words of another language than of the target one."""
    return bool(norm(new)) and not is_russian(new) and not script_mismatch(new, dst) and in_language(new, dst)


def now() -> float:
    return time.time()


def hhmmss(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%H:%M:%S")


def norm(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


# W4 step 3: the IANA zone of a Windows clock (registry TimeZoneKeyName -> CLDR windowsZones, territory 001), for the
# zones of the people Pacenote is used with; any other zone is None (the skill then asks, as for an older recorder).
WIN_ZONES = {
    "FLE Standard Time": "Europe/Kyiv", "GTB Standard Time": "Europe/Bucharest", "E. Europe Standard Time": "Europe/Chisinau",
    "W. Europe Standard Time": "Europe/Berlin", "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw", "Romance Standard Time": "Europe/Paris",
    "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik", "UTC": "Etc/UTC",
    "Turkey Standard Time": "Europe/Istanbul", "Israel Standard Time": "Asia/Jerusalem", "Russian Standard Time": "Europe/Moscow",
    "Arabian Standard Time": "Asia/Dubai", "India Standard Time": "Asia/Kolkata", "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo", "Singapore Standard Time": "Asia/Singapore", "AUS Eastern Standard Time": "Australia/Sydney",
    "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver", "US Mountain Standard Time": "America/Phoenix",
    "Pacific Standard Time": "America/Los_Angeles", "Alaskan Standard Time": "America/Anchorage",
    "Hawaiian Standard Time": "Pacific/Honolulu", "Atlantic Standard Time": "America/Halifax",
    "E. South America Standard Time": "America/Sao_Paulo", "SA Pacific Standard Time": "America/Bogota",
}


def windows_timezone(key_name: str | None = None) -> str | None:
    """IANA zone of a Windows clock, None when unknown (WIN_ZONES)."""
    if key_name is None:
        try:
            import winreg  # type: ignore
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as k:
                key_name = winreg.QueryValueEx(k, "TimeZoneKeyName")[0]
        except (ImportError, OSError):
            return None
    return WIN_ZONES.get(str(key_name).strip())


def local_timezone() -> str | None:
    """status.json timezone: the IANA zone of this computer's clock (macOS /etc/localtime, Windows the registry)."""
    return windows_timezone() if sys.platform == "win32" else mac_timezone()


# PB-292: the microphone words a person reads in the transcript. Windows names Windows inputs; every other platform
# keeps the Mac text byte for byte (the golden transcripts pin it).
_HEADER_MIC = {
    "mac": {("en", "builtin"): "the Mac built-in microphone",
            ("en", "default"): "system default input (headset or Mac)",
            ("uk", "builtin"): "вбудований мікрофон Мака",
            ("uk", "default"): "системний вхід за замовчуванням (навушники або Мак)"},
    "win": {("en", "builtin"): "the built-in microphone",
            ("en", "default"): "Windows default input (follows a plugged-in headset)",
            ("uk", "builtin"): "вбудований мікрофон",
            ("uk", "default"): "вхід Windows за замовчуванням (перемикається на підключену гарнітуру)"},
}


def _os_key(platform: str | None = None) -> str:
    return "win" if (platform or sys.platform) == "win32" else "mac"


def header_mic(mic_device: str, lang: str, platform: str | None = None) -> str:
    """The transcript header's Microphone line (any device other than builtin reads as the default input)."""
    return _HEADER_MIC[_os_key(platform)][("en" if lang == "en" else "uk",
                                           "builtin" if mic_device == "builtin" else "default")]


def builtin_mic_word(platform: str | None = None) -> tuple[str, str]:
    """(uk, en) word of the "microphone: ..." marker when the mic is set to builtin."""
    return ("вбудований", "the built-in") if _os_key(platform) == "win" else ("Мак", "the Mac's")


def switched_builtin_marker(platform: str | None = None) -> tuple[str, str]:
    """(uk, en) marker when the watchdog moves a stalled mic to the built-in one."""
    if _os_key(platform) == "win":
        return ("мікрофон: перемкнув на вбудований мікрофон", "microphone: switched to the built-in microphone")
    return ("мікрофон: перемкнув на мікрофон Мака", "microphone: switched to the Mac's microphone")


def mac_timezone() -> str | None:
    """IANA zone of the Mac clock, e.g. Europe/Kyiv (from the /etc/localtime symlink)."""
    try:
        real = os.path.realpath("/etc/localtime")
        i = real.find("zoneinfo/")
        return real[i + len("zoneinfo/"):] if i >= 0 else None
    except OSError:
        return None


def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE).strip().lower()
    return re.sub(r"[\s_]+", "-", s)[:60] or "meeting"


def log(msg: str) -> None:
    line = f"{dt.datetime.now().strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "transcriber.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def exit_process(rc, _exit=os._exit, join_s: float = 5.0) -> None:
    """PB-265: leave without the interpreter shutdown. sys.exit() runs the C++ static destructors of sherpa-onnx,
    onnxruntime and mlx while daemon threads may still be inside that native code, and the process died with libc++abi
    'mutex lock failed: Invalid argument' after `done:`. Every file of the call is closed by now (the transcript, the
    tail record, the log opens and closes per line); this waits for non-daemon threads, flushes logging and stdio, then
    os._exit with the same RC sys.exit would give."""
    end = time.monotonic() + join_s
    for t in threading.enumerate():
        if t is not threading.main_thread() and not t.daemon:
            t.join(timeout=max(0.0, end - time.monotonic()))
    if "logging" in sys.modules:
        try:
            sys.modules["logging"].shutdown()
        except Exception:  # noqa: BLE001
            pass
    for s in (sys.stdout, sys.stderr):
        try:
            s.flush()
        except Exception:  # noqa: BLE001
            pass
    _exit(0 if rc is None or rc is False else rc if isinstance(rc, int) and not isinstance(rc, bool) else 1)


def launch_prompter(title: str, tips: Path, inbox: Path) -> None:
    """Open the tips window. Closes a window left from a previous call first. Never fatal."""
    if sys.platform == "win32":
        log("prompter: the Windows shell shows the tips (it reads state/status.json and the tips file)")
        return
    exe = ROOT / "bin" / "prompter"
    if not exe.exists():
        log("prompter: bin/prompter not built (re-run install.sh), tips stay in the chat")
        return
    pid_file = STATE / "prompter.pid"
    try:
        os.kill(int(pid_file.read_text(encoding="utf-8").strip()), signal.SIGTERM)
    except (OSError, ValueError):
        pass
    try:
        tips.parent.mkdir(parents=True, exist_ok=True)
        tips.touch(exist_ok=True)
        inbox.touch(exist_ok=True)
        logf = open(LOGS / "prompter.log", "a", encoding="utf-8")
        proc = subprocess.Popen(
            [str(exe), "--tips", str(tips), "--inbox", str(inbox), "--control", str(CONTROL),
             "--status", str(STATE / "status.json"), "--html", str(ROOT / "src" / "prompter.html"),
             "--title", f"Суфлер · {title}"],
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        pid_file.write_text(str(proc.pid), encoding="utf-8")
        log(f"prompter: window opened (pid {proc.pid})")
    except Exception as e:  # noqa: BLE001
        log(f"prompter: could not start ({e!r}), tips stay in the chat")


def replace_retry(tmp: Path, path: Path, tries: int = 40, wait_s: float = 0.05) -> None:
    """os.replace that waits out a reader. On Windows the replace fails with PermissionError while another process
    has the target open without delete sharing (the shell, a QA script, an antivirus scan reading status.json); the
    reader lets go within milliseconds, so a few short retries keep the call going instead of ending the recorder."""
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait_s)


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    replace_retry(tmp, path)


# --------------------------------------------------------------------------- VAD + segmentation

class Vad:
    """webrtcvad when available, otherwise an adaptive energy gate."""

    def __init__(self, mode: int):
        self.noise = 0.003
        try:
            import webrtcvad  # type: ignore
            self.v = webrtcvad.Vad(mode)
        except Exception:  # noqa: BLE001
            self.v = None
            log("webrtcvad not available, using energy VAD")

    def is_speech(self, frame: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(frame * frame)) + 1e-9)
        if rms < 0.002:
            self.noise = 0.95 * self.noise + 0.05 * rms
            return False
        if self.v is not None:
            pcm = (np.clip(frame, -1, 1) * 32767).astype(np.int16).tobytes()
            return self.v.is_speech(pcm, SR)
        speech = rms > max(0.008, self.noise * 3)
        if not speech:
            self.noise = 0.95 * self.noise + 0.05 * rms
        return speech


@dataclass
class Segment:
    channel: str          # "me" | "them"
    t_start: float
    t_end: float
    audio: np.ndarray
    voiced_s: float = -1.0   # s of speech frames in the segment (-1 = unknown: use the duration)
    voiced_rms: float = -1.0  # RMS over the speech frames only (-1 = unknown: use the whole audio)

    @property
    def speech_s(self) -> float:
        return self.voiced_s if self.voiced_s >= 0 else self.duration

    @property
    def duration(self) -> float:
        return len(self.audio) / SR


class Segmenter:
    def __init__(self, channel: str, cfg: dict, out: "queue.Queue[Segment]"):
        self.channel = channel
        self.cfg = cfg
        self.out = out
        self.vad = Vad(cfg["vad_mode"])
        self.pending = np.zeros(0, dtype=np.float32)
        self.pre = []                 # frames before speech
        self.cur: list[np.ndarray] = []
        self.in_speech = False
        self.silence = 0.0
        self.t0 = None                # wall time of sample 0
        self.samples = 0
        self.seg_start_sample = 0
        self.peak_window: list[float] = []
        self.heard_t: dict[float, float] = {}     # QA run 47: wall time of the last frame above each HEARD threshold
        self.lost = 0.0               # s of audio that never arrived (device restarts etc.)
        self.muted = False            # PM pressed mute in the tips window: mic audio is ignored
        self.paused = False           # 2026-10-27: Pause in the tips window stops the transcript too (both sides)
        self.last_feed: float | None = None   # wall time of the last chunk from audiocap (also while muted)
        self.voiced = 0               # speech frames in the open segment
        self.voiced_sq = 0.0          # sum of squares of those frames (PB-30: loudness of the voice, not of the padding)
        self.noise_dropped = 0        # segments dropped as noise (low share of speech or too quiet)
        self.last_speech_at: float | None = None   # wall time of the last speech frame (mic_hold)
        self.last_nonzero: float | None = None     # wall time of the last chunk with a non-zero sample
        self.unmuted_at = 0.0         # wall time of the last unmute (digital silence counts from here)
        self.firsts: dict[str, float] = {}         # PB-245: wall time of the first chunk / non-zero sample / speech frame

    def wall(self, sample_idx: int) -> float:
        return (self.t0 or now()) + sample_idx / SR

    def set_muted(self, on: bool) -> None:
        if on:
            if self.in_speech:
                self._close()         # keep what was said before the click
            self.samples += len(self.pending)
            self.pending = np.zeros(0, dtype=np.float32)
            self.pre = []
        elif self.muted:
            self.unmuted_at = now()
        self.muted = on

    def set_paused(self, on: bool) -> None:
        """Pause in the tips window: nothing is transcribed (a side talk while the client is away).
        What was said before the click is kept; the clock keeps running."""
        if on and not self.paused:
            if self.in_speech:
                self._close()
            self.samples += len(self.pending)
            self.pending = np.zeros(0, dtype=np.float32)
            self.pre = []
        self.paused = on

    def first(self, what: str, t: float) -> None:
        """PB-245: the first chunk, the first non-zero sample and the first speech frame of this channel are logged once
        (no text), so a call that shows lines late can be told apart: audio never came, came as zeros, or came late."""
        if what not in self.firsts:
            self.firsts[what] = t
            log(f"audio {self.channel}: first {what} at {hhmmss(t)}")

    def feed(self, chunk: np.ndarray) -> None:
        t = now()
        self.last_feed = t
        self.first("chunk", t)
        if len(chunk) and np.any(chunk):
            self.last_nonzero = t
            self.first("non-zero sample", t)
        if self.t0 is None:
            self.t0 = t - len(chunk) / SR
        else:
            # Timestamps come from the sample count. If the source lost audio (mic restarts when
            # Meet or AirPods switch modes), the count falls behind the clock and every later line
            # would get an old time. Close the open phrase (do not glue audio across a hole) and
            # move this source's clock forward.
            gap = t - (self.t0 + (self.samples + len(self.pending) + len(chunk)) / SR)
            if gap > self.cfg["gap_resync"]:
                if self.in_speech:
                    self._close()
                self.t0 += gap
                self.lost += gap
        if self.muted or self.paused:
            # Muted in the tips window (the PM is muted in the meeting): music and people around
            # are not transcribed as the PM. The clock keeps running.
            self.samples += len(chunk)
            return
        self.pending = np.concatenate([self.pending, chunk])
        while len(self.pending) >= FRAME:
            frame, self.pending = self.pending[:FRAME], self.pending[FRAME:]
            self._frame(frame)
            self.samples += FRAME

    def _frame(self, frame: np.ndarray) -> None:
        peak = float(np.max(np.abs(frame)))
        self.peak_window.append(peak)
        if len(self.peak_window) > 500:     # ~15 s of frames (the level meters)
            self.peak_window = self.peak_window[-500:]
        t = now()
        for thr in HEARD.values():
            if peak > thr:
                self.heard_t[thr] = t
        speech = self.vad.is_speech(frame)
        fd = FRAME / SR
        if speech:
            self.last_speech_at = self.wall(self.samples)
            self.first("speech frame", now())
        if not self.in_speech:
            self.pre.append(frame)
            max_pre = int(self.cfg["pre_roll"] / fd)
            if len(self.pre) > max_pre:
                self.pre = self.pre[-max_pre:]
            if speech:
                self.in_speech = True
                self.silence = 0.0
                self.cur = list(self.pre)
                self.voiced = 1
                self.voiced_sq = float(np.mean(frame * frame))
                self.seg_start_sample = self.samples - (len(self.pre) - 1) * FRAME
                self.pre = []
            return
        self.cur.append(frame)
        if speech:
            self.voiced += 1
            self.voiced_sq += float(np.mean(frame * frame))
        self.silence = 0.0 if speech else self.silence + fd
        length = len(self.cur) * fd
        if self.silence >= self.cfg["end_silence"] or length >= self.cfg["max_segment"] or (
                length >= self.cfg.get("soft_segment", 6.0) and self.silence >= self.cfg.get("soft_silence", 0.35)):
            self._close()

    def _close(self) -> None:
        audio = np.concatenate(self.cur) if self.cur else np.zeros(0, dtype=np.float32)
        frames = max(1, len(self.cur))
        voiced, self.voiced = self.voiced, 0
        voiced_sq, self.voiced_sq = self.voiced_sq, 0.0
        self.cur = []
        self.in_speech = False
        self.silence = 0.0
        if len(audio) / SR >= self.cfg["min_segment"]:
            # Noise gate: a fan, a keyboard or the room trigger the VAD for a few frames; Whisper
            # then invents text for them ("Звучить музика", a name with a job title). Real speech
            # has a high share of speech frames and some loudness.
            rms = float(np.sqrt(np.mean(audio * audio))) if len(audio) else 0.0
            if voiced / frames < self.cfg["min_voiced"] or rms < self.cfg["min_rms"]:
                self.noise_dropped += 1
                return
            start = self.wall(self.seg_start_sample)
            v_rms = float(np.sqrt(voiced_sq / voiced)) if voiced else -1.0
            self.out.put(Segment(self.channel, start, start + len(audio) / SR, audio, voiced * FRAME / SR, v_rms))

    def flush(self) -> None:
        if self.in_speech:
            self._close()

    def recent_peak(self) -> float:
        return max(self.peak_window) if self.peak_window else 0.0


# The level a frame must pass to count as sound, per side (rules/recording.yaml status_fields).
HEARD = {"me": 0.001, "them": 0.0005}


def audio_levels(segs: dict, heard_at: dict, t: float) -> dict:
    """0.8.5 (rules/recording.yaml): the Mic and Call levels (0..1) and how long each side has been silent, for the
    recording problems state and the meeting end (D10, PB-269). A muted microphone and a paused call are not silence.
    The silence counts from the last frame above the threshold (QA run 47: it counted from the loudest frame of the
    meters' 15 s window, so it started 15 s late and a hang-up stopped the call 15 s late); frames that stop arriving
    count as silence from the last sound. The levels stay the meters' 15 s peak."""
    out = {}
    for ch, key in (("me", "mic"), ("them", "call")):
        thr = HEARD[ch]
        sg = segs.get(ch)
        peak = sg.recent_peak() if sg is not None else 0.0
        if sg is not None and (getattr(sg, "muted", False) or getattr(sg, "paused", False)):
            heard_at[ch] = t
        elif sg is not None and isinstance(getattr(sg, "heard_t", None), dict):
            last = sg.heard_t.get(thr)
            if last is not None and last > heard_at.get(ch, float("-inf")):
                heard_at[ch] = min(last, t)
        elif peak > thr:
            heard_at[ch] = t
        out[key + "_level"] = round(min(1.0, peak * 20), 2)
        out[key + "_silent_s"] = int(max(0.0, t - heard_at.get(ch, t)))
    return out


class DecodePerf:
    """PB-344 (research P-6 point 3): what the speech model did, as counters only (no extra pass over audio). The ASR
    thread adds, the call loop logs the difference once a minute as `perf 1m:` (numbers only, no text)."""
    KEYS = ("decode_s", "decodes", "temperature", "language", "script", "temp_seen", "detects", "detect_s",
            "phrases", "phrase_s")

    def __init__(self):
        self.lock = threading.Lock()
        self.n = dict.fromkeys(self.KEYS, 0)
        self.last = dict(self.n)
        self.last_t = None

    def add(self, **kw) -> None:
        with self.lock:
            for k, v in kw.items():
                self.n[k] += v

    def decoded(self, seconds: float, segments) -> None:
        """One backend transcribe call. Its temperature fallback (0.2 = one more decode, 0.4 = two) is read from the
        segments; a backend whose segments carry no temperature (faster-whisper shim) is reported as n/a."""
        temps = [s.get("temperature") for s in segments or [] if isinstance(s, dict) and s.get("temperature") is not None]
        top = max((float(t) for t in temps), default=0.0)
        self.add(decode_s=seconds, decodes=1, temp_seen=1 if temps else 0,
                 temperature=2 if top > 0.3 else 1 if top > 0.1 else 0)

    def detector(self, fn):
        """`fn` with each call counted as a language detector pass, or None."""
        if fn is None:
            return None

        def counted(audio):
            t0 = time.perf_counter()
            try:
                return fn(audio)
            finally:
                self.add(detects=1, detect_s=time.perf_counter() - t0)
        return counted

    def tick(self, t: float, every: float = 60.0) -> str | None:
        """The `perf 1m:` line when `every` seconds passed since the last one (the first call only starts the clock). A
        minute with no decode, detector pass or phrase (standby, nobody talking) logs nothing; the clock still moves."""
        if self.last_t is None:
            self.last_t = t
            with self.lock:
                self.last = dict(self.n)
            return None
        if t - self.last_t < every:
            return None
        with self.lock:
            cur = dict(self.n)
        d = {k: cur[k] - self.last[k] for k in self.KEYS}
        line = perf_line(d, t - self.last_t) if d["decodes"] or d["detects"] or d["phrases"] else None
        self.last, self.last_t = cur, t
        return line


def perf_line(d: dict, elapsed: float) -> str:
    """PB-344: one minute of counters -> the log line. Model duty = decode plus detector seconds over wall seconds."""
    busy = d["decode_s"] + d["detect_s"]
    temp = f"{d['temperature']}" if d["temp_seen"] or not d["decodes"] else "n/a"
    mean = d["phrase_s"] / d["phrases"] if d["phrases"] else 0.0
    return (f"perf 1m: decode {d['decode_s']:.1f} s, decodes {d['decodes']}, retries temperature {temp} language "
            f"{d['language']} script {d['script']}, language detector {d['detects']} ({d['detect_s']:.1f} s), "
            f"phrases {d['phrases']} mean {mean:.1f} s, model duty {100.0 * busy / max(elapsed, 1e-6):.0f}%")


PERF = DecodePerf()


# PB-463 (rules/asr.yaml > mlx_memory): MLX's own memory numbers in the log a few times per call, and the limit of its
# buffer cache by the computer's memory. Mirrored here, spikes/m0/tests/test_mlx_memory_pb463.py keeps the two in step.
MLX_MEMORY: dict = {
    "log_every_s": 300,
    "cache_limit": {"enabled": True, "tiers": [{"ram_gb": 8, "mb": 256}, {"ram_gb": 16, "mb": 512},
                                               {"ram_gb": 24, "mb": 1024}, {"ram_gb": None, "mb": 1024}]},
}
_GB = 1024 ** 3


def _mlx_core():
    """The loaded mlx.core, or None: never imports MLX itself, and never on faster-whisper (Windows)."""
    if ASR.rules_for().get("backend") == "faster-whisper":
        return None
    return sys.modules.get("mlx.core")


def _mx_call(mx, name):
    """An MLX memory call: top level from MLX 0.25 (0.29.3 is shipped), under mx.metal before."""
    return getattr(mx, name, None) or getattr(getattr(mx, "metal", None), name)


def mlx_memory_line() -> str | None:
    """PB-463: 'mlx memory: active A GB, cache C GB, peak P GB' (numbers only), or None without MLX. The peak is the
    one since the previous line (it is reset after each read), so a late growth is not hidden behind the load's peak."""
    mx = _mlx_core()
    if mx is None:
        return None
    try:
        active, cache, peak = (int(_mx_call(mx, n)()) for n in ("get_active_memory", "get_cache_memory",
                                                                  "get_peak_memory"))
        _mx_call(mx, "reset_peak_memory")()
    except Exception:  # noqa: BLE001   (an older or broken MLX: no line, the call goes on)
        return None
    return f"mlx memory: active {active / _GB:.2f} GB, cache {cache / _GB:.2f} GB, peak {peak / _GB:.2f} GB"


class MlxMemoryLog:
    """PB-463: the call loop's mlx memory line every `every` seconds (the first tick starts the clock)."""

    def __init__(self, every: float | None = None):
        self.every = float(every if every is not None else MLX_MEMORY["log_every_s"])
        self.last_t = None

    def tick(self, t: float) -> str | None:
        if self.last_t is None:
            self.last_t = t
            return None
        if t - self.last_t < self.every:
            return None
        self.last_t = t
        return mlx_memory_line()


def ram_bytes() -> int | None:
    """The computer's memory in bytes (macOS and Linux), None where unknown."""
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ValueError, OSError):
        return None


def mlx_cache_limit(ram: int | None, rules: dict | None = None) -> int | None:
    """PB-463: the cache limit in bytes for a computer with `ram` bytes of memory, None when the rule is off or the
    memory is unknown. The first tier whose ram_gb holds the computer's memory wins; ram_gb null covers the rest."""
    r = (rules or MLX_MEMORY)["cache_limit"]
    if not r.get("enabled") or not ram:
        return None
    gb = ram / _GB
    for t in r["tiers"]:
        if t["ram_gb"] is None or gb <= float(t["ram_gb"]) + 0.01:
            return int(t["mb"]) * 1024 * 1024
    return None


def apply_mlx_cache_limit() -> None:
    """PB-463: right after the MLX model loads; sets and logs the cache limit when the rule gives one, then logs the
    memory line. Nothing on faster-whisper (Windows) or without a loaded mlx.core."""
    mx = _mlx_core()
    if mx is None:
        return
    limit = mlx_cache_limit(ram_bytes())
    if limit is not None:
        try:
            _mx_call(mx, "set_cache_limit")(limit)
            log(f"mlx memory: cache limit {limit // (1024 * 1024)} MB (computer {(ram_bytes() or 0) / _GB:.0f} GB)")
        except Exception as e:  # noqa: BLE001
            log(f"mlx memory: cache limit not set ({e!r})")
    line = mlx_memory_line()
    if line:
        log(line + " (model loaded)")


# --------------------------------------------------------------------------- Whisper (MLX)

class Whisper:
    def __init__(self, cfg: dict):
        import mlx.core as mx  # noqa: F401
        import mlx_whisper  # type: ignore
        self.mlx_whisper = mlx_whisper
        self.repo = cfg["model"]
        self.langs = [l for l in cfg["langs"] if l] or ["uk"]
        self.bias = float(cfg.get("lang_bias") or 1.0)
        self.foreign_min = float(cfg.get("lang_foreign_min") or 0.5)
        self.max_no_speech = float(cfg.get("max_no_speech") or 0.85)
        self.detector = None
        # Warm up and download the model on first run.
        mlx_whisper.transcribe(np.zeros(SR, dtype=np.float32), path_or_hf_repo=self.repo,
                               language=self.langs[0], verbose=None)
        apply_mlx_cache_limit()     # PB-463: right after the load (the warm-up decode loads the model)
        self._init_detector()

    def _init_detector(self) -> None:
        """Restricted language detection via mlx_whisper internals. Optional: falls back if the API differs."""
        try:
            import mlx.core as mx
            from mlx_whisper.audio import N_FRAMES, N_SAMPLES, log_mel_spectrogram, pad_or_trim
            from mlx_whisper.decoding import detect_language
            from mlx_whisper.transcribe import ModelHolder
            model = ModelHolder.get_model(self.repo, mx.float16)

            def detect(audio: np.ndarray) -> dict:
                mel = log_mel_spectrogram(audio, n_mels=model.dims.n_mels, padding=N_SAMPLES)
                mel = pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16)
                _, probs = detect_language(model, mel)
                if isinstance(probs, list):
                    probs = probs[0]
                return dict(probs)

            detect(np.zeros(SR, dtype=np.float32))
            self.detector = detect
            log("language detection: restricted to " + "+".join(self.langs))
        except Exception as e:  # noqa: BLE001
            self.detector = None
            log(f"restricted language detection unavailable ({e!r}); using whisper auto + check")

    def choose(self, audio: np.ndarray, allowed: list[str] | None = None, main: str | None = None,
               keep: str | None = None) -> tuple[str | None, str | None, str | None]:
        """PB-30 (D56): -> (language to decode with, language heard, foreign language the audio was detected in).
        One language: forced. Several: a language of the set is written as spoken; one outside the set is decoded in
        the main language (the most spoken so far) and reported as foreign. `keep` (default: main) is the language an
        unclear segment stays in: for a short one the channel's previous language."""
        allowed = allowed or self.langs
        if len(allowed) == 1:
            return allowed[0], allowed[0], None
        if self.detector is None:
            return (None if allowed is self.langs else allowed[0]), None, None
        probs = PERF.detector(self.detector)(audio)     # PB-344: counted
        base = main if main in allowed else allowed[0]
        keep = keep if keep in allowed else base
        best = max(allowed, key=lambda l: probs.get(l, 0.0))
        top = max(probs, key=probs.get) if probs else best
        if top not in allowed and probs.get(top, 0.0) >= self.foreign_min and probs[top] > probs.get(best, 0.0):
            if top == "ru" and base in CYRILLIC_LANGS:
                return base, None, None        # Ukrainian heard as ru: the main language (a Russian text is still caught)
            # be/bg with a Cyrillic main language: the source is kept, so the line is marked and the model translates it
            # or answers SAME (review round 6: Belarusian on a Ukrainian call went out as Ukrainian, unmarked)
            return base, None, top             # else the main language, even when it is English, and the source is kept
        # The main language wins unless another one is clearly likelier: short or noisy phrases stay in it.
        if best != keep and probs.get(best, 0.0) < self.bias * probs.get(keep, 0.0):
            return keep, None, None            # the bias overrode what the detector preferred: nothing was clearly heard
        return best, best, None

    def pick_language(self, audio: np.ndarray, allowed: list[str] | None = None) -> str | None:
        return self.choose(audio, allowed)[0]

    def transcribe(self, audio: np.ndarray, language: str | None, prompt: str | None) -> tuple[str, str]:
        return self.decode(audio, language, prompt)[:2]

    def decode(self, audio: np.ndarray, language: str | None, prompt: str | None, main: str | None = None,
               foreign: str | None = None, redo: bool = False) -> tuple[str, str, str | None]:
        """-> (text, language tag, language the line was translated from or None). `main` is the language a line
        that Whisper heard in another language is redone in (the most spoken one; default: first of the set).
        `redo`: this is already the one retry; what is still Russian or foreign after it is only marked."""
        main = main if main in self.langs else self.langs[0]
        t_dec = time.perf_counter()
        res = self.mlx_whisper.transcribe(
            audio, path_or_hf_repo=self.repo, language=language, initial_prompt=prompt or None,
            condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4),
            no_speech_threshold=0.6, logprob_threshold=-1.0, compression_ratio_threshold=2.4,
            verbose=None,
        )
        PERF.decoded(time.perf_counter() - t_dec, res.get("segments"))     # PB-344
        lang = res.get("language") or language or "?"
        if language is None and lang not in self.langs:
            # Auto picked something outside the allowed set (typical: Ukrainian heard as Russian
            # is fine, but "be", "pl", "pt" are not). Redo with the main language.
            PERF.add(language=1)
            return self.decode(audio, main, prompt, main, foreign or lang)
        parts = []
        low_conf = False
        lp_min = None               # PB-275: the lowest avg_logprob of the kept segments
        segs = res.get("segments", [])
        nsp_min = min((x.get("no_speech_prob", 0) for x in segs), default=None)   # PB-246: carried to the stop-phrase gate
        if segs and min(x.get("no_speech_prob", 0) for x in segs) > self.max_no_speech:
            return "", lang, None   # Whisper itself is sure there is no speech
        for s in segs:
            nsp, lp = s.get("no_speech_prob", 0), s.get("avg_logprob", 0)
            if nsp > 0.6 and lp < -0.8:
                continue
            if lp < -1.25 or s.get("compression_ratio", 0) > 2.4:
                continue   # low confidence or a repetition loop
            parts.append(s.get("text", "").strip())
            low_conf = low_conf or lp < LOW_CONF_LOGPROB
            lp_min = lp if lp_min is None else min(lp_min, lp)
        text = " ".join(p for p in parts if p).strip()
        lang = fix_lang_by_script(text, lang, self.langs)
        russian = "ru" not in self.langs and is_russian(text)
        if russian and not redo:
            PERF.add(script=1)
            return self.decode(audio, main, prompt, main, foreign or "ru", True)   # PB-30: Russian never: one retry in the main language
        if language != main and not redo and (lang not in self.langs or (lang == "en" and NOT_ENGLISH.search(text))):
            # 0.8.5 (owner): Ukrainian heard as another language came out as Polish ("Dostup do ... w Tobie jest"):
            # a line outside the allowed set, or "English" with letters English never has, is redone in the main one.
            PERF.add(**{"language" if lang not in self.langs else "script": 1})
            return self.decode(audio, main, prompt, main, foreign or lang, True)
        if not text:
            return text, lang, None
        if russian:
            foreign = foreign or "ru"
        elif not (foreign or script_mismatch(text, lang)):
            return Decoded((text, lang, None), low_conf, nsp_min, lp_min)
        if russian or foreign not in ("ru", None):
            # the line is meant to be in the language it was decoded in (the main one), whatever script Whisper wrote:
            # French or Belarusian heard with English dominant can come out in Ukrainian letters; it is tagged and
            # translated to English (review round 7: Belarusian went to Ukrainian). Clean Ukrainian heard as "ru" keeps
            # its own tag: it is a language of the set, kept as spoken.
            lang = language if language in self.langs else main
        # a line still in a foreign script after the redo stays as Whisper wrote it and is marked (translated_from,
        # "und" when the language is unknown); the background translation then writes it in the tagged language
        return Decoded((text, lang, foreign or "und"), low_conf, nsp_min, lp_min)


class FakeWhisper:
    """For tests without MLX: returns the segment duration as text."""

    def __init__(self, cfg: dict):
        self.langs = cfg["langs"]

    def pick_language(self, audio, allowed=None):
        return (allowed or self.langs)[0]

    def choose(self, audio, allowed=None, main=None, keep=None):
        lang = self.pick_language(audio, allowed)
        return lang, lang, None

    def decode(self, audio, language, prompt, main=None, foreign=None, redo=False):
        text, lang = self.transcribe(audio, language, prompt)
        return text, lang, None

    def transcribe(self, audio, language, prompt):
        import hashlib
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet"]
        h = hashlib.md5(audio.tobytes()).digest()
        return " ".join(words[b % 10] for b in h[:5]) + f" ({len(audio) / SR:.1f}s)", language or self.langs[0]


# --------------------------------------------------------------------------- Writer

@dataclass
class Line:
    channel: str
    t: float
    lang: str
    text: str
    written: bool = False
    created: float = field(default_factory=now)
    sid: str | None = None    # speaker cluster of a system-channel line ("S2"), None = no speaker tag
    translated_from: str | None = None   # PB-30: the language the speech was in when Whisper wrote it in another one
    seq: int = 0              # PB-30: stable id of the line in this call (the timing record and "translated" event carry it)
    row: str = ""             # the transcript row as written (set by Writer._write)
    row_occ: int = 0          # how many rows with the same text were written before this one: tells identical rows apart
    credit: tuple = (None, 0.0)   # PB-72: (language, seconds) the line adds to the call's language totals once written
    end: float | None = None  # wall time the speech of the line ended (speech_end); None = unknown (echo_check)


def tr_mark(src: str | None) -> str:
    """PB-30 (review round 6): the end of a row whose speech was in another language: ` (← fr)`, ` (← ?)` when the
    language is unknown. The row prefix stays as it was, so every reader of the row format keeps working; the tips
    window shows it as "translated from fr" and the tips engine strips it."""
    if not src:
        return ""
    return f" (← {'?' if src == 'und' else src})"


def hold_me_line(last_them_speech: float | None, line_t: float, window: float = 4.0) -> bool:
    """A mic line waits for a matching system line (echo check) only when the system channel
    had speech within `window` s before the line started or later. With nobody else talking
    there is nothing to echo, so the PM's line is written at once."""
    return last_them_speech is not None and last_them_speech >= line_t - window


def speech_end(seg: "Segment", cfg: dict) -> float:
    """When the speech of a segment ended: a segment also holds the silence that closed it."""
    return seg.t_end - min(float(cfg.get("end_silence", DEFAULTS["end_silence"])), seg.duration / 2)


# Echo of the other side in the microphone (speakers instead of headphones). QA live (0.36.1): the old rule compared
# letters (difflib, 0.6) and dropped "Yes. I will send the security questionnaire answers and the SOC 2 report by Friday"
# as an echo of the question before it. The rule now: a mic line is an echo only when it brings almost nothing new. When
# in doubt it stays: a doubled line is better than a lost promise.
# Words that always count as new unless the other side said the very same one: numbers, dates, yes and no, who does it.
_ECHO_CLASSES = {
    "num": """one|1|один|одна|одне|одну two|2|два|дві|двох three|3|три|трьох four|4|чотири|чотирьох five|5|пять|пяти six|6|шість|шести
        seven|7|сім|семи eight|8|вісім|восьми nine|9|девять|девяти ten|10|десять|десяти eleven|11|одинадцять twelve|12|дванадцять
        thirteen|13|тринадцять fourteen|14|чотирнадцять fifteen|15|пятнадцять sixteen|16|шістнадцять seventeen|17|сімнадцять
        eighteen|18|вісімнадцять nineteen|19|девятнадцять twenty|20|двадцять thirty|30|тридцять forty|40|сорок fifty|50|пятдесят
        sixty|60|шістдесят seventy|70|сімдесят eighty|80|вісімдесят ninety|90|девяносто hundred|сто|сотня thousand|тисяча|тисячі|тисяч
        million|мільйон|мільйони|мільйонів half|половина|половину first|перший|перша|перше|першого|першу second|другий|друга|друге|другого|другу
        third|третій|третя|третє|третього|третю четвертий|четверте|четвертого пятий|пяте|пятого|пятій шостий|шосте|шостого|шостій
        сьомий|сьоме|сьомого|сьомій восьмий|восьме|восьмого|восьмій девятий|девяте|девятого|девятій десятий|десяте|десятого|десятій
        одинадцятого|одинадцятій дванадцятого|дванадцятій twice|двічі""",
    "date": """monday|понеділок|понеділка tuesday|вівторок|вівторка wednesday|середа|середу|середи thursday|четвер|четверга
        friday|пятниця|пятницю|пятниці saturday|субота|суботу|суботи sunday|неділя|неділю|неділі
        january|січня|січень|січні february|лютого|лютий|лютому march|березня|березень|березні april|квітня|квітень|квітні
        may|травня|травень|травні june|червня|червень|червні july|липня|липень|липні august|серпня|серпень|серпні
        september|вересня|вересень|вересні october|жовтня|жовтень|жовтні november|листопада|листопад|листопаді
        december|грудня|грудень|грудні today|сьогодні tomorrow|завтра yesterday|вчора|учора tonight morning|зранку|вранці
        evening|ввечері|увечері|вечора noon|опівдні week|тиждень|тижні|тижня|тижнів month|місяць|місяця|місяці|місяців
        next|наступний|наступного|наступному|наступної|наступну now|зараз later|пізніше soon|скоро незабаром""",
    "yes": """yes|yeah|yep|так|ага|угу no|nope|ні not|не never|ніколи none ok|okay|окей sure agreed|agree|згоден|згодна|згодні
        deal|домовились|домовилися correct exactly|точно absolutely definitely|обовязково certainly|звісно|звичайно
        добре|гаразд cannot""",
    "who": """i|я we|ми me|мені|мене us|нам|нас my|мій|моя|моє|мої our|наш|наша|наше|наші will would shall promise|обіцяю
        можу можемо зможу зможемо зроблю зробимо буду будемо візьму беру""",
}
ECHO_KEY = {w: (kind, group.split("|")[0]) for kind, words in _ECHO_CLASSES.items()
            for group in words.split() for w in group.split("|")}
_ECHO_CONTRACTED = [(re.compile(a), b) for a, b in (
    (r"\bcan't\b", "can not"), (r"\bcannot\b", "can not"), (r"\bwon't\b", "will not"), (r"n't\b", " not"), (r"'ll\b", " will"),
    (r"'m\b", " am"), (r"'re\b", " are"), (r"'ve\b", " have"), (r"'d\b", " would"))]
# Ukrainian: the answer to "надішлеш?" is "надішлю", one letter away: a verb that turned from "you" to "I" or "we" is new
_ECHO_FIRST = re.compile(r"(?:ю|у|емо|ємо|имо|їмо)(?:ся|сь)?$")
_ECHO_PROMISE = re.compile(r"..(?:ю|жу|шу|чу|емо|ємо|имо|їмо)(?:ся|сь)?$")      # "надішлю", "перевіримо", without "я"
_ECHO_SECOND = re.compile(r"(?:еш|єш|иш|їш|ете|єте|ите|їте|іть|йте|ай|яй|и|ж)(?:ся|сь)?$")
_ECHO_IMPERATIVE = re.compile(r"(?:ити|іти|ати|яти|іть|йте|и|й)(?:ся|сь)?$")
ECHO_FUZZY = 0.75             # two spellings of one word, as Whisper mishears it ("licenses", "licences")
ECHO_ALIKE = 0.4              # ... and a word misheard as another one ("terms", "turn"); less alike is a new word
ECHO_OVERLAP = 0.5            # an echo is heard while the other side speaks: at least this share of a mic line of ...
ECHO_OVERLAP_WORDS = 7        # ... up to so many words (a longer one is seldom the other side's words again)
ECHO_SHORT = 5                # words: a shorter line that repeats a part of the other side's may be a confirmation
ECHO_DROPPED: dict = {}       # reason -> mic lines dropped as echo in this call (status.json, diagnostics)


def echo_words(text: str) -> list:
    """[(word, is a name)]: lower case, no punctuation, contractions opened. A name: a capital inside a sentence."""
    out, start = [], True
    for raw in re.sub(r"[\u2019\u02bc`]", "'", text).split():
        low = raw.lower()
        for rx, b in _ECHO_CONTRACTED:
            low = rx.sub(b, low)
        core = raw.strip("\"'«»()[]")
        name = not start and core[:1].isupper()
        parts = [w for w in (re.sub(r"[^\w]", "", x) for x in re.split(r"[\s\-]+", low)) if w]
        out += [(w, name and w not in ECHO_KEY) for w in parts]
        if parts:
            start = raw.rstrip("\"'»)")[-1:] in ".?!…"
    return out


def _echo_turned(mine: str, theirs: str) -> bool:
    """"надішлеш" -> "надішлю", "оновіть" -> "оновлю": the person speaking took it on."""
    return (mine != theirs and len(mine) >= 4 and mine[:3] == theirs[:3] and bool(_ECHO_FIRST.search(mine))
            and bool(_ECHO_SECOND.search(theirs) or _ECHO_IMPERATIVE.search(theirs)))


def _echo_new(w: str, name: bool) -> str:
    """Why a word the other side did not say keeps the line at once: a number, a date, a name, yes or no, who does it."""
    if w in ECHO_KEY:
        return "new " + ECHO_KEY[w][0]
    return "new num" if any(ch.isdigit() for ch in w) else "new name" if name else ""


@functools.lru_cache(maxsize=20000)
def _echo_ratio(a: str, b: str) -> float:
    """How alike two words are (difflib), each pair measured once: the only slow step of the check."""
    return difflib.SequenceMatcher(None, a, b).ratio()


def _echo_alike(a: str, b: str, least: float) -> bool:
    """_echo_ratio(a, b) >= least; most pairs are told apart by their lengths and letters, without measuring."""
    if a == b:
        return True
    both = len(a) + len(b)
    if 2 * min(len(a), len(b)) < least * both or 2 * sum(min(a.count(c), b.count(c)) for c in set(a)) < least * both:
        return False
    return _echo_ratio(a, b) >= least


@functools.lru_cache(maxsize=20000)
def _echo_same(mine: str, theirs: str) -> bool:
    """One word, maybe misheard. Numbers, dates, yes, no and who does it must be the very same word."""
    if mine == theirs:
        return True
    a, b = ECHO_KEY.get(mine), ECHO_KEY.get(theirs)
    if a or b:
        return a == b
    if min(len(mine), len(theirs)) < 4 or any(ch.isdigit() for ch in mine + theirs) or _echo_turned(mine, theirs):
        return False
    return _echo_alike(mine, theirs, ECHO_FUZZY)


@functools.lru_cache(maxsize=20000)
def _echo_glued(a: str, b: str, one: str) -> bool:
    """Two words on one side, one on the other: "web site", "question here" for "questionnaire"."""
    if len(one) <= 4 or a in ECHO_KEY or b in ECHO_KEY or one in ECHO_KEY or not _echo_alike(a + b, one, ECHO_FUZZY):
        return False
    return _echo_ratio(a + b, one) > max(_echo_ratio(a, one), _echo_ratio(b, one))   # "the invoice" is not one word misheard


def echo_check(me: Line, near: list, cfg: dict) -> tuple[bool, str, float]:
    """Is the mic line `me` an echo of the other side's lines `near`? -> (echo, why, share of its words already said).
    The words are matched in order over all the near lines together (one side may split a phrase the other joined). When
    the end of the lines is known, a word counts as already said only if it was said at the same moment: an echo is
    heard while the other side speaks, a reply comes after."""
    lag, pre = float(cfg.get("echo_lag", DEFAULTS["echo_lag"])), float(cfg.get("pre_roll", DEFAULTS["pre_roll"]))
    near = sorted(near, key=lambda x: x.t)
    timed = me.end is not None and all(x.end is not None for x in near)
    if timed:                                       # said wholly before or after the other side's line: not its echo
        near = [x for x in near if me.t + pre < x.end and x.t + pre < me.end]
    mine = echo_words(me.text)
    theirs = []                                     # (word, when, the line)
    for k, x in enumerate(near):
        ws = echo_words(x.text)
        theirs += [(w, x.t + (x.end - x.t) * i / len(ws) if timed else 0.0, k) for i, (w, _) in enumerate(ws)]
    n, m = len(mine), len(theirs)
    if not n or not m:
        return False, "nothing near", 0.0
    if timed and n <= ECHO_OVERLAP_WORDS:
        over, upto = 0.0, me.t + pre                # s of the mic line said while the other side spoke
        for x in near:
            over += max(0.0, min(me.end, x.end) - max(upto, x.t + pre))
            upto = max(upto, x.end)
        if over < ECHO_OVERLAP * (me.end - me.t - pre):     # the two clocks can differ: a reply may seem to start early
            return False, "not together", 0.0

    # what each word of mine may be, among the words said at the same moment: {(i, j): [(words, step), ...]}
    slack = lag + 0.2 * max(0, min(10, n) - 5)      # a long line is seldom said twice
    reach = [slack + 0.12 * min(8.0, x.end - x.t) if timed else 0.0 for x in near]
    hits: dict = {}
    found = set()
    lost, most = 0, int(n * float(cfg.get("echo_new_words", DEFAULTS["echo_new_words"])))
    for i in range(n):
        a, at = mine[i][0], me.t + (me.end - me.t) * i / n if timed else 0.0
        a2 = mine[i + 1][0] if i + 1 < n else None
        for j, (b, when, k) in enumerate(theirs):
            if timed and abs(at - when) > reach[k]:
                continue
            got = []
            if _echo_same(a, b):
                got.append((1, (1, 1)))
            if a2 is not None and _echo_glued(a, a2, b):
                got.append((2, (2, 1)))
                found.add(i + 1)
            if j + 1 < m and _echo_glued(b, theirs[j + 1][0], a):
                got.append((1, (1, 2)))
            if got:
                hits[(i, j)] = got
                found.add(i)
        if i not in found:                          # new whatever the order: most replies end here, after a few words
            why = _echo_new(*mine[i])
            lost += 1
            if why or lost > most:
                return False, why or "new words", round(1 - lost / n, 2)

    # best[i][c]: the most words of mine[i:] found in order from column c on; two words may be one glued ("web site").
    # Only the other side's words that match something are columns: the others never change the way through
    cols = sorted({j + d for i, j in hits for _, (_, dj) in hits[(i, j)] for d in range(dj)})
    at_col = {j: c for c, j in enumerate(cols)}
    row_hits: list = [{} for _ in range(n)]
    for (i, j), got in hits.items():
        row_hits[i][at_col[j]] = got
    w_ = len(cols)
    best = [[0] * (w_ + 1) for _ in range(n + 2)]
    step = [[(0, 1)] * w_ for _ in range(n)]
    for i in range(n - 1, -1, -1):
        row, below, mine_hits, way = best[i], best[i + 1], row_hits[i], step[i]
        for c in range(w_ - 1, -1, -1):
            top = row[c + 1]
            if below[c] > top:
                top, way[c] = below[c], (1, 0)
            for words, (di, dj) in mine_hits.get(c, ()):
                v = best[i + di][c + dj] + words
                if v > top:
                    top, way[c] = v, (di, dj)
            row[c] = top
    i = j = 0
    new, used = [], []
    while i < n and j < w_:
        di, dj = step[i][j]
        if di and dj:
            used += cols[j:j + dj]
        elif di:
            new.append(mine[i])
        i, j = i + di, j + dj
    new += mine[i:]
    share = round(best[0][0] / n, 2)
    for w, name in new:
        if _echo_new(w, name):
            return False, _echo_new(w, name), share
    if len(new) > most:
        return False, "new words", share
    said, taken = {x[0] for x in theirs}, set(used)
    skipped = {x[0] for k, x in enumerate(theirs) if k not in taken}
    for w, _ in new:
        if any(_echo_turned(w, x) for x in said):
            return False, "new who", share
        if len(w) >= 4 and not any(_echo_alike(w, x, ECHO_ALIKE) for x in skipped):
            return False, "new word", share         # it sounds like nothing the other side said: not a mishearing
    if any(ECHO_KEY.get(theirs[k][0], ("", ""))[1] == "not" for k in range(used[0], used[-1]) if k not in taken):
        return False, "new no", share               # "is not finished" -> "is finished"
    whole = {theirs[k][2] for k in used}
    part = len(used) < 0.8 * sum(1 for x in theirs if x[2] in whole)
    said_it = [w for w, _ in mine]
    if n < 3 and not any(said_it == [w for w, _, k in theirs if k == line] for line in range(len(near))):
        return False, "short", share                # "Yes." over "Yes, that works for us": nobody can tell, so it stays
    if part and n <= ECHO_SHORT and (not timed or any(ECHO_KEY.get(w, ("",))[0] in ("yes", "who") or _ECHO_PROMISE.search(w)
                                                      for w in said_it)):
        return False, "may be a confirmation", share        # "Yes, I will." over "Yes, I will send it"
    return True, "misheard" if new or share < 1 else "part" if part else "same", share


def _echo_each(me: Line, words: list, ends: list, n: int, near: list, cfg: dict) -> bool:
    """Is every sentence of the beginning words[:ends[-1]], on its own and at the moment it was said, an echo
    (echo_check)? "Our budget is $12,000. Got it. We want to start in March.": "Got it." is the owner's, so no."""
    pre = float(cfg.get("pre_roll", DEFAULTS["pre_roll"]))
    speech, at, done = me.end - me.t - pre, 0, 0
    for e in ends:
        k = len(echo_words(" ".join(words[at:e])))
        start, stop = me.t + pre + speech * done / n, me.t + pre + speech * (done + k) / n
        if not echo_check(Line(me.channel, start - pre, me.lang, " ".join(words[at:e]), end=stop), near, cfg)[0]:
            return False
        at, done = e, done + k
    return True


def echo_cut(me: Line, near: list, cfg: dict) -> tuple[str, float, int, str] | None:
    """PB-442: with no echo cancelling the mic hears the other side, and a reply less than end_silence after that echo
    ends is in the same segment: "Our budget for the pilot is $12,000. Okay, great." For a mic line that is not wholly
    an echo: is a beginning of whole sentences an echo (echo_check), heard from the moment the other side started? ->
    (the own words, when they start, words cut, why), the longest such beginning that ends with the last word of one of
    their lines and whose every sentence alone is an echo too (_echo_each: own words between two echoes stay), with no more words than their lines it repeats (a few short own
    words inside an echo sentence, "...$12,000, got it.", are not taken for mishearings); None
    keeps the line whole. Only timed lines, never all of it, never a beginning that is a part of their
    line said again ("part"). A beginning of less than 3 words is never cut: a short line said again as it ends ("On
    Monday?" -> "On Monday. That works.") looks the same in time as its echo, so in doubt the line stays whole."""
    lag, pre = float(cfg.get("echo_lag", DEFAULTS["echo_lag"])), float(cfg.get("pre_roll", DEFAULTS["pre_roll"]))
    if me.end is None or me.end - me.t <= pre or not near or any(x.end is None for x in near):
        return None
    if not any(abs(x.t - me.t) <= lag for x in near):
        return None                                 # an echo starts when the other side starts, a reply after it
    words = me.text.split()
    ends = [i + 1 for i, w in enumerate(words[:-1]) if w.rstrip("\"'»)")[-1:] in ".?!…"]
    n = len(echo_words(me.text))
    last = [ws[-1][0] for ws in (echo_words(x.text) for x in near) if ws]
    for k in reversed(ends):
        head, tail = " ".join(words[:k]), " ".join(words[k:])
        hw = echo_words(head)
        hn = len(hw)
        if hn < 3 or hn >= n or not any(_echo_same(hw[-1][0], w) for w in last):
            continue                                # it must end where they ended: "Got it." is not their words
        speech = me.end - me.t - pre                # the segment starts pre_roll before its speech
        split = me.t + pre + speech * hn / n
        echo, why, _ = echo_check(Line(me.channel, me.t, me.lang, head, end=split), near, cfg)
        if not echo or why == "part" or not _echo_each(me, words, [e for e in ends if e < k] + [k], n, near, cfg):
            continue
        said = [x for x in near if me.t + pre < x.end <= split + lag and x.t + pre < split]
        if hn > sum(len(echo_words(x.text)) for x in said):
            continue                                # a word misheard takes the place of theirs, an own word is added
        t = max(x.end for x in said)                # the echo ends with their speech: the reply comes after
        return tail, min(max(t, me.t), me.end), hn, why
    return None


def timing_record(line: Line, rec: dict) -> dict:
    """The line's timing record (latency analysis; the live engine pairs a row with it by time and channel), under the
    line's time as it is now, kept on the line. PB-442: a mic line cut in Writer.add has the time of its own words."""
    line.timing = {"t": hhmmss(line.t), "ch": line.channel, **rec}
    return line.timing


def retimed_record(line: Line) -> dict | None:
    """PB-442: a mic line cut while it was held, after its timing record was written: the same record under the row's
    time, appended just before the row event, so the live engine finds it for the row and takes the lines in time order
    (PB-440). None when there is no record yet or it has the row's time already."""
    rec = getattr(line, "timing", None)
    if rec is None or rec.get("t") == hhmmss(line.t):
        return None
    line.timing = {**rec, "t": hhmmss(line.t), "chars": len(line.text), "retimed_from": rec.get("t")}
    return line.timing


def count_echo_drop(why: str, share: float) -> None:
    """Count one mic line dropped as echo and log it: the reason and the score, never the text."""
    ECHO_DROPPED[why] = ECHO_DROPPED.get(why, 0) + 1
    log(f"echo: mic line dropped ({why}, {share:.2f} of its words said by the other side), "
        f"{sum(ECHO_DROPPED.values())} in this call")


def echo_summary() -> str:
    by = ", ".join(f"{k} {v}" for k, v in sorted(ECHO_DROPPED.items()))
    return f"echo: mic lines dropped in this call: {sum(ECHO_DROPPED.values())}" + (f" ({by})" if by else "")


class Writer:
    def __init__(self, path: Path, cfg: dict, header: str, them_speech=None):
        self.path = path
        self.cfg = cfg
        self.them_speech = them_speech or (lambda: None)   # wall time of the last system speech frame
        self.lock = threading.Lock()
        self.recent_them: list[Line] = []
        self.held_me: list[Line] = []
        self.held_them: list[Line] = []   # PB-440: call-side lines waiting behind an earlier mic line still held
        self.lines = 0
        self.last_line_at = None
        self.first_line: dict[str, float] = {}      # PB-245: channel -> wall time of its first written line (logged once)
        self.replaced: list[tuple[str, int, str]] = []   # PB-30: (row as written, its occurrence among identical rows, row after translation), applied in close()
        self.written_rows: dict[str, int] = {}           # row text -> how many were appended
        self.closed = False
        self.on_row = None          # PB-30: called with a line just before its row is appended (publishes the row's seq)
        self.on_written = None      # PB-72: called with a line after its row is appended (an echo dropped here never is)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(header)

    def _near(self, them: Line, me: Line) -> bool:
        return abs(them.t - me.t) <= float(self.cfg["echo_window"]) or (
            them.end is not None and me.end is not None and them.t < me.end and me.t < them.end)

    def _echo(self, me: Line) -> bool:
        """Is this mic line an echo of the other side's lines heard so far, written or still waiting (echo_check)? A drop is counted."""
        near = [t for t in self.recent_them if self._near(t, me)]
        if not near:
            return False
        echo, why, share = echo_check(me, near, self.cfg)
        if echo:
            count_echo_drop(why, share)
        else:
            self._cut(me, near)
        return echo

    def _cut(self, me: Line, near: list, text: str | None = None) -> bool:
        """PB-442: a mic line not yet written that begins with an echo keeps only its own words, at the time they start
        (echo_cut); _release then writes it by that time. `text`: a new text of a line already cut (a translation)."""
        was = getattr(me, "echo_from", None)        # (time, text) as decoded, before a cut
        src = me if text is None else Line(me.channel, was[0], me.lang, text, end=me.end)
        cut = echo_cut(src, near, self.cfg)
        if cut is None:
            return False
        tail, t, hn, why = cut
        n = len(echo_words(src.text))
        if was is None:
            me.echo_from = (me.t, me.text)
        me.text, me.t = tail, t
        log(f"echo: mic line cut ({why}, its first {hn} of {n} words were an echo)")
        return True

    def add(self, line: Line) -> None:
        with self.lock:
            if line.channel == "them":
                self.held_them.append(line)     # PB-440: written by _release, at once unless an earlier mic line waits
                self.recent_them.append(line)
                self.recent_them = [l for l in self.recent_them if line.t - l.t <= 30]
                # Remove held mic lines that are an echo of this system line (with the ones just before it).
                self.held_me = [m for m in self.held_me if not (self._near(line, m) and self._echo(m))]
            else:
                if self._echo(line):
                    return  # echo of something already written
                self.held_me.append(line)
            self._release()

    def tick(self) -> None:
        with self.lock:
            self._release()

    def marker(self, text: str) -> None:
        """A service line in the transcript, e.g. mic muted / unmuted."""
        with self.lock:
            self._release(force=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"--- {text} {hhmmss(now())} ---\n")

    def _release(self, force: bool = False) -> None:
        keep = []
        last_them = self.them_speech()
        win = float(self.cfg.get("mic_hold_window", 4.0))
        # PB-440: the held lines of both sides in time order. A call-side line never waits for itself, only behind an
        # earlier mic line that is still held, so a line that arrives while an earlier mic line waits is written in
        # time order (a quick answer stays below the question); the file is only appended to, readers that follow it by
        # offset never see a row move.
        for m in sorted(self.held_me + self.held_them, key=lambda x: x.t):
            # Once one line is kept, the later ones wait too, so the order stays by time.
            if not keep and (m.channel == "them" or force or now() - m.created >= self.cfg["mic_hold"]
                             or not hold_me_line(last_them, m.t, win)):
                self._write(m)
            else:
                keep.append(m)
        self.held_me = [m for m in keep if m.channel != "them"]
        self.held_them = [m for m in keep if m.channel == "them"]

    def _row(self, line: Line) -> str:
        label = self.cfg["me_label"] if line.channel == "me" else self.cfg["them_label"]
        if line.channel == "them" and line.sid:
            label += f" [{line.sid}]"
        return f"[{hhmmss(line.t)}] {label} ({line.lang}): {line.text}{tr_mark(line.translated_from)}"

    def replace(self, line: Line, text: str, announce=None, lang: str | None = None, credit=None) -> str | None:
        """PB-30: a background translation replaces the line text. A line still held is changed in memory; a written
        one is rewritten in close(), so a reader that follows the file by offset never sees an earlier row change.
        -> None when the writer is closed; else the row as it was written ("" when the line is still held), read
        under the lock, so the caller knows whether the live readers already show the line. `announce(old)` runs under
        the lock for a written row: its live event is in the timing file before close() can rewrite the row."""
        with self.lock:
            if self.closed:
                return None
            old = line.row
            was = getattr(line, "echo_from", None)
            if was is not None:                     # PB-442: the new text is of the whole segment, the echo included
                probe = Line(line.channel, was[0], line.lang, "", end=line.end)
                near = [t for t in self.recent_them if self._near(t, probe)]
                if old or not self._cut(line, near, " ".join(text.split())):
                    log("echo: a new text of a cut mic line is not applied, the own words stay as heard")
                    return old
            else:
                line.text = " ".join(text.split())  # a row is one line; a break would leave an untagged tail
            if lang:                                # PB-267: decoded again in the language now allowed
                line.lang, line.translated_from = lang, None
                if credit is not None and not old:
                    line.credit = credit            # still held: counted in the new language when written
            if old:
                self.replaced.append((old, line.row_occ, self._row(line)))
                if announce is not None:
                    announce(old)
            return old

    def _rewrite(self) -> None:
        """Apply the translations to the file (atomic); a row that is no longer there is left alone."""
        if not self.replaced:
            return
        todo = {(old, occ): new for old, occ, new in self.replaced}
        seen: dict[str, int] = {}
        out = []
        for raw in self.path.read_text(encoding="utf-8").split("\n"):
            k = seen.get(raw, 0)       # the k-th identical row is the k-th one written: a translation targets that one
            seen[raw] = k + 1
            out.append(todo.pop((raw, k), raw))
        tmp = self.path.with_name(self.path.name + ".tr.tmp")
        tmp.write_text("\n".join(out), encoding="utf-8")
        os.replace(tmp, self.path)

    def _write(self, line: Line) -> None:
        line.row = self._row(line)
        line.row_occ = self.written_rows.get(line.row, 0)
        self.written_rows[line.row] = line.row_occ + 1
        if self.on_row is not None:
            try:
                self.on_row(line)
            except Exception as e:  # noqa: BLE001
                log(f"translate: row event failed ({e!r})")
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line.row + "\n")
            f.flush()
            os.fsync(f.fileno())
        if self.on_written is not None:
            try:
                self.on_written(line)
            except Exception as e:  # noqa: BLE001
                log(f"call languages: count failed ({e!r})")
        self.lines += 1
        self.last_line_at = now()
        if line.channel not in self.first_line:
            self.first_line[line.channel] = self.last_line_at
            log(f"transcript {line.channel}: first line written at {hhmmss(self.last_line_at)} "
                f"({self.last_line_at - line.t:.1f} s after it started)")

    def close(self, footer: str) -> None:
        with self.lock:
            self._release(force=True)
            try:
                self._rewrite()
            except OSError as e:
                log(f"translate: rewrite failed ({e!r}); the marked lines stay")
            self.closed = True
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(footer)


# --------------------------------------------------------------------------- PB-262: the tail after End call
# End call ends the call at once: what is still to transcribe (the tail) goes to a spool under the app's state/tails/
# (voice audio: never next to the transcript, the call folder can be synced), the call slot is freed (status stopped +
# finishing), and the same process transcribes the tail afterwards. A live call of another recorder comes first: the
# tail releases its speech model and waits, so one Whisper model is in memory at a time. A quit or a crash leaves the
# spool; the next launch finishes it (--finish-tails). The record <key>.json says how far it is: counts, the transcript
# path and the call settings the finisher needs (model, languages, labels, the Whisper prompt); no transcript text, no
# audio. Done records older than a week are pruned at the next saved moment.
# "stopping" (review r1): the next call's recorder still transcribes with its model until its own saved moment
TAIL_LIVE_STATES = ("loading_model", "recording", "standby", "stopping")


class TailKeep(RuntimeError):
    """The tail stops with its spool kept for the next launch (the segment in hand included)."""


class TailWriteError(TailKeep):
    """The transcript cannot be written now (locked, read-only, its drive gone): no segment is dropped."""


class TailMissing(TailKeep):
    """The transcript left in the middle of the finish (deleted, moved, its drive gone): nothing is written, and
    `tail_where` decides what happens to the rest, as at the start."""


class TailModelError(TailKeep):
    """The speech model of a tail could not load: the segment stays in the spool for the next launch."""
TAIL_CFG_KEYS = ("model", "langs", "me_lang", "me_langs", "me_label", "them_label", "ui_lang", "prompt", "echo_window",
                 "echo_new_words", "echo_lag", "pre_roll", "end_silence", "mic_hold", "mic_hold_window",
                 "lang_warmup_s", "lang_bias", "lang_foreign_min",
                 "max_no_speech", "slug")


def _pid_alive(pid) -> bool:
    """Does process `pid` exist? Never signals it (on Windows os.kill(pid, 0) terminates the process)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            return not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)                     # POSIX only (Windows took the branch above): a check, no signal sent
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def tail_key(out: Path) -> str:
    import hashlib
    return hashlib.sha1(str(out).encode("utf-8")).hexdigest()[:16]


def _read_json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class TailSpool:
    """The tail of one call: one .npz per segment in state/tails/<key>/ (deleted once its line is written) and the
    record state/tails/<key>.json (state finishing | paused | done, pending, lines, model, pid, file)."""

    def __init__(self, root: Path, out: Path, key: str | None = None):
        self.key = key or tail_key(out)
        self.out = out
        self.dir = root / self.key
        self.record = root / f"{self.key}.json"
        self._n = 0
        self._lock = threading.Lock()

    def put(self, seg: "Segment") -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._n += 1
            p = self.dir / f"{self._n:05d}.npz"
        meta = json.dumps({"channel": seg.channel, "t_start": seg.t_start, "t_end": seg.t_end,
                           "voiced_s": seg.voiced_s, "voiced_rms": seg.voiced_rms})
        tmp = p.with_suffix(".tmp.npz")
        np.savez(tmp, audio=np.asarray(seg.audio, dtype=np.float32), meta=np.array(meta))
        os.replace(tmp, p)
        return p

    def done(self, p: Path) -> None:
        try:
            p.unlink()
        except FileNotFoundError:
            pass

    def pending(self) -> list:
        return sorted(x for x in self.dir.glob("*.npz") if not x.name.endswith(".tmp.npz")) if self.dir.exists() else []

    @staticmethod
    def load(p: Path) -> "Segment":
        with np.load(p, allow_pickle=False) as z:
            m = json.loads(str(z["meta"]))
            return Segment(m["channel"], float(m["t_start"]), float(m["t_end"]), z["audio"].astype(np.float32),
                           float(m.get("voiced_s", -1.0)), float(m.get("voiced_rms", -1.0)))

    def write(self, **fields) -> None:
        with self._lock:
            d = _read_json(self.record)
            d.update(fields, file=str(self.out), updated=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
            write_json_atomic(self.record, d)

    def finish(self, lines: int | None = None) -> None:
        import shutil
        for p in self.pending():
            log(f"tail: {p.name} left unprocessed")
        shutil.rmtree(self.dir, ignore_errors=True)
        self.write(state="done", pending=0, model=False, **({"lines": lines} if lines is not None else {}))


class TailInflight:
    """The segment the transcription worker holds at End call: spooled too, and its spool entry goes once it is done."""

    def __init__(self):
        self.lock = threading.Lock()
        self.seg = None
        self.path: Path | None = None
        self.spool: TailSpool | None = None

    def take(self, seg) -> None:
        with self.lock:
            self.seg, self.path = seg, None

    def spool_it(self, spool: TailSpool) -> bool:
        with self.lock:
            if self.seg is None:
                return False
            self.spool, self.path = spool, spool.put(self.seg)
            return True

    def finish(self, spool: TailSpool | None = None) -> None:
        with self.lock:
            sp, p = spool or self.spool, self.path
            self.seg, self.path = None, None
        if sp is not None and p is not None:
            sp.done(p)


def _silence(a: float, b: float, spans) -> float:
    """Seconds of [a, b] that no span (t_start, t_end) covers."""
    if b <= a:
        return 0.0
    covered, edge = 0.0, a
    for s, e in sorted((max(a, s), min(b, e)) for s, e in spans if e > a and s < b):
        if e > edge:
            covered += e - max(s, edge)
            edge = e
    return (b - a) - covered


def merge_waiting(seg: "Segment", q, max_s: float, gap_s: float, heard=(), cut_at: float | None = None
                  ) -> "tuple[Segment, int]":
    """PB-263: the waiting phrases of `seg`'s side become one longer chunk (one Whisper call instead of several: each
    call costs about one 30 s window whatever its length). Fix round 2: taken from anywhere in the queue, so phrases of
    both sides in turn (or the call heard on the mic too) still merge; the other side's segments stay where they are,
    in order. The gap between two phrases counts only the silence of the whole call: the other side's speech in it
    (waiting, or in `heard`: decoded lately) is a turn, not a pause. Up to max_s of audio; a phrase starting at or after
    `cut_at` is not taken (the other side's last merged run ended there). -> (segment, how many more were taken from
    the queue: the caller marks them done)."""
    parts = [seg]
    total = seg.duration
    with q.mutex:
        dq = q.queue
        other = [(s.t_start, s.t_end) for s in dq if s.channel != seg.channel]
        other += [(s, e) for ch, s, e in heard if ch != seg.channel]
        taken = set()
        for nxt in dq:
            if nxt.channel != seg.channel:
                continue
            if ((cut_at is not None and nxt.t_start >= cut_at) or total + nxt.duration > max_s
                    or _silence(parts[-1].t_end, nxt.t_start, other) > gap_s):
                break                     # this side's order is kept: a phrase is never skipped for a later one
            parts.append(nxt)
            taken.add(id(nxt))
            total += nxt.duration
        if taken:
            rest = [s for s in dq if id(s) not in taken]
            dq.clear()
            dq.extend(rest)
    if len(parts) == 1:
        return seg, 0
    chunks = []
    for i, p in enumerate(parts):
        if i:
            gap = max(0.0, min(0.5, p.t_start - parts[i - 1].t_end))     # a short real pause between the phrases
            chunks.append(np.zeros(int(gap * SR), dtype=np.float32))
        chunks.append(p.audio)
    known = all(p.voiced_s >= 0 for p in parts)
    rms = -1.0
    if known and all(p.voiced_rms >= 0 for p in parts):
        w = sum(p.voiced_s for p in parts) or 1.0
        rms = float(np.sqrt(sum(p.voiced_rms ** 2 * p.voiced_s for p in parts) / w))
    merged = Segment(seg.channel, parts[0].t_start, parts[-1].t_end, np.concatenate(chunks),
                     voiced_s=sum(p.voiced_s for p in parts) if known else -1.0, voiced_rms=rms)
    merged.phrases_s = total          # the phrases' own audio, without the pauses glued between them (the call meter)
    return merged, len(parts) - 1


def queue_audio_s(q) -> float:
    """W4 (decision 05.12): seconds of speech waiting to be transcribed, for the panel's "the transcript is N s behind".
    Reads the queue under its own lock and never takes from it; 0.0 for anything that is not a queue of segments."""
    try:
        with q.mutex:
            return round(sum(float(getattr(x, "duration", 0.0)) for x in q.queue), 1)
    except (AttributeError, TypeError):
        return 0.0


def next_segment(seg: "Segment", q, backlog: "ASR.Backlog | None") -> "tuple[Segment, int]":
    """PB-263: what the worker decodes next: `seg` itself, or with longer chunks on, the merged waiting run. The
    switch follows the queue here (rules/asr.yaml > backlog), never the model (owner rule W3)."""
    if backlog is None:
        return seg, 0
    waiting = q.qsize()
    ev = backlog.observe(waiting)
    if ev == "on":
        log(f"transcription behind ({waiting} segments waiting): longer chunks on")
    elif ev == "off":
        log("transcription caught up: longer chunks off")
    extra = 0
    if backlog.on:
        end = backlog.run_end.get("me" if seg.channel == "them" else "them")
        seg, extra = merge_waiting(seg, q, float(backlog.r["merge_max_s"]), float(backlog.r["merge_gap_s"]),
                                   backlog.heard, end if end is not None and end > seg.t_start else None)
    backlog.note(seg.channel, seg.t_start, seg.t_end, extra > 0)
    return seg, extra


def meter_add(meter: dict, audio_s: float, decode_s: float, parts: int) -> None:
    """PB-263 fix round 2: this call's speed counts every decode. A merged chunk of n phrases costs about what one
    phrase costs (one 30 s window), so its time counts n times: the speed stays that of the live shape, the model
    never looks faster than it is, and a Mac that is behind still gathers call_min_audio_s."""
    meter["audio_s"] = float(meter.get("audio_s") or 0) + audio_s
    meter["decode_s"] = float(meter.get("decode_s") or 0) + decode_s * max(1, int(parts))


def tail_other_live(state_dir: Path, me: int) -> bool:
    """A call of another recorder is live (it owns status.json now), or the tail of a later call holds its speech
    model: the tail yields to it, so one model is in memory at a time."""
    st = _read_json(state_dir / "status.json")
    pid = st.get("pid")
    if st.get("state") in TAIL_LIVE_STATES and pid not in (None, me) and _pid_alive(pid):
        return True
    return asr_busy(state_dir, me)


def asr_busy(state_dir: Path, me: int) -> bool:
    """A tail of another recorder still holds a speech model (its record says model and its process lives)."""
    root = state_dir / "tails"
    for r in root.glob("*.json") if root.exists() else []:
        d = _read_json(r)
        if d.get("model") and d.get("state") != "done" and d.get("pid") not in (None, me) and _pid_alive(d.get("pid")):
            return True
    return False


def wait_asr_free(state_dir: Path, me: int, timeout: float = 30.0, sleep=time.sleep) -> bool:
    """Before a live call loads its model: a running tail releases its own first (it sees this call's status)."""
    end = time.monotonic() + timeout
    while asr_busy(state_dir, me):
        if time.monotonic() > end:
            log(f"tail: an earlier call still holds its speech model after {timeout:.0f} s, loading anyway")
            return False
        sleep(0.25)
    return True


def tail_begin(state_dir: Path, control_dir: Path, out: Path, segq, inflight, status: dict, put_status, cfg: dict,
               pid: int):
    """The saved moment of End call: the segments still queued (and the one in hand) go to the spool, the record says
    finishing, the status says stopped + finishing, and the call slot files go, so the app ends the call now and the
    next call can start. -> (spool, [(spool path, segment)] to transcribe in order)."""
    spool = TailSpool(state_dir / "tails", out)
    for r in (state_dir / "tails").glob("*.json") if (state_dir / "tails").exists() else []:
        try:
            if _read_json(r).get("state") == "done" and time.time() - r.stat().st_mtime > 7 * 86400:
                r.unlink()
        except OSError:
            pass
    items = []
    if inflight is not None:
        inflight.spool_it(spool)
    while True:
        try:
            seg = segq.get_nowait()
        except queue.Empty:
            break
        items.append((spool.put(seg), seg))
        segq.task_done()
    n = len(spool.pending())
    spool.write(state="finishing", pending=n, model=True, pid=pid, lines=int(status.get("lines") or 0),
                slug=cfg.get("slug"), cfg={k: cfg[k] for k in TAIL_CFG_KEYS if k in cfg})
    status.update(state="stopped", finishing=True, tail=spool.key, tail_pending=n,
                  saved_at=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    put_status()
    for f in (control_dir / "active.json", control_dir / "stop", control_dir / "prompter", control_dir / "mic_muted",
              state_dir / "pid", state_dir / "launching"):
        try:
            f.unlink()
        except FileNotFoundError:
            pass
    log(f"tail: call saved, {n} segment(s) left to transcribe in the background")
    return spool, items


class TailRun:
    """Transcribes the spooled tail in order with `handle`. Before each segment it yields to a live call: `live()` ->
    `release()` the model, record paused, wait until the call is over, `reload()`. `abort` (quit) stops it with the
    rest kept in the spool. -> True when all was done."""

    def __init__(self, spool: TailSpool, handle, live, release, reload, abort: threading.Event, poll_s: float = 1.0,
                 sleep=time.sleep):
        self.spool, self.handle, self.live, self.release, self.reload = spool, handle, live, release, reload
        self.abort, self.poll_s, self.sleep = abort, poll_s, sleep
        self.paused_s = 0.0

    def _yield(self) -> None:
        log("tail: a new call is live, the background transcription pauses and frees its speech model")
        self.release()
        self.spool.write(state="paused", model=False)
        t0 = time.monotonic()
        while self.live() and not self.abort.is_set():
            self.sleep(self.poll_s)
        self.paused_s += time.monotonic() - t0
        if self.abort.is_set():
            return
        self.reload()
        self.spool.write(state="finishing", model=True)
        log(f"tail: resumed after {self.paused_s:.0f} s")

    def run(self, items) -> bool:
        left = len(items)
        for p, seg in items:
            if self.abort.is_set():
                return False
            if self.live():
                self._yield()
                if self.abort.is_set():
                    return False
            try:
                self.handle(seg)
            except TailModelError as e:
                log(f"tail: speech model not loaded ({e!r}), {left} segment(s) kept for the next launch")
                return False
            except TailKeep as e:
                log(f"tail: stopped ({type(e).__name__}), {left} segment(s) kept")
                return False
            except Exception as e:  # noqa: BLE001
                log(f"tail: transcribe error: {e!r}")
            self.spool.done(p)
            left -= 1
            self.spool.write(pending=left)
        return True


def _last_seq(out: Path) -> int:
    best = 0
    try:
        with open(call_layout.sidecar_of(out, ".timing.jsonl"), encoding="utf-8") as f:
            for raw in f:
                try:
                    best = max(best, int(json.loads(raw).get("seq") or 0))
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
    return best


def finish_tails(state_dir: Path, whisper_factory=None, live=None, abort: threading.Event | None = None) -> int:
    """At launch: the spool a quit or a crash left (its recorder is gone) is transcribed into its transcript, then the
    footer goes in. One model at a time, yielding to a live call like the in-call tail. -> how many calls finished."""
    root = state_dir / "tails"
    done = 0
    abort = abort or threading.Event()
    me = os.getpid()
    live = live or (lambda: tail_other_live(state_dir, me))
    for r in sorted(root.glob("*.json")) if root.exists() else []:
        d = _read_json(r)
        if d.get("state") == "done" or _pid_alive(d.get("pid")) or not d.get("file"):
            continue
        out = Path(d["file"])
        spool = TailSpool(root, out, key=r.stem)
        paths = spool.pending()
        where, moved = tail_where(state_dir.parent, out)
        if where == "moved":
            log("tail: the transcript of a left tail was moved, finishing it there")
            out = spool.out = moved
        elif where == "away":
            log("tail: the project folder of a left tail is not reachable, its spool is kept for the next launch")
            continue
        elif where == "deleted":
            log("tail: the transcript of a left tail was deleted, its spool is dropped")
            spool.finish()
            continue
        cfg = dict(DEFAULTS)
        cfg.update(d.get("cfg") or {})
        UI["lang"] = "en" if str(cfg.get("ui_lang") or "").lower().startswith("en") else "uk"
        spool.write(state="finishing", pid=me, model=True, pending=len(paths))
        log(f"tail: finishing {len(paths)} segment(s) a quit left")
        holder = {"w": None}

        def get_w():
            if holder["w"] is None:
                wait_asr_free(state_dir, me)
                try:
                    holder["w"] = (whisper_factory or new_whisper)(cfg)
                except Exception as e:  # noqa: BLE001
                    raise TailModelError(repr(e)) from e
            return holder["w"]

        def keep(why: str) -> None:
            """This call's spool stays for a later launch; the finisher goes on with the next call."""
            log(f"tail: {why}, its spool is kept for the next launch")
            spool.write(state="finishing", model=False, pid=0)

        try:
            if not os.access(out, os.W_OK):
                raise PermissionError(str(out))
            writer = Writer(out, cfg, "")
        except OSError:
            keep("the transcript of a left tail cannot be written now")
            continue                        # one locked transcript never holds the others
        seq = itertools.count(_last_seq(out) + 1)
        stop = {"why": None}
        lang_share = LangShare(cfg["langs"], float(cfg.get("lang_warmup_s", 60.0)))
        last_lang = {"me": cfg["me_lang"] if cfg.get("me_lang") not in (None, "auto") else cfg["langs"][0],
                     "them": cfg["langs"][0]}
        prompt = cfg.get("prompt")
        words = set(re.findall(r"\w+", (prompt or "").lower()))

        def handle(seg):
            res = asr_segment(get_w(), seg, cfg, lang_share, last_lang, prompt, words)
            if res is None:
                return
            text, lang, tr_from = res
            last_lang[seg.channel] = lang
            if not out.exists():            # gone meanwhile: an append would bring the call back
                stop["why"] = "missing"
                raise TailMissing(str(out))
            try:
                # in the finisher a mic line is never held (no system speech clock): it is written here, so a
                # segment marked done in the spool always has its row in the file
                writer.add(Line(seg.channel, seg.t_start, lang, apply_dictionary(text, DICT_RULES),
                                translated_from=tr_from, seq=next(seq), end=speech_end(seg, cfg)))
            except OSError as e:
                stop["why"] = "write"
                raise TailWriteError(repr(e)) from e

        def release():
            holder["w"] = None
            release_whisper()

        items = [(p, TailSpool.load(p)) for p in paths]
        ok = TailRun(spool, handle, live, release, lambda: None, abort).run(items)
        if stop["why"] == "missing" or (ok and not out.exists()):
            release()
            if tail_where(state_dir.parent, out)[0] == "deleted":
                log("tail: the call was deleted while its tail was finished, its spool is dropped")
                spool.finish()
            else:                           # moved or its drive went away: the next launch decides again
                keep("the transcript left in the middle of the finish")
            continue
        if stop["why"] == "write":
            release()
            keep("the transcript could not be written in the middle of the finish")
            continue
        try:
            body = out.read_text(encoding="utf-8", errors="replace")
            footer = "" if re.search(r"^--- (?:кінець запису|end of recording) ", body, re.M) else \
                f"\n--- {L('кінець запису', 'end of recording')} {hhmmss(now())} ---\n"
            writer.close(footer if ok else "")
        except OSError as e:                # locked, read-only or offline since the last row: the spool stays
            release()
            keep(f"the transcript could not be closed ({e!r})")
            continue
        if not ok:                          # a quit (abort) or a model that did not load: stop here
            spool.write(state="finishing", model=False, pid=0)
            break
        release()
        spool.finish(lines=int(d.get("lines") or 0) + writer.lines)
        done += 1
    return done


def _tail_roots(data: Path):
    """The project folders Pacenote knows (projects.json) and M2's workspace folders; None when it cannot be read."""
    try:
        reg = json.loads((data / "projects.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        reg = {"projects": []}
    except (OSError, ValueError):
        return None
    if not isinstance(reg, dict) or not isinstance(reg.get("projects"), list):
        return None
    roots = [Path(p["root"]) for p in reg["projects"] if isinstance(p, dict) and isinstance(p.get("root"), str) and p["root"]]
    ws = data / "workspace"
    roots += sorted(d for d in ws.iterdir() if d.is_dir()) if ws.is_dir() else []
    return roots


def tail_where(data: Path, out: Path):
    """Where a left tail's transcript is: ("here", out), ("moved", the new path), ("away", None) while its project
    folder is not reachable, or ("deleted", None). The finisher decides with it at the start and when the transcript
    leaves in the middle of the finish."""
    if out.exists():
        return "here", out
    moved = tail_moved_to(data, out)
    if moved is not None:
        return "moved", moved
    return ("away", None) if tail_folder_away(data, out) else ("deleted", None)


def _same_dir(a, b) -> bool:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(a)))) == os.path.normcase(os.path.normpath(os.path.abspath(str(b))))


def tail_moved_to(data: Path, out: Path):
    """The transcript of a left tail at its new place: the same file name in a known project's live/ (Change project
    moves the call folder whole; call_tail.record matches by name the same way). None when not found or not unique."""
    found = set()
    for r in _tail_roots(data) or []:
        live = r / "live"
        try:
            for c in (live / out.name, *(d / out.name for d in live.iterdir() if d.is_dir())):
                if c.is_file():
                    found.add(c)
        except OSError:
            continue
    return found.pop() if len(found) == 1 else None


def tail_folder_away(data: Path, out: Path) -> bool:
    """The transcript's project folder is not there, yet it is still a project of Pacenote (or projects.json cannot
    be read): its drive is offline or not mounted, so the audio waits. A folder that is there but has lost the call,
    or a project removed from Pacenote, means the call was deleted."""
    root = call_layout.live_folder(out).parent
    if root.exists():
        return False
    roots = _tail_roots(data)
    return roots is None or any(_same_dir(r, root) for r in roots)


def run_finish_tails(fake: bool = False) -> int:
    """`--finish-tails`: one finisher at a time (state/tails/finisher.pid); a quit stops it with the spool kept."""
    root = STATE / "tails"
    if not root.exists():
        return 0
    pid_file = root / "finisher.pid"
    try:
        if _pid_alive(int(pid_file.read_text(encoding="utf-8").strip())):
            return 0
    except (OSError, ValueError):
        pass
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    abort = threading.Event()
    for name in ("SIGTERM", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: abort.set())
    try:
        n = finish_tails(STATE, (lambda c: FakeWhisper(c)) if fake else None, abort=abort)
        log(f"tail: {n} call(s) finished at launch")
    finally:
        try:
            pid_file.unlink()
        except OSError:
            pass
    return 0


class FWWhisper(Whisper):
    """W4 step 3: the same Whisper on faster-whisper (Windows, rules/asr.yaml > windows). Only the model setup and the
    language detector differ; every decode rule is the parent's (whisper_fw.Shim speaks the mlx_whisper call)."""

    def __init__(self, cfg: dict):   # noqa: D401  (replaces the MLX setup only)
        import whisper_fw as FW
        r = ASR.rules_for()
        self.repo = cfg["model"]
        self.langs = [l for l in cfg["langs"] if l] or ["uk"]
        self.bias = float(cfg.get("lang_bias") or 1.0)
        self.foreign_min = float(cfg.get("lang_foreign_min") or 0.5)
        self.max_no_speech = float(cfg.get("max_no_speech") or 0.85)
        self.detector = None
        t0 = time.perf_counter()
        self.mlx_whisper = FW.Shim(FW.load_model(self.repo, ASR.hub_dir(), r.get("compute", "int8")))
        FW.warm(self.mlx_whisper, self.langs[0])
        log(f"faster-whisper {self.repo} ({r.get('compute', 'int8')}) ready in {time.perf_counter() - t0:.1f} s")
        global _FW_LIVE
        _FW_LIVE = self
        self._init_detector()

    def _init_detector(self) -> None:
        try:
            self.mlx_whisper.language_probs(np.zeros(SR, dtype=np.float32))
            self.detector = self.mlx_whisper.language_probs
            log("language detection: restricted to " + "+".join(self.langs) + " (faster-whisper)")
        except Exception as e:  # noqa: BLE001
            self.detector = None
            log(f"restricted language detection unavailable ({e!r}); using whisper auto + check")


_FW_LIVE: "FWWhisper | None" = None   # the loaded faster-whisper model, so release_whisper can free it


def new_whisper(cfg: dict) -> Whisper:
    """The speech backend of this platform (asr_choice.rules_for): MLX on the Mac, faster-whisper on Windows."""
    if ASR.rules_for().get("backend") == "faster-whisper":
        return FWWhisper(cfg)
    return Whisper(cfg)


def release_whisper() -> None:
    """Free the speech model's memory (mlx_whisper keeps it in ModelHolder); the next decode loads it again."""
    global _FW_LIVE
    if _FW_LIVE is not None:                 # W4: faster-whisper keeps it in the shim's model
        _FW_LIVE.mlx_whisper.model = None
        _FW_LIVE = None
    try:
        from mlx_whisper.transcribe import ModelHolder  # type: ignore
        ModelHolder.model = None
        ModelHolder.model_path = None
    except Exception:  # noqa: BLE001
        pass
    import gc
    gc.collect()
    try:
        import mlx.core as mx  # type: ignore
        (getattr(mx, "clear_cache", None) or mx.metal.clear_cache)()
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- PB-130: Continue call (resume_file)
RESUME_RX = re.compile(r"^--- (?:дзвінок продовжено|call continued) \d\d:\d\d:\d\d ---$")
HEADER_START_RX = re.compile(r"^- (?:Start|Початок): (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)$", re.M)


def resume_target(path, project_dir, suffix: str) -> tuple[Path | None, str]:
    """PB-130: the transcript a Continue call appends to, or (None, why). Only a call transcript of this request's
    project: inside <project_dir>/live/ after the symlinks are resolved, named <...><suffix>.md (no sidecar, nothing
    in .work/), starting with the transcript header."""
    try:
        p = Path(str(path or ""))
        if not p.is_absolute():
            return None, "not an absolute path"
        real = p.resolve(strict=True)
        live = (Path(project_dir) / "live").resolve()
    except (OSError, RuntimeError, ValueError):
        return None, "no such file"
    if live not in real.parents or not real.is_file():
        return None, "not in the project's live folder"
    name = real.name
    if (not name.endswith(f"{suffix}.md") or name.endswith((".named.md", ".notes.md")) or call_layout.WORK_DIR in real.parts
            or (suffix == "" and ".app." in name)):
        return None, "not a call transcript"
    try:
        with real.open("r", encoding="utf-8", errors="replace") as f:
            first = f.readline()
    except OSError:
        return None, "cannot be read"
    if not first.startswith("# Live transcript:"):
        return None, "no transcript header"
    return real, ""


def header_start(text: str) -> dt.datetime | None:
    """The call's original start from the transcript header (`- Start:` or `- Початок:`)."""
    m = HEADER_START_RX.search(text or "")
    try:
        return dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") if m else None
    except ValueError:
        return None


def timing_state(timing: Path) -> tuple[int, int]:
    """(the largest row seq, the number of `resumed` events) in the call's .timing.jsonl; (0, 0) without the file."""
    last, n = 0, 0
    try:
        raw = timing.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0, 0
    for ln in raw:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        if r.get("event") == "resumed":
            n += 1
        elif r.get("event") == "row" and isinstance(r.get("seq"), int):
            last = max(last, r["seq"])
    return last, n


def begin_resume(out: Path, timing: Path, at: float) -> dict:
    """PB-130: before the first status names the file, the resume marker goes into the transcript and a `resumed` event
    into .timing.jsonl, so a tips engine that finds the file also finds the marker. The recorder owns the count:
    n = the `resumed` events already there + 1. Returns {"n", "last_seq", "started"}."""
    last, done = timing_state(timing)
    n = done + 1
    try:    # part 1's window commands (pause, language, mic, SOS, go) were applied in part 1: part 2 reads after them
        inbox_from = call_layout.sidecar_of(out, ".inbox.jsonl").stat().st_size
    except OSError:
        inbox_from = 0
    text = out.read_text(encoding="utf-8", errors="replace")
    started = header_start(text)
    sep = "" if text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
    with open(out, "a", encoding="utf-8") as f:
        f.write(f"{sep}--- {L('дзвінок продовжено', 'call continued')} {hhmmss(at)} ---\n")
        f.flush()
        os.fsync(f.fileno())
    timing.parent.mkdir(parents=True, exist_ok=True)
    with open(timing, "a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "resumed", "n": n, "after_seq": last, "t": hhmmss(at)}) + "\n")
    return {"n": n, "last_seq": last, "started": started, "inbox_from": inbox_from}


def read_inbox(inbox: Path, pos: int) -> tuple[list[str], int]:
    """The complete lines the tips window appended to the inbox after byte `pos`, and the offset after them; a
    half-written last line waits for the next poll. ([], pos) when there is nothing new or no file."""
    try:
        size = inbox.stat().st_size
    except OSError:
        return [], pos
    if size <= pos:
        return [], pos
    with open(inbox, "rb") as f:
        f.seek(pos)
        chunk = f.read()
    cut = chunk.rfind(b"\n")
    if cut < 0:
        return [], pos
    return chunk[:cut].decode("utf-8", errors="replace").splitlines(), pos + cut + 1


def resumed_rows(publish, named: Path):
    """PB-130: the row hook of a continued part. The earlier parts' .named.md is removed just before the first new row,
    so the notes never read part 1 only (finalize writes it again over both parts when it has speakers); a part with
    no row keeps it, it still matches the transcript."""
    stale = [named]

    def on_row(line) -> None:
        if stale:
            try:
                stale.pop().unlink()
            except OSError:
                pass
        publish(line)
    return on_row


def prior_languages(transcript: Path) -> dict:
    """PB-130: the seconds per language part 1 saved, so the whole call's languages are kept after part 2."""
    try:
        d = json.loads(call_layout.recording_meta(transcript).read_text("utf-8"))
        return {str(k): float(v) for k, v in (d.get("languages") or {}).items() if isinstance(v, (int, float))}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


# --------------------------------------------------------------------------- Prep file parsers
# The skill writes these files during the call; a half-written or hand-edited file must never
# crash the recorder. The parsers coerce types and fill missing ids instead of raising.

def _as_list(data, key: str) -> list:
    """A list, or {"<key>": [...]} (also {"items": [...]}); anything else is an empty list."""
    if isinstance(data, dict):
        data = data.get(key, data.get("items"))
    return data if isinstance(data, list) else []


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _strs(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if x is not None and str(x).strip()]
    return [str(v).strip()] if str(v).strip() else []


def parse_cards(data) -> list[dict]:
    out = []
    for i, c in enumerate(_as_list(data, "cards")):
        if not isinstance(c, dict):
            continue
        trig = _strs(c.get("triggers"))
        if not trig and not _strs(c.get("words")):
            continue                            # 0.9.2: a card with only `words` still fires by meaning
        g = dict(c)
        g["id"] = _s(c.get("id")) or _s(c.get("gist"))[:30] or f"c{i + 1}"
        g["triggers"] = trig
        on = _s(c.get("on")).lower() or "any"
        g["on"] = on if on in ("me", "them", "any") else "any"
        for k in ("gist", "phrase", "note", "level"):
            if k in c:
                g[k] = _s(c.get(k))
        if "items" in c:
            g["items"] = _strs(c.get("items"))
        if "words" in c:                        # 0.9.2: one-word triggers moved here by `lt prep-check --fix`
            g["words"] = _strs(c.get("words"))
        try:
            g["cooldown_s"] = float(c.get("cooldown_s", 300))
        except (TypeError, ValueError):
            g["cooldown_s"] = 300.0
        out.append(g)
    return out


def parse_facts(data) -> list[dict]:
    out = []
    for i, f in enumerate(_as_list(data, "facts")):
        if not isinstance(f, dict):
            continue
        title, text = _s(f.get("title")), _s(f.get("text"))
        if not title and not text:
            continue
        g = dict(f)
        g.update(id=_s(f.get("id")) or f"f{i + 1}", title=title, text=text, keywords=_strs(f.get("keywords")))
        if "source" in f:
            g["source"] = _s(f.get("source"))
        out.append(g)
    return out


def parse_outline(data) -> list[dict]:
    out = []
    for i, x in enumerate(_as_list(data, "sections")):
        if not isinstance(x, dict) or not _s(x.get("title")):
            continue
        g = dict(x)
        g.update(id=_s(x.get("id")) or f"s{i + 1}", title=_s(x.get("title")),
                 keywords=_strs(x.get("keywords")), points=_strs(x.get("points")),
                 numbers=_strs(x.get("numbers"))[:6])
        out.append(g)
    return out


def parse_qa(v) -> list[dict]:
    """Per-slide Q&A: [{"q": "...", "a": "...", "keywords": [...]}]; entries without q, a or keywords are dropped."""
    out = []
    for e in v if isinstance(v, list) else []:
        if isinstance(e, dict) and _s(e.get("q")) and _s(e.get("a")) and _strs(e.get("keywords")):
            out.append({"q": _s(e.get("q")), "a": _s(e.get("a")), "keywords": _strs(e.get("keywords"))})
    return out


def parse_slides(data) -> list[dict]:
    out = []
    for i, x in enumerate(_as_list(data, "slides")):
        if not isinstance(x, dict) or not _s(x.get("title")):
            continue
        body = []
        for b in x.get("body") or []:
            if isinstance(b, dict) and _s(b.get("t")):
                k = _s(b.get("k")) or "p"
                body.append({"k": k if k in ("p", "s", "h", "c") else "p", "t": _s(b.get("t"))})
            elif isinstance(b, str) and b.strip():
                body.append({"k": "p", "t": b.strip()})
        who = _s(x.get("who")) or "me"
        try:
            sec = max(5, int(float(x.get("sec") or 60)))
        except (TypeError, ValueError):
            sec = 60
        out.append({"n": x.get("n", i + 1), "title": _s(x.get("title")),
                    "who": who if who in ("me", "shared", "other") else "other",
                    "speaker": _s(x.get("speaker")), "sec": sec, "body": body,
                    "numbers": _strs(x.get("numbers"))[:6],      # 2026-10-23: the figures of this slide, shown on the card
                    "qa": parse_qa(x.get("qa")),
                    # 0.8.5 (rules/presentation.yaml): optional, old files stay valid
                    "skip": x.get("skip") is True, "short": _s(x.get("short"))[:200], "edited": x.get("edited") is True})
    return out


# --------------------------------------------------------------------------- Instant cards

class Cards:
    """Pre-built tips ("battlecards") shown the moment a trigger phrase is transcribed, with no
    model in the loop. The skill writes <transcript stem>.cards.json during its prep:
      [{"id": "cr", "triggers": ["could you also", "можна ще", "re:\\bcan we add\\b"],
        "on": "them" | "me" | "any", "level": "red", "gist": "...", "phrase": "...",
        "items": [...], "note": "...", "cooldown_s": 300, "off": false}, ...]
    Triggers match the normalised line text (case-insensitive, plain substring, or a regex
    after "re:"). Each fired card is written to the tips file (kind "card") and to
    <stem>.cards-fired.jsonl, which read_delta.py reports to the skill as @@CARD lines."""

    def __init__(self, transcript: Path, tips: Path):
        self.path = call_layout.sidecar_of(transcript, ".cards.json")
        self.fired_path = call_layout.sidecar_of(transcript, ".cards-fired.jsonl")
        self.tips = tips
        self.mtime = None
        self.cards: list[dict] = []
        self.last: dict[str, float] = {}
        self.lock = threading.Lock()
        self.bad_mtime = None
        self.names: list[str] = []          # 0.9.2: the PM's name aliases (config name_aliases), for address cards
        self.sheet: "SheetLive | None" = None   # 0.10.0 (Meeting Sheet, phase 7): set by main()
        self.sheet_key = None
        self.file_cards: list[dict] = []
        self.last_ask = 0.0
        self.t0: float | None = None        # PB-252: the time of the call's first line (the best outcome card waits)

    def too_early(self, line: "Line") -> bool:
        """PB-252 (08.12: the best outcome card fired 4 minutes in and was gone at T-5): not in the first 10 minutes."""
        return self.t0 is not None and line.t - self.t0 < BEST_HOLD_S

    def _load(self) -> None:
        try:
            m = self.path.stat().st_mtime
        except OSError:
            m = None
        skey = self.sheet.key() if self.sheet is not None else None
        if m == self.mtime and skey == self.sheet_key:
            return
        file_cards = self.file_cards if m == self.mtime else []
        if m is not None and m != self.mtime:
            try:
                file_cards = parse_cards(json.loads(self.path.read_text(encoding="utf-8")))
            except Exception as e:  # noqa: BLE001
                # Keep the last good set; retry on the next check (the file may be half-written).
                if self.bad_mtime != m:
                    self.bad_mtime = m
                    log(f"cards: cannot read {self.path.name} ({e!r})")
                return
        self.file_cards, self.mtime, self.sheet_key = file_cards, m, skey
        # 0.10.0 (Meeting Sheet, phase 7): the sheet's cards first, the file's own cards without the derived copies
        self.cards = self.sheet.merge_cards(file_cards) if self.sheet is not None else file_cards
        if m is not None or skey is not None:
            log(f"cards: {len(self.cards)} loaded from {self.path.name}" + (" and the Meeting Sheet" if skey is not None else ""))

    def snapshot(self) -> list[dict]:
        with self.lock:
            try:
                self._load()
            except Exception:  # noqa: BLE001
                pass
            return list(self.cards)

    def is_address(self, c: dict) -> bool:
        """0.9.2 (audit 04.11, prompt.py ADDRESS_ANY): a card about the PM's turn ("Your turn: ...", triggered by the
        PM's name) is never shown by a trigger: the PM decides when to speak and has the speech card; an update asked
        by name is answered by the model with what is new. `"address": true`, or a trigger that holds a name alias."""
        if c.get("address") is True:
            return True
        names = [n.strip().lower() for n in self.names if n and len(n.strip()) >= 3]
        return any(n in str(t).lower() for t in c.get("triggers", []) for n in names)

    @staticmethod
    def _hit(trigger: str, low: str, plain: str) -> bool:
        t = str(trigger).strip()
        if not t:
            return False
        if t.startswith("re:"):
            try:
                return re.search(t[3:], low, re.I) is not None
            except re.error:
                return False
        # One short word (a first name, "країн" inside "Україні") fired half of all cards falsely
        # (review 2026-10-23): a trigger needs two words, or a digit, or a long distinctive word.
        words = norm(t).split()
        if len(words) == 1 and len(words[0]) < 8 and not re.search(r"\d", words[0]):
            return False
        return norm(t) in plain

    def check(self, line: "Line") -> None:
        with self.lock:
            self._load()
            if not self.cards:
                return
            low = line.text.lower()
            plain = " " + norm(line.text) + " "
            if self.t0 is None:
                self.t0 = line.t
            for c in self.cards:
                if c.get("off"):
                    continue
                on = c.get("on", "them")       # 2026-10-23: cards fire on the other side by default
                if on != "any" and on != line.channel:
                    continue
                if on == "them" and self.our_side(line):
                    continue                   # 0.9.7: a colleague on the call audio is not "them"
                cid = self.cid(c)
                if c.get("once") and cid in self.last:
                    continue                   # PB-252: a red line or a limit is one card per point a call
                if now() - self.last.get(cid, 0) < float(c.get("cooldown_s", 300)):
                    continue
                if c.get("best") and self.too_early(line):
                    continue                   # PB-252: the best outcome card waits for the end of the call
                hit = any(self._hit(t, low, plain) for t in c.get("triggers", []))
                if not hit and c.get("promise"):
                    # PB-252 review r1: a red line's topic counts only with a promise in the same clause, never in a
                    # negated clause or a question ("I can't promise a timeline" took the once-a-call point)
                    hit = any(PROMISE_CUE.search(cl) and self._topic_hit(c, cl) for cl in pm_clauses(line.text))
                elif not hit:
                    hit = self._topic_hit(c, line.text)
                if not hit and c.get("pm_rule"):    # PB-252: the value or the act the PM must not promise
                    hit = pm_rule_hit(c["pm_rule"], line.text)
                if not hit or not self.sheet_ok(c, cid, line):
                    continue
                self.last[cid] = now()
                if self.is_address(c):
                    self._held(c, cid, line, "address")
                    continue
                self._emit(c, cid, line)

    ASK_GAP_S = 90.0

    @staticmethod
    def _topic_hit(c: dict, text: str) -> bool:
        """A sheet card's content words (kw, kw_min of them) or one of its Sheet keywords (kw_any) in the text."""
        if c.get("kw") and kw_hits(c["kw"], text) >= int(c.get("kw_min", 2)):   # 0.10.0 (Meeting Sheet, phase 7)
            return True
        plain = " " + norm(text) + " "
        return any((" " + norm(k) + " ") in plain or kw_hits([k], text) >= 1   # PB-252: in the Sheet's own language
                   for k in c.get("kw_any") or [])

    def sheet_ok(self, c: dict, cid: str, line: "Line") -> bool:
        """0.10.0 (Meeting Sheet, phase 7): a red line warns only when the PM's line sounds like a promise (PB-252: in a
        clause that is not negated and not a question, also for a card found by meaning); an "ask now" never shows for
        a question already asked, and never two within ASK_GAP_S (one at a time, not all at once)."""
        if c.get("promise") and not any(PROMISE_CUE.search(cl) for cl in pm_clauses(line.text)) \
                and not (c.get("pm_rule") and pm_rule_hit(c["pm_rule"], line.text)):
            return False               # review r3: the rule's own cue counts too ("It will cost 5k dollars")
        if c.get("ask"):
            if self.sheet is not None and cid in self.sheet.asked:
                return False
            if now() - self.last_ask < self.ASK_GAP_S:
                return False
            self.last_ask = now()
        return True

    def emit_direct(self, c: dict) -> None:
        """A card shown by time, not by a line (the best outcome check before the planned end)."""
        cid = self.cid(c)
        with self.lock:
            if cid in self.last:
                return
            self.last[cid] = now()
        t = hhmmss(now())
        tip = {k: c[k] for k in ("level", "gist", "phrase", "items", "note") if c.get(k)}
        tip.update(t=t, src=t, at=t, kind="card", card=cid)
        _append_json(self.tips, tip)

    # 0.9.7 (owner, call of 11.11: "them" cards fired on my own team): the call audio carries colleagues too. A line
    # whose speaker is known to be on the PM's team (Speakers: side "team") does not fire an on: them card.
    side_of_sid = None                 # set by main(): sid -> "team" | "client" | ""

    def our_side(self, line: "Line") -> bool:
        if line.channel != "them" or not line.sid or Cards.side_of_sid is None:
            return False
        try:
            return Cards.side_of_sid(line.sid) == "team"
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def cid(c: dict) -> str:
        return str(c.get("id") or str(c.get("gist", ""))[:30])

    def _emit(self, c: dict, cid: str, line: "Line", sem: float | None = None) -> None:
        tip = {k: c[k] for k in ("level", "gist", "phrase", "items", "note") if c.get(k)}
        if isinstance(c.get("phrases"), dict) and not tip.get("phrase"):
            # PB-252: a limit's ready phrase in the language the PM spoke the line in
            lg = "uk" if str(line.lang or "").lower().startswith("uk") else "en"
            if c["phrases"].get(lg) or c["phrases"].get("en"):
                tip["phrase"] = c["phrases"].get(lg) or c["phrases"]["en"]
        tip.update(t=hhmmss(line.t), src=hhmmss(line.t), at=hhmmss(now()), kind="card", card=cid)
        fired = {"id": cid, "t": hhmmss(line.t), "ch": line.channel, "line": line.text[:160]}
        if sem is not None:
            tip["sem"] = fired["sem"] = round(float(sem), 3)
        try:
            with open(self.tips, "a", encoding="utf-8") as f:
                f.write(json.dumps(tip, ensure_ascii=False) + "\n")
            with open(self.fired_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(fired, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _held(self, c: dict, cid: str, line: "Line", why: str) -> None:
        """A card that matched but is not shown: only <stem>.cards-fired.jsonl gets it (for the audit)."""
        try:
            with open(self.fired_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": cid, "t": hhmmss(line.t), "ch": line.channel, "line": line.text[:160],
                                    "held": why}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def fire_semantic(self, cid: str, line: "Line", score: float) -> str | None:
        """Fire a card found by meaning (not by a trigger). None when shown, else why not."""
        with self.lock:
            c = next((x for x in self.cards if self.cid(x) == cid), None)
            if c is None or c.get("off"):
                return "gone"
            if self.is_address(c):
                return "address"
            if c.get("on", "them") == "them" and self.our_side(line):
                return "our side"
            if c.get("on") == "me" and line.channel != "me":
                return "not the PM"             # 0.10.0: a red line is about the PM's own promise
            if c.get("best") and (self.t0 is None or self.too_early(line)):
                return "too early"              # PB-252: never spent by meaning in the first 10 minutes
            if cid not in self.last and (not self.sheet_ok(c, cid, line) or c.get("promise") and pm_refuses(line.text)):
                return "sheet"                  # PB-252 review r1: a refusal never spends a red line by meaning
            if cid not in self.last and (c.get("promise") or c.get("pm_rule")) and pm_defers(line.text):
                return "sheet"                  # PB-252 review r2: nor does putting the answer off (our own ready phrase)
            if cid not in self.last and c.get("pm_rule") and not c.get("promise") \
                    and not pm_rule_hit(c["pm_rule"], line.text):
                return "sheet"                  # PB-252 review r2: a limit point by meaning only when its rule holds
            # 2026-11-02 (a client monthly review): the same card came back 5 and 15 min later. 0.9.2 (audit 04.11: the
            # HubSpot card again after 21 min): by meaning a card shows once per call; again only by its trigger.
            if cid in self.last:
                return "shown before" if now() - self.last[cid] >= float(c.get("cooldown_s", 300)) else "cooldown"
            self.last[cid] = now()
            self._emit(c, cid, line, sem=score)
            return None


# --------------------------------------------------------------------------- Fact book and outline

STOP_WORDS = set("""the and for that this with you your are was were have has will would could should
can about from what when where which into there their they them then than just also only very
але або щоб тому коли якщо тобто типу просто також треба можна буде було були який яка яке які
цей цього цьому ця це ці там тут вже ще дуже нам вам вони воно його йому її мені тебе тобі тоді
как что это так там тут уже еще""".split())


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w'’]{3,}", (text or "").lower()) if w not in STOP_WORDS]


def tok_match(a: str, b: str) -> bool:
    """Same word or the same stem: Ukrainian and English inflections ("логи" / "логів",
    "logs" / "logging") share all letters but the last one or two."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= 3 and n >= min(len(a), len(b)) - 1


QUESTION_CUE = re.compile(
    r"\?|скільки|коли|як довго|термін|естімейт|оцінк|дедлайн|статус|ціна|вартіст|сколько|когда|"
    r"how long|how much|how many|when|estimate|\beta\b|deadline|status|price|cost", re.I)


class FactBook:
    generic: set = set()
    """The project fact book (<transcript stem>.facts.json), written by the skill's prep:
      [{"id": "AUTH-123", "title": "Admin logs", "text": "estimate 16 h, In Progress, Mike",
        "keywords": ["logs", "логи", "audit"], "source": "Jira 18.10"}, ...]
    The tips window gets the whole book once (kind "facts") for its instant search box.
    When the other side asks a question (a cue word or "?") that names something in the book,
    the best 1-2 facts are shown at once as kind "fact", with no model in the loop."""

    def __init__(self, transcript: Path, tips: Path):
        self.path = call_layout.sidecar_of(transcript, ".facts.json")
        self.tips = tips
        self.mtime = None
        self.facts: list[dict] = []
        self.index: list[tuple[dict, set[str]]] = []
        self.last: dict[str, float] = {}
        self.bad_mtime = None
        self.claim_lock = threading.Lock()
        self.sheet: "SheetLive | None" = None   # 0.10.0 (Meeting Sheet, phase 7): set by main()
        self.sheet_key = None
        self.file_facts: list[dict] = []

    def claim(self, fid: str, cooldown: float = 300.0) -> bool:
        """True (and the cooldown starts) unless this fact was shown less than `cooldown` s ago.
        Shared by the keyword path and the semantic path, so one fact is never shown twice."""
        with self.claim_lock:
            if now() - self.last.get(fid, 0) < cooldown:
                return False
            self.last[fid] = now()
            return True

    def refresh(self) -> None:
        """Pick up a new or changed fact book. Never raises; the mtime is recorded only after a
        successful parse, so a half-written file is read again on the next refresh."""
        try:
            m = self.path.stat().st_mtime
        except OSError:
            m = None
        skey = self.sheet.key() if self.sheet is not None else None
        if m is None and skey is None:
            return                       # no fact book, no sheet: as before (a removed file keeps the last book)
        if m == self.mtime and skey == self.sheet_key:
            return
        try:
            file_facts = self.file_facts if (m == self.mtime or m is None) else \
                parse_facts(json.loads(self.path.read_text(encoding="utf-8")))
            # 0.10.0 (Meeting Sheet, phase 7): the sheet's facts (with their source numbers) and the file's own
            facts = self.sheet.merge_facts(file_facts) if self.sheet is not None else file_facts
            index = [(f, set(tokens(" ".join([f["id"], f["title"], " ".join(f["keywords"])]))))
                     for f in facts]
        except Exception as e:  # noqa: BLE001
            if self.bad_mtime != m:
                self.bad_mtime = m
                log(f"facts: cannot read {self.path.name} ({e!r})")
            return
        self.facts, self.index, self.mtime = facts, index, m
        self.file_facts, self.sheet_key = file_facts, skey
        cnt: dict[str, int] = {}
        for _, ft in index:
            for x in ft:
                cnt[x] = cnt.get(x, 0) + 1
        self.generic = {x for x, c in sorted(cnt.items(), key=lambda kv: -kv[1])[:10] if c >= max(3, len(index) // 8)}
        _append_json(self.tips, {"kind": "facts", "at": hhmmss(now()), "facts": self.facts})
        log(f"facts: {len(self.facts)} loaded from {self.path.name}" + (" and the Meeting Sheet" if skey is not None else ""))

    def check(self, line: "Line") -> None:
        if not self.index or line.channel != "them" or not QUESTION_CUE.search(line.text):
            return
        if presenting_quiet() and "?" not in line.text:
            return                       # a presentation: keyword facts only on explicit questions (Q&A)
        q = [t for t in tokens(line.text) if not QUESTION_CUE.fullmatch(t)]
        keys = set(re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", line.text))
        scored = []
        generic = self.generic                 # the book's 10 most shared keywords carry no signal
        for f, ft in self.index:
            score = sum(1 for t in q if any(tok_match(t, x) for x in ft if x not in generic))
            if keys and str(f.get("id", "")) in keys:
                score += 3
            # Review 2026-10-23: 2 matching words fired on nearly every line of a 129-fact book; 3 needed.
            if score >= (3 if len(self.index) > 40 else 2):
                scored.append((score, f))
        scored.sort(key=lambda x: -x[0])
        shown = []
        for score, f in scored[:4]:
            fid = str(f.get("id") or f.get("title"))
            if not self.claim(fid):
                continue
            shown.append(f)
            if len(shown) == 2:
                break
        if not shown:
            return
        items = [f"{f.get('title', '')}: {f.get('text', '')}".strip(": ") for f in shown]
        _append_json(self.tips, {"t": hhmmss(line.t), "src": hhmmss(line.t), "at": hhmmss(now()),
                                 "kind": "fact", "level": "orange", "gist": "📌 " + shown[0].get("title", ""),
                                 "items": items, "note": " · ".join(str(f.get("source", "")) for f in shown if f.get("source"))})


# ---- Presentation tracker helpers (2026-10-23). Pure functions, tested without audio.

def section_slide_range(sec: dict, n_max: int = 200) -> tuple[int, int] | None:
    """The slide numbers a section covers: "slides": [12, 16] or "12-16", else a trailing
    "12-16" / "слайд 12" in the title. None when unknown."""
    v = sec.get("slides")
    nums: list[int] = []
    if isinstance(v, (list, tuple)):
        nums = [int(x) for x in v if str(x).strip().isdigit()]
    elif v is not None:
        nums = [int(x) for x in re.findall(r"\d+", str(v))]
    if not nums:
        m = re.search(r"(\d{1,3})\s*[-\u2013]\s*(\d{1,3})(?!.*\d)", _s(sec.get("title")))
        if m:
            nums = [int(m.group(1)), int(m.group(2))]
        else:
            m = re.search(r"(?:слайд\w*|slides?)\s*(\d{1,3})\b", _s(sec.get("title")), re.I)
            if m:
                nums = [int(m.group(1))]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)
    return (lo, hi) if 0 < lo <= hi <= n_max else None


def keyword_weights(kw_sets: list[set[str]]) -> list[dict[str, float]]:
    """Per section: keyword token -> weight 1/df, df = how many sections share that keyword."""
    out = []
    for ks in kw_sets:
        w = {}
        for x in ks:
            df = sum(1 for other in kw_sets if any(tok_match(x, y) for y in other))
            w[x] = 1.0 / max(1, df)
        out.append(w)
    return out


def score_section(recent: list[str], weights: dict[str, float]) -> float:
    """Sum of the weights of this section's keywords heard in the recent words (each once)."""
    heard = set(recent)
    return sum(wt for x, wt in weights.items() if any(tok_match(t, x) for t in heard))


def pick_section(scores: list[float], cur: int, allowed: list[bool] | None = None,
                 expected: int | None = None) -> int:
    """Position prior: cur and cur+1 get a bonus, a jump within cur-1..cur+3 needs score 2,
    further needs 3; `expected` (planned section by elapsed time) adds a weak bonus. Returns the
    winning index, or cur when nothing beats staying."""
    best, best_v = cur, None
    cur_v = scores[cur] + 0.75 if 0 <= cur < len(scores) else 0.0
    for i, sc in enumerate(scores):
        if i == cur or (allowed is not None and not allowed[i]) or sc <= 0:
            continue
        if cur < 0:
            need, bonus = (1.5 if i <= 1 else 3.0), (0.5 if i <= 1 else 0.0)
        elif i == cur + 1:
            need, bonus = 1.5, 0.5
        elif cur - 1 <= i <= cur + 3:
            need, bonus = 2.0, 0.0
        else:
            need, bonus = 3.0, 0.0
        if expected is not None and i == expected:
            bonus += 0.4
        if sc < need:
            continue
        v = sc + bonus
        if v <= cur_v + 0.25:
            continue
        if best_v is None or v > best_v or (v == best_v and abs(i - cur) < abs(best - cur)):
            best, best_v = i, v
    return best


def plan_spans(sections: list[dict], slides: list[dict]) -> list[tuple[int, int] | None]:
    """Planned (start_s, end_s) of each section on the cumulative slide timeline, None if unmapped."""
    secs = {}
    for sl in slides:
        try:
            secs[int(sl.get("n"))] = int(sl.get("sec") or 0)
        except (TypeError, ValueError):
            continue
    if not secs:
        return [None] * len(sections)
    order = sorted(secs)
    cum, acc = {}, 0
    for n in order:
        cum[n] = acc
        acc += secs[n]
    out = []
    for x in sections:
        r = section_slide_range(x, max(order))
        if not r:
            out.append(None)
            continue
        ns = [n for n in order if r[0] <= n <= r[1]]
        out.append((cum[ns[0]], cum[ns[-1]] + secs[ns[-1]]) if ns else None)
    return out


def expected_section(spans: list, t_plan: float) -> int | None:
    for i, sp in enumerate(spans):
        if sp and sp[0] <= t_plan < sp[1]:
            return i
    return None


def section_who(sec: dict, slides: list[dict]) -> str:
    """me | other | shared: the section's own "who", else from its slides (all other = other)."""
    w = _s(sec.get("who")).lower()
    if w in ("me", "other", "shared"):
        return w
    r = section_slide_range(sec)
    if r and slides:
        ws = {s.get("who") for s in slides if isinstance(s.get("n"), int) and r[0] <= s["n"] <= r[1]}
        if ws == {"other"}:
            return "other"
    return "me"


def handoff_slide(sec: dict, slides: list[dict]) -> dict | None:
    """When a colleague's section ends on the last `other` slide before a `me` slide, that me slide."""
    r = section_slide_range(sec)
    if not r or not slides:
        return None
    by_n = {s["n"]: s for s in slides if isinstance(s.get("n"), int)}
    last = by_n.get(r[1])
    nxt = by_n.get(r[1] + 1)
    if last and nxt and last.get("who") == "other" and nxt.get("who") == "me":
        return nxt
    return None


# 2026-10-27 (owner): the window language everywhere. The app sends "ui_lang" in the start request; service
# lines in the transcript, the header and the recorder's own window items follow it. Without it (the skill),
# Ukrainian as before. Speaker labels and the transcript format do not change (tools parse them).
UI = {"lang": "uk"}


def L(uk: str, en: str) -> str:
    return en if UI["lang"] == "en" else uk


def fmt_mmss(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def timeline_text(t_plan: float, total: float, span: tuple[int, int] | None) -> str:
    """"⏱ 12:30 з 40:00 · відстаєте 3 хв" (behind the planned end of the current section),
    "випереджаєте" (before its planned start), else "за планом"."""
    tail = L("за планом", "on plan")
    if span:
        if t_plan > span[1] + 30:
            n = max(1, round((t_plan - span[1]) / 60))
            tail = L(f"відстаєте {n} хв", f"{n} min behind")
        elif t_plan < span[0] - 30:
            n = max(1, round((span[0] - t_plan) / 60))
            tail = L(f"випереджаєте {n} хв", f"{n} min ahead")
    return f"⏱ {fmt_mmss(t_plan)} {L('з', 'of')} {fmt_mmss(total)} · {tail}"


def timeline_line(elapsed: float, total: float, behind: float | None) -> str:
    """0.8.5: "⏱ 9:40 з 25:00 · відстаєте 1 хв", from the same Behind the window shows (rules/presentation.yaml)."""
    tail = L("за планом", "on plan")
    if behind is not None and behind >= 60:
        tail = L(f"відстаєте {round(behind / 60)} хв", f"{round(behind / 60)} min behind")
    elif behind is not None and behind <= -60:
        tail = L(f"випереджаєте {round(-behind / 60)} хв", f"{round(-behind / 60)} min ahead")
    return f"⏱ {fmt_mmss(elapsed)} {L('з', 'of')} {fmt_mmss(total)} · {tail}"


# 0.8.5 (rules/presentation.yaml > time_line, time_advice): computed here once, shown by the skill's window
# and by the app's window alike.
ADVICE_SHORT_S = 20


def slide_plan(slides: list[dict], extra: dict | None = None) -> dict[int, tuple[int, int]]:
    """n -> (planned start s, budget s) on the cumulative timeline; +30 s additions included."""
    extra = extra or {}
    out, acc = {}, 0
    for sl in sorted((x for x in slides if isinstance(x.get("n"), int)), key=lambda x: x["n"]):
        sec = int(sl.get("sec") or 0) + int(extra.get(sl["n"], 0))
        out[sl["n"]] = (acc, sec)
        acc += sec
    return out


def behind_s(plan: dict, cur_n: int | None, slide_start: float | None, elapsed: float) -> float | None:
    """How late the PM is: late at the start of the current slide plus the overrun on it. Negative = ahead."""
    if cur_n not in plan or slide_start is None:
        return None
    start, sec = plan[cur_n]
    return (slide_start - start) + max(0.0, (elapsed - slide_start) - sec)


def time_advice(slides: list[dict], cur_n: int | None, behind: float | None, extra: dict | None = None,
                short_s: int = ADVICE_SHORT_S) -> dict | None:
    """One advice for the PM's slides not reached yet: skip the fewest "can skip" slides that cover the time
    behind, else shorten the longest ones (as many as needed, at most 2 named). Never about a colleague."""
    if behind is None or behind < 60 or cur_n is None:
        return None
    by_n = {s["n"]: s for s in slides if isinstance(s.get("n"), int)}
    if by_n.get(cur_n, {}).get("who") == "other":
        return None
    sec = lambda x: int(x.get("sec") or 0) + int((extra or {}).get(x["n"], 0))  # noqa: E731
    future = [x for x in by_n.values() if x["n"] > cur_n and x.get("who", "me") == "me"]
    pick, acc = [], 0
    for x in sorted((x for x in future if x.get("skip")), key=lambda x: (-sec(x), x["n"])):
        pick.append(x["n"])
        acc += sec(x)
        if acc >= behind:
            return {"kind": "skip", "slides": sorted(pick)}
    pick, acc = [], 0
    for x in sorted(future, key=lambda x: (-sec(x), x["n"])):
        save = sec(x) - short_s
        if save <= 0:
            continue
        pick.append(x["n"])
        acc += save
        if acc >= behind:
            break
    if not pick:
        return None
    named = sorted(pick[:2])
    return {"kind": "shorten", "slides": named, "short": {n: _s(by_n[n].get("short")) for n in named}}


def advice_text(adv: dict | None) -> str:
    if not adv:
        return ""
    ns = adv.get("slides") or []
    if adv["kind"] == "skip":
        if len(ns) == 1:
            return L(f"Пропустіть слайд {ns[0]}, щоб наздогнати. Його позначено «можна пропустити».",
                     f"Skip slide {ns[0]} to catch up. It is marked as can skip.")
        lst = ", ".join(str(n) for n in ns)
        return L(f"Пропустіть слайди {lst}, щоб наздогнати.", f"Skip slides {lst} to catch up.")
    out = []
    for n in ns:
        sh = (adv.get("short") or {}).get(n) or ""
        out.append(L(f"Слайд {n}: скажіть лише «{sh}»", f'Slide {n}: say only "{sh}"') if sh else
                   L(f"Скоротіть слайд {n} до однієї фрази, щоб наздогнати.", f"Shorten slide {n} to one sentence to catch up."))
    return " ".join(out)


QA_CUE = re.compile(r"\?|питан|вопрос|question|чому|почему|why|what|how|як\b|що\b|чи\b", re.I)


def qa_kw_hit(kw: str, low: str, toks: list[str]) -> bool:
    k = kw.lower().strip()
    if not k:
        return False
    if k in low:
        return True
    kt = tokens(k)
    return bool(kt) and all(any(tok_match(a, b) for b in toks) for a in kt)


def qa_pick(text: str, entries: list[dict]) -> dict | None:
    """The best slide Q&A entry for a question line: >= 2 keywords, or 1 keyword of 6+ letters."""
    if not text or not (QUESTION_CUE.search(text) or QA_CUE.search(text)):
        return None
    low, toks = text.lower(), tokens(text)
    best, best_n = None, 0
    for e in entries:
        hits = [k for k in e.get("keywords", []) if qa_kw_hit(k, low, toks)]
        ok = len(hits) >= 2 or any(len(re.sub(r"\W", "", k)) >= 6 for k in hits)
        if ok and len(hits) > best_n:
            best, best_n = e, len(hits)
    return best


PRESENT_HOLD_S = 90     # 0.9.7 rules/presentation.yaml > slide_sync > hold_s


class Outline:
    """Presentation tracker (<transcript stem>.outline.json), written by the skill:
      [{"id": "s15", "title": "Pipedrive: prices 12-16", "points": [...], "keywords": [...],
        "slides": [12, 16] (optional), "who": "me" | "other" (optional)}, ...]
    Every PM line is matched against the sections; the window pins "Now" and "Next" (kind
    "outline_pos"). 2026-10-23 (review D): keywords only (not title/points), weighted by rarity
    across sections, with a position prior (stay, or next; far jumps need a clearly higher
    score; going back needs two consecutive wins), a weak time prior from slides.json budgets,
    colleague sections tracked from `them` lines, a handoff card before the PM's block and a
    time line every 60 s in presentation mode."""

    def __init__(self, transcript: Path, tips: Path):
        self.path = call_layout.sidecar_of(transcript, ".outline.json")
        self.tips = tips
        self.mtime = None
        self.sections: list[dict] = []
        self.weights: list[dict[str, float]] = []
        self.cur = -1
        self.recent: list[str] = []
        self.recent_them: list[str] = []
        self.back_cand: int | None = None
        self.bad_mtime = None
        self.slides_src: "Slides | None" = None
        self.plan_key = None
        self.spans: list = []
        self.who: list[str] = []
        self.t0: float | None = None
        self.t0_plan = 0.0
        self.last_timeline = 0.0
        self.handoffs_done: set = set()
        # 0.8.5 (rules/presentation.yaml): the current slide, +30 s additions, B asks, A following, advice
        self.slide_n: int | None = None
        self.slide_t: float | None = None       # when the current slide started (wall clock)
        self.extra: dict[int, int] = {}
        self.ask: tuple | None = None            # (section index, slide n) waiting for the PM's answer
        self.declined: dict[int, float] = {}     # section index -> when "no" was answered
        self.follow = ""                         # "keynote" | "powerpoint" while the app follows the deck (A)
        self.checkpoints: set = set()
        self.last_advice = None
        # 0.9.7 (owner, call of 11.11: the slide jumped 1 <-> 18 dozens of times): a slide the PM set by hand holds,
        # and the other side's words move only one step forward inside a colleague's block.
        self.hold_until = 0.0

    def refresh(self) -> None:
        """Same contract as FactBook.refresh: never raises, mtime only after a good parse."""
        try:
            m = self.path.stat().st_mtime
        except OSError:
            self._from_slides()
            return
        if m == self.mtime:
            return
        try:
            sections = parse_outline(json.loads(self.path.read_text(encoding="utf-8")))
            weights = keyword_weights([set(tokens(" ".join(x["keywords"]))) for x in sections])
        except Exception as e:  # noqa: BLE001
            if self.bad_mtime != m:
                self.bad_mtime = m
                log(f"outline: cannot read {self.path.name} ({e!r})")
            return
        self.sections, self.weights, self.mtime = sections, weights, m
        self.plan_key = None
        if self.cur >= len(self.sections):      # the skill rewrote the outline shorter
            self.cur = len(self.sections) - 1
        _append_json(self.tips, {"kind": "outline", "at": hhmmss(now()), "sections": self.sections})
        self._emit()
        log(f"outline: {len(self.sections)} sections from {self.path.name}")

    def _slides(self) -> list[dict]:
        return self.slides_src.slides if self.slides_src is not None else []

    def _from_slides(self) -> None:
        """0.8.5: no outline.json (a deck attached during the call, or a talk without one): one section per slide,
        its keywords from the slide's own words, so Previous / Next, the time line and the advice still work."""
        src = self.slides_src
        if src is None or not src.slides or self.mtime == ("slides", src.mtime):
            return
        secs = []
        for x in src.slides:
            words = tokens(x["title"] + " " + " ".join(b["t"] for b in x.get("body", [])))
            kw = sorted(set(words), key=lambda w: (-len(w), w))[:8]
            secs.append({"id": f"sl{x['n']}", "title": x["title"], "keywords": kw, "slides": [x["n"], x["n"]],
                         "who": x.get("who") if x.get("who") == "other" else "me"})
        self.sections = parse_outline(secs)
        self.weights = keyword_weights([set(tokens(" ".join(x["keywords"]))) for x in self.sections])
        self.mtime, self.plan_key = ("slides", src.mtime), None
        if self.cur >= len(self.sections):
            self.cur = len(self.sections) - 1
        log(f"outline: {len(self.sections)} sections from the slides (no outline.json)")

    def _plan(self) -> None:
        key = (self.mtime, self.slides_src.mtime if self.slides_src is not None else None)
        if key == self.plan_key:
            return
        sl = self._slides()
        self.spans = plan_spans(self.sections, sl)
        self.who = [section_who(x, sl) for x in self.sections]
        self.plan_key = key

    def _emit(self) -> None:
        if not self.sections:
            return
        cur = min(self.cur, len(self.sections) - 1)
        _append_json(self.tips, {"kind": "outline_pos", "at": hhmmss(now()),
                                 "cur": self.sections[cur].get("id") if cur >= 0 else None,
                                 "next": self.sections[cur + 1].get("id") if cur + 1 < len(self.sections) else None,
                                 "slide": self.slide_n, "follow": self.follow or None})

    def _t_plan(self, t: float) -> float | None:
        return None if self.t0 is None else self.t0_plan + (t - self.t0)

    def _move(self, i: int, t: float, paused: bool, slide: int | None = None) -> None:
        if self.t0 is None and self.who[i] == "me":
            self.t0 = t
            sp = self.spans[i] if i < len(self.spans) else None
            self.t0_plan = float(sp[0]) if sp else 0.0
        self.cur, self.back_cand, self.ask = i, None, None
        self.recent, self.recent_them = [], []
        r = section_slide_range(self.sections[i])
        new_n = slide if slide is not None else (r[0] if r else None)
        if new_n != self.slide_n:
            self.slide_n, self.slide_t = new_n, t
        self._emit()
        if paused or not presenting_quiet():
            return
        self._timeline(t, advise=True)
        nxt = handoff_slide(self.sections[i], self._slides()) if self.who[i] == "other" else None
        if nxt and nxt.get("n") not in self.handoffs_done:
            self.handoffs_done.add(nxt.get("n"))
            first = next((b["t"] for b in nxt.get("body", []) if b.get("k") == "p"), "")
            _append_json(self.tips, {"t": hhmmss(t), "src": hhmmss(t), "at": hhmmss(now()), "kind": "card",
                                     "level": "red", "gist": L("🎤 Твій вихід: слайд", "🎤 Your turn: slide") + f" {nxt.get('n')} {nxt.get('title', '')}",
                                     "phrase": first, "card": f"handoff-{nxt.get('n')}"})

    def check(self, line: "Line", paused: bool = False) -> None:
        if not self.sections or line.channel not in ("me", "them"):
            return
        self._plan()
        if now() < self.hold_until:
            return                              # 0.9.7: the PM set this slide by hand (rules/presentation.yaml > hold_s)
        if line.channel == "them":
            if "other" not in self.who:
                return                          # no colleague sections: the other side never moves us
            self.recent_them = (self.recent_them + tokens(line.text))[-60:]
            # 0.9.7: only the next section, and only when it is the colleague's; the start of the talk may go to a
            # first colleague section. The client's words named the first slide and pulled the PM back to it.
            nxt = self.cur + 1 if self.cur >= 0 else 0
            words = self.recent_them
            allowed = [i == nxt and w == "other" for i, w in enumerate(self.who)]
        else:
            self.recent = (self.recent + tokens(line.text))[-60:]   # ~the last 20-30 s of the PM's words
            words, allowed = self.recent, [w != "other" for w in self.who]
        scores = [score_section(words, w) for w in self.weights]
        tp = self._t_plan(line.t)
        exp = expected_section(self.spans, tp) if tp is not None else None
        i = pick_section(scores, self.cur, allowed, exp)
        if i == self.cur:
            return
        if i < self.cur:                        # backwards: two consecutive wins
            if self.back_cand != i:
                self.back_cand = i
                return
        if self.cur >= 0 and self.who[i] != "other":
            self._ask(i, line.t)                # 0.8.5, sync B: the PM confirms a move to one of the PM's slides
            return
        self._move(i, line.t, paused)

    def _first_slide(self, i: int) -> int | None:
        r = section_slide_range(self.sections[i])
        return r[0] if r else i + 1

    def _ask(self, i: int, t: float) -> None:
        """'Move to slide N?' once per candidate; not while the app follows the deck; 60 s quiet after a no."""
        if self.follow or (self.ask and self.ask[0] == i) or now() - self.declined.get(i, -1e9) < 60:
            return
        n = self._first_slide(i)
        self.ask = (i, n)
        _append_json(self.tips, {"kind": "move_ask", "at": hhmmss(now()), "n": n,
                                 "section": self.sections[i].get("id"), "topic": _s(self.sections[i].get("title"))})

    def _section_of(self, n: int) -> int | None:
        for i, x in enumerate(self.sections):
            r = section_slide_range(x)
            if r and r[0] <= n <= r[1]:
                return i
        return n - 1 if 0 < n <= len(self.sections) and not any(section_slide_range(x) for x in self.sections) else None

    def set_slide(self, n: int, source: str = "manual", paused: bool = False) -> None:
        """The window moved to slide n (Previous / Next, a shortcut, or the app following Keynote or PowerPoint)."""
        if source in ("keynote", "powerpoint"):
            self.follow = source
        elif source == "speech":
            self.follow = ""
        if source != "speech":                  # 0.9.7: by hand (or the deck app): speech does not move it for a while
            self.hold_until = now() + PRESENT_HOLD_S
        if not self.sections:
            return
        self._plan()
        i = self._section_of(n)
        if i is None:
            return
        self._move(i, now(), paused, slide=n)

    def answer_move(self, value: str, paused: bool = False) -> None:
        """inbox slide_move = "yes|<n>" or "no|<n>"."""
        yes, _, n = _s(value).partition("|")
        if not self.ask:
            return
        i, asked = self.ask
        if n.strip().isdigit() and int(n) != asked:
            return
        if yes.lower() == "yes":
            self._move(i, now(), paused, slide=asked)
        else:
            self.declined[i] = now()
            self.ask = None

    def add30(self, n: int) -> None:
        self.extra[n] = self.extra.get(n, 0) + 30
        self._timeline(now(), advise=False, force=True)

    def tick(self, t: float) -> None:
        """Every 60 s in presentation mode: one time line under Now (kind "timeline"); the advice also at the
        checkpoints (two thirds of the plan, 5 minutes before its end)."""
        if not presenting_quiet() or self.t0 is None or not self.sections:
            return
        plan = slide_plan(self._slides(), self.extra)
        total = sum(v[1] for v in plan.values())
        el = self._t_plan(t) or 0.0
        cps = [c for c, at in (("two_thirds", total * 2 / 3), ("five_min", total - 300)) if total and el >= at > 0]
        new_cp = [c for c in cps if c not in self.checkpoints]
        self.checkpoints.update(new_cp)
        if t - self.last_timeline < 60 and not new_cp:
            return
        self._timeline(t, advise=bool(new_cp))

    def _timeline(self, t: float, advise: bool, force: bool = False) -> None:
        if not presenting_quiet() or self.t0 is None or not self.sections:
            return
        self._plan()
        if not any(self.spans) and not self._slides():
            return
        self.last_timeline = t
        meta_total = self.slides_src.total_min if self.slides_src is not None else None
        plan = slide_plan(self._slides(), self.extra)
        try:
            total = float(meta_total) * 60 if meta_total else 0.0
        except (TypeError, ValueError):
            total = 0.0
        total = float(sum(v[1] for v in plan.values())) or total
        el = self._t_plan(t) or 0.0
        start_pl = self._t_plan(self.slide_t) if self.slide_t is not None else None
        behind = behind_s(plan, self.slide_n, start_pl, el)
        if advise:
            self.last_advice = time_advice(self._slides(), self.slide_n, behind, self.extra)
        elif behind is None or behind < 60 or (self.who and 0 <= self.cur < len(self.who) and self.who[self.cur] == "other"):
            self.last_advice = None             # caught up, or a colleague speaks: the line goes away
        text = timeline_line(el, total, behind)
        adv = advice_text(self.last_advice)
        _append_json(self.tips, {"kind": "timeline", "at": hhmmss(now()), "text": text + (" · " + adv if adv else ""),
                                 "plan": int(total), "elapsed": int(el), "slide": self.slide_n,
                                 # 0.8.5: the slide's own countdown in both windows (seconds on it, its budget with +30 s)
                                 "slide_el": None if start_pl is None else max(0, int(el - start_pl)),
                                 "slide_sec": int(plan[self.slide_n][1]) if self.slide_n in plan else None,
                                 "behind": None if behind is None else int(behind),
                                 "advice": dict(self.last_advice, text=adv) if self.last_advice else None})


class Slides:
    """Slide-by-slide speech for presentation mode (<transcript stem>.slides.json), written by
    the skill from the speaker notes:
      {"title": "...", "total_min": 40, "slides": [{"n": 12, "title": "...",
        "who": "me" | "shared" | "other", "speaker": "Maria", "sec": 75,
        "body": [{"k": "p" | "s" | "h" | "c", "t": "..."}],
        "qa": [{"q": "...", "a": "...", "keywords": ["...", "..."]}] (optional)}]}
    k: p = read aloud, s = may be skipped, h = hint (not read), c = cue from another speaker.
    The window shows one card per slide in the left half (split view) when the meeting type is
    presentation. Same refresh contract as Outline: never raises, mtime only after a good parse.
    2026-10-23: per-slide Q&A shown instantly as an orange card when the other side asks."""

    def __init__(self, transcript: Path, tips: Path):
        self.path = call_layout.sidecar_of(transcript, ".slides.json")
        self.tips = tips
        self.mtime = None
        self.bad_mtime = None
        self.slides: list[dict] = []
        self.total_min = None
        self.qa: list[dict] = []
        self.qa_last: dict[str, float] = {}
        self.sheet: "SheetLive | None" = None   # 0.10.0 (Meeting Sheet, phase 7): set by main()
        self.sheet_key = None

    def refresh(self) -> None:
        try:
            m = self.path.stat().st_mtime
        except OSError:
            # 0.10.0 (Meeting Sheet, phase 7): no slides.json: the sheet's Structure and roles, when it has any
            if self.sheet is not None and self.sheet.key() is not None and self.sheet.key() != self.sheet_key:
                self.sheet_key = self.sheet.key()
                data = self.sheet.slides_data()
                if data:
                    self._apply(data, parse_slides(data), "the Meeting Sheet")
            return
        if m == self.mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            slides = parse_slides(data)
        except Exception as e:  # noqa: BLE001
            if self.bad_mtime != m:
                self.bad_mtime = m
                log(f"slides: cannot read {self.path.name} ({e!r})")
            return
        self.mtime = m
        self._apply(data, slides, self.path.name)

    def _apply(self, data, slides: list[dict], name: str) -> None:
        meta = data if isinstance(data, dict) else {}
        self.slides, self.total_min = slides, meta.get("total_min")
        self.qa = [dict(e, n=s["n"], key=f"qa-{s['n']}-{j}") for s in slides for j, e in enumerate(s.get("qa", []))]
        _append_json(self.tips, {"kind": "slides", "at": hhmmss(now()), "title": _s(meta.get("title")),
                                 "total_min": meta.get("total_min"), "slides": slides})
        log(f"slides: {len(slides)} slides from {name}" + (f", {len(self.qa)} Q&A" if self.qa else ""))

    def check(self, line: "Line") -> None:
        if not self.qa or line.channel != "them" or not presenting_quiet():
            return
        e = qa_pick(line.text, self.qa)
        if not e or now() - self.qa_last.get(e["key"], 0) < 120:
            return
        self.qa_last[e["key"]] = now()
        _append_json(self.tips, {"t": hhmmss(line.t), "src": hhmmss(line.t), "at": hhmmss(now()),
                                 "kind": "card", "level": "orange", "gist": "❓ " + short_gist(e["q"], 60),
                                 "phrase": e["a"], "card": f"qa-{e['n']}"})


# --------------------------------------------------------------------------- Meeting Sheet (0.10.0)
# 0.10.0 (Meeting Sheet, phase 7): live takes the Meeting Sheet (<stem>.sheet.json, copied next to the transcript
# like cards.json) as its base. Questions -> a checklist and "ask now" cards when their topic comes up (one at a
# time); red lines -> a warning when the PM is about to promise something on the list (the sheet's words, never the
# PM's); facts -> the fact book with the source number "[2]"; best outcome -> a check before the call ends; agenda ->
# the checklist; structure and roles -> slides (only when there is no slides.json); stand-up -> the PM's update and
# whom to ask. No sheet: nothing here runs and live behaves exactly as before. Cards and facts that derive.py wrote
# from the same sheet ("sheet": true, or the id of a sheet fact) are dropped, so nothing shows twice.

SHEET_FACT_BLOCKS = ("header", "company", "signals", "tech_stack", "fit", "contact", "qualification", "history",
                     "project_context", "action_items", "interview_candidate", "interview_role")
SHEET_SKIP_STATUS = ("not_found",)
ASK_STOP = set("""which what who whom whose how why when where does did do is are was were can could would should will
shall may might any some much many more most today now call meeting think like need want ask know tell about
your our their them they its it's this that these those there here also just really very then than with from into
over please sure okay well thing things something anything everything time way chi чи хто що як коли чому де який
яка яке які скільки можна треба зараз сьогодні дзвінок питання розкажіть розкажи ваш ваша ваше ваші наш наша""".split())
RED_STOP = ASK_STOP | set("""not never don't dont avoid promise promises promised commit committed say mention
before without unless until any anything only no не ні ніколи обіцяти обіцяй обіцяємо казати говорити без до""".split())
PROMISE_CUE = re.compile(
    r"\b(i will|i'll|we will|we'll|we can|i can|we could|sure|of course|no problem|absolutely|guarantee|promise|"
    r"commit|definitely|deal|yes we|we do|we'd be able|i'd say|roughly|around|about \d|"
    r"зробимо|зроблю|можемо|можу|звісно|звичайно|без проблем|гарантую|обіцяю|домовились|так, ми|точно|десь|приблизно)\b", re.I)
WRAP_CUE = ["anything else", "wrap up", "wrap this up", "to sum up", "let's sum up", "next steps", "before we finish",
            "before we go", "same time next week", "last thing", "one last", "we're almost out of time", "out of time",
            "що далі", "підсумуємо", "наступні кроки", "до наступного", "на цьому все", "перед тим як закінчити",
            "ще щось", "останнє питання", "час закінчувати"]

# PB-252 (owner 15.12, the client sync of 08.12): the PM's own words against the general limits and the Sheet's red
# lines, one card per point, once a call. The red line's words were Ukrainian and the call English, so it never matched;
# its kinds (numbers, hours, dates) are points of their own now, matched by the value the PM names in any language.
# Text matching only, no model call; the card shows the Sheet's words or a fixed text, never the PM's.
BEST_HOLD_S = 600.0               # the best outcome card is not spent in the first 10 minutes of the call
PM_NEG = re.compile(r"\b\w+n['’]t\b|\b(?:cannot|can not|will not|do not|not|never|no way|unable)\b|"
                    r"(?<!\w)(?:не|ніколи|жодн\w*)(?!\w)", re.I | re.U)
PM_ASKED = re.compile(r"\?\s*$")
# a negation that refuses nothing ("Don't worry, we'll have it by Friday"), or that bounds a promise ("no later than")
PM_NEG_IDIOM = re.compile(r"\b(?:don['’]?t|do not) worry\b|\bno worries\b|\bnot a problem\b|\bnot only\b|\bwhy not\b|"
                          r"\bif not\b|\b\w+n['’]t take (?:more|longer) than\b|\b(?:no|not) (?:more|later|longer) than\b|"
                          r"не хвилюйте?с[ья]|не переживайте|не проблема|чом би й ні|не пізніше|не більше|не довше",
                          re.I | re.U)
# sentences (a dot inside "5.5" or "11.12" is no end) and their clauses (a comma inside "5,000" splits nothing)
_PM_SENT = re.compile(r"(?:[^.;!?]|[.;!?](?=\S))+[.;!?]*")
_PM_CLAUSE = re.compile(r"(,\s+|\s+(?:but|although|though|але|проте|однак)\s+)", re.I | re.U)


def _pm_negated(clause: str) -> bool:
    return bool(PM_NEG.search(PM_NEG_IDIOM.sub(" ", clause)))


def _pm_sentences(text: str) -> list[str]:
    return [m.group(0) for m in _PM_SENT.finditer(text or "") if not PM_ASKED.search(m.group(0))]


# PB-252 review r2: a clause that puts the answer off is no promise ("Let me check with the team, and I will come back with
# a date", Pacenote's own ready phrases); it names no price or hours of its own
PM_DEFER = re.compile(
    r"\b(?:come|get|circle) back (?:to (?:you|us) )?with\b|\bget back to (?:you|us)\b|\bcheck (?:it |this |that )?with "
    r"(?:the|my|our) team\b|\bestimate (?:it |this |that |them )?(?:separately|first)\b|"
    r"\bsend (?:you |over )?(?:an?|the) (?:estimate|quote)\b|\b(?:an?|the) estimate first\b|"
    r"(?<!\w)(?:повернус[яь]|повернемос[яь]|повернутис[яь]|повернусь)\s+з|звір\w*\s+з\s+командою|"
    r"оцінимо(?:\s+це)?\s+окремо|надішлемо\s+оцінку", re.I | re.U)
# weaker cues put the answer off only when the clause names no value or act of its own ("Sure, we'll take a look at it
# and have it ready by Friday" is a date promise)
PM_DEFER_SOFT = re.compile(
    r"\b(?:look|have a look|take a look) (?:at|into) (?:it|this|that)\b|"
    r"\b(?:let['’]s|let me|we will|we['’]ll|i will|i['’]ll)\s+(?:first\s+)?(?:agree|confirm|align|double-check)\b|"
    r"\b(?:after|before|until|once) (?:the|an|our|we (?:have|do) the) estimate\b|\blater\b|"
    r"\b(?:walk (?:you |them )?through|go (?:through|over)|talk (?:about|through)|discuss)\b|"
    r"(?<!\w)(?:пізніше|обговоримо|обговорити|пройдемося)(?!\w)|"
    r"(?<!\w)(?:після|до) оцінки|(?<!\w)оцінимо(?!\w)|подивитис[яь]|подивимос[яь]|"
    r"давайте\s+(?:спершу\s+)?(?:погодимо|підтвердимо|звіримо|уточнимо)", re.I | re.U)


def pm_defers(text: str) -> bool:
    """Any clause of the line that puts the answer off (a card by meaning cannot tell which clause it matched)."""
    return bool(PM_DEFER.search(text or "") or PM_DEFER_SOFT.search(text or ""))


_PM_AND_SUBJ = re.compile(r"\s+(?:and|і|й|та)\s+(?:then\s+|тоді\s+|потім\s+)?(?=(?:we|i|ми|я)(?:['’]ll|['’]d)?(?!\w)|"
                          r"(?:зробимо|зроблю|здамо|здам|доставимо|передамо|запустимо)(?!\w))", re.I | re.U)


def _pm_put_off(cl: str) -> bool:
    if PM_MONEY.search(cl) or PM_HOURS.search(cl):
        return False                           # "I'll come back with an estimate of 5,000 dollars" names the price
    if PM_DEFER.search(cl):
        return True
    acts_of_its_own = any(rx.search(cl) for rx in (PM_ADD, PM_PROD_ACT, PM_LONG))
    if PM_ANSWER_VERB.search(cl) and not any(d for _, d in pm_acts(cl)) and not acts_of_its_own:
        return True                            # review r5: "We'll come back to you on the timeline next week"
    return bool(PM_DEFER_SOFT.search(cl)) and not (pm_date_delivery(cl) or acts_of_its_own)


def pm_clauses(text: str) -> list[str]:
    """PB-252 review r1: the clauses of a PM line that may hold a promise: never a question sentence, never a clause with a
    negation ("Sorry, I can't promise a timeline yet" refuses; "Don't worry, we'll have it by Friday" promises). A
    negation carries over the comma pieces after it ("I can't promise Friday, January 15") until a "but" or a piece with
    a promise of its own. Review r2: never a clause that puts the answer off, unless it names a price or hours itself."""
    out = []
    for s in _pm_sentences(text):
        parts, neg = _PM_CLAUSE.split(s), False
        for i in range(0, len(parts), 2):
            cl = parts[i]
            if i and "," not in parts[i - 1]:
                neg = False                    # "..., but we'll have it by Friday"
            if _pm_negated(cl):
                neg = True
                continue
            if neg and not PROMISE_CUE.search(cl):
                continue
            neg = False
            # review r3: "I'll check with the team and we'll deliver it by Friday" promises Friday; a hard deferral
            # drops only its own part, up to an "and" with a new subject
            for sub in (_PM_AND_SUBJ.split(cl) if PM_DEFER.search(cl) else [cl]):
                if sub.strip() and not _pm_put_off(sub):     # "I will come back with a date"
                    out.append(sub)
    return out


def pm_refuses(text: str) -> bool:
    """Any negated clause in the line: a card found by meaning cannot tell which clause it matched, so a red line by
    meaning never fires on a line that refuses something ("Of course, we won't add anything new in Phase 2")."""
    return any(_pm_negated(cl) for s in _pm_sentences(text) for cl in _PM_CLAUSE.split(s)[::2])
_CUR = r"(?:usd|dollars?|bucks|euros?|eur|pounds?|грн|гривень|гривні|гривня|долар\w*|євро)"
_NUMW = r"(?:\d+(?:[.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|a couple of|a few|" \
        r"один|одна|дві|два|три|чотири|п['’ʼ]?ять|десять|кілька|пару)"
# PB-252 review r4: a bare number ("by 11.12", "by the 15") is a date only when the clause ends after it or a time word
# follows (an allow-list, never a list of excluded units: "by 1.5 seconds", "by 1.5 GB", "by the 3 of us" are no dates)
_DATE_END = (r"(?=\s*(?:[,;:!?)]|\.(?!\d)|$)|\s+(?:at the latest|latest|eod|cob|end of (?:the )?day|in the (?:morning|"
             r"afternoon|evening)|tonight|for sure|as (?:agreed|planned|promised)|this year|next year|"
             r"at \d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)|о \d{1,2}[:.]\d{2}|максимум|найпізніше|включно|"
             r"вранці|зранку|ввечері|до вечора|цього року|наступного року|як домовлял\w*)(?!\w))")
PM_DATE = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|"
    r"january|february|march|april|june|july|august|september|october|november|december|"
    r"next (?:week|month)|this (?:week|month)|end of (?:the )?(?:day|week|month|year|sprint)|"
    r"(?:within|in) " + _NUMW + r" (?:days?|weeks?|months?)|by the \d{1,2}(?:st|nd|rd|th)|by the \d{1,2}(?!\d)" + _DATE_END + r"|\d{1,2}(?:st|nd|rd|th) of|"
    r"понеділ\w*|вівтор\w*|серед[ауиі]|четвер\w*|п['’ʼ]?ятниц\w*|субот\w*|неділ\w*|завтра|"
    r"наступного (?:тижня|місяця)|цього (?:тижня|місяця)|до кінця (?:дня|тижня|місяця|року|спринту)|"
    r"(?:за|через) " + _NUMW + r" (?:дн\w*|тиж\w*|місяц\w*)|"
    # review r3: real month forms only ("червона", "жовтий" are colours)
    r"(?:січ|берез|квіт|трав|черв|лип|серп|верес|жовт|груд)(?:ень|ня|ні|нем)|лют(?:ий|ого|ому|им)|листопад(?:а|і|ом)?)\b|"
    # review r3: a number with a dot or a slash is a date only after a time word and when it can be a day and a month
    # ("by 11.12", "до 11.12", "on 12/25"); "24/7 support", "version 2.5", "50/50", "by 2.5x" are no dates
    r"(?<!\w)(?:by|on|until|till|before|due|до|на|по)\s+(?:the\s+)?(?!24/7)"
    r"(?:(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])|(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01]))"
    r"(?:[./](?:\d{4}|\d{2})(?!\d))?"          # "by 15.01.2027", "by 12/25/2026"
    r"(?![\d/]|\.\d|\w)" + _DATE_END, re.I | re.U)
# an amount needs its currency ("ten thousand users" is no price)
PM_MONEY = re.compile(r"[$€£]\s?\d|\b\d[\d,.]*\s?(?:k\s+)?" + _CUR + r"(?!\w)|\b(?:" + _NUMW + r"|\d+)\s+(?:thousand|hundred|"
                      r"тисяч\w*|сот\w*)\s+" + _CUR + r"(?!\w)", re.I | re.U)
# PB-252 review r5, r6: a date spends the dates point unless the act it belongs to only answers or thinks. The closed
# class is the answer acts (reply, confirm, review, discuss, a quote or an estimate, our own recap, the next meeting,
# think, plan it, prepare the questions, tell, ask, be away); any other promised act with a date delivers, also one on
# no list ("We'll add SSO by Friday"). PM_DELIVER below only tells a delivery word that starts a new act from the object
# of an answer act ("review it and fix it" against "review the fix"). One pass over the clause gives each act its
# class: a delivery word right after an answer
# act is that act's object ("review the fix", "a call about the launch"), unless "and", "then" or a new subject comes
# between ("We'll review it and fix it by Friday"); a state ("ready", "done", "готово") takes the class of the act
# before it ("have the roadmap ready" delivers, "have the estimate ready" answers). The act nearest before the date
# decides ("We'll fix it and get back to you by Friday" is a reply date); with none before it, the first one after it
# ("Tomorrow we'll fix it"), both within the part of the clause the date is in ("check it and add SSO by Friday"). A
# part with no listed act delivers when its clause promises (see pm_date_delivery).
PM_DELIVER = re.compile(
    r"\b(?:deliver\w*|ship|ships|shipped|shipping|fix|fixed|fixing|finish\w*|complet\w*|releas\w*|launch\w*|deploy\w*|"
    r"run(?!\s+(?:it|this|that|them)\s+(?:by|past)\b)(?!\s+through\b)|running|migrat\w*|build|built|building|"
    r"implement\w*|roll(?:ed|ing)? (?:it |this |that )?out|hand(?:ed)? (?:it |this |that )?over|"
    r"wrap (?:it |this |that )?up|go live|do (?:it|this|that|them|everything|all of it|the rest|the work)|"
    r"get (?:it|this|that|them|everything) (?:done|ready|finished|fixed)|"
    r"have (?:it|this|that|them|everything|all of it))\b|(?<!the )\bstart(?:s|ing)?\b(?!\s+of\b)|"
    r"(?<!\w)(?:зроб\w*|здам\w*|здати|здаємо|здасте|доставим\w*|доставлю|передам\w*|запуст\w*|випуст\w*|виправ\w*|"
    r"пофікс\w*|закінч\w*|заверш\w*|реаліз\w*|задепло\w*|розгорн\w*|почн\w*|почати|мігру\w*|налашту\w*)(?!\w)",
    re.I | re.U)
PM_DELIVER_STATE = re.compile(r"\b(?:ready|done|in place)\b|(?<!\w)готов\w*(?!\w)", re.I | re.U)
# the answer verbs: a clause whose only acts are these answers and promises nothing (a red line's topic named in it,
# "We'll come back to you on the timeline next week", spends no point either)
_ANSWER_VERB = (
    r"\b(?:come|get|circle) back\b|\blet (?:you|them|us|everyone) know\b|\bconfirm(?:s|ed|ing)?\b|"
    r"\breview(?:s|ed|ing)?\b|\bgo (?:over|through)\b|\bwalk (?:you |them )?through\b|\bdiscuss(?:es|ed|ing)?\b|"
    r"\blook (?:at|into)\b|\b(?:take|have) a look\b|\brepl(?:y|ies|ied)\b|\brespond\w*|\b(?:update|ping) (?:you|us|them)\b|"
    r"(?<!\w)(?:поверн\w*|підтверд\w*|переглян\w*|обговор\w*|подивим\w*|подивитис\w*|да(?:м|мо) знати|повідом\w*)(?!\w)")
PM_ANSWER_VERB = re.compile(_ANSWER_VERB, re.I | re.U)
PM_ANSWER_ACT = re.compile(
    _ANSWER_VERB + r"|\bcheck(?:s|ed|ing)?\b|\btalk(?:s|ed|ing)?\b|\banswers?\b|\bresponse\b|\bfeedback\b|"
    r"\bestimat\w*|\bquot(?:e|es|ed)\b|\bproposal\b|\bcalls?\b|\bmeeting\b|\bmeet\b(?!\s+(?:the|this|that|our|your)\b)|"
    r"\bsync\b|\bspeak\b|\bchat\b|\bcatch up\b|\breconnect\b|"
    # our own follow-up material counts only after the verb that sends it ("fix the invite link" is work)
    r"\b(?:send|share|email|mail|forward|drop)\b[^.?!]*?\b(?:recap|notes|summary|e-?mail|deck|slides|agenda|invite|"
    r"invitation|link|minutes|follow-?up)\b|"
    r"(?<!\w)(?:надішлю|надішлемо|скину|скинемо)[^.?!]*?(?:підсум|нотатк|лист|посилан|запрошен|агенд)|"
    r"(?<!\w)(?:відпові\w*|оцін\w*|зідзвон\w*|зустр\w*|поговор\w*|созвон\w*|синк\w*|пройдемос\w*|звір\w*)(?!\w)|"
    # review r6: the material named first and sent after ("fix the agenda and send it tomorrow")
    r"\b(?:recap|notes|summary|deck|slides|agenda|invite|invitation|minutes|follow-?up)\b[^.?!]*?"
    r"\b(?:send|share|email|mail|forward|drop)\s+(?:it|them|this|that)\b|"
    # review r6: the closed "think, plan, prepare the questions, tell, ask, be away" class
    r"\bthink (?:about|it over|over|it through)\b|\bplan (?:it|this|that|them|for)\b|\bprepare\b[^.?!]*?\bquestions\b|"
    r"\bping\b|\bmention (?:it|this|that)\b|\bbring (?:it |this |that )?up\b|"
    r"\bask (?:the|them|him|her|around|internally|our|my|your)\b|\btell (?:you|them|us|everyone)\b|\bbe in touch\b|"
    r"\bsee you\b|\b(?:i|we)(?:['’]ll| will) (?:be (?:back|out|away|off|on (?:vacation|holiday|leave))|see|wait)\b|"
    r"\bwait(?:s|ed|ing)?\b|\bknow more\b|\b(?:have|get) more (?:details|info\w*|news|clarity)\b|"
    r"\bneed\b[^.?!]*?\bfrom (?:you|them|your|their)\b|\b(?:agree|align)\b(?!\s+to\b)|\bdouble-check\b|"
    r"\brun (?:it |this |that |them )?(?:by|past|through)\b|"
    r"\bsend (?:you |them |us )?(?:an?|the) (?:update|status)\b|"
    r"(?<!\w)(?:подума\w*|погугл\w*|сплану\w*|спита\w*|скаж(?:у|емо)|на зв['’ʼ]язку|погод\w*|уточн\w*|почека\w*|"
    # rescope 16.12: the Ukrainian "we'll see" and "we'll know more", as in English
    r"побачимо|знатимемо)(?!\w)",
    re.I | re.U)
# what makes a delivery word after an answer act a new act of its own
_PM_NEW_ACT = re.compile(r"\b(?:and|then|we|i)\b|(?<!\w)(?:і|й|та|потім|тоді|ми|я)(?!\w)", re.I | re.U)


def pm_acts(cl: str) -> list[tuple[int, bool]]:
    """Review r5: the acts of a clause in order, each (position, delivers). An answer act stands where it ends ("send
    the release notes" ends on "notes", after "release")."""
    toks = sorted([(m.start(), m.end(), "D") for m in PM_DELIVER.finditer(cl)]
                  + [(m.start(), m.end(), "A") for m in PM_ANSWER_ACT.finditer(cl)]
                  + [(m.start(), m.end(), "S") for m in PM_DELIVER_STATE.finditer(cl)])
    out, last, last_end = [], None, 0
    for s, e, k in toks:
        if k == "A":
            cls, pos = False, e - 1
        elif k == "D":
            cls, pos = not (last is False and not _PM_NEW_ACT.search(cl[last_end:s])), s
        else:
            cls, pos = (True if last is None else last), s
        out.append((pos, cls))
        last, last_end = cls, max(last_end, e)
    return sorted(out)


# review r6: "and" or "then" before a new verb starts a new act ("We'll check it and add SSO by Friday"), never before
# an object ("review the fix and the release")
_PM_ACT_SPLIT = re.compile(
    r"\b(?:and(?:\s+then)?|then)\s+(?!(?:the|a|an|our|your|their|its|this|that|these|those|my|his|her|some|all|any|"
    r"more|other|\d+)\b)(?=[a-z])|"
    r"(?<!\w)(?:і|й|та|потім|тоді)\s+(?:ми\s+|я\s+)?(?=[\w'’ʼ]+(?:мо|ю|ам)(?!\w))", re.I | re.U)
def _pm_promises(s: str) -> bool:
    """Review r6: a first person promise in this text itself ("Sure. The office is closed on Friday" promises nothing)."""
    return bool(PROMISE_CUE.search(s) or PM_VALUE_CUE.search(s) or PM_DATE_CUE.search(s))


def pm_date_delivery(cl: str) -> bool:
    """Review r6: a date in this clause spends the dates point unless the act it belongs to is an answer or a "think,
    tell, ask, wait" act. The act is the listed one nearest before the date in its part of the clause; with none before
    it, a promise before the date is an act of its own ("We'll add SSO by Friday for the sync" delivers), else the first
    listed act after the date decides ("Tomorrow we'll fix it", "On Friday we'll have a call"). A part with no listed act
    delivers when the clause promises."""
    acts = pm_acts(cl)
    cuts = [0] + [m.start() for m in _PM_ACT_SPLIT.finditer(cl)] + [len(cl) + 1]
    for d in PM_DATE.finditer(cl):
        lo = max(c for c in cuts if c <= d.start())
        hi = min(c for c in cuts if c > d.start())
        part = [a for a in acts if lo <= a[0] < hi]
        before = [a for a in part if a[0] < d.start()]
        after = [a for a in part if a[0] >= d.end()]
        if before:
            act = before[-1]
        elif _pm_promises(cl[lo:d.start()]):
            act = (d.start(), True)
        else:
            act = after[0] if after else None
        if act is not None:
            if act[1]:
                return True
        elif _pm_promises(cl):
            return True
    return False
PM_HOURS = re.compile(r"\b" + _NUMW + r"\s*(?:-\s*\d+\s*)?(?:hours?|hrs?|годин\w*)\b", re.I | re.U)
# more than about 2 hours of work: 3+ hours, two or more days, a week, a full day (never "once a day", "one day")
PM_LONG = re.compile(r"\b(?:\d*[2-9]|1\d|two|three|four|five|six|seven|eight|nine|ten|a couple of|a few|several)\s+"
                     r"(?:days?|weeks?|sprints?)\b|(?<!once )(?<!twice )(?<!per )(?<!times )\ba (?:full |whole )?week\b|"
                     r"\b(?:a|one) (?:full|whole) day\b|\b(?:[3-9]|[1-9]\d+)\s*(?:hours?|hrs?)\b|"
                     r"(?:^|\s)(?:два дні|три дні|кілька днів|пару днів|цілий день|тиждень|тижні|[2-9]\s*дн\w*)(?!\w)|"
                     r"\b(?:[3-9]|[1-9]\d+)\s*годин\w*", re.I | re.U)
PM_PAID = re.compile(r"\b(?:price|pricing|cost|costs|paid|pay|invoice|bill|billed|charge|charged|rate|quote|estimate\w*|"
                     r"change request|\bcr\b|budget)\b|ціна|ціну|вартіст\w*|оплат\w*|рахун\w*|інвойс\w*|оцін\w*|бюджет\w*",
                     re.I | re.U)
PM_ADD = re.compile(r"\b(?:we|i)(?:'ll| will| can| could| would)?\s+(?:also\s+|just\s+)?(?:add|include|throw in|squeeze in|"
                    r"build|cover)\b[^.?!]*\b(?:too|as well|also|for you|extra)\b|"
                    r"\b(?:sure|yes|of course|no problem)[, ]+(?:we|i)(?:'ll| will| can)\s+(?:also\s+)?(?:add|include|do that too)\b|"
                    r"\blet'?s (?:also )?(?:add|include) (?:it|that|this)\b|(?:^|\s)(?:додамо|додам|включимо|теж зробимо|"
                    r"зробимо і це|зробимо й це|зробимо також)(?!\w)", re.I | re.U)
PM_HEDGE = re.compile(r"\bestimat\w*|\bseparate\w*|\bchange request\b|\bcr\b|\bquote\b|\bextra cost\b|\bpaid\b|"
                      r"оцін\w*|окремо|окрем\w*|запит на зміну", re.I | re.U)
# PB-252 review r1: the act must be done on their production (its object or its place), not near the word: "I'll update you
# on the production incident" is a status line. Ukrainian "на проді" is inflected, never the bare "прод".
_ACT_EN = r"(?:change|delete|remove|drop|run|deploy|migrate|restart|update|patch|fix|truncate|wipe|reset|clean|edit|modify|" \
          r"push|rerun|re-run)\w*"
_ACT_UK = r"(?:змін\w*|видал\w*|запуст\w*|задепло\w*|перезапуст\w*|онов\w*|почист\w*|прожен\w*|прогон\w*|виправ\w*)"
_PROD_EN = r"(?:prod|production|live (?:db|database|server|system|environment|data))\b" \
           r"(?!\s+(?:incident|issue|outage|bug|problem|status|logs?|metrics|dashboards?)\b)"
_PROD_UK = r"(?:прод|проді|проду|продакшн\w*|продакшен\w*|бойов\w*)(?!\w)"
# an English act is a verb only after a subject or a modal ("we can delete", "I'll run"), never "the fix is in production"
_ACT_BY = r"\b(?:i|we|i['’]ll|we['’]ll|can|could|will|would|let['’]s|let me|to|gonna|just|also)\s+(?:\w+\s+)?" + _ACT_EN
PM_PROD_ACT = re.compile(
    _ACT_BY + r"(?:\s+\S+){0,6}?\s+(?:on|in|to|from|at|against|into)\s+(?:the\s+|your\s+|their\s+|our\s+)?" + _PROD_EN
    + r"|" + _ACT_BY + r"(?:\s+(?:up|out|over|down))?\s+(?:the\s+|your\s+|their\s+|those\s+|these\s+|that\s+|this\s+)?"
    + _PROD_EN
    + r"|(?<!\w)" + _ACT_UK + r"(?:\s+\S+){0,5}?\s+(?:на|в|у)\s+(?:\S+\s+)?" + _PROD_UK
    + r"|(?<!\w)(?:на|в|у)\s+" + _PROD_UK + r"(?:\s+\S+){0,3}?\s+" + _ACT_UK, re.I | re.U)
PM_STATUS = re.compile(r"\b(?:update|keep|ping)\s+(?:you|us|them|everyone|everybody|the team|you all)\b|"
                       r"(?:оновлю|оновимо|інформуватиму|інформуватимемо)\s+(?:вас|тебе)", re.I | re.U)
# a negation right before the blame takes nothing ("it isn't our fault"); elsewhere in the line it does not cancel it
PM_BLAME_NOT = re.compile(r"(?:\bnot|n['’]t|\bnever|(?<!\w)не)\s+(?:\S+\s+){0,2}$", re.I | re.U)
PM_AGREED = re.compile(r"\bas (?:agreed|planned)\b|\b(?:per|by|in) the (?:agreed )?plan\b|за планом|як домовил\w*", re.I | re.U)
PM_BLAME = re.compile(r"\b(?:my|our) (?:fault|mistake|bad|bug|screw-?up)\b|\bthat'?s on (?:us|me)\b|"
                      r"\bwe (?:messed|screwed) (?:it )?up\b|\bwe (?:broke|caused) (?:it|that|this)\b|"
                      r"\b(?:i|we) (?:take|accept) (?:the |full )?(?:blame|responsibility)\b|\bwe(?:'re| are) to blame\b|"
                      r"(?:моя|наша) (?:вина|помилка)|ми (?:винні|зламали|накосячили)|я (?:винен|винна)|це на нас", re.I | re.U)
PM_IFRCA = re.compile(r"\b(?:if|whether)\b|(?:^|\s)(?:якщо|чи)(?!\w)", re.I | re.U)
PM_RCA = re.compile(r"\b(?:rca|root cause)\b", re.I | re.U)    # review r2: "no need for an RCA" holds nothing
# the kinds of a red line, from its label, text and keywords (both languages)
RED_KINDS = (("money", re.compile(r"\b(?:prices?|pricing|costs?|budgets?|money|figures|numbers|rates?|amounts?|discounts?)\b|"
                                  r"цін\w*|цифр\w*|бюджет\w*|грош\w*|вартіст\w*|ставк\w*|сум[аиу]\b|знижк\w*", re.I | re.U)),
             ("hours", re.compile(r"\bhours?\b|годин\w*", re.I | re.U)),
             ("date", re.compile(r"\b(?:dates?|deadlines?|timelines?|eta)\b|(?<!\w)дат[аиуі]?(?!\w)|термін\w*|строк\w*|"
                                 r"дедлайн\w*", re.I | re.U)))


# PB-252 review r2: a hedge right after a negation is the violation itself ("no charge", "free of charge", "without a CR",
# "we won't bill you", "not in the plan", "no need for an RCA", "без оплати"), never a hedge
PM_HEDGE_NOT = re.compile(r"(?:\bno|\bnot|n['’]t|\bnever|\bwithout|\bfree of|(?<!\w)без|(?<!\w)не|(?<!\w)ні)\s+(?:\S+\s+){0,2}$|"
                          r"\bno need (?:for|of)\s+(?:\S+\s+)?$", re.I | re.U)
# a value named without "we will" ("It will cost 5k dollars", "We should be able to deliver by the 15th")
PM_VALUE_CUE = re.compile(r"\b(?:it|that|this)(?:['’]ll| will| would| should)\s+(?:cost|come to|take|be ready)\b|"
                          r"\bshould be able to\b|\b(?:we|i) should (?:have|deliver|ship|finish|be done)\b", re.I | re.U)
# review r6, the dates point only: "It will be live by Friday", "You will get it by Friday", "Let's say we deliver it",
# the Ukrainian "we will" forms ("Додамо це до п'ятниці")
PM_DATE_CUE = re.compile(r"\b(?:it|that|this|the \w+)(?:['’]ll| will) be (?:live|ready|done|out|deployed|shipped|released|"
                         r"on (?:staging|production|prod))\b|"
                         r"\byou(?:['’]ll| will) (?:get|have|see|receive) (?:it|them|this|that|the \w+)\b|"
                         r"\blet['’]?s say (?:we|i)\b|(?<!\w)[а-яіїєґ'’ʼ]{2,}(?:имо|емо|амо)(?!\w)", re.I | re.U)
# PB-286: the short answer "Yes, by Friday." splits at its comma and names no act. An agreement word and a deadline
# ("by", "before", "no later than", "не пізніше" and a date) with nothing else in the sentence is a date promise; "Sure, on
# Friday" (a meeting day), "Yes, by email" and "Yes, by Friday we'll know more" are not. Review r1: never a bare "до"
# ("Так, до завтра!", "Так, до понеділка" say goodbye in the same words, whatever the punctuation).
PM_DATE_YES = re.compile(
    # never "ok", "добре", "гаразд", "домовились": "OK, by Friday" echoes the client, "Добре, до понеділка!" is goodbye
    r"^\s*(?:yes|yeah|yep|yup|sure|deal|agreed|absolutely|definitely|of course|no problem|"
    r"так|звісно|звичайно|без проблем)[\s,!.]+"
    r"(?P<rest>(?:by|before|no later than|не пізніше)\s.+?)[\s.!]*$", re.I | re.U)
_PM_DATE_FILL = re.compile(r"(?<!\w)(?:by|before|no later than|the|at the latest|latest|до|не пізніше|найпізніше|"
                           r"максимум|включно)(?!\w)", re.I | re.U)


def pm_date_yes(text: str) -> bool:
    """PB-286: a sentence of the PM's line that is only "yes" and a deadline (never a question: _pm_sentences); the
    transcript may cut it in two ("Yes. By Friday."). Review r1: an answer, a deferral or a plan to think it over
    anywhere else in the line takes the date (PB-252 ANSWER, THINK: "I'll ask the team. Yes, by Friday.")."""
    t = text or ""
    ms = list(_PM_SENT.finditer(t))
    for a, b in [(m, m) for m in ms] + list(zip(ms, ms[1:])):
        s = (t[a.start():a.end()].strip() + " " + t[b.start():b.end()].strip()) if a is not b else a.group(0).strip()
        if "?" in s:
            continue                           # a question, also one of the two joined sentences
        m = PM_DATE_YES.match(s)
        if m and PM_DATE.search(m["rest"]) and not re.sub(r"[\s,.!]", "", _PM_DATE_FILL.sub(" ", PM_DATE.sub(" ", m["rest"]))):
            rest = t[:a.start()] + " " + t[b.end():]
            return not (PM_ANSWER_ACT.search(rest) or pm_defers(rest))
    return False


def _pm_hedged(rx: "re.Pattern", text: str) -> bool:
    """A hedge (a price, an estimate, the plan, an RCA) that is not negated right before it."""
    return any(not PM_HEDGE_NOT.search(text[:m.start()]) for m in rx.finditer(text))


RED_ESTIMATE_WORD = re.compile(r"(?:estimat|оцін)", re.I | re.U)


def pm_rule_hit(rule: str, text: str) -> bool:
    """PB-252: does the PM's line cross this point? Owner 15.12: scope given away = agreeing to something new without
    "we will estimate" or "separately"; free work = more than about 2 hours with no price, CR or estimate; the client's
    production = changing, deleting or running something there outside the agreed plan; self-blame = taking the
    blame before an RCA. Only the clauses that are not negated, not a question and not put off count (review r1, r2: a
    refusal or a deferral must not take the once-a-call point); the hedges ("separately", a price, "as agreed", "if")
    count anywhere in the line, but not when negated ("no charge", "without a CR": review r2)."""
    t = text or ""
    if rule == "blame":     # a negation only right before the blame cancels it ("our fault that we didn't test it")
        return not PM_IFRCA.search(t) and not _pm_hedged(PM_RCA, t) and any(not PM_BLAME_NOT.search(s[:m.start()])
                                                   for s in _pm_sentences(t) for m in PM_BLAME.finditer(s))
    if rule == "date" and pm_date_yes(t):
        return True                            # PB-286: "Yes, by Friday."
    cls = pm_clauses(t)
    said = ", ".join(cls)
    if not said:
        return False
    cue = PROMISE_CUE.search(said) or PM_VALUE_CUE.search(said)
    if rule == "date":
        return bool((cue or PM_DATE_CUE.search(said)) and any(pm_date_delivery(cl) for cl in cls))
    if rule in ("money", "hours"):
        return bool((PM_MONEY if rule == "money" else PM_HOURS).search(said) and cue)
    if rule == "scope":
        return bool(PM_ADD.search(said) and not _pm_hedged(PM_HEDGE, t))
    if rule == "free":
        return bool(PM_LONG.search(said) and PROMISE_CUE.search(said) and not _pm_hedged(PM_PAID, t))
    if rule == "prod":
        return bool(PM_PROD_ACT.search(PM_STATUS.sub(" ", said)) and PROMISE_CUE.search(said)
                    and not _pm_hedged(PM_AGREED, t))
    return False


LIMIT_PRESETS = ("sales_intro", "upsell", "repeat_call", "client_sync")   # the client calls of rules/meeting-sheet.yaml
PM_LIMITS = {   # id: (gist en, gist uk, phrase en, phrase uk)
    "date": ("Limit: no dates before the estimate", "Ліміт: без дат до оцінки",
             "Let me check with the team, and I will come back with a date.",
             "Дозвольте звірити з командою, і я повернуся з датою."),
    "scope": ("Limit: new scope only with an estimate", "Ліміт: новий скоуп лише з оцінкою",
              "We can look at it; we will estimate it separately.", "Можемо подивитися; оцінимо це окремо."),
    "free": ("Limit: long work needs a price, a CR or an estimate", "Ліміт: довга робота лише з ціною, CR або оцінкою",
             "That is a bigger piece of work; we will send an estimate first.",
             "Це більший обсяг роботи; спершу надішлемо оцінку."),
    "prod": ("Limit: their production only by the agreed plan", "Ліміт: їхній прод лише за погодженим планом",
             "Let's agree the plan and the window first, then we do it on production.",
             "Давайте спершу погодимо план і вікно, тоді зробимо це на проді."),
    "blame": ("Limit: no blame before the RCA", "Ліміт: без визнання вини до RCA",
              "Let's confirm the cause in the RCA first, and we will come back with the findings.",
              "Давайте спершу підтвердимо причину в RCA, і ми повернемося з висновками."),
}
LIMIT_PHRASES = {k: {"en": v[2], "uk": v[3]} for k, v in PM_LIMITS.items()}
LIMIT_PHRASES.update(money={"en": "Let me come back with the numbers after the estimate.",
                            "uk": "Дозвольте повернутися з цифрами після оцінки."},
                     hours={"en": "Let me come back with the hours after the estimate.",
                            "uk": "Дозвольте повернутися з годинами після оцінки."})


def red_kinds(f: dict) -> list[str]:
    """The kinds of value a red line forbids to name (money, hours, date), from its label, text and keywords."""
    about = " ".join([_s(f.get("label")), _s(f.get("text"))] + [_s(k) for k in f.get("keywords") or []])
    return [k for k, rx in RED_KINDS if rx.search(about)]


def limit_cards(sheet: dict, taken: set) -> list[dict]:
    """PB-252: the general limits, on the client calls of the Sheet; a kind the Sheet's red lines already watch (taken)
    is that point, one card, not two."""
    if _s(sheet.get("preset")) not in LIMIT_PRESETS and _s(sheet.get("audience")) != "client":
        return []
    uk = sheet_lang(sheet) == "uk"
    return [{"id": "pm-" + k, "triggers": [], "pm_rule": k, "on": "me", "level": "red", "once": True, "sheet": True,
             "sheet_fact": "",
             "gist": v[1] if uk else v[0], "phrases": LIMIT_PHRASES[k], "note": "Pacenote", "cooldown_s": 1e9}
            for k, v in PM_LIMITS.items() if k not in taken]


def focus_cards(sheet: dict) -> list[dict]:
    """PB-252: derive.py's My focus cards. With a Sheet the derived copies are dropped (drop_derived) and the recorder
    made none of its own, so "Phase 2" said by the client three times showed nothing on 08.12. Same triggers, side and
    cooldown as derive.py. (Overview, Objections and Competitors are dropped the same way; not restored here.)"""
    out = []
    for f in sheet_block_facts(sheet, "my_focus"):
        trig = [_s(k).lower() for k in f.get("keywords") or [] if len(_s(k)) >= 4][:6] \
            or ([_s(f.get("label")).lower()] if len(_s(f.get("label"))) >= 4 else [])
        if not trig:
            continue
        out.append({"id": "ms-" + _s(f.get("id")), "triggers": trig, "on": "them", "level": "yellow", "sheet": True,
                    "sheet_fact": _s(f.get("id")),
                    "gist": (_s(f.get("label")) + ": " if _s(f.get("label")) else "") + _s(f.get("text"))[:140],
                    "note": sheet_source_note(sheet, f.get("source_ids")), "cooldown_s": 300.0})
    return out


def _iso_ts(v) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def load_sheet(path: Path) -> dict | None:
    """The Meeting Sheet next to the transcript, or None (missing, half-written, not a sheet). Never raises."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict) or not str(data.get("schema", "")).startswith("pacenote.sheet/"):
        return None
    if not isinstance(data.get("blocks"), list):
        return None
    return data


def sheet_blocks(sheet: dict, btype: str) -> list[dict]:
    return [b for b in sheet.get("blocks") or [] if isinstance(b, dict) and b.get("type") == btype
            and b.get("visible", True) is not False]


def sheet_block_facts(sheet: dict, btype: str) -> list[dict]:
    out = []
    for b in sheet_blocks(sheet, btype):
        for f in b.get("facts") or []:
            if isinstance(f, dict) and _s(f.get("text")) and f.get("status") not in SHEET_SKIP_STATUS \
                    and f.get("diff") != "gone" and not f.get("superseded_by"):
                out.append(f)
    return out


def sheet_sources(sheet: dict) -> dict:
    return {s.get("id"): s for s in sheet.get("sources") or [] if isinstance(s, dict) and s.get("id")}


def sheet_cite(sheet: dict, source_ids) -> str:
    """"[2]" or "[1][2]" from the fact's source ids (the numbers shown in the sheet)."""
    srcs = sheet_sources(sheet)
    ns = []
    for sid in source_ids or []:
        n = (srcs.get(sid) or {}).get("n")
        if n is not None and n not in ns:
            ns.append(n)
    return "".join(f"[{n}]" for n in ns)


def sheet_source_note(sheet: dict, source_ids) -> str:
    srcs = sheet_sources(sheet)
    parts = []
    for sid in source_ids or []:
        s = srcs.get(sid)
        if s and s.get("n") is not None:
            parts.append(f"[{s['n']}] {_s(s.get('title'))}".strip())
    return "; ".join(dict.fromkeys(parts))


def sheet_lang(sheet: dict) -> str:
    return "uk" if str(sheet.get("language") or "").lower().startswith("uk") else "en"


def content_stems(text: str, stop: set, limit: int = 8) -> list[str]:
    out = []
    for w in tokens(text):
        if w in stop or len(w) < 4 or w.isdigit():
            continue
        if not any(tok_match(w, x) for x in out):
            out.append(w)
        if len(out) >= limit:
            break
    return out


def kw_hits(kws: list[str], text: str) -> int:
    toks = tokens(text)
    return sum(1 for k in kws if any(tok_match(k, t) for t in toks))


def sheet_facts(sheet: dict) -> list[dict]:
    """Fact book entries (parse_facts shape) from the sheet's fact blocks, each with its source number."""
    out = []
    for btype in SHEET_FACT_BLOCKS:
        for b in sheet_blocks(sheet, btype):
            for f in b.get("facts") or []:
                if not isinstance(f, dict) or not _s(f.get("text")) or f.get("status") in SHEET_SKIP_STATUS:
                    continue
                if f.get("diff") == "gone" or f.get("superseded_by"):
                    continue          # 0.10.0 (Meeting Sheet, round 2): an older value replaced by a newer one
                if f.get("id") == "f-header-updated":
                    continue          # PB-249: "Updated at hh:mm from <call>" is for the person, never a fact card
                cite = sheet_cite(sheet, f.get("source_ids"))
                text = _s(f.get("text"))
                if f.get("status") == "conflict" and f.get("conflict_with"):
                    text += " (conflicts with another source, check)" if sheet_lang(sheet) == "en" else " (суперечить іншому джерелу, перевір)"
                elif f.get("status") == "stale":
                    text += " (old source)" if sheet_lang(sheet) == "en" else " (старе джерело)"
                title = _s(f.get("label")) or _s(b.get("title")) or btype
                out.append({"id": "ms-" + _s(f.get("id")), "title": title, "text": (text + " " + cite).strip(),
                            "keywords": content_stems(title + " " + _s(f.get("text")), ASK_STOP, 6),
                            "source": sheet_source_note(sheet, f.get("source_ids")) or "Meeting Sheet",
                            "sheet": True, "sheet_fact": _s(f.get("id")), "block": btype})
    return out


def sheet_names(sheet: dict) -> set:
    """Words of the participants' names and companies: said all the time, so they never trigger a card."""
    out = set()
    parts = sheet.get("participants") if isinstance(sheet.get("participants"), dict) else {}
    for side in ("ours", "theirs"):
        for p in parts.get(side) or []:
            if isinstance(p, dict):
                out.update(tokens(_s(p.get("name")) + " " + _s(p.get("company"))))
    return out


def sheet_questions(sheet: dict) -> list[dict]:
    stop = ASK_STOP | sheet_names(sheet)
    return [{"id": "ms-q-" + _s(f.get("id")), "fact": _s(f.get("id")), "text": _s(f.get("text")),
             "kw": content_stems(_s(f.get("label")) + " " + _s(f.get("text")), stop, 6)}
            for f in sheet_block_facts(sheet, "questions")]


def sheet_cards(sheet: dict) -> list[dict]:
    """Cards (the Cards shape) from the sheet: "ask now" per question, a red-line warning per red line, the best
    outcome check. They match by content words ("kw", at least `kw_min` in one line), not by exact phrases."""
    uk = sheet_lang(sheet) == "uk"
    out = []
    for q in sheet_questions(sheet):
        if not q["kw"]:
            continue
        # L6 (12.11): the judge found "Ask now: <question>" + the same question twice in one card; the gist is the
        # label, the phrase the question. 3 of a question's content words when it has 4 or more (fewer early cards).
        n = len(q["kw"])
        out.append({"id": q["id"], "triggers": [], "kw": q["kw"], "kw_min": 1 if n == 1 else 2 if n <= 3 else 3,
                    "on": "any", "level": "orange", "ask": True, "sheet": True, "sheet_fact": q["fact"],
                    "gist": "Спитай зараз" if uk else "Ask now",
                    "phrase": q["text"], "cooldown_s": 3600.0})
    names = sheet_names(sheet)
    taken: set = set()
    for f in sheet_block_facts(sheet, "red_lines"):
        rid = "ms-red-" + _s(f.get("id"))
        base = {"triggers": [], "on": "me", "level": "red", "sheet": True, "sheet_fact": _s(f.get("id")), "once": True,
                "note": sheet_source_note(sheet, f.get("source_ids")), "cooldown_s": 1e9,
                "gist": ("Червона лінія: " if uk else "Red line: ")
                + short_gist((_s(f.get("label")) + ": " if _s(f.get("label")) else "") + _s(f.get("text")), 80)}
        # PB-252: each kind of value the red line forbids (money, hours, date) is a point of its own, matched by the
        # value the PM names (any language), so a price said first never spends the dates point; one card per kind
        # The topic words (a promise that names them, as before) ride on the first point; a red line of no kind
        # ("nothing new in Phase 2") is one topic point. Its keywords count in whatever language the Sheet wrote them,
        # one is enough ("phase 2" said in an English call of a Ukrainian Sheet).
        kw = content_stems(_s(f.get("label")) + " " + _s(f.get("text")), RED_STOP | names, 6)
        phr = [_s(k).lower() for k in f.get("keywords") or [] if len(_s(k)) >= 4
               and not set(tokens(_s(k))) & names][:6]
        all_kinds = red_kinds(f)
        if all_kinds:
            # review r2: "before the estimate" is the way out of the red line, not its topic ("we will send an estimate
            # first" took the once-a-call point); the kind words stay ("Sure, I can give you a fixed price")
            kw = [w for w in kw if not RED_ESTIMATE_WORD.match(w)]
            phr = [p for p in phr if not any(RED_ESTIMATE_WORD.match(w) for w in tokens(p))]
        topic = {"kw": kw, "kw_min": 1 if len(kw) <= 2 else 2, "kw_any": phr, "promise": True} if kw or phr else {}
        kinds = [k for k in all_kinds if k not in taken]
        for i, k in enumerate(kinds):
            taken.add(k)
            out.append(dict(base, id=f"{rid}.{k}", pm_rule=k, phrases=LIMIT_PHRASES.get(k), **(topic if i == 0 else {})))
        if not kinds and topic:
            # no kind, or every kind already a point of an earlier red line: this red line keeps its own topic card
            out.append(dict(base, id=rid, **topic))
    out += limit_cards(sheet, taken)
    out += focus_cards(sheet)
    # PB-258 T3: a fact card per agenda point (options, what exists, what to decide); derive.py makes the same card for
    # the cards.json fallback, and drop_derived removes that copy when the sheet is there, so this one is the only one
    for f in sheet_block_facts(sheet, "agenda"):
        v = f.get("value") if isinstance(f.get("value"), dict) else {}
        items = [f"{k}: {_s(v.get(x))}" for k, x in (("Варіанти", "options"), ("Що є", "exists"), ("Що вирішити", "decide"))
                 if uk and _s(v.get(x))] or [f"{k}: {_s(v.get(x))}" for k, x in (("Options", "options"), ("What exists", "exists"),
                                                                                  ("To decide", "decide")) if _s(v.get(x))]
        trig = [_s(k).lower() for k in f.get("keywords") or [] if len(_s(k)) >= 4][:6] or ([_s(f.get("label")).lower()] if len(_s(f.get("label"))) >= 4 else [])
        if items and trig:
            out.append({"id": "ms-ag-" + _s(f.get("id")), "triggers": trig, "on": "any", "level": "yellow", "sheet": True,
                        "sheet_fact": _s(f.get("id")), "gist": _s(f.get("label")) or short_gist(_s(f.get("text")), 80),
                        "items": items, "note": sheet_source_note(sheet, f.get("source_ids")), "cooldown_s": 3600.0})
    best = [_s(f.get("text")) for f in sheet_block_facts(sheet, "best_outcome")]
    if best:
        out.append({"id": "ms-best", "triggers": list(WRAP_CUE), "on": "any", "level": "orange", "sheet": True,
                    "best": True, "gist": ("Перед завершенням: найкращий результат" if uk else "Before you close: best outcome"),
                    "items": best[:6], "cooldown_s": 3600.0})
    return out


def sheet_agenda(sheet: dict) -> list[str]:
    # 0.10.0 (Meeting Sheet, hardening, PM decision): a preset without an agenda block: its questions feed the agenda
    # strip (sheet/derive.py agenda_type); the window shows a question that is also an agenda item once.
    has = any(isinstance(b, dict) and b.get("type") == "agenda" and b.get("visible", True) for b in sheet.get("blocks") or [])
    return [_s(f.get("text")) for f in sheet_block_facts(sheet, "agenda" if has else "questions")]


def sheet_slides(sheet: dict, me_names=()) -> dict | None:
    """slides.json shape from the structure_roles block: one fact per slide (label = title, text = speech;
    value: slide, owner, minutes / sec, backup). None when the block is empty."""
    facts = sheet_block_facts(sheet, "structure_roles")
    if not facts:
        return None
    mine = {n.strip().lower() for n in me_names if n and n.strip()} | {"me", "i", "я"}
    owners = {}
    for s in sheet.get("sources") or []:
        if isinstance(s, dict) and isinstance(s.get("deck"), dict) and isinstance(s["deck"].get("owners"), dict):
            owners.update({str(k): str(v) for k, v in s["deck"]["owners"].items()})
    slides = []
    for i, f in enumerate(facts):
        v = f.get("value") if isinstance(f.get("value"), dict) else {}
        n = v.get("slide") or v.get("n") or i + 1
        owner = _s(v.get("owner") or owners.get(str(n)) or "me")
        who = "me" if owner.lower() in mine or not owner else ("shared" if owner.lower() in ("shared", "both", "all") else "other")
        try:
            sec = int(float(v.get("sec") or float(v.get("minutes") or 0) * 60 or 60))
        except (TypeError, ValueError):
            sec = 60
        body = [{"k": "p", "t": _s(f.get("text"))}]
        if who == "other" and _s(v.get("backup")):
            body.append({"k": "s", "t": _s(v.get("backup"))})
        slides.append({"n": n, "title": _s(f.get("label")) or _s(f.get("text"))[:60], "who": who,
                       "speaker": "" if who == "me" else owner, "sec": sec, "body": body})
    return {"title": _s(sheet.get("title")), "slides": slides, "sheet": True}


# 0.10.0 (Meeting Sheet, fix 2026-11-12, owner): a line about the sources ("the call context mentions an email;
# maybe it needs handling") is never a stand-up line. The same patterns as spikes/m0/livetips_m0/sheet/standup.py
# (META_PATTERNS); tests/test_standup_fix77.py keeps the two in step.
STANDUP_META_PATTERNS = [
    r"\b(?:call )?(?:context|sources?|invitation|invite|documents?|notes|transcripts?)\s+(?:mentions?|mentioned|says?|said|"
    r"do(?:es)? not|don't|doesn't|has no|have no|contains?|refers?|indicates?|gives? no|lacks?)\b",
    r"\b(?:is|are|was|were)\s+(?:not\s+)?(?:mentioned|given|specified|stated|provided|indicated)\b",
    r"\bnot\s+(?:given|specified|stated|provided|indicated|clear|known)\b",
    r"\b(?:no|nothing)\s+(?:data|information|details|info)\b",
    r"\b(?:maybe|perhaps|possibly|might need|may need|unclear)\b",
    r"\bin the (?:sources|context|invitation|documents)\b",
    r"(?:^|\s)(?:у|в)\s+(?:контексті|джерелах|запрошенні|документах|нотатках|транскрипті)",
    r"згадан|згадує|згадуєть",
    r"(?:^|\s)не\s+(?:вказан|зазначен|сказан|наведен|уточнен|відом)",
    r"немає\s+(?:даних|інформації|деталей|відомостей)",
    r"(?:^|\s)(?:можливо|ймовірно|неясно|незрозуміло)(?:\s|,|$)",
    r"джерел\w*\s+(?:не|немає)",
]
STANDUP_META = re.compile("|".join(STANDUP_META_PATTERNS), re.I | re.U)


def standup_line_ok(f: dict) -> bool:
    """A real stand-up line: not "not found" (sheet_block_facts skips those) and not a sentence about the sources."""
    return not (STANDUP_META.search(_s(f.get("text"))) or STANDUP_META.search(_s(f.get("label"))))


def tracker_on_me(sheet: dict, live_dir: Path | None = None, limit: int = 5) -> list[str]:
    """The PM's open Tracker items: the list the build put in the sheet (sheet.tracker.on_me, every register of the
    project or workspace), else this call's own register (<live>/commitments.jsonl, owner me)."""
    tr = sheet.get("tracker") if isinstance(sheet.get("tracker"), dict) else {}
    out = [_s(x.get("text")) for x in tr.get("on_me") or [] if isinstance(x, dict) and _s(x.get("text"))]
    if not out and live_dir is not None:
        items: dict = {}
        try:
            for ln in (Path(live_dir) / "commitments.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                op, cid = e.get("op"), e.get("id")
                if op == "add" and cid not in items:
                    if rehearsal_memory.is_rehearsal(_s(e.get("call"))):    # PB-247: not a real promise
                        continue
                    items[cid] = {"text": _s(e.get("text")), "owner": _s(e.get("owner")) or "me", "open": True}
                elif cid in items and op in ("done", "drop"):
                    items[cid]["open"] = False
                elif cid in items and op == "reopen":
                    items[cid]["open"] = True
                elif cid in items and op == "edit":
                    for k in ("text", "owner"):
                        if e.get(k) is not None:
                            items[cid][k] = _s(e.get(k))
        except OSError:
            items = {}
        out = [x["text"] for x in reversed(list(items.values())) if x["open"] and x["text"] and x["owner"].lower() == "me"]
    return out[:limit]


def sheet_standup(sheet: dict, live_dir: Path | None = None) -> dict | None:
    """Stand-up: the PM's update (since, today, blockers) and whom to ask (waiting on others). Only real lines: no
    "not found", no sentence about the sources; with none at all, the PM's open Tracker items (fallback)."""
    if sheet.get("preset") != "standup":
        return None
    since = [_s(f.get("text")) for f in sheet_block_facts(sheet, "standup_since") if standup_line_ok(f)]
    today = [_s(f.get("text")) for f in sheet_block_facts(sheet, "standup_today") if standup_line_ok(f)]
    blockers = [_s(f.get("text")) for f in sheet_block_facts(sheet, "standup_blockers") if standup_line_ok(f)]
    ask = []
    for f in sheet_block_facts(sheet, "standup_waiting"):
        if not standup_line_ok(f):
            continue
        v = f.get("value") if isinstance(f.get("value"), dict) else {}
        ask.append({"who": _s(v.get("owner")), "what": _s(f.get("text"))})
    onme = [] if (since or today or blockers or ask) else tracker_on_me(sheet, live_dir)
    return {"since": since, "today": today, "blockers": blockers, "ask": ask, "on_me": onme}


def custom_text(b: dict) -> tuple[str, str]:
    """PB-101: a custom block's facts as Markdown for the tips window, in the block's format: (text, why empty)."""
    fmt = ((b.get("custom") if isinstance(b.get("custom"), dict) else {}) or {}).get("format") or "bullets"
    facts = [f for f in b.get("facts") or [] if isinstance(f, dict) and _s(f.get("text"))
             and not f.get("superseded_by") and f.get("diff") != "gone"]
    found = [f for f in facts if f.get("status") != "not_found"]
    if not found:
        return "", (_s(facts[0].get("text")) if facts else "nothing found in its sources")
    parts = []
    for f in found:
        lab, txt = _s(f.get("label")), _s(f.get("text"))
        if fmt == "summary":
            parts.append(txt)
        elif fmt == "qa":
            parts.append((f"**{lab}**\n" if lab else "") + txt)
        elif fmt == "checklist":
            parts.append("- [ ] " + (f"{lab}: " if lab else "") + txt)
        else:                                  # bullets and table: one line per point or row
            parts.append("- " + (f"**{lab}:** " if lab else "") + txt)
    return ("\n\n" if fmt in ("summary", "qa") else "\n").join(parts), ""


def sheet_verbatim(sheet: dict) -> list[dict]:
    """PB-102: the sheet's shown Verbatim blocks in order, the text exactly as copied (no cleaning, no cut); a block
    that failed its copy check comes with its reason and no text. PB-101: the custom blocks too, each as its facts in
    the block's format (or why it has none)."""
    out = []
    blocks = [b for b in sheet.get("blocks") or [] if isinstance(b, dict) and b.get("type") in ("verbatim", "custom")
              and b.get("visible", True)]
    for b in sorted(blocks, key=lambda b: b.get("order", 0) if isinstance(b.get("order"), int) else 0):
        if b.get("type") == "custom":
            text, why = custom_text(b)
            out.append({"id": _s(b.get("id")), "title": _s(b.get("title")) or "Custom block", "ok": bool(text),
                        "text": text, "error": why, "custom": True})
            continue
        v = b.get("verbatim") if isinstance(b.get("verbatim"), dict) else {}
        ok = v.get("status") == "ok" and isinstance(v.get("text"), str) and v["text"].strip() != ""
        out.append({"id": _s(b.get("id")), "title": _s(b.get("title")) or "Verbatim", "ok": ok,
                    "text": v["text"] if ok else "", "error": "" if ok else _s(v.get("error"))})
    return out


def drop_derived(items: list[dict], sheet_ids: set) -> list[dict]:
    """Cards or facts from cards.json / facts.json without the ones derive.py made from the same sheet."""
    out = []
    for c in items:
        if c.get("sheet") is True or c.get("from_sheet") is True:
            continue
        if _s(c.get("sheet_fact")) in sheet_ids or _s(c.get("id")) in sheet_ids:
            continue
        out.append(c)
    return out


def sheet_fact_ids(sheet: dict) -> set:
    return {_s(f.get("id")) for b in sheet.get("blocks") or [] if isinstance(b, dict)
            for f in b.get("facts") or [] if isinstance(f, dict) and _s(f.get("id"))}


def question_asked(q: dict, text: str) -> bool:
    """The PM's own line asks this question (half of its content words, at least two, or its only one)."""
    kws = q.get("kw") or []
    if not kws:
        return False
    hit = kw_hits(kws, text)
    return hit >= max(1, min(2, len(kws))) and hit * 2 >= len(kws)


class SheetLive:
    """0.10.0 (Meeting Sheet, phase 7): <transcript stem>.sheet.json for the live call. Read on each refresh by mtime;
    never raises; no file = no sheet (everything returns empty and the old files work as before)."""

    def __init__(self, transcript: Path, tips: Path):
        self.path = call_layout.sidecar_of(transcript, ".sheet.json")
        self.tips = tips
        self.mtime = None
        self.sheet: dict | None = None
        self.cards: list[dict] = []
        self.facts: list[dict] = []
        self.ids: set = set()
        self.questions: list[dict] = []
        self.asked: set = set()
        self.sent_qs = None
        self.best_fired = False
        self.lock = threading.Lock()
        self.me_names: list[str] = []
        self.has_slides_file = None      # set by main(): a callable, True when <stem>.slides.json exists
        self.sent_verbatim: list[dict] = []     # PB-102: the Verbatim blocks the window holds from this sheet

    def refresh(self) -> bool:
        """True when the sheet changed (loaded, replaced or removed)."""
        try:
            m = self.path.stat().st_mtime
        except OSError:
            m = None
        if m == self.mtime:
            return False
        sheet = load_sheet(self.path) if m is not None else None
        if m is not None and sheet is None:
            return False                 # half-written: keep the last good one, read again next time
        with self.lock:
            self.mtime, self.sheet = m, sheet
            if sheet is None:
                self.cards, self.facts, self.ids, self.questions = [], [], set(), []
                return True
            try:
                self.cards, self.facts = sheet_cards(sheet), sheet_facts(sheet)
                self.ids, self.questions = sheet_fact_ids(sheet), sheet_questions(sheet)
            except Exception as e:  # noqa: BLE001
                log(f"sheet: cannot map {self.path.name} ({e!r})")
                self.cards, self.facts, self.ids, self.questions = [], [], set(), []
                return True
        log(f"sheet: {len(self.cards)} cards, {len(self.facts)} facts, {len(self.questions)} questions from {self.path.name}")
        self._emit_static()
        self.emit_questions()
        return True

    def active(self) -> bool:
        return self.sheet is not None

    def _emit_static(self) -> None:
        sheet = self.sheet
        if not sheet:
            return
        t = hhmmss(now())
        # PB-102: the Verbatim blocks; an empty list only after a sheet that had some (it clears them in the window)
        vb = sheet_verbatim(sheet)
        if vb != self.sent_verbatim and (vb or self.sent_verbatim):      # the same list is never written twice
            _append_json(self.tips, {"kind": "verbatim", "at": t, "sheet": True, "items": vb})
            self.sent_verbatim = vb
        ag = sheet_agenda(sheet)
        if ag:
            # the brief's checklist channel: the engine's agenda (from the brief derive.py writes) still wins
            _append_json(self.tips, {"kind": "checklist", "at": t, "items": ag, "sheet": True})
        su = sheet_standup(sheet, self.path.parent)
        if su:
            # Stand-up: one small card, the PM's update, what is on him today, blockers and whom to ask; no slides, no
            # time bar, no qualification. 2026-11-12 (owner): only real lines; with none, the PM's Tracker items.
            uk = sheet_lang(sheet) == "uk"
            asks = [("Спитати " if uk else "Ask ") + (a["who"] + ": " if a["who"] and not a["what"].startswith(a["who"]) else "")
                    + a["what"] for a in su["ask"]]
            items = list(su["since"]) + [("Сьогодні: " if uk else "Today: ") + x for x in su["today"]] \
                + [("Блокер: " if uk else "Blocker: ") + x for x in su["blockers"]] + asks[:4] \
                + [("На мені: " if uk else "On me: ") + x for x in su.get("on_me") or []]
            if items:
                _append_json(self.tips, {"schema_version": 1, "kind": "speech", "t": t, "at": t, "sheet": True,
                                         "standup": True, "level": "info",
                                         "gist": "Мій апдейт" if uk else "My update", "items": items,
                                         "note": "Meeting Sheet"})

    def slides_data(self) -> dict | None:
        if not self.sheet or (self.has_slides_file and self.has_slides_file()):
            return None
        try:
            return sheet_slides(self.sheet, self.me_names)
        except Exception:  # noqa: BLE001
            return None

    def merge_cards(self, file_cards: list[dict]) -> list[dict]:
        with self.lock:
            if not self.sheet:
                return file_cards
            return list(self.cards) + drop_derived(file_cards, self.ids)

    def merge_facts(self, file_facts: list[dict]) -> list[dict]:
        with self.lock:
            if not self.sheet:
                return file_facts
            return list(self.facts) + drop_derived(file_facts, self.ids)

    def key(self):
        return self.mtime

    def note_line(self, line: "Line") -> None:
        """The PM asked a sheet question himself: it is ticked and its "ask now" card never shows."""
        if not self.questions or line.channel != "me":
            return
        changed = False
        for q in self.questions:
            if q["id"] not in self.asked and question_asked(q, line.text):
                self.asked.add(q["id"])
                changed = True
        if changed:
            self.emit_questions()

    def mark_asked(self, qid: str) -> None:
        if qid not in self.asked and any(q["id"] == qid for q in self.questions):
            self.asked.add(qid)
            self.emit_questions()

    def emit_questions(self) -> None:
        items = [{"id": q["id"], "text": q["text"], "state": "asked" if q["id"] in self.asked else "todo"}
                 for q in self.questions]
        if items == self.sent_qs:
            return
        self.sent_qs = items
        t = hhmmss(now())
        _append_json(self.tips, {"kind": "questions", "t": t, "at": t, "items": items})

    def save_state(self, transcript: Path) -> None:
        """<stem>.sheet-live.json: which sheet questions the PM asked (for the after-call check)."""
        if not self.sheet:
            return
        try:
            write_json_atomic(call_layout.sidecar_of(transcript, ".sheet-live.json"),
                              {"sheet": self.path.name, "asked": sorted(self.asked),
                               "questions": [{"id": q["id"], "text": q["text"]} for q in self.questions],
                               "best_fired": self.best_fired})
        except Exception as e:  # noqa: BLE001
            log(f"sheet: state not saved ({e!r})")

    def tick(self, t: float, emit) -> None:
        """Five minutes before the planned end: the best outcome check once (emit(card) shows it)."""
        if self.best_fired or not self.sheet:
            return
        end = _iso_ts((self.sheet.get("meeting_ref") or {}).get("end"))
        start = _iso_ts((self.sheet.get("meeting_ref") or {}).get("start"))
        if end is None or start is None or not (start <= t) or t < end - 300 or t > end + 1800:
            return
        c = next((x for x in self.cards if x.get("best")), None)
        if c is not None:
            self.best_fired = True
            emit(c)


def _append_json(path: Path, obj: dict) -> None:
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except OSError:
        pass


# --------------------------------------------------------------------------- Meeting settings

CALL_TYPES = ("auto", "presentation", "interview", "transcript")
AUDIENCES = ("auto", "team", "client", "boss")


def normalize_meeting(call_type, audience=None) -> tuple[str, str]:
    """v36 meeting concept: call_type auto|presentation|interview, audience auto|team|client|boss.
    Legacy call types are accepted: status/topic -> auto, client -> auto + audience client,
    hiring -> interview. Unknown values fall back to auto."""
    ct = _s(call_type).lower() or "auto"
    au = _s(audience).lower() or "auto"
    if ct in ("status", "topic"):
        ct = "auto"
    elif ct == "client":
        ct = "auto"
        if au == "auto":
            au = "client"
    elif ct == "hiring":
        ct = "interview"
    if ct not in CALL_TYPES:
        ct = "auto"
    if au not in AUDIENCES:
        au = "auto"
    return ct, au


HIRING_ROLES = ("observer", "coach", "interviewer")


def normalize_hiring_role(v) -> str:
    """Interview role: observer|coach|interviewer ("" = not set). The legacy value `candidate`
    (the PM is the one being asked) is accepted and mapped to `coach`. Unknown values pass through."""
    r = _s(v).lower()
    return "coach" if r == "candidate" else r


def tips_freq_off(cfg) -> bool:
    """PB-121 (SX12): Settings > AI > Tips > Tip frequency = Off starts the call with the Tips switch off (the window can turn it on)."""
    return _s(cfg.get("tip_frequency")).lower() == "off"


def normalize_proactive(v) -> str:
    return "on" if _s(v).lower() in ("on", "true", "1", "yes") else "off"


# --------------------------------------------------------------------------- Question marker, SOS

def short_gist(text: str, n: int = 60) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0] if " " in text[:n] else text[:n]
    return cut.rstrip(",.;:") + "…"


# Which other-side lines get the instant "❓" card (2026-10-22, same rule as Live Tips rules/triggers.yaml
# question_card). A bare "?" or "when" is not enough: songs and colleagues' small talk made most cards noise.
QCARD_STRONG = re.compile(
    r"естімейт|естимейт|оцінк|дедлайн|термін|статус|ціна|ціну|вартіст|бюджет|реліз|"
    r"оценк|срок|стоимост|estimate|\beta\b|deadline|status|price|cost|budget|release|"
    r"estimación|plazo|precio|presupuesto", re.I)
QCARD_WEAK = re.compile(r"скільки|коли|як довго|сколько|когда|how long|how much|how many|when|cuánto|cuándo", re.I)
QCARD_MUSIC = re.compile(r"[♪♫]|\[(музика|music|música)\]|\((музика|music|música)\)", re.I)


# Meeting concept seen by the local layers (set from status.json in the main loop). In a presentation
# the PM's own block must stay quiet: no keyword facts, no "❓" cards; semantic facts only on questions.
# Review 2026-10-23: 28 keyword facts on the real presentation scored 1-2 in 71% of cases, and 4 of 5
# "❓" cards there were not questions.
MEETING = {"call_type": "auto", "audience": "auto"}


def presenting_quiet() -> bool:
    return MEETING.get("call_type") == "presentation"


# PB-248 (owner 11.12, call review: 204 "❓" on greetings, exclamations and half sentences): the marker is for a
# question only. Greetings and checks of the line are never one; the same list as spikes/m0/livetips_m0/tip_filter.py
# > SMALL_TALK (tests/test_tip_filter_pb248.py keeps the two in step).
QCARD_SMALL_TALK = re.compile(
    r"\b(?:how are you|how(?:'s| is) it going|how are things|how was your (?:day|weekend|holiday)|what's up|"
    r"can you (?:hear|see) me|do you hear me|are you there|is it (?:ok|okay) if i|good (?:morning|afternoon|evening)|"
    r"hello|hi there|nice to (?:meet|see) you|how's the weather|did you have (?:lunch|a good)|"
    r"як справи|як ти(?= *[?,.!]| *$| там)|як ви(?= *[?,.!]| *$| там)|як життя|як вихідні|ви мене чуєте|мене чути|"
    r"чуєте мене|мене видно|ви тут|привіт|добрий день|доброго ранку|добрий вечір)\b", re.I)
QCARD_QWORDS = set("""what why how when where which who whom whose is are was were do does did can could will would
should have has any що чому як коли де куди який яка яке які хто чи скільки навіщо""".split())
QCARD_FILLERS = set("""so and but okay ok well then also now right а і й ну так то ок гаразд добре""".split())
# fix round 3: words that only fill a greeting ("How are you doing today, guys?"); the same list as tip_filter.SMALL_REST
QCARD_SMALL_REST = set("""doing today there guys everyone everybody folks again both team still сьогодні там всі усі
вам тобі нормально друзі колеги взагалі хлопці""".split())


def only_small_talk(text: str) -> bool:
    """fix round 3 (review: "Як справи з релізом?", "Hello, what's the status?" lost the marker): a greeting or a
    check of the line with nothing else in the line. Left after the greeting: no word of 4+ letters other than a
    question word, a filler, a greeting filler (QCARD_SMALL_REST) or a capitalised name. Same as
    tip_filter.only_small_talk."""
    t = str(text or "")
    if not QCARD_SMALL_TALK.search(t):
        return False
    rest = re.findall(r"[\w'ʼ’]+", QCARD_SMALL_TALK.sub(" ", t))
    skip = QCARD_QWORDS | QCARD_FILLERS | QCARD_SMALL_REST
    return not [w for w in rest if len(w) >= 4 and w.lower() not in skip and not w[0].isupper()]


def asked_question(text: str) -> bool:
    """A line that asks: a "?", or a question word first (after filler words or a leading name with a comma: "So
    Mike, what..."). Not an exclamation ("!" with no "?") and not a cut sentence ("...", fewer than 3 words), not
    a greeting or small talk (QCARD_SMALL_TALK)."""
    t = " ".join(str(text or "").split())
    words = re.findall(r"[\w'ʼ’]+", t.lower())
    if len(words) < (2 if "?" in t else 3):
        return False
    if only_small_talk(t):
        return False
    if QCARD_SMALL_TALK.search(t):      # a greeting with a real question after it still asks ("Hello Mike, what...?")
        t = QCARD_SMALL_TALK.sub(" ", t).strip(" ,.")
        words = re.findall(r"[\w'ʼ’]+", t.lower())
    if "?" not in t and ("!" in t or t.endswith(("...", "…"))):
        return False
    if "?" in t:
        return True
    lead = re.match(r"^\s*[\w'ʼ’]+\s*,", t)
    for i, w in enumerate(words[:4]):
        if w in QCARD_QWORDS:
            return True
        if not (w in QCARD_FILLERS or (i == 0 and lead)):
            return False
    return False


def question_item(text: str, t_hms: str, at_hms: str, names: list | None = None) -> dict | None:
    """The instant "❓" item for a `them` line that asks something work-related (the model tip replaces it).
    PB-248: the line must ask (asked_question: a "?" or a question word first; never a greeting, small talk, an
    exclamation or a cut sentence). Then it is shown when: the line names the PM; or it has a work word (estimate,
    deadline, status, price, release...); or it is a question ("?") about time or amount (when, how long, how much).
    A bare "?" (small talk, song lyrics) or a lone "when" without "?" gets no card."""
    text = text or ""
    if len(re.findall(r"\w+", text)) < 2 or QCARD_MUSIC.search(text) or not asked_question(text):
        return None
    low = text.lower()
    named = any(n and re.search(r"(?<!\w)" + re.escape(n.lower()), low) for n in (names or []))
    asks = "?" in text or bool(QUESTION_CUE.search(text))
    if presenting_quiet() and not (named and "?" in text):
        return None                      # a presentation: only an explicit question with the PM's name
    if not ((named and asks) or QCARD_STRONG.search(text) or ("?" in text and QCARD_WEAK.search(text))):
        return None
    return {"t": t_hms, "src": t_hms, "at": at_hms, "kind": "question", "gist": "❓ " + short_gist(text, 60)}


def sos_pick(recent_texts: list[str], facts: list[dict], cards: list[dict], limit: int = 2,
             sem: dict | None = None) -> list[dict]:
    """Up to `limit` facts or cards that match the words of the last ~90 s of the call, best
    first, as red window items. No model involved: this is the instant reaction to the SOS button.
    `sem` (optional, from SemanticLive.sos_context): {"facts": {id: (cos, over_floor)},
    "cards": {id: (cos, over_floor)}, "min": .., "margin": .., "docs": [...]}. With it, entries close to
    the live topic qualify even without shared words, ranking is by cosine (+ a small keyword bonus)
    and up to 2 project index snippets are added; without it the keyword behaviour is unchanged."""
    joined = " ".join(recent_texts)
    words = set(tokens(joined))
    keys = set(re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", joined))
    low, plain = joined.lower(), " " + norm(joined) + " "
    scored: list[tuple[int, int, dict]] = []
    for i, f in enumerate(facts):
        ft = set(tokens(" ".join([_s(f.get("id")), _s(f.get("title")), " ".join(_strs(f.get("keywords")))])))
        score = sum(1 for w in words if any(tok_match(w, x) for x in ft))
        if _s(f.get("id")) in keys:
            score += 3
        sem_s = _sem_ok(sem, "facts", _s(f.get("id")) or _s(f.get("title")))
        if score >= 2 or sem_s is not None:
            items = [f"{_s(f.get('title'))}: {_s(f.get('text'))}".strip(": ")]
            item = {"kind": "fact", "level": "red", "gist": "🆘 " + (_s(f.get("title")) or _s(f.get("text"))[:60]),
                    "items": items, "note": _s(f.get("source"))}
            if sem_s is not None:
                item["sem"] = round(sem_s, 3)
            scored.append((_rank(score, sem_s, sem), -i, item))
    for i, c in enumerate(cards):
        if c.get("off"):
            continue
        ct = set(tokens(" ".join([_s(c.get("gist")), _s(c.get("phrase"))]
                                 + [t for t in _strs(c.get("triggers")) if not t.startswith("re:")])))
        score = sum(1 for w in words if any(tok_match(w, x) for x in ct))
        if any(Cards._hit(t, low, plain) for t in _strs(c.get("triggers"))):
            score += 3
        sem_s = _sem_ok(sem, "cards", Cards.cid(c))
        if score >= 2 or sem_s is not None:
            gist = re.sub(r"^\W+", "", _s(c.get("gist"))) or _s(c.get("id"))
            item = {"kind": "card", "level": "red", "gist": "🆘 " + gist, "card": _s(c.get("id"))}
            for k in ("phrase", "items", "note"):
                if c.get(k):
                    item[k] = c[k]
            if sem_s is not None:
                item["sem"] = round(sem_s, 3)
            scored.append((_rank(score, sem_s, sem), -i - 10000, item))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    out = [x[2] for x in scored[:limit]]
    # 2026-11-02 (a client monthly review): 2 facts + 2 raw note snippets (with page ids and an interview debrief) at once on a
    # client call. A project snippet comes only when no fact or card matched, and only one.
    if not out:
        for d in ((sem or {}).get("docs") or [])[:1]:
            out.append(doc_item(d))
    for x in out:
        if not x.get("note"):
            x.pop("note", None)
    return out or [{"kind": "info", "gist": "🆘 Asking Claude..."}]


def _sem_ok(sem: dict | None, kind: str, key: str) -> float | None:
    """The cosine of an entry to the SOS query when it passes the SOS thresholds, else None."""
    if not sem:
        return None
    v = (sem.get(kind) or {}).get(key)
    if not v:
        return None
    cos, over = v
    if cos >= float(sem.get("min", 0.45)) and over >= float(sem.get("margin", 0.08)):
        return float(cos)
    return None


def _rank(kw: int, sem_s: float | None, sem: dict | None) -> float:
    """Keyword-only: the keyword score (as before). With semantics: cosine first, keywords as a bonus."""
    if sem is None:
        return float(kw)
    return (sem_s or 0.0) + 0.04 * min(kw, 5)


def doc_item(d: dict) -> dict:
    """A project index snippet as a red SOS item: file name and date in `note`."""
    rel = str(d.get("rel") or d.get("path") or "")
    title = SEM.doc_title(rel) if SEM else Path(rel).stem
    if d.get("heading"):
        title += " > " + str(d["heading"])
    title = re.sub(r"\s*\[[0-9a-f]{32}\]", "", title).strip()      # Notion page ids are not for the screen
    date = SEM.hit_date(d) if SEM else ""
    return {"kind": "fact", "level": "red", "gist": "🆘 " + short_gist(title, 70), "items": [str(d.get("preview") or "")],
            "note": f"{Path(rel).name} · {date}".strip(" ·"), "doc": rel, "sem": round(float(d.get("score") or 0), 3)}


# --------------------------------------------------------------------------- Semantic layer (live)

def fact_sem_text(f: dict) -> str:
    kw = ", ".join(_strs(f.get("keywords")))
    return ". ".join(x for x in (_s(f.get("title")), _s(f.get("text")), kw) if x)


def card_sem_texts(c: dict) -> list[str]:
    """What a card is about: its gist plus each plain (non-regex) trigger of 2+ words.
    0.9.2 (audit 04.11: "Date without an estimate", a regex-only card for the PM's own promise, fired by the meaning
    of its gist): a card whose triggers are all regexes fires only by them, unless it says `"semantic": true`."""
    gist = re.sub(r"^\W+", "", _s(c.get("gist")))
    trig = [t for t in _strs(c.get("triggers")) if not t.startswith("re:")] + _strs(c.get("words"))
    kw = _strs(c.get("kw"))
    if not trig and not _strs(c.get("triggers")) and kw:
        # PB-258-T2: a prepared card of the Meeting Sheet (ask now, red line) has content words, no trigger phrases:
        # it fires by meaning too. Its text is the question (phrase) or the gist, plus the content words.
        about = re.sub(r"^\W+", "", _s(c.get("phrase"))) or gist
        return [". ".join(x for x in (about, ", ".join(kw[:6])) if x)]
    if not trig and c.get("semantic") is not True:
        return []
    out = []
    if gist or trig:
        out.append(". ".join([gist] + trig[:6]).strip(". "))
    out += [t for t in trig if len(t.split()) >= 2][:8]
    return [x for x in out if x]


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def release_embed_server(cfg: dict, client=None) -> bool:
    """PB-272: at the end of a call the built-in embedding server is told it may quit after embed_release_s s without
    use (it idled 600 s, ~730 MB, before). Whatever uses it after the call keeps it up while it works; the next call
    holds it again. Ollama gets nothing; a server that already sleeps is not woken."""
    if SEM is None:
        return False
    c = client or SEM.client_from_cfg(cfg)
    if not str(getattr(c, "url", "")).rstrip("/").endswith(":%d" % SEM.BUILTIN_PORT):
        return False
    after = float(cfg.get("embed_release_s", DEFAULTS["embed_release_s"]))
    ok = bool(c.release(after))
    log(f"semantic: embedding server released (quits after {after:g} s without use)" if ok
        else "semantic: embedding server not released (not running or an older version)")
    return ok


def embed_wait_line(ev: str | None, sem_on: bool) -> str | None:
    """PB-340: the log line for line embedding when the 'behind' flag (ASR.BEHIND) changes. While it is set,
    SemanticLive.batch_due sends only a full batch or after twice semantic_batch_s, and a question of theirs no longer
    goes at once. None when nothing changed or the semantic layer is off for this call."""
    if not sem_on:
        return None
    if ev == "on":
        return "semantic: line embedding waits while transcription is behind (full batches or twice the interval only)"
    if ev == "off":
        return "semantic: line embedding resumes its normal pace (transcription caught up)"
    return None


class SemanticLive(threading.Thread):
    """Live semantic matching, in its own thread (never blocks ASR, the writer or the speaker worker).

    - Fact book entries (title + text + keywords) and card gists / triggers are embedded when the
      files load or change; vectors are cached in <stem>.semantic.npz by text hash.
    - Every new transcript line of 3+ words is queued (bounded, the oldest is dropped). PB-272: the waiting lines
      are embedded together every semantic_batch_s (a full batch or a question of theirs at once), and not at all
      while there is no fact and no card to match (HELP NOW embeds the recent ones then); a decayed mean of the
      last ~60 s of line vectors is the "live topic".
    - A `them` line close to a fact (cosine >= semantic_fact_min and above the fact's small-talk noise
      floor by semantic_margin) shows a 📌 fact when the line is a question or the topic held for
      2+ lines. Cards fire by meaning with semantic_card_min. Cooldowns are shared with the keyword
      path; nothing automatic while tips are paused. Every hit (and near miss) goes to
      <stem>.semantic.jsonl with its score, for tuning.
    - When Ollama or the model is missing: state "off" with the reason, re-probed every 30 s.
    - The window switch "Local AI (Ollama)" (setting `semantic`) turns it all off at once: no
      embedding call, no probe, no indexing until it is turned on again.
    - Accounting for the owner (is Ollama worth it?): one log line at start and on every on/off change,
      a compact line every 5 minutes, and at stop a summary line + <stem>.semantic-summary.json."""

    def __init__(self, cfg: dict, out: Path, tips: Path, facts: "FactBook", cards: "Cards", flags: dict, client):
        super().__init__(daemon=True)
        self.cfg, self.tips, self.facts, self.cards, self.flags, self.client = cfg, tips, facts, cards, flags, client
        self.log_path = call_layout.sidecar_of(out, ".semantic.jsonl")
        self.npz = call_layout.sidecar_of(out, ".semantic.npz")
        # PB-272: (line, is_question, queued at) waiting for the next batch; room for two full batches
        self.q: "collections.deque[tuple]" = collections.deque(
            maxlen=max(1, int(cfg.get("semantic_queue", 6)), 2 * int(self.f("semantic_batch_max"))))
        self.behind = lambda: False          # PB-271 hook, set to ASR.Behind's flag by the call (PB-340)
        self.inflight = False                # a batch request is running
        self.next_hold = 0.0
        self.wake_until: float | None = None # PB-474: a batch waits for the built-in engine to start until then
        self.batch_embedded = False          # PB-474: the running batch's lines got their vectors
        self.ev = threading.Event()
        self.stop_ev = threading.Event()
        self.state, self.reason = "loading", None
        self.topic = SEM.LiveTopic(window=float(cfg.get("semantic_topic_s", 60)))
        self.vcache: dict | None = None
        self.A = None                        # neutral anchors
        self.fact_ref, self.fact_list, self.F, self.Ffloor = None, [], None, None
        self.card_ver, self.card_ids, self.card_on, self.C, self.C_owner, self.Cfloor = None, [], [], None, None, None
        self.hist: "collections.deque[tuple[float, int]]" = collections.deque()
        self.them_win: "collections.deque[tuple[float, str]]" = collections.deque()   # 0.9.2: their recent lines
        self.me_scores: "collections.deque[tuple[float, np.ndarray]]" = collections.deque()   # the PM's lines vs facts
        self.win_prev: set = set()          # facts above the window bar on the previous `them` line
        self.last_topic_fact = -1e9         # 0.9.2: when a fact last showed by the topic (not a question)
        self.n_lines = self.dropped = self.hits = self.skipped = 0
        self.fail_streak = 0
        self.last_timeout = -1e9             # PB-258: when a live line last timed out (the index backs off while recent)
        self.line_ms: "collections.deque[float]" = collections.deque(maxlen=100)
        self.batch_ms: list[float] = []      # PB-272 fix r1: one figure per batch request (latency_ms stays per line)
        self.next_probe = 0.0
        self.sync_lock = threading.Lock()
        self.enabled = True                  # the window switch
        self.index = None                    # read-only ProjectIndex (counts for the start line)
        self.started = time.time()
        self.ver: str | None = None
        # Accounting: totals and the current 5-minute window.
        self.tot = collections.Counter()
        self.win = collections.Counter()
        self.lat_all: list[float] = []
        self.lat_win: list[float] = []
        self.calls_win0 = 0
        self.win_t0 = time.time()
        self.hit_list: list[dict] = []
        self.feedback: dict[str, str] = {}
        self.acct_lock = threading.Lock()

    # ---- accounting
    def count(self, key: str, n: int = 1) -> None:
        with self.acct_lock:
            self.tot[key] += n
            self.win[key] += n

    def add_hit(self, kind: str, hid: str, score: float, gist: str, t: str, key: str, text: str = "") -> None:
        self.count("hits_" + kind)
        with self.acct_lock:
            self.hit_list.append({"t": t, "kind": kind, "id": hid, "score": round(float(score), 4), "gist": gist,
                                  "key": key, "text": text[:300]})

    def note_feedback(self, value) -> None:
        """tip_feedback from the window ('verdict|card|t|gist...'): kept to rate semantic hits."""
        v = str(value or "")
        verdict, sep, rest = v.partition("|")
        if not sep:
            return
        for marker in ("|c=", "|r="):
            i = rest.rfind(marker)
            if i >= 0:
                rest = rest[:i]
        self.feedback[rest] = verdict

    @staticmethod
    def _pct(vals: list[float], q: float) -> int | None:
        if not vals:
            return None
        v = sorted(vals)
        return round(v[min(len(v) - 1, int(q * len(v)))])

    def _window_line(self) -> None:
        with self.acct_lock:
            w, lat = dict(self.win), list(self.lat_win)
            calls = self.client.calls - self.calls_win0
            self.win.clear()
            self.lat_win = []
            self.calls_win0 = self.client.calls
            self.win_t0 = time.time()
        log(f"semantic 5m: {self.state}, embed calls {calls}, batches {w.get('batches', 0)}, latency median {self._pct(lat, 0.5)} ms p90 {self._pct(lat, 0.9)} ms, "
            f"hits facts {w.get('hits_fact', 0)} cards {w.get('hits_card', 0)} sos {w.get('hits_sos', 0)}, "
            f"near misses {w.get('near', 0)}, timeouts {w.get('timeouts', 0)}, queue drops {w.get('dropped', 0)}, "
            f"index +{w.get('index_chunks', 0)} chunks")

    def _start_line(self) -> None:
        f_n, c_n = self.index.counts() if self.index is not None else (None, None)
        if self.ver is None:
            self.ver = self.client.version() or "?"
        log(f"semantic: on, model {self.client.model}, ollama {self.ver}, facts {len(self.facts.facts)}, "
            f"cards {len(self.card_ids)}, index files {f_n} chunks {c_n}")

    def set_enabled(self, on: bool) -> None:
        """The window switch. Off: stop at once (queue cleared, no probes, the index thread pauses)."""
        if on == self.enabled:
            return
        self.enabled = on
        if on:
            self.state, self.reason, self.next_probe = "loading", None, 0.0
            log("semantic: switched on in the window")
        else:
            self.q.clear()
            self.state, self.reason = "off", "turned off in the window"
            self.count("off_events")
            log("semantic: off: turned off in the window (no Ollama use until it is turned on)")
        self.ev.set()

    def f(self, key: str) -> float:
        try:
            return float(self.cfg.get(key, DEFAULTS.get(key)))
        except (TypeError, ValueError):
            return float(DEFAULTS[key])

    # ---- intake (called from the ASR worker: O(1), never blocks)
    def submit(self, line: "Line", is_question: bool) -> None:
        if self.state != "on":
            return
        if word_count(line.text) < int(self.f("semantic_min_words")):
            self.skipped += 1
            self.count("skipped_short")
            return
        if len(self.q) == self.q.maxlen:
            if self.has_targets():
                self.dropped += 1
                self.count("dropped")
            else:
                self.count("unmatched")      # PB-272: never embedded, there was nothing to match it with
        self.q.append((line, bool(is_question), time.monotonic()))
        self.ev.set()

    # ---- PB-272: batches
    def has_targets(self) -> bool:
        """Something to match a line with: fact or card vectors (a card with regex triggers only has none)."""
        return self.F is not None or self.C is not None

    def batch_due(self, lead: float = 0.0) -> bool:
        """The waiting lines go now: the interval passed since the oldest one, the batch is full, or a question of
        theirs waits for a fact. While transcription is behind (PB-271 hook) only a full batch or twice the interval."""
        if not self.q or not self.has_targets():
            return False
        try:
            behind = bool(self.behind())
        except Exception:  # noqa: BLE001
            behind = False
        items = list(self.q)
        if len(items) >= int(self.f("semantic_batch_max")):
            return True
        if not behind and self.F is not None and any(q and ln.channel == "them" for ln, q, _ in items):
            return True
        interval = self.f("semantic_batch_s") * (2.0 if behind else 1.0)
        return time.monotonic() - items[0][2] >= interval - lead

    def wants_server(self) -> bool:
        """The project index waits while a batch runs or is about to (it shares the server)."""
        return self.inflight or (self.state == "on" and self.batch_due(lead=1.5))

    def batch_timeout(self, n: int) -> float:
        base = self.f("semantic_timeout_s")
        return min(max(base, self.f("semantic_batch_timeout_max_s")), base * max(1.0, n / 2.0))

    def _trim_unmatched(self) -> None:
        """Nothing to match: lines older than the topic window leave the queue without an embedding."""
        win = self.f("semantic_topic_s")
        t = time.monotonic()
        while self.q and t - self.q[0][2] > win:
            try:
                self.q.popleft()
            except IndexError:
                break
            self.count("unmatched")

    def _wait_s(self) -> float:
        if not self.q or not self.has_targets():
            return 1.0
        try:
            behind = bool(self.behind())
        except Exception:  # noqa: BLE001
            behind = False
        left = self.f("semantic_batch_s") * (2.0 if behind else 1.0) - (time.monotonic() - self.q[0][2])
        return max(0.02 if not behind else 0.5, min(1.0, left))

    def _hold_tick(self) -> None:
        """Every 30 s of the call: the built-in server keeps its normal idle limit (a release of a call that ended
        just before this one does not apply). Nothing is sent to Ollama, a sleeping server is not woken."""
        t = time.monotonic()
        if t < self.next_hold:
            return
        self.next_hold = t + 30.0
        hold = getattr(self.client, "hold", None)
        if hold is not None:
            try:
                hold()
            except Exception:  # noqa: BLE001
                pass

    def _window_texts(self, lines: list) -> list[str]:
        """The joined windows _window_facts will ask for while these lines are matched in order, so they are embedded
        with the batch. A wrong guess only costs one more request in _window_facts, never a different match."""
        if self.F is None or not len(self.fact_list):
            return []
        win = self.f("semantic_topic_s")
        tw = collections.deque(self.them_win)
        out: list[str] = []
        for ln, _q in lines:
            while tw and ln.t - tw[0][0] > win:
                tw.popleft()
            if ln.channel != "them":
                continue
            tw.append((ln.t, ln.text))
            if len(tw) >= 2:
                w = " ".join(t for _, t in tw)[-2000:]
                if w not in out:
                    out.append(w)
        return out

    def process_batch(self, lines: list) -> None:
        """[(line, is_question)] in one embedding request and their joined windows in a second one (the engine pads a
        request to its longest text, so short lines never ride with 2000-character windows), then matched one by one
        in order exactly as before. Raises SemanticError like _process."""
        if not lines or not self.enabled:
            return
        texts = [ln.text for ln, _ in lines]
        wins = self._window_texts(lines)
        self.inflight = True
        self.batch_embedded = False
        win_failed = False
        try:
            t0 = time.time()
            V = self.client.embed(texts, timeout=self.batch_timeout(len(texts)))
            self.batch_embedded = True       # PB-474: from here a failure never sends the batch back
            W = []
            if wins:
                try:
                    W = self.client.embed(wins, timeout=self.batch_timeout(len(wins)))
                except SEM.SemanticError as e:
                    # fix r1: the lines' vectors came back; they are still matched, without the joined window this
                    # time (asking for each window again on a slow server would only add timeouts)
                    if not e.timeout:
                        raise
                    win_failed = True
                    self._note_timeout()
                    self._log({"kind": "error", "t": hhmmss(lines[0][0].t), "windows": len(wins), "why": e.reason})
            ms = 1000 * (time.time() - t0)
        finally:
            self.inflight = False
        self.count("batches")
        self.count("batch_lines", len(lines))
        # fix r1: latency stays per line as before PB-272 (the request time shared by its lines), the batch has its own
        per_line = ms / len(lines)
        with self.acct_lock:
            self.batch_ms.append(ms)
            for _ in lines:
                self.line_ms.append(per_line)
                self.lat_all.append(per_line)
                self.lat_win.append(per_line)
        winv = None if win_failed else {w: W[i] for i, w in enumerate(wins)}
        for i, (ln, is_q) in enumerate(lines):
            try:
                self._process(ln, is_q, v=V[i], winv=winv, no_window=win_failed)
            except SEM.SemanticError as e:
                if not e.timeout:
                    raise
                # fix r1: a window this batch did not guess timed out on its own: only this line misses it
                self._note_timeout()
                self._log({"kind": "error", "t": hhmmss(ln.t), "why": e.reason})

    def stop(self) -> None:
        self.stop_ev.set()
        self.ev.set()

    # ---- thread
    def run(self) -> None:
        while not self.stop_ev.is_set():
            if time.time() - self.win_t0 >= 300:
                self._window_line()
            if not self.enabled:
                self.ev.wait(1.0)
                self.ev.clear()
                continue
            if self.state != "on":
                if time.time() >= self.next_probe:
                    ok, reason = self.client.health(force=True)
                    if not self.enabled:
                        continue
                    if ok:
                        try:
                            self._sync()
                            self.state, self.reason, self.fail_streak = "on", None, 0
                            self._start_line()
                        except SEM.SemanticError as e:
                            self._down(e.reason)
                    else:
                        if "timeout" in str(reason).lower():
                            self.last_timeout = time.time()   # PB-258: the index waits, so the next probe is answered
                        self._down(reason, quiet=self.reason == reason)
                self.ev.wait(1.0)
                self.ev.clear()
                continue
            self.ev.wait(self._wait_s())
            self.ev.clear()
            self._hold_tick()
            try:
                self._sync()
            except SEM.SemanticError as e:
                if e.timeout:
                    self._note_timeout()         # PB-258: a slow server is not a dead one; try again on the next pass
                else:
                    self._down(e.reason)
                    continue
            except Exception as e:  # noqa: BLE001
                log(f"semantic: sync failed ({e!r})")
            if not self.has_targets():
                self._trim_unmatched()           # PB-272: nothing to match, nothing embedded (HELP NOW does it)
                continue
            if self.state != "on" or self.stop_ev.is_set() or not self.batch_due():
                continue
            batch, queued = [], []
            while self.q and len(batch) < int(self.f("semantic_batch_max")):
                try:
                    item = self.q.popleft()
                except IndexError:
                    break
                queued.append(item)
                batch.append((item[0], item[1]))
            if not batch:
                continue
            try:
                self.process_batch(batch)
                self.fail_streak = 0
                self.wake_until = None
            except SEM.SemanticError as e:
                if self._wait_for_engine(e, queued):
                    continue
                rec = {"kind": "error", "t": hhmmss(batch[0][0].t), "lines": len(batch), "why": e.reason}
                if e.timeout:
                    # PB-258: the batch is skipped; a slow answer never counts toward the breaker (call 12-02 had
                    # 83 timeouts and matching went off for good). Down only on a refused connection, a missing
                    # model or repeated hard errors; the 30 s probe brings it back by itself.
                    self._note_timeout()
                    self._log(rec)
                    continue
                self.fail_streak += 1
                self.count("errors")
                self._log(rec)
                if e.refused or self.fail_streak >= 3:
                    self._down(e.reason)
            except Exception as e:  # noqa: BLE001
                log(f"semantic: {e!r}")

    def _wait_for_engine(self, e: "SEM.SemanticError", queued: list) -> bool:
        """PB-474: the built-in engine rests after a quiet stretch of a Full call and the next batch starts it (the
        client's wake waits up to 12 s, one start in 30 s). A batch it has not answered yet goes back to the front of
        the queue with its lines' times and is sent again a second later; the matching stays on and new lines keep
        coming in. True when the batch waits. Only for our own engine and a batch not embedded yet; the wait begins on
        a closed port (a timeout alone is a busy engine, PB-258) and, once begun, also covers a timeout or a reset while
        the engine loads (its port is bound before the model); at most semantic_wake_wait_s, then off as before."""
        builtin = getattr(self.client, "_builtin", None)
        if self.batch_embedded or e.status is not None or not (callable(builtin) and builtin()):
            return False                     # an HTTP answer (a missing model, an error) is not a start
        if self.wake_until is None and (e.timeout or not e.refused):
            return False
        now = time.monotonic()
        if self.wake_until is None:
            self.wake_until = now + self.f("semantic_wake_wait_s")
            self.count("waited_for_engine")
            log(f"semantic: the embedding engine is starting again, {len(queued)} lines wait for it")
        elif now >= self.wake_until:
            self.wake_until = None
            return False
        room = self.q.maxlen - len(self.q)
        if room < len(queued) and self.has_targets():
            self.dropped += len(queued) - room
            self.count("dropped", len(queued) - room)
        self.q.extendleft(reversed(queued[:max(0, room)]))
        self.stop_ev.wait(1.0)               # new lines do not shorten it: one try a second
        return True

    def _note_timeout(self) -> None:
        self.count("timeouts")
        self.last_timeout = time.time()

    def under_pressure(self, window: float = 30.0) -> bool:
        """PB-258: a live line timed out in the last `window` s; the project index waits (it shares the server)."""
        return time.time() - self.last_timeout < window

    def _down(self, reason: str, quiet: bool = False) -> None:
        was = self.state
        self.state, self.reason = "off", reason
        self.client.mark_down(reason)
        self.q.clear()
        self.next_probe = time.time() + 30
        if was == "on":
            self.count("off_events")
        if not quiet or was == "on":
            log(f"semantic: off: {reason} (keyword tips work as before, retry in 30 s)")

    # ---- vectors
    def _vecs(self, texts: list[str], timeout: float = 60.0) -> np.ndarray:
        model = self.client.model
        if self.vcache is None:
            self.vcache = SEM.load_vec_cache(self.npz, model)
        keys = [SEM.text_hash(t, model) for t in texts]
        missing = [i for i, k in enumerate(keys) if k not in self.vcache]
        if missing:
            v = self.client.embed([texts[i] for i in missing], timeout=timeout, use_cache=False)
            for i, row in zip(missing, v):
                self.vcache[keys[i]] = row
            SEM.save_vec_cache(self.npz, model, self.vcache)
        return np.stack([self.vcache[k] for k in keys]).astype(np.float32) if keys else None

    def _anchors(self) -> None:
        if self.A is None:
            self.A = self._vecs(SEM.NEUTRAL_ANCHORS)

    def _sync(self) -> None:
        """Embed the fact book and the cards when they change (cheap when nothing changed)."""
        with self.sync_lock:
            lst = self.facts.facts
            if lst is not self.fact_ref:
                if lst:
                    self._anchors()              # PB-272: the anchors only once there is something to match
                    F = self._vecs([fact_sem_text(x) for x in lst])
                    self.F, self.Ffloor = F, (F @ self.A.T).max(1)
                else:
                    self.F = self.Ffloor = None
                self.fact_ref, self.fact_list = lst, list(lst)
                self.hist.clear()
                self.me_scores.clear()
                self.win_prev = set()
            snap = self.cards.snapshot()
            ver = (self.cards.mtime, self.cards.sheet_key, len(snap))   # PB-258-T2: a new sheet with as many cards re-embeds
            if ver != self.card_ver:
                ids, ons, texts, owner = [], [], [], []
                for c in snap:
                    if c.get("off"):
                        continue
                    tx = card_sem_texts(c)
                    if not tx:
                        continue
                    k = len(ids)
                    ids.append(Cards.cid(c))
                    ons.append(c.get("on", "any"))
                    texts += tx
                    owner += [k] * len(tx)
                if texts:
                    self._anchors()
                    C = self._vecs(texts)
                    owner_a = np.array(owner)
                    floor = (C @ self.A.T).max(1)
                    self.Cfloor = np.array([floor[owner_a == k].max() for k in range(len(ids))], dtype=np.float32)
                    self.C, self.C_owner = C, owner_a
                else:
                    self.C = self.C_owner = self.Cfloor = None
                self.card_ids, self.card_on, self.card_ver = ids, ons, ver

    # ---- matching
    def _log(self, obj: dict) -> None:
        _append_json(self.log_path, obj | {"at": hhmmss(now())})

    def _process(self, line: "Line", is_q: bool, v=None, winv: "dict | None" = None, no_window: bool = False) -> None:
        """One line. `v` and `winv` (joined window text -> vector) come from a batch request (PB-272); without them
        the line is embedded on its own as before (tools/replay_local.py). `no_window`: the batch's window request
        failed, the line is matched without the joined window."""
        if not self.enabled:
            return
        t0 = time.time()
        own = v is None
        if own:
            v = self.client.embed([line.text], timeout=self.f("semantic_timeout_s"))[0]
        self.topic.add(line.t, v)
        self.n_lines += 1
        self.count("lines")
        if self.F is not None and len(self.fact_list):
            self._match_facts(line, is_q, v, winv, no_window)
        if self.C is not None and len(self.card_ids):
            self._match_cards(line, v)
        if own:
            ms = 1000 * (time.time() - t0)
            self.line_ms.append(ms)
            with self.acct_lock:
                self.lat_all.append(ms)
                self.lat_win.append(ms)

    def _match_facts(self, line: "Line", is_q: bool, v, winv: "dict | None" = None, no_window: bool = False) -> None:
        s = self.F @ v
        over = s - self.Ffloor
        fmin, margin = self.f("semantic_fact_min"), self.f("semantic_margin")
        win = self.f("semantic_topic_s")
        for i in np.nonzero((s >= fmin - 0.05) & (over >= 0.75 * margin))[0]:
            self.hist.append((line.t, int(i)))
        while self.hist and line.t - self.hist[0][0] > win:
            self.hist.popleft()
        while self.me_scores and line.t - self.me_scores[0][0] > win:
            self.me_scores.popleft()
        while self.them_win and line.t - self.them_win[0][0] > win:
            self.them_win.popleft()
        if line.channel != "them":
            self.me_scores.append((line.t, s))
            return
        self.them_win.append((line.t, line.text))
        ws, win_held = self._window_facts(winv, no_window)
        order = [int(i) for i in np.argsort(-s)[:4]]
        cands = [i for i in order if s[i] >= fmin and over[i] >= margin][:2]
        for i in sorted(win_held, key=lambda j: -ws[j]):
            if len(cands) < 2 and i not in cands:
                cands.append(i)
        if not cands:
            b = order[0]
            if s[b] >= fmin - 0.1 or over[b] >= 0.75 * margin:
                self.count("near")
                self._log({"kind": "fact", "t": hhmmss(line.t), "id": _s(self.fact_list[b].get("id")),
                           "score": round(float(s[b]), 4), "over": round(float(over[b]), 4), "shown": False,
                           "why": "below threshold", "line": line.text[:160]})
            return
        shown = []
        for i in cands:
            f = self.fact_list[i]
            fid = str(f.get("id") or f.get("title"))
            line_held = sum(1 for _, j in self.hist if j == i) >= 2
            line_strong = float(s[i]) >= fmin and float(over[i]) >= self.f("semantic_line_strong")
            held = line_held or line_strong or i in win_held
            said = not is_q and any(float(m[i]) >= fmin - 0.05 for _, m in self.me_scores)
            why = None
            if not (is_q or (held and not presenting_quiet())):
                why = "not a question, topic not held"
            elif not is_q and i not in win_held and ws is not None and float(ws[i]) < fmin:
                why = "window on another topic"   # 0.9.2: two lines matched, the last minute of their talk did not
            elif said:
                why = "said by the PM"            # 0.9.2: the PM just covered it (04.11: Fireflies credits at 13:21)
            elif self.flags.get("tips_paused") or self.flags.get("tips_off"):
                why = "tips paused"
            elif not is_q and fid in self.facts.last:
                why = "shown before"              # 0.9.2: by the topic a fact shows once per call; a question still gets it
            elif not is_q and line.t - self.last_topic_fact < self.f("semantic_topic_s"):
                why = "another fact just shown"   # 0.9.2: by the topic at most one fact a minute, so they do not stack
            elif not self.facts.claim(fid):
                why = "cooldown (or keyword hit)"
            self._log({"kind": "fact", "t": hhmmss(line.t), "id": fid, "score": round(float(s[i]), 4),
                       "over": round(float(over[i]), 4), "win": None if ws is None else round(float(ws[i]), 4),
                       "question": is_q, "held": held, "shown": why is None, "why": why, "line": line.text[:160]})
            if why is None:
                if not is_q:
                    self.last_topic_fact = line.t
                shown.append((f, max(float(s[i]), float(ws[i]) if (ws is not None and i in win_held) else 0.0)))
        if not shown:
            return
        self.hits += 1
        items = [f"{f.get('title', '')}: {f.get('text', '')}".strip(": ") for f, _ in shown]
        gist = "📌 " + shown[0][0].get("title", "")
        self.add_hit("fact", str(shown[0][0].get("id") or ""), shown[0][1], gist, hhmmss(line.t),
                     "|" + hhmmss(line.t) + "|" + gist[:60], fact_sem_text(shown[0][0]))
        _append_json(self.tips, {"t": hhmmss(line.t), "src": hhmmss(line.t), "at": hhmmss(now()),
                                 "kind": "fact", "level": "orange", "gist": gist,
                                 "items": items, "sem": round(shown[0][1], 3),
                                 "note": " · ".join(str(f.get("source", "")) for f, _ in shown if f.get("source"))})

    def _window_facts(self, winv: "dict | None" = None, no_window: bool = False):
        """(fact scores of the joined window of their last lines or None, facts above the window bar now and on the
        previous `them` line). One extra embedding per `them` line once the window has 2+ lines (PB-272: it comes
        with the batch request when `winv` has it)."""
        if len(self.them_win) < 2 or no_window:
            self.win_prev = set()
            return None, set()
        text = " ".join(t for _, t in self.them_win)[-2000:]
        wv = (winv or {}).get(text)
        if wv is None:
            wv = self.client.embed([text], timeout=self.f("semantic_timeout_s"))[0]
        ws = self.F @ wv
        wo = ws - self.Ffloor
        now_pass = {int(i) for i in np.nonzero((ws >= self.f("semantic_window_min")) & (wo >= self.f("semantic_window_margin")))[0]}
        strong = {i for i in now_pass if float(wo[i]) >= self.f("semantic_window_strong")}
        held = (now_pass & self.win_prev) | strong
        self.win_prev = now_pass
        return ws, held

    def _match_cards(self, line: "Line", v) -> None:
        raw = self.C @ v
        cmin, margin = self.f("semantic_card_min"), self.f("semantic_card_margin")
        best = np.full(len(self.card_ids), -1.0, dtype=np.float32)
        np.maximum.at(best, self.C_owner, raw)
        over = best - self.Cfloor
        for k in np.argsort(-best)[:3]:
            k = int(k)
            on = self.card_on[k]
            if on != "any" and on != line.channel:
                continue
            if line.channel == "me" and on != "me":
                continue        # 2026-11-02: "I will confirm the new candidate" fired "Panel feedback still owed" on the PM's own words
            if best[k] < cmin - 0.1 and over[k] < 0.75 * margin:
                break
            cid = self.card_ids[k]
            rec = {"kind": "card", "t": hhmmss(line.t), "id": cid, "score": round(float(best[k]), 4),
                   "over": round(float(over[k]), 4), "ch": line.channel, "line": line.text[:160]}
            if best[k] < cmin or over[k] < margin:
                self.count("near")
                self._log(rec | {"shown": False, "why": "below threshold"})
                continue
            if self.flags.get("tips_paused") or self.flags.get("tips_off"):
                why = "tips paused"
            else:
                why = self.cards.fire_semantic(cid, line, float(best[k]))
            self._log(rec | {"shown": why is None, "why": why})
            if why is None:
                self.hits += 1
                c = next((x for x in self.cards.snapshot() if Cards.cid(x) == cid), {})
                gist = _s(c.get("gist"))
                self.add_hit("card", cid, float(best[k]), gist, hhmmss(line.t), f"{cid}|{hhmmss(line.t)}|{gist[:60]}",
                             " ".join(card_sem_texts(c)))

    # ---- SOS
    def sos_context(self, texts: list[str], index=None) -> dict | None:
        """Semantic scores of facts and cards against the live topic + the last 90 s text, and the
        best project index snippets. None when the layer is off (the caller uses keywords)."""
        if self.state != "on":
            return None
        try:
            self._sync()
            qs = []
            # PB-272: the joined window first, with the timeout it had (the answer never waits longer for it); then the
            # lines still waiting for a batch (all recent ones when there is nothing to match) in one request of short
            # texts, and the live topic is taken as if they were already embedded. That second request may fail: the
            # answer then uses the window and the topic so far. Fix r1: both share the one semantic_timeout_s the
            # button waited before (the lines get what the window left, none under 0.2 s), and only the latest lines
            # that fit one request go, so a slow server never makes HELP NOW wait longer than it did.
            budget = self.f("semantic_timeout_s")
            t0 = time.monotonic()
            joined = " ".join(texts)[-2000:]
            jv = self.client.embed([joined], timeout=budget)[0] if joined.strip() else None
            room = max(1, min(int(self.f("semantic_batch_max")), int(getattr(self.client, "batch", 16) or 16)))
            waiting = [ln for ln, _q, _at in list(self.q)][-room:]
            V = []
            left = budget - (time.monotonic() - t0)
            if waiting and left < 0.2:
                self._log({"kind": "sos", "why": "recent lines: no time left", "lines": len(waiting)})
            elif waiting:
                try:
                    V = self.client.embed([ln.text for ln in waiting], timeout=left)
                except SEM.SemanticError as e:
                    self._log({"kind": "sos", "why": "recent lines: " + e.reason})
            topic = SEM.LiveTopic(window=self.topic.window, tau=self.topic.tau)
            with self.topic.lock:
                topic.items.extend(self.topic.items)
            for ln, v in zip(waiting, V):
                topic.add(ln.t, v)
            tv = topic.vector()
            if tv is not None:
                qs.append(tv)
            if jv is not None:
                qs.append(jv)
        except SEM.SemanticError as e:
            self._log({"kind": "sos", "why": e.reason})
            return None
        if not qs:
            return None
        q = SEM.l2norm(np.sum(qs, axis=0))
        out = {"facts": {}, "cards": {}, "docs": [], "min": self.f("semantic_sos_min"),
               "margin": 0.5 * self.f("semantic_margin")}      # SOS is an explicit ask: a lower bar, ranked by cosine
        if self.F is not None and len(self.fact_list):
            s = self.F @ q
            for f, a, b in zip(self.fact_list, s, s - self.Ffloor):
                out["facts"][_s(f.get("id")) or _s(f.get("title"))] = (float(a), float(b))
        if self.C is not None and len(self.card_ids):
            raw = self.C @ q
            best = np.full(len(self.card_ids), -1.0, dtype=np.float32)
            np.maximum.at(best, self.C_owner, raw)
            for cid, a, b in zip(self.card_ids, best, best - self.Cfloor):
                out["cards"][cid] = (float(a), float(b))
        if index is not None:
            try:
                if index.load() and index.manifest.get("model") == self.client.model:
                    out["docs"] = index.search_vec(q, 2, min_score=self.f("semantic_index_min"))
            except Exception as e:  # noqa: BLE001
                log(f"semantic: index search failed ({e!r})")
        best_f = sorted(out["facts"].items(), key=lambda x: -x[1][0])[:3]
        self._log({"kind": "sos", "facts": [[k, round(a, 4), round(b, 4)] for k, (a, b) in best_f],
                   "docs": [[d.get("rel"), d.get("score")] for d in out["docs"]]})
        return out

    def status_fields(self) -> dict:
        ms = sorted(self.line_ms)
        st = self.client.stats()
        return {"semantic": self.state, "semantic_reason": self.reason, "semantic_switch": "on" if self.enabled else "off",
                "semantic_stats": {"lines": self.n_lines, "hits": self.hits, "dropped": self.dropped,
                                   "batches": self.tot.get("batches", 0),
                                   "line_ms_p50": round(ms[len(ms) // 2]) if ms else None,
                                   "calls": st["calls"], "errors": st["errors"]}}

    # ---- stop summary
    def _engine_asleep(self) -> bool:
        """PB-474: our own engine's port is closed (it rested). One request that never wakes it (_req_once); a
        client without it, a timeout or any other answer is not asleep."""
        builtin = getattr(self.client, "_builtin", None)
        once = getattr(self.client, "_req_once", None)
        if not (callable(builtin) and callable(once) and builtin()):
            return False
        try:
            once("/api/version", None, 1.0)
        except SEM.SemanticError as e:
            return bool(e.refused)
        except Exception:  # noqa: BLE001
            return False
        return False

    def summary(self, out: Path, tips_file: Path, them_label: str = "") -> dict:
        """<stem>.semantic-summary.json + one log line: totals, latency, every hit with its PM rating
        and whether a model tip on the same topic followed (or the hit was the only answer)."""
        if self.q:
            # PB-272: the call ended with them never embedded (fix r1: also when a batch was still waiting)
            self.count("unmatched" if not self.has_targets() else "left_at_end", len(self.q))
            self.q.clear()
        with self.acct_lock:
            tot, lat, hits = dict(self.tot), list(self.lat_all), [dict(h) for h in self.hit_list]
            blat = list(self.batch_ms)
        fb = dict(self.feedback)
        for r in _read_jsonl(call_layout.sidecar_of(out, ".feedback.jsonl")):
            v = str(r.get("value") or "")
            verdict, sep, rest = v.partition("|")
            if sep:
                for marker in ("|c=", "|r="):
                    i = rest.rfind(marker)
                    if i >= 0:
                        rest = rest[:i]
                fb[rest] = verdict
        tips = [x for x in _read_jsonl(tips_file) if x.get("kind") in ("tip", "answer")]
        model_tips = []
        for x in tips:
            txt = " ".join(str(x.get(k) or "") for k in ("gist", "phrase", "note"))
            if isinstance(x.get("items"), list):
                txt += " " + " ".join(map(str, x["items"]))
            model_tips.append((_secs(x.get("src") or x.get("t")), txt))
        # Same topic: cosine with the hit's entry text (when Ollama still answers), else shared words.
        # PB-474: the built-in engine may have rested in the quiet end of the call; never start it again only for
        # the summary (shared words then, no model memory)
        asleep = self.state == "on" and self._engine_asleep()
        use_vec = self.state == "on" and not asleep
        rated = collections.Counter()
        followed = collections.Counter()
        for h in hits:
            h["rating"] = fb.get(h["key"])
            if h["rating"]:
                rated[h["rating"]] += 1
            if h["kind"] == "sos":
                h["followed"] = None
                continue
            t0 = _secs(h["t"])
            near = [txt for ts, txt in model_tips if t0 is not None and ts is not None and -5 <= ts - t0 <= 90]
            if not near:
                h["followed"] = "only_answer"
            else:
                same = False
                if use_vec:
                    try:
                        v = self.client.embed([h["text"] or h["gist"]] + near, timeout=self.f("semantic_timeout_s"))
                        same = bool((v[1:] @ v[0]).max() >= self.f("semantic_fact_min") - 0.05)
                    except SEM.SemanticError:
                        use_vec = False
                if not use_vec:
                    hw = set(tokens(h["text"] or h["gist"]))
                    same = any(sum(1 for w in set(tokens(x)) if any(tok_match(w, y) for y in hw)) >= 2 for x in near)
                h["followed"] = "same_topic" if same else "other_topic"
            followed[h["followed"]] += 1
            h.pop("text", None)
        for h in hits:
            h.pop("text", None)
        mem = None
        if self.enabled and self.state == "on" and not asleep:
            try:
                mem = self.client.model_memory()
            except Exception:  # noqa: BLE001
                mem = None
        st = self.client.stats()
        res = {
            "model": self.client.model, "ollama_version": self.ver, "state_final": self.state,
            "switch": "on" if self.enabled else "off", "reason_final": self.reason,
            "minutes": round((time.time() - self.started) / 60, 1),
            "totals": {"lines_embedded": tot.get("lines", 0), "embed_calls": st["calls"], "texts_embedded": st["texts"],
                       "errors": tot.get("errors", 0), "timeouts": tot.get("timeouts", 0), "queue_drops": tot.get("dropped", 0),
                       "near_misses": tot.get("near", 0), "index_chunks_added": tot.get("index_chunks", 0),
                       "off_events": tot.get("off_events", 0),
                       # PB-272: batch requests, the lines in them, lines too short and lines with nothing to match
                       "batches": tot.get("batches", 0), "batch_lines": tot.get("batch_lines", 0),
                       "lines_skipped_short": tot.get("skipped_short", 0),
                       "lines_skipped_nothing_to_match": tot.get("unmatched", 0),
                       "lines_not_embedded_at_end": tot.get("left_at_end", 0)},
            "latency_ms": {"n": len(lat), "median": self._pct(lat, 0.5), "p90": self._pct(lat, 0.9),
                           "max": round(max(lat)) if lat else None},
            # PB-272 fix r1: latency_ms stays per line (a batch's time shared by its lines), comparable with earlier calls
            "batch_latency_ms": {"n": len(blat), "median": self._pct(blat, 0.5), "p90": self._pct(blat, 0.9),
                                 "max": round(max(blat)) if blat else None},
            "hits": {"facts": tot.get("hits_fact", 0), "cards": tot.get("hits_card", 0), "sos": tot.get("hits_sos", 0),
                     "total": len(hits), "list": hits},
            "rated": {"rated": sum(rated.values()), "used": rated.get("used", 0), "partly": rated.get("partly", 0),
                      "not_useful": rated.get("not_useful", 0)},
            "followed": {"same_topic": followed.get("same_topic", 0), "other_topic": followed.get("other_topic", 0),
                         "only_answer": followed.get("only_answer", 0)},
            "ollama_memory": mem,
        }
        write_json_atomic(call_layout.sidecar_of(out, ".semantic-summary.json"), res)
        ram = f", Ollama model RAM {mem['size_mb']} MB" if mem else ""
        tt = res["totals"]
        skipped = tt["lines_skipped_short"] + tt["lines_skipped_nothing_to_match"] + tt["lines_not_embedded_at_end"]
        log(f"semantic summary: {res['minutes']} min, {tt['lines_embedded']} lines, {st['calls']} embed calls, "
            f"{tt['batches']} batches ({tt['batch_lines']} lines), skipped {skipped} (short {tt['lines_skipped_short']}, "
            f"nothing to match {tt['lines_skipped_nothing_to_match']}, at the end {tt['lines_not_embedded_at_end']}), "
            f"batch latency median {res['batch_latency_ms']['median']} ms, "
            f"latency median {res['latency_ms']['median']} ms p90 {res['latency_ms']['p90']} ms, hits {len(hits)} "
            f"(facts {res['hits']['facts']}, cards {res['hits']['cards']}, sos {res['hits']['sos']}), rated used "
            f"{res['rated']['used']} partly {res['rated']['partly']} not useful {res['rated']['not_useful']}, "
            f"followed by a tip on the same topic {res['followed']['same_topic']}, only answer {res['followed']['only_answer']}{ram}")
        return res


def _read_jsonl(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(d, dict):
                    out.append(d)
    except OSError:
        pass
    return out


def _secs(hms) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})", str(hms or ""))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


# --------------------------------------------------------------------------- Mic watchdog decision

def mic_watchdog(*, now_t: float, alive: bool, switching: bool, stalled: bool, muted: bool,
                 started_at: float, last_feed: float | None, last_nonzero: float | None, unmuted_at: float,
                 last_restart: float, streak: int, fed_s: float, device: str, auto_switched: bool,
                 stall_s: float = 12.0, zero_s: float = 10.0) -> tuple[str | None, float, float]:
    """Pure decision for the mic watchdog. Returns (action, silent_s, zero_for_s) where action is
    None | "restart" | "switch_builtin" | "recovered".
    - silent_s: no chunk from audiocap at all (counted from the process start as a grace period);
    - zero_for_s: chunks arrive but every sample is exactly 0 (digital silence), not muted;
    - retries back off 20, 20, 30, 45, 60, 60 ... s and never stop;
    - after 2 failed restarts in a row the mic moves to the Mac's built-in microphone once;
    - recovery needs audio that arrived after the last restart (>= 2 s of it), so a fresh
      process start alone is not taken for a recovery."""
    start = started_at or now_t
    silent_s = now_t - max(last_feed or 0.0, start)
    zero_for = 0.0 if muted else now_t - max(last_nonzero or 0.0, start, unmuted_at or 0.0)
    stuck = silent_s > stall_s or zero_for > zero_s
    retry_s = min(60.0, 20 * 1.5 ** max(0, streak - 2)) if streak > 1 else 20.0
    if alive and not switching and not stalled and stuck and now_t - last_restart > retry_s:
        if streak >= 2 and device != "builtin" and not auto_switched:
            return "switch_builtin", silent_s, zero_for
        return "restart", silent_s, zero_for
    if (streak and not stuck and silent_s < 2 and last_feed is not None and last_feed > last_restart
            and fed_s >= 2 and (muted or (last_nonzero is not None and last_nonzero > last_restart))):
        return "recovered", silent_s, zero_for
    return None, silent_s, zero_for


def muted_warning(*, muted: bool, them_talk_s: float, now_t: float, last_warn: float | None,
                  talk_s: float = 60.0, repeat_s: float = 300.0) -> bool:
    """PB-104 (rules/recording.yaml > muted_mic): a new "your mic is muted in Pacenote" warning is due. The other side
    has talked talk_s seconds in all since the PM muted the mic in Pacenote, and the last warning of this call was at
    least repeat_s ago (one muted span or several)."""
    return bool(muted and them_talk_s >= talk_s and (last_warn is None or now_t - last_warn >= repeat_s))


def tap_recovery(*, now_t: float, live: bool, zero_since: float, output_playing, done: bool,
                 zero_s: float = 45.0) -> bool:
    """0.8.7 (rules/recording.yaml > tap_recovery): rebuild the system audio tap once per call when the call is live,
    the call audio has been exact zeros for zero_s and the default output device is playing. output_playing may be
    a callable, asked only when everything else holds (it starts a short audiocap query)."""
    if not live or done or now_t - zero_since < zero_s:
        return False
    return bool(output_playing() if callable(output_playing) else output_playing)


def call_audio_state(*, now_t: float, zero_since: float, output_playing, zero_s: float = 45.0) -> str:
    """PB-245 (rules/recording.yaml > tap_recovery > report): "zeros" when the call channel has given only exact zeros
    for zero_s while the default output device is running, in standby too (a tap that is broken from the start never
    showed: standby waited for a call side that could not be heard). "ok" otherwise. A running output is not proof of
    sound (a call app holds it open in a silent wait), so this is a report, not a verdict. output_playing may be a
    callable, asked only when the zeros are long enough."""
    if now_t - zero_since < zero_s:
        return "ok"
    return "zeros" if (output_playing() if callable(output_playing) else output_playing) else "ok"


def call_audio_zero_clock(*, last_nonzero: float | None, started_at: float | None, now_t: float,
                          episode: float | None) -> tuple[float, float | None]:
    """PB-410: where the call channel's zero clock starts, and the open zeros episode. A rebuild of the system tap
    moves started_at to now; counting from it made the warning end ("non-zero samples again") although nothing was
    heard. While an episode is open (the warning was raised) the clock stays at its start until a non-zero sample
    arrives after that start; a rebuild never closes it. Returns (zero_since, episode); episode is None when closed."""
    heard = last_nonzero or 0.0
    if episode is not None and heard <= episode:
        return episode, episode
    return max(heard, started_at or now_t), None


def call_audio_report(*, alive: bool, output_playing, last_nonzero: float | None, started_at: float | None,
                      now_t: float, episode: float | None, prev: str, zero_s: float = 45.0) -> dict:
    """PB-410: one report pass for status.json call_audio. Returns ca, z_since, episode and log (None, "zeros" or
    "again"). During a tap rebuild the process is gone for a moment: while an episode is open the status is held
    then, not reset. "again" is logged only when a non-zero sample really closed the episode."""
    z_since, ep = call_audio_zero_clock(last_nonzero=last_nonzero, started_at=started_at, now_t=now_t, episode=episode)
    if alive:
        ca = call_audio_state(now_t=now_t, zero_since=z_since, output_playing=output_playing, zero_s=zero_s)
    else:
        ca = prev if ep is not None else "ok"
    if ca == "zeros" and ep is None:
        ep = z_since
    log_kind = None
    if ca != prev:
        log_kind = "zeros" if ca == "zeros" else ("again" if ep is None else None)
    return {"ca": ca, "z_since": z_since, "episode": ep, "log": log_kind}


def mic_audio_state(*, now_t: float, since: float, last_nonzero: float | None, unmuted_at: float, muted: bool,
                    blocked: bool, zero_s: float = 60.0) -> str:
    """PB-293: what status.json says about the mic channel for the window's warning. "blocked": Windows blocks the
    microphone (audiocap exit 3). "zeros": only exact digital zeros for zero_s, counted from the call's start, the last
    non-zero sample or the last unmute (never from an audiocap restart, which the stall watchdog repeats every 20-60 s).
    A quiet room still has tiny non-zero samples, so it stays "ok"; a muted mic is "ok"."""
    if blocked:
        return "blocked"
    if muted:
        return "ok"
    return "zeros" if now_t - max(last_nonzero or 0.0, since, unmuted_at or 0.0) >= zero_s else "ok"


def capture_exit_error(source: str, code: int, platform: str = sys.platform) -> tuple[str, bool]:
    """PB-293: the error line of an audiocap that exited, and whether it means a blocked microphone. On Windows
    audiocap.exe exits with 3 when the privacy settings block the microphone; the Mac audiocap uses 3 for the system tap,
    so only a Windows mic counts."""
    base = f"audiocap {source} exited with {code} (see logs/audiocap-{source}.log)"
    if source == "mic" and code == 3 and platform == "win32":
        return f"{base}: Windows blocks the microphone (Settings > Privacy & security > Microphone)", True
    return base, False


def output_playing(timeout: float = 3.0) -> bool:
    """The default output device is running (audiocap --output-running prints 1 or 0). False when unknown."""
    try:
        r = subprocess.run([str(BIN), "--output-running"], capture_output=True, text=True, timeout=timeout, encoding="utf-8")
        return r.stdout.strip() == "1"
    except (OSError, subprocess.SubprocessError):
        return False


# --------------------------------------------------------------------------- Speaker identification (v37)
# The system channel mixes everybody on the other side. Every `them` segment with >= 1 s of speech
# gets a voice embedding (sherpa-onnx, wespeaker ResNet34, 256 floats) in a worker thread; an
# online clustering per call turns them into speakers S1, S2, ... The PM names them in the window;
# names go to a local voice library (<tool root>/voices/voices.json) that later only SUGGESTS names.

SPEAKER_MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
                     "wespeaker_en_voxceleb_resnet34_LM.onnx")
SID_RX = re.compile(r"^S(\d+)$")
TAGGED_LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?) \[(S\d+)\] \((\w+)\): ")
PLAIN_LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?) \((\w+)\): ")


def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).ravel()
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def cosine(a, b) -> float:
    return float(np.dot(unit(a), unit(b)))


def _pb_varint(n: int) -> bytes:
    out = b""
    while True:
        x, n = n & 0x7F, n >> 7
        if n:
            out += bytes([x | 0x80])
        else:
            return out + bytes([x])


def _pb_bytes_field(num: int, data: bytes) -> bytes:
    return _pb_varint((num << 3) | 2) + _pb_varint(len(data)) + data


CMN_META = _pb_bytes_field(14, _pb_bytes_field(1, b"feature_normalize_type") + _pb_bytes_field(2, b"global-mean"))


def cmn_model_path(model: Path, fallback_dir: Path | None = None) -> Path:
    """sherpa-onnx subtracts the per-utterance feature mean (CMN) only when the model metadata
    says feature_normalize_type=global-mean. The published wespeaker export lacks that key; without
    CMN the embedding follows loudness and two different people score 0.6-0.9 (measured on real
    speech), so no threshold separates them. ONNX is protobuf: appending one metadata_props entry
    (field 14) to the file adds the key without any extra package. The downloaded model is patched
    in place (atomic replace, once); a symlinked or read-only model gets a <stem>.cmn.onnx copy."""
    data = model.read_bytes()
    if b"feature_normalize_type" in data:
        return model
    if not model.is_symlink():
        try:
            tmp = model.with_name(model.name + f".{os.getpid()}.tmp")
            tmp.write_bytes(data + CMN_META)
            os.replace(tmp, model)
            log(f"speakers: {model.name} patched for per-utterance mean normalisation")
            return model
        except OSError:
            pass
    for d in (model.parent, fallback_dir):
        if d is None:
            continue
        target = d / (model.stem + ".cmn.onnx")
        try:
            if target.exists() and target.stat().st_size == len(data) + len(CMN_META):
                return target
            d.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
            tmp.write_bytes(data + CMN_META)
            os.replace(tmp, target)
            return target
        except OSError:
            continue
    raise OSError(f"cannot write {model.stem}.cmn.onnx next to the model")


class SpeakerEmbedder:
    """sherpa-onnx speaker embedding extractor; embed() returns a unit vector."""

    MAX_S = 10.0   # longer segments: the middle 10 s is enough and keeps the worker fast

    def __init__(self, model: Path, threads: int = 1):
        import sherpa_onnx  # type: ignore
        self.path = cmn_model_path(model, STATE)
        conf = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(self.path), num_threads=threads)
        if not conf.validate():
            raise RuntimeError(f"invalid speaker model {self.path}")
        self.ex = sherpa_onnx.SpeakerEmbeddingExtractor(conf)
        self.dim = int(self.ex.dim)
        self.lock = threading.Lock()

    def embed(self, audio: np.ndarray) -> np.ndarray:
        audio = np.asarray(audio, dtype=np.float32)
        n = int(self.MAX_S * SR)
        if len(audio) > n:
            k = (len(audio) - n) // 2
            audio = audio[k:k + n]
        with self.lock:
            s = self.ex.create_stream()
            s.accept_waveform(SR, audio)
            s.input_finished()
            return unit(self.ex.compute(s))


def speaker_model_path(cfg: dict) -> Path:
    p = Path(os.path.expanduser(str(cfg.get("speaker_model") or DEFAULTS["speaker_model"])))
    return p if p.is_absolute() else ROOT / p


def load_embedder(cfg: dict, threads: int = 1) -> tuple["SpeakerEmbedder | None", str]:
    """(embedder, "") or (None, reason). Never raises: speakers are optional."""
    if cfg.get("speakers_enabled", True) in (False, "false", "off", "0", 0):
        return None, "disabled in config.json (speakers_enabled)"
    try:
        import sherpa_onnx  # type: ignore  # noqa: F401
    except Exception as e:  # noqa: BLE001
        return None, f"sherpa-onnx not installed ({type(e).__name__}); run bin/install-voices.sh"
    model = speaker_model_path(cfg)
    if not model.exists():
        return None, f"model missing: {model} ; run bin/install-voices.sh"
    try:
        return SpeakerEmbedder(model, threads), ""
    except Exception as e:  # noqa: BLE001
        return None, f"speaker model failed to load ({e!r})"


class EmbedJob:
    def __init__(self, audio: np.ndarray):
        self.audio = audio
        self.done = threading.Event()
        self.result: np.ndarray | None = None

    def wait(self, timeout: float) -> np.ndarray | None:
        self.done.wait(timeout)
        return self.result


class EmbedWorker(threading.Thread):
    """One thread computes embeddings. The queue is bounded: when the worker is behind, the
    oldest job is dropped (its line simply gets no new embedding). submit() never blocks."""

    def __init__(self, embed_fn, maxlen: int = 8):
        super().__init__(daemon=True)
        self.embed_fn = embed_fn
        self.maxlen = max(1, int(maxlen))
        self.q: list[EmbedJob] = []
        self.cond = threading.Condition()
        self.stopped = False
        self.dropped = 0
        self.done_n = 0
        self.ms: list[float] = []
        self.err_logged = False

    def submit(self, audio: np.ndarray) -> EmbedJob:
        job = EmbedJob(audio)
        with self.cond:
            while len(self.q) >= self.maxlen:
                old = self.q.pop(0)
                old.done.set()
                self.dropped += 1
            self.q.append(job)
            self.cond.notify()
        return job

    def run(self) -> None:
        while True:
            with self.cond:
                while not self.q and not self.stopped:
                    self.cond.wait(0.5)
                if not self.q:
                    return
                job = self.q.pop(0)
            t0 = time.time()
            try:
                job.result = self.embed_fn(job.audio)
                self.done_n += 1
                self.ms = (self.ms + [1000 * (time.time() - t0)])[-20:]
            except Exception as e:  # noqa: BLE001
                if not self.err_logged:
                    self.err_logged = True
                    log(f"speakers: embedding failed ({e!r})")
            finally:
                job.done.set()

    def stop(self) -> None:
        with self.cond:
            self.stopped = True
            self.cond.notify_all()


# PB-355 (rules/asr.yaml > speakers, research P-17): mirrored here, a test keeps the two in step.
VOICE_RULES: dict = {"live_max_rtf": 0.3, "after_call_s": 25, "keep_max_s": 1800, "after_call_threads": 4,
                     # PB-378: the call's own measure is a sliding window, with hysteresis and a cap on switches
                     "window_s": 60, "warmup_s": 15, "slow_hold_s": 30, "live_on_rtf": 0.25, "fast_hold_s": 60,
                     "max_switches": 4, "catch_up_gap_s": 0.2}
# PB-378 (rules/asr.yaml > call_measure): a call's speed is stored only when other programs left the processor free
MEASURE_RULES: dict = {"max_load_per_core": 1.0, "max_busy_share": 0.25, "sample_s": 10}


class HostLoad:
    """PB-378: how loaded the computer was during the call, from the 1-minute load average per core, sampled at most
    every sample_s. busy() is True when more than max_busy_share of the samples were over max_load_per_core (more
    work waiting than cores: a build or another heavy program), so a short call loaded only at its start counts too;
    None when the system has no load average (Windows), then nothing is known."""

    def __init__(self, rules: dict | None = None, loadavg=None, cores: int | None = None, clock=time.monotonic):
        self.r = rules or MEASURE_RULES
        self.la = loadavg if loadavg is not None else (os.getloadavg if hasattr(os, "getloadavg") else None)
        self.n = max(1, int(cores or os.cpu_count() or 1))
        self.clock = clock
        self.samples: list[float] = []
        self.last: float | None = None

    def sample(self) -> None:
        if self.la is None:
            return
        t = self.clock()
        if self.last is not None and t - self.last < float(self.r["sample_s"]):
            return
        self.last = t
        try:
            self.samples = (self.samples + [float(self.la()[0]) / self.n])[-720:]
        except (OSError, ValueError, TypeError, IndexError):
            pass

    def per_core(self) -> float | None:
        s = sorted(self.samples)
        return s[len(s) // 2] if s else None

    def busy(self) -> bool | None:
        if not self.samples:
            return None
        bar = float(self.r["max_load_per_core"]) + 1e-9
        return sum(1 for x in self.samples if x > bar) > float(self.r["max_busy_share"]) * len(self.samples)


def stored_rtf(cfg: dict, root: Path | None = None) -> float | None:
    """PB-355: the measured RTF of this call's model in this power state (asr_model.json); None when never measured."""
    try:
        st = ASR.load_state((root or ROOT) / ASR.STATE_NAME)
        s = ASR._speed(st.get("measured") or {}, str(cfg.get("model") or ""), bool(cfg.get("on_battery")))
    except Exception:  # noqa: BLE001
        return None
    return 1.0 / s if s and s > 0 else None


# PB-354 (rules/asr.yaml > load_mode, research P-16, owner decision 3): mirrored here, a test keeps the two in step.
LOAD_RULES: dict = {"modes": ["auto", "full", "light"], "default": "auto", "light_soft_segment": 10.0,
                    "battery_below_pct": 20, "thermal": ["serious", "critical"], "memory": ["warn", "critical"]}
POWER_NAME = "power.json"       # <root>/state/power.json, written by the app (PowerWatch on the Mac, power.rs on Windows)


def load_setting(state: dict | None, rules: dict | None = None) -> str:
    """PB-354: the person's load mode in Settings (asr_model.json > load_mode); anything else reads as the default."""
    r = rules or LOAD_RULES
    v = str((state or {}).get("load_mode") or "").lower()
    return v if v in r["modes"] else r["default"]


def load_signals(root: Path | None = None) -> dict:
    """PB-354: the app's power signals: on_battery, battery_percent, thermal, memory (fixed words, numbers). {} when
    the app wrote none."""
    try:
        d = json.loads(((root or ROOT) / "state" / POWER_NAME).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load_decision(setting: str, signals: dict, rtf: float | None, bar: float | None,
                  rules: dict | None = None) -> tuple[bool, str | None]:
    """PB-354: -> (light, reason). light: Light by hand (reason manual). full: never. auto: Light when this call's model
    was measured over the bar, on battery under battery_below_pct, on a thermal limit or on memory pressure; the first
    of these names the reason. Decided once at the start: the call keeps it."""
    r = rules or LOAD_RULES
    if setting == "light":
        return True, "manual"
    if setting != "auto":
        return False, None
    if rtf is not None and bar is not None and float(rtf) > float(bar) + 1e-9:
        return True, "benchmark"
    pct = signals.get("battery_percent")
    if signals.get("on_battery") is True and isinstance(pct, (int, float)) and pct < float(r["battery_below_pct"]):
        return True, "battery"
    if str(signals.get("thermal") or "") in r["thermal"]:
        return True, "thermal"
    if str(signals.get("memory") or "") in r["memory"]:
        return True, "memory"
    return False, None


def lightest_model(rules: dict, have) -> tuple[str | None, str | None]:
    """PB-354: Light by hand: the lightest verified model other than the default (the list is most accurate first).
    -> (installed one or None, the one wanted when it is not on this computer). Windows has one live model: (None, None)."""
    dflt = ASR.default_repo(rules)
    light = [m["repo"] for m in rules.get("models") or [] if m.get("verified", True) and m["repo"] != dflt]
    if not light:
        return None, None
    for repo in reversed(light):
        if have(repo):
            return repo, None
    return None, light[-1]


def resolve_load(cfg: dict, root: Path | None = None, have=None, rules: dict | None = None) -> dict:
    """PB-354: the call's load mode, set in cfg as load_setting, load_mode (light or full) and load_reason. Light: no
    line embedding in the call (semantic_enabled off), voices named after the call (Windows only, PB-378), longer phrases (soft cut
    light_soft_segment). Only Light by hand changes the model (owner rule W3: never a lighter model by itself; Auto keeps
    the measured pick), and never a model the start request or the person chose. Auto off, Full: cfg as before."""
    r = rules or LOAD_RULES
    root = root or ROOT
    try:
        state = ASR.load_state(root / ASR.STATE_NAME)
    except Exception:  # noqa: BLE001
        state = {}
    setting = load_setting(state, r)
    signals = load_signals(root)
    if "on_battery" not in signals:
        signals = dict(signals, on_battery=bool(cfg.get("on_battery")))
    batt = bool(cfg.get("on_battery"))
    try:
        fr = ASR.rules_for()["first_run"]
        bar = float(fr["battery_max_rtf"] if batt else fr["max_rtf"])
    except Exception:  # noqa: BLE001
        bar = None
    light, reason = load_decision(setting, signals, stored_rtf(cfg, root), bar, r)
    cfg.update(load_setting=setting, load_mode="light" if light else "full", load_reason=reason)
    if not light:
        return cfg
    if cfg.get("semantic_enabled", True) not in (False, "false", "off", "0", 0):
        cfg["semantic_enabled"] = False
        cfg["load_semantic_off"] = True
    cfg["voices_after_call"] = True
    cfg["soft_segment"] = max(float(cfg.get("soft_segment", DEFAULTS["soft_segment"])), float(r["light_soft_segment"]))
    if reason == "manual" and cfg.get("asr_model_source") not in ("pinned", "person"):
        try:
            asr_rules = ASR.rules_for()
            repo, wanted = lightest_model(asr_rules, have or ASR.installed)
        except Exception:  # noqa: BLE001
            repo, wanted = None, None
        if repo:
            cfg.update(model=repo, asr_model_source="light", asr_model_wanted=None)
        elif wanted:
            cfg["asr_model_wanted"] = wanted
    return cfg


def voices_may_wait(platform: str | None = None) -> bool:
    """PB-378 (owner, 24.12): on the Mac the voices are always named live, as in 0.35.1; PB-355's postponing (from the
    stored speed or this call's own measure) applies only on Windows (and other systems)."""
    return (platform or sys.platform) != "darwin"


def voices_live(rtf: float | None, rules: dict | None = None) -> bool:
    """PB-355: voice prints during the call only with headroom (RTF at most live_max_rtf). Never measured: live."""
    return rtf is None or float(rtf) <= float((rules or VOICE_RULES)["live_max_rtf"]) + 1e-9


class AfterCallVoices:
    """PB-355: on a computer without headroom no voice print is computed during the call. The other side's lines are
    held in memory in their order (times, the middle of the audio, the text for the speaker's quotes; nothing is
    written), their prints are computed from End call on (longest lines first, so most of the speech is covered) while
    the tail is transcribed and then until after_call_s after End call, and every held line is tagged in order through
    observe_late, before named.md; a known voice is named by itself, no card opens. A line whose print did not fit
    the budget is tagged like a short line (the speaker just before it, or none)."""

    def __init__(self, deferred: bool, rules: dict | None = None, clock=time.monotonic, allow: bool = True, pinned: bool = False):
        self.r = dict(VOICE_RULES, **(rules or {}))
        self.allow = bool(allow)               # PB-378 (owner): False on the Mac, the voices are always live there
        self.deferred = bool(deferred) and self.allow
        self.pinned = bool(pinned) and self.deferred     # Light mode (PB-354): held for the whole call, whatever its speed
        self.clock = clock
        self.items: list[dict] = []
        self.kept_s = 0.0
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.thread: threading.Thread | None = None
        self.deadline: float | None = None
        self.embedded = 0
        # PB-378: the call's own measure (seconds of speech and of decoding), a sliding window over the latest decodes
        self.seen = [0.0, 0.0]
        self.speech_s = 0.0
        self.win: collections.deque = collections.deque()
        self.window_rtf: float | None = None
        self.steady = {"audio_s": 0.0, "decode_s": 0.0}      # after the warm-up: what the next call may start from
        self.over_s = self.under_s = 0.0
        self.switches = 0
        self.on_change = None                 # f(deferred): the call loop starts the live voices or keeps the roster
        self.inflight = 0
        self.catcher: threading.Thread | None = None

    def _measure(self, meter: dict) -> None:
        """Only the steady measure for asr_model.json, no switching (the Mac, and Light)."""
        audio, dec = float(meter.get("audio_s") or 0), float(meter.get("decode_s") or 0)
        da, dd = audio - self.seen[0], max(0.0, dec - self.seen[1])
        self.seen = [audio, dec]
        if da > 1e-9:
            if self.speech_s >= float(self.r["warmup_s"]):
                self.steady["audio_s"] += da
                self.steady["decode_s"] += dd
            self.speech_s += da

    def check(self, meter: dict) -> bool:
        """PB-378: this call's own measure, as a sliding window of window_s seconds of speech over the latest decodes
        (the decodes of the first warmup_s seconds of speech after the model load are left out). Over live_max_rtf for
        slow_hold_s seconds of speech: the new lines are held. Back at live_on_rtf or under for fast_hold_s: the live
        voices start again (the held lines are tagged in order by catch_up). At most max_switches per call, and a
        switch to live only while one back is still allowed, so a flapping computer ends held. From End call on the
        choice stays (the tail's lines follow the call's)."""
        if self.deadline is not None:
            return self.deferred
        if self.pinned:                        # Light: "a call keeps the mode it started with"; the measure still counts
            self._measure(meter)
            return True
        audio, dec = float(meter.get("audio_s") or 0), float(meter.get("decode_s") or 0)
        da, dd = audio - self.seen[0], max(0.0, dec - self.seen[1])
        if not self.allow:                     # PB-378: the Mac only keeps the steady measure for asr_model.json
            self._measure(meter)
            return False
        self.seen = [audio, dec]
        if da <= 1e-9:
            return self.deferred
        start, self.speech_s = self.speech_s, self.speech_s + da
        if start < float(self.r["warmup_s"]):
            return self.deferred
        self.steady["audio_s"] += da
        self.steady["decode_s"] += dd
        self.win.append((da, dd))
        w = float(self.r["window_s"])
        while len(self.win) > 1 and sum(a for a, _ in self.win) - self.win[0][0] >= w:
            self.win.popleft()
        held = sum(a for a, _ in self.win)
        if held < w:
            return self.deferred
        rtf = sum(d for _, d in self.win) / held
        self.window_rtf = rtf
        cap = int(self.r["max_switches"])
        one = dd / da                     # this decode: only slow decodes in a slow window count (a spike that ended
        on = float(self.r["live_on_rtf"]) + 1e-9          # stops counting, it does not wait for the window to forget it)
        if not self.deferred:
            self.over_s = 0.0 if voices_live(rtf, self.r) else self.over_s + (da if not voices_live(one, self.r) else 0.0)
            if self.over_s >= float(self.r["slow_hold_s"]) and self.switches < cap:
                self._switch(True, rtf)
        else:
            self.under_s = 0.0 if rtf > on else self.under_s + (da if one <= on else 0.0)
            if self.under_s >= float(self.r["fast_hold_s"]) and self.switches + 2 <= cap:
                self._switch(False, rtf)
        return self.deferred

    def _switch(self, deferred: bool, rtf: float) -> None:
        self.deferred = deferred
        self.switches += 1
        self.over_s = self.under_s = 0.0
        log(f"speakers: transcription at {rtf:.2f} x real time over the last {self.r['window_s']} s of speech, "
            + ("voices wait (named later)" if deferred else "voices are named live again")
            + f" (switch {self.switches} of at most {self.r['max_switches']})")
        if self.on_change is not None:
            try:
                self.on_change(deferred)
            except Exception as e:  # noqa: BLE001
                log(f"speakers: {e!r}")

    def pending(self) -> bool:
        """Held lines not tagged yet: a new line waits behind them, so the lines are tagged in their order."""
        with self.lock:
            return bool(self.items) or self.inflight > 0

    def step(self, embed_fn, tracker) -> bool:
        """PB-378: one held line (the oldest) gets its voice print and its speaker, during the call. -> one was done."""
        with self.lock:
            if not self.items:
                return False
            x = min(self.items, key=lambda x: x["t0"])
            self.items.remove(x)
            if x["audio"] is not None:
                self.kept_s = max(0.0, self.kept_s - len(x["audio"]) / SR)
            self.inflight += 1
        try:
            emb = x["emb"]
            if emb is None and x["audio"] is not None and embed_fn is not None:
                try:
                    emb = embed_fn(x["audio"].astype(np.float32))
                    self.embedded += 1
                except Exception as e:  # noqa: BLE001
                    log(f"speakers: voice print failed ({e!r})")
            with tracker.lock:
                now_info = tracker.now_info
                sid = tracker.observe_late(x["t"], x["t0"], x["t1"], emb, x["dur"], x["text"])
                tracker.now_info = now_info        # an old line never shows as "Now speaking"
            if sid:
                tracker.after_line(sid)
        finally:
            with self.lock:
                self.inflight -= 1
        return True

    def catch_up(self, embed_fn, tracker, idle, wait=None) -> None:
        """PB-378: while the voices are live again, the held lines are tagged in order, one per step, only while the
        speech model has nothing waiting (idle()), with catch_up_gap_s between steps; it stops when the voices wait
        again or the call ends (the rest is tagged after End call)."""
        gap = float(self.r["catch_up_gap_s"])
        pause = wait or self.closed.wait
        while not self.closed.is_set() and self.deadline is None and not self.deferred:
            if not idle():
                pause(gap)
                continue
            if not self.step(embed_fn, tracker):
                return
            pause(gap)

    def start_catch_up(self, embed_fn, tracker, idle) -> None:
        if self.catcher is not None and self.catcher.is_alive():
            return
        self.catcher = threading.Thread(target=self.catch_up, args=(embed_fn, tracker, idle), daemon=True)
        self.catcher.start()

    def hold(self, t_hms: str, t_start: float, t_end: float, audio, dur: float, text: str) -> None:
        a = None
        if audio is not None:
            a = np.asarray(audio, dtype=np.float32)
            n = int(SpeakerEmbedder.MAX_S * SR)       # the same middle that embed() takes
            if len(a) > n:
                k = (len(a) - n) // 2
                a = a[k:k + n]
            a = a.astype(np.float16)
        with self.lock:
            self.items.append({"t": t_hms, "t0": t_start, "t1": t_end, "audio": a, "dur": float(dur), "text": text,
                               "emb": None})
            if a is not None:
                self.kept_s += len(a) / SR
            while self.kept_s > float(self.r["keep_max_s"]):      # bounded memory: the shortest lines lose theirs
                held = [x for x in self.items if x["audio"] is not None]
                x = min(held, key=lambda x: x["dur"])
                self.kept_s -= len(x["audio"]) / SR
                x["audio"] = None

    def _next(self) -> tuple[dict, np.ndarray] | None:
        with self.lock:
            todo = [x for x in self.items if x["audio"] is not None and x["emb"] is None]
            if not todo:
                return None
            x = max(todo, key=lambda x: x["dur"])
            return x, x["audio"]

    def start(self, embed_fn) -> None:
        """At End call: the choice is final; when held, the prints are computed in the background while the tail adds
        lines, and once it is done (finish) until after_call_s after End call."""
        self.deadline = self.clock() + float(self.r["after_call_s"])
        if embed_fn is None or not (self.deferred or self.pending()):     # PB-378: a call that ended live may hold lines
            return

        def run() -> None:
            while not (self.closed.is_set() and self.clock() >= self.deadline):
                nxt = self._next()
                if nxt is None:
                    if self.closed.is_set():
                        return
                    self.closed.wait(0.05)
                    continue
                x, audio = nxt
                try:
                    x["emb"] = embed_fn(audio.astype(np.float32))
                    self.embedded += 1
                except Exception as e:  # noqa: BLE001
                    log(f"speakers: after-call voice print failed ({e!r})")
                with self.lock:
                    x["audio"] = None          # done (or failed): never tried again, the memory goes
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def finish(self, tracker) -> int:
        """After the tail: wait for the prints (at most until the budget ends), then tag the held lines in order.
        -> lines tagged."""
        self.closed.set()
        if self.catcher is not None:
            self.catcher.join(5.0)             # PB-378: the live catch-up ends its line first
        if self.thread is not None:
            self.thread.join(max(0.0, (self.deadline or 0) - self.clock()) + 1.0)
        with self.lock:
            items = sorted(self.items, key=lambda x: x["t0"])
            self.items = []
            self.kept_s = 0.0
        tagged = 0
        for x in items:
            sid = tracker.observe_late(x["t"], x["t0"], x["t1"], x["emb"], x["dur"], x["text"])
            if sid:
                tracker.name_known(sid)
                tagged += 1
        log(f"speakers: after the call {self.embedded} voice print(s), {tagged} of {len(items)} line(s) tagged")
        return tagged


def prune_embeddings(embs: list, max_n: int = 20) -> list:
    """Keep at most max_n embeddings, oldest first in the list. While over the limit, drop the
    older one of the most similar pair: the newest voices stay, and near-duplicates go first."""
    embs = list(embs)
    while len(embs) > max_n:
        m = np.array([unit(e) for e in embs])
        s = m @ m.T
        np.fill_diagonal(s, -9.0)
        i, j = np.unravel_index(int(np.argmax(s)), s.shape)
        del embs[min(i, j)]
    return embs


def _round_emb(v) -> list:
    return [round(float(x), 4) for x in unit(v)]


def voice_core(members: list, new_min_s: float, learn: float) -> list | None:
    """The lines a named speaker teaches the voice library (rules/voices.yaml > learning): the long lines with a
    voice print, and of those only the core of the voice (a line unlike the speaker's other lines may be someone
    else's). None when the speaker sounds like more than one voice. Shared by the recorder and fromfile.py edit."""
    good = [m for m in members if m.get("emb") is not None and float(m.get("dur") or 0) >= new_min_s]
    good = good or [m for m in members if m.get("emb") is not None]
    if len(good) >= 2:
        E = np.array([unit(m["emb"]) for m in good])
        sim = (E @ E.T - np.eye(len(good))).sum(axis=1) / (len(good) - 1)
        core = [m for m, x in zip(good, sim) if float(x) >= learn]
        if len(core) < max(1, len(good) // 2):
            return None
        good = core
    return good


class VoiceLibrary:
    """<tool root>/voices/voices.json: {"people": {"Name": {"embeddings": [[...]], "updated": iso,
    "calls": n, "scope": "team" | "project:<slug>"}}}. Local only. Used for suggestions; a name is
    assigned automatically only for a name used on the same meeting series (Rosters, speaker_auto).

    Scopes (owner decision D3, 2026-10-22): the team is global (suggested on every call), a client is
    remembered for its project only (suggested on that project's calls), and on a public call
    (voices_remember = false: a webinar, a conference) new voices are not saved at all. A name from
    the project's team roster (people_team) is saved as team, any other name as the project's.
    Entries without a scope (older libraries) stay visible everywhere."""

    MAX = 20

    def __init__(self, path: Path, project: str = "", team_names=(), remember: bool = True, workspace: str = ""):
        self.path = path
        self.people: dict[str, dict] = {}
        self.cents: dict[str, np.ndarray] = {}
        self.broken = False
        self.project = _s(project)
        self.workspace = _s(workspace).strip().casefold()     # 2026-10-26: "workspace:<name>" scope
        self.team = {short_name(n).lower() for n in (team_names or []) if _s(n).strip()}
        self.remember = remember
        # 0.8.5 (owner, rules/voices.yaml): other spellings of one person ("Maria H.", "m.holosovska") -> the name kept
        self.aliases: dict[str, str] = {}
        self.load()

    # 2026-10-27 (owner): two separate things per person. "side": team (ours) or client (the other side);
    # "where": the calls the voice is suggested on, "all" or any number of "project:<slug>" and
    # "workspace:<name>". Older entries keep working: their "scope" is read as side + where.
    @staticmethod
    def side_of(p: dict) -> str:
        if p.get("side") in ("team", "client"):
            return p["side"]
        sc = p.get("scope") or ""
        return "team" if sc == "team" else ("client" if sc else "")

    @staticmethod
    def where_of(p: dict) -> list:
        w = p.get("where")
        if isinstance(w, list) and w:
            return [str(x) for x in w]
        sc = p.get("scope") or ""
        return ["all"] if (not sc or sc == "team") else [sc]

    @staticmethod
    def legacy_scope(side: str, where: list) -> str:
        if "all" in where:
            return "team" if side == "team" else ""
        return where[0] if where else ""

    def visible(self, name: str) -> bool:
        w = [x.casefold() for x in self.where_of(self.people.get(name) or {})]
        return ("all" in w or (bool(self.project) and ("project:" + self.project).casefold() in w)
                or (bool(self.workspace) and ("workspace:" + self.workspace) in w))

    def side(self, name: str) -> str:
        return self.side_of(self.people.get(name) or {})

    def scope_for(self, name: str) -> str:
        if name.strip().lower() in self.team or not self.project:
            return "team"
        return "project:" + self.project

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as e:  # noqa: BLE001
            self.broken = True
            log(f"voices: cannot read {self.path} ({e!r}); a fresh library is started, the old file is kept")
            return
        people = data.get("people") if isinstance(data, dict) else None
        al = data.get("aliases") if isinstance(data, dict) else None
        self.aliases = {str(k).casefold(): str(v) for k, v in (al or {}).items() if _s(k).strip() and _s(v).strip()}
        for name, p in (people or {}).items():
            if not isinstance(p, dict):
                continue
            embs = [e for e in (p.get("embeddings") or []) if isinstance(e, list) and len(e) > 8]
            try:
                calls = int(p.get("calls") or 0)
            except (TypeError, ValueError):
                calls = 0
            if embs:
                self.people[str(name)] = {"embeddings": embs, "updated": p.get("updated"), "calls": calls}
                if p.get("scope"):
                    self.people[str(name)]["scope"] = str(p["scope"])
                if p.get("side") in ("team", "client"):
                    self.people[str(name)]["side"] = p["side"]
                if isinstance(p.get("where"), list) and p["where"]:
                    self.people[str(name)]["where"] = [str(x) for x in p["where"]]
        self._merge_short()
        for a in list(self.aliases):              # a person still kept under an alias joins the name kept
            src = next((n for n in self.people if n.casefold() == a), None)
            if src and self.canonical(src) != src:
                self.merge(src, self.canonical(src))
        self._cents()

    def canonical(self, name: str) -> str:
        """The name a person is kept under: aliases are followed (a chain at most 5 long)."""
        n = _s(name).strip()
        for _ in range(5):
            nxt = self.aliases.get(n.casefold())
            if not nxt or nxt.casefold() == n.casefold():
                break
            n = nxt
        return n

    def merge(self, src: str, dst: str) -> bool:
        """0.8.5: two library entries are one person: src's voice prints join dst, src becomes an alias of dst."""
        src, dst = _s(src).strip(), _s(dst).strip()
        if not src or not dst or src.casefold() == dst.casefold():
            return False
        a = self.people.pop(src, None)
        self.aliases[src.casefold()] = dst
        for k, v in list(self.aliases.items()):        # aliases of src now point at dst
            if v.casefold() == src.casefold():
                self.aliases[k] = dst
        if a is None:
            return True
        b = self.people.get(dst)
        if b is None:
            self.people[dst] = a
        else:
            b["embeddings"] = prune_embeddings(b["embeddings"] + a["embeddings"], self.MAX)
            b["calls"] = int(b.get("calls") or 0) + int(a.get("calls") or 0)
            wh = self.where_of(b) + [x for x in self.where_of(a) if x not in self.where_of(b)]
            b["where"] = ["all"] if "all" in wh else wh
            if not self.side_of(b) and self.side_of(a):
                b["side"] = self.side_of(a)
            b["updated"] = max(filter(None, [b.get("updated"), a.get("updated")]), default=None)
        self._cents()
        return True

    def best(self, vec, names=None) -> tuple[str | None, float]:
        """The library person closest to a voice print (among `names` when given), visible on this call."""
        if vec is None:
            return None, -2.0
        v, out, sc = unit(vec), None, -2.0
        allow = {n.casefold() for n in names} if names else None
        for name, c in self.cents.items():
            if len(c) != len(v) or not self.visible(name) or (allow is not None and name.casefold() not in allow):
                continue
            x = float(np.dot(v, c))
            if x > sc:
                out, sc = name, x
        return out, sc

    def score(self, vec, name: str) -> float | None:
        c = self.cents.get(name)
        if vec is None or c is None or len(c) != len(vec):
            return None
        return float(np.dot(unit(vec), c))

    def _merge_short(self) -> None:
        """2026-10-26: older full names join their short form ("Ed Stone" -> "Ed S."), but only when exactly
        one full name leads to that short form; two different people stay apart (QA). Scope: an explicit
        "team" wins, otherwise the first explicit project or workspace scope (never "no scope")."""
        groups: dict[str, list[str]] = {}
        for name in list(self.people):
            groups.setdefault(short_name(name).casefold(), []).append(name)
        for sk, names in groups.items():
            fulls = {n.casefold() for n in names if short_name(n).casefold() != n.casefold()}
            if len(names) < 2 and not fulls or len(fulls) > 1:
                continue
            key = short_name(names[0])
            embs, calls, scopes, upd = [], 0, [], None
            sides, wheres = [], []
            for n in names:
                p = self.people.pop(n)
                if self.side_of(p):
                    sides.append(self.side_of(p))
                wheres += [x for x in self.where_of(p) if x not in wheres]
                embs += p["embeddings"]
                calls = max(calls, int(p.get("calls") or 0))
                if p.get("scope"):
                    scopes.append(p["scope"])
                upd = max(filter(None, [upd, p.get("updated")]), default=None)
            self.people[key] = {"embeddings": prune_embeddings(embs, self.MAX), "updated": upd, "calls": calls}
            if scopes:
                self.people[key]["scope"] = "team" if "team" in scopes else scopes[0]
            if sides:
                self.people[key]["side"] = "team" if "team" in sides else sides[0]
            if wheres:
                self.people[key]["where"] = ["all"] if "all" in wheres else wheres

    def _cents(self) -> None:
        self.cents = {}
        for name, p in self.people.items():
            try:
                self.cents[name] = unit(np.mean([unit(e) for e in p["embeddings"]], axis=0))
            except Exception:  # noqa: BLE001  (mixed dimensions: skip that person)
                pass

    def suggest(self, vec, min_score: float, limit: int = 3) -> list[dict]:
        if vec is None:
            return []
        v = unit(vec)
        out = []
        for name, c in self.cents.items():
            if len(c) != len(v) or not self.visible(name):
                continue
            sc = float(np.dot(v, c))
            if sc >= min_score:
                out.append({"name": name, "score": round(sc, 2)})
        out.sort(key=lambda x: -x["score"])
        return out[:limit]

    def frequent(self, n: int = 6) -> list[str]:
        return [k for k, _ in sorted(self.people.items(), key=lambda kv: (-int(kv[1].get("calls") or 0), kv[0]))
                if self.visible(k)][:n]

    def apply_call(self, prev: dict, desired: dict, sides: dict | None = None) -> None:
        """Replace this call's earlier contribution (prev: name -> embeddings) with `desired`.
        A rename moves the call's embeddings from the old name to the new one."""
        stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        for name in set(prev) | set(desired):
            p = self.people.get(name) or {"embeddings": [], "calls": 0, "updated": stamp}
            before = prev.get(name) or []
            kept = [e for e in p["embeddings"] if e not in before]
            new = kept + [[float(x) for x in e] for e in (desired.get(name) or [])]
            calls = int(p.get("calls") or 0)
            if name in desired and name not in prev:
                calls += 1
            elif name in prev and name not in desired:
                calls = max(0, calls - 1)
            if not new:
                self.people.pop(name, None)
                continue
            known = name in self.people
            side = (sides or {}).get(name) or self.side_of(p) or ("team" if self.scope_for(name) == "team" else "client")
            where = self.where_of(p) if known else (["all"] if (side == "team" or not self.project) else ["project:" + self.project])
            if name in desired and known and self.project and not self.visible(name):
                # 2026-10-27 (owner): the same person on another project's call: that project is added,
                # nobody is promoted to "all projects" by themselves any more.
                where = where + ["project:" + self.project]
            self.people[name] = {"embeddings": prune_embeddings(new, self.MAX), "updated": stamp, "calls": calls,
                                 "side": side, "where": where, "scope": self.legacy_scope(side, where)}
        self._cents()

    def save(self) -> None:
        if self.broken and self.path.exists():
            try:   # never overwrite a library we could not read
                os.replace(self.path, self.path.with_name(self.path.name + f".broken-{int(time.time())}"))
            except OSError:
                pass
            self.broken = False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        data = {"people": self.people}
        if self.aliases:
            data["aliases"] = self.aliases
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


class Rosters:
    """2026-10-26 (owner): who was named on the previous calls of the same meeting series, so the PM does
    not name the same people every time. <tool root>/voices/rosters.json: {"<project>|<title slug>":
    {"names": [...], "updated": iso}}. A voice matching one of these names (speaker_auto) is named by
    itself; any other voice is still asked. "Clear speakers" in the window forgets the series."""

    MAX = 15

    def __init__(self, path: Path, key: str):
        self.path, self.key = path, key
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            self.data = d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            self.data = {}

    def names(self) -> list[str]:
        e = self.data.get(self.key) if self.key else None
        return [short_name(n) for n in (e or {}).get("names") or [] if _s(n).strip()]

    def remember(self, names: list[str]) -> None:
        if not self.key:
            return
        out = []
        for n in list(names) + self.names():
            if n and n.casefold() not in {x.casefold() for x in out}:
                out.append(n)
        self.data[self.key] = {"names": out[: self.MAX], "updated": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
        self._write()

    def forget(self) -> None:
        if self.key and self.data.pop(self.key, None) is not None:
            self._write()

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            log(f"speakers: cannot write {self.path.name} ({e!r})")


NAME_MAX = 80


def short_name(name: str) -> str:
    """2026-10-26 (owner): speakers are shown as first name + initial: "Mike Johnson" -> "Mike J.".
    One word, or a name that already ends with an initial ("Mike J."), stays as it is."""
    n = re.sub(r"\s+", " ", _s(name)).strip()
    # QA 26.10: "Ed Stone (PO)" -> "Ed S.", "Dr. Ed Stone" -> "Ed S."
    n = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", n).strip()
    n = re.sub(r"^(dr|mr|mrs|ms|prof|пан|пані)\.?\s+", "", n, flags=re.I).strip()
    parts = n.split(" ")
    if len(parts) < 2 or re.fullmatch(r"\w\.?", parts[-1]):
        return n
    last = parts[-1].strip("()\"'")
    return f"{parts[0]} {last[:1].upper()}." if last else parts[0]


def clean_name(name, what: str = "name") -> str | None:
    """A person's display name: whitespace trimmed and collapsed, any script, spaces, apostrophes
    and quotes kept. Empty or longer than NAME_MAX -> None (logged)."""
    n = re.sub(r"\s+", " ", _s(name)).strip()
    if not n:
        log(f"speakers: empty {what} ignored")
        return None
    if len(n) > NAME_MAX:
        log(f"speakers: {what} longer than {NAME_MAX} chars ignored ({n[:40]}...)")
        return None
    return n


def clean_people(people) -> list[str]:
    """start.json `people`: full names of the team and the client roster (list, or a string
    separated by commas / new lines). Cleaned, deduplicated case-insensitively, order kept."""
    if isinstance(people, str):
        people = re.split(r"[,\n;]", people)
    full = []
    for p in people if isinstance(people, (list, tuple)) else []:
        n = clean_name(p, "people entry") if _s(p) else None
        if n and n.casefold() not in {x.casefold() for x in full}:
            full.append(n)
    # Short form "First L.", unless two different people share it (QA 26.10: Anna Kovalenko / Anna Kravets).
    by_short: dict[str, set] = {}
    for n in full:
        if " " in n and not re.fullmatch(r".*\s\w\.?", n):
            by_short.setdefault(short_name(n).casefold(), set()).add(n.casefold())
    out, seen = [], set()
    for n in full:
        sn = short_name(n)
        name = n if len(by_short.get(sn.casefold(), ())) > 1 else sn
        if name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out


def normalize_person(name: str, people: list[str]) -> str:
    """A typed name matching a `people` entry case-insensitively, or by a first name that only
    one entry has, becomes that entry. Anything else is kept as typed. Always "First L." (short_name)."""
    for p in people:                      # a full name kept full because two people share its short form
        if p.casefold() == name.casefold():
            return p
    name = short_name(name)
    low = name.casefold()
    for p in people:
        if p.casefold() == low:
            return p
    if " " not in name:
        hits = [p for p in people if p.split(" ", 1)[0].casefold() == low]
        if len(hits) == 1:
            return hits[0]
    return name


def speaker_display(sid: str | None, name: str | None) -> str | None:
    if name:
        return name
    m = SID_RX.match(sid or "")
    return f"Speaker {m.group(1)}" if m else None


LINE_EDITS: dict = {"del": set(), "who": {}}


def apply_line_edits(path: Path, dropped: list | None = None) -> int:
    """After the stop: drop the lines deleted in the window and rename the speaker of reassigned lines.
    A line is matched by its time and the first words of its text. `dropped` (PB-72) gets (time, text) of each
    deleted row."""
    if not LINE_EDITS["del"] and not LINE_EDITS["who"]:
        return 0
    text = path.read_text(encoding="utf-8")
    out, n = [], 0
    for ln in text.splitlines(keepends=True):
        m = TAGGED_LINE.match(ln) or PLAIN_LINE.match(ln)
        if m:
            body = ln[m.end():].strip()
            key = None
            for k in list(LINE_EDITS["del"]) + list(LINE_EDITS["who"].keys()):
                if k[0] == m.group(1) and body.startswith(k[1].strip()[:30]):
                    key = k
                    break
            if key in LINE_EDITS["del"]:
                n += 1
                if dropped is not None:
                    dropped.append((m.group(1), body))
                continue
            if key in LINE_EDITS["who"]:
                lang = m.group(4) if m.re is TAGGED_LINE else m.group(3)
                ln = f"[{m.group(1)}] {LINE_EDITS['who'][key]} ({lang}): " + ln[m.end():]
                n += 1
        out.append(ln)
    if n:
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text("".join(out), encoding="utf-8")
        os.replace(tmp, path)
    return n


def count_written(share: LangShare, credits: list):
    """PB-72: the Writer hook that counts a written line in the call's language totals and keeps (time, text, language,
    seconds) for uncount_dropped(). Only written rows count: a mic echo the Writer drops is never counted."""
    def on_written(line: "Line") -> None:
        lang, secs = line.credit
        credits.append((hhmmss(line.t), line.text, lang, secs))
        share.count(lang, secs)
    return on_written


def uncount_dropped(share: LangShare, credits: list, dropped: list) -> int:
    """PB-72: take the seconds of the deleted rows out of the call's language totals. `credits` holds
    (time, text, language, seconds) per written line; a deleted row (time, text) matches a line of the same second,
    by its first words when several share it. A translated row has other words: it matches only when it is the one line
    of that second; with several and no word match nothing is taken out (a stale count beats a wrong language)."""
    n = 0
    for hms, body in dropped:
        same = [c for c in credits if c[0] == hms]
        if not same:
            continue
        c = next((c for c in same if body.startswith(c[1].strip()[:30]) or c[1].startswith(body.strip()[:30])),
                 same[0] if len(same) == 1 else None)
        if c is None:
            continue
        credits.remove(c)
        share.uncount(c[2], c[3])
        n += 1
    return n


def save_call_languages(transcript: Path, share: LangShare, t: float, prior: dict | None = None) -> bool:
    """PB-72: the call's measured languages into its recording metadata (call_layout.save_spoken): seconds of speech
    per language for the whole call and the dominant one (None in the first minute or with no speech). Called when the
    recording ends and again after the end-of-call edits; a failed write is logged and never stops the shutdown.
    PB-130: `prior` = the earlier parts' seconds of a continued call, added so the whole call counts."""
    try:
        secs, dominant = share.spoken(t)
        if prior:
            secs = {k: secs.get(k, 0.0) + prior.get(k, 0.0) for k in set(secs) | set(prior)}
            secs = {k: v for k, v in secs.items() if v > 0}
            dominant = max(secs, key=lambda l: (secs[l], l)) if secs else None
        if not secs and not call_layout.recording_meta(transcript).exists():
            return False                            # no speech and no recording: no file just for empty counts
        call_layout.save_spoken(transcript, secs, dominant)
    except Exception as e:  # noqa: BLE001
        log(f"call languages: save failed ({e!r})")
        return False
    log(f"call languages: {secs} dominant={dominant}")
    return True


def hand_names() -> dict:
    """PB-378: {line time: name} of the lines given to a person by hand in the window (line_who)."""
    return {k[0]: v for k, v in LINE_EDITS["who"].items()}


def apply_speaker_names(text: str, them_label: str, label_for, keep: dict | None = None) -> str:
    """Replace `{them_label} [S2]` (and untagged system lines with an override) by the display
    name from label_for(line_time, sid) -> str | None. Other lines stay as they are. keep (PB-378): a row whose
    name was given by hand ({time: name}, already in the md by apply_line_edits) keeps it."""
    out = []
    for ln in text.splitlines(keepends=True):
        m = TAGGED_LINE.match(ln)
        if m:
            lab = label_for(m.group(1), m.group(3))
            if lab:
                ln = f"[{m.group(1)}] {lab} ({m.group(4)}): " + ln[m.end():]
        else:
            m = PLAIN_LINE.match(ln)
            if m and keep and keep.get(m.group(1)) == m.group(2):
                pass       # PB-378: the PM's own name for this line wins over a voice tagged after it
            elif m:    # 2026-10-27: an override also renames an untagged line of either channel
                lab = label_for(m.group(1), None)
                if lab:
                    ln = f"[{m.group(1)}] {lab} ({m.group(3)}): " + ln[m.end():]
        out.append(ln)
    return "".join(out)


class SpeakerTracker:
    """Online speaker clustering for one call plus naming, merges, fixes, the "Who is speaking?"
    asks and the voice library. Thread-safe (ASR thread observes, main thread applies settings).
    Writes <stem>.speakers.json on every change."""

    def __init__(self, cfg: dict, path: Path, library: VoiceLibrary | None = None, emit=None):
        self.cfg = cfg
        self.path = path
        self.lib = library
        self.emit = emit or (lambda item: None)
        self.lock = threading.RLock()
        self.clusters: dict[str, dict] = {}
        self.merged: dict[str, str] = {}
        self.overrides: dict[str, str] = {}
        self.skipped: set[str] = set()
        self.asked: set[str] = set()
        self.segs: dict[str, dict] = {}       # line time -> {"sid", "emb", "dur"}
        self.next_n = 1
        self.rev = 0
        self.ask_open: str | None = None
        self.ask_queue: list[str] = []
        self.paused = False
        self.now_info: dict | None = None
        self.last_sid: str | None = None
        self.last_end = 0.0
        self.lib_added: dict[str, list] = {}
        self.people: list[str] = clean_people(cfg.get("people") or [])
        # 2026-10-26 (owner): participants typed in Start call ("Учасники: ..."): the only names offered.
        self.participants: list[str] = clean_people(cfg.get("participants") or [])
        if library is not None:    # 0.8.5: a calendar's "m.holosovska" is the library's "Mariia H."
            self.participants = clean_people([library.canonical(p) for p in self.participants])
        self.people = clean_people(self.participants + self.people)
        self.rosters: Rosters | None = None
        self.auto: set[str] = set()           # sids named by the series roster (not by the PM)
        self.hinted: set[str] = set()         # PB-254: sids named by the invite hint (also in auto)
        self.hint_off = False                 # PB-254: a second unknown voice spoke, the hint is not used again
        self.prior_voices: dict = {}          # PB-130: the voice prints of the earlier parts of a continued call

    def preload(self, transcript: Path) -> None:
        """PB-130 (Continue call): the earlier parts' speakers (names, sides, overrides, merges) come back as known
        speakers without voice prints, and new speakers are numbered after them, so the names of part 1 stay on its rows
        and part 2's S1 is never another person. The voice library still names a known voice."""
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        with self.lock:
            for sid, c in ((d.get("clusters") or {}) if isinstance(d, dict) else {}).items():
                if not re.fullmatch(r"S\d+", str(sid)) or not isinstance(c, dict):
                    continue
                self.clusters[sid] = {"name": c.get("name"), "members": [], "centroid": None,
                                      "seconds": float(c.get("seconds") or 0), "first": c.get("first"), "quotes": [],
                                      "suggestions": [], "side": c.get("side")}
                self.next_n = max(self.next_n, int(sid[1:]) + 1)
            if isinstance(d, dict):
                self.overrides.update({str(k): str(v) for k, v in (d.get("overrides") or {}).items()})
                self.merged.update({str(k): str(v) for k, v in (d.get("merged") or {}).items()})
                self.skipped.update(str(s) for s in d.get("skipped") or [])
            try:
                v = json.loads(call_layout.sidecar_of(transcript, ".voices.json").read_text(encoding="utf-8"))
                self.prior_voices = dict(v.get("lines") or {}) if isinstance(v, dict) else {}
            except (OSError, ValueError, AttributeError):
                self.prior_voices = {}

    def _f(self, key: str) -> float:
        try:
            return float(self.cfg.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            return float(DEFAULTS[key])

    # ---- basics
    def resolve(self, sid: str | None) -> str | None:
        seen = set()
        while sid in self.merged and sid not in seen:
            seen.add(sid)
            sid = self.merged[sid]
        return sid

    def _new_cluster(self, name: str | None = None) -> str:
        sid = f"S{self.next_n}"
        self.next_n += 1
        self.clusters[sid] = {"name": name, "members": [], "centroid": None, "seconds": 0.0,
                              "first": None, "quotes": [], "suggestions": [], "side": None}
        self.rev += 1
        return sid

    def _recompute(self, sid: str) -> None:
        c = self.clusters[sid]
        embs = [m["emb"] for m in c["members"] if m["emb"] is not None]
        c["centroid"] = unit(np.mean(embs, axis=0)) if embs else None
        if self.lib is not None and not c["name"]:
            c["suggestions"] = self.lib.suggest(c["centroid"], self._f("speaker_suggest"), limit=12)
            if self.participants:
                # 2026-10-28 (owner): a library name matches a participant also loosely ("Olena S." for
                # "O. Starodubtseva" from a calendar): the same first letter and the same surname initial.
                allowed = {p.casefold() for p in self.participants}
                def _sig(n: str) -> tuple[str, str] | None:
                    t = [w for w in re.split(r"[\s.]+", n.strip()) if w]
                    return (t[0][0].casefold(), t[-1][0].casefold()) if len(t) >= 2 else None
                sigs = {_sig(p) for p in self.participants} - {None}
                c["suggestions"] = [x for x in c["suggestions"] if x["name"].casefold() in allowed or _sig(x["name"]) in sigs]
            c["suggestions"] = c["suggestions"][:3]
            if not c["suggestions"]:
                # 0.8.5 (owner: "again no speaker suggestions"): no voice match is close enough, so the people of this
                # meeting series and of the calendar event who have no speaker yet are offered (no score: not by voice).
                used = {(x["name"] or "").casefold() for x in self.clusters.values()}
                pool = (self.rosters.names() if self.rosters is not None else []) + [short_name(p) for p in (self.participants or [])]
                seen, out = set(), []
                for n in pool:
                    n = _s(n).strip()
                    if n and n.casefold() not in used and n.casefold() not in seen and not self._is_pm(n):
                        seen.add(n.casefold()); out.append({"name": n, "score": None})
                c["suggestions"] = out[:4]
        elif c["name"]:
            c["suggestions"] = []

    # 0.8.5 (rules/voices.yaml > thresholds): one line's voice print is noisy (two lines of one person agree at
    # about speaker_same_rho), so how close a voice must be grows with how many lines stand behind each side.
    # A fixed 0.45 / 0.6 let a similar second voice join the first speaker before it could form its own.
    def _same_exp(self, n: int, m: int) -> float:
        r = self._f("speaker_same_rho")
        return r / float(np.sqrt((r + (1 - r) / max(1, n)) * (r + (1 - r) / max(1, m))))

    def _n(self, sid: str) -> int:
        return sum(1 for m in (self.clusters.get(sid) or {}).get("members", []) if m["emb"] is not None)

    def _join_thr(self, sid: str) -> float:
        return max(self._f("speaker_join"), self._f("speaker_join_k") * self._same_exp(1, self._n(sid)))

    def _merge_thr(self, a: str, b: str) -> float:
        return max(self._f("speaker_automerge"), self._f("speaker_merge_k") * self._same_exp(self._n(a), self._n(b)))

    def _is_pm(self, name: str) -> bool:
        al = {_s(x).strip().casefold() for x in (self.cfg.get("name_aliases") or []) if _s(x).strip()}
        n = name.casefold()
        return n in al or (n.split(" ")[0] in al if " " in n else False)

    def _best(self, emb) -> tuple[str | None, float]:
        best, score = None, -2.0
        for sid, c in self.clusters.items():
            if c["centroid"] is None or len(c["centroid"]) != len(emb):
                continue
            s = float(np.dot(c["centroid"], emb))
            if s > score:
                best, score = sid, s
        return best, score

    def _lib_other(self, sid: str, emb) -> str | None:
        """A named cluster takes only its own person's voice: when the library knows that name and the voice is
        clearly closer to another visible person (by speaker_lib_margin, at least speaker_lib_min), returns that name."""
        c = self.clusters.get(sid) or {}
        if self.lib is None or not c.get("name"):
            return None
        own = self.lib.score(emb, self.lib.canonical(c["name"]))
        if own is None:
            return None
        names = self.participants or None
        name, sc = self.lib.best(emb, names)
        if not name or name.casefold() == self.lib.canonical(c["name"]).casefold():
            return None
        if sc >= self._f("speaker_lib_min") and sc - own >= self._f("speaker_lib_margin"):
            return name
        return None

    def _split_on_rename(self, sid: str, old: str, new: str) -> None:
        """The PM renamed a named cluster to another known person: the members whose voice is clearly the old
        person's leave for a cluster with the old name (the cluster had taken two voices)."""
        if self.lib is None or not old or not new or old.casefold() == new.casefold():
            return
        a, b = self.lib.canonical(old), self.lib.canonical(new)
        c = self.clusters.get(sid)
        if not c or a not in self.lib.cents or b not in self.lib.cents:
            return
        margin = self._f("speaker_lib_margin")
        move = [m for m in c["members"] if m["emb"] is not None
                and (self.lib.score(m["emb"], a) or -2) - (self.lib.score(m["emb"], b) or -2) >= margin]
        if not move or len(move) == len(c["members"]):
            return
        dst = self.by_name(a, exclude=sid) or self._new_cluster(a)
        d = self.clusters[dst]
        moved = {m["t"] for m in move}
        c["members"] = [m for m in c["members"] if m["t"] not in moved]
        d["members"] = sorted(d["members"] + move, key=lambda m: m["t"])
        secs = sum(m["dur"] for m in move)
        c["seconds"] = max(0.0, c["seconds"] - secs)
        d["seconds"] += secs
        for t in moved:
            self.overrides[t] = dst
        self._recompute(sid)
        self._recompute(dst)
        log(f"speakers: {len(move)} line(s) of {sid} moved to {dst} ({a}) after the rename to {b}")

    def by_name(self, name: str, exclude: str | None = None) -> str | None:
        for sid, c in self.clusters.items():
            if sid != exclude and c["name"] and c["name"].casefold() == name.casefold():
                return sid
        return None

    def label(self, t: str, sid: str | None) -> str | None:
        """Display name for a line written at t with tag sid (overrides and merges applied)."""
        with self.lock:
            s = self.resolve(self.overrides.get(t) or sid)
            if not s:
                return None
            c = self.clusters.get(s)
            return speaker_display(s, c["name"] if c else None)

    # ---- the ASR thread
    def observe(self, t_hms: str, t_start: float, t_end: float, emb, dur: float, text: str) -> str | None:
        """Assign a written `them` line to a speaker. Returns the tag to write, or None."""
        with self.lock:
            sid, member = None, False
            if emb is not None:
                emb = unit(emb)
                best, score = self._best(emb)
                joins = best is not None and score >= self._join_thr(best)
                other = self._lib_other(best, emb) if joins else None
                if other is not None:
                    # 0.8.5 (rules/voices.yaml): the voice is clearly another known person, not the cluster's name
                    tgt = self.by_name(other)
                    if tgt:
                        sid, member = tgt, True
                    elif dur >= self._f("speaker_new_min_s"):
                        sid, member = self._new_cluster(), True
                    log(f"speakers: a line of {best} goes to {sid or 'nobody'} (the voice is {other}'s)")
                elif joins:
                    sid, member = best, True
                elif dur >= self._f("speaker_new_min_s"):
                    sid, member = self._new_cluster(), True
            if sid is None and self.last_sid and t_start - self.last_end <= self._f("speaker_inherit_s"):
                sid = self.resolve(self.last_sid)      # tag only: an unsure embedding never moves a centroid
                if sid not in self.clusters:
                    sid = None
            self.segs[t_hms] = {"sid": sid, "emb": emb, "dur": float(dur)}
            if sid is None:
                self.now_info, self.last_sid, self.last_end = None, None, t_end
                return None
            c = self.clusters[sid]
            if member:
                c["members"].append({"t": t_hms, "emb": emb, "dur": float(dur)})
            c["seconds"] += float(dur)
            c["first"] = c["first"] or t_hms
            c["quotes"] = (c["quotes"] + [(t_hms, text)])[-6:]
            self._recompute(sid)
            self.last_sid, self.last_end = sid, t_end
            self.now_info = {"sid": sid, "t": t_hms}
            if member:
                self._hint_recheck()                   # PB-254 r4: a hint name holds only while the voice is no saved one
                self._automerge(sid)
                s = self.resolve(sid)
                if s in self.clusters:
                    self._same_person(s)
                self._hint_recheck()                   # merges move centroids
                s = self.resolve(sid)
                if s in self.clusters:
                    self._hint_doubt(s)
            self._save()
            return sid

    def observe_late(self, t_hms: str, t_start: float, t_end: float, emb, dur: float, text: str) -> str | None:
        """v37.1: the line was already written untagged (tips never wait for speakers). When the
        embedding arrives, assign it and record the tag as a line override, so read_delta, lt and
        named.md show the name for that line."""
        sid = self.observe(t_hms, t_start, t_end, emb, dur, text)
        if sid:
            with self.lock:
                self.overrides.setdefault(t_hms, sid)
                self.rev += 1
                self._save()
        return sid

    def after_line(self, sid: str | None) -> None:
        """Called after the line is in the transcript: may open a "Who is speaking?" ask."""
        if not sid:
            return
        with self.lock:
            self._maybe_ask(self.resolve(sid))

    def name_known(self, sid: str | None) -> None:
        """PB-355: after the call nobody answers a card, so no ask opens; a known voice is still named by itself (the
        voice library with the participants or the series roster, or the invite hint), as during the call."""
        if not sid:
            return
        with self.lock:
            s = self.resolve(sid)
            c = self.clusters.get(s or "")
            if c and not c["name"] and s not in self.skipped and c["seconds"] >= self._f("speaker_auto_s"):
                self._auto_name(s) or self._invite_hint(s)

    # ---- merges
    def _merge(self, src: str | None, dst: str | None) -> bool:
        src, dst = self.resolve(src), self.resolve(dst)
        if not src or not dst or src == dst or src not in self.clusters or dst not in self.clusters:
            return False
        a, b = self.clusters[src], self.clusters[dst]
        b["members"] = sorted(b["members"] + a["members"], key=lambda m: m["t"])
        b["seconds"] += a["seconds"]
        b["first"] = min(x for x in (a["first"], b["first"]) if x) if (a["first"] or b["first"]) else None
        b["quotes"] = sorted(b["quotes"] + a["quotes"])[-6:]
        if not b["name"] and a["name"]:
            b["name"] = a["name"]
            if src in self.auto:                   # PB-254: a roster or hint name stays unlearned after a merge
                self.auto.add(dst)
                if src in self.hinted:
                    self.hinted.add(dst)
        self.auto.discard(src)
        self.hinted.discard(src)
        self.merged[src] = dst
        for k, v in list(self.merged.items()):
            if v == src:
                self.merged[k] = dst
        for k, v in list(self.overrides.items()):
            if v == src:
                self.overrides[k] = dst
        if self.last_sid == src:
            self.last_sid = dst
        del self.clusters[src]
        self._recompute(dst)
        self.rev += 1
        if self.ask_open == src or (self.ask_open == dst and b["name"]):
            self.ask_open = None
            self._next_ask()
        return True

    def _automerge(self, sid: str) -> None:
        c = self.clusters.get(sid)
        if not c or c["centroid"] is None or len(c["members"]) < 2:
            return
        for other, o in list(self.clusters.items()):
            if other == sid or o["centroid"] is None or len(o["members"]) < 2:
                continue
            if c["name"] and o["name"] and c["name"] != o["name"]:
                continue
            if bool(c["name"]) != bool(o["name"]):     # 0.8.5: not into a named voice the library says is someone else
                named, plain = (sid, o) if c["name"] else (other, c)
                if self._lib_other(named, plain["centroid"]):
                    continue
            if float(np.dot(c["centroid"], o["centroid"])) >= self._merge_thr(sid, other):
                keep, drop = sorted((sid, other), key=lambda s: int(s[1:]))   # the older label stays
                log(f"speakers: {drop} merged into {keep} (same voice)")
                self._merge(drop, keep)
                return

    # ---- PB-254: one person is one speaker; the invite hint
    def _top(self, sid: str) -> str | None:
        """The saved person this speaker clearly sounds like: the best of ALL saved voices (any project) from
        speaker_same_top, at least 0.05 ahead of the next one; None when unsure or there is not enough speech."""
        c = self.clusters.get(sid) or {}
        cent = c.get("centroid")
        if self.lib is None or cent is None or float(c.get("seconds") or 0) < self._f("speaker_auto_s"):
            return None
        ranked = sorted((float(np.dot(cent, v)), n) for n, v in self.lib.cents.items() if len(v) == len(cent))
        if not ranked:
            return None
        sc, name = ranked[-1]
        second = ranked[-2][0] if len(ranked) > 1 else 0.0
        return name if sc >= self._f("speaker_same_top") and sc - second >= 0.05 else None

    def _same_person(self, sid: str) -> bool:
        """Two speakers whose top saved voice is the same person with high confidence are one speaker (the older label
        stays). A speaker the PM named another name is never merged by the library; a roster or hint name the voice
        contradicts is dropped first (the library decides), so the merged speaker never carries it."""
        x = self._top(sid)
        if not x:
            return False
        k = x.casefold()
        for other in sorted(self.clusters, key=lambda s: int(s[1:])):
            if other == sid or self._top(other) != x:
                continue
            # the two voices must also be somewhat alike themselves: a saved print polluted by two people must not
            # turn two remote speakers into one
            if float(np.dot(self.clusters[sid]["centroid"], self.clusters[other]["centroid"])) < self._f("speaker_same_floor"):
                continue
            pair = (sid, other)
            wrong = [s for s in pair if self.clusters[s]["name"] and self.lib.canonical(self.clusters[s]["name"]).casefold() != k]
            if any(s not in self.auto for s in wrong):
                continue                           # only the PM's word keeps two speakers apart
            for s in wrong:
                self._drop_auto(s, f"both it and {[o for o in pair if o != s][0]} are clearly {x}'s voice",
                                "invite_doubt" if s in self.hinted else "voice_doubt")
            keep, drop = sorted((sid, other), key=lambda s: int(s[1:]))
            log(f"speakers: {drop} merged into {keep} (both clearly {x}'s voice)")
            return self._merge(drop, keep)
        return False

    def merge_same_people(self) -> int:
        """The last check at the end of the call (and in tools/replay_speakers.py) that one person is one speaker, so
        the notes never show a merged "Speaker N". Returns the number of merges."""
        n = 0
        with self.lock:
            self._hint_recheck()
            while any(self._same_person(s) for s in sorted(self.clusters, key=lambda s: int(s[1:]))):
                n += 1
                self._hint_recheck()
        return n

    def _like_saved(self, vec, exclude: str = "") -> bool:
        """The voice is similar (speaker_lib_min) to any saved voice, of any project, other than `exclude`'s."""
        if self.lib is None or vec is None:
            return False
        ex = self.lib.canonical(exclude).casefold() if exclude else ""
        return any(float(np.dot(vec, v)) >= self._f("speaker_lib_min") for n, v in self.lib.cents.items()
                   if len(v) == len(vec) and n.casefold() != ex)

    def _is_team(self, name: str) -> bool:
        n = self.lib.canonical(name) if self.lib is not None else name
        return (self.lib is not None and n in self.lib.people and self.lib.side(n) == "team") \
            or self._roster_side(name) == "team"

    def _unknown_rival(self, sid: str) -> bool:
        """Another unnamed speaker with enough speech whose voice is no saved person's: the invite hint cannot tell
        which of the two is the external participant."""
        for s, o in self.clusters.items():
            if s != sid and not o["name"] and o["centroid"] is not None \
                    and o["seconds"] >= self._f("speaker_auto_s") and not self._like_saved(o["centroid"]):
                return True
        return False

    def _invite_hint(self, sid: str) -> bool:
        """Owner 15.12: with exactly one external participant in the invite, an unknown voice is named after them
        without asking, only when it is not similar to any saved voice of another person. Also needed: that person has
        no saved voice (else the library decides), every other invitee but the PM has one (else the voice may be
        theirs), and no second unknown voice spoke. Otherwise nothing is named ("the client" in the text)."""
        if self.lib is None or self.hint_off or self._f("speaker_hint") < self._f("speaker_hint_min"):
            return False
        c = self.clusters[sid]
        if c["name"] or c["centroid"] is None:
            return False
        ext, seen = [], set()
        for p in self.participants:
            k = short_name(p).casefold()
            if not self._is_pm(p) and not self._is_team(p) and k not in seen:
                seen.add(k)
                ext.append(p)
        if len(ext) != 1:
            return False
        name = self.lib.canonical(ext[0])
        if name in self.lib.cents or self.by_name(name) or self.by_name(short_name(name)):
            return False
        for p in self.participants:
            if p is not ext[0] and not self._is_pm(p) and self.lib.canonical(p) not in self.lib.cents:
                return False
        if self._like_saved(c["centroid"], name) or self._unknown_rival(sid):
            return False
        c["name"] = name
        self.auto.add(sid)
        self.hinted.add(sid)
        self._recompute(sid)
        self.rev += 1
        self._lib_sync()
        self._save()
        score = round(self._f("speaker_hint"), 2)
        self.emit({"kind": "speaker_auto", "sid": sid, "name": name, "score": score, "how": "invite", "at": hhmmss(now())})
        log(f"speakers: {sid} named {name} by the invite (the one external participant, {score})")
        return True

    def _hint_doubt(self, sid: str) -> None:
        """A second unknown voice spoke while a hint name is not confirmed by the PM: which voice is the external
        participant is no longer known, so the hint name goes (back to "the client") and is not used again."""
        c = self.clusters.get(sid) or {}
        if not self.hinted or c.get("name") or c.get("centroid") is None or c["seconds"] < self._f("speaker_auto_s") \
                or self._like_saved(c["centroid"]):
            return
        for h in list(self.hinted):
            h2 = self.resolve(h)
            self.hinted.discard(h)
            if h2 != sid:
                self._drop_auto(h2, "a second unknown voice spoke")
        self.hint_off = True

    def _hint_recheck(self) -> None:
        """PB-254 r4: a hint name is checked again every time its speaker grows (the first line of a colleague is often
        under the bar): once the voice is similar to a saved voice of another person, the name goes, the hint is not
        used again on this call, and the library decides (the voice is named by itself or stays "the client")."""
        for h in list(self.hinted):
            h2 = self.resolve(h)
            c = self.clusters.get(h2 or "")
            if not c or h2 not in self.auto or not c["name"]:
                self.hinted.discard(h)
                continue
            if c["centroid"] is not None and self._like_saved(c["centroid"], c["name"]):
                self.hinted.discard(h)
                self._drop_auto(h2, "the voice is like a saved voice of another person")
                self.hint_off = True

    def _drop_auto(self, sid: str | None, why: str, how: str = "invite_doubt") -> None:
        """A name the PM did not give (series roster, invite hint) goes: the speaker is unnamed again and may be asked."""
        c = self.clusters.get(sid or "")
        if not c or sid not in self.auto or not c["name"]:
            return
        log(f"speakers: {sid} loses the name {c['name']}: {why}")
        c["name"] = None
        self.auto.discard(sid)
        self.hinted.discard(sid)
        self._recompute(sid)
        self.rev += 1
        # the window (feed.js) takes the empty name from the same event it took the auto name from
        self.emit({"kind": "speaker_auto", "sid": sid, "name": "", "score": None, "how": how, "at": hhmmss(now())})

    # ---- asks
    def _quote(self, c: dict) -> tuple[str | None, str]:
        parts, t = [], None
        for qt, qx in reversed(c["quotes"]):
            parts.insert(0, qx)
            t = qt
            if sum(len(p) + 1 for p in parts) >= 120:
                break
        text = " ".join(parts)
        if len(text) > 120:
            cut = text[-120:]
            text = "…" + (cut.split(" ", 1)[1] if " " in cut[:30] else cut)
        return t, text

    def _roster_side(self, name: str) -> str:
        team = {short_name(x).casefold() for x in (self.cfg.get("people_team") or []) if _s(x).strip()}
        return "team" if short_name(name).casefold() in team else ""

    def _roster(self) -> list[dict]:
        """2026-10-27 (owner): the people to pick from on this call, with their side: this call's participants
        and the project's people (start.json), then the voice library visible on this project; no duplicates."""
        out, seen = [], set()
        invited = {p.casefold() for p in (self.participants or [])}

        # 0.26.0 (owner 19.11): `src` says why a name is offered (call, invited, project, library), so the window can
        # offer the roster on "Who said this?" for a line even before any "Who is speaking?" ask came.
        def add(name, side, src):
            k = short_name(name).casefold() if name else ""
            if k and k not in seen:
                seen.add(k)
                out.append({"name": name, "side": side or None, "src": src})
        for c in self.clusters.values():
            if c["name"]:
                add(c["name"], c.get("side") or (self.lib.side(c["name"]) if self.lib is not None else "") or self._roster_side(c["name"]), "call")
        for x in list(self.participants or []) + list(self.people or []):
            add(x, (self.lib.side(x) if self.lib is not None and x in self.lib.people else "") or self._roster_side(x),
                "invited" if x.casefold() in invited else "project")
        if self.lib is not None:
            for name in self.lib.frequent(40):
                add(name, self.lib.side(name), "library")
        return out[:60]

    def known_names(self, n: int = 8) -> list[str]:
        """Names offered on a "Who is speaking?" card: `people` from start.json not yet named in
        this call, then names already used in this call (to merge), then frequent library names."""
        used = {c["name"].casefold() for c in self.clusters.values() if c["name"]}
        out, seen = [], set()
        if self.participants:
            # Only the participants of this call (and names already given in it); anyone else is typed.
            for p in self.participants:
                if p.casefold() not in used and p.casefold() not in seen:
                    seen.add(p.casefold())
                    out.append(p)
            for c in sorted(self.clusters.values(), key=lambda c: -c["seconds"]):
                if c["name"] and c["name"].casefold() not in seen:
                    seen.add(c["name"].casefold())
                    out.append(c["name"])
            return out[:max(n, len(self.participants))]

        def add(x):
            if x and x.casefold() not in seen:
                seen.add(x.casefold())
                out.append(x)
        for p in self.people:
            if p.casefold() not in used:
                add(p)
        for c in sorted(self.clusters.values(), key=lambda c: -c["seconds"]):
            add(c["name"])
        for name in (self.lib.frequent(20) if self.lib else []):
            add(name)
        return out[:n]

    def known_sources(self, names: list[str]) -> dict:
        """2026-11-05 (owner): why each offered name is there, for the window to say it: "invited" (this call's
        invitation), "call" (already named in this call), "project" (the project's people) or "library" (voices
        heard on earlier calls). Additive to "known"; older windows ignore it."""
        invited = {p.casefold() for p in (self.participants or [])}
        named = {c["name"].casefold() for c in self.clusters.values() if c["name"]}
        project = {p.casefold() for p in (self.people or [])}
        out = {}
        for x in names:
            k = x.casefold()
            out[x] = "invited" if k in invited else "call" if k in named else "project" if k in project else "library"
        return out

    def _name(self, raw) -> str | None:
        n = clean_name(raw)
        if n and self.lib is not None:
            n = self.lib.canonical(n)          # 0.8.5: "Maria H." / "m.holosovska" -> "Mariia H."
        return normalize_person(n, self.people) if n else None

    def _maybe_ask(self, sid: str | None) -> None:
        c = self.clusters.get(sid or "")
        if not c or c["name"] or sid in self.skipped or sid in self.asked:
            return
        # 0.24.1 (owner): a known voice of a participant is named as soon as there is enough speech to tell,
        # not after the ask delay; the check runs again as the speaker grows
        if c["seconds"] >= self._f("speaker_auto_s") and (self._auto_name(sid) or self._invite_hint(sid)):
            return
        if c["seconds"] < self._f("speaker_prompt_s"):
            return
        self.asked.add(sid)
        if self.ask_open or self.paused:
            if sid not in self.ask_queue:
                self.ask_queue.append(sid)
            return
        self._open_ask(sid)

    def _auto_name(self, sid: str) -> bool:
        """Name a voice by itself when its best library match is a participant of this call (Start call, the
        calendar event; 0.24.1, owner) or, without participants, a name used on this meeting series (Rosters),
        with cosine >= speaker_auto, clearly ahead of the next match, and not used yet in this call."""
        sug = self.clusters[sid].get("suggestions") or []
        if not sug:
            return False
        top = sug[0]
        if top.get("score") is None:              # people offered without a voice match: never named by themselves
            return False
        name = _s(top.get("name"))
        second = float(sug[1].get("score") or 0) if len(sug) > 1 else 0.0
        if self.participants:
            if not self._is_participant(name):
                return False
            why = "a participant of this call"
        else:
            roster = {n.casefold() for n in self.rosters.names()} if self.rosters is not None else set()
            if name.casefold() not in roster:
                return False
            why = "the meeting series roster"
        if (float(top.get("score") or 0) < self._f("speaker_auto") or float(top["score"]) - second < 0.05
                or self._is_pm(name) or self.by_name(name, exclude=sid)):
            return False
        # PB-254: suggestions are cut to the participants, so also rank against ALL saved voices: a voice that is as
        # close (or closer) to someone else, invited or not, of any project, is not named by itself
        cent = self.clusters[sid]["centroid"]
        if cent is not None and self.lib is not None:
            own = self.lib.canonical(name).casefold()
            rival = max((float(np.dot(cent, v)) for n, v in self.lib.cents.items()
                         if len(v) == len(cent) and n.casefold() != own), default=-2.0)
            if float(top["score"]) - rival < 0.05:
                return False
            # review r0: another speaker of this call, named someone else, sounds about as much like this saved print:
            # that print does not tell the two apart here, so it names nobody (the PM's word beats the library)
            prints = [v for n, v in self.lib.cents.items() if len(v) == len(cent) and n.casefold() == own]
            for s, o in self.clusters.items():
                if s == sid or s in self.auto or not o["name"] or o["centroid"] is None \
                        or self.lib.canonical(o["name"]).casefold() == own:
                    continue
                if any(float(np.dot(o["centroid"], v)) >= float(top["score"]) - 0.05 for v in prints):
                    return False
        self.clusters[sid]["name"] = name
        self.auto.add(sid)
        self._recompute(sid)
        self.rev += 1
        self._lib_sync()
        self._save()
        self.emit({"kind": "speaker_auto", "sid": sid, "name": name, "score": top["score"], "at": hhmmss(now())})
        log(f"speakers: {sid} named {name} by {why} ({top['score']})")
        return True

    def _is_participant(self, name: str) -> bool:
        """The library name is one of this call's participants: the same name, or (a calendar's "M. Turner" for the
        library's "Mike T.") the same first letter and surname initial as exactly one participant."""
        k = name.casefold()
        if any(p.casefold() == k for p in self.participants):
            return True
        def _sig(n: str) -> tuple[str, str] | None:
            t = [w for w in re.split(r"[\s.]+", n.strip()) if w]
            return (t[0][0].casefold(), t[-1][0].casefold()) if len(t) >= 2 else None
        sig = _sig(name)
        return sig is not None and sum(1 for p in self.participants if _sig(p) == sig) == 1

    def clear_names(self) -> bool:
        """'Clear speakers' in the window: every name of this call is removed (lines go back to Speaker N),
        the series roster is forgotten and the voices are asked again."""
        for c in self.clusters.values():
            c["name"] = None
        for sid in list(self.clusters):
            self._recompute(sid)
        self.overrides = {t: v for t, v in self.overrides.items() if not str(v).startswith("name:")}
        self.skipped.clear()
        self.asked.clear()
        self.auto.clear()
        self.hinted.clear()
        self.ask_open, self.ask_queue = None, []
        if self.rosters is not None:
            self.rosters.forget()
        self.emit({"kind": "speakers_cleared", "at": hhmmss(now())})   # before the new asks: the window resets first
        for sid in sorted(self.clusters, key=lambda s: -self.clusters[s]["seconds"]):
            self._maybe_ask(sid)
        return True

    def _open_ask(self, sid: str) -> None:
        c = self.clusters[sid]
        t, quote = self._quote(c)
        self.ask_open = sid
        self.emit({"kind": "speaker_ask", "sid": sid, "t": t, "at": hhmmss(now()), "quote": quote,
                   "seconds": round(c["seconds"], 1), "suggestions": list(c["suggestions"]),
                   "known": (kn := self.known_names()), "known_src": self.known_sources(kn)})

    def _next_ask(self) -> None:
        if self.paused or self.ask_open:
            return
        while self.ask_queue:
            s = self.resolve(self.ask_queue.pop(0))
            c = self.clusters.get(s or "")
            if c and not c["name"] and s not in self.skipped:
                self._open_ask(s)
                return

    def _ask_answered(self) -> None:
        """Close the open ask when its speaker got a name, was merged away, skipped or removed."""
        if self.ask_open:
            orig = self.ask_open
            c = self.clusters.get(self.resolve(orig) or "")
            if orig in self.merged or not c or c["name"] or self.resolve(orig) in self.skipped:
                self.ask_open = None
        self._next_ask()

    def set_paused(self, on: bool) -> None:
        with self.lock:
            self.paused = bool(on)
            if not on:
                self._next_ask()

    # ---- window settings
    def apply_setting(self, key: str, value) -> bool:
        """speaker_name "S2|Name", speaker_merge "S4|S2", speaker_fix "<HH:MM:SS>|S1" or
        "<HH:MM:SS>|name:Name", speaker_skip "S2". Returns True when something changed."""
        v = _s(value)
        with self.lock:
            changed = False
            if key == "speaker_side":                   # "S2|team" or "S2|client" (2026-10-27)
                sid, _, side = v.partition("|")
                sid = self.resolve(sid.strip())
                if sid in self.clusters and side.strip() in ("team", "client"):
                    self.clusters[sid]["side"] = side.strip()
                    changed = True
            elif key == "speaker_name":
                sid, sep, raw = v.partition("|")          # split on the first "|" only
                sid = self.resolve(sid.strip())
                if sid not in self.clusters or not sep:
                    return False
                name = self._name(raw) if raw.strip() else ""    # "S2|" clears the name
                if name is None:
                    return False
                other = self.by_name(name, exclude=sid) if name else None
                old = self.clusters[sid]["name"]
                if other:
                    changed = self._merge(sid, other)      # the name already belongs to a speaker of this call
                    sid = other
                    self.auto.discard(other)               # PB-254 r4: the PM gave this name: learned, never taken back
                    self.hinted.discard(other)
                else:
                    self.clusters[sid]["name"] = name or None
                    self.auto.discard(sid)                 # the PM named it: the library may learn it now
                    self.hinted.discard(sid)               # PB-254: and a second voice never takes it back
                    self._recompute(sid)
                    if old and name:
                        self._split_on_rename(sid, old, name)
                    changed = True
                self._ask_answered()
            elif key == "speaker_merge":
                a, _, b = v.partition("|")
                a, b = self.resolve(a.strip()), self.resolve(b.strip())
                changed = self._merge(a, b)
                self._ask_answered()
            elif key == "speaker_fix":
                t, _, target = v.partition("|")
                changed = self._fix(t.strip(), target.strip())
            elif key == "speakers_clear":
                changed = self.clear_names()
            elif key == "speaker_skip":
                sid = self.resolve(v.strip())
                if sid in self.clusters:
                    self.skipped.add(sid)
                    changed = True
                    self._ask_answered()
            else:
                return False
            if changed:
                self.rev += 1
                self._lib_sync()
                self._save()
                if key == "speaker_name" and self.rosters is not None and self.lib is not None and self.lib.remember:
                    named = [c["name"] for c in self.clusters.values() if c["name"]]
                    if named:
                        self.rosters.remember(named)      # QA: kept even if the recorder dies before finalize
            return changed

    def _fix(self, t: str, target: str) -> bool:
        if not t or not target:
            return False
        if target.lower().startswith("name:"):
            name = self._name(target[5:])
            if not name:
                return False
            dst = self.by_name(name) or self._new_cluster(name)
        else:
            dst = self.resolve(target)
            if dst not in self.clusters:
                return False
        seg = self.segs.get(t)
        owner = self.resolve(self.overrides.get(t) or (seg or {}).get("sid"))
        if owner == dst:
            return False
        if seg:
            if owner in self.clusters:
                o = self.clusters[owner]
                o["members"] = [m for m in o["members"] if m["t"] != t]
                o["seconds"] = max(0.0, o["seconds"] - seg["dur"])
                o["quotes"] = [q for q in o["quotes"] if q[0] != t]
                self._recompute(owner)
                if not o["members"] and o["seconds"] < 0.05 and not o["name"]:
                    del self.clusters[owner]
                    self.asked.discard(owner)
                    if self.ask_open == owner:
                        self.ask_open = None
            d = self.clusters[dst]
            if seg.get("emb") is not None:
                d["members"] = sorted(d["members"] + [{"t": t, "emb": seg["emb"], "dur": seg["dur"]}], key=lambda m: m["t"])
            d["seconds"] += seg["dur"]
            d["first"] = min(x for x in (d["first"], t) if x)
            self._recompute(dst)
        self.overrides[t] = dst
        self._next_ask()
        return True

    # ---- library
    def _lib_sync(self) -> None:
        if self.lib is None or not self.lib.remember:
            return                         # a public call: nothing is written to the voice library
        desired: dict[str, list] = {}
        for sid, c in self.clusters.items():
            if not c["name"] or not c["members"]:
                continue
            if sid in self.auto:
                continue                           # 0.8.5 (rules/voices.yaml > learning): named by the roster, not by the PM
            good = voice_core(c["members"], self._f("speaker_new_min_s"), self._f("speaker_lib_learn"))
            if good is None:
                log(f"voices: {sid} ({c['name']}) sounds like more than one voice, not learned")
                continue
            desired.setdefault(c["name"], []).extend(_round_emb(m["emb"]) for m in good[-10:])
        sides = {c["name"]: c.get("side") for c in self.clusters.values() if c["name"] and c.get("side")}
        if desired == self.lib_added and sides == getattr(self, "lib_sides", {}):
            return
        try:
            self.lib.apply_call(self.lib_added, desired, sides)
            self.lib_sides = sides
            self.lib.save()
            self.lib_added = desired
        except Exception as e:  # noqa: BLE001
            log(f"voices: cannot update the library ({e!r})")

    def side_for(self, sid: str) -> str:
        """0.9.7: "team" | "client" | "" for a cluster (as in the snapshot: set by the PM, the library, the roster)."""
        with self.lock:
            sid = self.resolve(sid) or sid
            c = self.clusters.get(sid)
            if not c:
                return ""
            return c.get("side") or (self.lib.side(c["name"]) if (self.lib is not None and c["name"]) else "") or \
                (self._roster_side(c["name"]) if c["name"] else "") or ""

    # ---- output
    def snapshot(self) -> dict:
        with self.lock:
            cl = {}
            for sid in sorted(self.clusters, key=lambda s: int(s[1:])):
                c = self.clusters[sid]
                t, q = self._quote(c) if c["quotes"] else (None, "")
                side = c.get("side") or (self.lib.side(c["name"]) if (self.lib is not None and c["name"]) else "") or \
                    (self._roster_side(c["name"]) if c["name"] else "")
                cl[sid] = {"name": c["name"], "seconds": round(c["seconds"], 1), "first": c["first"],
                           "last_quote": {"t": t, "text": q} if t else None, "suggestions": list(c["suggestions"]),
                           "side": side or None}
            return {"clusters": cl, "roster": self._roster(), "overrides": dict(self.overrides), "merged": dict(self.merged),
                    "skipped": sorted(self.skipped), "rev": self.rev, "updated": hhmmss(now())}

    def publish(self) -> None:
        """PB-378: write speakers.json now (its roster: the invited people), also before any line was observed."""
        with self.lock:
            self._save()

    def _save(self) -> None:
        try:
            write_json_atomic(self.path, self.snapshot())
        except Exception as e:  # noqa: BLE001
            log(f"speakers: cannot write {self.path.name} ({e!r})")

    def status_fields(self) -> dict:
        with self.lock:
            sn = None
            if self.now_info:
                s = self.resolve(self.now_info["sid"])
                c = self.clusters.get(s or "")
                if c:
                    sn = {"sid": s, "name": c["name"], "t": self.now_info["t"]}
            return {"speakers_rev": self.rev, "speaker_now": sn, "speaker_ask_open": self.ask_open,
                    "speakers_count": len(self.clusters)}

    def voices_record(self) -> dict | None:
        """0.26.2 (speakers on the call page): the voice prints of this call, so the PM can fix speakers after the
        call and the library still learns the right voice. Per line: the tag it got, its print (rounded as in the
        library), its length and whether it is a member of its speaker (an unsure print only inherits a tag).
        Plus what this call already gave the library (lib_added), so an edit replaces it instead of adding twice.
        Only voice prints, never audio; the file stays in the call's .work/ on this Mac. None without any print."""
        with self.lock:
            members = {m["t"] for c in self.clusters.values() for m in c["members"]}
            lines = {t: {"sid": s.get("sid"), "emb": _round_emb(s["emb"]), "dur": round(float(s.get("dur") or 0), 2),
                         "member": t in members}
                     for t, s in sorted(self.segs.items()) if s.get("emb") is not None}
            if lines and self.prior_voices:          # PB-130: a continued call keeps the earlier parts' prints
                lines = {**self.prior_voices, **lines}
            if not lines:
                return None
            lib = self.lib
            return {"version": 1, "lines": lines, "lib_added": self.lib_added,
                    "lib_sides": dict(getattr(self, "lib_sides", {})), "auto": sorted(self.auto),
                    "remember": bool(lib is not None and lib.remember),
                    "project": (lib.project if lib is not None else "") or "",
                    "workspace": (lib.workspace if lib is not None else "") or ""}

    def _save_voices(self, transcript: Path) -> None:
        try:
            rec = self.voices_record()
            if rec is not None:
                vp = call_layout.sidecar_of(transcript, ".voices.json")
                vp.parent.mkdir(parents=True, exist_ok=True)
                write_json_atomic(vp, rec)
        except Exception as e:  # noqa: BLE001
            log(f"speakers: cannot write the voice prints ({e!r})")

    def finalize(self, transcript: Path, them_label: str, keep: dict | None = None) -> Path | None:
        """On stop: final library sync, speakers.json, and <stem>.named.md (the md stays untouched). keep (PB-378):
        {line time: name} given by hand in the window (hand_names()); such a row keeps that name even when its voice
        was tagged later (a held line, or a late print)."""
        with self.lock:
            self.merge_same_people()
            self._lib_sync()
            self._save()
            if self.rosters is not None and self.lib is not None and self.lib.remember:
                named = [c["name"] for c in sorted(self.clusters.values(), key=lambda c: -c["seconds"])
                         if c["name"] and c["seconds"] >= 5]
                if named:
                    self.rosters.remember(named)
            self._save_voices(transcript)
            if not self.clusters and not self.overrides:
                return None
            named = call_layout.sidecar_of(transcript, ".named.md")
            text = transcript.read_text(encoding="utf-8")
            tmp = named.with_name(named.name + f".{os.getpid()}.tmp")
            tmp.write_text(apply_speaker_names(text, them_label, self.label, keep), encoding="utf-8")
            call_layout.replace_service(tmp, named)     # G8: the M3 copy's file is read-only on Windows
            return named


def voices_check(cfg: dict) -> int:
    """`transcriber.py --voices-check`: load the speaker model and run a self-test (used by
    bin/install-voices.sh). Prints one line, exit 0 = speakers will work."""
    emb, reason = load_embedder(cfg)
    if emb is None:
        print(f"voices: OFF - {reason}")
        return 1
    t = np.arange(2 * SR) / SR
    x = (0.1 * np.sin(2 * np.pi * 140 * t) * (1 + np.sin(2 * np.pi * 3 * t)) +
         0.02 * np.random.default_rng(0).standard_normal(len(t))).astype(np.float32)
    t0 = time.time()
    a = emb.embed(x)
    ms = 1000 * (time.time() - t0)
    b = emb.embed(x * 0.1)
    inv = cosine(a, b)
    if len(a) != emb.dim or not np.all(np.isfinite(a)) or inv < 0.99:
        print(f"voices: FAIL - dim {len(a)}, loudness invariance {inv:.3f} (expected > 0.99)")
        return 1
    print(f"voices: OK - model {emb.path.name}, {emb.dim} floats, {ms:.0f} ms per 2 s, loudness invariance {inv:.3f}")
    return 0


# --------------------------------------------------------------------------- Capture

MIC_INPUTS: list = [[]]   # input devices the Mac sees now (uid, name, builtin, default); filled by mic_inputs_poller
MIC_INPUTS_WAKE = threading.Event()   # PB-352: a mic device event (the mic's audiocap exited or switched): list again
MIC_INPUTS_POLL_S, MIC_INPUTS_MIN_GAP_S, MIC_INPUTS_SETTLE_S = 30.0, 5.0, 5.0


def mic_inputs_poller(stop: threading.Event) -> None:
    """Ask audiocap for the Mac's input devices, for the window's Mic menu (2026-10-22): at the start, every 30 s and
    soon after a mic device event, then once more 5 s later when the system list has settled; a device event never lists twice in 5 s
    (PB-352: it was every 4 s, about 600 processes in a 40 min call). An older audiocap without --list-inputs just
    exits with an error: the list stays empty and the window keeps its two fixed choices."""
    MIC_INPUTS_WAKE.clear()
    last = again = None
    while not stop.is_set():
        t = now()
        woken = MIC_INPUTS_WAKE.is_set() and (last is None or t - last >= MIC_INPUTS_MIN_GAP_S)
        if woken or last is None or t - last >= MIC_INPUTS_POLL_S or (again is not None and t >= again):
            if woken:
                MIC_INPUTS_WAKE.clear()
            again = t + MIC_INPUTS_SETTLE_S if woken else None
            try:
                r = subprocess.run([str(BIN), "--list-inputs"], capture_output=True, text=True, timeout=6, encoding="utf-8")
                if r.returncode == 0:
                    data = json.loads(r.stdout.strip() or "[]")
                    if isinstance(data, list):
                        MIC_INPUTS[0] = [d for d in data if isinstance(d, dict) and d.get("uid") and d.get("name")]
            except Exception:
                pass
            last = now()
        stop.wait(1.0)


class Capture(threading.Thread):
    def __init__(self, source: str, seg: Segmenter, stop: threading.Event, device: str = "default"):
        super().__init__(daemon=True)
        self.source = source
        self.device = device
        self.seg = seg
        self.stop_ev = stop
        self.proc: subprocess.Popen | None = None
        self.error: str | None = None
        self.restarts = 0
        self.switching = False   # a device switch from the tips window, not a failure
        self.stalled = False     # watchdog restart: audiocap alive but no audio (2026-10-21 bug)
        self.started_at = 0.0    # wall time the current audiocap process started
        self.stall_restarts = 0
        self.last_stall_restart = 0.0
        self.stall_streak = 0     # restarts in a row without audio in between (reset when audio flows)
        self.auto_switched = False   # the watchdog moved the mic to the built-in microphone
        self.fed_samples = 0      # samples delivered by the current audiocap process
        self.blocked = False      # PB-293: Windows blocks the microphone (audiocap exit 3); cleared when audio flows

    @property
    def fed_s(self) -> float:
        return self.fed_samples / SR

    def _stop_proc(self) -> None:
        """terminate, then kill after 2 s if audiocap does not exit (a frozen CoreAudio thread)."""
        p = self.proc
        if not p or p.poll() is not None:
            return
        try:
            p.terminate()
        except OSError:
            return

        def _kill() -> None:
            if p.poll() is None:
                log(f"audiocap {self.source}: did not exit after SIGTERM, killing it")
                try:
                    p.kill()
                except OSError:
                    pass
        t = threading.Timer(2.0, _kill)
        t.daemon = True
        t.start()

    def restart_stalled(self, silent_s: float, why: str = "no audio") -> None:
        """audiocap is alive but delivers no audio: kill it, run() starts a fresh one."""
        self.stalled = True
        self.stall_restarts += 1
        self.stall_streak += 1
        self.last_stall_restart = now()
        log(f"audiocap {self.source} stalled: {why} for {silent_s:.0f} s, restarting it")
        self._stop_proc()

    def auto_switch_builtin(self, silent_s: float) -> None:
        """Two restarts in a row did not help: move the mic to the Mac's own microphone (the
        same mechanism as the window's mic_device setting). Counts as a stall restart."""
        self.stall_restarts += 1
        self.stall_streak += 1
        self.last_stall_restart = now()
        self.auto_switched = True
        log(f"audiocap {self.source} stalled {silent_s:.0f} s after {self.stall_streak - 1} restarts: "
            "switching to the built-in microphone")
        self.switch_device("builtin")

    def switch_device(self, device: str) -> None:
        """Restart the mic capture on another input (default | builtin) during the call."""
        if self.source != "mic" or device == self.device:
            return
        self.device = device
        self.switching = True
        self._stop_proc()

    def run(self) -> None:
        LOGS.mkdir(parents=True, exist_ok=True)
        while not self.stop_ev.is_set():
            errlog = open(LOGS / f"audiocap-{self.source}.log", "a", encoding="utf-8")
            try:
                cmd = [str(BIN), "--source", self.source]
                if self.source == "mic" and (self.device == "builtin" or self.device.startswith("uid:")):
                    cmd += ["--device", self.device]
                self.fed_samples = 0
                self.proc = subprocess.Popen(cmd,
                                             stdout=subprocess.PIPE, stderr=errlog)
                self.started_at = now()
            except OSError as e:
                # Never give up for good: retry with a backoff capped at 60 s.
                self.restarts += 1
                self.error = f"cannot start audiocap: {e}"
                self.blocked = False   # PB-293: a new error, not the old "blocked" one
                log(self.error)
                errlog.close()
                self.stop_ev.wait(min(60.0, 1.5 * 2 ** min(self.restarts - 1, 6)))
                continue
            assert self.proc.stdout is not None
            while not self.stop_ev.is_set():
                data = self.proc.stdout.read(6400)   # 0.1 s of float32 mono
                if not data:
                    break
                usable = len(data) - len(data) % 4
                self.fed_samples += usable // 4
                self.seg.feed(np.frombuffer(data[:usable], dtype=np.float32))
                if self.error and self.fed_s >= 2:
                    log(f"audiocap {self.source} recovered after restart")
                    self.error = None   # audio flows again: do not report a stale error
                    self.blocked = False
                    self.restarts = 0
            errlog.close()
            if self.stop_ev.is_set():
                break
            code = self.proc.wait()
            if self.source == "mic":
                MIC_INPUTS_WAKE.set()            # PB-352: a device may have come or gone: the Mic menu lists again
            if self.switching:
                self.switching = False
                log(f"audiocap {self.source}: switched to {self.device}")
                continue
            if self.stalled:
                self.stalled = False
                time.sleep(0.5)
                continue
            self.restarts += 1
            self.error, self.blocked = capture_exit_error(self.source, code)
            log(self.error)
            # No permanent stop after N crashes: back off 1.5, 3, 6 ... s, capped at 60 s. A blocked microphone is
            # retried too (PB-293): the person may allow it in Settings during the call, and the next start picks it up.
            self.stop_ev.wait(min(60.0, 1.5 * 2 ** min(self.restarts - 1, 6)))
        self.terminate()

    def terminate(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# --------------------------------------------------------------------------- Main

def listener_age() -> int | None:
    """Seconds since the skill's last read_delta poll (it touches state/listener).
    None until the first poll. The tips window warns when it grows: the skill stopped
    listening (its chat turn ended) and the PM must write "продовжуй" in the chat."""
    try:
        return round(time.time() - (STATE / "listener").stat().st_mtime)
    except OSError:
        return None


REQUEST_BLOCKED = {"ollama_url", "index_extra", "semantic_model", "python", "translate_cmd", "translate_dir"}


def _local_url(u: str) -> bool:
    """Embeddings carry call text: only a server on this Mac is accepted."""
    try:
        from urllib.parse import urlsplit
        return urlsplit(u).hostname in ("127.0.0.1", "localhost", "::1")
    except ValueError:
        return False


def record_call_speed(cfg: dict, meter: dict, root: Path | None = None, load: "HostLoad | None" = None) -> float | None:
    """PB-263: a call with enough decoded speech (rules first_run > call_min_audio_s) stores its model's speed for this
    power state in <app folder>/asr_model.json, so the next call picks from a measure of the live shape. -> speed_x.
    PB-378: not while other programs loaded the computer (load.busy(), rules call_measure): that figure would make the
    next call hold its voices and could pick a smaller model (asr_choice.pick reads the same value). The stored value
    stays, and a later call on a free computer replaces it."""
    audio, dec = float(meter.get("audio_s") or 0), float(meter.get("decode_s") or 0)
    if audio < float(ASR.RULES["first_run"]["call_min_audio_s"]) or dec <= 0 or cfg.get("asr_model_source") == "pinned":
        return None
    speed = audio / dec
    if load is not None and load.busy():
        log(f"speech model speed this call: {speed:.1f}x real time, not saved (the computer was busy: load "
            f"{load.per_core():.2f} per core)")
        return None
    try:
        p = (root or ROOT) / ASR.STATE_NAME
        ASR.save_state(p, ASR.record_measure(ASR.load_state(p), cfg["model"], speed, bool(cfg.get("on_battery")), "call",
                                             ASR.rules_for()))
        log(f"speech model speed this call: {speed:.1f}x real time over {audio:.0f} s of speech")
    except Exception as e:  # noqa: BLE001
        log(f"speech model speed not saved ({e!r})")
    return speed


def resolve_model(cfg: dict, requested: str | None = None, live: bool = True) -> dict:
    """PB-263 (rules/asr.yaml): the speech model of this call. A start request's model, or a config.json model other
    than the default (the shipped config.json names the default), is used as it is; else the person's choice in
    Settings > Components, else the measured pick for this power state, among the models on this Mac only (a call never
    downloads one). live=False (a file, fix round 2): never the measured pick, there is no real time to keep up with.
    Sets cfg model, asr_model_source, asr_model_wanted and on_battery."""
    rules = ASR.rules_for()                               # W4: the model list of this platform
    pinned = requested or (cfg.get("model") if cfg.get("model") not in (ASR.default_repo(), ASR.default_repo(rules)) else None)
    batt = ASR.on_battery() if live else False
    try:
        state = ASR.load_state(ROOT / ASR.STATE_NAME)
        r = (ASR.resolve(pinned, state, batt, ASR.installed, rules) if live
             else ASR.resolve_file(pinned, state, ASR.installed, rules))
    except Exception as e:  # noqa: BLE001
        log(f"speech model choice failed ({e!r}): the default")
        r = {"model": pinned or ASR.default_repo(rules), "source": "pinned" if pinned else "default", "wanted": None}
    cfg.update(model=r["model"], asr_model_source=r["source"], asr_model_wanted=r["wanted"], on_battery=batt)
    return r


def load_request(args) -> dict:
    cfg = dict(DEFAULTS)
    user_cfg = ROOT / "config.json"
    if user_cfg.exists():
        cfg.update(json.loads(user_cfg.read_text(encoding="utf-8")))
    req: dict = {}
    if args.from_control:
        start = CONTROL / "start.json"
        if not start.exists():
            sys.exit("control/start.json not found")
        req = json.loads(start.read_text(encoding="utf-8"))
        os.replace(start, CONTROL / "active.json")
    for k in ("project_dir", "title", "slug", "prompt", "me_lang", "me_langs", "langs", "model", "prompter", "mic_device",
              "setup", "call_type", "hiring_role", "prompt_en", "prompt_uk", "stem_suffix"):
        v = getattr(args, k, None)
        if v:
            req[k] = v
    for key in ("langs", "me_langs"):
        if isinstance(req.get(key), str):
            req[key] = [l.strip() for l in req[key].replace("+", ",").split(",") if l.strip()]
    # Security (audit 2026-10-27): a start request (written by the skill, the app or anyone who can write
    # control/) may set call settings, not where data is sent or which folders are read: those stay in config.json.
    blocked = {k for k in req if k in REQUEST_BLOCKED or k.endswith("_url")}
    if blocked:
        print(f"start request: ignored {sorted(blocked)} (set them in config.json)", file=sys.stderr)
    cfg.update({k: v for k, v in req.items() if v not in (None, "") and k not in blocked})
    resolve_model(cfg, req.get("model"))
    resolve_load(cfg)                     # PB-354: Auto / Full / Light, after the model (Light by hand may lighten it)
    if not _local_url(str(cfg.get("ollama_url") or "")):
        print("ollama_url is not on this Mac: the semantic layer stays off", file=sys.stderr)
        cfg["ollama_url"] = DEFAULTS["ollama_url"]
        cfg["semantic_enabled"] = False
    raw_md = str(cfg.get("mic_device") or "default").strip()
    md = raw_md.lower().replace(" ", "_")
    if raw_md.startswith("uid:") and len(raw_md) > 4:
        cfg["mic_device"] = raw_md          # one chosen input, UID from audiocap --list-inputs
    else:
        cfg["mic_device"] = "builtin" if md in ("builtin", "built-in", "mac", "mac_mic", "macbook", "internal") else "default"
    if not cfg.get("project_dir"):
        sys.exit("project_dir is required")
    if cfg["me_lang"] not in ("auto", None) and cfg["me_lang"] not in cfg["langs"]:
        cfg["langs"] = [cfg["me_lang"]] + list(cfg["langs"])
    me_langs = [l for l in (cfg.get("me_langs") or []) if l]
    if me_langs and cfg["me_lang"] not in ("auto", None) and cfg["me_lang"] not in me_langs:
        me_langs = [cfg["me_lang"]] + me_langs
    cfg["me_langs"] = me_langs
    for l in me_langs:
        if l not in cfg["langs"]:
            cfg["langs"] = list(cfg["langs"]) + [l]
    if not cfg.get("prompt"):
        auto_prompt(cfg)
    return cfg


GLOSSARY_CHARS = 220     # 0.9.7: room for the call's terms after the names (Whisper's prompt is ~224 tokens at most)


def glossary_terms(brief: str, limit: int = 14) -> list[str]:
    """0.9.7 (owner, call of 11.11: "AI" came out as "EI", "Fireflies" as "FireFest"): the terms Whisper should know,
    from the brief: the spellings in "## 5. Names and aliases" first, then Latin-script product and tool names that
    the brief uses at least twice. Never the long dashes or full sentences."""
    terms: list[str] = []
    seen: set = set()

    def add(t: str) -> None:
        t = re.sub(r"[*_`\[\]()]", "", t).strip(" .,:;\"'«»")
        if 2 <= len(t) <= 28 and t.casefold() not in seen and len(t.split()) <= 3:
            seen.add(t.casefold()); terms.append(t)
    m = re.search(r"(?ms)^##\s*5\.[^\n]*\n(.*?)(?=^##\s)", brief or "")
    if m:
        for ln in m.group(1).splitlines():
            ln = ln.strip().lstrip("-* ").strip()
            if ln:
                add(re.split(r"[:(\u2014-]", ln, 1)[0])
    counts: dict = {}
    for w in re.findall(r"\b[A-Z][A-Za-z0-9]*(?:[A-Z][a-z0-9]+)+\b|\b[A-Z][a-z]{3,}\b|\b[A-Z]{2,5}\b", brief or ""):
        counts[w] = counts.get(w, 0) + 1
    for w, n in sorted(counts.items(), key=lambda x: -x[1]):
        if n >= 2 and w not in ("Live", "Brief", "Sources", "Checklist", "The", "This", "Needs", "Topic", "Insight", "Bank",
                                "Previous", "Names", "Red", "Commitments"):
            add(w)
    return terms[:limit]


def fitted_terms(terms: list[str]) -> list[str]:
    """PB-255: the leading terms that fit in GLOSSARY_CHARS, the ones the prompt really holds."""
    out: list[str] = []
    n = 0
    for t in terms or []:
        if n + len(t) + 2 > GLOSSARY_CHARS:
            break
        out.append(t)
        n = len(", ".join(out))
    return out


def with_glossary(prompt: str | None, terms: list[str]) -> str | None:
    """The names prompt plus the call's terms, within GLOSSARY_CHARS more characters."""
    extra = ", ".join(fitted_terms(terms))
    return ((prompt or "").rstrip() + " " + extra + ".").strip() if extra else prompt


PENDING_PROMPT_TERMS = 5  # PB-255 review: waiting "heard as" suggestions in the prompt, after every other term


def with_pending(terms: list[str], pending, limit: int = PENDING_PROMPT_TERMS) -> list[str]:
    """PB-255: the call's terms, then at most `limit` waiting suggestions that are not among them. The suggestions go
    last so that many of them never push the Meeting Sheet's or the brief's names out of the prompt."""
    have = {t.casefold() for t in terms}
    tail: list[str] = []
    for w in pending or []:
        if len(tail) >= limit:
            break
        if w and w.casefold() not in have:
            have.add(w.casefold()); tail.append(w)
    return list(terms) + tail


SHEET_PROMPT_TERMS = 10  # PB-255: the sheet's share of the prompt, so the brief's "Names and aliases" still fit after it


def sheet_glossary(sheet, limit: int = SHEET_PROMPT_TERMS) -> list[str]:
    """PB-255: the Meeting Sheet's terms for Whisper ("glossary", written by livetips_m0.sheet.glossary, the companies
    first), at most `limit`; a sheet from before PB-255 gives the repeated names of its fact texts the way a brief does."""
    if not isinstance(sheet, dict):
        return []
    g = sheet.get("glossary")
    if isinstance(g, list):
        return [t.strip() for t in g if isinstance(t, str) and t.strip()][:limit]
    blocks = sheet.get("blocks")
    if not isinstance(blocks, list):
        return []
    texts = [_s(f.get("text")) for b in blocks if isinstance(b, dict) for f in b.get("facts") or []
             if isinstance(f, dict) and f.get("status") not in SHEET_SKIP_STATUS and f.get("diff") != "gone"]
    return glossary_terms("\n".join(texts), limit)


def recording_terms(transcript: Path) -> list[str]:
    """PB-255: the terms of a recording transcribed after the call, as a live call has them: the Meeting Sheet's
    glossary, the brief's terms, then up to PENDING_PROMPT_TERMS of the project's waiting "heard as" suggestions
    (their correct words only)."""
    out: list[str] = []
    pending: list[str] = []
    try:
        pending = HV.pending_words(ROOT / HV.FILE, call_layout.live_folder(transcript).parent.name)
    except Exception as e:  # noqa: BLE001
        log(f"heard-as suggestions not read ({type(e).__name__})")
    out += sheet_glossary(load_sheet(call_layout.sidecar_of(transcript, ".sheet.json")))
    try:
        bp = call_layout.sidecar_of(transcript, ".brief.md")
        if bp.exists():
            out += glossary_terms(bp.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass
    return with_pending(out, pending)


class CallGlossary:
    """PB-255: Whisper's prompt of the call, the names prompt plus the call's terms. The terms come in any order (the
    PM dictionary at the start, the Meeting Sheet, the brief when it is copied in), each once; the project's waiting
    "heard as" suggestions always go after them (at most PENDING_PROMPT_TERMS). Every addition rebuilds the prompt. A
    language switch that drops the prompt (English without its own) keeps it dropped until the next switch, as before."""

    def __init__(self, base: str | None, terms: list[str], pending=()):
        self.base = base
        self.muted = False
        self.terms = terms if isinstance(terms, list) else list(terms)
        self.pending = list(pending or [])

    def all_terms(self) -> list[str]:
        return with_pending(self.terms, self.pending)

    def fitted(self) -> list[str]:
        return fitted_terms(self.all_terms())

    def prompt(self) -> str | None:
        return None if self.muted else with_glossary(self.base, self.all_terms())

    def add(self, terms) -> list[str]:
        have = {t.casefold() for t in self.terms}
        new = []
        for t in terms or []:
            if t and t.casefold() not in have:
                have.add(t.casefold()); new.append(t)
        self.terms.extend(new)
        return new

    def switch(self, base: str | None) -> str | None:
        self.base, self.muted = base, not base
        return self.prompt()


def call_glossary(prompt: str | None, dict_entries: list[dict], glossary, pending) -> CallGlossary:
    """PB-255: the call's prompt at the start: GLOSSARY = the PM dictionary words and config.json "glossary"; the
    waiting suggestions stay out of it and only trail the prompt."""
    GLOSSARY[:] = glossary_with_dictionary(dictionary_words(dict_entries), _strs(glossary))
    return CallGlossary(prompt, GLOSSARY, pending)


def dictionary_entries(v) -> list[dict]:
    """0.10.0 (owner 12.11, Settings > Transcription > Dictionary): the PM's own words, [{"word": "Testlum", "heard":
    ["Tesla"]}] in config.json ("heard" may also be one comma-separated string). Empty words are dropped, the same
    word twice is kept once (its variants joined)."""
    out: list[dict] = []
    seen: dict = {}
    for e in v if isinstance(v, list) else []:
        if isinstance(e, str):
            e = {"word": e}
        if not isinstance(e, dict):
            continue
        w = re.sub(r"\s+", " ", _s(e.get("word"))).strip()
        if not w or len(w) > 60:
            continue
        h = e.get("heard") or []
        h = h.split(",") if isinstance(h, str) else h if isinstance(h, list) else []
        heard = [x for x in (re.sub(r"\s+", " ", _s(x)).strip() for x in h) if x and x.casefold() != w.casefold()]
        if w.casefold() in seen:
            cur = seen[w.casefold()]
            cur["heard"] += [x for x in heard if x.casefold() not in {y.casefold() for y in cur["heard"]}]
            continue
        item = {"word": w, "heard": []}
        for x in heard:
            if x.casefold() not in {y.casefold() for y in item["heard"]}:
                item["heard"].append(x)
        seen[w.casefold()] = item
        out.append(item)
    return out


def dictionary_words(entries: list[dict]) -> list[str]:
    """The correct words for Whisper's prompt, in the PM's order (they go before the brief's terms)."""
    return [e["word"] for e in entries]


def dictionary_rules(entries: list[dict]) -> list[tuple]:
    """(pattern, correct word) per "heard as" variant: whole words, any case, any spacing between the words of a
    phrase; the longer variants first, so "Lumen field" is replaced before a shorter "Lumen"."""
    pairs = [(h, e["word"]) for e in entries for h in e.get("heard") or []]
    pairs.sort(key=lambda x: -len(x[0]))
    rules = []
    for h, w in pairs:
        body = r"\s+".join(re.escape(p) for p in h.split())
        rules.append((re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE), w))
    return rules


def apply_dictionary(text: str, rules: list[tuple]) -> str:
    """The transcript line with the PM's "heard as" variants replaced by the correct word (shown, stored and sent to
    the tips model as replaced)."""
    if not text or not rules:
        return text
    for rx, w in rules:
        text = rx.sub(lambda _m, w=w: w, text)
    return text


def glossary_with_dictionary(words: list[str], terms: list[str]) -> list[str]:
    """The PM's dictionary words first, then the call's terms (brief, start request), each once."""
    out, seen = [], set()
    for t in list(words) + list(terms):
        if t and t.casefold() not in seen:
            seen.add(t.casefold()); out.append(t)
    return out


def auto_prompt(cfg: dict) -> None:
    """0.8.5 (owner: "Ukrainian was transcribed much better a week ago"): the skill always gives Whisper a prompt
    (start.md step 2: one natural sentence in the call language, names first), the app gave none, so names and
    Ukrainian came out worse. Without a prompt one is built the same way from the people and the title."""
    names, seen = [], set()
    for raw in list(cfg.get("participants") or []) + list(cfg.get("people") or []) + list(cfg.get("people_team") or []):
        n = _s(raw).strip()
        if not n or "@" in n:
            continue
        first = re.split(r"[\s.]+", n)[0]
        if len(first) >= 2 and first.casefold() not in seen:
            seen.add(first.casefold()); names.append(first)
    names = names[:6]
    title = re.sub(r"\s+", " ", _s(cfg.get("title"))).strip()[:60]
    def one(lang: str) -> str:
        if not names:
            return ""
        who = (", ".join(names[:-1]) + (" і " if lang == "uk" else " and ") + names[-1]) if len(names) > 1 else names[0]
        verb = ("обговорюють " if len(names) > 1 else "обговорює ") if lang == "uk" else ("discuss " if len(names) > 1 else "discusses ")
        return (who + " " + verb + (title or ("проєкт" if lang == "uk" else "the project")) + ".")[:150]
    main = (cfg.get("langs") or ["uk"])[0]
    cfg["prompt_uk"] = cfg.get("prompt_uk") or one("uk")
    cfg["prompt_en"] = cfg.get("prompt_en") or one("en")
    cfg["prompt"] = cfg["prompt_uk"] if main == "uk" else cfg["prompt_en"] if main == "en" else ""


def standby_begin(cfg: dict, control: Path, since: float | None = None) -> dict:
    """0.26.0 (C): the standby state of a new call. A Start (control/go) left from a previous call must not count;
    one written after this, while the model loads, is this call's Start and goes live once recording begins.
    `since` (review 4): when this call's request was written (control/start.json, now active.json). A Start written
    at or after it belongs to this call, even if the PM pressed it before the recorder came up, and is kept."""
    go = control / "go"
    try:
        if since is None or go.stat().st_mtime < since:
            go.unlink()
    except OSError:
        pass
    return {"on": bool(cfg.get("standby")), "heard": [], "buf": [], "me": [], "pm_starts": standby_pm_signal(cfg)}


STANDBY_WINDOW_S = 30.0     # PB-245: speech inside this span counts toward the start
STANDBY_KEEP_S = 120.0      # PB-268: both channels of this span are kept and transcribed when the call goes live
STANDBY_ME_ASK_S = 30.0     # PB-268: the PM spoke this long in standby: the window asks "start recording?"


def standby_pm_signal(cfg: dict) -> bool:
    """PB-268: the start request says this is an online meeting, so the PM's own speech may start it:
    `meeting_event` (the calendar event has a meeting link) or `meeting_app` (another app held the microphone when
    the call was started; the app checks it before the recorder opens the mic, which it cannot tell apart later).
    Without either (an in-person meeting) only the other side or Start does."""
    return cfg.get("meeting_event") is True or cfg.get("meeting_app") is True


def standby_observe(standby: dict, seg: "Segment", t: float, auto_s: float = 5.0,
                    window_s: float = STANDBY_WINDOW_S, keep_s: float = STANDBY_KEEP_S) -> bool:
    """Standby (the app's default start): one closed segment arrived at time `t`. Every segment of the last `keep_s`
    is kept (the owner's too), so the call starts with all of it transcribed. The start is True when the other side's
    speech in the last `window_s` reaches `auto_s`, or (PB-268) the PM's own speech does on a meeting
    (`standby["pm_starts"]`, standby_pm_signal). In the room the owner's voice never
    starts it. PB-245: the buffer was 20 s while the speech that counted was 30 s; PB-268: 30 s, now 120 s."""
    cut = t - window_s
    standby["buf"] = [x for x in standby["buf"] if x.t_end >= t - keep_s] + [seg]
    if seg.channel != "them":
        standby["me"] = [(a, d) for a, d in standby.get("me", []) if a >= t - keep_s] + [(seg.t_end, seg.speech_s)]
        return bool(standby.get("pm_starts")) and standby_me_s(standby, t, window_s) >= auto_s
    standby["heard"] = [(a, d) for a, d in standby["heard"] if a >= cut] + [(seg.t_end, seg.speech_s)]
    return sum(d for _, d in standby["heard"]) >= auto_s


def standby_heard_s(standby: dict, t: float, window_s: float = STANDBY_WINDOW_S) -> float:
    """Seconds of the other side's speech counted toward the standby start at time `t`."""
    return sum(d for a, d in standby["heard"] if a >= t - window_s)


def standby_me_s(standby: dict, t: float, window_s: float = STANDBY_KEEP_S) -> float:
    """PB-268: seconds of the PM's own speech in standby within `window_s` before `t`."""
    return sum(d for a, d in standby.get("me", []) if a >= t - window_s)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-control", action="store_true")
    ap.add_argument("--project-dir")
    ap.add_argument("--title")
    ap.add_argument("--slug")
    ap.add_argument("--prompt")
    ap.add_argument("--me-lang", dest="me_lang")
    ap.add_argument("--me-langs", dest="me_langs", help="languages the PM may switch between, e.g. uk+en")
    ap.add_argument("--langs")
    ap.add_argument("--mic-device", dest="mic_device", help="default | builtin (the Mac's own microphone)")
    ap.add_argument("--model")
    ap.add_argument("--fake-whisper", action="store_true", help="test mode without MLX")
    ap.add_argument("--finish-tails", dest="finish_tails", action="store_true",
                    help="PB-262: transcribe what a quit left of earlier calls (the app runs it at launch)")
    ap.add_argument("--voices-check", action="store_true",
                    help="load the speaker model, run a self-test, print one line and exit (install-voices.sh)")
    # 0.8.6 (rules/transcribe.yaml): transcribe a recording instead of a live call
    ap.add_argument("--from-file", dest="from_file", help="a WAV (16 kHz mono) to transcribe; see src/fromfile.py")
    ap.add_argument("--out")
    ap.add_argument("--speakers", type=int, default=0, help="--from-file: how many people speak (0 = find out)")
    ap.add_argument("--source", choices=["file", "link"])
    ap.add_argument("--source-ref", dest="source_ref")
    ap.add_argument("--people")
    ap.add_argument("--workspace")
    ap.add_argument("--when")
    ap.add_argument("--ui-lang", dest="ui_lang")
    ap.add_argument("--no-speakers", dest="no_speakers", action="store_true")
    args = ap.parse_args()
    if args.from_file:
        if not args.out:
            sys.exit("--from-file needs --out")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fromfile
        return fromfile.run(args, sys.modules[__name__])
    if args.finish_tails:
        return run_finish_tails(fake=args.fake_whisper)
    if args.voices_check:
        vcfg = dict(DEFAULTS)
        try:
            vcfg.update(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
        vcfg["speakers_enabled"] = True
        return voices_check(vcfg)

    cfg = load_request(args)
    title = cfg.get("title") or "Meeting"
    started = now()
    call_type, audience = normalize_meeting(cfg.get("call_type"), cfg.get("audience"))
    # stem_suffix (".app" from the Live Tips app): two recorders on the same call never share files.
    suffix = re.sub(r"[^a-z0-9.-]", "", str(cfg.get("stem_suffix") or "").lower())
    # Call folders (rules/call_layout.yaml): live/<YYYY-MM-DD>-<slug>/ holds the transcript, service files go to .work/.
    # The file name itself stays <YYYY-MM-DD-HHMM>-<slug><suffix>.md.
    resume: dict | None = None
    if cfg.get("resume_file"):
        # PB-130 (Continue call): the same transcript and sidecars; a file that is not this project's call transcript is
        # refused (never a silent new file). The marker language is set first: L() reads it.
        UI["lang"] = "en" if str(cfg.get("ui_lang") or "").lower().startswith("en") else "uk"
        target, why = resume_target(cfg["resume_file"], cfg["project_dir"], suffix)
        if target is None:
            log(f"resume_file refused ({why})")
            STATE.mkdir(parents=True, exist_ok=True)
            write_json_atomic(STATE / "status.json", {"state": "error", "errors": [f"resume refused: {why}"], "pid": os.getpid(),
                                                       "title": title, "slug": cfg.get("slug"), "lines": 0, "seq": 1})
            return 1
        out = Path(str(cfg["resume_file"]))    # the app's own path (checked above through its real path): same sidecars
    else:
        _slug = slugify(title)
        _call_dir = call_layout.folder(Path(cfg["project_dir"]) / "live", f"{dt.datetime.fromtimestamp(started):%Y-%m-%d}", _slug, create=True)
        out = _call_dir / f"{dt.datetime.fromtimestamp(started):%Y-%m-%d-%H%M}-{_slug}{suffix}.md"
    tips_file = call_layout.sidecar_of(out, ".tips.jsonl")
    inbox_file = call_layout.sidecar_of(out, ".inbox.jsonl")
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "pid").write_text(str(os.getpid()), encoding="utf-8")
    try:
        (STATE / "listener").unlink()   # a poll from a previous call must not count
    except OSError:
        pass
    stop_file = CONTROL / "stop"
    if stop_file.exists():
        stop_file.unlink()
    if (CONTROL / "prompter").exists():
        (CONTROL / "prompter").unlink()
    mute_file = CONTROL / "mic_muted"     # created / removed by the mute button in the tips window
    if mute_file.exists():
        mute_file.unlink()                # every call starts unmuted
    # 0.26.0 (C): standby is known and a stale Start is gone before the model loads (a cold start takes a while),
    # so a Start pressed while the model loads is kept and the window shows Ready, not Recording.
    try:
        req_at = (CONTROL / "active.json").stat().st_mtime if args.from_control else None
    except OSError:
        req_at = None
    standby = standby_begin(cfg, CONTROL, since=req_at)

    status = {"state": "loading_model", "standby": standby["on"], "pid": os.getpid(), "file": str(out), "title": title,
              "slug": cfg.get("slug"), "started_at": dt.datetime.fromtimestamp(started).astimezone().isoformat(timespec="seconds"),
              "timezone": local_timezone(),
              "langs": cfg["langs"], "me_lang": cfg["me_lang"], "me_langs": cfg["me_langs"],
              "mic_device": cfg["mic_device"],
              "tips_file": str(tips_file), "inbox_file": str(inbox_file), "lines": 0, "queue": 0, "queue_s": 0.0,
              "asr_behind": False,
              "system_audio": "starting", "mic": "starting", "errors": [],
              "setup_open": bool(cfg.get("setup")), "call_type": call_type, "audience": audience,
              "proactive": normalize_proactive(cfg.get("proactive")),
              "hiring_role": normalize_hiring_role(cfg.get("hiring_role")), "req_id": cfg.get("req_id"), "seq": 0,
              "mic_stall_restarts": 0, "mic_stall_streak": 0, "mic_auto_switched": False,
              "last_question": None, "tips_paused": "off", "tips": "off" if call_type == "transcript" or tips_freq_off(cfg) else "on",
              "speakers": "loading" if cfg.get("speakers_enabled", True) not in (False, "false", "off", "0", 0) else "off",
              "speakers_reason": None, "speakers_rev": 0, "speaker_now": None,
              "people": clean_people(cfg.get("people") or []), "ui_lang": cfg.get("ui_lang") or None,
              "semantic": "off", "semantic_reason": None, "semantic_switch": "on", "index_state": "off", "index_files": None,
              "index_chunks": None}
    sem_on = cfg.get("semantic_enabled", True) not in (False, "false", "off", "0", 0)
    if not sem_on:
        status["semantic_reason"] = ("off in Light load mode" if cfg.get("load_semantic_off")       # PB-354
                                     else "disabled in config.json (semantic_enabled)")
    elif SEM is None:
        status["semantic_reason"] = SEM_ERR
    else:
        status["semantic"] = "loading"
    status["index_reason"] = INDEX_IN_CALL_REASON if sem_on and SEM is not None else status["semantic_reason"]

    slot = {"free": False}      # PB-262: after the saved moment status.json may belong to the next call

    def put_status() -> None:
        """Write status.json; `seq` grows on every write so readers can tell a live recorder
        from a stale file without trusting file mtimes across machines."""
        if slot["free"]:
            return
        status["seq"] = int(status.get("seq") or 0) + 1
        write_json_atomic(STATE / "status.json", status)

    prior_langs: dict = {}
    if cfg.get("resume_file"):
        # PB-130: the marker and the `resumed` event are in the files before the first status names the file
        resume = begin_resume(out, call_layout.sidecar_of(out, ".timing.jsonl"), now())
        prior_langs = prior_languages(out)
        if resume["started"] is not None:
            status["started_at"] = resume["started"].astimezone().isoformat(timespec="seconds")
        status.update(resumed=True, resumed_n=resume["n"],
                      resumed_at=dt.datetime.fromtimestamp(now()).astimezone().isoformat(timespec="seconds"))
        log(f"resume: part {resume['n'] + 1} of {out.name} (rows after seq {resume['last_seq']})")
    put_status()
    log(f"live-transcriber: {title} -> {out}")
    if cfg.get("prompter", True) not in (False, "false", "0", 0):
        launch_prompter(title, tips_file, inbox_file)
    log(f"languages: me={cfg['me_lang']} allowed={'+'.join(cfg['langs'])} model={cfg['model']}")
    # PB-263: why this model (pinned, person, measured, default), the power source, and a lighter one not on this Mac
    log(f"speech model: {cfg['model']} ({cfg.get('asr_model_source')}, {'battery' if cfg.get('on_battery') else 'power'})"
        + (f", wanted {cfg['asr_model_wanted']} (not used: not on this Mac or only recommended)"
           if cfg.get("asr_model_wanted") else ""))
    status.update(asr_model=cfg["model"], asr_model_source=cfg.get("asr_model_source"),
                  asr_model_wanted=cfg.get("asr_model_wanted"), on_battery=bool(cfg.get("on_battery")))
    # PB-354: the load mode of this call, said once (the log here, the tips window from these status fields)
    status.update(load_mode=cfg.get("load_mode") or "full", load_reason=cfg.get("load_reason"),
                  load_setting=cfg.get("load_setting") or "auto")
    if cfg.get("load_mode") == "light":
        log(f"load mode: light ({cfg.get('load_setting')}, {cfg.get('load_reason')}): no line embedding,"
            f"{' voices after the call,' if voices_may_wait() else ''} soft cut {cfg.get('soft_segment')} s")
    log("microphone: " + ("the Mac's built-in microphone" if cfg["mic_device"] == "builtin" else "system default input"))

    # PB-262: an earlier call's tail that still holds its speech model frees it first (it sees this status)
    wait_asr_free(STATE, os.getpid())
    try:
        whisper = FakeWhisper(cfg) if args.fake_whisper else new_whisper(cfg)
    except Exception as e:  # noqa: BLE001
        status.update(state="error", errors=[f"whisper load failed: {e!r}"])
        put_status()
        log(status["errors"][0])
        return 1

    UI["lang"] = "en" if str(cfg.get("ui_lang") or "").lower().startswith("en") else "uk"
    if UI["lang"] == "en":
        header = (f"# Live transcript: {title}\n\n"
                  f"- Project: {cfg.get('slug') or Path(cfg['project_dir']).name}\n"
                  f"- Start: {dt.datetime.fromtimestamp(started):%Y-%m-%d %H:%M:%S}\n"
                  f"- Languages: {cfg['me_label']} = {'+'.join(cfg['me_langs']) or cfg['me_lang']}, allowed = {'+'.join(cfg['langs'])}\n"
                  f"- Model: {cfg['model']}\n"
                  f"- Channels: {cfg['me_label']} = microphone, {cfg['them_label']} = system audio\n"
                  f"- Microphone: {header_mic(cfg['mic_device'], 'en')}\n\n")
    else:
      header = (f"# Live transcript: {title}\n\n"
              f"- Проєкт: {cfg.get('slug') or Path(cfg['project_dir']).name}\n"
              f"- Початок: {dt.datetime.fromtimestamp(started):%Y-%m-%d %H:%M:%S}\n"
              f"- Мови: {cfg['me_label']} = {'+'.join(cfg['me_langs']) or cfg['me_lang']}, дозволені = {'+'.join(cfg['langs'])}\n"
              f"- Модель: {cfg['model']}\n"
              f"- Канали: {cfg['me_label']} = мікрофон, {cfg['them_label']} = системний звук\n"
              f"- Мікрофон: {header_mic(cfg['mic_device'], 'uk')}\n\n")
    # Speakers (v37): the model loads in the background; until it is ready lines have no [Sx] tag.
    flags = {"tips_paused": False, "tips_off": call_type == "transcript" or tips_freq_off(cfg)}   # rules/meeting.yaml > tips
    spk: dict = {"worker": None, "ready": False, "embed": None}
    tracker: SpeakerTracker | None = None
    # PB-355 (rules/asr.yaml > speakers): without headroom the voices are named after the call, not during it
    # PB-354: Light postpones them too. PB-378 (owner): never on the Mac, in any load mode
    voices = AfterCallVoices(bool(cfg.get("voices_after_call")) or not voices_live(stored_rtf(cfg)), allow=voices_may_wait(),
                             pinned=bool(cfg.get("voices_after_call")))
    if status["speakers"] == "loading":
        lib = VoiceLibrary(ROOT / str(cfg.get("voices_dir") or "voices") / "voices.json",
                           project=cfg.get("slug") or "", team_names=cfg.get("people_team") or [],
                           remember=cfg.get("voices_remember", True) not in (False, "false", "off", "0", 0),
                           workspace=cfg.get("workspace") or "")
        tracker = SpeakerTracker(cfg, call_layout.sidecar_of(out, ".speakers.json"), lib,
                                 emit=lambda item: _append_json(tips_file, item))
        if resume is not None:
            tracker.preload(out)                       # PB-130: the earlier parts' speakers stay
        Cards.side_of_sid = tracker.side_for           # 0.9.7: a colleague's line fires no on: them card
        series = slugify(re.sub(r"\.app$", "", _s(cfg.get("title")))) if _s(cfg.get("title")).strip() else ""
        tracker.rosters = Rosters(lib.path.with_name("rosters.json"),
                                  f"{cfg.get('slug') or ''}|{series}" if series else "")

        if voices.deferred:
            tracker.publish()          # PB-378: the invited people reach "Who said this?" before any voice is tagged

        def load_speakers() -> None:
            after = voices.deferred       # PB-355: nothing runs during the call, the prints after it may use more cores
            threads = max(1, min(int(VOICE_RULES["after_call_threads"]), (os.cpu_count() or 2) // 2)) if after else 1
            emb, reason = load_embedder(cfg, threads)
            if emb is None:
                status.update(speakers="off", speakers_reason=reason)
                log(f"speakers: off ({reason})")
                return
            spk["embed"] = emb.embed
            spk["threads"] = threads
            if after:
                log("speakers: no headroom (measured speed), voices are named after the call")
            else:
                w = EmbedWorker(emb.embed, int(cfg.get("speaker_queue") or 8))
                w.start()
                spk["worker"] = w
            spk["ready"] = True
            status.update(speakers="on", speakers_reason=None)
            log(f"speakers: on ({emb.path.name}, library: {len(lib.people)} people)")
        threading.Thread(target=load_speakers, daemon=True).start()
    else:
        status["speakers_reason"] = "disabled in config.json (speakers_enabled)"
    segq: "queue.Queue[Segment]" = queue.Queue()
    stop_ev = threading.Event()
    flushed = threading.Event()
    reset_stop_counts()                     # PB-246, PB-275: the counts and the last credit seen are per call
    segs = {"me": Segmenter("me", cfg, segq), "them": Segmenter("them", cfg, segq)}
    writer = Writer(out, cfg, "" if resume is not None else header, them_speech=lambda: segs["them"].last_speech_at)
    caps = [Capture("mic", segs["me"], stop_ev, cfg["mic_device"]), Capture("system", segs["them"], stop_ev)]
    # Mic first, the system tap once the mic delivers audio (max 6 s): started together, the tap's
    # aggregate device creation blocked the mic start in CoreAudio (2026-10-22, 17:08: four 10 s hangs).
    caps[0].start()
    t_mic = now()
    while segs["me"].last_feed is None and now() - t_mic < 6:
        time.sleep(0.1)
    caps[1].start()
    threading.Thread(target=mic_inputs_poller, args=(stop_ev,), daemon=True).start()

    tail_abort = threading.Event()

    def on_signal(*_):
        if slot["free"]:
            tail_abort.set()        # PB-262: a quit during the tail: the rest stays in the spool for the next launch
        stop_ev.set()
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    hup = getattr(signal, "SIGHUP", None) or getattr(signal, "SIGBREAK", None)   # SIGBREAK: console closed on Windows
    signal.signal(hup, on_signal)   # Terminal window closed: stop cleanly, keep the transcript

    last_lang = {"me": cfg["me_lang"] if cfg["me_lang"] != "auto" else cfg["langs"][0],
                 "them": cfg["langs"][0]}
    lang_share = LangShare(cfg["langs"], float(cfg.get("lang_warmup_s", 60.0)))
    lang_credits: list = []                 # PB-72: (time, text, language, seconds) per written line
    writer.on_written = count_written(lang_share, lang_credits)
    prompt = cfg.get("prompt")
    prompt_words = set(re.findall(r"\w+", (prompt or "").lower()))
    global PROMPT_HEAD
    PROMPT_HEAD = re.findall(r"\w+", (prompt or "").lower())[:2]
    # 0.9.7: the call's terms from the brief go to Whisper too (the app copies the brief in just after the start, so
    # it is looked for until it appears). The echo filter keeps the names-only words: a one-word answer "HubSpot." is
    # never taken for a prompt echo.
    # 0.10.0 (owner 12.11): the PM's dictionary (Settings > Transcription) goes first; its "heard as" variants are
    # replaced in every line before it is shown, stored or sent to the tips model.
    dict_entries = dictionary_entries(cfg.get("dictionary"))
    DICT_RULES[:] = dictionary_rules(dict_entries)
    # PB-255 (owner 15.12): the waiting "heard as" suggestions of this project put only their correct word into the
    # prompt; they never reach DICT_RULES, so the transcript text stays as heard until the PM says yes in Settings.
    project_key = Path(cfg["project_dir"]).name
    try:
        pending = HV.pending_words(ROOT / HV.FILE, project_key)
    except Exception as e:  # noqa: BLE001
        pending = []
        log(f"heard-as suggestions not read ({type(e).__name__})")
    call_terms = call_glossary(cfg.get("prompt"), dict_entries, cfg.get("glossary"), pending)
    if dict_entries:
        log(f"dictionary: {len(dict_entries)} words, {len(DICT_RULES)} heard-as variants")
    if pending:
        log(f"whisper prompt: up to {PENDING_PROMPT_TERMS} of {len(pending)} waiting heard-as suggestions, after the "
            f"other terms")
    prompt = call_terms.prompt()
    gloss = {"next": 0.0, "brief": False, "sheet_m": None}

    def add_terms(terms: list[str], what: str) -> None:
        new = call_terms.add(terms)
        if new:
            pcell[0] = call_terms.prompt()
            log(f"whisper prompt: {len(new)} terms from the {what} ({len(call_terms.fitted())} of "
                f"{len(call_terms.all_terms())} fit)")

    def maybe_glossary() -> None:
        # PB-255: the Meeting Sheet's glossary (whenever the sheet appears or changes) and the brief's terms, in any
        # order; a call with a sheet and no brief, or a brief without "Names and aliases", still gets the names.
        if now() < gloss["next"]:
            return
        gloss["next"] = now() + 20
        m = sheet_live.mtime
        if m is not None and m != gloss["sheet_m"]:
            gloss["sheet_m"] = m
            with sheet_live.lock:
                sh = sheet_live.sheet
            add_terms(sheet_glossary(sh), "Meeting Sheet")
        if gloss["brief"]:
            return
        bp = call_layout.sidecar_of(out, ".brief.md")
        try:
            if not bp.exists():
                return
            terms = glossary_terms(bp.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return
        gloss["brief"] = True
        add_terms(terms, "brief")
    # The Whisper prompt biases the language: a Ukrainian prompt makes English speech come out
    # as Ukrainian gibberish. When the window switches the call language, the prompt follows.
    cards = Cards(out, tips_file)
    cards.names = [str(n) for n in cfg.get("name_aliases") or []]
    facts = FactBook(out, tips_file)
    outline = Outline(out, tips_file)
    slides = Slides(out, tips_file)
    outline.slides_src = slides          # 2026-10-23: plan, colleague blocks and time from slides.json
    # 0.10.0 (Meeting Sheet, phase 7): <stem>.sheet.json, when the call has one; without it nothing changes
    sheet_live = SheetLive(out, tips_file)
    sheet_live.me_names = [str(n) for n in cfg.get("name_aliases") or []]
    sheet_live.has_slides_file = slides.path.exists
    cards.sheet = facts.sheet = slides.sheet = sheet_live
    try:
        sheet_live.refresh()
    except Exception as e:  # noqa: BLE001
        log(f"sheet: {e!r}")
    # Semantic layer (Ollama): its own thread; the transcript path never waits for it.
    sem_live: SemanticLive | None = None
    sem_index = None          # read-only project index for SOS snippets and search requests
    if status["semantic"] == "loading":
        sem_live = SemanticLive(cfg, out, tips_file, facts, cards, flags, SEM.client_from_cfg(cfg))
        sem_live.start()
        extras = cfg.get("index_extra") or []
        extras = [extras] if isinstance(extras, str) else list(extras)
        sem_index = SEM.ProjectIndex(cfg["project_dir"], extras, sem_live.client)
        sem_live.index = sem_index
    else:
        log(f"semantic: off: {status['semantic_reason']}")
    talk = {"me": 0.0, "them": 0.0, "last_ch": None, "mono": 0.0, "mono_end": 0.0, "lags": []}
    mute_track = {"since": None, "them0": 0.0, "warned": None, "n": 0}   # PB-104: the muted-mic warning
    pcell = [prompt]
    pwords = [prompt_words]
    recent: list[tuple[float, str, str]] = []   # (t, channel, text) of the last ~2 min, for SOS
    recent_lock = threading.Lock()

    def apply_translation(j: dict, new: str) -> None:
        """The translation replaces the line text (the file at the end of the call); the sidecar keeps the original."""
        if getattr(j["line"], "redone", False):
            return              # PB-267: decoded again in the language now allowed; a late translation never wins
        new = apply_dictionary(" ".join(new.split()), DICT_RULES)   # one line: a break would split the transcript row

        def announce(_row: str) -> None:
            """The row is already in the file (and so in the live transcript): the live readers (tips engine,
            transcript pane) change it in place, keyed by the line's seq. Written under the writer's lock, so the
            event is always before the end-of-call rewrite of the row."""
            try:
                with open(call_layout.sidecar_of(out, ".timing.jsonl"), "a", encoding="utf-8") as tf:
                    tf.write(json.dumps({"event": "translated", "seq": j["line"].seq, "t": j["t"], "ch": j["ch"],
                                         "translated_from": j["src"], "original": j["text"], "text": new},
                                        ensure_ascii=False) + "\n")
            except OSError as e:
                # the saved row is already queued for the translation: say that the live view will stay stale
                log(f"translate: live event for row {j['line'].seq} not written: {type(e).__name__}")

        writer.replace(j["line"], new, announce)   # closed, or a held line: no event, it goes out translated

    # PB-267 (recorder/src/language_offer.py): another language dominates the speech; Add or Switch in the tips window
    # comes as call_lang, and the lines heard in it since the mismatch are decoded again here (ASR worker only).
    lang_offer = LO.LanguageOffer(cfg) if LO is not None and cfg.get("language_offer", True) else None
    if LO is None:
        log("language offer: off (language_offer.py is not in the app folder yet)")

    def redo_decode(audio, lang: str) -> str:
        text = clean_text(whisper.decode(audio, lang, pcell[0], lang)[0], pwords[0])
        if not text or not norm(text) or is_credit(text) or stop_kind(text):
            return ""           # nothing real, or a Whisper stop-phrase: the old row stays
        return apply_dictionary(text, DICT_RULES)

    def redo_write(line: Line, text: str, lang: str) -> None:
        """The row gets the new text and language tag; live readers change it in place (a "translated" event with
        redo), and its seconds move to the new language in the call totals (PB-72)."""
        was, secs = getattr(line, "credit", (None, 0.0))
        orig, line.redone = line.text, True
        text = " ".join(text.split())

        def announce(_row: str) -> None:
            if secs > 0 and was != lang:
                lang_share.uncount(was, secs)
                lang_share.count(lang, secs)
            line.credit = (lang, secs)
            try:
                with open(call_layout.sidecar_of(out, ".timing.jsonl"), "a", encoding="utf-8") as tf:
                    tf.write(json.dumps({"event": "translated", "redo": True, "lang": lang, "seq": line.seq,
                                         "t": hhmmss(line.t), "ch": line.channel, "translated_from": None,
                                         "original": orig, "text": text}, ensure_ascii=False) + "\n")
            except OSError as e:
                log(f"language offer: live event for row {line.seq} not written: {type(e).__name__}")

        writer.replace(line, text, announce, lang=lang, credit=(lang, secs))

    def redo_idle() -> None:
        """PB-267: one line decoded again, only when no live segment waits (W3: the live transcript comes first)."""
        if lang_offer is not None and segq.empty() and not behind.flag.is_set():
            try:
                if lang_offer.redo_next(redo_decode, redo_write) and not lang_offer.pending():
                    log("language offer: the lines heard since the mismatch are transcribed again")
            except Exception as e:  # noqa: BLE001
                log(f"language offer: redo failed ({type(e).__name__})")

    def publish_row(line: Line) -> None:
        """The writer is about to append this row: publish its seq. Readers pair rows with seq by this event (time,
        channel, text), not by the timing entries, which also exist for mic lines the writer drops as echo."""
        with open(call_layout.sidecar_of(out, ".timing.jsonl"), "a", encoding="utf-8") as tf:
            again = retimed_record(line)            # PB-442: a mic line cut after its timing record was written
            if again is not None:
                tf.write(json.dumps(again, ensure_ascii=False) + "\n")
            tf.write(json.dumps({"event": "row", "seq": line.seq, "t": hhmmss(line.t), "ch": line.channel,
                                 "text": line.text}, ensure_ascii=False) + "\n")

    writer.on_row = publish_row if resume is None else resumed_rows(publish_row, call_layout.sidecar_of(out, ".named.md"))
    line_seq = itertools.count((resume or {}).get("last_seq", 0) + 1)   # PB-130: part 2 seqs follow part 1's
    tr_worker = None
    translator = None
    behind = ASR.Behind()      # PB-271: far behind, secondary work waits (ASR.BEHIND, rules/asr.yaml > backlog)
    if sem_live is not None:
        sem_live.behind = behind.flag.is_set   # PB-340: line embedding waits too (was always lambda: False)
    if cfg.get("translate", True):
        translator = TR.Translator(cfg, translation_ok, log=log)
        tr_worker = TR.TranslateWorker(translator.translate, apply_translation, translation_ok,
                                       maxlen=int(cfg.get("translate_queue", 16)), log=log, hold=behind.flag.is_set)
        tr_worker.start()

    asr_empty = collections.Counter()

    asr_meter = {"audio_s": 0.0, "decode_s": 0.0, "parts": 1}    # parts: phrases in the chunk being decoded
    host_load = HostLoad()                                       # PB-378: no stored speed from a loaded computer
    live_lock = threading.Lock()

    def voices_go_live() -> None:
        """PB-378: the voices are live again. The live worker gets a one-thread voice model (the after-call one may use
        more cores, which would compete with decoding), then the held lines are tagged in order, one at a time, only
        while no segment waits for the speech model."""
        for _ in range(600):                       # the voice model may still be loading
            if spk["ready"] or status.get("speakers") == "off" or voices.deadline is not None:
                break
            time.sleep(0.5)
        if not spk["ready"] or spk["embed"] is None or tracker is None:
            return
        with live_lock:
            if spk["worker"] is None:
                embed = spk["embed"]
                if int(spk.get("threads") or 1) > 1:
                    emb1, reason = load_embedder(cfg, 1)
                    if emb1 is None:
                        log(f"speakers: live voice model not loaded ({reason}), voices are named after the call")
                        return
                    embed = emb1.embed
                spk["embed_live"] = embed
                w = EmbedWorker(embed, int(cfg.get("speaker_queue") or 8))
                w.start()
                spk["worker"] = w
        voices.start_catch_up(spk.get("embed_live") or spk["embed"], tracker,
                              lambda: segq.qsize() == 0 and inflight.seg is None and not behind.flag.is_set())

    def voices_changed(deferred: bool) -> None:
        if not deferred:
            threading.Thread(target=voices_go_live, daemon=True).start()
        elif tracker is not None:
            tracker.publish()                      # the roster for "Who said this?" while the voices wait

    voices.on_change = voices_changed

    def process(seg: Segment) -> None:
        job = None
        voiced = seg.speech_s >= float(cfg.get("speaker_min_s", 1.0))
        if seg.channel == "them" and spk["worker"] is not None and voiced and not voices.deferred \
                and not voices.pending():           # PB-378: behind held lines this one waits its turn
            job = spk["worker"].submit(seg.audio)   # runs in parallel with the ASR below
        maybe_glossary()
        t_asr0 = time.time()
        res = asr_segment(whisper, seg, cfg, lang_share, last_lang, pcell[0], pwords[0])
        t_asr1 = time.time()
        # PB-263: this call's measured speed (seconds only, no text); a merged chunk counts per phrase it holds
        meter_add(asr_meter, getattr(seg, "phrases_s", seg.duration), t_asr1 - t_asr0, asr_meter["parts"])
        voices.check(asr_meter)                         # PB-355: this call's own speed (PB-378: a sliding window)
        host_load.sample()                              # PB-378: was the computer busy with other programs?
        if res is None:
            # PB-245: a segment that left no line is counted per channel (no text), so "the other side was heard but
            # nothing was written" shows in the log; the first one and every 10th are logged
            asr_empty[seg.channel] += 1
            if asr_empty[seg.channel] % 10 == 1:
                log(f"asr {seg.channel}: {asr_empty[seg.channel]} segment(s) so far left no line "
                    f"(last {seg.speech_s:.1f} s of speech, {t_asr1 - t_asr0:.1f} s to decode)")
            return
        text, lang, translated_from = res
        low_conf = bool(getattr(res, "low_conf", False))
        text = apply_dictionary(text, DICT_RULES)          # 0.10.0: the PM's dictionary, before anything sees the line
        last_lang[seg.channel] = lang
        sid = None
        late_job = None
        if seg.channel == "them" and tracker is not None and spk["ready"]:
            try:
                wait_s = float(cfg.get("speaker_wait_s", 0) or 0)
                # PB-355: tagged after End call, in this order; PB-378: or during the call by the catch-up, while
                # held lines wait or the live worker is not there yet
                if job is None and (voices.deferred or voices.pending() or spk["worker"] is None):
                    voices.hold(hhmmss(seg.t_start), seg.t_start, seg.t_end, seg.audio if voiced else None,
                                seg.duration, text)
                elif job is not None and not job.done.is_set() and wait_s <= 0:
                    late_job = job          # do not hold the line: tag it when the embedding is ready
                else:
                    emb = job.wait(wait_s) if job else None
                    sid = tracker.observe(hhmmss(seg.t_start), seg.t_start, seg.t_end, emb, seg.duration, text)
            except Exception as e:  # noqa: BLE001
                log(f"speakers: {e!r}")
        line_obj = Line(seg.channel, seg.t_start, lang, text, sid=sid, translated_from=translated_from,
                        seq=next(line_seq), credit=getattr(res, "credit", (None, 0.0)), end=speech_end(seg, cfg))
        writer.add(line_obj)
        if lang_offer is not None:          # PB-267: is another language dominating? (codes and seconds only)
            try:
                o = lang_offer.observe(seg, line_obj, res, cfg, PERF.detector(getattr(whisper, "detector", None)), behind.flag.is_set())
                lang_offer.publish(status)
                if o:
                    log(f"language offer: {o['lang']} heard {o['heard_s']:.0f} s in a {'+'.join(cfg['langs'])} call")
            except Exception as e:  # noqa: BLE001
                log(f"language offer: {type(e).__name__}")
        if tr_worker is not None and needs_translation(text, lang, translated_from, low_conf):
            tr_worker.submit({"text": text, "src": translated_from, "dst": lang, "line": line_obj,
                              "t": hhmmss(seg.t_start), "ch": seg.channel})
        if sid:
            try:
                tracker.after_line(sid)
            except Exception as e:  # noqa: BLE001
                log(f"speakers: {e!r}")
        if late_job is not None:
            def _tag_late(j=late_job, t_hms=hhmmss(seg.t_start), t0=seg.t_start, t1=seg.t_end,
                          dur=seg.duration, txt=text):
                try:
                    emb = j.wait(10.0)
                    s_late = tracker.observe_late(t_hms, t0, t1, emb, dur, txt)
                    if s_late:
                        tracker.after_line(s_late)
                except Exception as e:  # noqa: BLE001
                    log(f"speakers: late tag {e!r}")
            threading.Thread(target=_tag_late, daemon=True).start()
        with recent_lock:
            recent.append((seg.t_start, seg.channel, text))
            while recent and seg.t_start - recent[0][0] > 120:
                recent.pop(0)
        paused = flags["tips_paused"] or flags.get("tips_off", False)     # 0.8.5: Tips off or a Transcript call
        MEETING["call_type"] = status.get("call_type") or "auto"
        MEETING["audience"] = status.get("audience") or "auto"
        q = None
        if seg.channel == "them":
            # Instant "❓" item in the window; the skill's tip for the question replaces it later.
            # While tips are paused nothing automatic is shown (v37 A); the status still tracks it.
            q = question_item(text, hhmmss(seg.t_start), hhmmss(now()), cfg.get("name_aliases") or [])
            if q:
                if not paused:
                    _append_json(tips_file, q)
                status["last_question"] = {"t": q["t"], "text": text[:200]}
        if sem_live is not None:
            sem_live.submit(line_obj, q is not None)      # O(1); embedding happens in its own thread
        try:
            sheet_live.note_line(line_obj)       # 0.10.0: a sheet question the PM asked is ticked, its card never shows
        except Exception as e:  # noqa: BLE001
            log(f"sheet: {e!r}")
        try:
            if not paused:
                cards.check(line_obj)
                facts.check(line_obj)
                slides.check(line_obj)
            outline.check(line_obj, paused)
        except Exception as e:  # noqa: BLE001
            log(f"cards: {e!r}")
        # Talk meter and transcription lag (shown in the tips window footer).
        talk[seg.channel] += seg.duration
        if seg.channel == "me" and talk["last_ch"] == "me" and seg.t_start - talk["mono_end"] < 6:
            talk["mono"] += seg.duration
        elif seg.channel == "me":
            talk["mono"] = seg.duration
        talk["last_ch"], talk["mono_end"] = seg.channel, seg.t_end
        if seg.t_end > standby.get("flushed_to", 0.0):     # PB-268: standby speech is old by design, not a lag
            talk["lags"] = (talk["lags"] + [t_asr1 - seg.t_end])[-5:]
        # Timing sidecar (latency analysis): where time goes between speech and the line.
        try:
            with open(call_layout.sidecar_of(out, ".timing.jsonl"), "a", encoding="utf-8") as tf:
                tf.write(json.dumps(timing_record(line_obj, {   # PB-442: the time of the line, a cut one's own words
                    "lang": lang, "dur": round(seg.duration, 1),
                    "seg_end": dt.datetime.fromtimestamp(seg.t_end).strftime("%H:%M:%S.%f")[:-3],
                    "queued_s": round(t_asr0 - seg.t_end, 2),
                    "asr_s": round(t_asr1 - t_asr0, 2),
                    "written": dt.datetime.fromtimestamp(t_asr1).strftime("%H:%M:%S.%f")[:-3],
                    "chars": len(line_obj.text), "seq": line_obj.seq,
                    # PB-30: set only when the line was written in another language than spoken (UI: "translated from")
                    **({"translated_from": translated_from} if translated_from else {})}), ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001
            pass

    # Standby (2026-10-22): the window opens before the call; nothing is transcribed or written until
    # the PM presses Start (window button, control/go) or the other side speaks for standby_auto_s.
    # PB-268: on a meeting (calendar event or link, or a meeting app running) the PM's own speech starts it too.
    # (standby_begin ran before the model loaded: control/go written since then is this call's Start.)

    def go_live(why: str) -> None:
        if not standby["on"]:
            return
        standby["on"] = False
        status.pop("standby_heard_s", None)
        status.pop("standby_me_s", None)
        status.update(state="recording", standby=False)
        writer.marker(L("дзвінок почався", "call started"))
        nb = collections.Counter(sg.channel for sg in standby["buf"])
        log(f"standby -> recording: {why}; transcribing {nb.get('them', 0)} call and {nb.get('me', 0)} mic segments "
            f"heard before the start, {standby_heard_s(standby, now()):.1f} s of the call's speech counted")
        # The speech that started the call (last 120 s of both channels, PB-268) is transcribed, not lost.
        standby["flushed_to"] = max((sg.t_end for sg in standby["buf"]), default=0.0)
        for sg in standby["buf"]:
            segq.put(sg)
        standby["buf"] = []
        put_status()

    def standby_seg(seg: Segment) -> None:
        auto_s = float(cfg.get("standby_auto_s", 5))
        t = now()
        start = standby_observe(standby, seg, t, auto_s)     # the PM's voice starts it only on a meeting (PB-268)
        if seg.channel == "them":
            heard = standby_heard_s(standby, t)
            status["standby_heard_s"] = round(heard, 1)
            log(f"standby: the call side spoke {seg.speech_s:.1f} s, {heard:.1f} of {auto_s:g} s heard so far")
            if start:
                go_live("the other side is speaking")
            return
        mine = standby_me_s(standby, t)
        status["standby_me_s"] = round(mine, 1)      # the window asks "start recording?" at STANDBY_ME_ASK_S
        log(f"standby: the mic spoke {seg.speech_s:.1f} s, {mine:.1f} s in the last {STANDBY_KEEP_S:g} s"
            f"{'' if standby.get('pm_starts') else ' (not a meeting: the PM alone does not start it)'}")
        if start:
            go_live("you are speaking on a meeting")

    def handle(seg: Segment) -> None:
        if standby["on"]:
            standby_seg(seg)
        else:
            process(seg)

    inflight = TailInflight()       # PB-262: the segment in hand at End call is spooled too
    backlog = ASR.Backlog(cfg)      # PB-263: longer chunks while segments wait

    def behind_note(ev: str | None) -> None:
        """PB-271: the 'behind' flag (ASR.BEHIND) changed; secondary work reads it."""
        if ev == "on":
            log(f"transcription behind ({segq.qsize()} segments waiting): live translation pauses until it catches up "
                "(behind flag set)")
        elif ev == "off":
            log(f"transcription caught up ({segq.qsize()} segments waiting): live translation resumes (behind flag clear)")
        line = embed_wait_line(ev, sem_live is not None)
        if line:
            log(line)

    def worker() -> None:
        while not flushed.is_set():
            try:
                seg = segq.get(timeout=0.5)
            except queue.Empty:
                behind_note(behind.observe(0))          # PB-271: a merge emptied the queue: the flag goes off here too
                redo_idle()                             # PB-267: lines to decode again in a language just allowed
                continue
            extra = 0
            behind_note(behind.observe(segq.qsize()))   # PB-271: counts only, never text
            if not standby["on"]:
                seg, extra = next_segment(seg, segq, backlog)
            asr_meter["parts"] = extra + 1
            inflight.take(seg)
            try:
                handle(seg)
            except Exception as e:  # noqa: BLE001
                log(f"transcribe error: {e!r}")
            finally:
                inflight.finish()
                for _ in range(extra + 1):
                    segq.task_done()

    wt = threading.Thread(target=worker, daemon=True)
    wt.start()
    status["state"] = "standby" if standby["on"] else "recording"
    status["standby"] = standby["on"]
    log(("standby: waiting for the call (Start in the window, control/go, the other side speaking"
         f"{', or you speaking on this meeting' if standby.get('pm_starts') else ''}). "
         if standby["on"] else "recording. ") + "Stop: Ctrl+C here, or the skill writes control/stop")

    # Settings chosen in the tips window after a fast start (⚙︎): the window appends them to
    # the inbox; language and mic are applied here at once, type and role are for the skill.
    # 0.8.5 (owner): "uk" and "en" from the window mean that language only, like at the start of a call (picking
    # Ukrainian mid-call let English in: "I'll hold that.", Polish lines); "mix" is Ukrainian with English.
    LANG_SETS = {"uk": ("uk", [], ["uk"]), "en": ("en", [], ["en"]),
                 "mix": ("uk", ["uk", "en"], ["uk", "en"])}
    inbox_pos = [resume["inbox_from"] if resume else 0]     # PB-130: a continued part never replays part 1's commands

    def speaker_status() -> None:
        if tracker is None:
            return
        f = tracker.status_fields()
        last = segs["them"].last_speech_at
        if f["speaker_now"] and (last is None or now() - last > 6):
            f["speaker_now"] = None        # 6 s of system silence: nobody is speaking
        status.update(f)

    def apply_window_settings() -> None:
        lines, inbox_pos[0] = read_inbox(inbox_file, inbox_pos[0])
        if not lines:
            return
        changed = False
        for raw in lines:
            try:
                d = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(d, dict):
                continue
            if d.get("kind") != "setting":
                if _s(d.get("text")).lower() == "sos":
                    sos_now()
                continue
            key, val = d.get("key"), d.get("value")
            if key in ("line_delete", "line_undelete", "line_who"):
                # 2026-10-27 (owner): delete a line or give it to another speaker from the transcript pane.
                # "HH:MM:SS|first words" (delete) or "HH:MM:SS|first words|Name" (who); applied after the stop,
                # so readers that follow the file by offset are never disturbed during the call.
                parts = _s(val).split("|")
                if len(parts) >= 2 and re.fullmatch(r"\d\d:\d\d:\d\d", parts[0]):
                    k = (parts[0], parts[1][:40])
                    if key == "line_delete":
                        LINE_EDITS["del"].add(k)
                    elif key == "line_undelete":
                        LINE_EDITS["del"].discard(k)
                    elif len(parts) >= 3 and parts[-1].strip():
                        LINE_EDITS["who"][k] = parts[-1].strip()[:60]
                    log(f"transcript edit: {key} at {parts[0]}")
                continue
            if key == "go":
                go_live("Start pressed in the window")
                continue
            if key in ("slide", "slide_move", "slide_add30"):
                # 0.8.5 (rules/presentation.yaml > slide_sync): the current slide from the window or the deck app,
                # the answer to "Move to slide N?", +30 s for a slide.
                v = _s(val)
                if key == "slide":
                    n, _, src = v.partition("|")
                    if n.strip().isdigit():
                        outline.set_slide(int(n), src.strip() or "manual", flags["tips_paused"])
                elif key == "slide_move":
                    outline.answer_move(v, flags["tips_paused"])
                elif v.strip().isdigit():
                    outline.add30(int(v))
                continue
            if key == "lang_offer":
                # PB-267: the window's answer to "Sounds like ...": add|uk, switch|uk, not_now|uk (the switch is call_lang)
                ans = LO.parse_answer(val) if lang_offer is not None else None
                if ans:
                    lang_offer.answer(*ans)
                    lang_offer.publish(status)
                    changed = True
                    log(f"language offer: {ans[0]} {ans[1]}")
                continue
            if key == "call_lang" and isinstance(val, str) and val not in LANG_SETS and re.fullmatch(r"[a-z]{2,3}(\+[a-z]{2,3}){0,4}", val):
                # 2026-10-27: any Whisper language or a set of them ("es", "de+en"); the first is the main one.
                codes = val.split("+")
                LANG_SETS[val] = (codes[0], list(codes), list(codes))
            if key == "call_lang" and val in LANG_SETS:
                me, me_langs, langs = LANG_SETS[val]
                cfg.update(me_lang=me, me_langs=me_langs, langs=langs)
                whisper.langs = list(langs)
                lang_share.reset(langs)             # PB-30: the share of spoken languages starts again
                last_lang["me"], last_lang["them"] = me, langs[0]
                status.update(call_lang=val, me_lang=me, me_langs=me_langs, langs=langs)
                newp = cfg.get("prompt_" + val) or (None if val == "en" else cfg.get("prompt"))
                pwords[0] = set(re.findall(r"\w+", (newp or "").lower()))
                pcell[0] = call_terms.switch(newp)      # 0.9.7, PB-255: the call's terms follow the language
                writer.marker(L("мова: ", "language: ") + '+'.join(langs))
                log(f"languages switched in the tips window: me={me} allowed={'+'.join(langs)}")
                if lang_offer is not None:      # PB-267: the lines heard in a language now allowed are done again
                    n_redo = lang_offer.on_switch(list(langs))
                    lang_offer.publish(status)
                    if n_redo:
                        log(f"language offer: {n_redo} line(s) heard since the mismatch to transcribe again")
            elif key == "mic_device" and (val in ("default", "builtin") or (val.startswith("uid:") and len(val) > 4)):
                caps[0].switch_device(val)
                cfg["mic_device"] = val
                status["mic_device"] = val
                if val.startswith("uid:"):
                    nm = next((i.get("name") for i in MIC_INPUTS[0] if "uid:" + str(i.get("uid")) == val), val[4:])
                    writer.marker(L("мікрофон: ", "microphone: ") + str(nm))
                else:
                    writer.marker(L("мікрофон: ", "microphone: ") + (L(*builtin_mic_word()) if val == "builtin" else L("за замовчуванням", "system default")))
            elif key == "call_type":
                # Shown back in the window; the skill reads it as @@SET. Legacy values are mapped.
                ct, au = normalize_meeting(val, status.get("audience"))
                if (ct == "transcript") != (status.get("call_type") == "transcript"):
                    # rules/meeting.yaml > call_type.transcript: the type switches tips off, another type back on
                    flags["tips_off"] = ct == "transcript"
                    status["tips"] = "off" if ct == "transcript" else "on"
                status.update(call_type=ct, audience=au)
            elif key == "audience":
                status["audience"] = normalize_meeting(status.get("call_type"), val)[1]
            elif key == "proactive":
                status["proactive"] = normalize_proactive(val)
            elif key == "hiring_role":
                status[key] = normalize_hiring_role(val)
            elif key == "comment_rate_seconds":
                status[key] = val
            elif key == "ui_lang":
                if _s(val).lower() in ("en", "uk"):
                    status["ui_lang"] = _s(val).lower()     # echoed for the skill and a reopened window
                    changed = True
            elif key == "tips":
                # 0.8.5 (owner): Tips on/off in Call settings; the transcript, summary and follow-up go on
                flags["tips_off"] = _s(val).lower() in ("off", "false", "0", "no")
                status["tips"] = "off" if flags["tips_off"] else "on"
            elif key == "tips_paused":
                on = _s(val).lower() in ("on", "true", "1", "yes")
                flags["tips_paused"] = on
                status["tips_paused"] = "on" if on else "off"
                if tracker is not None:
                    tracker.set_paused(on)
                # 2026-10-27 (owner): Pause stops the transcript too, for both sides, until Resume.
                if on != segs["them"].paused:
                    for sg in segs.values():
                        sg.set_paused(on)
                    writer.marker(L("пауза: запис тексту і підказки зупинено", "paused: transcript and tips stopped") if on else L("продовжено після паузи", "resumed after the pause"))
                log("tips and transcript paused in the window" if on else "tips and transcript resumed")
                changed = True
            elif key == "semantic":
                # Window switch "Local AI (Ollama)": off stops every embedding call at once.
                on = _s(val).lower() in ("on", "true", "1", "yes")
                status["semantic_switch"] = "on" if on else "off"
                if sem_live is not None:
                    sem_live.set_enabled(on)
                    status.update(sem_live.status_fields())
                else:
                    log(f"semantic: switch {'on' if on else 'off'} in the window, but unavailable: {status.get('semantic_reason')}")
                changed = True
            elif key == "tip_feedback":
                if sem_live is not None:
                    sem_live.note_feedback(val)
            elif key in ("speaker_name", "speaker_merge", "speaker_fix", "speaker_skip", "speaker_side"):
                if tracker is not None and tracker.apply_setting(key, val):
                    log(f"speakers: {key}={val}")
                    changed = True
        if changed:
            speaker_status()
            put_status()     # echo at once (speakers_rev, tips_paused)

    def sos_now() -> None:
        """The red HELP NOW button: show up to 2 matching facts / cards (no LLM). With the semantic
        layer on, picks follow the live topic and up to 2 project index snippets are added; this runs
        in a short-lived thread so the main loop never waits for an embedding."""
        threading.Thread(target=_sos, daemon=True).start()

    sos_lock = threading.Lock()

    def _sos() -> None:
        try:
            with recent_lock:
                last = recent[-1][0] if recent else now()
                texts = [x[2] for x in recent if last - x[0] <= 90]
            sem = None
            if sem_live is not None:
                with sos_lock:
                    sem = sem_live.sos_context(texts, sem_index)
            items = sos_pick(texts, list(facts.facts), cards.snapshot(), sem=sem)
            t = hhmmss(last) if recent else hhmmss(now())
            for it in items:
                it.setdefault("t", hhmmss(now()))
                it.update(src=t, at=hhmmss(now()), sos=True)
                _append_json(tips_file, it)
                if sem_live is not None and it.get("sem") is not None:
                    g = str(it.get("gist") or "")
                    sem_live.add_hit("sos", str(it.get("card") or it.get("doc") or g), it["sem"], g, it["t"],
                                     f"{it.get('card') or ''}|{it['t']}|{g[:60]}")
            log(f"sos: {len(items)} item(s) shown" + (" (semantic)" if sem else ""))
        except Exception as e:  # noqa: BLE001
            log(f"sos: {e!r}")

    # PB-339: no index_loop any more. The call reads the index it finds (SOS snippets, search requests); the files
    # changed before or during the call are indexed by the app's `lt index` once the call ends.
    if sem_index is not None:
        f_n, c_n = sem_index.counts()
        status.update(index_files=f_n, index_chunks=c_n)

    search_dir = CONTROL / "search"
    search_out = STATE / "search"

    def search_requests() -> None:
        """`lt search` from a machine that cannot reach Ollama (the Cowork VM) asks the recorder:
        control/search/<id>.json {"q", "k"} -> state/search/<id>.json {"hits": [...]} or {"error"}."""
        try:
            reqs = sorted(search_dir.glob("*.json"))
        except OSError:
            return
        for rp in reqs[:4]:
            try:
                req = json.loads(rp.read_text(encoding="utf-8"))
                rp.unlink()
            except Exception:  # noqa: BLE001
                try:
                    rp.unlink()
                except OSError:
                    pass
                continue

            def answer(req=req, rid=rp.stem):
                res: dict = {"id": rid}
                try:
                    if sem_live is None or sem_live.state != "on":
                        raise SEM.SemanticError((sem_live.reason if sem_live else status.get("semantic_reason")) or "semantic off")
                    reader = SEM.ProjectIndex(cfg["project_dir"], sem_index.extras, sem_live.client)
                    res["hits"] = reader.search(str(req.get("q") or ""), int(req.get("k") or 5), timeout=10)
                    res["root"] = str(reader.root)
                except Exception as e:  # noqa: BLE001
                    res["error"] = getattr(e, "reason", None) or repr(e)
                search_out.mkdir(parents=True, exist_ok=True)
                write_json_atomic(search_out / f"{rid}.json", res)
            threading.Thread(target=answer, daemon=True).start()

    last_status = 0.0
    heard_at = {"me": now(), "them": now()}     # 0.8.5 (rules/recording.yaml): when each side last had sound
    mic_since = now()                            # PB-293: the mic's digital zeros count from here, across restarts
    # D10 (Windows): the shell writes state/mic-holders.json every 2 s; the PB-269 rule decides here (the Mac app
    # writes no such file and keeps its own MeetingEndWatch, so this stays out there)
    meet = MEND.Watch(STATE, CONTROL, log) if MEND is not None else None
    if meet is not None:
        meet.clear()
    meet_t = 0.0
    tap_fix = {"done": False, "checked": 0.0, "live_since": 0.0, "reported_at": 0.0, "zero_ep": None}    # 0.8.7: tap_recovery, once per call
    mlx_mem = MlxMemoryLog()                    # PB-463: numbers only, from this thread (never the speech thread)
    while not stop_ev.is_set():
        time.sleep(0.5)
        writer.tick()
        try:
            apply_window_settings()
        except Exception as e:  # noqa: BLE001
            log(f"window settings: {e!r}")
        if sem_index is not None and search_dir.is_dir():
            search_requests()
        if int(now() * 2) % 4 == 0:      # every ~2 s: pick up a new or changed fact book / outline
            try:
                sheet_live.refresh()             # 0.10.0 (Meeting Sheet, phase 7): before the files that merge it
                if not (flags["tips_paused"] or flags.get("tips_off", False)):
                    sheet_live.tick(now(), cards.emit_direct)
            except Exception as e:  # noqa: BLE001
                log(f"sheet: {e!r}")
            try:
                facts.refresh()
                outline.refresh()
                slides.refresh()
                outline.tick(now())
            except Exception as e:  # noqa: BLE001   (refresh never raises; belt and braces)
                log(f"prep refresh: {e!r}")
        perf_msg = PERF.tick(time.monotonic())      # PB-344: the speech model's minute, numbers only
        if perf_msg:
            log(perf_msg)
        mem_msg = mlx_mem.tick(time.monotonic())
        if mem_msg:
            log(mem_msg)
        if stop_file.exists():
            if meet is not None and meet.active:
                log(meet.manual_end_note())
            stop_ev.set()
        if meet is not None and now() - meet_t >= MEND.STEP:
            meet_t = now()
            try:
                m_act, m_ask = meet.tick(status.get("call_silent_s"), now(), time.time())
            except Exception as e:  # noqa: BLE001   (a broken watch never ends a call)
                log(f"meeting end: {e!r}")
                m_act, m_ask = None, None
            if m_ask:
                status["meeting_end"] = m_ask
            else:
                status.pop("meeting_end", None)
            if m_act == "stop":
                status["end_reason"] = "meeting_end"
                writer.marker(L("мітинг закінчився, дзвінок зупинено", "the meeting ended, the call stopped"))
                stop_ev.set()
        go_file = CONTROL / "go"
        if go_file.exists():
            try:
                go_file.unlink()
            except OSError:
                pass
            go_live("control/go")
        if standby["on"] and "standby_me_s" in status:     # PB-268: the ask goes away once the PM's speech is old
            status["standby_me_s"] = round(standby_me_s(standby, now()), 1)
        # Mic watchdog (2026-10-21: the mic stream froze 3 min after an unmute, audiocap logged
        # nothing, status kept saying "ok" from a stale peak, the PM's update was lost).
        # audiocap always sends audio for the mic, silence included, so no chunks = stalled;
        # chunks of exact zeros for > mic_zero_s while not muted are a stall too.
        mic_cap = caps[0]
        action, mic_silent_s, mic_zero_s = mic_watchdog(
            now_t=now(), alive=mic_cap.proc is not None and mic_cap.proc.poll() is None,
            switching=mic_cap.switching, stalled=mic_cap.stalled, muted=segs["me"].muted,
            started_at=mic_cap.started_at, last_feed=segs["me"].last_feed,
            last_nonzero=segs["me"].last_nonzero, unmuted_at=segs["me"].unmuted_at,
            last_restart=mic_cap.last_stall_restart, streak=mic_cap.stall_streak, fed_s=mic_cap.fed_s,
            device=mic_cap.device, auto_switched=mic_cap.auto_switched,
            stall_s=float(cfg.get("mic_stall_s", 12)), zero_s=float(cfg.get("mic_zero_s", 10)))
        if action == "restart":
            # One transcript marker per stall episode (not one per restart).
            if mic_cap.stall_streak == 0:
                writer.marker(L("мікрофон завис, перезапускаю", "microphone froze, restarting it"))
            why = "no audio" if mic_silent_s > float(cfg.get("mic_stall_s", 12)) else "digital silence (all zeros)"
            mic_cap.restart_stalled(max(mic_silent_s, mic_zero_s), why)
        elif action == "switch_builtin":
            mic_cap.auto_switch_builtin(max(mic_silent_s, mic_zero_s))
            cfg["mic_device"] = "builtin"
            status.update(mic_device="builtin", mic_auto_switched=True)
            writer.marker(L(*switched_builtin_marker()))
        elif action == "recovered":
            writer.marker(L(f"мікрофон відновився після {mic_cap.stall_streak} перезапуск(ів)", f"microphone back after {mic_cap.stall_streak} restart(s)"))
            log(f"audiocap mic recovered after {mic_cap.stall_streak} stall restart(s)")
            mic_cap.stall_streak = 0
        # 0.8.7 (rules/recording.yaml > tap_recovery): the call side gets only zeros while the speakers play
        # (Zoom in Chrome after a break): rebuild the tap once; the output device is never touched.
        sys_cap = caps[1]
        out_q: dict = {}        # PB-245: one --output-running query per pass, shared by the rebuild and the report

        def out_running() -> bool:
            if "v" not in out_q:
                out_q["v"] = output_playing()
            return out_q["v"]
        if not tap_fix["done"] and now() - tap_fix["checked"] >= 10:
            live = not standby["on"] and sys_cap.proc is not None and sys_cap.proc.poll() is None
            zero_since = max(segs["them"].last_nonzero or 0.0, sys_cap.started_at or now(), tap_fix["live_since"] or now())
            if not live:
                tap_fix["live_since"] = 0.0
            elif not tap_fix["live_since"]:
                tap_fix["live_since"] = now()
            elif tap_recovery(now_t=now(), live=live, zero_since=zero_since, output_playing=out_running,
                              done=tap_fix["done"], zero_s=float(cfg.get("tap_zero_s", 45))):
                tap_fix["done"] = True
                sys_cap.restart_stalled(now() - zero_since, "call audio all zeros while the output device plays: rebuilding the tap once")
            tap_fix["checked"] = now()
        # PB-245: the same zeros are reported in standby too (report only, the rebuild stays live-only): status.json
        # call_audio = "zeros" and call_zero_s, logged once per episode. "Output running" is not "sound playing" (a
        # call app holds the output open in a silent wait), so the window shows it only under the recording rules.
        if now() - tap_fix["reported_at"] >= 10:
            tap_fix["reported_at"] = now()
            alive = sys_cap.proc is not None and sys_cap.proc.poll() is None
            rep = call_audio_report(alive=alive, output_playing=out_running, last_nonzero=segs["them"].last_nonzero,
                                    started_at=sys_cap.started_at, now_t=now(), episode=tap_fix["zero_ep"],
                                    prev=status.get("call_audio", "ok"), zero_s=float(cfg.get("tap_zero_s", 45)))
            ca, z_since, tap_fix["zero_ep"] = rep["ca"], rep["z_since"], rep["episode"]
            if rep["log"] == "zeros":
                log(f"call audio: only exact zeros for {now() - z_since:.0f} s while the output device is running "
                    f"({'standby' if standby['on'] else 'recording'}): either nobody on the call has spoken yet or "
                    "the system audio tap does not get the call (audio route)")
            elif rep["log"] == "again":
                log("call audio: non-zero samples again")
            status["call_audio"] = ca
            status["call_zero_s"] = round(now() - z_since) if ca == "zeros" else 0
        muted = mute_file.exists()
        if muted != segs["me"].muted:
            # PB-104: the other side's talk counts from the mute; the warning cadence is per call
            mute_track.update(since=now() if muted else None, them0=talk["them"])
            segs["me"].set_muted(muted)
            writer.marker(L("мікрофон вимкнено", "microphone muted") if muted else L("мікрофон увімкнено", "microphone on"))
            log("mic muted in the tips window" if muted else "mic unmuted")
        reopen = CONTROL / "prompter"
        if reopen.exists():
            # Reopen the tips window (closed by accident): `touch control/prompter`,
            # or ask the skill ("відкрий суфлер"). The window reloads all tips so far.
            try:
                reopen.unlink()
            except OSError:
                pass
            launch_prompter(title, tips_file, inbox_file)
        if now() - last_status >= 2:
            last_status = now()
            errs = [c.error for c in caps if c.error]
            muted_s = now() - mute_track["since"] if mute_track["since"] is not None else 0.0
            them_s = talk["them"] - mute_track["them0"] if mute_track["since"] is not None else 0.0
            if muted_warning(muted=segs["me"].muted, them_talk_s=them_s, now_t=now(), last_warn=mute_track["warned"],
                             talk_s=float(cfg.get("muted_warn_talk_s", 60)), repeat_s=float(cfg.get("muted_warn_repeat_s", 300))):
                mute_track["warned"] = now()
                mute_track["n"] += 1
                log(f"mic muted for {round(muted_s)} s while the other side talked {round(them_s)} s: warning {mute_track['n']}")
            status.update(mic_muted_s=round(muted_s), muted_them_s=round(them_s), mic_muted_warn=mute_track["n"])
            status.update(lines=writer.lines, queue=segq.qsize(), queue_s=queue_audio_s(segq),
                          errors=errs,
                          last_line_at=hhmmss(writer.last_line_at) if writer.last_line_at else None,
                          audio_lost_s={k: round(v.lost) for k, v in segs.items()},
                          mic=("muted" if segs["me"].muted else
                               "stalled" if mic_silent_s > 4 or mic_zero_s > float(cfg.get("mic_zero_s", 10)) else
                               "ok" if segs["me"].recent_peak() > 0.001 else "silent"),
                          mic_audio=mic_audio_state(now_t=now(), since=mic_since, last_nonzero=segs["me"].last_nonzero,
                                                    unmuted_at=segs["me"].unmuted_at, muted=segs["me"].muted,
                                                    blocked=caps[0].blocked,
                                                    zero_s=float(cfg.get("mic_zero_warn_s", 60))),
                          mic_stall_restarts=caps[0].stall_restarts, mic_stall_streak=caps[0].stall_streak,
                          mic_auto_switched=caps[0].auto_switched,
                          mic_inputs=MIC_INPUTS[0],
                          system_audio="ok" if segs["them"].recent_peak() > 0.0005 else "silent",
                          **audio_levels(segs, heard_at, now()),
                          listener_age_s=listener_age(),
                          noise_dropped={k: v.noise_dropped for k, v in segs.items()},
                          stop_phrases_dropped=dict(STOP_DROPPED),
                          echo_dropped=dict(ECHO_DROPPED),       # mic lines dropped as echo, by reason
                          talk_me_pct=(round(100 * talk["me"] / (talk["me"] + talk["them"]))
                                       if talk["me"] + talk["them"] > 30 else None),
                          monologue_s=(round(talk["mono"]) if talk["last_ch"] == "me"
                                       and now() - talk["mono_end"] < 8 else 0),
                          asr_lag_s=(round(sorted(talk["lags"])[len(talk["lags"]) // 2], 1)
                                     if talk["lags"] else None),
                          asr_longer_chunks=backlog.on,                       # PB-263
                          translate_off=bool(translator is not None and translator.unavailable),   # PB-337: one quiet note
                          **ASR.call_numbers(asr_meter, behind))              # PB-271: asr_rtf, queue_peak, asr_behind
            if spk["worker"] is not None:
                w = spk["worker"]
                status["speaker_embed"] = {"done": w.done_n, "dropped": w.dropped,
                                           "ms": round(sorted(w.ms)[len(w.ms) // 2]) if w.ms else None}
            status["speakers_after_call"] = voices.deferred       # PB-355: numbers only, the names come after End call
            if sem_live is not None:
                status.update(sem_live.status_fields())
            speaker_status()
            put_status()
            if segq.qsize() >= int(ASR.RULES["backlog"]["warn_at"]):      # PB-263: rules/asr.yaml > backlog
                log(f"warning: {segq.qsize()} segments waiting, transcription is behind")

    # PB-263: the next call's pick uses this call's measured speed; PB-378: without the warm-up decodes (when the call
    # had enough speech after it), and not when other programs loaded the computer
    record_call_speed(cfg, voices.steady if voices.steady["audio_s"] >= float(ASR.RULES["first_run"]["call_min_audio_s"])
                      else asr_meter, load=host_load)
    mem_msg = mlx_memory_line()                 # PB-463: the call's last memory line
    if mem_msg:
        log(mem_msg + " (call end)")
    log("stopping...")
    status["state"] = "stopping"
    put_status()
    for c in caps:
        c.terminate()
    cap_end = now() + 3                      # PB-262: one 3 s wait for both helpers, the saved signal comes after it
    for c in caps:
        c.join(timeout=max(0.1, cap_end - now()))
    for s in segs.values():
        s.flush()
    flushed.set()                            # the worker ends after the segment in hand
    # PB-262: the saved moment. The tail goes to the spool, the slot is freed, the app ends the call now; the rest of
    # this function runs in the background, never writes status.json again and yields to a live call.
    status["lines"] = writer.lines
    spool, tail_items = tail_begin(STATE, CONTROL, out, segq, inflight, status, put_status, cfg, os.getpid())
    slot["free"] = True
    voices.start(spk["embed"])               # PB-355: the choice is final; held lines get prints alongside the tail
    wt.join()                                # the segment in hand first, so the rows stay in order

    def tail_release() -> None:
        nonlocal whisper
        whisper = None
        release_whisper()

    def tail_reload() -> None:
        nonlocal whisper
        try:
            whisper = FakeWhisper(cfg) if args.fake_whisper else new_whisper(cfg)
        except Exception as e:  # noqa: BLE001
            log(f"tail: speech model reload failed ({e!r}), the rest waits for the next launch")
            tail_abort.set()

    tail_ok = TailRun(spool, handle, lambda: tail_other_live(STATE, os.getpid()), tail_release, tail_reload,
                      tail_abort).run(tail_items)
    if not tail_ok:
        writer.close("")
        spool.write(state="finishing", model=False, pid=0)
        log(f"tail: stopped, {len(spool.pending())} segment(s) kept for the next launch")
        return 0
    # the wrap-up below needs no speech model: a next call may load its own now
    tail_release()
    spool.write(model=False, pending=0)
    if tr_worker is not None:
        tr_worker.stop(float(cfg.get("translate_drain_s", 20.0)))    # the footer stays the last row
    if segs["me"].muted:
        # PB-104: a call that ends muted closes its muted span, so the transcript and the notes show where it ends
        writer.marker(L("мікрофон вимкнено до кінця дзвінка", "microphone muted until the end of the call"))
    writer.close(f"\n--- {L('кінець запису', 'end of recording')} {hhmmss(now())} ---\n")
    log(stop_summary())                      # PB-275: the call summary of the stop-phrase filter (counts only)
    log(echo_summary())
    call_end = now()                         # PB-72: one end time for both saves, the summary below can take a while
    save_call_languages(out, lang_share, call_end, prior_langs)  # PB-72: the measured languages, for the output language
    sheet_live.save_state(out)               # 0.10.0 (Meeting Sheet, phase 7): for the after-call check
    if spk["worker"] is not None:
        spk["worker"].stop()
    if sem_live is not None:
        sem_live.stop()
        status.update(sem_live.status_fields())
        try:
            sem_live.summary(out, tips_file)
        except Exception as e:  # noqa: BLE001
            log(f"semantic: summary failed ({e!r})")
    try:
        release_embed_server(cfg)            # PB-272: the call's last embedding is done, the server may go soon
    except Exception as e:  # noqa: BLE001
        log(f"semantic: release failed ({e!r})")
    try:
        dropped: list = []
        n_edits = apply_line_edits(out, dropped)
        if n_edits:
            log(f"transcript edits applied: {n_edits}")
            uncount_dropped(lang_share, lang_credits, dropped)
            save_call_languages(out, lang_share, call_end, prior_langs)  # PB-72: deleted lines no longer count
    except Exception as e:  # noqa: BLE001
        log(f"transcript edits failed ({e!r})")
    if tracker is not None and spk["ready"]:
        try:
            if voices.deferred or voices.pending() or voices.catcher is not None:
                voices.finish(tracker)       # PB-355: the held lines get their speakers before named.md (PB-378: also
                                             # the lines a call that went live again had not tagged yet)
        except Exception as e:  # noqa: BLE001
            log(f"speakers: after-call tagging failed ({e!r})")
        try:
            named = tracker.finalize(out, cfg["them_label"], keep=hand_names())   # PB-378: a name given by hand stays
            if named:
                status["named_file"] = str(named)
                log(f"speakers: {named.name} written")
            speaker_status()
            status["speaker_now"] = None
        except Exception as e:  # noqa: BLE001
            log(f"speakers: finalize failed ({e!r})")
    # PB-262: the slot files went at the saved moment (tail_begin); now they may be the next call's, so they stay.
    # The record says done: the app runs the notes after the call, the tips engine its wrap-up.
    spool.finish(lines=writer.lines)
    try:
        # PB-255: suggested "heard as" variants of this call's terms from the project's transcripts (this one too), for
        # the PM to accept in Settings > Transcription; only terms and counts are stored or logged, never a line. After
        # "done", so the notes never wait for it.
        hv_path = ROOT / HV.FILE
        rows = HV.mine(cfg["project_dir"], list(GLOSSARY) + pending, HV.known_variants(dict_entries, HV.load(hv_path)))
        HV.save(hv_path, project_key, rows)
        log(f"heard-as suggestions: {len(rows)} terms")
    except Exception as e:  # noqa: BLE001
        log(f"heard-as suggestions failed ({type(e).__name__})")
    log(f"done: {writer.lines} lines -> {out}")
    return 0


def cli() -> None:
    """The entry point. A sys.exit("...") or an uncaught error inside main() still exits the usual way (message, RC 1)."""
    exit_process(main())


if __name__ == "__main__":
    cli()
