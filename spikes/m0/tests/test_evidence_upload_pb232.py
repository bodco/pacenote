"""PB-122 graph-T10 (PB-56 section 9 and test 11.6, SX3 5.5): the ingest client of the local evidence store.

Failing first: `evidence/upload.py` does not exist on the base, so a local store with a changed file cannot be exported;
after it, the revision whose object hash differs on the server is rejected for that revision and queued for
re-extraction, and the rest of the project goes through. The server is a fake that follows the contract of PB-56
section 3 (the real ingest route is proven on staging only). Invented data only (Mike, Emily; Acme)."""
import json
import os
import re
import time
from pathlib import Path

import pytest

from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import store as S

OLD = time.time() - 30 * 86400
A = "2026-11-05-1000-acme-weekly"
B = "2026-11-06-1000-acme-weekly"
FA = "live/2026-11-05-acme-weekly"
FB = "live/2026-11-06-acme-weekly"
ME_ID = "mike-id"                      # the raw user id; the module writes u:<id> itself


def up():
    from livetips_m0.evidence import upload as UP
    return UP


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def put(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (OLD, OLD))
    return p


def call(root, folder, stem, word, day):
    put(root, "{}/{}.md".format(folder, stem),
        "# Live transcript\n\n- Start: {} 10:00:00\n\n[10:00:10] Mike (en): the codename is {}.\n"
        "[10:00:20] Emily (en): we adopt the {} plan.\n".format(day, word, word))


