"""PB-285 (SX3 F5): the app uploads the graph to the server and runs the 90-day backfill under the cost ceiling.

One test per acceptance criterion, against the in-memory server of the object tests extended with the graph routes of the
server (`graph/ingest`, `graph/override`, `graph/edits`, read in `team/server-next`; the real server is proven on staging only):

1. after each call the worker uploads the call's graph (nodes, edges, overrides) through the SX3 ops, not only through the CLI;
2. the M1 -> M2 migration moves the local graph and checks the counts on the server before the flip (a mismatch, a missing
   override read-back or a part the server refused to count holds the flip; a call whose object is not confirmed yet waits);
3. the 90-day backfill runs once per project after the migration, under the daily allowance, resumable, with progress;
4. G0 on the gold v3 set: the graph the uploader exports is what the G0 server variant is made of, and no column drops.

Invented data only (Mike, Emily; Acme)."""
import datetime as dt
import importlib.util
import io
import json
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fake_objects_server import TOKEN, FakeHTTP, FakeObjectsServer, _problem  # noqa: E402
from test_evidence_extract_pb52_s3 import FakeTransport, env, ingest, open_store, put  # noqa: E402,F401  (env: fixture)
from test_sx3_worker_int import (CALL, CALL_ID, KEY_B64, PID, STEM, SYNC, TRANSCRIPT, make_project,  # noqa: E402
                                 write)

from livetips_m0.evidence import extract as X  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.evidence import upload as UP  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402
from livetips_m0.sx3 import api as A  # noqa: E402
from livetips_m0.sx3 import graph as GR  # noqa: E402
from livetips_m0.sx3.worker import Worker  # noqa: E402

ORG = str(uuid.UUID(int=0x0A9))
UID = "p-1"
G0 = HERE.parent / "bench" / "g0"


# ---------------------------------------------------------------- the server: objects + the graph routes of graph_ingest / graph_admin

class GraphFake(FakeObjectsServer):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.ingests, self.overrides, self.seen = [], [], {}
        self.hashes = {}               # rel_path -> the content hash the server computes from the object it holds
        self.not_confirmed = 0         # the next N ingests answer 425 graph_objects_not_confirmed
        self.extra_claims = 0          # the server counts more claims than the batch held (a mismatch)
        self.hide_edits = False        # graph/edits does not show what was written (the read-back fails)
        self.org = ORG

    def _int_routes(self, method, path, query, payload):
        if path.startswith("/v1/graph/"):
            assert query.get("org_id") == [self.org], "every graph route takes org_id"
            return self._graph(method, path, query, payload)
        return super()._int_routes(method, path, query, payload)

    def _graph(self, method, path, query, payload):
        if method == "POST" and path == "/v1/graph/ingest":
            o = self.objects.get(payload["object"]["object_id"])
            if o is None or o["owner_id"] != self.me_id:
                return _problem(404, "not_found", "not_found")
            if self.not_confirmed or o["state"] != "confirmed":
                self.not_confirmed = max(0, self.not_confirmed - 1)
                return _problem(425, "graph_objects_not_confirmed", "graph_objects_not_confirmed")
            want = self.hashes.get(o["rel_path"])
            if want and want != payload["object"]["content_hash"]:
                return _problem(409, "graph_content_changed", "graph_content_changed")
            replayed = payload["ingest_id"] in self.seen
            if not replayed:
                self.ingests.append(payload)
                self.seen[payload["ingest_id"]] = True
            acc = {c: len(payload[c]) for c in ("snippets", "entities", "claims", "edges")}
            acc["claims"] += self.extra_claims
            return A.Response(200, {}, json.dumps({
                "ingest_id": payload["ingest_id"], "run_id": payload["run_id"], "part": payload["part"],
                "parts": payload["parts"], "run_state": "active", "activated": True, "replayed": replayed,
                "accepted": dict(acc, names=0, evidence=0), "rejected": {}}).encode())
        if method == "POST" and path == "/v1/graph/override":
            if not self.ingests:                                    # no graph run holds the target yet (graph_admin: 404)
                return _problem(404, "not_found", "graph_target_not_found")
            self.overrides.append(payload)
            return A.Response(200, {}, json.dumps({"ok": True}).encode())
        if method == "GET" and path == "/v1/graph/edits":
            rows = [] if self.hide_edits else [dict(o, by_me=True, scope="personal", seq=n) for n, o in
                                               enumerate(self.overrides, 1)]
            return A.Response(200, {}, json.dumps({"project_id": PID, "overrides": rows, "merges": [],
                                                   "groups": []}).encode())
        return _problem(404, "not_found", "no_route")


