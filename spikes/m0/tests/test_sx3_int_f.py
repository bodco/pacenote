"""PB-122-int-F: fixes from the GUI test of 17.12 on Pacenote Dev (one M2 call whose files never left the Mac).

BUG A: server v0.22.0 refuses every call kind (transcript, notes, recording and its metadata) without the server id of
its call. The fake server here enforces that rule (`strict_calls`), the way v0.22.0 does, and the host takes the id from
the call's sync record. BUG B: every file the app writes in a call's `.work/` is a member of the call's archive or
explicitly excluded (lock files, voice prints), and an unchanged archive is never uploaded again. BUG C is the app side
(WorkspaceService.registerKnownCalls, CoreChecks IntF); the end-to-end test here registers the late files the same way.

Synthetic data only: the placeholder hosts of the contract, the names Mike and Emily, no real address, key or token."""
import json
import os
import re
import uuid
from pathlib import Path

import pytest

import test_sx3_classify as TC
from fake_objects_server import TOKEN, FakeObjectsServer
from livetips_m0 import call_layout as CL
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import archive as AR
from livetips_m0.sx3 import classify as C
from livetips_m0.sx3 import host as H
from livetips_m0.sx3.transfer import RetryPolicy
from livetips_m0.sx3.workspace import Workspace

APP = Path(__file__).resolve().parents[3]
PID = str(uuid.UUID(int=0x2222))
KEY = bytes(range(32))
FOLDER = "live/2026-12-17-weekly-sync"
STEM = "2026-12-17-1354-weekly-sync"
APPSTEM = STEM + ".app"
TRANSCRIPT = FOLDER + "/" + APPSTEM + ".md"
NOTES = FOLDER + "/" + APPSTEM + ".notes.md"
SYNC = FOLDER + "/.work/" + APPSTEM + ".sync.json"
RECORDING = "video/" + STEM + ".recording.m4a"
REC_META = "video/" + STEM + ".recording.json"
WORK = [FOLDER + "/.work/" + APPSTEM + s for s in (".tips.jsonl", ".clean.md", ".decision-register.json", ".notion.json",
                                                    ".outlang.json", ".prompts.json")]
LOCK = FOLDER + "/.work/" + APPSTEM + ".prompts.json.lock"
VOICES = FOLDER + "/.work/" + APPSTEM + ".voices.json"
QUALITY = FOLDER + "/.work/" + APPSTEM + ".quality.json"   # PB-367: a call is wiped only once this is confirmed


def _session(tmp_path, fake=None):
    fake = fake or FakeObjectsServer(strict_calls=True)
    api = A.SX3Api(fake.api, fake, lambda: TOKEN)
    return fake, H.Session(api, KEY, tmp_path / "support", retry=RetryPolicy(attempts=1, base_delay=0, poll_attempts=2,
                                                                              poll_delay=0), sleep=lambda s: None)


