"""PB-64: a Regenerate request leads its own process group, so a call start ends it with the AI command it runs."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = "import os, livetips_m0; print(os.getpgrp() == os.getpid())"


def _run(env_extra: dict) -> str:
    env = {k: v for k, v in os.environ.items() if k != "LT_OWN_PGROUP"}
    env.update(env_extra)
    return subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True,
                          check=True).stdout.strip()


def test_own_group_when_the_app_asks():
    assert _run({"LT_OWN_PGROUP": "1"}) == "True"


def test_no_own_group_otherwise():
    assert _run({}) == "False"
