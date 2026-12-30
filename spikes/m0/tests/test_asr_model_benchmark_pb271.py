"""PB-271: on a Mac the speech model follows a measured real-time factor (RTF = seconds of decoding per second of
speech), not always Large v3 Turbo, without losing accuracy. Builds on PB-263 (recorder/src/asr_choice.py):
- the benchmark speaks about 30 s of reference audio and stores the RTF per model, again after a model update;
- above RTF 0.6 (0.4 on battery) a faster model of the same family (quantized turbo) is offered, and the reason is kept
  for Settings > Components;
- a lighter model is offered only when its WER on our reference calls (uk, en, mixed) is no more than 1 point worse;
  until a Mac measured it, nothing lighter is offered and the default stays (owner W3: the transcript may lag);
- past 20 waiting segments a 'behind' flag pauses secondary work (live translation here, line embedding reads the same
  flag in PB-272) until the queue catches up; logged;
- the call's asr_rtf and queue_peak reach status.json and the app's call_ended (rules/usage.yaml), as buckets.
No MLX: decodes are fakes, the WER table is set per test."""
from __future__ import annotations

import copy
import json
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(REPO / "tools"))

import asr_choice as AC  # noqa: E402

TURBO = "mlx-community/whisper-large-v3-turbo"
Q8 = "mlx-community/whisper-large-v3-turbo-q8"
Q4 = "mlx-community/whisper-large-v3-turbo-q4"
SMALL = "mlx-community/whisper-small-mlx"
SHIPPED = AC.RULES          # the table as it ships (PB-342: measured on a Mac)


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


def _rules(wer: dict | None = None, verified=(Q8, Q4)) -> dict:
    """RULES with a WER table (percentage points per reference set) as a Mac would have measured it."""
    r = _synthetic()
    for m in r["models"]:
        if m["repo"] in verified:
            m["verified"] = True
        if wer and m["repo"] in wer:
            m["wer"] = dict(wer[m["repo"]])
    return r


BASE = {"uk": 9.0, "en": 5.0, "mixed": 8.0}
CLOSE = {"uk": 9.8, "en": 5.5, "mixed": 8.9}          # each within 1 point of the default
FAR = {"uk": 11.2, "en": 5.2, "mixed": 8.4}           # uk 2.2 points worse
OK_Q8 = _rules({TURBO: BASE, Q8: CLOSE, Q4: FAR})


# ---------------------------------------------------------------- rules (AC 1, AC 2, AC 3)

def test_rules_mirror_the_yaml_whole_models():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["models"] == AC.RULES["models"]
    for k in ("first_run", "backlog", "offer"):
        assert doc[k] == AC.RULES[k], k
    assert doc["offer"]["slower_than_speech_rtf"] == 1.0        # PB-342, owner decision 1


def test_thresholds_are_real_time_factors():
    fr = AC.RULES["first_run"]
    assert fr["max_rtf"] == 0.6 and fr["battery_max_rtf"] == 0.4
    assert fr["bench_audio_s"] >= 30
    assert AC.need_speed(False) == pytest.approx(1 / 0.6) and AC.need_speed(True) == pytest.approx(2.5)


def test_shipped_quantized_turbo_follows_the_default_in_the_same_family():
    assert AC.repos(SHIPPED) == [TURBO, Q4, SMALL]          # PB-342: q8 does not exist on Hugging Face
    fam = {m["repo"]: m["family"] for m in SHIPPED["models"]}
    assert fam[Q4] == fam[TURBO] != fam[SMALL]
    assert SHIPPED["offer"]["max_wer_loss"] == 1.0
    assert SHIPPED["offer"]["langs"] == ["uk", "en", "mixed"]


def test_swift_knows_every_model_and_whether_it_is_verified():
    swift = (REPO / "app" / "Sources" / "LiveTipsCore" / "SpeechModel.swift").read_text(encoding="utf-8")
    for m in AC.RULES["models"]:
        line = next(l for l in swift.splitlines() if f'"{m["repo"]}"' in l)
        assert f"verified: {'true' if m['verified'] else 'false'}" in line, m["repo"]


