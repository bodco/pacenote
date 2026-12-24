"""PB-378: voices come back once the computer is free again (rules/asr.yaml > speakers, call_measure).

- The call's own measure is a sliding window without the warm-up decodes and needs the slow state to hold: a slow
  start (0.60 for about 85 s) no longer holds the voices for the whole call, a stored bad value heals within the call.
- Two ways with hysteresis and a cap on switches; the held lines are tagged in order, one per step, during the call.
- A call on a loaded computer does not replace the measured speed in asr_model.json.
- A name given by hand to a line stays when its voice is tagged later; the invited people reach the window at once.
- PB-355's gain stays: a really slow computer holds the voices for the whole call.
Synthetic meters and voice prints only (Mike, Emily); no call text."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = Path(os.environ.get("PB378_SRC") or ROOT / "recorder/src/transcriber.py")   # PB378_SRC: run against an old copy
sys.path.insert(0, str(ROOT / "spikes/m0"))
sys.path.insert(0, str(ROOT / "recorder/src"))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb378", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb378"] = mod
    spec.loader.exec_module(mod)
    return mod


def run_meter(v, phases, phrase_s=5.0, meter=None):
    """Feed check() like the call loop: one decode per phrase of phrase_s seconds, at the RTF of each phase
    [(seconds of speech, rtf)]. -> the deferred state after every decode."""
    meter = meter if meter is not None else {"audio_s": 0.0, "decode_s": 0.0}
    states = []
    for secs, rtf in phases:
        for _ in range(int(round(secs / phrase_s))):
            meter["audio_s"] += phrase_s
            meter["decode_s"] += phrase_s * rtf
            states.append(v.check(meter))
    return states


def flips(states, start):
    n, prev = 0, start
    for s in states:
        n += s != prev
        prev = s
    return n


# ---------------------------------------------------------------- the measure

def test_a_slow_start_does_not_hold_the_voices_for_the_whole_call(T):
    """24.12: 0.60 in the first 85 s, then the model was busy 10 to 18 percent of the time."""
    v = T.AfterCallVoices(False)
    states = run_meter(v, [(70, 0.60), (1200, 0.15)])
    assert not states[-1], "the voices are live for the rest of the call"
    assert not any(states[-200:])


def test_a_bad_stored_value_heals_within_the_call(T):
    """asr_model.json said slow (a loaded earlier call): the call starts held and goes live once it measures itself."""
    v = T.AfterCallVoices(not T.voices_live(0.6))
    assert v.deferred
    states = run_meter(v, [(600, 0.15)])
    assert not states[-1]
    k = states.index(False)
    # the warm-up, a full window (its last decode counts), then fast_hold_s of speech
    assert 15 + 60 + 55 <= (k + 1) * 5 <= 15 + 60 + 60 + 10
    assert v.switches == 1


def test_a_slow_computer_keeps_the_pb355_gain(T):
    held = T.AfterCallVoices(not T.voices_live(0.6))
    assert all(run_meter(held, [(1800, 0.60)]))                 # never live on a really slow computer
    assert held.switches == 0
    v = T.AfterCallVoices(False)
    states = run_meter(v, [(1800, 0.60)])
    assert states[-1] and v.switches == 1
    k = states.index(True)
    assert (k + 1) * 5 <= 15 + 60 + 30 + 5                     # held within about 2 minutes of speech


def test_on_the_mac_voices_are_always_live_as_in_0_35_1(T):
    """Owner decision (24.12): PB-355's postponing never applies on the Mac, neither from the stored speed nor from
    the call's own measure."""
    assert not T.voices_may_wait("darwin")
    assert T.voices_may_wait("win32") and T.voices_may_wait("linux")
    v = T.AfterCallVoices(not T.voices_live(0.9), allow=T.voices_may_wait("darwin"))
    assert not v.deferred
    assert not any(run_meter(v, [(1800, 0.9)]))
    assert v.switches == 0 and not v.pending()
    assert v.steady["audio_s"] == pytest.approx(1800 - 15)      # the speed is still measured, without the warm-up


