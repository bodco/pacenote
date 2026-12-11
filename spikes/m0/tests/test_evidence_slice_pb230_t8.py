"""PB-122 graph-T8 (PB-56 section 7, 11.5): the slice loader, `evidence/slice.py`.

Failing first: the module does not exist on the base. The proof of the row: the G0 small set (gold v2, the recorded
extraction fixture, the C store) is turned into a viewer's slice by a fake server (the exporter below stands in for
graph-T6, which is not merged here), loaded into a temporary G2 file, and every covered gold question asked in live mode
answers the same on the slice as on the full store. Then the delta, removal, atomicity and dedupe rules.
Invented data only (Mike, Emily, Acme, Globex)."""
import gzip
import hashlib
import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

from livetips_m0.evidence import extract as EX
from livetips_m0.evidence import iface as IF
from livetips_m0.evidence import search as SE

G0 = Path(__file__).resolve().parents[1] / "bench" / "g0"
KINDS = ("snippet", "claim", "edge")
BIG = dict(k=100000, chars=0, ms=0)


def slice_mod():
    from livetips_m0.evidence import slice as SL
    return SL


# ---------------------------------------------------------------- the fake server: a viewer's slice of a G2 store

def export_slice(st, scope, exclude=(), seq=10, cited_only=False):
    """What graph-T6 does for one viewer, on a G2 store: only rows that pass for the scope, as NDJSON dicts.
    cited_only: only snippets that an evidence or a name row cites (PB-56 7.2), as the real slice holds."""
    SE.prepare(st, scope, None, exclude)
    lines, snips = [], []
    pas = st.q("SELECT sn.*, rv.id AS rev, rv.valid_from, rv.valid_to, rv.extractor, rv.content_hash, s.id AS sid,"
               " s.kind AS skind, s.title, s.origin AS sorigin, s.call_key FROM snippet sn JOIN _snip x ON x.sid=sn.id"
               " AND x.cls='pass' AND x.tok=1 JOIN revision rv ON rv.id=sn.revision_id JOIN source s ON s.id=rv.source_id"
               " ORDER BY sn.id")
    ok = {r["id"]: ("r%d" % r["rev"], r["ord"]) for r in pas}
    for r in pas:
        snips.append((("r%d" % r["rev"], r["ord"]), {"snippet": {
            "run_id": "r%d" % r["rev"], "owner_id": "u-mike", "call_id": r["call_key"] or "", "object_id": "o%d" % r["sid"],
            "object_kind": r["skind"], "object_rev": 1, "extractor_id": r["extractor"] or "x1", "content_hash": r["content_hash"],
            "ord": r["ord"], "text": r["text"], "locator": json.loads(r["locator"]), "heading": r["heading"],
            "said_at": r["said_at"], "valid_from": r["valid_from"], "valid_to": r["valid_to"], "speaker": r["speaker"],
            "client_set": r["client_set"], "title": r["title"], "origin_class": r["sorigin"],
            "marks": [{"kind": m["kind"], "pos": m["pos"], "name": m["name"]}
                      for m in st.q("SELECT * FROM snippet_mark WHERE snippet_id=?", (r["id"],))]}}))
    claims = st.q("SELECT cl.* FROM claim cl JOIN _claim x ON x.id=cl.id")
    edges = st.q("SELECT e.* FROM edge e JOIN _edge x ON x.id=e.id")
    need = set()
    for c in claims:
        need |= {c["subject_id"], c["said_by"]}
    for e in edges:
        need |= {e["src_id"], e["dst_id"]}
    for ev in st.q("SELECT said_by FROM evidence"):
        need.add(ev["said_by"])
    names = []
    for a in st.q("SELECT a.*, s.snippet_id FROM alias a JOIN alias_seen s ON s.alias_norm=a.alias_norm"
                  " AND s.entity_id=a.entity_id WHERE a.origin='llm' AND a.status<>'rejected'"):
        if a["snippet_id"] in ok:
            need.add(a["entity_id"])
            run, ordn = ok[a["snippet_id"]]
            names.append({"entity_id": a["entity_id"], "alias_norm": a["alias_norm"], "name": a["alias_norm"], "run_id": run,
                          "ord": ordn, "said_at": "2026-01-01T00:00:00Z"})
    for o in st.q("SELECT * FROM pm_override WHERE target='entity'"):
        need |= set(SE.resolve_key(st, o["target_key"])) | set(SE.resolve_key(st, o["value"] or ""))
    need.discard(None)
    for e in st.q("SELECT * FROM entity"):
        if e["id"] in need:
            lines.append({"entity": {"id": e["id"], "type": e["type"], "name": e["name"], "client": e["client"],
                                     "status": e["status"], "origin": "llm", "merged_into": None}})
    lines += [{"name": n} for n in names]
    for o in st.q("SELECT * FROM pm_override"):
        # the server resolves alias keys (notion:<page>) to entity ids before it writes an override line
        keys = SE.resolve_key(st, o["target_key"]) if o["target"] == "entity" else [o["target_key"]]
        vals = SE.resolve_key(st, o["value"] or "") if o["field"] == "supersede" else [o["value"]]
        for k in keys:
            lines.append({"override": {"target": o["target"], "target_key": k, "field": o["field"],
                                       "value": vals[0] if vals else None, "at": o["at"], "via": o["via"]}})
    for c in claims:
        lines.append({"claim": {"subject": c["subject_id"], "predicate": c["predicate"], "modality": c["modality"],
                                "nkey": c["nkey"], "value": c["value"], "said_by": c["said_by"], "said_at": c["said_at"],
                                "due": c["due"], "status": c["status"], "confidence": c["confidence"],
                                "client_set": c["client_set"]}})
        for ev in st.q("SELECT * FROM evidence WHERE target='claim' AND target_id=?", (c["id"],)):
            if ev["snippet_id"] in ok:
                run, ordn = ok[ev["snippet_id"]]
                lines.append({"evidence": {"target": "claim", "key": c["nkey"], "run_id": run, "ord": ordn,
                                           "quote": ev["quote"], "q_start": ev["q_start"], "q_end": ev["q_end"],
                                           "said_by": ev["said_by"], "value": c["value"]}})
    for e in edges:
        key = "|".join([e["src_id"], e["rel"], e["dst_id"], e["modality"]])
        lines.append({"edge": {"src": e["src_id"], "rel": e["rel"], "dst": e["dst_id"], "modality": e["modality"],
                               "status": e["status"], "confidence": e["confidence"], "first_said_at": e["first_said_at"],
                               "last_said_at": e["last_said_at"], "client_set": e["client_set"]}})
        for ev in st.q("SELECT * FROM evidence WHERE target='edge' AND target_id=?", (e["id"],)):
            if ev["snippet_id"] in ok:
                run, ordn = ok[ev["snippet_id"]]
                lines.append({"evidence": {"target": "edge", "key": key, "run_id": run, "ord": ordn, "quote": ev["quote"],
                                           "q_start": ev["q_start"], "q_end": ev["q_end"], "said_by": ev["said_by"]}})
    cited = {(x[kind]["run_id"], x[kind]["ord"]) for x in lines for kind in ("evidence", "name") if kind in x}
    lines = [s for key, s in snips if not cited_only or key in cited] + lines
    labels = sorted(set(st.meta_json("label_universe", []) or []))
    head = {"header": {"seq": seq, "full": True, "sel_hash": "h1", "fold_version": 1, "rules_versions": ["g2-s1"],
                       "generated_at": "2026-12-01T00:00:00Z", "items": len(lines), "truncated": False,
                       "client_list": labels, "members": []}}
    return [head] + lines


