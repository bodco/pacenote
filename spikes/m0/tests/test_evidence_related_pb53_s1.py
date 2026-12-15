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
    _extract_fixture(st, extract_run, tech=False)
    path = str(st.path)
    st.close()
    return root, path


def _extract_fixture(st, extract_run=True, tech=True):
    """The authored extraction of the fixture (world); tech=True also writes the technical sync's (after a rebuild)."""
    if tech:
        extract(st, TECH, relations=[{"from": "e-item-13", "rel": "blocks", "to": "e-sso", "modality": "statement",
                                      "quote": "Item 13 blocks the SSO integration."}],
                claims=[{"subject": "e-idp", "predicate": "status", "value": "waiting", "modality": "statement",
                         "quote": "Waiting for client confirmation on the IdP."}])
    extract(st, "docs/shared/security.md", claims=[{"subject": "e-review", "predicate": "status", "value": "waiting",
                                                    "modality": "statement", "quote": LONG}])
    extract(st, CONTRACT, claims=[{"subject": "e-terms", "predicate": "value", "value": "net 45",
                                   "modality": "statement", "quote": "Payment terms are net 45."}])
    with st.conn:
        st.conn.execute("INSERT OR IGNORE INTO alias(entity_id, alias_norm, origin, status) VALUES"
                        " ('e-item-13', 'item 13', 'pm', 'accepted')")
        if extract_run:
            st.conn.execute("INSERT INTO run(kind, started_at, status) VALUES ('extract', ?, 'done')", (S.now_utc(),))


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
            out[sid] = body.split("\n=== END SOURCE")[0].split("\n=== SOURCE")[0].split("\n#####")[0].split("\n\n## ")[0].split(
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


def test_a_flag_off_build_imports_no_evidence_store_code(env):
    """Spec 4.4 and evidence/__init__: with the flag off a build loads only the flag check of the evidence package
    (review r7). A fresh process, since this file itself imports evidence.related."""
    import subprocess
    assert (B.EV_PARENT_ID, B.EV_CHILD_PREFIX) == (REL.PARENT_ID, REL.CHILD_PREFIX)
    code = ("import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
            "from pathlib import Path\n"
            "import prep_golden as G\n"
            "root = G.make_project(Path(sys.argv[3]) / 'Northpoint', False)\n"
            "cap = G.capture(root, 'codex', req_extra={'evidence': {'store': sys.argv[3] + '/none.sqlite'}})\n"
            "assert cap['res'].get('sheet'), cap['res']\n"
            "print(sorted(m for m in sys.modules if m.startswith('livetips_m0.evidence')))\n")
    tests = Path(__file__).parent
    out = subprocess.run([sys.executable, "-c", code, str(tests), str(tests.parent), str(env)], capture_output=True,
                         text=True, timeout=120, env=dict(os.environ, LT_SUPPORT_DIR=str(env / "support")), encoding="utf-8")
    assert out.returncode == 0, out.stderr[-2000:]
    assert json.loads(out.stdout.strip().splitlines()[-1].replace("'", '"')) == ["livetips_m0.evidence"]


@pytest.mark.parametrize("route", G.ROUTES)
@pytest.mark.parametrize("case", ["missing", "corrupt", "empty", "newer"])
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
    want = "not ready yet" if case == "empty" else "was not used"     # PB-158: no "index" in the PM's words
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
    assert any(f.startswith("~" + os.sep) for f in _abs_forms(root, CONTRACT))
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
    # keep runs before the k cut: with the first hits taken, a k=2 search still returns 2, the next untaken hits
    st = S.Store.open(path=path, readonly=True)
    try:
        req = CS.with_scope(G.request(root, "codex"))
        ctx = SE.prepared(st, req["_client_scope"], G.START)
        q = "Acme SSO item 13 security review rollout checklist"
        full = SE.search(st, q, mode="prep", budget=SE.Budget(k=1000, chars=0, ms=0), keep=lambda it: True,
                         ctx=ctx)["items"]
        assert len(full) >= 4
        gone = {(i["kind"], i["id"]) for i in full[:2]}
        drop = lambda it: (it["kind"], it["id"]) not in gone
        res = SE.search(st, q, mode="prep", budget=SE.Budget(k=2, chars=0, ms=0), keep=drop, ctx=ctx)
        assert [(i["kind"], i["id"]) for i in res["items"]] == [(i["kind"], i["id"]) for i in full[2:4]]
        assert res["taken_dropped"] == 2
    finally:
        st.close()


def test_a_kept_fact_shows_only_its_untaken_quote(env):
    """A claim first said in a taken file and confirmed later elsewhere is kept, shown with the untaken quote, its
    path and its date, and counted on that source."""
    root, path = world(env)
    old = "docs/shared/terms-old.md"
    G.put(root, old, "# Old terms\n\nPayment terms are net 45 per the old draft.\n", "2025-06-02")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, old, claims=[{"subject": "e-terms", "predicate": "value", "value": "net 45", "modality": "statement",
                              "quote": "Payment terms are net 45 per the old draft."}])
    st.close()
    terms = lambda b: [i for i in b["items"] if i["item_key"].startswith("claim:e-terms|")]
    free = terms(_select(root, path))
    assert len(free) == 1 and len(free[0]["quotes"]) == 2 and "old draft" in free[0]["text_rendered"]  # oldest first
    taken = terms(_select(root, path, taken={"paths": [str(root / old)], "tasks": []}))
    assert len(taken) == 1, "kept: one quote is not taken"
    it = taken[0]
    assert [q["uri"] for q in it["quotes"]] == [CONTRACT]
    assert "old draft" not in it["text_rendered"] and old not in it["text_rendered"]
    assert CONTRACT in it["text_rendered"] and "Payment terms are net 45." in it["text_rendered"]
    assert it["uri"] == CONTRACT and it["source_id"] == it["quotes"][0]["source_id"]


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


