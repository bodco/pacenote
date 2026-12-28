"""PB-382: a project memory pass whose app is gone is ended (at launch and before a pass), never one of a live app or
of another data folder; every statement of a pass ends at a hold, at the wall time and when the app is gone, within
2 s; the relabel never reads the whole snippet table once per piece. Invented data only (Mike, Emily; Acme)."""
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from livetips_m0 import gentle as G
from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import orphans as O
from livetips_m0.evidence import store as S

OLD = time.time() - 30 * 86400
ENGINE = str(Path(__file__).resolve().parents[1])
TERM, KILL = signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)
# a statement that would run for minutes: only an interrupt ends it
LONG = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<4000000000) SELECT count(*) FROM c"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the process table and flock are POSIX here")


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


def limits(tmp_path, lines=None, **ep):
    cfg = dict(G.DEFAULTS, evidence_pass=dict(G.DEFAULTS["evidence_pass"], hold_check_s=0, **ep))
    return G.PassLimits(cfg, hold_path=tmp_path / "index-hold.json",
                        log=(lines.append if lines is not None else lambda _l: None))


def later(s, fn):
    t = threading.Timer(s, fn)
    t.daemon = True
    t.start()


def long_statement_ends(conn, started_at):
    """Runs LONG; the seconds from `started_at()` (when the cause appeared) to the interrupt."""
    with pytest.raises(sqlite3.OperationalError, match="interrupt"):
        conn.execute(LONG).fetchone()
    return time.monotonic() - started_at()


# ---------------------------------------------------------------- criterion 2: any statement ends within 2 s

def test_the_app_gone_ends_a_long_statement_within_2_s(env, tmp_path):
    st = S.Store.open(uid="p-1", root=str(env))
    lines, exits, parent, at = [], [], [4242], [None]
    lim = limits(tmp_path, lines)
    lim.attach(st.conn)
    lim.watch(ppid=lambda: parent[0], alive=lambda p: True, poll=0.1, grace=60, exit_fn=exits.append)

    def app_quits():
        at[0] = time.monotonic()
        parent[0] = 1                                   # launchd adopted the pass
    later(0.3, app_quits)
    assert long_statement_ends(st.conn, lambda: at[0]) < 2.0
    assert lim.cut == "parent" and lim.stop() == "parent" and exits == []
    assert any("app that started it is gone" in ln for ln in lines)
    lim.detach()
    st.conn.execute("SELECT 1").fetchone()             # detached: the connection works again


def test_a_dead_parent_counts_as_gone_where_getppid_stays_put(env, tmp_path):
    st = S.Store.open(uid="p-1", root=str(env))
    alive, at = {"app": True}, [None]
    lim = limits(tmp_path)
    lim.attach(st.conn)
    lim.watch(ppid=lambda: 4242, alive=lambda p: alive["app"], poll=0.1, grace=60, exit_fn=lambda _c: None)

    def app_dies():
        at[0] = time.monotonic()
        alive["app"] = False                            # Windows: the parent pid stays, the process is gone
    later(0.3, app_dies)
    assert long_statement_ends(st.conn, lambda: at[0]) < 2.0 and lim.cut == "parent"
    lim.detach()


