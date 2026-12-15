"""PB-122 engine-T11 (SX3 spec 1A.4, 1A.5): the M3 mirror.

Failing first (the row): a copy file edited by another process is restored and the edited version is saved aside; a new
file by another app is uploaded, never deleted. On the base there is no `sx3/mirror.py`, so every test here fails at the
import. The server is a small fake with the shapes of the SX3 spec; `hmac_file` and `unpack` are fakes, as in the
switch tests."""
import hashlib
import hmac
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from livetips_m0 import filelock
from livetips_m0.sx3 import migrate as M
from livetips_m0.sx3 import mirror as R

KEY = b"test-dedup-key"
DAY = 86400.0
CALL = "live/2026-03-02-kickoff"
NOTES = CALL + "/kickoff.notes.md"
SHEET = CALL + "/kickoff.sheet.md"
MEMBER = CALL + "/.work/pages.json"
ARCHIVE = CALL + "/kickoff.work.zip"


def hm(data: bytes) -> str:
    return hmac.new(KEY, data, hashlib.sha256).hexdigest()


def hmac_file(p) -> str:
    return hm(Path(p).read_bytes())


def unpack(obj, path):
    packed = json.loads(Path(path).read_bytes())
    base = obj["rel"].rsplit("/", 1)[0]
    return [("{}/.work/{}".format(base, n), t.encode("utf-8")) for n, t in sorted(packed.items())]


class Store:
    def __init__(self):
        self.objs = {}
        self.downloads = []
        self.fail = set()
        self.unreadable = False
        self.step = lambda: None

    def add(self, rel, data, *, kind="project_file", confirmed=True, mine=True, oid=None, hmac_of=None):
        oid = oid or "o-" + hashlib.sha256(rel.encode()).hexdigest()[:10]
        self.objs[oid] = dict(object_id=oid, rel=rel, kind=kind, origin="pacenote", hmac_plain=hmac_of or hm(data),
                              mine=mine, confirmed=confirmed, expired=False, data=data)
        return oid

    def objects(self):
        if self.unreadable:
            raise OSError("offline")
        return [{k: v for k, v in o.items() if k != "data"} for o in self.objs.values()]

    def download(self, obj, dest):
        self.step()
        self.downloads.append(obj["rel"])
        if obj["rel"] in self.fail:
            raise OSError("connection lost")
        Path(dest).write_bytes(self.objs[obj["object_id"]]["data"])


class Events:
    def __init__(self):
        self.items = []

    def __call__(self, name, **fields):
        self.items.append((name, fields))


def read_only(p) -> bool:
    return not (os.stat(p).st_mode & stat.S_IWUSR)


def world(tmp_path, mode="M3"):
    root = tmp_path / "proj"
    (root / CALL / ".work").mkdir(parents=True)
    store = Store()
    w = SimpleNamespace(root=root, store=store, tmp=tmp_path, mode=mode, events=Events(), uploads=[], clock=[1_000_000.0],
                        upload_ok=True, kinds={}, flags={})
    w.state = M.MigrationManifest(tmp_path / "state" / "copy-p1.json", project_root=root)
    w.aside = tmp_path / "overwritten" / "p1"

    def upload_own(rel, path):
        w.uploads.append((rel, Path(path).read_bytes()))
        return w.upload_ok

    w.upload_own = upload_own
    return w


def copy_file(w, rel, data, *, member=False, oid=None, kind="project_file"):
    """A Pacenote file as `Switcher.to_copy` leaves it: on disk read-only, in the manifest, on the server."""
    p = w.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.chmod(p, stat.S_IREAD)
    if member:
        oid = oid or w.store.add(ARCHIVE, json.dumps({rel.rsplit("/", 1)[-1]: data.decode()}).encode(),
                           kind="work_archive")
    else:
        oid = oid or w.store.add(rel, data, kind=kind)
    st = os.stat(p)
    w.state.update(rel, hmac_plain=hm(data), object_id=oid, size=st.st_size, mtime_ns=st.st_mtime_ns, origin="pacenote",
                   member=member)
    return oid


def inventory(w):
    def inv(root):
        return [{"rel": f.relative_to(root).as_posix(), "origin": "pacenote",
                 "kind": w.kinds.get(f.relative_to(root).as_posix(), "project_file"),
                 **w.flags.get(f.relative_to(root).as_posix(), {})}
                for f in sorted(Path(root).rglob("*")) if f.is_file() and ".sx3-tmp" not in f.parts]
    return inv


