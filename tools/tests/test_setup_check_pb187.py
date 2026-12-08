"""PB-187: a finished install stays OK after a relaunch, and every `setup.sh check` says why a part counts as missing.
Runs the real script against a fake finished app folder (stub Pythons, no network, nothing outside tmp_path).

What it pins:
- a finished install checks OK for every base step, also with the relaunch environment (no install stage, other HOME,
  the app's own PATH), and a check changes nothing on disk (it used to create logs/ and models/, so the app folder
  mover later skipped them);
- the last line of a check is unchanged (the app classifies it), and exactly one `WHY <step>:` line comes before it
  with the path or version that was looked at;
- an empty app folder (what a changed work folder points at) is MISSING everywhere and the WHY lines name the paths;
- packages at the locked versions that fail to import are reported with the import error, not as "not installed".
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SETUP = Path(__file__).absolute().parents[2] / "app" / "Resources" / "setup.sh"
PY_VERSION = re.search(r'PY_VERSION="([0-9.]+)"', SETUP.read_text()).group(1)
STEPS = ["python", "core", "venv", "recorder", "tips", "whisper", "localai", "voices"]

# One stub for Pacenote's Python and the venv's: answers what setup.sh asks; `-` (the lock diff) runs the real Python.
STUB = """#!/bin/bash
[ "$1" = "-" ] && exec "{real}" "$@"
case "$*" in
  *python_version*) echo "{v}" ;;
  --version) echo "Python {v}" ;;
  *"print(sys.version_info[:2])"*) echo "(3, 13)" ;;
  *"import mlx_whisper"*|*"import anthropic"*|*"import sherpa_onnx"*)
    if [ -n "${{FAKE_IMPORT_FAIL:-}}" ]; then echo "ModuleNotFoundError: No module named 'mlx_whisper'" >&2; exit 1; fi ;;
  *) exit 0 ;;