def test_the_20_item_cap_binds_before_the_characters():
    P = dict(REL.load_prep(), linked=40, per_source=40)
    items = [{"kind": "claim", "via": "text", "section": "linked", "source_id": 1, "uri": CONTRACT, "src_title": "terms",
              "said_at": "2026-11-01T00:00:00Z", "modality": "statement", "reason": "Matches the call: terms",
              "item_id": "{:016x}".format(n), "quotes": [{"quote": "Term {} is net 45.".format(n), "locator": {}}]}
             for n in range(30)]
    out = REL.cut(items, P)
    assert len(out) == 20 == P["items"]
    assert sum(len(i["text_rendered"]) for i in out) < P["chars"]          # the count bound, not the characters
    assert [i["n"] for i in out] == ["E{}".format(n) for n in range(1, 21)]


def test_budget_section_limits_hold(env):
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
    assert sum(1 for i in b["items"] if i["section"] == "linked") <= REL.load_prep()["linked"] == 14   # 10 until S2B


@pytest.mark.parametrize("route", ["codex", "code"])
def test_prompt_growth_with_the_character_cap_reached(env, monkeypatch, route):
    """The section limits are raised so the 12,000 characters bind, not the passage count: the block is then as big
    as it can be, and the prompt grows by at most 15,300 characters on a packed and on a Claude route."""
    root, path = world(env)
    st = S.Store.open(path=path)
    for i in range(40):
        G.put(root, "docs/shared/extra-{:02d}.md".format(i), "# Extra {}\n\n".format(i) + ("Acme weekly status rollout "
              "checklist line {} with a long tail of words to fill the passage. ".format(i) * 30) + "\n", "2026-11-14")
    IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    real = REL.load_prep
    big = lambda rules_dir=None: dict(real(rules_dir), passages=20, linked=20)
    monkeypatch.setattr(REL, "load_prep", big)
    P = big()
    assert P["chars"] == 12000 and P["items"] == 20 and P["chars_with_headers"] == 15000
    b = _select(root, path, prep=dict(P, ms=0))
    kids = REL.children(b)
    used = sum(len(k["text"]) for k in kids)
    longest = max(len(k["text"]) for k in kids)
    assert len(kids) < 20 and used <= 12000 and used > 12000 - longest - 200, (len(kids), used)   # the cap bound
    cap_on, sheet_on, _z = run(root, route, path)
    cap_off, _s2, _z2 = run(root, route, path, flag=False)
    sheet_kids = [s for s in sheet_on["sources"] if s.get("type") == "evidence_item" and s.get("used") == "full"]
    assert 10 < len(sheet_kids) < 20 and len(ev_texts(cap_on["prompt"])) == len(sheet_kids)
    growth = len(cap_on["prompt"]) - len(cap_off["prompt"])
    assert 12000 < growth <= 15300, growth      # near the cap, never over the stated bound


def test_ties_at_the_cut_by_item_key_survive_a_rebuild(env):
    """A rebuild renumbers every store row; with the same files and the same extraction applied again, the items,
    their keys and ids, their place at the cut and their rendered text are the same."""
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    a = _select(root, path)["items"]
    st = S.Store.open(path=path)
    EM.rebuild(st, str(root), quiet_s=0, voices={})
    _extract_fixture(st)
    st.close()
    b = _select(root, path)["items"]
    view = lambda items: [(i["item_key"], i["item_id"], i["n"], i["section"], i["text_rendered"]) for i in items]
    assert a and view(a) == view(b)
    assert {i["item_key"].split(":")[0] for i in a} >= {"snippet", "claim"}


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


def test_topic_sentence_renders_the_fact_refs_it_cites():
    P = REL.load_prep()
    it = {"kind": "topic", "via": "topic", "reason": "AI summary of the topic SSO integration, written from 2 facts."
          " Not evidence.", "text": "The SSO rollout waits on the IdP.", "frefs": ["f1", "f3"]}
    text = REL.render(it, "E5", P)
    assert text.endswith("The SSO rollout waits on the IdP. (AI summary, not evidence; cites f1, f3)")
    assert "said in" not in text and "confirm" not in text


def test_topic_refs_are_numbered_per_topic_in_cite_order(env, monkeypatch):
    root, path = world(env)
    sents = [{"kind": "topic", "id": 1, "topic": 7, "text": "One.", "cites": [{"kind": "claim", "id": 4}]},
             {"kind": "topic", "id": 2, "topic": 7, "text": "Two.", "cites": [{"kind": "edge", "id": 2},
                                                                             {"kind": "claim", "id": 4}]}]
    monkeypatch.setattr(SE, "ask_global", lambda *a, **k: {"topics": [{"id": 7, "label": "SSO integration",
                                                                         "sentences": sents}]})
    b = _select(root, path)
    tops = {i["text"]: i for i in b["items"] if i["kind"] == "topic"}
    assert set(tops) == {"One.", "Two."}
    assert tops["One."]["frefs"] == ["f1"] and tops["Two."]["frefs"] == ["f2", "f1"]
    assert tops["Two."]["text_rendered"].endswith("Two. (AI summary, not evidence; cites f2, f1)")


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


@pytest.mark.parametrize("plan", ["passes", "compress"])
@pytest.mark.parametrize("route", ["codex", "local"])
def test_a_unchanged_with_the_plan_passes_and_compress(env, plan, route):
    """Spec 4.2: the block changes nothing of A's size plan with the PM's plan passes or compress too (review r7)."""
    root, path = world(env, near=True)
    _on, sheet_on, _ = run(root, route, path, plan=plan)
    _off, sheet_off, _ = run(root, route, path, flag=False, plan=plan)
    assert sheet_on["size_report"]["plan"]["mode"] == sheet_off["size_report"]["plan"]["mode"] == plan
    kids = [s for s in sheet_on["sources"] if s.get("type") == "evidence_item"]
    assert kids
    if route == "local":            # near the local limit the block would change A's plan: left out whole
        assert all(k["used"] == "skipped" and k["reason"] == REL.LINES["left_out"] for k in kids)
    else:
        assert all(k["used"] == "full" for k in kids)
    assert _a_view(sheet_on)[0] == _a_view(sheet_off)[0]
    kids = {k["id"] for k in kids}
    assert B._plan_sig(sheet_on["size_report"], kids) == B._plan_sig(sheet_off["size_report"], kids)


