"""Windows parity G8, G9: one SX3 op per run (livetips_m0.sx3_drive), the Mac's SX3Service in the core. The worker is a
fake that speaks the worker protocol; fake HTTP only."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uuid  # noqa: E402

from livetips_m0 import projects  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402
from livetips_m0 import sx3_drive as D  # noqa: E402

U3 = str(uuid.UUID(int=int("3" * 32, 16), version=4))
U2 = str(uuid.UUID(int=int("2" * 32, 16), version=4))
U1 = str(uuid.UUID(int=int("1" * 32, 16), version=4))
SESSION = {"refresh_token": "r1", "email": "mike@example.com"}
ME = {"user": {"id": "u-me", "email": "mike@example.com"}, "default_org_id": U3, "organizations": [
    {"id": U3, "kind": "personal", "name": "Mike"},
    {"id": U2, "kind": "team", "name": "Northwind", "policy": {"allow_local_only": False}}]}
KEY = "A" * 43 + "="


class Http:
    def __init__(self):
        self.seen = []
        self.refreshes = 0

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.seen.append((method, path))
        if path == "/v1/auth/refresh":
            self.refreshes += 1
            return 200, json.dumps({"access_token": "a%d" % self.refreshes, "refresh_token": "r2", "expires_in": 900}).encode(), {}
        if path == "/v1/me":
            return 200, json.dumps(ME).encode(), {}
        if path == "/v1/projects":
            return 201, json.dumps({"id": U1}).encode(), {}
        if path.startswith("/v1/projects/") and path.endswith("/storage"):
            return 200, json.dumps({"mode": "m1"}).encode(), {}      # PB-331: no organization mode set
        return 404, b"{}", {}


class FakeWorker:
    """Speaks the worker protocol over the host's pipe; `script` maps an op to what it does."""
    seen = []

    def __init__(self, host, data):
        self.host, self._jobs, self.tokens, self.acks = host, __import__("queue").Queue(), [], []
        import threading
        self.got = threading.Event()

    def emit(self, **e):
        self.host.write(json.dumps(e) + "\n")

    def hello(self, op):
        FakeWorker.seen.append(("hello", op["token"], op["dedup_key"]))
        self.emit(event="ready", v=1)
        return True

    def reader(self):
        for raw in self.host.stdin():
            op = json.loads(raw)
            (self.tokens if op["op"] == "token" else self.acks).append(op)
            self.got.set()

    def wait(self):
        assert self.got.wait(5)
        self.got.clear()

    def run_op(self, op):
        FakeWorker.seen.append(op)
        oid = op["id"]
        if op["op"] == "start" and op.get("dry_run"):
            self.emit(event="dry_run", id=oid, project=op["project"], files=3, bytes=900, recording_bytes=600, excluded=[],
                      remove_files=2, remove_bytes=300, synced_folders=[])
        elif op["op"] == "start":
            self.emit(event="need_token")
            self.wait()
            self.emit(event="progress", id=oid, project=op["project"], files_done=1, files_total=3, bytes_done=1, bytes_total=3)
            self.emit(event="mode", project=op["project"], mode=op["target"])
            self.wait()
            ok = self.acks[-1]["ok"]
            self.emit(event="state", id=oid, project=op["project"], state="done" if ok else "failed", reason=None if ok else "mode_not_set")
            self._jobs.put({"op": "graph_backfill", "id": oid + ".graph", "project": op["project"]})
        elif op["op"] == "graph_backfill":
            self.emit(event="graph_progress", id=oid, project=op["project"], phase="backfill", calls_done=1, calls_total=2)
            self.emit(event="graph", id=oid, project=op["project"], phase="backfill", status="done", calls_done=2, calls_total=2)
        elif op["op"] == "switch_plan":
            self.emit(event="switch_plan", id=oid, project=op["project"], plan_id="p1", files=4, bytes=10, expired=0, changed=0, blockers=[])
        elif op["op"] == "switch":
            self.emit(event="mode", project=op["project"], mode=op["to"])
            self.wait()
            self.emit(event="state", id=oid, project=op["project"], state="done", reason=None, mode=op["to"])
        elif op["op"] == "mirror_check":
            self.emit(event="mirror", id=oid, project=op["project"], status="done", restored=[], own_new=["a.md"])
        elif op["op"] == "copy_upload":
            self.emit(event="copy_upload", id=oid, project=op["project"], status="done", reason=None, files=0, not_synced=0, confirmed=0, adopted=0)
        elif op["op"] == "graph_upload":
            self.emit(event="graph", id=oid, project=op["project"], phase="upload", status="ok")


def setup(tmp, **extra):
    reg = projects.Registry(tmp)
    p = reg.add("Northwind", str(tmp / "nw"))
    p.update(extra)
    reg.save()
    return p["slug"]


def run(tmp, req):
    FakeWorker.seen = []
    lines = []
    h = Http()
    out = SS.run_step(dict(req, session=SESSION, dedup_key=KEY), "https://api.example.test", "test",
                      lambda a, r: D.step(a, r, "https://api.example.test", tmp, lines.append, lambda host, d: FakeWorker(host, d)), http=h)
    return out, lines, h