def answer(st, q, scope, exclude=()):
    """What a covered question returns, as the tip path needs it: kind, text, quotes and value (never ids or uris)."""
    res = SE.search(st, q, scope=scope, exclude=exclude, kinds=KINDS, mode="live", budget=SE.Budget(**BIG))
    out = set()
    for i in res["items"]:
        quotes = tuple(sorted((x["quote"], x["said_at"]) for x in i.get("quotes") or []))
        out.add((i["kind"], i.get("text"), quotes, i.get("value") if i["kind"] == "claim" else None,
                 i.get("why") if i["kind"] == "edge" else None))
    return out


# ---------------------------------------------------------------- the proof: G0 small set, sqlite vs slice

@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("g0_run_t8", G0 / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def small(bench, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("t8")
    with bench.store_env(tmp):
        ctx = bench.build_v2(tmp / "v2", bench.load_gold(), bench.load_gold(bench.GOLD2), scale=False)
        ctx["gold_sha256"] = hashlib.sha256(Path(bench.GOLD2).read_bytes()).hexdigest()
        bench.replay_fixture(ctx, bench.EXTRACT, small=True)
        ctx["tmp"] = tmp
        yield ctx
        ctx["store"].close()


def found_facts(bench, st, row, scope, exclude=(), kinds=KINDS):
    """The gold facts of a row that the live tip path finds in its normal budget (what judge() counts as found)."""
    res = SE.search(st, row["q"], scope=scope, exclude=exclude, kinds=kinds, mode="live", budget=SE.Budget(k=6, ms=0))
    return {i for i, f in enumerate(row.get("expect") or [])
            if any(bench.has_phrase(bench.item_text(it), f["any"]) for it in res["items"])}


def gold_run(bench, small, tmp_path, cited_only):
    """Every gold row through the full store and through the viewer's slice; the counts of what was covered."""
    SL = slice_mod()
    gold2 = bench.load_gold(bench.GOLD2)
    full, excl = small["store"], small["pm_excluded"]
    kinds = ("claim", "edge") if cited_only else KINDS
    n = {"rows": 0, "covered": 0, "scoped": 0, "with_graph": 0, "snippets": 0, "slice_snippets": 0}
    slices = {}
    try:
        for row in gold2["rows"]:
            scope = bench.scope_of(small, row)
            key = json.dumps(scope, sort_keys=True, default=str)
            if key not in slices:
                lines = export_slice(full, scope, excl, cited_only=cited_only)
                slices[key] = SL.load_slice(lines, workdir=tmp_path)
                n["snippets"] += sum("snippet" in x for x in export_slice(full, scope, excl))
                n["slice_snippets"] += slices[key].one("SELECT count(*) FROM snippet")[0]
            on_slice = slices[key]
            want = answer(full, row["q"], scope, excl)
            visible = {r[0] for r in full.q("SELECT sn.text FROM snippet sn JOIN _snip x ON x.sid=sn.id"
                                            " WHERE x.cls='pass' AND x.tok=1")}
            n["rows"] += 1
            # claims and edges: exactly the full store's, with quotes and values. The server already applied the viewer's
            # scope and exclusions, so the unscoped read is the tip path of M2; the local client-scope check on the marks
            # (defense in depth) takes nothing away and adds nothing. A snippet on the slice is one the full store shows
            # this viewer too (rank order differs: the slice is a smaller corpus), so no row comes from nowhere.
            for sc in (None, scope):
                got = answer(on_slice, row["q"], sc)
                assert {g for g in got if g[0] != "snippet"} == {w for w in want if w[0] != "snippet"}, row["id"]
                assert {g[1] for g in got if g[0] == "snippet"} <= visible, row["id"]
            found = found_facts(bench, full, row, scope, excl, kinds)
            if not found:
                continue
            n["covered"] += 1
            n["scoped"] += scope is not None
            n["with_graph"] += any(w[0] != "snippet" for w in want)
            for sc in (None, scope):
                assert found <= found_facts(bench, on_slice, row, sc, (), kinds), (row["id"], found)
    finally:
        for st in slices.values():
            SL.wipe(st)
    return n


def test_live_lookup_on_the_loaded_slice_answers_the_covered_gold_questions(bench, small, tmp_path):
    n = gold_run(bench, small, tmp_path, cited_only=False)
    print("G0 small, slice with every passing snippet:", n)
    assert n["covered"] >= 10 and n["scoped"] >= 3 and n["with_graph"] >= 3, n


def test_the_same_with_only_the_snippets_a_row_cites(bench, small, tmp_path):
    """PB-56 7.2: the real slice holds only snippets cited by an evidence or a name row. Facts the graph answers (claims
    and edges, with their quotes) are still answered; a fact only plain text holds is the `retrieve live` fallback's."""
    n = gold_run(bench, small, tmp_path, cited_only=True)
    print("G0 small, slice with cited snippets only:", n)
    assert n["covered"] >= 3 and n["with_graph"] >= 3 and 0 < n["slice_snippets"] < n["snippets"], n


def test_the_slice_file_is_a_plain_g2_store_and_is_wiped(bench, small, tmp_path):
    SL = slice_mod()
    st = SL.load_slice(export_slice(small["store"], None, small["pm_excluded"]), workdir=tmp_path)
    path = Path(st.path)
    assert isinstance(st, IF.EvidenceStore) and path.parent == tmp_path and path.exists()
    assert st.one("SELECT count(*) FROM snippet")[0] > 0 and st.one("SELECT count(*) FROM snippet WHERE vec IS NOT NULL")[0] == 0
    assert st.one("SELECT count(*) FROM source WHERE uri NOT LIKE 'server:%'")[0] == 0
    meta = SL.info(st)
    assert meta["loaded"] and meta["seq"] == 10 and meta["full"] is True and meta["truncated"] is False
    SL.wipe(st)
    assert list(tmp_path.iterdir()) == []


def test_the_extraction_catalog_over_the_slice_holds_its_entities(bench, small, tmp_path):
    """The dedupe hint (PB-52 8.3): a segment that mentions a slice entity gets it in its catalog, for the label that
    may see it."""
    SL = slice_mod()
    st = SL.load_slice(export_slice(small["store"], None, small["pm_excluded"]), workdir=tmp_path)
    try:
        ents = st.q("SELECT en.id, en.name FROM entity en WHERE en.type<>'task' AND length(en.name) > 4 AND EXISTS"
                    " (SELECT 1 FROM claim cl WHERE cl.subject_id=en.id) LIMIT 40")
        got = set()
        for e in ents:
            for label in [""] + list(SL.info(st)["client_list"]):
                view = {"label": label, "snippets": [{"text": "We talked about {} again today.".format(e["name"])}]}
                got |= {c["id"] for c in SL.catalog(st, view)}
        assert got and got <= {r[0] for r in st.q("SELECT id FROM entity")}
    finally:
        SL.wipe(st)


def test_the_catalog_names_an_entity_for_the_client_that_may_see_it(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        view = {"label": "acme", "snippets": [{"text": "Is the Orion rollout still on for Friday?"}]}
        assert [c["id"] for c in SL.catalog(st, view)] == ["e-orion"]
    finally:
        SL.wipe(st)


# ---------------------------------------------------------------- the delta and the removals, on a small invented slice

def head(seq, full=True, **kw):
    h = {"seq": seq, "full": full, "sel_hash": "h%d" % seq, "fold_version": 1, "rules_versions": ["g2-s1"],
         "generated_at": "2026-12-0%dT00:00:00Z" % min(seq, 9), "items": 0, "truncated": False,
         "client_list": ["acme", "globex"], "members": [{"user_id": "u-mike", "name": "Mike"}]}
    h.update(kw)
    return {"header": h}


def run_lines(run, owner, call, obj, text, ent, name, value, said="2026-11-20T10:00:00Z", extractor="x1", client="acme",
              valid_to=None, named="2026-11-20T10:00:00Z", key=None):
    """One run: a snippet, an entity named in it, a claim about that entity quoted from it."""
    q = value
    a = text.index(q)
    key = key or "e-%s|status|statement|%s" % (ent, run)
    return [
        {"snippet": {"run_id": run, "owner_id": owner, "call_id": call, "object_id": obj, "object_kind": "transcript",
                     "object_rev": 1, "extractor_id": extractor, "content_hash": "c" + run, "ord": 0, "text": text,
                     "locator": {"lines": [1, 2]}, "said_at": said, "valid_from": said, "valid_to": valid_to,
                     "client_set": client, "marks": [{"kind": "path", "pos": 0, "name": client}]}},
        {"entity": {"id": "e-" + ent, "type": "topic", "name": name, "origin": "llm"}},
        {"name": {"entity_id": "e-" + ent, "alias_norm": name.lower(), "name": name, "run_id": run, "ord": 0, "said_at": named}},
        {"claim": {"subject": "e-" + ent, "predicate": "status", "modality": "statement", "nkey": key, "value": value,
                   "said_at": said, "status": "accepted", "client_set": client}},
        {"evidence": {"target": "claim", "key": key, "run_id": run, "ord": 0, "quote": q, "q_start": a, "q_end": a + len(q),
                      "value": value}},
    ]


MIKE = ("r1", "u-mike", "call-1", "o1", "Mike said the Orion rollout moves to Friday for Acme.", "orion", "Orion", "moves to Friday")
EMILY = ("r2", "u-emily", "call-2", "o2", "Emily confirmed the Zephyr budget is approved at Globex.", "zephyr", "Zephyr", "budget is approved",
         "2026-11-20T10:00:00Z", "x1", "globex")
MIKE2 = ("r3", "u-mike", "call-1", "o1", "Mike said the Orion rollout moves to Monday for Acme.", "orion", "Orion", "moves to Monday")


def full_slice(seq, runs, **kw):
    lines = [head(seq, **kw)]
    for r in runs:
        lines += run_lines(*r)
    return lines


def dump(st):
    """The rows of a file by natural keys (no ids, no uris)."""
    q = lambda sql: sorted(tuple(r) for r in st.q(sql))    # noqa: E731
    return {
        "snippets": q("SELECT sr.run_id, sn.ord, sn.text FROM snippet sn JOIN slice_run sr ON sr.revision_id=sn.revision_id"),
        "claims": q("SELECT nkey, value, status FROM claim"),
        "evidence": q("SELECT cl.nkey, sr.run_id, sn.ord, ev.quote FROM evidence ev JOIN claim cl ON cl.id=ev.target_id"
                      " JOIN snippet sn ON sn.id=ev.snippet_id JOIN slice_run sr ON sr.revision_id=sn.revision_id"
                      " WHERE ev.target='claim'"),
        "entities": q("SELECT id, name FROM entity"),
        "aliases": q("SELECT entity_id, alias_norm FROM alias"),
        "seen": q("SELECT entity_id, alias_norm FROM alias_seen"),
        "fts": q("SELECT sn.text FROM snippet_fts f JOIN snippet sn ON sn.id=f.rowid WHERE snippet_fts MATCH"
                 " 'rollout OR budget'") if st.fts else [],
        "overrides": q("SELECT target, target_key, field, value FROM pm_override"),
    }


def ask(st, q):
    return answer(st, q, None)


def test_a_loaded_run_answers_live_and_a_delta_equals_a_full_slice(tmp_path):
    SL = slice_mod()
    inc = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    ref = SL.load_slice(full_slice(2, [EMILY, MIKE2]), path=tmp_path / "ref.sqlite")
    try:
        assert any("Friday" in (x[1] or "") or "Friday" in str(x[2]) for x in ask(inc, "orion rollout"))
        # delta at seq 2: run r1 superseded by r3 (the newer extraction of the same unit); Emily's run stays
        delta = [head(2, full=False), {"removed": {"kind": "run", "ref": "r1"}}] + run_lines(*MIKE2)
        rep = SL.apply_delta(inc, delta)
        assert rep["removed_runs"] == 1 and SL.info(inc)["seq"] == 2
        assert dump(inc) == dump(ref)
        assert ask(inc, "orion rollout") == ask(ref, "orion rollout")
        assert not any("Friday" in str(x) for x in ask(inc, "orion rollout"))
        assert any("Monday" in str(x) for x in ask(inc, "orion rollout"))
    finally:
        SL.wipe(inc)
        SL.wipe(ref)


@pytest.mark.parametrize("kind,ref,gone,kept", [
    ("member_left", "u-emily", "budget", "rollout"),
    ("call_private", "call-1", "rollout", "budget"),
    ("object_revoked", "o2", "budget", "rollout"),
    ("run_deleted", "r1", "rollout", "budget"),
])
def test_a_removal_leaves_nothing_of_the_removed_rows_in_the_file(tmp_path, kind, ref, gone, kept):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        assert SL.apply_changes(st, [{"kind": kind, "ref": ref}])["removed_runs"] == 1
        assert all(gone not in str(x).lower() for x in ask(st, gone))
        blob = json.dumps([list(map(list, st.q("SELECT * FROM {}".format(t)))) for t in
                           ("snippet", "claim", "evidence", "entity", "alias", "alias_seen", "source", "slice_name",
                            "slice_value")], default=str)
        assert gone not in blob.lower()
        assert kept in blob.lower()
        if st.fts:
            assert st.q("SELECT rowid FROM snippet_fts WHERE snippet_fts MATCH ?", (gone,)) == []
        # a run is the unit: the rows of the other run are untouched
        assert st.one("SELECT count(*) FROM slice_run")[0] == 1
        # the same removal again, and one of something never held, change nothing
        before = dump(st)
        assert SL.apply_changes(st, [{"kind": kind, "ref": ref}, {"kind": "run_deleted", "ref": "none"}])["removed_runs"] == 0
        assert dump(st) == before
    finally:
        SL.wipe(st)


def test_return_changes_are_skipped_not_applied(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE]), workdir=tmp_path)
    try:
        rep = SL.apply_changes(st, [{"kind": "call_public", "ref": "call-1"}, {"kind": "member_back", "ref": "u-mike"}])
        assert rep == {"removed_runs": 0, "skipped": 2, "unknown": 0}
        assert st.one("SELECT count(*) FROM snippet")[0] == 1
    finally:
        SL.wipe(st)


def test_a_claim_value_and_an_entity_name_follow_the_rows_that_are_left(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, MIKE2]), workdir=tmp_path)       # two runs of one entity, two claim keys
    try:
        SL.remove(st, "run", "r3")
        names = [r[0] for r in st.q("SELECT name FROM entity")]
        assert names == ["Orion"]
        assert [r[0] for r in st.q("SELECT value FROM claim")] == ["moves to Friday"]
        SL.remove(st, "run", "r1")
        assert st.q("SELECT * FROM entity") == [] and st.q("SELECT * FROM claim") == [] and st.q("SELECT * FROM source") == []
    finally:
        SL.wipe(st)


