"""Parity D6 (freshness, read and correct the brief) and D2 (one call per meeting) re-homed in the core."""
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from livetips_m0 import call_layout, call_lock, freshness as F


def _prep(tmp_path, text="# Live Brief: Sync with Mike (prep, 2026-12-18 09:00)\n- [ ] Ask about the date\nGoal\n"):
    folder = call_layout.folder(tmp_path / "live", "2026-12-18", "sync", create=True)
    base = folder / "prep-2026-12-18-0900-sync"
    call_layout.sidecar(base, ".brief.md").write_text(text, encoding="utf-8")
    return base


def test_rules_file_matches_the_defaults():
    assert F.rules() == F.DEFAULTS


def test_age_words():
    assert F.age(30) == {"n": 1, "unit": "min"}
    assert F.age(3 * 3600 + 5) == {"n": 3, "unit": "h"}
    assert F.age(3 * 86400) == {"n": 3, "unit": "days"}


def test_changes_and_stale(tmp_path):
    base = _prep(tmp_path)
    t0 = dt.datetime(2026, 12, 18, 9, 0).astimezone()
    F.snapshot(base, {"route": "api", "cost_usd": None}, now=t0)
    snap = json.loads(call_layout.sidecar(base, ".prep.json").read_text(encoding="utf-8"))
    assert snap["by"] == "app" and snap["route"] == "api" and "cost_usd" not in snap
    proj = tmp_path
    (proj / "notes.md").write_text("x")
    (proj / ".hidden.md").write_text("x")
    (proj / "node_modules").mkdir()
    (proj / "node_modules" / "a.js").write_text("x")
    later = t0.timestamp() + 3600
    for p in (proj / "notes.md", proj / ".hidden.md", proj / "node_modules" / "a.js"):
        os.utime(p, (later, later))
    r = F.check(base, [str(proj), str(proj), ""], "2026-12-18", now=later + 60)
    assert r["changes"] == 1 and r["files"] == [str(proj / "notes.md")] and r["stale"]
    os.utime(proj / "notes.md", (t0.timestamp() - 10, t0.timestamp() - 10))
    assert F.check(base, [str(proj)], "2026-12-18", now=t0.timestamp() + 30 * 3600)["stale"] is False
    assert F.check(base, [str(proj)], "2026-12-20", now=t0.timestamp() + 30 * 3600)["stale"] is True
    assert F.check(base, [str(proj)], "2026-12-18", now=t0.timestamp() + 60, r=dict(F.DEFAULTS, max_files_scanned=0))["changes"] == 0


def test_save_keeps_the_original_and_logs_the_lines(tmp_path):
    base = _prep(tmp_path)
    support = tmp_path / "support"
    assert F.save_brief(base, call_layout.sidecar(base, ".brief.md").read_text(encoding="utf-8"), support) == {"saved": False}
    r = F.save_brief(base, "# Live Brief: Sync with Mike (prep, 2026-12-18 09:00)\n- [ ] Ask about the date\nGoal: ship\n", support)
    assert r == {"saved": True, "removed": 1, "added": 1}
    assert "Goal\n" in call_layout.sidecar(base, ".brief.orig.md").read_text(encoding="utf-8")
    rec = json.loads((support / "edits.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert (rec["kind"], rec["title"], rec["removed"], rec["added"], rec["surface"]) == ("brief_edit", "Sync with Mike", ["Goal"], ["Goal: ship"], "prep")
    F.save_brief(base, "changed again\n", support)
    assert "Goal\n" in call_layout.sidecar(base, ".brief.orig.md").read_text(encoding="utf-8"), "the original is kept once"


def test_toggle_a_checklist_line(tmp_path):
    base = _prep(tmp_path)
    assert F.toggle(base, 1) == {"toggled": True, "done": True}
    assert "- [x] Ask about the date" in call_layout.sidecar(base, ".brief.md").read_text(encoding="utf-8")
    assert F.toggle(base, 1)["done"] is False
    assert F.toggle(base, 2) == {"toggled": False}
    assert F.toggle(base, 99) == {"toggled": False}


def test_lock_per_meeting(tmp_path):
    lock, other = call_lock.acquire(tmp_path, "  evt-1@1766044800 ", "Pacenote")
    assert lock and lock.held and other is None
    assert "evt-1" not in os.listdir(tmp_path / "call-locks")[0]
    again, holder = call_lock.acquire(tmp_path, "evt-1@1766044800", "Other")
    if sys.platform == "win32":                  # msvcrt locks are per handle: a second open in-process is refused
        assert again is None and holder == "Pacenote"
    free, _ = call_lock.acquire(tmp_path, "evt-2@1", "Pacenote")
    assert free.held
    free.release()
    lock.release()
    nolock, _ = call_lock.acquire(tmp_path, "", "Pacenote")
    assert nolock is not None and not nolock.held


def test_hold_process_refuses_a_second_and_frees_on_exit(tmp_path):
    m0 = Path(__file__).resolve().parents[1]
    cmd = [sys.executable, "-m", "livetips_m0.call_lock", "hold", "--support", str(tmp_path), "--key", "g:abc@1", "--holder", "Teams helper"]
    p = subprocess.Popen(cmd, cwd=m0, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert json.loads(p.stdout.readline())["held"] is True
        r = subprocess.run(cmd[:3] + ["probe"] + cmd[4:8], cwd=m0, capture_output=True, text=True, timeout=30)
        assert r.returncode == 3 and json.loads(r.stdout) == {"held": False, "holder": "Teams helper"}
    finally:
        p.stdin.close()
        p.wait(timeout=30)
    r = subprocess.run(cmd[:3] + ["probe"] + cmd[4:8], cwd=m0, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
