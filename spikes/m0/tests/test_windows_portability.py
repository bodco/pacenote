"""The engine runs on Windows too (W2): no POSIX-only module at import time, locks that work without fcntl, and a
liveness check that never touches the process it checks (on Windows `os.kill(pid, 0)` terminates it)."""
import ast
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from livetips_m0 import call_layout as L
from livetips_m0 import filelock
from livetips_m0 import gentle as GT
from livetips_m0.evidence import worker as W

APP = Path(__file__).resolve().parents[3]
POSIX_ONLY = {"fcntl", "resource", "termios", "pwd", "grp"}


def _module_level_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:                    # top level only: a guarded or lazy import is fine
        if isinstance(node, ast.Import):
            yield from (a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module.split(".")[0]


def test_no_posix_only_module_imported_at_top_level():
    roots = [APP / "spikes/m0/livetips_m0", APP / "recorder/src"]
    bad = []
    for root in roots:
        for f in sorted(root.rglob("*.py")):
            hit = POSIX_ONLY.intersection(_module_level_imports(f))
            if hit:
                bad.append("{}: {}".format(f.relative_to(APP), ", ".join(sorted(hit))))
    assert bad == []


def test_lock_excludes_a_second_holder_and_releases(tmp_path):
    p = tmp_path / "x.lock"
    with filelock.locked(p) as a:
        assert a is not None
        with open(p, "a+", encoding="utf-8") as b:
            assert filelock.try_lock(b) is False
            assert filelock.lock(b, timeout=0.1) is False
    with open(p, "a+", encoding="utf-8") as b:
        assert filelock.try_lock(b) is True
        filelock.unlock(b)


def test_lock_across_processes(tmp_path):
    p = tmp_path / "y.lock"
    code = ("import sys; sys.path.insert(0, sys.argv[2]); from livetips_m0 import filelock as F; "
            "f = open(sys.argv[1], 'a+'); print(F.try_lock(f))")
    with filelock.locked(p):
        out = subprocess.run([sys.executable, "-c", code, str(p), str(APP / "spikes/m0")],
                             capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.stdout.strip() == "False", out.stderr


def _sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])


def test_pid_alive_does_not_touch_the_process():
    p = _sleeper()
    try:
        assert filelock.pid_alive(p.pid) is True
        time.sleep(0.3)
        assert p.poll() is None                 # still running
    finally:
        p.kill()
        p.wait()
    assert filelock.pid_alive(p.pid) is False
    assert filelock.pid_alive(0) is False


@pytest.mark.parametrize("check", ["gentle", "worker"])
def test_hold_and_call_checks_leave_the_writer_alive(tmp_path, check):
    """The bug: a fresh hold or call-active file named a live pid, and checking it killed that process on Windows."""
    p = _sleeper()
    try:
        f = tmp_path / "hold.json"
        f.write_text(json.dumps({"pid": p.pid}), encoding="utf-8")
        alive = GT.hold_active(f) if check == "gentle" else W.call_active(f)
        assert alive is True
        time.sleep(0.3)
        assert p.poll() is None
    finally:
        p.kill()
        p.wait()
    f.write_text(json.dumps({"pid": p.pid}), encoding="utf-8")
    assert (GT.hold_active(f) if check == "gentle" else W.call_active(f)) is False


def test_save_spoken_without_fcntl(tmp_path):
    t = tmp_path / "Calls" / "2026-12-04 Demo.md"
    t.parent.mkdir(parents=True)
    t.write_text("x", encoding="utf-8")
    out = L.save_spoken(t, {"en": 12.0}, "en")
    assert json.loads(Path(out).read_text("utf-8"))["dominant_language"] == "en"
