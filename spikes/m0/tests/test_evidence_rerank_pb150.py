"""PB-150: the rerank of the related evidence before the cut (preparation only, local, silent fallback, a setting).

The rerank moves an item by the cosine of the call's query vector with its stored snippet vectors, inside a band
below the one-point step between a seed claim, a one-hop and a two-hop item. No query vector, no stored vectors or an
error: the same list in the same order. Invented data only, US names."""
import struct
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from test_evidence_related_pb53_s1 import _select, env, world  # noqa: E402,F401

from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import rerank as RR  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402

RULES = Path(REL.__file__).resolve().parents[4] / "rules" / "evidence.yaml"


def _it(key, rank, said="2026-11-01T00:00:00Z"):
    return {"item_key": key, "rank": rank, "said_at": said, "kind": "claim"}


# ---------------------------------------------------------------- order (pure)

def test_order_moves_items_by_similarity_inside_their_tier():
    items = [_it("a", 3.0), _it("b", 3.0), _it("c", 2.0), _it("d", 2.0)]
    sims = {0: 0.10, 1: 0.90, 2: 0.20, 3: 0.80}
    out, info = RR.order(items, sims, 0.9)
    assert [i["item_key"] for i in out] == ["b", "a", "d", "c"]
    assert info["used"] is True and info["moved"] == 4
    assert [i["item_key"] for i in items] == ["a", "b", "c", "d"]       # the input list is not changed


def test_order_never_lifts_a_lower_tier_over_a_higher_one():
    # the least similar seed claim (3.0) stays above the most similar two-hop item (1.0)
    items = [_it("seed", 3.0), _it("hop1", 2.0), _it("hop2", 1.0)]
    out, _ = RR.order(items, {0: 0.0, 1: 0.5, 2: 1.0}, 0.9)
    assert [i["item_key"] for i in out] == ["seed", "hop1", "hop2"]


def test_order_keeps_an_item_without_a_vector_at_its_rank():
    items = [_it("topic", 2.0), _it("x", 2.0), _it("y", 2.0)]
    out, _ = RR.order(items, {1: 0.0, 2: 1.0}, 0.9)
    assert [i["item_key"] for i in out] == ["y", "topic", "x"]
    assert out[1]["rank"] == 2.0 and "rank_before" not in out[1]


def test_order_is_a_no_op_on_empty_input_one_vector_a_flat_set_or_weight_zero():
    assert RR.order([], {}, 0.9) == ([], {"used": False, "scored": 0, "why": "empty"})
    items = [_it("a", 1.0), _it("b", 2.0)]
    for sims, w in (({0: 0.5}, 0.9), ({0: 0.4, 1: 0.4}, 0.9), ({0: 0.1, 1: 0.9}, 0.0)):
        out, info = RR.order(items, sims, w)
        assert out is items and info["used"] is False


# ---------------------------------------------------------------- apply (the fallback)

def test_apply_without_a_query_vector_or_a_store_returns_the_same_list():
    items = [_it("a", 1.0)]
    assert RR.apply(None, items, [1.0, 0.0], {"rerank_weight": 0.9})[0] is items
    out, info = RR.apply(object(), items, None, {"rerank_weight": 0.9})
    assert out is items and info["used"] is False and info["why"] == "no query vector"
    assert RR.apply(object(), [], [1.0], {}) == ([], {"used": False, "why": "empty", "ms": 0.0})


def test_apply_on_an_error_keeps_the_order_silently(monkeypatch):
    items = [_it("a", 1.0), _it("b", 2.0)]

    def boom(*a, **k):
        raise RuntimeError("vec")
    monkeypatch.setattr(RR, "similarities", boom)
    out, info = RR.apply(object(), items, [1.0], {"rerank_weight": 0.9})
    assert out is items and info["used"] is False and info["why"] == "error (RuntimeError)"


# ---------------------------------------------------------------- select (the step in place)

DIM = 4


def _vec(x):
    return struct.pack("<{}e".format(DIM), *x)


def _store_vectors(path):
    """Stored snippet vectors: the snippets that say "SSO" point one way, every other snippet another."""
    st = S.Store.open(path=path)
    try:
        with st.conn:
            for sid, text in st.q("SELECT id, text FROM snippet"):
                st.conn.execute("UPDATE snippet SET vec=? WHERE id=?",
                                (_vec((1, 0, 0, 0) if "SSO" in (text or "") else (0, 1, 0, 0)), sid))
    finally:
        st.close()


