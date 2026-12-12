"""PB-186 regression guard: the recording card shows the size of what is recorded.

In the first PB-186 pass a new comment was put in the middle of a line of CallRecorder.setArm, so the window case's
`armSize = ...` ended up inside the comment and the card kept the size of the previous screen or window.
This is a static check (the card needs a Mac): every case of setArm assigns armSize in code, not in a comment.
"""
import os
import re
from pathlib import Path

# PN_REGRESS_ROOT points at a tree of old code to prove the test fails there (see qa/regression-inventory.md)
ROOT = Path(os.environ.get("PN_REGRESS_ROOT") or Path(__file__).absolute().parents[2])
SRC = ROOT / "app" / "Sources" / "LiveTips" / "CallRecorder.swift"


def _set_arm_cases():
    text = SRC.read_text(encoding="utf-8")
    m = re.search(r"private func setArm\(.*?\n(.*?)\n        \}\n", text, re.S)
    assert m, "setArm not found in CallRecorder.swift"
    code = "\n".join(line.split("//", 1)[0] for line in m.group(1).splitlines())   # comments dropped
    parts = re.split(r"\n\s*case \.", "\n" + code.split("switch src {", 1)[1])
    cases = {p.split("(", 1)[0].split(":", 1)[0].strip(): p for p in parts[1:]}
    assert set(cases) == {"window", "display", "soundOnly"}, f"unexpected setArm cases: {sorted(cases)}"
    return cases


def test_every_source_sets_the_size_in_code():
    for name, body in _set_arm_cases().items():
        assert re.search(r"\barmSize\s*=", body), f"setArm case .{name} does not set armSize in code"


def test_window_size_comes_from_the_window():
    body = _set_arm_cases()["window"]
    assert re.search(r"armSize\s*=\s*w\.map", body), "the window case must take the size from the window itself"
