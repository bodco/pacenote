#!/usr/bin/env python3
"""PB-348: every `livetips_m0` entry module imports with the packages the app installs.

The Mac app runs the engine with the Python of its tips venv (tips.lock), the Windows shell with the core venv
(core.lock). An entry module is one the apps start with `python -m livetips_m0.<name>` or that has a __main__ guard.
Two checks:

  static (default, no packages needed): the third-party modules each entry module imports at its top level, through
      the package's own modules, must be named in the lock (a missing line is what ended the SX3 worker 161 times on
      build 5013, ModuleNotFoundError cryptography). Guarded imports (try/except, inside a function) are not counted.
  --run PYTHON: starts each entry module's import in that interpreter (`-I`, cwd spikes/m0) and fails on
      ModuleNotFoundError. Use it with the packaged environment, after the install.

Exit 0 when clean, 1 with one line per gap. No secrets are read.
"""
import argparse
import ast
import re
import importlib.util
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "spikes" / "m0"
LOCKS = {"mac": ROOT / "app" / "Resources" / "python" / "tips.lock", "win": ROOT / "win" / "component" / "core.lock"}
DIST = {"yaml": "pyyaml", "PIL": "pillow", "cv2": "opencv-python"}      # import name -> package name, where they differ
LAUNCHERS = [ROOT / "app" / "Sources", ROOT / "win" / "app" / "src-tauri" / "src"]
DASH_M = re.compile(r'"-m"(?:\.into\(\))?\s*,\s*"(livetips_m0(?:\.\w+)*)')


def file_of(module: str, core: Path = CORE):
    p = core.joinpath(*module.split("."))
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py")
    return p / "__init__.py" if (p / "__init__.py").is_file() else None


def entry_modules(core: Path = CORE, launchers=None) -> set:
    """Modules with a __main__ guard, plus every `livetips_m0.x` a Swift or Rust launcher names after `-m`."""
    out = set()
    for f in (core / "livetips_m0").rglob("*.py"):
        parts = list(f.relative_to(core).with_suffix("").parts)
        if parts[-1] == "__main__":
            out.add(".".join(parts[:-1]))
        elif parts[-1] != "__init__" and re.search(r"^if\s+__name__\s*==", f.read_text(encoding="utf-8"), re.M):
            out.add(".".join(parts))
    for d in (LAUNCHERS if launchers is None else launchers):
        for f in list(Path(d).rglob("*.swift")) + list(Path(d).rglob("*.rs")):
            for m in DASH_M.finditer(f.read_text(encoding="utf-8", errors="replace")):
                if file_of(m.group(1), core):
                    out.add(m.group(1))
    return out


def _imports(path: Path, module: str):
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for n in ast.parse(path.read_text(encoding="utf-8")).body:        # top level only: what runs at the import
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                up = package.split(".")[:len(package.split(".")) - (n.level - 1)]
                base = ".".join(up + ([n.module] if n.module else []))
            yield base
            yield from (base + "." + a.name for a in n.names)


def is_stdlib(top: str) -> bool:
    """A module of the Python that runs this check. 3.10+ names them; 3.9 (the Mac's system python3, which runs the
    artifact gate) is asked where the module lives: built in, frozen or in the stdlib folder outside site-packages."""
    names = getattr(sys, "stdlib_module_names", None)
    if names is not None:
        return top in names
    if top in sys.builtin_module_names:
        return True
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    origin = spec.origin or ""
    if origin in ("built-in", "frozen"):
        return True
    try:
        here = Path(origin).resolve()
        homes = {Path(sysconfig.get_paths()["stdlib"]).resolve(), Path(sys.base_prefix).resolve()}   # Windows: DLLs
    except (OSError, ValueError):
        return False
    return any(h in here.parents for h in homes) and "site-packages" not in here.parts and "dist-packages" not in here.parts


def third_party(start: str, core: Path = CORE) -> set:
    seen, todo, out = set(), [start], set()
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        top = m.split(".")[0]
        if top == "livetips_m0":
            f = file_of(m, core)
            if f is not None:
                todo += list(_imports(f, m))
                if "." in m:
                    todo.append(m.rpartition(".")[0])
        elif top and not is_stdlib(top):
            out.add(top)
    return out


def locked(text: str) -> set:
    return {m.lower().replace("_", "-") for m in re.findall(r"^([A-Za-z0-9._-]+)==", text, re.M)}


def static_gaps(lock_text: str, core: Path = CORE, launchers=None) -> list:
    have = locked(lock_text)
    gaps = []
    for mod in sorted(entry_modules(core, launchers)):
        # a package started with -m runs its __main__.py: that file's imports count too
        starts = [mod] + ([mod + ".__main__"] if file_of(mod + ".__main__", core) else [])
        for top in sorted(set().union(*(third_party(m, core) for m in starts))):
            if DIST.get(top, top).lower().replace("_", "-") not in have:
                gaps.append(f"{mod}: imports {top} at its top level, not in the lock")
    return gaps


def run_gaps(python: str, core: Path = CORE, launchers=None) -> list:
    gaps = []
    for mod in sorted(entry_modules(core, launchers)):
        try:
            r = subprocess.run([python, "-I", "-c", f"import sys; sys.path.insert(0, '.'); import {mod}"],
                               cwd=core, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            gaps.append(f"{mod}: the import did not finish in 120 s")
            continue
        if r.returncode != 0 and "ModuleNotFoundError" in r.stderr:
            gaps.append(f"{mod}: " + r.stderr.strip().splitlines()[-1])
    return gaps


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", metavar="PYTHON", help="import every entry module with this interpreter")
    a = ap.parse_args(argv)
    if a.run:
        gaps = run_gaps(a.run)
    else:
        gaps = [f"{k}: {g}" for k, p in LOCKS.items() for g in static_gaps(p.read_text(encoding="utf-8"))]
    for g in gaps:
        print(g)
    print("engine imports: " + (f"FAILED, {len(gaps)} gap(s)" if gaps else "OK"))
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
