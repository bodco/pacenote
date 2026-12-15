"""PB-54 GraphRAG G4: project memory during the live call (docs/specs/PB-54-g4-live.md).

One group per acceptance line: HELP NOW and typed questions use the in-memory snapshot; an unexpected topic gets a
background search; no new blocking call (no SQLite, socket or model call on the request thread); behind the flag
evidence_store (off: byte-equal events, nothing of the store imported); the rules G2 11.4 and G3 7.4 hand to G4 (a
hide during the call, late client). Invented data only (tests/prep_golden.py: Northpoint, clients Acme and Globex,
US names). The p95 gate is measured on G0 (bench/g0/run.py, the g4 columns)."""
import json
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_evidence_related_pb53_s1 as T  # noqa: E402
from test_engine import _meeting_engine  # noqa: E402

from livetips_m0 import client_scope as CS  # noqa: E402
from livetips_m0.evidence import __main__ as CLI  # noqa: E402
from livetips_m0.evidence import live as LV  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import search as SE  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402
from livetips_m0.transcript import Line  # noqa: E402

STEM = "2026-11-17-1000-acme-weekly-status"
K = "2026-11-12-1400-acme-technical-sync"
TERMS = "What are the payment terms?"
ITEM13 = "Is item 13 still blocking SSO?"
FREEZE = "When does the change freeze start?"       # in the store, not in the snapshot: an unexpected topic
env = T.env
FLAG = {"features": {"evidence_store": True}}


def cli(*args) -> dict:
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        CLI.main(list(args))
    return json.loads(buf.getvalue())


@pytest.fixture
def world(env, monkeypatch):
    """The G3 fixture's store and the snapshot the G3 build writes for the Acme weekly status (sheet id sheet-1)."""
    monkeypatch.setenv("LT_EVIDENCE", "1")
    root, path = T.world(env)
    req = CS.with_scope(T.req_of(root, "codex", path, features={"evidence_store": True}))
    out = REL.for_build(req, [], None, [])
    REL.write_snapshot(out, {"id": "sheet-1", "sources": [dict(c) for c in out["children"]]}, B.base_of(req), str(root))
    monkeypatch.delenv("LT_EVIDENCE", raising=False)      # from here on the flag comes from the engine's config only
    return {"root": root, "path": path, "req": req, "scope": req["_client_scope"]}


def k_in(passages) -> bool:
    return any(K in json.dumps(p) for p in passages)


def _engine(tmp_path, seen, **cfg):
    def resp(model, user):
        seen.append(user)
        if "ROLE classify" in user:
            return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
        return json.dumps({"gist": "ok", "answered": True})
    eng, _clock = _meeting_engine(tmp_path, resp, **cfg)
    return eng


def _on(w):
    return {"features": {"evidence_store": True}, "evidence": {"store": w["path"], "stem": STEM}}


def _wait(eng, mem_too=True):
    end = time.monotonic() + 5
    while time.monotonic() < end and (any(not f.done() for f in eng.futures) or (
            mem_too and getattr(eng, "_mem_searching", 0))):
        time.sleep(0.01)


def _wait_threads(prefix="pacenote-memory"):
    end = time.monotonic() + 30          # a busy shared machine; returns as soon as the threads end
    while time.monotonic() < end and any(t.name.startswith(prefix) for t in threading.enumerate()):
        time.sleep(0.01)
    left = [t.name for t in threading.enumerate() if t.name.startswith(prefix)]
    assert not left, "background memory threads still running after 30 s: {}".format(left)


# ---------------------------------------------------------------- flag off and no snapshot: nothing changes

def test_flag_off_events_are_byte_equal_and_the_store_code_is_not_imported(world, tmp_path, monkeypatch):
    monkeypatch.delitem(sys.modules, "livetips_m0.evidence.live", raising=False)
    plain = _engine(tmp_path / "a", [])
    off = _engine(tmp_path / "b", [], evidence={"store": world["path"], "stem": STEM})     # uid sent, flag off
    for q in (TERMS, ITEM13, FREEZE):
        assert off._ask_event(q) == plain._ask_event(q)
        assert off._memory_block(q) == "" and off._deep_snippets(q) == plain._deep_snippets(q)
    assert off._memory() is None and "livetips_m0.evidence.live" not in sys.modules


