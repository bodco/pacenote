"""PB-53 G3 S5: the built sheet files after a revoke (owner answer (a) to question 1, 25.11; spec section 16 S5).

Every fact whose sources are all removed items leaves every sheet file of the stem (.sheet.json, each
.sheet.v{n}.json, .sheet.sources.json, .sheet.md, the brief, cards, facts and agenda); a fact with another source
stays as it was. Invented data only (tests/prep_golden.py: Northpoint, clients Acme and Globex, US names)."""
import datetime as dt
import json
import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_evidence_related_pb53_s1 as T  # noqa: E402
import test_evidence_snapshot_pb53_s1 as T3  # noqa: E402

from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402
from livetips_m0.sheet import schema as SC  # noqa: E402

K = T3.K
env = T.env
ONLY_X = "Bluefin cutover waits on the IdP answer from Emily."
AGENDA_X = "Bluefin timeline with Emily"
MIXED = "Bluefin rollout plan is agreed with Sarah."
OTHER = "Northpoint renewal is due in January."


def _x_and_plain(sheet):
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item" and K in s.get("text", "") + s["title"])
    plain = next(s for s in sheet["sources"] if not REL.is_ev_row(s) and s.get("type") != "folder")
    return x, plain


def _answer(x, plain) -> str:
    fact = lambda label, text, ids: {"label": label, "text": text, "source_ids": ids, "status": "found",  # noqa: E731
                                     "keywords": ["bluefin"], "locator": {"quote": "waiting"}}
    return json.dumps({"goal": "", "blocks": {
        "overview": [fact("Bluefin cutover", ONLY_X, [x["id"]]), fact("Bluefin rollout", MIXED, [x["id"], plain["id"]]),
                     fact("Renewal", OTHER, [plain["id"]])]}})


def _build(root, path):
    """A first build (the block), a build whose answer cites X alone, X with a plain source and the plain source
    alone, then a refresh that keeps every fact: three versions of the stem hold the facts on X."""
    _cap, sheet, _ = T.run(root, "codex", path)
    x, plain = _x_and_plain(sheet)
    req = T.req_of(root, "codex", path, features={"evidence_store": True})
    res = B.build(req, emit=lambda **k: None, responder=lambda s, u: json.dumps(json.loads(_answer(x, plain))))
    assert res.get("done"), res
    sh, res = T3._refresh(req, path)
    assert any(f["text"] == ONLY_X for b in sh["blocks"] for f in b.get("facts") or [])
    return req, x, plain, res


def _files(res) -> dict:
    """Every file of the stem the build wrote (the call folder's .work/ and the call folder: .sheet.md is on top)."""
    d = Path(res["sheet"]).parent
    stem = Path(res["sheet"]).name[:-len(".sheet.json")]
    dirs = [d, d.parent] if d.name == ".work" else [d]
    return {p.name: p for x in dirs for p in sorted(x.iterdir())
            if p.is_file() and p.name.startswith(stem + ".") and not p.name.endswith(".tmp")}


def _sheets(res) -> dict:
    return {n: json.loads(p.read_text(encoding="utf-8")) for n, p in _files(res).items()
            if n.endswith(".sheet.json") or ".sheet.v" in n}


def _facts(sh) -> dict:
    return {f["text"]: f for b in sh["blocks"] for f in b.get("facts") or []}


def _hide(path, way="exclude"):
    if way == "exclude":
        os.environ["LT_EVIDENCE"] = "1"
        try:
            assert T3.cli("exclude", "--store", path, "--hidden-calls", K)["ok"]
        finally:
            os.environ.pop("LT_EVIDENCE", None)
    else:                   # the hide made with the flag off reaches the store at the first state-only pass
        st = S.Store.open(path=path)
        try:
            IG.apply_state(st, hidden_calls=[K])
        finally:
            st.close()


