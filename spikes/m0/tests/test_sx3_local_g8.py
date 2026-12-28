"""G8 on Windows: the project's sync exclusions and the copy's pass in M3 (the Mac's ProjectStoragePage and
M3CopyService), through livetips_m0.sx3_drive with a fake worker; no network."""
import json
import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import sx3_drive as D  # noqa: E402
from livetips_m0 import sx3_local as L  # noqa: E402


class Api:
    def token(self):
        return "t"


class Worker:
    """Answers each op with the next scripted event and records the ops it ran."""

    def __init__(self, host, answers, ran):
        self.host, self._jobs, self.answers, self.ran = host, queue.Queue(), answers, ran

    def hello(self, op):
        return True

    def reader(self):
        for _ in self.host.stdin():
            pass

    def run_op(self, op):
        self.ran.append(op)
        e = dict(self.answers.pop(0)) if self.answers else {"event": "error", "code": "no_answer"}
        e["id"] = op["id"]
        self.host.write(json.dumps(e) + "\n")


def setup(tmp, mode="server_copy"):
    root = tmp / "acme"
    root.mkdir(exist_ok=True)
    (tmp / "projects.json").write_text(json.dumps({"projects": [{"slug": "acme", "name": "Acme", "root": str(root),
                                                                 "storage_mode": mode}]}), encoding="utf-8")
    return root


def step(tmp, monkeypatch, op, args=None, answers=(), conditions=None, mode="server_copy"):
    p = {"slug": "acme", "storage_mode": mode, "root": str(tmp / "acme")}
    called = []
    monkeypatch.setattr(D, "context", lambda api, data, slug: called.append(1) or (p, {}, "org", "sid"))
    monkeypatch.setattr(D, "_reload", lambda data, slug: p)
    ran = []
    r = D.step(Api(), {"op": op, "slug": "acme", "args": args or {}}, "https://api.example.test", tmp, lambda e: None,
               lambda h, d: Worker(h, list(answers), ran), conditions=conditions)
    return r, ran, called


def mirror(**kw):
    e = {"event": "mirror", "status": "done", "reason": None, "restored": [], "overwritten": [], "own_new": [],
         "own_removed": [], "failed": [], "swept": []}
    e.update(kw)
    return e


def test_the_list_starts_at_the_defaults_and_each_change_is_saved_like_the_mac(tmp_path, monkeypatch):
    root = setup(tmp_path, mode="local")
    r, ran, called = step(tmp_path, monkeypatch, "exclusions", {"action": "get"})
    assert r["ok"] and r["defaults"] is True and ".git/" in r["exclusions"]["patterns"] and not called and not ran
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "add", "pattern": "  aws-logs/ "})
    assert r["changed"] and r["exclusions"]["patterns"][-1] == "aws-logs/" and r["uncounted"] is False   # M1: nothing on the server
    for same in ("AWS-LOGS/", "aws-logs\\", "", "  ", "# a comment"):
        assert step(tmp_path, monkeypatch, "exclusions", {"action": "add", "pattern": same})[0]["changed"] is False
    (root / "exports").mkdir()
    (root / ".sx3-tmp").mkdir()
    assert step(tmp_path, monkeypatch, "exclusions", {"action": "get"})[0]["folders"] == ["exports"]
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "folder", "folder": str(root / "exports")})
    assert r["exclusions"]["patterns"][-1] == "/exports/"
    assert step(tmp_path, monkeypatch, "exclusions", {"action": "folder", "folder": "exports"})[0]["changed"] is False
    for outside in (str(root), str(tmp_path), str(tmp_path / "other" / "x"), "..", "../other"):
        assert step(tmp_path, monkeypatch, "exclusions", {"action": "folder", "folder": outside})[0]["error"] == "outside_project"
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "limit", "which": "file", "mb": None})
    assert r["exclusions"]["exclude_file_mb"] is None                      # off is kept as null
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "limit", "which": "archive", "mb": 0})
    assert r["exclusions"]["exclude_archive_mb"] == 1
    assert step(tmp_path, monkeypatch, "exclusions", {"action": "limit", "which": "x", "mb": 5})[0]["error"] == "bad_limit"
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "remove", "pattern": "aws-logs/"})
    assert "aws-logs/" not in r["exclusions"]["patterns"]
    saved = json.loads((tmp_path / "sx3" / "project-exclusions.json").read_text(encoding="utf-8"))
    assert saved["acme"]["remove_on_server"] is False and saved["acme"]["exclusions"] == r["exclusions"]
    r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "reset"})
    assert r["defaults"] is True and r["exclusions"] == L.defaults()
    assert step(tmp_path, monkeypatch, "exclusions", {"action": "drop"})[0]["error"] == "bad_action"


def test_excluding_more_on_the_server_is_applied_uncounted_and_removes_nothing_there(tmp_path, monkeypatch):
    for mode in ("server", "server_copy"):
        setup(tmp_path, mode=mode)
        (tmp_path / "sx3" / "project-exclusions.json").unlink(missing_ok=True)
        r, ran, _ = step(tmp_path, monkeypatch, "exclusions", {"action": "add", "pattern": "*.csv"}, mode=mode)
        assert r["changed"] and r["uncounted"] is True and not ran           # no worker op, so nothing leaves the server
        r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "remove", "pattern": "*.csv"}, mode=mode)
        assert r["changed"] and r["uncounted"] is False                      # excluding less needs no question
        r, *_ = step(tmp_path, monkeypatch, "exclusions", {"action": "limit", "which": "file", "mb": 100}, mode=mode)
        assert r["uncounted"] is True                                         # a lower limit excludes more


