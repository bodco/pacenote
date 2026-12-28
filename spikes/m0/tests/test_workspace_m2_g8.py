"""G8 (Windows, M2 server only): a call of a project kept on the server alone records into the temporary workspace,
its files are pending until the server confirmed and read them back, and only then do they leave this PC, each one
hashed again first. Against the in-memory fake server of the SX3 engine tests: synthetic data, no network, no key."""
import json
import os
import uuid
from pathlib import Path

import pytest

from fake_objects_server import TOKEN, FakeObjectsServer
from livetips_m0 import workspace_m2 as W
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import host as H
from livetips_m0.sx3.transfer import RetryPolicy
from livetips_m0.sx3.workspace import Workspace

PID = str(uuid.UUID(int=0x2222))
KEY = bytes(range(32))
STEM = "2026-12-23-1000-weekly-sync"
CALL = "orbit/live/2026-12-23-weekly-sync"
MD = CALL + "/" + STEM + ".app.md"


def setup(tmp_path, mode="server", fake=None):
    data = tmp_path / "support"
    data.mkdir()
    (tmp_path / "proj").mkdir()
    (data / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Orbit", "slug": "orbit", "root": str(tmp_path / "proj"), "storage_mode": mode},
        {"name": "Local", "slug": "local-one", "root": str(tmp_path / "other")}], "lastUsed": "orbit"}),
        encoding="utf-8")
    fake = fake or FakeObjectsServer(strict_calls=True)
    api = A.SX3Api(fake.api, fake, lambda: TOKEN)
    s = H.Session(api, KEY, data, retry=RetryPolicy(attempts=1, base_delay=0, poll_attempts=2, poll_delay=0),
                  sleep=lambda x: None)
    return data, fake, s


def record(data, fake, synced=True):
    """What the recorder and the after-call steps leave in the workspace folder of the call."""
    ws = W.ws_root(data)
    files = {MD: b"# Live transcript: Weekly sync\n[00:00:01] Mike (en): hello\n",
             CALL + "/" + STEM + ".app.notes.md": b"# Notes\n",
             CALL + "/.work/" + STEM + ".app.quality.json": b'{"judge": {"state": "done"}}',   # PB-367: no wipe before it
             CALL + "/.work/" + STEM + ".voices.json": b'{"v": [1]}',
             "orbit/video/" + STEM + ".recording.mp4": b"\x00video" * 10}
    if synced:
        files[CALL + "/.work/" + STEM + ".app.sync.json"] = json.dumps({"callID": fake.add_call(PID)}).encode()
    for r, b in files.items():
        (ws / r).parent.mkdir(parents=True, exist_ok=True)
        (ws / r).write_bytes(b)
    return ws / MD


def verify(s):
    return lambda path, e: s.hmac_file(path) == e.get("hmac_plain")


def entries(data):
    return Workspace(W.ws_root(data)).entries()


def a_pass(data, s, wipe=True):
    r = s.project(PID).upload_pending(W.project_dir(data, {"slug": "orbit"}))
    if wipe and not r.get("paused"):
        W.wipe_confirmed(data, {"slug": "orbit"}, verify(s))
    return r


# ---- where a call records, which files are its -----------------------------------------------------------------

def test_place_is_the_workspace_only_for_m2(tmp_path):
    data, _, _ = setup(tmp_path)
    a = W.handle(data, {"op": "place", "slug": "orbit"})
    p = W.of_path(data, a["dir"])
    assert a["dir"] == str(data / "workspace" / W.project_id(p)) and Path(a["dir"]).is_dir() and p["slug"] == "orbit"
    assert W.handle(data, {"op": "place", "slug": "local-one"})["dir"] is None
    assert W.handle(data, {"op": "place", "slug": "nope"})["ok"] is False


def test_project_id_is_the_macs_rule():
    assert W.project_id({"slug": "orbit"}) == "orbit"
    assert W.project_id({"slug": "x", "evidence_uid": "ev-12_ab"}) == "ev-12_ab"
    assert W.project_id({"slug": "a b/c:d"}) == "abcd"
    assert W.project_id({"slug": "///"}) == "project" and W.project_id({"slug": "--"}) == "project"
    assert len(W.project_id({"slug": "a" * 200})) == 80


def test_a_workspace_path_maps_back_to_its_project(tmp_path):
    data, fake, _ = setup(tmp_path)
    md = record(data, fake)
    assert W.of_path(data, md)["slug"] == "orbit"
    assert W.of_path(data, tmp_path / "proj" / "live" / "x.md")["slug"] == "orbit"
    assert W.of_path(data, data / "workspace" / "elsewhere" / "x.md") is None
    assert W.handle(data, {"op": "of_path", "path": str(md)})["in_workspace"] is True


