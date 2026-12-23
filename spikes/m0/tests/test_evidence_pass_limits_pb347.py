"""PB-347: an evidence pass has a time and CPU budget, stops for a call in every phase, logs its progress, ends its run
row last, keeps its write transactions short and checkpoints its WAL. Invented data only (Mike, Emily; Acme)."""
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from livetips_m0 import gentle as G
from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import store as S
from livetips_m0.evidence import topics as T

OLD = time.time() - 30 * 86400


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def put(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (OLD, OLD))
    return p


def five_files(root):
    for n in range(5):
        put(root, "docs/plan-{}.md".format(n), "# Plan {n}\n\nMike sends the Acme budget {n} to Emily on Friday.\n".format(n=n))


def hold_on(path):
    Path(path).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")


class Clock:
    def __init__(self, step=0.0):
        self.t, self.step = 1000.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def limits(tmp_path, lines=None, clock=None, cpu=None, **ep):
    cfg = dict(G.DEFAULTS, evidence_pass=dict(G.DEFAULTS["evidence_pass"], hold_check_s=0, **ep))
    return G.PassLimits(cfg, hold_path=tmp_path / "index-hold.json", log=(lines.append if lines is not None else lambda _l: None),
                        clock=clock or time.monotonic, cpu=cpu or time.process_time)


def ingested(st):
    return st.one("SELECT count(*) FROM source WHERE kind='file' AND uri LIKE 'docs/plan-%'")[0]


class StubEmbed:
    def __init__(self, on_call=None):
        self.calls, self.on_call = 0, on_call

    def __call__(self, texts):
        self.calls += 1
        if self.on_call:
            self.on_call(self)
        return [[0.5] * 4 for _ in texts]


# ---------------------------------------------------------------- criterion 1: a hold stops every phase

def test_a_hold_stops_the_file_phase_keeps_what_is_done_and_the_next_pass_goes_on(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-1", root=str(env))
    hold = tmp_path / "index-hold.json"
    lim = limits(tmp_path)
    seen = []

    def between():
        seen.append(1)
        if len(seen) == 2:
            hold_on(hold)                    # a call starts after the second file
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, between=between, limits=lim)
    assert rep["stopped"] == "hold" and lim.reason == "hold"
    assert ingested(st) == 2
    assert st.meta("last_pass") == ""        # not every file was read: the store is not called fresh
    hold.unlink()
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=limits(tmp_path))
    assert rep["stopped"] == "" and ingested(st) == 5 and rep["new_revisions"] >= 3
    assert st.meta("last_pass")


def test_a_hold_before_the_pass_reads_no_file_and_marks_nothing_deleted(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-1", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    (env / "docs" / "plan-0.md").rename(env / "docs" / "moved-plan-0.md")       # a move the stopped pass never saw
    hold_on(tmp_path / "index-hold.json")
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=limits(tmp_path))
    assert rep["stopped"] == "hold" and rep["deleted"] == 0 and rep["new_revisions"] == 0
    assert st.one("SELECT state FROM source WHERE uri='docs/plan-0.md'")[0] == "active"


def test_a_hold_stops_the_embedding_between_chunks(env, tmp_path, monkeypatch):
    five_files(env)
    st = S.Store.open(uid="p-1", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})                                # no embedder: every vector is NULL
    missing = st.one("SELECT count(*) FROM snippet WHERE vec IS NULL")[0]
    assert missing >= 5
    monkeypatch.setattr(IG, "MISSING_CHUNK", 2)
    emb = StubEmbed(on_call=lambda e: hold_on(tmp_path / "index-hold.json"))   # a call starts during the first chunk
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, embedder=emb, limits=limits(tmp_path))
    assert emb.calls == 1 and rep["stopped"] == "hold"
    assert st.one("SELECT count(*) FROM snippet WHERE vec IS NULL")[0] == missing - 2       # the first chunk is kept


def test_a_hold_gives_up_an_embed_request_in_flight_within_a_second(monkeypatch):
    e = IG.LoopbackEmbedder(batch=0)
    monkeypatch.setattr(e, "_up", lambda: True)
    monkeypatch.setattr(e, "_post", lambda body: time.sleep(5) or {"embeddings": [[0.1]]})
    asks = []
    e.stop = lambda: asks.append(1) or len(asks) > 1                  # free at the start, held once it runs
    e.stop_poll_s = 0.05
    t0 = time.monotonic()
    assert e(["Mike asks Emily about the Acme plan"]) is None
    assert time.monotonic() - t0 < 2.0


