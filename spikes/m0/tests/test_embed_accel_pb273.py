"""PB-273: bge-m3 on the Neural Engine or the GPU (CoreML) with the CPU path as fallback, an indexer CPU budget that is
actually held (the pacer sleeps in proportion to the CPU the indexer and the embedding server spent), and a settle rule
(a file still being written is indexed once after it settles, not on every change)."""
import importlib.util
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
np = pytest.importorskip("numpy")

from livetips_m0 import embed_server as E  # noqa: E402
from livetips_m0 import gentle as G  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import store as ST  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
SEM = REPO / "recorder" / "src" / "semantic.py"


def semantic():
    if str(SEM.parent) not in sys.path:
        sys.path.insert(0, str(SEM.parent))          # semantic.py imports rehearsal_memory from recorder/src
    spec = importlib.util.spec_from_file_location("semantic_pb273", SEM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rules_gentle():
    return yaml.safe_load((REPO / "rules" / "index.yaml").read_text(encoding="utf-8"))["gentle"]


@pytest.fixture(autouse=True)
def _on_power(monkeypatch):
    monkeypatch.setenv("LT_INDEX_ON_BATTERY", "1")


class Sim:
    """A fake machine: a clock, a sleep that moves it and the CPU seconds of the indexer (server plus pass)."""

    def __init__(self):
        self.t = 0.0
        self.cpu = 0.0
        self.slept = []

    def sleep(self, s):
        self.slept.append(s)
        self.t += s

    def work(self, cpu_s, wall_s):
        self.cpu += cpu_s
        self.t += wall_s


# ---------------------------------------------------------------- the rules table

def test_rules_carry_the_budget_the_settle_rule_and_the_backend():
    g = rules_gentle()
    assert g["budget"]["indexer_cpu_pct"] == 15
    assert g["pass"]["settle_s"] > 0 and g["pass"]["settle_max_wait_s"] >= g["pass"]["settle_s"]
    assert g["pass"]["budget_max_sleep_s"] > 0
    assert g["embed_server"]["backend"] == "auto"
    assert 0.9 < g["embed_server"]["accel_min_cosine"] < 1.0 and 0 < g["embed_server"]["accel_max_pair_diff"] < 0.1
    S = semantic()
    assert S.GENTLE["cpu_pct"] == g["budget"]["indexer_cpu_pct"]
    assert S.GENTLE["settle_s"] == g["pass"]["settle_s"]
    assert S.GENTLE["settle_max_wait_s"] == g["pass"]["settle_max_wait_s"]


# ---------------------------------------------------------------- criterion 2: the CPU budget is held

def test_lt_index_budget_sleeps_in_proportion_to_the_cpu_spent():
    S = semantic()
    m = Sim()
    b = S.CpuBudget(15, meter=lambda: m.cpu, clock=lambda: m.t, sleep=m.sleep)
    b.after_batch()                                    # the first mark: nothing measured yet, no sleep
    assert m.slept == []
    m.work(cpu_s=8.0, wall_s=2.0)                      # one batch: 8 CPU seconds in 2 s (400 %)
    b.after_batch()
    assert m.slept and abs(m.slept[-1] - (8.0 / 0.15 - 2.0)) < 1e-6


def test_lt_index_budget_holds_15_percent_over_a_long_pass():
    """A pass of 40 batches at 200-400 % CPU each averages no more than the budget over every stretch between two
    batches. (The owner's 4157 "budget 15% OVER" lines are the app's own CPU, "gentle: app cpu"; this budget is the
    indexer's, logged as "gentle: indexer cpu".)"""
    S = semantic()
    m = Sim()
    b = S.CpuBudget(15, meter=lambda: m.cpu, clock=lambda: m.t, sleep=m.sleep)
    b.after_batch()
    marks = [(m.cpu, m.t)]
    for i in range(40):
        m.work(cpu_s=4.0 + (i % 3) * 2.0, wall_s=1.5)
        b.after_batch()
        marks.append((m.cpu, m.t))
    for (c0, t0), (c1, t1) in zip(marks, marks[1:]):
        assert (c1 - c0) / (t1 - t0) <= 0.15 + 1e-9
    assert m.cpu / m.t <= 0.15 + 1e-9


def test_lt_index_budget_survives_a_server_restart_and_an_unknown_meter():
    S = semantic()
    m = Sim()
    b = S.CpuBudget(15, meter=lambda: m.cpu, clock=lambda: m.t, sleep=m.sleep)
    b.after_batch()
    m.cpu = 100.0
    m.t += 1
    b.after_batch()
    m.cpu = 0.5                                        # the server quit and a new one started: its CPU counts from 0
    m.t += 1
    b.after_batch()
    assert all(s >= 0 for s in m.slept)
    none = S.CpuBudget(15, meter=lambda: None, clock=lambda: m.t, sleep=m.sleep)
    n = len(m.slept)
    none.after_batch()
    none.after_batch()
    assert len(m.slept) == n                           # nothing measured: no budget sleep (pause_s still applies)


def test_lt_index_budget_logs_one_line_a_minute():
    S = semantic()
    m = Sim()
    lines = []
    b = S.CpuBudget(15, meter=lambda: m.cpu, clock=lambda: m.t, sleep=m.sleep, log=lines.append, log_every_s=60,
                    backend=lambda: "coreml")
    b.after_batch()
    for _ in range(30):
        m.work(cpu_s=0.2, wall_s=5.0)
        b.after_batch()
    assert 2 <= len(lines) <= 3
    assert lines[0].startswith("gentle: indexer cpu ") and "(budget 15%)" in lines[0] and "backend coreml" in lines[0]
    assert "OVER" not in "".join(lines)


def test_lt_index_budget_does_not_pace_the_cpu_model():
    """Review r1: nothing installs the CoreML model yet, so most Macs (and Windows) stay on the CPU model. There a batch
    of 8 chunks costs 80-160 CPU seconds and a 15% budget would sleep 9-18 minutes after it: indexing 12 times slower
    than today. On the CPU model the pass keeps the PB-166 pacing (batch, pause, load yield); the budget is measured and
    logged, and paces only while an accelerated backend answers."""
    S = semantic()
    m = Sim()
    lines = []
    be = {"v": "cpu"}
    b = S.CpuBudget(15, meter=lambda: m.cpu, clock=lambda: m.t, sleep=m.sleep, log=lines.append, log_every_s=60,
                    backend=lambda: be["v"], pace=lambda: S.accelerated(be["v"]))
    b.after_batch()
    for _ in range(10):
        m.work(cpu_s=100.0, wall_s=50.0)
        b.after_batch()
    assert m.slept == []
    assert lines and all("OVER" not in x and "not paced on the cpu model" in x for x in lines)
    be["v"] = "coreml"
    m.work(cpu_s=8.0, wall_s=2.0)
    b.after_batch()                                    # on CoreML: the stretch since the last batch is paid
    assert len(m.slept) == 1 and abs(m.slept[-1] - (8.0 / 0.15 - 2.0)) < 1e-6
    assert S.accelerated("coreml") and not S.accelerated("cpu") and not S.accelerated(None)


def test_lt_index_wires_the_budget_to_the_backend_and_a_20_s_keepalive():
    """PB-272 lets a server released after a call quit after 40 s; the budget and settle sleeps keep it awake every
    20 s."""
    src = (REPO / "recorder" / "bin" / "lt").read_text(encoding="utf-8")
    body = src[src.index("def cmd_index("):]
    body = body[:body.index("\ndef ", 10)]
    assert "pace=lambda: S.accelerated(client.server_backend)" in body
    assert "S.keepalive(client.url, every_s=20)" in body
    assert "every_s=60" not in body


def test_indexer_meter_adds_the_server_and_the_pass():
    S = semantic()

    class C:
        server_cpu_s = 12.5
    meter = S.indexer_meter(C(), own=lambda: 2.0)
    assert meter() == 14.5
    C.server_cpu_s = None                              # Ollama or an older server: only the pass itself
    assert meter() == 2.0


def test_ollama_client_keeps_the_server_cpu_and_backend(monkeypatch):
    S = semantic()
    c = S.OllamaClient(url="http://127.0.0.1:1", model="bge-m3")
    monkeypatch.setattr(c, "_req", lambda path, payload, timeout: {"embeddings": [[1.0, 0.0]], "cpu_s": 3.25,
                                                                   "backend": "coreml"})
    c.embed(["x"], use_cache=False)
    assert c.server_cpu_s == 3.25 and c.server_backend == "coreml"


def test_update_calls_the_budget_after_every_batch(tmp_path, monkeypatch):
    S = semantic()
    sizes, after = [], []

    class Client:
        model = "bge-m3"

        def embed(self, texts, timeout=None, use_cache=True):
            sizes.append(len(texts))
            return np.ones((len(texts), 8), dtype=np.float32)

    (tmp_path / "notes.md").write_text("".join(f"## Part {i}\n" + "Mike and Emily planned the Orbit pilot. " * 30
                                               + "\n\n" for i in range(12)), encoding="utf-8")
    old = time.time() - 3600
    os.utime(tmp_path / "notes.md", (old, old))
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    S.ProjectIndex(str(tmp_path), [], Client()).update(batch=4, after_batch=lambda: after.append(1))
    assert len(after) == len(sizes) > 1


def test_evidence_pacer_sleeps_for_the_budget_and_stops_past_its_cap():
    m = Sim()
    cfg = {**G.DEFAULTS, "pass": {**G.DEFAULTS["pass"], "pause_s": 0.0, "budget_max_sleep_s": 30}}
    p = G.Pacer(cfg, sleep=m.sleep, clock=lambda: m.t, load_high_fn=lambda _x: False, on_battery_fn=lambda: False,
                cpu_meter=lambda: m.cpu)
    assert p.go() is True                              # the first batch: nothing to pay
    m.work(cpu_s=0.6, wall_s=1.0)                      # 0.6 CPU s: 4 s at 15 %, 3 s more to sleep
    assert p.go() is True and abs(m.slept[-1] - 3.0) < 1e-6
    m.work(cpu_s=30.0, wall_s=1.0)                     # 200 s owed: sleeps its cap, then stops this source
    assert p.go() is False and p.stopped == "budget" and m.slept[-1] == 30
    m.t += 400                                         # the pass did other work meanwhile: the budget is paid
    assert p.go() is True and p.stopped == ""


def test_evidence_pacer_sees_a_hold_before_any_budget_sleep(tmp_path):
    hold = tmp_path / "index-hold.json"
    m = Sim()
    cfg = {**G.DEFAULTS, "pass": {**G.DEFAULTS["pass"], "pause_s": 0.0}}
    p = G.Pacer(cfg, hold_path=hold, sleep=m.sleep, clock=lambda: m.t, load_high_fn=lambda _x: False,
                on_battery_fn=lambda: False, cpu_meter=lambda: m.cpu)
    assert p.go() is True
    m.work(cpu_s=30.0, wall_s=1.0)
    hold.write_text(json.dumps({"pid": os.getpid(), "reasons": ["call"]}), encoding="utf-8")
    assert p.go() is False and p.stopped == "hold" and m.slept == []     # a call start is seen at once


def test_sliced_sleep_ends_on_stop_and_keeps_the_server_awake():
    S = semantic()
    m = Sim()
    pings = []
    nap = S.sliced_sleep(None, 5.0, on_wait=lambda: pings.append(m.t), clock=lambda: m.t, wait=m.sleep)
    nap(12)
    assert m.slept == [5.0, 5.0, 2.0] and len(pings) == 3
    stop = threading.Event()
    stop.set()
    m2 = Sim()
    S.sliced_sleep(stop, 5.0, clock=lambda: m2.t, wait=m2.sleep)(600)
    assert m2.slept == []                              # SIGTERM (battery): no sleep


def test_lt_index_rebuilds_once_even_when_it_waits_for_a_file(tmp_path):
    """The rerun after a settle wait is incremental: lt index --rebuild embeds the project once."""
    src = (REPO / "recorder" / "bin" / "lt").read_text(encoding="utf-8")
    assert "rebuild=rebuild and not again" in src
    run = src[src.index("    def run():"):src.index("S.update_settled(run")]
    assert "except S.IndexBusy:" in run and "if not again:" in run   # the rerun never turns a done run into an error


class _Stop(Exception):
    pass


class UpgradeSim:
    """A fake clock for upgrade_when_quiet: events {time: mode} change the Priority band, the run ends at `until`."""

    def __init__(self, prio, events, until):
        self.t, self.prio, self.events, self.until = 0.0, prio, dict(events), until

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        for at in sorted(self.events):
            if at <= self.t:
                self.prio.set(self.events.pop(at))
        if self.t > self.until:
            raise _Stop()


class SpySwitch:
    def __init__(self, inner=None):
        self.inner, self.calls, self.check = inner, [], None

    def upgrade(self, name, make, busy=None):
        self.calls.append(name)
        if self.inner is None:
            self.check = {"ok": True}
            return True
        r = self.inner.upgrade(name, make, busy=busy)
        self.check = self.inner.check
        return r


def _prio():
    return E.Priority({"embed_server": {"background": True}}, apply=lambda bg: None)


def test_coreml_upgrade_never_starts_when_a_call_lifts_the_band_soon_after_the_start():
    """Fix r2: the server starts in the background band, IndexService lifts it to interactive 1-2 s later (a call):
    the compile and the CPU check pass must not start."""
    prio = _prio()
    sim = UpgradeSim(prio, {1.5: "interactive"}, until=600)
    sw = SpySwitch()
    with pytest.raises(_Stop):
        E.upgrade_when_quiet(sw, "coreml", lambda: None, prio, E.Activity(60), poll_s=0.5,
                             clock=sim.clock, sleep=sim.sleep)
    assert sw.calls == []


def test_coreml_upgrade_starts_after_30_s_in_the_background_band():
    prio = _prio()
    sim = UpgradeSim(prio, {2: "interactive", 100: "background"}, until=600)
    sw = SpySwitch()
    assert E.upgrade_when_quiet(sw, "coreml", lambda: None, prio, E.Activity(60), poll_s=1.0,
                                clock=sim.clock, sleep=sim.sleep) is True
    assert sw.calls == ["coreml"] and 130 <= sim.t <= 132        # 30 s of calm after the call, not before


def test_coreml_upgrade_never_starts_after_a_release():
    prio = _prio()
    act = E.Activity(60)
    act.release(40)                                             # PB-272: the server is about to quit
    sim = UpgradeSim(prio, {}, until=600)
    sw = SpySwitch()
    with pytest.raises(_Stop):
        E.upgrade_when_quiet(sw, "coreml", lambda: None, prio, act, poll_s=5.0, clock=sim.clock, sleep=sim.sleep)
    assert sw.calls == []


def test_a_request_racing_the_move_to_coreml_never_loads_the_cpu_model_again():
    """Fix r2 (finding 4): the move (accel set, cpu freed) lands between the request's look at accel and its use of
    the CPU model. Before the fix the request saw accel None, then cpu None, and loaded 600 MB again beside CoreML."""
    made = []
    sw = E.SwitchEngine(lambda: made.append(1) or Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)
    acc = Eng(_vec())
    real = sw.lock

    class SwapOnFirstLock:
        fired = False

        def __enter__(self):
            real.acquire()
            if not SwapOnFirstLock.fired:
                SwapOnFirstLock.fired = True
                sw.accel, sw.backend, sw.cpu = acc, "coreml", None    # what upgrade() does under the lock
            return self

        def __exit__(self, *exc):
            real.release()
            return False
    sw.accel = None
    sw.lock = SwapOnFirstLock()
    assert sw.embed(["a"]).shape == (1, 32)
    assert made == [1]                                  # only the first load, at the start


def test_a_call_during_the_compile_defers_the_upgrade_and_keeps_the_cpu_model():
    prio = _prio()
    cpu = Eng(_vec())
    acc = Eng(_vec())

    def compile_then_call():
        prio.set("interactive")                                 # the call starts while CoreML compiles
        return acc
    sw = E.SwitchEngine(lambda: cpu, min_cos=0.98, max_pair_diff=0.03)
    assert sw.upgrade("coreml", compile_then_call, busy=lambda: prio.mode != "background") is False
    assert sw.check["deferred"] is True and sw.backend == "cpu" and sw.cpu is cpu
    assert cpu.calls == 0 and acc.calls == 0                    # no check pass on either model during the call
    sim = UpgradeSim(prio, {50: "background", 90: "background"}, until=600)   # calls end at 50, the next at 90
    spy = SpySwitch(sw)
    makes = iter([compile_then_call, lambda: acc])
    assert E.upgrade_when_quiet(spy, "coreml", lambda: next(makes)(), prio, E.Activity(60), poll_s=1.0,
                                clock=sim.clock, sleep=sim.sleep) is True
    assert len(spy.calls) == 2 and sw.backend == "coreml"      # deferred at 80, done after 30 s calm from 90
    assert 120 <= sim.t <= 122


def test_evidence_pacer_without_a_meter_keeps_the_old_rules():
    m = Sim()
    p = G.Pacer(G.DEFAULTS, sleep=m.sleep, clock=lambda: m.t, load_high_fn=lambda _x: False,
                on_battery_fn=lambda: False)
    assert p.go() and p.go()
    assert m.slept == [G.DEFAULTS["pass"]["pause_s"]]


def test_evidence_embedder_feeds_the_server_cpu_to_its_pacer(monkeypatch):
    e = IG.LoopbackEmbedder.gentle()
    assert e.pacer.cpu_meter is not None
    replies = iter([{"embeddings": [[1.0]], "cpu_s": 3.0, "backend": "cpu"},
                    {"embeddings": [[1.0]], "cpu_s": 7.0, "backend": "coreml"}])

    class R:
        def __init__(self, d):
            self.d = d

        def read(self):
            return json.dumps(self.d).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(e, "_up", lambda: True)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: R(next(replies)))
    assert e._one(["x"]) == [[1.0]]
    assert e.server_cpu_s == 3.0 and e.pacer.cpu_meter() is None        # the CPU model: no budget (review r1)
    assert e._one(["x"]) == [[1.0]]
    assert e.server_cpu_s == 7.0 and e.server_backend == "coreml" and e.pacer.cpu_meter() >= 7.0