class Rig:
    """The server on loopback, a worker in this process, a project folder and its local evidence store."""

    def __init__(self, tmp_path, root):
        self.http = FakeHTTP(GraphFake(strict_calls=True))
        self.fake = self.http.fake
        self.fake.add_call(PID, CALL_ID)
        self.support = tmp_path / "support"
        self.support.mkdir(exist_ok=True)
        self.root = root
        self.out = io.StringIO()
        self.w = Worker(io.StringIO(), self.out, str(self.support))
        self.token = TOKEN
        real_emit = self.w.emit

        def emit(event, **f):
            real_emit(event, **f)
            if event == "mode":                                   # the app's ack (D4)
                with self.w._ack_cond:
                    self.w._acks[f["project"]] = {"op": "mode_ack", "project": f["project"], "mode": f["mode"], "ok": True}
                    self.w._ack_cond.notify_all()
            if event == "need_token":
                self.w._set_token(self.fake.token)
        self.w.emit = emit
        assert self.w.hello({"op": "hello", "v": 1, "api": self.http.base, "token": TOKEN, "dedup_key": KEY_B64,
                             "retry": {"attempts": 1, "base_delay": 0, "poll_attempts": 2, "poll_delay": 0},
                             "verify_poll_s": 0.05, "verify_wait_s": 5, "ack_timeout_s": 5, "token_timeout_s": 5})
        self.st = None

    def events(self, name=None):
        evs = [json.loads(x) for x in self.out.getvalue().splitlines() if x.strip()]
        return [e for e in evs if name is None or e["event"] == name]

    def op(self, name, **kw):
        base = {"op": name, "id": "{}-{}".format(name, len(self.out.getvalue())), "project": PID, "root": str(self.root),
                "org_id": ORG, "uid": UID}
        self.w.run_op(dict(base, **kw))

    def host(self):
        return self.w.session.project(PID, self.root, graph_org=ORG, graph_uid=UID)

    def close(self):
        if self.st is not None:
            self.st.close()
        self.http.close()


def call_text(day, word):
    return ("# Live transcript\n\n- Start: {} 10:00:00\n\n[10:00:10] Mike (en): the codename is {}.\n"
            "[10:00:20] Emily (en): we adopt the {} plan.\n".format(day, word, word))


def extract_all(st, only=None):
    """What the evidence worker leaves after a pass: every pending transcript revision read (an entity, a claim, an edge)."""
    for rv in st.q("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.kind='transcript'"
                   " AND rv.superseded_at IS NULL AND rv.extract_state<>'done' ORDER BY rv.id"):
        line = st.one("SELECT text FROM snippet WHERE revision_id=? AND text LIKE '%codename is %'", (rv["id"],))
        word = only or line[0].split("codename is ")[1].split()[0].rstrip(".")
        S.apply_extraction(st, rv["id"], {
            "entities": [{"ref": "n1", "type": "system", "name": word, "quote": word},
                         {"ref": "n2", "type": "topic", "name": word + " plan", "quote": "the {} plan".format(word)}],
            "claims": [{"subject": "n1", "predicate": "status", "value": "adopted", "modality": "statement",
                        "quote": "we adopt the {} plan".format(word), "confidence": 0.9}],
            "relations": [{"from": "n1", "to": "n2", "rel": "mentions", "modality": "statement",
                           "quote": "we adopt the {} plan".format(word), "confidence": 0.9}]})
        with st.conn:
            st.conn.execute("UPDATE revision SET extractor='g2-s3:abcdef0123' WHERE id=?", (rv["id"],))


def hashes_of(st):
    return {r["uri"]: "sha256:" + r["content_hash"] for r in st.q(
        "SELECT s.uri, rv.content_hash FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.superseded_at IS NULL"
        " AND s.kind='transcript'")}