def _write(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _inits(fake):
    return [c for c in fake.calls if c[0] == "POST" and c[1] == "/v1/objects/init"]


def _sync_record(call_id, **extra):
    return json.dumps(dict({"schema": 1, "callID": call_id, "clientCallID": "mac-" + STEM}, **extra)).encode()


def call_files(transcript: Path):
    """WorkspaceService.callFiles for the call-folder layout: every file of the call folder (`.work/` included) and
    the call's recordings in `video/`, without lock files, Finder files and voice prints."""
    folder = transcript.parent
    out = [p for p in folder.rglob("*") if p.is_file()]
    video = CL.live_folder(transcript).parent / "video"
    out += [p for p in video.glob(STEM + ".recording*") if p.is_file()] if video.is_dir() else []
    keep = []
    for p in out:
        n = p.name
        if n.endswith(".lock") or n == ".DS_Store" or n.startswith("._") or n.lower().endswith(".voices.json"):
            continue
        keep.append(p)
    return sorted(keep)


def register(ws: Workspace, wsroot: Path, transcript: Path, call: str):
    """WorkspaceService.register: every path the manifest does not know yet becomes pending under the call's key."""
    have = ws.entries()
    added = []
    for p in call_files(transcript):
        rel = p.relative_to(wsroot).as_posix()
        if rel not in have:
            ws.mark_pending(rel, call=call)
            added.append(rel)
    return added


# ---------------------------------------------------------------- BUG A: the server id of the call

def test_the_fake_refuses_a_call_kind_without_its_call_as_v0_22_0_does(tmp_path):
    fake, s = _session(tmp_path)
    root = tmp_path / "proj"
    _write(root, TRANSCRIPT, b"[00:00:01] Mike (en): hello\n")
    ph = s.project(PID, root)
    from livetips_m0.sx3.transfer import UploadSpec
    tr = ph.transfer(ph.manifest("t.json"), "t")
    base = dict(manifest_key="k", source=root / TRANSCRIPT, project_id=PID, kind="transcript_app",
                dedup_key=KEY, rel_path=TRANSCRIPT)
    assert tr.upload(UploadSpec(**base)).reason == "invalid"                                   # 422 call_id
    assert tr.upload(UploadSpec(**dict(base, call_id=str(uuid.uuid4())))).reason == "not_found"   # no call row
    cid = fake.add_call(PID)
    assert tr.upload(UploadSpec(**dict(base, call_id=cid))).state == "confirmed"
    own = dict(base, manifest_key="o", kind="project_file", origin="own", call_id=cid)
    assert tr.upload(UploadSpec(**own)).reason == "invalid"                                    # a file kind has none


def test_server_call_id_follows_the_call_sync_record(tmp_path):
    root = tmp_path / "proj"
    cid = str(uuid.uuid4())
    for rel in (TRANSCRIPT, NOTES, RECORDING, REC_META):
        assert H.server_call_id(root, rel) is None                     # no record yet
    _write(root, SYNC, _sync_record(cid.upper()))
    for rel in (TRANSCRIPT, NOTES, RECORDING, REC_META, "video/" + STEM + ".recording-2.mp4"):
        assert H.server_call_id(root, rel) == cid, rel
    assert H.server_call_id(root, "live/2026-12-18-other/" + APPSTEM + ".md") is None   # another folder's name
    assert H.server_call_id(root, "Budget/plan.csv") is None
    _write(root, SYNC, _sync_record(""))
    assert H.server_call_id(root, TRANSCRIPT) is None                  # synced never: no id
    _write(root, SYNC, _sync_record(cid, removed=True))
    assert H.server_call_id(root, TRANSCRIPT) is None                  # deleted from the server on this Mac
    _write(root, SYNC, _sync_record(cid, deletedElsewhere=True))
    assert H.server_call_id(root, TRANSCRIPT) is None
    _write(root, SYNC, b"{broken")
    assert H.server_call_id(root, TRANSCRIPT) is None
    flat = tmp_path / "flat"
    _write(flat, "live/" + STEM + ".sync.json", _sync_record(cid))   # the legacy flat layout, the recorder's stem
    assert H.server_call_id(flat, "live/" + STEM + ".md") == cid and H.server_call_id(flat, RECORDING) == cid


def _m2_call(wsdir: Path, cid=None):
    """One M2 call in the workspace as the app writes it, with the call sync's record when `cid` is given."""
    _write(wsdir, TRANSCRIPT, b"[00:00:01] Mike (en): hello\n[00:00:04] Emily (en): hi\n")
    for rel in WORK:
        _write(wsdir, rel, ("work file " + rel.rsplit("/", 1)[-1] + "\n").encode())
    _write(wsdir, RECORDING, b"\x00\x01fake audio\x02" * 40)
    _write(wsdir, REC_META, json.dumps({"parts": [{"file": STEM + ".recording.m4a"}]}).encode())
    _write(wsdir, LOCK, b"")
    _write(wsdir, VOICES, b'{"voices": [[0.1, 0.2]]}')
    if cid:
        _write(wsdir, SYNC, _sync_record(cid))


def test_one_m2_call_end_to_end_register_upload_confirm_wipe(tmp_path):
    """The GUI test's call: registered at its start, notes written after the register, one pass, every file confirmed
    with the call's server id, the call wiped, the voice print and the lock file left alone."""
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    ws = Workspace(wsroot)
    cid = fake.add_call(PID)
    _m2_call(wsdir, cid)
    _write(wsdir, QUALITY, b'{"local": {}, "judge": {"state": "done"}}')   # PB-367: the quality run and judge
    key = "orbit/" + TRANSCRIPT                                        # WorkspaceService.callKey: the transcript's path
    first = register(ws, wsroot, wsdir / TRANSCRIPT, key)
    assert "orbit/" + LOCK not in first and "orbit/" + VOICES not in first
    _write(wsdir, NOTES, b"# Weekly sync\n- budget agreed with Emily\n")   # after the register (BUG C)
    assert register(ws, wsroot, wsdir / TRANSCRIPT, key) == ["orbit/" + NOTES]   # the pass's sweep finds it
    r = s.project(PID).upload_pending(wsdir)
    assert r["stopped"] is None and r["files"] == 0, r
    assert ws.entries() == {}                                          # every file confirmed, the call wiped
    assert (wsdir / VOICES).exists() and (wsdir / LOCK).exists()       # never registered, never touched
    live = [o for o in fake.objects.values() if o["state"] == "confirmed"]
    by_kind = {}
    for o in live:
        by_kind.setdefault(o["kind"], []).append(o)
    assert sorted(by_kind) == ["notes_app", "recording", "recording_meta", "transcript_app", "work_archive"]
    for kind in H.CALL_KINDS & set(by_kind):
        assert all(o["call_id"] == cid for o in by_kind[kind]), kind
    assert len(by_kind["work_archive"]) == 1 and by_kind["work_archive"][0]["call_id"] is None
    members = AR.unpack(fake_plain(fake, s, by_kind["work_archive"][0]["object_id"], tmp_path))
    assert set(members) == {n.rsplit("/", 1)[-1] for n in WORK + [SYNC, QUALITY]}  # .app.clean.md is in it (BUG B)


def fake_plain(fake, s, oid, tmp_path):
    out = s.project(PID).transfer(H._MemManifest(), None).download(oid, tmp_path / "dl", "a.zip", purpose="own")
    assert out.state == "downloaded", out
    return Path(out.path).read_bytes()


def test_a_call_not_synced_yet_stays_pending_with_no_request_then_goes(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    ws = Workspace(wsroot)
    _m2_call(wsdir)                                                    # the call sync has not run yet
    _write(wsdir, QUALITY, b'{"local": {}, "judge": {"state": "done"}}')   # PB-367: the quality run and judge
    _write(wsdir, NOTES, b"# Notes\n")
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["stopped"] is None and r["files"] == 4                    # transcript, notes, recording and its metadata
    assert r["waiting"] == 0 and r["not_synced"] == 4                  # PB-332: held, not what the 5 minute pass waits for
    sent = {o["kind"] for o in fake.objects.values()}
    assert not sent & H.CALL_KINDS                                     # no init for a call kind without its call
    side = json.loads((tmp_path / "support" / "sx3" / PID / "uploads.json").read_text())
    reasons = {k: e.get("last_reason") for k, e in side["entries"].items()}
    assert reasons["orbit/" + TRANSCRIPT] == H.CALL_NOT_SYNCED and reasons["orbit/" + RECORDING] == H.CALL_NOT_SYNCED
    pend = {k for k, e in ws.entries().items() if e["state"] == "pending"}
    assert {"orbit/" + x for x in (TRANSCRIPT, NOTES, RECORDING, REC_META)} <= pend
    n = len(_inits(fake))
    r = s.project(PID).upload_pending(wsdir)                           # still not synced: the same, nothing sent
    assert r["files"] == 4 and len(_inits(fake)) == n
    cid = fake.add_call(PID)
    _write(wsdir, SYNC, _sync_record(cid))                             # the call sync ran
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and ws.entries() == {}, r
    assert all(o["call_id"] == cid for o in fake.objects.values() if o["kind"] in H.CALL_KINDS and o["state"] == "confirmed")


# ---------------------------------------------------------------- BUG B: the .work names and the re-upload

def _lt_suffixes():
    """Every suffix `recorder/bin` passes to its `sc` helper (lt, read_delta.py), the prep copies of `lt` included."""
    found = set()
    for p in sorted((APP / "recorder" / "bin").iterdir()):
        if not p.is_file() or p.suffix not in ("", ".py"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        found |= set(re.findall(r"\bsc\(\s*[A-Za-z_][A-Za-z_0-9.\[\]: -]*,\s*\"(\.[^\"{}]+)\"\s*\)", text))
        for m in re.finditer(r"^\s*exts = \(([^)]*)\)", text, re.M):
            found |= set(re.findall(r"\"(\.[^\"]+)\"", m.group(1)))
        found |= set(re.findall(r"^PREP_USAGE = \"(\.[^\"]+)\"", text, re.M))
    return found


def test_every_work_name_the_app_writes_is_in_the_archive_or_excluded():
    """A test that lists every `.work` name the app writes: the suffixes the Swift and Python writers pass to their
    sidecar helpers (the classify scan) plus `recorder/bin`'s `sc`, each written with the app's and the recorder's
    stem. Each one is Pacenote's (a member of the call's archive) or explicitly excluded (a voice print, a lock)."""
    found, problems = TC.written_suffixes(TC._real_sources())
    assert problems == []
    lt = _lt_suffixes()
    for must in (".clean.md", ".state.json", ".late.jsonl", ".polls.jsonl", ".state.lock", ".tips.jsonl"):
        assert must in lt, "the recorder/bin scan lost " + must
    for must in (".decision-register.json", ".notion.json", ".outlang.json", ".prompts.json", ".sync.json"):
        assert must in found or ".app" + must in found or must in lt, "the scan lost " + must
    bad = []
    for suffix in sorted(found | lt):
        for stem in (APPSTEM, STEM):
            name = stem + suffix
            if CL.visible(name):
                continue                                               # on top of the call folder, not in .work
            rel = FOLDER + "/.work/" + name
            if suffix.endswith(".lock"):
                if not H.never_sent(rel):
                    bad.append(rel + " (a lock that would be sent)")
                continue
            c = C.classify(rel)
            if H.never_sent(rel):
                if c.sidecar_class != C.CLASS_MAC_ONLY:
                    bad.append(rel + " (excluded but not mac_only)")
                continue
            if (c.kind, c.origin, c.sidecar_class) != ("work_archive", C.ORIGIN_PACENOTE, C.CLASS_UPLOAD):
                bad.append("{} -> {}".format(rel, c))
        for lock in (FOLDER + "/.work/" + APPSTEM + suffix + ".lock",):
            if not H.never_sent(lock):
                bad.append(lock + " (a lock that would be sent)")
    assert bad == [], "a .work name the app writes is neither in the archive nor excluded"


def test_a_lock_outside_a_call_work_folder_is_the_persons_file():
    assert not H.never_sent("yarn.lock") and not H.never_sent("live/notes.lock") and H.never_sent(LOCK)
    assert C.classify("yarn.lock").origin == C.ORIGIN_OWN


def test_an_unchanged_archive_is_not_uploaded_again(tmp_path):
    """A unit whose members do not all confirm (here a person's file in `.work/`) once uploaded one archive revision
    per pass (38 in three hours in the GUI test). Same bytes: no new revision, no request to init."""
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    ws = Workspace(wsroot)
    key = "orbit/" + TRANSCRIPT
    for rel, data in {WORK[0]: b'{"tip": 1}\n', FOLDER + "/.work/emily-scratch.txt": b"Emily's scratch\n"}.items():
        ws.mark_pending("orbit/" + rel, call=key)
        ws.write_bytes("orbit/" + rel, data)
    for _ in range(3):
        r = s.project(PID).upload_pending(wsdir)
        assert r["stopped"] is None
    arch = [o for o in fake.objects.values() if o["kind"] == "work_archive"]
    assert len(arch) == 1 and arch[0]["state"] == "confirmed", [o["rev"] for o in arch]
    assert len(_inits(fake)) == 1
    assert ws.entries()["orbit/" + WORK[0]]["state"] == "confirmed"
    assert ws.entries()["orbit/" + FOLDER + "/.work/emily-scratch.txt"]["state"] == "pending"   # never in the archive
    _write(wsdir, WORK[0], b'{"tip": 2}\n')                            # new bytes: a new revision, once
    ws.mark_pending("orbit/" + WORK[0], call=key)
    s.project(PID).upload_pending(wsdir)
    s.project(PID).upload_pending(wsdir)
    arch = [o for o in fake.objects.values() if o["kind"] == "work_archive"]
    assert sorted(o["rev"] for o in arch) == [1, 2] and len(_inits(fake)) == 2


def test_an_archive_the_server_lost_is_uploaded_again(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    ws = Workspace(wsroot)
    key = "orbit/" + TRANSCRIPT
    for rel, data in {WORK[0]: b"{}\n", FOLDER + "/.work/emily-scratch.txt": b"x\n"}.items():
        ws.mark_pending("orbit/" + rel, call=key)
        ws.write_bytes("orbit/" + rel, data)
    s.project(PID).upload_pending(wsdir)
    oid = next(o["object_id"] for o in fake.objects.values() if o["kind"] == "work_archive")
    assert s.api.delete_object(oid)
    # PB-332: the scratch file is held (never in an archive), so the next pass that builds the archive is the one after a
    # member is pending again; the deleted object must not stand for the same bytes then
    ws.mark_pending("orbit/" + WORK[0], call=key)
    s.project(PID).upload_pending(wsdir)
    live = [o for o in fake.objects.values() if o["kind"] == "work_archive" and o["state"] == "confirmed"]
    assert len(live) == 1 and live[0]["object_id"] != oid           # a deleted object never stands for the bytes


# ---------------------------------------------------------------- BUG A in the migration (M1 -> M2)

def _m1_project(root, cid=None):
    _write(root, TRANSCRIPT, b"[00:00:01] Mike (en): hello\n")
    _write(root, NOTES, b"# Notes\n")
    _write(root, WORK[0], b"{}\n")
    _write(root, WORK[1], b"[00:00:01] Mike (en): hello\n")
    _write(root, LOCK, b"")
    _write(root, RECORDING, b"\x00\x01fake audio\x02" * 40)
    _write(root, REC_META, json.dumps({"parts": [{"file": STEM + ".recording.m4a"}]}).encode())
    _write(root, "Budget/plan.csv", b"item,cost\n")
    _write(root, "yarn.lock", b"# a person's lock file\n")
    if cid:
        _write(root, SYNC, _sync_record(cid))


def test_the_migration_sends_the_call_id_and_skips_work_locks(tmp_path):
    fake, s = _session(tmp_path)
    root = tmp_path / "Orbit"
    cid = fake.add_call(PID)
    _m1_project(root, cid)
    r = s.project(PID, root).migration().run()
    assert r.status == "done", (r.status, r.reason, r.pending)
    conf = [o for o in fake.objects.values() if o["state"] == "confirmed"]
    assert {o["kind"] for o in conf if o["call_id"] == cid} == {"transcript_app", "notes_app", "recording", "recording_meta"}
    assert all(o["call_id"] is None for o in conf if o["kind"] not in H.CALL_KINDS)
    assert {o["rel_path"] for o in conf if o["kind"] == "project_file"} == {"Budget/plan.csv", "yarn.lock"}
    man = json.loads((tmp_path / "support" / "sx3" / PID / "migration.json").read_text())
    assert LOCK not in man["entries"]


def test_a_migration_item_of_a_call_with_no_server_row_stays_pending_with_its_reason(tmp_path):
    fake, s = _session(tmp_path)
    root = tmp_path / "Orbit"
    _m1_project(root)                                                  # sync was off in M1: no call row
    m = s.project(PID, root).migration()
    r = m.run()
    assert r.status == "incomplete"
    rep = m.report(r)                                                  # PB-438: one call, named once, its recording too
    assert rep["reason"] == "calls_not_synced" and rep["call_files"] == 4 and len(rep["calls"]) == 1, rep
    assert {TRANSCRIPT, NOTES, RECORDING, REC_META} <= set(r.pending)
    assert not {o["kind"] for o in fake.objects.values()} & H.CALL_KINDS   # never sent without its call
    man = json.loads((tmp_path / "support" / "sx3" / PID / "migration.json").read_text())
    assert all(man["entries"][k]["last_reason"] == H.CALL_NOT_SYNCED for k in (TRANSCRIPT, NOTES, RECORDING, REC_META))
    assert man["entries"]["Budget/plan.csv"]["state"] == "confirmed"
    assert r.call_not_synced == sorted([TRANSCRIPT, NOTES, RECORDING, REC_META])