def test_register_marks_the_call_pending_without_voice_prints(tmp_path):
    data, fake, _ = setup(tmp_path)
    md = record(data, fake)
    r = W.register(data, md)
    assert r["ok"] and r["call"] == MD
    e = entries(data)
    assert all(v["state"] == "pending" and v["call"] == MD for v in e.values())
    assert "orbit/video/" + STEM + ".recording.mp4" in e and not any(k.endswith(".voices.json") for k in e)
    assert W.read_index(data)["calls"][MD]["title"] == "Weekly sync"
    assert W.register(data, md)["added"] == []                  # once only


# ---- the upload, and when local files go -------------------------------------------------------------------------

def test_files_go_only_after_the_server_confirmed_and_read_them_back(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    r = a_pass(data, s)
    assert r["confirmed"] == 5 and not md.exists() and entries(data) == {}
    assert all(o["verified_at"] for o in fake.objects.values() if o["state"] == "confirmed")
    assert (W.ws_root(data) / CALL / ".work" / (STEM + ".voices.json")).exists()   # never sent, never removed
    assert W.read_index(data)["calls"][MD]["removed"]


def test_a_call_stays_until_its_quality_file_is_written_and_confirmed(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    q = md.parent / ".work" / (STEM + ".app.quality.json")
    q.unlink()
    W.register(data, md)
    assert a_pass(data, s)["confirmed"] == 4 and md.exists()    # PB-367: the judge has not written it yet
    quality(md, "done")
    W.known(data)                                                # the pass after the judge registers it
    assert a_pass(data, s)["confirmed"] == 1 and not md.exists() and not q.exists()


def test_no_network_keeps_every_file(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    fake.network_errors = 1000
    r = a_pass(data, s)
    assert r["confirmed"] == 0 and r["stopped"] == "offline" and md.exists()
    assert all(v["state"] == "pending" for v in entries(data).values())
    assert W.waiting(data, "orbit")["files"] == 5
    fake.network_errors = 0                                       # the network is back: the next pass finishes
    assert a_pass(data, s)["confirmed"] == 5 and not md.exists()


def test_a_server_refusal_keeps_every_file(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    fake.quota_blocked = True
    r = a_pass(data, s)
    assert r["confirmed"] == 0 and md.exists() and all(v["state"] == "pending" for v in entries(data).values())


def test_a_checksum_mismatch_keeps_the_file(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    fake.corrupt_puts = 100                                      # the bucket never holds the bytes that were sent
    a_pass(data, s)
    assert md.exists() and entries(data)[MD]["state"] == "pending"


def test_a_read_back_not_done_yet_keeps_the_files(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    fake.verify_later = True                                     # confirmed, but no verified_at yet
    a_pass(data, s)
    assert md.exists() and all(v["state"] == "pending" for v in entries(data).values())
    a_pass(data, s)                                              # asked again: still not read back
    assert md.exists()
    fake.verify_later = False
    fake.verify_all()                                            # the server's read-back job ran
    a_pass(data, s)
    assert not md.exists() and entries(data) == {}


def test_the_app_closed_during_the_upload_loses_nothing(tmp_path, monkeypatch):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    real = H.ProjectHost._upload_ws_file
    n = {"i": 0}

    def dies(self, *a, **k):
        n["i"] += 1
        if n["i"] == 3:
            raise SystemExit("the app was closed")
        return real(self, *a, **k)
    monkeypatch.setattr(H.ProjectHost, "_upload_ws_file", dies)
    with pytest.raises(SystemExit):
        s.project(PID).upload_pending(W.project_dir(data, {"slug": "orbit"}))
    monkeypatch.setattr(H.ProjectHost, "_upload_ws_file", real)
    e = entries(data)
    assert md.exists() and sum(v["state"] == "confirmed" for v in e.values()) == 2
    assert W.wipe_confirmed(data, {"slug": "orbit"}, verify(s))["wiped"] == []   # a partial call never goes
    assert W.app_start(data, verify(s))["wiped"] == [] and md.exists()
    assert a_pass(data, s)["confirmed"] == 3 and not md.exists()


def test_an_edit_after_the_upload_is_never_lost(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    notes = W.ws_root(data) / CALL / (STEM + ".app.notes.md")
    s.project(PID).upload_pending(W.project_dir(data, {"slug": "orbit"}))      # what the worker does, minus its wipe
    # the worker wiped the confirmed call already; record it again and edit a file the same size, same mtime
    md = record(data, fake)
    W.register(data, md)
    for r, e in entries(data).items():
        ws = Workspace(W.ws_root(data))
        ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
        ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-23T10:00:00Z")
    st = os.stat(notes)
    notes.write_bytes(b"# NOTES\n")
    os.utime(notes, ns=(st.st_atime_ns, st.st_mtime_ns))
    r = W.wipe_confirmed(data, {"slug": "orbit"}, verify(s))
    assert r["wiped"] == [] and notes.read_bytes() == b"# NOTES\n" and md.exists()
    assert entries(data)[CALL + "/" + STEM + ".app.notes.md"]["state"] == "pending"


def test_a_call_still_active_is_not_removed(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    ws = Workspace(W.ws_root(data))
    for r in entries(data):
        ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
        ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-23T10:00:00Z")
    assert W.wipe_confirmed(data, {"slug": "orbit"}, verify(s), active=[md])["wiped"] == [] and md.exists()
    assert W.wipe_confirmed(data, {"slug": "orbit"}, verify(s))["wiped"] == [MD] and not md.exists()


# ---- crash recovery and the switch -----------------------------------------------------------------------------

def test_the_crash_scan_registers_a_call_the_app_never_registered(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)                                      # the app died before the after-call register
    assert entries(data) == {}
    k = W.known(data)
    assert k["ok"] and MD in k["added"]
    assert W.known(data, active=[md])["added"] == []             # nothing new, and an active call waits
    assert a_pass(data, s)["confirmed"] == 5


def test_app_start_without_the_key_removes_nothing(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    ws = Workspace(W.ws_root(data))
    for r in entries(data):
        ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
        ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-23T10:00:00Z")
    assert W.app_start(data, None)["wiped"] == [] and md.exists()
    assert W.app_start(data, verify(s))["wiped"] and not md.exists()


def test_a_call_recorded_during_the_switch_stays_in_the_project_folder(tmp_path):
    data, fake, s = setup(tmp_path, mode="local")
    md = tmp_path / "proj" / "live" / "2026-12-23-weekly-sync" / (STEM + ".app.md")
    md.parent.mkdir(parents=True)
    md.write_text("# Live transcript: Weekly sync\n", encoding="utf-8")
    assert W.handle(data, {"op": "place", "slug": "orbit"})["dir"] is None  # M1 while the call starts: the root
    reg = json.loads((data / "projects.json").read_text(encoding="utf-8"))
    reg["projects"][0]["storage_mode"] = "server"                         # the switch finished during the call
    (data / "projects.json").write_text(json.dumps(reg), encoding="utf-8")
    assert W.register(data, md)["skipped"] == "not_in_workspace"          # never marked, never wiped here
    assert W.known(data)["added"] == [] and md.exists()


def test_a_broken_index_is_empty_not_an_error(tmp_path):
    data, fake, _ = setup(tmp_path)
    (data / "state").mkdir()
    (data / "state" / W.INDEX).write_text("{broken", encoding="utf-8")
    assert W.read_index(data) == {"calls": {}}
    md = record(data, fake)
    assert W.register(data, md)["ok"] and MD in W.read_index(data)["calls"]


# ---- sx3_drive: after the call, at app start ---------------------------------------------------------------------

def _drive_setup(tmp_path, monkeypatch, answer):
    import base64
    from livetips_m0 import sx3_drive as D
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    ws = Workspace(W.ws_root(data))
    for r in entries(data):
        ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
        ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-23T10:00:00Z")
    p = next(x for x in __import__("livetips_m0.projects", fromlist=["Registry"]).Registry(data).projects
             if x["slug"] == "orbit")
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", PID))
    seen = {}

    def fake_drive(api, url, d, slug, key, ops, emit, worker_of, feed, hold=None, copy_hold=None):
        seen["ops"], seen["hold"] = ops, hold
        return [answer]
    monkeypatch.setattr(D, "drive", fake_drive)
    key = base64.b64encode(KEY).decode()
    return D, data, md, key, seen


def test_after_call_removes_a_confirmed_call_only_when_the_pass_finished(tmp_path, monkeypatch):
    D, data, md, key, seen = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert seen["ops"][0]["op"] == "upload_pending" and seen["ops"][0]["workspace"] == str(W.project_dir(data, {"slug": "orbit"}))
    assert out["workspace"]["wiped"] == [MD] and not md.exists() and out["waiting"]["files"] == 0


@pytest.mark.parametrize("answer", [{"files": 5, "stopped": None, "paused": "call"},
                                    {"files": 5, "stopped": "offline"},
                                    {"event": "error", "code": "no_worker"}])
def test_after_call_paused_offline_or_failed_removes_nothing(tmp_path, monkeypatch, answer):
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, answer)
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert "workspace" not in out and md.exists()


def test_after_call_without_a_valid_key_removes_nothing(tmp_path, monkeypatch):
    D, data, md, _, _ = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": "not-a-key", "args": {}}, "https://api.invalid", data)
    assert "workspace" not in out and md.exists()


def test_the_call_that_may_be_continued_stays(tmp_path, monkeypatch):
    import datetime as dt
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    (data / "state").mkdir(exist_ok=True)
    (data / "state" / "resumable-call.json").write_text(json.dumps(
        {"file": str(md), "ended_at": dt.datetime.now().replace(microsecond=0).isoformat(), "request": {"title": "x"},
         "parts": []}), encoding="utf-8")
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert out["workspace"]["wiped"] == [] and md.exists()


def test_the_worker_is_given_the_hold_for_its_own_wipe(tmp_path, monkeypatch):
    import datetime as dt
    D, data, md, key, seen = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    (data / "state").mkdir(exist_ok=True)
    (data / "state" / "resumable-call.json").write_text(json.dumps(
        {"file": str(md), "ended_at": dt.datetime.now().replace(microsecond=0).isoformat(), "request": {"title": "x"},
         "parts": []}), encoding="utf-8")
    D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert seen["hold"] is not None and seen["hold"](MD) is True and seen["hold"]("orbit/live/x/other.app.md") is False


# ---- what keeps a confirmed call on this PC: the worker's own wipe after its upload too ---------------------------

def quality(md, state, eligible=True):
    from livetips_m0 import call_layout
    stem = md.name[:-3]
    q = call_layout.sidecar(md.parent / stem, ".quality.json")
    Path(q).parent.mkdir(parents=True, exist_ok=True)
    doc = {"call": {"minutes": 12}, "eligibility": {"eligible": eligible}}
    if state:
        doc["judge"] = {"state": state}
    Path(q).write_text(json.dumps(doc), encoding="utf-8")
    return Path(q)


def held_pass(data, s, active=()):
    h = s.project(PID)
    h.workspace_hold = W.hold_of(data, active)
    r = h.upload_pending(W.project_dir(data, {"slug": "orbit"}))
    W.wipe_confirmed(data, {"slug": "orbit"}, verify(s), active=active)
    return r


def test_the_worker_keeps_a_call_that_may_be_continued(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    held_pass(data, s, active=[md])
    assert md.exists() and all(e["state"] == "confirmed" for k, e in entries(data).items() if k.startswith(CALL))
    held_pass(data, s)
    assert not md.exists()


def test_a_call_waits_for_the_judge_and_its_rating_is_uploaded_before_it_leaves(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    q = quality(md, "queued")
    W.register(data, md)
    held_pass(data, s)
    assert md.exists() and q.exists()                       # the verdict is not written yet: nothing leaves
    q = quality(md, "done")                                 # the judge wrote its verdict
    W.known(data)                                           # the after-call pass registers the changed file
    assert entries(data)[W.rel(W.ws_root(data), q)]["state"] == "pending"
    held_pass(data, s)
    assert not md.exists() and not q.exists()               # gone together, after the rating was uploaded (voice prints stay)
    names = [o.get("rel_path") or "" for o in fake.objects.values()]
    assert any(n.endswith(".work.zip") for n in names)      # the rating went up inside the call's archive


@pytest.mark.parametrize("state,eligible,held", [("queued", True, True), ("running", True, True), (None, True, True),
                                                 ("done", True, False), ("not_eligible", True, False),
                                                 ("expired", True, False), (None, False, False)])
def test_which_judge_states_hold_a_call(tmp_path, state, eligible, held):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    quality(md, state, eligible)
    assert W.judge_pending(md) is held
    assert W.judge_pending(md, now=__import__("time").time() + W.JUDGE_HOLD_S + 60) is False   # never held for good
    assert W.judge_pending(md.with_name("2026-12-01-0900-none.app.md")) is False


def test_app_start_keeps_a_call_the_judge_still_owes(tmp_path):
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    W.register(data, md)
    ws = Workspace(W.ws_root(data))
    q = quality(md, "queued")
    W.register(data, md)
    for r in entries(data):
        ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
        ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-23T10:00:00Z")
    W.app_start(data, verify(s))
    assert md.exists() and q.exists()
    quality(md, "failed")
    W.app_start(data, verify(s))                             # the changed rating is pending now: it still stays
    assert md.exists()


def test_workspace_start_needs_no_server(tmp_path, monkeypatch):
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {})
    monkeypatch.setattr(D, "context", lambda *a: (_ for _ in ()).throw(AssertionError("asked the server")))
    out = D.step(None, {"op": "workspace_start", "slug": "", "dedup_key": key}, "https://api.invalid", data)
    assert out["ok"] and out["wiped"] and not md.exists()
    assert D.verify_of("") is None and D.verify_of("AAAA") is None


def test_workspace_start_runs_with_no_saved_session(tmp_path, monkeypatch):
    # the start cleanup is offline: signed out it still ran into "not signed in" and the crash scan never ran
    import io as _io
    import sys
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {})
    monkeypatch.setenv("LT_SUPPORT_DIR", str(data))
    monkeypatch.setattr(sys, "stdin", _io.StringIO(json.dumps({"op": "workspace_start", "slug": "", "dedup_key": key}) + "\n"))
    out = _io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert D.main(["--api", "https://api.invalid"]) == 0
    res = json.loads(out.getvalue().strip().splitlines()[-1])
    assert res["ok"] and res["wiped"] and res["done"] and not md.exists()


def test_a_server_step_with_no_saved_session_still_says_signed_out(tmp_path, monkeypatch):
    import io as _io
    import sys
    from livetips_m0 import sx3_drive as D
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "stdin", _io.StringIO(json.dumps({"op": "after_call", "slug": "orbit"}) + "\n"))
    out = _io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    D.main(["--api", "https://api.invalid"])
    res = json.loads(out.getvalue().strip().splitlines()[-1])
    assert res["signed_in"] is False


def test_the_preparation_joins_a_call_recorded_in_the_workspace(tmp_path):
    from livetips_m0 import prepcall
    data, fake, _ = setup(tmp_path)
    root = tmp_path / "proj"
    base = root / "live" / "2026-12-23-weekly-sync" / "prep-2026-12-23-weekly-sync"
    from livetips_m0 import call_layout
    base.parent.mkdir(parents=True)
    call_layout.sidecar_mk(base, ".brief.md").write_text("# Brief\n", encoding="utf-8")
    md = record(data, fake)
    assert prepcall.adopt(base, md) == []                        # outside the call's own live folder: refused
    assert prepcall.adopt(base, md, root=tmp_path / "elsewhere") == []
    assert prepcall.adopt(base, md, root=root) == [".brief.md"]
    assert call_layout.sidecar(str(md)[:-3], ".brief.md").read_text(encoding="utf-8") == "# Brief\n"


def test_project_memory_finds_the_project_of_a_workspace_call(tmp_path):
    from livetips_m0.evidence import app as EA
    data, fake, _ = setup(tmp_path)
    d = Path(W.handle(data, {"op": "place", "slug": "orbit"})["dir"])
    p = W.of_path(data, d / "live" / "x" / "x.md")
    assert p["slug"] == "orbit" and p.get("evidence_uid") and d.name == W.project_id(p)   # the id exists first
    md = d / "live" / "2026-12-23-weekly-sync" / (STEM + ".app.md")
    out = EA.App(data).live(file=str(md))
    assert out["block"]["evidence"]["uid"] == p["evidence_uid"] and out["notes_args"][0] == "--evidence"


def test_a_folder_named_by_the_slug_still_maps_to_its_project(tmp_path):
    data, fake, _ = setup(tmp_path)
    W.handle(data, {"op": "place", "slug": "orbit"})
    assert W.of_path(data, data / "workspace" / "orbit" / "live" / "a" / "a.md")["slug"] == "orbit"


# ---- QA 7736983c: the notes of a call whose Continue offer is open are registered and asked for again -----------

def _offer(data, md):
    import datetime as dt
    (data / "state").mkdir(exist_ok=True)
    (data / "state" / "resumable-call.json").write_text(json.dumps(
        {"file": str(md), "ended_at": dt.datetime.now().replace(microsecond=0).isoformat(), "request": {"title": "x"},
         "parts": []}), encoding="utf-8")


def test_notes_written_after_the_call_are_registered_while_its_continue_offer_is_open(tmp_path, monkeypatch):
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {"files": 1, "confirmed": 0, "stopped": None})
    _offer(data, md)
    later = md.parent / ".work" / (STEM + ".app.outlang.json")   # written by the after-call work, after register()
    later.write_bytes(b"{}")
    monkeypatch.setattr(D, "_call_running", lambda data: False, raising=False)
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert CALL + "/.work/" + later.name in out["known"]["added"]
    assert entries(data)[CALL + "/.work/" + later.name]["state"] == "pending" and out["waiting"]["files"] >= 1


def test_a_continued_call_that_records_now_is_not_registered(tmp_path, monkeypatch):
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    _offer(data, md)
    (md.parent / ".work" / (STEM + ".app.outlang.json")).write_bytes(b"{}")
    monkeypatch.setattr(D, "_call_running", lambda data: True, raising=False)
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert out["known"]["added"] == []


def test_a_call_kept_only_by_its_continue_offer_asks_again(tmp_path, monkeypatch):
    D, data, md, key, _ = _drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    _offer(data, md)
    monkeypatch.setattr(D, "_call_running", lambda data: False, raising=False)
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert md.exists() and out["waiting"]["files"] == 0 and out["waiting"]["held"] == 1
    (data / "state" / "resumable-call.json").unlink()                       # the offer ended: the next pass wipes
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert not md.exists() and out["waiting"]["held"] == 0


# ---- QA live (0.36.1): a call a quit left in the workspace of a project that has left M2 since ---------------------

def _late_setup(tmp_path, monkeypatch, answers, registered=True):
    import base64
    from livetips_m0 import sx3_drive as D
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    if registered:
        W.register(data, md)                                           # waiting: the quit came before its upload
    reg = __import__("livetips_m0.projects", fromlist=["Registry"]).Registry(data)
    p = next(x for x in reg.projects if x["slug"] == "orbit")
    p["storage_mode"] = "server_copy"                                  # then the project moved to the server with a copy
    reg.save()
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", PID))
    seen = {}

    def fake_drive(api, url, d, slug, key, ops, emit, worker_of, feed, hold=None, copy_hold=None):
        seen["ops"], seen["hold"] = [o["op"] for o in ops], hold
        if answers.get("confirm"):
            ws = Workspace(W.ws_root(data))
            for r in entries(data):
                ws.stamp(r, s.hmac_file(W.ws_root(data) / r))
                ws.confirm(r, ws.entries()[r]["hmac_plain"], "o-" + r, verified_at="2026-12-24T10:00:00Z")
        return [answers.get(o["op"]) for o in ops]
    monkeypatch.setattr(D, "drive", fake_drive)
    return D, data, md, base64.b64encode(KEY).decode(), seen


def _after(D, data, key):
    return D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)


def test_a_waiting_call_of_a_project_now_in_m3_is_sent_landed_and_only_then_removed(tmp_path, monkeypatch):
    D, data, md, key, seen = _late_setup(tmp_path, monkeypatch, {
        "confirm": True, "upload_pending": {"event": "pending", "files": 0, "confirmed": 5},
        "copy_catch_up": {"event": "catch_up", "status": "done", "written": 3},
        "mirror_check": {"event": "mirror", "status": "done"}})
    out = _after(D, data, key)
    assert seen["ops"][:3] == ["upload_pending", "copy_catch_up", "mirror_check"]
    assert seen["hold"]("orbit/live/x/y.app.md") is True                 # the upload itself removes nothing
    assert out["workspace"]["wiped"] == [MD] and not md.exists()


@pytest.mark.parametrize("caught", [{"event": "catch_up", "status": "incomplete", "reason": "download_failed"},
                                    {"event": "error", "code": "offline"}, None])
def test_a_late_call_that_did_not_land_stays_in_the_workspace(tmp_path, monkeypatch, caught):
    D, data, md, key, _ = _late_setup(tmp_path, monkeypatch, {
        "confirm": True, "upload_pending": {"event": "pending", "files": 0, "confirmed": 5}, "copy_catch_up": caught,
        "mirror_check": {"event": "mirror", "status": "done"}})
    out = _after(D, data, key)
    assert "workspace" not in out and md.exists()


def test_a_project_in_m3_with_nothing_in_the_workspace_runs_as_before(tmp_path, monkeypatch):
    import shutil
    D, data, md, key, seen = _late_setup(tmp_path, monkeypatch, {"mirror_check": {"event": "mirror", "status": "done"}})
    shutil.rmtree(W.ws_root(data))                                      # every call of it was sent before the move
    _after(D, data, key)
    assert "upload_pending" not in seen["ops"] and "copy_catch_up" not in seen["ops"]


def test_the_index_knows_whether_a_call_has_its_notes(tmp_path):
    # QA live (0.36.1): Home said "Notes ready" for a call kept on the server alone that had none
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    for n in (md.parent / (STEM + ".app.notes.md"), md.parent / ".work" / (STEM + ".app.notes.md")):
        if n.exists():
            n.unlink()
    W.register(data, md)
    assert W.read_index(data)["calls"][MD]["notes"] is False
    (md.parent / ".work").mkdir(exist_ok=True)
    (md.parent / ".work" / (STEM + ".app.notes.md")).write_text("## Notes\n", encoding="utf-8")
    W.register(data, md)
    assert W.read_index(data)["calls"][MD]["notes"] is True


@pytest.mark.parametrize("up", [{"event": "error", "code": "offline"}, {"event": "pending", "files": 5, "confirmed": 0, "stopped": "offline"}, None])
def test_a_late_call_whose_upload_failed_is_never_removed(tmp_path, monkeypatch, up):
    # never a workspace file that the server has not confirmed: nothing is confirmed, so nothing goes
    D, data, md, key, _ = _late_setup(tmp_path, monkeypatch, {
        "upload_pending": up, "copy_catch_up": {"event": "catch_up", "status": "done", "written": 0},
        "mirror_check": {"event": "mirror", "status": "done"}})
    out = _after(D, data, key)
    assert md.exists() and not (out.get("workspace") or {}).get("wiped")
    assert all(e["state"] != "confirmed" for e in Workspace(W.ws_root(data)).entries().values())


def test_a_switch_check_counts_only_the_projects_own_waiting_files(tmp_path, monkeypatch):
    # QA live (0.36.1): one call waiting in another project's workspace refused every move as pending_unknown
    D, data, md, key, seen = _late_setup(tmp_path, monkeypatch, {"switch_plan": {"event": "switch_plan", "blockers": []}})

    def fake_drive(api, url, d, slug, key, ops, emit, worker_of, feed, hold=None, copy_hold=None):
        seen["ops"] = ops
        return [{"event": "switch_plan", "blockers": []}]
    monkeypatch.setattr(D, "drive", fake_drive)
    monkeypatch.setattr(D, "org_storage", lambda api, sid: {"org_mode": None, "unknown": False})
    D.step(None, {"op": "plan", "slug": "orbit", "dedup_key": key, "args": {"to": "local"}}, "https://api.invalid", data)
    assert seen["ops"][0]["op"] == "switch_plan"
    assert seen["ops"][0]["workspace"] == str(W.project_dir(data, {"slug": "orbit"}))


def _switch_setup(tmp_path, monkeypatch, registered=False):
    import base64
    from livetips_m0 import sx3_drive as D
    data, fake, s = setup(tmp_path)
    md = record(data, fake)
    if registered:
        W.register(data, md)
    reg = __import__("livetips_m0.projects", fromlist=["Registry"]).Registry(data)
    p = next(x for x in reg.projects if x["slug"] == "orbit")
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", PID))
    monkeypatch.setattr(D, "org_storage", lambda api, sid: {"org_mode": None, "unknown": False})
    seen = {"ops": []}

    def fake_drive(api, url, d, slug, key, ops, emit, worker_of, feed, hold=None, copy_hold=None):
        # the worker's own rule: a pending file of this project's workspace blocks the switch (pending_here)
        seen["ops"] += [o["op"] for o in ops]
        pend = [r for r, e in Workspace(W.ws_root(data)).entries().items() if r.startswith("orbit/") and e.get("state") == "pending"]
        return [{"event": "switch_plan", "plan_id": "pl-1", "files": 0, "blockers": ["pending_here"] if pend else []}
                if o["op"] == "switch_plan" else {"state": "done"} for o in ops]
    monkeypatch.setattr(D, "drive", fake_drive)
    return D, data, md, base64.b64encode(KEY).decode(), seen


def test_a_call_never_registered_refuses_the_move_away_from_server_alone(tmp_path, monkeypatch):
    # review of 18e09be9: Pacenote killed in the call, so the manifest knows nothing of it; the check registers first
    D, data, md, key, seen = _switch_setup(tmp_path, monkeypatch)
    assert not entries(data)
    a = D.step(None, {"op": "plan", "slug": "orbit", "dedup_key": key, "args": {"to": "server_copy"}}, "https://api.invalid", data)
    assert "pending_here" in a["plan"]["blockers"]
    assert MD in entries(data)


def test_a_call_that_owes_its_notes_refuses_the_check_and_the_switch(tmp_path, monkeypatch):
    from livetips_m0 import notes_owed
    D, data, md, key, seen = _switch_setup(tmp_path, monkeypatch, registered=True)
    notes = md.parent / (STEM + ".app.notes.md")
    notes.unlink()
    notes_owed.mark(data, md)
    a = D.step(None, {"op": "plan", "slug": "orbit", "dedup_key": key, "args": {"to": "server_copy"}}, "https://api.invalid", data)
    assert a["plan"]["blockers"][0] == "call_unfinished"
    seen["ops"].clear()
    b = D.step(None, {"op": "switch", "slug": "orbit", "dedup_key": key, "args": {"to": "server_copy", "plan_id": "pl-1"}},
               "https://api.invalid", data)
    assert not b["ok"] and b["answer"]["reason"] == "call_unfinished" and "switch" not in seen["ops"]


def test_a_never_registered_call_of_a_project_already_in_m3_is_registered_sent_landed_then_removed(tmp_path, monkeypatch):
    D, data, md, key, seen = _late_setup(tmp_path, monkeypatch, {
        "confirm": True, "upload_pending": {"event": "pending", "files": 0, "confirmed": 5},
        "copy_catch_up": {"event": "catch_up", "status": "done", "written": 3},
        "mirror_check": {"event": "mirror", "status": "done"}}, registered=False)   # Pacenote killed in the call
    out = _after(D, data, key)
    assert seen["ops"][:2] == ["upload_pending", "copy_catch_up"]
    assert MD in out["late"]["known"]["added"]
    assert out["workspace"]["wiped"] == [MD] and not md.exists()


def test_notes_written_after_the_switch_are_sent_and_landed_before_the_call_is_removed(tmp_path, monkeypatch):
    D, data, md, key, seen = _late_setup(tmp_path, monkeypatch, {
        "confirm": True, "upload_pending": {"event": "pending", "files": 0, "confirmed": 6},
        "copy_catch_up": {"event": "catch_up", "status": "done", "written": 4},
        "mirror_check": {"event": "mirror", "status": "done"}})
    late = md.parent / ".work" / (STEM + ".app.links.json")
    late.write_text("{}", encoding="utf-8")                              # written by the after-call work after the switch
    rel = CALL + "/.work/" + late.name
    assert rel not in entries(data)
    out = _after(D, data, key)
    assert rel in out["late"]["known"]["added"]
    assert out["workspace"]["wiped"] == [MD] and not late.exists() and not md.exists()


# ---- a call a quit left before its first sync (QA live, 53ddc1eb) -------------------------------------------------

def _unsynced(tmp_path, monkeypatch, mode, sync="done", caught=True):
    """A registered call with no server record in the workspace; the upload is the real engine against the fake server."""
    import base64
    from livetips_m0 import call_sync as CS
    from livetips_m0 import sx3_drive as D
    data, fake, s = setup(tmp_path)
    md = record(data, fake, synced=False)
    assert W.register(data, md)["ok"]
    first = a_pass(data, s, wipe=False)
    assert first["files"] > 0 and any(e["state"] == "pending" for e in entries(data).values())     # the fault: held
    reg = __import__("livetips_m0.projects", fromlist=["Registry"]).Registry(data)
    p = next(x for x in reg.projects if x["slug"] == "orbit")
    p["storage_mode"] = mode
    reg.save()
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", PID))
    asked = []

    def fake_sync(t, project, session, api_url, **kw):
        asked.append(Path(t).name)
        if sync != "done":
            return {"ok": False, "outcome": sync, "state": None}
        CS.save_state(dict(CS.new_state(), callID=fake.add_call(PID)), CS.state_path(t))
        return {"ok": True, "outcome": "done"}
    monkeypatch.setattr(CS, "sync_call", fake_sync)

    def fake_drive(api, url, d, slug, key, ops, emit, worker_of, feed, hold=None, copy_hold=None):
        ph = s.project(PID)
        ph.workspace_hold = hold                                                 # as the worker sets it
        a = {"upload_pending": lambda: dict(ph.upload_pending(W.project_dir(data, p)), event="pending"),
             "copy_catch_up": lambda: {"event": "catch_up", "status": "done" if caught else "incomplete"},
             "mirror_check": lambda: {"event": "mirror", "status": "done"}}
        return [a.get(o["op"], lambda: {"event": "graph"})() for o in ops]
    monkeypatch.setattr(D, "drive", fake_drive)
    return D, data, md, base64.b64encode(KEY).decode(), asked


@pytest.mark.parametrize("mode", ["server", "server_copy"])
def test_a_call_left_before_its_first_sync_gets_its_record_and_is_sent(tmp_path, monkeypatch, mode):
    D, data, md, key, asked = _unsynced(tmp_path, monkeypatch, mode)
    out = _after(D, data, key)
    assert asked == [md.name] and "calls_left" not in out
    assert not md.exists() and out["ok"]                                         # sent, read back, only then removed
    assert mode == "server" or out["workspace"]["wiped"] == [MD]                 # late: only after it landed in the copy
    assert out["waiting"] == {"files": 0, "calls": 0, "oldest": None, "held": 0}
    _after(D, data, key)
    assert asked == [md.name]


@pytest.mark.parametrize("mode", ["server", "server_copy"])
def test_a_call_whose_record_cannot_be_made_stays_is_named_and_is_asked_again(tmp_path, monkeypatch, mode):
    D, data, md, key, asked = _unsynced(tmp_path, monkeypatch, mode, sync="offline")
    out = _after(D, data, key)
    assert out["calls_left"] == [{"call": md.name, "why": "offline"}] and md.exists()
    assert out["waiting"]["files"] > 0
    assert not (out.get("workspace") or {}).get("wiped")


def test_a_late_call_sent_but_not_landed_is_asked_again(tmp_path, monkeypatch):
    D, data, md, key, _ = _unsynced(tmp_path, monkeypatch, "server_copy", caught=False)
    out = _after(D, data, key)
    assert md.exists() and out["waiting"]["files"] == 0 and out["waiting"]["held"] == 1


def test_no_record_is_made_while_a_call_may_continue_is_finished_or_the_pass_is_paused(tmp_path, monkeypatch):
    D, data, md, key, asked = _unsynced(tmp_path, monkeypatch, "server_copy")
    p = {"slug": "orbit", "storage_mode": "server_copy"}
    assert D.sync_workspace(None, "https://api.invalid", data, p, lambda: {"call": True}) == {}
    monkeypatch.setattr(D, "active_calls", lambda d: [str(md)])
    assert D.sync_workspace(None, "https://api.invalid", data, p) == {md.name: "active"}
    monkeypatch.setattr(D, "active_calls", lambda d: [])
    monkeypatch.setattr(W, "finishing_names", lambda d: {md.name})
    assert D.sync_workspace(None, "https://api.invalid", data, p) == {md.name: "active"}
    monkeypatch.setattr(W, "finishing_names", lambda d: None)                    # unknown: it waits
    assert D.sync_workspace(None, "https://api.invalid", data, p) == {md.name: "active"}
    assert asked == [] and md.exists()