def _assert_clean(res, x, mixed_before=None):
    sheets = _sheets(res)
    assert len([n for n in sheets if ".sheet.v" in n]) >= 3
    for n, sh in sheets.items():
        fs = _facts(sh)
        assert ONLY_X not in fs and AGENDA_X not in fs, n
        if mixed_before is not None and n in mixed_before:
            assert fs[MIXED] == mixed_before[n], n                 # another passing source: unchanged
            assert fs[OTHER]["source_ids"]
        row = next((s for s in sh["sources"] if s["id"] == x["id"]), None)
        if row is not None:
            assert row["title"] == "" and row["reason"] == REL.LINES["gone"] and row["item_id"] == x["item_id"], n
        assert not SC.validate(sh), n
    for n, p in _files(res).items():
        txt = p.read_text(encoding="utf-8")
        assert ONLY_X not in txt and AGENDA_X not in txt, n
        assert x["title"] not in txt, n
        if x.get("reason"):
            assert x["reason"] not in txt, n
    return sheets


# ---------------------------------------------------------------- acceptance (a)

@pytest.mark.parametrize("way", ["exclude", "flag_off_then_state_pass"])
def test_a_hide_removes_every_fact_resting_only_on_its_items_from_every_sheet_file(env, way):
    root, path = T.world(env)
    _req, x, plain, res = _build(root, path)
    before = {n: _facts(sh)[MIXED] for n, sh in _sheets(res).items() if MIXED in _facts(sh)}
    assert len(before) >= 3 and ONLY_X in _files(res)[Path(res["sheet"]).name[:-5] + ".md"].read_text(encoding="utf-8")
    _hide(path, way)
    sheets = _assert_clean(res, x, before)
    latest = sheets[Path(res["sheet"]).name]
    parent = next(s for s in latest["sources"] if s["id"] == REL.PARENT_ID)
    assert parent["removed_facts"] == 1 and parent["reason"].endswith(REL.facts_line(1))
    files = _files(res)
    rep = json.loads(files[Path(res["sheet"]).name.replace(".sheet.json", ".sheet.sources.json")].read_text(encoding="utf-8"))
    prow = next(r for r in rep["sources"] if r["id"] == REL.PARENT_ID)
    assert prow["reason"] == parent["reason"] and parent["reason"] in rep["notes"]
    xrow = next(r for r in rep["sources"] if r["id"] == x["id"])
    assert xrow["title"] == "" and xrow["facts"] == 1 and xrow["used"] == "skipped"     # MIXED still cites it
    stem = Path(res["sheet"]).name[:-len(".sheet.json")]
    assert any(c.get("gist", "").endswith(OTHER) for c in json.loads(files[stem + ".cards.json"].read_text(encoding="utf-8")))


def test_every_version_is_cleaned_not_only_the_latest(env):
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    versions = [n for n, sh in _sheets(res).items() if ".sheet.v" in n and ONLY_X in _facts(sh)]
    assert len(versions) >= 2
    _hide(path)
    sheets = _sheets(res)
    for n in versions:
        assert ONLY_X not in _facts(sheets[n]) and MIXED in _facts(sheets[n])
        assert next(s for s in sheets[n]["sources"] if s["id"] == REL.PARENT_ID)["removed_facts"] == 1


@pytest.mark.parametrize("vacuumed", [False, True])
def test_ledger_sequence_x_kept_without_selection_then_k_hidden(env, vacuumed):
    """7.5: X kept by a refresh that does not select it, then K hidden; also after the snapshot's 30-day vacuum."""
    root, path = T.world(env)
    req, x, _plain, _res = _build(root, path)
    sh, res = T3._refresh(req, path, exclude_items=[x["item_id"]])        # "Rebuilt only": X not selected
    assert ONLY_X in _facts(sh) and x["item_id"] not in {i["item_id"] for i in T3.snap(path)["items"]}
    if vacuumed:
        st = S.Store.open(path=path)
        REL.vacuum_snapshots(st, dt.datetime(2027, 6, 1, tzinfo=dt.timezone.utc))
        st.close()
        assert not (REL.snap_dir(path) / (T3.STEM + ".evidence.json")).exists()
    _hide(path)
    _assert_clean(res, x)
    assert T3.ledger(path)["items"][x["item_id"]].get("removed")


