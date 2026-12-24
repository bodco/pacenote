"""PB-359: a table or data file is kept in project memory only up to a limit (rules/index.yaml > evidence_sources),
an existing store heals by itself in small units inside the PB-347 budget, and a mostly free store is compacted once.
Invented data only (Mike, Emily; Acme)."""
import json
import os
import sqlite3
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

import pytest

from livetips_m0 import gentle as G
from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import store as S

OLD = time.time() - 30 * 86400
HEAD = "id,name,company,amount,note"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def rules(**kw):
    return dict(IG.SOURCE_DEFAULTS, **kw)


def use_rules(monkeypatch, **kw):
    r = rules(**kw)
    monkeypatch.setattr(IG, "source_rules", lambda rules_dir=None: dict(r))
    return r


def csv_rows(start, n):
    return "".join("{i},{who},Acme,{a}.50,row {i} for the Acme budget\n".format(i=i, who="Mike" if i % 2 else "Emily", a=i % 997)
                   for i in range(start, start + n))


def put_csv(root, rel, rows, extra=""):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEAD + "\n" + csv_rows(0, rows) + extra, encoding="utf-8", newline="")
    os.utime(p, (OLD, OLD))
    return p


def limits(tmp_path, lines=None, **ep):
    cfg = dict(G.DEFAULTS, evidence_pass=dict(G.DEFAULTS["evidence_pass"], hold_check_s=0, **ep))
    return G.PassLimits(cfg, hold_path=tmp_path / "index-hold.json", log=(lines.append if lines is not None else lambda _l: None))


