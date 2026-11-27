"""PB-53 G3 S1 on the G0 fixture (spec section 16, S1): the product walk equals the bench's hop_items, and
filter_text drops no line of the block on any scope decide() returns. Invented data only (bench/g0/fixtures:
Northpoint, clients Acme and Globex, US names)."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

from livetips_m0 import client_scope as CS
from livetips_m0.evidence import related as REL


@pytest.fixture(scope="module")
def g0c(tmp_path_factory):
    """The G0 fixture's small set as variant C sees it (bench/g0/run.py evaluate_v2: build_v2, the extraction replay,
    the topic step when S4 is ready), and every gold v2 row asked through the bench's own ask() with a spy on
    hop_items: the roots, scope, as_of, exclusions and k of each call, and what hop_items returned."""
    spec =importlib.util.spec_from_file_location("g0run_pb53", str(Path(__file__).parents[1] / "bench" / "g0" / "run.py"))
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    tmp = tmp_path_factory.mktemp("g0c")
    calls = []
    real = bench.hop_items

    def spy(st, ents, scope, as_of, exclude, k, hops=2):
        got = real(st, ents, scope, as_of, exclude, k, hops)
        calls.append({"roots": [e["id"] for e in ents], "scope": scope, "as_of": as_of, "exclude": exclude, "k": k,
                      "hops": hops, "want": got})
        return got
    with bench.store_env(tmp):
        gold2 = bench.load_gold(bench.GOLD2)
        ctx = bench.build_v2(tmp / "v2", bench.load_gold(), gold2, scale=False)
        ctx["gold_sha256"] = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()       # as run_v2 sets it
        try:
            bench.replay_fixture(ctx, bench.EXTRACT, True)
            ctx["ready"] = bench.ready_set()
            if "S4" in ctx["ready"]:
                bench.topic_step(ctx, bench.TOPICS, True)
            C = bench.VariantC()
            bench.hop_items = spy
            top = int(gold2.get("top", 6))
            try:
                for row in gold2["rows"]:
                    if row["needs"] in ctx["ready"]:
                        bench.ask(C, ctx, row, int(row.get("top") or top))
            finally:
                bench.hop_items = real
            yield {"bench": bench, "ctx": ctx, "gold2": gold2, "calls": calls}
        finally:
            ctx["store"].close()


def test_walk_equals_hop_items_on_the_g0_fixture(g0c):
    """Spec 16 S1: the product walk, called with the bench's roots, frontier and k, returns exactly hop_items' items
    on every gold v2 row of the G0 fixture (S2 swaps the bench to the walk without moving a column)."""
    st, calls = g0c["ctx"]["store"], g0c["calls"]
    assert len(calls) >= 20, len(calls)
    for c in calls:
        got, meta, _s = REL.walk(st, c["roots"], k=c["k"], hops=c["hops"], scope=c["scope"], as_of=c["as_of"],
                                 exclude=c["exclude"])
        assert got == c["want"] and len(meta) == len(got), c["roots"]
    full = [c for c in calls if c["want"]]
    assert len(full) >= 10, len(full)                                   # not a walk over empty neighbourhoods
    assert any(len(c["want"]) == c["k"] for c in calls)                 # the k cut is reached and matches
    assert any(len(c["roots"]) > 1 for c in full)                       # more than one root walked in order
    assert any(c["scope"] for c in full) and any(c["as_of"] for c in full)


def test_walk_parity_test_fails_on_another_frontier(g0c):
    """The parity above is not vacuous: a frontier of 1 instead of the bench's 6 changes some row's items."""
    st = g0c["ctx"]["store"]
    assert any(REL.walk(st, c["roots"], k=c["k"], frontier_cap=1, scope=c["scope"], as_of=c["as_of"],
                        exclude=c["exclude"])[0] != c["want"] for c in g0c["calls"])


def test_filter_text_drops_no_line_of_the_block_on_every_g0_scope(g0c):
    """Spec 16 S1: filter_text drops 0 lines of the block on every scope decide() returns on the G0 fixture (each gold
    v2 row's title and companies through the bench's scope_of, the row's question as the PM's note, at its as_of; the
    three v1 target calls have the same titles). No vectors: the shared machine's embed port plays no part."""
    bench, ctx, gold2 = g0c["bench"], g0c["ctx"], g0c["gold2"]
    st, P = ctx["store"], dict(REL.load_prep(), ms=0)
    filled = {}
    for row in gold2["rows"]:
        sc = bench.scope_of(ctx, row)
        meeting = {"title": row.get("title") or "", "start": row.get("as_of"),
                   "theirs": [{"company": c} for c in row.get("companies") or []], "agenda": []}
        b = REL.select(st, meeting=meeting, scope=sc, as_of=row.get("as_of"), user_note=row["q"], root=str(ctx["root"]),
                       prep=P, vectors=False)
        kids = REL.children(b)
        if sc:
            c = str(sc.get("client")).lower()
            filled[c] = filled.get(c, 0) + bool(kids)
        for k in kids:
            assert CS.filter_text(sc, k["text"])[1] == 0, (row["id"], k["id"])
    assert {"acme", "globex"} <= set(filled), filled        # both clients' scopes, not one
    assert all(n >= 1 for n in filled.values()) and sum(filled.values()) >= 5, filled   # blocks with items, per client


def test_the_root_rule_covers_every_root_relative_source_of_the_g0_fixture(g0c):
    """Review r7: the project root as an excluded path reaches every source a subfolder could reach. On the G0 store
    (files, _notion/ exports, live/ calls and their notes, the register, Tracker rows), every source kept by a
    root-relative uri passes _under_root, and no Tracker row or link does."""
    smap = REL.source_map(g0c["ctx"]["store"])
    link = ("/", "~", "http://", "https://", "notion:", "crm:", "google:")
    rel = [s for s in smap if not s["uri"].startswith(link) and s["kind"] != "tracker"]
    assert len({s["kind"] for s in rel}) >= 3 and any(s["uri"].startswith("live/") for s in rel)
    assert all(REL._under_root(s) for s in rel)
    assert not any(REL._under_root(s) for s in smap if s["kind"] == "tracker" or s["uri"].startswith(link[2:]))