def test_a_hold_ends_any_statement_also_after_a_guard_or_a_compaction(env, tmp_path):
    st = S.Store.open(uid="p-1", root=str(env))
    lim = limits(tmp_path)
    lim.attach(st.conn)
    st.progress_restore = lim.restore
    lim.watch(ppid=lambda: 4242, alive=lambda p: True, poll=0.1, grace=60, exit_fn=lambda _c: None)
    with lim.sql_guard(st.conn):                       # a PB-347 guard used to leave no handler behind
        st.conn.execute("SELECT 1").fetchone()
    st.compact(dict(IG.SOURCE_DEFAULTS))                # not needed here, but it must leave the handler as it was
    at = [None]

    def call_starts():
        at[0] = time.monotonic()
        Path(tmp_path / "index-hold.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    later(0.3, call_starts)
    assert long_statement_ends(st.conn, lambda: at[0]) < 2.0 and lim.cut == "hold" and lim.reason == "hold"
    lim.detach()


def test_the_wall_time_ends_a_single_long_statement(env, tmp_path):
    st = S.Store.open(uid="p-1", root=str(env))
    lim = limits(tmp_path, max_wall_s=0.5)
    lim.done()                                          # one unit done: the limit itself ends the statement
    t0 = time.monotonic()
    lim.attach(st.conn)
    lim.watch(ppid=lambda: 4242, alive=lambda p: True, poll=0.1, grace=60, exit_fn=lambda _c: None)
    assert long_statement_ends(st.conn, lambda: t0 + 0.5) < 2.0 and lim.cut == "budget"
    lim.detach()


def test_a_pass_with_no_unit_done_still_ends_at_twice_the_wall_time(env, tmp_path):
    st = S.Store.open(uid="p-1", root=str(env))
    lim = limits(tmp_path, max_wall_s=0.4)
    t0 = time.monotonic()
    lim.attach(st.conn)
    lim.watch(ppid=lambda: 4242, alive=lambda p: True, poll=0.1, grace=60, exit_fn=lambda _c: None)
    assert long_statement_ends(st.conn, lambda: t0 + 0.8) < 2.0 and lim.cut == "budget"
    lim.detach()


def test_a_pass_stuck_outside_sqlite_ends_its_process_after_the_grace(tmp_path):
    lim = limits(tmp_path)
    exits, parent = [], [4242]
    lim.watch(ppid=lambda: parent[0], alive=lambda p: True, poll=0.05, grace=0.3, exit_fn=exits.append)
    parent[0] = 1
    deadline = time.monotonic() + 3
    while not exits and time.monotonic() < deadline:
        time.sleep(0.05)
    assert exits == [3]
    lim.detach()


def test_the_cli_pass_ends_cleanly_when_the_app_goes_inside_a_long_statement(env, tmp_path, monkeypatch):
    put(env, "docs/plan.md", "# Plan\n\nMike sends the Acme budget to Emily.\n")
    lines, exits, parent = [], [], [4242]
    lim = limits(tmp_path, lines)
    real_watch = lim.watch
    lim.watch = lambda: real_watch(ppid=lambda: parent[0], alive=lambda p: True, poll=0.1, grace=60,
                                   exit_fn=exits.append)
    monkeypatch.setattr(CLI, "_limits", lambda: lim)

    def stuck_ingest(st, root, **kw):                   # the hours-long statement of the bug, cut by the watcher
        later(0.3, lambda: parent.__setitem__(0, 1))
        st.conn.execute(LONG).fetchone()
    monkeypatch.setattr(IG, "ingest", stuck_ingest)
    t0 = time.monotonic()
    out = CLI.cmd_ingest(CLI.parser().parse_args(["pass", "--project-uid", "p-2", "--root", str(env), "--no-embed",
                                                   "--quiet-seconds", "0"]))
    assert time.monotonic() - t0 < 5.0 and exits == []
    assert out["ok"] is True and out["status"] == "orphan"
    st = S.Store.open(uid="p-2", root=str(env), readonly=True)
    assert st.one("SELECT status FROM run WHERE kind='ingest' ORDER BY id DESC LIMIT 1")[0] == "orphan"
    assert any("end, orphan" in ln for ln in lines)
    w = S.Store.open(uid="p-2", root=str(env))
    assert w.worker_lock(0.0) and w.project_lock(0.0)   # both locks are free again


# ---------------------------------------------------------------- criterion 1: the orphans of this data folder only

def fake_world(rows, alive_pids):
    alive, sent, t = set(alive_pids), [], [0.0]

    def send(pid, sig):
        sent.append((pid, sig))
        # Windows has no SIGKILL (KILL is TERM there): the second signal to a pid is the kill
        if sig == KILL and (KILL != TERM or sent.count((pid, sig)) > 1):
            alive.discard(pid)
    return {"rows_fn": lambda: rows, "alive": lambda p: p in alive, "send": send,
            "sleep": lambda s: t.__setitem__(0, t[0] + s), "clock": lambda: t[0]}, sent, alive


def test_an_orphan_of_this_folder_gets_term_then_kill_after_10_s_and_nothing_else_is_touched(tmp_path):
    sup = str(tmp_path / "Application Support" / "Pacenote")
    cfg = sup + "/config.json"
    other = str(tmp_path / "Application Support" / "Pacenote Dev") + "/config.json"
    rows = [(501, 1, "/usr/bin/python3 -m livetips_m0.evidence pass --project-uid p-1 --root /p --config " + cfg),
            (502, 777, "/usr/bin/python3 -m livetips_m0.evidence pass --project-uid p-2 --config " + cfg),   # live app
            (503, 1, "/usr/bin/python3 -m livetips_m0.evidence pass --project-uid p-3 --config " + other),   # Dev
            (504, 1, "/usr/bin/python3 -m livetips_m0.evidence status --project-uid p-1 --config " + cfg),   # no pass
            (505, 1, "/usr/bin/python3 -m livetips_m0.evidence.backfill --project-uid p-1 --owners-json @" + sup
             + "/state/evidence-backfill-1.owners.json"),
            (9000, 1, "/usr/bin/python3 -m livetips_m0.evidence pass --config " + cfg),                      # me
            (777, 1, "/Applications/Pacenote.app/Contents/MacOS/LiveTips")]
    world, sent, alive = fake_world(rows, [501, 502, 503, 504, 505, 777, 9000])
    lines = []
    out = O.reap(support=sup, config=cfg, log=lines.append, me=(9000, 777), **world)
    assert sent == [(501, TERM), (505, TERM), (501, KILL), (505, KILL)]
    assert out["ended"] == 2 and out["killed"] == 2 and out["pids"] == [501, 505]
    assert {502, 503, 504, 777, 9000} <= alive
    assert len(lines) == 1 and "ended 2" in lines[0] and "/p" not in lines[0]


def test_an_orphan_that_ends_on_term_gets_no_kill(tmp_path):
    sup = str(tmp_path / "support")
    rows = [(601, 1, "python -m livetips_m0.evidence pass --config " + sup + "/config.json")]
    world, sent, alive = fake_world(rows, [601])
    world["send"] = lambda pid, sig: (sent.append((pid, sig)), alive.discard(pid))
    out = O.reap(support=sup, config=sup + "/config.json", me=(1, 1), **world)
    assert sent == [(601, TERM)] and out == dict(out, ended=1, killed=0)


def test_a_pid_reused_by_another_program_is_left_alone(tmp_path):
    sup = str(tmp_path / "support")
    cfg = sup + "/config.json"
    calls = [0]

    def rows_fn():
        calls[0] += 1
        cmd = "python -m livetips_m0.evidence pass --config " + cfg if calls[0] == 1 else "/usr/bin/some-editor"
        return [(701, 1, cmd)]
    world, sent, _alive = fake_world([], [701])
    world["rows_fn"] = rows_fn
    out = O.reap(support=sup, config=cfg, me=(1, 1), **world)
    assert sent == [] and out["ended"] == 0


def test_the_lock_holder_whose_app_is_dead_is_found_without_a_process_table(tmp_path):
    """Windows: no process table; the holder of this folder's worker.lock with a dead app pid is the one."""
    found = O.candidates([], "C:/Users/example/AppData/Roaming/Pacenote", "", (1, 1), alive=lambda p: p == 801,
                         owner={"pid": 801, "app": 802}, lock_is_held=True)
    assert found == [{"pid": 801, "why": "holds the lock, app gone"}]
    assert O.candidates([], "C:/x", "", (1, 1), alive=lambda p: p in (801, 802), owner={"pid": 801, "app": 802},
                        lock_is_held=True) == []                          # the app lives: never
    assert O.candidates([], "C:/x", "", (1, 1), alive=lambda p: p == 801, owner={"pid": 801, "app": 802},
                        lock_is_held=False) == []                         # nobody holds the lock: a stale file


def _holder(folder: Path, app_pid: int, cfg: str) -> subprocess.Popen:
    """A real process that holds folder/worker.lock with its owner file naming `app_pid`, then sleeps; its command
    line reads like a pass of this data folder."""
    code = ("import sys, time, json, os; sys.path.insert(0, {eng!r}); from livetips_m0 import filelock;"
            " f = open({lock!r}, 'a+'); assert filelock.try_lock(f);"
            " open({own!r}, 'w').write(json.dumps({{'pid': os.getpid(), 'app': {app}}}));"
            " print('ready', flush=True); time.sleep(120)").format(
        eng=ENGINE, lock=str(folder / "worker.lock"), own=str(folder / S.OWNER_FILE), app=app_pid)
    folder.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([sys.executable, "-c", code, "-m", "livetips_m0.evidence", "pass", "--config", cfg],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ready"
    # its parent here is this test, so it is reaped at once as launchd reaps a real orphan (no zombie left alive)
    threading.Thread(target=p.wait, daemon=True).start()
    return p


def _dead_pid() -> int:
    q = subprocess.Popen([sys.executable, "-c", "pass"])
    q.wait()
    return q.pid


@posix_only
def test_a_real_orphan_holding_the_lock_is_ended_and_a_live_apps_pass_is_not(tmp_path):
    a, b = tmp_path / "A" / "support", tmp_path / "B" / "support"
    orphan = _holder(a / "evidence", _dead_pid(), str(a / "config.json"))           # its app is gone
    live = _holder(b / "evidence", os.getpid(), str(b / "config.json"))             # its app (this test) lives
    try:
        assert O.lock_held(a / "evidence") and O.lock_held(b / "evidence")
        t0 = time.monotonic()
        out = O.reap(support=str(a), config=str(a / "config.json"))
        assert out["ended"] == 1 and out["pids"] == [orphan.pid] and out["killed"] == 0 and time.monotonic() - t0 < 5
        assert orphan.wait(timeout=5) is not None and not O.lock_held(a / "evidence")
        assert O.reap(support=str(b), config=str(b / "config.json"))["ended"] == 0
        assert live.poll() is None and O.lock_held(b / "evidence")
        # the other folder's sweep never touches this folder's pass either
        assert O.reap(support=str(a), config=str(a / "config.json"))["ended"] == 0 and live.poll() is None
    finally:
        for p in (orphan, live):
            if p.poll() is None:
                p.kill()
                p.wait()


@posix_only
def test_a_pass_finds_the_lock_taken_by_an_orphan_ends_it_and_runs(env, tmp_path, monkeypatch):
    put(env, "docs/plan.md", "# Plan\n\nMike sends the Acme budget to Emily.\n")
    sup = tmp_path / "support"
    orphan = _holder(sup / "evidence", _dead_pid(), str(sup / "config.json"))
    monkeypatch.setattr(CLI, "_limits", lambda: limits(tmp_path))
    try:
        out = CLI.cmd_ingest(CLI.parser().parse_args(["ingest", "--project-uid", "p-4", "--root", str(env), "--no-embed",
                                                       "--quiet-seconds", "0", "--config", str(sup / "config.json")]))
        assert out["status"] == "done" and out["reaped"] == 1
        assert orphan.wait(timeout=5) is not None
        assert not (sup / "evidence" / S.OWNER_FILE).exists()          # the pass dropped its own owner file
    finally:
        if orphan.poll() is None:
            orphan.kill()
            orphan.wait()


def test_the_worker_lock_records_its_owner_and_drops_it_on_release(env, tmp_path):
    st = S.Store.open(uid="p-5", root=str(env))
    wl = st.worker_lock(0.0)
    own = S.read_owner(st.path.parent)
    assert own["pid"] == os.getpid() and own["app"] == os.getppid()
    with S.held(wl):
        pass
    assert S.read_owner(st.path.parent) == {}


def test_reap_is_a_cli_command_with_one_result_line(env, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, "ps_rows", lambda: [])
    assert CLI.main(["reap", "--config", str(tmp_path / "support" / "config.json")]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["ok"] is True and out["ended"] == 0


# ---------------------------------------------------------------- criterion 4: the statement that scanned for hours

def test_relabel_never_reads_the_whole_snippet_table_once_per_piece(env, monkeypatch):
    root = env
    put(root, "docs/acme/plan.md", "# Acme plan\n\nAcme pilot starts in January.\n")
    put(root, "docs/globex/plan.md", "# Globex plan\n\nGlobex wants the invoice export by Friday.\n")
    put(root, "pacenote/answer-cards.md", "# Cards\n\nShared alpha about the rollout.\nInitech wants the rollout early.\n"
                                          "Shared beta about the rollout.\nShared gamma about the rollout.\n")
    st = S.Store.open(uid="p-6", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    with st.conn:
        st.conn.execute("UPDATE snippet SET vec=?", (b"\x00" * 16,))
    (root / "docs" / "initech").mkdir()
    seen, real = [], IG.relabel

    def traced(store, universe, added, **kw):
        store.conn.set_trace_callback(seen.append)
        try:
            return real(store, universe, added, **kw)
        finally:
            store.conn.set_trace_callback(None)
    monkeypatch.setattr(IG, "relabel", traced)
    rep = IG.ingest(st, str(root), quiet_s=0, voices={})
    assert rep.get("relabel", {}).get("split", 0) >= 1
    full = []
    for s in seen:
        if not s.lstrip().upper().startswith("SELECT"):
            continue
        for row in st.conn.execute("EXPLAIN QUERY PLAN " + s).fetchall():
            if re.match(r"SCAN (snippet|sn)( |$)", row[3]) and "INDEX" not in row[3]:
                full.append(s)
    assert full == []
    # the split pieces still take the vector of the same text of the same file
    split = st.q("SELECT sn.vec FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s ON s.id=rv.source_id"
                 " WHERE s.uri='pacenote/answer-cards.md'")
    assert split


def test_a_held_pass_stops_the_relabel_between_revisions_and_the_next_pass_finishes_it(env, tmp_path):
    root = env
    put(root, "docs/acme/plan.md", "# Acme plan\n\nAcme pilot starts in January.\n")
    put(root, "pacenote/answer-cards.md", "# Cards\n\nShared alpha about the rollout.\nInitech wants the rollout early.\n"
                                          "Shared beta about the rollout.\n")
    st = S.Store.open(uid="p-8", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    before = st.meta_json("label_universe", [])
    (root / "docs" / "initech").mkdir()
    Path(tmp_path / "index-hold.json").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    rep = IG.ingest(st, str(root), quiet_s=0, voices={}, limits=limits(tmp_path))
    assert rep["stopped"] == "hold" and rep["relabel"]["left"] >= 1 and rep["relabel"]["split"] == 0
    assert st.meta_json("label_universe", []) == before          # still old: the relabel is not done
    os.remove(tmp_path / "index-hold.json")
    rep = IG.ingest(st, str(root), quiet_s=0, voices={}, limits=limits(tmp_path))
    assert rep["relabel"]["split"] >= 1 and "initech" in st.meta_json("label_universe", [])


def test_relabel_reuses_a_vector_of_the_same_text_of_the_same_file_only(env):
    """A piece whose text an earlier revision of the same file already embedded takes that vector; the same text in
    another file is not read for it (the embedding pass fills it later)."""
    st = S.Store.open(uid="p-7", root=str(env))
    with st.conn:
        c = st.conn
        for sid, uri in ((1, "docs/a.md"), (2, "docs/b.md")):
            c.execute("INSERT INTO source(id, kind, uri, origin, first_seen) VALUES (?, 'file', ?, 'folder', '2026-12-01')",
                      (sid, uri))
        c.execute("INSERT INTO revision(id, source_id, content_hash, valid_from, observed_at, superseded_at)"
                  " VALUES (1, 1, 'h1', '2026-12-01', '2026-12-01', '2026-12-02')")
        c.execute("INSERT INTO revision(id, source_id, content_hash, valid_from, observed_at) VALUES (2, 1, 'h2',"
                  " '2026-12-02', '2026-12-02')")
        c.execute("INSERT INTO revision(id, source_id, content_hash, valid_from, observed_at) VALUES (3, 2, 'h3',"
                  " '2026-12-02', '2026-12-02')")
        loc = json.dumps({"lines": [3, 5], "chars": [0, 80]})
        text = "Shared alpha about the rollout.\nInitech wants the rollout early.\nShared beta about the rollout."
        c.execute("INSERT INTO snippet(revision_id, ord, text, locator, vec) VALUES (2, 0, ?, ?, NULL)", (text, loc))
        c.execute("INSERT INTO snippet(revision_id, ord, text, locator, vec) VALUES (1, 0, 'Initech wants the rollout"
                  " early.', ?, ?)", (loc, b"\x01" * 16))
        c.execute("INSERT INTO snippet(revision_id, ord, text, locator, vec) VALUES (3, 0, 'Shared alpha about the"
                  " rollout.', ?, ?)", (loc, b"\x02" * 16))
    rep = IG.relabel(st, {"initech"}, ["initech"])
    assert rep["split"] == 1
    vecs = {r[0]: r[1] for r in st.q("SELECT text, vec FROM snippet WHERE revision_id=2")}
    assert vecs.get("Initech wants the rollout early.") == b"\x01" * 16
    assert all(v is None for t, v in vecs.items() if t != "Initech wants the rollout early.")


def test_a_stopped_relabel_goes_on_after_the_last_finished_revision(env):
    root = env
    for i in range(4):
        put(root, f"docs/acme/note-{i}.md", f"# Note {i}\n\nShared alpha {i}.\nInitech wants part {i} early.\nShared beta {i}.\n")
    st = S.Store.open(uid="p-9", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    uni = set(st.meta_json("label_universe", [])) | {"initech"}
    units = []
    first = IG.relabel(st, uni, ["initech"], stop=lambda: len(units) >= 2, done=lambda: units.append(1))
    assert len(units) == 2 and first["left"] >= 1 and first["revisions"] == 2
    seen = []
    st.conn.set_trace_callback(seen.append)
    second = IG.relabel(st, uni, ["initech"], done=lambda: units.append(1))
    st.conn.set_trace_callback(None)
    assert second["revisions"] == 2 and second["split"] >= 2        # only the rest, none of the finished two again
    assert sum(x.startswith("SELECT * FROM snippet WHERE revision_id") for x in seen) == first["left"]
    assert "initech" in st.meta_json("label_universe", []) and not st.meta_json("relabel_at", {})


def test_other_labels_start_a_stopped_relabel_again(env):
    root = env
    for i in range(3):
        put(root, f"docs/acme/note-{i}.md", f"# Note {i}\n\nShared {i}.\nInitech wants part {i}.\nUmbra wants part {i}.\n")
    st = S.Store.open(uid="p-10", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    uni = set(st.meta_json("label_universe", []))
    n = []
    IG.relabel(st, uni | {"initech"}, ["initech"], stop=lambda: len(n) >= 1, done=lambda: n.append(1))
    rep = IG.relabel(st, uni | {"initech", "umbra"}, ["initech", "umbra"])
    assert rep["revisions"] == 3


def test_an_over_limit_file_is_shortened_before_the_relabel_reads_it(env, monkeypatch):
    """The project memory of 11 GB: exports stored whole before the limit; the relabel read one of them in one step."""
    root = env
    put(root, "docs/acme/plan.md", "# Acme plan\n\nAcme pilot starts in January.\n")
    st = S.Store.open(uid="p-11", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    (root / "docs" / "initech").mkdir()
    order, heal, rel = [], IG.heal_cut, IG.relabel
    monkeypatch.setattr(IG, "heal_cut", lambda *a, **k: (order.append("heal"), heal(*a, **k))[1])
    monkeypatch.setattr(IG, "relabel", lambda *a, **k: (order.append("relabel"), rel(*a, **k))[1])
    IG.ingest(st, str(root), quiet_s=0, voices={})
    assert order[:2] == ["heal", "relabel"]
