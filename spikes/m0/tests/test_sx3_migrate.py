"""PB-122 engine-T8 (SX3 spec 8.2 steps 1-2, spec 6 items 1, 2, 5): the migration upload loop per project.

Failing first (the row): a kill at every step resumes; a file added during the run joins the manifest; a missing local
recording with a Drive id yields `needs_fetch` and stays `pending`.

The kill is simulated in-process, as in the engine-T6 harness: a `BaseException` raised at one numbered step (before and
after every manifest write, before and after the server takes an upload), so no `except Exception` of the code eats it.
The inventory, archive builder and uploader are fakes with the shapes of engine-T4, T2 and T6."""
import hashlib
import json
import os
import sys
from types import SimpleNamespace

import pytest

from livetips_m0.sx3 import classify as C
from livetips_m0.sx3 import migrate as M
from livetips_m0.sx3.workspace import ManifestError

CALL = "live/2026-11-05-weekly-sync"


class Kill(BaseException):
    """Stands in for a process kill."""


class Switch:
    def __init__(self):
        self.points = 0
        self.at = None

    def step(self):
        self.points += 1
        if self.at is not None and self.points == self.at:
            raise Kill("point {}".format(self.points))


# ---------------------------------------------------------------------------------------------------------- fakes

def fake_inventory(root):
    """The engine-T4 `Entry` shape, by suffix only (enough for the loop)."""
    out = []
    for dp, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/")
            work = "/.work/" in "/" + rel
            kind = "recording" if f.endswith((".mp4", ".m4a")) else ("work_archive" if work else "transcript")
            out.append(SimpleNamespace(rel=rel, size=os.path.getsize(os.path.join(dp, f)), kind=kind,
                                       origin="pacenote",
                                       sidecar_class="mac_only" if f.endswith(".voices.json") else
                                       ("upload" if work else None),
                                       needs_split=f.endswith(".speakers.json")))
    return out


def fake_build_archives(root, call_folder):
    """One archive per call folder with the speakers split applied (vectors stay out), like engine-T2."""
    base = os.path.join(root, *call_folder.split("/"), ".work")
    members, packed = [], {}
    for f in sorted(os.listdir(base)):
        if f.endswith(".voices.json") or not os.path.isfile(os.path.join(base, f)):
            continue
        raw = open(os.path.join(base, f), "rb").read()
        if f.endswith(".speakers.json"):
            doc = json.loads(raw)
            doc.pop("vectors", None)
            raw = json.dumps(doc, sort_keys=True).encode()
        packed[f] = raw.decode("utf-8")
        members.append("{}/.work/{}".format(call_folder, f))
    if not members:
        return []
    data = json.dumps(packed, sort_keys=True).encode()
    return [SimpleNamespace(rel=call_folder + "/call.work.zip", kind="work_archive", data=data, stripped=True,
                            members=tuple(members))]


class FakeServer:
    """Dedup by content hash per key (spec 6 item 6): an upload repeated after a kill makes no second object."""

    def __init__(self, switch=None):
        self.switch = switch
        self.objects = {}            # key -> bytes
        self.calls = []              # UploadItem
        self.answer = {}             # key -> forced state
        self.on_upload = None

    def __call__(self, item):
        self.calls.append(item)
        if self.on_upload:
            self.on_upload(item)
        if self.switch:
            self.switch.step()
        forced = self.answer.get(item.key)
        if forced:
            state, _, reason = forced.partition(":")
            return SimpleNamespace(state=state, reason=reason or ("server_error" if state == "pending" else "flagged"),
                                   object_id=None)
        data = item.data if item.data is not None else item.source.read_bytes()
        self.objects[item.key] = data
        if self.switch:
            self.switch.step()
        return SimpleNamespace(state="confirmed", reason=None,
                               object_id="o-" + hashlib.sha256(data).hexdigest()[:12])


def project(tmp_path):
    root = tmp_path / "Orbit"
    (root / CALL / ".work").mkdir(parents=True)
    (root / "video").mkdir()
    (root / CALL / "2026-11-05-1430-weekly-sync.md").write_text("[00:00:01] Mike (en): hello\n", encoding="utf-8")
    (root / CALL / "2026-11-05-1430-weekly-sync.notes.md").write_text("notes", encoding="utf-8")
    (root / CALL / ".work" / "2026-11-05-1430-weekly-sync.speakers.json").write_text(
        json.dumps({"names": {"S1": "Mike"}, "vectors": {"S1": [0.1, 0.2]}}), encoding="utf-8")
    (root / CALL / ".work" / "2026-11-05-1430-weekly-sync.voices.json").write_text(json.dumps({"S1": [0.3]}), encoding="utf-8")
    (root / "video" / "2026-11-05-1430-weekly-sync.recording.mp4").write_bytes(b"\x00" * 64)
    (root / "lessons.md").write_text("lessons", encoding="utf-8")
    return root


def mig(tmp_path, root, server, **kw):
    kw.setdefault("build_archives", fake_build_archives)
    man = M.MigrationManifest(tmp_path / "state" / "migration-p1.json", project_root=root)
    return M.Migration("p1", root, man, inventory=fake_inventory, uploader=server, **kw)


def expected(root):
    files = {r.rel for r in fake_inventory(root) if r.sidecar_class != "mac_only"}
    return files


# ----------------------------------------------------------------------------- failing first 1: kill at every step

def _killing(tmp_path, switch, monkeypatch):
    real = M._atomic_write

    def write(path, data, tmp_dir=None):
        switch.step()
        real(path, data, tmp_dir)
        switch.step()
    monkeypatch.setattr(M, "_atomic_write", write)