# ---------------------------------------------------------------- criterion 3: the settle rule

class FakeClient:
    model = "bge-m3"

    def __init__(self):
        self.n = 0

    def embed(self, texts, timeout=None, use_cache=True):
        self.n += len(texts)
        return np.ones((len(texts), 8), dtype=np.float32)


def _age(p, seconds):
    t = time.time() - seconds
    os.utime(p, (t, t))


def test_a_file_still_being_written_waits_and_keeps_its_old_rows(tmp_path):
    S = semantic()
    brief = tmp_path / "brief.md"
    brief.write_text("# Brief\nMike asks Emily about the Orbit pilot budget.\n", encoding="utf-8")
    _age(brief, 3600)
    c = FakeClient()
    idx = S.ProjectIndex(str(tmp_path), [], c)
    idx.update(settle_s=120)
    assert idx.counts() == (1, 1)
    brief.write_text("# Brief\nMike asks Emily about the Orbit pilot budget.\n\n## Risks\nThe pilot may slip a week.\n",
                     encoding="utf-8")                 # being written right now
    before = c.n
    res = idx.update(settle_s=120)
    assert res["unsettled"] == 1 and res["remaining_files"] == 0 and c.n == before   # no hot loop, no embedding
    assert 0 < res["settle_in_s"] <= 120
    assert idx.counts() == (1, 1)                      # the old rows stay searchable
    _age(brief, 300)
    res = idx.update(settle_s=120)
    assert res["unsettled"] == 0 and res["changed"] == 1 and c.n > before


