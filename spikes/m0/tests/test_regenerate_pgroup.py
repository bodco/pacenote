"""PB-64: a Regenerate request leads its own process group, so a call start ends it with the AI command it runs."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

# POSIX process groups (os.setpgrp/getpgrp); on Windows the app ends a request's tree with taskkill /T instead
pytestmark = pytest.mark.skipif(not hasattr(os, "getpgrp"), reason="POSIX process groups: Windows has none")

ROOT = Path(__file__).resolve().parents[1]
PROBE = "import os, livetips_m0; print(os.getpgrp() == os.getpid())"


def _run(env_extra: dict) -> str:
    env = {k: v for k, v in os.environ.items() if k != "LT_OWN_PGROUP"}
    env.update(env_extra)
    return subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True,
                          check=True, encoding="utf-8").stdout.strip()


def test_own_group_when_the_app_asks():
    assert _run({"LT_OWN_PGROUP": "1"}) == "True"


def test_a_nested_tool_child_stays_in_the_request_group():
    probe = ("import os, subprocess, sys, livetips_m0; c = subprocess.run([sys.executable, '-c', "
             "'import os, livetips_m0; print(os.getpgrp())'], capture_output=True, text=True, check=True); "
             "print(int(c.stdout) == os.getpgrp() == os.getpid())")
    env = {k: v for k, v in os.environ.items() if k != "LT_OWN_PGROUP"}
    env["LT_OWN_PGROUP"] = "1"
    out = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, env=env, capture_output=True, text=True, check=True, encoding="utf-8")
    assert out.stdout.strip() == "True"


def test_no_own_group_otherwise():
    assert _run({}) == "False"
