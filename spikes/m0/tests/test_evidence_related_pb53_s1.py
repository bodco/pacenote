"""PB-53 G3 S1: related evidence in call preparation: selection, the block in the build, route parity, fallback.

Invented data only (tests/prep_golden.py: Northpoint, clients Acme and Globex, US names). The golden prompts were
captured from main before any G3 change (tests/golden/prep_prompts)."""
import hashlib
import json
import os
import socket
import sys
import threading
import time
import unicodedata
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import prep_golden as G  # noqa: E402

from livetips_m0 import client_scope as CS  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import search as SE  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402
from livetips_m0.sheet import size as Z  # noqa: E402

LONG = "The Acme security review needs the signed data processing addendum, the SSO test tenant and the named admin list before the pilot can start in the reporting team."
TECH = "live/2026-11-12-acme-technical-sync/2026-11-12-1400-acme-technical-sync.notes.md"
CONTRACT = "docs/acme/contract-terms.md"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE_NO_VECTORS", "1")
    monkeypatch.delenv("LT_EVIDENCE", raising=False)
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    return tmp_path


def _entity(st, eid, etype="system", name=None):
    if not st.one("SELECT 1 FROM entity WHERE id=?", (eid,)):
        with st.conn:
            st.conn.execute("INSERT INTO entity(id, type, name, origin, updated_at) VALUES (?, ?, ?, 'llm', ?)",
                            (eid, etype, name or eid[2:], S.now_utc()))


def _rev(st, uri):
    return st.one("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.uri=? AND"
                  " rv.superseded_at IS NULL", (uri,))[0]


def extract(st, uri, claims=(), relations=()):
    for c in claims:
        _entity(st, c["subject"])
    for r in relations:
        _entity(st, r["from"])
        _entity(st, r["to"])
    items = {"entities": [], "claims": [dict(c, confidence=0.9) for c in claims],
             "relations": [dict(r, confidence=0.9) for r in relations]}
    return S.apply_extraction(st, _rev(st, uri), items)


def world(tmp_path, near=False, extract_run=True):
    """The fixture project, its store (ingest, plus an authored extraction of three files) and the store path."""
    root = G.make_project(tmp_path / "Northpoint", near)
    st = S.Store.open(uid="p-g3", root=str(root))
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, TECH, relations=[{"from": "e-item-13", "rel": "blocks", "to": "e-sso", "modality": "statement",
                                  "quote": "Item 13 blocks the SSO integration."}],
            claims=[{"subject": "e-idp", "predicate": "status", "value": "waiting", "modality": "statement",
                     "quote": "Waiting for client confirmation on the IdP."}])
    if near:
        # shared project files outside every source of A, so the block is big enough to tip the local pass
        for i in range(6):
            G.put(root, "docs/shared/acme-weekly-{}.md".format(i), "# Acme weekly status notes {}\n\n".format(i) + "".join(
                "Acme weekly status rollout checklist point {} {}: Emily reviews the export.\n".format(i, k)
                for k in range(12)))
        IG.ingest(st, str(root), quiet_s=0, voices={})
    G.put(root, "docs/shared/security.md", "# Security\n\nThe Acme security review needs the signed data processing addendum, the SSO test tenant and the named admin list before the pilot can start in the reporting team.\n")
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, "docs/shared/security.md", claims=[{"subject": "e-review", "predicate": "status", "value": "waiting",
                                                    "modality": "statement", "quote": LONG}])
    extract(st, CONTRACT, claims=[{"subject": "e-terms", "predicate": "value", "value": "net 45",
                                   "modality": "statement", "quote": "Payment terms are net 45."}])
    with st.conn:
        st.conn.execute("INSERT OR IGNORE INTO alias(entity_id, alias_norm, origin, status) VALUES"
                        " ('e-item-13', 'item 13', 'pm', 'accepted')")
        if extract_run:
            st.conn.execute("INSERT INTO run(kind, started_at, status) VALUES ('extract', ?, 'done')", (S.now_utc(),))
    path = str(st.path)
    st.close()
    return root, path