def test_a_source_arriving_marked_skipped_is_packed_as_with_the_flag_off(env):
    """Only the items the client filter held back leave the packing set, never an A row (review r7, usable0)."""
    root, path = world(env)
    srcs = G.request(root, "codex")["sources"] + [
        {"id": "s9", "type": "file", "path": str(root / "docs" / "globex" / "plan.md"), "title": "globex plan",
         "used": "skipped"}]
    on, sheet_on, _ = run(root, "codex", path, sources=srcs)
    off, sheet_off, _ = run(root, "codex", path, flag=False, sources=srcs)
    assert ev_texts(on["prompt"])
    assert _a_view(sheet_on) == _a_view(sheet_off)
    assert ("invoice export by Friday" in on["prompt"]) == ("invoice export by Friday" in off["prompt"])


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
    sw_kids = [s for s in sheet_sw["sources"] if s.get("type") == "evidence_item"]
    assert sw_kids and all(k["used"] == "skipped" and k["reason"] == REL.LINES["left_out"] for k in sw_kids)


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
    keys = [i["item_key"] for i in _select(root, path)["items"]]
    assert keys
    for p in root.rglob("*"):                   # no plain item_key in any file under the project root
        if p.is_file():
            body = p.read_text(encoding="utf-8", errors="replace")
            assert not any(k in body for k in keys), p
            if ".sheet" in p.name:
                assert not any(x in body for x in ("snippet:", "claim:", "edge:", "topic:")), p


def test_incoming_ev_rows_are_dropped_and_ids_survive_a_reorder(env):
    root, path = world(env)
    cap1, sheet1, _ = run(root, "codex", path)
    stale = {"id": "s-ev-0000000000000000", "type": "evidence_item", "title": "Project memory: old", "text": "old quote"}
    cap2, sheet2, _ = run(root, "codex", path, sources=G.request(root, "codex")["sources"] + [stale])
    assert "old quote" not in cap2["prompt"]
    assert set(ev_texts(cap1["prompt"])) == set(ev_texts(cap2["prompt"]))
    # flag off after on: the old rows of the block are dropped, the sheet keeps no row of them
    parent = {"id": "s-evidence", "type": "evidence", "title": "Project memory", "text": ""}
    cap3, sheet3, _ = run(root, "codex", path, flag=False,
                          sources=G.request(root, "codex")["sources"] + [stale, parent])
    assert "old quote" not in cap3["prompt"]
    assert cap3["prompt"] == (G.GOLD / "codex.txt").read_text(encoding="utf-8")
    assert not any(REL.is_ev_row(s) for s in sheet3["sources"])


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


def test_an_item_the_client_filter_holds_back_never_reaches_the_snapshot(env, monkeypatch):
    """A store leak (simulated: one child gets a line about the other client): the build drops the item whole, and the
    snapshot, its sources and the ledger hold none of it; its sheet row keeps no title or reason."""
    root, path = world(env)
    real, held = REL.children, []

    def leaky(block):
        kids = real(block)
        if kids:
            kids[0] = dict(kids[0], text=kids[0]["text"] + "\nGlobex asked David for the renewal terms.")
            held.append(kids[0]["id"])
        return kids
    monkeypatch.setattr(REL, "children", leaky)
    _cap, sheet, _ = run(root, "codex", path)
    assert held
    iid = held[0][len(REL.CHILD_PREFIX):]
    snaps = list(REL.snap_dir(path).glob("*.evidence.json"))
    leds = list(REL.ledger_dir(path).glob("*.json"))
    assert snaps and leds
    doc = json.loads(snaps[0].read_text(encoding="utf-8"))
    assert doc["items"] and iid not in {i["item_id"] for i in doc["items"]}
    assert set(REL._used_uris(doc)) == {s["uri"] for s in doc["sources"]}       # no source entry of the dropped item only
    assert not REL.check_snapshot(doc)
    assert iid not in json.loads(leds[0].read_text(encoding="utf-8"))["items"]
    row = next(s for s in sheet["sources"] if s["id"] == held[0])
    assert row["used"] == "skipped" and not row.get("title")


@pytest.mark.parametrize("auto_pick", [None, 12])
def test_preview_gives_the_ids_of_the_build_and_status_has_coverage(env, capsys, monkeypatch, auto_pick):
    """auto_pick: the app sends it (Prepare without the wizard); the folder files it picks are taken in the build and
    in the preview alike (one source list, build.gather_sources). The preview never takes the project lock."""
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    kw = {"auto_pick": auto_pick} if auto_pick else {}
    cap, sheet, _ = run(root, "codex", path, **kw)
    built = sorted(s["item_id"] for s in sheet["sources"] if s.get("type") == "evidence_item")
    if auto_pick:
        _c, plain, _z = run(root, "codex", path)
        assert built and set(built) < {s["item_id"] for s in plain["sources"] if s.get("type") == "evidence_item"}
    rq = env / "req.json"
    rq.write_text(json.dumps(G.request(root, "codex", **kw)), encoding="utf-8")
    h0 = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    locks = []
    monkeypatch.setattr(S.Store, "project_lock", lambda self, *a: locks.append(1))
    os.environ["LT_EVIDENCE"] = "1"
    try:
        assert EM.main(["related", "--preview", "--json", "--request-json", "@" + str(rq), "--store", path]) == 0
        out = json.loads(capsys.readouterr().out)
        assert sorted(i["item_id"] for i in out["items"]) == built
        assert not locks
        assert EM.main(["status", "--store", path]) == 0
        cov = json.loads(capsys.readouterr().out)["coverage"]
        assert cov["total"] >= cov["done"] > 0
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == h0