@pytest.fixture
def rig(tmp_path, env):
    root = tmp_path / "Orbit"
    r = Rig(tmp_path, root)
    make_project(root)
    write(root, {TRANSCRIPT: call_text("2026-11-05", "Bluebird").encode()})
    r.st = open_store(root, UID)
    ingest(r.st, root)
    extract_all(r.st)
    with r.st.conn:                                              # a PM edit that lives only in the local store
        r.st.conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES"
                          " ('entity', ?, 'rename', 'Bluebird Core', '2026-11-06T09:00:00Z', 'app')",
                          (r.st.one("SELECT id FROM entity WHERE name='Bluebird'")[0],))
    r.fake.hashes = {TRANSCRIPT: hashes_of(r.st)[TRANSCRIPT]}
    yield r
    r.close()


def last_state(rig):
    return [e for e in rig.events("state") if e.get("state") in ("done", "failed")][-1]


def migrate(rig, target="m2"):
    rig.op("start", slug="orbit", target=target, dry_run=False,
           exclusions=["logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"])
    return last_state(rig)


# ---------------------------------------------------------------- 1. the call's graph goes up through the worker

def test_graph_upload_op_sends_nodes_edges_and_overrides_and_only_what_is_new(rig):
    migrate_first = migrate(rig)                                   # puts the call's transcript on the server
    assert migrate_first["state"] == "done"
    sent = len(rig.fake.ingests)
    rig.op("graph_upload")
    ev = rig.events("graph")[-1]
    assert ev["phase"] == "upload" and ev["verified"] is True and ev["pending"] == 0 and ev["mismatched"] == 0
    assert len(rig.fake.ingests) == sent                           # the migration sent the run; a run already accepted is not sent again
    batch = rig.fake.ingests[0]
    assert batch["claims"] and batch["edges"] and batch["entities"] and batch["snippets"]
    assert [o["field"] for o in rig.fake.overrides] == ["rename"] and rig.fake.overrides[0]["value"] == "Bluebird Core"
    assert rig.fake.overrides[0]["scope"] == "personal" and rig.fake.overrides[0]["project_id"] == PID
    # a second call is read, uploaded as a file, and its graph follows: only the new run goes up
    d2 = "live/2026-11-12-weekly"
    write(rig.root, {d2 + "/2026-11-12-1000-weekly.md": call_text("2026-11-12", "Kestrel").encode()})
    ingest(rig.st, rig.root)
    extract_all(rig.st)
    o = str(uuid.UUID(int=0x5E0001))
    rig.fake.seed_confirmed(o, b"x" * 60, bytes(range(32)), PID, kind="transcript", rel_path=d2 + "/2026-11-12-1000-weekly.md",
                            call_id=CALL_ID)
    rig.fake.hashes[d2 + "/2026-11-12-1000-weekly.md"] = hashes_of(rig.st)[d2 + "/2026-11-12-1000-weekly.md"]
    rig.op("graph_upload")
    assert len(rig.fake.ingests) == sent + 1
    assert rig.fake.ingests[-1]["object"]["object_id"] == o
    assert len(rig.fake.overrides) == 1                            # the override is not sent twice


def test_graph_follows_the_files_of_a_call_after_upload_pending(rig):
    migrate(rig)
    before = len(rig.events("graph"))
    ph = rig.host()
    rig.w._graph_after({"id": "u1"}, ph)                           # what op_upload_pending runs once a file is confirmed
    assert len(rig.events("graph")) == before + 1 and rig.events("graph")[-1]["verified"] is True
    # no graph settings and no store: nothing happens and nothing fails
    rig.w._graph_after({"id": "u2"}, rig.w.session.project(str(uuid.UUID(int=0x5E0002)), rig.root))
    assert len(rig.events("graph")) == before + 1


def test_a_401_asks_for_a_token_and_the_graph_op_runs_again(rig):
    migrate(rig)
    rig.fake.token = "fresh-token-0001"
    rig.op("graph_upload")
    assert rig.events("need_token") and rig.events("graph")[-1]["verified"] is True
    assert not rig.events("error")


# ---------------------------------------------------------------- 2. the migration moves the graph and checks the counts before the flip

