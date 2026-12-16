"""PB-53 G3 S1 part 3: the snapshot, the ledger, the reconcile, the loader and the vacuum (spec sections 7.1-7.5).

Invented data only (tests/prep_golden.py: Northpoint, clients Acme and Globex, US names)."""
import copy
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_evidence_related_pb53_s1 as T  # noqa: E402

from livetips_m0 import client_scope as CS  # noqa: E402
from livetips_m0.evidence import __main__ as CLI  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402

K = "2026-11-12-1400-acme-technical-sync"
TECH = T.TECH
STEM = "2026-11-17-1000-acme-weekly-status"
env = T.env


# ---------------------------------------------------------------- helpers

def snap(path) -> dict:
    return json.loads((REL.snap_dir(path) / (STEM + ".evidence.json")).read_text(encoding="utf-8"))


def ledger(path) -> dict:
    return json.loads((REL.ledger_dir(path) / (STEM + ".json")).read_text(encoding="utf-8"))


def k_uris(doc) -> set:
    return {s["uri"] for s in doc["sources"] if s.get("call_key") == K}


def holds_k(doc) -> bool:
    """Any quote, rests_on or source entry of call K left in the snapshot."""
    txt = json.dumps({k: doc[k] for k in ("seeds", "sources", "items", "cards")})
    return K in txt


def select_and_write(root, path, **ev):
    """The build's selection and snapshot write without a model: for_build, then write_snapshot on a sheet whose
    sources are the block's rows."""
    req = CS.with_scope(T.req_of(root, "codex", path, features={"evidence_store": True}))
    req["evidence"] = dict(req["evidence"], **ev)
    out = REL.for_build(req, [], None, [])
    sheet = {"sources": [dict(c) for c in out["children"]]}
    gone = REL.write_snapshot(out, sheet, B.base_of(req), str(root))
    return out, sheet, gone


def k_items(doc) -> list:
    return [i for i in doc["items"] if any(K in q["uri"] for q in i["quotes"])]


def cli(*args) -> dict:
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        CLI.main(list(args))
    return json.loads(buf.getvalue())


@pytest.fixture
def on(env, monkeypatch):
    monkeypatch.setenv("LT_EVIDENCE", "1")
    return env


# ---------------------------------------------------------------- snapshot format (7.1)

def test_snapshot_holds_quotes_with_locators_and_every_uri_has_a_source(on):
    root, path = T.world(on)
    out, _sheet, gone = select_and_write(root, path)
    assert not gone
    doc = snap(path)
    assert doc["schema"] == REL.SNAP_SCHEMA and doc["stem"] == STEM and doc["items"] and k_items(doc)
    assert REL.check_snapshot(doc) == []
    for it in doc["items"]:
        assert it["sheet_source_id"] == "s-ev-" + it["item_id"] and it["item_id"] == REL.item_id(it["item_key"])
        for q in it["quotes"]:
            assert q["quote"] and q["locator"] and q["uri"]
    assert doc["sha256"] == REL.seal(copy.deepcopy(doc))["sha256"]
    if os.name != "nt":                # POSIX file modes; Windows keeps the file private by its folder ACL
        assert oct(os.stat(REL.snap_dir(path) / (STEM + ".evidence.json")).st_mode & 0o777) == "0o600"
    assert not list(REL.snap_dir(path).glob("*.part"))
    # the build's rows and the snapshot's items are the same items
    assert {c["id"] for c in out["children"]} == {i["sheet_source_id"] for i in doc["items"]}


def test_snapshot_stays_under_64_kb_with_every_limit_full():
    src = [{"uri": "docs/shared/{:03d}-{}.md".format(i, "x" * 60), "call_key": "2026-11-{:02d}-1000-acme-weekly-status"
            .format(i % 28 + 1), "ext_id": None, "title": "T" * 100, "kind": "notes", "origin": "derived",
            "source_id": i, "first_seen": "2026-11-01T00:00:00Z", "revision_id": i} for i in range(400)]
    us = [s["uri"] for s in src]
    rests = lambda n: us[n % 395:n % 395 + 5]       # noqa: E731
    items = [{"n": "E{}".format(n), "sheet_source_id": "s-ev-{:016x}".format(n), "item_id": "{:016x}".format(n),
              "item_key": "claim:" + "k" * 60 + str(n), "kind": "claim", "section": "linked", "text": "w" * 300,
              "quotes": [{"quote": "q" * 300, "uri": u, "source_id": 1, "revision_id": 1,
                          "locator": {"lines": [1, 400], "chars": [0, 9000], "heading": "H" * 80}, "said_at": "2026-11-01"}
                         for u in rests(n)[:3]],
              "modality": "statement", "status": "accepted", "confirmations": 2, "derived_only": False,
              "path": [{"id": "e-" + "n" * 30, "rests_on": rests(n + k)} for k in range(5)],
              "reason": "r" * 160, "score": 5.0, "override_keys": [["claim", "k" * 60]]} for n in range(20)]
    cards = [{"id": "e-card-{}".format(c), "name": "N" * 80, "name_rests_on": rests(c), "status": "open",
              "aliases": [{"alias": "a" * 40, "rests_on": rests(c + a), "override_keys": [["alias", "a" * 40]]}
                          for a in range(8)], "claims": ["claim:" + "c" * 60] * 5} for c in range(12)]
    seeds = [{"id": "e-seed-{}".format(i), "name": "S" * 80, "type": "task", "why": "w" * 80, "rests_on": rests(i)}
             for i in range(12)]
    doc = {"schema": REL.SNAP_SCHEMA, "seeds": seeds, "sources": src, "items": items, "cards": cards, "removed": []}
    doc["sources"] = [s for s in src if s["uri"] in set(REL._used_uris(doc))]
    worst = REL.fit(copy.deepcopy(doc))
    assert REL._size(worst) <= REL.SNAP_MAX_BYTES and REL.check_snapshot(worst) == []
    assert len(worst["items"]) >= 10 and len(worst["cards"]) == 12   # every field at its cut: the last items leave
    # every limit full as a build fills it: 4 passages of 900 and 16 facts, inside the 12,000 characters of the block
    for n, it in enumerate(doc["items"]):
        if n < 4:
            it.update(kind="snippet", section="passages", quotes=it["quotes"][:1])
            it["quotes"][0]["quote"] = "p" * 900
        else:
            it["text"] = "w" * 200
            for q in it["quotes"]:
                q["quote"] = "q" * 200
    REL.fit(doc)
    assert REL._size(doc) <= REL.SNAP_MAX_BYTES and REL.check_snapshot(doc) == []
    assert len(doc["items"]) == 20 and len(doc["cards"]) == 12      # fewer listed supports first, no item lost


