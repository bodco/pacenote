"""PB-121 (SX12) review r1: a restarted tips engine keeps the call's Tips switch from the recorder status."""
import json

import pytest

from conftest import FIX
from livetips_m0.providers import FakeProvider

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "langs": ["en"], "tips_lang": "en", "periodic_classify_s": 999,
       "situation": False, "hedge": {"enabled": False}}


class _Stop(Exception):
    pass


def _attach(tmp_path, monkeypatch, level, status, from_start=False):
    """live.run up to its first loop step: the engine as it is when it joins the call."""
    from livetips_m0 import live
    tmp_path.mkdir(parents=True, exist_ok=True)
    md = tmp_path / "demo-call.md"
    md.write_text((FIX / "demo-call.md").read_text(encoding="utf-8"), encoding="utf-8")
    st = tmp_path / "status.json"
    if status is not None:
        st.write_text(json.dumps(status), encoding="utf-8")
    got = {}
    real = live.build_engine

    def build(*a, **k):
        eng, stem = real(*a, **k)
        got["eng"] = eng
        return eng, stem

    def stop(self):
        raise _Stop

    monkeypatch.setattr(live, "build_engine", build)
    monkeypatch.setattr(live.LiveRun, "step", stop)
    cfg = dict(CFG, tip_frequency=level, budget={"ledger": str(tmp_path / "s.json"), "call_soft_usd": 1,
                                                 "call_hard_usd": 2, "monthly_hard_usd": 100})
    with pytest.raises(_Stop):
        live.run(cfg, md, tmp_path / "out", st, provider=FakeProvider(lambda m, u: "{}", 0.0, 0.0), from_start=from_start)
    return got["eng"]


def test_restart_with_off_keeps_tips_the_pm_turned_on(tmp_path, monkeypatch):
    assert not _attach(tmp_path, monkeypatch, "off", {"state": "recording", "tips": "on"}).tips_off()


def test_restart_with_normal_keeps_tips_the_pm_turned_off(tmp_path, monkeypatch):
    assert _attach(tmp_path, monkeypatch, "normal", {"state": "recording", "tips": "off"}).tips_off()


def test_restart_without_the_tips_key_decides_as_before(tmp_path, monkeypatch):
    assert _attach(tmp_path / "a", monkeypatch, "off", {"state": "recording"}).tips_off()
    assert not _attach(tmp_path / "b", monkeypatch, "normal", None).tips_off()


def test_first_start_ignores_the_status(tmp_path, monkeypatch):
    assert _attach(tmp_path, monkeypatch, "off", {"state": "recording", "tips": "on"}, from_start=True).tips_off()