def test_a_fast_computer_stays_live(T):
    v = T.AfterCallVoices(False)
    assert not any(run_meter(v, [(1800, 0.12)]))
    assert v.switches == 0


def test_a_short_spike_does_not_hold_the_voices(T):
    v = T.AfterCallVoices(False)
    states = run_meter(v, [(300, 0.15), (20, 1.2), (600, 0.15)])
    assert not any(states)


def test_hysteresis_between_the_bars(T):
    """At 0.27 (between live_on_rtf 0.25 and live_max_rtf 0.3) nothing switches, either way."""
    live, held = T.AfterCallVoices(False), T.AfterCallVoices(True)
    assert not any(run_meter(live, [(900, 0.27)]))
    assert all(run_meter(held, [(900, 0.27)]))


def test_a_flapping_computer_switches_a_few_times_and_ends_held(T):
    v = T.AfterCallVoices(False)
    states = run_meter(v, [(120, 0.7), (150, 0.1)] * 12)
    assert flips(states, False) == v.switches <= T.VOICE_RULES["max_switches"]
    assert states[-1], "after the cap the voices wait: the PB-355 gain wins on a computer that keeps changing"


def test_the_warm_up_decodes_are_left_out(T):
    v = T.AfterCallVoices(False)
    meter = {"audio_s": 15.0, "decode_s": 60.0}                # the first decodes after the model load: 4 x real time
    v.check(meter)
    assert v.steady == {"audio_s": 0.0, "decode_s": 0.0}
    assert not any(run_meter(v, [(900, 0.15)], meter=meter))
    assert v.steady["audio_s"] == pytest.approx(900.0)
    assert v.steady["decode_s"] / v.steady["audio_s"] == pytest.approx(0.15)


def test_the_choice_is_final_at_end_call(T):
    v = T.AfterCallVoices(True)
    v.start(None)
    assert all(run_meter(v, [(600, 0.1)]))


# ---------------------------------------------------------------- the held lines during the call

def vec(i):
    x = np.zeros(16)
    x[i] = 1.0
    return x


MIKE, EMILY = 0.5, -0.5


def audio(level, seconds):
    return np.full(int(seconds * 16000), level, dtype=np.float32)


class Emb:
    def __init__(self):
        self.calls = 0

    def __call__(self, a):
        self.calls += 1
        return vec(0) if float(np.mean(a)) > 0 else vec(1)


def tracker(T, tmp_path, cfg=None, emit=None):
    return T.SpeakerTracker(cfg or {}, tmp_path / "call.speakers.json", emit=emit)


LINES = [("10:00:00", MIKE, 6.0), ("10:00:08", EMILY, 7.0), ("10:00:16", MIKE, 5.0), ("10:00:22", EMILY, 0.6)]


def secs(t):
    h, m, s = (int(x) for x in t.split(":"))
    return 3600 * h + 60 * m + s


def test_held_lines_are_tagged_in_order_one_per_step(T, tmp_path):
    v = T.AfterCallVoices(True)
    for t, lv, d in reversed(LINES):                          # held in any order, tagged by time
        v.hold(t, secs(t), secs(t) + d, audio(lv, d) if d >= 1 else None, d, "words")
    sp, emb, seen = tracker(T, tmp_path), Emb(), []
    orig = sp.observe_late
    sp.observe_late = lambda t, *a: (seen.append(t), orig(t, *a))[1]
    assert v.pending()
    assert v.step(emb, sp) and seen == ["10:00:00"] and emb.calls == 1     # one line per step
    while v.step(emb, sp):
        pass
    assert seen == [t for t, _, _ in LINES] and not v.pending()
    mike, emily = sp.label("10:00:00", None), sp.label("10:00:08", None)
    assert mike and emily and mike != emily
    assert sp.label("10:00:16", None) == mike and sp.label("10:00:22", None) == mike    # the short line inherits


