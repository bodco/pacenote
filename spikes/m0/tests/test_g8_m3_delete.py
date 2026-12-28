"""G8 (M3): Delete everywhere of a call in a project kept on the server with a copy on this PC.

QA on Dev (11abc991): after a delete that succeeded, the copy's watcher brought ten `.work` files of the call back from
the server, the transcript with names among them. The call's `.work` archive is uploaded without a call id, so the
server's call delete (app.purge_call) does not mark it, and the copy manifest (sx3/<project>/switch.json) still listed
the call's files, so the watcher restored every missing one. The local step of the delete now deletes every object of
the call on the server first (DELETE /v1/objects/{id}; the archive above all) and, under the copy's run lock, drops the
call's entries from the manifest and moves its files to the Recycle Bin. A server refusal, no network, an interruption
or a busy copy leaves every file on this PC and the manifest as it was; a second run finishes. Example people: Mike.
"""
import json
from pathlib import Path

import pytest

from livetips_m0 import call_layout as CL
from livetips_m0 import call_sync as CS
from livetips_m0 import filelock
from livetips_m0 import sx3_drive as D

SID = "proj-orbit"
KEY = "2026-12-23-1000-delete-test-a"
OTHER = "2026-12-23-1500-delete-test-a"


def world(tmp_path):
    data, root = tmp_path / "support", tmp_path / "Orbit"
    folder = root / "live" / "2026-12-23-delete-test-a"
    (folder / CL.WORK_DIR).mkdir(parents=True)
    (root / "video").mkdir()
    files = {f"live/2026-12-23-delete-test-a/{KEY}.app.md": ("o-t", False),
             f"live/2026-12-23-delete-test-a/{KEY}.app.notes.md": ("o-n", False),
             f"live/2026-12-23-delete-test-a/.work/{KEY}.app.tips.jsonl": ("o-arch", True),
             f"live/2026-12-23-delete-test-a/.work/{KEY}.app.named.md": ("o-arch", True),
             f"live/2026-12-23-delete-test-a/.work/{KEY}.app.sync.json": ("o-arch", True),
             f"video/{KEY}.recording.json": ("o-rec", False),
             f"live/2026-12-23-delete-test-a/{OTHER}.app.md": ("o-other", False),           # another call of the folder
             f"live/2026-12-23-delete-test-a/.work/{OTHER}.app.tips.jsonl": ("o-arch2", True)}
    entries = {}
    for rel, (oid, member) in files.items():
        (root / rel).write_text("x", encoding="utf-8")
        entries[rel] = {"origin": "pacenote", "object_id": oid, "hmac_plain": "h", "member": member}
    man = data / "sx3" / SID / "switch.json"
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    p = {"name": "Orbit", "slug": "orbit", "root": str(root), "storage_mode": "server_copy"}
    (data / "projects.json").write_text(json.dumps({"projects": [p]}), encoding="utf-8")
    return data, root, p, man, folder / f"{KEY}.app.md"


class Api:
    """DELETE /v1/objects/{id} and GET /v1/objects (every revision with current_only=false; `listing` holds the live
    objects, a delete takes one out). `pages` splits the list; `list_fails` answers the list with that exception."""

    def __init__(self, answers=None, listing=None, pages=1, list_fails=None):
        self.deleted, self.answers = [], answers or {}
        self.listing, self.pages, self.list_fails, self.lists = list(listing or []), pages, list_fails, []

    def call(self, method, path, body=None, **kw):
        if method == "GET":
            assert path.startswith("/v1/objects?") and "current_only=false" in path
            self.lists.append(path)
            if self.list_fails is not None:
                raise self.list_fails
            n = max(1, -(-len(self.listing) // self.pages))
            i = int(path.split("cursor=")[1].split("&")[0]) if "cursor=" in path else 0
            nxt = i + n if i + n < len(self.listing) else None
            return 200, json.dumps({"items": self.listing[i:i + n], "next_cursor": str(nxt) if nxt else None}).encode()
        assert method == "DELETE" and path.startswith("/v1/objects/")
        oid = path.rsplit("/", 1)[-1]
        a = self.answers.get(oid, 204)
        if isinstance(a, Exception):
            raise a
        self.deleted.append(oid)
        self.listing = [x for x in self.listing if x["object_id"] != oid]
        return a, b""


def trash_into(bin_):
    def trash(path):
        bin_.append(Path(path).name)
    return trash


def left(man):
    return set(json.loads(man.read_text(encoding="utf-8"))["entries"])


def test_every_object_of_the_call_goes_from_the_server_and_its_entries_from_the_copy(tmp_path):
    data, root, p, man, md = world(tmp_path)
    api, bin_ = Api(), []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_))
    assert out["ok"] and out["objects"] == 4, out
    assert sorted(api.deleted) == ["o-arch", "o-n", "o-rec", "o-t"]              # never the other call's
    assert left(man) == {f"live/2026-12-23-delete-test-a/{OTHER}.app.md",
                         f"live/2026-12-23-delete-test-a/.work/{OTHER}.app.tips.jsonl"}
    assert f"{KEY}.app.md" in bin_ and f"{KEY}.recording.json" in bin_


