"""PB-339: the recorder never indexes project files during a call; the app updates the index after End call.

Before: transcriber.py started `index_loop` 20 s into every call. It embedded up to 200 chunks a pass (1500 a call)
whenever the ASR queue was empty, which is exactly while Whisper decodes the current segment, so the index competed
with Whisper for the CPU (a call at 1.5x real time instead of 4x, `index: +191 chunks ... in 204.78 s` in the log).
Now the call only reads the index it finds (HELP NOW snippets, search requests)."""
import ast
import inspect
import sys
import time
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))
import semantic as SEM  # noqa: E402


def tree() -> ast.Module:
    return ast.parse(SRC.read_text(encoding="utf-8"))


def _is_project_index(call: ast.AST) -> bool:
    f = getattr(call, "func", None)
    return isinstance(call, ast.Call) and ((isinstance(f, ast.Attribute) and f.attr == "ProjectIndex")
                                           or (isinstance(f, ast.Name) and f.id == "ProjectIndex"))


# -- AC1: no index write between recording start and End call -------------------------------------------------------

def test_the_guard_matches_the_index_write_api():
    """The checks below look for ProjectIndex.update and its keywords: they must still be that API."""
    params = inspect.signature(SEM.ProjectIndex.update).parameters
    assert {"max_chunks", "should_yield"} <= set(params)


def test_the_recorder_never_updates_the_project_index():
    t = tree()
    names = set()
    for node in ast.walk(t):
        if isinstance(node, ast.Assign) and _is_project_index(node.value):
            names |= {n.id for n in node.targets if isinstance(n, ast.Name)}
        if isinstance(node, ast.AnnAssign) and node.value is not None and _is_project_index(node.value):
            if isinstance(node.target, ast.Name):
                names.add(node.target.id)
    writes = []
    for node in ast.walk(t):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in ("update", "update_settled"):
            if (isinstance(f.value, ast.Name) and f.value.id in names) or _is_project_index(f.value):
                writes.append(node.lineno)
        if isinstance(f, ast.Attribute) and f.attr == "update_settled":
            writes.append(node.lineno)
        if {k.arg for k in node.keywords} & {"max_chunks", "should_yield"}:
            writes.append(node.lineno)
    assert not writes, f"transcriber.py writes the project index during a call at lines {sorted(set(writes))}"


def test_no_index_thread_and_no_index_progress_line():
    src = SRC.read_text(encoding="utf-8")
    assert "index: +" not in src                     # the log line of an in-call pass
    for node in ast.walk(tree()):
        if isinstance(node, ast.FunctionDef):
            assert node.name != "index_loop"


def test_the_old_config_key_stays_and_the_in_call_budget_is_gone():
    spec_src = SRC.read_text(encoding="utf-8")
    assert '"index_enabled": True' in spec_src       # older config.json files keep the key, it does nothing
    assert "index_live_max_chunks" not in spec_src and '"index_batch"' not in spec_src


# -- AC3: HELP NOW still reads the existing index during the call ---------------------------------------------------

def vec(i: int) -> np.ndarray:
    v = np.zeros(8, dtype=np.float32)
    v[i] = 1.0
    return v


class Client:
    """Fake embedding client: texts about the rollout -> axis 0, anything else -> axis 1."""
    model = "fake"
    url = "http://127.0.0.1:11434"

    def __init__(self):
        self.requests = []

    def health(self, force=False):
        return True, "ok"

    def mark_down(self, reason):
        pass

    def version(self):
        return "0"

    def model_memory(self):
        return None

    def stats(self):
        return {"calls": len(self.requests), "texts": sum(len(r) for r in self.requests), "cached": 0, "errors": 0}

    def embed(self, texts, timeout=None, use_cache=True):
        self.requests.append(list(texts))
        return np.stack([vec(0) if "rollout" in t.lower() else vec(1) for t in texts])


class NoFacts:
    facts: list = []
    last: dict = {}


class NoCards:
    mtime = 1.0
    sheet_key = None

    def snapshot(self):
        return []


@pytest.fixture(scope="module")
def T():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb339", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb339"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_help_now_reads_the_index_built_before_the_call(T, tmp_path, monkeypatch):
    monkeypatch.setenv("LT_INDEX_DIR", str(tmp_path / "index"))
    proj = tmp_path / "northwind"
    proj.mkdir()
    (proj / "rollout.md").write_text("# Orbit rollout\n\nMike and Emily agreed on the rollout plan for March.\n",
                                     encoding="utf-8")
    client = Client()
    built = SEM.ProjectIndex(proj, client=client).update()   # what `lt index` did before the call
    assert built["chunks_added"] >= 1
    before = dict(SEM.ProjectIndex(proj).read_manifest())

    sl = T.SemanticLive({}, tmp_path / "call.txt", tmp_path / "tips.jsonl", NoFacts(), NoCards(), {}, client)
    sl.start()
    deadline = time.time() + 10
    while sl.state != "on" and time.time() < deadline:
        time.sleep(0.01)
    assert sl.state == "on"
    try:
        index = SEM.ProjectIndex(proj, client=client)          # the recorder's read-only sem_index
        sem = sl.sos_context(["what did we agree on the rollout"], index)
    finally:
        sl.stop()
        sl.join(5)
    assert sem is not None
    assert [d.get("rel") for d in sem["docs"]] == ["rollout.md"]
    assert SEM.ProjectIndex(proj).read_manifest() == before    # reading changed nothing