def req_of(root, route, store_path, **kw):
    r = G.request(root, route, evidence={"store": store_path})
    r.update(kw)
    return r


def run(root, route, store_path, flag=True, switch_to="", **kw):
    """One build with the capture of prep_golden (recording responders, stubbed run_claude); returns the capture,
    the sheet and the size line."""
    extra = {"evidence": {"store": store_path}}
    extra.update(kw)
    sizes = []
    old = os.environ.get("LT_EVIDENCE")
    try:
        cap = G.capture(root, route, switch_to=switch_to, req_extra=extra,
                        emit=lambda **k: sizes.append(k) if k.get("stage") == "size" else None) if not flag else \
            _capture_on(root, route, switch_to, extra, sizes)
    finally:
        if old is not None:
            os.environ["LT_EVIDENCE"] = old
    sheet = json.loads(Path(cap["res"]["sheet"]).read_text(encoding="utf-8")) if cap["res"].get("sheet") else None
    return cap, sheet, sizes


def _capture_on(root, route, switch_to, extra, sizes):
    # prep_golden pops LT_EVIDENCE for the golden captures; the flag comes through the request's features here
    return G.capture(root, route, switch_to=switch_to, req_extra=dict(extra, features={"evidence_store": True}),
                     emit=lambda **k: sizes.append(k) if k.get("stage") == "size" else None)


def ev_texts(prompt: str) -> dict:
    """{source id: the evidence item's text} as the model saw it (packed header or inline under Sources given here)."""
    out = {}
    for part in prompt.split("=== SOURCE ")[1:]:
        head, _, body = part.partition(" ===\n")
        sid, typ = head.split(" | ")[0], head.split(" | ")[1]
        if typ == "evidence_item":
            out[sid] = body.split("\n=== SOURCE")[0].split("\n#####")[0].split("\n\n## ")[0].split(
                "\n\nDo not write any file")[0].rstrip("\n")
    return out


# ---------------------------------------------------------------- fallback and flag off (4.4)

@pytest.mark.parametrize("route", G.ROUTES)
def test_flag_off_opens_no_store_and_equals_golden(env, route, monkeypatch):
    root, path = world(env)
    opened = []
    real = S.Store.open
    monkeypatch.setattr(S.Store, "open", classmethod(lambda cls, *a, **k: opened.append(1) or real(*a, **k)))
    cap, sheet, _ = run(root, route, path, flag=False)
    assert not opened
    assert cap["prompt"] == (G.GOLD / G.name_of(route, False)).read_text(encoding="utf-8")
    assert not any(s["id"].startswith("s-ev") for s in sheet["sources"])


@pytest.mark.parametrize("case", ["missing", "corrupt", "empty", "newer"])
@pytest.mark.parametrize("route", G.ROUTES)
def test_unavailable_or_empty_store_equals_golden_and_says_why(env, route, case):
    root = G.make_project(env / "Northpoint")
    path = env / "store.sqlite"
    if case == "corrupt":
        path.write_bytes(b"not a database" * 100)
    elif case == "empty":
        S.Store.open(path=str(path), uid="p-e").close()
    elif case == "newer":
        st = S.Store.open(path=str(path), uid="p-n")
        st.conn.execute("PRAGMA user_version=99")
        st.close()
    cap, sheet, _ = run(root, route, str(path))
    assert cap["prompt"] == (G.GOLD / G.name_of(route, False)).read_text(encoding="utf-8")
    parent = next(s for s in sheet["sources"] if s["id"] == "s-evidence")
    assert parent["used"] == "not_used"
    want = "not indexed yet" if case == "empty" else "was not used"
    assert want in parent["reason"]


