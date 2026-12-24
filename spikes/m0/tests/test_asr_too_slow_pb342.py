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
SHIPPED = AC.RULES          # the table as it ships (PB-342: measured on a Mac)

BASE = {"uk": 9.0, "en": 5.0, "mixed": 8.0}
CLOSE = {"uk": 9.8, "en": 5.5, "mixed": 8.9}          # within 1 point on every set
FAR = {"uk": 11.2, "en": 5.2, "mixed": 8.4}           # uk 2.2 points worse


def _synthetic() -> dict:
    """A synthetic table, not the shipped one (PB-342 filled that with measured numbers): Turbo, a q8, q4 and Small,
    no WER numbers, only Turbo and Small verified, so the logic tests set their own numbers."""
    r = copy.deepcopy(SHIPPED)
    by = {m["repo"]: m for m in r["models"]}
    q8 = dict(by[Q4], repo=Q8, label="Large v3 Turbo q8", size_bytes=870000000)
    r["models"] = [by[TURBO], q8, by[Q4], by[SMALL]]
    for m in r["models"]:
        m["wer"] = {"uk": None, "en": None, "mixed": None}
        m["verified"] = m["repo"] in (TURBO, SMALL)
    return r


@pytest.fixture(autouse=True)
def synthetic_table(request, monkeypatch):
    """PB-342 filled the shipped table with measured numbers (q4 passed, Small did not, no q8). The logic tests below
    keep their meaning on the synthetic table (no WER numbers, only Turbo and Small verified, a q8 in the list); the
    shipped table itself is pinned by the tests named test_rules_*, test_shipped_* and test_swift_*."""
    if request.node.name.startswith(("test_rules_", "test_shipped_", "test_swift_")):
        return
    monkeypatch.setattr(AC, "RULES", _synthetic())


def _rules(wer: dict | None = None, verified=()) -> dict:
    r = _synthetic()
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
    for r in (AC.RULES, far):                          # the synthetic table and a table where nothing passed
        assert AC.pick(_batt(0.5), True, r) == TURBO   # faster than speech: quality wins, the transcript may lag
        assert AC.why(_batt(0.5), True, r)["reason"] == "no_offer"


def test_battery_rtf_123_takes_the_fastest_verified_model_and_says_why():
    # the synthetic table: no WER numbers, Small is verified (q8, q4 are not): Small, not measured yet, is taken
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


# ---------------------------------------------------------------- the measured table (24.12, tools/asr_model_wer.py)

def test_shipped_table_holds_the_measured_numbers():
    by = {m["repo"]: m for m in SHIPPED["models"]}
    assert [m["repo"] for m in SHIPPED["models"]] == [TURBO, Q4, SMALL]   # q8 answers 401 on Hugging Face: not listed
    assert by[TURBO]["wer"] == {"uk": 12.0, "en": 4.1, "mixed": 0.6}
    assert by[Q4]["wer"] == {"uk": 12.0, "en": 4.1, "mixed": 0.0}
    assert by[SMALL]["wer"] == {"uk": 20.9, "en": 5.2, "mixed": 3.9}
    assert all(m["verified"] for m in SHIPPED["models"])
    assert AC.offerable(Q4, SHIPPED)                                      # within 1 point on every set
    assert not AC.offerable(SMALL, SHIPPED)                               # uk 8.9 points worse: only the too_slow fallback
    assert AC.bench_models(SHIPPED) == [TURBO, Q4]


@pytest.mark.parametrize("batt", [False, True])
def test_shipped_a_slow_mac_never_moves_to_q4_when_q4_is_not_faster(batt):
    """PB-342: q4 passed the accuracy check, but on the measuring Mac it was no faster than Turbo (RTF 0.139 against
    0.13). Over the bar and faster than speech, Turbo stays unless this Mac measured q4 faster."""
    k = "battery" if batt else "power"
    over = 0.5 if batt else 0.8                       # over the bar (0.4 on battery, 0.6 on power), faster than speech
    for q4_rtf in (over, over * 1.07):                # as fast, and slower (0.139 / 0.13)
        m = {TURBO: {k: 1 / over}, Q4: {k: 1 / q4_rtf}}
        assert AC.pick(m, batt, SHIPPED) == TURBO, q4_rtf
        assert AC.why(m, batt, SHIPPED)["reason"] == "no_offer"
        st = AC.record_measure(AC.record_measure({}, TURBO, 1 / over, batt, "bench", SHIPPED), Q4, 1 / q4_rtf, batt,
                               "bench", SHIPPED)
        assert st["pick"][k] == TURBO
    # measured faster here: q4, it is as accurate
    m = {TURBO: {k: 1 / over}, Q4: {k: 1 / (over * 0.6)}}
    assert AC.pick(m, batt, SHIPPED) == Q4 and AC.why(m, batt, SHIPPED)["reason"] == "faster"
    m = {TURBO: {k: 1 / over}, Q4: {k: 1 / (over * 0.9)}}            # faster, still over the bar: the faster one
    assert AC.pick(m, batt, SHIPPED) == Q4
    # not measured yet: q4 is the one the benchmark measures next (bench_models), never assumed faster for good
    assert AC.pick({TURBO: {k: 1 / over}}, batt, SHIPPED) == Q4