def test_the_catch_up_waits_while_segments_wait_and_stops_when_held_again(T, tmp_path):
    v = T.AfterCallVoices(True)
    for t, lv, d in LINES:
        v.hold(t, secs(t), secs(t) + d, audio(lv, d) if d >= 1 else None, d, "words")
    v.deferred = False
    sp, emb, busy = tracker(T, tmp_path), Emb(), [3]

    def idle():
        busy[0] -= 1
        return busy[0] < 0

    def wait(_s):
        if emb.calls == 2:
            v.deferred = True                                  # the computer got busy again
    v.catch_up(emb, sp, idle, wait=wait)
    assert emb.calls == 2 and len(v.items) == 2                # nothing while segments waited; stopped when held
    v.start(emb)
    assert v.finish(sp) == 2                                  # the rest is tagged after End call
    assert sp.label("10:00:16", None) == sp.label("10:00:00", None)


def test_a_call_that_ended_live_still_tags_its_held_lines(T, tmp_path):
    v = T.AfterCallVoices(True)
    v.hold("10:00:00", 0.0, 6.0, audio(MIKE, 6.0), 6.0, "words")
    v.deferred = False                                         # live again, the catch-up did not get to it
    emb = Emb()
    v.start(emb)
    assert v.thread is not None
    assert v.finish(tracker(T, tmp_path)) == 1 and emb.calls == 1


# ---------------------------------------------------------------- the stored speed

REPO_M = "mlx-community/whisper-large-v3-turbo"


def stored(tmp_path):
    return json.loads((tmp_path / "asr_model.json").read_text(encoding="utf-8"))["measured"][REPO_M]["power"]


def test_a_loaded_call_does_not_replace_the_stored_speed_and_a_free_one_heals_it(T, tmp_path):
    (tmp_path / "asr_model.json").write_text(json.dumps({"measured": {REPO_M: {"power": 5.0}}}), encoding="utf-8")
    cfg = {"model": REPO_M, "on_battery": False}
    clock = [0.0]
    busy = T.HostLoad(loadavg=lambda: (12.0, 0, 0), cores=8, clock=lambda: clock[0])
    for _ in range(10):
        busy.sample()
        clock[0] += 10
    assert busy.busy() and busy.per_core() == pytest.approx(1.5)
    assert T.record_call_speed(cfg, {"audio_s": 300.0, "decode_s": 180.0}, tmp_path, load=busy) is None
    assert stored(tmp_path) == 5.0                             # the builds' 0.60 is not kept
    free = T.HostLoad(loadavg=lambda: (2.0, 0, 0), cores=8, clock=lambda: clock[0])
    free.sample()
    assert free.busy() is False
    assert T.record_call_speed(cfg, {"audio_s": 300.0, "decode_s": 45.0}, tmp_path, load=free) == pytest.approx(300 / 45)
    assert stored(tmp_path) == pytest.approx(6.67, abs=0.01)


def test_a_short_call_loaded_only_at_its_start_is_not_stored(T, tmp_path):
    """The 24.12 shape on a short call: builds in the first 85 s (and the 1-minute average after them), then free."""
    clock, load = [0.0], [12.0]
    h = T.HostLoad(loadavg=lambda: (load[0], 0, 0), cores=8, clock=lambda: clock[0])
    for i in range(24):                                        # a 4-minute call, a sample every 10 s
        load[0] = 12.0 if i < 10 else 2.0
        h.sample()
        clock[0] += 10
    assert h.per_core() < 1.0                                   # a median would call it free
    assert h.busy()
    (tmp_path / "asr_model.json").write_text(json.dumps({"measured": {REPO_M: {"power": 5.0}}}), encoding="utf-8")
    assert T.record_call_speed({"model": REPO_M}, {"audio_s": 200.0, "decode_s": 80.0}, tmp_path, load=h) is None
    assert stored(tmp_path) == 5.0