def test_the_rewrite_makes_no_network_or_model_request_and_is_idempotent(env, monkeypatch):
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    calls = []

    def refuse(*a, **k):
        calls.append(a)
        raise OSError("network blocked in this test")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(B, "run_claude", lambda *a, **k: calls.append("model") or ("", {}))
    monkeypatch.setattr(B, "find_claude", lambda *a, **k: calls.append("model") or None)
    _hide(path)
    _assert_clean(res, x)
    snap1 = {n: (p.read_bytes(), p.stat().st_mtime_ns) for n, p in _files(res).items()}
    st = S.Store.open(path=path)
    try:
        rep = REL.reconcile_snapshots(st)
        assert rep["sheet_facts"] == 0                          # read once more after the clean's writes: nothing to do
        base = os.path.join(str(root), T3.ledger(path)["sheet_base"])
        tomb = {REL.CHILD_PREFIX + i for i, e in T3.ledger(path)["items"].items() if "removed" in e}
        assert REL.clean_sheet_files(base, tomb) == 0           # the cleaner itself on clean files
    finally:
        st.close()
    assert {n: (p.read_bytes(), p.stat().st_mtime_ns) for n, p in _files(res).items()} == snap1
    assert calls == []


def test_a_refresh_after_the_hide_keeps_the_facts_out(env):
    """The build side: a refresh keeps the old sheet's facts; with the hide only in the log (the pass holds the
    lock), the write-time check tombstones X and the new version is written without its facts; the next
    reconcile cleans the older versions."""
    root, path = T.world(env)
    req, x, _plain, res = _build(root, path)
    st = S.Store.open(path=path)
    lk = st.project_lock(1.0)
    try:
        os.environ["LT_EVIDENCE"] = "1"
        try:
            assert T3.cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "queued"
        finally:
            os.environ.pop("LT_EVIDENCE", None)
    finally:
        lk.close()
        st.close()
    sh, res2 = T3._refresh(req, path)
    assert ONLY_X not in _facts(sh) and MIXED in _facts(sh)
    assert next(s for s in sh["sources"] if s["id"] == REL.PARENT_ID)["removed_facts"] == 1
    assert ONLY_X not in _files(res2)[Path(res2["sheet"]).name[:-5] + ".md"].read_text(encoding="utf-8")
    assert any(ONLY_X in _facts(s) for s in _sheets(res2).values())          # older versions: until the pass
    _hide(path)
    _assert_clean(res2, x)


def test_flag_off_changes_no_sheet_file(env):
    root, path = T.world(env)
    _req, _x, _plain, res = _build(root, path)
    snap1 = {n: p.read_bytes() for n, p in _files(res).items()}
    assert T3.cli("exclude", "--store", path, "--hidden-calls", K)["ok"] is False         # the CLI refuses
    assert {n: p.read_bytes() for n, p in _files(res).items()} == snap1


def test_an_unreachable_sheet_folder_is_tried_again(env):
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    d = Path(res["sheet"]).parent.parent                   # the call folder (the sheet sits in its .work/)
    moved = d.with_name(d.name + "-away")
    d.rename(moved)                                         # a volume not mounted: the folder is not there
    _hide(path)
    assert "sheets_sig" not in T3.ledger(path)
    moved.rename(d)
    st = S.Store.open(path=path)
    try:
        assert REL.reconcile_snapshots(st)["sheet_facts"] == 1
    finally:
        st.close()
    _assert_clean(res, x)