# ---------------------------------------------------------------- the WER gate (AC 3)

def test_nothing_lighter_is_offered_without_measured_wer():
    for repo in AC.repos()[1:]:
        assert not AC.offerable(repo), repo         # the synthetic table: no Mac measured them yet
    assert AC.offerable(TURBO)


def test_offered_only_within_one_wer_point_on_every_reference_set():
    assert AC.offerable(Q8, OK_Q8)
    assert not AC.offerable(Q4, OK_Q8)                                    # uk 2.2 points worse
    r = _rules({TURBO: BASE, Q8: {"uk": 10.0, "en": 6.0, "mixed": 9.0}})  # exactly 1 point: still offered
    assert AC.offerable(Q8, r)
    r = _rules({TURBO: BASE, Q8: {"uk": 9.1, "en": 5.1}})                 # mixed not measured
    assert not AC.offerable(Q8, r)
    r = _rules({TURBO: {"uk": 9.0, "en": 5.0}, Q8: CLOSE})                # the default's own number is missing
    assert not AC.offerable(Q8, r)
    r = _rules({TURBO: BASE, Q8: CLOSE}, verified=())                     # the repo was never downloaded on a Mac
    assert not AC.offerable(Q8, r)


# ---------------------------------------------------------------- the pick (AC 2)

def _speed(rtf):
    return 1 / rtf


def test_turbo_above_rtf_06_on_power_takes_the_offered_q8():
    m = {TURBO: {"power": _speed(0.72)}}
    assert AC.pick(m, False, OK_Q8) == Q8


def test_turbo_within_rtf_06_on_power_stays():
    assert AC.pick({TURBO: {"power": _speed(0.5)}}, False, OK_Q8) == TURBO


def test_battery_bar_is_rtf_04():
    m = {TURBO: {"battery": _speed(0.5)}}
    assert AC.pick(m, True, OK_Q8) == Q8
    assert AC.pick({TURBO: {"battery": _speed(0.35)}}, True, OK_Q8) == TURBO


def test_a_slow_mac_keeps_the_default_when_nothing_passes_the_accuracy_check():
    m = {TURBO: {"power": 1.25}}                      # RTF 0.8: over the bar, still faster than speech
    assert AC.pick(m, False) == TURBO and AC.pick(m, True) == TURBO
    st = AC.record_measure({}, TURBO, 1.25, False, "bench")
    assert st["pick"] == {"power": TURBO, "battery": TURBO}
    assert AC.target(st) == TURBO                      # nothing lighter is downloaded either


def test_small_is_never_picked_by_itself_but_stays_a_manual_choice():
    # PB-342: only while the default is faster than speech (RTF 0.8 here); slower than speech, see test_asr_too_slow_pb342
    r = _rules({TURBO: BASE, Q8: FAR, Q4: FAR})
    assert AC.pick({TURBO: {"power": 1.25}}, False, r) == TURBO
    res = AC.resolve(None, {"choice": SMALL, "measured": {TURBO: {"power": 9.0}}}, False, lambda x: True, r)
    assert (res["model"], res["source"]) == (SMALL, "person")


def test_battery_never_heavier_than_power_with_offers():
    order = AC.repos()
    for rtf in (0.2, 0.35, 0.45, 0.55, 0.65, 0.9, 1.4):
        for m in ({TURBO: {"power": _speed(rtf)}}, {TURBO: {"power": _speed(rtf), "battery": _speed(rtf) * 1.5}},
                  {TURBO: {"power": _speed(rtf)}, Q8: {"power": _speed(rtf) * 2}}):
            assert order.index(AC.pick(m, True, OK_Q8)) >= order.index(AC.pick(m, False, OK_Q8)), (rtf, m)


# ---------------------------------------------------------------- what Settings > Components says (AC 2)

