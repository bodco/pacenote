"""PB-166 (owner, 02.12): project memory runs gently. The caps come from rules/index.yaml > gentle; the pause rules
(pause between batches, the app's hold, load with hysteresis) hold before every batch of a pass."""
import importlib.util
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
np = pytest.importorskip("numpy")

from livetips_m0 import embed_server as E  # noqa: E402
from livetips_m0 import gentle as G  # noqa: E402
from livetips_m0.evidence import __main__ as CLI  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
SEM = REPO / "recorder" / "src" / "semantic.py"


def rules_gentle():
    return yaml.safe_load((REPO / "rules" / "index.yaml").read_text(encoding="utf-8"))["gentle"]


def semantic():
    spec = importlib.util.spec_from_file_location("semantic_pb166", SEM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _on_power(monkeypatch):
    """Tests never depend on the power source of the machine they run on."""
    monkeypatch.setenv("LT_INDEX_ON_BATTERY", "1")


class FakeLibc:
    def __init__(self):
        self.calls = []

    def setpriority(self, *a):
        self.calls.append(("setpriority",) + a)
        return 0

    def setiopolicy_np(self, *a):
        self.calls.append(("setiopolicy_np",) + a)
        return 0


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def sleep(self, s):
        self.slept.append(s)
        self.t += s

    def now(self):
        return self.t


# ---------------------------------------------------------------- caps from the rules, not hard-coded

def test_rules_table_is_the_source_and_the_copies_match():
    g = rules_gentle()
    assert G.load() == G.DEFAULTS == g, "livetips_m0.gentle.DEFAULTS is a copy of rules/index.yaml > gentle"
    S = semantic()
    want = {**{k: g["pass"][k] for k in ("batch", "pause_s", "nice", "background", "io_throttle",
                                         "settle_s", "settle_max_wait_s")},
            **{k: g["yield"][k] for k in ("load_per_core", "resume_load_per_core", "check_s", "max_wait_s")},
            "cpu_pct": g["budget"]["indexer_cpu_pct"]}                     # PB-273
    assert S.GENTLE == want, "recorder/src/semantic.py GENTLE is a copy of rules/index.yaml > gentle"
    assert g["embed_server"]["threads"] == 2 and g["embed_server"]["spinning"] is False
    assert g["pass"]["batch"] < 16 and g["pass"]["pause_s"] > 0


def test_rules_change_reaches_the_server_and_the_pass(tmp_path):
    (tmp_path / "index.yaml").write_text("gentle:\n  embed_server: {threads: 1}\n  pass: {batch: 4}\n", encoding="utf-8")
    cfg = G.load(tmp_path)
    assert cfg["embed_server"]["threads"] == 1 and cfg["embed_server"]["background"] is True   # other keys stay
    assert cfg["pass"]["batch"] == 4 and cfg["pass"]["pause_s"] == 1.0
    assert E.server_threads(0, cfg) == 1 and E.server_threads(3, cfg) == 3      # --threads still wins
    assert G.load(tmp_path / "missing") == G.DEFAULTS


def test_core_config_overrides_lt_index():
    S = semantic()
    g = S.gentle_settings({"index_gentle": {"batch": 4, "unknown": 1}})
    assert g["batch"] == 4 and "unknown" not in g and g["pause_s"] == S.GENTLE["pause_s"]
    assert S.gentle_settings({}) == S.GENTLE


# ---------------------------------------------------------------- background priority

def test_priority_background_band_and_io_throttle(monkeypatch):
    lc = FakeLibc()
    niced = []
    monkeypatch.setattr(os, "nice", lambda n: niced.append(n) or (0 if n == 0 else n), raising=False)
    done = G.apply_priority(10, True, True, libc=lc)
    assert ("setpriority", G.PRIO_DARWIN_PROCESS, 0, G.PRIO_DARWIN_BG) in lc.calls
    assert ("setiopolicy_np", G.IOPOL_TYPE_DISK, G.IOPOL_SCOPE_PROCESS, G.IOPOL_THROTTLE) in lc.calls
    assert niced == [0, 10] and done["background"] and done["io_throttle"]
    lc.calls.clear()
    G.set_band(False, True, libc=lc)                 # a call lifts the band: both back to default
    assert lc.calls == [("setpriority", G.PRIO_DARWIN_PROCESS, 0, 0),
                        ("setiopolicy_np", G.IOPOL_TYPE_DISK, G.IOPOL_SCOPE_PROCESS, G.IOPOL_DEFAULT)]


def test_nice_is_not_applied_twice(monkeypatch):
    niced = []
    monkeypatch.setattr(os, "nice", lambda n: niced.append(n) or 10, raising=False)     # already at 10 (`nice -n 10` from the app)
    G.apply_priority(10, False, False, libc=FakeLibc())
    assert niced == [0]


@pytest.mark.skipif(not hasattr(os, "add_dll_directory"), reason="Windows only: the priority class stands for nice")
def test_windows_priority_class_stands_for_nice_and_the_band():
    import subprocess
    import sys
    code = ("from livetips_m0 import gentle as G; import json; "
            "a = G.apply_priority(10, True, True); b = G.set_band(False); print(json.dumps([a, b]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(Path(G.__file__).parents[1]), capture_output=True,
                         text=True, encoding="utf-8", timeout=60)
    a, b = json.loads(out.stdout)
    assert a == {"nice": 10, "background": True, "io_throttle": True} and b["background"] is True


def test_lt_index_lowers_itself(monkeypatch):
    S = semantic()
    lc = FakeLibc()
    monkeypatch.setattr(os, "nice", lambda n: 0 if n == 0 else n, raising=False)
    done = S.lower_priority(S.GENTLE, libc=lc)
    assert done == {"nice": 10, "background": True, "io_throttle": True}
    assert ("setpriority", 4, 0, 0x1000) in lc.calls and ("setiopolicy_np", 0, 0, 3) in lc.calls


def test_evidence_pass_lowers_itself_only_for_passes(monkeypatch):
    seen = []
    monkeypatch.setattr(G, "apply_priority", lambda *a, **k: seen.append(a))
    assert CLI.lower_priority(["pass", "--project-uid", "u"]) and seen == [(10, True, True)]
    assert not CLI.lower_priority(["status", "--project-uid", "u"]) and not CLI.lower_priority([])
    assert len(seen) == 1


# ---------------------------------------------------------------- the pause rules

def test_pacer_pauses_after_every_batch_but_not_before_the_first():
    c = Clock()
    p = G.Pacer(G.DEFAULTS, sleep=c.sleep, load_high_fn=lambda _x: False)
    assert all(p.go() for _ in range(3))
    assert c.slept == [1.0, 1.0]


def test_pacer_stops_on_a_hold_without_sleeping_through_it(tmp_path):
    hold = tmp_path / "index-hold.json"
    hold.write_text(json.dumps({"pid": os.getpid(), "reasons": ["preparation"]}), encoding="utf-8")
    c = Clock()
    p = G.Pacer(G.DEFAULTS, hold_path=hold, sleep=c.sleep, load_high_fn=lambda _x: False)
    assert p.go() is False and p.stopped == "hold" and c.slept == []     # the pass holds locks: never wait here


def test_pacer_stops_under_load():
    p = G.Pacer(G.DEFAULTS, sleep=lambda s: None, load_high_fn=lambda th: th == 0.6)
    assert p.go() is False and p.stopped == "load"


def test_pacer_stops_on_battery_and_goes_on_power(tmp_path):
    power = {"battery": True}
    c = Clock()
    p = G.Pacer(G.DEFAULTS, sleep=c.sleep, load_high_fn=lambda _x: False, on_battery_fn=lambda: power["battery"],
                clock=c.now)
    assert p.go() is False and p.stopped == "battery" and c.slept == []
    power["battery"] = False
    assert p.go() is False                                              # pmset is asked at most every check_s
    c.t += G.DEFAULTS["yield"]["check_s"]
    assert p.go() is True and p.stopped == ""
    no_rule = {**G.DEFAULTS, "hold_when": ["call", "preparation", "meeting_sheet"]}
    q = G.Pacer(no_rule, sleep=c.sleep, load_high_fn=lambda _x: False, on_battery_fn=lambda: True)
    assert q.go() is True                                               # battery not in hold_when: runs


def test_on_battery_reads_pmset_and_the_override(monkeypatch):
    out = {"s": "Now drawing from 'Battery Power'\n -InternalBattery-0 80%; discharging;\n"}
    monkeypatch.delenv("LT_INDEX_ON_BATTERY", raising=False)
    run = lambda: out["s"]                                              # noqa: E731
    mac = {"platform": "darwin"}        # pmset is the Mac's reader on any machine; Windows: test_win_core_texts_pb292
    assert G.on_battery(run=run, **mac) is True
    out["s"] = "Now drawing from 'AC Power'\n"
    assert G.on_battery(run=run, **mac) is False
    assert G.on_battery(run=lambda: (_ for _ in ()).throw(OSError()), **mac) is False     # unknown counts as AC
    out["s"] = "Now drawing from 'Battery Power'\n"
    monkeypatch.setenv("LT_INDEX_ON_BATTERY", "1")                      # defaults key indexOnBattery, from the app
    assert G.on_battery(run=run, **mac) is False


def test_pacer_resumes_after_a_hold_ends(tmp_path):
    hold = tmp_path / "index-hold.json"
    hold.write_text(json.dumps({"pid": os.getpid(), "reasons": ["preparation"]}), encoding="utf-8")
    c = Clock()
    p = G.Pacer(G.DEFAULTS, hold_path=hold, sleep=c.sleep, load_high_fn=lambda _x: False, on_battery_fn=lambda: False)
    e = IG.LoopbackEmbedder(batch=2, pacer=p)
    e._up = lambda: True
    e._one = lambda texts: [[0.0]] * len(texts)
    assert e(["a", "b", "c"]) is None and p.stopped == "hold"
    assert e(["d"]) is None and c.slept == []                          # still held: no pause inside the source
    hold.unlink()
    assert e(["e", "f", "g"]) == [[0.0]] * 3                            # the next source of the same pass embeds
    assert c.slept == [1.0]


def test_pacer_resumes_after_load_only_under_the_resume_threshold():
    seen = []
    loads = iter([True, True, False])
    p = G.Pacer(G.DEFAULTS, sleep=lambda s: None, on_battery_fn=lambda: False,
                load_high_fn=lambda th: seen.append(th) or next(loads))
    assert p.go() is False and p.go() is False and p.go() is True
    assert seen == [0.6, 0.4, 0.4]


def test_hold_file_staleness(tmp_path):
    hold = tmp_path / "index-hold.json"
    assert not G.hold_active(hold) and not G.hold_active(None)
    hold.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    assert G.hold_active(hold)
    assert not G.hold_active(hold, now=time.time() + 7 * 3600)          # left over for hours: stale
    hold.write_text(json.dumps({"pid": 2 ** 22 + 12345}), encoding="utf-8")
    assert not G.hold_active(hold)                                      # the app is gone


def test_load_high():
    assert G.load_high(0.6, load1=7.0, cores=10) and not G.load_high(0.6, load1=5.0, cores=10)
    assert not G.load_high(0, load1=99, cores=1)


def test_lt_index_load_yield_hysteresis_and_cap():
    S = semantic()
    loads = iter([3.0, 7.0, 5.0, 3.0, 3.0])       # on 10 cores: 0.3, 0.7 (yield), 0.5 (still), 0.3 (go), 0.3
    t = [0.0]
    y = S.load_yield(S.GENTLE, loadavg=lambda: next(loads), cores=10, clock=lambda: t[0])
    assert [y() for _ in range(5)] == [False, True, True, False, False]
    t2 = [0.0]
    y2 = S.load_yield(S.GENTLE, loadavg=lambda: 9.0, cores=10, clock=lambda: t2[0])
    assert y2() is True
    t2[0] = 1800
    assert y2() is False                          # after max_wait_s one batch goes
    assert y2() is True


def test_lt_index_keeps_the_server_awake_while_it_waits():
    S = semantic()
    hits, t = [], [0.0]
    ping = S.keepalive("http://127.0.0.1:11435/", every_s=60, clock=lambda: t[0], get=hits.append)
    y = S.load_yield(S.GENTLE, loadavg=lambda: 9.0, cores=10, clock=lambda: t[0], on_wait=ping)
    assert y() and y()
    t[0] = 61
    assert y()
    assert hits == ["http://127.0.0.1:11435/api/keepalive"] * 2       # throttled to one a minute
    quiet = S.load_yield(S.GENTLE, loadavg=lambda: 1.0, cores=10, on_wait=lambda: hits.append("x"))
    assert quiet() is False and hits[-1] != "x"                        # no wait: no keepalive


def test_lt_index_small_batches_with_a_pause(tmp_path, monkeypatch):
    S = semantic()
    sizes = []

    class Client:
        model = "bge-m3"

        def embed(self, texts, timeout=None, use_cache=True):
            sizes.append(len(texts))
            return np.ones((len(texts), 8), dtype=np.float32)

    (tmp_path / "notes.md").write_text("".join(f"## Part {i}\n" + "Mike and Emily planned the Orbit pilot. " * 30 + "\n\n"
                                               for i in range(12)), encoding="utf-8")
    slept = []
    monkeypatch.setattr(S.time, "sleep", lambda s: slept.append(s))
    S.ProjectIndex(str(tmp_path), [], Client()).update(batch=S.GENTLE["batch"], pause_s=S.GENTLE["pause_s"],
                                                       should_yield=lambda: False)
    assert sum(sizes) > S.GENTLE["batch"] and max(sizes) <= S.GENTLE["batch"]
    assert slept.count(S.GENTLE["pause_s"]) == len(sizes)


# ---------------------------------------------------------------- the evidence pass

def test_evidence_embedder_stops_on_a_hold_and_keeps_what_came_back(monkeypatch):
    answers = iter([True, True, False])
    pacer = type("P", (), {"go": lambda self: next(answers)})()
    e = IG.LoopbackEmbedder(batch=2, pacer=pacer)
    monkeypatch.setattr(e, "_up", lambda: True)
    monkeypatch.setattr(e, "_one", lambda texts: [[0.0]] * len(texts))
    assert e(["a", "b", "c", "d", "e", "f"]) == [[0.0]] * 4          # the third batch is held: NULL, caught up later


def test_evidence_embedder_sends_small_paced_batches(monkeypatch):
    sent, waits = [], []
    pacer = type("P", (), {"go": lambda self: waits.append(1) or True})()
    e = IG.LoopbackEmbedder(batch=3, pacer=pacer)
    monkeypatch.setattr(e, "_up", lambda: True)
    monkeypatch.setattr(e, "_one", lambda texts: sent.append(list(texts)) or [[float(len(t))] for t in texts])
    out = e(["a", "bb", "ccc", "dddd", "e", "ff", "g"])
    assert [len(s) for s in sent] == [3, 3, 1] and len(waits) == 3
    assert out == [[1.0], [2.0], [3.0], [4.0], [1.0], [2.0], [1.0]]
    down = IG.LoopbackEmbedder(batch=3, pacer=pacer)
    monkeypatch.setattr(down, "_up", lambda: False)
    assert down(["a"] * 7) is None and len(waits) == 3            # server down: no pacing, no wait


def test_evidence_embedder_keeps_what_came_back(monkeypatch):
    e = IG.LoopbackEmbedder(batch=2, pacer=None)
    monkeypatch.setattr(e, "_up", lambda: True)
    calls = []
    monkeypatch.setattr(e, "_one", lambda texts: calls.append(1) or (None if len(calls) == 2 else [[0.0]] * len(texts)))
    assert e(["a", "b", "c", "d", "e"]) == [[0.0], [0.0]]           # the second batch failed: the rest stays NULL
    one = IG.LoopbackEmbedder()                                       # a preparation's query: one request, no wait
    monkeypatch.setattr(one, "_one", lambda texts: [[1.0]] * len(texts))
    assert one(["q"]) == [[1.0]]


def test_gentle_embedder_reads_the_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_AI_STATE", str(tmp_path / "state" / "ai-routes.json"))
    e = IG.LoopbackEmbedder.gentle()
    assert e.batch == rules_gentle()["pass"]["batch"]
    assert e.pacer.hold_path == tmp_path / "state" / "index-hold.json"


def test_worker_waits_for_the_hold_and_a_call_still_stops_it(tmp_path, monkeypatch):
    hold = tmp_path / "index-hold.json"
    hold.write_text(json.dumps({"pid": os.getpid(), "reasons": ["meeting_sheet"]}), encoding="utf-8")
    monkeypatch.setattr(W, "call_active", lambda *a, **k: False)
    slept = []

    def sleep(s):
        slept.append(s)
        if len(slept) == 2:
            hold.unlink()

    assert W.wait_hold(sleep, path=hold) == 10 and slept == [5.0, 5.0]
    assert W.wait_hold(sleep, path=hold) == 0                         # no hold: no wait
    hold.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    assert W.wait_hold(lambda s: None, path=hold, max_wait_s=30) == 30    # a hold that never ends: capped, then go on
    assert W.wait_hold(lambda s: None, path=hold) == G.load()["yield"]["max_wait_s"]
    hold.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    monkeypatch.setattr(W, "call_active", lambda *a, **k: True)
    with pytest.raises(W.Stop):
        W.wait_hold(sleep, path=hold)


def test_worker_hold_file_sits_next_to_call_active(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_AI_STATE", str(tmp_path / "ai-routes.json"))
    assert W.hold_path() == tmp_path / "index-hold.json"


# ---------------------------------------------------------------- the embedding server

class FakeEngine:
    def embed(self, texts):
        return np.ones((len(texts), 2), dtype=np.float32)


def test_server_priority_route():
    bands = []
    prio = E.Priority(G.DEFAULTS, apply=bands.append)
    assert prio.mode == "background"
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(FakeEngine(), priority=prio))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        def get(p):
            try:
                with urllib.request.urlopen(base + p, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        assert get("/api/priority?mode=interactive") == (200, {"ok": True, "priority": "interactive"})
        assert get("/api/version")[1]["priority"] == "interactive"
        assert get("/api/priority?mode=background")[1]["priority"] == "background"
        assert get("/api/priority?mode=fast")[0] == 400
        assert bands == [False, True]
    finally:
        srv.shutdown()
        srv.server_close()


def test_server_takes_the_model_lock_per_batch():
    eng = object.__new__(E.Engine)
    held = []

    class CountingLock:
        def __enter__(self):
            held.append("in")

        def __exit__(self, *a):
            held.append("out")

    eng.lock = CountingLock()
    eng._run = lambda texts: np.ones((len(texts), 4), dtype=np.float32)
    eng.token_counts = lambda ts: [1] * len(ts)      # PB-473: short texts, calls of BATCH as before
    out = eng.embed(["x"] * (E.BATCH * 2 + 1))
    assert out.shape == (E.BATCH * 2 + 1, 4)
    assert held == ["in", "out"] * 3              # released between batches: a live line gets in between