def test_settle_zero_keeps_the_old_behaviour(tmp_path):
    S = semantic()
    (tmp_path / "a.md").write_text("Emily writes the Orbit plan.\n", encoding="utf-8")
    res = S.ProjectIndex(str(tmp_path), [], FakeClient()).update()
    assert res["new"] == 1 and res.get("unsettled", 0) == 0


def test_lt_index_waits_once_for_the_file_to_settle(tmp_path):
    """The app clears its change mark when lt index starts, so lt index itself waits for the file and indexes it
    once, instead of indexing every half-written version."""
    S = semantic()
    m = Sim()
    m.t = time.time()
    brief = tmp_path / "x.brief.md"
    brief.write_text("# Brief\nEmily prepares the Orbit review.\n", encoding="utf-8")
    os.utime(brief, (m.t - 10, m.t - 10))
    c = FakeClient()
    idx = S.ProjectIndex(str(tmp_path), [], c)
    runs = []

    def run():
        res = idx.update(settle_s=120, now=lambda: m.t)
        runs.append(res)
        return res
    res = S.update_settled(run, settle_max_wait_s=600, sleep=m.sleep, clock=lambda: m.t)
    assert len(runs) == 2 and runs[0]["unsettled"] == 1 and runs[1]["new"] == 1
    assert res["unsettled"] == 0 and 109 <= sum(m.slept) <= 112
    assert c.n == 1                                    # embedded once