def test_a_cut_or_bad_stream_writes_nothing(tmp_path):
    SL = slice_mod()
    raw = "\n".join(json.dumps(x) for x in full_slice(1, [MIKE, EMILY])).encode("utf-8")
    cut = gzip.compress(raw)[:-9]
    with pytest.raises(SL.SliceError):
        SL.load_slice(cut, path=tmp_path / "a.sqlite")
    assert not (tmp_path / "a.sqlite").exists() or (tmp_path / "a.sqlite").stat().st_size == 0
    with pytest.raises(SL.SliceError):
        SL.load_slice(raw + b"\n{not json", path=tmp_path / "b.sqlite")
    with pytest.raises(SL.SliceError):
        SL.load_slice([{"snippet": {}}], path=tmp_path / "c.sqlite")           # no header first
    assert SL.load_slice(gzip.compress(raw), path=tmp_path / "ok.sqlite").one("SELECT count(*) FROM snippet")[0] == 2
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        before = dump(st)
        bad = [head(2, full=False), {"removed": {"kind": "run", "ref": "r1"}}]
        with pytest.raises(SL.SliceError):
            SL.apply_delta(st, "\n".join(json.dumps(x) for x in bad) + "\n{broken")
        assert dump(st) == before and SL.info(st)["seq"] == 1
        # a failure inside the transaction (two snippets of one run and ord) rolls the removal back too
        with pytest.raises((TypeError, sqlite3.Error)):
            SL.apply_delta(st, [head(2, full=False), {"removed": {"kind": "run", "ref": "r1"}},
                                {"snippet": {"run_id": "r9", "ord": 0, "text": "x"}},
                                {"snippet": {"run_id": "r9", "ord": 0, "text": "y"}}])
        assert dump(st) == before and SL.info(st)["seq"] == 1
    finally:
        SL.wipe(st)


