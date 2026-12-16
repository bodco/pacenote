"""PB-55 GraphRAG G5: after the call, what was said against the previous state (docs/specs/PB-55-g5-after-call.md).

One group per acceptance line: the ### What changed section in the notes; the follow-up; the existing task updated
instead of a new one; no false agreements; fully local; client scope and exclusions before ranking; quote and
locator on every line; generated summaries never count as confirmation; flag off = no change. Invented data only
(the G0 fixture: Northpoint, clients Acme and Globex, US names)."""
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from livetips_m0 import callnotes as CN
from livetips_m0 import client_scope as CS
from livetips_m0 import commitments as CM
from livetips_m0 import followup as FU
from livetips_m0.evidence import after as G5
from livetips_m0.evidence import ingest as IG
from livetips_m0.evidence import store as S

FIX = Path(__file__).absolute().parent.parent / "bench" / "g0" / "fixtures"
GLOBEX = "2026-11-18-1100-globex-weekly.md"
ACME = "2026-11-17-1000-acme-weekly-status.md"
TECH = "2026-11-19-1400-acme-technical-sync.md"
TARGET = {GLOBEX: "globex-weekly-2026-11-18", ACME: "acme-weekly-status-2026-11-17", TECH: "acme-technical-sync-2026-11-19"}
SCOPE_OF = {GLOBEX: ("Globex weekly", "Globex"), ACME: ("Acme weekly status", "Acme"), TECH: ("Acme technical sync", "Acme")}


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.delenv("LT_EVIDENCE", raising=False)
    root = tmp_path / "Northpoint"
    shutil.copytree(FIX / "northpoint", root)
    return root


def store_of(root: Path, uid: str = "p-g5") -> str:
    st = S.Store.open(uid=uid, root=str(root))
    IG.ingest(st, str(root), embedder=None, voices={}, quiet_s=0)
    path = str(st.path)
    st.close()
    return path


def notes_of(call: str) -> str:
    return (FIX / "targets" / TARGET[call] / call.replace(".md", ".notes.md")).read_text(encoding="utf-8")


def scope_of(root: Path, call: str):
    title, company = SCOPE_OF[call]
    return CS.decide(str(root), title, [company], call)


def after(root: Path, call: str, scope="auto", path=None, **kw) -> dict:
    """The notes' tasks into the register (record_notes, as callnotes runs it), then G5 on a store built before."""
    live = root / "live"
    path = path or store_of(root)
    sc = scope_of(root, call) if scope == "auto" else scope
    CM.record_notes(str(live), call=call, notes=notes_of(call), aliases=["David"], people={},
                    client=(sc or {}).get("client") or "")
    return G5.reconcile(live, call, store_path=path, scope=sc, root=str(root), people={}, **kw)


def open_with(root: Path, *words) -> list:
    return [i for i in CM.load(str(root / "live")) if i["status"] == "open"
            and all(w in i["text"].lower() for w in words)]


def line_of(root: Path, cid: str) -> int:
    for n, ln in enumerate((root / "live" / "commitments.jsonl").read_text(encoding="utf-8").splitlines(), 1):
        e = json.loads(ln)
        if e.get("op") == "add" and e.get("id") == cid:
            return n
    return 0


# ---------------------------------------------------------------- update the existing task instead of a new one

def test_a_repeated_task_updates_the_existing_one_instead_of_a_new_one(proj):
    res = after(proj, GLOBEX)
    same = [e for e in res["events"] if e["op"] == "same"]
    assert len(same) == 2 and all(e["by"] == "app-auto" and e["source"] == "g5" for e in same)
    sample, mockup = open_with(proj, "sample invoice file"), open_with(proj, "invoice export mockup")
    assert len(sample) == 1 and sample[0]["id"] == "c-dc077a5f21"          # the 11-04 task kept its id
    assert len(mockup) == 1 and mockup[0]["id"] == "c-20eb0d189a"
    assert sample[0]["due"] == "Monday"                                    # the earlier task had no due: this call's