def _check_after_kill(tmp_path, root, server):
    man = M.MigrationManifest(tmp_path / "state" / "migration-p1.json")
    ents = man.entries()                                  # always readable: old or new, never half
    for key, e in ents.items():
        if e.get("state") == "confirmed" and e.get("source") != "work":
            assert key in server.objects                  # nothing is confirmed that the server does not hold
    for f in root.rglob("*"):
        assert ".tmp-" not in f.name                      # the project folder is never written to


def test_kill_at_every_step_then_resume_completes(tmp_path, monkeypatch):
    clean = tmp_path / "clean"
    sw = Switch()
    _killing(clean, sw, monkeypatch)
    root = project(clean)
    r = mig(clean, root, FakeServer(sw)).run()
    assert r.status == "done"
    total = sw.points
    assert total > 10
    for k in range(1, total + 1):
        base = tmp_path / "k{}".format(k)
        root = project(base)
        snapshot = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        sw.points, sw.at = 0, k
        server = FakeServer(sw)
        with pytest.raises(Kill):
            mig(base, root, server).run()
        _check_after_kill(base, root, server)
        done_at_kill = {k2 for k2, e in M.MigrationManifest(base / "state" / "migration-p1.json").entries().items()
                        if e.get("state") == "confirmed" and e.get("source") == "file"}
        sent_before = len(server.calls)
        sw.points, sw.at = 0, None
        r = mig(base, root, server).run()                 # fresh objects, same manifest and server
        assert not done_at_kill & {i.key for i in server.calls[sent_before:]}, k   # resumed, not restarted
        assert r.status == "done", (k, r)
        assert set(r.confirmed) == expected(root), k
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == snapshot   # nothing local changed
        for key, data in server.objects.items():
            if key.endswith(".work.zip"):
                assert b"vectors" not in data
            else:
                assert data == (root / key).read_bytes()


# ------------------------------------------------------------------- failing first 2: a file added while it runs