def mirror(w, **kw):
    args = dict(mode=w.mode, server=w.store, hmac_file=hmac_file, inventory=inventory(w), upload_own=w.upload_own,
                unpack=unpack, overwritten_dir=w.aside, tmp_dir=w.tmp / "tmp", events=w.events, now=lambda: w.clock[0])
    args.update(kw)
    return R.Mirror("p1", w.root, w.state, **args)


def set_text(p, data):
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    Path(p).write_bytes(data)


# ------------------------------------------------------------------------------------------------ the two row tests

def test_row_edited_copy_file_is_restored_and_the_edit_saved_aside(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"notes by Emily\n")
    set_text(w.root / NOTES, b"notes by Emily, edited in another app\n")
    res = mirror(w).check()
    assert res.status == "done" and res.restored == {NOTES: "changed"}
    assert (w.root / NOTES).read_bytes() == b"notes by Emily\n" and read_only(w.root / NOTES)
    saved = Path(res.aside[NOTES])
    assert saved.read_bytes() == b"notes by Emily, edited in another app\n"
    assert saved.is_relative_to(w.aside)
    assert w.events.items == [(R.EVENT_RESTORED, dict(project_id="p1", rel=NOTES, kind="changed", aside=str(saved)))]
    assert w.state.get(NOTES)["size"] == len(b"notes by Emily\n")


def test_row_new_file_by_another_app_is_uploaded_never_deleted(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"notes by Mike\n")
    new = w.root / CALL / "mike-plan.md"                      # a call folder: still not a Pacenote file
    new.write_bytes(b"Mike's plan\n")
    res = mirror(w).check()
    assert res.uploaded == [CALL + "/mike-plan.md"] and w.uploads == [(CALL + "/mike-plan.md", b"Mike's plan\n")]
    assert new.read_bytes() == b"Mike's plan\n" and not read_only(new)
    again = mirror(w).check()                                  # nothing new: not sent twice
    assert again.uploaded == [] and len(w.uploads) == 1
    new.write_bytes(b"Mike's plan, v2\n")                      # changed own file goes up again, never replaced
    assert mirror(w).check().uploaded == [CALL + "/mike-plan.md"]
    new.unlink()                                               # removed locally: only listed, nothing deleted anywhere
    gone = mirror(w).check()
    assert gone.own_still_on_server == [CALL + "/mike-plan.md"] and not hasattr(w.store, "delete")


# ------------------------------------------------------------------------------------------------------ the rest