def test_flag_on_without_a_snapshot_or_a_uid_changes_no_event(world, tmp_path):
    plain = _engine(tmp_path / "a", [])
    nosnap = _engine(tmp_path / "b", [], features={"evidence_store": True},
                     evidence={"store": world["path"], "stem": "2026-11-18-0900-other-call"})
    nouid = _engine(tmp_path / "c", [], features={"evidence_store": True}, evidence={})
    for q in (TERMS, ITEM13):
        assert nosnap._ask_event(q) == plain._ask_event(q) == nouid._ask_event(q)
    assert nouid._memory() is None
    _wait_threads()


# ---------------------------------------------------------------- HELP NOW and typed questions use the snapshot

def test_a_typed_question_and_help_now_carry_the_snapshot_item(world, tmp_path):
    seen = []
    eng = _engine(tmp_path, seen, **_on(world))
    ev = eng._ask_event(TERMS)
    assert eng.MEMORY_HEAD in ev and "Payment terms are net 45." in ev and "contract-terms.md" not in ev.split(eng.MEMORY_HEAD)[0]
    eng.history.append(Line(1, "10:00:10", "them", "Other", None, "en", ITEM13))
    eng.on_request("sos")
    _wait(eng)
    sos = [u for u in seen if "HELP NOW" in u]
    assert sos and eng.MEMORY_HEAD in sos[-1] and "Item 13 blocks the SSO integration." in sos[-1]
    timing = [json.loads(x) for x in (tmp_path / "o" / "demo-call.app.timing.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(t.get("request") == "sos" and t.get("memory_items") == 1 for t in timing)   # a count, never text


def test_live_memory_uses_lt_support_dir_over_work_folder_ai_state(world, tmp_path, monkeypatch):
    """PB-155: when a work folder sets LT_AI_STATE to <work>/Tools/LiveTips/state/ai-routes.json, the live engine
    finds project memory via LT_SUPPORT_DIR (both standard LiveTips and side-by-side LiveTips-pacenote), not under
    the work folder."""
    import shutil
    src_evidence = Path(world["path"]).parent
    uid = Path(world["path"]).stem
    work_state = tmp_path / "work" / "Tools" / "LiveTips" / "state" / "ai-routes.json"
    work_state.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LT_AI_STATE", str(work_state))
    cfg = {"features": {"evidence_store": True}, "evidence": {"uid": uid, "stem": STEM}}

    # Without LT_SUPPORT_DIR, LiveMemory falls back to LT_AI_STATE's app root and misses the store in Application Support
    monkeypatch.delenv("LT_SUPPORT_DIR", raising=False)
    seen_missing = []
    eng_missing = _engine(tmp_path / "missing", seen_missing, **cfg)
    assert eng_missing._memory().store_path == tmp_path / "work" / "Tools" / "LiveTips" / "evidence" / (uid + ".sqlite")
    eng_missing.history.append(Line(1, "10:00:10", "them", "Other", None, "en", ITEM13))
    eng_missing.on_request("sos")
    _wait(eng_missing)
    sos_missing = [u for u in seen_missing if "HELP NOW" in u]
    assert sos_missing and eng_missing.MEMORY_HEAD not in sos_missing[-1]

    # With LT_SUPPORT_DIR from AppPaths.support, HELP NOW sees project memory for both standard and own builds
    for folder in ("LiveTips", "LiveTips-pacenote"):
        support = tmp_path / "Application Support" / folder
        shutil.copytree(src_evidence, support / "evidence")
        monkeypatch.setenv("LT_SUPPORT_DIR", str(support))
        seen = []
        eng = _engine(tmp_path / ("run-" + folder), seen, **cfg)
        assert eng._memory().store_path == support / "evidence" / (uid + ".sqlite")
        eng.history.append(Line(1, "10:00:10", "them", "Other", None, "en", ITEM13))
        eng.on_request("sos")
        _wait(eng)
        sos = [u for u in seen if "HELP NOW" in u]
        assert sos and eng.MEMORY_HEAD in sos[-1] and "Item 13 blocks the SSO integration." in sos[-1]
    _wait_threads()


def test_the_request_thread_opens_no_store_no_socket_and_adds_no_model_call(world, tmp_path, monkeypatch):
    seen_off, seen_on = [], []
    root = {"project_root": str(world["root"])}       # a folder to search: the question's query model call happens
    off = _engine(tmp_path / "a", seen_off, **root)
    on = _engine(tmp_path / "b", seen_on, **root, **_on(world))
    on._memory().load()                 # call start (prewarm_lookup does it in the background)
    me = threading.get_ident()
    hits = []
    real_connect, real_sock = sqlite3.connect, socket.socket.connect

    def spy_connect(*a, **k):
        hits.append(("sqlite", threading.get_ident()))
        return real_connect(*a, **k)

    def spy_sock(self, *a, **k):
        hits.append(("socket", threading.get_ident()))
        return real_sock(self, *a, **k)
    monkeypatch.setattr(sqlite3, "connect", spy_connect)
    monkeypatch.setattr(socket.socket, "connect", spy_sock)
    for q in (TERMS, ITEM13, FREEZE):
        off._ask_event(q)
        on._ask_event(q)
    _wait_threads()
    assert not [h for h in hits if h[1] == me], hits          # the store search of FREEZE ran in its own thread
    assert [h for h in hits if h[0] == "sqlite" and h[1] != me], hits     # and the spy did see that background open
    assert len(seen_on) == len(seen_off) > 0


# ---------------------------------------------------------------- an unexpected topic: the background search

def test_an_unexpected_topic_is_searched_in_the_background_and_reaches_the_deep_lookup(world, tmp_path, monkeypatch):
    calls = []
    real = SE.search

    def spy(st, q, **kw):
        calls.append({"mode": kw.get("mode"), "vec": kw.get("query_vec"), "thread": threading.get_ident(),
                      "readonly": st.readonly})
        return real(st, q, **kw)
    monkeypatch.setattr(SE, "search", spy)
    eng = _engine(tmp_path, [], **_on(world))
    eng._memory().load()
    assert eng._memory_passages(FREEZE) == []              # not in the snapshot: nothing on the request path ...
    _wait_threads()
    assert calls and all(c["mode"] == "live" and c["vec"] is None and c["readonly"] for c in calls)
    assert all(c["thread"] != threading.get_ident() for c in calls)
    got = eng._memory().cached(FREEZE)                     # ... the background result is kept for the call
    assert any("December 15" in p["text"] for p in got)
    assert eng.MEMORY_HEAD in eng._ask_event(FREEZE)       # the same question again: on the request path at once
    eng._project_snippets = lambda *a, **k: []
    assert any("December 15" in p["text"] for p in eng._deep_snippets(FREEZE))


def test_a_reload_with_nothing_changed_during_the_search_keeps_its_result(world, tmp_path, monkeypatch):
    """Fix round 2: the call start's background load landing while the first search runs (a busy Mac) dropped the
    finished result as if a hide had happened. Only a real change of the snapshot or the log drops it."""
    eng = _engine(tmp_path, [], **_on(world))
    mem = eng._memory()
    _wait_threads()
    real = SE.search

    def spy(st, q, **kw):
        res = real(st, q, **kw)
        mem.load()                      # the same snapshot loaded again while the search runs
        return res
    monkeypatch.setattr(SE, "search", spy)
    assert any("December 15" in p["text"] for p in mem.search(FREEZE))
    assert any("December 15" in p["text"] for p in mem.cached(FREEZE))


def test_a_slow_background_search_still_returns_its_items(world, monkeypatch):
    """Fix round 2: the search ran its queries to the end and then cut every item once it was past 150 ms (a busy
    Mac), so the background search of an unexpected topic came back empty. It runs off the request path: no ms cut."""
    import types
    clock = [0.0]
    monkeypatch.setattr(SE, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))   # the search's clock only
    real_q = S.Store.q

    def tick(self, *a, **k):
        clock[0] += 0.2
        return real_q(self, *a, **k)
    monkeypatch.setattr(S.Store, "q", tick)
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    mem.load()
    assert any("December 15" in p["text"] for p in mem.search(FREEZE))


def test_the_store_search_keeps_the_scope_and_never_returns_the_calls_own_files(world):
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], call_prefix=K + ".", config=FLAG)
    assert mem.search("What does Globex want for the invoice export?") == []        # another client
    assert not k_in(mem.search(ITEM13))
    other = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    assert k_in(other.search(ITEM13))