def test_a_file_added_during_the_run_joins_the_manifest_and_is_uploaded(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    added = []

    def add_once(item):
        if not added:
            (root / "sources").mkdir()
            (root / "sources" / "pricing.md").write_text("added while running", encoding="utf-8")
            added.append(1)
    server.on_upload = add_once
    r = mig(tmp_path, root, server).run()
    assert r.status == "done"
    assert "sources/pricing.md" in r.confirmed
    assert server.objects["sources/pricing.md"] == b"added while running"
    assert r.passes >= 2


def test_a_confirmed_file_changed_later_goes_back_to_pending_and_uploads_again(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    assert mig(tmp_path, root, server).run().status == "done"
    (root / "lessons.md").write_text("lessons, longer now", encoding="utf-8")
    m = mig(tmp_path, root, server)
    r = m.run()
    assert r.status == "done"
    assert server.objects["lessons.md"] == b"lessons, longer now"
    assert m.manifest.get("lessons.md")["replaces"].startswith("o-")


def test_a_file_changed_during_its_upload_stays_pending(tmp_path):
    root = project(tmp_path)
    server = FakeServer()

    def change(item):
        if item.key == "lessons.md" and not server.objects.get("lessons.md"):
            (root / "lessons.md").write_text("edited during the upload, longer", encoding="utf-8")
    server.on_upload = change
    m = mig(tmp_path, root, server, max_passes=1)
    r = m.run()
    assert "lessons.md" in r.pending
    assert m.manifest.get("lessons.md")["last_reason"] == "changed_during_upload"
    server.on_upload = None
    assert mig(tmp_path, root, server).run().status == "done"
    assert server.objects["lessons.md"] == b"edited during the upload, longer"


# ------------------------------------------------------------ failing first 3: a missing recording with a Drive id

def _drive_meta(root, *parts):
    (root / "video" / "2026-11-05-1430-weekly-sync.recording.json").write_text(json.dumps({
        "schema": 1, "title": "Weekly sync", "project": "Orbit",
        "parts": [dict(file=f, kind="video", started="2026-11-05T14:30:00Z", driveID=d) for f, d in parts]}), encoding="utf-8")


def test_a_missing_recording_with_a_drive_id_yields_needs_fetch_and_stays_pending(tmp_path):
    root = project(tmp_path)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.recording.mp4", "drive-file-1"),
                ("2026-11-05-1430-weekly-sync.recording-2.mp4", "drive-file-2"))
    events = []
    server = FakeServer()
    m = mig(tmp_path, root, server, events=lambda name, **f: events.append((name, f)))
    r = m.run()
    gone = "video/2026-11-05-1430-weekly-sync.recording-2.mp4"
    assert r.status == "incomplete"                      # never done while a fetch is owed
    assert r.needs_fetch == [gone] and gone in r.pending
    e = m.manifest.get(gone)
    assert e["state"] == "pending" and e["needs_fetch"] is True and e["drive_file_id"] == "drive-file-2"
    fetch = [f for n, f in events if n == M.EVENT_NEEDS_FETCH]
    assert fetch and fetch[0]["rel"] == gone and fetch[0]["drive_file_id"] == "drive-file-2"
    assert fetch[0]["kind"] == "recording" and fetch[0]["project_id"] == "p1"
    assert gone not in server.objects
    assert "video/2026-11-05-1430-weekly-sync.recording.mp4" in r.confirmed   # the local part uploads as usual
    # a second run asks again and keeps it pending (never skipped)
    r2 = mig(tmp_path, root, server).run()
    assert r2.needs_fetch == [gone]


def test_the_fetched_file_is_handed_back_and_confirmed(tmp_path):
    root = project(tmp_path)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.recording-2.mp4", "drive-file-2"))
    server = FakeServer()
    m = mig(tmp_path, root, server)
    m.run()
    gone = "video/2026-11-05-1430-weekly-sync.recording-2.mp4"
    ws = tmp_path / "workspace" / "p1" / gone
    ws.parent.mkdir(parents=True)
    ws.write_bytes(b"from drive")
    assert m.fetched("lessons.md", ws) is False          # not waiting for a fetch
    assert m.fetched(gone, tmp_path / "nope") is False
    assert m.fetched(gone, ws) is True
    r = mig(tmp_path, root, server).run()
    assert r.status == "done" and gone in r.confirmed
    assert server.objects[gone] == b"from drive"
    assert not (root / gone).exists()                    # nothing is written into the project folder


def test_a_missing_transcript_with_a_drive_copy_yields_needs_fetch(tmp_path):
    root = project(tmp_path)
    (root / CALL / ".work" / "2026-11-05-1500-retro.drive.json").write_text(json.dumps({"fileID": "drive-t-1"}), encoding="utf-8")
    server = FakeServer()
    r = mig(tmp_path, root, server).run()
    assert r.needs_fetch == [CALL + "/2026-11-05-1500-retro.md"]


def test_malformed_drive_metadata_never_raises_and_a_name_with_a_separator_is_refused(tmp_path):
    root = project(tmp_path)
    (root / "video" / "a.recording.json").write_text("{not json", encoding="utf-8")
    (root / "video" / "b.recording.json").write_text(json.dumps({"parts": "x"}), encoding="utf-8")
    (root / "video" / "c.recording.json").write_text(json.dumps({"parts": [
        {"file": "../../etc/passwd", "driveID": "d1"}, {"file": "..", "driveID": "d2"}, 7,
        {"file": "ok.mp4", "driveID": ""}]}), encoding="utf-8")
    (root / "lessons.drive.json").write_bytes(b"\xff\xfe")   # not a Pacenote sidecar (not in .work/): no claim
    r = mig(tmp_path, root, FakeServer()).run()
    assert r.needs_fetch == []
    assert r.status == "done"                            # none of these is a Pacenote metadata name


def test_an_unreadable_pacenote_recording_json_blocks_done_until_it_is_repaired(tmp_path):
    root = project(tmp_path)
    meta = root / "video" / "2026-11-05-1430-weekly-sync.recording.json"
    meta.write_text("{not json", encoding="utf-8")
    m = mig(tmp_path, root, FakeServer())
    r = m.run()
    # it may name a recording that exists only in Drive: reported, never `done`
    assert r.refused == ["video/2026-11-05-1430-weekly-sync.recording.json (unreadable metadata)"]
    assert r.status == "incomplete"
    meta.write_text(json.dumps({"parts": []}), encoding="utf-8")
    assert m.run().status == "done"                      # repaired: the same Migration no longer refuses it


def test_unreadable_drive_metadata_of_a_call_blocks_done_and_is_told(tmp_path):
    root = project(tmp_path)
    (root / CALL / ".work" / "2026-11-05-1430-weekly-sync.drive.json").write_text("{cut", encoding="utf-8")
    events = []
    r = mig(tmp_path, root, FakeServer(), events=lambda n, **f: events.append((n, f.get("rel")))).run()
    rel = CALL + "/.work/2026-11-05-1430-weekly-sync.drive.json"
    assert r.status == "incomplete" and r.refused == [rel + " (unreadable metadata)"]
    assert (M.EVENT_BAD_METADATA, rel) in events


# --------------------------------------------------------------------------------------- privacy: .work and voices

def test_a_split_file_never_reaches_the_uploader_raw_and_voice_prints_never_leave(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    r = mig(tmp_path, root, server).run()
    assert r.status == "done"
    for item in server.calls:
        assert "/.work/" not in "/" + item.rel           # only the archive, never a raw .work file
        assert not item.rel.endswith((".speakers.json", ".voices.json"))
    archive = server.objects[CALL + "/call.work.zip"]
    assert b"vectors" not in archive and b"Mike" in archive
    assert not any(k.endswith(".voices.json") for k in M.MigrationManifest(
        tmp_path / "state" / "migration-p1.json").entries())


RENAMED = "live/2026-11-04-weekly-sync"         # renamed by the person: folder date no longer matches the file stem
OWN_UNDER_WORK = (
    RENAMED + "/.work/2026-11-05-1430-weekly-sync.speakers.json",
    "live/Misc/.work/2026-11-05-1430-weekly-sync.voices.json",
    "live/Misc/.work/notes.bin",
    "live/Misc/stray.voices.json",
    "live/Misc/stray.speakers.json",
)


def _own_under_work(root):
    """What the real engine-T4 classifier returns for files it does not recognise (`_OWN`): kind `project_file`,
    origin `own`, no `sidecar_class`, no `needs_split`, even under `.work/` and even for voice prints."""
    for rel in OWN_UNDER_WORK:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"names": {"S1": "Emily"}, "vectors": {"S1": [0.5, 0.6]}}), encoding="utf-8")

    def inv(r):
        out = [e for e in fake_inventory(r) if e.rel not in OWN_UNDER_WORK]
        return out + [SimpleNamespace(rel=rel, size=1, kind="project_file", origin="own", sidecar_class=None,
                                      needs_split=False) for rel in OWN_UNDER_WORK]
    return inv


def _assert_nothing_raw(server, man):
    for item in server.calls:
        if item.source is not None:                      # a raw file, not built bytes
            assert ".work" not in item.rel.split("/")[:-1], item.rel
            assert not item.rel.endswith((".speakers.json", ".voices.json")), item.rel
    for data in server.objects.values():
        assert b"vectors" not in data and b"0.5" not in data
    assert not any(k.endswith(".voices.json") for k in man.entries())


