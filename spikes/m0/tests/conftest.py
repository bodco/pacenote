import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("LT_VOICES", "")   # PB-51: never the PM's own voice library (identity.voices_path)

HERE = Path(__file__).absolute()   # not resolve(): mutation testing links the tree and must import its own copy
sys.path.insert(0, str(HERE.parents[1]))          # spikes/m0
APP = HERE.parents[3]                             # tools/live-tips-app
FIX = APP / "Fixtures"
sys.path.insert(0, str(HERE.parent))              # tests/ (golden_harness)


@pytest.fixture(autouse=True)
def _index_home(tmp_path_factory, monkeypatch):
    """PB-168: the project search index goes to a temp folder, never the real Application Support."""
    monkeypatch.setenv("LT_INDEX_DIR", str(tmp_path_factory.mktemp("lt-index")))