def test_a_catch_up_step_never_shows_an_old_line_as_now_speaking(T, tmp_path):
    v = T.AfterCallVoices(False)
    v.hold("10:00:00", 0.0, 6.0, audio(MIKE, 6.0), 6.0, "words")
    sp = tracker(T, tmp_path)
    assert v.step(Emb(), sp)
    assert sp.label("10:00:00", None) and sp.now_info is None


def test_a_bad_stored_value_is_replaced_by_the_next_free_call(T, tmp_path):
    """The model choice reads the same value (asr_choice pick): a loaded call's figure would also move it."""
    (tmp_path / "asr_model.json").write_text(json.dumps({"measured": {REPO_M: {"power": 1.67}}}), encoding="utf-8")
    cfg = {"model": REPO_M, "on_battery": False}
    assert T.stored_rtf(cfg, tmp_path) == pytest.approx(0.6, abs=0.01)
    free = T.HostLoad(loadavg=lambda: (1.0, 0, 0), cores=8)
    free.sample()
    T.record_call_speed(cfg, {"audio_s": 600.0, "decode_s": 90.0}, tmp_path, load=free)
    assert T.voices_live(T.stored_rtf(cfg, tmp_path))


def test_without_a_load_average_the_measure_is_stored_as_before(T, tmp_path):
    h = T.HostLoad(loadavg=None, cores=4)
    h.la = None                                                # Windows: no os.getloadavg
    h.sample()
    assert h.busy() is None
    cfg = {"model": REPO_M, "on_battery": False}
    assert T.record_call_speed(cfg, {"audio_s": 120.0, "decode_s": 30.0}, tmp_path, load=h) == pytest.approx(4.0)


