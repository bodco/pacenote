"""Fake command line tools for tests, launchable on macOS, Linux and Windows.

POSIX: one file with a shebang line, made executable. Windows has no shebang: the Python body goes to <name>.py and a
<name>.cmd shim runs it with this interpreter, the way npm installs codex and claude there (codex.cmd, claude.cmd).
"""
import os
import sys
from pathlib import Path

WINDOWS = os.name == "nt"


def python_cli(path, body: str) -> str:
    """Writes a fake tool whose body is Python; returns the path to launch."""
    path = Path(path)
    if not WINDOWS:
        path.write_text("#!" + sys.executable + "\n" + body, encoding="utf-8")
        path.chmod(0o700)
        return str(path)
    script = path.with_name(path.name + ".py")
    script.write_text(body, encoding="utf-8")
    shim = path.with_name(path.name + ".cmd")
    shim.write_text('@"{}" "{}" %*\r\n'.format(sys.executable, script), encoding="utf-8")
    return str(shim)


def shell_cli(path, sh: str, py: str) -> str:
    """A fake tool with a /bin/sh body on POSIX and the same behavior written in Python on Windows."""
    if not WINDOWS:
        path = Path(path)
        path.write_text(sh, encoding="utf-8")
        path.chmod(0o700)
        return str(path)
    return python_cli(path, py)