def test_the_migration_moves_the_local_graph_and_flips_only_after_the_counts_match(rig):
    st = migrate(rig)
    assert st["state"] == "done" and st["mode"] == "m2"
    assert rig.fake.storage_modes[PID]["mode"] == "m2"
    assert rig.fake.ingests and rig.fake.overrides                 # the graph was on the server when the mode was set
    modes = [e for e in rig.events() if e["event"] in ("mode", "state")]
    first_mode = next(i for i, e in enumerate(modes) if e["event"] == "mode")
    assert rig.fake.ingests[0]["object"]["content_hash"] == rig.fake.hashes[TRANSCRIPT]
    assert first_mode > 0
    back = rig.host().graph().backfill_state()
    assert back == {}                                              # nothing ran yet: the backfill is queued after the move
    job = rig.w._jobs.get_nowait()
    assert job["op"] == "graph_backfill" and job["project"] == PID


def test_a_count_that_does_not_match_holds_the_flip(rig):
    rig.fake.extra_claims = 1
    st = migrate(rig)
    assert st["state"] == "failed" and st["reason"] == "graph_ingest_mismatch"
    assert PID not in rig.fake.storage_modes or rig.fake.storage_modes[PID]["mode"] == "m1"


def test_an_override_the_server_does_not_show_holds_the_flip(rig):
    rig.fake.hide_edits = True
    st = migrate(rig)
    assert st["state"] == "failed" and st["reason"] == "graph_ingest_mismatch"
    assert len(rig.fake.overrides) == 1                            # it was sent; the read-back is what failed


def test_a_call_whose_object_is_not_confirmed_yet_waits_and_the_flip_follows(rig):
    rig.fake.not_confirmed = 2
    st = migrate(rig)
    assert st["state"] == "done" and rig.fake.storage_modes[PID]["mode"] == "m2"
    assert len(rig.fake.ingests) >= 1


def test_a_changed_file_is_a_listed_reject_queued_for_reading_and_does_not_hold_the_flip(rig):
    rig.fake.hashes[TRANSCRIPT] = "sha256:" + "0" * 64
    st = migrate(rig)
    assert st["state"] == "done"
    assert not rig.fake.ingests
    pending = rig.st.q("SELECT count(*) FROM revision WHERE extract_state='pending' AND superseded_at IS NULL")[0][0]
    assert pending >= 1                                            # back in the queue for the backfill's reading


def test_review_override_404_after_changed_file(rig):
    """Fix round 1: the override of a run the server refused answers 404. It is `unplaced`, never read back, and does not
    hold the flip; a later pass that gets a run accepted sends it again."""
    rig.fake.hashes[TRANSCRIPT] = "sha256:" + "0" * 64
    orig = rig.fake._graph

    def g(method, path, query, payload):
        if method == "POST" and path == "/v1/graph/override":
            return _problem(404, "not_found", "graph_target_not_found")
        return orig(method, path, query, payload)
    rig.fake._graph = g
    st = migrate(rig)
    assert st["state"] == "done", st
    assert not rig.fake.overrides
    rig.fake._graph = orig
    # the file moves on, is read again and its new run is accepted: the PM's edit follows
    write(rig.root, {TRANSCRIPT: (call_text("2026-11-05", "Bluebird") + "[10:00:30] Mike (en): done.\n").encode()})
    ingest(rig.st, rig.root)
    extract_all(rig.st, only="Bluebird")
    rig.fake.hashes[TRANSCRIPT] = hashes_of(rig.st)[TRANSCRIPT]
    rig.op("graph_upload")
    ev = rig.events("graph")[-1]
    assert rig.fake.ingests and [o["field"] for o in rig.fake.overrides] == ["rename"]
    assert ev["overrides_sent"] == 1 and ev["overrides_unplaced"] == 0


def test_an_override_that_could_not_be_sent_now_waits_and_is_not_a_mismatch(rig):
    migrate_first = migrate(rig)
    assert migrate_first["state"] == "done"
    g = rig.host().graph()
    st = rig.st
    led = g._led(st)
    led["overrides_sent"] = []
    UP._save(st, led)                                              # as if the override never went up
    orig = rig.fake._graph

    def down(method, path, query, payload):
        if method == "POST" and path == "/v1/graph/override":
            return _problem(503, "unavailable", "unavailable")
        return orig(method, path, query, payload)
    rig.fake._graph = down
    assert g.counts_ok() == GR.WAIT


