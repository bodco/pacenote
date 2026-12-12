"""PB-122 graph-T11a (PB-56 section 8, SX3 5.6; the staging proof is graph-T11b): the G0 store axis (bench/g0/g0_sx3.py): variants sqlite, server, slice and
retrieval on one gold hash, gold v3 (the team rows) over its fixture, the new metrics and the release gate.

The failing-first test of the row: no column of server, slice or retrieval regresses against sqlite. The server here is the
in-process fake of g0_sx3.py, so what these tests prove is the harness, the comparator and the gate; the real server is proven
only on staging. Invented data only (Mike, Emily, Sam; Acme, Globex)."""
import copy
import importlib.util
import json
import shutil
from pathlib import Path

import pytest
import yaml

G0 = Path(__file__).resolve().parents[1] / "bench" / "g0"


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("g0_run_sx3", G0 / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def sx3(bench):
    import g0_sx3 as mod
    return mod


@pytest.fixture(scope="module")
def result(bench, sx3):
    return sx3.run_stores(bench)


@pytest.fixture()
def team(bench, sx3):
    return sx3.load_gold3(bench)[1]


# ---------------------------------------------------------------- the failing-first test of the row

def test_no_column_regresses_against_sqlite(result, sx3):
    base = result["variants"]["sqlite"]
    for name in ("server", "slice", "retrieval"):
        assert name in result["variants"]
        assert sx3.regressions(sx3.reference(base, name), result["variants"][name], sx3.MEASURED[name]) == [], name
    assert result["gate"]["pass"], result["gate"]
    assert result["gate"]["problems"] == {}


def test_the_four_variants_share_one_gold_hash(result, bench, sx3):
    assert result["gold_v2_sha256"] == sx3.sha256_of(bench.GOLD2)
    assert result["gold_v3_sha256"] == sx3.sha256_of(sx3.GOLD3)
    assert result["stores"] == list(sx3.STORES)
    assert result["extractor_ids"]["sqlite"] and result["extractor_ids"]["sqlite"] == result["extractor_ids"]["server"]


def test_every_team_row_passes_on_server_slice_and_retrieval(result):
    for name, rows in result["team"]["rows"].items():
        assert rows, name
        assert [r["id"] for r in rows if r["status"] != "pass"] == [], name


def test_new_metrics_are_in_the_result(result):
    t = result["team"]
    assert t["quote_validity"] == 100.0
    assert all(p["equal"] for p in t["parity"])
    assert t["slice_size"]["items"] > 0 and t["slice_size"]["bytes"] > 0 and t["slice_size"]["truncated"] is False
    assert t["latency"]["slice_live_p95_ms"] is not None and t["latency"]["retrieve_prep_p95_ms"] is not None
    sl = result["variants"]["slice"]
    assert sl["live_p95_ms"] <= sl["live_budget_ms"] and sl["slice"]["items"] > 0
    assert result["variants"]["retrieval"]["selection_size"] >= 1
    assert result["slice_vs_server_v2"]["equal"] == result["slice_vs_server_v2"]["rows"] > 0
    assert {n.get("metric") for n in result["not_evaluated"]} >= {"fold_idempotency", "rebuild_equality"}


# ---------------------------------------------------------------- the gate has teeth

def test_a_worsened_column_turns_the_gate_red(result, sx3):
    for name, col, bad in (("slice", "answer_rate", 0.0), ("server", "facts_found", 0.0), ("retrieval", "retrieval_recall", 0.0),
                           ("slice", "client_leaks", 1), ("server", "excluded_leaks", 2), ("slice", "quote_validity", 50.0)):
        res = copy.deepcopy(result)
        res["variants"][name][col] = bad
        g = sx3.gate(res)
        assert not g["pass"], (name, col)
        assert any(col in p for p in g["problems"][name]), (name, col)
        res["gate"] = g
        assert sx3.exit_code(res) == 1


def test_a_column_left_none_is_not_a_pass(result, sx3):
    res = copy.deepcopy(result)
    res["variants"]["server"]["retrieval_recall"] = None
    assert not sx3.gate(res)["pass"]


def test_a_leak_in_a_team_row_turns_the_gate_red(result, sx3):
    res = copy.deepcopy(result)
    res["team"]["rows"]["slice"][1]["slice_leaks"] = ["forty thousand"]
    assert not sx3.gate(res)["checks"]["cross_owner_leaks_0"]
    assert not sx3.gate(res)["pass"]


def test_the_slice_over_its_live_budget_is_red(result, sx3):
    res = copy.deepcopy(result)
    res["variants"]["slice"]["live_p95_ms"] = res["variants"]["slice"]["live_budget_ms"] + 1
    assert not sx3.gate(res)["checks"]["live_slice_ms"]


def test_a_fake_server_is_never_release_ready(result, sx3):
    g = result["gate"]
    assert result["fake"] is True and g["fake"] is True
    assert g["release_ready"] is False
    assert set(g["unmeasured"]) == {"fold_idempotency", "rebuild_equality", "cross_client_leaks_0", "slice_equals_server"}
    assert set(g["not_evaluated"]) >= {"item 5", "item 7", "item 10"}
    assert sx3.exit_code(result) == 0
    assert sx3.exit_code(result, require=True) == 3
    live = copy.deepcopy(result)
    live["fake"] = False
    live["gate"] = sx3.gate(live)
    assert live["gate"]["release_ready"] is False            # the staging-only checks are still not measured


def test_items_not_evaluated_keep_their_checks_unmeasured(result, sx3):
    # review PB-232 r1: cross-client leaks (item 7, folder trees) and slice = server (equal by construction on the fake) are
    # not proven by this run; they are None (unmeasured), never a green True
    g = sx3.gate(copy.deepcopy(result))
    assert g["checks"]["cross_client_leaks_0"] is None
    assert g["checks"]["slice_equals_server"] is None
    assert {"cross_client_leaks_0", "slice_equals_server"} <= set(g["unmeasured"])
    assert g["pass"]


def test_a_seen_leak_or_mismatch_stays_red_while_unevaluated(result, sx3):
    res = copy.deepcopy(result)
    res["variants"]["server"]["client_leaks"] = 1
    assert sx3.gate(res)["checks"]["cross_client_leaks_0"] is False
    res = copy.deepcopy(result)
    res["team"]["parity"][0]["equal"] = False
    g = sx3.gate(res)
    assert g["checks"]["slice_equals_server"] is False and not g["pass"]


def test_release_ready_needs_every_item_evaluated(result, sx3):
    live = copy.deepcopy(result)
    live["fake"] = False
    live["staging_checks"] = {"fold_idempotency": True, "rebuild_equality": True}
    g = sx3.gate(live)
    assert g["pass"] and g["release_ready"] is False
    assert all(s in g["why"] for s in ("item 5", "item 7", "item 10"))
    live["not_evaluated"] = []
    g = sx3.gate(live)
    assert g["unmeasured"] == [] and g["release_ready"] is True


def test_retrieval_is_compared_with_sqlite_at_the_same_k(result, sx3):
    base, retr = result["variants"]["sqlite"], result["variants"]["retrieval"]
    size = result["assumptions"]["selection_size"]
    assert base["retrieval_recall_k"]["selection"] == size
    assert sx3.reference(base, "retrieval")["retrieval_recall"] == base["retrieval_recall_at_selection"]
    ref = base["retrieval_recall_at_selection"]
    assert ref is not None and retr["retrieval_recall"] >= ref
    res = copy.deepcopy(result)
    res["variants"]["retrieval"]["retrieval_recall"] = round(ref - 0.1, 1)    # still above sqlite at the live k
    assert res["variants"]["retrieval"]["retrieval_recall"] >= base["retrieval_recall"]
    g = sx3.gate(res)
    assert g["checks"]["retrieval_no_regress"] is False and "retrieval" in g["problems"]


def test_the_result_has_no_path_address_or_secret(result):
    text = json.dumps(result, default=str)
    for bad in ("C:\\", "C:/", "/Users/", "/mnt/", "G0_SERVER", "http://", "https://", "token"):
        assert bad not in text, bad


# ---------------------------------------------------------------- gold v3, its pin and its fixture

def test_gold_v2_stays_frozen_a_changed_hash_is_stale(bench, sx3, tmp_path):
    d = tmp_path / "g"
    shutil.copytree(G0, d, ignore=shutil.ignore_patterns("results", "fixtures", "__pycache__"))
    (d / "fixtures").mkdir()
    shutil.copytree(G0 / "fixtures" / "team", d / "fixtures" / "team")
    (d / "gold_v2.yaml").write_bytes((d / "gold_v2.yaml").read_bytes() + b"\n# changed\n")
    with pytest.raises(SystemExit, match="fixture stale"):
        sx3.load_gold3(bench, d / "gold_v3.yaml")


def test_the_team_fixture_refuses_a_quote_that_is_not_verbatim(team, sx3):
    broken = copy.deepcopy(team)
    broken["calls"][0]["facts"][0]["quote"] = "a sentence nobody said"
    with pytest.raises(SystemExit, match="not in line"):
        sx3.team_state(broken)


def test_gold_v3_rows_are_well_formed_and_american(bench, sx3):
    g3, team_fx, _ = sx3.load_gold3(bench)
    ids = [r["id"] for r in g3["rows"]]
    assert len(ids) == len(set(ids))
    call_ids = {c["id"] for c in team_fx["calls"]}
    for r in g3["rows"]:
        assert r["viewer"] in team_fx["members"] and r["needs"] == "team" and r["q"]
        for f in r.get("expect") or []:
            assert f["from"] in call_ids
        for o in r.get("not_from") or []:
            assert o in call_ids
    # PB-56 8.3 items 1 to 4, 6, 8, 9 have rows; 5, 7 and 10 are listed as not evaluated with a reason
    assert {r["item"] for r in g3["rows"]} == {1, 2, 3, 4, 6, 8, 9}
    assert {n["item"] for n in g3["not_evaluated"]} == {5, 7, 10} and all(n["why"] for n in g3["not_evaluated"])
    text = (G0 / "gold_v3.yaml").read_text(encoding="utf-8") + (G0 / "fixtures/team/calls.yaml").read_text(encoding="utf-8")
    assert "\u2014" not in text
    assert {c["owner"] for c in team_fx["calls"]} == {"mike", "emily"} and "sam" in team_fx["members"]


def test_adding_the_team_fixture_leaves_the_v1_fixture_hash_alone(bench):
    ref = json.loads((G0 / "results" / "A-2026-11-28-pb53s5final.json").read_text(encoding="utf-8"))["fixture_sha"]
    assert bench.tree_sha(bench.FIX, skip=bench.V2_DIRS) == ref


# ---------------------------------------------------------------- the fake server's visibility (PB-56 3.2)

def _srv(sx3, team, tmp_path):
    return sx3.FakeServer(sx3.team_state(team), str(tmp_path))


def _text(sx3, srv, who):
    return sx3.slice_text_of(srv, who).lower()


def test_private_and_owner_only_rows_never_reach_another_viewer(sx3, team, tmp_path):
    srv = _srv(sx3, team, tmp_path)
    try:
        for who in ("sam", "mike"):
            assert "forty thousand" not in _text(sx3, srv, who)
        assert "forty thousand" in _text(sx3, srv, "emily")
        for who in ("sam", "mike"):
            assert "rate card" not in _text(sx3, srv, who)
        assert "rate card" in _text(sx3, srv, "emily")
    finally:
        srv.close()


def test_a_hidden_call_leaves_the_slice_and_a_shared_fact_stays(sx3, team, tmp_path):
    srv = _srv(sx3, team, tmp_path)
    try:
        assert "second tester" in _text(sx3, srv, "sam")
        srv.event({"op": "hide", "call": "c-emily-hide"})
        t = _text(sx3, srv, "sam")
        assert "second tester" not in t and "signed off" in t
        srv.event({"op": "unhide", "call": "c-emily-hide"})
        assert "second tester" in _text(sx3, srv, "sam")
    finally:
        srv.close()


def test_a_removed_member_gets_nothing_and_a_left_member_takes_only_his_rows(sx3, team, tmp_path):
    srv = _srv(sx3, team, tmp_path)
    try:
        srv.event({"op": "remove_member", "who": "sam"})
        assert srv.slice_lines("sam") is None and srv.search("sam", "warehouse connector") is None
        srv.event({"op": "add_member", "who": "sam"})
        srv.event({"op": "leave_org", "who": "mike"})
        t = _text(sx3, srv, "sam")
        assert "december 9" not in t and "agenda is final" in t
    finally:
        srv.close()


def test_the_slice_the_server_sends_loads_and_holds_every_visible_quote_verbatim(sx3, team, tmp_path):
    srv = _srv(sx3, team, tmp_path)
    try:
        st = srv.store("sam")
        ok, n = sx3.quote_counts(st)
        assert n > 0 and ok == n
    finally:
        srv.close()


def test_the_gold_runs_in_one_pass_per_row_state(sx3):
    # every event op the gold uses is one the fake knows (a typo must stop the run, not pass silently)
    g3 = yaml.safe_load((G0 / "gold_v3.yaml").read_text(encoding="utf-8"))
    ops = {e["op"] for r in g3["rows"] for e in r["events"]}
    assert ops <= {"hide", "unhide", "remove_member", "add_member", "leave_org", "remove_project", "add_project"}


def test_the_table_reads(result, sx3):
    text = sx3.table(result)
    assert "SX3 gate: PASS" in text and "FAKE" in text and "release ready: False" in text


def test_an_unexpected_refusal_is_not_a_pass(bench, sx3):
    # a leak-only row passes on an empty answer only when the server answered; a refusal the gold did not ask for fails
    row = {"id": "x", "kind": "private", "item": 2, "viewer": "sam", "expect": [], "leak": ["forty thousand"]}
    assert sx3.judge_team(bench, row, {"items": [], "entities": []}, "")["status"] == "pass"
    assert sx3.judge_team(bench, row, None, "")["status"] == "fail"
    refusing = dict(row, refused=True)
    assert sx3.judge_team(bench, refusing, None, "")["status"] == "pass"
    assert sx3.judge_team(bench, refusing, {"items": [], "entities": []}, "")["status"] == "fail"


def test_the_cli_wires_the_gate_into_the_exit_code(bench, sx3, result, monkeypatch, capsys):
    # run.py as the tests load it (by path, not in sys.modules) must still reach the store axis
    monkeypatch.setattr(sx3, "run_stores", lambda *a, **k: result)
    assert bench.main(["--store", "all", "--no-save"]) == 0
    assert bench.main(["--store", "all", "--no-save", "--require-sx3-gate"]) == 3      # a fake is not a release pass
    worse = copy.deepcopy(result)
    worse["variants"]["slice"]["answer_rate"] = 0.0
    worse["gate"] = sx3.gate(worse)
    monkeypatch.setattr(sx3, "run_stores", lambda *a, **k: worse)
    assert bench.main(["--store", "slice", "--no-save"]) == 1
    assert "SX3 gate: FAIL" in capsys.readouterr().out


def test_without_store_the_bench_never_reaches_the_store_axis(bench, sx3, monkeypatch, capsys):
    # merged dark (breakdown 7.2 item 4): a run without --store is the old bench, the fake server is never touched
    def boom(*a, **k):
        raise AssertionError("the store axis ran without --store")
    monkeypatch.setattr(sx3, "run_stores", boom)
    assert bench.main(["--code-sha"]) == 0
    assert "SX3" not in capsys.readouterr().out


def test_the_report_names_its_code_and_its_assumptions(result):
    assert len(result["code_sha"]) == 16
    a = result["assumptions"]
    assert a["live_slice_ms"] == 150 and a["selection_size"] >= 1 and a["slice_max_items"] > 0
    assert result["commit"] is None or result["commit"]                                  # never an empty string


def test_the_commit_is_null_when_unknown_and_taken_from_the_caller_first(bench, sx3, monkeypatch):
    monkeypatch.delenv("PN_BENCH_COMMIT", raising=False)
    monkeypatch.setattr(bench, "git_head", lambda: "")
    assert sx3.commit_of(bench) is None                    # a copy of the tree with no readable git: unknown, not ""
    monkeypatch.setattr(bench, "git_head", lambda: "abc1234")
    assert sx3.commit_of(bench) == "abc1234"
    monkeypatch.setenv("PN_BENCH_COMMIT", " 5c3e21a ")
    assert sx3.commit_of(bench) == "5c3e21a"               # the caller's value wins and is trimmed


# ---------------------------------------------------------------- the row split (review PB-232 r3, blocker 1)

BREAKDOWN = Path(__file__).resolve().parents[3] / "docs" / "specs" / "PB-122-sx3-breakdown.md"


def _row(task_id: str) -> list:
    """The cells of one breakdown table row; the test fails, never skips, when the doc or the row is missing."""
    assert BREAKDOWN.is_file(), "docs/specs/PB-122-sx3-breakdown.md is missing"
    for line in BREAKDOWN.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] == task_id:
            return cells
    raise AssertionError("no breakdown row " + task_id)


