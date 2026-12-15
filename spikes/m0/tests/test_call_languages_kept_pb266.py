"""PB-266: the recorder starts with the languages of the start request, in their order. The app now sends a tips window
pick or the Settings languages (en+uk) as me=en, langs=en+uk, me_langs=en+uk (before: en alone for a project with an
English client, or uk+en). A Ukrainian line of the PM in the first minute is then written in Ukrainian, not forced to
English. The app side (what is remembered and sent) is checked by CoreChecks callLanguageDefaultsPB266."""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb266", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb266"] = mod
    spec.loader.exec_module(mod)
    return mod


def start(T, tmp_path, monkeypatch, req: dict) -> dict:
    root = tmp_path / "app"
    (root / "control").mkdir(parents=True)
    monkeypatch.setattr(T, "ROOT", root)
    monkeypatch.setattr(T, "CONTROL", root / "control")
    body = {"project_dir": str(tmp_path / "Acme"), "title": "Sync", "slug": "acme", "prompt": "Acme sync", **req}
    (root / "control" / "start.json").write_text(json.dumps(body), encoding="utf-8")
    args = argparse.Namespace(from_control=True)
    return T.load_request(args)


def allowed(cfg: dict) -> str:
    # the same expression as the recorder.log line "languages: me=... allowed=..."
    return "+".join(cfg["langs"])


def test_the_request_the_app_sends_for_en_uk_starts_allowed_en_uk(T, tmp_path, monkeypatch):
    cfg = start(T, tmp_path, monkeypatch, {"me_lang": "en", "langs": ["en", "uk"], "me_langs": ["en", "uk"]})
    assert allowed(cfg) == "en+uk" and cfg["me_lang"] == "en" and cfg["me_langs"] == ["en", "uk"]


def test_uk_en_and_one_language_requests_are_kept_as_they_were(T, tmp_path, monkeypatch):
    cfg = start(T, tmp_path, monkeypatch, {"me_lang": "uk", "langs": ["uk", "en"], "me_langs": ["uk", "en"]})
    assert allowed(cfg) == "uk+en"
    cfg = start(T, tmp_path / "b", monkeypatch, {"me_lang": "en", "langs": ["en"], "me_langs": ["en"]})
    assert allowed(cfg) == "en"


class Detected:
    """Whisper.choose()/decode() of the production class on a fake mlx_whisper: Ukrainian speech."""

    def __init__(self, T, langs):
        w = object.__new__(T.Whisper)
        w.mlx_whisper = self
        w.repo, w.langs = "fake", list(langs)
        w.bias, w.foreign_min, w.max_no_speech = 1.0, 0.5, 0.85
        w.detector = lambda a: {"uk": 0.9, "en": 0.05}
        self.w = w

    def transcribe(self, audio, path_or_hf_repo=None, language=None, **kw):
        text = {"uk": "Добрий день, почнемо", "en": "Good afternoon, let us start"}.get(language, "Добрий день, почнемо")
        return {"language": language or "uk",
                "segments": [{"text": text, "no_speech_prob": 0.01, "avg_logprob": -0.2, "compression_ratio": 1.0}]}


def first_minute_me_line(T, cfg):
    share = T.LangShare(cfg["langs"], warmup_s=60.0)
    audio = np.full(2 * T.SR, 0.05, dtype=np.float32)
    seg = T.Segment("me", 1000.0, 1002.0, audio, 2.0, 0.05)          # 2 s into the call: inside the warm-up
    return T.asr_segment(Detected(T, cfg["langs"]).w, seg, cfg, share, {"me": cfg["me_lang"], "them": cfg["langs"][0]},
                         None, set())


def test_a_ukrainian_pm_line_in_the_first_minute_is_not_forced_to_english(T, tmp_path, monkeypatch):
    cfg = start(T, tmp_path, monkeypatch, {"me_lang": "en", "langs": ["en", "uk"], "me_langs": ["en", "uk"]})
    res = first_minute_me_line(T, cfg)
    assert res is not None and res[1] == "uk" and res[0].startswith("Добрий")


def test_the_old_english_only_request_forced_the_pm_to_english(T, tmp_path, monkeypatch):
    # the cause, kept as a reference: what the app sent for a project with an English client before PB-266
    cfg = start(T, tmp_path, monkeypatch, {"me_lang": "en", "langs": ["en"], "me_langs": ["en"]})
    res = first_minute_me_line(T, cfg)
    assert res is not None and res[1] == "en"
