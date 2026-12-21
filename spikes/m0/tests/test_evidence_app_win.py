"""Windows parity B16: the app side of project memory in the core (livetips_m0.evidence.app), the rules of the Mac's
LiveTipsCore/Evidence.swift (EvidenceFlag, EvidenceUID, EvidenceLive, CallActive, EvidenceSchedule)."""
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0.evidence import app as A  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _support(tmp_path, projects=None, cfg=None):
    sup = tmp_path / "sup"
    sup.mkdir()
    (sup / "projects.json").write_text(json.dumps({"projects": projects or [
        {"name": "Northwind", "slug": "northwind", "root": str(tmp_path / "nw")},
        {"name": "Contoso", "slug": "contoso", "root": str(tmp_path / "co")}]}), encoding="utf-8")
    if cfg is not None:
        (sup / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return sup


class Engine:
    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or {"ok": True, "status": "done"}

    def __call__(self, args, env, on_line=lambda _: None, **_):
        self.calls.append((args, env))
        if args[2] == "pass":
            on_line({"progress": 0.5})
        return dict(self.answer)


def _app(sup, engine, now=T0, alive=lambda _: True, emit=None):
    return A.App(sup, sup / "state" / "ai-state.json", run=engine, now=lambda: now, alive=alive,
                 emit=emit or (lambda _: None))


def test_flag_is_on_by_default_and_the_default_is_written_once(tmp_path):
    sup = _support(tmp_path)
    cfg = A.load_config(sup)
    assert A.flag_on(cfg) and cfg["features"]["evidence_store"] is True
    assert json.loads((sup / "config.json").read_text())["features"]["evidence_store"] is True
    A.set_flag(sup, False)
    assert A.flag_on(A.load_config(sup)) is False          # an explicit false is never changed back
    assert A.apply_default({"features": {"evidence_store": False}}) is False


def test_uids_are_minted_with_the_flag_on_only_and_kept(tmp_path):
    sup = _support(tmp_path, cfg={"features": {"evidence_store": False}})
    A.registry(sup, A.flag_on(A.load_config(sup)))
    assert "evidence_uid" not in json.dumps(json.loads((sup / "projects.json").read_text()))
    reg = A.registry(sup, True)
    uids = [p["evidence_uid"] for p in reg["projects"]]
    assert len(set(uids)) == 2 and all(len(u) == 36 for u in uids)
    assert [p["evidence_uid"] for p in A.registry(sup, True)["projects"]] == uids


def test_orphans_are_store_files_no_project_carries():
    reg = {"projects": [{"evidence_uid": "a"}]}
    assert A.orphans(["/x/a.sqlite", "/x/b.sqlite", "/x/c.corrupt-1.sqlite", "/x/d.json"], reg) == ["b"]


def test_live_block_and_notes_args_name_the_project_uid(tmp_path):
    reg = {"projects": [{"slug": "nw", "root": str(tmp_path / "nw"), "evidence_uid": "u1"}]}
    b = A.live_block(True, reg, str(tmp_path / "nw") + os.sep)
    assert b == {"features": {"evidence_store": True}, "evidence": {"uid": "u1"}}
    assert A.notes_args(True, reg, str(tmp_path / "nw"))[0] == "--evidence"
    assert A.live_block(False, reg, str(tmp_path / "nw")) is None
    assert A.notes_args(True, reg, str(tmp_path / "other")) == []


def test_call_active_file_is_stale_after_six_hours_or_a_dead_pid(tmp_path):
    st = tmp_path / "state" / "ai-state.json"
    A.call_start(st, 4242, now=T0)
    assert A.call_active(st, T0 + dt.timedelta(hours=1), alive=lambda p: p == 4242)
    assert not A.call_active(st, T0 + dt.timedelta(hours=1), alive=lambda _: False)
    assert not A.call_active_path(st).exists()             # a stale file is removed
    A.call_start(st, 4242, now=T0)
    assert not A.call_active(st, T0 + dt.timedelta(hours=7), alive=lambda _: True)
    A.call_start(st, 4242, now=T0)
    A.call_end(st)
    assert not A.call_active(st, T0, alive=lambda _: True)


def test_schedule_rules_are_the_macs():
    last = T0 - dt.timedelta(minutes=30)
    run = lambda t, **k: A.should_run(t, T0, k.get("lp"), k.get("lc"), k.get("call", False), k.get("idle", False),  # noqa: E731
                                      k.get("power", True), k.get("paused", False))
    assert not run("index_now", call=True)                  # never while a call runs
    assert run("index_now", paused=True)                    # Update now works while paused
    assert not run("after_notes", paused=True) and run("after_notes")
    assert not run("folder_change", lc=T0 - dt.timedelta(minutes=5)) and run("folder_change", lc=T0 - dt.timedelta(minutes=10))
    assert not run("idle_hourly", idle=True, lp=last) and run("idle_hourly", idle=True, lp=T0 - dt.timedelta(hours=1))
    assert not run("idle_hourly", idle=True, power=False) and not run("idle_hourly") and run("idle_hourly", idle=True)


def test_busy_or_missing_engine_neither_counts_nor_clears_could_not_update():
    assert not A.counts_as_pass({"status": "busy"}) and not A.counts_as_pass({"status": A.MISSING})
    assert A.failed_after({"ok": True}, True) is False
    assert A.failed_after({"ok": False, "status": "failed"}, False) is True
    assert A.failed_after({"ok": False, "status": "busy"}, True) is True
    assert A.failed_after({"ok": False, "status": "busy"}, False) is False


def test_tick_runs_a_pass_per_project_with_the_macs_arguments_and_records_it(tmp_path):
    sup = _support(tmp_path)
    eng, seen = Engine(), []
    out = _app(sup, eng, emit=seen.append).tick("after_notes")
    assert [r["slug"] for r in out["ran"]] == ["northwind", "contoso"]
    args, env = eng.calls[0]
    assert args[:3] == ["-m", "livetips_m0.evidence", "pass"] and "--progress" in args
    assert args[args.index("--config") + 1] == str(sup / "config.json")
    assert env["LT_SUPPORT_DIR"] == str(sup) and env["LT_PROJECT_UID"] == args[args.index("--project-uid") + 1]
    assert json.loads(env["LT_EVIDENCE_LIMITS"])["mode"] == "on_demand" and "LT_EVIDENCE" not in env
    assert seen[0] == {"progress": 0.5, "slug": "northwind"}
    st = json.loads(A.state_path(sup).read_text())
    assert all(v["last_pass"] == "2026-12-21T12:00:00Z" and v["failed"] is False for v in st.values())


def test_tick_runs_nothing_while_a_call_runs_with_the_flag_off_or_for_an_excluded_project(tmp_path):
    sup = _support(tmp_path)
    eng = Engine()
    A.call_start(sup / "state" / "ai-state.json", 7, now=T0)
    assert _app(sup, eng).tick("index_now")["ran"] == [] and eng.calls == []
    A.call_end(sup / "state" / "ai-state.json")
    reg = json.loads((sup / "projects.json").read_text())
    reg["excluded"] = ["contoso"]
    (sup / "projects.json").write_text(json.dumps(reg), encoding="utf-8")
    assert [r["slug"] for r in _app(sup, eng).tick("index_now")["ran"]] == ["northwind"]
    A.set_flag(sup, False)
    assert _app(sup, eng).tick("index_now")["status"] == "off"


def test_folder_change_waits_ten_minutes_then_runs_once(tmp_path):
    sup = _support(tmp_path)
    eng = Engine()
    assert _app(sup, eng).changed(str(tmp_path / "nw"))["status"] == "noted"
    assert _app(sup, eng, now=T0 + dt.timedelta(minutes=5)).tick("folder_change")["ran"] == []
    ran = _app(sup, eng, now=T0 + dt.timedelta(minutes=11)).tick("folder_change")["ran"]
    assert [r["slug"] for r in ran] == ["northwind"]
    assert _app(sup, eng, now=T0 + dt.timedelta(minutes=30)).tick("folder_change")["ran"] == []


def test_a_failed_pass_shows_could_not_update_and_busy_keeps_it(tmp_path):
    sup = _support(tmp_path)
    _app(sup, Engine({"ok": False, "status": "failed"})).tick("index_now", slug="northwind")
    uid = next(p["evidence_uid"] for p in A.registry(sup, True)["projects"] if p["slug"] == "northwind")
    assert json.loads(A.state_path(sup).read_text())[uid]["failed"] is True
    _app(sup, Engine({"ok": False, "status": "busy"})).tick("index_now", slug="northwind")
    st = json.loads(A.state_path(sup).read_text())[uid]
    assert st["failed"] is True and st["last_pass"] == "2026-12-21T12:00:00Z"
    _app(sup, Engine()).tick("index_now", slug="northwind")
    assert json.loads(A.state_path(sup).read_text())[uid]["failed"] is False


def test_status_lists_projects_and_reads_a_store_only_when_there_is_one(tmp_path):
    sup = _support(tmp_path)
    eng = Engine({"ok": True, "sources": {"active": 3}, "claims": 9, "last_pass": "x", "applied_requests": ["r"]})
    out = _app(sup, eng).status()
    assert out["on"] and [p["slug"] for p in out["projects"]] == ["northwind", "contoso"] and eng.calls == []
    uid = out["projects"][0]["uid"]
    (sup / "evidence").mkdir(exist_ok=True)
    (sup / "evidence" / f"{uid}.sqlite").write_bytes(b"")
    (sup / "evidence" / "gone.sqlite").write_bytes(b"")
    out = _app(sup, eng).status()
    assert out["projects"][0]["store"] == {"ok": True, "sources": {"active": 3}, "claims": 9, "last_pass": "x"}
    assert out["orphans"] == ["gone"]


def test_delete_runs_the_engine_delete_and_drops_the_app_state(tmp_path):
    sup = _support(tmp_path)
    _app(sup, Engine()).tick("index_now", slug="northwind")
    uid = next(p["evidence_uid"] for p in A.registry(sup, True)["projects"] if p["slug"] == "northwind")
    eng = Engine({"ok": True, "status": "deleted"})
    assert _app(sup, eng).delete("northwind")["ok"]
    assert eng.calls[0][0][2] == "delete" and uid not in json.loads(A.state_path(sup).read_text())
    assert _app(sup, eng).delete("nobody")["ok"] is False


def test_the_real_engine_runs_from_this_module(tmp_path):
    """run_engine starts `python -m livetips_m0.evidence` from the core folder: a store-less status answers."""
    sup = _support(tmp_path)
    p = A.registry(sup, True)["projects"][0]
    out = A.run_engine(A.base_args("status", p, sup), A.engine_env(sup, sup / "state" / "ai-state.json", p["evidence_uid"]))
    assert isinstance(out, dict) and out  # the engine answered with its JSON (an error for a missing store is fine)


def test_a_preparation_gets_the_memory_keys_with_the_flag_on_and_loses_them_with_it_off(tmp_path):
    sup = _support(tmp_path)
    req = {"title": "Sync", "project": {"slug": "northwind", "root": str(tmp_path / "nw")}}
    A.apply_prep(req, sup)
    uid = req["project"]["evidence_uid"]
    assert req["features"] == {"evidence_store": True} and req["evidence"] == {"exclude_paths": [], "exclude_items": []}
    kept = dict(req, evidence={"exclude_paths": ["a.md"], "exclude_items": []})
    assert A.apply_prep(kept, sup)["evidence"]["exclude_paths"] == ["a.md"]      # the wizard's choices win
    A.set_flag(sup, False)
    A.apply_prep(req, sup)
    assert "features" not in req and "evidence" not in req and "evidence_uid" not in req["project"] and uid


def test_sheetcall_request_carries_the_memory_keys_into_the_build(tmp_path, monkeypatch):
    from livetips_m0 import sheetcall as SC
    root = tmp_path / "nw"
    root.mkdir()
    base = {"title": "Sync", "project": {"slug": "northwind", "root": str(root)}, "app_root": str(tmp_path)}
    assert "features" not in SC.request(dict(base))
    r = SC.request(dict(base, features={"evidence_store": True}, evidence={"exclude_paths": [], "exclude_items": []},
                        project=dict(base["project"], evidence_uid="u1")))
    assert r["features"] == {"evidence_store": True} and r["project"]["evidence_uid"] == "u1" and r["evidence"]


def test_live_finds_the_project_of_a_call_file(tmp_path):
    sup = _support(tmp_path)
    f = tmp_path / "nw" / "live" / "2026-12-21-sync" / "2026-12-21-sync.md"
    out = _app(sup, Engine()).live(file=str(f))
    assert out["block"]["evidence"]["uid"] and out["notes_args"][0] == "--evidence"
    assert _app(sup, Engine()).live(file=str(tmp_path / "elsewhere" / "x.md"))["block"] is None


def test_folder_change_tick_finds_files_newer_than_the_last_pass(tmp_path):
    sup = _support(tmp_path)
    nw = tmp_path / "nw"
    nw.mkdir()
    (nw / "old.md").write_text("x", encoding="utf-8")
    os.utime(nw / "old.md", (T0.timestamp() - 7200, T0.timestamp() - 7200))
    eng = Engine()
    _app(sup, eng, now=T0 - dt.timedelta(hours=1)).tick("index_now", slug="northwind")
    assert _app(sup, eng, now=T0).tick("folder_change", slug="northwind")["ran"] == []      # nothing newer
    (nw / "new.md").write_text("y", encoding="utf-8")
    os.utime(nw / "new.md", (T0.timestamp() - 1200, T0.timestamp() - 1200))
    (nw / ".work").mkdir()
    ran = _app(sup, eng, now=T0).tick("folder_change", slug="northwind")["ran"]
    assert [r["slug"] for r in ran] == ["northwind"]
