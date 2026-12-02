"""PB-157 bench scripts: the busiest day is one real day, and the Claude Max weekly share is an unrounded ceiling."""
import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

COST = Path(__file__).resolve().parents[1] / "bench" / "cost"


def _load(monkeypatch, name):
    # memory_cost sets these at import; keep them out of the rest of the session
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.setenv("LT_SUPPORT_DIR", str(COST / "_unused"))
    monkeypatch.syspath_prepend(str(COST.parents[1]))
    spec = importlib.util.spec_from_file_location("pb157_" + name, COST / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


class _Store:
    def __init__(self, texts):
        self.texts = texts

    def q(self, sql, ids):
        return [{"text": self.texts[i]} for i in ids]


def test_read_max_is_one_real_day(monkeypatch, tmp_path):
    M = _load(monkeypatch, "memory_cost")
    today = dt.date(2026, 12, 2)
    # 11-30: three short parts (most parts); 12-01: one long part (most tokens)
    docs = {"a.md": "2026-11-30", "b.md": "2026-12-01"}
    segs = [({"kind": "doc", "uri": "a.md", "id": 1}, {"chars": 10, "snippet_ids": [0]}),
            ({"kind": "doc", "uri": "a.md", "id": 1}, {"chars": 10, "snippet_ids": [1]}),
            ({"kind": "doc", "uri": "a.md", "id": 1}, {"chars": 10, "snippet_ids": [2]}),
            ({"kind": "doc", "uri": "b.md", "id": 2}, {"chars": 900, "snippet_ids": [3]})]
    st = _Store(["x" * 10, "x" * 10, "x" * 10, "y" * 900])
    monkeypatch.setattr(M, "pending_segments", lambda s: segs)
    monkeypatch.setattr(M, "breakdown", lambda s: {})
    monkeypatch.setattr(M, "_mtime_day", lambda p: docs.get(Path(p).name))
    monkeypatch.setattr(M.W, "estimate", lambda *a, **k: {"tokens_in": 0, "segments": 4})
    monkeypatch.setattr(M.W, "tokens", lambda text, route: len(text))

    out = M.files_changed_by_day(tmp_path, st, days=7, today=today)
    mx = out["read_max"]
    # the busiest day by parts has 30 text tokens; 900 belongs to another day and must not be mixed in
    assert (mx["parts"], mx["text_tokens"]) == (3, 30)
    assert mx["day"] == "2026-11-30"
    real = out["read_by_day"][mx["day"]]
    assert {k: mx[k] for k in real} == real            # every field from that one day, none from another


def test_claude_week_ceiling_not_rounded_down(monkeypatch):
    Z = _load(monkeypatch, "summarize")
    run = {"requests": 61, "seven_day": {"before": 43.0, "after": 43.0, "delta": 0.0}}
    per = Z.week_ceiling_per_request(run)
    assert per == pytest.approx(1 / 61)
    assert per * 100 > 1.6                              # the old "1.6 per 100" understated the ceiling
    # no weekly reading is unknown, never 0 (a 0 would print as a free weekly share)
    assert Z.week_ceiling_per_request({"requests": 61, "seven_day": {"delta": None}}) is None
    assert Z.week_ceiling_per_request({"requests": 0, "seven_day": {"delta": 1.0}}) is None
    assert Z.week_ceiling_per_request({"requests": 61, "seven_day": {"delta": 3.0}}) == pytest.approx(3 / 61)
    # a ceiling is rounded up, never to nearest: 288 parts at 1/61 is 4.7213 -> 4.73, 1/61*100 = 1.6393 -> 1.64
    assert Z.ceil2(288 / 61) == 4.73
    assert Z.ceil2(100 / 61) == 1.64
    assert Z.ceil2(1.0) == 1.0


def test_missing_week_reading_shows_unknown(monkeypatch):
    Z = _load(monkeypatch, "summarize")
    monkeypatch.setattr(Z, "CLAUDE_WEEK_PCT_PER_REQUEST_AT_MOST", None)
    e = {"segments": 288, "tokens_in": 1000, "tokens_out_typical": 100, "usd_typical": None, "usd_cap": None}
    assert Z.shares(e)["pct_week_claude_max_at_most"] is None
    assert Z.unknown(None) == "unknown" and Z.unknown(0.0) == 0.0


@pytest.mark.parametrize("fail", [False, True])
def test_size_root_deletes_owner_store(monkeypatch, tmp_path, fail):
    M = _load(monkeypatch, "memory_cost")
    runs = tmp_path / "runs"
    (runs / "stores").mkdir(parents=True)
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setattr(M, "RUNS", runs)
    monkeypatch.setattr(M.IG, "ingest", lambda st, root, quiet_s=0: None)

    def changed(p, st):
        if fail:
            raise RuntimeError("boom")
        return {"by_day": {}}
    monkeypatch.setattr(M, "files_changed_by_day", changed)
    monkeypatch.setattr(M, "measure", lambda name, p, st: (st.close(), {"sources": 1})[1])
    if fail:
        with pytest.raises(RuntimeError):
            M.size(str(proj))
    else:
        assert M.size(str(proj))["given"]["sources"] == 1
    assert not list((runs / "stores").glob("given.sqlite*"))      # the owner's text is not left on disk
