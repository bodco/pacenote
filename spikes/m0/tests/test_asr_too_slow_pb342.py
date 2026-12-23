"""PB-342 (owner decision 1, research 4.1): the speech model a Mac uses when Large v3 Turbo is too slow.
- a lighter model is picked by itself when its measured WER is within 1 point on every reference set (PB-271);
- when the benchmark is over RTF 1.0 (slower than speech) and nothing within the bar keeps up, the fastest verified
  model is taken even without WER numbers, and the person is told (setup.log, asr_model.json why);
- setup.log's "Speech model for calls" line names the choice and why.
The three battery cases of the card: RTF 0.25, 0.5 and 1.23 (the slow Air of the research). No MLX: fakes only."""
from __future__ import annotations

import copy
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import asr_choice as AC  # noqa: E402

TURBO = "mlx-community/whisper-large-v3-turbo"
Q8 = "mlx-community/whisper-large-v3-turbo-q8"
Q4 = "mlx-community/whisper-large-v3-turbo-q4"
SMALL = "mlx-community/whisper-small-mlx"

BASE = {"uk": 9.0, "en": 5.0, "mixed": 8.0}
CLOSE = {"uk": 9.8, "en": 5.5, "mixed": 8.9}          # within 1 point on every set
FAR = {"uk": 11.2, "en": 5.2, "mixed": 8.4}           # uk 2.2 points worse


def _rules(wer: dict | None = None, verified=()) -> dict:
    r = copy.deepcopy(AC.RULES)
    for m in r["models"]:
        if m["repo"] in verified:
            m["verified"] = True
        if wer and m["repo"] in wer:
            m["wer"] = dict(wer[m["repo"]])
    return r


def _batt(rtf: float) -> dict:
    return {TURBO: {"battery": 1 / rtf}}


# ---------------------------------------------------------------- the three battery cases of the card

def test_battery_rtf_025_keeps_the_default():
    for r in (AC.RULES, _rules({TURBO: BASE, Q8: CLOSE}, (Q8,))):
        assert AC.pick(_batt(0.25), True, r) == TURBO
        assert AC.why(_batt(0.25), True, r)["reason"] == "keeps_up"


def test_battery_rtf_05_takes_a_lighter_model_only_within_one_point():
    ok = _rules({TURBO: BASE, Q8: CLOSE, Q4: FAR}, (Q8, Q4))
    assert AC.pick(_batt(0.5), True, ok) == Q8
    assert AC.why(_batt(0.5), True, ok)["reason"] == "faster"
    far = _rules({TURBO: BASE, Q8: FAR, Q4: FAR}, (Q8, Q4))
    for r in (AC.RULES, far):                          # the shipped table and a table where nothing passed
        assert AC.pick(_batt(0.5), True, r) == TURBO   # faster than speech: quality wins, the transcript may lag
        assert AC.why(_batt(0.5), True, r)["reason"] == "no_offer"


def test_battery_rtf_123_takes_the_fastest_verified_model_and_says_why():
    # the shipped table: no WER numbers, Small is verified (q8, q4 are not): Small, not measured yet, is taken
    assert AC.pick(_batt(1.23), True) == SMALL
    w = AC.why(_batt(1.23), True)
    assert w == {"reason": "too_slow", "rtf": 1.23, "max_rtf": 0.4, "model": SMALL}
    # measured: the fastest verified one wins, whatever its place in the list
    r = _rules(verified=(Q4,))
    m = {TURBO: {"battery": 1 / 1.23}, Q4: {"battery": 1 / 0.45}, SMALL: {"battery": 1 / 0.6}}
    assert AC.pick(m, True, r) == Q4
    m = {TURBO: {"battery": 1 / 1.23}, Q4: {"battery": 1 / 0.7}, SMALL: {"battery": 1 / 0.3}}
    assert AC.pick(m, True, r) == SMALL
    # neither measured yet: the lightest by the list (Small, last), not by q4's estimated, smaller size_bytes
    assert AC.pick(_batt(1.23), True, r) == SMALL


