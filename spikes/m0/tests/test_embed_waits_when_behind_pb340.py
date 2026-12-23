"""PB-340: line embedding waits while transcription is behind, as rules/asr.yaml > backlog says.

Before: PB-271 set the 'behind' flag (ASR.BEHIND) and paused live translation with it, but SemanticLive.behind stayed
`lambda: False` for the whole call (nobody assigned it), so the line embedding kept its normal pace and a question of
theirs still went to the server at once while Whisper was behind."""
import ast
import importlib.util
import sys
import threading
import time
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))
import asr_choice as ASR  # noqa: E402


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb340", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb340"] = mod
    spec.loader.exec_module(mod)
    return mod


def _call_function() -> ast.FunctionDef:
    """The function that runs a call: the one that builds ASR.Behind()."""
    for node in ast.walk(ast.parse(SRC.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef):
            for st in node.body:
                if (isinstance(st, ast.Assign) and isinstance(st.value, ast.Call)
                        and ast.unparse(st.value.func) == "ASR.Behind"):
                    return node
    raise AssertionError("no function builds ASR.Behind()")


# -- AC1: SemanticLive.behind follows the Behind flag ---------------------------------------------------------------

def test_the_call_hands_the_behind_flag_to_the_line_embedding():
    fn = _call_function()
    built = assigned = None
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "ASR.Behind":
            built = node.lineno
        if (isinstance(node, ast.Assign) and any(ast.unparse(t) == "sem_live.behind" for t in node.targets)
                and ast.unparse(node.value) == "behind.flag.is_set"):
            assigned = node.lineno
    assert built is not None
    assert assigned is not None, "SemanticLive.behind is never set: line embedding ignores the behind flag"
    assert assigned > built


class Client:
    model = "fake"
    url = "http://127.0.0.1:11434"
    calls = 0

    def health(self, force=False):
        return True, "ok"

    def mark_down(self, reason):
        pass

    def version(self):
        return "0"

    def model_memory(self):
        return None

    def embed(self, texts, timeout=None, use_cache=True):
        v = np.zeros((len(texts), 8), dtype=np.float32)
        v[:, 0] = 1.0
        return v


class NoFacts:
    facts: list = []
    last: dict = {}


class PhaseCards:
    mtime = 1.0
    sheet_key = None

    def snapshot(self):
        return [{"id": "phase2", "gist": "Phase 2 plan", "triggers": ["phase two", "second phase"]}]

    def fire_semantic(self, cid, line, score):
        return None


def test_a_batch_waits_while_the_flag_is_set_and_goes_once_it_clears(T, tmp_path):
    sl = T.SemanticLive({"semantic_batch_s": 1.0}, tmp_path / "c.txt", tmp_path / "t.jsonl", NoFacts(), PhaseCards(),
                        {}, Client())
    sl._sync()
    sl.state = "on"
    behind = ASR.Behind(flag=threading.Event())
    sl.behind = behind.flag.is_set                         # what the call does (PB-340)
    sl.submit(T.Line("them", 1_700_000_000.0, "en", "Mike asked about the second phase of work"), False)
    sl.q[0] = sl.q[0][:2] + (time.monotonic() - 1.5,)     # waited longer than the interval, not twice it
    assert sl.batch_due()
    assert behind.observe(behind.over + 1) == "on"
    assert not sl.batch_due()                              # behind: the line waits
    assert behind.observe(behind.until) == "off"
    assert sl.batch_due()                                  # caught up: it goes


# -- AC2: the log says when embedding waits and when it resumes ------------------------------------------------------

def test_the_log_line_for_both_moments(T):
    on, off = T.embed_wait_line("on", True), T.embed_wait_line("off", True)
    assert on and "line embedding waits" in on
    assert off and "line embedding resumes" in off
    assert T.embed_wait_line(None, True) is None           # no change, no line
    assert T.embed_wait_line("on", False) is None          # the semantic layer is off this call: nothing to say
    for s in (on, off):
        assert chr(0x2014) not in s                       # no em dash in a log line


def test_behind_note_writes_the_embedding_line():
    fn = _call_function()
    note = next(n for n in ast.walk(fn) if isinstance(n, ast.FunctionDef) and n.name == "behind_note")
    src = ast.unparse(note)
    assert "embed_wait_line(ev, sem_live is not None)" in src
    assert "live translation pauses until it catches up" in src   # PB-271's line stays as it was
