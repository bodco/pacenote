"""PB-263: live transcription keeps up on a slow Mac. The speech model comes from a measured benchmark (a lighter one
when the default runs slower than real time with headroom, never a heavier one on battery), a person can choose it in
Settings > Components, and a growing backlog makes the engine decode longer chunks (merged waiting segments) instead
of queueing; the model itself never changes during a call (owner W3). MLX is not needed: the decode is a fake with a
fixed cost per call, which is what Whisper's 30 s window costs whatever the segment length."""
import importlib.util
import json
import queue
import sys
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src"
sys.path.insert(0, str(SRC))

import asr_choice as AC  # noqa: E402

TURBO = "mlx-community/whisper-large-v3-turbo"
SMALL = "mlx-community/whisper-small-mlx"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb263", SRC / "transcriber.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb263"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- rules

def test_rules_mirror_the_yaml():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert [m["repo"] for m in doc["models"]] == [m["repo"] for m in AC.RULES["models"]]
    assert [m["label"] for m in doc["models"]] == [m["label"] for m in AC.RULES["models"]]
    for k in ("first_run", "backlog"):
        assert doc[k] == AC.RULES[k], k


def test_rules_are_sane():
    fr, bl = AC.RULES["first_run"], AC.RULES["backlog"]
    assert AC.RULES["models"][0]["repo"] == TURBO          # the default stays the heaviest
    assert fr["mode"] in ("pick", "recommend")
    assert fr["battery_min_speed_x"] >= fr["min_speed_x"] > 1.0   # headroom over real time, stricter on battery
    assert bl["degrade_at"] < 5 and bl["recover_at"] < bl["degrade_at"]
    assert bl["warn_at"] == 5


def test_swift_and_setup_know_the_same_models():
    swift = (REPO / "app" / "Sources" / "LiveTipsCore" / "SpeechModel.swift").read_text(encoding="utf-8")
    for m in AC.RULES["models"]:
        assert f'"{m["repo"]}"' in swift, m["repo"]


# ---------------------------------------------------------------- the pick (AC 1, AC 4)

def test_a_slow_default_picks_the_lighter_model():
    measured = {TURBO: {"power": 0.9}}                     # the tester's Air: slower than real time
    assert AC.pick(measured, on_battery=False) == SMALL


def test_a_fast_default_stays():
    assert AC.pick({TURBO: {"power": 6.0}}, on_battery=False) == TURBO


def test_headroom_counts_not_just_real_time():
    x = AC.RULES["first_run"]["min_speed_x"]
    assert AC.pick({TURBO: {"power": (1.0 + x) / 2}}, on_battery=False) == SMALL     # faster than real time, no headroom


def test_unmeasured_picks_the_default():
    assert AC.pick({}, on_battery=False) == TURBO


@pytest.mark.parametrize("speed", [0.5, 1.0, 1.5, 2.0, 2.2, 2.4, 2.6, 3.0, 5.0, 9.0])
def test_battery_never_picks_a_heavier_model_than_power(speed):
    repos = [m["repo"] for m in AC.RULES["models"]]
    for measured in ({TURBO: {"power": speed}}, {TURBO: {"power": speed, "battery": speed * 0.8}},
                     {TURBO: {"battery": speed}}, {TURBO: {"power": speed}, SMALL: {"power": speed * 3}},
                     {TURBO: {"power": speed, "battery": speed * 1.4}}):      # battery measured faster (two calls)
        on_power, on_batt = AC.pick(measured, on_battery=False), AC.pick(measured, on_battery=True)
        assert repos.index(on_batt) >= repos.index(on_power), (speed, measured)


def test_battery_measured_faster_than_power_still_picks_the_lighter_one():
    assert AC.pick({TURBO: {"power": 1.9, "battery": 2.6}}, on_battery=False) == SMALL
    assert AC.pick({TURBO: {"power": 1.9, "battery": 2.6}}, on_battery=True) == SMALL


def test_battery_uses_its_own_measurement_when_there_is_one():
    m = {TURBO: {"power": 5.0, "battery": 1.2}}
    assert AC.pick(m, on_battery=False) == TURBO
    assert AC.pick(m, on_battery=True) == SMALL