def _keys(b):
    return [i["item_key"] for i in b["items"]]


def test_select_with_the_rerank_on_and_no_query_vector_is_byte_equal_to_off(env):
    root, path = world(env)
    _store_vectors(path)
    off = _select(root, path, rerank=False)
    on = _select(root, path, rerank=True)           # LT_EVIDENCE_NO_VECTORS=1 (env): no query vector
    assert [i["text_rendered"] for i in on["items"]] == [i["text_rendered"] for i in off["items"]]
    assert on["rerank"] == {"used": False, "why": "no query vector", "ms": 0.0}
    assert off["rerank"] == {"used": False, "why": "off"}


def test_select_reranks_with_a_query_vector_and_keeps_the_same_facts_and_limits(env, monkeypatch):
    root, path = world(env)
    _store_vectors(path)
    monkeypatch.setattr(REL, "query_vector", lambda *a, **k: [1.0, 0.0, 0.0, 0.0])
    off = _select(root, path, rerank=False)
    on = _select(root, path, rerank=True)
    assert on["rerank"]["used"] is True and on["rerank"]["scored"] >= 2
    assert on["vectors"] is True
    assert len(on["items"]) <= int(REL.load_prep()["items"])
    # the same pool (both with the query vector): the passages that point the query's way come first and stay
    # in the section's four places; nothing new appears, only the order and the cut change
    sso = [("SSO" in (i.get("text") or "")) for i in on["items"] if i["section"] == "passages"]
    assert sso and sso == sorted(sso, reverse=True) and sso[0]
    assert sum(sso) >= sum("SSO" in (i.get("text") or "") for i in off["items"] if i["section"] == "passages")
    for it in on["items"]:
        assert it["text_rendered"].startswith("[" + it["n"] + "] ")


def test_select_with_the_rerank_off_never_runs_it(env, monkeypatch):
    root, path = world(env)

    def boom(*a, **k):
        raise AssertionError("the rerank ran while off")
    monkeypatch.setattr(RR, "apply", boom)
    b = _select(root, path)                          # prep.rerank is false by default
    assert b["rerank"] == {"used": False, "why": "off"}
    b = _select(root, path, prep=dict(REL.load_prep(), ms=0, rerank=True), rerank=False)
    assert b["rerank"]["why"] == "off"


def test_the_config_feature_wins_over_the_rules_default(monkeypatch):
    seen = []
    monkeypatch.setattr(REL, "open_store", lambda req: None)
    monkeypatch.setattr(REL, "select", lambda st, **k: seen.append(k.get("rerank")) or {"items": [],
                                                                                         "readiness": {"class": "x"}})
    monkeypatch.setattr(REL, "build_inputs", lambda req, raw, tr: {"meeting": {}, "scope": None, "as_of": None,
                                                                    "taken": {}, "user_note": "", "root": "",
                                                                    "stems": []})
    for feats, want in (({"evidence_rerank": False}, False), ({"evidence_rerank": True}, True), ({}, None),
                        ({"evidence_rerank": "yes"}, None)):
        REL.for_build({"features": feats}, [], None, [])
        assert seen[-1] is want, feats


def test_rules_and_defaults_agree_and_the_rerank_is_off_by_default():
    rules = yaml.safe_load(RULES.read_text(encoding="utf-8"))["prep"]
    for key in ("rerank", "rerank_weight"):
        assert rules[key] == REL.PREP_DEFAULTS[key], key
    assert rules["rerank"] is False
    assert 0 < rules["rerank_weight"] < 1.0           # below the step between seed, hop1 and hop2


def test_the_bench_default_run_is_unchanged_and_the_options_reach_select(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("g0_run_pb150", Path(__file__).parents[1] / "bench" / "g0" / "run.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    assert bench.prep_select_opts() == {"vectors": False}         # as before PB-150: no vectors, the rules' rerank

    class Emb:
        port = 4321
    monkeypatch.setitem(bench.PREP_OPTS, "embedder", Emb())
    monkeypatch.setitem(bench.PREP_OPTS, "rerank", True)
    assert bench.prep_select_opts() == {"vectors": True, "embed_port": 4321, "rerank": True}


def test_the_live_path_never_reranks():
    m0 = Path(REL.__file__).resolve().parents[1]
    for name in ("evidence/live.py", "engine.py"):
        src = (m0 / name).read_text(encoding="utf-8")
        assert "rerank" not in src and "REL.select(" not in src, name