def test_deleted_file_is_restored_read_only(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    os.chmod(w.root / NOTES, stat.S_IREAD | stat.S_IWRITE)
    (w.root / NOTES).unlink()
    res = mirror(w).check()
    assert res.restored == {NOTES: "deleted"} and res.aside == {}
    assert (w.root / NOTES).read_bytes() == b"n\n" and read_only(w.root / NOTES)


def test_restore_recreates_a_removed_folder(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    os.chmod(w.root / NOTES, stat.S_IREAD | stat.S_IWRITE)
    (w.root / NOTES).unlink()
    (w.root / CALL / ".work").rmdir()
    (w.root / CALL).rmdir()
    assert mirror(w).check().restored == {NOTES: "deleted"}
    assert (w.root / NOTES).exists()


def test_renamed_file_comes_back_and_the_renamed_one_stays_as_own(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"notes\n")
    moved = w.root / CALL / "renamed-notes.md"
    os.chmod(w.root / NOTES, stat.S_IREAD | stat.S_IWRITE)
    (w.root / NOTES).rename(moved)
    res = mirror(w).check()
    assert res.restored == {NOTES: "renamed"} and res.renamed_to == {NOTES: CALL + "/renamed-notes.md"}
    assert (w.root / NOTES).read_bytes() == b"notes\n" and moved.read_bytes() == b"notes\n"
    assert res.uploaded == [CALL + "/renamed-notes.md"]       # the person's file now; never deleted


def test_archive_member_is_restored_from_the_verified_archive(tmp_path):
    w = world(tmp_path)
    copy_file(w, MEMBER, b'{"p": 1}', member=True)
    set_text(w.root / MEMBER, b"tampered")
    res = mirror(w).check()
    assert res.restored == {MEMBER: "changed"} and (w.root / MEMBER).read_bytes() == b'{"p": 1}'
    assert Path(res.aside[MEMBER]).read_bytes() == b"tampered"
    assert w.store.downloads == [ARCHIVE]


def test_archive_that_does_not_hash_is_not_trusted(tmp_path):
    w = world(tmp_path)
    oid = copy_file(w, MEMBER, b'{"p": 1}', member=True)
    w.store.objs[oid]["hmac_plain"] = "0" * 64
    set_text(w.root / MEMBER, b"tampered")
    res = mirror(w).check()
    assert res.restored == {} and res.failed == {MEMBER: "archive_unavailable"}
    assert (w.root / MEMBER).read_bytes() == b"tampered" and res.aside == {}


@pytest.mark.parametrize("fault,why", [("download", "download_failed"), ("unreadable", "server_unreadable"),
                                       ("gone", "not_on_server"), ("unconfirmed", "not_on_server"),
                                       ("newer", "server_newer"), ("garbage", "hmac_mismatch")])
def test_failed_restore_keeps_the_edited_file_and_saves_nothing(tmp_path, fault, why):
    w = world(tmp_path)
    oid = copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"my edit\n")
    if fault == "download":
        w.store.fail.add(NOTES)
    elif fault == "unreadable":
        w.store.unreadable = True
    elif fault == "gone":
        del w.store.objs[oid]
    elif fault == "unconfirmed":
        w.store.objs[oid]["confirmed"] = False
    elif fault == "newer":
        w.store.objs[oid]["hmac_plain"] = hm(b"revision 2\n")
        w.store.objs[oid]["data"] = b"revision 2\n"
    else:
        w.store.objs[oid]["data"] = b"not what it says\n"
    res = mirror(w).check()
    assert res.restored == {} and res.failed == {NOTES: why} and res.aside == {}
    assert (w.root / NOTES).read_bytes() == b"my edit\n" and not w.aside.exists() and w.events.items == []


def test_someone_elses_object_is_never_restored(tmp_path):
    w = world(tmp_path)
    oid = copy_file(w, NOTES, b"good\n")
    w.store.objs[oid]["mine"] = False
    set_text(w.root / NOTES, b"edit\n")
    assert mirror(w).check().failed == {NOTES: "not_on_server"}


def test_aside_failure_keeps_the_edit(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"edit\n")
    res = mirror(w, overwritten_dir=None).check()
    assert res.failed == {NOTES: "aside_failed"} and (w.root / NOTES).read_bytes() == b"edit\n"


def test_speakers_file_is_never_replaced_or_uploaded(tmp_path):
    w = world(tmp_path)
    sp = CALL + "/.work/kickoff.speakers.json"
    copy_file(w, sp, b'{"s": 1}', member=True)
    set_text(w.root / sp, b'{"s": 1, "centroid": [0.1]}')
    new = w.root / CALL / "other.speakers.json"
    new.write_bytes(b'{"centroid": [0.2]}')
    res = mirror(w).check()
    assert res.restored == {} and (w.root / sp).read_bytes() == b'{"s": 1, "centroid": [0.1]}'
    assert w.uploads == []


def test_nothing_private_reaches_the_own_upload(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    for rel in (CALL + "/.work/new-page.json", CALL + "/x.voices.json", CALL + "/x.speakers.json",
                ".sx3-tmp/frag.tmp", "voices/mike.voices.json"):
        (w.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (w.root / rel).write_bytes(b"private")
    (w.root / "readme-by-mike.txt").write_bytes(b"public")
    res = mirror(w).check()
    assert [r for r, _d in w.uploads] == ["readme-by-mike.txt"] and res.uploaded == ["readme-by-mike.txt"]


def test_own_file_symlink_is_not_uploaded(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    secret = tmp_path / "outside.txt"
    secret.write_bytes(b"outside")
    try:
        os.symlink(secret, w.root / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks here")
    mirror(w).check()
    assert w.uploads == []


def test_failed_own_upload_is_retried(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    (w.root / "mike.txt").write_bytes(b"m")
    w.upload_ok = False
    res = mirror(w).check()
    assert res.uploaded == [] and res.own_failed == {"mike.txt": "upload_failed"}
    w.upload_ok = True
    assert mirror(w).check().uploaded == ["mike.txt"]
    assert (w.root / "mike.txt").read_bytes() == b"m"


def test_outside_m3_nothing_happens(tmp_path):
    w = world(tmp_path, mode="M2")
    copy_file(w, NOTES, b"n\n")
    set_text(w.root / NOTES, b"edit\n")
    (w.root / "mike.txt").write_bytes(b"m")
    res = mirror(w).check()
    assert (res.status, res.reason) == ("refused", "not_m3") and w.uploads == []
    assert (w.root / NOTES).read_bytes() == b"edit\n"


def test_switch_to_m1_holds_uploads_but_restores_still_run(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    set_text(w.root / NOTES, b"edit\n")
    with w.state.txn() as doc:
        doc["switch"] = {"from": "M3", "to": "M1", "phase": "flipped"}
        w.state.save(doc)
    (w.root / "doc (from server).md").write_bytes(b"twin")
    res = mirror(w).check()
    assert res.reason == "own_upload_held" and w.uploads == [] and res.uploaded == []
    assert res.restored == {NOTES: "changed"}
    with w.state.txn() as doc:
        doc["switch"] = {"from": "M3", "to": "M2", "phase": "download"}      # an unfinished switch to M2: no hold
        w.state.save(doc)
    assert mirror(w).check().uploaded == ["doc (from server).md"]


def test_pacenote_kinds_and_flags_never_go_up_raw(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    held = {"a.sheet.md": "sheet_md", "b.work.zip": "work_archive", "c.app.md": "transcript_app", "d": None}
    for name, kind in held.items():
        (w.root / name).write_bytes(b"verbatim text")
        w.kinds[name] = kind
    (w.root / "live" / "graph").mkdir(parents=True)
    (w.root / "live/graph/evidence.sqlite").write_bytes(b"sqlite")
    (w.root / "ok.txt").write_bytes(b"fine")
    res = mirror(w).check()
    assert [r for r, _d in w.uploads] == ["ok.txt"]
    assert set(res.own_failed) == set(held)


def test_inventory_flags_and_own_origin(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    for name in ("split.json", "mac.bin", "own.sheet.md", "plain.txt"):
        (w.root / name).write_bytes(b"x " + name.encode())
    w.flags["split.json"] = {"needs_split": True}
    w.flags["mac.bin"] = {"sidecar_class": "mac_only"}
    w.kinds["own.sheet.md"] = "sheet_md"                     # a Pacenote-looking name the inventory calls the person's own
    w.flags["own.sheet.md"] = {"origin": "own"}
    res = mirror(w).check()
    assert sorted(r for r, _d in w.uploads) == ["own.sheet.md", "plain.txt"]
    assert res.own_failed == {}


def test_deleted_speakers_file_is_put_back(tmp_path):
    w = world(tmp_path)
    sp = CALL + "/.work/kickoff.speakers.json"
    copy_file(w, sp, b'{"s": 1}', member=True)
    os.chmod(w.root / sp, stat.S_IREAD | stat.S_IWRITE)
    (w.root / sp).unlink()
    assert mirror(w).check().restored == {sp: "deleted"}
    assert (w.root / sp).read_bytes() == b'{"s": 1}'


def test_edit_after_the_hash_is_not_replaced_without_a_saved_copy(tmp_path, monkeypatch):
    w = world(tmp_path)
    copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"first edit\n")
    real = R.Mirror._save_aside

    def late_edit(self, rel, p, h):
        out = real(self, rel, p, h)
        set_text(p, b"second edit, longer\n")                  # the person saves again while the copy is made
        return out

    monkeypatch.setattr(R.Mirror, "_save_aside", late_edit)
    res = mirror(w).check()
    assert res.restored == {} and res.failed == {NOTES: "changed_since_check"}
    assert (w.root / NOTES).read_bytes() == b"second edit, longer\n"
    monkeypatch.setattr(R.Mirror, "_save_aside", real)
    assert mirror(w).check().restored == {NOTES: "changed"}       # the next pass saves the second edit too
    assert sorted(f.read_bytes() for f in w.aside.rglob("*") if f.is_file()) == \
        [b"first edit\n", b"second edit, longer\n"]


def test_busy_when_a_switch_holds_the_run_lock(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    set_text(w.root / NOTES, b"edit\n")
    with filelock.locked(str(w.state.path) + ".run", timeout=0) as f:
        assert f is not None
        assert mirror(w).check().status == "busy"
    assert (w.root / NOTES).read_bytes() == b"edit\n"


def test_untouched_copy_does_nothing_and_fixes_permissions(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"n\n")
    os.chmod(w.root / NOTES, stat.S_IREAD | stat.S_IWRITE)    # only the permission changed
    res = mirror(w).check()
    assert res.restored == {} and res.failed == {} and w.store.downloads == [] and read_only(w.root / NOTES)


# ---------------------------------------------------------------------------------------------- overwritten folder

def test_sweep_counts_from_the_save_not_from_the_files_age(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"edit from 40 days ago\n")
    old = w.root / NOTES
    os.utime(old, (w.clock[0] - 40 * DAY,) * 2)               # the edit itself is old; it is caught today
    res = mirror(w, overwritten_keep_days=30).check()
    saved = Path(res.aside[NOTES])
    os.utime(saved, (w.clock[0] - 40 * DAY,) * 2)             # even a copy that carries an old mtime
    w.clock[0] += 29 * DAY
    assert mirror(w, overwritten_keep_days=30).check().swept == [] and saved.exists()
    w.clock[0] += 2 * DAY                                      # 31 days after the save
    again = mirror(w, overwritten_keep_days=30).check()
    assert again.swept == [os.path.relpath(saved, w.aside).replace(os.sep, "/")] and not saved.exists()


def test_sweep_covers_unrecorded_versions_in_any_mode_and_only_this_project(tmp_path):
    w = world(tmp_path, mode="M2")                              # the project already left M3
    w.aside.mkdir(parents=True)
    old = w.aside / "live" / "x.notes.md.0123456789abcdef"      # a version the switch saved: no record in the manifest
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    os.utime(old, (w.clock[0] - 40 * DAY,) * 2)
    frag = w.aside / "y.md.0123.part"
    frag.write_bytes(b"half")
    os.utime(frag, (w.clock[0] - 40 * DAY,) * 2)
    recent = w.aside / "z.md.0123456789abcdef"
    recent.write_bytes(b"new")
    os.utime(recent, (w.clock[0] - 2 * DAY,) * 2)
    other = tmp_path / "overwritten" / "p2"
    other.mkdir(parents=True)
    (other / "x").write_bytes(b"y")
    os.utime(other / "x", (w.clock[0] - 400 * DAY,) * 2)
    res = mirror(w).sweep()
    assert sorted(res.swept) == ["live/x.notes.md.0123456789abcdef", "y.md.0123.part"]
    assert not old.exists() and not frag.exists() and recent.exists() and (other / "x").exists()
    assert mirror(w).check().reason == "not_m3"


def test_keep_days_is_a_parameter(tmp_path):
    w = world(tmp_path)
    copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"edit\n")
    saved = Path(mirror(w, overwritten_keep_days=2).check().aside[NOTES])
    w.clock[0] += 3 * DAY
    assert len(mirror(w, overwritten_keep_days=2).check().swept) == 1 and not saved.exists()


# ------------------------------------------------------------------------------------------- kill and rerun

class Kill(BaseException):                                   # not an Exception: the code's own handlers cannot eat it
    pass


def arm(monkeypatch, target, name, nth=1):
    """Raise Kill on the nth call of target.name, then behave. Returns (fired list, disarm)."""
    real = getattr(target, name)
    count, fired = [0], []

    def wrapper(*a, **k):
        count[0] += 1
        if count[0] == nth:
            fired.append(1)
            raise Kill()
        return real(*a, **k)

    monkeypatch.setattr(target, name, wrapper)
    return fired, (lambda: monkeypatch.setattr(target, name, real))


class KillingEvents(Events):
    def __init__(self):
        super().__init__()
        self.fired = []

    def __call__(self, name, **fields):
        if not self.fired:
            self.fired.append(1)
            raise Kill()
        super().__call__(name, **fields)


KILL_POINTS = ["move1", "move2", "writable", "read_only", "download", "update", "event"]


@pytest.mark.parametrize("point", KILL_POINTS)
def test_kill_at_every_step_loses_no_edit_and_a_rerun_finishes(tmp_path, monkeypatch, point):
    w = world(tmp_path)
    copy_file(w, NOTES, b"good\n")
    set_text(w.root / NOTES, b"my edit\n")
    if point == "event":
        w.events = KillingEvents()
        fired, disarm = w.events.fired, (lambda: None)
    else:
        target, name, nth = {"move1": (R, "_move_in", 1), "move2": (R, "_move_in", 2),
                             "writable": (R, "_make_writable", 1), "read_only": (R, "_make_read_only", 1),
                             "download": (w.store, "download", 1), "update": (w.state, "update", 1)}[point]
        fired, disarm = arm(monkeypatch, target, name, nth)
    with pytest.raises(Kill):
        mirror(w).check()
    assert fired, "the kill point was never reached"
    disarm()
    saved_now = [f.read_bytes() for f in w.aside.rglob("*") if f.is_file() and not f.name.endswith(".part")]
    assert b"my edit\n" in [(w.root / NOTES).read_bytes()] + saved_now   # in the file or saved aside, never neither
    mirror(w).check()
    assert (w.root / NOTES).read_bytes() == b"good\n" and read_only(w.root / NOTES)
    saved = [f.read_bytes() for f in w.aside.rglob("*") if f.is_file() and not f.name.endswith(".part")]
    assert saved == [b"my edit\n"]
    assert mirror(w).check().restored == {}                      # idempotent
    notices = [f for n, f in w.events.items if n == R.EVENT_RESTORED]
    assert point != "event" or [f["rel"] for f in notices] == [NOTES]   # the lost notice is sent on the rerun
