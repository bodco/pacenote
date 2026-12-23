"""PB-122-int-E: the host adapters (`sx3/host.py`) and the new client routes (`sx3/api.py`) against the in-memory fake
server. Synthetic data only; the placeholder hosts of the contract, no real address, key or token."""
import base64
import json
import os
import uuid
from pathlib import Path

import pytest

from fake_objects_server import TOKEN, FakeObjectsServer
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import archive as AR
from livetips_m0.sx3 import host as H
from livetips_m0.sx3.transfer import RetryPolicy
from livetips_m0.sx3.workspace import Workspace

PID = str(uuid.UUID(int=0x1111))
KEY = bytes(range(32))
CALL = "live/2026-11-05-weekly-sync"
STEM = "2026-11-05-1430-weekly-sync"


def _session(tmp_path, fake=None):
    fake = fake or FakeObjectsServer(strict_calls=True)          # PB-122-int-F: the call rules of server v0.22.0
    api = A.SX3Api(fake.api, fake, lambda: TOKEN)
    return fake, H.Session(api, KEY, tmp_path / "support", retry=RetryPolicy(attempts=1, base_delay=0, poll_attempts=2,
                                                                              poll_delay=0), sleep=lambda s: None)


def _write(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _project(root):
    _write(root, CALL + "/" + STEM + ".md", b"[00:00:01] Mike (en): hello\n")
    _write(root, CALL + "/.work/" + STEM + ".speakers.json",
           json.dumps({"speakers": {"S1": {"name": "Emily", "vector": [0.1, 0.2]}}}).encode())
    _write(root, CALL + "/.work/" + STEM + ".tips.jsonl", b'{"tip": 1}\n')
    _write(root, CALL + "/.work/web/example.com/example-com-pricing.txt", b"pricing page\n")
    _write(root, "Budget/plan.csv", b"item,cost\n")


# ---------------------------------------------------------------- api routes

def test_list_follows_every_page_and_a_broken_page_raises(tmp_path):
    fake, s = _session(tmp_path)
    for n in range(5):
        fake.seed_confirmed(str(uuid.uuid4()), b"x" * 50, KEY, PID, rel_path="f{}.txt".format(n))
    fake.list_page = 2
    items = s.api.list_objects(PID)
    assert sorted(o["rel_path"] for o in items) == ["f{}.txt".format(n) for n in range(5)]
    assert sum(1 for c in fake.calls if c[1] == "/v1/objects") == 3
    fake.transient_5xx = 0
    orig = fake._list
    calls = {"n": 0}

    def flaky(q):
        calls["n"] += 1
        return A.Response(502, {}, b"") if calls["n"] == 2 else orig(q)
    fake._list = flaky
    with pytest.raises(A.ServerError):
        s.api.list_objects(PID)                               # never a partial listing


def test_delete_204_and_410_are_success_storage_and_pending_routes(tmp_path):
    fake, s = _session(tmp_path)
    oid = str(uuid.uuid4())
    fake.seed_confirmed(oid, b"x" * 50, KEY, PID, rel_path="a.txt")
    assert s.api.delete_object(oid) is True
    assert s.api.delete_object(oid) is True                   # 410 already deleted
    with pytest.raises(A.NotFound):
        s.api.delete_object(str(uuid.uuid4()))
    assert s.api.project_storage(PID)["mode"] == "m1"
    assert s.api.set_project_storage(PID, "m2")["mode"] == "m2"
    s.api.report_pending(PID, 0, 0, None)
    assert fake.pending_reports[-1] == (PID, {"pending": False, "files": 0, "calls": 0, "oldest": None})
    assert s.api.me_id() == fake.me_id


def test_503_sx3_not_enabled_is_not_enabled_not_retry_later():
    err = A.problem_from_response(A.Response(503, {}, json.dumps({"type": "not_enabled",
                                                                   "code": "sx3_not_enabled"}).encode()))
    assert isinstance(err, A.NotEnabled)
    paused = A.problem_from_response(A.Response(503, {}, json.dumps({"code": "uploads_paused"}).encode()))
    assert isinstance(paused, A.RetryLater)


# ---------------------------------------------------------------- ports

def test_objects_map_the_contract_fields_and_mine_fails_closed(tmp_path):
    fake, s = _session(tmp_path)
    ph = s.project(PID, tmp_path / "proj")
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    fake.seed_confirmed(a, b"x" * 60, KEY, PID, rel_path="a.txt", kind="project_file")
    fake.seed_confirmed(b, b"y" * 70, KEY, PID, rel_path="b.txt", kind="recording")
    fake.objects[b]["owner_id"] = str(uuid.UUID(int=0xFF))     # a colleague
    fake.objects[b]["expires_at"] = "2020-01-01T00:00:00Z"
    got = {o["rel"]: o for o in H.ServerPort(ph).objects()}
    assert got["a.txt"]["mine"] is True and got["a.txt"]["confirmed"] is True and got["a.txt"]["size"] == 60
    assert got["b.txt"]["mine"] is False and got["b.txt"]["expired"] is True
    fake2, s2 = _session(tmp_path / "x")
    fake2._int_routes_orig = fake2._int_routes
    fake2._int_routes = lambda m, p, q, b: (A.Response(500, {}, b"") if p == "/v1/me"
                                            else fake2._int_routes_orig(m, p, q, b))
    with pytest.raises(A.ServerError):
        H.ServerPort(s2.project(PID, tmp_path)).objects()     # unknown person: never "nothing is mine"


def test_status_synthesizes_the_wrapped_key_only_when_confirmed(tmp_path):
    fake, s = _session(tmp_path)
    ph = s.project(PID)
    oid = str(uuid.uuid4())
    fake.seed_confirmed(oid, b"x" * 50, KEY, PID, rel_path="a.txt")
    st = ph.status(oid)
    assert st["wrapped_key"] and st["verified_at"] and st["backup_verified_at"] is None and st["flagged_at"] is None
    fake.objects[oid]["state"] = "uploading"
    assert ph.status(oid)["wrapped_key"] is None


def test_pending_elsewhere_and_org_policy(tmp_path):
    fake, s = _session(tmp_path)
    port = H.ServerPort(s.project(PID))
    assert port.pending_elsewhere() == [] and port.org_forbids_m1() is False
    fake.other_mac_pending = True
    fake.allowed_modes = ["m2", "m3"]
    assert port.pending_elsewhere() == ["another Mac"] and port.org_forbids_m1() is True


def test_build_archives_members_are_project_paths_and_pages_are_objects(tmp_path):
    _fake, s = _session(tmp_path)
    root = tmp_path / "proj"
    _project(root)
    ph = s.project(PID, root)
    objs = {o.rel: o for o in ph.build_archives(root, CALL)}
    arch = objs[AR.archive_rel(CALL, STEM)]
    assert set(arch.members) == {CALL + "/.work/" + STEM + ".speakers.json", CALL + "/.work/" + STEM + ".tips.jsonl"}
    page = CALL + "/.work/web/example.com/example-com-pricing.txt"
    assert objs[page].members == (page,)
    p = tmp_path / "a.zip"
    p.write_bytes(arch.data)
    out = dict(ph.unpack({"rel": arch.rel}, p))
    assert b"vector" not in out[CALL + "/.work/" + STEM + ".speakers.json"]       # the split is applied
    assert out[CALL + "/.work/" + STEM + ".tips.jsonl"] == b'{"tip": 1}\n'


def test_a_confirm_the_record_missed_is_adopted_not_uploaded_twice(tmp_path):
    fake, s = _session(tmp_path)
    root = tmp_path / "proj"
    _write(root, "notes.txt", b"my own notes\n")
    ph = s.project(PID, root)
    assert ph.upload_own("notes.txt", root / "notes.txt") is True
    n = len(fake.objects)
    (ph.base / "own.json").unlink()                           # a kill after the confirm, before the record
    assert ph.upload_own("notes.txt", root / "notes.txt") is True
    assert len(fake.objects) == n                             # no second object for the same bytes
    assert len([o for o in fake.objects.values() if o["state"] == "confirmed"]) == 1
    _write(root, "notes.txt", b"my own notes, edited\n")
    (ph.base / "own.json").unlink()
    assert ph.upload_own("notes.txt", root / "notes.txt") is True                 # other bytes: replaces it
    cur = [o for o in fake.objects.values() if fake.current.get(fake._path_of(o)) == o["object_id"]]
    assert len(cur) == 1 and cur[0]["rev"] == 2


def test_upload_pending_confirms_stamped_bytes_and_wipes_the_call(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    ws = Workspace(wsroot)
    cid = fake.add_call(PID)
    files = {CALL + "/" + STEM + ".md": b"[00:00:01] Mike (en): hi\n",
             CALL + "/" + STEM + ".notes.md": b"# Notes\n",
             CALL + "/.work/" + STEM + ".sync.json": json.dumps({"callID": cid}).encode(),   # the call sync's record
             CALL + "/.work/" + STEM + ".speakers.json": json.dumps({"speakers": {"S1": {"vector": [1]}}}).encode(),
             CALL + "/.work/" + STEM + ".tips.jsonl": b"{}\n"}
    for rel, data in files.items():
        ws.mark_pending("orbit/" + rel, call=STEM)
        ws.write_bytes("orbit/" + rel, data)
    _write(wsdir, CALL + "/.work/" + STEM + ".voices.json", b'{"v": [1, 2]}')    # untracked voice print
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and r["confirmed"] == 5 and r["stopped"] is None
    assert ws.entries() == {}                                 # the whole call was confirmed, then wiped
    assert r["wiped_calls"] == 1                              # PB-328: the answer counts the wiped call (no names)
    assert (wsdir / CALL / ".work" / (STEM + ".voices.json")).exists()          # never tracked, never touched
    kinds = sorted(o["kind"] for o in fake.objects.values() if o["state"] == "confirmed")
    assert kinds == ["notes", "transcript", "work_archive"]
    assert all(o["call_id"] == cid for o in fake.objects.values() if o["kind"] in ("notes", "transcript"))
    assert all(b"[1, 2]" not in fake.bucket[o] for o in fake.bucket)
    store = tmp_path / "support" / "sx3" / PID / "voices" / ("speakers-" + STEM + ".json")
    assert b'"vector"' in store.read_bytes()                 # the vectors were kept before the file was wiped


def test_upload_pending_offline_keeps_everything_pending(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    ws = Workspace(wsroot)
    ws.mark_pending("orbit/" + CALL + "/" + STEM + ".md", call=STEM)
    ws.write_bytes("orbit/" + CALL + "/" + STEM + ".md", b"text\n")
    _write(wsroot / "orbit", CALL + "/.work/" + STEM + ".sync.json", json.dumps({"callID": fake.add_call(PID)}).encode())
    fake.network_errors = 100
    r = s.project(PID).upload_pending(wsroot / "orbit")
    assert r["files"] == 1 and r["confirmed"] == 0 and r["stopped"] == "offline" and r["oldest"]
    assert r["wiped_calls"] == 0                              # PB-328: nothing confirmed, nothing wiped
    assert ws.entries()["orbit/" + CALL + "/" + STEM + ".md"]["state"] == "pending"


def test_fetch_lands_downloaded_with_the_call_key_and_never_over_a_pending_file(tmp_path):
    fake, s = _session(tmp_path)
    root = tmp_path / "proj"
    _write(root, "a.txt", b"server copy\n")
    ph = s.project(PID, root)
    assert ph.upload_own("a.txt", root / "a.txt")
    oid = next(o for o in fake.objects.values() if o["state"] == "confirmed")["object_id"]
    wsroot = tmp_path / "support" / "workspace"
    ws = Workspace(wsroot)
    r = ph.fetch([{"object_id": oid, "rel": "live/prep/a.txt"}, {"object_id": oid, "rel": "../x"}],
                 wsroot / "orbit", call="2026-12-01-0900-kickoff")
    assert r["done"] == ["live/prep/a.txt"] and r["failed"][0]["code"] == "bad_item"
    e = ws.entries()["orbit/live/prep/a.txt"]
    assert e["state"] == "downloaded" and e["call"] == "2026-12-01-0900-kickoff" and e["prepared_at"]
    assert (wsroot / "orbit/live/prep/a.txt").read_bytes() == b"server copy\n"
    ws.mark_pending("orbit/live/mine.txt")
    ws.write_bytes("orbit/live/mine.txt", b"only copy")
    r = ph.fetch([{"object_id": oid, "rel": "live/mine.txt"}], wsroot / "orbit", call=None)
    assert r["failed"] == [{"rel": "live/mine.txt", "code": "not_replaced"}]
    assert (wsroot / "orbit/live/mine.txt").read_bytes() == b"only copy"


def test_state_lives_outside_the_project_and_bad_ids_are_refused(tmp_path):
    _fake, s = _session(tmp_path)
    with pytest.raises(ValueError):
        s.project("../escape")
    with pytest.raises(ValueError):
        H.Session(s.api, b"short", tmp_path)
    ph = s.project(PID, tmp_path / "proj", exclusions=["*.tmp"])
    assert (ph.base / "exclusions.json").exists() and str(ph.base).startswith(str(tmp_path / "support"))
    kept = s.project(PID, tmp_path / "proj").exclusions.patterns                  # kept for the later ops
    assert "*.tmp" in kept and "node_modules/" in kept and ".git/" in kept           # added to the defaults
    with pytest.raises(ValueError):
        s.project(PID, workspace=tmp_path / "support" / "workspace")                 # the root, not a project folder
    with pytest.raises(ValueError):
        s.project(PID, workspace=tmp_path / "other" / "orbit")
    assert H.engine_mode("m3") == "M3" and H.engine_mode("x") is None and H.decode_dedup_key(
        base64.b64encode(KEY).decode()) == KEY
