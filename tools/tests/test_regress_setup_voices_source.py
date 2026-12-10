"""PB-203 regression guard (fix 55b64a46, 0.24.1): the speaker model installs from Pacenote's own copy of the pinned
file first, and a file whose SHA-256 does not match is never kept.

Old code downloaded only the sherpa-onnx upload, which was re-uploaded without its feature_normalize_type metadata:
the checksum no longer matched and Speaker identification would not install for new users.
This is a static check of setup.sh (the install itself needs the network and a Mac), so it pins the order and the
refusal, not a real download. Fails on 55b64a46^, passes on the fix.
"""
import os
import re
from pathlib import Path

# PN_REGRESS_ROOT points at a tree of old code to prove the test fails there (see qa/regression-inventory.md)
ROOT = Path(os.environ.get("PN_REGRESS_ROOT") or Path(__file__).absolute().parents[2])
SETUP = ROOT / "app" / "Resources" / "setup.sh"


def _voices_block():
    text = SETUP.read_text(encoding="utf-8")
    m = re.search(r"\n  install:voices\)\n(.*?)\n    echo \"Speaker identification ready\"", text, re.S)
    assert m, "install:voices step not found in setup.sh"
    return m.group(1)


def test_own_copy_comes_before_the_original():
    block = _voices_block()
    own = block.find("github.com/bodco/live-tips/releases/download/models-wespeaker")
    orig = block.find("github.com/k2-fsa/sherpa-onnx/releases/download")
    assert own != -1, "Pacenote's own copy of the model is not a download source"
    assert orig != -1 and own < orig, "the own copy must be tried first, the original is the fallback"


def test_every_download_is_checked_against_the_pinned_sha256():
    block = _voices_block()
    assert re.search(r"h=[0-9a-f]{64}", block), "the pinned SHA-256 is missing"
    assert 'dl "$u" "$part"' in block and 'sha_ok "$part" "$h"' in block
    # a file that fails the check is moved into models/ only after sha_ok, and the step fails when nothing matches
    assert block.index('sha_ok "$part" "$h"') < block.index('mv "$part" "$out"')
    assert "exit 1" in block.split("done", 1)[1]