@pytest.mark.parametrize("why", [CS.ServerError(500, "busy"), CS.Offline("no network"), 403])
def test_a_refused_or_offline_server_leaves_every_file_and_the_manifest(tmp_path, why):
    data, root, p, man, md = world(tmp_path)
    before = man.read_text(encoding="utf-8")
    bin_ = []
    out = D.delete_call(Api({"o-n": why}), data, p, SID, md, trash=trash_into(bin_))
    assert not out["ok"] and bin_ == [] and man.read_text(encoding="utf-8") == before
    assert out["error"] in ("server", "offline")


def test_an_interrupted_delete_finishes_on_the_next_run(tmp_path):
    data, root, p, man, md = world(tmp_path)
    bin_ = []
    first = D.delete_call(Api({"o-t": CS.Offline("gone")}), data, p, SID, md, trash=trash_into(bin_))
    assert not first["ok"] and bin_ == [] and len(left(man)) == 8
    again = Api({"o-arch": 410, "o-n": 404})                                     # already gone counts as gone
    out = D.delete_call(again, data, p, SID, md, trash=trash_into(bin_))
    assert out["ok"] and len(left(man)) == 2 and bin_


def test_a_busy_copy_changes_nothing(tmp_path):
    data, root, p, man, md = world(tmp_path)
    before, bin_ = man.read_text(encoding="utf-8"), []
    with filelock.locked(str(man) + ".run", timeout=0) as f:
        assert f is not None
        out = D.delete_call(Api(), data, p, SID, md, trash=trash_into(bin_), wait=0)
    assert out == {"ok": False, "error": "busy"} or (not out["ok"] and out["error"] == "busy")
    assert bin_ == [] and man.read_text(encoding="utf-8") == before


def test_the_step_runs_only_for_a_copy_on_this_pc(tmp_path, monkeypatch):
    data, root, p, man, md = world(tmp_path)
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", SID))
    seen = []
    monkeypatch.setattr(D, "delete_call", lambda *a, **k: seen.append(a) or {"ok": True})
    assert D.step(None, {"op": "delete_call", "slug": "orbit", "args": {"file": str(md)}}, "https://x", data)["ok"]
    assert seen and str(seen[0][4]) == str(md)
    p["storage_mode"] = "local"
    out = D.step(None, {"op": "delete_call", "slug": "orbit", "args": {"file": str(md)}}, "https://x", data)
    assert out == {"ok": False, "error": "not_m3", "mode": "local"}
    monkeypatch.undo()
    api, bin_ = Api(), []
    out = D.delete_call(api, data, p, SID, tmp_path / f"{KEY}.app.md", trash=trash_into(bin_))
    assert out == {"ok": False, "error": "not_of_project"} and api.deleted == [] and bin_ == []


# ---------------------------------------------------------------- interrupted deletes, with a real mirror pass after
# The coordinator's question: a network drop, a closed app or a locked file in the middle of a delete must never leave the
# call gone from the list while its archive stays on the server and the copy keeps bringing files back. Either the call
# stays listed with a reason, or the next run finishes. After each case a real `sx3.mirror` pass runs against a fake
# server that lists the objects the fake Api has not deleted.
import shutil