def test_preview_takes_the_custom_blocks_sources_as_the_build(env, capsys):
    """Merge with main (PB-101): a custom block's whole file is taken in the build (its evidence items stay out) and in
    the preview alike, since both read the request's blocks through build.request_blocks and gather_sources; a file
    the block reads by sections only is taken in neither."""
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    _c, plain, _z = run(root, "codex", path)
    def on(sheet_, name):       # the build's items quoting this file (a row's title names its file)
        return {s["item_id"] for s in sheet_["sources"] if s.get("type") == "evidence_item"
                and name in str(s.get("title") or "")}
    terms, security = on(plain, "contract-terms.md"), on(plain, "security.md")
    assert terms and security, [s.get("title") for s in plain["sources"]]   # both files feed the plain build's block
    blocks = [{"type": "overview"},
              {"type": "custom", "id": "b-custom-terms", "title": "Terms",
               "custom": {"sources": [{"kind": "file", "path": str(root / CONTRACT)}]}},
              {"type": "custom", "id": "b-custom-security", "title": "Security",
               "custom": {"sources": [{"kind": "file", "path": str(root / "docs/shared/security.md"), "sections": "1"}]}}]
    _c, sheet, _z = run(root, "codex", path, blocks=blocks)
    built = sorted(s["item_id"] for s in sheet["sources"] if s.get("type") == "evidence_item")
    assert not on(sheet, "contract-terms.md")               # the custom block's whole file is taken
    assert on(sheet, "security.md")                         # a file read by sections only is not
    rq = env / "req-custom.json"
    rq.write_text(json.dumps(dict(G.request(root, "codex"), blocks=blocks)), encoding="utf-8")
    os.environ["LT_EVIDENCE"] = "1"
    try:
        assert EM.main(["related", "--preview", "--json", "--request-json", "@" + str(rq), "--store", path]) == 0
        out = json.loads(capsys.readouterr().out)
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert sorted(i["item_id"] for i in out["items"]) == built
    # without the blocks the preview takes neither file: it would differ from this build
    rq.write_text(json.dumps(G.request(root, "codex")), encoding="utf-8")
    os.environ["LT_EVIDENCE"] = "1"
    try:
        assert EM.main(["related", "--preview", "--json", "--request-json", "@" + str(rq), "--store", path]) == 0
        bare = json.loads(capsys.readouterr().out)
    finally:
        os.environ.pop("LT_EVIDENCE", None)
    assert sorted(i["item_id"] for i in bare["items"]) != built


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
    # the keys the app's decoder needs (CoreChecks evidenceRowsPB53): every evidence row, also a blanked one, and
    # every fact, also one citing an s-ev row
    for s in rows:
        if REL.is_ev_row(s):
            assert {"id", "n", "type", "title", "access", "used"} <= set(s), s
    facts = [f for b in json.loads(body)["blocks"] for f in b.get("facts") or []]
    assert any(x["id"] in f.get("source_ids", []) for f in facts)
    assert all({"id", "text", "source_ids", "status", "origin"} <= set(f) for f in facts)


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


# ---------------------------------------------------------------- walk, Tracker and ids (S1 acceptance gaps)

def test_walk_skips_same_as_and_suggestions_and_needs_both_ends_visible(env):
    root, path = world(env)
    q = "Item 13 blocks the SSO integration."
    st = S.Store.open(path=path)
    extract(st, TECH, relations=[
        {"from": "e-item-13", "rel": "same_as", "to": "e-twin", "modality": "statement", "quote": q},
        {"from": "e-item-13", "rel": "depends_on", "to": "e-guess", "modality": "statement", "quote": q,
         "suggestion": True}],
            # an accepted claim on the far end of the suggested edge: the product walk must never reach it
            claims=[{"subject": "e-guess", "predicate": "status", "value": "blocked", "modality": "statement",
                     "quote": q}])
    extract(st, CONTRACT, relations=[{"from": "e-item-13", "rel": "mentions", "to": "e-terms-doc",
                                      "modality": "statement", "quote": "Payment terms are net 45."}])
    contract = st.one("SELECT id FROM source WHERE uri=?", (CONTRACT,))[0]
    st.close()
    st = S.Store.open(path=path, readonly=True)
    try:
        def ends(items):
            return {x for i in items if i.get("kind") == "edge" for x in (i.get("src"), i.get("dst"))}
        got, meta, _s = REL.walk(st, ["e-item-13"], k=20, scope=None, as_of=None, exclude=(), suggestions=False)
        assert {"e-sso", "e-terms-doc"} <= ends(got)
        assert not any(i.get("rel") == "same_as" or i.get("status") == "suggestion" for i in got)
        assert not {"e-twin", "e-guess"} & ends(got)
        # round 9 blocker: a suggested edge is not a path (spec 5.2 step 3): no claim of its far end, no path over it
        assert not any(i.get("kind") == "claim" and i.get("subject") == "e-guess" for i in got)
        assert not any(step[2] == "e-guess" or step[0] == "e-guess" for m in meta for step in m["path"])
        bench, _m, _s = REL.walk(st, ["e-item-13"], k=20, scope=None, as_of=None, exclude=())
        assert any(i.get("status") == "suggestion" for i in bench)          # the bench's walk keeps suggestions
        assert not any(i.get("rel") == "same_as" for i in bench)            # no walk ever follows same_as
        # the far end visible only through a source the request excludes: no edge to it
        hid, _m, _s = REL.walk(st, ["e-item-13"], k=20, scope=None, as_of=None, exclude=(contract,), suggestions=False)
        assert "e-terms-doc" not in ends(hid) and "e-sso" in ends(hid)
        SE.prepare(st, None, None, (contract,))
        vis = {r[0] for r in st.q("SELECT id FROM _ent")}
        assert ends(hid) <= vis                                             # both ends of every walked edge visible
    finally:
        st.close()


def test_walk_suggested_edge_does_not_block_a_later_accepted_route(env):
    """Round 9: before, a suggested edge marked its far end seen, so an accepted 2-hop route to it was lost."""
    root, path = world(env)
    q = "Item 13 blocks the SSO integration."
    st = S.Store.open(path=path)
    extract(st, TECH, relations=[
        {"from": "e-item-13", "rel": "depends_on", "to": "e-guess", "modality": "statement", "quote": q,
         "suggestion": True},
        {"from": "e-sso", "rel": "mentions", "to": "e-guess", "modality": "statement", "quote": q}],
            claims=[{"subject": "e-guess", "predicate": "status", "value": "blocked", "modality": "statement",
                     "quote": q}])
    st.close()
    st = S.Store.open(path=path, readonly=True)
    try:
        got, meta, _s = REL.walk(st, ["e-item-13"], k=40, scope=None, as_of=None, exclude=(), suggestions=False)
        hits = [(i, m) for i, m in zip(got, meta) if i.get("kind") == "claim" and i.get("subject") == "e-guess"]
        assert hits, "the accepted route item-13 -> sso -> guess must reach e-guess"
        for _i, m in hits:
            assert m["depth"] == 2
            assert [s[1] for s in m["path"]] == ["blocks", "mentions"]        # only accepted edges on the path
    finally:
        st.close()


