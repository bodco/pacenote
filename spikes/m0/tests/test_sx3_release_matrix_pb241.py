"""PB-241 (SX3 release matrix, spec 8.5): the two rows of the matrix that had no app test of their own.

Synthetic data, an in-memory fake uploader, no network, no real call.

1. The default and a custom exclusion, end to end: the REAL inventory (`build_inventory(root, exclusions).upload`) feeds
   the REAL migration loop, and an excluded file never reaches the uploader, so it never reaches the bucket and the
   server's full-text index (spec 3.3: built from verified objects; the server half is PB-241-SRV). The graph is the
   other path (spec 5.5: the Mac extracts and uploads derived data): the evidence ingest walk must not list an excluded
   file either. It does today: see the strict xfail at the end (a product gap, reported and not fixed here).
2. A migrated recording older than the retention: the client decides nothing about retention. Spec 6 item 7: the
   retention clock of a migrated recording starts at the migration date, on the server. So the client uploads an old
   recording like any other and its init request carries no date that could start the clock at the recording date.
"""
import hashlib
import json
import os
import time
from types import SimpleNamespace

import pytest

from test_sx3_transfer_pb235 import PLAIN, Rig
from livetips_m0.evidence import ingest as EV
from livetips_m0.sx3 import exclusions as X
from livetips_m0.sx3 import inventory as I
from livetips_m0.sx3 import migrate as M

CALL = "live/2026-11-05-weekly-sync"


class Server:
    """Keeps every object it was given, by key, like the bucket."""

    def __init__(self):
        self.objects = {}
        self.items = []

    def __call__(self, item):
        self.items.append(item)
        data = item.data if item.data is not None else item.source.read_bytes()
        self.objects[item.key] = data
        return SimpleNamespace(state="confirmed", reason=None, object_id="o-" + hashlib.sha256(data).hexdigest()[:12])


