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
root = HERE.parent
bad = []
for name in g.VARIANTS:
    with tempfile.TemporaryDirectory() as d:
        got = g.run_variant(name, Path(d))
    main = subprocess.run(["git", "show", "main:spikes/m0/tests/golden/%s.json" % name], cwd=root,
                          capture_output=True, text=True, check=True).stdout
    want = json.loads(main)
    same = json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)
    print(name, "identical to main" if same else "DIFFERS")