def test_lt_index_stops_waiting_at_the_cap(tmp_path):
    S = semantic()
    m = Sim()
    calls = []

    def run():
        calls.append(1)
        return {"unsettled": 1, "settle_in_s": 120.0}  # still being written every time
    res = S.update_settled(run, settle_max_wait_s=300, sleep=m.sleep, clock=lambda: m.t)
    assert res["unsettled"] == 1 and sum(m.slept) <= 300 and len(calls) <= 4
    stop = threading.Event()
    stop.set()
    m2 = Sim()
    S.update_settled(run, settle_max_wait_s=300, sleep=m2.sleep, clock=lambda: m2.t, stop=stop)
    assert m2.slept == []                              # battery or quit: no wait


@pytest.fixture
def ev_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)


def _store(tmp_path):
    return ST.Store.open(uid="p-273", root=str(tmp_path / "proj"))


def test_evidence_pass_skips_a_brief_still_being_written(tmp_path, ev_env):
    root = tmp_path / "proj"
    live = root / "live"
    live.mkdir(parents=True)
    b = live / "2026-12-15-1000-orbit-review.brief.md"
    b.write_text("# Brief\nMike and Emily review the Orbit pilot.\n", encoding="utf-8")
    st = _store(tmp_path)
    rep = IG.ingest(st, str(root), quiet_s=0, voices={}, settle_s=120)
    assert rep["skipped"] >= 1 and st.one("SELECT count(*) FROM source WHERE kind='brief'")[0] == 0
    _age(b, 300)
    rep = IG.ingest(st, str(root), quiet_s=0, voices={}, settle_s=120)
    assert st.one("SELECT count(*) FROM source WHERE kind='brief'")[0] == 1


