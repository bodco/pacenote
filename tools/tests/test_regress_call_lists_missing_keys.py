"""PB-203 regression guard (fix b51ed0c6): the call lists resolver must survive a parsed Meeting notes dict that
has no `decisions` or no `actions` key (a call page meeting dict can lack them).

Old code: `mn["decisions"]` and `mn["actions"]` raised KeyError, so the Decisions / Tasks lists of the call page
broke for such a call. Fails on b51ed0c6^ (KeyError), passes on the fix.
"""
import os
import sys
from pathlib import Path

# PN_REGRESS_ROOT points at a tree of old code to prove the test fails there (see qa/regression-inventory.md)
ROOT = Path(os.environ.get("PN_REGRESS_ROOT") or Path(__file__).absolute().parents[2])
sys.path.insert(0, str(ROOT / "spikes" / "m0"))

from livetips_m0 import call_lists as CL  # noqa: E402


def test_notes_dict_without_decisions_does_not_raise():
    out = CL.resolve([], None, mn={"summary": "Mike and Emily agreed the pilot plan."})
    assert out["decision_items"] == []
    assert out["decisions_from"] == "none"


def test_notes_dict_without_actions_does_not_raise():
    out = CL.resolve([], None, mn={"decisions": []})
    assert out["tasks"] == []
    assert out["tasks_from"] == "none"


def test_notes_dict_with_null_lists_does_not_raise():
    out = CL.resolve([], None, mn={"decisions": None, "actions": None, "summary": "x"})
    assert out["decision_items"] == [] and out["tasks"] == []
