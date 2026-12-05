"""PB-6 T6 (test 14 of docs/specs/PB-6-delete-call-everywhere.md): a deleted call is purged from project memory.

`evidence forget --calls <stems>` keeps the list in meta `forgotten_calls`, moves every source of those calls to the
state `forgotten` and purges their text (revisions, snippets, claims, edges, the entities and aliases made from the
call, its register events, the extraction cache rows). A forgotten call never comes back: not by Put Back, not by a
rebuild, not by an unhide (apply_state). Invented data only (Mike, Emily; Acme)."""
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import search as SE
from livetips_m0.evidence import store as S

OLD = time.time() - 30 * 86400
GONE = "2026-11-05-1000-acme-weekly"
KEPT = "2026-11-06-1000-acme-weekly"
FOLDER_GONE = "live/2026-11-05-acme-weekly"
FOLDER_KEPT = "live/2026-11-06-acme-weekly"
NID = "0123456789abcdef0123456789abcdef"   # an invented Notion page id
WORDS_GONE = ("Bluebird", "Osprey", "Puffin", "Albatross")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def put(root, rel, text, mtime=None):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    t = OLD if mtime is None else mtime
    os.utime(p, (t, t))
    return p


def run(st, root, **kw):
    kw.setdefault("quiet_s", 0)
    kw.setdefault("voices", {})
    return IG.ingest(st, str(root), **kw)


def texts(res):
    out = []
    for i in res["items"]:
        out.append(json.dumps(i, ensure_ascii=False, default=str))
    return "\n".join(out)


def call_files(root, folder, stem, word, decision, task, day):
    put(root, "{}/{}.md".format(folder, stem),
        "# Live transcript\n\n- Start: {} 10:00:00\n\n[10:00:10] Mike (en): the codename is {}.\n"
        "[10:00:20] Emily (en): we adopt the {} plan.\n".format(day, word, decision))
    put(root, "{}/{}.notes.md".format(folder, stem),
        "# Notes\n\n## Decisions\n\n- adopt the {} plan\n\n## Risks\n\n- the {} vendor may be late\n".format(decision, word))
    return {"v": 1, "op": "add", "id": "c-" + stem[:10].replace("-", "") + "00", "text": "send the {} draft".format(task), "owner": "me",
            "series": "|acme-weekly", "call": "{}.md".format(stem), "created": "{}T10:00:00+00:00".format(day)}


def project(root):
    a = call_files(root, FOLDER_GONE, GONE, "Bluebird", "Osprey", "Puffin", "2026-11-05")
    b = call_files(root, FOLDER_KEPT, KEPT, "Kestrel", "Heron", "Plover", "2026-11-06")
    put(root, "live/commitments.jsonl", "\n".join(json.dumps(e) for e in (a, b)) + "\n")
    put(root, "{}/{}.notion.json".format(FOLDER_GONE, GONE),
        json.dumps({"decisions": {"adopt the osprey plan": {"id": NID, "url": "https://notion.so/x-" + NID}}}))


def llm_claim(st, uri, quote, subject, value):
    """A model-made claim on the call (store.apply_extraction), with a run, a run item and a segment cache row whose
    output holds the call's words, as the extraction worker writes them."""
    rid = st.one("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.uri=? AND rv.superseded_at IS"
                 " NULL", (uri,))[0]
    with st.conn:
        st.conn.execute("INSERT INTO entity(id, type, name, origin, updated_at) VALUES (?, 'system', ?, 'llm', ?)",
                        (subject, subject[2:], S.now_utc()))
        run_id = st.conn.execute("INSERT INTO run(kind, started_at, status) VALUES ('extract', ?, 'done')",
                                 (S.now_utc(),)).lastrowid
        st.conn.execute("INSERT INTO run_item(run_id, revision_id, segment, seg_hash, status) VALUES (?,?,0,?, 'done')",
                        (run_id, rid, "seg-" + subject))
        st.conn.execute("INSERT INTO segment_cache(seg_hash, extractor, output, run_id, last_used) VALUES (?,?,?,?,?)",
                        ("seg-" + subject, "x", json.dumps({"claims": [{"quote": quote}]}), run_id, S.now_utc()))
    S.apply_extraction(st, rid, {"entities": [], "relations": [], "claims": [
        {"subject": subject, "predicate": "status", "value": value, "modality": "statement", "quote": quote,
         "confidence": 0.9}]})


