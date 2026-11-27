import difflib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
sys.path.insert(0, str(HERE.parent))
import golden_harness as g  # noqa: E402

g.BASE = dict(g.BASE, topic_gate=False)
with tempfile.TemporaryDirectory() as d:
    got = g.run_variant("classic", Path(d))
main = subprocess.run(["git", "show", "main:spikes/m0/tests/golden/classic.json"], cwd=HERE.parent,
                      capture_output=True, text=True, check=True).stdout
a = json.dumps(json.loads(main), sort_keys=True, indent=0).splitlines()
b = json.dumps(got, sort_keys=True, indent=0).splitlines()
print("\n".join(list(difflib.unified_diff(a, b, "main", "branch_gate_off", n=3, lineterm=""))[:200]))