@pytest.mark.parametrize("builder", [fake_build_archives, None])
def test_an_unrecognised_file_under_work_or_a_voice_print_never_reaches_the_uploader_raw(tmp_path, builder):
    root = project(tmp_path)
    inv = _own_under_work(root)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    server = FakeServer()

    def like_t2(r, unit):                                # the real T2 packs only files T4 classifies as upload files:
        return fake_build_archives(r, unit) if unit == CALL else []   # nothing of a renamed or non-call folder
    r = M.Migration("p1", root, man, inventory=inv, uploader=server,
                    build_archives=like_t2 if builder else None).run()
    _assert_nothing_raw(server, man)
    assert r.status != "done"                            # unpacked .work files stay pending, never sent raw
    assert RENAMED + "/.work/2026-11-05-1430-weekly-sync.speakers.json" in r.pending
    assert "live/Misc/stray.speakers.json" in r.pending


def test_a_work_path_recorded_as_a_raw_file_by_an_older_run_is_rerouted(tmp_path):
    root = project(tmp_path)
    inv = _own_under_work(root)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    for rel in OWN_UNDER_WORK:                           # what round 1 wrote for T4's `_OWN` under .work/
        man.update(rel, state="pending", kind="project_file", origin="own", source="file", unit=None,
                   call=M.call_folder_of(rel), size=1, mtime_ns=1)
    server = FakeServer()
    r = M.Migration("p1", root, man, inventory=inv, uploader=server, build_archives=None).run()
    _assert_nothing_raw(server, man)
    sp = RENAMED + "/.work/2026-11-05-1430-weekly-sync.speakers.json"
    assert man.get(sp)["source"] == M.SOURCE_WORK and man.get(sp)["unit"] == RENAMED
    # PB-438: a name Pacenote does not know stays on this computer: the older entry is dropped, the file is counted
    assert man.get("live/Misc/.work/notes.bin") is None and r.kept_here == ["live/Misc/.work/notes.bin"]
    assert (root / "live/Misc/.work/notes.bin").is_file()
    assert r.status == "incomplete"


PAGE = CALL + "/.work/web/example.com/example-com-pricing.txt"


def _with_page(root):
    p = root / PAGE
    p.parent.mkdir(parents=True)
    p.write_text("pricing page", encoding="utf-8")

    def inv(r):                                          # engine-T4: kind web_pages, no sidecar class
        return [SimpleNamespace(rel=e.rel, size=e.size, kind="web_pages", origin="pacenote", sidecar_class=None,
                                needs_split=False) if e.rel == PAGE else e for e in fake_inventory(r)]
    return inv


def test_a_researched_page_goes_as_its_own_built_object_and_again_after_an_edit(tmp_path):
    root = project(tmp_path)
    inv = _with_page(root)

    def builder(r, unit):                                # engine-T2 upload_objects: the page byte for byte, own path
        objs = fake_build_archives(r, unit)
        if unit == CALL:
            objs.append(SimpleNamespace(rel=PAGE, kind="web_pages", data=(r / PAGE).read_bytes(), stripped=False,
                                        members=(PAGE,)))
        return objs
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    server = FakeServer()
    r = M.Migration("p1", root, man, inventory=inv, uploader=server, build_archives=builder).run()
    assert r.status == "done" and PAGE in r.confirmed
    assert all(i.source is None for i in server.calls if i.key == PAGE)
    (root / PAGE).write_text("pricing page, updated", encoding="utf-8")
    r = M.Migration("p1", root, man, inventory=inv, uploader=server, build_archives=builder).run()
    assert r.status == "done" and PAGE in r.confirmed
    assert server.objects[PAGE] == b"pricing page, updated"


def test_a_researched_page_the_builder_leaves_out_stays_pending_and_never_goes_raw(tmp_path):
    root = project(tmp_path)
    inv = _with_page(root)                               # T2 `unassigned`: a folder with more than one call
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    server = FakeServer()
    r = M.Migration("p1", root, man, inventory=inv, uploader=server, build_archives=fake_build_archives).run()
    assert r.status == "incomplete" and PAGE in r.pending
    assert man.get(PAGE)["last_reason"] == "not_packed"
    assert all(i.key != PAGE for i in server.calls)


def test_drive_metadata_never_asks_for_a_voice_print_or_a_work_file(tmp_path):
    root = project(tmp_path)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.voices.json", "drive-v"))
    web = root / CALL / ".work" / "web" / "example.com"
    web.mkdir(parents=True)
    (web / "example-com-page.drive.json").write_text(json.dumps({"fileID": "drive-w"}), encoding="utf-8")
    events = []
    server = FakeServer()
    m = mig(tmp_path, root, server, events=lambda n, **f: events.append(f.get("rel")))
    r = m.run()
    assert r.needs_fetch == [] and events == []
    _assert_nothing_raw(server, m.manifest)


