"""G8: the read-only copy of a project kept on the server with a copy on this PC (M3), on Windows.

The copy's files are read-only, and Windows never replaces a read-only file (os.replace fails; the Mac's rename does
not), so the app's own rewrite of a service file failed (QA on Dev: call_sync's state_not_saved). The mirror lets the
app rewrite only its service files (in `.work/`, not visible: sx3/mirror._app_written), so call_layout.replace_service
clears the flag only for those. A visible file (the notes) is never made writable: the mirror would put the server's
text back and the person's new text would be lost without a word, so Rewrite notes is refused before any AI request.
Example people: Mike, Emily.
"""
import json
import os
import re
import stat
from pathlib import Path

import pytest

from livetips_m0 import call_layout as CL
from livetips_m0.sx3.classify import CLASS_UPLOAD, sidecar_class

APP = Path(__file__).resolve().parents[3]
STEM = "2026-12-23-1000-weekly-sync"
windows = pytest.mark.skipif(os.name != "nt", reason="the read-only flag blocks a replace on Windows only")


def call(tmp_path):
    folder = tmp_path / "Orbit" / "live" / CL.folder_name("2026-12-23", "weekly-sync")
    (folder / CL.WORK_DIR).mkdir(parents=True)
    md = folder / (STEM + ".app.md")
    md.write_text("# Call\n[10:00:01] Mike (en): hello Emily\n", encoding="utf-8")
    return md


def read_only(p: Path, text: str = "old") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.chmod(p, stat.S_IREAD)
    return p


def tmp_beside(p: Path, text: str = "new") -> Path:
    t = p.with_name(p.name + ".tmp")
    t.write_text(text, encoding="utf-8")
    return t


def test_a_service_file_of_the_copy_is_replaced(tmp_path):
    md = call(tmp_path)
    p = read_only(CL.sidecar_of(md, ".sync.json"))
    assert CL.is_service(p)
    CL.replace_service(tmp_beside(p), p)
    assert p.read_text(encoding="utf-8") == "new"


@windows
def test_a_visible_file_and_a_file_outside_a_call_stay_read_only(tmp_path):
    md = call(tmp_path)
    notes = read_only(CL.sidecar(str(md)[:-3], ".notes.md"))
    assert notes.parent == md.parent and not CL.is_service(notes)
    with pytest.raises(PermissionError):
        CL.replace_service(tmp_beside(notes), notes)
    assert notes.read_text(encoding="utf-8") == "old" and not os.access(notes, os.W_OK)
    for p in (tmp_path / "Orbit" / CL.WORK_DIR / (STEM + ".sync.json"),          # not a call folder
              md.parent / CL.WORK_DIR / "web" / "page.html",                      # the research's pages
              md.parent / CL.WORK_DIR / "notes-by-mike.txt"):                     # not a call name
        read_only(p)
        assert not CL.is_service(p)
        with pytest.raises(PermissionError):
            CL.replace_service(tmp_beside(p), p)


def test_the_helper_is_used_only_for_files_the_mirror_lets_the_app_rewrite():
    sites = {"spikes/m0/livetips_m0/call_sync.py": [".sync.json"],
             "spikes/m0/livetips_m0/quality.py": [".quality.json"],
             "spikes/m0/livetips_m0/quality_judge.py": [".quality.json"],
             "spikes/m0/livetips_m0/gmeet.py": [".meet.md", ".speakers.json"],
             "spikes/m0/livetips_m0/wrapup_notion.py": [".notion-blocks.json", ".notion-blocks.pending.json"],
             "recorder/src/transcriber.py": [".named.md"],
             # the phone pull (win/phone-pull): a decision or risk from the phone, in a copy on this PC
             "spikes/m0/livetips_m0/call_page_edit.py": [".tips.jsonl"]}
    for f, suffixes in sites.items():
        text = (APP / f).read_text(encoding="utf-8")
        assert "replace_service(" in text, f
        for s in suffixes:
            assert sidecar_class(s) == CLASS_UPLOAD and not CL.visible(STEM + s), s
    for f in APP.joinpath("spikes/m0/livetips_m0").rglob("*.py"):
        if f.name != "call_layout.py" and "replace_service(" in f.read_text(encoding="utf-8"):
            assert f.relative_to(APP).as_posix() in sites, f