def test_select_never_returns_another_clients_items(env):
    """Spec: client scope before ranking. The fixture holds Globex files and a Globex register line."""
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    try:
        globex = {r[0] for r in st.q("SELECT id FROM source WHERE lower(uri) LIKE '%globex%'")}
    finally:
        st.close()
    assert globex
    b = _select(root, path)
    assert b["items"]
    for it in b["items"]:
        assert not set(it.get("source_ids") or []) & globex
        assert "globex" not in (it.get("uri") or "").lower()
        assert "globex" not in str((it.get("locator") or {}).get("event_id") or "").lower()
        assert "globex" not in (it.get("text") or "").lower()


def test_tracker_cap_and_twin_decide_what_is_taken(env, tmp_path):
    from livetips_m0.sheet import tracker as TR
    words = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa quebec"
             " romeo sierra tango uniform victor whiskey xray yankee zulu").split()
    ev = [{"op": "add", "id": "c-me-{:02d}".format(i), "text": "Call " + w, "owner": "me", "project": "Reg",
           "created": "2026-11-{:02d}".format(1 + i % 20), "due": "", "by": "me"} for i, w in enumerate(words)]
    twin = {"op": "add", "text": "Confirm the IdP owner", "owner": "Mike", "project": "Reg", "due": "", "by": "me"}
    # the same task in two registers (a folder added to the call twice): the Tracker lists it once
    for name, evs in (("Reg", ev + [dict(twin, id="c-twin-a", created="2026-11-05")]),
                      ("Other", [dict(twin, id="c-twin-b", created="2026-11-06")])):
        (tmp_path / name / "live").mkdir(parents=True)
        (tmp_path / name / "live" / "commitments.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs),
                                                                     encoding="utf-8")
    tr = TR.collect({"project": {"root": str(tmp_path / "Reg")}, "folders": [str(tmp_path / "Other")],
                     "today": "2026-11-25"})
    on_me = {i for x in tr["on_me"] for i in x["ids"]}
    assert len(tr["on_me"]) == TR.ON_ME_MAX and len(on_me) == TR.ON_ME_MAX
    cut = {e["id"] for e in ev[:26]} - on_me
    assert len(cut) == 1                                   # the task the 25 cap cut is not taken
    waiting = [x for x in tr["waiting"] if x["text"] == "Confirm the IdP owner"]
    assert len(waiting) == 1 and set(waiting[0]["ids"]) == {"c-twin-a", "c-twin-b"}    # the deduped twin is taken
    keep = REL.taken_test(set(), on_me | set(waiting[0]["ids"]), {})
    assert not keep({"kind": "snippet", "source_ids": [1], "locator": {"event_id": "c-twin-b"}})
    assert keep({"kind": "snippet", "source_ids": [1], "locator": {"event_id": cut.pop()}})


@pytest.mark.parametrize("first", ["other", "own"])
def test_another_clients_twin_never_adds_its_id_to_this_clients_task(tmp_path, first):
    """Merge with main (PB-73 order): the scope check runs before the twin check, so another client's item with the
    same text neither hides this client's task (either order) nor makes its own id count as taken."""
    from livetips_m0.sheet import tracker as TR
    add = lambda cid, client: {"v": 1, "op": "add", "id": cid, "text": "Send the pilot quote", "owner": "me",  # noqa: E731
                               "series": "|weeklysync", "client": client, "created": "2026-11-10T10:00:00+00:00"}
    # two registers (a folder added to the call), read in this order: the twin check is across them
    regs = [("A", add("c-gggggggggg", "globex")), ("B", add("c-aaaaaaaaaa", "acme"))]
    if first == "own":
        regs.reverse()
    for name, e in regs:
        (tmp_path / name / "live").mkdir(parents=True)
        (tmp_path / name / "live" / "commitments.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    scope = {"client": "acme", "others": ["globex"], "folders": {}, "root": str(tmp_path / regs[0][0]), "why": "test"}
    tr = TR.collect({"project": {"root": str(tmp_path / regs[0][0])}, "folders": [str(tmp_path / regs[1][0])],
                     "today": "2026-11-17", "_client_scope": scope})
    rows = tr["on_me"] + tr["waiting"]
    assert [x["ids"] for x in rows] == [["c-aaaaaaaaaa"]] and tr["other_client"] == 1


def test_a_taken_task_still_seeds_the_walk(env):
    root, path = world(env)
    st = S.Store.open(path=path)
    extract(st, TECH, relations=[{"from": "c-acme-13", "rel": "blocks", "to": "e-sso-mapping", "modality": "statement",
                                  "quote": "Item 13 blocks the SSO integration."}])
    st.close()
    from livetips_m0.sheet import tracker as TR
    req = CS.with_scope(G.request(root, "codex"))
    inp = REL.build_inputs(req, [], TR.collect(req))
    assert "c-acme-13" in inp["taken"]["tasks"]
    st = S.Store.open(path=path, readonly=True)
    try:
        b = REL.select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                       root=str(root), stems=inp["stems"], prep=dict(REL.load_prep(), ms=0))
    finally:
        st.close()
    assert any(s["id"] == "c-acme-13" for s in b["_seeds"])
    assert any(i.get("root") == "c-acme-13" and "e-sso-mapping" in i["item_key"] for i in b["items"])