def leftovers(st, words=WORDS_GONE):
    """Every row of the store that still holds one of the words (any case), by table."""
    out = {}
    checks = {
        "snippet": "SELECT text FROM snippet", "entity": "SELECT name FROM entity", "alias": "SELECT alias_norm FROM alias",
        "claim": "SELECT coalesce(value, '') || ' ' || subject_id FROM claim", "evidence": "SELECT quote FROM evidence",
        "edge": "SELECT src_id || ' ' || dst_id FROM edge", "segment_cache": "SELECT output FROM segment_cache",
        "topic_sentence": "SELECT text FROM topic_sentence", "pm_override": "SELECT coalesce(value, '') FROM pm_override",
        "topic": "SELECT label FROM topic",
    }
    for t, q in checks.items():
        for (v,) in st.q(q):
            if any(w.lower() in str(v).lower() for w in words):
                out.setdefault(t, []).append(v)
    if st.fts:
        for w in words:
            if st.q("SELECT rowid FROM snippet_fts WHERE snippet_fts MATCH ?", (w,)):
                out.setdefault("snippet_fts", []).append(w)
            if st.q("SELECT rowid FROM topic_fts WHERE topic_fts MATCH ?", (w,)):
                out.setdefault("topic_fts", []).append(w)
    return out


def rows_of(st, stem):
    return st.one("SELECT count(*) FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.call_key=?", (stem,))[0]


def states(st, stem):
    return {r[0] for r in st.q("SELECT state FROM source WHERE call_key=?", (stem,))}


def found(st, q):
    return texts(SE.search(st, q, budget=SE.Budget(k=50)))


def setup_store(root, uid="p-6"):
    project(root)
    st = S.Store.open(uid=uid, root=str(root))
    run(st, root)
    llm_claim(st, "{}/{}.md".format(FOLDER_GONE, GONE), "the codename is Bluebird", "e-albatross", "Albatross")
    llm_claim(st, "{}/{}.md".format(FOLDER_KEPT, KEPT), "the codename is Kestrel", "e-gannet", "Gannet")
    return st


def test_forget_purges_one_call_and_leaves_the_other(env):
    root = env
    st = setup_store(root)
    # before: both calls are in memory and found
    assert rows_of(st, GONE) and rows_of(st, KEPT)
    assert "Bluebird" in found(st, "codename Bluebird") and "Osprey" in found(st, "Osprey plan")
    assert leftovers(st)

    rep = IG.forget(st, ["{}.md".format(GONE)])        # a file name or a bare key both work
    assert rep["forgotten"] >= 3
    assert st.meta_json("forgotten_calls", []) == [GONE]
    assert states(st, GONE) == {"forgotten"}
    assert rows_of(st, GONE) == 0
    assert leftovers(st) == {}
    for q in ("codename Bluebird", "Osprey plan", "Puffin draft", "Albatross"):
        assert not any(w in found(st, q) for w in WORDS_GONE)
    # the other call is untouched
    assert states(st, KEPT) == {"active"}
    assert rows_of(st, KEPT)
    assert "Kestrel" in found(st, "codename Kestrel")
    assert "Heron" in found(st, "Heron plan")
    assert "Plover" in found(st, "Plover draft")
    assert st.one("SELECT count(*) FROM claim WHERE value='Gannet'")[0] == 1


def test_forgotten_call_never_comes_back(env):
    root = env
    st = setup_store(root)
    IG.forget(st, [GONE])
    gone_dir = Path(root) / FOLDER_GONE
    trash = Path(root).parent / "Trash"
    # Local moves the files to the Trash: the pass sees them vanish, the sources stay forgotten
    shutil.move(str(gone_dir), str(trash))
    run(st, root)
    assert states(st, GONE) == {"forgotten"}
    # Put Back: the files return (a newer mtime, as Finder keeps it or not) and are never read again
    shutil.move(str(trash), str(gone_dir))
    for p in gone_dir.iterdir():
        os.utime(p, (time.time() - 3600, time.time() - 3600))
    rep = run(st, root)
    assert rep["new_revisions"] == 0
    assert states(st, GONE) == {"forgotten"}
    assert rows_of(st, GONE) == 0
    assert leftovers(st) == {}
    assert not any(w in found(st, "codename Bluebird Osprey Puffin") for w in WORDS_GONE)
    # a copy at another path is born forgotten too
    put(root, "live/{}.md".format(GONE), (gone_dir / "{}.md".format(GONE)).read_text(encoding="utf-8"))
    run(st, root)
    assert states(st, GONE) == {"forgotten"}
    assert rows_of(st, GONE) == 0
    assert leftovers(st) == {}
    # a rebuild keeps the source rows and reads the files again: still nothing
    CLI.rebuild(st, str(root), quiet_s=0, voices={})
    assert states(st, GONE) == {"forgotten"}
    assert rows_of(st, GONE) == 0
    assert leftovers(st) == {}
    assert "Kestrel" in found(st, "codename Kestrel")
    # an unhide (the empty hidden list) never restores a forgotten call
    IG.apply_state(st, hidden_calls=[])
    run(st, root, hidden_calls=[])
    assert states(st, GONE) == {"forgotten"}
    assert leftovers(st) == {}


