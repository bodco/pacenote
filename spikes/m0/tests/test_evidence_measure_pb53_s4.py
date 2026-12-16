"""PB-53 G3 S4 (spec 12.5 and 16 S4): the real-index measurement tooling. The count-only measure log the build writes,
the usage event evidence_prep, `evidence related --review <stem>` and `evidence measure --report`.

Invented data only: the G0 prep project (bench/g0: gold v2 small set plus the prep overlay, the authored extraction and
topic fixtures replayed; Northpoint, clients Acme, Globex and Initech, US names) built through the bench's own
prep_build, and a hand-made log."""
import hashlib
import importlib.util
import io
import json
import os
import re
import socket
import subprocess
from pathlib import Path

import pytest
import yaml

from livetips_m0 import usage
from livetips_m0.evidence import __main__ as CLI
from livetips_m0.evidence import measure as M
from livetips_m0.evidence import related as REL

G0 = Path(__file__).resolve().parents[1] / "bench" / "g0"
ROOT = Path(__file__).resolve().parents[3]
ROUTES = ("codex", "code", "local")


@pytest.fixture(scope="module")
def g0(tmp_path_factory):
    """The G0 prep project, and every prep target built with the flag on on three routes (plus one refresh-like second
    build of the first target) with the usage log on: the measure log and the usage file those builds wrote."""
    spec = importlib.util.spec_from_file_location("g0_run_pb53_s4", G0 / "run.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    tmp = tmp_path_factory.mktemp("g0s4")
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    old_usage = os.environ.get("LT_USAGE_DIR")
    os.environ["LT_USAGE_DIR"] = str(tmp / "usage")
    try:
        with bench.offline(), bench.store_env(tmp):
            ctx = bench.build_prep(tmp / "p", gold, gold2, hashlib.sha256(bench.GOLD2.read_bytes()).hexdigest())
            store = str(ctx["store"].path)
            gp = bench.load_prep_gold()
            builds = []
            for t in gp["targets"]:
                req = bench.prep_request(t, ctx["root"], gold)
                for route in ROUTES:
                    builds.append(dict(bench.prep_build(req, route, store, exclude=ctx["pm_excluded"]), target=t,
                                       route=route))
            yield {"bench": bench, "ctx": ctx, "store": store, "gp": gp, "gold": gold, "gold2": gold2, "tmp": tmp,
                   "builds": builds, "log": M.log_path(store)}
            ctx["store"].close()
    finally:
        if old_usage is None:
            os.environ.pop("LT_USAGE_DIR", None)
        else:
            os.environ["LT_USAGE_DIR"] = old_usage


def _names(x) -> set:
    """Every string value in a nested gold structure."""
    out = set()
    if isinstance(x, dict):
        for v in x.values():
            out |= _names(v)
    elif isinstance(x, list):
        for v in x:
            out |= _names(v)
    elif isinstance(x, str):
        out.add(x)
    return out


def _needles(g0, raw: bool = False) -> set:
    """Every fixture name and path: each file's path, its parts and stems, the project folder, the gold's names,
    titles and invite names, each target's call stem, and the store's entity names, aliases, uris, titles and call
    keys."""
    root = Path(g0["ctx"]["root"])
    out = {str(root), str(g0["tmp"]), root.name}
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        out |= {str(rel), p.name, p.stem, p.name.split(".")[0]}
        out |= set(rel.parts)
    for t in g0["gp"]["targets"]:
        out |= {t.get("title") or "", t.get("client") or "", REL.call_stem(g0["bench"].prep_request(t, root, g0["gold"]))}
        out |= {p.get("name") or "" for p in t.get("theirs") or []}
    out |= {n for n in _names({k: g0["gold"].get(k) for k in ("aliases", "project", "clients", "people")})}
    st = g0["ctx"]["store"]
    out |= {r[0] for r in st.q("SELECT name FROM entity") if r[0]}
    out |= {r[0] for r in st.q("SELECT alias_norm FROM alias") if r[0]}
    for r in st.q("SELECT uri, title, call_key FROM source"):
        out |= {x for x in r if x}
    # the log's own fixed words are not fixture names (the fixture's `pacenote/` folder and the schema's "pacenote")
    vocab = set(re.findall(r"[a-z0-9_]+", json.dumps([M.ENUMS, M.BUILD_INTS, M.BUILD_BOOLS, list(M.ANSWERS.values()),
                                                       M.KINDS, "call at ms counts items_reviewed"])))
    out = {n.strip().lower() for n in out if len(n.strip()) >= 3 and not n.strip().isdigit()}
    return out if raw else {n for n in out if n not in vocab}


def _hits(text: str, needles: set) -> list:
    low = text.lower()
    return sorted(n for n in needles if re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low))


