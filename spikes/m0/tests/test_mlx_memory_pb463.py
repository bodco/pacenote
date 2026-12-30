"""PB-463 (rules/asr.yaml > mlx_memory): the recorder logs MLX's active, cache and peak memory a few times per call
(one line, numbers only) and, when the rule says so, limits MLX's buffer cache by the computer's memory right after
the speech model loads. Windows (faster-whisper) never touches MLX. mlx.core and mlx_whisper are stand-ins here."""
import importlib.util
import re
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
GB = 1024 ** 3
MB = 1024 ** 2
TIERS = [{"ram_gb": 8, "mb": 256}, {"ram_gb": 16, "mb": 512}, {"ram_gb": 24, "mb": 1024}, {"ram_gb": None, "mb": 2048}]


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb463", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb463"] = mod
    spec.loader.exec_module(mod)
    return mod


def fake_mx(events, top_level=True, active=1.5 * GB, cache=0.75 * GB, peak=2.0 * GB):
    """mlx.core stand-in. MLX 0.29 has the memory calls at the top level; older ones only under mx.metal."""
    mx = types.ModuleType("mlx.core")
    mx.float16 = "float16"
    calls = {
        "get_active_memory": lambda: events.append("active") or int(active),
        "get_cache_memory": lambda: events.append("cache") or int(cache),
        "get_peak_memory": lambda: events.append("peak") or int(peak),
        "reset_peak_memory": lambda: events.append("reset_peak"),
        "set_cache_limit": lambda n: events.append(("set_cache_limit", n)) or 0,
        "set_memory_limit": lambda n: events.append(("set_memory_limit", n)) or 0,
        "clear_cache": lambda: events.append("clear_cache"),
    }
    metal = types.ModuleType("mlx.core.metal")
    for k, f in calls.items():
        setattr(mx if top_level else metal, k, f)
    mx.metal = metal
    return mx


def install(monkeypatch, mx, events):
    pkg = types.ModuleType("mlx")
    pkg.core = mx
    monkeypatch.setitem(sys.modules, "mlx", pkg)
    monkeypatch.setitem(sys.modules, "mlx.core", mx)
    mw = types.ModuleType("mlx_whisper")
    mw.transcribe = lambda *a, **kw: events.append("transcribe") or {"language": "en", "segments": []}
    monkeypatch.setitem(sys.modules, "mlx_whisper", mw)


def captured(monkeypatch, T):
    """The log lines, kept here instead of the checkout's logs/transcriber.log."""
    lines = []
    monkeypatch.setattr(T, "log", lines.append)
    return lines


def mac(monkeypatch, T, on=False):
    monkeypatch.setattr(T, "MLX_MEMORY", dict(T.MLX_MEMORY, cache_limit={"enabled": on, "tiers": TIERS}))
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: T.ASR.RULES)
    return captured(monkeypatch, T)


NUMBERS_ONLY = re.compile(r"mlx memory: (cache limit \d+ MB \(computer \d+ GB\)|active [\d.]+ GB, cache [\d.]+ GB, "
                          r"peak [\d.]+ GB \(model loaded\))")


def test_rule_mirrors_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["mlx_memory"] == T.MLX_MEMORY
    tiers = T.MLX_MEMORY["cache_limit"]["tiers"]
    assert [t["ram_gb"] for t in tiers] == [8, 16, 24, None]     # 8, 16, 24 GB and more
    assert all(t["mb"] > 0 for t in tiers)
    # on since the 30.12 measurement (the growth was MLX's cache; the same text and speed with 256 MB)
    assert T.MLX_MEMORY["cache_limit"]["enabled"] is True
    assert tiers[0]["mb"] <= 256                                   # an 8 GB Mac keeps the smallest cache


def test_memory_line_is_numbers_only(T, monkeypatch):
    mac(monkeypatch, T)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    line = T.mlx_memory_line()
    assert line == "mlx memory: active 1.50 GB, cache 0.75 GB, peak 2.00 GB"
    assert re.fullmatch(r"mlx memory: active [\d.]+ GB, cache [\d.]+ GB, peak [\d.]+ GB", line)
    assert ev[-1] == "reset_peak"           # each line's peak is the peak since the previous line


def test_memory_line_with_the_older_metal_api(T, monkeypatch):
    mac(monkeypatch, T)
    ev = []
    install(monkeypatch, fake_mx(ev, top_level=False, active=GB, cache=0, peak=GB), ev)
    assert T.mlx_memory_line() == "mlx memory: active 1.00 GB, cache 0.00 GB, peak 1.00 GB"


def test_no_mlx_loaded_no_line(T, monkeypatch):
    mac(monkeypatch, T)
    monkeypatch.delitem(sys.modules, "mlx.core", raising=False)
    assert T.mlx_memory_line() is None
    assert T.MlxMemoryLog(every=1.0).tick(10.0) is None


