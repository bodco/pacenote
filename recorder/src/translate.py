"""PB-30 (D56): translate a line that Whisper wrote in another language than the one spoken, off the live path.

The command and its folder come only from the app's own config.json, never from a call request (transcript text goes
there). The recorder writes the marked line at once (translated_from set). A worker thread then asks, in this order:
1. the app's local model (Ollama), when it is running and has the model;
2. the PM's configured AI route, through a small command in the tips engine (livetips_m0.translate_text, text only,
   never audio; the route settings, the auto-switch and the spend ledger are the engine's own).
The permission is per launch: the app sets LT_TRANSLATE_ROUTE=1 in the recorder's environment only for a call that may
use the AI; without it the command is ignored whatever config.json says, and only the local model is used.
PB-337: a model that Ollama says it does not have is asked about once per call (a new call, after an install, asks again);
a route that exits with an error logs the cause as a code from the engine (translate_text.CODES, no content); a route
that is only the model on this Mac (LT_AI_ROUTE=local) never runs the command, so the text cannot reach an API; when
no way answers for two lines in a row `unavailable` is set (the app shows one quiet note); any answer clears it.
No route, a timeout, a bad answer or an answer that only repeats the text or a part of it: the marked line stays as it is (the route and
a failure category are logged, never the text). A model that finds the text already in the target language answers
SAME: the line stays and no further route is asked. `submit()` never blocks; each request has a
deadline of its own; the queue is bounded (the oldest waiting line is dropped, so it stays marked).
"""
from __future__ import annotations

import collections
import json
import os
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Callable

# PB-381: every language (mirror of livetips_m0.call_language.NAMES, a test keeps them in step)
LANG_NAMES = {
    "af": "Afrikaans", "sq": "Albanian", "am": "Amharic", "ar": "Arabic", "hy": "Armenian", "as": "Assamese",
    "az": "Azerbaijani", "ba": "Bashkir", "eu": "Basque", "be": "Belarusian", "bn": "Bengali", "bs": "Bosnian",
    "br": "Breton", "bg": "Bulgarian", "my": "Burmese", "yue": "Cantonese", "ca": "Catalan", "zh": "Chinese",
    "hr": "Croatian", "cs": "Czech", "da": "Danish", "nl": "Dutch", "en": "English", "et": "Estonian", "fo":
    "Faroese", "fi": "Finnish", "fr": "French", "gl": "Galician", "ka": "Georgian", "de": "German", "el":
    "Greek", "gu": "Gujarati", "ht": "Haitian Creole", "ha": "Hausa", "haw": "Hawaiian", "he": "Hebrew", "hi":
    "Hindi", "hu": "Hungarian", "is": "Icelandic", "id": "Indonesian", "it": "Italian", "ja": "Japanese", "jw":
    "Javanese", "kn": "Kannada", "kk": "Kazakh", "km": "Khmer", "ko": "Korean", "lo": "Lao", "la": "Latin",
    "lv": "Latvian", "ln": "Lingala", "lt": "Lithuanian", "lb": "Luxembourgish", "mk": "Macedonian", "mg":
    "Malagasy", "ms": "Malay", "ml": "Malayalam", "mt": "Maltese", "mi": "Maori", "mr": "Marathi", "mn":
    "Mongolian", "ne": "Nepali", "no": "Norwegian", "nn": "Norwegian Nynorsk", "oc": "Occitan", "ps": "Pashto",
    "fa": "Persian", "pl": "Polish", "pt": "Portuguese", "pa": "Punjabi", "ro": "Romanian", "ru": "Russian",
    "sa": "Sanskrit", "sr": "Serbian", "sn": "Shona", "sd": "Sindhi", "si": "Sinhala", "sk": "Slovak", "sl":
    "Slovenian", "so": "Somali", "es": "Spanish", "su": "Sundanese", "sw": "Swahili", "sv": "Swedish", "tl":
    "Tagalog", "tg": "Tajik", "ta": "Tamil", "tt": "Tatar", "te": "Telugu", "th": "Thai", "bo": "Tibetan", "tr":
    "Turkish", "tk": "Turkmen", "uk": "Ukrainian", "ur": "Urdu", "uz": "Uzbek", "vi": "Vietnamese", "cy":
    "Welsh", "yi": "Yiddish", "yo": "Yoruba",
}
DEFAULT_LOCAL_MODEL = "gemma4:26b"      # rules/ai.yaml > local: the app's default local model


def prompt_for(src: str, dst: str) -> str:
    s = "the language it is in" if src == "und" else LANG_NAMES.get(src, src)
    d = LANG_NAMES.get(dst, dst)
    return (f"Translate the user's text from {s} to {d}. Keep names, numbers and product terms as they are. "
            f"Answer with the translation only, no quotes, no comments. If the text is already in {d}, answer exactly "
            f"{SAME}.")


SAME = "SAME"
ROUTE_CODES = ("not_allowed", "local_only", "route_not_usable", "request_failed", "empty_answer", "bad_input", "other")


def _key(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(text).casefold()) if c.isalnum())   # "café" = "cafe"


