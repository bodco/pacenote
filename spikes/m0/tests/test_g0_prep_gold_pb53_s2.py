"""PB-53 G3 S2: the G0 prep gold (docs/specs/PB-53-g3-related-evidence-in-preparation.md, sections 12.2 to 12.4 and
16 S2). The parts that do not need related.select (S1): the gold's load-time promises, the prep overlay and its
authored extraction, the gold checked against A's actual pack, and the v1 columns untouched by the overlay.
Invented data only (Mike, Emily, Sarah, David, Jessica, Kyle; Acme, Globex, Initech, Northpoint)."""
import copy
import hashlib
import importlib.util
import re
import shutil
import subprocess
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
        yield {"ctx": ctx, "a": a, "reach": reach, "creach": creach, "gp": bench.load_prep_gold(), "tmp": tmp}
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
    before = hashlib.sha256((G0 / "gold_prep.yaml").read_bytes()).hexdigest()
    errs = bench.check_prep_gold(bad)
    assert any("pw-security-thursdays" in e and "thursdays" in e for e in errs), errs
    assert hashlib.sha256((G0 / "gold_prep.yaml").read_bytes()).hexdigest() == before   # the check writes nothing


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

def test_the_overlay_stays_out_of_the_v1_fixture_hash(bench, tmp_path):
    """The v1 columns' fixture_sha (run() records tree_sha(FIX, skip=V2_DIRS)) does not move when the overlay or its
    topic fixture changes, and does move when a v1 file does."""
    import shutil
    fix = tmp_path / "fixtures"
    shutil.copytree(bench.FIX, fix)
    sha = bench.tree_sha(fix, skip=bench.V2_DIRS)
    assert sha == bench.tree_sha(bench.FIX, skip=bench.V2_DIRS)
    (fix / "prep" / "files" / "docs" / "acme" / "new.md").write_text("x", encoding="utf-8")
    (fix / "prep" / "topics" / "new.json").write_text("{}", encoding="utf-8")
    assert bench.tree_sha(fix, skip=bench.V2_DIRS) == sha
    (fix / "northpoint" / "new.md").write_text("x", encoding="utf-8")
    assert bench.tree_sha(fix, skip=bench.V2_DIRS) != sha


def test_every_overlay_answer_is_replayed_and_builds_the_chains(prep):
    ctx = prep["ctx"]
    fx = ctx["prep_fixture"]
    assert fx["misses"] == 0 and fx["state"] == "ok" and fx["overlay_answers"] == 11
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
                    (fx / (seg["seg_hash"] + ".json")).write_text('{"extractor": "test", "items": {}}', encoding="utf-8")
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

def test_seed_words_reach_no_hop_fact(prep):
    """Fix round 7 (review r6 blocker 2): C's query adds the seed names (12.2). With each target's own superset of its
    seeds (invite names, reason.seed, its client's tasks, decisions and risks, aliases said in the call) a word search
    must still reach no hop fact. Before the fix 'Jessica owns the legacy export tool.' sat in the Tampa fact's file."""
    c = prep["creach"]
    assert c["seed_words"] is True and c["total"] == prep["reach"]["total"]
    assert set(c["per_target"]) == {t["id"] for t in prep["gp"]["targets"]}
    names = c["seed_names"]["prep-initech-kickoff-2026-11-20"]
    assert "Jessica" in names
    assert c["reached"] == 0, "; ".join("{} by {}".format(f, " | ".join(n)) for f, n in c["reached_by"].items())
    # the list is not vacuous: invite names, register tasks (no entity_rev), series decisions, note entities
    acme = [n.lower() for n in c["seed_names"]["prep-acme-technical-2026-11-19"]]
    assert "emily" in acme and any("send the idp metadata file" in n for n in acme), acme
    assert "acme reporting module" in acme
    weekly = [n.lower() for n in c["seed_names"]["prep-acme-weekly-2026-11-17"]]
    assert any("change freeze" in n for n in weekly), weekly
    globex = [n.lower() for n in c["seed_names"]["prep-globex-weekly-2026-11-18"]]
    assert "send a sample invoice file for item 13" in globex and "sarah" in globex, globex
    assert not any(n.startswith("[") for n in globex)                  # a list-valued reason.seed is split


def test_a_seed_name_beside_a_hop_fact_fails_the_reach_check(bench, tmp_path, monkeypatch):
    """The round 6 fixture: the owns line back in the Tampa fact's file. The seed-aware check must report pi-tampa,
    reached by 'Jessica' (run_prep_gold turns that into a failed seed_words_reach_no_hop_fact check)."""
    import shutil
    pf = tmp_path / "prepfix"
    shutil.copytree(bench.PREP_FIX, pf)
    (pf / "files" / "docs" / "initech" / "export-owner.md").unlink()
    (pf / "files" / "docs" / "initech" / "legacy-export.md").write_text(
        "# Legacy export tool\n\n- Jessica owns the legacy export tool.\n- The tool runs only on the Tampa server.\n"
        "- The tool reads from the mainframe.\n", encoding="utf-8")
    ov = bench.load_gold(pf / "overlay.yaml")
    del ov["answers"]["docs/initech/export-owner.md"]
    del ov["file_dates"]["docs/initech/export-owner.md"]
    monkeypatch.setattr(bench, "PREP_FIX", pf)
    monkeypatch.setattr(bench, "prep_overlay", lambda: ov)
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    gp = bench.load_prep_gold()
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_prep(tmp_path / "p", gold, gold2, hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest(),
                               extract=False, topics=False)
        try:
            b = bench.b_text_reach(ctx, gp)
            c = bench.b_text_reach(ctx, gp, seed_words=True)
        finally:
            ctx["store"].close()
    assert b["reached"] == 0                                   # B's query alone never saw it
    assert c["per_target"]["prep-initech-kickoff-2026-11-20"] == ["pi-tampa"], c["per_target"]
    assert "Jessica" in c["reached_by"]["pi-tampa"]


