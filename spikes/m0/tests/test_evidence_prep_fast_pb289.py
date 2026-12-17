"""PB-289: a preparation no longer waits minutes at 2% on a big project memory.

readiness() ran PRAGMA quick_check on the prep path, a scan of the whole store file (about 120 s on an 11 GB store).
The check now runs in the background pass, its time and result are kept in meta, and the prep path only reads that
record. The build says "Reading project memory" (stage "memory") while the block is selected.
Invented data only (tests/prep_golden.py: Northpoint, clients Acme and Globex, US names).

The opt-in bench (PB289_BENCH_GB=3) grows the fixture store to a few GB and times each phase of the memory step.
"""
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import prep_golden as G  # noqa: E402
from test_evidence_related_pb53_s1 import _select, env, req_of, world  # noqa: E402,F401  (env is a fixture)

from livetips_m0 import client_scope as CS  # noqa: E402
from livetips_m0.evidence import __main__ as CLI  # noqa: E402
from livetips_m0.evidence import iface as IF  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402

SCANS = ("quick_check", "integrity_check")


def _traced(monkeypatch):
    """Every statement the prep path's store connection runs."""
    seen = []
    real = REL.open_store

    def open_traced(req):
        st = real(req)
        if st is not None:
            st.conn.set_trace_callback(seen.append)
        return st
    monkeypatch.setattr(REL, "open_store", open_traced)
    return seen


def _slow_scan(monkeypatch, delay=0.6):
    """A whole-file check that takes `delay` s, as on a big store; every other statement runs as before."""
    real = S.Store.one

    def one(self, sql, *a, **k):
        if "pragma" in sql.lower() and any(x in sql.lower() for x in SCANS):
            time.sleep(delay)
        return real(self, sql, *a, **k)
    monkeypatch.setattr(S.Store, "one", one)


# ---------------------------------------------------------------- AC1, AC2: no whole-store scan on the prep path

def test_a_build_with_project_memory_runs_no_integrity_scan(env, monkeypatch):
    root, path = world(env)
    seen = _traced(monkeypatch)
    out = REL.for_build(dict(req_of(root, "codex", path), features={"evidence_store": True}), [], None, [])
    assert out["block"]["items"], out["block"]["readiness"]
    assert seen, "the trace saw the store"
    assert not [s for s in seen if "pragma" in s.lower() and any(x in s.lower() for x in SCANS)]


def test_select_returns_items_within_its_time_limit_on_a_slow_to_scan_store(env, monkeypatch):
    root, path = world(env)
    _slow_scan(monkeypatch)
    b = _select(root, path, prep=dict(REL.load_prep(), ms=400))
    assert b["items"] and not b["truncated"], (len(b["items"]), b["truncated"])
    assert b["counts"]["selection_ms"] < 400


def test_a_slow_setup_leaves_the_ranked_part_its_whole_time_limit(env, monkeypatch):
    # the bench: a cold 3 GB store spends 2.8 s of the 3 s in prepared() (a full _snip rebuild) and found 0 items
    root, path = world(env)
    real_r, real_p = REL.readiness, REL.SE.prepared
    monkeypatch.setattr(REL, "readiness", lambda *a, **k: time.sleep(0.15) or real_r(*a, **k))
    monkeypatch.setattr(REL.SE, "prepared", lambda *a, **k: time.sleep(0.3) or real_p(*a, **k))
    b = _select(root, path, prep=dict(REL.load_prep(), ms=400))
    assert b["items"] and not b["truncated"], (len(b["items"]), b["truncated"])
    c = b["counts"]
    assert c["setup_ms"] >= 450 and c["selection_ms"] >= c["setup_ms"]     # the total and the setup are both told


def test_a_failed_check_in_meta_makes_the_memory_unavailable(env):
    root, path = world(env)
    st = S.Store.open(path=path)
    REL.write_integrity(st, {"ok": False, "result": "*** in database main ***", "ms": 12, "at": S.now_utc()})
    st.close()
    b = _select(root, path)
    assert b["readiness"]["class"] == "unavailable" and "check" in b["readiness"]["reason"]
    assert not b["items"]