def test_a_failing_sheet_write_never_stops_the_reconcile_and_is_retried(env, monkeypatch, capsys):
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    real = B._write_json

    def broken(p, obj):
        if ".sheet." in os.path.basename(p) and p.endswith(".json") and ".request." not in p:
            raise PermissionError("read-only sheet folder")
        return real(p, obj)
    monkeypatch.setattr(B, "_write_json", broken)
    st = S.Store.open(path=path)
    try:
        IG.apply_state(st, hidden_calls=[K])            # the reconcile runs inside: it must go through
        assert not st.meta("snapshot_reconcile")         # no reconcile failure recorded
    finally:
        st.close()
    led = T3.ledger(path)
    assert led["items"][x["item_id"]].get("removed") and "sheets_sig" not in led       # tombstone written, retry due
    assert "not cleaned (PermissionError)" in capsys.readouterr().err
    monkeypatch.setattr(B, "_write_json", real)
    st = S.Store.open(path=path)
    try:
        assert REL.reconcile_snapshots(st)["sheet_facts"] == 1
    finally:
        st.close()
    _assert_clean(res, x)


def test_a_sheet_written_between_the_read_and_the_write_is_not_overwritten(tmp_path, monkeypatch):
    from livetips_m0 import call_layout as CL
    base = _hand_sheet(tmp_path)
    p = CL.sidecar(base, ".sheet.json")
    real = REL._mtime
    seen = {"n": 0}

    def later(q):
        if q == p:
            seen["n"] += 1
            if seen["n"] > 1:               # the second look (before the write) sees another writer's file
                return -1
        return real(q)
    monkeypatch.setattr(REL, "_mtime", later)
    before = p.read_bytes()
    assert REL.clean_sheet_files(base, {"s-ev-aaaa", "s-ev-bbbb"}) is None
    assert p.read_bytes() == before
    monkeypatch.setattr(REL, "_mtime", real)
    assert REL.clean_sheet_files(base, {"s-ev-aaaa", "s-ev-bbbb"}) == 2 and ONLY_X not in p.read_text(encoding="utf-8")


def test_a_rewritten_sheet_fixture_matches_the_swift_decode_check(env):
    """The CoreChecks decode test reads a sheet the rewrite produced: its parent and blank child rows have the keys
    the app decodes (id, n, type, title, access, used) and removed_facts."""
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    _hide(path)
    sh = _sheets(res)[Path(res["sheet"]).name]
    row = next(s for s in sh["sources"] if s["id"] == x["id"])
    parent = next(s for s in sh["sources"] if s["id"] == REL.PARENT_ID)
    for s in (row, parent):
        assert {"id", "n", "type", "title", "access", "used"} <= set(s)
    assert set(row) - {"id", "n", "type", "title", "access", "used", "reason", "why", "parent", "auto", "item_id",
                       "item_kind", "size_tokens", "chars", "pass"} == set()
    assert isinstance(parent["removed_facts"], int)


# ---------------------------------------------------------------- the cleaner on hand-made files

def _fx(i, t, ids, **k):
    return dict({"id": i, "text": t, "source_ids": ids, "status": "found", "label": "Bluefin", "keywords": ["bluefin"]}, **k)