# ---------------------------------------------------------------- G2 11.4: a hide during the call

@pytest.mark.parametrize("way", ["exclude", "queued"])
def test_a_call_hidden_during_the_call_leaves_the_memory_before_the_next_request(world, way, monkeypatch):
    monkeypatch.setenv("LT_EVIDENCE", "1")          # the app's writer runs with the flag on
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    mem.load()
    assert k_in(mem.passages(ITEM13))
    assert k_in(mem.search(ITEM13)) and k_in(mem.cached(ITEM13))
    if way == "exclude":
        assert cli("exclude", "--store", world["path"], "--hidden-calls", K)["status"] == "applied"
    else:
        st = S.Store.open(path=world["path"])
        lk = st.project_lock(1.0)
        try:
            assert cli("exclude", "--store", world["path"], "--hidden-calls", K)["status"] == "queued"
        finally:
            lk.close()
            st.close()
    assert not k_in(mem.passages(ITEM13)) and not k_in(mem.cached(ITEM13))
    assert not k_in(mem.search(ITEM13))
    assert mem.passages(TERMS)                          # the rest of the call's memory stays


@pytest.mark.parametrize("writer", ["in_process", "app_process"])
def test_a_cached_background_result_never_outlives_a_hide_of_a_call_the_snapshot_does_not_hold(world, monkeypatch, writer):
    """The snapshot holds nothing of the October 20 call, so the reconcile leaves its file as it was; the hide still
    clears the cached search. app_process: the app runs `evidence exclude` as its own process, whose last connection
    checkpoints and removes the WAL, so the store file itself is part of the check."""
    monkeypatch.setenv("LT_EVIDENCE", "1")
    old = "2026-10-20-1000-acme-weekly-status"
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    mem.load()
    assert not any(old in json.dumps(i) for i in mem.doc["items"])
    assert any(old in p["uri"] for p in mem.search(FREEZE)) and mem.cached(FREEZE)
    if writer == "in_process":
        assert cli("exclude", "--store", world["path"], "--hidden-calls", old)["status"] == "applied"
    else:
        import os
        import subprocess
        r = subprocess.run([sys.executable, "-m", "livetips_m0.evidence", "exclude", "--store", world["path"],
                            "--hidden-calls", old], capture_output=True, text=True, timeout=60,
                           cwd=str(Path(__file__).parents[1]), env=dict(os.environ, LT_EVIDENCE="1"), encoding="utf-8")
        assert json.loads(r.stdout)["status"] == "applied", r.stderr
    assert not any(old in p["uri"] for p in mem.cached(FREEZE))
    assert not any(old in p["uri"] for p in mem.search(FREEZE))
    assert k_in(mem.search(ITEM13)) and k_in(mem.cached(ITEM13))     # after the hide a search still keeps its result