def test_battery_rtf_123_prefers_a_model_within_one_point_when_one_keeps_up():
    ok = _rules({TURBO: BASE, Q8: CLOSE}, (Q8,))
    m = {TURBO: {"battery": 1 / 1.23}, Q8: {"battery": 1 / 0.35}}
    assert AC.pick(m, True, ok) == Q8 and AC.why(m, True, ok)["reason"] == "faster"
    # q8 passed the accuracy check, is over the bar but faster than speech: q8, not the less accurate Small
    m = {TURBO: {"battery": 1 / 1.23}, Q8: {"battery": 1 / 0.9}, SMALL: {"battery": 1 / 0.3}}
    assert AC.pick(m, True, ok) == Q8 and AC.why(m, True, ok)["reason"] == "faster"
    # q8 is slower than speech too: the fastest verified model
    m = {TURBO: {"battery": 1 / 1.6}, Q8: {"battery": 1 / 1.1}, SMALL: {"battery": 1 / 0.3}}
    assert AC.pick(m, True, ok) == SMALL and AC.why(m, True, ok)["reason"] == "too_slow"


def test_slower_than_speech_is_over_rtf_1():
    assert AC.RULES["offer"]["slower_than_speech_rtf"] == 1.0
    assert not AC.slower_than_speech({TURBO: {"power": 1.0}}, False)          # exactly real time: not over
    assert AC.slower_than_speech({TURBO: {"power": 1 / 1.01}}, False)
    assert not AC.slower_than_speech({}, False)                               # not measured
    assert AC.pick({TURBO: {"power": 1 / 0.95}}, False) == TURBO              # over the bar, faster than speech


def test_battery_never_heavier_than_power_with_the_fallback():
    order = AC.repos()
    for rtf in (0.25, 0.5, 0.95, 1.05, 1.23, 2.0):
        for m in ({TURBO: {"power": 1 / rtf}}, {TURBO: {"power": 1 / rtf, "battery": 1.5 / rtf}},
                  {TURBO: {"power": 1 / rtf}, SMALL: {"power": 3 / rtf}}):
            assert order.index(AC.pick(m, True)) >= order.index(AC.pick(m, False)), (rtf, m)


def test_target_downloads_the_fallback_and_the_benchmark_asks_for_it():
    st = AC.record_measure({}, TURBO, 1 / 1.23, True, "call")
    assert AC.target(st) == SMALL
    assert AC.bench_due(st, lambda x: x == TURBO) == "the Small speech model for this Mac is not downloaded"
    # Small already on this Mac: still measured once, so setup.log names the choice and why
    st = AC.mark_bench(st, "measured")
    assert AC.bench_due(st, lambda x: True) == "the speed of the Small speech model for this slow Mac was never measured"
    measured = AC.record_measure(st, SMALL, 1 / 0.3, False, "bench")
    assert AC.bench_due(measured, lambda x: True) == "the speech model for this slow Mac changed since setup.log named it"
    told = AC.told_now(measured, lambda x: True)
    assert told == {"power": SMALL, "battery": SMALL}
    assert AC.bench_due(AC.mark_bench(measured, "measured", told=told), lambda x: True) is None
    nosay = AC.mark_bench(st, "no speech synthesis", told=AC.told_now(st, lambda x: True))
    assert AC.bench_due(nosay, lambda x: True) is None                                       # never a loop
    assert AC.bench_due(dict(st, choice=TURBO), lambda x: True) is None                      # the person's choice


def test_bench_on_a_slow_mac_that_has_small_measures_it_without_a_download(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 1.23, SMALL: 1 / 0.3})
    fake_mac.have.add(SMALL)
    lines = []
    AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append)
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert fake_mac.downloads == [] and SMALL in st["measured"]
    assert AC.bench_due(st, lambda x: True) is None
    assert "the fastest verified one, Small, is used" in lines[-1]


def test_windows_never_changes_its_model():
    w = AC.RULES_WIN
    assert AC.pick({"Systran/faster-whisper-small": {"battery": 1 / 1.23}}, True, w) == "Systran/faster-whisper-small"


def test_a_person_s_choice_and_a_pinned_model_still_win():
    st = {"choice": TURBO, "measured": _batt(1.23)}
    assert AC.resolve(None, st, True, lambda x: True)["model"] == TURBO
    assert AC.resolve(Q8, {"measured": _batt(1.23)}, True, lambda x: True)["model"] == Q8


# ---------------------------------------------------------------- setup.log names the choice and why (AC 3)

def test_why_line_names_the_choice_and_the_reason():
    st = AC.record_measure({}, TURBO, 1 / 1.23, True, "bench")
    line = AC.why_line(st, True)
    assert "Large v3 Turbo is slower than speech here" in line and "real-time factor 1.23" in line
    assert "the fastest verified one, Small, is used" in line and "may be less accurate" in line
    assert "the limit is 0.4 on battery" in line
    st = AC.record_measure({}, TURBO, 1 / 0.25, True, "bench")
    assert AC.why_line(st, True) == ": Large v3 Turbo keeps up here (real-time factor 0.25, the limit is 0.4 on battery)"
    st = AC.record_measure({}, TURBO, 1 / 0.5, True, "bench")
    assert "no faster model is as accurate yet, so it stays" in AC.why_line(st, True)
    assert AC.why_line({}, True) == ""
    assert chr(0x2014) not in AC.why_line(AC.record_measure({}, TURBO, 0.5, False, "bench"), False)