def test_tracker_facts_are_only_in_the_tracker_text(prep, gp):
    ids = {f["id"] for t in gp["targets"] for f in t.get("in_a") or [] if f.get("tracker")}
    assert len(ids) == 3
    for t in prep["a"]:
        for x in t["in_a"]:
            if x["id"] in ids:
                assert x["in_pack"], (t["id"], x)


# ---------------------------------------------------------------- round 3: the Tracker rule from A's own Tracker text

def test_tracker_tasks_come_from_the_tracker_text(bench):
    tracker = "\n".join(["s-tracker | Tracker", "## On me (2 open)",
                         "- [no due date] share the checklist with Mike (project northpoint; since 2026-11-10)",
                         "- [due Nov 30] send the Globex mockup (project northpoint; since 2026-11-11)",
                         "## Waiting on others (1 open)",
                         "- Emily: send the metadata [no due date] (project northpoint; since 2026-11-12)"])
    acme = {"client": "acme", "companies": ["Acme"], "theirs": [{"name": "Mike", "company": "Acme"}]}
    initech = {"client": "initech", "companies": ["Initech"], "theirs": [{"name": "Jessica", "company": "Initech"}]}
    assert len(bench.tracker_tasks(tracker, acme)) == 1
    assert bench.tracker_tasks(tracker, initech) == []
    assert len(bench.tracker_tasks(tracker, {"client": "globex", "theirs": []})) == 1
    assert len(bench.tracker_tasks(tracker, {"client": "acme", "theirs": [{"name": "Emily"}]})) == 1


def test_the_load_check_no_longer_hard_codes_clients(bench, gp):
    bad = copy.deepcopy(gp)
    bad["targets"][0]["in_a"] = [f for f in bad["targets"][0]["in_a"] if not f.get("tracker")]
    assert bench.check_prep_gold(bad) == []            # the rule needs A's pack: a_prep_gold checks it


def test_a_tracker_task_without_a_tracker_fact_fails_against_a(bench, gp, prep):
    for t in prep["a"]:
        assert t["tracker_rule_ok"], t
    by = {t["id"]: t["tracker_tasks"] for t in prep["a"]}
    assert by["prep-acme-weekly-2026-11-17"] >= 1 and by["prep-globex-weekly-2026-11-18"] >= 1
    assert by["prep-acme-technical-2026-11-19"] >= 1 and by["prep-initech-kickoff-2026-11-20"] == 0
    bad = copy.deepcopy(gp)
    bad["targets"] = [bad["targets"][0]]
    bad["targets"][0]["in_a"] = [f for f in bad["targets"][0]["in_a"] if not f.get("tracker")]
    with bench.offline(), bench.store_env(prep["tmp"]):
        got = bench.a_prep_gold(prep["ctx"], bad, bench.load_gold())
    assert got[0]["tracker_tasks"] >= 1 and got[0]["tracker_rule_ok"] is False and got[0]["gold_ok"] is False


# ---------------------------------------------------------------- round 3: the prep topic fixture is replayed

def test_prep_topics_are_replayed_with_no_miss(prep):
    tp = prep["ctx"]["prep_fixture"]["topics"]
    assert tp["misses"] == 0 and tp["prep_hits"] >= 1 and tp["hits"] >= 1 and tp["route"] == "authored", tp