def test_the_breakdown_splits_graph_t11_into_the_harness_and_the_staging_proof():
    # the row PB-232 delivers builds on the slice loader (graph-T8), not on the server search (graph-T5)
    a, b = _row("PB-122-graph-T11a"), _row("PB-122-graph-T11b")
    assert "graph-T5" not in a[-1] and "graph-T8" in a[-1]
    assert "graph-T5" in b[-1] and "graph-T11a" in b[-1]
    with pytest.raises(AssertionError):
        _row("PB-122-graph-T11")                                                      # the old single row is gone
    order = BREAKDOWN.read_text(encoding="utf-8")
    assert "T11a after T8" in order and "T11b last" in order


def test_the_report_names_its_row_and_defers_every_open_check_to_t11b(result):
    scope = result["scope"]
    assert scope["row"] == "PB-122-graph-T11a" and scope["deferred_to"] == "PB-122-graph-T11b"
    g = result["gate"]
    open_checks = sorted(set(g["unmeasured"]) | set(g["not_evaluated"]))
    assert scope["deferred"] == open_checks and open_checks                            # the fake leaves checks open
    t11b = " | ".join(_row("PB-122-graph-T11b"))
    missing = [c for c in open_checks if "`{}`".format(c) not in t11b]
    assert not missing, "open checks the T11b row does not carry: {}".format(missing)
    # what T11a proves on the fake: every measured check green, the release gate still closed
    assert g["pass"] is True and g["release_ready"] is False