def test_measure_times_the_live_shape():
    clips = [np.zeros(16000 * 6, dtype=np.float32)] * 2       # 12 s of audio per pass
    calls = []

    def tr(a):
        calls.append(len(a))
        time.sleep(0.01)
    s = AC.measure(tr, clips, runs=3)
    assert len(calls) == 1 + 3 * 2                             # a warm-up, then every clip in every run
    assert 0 < s < 12 / 0.01                                   # 12 s of audio per pass, each pass at least 20 ms
    assert AC.measure(tr, [], 3) is None


def test_target_is_what_setup_downloads():
    assert AC.target({}) == TURBO
    assert AC.target({"choice": SMALL}) == SMALL
    assert AC.target({"measured": {TURBO: {"power": 2.2}}}) == SMALL      # on battery this Mac needs the lighter one
    assert AC.target({"measured": {TURBO: {"power": 9.0}}}) == TURBO


def test_pmset_parsing():
    assert AC.parse_pmset("Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t80%; discharging;") is True
    assert AC.parse_pmset("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged;") is False
    assert AC.parse_pmset("") is None


# ---------------------------------------------------------------- what a call uses

def _installed(*repos):
    return lambda r: r in repos


def test_resolve_measured_choice_when_installed():
    st = {"measured": {TURBO: {"power": 0.9}}}
    r = AC.resolve(None, st, False, _installed(TURBO, SMALL))
    assert (r["model"], r["source"]) == (SMALL, "measured")


def test_resolve_never_uses_a_model_that_is_not_on_this_mac():
    st = {"measured": {TURBO: {"power": 0.9}}}
    r = AC.resolve(None, st, False, _installed(TURBO))
    assert r["model"] == TURBO and r["wanted"] == SMALL and r["source"] == "default"


def test_resolve_person_choice_wins_over_the_measure():
    st = {"choice": TURBO, "measured": {TURBO: {"power": 0.9}}}
    r = AC.resolve(None, st, False, _installed(TURBO, SMALL))
    assert (r["model"], r["source"]) == (TURBO, "person")


def test_resolve_pinned_request_wins():
    r = AC.resolve(SMALL, {"choice": TURBO}, False, _installed(TURBO, SMALL))
    assert (r["model"], r["source"]) == (SMALL, "pinned")


def test_resolve_recommend_mode_only_recommends():
    rules = json.loads(json.dumps(AC.RULES))
    rules["first_run"]["mode"] = "recommend"
    r = AC.resolve(None, {"measured": {TURBO: {"power": 0.9}}}, False, _installed(TURBO, SMALL), rules)
    assert r["model"] == TURBO and r["wanted"] == SMALL


def test_resolve_on_battery_is_never_heavier_than_on_power():
    st = {"measured": {TURBO: {"power": 2.2}}}
    on_power = AC.resolve(None, st, False, _installed(TURBO, SMALL))["model"]
    on_batt = AC.resolve(None, st, True, _installed(TURBO, SMALL))["model"]
    assert (on_power, on_batt) == (TURBO, SMALL)


def test_state_file_roundtrip_and_a_broken_file(tmp_path):
    p = tmp_path / "asr_model.json"
    assert AC.load_state(p) == {}
    p.write_text("{not json", encoding="utf-8")
    assert AC.load_state(p) == {}
    st = AC.record_measure({}, TURBO, 0.93, on_battery=True, how="call")
    AC.save_state(p, st)
    back = AC.load_state(p)
    assert back["measured"][TURBO]["battery"] == 0.93 and back["measured"][TURBO]["how"] == "call"


def test_a_call_measure_is_not_replaced_by_the_benchmark():
    st = AC.record_measure({}, TURBO, 0.9, on_battery=True, how="call")
    assert AC.call_measured(st, TURBO, True) and not AC.call_measured(st, TURBO, False)
    st = AC.record_measure(st, TURBO, 4.0, on_battery=False, how="bench")
    assert AC.call_measured(st, TURBO, True)          # the power bench keeps the battery call measure


def test_installed_needs_weights(tmp_path):
    snap = tmp_path / ("models--" + SMALL.replace("/", "--")) / "snapshots" / "abc"
    snap.mkdir(parents=True)
    assert not AC.installed(SMALL, tmp_path)
    (snap / "weights.npz").write_bytes(b"x")
    assert AC.installed(SMALL, tmp_path)