def test_shipped_slower_than_speech_skips_a_q4_that_is_not_faster():
    m = {TURBO: {"battery": 1 / 1.23}, Q4: {"battery": 1 / 1.3}}
    assert AC.pick(m, True, SHIPPED) == SMALL                      # Small not measured yet: the fallback is measured next
    assert AC.why(m, True, SHIPPED)["reason"] == "too_slow"
    m[SMALL] = {"battery": 1 / 0.4}
    assert AC.pick(m, True, SHIPPED) == SMALL
    m = {TURBO: {"battery": 1 / 1.23}, Q4: {"battery": 1 / 0.9}, SMALL: {"battery": 1 / 0.4}}
    assert AC.pick(m, True, SHIPPED) == Q4                         # q4 faster than speech here: as accurate, it wins


@pytest.mark.parametrize("batt", [False, True])
def test_shipped_slow_mac_after_the_update_keeps_its_measured_small(batt):
    """PB-342 review: Turbo measured at RTF 1.23, Small measured and used by calls, q4 (new in the update) neither
    measured nor downloaded. Calls stay on Small, never back on the slower-than-speech Turbo, and the benchmark is
    due so it measures q4 next."""
    k = "battery" if batt else "power"
    m = {TURBO: {k: 1 / 1.23}, SMALL: {k: 1 / 0.3}}
    st = {"measured": m, "bench": {"models": [TURBO], "result": "measured"}}
    no_q4 = lambda x: x != Q4  # noqa: E731
    assert AC.pick(m, batt, SHIPPED) == SMALL
    assert AC.why(m, batt, SHIPPED)["reason"] == "too_slow"
    use = AC.resolve(None, st, batt, no_q4, SHIPPED)
    assert use == {"model": SMALL, "source": "measured", "wanted": None}
    # q4 downloaded in Settings but never measured: Small still, q4 is not used before it is measured
    assert AC.resolve(None, st, batt, lambda x: True, SHIPPED)["model"] == SMALL
    # the benchmark measures q4, also when the bench list is already current (a benchmark on power, a battery call)
    assert AC.bench_due(st, no_q4, SHIPPED)
    st["bench"]["models"] = AC.bench_models(SHIPPED)
    assert AC.offer_unmeasured(st, SHIPPED) == Q4
    assert AC.bench_due(st, no_q4, SHIPPED) == f"the speed of the {AC.label_of(Q4, SHIPPED)} speech model was never measured"
    # q4 measured: the pick follows its speed
    st["measured"] = dict(m, **{Q4: {k: 1 / 0.9}})
    assert AC.pick(st["measured"], batt, SHIPPED) == Q4 and AC.offer_unmeasured(st, SHIPPED) is None
    st["measured"] = dict(m, **{Q4: {k: 1 / 1.3}})
    assert AC.pick(st["measured"], batt, SHIPPED) == SMALL


