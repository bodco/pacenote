import os
import sys
from pathlib import Path

import pytest

# Windows: the sidecar starts the core with PYTHONUTF8=1, so child Pythons the tests start run that way too.
# UTF-8 mode cannot be switched on for this process here; its own file and pipe calls name encoding="utf-8".
os.environ.setdefault("PYTHONUTF8", "1")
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


@pytest.fixture(autouse=True)
def _no_live_embed_server(monkeypatch):
    """The meaning check of a test never asks the embedding server of the Pacenote that runs on this computer (port
    11435): with it up, similar cards were merged and the tip limits counted fewer cards. A test's own server still works."""
    from livetips_m0 import topic_meaning
    real, live = topic_meaning.loopback_embedder, 11435
    monkeypatch.setattr(topic_meaning, "loopback_embedder",
                        lambda port, timeout: (lambda texts: None) if int(port) == live else real(port, timeout))
