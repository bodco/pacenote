"""PB-168: the project search index lives under Application Support (<support>/index/<key>), never in the project
folder, so Google Drive does not sync it. An old <root>/.livetips-index is read until the new index exists, its rows
seed the first update, and it is never written or deleted."""
import importlib.util
import shutil
import sys
import unicodedata
import zlib
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
SRC = Path(__file__).resolve().parents[3] / "recorder" / "src" / "semantic.py"


def semantic():
    spec = importlib.util.spec_from_file_location("semantic_pb168", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeClient:
    model = "bge-m3"

    def __init__(self):
        self.texts = []

    def embed(self, texts, timeout=None, use_cache=True):
        self.texts += list(texts)
        out = np.zeros((len(texts), 32), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, zlib.crc32(t.encode()) % 32] = 1.0
        return out


def project(tmp_path):
    root = tmp_path / "Orbit"
    root.mkdir()
    (root / "notes.md").write_text("## Rollout\n" + "Mike and Emily agreed on the Orbit rollout date. " * 40,
                                   encoding="utf-8")
    (root / "plan.md").write_text("## Budget\n" + "Emily owns the pilot budget review. " * 40, encoding="utf-8")
    return root


def listing(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(root.rglob("*"))}


def tree_bytes(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


@pytest.mark.skipif(sys.platform == "win32", reason="goldens of POSIX paths and the macOS support folder, pinned to Swift")
def test_golden_keys_match_swift():
    sem = semantic()
    assert sem.index_key("/nonexistent-pb168/Orbit Project") == "Orbit_Project-f28cb1741e67"
    assert sem.index_key("/nonexistent-pb168/Проєкт Орбіта") == "_____________-7b5591b64d9b"
    nfd = unicodedata.normalize("NFD", "/nonexistent-pb168/Проєкт Орбіта")
    assert sem.index_key(nfd) == "_____________-7b5591b64d9b"
    assert sem.index_key("/nonexistent-pb168/.hidden") == "hidden-8f204dedcdd5"
    assert sem.index_key("/") == "project-8a5edab28263"
    assert sem.index_key("/nonexistent-pb168/Orbit Project/") == "Orbit_Project-f28cb1741e67"


@pytest.mark.skipif(sys.platform != "darwin", reason="/tmp is a link to /private/tmp on macOS only")
def test_golden_key_of_a_resolved_link_matches_swift():
    sem = semantic()
    assert sem.index_key("/tmp") == sem.index_key("/private/tmp") == "tmp-11fe14a563f7"


def test_symlinked_root_gets_the_same_key(tmp_path):
    sem = semantic()
    root = project(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(root)
    assert sem.index_key(link) == sem.index_key(root)


@pytest.mark.skipif(sys.platform == "win32", reason="goldens of POSIX paths and the macOS support folder, pinned to Swift")
def test_support_dir_follows_env(tmp_path, monkeypatch):
    sem = semantic()
    monkeypatch.delenv("LT_INDEX_DIR", raising=False)
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "sup"))
    assert sem.index_dir("/nonexistent-pb168/Orbit Project") == tmp_path / "sup" / "index" / "Orbit_Project-f28cb1741e67"
    # same goldens as IndexLocationChecks.swift: a side-by-side build folder maps to its sibling LiveTips
    for given, want in (("/x/sup", "/x/sup"), ("/x/AS/LiveTips-pacenote", "/x/AS/LiveTips"), ("/x/AS/LiveTips", "/x/AS/LiveTips")):
        monkeypatch.setenv("LT_SUPPORT_DIR", given)
        assert sem.support_dir() == Path(want)
    monkeypatch.delenv("LT_SUPPORT_DIR")
    assert sem.support_dir() == Path("~/Library/Application Support/LiveTips").expanduser()


def test_update_writes_nothing_into_the_project_folder(tmp_path):
    sem = semantic()
    root = project(tmp_path)
    before = listing(root)
    idx = sem.ProjectIndex(root, client=FakeClient())
    res = idx.update()
    assert res["committed"] and res["files"] == 2
    assert listing(root) == before                       # no .livetips-index, no lock, nothing else
    assert not (root / sem.INDEX_DIR).exists()
    assert (idx.dir / "manifest.json").exists() and (idx.dir / "lock").exists()
    assert root.resolve() not in idx.dir.resolve().parents
    reader = sem.ProjectIndex(root, client=FakeClient())
    assert reader.load() and reader.loaded_from == idx.dir and len(reader.meta) == len(idx.meta)


def build_legacy(tmp_path, sem):
    """An index made by the old code: built in a scratch folder, then copied to <root>/.livetips-index."""
    root = project(tmp_path)
    idx = sem.ProjectIndex(root, client=FakeClient())
    idx.update()
    shutil.copytree(idx.dir, root / sem.INDEX_DIR)
    (root / sem.INDEX_DIR / "lock").unlink()
    shutil.rmtree(idx.dir)
    return root


def test_old_index_is_read_until_the_new_one_exists(tmp_path):
    sem = semantic()
    root = build_legacy(tmp_path, sem)
    idx = sem.ProjectIndex(root, client=FakeClient())
    assert not idx.dir.exists()
    assert idx.load() and idx.loaded_from == root / sem.INDEX_DIR and idx.meta
    assert idx.search_vec(np.asarray(idx.vecs[0], dtype=np.float32), k=1)


def test_first_update_moves_old_rows_without_embedding_and_never_touches_the_old_folder(tmp_path):
    sem = semantic()
    root = build_legacy(tmp_path, sem)
    legacy = root / sem.INDEX_DIR
    old_bytes = tree_bytes(legacy)
    old_mtimes = {p: p.stat().st_mtime_ns for p in legacy.rglob("*")}
    client = FakeClient()
    idx = sem.ProjectIndex(root, client=client)
    res = idx.update()
    assert client.texts == []                            # unchanged files: no new embeddings
    assert res["committed"] and res["files"] == 2 and res["chunks"] > 0
    assert (idx.dir / "manifest.json").exists()
    assert tree_bytes(legacy) == old_bytes               # the old folder is left exactly as it was
    assert {p: p.stat().st_mtime_ns for p in legacy.rglob("*")} == old_mtimes
    reader = sem.ProjectIndex(root, client=FakeClient())
    assert reader.load() and reader.loaded_from == idx.dir


def test_long_lived_reader_switches_to_the_new_folder(tmp_path):
    sem = semantic()
    root = build_legacy(tmp_path, sem)
    reader = sem.ProjectIndex(root, client=FakeClient())
    assert reader.load() and reader.loaded_from == root / sem.INDEX_DIR
    sem.ProjectIndex(root, client=FakeClient()).update()   # new folder gets gen 1, may equal the old gen
    assert reader.load() and reader.loaded_from == reader.dir


def test_rebuild_ignores_old_rows_and_still_leaves_the_old_folder(tmp_path):
    sem = semantic()
    root = build_legacy(tmp_path, sem)
    old_bytes = tree_bytes(root / sem.INDEX_DIR)
    client = FakeClient()
    res = sem.ProjectIndex(root, client=client).update(rebuild=True)
    assert client.texts and res["committed"]
    assert tree_bytes(root / sem.INDEX_DIR) == old_bytes
