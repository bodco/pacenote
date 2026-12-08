"""PB-131: app/Resources/setup.sh keeps Pacenote's own Python at PY_VERSION, and a failed update never leaves the Mac
without a working Python. Runs the real script in a temporary app folder with a stub curl and stub Pythons (no
network, nothing outside the temporary folder)."""
import hashlib
import io
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

SETUP = Path(__file__).absolute().parents[2] / "app" / "Resources" / "setup.sh"
LOCK = SETUP.parents[1] / "buildtools" / "lock.sh"
PY_VERSION = re.search(r'PY_VERSION="([0-9.]+)"', SETUP.read_text()).group(1)
OLD = "3.13.1"

FAKE_PY = """#!/bin/bash
case "$*" in
  *python_version*) echo "{v}" ;;
  --version) echo "Python {v}" ;;
  *) exit {rc} ;;
esac
"""

# curl stub: FAKE_TARBALL is copied to the -o file; without it the download fails.
FAKE_CURL = """#!/bin/bash
out=""; while [ $# -gt 0 ]; do [ "$1" = "-o" ] && { out="$2"; shift; }; shift; done
[ -n "${FAKE_TARBALL:-}" ] && [ -n "$out" ] && cp "$FAKE_TARBALL" "$out" && exit 0
exit 22
"""


def fake_python(path: Path, version: str, rc: int = 0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FAKE_PY.format(v=version, rc=rc))
    path.chmod(0o755)