@pytest.fixture
def fake_mac(monkeypatch, tmp_path):
    """bench() without MLX: `say` gives silence, each repo decodes at a set speed, downloads are recorded."""
    speeds, downloads, have, last = {}, [], {TURBO}, {}
    mlx = types.ModuleType("mlx_whisper")
    mlx.transcribe = lambda a, path_or_hf_repo=None, **k: last.update(repo=path_or_hf_repo) or {"text": ""}
    hf = types.ModuleType("huggingface_hub")

    def snap(repo, cache_dir=None):
        downloads.append(repo)
        have.add(repo)
    hf.snapshot_download = snap
    monkeypatch.setitem(sys.modules, "mlx_whisper", mlx)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hf)
    monkeypatch.setattr(AC, "_say_clip", lambda text, path: np.zeros(16000 * 3, dtype=np.float32))
    monkeypatch.setattr(AC, "installed", lambda repo, hub=None: repo in have)
    monkeypatch.setattr(AC, "measure", lambda tr, clips, runs: (tr(clips[0]), speeds[last["repo"]])[1])
    monkeypatch.setattr(AC, "on_battery", lambda: True)
    return types.SimpleNamespace(speeds=speeds, downloads=downloads, have=have, root=tmp_path)


def test_bench_on_a_slow_mac_measures_small_uses_it_and_logs_why(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 1.23, SMALL: 1 / 0.3})
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert fake_mac.downloads == [SMALL]
    assert st["measured"][SMALL]["battery"] == round(1 / 0.3, 2)
    assert st["pick"]["battery"] == SMALL and st["why"]["battery"]["reason"] == "too_slow"
    last = lines[-1]
    assert last.startswith(f"Speech model for calls: {SMALL} (measured): Large v3 Turbo is slower than speech here")
    assert "real-time factor 1.23" in last


def test_bench_on_a_fast_mac_downloads_nothing_and_logs_why(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 0.25})
    lines = []
    AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append)
    assert fake_mac.downloads == []
    assert lines[-1] == (f"Speech model for calls: {TURBO} (measured): Large v3 Turbo keeps up here "
                         "(real-time factor 0.25, the limit is 0.4 on battery)")


def test_bench_on_power_names_the_battery_fallback_a_call_measured(fake_mac, monkeypatch):
    # a call on battery measured Turbo at RTF 1.23, the benchmark now runs on power where Turbo keeps up
    monkeypatch.setattr(AC, "on_battery", lambda: False)
    AC.save_state(fake_mac.root / AC.STATE_NAME, AC.record_measure({}, TURBO, 1 / 1.23, True, "call"))
    fake_mac.speeds.update({TURBO: 1 / 0.3, SMALL: 1 / 0.2})
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert st["pick"] == {"power": TURBO, "battery": SMALL}
    assert lines[-1].startswith(f"Speech model for calls: {TURBO} (measured): Large v3 Turbo keeps up here")
    assert lines[-2].startswith(f"Speech model on battery: {SMALL} (measured): Large v3 Turbo is slower than speech")
    assert "real-time factor 1.23" in lines[-2] and "the fastest verified one, Small, is used" in lines[-2]


def test_bench_names_no_other_power_state_when_both_pick_the_same(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 0.25})
    lines = []
    AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append)
    assert not any(x.startswith("Speech model on ") for x in lines)


def _pb271_slow_mac() -> dict:
    """Review r4: a Mac updated from 0.33.0 (PB-263 measured and downloaded Small, PB-271 benched only Turbo), whose
    call then measured Turbo at battery RTF 1.23. Nothing is missing nor unmeasured."""
    st = AC.record_measure({}, SMALL, 1 / 0.3, True, "bench")
    st = AC.record_measure(st, TURBO, 1 / 1.23, True, "call")
    st["bench"] = {"at": "2026-12-14T10:00:00+02:00", "result": "measured", "models": [TURBO]}
    return st