def test_a_seed_fact_whose_only_quotes_are_taken_is_dropped_in_select(env):
    """5.2 step 6 on the seed route (review r10): a fact on a seed entity stated only in a taken file leaves the block
    and is counted as taken_dropped; a fact on the same seed also stated in an untaken file stays with that quote."""
    root, path = world(env)
    only, both = "docs/acme/item-13-notes.md", "docs/acme/item-13-recap.md"
    G.put(root, only, "# Item 13 notes\n\nItem 13 owner is Sarah from the platform team.\n"
                      "Item 13 target date is December 5 per the notes.\n", "2026-11-13")
    G.put(root, both, "# Item 13 recap\n\nItem 13 target date is December 5.\n", "2026-11-14")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, only, claims=[
        {"subject": "c-acme-13", "predicate": "owner", "value": "Sarah", "modality": "statement",
         "quote": "Item 13 owner is Sarah from the platform team."},
        {"subject": "c-acme-13", "predicate": "due", "value": "December 5", "modality": "statement",
         "quote": "Item 13 target date is December 5 per the notes."}])
    extract(st, both, claims=[{"subject": "c-acme-13", "predicate": "due", "value": "December 5",
                               "modality": "statement", "quote": "Item 13 target date is December 5."}])
    st.close()
    owner = lambda b: [i for i in b["items"] if i["item_key"].startswith("claim:c-acme-13|owner|")]
    due = lambda b: [i for i in b["items"] if i["item_key"].startswith("claim:c-acme-13|due|")]
    free = _select(root, path)
    assert any(s["id"] == "c-acme-13" for s in free["_seeds"])
    assert [(i["via"], i["root"]) for i in owner(free)] == [("seed", "c-acme-13")]    # control: the seed route
    assert [(i["via"], len(i["quotes"])) for i in due(free)] == [("seed", 2)]
    assert free["counts"].get("taken_dropped", 0) == 0
    taken = _select(root, path, taken={"paths": [str(root / only)], "tasks": []})
    assert not owner(taken), "a seed fact stated only in a taken file never reaches the block"
    assert taken["counts"].get("taken_dropped", 0) == 1
    assert taken["counts"]["hits_taken"] == free["counts"]["hits_taken"], "the drop is select's, not the search's"
    rest = {i["item_key"] for i in free["items"]} - {i["item_key"] for i in owner(free)}
    assert rest <= {i["item_key"] for i in taken["items"]}, "the drop skips one item, every other item stays"
    kept = due(taken)
    assert [i["via"] for i in kept] == ["seed"]
    assert [q["uri"] for q in kept[0]["quotes"]] == [both] and kept[0]["uri"] == both
    assert only not in kept[0]["text_rendered"] and "December 5" in kept[0]["text_rendered"]


def test_every_item_key_survives_a_store_rebuild(env):
    from livetips_m0.evidence import __main__ as EM
    root, path = world(env)
    a = sorted(i["item_key"] for i in _select(root, path)["items"])
    st = S.Store.open(path=path)
    ids0 = {r[0] for r in st.q("SELECT id FROM claim")}
    EM.rebuild(st, str(root), quiet_s=0, voices={})
    _entity(st, "e-pad")
    with st.conn:               # occupy the old row ids, so the extraction below comes back renumbered
        for i in range(len(ids0) + 2):
            st.conn.execute("INSERT INTO claim(subject_id, predicate, value, modality, said_at, status, origin, nkey)"
                            " VALUES ('e-pad', 'said', ?, 'statement', '2026-01-01', 'accepted', 'llm', ?)",
                            (str(i), "pad|" + str(i)))
    # the extraction back as the worker brings it (from the files' text), under new row ids
    extract(st, TECH, relations=[{"from": "e-item-13", "rel": "blocks", "to": "e-sso", "modality": "statement",
                                  "quote": "Item 13 blocks the SSO integration."}],
            claims=[{"subject": "e-idp", "predicate": "status", "value": "waiting", "modality": "statement",
                     "quote": "Waiting for client confirmation on the IdP."}])
    extract(st, "docs/shared/security.md", claims=[{"subject": "e-review", "predicate": "status", "value": "waiting",
                                                    "modality": "statement", "quote": LONG}])
    extract(st, CONTRACT, claims=[{"subject": "e-terms", "predicate": "value", "value": "net 45",
                                   "modality": "statement", "quote": "Payment terms are net 45."}])
    with st.conn:
        st.conn.execute("DELETE FROM claim WHERE subject_id='e-pad'")
        st.conn.execute("INSERT INTO run(kind, started_at, status) VALUES ('extract', ?, 'done')", (S.now_utc(),))
    assert not ids0 & {r[0] for r in st.q("SELECT id FROM claim")}     # every claim row has a new id
    st.close()
    b = sorted(i["item_key"] for i in _select(root, path)["items"])
    assert a == b


def test_a_regenerated_topic_summary_with_the_same_text_keeps_its_key():
    class _St:
        def __init__(self, claims, edges):
            self.claims, self.edges = claims, edges

        def one(self, sql, args):
            return (self.claims.get(args[0]),) if "FROM claim" in sql else self.edges.get(args[0])
    first = _St({3: "e-terms|value|statement|3f04174b98"}, {5: ("e-item-13", "blocks", "e-sso", "statement")})
    again = _St({41: "e-terms|value|statement|3f04174b98"}, {77: ("e-item-13", "blocks", "e-sso", "statement")})
    t1 = {"kind": "topic", "id": 2, "text": "SSO: item 13 blocks it; terms are net 45.",
          "cites": [{"kind": "claim", "id": 3}, {"kind": "edge", "id": 5}]}
    t2 = dict(t1, id=9, cites=[{"kind": "edge", "id": 77}, {"kind": "claim", "id": 41}])
    assert REL.item_key(t1, first) == REL.item_key(t2, again)               # renumbered rows, same text: same key
    assert REL.item_key(dict(t2, text="SSO: changed."), again) != REL.item_key(t1, first)


def test_the_calls_own_stems_exclude_its_brief_and_sheet_too(env):
    root, path = world(env)
    stem = "2026-11-12-1400-acme-technical-sync"
    for ext, body in ((".brief.md", "# Brief\n\nThe brief names the SSO tenant.\n"),
                      (".sheet.md", "# Sheet\n\nThe sheet names the SSO tenant.\n")):
        G.put(root, "live/2026-11-12-acme-technical-sync/" + stem + ext, body, "2026-11-12")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    st.close()
    st = S.Store.open(path=path, readonly=True)
    try:
        own = {r[0] for r in st.q("SELECT id FROM source WHERE uri LIKE ?", ("live/2026-11-12-acme-technical-sync/%",))}
        ids, _u, _m = REL.source_ids(st, [], root=str(root), stems=[stem])
        assert own and own <= ids
    finally:
        st.close()


