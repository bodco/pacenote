"""PB-122 engine-T10 (SX3 spec 1A.3, 1A.4, 8.3, 8.5): switch data movement between the storage modes.

Failing first (the row): an interrupted download keeps the project in M2 and deletes nothing on the server. On the base
there is no `sx3/switch.py`, so every test here fails at the import; with it, the first tests below are the row.

The server is a fake store with the shapes of the SX3 spec (objects with `hmac_plain`, `mine`, `expired`, `confirmed`);
the crypto and the transfer are other tasks, so `hmac_file`, `download` and `unpack` are small fakes. The M1 > M2 and
M1 > M3 legs of the six-switch test are the real `Migration` and `LocalDelete` of engine-T8 and T9."""
import hashlib
import hmac
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from livetips_m0.sx3 import localdelete as L
from livetips_m0.sx3 import migrate as M
from livetips_m0.sx3 import switch as S
from test_sx3_localdelete import setup as ld_setup, migrated, flipped, own_inventory, snapshot
from test_sx3_migrate import CALL, Kill, Switch

KEY = b"test-dedup-key"
OWN_FILES = {
    "live/sources/pricing.md": b"Mike's pricing notes\n",           # the person's own, inside a Pacenote folder
    "live/google/Pricing Sheet.md": b"a sheet by Emily\n",
    "notes-from-mike.txt": b"plain notes, not Pacenote's\n",
    CALL + "/emily-plan.md": b"Emily's plan, in a call folder\n",
}


def hm(data: bytes) -> str:
    return hmac.new(KEY, data, hashlib.sha256).hexdigest()


def hmac_file(p) -> str:
    return hm(Path(p).read_bytes())


def unpack(obj, path):
    """The fake `.work` archive is a JSON map of member name to text (engine-T2's shape in the migrate tests)."""
    base = obj["rel"].rsplit("/", 1)[0]
    packed = json.loads(Path(path).read_bytes())
    return [("{}/.work/{}".format(base, n), t.encode("utf-8")) for n, t in sorted(packed.items())]


class Store:
    """The server for one project: `objects()`, `download`, `delete`, and the refusal questions."""

    def __init__(self):
        self.step = lambda: None
        self.objs = {}
        self.downloads, self.deleted, self.delete_calls = [], [], 0
        self.fail_download = set()
        self.org_forbids = False
        self.elsewhere = []
        self.on_listing = None
        self.listings = 0

    def add(self, rel, data, *, origin="pacenote", kind=None, mine=True, expired=False, confirmed=True, oid=None):
        oid = oid or "o-" + hashlib.sha256(data).hexdigest()[:12]
        kind = kind or ("work_archive" if rel.endswith(".work.zip") else "project_file")
        self.objs[oid] = dict(object_id=oid, rel=rel, kind=kind, origin=origin, hmac_plain=hm(data), size=len(data),
                              mine=mine, expired=expired, confirmed=confirmed, data=data)
        return oid

    def load(self, server, own):
        for key, data in server.objects.items():
            self.add(key, data, origin="own" if key in own else "pacenote")

    def objects(self):
        self.step()
        self.listings += 1
        if self.on_listing:
            self.on_listing(self.listings)
        return [{k: v for k, v in o.items() if k != "data"} for o in self.objs.values()]

    def download(self, obj, dest):
        self.step()
        self.downloads.append(obj["rel"])
        if obj["rel"] in self.fail_download:
            raise OSError("connection lost")
        Path(dest).write_bytes(self.objs[obj["object_id"]]["data"])

    def delete(self, ids):
        self.step()
        self.delete_calls += 1
        self.deleted += list(ids)
        return True

    def org_forbids_m1(self):
        return self.org_forbids

    def pending_elsewhere(self):
        return self.elsewhere


class Host:
    def __init__(self, mode):
        self.mode, self.calls, self.step = mode, [], (lambda: None)

    def set_mode(self, project_id, to):
        self.step()
        self.calls.append(to)
        self.mode = to
        self.step()                                       # a kill here: flipped, not yet noted by the switch
        return True


def world(tmp_path, *, local_delete=True, voice_store=True):
    """A migrated project: own files in the folder and on the server; with `local_delete` the project is in M2 (the
    Pacenote originals are gone), without it the migration stopped at the flip, as M1 > M3 does."""
    h = ld_setup(tmp_path, own=tuple(OWN_FILES), extra=OWN_FILES, mode="M2")
    migrated(h)
    flipped(h)
    own = {r: (h.root / r).read_bytes() for r in OWN_FILES}
    host = Host("M2" if local_delete else "M1")
    if local_delete:
        ld = L.LocalDelete(h.m, status=h.status, mode="M2", is_cloud_synced=lambda p: False,
                           voice_store_has=(lambda r: True) if voice_store else None)
        plan = ld.plan()
        assert plan.plan_id and ld.apply(plan.plan_id).deleted
    store = Store()
    store.load(h.server, set(OWN_FILES))
    return SimpleNamespace(h=h, root=h.root, store=store, host=host, own=own, tmp=tmp_path)