def test_a_broken_mlx_call_logs_nothing(T, monkeypatch):
    mac(monkeypatch, T)
    ev = []
    mx = fake_mx(ev)
    mx.get_cache_memory = lambda: (_ for _ in ()).throw(RuntimeError("no device"))
    install(monkeypatch, mx, ev)
    assert T.mlx_memory_line() is None


def test_log_cadence(T, monkeypatch):
    mac(monkeypatch, T)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    m = T.MlxMemoryLog(every=300.0)
    assert m.tick(1000.0) is None           # the first tick starts the clock (the load line was logged already)
    assert m.tick(1299.0) is None
    assert m.tick(1300.0).startswith("mlx memory: ")
    assert m.tick(1301.0) is None
    assert T.MLX_MEMORY["log_every_s"] >= 60   # a few lines per call, not one per decode


@pytest.mark.parametrize("ram_gb,mb", [(8, 256), (7.5, 256), (16, 512), (12, 512), (24, 1024), (18, 1024),
                                       (32, 2048), (64, 2048)])
def test_limit_by_the_computers_memory(T, ram_gb, mb):
    rules = {"cache_limit": {"enabled": True, "tiers": TIERS}}
    assert T.mlx_cache_limit(int(ram_gb * GB), rules) == mb * MB


def test_limit_off_or_memory_unknown(T):
    assert T.mlx_cache_limit(8 * GB, {"cache_limit": {"enabled": False, "tiers": TIERS}}) is None
    assert T.mlx_cache_limit(None, {"cache_limit": {"enabled": True, "tiers": TIERS}}) is None


def test_whisper_sets_the_limit_right_after_the_model_loads(T, monkeypatch):
    logged = mac(monkeypatch, T, on=True)
    monkeypatch.setattr(T, "ram_bytes", lambda: 8 * GB)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    T.Whisper({"model": "fake", "langs": ["en"]})
    i = ev.index(("set_cache_limit", 256 * MB))
    assert ev.index("transcribe") < i       # after the load (the warm-up decode loads it)
    assert "active" in ev[i:]               # and the load line is measured after it
    mem = [x for x in logged if x.startswith("mlx memory")]
    assert mem == ["mlx memory: cache limit 256 MB (computer 8 GB)",
                   "mlx memory: active 1.50 GB, cache 0.75 GB, peak 2.00 GB (model loaded)"]
    assert all(NUMBERS_ONLY.fullmatch(x) for x in mem)


def test_the_shipped_rule_limits_an_8_gb_mac(T, monkeypatch):
    captured(monkeypatch, T)
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: T.ASR.RULES)
    monkeypatch.setattr(T, "ram_bytes", lambda: 8 * GB)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    T.Whisper({"model": "fake", "langs": ["en"]})
    assert ("set_cache_limit", 256 * MB) in ev


def test_whisper_with_the_rule_off_sets_no_limit(T, monkeypatch):
    mac(monkeypatch, T, on=False)
    monkeypatch.setattr(T, "ram_bytes", lambda: 8 * GB)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    T.Whisper({"model": "fake", "langs": ["en"]})
    assert not [e for e in ev if isinstance(e, tuple)]


def test_windows_never_touches_mlx(T, monkeypatch):
    """W4: faster-whisper on Windows. Even with an mlx.core importable and the limit on, nothing calls it."""
    logged = captured(monkeypatch, T)
    monkeypatch.setattr(T, "MLX_MEMORY", dict(T.MLX_MEMORY, cache_limit={"enabled": True, "tiers": TIERS}))
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: T.ASR.RULES_WIN)
    monkeypatch.setattr(T, "ram_bytes", lambda: 8 * GB)
    ev = []
    install(monkeypatch, fake_mx(ev), ev)
    fw = types.ModuleType("whisper_fw")

    class Shim:
        def __init__(self, model):
            self.model = model

        def language_probs(self, audio):
            return {"en": 1.0}

    fw.Shim = Shim
    fw.load_model = lambda repo, hub, compute: object()
    fw.warm = lambda shim, lang: None
    monkeypatch.setitem(sys.modules, "whisper_fw", fw)
    monkeypatch.setattr(T, "_FW_LIVE", None)      # restored to None after the test
    w = T.new_whisper({"model": "Systran/faster-whisper-small", "langs": ["en"]})
    assert isinstance(w, T.FWWhisper)
    assert T.mlx_memory_line() is None
    m = T.MlxMemoryLog(every=1.0)
    assert m.tick(0.0) is None and m.tick(5.0) is None
    assert ev == []
    assert not [x for x in logged if x.startswith("mlx memory")]