def test_without_an_archive_builder_work_files_stay_pending(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    m = mig(tmp_path, root, server, build_archives=None)
    r = m.run()
    sp = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json"
    assert r.status == "incomplete" and sp in r.pending
    assert m.manifest.get(sp)["last_reason"] == "no_builder"
    assert all("/.work/" not in "/" + i.rel for i in server.calls)


def test_a_failed_archive_upload_keeps_its_members_pending(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    server.answer[CALL + "/call.work.zip"] = "pending"
    m = mig(tmp_path, root, server)
    r = m.run()
    sp = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json"
    assert sp in r.pending and m.manifest.get(sp)["last_reason"] == "archive_pending"


# -------------------------------------------------------------------------------------------------------- order

def test_text_before_recordings_and_upcoming_calls_first(tmp_path):
    root = project(tmp_path)
    other = "live/2026-12-20-kickoff"
    (root / other).mkdir(parents=True)
    (root / other / "2026-12-20-0900-kickoff.md").write_text("kickoff", encoding="utf-8")
    server = FakeServer()
    mig(tmp_path, root, server, upcoming_calls=[other]).run()
    order = [i.rel for i in server.calls]
    rec = order.index("video/2026-11-05-1430-weekly-sync.recording.mp4")
    assert rec == len(order) - 1                         # the recording last, after every text file
    assert order[0] == other + "/2026-12-20-0900-kickoff.md"   # the upcoming call's files first


def test_projects_with_upcoming_calls_go_first_soonest_first():
    now = 1_000.0
    got = M.order_projects(["a", "b", "c", "d"], {"b": now + 500, "c": now + 100, "d": now - 10}, now=now)
    assert got == ["c", "b", "a", "d"]


# -------------------------------------------------------------------------------------------------------- pause

@pytest.mark.parametrize("cond,reason", [
    ({"call_active": True}, "call"),
    ({"metered": True}, "metered"),
    ({"battery_percent": 15, "on_battery": True}, "battery"),
    ({"battery_percent": 15}, "battery"),
])
def test_paused_before_any_upload(tmp_path, cond, reason):
    root = project(tmp_path)
    server = FakeServer()
    r = mig(tmp_path, root, server, conditions=lambda: cond).run()
    assert r.status == "paused" and r.reason == reason
    assert server.calls == []
    assert r.pending                                     # the inventory is in the manifest for the resume


def test_charging_under_20_percent_does_not_pause(tmp_path):
    root = project(tmp_path)
    r = mig(tmp_path, root, FakeServer(),
            conditions=lambda: {"battery_percent": 15, "on_battery": False}).run()
    assert r.status == "done"


def test_an_unreadable_condition_pauses(tmp_path):
    def broken():
        raise RuntimeError("no power source info")
    r = mig(tmp_path, project(tmp_path), FakeServer(), conditions=broken).run()
    assert r.status == "paused" and r.reason == "conditions_unknown"


def test_a_call_starting_mid_run_pauses_and_a_restart_resumes(tmp_path):
    root = project(tmp_path)
    state = {"call": False}
    server = FakeServer()

    def start_call(item):
        state["call"] = True
    server.on_upload = start_call
    first = mig(tmp_path, root, server, conditions=lambda: {"call_active": state["call"]}).run()
    assert first.status == "paused" and len(server.calls) == 1
    assert server.calls[0].should_pause() == "call"      # the uploader can stop between parts
    state["call"] = False
    server.on_upload = None
    r = mig(tmp_path, root, server, conditions=lambda: {"call_active": state["call"]}).run()
    assert r.status == "done"


# ------------------------------------------------------------------------------------------- manifest and runner

def test_flagged_and_failed_uploads_stay_pending(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    server.answer["lessons.md"] = "flagged"
    server.answer[CALL + "/2026-11-05-1430-weekly-sync.notes.md"] = "pending"
    r = mig(tmp_path, root, server).run()
    assert r.flagged == ["lessons.md"] and "lessons.md" in r.pending
    assert CALL + "/2026-11-05-1430-weekly-sync.notes.md" in r.pending
    n = len(server.calls)
    mig(tmp_path, root, server).run()
    assert "lessons.md" not in [i.key for i in server.calls[n:]]   # a flagged file is never retried by itself


def test_the_manifest_must_live_outside_the_project(tmp_path):
    root = project(tmp_path)
    with pytest.raises(ValueError):
        M.MigrationManifest(root / ".pacenote-migration.json", project_root=root)


def test_an_unreadable_manifest_raises_and_is_not_reset(tmp_path):
    p = tmp_path / "state" / "migration-p1.json"
    p.parent.mkdir()
    p.write_text("{half", encoding="utf-8")
    with pytest.raises(ManifestError):
        mig(tmp_path, project(tmp_path), FakeServer()).run()
    assert p.read_text(encoding="utf-8") == "{half"


def test_the_manifest_is_the_transfer_manifest_port(tmp_path):
    man = M.MigrationManifest(tmp_path / "m.json")
    assert man.get("a") is None
    man.update("a", state="pending", awaiting_object_id="o1")
    man.update("a", state="confirmed", awaiting_object_id=None)
    assert man.get("a") == {"state": "confirmed", "awaiting_object_id": None}


def test_an_account_wide_refusal_stops_the_run(tmp_path):
    root = project(tmp_path)
    server = FakeServer()
    first = CALL + "/2026-11-05-1430-weekly-sync.md"
    server.answer[first] = "pending:quota"
    r = mig(tmp_path, root, server).run()
    assert r.status == "stopped" and r.reason == "quota"
    assert server.calls[-1].key == first                 # no other file is tried after a full quota
    assert len(server.calls) < len(expected(root))


def test_an_upload_awaiting_its_read_back_is_handed_over_with_its_object_id(tmp_path):
    root = project(tmp_path)
    m = mig(tmp_path, root, FakeServer(), max_passes=1, conditions=lambda: {"call_active": True})
    m.run()                                              # inventory only, paused before any upload
    rec = "video/2026-11-05-1430-weekly-sync.recording.mp4"
    m.manifest.update(rec, awaiting_object_id="o-await")  # what engine-T6 leaves after a 202
    server = FakeServer()
    mig(tmp_path, root, server).run()
    item = [i for i in server.calls if i.key == rec][0]
    assert item.awaiting_object_id == "o-await"          # the adapter calls check_verification, not upload


def test_a_file_changed_while_awaiting_its_read_back_uploads_the_new_bytes(tmp_path):
    root = project(tmp_path)
    m = mig(tmp_path, root, FakeServer(), max_passes=1, conditions=lambda: {"call_active": True})
    m.run()
    m.manifest.update("lessons.md", awaiting_object_id="o-old")
    (root / "lessons.md").write_text("lessons, edited after the 202", encoding="utf-8")
    server = FakeServer()
    assert mig(tmp_path, root, server).run().status == "done"
    item = [i for i in server.calls if i.key == "lessons.md"][0]
    assert item.awaiting_object_id is None               # the old revision is dead: upload, not check_verification
    assert server.objects["lessons.md"] == b"lessons, edited after the 202"


def test_needs_fetch_is_told_once_per_run(tmp_path):
    root = project(tmp_path)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.recording-2.mp4", "drive-file-2"))
    server = FakeServer()
    server.on_upload = lambda item: (root / "sources").mkdir(exist_ok=True) or \
        (root / "sources" / "x.md").write_text("new", encoding="utf-8")    # a second scan in the same run
    events = []
    r = mig(tmp_path, root, server, events=lambda n, **f: events.append(n)).run()
    assert r.passes >= 2 and events.count(M.EVENT_NEEDS_FETCH) == 1


def test_work_units_follow_the_folder_that_holds_work():
    assert M.work_unit(CALL + "/.work/a.speakers.json") == CALL
    assert M.work_unit("live/.work/a.speakers.json") == "live"          # the legacy flat layout
    assert M.work_unit(".work/a.json") is None and M.work_unit("lessons.md") is None
    assert M.call_folder_of("live/.work/a.json") is None


def test_a_work_file_without_a_call_folder_is_pending_with_a_reason(tmp_path):
    root = project(tmp_path)
    (root / ".work").mkdir()
    (root / ".work" / "stray.facts.json").write_text("{}", encoding="utf-8")
    m = mig(tmp_path, root, FakeServer())
    r = m.run()
    assert r.status == "incomplete" and ".work/stray.facts.json" in r.pending
    assert m.manifest.get(".work/stray.facts.json")["last_reason"] == "no_call_folder"


@pytest.mark.skipif(sys.platform == "win32", reason="a file name with a colon: legal on macOS, refused by Windows")
def test_a_refused_path_is_reported_and_the_run_is_never_done(tmp_path):
    root = project(tmp_path)
    (root / "a:b.md").write_text("colon is legal on macOS", encoding="utf-8")

    def inv(r):
        return fake_inventory(r) + [SimpleNamespace(rel="../outside.md", size=1, kind="transcript",
                                                    origin="own", sidecar_class=None, needs_split=False)]
    man = M.MigrationManifest(tmp_path / "state" / "m.json")
    server = FakeServer()
    r = M.Migration("p1", root, man, inventory=inv, uploader=server, build_archives=fake_build_archives).run()
    assert r.refused == ["'../outside.md'"] and r.status == "incomplete"
    assert "a:b.md" in r.confirmed


def test_a_second_runner_is_busy(tmp_path):
    from livetips_m0 import filelock
    root = project(tmp_path)
    m = mig(tmp_path, root, FakeServer())
    with filelock.locked(str(m.manifest.path) + ".run", timeout=0) as f:
        assert f is not None
        assert m.run().status == "busy"


def test_a_server_copy_beside_its_original_is_never_pending_and_an_older_entry_is_dropped(tmp_path):
    """QA live (0.36.1): the stopped move had recorded the copy as pending; the next one must finish."""
    root = project(tmp_path)
    twins = [CALL + "/.work/2026-11-05-1430-weekly-sync.speakers (from server).json",
             CALL + "/.work/2026-11-05-1430-weekly-sync.speakers (from server 2).json"]
    for t in twins:
        (root / t).write_text("{}", encoding="utf-8")
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    man.update(twins[0], state="pending", kind="project_file", origin="own", source="work", unit=CALL, call=CALL,
               size=2, mtime_ns=1, last_reason="not_packed")
    server = FakeServer()
    r = M.Migration("p1", root, man, inventory=fake_inventory, uploader=server, build_archives=fake_build_archives).run()
    assert r.status == "done" and not set(twins) & set(man.entries())
    assert all((root / t).is_file() for t in twins)
    assert M.is_server_twin(twins[1]) and not M.is_server_twin("docs/plan (from server).md")
    assert not M.is_server_twin(CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json")


# ------------------------------------------------- PB-438: a move that stopped as "incomplete" for ever, no reason

def _pending_entry(man, rel, **extra):
    fields = dict(state="pending", kind="transcript", origin="pacenote", source="file", unit=None,
                  call=M.call_folder_of(rel), size=5, mtime_ns=1)
    fields.update(extra)
    man.update(rel, **fields)


def _files(root):
    return sorted((p.relative_to(root).as_posix(), p.read_bytes()) for p in root.rglob("*") if p.is_file())


def test_pb438_a_pending_entry_whose_file_is_gone_is_dropped_and_the_move_ends(tmp_path):
    """(a) QA live 27.12: migration.json kept an entry for a file the person removed; every Continue stopped again."""
    root = project(tmp_path)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    _pending_entry(man, CALL + "/2026-11-04-0900-old-call.md", last_reason="server_error")
    _pending_entry(man, "notes/gone.md")
    _pending_entry(man, CALL + "/.work/2026-11-04-0900-old-call.tips.jsonl", source="work", unit=CALL)
    gone_call = "live/2026-11-03-removed-call"                  # a call folder removed after its archive failed
    _pending_entry(man, gone_call + "/.work/2026-11-03-0900-removed-call.tips.jsonl", source="work", unit=gone_call)
    man.update(gone_call + "/call.work.zip", state="pending", source="archive", unit=gone_call, kind="work_archive",
               origin="pacenote", last_reason="server_error")
    before = _files(root)
    m = M.Migration("p1", root, man, inventory=fake_inventory, uploader=FakeServer(), build_archives=fake_build_archives)
    r = m.run()
    assert r.status == "done", r
    ents = man.entries()
    assert "notes/gone.md" not in ents and CALL + "/2026-11-04-0900-old-call.md" not in ents
    assert CALL + "/.work/2026-11-04-0900-old-call.tips.jsonl" not in ents
    assert not any(k.startswith(gone_call) for k in ents)
    assert _files(root) == before                               # nothing of the person changed
    v = m.verify(lambda oid: {"verified_at": 1, "wrapped_key": "k"}, lambda: True)
    assert v.ready, v.blockers                                  # the move really ends: verify passes too


def test_pb438_a_gone_file_that_was_on_the_server_or_waits_for_drive_is_never_dropped(tmp_path):
    root = project(tmp_path)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    _pending_entry(man, "notes/replaced.md", replaces="o-old")              # confirmed once: the server has an older one
    _pending_entry(man, "notes/reading.md", awaiting_object_id="o-wait")    # uploaded, waiting for its read-back
    man.update("notes/removed-after-move.md", state="confirmed", object_id="o-1", source="file", size=1, mtime_ns=1)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.recording-2.mp4", "drive-file-2"))
    r = M.Migration("p1", root, man, inventory=fake_inventory, uploader=FakeServer(),
                    build_archives=fake_build_archives).run()
    ents = man.entries()
    assert {"notes/replaced.md", "notes/reading.md", "notes/removed-after-move.md"} <= set(ents)
    assert "video/2026-11-05-1430-weekly-sync.recording-2.mp4" in r.needs_fetch
    assert r.status != "done"


@pytest.mark.parametrize("how", ["missing", "unreadable", "empty"])
def test_pb438_a_missing_or_unreadable_project_folder_stops_with_that_reason_and_drops_nothing(tmp_path, monkeypatch,
                                                                                                how):
    """An unmounted disk or an offline cloud folder looks like "every file is gone": nothing may be dropped then."""
    root = project(tmp_path)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    _pending_entry(man, "lessons.md")
    _pending_entry(man, CALL + "/2026-11-05-1430-weekly-sync.notes.md")
    before = man.entries()
    if how == "missing":
        root = tmp_path / "Unmounted"
    elif how == "empty":
        root = tmp_path / "Empty"
        root.mkdir()
    else:
        real = os.scandir

        def scandir(p="."):
            if os.path.realpath(p) == os.path.realpath(root):
                raise PermissionError(13, "denied")
            return real(p)
        monkeypatch.setattr(M.os, "scandir", scandir)
    m = M.Migration("p1", root, man, inventory=fake_inventory, uploader=FakeServer(),
                    build_archives=fake_build_archives)
    r = m.run()
    assert r.status == "stopped"
    assert r.reason == ("folder_missing" if how == "missing" else "folder_unreadable")
    assert man.entries() == before
    assert m.report(r)["reason"] == r.reason
    if how != "missing":
        assert m.verify(lambda oid: {}, lambda: True).ready is False
        assert man.entries() == before


UNKNOWN_WORK = CALL + "/.work/my scratch notes.txt"


def _known_only(r, unit):
    """The real engine-T2 packs only the names of the call layout; `fake_build_archives` packs everything."""
    objs = fake_build_archives(r, unit)
    for o in objs:
        o.members = tuple(m for m in o.members if m != UNKNOWN_WORK)
    return objs


def _real_shape(r):
    """`fake_inventory`, with the unknown .work file as the real engine-T4 lists it (`C.classify`: own, no class)."""
    out = []
    for e in fake_inventory(r):
        if e.rel == UNKNOWN_WORK:
            info = C.classify(e.rel)
            e.kind, e.origin, e.sidecar_class, e.needs_split = info.kind, info.origin, info.sidecar_class, False
        out.append(e)
    return out


def test_pb438_a_work_file_with_an_unknown_name_stays_here_and_does_not_block(tmp_path):
    """(b) A file Pacenote does not know in a call's .work/: never sent, never removed, counted, and the move ends."""
    root = project(tmp_path)
    (root / UNKNOWN_WORK).write_text("Emily's own notes", encoding="utf-8")
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    man.update(UNKNOWN_WORK, state="pending", kind="work_archive", origin="pacenote", source="work", unit=CALL,
               call=CALL, size=17, mtime_ns=1, last_reason="not_packed")           # what the stopped move left
    server = FakeServer()
    m = M.Migration("p1", root, man, inventory=_real_shape, uploader=server, build_archives=_known_only)
    r = m.run()
    assert r.status == "done", r
    assert r.kept_here == [UNKNOWN_WORK] and UNKNOWN_WORK not in man.entries()
    assert all(i.key != UNKNOWN_WORK for i in server.calls)
    assert (root / UNKNOWN_WORK).read_text(encoding="utf-8") == "Emily's own notes"
    assert m.report(r)["kept_here"] == 1
    assert M.is_unknown_work(UNKNOWN_WORK) and M.is_unknown_work(CALL + "/.work/sub/x.json")
    assert not M.is_unknown_work(CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json")
    assert not M.is_unknown_work(CALL + "/.work/web/example.com/example-com-pricing.txt")
    assert M.is_unknown_work(CALL + "/.work/web/example.com/my pricing notes.txt")
    assert M.is_unknown_work(CALL + "/.work/web/example.com/other-com-pricing.txt")
    assert not M.is_unknown_work(CALL + "/.work/2026-11-04-0900-other-call.speakers.json")  # known: pending, named
    # outside a call folder T2 packs no page (classify: own), so such a file stays here too
    assert M.is_unknown_work("live/Misc/.work/web/example.com/example-com-pricing.txt")
    assert M.is_unknown_work("live/.work/web/example.com/example-com-pricing.txt")
    assert not M.is_unknown_work("live/Misc/stray.speakers.json") and not M.is_unknown_work("notes/a.txt")


WEB_OWN = CALL + "/.work/web/example.com/my pricing notes.txt"       # the person's own file beside a page
WEB_NEAR = CALL + "/.work/web/example.com/other-com-pricing.txt"     # a page-like name of another host


def _real_engine():
    """The real engine-T4 inventory and the real engine-T2 builder (ProjectHost.build_archives uses no session)."""
    from livetips_m0.sx3 import host as H
    from livetips_m0.sx3 import inventory as INV
    return (lambda r: INV.build_inventory(r).upload), (lambda r, unit: H.ProjectHost.build_archives(None, r, unit))


def test_pb438_a_persons_file_in_work_web_stays_here_and_the_move_ends_done(tmp_path):
    """(b) round 4: a file of the person in `.work/web/<host>/` is not a researched page, so T2 never packs it. It
    stays here, is never sent, never changed, and the move ends done; a real page of the same folder is still sent."""
    root = project(tmp_path)
    for rel, text in ((PAGE, "pricing page"), (WEB_OWN, "Emily's own notes"), (WEB_NEAR, "Mike's copy")):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    man.update(WEB_OWN, state="pending", kind="project_file", origin="own", source="work", unit=CALL,
               call=CALL, size=17, mtime_ns=1, last_reason="not_packed")           # what the stopped move left
    inventory, builder = _real_engine()
    server = FakeServer()
    m = M.Migration("p1", root, man, inventory=inventory, uploader=server, build_archives=builder)
    r = m.run()
    assert r.status == "done", r
    assert r.kept_here == sorted([WEB_OWN, WEB_NEAR])
    assert WEB_OWN not in man.entries() and WEB_NEAR not in man.entries()
    sent = {i.key for i in server.calls}
    assert WEB_OWN not in sent and WEB_NEAR not in sent and PAGE in sent
    assert (root / WEB_OWN).read_text(encoding="utf-8") == "Emily's own notes"
    assert (root / WEB_NEAR).read_text(encoding="utf-8") == "Mike's copy"
    assert m.report(r)["kept_here"] == 2


def test_pb438_every_work_file_is_packed_kept_here_or_stays_by_name(tmp_path):
    """Root cause of the round-4 blocker: `is_unknown_work` mirrors T2 by hand. With the real T2 and T4, every file under
    a call's `.work/` is exactly one of: packed (sent), kept here (counted), a file that stays by name, or a sidecar
    of a known name T2 cannot pack, which stays pending and is named (never silently kept, never done)."""
    root = project(tmp_path)
    work = CALL + "/.work/"
    files = [PAGE, WEB_OWN, WEB_NEAR, work + "web/x.txt", work + "web/example.com/sub/example-com-a.txt",
             work + "2026-11-04-0900-other-call.speakers.json", work + "2026-11-05-1430-weekly-sync.md",
             work + "my scratch notes.txt", work + "2026-11-05-1430-weekly-sync.lock"]
    for rel in files:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x", encoding="utf-8")
    inventory, builder = _real_engine()
    packed = set()
    for o in builder(root, CALL):
        packed.update(o.members)
    every = set()
    for dp, _dirs, names in os.walk(root / CALL / ".work"):
        for n in names:
            every.add(os.path.relpath(os.path.join(dp, n), root).replace(os.sep, "/"))
    by_name = {rel for rel in every if M._stays_here(rel) or M.is_voice_print(rel)}   # T4 lists no voice print
    kept = {e.rel for e in inventory(root)
            if M.is_unknown_work(e.rel) and e.sidecar_class is None and e.rel not in by_name}
    named = {e.rel for e in inventory(root)                # listed, so pending until sent: never done unnamed
             if e.rel in every and e.rel not in packed | kept | by_name and not M.is_unknown_work(e.rel)}
    for rel in sorted(every):
        homes = [rel in packed, rel in kept, rel in by_name, rel in named]
        assert homes.count(True) == 1, (rel, homes)
    assert PAGE in packed and WEB_OWN in kept and WEB_NEAR in kept
    assert named == {CALL + "/.work/2026-11-04-0900-other-call.speakers.json"}
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    r = M.Migration("p1", root, man, inventory=inventory, uploader=FakeServer(), build_archives=builder).run()
    assert r.status == "incomplete" and named <= set(r.pending) and set(r.kept_here) == kept


def test_pb438_a_known_work_file_the_builder_fails_on_still_blocks(tmp_path):
    """Data safety: a builder failure is never read as "unknown name"; a known .work file stays pending and is named."""
    root = project(tmp_path)
    man = M.MigrationManifest(tmp_path / "state" / "m.json", project_root=root)
    m = M.Migration("p1", root, man, inventory=fake_inventory, uploader=FakeServer(), build_archives=lambda r, u: [])
    r = m.run()
    sp = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json"
    assert r.status == "incomplete" and sp in r.pending and r.kept_here == []
    rep = m.report(r)
    assert rep["reason"] == "files_not_uploaded" and rep["upload"] >= 1


def test_pb438_calls_not_on_the_server_are_named_with_their_call(tmp_path):
    """(c) The window must say which calls are not on the server yet."""
    root = project(tmp_path)
    server = FakeServer()
    for rel in (CALL + "/2026-11-05-1430-weekly-sync.md", CALL + "/2026-11-05-1430-weekly-sync.notes.md"):
        server.answer[rel] = "pending:" + M.CALL_NOT_SYNCED
    m = mig(tmp_path, root, server)
    r = m.run()
    assert r.status == "incomplete"
    rep = m.report(r)
    assert rep["reason"] == "calls_not_synced" and rep["calls"] == [CALL.split("/")[-1]]
    assert rep["call_files"] == 2 and rep["upload"] == 0 and rep["fetch"] == 0
    server.answer.clear()                                       # the call page sent the call: Continue ends done
    r = m.run()
    assert r.status == "done" and m.report(r)["reason"] is None


def test_pb438_the_report_counts_files_that_did_not_upload_and_drive_files_that_did_not_arrive(tmp_path):
    root = project(tmp_path)
    _drive_meta(root, ("2026-11-05-1430-weekly-sync.recording-2.mp4", "drive-file-2"))
    server = FakeServer()
    server.answer["lessons.md"] = "pending"
    m = mig(tmp_path, root, server)
    rep = m.report(m.run())
    assert rep["upload"] == 1 and rep["fetch"] == 1 and rep["calls"] == []
    assert rep["reason"] == "files_not_fetched"
