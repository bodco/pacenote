"""W15 (parity C11): Delete call on this computer, in the core (call_files.py; the Mac's CallDeleteLocal rules)."""
import json
from pathlib import Path

from livetips_m0 import call_files as cf, commitments

K = "2026-12-04-1000-weekly-sync"


def project(tmp_path, other=False):
    live = tmp_path / "live"
    folder = live / "2026-12-04-weekly-sync"
    (folder / ".work").mkdir(parents=True)
    md = folder / f"{K}.app.md"
    md.write_text("# Weekly sync\n", encoding="utf-8")
    (folder / f"{K}.app.notes.md").write_text("notes", encoding="utf-8")
    (folder / ".work" / f"{K}.app.tips.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "video").mkdir()
    (tmp_path / "video" / f"{K}.recording.m4a").write_bytes(b"\x00" * 10)
    (tmp_path / "video" / f"{K}.other.m4a").write_bytes(b"\x00")
    if other:  # another call of the same day and title shares the folder
        (folder / "2026-12-04-1500-weekly-sync.app.md").write_text("# later\n", encoding="utf-8")
    return md


def fake_trash(log):
    def t(p):
        log.append(p)
        pp = Path(p)
        if pp.is_dir():
            import shutil
            shutil.rmtree(pp)
        else:
            pp.unlink()
    return t


def test_key_and_belongs_like_callreassign():
    assert cf.key(f"/x/live/{K}.app.md") == K and cf.key(f"/x/{K}.named.md") == K
    assert cf.belongs(f"{K}.app.tips.jsonl", K) and not cf.belongs("2026-12-04-1000-weekly-sync-2.md", K)
    assert cf.belongs(f"{K}.recording.mp4", K, video=True) and not cf.belongs(f"{K}.other.m4a", K, video=True)
    assert not cf.belongs("anything", "")


def test_select_takes_only_this_calls_files_and_the_folder_when_it_is_alone(tmp_path):
    md = project(tmp_path)
    s = cf.select(md)
    names = sorted(Path(f).name for f in s["files"])
    assert names == [f"{K}.app.md", f"{K}.app.notes.md", f"{K}.app.tips.jsonl", f"{K}.recording.m4a"]
    assert s["folder"] == str(md.parent) and s["bytes"] > 10


def test_delete_moves_the_alone_folder_as_one_item_and_keeps_others(tmp_path):
    md = project(tmp_path)
    log = []
    r = cf.delete(md, trash=fake_trash(log))
    assert r["ok"] and r["state"] == "deleted"
    assert str(md.parent) in log and not md.parent.exists()
    assert not (tmp_path / "video" / f"{K}.recording.m4a").exists()
    assert (tmp_path / "video" / f"{K}.other.m4a").exists()
    assert cf.delete(md, files=[], trash=fake_trash(log))["state"] == "already_gone"


def test_a_shared_folder_stays_and_only_this_calls_files_go(tmp_path):
    md = project(tmp_path, other=True)
    assert cf.select(md)["folder"] is None
    log = []
    assert cf.delete(md, trash=fake_trash(log))["ok"]
    assert md.parent.exists() and (md.parent / "2026-12-04-1500-weekly-sync.app.md").exists()
    assert not md.exists() and str(md.parent) not in log


def test_a_path_of_another_call_is_never_moved(tmp_path):
    md = project(tmp_path, other=True)
    log = []
    r = cf.delete(md, files=[str(md.parent / "2026-12-04-1500-weekly-sync.app.md")], trash=fake_trash(log))
    assert r == {"ok": False, "error": cf.NOT_OF_CALL, "moved": 0, "register": 0}
    assert log == []


def test_no_recycle_bin_fails_and_erases_nothing(tmp_path):
    md = project(tmp_path)

    def no_bin(p):
        raise OSError(cf.NO_TRASH)
    r = cf.delete(md, trash=no_bin)
    assert r["ok"] is False and r["error"] == cf.NO_TRASH and md.exists()


def test_the_calls_items_leave_the_register(tmp_path):
    md = project(tmp_path)
    live = tmp_path / "live"
    commitments.append(live, [
        {"op": "add", "id": "c1", "call": str(md), "owner": "Mike", "text": "Send the deck"},
        {"op": "add", "id": "c2", "call": str(live / "2026-12-01-0900-other.app.md"), "owner": "Emily", "text": "Call back"},
    ])
    r = cf.delete(md, trash=fake_trash([]))
    assert r["register"] == 1
    last = json.loads((live / commitments.FILE).read_text(encoding="utf-8").splitlines()[-1])
    assert last["op"] == "move" and last["id"] == "c1" and last["to"] == "" and last["reason"] == "deleted"
    assert [i["id"] for i in commitments.load(live)] == ["c2"]


def test_the_real_recycle_bin_on_windows(tmp_path):
    import os
    import pytest
    if os.name != "nt":
        pytest.skip("Windows Recycle Bin")
    f = tmp_path / "pacenote-recycle-test.txt"
    f.write_text("x", encoding="utf-8")
    cf.recycle(str(f))
    assert not f.exists()


def test_select_names_the_storage_mode_of_the_calls_project(tmp_path, monkeypatch):
    """G8 (SX3Delete.needsChoice): the delete dialog asks Export first or Delete everywhere in M2 and M3 only."""
    from livetips_m0 import projects
    root = tmp_path / "nw"
    root.mkdir()
    md = project(root)
    data = tmp_path / "data"
    monkeypatch.setenv("LT_SUPPORT_DIR", str(data))
    assert cf.select(md)["mode"] == "local"                       # no project for the folder: as on this PC only
    reg = projects.Registry(data)
    p = reg.add("Northwind", str(root))
    reg.save()
    assert cf.select(md)["mode"] == "local"
    for m in ("server", "server_copy"):
        reg = projects.Registry(data)
        reg.by_slug(p["slug"])["storage_mode"] = m
        reg.save()
        assert cf.select(md)["mode"] == m
    reg = projects.Registry(data)
    reg.by_slug(p["slug"])["storage_mode"] = "cloud"               # a name the app does not know reads as M1
    reg.save()
    assert cf.select(md)["mode"] == "local"