def unchanged(new: str, text: str) -> bool:
    """The answer only repeats the text: nothing was translated."""
    return _key(new) == _key(text)


def copied(new: str, text: str) -> bool:
    """The answer is only words of the text, in the same order: a part of it kept in the source language ("Bonne
    soirée" for "Passez une bonne soirée"), not a translation (review round 7)."""
    src = [k for k in map(_key, str(text).split()) if k]
    it = iter(src)
    out = [k for k in map(_key, str(new).split()) if k]
    return bool(out) and all(w in it for w in out)


def is_same(out: str) -> bool:
    """The model says the text is already in the target language: "SAME", also with a comment after it. Case matters:
    "Same" is a real one-word translation."""
    words = str(out).strip().strip("\"'").split()
    return bool(words) and words[0].strip(".,:;!\"'()") == SAME


def is_loopback(url: str) -> bool:
    try:
        return urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")
    except ValueError:
        return False


class _LoopbackOnly(urllib.request.HTTPRedirectHandler):
    """A redirect never takes the transcript text off this Mac."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_loopback(newurl):
            raise urllib.error.URLError("redirect to a remote host refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Translator:
    """text -> translation, or None when no route answers in time. `translate(text, src, dst)` is blocking and is
    only called from the worker thread."""

    def __init__(self, cfg: dict, accept: Callable[[str, str], bool] = lambda text, dst: True,
                 log: Callable[[str], None] = lambda m: None):
        self.log = log              # the route and a failure category only: never the text, stderr or a key
        self.accept = accept        # a local answer that fails it is not returned: the configured route is tried next
        self.timeout = float(cfg.get("translate_timeout_s", 15.0))
        self.url = str(cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
        self.model = str(cfg.get("translate_model") or os.environ.get("LT_LOCAL_MODEL") or DEFAULT_LOCAL_MODEL)
        # the command runs only when the app launched this recorder with the call's permission (LT_TRANSLATE_ROUTE=1);
        # config.json alone is never enough (a stale command from an earlier call), and no flag means local only
        self.cmd = [str(c) for c in (cfg.get("translate_cmd") or [])] if os.environ.get("LT_TRANSLATE_ROUTE") == "1" else []
        if os.environ.get("LT_AI_ROUTE", "").strip() == "local":
            self.cmd = []           # PB-337: local only is the model on this Mac, which was tried first; no API behind it
        self.cmd_dir = str(cfg.get("translate_dir") or "")
        # a model server that is not on this Mac gets transcript text only with the call's permission (the same flag)
        self.ollama_allowed = is_loopback(self.url) or os.environ.get("LT_TRANSLATE_ROUTE") == "1"
        # no proxy: one from the environment or the system settings would take the text off this Mac
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LoopbackOnly)
        self._up_until = 0.0
        self._up = False
        # PB-274 (battery mode): the power state at the call's start (transcriber.py sets cfg on_battery). On battery a
        # model that Ollama says it does not have is not asked for again during this call; the route still runs.
        self.on_battery = bool(cfg.get("on_battery"))
        self._missing = False
        self.unavailable = False    # PB-337: two lines in a row found no way that answers (one quiet note)
        self._nogo = 0

    def _ollama_up(self) -> bool:
        """Ollama answers and has the model; asked at most once a minute (a missing model: once a call, PB-337)."""
        if not self.ollama_allowed or self._missing:    # PB-337: a missing model is final for the call, on power too
            return False
        if time.monotonic() < self._up_until:
            return self._up
        try:
            with self._opener.open(self.url + "/api/tags", timeout=min(2.0, self.timeout)) as r:
                names = {m.get("name") for m in json.load(r).get("models", [])}
            self._up = self.model in names or f"{self.model}:latest" in names
            if not self._up:
                self.log("translate: local: model not found" + (", not asked again this call (battery)" if self.on_battery
                                                          else ", not asked again this call"))
                self._missing = True
        except Exception as e:  # noqa: BLE001
            self.log(f"translate: local: not reachable ({type(e).__name__})")
            self._up = False
        self._up_until = time.monotonic() + 60.0
        return self._up

    def _ollama(self, text: str, src: str, dst: str) -> str | None:
        body = {"model": self.model, "stream": False, "options": {"temperature": 0, "num_predict": 400},
                "messages": [{"role": "system", "content": prompt_for(src, dst)}, {"role": "user", "content": text}]}
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with self._opener.open(req, timeout=self.timeout) as r:
            return str(json.load(r).get("message", {}).get("content", "")).strip() or None

    def _route(self, text: str, src: str, dst: str) -> str | None:
        env = dict(os.environ)
        if self.cmd_dir:
            env["PYTHONPATH"] = self.cmd_dir + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        p = subprocess.run(self.cmd, input=json.dumps({"text": text, "src": src, "dst": dst}), capture_output=True,
                           text=True, timeout=self.timeout, env=env, cwd=self.cmd_dir or None, encoding="utf-8")
        if p.returncode != 0:
            code = ""
            try:
                code = str(json.loads(p.stdout.strip().splitlines()[-1]).get("error", ""))
            except Exception:  # noqa: BLE001
                pass            # an older engine prints no code
            raise RouteFailed(f"exit {p.returncode}" + (f" ({code})" if code in ROUTE_CODES else ""))
        return str(json.loads(p.stdout.strip().splitlines()[-1]).get("text", "")).strip() or None

    def _check(self, out: str | None, text: str, dst: str) -> str:
        """-> "ok", "same" (the model says the text is already in the target language) or why the answer is not used."""
        if not out:
            return "empty answer"
        if is_same(out):
            return "same"
        if unchanged(out, text):
            return "answer repeats the text"
        if copied(out, text):
            return "answer copies part of the text"
        if not self.accept(out, dst):
            return "answer not in the target language"
        return "ok"

    def _outcome(self, answered: bool) -> None:
        """PB-337: `answered` = some way gave an answer for this line (a rejected one or SAME too: the way works). Two
        lines in a row with no way at all set `unavailable` (one slow request is not a note); an answer clears it."""
        self._nogo = 0 if answered else self._nogo + 1
        self.unavailable = self._nogo >= 2

    def translate(self, text: str, src: str, dst: str) -> str | None:
        """Each way is tried once for a line: the local model, then the route. A failure of one goes on to the next
        allowed way (the route's own chain is the engine's, inside translate_text)."""
        answered = False
        if self._ollama_up():
            try:
                out = self._ollama(text, src, dst)
                answered = True
                why = self._check(out, text, dst)
                if why == "ok":
                    self._outcome(True)
                    return out
                if why == "same":
                    self.log(f"translate: local: already {dst}, kept")
                    self._outcome(True)
                    return None
                self.log(f"translate: local: {why}")
            except Exception as e:  # noqa: BLE001
                self.log(f"translate: local: {type(e).__name__}")
                self._up_until = time.monotonic() + 60.0
                self._up = False
        if self.cmd:
            try:
                out = self._route(text, src, dst)
            except Exception as e:  # noqa: BLE001
                self.log(f"translate: route: {e if isinstance(e, RouteFailed) else type(e).__name__}")
                self._outcome(answered)
                return None
            answered = True
            why = self._check(out, text, dst)
            if why == "ok":
                self._outcome(True)
                return out
            self.log(f"translate: route: {f'already {dst}, kept' if why == 'same' else why}")
        self._outcome(answered)     # no local model and no route (or only failures): the line stays marked
        return None


class RouteFailed(Exception):
    """The route command exited with an error (its stderr is not logged: it may hold the text)."""


class TranslateWorker(threading.Thread):
    """A bounded queue and one thread. `apply(job, new_text)` is called for every accepted translation; `accept(text,
    dst)` says whether a translation is good enough (it must not be Russian or in a wrong script)."""

    def __init__(self, translate: Callable[[str, str, str], "str | None"], apply: Callable[[dict, str], None],
                 accept: Callable[[str, str], bool], maxlen: int = 16, log: Callable[[str], None] = lambda m: None,
                 hold: Callable[[], bool] = lambda: False):
        super().__init__(daemon=True, name="translate")
        self.translate, self.apply, self.accept, self.log = translate, apply, accept, log
        # PB-271: true while transcription is far behind (asr_choice.BEHIND): queued lines wait, End call still drains
        self.hold = hold
        self.draining = False
        self.jobs: collections.deque = collections.deque()
        self.maxlen = maxlen
        self.cv = threading.Condition()
        self.busy = False
        self.stopping = False
        self.done = self.kept = 0

    def submit(self, job: dict) -> None:
        """O(1). `job` = {"text", "src", "dst", ...}. When the queue is full the oldest line stays marked."""
        with self.cv:
            if len(self.jobs) >= self.maxlen:
                self.jobs.popleft()
                self.kept += 1
            self.jobs.append(job)
            self.cv.notify()

    def run(self) -> None:
        while True:
            with self.cv:
                while (not self.jobs or (self.hold() and not self.draining)) and not self.stopping:
                    self.cv.wait(0.5)
                if not self.jobs:
                    return
                job = self.jobs.popleft()
                self.busy = True
            try:
                new = self.translate(job["text"], job["src"], job["dst"])
                if (new and not unchanged(new, job["text"]) and not copied(new, job["text"])
                        and self.accept(new, job["dst"])):
                    self.apply(job, new)
                    self.done += 1
                else:
                    self.kept += 1
            except Exception as e:  # noqa: BLE001
                self.kept += 1
                self.log(f"translate: {type(e).__name__}")      # the message may hold the line's text
            finally:
                with self.cv:
                    self.busy = False
                    self.cv.notify_all()

    def stop(self, drain_s: float = 20.0) -> None:
        """Wait up to `drain_s` for the queued lines, then leave the rest marked."""
        end = time.monotonic() + max(0.0, drain_s)
        with self.cv:
            self.draining = True          # PB-271: held lines are translated now
            self.cv.notify_all()
            while (self.jobs or self.busy) and time.monotonic() < end:
                self.cv.wait(0.2)
            self.stopping = True
            left = len(self.jobs)
            self.jobs.clear()
            self.kept += left
            self.cv.notify_all()