def test_a_hop_item_its_seed_card_and_alias_go_with_the_hidden_call(on):
    root, path = T.world(on)
    req = CS.with_scope(T.req_of(root, "codex", path, features={"evidence_store": True}, instructions="item 13 blocks SSO"))
    out = REL.for_build(req, [], None, [])
    REL.write_snapshot(out, {"sources": [dict(c) for c in out["children"]]}, B.base_of(req), str(root))
    doc = snap(path)
    hop = next(i for i in doc["items"] if [p.get("edge") for p in i["path"]] == [None, "blocks", None])
    assert hop["path"][0]["id"] == "e-item-13" and REL.check_snapshot(doc) == []
    card = next(c for c in doc["cards"] if c["id"] == "e-item-13")
    assert [a["alias"] for a in card["aliases"]] == ["item 13"]
    assert "e-item-13" in {s["id"] for s in doc["seeds"]}
    assert cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "applied"
    doc = snap(path)
    assert hop["item_id"] not in {i["item_id"] for i in doc["items"]}
    assert "e-item-13" not in {s["id"] for s in doc["seeds"]} | {c["id"] for c in doc["cards"]}
    assert "item 13" not in json.dumps({k: doc[k] for k in REL.SEALED}) and not holds_k(doc)
    assert {s["id"] for s in doc["seeds"]} >= {"c-acme-13", "c-acme-14"}      # names resting elsewhere stay


def test_snapshots_are_equal_on_every_route_without_built_at(env):
    root, path = T.world(env)
    docs = []
    for route in ("codex", "api", "local"):
        T.run(root, route, path)
        d = snap(path)
        docs.append({k: v for k, v in d.items() if k not in ("built_at", "sheet_version")})
    assert docs[0] == docs[1] == docs[2] and docs[0]["items"]


# ---------------------------------------------------------------- the rules of 7.4, unit level

def _doc():
    src = lambda u, sid, ck=None: {"uri": u, "call_key": ck, "ext_id": None, "title": u, "kind": "notes",   # noqa: E731
                                   "origin": "derived", "source_id": sid, "first_seen": "t0", "revision_id": sid}
    d = {"schema": REL.SNAP_SCHEMA, "store_created_at": "c0", "removed": [],
         "sources": [src("live/k.notes.md", 1, K), src("docs/a.md", 2), src("docs/b.md", 3)],
         "seeds": [{"id": "e-only-k", "name": "Project Falcon", "rests_on": ["live/k.notes.md"]},
                   {"id": "e-both", "name": "SSO", "rests_on": ["live/k.notes.md", "docs/a.md"]}],
         "cards": [{"id": "e-only-k", "name": "Project Falcon", "name_rests_on": ["live/k.notes.md"], "aliases": []},
                   {"id": "e-both", "name": "SSO", "name_rests_on": ["live/k.notes.md", "docs/a.md"],
                    "aliases": [{"alias": "falcon sso", "rests_on": ["live/k.notes.md"], "override_keys": [["alias", "falcon sso"]]},
                                {"alias": "sso", "rests_on": ["docs/a.md"], "override_keys": [["alias", "sso"]]}]}],
         "items": [
             {"item_id": "i-quote-k", "quotes": [{"uri": "live/k.notes.md"}], "path": [], "override_keys": []},
             {"item_id": "i-two-quotes", "quotes": [{"uri": "live/k.notes.md"}, {"uri": "docs/a.md"}], "path": [],
              "override_keys": []},
             {"item_id": "i-path-k", "quotes": [{"uri": "docs/b.md"}],
              "path": [{"id": "e-only-k", "rests_on": ["live/k.notes.md"]}], "override_keys": []},
             {"item_id": "i-other", "quotes": [{"uri": "docs/b.md"}], "path": [{"id": "e-both", "rests_on": ["docs/a.md"]}],
              "override_keys": [["claim", "x|status|statement|1"]]},
             {"item_id": "i-topic", "kind": "topic", "quotes": [], "path": [{"topic": "SSO", "rests_on": ["docs/a.md", "live/k.notes.md"]}],
              "override_keys": []}]}
    return REL.seal(d)


