"""PB-274 (battery mode, acceptance 1): on battery a call whose local model is missing asks Ollama once and then stops
asking (before: "translate: local: model not found" and one /api/tags probe every minute of the call). The configured
route still runs for every line, and (PB-337) on power too: a missing model is asked once per call."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).absolute().parents[3] / "recorder" / "src"))
import translate as TR  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("LT_TRANSLATE_ROUTE", raising=False)
    clock = Clock()
    monkeypatch.setattr(TR.time, "monotonic", clock)
    return clock


def make(cfg, clock, logs):
    tr = TR.Translator(dict({"ollama_url": "http://127.0.0.1:11434", "translate_model": "gemma4:26b"}, **cfg),
                       log=logs.append)
    probes = []

    def opener(url, timeout=None):          # Ollama answers, but without the model
        probes.append(url if isinstance(url, str) else url.full_url)
        return io.BytesIO(json.dumps({"models": [{"name": "other:latest"}]}).encode())

    tr._opener = type("O", (), {"open": staticmethod(opener)})()
    return tr, probes


def ten_minutes(tr, clock):
    for _ in range(10):
        assert tr.translate("Bonjour", "fr", "en") is None
        clock.t += 61.0


def test_on_battery_a_missing_model_is_asked_once_per_call(env):
    logs = []
    tr, probes = make({"on_battery": True}, env, logs)
    ten_minutes(tr, env)
    assert len(probes) == 1
    assert [m for m in logs if m.startswith("translate: local: model not found")] == [
        "translate: local: model not found, not asked again this call (battery)"]


def test_on_power_the_missing_model_is_asked_once_per_call_too(env):
    logs = []
    tr, probes = make({"on_battery": False}, env, logs)
    ten_minutes(tr, env)
    assert len(probes) == 1   # PB-337 changed this: was 10, one check a minute


def test_on_battery_the_route_still_runs_for_every_line(env, monkeypatch):
    monkeypatch.setenv("LT_TRANSLATE_ROUTE", "1")
    logs = []
    tr, probes = make({"on_battery": True, "translate_cmd": ["x"]}, env, logs)
    asked = []
    tr._route = lambda text, src, dst: asked.append(text) or "Good evening"
    for _ in range(3):
        assert tr.translate("Bonsoir", "fr", "en") == "Good evening"
        env.t += 61.0
    assert len(asked) == 3 and len(probes) == 1


def test_not_reachable_keeps_its_one_minute_cadence_on_battery(env):
    logs = []
    tr = TR.Translator({"ollama_url": "http://127.0.0.1:11434", "on_battery": True}, log=logs.append)
    probes = []

    def down(url, timeout=None):
        probes.append(1)
        raise OSError("refused")

    tr._opener = type("O", (), {"open": staticmethod(down)})()
    ten_minutes(tr, env)
    assert len(probes) == 10       # Ollama may be started during the call; only a missing model is final