def _hand_sheet(tmp_path):
    """A call folder with a sheet whose agenda, a replaced fact (`was`), a refresh's gone_facts and diff ids rest on
    removed items only; written through the build's own writers."""
    from livetips_m0 import call_layout as CL
    from livetips_m0.sheet import derive as D
    base = str(tmp_path / "Northpoint" / "live" / "2026-11-17-acme-weekly-status" / "prep-2026-11-17-1000-acme-weekly-status")
    ev = lambda i, n, t, r: {"id": "s-ev-" + i, "n": n, "type": "evidence_item", "title": t, "reason": r,  # noqa: E731
                             "item_id": i, "parent": "s-evidence", "access": "ok", "used": "full", "path": "live/x.md"}
    sheet = {"id": "sheet-1", "title": "Meeting Sheet: Acme weekly status", "language": "en",
             "blocks": [{"type": "agenda", "title": "Agenda", "order": 1, "facts": [_fx("f-ag-1", AGENDA_X, ["s-ev-aaaa"])]},
                        {"type": "overview", "title": "Overview", "order": 2,
                         "facts": [_fx("f-ov-1", "Bluefin owner is David.", ["s1"], was=ONLY_X),
                                   _fx("f-ov-2", ONLY_X, ["s-ev-aaaa", "s-ev-bbbb"]),
                                   _fx("f-ov-3", "Readiness gap.", [])]}],
             "sources": [{"id": "s1", "n": 1, "type": "file", "title": "acme notes", "access": "ok", "used": "full"},
                         ev("aaaa", 2, "Project memory: tech sync", "linked to item 13"),
                         ev("bbbb", 3, "Project memory: tech sync 2", "said on Nov 12"),
                         {"id": "s-evidence", "n": 4, "type": "evidence", "title": REL.PARENT_TITLE, "access": "ok",
                          "used": "full", "reason": "Project memory: 2 related items."}],
             "gone_facts": [{"id": "f-ov-9", "block": "overview", "label": "", "text": ONLY_X}],
             "diff": {"new": ["f-ag-1"], "changed": ["f-ov-1"], "gone": ["f-ov-9"]}}
    for n in (1, 2):
        B._write_json(str(CL.sidecar(base, ".sheet.v{}.json".format(n))), sheet)
    B._write_json(str(CL.sidecar(base, ".sheet.json")), sheet)
    asker = type("A", (), {"model": "", "tokens": 0, "usd": 0})()
    B._write_json(str(CL.sidecar(base, ".sheet.sources.json")),
                  B.report(sheet, [], ["Project memory: 2 related items."], asker, {}, 0))
    CL.sidecar(base, ".sheet.md").write_text(D.render_md(sheet), encoding="utf-8")
    D.derive(sheet, base)
    return base


def test_the_cleaner_removes_the_agenda_gone_facts_was_and_diff_traces(tmp_path):
    from livetips_m0 import call_layout as CL
    base = _hand_sheet(tmp_path)
    tomb = {"s-ev-aaaa", "s-ev-bbbb"}
    assert CL.sidecar(base, ".agenda.json").exists()
    assert REL.clean_sheet_files(base, tomb) == 2          # the agenda fact and f-ov-2, counted once over three files
    for v in (".sheet.json", ".sheet.v1.json", ".sheet.v2.json"):
        sh = json.loads(CL.sidecar(base, v).read_text(encoding="utf-8"))
        assert {f["id"] for b in sh["blocks"] for f in b["facts"]} == {"f-ov-1", "f-ov-3"}   # no source_ids: stays
        assert "was" not in next(f for b in sh["blocks"] for f in b["facts"] if f["id"] == "f-ov-1")
        assert sh["gone_facts"] == [] and sh["diff"] == {"new": [], "changed": ["f-ov-1"], "gone": []}
    assert not CL.sidecar(base, ".agenda.json").exists()   # left empty: removed, as the build writes none then
    for suf in (".sheet.json", ".sheet.v1.json", ".sheet.sources.json", ".sheet.md", ".brief.md", ".cards.json",
                ".facts.json"):
        txt = CL.sidecar(base, suf).read_text(encoding="utf-8")
        assert ONLY_X not in txt and AGENDA_X not in txt and "tech sync" not in txt and "item 13" not in txt, suf
    rep = json.loads(CL.sidecar(base, ".sheet.sources.json").read_text(encoding="utf-8"))
    assert next(r for r in rep["sources"] if r["id"] == REL.PARENT_ID)["reason"].endswith(REL.facts_line(2))
    assert REL.clean_sheet_files(base, tomb) == 0
    sh = json.loads(CL.sidecar(base, ".sheet.json").read_text(encoding="utf-8"))
    parent = next(s for s in sh["sources"] if s["id"] == REL.PARENT_ID)
    assert parent["removed_facts"] == 2 and parent["reason"].count("removed with") == 1   # the second run adds none