def test_rules_remove_items_names_aliases_and_seeds_resting_on_a_hidden_call():
    d = _doc()
    assert REL.apply_rules(d, lambda s: "excluded" if s.get("call_key") == K else None, lambda k: False)
    assert [i["item_id"] for i in d["items"]] == ["i-other"]           # a denied quote removes the item whole
    assert {r["item_id"] for r in d["removed"]} == {"i-quote-k", "i-two-quotes", "i-path-k", "i-topic"}
    assert {r["why"] for r in d["removed"]} == {"hidden call"}
    assert [s["id"] for s in d["seeds"]] == ["e-both"] and d["seeds"][0]["rests_on"] == ["docs/a.md"]
    assert [c["id"] for c in d["cards"]] == ["e-both"] and [a["alias"] for a in d["cards"][0]["aliases"]] == ["sso"]
    assert "live/k.notes.md" not in json.dumps(d) and "Project Falcon" not in json.dumps(d)
    assert d["sha256"] == REL.seal(copy.deepcopy(d))["sha256"]
    assert not REL.apply_rules(d, lambda s: "excluded" if s.get("call_key") == K else None, lambda k: False)  # idempotent


def test_a_quote_not_kept_in_the_snapshot_still_removes_its_item_and_tombstones_it():
    d = _doc()
    it = {"item_id": "i-fourth", "quotes": [{"uri": "docs/a.md"}], "path": [], "override_keys": [],
          "quote_uris": ["docs/a.md", "docs/b.md", "docs/a.md", "live/k.notes.md"]}
    d["items"] = [it]
    REL.fit(d)
    assert REL.check_snapshot(d) == []
    srcs = {s["uri"]: s for s in d["sources"]}
    entry = REL.ledger_entry(it, srcs, "t1")
    assert 1 in {r["source_id"] for r in entry["refs"] if r["role"] == "quote"}
    judge = lambda s: "excluded" if s.get("call_key") == K else None      # noqa: E731
    REL.apply_rules(d, judge, lambda k: False)
    assert d["items"] == [] and d["removed"][0]["item_id"] == "i-fourth"
    led = {"items": {"i-fourth": entry}}
    assert REL.ledger_rules(led, judge, set()) and "removed" in led["items"]["i-fourth"]


def test_cite_uris_lists_every_source_of_a_summary_sentence(on):
    root, path = T.world(on)
    st = S.Store.open(path=path, readonly=True)
    from livetips_m0.evidence import search as SE
    SE.prepared(st, None, None, [])
    cl = [{"kind": "claim", "id": r[0]} for r in st.q("SELECT id FROM claim")]
    uris = REL._cite_uris(st, cl, 10 ** 6)
    st.close()
    assert TECH in uris and T.CONTRACT in uris and "docs/shared/security.md" in uris


def test_rules_on_a_deleted_file_keep_another_quote_and_drop_the_rest():
    d = _doc()
    REL.apply_rules(d, lambda s: "deleted" if s.get("call_key") == K else None, lambda k: False)
    two = next(i for i in d["items"] if i["item_id"] == "i-two-quotes")
    assert two["quotes"] == [{"uri": "docs/a.md"}]                     # deleted only: the other quote holds it
    assert "i-quote-k" not in {i["item_id"] for i in d["items"]}
    assert {r["why"] for r in d["removed"]} == {"file deleted"}


def test_rules_on_a_rejection_remove_the_item_and_the_alias():
    d = _doc()
    rej = REL.rejected_test({("claim", "x|status|statement|1"), ("alias", "Falcon SSO")})
    REL.apply_rules(d, lambda s: None, rej)
    assert "i-other" not in {i["item_id"] for i in d["items"]}
    assert next(r for r in d["removed"] if r["item_id"] == "i-other")["why"] == "you rejected it"
    assert [a["alias"] for c in d["cards"] for a in c["aliases"]] == ["sso"]


# ---------------------------------------------------------------- reconcile through the store's writers (7.2, 7.4)

@pytest.mark.parametrize("way", ["exclude", "queued_then_pass", "state_pass"])
def test_a_hidden_call_leaves_the_snapshot_and_the_loader_without_its_quotes(on, way):
    root, path = T.world(on)
    select_and_write(root, path)
    assert k_items(snap(path))
    if way == "exclude":
        assert cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "applied"
    elif way == "state_pass":            # the first state-only pass after the flag was off during the hide
        st = S.Store.open(path=path)
        IG.apply_state(st, hidden_calls=[K])
        st.close()
    else:
        st = S.Store.open(path=path)
        lk = st.project_lock(1.0)
        try:
            assert cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "queued"
        finally:
            lk.close()
            st.close()
        assert holds_k(snap(path))                        # nothing applied yet: the file is unchanged ...
        lo = REL.load_snapshot("", STEM, store_path=path)     # ... but the loader drops it from the log alone
        assert lo and not k_items(lo) and not holds_k(lo)
        assert cli("ingest", "--store", path, "--root", str(root), "--quiet-seconds", "0", "--no-embed")["ok"]
        assert not st.log_path.exists() or not st.log_path.read_text(encoding="utf-8").strip()      # compacted after the reconcile
    doc = snap(path)
    assert not k_items(doc) and not holds_k(doc) and REL.check_snapshot(doc) == []
    assert doc["removed"] and {r["why"] for r in doc["removed"]} == {"hidden call"}
    lo = REL.load_snapshot("", STEM, store_path=path)
    assert lo is not None and [i["item_id"] for i in lo["items"]] == [i["item_id"] for i in doc["items"]]