def test_rules_mirror_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((ROOT / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["speakers"] == T.VOICE_RULES
    assert doc["call_measure"] == T.MEASURE_RULES
    r = T.VOICE_RULES
    assert r["live_on_rtf"] < r["live_max_rtf"]               # hysteresis: back to live is stricter
    assert r["max_switches"] >= 2


# ---------------------------------------------------------------- the window and the hand names

def test_a_name_given_by_hand_stays_when_its_voice_is_tagged_later(T, tmp_path):
    sp = tracker(T, tmp_path)
    out = tmp_path / "call.md"
    out.write_text("[10:00:00] Them (en): hello there\n[10:00:08] Them (en): we start Monday\n", encoding="utf-8")
    T.LINE_EDITS["who"].clear()
    try:
        T.LINE_EDITS["who"][("10:00:08", "we start Monday")] = "Emily"     # the PM said who it was, in the call
        v = T.AfterCallVoices(True)
        v.hold("10:00:00", 0.0, 6.0, audio(MIKE, 6.0), 6.0, "hello there")
        v.hold("10:00:08", 8.0, 14.0, audio(MIKE, 6.0), 6.0, "we start Monday")
        v.start(Emb())
        v.finish(sp)                                          # its voice is tagged after the call (Speaker 1)
        assert T.apply_line_edits(out) == 1
        rows = sp.finalize(out, "Them", keep=T.hand_names()).read_text(encoding="utf-8").splitlines()
    finally:
        T.LINE_EDITS["who"].clear()
    assert rows[1].startswith("[10:00:08] Emily (en):"), rows
    assert rows[0].startswith("[10:00:00] Speaker 1 (en):"), rows


def test_the_invited_people_reach_the_window_before_any_voice(T, tmp_path):
    sp = tracker(T, tmp_path, cfg={"participants": ["Mike T.", "Emily R."]})
    sp.publish()
    d = json.loads((tmp_path / "call.speakers.json").read_text(encoding="utf-8"))
    assert {r["name"] for r in d["roster"] if r["src"] == "invited"} == {"Mike T.", "Emily R."}
    assert d["clusters"] == {}


NODE_SCRIPT = r"""
const path = require('path');
const root = process.argv[1];
const SPK = require(path.join(root, 'app/Resources/tips/speakers.js'));
const { Feed } = require(path.join(root, 'app/Resources/tips/feed.js'));
const esc = (s) => String(s);
const t = { speakersH: 'Speakers', mins: (o) => `${o.m} min`, toName: 'to name', secsSpoken: (o) => `${o.s} s`,
  spkWait: 'Voices are named later', spkCount: (o) => `${o.n}`, whoName: 'Name', more: 'More', notNow: 'Not now',
  samePerson: 'Same', lastSaid: 'Last' };
const base = { speakers: {}, spkPrompt: 15, ui: { spkOpen: null, spkCard: null, spkSnooze: {} } };
let last = null;
const f = new Feed({ setState: (s) => { last = s; }, tr: (k) => k, now: () => 0 });
f.setStatus({ state: 'recording', speakers_after_call: true });
const waitOn = last.speakersWait;
f.setStatus({ state: 'recording', speakers_after_call: false });
const waitOff = last.speakersWait;
f.setStatus({ state: 'stopped', speakers_after_call: true });
const waitEnded = last.speakersWait;
console.log(JSON.stringify({
  waitOn, waitOff, waitEnded,
  empty: SPK.block(Object.assign({}, base), t, esc),
  waiting: SPK.block(Object.assign({}, base, { speakersWait: true }), t, esc),
  collapsed: SPK.block(Object.assign({}, base, { speakersWait: true, ui: Object.assign({}, base.ui, { spkCollapsed: true }) }), t, esc),
  named: SPK.block(Object.assign({}, base, { speakersWait: true, speakers: { S1: { name: 'Mike T.', seconds: 90, side: 'client' } } }), t, esc),
}));
"""


def test_the_speakers_bar_stays_with_one_line_while_voices_wait():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    r = subprocess.run([node, "-e", NODE_SCRIPT, str(ROOT)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d["waitOn"] is True and d["waitOff"] is False and d["waitEnded"] is False
    assert d["empty"] == ""                                    # nothing to show and nothing held: no bar, as before
    assert 'class="spkbar' in d["waiting"] and d["waiting"].count("spk-wait") == 1
    assert "Voices are named later" in d["waiting"] and "spk-chips" not in d["waiting"]
    assert "spk-wait" in d["collapsed"]
    assert "Mike T." in d["named"] and "spk-wait" in d["named"]


def test_the_window_strings_exist_in_both_languages():
    src = (ROOT / "app/Resources/tips/tips.js").read_text(encoding="utf-8")
    assert src.count("spkWait:") == 2


def test_light_mode_holds_the_voices_for_the_whole_call(T):
    """Light (PB-354) says "a call keeps the mode it started with": a fast computer does not bring the voices back."""
    v = T.AfterCallVoices(True, pinned=True)
    assert all(run_meter(v, [(600, 0.1)]))
    assert v.switches == 0 and v.steady["audio_s"] > 0         # the next call still learns this computer's speed
    assert not any(run_meter(T.AfterCallVoices(True, allow=False, pinned=True), [(600, 0.9)]))   # never on the Mac


def test_no_function_of_the_call_loop_is_defined_twice():
    """The voices' go_live was replaced by the standby go_live(why) further down in main(): the thread that starts the
    live voices died with a TypeError and every line stayed held until End call."""
    import ast
    import collections
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")

    def own(body):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield n.name
            elif not isinstance(n, ast.ClassDef):
                for f in ("body", "orelse", "finalbody"):
                    yield from own(getattr(n, f, None) or [])
                for h in getattr(n, "handlers", None) or []:
                    yield from own(h.body)
    twice = [k for k, c in collections.Counter(own(main.body)).items() if c > 1]
    assert twice == []
