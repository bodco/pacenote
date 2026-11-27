"""PB-53 G3 S3: what the app reads from the sidecar for Sources and the wizard (spec 8, 9.1, 9.2): the snapshot keeps
the readiness classes, `related --stem --changes` counts items changed in their files with the store read-only, and
`related --preview` gives the readiness as data. Invented data only (the S1 fixture)."""
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import test_evidence_related_pb53_s1 as T  # noqa: E402
import test_evidence_snapshot_pb53_s1 as SN  # noqa: E402

from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402

env = T.env
on = SN.on


def _digest(path) -> tuple:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns


def test_snapshot_keeps_the_readiness_classes(on):
    root, path = T.world(on)
    out, _s, _g = SN.select_and_write(root, path)
    rd = SN.snap(path)["readiness"]
    assert rd["class"] == out["block"]["readiness"]["class"]
    assert rd["classes"] == out["block"]["readiness"]["classes"]
    assert "lines" not in rd


def test_stem_without_changes_stays_store_free_and_changes_counts_read_only(on):
    root, path = T.world(on)
    SN.select_and_write(root, path)
    plain = SN.cli("related", "--store", path, "--stem", SN.STEM)
    assert plain["ok"] and "changed" not in plain
    before = _digest(path)
    out = SN.cli("related", "--store", path, "--stem", SN.STEM, "--changes")
    assert out["ok"] and out["changed"] == 0
    assert _digest(path) == before                      # read-only: the store file did not change
    # a file the block quotes gets a new revision after the build
    doc = SN.snap(path)
    uri = next(q["uri"] for i in doc["items"] for q in i["quotes"] if not q["uri"].startswith("/"))
    with open(os.path.join(str(root), uri), "a", encoding="utf-8") as f:
        f.write("\nA new line written after the preparation.\n")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    out = SN.cli("related", "--store", path, "--stem", SN.STEM, "--changes")
    n = sum(1 for i in SN.snap(path)["items"] if any(q["uri"] == uri for q in i["quotes"]))
    assert n >= 1 and out["changed"] == n


def test_changes_without_a_store_is_none(on, tmp_path):
    assert REL.changed_items({"items": [], "sources": []}, str(tmp_path / "none.sqlite")) is None


def test_preview_gives_the_readiness_as_data(on):
    root, path = T.world(on)
    import json
    rq = Path(str(root)) / "req.json"
    rq.write_text(json.dumps(T.req_of(root, "codex", path, features={"evidence_store": True})), encoding="utf-8")
    out = SN.cli("related", "--preview", "--json", "--request-json", "@" + str(rq), "--store", path)
    info = out["readiness_info"]
    assert out["ok"] and info["class"] == out["readiness"] and "classes" in info and "lines" not in info
    assert isinstance(info["scope_stale"], bool)
