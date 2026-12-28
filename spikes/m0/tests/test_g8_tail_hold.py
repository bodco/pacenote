"""A call of a server-only project whose transcript a quit left unfinished must stay on this PC until it is finished
(review of 53f7eb92: once uploaded and read back the partial transcript was removed, and transcriber.finish_tails then
dropped the spool of a transcript that is gone, so the call's last part was lost)."""
import json
from pathlib import Path
from livetips_m0 import call_layout, call_tail, projects, workspace_m2 as W
from livetips_m0.sx3.workspace import Workspace

def test_an_unfinished_transcript_is_never_wiped(tmp_path):
    (tmp_path / "state" / "tails").mkdir(parents=True)
    (tmp_path / "proj").mkdir()
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [{"name": "Orbit", "slug": "orbit", "storage_mode": "server",
        "root": str(tmp_path / "proj")}], "current": "orbit"}), encoding="utf-8")
    p = projects.Registry(tmp_path).by_slug("orbit")
    live = W.project_dir(tmp_path, p) / "live"; live.mkdir(parents=True)
    md = live / "2026-12-23-1000-weekly.app.md"
    md.write_text("# Live transcript: Weekly\n", encoding="utf-8")
    (tmp_path / "state" / "tails" / "k.json").write_text(json.dumps({"file": str(md), "state": "finishing", "pid": 0, "pending": 3}), encoding="utf-8")
    assert call_tail.finishing(tmp_path, str(md))
    assert W.known(tmp_path)["ok"]
    ws = Workspace(W.ws_root(tmp_path)); rel = W.rel(W.ws_root(tmp_path), md)
    ws.stamp(rel, "h"); assert ws.confirm(rel, "h", "obj", verified_at="2026-12-23T11:00:00Z")
    r = W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert md.exists(), "the transcript left while its last part was still to be transcribed"
    assert W.held_calls(tmp_path, "orbit") == 1                        # so the app asks again after the finisher
    assert W.app_start(tmp_path, lambda path, e: True)["wiped"] == [] and md.exists()


def setup(tmp_path, record):
    (tmp_path / "state" / "tails").mkdir(parents=True)
    (tmp_path / "proj").mkdir()
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [{"name": "Orbit", "slug": "orbit", "storage_mode": "server",
        "root": str(tmp_path / "proj")}], "current": "orbit"}), encoding="utf-8")
    p = projects.Registry(tmp_path).by_slug("orbit")
    live = W.project_dir(tmp_path, p) / "live"
    live.mkdir(parents=True)
    md = live / "2026-12-23-1000-weekly.app.md"
    md.write_text("# Live transcript: Weekly\n", encoding="utf-8")
    (live / "2026-12-23-1000-weekly.app.notes.md").write_text("## Notes\n", encoding="utf-8")   # notes written (test_g8_notes_hold)
    call_layout.sidecar_mk(md.with_suffix(""), ".quality.json").write_text('{"judge": {"state": "done"}}', encoding="utf-8")   # PB-367: no wipe before it
    (tmp_path / "state" / "tails" / "k.json").write_text(record if isinstance(record, str) else json.dumps(dict(record, file=str(md))),
                                                          encoding="utf-8")
    assert W.known(tmp_path)["ok"]
    ws = Workspace(W.ws_root(tmp_path))
    for rel in list(ws.entries()):                                      # the transcript, its notes and its quality
        ws.stamp(rel, "h")
        assert ws.confirm(rel, "h", "obj-" + rel[-12:], verified_at="2026-12-23T11:00:00Z")
    return p, md


def test_an_unreadable_tail_record_holds_every_call(tmp_path):
    p, md = setup(tmp_path, "{half written")
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert md.exists() and W.held_calls(tmp_path, "orbit") == 1


def test_a_finished_transcript_leaves_as_before(tmp_path):
    p, md = setup(tmp_path, {"state": "done", "pid": 0, "pending": 0})
    assert W.held_calls(tmp_path, "orbit") == 0
    r = W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert r["wiped"] and not md.exists()