# ---------------------------------------------------------------- fix round 1: the backfill is queued until it is done

def drain_jobs(rig):
    out = []
    while not rig.w._jobs.empty():
        out.append(rig.w._jobs.get_nowait())
    rig.w._bf_queued.clear()
    return out


def upload_pass(rig, monkeypatch, confirmed=0):
    from livetips_m0.sx3 import host as H
    monkeypatch.setattr(H.ProjectHost, "upload_pending",
                        lambda self, ws: {"files": 0, "calls": 0, "confirmed": confirmed, "oldest": None})
    ws = rig.support / "workspace" / "orbit"
    ws.mkdir(parents=True, exist_ok=True)
    n = len(rig.events("pending"))
    rig.op("upload_pending", workspace=str(ws), root=None, org_id=None, uid=None)     # as the app sends it
    assert len(rig.events("pending")) == n + 1, rig.events()[-2:]     # the pass ran (no bad_op)


def test_a_backfill_that_never_started_is_queued_by_the_next_upload_pass(rig, monkeypatch):
    assert migrate(rig)["state"] == "done"
    drain_jobs(rig)                                                # the app closed before the queued backfill ran
    assert rig.host().graph().backfill_state() == {}
    upload_pass(rig, monkeypatch)                                  # nothing confirmed in this pass: still queued
    jobs = drain_jobs(rig)
    assert [j["op"] for j in jobs] == ["graph_backfill"] and jobs[0]["project"] == PID
    # a fresh worker (the app restarted) on the same support folder queues it too
    rig.w = Worker(io.StringIO(), rig.out, str(rig.support))
    assert rig.w.hello({"op": "hello", "v": 1, "api": rig.http.base, "token": rig.fake.token, "dedup_key": KEY_B64,
                        "retry": {"attempts": 1, "base_delay": 0, "poll_attempts": 2, "poll_delay": 0}})
    upload_pass(rig, monkeypatch, confirmed=1)
    jobs = drain_jobs(rig)
    assert [j["op"] for j in jobs] == ["graph_backfill"] and jobs[0]["root"] is None
    # the job has no folder and no graph settings: the host recalls them, the backfill reads with the store's root hint
    backfill_project(rig)
    ph = rig.w.session.project(jobs[0]["project"], jobs[0]["root"])
    assert ph.root is None and ph.graph() is not None
    tr = FakeTransport()
    res = ph.graph().backfill(settings=settings(), transport=tr)
    assert res["status"] == "done" and reads_of(tr) == {"Heron", "Osprey"}


def test_a_busy_store_leaves_no_state_and_the_backfill_is_queued_again(rig, monkeypatch):
    assert migrate(rig)["state"] == "done"
    drain_jobs(rig)
    g = rig.host().graph()
    with monkeypatch.context() as m:                               # another run holds the store
        m.setattr(S.Store, "worker_lock", lambda self, wait=0.0: None)
        assert g.backfill()["status"] == "busy"
    assert g.backfill_state() == {}
    upload_pass(rig, monkeypatch)
    assert [j["op"] for j in drain_jobs(rig)] == ["graph_backfill"]


def test_a_project_in_m1_never_gets_the_backfill(rig, monkeypatch):
    rig.host()                                                     # graph settings known, the project never moved
    upload_pass(rig, monkeypatch, confirmed=1)
    assert drain_jobs(rig) == []
    rig.w._queue_backfill(rig.host(), None)
    assert drain_jobs(rig) == []


def test_a_backfill_op_with_a_bad_project_does_not_stay_queued(rig):
    rig.w._bf_queued.add("bad id")
    rig.w.run_op({"op": "graph_backfill", "id": "bf-x", "project": "bad id"})
    assert "bad id" not in rig.w._bf_queued


def test_a_project_with_no_store_or_no_graph_settings_migrates_as_before(rig, tmp_path):
    other = str(uuid.UUID(int=0x5E0003))
    ph = rig.w.session.project(other, rig.root)
    assert ph.graph() is None and ph.graph_counts_match() is True
    g = GR.GraphSync(rig.w.session.project(other, rig.root, graph_org=ORG, graph_uid="no-such-store"), ORG, "no-such-store")
    assert g.counts_ok() is True