def test_an_unreadable_check_record_is_ignored(env):
    root, path = world(env)
    st = S.Store.open(path=path)
    with st.conn:
        st.set_meta(REL.INTEGRITY_KEY, "{not json")
    st.close()
    b = _select(root, path)
    assert b["readiness"]["class"] != "unavailable" and b["items"]


def test_a_database_error_in_readiness_is_unavailable_and_says_so(env, monkeypatch):
    root, path = world(env)
    real = S.Store.one

    def one(self, sql, *a, **k):
        if "FROM source WHERE state='active'" in sql:
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(self, sql, *a, **k)
    monkeypatch.setattr(S.Store, "one", one)
    st = S.Store.open(path=path, readonly=True)
    try:
        with pytest.raises(REL.Unavailable):
            REL.readiness(st)
    finally:
        st.close()
    b = _select(root, path)
    assert b["readiness"]["class"] == "unavailable" and not b["items"]


def test_a_database_error_after_readiness_never_fails_the_build(env, monkeypatch):
    root, path = world(env)
    monkeypatch.setattr(REL.SE, "prepared", lambda *a, **k: (_ for _ in ()).throw(sqlite3.DatabaseError("malformed")))
    out = REL.for_build(dict(req_of(root, "codex", path), features={"evidence_store": True}), [], None, [])
    assert out["block"]["readiness"]["class"] == "unavailable" and out["children"] == []


# ---------------------------------------------------------------- AC1: the check runs in the background pass

def _pass(root, monkeypatch, capsys):
    monkeypatch.setenv("LT_EVIDENCE_NO_VECTORS", "1")
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_EVIDENCE_LIMITS", raising=False)
    code = CLI.main(["pass", "--project-uid", "p-289", "--root", str(root), "--no-embed", "--no-extract",
                     "--quiet-seconds", "0"])
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]
    return code, lines[-1]


def _record(uid="p-289"):
    st = S.Store.open(path=str(S.store_path(uid)), readonly=True)
    try:
        return REL.integrity(st)
    finally:
        st.close()


def test_the_background_pass_keeps_the_check_time_and_result_in_meta(env, monkeypatch, capsys):
    root = G.make_project(env / "Northpoint")
    code, out = _pass(root, monkeypatch, capsys)
    assert code == 0 and out["ok"], out
    rec = _record()
    assert rec["ok"] is True and rec["result"] == "ok" and rec["ms"] >= 0 and rec["at"]
    assert out["integrity"] == {"ok": True, "ms": rec["ms"], "ran": True}
    assert str(env) not in json.dumps(rec)                  # no path of the user's data in the record


def test_a_fresh_check_is_not_run_again_by_the_next_pass(env, monkeypatch, capsys):
    root = G.make_project(env / "Northpoint")
    _pass(root, monkeypatch, capsys)
    first = _record()
    _code, out = _pass(root, monkeypatch, capsys)
    assert out["integrity"]["ran"] is False and _record()["at"] == first["at"]


def test_an_old_or_failed_check_runs_again(env, monkeypatch, capsys):
    root = G.make_project(env / "Northpoint")
    _pass(root, monkeypatch, capsys)
    st = S.Store.open(path=str(S.store_path("p-289")))
    REL.write_integrity(st, {"ok": True, "result": "ok", "ms": 1, "at": "2020-01-01T00:00:00Z"})
    st.close()
    _code, out = _pass(root, monkeypatch, capsys)
    assert out["integrity"]["ran"] is True and _record()["at"] != "2020-01-01T00:00:00Z"
    st = S.Store.open(path=str(S.store_path("p-289")))
    REL.write_integrity(st, {"ok": False, "result": "bad", "ms": 1, "at": S.now_utc()})
    st.close()
    _code, out = _pass(root, monkeypatch, capsys)
    assert out["integrity"]["ran"] is True and _record()["ok"] is True