def test_forget_takes_a_hidden_call(env):
    """The app hides the record first (excluded, reason hidden call); the forget then takes those sources too."""
    root = env
    st = setup_store(root)
    IG.apply_state(st, hidden_calls=["{}.md".format(GONE)])
    assert states(st, GONE) == {"excluded"}
    IG.forget(st, [GONE])
    assert states(st, GONE) == {"forgotten"}
    assert leftovers(st) == {}
    IG.apply_state(st, hidden_calls=[])
    assert states(st, GONE) == {"forgotten"}


def test_forget_list_only_grows(env):
    """A later forget with another list never lifts an earlier one (owner decision D1: no unhide in this version)."""
    root = env
    st = setup_store(root)
    IG.forget(st, [GONE])
    IG.forget(st, [KEPT])
    assert st.meta_json("forgotten_calls", []) == sorted([GONE, KEPT])
    IG.forget(st, [])
    assert states(st, GONE) == {"forgotten"} and states(st, KEPT) == {"forgotten"}
    assert leftovers(st, WORDS_GONE + ("Kestrel", "Heron", "Plover", "Gannet")) == {}


def test_queued_forget_is_denied_at_once_and_purged_by_the_next_writer(env):
    """A pass holds the project lock: the forget goes to the state-request log. Search denies it before it applies;
    the next writer (here a pass) applies it and purges."""
    root = env
    st = setup_store(root)
    st.append_request("forgotten_calls", {"calls": [GONE]}, "f-1")
    assert not any(w in found(st, "codename Bluebird Osprey Puffin") for w in WORDS_GONE)
    run(st, root)
    assert states(st, GONE) == {"forgotten"}
    assert leftovers(st) == {}
    assert "f-1" in st.applied_ids()


def test_cli_forget_then_vacuum(env):
    root = env
    st = setup_store(root, "p-cli")
    assert CLI.main(["forget", "--project-uid", "p-cli", "--root", str(root), "--calls", GONE,
                     "--request-id", "f-2"]) == 0
    st2 = S.Store.open(uid="p-cli", root=str(root))
    assert states(st2, GONE) == {"forgotten"}
    assert "f-2" in st2.applied_ids()
    assert CLI.main(["vacuum", "--project-uid", "p-cli", "--root", str(root)]) == 0
    st3 = S.Store.open(uid="p-cli", root=str(root))
    assert leftovers(st3) == {}
    assert "Kestrel" in found(st3, "codename Kestrel")
    assert CLI.main(["forget", "--project-uid", "p-cli", "--root", str(root)]) == 1     # --calls is required


def test_snapshot_drops_what_rests_on_a_forgotten_call(env):
    """A preparation snapshot (PB-53 G3) that rests on the deleted call: the reconcile's judge reads the forgotten
    source as denied, and the seed resting on it alone is dropped with the reason "deleted call"."""
    from livetips_m0.evidence import related as REL
    root = env
    st = setup_store(root)
    src = {r["uri"]: dict(r) for r in st.q("SELECT id, uri, first_seen FROM source WHERE call_key IN (?,?)", (GONE, KEPT))}
    gone_uri, kept_uri = "{}/{}.md".format(FOLDER_GONE, GONE), "{}/{}.md".format(FOLDER_KEPT, KEPT)
    doc = {"sources": [{"uri": u, "source_id": src[u]["id"], "first_seen": src[u]["first_seen"]} for u in (gone_uri, kept_uri)],
           "seeds": [{"id": "s-gone", "rests_on": [gone_uri]}, {"id": "s-kept", "rests_on": [kept_uri]}]}
    IG.forget(st, [GONE])
    judge, _rows = REL.store_judge(st)
    assert judge(doc["sources"][0]) == "forgotten" and judge(doc["sources"][1]) is None
    assert REL.apply_rules(doc, judge, lambda _keys: False)
    assert [s["id"] for s in doc["seeds"]] == ["s-kept"]
    assert gone_uri not in json.dumps(doc["sources"])
    lj, _rej = REL.log_judge([{"kind": "forgotten_calls", "payload": {"calls": [GONE]}}])
    assert lj({"call_key": GONE}) == "forgotten" and lj({"call_key": KEPT}) is None


