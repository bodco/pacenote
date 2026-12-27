"""PB-122 engine-T9 (SX3 spec 8.2 steps 3-5, 8.3, 4.6, owner answer 6): verify, flip signal, local delete rules.

Failing first (the row): an unconfirmed object, an object without `backup_verified_at`, an `own` file and a file in a
cloud-synced folder are each still on disk byte-identical; an injected checksum mismatch blocks.

The server (engine-T6 uploader, T5a status) is a fake with the shapes of the SX3 spec: `status(object_id)` answers
`verified_at`, `backup_verified_at`, `wrapped_key`, `flagged_at`. The object contract had not landed when this was
written, so the field names are the spec's; the real answers are proven on staging."""
import hashlib
import os
from types import SimpleNamespace

import pytest

from livetips_m0.sx3 import localdelete as L
from livetips_m0.sx3 import migrate as M
from test_sx3_migrate import CALL, FakeServer, Kill, fake_build_archives, fake_inventory, project

REC = "video/2026-11-05-1430-weekly-sync.recording.mp4"
TRANSCRIPT = CALL + "/2026-11-05-1430-weekly-sync.md"
NOTES = CALL + "/2026-11-05-1430-weekly-sync.notes.md"
WORK_SPEAKERS = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json"
WORK_VOICES = CALL + "/.work/2026-11-05-1430-weekly-sync.voices.json"
ARCHIVE = CALL + "/call.work.zip"


def snapshot(root):
    out = {}
    for dp, _, files in os.walk(root):
        for f in files:
            p = os.path.join(dp, f)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = open(p, "rb").read()
    return out


class FakeStatus:
    """The server's answer per object id; `lack` removes a field of one object, `answer` replaces the whole answer."""

    def __init__(self, server):
        self.server = server
        self.lack = {}                       # object_id -> set of fields
        self.answer = {}                     # object_id -> forced answer
        self.calls = []

    def oid_of(self, key):
        return "o-" + hashlib.sha256(self.server.objects[key]).hexdigest()[:12]

    def __call__(self, oid):
        self.calls.append(oid)
        if oid in self.answer:
            r = self.answer[oid]
            if isinstance(r, Exception):
                raise r
            return r
        rec = {"verified_at": 1.0, "backup_verified_at": 2.0, "wrapped_key": "wk", "flagged_at": None}
        for f in self.lack.get(oid, ()):
            rec.pop(f, None)
        return rec


def own_inventory(own=()):
    """T4 shapes with the origin chosen per path: the given rels (or suffixes) are the person's own files."""
    def inv(root):
        out = []
        for e in fake_inventory(root):
            if e.rel in own or any(e.rel.endswith(o) for o in own):
                e.origin = "own"
            out.append(e)
        return out
    return inv