def test_a_busy_store_is_never_recorded_as_damaged(env, monkeypatch, capsys):
    root = G.make_project(env / "Northpoint")
    _pass(root, monkeypatch, capsys)
    st = S.Store.open(path=str(S.store_path("p-289")))
    REL.write_integrity(st, {"ok": True, "result": "ok", "ms": 1, "at": "2020-01-01T00:00:00Z"})
    st.close()
    real = S.Store.one

    def one(self, sql, *a, **k):
        if "quick_check" in sql:
            raise sqlite3.OperationalError("database is locked")
        return real(self, sql, *a, **k)
    monkeypatch.setattr(S.Store, "one", one)
    _code, out = _pass(root, monkeypatch, capsys)
    assert out["ok"] and out["integrity"] == {"ok": False, "ran": False, "error": "OperationalError"}
    monkeypatch.setattr(S.Store, "one", real)
    assert _record()["at"] == "2020-01-01T00:00:00Z" and _record()["ok"] is True


def test_a_damaged_store_is_recorded_as_failed(env, monkeypatch):
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    real = S.Store.one

    def one(self, sql, *a, **k):
        if "quick_check" in sql:
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(self, sql, *a, **k)
    monkeypatch.setattr(S.Store, "one", one)
    try:
        rec = REL.check_integrity(st)
    finally:
        st.close()
    assert rec["ok"] is False and "DatabaseError" in rec["result"]


def test_the_check_runs_after_the_pass_locks_are_released(env, monkeypatch, capsys):
    root = G.make_project(env / "Northpoint")
    held = {"n": 0}
    real_held = S.held

    class Counting:
        def __init__(self, lock):
            self.cm = real_held(lock)

        def __enter__(self):
            held["n"] += 1
            return self.cm.__enter__()

        def __exit__(self, *e):
            held["n"] -= 1
            return self.cm.__exit__(*e)
    monkeypatch.setattr(S, "held", Counting)
    during = []
    real_check = REL.check_integrity
    monkeypatch.setattr(REL, "check_integrity", lambda st: during.append(held["n"]) or real_check(st))
    _code, out = _pass(root, monkeypatch, capsys)
    # no lock: neither the 2 s waiters on the project lock nor `meeting` (worker lock, never waits) skip for it
    assert during == [0] and out["integrity"]["ran"] is True


# ---------------------------------------------------------------- AC4: a stage of its own

def _stages(root, path, flag=True):
    lines = []
    extra = {"evidence": {"store": path}}
    if flag:
        extra["features"] = {"evidence_store": True}
    G.capture(root, "codex", req_extra=extra, emit=lambda **k: lines.append(k))
    return lines


def test_the_build_says_it_reads_project_memory_before_the_selection(env, monkeypatch):
    root, path = world(env)
    order = []
    real = REL.for_build
    monkeypatch.setattr(REL, "for_build", lambda *a, **k: order.append("for_build") or real(*a, **k))
    lines = []
    extra = {"evidence": {"store": path}, "features": {"evidence_store": True}}
    G.capture(root, "codex", req_extra=extra,
              emit=lambda **k: (lines.append(k), order.append(k.get("stage")) if k.get("stage") == "memory" else None))
    mem = [x for x in lines if x.get("stage") == "memory"]
    assert len(mem) == 1 and mem[0]["progress"] == 0.03
    assert order[:2] == ["memory", "for_build"]
    assert lines[0]["stage"] == "sources"
    progress = [x["progress"] for x in lines if "progress" in x]
    assert progress == sorted(progress)                       # the bar never goes back


def test_a_build_without_project_memory_has_no_memory_stage(env):
    root, path = world(env)
    assert not [x for x in _stages(root, path, flag=False) if x.get("stage") == "memory"]


# ---------------------------------------------------------------- AC5: the bench (opt-in, a store of a few GB)