# ---------------------------------------------------------------- acceptance 1: no text, name, path or reason

def test_measure_log_and_usage_event_hold_no_fixture_name_or_path(g0):
    """16 S4 acceptance 1: the log written by the builds of the G0 fixture, and the usage event, grepped for every
    fixture name and path: 0 hits. Not vacuous: one line per build, items found, the event written."""
    text = g0["log"].read_text(encoding="utf-8")
    lines = [x for x in map(json.loads, text.splitlines()) if x["kind"] == "build"]
    assert len(lines) == len(g0["builds"]) and sum(x["items"] for x in lines) > 0
    needles = _needles(g0)
    assert len(needles) > 100, len(needles)
    assert {"acme", "globex", "initech"} <= needles                  # the client names are among them
    assert _hits(text, needles) == []
    # the one word the vocabulary exclusion takes out is the product's own name in the schema, nothing else
    assert _hits(text, _needles(g0, raw=True)) == ["pacenote"]
    events = [json.loads(x) for f in (g0["tmp"] / "usage").glob("*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]
    ev = [e for e in events if e["e"] == "evidence_prep"]
    assert len(ev) == len(g0["builds"]) and sum(e["p"]["linked"] + e["p"]["passages"] + e["p"]["topics"] for e in ev) > 0
    assert _hits("\n".join(json.dumps(e) for e in ev), needles) == []
    # the item texts and reasons the builds selected are not in the log either (a quote, a reason line)
    texts = {i.get("reason") for b in g0["builds"] for i in ((b["ev"] or {}).get("block") or {}).get("items") or []}
    assert texts and not any(r and r.lower() in text.lower() for r in texts)


def test_every_line_is_counts_only_and_adds_up(g0):
    """Each value is a number, a boolean or a fixed word (check_line), the sections and the routes of selection add
    up to the items, and the call is a hash shared by the three routes of one target, a different one per target."""
    lines = [x for x in M.read_log(g0["log"]) if x["kind"] == "build"]
    assert len(lines) == len(g0["builds"])
    for x, b in zip(lines, g0["builds"]):
        for k, v in x.items():
            assert isinstance(v, (int, float, bool)) or k in M.ENUMS or k in ("call", "at"), k
        assert x["route"] == b["route"]
        assert x["linked"] + x["passages"] + x["topics"] == x["items"]
        assert sum(x["via_" + v] for v in M.VIAS) == x["items"]
        assert x["outside_window"] == x["other_series"] + x["older_call"] + x["old_file"] <= x["items"]
        assert x["packed"] <= x["items"] and x["not_packed"] <= x["taken_dropped"]
        assert x["chars"] <= 12000 and x["chars_headers"] <= 15000 and x["growth_chars"] <= 15300
        if x["items"] and not x["left_out"]:        # every route counts what it packed, the Claude routes too
            assert x["packed"] == x["items"] and x["tokens"] > 0 and x["growth_chars"] > x["chars_headers"], x
    calls = [x["call"] for x in lines]
    per_target = [set(calls[i:i + len(ROUTES)]) for i in range(0, len(calls), len(ROUTES))]
    assert all(len(s) == 1 for s in per_target) and len({next(iter(s)) for s in per_target}) == len(per_target)
    assert any(x["outside_window"] > 0 for x in lines) and any(x["taken_dropped"] > 0 for x in lines)


def test_check_line_refuses_text_and_a_failed_line_never_fails_the_build(g0, tmp_path, capsys):
    base = {"schema": M.SCHEMA, "kind": "build", "call": "0" * 16, "at": "2026-11-28T10:00:00Z", "items": 1}
    M.check_line(base)
    for bad in ({"reason": "Linked to Acme"}, {"route": "acme"}, {"items": "3"}, {"call": "Acme weekly"},
                {"vectors": 1}, {"counts": {"claim": {"useful": "yes"}}}, {"at": "Nov 17"}):
        with pytest.raises(M.NotCounts):
            M.check_line(dict(base, **bad))
    # a broken input: no line, no exception, a stderr line without a path
    assert M.record_build({"block": "not a block", "store_path": str(tmp_path / "x.sqlite")}, {}, "codex", {}) is False
    err = capsys.readouterr().err
    assert "line not written" in err and str(tmp_path) not in err
    assert not (tmp_path / "g3-measure").exists()


def test_cited_items_and_taken_but_not_packed_are_counted(g0):
    """cited_facts and cited_items count the sheet facts citing an item; not_packed counts an item dropped as taken
    whose taken source A did not pack on the route (here: every source row of A marked skipped)."""
    import copy
    b = next(x for x in g0["builds"] if (x["ev"] or {}).get("children")
             and ((x["ev"] or {}).get("block") or {}).get("_taken_src"))
    ev, sheet = b["ev"], copy.deepcopy(b["sheet"])
    base = M.build_line(ev, sheet, b["route"], b["req"])
    assert base["cited_facts"] == 0 and base["not_packed_known"]
    kid = ev["children"][0]["id"]
    blk = next(x for x in sheet["blocks"] if isinstance(x.get("facts"), list))
    blk["facts"] = list(blk["facts"]) + [dict(text="x", source_ids=[kid]), dict(text="y", source_ids=[kid, "s-a"])]
    got = M.build_line(ev, sheet, b["route"], b["req"])
    assert got["cited_facts"] == 2 and got["cited_items"] == 1
    n_with_src = sum(1 for v in ev["block"]["_taken_src"].values() if v)
    for s in sheet["sources"]:
        if not REL.is_ev_row(s):
            s["used"] = "skipped"
    none_packed = M.build_line(ev, sheet, b["route"], b["req"])
    assert n_with_src > 0 and none_packed["not_packed"] >= n_with_src > base["not_packed"]


def test_flag_off_build_writes_no_measure_line_and_no_event(g0):
    """Flag off: no file change. A-prep through the same bench build adds no line to the log and no usage event."""
    before = g0["log"].read_bytes()
    n_usage = sum(len(f.read_text(encoding="utf-8").splitlines()) for f in (g0["tmp"] / "usage").glob("*.jsonl"))
    t = g0["gp"]["targets"][0]
    off = g0["bench"].prep_build(g0["bench"].prep_request(t, g0["ctx"]["root"], g0["gold"]), "codex")
    assert off["sheet"] and off["ev"] is None
    assert g0["log"].read_bytes() == before
    assert sum(len(f.read_text(encoding="utf-8").splitlines()) for f in (g0["tmp"] / "usage").glob("*.jsonl")) == n_usage


def test_usage_event_is_declared_in_the_rules_and_the_engine():
    events = yaml.safe_load((ROOT / "rules/usage.yaml").read_text(encoding="utf-8"))["events"]
    assert events["evidence_prep"] == usage.EVENTS["evidence_prep"]
    assert usage.line("evidence_prep", {"readiness": "ready", "linked": 3, "passages": 2, "topics": 0, "chars": 900,
                                        "ms": 41, "vectors": False}) is not None


# ---------------------------------------------------------------- acceptance 2: --review, local only

def _tree(top: Path, skip: Path) -> dict:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in top.rglob("*") if p.is_file() and p != skip}


def _block_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a network or model request")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)            # the code and codex routes are programs, not sockets


def _reviewed(g0):
    """A target whose snapshot holds items, its stem and the item kinds in order."""
    for b in g0["builds"]:
        stem = REL.call_stem(b["req"])
        doc = REL.load_snapshot("", stem, store_path=g0["store"])
        if doc and len(doc["items"]) >= 3:
            return stem, doc
    raise AssertionError("no snapshot with items")


def test_review_writes_only_its_log_line_and_makes_no_request(g0, monkeypatch, capsys):
    """16 S4 acceptance 2: with every socket and every subprocess refused, --review prints the block and appends one
    review line; no other file under the run's folder (project folder, store, snapshots, ledger, usage) changes."""
    stem, doc = _reviewed(g0)
    before = _tree(g0["tmp"], g0["log"])
    n0 = len(g0["log"].read_text(encoding="utf-8").splitlines())
    _block_network(monkeypatch)
    kinds = [it["kind"] for it in doc["items"]]
    answers = (["u", "n", "c", "f", "o", "s"] * 10)[:len(kinds)]
    assert CLI.main(["related", "--review", stem, "--store", g0["store"], "--answers", ",".join(answers)]) == 0
    cap = capsys.readouterr()
    out = json.loads(cap.out.strip().splitlines()[-1])
    assert out["ok"] and out["items"] == len(kinds)
    assert doc["items"][0]["reason"] in cap.err                    # the block is printed for the owner, not logged
    assert _tree(g0["tmp"], g0["log"]) == before
    lines = g0["log"].read_text(encoding="utf-8").splitlines()
    assert len(lines) == n0 + 1
    rv = json.loads(lines[-1])
    assert rv["kind"] == "review" and rv["items_reviewed"] == len(kinds)
    # the review lands on the same call as the build of that stem (the report pairs them by this hash)
    built = [json.loads(x) for x, b in zip(lines, g0["builds"]) if REL.call_stem(b["req"]) == stem]
    assert built and set(x["call"] for x in built) == set([rv["call"]])
    want: dict = {}
    for k, a in zip(kinds, answers):
        want.setdefault(k, {}).setdefault(M.ANSWERS[a], 0)
        want[k][M.ANSWERS[a]] += 1
    assert rv["counts"] == want
    assert _hits(lines[-1], _needles(g0)) == []
    if os.name != "nt":                # POSIX file modes; Windows keeps the folder private by its ACL
        assert stat_mode(g0["log"]) == 0o600 and stat_mode(g0["log"].parent) == 0o700
    rep = M.report(M.read_log(g0["log"]))
    assert rep["calls_reviewed"] >= 1 and rep["answers"]["useful"] == answers.count("u")


def stat_mode(p: Path) -> int:
    return os.stat(p).st_mode & 0o777


def test_review_asks_again_on_a_bad_answer_and_skips_the_rest_at_the_end_of_input(g0, monkeypatch, capsys):
    stem, doc = _reviewed(g0)
    _block_network(monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("u\nmaybe\nn\n"))
    assert CLI.main(["related", "--review", stem, "--store", g0["store"]]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    got = {a: sum(by.get(a, 0) for by in out["counts"].values()) for a in M.ANSWERS.values()}
    assert got["useful"] == 1 and got["not_useful"] == 1 and got["skipped"] == len(doc["items"]) - 2


def test_review_without_a_snapshot_writes_nothing(g0, monkeypatch, capsys):
    n0 = len(g0["log"].read_text(encoding="utf-8").splitlines())
    assert CLI.main(["related", "--review", "2026-01-01-no-such-call", "--store", g0["store"], "--answers", "u"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "no snapshot"
    assert len(g0["log"].read_text(encoding="utf-8").splitlines()) == n0


# ---------------------------------------------------------------- acceptance 3: --report on a hand-made log

def _b(call, at, **kw):
    line = {"schema": M.SCHEMA, "kind": "build", "call": call, "at": at, "route": "codex", "readiness": "ready",
            "partial": False, "stale": False, "vectors": False, "truncated": False, "left_out": False, "saved": True,
            "not_packed_known": True, "ms": 100.0}
    line.update({k: 0 for k in M.BUILD_INTS})
    line.update(kw)
    return line


def _r(call, at, counts):
    return {"schema": M.SCHEMA, "kind": "review", "call": call, "at": at,
            "items_reviewed": sum(sum(v.values()) for v in counts.values()), "counts": counts}


def test_report_reproduces_the_counts_of_a_hand_made_log(tmp_path, monkeypatch, capsys):
    """16 S4 acceptance 3. Three calls: call A built twice (the latest counts), B once, C once on local and left out;
    A reviewed twice (the latest counts), B once, C never; one damaged line and one foreign line are not counted."""
    monkeypatch.setenv("LT_EVIDENCE", "1")
    A, B_, C = "a" * 16, "b" * 16, "c" * 16
    lines = [
        _b(A, "2026-11-17T09:00:00Z", items=4, linked=3, passages=1, chars=2000, growth_chars=2600, tokens=650,
           outside_window=1, other_series=1, cited_facts=0, ms=900.0, taken_dropped=2, not_packed=1),
        _b(A, "2026-11-17T09:30:00Z", items=6, linked=4, passages=2, chars=3000, growth_chars=3800, tokens=950,
           outside_window=3, other_series=2, old_file=1, cited_facts=2, ms=1200.0, taken_dropped=3, not_packed=1),
        _b(B_, "2026-11-18T09:00:00Z", items=4, linked=2, passages=2, chars=2500, growth_chars=3100, tokens=800,
           outside_window=2, older_call=2, cited_facts=1, ms=2500.0, readiness="partial", partial=True),
        _b(C, "2026-11-19T09:00:00Z", route="local", items=2, linked=2, chars=700, growth_chars=0, tokens=0,
           outside_window=0, cited_facts=0, ms=4000.0, left_out=True),
        _r(A, "2026-11-17T12:00:00Z", {"claim": {"useful": 1, "wrong_client": 1}}),
        _r(A, "2026-11-17T18:00:00Z", {"claim": {"useful": 3, "not_useful": 1}, "snippet": {"useful": 1, "outdated": 1}}),
        _r(B_, "2026-11-18T12:00:00Z", {"edge": {"useful": 1, "wrong_fact": 1}, "snippet": {"skipped": 2}}),
    ]
    store = tmp_path / "support" / "evidence" / "p-s4.sqlite"
    log = M.log_path(store)
    log.parent.mkdir(parents=True)
    log.write_text("\n".join(json.dumps(x) for x in lines) + "\n{not json\n"
                   + json.dumps({"schema": "other/1", "kind": "build"}) + "\n", encoding="utf-8")
    assert CLI.main(["measure", "--report", "--store", str(store)]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["builds"] == 4 and rep["calls"] == 3 and rep["calls_reviewed"] == 2
    assert rep["readiness"] == {"ready": 2, "partial": 1}
    assert rep["items_shown"] == 6 + 4 + 2
    assert rep["answers"] == {"useful": 5, "not_useful": 1, "wrong_client": 0, "wrong_fact": 1, "outdated": 1,
                              "skipped": 2}
    assert rep["by_kind"]["claim"]["useful"] == 3 and rep["by_kind"]["snippet"]["skipped"] == 2
    assert rep["precision"] == round(5 / 8, 4) and rep["wrong"] == 2 and rep["wrong_client"] == 0
    assert rep["outside_window"] == {"items": 5, "share": round(5 / 12, 4), "other_series": 2, "older_call": 2,
                                     "old_file": 1}
    assert rep["calls_cited"] == 2
    assert rep["prompt_growth"] == {"max_chars": 3800, "p50_chars": 3100, "max_tokens": 950}
    assert rep["selection_ms"] == {"p50": 1200.0, "p95": 4000.0}       # all four builds, nearest rank
    assert rep["taken_dropped"] == 3 and rep["not_packed"] == 1 and rep["left_out"] == 1
    assert rep["bar"] == {"enough_calls": False, "half_useful": True, "no_wrong_client": True,
                          "cited_in_6_of_10": True, "p95_within_3s": False, "growth_within_15300": True,
                          "no_hidden_or_revoked": "not measured by this log"}


def test_report_without_a_log_and_with_the_flag_off(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_EVIDENCE", "1")
    store = tmp_path / "support" / "evidence" / "p-s4.sqlite"
    assert CLI.main(["measure", "--report", "--store", str(store)]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "no measure log yet"
    assert not (tmp_path / "support").exists()
    monkeypatch.delenv("LT_EVIDENCE")
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "s2"))
    assert CLI.main(["measure", "--report", "--store", str(store), "--config", str(tmp_path / "none.json")]) == 2