def test_register_items_of_a_deleted_call_leave_the_fold(env):
    """The app removes a deleted call's items with an op move whose `to` is empty and reason deleted
    (CommitmentRegister.removeCall); the Python fold reads it as "no longer here", like the Swift fold."""
    from livetips_m0 import commitments as CM
    root = env
    project(root)
    reg = Path(root) / "live/commitments.jsonl"
    ids = [json.loads(ln)["id"] for ln in reg.read_text(encoding="utf-8").splitlines()]
    with reg.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"v": 1, "op": "move", "id": ids[0], "to": "", "reason": "deleted", "at": "2026-12-05T10:00:00Z"}) + "\n")
    assert [it["id"] for it in CM.fold([json.loads(ln) for ln in reg.read_text(encoding="utf-8").splitlines()])] == [ids[1]]


def add_topic(st, label, members, sentences, sources):
    """A summarised topic as topics.detect and summarise write it: members with weights, cited sentences (in
    topic_fts), the sources it read; state ready."""
    with st.conn:
        tid = st.conn.execute("INSERT INTO topic(label, client_set, member_hash, state, summary_at) VALUES (?, '', ?,"
                              " 'ready', ?)", (label, "h-" + label, S.now_utc())).lastrowid
        st.conn.executemany("INSERT INTO topic_member(topic_id, entity_id, weight) VALUES (?,?,?)",
                            [(tid, e, w) for e, w in members])
        for i, (text, claim_value) in enumerate(sentences):
            sid = st.conn.execute("INSERT INTO topic_sentence(topic_id, ord, text) VALUES (?,?,?)", (tid, i, text)).lastrowid
            cid = st.one("SELECT id FROM claim WHERE value=?", (claim_value,))[0]
            st.conn.execute("INSERT INTO topic_cite(sentence_id, target, target_id) VALUES (?, 'claim', ?)", (sid, cid))
            st.conn.execute("INSERT INTO topic_input(topic_id, target, target_id) VALUES (?, 'claim', ?)", (tid, cid))
            if st.fts:
                st.conn.execute("INSERT INTO topic_fts(rowid, text) VALUES (?,?)", (sid, text))
        for sid in sources:
            st.conn.execute("INSERT INTO topic_source(topic_id, source_id) VALUES (?,?)", (tid, sid))
    return tid


def test_topics_go_stale_and_lose_only_what_the_call_said(env):
    """Spec 4.4 Pacenote step 3: the topic sentences that cite the deleted call go, the topics go `stale`. A topic
    held up by other calls stays (relabelled when its label named an entity of the deleted call alone); a topic held
    only by the call's own entities goes whole, so its label keeps none of the call's words; an unrelated topic is
    untouched."""
    root = env
    st = setup_store(root)
    llm_claim(st, "{}/{}.md".format(FOLDER_GONE, GONE), "we adopt the Osprey plan", "e-osprey", "Osprey")
    gone_src = st.one("SELECT id FROM source WHERE uri=?", ("{}/{}.md".format(FOLDER_GONE, GONE),))[0]
    kept_src = st.one("SELECT id FROM source WHERE uri=?", ("{}/{}.md".format(FOLDER_KEPT, KEPT),))[0]
    mixed = add_topic(st, "albatross", [("e-albatross", 5.0), ("e-gannet", 1.0)],
                      [("The Albatross status came up.", "Albatross"), ("The Gannet status holds.", "Gannet")],
                      [gone_src, kept_src])
    own = add_topic(st, "osprey", [("e-osprey", 3.0), ("e-albatross", 2.0)],
                    [("Osprey and Albatross go together.", "Osprey")], [gone_src])
    other = add_topic(st, "gannet", [("e-gannet", 1.0), ("me", 1.0)], [("Gannet is on track.", "Gannet")], [kept_src])

    IG.forget(st, [GONE])

    t = st.one("SELECT label, state FROM topic WHERE id=?", (mixed,))
    assert t is not None, "a topic other calls back stays"
    assert t["state"] == "stale"
    assert t["label"] == "gannet"
    assert [r[0] for r in st.q("SELECT text FROM topic_sentence WHERE topic_id=?", (mixed,))] == ["The Gannet status holds."]
    assert [r[0] for r in st.q("SELECT entity_id FROM topic_member WHERE topic_id=?", (mixed,))] == ["e-gannet"]
    assert st.one("SELECT 1 FROM topic WHERE id=?", (own,)) is None
    assert st.one("SELECT state FROM topic WHERE id=?", (other,))[0] == "ready"
    assert [r[0] for r in st.q("SELECT text FROM topic_sentence WHERE topic_id=?", (other,))] == ["Gannet is on track."]
    assert leftovers(st) == {}