from livetips_m0.sx3 import migrate as M
from livetips_m0.sx3 import mirror as R


def mover(tmp_path, fail=()):
    """A Recycle Bin that really takes the file away; a name in `fail` is locked (OSError, as SHFileOperation fails)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)

    def trash(path):
        if any(Path(path).name.endswith(f) for f in fail):
            raise OSError("in use")
        shutil.move(path, bin_dir / Path(path).name)
    return trash


class Listing:
    """The server the mirror reads: every object of the world that `api` has not deleted."""

    def __init__(self, api, entries):
        self.api, self.entries, self.fetched = api, entries, []

    def objects(self):
        ids = {e["object_id"] for e in self.entries.values() if e.get("object_id")}
        return [{"object_id": i, "mine": True, "confirmed": True, "hmac_plain": "h",
                 "kind": "work_archive" if i.startswith("o-arch") else "transcript"} for i in sorted(ids - set(self.api.deleted))]

    def download(self, obj, dest):
        self.fetched.append(obj["object_id"])
        Path(dest).write_bytes(b"x")


def mirror_pass(tmp_path, root, man, api, entries, fetch=False):
    """One pass; the call's files on this PC after it. Unless `fetch`, the pass must take nothing from the server."""
    members = [r for r, e in entries.items() if e.get("member")]
    server = Listing(api, entries)
    m = R.Mirror(SID, root, M.MigrationManifest(man, root), mode="M3", server=server,
                 hmac_file=lambda p: "h", inventory=lambda r: [], unpack=lambda o, p: [(r, b"x") for r in members],
                 tmp_dir=tmp_path / "mtmp")
    res = m.check()
    assert res.status == "done", res
    assert fetch or server.fetched == [], server.fetched
    return sorted(r for r in entries if (root / r).exists() and r.startswith("live/") and KEY in r)


def listed(md) -> bool:
    return md.exists()                                   # calls.rs lists a call by its visible transcript


def test_the_harness_sees_the_old_bug(tmp_path):
    # control: the copy entries kept and the archive left on the server (11abc991, 2748651d) bring the call back
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api()
    api.deleted += ["o-t", "o-n", "o-rec"]               # the server's call delete marks only the objects with a call id
    for r in entries:
        if KEY in r and (root / r).exists():
            (root / r).unlink()
    back = mirror_pass(tmp_path, root, man, api, entries, fetch=True)
    assert any("/.work/" in r for r in back) and not listed(md)


def test_a_full_delete_brings_nothing_back(tmp_path):
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api()
    assert D.delete_call(api, data, p, SID, md, trash=mover(tmp_path))["ok"]
    assert mirror_pass(tmp_path, root, man, api, entries) == [] and not listed(md)


@pytest.mark.parametrize("fails_at", ["o-arch", "o-rec", "o-t"])     # before, between and after the first deletes
def test_a_drop_during_the_server_steps_keeps_the_call_and_the_next_run_finishes(tmp_path, fails_at):
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api({fails_at: CS.Offline("dropped")})
    out = D.delete_call(api, data, p, SID, md, trash=mover(tmp_path))
    assert out["ok"] is False and out["error"] == "offline" and listed(md) and len(left(man)) == 8
    assert mirror_pass(tmp_path, root, man, api, entries) == sorted(r for r in entries if KEY in r and r.startswith("live/") and not r.endswith(".zip"))
    api.answers = {}                                     # the restart: the network is back
    assert D.delete_call(api, data, p, SID, md, trash=mover(tmp_path))["ok"]
    assert mirror_pass(tmp_path, root, man, api, entries) == [] and not listed(md)


def test_after_the_call_sync_step_alone_the_copy_delete_still_finishes(tmp_path):
    # the window's server step (DELETE /v1/calls) ran, then the app closed: every call object answers 410 now
    data, root, p, man, md = world(tmp_path)
    api = Api({"o-t": 410, "o-n": 410, "o-rec": 410})
    assert listed(md)
    assert D.delete_call(api, data, p, SID, md, trash=mover(tmp_path))["ok"] and api.deleted.count("o-arch") == 1