def test_the_pacer_budget_sleep_ends_at_a_hold():
    slept = []
    p = G.Pacer(G.DEFAULTS, sleep=slept.append, load_high_fn=lambda _x: False, on_battery_fn=lambda: False)
    p.stop = lambda: len(slept) >= 3
    p._budget_sleep(30)
    assert slept == [1.0, 1.0, 1.0]                  # one second steps, over at the hold instead of 30 s


def test_a_hold_stops_detect_before_its_write():
    class Store:
        def __init__(self):
            self.conn = sqlite3.connect(":memory:")

        def q(self, *_a):
            return []

        def pending_requests(self):
            return []
    with pytest.raises(T.Stopped):
        T.detect(Store(), stop=lambda: True)


def test_the_graph_loops_ask_the_stop_check():
    n = 70
    fs = {("edge", i): {"key": "e|{}".format(i), "ends": ["e-{}".format(i), "e-{}".format(i + 1)], "client": "",
                         "rows": [{"snippet": 1}]} for i in range(n)}
    with pytest.raises(T.Stopped):
        T._graph(fs, "", T._Check(lambda: True))


def test_a_hold_interrupts_a_long_sql_statement_and_the_integrity_check(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-1", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    lim = limits(tmp_path)
    lim.sql_every = 1
    hold_on(tmp_path / "index-hold.json")
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        with lim.sql_guard(st.conn):
            st.conn.execute("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<100000000)"
                            " SELECT count(*) FROM c").fetchone()
    assert time.monotonic() - t0 < 5.0
    out = CLI.integrity_pass(st, lim)
    assert out == {"ok": True, "ran": False, "held": True}
    assert not st.meta("evidence_integrity") or json.loads(st.meta("evidence_integrity")).get("ok") is not False
    st.conn.execute("SELECT 1").fetchone()          # the guard is gone after the block


def test_the_cli_pass_under_a_hold_ends_held_and_skips_topics_and_the_check(env, tmp_path, monkeypatch):
    five_files(env)
    lines = []
    hold_on(tmp_path / "index-hold.json")
    monkeypatch.setattr(CLI, "_limits", lambda: limits(tmp_path, lines))
    called = []
    monkeypatch.setattr(CLI, "integrity_pass", lambda st, lim=None: called.append("integrity") or {"ok": True})
    monkeypatch.setattr(T, "detect", lambda *a, **k: called.append("detect") or {})
    from livetips_m0.evidence import worker as W
    monkeypatch.setattr(W, "app_settings", lambda: {"mode": "on_demand"})
    out = CLI.cmd_ingest(CLI.parser().parse_args(["pass", "--project-uid", "p-2", "--root", str(env), "--no-embed",
                                                   "--quiet-seconds", "0"]))
    assert out["ok"] is True and out["status"] == "held" and called == []
    st = S.Store.open(uid="p-2", root=str(env), readonly=True)
    assert st.one("SELECT status FROM run WHERE kind='ingest' ORDER BY id DESC LIMIT 1")[0] == "held"
    assert any("end, held" in ln for ln in lines)


# ---------------------------------------------------------------- criterion 2: wall time and CPU budget

def test_the_budget_ends_a_pass_after_one_unit_and_passes_always_move_forward(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-1", root=str(env))
    counts = []
    for _ in range(5):
        lim = limits(tmp_path, clock=Clock(step=100.0), max_wall_s=1, max_cpu_s=0)     # the wall time is spent at once
        rep = IG.ingest(st, str(env), quiet_s=0, voices={}, limits=lim)
        counts.append(ingested(st))
        if rep["stopped"] == "":
            break
        assert rep["stopped"] == "budget" and lim.units >= 1
    assert counts[:5] == [1, 2, 3, 4, 5]


def test_the_cpu_budget_counts_the_embedding_server_on_the_cpu_model_too(tmp_path):
    server = {"cpu": None}
    lim = limits(tmp_path, cpu=lambda: 10.0, max_wall_s=0, max_cpu_s=100)
    lim.server_cpu = lambda: server["cpu"]
    assert lim.cpu_s() == 0.0
    for v in (500.0, 540.0, 580.0):               # the server's cumulative cpu_s from its replies (backend cpu)
        server["cpu"] = v
        lim.cpu_s()
    assert lim.cpu_s() == 80.0 and not lim.over()
    server["cpu"] = 30.0                          # the server started again: its new count is added
    assert lim.cpu_s() == 110.0 and lim.over()
    assert lim.stop() == ""                       # no unit done yet: never a budget stop before progress
    lim.done()
    assert lim.stop() == "budget" and lim.stop() == "budget"


def test_the_embedder_of_a_pass_reports_server_cpu_to_the_limits(tmp_path, monkeypatch):
    lim = limits(tmp_path)
    e = IG.LoopbackEmbedder.gentle(limits=lim)
    e.server_cpu_s, e.server_backend = 200.0, "cpu"
    lim.cpu_s()
    e.server_cpu_s = 260.0
    assert lim.cpu_s() >= 60.0 and e.stop == lim.held and e.pacer.stop == lim.held


def test_the_cli_budget_status_and_run_row(env, tmp_path, monkeypatch):
    five_files(env)
    monkeypatch.setattr(CLI, "_limits", lambda: limits(tmp_path, clock=Clock(step=100.0), max_wall_s=1))
    out = CLI.cmd_ingest(CLI.parser().parse_args(["ingest", "--project-uid", "p-3", "--root", str(env), "--no-embed",
                                                   "--quiet-seconds", "0"]))
    assert out["ok"] is True and out["status"] == "budget" and out["report"]["stopped"] == "budget"
    st = S.Store.open(uid="p-3", root=str(env), readonly=True)
    assert st.one("SELECT status FROM run WHERE kind='ingest' ORDER BY id DESC LIMIT 1")[0] == "budget"


def test_rules_carry_the_pass_limits():
    g = G.load()
    assert g == G.DEFAULTS
    ep = g["evidence_pass"]
    assert ep["max_wall_s"] > 0 and ep["max_cpu_s"] > 0 and 0 < ep["hold_check_s"] <= 5 and ep["checkpoint_every_s"] > 0


# ---------------------------------------------------------------- criterion 3: the log lines

def test_the_log_has_a_start_progress_at_most_a_minute_and_an_end_with_the_reason(env, tmp_path, monkeypatch):
    for n in range(12):
        put(env, "docs/acme-secret-name-{}.md".format(n), "# Note {}\n\nEmily meets Mike.\n".format(n))
    lines = []
    clock = Clock(step=7.0)                       # 7 s per clock read: a progress line about every 9 reads
    monkeypatch.setattr(CLI, "_limits", lambda: limits(tmp_path, lines, clock=clock, max_wall_s=0, max_cpu_s=0))
    out = CLI.cmd_ingest(CLI.parser().parse_args(["ingest", "--project-uid", "p-4", "--root", str(env), "--no-embed",
                                                   "--quiet-seconds", "0"]))
    assert out["status"] == "done"
    assert lines[0].startswith("evidence pass: start")
    assert lines[-1].startswith("evidence pass: end, done")
    prog = [ln for ln in lines if ln.startswith("evidence pass: files")]
    assert prog and all(" of " in ln and "cpu" in ln and "budget left" in ln for ln in prog)
    assert len(prog) < 12                          # at most one a minute, not one per file
    assert not any("acme-secret-name" in ln or "docs/" in ln for ln in lines)


def test_progress_lines_are_spaced_by_log_every(tmp_path):
    lines = []
    c = Clock()
    lim = limits(tmp_path, lines, clock=c)
    for n in range(100):
        c.t += 1.0
        lim.progress("files", n, 100)
    assert len(lines) == 2                         # at 0 s and at 60 s


# ---------------------------------------------------------------- criterion 4: the run row is done last

def test_the_run_row_is_done_only_after_detect_and_the_integrity_check(env, tmp_path, monkeypatch):
    five_files(env)
    monkeypatch.setattr(CLI, "_limits", lambda: limits(tmp_path))
    from livetips_m0.evidence import worker as W
    monkeypatch.setattr(W, "app_settings", lambda: {"mode": "on_demand"})
    seen = {}
    real_detect, real_integrity = T.detect, CLI.integrity_pass

    def run_status(st):
        return st.one("SELECT status FROM run WHERE kind='ingest' ORDER BY id DESC LIMIT 1")[0]

    def detect(st, *a, **k):
        seen["detect"] = run_status(st)
        return real_detect(st, *a, **k)

    def integrity(st, lim=None):
        seen["integrity"] = run_status(st)
        return real_integrity(st, lim)
    monkeypatch.setattr(T, "detect", detect)
    monkeypatch.setattr(CLI, "integrity_pass", integrity)
    out = CLI.cmd_ingest(CLI.parser().parse_args(["pass", "--project-uid", "p-5", "--root", str(env), "--no-embed",
                                                   "--quiet-seconds", "0"]))
    assert out["status"] == "done"
    assert seen == {"detect": "running", "integrity": "running"}
    st = S.Store.open(uid="p-5", root=str(env), readonly=True)
    assert st.one("SELECT status FROM run WHERE kind='ingest' ORDER BY id DESC LIMIT 1")[0] == "done"


# ---------------------------------------------------------------- criterion 5: no "database is locked" for others

def test_store_open_of_a_current_store_does_not_write(env, tmp_path):
    st = S.Store.open(uid="p-6", root=str(env), slug="acme")
    st.close()
    path = Path(os.environ["LT_SUPPORT_DIR"]) / "evidence" / "p-6.sqlite"
    other = sqlite3.connect(str(path), timeout=0)
    other.execute("BEGIN IMMEDIATE")                # a pass in the middle of a write
    other.execute("INSERT INTO meta(key, value) VALUES ('x-pb347', '1')")
    t0 = time.monotonic()
    again = S.Store.open(uid="p-6", root=str(env), slug="acme")
    assert time.monotonic() - t0 < 2.0               # the old open waited 5 s, then "database is locked"
    assert again.meta("evidence_uid") == "p-6" and again.fts
    other.rollback()
    other.close()
    again.close()


def test_store_open_still_writes_what_is_missing(env, tmp_path):
    st = S.Store.open(uid="p-7", root=str(env))
    with st.conn:
        st.conn.execute("DELETE FROM meta WHERE key='flag_state'")
    st.close()
    st = S.Store.open(uid="p-7", root=str(env), slug="globex")
    assert st.meta("flag_state") == "on" and st.meta("slug_hint") == "globex"


def test_the_embed_request_runs_outside_the_files_write(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-8", root=str(env))
    path = st.path
    states = []

    def probe(_e):
        states.append(st.conn.in_transaction)
        c = sqlite3.connect(str(path), timeout=0)
        try:
            c.execute("BEGIN IMMEDIATE")            # another command's short write gets the lock at once
            c.rollback()
            states.append("free")
        except sqlite3.OperationalError:
            states.append("locked")
        finally:
            c.close()
    rep = IG.ingest(st, str(env), quiet_s=0, voices={}, embedder=StubEmbed(on_call=probe))
    assert rep["embed_requests"] >= 5
    assert states and set(states) == {False, "free"}
    assert st.one("SELECT count(*) FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                  " ON s.id=rv.source_id WHERE s.uri LIKE 'docs/plan-%' AND sn.vec IS NULL")[0] == 0


def test_a_hidden_source_is_still_never_embedded(env, tmp_path):
    put(env, "live/2026-11-03-acme-weekly/2026-11-03-1000-acme-weekly.notes.md", "# Notes\n\n### TL;DR\nMike agreed.\n")
    st = S.Store.open(uid="p-9", root=str(env))
    texts = []

    class Emb:
        def __call__(self, t):
            texts.extend(t)
            return [[0.5] * 4 for _ in t]
    IG.ingest(st, str(env), quiet_s=0, voices={}, embedder=Emb(), hidden_calls=["2026-11-03-1000-acme-weekly.md"])
    assert not any("Mike agreed" in t for t in texts)


# ---------------------------------------------------------------- criterion 6: the WAL is checkpointed between units

def test_the_wal_is_checkpointed_between_units(env, tmp_path):
    five_files(env)
    st = S.Store.open(uid="p-10", root=str(env))
    sql = []
    st.conn.set_trace_callback(sql.append)
    lim = limits(tmp_path, clock=Clock(step=20.0), max_wall_s=0, max_cpu_s=0, checkpoint_every_s=30)
    IG.ingest(st, str(env), quiet_s=0, voices={}, limits=lim)
    st.conn.set_trace_callback(None)
    ck = [i for i, s in enumerate(sql) if "wal_checkpoint" in s]
    assert len(ck) >= 3                              # between files and at the end, not only by SQLite's own threshold
    last_write = max(i for i, s in enumerate(sql) if "INSERT INTO revision" in s)
    assert ck[0] < last_write                        # one came before the last file was written


def test_store_open_sets_a_journal_size_limit(env):
    st = S.Store.open(uid="p-11", root=str(env))
    assert st.one("PRAGMA journal_size_limit")[0] == S.JOURNAL_SIZE_LIMIT
    assert st.checkpoint() is not None
