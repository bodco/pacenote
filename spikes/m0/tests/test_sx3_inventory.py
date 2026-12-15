"""PB-122 engine-T4: the inventory and the dry run (spec 8.2 step 1, 1A.5). Files are tiny; limits are lowered to bytes
through the MB parameters so no big file is written. Example names are American only."""
import json
import os

import pytest

from livetips_m0.sx3 import exclusions as X
from livetips_m0.sx3 import inventory as I

CALL = "2026-11-18-1512-pacenote-sync"
FOLDER = "2026-11-18-pacenote-sync"
KB = 1024
MB = X.MB


def _w(root, rel, n=10):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)


@pytest.fixture()
def project(tmp_path):
    r = tmp_path / "Acme"
    _w(r, f"live/{FOLDER}/{CALL}.md", 100)
    _w(r, f"live/{FOLDER}/.work/{CALL}.app.tips.jsonl", 50)
    _w(r, f"live/{FOLDER}/.work/{CALL}.speakers.json", 20)
    _w(r, f"live/{FOLDER}/.work/{CALL}.voices.json", 70)
    _w(r, "live/commitments.jsonl", 5)
    _w(r, f"video/{CALL}.recording.mp4", 5000)
    _w(r, f"video/{CALL}.recording.json", 30)
    _w(r, "video/2026-11-19-0900-orphan.recording.mp4", 4000)          # no listing: still protected
    _w(r, "notes/plan.txt", 40)
    _w(r, "aws-logs/a.txt", 11)
    _w(r, "aws-logs/b/c.txt", 12)
    _w(r, "presentments/jan.csv", 13)
    _w(r, "presentments/sub/feb.csv", 14)
    _w(r, "server.log", 15)
    _w(r, "pack.zip", 3 * KB)
    _w(r, "big.bin", 6 * KB)
    _w(r, "web/node_modules/x/index.js", 16)
    return r


def _tiny_limits(*patterns):
    # 1 MB = 1048576 bytes, so scale: use fractional MB (a limit of 2 KB and 5 KB)
    return X.default_config(extra_patterns=patterns, exclude_archive_mb=2 * KB / MB, exclude_file_mb=5 * KB / MB)


def test_dry_run_counts_and_sizes_per_rule(project):
    inv = I.build_inventory(project, _tiny_limits("aws-logs/", "presentments/*.csv"))
    ex = {k: (v.count, v.bytes) for k, v in inv.excluded.items()}
    assert ex == {"*.log": (1, 15), "aws-logs/": (2, 23), "presentments/*.csv": (1, 13),
                  "node_modules/": (1, 16), X.RULE_ARCHIVE_SIZE: (1, 3 * KB), X.RULE_FILE_SIZE: (1, 6 * KB)}
    assert sum(b.count for b in inv.excluded.values()) == inv.excluded_total.count == 7
    assert sum(b.bytes for b in inv.excluded.values()) == inv.excluded_total.bytes
    uploaded = {e.rel for e in inv.upload}
    assert "presentments/sub/feb.csv" in uploaded and "notes/plan.txt" in uploaded
    assert not uploaded & {"server.log", "aws-logs/a.txt", "pack.zip", "big.bin", "presentments/jan.csv"}


def test_recordings_are_never_excluded_even_with_patterns_and_limits(project):
    c = X.default_config(extra_patterns=["video/", "*.mp4", "**"], exclude_file_mb=1 / MB, exclude_archive_mb=1 / MB)
    inv = I.build_inventory(project, c)
    up = {e.rel: e for e in inv.upload}
    assert f"video/{CALL}.recording.mp4" in up and f"video/{CALL}.recording.json" in up
    assert "video/2026-11-19-0900-orphan.recording.mp4" in up
    assert inv.recordings.bytes == 5000                        # only the listed recording is kind `recording`
    assert not any("video/" in r for r in inv.excluded.get("**", I.Bucket()).examples)


def test_mac_only_never_uploads_and_split_is_carried(project):
    inv = I.build_inventory(project)
    up = {e.rel: e for e in inv.upload}
    voices = f"live/{FOLDER}/.work/{CALL}.voices.json"
    assert voices not in up and inv.mac_only.count == 1 and inv.mac_only.bytes == 70
    spk = up[f"live/{FOLDER}/.work/{CALL}.speakers.json"]
    assert spk.needs_split and spk.origin == "pacenote"


def test_removable_is_pacenote_files_that_go_to_the_server(project):
    inv = I.build_inventory(project)
    assert inv.removable_m2.count > 0
    assert all(e.origin == "pacenote" for e in inv.upload if e.rel in set(inv.removable_m2.examples))
    own = {e.rel for e in inv.upload if e.origin == "own"}
    assert "notes/plan.txt" in own
    pacenote_up = sum(1 for e in inv.upload if e.origin == "pacenote")
    assert inv.removable_m2.count == pacenote_up


def test_cloud_folder_offers_nothing_for_removal(project, tmp_path):
    inv = I.build_inventory(project, home=tmp_path)
    assert inv.cloud is None and inv.removable_m2.count > 0
    cloud_root = tmp_path / "Library" / "CloudStorage" / "GoogleDrive-mike@example.com" / "My Drive" / "Acme"
    cloud_root.parent.mkdir(parents=True)
    os.replace(project, cloud_root)
    inv = I.build_inventory(cloud_root, home=tmp_path)
    assert inv.cloud == "google_drive" and inv.removable_m2.count == 0 and inv.upload_total.count > 0


def test_symlinks_are_not_followed_nor_uploaded(project, tmp_path):
    outside = tmp_path / "outside"
    _w(outside, "secret.txt", 9)
    try:
        (project / "linkdir").symlink_to(outside, target_is_directory=True)
        (project / "linkfile.txt").symlink_to(outside / "secret.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    inv = I.build_inventory(project)
    assert inv.skipped_links == 2
    assert not any("secret" in e.rel or "link" in e.rel for e in inv.upload)


def test_empty_and_default_inventory(tmp_path):
    inv = I.build_inventory(tmp_path)
    assert inv.upload_total.count == 0 and inv.excluded_total.count == 0


def test_dry_run_is_json_and_changes_nothing(project):
    before = sorted((str(p.relative_to(project)), p.stat().st_size) for p in project.rglob("*") if p.is_file())
    out = I.dry_run(project, _tiny_limits("aws-logs/"))
    json.dumps(out)
    assert out["excluded"]["rules"]["aws-logs/"]["count"] == 2
    assert out["upload"]["count"] == len(I.build_inventory(project, _tiny_limits("aws-logs/")).upload)
    after = sorted((str(p.relative_to(project)), p.stat().st_size) for p in project.rglob("*") if p.is_file())
    assert before == after


def test_a_pacenote_file_under_a_user_pattern_is_kept(project):
    inv = I.build_inventory(project, X.default_config(extra_patterns=["live/", "*.md"]))
    assert f"live/{FOLDER}/{CALL}.md" in {e.rel for e in inv.upload}
