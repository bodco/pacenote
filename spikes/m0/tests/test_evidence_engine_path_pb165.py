"""PB-165: project memory after the app folder moved (~/work/Tools to ~/code/Tools, 30.11).

1. No code path builds the old folder: a grep over the app sources, the engine and the build tools.
2. `evidence status --sizes`: what fills a store, so a store far larger than the others (3.8 GB on 02.12) can be
   explained from the store itself. The growth mechanism shown here (a file edited between passes keeps every older
   revision with its snippets as history) is a fixture, not the owner's measured store.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import store as S

M0 = Path(__file__).absolute().parents[1]
REPO = M0.parents[1]
OLD = time.time() - 30 * 86400

# The needle is built, so this file does not match itself.
NEEDLE = "work" + "/" + "Tools"
# Code that runs on the PM's Mac: the app (not its CoreChecks fixtures), the engine, the build tools.
CODE = ["app/Sources/LiveTips", "app/Sources/LiveTipsCore", "app/buildtools", "spikes/m0/livetips_m0"]


def test_no_code_path_builds_the_old_app_folder():
    r = subprocess.run(["git", "grep", "-n", "-F", NEEDLE, "--"] + CODE, cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode in (0, 1), r.stderr
    assert r.stdout.strip() == "", "old app folder in code:\n" + r.stdout


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def put(root, rel, text, mtime):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (mtime, mtime))
    return p


def status(capsys, uid, root, *extra):
    capsys.readouterr()
    assert CLI.main(["status", "--project-uid", uid, "--root", str(root)] + list(extra)) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_status_sizes_shows_what_fills_the_store(env, capsys):
    put(env, "docs/plan.md", "# Plan\n\nMike owns the Acme rollout.\n", OLD)
    st = S.Store.open(uid="p-1", root=str(env))
    # A document edited between passes (a running agenda, a mirrored page): every edit is a new revision and the
    # older ones stay with their snippets as history.
    for i in range(5):
        lines = "".join("- item {} of edit {}: Emily checks the invoice export.\n".format(n, i) for n in range(20 + i))
        put(env, "docs/agenda.md", "# Agenda\n\n" + lines, OLD + 60 * (i + 1))
        IG.ingest(st, str(env), quiet_s=0, voices={})
    st.conn.close()

    plain = status(capsys, "p-1", env)
    assert "sizes" not in plain                   # the app's status never reads every snippet
    out = status(capsys, "p-1", env, "--sizes")["sizes"]
    assert out["file_bytes"] > 0 and out["wal_bytes"] >= 0 and out["free_bytes"] >= 0
    doc = out["kinds"]["file"]
    assert doc["sources"] == 2
    assert doc["revisions"] == 6 and doc["superseded"] == 4          # agenda: 5 revisions, 4 kept as history
    assert doc["snippets"] > doc["superseded_snippets"] > 0
    assert doc["text_bytes"] > 0
    top = out["top_sources"][0]
    assert top["uri"].endswith("docs/agenda.md") and top["revisions"] == 5
    assert set(out["segment_cache"]) == {"rows", "bytes"}
    # every table is listed, the full-text shadow tables included, so nothing that fills the store is left out
    st = S.Store.open(uid="p-1", root=str(env), readonly=True)
    names = {r[0] for r in st.q("SELECT name FROM sqlite_master WHERE type='table'")}
    st.conn.close()
    assert names <= set(out["tables"]) and "snippet_fts_data" in out["tables"]
    assert out["tables"]["snippet"]["rows"] == doc["snippets"]


def test_sizes_command_runs_as_documented(env, tmp_path):
    """The command in the docs and the app.log hint works from a plain shell: the flag and the store folder are given
    on the command line, nothing else is set."""
    put(env, "docs/plan.md", "# Plan\n\nMike owns the Acme rollout.\n", OLD)
    st = S.Store.open(uid="p-2", root=str(env))
    IG.ingest(st, str(env), quiet_s=0, voices={})
    st.conn.close()
    clean = {k: v for k, v in os.environ.items() if not k.startswith("LT_")}
    clean.update(LT_EVIDENCE="1", LT_SUPPORT_DIR=str(tmp_path / "support"))
    r = subprocess.run([sys.executable, "-m", "livetips_m0.evidence", "status", "--project-uid", "p-2", "--sizes"],
                       cwd=M0, env=clean, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["sizes"]["kinds"]["file"]["sources"] == 1
