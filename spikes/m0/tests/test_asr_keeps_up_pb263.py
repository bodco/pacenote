"""PB-263: live transcription keeps up on a slow Mac. The speech model comes from a measured benchmark (a lighter one
when the default runs slower than real time with headroom, never a heavier one on battery), a person can choose it in
Settings > Components, and a growing backlog makes the engine decode longer chunks (merged waiting segments) instead
of queueing; the model itself never changes during a call (owner W3). MLX is not needed: the decode is a fake with a
fixed cost per call, which is what Whisper's 30 s window costs whatever the segment length."""
import copy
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


@pytest.fixture(autouse=True)
def small_offered(request, monkeypatch):
    """PB-271: a lighter model is picked by itself only once its WER on the reference calls passed (rules offer). These
    PB-263 tests keep their meaning with Small as an offered model, as if a Mac had measured it within 1 point; the
    shipped table (PB-342: measured, q4 offered, Small not) is tested in test_asr_too_slow_pb342.py."""
    if request.node.name.startswith("test_rules_"):
        return
    r = copy.deepcopy(AC.RULES)
    for m in r["models"]:
        m["wer"] = {"uk": 9.0, "en": 5.0, "mixed": 8.0}
        # PB-342: the shipped q4 is verified now; these tests keep Turbo and Small as the only models a Mac measured
        m["verified"] = m["repo"] in (TURBO, SMALL)
    monkeypatch.setattr(AC, "RULES", r)
    monkeypatch.setattr(AC, "rules_for", lambda platform=None: r)   # W4: these are the Mac's rules on every platform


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
    assert 0 < fr["battery_max_rtf"] <= fr["max_rtf"] < 1.0      # headroom over real time, stricter on battery (PB-271)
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
    x = 1 / AC.RULES["first_run"]["max_rtf"]           # PB-271: the bar is a real-time factor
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
    # PB-271: power 1.5x is RTF 0.67, over the 0.6 bar; battery 2.6x is RTF 0.38, within its 0.4 bar
    assert AC.pick({TURBO: {"power": 1.5, "battery": 2.6}}, on_battery=False) == SMALL
    assert AC.pick({TURBO: {"power": 1.5, "battery": 2.6}}, on_battery=True) == SMALL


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
    assert set(json.loads(text)) == {"measured", "pick", "why"}   # seconds only: no transcript text, no names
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


def _run_live(T, degrade: bool, n=60, every=0.7, cost=2.1, channels=lambda i: "them", step=2.1, on_decode=None):
    """A simulated clock (no sleeps, the same result under any load): a 2 s phrase every `step` s of speech arrives
    every `every` s of call time (a fast talker, cut at short pauses), a decode costs `cost` s whatever its length (the
    30 s window of a slow Mac). `channels(i)` is the side of phrase i. -> (largest queue seen, segments decoded,
    decodes)."""
    q = queue.Queue()
    cfg = dict(T.DEFAULTS)
    backlog = AC.Backlog(cfg) if degrade else None
    t0 = 1_800_000_000.0
    segs = [_seg(T, channels(i), t0 + i * step) for i in range(n)]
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
        if on_decode is not None:
            on_decode(seg, extra)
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


# ---------------------------------------------------------------- fix round 2