def test_load_request_uses_the_resolved_model(T, tmp_path, monkeypatch):
    """The call (and through TAIL_CFG_KEYS its background tail) decodes with the model resolve() chose."""
    monkeypatch.setattr(T, "ROOT", tmp_path)
    monkeypatch.setattr(T, "CONTROL", tmp_path / "control")
    (tmp_path / "config.json").write_text(json.dumps({"model": TURBO}), encoding="utf-8")   # the shipped pin = default
    AC.save_state(tmp_path / "asr_model.json", {"measured": {TURBO: {"power": 0.9}}})
    monkeypatch.setattr(AC, "installed", lambda repo, hub=None: True)
    monkeypatch.setattr(AC, "on_battery", lambda: False)

    class A:
        from_control = False
        project_dir = str(tmp_path / "proj")
    for k in ("title", "slug", "prompt", "me_lang", "me_langs", "langs", "model", "prompter", "mic_device", "setup",
              "call_type", "hiring_role", "prompt_en", "prompt_uk", "stem_suffix"):
        setattr(A, k, None)
    cfg = T.load_request(A)
    assert cfg["model"] == SMALL and cfg["asr_model_source"] == "measured"
    assert "model" in T.TAIL_CFG_KEYS


def test_a_call_stores_its_measured_speed_for_the_next_pick(T, tmp_path):
    cfg = {"model": TURBO, "asr_model_source": "default", "on_battery": True}
    assert T.record_call_speed(cfg, {"audio_s": 10.0, "decode_s": 20.0}, tmp_path) is None     # too short to count
    assert T.record_call_speed(cfg, {"audio_s": 600.0, "decode_s": 650.0}, tmp_path) == pytest.approx(600 / 650)
    st = AC.load_state(tmp_path / "asr_model.json")
    assert st["measured"][TURBO]["battery"] == round(600 / 650, 2)
    assert AC.resolve(None, st, True, _installed(TURBO, SMALL))["model"] == SMALL
    text = (tmp_path / "asr_model.json").read_text(encoding="utf-8")
    assert set(json.loads(text)) == {"measured", "pick"}   # seconds only: no transcript text, no names
    assert json.loads(text)["pick"] == {"power": SMALL, "battery": SMALL}


# ---------------------------------------------------------------- the backlog (AC 2, AC 5)

_SEED = [0]


def _seg(T, ch, t0, secs=2.0):
    _SEED[0] += 1          # every segment its own audio: equal fake texts on both sides would be dropped as echo
    a = (np.random.default_rng(_SEED[0]).standard_normal(int(T.SR * secs)) * 0.05).astype(np.float32)
    return T.Segment(ch, t0, t0 + secs, a, voiced_s=secs - 0.2)


def test_merge_takes_the_waiting_run_of_one_channel(T):
    q = queue.Queue()
    t0 = 1_800_000_000.0
    for i in range(4):
        q.put(_seg(T, "them", t0 + i * 2.2))
    q.put(_seg(T, "me", t0 + 10))
    first = q.get()
    merged, extra = T.merge_waiting(first, q, max_s=20.0, gap_s=1.0)
    assert extra == 3 and merged.channel == "them"
    assert merged.t_start == first.t_start and abs(merged.t_end - (t0 + 3 * 2.2 + 2.0)) < 1e-6
    assert q.qsize() == 1 and q.get().channel == "me"
    for _ in range(extra):
        q.task_done()


def test_merge_respects_the_length_cap_and_the_gap(T):
    q = queue.Queue()
    t0 = 1_800_000_000.0
    q.put(_seg(T, "them", t0 + 2.1))
    q.put(_seg(T, "them", t0 + 9.0))          # a 4.9 s pause: another phrase, not glued
    merged, extra = T.merge_waiting(_seg(T, "them", t0), q, max_s=20.0, gap_s=1.0)
    assert extra == 1 and q.qsize() == 1
    merged, extra = T.merge_waiting(_seg(T, "them", t0), queue.Queue(), max_s=20.0, gap_s=1.0)
    assert extra == 0
    q2 = queue.Queue()
    q2.put(_seg(T, "them", t0 + 2.1, secs=2.0))
    merged, extra = T.merge_waiting(_seg(T, "them", t0, secs=2.0), q2, max_s=3.0, gap_s=1.0)
    assert extra == 0                         # 2 + 2 s is over the 3 s cap