def test_a_slice_is_never_loaded_over_a_file_and_a_delta_needs_a_slice(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE]), path=tmp_path / "s.sqlite")
    try:
        with pytest.raises(SL.SliceError):
            SL.load_slice(full_slice(2, [EMILY]), path=tmp_path / "s.sqlite")
        with pytest.raises(SL.SliceError):
            SL.load_slice([head(2, full=False)], workdir=tmp_path)
        with pytest.raises(SL.SliceError):
            SL.apply_delta(st, full_slice(2, [EMILY]))
        plain = IF.open_store("sqlite", path=str(tmp_path / "plain.sqlite"), uid="p-plain")
        with pytest.raises(SL.SliceError):
            SL.apply_delta(plain, [head(2, full=False)])
        plain.close()
    finally:
        SL.wipe(st)


def test_a_register_derived_row_is_carried_and_removed_by_its_ref(tmp_path):
    SL = slice_mod()
    lines = [head(1), {"entity": {"id": "e-pm", "type": "task", "name": "Launch plan", "origin": "register"}},
             {"name": {"entity_id": "e-pm", "alias_norm": "launch plan", "name": "Launch plan", "ref": "d40:item1@2",
                       "said_at": "2026-11-01T00:00:00Z", "text": "Launch plan"}},
             {"claim": {"subject": "e-pm", "predicate": "status", "modality": "statement", "nkey": "e-pm|status|statement|x",
                        "value": "open", "said_at": "2026-11-01T00:00:00Z"}},
             {"evidence": {"target": "claim", "key": "e-pm|status|statement|x", "ref": "d40:item1@2", "ord": 0,
                           "quote": "Launch", "q_start": 0, "q_end": 6, "text": "Launch plan is open"}}]
    st = SL.load_slice(lines, workdir=tmp_path)
    try:
        assert st.one("SELECT count(*) FROM claim")[0] == 1 and st.one("SELECT count(*) FROM evidence")[0] == 1
        SL.apply_changes(st, [{"kind": "register_retired", "ref": "d40:item1@2"}])
        assert st.one("SELECT count(*) FROM claim")[0] == 0 and st.one("SELECT count(*) FROM entity")[0] == 0
    finally:
        SL.wipe(st)


