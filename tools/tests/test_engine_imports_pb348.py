"""PB-348: every livetips_m0 entry module imports with the packages the apps install (tools/engine_imports.py)."""
import re
import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine_imports as ei  # noqa: E402


def lock(name):
    return ei.LOCKS[name].read_text(encoding="utf-8")


def without(text, package):
    """The lock with one package's pinned block removed (a pin is `name==x \\` plus its --hash lines)."""
    return re.sub(rf"^{re.escape(package)}==.*?(?=^\S|\Z)", "", text, flags=re.M | re.S)


def test_entry_modules_are_found_from_source():
    mods = ei.entry_modules()
    assert {"livetips_m0.sx3.worker", "livetips_m0.quality_judge", "livetips_m0.evidence.app"} <= mods
    assert len(mods) > 40


def test_the_graph_sees_the_packages():
    assert "cryptography" in ei.third_party("livetips_m0.sx3.worker")


def test_every_entry_module_is_covered_by_both_locks():
    assert ei.static_gaps(lock("mac")) == []
    assert ei.static_gaps(lock("win")) == []


def test_a_lock_without_cryptography_fails_for_the_worker():
    """The state of build 5013: the worker needs cryptography and the lock has no line for it."""
    for name in ("mac", "win"):
        bad = without(lock(name), "cryptography")
        assert "cryptography==" not in bad
        gaps = ei.static_gaps(bad)
        assert any(g.startswith("livetips_m0.sx3.worker:") and "cryptography" in g for g in gaps), gaps


def test_a_lock_without_jsonschema_fails_for_the_judge():
    """B8: quality_judge needs jsonschema through the engine; the real tree must flag it when the lock lacks it."""
    assert "jsonschema" in ei.third_party("livetips_m0.quality_judge")
    for name in ("mac", "win"):
        gaps = ei.static_gaps(without(lock(name), "jsonschema"))
        assert any(g.startswith("livetips_m0.quality_judge:") and "jsonschema" in g for g in gaps), gaps


def test_run_check_fails_on_module_not_found(tmp_path):
    core = tmp_path / "m0"
    pkg = core / "livetips_m0"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "needs_missing.py").write_text(textwrap.dedent("""\
        import a_package_nobody_installed
        if __name__ == '__main__':
            pass
        """), encoding="utf-8")
    (pkg / "fine.py").write_text("import json\nif __name__ == '__main__':\n    pass\n", encoding="utf-8")
    gaps = ei.run_gaps(sys.executable, core, launchers=[])
    assert len(gaps) == 1 and gaps[0].startswith("livetips_m0.needs_missing: ModuleNotFoundError")


def test_cli_exit_code(tmp_path):
    r = subprocess.run([sys.executable, str(Path(ei.__file__))], capture_output=True, text=True)
    assert r.returncode == 0 and "engine imports: OK" in r.stdout, r.stdout


def test_launcher_forms_and_package_main(tmp_path):
    """Rust `"-m".into(), "livetips_m0.x"` and Swift `"-m", "livetips_m0.x"` name entry modules; a package's
    __main__.py is read for its imports."""
    core = tmp_path / "m0"
    pkg = core / "livetips_m0"
    (pkg / "svc").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "svc" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "svc" / "__main__.py").write_text("import cryptography\n", encoding="utf-8")
    (pkg / "viars.py").write_text("import yaml\n", encoding="utf-8")
    (pkg / "viaswift.py").write_text("import yaml\n", encoding="utf-8")
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.rs").write_text('let a = vec!["-m".into(), "livetips_m0.viars".into()];', encoding="utf-8")
    (src / "b.swift").write_text('p.arguments = ["-m", "livetips_m0.viaswift", "--x"]', encoding="utf-8")
    assert ei.entry_modules(core, [src]) >= {"livetips_m0.svc", "livetips_m0.viars", "livetips_m0.viaswift"}
    gaps = ei.static_gaps("", core, [src])
    assert any("svc:" in g and "cryptography" in g for g in gaps), gaps
    assert any("viars:" in g and "yaml" in g for g in gaps) and any("viaswift:" in g for g in gaps), gaps


def _gate():
    import importlib.util
    spec = importlib.util.spec_from_file_location("artifact_gate_pb348", Path(ei.__file__).parent / "release" / "artifact_gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_app(tmp_path, lock_text):
    res = tmp_path / "Pacenote.app" / "Contents" / "Resources"
    (res / "python").mkdir(parents=True)
    (res / "python" / "tips.lock").write_text(lock_text, encoding="utf-8")
    pkg = res / "engine" / "spikes" / "m0" / "livetips_m0"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "w.py").write_text("import cryptography\nif __name__ == '__main__':\n    pass\n", encoding="utf-8")
    return str(tmp_path / "Pacenote.app")


def test_the_artifact_gate_check_passes_and_fails(tmp_path):
    gate = _gate()
    ok, why = gate.check_engine_imports(_fake_app(tmp_path / "a", "cryptography==1.0 \\\n"))
    assert ok, why
    ok, why = gate.check_engine_imports(_fake_app(tmp_path / "b", "pyyaml==6.0 \\\n"))
    assert not ok and "cryptography" in why
    src = (Path(ei.__file__).parent / "release" / "artifact_gate.py").read_text(encoding="utf-8")
    assert 'guarded("engine-imports", check_engine_imports, app)' in src


def test_python_39_without_stdlib_names_gives_the_same_answer(monkeypatch):
    """Round 1: the artifact gate runs on the Mac's system python3 (3.9), which has no sys.stdlib_module_names; the
    check used to pass there as skipped. The fallback must see the same packages and the same gaps."""
    want_worker = ei.third_party("livetips_m0.sx3.worker")
    want_judge = ei.third_party("livetips_m0.quality_judge")
    broken = without(lock("mac"), "cryptography")
    want_gaps = ei.static_gaps(broken)
    monkeypatch.delattr(sys, "stdlib_module_names")
    assert ei.is_stdlib("json") and ei.is_stdlib("sys") and ei.is_stdlib("concurrent")
    assert not ei.is_stdlib("cryptography") and not ei.is_stdlib("not_a_module_pb348")
    assert ei.third_party("livetips_m0.sx3.worker") == want_worker
    assert ei.third_party("livetips_m0.quality_judge") == want_judge
    assert ei.static_gaps(broken) == want_gaps and want_gaps
    assert ei.static_gaps(lock("mac")) == [] and ei.static_gaps(lock("win")) == []


def test_engine_parses_as_python_39():
    """The artifact gate reads the engine with the Mac's system python3 (3.9): newer syntax would break the check."""
    import ast
    bad = []
    for f in (ei.CORE / "livetips_m0").rglob("*.py"):
        try:
            ast.parse(f.read_text(encoding="utf-8"), feature_version=(3, 9))
        except SyntaxError as e:
            bad.append(f"{f.name}:{e.lineno}")
    assert bad == []
