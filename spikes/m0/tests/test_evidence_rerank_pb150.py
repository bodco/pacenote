"""PB-150: the rerank of the related evidence before the cut (preparation only, local, silent fallback, a setting).

The rerank moves an item by the cosine of the call's query vector with its stored snippet vectors, by at most
weight/2 up or down: items more than `weight` apart in rank never swap, closer ones can, whatever their kind. No query
vector, no stored vectors or an error: the same list in the same order. Invented data only, US names."""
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


def test_order_never_swaps_items_more_than_the_weight_apart():
    # the least similar item stays above the most similar one when their ranks are more than the weight apart,
    # also with _score-like ranks (a seed with bonuses, a hop1 with a recency bonus)
    items = [_it("seed", 3.5), _it("hop1", 2.5), _it("hop2", 1.0)]
    out, _ = RR.order(items, {0: 0.0, 1: 0.5, 2: 1.0}, 0.9)
    assert [i["item_key"] for i in out] == ["seed", "hop1", "hop2"]
    items = [_it("seed", 3.0), _it("hop1", 2.05)]
    out, _ = RR.order(items, {0: 0.0, 1: 1.0}, 0.9)
    assert [i["item_key"] for i in out] == ["seed", "hop1"]


def test_order_can_lift_a_hop_item_over_a_seed_less_than_the_weight_above_it():
    # the real limit, stated as behaviour: _score ranks are not tiered, so a close hop1 item can pass a seed claim
    items = [_it("seed", 3.0), _it("hop1", 2.5)]
    out, _ = RR.order(items, {0: 0.1, 1: 0.9}, 0.9)
    assert [i["item_key"] for i in out] == ["hop1", "seed"]
    assert [i["rank"] for i in out] == [2.95, 2.55] and [i["rank_before"] for i in out] == [2.5, 3.0]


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
    assert 0 < rules["rerank_weight"] < 1.0           # a small band: only near ranks can swap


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


def test_the_snapshot_keeps_the_walk_score_not_the_reranked_rank(env, monkeypatch):
    # the snapshot's score stays the selection's own _score (rank_before) when the rerank moved the item
    from test_evidence_related_pb53_s1 import CS, G
    root, path = world(env)
    _store_vectors(path)
    monkeypatch.setattr(REL, "query_vector", lambda *a, **k: [1.0, 0.0, 0.0, 0.0])
    st = S.Store.open(path=path, readonly=True)
    try:
        req = CS.with_scope(G.request(root, "codex"))
        inp = REL.build_inputs(req, [], None)
        b = REL.select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                       root=str(root), stems=inp["stems"], prep=dict(REL.load_prep(), ms=0), rerank=True)
        doc = REL.snapshot_doc(st, b, req)
    finally:
        st.close()
    moved = [i for i in b["items"] if "rank_before" in i and i["rank_before"] != i["rank"]]
    assert b["rerank"]["used"] is True and moved
    score = {i["item_key"]: i["score"] for i in doc["items"]}
    for it in b["items"]:
        assert score[it["item_key"]] == it.get("rank_before", it["rank"])


def test_the_live_path_never_reranks():
    m0 = Path(REL.__file__).resolve().parents[1]
    for name in ("evidence/live.py", "engine.py"):
        src = (m0 / name).read_text(encoding="utf-8")
        assert "rerank" not in src and "REL.select(" not in src, name
    # the whole package: only related.py (select, for_build) and rerank.py itself know the rerank, so a new caller
    # elsewhere (a live module importing rerank or passing rerank=) fails here
    knows = sorted(p.relative_to(m0).as_posix() for p in m0.rglob("*.py") if "rerank" in p.read_text(encoding="utf-8"))
    assert knows == ["evidence/related.py", "evidence/rerank.py"], knows