def make(root, tmp_path):
    call(root, FA, A, "Bluebird", "2026-11-05")
    call(root, FB, B, "Kestrel", "2026-11-06")
    st = S.Store.open(path=str(tmp_path / "e.sqlite"), uid="p-up", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    with st.conn:                       # speakers as the voice library would have named them (local keys, never exported)
        st.conn.execute("UPDATE snippet SET speaker='me' WHERE text LIKE '%Kestrel%'")
        st.conn.execute("UPDATE snippet SET speaker='person:emily' WHERE text LIKE '%Bluebird%'")
    for word, stem in (("Bluebird", A), ("Kestrel", B)):
        rid = st.one("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.call_key=? AND"
                     " s.kind='transcript' AND rv.superseded_at IS NULL", (stem,))[0]
        S.apply_extraction(st, rid, {
            "entities": [{"ref": "n1", "type": "system", "name": word, "quote": word},
                         {"ref": "n2", "type": "topic", "name": word + " plan", "quote": "the {} plan".format(word)}],
            "claims": [{"subject": "n1", "predicate": "status", "value": "adopted", "modality": "statement",
                        "quote": "we adopt the {} plan".format(word), "confidence": 0.9}],
            "relations": [{"from": "n1", "to": "n2", "rel": "mentions", "modality": "statement",
                           "quote": "we adopt the {} plan".format(word), "confidence": 0.9}]})
        with st.conn:
            st.conn.execute("UPDATE revision SET extractor='g2-s3:abcdef0123' WHERE id=?", (rid,))
    return st


def uris(st):
    return {r["call_key"]: r["uri"] for r in st.q("SELECT call_key, uri FROM source WHERE kind='transcript'")}


def ctx_for(st, **kw):
    u = uris(st)
    objects = {u[A]: {"object_id": "o-a", "rev": 1, "call_id": "call-a"},
               u[B]: {"object_id": "o-b", "rev": 1, "call_id": "call-b"}}
    return up().Ctx(project_id="prj-1", uploader_id=ME_ID, objects=objects, roster={"mike": ME_ID}, **kw)


class FakeServer:
    """What the contract says about a batch, kept small: the object hash per object, a quote check against the text it
    holds, counts per class. It records every payload so a test can read what left the Mac."""

    def __init__(self, hashes, texts=None):
        self.hashes, self.texts, self.seen, self.state_calls = hashes, texts or {}, [], []

    def __call__(self, path, payload):
        if path == "graph/state":
            self.state_calls.append(payload)
            return {"status": "accepted"}
        self.seen.append(payload)
        obj = payload["object"]
        if self.hashes.get(obj["object_id"]) != obj["content_hash"]:
            return {"status": "rejected", "reason": "content_hash"}
        return {"status": "accepted", "counts": {
            "snippets": {"accepted": len(payload["snippets"]), "rejected": 0},
            "entities": {"accepted": len(payload["entities"]), "rejected": 0},
            "claims": {"accepted": len(payload["claims"]), "rejected": 0},
            "edges": {"accepted": len(payload["edges"]), "rejected": 0}}}


def local_hashes(st):
    u = uris(st)
    h = {r["uri"]: r["content_hash"] for r in st.q(
        "SELECT s.uri, rv.content_hash FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.superseded_at IS NULL")}
    return {"o-a": "sha256:" + h[u[A]], "o-b": "sha256:" + h[u[B]]}


def test_a_changed_file_is_rejected_for_that_revision_and_queued_for_reextraction(env, tmp_path):
    """The failing-first test of the row (test 11.6, 'a changed file rejected by content_hash')."""
    st = make(env, tmp_path)
    hashes = local_hashes(st)
    hashes["o-a"] = "sha256:" + "0" * 64                    # the file changed after the local extraction
    srv = FakeServer(hashes)
    rep = up().migrate(st, ctx_for(st), srv)
    assert [r["call_key"] for r in rep["rejects"]] == [A] and rep["rejects"][0]["reason"] == "content_hash"
    assert rep["verified"] is True and rep["delete_local"] is False      # PB-56 9.7: counts match minus the listed rejects
    pending = {r[0] for r in st.q("SELECT s.call_key FROM revision rv JOIN source s ON s.id=rv.source_id"
                                   " WHERE rv.extract_state='pending' AND rv.superseded_at IS NULL AND s.kind='transcript'")}
    assert pending == {A}                                     # queued, the other call stays done
    assert st.meta_json("graph_upload")["requeued"] == [A]
    assert {p["object"]["object_id"] for p in srv.seen} == {"o-a", "o-b"}


def test_a_clean_store_verifies_and_counts_match_the_manifest(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    rep = up().migrate(st, ctx_for(st), srv)
    assert rep["verified"] is True and rep["rejects"] == [] and rep["mismatches"] == []
    m = rep["manifest"]["totals"]
    assert m["claims"] == 2 and m["edges"] == 2 and m["entities"] == 4 and m["snippets"] >= 2
    assert rep["accepted"] == m
    # the local store is only reported, never touched
    assert st.one("SELECT count(*) FROM claim")[0] == 2
    assert rep["delete_local"] is True


def test_excluded_hidden_and_revoked_sources_never_leave_the_mac(env, tmp_path):
    st = make(env, tmp_path)
    with st.conn:
        st.conn.execute("UPDATE source SET state='excluded', state_reason='hidden call' WHERE call_key=? AND kind='transcript'", (A,))
    srv = FakeServer(local_hashes(st))
    rep = up().migrate(st, ctx_for(st), srv)
    assert {p["object"]["object_id"] for p in srv.seen} == {"o-b"}
    assert "Bluebird" not in json.dumps(srv.seen)
    assert rep["excluded"] == {"excluded": 1} and rep["verified"] is True


def test_a_hide_still_in_the_request_log_is_applied_before_the_export(env, tmp_path):
    st = make(env, tmp_path)
    st.append_request("hidden_calls", {"hidden_calls": [A]}, "req-1")          # not yet in source.state
    srv = FakeServer(local_hashes(st))
    up().migrate(st, ctx_for(st), srv)
    assert "Bluebird" not in json.dumps(srv.seen)


def test_a_project_lock_held_elsewhere_returns_busy(env, tmp_path):
    st = make(env, tmp_path)
    lk = st.project_lock(1.0)
    try:
        rep = up().migrate(st, ctx_for(st), FakeServer(local_hashes(st)), lock_wait=0.0)
    finally:
        lk.close()
    assert rep["status"] == "busy" and not rep.get("manifest")


def test_payloads_hold_no_vector_no_visibility_and_no_local_names(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    up().migrate(st, ctx_for(st), srv)
    text = json.dumps(srv.seen)
    for p in srv.seen:
        assert not {"vis_class", "visibility", "private", "state", "vec"} & set(p)
        for s in p["snippets"]:
            assert "vec" not in s and not (s.get("speaker") or "").startswith(("me", "person:"))
    assert '"u:{}"'.format(ME_ID) in text                       # `me` became the uploader's u: key
    assert '"me"' not in text and "person:" not in text
    assert '"p:' in text                                            # Emily is not a member: a p: key


def test_ids_and_payloads_are_deterministic_so_a_rerun_resends_the_same_bytes(env, tmp_path):
    st = make(env, tmp_path)
    s1, s2 = FakeServer(local_hashes(st)), FakeServer(local_hashes(st))
    up().migrate(st, ctx_for(st), s1)
    up().migrate(st, ctx_for(st), s2)
    assert json.dumps(s1.seen, sort_keys=True) == json.dumps(s2.seen, sort_keys=True)
    assert len({p["ingest_id"] for p in s1.seen}) == len(s1.seen)


def test_a_large_run_is_split_in_parts_that_each_carry_their_snippets(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    rep = up().migrate(st, ctx_for(st, max_items=3), srv)
    by_run = {}
    for p in srv.seen:
        by_run.setdefault(p["run_id"], []).append(p)
    assert any(len(v) > 1 for v in by_run.values())
    for parts in by_run.values():
        assert sorted(p["part"] for p in parts) == list(range(1, len(parts) + 1))
        assert {(p["parts"], p["extractor_id"], json.dumps(p["object"], sort_keys=True)) for p in parts}.__len__() == 1
        for p in parts:
            refs = {s["ref"] for s in p["snippets"]}
            cited = {e["snippet"] for c in p["claims"] + p["edges"] for e in c["evidence"]}
            cited |= {n["snippet"] for e in p["entities"] for n in e["names"]}
            assert cited <= refs
    assert rep["verified"] is True


def test_a_source_with_no_object_is_listed_not_sent(env, tmp_path):
    st = make(env, tmp_path)
    c = ctx_for(st)
    c.objects.pop(uris(st)[B])
    srv = FakeServer(local_hashes(st))
    rep = up().migrate(st, c, srv)
    assert [u["call_key"] for u in rep["unmapped"]] == [B]
    assert {p["object"]["object_id"] for p in srv.seen} == {"o-a"}


def test_a_server_hash_given_in_the_map_predicts_the_reject_in_the_dry_run(env, tmp_path):
    st = make(env, tmp_path)
    c = ctx_for(st)
    c.objects[uris(st)[A]]["content_hash"] = "sha256:" + "1" * 64
    plan = up().plan(st, c)
    assert [r["call_key"] for r in plan["rejects"]] == [A]
    assert all(b["object"]["object_id"] != "o-a" for b in plan["batches"])
    assert st.one("SELECT count(*) FROM revision WHERE extract_state='pending'")[0] == 0     # a plan changes nothing


def test_state_sync_sends_the_mac_signals_and_hands_hide_and_delete_to_the_app(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    c = ctx_for(st)
    assert up().sync_states(st, c, srv)["sent"] == 0
    with st.conn:
        st.conn.execute("UPDATE source SET state='excluded', state_reason='hidden call' WHERE call_key=? AND kind='transcript'", (A,))
    r = up().sync_states(st, c, srv)                                  # hide is server state: not a graph/state call
    assert srv.state_calls == [] and r["via_app"] == [{"object_id": "o-a", "state": "hidden"}] and r["sent"] == 0
    handed = []
    r = up().sync_states(st, c, srv, send_app=lambda ch: handed.append(ch) or True)
    assert handed == [[{"object_id": "o-a", "state": "hidden"}]] and r["sent"] == 1
    assert up().sync_states(st, c, srv, send_app=lambda ch: handed.append(ch) or True)["sent"] == 0   # nothing new
    with st.conn:
        st.conn.execute("UPDATE source SET state='revoked', state_reason='no longer shared' WHERE call_key=? AND kind='transcript'", (A,))
        st.conn.execute("UPDATE source SET state='forgotten' WHERE call_key=? AND kind='transcript'", (B,))
    r = up().sync_states(st, c, srv, send_app=lambda ch: handed.append(ch) or True)
    assert srv.state_calls[-1]["changes"] == [{"object_id": "o-a", "state": "revoked"}]      # only the Mac's signal
    assert handed[-1] == [{"object_id": "o-b", "state": "deleted"}] and r["sent"] == 2
    with st.conn:
        st.conn.execute("UPDATE source SET state='active', state_reason=NULL WHERE call_key=? AND kind='transcript'", (A,))
    up().sync_states(st, c, srv)
    assert srv.state_calls[-1]["changes"] == [{"object_id": "o-a", "state": "active"}]


def test_a_failed_send_is_kept_for_the_next_event(env, tmp_path):
    st = make(env, tmp_path)
    c = ctx_for(st)
    with st.conn:
        st.conn.execute("UPDATE source SET state='revoked' WHERE call_key=? AND kind='transcript'", (A,))

    def down(path, payload):
        raise ConnectionError("offline")
    r = up().sync_states(st, c, down)
    assert r["sent"] == 0 and r["failed"] == 1
    ok = FakeServer({})
    assert up().sync_states(st, c, ok)["sent"] == 1


def test_delta_after_extraction_sends_only_new_accepted_work(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    d1 = up().delta(st, ctx_for(st), srv)
    assert d1["sent_runs"] == 2
    n = len(srv.seen)
    d2 = up().delta(st, ctx_for(st), srv)
    assert d2["sent_runs"] == 0 and len(srv.seen) == n


def test_the_cli_command_dry_run_writes_files_and_verifies_responses(env, tmp_path, capsys):
    st = make(env, tmp_path)
    c = ctx_for(st)
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"project_id": "prj-1", "uploader_id": ME_ID, "roster": {"mike": ME_ID},
                              "objects": c.objects}), encoding="utf-8")
    out = tmp_path / "out"
    base = ["export-batch", "--store", str(tmp_path / "e.sqlite"), "--project-uid", "p-up", "--root", str(env),
            "--object-map", "@" + str(mp), "--out", str(out)]
    st.close()
    assert CLI.main(base + ["--dry-run"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True and dry["manifest"]["totals"]["claims"] == 2 and not out.exists()
    assert CLI.main(base) == 0
    wrote = json.loads(capsys.readouterr().out)
    files = sorted(out.glob("batch-*.json"))
    assert files and (out / "manifest.json").exists() and len(files) == len(wrote["batches"])
    # the app sends them and writes the answers; the same command verifies
    st2 = S.Store.open(path=str(tmp_path / "e.sqlite"))
    srv = FakeServer(local_hashes(st2))
    st2.close()
    answers = {json.loads(f.read_text(encoding="utf-8"))["ingest_id"]: srv("graph/ingest", json.loads(f.read_text(encoding="utf-8"))) for f in files}
    rp = tmp_path / "answers.json"
    rp.write_text(json.dumps(answers), encoding="utf-8")
    assert CLI.main(base + ["--responses", "@" + str(rp)]) == 0
    ver = json.loads(capsys.readouterr().out)
    assert ver["verified"] is True and ver["delete_local"] is True
    # a rejected answer through the same path: the app's only way to report it today
    bad = {k: {"status": "rejected", "reason": "content_hash"} for k in list(answers)[:1]}
    bad.update({k: v for k, v in answers.items() if k not in bad})
    rp.write_text(json.dumps(bad), encoding="utf-8")
    assert CLI.main(base + ["--responses", "@" + str(rp)]) == 0
    ver = json.loads(capsys.readouterr().out)
    assert len(ver["rejects"]) == 1 and ver["delete_local"] is False and len(ver["requeued"]) == 1
    chk = S.Store.open(path=str(tmp_path / "e.sqlite"))
    assert chk.one("SELECT count(*) FROM revision WHERE extract_state='pending'")[0] == 1
    chk.close()


class Answer(FakeServer):
    """A server that answers one fixed reason for one object, accepts the rest."""

    def __init__(self, hashes, bad_object, reason, status="rejected"):
        super().__init__(hashes)
        self.bad, self.reason, self.status = bad_object, reason, status

    def __call__(self, path, payload):
        if path == "graph/ingest" and payload["object"]["object_id"] == self.bad:
            self.seen.append(payload)
            return {"status": self.status, "reason": self.reason}
        return super().__call__(path, payload)


def test_only_a_changed_file_requeues_other_rejects_are_listed_and_a_425_stays_pending(env, tmp_path):
    st = make(env, tmp_path)
    rep = up().migrate(st, ctx_for(st), Answer(local_hashes(st), "o-a", "rules_too_old"))
    assert [r["reason"] for r in rep["rejects"]] == ["rules_too_old"] and rep["delete_local"] is False
    assert st.one("SELECT count(*) FROM revision WHERE extract_state='pending'")[0] == 0          # no AI re-read for it
    rep = up().migrate(st, ctx_for(st), Answer(local_hashes(st), "o-a", "objects_not_confirmed", status="rejected"))
    assert rep["rejects"] == [] and len(rep["pending"]) == 1 and rep["verified"] is False and rep["delete_local"] is False
    assert st.one("SELECT count(*) FROM revision WHERE extract_state='pending'")[0] == 0


def test_a_predicted_reject_and_a_server_reject_end_the_same_way(env, tmp_path):
    st = make(env, tmp_path)
    c = ctx_for(st)
    c.objects[uris(st)[A]]["content_hash"] = "sha256:" + "1" * 64
    srv = FakeServer(local_hashes(st))
    rep = up().migrate(st, c, srv)
    assert [r["call_key"] for r in rep["rejects"]] == [A] and rep["rejects"][0]["predicted"] is True
    assert rep["verified"] is True and rep["delete_local"] is False
    assert {p["object"]["object_id"] for p in srv.seen} == {"o-b"}
    assert st.meta_json("graph_upload")["requeued"] == [A]


def test_local_pm_edits_hold_the_local_store_back(env, tmp_path):
    st = make(env, tmp_path)
    with st.conn:
        st.conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES ('entity','e-x','name','X',?, 'app')",
                        (S.now_utc(),))
        st.conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES ('entity','e-y','name','Y',?, 'register')",
                        (S.now_utc(),))
    rep = up().migrate(st, ctx_for(st), FakeServer(local_hashes(st)))
    assert rep["verified"] is True and rep["overrides_local"] == 1 and rep["delete_local"] is False


def test_delta_does_not_resend_a_run_rejected_for_its_hash(env, tmp_path):
    st = make(env, tmp_path)
    hashes = local_hashes(st)
    hashes["o-a"] = "sha256:" + "0" * 64
    srv = FakeServer(hashes)
    up().delta(st, ctx_for(st), srv)
    n = len(srv.seen)
    d = up().delta(st, ctx_for(st), srv)
    assert d["sent_runs"] == 0 and len(srv.seen) == n


def test_keys_are_translated_and_no_local_id_form_passes_through(env, tmp_path):
    c = up().Ctx(project_id="prj-1", uploader_id="mike-id", roster={"emily": "emily-id"}, id_map={"d-abc": "d:77"})
    assert up().person_key("me", c) == "u:mike-id" and up().person_key("person:emily", c) == "u:emily-id"
    assert re.fullmatch(r"p:[0-9a-f]{10}", up().person_key("person:acme-contact", c))
    assert up().entity_key("d-abc", c) == "d:77" and up().entity_key("c-zzz", c) == "x:mike-id:c-zzz"
    assert up().entity_key("e-0123456789", c) == "e-0123456789" and up().entity_key("client:acme", c) == "client:acme"
    assert up().entity_key("notion:0123", c) == "x:mike-id:notion:0123"          # an unknown local form never leaves as is


def test_an_entity_name_travels_as_written_not_folded(env, tmp_path):
    st = make(env, tmp_path)
    srv = FakeServer(local_hashes(st))
    up().migrate(st, ctx_for(st), srv)
    names = {n["text"] for p in srv.seen for e in p["entities"] for n in e["names"]}
    assert "Bluebird" in names and "bluebird" not in names