def stored_text(st, uri):
    return "\n".join(r[0] for r in st.q("SELECT sn.text FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                                        " ON s.id=rv.source_id WHERE s.uri=? AND rv.superseded_at IS NULL ORDER BY sn.ord", (uri,)))


def fts_ok(st):
    st.conn.execute("INSERT INTO snippet_fts(snippet_fts, rank) VALUES ('integrity-check', 1)")
    return st.q("PRAGMA foreign_key_check") == []


# ---------------------------------------------------------------- criterion 1: a data file is cut on read

def test_a_data_file_keeps_its_header_and_first_rows_and_the_source_says_it_was_cut(env, tmp_path, monkeypatch):
    use_rules(monkeypatch, data_chars=2000, prose_chars=50000)
    put_csv(env, "data/export.csv", 3000)                             # about 140 000 characters
    (env / "docs").mkdir()
    (env / "docs" / "plan.md").write_text("# Plan\n\nMike sends the Acme budget to Emily.\n" * 400, encoding="utf-8")
    st = S.Store.open(uid="p-1", root=str(env))
    lines = []
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=limits(tmp_path, lines))
    text = stored_text(st, "data/export.csv")
    assert text.startswith(HEAD + "\n0,Emily,Acme")                 # the header and the first rows
    assert len(text) <= 2000 and text.endswith("budget")            # cut at a line end, whole rows
    src = st.one("SELECT state, state_reason FROM source WHERE uri='data/export.csv'")
    assert src["state"] == "active" and src["state_reason"].startswith("cut: first ")
    assert st.one("SELECT chars FROM revision WHERE source_id=(SELECT id FROM source WHERE uri='data/export.csv')")[0] <= 2000
    # prose has its own, higher limit; the plan is under it and is whole
    assert st.one("SELECT state_reason FROM source WHERE uri='docs/plan.md'")[0] is None
    assert rep["cut"] == 1 and rep["cut_kept"] <= 2000 and rep["cut_bytes"] > 100000
    # criterion 5: evidence.log counts and sizes, no file name
    cut_line = [ln for ln in lines if ln.startswith("evidence pass: cut 1 files on read")]
    assert cut_line and "bytes on disk" in cut_line[0] and "characters kept" in cut_line[0]
    assert not any("export" in ln or "data/" in ln or "plan" in ln for ln in lines)


def test_decisions_and_other_never_cut_kinds_stay_whole(env, monkeypatch):
    use_rules(monkeypatch, data_chars=500, prose_chars=500)
    p = env / "pacenote" / "decisions.md"
    p.parent.mkdir()
    p.write_text("# Decisions\n\n" + "".join("- Mike and Emily agreed on item {} of the Acme plan.\n".format(i)
                                               for i in range(200)), encoding="utf-8")
    st = S.Store.open(uid="p-2", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    assert "item 199 of the Acme plan" in stored_text(st, "pacenote/decisions.md")
    assert st.one("SELECT state_reason FROM source WHERE uri='pacenote/decisions.md'")[0] is None
    for kind in ("transcript", "notes", "brief", "sheet", "project_state", "register", "tracker"):
        assert kind not in IG.CUT_KINDS


def test_a_text_file_over_the_limit_is_never_read_whole(tmp_path, monkeypatch):
    p = put_csv(tmp_path, "big.csv", 40000)                          # about 2 MB
    reads = []
    real_open = open

    class Spy:
        def __init__(self, f):
            self.f = f

        def read(self, n=-1):
            reads.append(n)
            return self.f.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

    monkeypatch.setattr("builtins.open", lambda *a, **k: Spy(real_open(*a, **k)) if str(a[0]) == str(p) else real_open(*a, **k))
    text, cut = IG.read_capped(str(p), "file", rules(data_chars=5000))
    assert reads == [5001]                                           # at most limit + 1 characters off the disk
    assert cut == {"kept": len(text), "bytes": p.stat().st_size} and len(text) <= 5000


def test_rules_carry_the_evidence_sources_section():
    r = IG.source_rules()
    assert r["data_chars"] == 200000 and r["prose_chars"] == 2000000
    assert {".csv", ".tsv", ".json", ".jsonl", ".xlsx", ".log", ".txt"} <= set(r["data_ext"])
    assert IG.char_limit("data/a.CSV", r) == 200000 and IG.char_limit("docs/a.md", r) == 2000000


# ---------------------------------------------------------------- criterion 2: the hash and the (mtime, size) pre-check

def test_an_unchanged_cut_file_is_not_read_again_and_a_changed_one_is(env, monkeypatch):
    use_rules(monkeypatch, data_chars=2000)
    p = put_csv(env, "data/export.csv", 3000)
    st = S.Store.open(uid="p-3", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    reads = []
    real = IG.read_capped
    monkeypatch.setattr(IG, "read_capped", lambda path, kind, r: reads.append(path) or real(path, kind, r))
    rep = IG.ingest(st, str(env), quiet_s=0, voices={})
    assert reads == [] and rep["new_revisions"] == 0                 # unchanged: (mtime, size) match, not read
    with open(p, "a", encoding="utf-8", newline="") as f:            # rows added past the limit: the same kept text
        f.write(csv_rows(3000, 10))
    rep = IG.ingest(st, str(env), quiet_s=0, voices={})
    assert len(reads) == 1 and rep["touched"] == 1 and rep["new_revisions"] == 0
    p.write_text(HEAD + ",extra\n" + csv_rows(0, 3000), encoding="utf-8", newline="")     # a new header
    rep = IG.ingest(st, str(env), quiet_s=0, voices={})
    assert len(reads) == 2 and rep["new_revisions"] == 1
    assert stored_text(st, "data/export.csv").startswith(HEAD + ",extra\n")


def test_the_cut_mark_survives_a_delete_and_restore(env, monkeypatch):
    use_rules(monkeypatch, data_chars=2000)
    p = put_csv(env, "data/export.csv", 3000)
    st = S.Store.open(uid="p-4", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    keep = p.read_bytes()
    p.unlink()
    IG.ingest(st, str(env), quiet_s=0, voices={})
    assert st.one("SELECT state FROM source WHERE uri='data/export.csv'")[0] == "deleted"
    p.write_bytes(keep)
    os.utime(p, (OLD, OLD))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    src = st.one("SELECT state, state_reason FROM source WHERE uri='data/export.csv'")
    assert src["state"] == "active" and src["state_reason"].startswith("cut: ")


# ---------------------------------------------------------------- criterion 6: a 50 MB CSV

def test_a_50_mb_csv_keeps_memory_time_and_the_store_small(env, monkeypatch):
    p = env / "data" / "export.csv"
    p.parent.mkdir()
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(HEAD + "\n")
        i = 0
        while f.tell() < 50 * 1024 * 1024:
            f.write(csv_rows(i, 20000))
            i += 20000
    os.utime(p, (OLD, OLD))
    st = S.Store.open(uid="p-5", root=str(env))
    tracemalloc.start()
    t0 = time.monotonic()
    rep = IG.ingest(st, str(env), quiet_s=0, voices={})
    secs = time.monotonic() - t0
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    st.checkpoint("TRUNCATE")
    size = st.path.stat().st_size + (Path(str(st.path) + "-wal").stat().st_size if Path(str(st.path) + "-wal").exists() else 0)
    assert rep["cut"] == 1 and rep["cut_kept"] <= 200000
    assert peak < 30 * 1024 * 1024, peak                           # never the whole file in memory
    assert secs < 60, secs
    assert size < 5 * 1024 * 1024, size


# ---------------------------------------------------------------- criterion 3: an existing store heals by itself

def _store_before_the_limit(env, monkeypatch, uid):
    use_rules(monkeypatch, data_chars=10 ** 9, prose_chars=10 ** 9)
    put_csv(env, "data/export.csv", 1500, extra="9999,Emily,Acme,1.00,the Acme renewal is signed by Emily\n")
    st = S.Store.open(uid=uid, root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    rid = st.one("SELECT id FROM revision WHERE source_id=(SELECT id FROM source WHERE uri='data/export.csv')")[0]
    got = st.apply_extraction(rid, {"entities": [{"ref": "a", "name": "Acme renewal", "type": "project",
                                                  "quote": "the Acme renewal is signed by Emily"}],
                                    "claims": [{"subject": "a", "predicate": "signed_by", "value": "Emily",
                                                "quote": "the Acme renewal is signed by Emily"}]})
    assert got["claims"] == 1
    return st, rid


def test_an_old_store_is_shortened_in_units_stops_for_a_call_and_keeps_the_quoted_snippet(env, tmp_path, monkeypatch):
    st, rid = _store_before_the_limit(env, monkeypatch, "p-6")
    before = st.one("SELECT count(*) FROM snippet WHERE revision_id=?", (rid,))[0]
    assert before > 40
    quoted = st.one("SELECT snippet_id FROM evidence")[0]
    fts_before = st.one("SELECT sum(length(block)) FROM snippet_fts_data")[0]
    use_rules(monkeypatch, data_chars=3000, heal_batch=5)
    reads = []
    real = IG.read_capped
    monkeypatch.setattr(IG, "read_capped", lambda path, kind, r: reads.append(path) or real(path, kind, r))
    hold = tmp_path / "index-hold.json"
    lim = limits(tmp_path)
    real_done = lim.done

    def done(n=1):
        real_done(n)
        if lim.units == 2:
            hold.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")     # a call starts
    lim.done = done
    t0 = time.monotonic()
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=lim)
    assert time.monotonic() - t0 < 5
    assert rep["stopped"] == "hold" and rep["heal"]["snippets"] == 10 and rep["heal"]["left"] == 1
    assert st.one("SELECT count(*) FROM snippet WHERE revision_id=?", (rid,))[0] == before - 10
    hold.unlink()
    lines = []
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=limits(tmp_path, lines))
    assert rep["stopped"] == "" and rep["heal"]["files"] == 1 and rep["heal"]["left"] == 0
    assert reads == []                                                # healed in the store: the file is not read
    left = st.q("SELECT id, locator FROM snippet WHERE revision_id=? ORDER BY ord", (rid,))
    tail = [r["id"] for r in left if json.loads(r["locator"])["chars"][0] >= 3000]
    assert tail == [quoted]                                          # the snippet the claim quotes stays
    assert st.one("SELECT count(*) FROM claim")[0] == 1 and st.one("SELECT count(*) FROM evidence")[0] == 1
    assert st.one("SELECT chars FROM revision WHERE id=?", (rid,))[0] <= 3000
    assert st.one("SELECT state_reason FROM source WHERE uri='data/export.csv'")[0].startswith("cut: ")
    assert fts_ok(st)
    assert rep["heal"]["fts"] == "done" and st.meta(IG.FTS_MERGE_META) == ""
    assert st.one("SELECT sum(length(block)) FROM snippet_fts_data")[0] < fts_before / 2     # merged, not only marked
    hits = st.q("SELECT rowid FROM snippet_fts WHERE snippet_fts MATCH 'renewal'")
    assert [h[0] for h in hits] == [quoted]
    short = [ln for ln in lines if ln.startswith("evidence pass: shortened 1 stored files")]
    assert short and "snippets removed" in short[0] and not any("export" in ln for ln in lines)
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=limits(tmp_path))
    assert rep["heal"]["files"] == 0 and rep["heal"]["left"] == 0     # nothing left: no work, no new revision
    assert st.one("SELECT count(*) FROM revision")[0] == 1


def test_every_table_that_points_to_a_snippet_has_an_index_for_the_cascade(env):
    st = S.Store.open(uid="p-7", root=str(env))
    tables = [r[0] for r in st.q("SELECT name FROM sqlite_master WHERE type='table'")]
    seen = 0
    for t in tables:
        try:
            fks = st.q('PRAGMA foreign_key_list("{}")'.format(t))
        except sqlite3.Error:
            continue
        for fk in fks:
            if fk["table"] != "snippet":
                continue
            seen += 1
            col = fk["from"]
            firsts = set()
            for ix in st.q('PRAGMA index_list("{}")'.format(t)):
                cols = st.q('PRAGMA index_info("{}")'.format(ix["name"]))
                if cols:
                    firsts.add(cols[0]["name"])
            assert col in firsts, (t, col)
    assert seen >= 3                                                   # snippet_mark, alias_seen, evidence


# ---------------------------------------------------------------- criterion 4: the file gets smaller

def _mostly_free(env, uid):
    st = S.Store.open(uid=uid, root=str(env))
    with st.conn:
        st.conn.execute("CREATE TABLE IF NOT EXISTS pad(x TEXT)")
        st.conn.executemany("INSERT INTO pad VALUES (?)", [("y" * 300,) for _ in range(30000)])
    with st.conn:
        st.conn.execute("DELETE FROM pad WHERE rowid > 10000")         # two thirds of the file free
        st.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('kept_row', 'Mike')")
    st.checkpoint("TRUNCATE")
    return st


def test_a_mostly_free_store_is_compacted_once_and_keeps_its_rows(env):
    st = _mostly_free(env, "p-8")
    before = st.path.stat().st_size
    lines = []
    r = rules(compact_min_free_bytes=1024 * 1024)
    out = st.compact(r, log=lines.append)
    assert out["ran"] is True and out["bytes_after"] < before / 2
    assert st.path.stat().st_size < before / 2                         # the file on disk really is smaller
    assert st.meta("kept_row") == "Mike" and st.one("PRAGMA integrity_check")[0] == "ok"
    assert lines and lines[0].startswith("evidence store: compacted from ")
    assert st.compact(r)["why"] == "not needed"                        # once: nothing is free any more


def test_compaction_waits_for_disk_space_and_for_a_call(env):
    st = _mostly_free(env, "p-9")
    before = st.path.stat().st_size
    lines = []
    r = rules(compact_min_free_bytes=1024 * 1024)
    out = st.compact(r, log=lines.append, disk_free=lambda _p: 1024)
    assert out == dict(out, ran=False, why="disk") and len(lines) == 1 and "waits for disk space" in lines[0]
    assert st.compact(r, held=lambda: True)["why"] == "hold"
    calls = []

    def held():                                                        # a call starts during the copy
        calls.append(1)
        return len(calls) > 1
    out = st.compact(r, held=held)
    assert out["why"] == "hold" and st.path.stat().st_size >= before * 0.9
    assert st.meta("kept_row") == "Mike" and st.one("PRAGMA integrity_check")[0] == "ok"


def test_the_pass_compacts_only_after_the_healing_is_done(env, tmp_path, monkeypatch):
    lim = limits(tmp_path)
    st = _mostly_free(env, "p-10")
    use_rules(monkeypatch, compact_min_free_bytes=1024 * 1024)
    assert CLI.compact_pass(st, lim, {"heal": {"left": 2}})["ran"] is False
    assert CLI.compact_pass(st, lim, {"heal": {"left": 0, "fts": "waits"}})["ran"] is False
    lim.reason = "hold"
    assert CLI.compact_pass(st, lim, {"heal": {"left": 0}})["ran"] is False
    lim.reason = "budget"                       # the vectors still missing ended the pass: that is no reason to wait
    assert CLI.compact_pass(st, lim, {"heal": {"left": 0}})["ran"] is True


def test_a_reader_never_waits_for_the_compaction_and_the_file_shrinks_once_it_is_done(env):
    import threading
    st = _mostly_free(env, "p-12")
    before = st.path.stat().st_size
    reader = sqlite3.connect("file:{}?mode=ro".format(st.path), uri=True, timeout=30, check_same_thread=False)
    reader.execute("BEGIN")
    assert reader.execute("SELECT count(*) FROM pad").fetchone()[0] == 10000      # a read transaction stays open
    box = []
    t = threading.Thread(target=lambda: box.append(st.compact(rules(compact_min_free_bytes=1024 * 1024))))
    t.start()
    worst = 0.0
    while t.is_alive():
        t0 = time.monotonic()
        reader.execute("SELECT value FROM meta WHERE key='kept_row'").fetchone()
        worst = max(worst, time.monotonic() - t0)
        time.sleep(0.005)
    t.join()
    assert box[0]["ran"] is True and worst < 0.5, worst
    assert reader.execute("SELECT count(*) FROM pad").fetchone()[0] == 10000      # still its own snapshot
    reader.execute("COMMIT")
    reader.close()
    st.checkpoint("TRUNCATE")
    assert st.path.stat().st_size < before / 2


CRASH = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from livetips_m0.evidence import store as S, ingest as IG
st = S.Store.open(path=sys.argv[2])
n = []
def held():
    n.append(1)
    if sys.argv[3] == "during" and len(n) == 2:
        os._exit(9)                          # killed in the middle of the copy
    return False
out = st.compact(dict(IG.SOURCE_DEFAULTS, compact_min_free_bytes=1024 * 1024), held=held)
assert out["ran"], out
if sys.argv[3] == "after":
    os._exit(9)                              # killed after the commit, before any close
"""


@pytest.mark.parametrize("when", ["during", "after"])
def test_a_crash_in_the_compaction_leaves_a_working_store(env, when):
    st = _mostly_free(env, "p-11-" + when)
    path = str(st.path)
    tables = st.one("SELECT count(*) FROM sqlite_master")[0]
    st.close()
    pkg = str(Path(IG.__file__).resolve().parents[2])
    r = subprocess.run([sys.executable, "-c", CRASH, pkg, path, when], capture_output=True, text=True, timeout=120)
    assert r.returncode == 9, r.stderr
    st = S.Store.open(path=path)
    assert st.one("PRAGMA integrity_check")[0] == "ok"
    assert st.meta("kept_row") == "Mike" and st.one("SELECT count(*) FROM sqlite_master")[0] == tables
    assert st.compact(dict(IG.SOURCE_DEFAULTS, compact_min_free_bytes=1024 * 1024))["why"] in ("not needed", "")
    st.close()
