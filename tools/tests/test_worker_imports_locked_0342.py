"""0.34.2: every package the SX3 worker imports is in the locks the apps install from.

`livetips_m0.sx3.crypto` imports `cryptography`; it was in spikes/m0/requirements.txt (a developer's venv) and in
neither lock, so on a person's Mac the worker ended at start with ModuleNotFoundError and no call file was uploaded.
The import graph is read from the source, so a new import without a lock line fails here.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "spikes" / "m0"
MAC = ROOT / "app" / "Resources" / "python" / "tips.lock"
WIN = ROOT / "win" / "component" / "core.lock"
DIST = {"yaml": "pyyaml"}       # module name -> package name, where they differ


def file_of(module: str):
    p = CORE.joinpath(*module.split("."))
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py")
    return p / "__init__.py" if (p / "__init__.py").is_file() else None


def imports(path: Path, module: str, everywhere: bool):
    """The modules a file imports: at its top level (what runs at start), or anywhere in it."""
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for n in ast.walk(tree) if everywhere else tree.body:
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                up = package.split(".")[:len(package.split(".")) - (n.level - 1)]
                base = ".".join(up + ([n.module] if n.module else []))
            yield base
            yield from (base + "." + a.name for a in n.names)


def third_party(start: str) -> set:
    seen, todo, out = set(), [start], set()
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        top = m.split(".")[0]
        if top == "livetips_m0":
            f = file_of(m)
            if f is not None:
                todo += list(imports(f, m, everywhere=m.startswith("livetips_m0.sx3")))
                if "." in m:
                    todo.append(m.rpartition(".")[0])
        elif top and top not in sys.stdlib_module_names:
            out.add(top)
    return out


def locked(path: Path) -> set:
    return {m.lower() for m in re.findall(r"^([A-Za-z0-9._-]+)==", path.read_text(encoding="utf-8"), re.M)}


def test_the_graph_sees_the_worker():
    assert "cryptography" in third_party("livetips_m0.sx3.worker")


def test_every_import_of_the_worker_is_in_both_locks():
    need = {DIST.get(m, m).lower() for m in third_party("livetips_m0.sx3.worker")}
    assert need - locked(MAC) == set(), "missing in tips.lock"
    assert need - locked(WIN) == set(), "missing in core.lock"


def test_setup_checks_that_it_imports():
    sh = (ROOT / "app" / "Resources" / "setup.sh").read_text(encoding="utf-8")
    block = sh[sh.index("check:tips)"):sh.index("install:tips)")]
    assert block.count("cryptography") == 2, "the check and its reason"