def test_the_two_copies_of_the_layout_stay_one():
    a = (APP / "recorder/src/call_layout.py").read_text(encoding="utf-8")
    assert a == (APP / "spikes/m0/livetips_m0/call_layout.py").read_text(encoding="utf-8") and "def replace_service" in a


# --- the writers, on a read-only copy ----------------------------------------------------------------------------

def test_the_quality_file_of_the_copy_takes_a_new_section(tmp_path):
    from livetips_m0 import quality
    md = call(tmp_path)
    p = read_only(CL.sidecar_of(md, ".quality.json"), json.dumps({"local": {"said": 1}}))
    quality.write(p, {"judge": {"status": "ok"}})
    assert json.loads(p.read_text(encoding="utf-8")) == {"local": {"said": 1}, "judge": {"status": "ok"}}


def test_the_judges_verdict_is_written_into_the_copy(tmp_path):
    from livetips_m0 import quality_judge as QJ
    md = call(tmp_path)
    p = read_only(CL.sidecar_of(md, ".quality.json"), json.dumps({"local": {"said": 1}}))
    QJ.write_quality(p, {"judge": {"state": "done"}})
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["local"] == {"said": 1} and d["judge"] == {"state": "done"}


def test_the_meet_record_and_the_notion_records_of_the_copy_are_written(tmp_path):
    from livetips_m0 import gmeet, wrapup_notion
    md = call(tmp_path)
    meet = read_only(CL.sidecar_of(md, ".meet.md"))
    gmeet._write(meet, "# Meet\nEmily\n")
    assert meet.read_text(encoding="utf-8") == "# Meet\nEmily\n"
    rec = read_only(CL.sidecar_of(md, ".notion-blocks.json"), json.dumps({"page_id": "p1", "ids": []}))
    wrapup_notion.set_owned(md, "p1", ["b1"])
    assert json.loads(rec.read_text(encoding="utf-8"))["ids"] == ["b1"]


def test_the_named_transcript_goes_through_the_helper():
    text = (APP / "recorder/src/transcriber.py").read_text(encoding="utf-8")
    block = text.split('named = call_layout.sidecar_of(transcript, ".named.md")')[1].split("return named")[0]
    assert "call_layout.replace_service(tmp, named)" in block and "os.replace(" not in block


@windows
def test_rewrite_notes_of_the_copy_is_refused_before_any_ai_request(tmp_path, monkeypatch, capsys):
    from livetips_m0 import callnotes
    md = call(tmp_path)
    read_only(CL.sidecar(str(md)[:-3], ".notes.md"), "## Meeting notes\n")
    asked = []
    monkeypatch.setattr(callnotes, "make_notes", lambda *a, **k: asked.append(1) or {"ok": True})
    assert callnotes.main(["--md", str(md), "--rewrite"]) == 1
    res = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert res["error"] == "read_only_copy" and asked == []


@windows
def test_delete_everywhere_of_a_flat_call_in_the_copy_asks_the_server_nothing(tmp_path):
    # Windows never moves an old flat call into its call folder (the Mac's CallMigration), so its sync record sits in
    # live/ itself: not a service file, it stays read-only, and the server's delete could never be noted
    from livetips_m0 import call_sync as S
    live = tmp_path / "Orbit" / "live"
    live.mkdir(parents=True)
    md = live / (STEM + ".app.md")
    md.write_text("# Call\n", encoding="utf-8")
    p = S.state_path(str(md))
    assert p.parent == live and S.save_state(dict(S.new_state(), callID="c-1"), p)
    os.chmod(p, stat.S_IREAD)
    sent = []
    r = S.remove_call(str(md), {"refresh_token": "pnr_0"}, "https://api.pacenote.test",
                      http=lambda *a: sent.append(a) or (500, b"", {}))
    assert r["ok"] is False and r["error"] == "state_read_only" and sent == []
    assert json.loads(p.read_text(encoding="utf-8"))["callID"] == "c-1"