def test_evidence_pass_default_has_no_settle_for_briefs(tmp_path, ev_env):
    root = tmp_path / "proj"
    live = root / "live"
    live.mkdir(parents=True)
    (live / "2026-12-15-1000-orbit-review.brief.md").write_text("# Brief\nEmily.\n", encoding="utf-8")
    st = _store(tmp_path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    assert st.one("SELECT count(*) FROM source WHERE kind='brief'")[0] == 1


# ---------------------------------------------------------------- criterion 1 and 4: the backend

def test_backend_choice():
    d = Path(__file__).parent        # any folder: the file checks are injected
    has = lambda _d: Path("model_fp16.onnx")   # noqa: E731
    none = lambda _d: None                      # noqa: E731
    assert E.pick_backend("auto", d, platform="darwin", machine="arm64", accel_file=has) == "coreml"
    assert E.pick_backend("auto", d, platform="darwin", machine="arm64", accel_file=none) == "cpu"
    assert E.pick_backend("auto", d, platform="darwin", machine="x86_64", accel_file=has) == "cpu"
    assert E.pick_backend("auto", d, platform="win32", machine="AMD64", accel_file=has) == "cpu"
    assert E.pick_backend("cpu", d, platform="darwin", machine="arm64", accel_file=has) == "cpu"
    assert E.pick_backend("coreml", d, platform="linux", machine="aarch64", accel_file=has) == "cpu"


def test_accel_file_lookup(tmp_path):
    assert E.accel_file(tmp_path) is None
    (tmp_path / "model_fp16.onnx").write_bytes(b"x")
    assert E.accel_file(tmp_path) == tmp_path / "model_fp16.onnx"


def _unit(rows):
    a = np.asarray(rows, dtype=np.float32)
    return a / np.linalg.norm(a, axis=1, keepdims=True)


def test_vectors_check_against_the_cpu_model():
    rng = np.random.default_rng(7)
    base = _unit(rng.normal(size=(20, 64)))
    near = _unit(base + rng.normal(scale=0.003, size=base.shape))
    far = _unit(rng.normal(size=(20, 64)))
    ok, stats = E.same_space(base, near, min_cos=0.98, max_pair_diff=0.03)
    assert ok and stats["cos_min"] > 0.98
    ok, stats = E.same_space(base, far, min_cos=0.98, max_pair_diff=0.03)
    assert not ok and stats["cos_min"] < 0.98
    assert E.same_space(base, base[:5], 0.98, 0.03)[0] is False      # a different shape is never the same space


class Eng:
    def __init__(self, vec, fail=False):
        self.vec, self.fail, self.calls = vec, fail, 0

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise RuntimeError("the Neural Engine refused")
        return np.stack([self.vec(t) for t in texts])

    def token_counts(self, texts):                      # about 4 characters a token
        return [max(1, len(t) // 4) for t in texts]


def _vec(scale=0.0):
    def f(t):
        rng = np.random.default_rng(abs(hash(t)) % (2 ** 32))
        v = rng.normal(size=32)
        if scale:
            v = v + np.random.default_rng(1).normal(scale=scale, size=32)
        return (v / np.linalg.norm(v)).astype(np.float32)
    return f


def test_switch_starts_on_cpu_and_moves_to_the_accelerated_engine_only_when_the_vectors_match():
    cpu = Eng(_vec())
    sw = E.SwitchEngine(lambda: cpu, min_cos=0.98, max_pair_diff=0.03)
    assert sw.backend == "cpu" and sw.embed(["a"]).shape == (1, 32)
    assert sw.upgrade("coreml", lambda: Eng(_vec())) is True
    assert sw.backend == "coreml" and sw.check["ok"] is True
    n = cpu.calls
    sw.embed(["b"])
    assert cpu.calls == n                               # the accelerated engine answers now


def test_switch_keeps_cpu_when_the_vectors_differ_or_the_engine_fails():
    sw = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)
    other = Eng(lambda t: _vec()(t + " other"))
    assert sw.upgrade("coreml", lambda: other) is False and sw.backend == "cpu"
    assert sw.check["ok"] is False                      # old vectors stay valid: the CPU model still answers

    def boom():
        raise RuntimeError("no CoreML here")
    assert sw.upgrade("coreml", boom) is False and sw.backend == "cpu" and "no CoreML" in sw.check["error"]


def test_switch_falls_back_to_cpu_at_run_time_and_stays_there():
    cpu_made = []

    def make_cpu():
        e = Eng(_vec())
        cpu_made.append(e)
        return e
    sw = E.SwitchEngine(make_cpu, min_cos=0.98, max_pair_diff=0.03)
    acc = Eng(_vec())
    assert sw.upgrade("coreml", lambda: acc)
    acc.fail = True
    out = sw.embed(["x", "y"])
    assert out.shape == (2, 32) and sw.backend == "cpu" and sw.fell_back
    acc.fail = False
    sw.embed(["z"])
    assert sw.backend == "cpu"                          # never back and forth inside one server life


def test_switch_frees_the_cpu_model_after_the_move():
    made = []
    sw = E.SwitchEngine(lambda: made.append(1) or Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)
    assert sw.upgrade("coreml", lambda: Eng(_vec()))
    assert sw.cpu is None                               # about 600 MB back on an 8 GB Air


class FakeSwitch:
    backend = "coreml"

    def embed(self, texts):
        return np.array([[1.0, 0.0] for _ in texts], dtype=np.float32)


def test_server_reports_its_cpu_and_backend():
    code, r = E.post_reply(FakeSwitch(), "/api/embed", {"input": ["a"]})
    assert code == 200 and r["backend"] == "coreml" and r["cpu_s"] >= 0
    code, r = E.post_reply(E.Engine.__new__(E.Engine), "/api/other", {"input": "x"})
    assert code == 404


def test_version_route_names_the_backend():
    later = E._Later()
    later.engine = FakeSwitch()
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(later))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/version" % srv.server_address[1], timeout=5) as r:
            v = json.loads(r.read())
        assert v["backend"] == "coreml" and v["cpu_s"] >= 0
    finally:
        srv.shutdown()


def test_coreml_engine_pads_to_fixed_lengths():
    """The Neural Engine runs fixed shapes: every batch is padded to one of a few lengths, so CoreML compiles each
    shape once instead of once per new length."""
    assert E.bucket(1) == 64 and E.bucket(64) == 64 and E.bucket(65) == 128 and E.bucket(300) == 512
    assert E.bucket(10_000) == 512


def test_probe_texts_hold_no_call_text():
    assert len(E.PROBE) >= 12 and all(isinstance(t, str) and len(t) < 200 for t in E.PROBE)
    names = ("Mike", "Emily")
    assert E.PROBE_LONG and all(isinstance(t, str) and any(n in t for n in names) for t in E.PROBE_LONG)
    assert all(n in " ".join(E.PROBE_LONG) for n in names)       # synthetic, American example names only


def test_probe_reaches_every_bucket_of_an_index_chunk():
    """Index chunks are 1000-1200 characters (semantic.chunk_text), buckets 256 and 512 on CoreML; the int8 CPU model and
    the fp16 CoreML model differ most on long inputs, so the vector check must embed long texts too, in English and
    Ukrainian, and one longer than 512 tokens (the truncation path)."""
    lens = [len(t) for t in E.CHECK]
    assert E.CHECK[:len(E.PROBE)] == E.PROBE
    assert max(lens) > 2500                                         # past 512 tokens
    for lo, hi in ((300, 600), (600, 1100), (1100, 2200)):          # about buckets 128, 256, 512
        band = [t for t in E.CHECK if lo <= len(t) < hi]
        assert any(not any("Ѐ" <= ch <= "ӿ" for ch in t) for t in band), (lo, hi)        # English
        assert any(any("Ѐ" <= ch <= "ӿ" for ch in t) for t in band), (lo, hi)            # Ukrainian
    assert E.missing_buckets([10, 100, 200, 400]) == []
    assert E.missing_buckets([10, 20]) == [128, 256, 512]


def test_switch_stays_on_cpu_when_the_probe_misses_a_bucket():
    sw = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03, probe=["a", "b", "c"])
    assert sw.upgrade("coreml", lambda: Eng(_vec())) is False and sw.backend == "cpu"
    assert sw.check["ok"] is False and sw.check["missing_buckets"] == [128, 256, 512]