def test_backlog_degrades_and_recovers_with_hysteresis(T):
    cfg = dict(T.DEFAULTS)
    base = (cfg["max_segment"], cfg["soft_segment"])
    b = AC.Backlog(cfg)
    assert b.observe(AC.RULES["backlog"]["degrade_at"] - 1) is None and not b.on
    assert b.observe(AC.RULES["backlog"]["degrade_at"]) == "on" and b.on
    assert cfg["max_segment"] > base[0] and cfg["soft_segment"] > base[1]
    assert b.observe(AC.RULES["backlog"]["degrade_at"] - 1) is None and b.on     # no flapping
    for _ in range(AC.RULES["backlog"]["recover_after"] - 1):
        assert b.observe(AC.RULES["backlog"]["recover_at"]) is None and b.on       # calm for a while first
    assert b.observe(AC.RULES["backlog"]["recover_at"]) == "off" and not b.on
    assert (cfg["max_segment"], cfg["soft_segment"]) == base


def _run_live(T, degrade: bool, n=60, every=0.7, cost=2.1):
    """A simulated clock (no sleeps, the same result under any load): the other side speaks a 2 s phrase every 0.7 s
    of call time (a fast talker, cut at short pauses), a decode costs 2.1 s whatever its length (the 30 s window of a
    slow Mac). -> (largest queue seen, segments decoded, decodes)."""
    q = queue.Queue()
    cfg = dict(T.DEFAULTS)
    backlog = AC.Backlog(cfg) if degrade else None
    t0 = 1_800_000_000.0
    segs = [_seg(T, "them", t0 + i * 2.1) for i in range(n)]
    clock, i, peak, n_segs, decodes = 0.0, 0, 0, 0, 0
    while i < n or not q.empty():
        while i < n and i * every <= clock:
            q.put(segs[i])
            i += 1
            peak = max(peak, q.qsize())
        if q.empty():
            clock = i * every
            continue
        seg, extra = T.next_segment(q.get(), q, backlog)
        clock += cost
        decodes += 1
        n_segs += extra + 1
        for _ in range(extra + 1):
            q.task_done()
    return peak, n_segs, decodes


def test_without_degrade_the_queue_grows_past_five(T):
    peak, _, decodes = _run_live(T, degrade=False)
    assert peak >= 5 and decodes == 60


def test_with_degrade_the_queue_stays_below_five_and_nothing_is_lost(T):
    peak, n_segs, decodes = _run_live(T, degrade=True)
    assert peak < 5, peak
    assert n_segs == 60                            # every segment was decoded, inside a longer chunk or alone
    assert decodes < 60


def test_recorded_backlog_stop_is_fast_and_all_lines_land(T, tmp_path):
    """AC 5 on top of PB-262: a recorded backlog of 20 waiting segments; the saved moment comes in under 3 s and the
    background tail writes a line for every segment."""
    state, control = tmp_path / "state", tmp_path / "control"
    state.mkdir()
    control.mkdir()
    out = tmp_path / "proj" / "live" / "2026-12-14-weekly-sync" / "2026-12-14-1000-weekly-sync.app.md"
    out.parent.mkdir(parents=True)
    out.write_text("# Live transcript: Weekly sync\n\n", encoding="utf-8")
    (control / "active.json").write_text("{}", encoding="utf-8")
    q = queue.Queue()
    t0 = 1_800_000_000.0
    for i in range(20):
        q.put(_seg(T, "them" if i % 2 else "me", t0 + i * 2.1))
    status = {"state": "recording", "lines": 0}
    cfg = dict(T.DEFAULTS, langs=["en"], me_lang="en", slug="weekly-sync")
    started = time.time()
    spool, items = T.tail_begin(state, control, out, q, T.TailInflight(), status, lambda: None, cfg, 4242)
    assert time.time() - started < 3.0
    assert status["state"] == "stopped" and len(items) == 20
    class Distinct(T.FakeWhisper):
        """Unrelated words per segment: the echo check (a mic line like a call line) never drops one."""
        def transcribe(self, audio, language, prompt):
            import hashlib
            h = hashlib.sha256(audio.tobytes()).hexdigest()
            return " ".join(h[i:i + 8] for i in range(0, 40, 8)) + f" ({len(audio) / T.SR:.1f}s)", language or self.langs[0]

    n = T.finish_tails(state, lambda c: Distinct(c))
    assert n == 1
    text = out.read_text(encoding="utf-8")
    assert text.count("(2.0s)") == 20
