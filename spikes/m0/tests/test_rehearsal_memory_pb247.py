"""PB-247 (call review 11.12): a rehearsal never writes to the project's memory and is never read as one of its calls;
the coach's debrief becomes lessons for the next preparation of the call it rehearsed; a one-time cleanup lists the
old records and removes them only with the owner's OK. Synthetic project only (Mike, Emily)."""
import importlib.machinery
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

from livetips_m0 import agreement, callnotes, commitments as CM, decision_notion, localprep, memory, pn_tools
from livetips_m0 import rehearsal_cleanup as RC
from livetips_m0 import rehearsal_memory as RM
from livetips_m0.evidence import ingest

APP = Path(__file__).resolve().parents[3]
REC = APP / "recorder"
TOKEN = "zebraquota"               # only the rehearsal says it; no reader may bring it back
REH_SLUG = "rehearsal-acme-scope-call-with-mike"
REH = "2026-12-08-1725-" + REH_SLUG + ".app.md"
REAL = "2026-12-01-1000-acme-scope.app.md"
DROP = "we did nothing inside the code"


def _load_script(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _add(call, cid, text, owner="me"):
    return {"v": 1, "op": "add", "id": cid, "call": call, "owner": owner, "text": text, "at": "2026-12-08T18:00:00Z",
            "series": "acme|acme scope"}


@pytest.fixture
def project(tmp_path):
    """A project folder: one real call, one rehearsal that (before the fix) wrote into the project register."""
    root = tmp_path / "Acme"
    live = root / "live"
    real = live / "2026-12-01-acme-scope"
    reh = live / ("2026-12-08-" + REH_SLUG)
    for d in (real / ".work", reh / ".work"):
        d.mkdir(parents=True)
    (real / REAL).write_text("[10:00:01] Mike (en): The scope covers invoices and reports.\n", encoding="utf-8")
    (real / REAL.replace(".app.md", ".app.notes.md")).write_text("# Call notes\n- Scope: invoices.\n", encoding="utf-8")
    (reh / REH).write_text("[17:25:01] Emily (en): We change the price, %s, for existing plans too.\n"
                           "[17:40:00] Mike (en): Debrief: %s sounds like hope.\n" % (TOKEN, DROP), encoding="utf-8")
    (reh / REH.replace(".app.md", ".app.notes.md")).write_text(
        "# Call notes\n## Meeting notes\n### Decisions\n- Emily agreed %s.\n" % TOKEN, encoding="utf-8")
    (reh / ".work" / REH.replace(".app.md", ".app.decision-register.json")).write_text(
        json.dumps([{"decision": "price %s" % TOKEN}]), encoding="utf-8")
    (reh / "commitments.jsonl").write_text(json.dumps(_add(REH, "c-reh-1", "send the %s prices" % TOKEN)) + "\n",
                                           encoding="utf-8")
    (live / "commitments.jsonl").write_text(
        json.dumps(_add(REAL, "c-real-1", "send the invoice report to Emily")) + "\n"
        + json.dumps(_add(REH, "c-reh-2", "change the %s prices today" % TOKEN)) + "\n", encoding="utf-8")
    return root


# ---------------------------------------------------------------- what a rehearsal is

def test_rehearsal_by_title_slug_and_folder():
    assert RM.is_rehearsal(REH)
    assert RM.is_rehearsal("/p/live/2026-12-08-" + REH_SLUG + "/.work/" + REH.replace(".app.md", ".app.tips.jsonl"))
    assert RM.is_rehearsal("/p/live/2026-12-08-" + REH_SLUG + "/commitments.jsonl")
    assert RM.is_rehearsal("2026-12-08-1725-" + REH_SLUG)                         # a call key
    assert RM.is_rehearsal("prep-2026-12-08-1400-" + REH_SLUG + ".brief.md")
    assert RM.is_rehearsal("2026-12-08-1725-acme-call-rehearsal.md")              # the last word
    assert RM.is_rehearsal("2026-12-08-1725-репетиція-дзвінка-з-mike.app.md")
    assert not RM.is_rehearsal(REAL)
    assert not RM.is_rehearsal("2026-12-08-1725-plan-the-release-rehearsal-review.app.md")   # a real call about one
    assert not RM.is_rehearsal("/p/live/commitments.jsonl")
    assert RM.same_call("rehearsal acme scope call with mike", "Acme scope")
    assert not RM.same_call("rehearsal acme scope call with mike", "Daily standup")
    assert RM.same_call("rehearsal acme phase 3 call with mike", "Acme scope for phase 3")
    assert not RM.same_call("rehearsal acme phase 3 call with mike", "Acme sync")      # a sibling meeting


def test_copies_identical():
    assert (REC / "src/rehearsal_memory.py").read_text(encoding="utf-8") == \
        (APP / "spikes/m0/livetips_m0/rehearsal_memory.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- criterion 1 and 4: a rehearsal writes nothing

def test_rehearsal_writes_no_register(project):
    live = project / "live"
    reh_dir = live / ("2026-12-08-" + REH_SLUG)
    before = {p: p.read_bytes() for p in (live / "commitments.jsonl", reh_dir / "commitments.jsonl")}
    assert CM.record_call(reh_dir, call=REH, project="Acme", title="Rehearsal acme scope call with Mike",
                          actions=[{"what": "change the prices today", "t": "17:30"}], theirs=[], people={}) == []
    notes = "## Meeting notes\n### Action items\n- [17:30] Me: change the prices today\n"
    assert CM.record_notes(reh_dir, call=REH, notes=notes, people={}) == []
    assert CM.migrate_owners(reh_dir, call=REH, notes=notes) == []
    assert {p: p.read_bytes() for p in before} == before
    # a real call still writes (the guard is the rehearsal only)
    assert CM.record_notes(live / "2026-12-01-acme-scope", call=REAL, notes=notes, people={})


def test_rehearsal_notes_write_no_decisions_and_no_what_changed(project, monkeypatch, tmp_path):
    reh = project / "live" / ("2026-12-08-" + REH_SLUG) / REH
    notes = "## Meeting notes\n### Decisions\n- price\n### Decision register\n- price change | area: billing\n"
    callnotes.take_register(reh, notes)
    assert json.loads(callnotes.register_path(reh).read_text(encoding="utf-8")) == []
    reg = (project / "live" / "commitments.jsonl").read_bytes()
    store = tmp_path / "store.db"
    store.write_text("x", encoding="utf-8")
    from livetips_m0.evidence import after as G5
    monkeypatch.setattr(G5, "store_file", lambda cfg: str(store))          # a store exists: the old code went on
    monkeypatch.setattr(callnotes, "_carry_register", lambda *a: pytest.fail("a rehearsal carried its register"))
    monkeypatch.setattr(G5, "reconcile", lambda *a, **k: pytest.fail("a rehearsal was compared"))
    assert callnotes._what_changed(reh, reh, "x", "en", json.dumps({"store": str(store)})) == "x"
    assert (project / "live" / "commitments.jsonl").read_bytes() == reg


def test_rehearsal_decisions_never_go_to_notion(project, monkeypatch):
    reh = project / "live" / ("2026-12-08-" + REH_SLUG) / REH
    monkeypatch.setattr(decision_notion, "decisions_db", lambda *a, **k: pytest.fail("Notion was asked"))
    a = decision_notion.parse_args(["--from-call", "--call-file", str(reh)])
    assert decision_notion.run(a) == {"ok": True, "added": 0, "skipped": 0, "rehearsal": True}


# ---------------------------------------------------------------- criterion 1 and 4: no reader brings it back

def _no_token(x):
    assert TOKEN not in json.dumps(x, ensure_ascii=False, default=str).lower()


def test_readers_never_see_the_rehearsal(project):
    live = project / "live"
    items = agreement.project_items(live / "2026-12-01-acme-scope")
    _no_token(items)
    assert any(i["id"] == "c-real-1" for i in items)
    _no_token([str(p) for p in pn_tools.call_files(project)])
    _no_token(pn_tools.past_calls(project))
    _no_token([str(p) for p in memory.transcripts(project)])
    # "Acme scope" is inside the rehearsal's slug: without the filter it was its previous call
    prev = localprep.previous_calls(str(live), "Acme scope")
    assert prev and not any(RM.is_rehearsal(p) for p in prev)
    reh_md = str(live / ("2026-12-08-" + REH_SLUG) / REH)
    assert localprep.series_previous({"series_calls": [reh_md, prev[0]], "title": "Acme scope", "live": str(live)}) == [prev[0]]
    # a second rehearsal may read the first one
    assert localprep.previous_calls(str(live), "Rehearsal acme scope call with Mike")


def test_evidence_store_and_what_changed_skip_the_rehearsal(project):
    events = CM.read_events(project / "live")
    kept = ingest.drop_rehearsals(events)
    assert [e["id"] for e in kept] == ["c-real-1"]
    ctx = type("C", (), {"forgotten": set(), "stems": set(), "rids": set()})()
    assert ingest.born_state(ctx, "transcript", "2026-12-08-1725-" + REH_SLUG + ".app", None) == ("excluded", "rehearsal")
    assert ingest.born_state(ctx, "transcript", "2026-12-01-1000-acme-scope.app", None) == ("active", None)
    pool = [i for i in CM.load(project / "live") if not CM.from_rehearsal(i)]
    assert [i["id"] for i in pool] == ["c-real-1"]


def test_search_index_and_digest_skip_the_rehearsal(project):
    sys.path.insert(0, str(REC / "src"))
    import semantic
    reh = project / "live" / ("2026-12-08-" + REH_SLUG) / REH
    real = project / "live" / "2026-12-01-acme-scope" / REAL
    assert semantic.skip_file(reh, ("live", reh.parent.name, reh.name))
    assert not semantic.skip_file(real, ("live", real.parent.name, real.name))
    lt = _load_script("lt_cli_pb247", REC / "bin/lt")
    import datetime as dt
    calls = lt.digest_files(project / "live", 30, today=dt.date(2026, 12, 10))
    assert calls and not any(RM.is_rehearsal(c[2]) for c in calls)


# ---------------------------------------------------------------- criterion 2: the coach's lessons

def test_debrief_becomes_lessons_and_the_next_prep_uses_them(project, monkeypatch):
    live = project / "live"
    reh = live / ("2026-12-08-" + REH_SLUG) / REH
    answer = json.dumps({"lessons": ["Open with the plan, not with an apology."], "drop": [DROP],
                         "say": ["We changed how we test every release."]})
    e = callnotes.rehearsal_lessons(reh, "notes", reh.read_text(encoding="utf-8"), lambda s, u, n: answer)
    assert e["drop"] == [DROP] and e["call"] == REH
    assert callnotes.rehearsal_lessons(live / "2026-12-01-acme-scope" / REAL, "n", "t",
                                       lambda *a: pytest.fail("asked for a real call")) is None
    # an answer that cannot be read keeps the earlier debrief
    assert callnotes.rehearsal_lessons(reh, "notes", "t", lambda s, u, n: "no json here") is None
    assert RM.load(live)[0]["drop"] == [DROP]
    # Rewrite notes: the later debrief replaces the earlier one
    callnotes.rehearsal_lessons(reh, "notes", "t", lambda s, u, n: json.dumps(
        {"lessons": ["Open with the plan."], "drop": [DROP], "say": []}))
    assert len(RM.load(live)) == 1 and RM.load(live)[0]["lessons"] == ["Open with the plan."]
    now = time.mktime(time.strptime("2026-12-09", "%Y-%m-%d"))
    assert RM.for_call(live, "Acme scope", now=now) and not RM.for_call(live, "Daily standup", now=now)
    assert not RM.for_call(live, "Acme scope", now=now + 30 * 86400)          # too old
    monkeypatch.setattr(RM.time, "time", lambda: now)
    block = localprep.rehearsal_lessons({"live": str(live), "title": "Acme scope"})
    assert "Open with the plan." in block and DROP in block
    assert localprep.rehearsal_lessons({"live": str(live), "title": "Daily standup"}) == ""
    pack = localprep.build_pack_ex({"live": str(live), "title": "Acme scope", "use_project_folder": False,
                                    "folders": [], "context": ""})[0]
    assert "Open with the plan." in pack and TOKEN not in pack.lower()


def test_a_dropped_phrase_is_gone_from_the_speech(project):
    live = project / "live"
    RM.record(live, call=REH, title="rehearsal acme scope call with mike", lessons=["x"], drop=[DROP],
              at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    stamp = time.strftime("%Y-%m-%d")
    base = live / (stamp + "-acme-scope") / ("prep-" + stamp + "-1930-acme-scope")
    (base.parent / ".work").mkdir(parents=True)
    brief = base.parent / ".work" / (base.name + ".brief.md")          # a prep's brief is a service file
    brief.write_text("# Live Brief\n## 5. Red lines\n- Do not say: \"we did nothing inside the code\"\n## 6. My update\nOpening: \"We did nothing inside the code. We fixed the cards.\"\n"
                     "1. Cards\n   > We did nothing inside the code, honestly.\n2. Next\n   > Testing starts Monday.\n",
                     encoding="utf-8")
    # the entry is dated by its rehearsal call (2026-12-08): move the clock there for for_call
    lt = _load_script("lt_cli_pb247b", REC / "bin/lt")
    real_time = lt.rehearsal_memory.time.time
    lt.rehearsal_memory.time.time = lambda: time.mktime(time.strptime("2026-12-09", "%Y-%m-%d"))
    try:
        n = lt.scrub_rehearsal_drops(str(base))
    finally:
        lt.rehearsal_memory.time.time = real_time
    text = brief.read_text(encoding="utf-8")
    assert n == 2 and text.lower().count(DROP) == 1          # gone from the speech, the rule line kept
    assert 'Do not say: "we did nothing inside the code"' in text
    assert 'Opening: "We fixed the cards."' in text and "Testing starts Monday." in text and "1. Cards" in text


def test_scrub_ignores_short_phrases_and_keeps_other_lines():
    text, n = RM.scrub("Hope is fine.\nWe hope it works.", ["hope", "we hope"])
    assert n == 0 and text == "Hope is fine.\nWe hope it works."


def test_swift_prep_uses_the_same_words():
    sw = (APP / "app/Sources/LiveTips/PrepRunner.swift").read_text(encoding="utf-8")
    for w in RM.WORDS:
        assert '"%s"' % w in sw


def test_evidence_store_built_before_the_fix_drops_the_rehearsal(project, monkeypatch, tmp_path):
    """A store that took the rehearsal in (the old code: the predicate off) loses it on the next pass, files unchanged."""
    from livetips_m0.evidence import store as S
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    st = S.Store.open(uid="p-247", root=str(project))
    monkeypatch.setattr(RM, "is_rehearsal", lambda p: False)
    ingest.ingest(st, str(project), quiet_s=0, voices={})

    def active_rehearsal():
        return [r[0] for r in st.q("SELECT call_key FROM source WHERE state='active' AND call_key IS NOT NULL")
                if REH_SLUG in str(r[0])]

    def register_ids():
        return {e.get("id") for e in ingest.register_events_at(st, None)}

    assert active_rehearsal() and "c-reh-2" in register_ids()          # the old state
    monkeypatch.undo()
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setenv("LT_EVIDENCE", "1")
    ingest.ingest(st, str(project), quiet_s=0, voices={})
    assert active_rehearsal() == [] and register_ids() == {"c-real-1"}


# ---------------------------------------------------------------- criterion 3: the cleanup

def test_cleanup_lists_then_removes_only_with_the_owner_ok(project, capsys):
    live = project / "live"
    reg_before = (live / "commitments.jsonl").read_text(encoding="utf-8")
    assert RC.main(["--root", str(project)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False and TOKEN not in json.dumps(out)          # no text without --show-text
    regs = {Path(r["register"]).parent.name: [i["id"] for i in r["items"]] for r in out["projects"][0]["registers"]}
    assert regs == {"live": ["c-reh-2"], "2026-12-08-" + REH_SLUG: ["c-reh-1"]}
    assert out["projects"][0]["decisions"][0]["count"] == 1
    assert (live / "commitments.jsonl").read_text(encoding="utf-8") == reg_before      # the listing changed nothing
    assert RC.main(["--root", str(project), "--apply"]) == 2                           # no OK, no change
    assert (live / "commitments.jsonl").read_text(encoding="utf-8") == reg_before
    capsys.readouterr()
    assert RC.main(["--root", str(project), "--apply", "--owner-ok"]) == 0
    assert (live / "commitments.jsonl").read_text(encoding="utf-8").startswith(reg_before)   # append only
    assert [i["id"] for i in CM.load(live)] == ["c-real-1"]
    assert RC.scan(project)["registers"] == [] and RC.scan(project)["decisions"] == []


# ---------------------------------------------------------------- the live lookup (HELP NOW, typed questions)

def _lookup_project(project):
    """The project with the coach's lessons (they say the token too) and a rehearsal folder outside live/."""
    RM.record(project / "live", call=REH, title="Rehearsal acme scope call with Mike",
              lessons=["stop saying %s" % TOKEN], drop=[DROP])
    deep = project / "docs" / ("2026-12-08-" + REH_SLUG) / "notes"
    deep.mkdir(parents=True)
    (deep / "debrief.md").write_text("# Debrief\nEmily agreed %s.\n" % TOKEN, encoding="utf-8")
    (project / "docs" / "scope.md").write_text("# Scope\nThe invoice report goes to Emily.\n", encoding="utf-8")
    edit = {"v": 1, "op": "edit", "id": "c-reh-2", "text": "move the %s prices" % TOKEN, "at": "2026-12-08T18:05:00Z"}
    tick = {"v": 1, "op": "done", "id": "c-real-1", "call": REH, "source": "manual", "at": "2026-12-08T18:06:00Z"}
    with (project / "live" / "commitments.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(edit) + "\n" + json.dumps(tick) + "\n")


def _joined(docs):
    return "\n".join(str(d.get("text")) + " " + str(d.get("path")) for d in docs)


SCOPE = {"client": "acme", "others": ["globex"], "folders": {"acme": ["docs"], "globex": ["globex"]}}


@pytest.mark.parametrize("scope", [None, SCOPE])
def test_live_lookup_never_reads_the_rehearsal(project, scope):
    from livetips_m0.sheet import lookup
    _lookup_project(project)
    docs = lookup.collect("prices invoice report", roots=[str(project)], scope=scope, max_seconds=30)
    text = _joined(docs)
    assert "invoice report" in text and TOKEN not in text and RM.LESSONS not in text
    walked = list(lookup.walk_files(project))
    assert walked and not any(RM.is_rehearsal(p) or p.name == RM.LESSONS or REH_SLUG in str(p) for p in walked)
    # the register: neither the rehearsal's add nor a later edit of its item (the edit names no call)
    reg = project / "live" / "commitments.jsonl"
    kept = lookup._register_scoped(reg, reg.read_text(encoding="utf-8"), scope)
    assert "c-real-1" in kept and "c-reh-2" not in kept and TOKEN not in kept
    assert '"done"' not in kept and REH not in kept           # a rehearsal's tick of a real item is not read either


def test_folder_sources_and_the_call_index_skip_the_rehearsal(project):
    from livetips_m0.sheet import lookup
    _lookup_project(project)
    deep = lookup.deep_files(str(project / "docs"))
    assert deep and not any(REH_SLUG in str(p) for p in deep)
    sheet = {"sources": [{"type": "folder", "path": str(project / "docs"), "access": "ok"}]}
    text = _joined(lookup.collect("invoice report prices", sheet=sheet, max_seconds=30))
    assert "invoice report" in text and TOKEN not in text
    idx = lookup.FolderIndex([str(project)], deep=[str(project / "docs")], max_seconds=30)
    idx.build()
    text = _joined(idx.docs)
    assert "invoice report" in text and TOKEN not in text and RM.LESSONS not in text


def test_preparation_folder_files_skip_a_rehearsal_folder(project):
    """A rehearsal folder kept next to the project's documents (outside live/) is neither a file of the preparation's
    folder source nor a file the evidence store ingests."""
    from livetips_m0.sheet import sources
    _lookup_project(project)
    files, excluded = sources.folder_files(str(project / "docs"))
    paths = [c["path"] for c in files]
    assert any(p.endswith("scope.md") for p in paths)
    assert not any(REH_SLUG in p for p in paths)
    assert excluded.get("rehearsal")
    # the live/ call itself is walked and then marked excluded by its call key; a project document never comes in
    docs = [v for v in ingest.walk(str(project)).values() if v.get("kind") in ("file", "project_state")]
    assert docs and not any(REH_SLUG in str(v.get("path")) for v in docs)
    import datetime
    from livetips_m0 import prepcontext
    cands, why = prepcontext.folder_candidates([str(project / "docs")], {"scope"}, datetime.date.today(), set())
    assert cands and not any(REH_SLUG in c["path"] for c in cands) and why.get("rehearsal")


# ---------------------------------------------------------------- round 4: readers of the folded register

def _rehearsal_tick(project):
    """An older register: the rehearsal also ticked the real item done (before the fix)."""
    tick = {"v": 1, "op": "done", "id": "c-real-1", "call": REH, "source": "manual", "at": "2026-12-08T18:06:00Z"}
    join = {"v": 1, "op": "same", "id": "c-real-1", "to": "c-reh-2", "by": "app-auto", "at": "2026-12-08T18:07:00Z"}
    with (project / "live" / "commitments.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(tick) + "\n" + json.dumps(join) + "\n")


def test_open_items_of_the_live_engine_skip_an_old_rehearsal(project):
    """engine._load_commitments: the open items a real call's tips read (rules/commitments.yaml open_limit)."""
    _rehearsal_tick(project)
    got = CM.open_items(project / "live", series="acme|acme scope", limit=15)
    assert [i["id"] for i in got] == ["c-real-1"]                  # the real item stays open, the rehearsal's is gone
    _no_token(got)
    assert [i["id"] for i in CM.open_items(project / "live", limit=1)] == ["c-real-1"]   # no slot taken by it
    assert TOKEN in json.dumps(CM.load(project / "live"))           # writers and the cleanup still read it raw


def test_tracker_skips_an_old_rehearsal(project):
    import datetime
    from livetips_m0.sheet import tracker
    _rehearsal_tick(project)
    tr = tracker.collect({"live": str(project / "live")}, today=datetime.date(2026, 12, 10))
    _no_token(tr)
    assert [x["ids"] for x in tr["on_me"]] == [["c-real-1"]]


def test_series_open_lines_of_a_rehearsal_stay_out_of_the_pack():
    lines = ["- me: send the invoice report to Emily [2026-12-01-1000-acme-scope]",
             "- me: change the %s prices today [2026-12-08-1725-%s]" % (TOKEN, REH_SLUG)]
    text = localprep.series_open_text({"series_open": lines, "series_name": "Acme", "title": "Acme scope"})
    assert "invoice report" in text and TOKEN not in text
    assert TOKEN in localprep.series_open_text({"series_open": lines, "title": "Rehearsal acme scope call with Mike"})


def test_semantic_index_skips_a_rehearsal_folder_outside_live(project):
    sys.path.insert(0, str(REC / "src"))
    import semantic
    p = project / "docs" / ("2026-12-08-" + REH_SLUG) / "notes" / "debrief.md"
    assert semantic.skip_file(p, ("docs", p.parent.parent.name, "notes", p.name))
    assert semantic.skip_file(project / "live" / RM.LESSONS, ("live", RM.LESSONS))
    assert not semantic.skip_file(project / "docs" / "scope.md", ("docs", "scope.md"))


def test_what_changed_never_joins_a_task_to_an_old_rehearsals_item(tmp_path, monkeypatch):
    """evidence/after._reconcile: the pool of earlier items a real call's task can update. The G0 fixture's 11-04 task
    'send a sample invoice file for item 13' becomes a rehearsal's; the real Globex call of 11-18 repeats it."""
    import shutil
    from livetips_m0 import client_scope as CS
    from livetips_m0.evidence import after as G5
    from livetips_m0.evidence import store as S
    fix = Path(__file__).absolute().parent.parent / "bench" / "g0" / "fixtures"
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.delenv("LT_EVIDENCE", raising=False)
    root = tmp_path / "Northpoint"
    shutil.copytree(fix / "northpoint", root)
    live = root / "live"
    reg = live / "commitments.jsonl"
    # the store took the register in before (it still shows the item): only the register filter in after.py is left
    st = S.Store.open(uid="p-pb247", root=str(root))
    ingest.ingest(st, str(root), embedder=None, voices={}, quiet_s=0)
    path = str(st.path)
    st.close()
    reg.write_text(reg.read_text(encoding="utf-8").replace('"call": "2026-11-04-1100-globex-weekly.md"',
                                                           '"call": "2026-11-04-1100-rehearsal-globex-weekly.md"'),
                   encoding="utf-8")
    old = "c-dc077a5f21"
    assert CM.from_rehearsal(next(i for i in CM.load(live) if i["id"] == old))
    call = "2026-11-18-1100-globex-weekly.md"
    notes = (fix / "targets" / "globex-weekly-2026-11-18" / call.replace(".md", ".notes.md")).read_text(encoding="utf-8")
    sc = CS.decide(str(root), "Globex weekly", ["Globex"], call)
    CM.record_notes(str(live), call=call, notes=notes, aliases=["David"], people={},
                    client=(sc or {}).get("client") or "")
    res = G5.reconcile(live, call, store_path=path, scope=sc, root=str(root), people={})
    touched = {str(e.get(k)) for e in res["events"] for k in ("id", "to")}
    assert old not in touched, res["events"]
    assert any(e["op"] == "same" for e in res["events"])           # the real 11-11 mockup task still joins
    assert not any("2026-11-04" in ln for ln in res["lines"])
