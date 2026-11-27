"""PB-53 G3 S1 (spec 4.4): the Meeting Sheet prompts on all six routes, both fixtures and the two switched builds are
byte-equal to the golden files captured from main (tests/golden/prep_prompts, tests/prep_golden.py)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import prep_golden as G  # noqa: E402

CASES = [(r, n, "") for n in (False, True) for r in G.ROUTES] + [("code", n, to) for to, n in G.SWITCHES]


@pytest.mark.parametrize("route,near,to", CASES, ids=[G.name_of(r, n, t) for r, n, t in CASES])
def test_prompt_equals_golden_from_main(tmp_path, monkeypatch, route, near, to):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    root = G.make_project(tmp_path / "Northpoint", near)
    got = G.capture(root, route, switch_to=to)
    assert got["res"].get("done"), got["res"]
    want = (G.GOLD / G.name_of(route, near, to)).read_text(encoding="utf-8")
    assert got["prompt"] == want