def test_forget_drops_an_alias_seen_only_in_the_call(env):
    """A model-made alias of an entity that stays, seen only in the deleted call, goes with the forget itself (not
    only at the next vacuum), so the name the call used is not left on the surviving entity."""
    root = env
    st = setup_store(root)
    sn = st.one("SELECT sn.id FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s ON"
                " s.id=rv.source_id WHERE s.call_key=? LIMIT 1", (GONE,))[0]
    sn_kept = st.one("SELECT sn.id FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s ON"
                     " s.id=rv.source_id WHERE s.call_key=? LIMIT 1", (KEPT,))[0]
    with st.conn:
        for a, s in (("puffin bird", sn), ("gannet bird", sn_kept)):
            st.conn.execute("INSERT INTO alias(alias_norm, entity_id, origin, status) VALUES (?, 'e-gannet', 'llm',"
                            " 'active')", (a,))
            st.conn.execute("INSERT INTO alias_seen VALUES (?, 'e-gannet', ?)", (a, s))
    IG.forget(st, [GONE])
    assert [r[0] for r in st.q("SELECT alias_norm FROM alias WHERE entity_id='e-gannet'")] == ["gannet bird"]
    assert leftovers(st) == {}


def test_vacuum_purges_a_forgotten_source_left_with_text(env):
    """A store where a forgotten source still has a revision (an older engine wrote it): vacuum purges it."""
    root = env
    st = setup_store(root)
    with st.conn:
        st.set_meta("forgotten_calls", json.dumps([GONE]))
        st.conn.execute("UPDATE source SET state='forgotten', state_reason='deleted call' WHERE call_key=?", (GONE,))
    assert rows_of(st, GONE)
    assert not any(w in found(st, "codename Bluebird Osprey") for w in WORDS_GONE)    # denied before the purge
    CLI.vacuum(st)
    assert rows_of(st, GONE) == 0
    assert leftovers(st) == {}


def test_status_lists_the_forgotten_calls(env, capsys):
    """Fix round 2: the app compares its ledger with `status` and sends the forget again (at launch, when project
    memory is turned on) for any call the store does not list yet."""
    root = env
    setup_store(root, "p-st")
    assert CLI.main(["status", "--project-uid", "p-st", "--root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["forgotten_calls"] == []
    assert CLI.main(["forget", "--project-uid", "p-st", "--root", str(root), "--calls", GONE + ".app.md",
                     "--request-id", "f-st"]) == 0
    capsys.readouterr()
    assert CLI.main(["status", "--project-uid", "p-st", "--root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["forgotten_calls"] == [GONE]
    # the app's ledger keys are bare stems ("2026-12-01-1000-weekly"): one comes back unchanged, so a launch that
    # compares the ledger with status sends nothing again once the store holds it
    assert CLI.main(["forget", "--project-uid", "p-st", "--root", str(root), "--calls", json.dumps([KEPT]),
                     "--request-id", "f-st2"]) == 0
    capsys.readouterr()
    assert CLI.main(["status", "--project-uid", "p-st", "--root", str(root)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["forgotten_calls"] == [GONE, KEPT]


def test_register_events_skip_a_bad_locator(env):
    """Fix round 2: one parser of the register locators for search and the purge; a locator that is not JSON, not an
    object or has no event dict is skipped, never an error."""
    root = env
    st = setup_store(root, "p-loc")
    good = st.q("SELECT sn.id FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                " ON s.id=rv.source_id WHERE s.kind='register'")
    assert good, "the fixture has register snippets"
    before = IG.register_snippet_events(st)
    assert before and all(isinstance(e, dict) for _i, e in before)
    bad = good[0][0]
    with st.conn:
        st.conn.execute("UPDATE snippet SET locator=? WHERE id=?", ("not json", bad))
    assert bad not in {i for i, _e in IG.register_snippet_events(st)}
    with st.conn:
        st.conn.execute("UPDATE snippet SET locator=? WHERE id=?", ("[1, 2]", bad))
    assert bad not in {i for i, _e in IG.register_snippet_events(st)}
    assert IG.forget(st, [GONE])["calls"] == 1                    # the purge runs over the bad locator
    SE.search(st, "Kestrel")                                       # and so does search with a queued forget
