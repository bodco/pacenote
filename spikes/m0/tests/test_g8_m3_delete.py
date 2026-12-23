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
    entries[f"live/2026-12-23-delete-test-a/{KEY}.app.work.zip"] = {"origin": "pacenote", "object_id": "o-arch"}
    man = data / "sx3" / SID / "switch.json"
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    p = {"name": "Orbit", "slug": "orbit", "root": str(root), "storage_mode": "server_copy"}
    (data / "projects.json").write_text(json.dumps({"projects": [p]}), encoding="utf-8")
    return data, root, p, man, folder / f"{KEY}.app.md"


class Api:
    def __init__(self, answers=None):
        self.deleted, self.answers = [], answers or {}

    def call(self, method, path, body=None, **kw):
        assert method == "DELETE" and path.startswith("/v1/objects/")
        oid = path.rsplit("/", 1)[-1]
        a = self.answers.get(oid, 204)
        if isinstance(a, Exception):
            raise a
        self.deleted.append(oid)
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
    assert not first["ok"] and bin_ == [] and len(left(man)) == 9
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