def switcher(w, mode=None, **kw):
    state = M.MigrationManifest(w.tmp / "state" / "copy-p1.json", project_root=w.root)
    args = dict(mode=mode or w.host.mode, server=w.store, hmac_file=hmac_file, set_mode=w.host.set_mode,
                status=w.h.status, inventory=own_inventory(tuple(OWN_FILES)), is_cloud_synced=lambda p: False,
                voice_store_has=lambda r: True, unpack=unpack, pending_here=lambda: [],
                restore_graph=lambda pid: True, aside_dir=w.tmp / "aside" / "p1")
    args.update(kw)
    return S.Switcher("p1", w.root, state, **args)


def own_intact(w):
    for rel, data in w.own.items():
        assert (w.root / rel).read_bytes() == data, rel


def pacenote_expected(w):
    """rel -> bytes of everything Pacenote's objects put in the folder (archive members instead of the archive)."""
    out = {}
    for o in w.store.objs.values():
        if o["origin"] != "pacenote":
            continue
        if o["kind"] == "work_archive":
            for rel, data in unpack(o, _spill(w, o)):
                out[rel] = data
        else:
            out[o["rel"]] = o["data"]
    return out


def _spill(w, o):
    p = w.tmp / "spill.bin"
    p.write_bytes(o["data"])
    return p


def read_only(p) -> bool:
    return not (os.stat(p).st_mode & stat.S_IWUSR)


def no_strays(w):
    for f in w.root.rglob("*"):
        assert ".tmp" not in f.name and S.TMP_DIR not in f.parts, f


SPEAKERS = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers.json"


SPEAKERS_TWIN = CALL + "/.work/2026-11-05-1430-weekly-sync.speakers (from server).json"


def _archive(w):
    oid = next(i for i, o in w.store.objs.items() if o["kind"] == "work_archive")
    return oid, w.store.objs[oid]


def _server_speakers(w) -> bytes:
    _oid, o = _archive(w)
    return dict(unpack(o, _spill(w, o)))[SPEAKERS]


def test_a_local_speakers_file_with_its_vectors_is_never_overwritten_by_any_switch(tmp_path):
    """T9's default keeps the original `.speakers.json` (the voice store is not proven): it differs from the archive's
    stripped copy. M2 > M3 leaves it alone (no conflict, no twin, nothing leaves the server). The way back to M1 deletes
    the archive on the server, so its copy must be on disk first: it lands next to the original as a twin."""
    w = world(tmp_path, voice_store=False)
    p = w.root / SPEAKERS
    original = p.read_bytes()
    assert b"vectors" in original
    r = switcher(w).to_copy()
    assert r.status == "done" and r.kept[SPEAKERS] == "local_speakers_kept" and not r.conflicts
    assert p.read_bytes() == original and not read_only(p)
    assert not (w.root / SPEAKERS_TWIN).exists()
    assert SPEAKERS not in M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()
    assert switcher(w).to_server().status == "done"
    assert p.read_bytes() == original
    assert switcher(w).to_local().status == "done"
    assert p.read_bytes() == original
    assert (w.root / SPEAKERS_TWIN).read_bytes() == _server_speakers(w)
    own_intact(w)


def test_m1_never_leaves_an_archive_orphaned_on_the_server(tmp_path):
    """Review PB-237 (b): the archive's only differing member stayed local, nothing of it landed, and the switch said
    `done` with the archive still on the server (spec 1A.3 step 4: no server copy is kept)."""
    w = world(tmp_path, voice_store=False)
    oid, _o = _archive(w)
    r = switcher(w).to_local()
    assert r.status == "done" and w.host.mode == "M1"
    assert oid in w.store.deleted
    assert (w.root / SPEAKERS_TWIN).read_bytes() == _server_speakers(w)
    assert (w.root / SPEAKERS).read_bytes() != _server_speakers(w)          # the original stays as it was


def test_m1_never_deletes_a_newer_server_speakers_file_that_is_not_on_disk(tmp_path):
    """Review PB-237 (a): the speakers were renamed in M2 (a newer archive revision), the local original stayed. Spec
    8.3: nothing on the server is deleted until every download is on disk and checked."""
    w = world(tmp_path, voice_store=False)
    oid, o = _archive(w)
    packed = json.loads(o["data"])
    name = next(n for n in packed if n.endswith(".speakers.json"))
    packed[name] = '{"speakers": {"S1": "Emily"}}'
    packed["extra.notes.md"] = "one more member"
    data = json.dumps(packed).encode("utf-8")
    o.update(data=data, hmac_plain=hm(data), size=len(data))
    r = switcher(w).to_local()
    assert r.status == "done" and oid in w.store.deleted
    assert (w.root / SPEAKERS_TWIN).read_bytes() == b'{"speakers": {"S1": "Emily"}}'
    assert (w.root / CALL / ".work" / "extra.notes.md").read_bytes() == b"one more member"