def test_switch_checks_every_bucket_on_its_own():
    """Short lines may match while long chunks differ: the check fails when one bucket differs."""
    long_off = lambda t: _vec()(t + (" other" if len(t) > 1100 else ""))   # noqa: E731
    sw = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)
    assert sw.upgrade("coreml", lambda: Eng(long_off)) is False and sw.backend == "cpu"
    assert sw.check["buckets"]["64"]["ok"] is True and sw.check["buckets"]["512"]["ok"] is False
    ok = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)
    assert ok.upgrade("coreml", lambda: Eng(_vec())) is True
    assert set(ok.check["buckets"]) == {str(b) for b in E.BUCKETS}


def test_the_check_runs_every_bucket_at_its_own_shape():
    """CoreML pads a batch to the bucket of its longest text: a mixed batch would test only the 512 shape."""
    class Rec(Eng):
        def __init__(self):
            super().__init__(_vec())
            self.batches = []

        def embed(self, texts):
            self.batches.append({E.bucket(n) for n in self.token_counts(texts)})
            return super().embed(texts)
    cpu, acc = Rec(), Rec()
    sw = E.SwitchEngine(lambda: cpu, min_cos=0.98, max_pair_diff=0.03)
    assert sw.upgrade("coreml", lambda: acc) is True
    assert acc.batches and all(len(b) == 1 for b in acc.batches)
    assert set().union(*acc.batches) == set(E.BUCKETS)