def setup(tmp_path, own=(), extra=None, mode="M2", synced=lambda p: False, server=None, build=True, via_link=False):
    if via_link:                                          # the folder lives in a "CloudDrive" and is reached by a link
        real = project(tmp_path / "CloudDrive")
        root = tmp_path / "work-link"
        try:
            os.symlink(real, root, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("no symlinks here")
    else:
        root = project(tmp_path)
    for rel, data in (extra or {}).items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    server = server or FakeServer()
    man = M.MigrationManifest(tmp_path / "state" / "migration-p1.json", project_root=root)
    events = []
    m = M.Migration("p1", root, man, inventory=own_inventory(own), uploader=server,
                    build_archives=fake_build_archives if build else None,
                    events=lambda name, **kw: events.append((name, kw)))
    status = FakeStatus(server)
    ld = L.LocalDelete(m, status=status, mode=mode, is_cloud_synced=synced)
    return SimpleNamespace(root=root, server=server, m=m, status=status, ld=ld, events=events, man=man)


def migrated(h):
    assert h.m.run().status == "done"
    return h


def flipped(h):
    r = h.m.verify(h.status, lambda: True)
    assert r.ready, r.blockers
    return h


# ------------------------------------------------------------------------------------------------ verify and flip

def test_verify_flips_only_when_every_object_is_verified(tmp_path):
    h = migrated(setup(tmp_path))
    r = h.m.verify(h.status, lambda: True)
    assert r.ready and r.blockers == [] and r.objects >= 5
    assert h.m.flip_mark() is not None
    assert any(n == M.EVENT_FLIP_READY for n, _ in h.events)


def test_the_flip_does_not_wait_for_the_backup_copy(tmp_path):
    h = migrated(setup(tmp_path))
    for oid in {e["object_id"] for e in h.m.manifest.entries().values() if e.get("object_id")}:
        h.status.lack[oid] = {"backup_verified_at"}
    assert h.m.verify(h.status, lambda: True).ready


def test_an_unconfirmed_object_blocks_the_flip_and_everything_stays(tmp_path):
    h = setup(tmp_path)
    h.server.answer["lessons.md"] = "pending:server_error"
    before = snapshot(h.root)
    assert h.m.run().status == "incomplete"
    r = h.m.verify(h.status, lambda: True)
    assert not r.ready and "pending:lessons.md" in r.blockers
    assert h.m.flip_mark() is None
    res = h.ld.apply("anything")
    assert res.status == "blocked" and res.deleted == []
    assert snapshot(h.root) == before


def test_an_injected_checksum_mismatch_blocks_in_both_forms(tmp_path):
    # (a) the uploader answers flagged: the object is not confirmed
    h = setup(tmp_path / "a")
    h.server.answer["lessons.md"] = "flagged"
    h.m.run()
    r = h.m.verify(h.status, lambda: True)
    assert not r.ready and any(b.endswith(":lessons.md") for b in r.blockers) and h.m.flip_mark() is None
    # (b) the manifest says confirmed but the server holds no verified_at for that object
    h = migrated(setup(tmp_path / "b"))
    oid = h.m.manifest.entries()["lessons.md"]["object_id"]
    h.status.lack[oid] = {"verified_at"}
    before = snapshot(h.root)
    r = h.m.verify(h.status, lambda: True)
    assert not r.ready and "not_verified:" + oid in r.blockers and h.m.flip_mark() is None
    assert h.ld.apply("x").status == "blocked"
    assert snapshot(h.root) == before
    # (c) the server flagged it
    h.status.lack[oid] = set()
    h.status.answer[oid] = {"verified_at": 1.0, "wrapped_key": "wk", "flagged_at": 3.0}
    assert "object_flagged:" + oid in h.m.verify(h.status, lambda: True).blockers


@pytest.mark.parametrize("answer", [None, RuntimeError("down"), "yes", {}])
def test_an_unknown_server_answer_blocks_the_flip(tmp_path, answer):
    h = migrated(setup(tmp_path))
    oid = h.m.manifest.entries()["lessons.md"]["object_id"]
    h.status.answer[oid] = answer
    assert not h.m.verify(h.status, lambda: True).ready


def test_a_missing_wrapped_key_blocks_the_flip(tmp_path):
    h = migrated(setup(tmp_path))
    oid = h.m.manifest.entries()["lessons.md"]["object_id"]
    h.status.lack[oid] = {"wrapped_key"}
    assert "no_wrapped_key:" + oid in h.m.verify(h.status, lambda: True).blockers


def test_a_work_member_needs_its_archive_verified(tmp_path):
    h = migrated(setup(tmp_path))
    arch = h.m.manifest.entries()[ARCHIVE]["object_id"]
    h.status.lack[arch] = {"verified_at"}
    assert "not_verified:" + arch in h.m.verify(h.status, lambda: True).blockers


@pytest.mark.parametrize("graph", [None, lambda: False, lambda: 1, lambda: 1 / 0])
def test_the_graph_ingest_counts_must_match_and_never_pass_silently(tmp_path, graph):
    h = migrated(setup(tmp_path))
    r = h.m.verify(h.status, graph)
    assert not r.ready and h.m.flip_mark() is None


def test_a_second_scan_that_finds_a_new_file_blocks_the_flip(tmp_path):
    h = migrated(setup(tmp_path))
    (h.root / "lessons2.md").write_text("added after the run", encoding="utf-8")
    r = h.m.verify(h.status, lambda: True)
    assert not r.ready and "second_scan_found_changes" in r.blockers and h.m.flip_mark() is None
    h.m.run()                                            # the next run uploads it, then the scan finds nothing
    assert h.m.verify(h.status, lambda: True).ready


def test_a_changed_file_blocks_the_flip(tmp_path):
    h = migrated(setup(tmp_path))
    (h.root / "lessons.md").write_text("edited", encoding="utf-8")
    assert "second_scan_found_changes" in h.m.verify(h.status, lambda: True).blockers


def test_verify_while_a_run_holds_the_lock_is_busy(tmp_path):
    h = migrated(setup(tmp_path))
    with h.m.exclusive() as got:
        assert got
        assert h.m.verify(h.status, lambda: True).blockers == ["busy"]


# ------------------------------------------------------------------------------------------------- local delete

def test_everything_eligible_goes_and_the_rest_stays_byte_identical(tmp_path):
    h = flipped(migrated(setup(tmp_path, extra={"notes/mine.docx": b"my own bytes"}, own=("notes/mine.docx",))))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert snapshot(h.root) == before                    # a plan changes nothing on disk
    assert plan.blockers == [] and plan.plan_id and plan.size == sum(len(before[r]) for r in plan.delete)
    assert set(plan.delete) == {REC, TRANSCRIPT, NOTES, "lessons.md"}
    assert plan.kept["notes/mine.docx"] == "not_pacenote"
    assert WORK_VOICES not in plan.delete and WORK_VOICES not in h.m.manifest.entries()   # never listed at all
    assert plan.kept[WORK_SPEAKERS] == "voice_store_not_proven"
    res = h.ld.apply(plan.plan_id)
    assert res.status == "done" and set(res.deleted) == set(plan.delete)
    after = snapshot(h.root)
    assert set(after) == set(before) - set(plan.delete)
    assert all(after[r] == before[r] for r in after)      # what stays is byte-identical
    assert WORK_VOICES in after and WORK_SPEAKERS in after
    assert h.m.manifest.entries()[REC]["local_deleted_at"]


def test_an_own_file_is_never_deleted_wherever_it_sits(tmp_path):
    own = {"live/sources/own-notes.md": b"mine", "live/google/own-doc.md": b"mine as well",
           CALL + "/.work/own-extra.txt": b"mine too", "plain.md": b"mine"}
    h = flipped(migrated(setup(tmp_path, extra=own, own=tuple(own))))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert all(r not in plan.delete for r in own)
    assert all(plan.kept[r] == "not_pacenote" for r in own)
    h.ld.apply(plan.plan_id)
    after = snapshot(h.root)
    assert all(after[r] == before[r] for r in own)


@pytest.mark.parametrize("tail", ["my scratch notes.txt", "web/example.com/my pricing notes.txt"])
def test_pb438_a_work_file_with_an_unknown_name_is_never_deleted_after_the_move(tmp_path, tail):
    """PB-438 (b): a .work file Pacenote does not know stays on this computer, also after the flip and a delete; also
    the person's own file in `.work/web/<host>/` (round 4)."""
    unknown = CALL + "/.work/" + tail
    h = setup(tmp_path, extra={unknown: b"Mike's own notes"})
    def inv(root):                                         # what the real engine-T4 lists for it: own, no class
        return [SimpleNamespace(rel=e.rel, size=e.size, kind="project_file", origin="own", sidecar_class=None,
                                needs_split=False) if e.rel == unknown else e for e in fake_inventory(root)]
    h.m.inventory = inv
    r = h.m.run()
    assert r.status == "done" and r.kept_here == [unknown] and unknown not in h.man.entries()
    flipped(h)
    before = snapshot(h.root)[unknown]
    plan = h.ld.plan()
    assert unknown not in plan.delete and unknown not in plan.waiting
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)[unknown] == before == b"Mike's own notes"