def test_the_header_is_kept_and_the_client_list_opens_a_scoped_request(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(4, [MIKE], truncated=True), workdir=tmp_path)
    try:
        m = SL.info(st)
        assert (m["seq"], m["sel_hash"], m["truncated"], m["client_list"]) == (4, "h4", True, ["acme", "globex"])
        assert m["members"] == [{"user_id": "u-mike", "name": "Mike"}]
        scope = {"client": "acme", "others": ["globex"], "folders": {}}
        assert SE.stale_labels(st, scope) == []         # a scoped live request is not "stale" on a slice
        assert any("Friday" in str(x) for x in answer(st, "orion rollout", scope))
    finally:
        SL.wipe(st)


# ---------------------------------------------------------------- repo rules on the new files

def test_new_files_have_no_em_dash_and_no_top_level_platform_imports():
    for p in (Path(slice_mod().__file__), Path(__file__)):
        text = p.read_text(encoding="utf-8")
        assert chr(0x2014) not in text, p.name
        assert not re.search(r"^(import|from)\s+(fcntl|resource|termios|pwd)\b", text, re.M), p.name


# ---------------------------------------------------------------- review round: what a removal may touch, closed revisions

def test_a_removal_recomputes_only_what_the_removed_run_fed(tmp_path):
    SL = slice_mod()
    lines = full_slice(1, [MIKE, EMILY])
    for x in lines:                      # the viewer-computed name of Orion is not its observation; Sarah has no name row
        if x.get("entity", {}).get("id") == "e-orion":
            x["entity"]["name"] = "Orion rollout"
    lines += [{"entity": {"id": "e-sarah", "type": "person", "name": "Sarah", "origin": "llm"}},
              {"claim": {"subject": "e-orion", "predicate": "owner", "modality": "statement", "nkey": "e-orion|owner|x",
                         "value": "Sarah owns it", "said_by": "e-sarah", "said_at": "2026-11-20T10:00:00Z"}},
              {"evidence": {"target": "claim", "key": "e-orion|owner|x", "run_id": "r1", "ord": 0, "quote": "Mike",
                            "q_start": 0, "q_end": 4, "said_by": "e-sarah"}}]
    st = SL.load_slice(lines, workdir=tmp_path)
    try:
        SL.remove(st, "run", "r2")
        names = dict(tuple(r) for r in st.q("SELECT id, name FROM entity"))
        assert names == {"e-orion": "Orion rollout", "e-sarah": "Sarah"}
        assert st.one("SELECT value FROM claim WHERE nkey='e-orion|owner|x'")[0] == "Sarah owns it"
    finally:
        SL.wipe(st)