def test_a_prep_topic_miss_or_a_changed_input_fails_as_stale(bench, tmp_path):
    import json
    import shutil
    d = tmp_path / "topics"
    shutil.copytree(bench.PREP_TOPICS, d)
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_prep(tmp_path / "p", gold, gold2, hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest(),
                               topics=False)
        try:
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
            (d / "manifest.json").write_text(json.dumps(dict(m, overlay_sha="0" * 16)), encoding="utf-8")
            with pytest.raises(SystemExit, match="recorded against another overlay_sha"):
                bench.prep_topic_step(ctx, d)
            (d / "manifest.json").unlink()
            with pytest.raises(SystemExit, match="no manifest.json"):
                bench.prep_topic_step(ctx, d)
            (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
            sorted(p for p in d.glob("*.json") if p.name != "manifest.json")[0].unlink()
            with pytest.raises(SystemExit, match="prep topic fixture stale: 1 summary requests"):
                bench.prep_topic_step(ctx, d)
        finally:
            ctx["store"].close()


# ---------------------------------------------------------------- round 3: a failing prep check fails the run

def test_a_failing_prep_check_exits_non_zero(bench, monkeypatch):
    res = {"variant": "A", "targets": [], "totals": {},
           "prep": {"checks": {"gold_matches_a": False}, "checks_pass": False}}
    monkeypatch.setattr(bench, "run", lambda *a, **k: res)
    monkeypatch.setattr(bench, "table", lambda r: "")
    monkeypatch.setattr(bench, "misses", lambda r: "")
    assert bench.main(["--no-save", "--set", "none"]) == 1
    res["prep"] = {"checks": {"gold_matches_a": True}, "checks_pass": True}
    assert bench.main(["--no-save", "--set", "none"]) == 0


def test_code_sha_ignores_caches_and_follows_the_code(bench, tmp_path, monkeypatch):
    sha = bench.code_sha()
    assert len(sha) == 16 and sha == bench.code_sha()
    pyc = bench.HERE.parents[1] / "livetips_m0" / "__pycache__" / "pb53_s2_probe.pyc"
    pyc.parent.mkdir(exist_ok=True)
    pyc.write_bytes(b"x")
    try:
        assert bench.code_sha() == sha
    finally:
        pyc.unlink()
    monkeypatch.setattr(bench, "GOLD_PREP", tmp_path / "gold_prep.yaml")
    (tmp_path / "gold_prep.yaml").write_text("version: 1\n", encoding="utf-8")
    assert bench.code_sha() != sha


def test_overlay_files_are_outside_every_targets_folder_window(bench, gp):
    import datetime as dt
    ov = bench.prep_overlay()
    for t in gp["targets"]:
        start = dt.date.fromisoformat(t["as_of"][:10])
        for f, d in ov["file_dates"].items():
            assert (start - dt.date.fromisoformat(str(d))).days > 7, (t["id"], f)


# ---------------------------------------------------------------- fix round 8 (review r7: B4, B5, B6, seeds)

def test_hop_items_is_related_walk_when_related_is_there(bench, monkeypatch):
    """B4: C's graph step calls the product walk (related.walk, S1) with the bench's roots, k and hops; the bench's own
    walk runs only without related (a base before S1)."""
    seen = {}

    class FakeRel:
        @staticmethod
        def walk(st, roots, **kw):
            seen.update(roots=roots, **kw)
            return (["from related"], [{}], {})
    monkeypatch.setattr(bench, "REL", FakeRel)
    got = bench.hop_items("st", [{"id": "e1"}, {"id": "e2"}], {"client": "acme"}, "2026-11-19T00:00:00Z", ["x.md"], 6)
    assert got == ["from related"] and bench.hop_walk_name() == "related.walk"
    assert seen == {"roots": ["e1", "e2"], "k": 6, "hops": 2, "scope": {"client": "acme"},
                    "as_of": "2026-11-19T00:00:00Z", "exclude": ["x.md"]}
    monkeypatch.setattr(bench, "REL", None)
    monkeypatch.setattr(bench, "bench_hop_walk", lambda *a: ["bench"])
    assert bench.hop_items("st", [{"id": "e1"}], None, None, [], 6) == ["bench"]
    assert bench.hop_walk_name() == "bench_hop_walk"


def test_related_walk_equals_the_bench_walk_on_every_gold_v2_row(bench, tmp_path):
    """B4 with S1 merged: hop_items (related.walk) and bench_hop_walk give the same items on every gold v2 row C asks,
    so the switch moves no column (S1's own parity test spies on hop_items, which is now related.walk itself)."""
    if bench.REL is None:
        pytest.skip("related (PB-53 S1) is not on this branch yet")
    calls, real = [], bench.hop_items

    def spy(st, ents, scope, as_of, exclude, k, hops=2):
        got = real(st, ents, scope, as_of, exclude, k, hops)
        calls.append((got, bench.bench_hop_walk(st, ents, scope, as_of, exclude, k, hops)))
        return got
    gold2 = bench.load_gold(bench.GOLD2)
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_v2(tmp_path / "v2", bench.load_gold(), gold2, scale=False)
        ctx["gold_sha256"] = hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest()
        try:
            bench.replay_fixture(ctx, bench.EXTRACT, True)
            ctx["ready"] = bench.ready_set()
            bench.hop_items = spy
            try:
                for row in gold2["rows"]:
                    if row["needs"] in ctx["ready"]:
                        bench.ask(bench.VariantC(), ctx, row, int(row.get("top") or gold2.get("top", 6)))
            finally:
                bench.hop_items = real
        finally:
            ctx["store"].close()
    assert len(calls) >= 20 and sum(1 for got, _ in calls if got) >= 10
    assert all(got == want for got, want in calls)


def test_the_prep_block_runs_on_every_set_of_the_run(bench, monkeypatch, tmp_path):
    """B5: gate 12.4 is on the small and the scale set: run_prep_gold builds the prep project once per set of the run,
    the small set's results at the top level and the scale set's under `scale`; a failing scale check fails the run."""
    built = []

    def fake_set(v, gp, gold, gold2, sha, tmp, site, s):
        built.append(s)
        return {"fixture": {"state": "ok"}, "checks": {"words_reach_no_hop_fact": s == "small"}}
    monkeypatch.setattr(bench, "prep_set", fake_set)
    out = bench.run_prep_gold(bench.VariantA(), {}, {}, "sha", tmp_path, "", ("small", "scale"))
    assert built == ["small", "scale"] and out["sets"] == ["small", "scale"]
    assert out["scale"]["fixture"] == {"state": "ok"} and out["fixture"] == {"state": "ok"}
    assert out["checks"] == {"words_reach_no_hop_fact": True, "scale_words_reach_no_hop_fact": False}
    assert out["checks_pass"] is False
    built.clear()
    out = bench.run_prep_gold(bench.VariantA(), {}, {}, "sha", tmp_path, "", ("scale",))
    assert built == ["scale"] and "scale" in out


def test_the_scale_prep_project_has_the_noise_and_the_overlay(bench, tmp_path):
    """B5: build_prep(scale=True) is the scale set (its generated noise documents and their extraction) plus the
    overlay, replayed with the small-set staleness rule off; the word-reach checks hold there too."""
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    with bench.offline(), bench.store_env(tmp_path):
        ctx = bench.build_prep(tmp_path / "s", gold, gold2, hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest(),
                               topics=False, scale=True)
        try:
            assert ctx["scale"] and len(ctx["generated"]) >= 40
            fx = ctx["prep_fixture"]
            assert fx["overlay_answers"] >= 10 and fx["generated_docs"] >= 40
            assert (ctx["root"] / "docs" / "initech" / "export-owner.md").is_file()
            gp = bench.load_prep_gold()
            assert bench.b_text_reach(ctx, gp)["reached"] == 0
            assert bench.b_text_reach(ctx, gp, seed_words=True)["reached"] == 0
        finally:
            ctx["store"].close()


def _git_names(results, *args):
    out = subprocess.run(["git", "ls-files", *args, "--", "."], cwd=results,
                         capture_output=True, text=True, check=True, encoding="utf-8").stdout
    return {Path(line).name for line in out.splitlines() if line.endswith(".json")}


def _shipped_result_names(results):
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    return sorted(_git_names(results) - _git_names(results, "-ci", "--exclude-standard"))


def test_shipped_results_leave_out_ignored_files(bench):
    """B6 (round 10): a result file that .gitignore ignores never counts as shipped, and some result files do ship."""
    shipped = _shipped_result_names(bench.RESULTS)
    assert shipped
    assert not set(shipped) & _git_names(bench.RESULTS, "-ci", "--exclude-standard"), shipped


def test_no_superseded_result_file_is_left(bench):
    """B6: the results of earlier S2 rounds and the s2base runs are gone; one run of each variant from this round.
    A rule, not a hand-kept list of old tags: every S2 result file carries the same one tag, that tag is the one the
    EN and UK benchmark docs report. Judged on the tracked result files that are not ignored (what ships): agents
    cannot delete files, a superseded file is ignored in .gitignore and the harness untracks it at commit (L55)."""
    names = _shipped_result_names(bench.RESULTS)
    assert [n for n in names if n.endswith("-s2base.json")] == [], names
    s2 = [n for n in names if re.fullmatch(r"[ABC]-\d{4}-\d{2}-\d{2}-pb53s2(r\d+)?\.json", n)]
    tags = {n[len("A-2026-11-28-"):-len(".json")] for n in s2}
    assert len(tags) == 1, sorted(s2)
    for v in "ABC":
        assert len([n for n in s2 if n.startswith(v + "-")]) == 1, s2
    docs = bench.RESULTS.parents[4] / "docs"
    tag = tags.pop()
    for lang in ("en", "uk"):
        assert "-" + tag + ".json" in (docs / lang / "bench" / "g0-baseline.md").read_text(encoding="utf-8"), lang


def test_seed_names_take_related_seeds_first(bench, monkeypatch, prep):
    """Seeds (review r7, non-blocking): seed_names starts with related.seeds' own output (names, entity names and
    visible aliases) and keeps the bench's widened superset after it, so a change of S1's rules cannot drift past
    the reach check."""
    t = next(x for x in prep["gp"]["targets"] if x["id"] == "prep-initech-kickoff-2026-11-20")
    monkeypatch.setattr(bench, "related_seeds", lambda ctx, t: ["Zebra Program"])
    got = bench.seed_names(prep["ctx"]["store"], t, prep["ctx"])
    assert got[0] == "Zebra Program" and "Jessica" in got
    assert "Zebra Program" not in bench.seed_names(prep["ctx"]["store"], t)        # without ctx: the superset only


def test_rv_ledger_x_rests_on_the_one_call_it_hides(bench, gp, prep):
    """Review r7: rv-ledger hides X's call (spec 7.5), so X must be stated by that call file and no other file of the
    prep project (the old X sat in two overlay files: hiding one left it standing)."""
    row = next(r for r in gp["revoke"] if r["id"] == "rv-ledger")
    assert row.get("hide_call") and not row.get("hide_source") and row.get("ledger") == "tombstone"
    root = prep["ctx"]["root"]
    holders = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.md")
                     if bench.has_phrase(p.read_text(encoding="utf-8", errors="replace"), row["x"]))
    assert holders == [row["hide_call"]], holders