def test_switch_logs_a_fallback_at_run_time():
    lines = []
    sw = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03, log=lines.append)
    acc = Eng(_vec())
    assert sw.upgrade("coreml", lambda: acc)
    acc.fail = True
    sw.embed(["x"])
    assert len(lines) == 1 and lines[0]["backend"] == "cpu" and lines[0]["fell_back"] == "RuntimeError"
    assert "refused" not in json.dumps(lines[0])                    # the error class only, never a message or text


def test_server_cpu_leaves_out_the_coreml_preparation():
    sw = E.SwitchEngine(lambda: Eng(_vec()), min_cos=0.98, max_pair_diff=0.03)

    def slow():
        t = time.process_time()
        while time.process_time() - t < 0.05:
            pass
        return Eng(_vec())
    sw.upgrade("coreml", slow)
    assert sw.setup_cpu_s >= 0.05
    assert E.cpu_seconds(sw) <= time.process_time() - 0.05 + 1e-3


# ---------------------------------------------------------------- the Mac step script (pure parts)

def test_bench_summary_says_met_only_with_speed_and_energy():
    from livetips_m0 import embed_accel_bench as B
    cpu = {"backend": "cpu", "units": None, "ok": True, "chunks_per_s": 0.2, "cpu_s_per_chunk": 9.8,
           "energy_mj_per_chunk": 40000}
    fast = {"backend": "coreml", "units": "ALL", "ok": True, "chunks_per_s": 1.5, "cpu_s_per_chunk": 0.1,
            "energy_mj_per_chunk": 9000}
    wrong = {"backend": "coreml", "units": "CPUAndGPU", "ok": False, "chunks_per_s": 9.0, "energy_mj_per_chunk": 1}
    s = B.summary([cpu, fast, wrong], 15)
    assert s["best"] == "coreml/ALL" and s["speedup_vs_cpu"] == 7.5 and s["criterion_1"] == "met"
    assert s["paced_chunks_per_s"] == 1.5 and s["cpu_paced_chunks_per_s"] < 0.02
    slow = dict(fast, chunks_per_s=0.6)
    assert B.summary([cpu, slow], 15)["criterion_1"] == "not met"
    cpu_bound = dict(fast, cpu_s_per_chunk=0.3)       # fast unpaced, but the 15% budget allows only 0.5 a second
    assert B.summary([cpu, cpu_bound], 15)["criterion_1"] == "not met"
    unmeasured = dict(fast, energy_mj_per_chunk="not measured")
    assert B.summary([cpu, unmeasured])["criterion_1"].startswith("not measured")
    assert B.summary([cpu, wrong])["best"] is None