def test_a_claim_two_people_stated_stays_with_the_one_left(tmp_path):
    SL = slice_mod()
    key = "e-orion|status|statement|shared"
    mike = run_lines("r1", "u-mike", "call-1", "o1", "Mike said the Orion rollout moves to Friday for Acme.", "orion", "Orion",
                     "moves to Friday", said="2026-11-20T10:00:00Z", named="2026-11-20T10:00:00Z", key=key)
    emily = run_lines("r2", "u-emily", "call-2", "o2", "Emily thinks the Orion rollout may move to friday, to be confirmed.",
                      "orion", "Project Orion", "may move to friday", said="2026-11-18T10:00:00Z", named="2026-11-25T10:00:00Z",
                      key=key)
    lines = [head(1)] + mike + emily[:1] + emily[2:]          # one entity line, two observations, two evidence rows
    for x in lines:
        if x.get("entity"):
            x["entity"]["name"] = "Project Orion"
        if x.get("claim"):
            x["claim"]["said_at"] = "2026-11-18T10:00:00Z"
    st = SL.load_slice(lines, workdir=tmp_path)
    try:
        assert st.one("SELECT count(*) FROM evidence")[0] == 2 and st.one("SELECT count(*) FROM claim")[0] == 1
        assert st.one("SELECT name FROM entity")[0] == "Project Orion"
        SL.apply_changes(st, [{"kind": "member_left", "ref": "u-emily"}])
        assert st.one("SELECT count(*) FROM claim")[0] == 1 and st.one("SELECT count(*) FROM evidence")[0] == 1
        row = st.one("SELECT value, said_at FROM claim")
        assert (row[0], row[1]) == ("moves to Friday", "2026-11-20T10:00:00Z")
        assert st.one("SELECT name FROM entity")[0] == "Orion"
        blob = json.dumps([list(map(list, st.q("SELECT * FROM {}".format(tb)))) for tb in
                           ("snippet", "claim", "evidence", "entity", "alias", "alias_seen", "source", "slice_run",
                            "slice_name", "slice_value")], default=str).lower()
        assert "emily" not in blob and "project orion" not in blob and "may move" not in blob
        if st.fts:
            assert st.q("SELECT rowid FROM snippet_fts WHERE snippet_fts MATCH 'emily OR confirmed'") == []
    finally:
        SL.wipe(st)