def tarball(path: Path, version: str, rc: int = 0) -> str:
    """A python-build-standalone like archive (python/bin/python3) with a stub of the given version; its SHA-256."""
    data = FAKE_PY.format(v=version, rc=rc).encode()
    with tarfile.open(path, "w:gz") as t:
        info = tarfile.TarInfo("python/bin/python3")
        info.size, info.mode = len(data), 0o755
        t.addfile(info, io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def env(tmp_path):
    root, bundle, bin_ = tmp_path / "root", tmp_path / "bundle", tmp_path / "bin"
    for d in (root, bundle, bin_):
        d.mkdir()
    (bin_ / "curl").write_text(FAKE_CURL)
    (bin_ / "curl").chmod(0o755)
    e = {k: v for k, v in os.environ.items() if k not in ("FAKE_TARBALL", "PACENOTE_INSTALL_STAGE")}
    e.update(APPROOT=str(root), BUNDLE=str(bundle), PATH=f"{bin_}:/usr/bin:/bin:/usr/sbin:/sbin")
    return {"root": root, "env": e, "tmp": tmp_path}


def run(env, mode, step, script=SETUP, **extra):
    r = subprocess.run(["/bin/bash", str(script), mode, step], env={**env["env"], **extra},
                       capture_output=True, text=True, timeout=60)
    out = r.stdout + r.stderr
    if mode == "check":     # PB-187: "WHY <step>: ..." lines go to setup.log; the app's row and these tests read the verdict
        out = "".join(ln for ln in out.splitlines(keepends=True) if not ln.startswith("WHY "))
    return r.returncode, out


def own_version(env):
    py = env["root"] / "python" / "bin" / "python3"
    return subprocess.run([str(py), "-c", "import platform; print(platform.python_version())"],
                          capture_output=True, text=True).stdout.strip() if py.exists() else None


def patched_setup(env, sha: str, version: str = PY_VERSION) -> Path:
    """A copy of setup.sh pinned to a local test archive (the real one is never changed)."""
    s = SETUP.read_text()
    s = re.sub(r'PY_SHA="[0-9a-f]+"', f'PY_SHA="{sha}"', s)
    s = re.sub(r'PY_VERSION="[0-9.]+"', f'PY_VERSION="{version}"', s)
    p = env["tmp"] / "setup.sh"
    p.write_text(s)
    return p


def test_check_own_python_at_pinned_version_is_ok(env):
    fake_python(env["root"] / "python" / "bin" / "python3", PY_VERSION)
    rc, out = run(env, "check", "python")
    assert out.startswith("OK Python " + PY_VERSION) and "own" in out


def test_check_older_own_python_is_missing_will_be_updated(env):
    fake_python(env["root"] / "python" / "bin" / "python3", OLD)
    rc, out = run(env, "check", "python")
    assert out.startswith("MISSING") and "will be updated" in out and OLD in out and PY_VERSION in out


def test_check_fallback_keeps_todays_rule(env):
    fb = env["tmp"] / "mac" / "python3"
    fake_python(fb, "3.12.4")
    (env["root"] / "python.fallback").write_text(str(fb))
    rc, out = run(env, "check", "python")
    assert out.startswith("OK Python 3.12.4") and "fallback" in out


def test_failed_download_keeps_the_old_python(env):
    fake_python(env["root"] / "python" / "bin" / "python3", OLD)
    rc, out = run(env, "install", "python")
    assert rc != 0 and "could not download" in out and "stays" in out
    assert own_version(env) == OLD
    assert not (env["root"] / "python.fallback").exists()


def test_checksum_mismatch_keeps_the_old_python(env):
    fake_python(env["root"] / "python" / "bin" / "python3", OLD)
    junk = env["tmp"] / "junk.tar.gz"
    junk.write_bytes(b"not the pinned archive")
    rc, out = run(env, "install", "python", FAKE_TARBALL=str(junk))
    assert rc != 0 and "checksum mismatch" in out
    assert own_version(env) == OLD
    assert not (env["root"] / "python.fallback").exists()


def test_new_python_replaces_the_old_one_after_its_check(env):
    fake_python(env["root"] / "python" / "bin" / "python3", OLD)
    arc = env["tmp"] / "py.tar.gz"
    script = patched_setup(env, tarball(arc, PY_VERSION))
    rc, out = run(env, "install", "python", script=script, FAKE_TARBALL=str(arc))
    assert rc == 0, out
    assert own_version(env) == PY_VERSION
    assert not (env["root"] / "python.old").exists()
    assert run(env, "check", "python", script=script)[1].startswith("OK")


def test_new_python_that_fails_its_check_is_not_swapped_in(env):
    fake_python(env["root"] / "python" / "bin" / "python3", OLD)
    arc = env["tmp"] / "py.tar.gz"
    script = patched_setup(env, tarball(arc, "3.13.99"))      # starts, but is not the pinned version
    rc, out = run(env, "install", "python", script=script, FAKE_TARBALL=str(arc))
    assert rc != 0 and "does not start" in out and "stays" in out
    assert own_version(env) == OLD
    assert not (env["root"] / "python.old").exists()


def test_scripts_parse():
    for s in (SETUP, LOCK):
        r = subprocess.run(["/bin/bash", "-n", str(s)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_lock_sh_refuses_a_new_minor_before_any_download(tmp_path):
    minor = PY_VERSION.rsplit(".", 1)[0]
    other = f"3.{int(minor.split('.')[1]) + 1}.0"
    before = SETUP.read_text()
    (tmp_path / "curl").write_text("#!/bin/bash\necho DOWNLOADED; exit 22\n")      # never the network
    (tmp_path / "curl").chmod(0o755)
    r = subprocess.run(["/bin/bash", str(LOCK), "python", other, "20990101"], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "PATH": f"{tmp_path}:/usr/bin:/bin"})
    assert "DOWNLOADED" not in r.stdout + r.stderr
    assert r.returncode != 0 and "deliberate decision" in r.stdout + r.stderr
    assert SETUP.read_text() == before


def test_a_swap_cut_short_is_put_back(env):
    fake_python(env["root"] / "python.old" / "bin" / "python3", OLD)
    rc, out = run(env, "install", "python")                    # the download fails (no archive)
    assert rc != 0 and own_version(env) == OLD


def test_check_sees_a_swap_cut_short_so_the_background_update_repairs_it(env):
    # fix round 1: the check line must be "out of date" (ComponentRefresh.action -> update), not "not installed" (skip)
    fake_python(env["root"] / "python.old" / "bin" / "python3", OLD)
    rc, out = run(env, "check", "python")
    assert out.startswith("MISSING an update of Python was cut short"), out
    assert (env["root"] / "python.old").is_dir() and not (env["root"] / "python").exists()   # the check changes nothing
