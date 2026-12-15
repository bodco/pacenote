"""PB-190: the call preflight probe on a venv without jsonschema (simulated).

The Swift side (CoreChecks) decides what a missing "tips" part means for a call; this file checks the Python half:
the probe command the app runs (AppConfig.Engine.probeArgs, read from the Swift source so the two cannot drift)
fails on an interpreter that cannot find jsonschema and passes when all modules are there, without importing anything.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / "app" / "Sources" / "LiveTipsCore" / "Settings.swift"


def probe_code() -> str:
    src = SETTINGS.read_text(encoding="utf-8")
    mods = re.search(r"probeModules = \[(.*?)\]", src).group(1)
    modules = re.findall(r'"([^"]+)"', mods)
    assert "jsonschema" in modules, "the tips lock needs jsonschema in the probe"
    return ("import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ("
            + ", ".join(repr(m) for m in modules) + ",)) else 1)")


def run_probe(site: Path) -> int:
    # -S and a fixed sys.path: only the fake site-packages is visible, like a venv
    code = f"import sys, importlib.util; sys.path[:] = [{str(site)!r}]; " + probe_code()
    return subprocess.run([sys.executable, "-S", "-I", "-c", code], capture_output=True, timeout=60).returncode


def fake_site(tmp_path: Path, names) -> Path:
    site = tmp_path / "site-packages"
    site.mkdir()
    for n in names:
        (site / n).mkdir()
        (site / n / "__init__.py").write_text("raise RuntimeError('probe must not import')\n")
    return site


def test_probe_fails_without_jsonschema(tmp_path):
    assert run_probe(fake_site(tmp_path, ["anthropic", "yaml"])) == 1


def test_probe_passes_with_all_modules_and_imports_nothing(tmp_path):
    assert run_probe(fake_site(tmp_path, ["anthropic", "yaml", "jsonschema"])) == 0


def test_engine_imports_jsonschema_at_top():
    """The crash in the tester's log came from this import; the preflight must keep probing it."""
    head = (ROOT / "spikes" / "m0" / "livetips_m0" / "engine.py").read_text(encoding="utf-8").splitlines()[:40]
    assert any(line.strip() == "import jsonschema" for line in head)