def test_a_closed_revision_does_not_answer_now(tmp_path):
    SL = slice_mod()
    old = run_lines("r1", "u-mike", "call-1", "o1", "Mike said the Orion rollout moves to Friday for Acme.", "orion", "Orion",
                    "moves to Friday", valid_to="2026-11-25T00:00:00Z")
    new = run_lines("r3", "u-mike", "call-1", "o1", "Mike said the Orion rollout moves to Monday for Acme.", "orion", "Orion",
                    "moves to Monday", said="2026-11-26T10:00:00Z")
    st = SL.load_slice([head(1)] + old + new, workdir=tmp_path)
    try:
        got = ask(st, "orion rollout")
        assert any("Monday" in str(x) for x in got) and not any("Friday" in str(x) for x in got)
    finally:
        SL.wipe(st)


def test_a_client_marked_snippet_is_denied_for_the_other_clients_scope(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        acme = {"client": "acme", "others": ["globex"], "folders": {}}
        globex = {"client": "globex", "others": ["acme"], "folders": {}}
        assert any("approved" in str(x) for x in answer(st, "zephyr budget", None))
        assert answer(st, "zephyr budget", acme) == set()              # Globex's snippet and claim, denied by the mark
        assert any("approved" in str(x) for x in answer(st, "zephyr budget", globex))
        assert answer(st, "orion rollout", globex) == set()
    finally:
        SL.wipe(st)


def test_what_the_file_could_not_take_stays_visible(tmp_path):
    SL = slice_mod()
    lines = full_slice(1, [MIKE]) + [{"hologram": {"x": 1}}, {"claim": {"subject": "e-nobody", "nkey": "k"}},
                                      {"snippet": {"run_id": "r9", "text": "no ord"}}]
    st = SL.load_slice(lines, workdir=tmp_path)
    try:
        assert SL.info(st)["report"] == {"dropped": 2, "unknown": 1}
        SL.apply_delta(st, [head(2, full=False), {"claim": {"subject": "e-nobody", "nkey": "k2"}}])
        assert SL.info(st)["report"] == {"dropped": 3, "unknown": 1}
    finally:
        SL.wipe(st)


# ---------------------------------------------------------------- fix round 1: removal kinds in both spellings

REMOVALS = [  # (short kind, change-feed kind, ref, text that must go, text that stays)
    ("call", "call_private", "call-1", "rollout", "budget"),
    ("call", "call_hidden", "call-1", "rollout", "budget"),
    ("call", "call_deleted", "call-2", "budget", "rollout"),
    ("object", "object_revoked", "o2", "budget", "rollout"),
    ("owner", "member_left", "u-emily", "budget", "rollout"),
    ("run", "run_superseded", "r1", "rollout", "budget"),
    ("run", "run_deleted", "r2", "budget", "rollout"),
]


def _blob(st):
    return json.dumps([list(map(list, st.q("SELECT * FROM {}".format(t)))) for t in
                       ("snippet", "claim", "evidence", "entity", "alias", "alias_seen", "source", "slice_run",
                        "slice_name", "slice_value")], default=str).lower()


@pytest.mark.parametrize("path_kind", ["delta", "changes", "remove"])
@pytest.mark.parametrize("spelling", ["short", "feed"])
@pytest.mark.parametrize("short,feed,ref,gone,kept", REMOVALS)
def test_a_removal_kind_works_in_both_spellings_on_every_path(tmp_path, path_kind, spelling, short, feed, ref, gone, kept):
    SL = slice_mod()
    kind = short if spelling == "short" else feed
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        if path_kind == "delta":
            rep = SL.apply_delta(st, [head(2, full=False), {"removed": {"kind": kind, "ref": ref}}])
        elif path_kind == "changes":
            rep = SL.apply_changes(st, [{"kind": kind, "ref": ref}])
            assert rep["skipped"] == 0 and rep["unknown"] == 0
        else:
            rep = SL.remove(st, kind, ref)
        assert rep["removed_runs"] == 1
        assert gone not in _blob(st) and kept in _blob(st)
        if st.fts:
            assert st.q("SELECT rowid FROM snippet_fts WHERE snippet_fts MATCH ?", (gone,)) == []
    finally:
        SL.wipe(st)


def test_a_register_ref_is_removed_in_both_spellings(tmp_path):
    SL = slice_mod()
    for kind in ("ref", "register_retired"):
        lines = [head(1), {"entity": {"id": "e-pm", "type": "task", "name": "Launch plan", "origin": "register"}},
                 {"name": {"entity_id": "e-pm", "alias_norm": "launch plan", "name": "Launch plan", "ref": "d40:item1@2",
                           "said_at": "2026-11-01T00:00:00Z", "text": "Launch plan"}}]
        st = SL.load_slice(lines, workdir=tmp_path)
        try:
            assert SL.apply_delta(st, [head(2, full=False), {"removed": {"kind": kind, "ref": "d40:item1@2"}}])["removed_runs"] == 1
            assert st.one("SELECT count(*) FROM entity")[0] == 0
        finally:
            SL.wipe(st)


@pytest.mark.parametrize("bad", [{"kind": "call_privat", "ref": "call-1"}, {"kind": "", "ref": "call-1"},
                                 {"kind": "call_private"}, {"kind": "call_private", "ref": ""},
                                 {"kind": "call_public", "ref": "call-1"}, "call-1", None])
def test_an_unknown_removal_in_a_delta_writes_nothing(tmp_path, bad):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        before = dump(st)
        # a valid removal and an addition come first: the bad line still rolls everything back
        with pytest.raises(SL.SliceError):
            SL.apply_delta(st, [head(2, full=False), {"removed": {"kind": "run_deleted", "ref": "r2"}}] + run_lines(*MIKE2)
                           + [{"removed": bad}])
        assert dump(st) == before and SL.info(st)["seq"] == 1
    finally:
        SL.wipe(st)


def test_an_unknown_kind_in_the_change_feed_is_counted_apart_and_the_rest_applied(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE, EMILY]), workdir=tmp_path)
    try:
        rep = SL.apply_changes(st, [{"kind": "call_privat", "ref": "call-2"}, {"kind": "call_private", "ref": "call-1"},
                                    {"kind": "call_public", "ref": "call-2"}, {"kind": "member_left"}])
        assert rep == {"removed_runs": 1, "skipped": 1, "unknown": 2}
        assert "rollout" not in _blob(st) and "budget" in _blob(st)
        assert SL.info(st)["report"]["unknown"] == 2
    finally:
        SL.wipe(st)