def test_the_plan_of_a_move_to_the_server_is_the_dry_run_with_the_project_and_its_graph(tmp_path):
    slug = setup(tmp_path, evidence_uid="ev-1", orgProjectID="op-1", orgProjectOrg=U2)
    out, _, _ = run(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}})
    assert out["kind"] == "m1_to_m3" and out["plan"]["files"] == 3 and out["mode"] == "local"
    hello, op = FakeWorker.seen
    assert hello[2] == KEY and op["target"] == "m3" and op["dry_run"] is True
    assert (op["org_id"], op["uid"], op["slug"], op["project"]) == (U2, "ev-1", slug, U1)


def test_this_pc_only_is_refused_where_the_organization_keeps_projects_on_the_server(tmp_path):
    slug = setup(tmp_path, storage_mode="server_copy", orgProjectID="op-1", orgProjectOrg=U2)
    out, _, _ = run(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "local"}})
    assert out["refused"] == "org_no_local" and FakeWorker.seen == []


def test_a_move_answers_the_token_and_the_mode_then_runs_the_backfill_it_queued(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "SP_OFFERED", D.MODES)              # the engine's move to M2, for when this PC offers it
    slug = setup(tmp_path, evidence_uid="ev-1")
    out, lines, h = run(tmp_path, {"op": "start", "slug": slug, "args": {"to": "server"}})
    assert out["ok"] and out["mode"] == "server" and out["answer"]["state"] == "done"
    assert projects.Registry(tmp_path).by_slug(slug)["storage_mode"] == "server"
    assert h.refreshes == 2                                    # the first token, then the one need_token asked for
    names = [e["event"] for e in lines]
    assert names == ["register_progress", "progress", "mode", "state", "graph_progress"]   # PB-438: the calls first
    assert not any("a1" in json.dumps(e) or "a2" in json.dumps(e) or KEY in json.dumps(e) for e in lines)
    assert [o["op"] for o in FakeWorker.seen[1:]] == ["start", "graph_backfill"]


def test_a_switch_back_to_this_pc_clears_the_mode_and_a_bad_switch_runs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "SP_OFFERED", D.MODES)              # the engine's switch to M2, for when this PC offers it
    slug = setup(tmp_path, storage_mode="server")
    out, _, _ = run(tmp_path, {"op": "switch", "slug": slug, "args": {"to": "server_copy", "plan_id": "p1"}})
    assert out["ok"] and out["mode"] == "server_copy"
    out, _, _ = run(tmp_path, {"op": "switch", "slug": slug, "args": {"to": "server", "plan_id": "p1"}})
    assert out["ok"] and out["mode"] == "server"
    out, _, _ = run(tmp_path, {"op": "switch", "slug": slug, "args": {"to": "local", "plan_id": "p1"}})
    assert out["ok"] and out["mode"] == "local" and "storage_mode" not in projects.Registry(tmp_path).by_slug(slug)
    out, _, _ = run(tmp_path, {"op": "start", "slug": slug, "args": {"to": "local"}})
    assert out["error"] == "bad_switch" and FakeWorker.seen == []


def test_after_a_call_a_copy_project_checks_its_mirror_and_sends_the_graph_and_a_local_one_does_nothing(tmp_path):
    slug = setup(tmp_path, storage_mode="server_copy", evidence_uid="ev-1", orgProjectID="op-1", orgProjectOrg=U2)
    out, _, _ = run(tmp_path, {"op": "after_call", "slug": slug})
    assert out["ok"] and [a["event"] for a in out["answers"]] == ["mirror", "copy_upload", "graph"]
    slug2 = setup(tmp_path / "b")
    out, _, _ = run(tmp_path / "b", {"op": "after_call", "slug": slug2})
    assert (out["ok"], out["skipped"]) == (True, "local") and FakeWorker.seen == []


def test_the_kinds_follow_the_macs_switch_kinds_and_an_unknown_mode_is_this_pc():
    assert D.kind_of("server", "server_copy") == "m2_to_m3" and D.kind_of("server_copy", "local") == "to_m1"
    assert D.kind_of("local", "local") is None and D.mode_of({"storage_mode": "cloud"}) == "local"
    assert D.answer([{"event": "state", "id": "x", "state": "running"}], "x", "start") is None


def test_the_real_worker_runs_in_this_process_and_its_error_answers_the_op(tmp_path):
    """No fake worker: the core's sx3.worker answers through the drive's host (an op it refuses, so nothing is sent)."""
    slug = setup(tmp_path, storage_mode="server")
    lines = []
    out = SS.run_step({"op": "graph", "slug": slug, "args": {}, "session": SESSION, "dedup_key": KEY}, "https://api.example.test", "test",
                      lambda a, r: D.step(a, r, "https://api.example.test", tmp_path.resolve(), lines.append), http=Http())
    assert (out["ok"], out.get("skipped")) == (True, "no_graph")
    p, me, org, sid = None, None, None, None
    h = Http()
    from livetips_m0 import call_sync as CS
    api = CS.Api("https://api.example.test", SESSION, h, "test")
    res = D.drive(api, "https://api.example.test", tmp_path.resolve(), slug, KEY,
                  [{"op": "graph_upload", "id": "g1", "project": U1, "root": str(tmp_path)}], lines.append)
    assert res[0]["event"] == "error" and res[0]["code"] == "bad_op" and res[0]["id"] == "g1"