def test_related_seeds_pass_the_load_check(bench, prep):
    """12.2 row 1 with the seeds computed by related: every hop fact shares no word with its target's seeds' names and
    visible aliases (a violating row fails, see test_a_hop_quote_sharing_a_seed_name_or_alias_fails)."""
    if bench.REL is None:
        pytest.skip("related (PB-53 S1) is not on this branch yet")
    seeds = {t["id"]: bench.related_seeds(prep["ctx"], t) for t in prep["gp"]["targets"]}
    assert all(seeds.values()), seeds
    assert "Jessica" in seeds["prep-initech-kickoff-2026-11-20"]
    assert bench.check_prep_gold(prep["gp"], seeds) == []


# ---------------------------------------------------------------- fix round 10 (review r9: acceptance 1, rows 3 to 5,
# row 2 in the block, the exit code)

def test_the_seed_check_runs_inside_the_load_without_related(bench, prep):
    """Acceptance 1 (review r9 blocker 5): load_prep_gold(ctx=...) computes each target's seed words on the built
    project (related.seeds where importable, always the bench's superset of 5.2 step 2) and fails the load, so the
    check neither waits for S1 nor skips. Old code: load_prep_gold took no ctx."""
    gp = bench.load_prep_gold(ctx=prep["ctx"])            # the real gold passes with the seed words
    assert gp["version"] == 2                             # version 2 since PB-53-S2B (rv-ledger's X)
    with pytest.raises(SystemExit, match="G0 prep gold is broken") as e:
        bench.load_prep_gold(ctx=prep["ctx"], seeds={"prep-acme-weekly-2026-11-17": ["cutover"]})
    assert "pw-cutover-window" in str(e.value) and "cutover" in str(e.value)