def test_a_second_run_adopts_the_speakers_twin_and_never_makes_another(tmp_path):
    w = world(tmp_path, voice_store=False)
    w.store.on_listing = lambda n: w.store.add("late.md", b"added meanwhile") if n == 2 else None
    assert switcher(w).to_local().reason == "server_changed"          # the twin is on disk, nothing deleted
    assert (w.root / SPEAKERS_TWIN).is_file() and w.store.deleted == []
    assert switcher(w).to_local().status == "done"
    assert [f.name for f in (w.root / SPEAKERS).parent.glob("*from server*")] == [Path(SPEAKERS_TWIN).name]


def test_m1_refuses_to_delete_an_archive_that_unpacks_to_nothing(tmp_path):
    w = world(tmp_path)
    oid, _o = _archive(w)
    r = switcher(w, unpack=lambda obj, path: []).to_local()
    assert r.status == "incomplete" and w.host.mode == "M2" and w.store.deleted == []
    assert oid not in w.store.deleted


def test_m1_refuses_when_an_object_changed_revision_during_the_download(tmp_path):
    """Same object id, other bytes on the second listing: what is on disk is no longer what the server holds."""
    w = world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")

    def revise(n):
        if n == 2:
            w.store.objs[oid].update(data=b"lessons v2", hmac_plain=hm(b"lessons v2"))
    w.store.on_listing = revise
    r = switcher(w).to_local()
    assert r.status == "incomplete" and r.reason == "server_changed"
    assert w.host.mode == "M2" and w.store.deleted == []


def test_the_refusal_is_asked_again_right_before_the_flip(tmp_path):
    w = world(tmp_path)
    answers = iter([[], ["now pending"]])
    r = switcher(w, pending_here=lambda: next(answers)).to_local()    # a call ended during the long download
    assert r.status == "refused" and r.reason == "pending_here"
    assert w.host.mode == "M2" and w.host.calls == [] and w.store.deleted == []


def test_fragments_of_a_download_stay_outside_the_project(tmp_path):
    w = world(tmp_path)
    seen = []
    real = w.store.download

    def watch(obj, dest):
        seen.append(Path(dest))
        real(obj, dest)
    w.store.download = watch
    frag = tmp_path / "fragments"
    assert switcher(w, tmp_dir=frag).to_local().status == "done"
    assert seen and all(frag in p.parents for p in seen)
    assert not (w.root / S.TMP_DIR).exists()


def test_a_flip_made_by_someone_else_is_not_taken_for_ours(tmp_path):
    w = m3_world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")
    w.h.status.lack[oid] = {"backup_verified_at"}
    assert switcher(w).to_server().status == "waiting"
    w.host.mode = "M2"                                          # the host changed the mode by another path
    r = switcher(w).to_server()
    assert r.status == "refused" and r.reason == "not_m3"
    assert (w.root / "lessons.md").is_file()
    assert "lessons.md" in M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()


# ===================================================================================== failing first: the row

def test_an_interrupted_download_keeps_the_project_in_m2_and_deletes_nothing_on_the_server(tmp_path):
    w = world(tmp_path)
    w.store.fail_download = {"live/2026-11-05-weekly-sync/2026-11-05-1430-weekly-sync.notes.md"}
    r = switcher(w).to_local()
    assert r.status == "incomplete" and r.failed
    assert w.host.mode == "M2" and w.host.calls == []          # never flipped
    assert w.store.delete_calls == 0 and w.store.deleted == []
    own_intact(w)
    w.store.fail_download = set()                              # the next run completes
    r = switcher(w).to_local()
    assert r.status == "done" and w.host.mode == "M1" and w.store.deleted
    for rel, data in pacenote_expected(w).items():
        assert (w.root / rel).read_bytes() == data, rel
    own_intact(w)
    no_strays(w)


def test_a_download_that_does_not_match_its_hmac_is_never_written_or_trusted(tmp_path):
    w = world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"].endswith("lessons.md"))
    w.store.objs[oid]["hmac_plain"] = "0" * 64                  # the server says another hash than the bytes have
    for run in (switcher(w).to_local, switcher(w).to_copy):
        r = run()
        assert r.status == "incomplete" and r.failed.get("lessons.md") == "hmac_mismatch"
        assert not (w.root / "lessons.md").exists()
        assert w.host.mode == "M2" and w.store.deleted == []
    no_strays(w)


# =========================================================================================== M2 > M3

def test_m2_to_m3_downloads_checks_marks_read_only_and_flips(tmp_path):
    w = world(tmp_path)
    r = switcher(w).to_copy()
    assert r.status == "done" and w.host.mode == "M3" and w.host.calls == ["M3"]
    want = pacenote_expected(w)
    assert set(r.written) == set(want)
    for rel, data in want.items():
        p = w.root / rel
        assert p.read_bytes() == data and read_only(p), rel
    state = M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()
    assert set(state) == set(want) and all(e["hmac_plain"] == hm(want[rel]) for rel, e in state.items())
    assert not any(rel.endswith(".voices.json") for rel in want)
    own_intact(w)
    no_strays(w)


