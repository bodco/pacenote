"""Scratch (deleted after use): run the PB-116 tests with the HEAD versions of the changed modules."""
import importlib
import os
import subprocess
import sys

M0 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spikes", "m0")
os.chdir(M0)
sys.path.insert(0, M0)
sys.path.insert(0, os.path.join(M0, "tests"))
MODS = {"livetips_m0.sheet.readers": "spikes/m0/livetips_m0/sheet/readers.py",
        "livetips_m0.sheet.sources": "spikes/m0/livetips_m0/sheet/sources.py",
        "livetips_m0.sheet.build": "spikes/m0/livetips_m0/sheet/build.py",
        "livetips_m0.sheet.schema": "spikes/m0/livetips_m0/sheet/schema.py"}
for name, path in MODS.items():
    m = importlib.import_module(name)
    src = subprocess.run(["git", "show", "HEAD:" + path], capture_output=True, text=True, check=True).stdout
    for k in [k for k in list(vars(m)) if not k.startswith("__")]:
        delattr(m, k)
    exec(compile(src, m.__file__, "exec"), m.__dict__)
import pytest  # noqa: E402

sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "tests/test_drive_files_pb116.py"] + sys.argv[1:]))
