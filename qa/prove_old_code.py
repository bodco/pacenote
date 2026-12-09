#!/usr/bin/env python3
"""Prove that a regression test fails on the old code and passes on the fix (gate rule, qa/README.md).

    python qa/prove_old_code.py <test file> <fix commit> <path changed by the fix> [<path> ...]

It builds a scratch tree (outside the repo, nothing in the working tree changes) holding each path as it was in
`<fix commit>^`, points the test at it through PN_REGRESS_ROOT, and runs pytest twice: on the old tree (must FAIL)
and on the current tree (must PASS). Exit 0 only when both hold. Only tests that read their sources through
PN_REGRESS_ROOT (tools/tests/test_regress_*.py) can be proved this way.

Run it where pytest runs the test: native Windows Python is enough for pure Python modules; use WSL for tests that
import the engine (fcntl).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def pytest(test, env_root=None):
    env = dict(os.environ)
    env.pop("PN_REGRESS_ROOT", None)
    if env_root:
        env["PN_REGRESS_ROOT"] = str(env_root)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    return r.returncode, last


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    test, fix, paths = Path(argv[0]), argv[1], argv[2:]
    with tempfile.TemporaryDirectory(prefix="pn-old-") as tmp:
        # the folders that hold the changed files come from the current tree first (a module imports its neighbours) ...
        for p in paths:
            src = (ROOT / p).parent
            dest = (Path(tmp) / p).parent
            if src.is_dir() and not dest.exists():
                shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
        # ... then each changed file is replaced by its version before the fix
        for p in paths:
            (Path(tmp) / p).write_bytes(git("show", f"{fix}^:{p}"))
        old_rc, old_last = pytest(test, Path(tmp))
    new_rc, new_last = pytest(test)
    print(f"old code ({fix}^): rc={old_rc}  {old_last}")
    print(f"current code:     rc={new_rc}  {new_last}")
    ok = old_rc != 0 and new_rc == 0
    print("PROVED: fails on the old code, passes on the fix" if ok else "NOT PROVED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
