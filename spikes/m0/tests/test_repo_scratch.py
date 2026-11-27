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
                         capture_output=True, text=True)
    if top.returncode != 0:
        pytest.skip("not inside a git checkout")
    return subprocess.run(["git", "ls-files"], cwd=top.stdout.strip(),
                          capture_output=True, text=True, check=True).stdout.splitlines()


def test_no_scratch_files_are_tracked():
    assert [name for name in _tracked_files() if name.endswith(SCRATCH)] == []


def test_no_swiftpm_build_folders_are_tracked():
    # A reviewer step once committed app/.build-review (5000+ third-party files).
    build = [name for name in _tracked_files()
             if any(part == ".build" or part.startswith(".build-") for part in name.split("/"))]
    assert build[:3] == []