def test_a_locked_file_after_the_server_steps_keeps_the_call_listed_and_a_retry_finishes(tmp_path):
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api()
    out = D.delete_call(api, data, p, SID, md, trash=mover(tmp_path, fail=(".recording.json",)))
    assert out["ok"] is False and out["stage"] == "files" and listed(md)        # the transcript goes last
    mirror_pass(tmp_path, root, man, api, entries)                               # fetches nothing
    again = Api()
    assert D.delete_call(again, data, p, SID, md, trash=mover(tmp_path))["ok"] and again.deleted == []
    assert not listed(md) and not (root / f"video/{KEY}.recording.json").exists()
    assert mirror_pass(tmp_path, root, man, again, entries) == []


def test_a_kill_between_the_manifest_and_the_files_finishes_on_restart(tmp_path):
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api()

    def killed(path):
        raise SystemExit("app closed")
    with pytest.raises(SystemExit):
        D.delete_call(api, data, p, SID, md, trash=killed)
    assert listed(md) and mirror_pass(tmp_path, root, man, api, entries) == sorted(
        r for r in entries if KEY in r and r.startswith("live/") and not r.endswith(".zip"))   # all still here, none fetched
    assert D.delete_call(Api(), data, p, SID, md, trash=mover(tmp_path))["ok"] and not listed(md)


def test_a_manifest_that_cannot_be_saved_after_the_server_steps_keeps_the_call(tmp_path, monkeypatch):
    data, root, p, man, md = world(tmp_path)
    entries = json.loads(man.read_text(encoding="utf-8"))["entries"]
    api = Api()
    real = M.MigrationManifest.save
    monkeypatch.setattr(M.MigrationManifest, "save", lambda self, doc: (_ for _ in ()).throw(M.ManifestError("busy")))
    out = D.delete_call(api, data, p, SID, md, trash=mover(tmp_path))
    assert out["ok"] is False and out["error"] == "busy" and listed(md) and len(left(man)) == 8
    monkeypatch.setattr(M.MigrationManifest, "save", real)
    assert D.delete_call(Api({o: 410 for o in api.deleted}), data, p, SID, md, trash=mover(tmp_path))["ok"]
    assert mirror_pass(tmp_path, root, man, api, entries) == [] and not listed(md)


def test_a_folder_of_this_call_alone_goes_as_one_item_after_the_recording(tmp_path):
    data, root, p, man, md = world(tmp_path)
    doc = json.loads(man.read_text(encoding="utf-8"))
    for r in list(doc["entries"]):
        if OTHER in r:
            (root / r).unlink()
            del doc["entries"][r]
    man.write_text(json.dumps(doc), encoding="utf-8")
    entries = doc["entries"]
    order = []
    move = mover(tmp_path)
    out = D.delete_call(Api(), data, p, SID, md, trash=lambda x: (order.append(Path(x).name), move(x)))
    assert out["ok"] and order == [f"{KEY}.recording.json", "2026-12-23-delete-test-a"]
    assert mirror_pass(tmp_path, root, man, Api(["o-arch", "o-t", "o-n", "o-rec"]), entries) == []


# --- QA on Dev (7736983c): older revisions of the call stayed on the server after Delete everywhere ------------------

def revisions():
    """What the server lists for the call and its neighbours: the newest revisions are in the copy manifest; the
    replaced `.work.zip` and both revisions of the recording record's lock have no call id and are not."""
    f = "live/2026-12-23-delete-test-a"
    return [{"object_id": "o-t", "rel_path": f"{f}/{KEY}.app.md", "kind": "transcript"},
            {"object_id": "o-t-r1", "rel_path": f"{f}/{KEY}.app.md", "kind": "transcript"},
            {"object_id": "o-arch", "rel_path": f"{f}/{KEY}.work.zip", "kind": "work_archive"},
            {"object_id": "o-arch-r1", "rel_path": f"{f}/{KEY}.work.zip", "kind": "work_archive"},
            {"object_id": "o-lock-r1", "rel_path": f"video/{KEY}.recording.json.lock", "kind": "project_file"},
            {"object_id": "o-lock-r2", "rel_path": f"video/{KEY}.recording.json.lock", "kind": "project_file"},
            {"object_id": "o-other", "rel_path": f"{f}/{OTHER}.app.md", "kind": "transcript"},
            {"object_id": "o-two", "rel_path": f"live/2026-12-23-delete-test-a-2/{KEY}-2.app.md", "kind": "transcript"},
            {"object_id": "o-prep", "rel_path": f"live/prep-{KEY}.md", "kind": "project_file"},
            {"object_id": "o-mate", "rel_path": f"{f}/{KEY}.app.notes.md", "kind": "notes", "owner_id": "b" * 32}]


