"""PB-354 (research P-16, owner decision 3, rules/asr.yaml > load_mode): the load mode Auto / Full / Light.

- Light: no line embedding in the call, voices named after the call, longer phrases; only Light by hand takes the
  lightest model on this computer, never over a model the start request or the person chose.
- Auto turns Light on over the benchmark bar, on battery under 20%, on a thermal limit or on memory pressure, with the
  model the measured pick chose (owner rule W3: never a lighter model by itself).
- Auto with no trigger and Full leave the call's config as before.
No call text, no names: config dicts and the app's power signals only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "recorder/src/transcriber.py"
sys.path.insert(0, str(ROOT / "spikes/m0"))

TURBO = "mlx-community/whisper-large-v3-turbo"
SMALL = "mlx-community/whisper-small-mlx"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb354", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb354"] = mod
    spec.loader.exec_module(mod)
    return mod


def root_with(tmp_path, state=None, power=None):
    (tmp_path / "state").mkdir(exist_ok=True)
    if state is not None:
        (tmp_path / "asr_model.json").write_text(json.dumps(state), encoding="utf-8")
    if power is not None:
        (tmp_path / "state" / "power.json").write_text(json.dumps(power), encoding="utf-8")
    return tmp_path


def base_cfg(T, **kw):
    cfg = dict(T.DEFAULTS)
    cfg.update(model=TURBO, asr_model_source="default", asr_model_wanted=None, on_battery=False)
    cfg.update(kw)
    return cfg


def mac_rules(T):
    return T.ASR.rules_for("darwin")


# ---------------------------------------------------------------- the rule

def test_rule_mirrors_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((ROOT / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["load_mode"] == T.LOAD_RULES


def test_setting_reads_the_three_modes_and_defaults_to_auto(T):
    assert T.load_setting({"load_mode": "light"}) == "light"
    assert T.load_setting({"load_mode": "FULL"}) == "full"
    assert T.load_setting({"load_mode": "turbo"}) == "auto"
    assert T.load_setting({}) == "auto" and T.load_setting(None) == "auto"


@pytest.mark.parametrize("signals,rtf,want", [
    ({}, None, (False, None)),
    ({}, 0.5, (False, None)),
    ({}, 0.8, (True, "benchmark")),
    ({"on_battery": True, "battery_percent": 15}, None, (True, "battery")),
    ({"on_battery": True, "battery_percent": 20}, None, (False, None)),
    ({"on_battery": False, "battery_percent": 10}, None, (False, None)),     # charging: not battery
    ({"thermal": "serious"}, None, (True, "thermal")),
    ({"thermal": "fair"}, None, (False, None)),
    ({"memory": "warn"}, None, (True, "memory")),
    ({"memory": "normal", "thermal": "nominal"}, None, (False, None)),
])
def test_auto_triggers(T, signals, rtf, want):
    assert T.load_decision("auto", signals, rtf, 0.6) == want


def test_full_never_and_light_always(T):
    hot = {"on_battery": True, "battery_percent": 5, "thermal": "critical", "memory": "critical"}
    assert T.load_decision("full", hot, 2.0, 0.6) == (False, None)
    assert T.load_decision("light", {}, None, 0.6) == (True, "manual")


# ---------------------------------------------------------------- the call's config

def test_auto_with_no_trigger_leaves_the_config_as_before(T, tmp_path):
    root = root_with(tmp_path)
    before = base_cfg(T)
    cfg = T.resolve_load(dict(before), root=root, have=lambda r: True)
    added = {k: cfg[k] for k in cfg if k not in before}
    assert added == {"load_setting": "auto", "load_mode": "full", "load_reason": None}
    assert {k: cfg[k] for k in before} == before


def test_full_leaves_the_config_as_before_even_on_a_low_battery(T, tmp_path):
    root = root_with(tmp_path, state={"load_mode": "full"}, power={"on_battery": True, "battery_percent": 8})
    before = base_cfg(T, on_battery=True)
    cfg = T.resolve_load(dict(before), root=root, have=lambda r: True)
    assert {k: cfg[k] for k in before} == before and cfg["load_mode"] == "full"


def test_auto_on_a_low_battery_lightens_the_call_but_keeps_the_model(T, tmp_path):
    root = root_with(tmp_path, power={"on_battery": True, "battery_percent": 15, "thermal": "nominal", "memory": "normal"})
    cfg = T.resolve_load(base_cfg(T, on_battery=True), root=root, have=lambda r: True)
    assert (cfg["load_mode"], cfg["load_reason"]) == ("light", "battery")
    assert cfg["semantic_enabled"] is False and cfg["load_semantic_off"] is True
    assert cfg["voices_after_call"] is True
    assert cfg["soft_segment"] == 10.0
    assert cfg["model"] == TURBO and cfg["asr_model_source"] == "default"      # W3: no lighter model by itself


def test_auto_over_the_benchmark_bar(T, tmp_path):
    root = root_with(tmp_path, state={"measured": {TURBO: {"power": 1.25}}})      # RTF 0.8 over max_rtf 0.6
    cfg = T.resolve_load(base_cfg(T), root=root, have=lambda r: True)
    assert (cfg["load_mode"], cfg["load_reason"]) == ("light", "benchmark") and cfg["model"] == TURBO


def test_light_by_hand_takes_the_lightest_model_here(T, tmp_path, monkeypatch):
    mac = mac_rules(T)
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: mac)
    root = root_with(tmp_path, state={"load_mode": "light"})
    cfg = T.resolve_load(base_cfg(T, asr_model_source="measured"), root=root, have=lambda r: True)
    assert (cfg["load_mode"], cfg["load_reason"]) == ("light", "manual")
    assert cfg["model"] == SMALL and cfg["asr_model_source"] == "light"


def test_light_by_hand_names_the_model_to_download_when_none_is_here(T, tmp_path, monkeypatch):
    mac = mac_rules(T)
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: mac)
    root = root_with(tmp_path, state={"load_mode": "light"})
    cfg = T.resolve_load(base_cfg(T), root=root, have=lambda r: r == TURBO)
    assert cfg["model"] == TURBO and cfg["asr_model_wanted"] == SMALL     # the call never downloads it


@pytest.mark.parametrize("source", ["pinned", "person"])
def test_light_by_hand_keeps_a_chosen_model(T, tmp_path, monkeypatch, source):
    mac = mac_rules(T)
    monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: mac)
    root = root_with(tmp_path, state={"load_mode": "light"})
    cfg = T.resolve_load(base_cfg(T, asr_model_source=source), root=root, have=lambda r: True)
    assert cfg["model"] == TURBO and cfg["voices_after_call"] is True


def test_windows_has_no_lighter_live_model(T):
    assert T.lightest_model(T.ASR.rules_for("win32"), lambda r: True) == (None, None)


def test_a_semantic_layer_already_off_is_not_claimed_by_light(T, tmp_path):
    root = root_with(tmp_path, state={"load_mode": "light"})
    cfg = T.resolve_load(base_cfg(T, semantic_enabled=False), root=root, have=lambda r: False)
    assert cfg["semantic_enabled"] is False and "load_semantic_off" not in cfg


def test_a_longer_soft_cut_from_config_json_is_kept(T, tmp_path):
    root = root_with(tmp_path, state={"load_mode": "light"})
    cfg = T.resolve_load(base_cfg(T, soft_segment=12.0), root=root, have=lambda r: False)
    assert cfg["soft_segment"] == 12.0


def test_the_call_start_applies_it_and_reports_it(T):
    src = SRC.read_text(encoding="utf-8")
    assert "    resolve_model(cfg, req.get(\"model\"))\n    resolve_load(cfg)" in src
    assert "AfterCallVoices(bool(cfg.get(\"voices_after_call\")) or not voices_live(stored_rtf(cfg)), allow=voices_may_wait()," in src   # PB-378: never on the Mac
    assert "status.update(load_mode=" in src


def test_light_by_hand_downloads_the_lighter_model_when_none_is_here(T, monkeypatch, tmp_path):
    """A fast Mac has only the default model: Light by hand kept it silently and nothing offered the lighter one."""
    import types
    A, r = T.ASR, mac_rules(T)
    only_turbo, small_too = (lambda x: x == TURBO), (lambda x: x in (TURBO, SMALL))
    assert A.light_missing({"load_mode": "light"}, only_turbo, r) == SMALL
    assert A.light_missing({"load_mode": "light"}, small_too, r) is None
    assert A.light_missing({"load_mode": "auto"}, only_turbo, r) is None          # owner rule W3: Auto never does
    assert A.light_missing({"load_mode": "light", "choice": TURBO}, only_turbo, r) is None
    got = []
    monkeypatch.setitem(sys.modules, "huggingface_hub",
                        types.SimpleNamespace(snapshot_download=lambda repo, cache_dir: got.append(repo)))
    monkeypatch.setattr(A, "_say_clip", lambda *a: None)                          # also on a Mac without speech synthesis
    (tmp_path / A.STATE_NAME).write_text(json.dumps({"load_mode": "light"}), encoding="utf-8")
    A.bench(tmp_path, tmp_path / "hub", r, out=lambda s: None)
    assert SMALL in got