def _also_elsewhere(root, path):
    # a shared copy the call's words also reach ("Acme"): the same claim, stated in a second file
    G.put(root, "docs/shared/terms-copy.md", "# Acme terms copy\n\nPayment terms are net 45.\n", "2026-11-14")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, "docs/shared/terms-copy.md", claims=[{"subject": "e-terms", "predicate": "value", "value": "net 45",
                                                      "modality": "statement", "quote": "Payment terms are net 45."}])
    st.close()


def test_exclude_paths_from_the_request_hide_a_fact_stated_only_there(env):
    root, path = world(env)
    on, _s, _z = run(root, "codex", path)
    assert "net 45" in "\n".join(ev_texts(on["prompt"]).values())
    for form in _abs_forms(root, CONTRACT):
        cap, _s, _z = run(root, "codex", path, evidence={"store": path, "exclude_paths": [form]})
        assert "net 45" not in "\n".join(ev_texts(cap["prompt"]).values()), form


ROOT_FILE = "acme-root-notes.md"
ROOT_QUOTE = "Acme invoices go out on the fifth working day."


def _root_file(root, path):
    # a file straight in the project root, the only source of its fact
    G.put(root, ROOT_FILE, "# Acme root notes\n\n" + ROOT_QUOTE + "\n", "2026-11-14")
    st = S.Store.open(path=path)
    IG.ingest(st, str(root), quiet_s=0, voices={})
    extract(st, ROOT_FILE, claims=[{"subject": "e-terms", "predicate": "invoice_day", "value": "fifth working day",
                                    "modality": "statement", "quote": ROOT_QUOTE}])
    st.close()


def _root_forms(root):
    home = str(Path.home())
    tilde = str(root).replace(home, "~", 1)
    assert tilde.startswith("~" + os.sep)
    return [ROOT_FILE, str(root / ROOT_FILE), str(root), str(root) + "/", tilde, tilde + "/", ".",
            str(root.parent), str(root.parent) + "/"]


def test_the_project_root_as_a_path_matches_every_file_under_it(env, monkeypatch):
    """Spec 5.1 step 4: a folder matches every source under it, the project root too (review r7 blocker)."""
    monkeypatch.setenv("HOME", str(env))
    root, path = world(env)
    _root_file(root, path)
    st = S.Store.open(path=path, readonly=True)
    smap = REL.source_map(st)
    files = {s["id"] for s in smap}
    own = st.one("SELECT id FROM source WHERE uri=?", (ROOT_FILE,))[0]
    assert files and all(REL._under_root(s) for s in smap)
    # sources that are not files under the root: a Tracker row, a web page, a file outside the root; and a file
    # under the root whose name has a colon (still a file)
    top = max(files)
    extra = [dict(smap[0], id=top + 1, uri="notion:0123456789abcdef0123456789abcdef", kind="tracker", ext_id=None),
             dict(smap[0], id=top + 2, uri="https://example.com/acme", kind="web_page", ext_id=None),
             dict(smap[0], id=top + 3, uri="/elsewhere/acme.md", kind="file", ext_id=None),
             dict(smap[0], id=top + 4, uri="Meeting: Acme.md", kind="file", ext_id=None),
             dict(smap[0], id=top + 5, uri=os.path.realpath(str(root.parent / "Other" / "acme.md")), kind="file",
                  ext_id=None)]
    above = (str(root.parent), str(root.parent) + "/")
    for form in _root_forms(root):
        ids, unmatched, _ = REL.source_ids(st, [form], root=str(root), smap=smap + extra)
        assert own in ids and unmatched == 0, form
        if form not in (ROOT_FILE, str(root / ROOT_FILE)):
            assert ids == files | {top + 4} | ({top + 5} if form in above else set()), form
        assert not ids & {top + 1, top + 2, top + 3}, form
    st.close()
    on, _s, _z = run(root, "codex", path)
    assert "fifth working day" in "\n".join(ev_texts(on["prompt"]).values())
    for form in _root_forms(root):
        cap, _s, _z = run(root, "codex", path, evidence={"store": path, "exclude_paths": [form]})
        assert "fifth working day" not in "\n".join(ev_texts(cap["prompt"]).values()), form


def test_exclude_paths_keep_a_fact_also_stated_elsewhere(env):
    root, path = world(env)
    _also_elsewhere(root, path)
    b = _select(root, path, exclude=[str(root / CONTRACT)])
    hit = [i for i in b["items"] if "net 45" in i["text_rendered"]]
    assert hit and all(q.get("source_id") != _sid(path, CONTRACT) for i in hit for q in REL._quotes(i))


def _sid(path, uri):
    st = S.Store.open(path=path, readonly=True)
    try:
        return st.one("SELECT id FROM source WHERE uri=?", (uri,))[0]
    finally:
        st.close()


def test_a_stale_scope_says_scope_stale(env):
    root, path = world(env)
    assert CS.with_scope(G.request(root, "codex"))["_client_scope"]
    assert _select(root, path)["scope_stale"] is False
    st = S.Store.open(path=path)
    with st.conn:
        st.set_meta("label_universe", '["acme"]')       # the folder list changed after the last index (globex new)
    st.close()
    b = _select(root, path)
    assert b["scope_stale"] is True
    req = CS.with_scope(G.request(root, "codex"))
    assert REL.LINES["scope_stale"].format(client="Acme") in REL.readiness_lines(b["readiness"], len(b["items"]),
                                                                                  req["_client_scope"], True)


def test_ms_stops_selection_inside_the_walk(env, monkeypatch):
    root, path = world(env)
    st = S.Store.open(path=path, readonly=True)
    try:
        calls = []
        got, _m, stats = REL.walk(st, ["e-item-13", "e-sso"], k=20, scope=None, as_of=None, exclude=(),
                                  deadline=lambda: calls.append(1) or len(calls) > 1)
        assert stats["truncated"] and stats["cards"] == 1      # checked before every card, not only between roots
    finally:
        st.close()
    real = SE.entity_card
    monkeypatch.setattr(SE, "entity_card", lambda *a, **k: time.sleep(0.02) or real(*a, **k))
    b = _select(root, path, prep=dict(REL.load_prep(), ms=1))
    assert b["truncated"] is True