@pytest.mark.parametrize("q4_rtf, battery_pick", [(0.9, Q4), (1.3, SMALL)])
def test_shipped_bench_after_the_update_measures_q4_on_a_slow_mac_with_small(fake_mac, q4_rtf, battery_pick):
    """The state of the review: Small measured and used, q4 new and not downloaded. The benchmark downloads and
    measures q4 once, the pick follows the measure, and then nothing more is due."""
    fake_mac.have.add(SMALL)
    st = AC.record_measure(AC.record_measure({}, TURBO, 1 / 1.23, True, "call", SHIPPED), SMALL, 1 / 0.3, True,
                           "call", SHIPPED)
    AC.save_state(fake_mac.root / AC.STATE_NAME, AC.mark_bench(st, "measured", SHIPPED))
    fake_mac.speeds.update({TURBO: 1 / 1.23, Q4: 1 / q4_rtf, SMALL: 1 / 0.3})
    assert AC.resolve(None, st, True, lambda x: x in fake_mac.have, SHIPPED)["model"] == SMALL
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", SHIPPED, out=[].append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert fake_mac.downloads == [Q4]
    assert st["pick"]["battery"] == battery_pick
    assert AC.bench_due(st, lambda x: x in fake_mac.have, SHIPPED) is None


@pytest.mark.parametrize("batt", [False, True])
def test_shipped_slow_mac_with_nothing_faster_measured_tries_q4_first(batt):
    k = "battery" if batt else "power"
    # q4 and Small both unmeasured: q4 (as accurate) is what the benchmark measures next
    assert AC.pick({TURBO: {k: 1 / 1.23}}, batt, SHIPPED) == Q4
    # Small measured slower than Turbo: no use, q4 next
    assert AC.pick({TURBO: {k: 1 / 1.23}, SMALL: {k: 1 / 1.5}}, batt, SHIPPED) == Q4
    # over the bar but faster than speech, Small measured: q4 next, never the less accurate Small
    over = 0.5 if batt else 0.8
    assert AC.pick({TURBO: {k: 1 / over}, SMALL: {k: 1 / 0.2}}, batt, SHIPPED) == Q4


def test_shipped_bench_where_q4_is_not_faster_keeps_turbo(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 0.5, Q4: 1 / 0.535, SMALL: 1 / 0.2})     # on battery, bar 0.4
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", SHIPPED, out=lines.append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert fake_mac.downloads == [Q4]                              # q4 is measured, Small is not needed
    assert st["pick"]["battery"] == TURBO and st["why"]["battery"]["reason"] == "no_offer"
    assert lines[-1].startswith(f"Speech model for calls: {TURBO} (measured): Large v3 Turbo is slow here")


@pytest.mark.parametrize("q4_rtf, battery_pick", [(0.55, TURBO), (0.3, Q4)])
def test_shipped_bench_on_power_measures_the_q4_a_battery_call_would_use(fake_mac, monkeypatch, q4_rtf, battery_pick):
    """Turbo keeps up on power (RTF 0.5) but not on battery (bar 0.4): the battery pick is q4, which setup downloads.
    It is measured before a call may use it, so a q4 that is not faster never reaches a battery call."""
    monkeypatch.setattr(AC, "on_battery", lambda: False)
    fake_mac.speeds.update({TURBO: 1 / 0.5, Q4: 1 / q4_rtf})
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", SHIPPED, out=[].append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert st["measured"][Q4]["power"] == round(1 / q4_rtf, 2)
    assert st["pick"] == {"power": TURBO, "battery": battery_pick}
    assert AC.resolve(None, st, True, lambda x: True, SHIPPED)["model"] == battery_pick


def test_shipped_a_call_measure_corrects_a_q4_the_benchmark_saw_faster():
    """The benchmark's clean clips can make q4 look faster than Turbo's live call; the first call on q4 stores its own
    measure and the next pick follows it."""
    st = AC.record_measure({}, TURBO, 1 / 0.5, True, "call", SHIPPED)
    st = AC.record_measure(st, Q4, 1 / 0.45, True, "bench", SHIPPED)
    assert st["pick"]["battery"] == Q4
    st = AC.record_measure(st, Q4, 1 / 0.53, True, "call", SHIPPED)
    assert st["pick"]["battery"] == TURBO and st["why"]["battery"]["reason"] == "no_offer"


def test_shipped_bench_slower_than_speech_takes_small_over_a_q4_that_is_not_faster(fake_mac):
    fake_mac.speeds.update({TURBO: 1 / 1.23, Q4: 1 / 1.3, SMALL: 1 / 0.3})
    lines = []
    assert AC.bench(fake_mac.root, fake_mac.root / "hub", SHIPPED, out=lines.append) == 0
    st = AC.load_state(fake_mac.root / AC.STATE_NAME)
    assert fake_mac.downloads == [Q4, SMALL]
    assert st["pick"]["battery"] == SMALL and st["why"]["battery"]["reason"] == "too_slow"
