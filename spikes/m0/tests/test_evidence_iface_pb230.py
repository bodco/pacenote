"""PB-122 graph-T7 (SX3 5.6, PB-56 8.1): the evidence store behind an interface, SQLite unchanged.

Failing first: the module `evidence/iface.py` does not exist on the base, and `search.py` and `related.py` name the
SQLite `Store` class. After the split every open and every annotation of those two files goes through `iface`, and
the G0 small set answers the same through a proxy that shows only the interface surface as through the raw store.
Invented data only (bench/g0/fixtures)."""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from livetips_m0.evidence import related as REL
from livetips_m0.evidence import search as SE
from livetips_m0.evidence import store as S

EVIDENCE = Path(S.__file__).parent


def iface():
    from livetips_m0.evidence import iface as IF
    return IF


def test_the_interface_names_the_sqlite_store_and_refuses_unknown_kinds(tmp_path):
    IF = iface()
    assert IF.KINDS == ("sqlite",)
    st = IF.open_store("sqlite", path=str(tmp_path / "a.sqlite"), uid="p-iface")
    try:
        assert isinstance(st, S.Store) and isinstance(st, IF.EvidenceStore)
        for name in IF.SURFACE:
            assert hasattr(st, name), name
        assert st.meta("evidence_uid") == "p-iface"
    finally:
        st.close()
    ro = IF.open_store(path=str(tmp_path / "a.sqlite"), readonly=True)       # the kind defaults to sqlite
    assert ro.readonly is True
    ro.close()
    with pytest.raises(S.Refused):
        IF.open_store("postgres", path=str(tmp_path / "b.sqlite"))
    assert not (tmp_path / "b.sqlite").exists()


def test_an_object_without_the_surface_is_not_a_store():
    IF = iface()

    class Half:
        def q(self, sql, args=()):
            return []
    assert not isinstance(Half(), IF.EvidenceStore)


def test_pure_helpers_are_public_and_equal_the_store_ones():
    IF = iface()
    assert IF.fold("  Hello   WORLD ") == S._fold("  Hello   WORLD ") == "hello world"
    text = "We agreed on  the Friday   launch."
    assert IF.find_quote(text, "the friday launch") == S._find_quote(text, "the friday launch")
    assert IF.claim_nkey("s", "p", "m", "v") == S.claim_nkey("s", "p", "m", "v")


def test_call_sites_of_search_and_related_use_the_interface_only():
    for name in ("search.py", "related.py"):
        text = (EVIDENCE / name).read_text(encoding="utf-8")
        assert not re.search(r"\bS\.Store\b", text), name                    # annotations name the interface
        assert "Store.open(" not in text, name                               # opens go through iface.open_store
        assert "from . import iface as IF" in text, name


def test_apply_extraction_is_one_entry_point_of_the_interface(tmp_path):
    IF = iface()
    st = IF.open_store(path=str(tmp_path / "c.sqlite"), uid="p-apply")
    try:
        seen = []
        real = S.apply_extraction
        S.apply_extraction = lambda *a, **k: seen.append((a, k)) or {"entities": 0}
        try:
            out = IF.apply_extraction(st, 7, {"entities": []}, mark_done=False)
        finally:
            S.apply_extraction = real
        assert out == {"entities": 0} and seen[0][0][:2] == (st, 7) and seen[0][1] == {"mark_done": False}
    finally:
        st.close()


def test_iface_imports_no_store_at_the_top_and_no_posix_only_module():
    """A flag-off build loads the interface without the SQLite store, and the file stays portable (W2)."""
    code = ("import sys\n"
            "from livetips_m0.evidence import iface\n"
            "bad = [m for m in ('livetips_m0.evidence.store', 'fcntl', 'resource', 'termios', 'pwd') if m in sys.modules]\n"
            "print(bad)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                         cwd=str(EVIDENCE.parents[1]), encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout


class Proxy:
    """Shows only the interface surface of a store (what a second implementation has to give)."""

    def __init__(self, inner, allowed):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_allowed", frozenset(allowed))
        object.__setattr__(self, "touched", set())

    def __getattr__(self, name):
        if name not in self._allowed:
            raise AttributeError("outside the store interface: " + name)
        self.touched.add(name)
        return getattr(self._inner, name)


@pytest.fixture(scope="module")
def g0(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("g0run_pb230", str(Path(__file__).parents[1] / "bench" / "g0" / "run.py"))
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    tmp = tmp_path_factory.mktemp("g0iface")
    with bench.store_env(tmp):
        gold2 = bench.load_gold(bench.GOLD2)
        ctx = bench.build_v2(tmp / "v2", bench.load_gold(), gold2, scale=False)
        ctx["gold_sha256"] = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()
        try:
            bench.replay_fixture(ctx, bench.EXTRACT, True)
            ctx["ready"] = bench.ready_set()
            if "S4" in ctx["ready"]:
                bench.topic_step(ctx, bench.TOPICS, True)
            yield {"bench": bench, "ctx": ctx, "gold2": gold2}
        finally:
            ctx["store"].close()


def test_g0_sqlite_answers_are_identical_through_the_interface_proxy(g0):
    """The G0 small set, variant C, every ready row of gold v2: the same items and entities through a proxy that shows
    only the interface surface as through the raw SQLite store (what the bench does today)."""
    IF = iface()
    bench, ctx, gold2 = g0["bench"], g0["ctx"], g0["gold2"]
    raw = ctx["store"]
    top = int(gold2.get("top", 6))
    C = bench.VariantC()
    rows = [r for r in gold2["rows"] if r["needs"] in ctx["ready"]]
    assert len(rows) >= 20, len(rows)
    want = [json.dumps(bench.ask(C, ctx, r, int(r.get("top") or top)), sort_keys=True, default=str) for r in rows]
    proxy = Proxy(raw, IF.SURFACE)
    try:
        ctx["store"] = proxy
        got = [json.dumps(bench.ask(C, ctx, r, int(r.get("top") or top)), sort_keys=True, default=str) for r in rows]
    finally:
        ctx["store"] = raw
    assert got == want
    assert any(json.loads(w)["items"] for w in want)                          # not an empty comparison
    assert {"q", "one"} <= proxy.touched                                      # the reads went through the surface
    assert SE.entity_card(proxy, "no-such-entity") == SE.entity_card(raw, "no-such-entity")
    assert REL.coverage(proxy) == REL.coverage(raw)