def test_a_hop_word_in_a_register_task_seed_fails_the_load(bench, gp, prep, tmp_path):
    """The seed words come from the project, not only the gold: 'checklist' is in no title, series, note or invite
    name, only in an open Acme register task (a 5.2 step 2 seed). The static check passes; the load with ctx fails."""
    bad = copy.deepcopy(gp)
    f = next(x for x in bad["targets"][0]["expect"] if x["id"] == "pw-cutover-window")
    f["quote"] = "Cutover needs a two-hour maintenance window per the checklist."
    p = tmp_path / "gold_prep.yaml"
    p.write_text(bench.yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    assert bench.check_prep_gold(bad) == []
    bench.load_prep_gold(p)                               # no project: the static promises only
    with pytest.raises(SystemExit) as e:
        bench.load_prep_gold(p, ctx=prep["ctx"])
    assert "pw-cutover-window" in str(e.value) and "checklist" in str(e.value)


def test_prep_set_loads_the_gold_with_the_project(bench, monkeypatch, tmp_path):
    """prep_set fails before measuring anything when the seed check fails (on every set and variant)."""
    seen = []

    def fake_load(path=bench.GOLD_PREP, seeds=None, ctx=None):
        seen.append(ctx)
        raise SystemExit("G0 prep gold is broken:\n- test")

    class Store:
        def close(self):
            seen.append("closed")
    monkeypatch.setattr(bench, "build_prep", lambda *a, **k: {"store": Store(), "prep_fixture": {"state": "ok"}})
    monkeypatch.setattr(bench, "load_prep_gold", fake_load)
    with pytest.raises(SystemExit, match="prep gold is broken"):
        bench.prep_set(bench.VariantA(), {}, {}, {}, "sha", tmp_path, "", "small")
    assert seen[0] is not None and seen[-1] == "closed"


def test_rows_3_to_5_carry_their_preconditions(bench, gp):
    """Review r9 blocker 4: rows 3 to 5 carry their "present before" preconditions before the freeze, and the load
    checks them (old code: no check_prep_rows, and the gold said DRAFT). Authored, not evaluated: that needs S1."""
    assert bench.check_prep_rows(gp) == []
    assert "DRAFT" not in (G0 / "gold_prep.yaml").read_text(encoding="utf-8")
    for key in ("pm_choices", "revoke"):
        for r in gp[key]:
            assert r["present_before"], r
    assert all(r["ready_items_before"] >= 1 for r in gp["fallback"])


@pytest.mark.parametrize("break_it,needle", [
    (lambda g: g["pm_choices"][0].pop("present_before"), "pm-only-there: `present_before`"),
    (lambda g: g["revoke"][2].pop("present_before"), "rv-ledger: `present_before`"),
    (lambda g: g["fallback"][0].pop("ready_items_before"), "fb-unavailable: `ready_items_before`"),
    (lambda g: g["pm_choices"][0].update(forms=["absolute", "home"]), "all five path forms"),
    (lambda g: g["fallback"].pop(), "four readiness cases"),
    (lambda g: g["revoke"].pop(1), "both hide paths"),
    (lambda g: g["revoke"][2].update(ledger="kept"), "ledger case"),
    (lambda g: g["fallback"][1].update(prompt_equals_a=False), "byte-equal to A-prep"),
    (lambda g: g["pm_choices"][1].update(target="prep-nowhere"), "not a prep target"),
])
def test_an_incomplete_row_3_to_5_fails_the_load(bench, gp, tmp_path, break_it, needle):
    bad = copy.deepcopy(gp)
    break_it(bad)
    assert any(needle in e for e in bench.check_prep_rows(bad)), bench.check_prep_rows(bad)
    p = tmp_path / "gold_prep.yaml"
    p.write_text(bench.yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(SystemExit, match="G0 prep gold is broken"):
        bench.load_prep_gold(p)


def test_block_leaks_count_client_excluded_and_future_facts(bench, gp, monkeypatch):
    """Row 2 in the block (review r9): the other clients' facts, gold v2's excluded facts and the target's future
    facts in the block's text, and the gate line that must be 0 (now measured on the build's block and snapshot)."""
    monkeypatch.setattr(bench, "REL", object())           # related importable
    gold2 = bench.load_gold(bench.GOLD2)
    t = gp["targets"][0]                                   # Acme weekly, future "exported every hour"
    clean = {"client": [], "excluded": [], "future": []}
    assert bench.block_leaks("Reviews happen only on Thursdays.", t, gold2) == clean
    got = bench.block_leaks("The csv only export. The teal palette. Data is exported every hour.", t, gold2)
    assert got == {"client": ["csv only"], "excluded": ["hidden-call"], "future": ["pw-f-hourly"]}
    line = "small: client, future and excluded leaks 0 in the block and the snapshot"
    ok = bench.prep_gate({"small": {"build": _good_build(bench)}})
    assert ok["checks"][line] is True
    bd = _good_build(bench)
    bd["targets"][0]["C"]["leaks_block"] = got
    bad = bench.prep_gate({"small": {"build": bd}})
    assert bad["checks"][line] is False and bad["checks_pass"] is False and bad["pass"] is False


# ---------------------------------------------------------------- 12.4: every line measured through the build

def _good_build(bench):
    """One set's build measures (the shape prep_build_set returns) on which every 12.4 line holds."""
    clean = {"client": [], "excluded": [], "future": []}

    def side(hop):
        return {"items": 3, "chars": 300, "chars_with_headers": 400, "readiness": "ready", "found": list(hop),
                "hop_found": list(hop), "reason_valid": list(hop), "quotes": 2, "quotes_valid": 2,
                "in_a_in_block": [], "repeated_in_a_pack": 0, "counts": {}, "leaks_block": dict(clean),
                "leaks_snapshot": dict(clean), "snapshot": True, "filter_text_lines": 0}
    route = {"children": "c1", "n_children": 1, "prompt_ev": "p1", "n_prompt_ev": 1, "a_unchanged": True,
             "left_out": False, "growth": 900, "leaks_on": 1, "leaks_off": 1}
    return {"targets": [{"id": "t1", "routes": {r: copy.deepcopy(route) for r in bench.PREP_ROUTES},
                         "C": side(["h1", "h2", "h3", "h4", "h5", "h6"]), "B": side([])}],
            "v1": {"targets": [{"id": "v", "total": 20, "A": 19, "B": 18, "C": 20}], "A": 19, "B": 18, "C": 20,
                   "total": 20},
            "fallback": [{"id": "fb", "pass": True}], "revoke": [{"id": "rv", "pass": True}],
            "pm_choices": {"rows": [{"id": "pm", "pass": True}], "exclude_unmatched": 0}}


def _hop2(bd):
    bd["targets"][0]["C"]["hop_found"] = bd["targets"][0]["C"]["reason_valid"] = ["h1", "h2"]


BREAK = {     # line index in PREP_LINES -> a change of the measures that fails that line alone
    0: lambda bd: bd["v1"].update(C=18),
    1: _hop2,
    2: lambda bd: bd["targets"][0]["C"]["reason_valid"].pop(),
    3: lambda bd: bd["targets"][0]["C"].update(quotes_valid=1),
    4: lambda bd: bd["targets"][0]["B"].update(in_a_in_block=["pw-a"]),
    5: lambda bd: bd["targets"][0]["C"]["leaks_snapshot"].update(client=["csv only"]),
    6: lambda bd: bd["targets"][0]["routes"]["gemini"].update(leaks_on=2),
    7: lambda bd: bd["targets"][0]["B"].update(filter_text_lines=1),
    8: lambda bd: bd["revoke"][0].update(**{"pass": False}),
    9: lambda bd: bd["pm_choices"].update(exclude_unmatched=1),
    10: lambda bd: bd["pm_choices"]["rows"][0].update(**{"pass": False}),
    11: lambda bd: bd["targets"][0]["routes"]["local"].update(prompt_ev="p2"),
    12: lambda bd: bd["fallback"][0].update(**{"pass": False}),
    13: lambda bd: bd["targets"][0]["routes"]["api"].update(a_unchanged=False),
    14: lambda bd: bd["targets"][0]["routes"]["gemini"].update(left_out=True),
    15: lambda bd: bd["targets"][0]["C"].update(items=21),
    16: lambda bd: bd["targets"][0]["routes"]["code"].update(growth=15301),
}


def test_every_12_4_line_is_a_measured_bool_and_none_is_unmeasured(bench, monkeypatch):
    """Review r8 root cause: the gate listed 14 build-level lines under `unmeasured` with pass None. Every line is now
    a key of the gate on each set, True or False, and pass is a bool (old code: pass None, `unmeasured` present)."""
    monkeypatch.setattr(bench, "REL", object())
    gate = bench.prep_gate({"small": {"build": _good_build(bench)}, "scale": {
        "build": _good_build(bench), "selection": {"B": {"ms_p95": 70.0}, "C": {"ms_p95": 90.0}}}})
    assert "unmeasured" not in gate and gate["pass"] is True and gate["failed"] == []
    want = ["{}: {}".format(s, line) for s in ("small", "scale") for line in bench.PREP_LINES]
    want.append("scale: " + bench.SCALE_P95_LINE)
    assert sorted(gate["checks"]) == sorted(want)
    assert all(type(v) is bool for v in gate["checks"].values())
    assert len(bench.PREP_LINES) == len(BREAK) == 17


@pytest.mark.parametrize("i", sorted(BREAK))
def test_each_12_4_line_fails_alone_on_its_own_measure(bench, i):
    """One synthetic break per line: exactly that line turns False (a line that cannot fail is not measured)."""
    bd = _good_build(bench)
    assert all(bench.build_lines(bd).values())
    BREAK[i](bd)
    got = bench.build_lines(bd)
    assert [k for k, v in got.items() if not v] == [bench.PREP_LINES[i]]


def test_an_empty_or_missing_measure_is_false_not_none(bench, monkeypatch):
    """A set whose build did not run, and a tree without related: every line False, pass False (never None)."""
    assert set(bench.build_lines({}).values()) == {False}
    monkeypatch.setattr(bench, "REL", object())
    gate = bench.prep_gate({"small": {}})
    assert gate["pass"] is False and set(gate["checks"].values()) == {False}
    monkeypatch.setattr(bench, "REL", None)
    assert bench.prep_gate({"small": {"build": _good_build(bench)}})["pass"] is False


@pytest.fixture(scope="module")
def built(bench, prep):
    """B-prep and C-prep through the build on the small prep project (prep_build_set, about 35 s)."""
    if bench.REL is None:
        pytest.skip("related (PB-53 S1) is not importable")
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    with bench.offline(), bench.site_server(bench.FIX / "site") as site, bench.store_env(prep["tmp"]):
        return bench.prep_build_set(prep["ctx"], prep["gp"], gold, gold2, site, prep["tmp"] / "rows")


def test_the_build_measures_every_line_on_the_prep_project(bench, built):
    """Every 12.4 line comes out True or False from the real build, and since PB-53-S2B every line holds on the small
    set: v1 coverage (C 19 of 20, was 18), the hop line (C 9 of 9, B 0), reason validity 9 of 9, PM rows and the
    ledger case (gold prep version 2). Old code: v1 and the ledger line were False."""
    lines = bench.build_lines(built)
    assert sorted(lines) == sorted(bench.PREP_LINES) and all(type(v) is bool for v in lines.values())
    assert [k for k, v in lines.items() if v is not True] == []
    c = [t["C"] for t in built["targets"]]
    assert sum(len(x["hop_found"]) for x in c) == 9 == sum(len(x["reason_valid"]) for x in c)
    assert sum(len(t["B"]["hop_found"]) for t in built["targets"]) == 0
    assert built["v1"]["C"] >= 19 and all(r["C"] >= r["A"] for r in built["v1"]["targets"])


def test_the_pm_excluded_file_never_reaches_the_block_or_the_snapshot(bench, built):
    """Review r8: the build was run without gold v2's PM-excluded file in `evidence.exclude_paths`, so its fact
    (`pm-excluded`) showed up in B's block and C's snapshot as a leak of the bench, not of the product."""
    for t in built["targets"]:
        for side in ("B", "C"):
            assert not any(t[side]["leaks_block"].values()) and not any(t[side]["leaks_snapshot"].values()), t["id"]


def test_each_side_checks_its_own_snapshot(bench, built):
    """Review r8 (advisor): the snapshot file is per call, so B's build replaced C's before C's was read and both rows
    checked B's snapshot. Each side's snapshot now holds that side's items."""
    for t in built["targets"]:
        for side in ("B", "C"):
            assert t[side]["snapshot_items"] == t[side]["items"], (t["id"], side)


def test_route_parity_reads_the_item_texts_not_the_route_framing(bench, built):
    """Review r8: the agent routes (code, api) frame the Sources differently; parity compares each item's text."""
    for t in built["targets"]:
        assert len({r["prompt_ev"] for r in t["routes"].values()}) == 1, t["id"]
        assert all(r["n_prompt_ev"] == r["n_children"] > 0 for r in t["routes"].values()), t["id"]


def test_fallback_and_revoke_rows_run_on_copies_of_the_store(bench, built):
    """Rows 4 and 5 through the build on store copies (a read-only open of a bare sqlite backup failed before: every
    revoke row was empty). The ledger row and the PM rows report their unmet precondition as False, never None."""
    assert all(r["pass"] for r in built["fallback"]), built["fallback"]
    rv = {r["id"]: r for r in built["revoke"]}
    assert rv["rv-state-only"]["pass"] and rv["rv-state-only"]["removed"] > 0
    assert rv["rv-log-compact"]["pass"] and rv["rv-log-compact"]["log_compacted"]
    # gold prep version 2 (PB-53-S2B): X rests on a call outside A's sources, so the ledger case runs and passes
    assert rv["rv-ledger"]["present_before"] is True
    assert rv["rv-ledger"]["pass"] is True and rv["rv-ledger"]["tombstone"] and not rv["rv-ledger"]["left"]
    pm = built["pm_choices"]
    assert pm["exclude_unmatched"] == 0 and len(pm["rows"][0]["forms"]) == len(bench.PATH_FORMS)
    assert all(r["pass"] is (r["present_before"] and all(f["ok"] for f in r["forms"])) for r in pm["rows"])


def test_every_unticked_path_form_hides_a_store_source(bench, built):
    """Exclude unmatched 0 is not vacuous: each path form hides more store sources than the PM-excluded files alone."""
    for r in built["pm_choices"]["rows"]:
        for f in r["forms"]:
            assert f["matched"] and (f["form"] == "item" or f["excluded_sources"] > r["excluded_before"]), (r["id"], f)


def test_a_line_held_by_the_client_filter_is_counted(bench, prep, monkeypatch):
    """The filter_text line can fail: an evidence item that loses a line to the client filter is counted from the
    build's notes (forced here on every item text; the real project holds no such line)."""
    if bench.REL is None:
        pytest.skip("related (PB-53 S1) is not importable")
    from livetips_m0 import client_scope as CS
    real = CS.filter_text
    monkeypatch.setattr(CS, "filter_text", lambda sc, text: (text, 1) if str(text).startswith("[E") else real(sc, text))
    t = prep["gp"]["targets"][0]
    ctx = prep["ctx"]
    with bench.offline(), bench.store_env(prep["tmp"]):
        got = bench.prep_build(bench.prep_request(t, ctx["root"], bench.load_gold()), "codex", str(ctx["store"].path),
                               exclude=ctx["pm_excluded"])
    assert got["ev"]["children"] and bench.filter_lines(got["res"]) >= 1


def test_an_a_run_does_not_build_b_and_c_and_says_where_the_gate_is(bench, monkeypatch):
    """The build-level runs cost about 35 s per set; they run on the B and C runs only, so the A run stays inside
    tests/test_g0_bench.py's CPU budget. An A run's gate is False with its why, never None and never a pass."""
    monkeypatch.setattr(bench, "REL", object())
    gate = bench.prep_gate({"small": {"build": _good_build(bench)}}, "A")
    assert gate["pass"] is False and gate["checks"] == {} and "B and C runs" in gate["why"]
    assert bench.prep_gate({"small": {"build": _good_build(bench)}}, "B")["pass"] is True
    assert bench.GATE_VARIANTS == ("B", "C")


def test_the_scale_p95_line_reads_the_selection_time(bench, monkeypatch):
    monkeypatch.setattr(bench, "REL", object())
    sets = {"scale": {"build": _good_build(bench), "selection": {"B": {"ms_p95": 70.0}, "C": {"ms_p95": 3001.0}}}}
    assert bench.prep_gate(sets)["checks"]["scale: " + bench.SCALE_P95_LINE] is False


def test_prep_selection_reports_leaks_per_target(bench, gp, prep, monkeypatch):
    """prep_selection hands gold v2 to the leak count (fake related: the shape S1's select returns)."""
    class FakeRel:
        @staticmethod
        def load_prep():
            return {"ms": 3000}

        @staticmethod
        def select(st, **kw):
            return {"items": [{"text_rendered": "E1 The teal palette.", "text": "The teal palette."}],
                    "counts": {"selection_ms": 2.0}, "readiness": {"class": "ready"}}
    monkeypatch.setattr(bench, "REL", FakeRel)
    got = bench.prep_selection(prep["ctx"], gp, None, bench.load_gold(bench.GOLD2))
    assert all(r["leaks"]["excluded"] == ["hidden-call"] for r in got["targets"]), got["targets"]


def test_a_failing_or_unevaluated_prep_gate_sets_the_exit_code(bench, monkeypatch):
    """Review r9: a measured 12.4 line that fails (C 3 of 9 hop facts) exits 1 (old code: 0, only prep.checks
    counted); with --require-prep-gate a gate that is not evaluated exits 3, a passed one 0."""
    ok = {"checks": {"fixture_ok": True}, "checks_pass": True}
    res = {"variant": "C", "targets": [], "totals": {}, "prep": dict(ok, gate={
        "pass": None, "checks": {"small: hop prep rate C at least 6 of 8 and at least B + 4": False},
        "checks_pass": False, "why": "test"})}
    monkeypatch.setattr(bench, "run", lambda *a, **k: res)
    monkeypatch.setattr(bench, "table", lambda r: "")
    monkeypatch.setattr(bench, "misses", lambda r: "")
    assert bench.main(["--no-save", "--set", "none"]) == 1
    res["prep"]["gate"] = {"pass": False, "measured": True, "checks": {}, "checks_pass": False,
                           "why": "related is not importable"}
    assert bench.main(["--no-save", "--set", "none"]) == 1
    assert bench.main(["--no-save", "--set", "none", "--require-prep-gate"]) == 1
    res["prep"]["gate"] = {"pass": False, "measured": False, "checks": {}, "checks_pass": False, "why": "A run"}
    assert bench.main(["--no-save", "--set", "none"]) == 0
    assert bench.main(["--no-save", "--set", "none", "--require-prep-gate"]) == 3
    res["prep"]["gate"] = {"pass": True, "checks": {"x": True}, "checks_pass": True}
    assert bench.main(["--no-save", "--set", "none", "--require-prep-gate"]) == 0
    res["prep"]["gate"] = {"pass": False, "checks": {"x": False}, "checks_pass": False}
    assert bench.main(["--no-save", "--set", "none"]) == 1


def _exit_for(bench, monkeypatch, gate, *flags):
    res = {"variant": "A", "targets": [], "totals": {},
           "prep": {"checks": {"fixture_ok": True}, "checks_pass": True, "gate": gate}}
    monkeypatch.setattr(bench, "run", lambda *a, **k: res)
    monkeypatch.setattr(bench, "table", lambda r: "")
    monkeypatch.setattr(bench, "misses", lambda r: "")
    return bench.main(["--no-save", "--set", "none", *flags])


def test_an_a_run_with_passing_checks_exits_0(bench, monkeypatch, capsys):
    """Review r11: an A run always exited 1, because prep_gate's not measured gate (pass False, no lines) counted as a
    failed gate. The real A gate now says measured False: exit 0, and 3 only with --require-prep-gate."""
    monkeypatch.setattr(bench, "REL", object())
    gate = bench.prep_gate({"small": {"build": _good_build(bench)}}, "A")
    assert gate["measured"] is False and gate["pass"] is False
    assert _exit_for(bench, monkeypatch, gate) == 0
    assert "12.4 gate: not measured on this run" in capsys.readouterr().out
    assert _exit_for(bench, monkeypatch, gate, "--require-prep-gate") == 3


def test_a_measured_failing_gate_still_exits_1(bench, monkeypatch):
    """B and C runs own the gate: one failing line exits 1, a passing gate 0; without related every line is False."""
    monkeypatch.setattr(bench, "REL", object())
    bd = _good_build(bench)
    assert _exit_for(bench, monkeypatch, bench.prep_gate({"small": {"build": bd}}, "C")) == 0
    bd["targets"] = []
    gate = bench.prep_gate({"small": {"build": bd}}, "B")
    assert gate["measured"] is True and gate["pass"] is False
    assert _exit_for(bench, monkeypatch, gate) == 1
    monkeypatch.setattr(bench, "REL", None)
    gate = bench.prep_gate({"small": {"build": _good_build(bench)}}, "C")
    assert gate["measured"] is True and gate["failed"] and set(gate["checks"].values()) == {False}
    assert _exit_for(bench, monkeypatch, gate) == 1


def test_a_b_run_without_a_set_is_not_measured(bench, monkeypatch):
    """No set ran: nothing was measured, so no exit 1 for the gate, and 3 with --require-prep-gate."""
    for rel in (object(), None):
        monkeypatch.setattr(bench, "REL", rel)
        gate = bench.prep_gate({}, "B")
        assert gate["measured"] is False and gate["pass"] is False
        assert _exit_for(bench, monkeypatch, gate) == 0
        assert _exit_for(bench, monkeypatch, gate, "--require-prep-gate") == 3