@pytest.mark.parametrize("reload_between", [True, False])
def test_a_hide_while_a_background_search_runs_never_puts_the_hidden_call_back(world, monkeypatch, reload_between):
    """The search has read the store, then the hide lands (and, reload_between, a request reloads the snapshot) before
    the search finishes: neither its return value (the deep lookup uses it) nor cached() may carry the hidden call."""
    monkeypatch.setenv("LT_EVIDENCE", "1")
    old = "2026-10-20-1000-acme-weekly-status"
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    mem.load()
    real = SE.search
    raw = []

    def slow(st, q, **kw):
        res = real(st, q, **kw)                          # read before the hide
        if not raw:
            raw.append(any(old in (it.get("source") or "") for it in res.get("items") or []))
            assert cli("exclude", "--store", world["path"], "--hidden-calls", old)["status"] == "applied"
            if reload_between:
                mem.passages(TERMS)                      # a HELP NOW or typed question reloads on another thread
        return res
    monkeypatch.setattr(SE, "search", slow)
    got = mem.search(FREEZE)
    monkeypatch.setattr(SE, "search", real)
    assert raw == [True]                                 # the store did return the call before the hide
    assert not any(old in p["uri"] for p in got)
    assert not any(old in p["uri"] for p in mem.cached(FREEZE))


# ---------------------------------------------------------------- G3 7.4: late client

def test_a_late_client_keeps_only_what_rests_on_the_own_client_folders(world):
    today = dict(world["scope"], others=["globex", "initech"],
                 folders=dict(world["scope"]["folders"], initech=["docs/initech"]))
    mem = LV.LiveMemory(world["path"], STEM, scope=today, config=FLAG)
    doc = mem.load()
    assert doc["late_client"] and doc["items"]
    for it in doc["items"]:
        assert all(u.startswith("docs/acme/") for u in it["quote_uris"])
    assert mem.passages(TERMS) and not mem.passages(ITEM13)
    assert not [c for c in doc["cards"] if c["id"] == "c-acme-13"]         # its name rests on the register
    same = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG).load()
    assert not same.get("late_client") and len(same["items"]) > len(doc["items"])