def test_read_only_open_of_a_newer_schema_raises_and_select_says_unavailable(env):
    st = S.Store.open(path=str(env / "n.sqlite"), uid="p-n")
    st.conn.execute("PRAGMA user_version=99")
    st.close()
    with pytest.raises(S.Refused):
        S.Store.open(path=str(env / "n.sqlite"), readonly=True)
    out = REL.for_build({"evidence": {"store": str(env / "n.sqlite")}, "meeting": {"title": "x"}}, [], None, [])
    assert out["block"]["readiness"]["class"] == "unavailable" and "newer" in out["block"]["readiness"]["reason"]


# ---------------------------------------------------------------- selection

def _select(root, path, **kw):
    st = S.Store.open(path=path, readonly=True)
    try:
        req = CS.with_scope(G.request(root, "codex"))
        inp = REL.build_inputs(req, [{"path": str(p)} for p in kw.pop("taken_paths", [])], None)
        args = dict(meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                    root=str(root), stems=inp["stems"], prep=dict(REL.load_prep(), ms=0))
        args.update(kw)
        return REL.select(st, **args)
    finally:
        st.close()


def test_select_finds_the_other_series_fact_with_quote_locator_and_reason(env):
    root, path = world(env)
    b = _select(root, path)
    assert b["readiness"]["class"] in ("ready", "stale", "partial")
    texts = "\n".join(i["text_rendered"] for i in b["items"])
    assert "Item 13 blocks the SSO integration" in texts
    for it in b["items"]:
        assert it["reason"] and it["text_rendered"].startswith("[" + it["n"] + "] " + it["reason"])
        if it["kind"] != "topic":
            assert REL._quotes(it) and it["uri"]
        assert it["item_id"] == hashlib.sha256(it["item_key"].encode()).hexdigest()[:16]


def test_select_and_preview_never_write_the_store_and_prepare_once(env, monkeypatch):
    root, path = world(env)
    h0, m0 = hashlib.sha256(Path(path).read_bytes()).hexdigest(), os.path.getmtime(path)
    calls = []
    real = SE.prepare
    monkeypatch.setattr(SE, "prepare", lambda *a, **k: calls.append(1) or real(*a, **k))
    locks = []
    monkeypatch.setattr(S.Store, "project_lock", lambda self, *a: locks.append(1))
    _select(root, path)
    assert calls == [1] and not locks
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == h0 and os.path.getmtime(path) == m0


def _abs_forms(root, rel):
    p = root / rel
    home = str(Path.home())
    return [str(p), str(p).replace(home, "~", 1) if str(p).startswith(home) else str(p), str(p.parent), rel]


def test_paths_in_every_form_hide_a_fact_stated_only_there(env, monkeypatch):
    monkeypatch.setenv("HOME", str(env))
    root, path = world(env)
    assert any(f.startswith("~/") for f in _abs_forms(root, CONTRACT))
    st = S.Store.open(path=path, readonly=True)
    want = st.one("SELECT id FROM source WHERE uri=?", (CONTRACT,))[0]
    for form in _abs_forms(root, CONTRACT):
        ids, unmatched, _ = REL.source_ids(st, [form], root=str(root))
        assert want in ids and unmatched == 0 and all(isinstance(i, int) for i in ids), form
    st.close()
    for form in _abs_forms(root, CONTRACT):
        b = _select(root, path, exclude=[form])
        assert "net 45" not in "\n".join(i["text_rendered"] for i in b["items"]), form


def test_nfd_non_latin_name_matches(env):
    root, path = world(env)
    name = "docs/acme/Zoë-notes.md"
    G.put(root, unicodedata.normalize("NFC", name), "# Notes\n\nThe kickoff budget is 42 hours.\n", "2026-11-14")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    st = S.Store.open(path=path, readonly=True)
    ids, unmatched, _ = REL.source_ids(st, [str(root / unicodedata.normalize("NFD", name))], root=str(root))
    assert ids and unmatched == 0
    st.close()