def test_bench_needs_the_probe_and_the_fixture_chunks_to_match():
    from livetips_m0 import embed_accel_bench as B
    rng = np.random.default_rng(3)
    ref = _unit(rng.normal(size=(len(E.CHECK), 32)))
    counts = [max(1, len(t) // 4) for t in E.CHECK]
    chunks = _unit(rng.normal(size=(16, 32)))
    good = B.check_row(ref, ref, chunks, chunks, counts, 0.98, 0.03)
    assert good["ok"] is True and good["chunks_check"]["ok"] is True and good["check"]["missing_buckets"] == []
    off = B.check_row(ref, ref, chunks, _unit(rng.normal(size=(16, 32))), counts, 0.98, 0.03)
    assert off["ok"] is False and off["check"]["ok"] is True                 # the probe alone would have passed
    short = B.check_row(ref[:3], ref[:3], None, None, counts[:3], 0.98, 0.03)
    assert short["ok"] is False and short["check"]["missing_buckets"]


def test_bench_chunks_come_from_the_anonymized_fixtures():
    from livetips_m0 import embed_accel_bench as B
    ch = B.fixture_chunks(40)
    assert len(ch) == 40 and all(0 < len(c) <= 1010 for c in ch)
    assert all("ixtures" in str(p) for p in B.FIXTURES)
