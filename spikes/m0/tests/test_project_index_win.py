"""Windows parity C6 (with B16): the project index behind Ask (livetips_m0.project_index), the Mac's IndexService
moments and IndexRetry (PB-191): retries after 30 s, 1 min, 5 min, then a stop until the components change."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "recorder" / "src"))

from livetips_m0 import project_index as PI  # noqa: E402
from livetips_m0.evidence import app as EVA  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def test_the_index_key_is_the_recorders(tmp_path):
    import semantic
    d = tmp_path / "Northwind Sync"
    d.mkdir()
    assert PI.index_key(d) == semantic.index_key(d)


def test_retry_waits_30_60_300_then_stops_until_components_change():
    st = {}
    lines = [PI.failed(st, "r", "no module named numpy", "k1", T0) for _ in range(4)]
    assert "next try in 30 s" in lines[0] and "60 s" in lines[1] and "300 s" in lines[2] and "stopped" in lines[3]
    assert PI.failed(st, "r", "no module named numpy", "k1", T0) is None
    assert PI.verdict(st, "r", "k1", T0 + dt.timedelta(days=1))["verdict"] == "stopped"
    assert PI.verdict(st, "r", "k2", T0)["verdict"] == "run" and "r" not in st
    st2 = {}
    PI.failed(st2, "r", "a", "k", T0)
    assert PI.verdict(st2, "r", "k", T0 + dt.timedelta(seconds=10))["verdict"] == "wait"
    assert PI.verdict(st2, "r", "k", T0 + dt.timedelta(seconds=31))["verdict"] == "run"
    PI.failed(st2, "r", "b", "k", T0)                 # a different error starts the count again
    assert st2["r"]["failures"] == 1 and st2["r"]["signature"] == "b"
    PI.failed(st2, "r", None, "k", T0)                # no line captured: the error before
    assert st2["r"]["failures"] == 2


def _ix(tmp_path, results, alive=True):
    sup = tmp_path / "sup"
    (sup / "state").mkdir(parents=True, exist_ok=True)
    calls = []

    def run(args):
        calls.append(args)
        r = results.pop(0)
        if r.get("code") == 0:
            d = PI.index_dir(args[3], sup)
            d.mkdir(parents=True, exist_ok=True)
            (d / "index.sqlite").write_bytes(b"x")
        return r
    clock = {"t": T0}
    ix = PI.Index(sup, sup / "state" / "ai-state.json", run=run, now=lambda: clock["t"], alive=lambda _: alive)
    lt = tmp_path / "lt"
    lt.write_text("#", encoding="utf-8")
    root = tmp_path / "nw"
    root.mkdir(exist_ok=True)
    return ix, calls, clock, ["python", str(lt)], str(root)


def test_a_run_builds_the_index_and_ask_gets_the_lt_arguments(tmp_path, monkeypatch):
    monkeypatch.delenv("LT_INDEX_DIR", raising=False)
    ix, calls, _c, lt, root = _ix(tmp_path, [{"code": 0, "out": ""}])
    assert ix.lt_args(root, lt)["args"] == []
    out = ix.index(root, lt, "k")
    assert out["status"] == "done" and out["index"] and calls == [[lt[0], lt[1], "index", root]]
    assert ix.lt_args(root, lt)["args"] == ["--lt", lt[0], lt[1]]


def test_never_during_a_call(tmp_path, monkeypatch):
    monkeypatch.delenv("LT_INDEX_DIR", raising=False)
    ix, calls, _c, lt, root = _ix(tmp_path, [])
    EVA.call_start(ix.ai_state, 4242, T0)
    assert ix.index(root, lt, "k")["status"] == "call" and calls == []


def test_a_failure_waits_and_reindex_tries_at_once(tmp_path, monkeypatch):
    monkeypatch.delenv("LT_INDEX_DIR", raising=False)
    err = {"code": 1, "out": "  [1/9] a.md (3 chunks, 1 s)\nlt: the search model bge-m3 is not available"}
    ix, calls, clock, lt, root = _ix(tmp_path, [dict(err), dict(err), {"code": 0}])
    out = ix.index(root, lt, "k")
    assert out["status"] == "failed" and "next try in 30 s" in out["log"] and "bge-m3" in out["retry"]["signature"]
    assert ix.index(root, lt, "k")["status"] == "wait" and len(calls) == 1
    clock["t"] = T0 + dt.timedelta(seconds=31)
    assert ix.index(root, lt, "k")["status"] == "failed" and len(calls) == 2
    assert ix.index(root, lt, "k", reset=True)["status"] == "done" and ix.status(root)["retry"] is None


def test_a_missing_folder_or_lt_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("LT_INDEX_DIR", raising=False)
    ix, calls, _c, lt, root = _ix(tmp_path, [])
    assert ix.index(str(tmp_path / "gone"), lt)["status"] == "no_folder"
    assert ix.index(root, ["python", str(tmp_path / "nolt")])["status"] == "no_lt"
    assert calls == []
    assert json.loads(json.dumps(ix.status(root)))["index"] is False