REVOKED_ID = "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize("way", ["log_line", "state_pass"])
def test_a_revoked_document_leaves_the_snapshot_the_ledger_and_the_loader(on, way):
    """A shared document taken back (revoked by its ext_id): the log line alone drops it in the loader, and the
    store's state pass drops its quotes and items from the file and the ledger, with the reason "no longer shared"."""
    root, path = T.world(on)
    st = S.Store.open(path=path)
    with st.conn:
        st.conn.execute("UPDATE source SET ext_id=? WHERE call_key=?", (REVOKED_ID, K))
    st.close()
    select_and_write(root, path)
    doc = snap(path)
    gone = [i["item_id"] for i in k_items(doc)]
    assert gone and {s["ext_id"] for s in doc["sources"] if s.get("call_key") == K} == {REVOKED_ID}
    assert all(gone_id in ledger(path)["items"] for gone_id in gone)
    if way == "log_line":            # the store busy: the loader drops the items, the file waits
        st = S.Store.open(path=path)
        st.append_request("revoked", {"revoked": ["notion:" + REVOKED_ID]})
        st.close()
        lo = REL.load_snapshot("", STEM, store_path=path)
        assert lo is not None and not k_items(lo) and not holds_k(lo)
        assert k_items(snap(path))
        return
    st = S.Store.open(path=path)
    IG.apply_state(st, revoked=[REVOKED_ID])
    st.close()
    doc = snap(path)
    assert not k_items(doc) and not holds_k(doc) and REL.check_snapshot(doc) == []
    assert {r["why"] for r in doc["removed"] if r["item_id"] in gone} == {"no longer shared"}
    led = ledger(path)["items"]
    for gone_id in gone:
        assert led[gone_id].get("removed") and "refs" not in led[gone_id]
    assert K not in json.dumps(led)


def test_a_snapshot_left_with_no_item_is_kept(on):
    root, path = T.world(on)
    select_and_write(root, path)
    st = S.Store.open(path=path)
    with st.conn:
        st.conn.execute("UPDATE source SET state='excluded', state_reason='hidden call'")
    REL.reconcile_snapshots(st)
    st.close()
    doc = snap(path)
    assert doc["items"] == [] and doc["sources"] == [] and doc["seeds"] == [] and doc["cards"] == [] and doc["removed"]


def test_a_file_deleted_between_passes_and_a_pm_rejection(on):
    root, path = T.world(on)
    select_and_write(root, path)
    os.remove(os.path.join(str(root), TECH))
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    doc = snap(path)
    assert not any(q["uri"] == TECH for i in doc["items"] for q in i["quotes"])
    assert "file deleted" in {r["why"] for r in doc["removed"]}
    claim = next(i for i in doc["items"] if i["kind"] == "claim")
    IG.write_override(st, {"target": "claim", "key": claim["override_keys"][0][1], "field": "reject"})
    st.close()
    doc = snap(path)
    assert claim["item_id"] not in {i["item_id"] for i in doc["items"]}
    assert next(r for r in doc["removed"] if r["item_id"] == claim["item_id"])["why"] == "you rejected it"


def test_an_override_log_line_makes_the_loader_drop_the_item(on):
    root, path = T.world(on)
    select_and_write(root, path)
    claim = next(i for i in snap(path)["items"] if i["kind"] == "claim")
    st = S.Store.open(path=path)
    st.append_request("override", {"target": "claim", "key": claim["override_keys"][0][1], "field": "reject"})
    st.close()
    lo = REL.load_snapshot("", STEM, store_path=path)
    assert claim["item_id"] not in {i["item_id"] for i in lo["items"]}
    assert claim["item_id"] in {i["item_id"] for i in snap(path)["items"]}      # the file waits for the store


def test_a_failed_reconcile_leaves_the_log_uncompacted_and_is_retried(on, monkeypatch, capsys):
    root, path = T.world(on)
    select_and_write(root, path)
    st = S.Store.open(path=path)
    st.append_request("hidden_calls", {"hidden_calls": [K]})
    real = REL.reconcile_snapshots

    def boom(store, now=None):
        raise OSError("disk full")
    monkeypatch.setattr(REL, "reconcile_snapshots", boom)
    assert cli("ingest", "--store", path, "--root", str(root), "--quiet-seconds", "0", "--no-embed")["ok"]
    assert st.log_path.read_text(encoding="utf-8").strip()                    # the hide line stays: nothing was reconciled
    assert holds_k(snap(path))
    rec = st.meta_json("snapshot_reconcile")                  # spec 13: logged with counts
    assert rec["failures"] >= 1 and rec["last_error"] == "OSError" and rec["snapshots"] == 1 and rec["ledgers"] == 1
    assert "snapshot reconcile failed (OSError)" in capsys.readouterr().err
    monkeypatch.setattr(REL, "reconcile_snapshots", real)
    assert cli("ingest", "--store", path, "--root", str(root), "--quiet-seconds", "0", "--no-embed")["ok"]
    assert not st.log_path.read_text(encoding="utf-8").strip() and not holds_k(snap(path))
    assert st.meta("snapshot_reconcile") == ""                # the next success clears it
    st.close()


