"""Scratch files (run logs, patches, merge leftovers) never get tracked in the repo."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRATCH = (".tmp", ".patch", ".orig", ".rej")


def _tracked_files():
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    here = Path(__file__).resolve().parent
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here,
                         capture_output=True, text=True, encoding="utf-8")
    if top.returncode != 0:
        pytest.skip("not inside a git checkout")
    return subprocess.run(["git", "ls-files"], cwd=top.stdout.strip(),
                          capture_output=True, text=True, check=True, encoding="utf-8").stdout.splitlines()


def test_no_scratch_files_are_tracked():
    assert [name for name in _tracked_files() if name.endswith(SCRATCH)] == []


def test_no_probe_or_debug_leftovers_are_tracked():
    # PB-105: a reviewer's probe folder (spikes/m0/.review_probe_tmp/), a copy of an older module kept for a
    # comparison (livetips_m0/_head_tg_check.py) and dbg_* scripts were committed by the step that followed.
    def scratch(name):
        parts = name.split("/")
        base = parts[-1]
        # PB-53-S2: a reviewer's diff probe spikes/m0/.rev_diff_tmp.py stayed tracked for rounds
        # PB-119: a review-round probe spikes/m0/probe_pb119_r10.py was committed with the fix
        # PB-153: dev edit scripts private_pb153_edit*.py and spikes/m0/private_failbefore.py stayed tracked for rounds
        return (base.endswith((".bak", ".out")) or base.startswith(("dbg_", "_head_", "probe_", "private_"))
                or (base.startswith(".") and base.endswith("_tmp.py"))
                or any(p.startswith(".") and p.endswith("tmp") for p in parts[:-1]))
    assert [name for name in _tracked_files() if scratch(name)] == []


def test_no_task_step_dot_files_are_tracked():
    # PB-438: a dev step's i18n edit script .pb438_i18n.py and its run logs .pb438mac.log and .pb438r2.log
    # stayed tracked for rounds (a dot file named after the task: .pb<number>...)
    def scratch(name):
        base = name.split("/")[-1]
        return base.startswith(".pb") and base[3:4].isdigit()
    assert [name for name in _tracked_files() if scratch(name)] == []


def test_no_swift_build_output_is_tracked():
    # PB-115: a reviewer's `swift build --build-path app/.build-review115` got committed (5064 files)
    def is_build_dir(part):
        return part == ".build" or part.startswith(".build-")
    tracked = [name for name in _tracked_files() if any(is_build_dir(p) for p in name.split("/")[:-1])]
    assert tracked == []


def test_no_swiftpm_build_folders_are_tracked():
    # A reviewer step once committed app/.build-review (5000+ third-party files).
    build = [name for name in _tracked_files()
             if any(part == ".build" or part.startswith(".build-") for part in name.split("/"))]
    assert build[:3] == []
