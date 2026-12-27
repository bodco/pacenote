"""Scratch (review only): run the PB-440 tests against main's transcriber.py, loaded from git, as module transcriber."""
import subprocess, sys, types
from pathlib import Path

root = Path(__file__).resolve().parents[2]
src = subprocess.run(["git", "show", "main:recorder/src/transcriber.py"], cwd=root, capture_output=True,
                     check=True).stdout.decode("utf-8")
sys.path.insert(0, str(root / "recorder" / "src"))
mod = types.ModuleType("transcriber")
mod.__file__ = str(root / "recorder" / "src" / "transcriber.py")
sys.modules["transcriber"] = mod
exec(compile(src, mod.__file__, "exec"), mod.__dict__)
import pytest
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "tests/test_lines_by_time_pb440.py",
                      "tests/test_lines_by_time_live_pb440.py"]))