def test_a_direct_hide_whose_reconcile_fails_is_logged_for_the_loader(on, monkeypatch):
    # spec 13: exclude applied at once under the project lock, then the reconcile fails: the request goes to the log
    # too, so the loader keeps dropping the call until the next writer reconciles and compacts
    root, path = T.world(on)
    select_and_write(root, path)
    real = REL.reconcile_snapshots

    def boom(store, now=None):
        raise OSError("disk full")
    monkeypatch.setattr(REL, "reconcile_snapshots", boom)
    assert cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "applied"
    st = S.Store.open(path=path)
    assert holds_k(snap(path)) and st.log_path.read_text(encoding="utf-8").strip()
    lo = REL.load_snapshot("", STEM, store_path=path)
    assert lo and not k_items(lo) and not holds_k(lo)
    monkeypatch.setattr(REL, "reconcile_snapshots", real)
    assert cli("ingest", "--store", path, "--root", str(root), "--quiet-seconds", "0", "--no-embed")["ok"]
    assert not st.log_path.read_text(encoding="utf-8").strip() and not holds_k(snap(path))
    st.close()


# ---------------------------------------------------------------- moves and the guards (7.1)

NEW_K = "2026-11-13-1400-acme-technical-sync"
NEW_TECH = "live/2026-11-13-acme-technical-sync/2026-11-13-1400-acme-technical-sync.notes.md"


def _move(root):
    dst = os.path.join(str(root), NEW_TECH)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.rename(os.path.join(str(root), TECH), dst)


@pytest.mark.parametrize("then", ["nothing", "hide_after", "hide_queued_before", "delete"])
def test_a_moved_transcript_follows_and_its_new_stem_hides_it(on, then):
    root, path = T.world(on)
    select_and_write(root, path)
    sid = next(s["source_id"] for s in snap(path)["sources"] if s["uri"] == TECH)
    _move(root)
    st = S.Store.open(path=path)
    if then == "hide_queued_before":
        st.append_request("hidden_calls", {"hidden_calls": [NEW_K]})
    IG.ingest(st, str(root), quiet_s=0, voices={})
    doc = snap(path)
    if then in ("nothing", "hide_after", "delete"):
        s = next(s for s in doc["sources"] if s["source_id"] == sid)
        assert s["uri"] == NEW_TECH and s["call_key"] == NEW_K and not doc["removed"]
        assert any(q["uri"] == NEW_TECH for i in doc["items"] for q in i["quotes"]) and TECH not in json.dumps(doc)
    if then == "hide_after":
        lo = REL.load_snapshot("", STEM, store_path=path)
        st.append_request("hidden_calls", {"hidden_calls": [NEW_K]})
        lo = REL.load_snapshot("", STEM, store_path=path)               # the loader matches the new call_key
        assert not any(q["uri"] == NEW_TECH for i in lo["items"] for q in i["quotes"])
        IG.apply_pending(st)
    if then == "delete":
        os.remove(os.path.join(str(root), NEW_TECH))
        IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    doc = snap(path)
    if then != "nothing":
        assert not any(s["source_id"] == sid for s in doc["sources"])
        assert NEW_TECH not in json.dumps(doc) and NEW_K not in json.dumps({k: doc[k] for k in REL.SEALED})


@pytest.mark.parametrize("guard", ["no_row", "first_seen", "store_created_at"])
def test_an_unmatched_source_counts_as_removed(on, guard):
    root, path = T.world(on)
    select_and_write(root, path)
    f = REL.snap_dir(path) / (STEM + ".evidence.json")
    doc = snap(path)
    tgt = next(s for s in doc["sources"] if s["uri"] == TECH)
    if guard == "no_row":
        tgt["source_id"] = 99999
    elif guard == "first_seen":
        tgt["first_seen"] = "2020-01-01T00:00:00Z"              # the id was reused by another file
    else:
        doc["store_created_at"] = "2020-01-01T00:00:00Z"        # the store was created again under the same uid
    f.write_text(json.dumps(REL.seal(doc)), encoding="utf-8")
    st = S.Store.open(path=path)
    REL.reconcile_snapshots(st)
    st.close()
    doc = snap(path)
    if guard == "store_created_at":
        assert doc["items"] == [] and doc["sources"] == []
    else:
        assert TECH not in json.dumps(doc) and {r["why"] for r in doc["removed"]} == {"source no longer available"}


# ---------------------------------------------------------------- the write-time re-check (7.2)