@pytest.mark.parametrize("pending, why", [(lambda: [".sx3-workspace/live/x.app.md"], "pending_here"), (lambda: None, "pending_unknown")])
def test_m2_to_m3_is_refused_while_a_call_still_waits_here(tmp_path, pending, why):
    # QA live (0.36.1): a call a quit left in the workspace has no server copy yet; after the flip no pass sent it
    w = world(tmp_path)
    s = switcher(w, pending_here=pending)
    assert why in s.plan("M3").blockers
    r = s.to_copy()
    assert r.status == "refused" and r.reason == why and w.host.mode == "M2" and w.host.calls == []
    no_strays(w)


def test_m3_catch_up_lands_a_late_call_once_and_never_touches_known_files(tmp_path):
    # QA live (0.36.1): a call sent only after the project moved to M3 lands in the copy, checked and read-only
    w = world(tmp_path)
    assert switcher(w).to_copy().status == "done"
    before = {rel: (w.root / rel).read_bytes() for rel in pacenote_expected(w)}
    late = b"# Live transcript: Release call 2\n[10:00:01] Mike (en): ship it, Emily\n"
    w.store.add("live/2026-12-24-release-2/2026-12-24-1000-release-2.app.md", late)
    w.store.downloads.clear()
    r = switcher(w, mode="M3").catch_up()
    p = w.root / "live" / "2026-12-24-release-2" / "2026-12-24-1000-release-2.app.md"
    assert r.status == "done" and r.written == ["live/2026-12-24-release-2/2026-12-24-1000-release-2.app.md"]
    assert p.read_bytes() == late and read_only(p) and w.host.mode == "M3"
    assert w.store.downloads == ["live/2026-12-24-release-2/2026-12-24-1000-release-2.app.md"]   # nothing else again
    state = M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()
    assert state[r.written[0]]["origin"] == "pacenote" and state[r.written[0]]["hmac_plain"] == hm(late)
    assert {rel: (w.root / rel).read_bytes() for rel in before} == before
    w.store.downloads.clear()
    assert switcher(w, mode="M3").catch_up().written == [] and w.store.downloads == []
    own_intact(w)
    no_strays(w)


def test_catch_up_is_only_for_m3(tmp_path):
    w = world(tmp_path)
    r = switcher(w).catch_up()
    assert r.status == "refused" and r.reason == "not_m3"


def test_m2_to_m3_adopts_a_file_that_is_already_there_and_never_downloads_it(tmp_path):
    w = world(tmp_path)
    switcher(w).to_copy()
    n = len(w.store.downloads)
    r = switcher(w, mode="M2").to_copy()                       # run again (a restart): nothing new to fetch
    assert r.status == "done" and len(w.store.downloads) - n == sum(
        1 for o in w.store.objs.values() if o["origin"] == "pacenote" and o["kind"] == "work_archive")


def test_m2_to_m3_conflict_overwrites_nothing_and_stays_in_m2(tmp_path):
    w = world(tmp_path)
    p = w.root / "lessons.md"
    p.write_bytes(b"made by another app since the migration")
    r = switcher(w).to_copy()
    assert r.status == "blocked" and r.conflicts == ["lessons.md"]
    assert p.read_bytes() == b"made by another app since the migration"
    assert w.host.mode == "M2" and w.host.calls == []


def test_m2_to_m3_skips_expired_recordings_and_colleagues_material(tmp_path):
    w = world(tmp_path)
    w.store.add("video/old.recording.mp4", b"old", expired=True)
    w.store.add("live/colleague/their.md", b"theirs", mine=False)
    r = switcher(w).to_copy()
    assert r.status == "done" and r.expired == ["video/old.recording.mp4"]
    assert not (w.root / "live/colleague").exists() and "live/colleague/their.md" not in w.store.downloads


def test_a_voice_print_from_the_server_is_never_written(tmp_path):
    w = world(tmp_path)
    w.store.add("live/x/.work/2026-11-05-1430-weekly-sync.voices.json", b"[0.1]")
    r = switcher(w).to_copy()
    assert r.status == "incomplete" and r.failed
    assert not (w.root / "live/x").exists()
    assert w.host.mode == "M2"


# =========================================================================================== M3 > M2

def m3_world(tmp_path):
    w = world(tmp_path)
    assert switcher(w).to_copy().status == "done"
    w.store.downloads.clear()
    return w


def test_m3_to_m2_removes_matching_copy_files_and_keeps_own_files(tmp_path):
    w = m3_world(tmp_path)
    r = switcher(w).to_server()
    assert r.status == "done" and w.host.mode == "M2" and r.aside == {}
    assert set(r.removed) == set(pacenote_expected(w))
    for rel in pacenote_expected(w):
        assert not (w.root / rel).exists(), rel
    own_intact(w)
    assert M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries() == {}
    assert w.store.deleted == []                               # nothing on the server is touched by this switch


def test_m3_to_m2_saves_a_differing_copy_file_aside_first(tmp_path):
    w = m3_world(tmp_path)
    p = w.root / "lessons.md"
    os.chmod(p, 0o644)
    p.write_bytes(b"edited by another app")
    r = switcher(w).to_server()
    assert r.status == "done" and not p.exists()
    saved = Path(r.aside["lessons.md"])
    assert saved.read_bytes() == b"edited by another app"
    assert w.tmp / "aside" in saved.parents