def test_why_says_rtf_threshold_and_offer():
    w = AC.why({TURBO: {"power": _speed(0.72)}}, False, OK_Q8)
    assert w == {"reason": "faster", "rtf": 0.72, "max_rtf": 0.6, "model": Q8}
    w = AC.why({TURBO: {"power": _speed(0.72)}}, False)
    assert w["reason"] == "no_offer" and w["model"] == TURBO
    assert AC.why({TURBO: {"power": _speed(0.3)}}, False, OK_Q8)["reason"] == "keeps_up"
    assert AC.why({}, True)["reason"] == "not_measured" and AC.why({}, True)["max_rtf"] == 0.4


def test_record_measure_keeps_the_rtf_and_the_reason_per_power_state():
    st = AC.record_measure({}, TURBO, _speed(0.8), False, "bench", OK_Q8)
    assert st["measured"][TURBO]["rtf_power"] == 0.8
    assert st["why"]["power"]["reason"] == "faster" and st["why"]["power"]["model"] == Q8
    assert st["why"]["battery"]["max_rtf"] == 0.4
    assert "text" not in json.dumps(st)


# ---------------------------------------------------------------- the benchmark (AC 1)

def test_bench_clips_fill_thirty_seconds():
    clips = [np.zeros(16000 * 5, dtype=np.float32)] * 3            # 15 s of sentences
    full = AC.fill_clips(clips, 30)
    assert sum(len(c) for c in full) / 16000 >= 30 and len(full) == 6
    assert AC.fill_clips([], 30) == []


def test_bench_measures_only_models_that_may_be_offered():
    assert AC.bench_models() == [TURBO]
    assert AC.bench_models(OK_Q8) == [TURBO, Q8]


def test_benchmark_runs_again_after_a_model_update():
    hub = lambda r: True        # noqa: E731
    st = AC.mark_bench({"measured": {TURBO: {"power": 5.0}}}, "measured")
    assert st["bench"]["models"] == [TURBO]
    assert AC.bench_due(st, hub) is None
    assert AC.bench_due(st, hub, OK_Q8) == "the speech models changed since the last measure"
    old = {"measured": {TURBO: {"power": 5.0}}, "bench": {"at": "2026-12-14T10:00:00+02:00", "result": "measured"}}
    assert AC.bench_due(old, hub) == "the speech models changed since the last measure"   # a PB-263 state


# ---------------------------------------------------------------- behind (AC 4)

def test_behind_turns_on_past_20_and_off_once_caught_up():
    flag = threading.Event()
    b = AC.Behind(flag=flag)
    assert [b.observe(n) for n in (5, 20)] == [None, None] and not flag.is_set()
    assert b.observe(21) == "on" and flag.is_set()
    assert [b.observe(n) for n in (30, 12, 3)] == [None, None, None] and flag.is_set()
    assert b.observe(AC.RULES["backlog"]["resume_secondary_at"]) == "off" and not flag.is_set()
    assert b.peak == 30 and b.times == 1


def test_behind_flag_is_shared_for_other_parts():
    b = AC.Behind()
    assert b.flag is AC.BEHIND and not AC.BEHIND.is_set()
    b.observe(25)
    assert AC.BEHIND.is_set()
    b.observe(0)
    assert not AC.BEHIND.is_set()


def test_call_numbers_for_status_and_telemetry():
    b = AC.Behind(flag=threading.Event())
    b.observe(7)
    n = AC.call_numbers({"audio_s": 100.0, "decode_s": 45.0}, b)
    assert n == {"asr_rtf": 0.45, "queue_peak": 7, "asr_behind": False}
    assert AC.call_numbers({"audio_s": 0.0, "decode_s": 0.0}, b)["asr_rtf"] is None


def test_translation_holds_while_behind_and_drains_at_the_end():
    import translate as TR
    behind = threading.Event()
    done = []
    w = TR.TranslateWorker(lambda t, s, d: "translated", lambda j, new: done.append(j["n"]), lambda t, d: True,
                           hold=behind.is_set)
    behind.set()
    w.start()
    w.submit({"text": "x one", "src": "en", "dst": "uk", "n": 1})
    time.sleep(0.8)
    assert done == []                                   # paused while transcription is behind
    behind.clear()
    deadline = time.monotonic() + 3
    while not done and time.monotonic() < deadline:
        time.sleep(0.05)
    assert done == [1]
    behind.set()
    w.submit({"text": "x two", "src": "en", "dst": "uk", "n": 2})
    w.stop(drain_s=3)                                    # End call: the held line is still translated
    assert done == [1, 2]


