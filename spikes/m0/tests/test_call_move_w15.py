"""W15 (parity D14): Move a call to another project, the Mac's CallReassign rules."""
import json
import os

import pytest

from livetips_m0 import call_move, commitments


def _call(root, key="2026-12-04-1000-weekly-sync", folder="2026-12-04-weekly-sync"):
    d = root / "live" / folder
    (d / ".work").mkdir(parents=True)
    t = d / (key + ".app.md")
    t.write_text("# Weekly sync\n", encoding="utf-8")
    (d / (key + ".app.notes.md")).write_text("notes", encoding="utf-8")
    (d / ".work" / (key + ".app.tips.jsonl")).write_text("{}\n", encoding="utf-8")
    (root / "video").mkdir(parents=True, exist_ok=True)
    (root / "video" / (key + ".recording.mp4")).write_bytes(b"x")
    return t


def test_moves_every_file_of_the_call_and_only_them(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    other = a / "live" / "2026-12-04-weekly-sync" / "2026-12-04-1500-weekly-sync.app.md"
    other.write_text("another call of the same day", encoding="utf-8")
    (a / "video" / "2026-12-04-1000-weekly-sync-old.mp4").write_bytes(b"y")
    p = call_move.plan(t, b)
    assert p["can_apply"] and len(p["moves"]) == 4
    out = call_move.move(t, b, "Globex")
    assert out["ok"] and out["moved"] == 4
    nd = b / "live" / "2026-12-04-weekly-sync"
    assert out["new_file"] == str(nd / t.name)
    assert (nd / t.name).exists() and (nd / ".work" / "2026-12-04-1000-weekly-sync.app.tips.jsonl").exists()
    assert (b / "video" / "2026-12-04-1000-weekly-sync.recording.mp4").exists()
    assert other.exists(), "another call in the same folder stays"
    assert (a / "video" / "2026-12-04-1000-weekly-sync-old.mp4").exists()


def test_a_flat_call_moves_its_register_items_in_live(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    (a / "live").mkdir(parents=True)
    t = a / "live" / "2026-11-04-1000-kickoff.app.md"
    t.write_text("# Kickoff\n", encoding="utf-8")
    commitments.append(a / "live", [{"op": "add", "id": "c-9", "call": t.name, "owner": "me", "text": "Share the deck"}])
    out = call_move.move(t, b, "Globex")
    assert out["ok"] and out["register"] == 1 and out["new_file"] == str(b / "live" / t.name)
    assert [i["id"] for i in commitments.load(b / "live")] == ["c-9"] and commitments.load(a / "live") == []


def test_an_emptied_call_folder_goes_away(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    assert call_move.move(t, b, "Globex")["ok"]
    assert not (a / "live" / "2026-12-04-weekly-sync").exists()
    assert (a / "live").is_dir()


def test_a_name_in_the_new_project_stops_the_move_before_anything_moves(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    (b / "video").mkdir(parents=True)
    (b / "video" / "2026-12-04-1000-weekly-sync.recording.mp4").write_bytes(b"theirs")
    out = call_move.move(t, b, "Globex")
    assert out == {"ok": False, "code": "collision", "error": "already in the new project: 2026-12-04-1000-weekly-sync.recording.mp4"}
    assert t.exists() and not (b / "live").exists()


def test_the_same_project_and_no_files_are_refused(tmp_path):
    a = tmp_path / "Acme"
    t = _call(a)
    assert call_move.move(t, a, "Acme")["code"] == "same_project"
    ghost = a / "live" / "2026-12-05-x" / "2026-12-05-0900-x.app.md"
    assert call_move.move(ghost, tmp_path / "B", "B")["code"] == "nothing"


def test_a_failed_move_puts_the_done_ones_back(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    p = call_move.plan(t, b)
    n = {"i": 0}
    import shutil

    def flaky(src, dst):
        n["i"] += 1
        if n["i"] == 3:
            raise OSError("locked")
        shutil.move(src, dst)

    with pytest.raises(call_move.MoveError) as e:
        call_move.apply(p, mover=flaky)
    assert e.value.code == "move_failed"
    assert all(os.path.exists(m["from"]) for m in p["moves"])
    assert not any(os.path.exists(m["to"]) for m in p["moves"])


def test_the_register_items_go_with_the_call(tmp_path):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    other = "2026-12-01-1000-kickoff.app.md"
    reg = a / "live" / "2026-12-04-weekly-sync"
    commitments.append(reg, [
        {"op": "add", "id": "c-1", "call": str(t), "owner": "me", "text": "Send the plan", "project": "Acme"},
        {"op": "done", "id": "c-1", "at": "2026-12-05T10:00:00+00:00"},
        {"op": "add", "id": "c-2", "call": other, "owner": "Mike", "text": "Book the room", "project": "Acme"},
    ])
    out = call_move.move(t, b, "Globex", "Weekly sync")
    assert out["register"] == 1
    new = commitments.read_events(b / "live" / "2026-12-04-weekly-sync")
    assert [e["op"] for e in new] == ["add", "done"]
    assert new[0]["project"] == "Globex" and new[0]["series"] == commitments.series_key("Globex", "Weekly sync")
    assert new[0]["call"] == str(b / "live" / "2026-12-04-weekly-sync" / t.name)
    assert [i["id"] for i in commitments.load(reg)] == ["c-2"]
    assert [i["id"] for i in commitments.load(b / "live" / "2026-12-04-weekly-sync")] == ["c-1"]


def test_the_call_leaves_its_series(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    (tmp_path / "support").mkdir()
    k = "2026-12-04-1000-weekly-sync"
    book = {"series": [{"id": "s1", "project": "Acme", "name": "Weekly", "titles": [], "calls": [k, "2026-11-27-1000-weekly-sync"]}],
            "alone": ["Acme|" + k]}
    (tmp_path / "support" / "call-series.json").write_text(json.dumps(book), encoding="utf-8")
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a, key=k)
    assert call_move.move(t, b, "Globex")["ok"]
    after = json.loads((tmp_path / "support" / "call-series.json").read_text(encoding="utf-8"))
    assert after["series"][0]["calls"] == ["2026-11-27-1000-weekly-sync"] and after["alone"] == []


def test_the_cli_prints_one_line(tmp_path, capsys):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    assert call_move.main(["plan", "--file", str(t), "--to", str(b)]) == 0
    p = json.loads(capsys.readouterr().out)
    assert p["ok"] and p["can_apply"] and len(p["moves"]) == 4
    assert call_move.main(["move", "--file", str(t), "--to", str(a), "--project", "Acme"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "same_project"


def test_the_project_comes_from_its_slug(tmp_path, capsys):
    a, b = tmp_path / "Acme", tmp_path / "Globex"
    t = _call(a)
    sup = tmp_path / "support"
    sup.mkdir()
    reg = {"projects": [{"name": "Globex", "slug": "globex", "root": str(b)}, {"name": "Old", "slug": "old", "root": str(tmp_path / "Old"), "status": "archived"}]}
    (sup / "projects.json").write_text(json.dumps(reg), encoding="utf-8")
    assert call_move.main(["move", "--file", str(t), "--slug", "nope", "--support", str(sup)]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "unknown_project"
    assert call_move.main(["move", "--file", str(t), "--slug", "old", "--support", str(sup)]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "unknown_project"
    assert call_move.main(["move", "--file", str(t), "--slug", "globex", "--support", str(sup), "--title", "Weekly sync"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["project"] == "Globex" and (b / "live" / "2026-12-04-weekly-sync" / t.name).exists()