def test_m3_to_m2_does_not_remove_a_differing_file_when_the_aside_copy_cannot_be_made(tmp_path):
    w = m3_world(tmp_path)
    p = w.root / "lessons.md"
    os.chmod(p, 0o644)
    p.write_bytes(b"edited")
    r = switcher(w, aside_dir=None).to_server()
    assert r.status == "blocked" and r.kept["lessons.md"] == "aside_failed"
    assert p.read_bytes() == b"edited" and w.host.mode == "M3"


def test_m3_to_m2_waits_for_the_backup_copy_and_removes_nothing_of_that_file(tmp_path):
    w = m3_world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")
    w.h.status.lack[oid] = {"backup_verified_at"}
    r = switcher(w).to_server()
    assert r.status == "waiting" and w.host.mode == "M3" and r.removed == []
    for rel, data in pacenote_expected(w).items():             # the copy stays whole, not half removed
        assert (w.root / rel).read_bytes() == data, rel
    assert set(M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()) == set(pacenote_expected(w))
    w.h.status.lack.clear()                                    # a night later
    r = switcher(w).to_server()
    assert r.status == "done" and w.host.mode == "M2" and not (w.root / "lessons.md").exists()


@pytest.mark.parametrize("lack", ["verified_at", "wrapped_key"])
def test_m3_to_m2_keeps_a_file_whose_object_is_not_verified(tmp_path, lack):
    w = m3_world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")
    w.h.status.lack[oid] = {lack}
    r = switcher(w).to_server()
    assert r.status == "blocked" and (w.root / "lessons.md").is_file() and w.host.mode == "M3"


def test_m3_to_m2_never_removes_a_file_edited_after_it_was_checked(tmp_path):
    w = m3_world(tmp_path)
    p = w.root / "lessons.md"
    lessons = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")
    real = w.h.status

    def status(oid):                                           # another app writes while later files are checked
        if oid != lessons and p.read_bytes() == b"lessons":
            os.chmod(p, 0o644)
            p.write_bytes(b"edited during the check")
        return real(oid)
    r = switcher(w, status=status).to_server()
    assert r.status == "blocked" and r.kept["lessons.md"] == "changed_since_check"
    assert p.read_bytes() == b"edited during the check" and w.host.mode == "M3"