def test_the_due_date_moves_to_this_calls_and_the_line_says_was(proj):
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-20eb0d189a", "due": "Friday", "source": "notes", "at": "2026-11-11T12:00:00+00:00"}])
    notes = notes_of(GLOBEX).replace("send Sarah the updated invoice export mockup", "send Sarah the updated invoice export mockup (due: Tuesday)")
    path = store_of(proj)
    CM.record_notes(str(live), call=GLOBEX, notes=notes, aliases=["David"], people={}, client="globex")
    res = G5.reconcile(live, GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    edit = [e for e in res["events"] if e["op"] == "edit"]
    assert edit == [dict(edit[0], id="c-20eb0d189a", due="Tuesday", source="g5", by="app-auto")]
    assert open_with(proj, "invoice export mockup")[0]["due"] == "Tuesday"
    assert any("Due: Tuesday (was Friday)." in l for l in res["lines"])


def test_was_is_the_earlier_tasks_due_before_this_call_on_the_first_run_and_on_a_rerun(proj):
    """Review PB-55 round 5: "was" came from the earlier task's add, not its due when joined. The 11-04 task had no
    due in its add, a later notes edit gave it Friday, this call says Monday."""
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-dc077a5f21", "due": "Friday", "source": "notes", "at": "2026-11-11T12:00:00+00:00"}])
    path = store_of(proj)
    first = after(proj, GLOBEX, path=path)
    assert open_with(proj, "sample invoice file")[0]["due"] == "Monday"
    assert any("sample invoice file" in l and "Due: Monday (was Friday)." in l for l in first["lines"]), first["lines"]
    again = G5.reconcile(live, GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert again["events"] == [] and again["lines"] == first["lines"]


def test_a_due_date_the_pm_set_by_hand_is_never_moved(proj):
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-20eb0d189a", "due": "Friday", "at": "2026-11-12T09:00:00+00:00"}])
    notes = notes_of(GLOBEX).replace("send Sarah the updated invoice export mockup", "send Sarah the updated invoice export mockup (due: Tuesday)")
    path = store_of(proj)
    CM.record_notes(str(live), call=GLOBEX, notes=notes, aliases=["David"], people={}, client="globex")
    res = G5.reconcile(live, GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert not [e for e in res["events"] if e["op"] == "edit"]
    assert open_with(proj, "invoice export mockup")[0]["due"] == "Friday"


def _later_edit_on_this_calls_task(proj: Path, edit: dict) -> dict:
    """The PM set the earlier task's due by hand (Monday), this call says Tuesday, and this call's task carries a later
    text or owner edit (G1 fold: the later edit's text, owner and due go onto the joined task)."""
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-20eb0d189a", "due": "Monday", "at": "2026-11-12T09:00:00+00:00"}])
    notes = notes_of(GLOBEX).replace("send Sarah the updated invoice export mockup", "send Sarah the updated invoice export mockup (due: Tuesday)")
    path = store_of(proj)
    CM.record_notes(str(live), call=GLOBEX, notes=notes, aliases=["David"], people={}, client="globex")
    here = [i for i in CM.load(str(live)) if CM.in_call(i, GLOBEX) and "invoice export mockup" in i["text"]][0]
    CM.append(str(live), [dict({"op": "edit", "id": here["id"], "at": "2026-11-18T12:30:00+00:00"},
                               **{k: (here[k] if v is None else v) for k, v in edit.items()})])
    return G5.reconcile(live, GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})


@pytest.mark.parametrize("edit", [{"owner": None, "source": "rewrite"}, {"text": "send Sarah the updated invoice export mockup v2"}],
                         ids=["rewrite_owner", "hand_text"])
def test_a_join_never_replaces_a_due_the_pm_set_on_the_earlier_task_when_this_calls_task_was_edited_later(proj, edit):
    """Bug (review PB-55 round 6): the op same alone moved this call's due onto the earlier task when this call's
    task had the later text or owner edit (a Rewrite notes owner move, a call-page text edit)."""
    res = _later_edit_on_this_calls_task(proj, edit)
    assert [e for e in res["events"] if e["op"] == "same" and e["to"] == "c-20eb0d189a"]
    assert open_with(proj, "invoice export mockup")[0]["due"] == "Monday"
    line = [l for l in res["lines"] if "invoice export mockup" in l][0]
    assert "Due:" not in line
    again = G5.reconcile(proj / "live", GLOBEX, store_path=store_of(proj, "p-g5b"), scope=scope_of(proj, GLOBEX),
                         root=str(proj), people={})
    assert again["events"] == [] and open_with(proj, "invoice export mockup")[0]["due"] == "Monday"


def test_a_later_hand_due_on_this_calls_task_wins_over_the_earlier_tasks_hand_due(proj):
    """The latest hand change wins (as in the round 5 carry rule): the PM set Monday on the earlier task, then
    Thursday on this call's task, and the joined task keeps Thursday."""
    res = _later_edit_on_this_calls_task(proj, {"due": "Thursday"})
    assert [e for e in res["events"] if e["op"] == "same" and e["to"] == "c-20eb0d189a"]
    assert open_with(proj, "invoice export mockup")[0]["due"] == "Thursday"


def test_a_due_the_pm_cleared_by_hand_is_not_filled_by_the_join(proj):
    """G1 fold gives an earlier task without a due this call's due; a due the PM cleared by hand stays clear."""
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-dc077a5f21", "due": "", "at": "2026-11-12T09:00:00+00:00"}])
    res = after(proj, GLOBEX)
    assert [e for e in res["events"] if e["op"] == "same" and e["to"] == "c-dc077a5f21"]
    assert open_with(proj, "sample invoice file")[0]["due"] == ""
    assert not any("sample invoice file" in l and "Due:" in l for l in res["lines"])


def test_a_rerun_writes_no_second_join_and_the_same_lines(proj):
    path = store_of(proj)
    first = after(proj, GLOBEX, path=path)
    again = G5.reconcile(proj / "live", GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert again["events"] == [] and again["lines"] == first["lines"]


def test_a_split_by_the_pm_is_never_joined_again(proj):
    path = store_of(proj)
    after(proj, GLOBEX, path=path)
    mine = next(e["id"] for e in CM.read_events(str(proj / "live")) if e.get("op") == "same" and e.get("to") == "c-20eb0d189a")
    CM.split(str(proj / "live"), mine)
    again = G5.reconcile(proj / "live", GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert not [e for e in again["events"] if e.get("to") == "c-20eb0d189a"]
    assert len(open_with(proj, "invoice export mockup")) == 2


def test_two_earlier_tasks_alike_are_not_joined_but_asked(proj):
    res = after(proj, ACME)
    assert not [e for e in res["events"] if e["op"] == "same" and "checklist" in json.dumps(e)]
    checklist = [l for l in res["lines"] if "final rollout checklist" in l or "rollout checklist" in l]
    assert any(l.startswith("[10:01:20] Maybe the same as «") and "several earlier tasks look alike" in l for l in checklist)
    # the SSO mapping has one earlier task: joined
    assert len(open_with(proj, "sso user mapping")) == 1


# ---------------------------------------------------------------- no false agreements

def test_a_we_will_try_mention_never_makes_or_meets_an_agreed_task(proj):
    res = after(proj, TECH)
    idp = [i for i in CM.load(str(proj / "live")) if "idp metadata" in i["text"].lower()]
    assert not [e for e in res["events"] if e["op"] == "same"]               # modality differs: no join
    assert [i["status"] for i in idp if i["id"] == "c-9141a3f38a"] == ["open"]
    assert all(i["status"] == "proposal" for i in idp if i["id"] != "c-9141a3f38a")
    assert any("Maybe the same as «send the IdP metadata file for item 13»" in l and "we will try" in l for l in res["lines"])


def test_an_agreed_mention_never_turns_an_earlier_proposal_into_an_agreement(proj):
    """The 11-03 "try to confirm the pilot user list" stays a proposal when this call's notes say it plainly."""
    notes = notes_of(ACME).replace("- [10:02:05] **David**: book the go-live rehearsal with Emily",
                                   "- [10:02:05] **Mike**: confirm the pilot user list")
    live, path = proj / "live", store_of(proj)
    CM.record_notes(str(live), call=ACME, notes=notes, aliases=["David"], people={}, client="acme")
    res = G5.reconcile(live, ACME, store_path=path, scope=scope_of(proj, ACME), root=str(proj), people={})
    old = next(i for i in CM.load(str(live)) if i["id"] == "c-899fd9b3ce")
    assert old["status"] == "proposal" and old["modality"] == "tentative"
    assert not [e for e in res["events"] if e.get("to") == "c-899fd9b3ce"]
    assert not any(w in " ".join(res["lines"]).lower() for w in ("agreed", "confirmed"))


# ---------------------------------------------------------------- client scope and exclusions before ranking

def _acme_twin(root: Path) -> None:
    """An Acme task with the Globex mockup's words, older and open: only the scope can keep the two apart."""
    CM.append(str(root / "live"), [{"op": "add", "id": "c-acmetwin01", "text": "send Sarah the invoice export mockup",
                                    "owner": "me", "project": "", "series": "|acmeweeklystatus", "client": "acme",
                                    "call": "2026-11-10-1000-acme-weekly-status.md", "t": "10:02:00",
                                    "created": "2026-11-10T10:00:00+00:00", "due": "", "by": "app", "source": "notes"}])


def test_another_clients_task_is_never_a_candidate(proj):
    _acme_twin(proj)
    res = after(proj, GLOBEX)
    assert not [e for e in res["events"] if e.get("to") == "c-acmetwin01"]
    assert any(e.get("to") == "c-20eb0d189a" for e in res["events"])        # the Globex one, alone: joined
    assert "acmetwin" not in json.dumps(res) and not any("2026-11-10" in l for l in res["lines"])


WEEKLY = "2026-11-18-1100-weekly-sync.md"


def _weekly_sync(root: Path, call: str) -> None:
    """An earlier task with no client label under the shared title "Weekly sync" (two clients can share it)."""
    CM.append(str(root / "live"), [{"op": "add", "id": "c-weekly0001", "text": "send Sarah the invoice export mockup",
                                    "owner": "me", "project": "", "series": "|weeklysync", "call": call, "t": "10:02:00",
                                    "created": "2026-11-10T10:00:00+00:00", "due": "", "by": "app", "source": "notes"}])


def _weekly_after(root: Path):
    path = store_of(root)
    live = root / "live"
    CM.record_notes(str(live), call=WEEKLY, notes=notes_of(GLOBEX), aliases=["David"], people={}, client="globex")
    res = G5.reconcile(live, WEEKLY, store_path=path, scope=scope_of(root, GLOBEX), root=str(root), people={})
    return live, res


def test_an_unlabelled_task_under_a_shared_title_is_asked_never_joined(proj):
    """Review PB-55 round 1: a task with no client and only the series title in common ("suggest") is joined only
    when the store puts it on this call's client; here nothing names Globex, so a Maybe line and no join."""
    _weekly_sync(proj, "2026-11-10-1000-weekly-sync.md")
    live, res = _weekly_after(proj)
    assert not [e for e in res["events"] if e.get("to") == "c-weekly0001"]
    assert not [e for e in CM.read_events(str(live)) if e.get("op") == "same" and e.get("to") == "c-weekly0001"]
    maybe = [l for l in res["lines"] if "Maybe the same as «send Sarah the invoice export mockup»" in l]
    assert len(maybe) == 1 and "only the meeting title matches" in maybe[0]
    assert not any("Updated, not new" in l and "of 2026-11-10" in l for l in res["lines"])


def test_an_unlabelled_task_the_store_puts_on_this_client_is_joined(proj):
    """The control: the same task from a call named for Globex (its call mark) is this client's, so it joins."""
    _weekly_sync(proj, "2026-11-10-1000-globex-weekly-sync.md")
    live, res = _weekly_after(proj)
    assert [e for e in res["events"] if e.get("op") == "same" and e.get("to") == "c-weekly0001"]


def test_an_unlabelled_look_alike_next_to_this_clients_task_still_asks(proj):
    """The client check only takes joins away: one candidate on this client plus an unlabelled look-alike under the
    shared title stays a question ("several earlier tasks look alike"), as before the check."""
    _weekly_sync(proj, "2026-11-10-1000-weekly-sync.md")
    CM.append(str(proj / "live"), [{"op": "add", "id": "c-weekly0002", "text": "send Sarah the invoice export mockup",
                                    "owner": "me", "project": "", "series": "|weeklysync",
                                    "call": "2026-11-11-1000-globex-weekly-sync.md", "t": "10:03:00",
                                    "created": "2026-11-11T10:00:00+00:00", "due": "", "by": "app", "source": "notes"}])
    live, res = _weekly_after(proj)
    assert not [e for e in res["events"] if e.get("to") in ("c-weekly0001", "c-weekly0002")]
    assert any("Maybe the same as" in l and "several earlier tasks look alike" in l for l in res["lines"])


def test_a_shared_title_maybe_line_never_reaches_the_email(proj):
    _weekly_sync(proj, "2026-11-10-1000-weekly-sync.md")
    cf = proj / "live"
    md = cf / WEEKLY
    shutil.copy(FIX / "targets" / TARGET[GLOBEX] / GLOBEX, md)
    from livetips_m0 import call_layout as CL
    CL.place(WEEKLY.replace(".md", ".sheet.json"), cf).write_text(
        json.dumps({"schema": "pacenote.sheet/1", "client_scope": scope_of(proj, GLOBEX)}), encoding="utf-8")
    out = cf / WEEKLY.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._register_tasks(md, notes, ["David"])
    got = CN._what_changed(out, md, notes, "en", ev)
    assert "only the meeting title matches" in got
    user = FU.build_user(md)
    assert "Maybe the same as" not in user and "invoice export mockup» of 2026-11-10" not in user


def test_without_a_known_client_nothing_is_joined_and_no_earlier_task_is_quoted(proj):
    """No scope in a two-client project: the store passes every client, so G5 joins nothing and quotes nothing earlier
    (an Acme task with the Globex words would otherwise reach the Globex notes)."""
    _acme_twin(proj)
    rep = [{"decision": "x", "replaces": "Globex export is CSV only, no PDF."}]
    res = after(proj, GLOBEX, scope=None, replaces=rep)
    assert res["events"] == []
    assert not any("Maybe" in l or "Updated" in l or "May replace" in l for l in res["lines"])
    assert "invoice export mockup»" not in " ".join(l for l in res["lines"] if not l.startswith("[11:01:12] New:"))


def test_a_one_client_project_with_plain_folders_still_joins(proj):
    """Review PB-55 round 2: "one client" counts the client folders (meta labels), not every folder. A project with
    only Acme and ordinary folders (docs/specs, src) has no scope and still gets its joins and Updated lines."""
    shutil.rmtree(proj / "docs" / "globex")
    for d in (proj / "live").glob("*globex*"):
        shutil.rmtree(d)
    (proj / "docs" / "specs").mkdir()
    (proj / "src").mkdir()
    assert CS.labels(str(proj)) == ["acme"] and len(CS.label_universe(str(proj))) > 1
    assert scope_of(proj, ACME) is None
    res = after(proj, ACME, scope=None)
    assert [e for e in res["events"] if e["op"] == "same"]
    assert len(open_with(proj, "sso user mapping")) == 1
    assert any("Updated, not new" in l for l in res["lines"])


def test_a_project_with_no_client_folder_but_plain_folders_still_joins(proj):
    """The same with no folder named after the client at all (docs, docs/specs, src only): zero client folders is at
    most one client, so the call still gets its joins."""
    for d in ("acme", "globex"):
        shutil.rmtree(proj / "docs" / d)
    for d in (proj / "live").glob("*globex*"):
        shutil.rmtree(d)
    (proj / "docs" / "specs").mkdir()
    (proj / "src").mkdir()
    assert CS.labels(str(proj)) == [] and len(CS.label_universe(str(proj))) > 1
    res = after(proj, ACME, scope=None)
    assert [e for e in res["events"] if e["op"] == "same"]
    assert any("Updated, not new" in l for l in res["lines"])


def test_a_store_without_a_finished_pass_is_not_one_client(proj):
    """Review PB-55 round 2: a store whose folder list is still at its default (no labels, no last pass) is not a
    one-client project, so a call without a scope gets no join and no earlier task quoted."""
    _acme_twin(proj)
    path = store_of(proj)
    st = S.Store.open(path=path)
    with st.conn:
        st.set_meta("label_universe", "[]")
        st.conn.execute("DELETE FROM meta WHERE key IN ('labels', 'last_pass')")
    st.close()
    res = after(proj, GLOBEX, scope=None, path=path)
    assert res["events"] == []
    assert not any("Maybe" in l or "Updated" in l or "May replace" in l for l in res["lines"])


def test_a_task_the_store_has_not_seen_is_never_joined_or_quoted(proj):
    """Visibility comes from the store's scoped fold: an earlier task the store does not hold yet (written after its
    last pass) is no candidate, even when the register holds it and every text rule fits."""
    reg = proj / "live" / "commitments.jsonl"
    lines = reg.read_text(encoding="utf-8").splitlines(keepends=True)
    mock = [l for l in lines if "c-20eb0d189a" in l]
    reg.write_text("".join(l for l in lines if l not in mock), encoding="utf-8")
    path = store_of(proj)
    with reg.open("a", encoding="utf-8") as f:
        f.writelines(mock)
    res = after(proj, GLOBEX, path=path)
    assert not [e for e in res["events"] if e.get("to") == "c-20eb0d189a"]
    assert not any("«send Sarah the invoice export mockup»" in l for l in res["lines"])
    assert any(e.get("to") == "c-dc077a5f21" for e in res["events"])          # the one the store holds: joined


def test_the_app_passes_only_the_uid_and_the_store_is_the_workers_file(proj):
    path = store_of(proj, uid="p-g5")
    cfg = {"features": {"evidence_store": True}, "evidence": {"uid": "p-g5"}}
    assert G5.store_file(cfg) == path == str(S.store_path("p-g5"))
    live = proj / "live"
    CM.record_notes(str(live), call=GLOBEX, notes=notes_of(GLOBEX), aliases=["David"], people={}, client="globex")
    res = G5.reconcile(live, GLOBEX, cfg=cfg, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert res["store"] and len([e for e in res["events"] if e["op"] == "same"]) == 2


def test_the_calls_own_items_are_never_candidates(proj):
    """A task said twice on this call stays one by record_notes, never joined to itself by G5."""
    res = after(proj, GLOBEX)
    calls = {e["id"]: e["call"] for e in CM.read_events(str(proj / "live")) if e.get("op") == "add"}
    assert all(calls.get(e["to"]) != GLOBEX for e in res["events"] if e["op"] == "same")


def test_a_later_calls_task_is_never_a_candidate_even_without_a_cutoff(proj):
    """The created filter on its own (review PB-55 round 6): no md and no as_of, so the store's fold sees the later
    call's task too; only a task created before this call's task can be the earlier one. The later call's task was
    recorded after this call's (as when this call's notes are rerun after the later call)."""
    CM.append(str(proj / "live"), [{"op": "add", "id": "c-later0002", "text": "send Sarah the updated invoice export mockup",
                                    "owner": "me", "project": "", "series": "|globexweekly",
                                    "call": "2026-11-25-1100-globex-weekly.md", "t": "11:00:30",
                                    "created": _later(1), "due": "", "by": "app", "source": "notes",
                                    "client": "globex"}])
    res = after(proj, GLOBEX)
    joins = {e["to"] for e in res["events"] if e["op"] == "same"}
    assert "c-later0002" not in joins and "c-20eb0d189a" in joins
    assert not any("Maybe" in l and "mockup" in l for l in res["lines"])


def test_the_calls_own_sources_are_excluded_before_ranking(proj, monkeypatch):
    """Acceptance line 6, the exclusion half: the store is read without this call's own transcript and notes."""
    seen = {}
    real = G5.SE.prepared

    def spy(st, scope, **kw):
        seen["exclude"] = list(kw.get("exclude") or [])
        return real(st, scope, **kw)

    real_ids = G5.REL.source_ids

    def ids(*a, **kw):
        seen["own"] = real_ids(*a, **kw)[0]
        return real_ids(*a, **kw)

    md = _call_file(proj, GLOBEX)                                         # the store holds this call's transcript
    out = proj / "live" / GLOBEX.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._register_tasks(md, notes, ["David"])
    monkeypatch.setattr(G5.SE, "prepared", spy)
    monkeypatch.setattr(G5.REL, "source_ids", ids)
    assert "Updated, not new" in CN._what_changed(out, md, notes, "en", ev)
    assert seen["own"] and set(seen["exclude"]) == set(seen["own"])


def test_a_decision_quote_from_a_folder_file_gives_no_line(proj, monkeypatch):
    """Spec section 5: G5 quotes the decision register or a call's files only, never a folder file."""
    cards = {"folder": [{"uri": "docs/plan.md", "quote": "go-live on December 8", "locator": {"lines": [3]}}],
             "both": [{"uri": "docs/plan.md", "quote": "go-live on December 8", "locator": {"lines": [3]}},
                      {"uri": "pacenote/decisions.md", "quote": "Acme go-live stays on December 8",
                       "locator": {"lines": [5]}}]}

    class St:
        def q(self, sql, args=()):
            return [(args[0],)]

    monkeypatch.setattr(G5.SE, "entity_card", lambda st, eid, ctx=None: {"claims": [{"quotes": cards[eid]}]})
    monkeypatch.setattr(G5.S, "norm_alias", lambda t: t)
    W = G5._words("en")
    assert G5._decisions(St(), {}, [{"replaces": "folder"}], W) == []
    got = G5._decisions(St(), {}, [{"replaces": "both"}], W)
    assert len(got) == 1 and "pacenote/decisions.md, line 5" in got[0] and "docs/plan.md" not in got[0]


def test_a_decision_line_comes_only_from_a_decision_this_scope_sees(proj):
    from livetips_m0.decision_notion import snapshot_text
    title = "Acme go-live stays on December 8"
    (proj / "pacenote" / "decisions.md").write_text(snapshot_text(
        [{"date": "2026-11-10", "title": title, "stated_by": "Mike", "area": "Acme"},
         {"date": "2026-11-11", "title": "Globex invoice export is CSV only", "stated_by": "Sarah", "area": "Globex"}],
        "2026-11-14"), encoding="utf-8")
    rep = [{"decision": "go-live moves to December 15", "replaces": title}]
    path = store_of(proj)
    acme = G5.reconcile(proj / "live", ACME, store_path=path, scope=scope_of(proj, ACME), root=str(proj), people={},
                        replaces=rep)
    lines = [l for l in acme["lines"] if l.startswith("May replace")]
    assert len(lines) == 1 and lines[0].startswith("May replace the decision «{}»: «".format(title))
    assert "Source: pacenote/decisions.md, line 5." in lines[0]
    globex = G5.reconcile(proj / "live", GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj),
                          people={}, replaces=rep)
    assert not [l for l in globex["lines"] if l.startswith("May replace")]


# ---------------------------------------------------------------- quote and locator, generated summaries

def test_every_line_about_earlier_evidence_carries_a_quote_and_a_locator(proj):
    res = after(proj, GLOBEX)
    upd = [l for l in res["lines"] if "Updated, not new" in l]
    assert len(upd) == 2
    for l in upd:
        assert l.count("«") == 2 and "Source: commitments register, line " in l
    assert any("line {}.".format(line_of(proj, "c-20eb0d189a")) in l and "«send Sarah the invoice export mockup»" in l
               for l in upd)


def test_a_line_whose_earlier_task_has_no_locator_is_left_out(proj, monkeypatch):
    """Evidence always carries a locator: without the register line of the earlier task the line is not written
    (the join itself stays in the register)."""
    monkeypatch.setattr(G5, "_lines_of", lambda folder: {})
    res = after(proj, GLOBEX)
    assert [e for e in res["events"] if e["op"] == "same"]
    assert not [l for l in res["lines"] if "Updated, not new" in l or "Maybe the same as" in l]
    assert all("Source: " in l for l in res["lines"] if not l.split("] ", 1)[-1].startswith("New: "))


def test_no_line_calls_anything_agreed_or_confirmed_and_joins_are_not_pm_edits(proj):
    live = proj / "live"
    CM.append(str(live), [{"op": "edit", "id": "c-20eb0d189a", "due": "Friday", "source": "notes", "by": "app",
                           "at": "2026-11-11T12:00:00+00:00"}])
    notes = notes_of(GLOBEX).replace("send Sarah the updated invoice export mockup", "send Sarah the updated invoice export mockup (due: Tuesday)")
    path = store_of(proj)
    CM.record_notes(str(live), call=GLOBEX, notes=notes, aliases=["David"], people={}, client="globex")
    res = G5.reconcile(live, GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
    assert [e for e in res["events"] if e["op"] == "edit"] and [e for e in res["events"] if e["op"] == "same"]
    assert not any(w in " ".join(res["lines"]).lower() for w in ("agreed", "confirmed", "домовлено", "підтверджено"))
    path = store_of(proj, uid="p-g5-after")
    st = S.Store.open(path=path, readonly=True)
    try:   # the next pass ingests the joins and the due edit: app-auto, so no pm_override row (PM edits win)
        assert not st.q("SELECT 1 FROM pm_override WHERE field='same' AND value LIKE '%c-20eb0d189a%'")
        assert not st.q("SELECT 1 FROM pm_override WHERE field='edit' AND value LIKE '%Tuesday%'")
    finally:
        st.close()


def test_a_decision_known_only_from_earlier_notes_is_marked_from_notes(proj):
    """Notes are generated: a decision whose only quote is in an earlier call's notes is shown "from notes"."""
    path = store_of(proj)
    rep = [{"decision": "Globex export adds PDF", "replaces": "Globex export is CSV only, no PDF."}]
    res = G5.reconcile(proj / "live", GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={},
                       replaces=rep)
    lines = [l for l in res["lines"] if l.startswith("May replace")]
    assert len(lines) == 1 and " (from notes). Source: live/2026-11-11-globex-weekly/" in lines[0]
    assert not any(w in lines[0].lower() for w in ("agreed", "confirmed"))


# ---------------------------------------------------------------- fully local

def test_no_network_and_no_model(proj, monkeypatch):
    def no(*a, **k):
        raise AssertionError("network")
    monkeypatch.setattr(socket, "create_connection", no)
    monkeypatch.setattr(socket.socket, "connect", no)
    res = after(proj, GLOBEX)
    assert res["store"] and res["lines"]


def test_a_missing_or_damaged_store_gives_nothing_and_keeps_the_register(proj, tmp_path):
    live = proj / "live"
    CM.record_notes(str(live), call=GLOBEX, notes=notes_of(GLOBEX), aliases=["David"], people={}, client="globex")
    before = (live / "commitments.jsonl").read_bytes()
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a database")
    for p in (str(tmp_path / "none.sqlite"), str(bad)):
        res = G5.reconcile(live, GLOBEX, store_path=p, scope=scope_of(proj, GLOBEX), root=str(proj), people={})
        assert res == {"lines": [], "events": [], "store": False}
    assert (live / "commitments.jsonl").read_bytes() == before


def test_the_flag_off_block_opens_no_store(proj):
    path = store_of(proj)
    assert G5.store_file({"features": {}, "evidence": {"store": path}}) == ""
    assert G5.store_file({"features": {"evidence_store": True}, "evidence": {"store": path}}) == path


# ---------------------------------------------------------------- the section in the notes, the follow-up

def _call_file(root: Path, call: str) -> Path:
    src = FIX / "targets" / TARGET[call]
    md = root / "live" / call
    shutil.copy(src / call, md)
    sc = scope_of(root, call)
    (root / "live" / call.replace(".md", ".sheet.json")).write_text(
        json.dumps({"schema": "pacenote.sheet/1", "client_scope": sc}), encoding="utf-8")
    return md


def test_the_notes_get_what_changed_inside_meeting_notes_and_the_page_reads_it(proj):
    md = _call_file(proj, GLOBEX)
    path = store_of(proj)
    out = proj / "live" / GLOBEX.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": path}})
    got = CN._what_changed(out, md, notes, "en", ev)
    assert got == out.read_text(encoding="utf-8") and got != notes
    m = CN.parse_meeting(got)
    assert len(m["changed"]) == 2 and m["changed"][0]["t"] == "11:00:40"
    assert m["changed"][0]["text"].startswith("Updated, not new: «share the sample invoice file for item 13»")
    sec = CN.meeting_text(got)
    assert G5.HEAD in sec and sec.index(G5.HEAD) > sec.index("### Action items")
    # everything else of the notes is as it was
    assert got.replace(sec, "") == notes.replace(CN.meeting_text(notes), "")
    # a rerun replaces the block, never adds a second one
    again = CN._what_changed(out, md, got, "en", ev)
    assert again == got and again.count(G5.HEAD) == 1


def test_ukrainian_notes_get_ukrainian_fixed_words(proj):
    res = after(proj, GLOBEX, lang="uk")
    assert any(l.startswith("[11:01:12] Оновлено, не нове: «") and "Джерело: реєстр задач, рядок " in l for l in res["lines"])


def test_with_changes_goes_before_unclear_and_replaces_an_old_block():
    sec = "## Meeting notes\n### TL;DR\nx\n### Unclear\n- y"
    one = G5.with_changes(sec, ["a"])
    assert one == "## Meeting notes\n### TL;DR\nx\n### What changed\n- a\n### Unclear\n- y"
    assert G5.with_changes(one, ["b"]).count(G5.HEAD) == 1 and "- b" in G5.with_changes(one, ["b"])
    assert G5.with_changes(one, []) == sec
    assert G5.with_changes(sec, []) == sec


def test_the_follow_up_gets_the_changes_without_times_or_sources(proj):
    md = _call_file(proj, GLOBEX)
    out = proj / "live" / GLOBEX.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    before = FU.build_user(md)
    assert "WHAT CHANGED" not in before
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._what_changed(out, md, notes, "en", ev)
    user = FU.build_user(md)
    block = user.split("WHAT CHANGED AGAINST EARLIER CALLS", 1)[1].split("\n\nTRANSCRIPT:", 1)[0]
    assert "- Updated, not new: «send Sarah the updated invoice export mockup»" in block
    assert "Source:" not in block and "[11:" not in block and "line " not in block


def test_a_possible_match_never_reaches_the_email(proj):
    md = _call_file(proj, ACME)
    out = proj / "live" / ACME.replace(".md", ".notes.md")
    notes = notes_of(ACME)
    out.write_text(notes, encoding="utf-8")
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    got = CN._what_changed(out, md, notes, "en", ev)
    assert "Maybe the same as" in got
    user = FU.build_user(md)
    assert "Maybe the same as" not in user and "- Updated, not new: «confirm the SSO user mapping for item 13»" in user


def _in_call_folder(proj: Path):
    """The app keeps an imported call in live/<date-slug>/ (call_layout), its sheet and notes in .work/."""
    cf = proj / "live" / "2026-11-18-globex-weekly"
    cf.mkdir()
    md = cf / GLOBEX
    shutil.copy(FIX / "targets" / TARGET[GLOBEX] / GLOBEX, md)
    from livetips_m0 import call_layout as CL
    sheet = CL.place(GLOBEX.replace(".md", ".sheet.json"), cf)
    sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.write_text(json.dumps({"schema": "pacenote.sheet/1", "client_scope": scope_of(proj, GLOBEX)}), encoding="utf-8")
    out = CL.place(GLOBEX.replace(".md", ".notes.md"), cf)
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    return cf, md, out, notes


def test_flag_off_a_call_in_a_call_folder_keeps_its_register_next_to_the_transcript(proj):
    """Review PB-55 round 3: with the flag off the notes' tasks of a call in live/<date-slug>/ go where main writes
    them, next to the transcript with the call window's items; the project's register is not touched."""
    cf, md, out, notes = _in_call_folder(proj)
    reg = (proj / "live" / "commitments.jsonl").read_bytes()
    CN._register_tasks(md, notes, ["David"])
    assert CN._what_changed(out, md, notes, "en", "") == notes
    assert (proj / "live" / "commitments.jsonl").read_bytes() == reg
    added = [e for e in CM.read_events(str(cf)) if e.get("op") == "add"]
    assert added and all(CM.call_key(e["call"]) == CM.call_key(GLOBEX) for e in added)
    assert {e.get("client") for e in added} == {"globex"}                  # the sheet's client, as for a flat call


def _window_of(cf: Path) -> None:
    """What the call window writes at the end of a live call (engine.write_register, register_dir = the call folder,
    live.py): an On me item the PM ticked done, one the notes also have, and one only the window has."""
    CM.record_call(str(cf), call=GLOBEX, project="", title="Globex weekly", client="globex", people={},
                   actions=[{"id": "a1", "what": "send Sarah the updated invoice export mockup", "t": "11:01:12"},
                            {"id": "a2", "what": "book the demo room for the January review", "t": "11:03:05"}],
                   theirs=[], ticked={"a1": True})


def test_flag_on_window_items_and_notes_tasks_of_a_live_call_are_one_task_in_the_projects_register(proj):
    """Bug (review PB-55 round 3): the window's register of a live call is in its call folder, the notes' tasks and
    G5 used live/commitments.jsonl: a task ticked done in the window came back open and G5 never saw window items."""
    cf, md, out, notes = _in_call_folder(proj)
    path = store_of(proj)
    _window_of(cf)
    CN._register_tasks(md, notes, ["David"])
    window = (cf / "commitments.jsonl").read_bytes()
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": path}})
    got = CN._what_changed(out, md, notes, "en", ev)
    assert (cf / "commitments.jsonl").read_bytes() == window              # the call folder's register is left as it is
    mine = [i for i in CM.load(str(proj / "live")) if CM.in_call(i, GLOBEX)]
    mock = [i for i in mine if "mockup" in i["text"]]
    assert len(mock) == 1 and mock[0]["status"] == "done"                 # ticked in the window, never open again
    assert [i["status"] for i in mine if "demo room" in i["text"]] == ["open"]
    assert "New: «book the demo room for the January review»" in got      # G5 sees the window's items
    assert "Updated, not new: «share the sample invoice file for item 13»" in got
    assert "mockup" not in CN.meeting_text(got).split(G5.HEAD, 1)[1]      # a done task is not on the list
    # a rerun copies nothing twice and writes no second join
    n = len(CM.read_events(str(proj / "live")))
    assert CN._what_changed(out, md, got, "en", ev) == got
    assert len(CM.read_events(str(proj / "live"))) == n


def test_flag_on_notes_without_a_meeting_section_still_bring_the_windows_ticks_to_the_projects_register(proj):
    """Review PB-55 round 6: with no ## Meeting notes section the carry ran after the early return, so a task ticked
    in the call window stayed open in the project's register. The notes stay as they are and nothing is joined."""
    cf, md, out, notes = _in_call_folder(proj)
    path = store_of(proj)
    _window_of(cf)
    bare = notes.replace(CN.meeting_text(notes), "", 1)
    assert CN.MEETING_HEAD not in bare
    out.write_text(bare, encoding="utf-8")
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": path}})
    assert CN._what_changed(out, md, bare, "en", ev) == bare
    assert out.read_text(encoding="utf-8") == bare
    mock = [i for i in CM.load(str(proj / "live")) if CM.in_call(i, GLOBEX) and "mockup" in i["text"]]
    assert len(mock) == 1 and mock[0]["status"] == "done"
    assert not [e for e in CM.read_events(str(proj / "live")) if e.get("op") == "same"]


def _flag_on_first_run(proj: Path):
    cf, md, out, notes = _in_call_folder(proj)
    _window_of(cf)
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._what_changed(out, md, notes, "en", ev)
    return md, out, notes, ev


def _demo(proj: Path) -> dict:
    return [i for i in CM.load(str(proj / "live")) if "demo room" in i["text"]][0]


DEMO_DUE = "### Action items\n- [11:03:05] **David**: book the demo room for the January review (due: Friday)"


def test_a_notes_due_reaches_the_projects_register_when_nobody_set_one(proj):
    """Control for the rerun rule below: a window task with no due gets the notes' due in the project's register."""
    md, out, notes, ev = _flag_on_first_run(proj)
    notes2 = notes.replace("### Action items", DEMO_DUE, 1)
    CN._register_tasks(md, notes2, ["David"], rewrite=True)
    CN._what_changed(out, md, notes2, "en", ev)
    assert _demo(proj).get("due") == "Friday"


# review PB-55 round 6: the PM's edit is an hour before the rerun (the order of a real Rewrite notes), so these
# tests reach the notes and rewrite filter (kept_there) and not the time rule of round 5, which needs the later time
def test_a_rerun_never_replaces_a_due_the_pm_set_by_hand(proj):
    """Bug (review PB-55 round 4): the PM set the due on the call page (project's register), the notes were written
    again with another due; the call folder's register had none, so its notes due edit was copied over the PM's."""
    md, out, notes, ev = _flag_on_first_run(proj)
    live = str(proj / "live")
    CM.append(live, [{"op": "edit", "id": _demo(proj)["id"], "due": "Monday", "at": _later(-1)}])
    notes2 = notes.replace("### Action items", DEMO_DUE, 1)
    CN._register_tasks(md, notes2, ["David"], rewrite=True)
    CN._what_changed(out, md, notes2, "en", ev)
    assert _demo(proj).get("due") == "Monday"
    n = len(CM.read_events(live))
    CN._what_changed(out, md, notes2, "en", ev)
    assert len(CM.read_events(live)) == n                                  # a second rerun copies nothing


def test_a_rerun_never_replaces_a_due_the_pm_set_on_the_joined_earlier_task(proj):
    """The PM's due sits on the earlier task G5 joined this call's task to; a notes due on this call's id (an alias
    there) does not replace it either."""
    cf, md, out, notes = _in_call_folder(proj)
    line = [ln for ln in notes.splitlines() if "item 13" in ln and ln.startswith("- [")][0]
    bare = line.split(" (due:")[0]
    notes = notes.replace(line, bare, 1)                                  # this call's task first comes with no due
    out.write_text(notes, encoding="utf-8")
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._what_changed(out, md, notes, "en", ev)
    live = str(proj / "live")
    joined = [i for i in CM.load(live) if "item 13" in i["text"] and len(i.get("ids") or []) > 1][0]
    CM.append(live, [{"op": "edit", "id": joined["ids"][0], "due": "Monday", "at": _later(-1)}])
    notes2 = notes.replace(bare, bare + " (due: Friday)", 1)
    CN._register_tasks(md, notes2, ["David"], rewrite=True)
    assert any(e.get("source") == "notes" and e.get("due") == "Friday" for e in CM.read_events(str(md.parent)))
    CN._what_changed(out, md, notes2, "en", ev)
    got = [i for i in CM.load(live) if joined["ids"][0] in (i.get("ids") or [i["id"]])][0]
    assert got.get("due") == "Monday"


def test_a_rerun_never_replaces_an_owner_the_pm_set_by_hand(proj):
    """Same path for the owner: Rewrite notes moves an untouched task to the new speaker name (migrate_owners) in the
    call folder's register, which does not know the PM's owner edit made on the call page."""
    md, out, notes, ev = _flag_on_first_run(proj)
    live = str(proj / "live")
    item = [i for i in CM.load(live) if CM.in_call(i, GLOBEX) and i.get("owner") not in ("", "me")][0]
    CM.append(live, [{"op": "edit", "id": item["id"], "owner": "Emily", "at": _later(-1)}])
    owner = item["owner"]
    notes2 = notes.replace("**" + owner + "**", "**Mike**")
    assert notes2 != notes
    CN._register_tasks(md, notes2, ["David"], rewrite=True)
    assert any(e.get("source") == "rewrite" for e in CM.read_events(str(md.parent)))   # the call folder moved it
    CN._what_changed(out, md, notes2, "en", ev)
    got = [i for i in CM.load(live) if item["id"] in (i.get("ids") or [i["id"]])][0]
    assert got.get("owner") == "Emily"


def _later(hours: float) -> str:
    """A time `hours` from now (negative: before); after the first run's copy (its events carry now_iso) when
    positive, so the order of the two changes is explicit."""
    import datetime
    return (datetime.datetime.now().astimezone() + datetime.timedelta(hours=hours)).isoformat(timespec="seconds")


def _rerun_twice(proj: Path, md, out, notes, ev) -> None:
    live = str(proj / "live")
    CN._what_changed(out, md, notes, "en", ev)
    n = len(CM.read_events(live))
    CN._what_changed(out, md, notes, "en", ev)
    assert len(CM.read_events(live)) == n                                  # a second rerun copies nothing


def test_a_rerun_never_brings_back_an_older_server_due_over_a_later_hand_due(proj):
    """Bug (review PB-55 round 5): a server due edit reached the call folder's register (CallSyncService.applyTasks)
    after the first copy, the PM then set another due in the project's register; the rerun copied the older server
    edit after it, so it won the fold."""
    md, out, notes, ev = _flag_on_first_run(proj)
    cf, demo = md.parent, _demo(proj)["id"]
    CM.append(str(cf), [{"op": "edit", "id": demo, "due": "Monday", "at": _later(1), "source": "server"}])
    CM.append(str(proj / "live"), [{"op": "edit", "id": demo, "due": "Thursday", "at": _later(2)}])
    _rerun_twice(proj, md, out, notes, ev)
    assert _demo(proj).get("due") == "Thursday"


def test_a_rerun_never_brings_back_an_older_server_done_over_a_later_reopen(proj):
    md, out, notes, ev = _flag_on_first_run(proj)
    cf, demo = md.parent, _demo(proj)["id"]
    CM.append(str(cf), [{"op": "done", "id": demo, "at": _later(1), "source": "server", "call": GLOBEX}])
    CM.append(str(proj / "live"), [{"op": "reopen", "id": demo, "at": _later(2)}])
    _rerun_twice(proj, md, out, notes, ev)
    assert _demo(proj)["status"] == "open"


def test_a_call_page_edit_in_the_call_folder_keeps_only_the_fields_nobody_changed_later(proj):
    """A call-page edit made in the call folder (text and due) against a later Tracker due change in the project's
    register: the text is copied, the older due is not."""
    md, out, notes, ev = _flag_on_first_run(proj)
    cf, demo = md.parent, _demo(proj)["id"]
    CM.append(str(cf), [{"op": "edit", "id": demo, "text": "book the large demo room for the January review",
                         "due": "Monday", "at": _later(1)}])
    CM.append(str(proj / "live"), [{"op": "edit", "id": demo, "due": "Thursday", "at": _later(2), "source": "tracker"}])
    _rerun_twice(proj, md, out, notes, ev)
    got = [i for i in CM.load(str(proj / "live")) if demo in (i.get("ids") or [i["id"]])][0]
    assert got["text"] == "book the large demo room for the January review" and got.get("due") == "Thursday"


def test_a_newer_change_in_the_call_folder_still_reaches_the_projects_register(proj):
    """Control: the PM's change in the project's register is the older one, the call folder's newer server due and
    done are copied."""
    md, out, notes, ev = _flag_on_first_run(proj)
    cf, demo = md.parent, _demo(proj)["id"]
    CM.append(str(proj / "live"), [{"op": "edit", "id": demo, "due": "Thursday", "at": _later(1)},
                                   {"op": "reopen", "id": demo, "at": _later(1)}])
    CM.append(str(cf), [{"op": "edit", "id": demo, "due": "Monday", "at": _later(2), "source": "server"},
                        {"op": "done", "id": demo, "at": _later(2), "source": "server", "call": GLOBEX}])
    _rerun_twice(proj, md, out, notes, ev)
    got = [i for i in CM.load(str(proj / "live")) if demo in (i.get("ids") or [i["id"]])][0]
    assert got.get("due") == "Monday" and got["status"] == "done"


def test_an_older_server_due_on_this_calls_id_never_beats_a_later_hand_due_on_the_joined_earlier_task(proj):
    """The same rule through a `same` alias: the PM's due sits on the earlier task G5 joined this call's task to."""
    cf, md, out, notes = _in_call_folder(proj)
    CN._register_tasks(md, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._what_changed(out, md, notes, "en", ev)
    live = str(proj / "live")
    joined = [i for i in CM.load(live) if "item 13" in i["text"] and len(i.get("ids") or []) > 1][0]
    here = [x for x in joined["ids"] if any(e.get("op") == "add" and e.get("id") == x for e in CM.read_events(str(cf)))][0]
    earlier = [x for x in joined["ids"] if x != here][0]
    CM.append(str(cf), [{"op": "edit", "id": here, "due": "Monday", "at": _later(1), "source": "server"}])
    CM.append(live, [{"op": "edit", "id": earlier, "due": "Thursday", "at": _later(2)}])
    _rerun_twice(proj, md, out, notes, ev)
    got = [i for i in CM.load(live) if earlier in (i.get("ids") or [i["id"]])][0]
    assert got.get("due") == "Thursday"


@pytest.mark.parametrize("change_text", [False, True])
def test_a_task_the_pm_marked_done_in_the_projects_register_stays_done_after_rewrite_notes(proj, change_text):
    """Rewrite notes writes its own events in the call folder, which does not know the PM's done in the project's
    register: the task stays done, with the same or a changed wording, and no open twin appears."""
    md, out, notes, ev = _flag_on_first_run(proj)
    live = str(proj / "live")
    demo = _demo(proj)["id"]
    CM.append(live, [{"op": "done", "id": demo, "at": _later(1), "source": "manual"}])
    notes2 = notes.replace("book the demo room for the January review", "book the big demo room for the January review") \
        if change_text else notes
    CN._register_tasks(md, notes2, ["David"], rewrite=True)
    _rerun_twice(proj, md, out, notes2, ev)
    got = [i for i in CM.load(live) if demo in (i.get("ids") or [i["id"]])][0]
    assert got["status"] == "done"
    assert not [i for i in CM.load(live) if "demo room" in i["text"] and i["status"] in ("open", "proposal")]


def test_event_times_of_both_writers_compare_as_times():
    assert CN._at_seconds("2026-11-20T10:00:00Z") == CN._at_seconds("2026-11-20T12:00:00+02:00")
    assert CN._at_seconds("2026-11-20T10:00:01+00:00") > CN._at_seconds("2026-11-20T11:00:00+02:00")
    assert CN._at_seconds("") == CN._at_seconds(None) == CN._at_seconds("soon") == -1.0


def test_flag_on_a_named_transcript_meets_the_windows_tick_under_other_words(proj):
    """With the .named.md from .work/ the notes' tasks land in .work/, the window's in the call folder: the notes'
    wording of a task ticked done in the window is still one task, done, in the project's register."""
    cf, md, out, notes = _in_call_folder(proj)
    from livetips_m0 import call_layout as CL
    named = CL.place(GLOBEX.replace(".md", ".named.md"), cf)
    shutil.copy(md, named)
    path = store_of(proj)
    CM.record_call(str(cf), call=GLOBEX, project="", title="Globex weekly", client="globex", people={},
                   actions=[{"id": "a1", "what": "send Sarah the new invoice export mockup", "t": "11:01:12"}],
                   theirs=[], ticked={"a1": True})
    CN._register_tasks(named, notes, ["David"])
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": path}})
    CN._what_changed(out, named, notes, "en", ev)
    mock = [i for i in CM.load(str(proj / "live")) if CM.in_call(i, GLOBEX) and "mockup" in i["text"]]
    assert len(mock) == 1 and mock[0]["status"] == "done"


def test_a_call_in_a_call_folder_gets_its_section_through_the_real_path(proj):
    cf, md, out, notes = _in_call_folder(proj)
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._register_tasks(md, notes, ["David"])
    got = CN._what_changed(out, md, notes, "en", ev)
    assert len(CN.parse_meeting(got)["changed"]) == 2 and "Updated, not new" in got
    assert out.read_text(encoding="utf-8") == got
    assert len([e for e in CM.read_events(str(proj / "live")) if e.get("op") == "same" and e.get("source") == "g5"]) == 2


def test_a_named_transcript_in_a_call_folder_gets_its_section(proj):
    """The app passes the .named.md, which a call folder keeps in .work/: the call end is read from the transcript
    next to it (call_layout.place), so the section is not lost for want of a time."""
    cf, md, out, notes = _in_call_folder(proj)
    from livetips_m0 import call_layout as CL
    named = CL.place(GLOBEX.replace(".md", ".named.md"), cf)
    assert named.parent.name == CL.WORK_DIR
    shutil.copy(md, named)
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": store_of(proj)}})
    CN._register_tasks(named, notes, ["David"])
    got = CN._what_changed(out, named, notes, "en", ev)
    assert len(CN.parse_meeting(got)["changed"]) == 2 and "Updated, not new" in got


def test_a_later_calls_task_is_never_the_earlier_one_through_the_real_path(proj):
    """Review PB-55 round 3: the cutoff (as_of) is the transcript's time; a task of a later call the store already
    holds is never joined or quoted for this call."""
    import datetime
    import os
    later = "2026-11-25-1100-globex-weekly.md"
    CM.append(str(proj / "live"), [{"op": "add", "id": "c-later0001", "text": "send Sarah the updated invoice export mockup",
                                    "owner": "me", "project": "", "series": "|globexweekly", "call": later,
                                    "t": "11:00:30", "created": "2026-11-25T11:00:00+00:00", "due": "", "by": "app",
                                    "source": "notes", "client": "globex"}])
    path = store_of(proj)
    ev = json.dumps({"features": {"evidence_store": True}, "evidence": {"store": path}})

    md = _call_file(proj, GLOBEX)
    out = proj / "live" / GLOBEX.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    CN._register_tasks(md, notes, ["David"])
    t = datetime.datetime.fromisoformat("2026-11-18T12:00:00+00:00").timestamp()
    os.utime(md, (t, t))                                                   # the call ended on 11-18
    got = CN._what_changed(out, md, notes, "en", ev)
    assert "2026-11-25" not in got
    assert "«send Sarah the updated invoice export mockup» is the task «send Sarah the invoice export mockup» of 2026-11-11" in got
    assert not [e for e in CM.read_events(str(proj / "live")) if e.get("op") == "same" and e.get("to") == "c-later0001"]


def test_no_call_end_time_gives_no_section(proj):
    """as_of comes from the transcript's time: without it a fold at "now" could see tasks of later calls."""
    path = store_of(proj)
    CM.record_notes(str(proj / "live"), call=GLOBEX, notes=notes_of(GLOBEX), aliases=["David"], people={}, client="globex")
    res = G5.reconcile(proj / "live", GLOBEX, store_path=path, scope=scope_of(proj, GLOBEX), root=str(proj), people={},
                       md=proj / "live" / "missing.md")
    assert res == {"lines": [], "events": [], "store": False}


# ---------------------------------------------------------------- flag off: no behaviour change

def test_flag_off_notes_register_and_follow_up_are_byte_equal(proj):
    md = _call_file(proj, GLOBEX)
    out = proj / "live" / GLOBEX.replace(".md", ".notes.md")
    notes = notes_of(GLOBEX)
    out.write_text(notes, encoding="utf-8")
    CN._register_tasks(md, notes, ["David"])
    reg = (proj / "live" / "commitments.jsonl").read_bytes()
    user = FU.build_user(md)
    path = store_of(proj)
    for ev in ("", json.dumps({"features": {}, "evidence": {"store": path}})):
        assert CN._what_changed(out, md, notes, "en", ev) == notes
    assert out.read_text(encoding="utf-8") == notes
    assert (proj / "live" / "commitments.jsonl").read_bytes() == reg
    assert FU.build_user(md) == user


def test_flag_off_notes_import_nothing_of_the_store():
    """Without --evidence callnotes and followup load no evidence module (a fresh process)."""
    code = ("import sys; sys.path[:0] = [sys.argv[1]]\n"
            "from livetips_m0 import callnotes, followup\n"
            "callnotes._what_changed(None, None, '## Meeting notes', 'en', '')\n"
            "print(sorted(m for m in sys.modules if m.startswith('livetips_m0.evidence')))\n")
    out = subprocess.run([sys.executable, "-c", code, str(Path(__file__).absolute().parent.parent)],
                         capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "[]"