def test_a_full_slice_with_an_odd_removal_line_still_loads(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE]) + [{"removed": {"kind": "call_privat", "ref": "call-1"}}], workdir=tmp_path)
    try:
        assert st.one("SELECT count(*) FROM snippet")[0] == 1
    finally:
        SL.wipe(st)


def test_remove_refuses_an_unknown_kind(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(1, [MIKE]), workdir=tmp_path)
    try:
        with pytest.raises(SL.SliceError):
            SL.remove(st, "calls", "call-1")
        assert st.one("SELECT count(*) FROM snippet")[0] == 1
    finally:
        SL.wipe(st)


def test_a_register_row_delivered_again_replaces_its_carrier(tmp_path):
    SL = slice_mod()
    name = {"name": {"entity_id": "e-pm", "alias_norm": "launch plan", "name": "Launch plan", "ref": "d40:item1@2",
                     "said_at": "2026-11-01T00:00:00Z", "text": "Launch plan"}}
    ent = {"entity": {"id": "e-pm", "type": "task", "name": "Launch plan", "origin": "register"}}
    st = SL.load_slice([head(1), ent, name], workdir=tmp_path)
    try:
        SL.apply_delta(st, [head(2, full=False), ent, name])
        assert st.one("SELECT count(*) FROM slice_run")[0] == 1 and st.one("SELECT count(*) FROM snippet")[0] == 1
    finally:
        SL.wipe(st)


def test_a_delta_older_than_the_slice_or_without_seq_is_refused(tmp_path):
    SL = slice_mod()
    st = SL.load_slice(full_slice(3, [MIKE, EMILY]), workdir=tmp_path)
    try:
        before = dump(st)
        bad_seq = head(3, full=False)
        bad_seq["header"]["seq"] = "x"
        for h in (head(2, full=False), {"header": {"full": False}}, bad_seq):
            with pytest.raises(SL.SliceError):
                SL.apply_delta(st, [h, {"removed": {"kind": "run", "ref": "r1"}}])
        assert dump(st) == before and SL.info(st)["seq"] == 3
        SL.apply_delta(st, [head(3, full=False)])          # an empty delta at the same seq is fine
    finally:
        SL.wipe(st)


def test_a_missing_path_is_a_slice_error_not_a_crash(tmp_path):
    SL = slice_mod()
    with pytest.raises(SL.SliceError):
        SL.load_slice(tmp_path / "nothing.ndjson", path=tmp_path / "x.sqlite")
    ok = tmp_path / "s.ndjson"
    ok.write_text("\n".join(json.dumps(x) for x in full_slice(1, [MIKE])), encoding="utf-8")
    st = SL.load_slice(ok, workdir=tmp_path)
    assert st.one("SELECT count(*) FROM snippet")[0] == 1
    SL.wipe(st)