def test_m3_to_m2_keeps_a_file_that_is_not_a_confirmed_object(tmp_path):
    w = m3_world(tmp_path)
    oid = next(i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")
    w.store.objs[oid]["confirmed"] = False
    r = switcher(w).to_server()
    assert r.status == "blocked" and r.kept["lessons.md"] == "not_confirmed" and (w.root / "lessons.md").is_file()


def test_m3_to_m2_never_removes_in_a_cloud_synced_folder_but_still_flips(tmp_path):
    w = m3_world(tmp_path)
    r = switcher(w, is_cloud_synced=lambda p: True).to_server()
    assert r.status == "done" and w.host.mode == "M2" and r.removed == []
    assert all(v == "cloud_synced" for v in r.kept.values())
    for rel, data in pacenote_expected(w).items():
        assert (w.root / rel).read_bytes() == data


def test_m3_to_m2_unknown_cloud_answer_counts_as_synced(tmp_path):
    w = m3_world(tmp_path)
    r = switcher(w, is_cloud_synced=lambda p: None).to_server()
    assert r.removed == []


def test_m3_to_m2_never_touches_a_file_that_is_not_in_the_copy_manifest_or_is_own(tmp_path):
    w = m3_world(tmp_path)
    extra = w.root / "live" / "made-by-another-app.md"
    extra.write_bytes(b"new file by another app")
    state = M.MigrationManifest(w.tmp / "state" / "copy-p1.json")
    state.update("notes-from-mike.txt", hmac_plain=hm(OWN_FILES["notes-from-mike.txt"]), object_id="o-x",
                 origin="pacenote")                           # a wrong note: the fresh inventory says `own`
    r = switcher(w).to_server()
    assert extra.read_bytes() == b"new file by another app"
    assert r.kept["notes-from-mike.txt"] == "not_pacenote"
    own_intact(w)


def test_m3_to_m2_never_removes_a_speakers_file_without_a_proven_voice_store(tmp_path):
    w = m3_world(tmp_path)
    r = switcher(w, voice_store_has=None).to_server()
    sp = [rel for rel in r.kept if rel.endswith(".speakers.json")]
    assert sp and all(r.kept[rel] == "voice_store_not_proven" for rel in sp)
    assert all((w.root / rel).is_file() for rel in sp)
    assert r.status == "done"                                  # left in place, as in T9


# ====================================================================================== M2 or M3 > M1

def test_m3_to_m1_uses_the_copy_files_and_downloads_only_the_rest(tmp_path):
    w = m3_world(tmp_path)
    r = switcher(w).to_local()
    assert r.status == "done" and w.host.mode == "M1"
    plain = [rel for rel in w.store.downloads if not rel.endswith(".work.zip")]
    assert plain == []                                         # every copy file was already the object
    assert not any(read_only(w.root / rel) for rel in pacenote_expected(w))
    assert M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries() == {}
    own_intact(w)


def test_m3_copy_files_stay_read_only_when_the_way_to_m1_stops_before_the_flip(tmp_path):
    for stop in ("flip", "refusal"):
        w = m3_world(tmp_path / stop)
        if stop == "flip":
            s = switcher(w, set_mode=lambda pid, to: False)
        else:
            answers = iter([[], ["now pending"]])
            s = switcher(w, pending_here=lambda: next(answers))
        r = s.to_local()
        assert r.status != "done" and w.host.mode == "M3" and w.store.deleted == []
        assert all(read_only(w.root / rel) for rel in pacenote_expected(w)), stop
        assert set(M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries()) == set(pacenote_expected(w))


@pytest.mark.parametrize("what,reason", [("org", "org_forbids_m1"), ("elsewhere", "other_mac_pending"),
                                         ("here", "pending_here")])
def test_the_way_back_to_m1_is_refused_and_changes_nothing(tmp_path, what, reason):
    w = world(tmp_path)
    kw = {}
    if what == "org":
        w.store.org_forbids = True
    elif what == "elsewhere":
        w.store.elsewhere = ["live/2026-11-06-sync/x.md"]
    else:
        kw["pending_here"] = lambda: [".sx3-workspace/live/y.md"]
    before = snapshot(w.root)
    r = switcher(w, **kw).to_local()
    assert r.status == "refused" and r.reason == reason
    assert w.store.downloads == [] and w.store.deleted == [] and w.host.calls == []
    assert snapshot(w.root) == before


def test_an_unknown_answer_to_a_refusal_question_refuses(tmp_path):
    def boom():
        raise OSError("offline")
    for patch in ({"org": "maybe"}, {"org": None}, {"elsewhere": None}, {"elsewhere": boom}):
        w = world(tmp_path / "w{}".format(abs(hash(str(sorted(patch.items()))))))
        if "org" in patch:
            w.store.org_forbids = patch["org"]
        else:
            w.store.pending_elsewhere = (lambda v=patch["elsewhere"]: v() if callable(v) else v)
        r = switcher(w).to_local()
        assert r.status == "refused", patch
        assert w.store.downloads == [] and w.store.delete_calls == 0
    w = world(tmp_path / "wnone")
    assert switcher(w, pending_here=None).to_local().status == "refused"


def test_to_m1_never_overwrites_and_never_downloads_colleagues_material(tmp_path):
    w = world(tmp_path)
    # an own file added from another Mac, absent here; one whose path exists here with other bytes
    w.store.add("notes-from-another-mac.txt", b"from the other Mac", origin="own")
    w.store.add("live/sources/pricing-v2.md", b"server version", origin="own")
    (w.root / "live/sources/pricing-v2.md").write_bytes(b"the person's file at the same path")
    w.store.add("live/colleague/their.md", b"theirs", mine=False)
    r = switcher(w).to_local()
    assert r.status == "done"
    assert (w.root / "notes-from-another-mac.txt").read_bytes() == b"from the other Mac"
    assert (w.root / "live/sources/pricing-v2.md").read_bytes() == b"the person's file at the same path"
    assert (w.root / "live/sources/pricing-v2 (from server).md").read_bytes() == b"server version"
    assert not (w.root / "live/colleague").exists()
    assert all(not i.startswith("o-") or w.store.objs[i]["mine"] for i in w.store.deleted)
    colleague = next(i for i, o in w.store.objs.items() if not o["mine"])
    assert colleague not in w.store.deleted
    own_intact(w)


def test_expired_recordings_are_counted_not_failed_and_leave_with_the_delete(tmp_path):
    w = world(tmp_path)
    oid = w.store.add("video/2026-09-01-0900-old.recording.mp4", b"gone", expired=True)
    r = switcher(w).to_local()
    assert r.status == "done" and r.expired == ["video/2026-09-01-0900-old.recording.mp4"]
    assert oid in w.store.deleted and not (w.root / "video/2026-09-01-0900-old.recording.mp4").exists()


def test_the_graph_comes_back_before_the_flip_or_nothing_flips(tmp_path):
    w = world(tmp_path)
    assert switcher(w, restore_graph=None).to_local().status == "blocked"
    assert switcher(w, restore_graph=lambda pid: False).to_local().reason == "graph_not_restored"
    def boom(pid):
        raise OSError("sqlite")
    assert switcher(w, restore_graph=boom).to_local().status == "incomplete"
    assert w.host.mode == "M2" and w.store.deleted == []


def test_a_server_that_changed_while_downloading_blocks_the_flip(tmp_path):
    w = world(tmp_path)
    w.store.on_listing = lambda n: w.store.add("late.md", b"added meanwhile") if n == 2 else None
    r = switcher(w).to_local()
    assert r.status == "incomplete" and r.reason == "server_changed"
    assert w.host.mode == "M2" and w.store.deleted == []
    r = switcher(w).to_local()                                 # the next run downloads the late file too
    assert r.status == "done" and (w.root / "late.md").read_bytes() == b"added meanwhile"


def test_a_file_that_changes_on_disk_before_the_flip_blocks_it(tmp_path):
    w = world(tmp_path)
    w.store.on_listing = lambda n: (w.root / "lessons.md").write_bytes(b"spoiled") if n == 2 else None
    r = switcher(w).to_local()
    assert r.status == "incomplete" and r.failed.get("lessons.md") == "verify_failed"
    assert w.host.mode == "M2" and w.store.deleted == []


def test_after_the_flip_a_missing_local_file_stops_the_server_delete(tmp_path):
    w = world(tmp_path)
    real = w.host.set_mode

    def flip_then_die(pid, to):
        real(pid, to)
        raise Kill("after the flip")
    with pytest.raises(Kill):
        switcher(w, set_mode=flip_then_die).to_local()
    assert w.host.mode == "M1" and w.store.deleted == []
    (w.root / "lessons.md").unlink()                           # lost before the resume
    r = switcher(w).to_local()
    assert r.status == "blocked" and r.reason == "local_file_missing" and w.store.deleted == []
    (w.root / "lessons.md").write_bytes(w.store.objs[next(
        i for i, o in w.store.objs.items() if o["rel"] == "lessons.md")]["data"])
    assert switcher(w).to_local().status == "done" and w.store.deleted


def test_a_failed_server_delete_is_retried_without_a_new_download(tmp_path):
    w = world(tmp_path)
    real = w.store.delete
    w.store.delete = lambda ids: False
    r = switcher(w).to_local()
    assert r.status == "delete_pending" and w.host.mode == "M1"
    n = len(w.store.downloads)
    w.store.delete = real
    r = switcher(w).to_local()
    assert r.status == "done" and w.store.deleted and len(w.store.downloads) == n


def test_a_second_runner_is_busy(tmp_path):
    w = world(tmp_path)
    from livetips_m0 import filelock
    with filelock.locked(str(w.tmp / "state" / "copy-p1.json") + ".run", timeout=0):
        assert switcher(w).to_local().status == "busy"


def test_the_plan_shows_count_size_and_expired_before_anything_moves(tmp_path):
    w = world(tmp_path)
    w.store.add("video/old.recording.mp4", b"old", expired=True)
    p = switcher(w).plan("M1")
    assert p.count == len(w.store.objs) - 1 and p.expired == ["video/old.recording.mp4"]
    assert p.size == sum(o["size"] for o in w.store.objs.values() if not o["expired"])
    p3 = switcher(w).plan("M3")
    assert p3.count == sum(1 for o in w.store.objs.values() if o["origin"] == "pacenote" and not o["expired"])
    assert w.store.downloads == []


# ============================================================================= kill at every step of a switch

def _hook(w, sw, monkeypatch):
    w.store.step = sw.step
    w.host.step = sw.step
    real_move, real_ro, real_rw, real_rm, real_write = S._move_in, S._make_read_only, S._make_writable, \
        S._remove_file, M._atomic_write

    def around(f):
        def g(*a, **k):
            sw.step()
            r = f(*a, **k)
            sw.step()
            return r
        return g
    monkeypatch.setattr(S, "_move_in", around(real_move))
    monkeypatch.setattr(S, "_make_read_only", around(real_ro))
    monkeypatch.setattr(S, "_make_writable", around(real_rw))
    monkeypatch.setattr(S, "_remove_file", around(real_rm))

    def write(path, data, tmp_dir=None):
        sw.step()
        real_write(path, data, tmp_dir)
        sw.step()
    monkeypatch.setattr(M, "_atomic_write", write)


def _kill_run(tmp_path, monkeypatch, build, call, invariants, finish):
    sw = Switch()
    with monkeypatch.context() as mp:
        w = build(tmp_path / "clean")
        _hook(w, sw, mp)
        assert call(switcher(w)).status == "done"
        total = sw.points
        finish(w)
    assert total > 10
    for k in range(1, total + 1):
        with monkeypatch.context() as mp:
            sw.points, sw.at = 0, None                         # the world is built without a kill
            w = build(tmp_path / "k{}".format(k))
            _hook(w, sw, mp)
            sw.points, sw.at = 0, k
            with pytest.raises(Kill):
                call(switcher(w))
            sw.at = None
            invariants(w, k)
            r = call(switcher(w))                              # a fresh process: the mode is what the host has now
            assert r.status == "done", (k, r)
            finish(w)


def test_kill_at_every_step_of_the_way_back_to_m1(tmp_path, monkeypatch):
    def invariants(w, k):
        own_intact(w)
        if w.host.mode != "M1":
            assert w.store.deleted == [] and w.host.calls == [], k           # nothing on the server before the flip
        else:
            for rel in S.Switcher("p1", w.root, M.MigrationManifest(w.tmp / "state" / "copy-p1.json"),
                                  mode="M1", server=w.store, hmac_file=hmac_file,
                                  set_mode=w.host.set_mode)._sw().get("files", {}):
                assert (w.root / rel).is_file(), (k, rel)                    # a delete only with every file here
        assert M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries() is not None

    def finish(w):
        assert w.host.mode == "M1" and w.store.deleted
        for rel, data in pacenote_expected(w).items():
            assert (w.root / rel).read_bytes() == data, rel
        own_intact(w)
        no_strays(w)

    _kill_run(tmp_path, monkeypatch, world, lambda s: s.to_local(), invariants, finish)


def test_kill_at_every_step_of_m3_to_m1(tmp_path, monkeypatch):
    def invariants(w, k):
        own_intact(w)
        if w.host.mode == "M3":
            assert w.store.deleted == [] and "M1" not in w.host.calls, k
            for rel in pacenote_expected(w):                                 # still a proper copy before the flip
                assert read_only(w.root / rel), (k, rel)

    def finish(w):
        assert w.host.mode == "M1" and w.store.deleted
        for rel, data in pacenote_expected(w).items():
            p = w.root / rel
            assert p.read_bytes() == data and not read_only(p), rel
        assert M.MigrationManifest(w.tmp / "state" / "copy-p1.json").entries() == {}   # gone on a resume too
        own_intact(w)
        no_strays(w)

    _kill_run(tmp_path, monkeypatch, m3_world, lambda s: s.to_local(), invariants, finish)


def test_kill_at_every_step_of_m2_to_m3(tmp_path, monkeypatch):
    def invariants(w, k):
        own_intact(w)
        if w.host.mode == "M2":
            assert w.host.calls == []
        assert w.store.deleted == []

    def finish(w):
        assert w.host.mode == "M3"
        for rel, data in pacenote_expected(w).items():
            assert (w.root / rel).read_bytes() == data and read_only(w.root / rel), rel
        own_intact(w)
        no_strays(w)

    _kill_run(tmp_path, monkeypatch, world, lambda s: s.to_copy(), invariants, finish)


def test_kill_at_every_step_of_m3_to_m2(tmp_path, monkeypatch):
    def build(p):
        w = m3_world(p)
        return w

    def invariants(w, k):
        own_intact(w)
        assert w.store.deleted == []
        for rel, data in pacenote_expected(w).items():
            p = w.root / rel
            assert not p.exists() or p.read_bytes() == data, (k, rel)        # removed whole, never cut

    def finish(w):
        assert w.host.mode == "M2"
        for rel in pacenote_expected(w):
            assert not (w.root / rel).exists(), rel
        own_intact(w)

    _kill_run(tmp_path, monkeypatch, build, lambda s: s.to_server(), invariants, finish)


# ======================================================================================== the six switches

def _chain_step(w, ok_mode):
    """Own files against the constants they were made from (not a snapshot taken after M1 > M2), and no server twin
    next to any of them."""
    assert w.host.mode == ok_mode
    for rel, data in OWN_FILES.items():
        p = w.root / rel
        assert p.read_bytes() == data, (ok_mode, rel)
        assert not list(p.parent.glob(glob_escape(p.stem) + " (from server*")), (ok_mode, rel)
    no_strays(w)


def glob_escape(s: str) -> str:
    return "".join("[{}]".format(c) if c in "*?[" else c for c in s)


def test_own_files_are_byte_identical_across_all_six_switches(tmp_path):
    """A: M1 > M2 > M3 > M2 > M1. B: M1 > M3 > M1. Together the six switches of spec 8.5."""
    a = world(tmp_path / "a")                                   # M1 > M2 (migration, flip, local delete)
    _chain_step(a, "M2")
    assert not (a.root / "lessons.md").exists()                 # Pacenote's originals left, own files stayed
    assert switcher(a).to_copy().status == "done"               # M2 > M3
    _chain_step(a, "M3")
    assert switcher(a).to_server().status == "done"             # M3 > M2
    _chain_step(a, "M2")
    assert switcher(a).to_local().status == "done"              # M2 > M1
    _chain_step(a, "M1")
    assert a.store.deleted

    b = world(tmp_path / "b", local_delete=False)               # M1 > M3 (migration, flip, nothing removed)
    state = M.MigrationManifest(tmp_path / "b" / "state" / "copy-p1.json", project_root=b.root)
    adopted = S.Switcher("p1", b.root, state, mode="M3", server=b.store, hmac_file=hmac_file,
                         set_mode=b.host.set_mode).adopt_copy(b.h.m)
    assert "lessons.md" in adopted and not any(r in adopted for r in OWN_FILES)
    assert read_only(b.root / "lessons.md")
    b.host.mode = "M3"
    own_intact(b)
    assert switcher(b).to_local().status == "done"              # M3 > M1
    _chain_step(b, "M1")
    assert (b.root / "lessons.md").read_bytes() == b"lessons"   # Pacenote's file is still the person's file in M1
    assert not read_only(b.root / "lessons.md")
    assert not read_only(b.root / SPEAKERS)                     # a copy file that got a twin is writable again too