def test_org_and_uid_are_checked(rig):
    with pytest.raises(ValueError):
        rig.w.session.project(PID, rig.root, graph_org="not-a-uuid", graph_uid=UID)
    rig.op("graph_upload", org_id="not-a-uuid")
    assert rig.events("error")[-1]["code"] == "bad_op"


def seed_transcript(rig):
    rig.fake.seed_confirmed(str(uuid.uuid4()), b"x" * 60, bytes(range(32)), PID, kind="transcript", rel_path=TRANSCRIPT,
                            call_id=CALL_ID)


def test_graph_post_mapping_of_the_servers_answers(rig):
    seed_transcript(rig)
    g = rig.host().graph()
    batch = {"claims": [1, 2], "edges": [1], "entities": [1], "snippets": [1, 2, 3]}
    got = GR.adapt(batch, {"accepted": {"claims": 2, "edges": 1, "entities": 0, "snippets": 3}, "rejected": {"bad_key": 1}})
    assert got["counts"]["entities"] == {"accepted": 0, "rejected": 1} and got["counts"]["claims"] == {"accepted": 2, "rejected": 0}
    rig.fake.not_confirmed = 1
    pl = UP.plan(rig.st, g.ctx())
    assert g.send("graph/ingest", pl["batches"][0])["status"] == "pending"
    rig.fake.hashes[TRANSCRIPT] = "sha256:" + "1" * 64
    assert g.send("graph/ingest", pl["batches"][0]) == {"status": "rejected", "reason": "content_hash"}


# ---------------------------------------------------------------- 3. the 90-day backfill

def day_ago(n):
    return (dt.date.today() - dt.timedelta(days=n)).isoformat()


def backfill_project(rig):
    """Two own calls of the last 90 days that the local store has not read yet, one older call, one of a colleague."""
    rows = [(day_ago(3), "Heron", True), (day_ago(10), "Osprey", True), (day_ago(200), "Falcon", True),
            (day_ago(5), "Swift", False)]
    uris = {}
    for day, word, mine in rows:
        d = "live/{}-acme".format(day)
        rel = "{}/{}-1000-acme.md".format(d, day)
        write(rig.root, {rel: call_text(day, word).encode()})
        uris[word] = rel
        oid = str(uuid.uuid4())
        rig.fake.seed_confirmed(oid, b"x" * 60, bytes(range(32)), PID, kind="transcript", rel_path=rel, call_id=CALL_ID)
        if not mine:
            rig.fake.objects[oid]["owner_id"] = str(uuid.UUID(int=0xE111))
    ingest(rig.st, rig.root)
    rig.fake.hashes.update(hashes_of(rig.st))
    return uris


def settings(**kw):
    return dict({"route": "api", "poll_s": 0.05, "backoff0_s": 0}, **kw)


def run_backfill(rig, tr, **kw):
    seen = []
    res = rig.host().graph().backfill(progress=seen.append, settings=settings(), transport=tr, **kw)
    return res, seen


def reads_of(tr):
    return {w for r in tr.requests for w in ("Heron", "Osprey", "Falcon", "Swift") if w in r["user"]}


def test_the_backfill_reads_own_calls_of_the_last_90_days_uploads_them_and_runs_once(rig):
    uris = backfill_project(rig)
    tr = FakeTransport()
    res, seen = run_backfill(rig, tr)
    assert res["status"] == "done" and res["again"] is False
    assert reads_of(tr) == {"Heron", "Osprey"}                     # not the 200 days old call, not the colleague's
    assert res["calls_total"] == 2 and res["calls_done"] == 2
    assert [s["calls_done"] for s in seen][0] == 0 and seen[-1]["calls_done"] == 2    # progress for the screen
    sent_uris = {p["object"]["object_id"] for p in rig.fake.ingests}
    got = {o["rel_path"] for o in rig.fake.objects.values() if o["object_id"] in sent_uris}
    assert got == {uris["Heron"], uris["Osprey"]}                  # what was read went to the server
    n = len(tr.requests)
    again, _ = run_backfill(rig, tr)
    assert again["status"] == "done" and len(tr.requests) == n     # once per project
    assert rig.host().graph().backfill_state()["state"] == "done"