def test_a_hand_edited_or_broken_file_never_reaches_the_worker_as_it_is(tmp_path, monkeypatch):
    setup(tmp_path)
    f = tmp_path / "sx3" / "project-exclusions.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{not json", encoding="utf-8")
    assert L.exclusions(tmp_path, "acme") == L.defaults()
    f.write_text(json.dumps({"acme": {"exclusions": {"patterns": ["a/", 7], "exclude_file_mb": "big", "exclude_archive_mb": -3}}}), encoding="utf-8")
    e = L.exclusions(tmp_path, "acme")
    assert e["patterns"] == ["a/"] and e["exclude_file_mb"] == 200 and e["exclude_archive_mb"] == 50


def test_the_list_goes_with_every_worker_op_of_the_project(tmp_path, monkeypatch):
    setup(tmp_path, mode="local")
    step(tmp_path, monkeypatch, "exclusions", {"action": "add", "pattern": "secret/"}, mode="local")
    _, ran, _ = step(tmp_path, monkeypatch, "plan", {"to": "server_copy"}, answers=[{"event": "dry_run"}], mode="local")
    assert ran[0]["op"] == "start" and ran[0]["dry_run"] is True and "secret/" in ran[0]["exclusions"]["patterns"]
    _, ran, _ = step(tmp_path, monkeypatch, "mirror", {"trigger": "watcher"}, answers=[mirror()])
    assert ran[0]["op"] == "mirror_check" and "secret/" in ran[0]["exclusions"]["patterns"]


def test_a_pass_while_paused_runs_nothing_and_the_watcher_asks_again(tmp_path, monkeypatch):
    setup(tmp_path)
    for c, why in (({"call": True}, "call"), ({"on_battery": True, "percent": 12}, "battery"), ({"metered": True}, "metered")):
        r, ran, _ = step(tmp_path, monkeypatch, "mirror", {"trigger": "watcher"}, answers=[mirror()], conditions=lambda c=c: c)
        assert r["ok"] is False and r["paused"] == why and ran == []
    def broken():
        raise OSError("no power status")
    r, ran, _ = step(tmp_path, monkeypatch, "mirror", {"trigger": "watcher"}, answers=[mirror()], conditions=broken)
    assert r["ok"] is True and [o["op"] for o in ran] == ["mirror_check"]  # unreadable conditions cost "run"


def test_a_done_pass_tells_a_restore_and_lists_own_files_removed_from_the_folder(tmp_path, monkeypatch):
    setup(tmp_path)
    a = mirror(overwritten=[{"rel": "brief.md", "aside": "/x/brief.md"}, {"rel": "plan.md", "aside": ""}],
               restored=["gone.md"], own_removed=["notes/a.txt", "b.txt", "../evil", "C:/x"])
    r, ran, _ = step(tmp_path, monkeypatch, "mirror", {"trigger": "app_start"}, answers=[a, mirror()])
    assert [o["op"] for o in ran] == ["mirror_check", "mirror_sweep"]      # app start: the keep time too
    assert r["ok"] and r["copy"]["removed"] == ["b.txt", "notes/a.txt"]
    assert r["copy"]["new_notices"] == [{"file": "brief.md", "days": 30}]  # only a changed file saved aside
    r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[a])
    assert r["trigger"] == "watcher" and r["copy"]["new_notices"] == [] and len(r["copy"]["notices"]) == 1
    r, *_ = step(tmp_path, monkeypatch, "own_keep", {"rel": "b.txt"})
    assert r["removed"] == ["notes/a.txt"]
    r, *_ = step(tmp_path, monkeypatch, "notice_dismiss", {"file": "brief.md"})
    assert r["notices"] == []
    r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror(own_removed=["notes/a.txt"])])
    assert r["copy"]["removed"] == ["notes/a.txt"]                          # b.txt is back: its Keep is dropped
    r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror(own_removed=["notes/a.txt", "b.txt"])])
    assert r["copy"]["removed"] == ["b.txt", "notes/a.txt"]                 # removed again later, listed again


def test_a_busy_refused_failed_or_held_pass_changes_nothing(tmp_path, monkeypatch):
    setup(tmp_path)
    step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror(own_removed=["a.txt"])])
    for a in (mirror(status="busy", own_removed=[]), mirror(status="refused", reason="not_m3"),
              {"event": "error", "code": "server_error"}, None):
        r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[a] if a else [])
        assert r["copy"]["removed"] == ["a.txt"]
    r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[{"event": "error", "code": "offline"}])
    assert r["ok"] is False
    r, *_ = step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror(reason="own_upload_held", own_removed=[])])
    assert r["ok"] and r["copy"]["removed"] == ["a.txt"]                    # a switch to M1 is unfinished: list stays


def test_only_a_project_in_m3_runs_a_pass_and_after_a_call_the_list_updates_too(tmp_path, monkeypatch):
    setup(tmp_path, mode="server")
    r, ran, _ = step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror()], mode="server")
    assert r["skipped"] == "not_m3" and ran == []
    setup(tmp_path, mode="local")
    r, ran, called = step(tmp_path, monkeypatch, "mirror", {}, answers=[mirror()], mode="local")
    assert r["skipped"] == "local" and ran == [] and not called
    setup(tmp_path)
    r, ran, _ = step(tmp_path, monkeypatch, "after_call", {}, answers=[mirror(own_removed=["x.txt"]), {"event": "graph"}])
    assert r["copy"]["removed"] == ["x.txt"]
    r, *_ = step(tmp_path, monkeypatch, "copy")
    assert r["ok"] and r["removed"] == ["x.txt"] and r["mode"] == "server_copy"
    assert step(tmp_path, monkeypatch, "own_keep", {"rel": "../x"})[0]["removed"] == ["x.txt"]
    r = D.step(Api(), {"op": "copy", "slug": "nope", "args": {}}, "https://api.example.test", tmp_path)
    assert r["error"] == "unknown_project"