def test_a_build_that_selected_before_a_hide_writes_without_the_hidden_call(on, monkeypatch):
    root, path = T.world(on)
    real = REL.select

    def select_then_hide(*a, **k):
        block = real(*a, **k)
        assert any(K in (i.get("uri") or "") for i in block["items"])
        w = S.Store.open(path=path)
        IG.apply_request(w, {"request_id": "r-hide", "kind": "hidden_calls", "payload": {"hidden_calls": [K]}})
        w.close()           # the reconcile ran here and found no snapshot of this build to clean
        return block
    monkeypatch.setattr(REL, "select", select_then_hide)
    out, sheet, gone = select_and_write(root, path)
    doc = snap(path)
    assert not holds_k(doc) and doc["removed"]
    k_rows = {c["id"] for c in out["children"] if K in c["title"] or K in c["text"]}
    assert k_rows and k_rows <= gone


# ---------------------------------------------------------------- flag off, loader, vacuum (7.2, 7.3)

def test_flag_off_writes_no_snapshot_and_the_loader_returns_none(env):
    root, path = T.world(env)
    T.run(root, "codex", path, flag=False)
    assert not REL.snap_dir(path).exists() and not REL.ledger_dir(path).exists()
    os.environ["LT_EVIDENCE"] = "1"
    try:
        select_and_write(root, path)
        assert REL.load_snapshot("", STEM, store_path=path) is not None
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert REL.load_snapshot("", STEM, store_path=path) is None
    assert REL.load_snapshot("", STEM, config={"features": {"evidence_store": False}}, store_path=path) is None
    assert REL.load_snapshot("", STEM, config={"features": {"evidence_store": True}}, store_path=path) is not None


def test_the_loader_refuses_a_changed_file(on):
    root, path = T.world(on)
    select_and_write(root, path)
    f = REL.snap_dir(path) / (STEM + ".evidence.json")
    doc = snap(path)
    doc["items"][0]["text"] = "changed by hand"
    f.write_text(json.dumps(doc), encoding="utf-8")
    assert REL.load_snapshot("", STEM, store_path=path) is None