def test_transcriber_wires_behind_into_the_worker_status_and_translation():
    src = (SRC / "transcriber.py").read_text(encoding="utf-8")
    assert "behind = ASR.Behind()" in src
    assert re.search(r"behind_note\(behind\.observe\(segq\.qsize\(\)\)\)", src)
    # an idle worker (the queue emptied by a merge) still releases the flag
    assert re.search(r"except queue\.Empty:\s+behind_note\(behind\.observe\(0\)\)", src)
    assert "hold=behind.flag.is_set" in src
    assert "**ASR.call_numbers(asr_meter, behind)" in src
    assert "live translation pauses until it catches up" in src


def test_an_upgraded_pb263_state_shows_what_a_call_will_use():
    """A PB-263 file says pick Small and has no why; after the benchmark (a call's measure kept) the file says what
    resolve() uses now: the default, nothing lighter passed the accuracy check."""
    old = {"measured": {TURBO: {"power": 1.25, "battery": 1.25, "how": "call", "how_power": "call", "how_battery": "call"}},
           "pick": {"power": SMALL, "battery": SMALL}}
    st = AC.mark_bench(old, "measured")
    assert st["pick"] == {"power": TURBO, "battery": TURBO}
    assert st["why"]["power"]["reason"] == "no_offer" and st["why"]["power"]["rtf"] == 0.8
    assert AC.resolve(None, st, False, lambda x: True)["model"] == TURBO


# ---------------------------------------------------------------- telemetry (AC 5)

def test_usage_rules_and_app_send_asr_rtf_and_queue_peak():
    yaml = pytest.importorskip("yaml")
    ev = yaml.safe_load((REPO / "rules" / "usage.yaml").read_text(encoding="utf-8"))["events"]
    assert ev["call_ended"] == ["minutes", "asr_rtf", "queue_peak"]
    usage = (REPO / "app" / "Sources" / "LiveTipsCore" / "UsageLog.swift").read_text(encoding="utf-8")
    assert '"call_ended": ["minutes", "asr_rtf", "queue_peak"]' in usage
    engine = (REPO / "app" / "Sources" / "LiveTips" / "CallEngine.swift").read_text(encoding="utf-8")
    assert "SpeechModel.rtfBucket(lastAsrRtf)" in engine and "SpeechModel.queueBucket(lastQueuePeak)" in engine
    core = (REPO / "app" / "Sources" / "LiveTipsCore" / "SpeechModel.swift").read_text(encoding="utf-8")
    # PB-465: the server's bucket_rtf and bucket_queue (the app's own edges were dropped by the server)
    for b in ('"0-0.5"', '"0.5-1"', '"1-2"', '"2+"', '"21+"'):
        assert b in core, b


# ---------------------------------------------------------------- the WER tool for the Mac step (AC 3)

def test_wer_tool_reads_the_reference_calls_without_printing_text(capsys):
    import asr_model_wer as W
    sets = W.reference_sets()
    assert set(sets) == {"uk", "en", "mixed"}
    assert all(sets[k] for k in sets)
    assert {l for l, _ in sets["mixed"]} == {"uk", "en"}
    assert {l for l, _ in sets["en"]} == {"en"}
    capsys.readouterr()
    rows = {TURBO: {"uk": (9, 100), "en": (5, 100), "mixed": (8, 100)},
            Q8: {"uk": (10, 100), "en": (6, 100), "mixed": (8, 100)}}
    rep = W.report(rows, {TURBO: 0.5, Q8: 0.3}, TURBO)
    assert rep[Q8]["wer"] == {"uk": 10.0, "en": 6.0, "mixed": 8.0} and rep[Q8]["offer"] is True
    assert rep[Q8]["rtf"] == 0.3
    assert capsys.readouterr().out == ""
    for _, text in sets["uk"]:
        assert text not in json.dumps(rep, ensure_ascii=False)