esac
"""


def stub(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STUB.format(real=sys.executable, v=PY_VERSION))
    path.chmod(0o755)


def touch(path: Path, text: str = "x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def app(tmp_path):
    root, bundle, hub = tmp_path / "root", tmp_path / "bundle", tmp_path / "hub"
    for d in (root, bundle, hub):
        d.mkdir()
    # the app's Resources: core version and lock files (pytest itself is the "package" the stub venv has)
    touch(bundle / "core" / "VERSION", "0.30.2-302")
    ver = __import__("pytest").__version__
    for lock in ("recorder", "tips", "voices"):
        touch(bundle / "python" / f"{lock}.lock", f"pytest=={ver} \\\n    --hash=sha256:00\n")
    # a finished install in `root`
    stub(root / "python" / "bin" / "python3")
    stub(root / ".venv" / "bin" / "python")
    touch(root / "src" / "transcriber.py")
    touch(root / "core.version", "0.30.2-302")
    touch(root / "models" / "bge-m3-int8" / "model_quantized.onnx")
    touch(root / "models" / "bge-m3-int8" / "tokenizer.json")
    touch(root / "models" / "wespeaker_en_voxceleb_resnet34_LM.onnx")
    touch(hub / "models--mlx-community--whisper-large-v3-turbo" / "snapshots" / "abc" / "weights.safetensors")
    for d in (root / "logs", root / "models"):
        d.mkdir(exist_ok=True)
    env = {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "APPROOT": str(root),
           "BUNDLE": str(bundle), "PACENOTE_WHISPER_HUB": str(hub)}
    return {"root": root, "bundle": bundle, "hub": hub, "env": env, "tmp": tmp_path}


def check(app, step, root=None, **extra):
    env = {**app["env"], **extra}
    if root is not None:
        env["APPROOT"] = str(root)
    r = subprocess.run(["/bin/bash", str(SETUP), "check", step], env=env, capture_output=True, text=True, timeout=60)
    lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
    return lines


def tree(root: Path):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


@pytest.mark.parametrize("step", STEPS)
def test_finished_install_checks_ok_after_relaunch(app, step):
    first = check(app, step)
    assert first[-1].startswith("OK"), (step, first)
    # relaunch: the app's own environment, no install stage, scratch TMPDIR gone, another HOME
    again = check(app, step, HOME=str(app["tmp"] / "other-home"), TMPDIR=str(app["tmp"] / "gone"))
    assert again[-1] == first[-1]


def test_check_changes_nothing_on_disk(app):
    import shutil
    shutil.rmtree(app["root"] / "logs")
    shutil.rmtree(app["root"] / "models" / "bge-m3-int8")
    (app["root"] / "models" / "wespeaker_en_voxceleb_resnet34_LM.onnx").unlink()
    (app["root"] / "models").rmdir()
    before = tree(app["root"])
    for step in STEPS:
        check(app, step)
    assert tree(app["root"]) == before, "a check must not create folders in the app folder (the mover skips them later)"


@pytest.mark.parametrize("step", STEPS)
def test_one_why_line_before_the_verdict(app, step):
    lines = check(app, step)
    why = [ln for ln in lines if ln.startswith("WHY ")]
    assert len(why) == 1 and lines.index(why[0]) == len(lines) - 2, lines
    assert why[0].startswith(f"WHY {step}: ")
    assert not lines[-1].startswith("WHY")


def test_empty_app_folder_is_missing_and_says_where_it_looked(app):
    new = app["tmp"] / "work" / "Tools" / "LiveTips"
    new.mkdir(parents=True)
    out = {s: check(app, s, root=new) for s in STEPS}
    # the verdict lines the app classifies stay as they were
    assert out["python"][-1] == f"MISSING Python {PY_VERSION}, about 25 MB"
    assert out["core"][-1] == "MISSING not installed yet"
    assert out["venv"][-1] == "MISSING"
    assert out["recorder"][-1] == "MISSING not installed" and out["tips"][-1] == "MISSING not installed"
    assert out["voices"][-1] == "MISSING not installed"
    assert out["localai"][-1] == "MISSING about 590 MB"
    assert out["whisper"][-1].startswith("OK")        # the hub is not in the app folder
    why = {s: out[s][-2] for s in STEPS}
    assert str(new / "python" / "bin" / "python3") in why["python"]
    assert str(new / "src" / "transcriber.py") in why["core"]
    assert str(new / ".venv" / "bin" / "python") in why["venv"]
    assert str(new / ".venv" / "bin" / "python") in why["recorder"] and "not installed" in why["recorder"]
    assert str(new / "models" / "bge-m3-int8") in why["localai"]


def test_old_core_and_old_python_say_which_versions(app):
    touch(app["root"] / "core.version", "0.29.0-290")
    assert "0.29.0-290" in check(app, "core")[-2] and "0.30.2-302" in check(app, "core")[-2]
    py = app["root"] / "python" / "bin" / "python3"
    py.write_text(py.read_text().replace(PY_VERSION, "3.13.1"))
    lines = check(app, "python")
    assert lines[-1].startswith("MISSING an older Python (3.13.1)") and "3.13.1" in lines[-2] and PY_VERSION in lines[-2]


def test_wrong_locked_version_is_in_the_reason(app):
    touch(app["bundle"] / "python" / "recorder.lock", "pytest==0.0.1 \\\n    --hash=sha256:00\n")
    lines = check(app, "recorder")
    assert lines[-1].startswith("MISSING pytest ") and "-> 0.0.1" in lines[-1]
    assert "pytest" in lines[-2] and "0.0.1" in lines[-2]


def test_locked_versions_but_import_fails_reports_the_import_error(app):
    lines = check(app, "recorder", FAKE_IMPORT_FAIL="1")
    assert lines[-1] == "MISSING not installed"                 # the app's line stays (ComponentRefresh skips it)
    assert "import failed" in lines[-2] and "No module named" in lines[-2]
    assert check(app, "tips", FAKE_IMPORT_FAIL="1")[-2].count("import failed") == 1


def test_whisper_reason_names_the_folder(app):
    for f in app["hub"].rglob("*.safetensors"):
        f.unlink()
    lines = check(app, "whisper")
    assert lines[-1].startswith("MISSING")
    assert str(app["hub"] / "models--mlx-community--whisper-large-v3-turbo") in lines[-2]


def test_reasons_carry_no_secret_names(app):
    env_extra = {"ANTHROPIC_API_KEY": "sk-test-secret-value"}
    for step in STEPS:
        assert all("sk-test-secret-value" not in ln for ln in check(app, step, **env_extra))