def test_every_revision_of_the_call_goes_and_the_list_is_empty_before_the_files_leave(tmp_path):
    data, root, p, man, md = world(tmp_path)
    api, bin_ = Api(listing=revisions(), pages=3), []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_), uid="a" * 32)
    assert out["ok"], out
    assert {"o-t-r1", "o-arch-r1", "o-lock-r1", "o-lock-r2"} <= set(api.deleted)
    assert not {"o-other", "o-two", "o-prep", "o-mate"} & set(api.deleted)       # neighbours, a colleague's object
    left_ids = {x["object_id"] for x in api.listing}
    assert left_ids == {"o-other", "o-two", "o-prep", "o-mate"} and md.name in bin_


@pytest.mark.parametrize("fail", [CS.Offline("no network"), CS.ServerError(503, "busy")])
def test_a_list_that_cannot_be_read_deletes_nothing(tmp_path, fail):
    data, root, p, man, md = world(tmp_path)
    before = left(man)
    api, bin_ = Api(listing=revisions(), list_fails=fail), []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_), uid="a" * 32)
    assert out == {"ok": False, "error": "list_failed", "objects": 0}
    assert api.deleted == [] and md.exists() and bin_ == [] and left(man) == before


def test_a_list_cut_at_the_page_limit_deletes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "OBJECT_PAGES", 2)
    data, root, p, man, md = world(tmp_path)
    api, bin_ = Api(listing=revisions(), pages=5), []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_), uid="a" * 32)
    assert out["error"] == "list_failed" and api.deleted == [] and md.exists()


def test_an_object_still_listed_after_the_deletes_keeps_the_files_and_a_second_run_finishes(tmp_path):
    data, root, p, man, md = world(tmp_path)
    api, bin_ = Api(listing=revisions(), answers={"o-arch-r1": 404}), []
    keep = dict(api.listing[3])                                  # the server says 404 but still lists it
    real = api.call

    def call(method, path, body=None, **kw):
        r = real(method, path, body, **kw)
        if method == "DELETE" and path.endswith("o-arch-r1") and not getattr(call, "once", False):
            call.once = True
            api.listing.append(keep)
        return r
    api.call = call
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_), uid="a" * 32)
    assert out["ok"] is False and out["error"] == "server_left" and md.exists() and bin_ == []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_), uid="a" * 32)
    assert out["ok"] and md.name in bin_


def test_the_lock_of_a_recording_record_is_never_uploaded():
    from livetips_m0.sx3 import migrate as M
    assert M.is_work_lock(f"video/{KEY}.recording.json.lock")
    assert M.is_work_lock(f"orbit/video/{KEY}.recording.json.lock")           # a workspace rel
    assert not M.is_work_lock("video/yarn.lock") and not M.is_work_lock("yarn.lock")
    assert not M.is_work_lock(f"video/{KEY}.recording.json")


def test_the_deleted_call_leaves_the_list_of_calls_kept_on_the_server(tmp_path):
    """QA live (53ddc1eb): a call that had once lived on the server alone stayed on Home after Delete everywhere."""
    from livetips_m0 import workspace_m2 as W
    data, root, p, man, md = world(tmp_path)
    row = {"slug": p["slug"], "id": md.name, "title": "A", "removed": "2026-12-24T08:00:00Z", "call": "c"}
    W.write_index(data, {"calls": {"k": row, "other": {**row, "id": "2026-12-23-0900-b.app.md"}}})
    assert not D.delete_call(Api({"o-t": 403}), data, p, SID, md, trash=trash_into([]))["ok"]
    assert "k" in W.read_index(data)["calls"]                                    # nothing deleted: the call stays listed
    assert D.delete_call(Api(), data, p, SID, md, trash=trash_into([]))["ok"]
    assert list(W.read_index(data)["calls"]) == ["other"]