def test_the_backfill_stops_at_the_daily_allowance_and_goes_on_where_it_stopped(rig):
    backfill_project(rig)
    a = W.allowance(X.load_rules())
    p = W.ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:                      # today's allowance is spent elsewhere
        f.write(json.dumps({"at": W.today_local() + "T10:00:00+0000", "job": "evidence", "route": "api", "usd": a["usd"],
                            "project": "other"}) + "\n")
    tr = FakeTransport()
    res, _ = run_backfill(rig, tr)
    assert res["status"] == "waiting" and res["why"] == "ceiling" and res["again"] is True
    assert not tr.requests                                         # no request goes out over the ceiling
    st = rig.host().graph().backfill_state()
    assert st["state"] == "waiting" and st["wait_until"] > time.time()
    held, _ = run_backfill(rig, tr)                                # asked again the same hour: not tried
    assert held["status"] == "waiting" and not tr.requests
    p.write_text("", encoding="utf-8")                             # a new day
    g = rig.host().graph()
    state = g.backfill_state()
    state["wait_until"] = 0
    g._bf_save(state)
    res2, _ = run_backfill(rig, tr)
    assert res2["status"] == "done" and reads_of(tr) == {"Heron", "Osprey"}


def test_the_migration_queues_the_backfill_and_the_worker_runs_it_with_progress_events(rig):
    migrate(rig)
    job = rig.w._jobs.get_nowait()
    assert job["op"] == "graph_backfill" and job["id"].endswith(".graph")
    rig.w._bf_queued.discard(PID)
    backfill_project(rig)                                          # calls recorded after the move
    # the AI is off in this run (no route chosen): the op ends cleanly as waiting, with its progress and its answer
    rig.op("graph_backfill", id="bf-1", settings={"extract": False})
    ev = [e for e in rig.events("graph") if e.get("phase") == "backfill"][-1]
    assert ev["status"] == "waiting" and ev["why"] == "off" and ev["again"] is True and ev["calls_total"] == 2
    pr = [e for e in rig.events("graph_progress") if e["id"] == "bf-1"]
    assert pr and pr[0]["phase"] == "backfill" and pr[0]["calls_total"] == 2
    assert PID not in rig.w._bf_queued                             # the next op can queue it again


# ---------------------------------------------------------------- 4. G0 against the server graph, gold v3 included

@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("g0_run_sx3_pb285", G0 / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def g0(bench):
    sys.path.insert(0, str(G0))
    import g0_sx3
    return g0_sx3.run_stores(bench), g0_sx3


def test_g0_server_graph_does_not_drop_against_the_local_baseline_on_gold_v2_and_v3(g0, bench):
    result, sx3 = g0
    base = result["variants"]["sqlite"]
    assert result["gold_v3_sha256"] == sx3.sha256_of(sx3.GOLD3)    # the gold v3 set is part of the run
    assert result["team"]["rows"]["server"], "the team rows (gold v3) ran against the server graph"
    for name in ("server", "slice", "retrieval"):
        assert sx3.regressions(sx3.reference(base, name), result["variants"][name], sx3.MEASURED[name]) == [], name
    assert result["gate"]["pass"], result["gate"]
    assert [r["id"] for r in result["team"]["rows"]["server"] if r["status"] != "pass"] == []


def test_what_the_uploader_exports_is_what_the_server_variant_of_g0_is_made_of(rig):
    """The G0 server variant reads the local rows; the uploader must send every one of them (claims, edges, entities)."""
    seed_transcript(rig)
    ctx = GR.GraphSync(rig.host(), ORG, UID).ctx()
    pl = UP.plan(rig.st, ctx)
    tot = pl["manifest"]["totals"]
    local = {"claims": rig.st.one("SELECT count(*) FROM claim WHERE origin='llm'")[0],
             "edges": rig.st.one("SELECT count(*) FROM edge WHERE origin='llm'")[0],
             "snippets": rig.st.one("SELECT count(*) FROM snippet")[0]}
    assert tot["claims"] == local["claims"] > 0 and tot["edges"] == local["edges"] > 0 and tot["snippets"] >= 1
    assert not pl["unmapped"] and not pl["rejects"]