def _write(root, rel, data=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _project(tmp_path):
    root = tmp_path / "Orbit"
    _write(root, CALL + "/2026-11-05-1430-weekly-sync.md", b"[00:00:01] Mike (en): hello\n")
    _write(root, "lessons.md", b"lessons")
    _write(root, "Budget/plan.csv", b"item,cost\n")
    # excluded by the default patterns of 1A.5
    _write(root, "logs/app.txt", b"a log folder")
    _write(root, "service/run.log", b"a log file")
    _write(root, "node_modules/pkg/index.js", b"module")
    _write(root, ".git/config", b"[core]")
    # excluded only by the person's own pattern
    _write(root, "Emily-private/diary.md", b"never leaves this Mac")
    _write(root, "Budget/presentments.csv", b"card data")
    return root


EXCLUDED_BY_DEFAULT = ("logs/app.txt", "service/run.log", "node_modules/pkg/index.js", ".git/config")
EXCLUDED_BY_CUSTOM = ("Emily-private/diary.md", "Budget/presentments.csv")
SENT = (CALL + "/2026-11-05-1430-weekly-sync.md", "lessons.md", "Budget/plan.csv")


def _run(tmp_path, root, exclusions):
    server = Server()
    man = M.MigrationManifest(tmp_path / "state" / "migration-p1.json", project_root=root)
    mig = M.Migration("p1", root, man, inventory=lambda r: I.build_inventory(r, exclusions).upload, uploader=server)
    return mig.run(), server, man


def test_the_default_and_a_custom_exclusion_never_reach_the_bucket(tmp_path):
    root = _project(tmp_path)
    ex = X.default_config(extra_patterns=("Emily-private/", "/Budget/presentments.csv"))
    res, server, man = _run(tmp_path, root, ex)
    assert res.status == "done"
    reached = {i.rel for i in server.items} | set(server.objects)
    for rel in EXCLUDED_BY_DEFAULT + EXCLUDED_BY_CUSTOM:
        assert rel not in reached, rel                                  # not offered to the uploader
        assert not any(rel in str(k) for k in server.objects), rel      # not in the bucket under any key
        assert rel not in json.dumps(man.entries()), rel                # not even listed as pending: it is not a file of the migration
    assert set(res.confirmed) == set(SENT)
    for rel in EXCLUDED_BY_DEFAULT + EXCLUDED_BY_CUSTOM:
        assert (root / rel).exists()                                    # and nothing was touched on the Mac


def test_without_the_custom_pattern_the_same_file_does_go(tmp_path):
    """The proof the test above is about the pattern, not about the fixture."""
    root = _project(tmp_path)
    res, server, _ = _run(tmp_path, root, X.default_config())
    assert "Emily-private/diary.md" in set(res.confirmed)
    assert "logs/app.txt" not in {i.rel for i in server.items}


def test_an_exclusion_added_after_the_first_run_keeps_a_new_file_off_the_second(tmp_path):
    root = _project(tmp_path)
    first, server1, _ = _run(tmp_path, root, X.default_config())
    assert "Emily-private/diary.md" in set(first.confirmed)                # no exclusion yet: it went
    _write(root, "Emily-private/later.md", b"added after the first run")
    ex = X.default_config(extra_patterns=("Emily-private/",))
    second, server2, _ = _run(tmp_path, root, ex)                          # same manifest folder, the exclusion is new
    assert second.status == "done"
    assert "Emily-private/later.md" not in {i.rel for i in server2.items}


def test_a_migrated_recording_older_than_the_retention_is_sent_like_any_other(tmp_path):
    root = tmp_path / "Orbit"
    rec = _write(root, "video/2026-05-01-0900-weekly-sync.recording.mp4", b"\x00" * 64)
    _write(root, "video/2026-05-01-0900-weekly-sync.recording.json", json.dumps({"call": "weekly-sync"}).encode())
    _write(root, CALL + "/2026-11-05-1430-weekly-sync.md", b"[00:00:01] Mike (en): hello\n")
    old = time.time() - 200 * 86400                                     # older than the 90 day default
    os.utime(rec, (old, old))
    res, server, _ = _run(tmp_path, root, X.default_config())
    assert res.status == "done"
    assert "video/2026-05-01-0900-weekly-sync.recording.mp4" in set(res.confirmed)
    sent = next(i for i in server.items if i.rel.endswith(".recording.mp4"))
    assert sent.kind == "recording"
    assert rec.exists() and rec.stat().st_mtime < time.time() - 150 * 86400      # the client changed nothing locally


# The init request of the contract (transfer.py `request`): exactly these keys. A new key, above all a date, must be
# added on purpose together with this test and the server's retention rule (spec 6 item 7).
INIT_KEYS = {"object_id", "project_id", "kind", "bytes", "chunk_log2", "hmac_plain", "stripped", "origin", "object_key",
             "call_id", "rel_path", "replaces"}


def test_the_init_request_of_an_old_recording_carries_no_date(tmp_path):
    rig = Rig(tmp_path)
    src = rig.source("2026-05-01-0900-weekly-sync.recording.mp4", PLAIN)
    old = time.time() - 200 * 86400
    os.utime(src, (old, old))
    sent = []
    real = rig.api.init
    rig.api.init = lambda req: sent.append(dict(req)) or real(req)
    spec = rig.spec(src)
    out = rig.tr.upload(type(spec)(**dict(spec.__dict__, kind="recording")))
    assert out.state == "confirmed", out
    assert sent and all(set(r) <= INIT_KEYS for r in sent), [sorted(set(r) - INIT_KEYS) for r in sent]
    assert sent[0]["kind"] == "recording"


@pytest.mark.xfail(strict=True, reason="PB-241 product gap: the evidence ingest walk applies no sync exclusion "
                   "(spikes/m0/livetips_m0/evidence/ingest.py:259 via sheet/sources.py:895), so an excluded file is "
                   "ingested into the local evidence index and can be used in retrieval and preparation on the Mac "
                   "(spec 1A.5). The graph upload does not send it (evidence/upload.py:266-269, no server object). "
                   "Remove this marker when the walk takes the exclusions.")
def test_the_evidence_ingest_walk_lists_no_file_the_exclusions_hide(tmp_path):
    root = tmp_path / "Orbit"
    for rel in ("Emily-private/diary.md", "logs/app.md", "docs/aws-logs/x.md", "Budget/plan.md"):
        _write(root, rel, b"Mike pays 5 dollars on Friday.\n")
    ex = X.default_config(extra_patterns=("Emily-private/", "aws-logs/"))
    walked = set(EV.walk(str(root)))
    hidden = {rel for rel in walked if ex.decide(rel, 30) is not None}
    assert not hidden, sorted(hidden)
