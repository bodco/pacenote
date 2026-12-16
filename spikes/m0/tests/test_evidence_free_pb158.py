"""PB-158: project memory free by default, AI only when needed, one fixed daily allowance.

The app passes LT_EVIDENCE_LIMITS {"mode": "on_demand"}: the background pass sends nothing (vectors and the links
Pacenote finds itself), call facts come from the after-call notes, an AI reads only the few documents a preparation
finds for its meeting, once, and all of it stays under rules/evidence.yaml daily_allowance across projects and AIs.
Invented data and a fake provider only: no model, network or embed request leaves the Mac.
"""
import io
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from test_evidence_extract_pb52_s3 import (  # noqa: E402,F401  (env is a fixture)
    FakeTransport, env, ingest, open_store, put)

from livetips_m0.evidence import __main__ as CLI  # noqa: E402
from livetips_m0.evidence import extract as X  # noqa: E402
from livetips_m0.evidence import related as REL  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402

RULES = X.load_rules()
APP = json.dumps({"mode": "on_demand", "extract": True, "topics": "lazy"})


@pytest.fixture
def app_mode(env, monkeypatch):
    monkeypatch.setenv("LT_EVIDENCE_LIMITS", APP)
    monkeypatch.setenv("LT_EVIDENCE_NO_VECTORS", "1")
    return env


def project(root):
    put(root, "docs/rollout.md", "# Rollout\nThe Halberd rollout starts in March for Acme.\nThe pilot covers 40 seats.\n")
    put(root, "docs/pricing.md", "# Pricing\nHalberd pricing is per seat.\nAcme asked for a yearly plan.\n")
    put(root, "docs/kitchen.md", "# Office\nThe kitchen opens at nine.\nCoffee beans arrive on Fridays.\n")
    put(root, "live/2026-11-04-1000-acme-weekly.md", "[00:01] Speaker 1: we talked about the Halberd rollout\n")
    put(root, "live/2026-11-04-1000-acme-weekly.notes.md",
        "## Decisions\n- Start the Halberd pilot in March\n\n## Risks\n- Acme legal review may slip\n")
    # the commitments register the after-call notes write: a task and an agreement with its kind and condition
    reg = [{"v": 1, "op": "add", "id": "c-aaaaaaaaaa", "text": "send the Halberd pilot timeline to Mike", "owner": "me",
            "series": "|acmeweekly", "call": "2026-11-04-1000-acme-weekly.md", "created": "2026-11-04T10:00:00+00:00"},
           {"v": 1, "op": "add", "id": "c-bbbbbbbbbb", "text": "Acme signs the pilot order by Friday", "owner": "Mike",
            "series": "|acmeweekly", "call": "2026-11-04-1000-acme-weekly.md", "created": "2026-11-04T10:05:00+00:00",
            "kind": "decision", "condition": "if legal approves"}]
    put(root, "live/commitments.jsonl", "\n".join(json.dumps(e) for e in reg) + "\n")