def _grow(path, gb):
    """Copies of the fixture's sources, revisions and snippets (600 characters, a 3 KB vector, a path and a heading
    mark each) up to `gb`."""
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=OFF")
    src = con.execute("SELECT max(id) FROM source").fetchone()[0]
    rev = con.execute("SELECT max(id) FROM revision").fetchone()[0]
    sid = con.execute("SELECT max(id) FROM snippet").fetchone()[0]
    now = S.now_utc()
    text = ("Emily and Mike went through the Globex rollout checklist, the export test and the open admin list. " * 7)[:600]
    vec = os.urandom(3072)
    per_src, n = 40, 0
    while os.path.getsize(path) < gb * 2 ** 30:
        with con:
            for _ in range(250):
                src += 1
                rev += 1
                con.execute("INSERT INTO source(id, kind, uri, title, origin, first_seen) VALUES (?, 'file', ?, ?,"
                            " 'file', ?)", (src, "docs/globex/bulk-{}.md".format(src), "Bulk {}".format(src), now))
                con.execute("INSERT INTO revision(id, source_id, content_hash, valid_from, observed_at, extract_state)"
                            " VALUES (?, ?, ?, ?, ?, 'done')", (rev, src, str(src), now, now))
                ids = range(sid + 1, sid + 1 + per_src)
                sid += per_src
                con.executemany("INSERT INTO snippet(id, revision_id, ord, text, locator, said_at, vec)"
                                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(i, rev, k, text, "L{}".format(k), now, vec) for k, i in enumerate(ids)])
                con.executemany("INSERT INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?, ?, 0, ?)",
                                [(i, kind, "globex") for i in ids for kind in ("path", "heading")])
                n += per_src
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    return n


def _cold(path):
    """Drops the store's pages from the page cache (Linux), so a timing reads the disk like a first open does."""
    for p in (path, path + "-wal"):
        if os.path.exists(p) and hasattr(os, "posix_fadvise"):
            fd = os.open(p, os.O_RDONLY)
            try:
                os.fsync(fd)
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)


BENCH_FILE = Path(__file__).with_name("pb289-bench.tmp")        # or the size in this scratch file (never committed)
BENCH_GB = os.environ.get("PB289_BENCH_GB") or (BENCH_FILE.read_text().strip() if BENCH_FILE.exists() else "")


@pytest.mark.skipif(not BENCH_GB, reason="the bench runs only with PB289_BENCH_GB set")
def test_bench_a_big_store_spends_under_10_s_before_the_model(env, monkeypatch):
    gb = float(BENCH_GB)
    root, path = world(env)
    t = time.monotonic()
    rows = _grow(path, gb)
    grow_s = time.monotonic() - t
    size_gb = os.path.getsize(path) / 2 ** 30
    st = S.Store.open(path=path, readonly=True)
    scan_s = -1.0
    if not os.environ.get("PB289_BENCH_NO_SCAN") and gb <= 3:      # the old check alone: about 2 min per 3 GB cold
        _cold(path)
        t = time.monotonic()
        st.one("PRAGMA quick_check")
        scan_s = time.monotonic() - t
    _cold(path)
    t = time.monotonic()
    REL.readiness(st)
    ready_s = time.monotonic() - t
    st.close()
    phases = {}
    for mod, name in ((REL, "open_store"), (REL, "select"), (REL, "snapshot_doc"), (REL, "readiness"),
                      (REL, "source_map"), (REL.SE, "prepared"), (REL, "seeds"), (REL, "walk"), (REL.SE, "search"),
                      (REL.SE, "ask_global")):
        real = getattr(mod, name)

        def timed(*a, _real=real, _name=name, **k):
            t0 = time.monotonic()
            try:
                return _real(*a, **k)
            finally:
                phases[_name] = round(phases.get(_name, 0) + time.monotonic() - t0, 3)
        monkeypatch.setattr(mod, name, timed)
    req = CS.with_scope(dict(req_of(root, "codex", path), features={"evidence_store": True}))     # as build() does
    runs = []
    for cold in (True, False):
        phases.clear()
        if cold:
            _cold(path)
        t = time.monotonic()
        out = REL.for_build(req, [], None, [])
        b = out["block"]
        runs.append({"cold": cold, "for_build_s": round(time.monotonic() - t, 2), "phases": dict(phases),
                     "items": len(b["items"]), "truncated": b.get("truncated"),
                     "selection_ms": (b.get("counts") or {}).get("selection_ms"), "scope": bool(req.get("_client_scope"))})
    print("\nPB289 bench: store {:.2f} GB, {} snippets added in {:.0f} s; cold quick_check {:.2f} s; cold readiness"
          " {:.3f} s;\n  {}".format(size_gb, rows, grow_s, scan_s, ready_s, "\n  ".join(json.dumps(r) for r in runs)))
    assert ready_s < 1.0
    assert all(r["for_build_s"] < 10.0 and r["items"] for r in runs)