def test_a_pm_edited_fact_resting_only_on_a_removed_item_is_removed_too(tmp_path):
    """The owner's answer (a) says every fact; an edited copy keeps the item's content, so it goes as well."""
    from livetips_m0 import call_layout as CL
    base = _hand_sheet(tmp_path)
    p = CL.sidecar(base, ".sheet.json")
    sh = json.loads(p.read_text(encoding="utf-8"))
    sh["blocks"][1]["facts"][1]["status"] = "edited"
    B._write_json(str(p), sh)
    REL.clean_sheet_files(base, {"s-ev-aaaa", "s-ev-bbbb"})
    assert ONLY_X not in p.read_text(encoding="utf-8")


# ---------------------------------------------------------------- fix round 1 (review of 28.11)

def test_a_sheet_a_build_writes_during_the_clean_is_cleaned_by_the_next_reconcile(env, monkeypatch):
    """The signature kept is the one taken before the read: a version a concurrent build writes while the clean runs
    (it passed write_snapshot before the tombstone) is not recorded as seen, so the next reconcile cleans it."""
    root, path = T.world(env)
    _req, x, _plain, res = _build(root, path)
    latest = Path(res["sheet"])
    dirty = json.loads(latest.read_text(encoding="utf-8"))          # before the hide: holds ONLY_X
    real = REL.clean_sheet_files

    def with_build(base, tomb):
        n = real(base, tomb)
        B._write_json(str(latest.with_name(latest.name.replace(".sheet.json", ".sheet.v99.json"))), dirty)
        B._write_json(str(latest), dirty)
        return n
    monkeypatch.setattr(REL, "clean_sheet_files", with_build)
    _hide(path)
    monkeypatch.setattr(REL, "clean_sheet_files", real)
    assert any(ONLY_X in _facts(sh) for sh in _sheets(res).values())
    st = S.Store.open(path=path)
    try:
        assert REL.reconcile_snapshots(st)["sheet_facts"] >= 1
    finally:
        st.close()
    assert not [n for n, sh in _sheets(res).items() if ONLY_X in _facts(sh)]
    reads = []
    monkeypatch.setattr(REL, "clean_sheet_files", lambda b, t: reads.append(b) or real(b, t))
    for _ in range(3):          # one pass reads again after its own writes, then the signature holds
        st = S.Store.open(path=path)
        try:
            assert REL.reconcile_snapshots(st)["sheet_facts"] == 0
        finally:
            st.close()
    assert len(reads) <= 1


def test_a_kept_fact_in_conflict_with_a_removed_fact_is_left_valid(env):
    """conflict_with never names a removed fact; a conflict left with no partner is needs_check (as the build
    marks one), and a Refresh after the clean still builds."""
    root, path = T.world(env)
    req, _x, _plain, res = _build(root, path)
    p = Path(res["sheet"])
    sh = json.loads(p.read_text(encoding="utf-8"))
    fs = _facts(sh)
    a, b = fs[ONLY_X], fs[OTHER]
    a["conflict_with"], b["conflict_with"] = [b["id"]], [a["id"]]
    a["status"] = b["status"] = "conflict"
    assert not SC.validate(sh), SC.validate(sh)[:5]
    B._write_json(str(p), sh)
    _hide(path)
    after = json.loads(p.read_text(encoding="utf-8"))
    assert not SC.validate(after), SC.validate(after)[:5]
    kept = _facts(after)[OTHER]
    assert "conflict_with" not in kept and kept["status"] == "needs_check"
    _sh2, res2 = T3._refresh(req, path)
    assert res2.get("done"), res2