def test_ms_running_out_in_the_search_marks_the_block_truncated(env, monkeypatch):
    """The clock passes `ms` inside the search: the topics are skipped and the parent row says the block stopped."""
    root, path = world(env)
    clock = [1000.0]

    class Clock:
        @staticmethod
        def monotonic():
            return clock[0]
    monkeypatch.setattr(REL, "time", Clock)
    real = SE.search
    monkeypatch.setattr(SE, "search", lambda *a, **k: clock.__setitem__(0, clock[0] + 60) or real(*a, **k))
    topics = []
    real_g = SE.ask_global
    monkeypatch.setattr(SE, "ask_global", lambda *a, **k: topics.append(1) or real_g(*a, **k))
    b = _select(root, path, prep=dict(REL.load_prep(), ms=3000))
    assert b["truncated"] is True and not topics and b["items"]      # the ranked part is kept
    clock[0] = 1000.0
    monkeypatch.setattr(SE, "search", real)
    b = _select(root, path, prep=dict(REL.load_prep(), ms=3000))
    assert b["truncated"] is False and topics


def test_a_file_read_by_sections_only_is_not_taken_whole(env):
    root, _path = world(env)
    f = str(root / TECH)
    req = CS.with_scope(G.request(root, "codex"))
    whole = REL.build_inputs(req, [{"path": f}], None)["taken"]["paths"]
    part = REL.build_inputs(req, [{"path": f, "sections": ["Decisions"]}], None)["taken"]["paths"]
    assert f in whole and f not in part


def test_chars_zero_means_no_limit_in_the_cut(env):
    root, path = world(env)
    base = _select(root, path)
    assert base["items"]
    free = _select(root, path, prep=dict(REL.load_prep(), ms=0, chars=0, chars_with_headers=0))
    assert [i["item_key"] for i in free["items"]] == [i["item_key"] for i in base["items"]]
    tight = _select(root, path, prep=dict(REL.load_prep(), ms=0, chars=1, chars_with_headers=1))
    assert tight["items"] == []                         # a positive limit still binds


def test_filter_text_drops_no_line_of_the_block_on_every_scope(env):
    root, path = world(env)
    scopes = []
    for title, theirs in (("Acme weekly status", [{"name": "Emily Parker", "company": "Acme"}]),
                          ("Globex weekly", [{"name": "Sarah Miller", "company": "Globex"}]),
                          ("Northpoint planning", [])):
        req = CS.with_scope(G.request(root, "codex", meeting={"title": title, "start": G.START},
                                      participants={"ours": [{"name": "Mike Carter"}], "theirs": theirs}))
        sc = req["_client_scope"]
        scopes.append((sc or {}).get("client"))
        inp = REL.build_inputs(req, [], None)
        st = S.Store.open(path=path, readonly=True)
        try:
            b = REL.select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                           root=str(root), stems=inp["stems"], prep=dict(REL.load_prep(), ms=0))
        finally:
            st.close()
        for k in REL.children(b):
            assert CS.filter_text(sc, k["text"])[1] == 0, (title, k["id"])
    assert {"acme", "globex"} <= {str(s).lower() for s in scopes if s}


NOTION_ID = "0123456789abcdef0123456789abcdef"  # made-up id (0-9a-f in order)
GOOGLE_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"


def test_a_link_the_build_reads_takes_its_local_copy(env):
    """A Google or Notion link in the build's sources is taken: the block never repeats its local copy
    (_notion/... or live/google/...), matched by ext_id. An unrelated fact stays. Fails without the link rows."""
    root, path = world(env)
    notion_rel = "_notion/Acme rollout plan {}.md".format(NOTION_ID)
    google_rel = "live/google/google-file-{}.txt".format(GOOGLE_ID)
    G.put(root, notion_rel, "# Acme rollout plan\n\nThe Acme rollout needs the SSO test tenant before the pilot.\n")
    G.put(root, google_rel, "Acme pricing sheet\n\nThe Acme pilot price is 40 dollars per seat for the SSO tier.\n")
    st = S.Store.open(path=path)
    try:
        IG.ingest(st, str(root), quiet_s=0, voices={})
        exts = {r["uri"]: r["ext_id"] for r in st.q("SELECT uri, ext_id FROM source WHERE uri IN (?, ?)",
                                                       (notion_rel, google_rel))}
        assert exts == {notion_rel: NOTION_ID, google_rel: GOOGLE_ID[:16]}
        extract(st, notion_rel, claims=[{"subject": "e-rollout", "predicate": "status", "value": "waiting",
                                          "modality": "statement",
                                          "quote": "The Acme rollout needs the SSO test tenant before the pilot."}])
        extract(st, google_rel, claims=[{"subject": "e-price", "predicate": "value", "value": "40",
                                          "modality": "statement",
                                          "quote": "The Acme pilot price is 40 dollars per seat for the SSO tier."}])
    finally:
        st.close()
    req = CS.with_scope(G.request(root, "codex"))
    links = [{"type": "notion", "uri": "https://www.notion.so/acme/Acme-rollout-plan-{}".format(NOTION_ID)},
             {"type": "gdoc", "url": "https://docs.google.com/document/d/{}/edit".format(GOOGLE_ID)}]
    taken = REL.build_inputs(req, links, None)["taken"]["paths"]
    assert links[0]["uri"] in taken and links[1]["url"] in taken
    # a link read by some sections only is not taken whole, the same as a file
    assert REL.build_inputs(req, [dict(links[0], sections=["Decisions"])], None)["taken"]["paths"] == \
        REL.build_inputs(req, [], None)["taken"]["paths"]

    def uris(raw):
        st = S.Store.open(path=path, readonly=True)
        try:
            inp = REL.build_inputs(req, raw, None)
            b = REL.select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                           root=str(root), stems=inp["stems"], prep=dict(REL.load_prep(), ms=0))
        finally:
            st.close()
        return {q.get("uri") for it in b["items"] for q in REL._quotes(it)} | {it.get("uri") for it in b["items"]}

    free = uris([])
    assert {notion_rel, google_rel} <= free                 # without the links both copies reach the block
    got = uris(links)
    assert not ({notion_rel, google_rel} & got)             # with them neither does
    assert (free - {notion_rel, google_rel}) & got          # an unrelated fact stays