def test_a_fresh_inventory_that_says_own_keeps_a_file_the_manifest_called_pacenote(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    h.m.inventory = own_inventory(own=("lessons.md",))     # the person's file now: T4 no longer calls it Pacenote's
    plan = h.ld.plan()
    assert "lessons.md" not in plan.delete and plan.kept["lessons.md"] == "not_pacenote"
    h.m.inventory = lambda root: [e for e in fake_inventory(root) if e.rel != "lessons.md"]
    assert h.ld.plan().kept["lessons.md"] == "not_pacenote"   # not listed at all: also kept


def test_a_missing_origin_counts_as_own(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    def inv(root):
        out = fake_inventory(root)
        for e in out:
            if e.rel == "lessons.md":
                e.origin = None
        return out
    h.m.inventory = inv
    assert h.ld.plan().kept["lessons.md"] == "not_pacenote"


def test_an_object_without_backup_verified_at_stays(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    oid = h.m.manifest.entries()[REC]["object_id"]
    h.status.lack[oid] = {"backup_verified_at"}
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.waiting == [REC] and REC not in plan.delete and REC not in plan.kept
    res = h.ld.apply(plan.plan_id)
    assert REC not in res.deleted and snapshot(h.root)[REC] == before[REC]
    assert TRANSCRIPT in res.deleted and res.waiting == [REC]
    # the nightly copy arrives: a later run takes it, with no second confirmation
    h.status.lack = {}
    assert h.ld.plan().delete == [REC]
    assert h.ld.apply().deleted == [REC]


def test_a_work_member_needs_the_backup_of_its_archive(tmp_path):
    h = flipped(migrated(setup(tmp_path, extra={CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json": b"{}"})))
    arch = h.m.manifest.entries()[ARCHIVE]["object_id"]
    h.status.lack[arch] = {"backup_verified_at"}
    plan = h.ld.plan()
    assert CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json" in plan.waiting
    h.status.lack = {}
    plan = h.ld.plan()
    assert CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json" in plan.delete


@pytest.mark.parametrize("answer", [None, RuntimeError("down"), "yes", {"verified_at": 1.0}])
def test_an_unknown_or_partial_server_answer_keeps_the_file(tmp_path, answer):
    h = flipped(migrated(setup(tmp_path)))
    oid = h.m.manifest.entries()[REC]["object_id"]
    h.status.answer[oid] = answer
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert REC not in plan.delete
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)[REC] == before[REC]


def test_a_file_in_a_cloud_synced_folder_is_never_deleted(tmp_path):
    h = flipped(migrated(setup(tmp_path, synced=lambda p: "/video/" in p.replace(os.sep, "/"))))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.kept[REC] == "cloud_synced" and REC not in plan.delete
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)[REC] == before[REC]


@pytest.mark.parametrize("probe", [lambda p: True, lambda p: None, lambda p: "no", lambda p: 1 / 0])
def test_a_synced_or_unreadable_cloud_check_deletes_nothing(tmp_path, probe):
    h = flipped(migrated(setup(tmp_path, synced=probe)))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.delete == [] and "cloud_synced_folder" in plan.blockers
    res = h.ld.apply(plan.plan_id)
    assert res.deleted == [] and snapshot(h.root) == before


@pytest.mark.parametrize("mode", ["M3", "M1", "", None])
def test_only_m2_deletes(tmp_path, mode):
    h = flipped(migrated(setup(tmp_path, mode=mode)))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.delete == [] and "mode_not_m2" in plan.blockers
    assert h.ld.apply("x").deleted == [] and snapshot(h.root) == before


def test_nothing_goes_before_the_flip(tmp_path):
    h = migrated(setup(tmp_path))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert "not_flipped" in plan.blockers and plan.delete == []
    assert h.ld.apply(plan.plan_id).deleted == [] and snapshot(h.root) == before


def test_without_the_persons_confirmation_nothing_goes(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    before = snapshot(h.root)
    plan = h.ld.plan()
    for token in (None, "", "not-the-plan"):
        res = h.ld.apply(token)
        assert res.deleted == [] and res.status in ("not_confirmed", "plan_changed")
    assert snapshot(h.root) == before
    assert h.ld.apply(plan.plan_id).status == "done"


def test_a_confirmation_does_not_cover_a_plan_that_changed(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    plan = h.ld.plan()
    (h.root / "lessons.md").write_text("edited after the person confirmed", encoding="utf-8")    # a new revision is due, not a delete
    before = snapshot(h.root)
    res = h.ld.apply(plan.plan_id)
    assert res.deleted == [] and snapshot(h.root) == before
    assert res.status == "blocked" and "second_scan_found_changes" in res.blockers


def test_a_second_scan_that_finds_something_blocks_the_delete(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    (h.root / "late.md").write_text("added after the flip", encoding="utf-8")
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert "second_scan_found_changes" in plan.blockers and plan.delete == []
    assert h.ld.apply(plan.plan_id).deleted == [] and snapshot(h.root) == before


def test_a_file_touched_between_the_plan_and_the_unlink_stays(tmp_path, monkeypatch):
    h = flipped(migrated(setup(tmp_path)))
    plan = h.ld.plan()
    orig = h.ld._note_missing

    def edit_then_note():                                 # runs after apply's evaluation, before its unlink loop
        orig()
        (h.root / REC).write_bytes(b"" * 64)
    monkeypatch.setattr(h.ld, "_note_missing", edit_then_note)
    res = h.ld.apply(plan.plan_id)
    assert REC not in res.deleted and res.kept[REC] == "changed_since_plan"
    assert (h.root / REC).read_bytes() == b"" * 64


def test_a_link_or_a_path_outside_the_folder_is_never_unlinked(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    outside = tmp_path / "outside.md"
    outside.write_text("not in the project", encoding="utf-8")
    link = h.root / "lessons.md"
    size = link.stat().st_size
    link.unlink()
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks here")
    h.m.manifest.update("lessons.md", size=size)           # even a manifest that still matches
    plan = h.ld.plan()
    assert "lessons.md" not in plan.delete
    h.ld.apply(plan.plan_id)
    assert outside.read_text(encoding="utf-8") == "not in the project"


def test_the_local_delete_never_touches_the_server_or_the_manifest_of_archives(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    objects = dict(h.server.objects)
    calls = len(h.server.calls)
    h.ld.apply(h.ld.plan().plan_id)
    assert h.server.objects == objects and len(h.server.calls) == calls
    assert "local_deleted_at" not in h.m.manifest.entries()[ARCHIVE]


def test_a_kill_between_the_unlink_and_the_note_resumes_without_harm(tmp_path, monkeypatch):
    h = flipped(migrated(setup(tmp_path)))
    plan = h.ld.plan()
    before = snapshot(h.root)
    real = h.m.manifest.update
    calls = {"n": 0}

    def killing(key, **fields):
        if "local_deleted_at" in fields:
            calls["n"] += 1
            if calls["n"] == 2:
                raise Kill()
        return real(key, **fields)
    monkeypatch.setattr(h.m.manifest, "update", killing)
    with pytest.raises(Kill):
        h.ld.apply(plan.plan_id)
    monkeypatch.undo()
    gone = {r for r in plan.delete if not (h.root / r).exists()}
    assert len(gone) == 2                                  # the second file was unlinked, its note was lost
    plan2 = h.ld.plan()                                    # a restart: the missing file is not an error
    assert set(plan2.delete) == set(plan.delete) - gone
    assert plan2.blockers == []
    res = h.ld.apply(plan2.plan_id)
    assert res.status == "done"
    after = snapshot(h.root)
    assert all(after[r] == before[r] for r in after)
    assert all(h.m.manifest.entries()[r]["local_deleted_at"] for r in plan.delete)


def test_a_rerun_with_nothing_left_does_nothing(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    h.ld.apply(h.ld.plan().plan_id)
    after = snapshot(h.root)
    res = h.ld.apply()
    assert res.status == "nothing" and res.deleted == [] and snapshot(h.root) == after


def test_the_voice_store_move_lets_the_speakers_original_go(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    h.ld.voice_store_has = lambda rel: rel == WORK_SPEAKERS
    plan = h.ld.plan()
    assert WORK_SPEAKERS in plan.delete and WORK_VOICES not in plan.delete
    h.ld.voice_store_has = lambda rel: 1 / 0               # unknown: stays
    assert h.ld.plan().kept[WORK_SPEAKERS] == "voice_store_not_proven"


def test_the_plan_id_changes_with_the_files(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    a = h.ld.plan().plan_id
    assert h.ld.plan().plan_id == a
    oid = h.m.manifest.entries()[REC]["object_id"]
    h.status.lack[oid] = {"backup_verified_at"}
    assert h.ld.plan().plan_id == a                        # the backup night does not change what was confirmed
    (h.root / "lessons.md").write_text("changed", encoding="utf-8")
    h.m.run()
    assert h.ld.plan().plan_id != a


def test_a_run_holding_the_lock_makes_the_delete_busy(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    with h.m.exclusive():
        assert h.ld.plan().blockers == ["busy"]
        assert h.ld.apply("x").status == "busy"


def test_one_confirmation_survives_the_backup_night(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    for oid in {e["object_id"] for e in h.m.manifest.entries().values() if e.get("object_id")}:
        h.status.lack[oid] = {"backup_verified_at"}      # right after the flip: no object has its backup copy yet
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.delete == [] and plan.plan_id and set(plan.waiting) == {REC, TRANSCRIPT, NOTES, "lessons.md"}
    # the person sees what the one confirmation covers, not "0 files, 0 B" (4.6)
    assert plan.count == 0 and plan.confirm_count == 4
    assert plan.confirm_size == plan.waiting_size == sum(len(before[r]) for r in plan.waiting) > 0
    res = h.ld.apply(plan.plan_id)                       # the person confirms once, now
    assert res.deleted == [] and snapshot(h.root) == before
    assert h.ld.apply().deleted == [] and snapshot(h.root) == before    # still no backup: still nothing
    h.status.lack = {}                                   # the night passes
    again = h.ld.plan()
    assert again.plan_id == plan.plan_id and set(again.delete) == set(plan.waiting)
    res = h.ld.apply()                                   # the host's later run: no second question
    assert set(res.deleted) == set(plan.waiting)


def test_a_file_that_was_not_in_the_confirmation_is_never_deleted_by_a_later_run(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    oid = h.m.manifest.entries()[REC]["object_id"]
    h.status.lack[oid] = {"backup_verified_at"}
    plan = h.ld.plan()
    h.ld.apply(plan.plan_id)
    (h.root / "new-after.md").write_text("made after the confirmation", encoding="utf-8")
    h.m.run()
    h.status.lack = {}
    res = h.ld.apply()
    assert "new-after.md" not in res.deleted and res.kept["new-after.md"] == "not_confirmed"
    assert (h.root / "new-after.md").exists() and REC in res.deleted
    assert h.ld.plan().plan_id != plan.plan_id           # the person is asked about the new file


def test_a_nothing_confirmed_run_never_deletes_what_the_plan_listed_for_another_day(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    before = snapshot(h.root)
    assert h.ld.apply().status == "not_confirmed" and snapshot(h.root) == before


def test_a_project_folder_reached_through_a_link_into_a_cloud_folder_is_synced(tmp_path):
    def probe(p):
        return "CloudDrive" in p.replace(os.sep, "/")
    h = flipped(migrated(setup(tmp_path, via_link=True, synced=probe)))
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.delete == [] and "cloud_synced_folder" in plan.blockers
    assert h.ld.apply(plan.plan_id).deleted == [] and snapshot(h.root) == before


def test_a_file_edited_once_is_deletable_after_its_second_upload(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    (h.root / "lessons.md").write_text("edited once", encoding="utf-8")
    h.m.run()                                            # a new revision replaces the confirmed one
    assert h.m.verify(h.status, lambda: True).ready
    assert "lessons.md" in h.ld.plan().delete


def test_a_stale_awaiting_read_back_is_cleared_once_confirmed_and_does_not_block_the_flip(tmp_path):
    h = migrated(setup(tmp_path))
    h.m.manifest.update("lessons.md", state="pending", awaiting_object_id="o-old")
    assert h.m.run().status == "done"
    assert h.m.manifest.get("lessons.md")["awaiting_object_id"] is None
    assert h.m.verify(h.status, lambda: True).ready


@pytest.mark.parametrize("ans", ["pending:server_error", "flagged"])
def test_an_edit_after_the_flip_whose_upload_failed_stays(tmp_path, ans):
    h = flipped(migrated(setup(tmp_path)))
    (h.root / "lessons.md").write_text("edited after flip", encoding="utf-8")   # the only copy of this edit is on disk
    h.server.answer["lessons.md"] = ans
    h.m.run()
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert "lessons.md" not in plan.delete and "lessons.md" not in plan.waiting
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)["lessons.md"] == before["lessons.md"]


def test_an_unconfirmed_entry_stays_even_when_everything_else_passes(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    h.m.manifest.update("lessons.md", state=M.PENDING)       # bytes unchanged, so no scan sees it
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.kept["lessons.md"] == "not_confirmed"
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)["lessons.md"] == before["lessons.md"]


@pytest.mark.parametrize("flag,why", [({"flagged": True}, "revision_in_flight"),
                                      ({"awaiting_object_id": "o-new"}, "revision_in_flight"),
                                      ({"needs_fetch": True}, "blocked")])   # the scan also sees this one
def test_a_revision_in_flight_keeps_an_unchanged_file(tmp_path, flag, why):
    h = flipped(migrated(setup(tmp_path)))
    h.m.manifest.update("lessons.md", **flag)
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.kept["lessons.md"] == why
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)["lessons.md"] == before["lessons.md"]


def test_a_manifest_that_says_own_keeps_the_file_whatever_the_inventory_says(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    h.m.manifest.update("lessons.md", origin="own")          # a fresh inventory still says pacenote
    assert {e.rel: e.origin for e in h.m.inventory(h.root)}["lessons.md"] == "pacenote"
    before = snapshot(h.root)
    plan = h.ld.plan()
    assert plan.kept["lessons.md"] == "not_pacenote"
    h.ld.apply(plan.plan_id)
    assert snapshot(h.root)["lessons.md"] == before["lessons.md"]


@pytest.mark.parametrize("flag", [{"state": "pending"}, {"flagged": True}, {"needs_fetch": True}])
def test_a_work_member_stays_while_its_archive_is_in_flight(tmp_path, flag):
    member = CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json"
    h = flipped(migrated(setup(tmp_path, extra={member: b"{}"})))
    assert member in h.ld.plan().delete
    h.m.manifest.update(ARCHIVE, **flag)
    plan = h.ld.plan()
    assert plan.kept[member] == "archive_in_flight"
    h.ld.apply(plan.plan_id)
    assert (h.root / member).read_bytes() == b"{}"


def test_a_file_the_person_removed_gets_no_local_deleted_at(tmp_path):
    h = flipped(migrated(setup(tmp_path)))
    (h.root / "lessons.md").unlink()                        # the person's own action, before any confirmation
    h.ld.apply()
    h.ld.apply(h.ld.plan().plan_id)
    assert not h.m.manifest.entries()["lessons.md"].get("local_deleted_at")


def test_a_rebuild_after_a_partial_delete_never_replaces_the_complete_archive(tmp_path):
    extra = {CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json": b"{}"}
    h = flipped(migrated(setup(tmp_path, extra=extra)))
    h.ld.apply(h.ld.plan().plan_id)
    member = CALL + "/.work/2026-11-05-1430-weekly-sync.lessons.json"
    assert not (h.root / member).exists()
    archive_before = h.server.objects[ARCHIVE]
    calls = len(h.server.calls)
    (h.root / WORK_SPEAKERS).write_text('{"names": {"S1": "Emily"}}', encoding="utf-8")    # the kept original changes
    res = h.m.run()
    assert h.server.objects[ARCHIVE] == archive_before and len(h.server.calls) == calls
    assert h.m.manifest.get(WORK_SPEAKERS)["last_reason"] == "archive_members_deleted_locally"
    assert WORK_SPEAKERS in res.pending and res.status == "incomplete"