def test_vacuum_removes_snapshots_30_days_after_the_call(on):
    root, path = T.world(on)
    select_and_write(root, path)
    st = S.Store.open(path=path)
    as_of = dt.datetime(2026, 11, 17, 10, tzinfo=dt.timezone.utc)
    assert REL.vacuum_snapshots(st, as_of + dt.timedelta(days=29))["snapshots"] == 0
    assert (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    assert REL.vacuum_snapshots(st, as_of + dt.timedelta(days=30))["snapshots"] == 1
    assert not (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    st.close()
    rep = cli("vacuum", "--store", path)
    assert rep["ok"] and "snapshots" in rep["report"]


def test_related_stem_prints_the_snapshot(on):
    root, path = T.world(on)
    select_and_write(root, path)
    out = cli("related", "--store", path, "--stem", STEM)
    assert out["ok"] and out["snapshot"]["stem"] == STEM


# ---------------------------------------------------------------- the ledger (7.5) with real builds

def _fact_build(root, path, x):
    fact = {"label": "IdP", "text": "The IdP is waiting.", "source_ids": [x["id"]], "locator": {"quote": "waiting"},
            "status": "found"}
    req = T.req_of(root, "codex", path, features={"evidence_store": True})
    assert B.build(req, emit=lambda **k: None,
                   responder=lambda s, u: json.dumps({"goal": "", "blocks": {"overview": [fact]}})).get("done")
    return req


def _refresh(req, path, **ev):
    r = dict(req, evidence=dict({"store": path}, **ev), options={"blocks": ["agenda"]})
    res = B.build(r, refresh=True, emit=lambda **k: None, responder=lambda s, u: json.dumps({"blocks": {}}))
    assert res.get("done"), res
    return json.loads(Path(res["sheet"]).read_text(encoding="utf-8")), res


@pytest.mark.parametrize("way", ["exclude", "flag_off_then_state_pass"])
def test_ledger_a_row_kept_by_a_fact_loses_its_title_after_the_call_is_hidden(env, way):
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item" and K in s.get("text", "") + s["title"])
    req = _fact_build(root, path, x)
    iid = x["item_id"]
    sh, _res = _refresh(req, path, exclude_items=[iid])            # "Rebuilt only": X not selected, kept by the fact
    row = next(s for s in sh["sources"] if s["id"] == x["id"])
    assert row["title"] and "removed" not in ledger(path)["items"][iid]
    assert iid not in {i["item_id"] for i in snap(path)["items"]}
    st = S.Store.open(path=path)
    if way == "exclude":
        os.environ["LT_EVIDENCE"] = "1"
        try:
            cli("exclude", "--store", path, "--hidden-calls", K)
        finally:
            os.environ.pop("LT_EVIDENCE", None)
    else:
        # the hide happened with the flag off (no log line, no reconcile); the first state-only pass after flag-on
        IG.apply_state(st, hidden_calls=[K])
    st.close()
    e = ledger(path)["items"][iid]
    assert e.get("removed") and "refs" not in e and K not in json.dumps(ledger(path)["items"])
    sh, res = _refresh(req, path, exclude_items=[iid])
    # S5: the reconcile removed the fact resting only on X from the sheet files, so the refresh no longer keeps X's
    # row; a row still listed is blank
    row = next((s for s in sh["sources"] if s["id"] == x["id"]), None)
    assert row is None or (row["title"] == "" and row["reason"] == REL.LINES["gone"] and row["used"] == "skipped")
    assert not any(x["id"] in (f.get("source_ids") or []) for b in sh["blocks"] for f in b.get("facts") or [])
    for s in sh["sources"]:
        if s["id"].startswith("s-ev-"):
            assert K not in json.dumps(s) and "technical sync" not in json.dumps(s).lower()
    # restored: a build that selects the tombstoned item again writes its row in full
    st = S.Store.open(path=path)
    IG.apply_state(st, hidden_calls=[])
    st.close()
    sh, _res = _refresh(req, path)
    row = next(s for s in sh["sources"] if s["id"] == x["id"])
    assert row["title"] and row["reason"] != REL.LINES["gone"] and ledger(path)["items"][iid].get("refs")


def test_ledger_with_the_store_unavailable_at_write_time_blanks_rows_not_selected(env, monkeypatch):
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)
    real = S.Store.open
    calls = {"n": 0}

    def open_once(*a, **k):
        if k.get("readonly"):
            calls["n"] += 1
            if calls["n"] > 1:
                raise S.Refused("the store is newer than this code (schema 9)")
        return real(*a, **k)
    monkeypatch.setattr(S.Store, "open", open_once)
    sh, _res = _refresh(req, path, exclude_items=[x["item_id"]])
    rows = {s["id"]: s for s in sh["sources"] if s["id"].startswith("s-ev-")}
    assert rows[x["id"]]["title"] == ""                                      # not selected now: blanked
    assert any(r["title"] for i, r in rows.items() if i != x["id"])         # selected now: in full


# ---------------------------------------------------------------- the snapshot write fails (section 13)

def _parent(sh) -> dict:
    return next(s for s in sh["sources"] if s["id"] == REL.PARENT_ID)


def test_a_failed_snapshot_write_keeps_the_build_rows_and_says_not_saved(env, monkeypatch, capsys):
    """Disk full or a read-only folder at the write: the check ran, so the rows are judged as on success (the
    selected rows in full, a row kept by a fact as its ledger entry says); the parent row says "Saved for the call:
    no"; the earlier snapshot is gone, so G4 finds none; stderr has counts only."""
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)
    assert (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    led0 = ledger(path)
    capsys.readouterr()

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(REL, "_write_private", full)
    sh, _res = _refresh(req, path, exclude_items=[x["item_id"]])
    rows = {s["id"]: s for s in sh["sources"] if s["id"].startswith(REL.CHILD_PREFIX)}
    assert rows[x["id"]]["title"] and rows[x["id"]]["reason"] != REL.LINES["gone"]     # kept by its fact, vouched
    sel = [r for i, r in rows.items() if i != x["id"]]
    assert sel and all(r["title"] and r["reason"] != REL.LINES["gone"] for r in sel)   # this build's own rows
    assert REL.LINES["not_saved"] in _parent(sh)["reason"]
    assert not (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    assert REL.load_snapshot("", STEM, config={"features": {"evidence_store": True}}, store_path=path) is None
    assert ledger(path) == led0                     # nothing half written
    err = capsys.readouterr().err
    assert "snapshot not saved (OSError)" in err and STEM not in err and str(root) not in err


def test_a_saved_snapshot_does_not_say_not_saved(env):
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)
    sh, _res = _refresh(req, path)
    assert REL.LINES["not_saved"] not in _parent(sh)["reason"]


def test_a_held_snapshot_lock_still_rechecks_the_rows(on, monkeypatch, capsys):
    """The lock held past its wait: nothing is written, but the write-time check still runs, so a call hidden after
    the selection is blanked and every other selected row stays."""
    root, path = T.world(on)
    real = REL.select

    def select_then_hide(*a, **k):
        block = real(*a, **k)
        w = S.Store.open(path=path)
        IG.apply_request(w, {"request_id": "r-hide", "kind": "hidden_calls", "payload": {"hidden_calls": [K]}})
        w.close()
        return block
    monkeypatch.setattr(REL, "select", select_then_hide)
    monkeypatch.setattr(REL, "snap_lock", lambda *a, **k: None)
    out, sheet, gone = select_and_write(root, path)
    k_rows = {c["id"] for c in out["children"] if K in c["title"] or K in c["text"]}
    others = {c["id"] for c in out["children"]} - k_rows
    assert k_rows and k_rows <= gone
    assert others and not (others & gone)
    assert out["saved"] is False and not (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    assert "snapshot not saved (TimeoutError)" in capsys.readouterr().err


def test_a_held_snapshot_lock_blanks_a_row_this_build_did_not_select(env, monkeypatch):
    """Without the lock the ledger read may race a reconcile: a row kept by a fact is not vouched for."""
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)
    monkeypatch.setattr(REL, "snap_lock", lambda *a, **k: None)
    sh, _res = _refresh(req, path, exclude_items=[x["item_id"]])
    rows = {s["id"]: s for s in sh["sources"] if s["id"].startswith(REL.CHILD_PREFIX)}
    assert rows[x["id"]]["title"] == ""
    sel = [r for i, r in rows.items() if i != x["id"]]
    assert sel and all(r["title"] for r in sel)
    assert REL.LINES["not_saved"] in _parent(sh)["reason"]


def test_a_failure_after_the_rules_ran_still_blanks_what_they_removed(on, monkeypatch):
    """The rules removed a hidden call's items, then the ledger merge failed: those rows are still blanked."""
    root, path = T.world(on)
    real = REL.select

    def select_then_hide(*a, **k):
        block = real(*a, **k)
        w = S.Store.open(path=path)
        IG.apply_request(w, {"request_id": "r-hide", "kind": "hidden_calls", "payload": {"hidden_calls": [K]}})
        w.close()
        return block

    def broken(*a, **k):
        raise ValueError("broken ledger")
    monkeypatch.setattr(REL, "select", select_then_hide)
    monkeypatch.setattr(REL, "ledger_rules", broken)
    out, _sheet, gone = select_and_write(root, path)
    k_rows = {c["id"] for c in out["children"] if K in c["title"] or K in c["text"]}
    others = {c["id"] for c in out["children"]} - k_rows
    assert k_rows and k_rows <= gone and others and not (others & gone) and out["saved"] is False


def test_only_the_snapshot_file_failing_leaves_the_ledger_written_and_no_snapshot(env, monkeypatch):
    """The ledger is written first: when only the snapshot file fails, the ledger vouches for the rows and G4 finds
    no snapshot."""
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)
    real = REL._write_private

    def snap_fails(p, obj):
        if str(p).endswith(".evidence.json"):
            raise PermissionError(13, "Permission denied")
        return real(p, obj)
    monkeypatch.setattr(REL, "_write_private", snap_fails)
    sh, _res = _refresh(req, path)
    ids = {s["id"][len(REL.CHILD_PREFIX):] for s in sh["sources"] if s["id"].startswith(REL.CHILD_PREFIX)}
    led = ledger(path)["items"]
    assert ids and all(i in led and "removed" not in led[i] for i in ids)
    assert all(s["title"] for s in sh["sources"] if s["id"].startswith(REL.CHILD_PREFIX))
    assert not (REL.snap_dir(path) / (STEM + ".evidence.json")).exists()
    assert REL.LINES["not_saved"] in _parent(sh)["reason"]


