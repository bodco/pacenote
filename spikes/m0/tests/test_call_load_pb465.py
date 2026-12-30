"""PB-465: the load of a call reaches the server (call_ended, app part).

- the app's call_ended (rules/analytics.yaml) is the server's block, compared with its copy kept here as a fixture
  (fixtures/server_call_ended_pb465.json); this runs everywhere, with or without the server repo beside the app;
- load_reason's list is exactly what transcriber.load_decision can return, plus none and other;
- the raw facts of a call become the agreed buckets (fixtures/call_load_pb465.json, the same vectors CoreChecks runs
  for the Mac), every value a closed word of the catalog, never a model path or a number;
- the Windows path (call --ended with a load block) sends them with call_ended;
- the weekly usage log's asr_rtf and queue_peak use the same buckets (the server dropped the old asr_rtf ones).
"""
import ast
import json
import random
from pathlib import Path

import pytest
import yaml

from livetips_m0 import analytics as an

REPO = Path(__file__).resolve().parents[3]
RULES = REPO / "rules"
FIX = Path(__file__).resolve().parent / "fixtures"
SERVER_YAML = REPO.parent / "server" / "src" / "pacenote_server" / "analytics_events.yaml"
LOAD = ("asr_rtf", "queue_peak", "on_battery", "energy", "mem_pressure", "swap_peak", "mem_class", "load_mode",
        "load_reason", "speech_model", "battery_per_hour")


@pytest.fixture(autouse=True)
def repo_rules(monkeypatch):
    monkeypatch.setattr(an, "RULES", RULES)
    an._CAT.update(path=None, cat=None)


def resolved(cat: dict, event: str) -> dict:
    """An event's parameters with each type as the server checks it (a type of `types`, or an enum's values)."""
    out = {}
    for k, t in (cat["events"][event] or {}).items():
        if t in cat["types"]:
            out[k] = dict(cat["types"][t])
        else:
            out[k] = {"kind": "enum", "values": list(cat["enums"][t])}
    return out


def app_catalog() -> dict:
    return yaml.safe_load((RULES / "analytics.yaml").read_text(encoding="utf-8"))


def fixture() -> dict:
    return json.loads((FIX / "server_call_ended_pb465.json").read_text(encoding="utf-8"))


def test_call_ended_is_the_servers_block():
    fx = fixture()
    app = resolved(app_catalog(), "call_ended")
    only_app = set(fx["_app_only"])
    assert {k: v for k, v in app.items() if k not in only_app} == fx["call_ended"]
    assert only_app <= set(app), "an app-only parameter listed in the fixture is gone: drop it from _app_only"
    for k in LOAD:
        assert k in app, k


def test_the_server_repo_beside_has_the_same_block():
    """When the server repo lies beside the app, its call_ended is the fixture's. A server checkout from before
    PB-465-SRV (no mem_pressure yet) is said out loud as a skip, never passed in silence."""
    if not SERVER_YAML.exists():
        pytest.skip("no server repo beside the app: the fixture test above is the contract")
    cat = yaml.safe_load(SERVER_YAML.read_text(encoding="utf-8"))
    srv = resolved(cat, "call_ended")
    if "mem_pressure" not in srv:
        pytest.skip("the server repo beside the app is from before PB-465-SRV (no mem_pressure in call_ended)")
    assert srv == fixture()["call_ended"]


def test_load_reasons_are_what_load_decision_returns():
    src = (REPO / "recorder" / "src" / "transcriber.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "load_decision")
    reasons = {r.value.elts[1].value for r in ast.walk(fn)
               if isinstance(r, ast.Return) and isinstance(r.value, ast.Tuple)
               and isinstance(r.value.elts[1], ast.Constant) and isinstance(r.value.elts[1].value, str)}
    assert reasons == {"manual", "benchmark", "battery", "thermal", "memory"}
    assert app_catalog()["enums"]["load_reason"] == sorted(reasons, key=list(an.LOAD_REASONS).index) + ["none", "other"]


VECTORS = json.loads((FIX / "call_load_pb465.json").read_text(encoding="utf-8"))["vectors"]


@pytest.mark.parametrize("v", VECTORS, ids=[v["name"] for v in VECTORS])
def test_facts_become_the_agreed_buckets(v):
    assert an.call_load_params(v["facts"]) == v["params"]


def test_every_value_is_a_closed_word_of_the_catalog():
    cat = resolved(app_catalog(), "call_ended")
    rnd = random.Random(465)
    for _ in range(3000):
        facts = {"minutes": rnd.randint(0, 300), "asr_rtf": rnd.uniform(0, 5), "queue_peak": rnd.randint(0, 500),
                 "battery_share": rnd.random(), "energy_mw": rnd.randint(0, 5000),
                 "mem_pressure": rnd.choice(["normal", "warn", "critical", "unknown"]), "swap_mb": rnd.randint(0, 20000),
                 "mem_bytes": rnd.randint(1, 256) * 2 ** 30 - rnd.randint(0, 2 ** 29),
                 "load_mode": rnd.choice(["full", "light"]),
                 "load_reason": rnd.choice([None, "manual", "battery", "x"]),
                 "asr_model": rnd.choice(["mlx-community/whisper-large-v3-turbo", "/Users/mike/models/x", "a"]),
                 "all_battery": True, "batt_start": rnd.randint(0, 100), "batt_end": rnd.randint(0, 100)}
        p = an.call_load_params(facts)
        for k, val in p.items():
            assert isinstance(val, str) and val in cat[k]["values"], (k, val)
            assert an.valid("call_ended", k, an.catalog()["events"]["call_ended"][k], val, None), (k, val)
        assert "/" not in json.dumps(p), "never a model path"


def test_windows_call_ended_carries_the_load(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setenv("LT_SUPPORT_DIR", str(d))
    monkeypatch.setattr(an, "RULES", RULES)
    an._CAT.update(path=None, cat=None)
    md = tmp_path / "live" / "2026-12-30-1000-weekly-sync.app.md"
    md.parent.mkdir(parents=True)
    md.write_text("# Weekly sync\n\n**[10:00:05] Mike:** Hello.\n", encoding="utf-8", newline="")
    an.consent(d, True, {}, None, {}, 1798624800.0)
    load = VECTORS[1]["facts"]
    r = an.call_events(d, md=md, ended={"minutes": 60, "rated": 0, "load": load}, now=1798624800.0)
    assert "call_ended" in r["queued"]
    q = an.queue_dir(d) / "open.jsonl"
    ev = [json.loads(x) for x in q.read_text(encoding="utf-8").splitlines()]
    p = next(e["p"] for e in ev if e["e"] == "call_ended")
    assert {k: p[k] for k in VECTORS[1]["params"]} == VECTORS[1]["params"]
    assert "on_battery" in p and not isinstance(p["on_battery"], bool) and "energy_mw" not in p


def test_usage_log_buckets_are_the_servers():
    """The weekly usage log (schema 1) sends asr_rtf and queue_peak; the server keeps only values of its buckets, so
    the app's own edges (0-0.4, 0.6-1, 1+, 21-100, 100+) were dropped there. Swift's SpeechModel buckets are checked
    by CoreChecks with the same words."""
    swift = (REPO / "app" / "Sources" / "LiveTipsCore" / "SpeechModel.swift").read_text(encoding="utf-8")
    cat = resolved(app_catalog(), "call_ended")
    for w in cat["asr_rtf"]["values"] + cat["queue_peak"]["values"]:
        assert f'"{w}"' in swift, w
    for old in ('"0-0.4"', '"0.4-0.6"', '"0.6-1"', '"1+"', '"21-100"', '"100+"'):
        assert old not in swift, old