ALTERNATE = lambda i: "them" if i % 2 else "me"          # noqa: E731
PAIRS = lambda i: "them" if (i // 2) % 2 else "me"       # noqa: E731


@pytest.mark.parametrize("channels", [ALTERNATE, PAIRS], ids=["alternate", "pairs"])
@pytest.mark.parametrize("cost", [2.15, 2.4])           # the tester's Air (0.93x) and a slower one
def test_a_conversation_at_talking_pace_keeps_the_queue_below_five(T, channels, cost):
    """Review r2 blocker 1 (the reviewer's run): a 2 s phrase every 2.1 s, both sides in turn, 300 phrases."""
    peak, n_segs, decodes = _run_live(T, degrade=True, n=300, every=2.1, cost=cost, channels=channels)
    assert peak < 5, peak
    assert n_segs == 300 and decodes < 300
    peak_off, _, _ = _run_live(T, degrade=False, n=300, every=2.1, cost=cost, channels=channels)
    assert peak_off >= 5                                   # without longer chunks the same talk queues up


@pytest.mark.parametrize("channels", [ALTERNATE, PAIRS], ids=["alternate", "pairs"])
def test_a_fast_talker_on_both_sides_does_not_grow_the_queue(T, channels):
    """Speech arriving three times faster than this Mac decodes it, both sides in turn: each side is one decode per
    round, so the queue holds about one round of both sides and stays there however long the call is (without longer
    chunks it grows with the call)."""
    p60, n60, _ = _run_live(T, degrade=True, n=60, channels=channels)
    p300, n300, _ = _run_live(T, degrade=True, n=300, channels=channels)
    off60, _, _ = _run_live(T, degrade=False, n=60, channels=channels)
    off300, _, _ = _run_live(T, degrade=False, n=300, channels=channels)
    assert (n60, n300) == (60, 300)
    assert p300 <= p60 < 10, (p60, p300)
    assert off300 > off60 > 4 * p60


def _run_echo(T, degrade: bool, n: int, every: float, cost: float):
    """The call heard on the mic too: every phrase comes on both sides at the same moment (two segments per phrase),
    one phrase every `every` s, a decode of `cost` s. -> (largest queue, segments decoded)."""
    q = queue.Queue()
    backlog = AC.Backlog(dict(T.DEFAULTS)) if degrade else None
    t0 = 1_800_000_000.0
    clock, i, peak, done = 0.0, 0, 0, 0
    while i < n or not q.empty():
        while i < n and i * every <= clock:
            for ch in ("them", "me"):
                q.put(_seg(T, ch, t0 + i * 2.1))
            i += 1
            peak = max(peak, q.qsize())
        if q.empty():
            clock = i * every
            continue
        _, extra = T.next_segment(q.get(), q, backlog)
        clock += cost
        done += extra + 1
        for _ in range(extra + 1):
            q.task_done()
    return peak, done


@pytest.mark.parametrize("every", [2.1, 1.0])
def test_the_call_heard_on_the_mic_does_not_grow_the_queue(T, every):
    """The reviewer's real case (no headphones): two segments per phrase, the tester's Air (a decode of 2.15 s), so
    twice the work of one side. Each side is one decode per round, so the queue holds about one round of both sides
    (6 at talking pace, 10 with a phrase a second: measured, pinned here) and does not grow with the call; without
    longer chunks it grows with every phrase. Under 5 here needs the lighter model (AC 1), not longer chunks."""
    on60, _ = _run_echo(T, True, 60, every, 2.15)
    on, done = _run_echo(T, True, 300, every, 2.15)
    off, _ = _run_echo(T, False, 300, every, 2.15)
    assert done == 600 and off > 4 * on
    assert on <= on60 + 1                                  # bounded: the same at 2 and at 10 minutes of talk
    assert on <= (6 if every >= 2.1 else 10), on


def test_merge_takes_this_side_from_anywhere_in_the_queue_and_keeps_the_other_in_order(T):
    q = queue.Queue()
    t0 = 1_800_000_000.0
    segs = [_seg(T, "them" if i % 2 else "me", t0 + i * 2.1) for i in range(1, 8)]   # them, me, them, ...
    for s in segs:
        q.put(s)
    first = _seg(T, "me", t0)
    merged, extra = T.merge_waiting(first, q, max_s=24.0, gap_s=1.5)
    assert merged.channel == "me" and extra == 3                    # every waiting "me" phrase: the "them" turns
    assert [s.channel for s in q.queue] == ["them"] * 4             # between them are speech, not a pause
    assert [s.t_start for s in q.queue] == sorted(s.t_start for s in q.queue)
    for _ in range(extra):
        q.task_done()


def test_a_real_pause_still_ends_the_run_with_the_other_side_waiting(T):
    q = queue.Queue()
    t0 = 1_800_000_000.0
    q.put(_seg(T, "them", t0 + 2.1, secs=0.5))          # a short reply, then 4.6 s of silence
    q.put(_seg(T, "me", t0 + 7.2))
    merged, extra = T.merge_waiting(_seg(T, "me", t0), q, max_s=24.0, gap_s=1.5)
    assert extra == 0 and q.qsize() == 2


def _words(audio) -> str:
    """A fake decode that says which phrases a chunk holds: phrase k's audio is the constant k / 1000 (the pause
    padding is 0), so a merged chunk reads as its phrases in order, like Whisper on the glued audio."""
    ids = []
    for v in np.round(np.asarray(audio) * 1000).astype(int):
        if v and (not ids or ids[-1] != v):
            ids.append(int(v))
    return " ".join(f"alpha{k} bravo{k} charlie{k}" for k in ids)


def _phrase(T, ch, k, t0, secs=2.0):
    return T.Segment(ch, t0, t0 + secs, np.full(int(T.SR * secs), k / 1000, dtype=np.float32), voiced_s=secs - 0.2)


def test_the_call_heard_on_the_mic_is_merged_over_the_same_span_so_the_echo_is_dropped(T, tmp_path):
    """Review r2 (advisor): without headphones the mic hears the call, the same phrase is on both sides. Both sides
    merge, and the mic's run stops where the call's run ended, so the transcript's echo check still drops it."""
    q = queue.Queue()
    cfg = dict(T.DEFAULTS)
    backlog = AC.Backlog(cfg)
    backlog.observe(AC.RULES["backlog"]["degrade_at"])
    t0 = 1_800_000_000.0
    for k in range(1, 31):                               # 30 phrases, each on both sides at the same moment
        for ch in ("them", "me"):
            q.put(_phrase(T, ch, k, t0 + k * 2.1))
    out = tmp_path / "t.md"
    w = T.Writer(out, cfg, "")
    decodes = 0
    while not q.empty():
        seg, extra = T.next_segment(q.get(), q, backlog)
        decodes += 1
        w.add(T.Line(seg.channel, seg.t_start, "en", _words(seg.audio)))
        for _ in range(extra + 1):
            q.task_done()
    w.close("")
    rows = [r for r in out.read_text(encoding="utf-8").splitlines() if r.strip()]
    assert decodes < 60
    assert rows and all(cfg["them_label"] in r for r in rows), rows      # no mic line: every one was an echo
    text = " ".join(rows)
    assert all(f"alpha{k} " in text for k in range(1, 31))               # and every phrase is in the transcript


def test_end_call_with_a_merged_chunk_in_hand_loses_nothing(T, tmp_path):
    """AC 5 with longer chunks on: the worker holds a merged chunk at End call; it goes to the spool whole, the saved
    moment still comes at once, and every phrase lands in the transcript."""
    state, control = tmp_path / "state", tmp_path / "control"
    state.mkdir()
    control.mkdir()
    out = tmp_path / "proj" / "live" / "2026-12-14-weekly-sync" / "2026-12-14-1000-weekly-sync.app.md"
    out.parent.mkdir(parents=True)
    out.write_text("# Live transcript: Weekly sync\n\n", encoding="utf-8")
    (control / "active.json").write_text("{}", encoding="utf-8")
    q = queue.Queue()
    t0 = 1_800_000_000.0
    for k in range(1, 21):
        q.put(_phrase(T, "them" if k % 2 else "me", k, t0 + k * 2.1))
    cfg = dict(T.DEFAULTS, langs=["en"], me_lang="en", slug="weekly-sync")
    backlog = AC.Backlog(dict(cfg))
    backlog.observe(AC.RULES["backlog"]["degrade_at"])
    inflight = T.TailInflight()
    seg, extra = T.next_segment(q.get(), q, backlog)     # what the worker holds when End call comes
    assert extra > 0
    inflight.take(seg)
    status = {"state": "recording", "lines": 0}
    started = time.time()
    spool, items = T.tail_begin(state, control, out, q, inflight, status, lambda: None, cfg, 4242)
    assert time.time() - started < 3.0 and status["state"] == "stopped"
    assert status["tail_pending"] == len(items) + 1 == 20 - extra   # the merged chunk is one spooled item
    assert q.unfinished_tasks == extra + 1                # the worker's own count: done when it lets go
    for _ in range(extra + 1):
        q.task_done()
    q.join()

    class Phrases(T.FakeWhisper):
        def transcribe(self, audio, language, prompt):
            return _words(audio), language or self.langs[0]

    assert T.finish_tails(state, lambda c: Phrases(c)) == 1
    text = out.read_text(encoding="utf-8")
    assert all(f"alpha{k} " in text for k in range(1, 21)), text


def test_the_call_speed_counts_merged_chunks_per_phrase(T):
    """Review r2 blocker 2: a Mac that is behind decodes merged chunks almost all the call; their speed still counts,
    as if each phrase were decoded alone, so the model never looks faster and the measure reaches call_min_audio_s."""
    m = {}
    T.meter_add(m, 2.0, 2.4, 1)
    assert m["audio_s"] / m["decode_s"] == pytest.approx(2.0 / 2.4)
    T.meter_add(m, 20.0, 2.4, 10)                         # ten 2 s phrases in one decode of about the same cost
    assert m["audio_s"] / m["decode_s"] == pytest.approx(2.0 / 2.4)
    meter = {}
    _run_live(T, degrade=True, n=300, every=2.1, cost=2.4, channels=ALTERNATE,
              on_decode=lambda seg, extra: T.meter_add(meter, getattr(seg, "phrases_s", seg.duration), 2.4, extra + 1))
    assert meter["audio_s"] == pytest.approx(300 * 2.0)   # the phrases only: the glued pauses are not speech
    assert meter["audio_s"] >= AC.RULES["first_run"]["call_min_audio_s"]
    assert meter["audio_s"] / meter["decode_s"] == pytest.approx(2.0 / 2.4)   # the live speed, merged or not


def test_a_file_keeps_the_full_model_on_a_slow_mac(T, tmp_path, monkeypatch):
    """Review r2 blocker 3: a recording from a file has no real time to keep up with (W3: quality wins)."""
    import importlib
    import types
    monkeypatch.setattr(T, "ROOT", tmp_path)
    monkeypatch.setattr(AC, "installed", lambda repo, hub=None: True)
    monkeypatch.setattr(AC, "on_battery", lambda: True)
    AC.save_state(tmp_path / "asr_model.json", {"measured": {TURBO: {"power": 0.9, "battery": 0.9}}})
    fromfile = importlib.import_module("fromfile")
    seen = []

    class Stop(Exception):
        pass

    def resolve_model(cfg, requested=None, **kw):
        T.resolve_model(cfg, requested, **kw)
        seen.append(cfg["model"])
        raise Stop
    fake = types.SimpleNamespace(DEFAULTS=T.DEFAULTS, ROOT=tmp_path, resolve_model=resolve_model)
    args = types.SimpleNamespace(langs="en", model=None)
    with pytest.raises(Stop):
        fromfile.run(args, fake)
    assert seen == [TURBO]                                 # a call on this Mac would take Small
    assert T.resolve_model(dict(T.DEFAULTS))["model"] == SMALL
    AC.save_state(tmp_path / "asr_model.json", {"choice": SMALL})
    assert T.resolve_model(dict(T.DEFAULTS), live=False)["model"] == SMALL      # the person's choice counts
    AC.save_state(tmp_path / "asr_model.json", {"choice": "auto", "measured": {TURBO: {"battery": 0.5}}})
    assert T.resolve_model(dict(T.DEFAULTS), SMALL, live=False)["model"] == SMALL   # --model still pins it


def test_an_updated_mac_is_due_for_the_benchmark_once():
    """Review r2 blocker 2: a Mac that had Turbo before PB-263 never ran install:whisper again; setup.sh check:whisper
    asks asr_choice whether the benchmark is due and marks its OK line, the refresh after the update runs it once."""
    both, only_turbo = _installed(TURBO, SMALL), _installed(TURBO)
    assert AC.bench_due({}, only_turbo)                                       # updated: never measured
    st = AC.mark_bench(AC.record_measure({}, TURBO, 6.0, False, "bench"), "measured")
    assert AC.bench_due(st, only_turbo) is None                               # a fast Mac: nothing more
    slow = AC.record_measure({}, TURBO, 0.93, True, "call")                   # the tester's Air after a call
    assert "Small" in AC.bench_due(AC.mark_bench(slow, "measured"), only_turbo)   # Small is wanted and missing
    assert AC.bench_due(AC.mark_bench(slow, "measured"), both) is None
    assert AC.bench_due(AC.mark_bench({}, "no speech synthesis"), only_turbo) is None   # tried: not every update
    sh = (REPO / "app" / "Resources" / "setup.sh").read_text(encoding="utf-8")
    swift = (REPO / "app" / "Sources" / "LiveTipsCore" / "SpeechModel.swift").read_text(encoding="utf-8")
    assert ('"' + AC.MEASURE_MARK + '"') in swift and (AC.MEASURE_MARK + '"') in sh
    assert 'asr_choice.py" check' in sh