def test_a_check_that_cannot_run_blanks_only_rows_not_selected(env, monkeypatch, capsys):
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = _fact_build(root, path, x)

    def broken(*a, **k):
        raise ValueError("broken log")
    monkeypatch.setattr(REL, "log_judge", broken)
    sh, _res = _refresh(req, path, exclude_items=[x["item_id"]])
    rows = {s["id"]: s for s in sh["sources"] if s["id"].startswith(REL.CHILD_PREFIX)}
    assert rows[x["id"]]["title"] == "" and rows[x["id"]]["reason"] == REL.LINES["gone"]
    sel = [r for i, r in rows.items() if i != x["id"]]
    assert sel and all(r["title"] for r in sel)
    assert REL.LINES["not_saved"] in _parent(sh)["reason"]
    assert "not re-checked" in capsys.readouterr().err


def test_ledger_survives_snapshot_vacuum_and_flag_off_and_goes_with_delete(env):
    root, path = T.world(env)
    _cap, sheet, _ = T.run(root, "codex", path)            # a real build: the sheet files sit in the call's sidecar folder
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    req = T.req_of(root, "codex", path, features={"evidence_store": True})
    _sh, res = _refresh(req, path, exclude_items=[x["item_id"]])     # v2 has no row of X, v1 still has it
    lp = REL.ledger_dir(path) / (STEM + ".json")
    led = ledger(path)
    assert x["item_id"] in led["items"]                  # pruned only when no sheet file of the stem holds its row
    assert led["sheet_base"] and not os.path.isabs(led["sheet_base"]) and "item_key" not in json.dumps(led)
    sheets = [p for p in Path(res["sheet"]).parent.iterdir() if ".sheet." in p.name and p.name.endswith(".json")]
    assert len([p for p in sheets if ".sheet.v" in p.name]) == 2
    st = S.Store.open(path=path)
    REL.vacuum_snapshots(st, dt.datetime(2027, 6, 1, tzinfo=dt.timezone.utc))
    assert not (REL.snap_dir(path) / (STEM + ".evidence.json")).exists() and lp.exists()
    shutil.rmtree(REL.snap_dir(path))                     # the app's flag-off handler removes snapshots/ only (S3)
    assert lp.exists()
    os.environ["LT_EVIDENCE"] = "1"
    try:
        assert cli("vacuum", "--store", path)["ok"]
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert lp.exists()                                     # the stem's folder holds its sheets: the ledger stays
    for p in sheets:
        p.unlink()
    REL.vacuum_snapshots(st)
    assert not lp.exists()                                 # the folder exists and holds no sheet file of the stem
    # an unreachable folder is not "files gone"
    REL._write_private(lp, dict(led, sheet_base="/Volumes/Offline/Northpoint/live/x/prep-" + STEM))
    REL.vacuum_snapshots(st)
    assert lp.exists()
    st.close()
    os.environ["LT_EVIDENCE"] = "1"
    try:
        out = cli("delete", "--store", path)
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert out["ok"] and not REL.ledger_dir(path).exists() and not REL.snap_dir(path).exists()