def test_the_calls_own_stems_exclude_its_notes(env):
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    ids, _u, _m = REL.source_ids(st, [], root=str(root), stems=["2026-11-12-1400-acme-technical-sync"])
    uris = {r[0] for r in st.q("SELECT uri FROM source WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(ids)),))}
    assert TECH in uris
    st.close()


def test_taken_paths_absolute_drop_the_taken_items_and_keep_is_before_the_cut(env):
    root, path = world(env)
    b0 = _select(root, path)
    assert any(i["uri"] == TECH for i in b0["items"])
    b1 = _select(root, path, taken={"paths": [str(root / TECH)], "tasks": []})
    assert not any(i["uri"] == TECH for i in b1["items"])
    assert b1["counts"]["taken_unmatched"] == 0


def test_search_with_keep_unset_is_todays_and_zero_means_no_limit(env):
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    a = SE.search(st, "acme sso rollout", budget=SE.Budget(k=6))
    ctx = SE.prepared(st, None)
    b = SE.search(st, "acme sso rollout", budget=SE.Budget(k=6), ctx=ctx)
    strip = lambda r: [(i["kind"], i["id"]) for i in r["items"]]
    assert strip(a) == strip(b)
    z = SE.search(st, "acme sso rollout", budget=SE.Budget(k=100, chars=0, ms=0))
    assert len(z["items"]) >= len(a["items"]) and not z["truncated"]
    st.close()


def test_hung_embed_server_gives_no_vector_within_the_timeout(env, monkeypatch):
    monkeypatch.delenv("LT_EVIDENCE_NO_VECTORS")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    held = []
    threading.Thread(target=lambda: held.append(srv.accept()), daemon=True).start()
    t0 = time.monotonic()
    assert REL.query_vector("acme", port=port, timeout=2.0) is None
    assert time.monotonic() - t0 < 2.6
    srv.close()


def test_budget_holds_with_every_limit_full(env):
    root, path = world(env)
    st = S.Store.open(path=path)
    for i in range(40):
        G.put(root, "docs/acme/extra-{:02d}.md".format(i), "# Extra {}\n\n".format(i) + ("Acme weekly status rollout "
              "checklist line {} with a long tail of words to fill the passage. ".format(i) * 30) + "\n", "2026-11-14")
    IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    b = _select(root, path)
    from livetips_m0.sheet import prompt as PR
    kids = REL.children(b)
    assert len(kids) <= 20
    assert sum(len(k["text"]) for k in kids) <= 12000
    assert sum(len(PR.source_block(k, k["text"])) for k in kids) <= 15000
    assert sum(1 for i in b["items"] if i["section"] == "passages") <= 4
    assert sum(1 for i in b["items"] if i["section"] == "linked") <= 10


def test_ties_at_the_cut_by_item_key_survive_a_rebuild(env):
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    a = [i["item_key"] for i in _select(root, path)["items"]]
    st = S.Store.open(path=path)
    EM.rebuild(st, str(root), quiet_s=0, voices={})
    st.close()
    b = [i["item_key"] for i in _select(root, path)["items"]]
    snip = lambda ks: [k for k in ks if k.startswith("snippet:")]
    assert snip(a) == snip(b)


def test_walk_equals_the_bench_hop_items(env):
    import importlib.util
    root, path = world(env)
    spec = importlib.util.spec_from_file_location("g0run", str(Path(__file__).parents[1] / "bench" / "g0" / "run.py"))
    run_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_mod)
    st = S.Store.open(path=path, readonly=True)
    SE.prepare(st, None, None)
    ents = [{"id": "e-item-13"}]
    want = run_mod.hop_items(st, ents, None, None, (), 6)
    got, meta, _ = REL.walk(st, [e["id"] for e in ents], k=6, scope=None, as_of=None, exclude=())
    assert want and got == want and len(meta) == len(got)
    st.close()


def test_reason_lines_and_readiness_order():
    P = REL.load_prep()
    sd = {"c-13": {"id": "c-13", "name": "item 13", "why": "open on Mike, from the Nov 10 Acme weekly status",
                   "kind": "task"}}
    it = {"via": "hop1", "root": "c-13", "path": [("c-13", "blocks", "e-sso")], "modality": "statement"}
    assert REL.reason_line(it, sd, {"e-sso": "SSO integration"}, P) == \
        "Linked to item 13 (open on Mike) through: item 13 -> blocks -> SSO integration"
    assert REL.reason_line({"via": "text", "matched": ["rollout", "checklist"]}, {}, {}, P) == \
        "Matches the call: rollout, checklist"
    assert REL.reason_line({"via": "seed", "root": "c-13", "modality": "proposal"}, sd, {}, P).endswith("; proposal only")
    rd = {"class": "links_only", "classes": ["links_only", "stale"], "last_pass": "2026-11-20T14:10:00Z"}
    lines = REL.readiness_lines(rd, 3)
    assert lines[0] == REL.LINES["links_only"] and "Nov 20, 14:10" in lines[1]
    assert not any("covers" in ln for ln in lines)          # links only wins over partial


def test_readiness_links_only_when_extraction_never_ran(env):
    root, path = world(env, extract_run=False)
    assert _select(root, path)["readiness"]["class"] == "links_only"


# ---------------------------------------------------------------- the block in the build

def _a_view(sheet):
    a = [s for s in sheet["sources"] if not REL.is_ev_row(s)]
    return [{k: s.get(k) for k in ("id", "n", "used", "cut", "parent", "path", "pass")} for s in a], \
        {k: sheet["size_report"][k] for k in ("state", "plan")}


@pytest.mark.parametrize("route", G.ROUTES)
def test_route_parity_and_a_unchanged(env, route):
    root, path = world(env)
    cap_on, sheet_on, _ = run(root, route, path)
    cap_off, sheet_off, _ = run(root, route, path, flag=False)
    texts = ev_texts(cap_on["prompt"])
    assert texts, "the block reached the prompt"
    ref, _s, _z = run(root, "codex", path)
    assert texts == ev_texts(ref["prompt"])
    from livetips_m0.sheet import prompt as PR
    assert PR.EVIDENCE_SENTENCE in cap_on["prompt"] and PR.EVIDENCE_SENTENCE not in cap_off["prompt"]
    assert _a_view(sheet_on) == _a_view(sheet_off)
    kids = [s for s in sheet_on["sources"] if s.get("type") == "evidence_item"]
    assert kids and all("text" not in k and k["item_id"] for k in kids)
    assert not any(s.get("type") == "evidence_item" for s in Z.compress_plan(
        [dict(k, size_tokens=10 ** 6) for k in kids], 10))


def test_chain_switch_to_codex_gives_the_direct_codex_block(env):
    root, path = world(env)
    sw, _s, _z = run(root, "code", path, switch_to="codex")
    direct, _s2, _z2 = run(root, "codex", path)
    assert ev_texts(sw["prompt"]) and ev_texts(sw["prompt"]) == ev_texts(direct["prompt"])


def test_near_the_local_limit_leaves_the_block_out_on_local_only(env):
    root, path = world(env, near=True)
    cap, sheet, _ = run(root, "local", path)
    assert not ev_texts(cap["prompt"])
    assert cap["prompt"] == (G.GOLD / "local.near.txt").read_text(encoding="utf-8")
    kids = [s for s in sheet["sources"] if s.get("type") == "evidence_item"]
    assert kids and all(k["used"] == "skipped" and k["reason"] == REL.LINES["left_out"] for k in kids)
    parent = next(s for s in sheet["sources"] if s["id"] == "s-evidence")
    assert REL.LINES["left_out"] in parent["reason"]
    _o, sheet_off, _ = run(root, "local", path, flag=False)
    assert sheet["readiness"] == sheet_off["readiness"]
    assert [b for b in sheet["blocks"] if b["type"] == "gaps"] == [b for b in sheet_off["blocks"] if b["type"] == "gaps"]
    cloud, _s, _z = run(root, "codex", path)
    assert ev_texts(cloud["prompt"])
    sw, sheet_sw, _ = run(root, "code", path, switch_to="local")
    assert sw["prompt"] == (G.GOLD / "code-to-local.near.txt").read_text(encoding="utf-8")
    _c, sheet_sw_off, _ = run(root, "code", path, flag=False, switch_to="local")
    assert _a_view(sheet_sw) == _a_view(sheet_sw_off)


def test_no_block_quote_in_the_project_folder_except_a_cited_locator(env):
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    st.close()
    cap, sheet, _ = run(root, "codex", path)
    kids = {k: v for k, v in ev_texts(cap["prompt"]).items()}
    assert kids
    sid = next(k for k, v in kids.items() if "signed data processing addendum" in v)
    cited = " ".join(LONG.split()[:12])
    answer = {"goal": "", "blocks": {"overview": [{"label": "Security", "text": "The security review waits on papers.",
                                                   "source_ids": [sid], "locator": {"quote": cited},
                                                   "status": "found"}]}}
    req = req_of(root, "codex", path, features={"evidence_store": True})
    res = B.build(req, emit=lambda **k: None, responder=lambda s, u: json.dumps(answer))
    assert res.get("done")
    sh = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert any(sid in f.get("source_ids", []) for b in sh["blocks"] for f in b.get("facts") or [])
    assert len(LONG.split()) > 20
    for p in root.rglob("*.sheet*"):
        assert LONG not in p.read_text(encoding="utf-8", errors="replace")
        assert " ".join(LONG.split()[:21]) not in p.read_text(encoding="utf-8", errors="replace")
    block_quotes = [t.split("\n")[1] for t in kids.values()]
    for p in root.rglob("*"):
        if not p.is_file() or ".sheet" not in p.name:
            continue
        body = p.read_text(encoding="utf-8", errors="replace")
        for bq in block_quotes:
            words = bq.split()
            for n in range(0, max(1, len(words) - 20)):
                piece = " ".join(words[n:n + 21])
                if len(words) > 20:
                    assert piece not in body, p
    for p in root.rglob("*.sheet*.json"):
        assert "snippet:" not in p.read_text(encoding="utf-8") and "claim:" not in p.read_text(encoding="utf-8")


def test_incoming_ev_rows_are_dropped_and_ids_survive_a_reorder(env):
    root, path = world(env)
    cap1, sheet1, _ = run(root, "codex", path)
    stale = {"id": "s-ev-0000000000000000", "type": "evidence_item", "title": "Project memory: old", "text": "old quote"}
    cap2, sheet2, _ = run(root, "codex", path, sources=G.request(root, "codex")["sources"] + [stale])
    assert "old quote" not in cap2["prompt"]
    assert set(ev_texts(cap1["prompt"])) == set(ev_texts(cap2["prompt"]))


def test_exclude_items_and_off_from_the_request(env):
    root, path = world(env)
    cap, sheet, _ = run(root, "codex", path)
    kids = [s for s in sheet["sources"] if s.get("type") == "evidence_item"]
    gone = kids[0]["item_id"]
    cap2, sheet2, _ = run(root, "codex", path, evidence={"store": path, "exclude_items": [gone, 7]})
    assert "s-ev-" + gone not in ev_texts(cap2["prompt"])
    cap3, sheet3, _ = run(root, "codex", path, evidence={"store": path, "off": True})
    assert cap3["prompt"] == (G.GOLD / "codex.txt").read_text(encoding="utf-8")


def test_tracker_task_listed_in_a_is_taken(env):
    root, path = world(env)
    req = CS.with_scope(G.request(root, "codex"))
    from livetips_m0.sheet import tracker as TR
    tr = TR.collect(req)
    ids = {i for x in tr["on_me"] + tr["waiting"] for i in x["ids"]}
    assert "c-acme-13" in ids and "c-globex-3" not in ids
    _cap, sheet, _ = run(root, "codex", path)
    assert not any("ids" in x for k in ("on_me", "waiting") for x in (sheet.get("tracker") or {}).get(k) or [])
    st = S.Store.open(path=path, readonly=True)
    ctx = SE.prepared(st, req["_client_scope"], G.START)
    keep = REL.taken_test(set(), ids, ctx["fold"])
    ev_item = {"kind": "snippet", "source_ids": [1], "locator": {"event_id": "c-acme-13"}}
    assert not keep(ev_item)
    assert keep({"kind": "snippet", "source_ids": [1], "locator": {"event_id": "c-globex-3"}})
    st.close()


def test_filter_text_drops_no_line_of_the_block(env):
    root, path = world(env)
    cap, sheet, _ = run(root, "codex", path)
    kids = [s for s in sheet["sources"] if s.get("type") == "evidence_item"]
    assert kids and not any(k.get("other_client_lines") for k in kids)


def test_preview_gives_the_ids_of_the_build_and_status_has_coverage(env, capsys):
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    cap, sheet, _ = run(root, "codex", path)
    built = sorted(s["item_id"] for s in sheet["sources"] if s.get("type") == "evidence_item")
    rq = env / "req.json"
    rq.write_text(json.dumps(G.request(root, "codex")), encoding="utf-8")
    h0 = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    os.environ["LT_EVIDENCE"] = "1"
    try:
        assert EM.main(["related", "--preview", "--json", "--request-json", "@" + str(rq), "--store", path]) == 0
        out = json.loads(capsys.readouterr().out)
        assert sorted(i["item_id"] for i in out["items"]) == built
        assert EM.main(["status", "--store", path]) == 0
        cov = json.loads(capsys.readouterr().out)["coverage"]
        assert cov["total"] >= cov["done"] > 0
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == h0


def test_a_kept_row_this_build_did_not_select_is_blanked_without_a_ledger(env):
    root, path = world(env)
    _cap, sheet, _ = run(root, "codex", path)
    x = next(s for s in sheet["sources"] if s.get("type") == "evidence_item")
    fact = {"label": "SSO", "text": "SSO is blocked.", "source_ids": [x["id"]], "locator": {"quote": "blocks"},
            "status": "found"}
    req = req_of(root, "codex", path, features={"evidence_store": True})
    assert B.build(req, emit=lambda **k: None,
                   responder=lambda s, u: json.dumps({"goal": "", "blocks": {"overview": [fact]}})).get("done")
    import shutil
    shutil.rmtree(REL.ledger_dir(path))         # a ledger lost or removed by hand (7.5 strict fallback)
    req2 = dict(req, evidence={"store": path, "exclude_items": [x["item_id"]]}, options={"blocks": ["agenda"]})
    res = B.build(req2, refresh=True, emit=lambda **k: None, responder=lambda s, u: json.dumps({"blocks": {}}))
    assert res.get("done"), res
    body = Path(res["sheet"]).read_text(encoding="utf-8")
    row = next(s for s in json.loads(body)["sources"] if s["id"] == x["id"])
    assert row["title"] == "" and row["reason"] == REL.LINES["gone"] and row["used"] == "skipped"
    rows = json.loads(body)["sources"]
    assert all(s["title"] == "" for s in rows if s["id"].startswith("s-ev-") and s.get("reason") == REL.LINES["gone"])
    assert len({s["n"] for s in rows}) == len(rows)


def test_topics_get_the_builds_scope(env, monkeypatch):
    root, path = world(env)
    seen = []
    real = SE.prepare_topics
    monkeypatch.setattr(SE, "prepare_topics", lambda st, as_of, scope=None, stale=False: seen.append(scope) or
                        real(st, as_of, scope, stale))
    req = CS.with_scope(G.request(root, "codex"))
    assert req["_client_scope"]
    _select(root, path)
    assert seen and all(sc == req["_client_scope"] for sc in seen)
