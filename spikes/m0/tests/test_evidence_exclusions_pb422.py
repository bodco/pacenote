"""PB-422 (SX3 R1 gap M10, spec 1A.5): the local evidence walk applies the project's sync exclusions.

A file the person excluded from sync is never read into the local evidence index, so it never reaches retrieval or a
preparation; a file excluded after it was indexed leaves the index on the next ingest (and comes back when the pattern
is removed). The list is the one the Mac applies to the sync: `<support>/sx3/project-exclusions.json`, keyed by the
project slug (`ProjectExclusionStore` in the app). Without a list of its own a project has the default patterns.
Synthetic project only (Mike, Emily).
"""
import json
import os
import time
from pathlib import Path

import pytest

from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import search as SE
from livetips_m0.evidence import store as S
from livetips_m0.sx3 import exclusions as X

OLD = time.time() - 30 * 86400
SLUG = "orbit"
TOKEN = "quokkaledger"                     # only the private file says it
PRIVATE = "Emily-private/diary.md"
PLAN = "Budget/plan.md"
CALL = "live/2026-11-05-weekly-sync/2026-11-05-1430-weekly-sync.md"


@pytest.fixture
def env(tmp_path, monkeypatch):
    support = tmp_path / "support"
    monkeypatch.setenv("LT_SUPPORT_DIR", str(support))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "Orbit"
    root.mkdir()
    return root, support


def put(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (OLD, OLD))
    return p


def save_list(support, slug, exclusions):
    """The file the Mac writes (ProjectExclusionStore.save): {slug: {exclusions, remove_on_server}}."""
    f = Path(support) / "sx3" / "project-exclusions.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    all_ = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    all_[slug] = {"exclusions": exclusions.to_dict(), "remove_on_server": False}
    f.write_text(json.dumps(all_, sort_keys=True), encoding="utf-8")
    return f


def project(root):
    put(root, PLAN, "# Plan\n\nMike pays 5 dollars on Friday.\n")
    put(root, PRIVATE, "# Diary\n\nEmily keeps the %s note private.\n" % TOKEN)
    put(root, CALL, "# Live transcript\n\n- Start: 2026-11-05 14:30:00\n\n[14:30:10] Mike (en): The budget is fine.\n")


def run(st, root, **kw):
    kw.setdefault("quiet_s", 0)
    kw.setdefault("voices", {})
    kw.setdefault("slug", SLUG)
    return IG.ingest(st, str(root), **kw)


def passing(st):
    """The text of every snippet that passes access for a request (what search and a preparation can use)."""
    SE.prepare(st, None, None, ())
    q = ("SELECT sn.text FROM snippet sn JOIN _snip x ON x.sid=sn.id JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
         " ON s.id=rv.source_id WHERE x.cls='pass' ORDER BY s.uri, sn.ord")
    return "\n".join(r[0] for r in st.q(q))


def state(st, uri):
    r = st.one("SELECT state FROM source WHERE uri=?", (uri,))
    return r[0] if r else None


def test_a_file_the_project_excludes_from_sync_is_never_indexed(env):
    root, support = env
    project(root)
    save_list(support, SLUG, X.default_config(extra_patterns=("Emily-private/",)))
    st = S.Store.open(uid="p-1", root=str(root))
    run(st, root)
    assert state(st, PRIVATE) is None                      # no source row at all: the text was never read
    assert TOKEN not in passing(st)
    assert state(st, PLAN) == "active" and "5 dollars" in passing(st)
    assert state(st, CALL) == "active"


def test_a_file_excluded_after_it_was_indexed_leaves_the_index_and_comes_back(env):
    root, support = env
    project(root)
    st = S.Store.open(uid="p-1", root=str(root))
    run(st, root)
    assert state(st, PRIVATE) == "active" and TOKEN in passing(st)      # no exclusion yet: indexed
    save_list(support, SLUG, X.default_config(extra_patterns=("Emily-private/",)))
    run(st, root)
    assert state(st, PRIVATE) != "active"
    assert TOKEN not in passing(st)
    assert state(st, PLAN) == "active"
    save_list(support, SLUG, X.default_config())                        # the pattern removed again
    run(st, root)
    assert state(st, PRIVATE) == "active" and TOKEN in passing(st)


def test_a_project_with_no_list_of_its_own_has_the_default_patterns(env):
    root, support = env
    project(root)
    put(root, "node_modules/pkg/readme.md", "# Package\n\nA vendored readme.\n")
    put(root, "__pycache__/notes.md", "# Cache\n\nA cache note.\n")
    st = S.Store.open(uid="p-1", root=str(root))
    run(st, root)
    assert state(st, PRIVATE) == "active"                  # a custom pattern of nobody: still indexed
    assert state(st, "node_modules/pkg/readme.md") is None
    assert state(st, "__pycache__/notes.md") is None


def test_a_pass_without_a_slug_uses_the_slug_the_store_knows(env):
    """A rebuild and other callers pass no slug: the store's slug_hint names the project's list."""
    root, support = env
    project(root)
    save_list(support, SLUG, X.default_config(extra_patterns=("Emily-private/",)))
    st = S.Store.open(uid="p-1", root=str(root), slug=SLUG)
    run(st, root, slug="")
    assert state(st, PRIVATE) is None and TOKEN not in passing(st)


def test_another_projects_list_and_a_broken_file_give_the_defaults(env):
    root, support = env
    project(root)
    save_list(support, "globex", X.default_config(extra_patterns=("Emily-private/",)))
    st = S.Store.open(uid="p-1", root=str(root))
    run(st, root)
    assert state(st, PRIVATE) == "active"                  # the list of the slug globex is not this project's
    (support / "sx3" / "project-exclusions.json").write_text("{not json", encoding="utf-8")
    assert IG.project_exclusions(SLUG).to_dict() == X.default_config().to_dict()
    run(st, root)
    assert state(st, PRIVATE) == "active"


def test_pacenote_call_files_are_never_hidden_by_a_pattern(env):
    """Like the sync: exclusions cover only the person's own files (sx3.inventory, classify origin pacenote)."""
    root, support = env
    project(root)
    save_list(support, SLUG, X.default_config(extra_patterns=("*.md",)))
    st = S.Store.open(uid="p-1", root=str(root))
    run(st, root)
    assert state(st, CALL) == "active"
    assert state(st, PLAN) is None and state(st, PRIVATE) is None


@pytest.mark.parametrize("rel", ["logs/a.md", "log/a.md", ".git/a.md", "node_modules/a.md", "__pycache__/a.md",
                                 "svc/a.log", "svc/a.log.1", "svc/a.log.txt", "docs/.DS_Store"])
def test_every_default_pattern_keeps_its_file_out_of_the_walk(tmp_path, rel):
    root = tmp_path / "Orbit"
    put(root, PLAN, "# Plan\n")
    put(root, rel, "# Hidden\n\nA file of a default pattern.\n")
    assert X.default_config().decide(rel, 30) is not None
    walked = IG.walk(str(root))
    assert PLAN in walked and rel not in walked


def test_the_walk_takes_an_explicit_list_and_defaults_without_one(tmp_path):
    root = tmp_path / "Orbit"
    project(root)
    put(root, "node_modules/pkg/readme.md", "# Package\n")
    assert PRIVATE in IG.walk(str(root))
    assert "node_modules/pkg/readme.md" not in IG.walk(str(root))
    assert PRIVATE not in IG.walk(str(root), exclusions=X.default_config(extra_patterns=("emily-private/",)))