def test_an_updated_slow_mac_that_has_small_is_due_once_and_setup_log_names_it(fake_mac):
    st = _pb271_slow_mac()
    assert AC.pick(st["measured"], True) == SMALL and AC.target(st) == SMALL
    assert AC.bench_due(st, lambda x: True) == "the speech model for this slow Mac changed since setup.log named it"
    fake_mac.have.add(SMALL)
    fake_mac.speeds.update({TURBO: 1 / 1.1, SMALL: 1 / 0.3})
    AC.save_state(fake_mac.root / AC.STATE_NAME, st)
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append) == 0
    assert fake_mac.downloads == []
    assert lines[-1].startswith(f"Speech model for calls: {SMALL} (measured): Large v3 Turbo is slower than speech")
    after = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert after["bench"]["told"]["battery"] == SMALL
    assert AC.bench_due(after, lambda x: True) is None                     # once, not at every check


def test_a_call_that_moves_the_mac_to_or_from_small_makes_the_benchmark_due():
    have = lambda x: True  # noqa: E731
    fast = AC.record_measure(AC.record_measure({}, TURBO, 1 / 0.3, True, "bench"), SMALL, 1 / 0.2, True, "bench")
    fast = AC.mark_bench(fast, "measured", told=AC.told_now(fast, have))
    assert AC.bench_due(fast, have) is None
    slow = AC.record_measure(fast, TURBO, 1 / 1.23, True, "call")          # a call on battery: slower than speech
    assert AC.resolve(None, slow, True, have)["model"] == SMALL
    assert AC.bench_due(slow, have) == "the speech model for this slow Mac changed since setup.log named it"
    slow = AC.mark_bench(slow, "measured", told=AC.told_now(slow, have))
    assert AC.bench_due(slow, have) is None
    back = AC.record_measure(slow, TURBO, 1 / 0.3, True, "call")           # the way back to Turbo is named too
    assert AC.resolve(None, back, True, have)["model"] == TURBO
    assert AC.bench_due(back, have) == "the speech model for this slow Mac changed since setup.log named it"


def test_back_to_automatic_after_choosing_small_is_named_once():
    have = lambda x: True  # noqa: E731
    st = dict(_pb271_slow_mac(), choice=SMALL)                             # the person chose Small, the bench ran
    told = AC.told_now(st, have)
    assert told == {"power": None, "battery": None}
    st = AC.mark_bench(st, "measured", told=told)
    assert AC.bench_due(st, have) is None
    st["choice"] = "auto"                                                  # Automatic takes Small for its own reason
    assert AC.bench_due(st, have) == "the speech model for this slow Mac changed since setup.log named it"


def test_no_extra_benchmark_without_a_fallback():
    have = lambda x: True  # noqa: E731
    old = AC.record_measure({}, TURBO, 1 / 0.25, True, "bench")
    old["bench"] = {"at": "2026-12-14T10:00:00+02:00", "result": "measured", "models": [TURBO]}   # no told: PB-271
    assert AC.bench_due(old, have) is None                                 # a Mac that keeps up is not measured again
    over = AC.record_measure({}, TURBO, 1 / 0.5, True, "call")             # over the bar, faster than speech
    over["bench"] = dict(old["bench"])
    assert AC.bench_due(over, have) is None
    st = dict(_pb271_slow_mac(), choice=TURBO)                             # the person's choice
    assert AC.bench_due(st, have) is None
    win = {"measured": {"Systran/faster-whisper-small": {"battery": 1 / 1.23}},
           "bench": {"at": "2026-12-14T10:00:00+02:00", "result": "measured",
                     "models": AC.bench_models(AC.RULES_WIN)}}
    assert AC.bench_due(win, have, AC.RULES_WIN) is None                   # Windows never switches its model


def test_bench_without_speech_synthesis_still_names_a_call_s_fallback(fake_mac, monkeypatch):
    monkeypatch.setattr(AC, "_say_clip", lambda text, path: None)
    fake_mac.have.add(SMALL)
    AC.save_state(fake_mac.root / AC.STATE_NAME, _pb271_slow_mac())
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append) == 0
    assert lines[0] == "Speech model speed: not measured (no speech synthesis on this Mac)"
    assert lines[-1].startswith(f"Speech model for calls: {SMALL} (measured): Large v3 Turbo is slower than speech")
    assert AC.bench_due(AC.load_state(fake_mac.root / AC.STATE_NAME), lambda x: True) is None


def test_bench_over_the_bar_but_faster_than_speech_keeps_the_default(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 0.5, SMALL: 1 / 0.2})
    lines = []
    AC.bench(fake_mac.root, fake_mac.root / "hub", out=lines.append)
    assert fake_mac.downloads == []                     # Small is not measured nor downloaded
    assert lines[-1].startswith(f"Speech model for calls: {TURBO} (measured): Large v3 Turbo is slow here")