def test_a_refresh_that_drops_a_conflict_partner_writes_a_valid_sheet(env):
    """The build side (drop_facts at write time, the hide only in the log): the new version holds no link to the
    dropped fact."""
    root, path = T.world(env)
    req, _x, _plain, res = _build(root, path)
    p = Path(res["sheet"])
    sh = json.loads(p.read_text(encoding="utf-8"))
    fs = _facts(sh)
    a, b = fs[ONLY_X], fs[OTHER]
    a["conflict_with"], b["conflict_with"] = [b["id"]], [a["id"]]
    a["status"] = b["status"] = "conflict"
    B._write_json(str(p), sh)
    st = S.Store.open(path=path)
    lk = st.project_lock(1.0)
    try:
        os.environ["LT_EVIDENCE"] = "1"
        try:
            assert T3.cli("exclude", "--store", path, "--hidden-calls", K)["status"] == "queued"
        finally:
            os.environ.pop("LT_EVIDENCE", None)
    finally:
        lk.close()
        st.close()
    sh2, res2 = T3._refresh(req, path)
    assert res2.get("done"), res2
    assert ONLY_X not in _facts(sh2) and not SC.validate(sh2), SC.validate(sh2)[:5]
    assert a["id"] not in (_facts(sh2)[OTHER].get("conflict_with") or [])


def test_a_stale_fact_whose_newer_fact_was_removed_is_no_longer_hidden_behind_it(tmp_path):
    """superseded_by never names a removed fact: it moves to a newer fact that is left, else it goes and the older
    value is needs_check (the PM checks it; it is not shown as the current value on its own word)."""
    from livetips_m0 import call_layout as CL
    base = _hand_sheet(tmp_path)
    p = CL.sidecar(base, ".sheet.json")
    sh = json.loads(p.read_text(encoding="utf-8"))
    ov = sh["blocks"][1]["facts"]
    ov.append(_fx("f-ov-4", "Bluefin cutover is in March.", ["s1"], status="stale", checked_at="2026-11-01",
                  conflict_with=["f-ov-2"], superseded_by="f-ov-2"))
    ov.append(_fx("f-ov-5", "Bluefin cutover is in May.", ["s1"], checked_at="2026-11-01"))
    ov.append(_fx("f-ov-6", "Bluefin cutover is in April.", ["s1"], status="stale", checked_at="2026-11-01",
                  conflict_with=["f-ov-2", "f-ov-5"], superseded_by="f-ov-2"))
    B._write_json(str(p), sh)
    REL.clean_sheet_files(base, {"s-ev-aaaa", "s-ev-bbbb"})
    after = json.loads(p.read_text(encoding="utf-8"))
    fs = {f["id"]: f for b in after["blocks"] for f in b["facts"]}
    assert "f-ov-2" not in fs
    for f in fs.values():                       # the hand sheet is not a full schema sheet: the links checked here
        assert set(f.get("conflict_with") or []) <= set(fs) and f.get("superseded_by", "f-ov-5") in fs, f["id"]
    assert "superseded_by" not in fs["f-ov-4"] and "conflict_with" not in fs["f-ov-4"]
    assert fs["f-ov-4"]["status"] == "needs_check"
    assert fs["f-ov-6"]["superseded_by"] == "f-ov-5" and fs["f-ov-6"]["conflict_with"] == ["f-ov-5"]
    assert fs["f-ov-6"]["status"] == "stale"


def test_a_link_to_a_fact_kept_in_this_file_stays_when_another_file_removed_that_id():
    """The removed ids are collected over every version; a link is dropped only where that fact is gone."""
    sh = {"blocks": [{"type": "overview", "facts": [
        _fx("f-1", "A.", ["s1"], status="conflict", conflict_with=["f-2"]),
        _fx("f-2", "B.", ["s-ev-aaaa", "s1"], status="conflict", conflict_with=["f-1"])]}], "sources": []}
    REL.drop_traces(sh, {("f-2", "B.")}, {"B."})
    assert sh["blocks"][0]["facts"][0]["conflict_with"] == ["f-2"]
    assert sh["blocks"][0]["facts"][0]["status"] == "conflict"