def cli(args, monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    code = CLI.main(args)
    lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
    return code, [json.loads(ln) for ln in lines]


def fake_child(monkeypatch, tr):
    monkeypatch.setattr(W, "ChildTransport", lambda: tr)


# ---------------------------------------------------------------- AC1, AC2: the background pass is free

def test_background_pass_in_app_mode_sends_no_request(app_mode, monkeypatch):
    root = app_mode
    project(root)
    tr = FakeTransport()
    fake_child(monkeypatch, tr)
    code, lines = cli(["pass", "--project-uid", "p-1", "--root", str(root), "--route", "api", "--no-embed",
                       "--quiet-seconds", "0"], monkeypatch)
    assert code == 0 and lines[-1]["status"] == "done" and "extract" not in lines[-1]
    assert tr.requests == [] and tr.summaries == []
    assert not W.ledger_path().exists()
    st = open_store(root)
    assert st.one("SELECT count(*) FROM run WHERE kind='extract'")[0] == 0
    # AC2: the call's decision and risk come from the after-call notes, with no AI request
    names = {r[0] for r in st.q("SELECT name FROM entity WHERE type IN ('decision','risk')")}
    assert "Start the Halberd pilot in March" in names and "Acme legal review may slip" in names
    # and the task and the agreement of the register, with no AI request either
    tasks = {r[0]: r[1] for r in st.q("SELECT id, name FROM entity WHERE id IN ('c-aaaaaaaaaa', 'c-bbbbbbbbbb')")}
    assert tasks.get("c-aaaaaaaaaa") == "send the Halberd pilot timeline to Mike"
    assert tasks.get("c-bbbbbbbbbb") == "Acme signs the pilot order by Friday"
    assert st.meta("ai_mode") == "on_demand"


def test_background_pass_without_app_mode_still_reads_with_ai(env, monkeypatch):
    """The skill and the bench keep the full read (no mode in the settings): the change is the app's only."""
    root = env
    project(root)
    tr = FakeTransport()
    fake_child(monkeypatch, tr)
    code, lines = cli(["pass", "--project-uid", "p-1", "--root", str(root), "--route", "api", "--no-embed",
                       "--quiet-seconds", "0", "--settings-json", json.dumps({"topics": "lazy"})], monkeypatch)
    assert code == 0 and "extract" in lines[-1] and tr.requests


def test_progress_lines_come_before_the_result(app_mode, monkeypatch):
    root = app_mode
    project(root)
    fake_child(monkeypatch, FakeTransport())
    code, lines = cli(["pass", "--project-uid", "p-1", "--root", str(root), "--route", "api", "--no-embed",
                       "--quiet-seconds", "0", "--progress"], monkeypatch)
    assert code == 0
    prog = [ln["progress"] for ln in lines[:-1]]
    assert prog and prog == sorted(prog) and all(0 <= p < 1 for p in prog)
    assert "progress" not in lines[-1] and lines[-1]["ok"] is True


def test_progress_is_throttled_to_one_line_per_percent(app_mode, monkeypatch):
    """Reviewer round 1: a project of many files reports at most once per whole percent, still in order."""
    root = app_mode
    for i in range(250):
        put(root, "docs/note-%03d.md" % i, "# Note %d\nPlain text for the progress check.\n" % i)
    seen = []
    ingest(open_store(root), root, embedder=None, progress=lambda done, total: seen.append((done, total)))
    total = seen[0][1]
    assert total >= 250 and len(seen) <= 100
    pcts = [d * 100 // t for d, t in seen]
    assert pcts == sorted(set(pcts)) and pcts[0] == 0


def test_readiness_is_not_partial_in_app_mode(app_mode, monkeypatch):
    root = app_mode
    project(root)
    fake_child(monkeypatch, FakeTransport())
    cli(["pass", "--project-uid", "p-1", "--root", str(root), "--route", "api", "--no-embed", "--quiet-seconds", "0"],
        monkeypatch)
    monkeypatch.delenv("LT_EVIDENCE_LIMITS")         # a sheet build has no app env: the store's mode counts
    rd = REL.readiness(open_store(root))
    assert rd["class"] == "ready" and "links_only" not in rd["classes"] and "partial" not in rd["classes"]


# ---------------------------------------------------------------- AC3: the meeting read

def test_meeting_read_takes_only_the_closest_documents_once(app_mode, monkeypatch):
    root = app_mode
    project(root)
    st = open_store(root)
    ingest(st, root)
    revs = W.meeting_docs(st, "Halberd rollout Acme", rules=RULES)
    uris = {st.one("SELECT s.uri FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.id=?", (r,))[0] for r in revs}
    assert "docs/rollout.md" in uris and "docs/kitchen.md" not in uris
    assert all(not u.startswith("live/") for u in uris)      # never a transcript or notes (AC2)
    tr = FakeTransport()
    run = W.meeting_pass(st, str(root), revs, {"route": "api", "poll_s": 0.05}, tr, sleep=lambda s: None)
    assert run["status"] == "done" and tr.requests
    sent = "\n".join(r["user"] for r in tr.requests)
    assert "Coffee beans" not in sent and "we talked about" not in sent
    # the second preparation of the same meeting sends nothing: the documents are read
    assert W.meeting_docs(st, "Halberd rollout Acme", rules=RULES) == []
    tr2 = FakeTransport()
    W.meeting_pass(st, str(root), revs, {"route": "api", "poll_s": 0.05}, tr2, sleep=lambda s: None)
    assert tr2.requests == []


def test_meeting_read_does_not_wait_for_the_preparation_hold(app_mode, monkeypatch):
    """Round 2 (merge with PB-166): the meeting read runs inside the preparation that writes index-hold.json. A wait
    there would send the documents only after that preparation; a background pass still waits."""
    root = app_mode
    project(root)
    st = open_store(root)
    ingest(st, root)
    revs = W.meeting_docs(st, "Halberd rollout Acme", rules=RULES)
    waits = []
    monkeypatch.setattr(W, "wait_hold", lambda *a, **k: waits.append(1) or 0.0)
    tr = FakeTransport()
    run = W.meeting_pass(st, str(root), revs, {"route": "api", "poll_s": 0.05}, tr, sleep=lambda s: None)
    assert run["status"] == "done" and tr.requests and waits == []
    p = W.Pass(st, str(root), {"route": "api"}, FakeTransport(), sleep=lambda s: None)
    assert p.hold_wait is True                      # a background pass keeps waiting out the hold


def test_meeting_read_caps_parts_and_resumes_from_the_cache(app_mode, monkeypatch):
    root = app_mode
    body = "".join("## Part {}\nThe Halberd rollout step {} for Acme is planned.\n{}\n".format(i, i, "x " * 2500)
                   for i in range(6))
    put(root, "docs/plan.md", "# Plan\n" + body)
    st = open_store(root)
    ingest(st, root)
    revs = W.meeting_docs(st, "Halberd rollout Acme", rules=RULES)
    assert revs
    put(root, "docs/brief.md", "# Brief\nThe Halberd rollout brief for Acme.\n")
    ingest(st, root)
    revs = W.meeting_docs(st, "Halberd rollout Acme", rules=RULES)
    long_rev = st.one("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.uri='docs/plan.md'")[0]
    assert long_rev in revs and len(revs) == 2
    from livetips_m0.evidence import segments as SG
    parts = len(SG.of_revision(st, long_rev))
    assert parts > 2

    def one_preparation():
        tr = FakeTransport()
        run = W.Pass(st, str(root), {"route": "api", "poll_s": 0.05}, tr, sleep=lambda s: None).run(
            only=W.meeting_docs(st, "Halberd rollout Acme", rules=RULES), max_segments=2)
        return run, tr

    run, tr = one_preparation()
    assert len(tr.requests) == 2 and run["segments_done"] == 2
    assert st.one("SELECT extract_state FROM revision WHERE id=?", (long_rev,))[0] == "pending"   # cut: not done
    # the next preparations send the next parts (the cached ones are free), then the document is done
    sent = 2
    for _ in range(10):
        if st.one("SELECT extract_state FROM revision WHERE id=?", (long_rev,))[0] == "done":
            break
        run, tr = one_preparation()
        assert tr.requests, "a preparation must move on to parts not read yet"
        sent += len(tr.requests)
    assert st.one("SELECT extract_state FROM revision WHERE id=?", (long_rev,))[0] == "done"
    # the other found document gets read too, and then nothing is sent at all
    for _ in range(3):
        one_preparation()
    assert all(st.one("SELECT extract_state FROM revision WHERE id=?", (r,))[0] == "done" for r in revs)
    run, tr = one_preparation()
    assert tr.requests == []


def test_meeting_cli_off_and_busy_send_nothing(app_mode, monkeypatch, tmp_path):
    root = app_mode
    project(root)
    st = open_store(root)
    ingest(st, root)
    st.close()
    req = tmp_path / "req.json"
    req.write_text(json.dumps({"meeting": {"title": "Acme weekly: Halberd rollout"}, "project": {"root": str(root)}}), encoding="utf-8")
    tr = FakeTransport()
    fake_child(monkeypatch, tr)
    monkeypatch.setenv("LT_EVIDENCE_LIMITS", json.dumps({"mode": "on_demand", "extract": False}))
    code, lines = cli(["meeting", "--project-uid", "p-1", "--root", str(root), "--route", "api",
                       "--request-json", "@" + str(req)], monkeypatch)
    assert code == 0 and lines[-1]["status"] == "off" and tr.requests == []
    monkeypatch.setenv("LT_EVIDENCE_LIMITS", APP)
    code, lines = cli(["meeting", "--project-uid", "p-1", "--root", str(root), "--route", "api",
                       "--request-json", "@" + str(req)], monkeypatch)
    assert code == 0 and lines[-1]["documents"] >= 1 and tr.requests
    assert "today" in lines[-1]


# ---------------------------------------------------------------- AC4: one fixed daily allowance

def ledger(rows):
    p = W.ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    day = W.today_local()
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(dict({"at": day + "T10:00:00+0000", "job": "evidence"}, **r)) + "\n")


def test_day_use_sums_every_ai_as_its_share(env):
    a = W.allowance(RULES)
    assert set(a) == {"usd", "pct", "minutes"}
    ledger([{"route": "api", "usd": a["usd"] / 4, "seconds": 30},
            {"route": "codex", "pct": a["pct"] / 4, "seconds": 30},
            {"route": "local", "seconds": a["minutes"] * 60 / 4},
            {"route": "api", "usd": 9.0, "job": "prep"}])           # another job never counts
    u = W.day_use(RULES)
    assert u["share"] == pytest.approx(0.75)
    assert u["usd"] == pytest.approx(a["usd"] / 4) and u["minutes"] == pytest.approx(a["minutes"] / 4)


def test_allowance_split_across_two_ais_stops_requests_and_memory_keeps_working(app_mode):
    root = app_mode
    project(root)
    st = open_store(root)
    ingest(st, root)
    a = W.allowance(RULES)
    # half of today's allowance on a key, half on a plan, other projects: nothing left
    ledger([{"route": "openai", "usd": a["usd"] / 2, "project": "other"},
            {"route": "codex", "pct": a["pct"] / 2, "project": "other"}])
    revs = W.meeting_docs(st, "Halberd rollout Acme", rules=RULES)
    tr = FakeTransport()
    run = W.meeting_pass(st, str(root), revs, {"route": "api", "poll_s": 0.05}, tr, sleep=lambda s: None)
    assert run["status"] == "ceiling" and run["error"] == "daily_allowance" and tr.requests == []
    # memory still answers from the vectors and links it has
    assert st.one("SELECT count(*) FROM snippet")[0] > 0
    assert any("Halberd" in (it.get("text") or "") for it in
               __import__("livetips_m0.evidence.search", fromlist=["search"]).search(st, "Halberd")["items"])


def test_saved_pm_ceilings_are_ignored_in_app_mode(env, monkeypatch):
    monkeypatch.setenv("LT_EVIDENCE_LIMITS", json.dumps({"mode": "on_demand", "pass": {"usd": 50, "pct": 90},
                                                         "local_overflow": True, "topics": "eager"}))
    s = W.app_settings()
    assert s["mode"] == "on_demand" and "ceilings" not in s and s["local_overflow"] is False and s["topics"] == "lazy"
    root = env
    st = open_store(root)
    p = W.Pass(st, str(root), {"route": "api"}, FakeTransport())
    assert p.ceilings()["pass"] == W.allowance(RULES)["usd"]