# ---------------------------------------------------------------- the stem, damaged files

def test_the_stem_comes_from_the_preparation_not_the_calls_file_name(world, tmp_path):
    assert LV.stem_of_brief("/p/live/x/prep-" + STEM + ".brief.md") == STEM == REL.call_stem(world["req"])
    assert LV.find_stem(world["path"], "sheet-1") == STEM and LV.find_stem(world["path"], "sheet-2") == ""
    # the call adopted the prep files under its own name (lt prep-check): found by the sheet id
    cfg = {"features": {"evidence_store": True}, "evidence": {"store": world["path"]}}
    mem = LV.LiveMemory.for_call(cfg, "/p/live/x/2026-11-17-1002-acme-weekly-status.brief.md", world["scope"],
                                 call_prefix="2026-11-17-1002-acme-weekly-status.", sheet_id="sheet-1")
    assert mem.stem == "" and mem.load() and mem.stem == STEM and mem.passages(TERMS)
    # the same sheet id on another call of the day (a sheet id names the day and a person): not this call's memory
    assert LV.find_stem(world["path"], "sheet-1", "2026-11-17-1500-globex-weekly") == ""
    assert LV.find_stem(world["path"], "sheet-1", "2026-11-17-1002-acme-weekly-status") == STEM
    prep = LV.LiveMemory.for_call(cfg, "/p/live/x/prep-" + STEM + ".brief.md", world["scope"])
    assert prep.stem == STEM
    assert LV.LiveMemory.for_call({"evidence": {"store": world["path"]}}, None, None) is None      # flag off


def test_a_real_build_gives_the_sheet_id_the_call_finds_its_snapshot_by(env):
    """The G3 build (prep_golden capture, no model) writes the sheet and the snapshot with the same non-empty id, so
    the adopted copy of the sheet leads the call to the preparation's snapshot."""
    root, path = T.world(env)
    _cap, sheet, _sizes = T.run(root, "codex", path)
    doc = json.loads((REL.snap_dir(path) / (STEM + ".evidence.json")).read_text(encoding="utf-8"))
    assert sheet["id"] and doc["sheet_id"] == sheet["id"] and doc["items"]
    assert LV.find_stem(path, sheet["id"], "2026-11-17-1002-acme-weekly-status") == STEM


def test_a_damaged_snapshot_or_a_missing_store_gives_nothing_and_never_raises(world, tmp_path):
    f = REL.snap_dir(world["path"]) / (STEM + ".evidence.json")
    f.write_text("{not json", encoding="utf-8")
    mem = LV.LiveMemory(world["path"], STEM, scope=world["scope"], config=FLAG)
    assert mem.load() is None and mem.passages(TERMS) == [] and mem.cached(TERMS) == []
    gone = LV.LiveMemory(tmp_path / "support" / "evidence" / "nope.sqlite", STEM, config=FLAG)
    assert gone.load() is None and gone.passages(TERMS) == [] and gone.search(TERMS) == []


# ---------------------------------------------------------------- G0: the g4 columns (bench/g0/run.py --g4)

def test_the_g0_bench_times_the_request_path_with_project_memory_and_finds_no_leak():
    import importlib.util
    spec = importlib.util.spec_from_file_location("g0run_pb54", str(Path(__file__).parents[1] / "bench" / "g0" / "run.py"))
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    res = bench.run("A", sets=(), g4=True)
    g = res["g4"]
    assert g["questions"] == res["totals"]["live_total"] and g["memory_questions"] >= 1 and g["leaks"] == 0
    assert g["lookup_p95_ms"] == res["totals"]["lookup_p95_ms"]          # the same samples as the A column
    assert g["with_memory_p95_ms"] >= g["lookup_p95_ms"]
    assert set(g) >= {"ratio", "memory_p95_ms", "background_p95_ms", "gate"}
    assert g["gate"] == (g["ratio"] is not None and g["ratio"] <= 1.05 and g["leaks"] == 0)   # live run: the rule
    assert "g4" not in bench.run("A", sets=())                          # opt-in: A's result is unchanged without --g4
    for v in "ABC":                                                     # the committed runs: the acceptance numbers
        c = json.loads((Path(__file__).parents[1] / "bench" / "g0" / "results" / (v + "-2026-11-27-g4.json"))
                       .read_text(encoding="utf-8"))["g4"]
        assert c["gate"] is True and c["ratio"] <= 1.05 and c["leaks"] == 0, (v, c)
