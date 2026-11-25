"""PB-53 G3 S2: the G0 prep gold (docs/specs/PB-53-g3-related-evidence-in-preparation.md, sections 12.2 to 12.4 and
16 S2). The parts that do not need related.select (S1): the gold's load-time promises, the prep overlay and its
authored extraction, the gold checked against A's actual pack, and the v1 columns untouched by the overlay.
Invented data only (Mike, Emily, Sarah, David, Jessica, Kyle; Acme, Globex, Initech, Northpoint)."""
import copy
import hashlib
import importlib.util
from pathlib import Path

import pytest

G0 = Path(__file__).resolve().parents[1] / "bench" / "g0"


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("g0_run_pb53_s2", G0 / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def gp(bench):
    return bench.load_gold(bench.GOLD_PREP)


@pytest.fixture(scope="module")
def prep(bench, tmp_path_factory):
    """The prep project (gold v2 small set plus the overlay, extraction and topics replayed) and A-prep on it."""
    tmp = tmp_path_factory.mktemp("prep")
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    with bench.offline(), bench.store_env(tmp):
        ctx = bench.build_prep(tmp / "p", gold, gold2, hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest())
        a = bench.a_prep_gold(ctx, bench.load_prep_gold(), gold)
        reach = bench.b_text_reach(ctx, bench.load_prep_gold())
        creach = bench.b_text_reach(ctx, bench.load_prep_gold(), seed_words=True)
        yield {"ctx": ctx, "a": a, "reach": reach, "creach": creach}
        ctx["store"].close()


# ---------------------------------------------------------------- acceptance 1: hop facts share no content word

def test_the_gold_loads_and_keeps_its_promises(bench, gp):
    assert bench.check_prep_gold(gp) == []
    hops = [f for t in gp["targets"] for f in t["expect"] if f["via"] in ("hop1", "hop2")]
    assert len(hops) >= 8
    assert sum(1 for t in gp["targets"] for f in t["expect"] if f["via"] in ("hop1", "hop2") and t["client"] == "globex") >= 2
    assert {t["title"] for t in gp["targets"]} == {"Acme weekly status", "Globex weekly", "Acme technical sync",
                                                  "Initech kickoff"}


@pytest.mark.parametrize("field,value", [
    ("title", "Acme weekly status Thursdays"),
    ("note", "security reviews on Thursdays"),
    ("agenda", ["Thursdays"]),
    ("theirs", [{"name": "Thursdays", "company": "Acme"}]),
    ("series", "acme-thursdays"),
])
def test_a_hop_quote_sharing_a_call_word_fails_the_load(bench, gp, field, value):
    bad = copy.deepcopy(gp)
    bad["targets"][0][field] = value
    errs = bench.check_prep_gold(bad)
    assert any("pw-security-thursdays" in e and "thursdays" in e for e in errs), errs
    p = G0 / "gold_prep.yaml"
    assert p.read_bytes()                                   # the real file is untouched by the check


def test_a_hop_quote_sharing_a_seed_name_or_alias_fails(bench, gp):
    errs = bench.check_prep_gold(gp, seeds={"prep-acme-weekly-2026-11-17": ["Acme SSO integration", "cutover"]})
    assert any("pw-cutover-window" in e and "cutover" in e for e in errs), errs


def test_load_prep_gold_raises_on_a_violating_row(bench, gp, tmp_path, monkeypatch):
    bad = copy.deepcopy(gp)
    bad["targets"][1]["note"] = "the data agreement"
    p = tmp_path / "gold_prep.yaml"
    p.write_text(bench.yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        bench.load_prep_gold(p)
    assert "pg-countersign" in str(e.value) or "pg-ledger-paused" in str(e.value)


def test_hop_facts_need_reason_and_start(bench, gp):
    bad = copy.deepcopy(gp)
    del bad["targets"][2]["expect"][0]["reason"]
    bad["targets"][2]["expect"][1]["start"] = "guess"
    errs = bench.check_prep_gold(bad)
    assert any("pt-vendor-support" in e and "reason" in e for e in errs)
    assert any("pt-kyle-leave" in e and "start" in e for e in errs)


# ---------------------------------------------------------------- the overlay: separate, authored, replayed

def test_the_overlay_stays_out_of_the_v1_fixture_hash(bench):
    assert "prep" in bench.V2_DIRS
    hashed = [p for p in bench.FIX.rglob("*") if p.is_file() and p.relative_to(bench.FIX).parts[0] not in bench.V2_DIRS]
    assert not any("prep" == p.relative_to(bench.FIX).parts[0] for p in hashed)


def test_every_overlay_answer_is_replayed_and_builds_the_chains(prep):
    ctx = prep["ctx"]
    fx = ctx["prep_fixture"]
    assert fx["misses"] == 0 and fx["state"] == "ok" and fx["overlay_answers"] == 10
    st = ctx["store"]
    edges = {(r[0], r[1], r[2]) for r in st.q(
        "SELECT a.name, e.rel, b.name FROM edge e JOIN entity a ON a.id=e.src_id JOIN entity b ON b.id=e.dst_id"
        " WHERE e.status='accepted'")}
    for e in [("Mike", "owns", "Acme item 13"), ("Acme item 13", "waiting_on", "Acme security team"),
              ("Acme item 13", "blocks", "Acme SSO integration"), ("Kyle", "owns", "Acme warehouse connector"),
              ("Acme reporting module", "depends_on", "Acme warehouse connector"), ("Sarah", "owns", "Globex item 13"),
              ("Globex item 13", "depends_on", "Globex tax engine"), ("Globex ledger feed", "waiting_on", "Globex data agreement"),
              ("Jessica", "owns", "Initech legacy export tool"), ("Initech legacy export tool", "depends_on", "Initech mainframe")]:
        assert e in edges, e
    quotes = {r[0] for r in st.q("SELECT ev.quote FROM evidence ev JOIN claim c ON c.id=ev.target_id"
                                 " WHERE ev.target='claim' AND c.status='accepted'")}
    for q in ["Reviews happen only on Thursdays.", "Cutover needs a two-hour maintenance window.",
              "Vendor support ends in February.", "Kyle takes leave from November 24 to December 2.",
              "Rates refresh on the first business day of each quarter.", "Counsel at both firms must countersign it.",
              "The tool runs only on the Tampa server.", "Nightly backups finish by 4 AM."]:
        assert q in quotes, q


def test_an_unused_overlay_answer_fails_as_stale(bench, tmp_path):
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    ov = bench.prep_overlay()
    ov["answers"]["docs/acme/never-written.md"] = ov["answers"]["docs/acme/security-team.md"]
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_v2(tmp_path / "v", gold, gold2, False, None,
                             extra={"files": bench.PREP_FIX / "files", "dates": ov["file_dates"]})
        ctx["gold_sha256"] = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()
        try:
            with pytest.raises(SystemExit) as e:
                bench.replay_prep_overlay(ctx, ov, tmp_path / "x")
            assert "prep overlay stale" in str(e.value)
        finally:
            ctx["store"].close()


def _v2_with_overlay(bench, tmp_path):
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    ov = bench.prep_overlay()
    ctx = bench.build_v2(tmp_path / "v", gold, gold2, False, None,
                         extra={"files": bench.PREP_FIX / "files", "dates": ov["file_dates"]})
    ctx["gold_sha256"] = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()
    return ctx, ov


def test_overlay_replays_on_a_base_fixture_without_a_manifest(bench, tmp_path, monkeypatch):
    """Fix round 1: a base fixture of item files and no manifest.json (the chunker test's copy) is valid; the
    overlay's authored answers must not trip the 'gold unverifiable' guard meant for recorded model output."""
    with bench.offline(), bench.store_env(tmp_path):
        ctx, ov = _v2_with_overlay(bench, tmp_path)
        try:
            fx = tmp_path / "base"
            fx.mkdir()
            ov_uris = set(ov["answers"])
            for r in ctx["store"].q("SELECT rv.id, s.uri FROM revision rv JOIN source s ON s.id=rv.source_id"
                                    " WHERE rv.extract_state='pending'"):
                if r["uri"] in ov_uris:
                    continue
                for seg in bench.SG.of_revision(ctx["store"], r["id"]):
                    (fx / (seg["seg_hash"] + ".json")).write_text('{"extractor": "test", "items": {}}')
            monkeypatch.setattr(bench, "EXTRACT", fx)
            rep = bench.replay_prep_overlay(ctx, ov, tmp_path / "x")
            assert rep["state"] == "ok" and rep["misses"] == 0 and rep["overlay_answers"] == len(ov_uris)
        finally:
            ctx["store"].close()


def test_overlay_alone_is_not_a_recorded_fixture(bench, tmp_path, monkeypatch):
    """With no base fixture recorded, the overlay's files do not make the run 'recorded', so the base segments are
    misses (not recorded), not a 'fixture stale' exit."""
    monkeypatch.setattr(bench, "EXTRACT", tmp_path / "none")
    with bench.offline(), bench.store_env(tmp_path):
        ctx, ov = _v2_with_overlay(bench, tmp_path)
        try:
            rep = bench.replay_prep_overlay(ctx, ov, tmp_path / "x")
            assert rep["state"] == "not_recorded" and rep["recorded"] is False
            assert rep["misses"] > 0 and rep["hits"] == rep["overlay_answers"] == len(ov["answers"])
        finally:
            ctx["store"].close()


def test_a_recorded_answer_without_a_manifest_still_fails(bench, tmp_path, monkeypatch):
    """The trust is only for the overlay's own files: a base answer file without manifest.json still exits."""
    fx = tmp_path / "base"
    fx.mkdir()
    real = sorted(p for p in bench.EXTRACT.glob("*.json") if p.name != "manifest.json")
    for p in real:
        (fx / p.name).write_bytes(p.read_bytes())
    monkeypatch.setattr(bench, "EXTRACT", fx)
    with bench.offline(), bench.store_env(tmp_path):
        ctx, ov = _v2_with_overlay(bench, tmp_path)
        try:
            with pytest.raises(SystemExit, match="gold unverifiable"):
                bench.replay_prep_overlay(ctx, ov, tmp_path / "x")
        finally:
            ctx["store"].close()


def test_a_and_b_skip_topics_and_report_a_broken_fixture(bench, tmp_path, monkeypatch):
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    sha = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()

    def no_topics(ctx):
        raise AssertionError("the topic step ran for A or B")
    monkeypatch.setattr(bench, "prep_topic_step", no_topics)
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_prep(tmp_path / "t", gold, gold2, sha, topics=False, strict=False)
        ctx["store"].close()
        assert ctx["prep_fixture"]["state"] == "ok" and "topics" not in ctx["prep_fixture"]
        real = bench.replay_prep_overlay
        for msg, swallowed in (("G0 C: fixture stale: test", True), ("G0 prep overlay stale: test", False)):
            def broken(*a, **kw):
                raise SystemExit(msg)
            monkeypatch.setattr(bench, "replay_prep_overlay", broken)
            if swallowed:
                ctx = bench.build_prep(tmp_path / "a", gold, gold2, sha, topics=False, strict=False)
                ctx["store"].close()
                assert ctx["prep_fixture"]["state"] == "error" and "fixture stale" in ctx["prep_fixture"]["why"]
                with pytest.raises(SystemExit, match="fixture stale"):     # C (strict) stops
                    bench.build_prep(tmp_path / "c", gold, gold2, sha, topics=False)
            else:                                                       # the overlay's own staleness stops A too
                with pytest.raises(SystemExit, match="prep overlay stale"):
                    bench.build_prep(tmp_path / "o", gold, gold2, sha, topics=False, strict=False)
        monkeypatch.setattr(bench, "replay_prep_overlay", real)


# ---------------------------------------------------------------- the gold against A's actual pack

def test_in_a_facts_are_in_a_pack_and_expect_facts_are_not(prep):
    for t in prep["a"]:
        assert t["error"] is None, t
        assert all(x["in_pack"] for x in t["in_a"]), t
        assert not any(x["in_pack"] for x in t["expect_in_a"]), t
        assert t["gold_ok"]


def test_word_search_reaches_no_hop_fact(prep):
    """The quote check cannot see a snippet's heading: a B-style search with the call's title, agenda and note and no
    k cut must reach none of the hop facts (else 'C at least B + 4' would measure headings, not the graph)."""
    r = prep["reach"]
    assert r["total"] >= 8 and r["reached"] == 0, r
    c = prep["creach"]      # every task, decision and risk name of every client added: a loose superset, reported only
    assert c["seed_words"] is True and c["total"] == r["total"]


def test_tracker_facts_are_only_in_the_tracker_text(prep, gp):
    ids = {f["id"] for t in gp["targets"] for f in t.get("in_a") or [] if f.get("tracker")}
    assert len(ids) == 3
    for t in prep["a"]:
        for x in t["in_a"]:
            if x["id"] in ids:
                assert x["in_pack"], (t["id"], x)


def test_overlay_files_are_outside_every_targets_folder_window(bench, gp):
    import datetime as dt
    ov = bench.prep_overlay()
    for t in gp["targets"]:
        start = dt.date.fromisoformat(t["as_of"][:10])
        for f, d in ov["file_dates"].items():
            assert (start - dt.date.fromisoformat(str(d))).days > 7, (t["id"], f)
