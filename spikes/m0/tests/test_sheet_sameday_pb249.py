"""PB-249 (call review 11.12): the Meeting Sheet catches up with the same day before the call, the planned length comes
from the internal decisions, a stand-up's My update starts from yesterday's calls with the overdue Tracker items as one
line, and the sheet never says files could not be read when they were readable. Every fixture is invented (Acme,
Orbit, Mike Carter, Emily Parker); the model is a fake responder."""
import datetime as dt
import json
from pathlib import Path

import pytest

from livetips_m0.sheet import build as B
from livetips_m0.sheet import derive as D
from livetips_m0.sheet import presets as P
from livetips_m0.sheet import readiness as R
from livetips_m0.sheet import sameday as SD
from livetips_m0.sheet import schema as S
from livetips_m0.sheet import sources as SRC
from livetips_m0.sheet import standup as SU
from livetips_m0.sheet import tracker as TR

DAY = "2026-10-14"


# ------------------------------------------------------------------ a prepared client call with a same-day sync

FIRST = {"goal": "Agree the rollout plan with Mike Carter", "blocks": {
    "my_focus": [{"label": "Opening", "text": "Open with the outage report and the Oct 2 patch", "source_ids": ["u1"],
                  "status": "found"},
                 {"label": "Frame", "text": "Say it was only a config tweak and nothing else",
                  "source_ids": ["u1"], "status": "found"}],
    "overview": [{"label": "Time", "text": "Wednesday, 30 minutes", "source_ids": ["s-meeting"], "status": "found"}],
    "best_outcome": [{"label": "Scope", "text": "Mike Carter confirms the 9 rollout steps", "source_ids": ["u1"],
                      "status": "found"}],
    "red_lines": [{"label": "Dates", "text": "No delivery dates on the call", "source_ids": ["u1"], "status": "found"}]}}


def _req(root: Path, **kw):
    r = {"route": "fake", "today": DAY, "preset": "client_sync", "language": "en", "mode": "quick",
         "meeting": {"title": "Acme rollout review", "start": f"{DAY}T18:00:00+02:00", "end": f"{DAY}T18:30:00+02:00"},
         "participants": {"ours": [{"name": "Emily Parker"}], "theirs": [{"name": "Mike Carter", "company": "Acme"}]},
         "project": {"slug": "acme", "root": str(root)}, "live": str(root / "live"), "use_project_folder": False,
         "folders": [], "goal": "Agree the rollout plan with Mike Carter",
         "sources": [{"id": "u1", "type": "text", "title": "Scope notes", "text": "The rollout has 9 steps."}],
         "base": str(root / "live" / f"{DAY}-acme-rollout-review" / f"prep-{DAY}-1800-acme-rollout-review")}
    r.update(kw)
    return r


def _call(live: Path, stamp: str, slug: str, notes: str = None, transcript: str = "Mike Carter: hello\n"):
    d = live / f"{stamp[:10]}-{slug}"
    (d / ".work").mkdir(parents=True, exist_ok=True)
    (d / f"{stamp}-{slug}.app.md").write_text(transcript, encoding="utf-8")
    if notes is not None:
        (d / f"{stamp}-{slug}.app.notes.md").write_text(notes, encoding="utf-8")
    return d


SYNC_NOTES = ("# Acme internal sync\n## Decisions\n- Mention the outage only if Mike Carter asks about it.\n"
              "- Plan 60 minutes for the call, the calendar slot is too short.\n"
              "- The Oct 2 patch did not hold: the error came back today.\n")


@pytest.fixture()
def prepared(tmp_path):
    root = tmp_path / "Acme"
    (root / "live").mkdir(parents=True)
    res = B.build(_req(root), emit=lambda **k: None, responder=lambda s, u: json.dumps(FIRST))
    assert res.get("done"), res
    sheet_path = Path(res["sheet"])
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    # built the evening before; the same day an internal sync, a rehearsal and another project's call happened
    sheet["built_at"] = sheet["refreshed_at"] = "2026-10-13T22:40:00+02:00"
    sheet_path.write_text(json.dumps(sheet), encoding="utf-8")
    live = root / "live"
    _call(live, f"{DAY}-1540", "acme-internal-sync", SYNC_NOTES)
    _call(live, f"{DAY}-1610", "rehearsal-acme-rollout-review", "# Rehearsal notes\n- Mike Carter agreed to a discount.\n")
    _call(live, f"{DAY}-0930", "acme-internal-sync-old", None)          # no notes: nothing to read
    _call(live, "2026-10-13-1500", "acme-weekly", "# Yesterday\n- Something older than the sheet\n")
    return root, sheet_path


PATCH = {"changed": [{"id": None, "text": "Open with the plan; mention the outage only if Mike Carter asks",
                      "call": f"{DAY}-1540-acme-internal-sync"}],
         "added": [{"block": "red_lines", "label": "Outage", "text": "Mention the outage only if Mike Carter asks",
                    "call": f"{DAY}-1540-acme-internal-sync"}],
         "dropped": [],
         "planned_minutes": 60, "planned_from": f"{DAY}-1540-acme-internal-sync"}


def _fact(sheet, block, label):
    b = next(b for b in sheet["blocks"] if b["type"] == block)
    return next((f for f in b["facts"] if f.get("label") == label), None)


def _run(root, sheet_path, responder, **kw):
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    req = {"base": _req(root)["base"], "now": f"{DAY}T17:15:00", "route": "fake", "live": str(root / "live")}
    req.update(kw)
    return SD.run(req, emit=lambda **k: None, responder=responder), sheet


def test_newer_calls_are_the_same_day_after_the_build_without_rehearsal_notes(prepared):
    root, sheet_path = prepared
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    got = SD.newer_calls(sheet, root / "live")
    keys = [c["key"] for c in got]
    assert keys == [f"{DAY}-1540-acme-internal-sync", f"{DAY}-1610-rehearsal-acme-rollout-review"]
    real = got[0]
    assert not real["rehearsal"] and real["notes"].endswith("acme-internal-sync.app.notes.md")
    assert got[1]["rehearsal"]                       # a role play: never read as facts


def test_outside_the_hour_before_the_call_nothing_runs(prepared):
    root, sheet_path = prepared
    calls = []
    res, _ = _run(root, sheet_path, lambda s, u: calls.append(1) or "{}", now=f"{DAY}T15:00:00")
    assert res["done"] is False and "hour" in res["skipped"] and not calls
    res, _ = _run(root, sheet_path, lambda s, u: calls.append(1) or "{}", now=f"{DAY}T18:10:00")
    assert res["done"] is False and not calls


def test_same_day_update_applies_decisions_length_and_marks(prepared):
    root, sheet_path = prepared
    seen = {}
    old = json.loads(sheet_path.read_text(encoding="utf-8"))
    opening = _fact(old, "my_focus", "Opening")

    def responder(system, user):
        seen["system"], seen["user"] = system, user
        p = json.loads(json.dumps(PATCH))
        p["changed"][0]["id"] = opening["id"]
        return json.dumps(p)
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is True, res
    # the prompt: the cached sheet's facts and the sync's notes, never the rehearsal's role play
    assert opening["id"] in seen["user"] and "Mention the outage only if" in seen["user"]
    assert "a discount" not in seen["user"] and "Something older" not in seen["user"]
    assert "=== SOURCE" in seen["user"]               # the notes are fenced as data
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert S.validate(sheet, P.method_names(P.load_rules())) == []
    f = _fact(sheet, "my_focus", "Opening")
    assert f["diff"] == "changed" and f["was"].startswith("Open with the outage report")
    assert "mention the outage only if" in f["text"]
    new = _fact(sheet, "red_lines", "Outage")
    assert new["diff"] == "new" and new["status"] == "found"
    sid = new["source_ids"][0]
    src = next(s for s in sheet["sources"] if s["id"] == sid)
    assert src["type"] == "prev_call" and "acme internal sync" in src["title"].lower() and src["access"] == "ok"
    # criterion 2: the planned length from the internal decision, not the calendar slot
    assert sheet["meeting_ref"]["end"].startswith(f"{DAY}T19:00") and sheet["meeting_ref"]["calendar_end"].startswith(f"{DAY}T18:30")
    assert sheet["planned"]["minutes"] == 60
    # criterion 1: the person sees "Updated at hh:mm from <call>" on the sheet and in the brief
    upd = _fact(sheet, "header", "Updated")
    assert upd and upd["text"].startswith("Updated at 17:15 from") and "acme internal sync" in upd["text"].lower()
    base = res["sheet"][:-len(".sheet.json")]
    brief = Path(str(sheet_path).replace(".sheet.json", ".brief.md")).read_text(encoding="utf-8")
    assert "Updated at 17:15 from" in brief
    live_facts = json.loads(Path(str(sheet_path).replace(".sheet.json", ".facts.json")).read_text(encoding="utf-8"))
    assert not any(x.get("sheet_fact") == upd["id"] for x in live_facts)      # never a live fact card
    assert sheet["versions"][-1]["note"] == "same-day update" and base
    assert sheet["same_day"]["calls"][0]["key"] == f"{DAY}-1540-acme-internal-sync"
    # criterion 5: the cost is in the result and the sheet, under the cap
    assert "cost_usd" in res and res["cost_usd"] <= SD.MAX_USD and "cost_usd" in sheet["same_day"]


def test_same_day_update_runs_once_per_call(prepared):
    root, sheet_path = prepared
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps({"changed": [], "added": [], "dropped": []}))
    assert res["done"] is True
    calls = []
    res, _ = _run(root, sheet_path, lambda s, u: calls.append(1) or "{}", now=f"{DAY}T17:25:00")
    assert res["done"] is False and not calls


def test_a_call_that_ends_after_the_first_update_is_still_applied(prepared):
    root, sheet_path = prepared
    empty = lambda s, u: json.dumps({"changed": [], "added": [], "dropped": []})  # noqa: E731
    assert _run(root, sheet_path, empty)[0]["done"] is True              # refreshed_at moves to the update's time
    _call(root / "live", f"{DAY}-1640", "acme-quick-check", "# Quick check\n- Emily Parker owns the demo.\n")
    seen = {}

    def responder(system, user):
        seen["user"] = user
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res, _ = _run(root, sheet_path, responder, now=f"{DAY}T17:30:00")
    assert res["done"] is True and "Emily Parker owns the demo" in seen["user"]
    assert "Mention the outage only if" not in seen["user"]            # the first call is applied already
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert [c["key"] for c in sheet["same_day"]["calls"]][:2] == [f"{DAY}-1640-acme-quick-check", f"{DAY}-1540-acme-internal-sync"]


def test_another_clients_call_stays_out(prepared, monkeypatch):
    root, sheet_path = prepared
    from livetips_m0 import client_scope as CS
    monkeypatch.setattr(CS, "side", lambda scope, path: "other" if "internal-sync" in str(path) else "own")
    res, _ = _run(root, sheet_path, lambda s, u: "{}", _client_scope={"client": "Acme", "root": str(root)})
    assert res["done"] is False and "nothing new" in res["skipped"]


def test_an_edit_during_the_update_is_never_overwritten(prepared):
    root, sheet_path = prepared

    def responder(system, user):
        s = json.loads(sheet_path.read_text(encoding="utf-8"))
        s["goal"] = "Changed by the person meanwhile"
        sheet_path.write_text(json.dumps(s), encoding="utf-8")
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is False and "changed during" in res["skipped"]
    assert json.loads(sheet_path.read_text(encoding="utf-8"))["goal"] == "Changed by the person meanwhile"


def test_user_edits_stay(prepared):
    root, sheet_path = prepared
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    f = _fact(sheet, "my_focus", "Opening")
    f["status"], f["text"] = "edited", "My own opening"
    sheet_path.write_text(json.dumps(sheet), encoding="utf-8")
    patch = {"changed": [{"id": f["id"], "text": "Model text", "call": f"{DAY}-1540-acme-internal-sync"}],
             "added": [], "dropped": [{"id": f["id"]}]}
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps(patch))
    assert res["done"] is True
    after = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert _fact(after, "my_focus", "Opening")["text"] == "My own opening"


@pytest.mark.parametrize("code,name", [("pl", "Polish"), ("de", "German"), ("uk", "Ukrainian"), ("", "English")])
def test_the_update_is_written_in_the_language_of_the_sheet(prepared, code, name):
    """PB-381: a Polish or German sheet is updated in Polish or German, not in English."""
    root, sheet_path = prepared
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    sheet["language"] = code
    sheet_path.write_text(json.dumps(sheet), encoding="utf-8")
    seen = {}

    def responder(system, user):
        seen["system"] = system
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is True and name in seen["system"], res


def test_the_prompt_stays_under_the_cost_cap(prepared):
    root, sheet_path = prepared
    live = root / "live"
    _call(live, f"{DAY}-1730", "acme-internal-sync-two", "word " * 200_000)
    seen = {}

    def responder(system, user):
        seen["n"] = len(system) + len(user)
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is True
    assert SD.worst_cost(seen["n"]) <= SD.MAX_USD


def test_rehearsal_lessons_reach_the_update(prepared):
    from livetips_m0 import rehearsal_memory as RM                  # PB-247's lessons store (merged in, never skipped)
    root, sheet_path = prepared
    RM.record(root / "live", call=f"{DAY}-1610-rehearsal-acme-rollout-review.app.md",
              title="Rehearsal Acme rollout review", lessons=["Lead with the plan, not the excuse"],
              drop=["it was only a config tweak"], at=f"{DAY}T16:40:00+0200")
    # a rehearsal of a sibling meeting of the same project the same day: its lessons are not this call's
    _call(root / "live", f"{DAY}-1620", "rehearsal-acme-budget-talk", "# Rehearsal notes\n- role play\n")
    RM.record(root / "live", call=f"{DAY}-1620-rehearsal-acme-budget-talk.app.md",
              title="Rehearsal Acme budget talk", lessons=["Ask Emily Parker for the budget sheet first"],
              at=f"{DAY}T16:50:00+0200")
    seen = {}

    def responder(system, user):
        seen["user"] = user
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is True and "Lead with the plan" in seen["user"]
    assert "budget sheet first" not in seen["user"]
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    frame = _fact(sheet, "my_focus", "Frame")
    assert frame is None or "only a config tweak" not in frame["text"]
    assert not any("budget" in c["key"] for c in sheet["same_day"]["calls"])


def test_a_rehearsal_named_unlike_the_calendar_still_counts():
    titles = SD.meeting_titles({"meeting": {"title": "Acme: scope for phase 3"}},
                               "/x/.work/prep-2026-10-14-1800-acme-scope-for-phase-3", {"title": "Meeting Sheet: Mike Carter"})
    assert titles == ["Acme: scope for phase 3", "acme scope for phase 3"]
    from livetips_m0 import rehearsal_memory as RM
    assert any(RM.same_call("rehearsal acme phase 3 call with mike", t) for t in titles)
    assert not any(RM.same_call("rehearsal acme budget talk", t) for t in titles)


# ------------------------------------------------------------------ a cut-off or non-JSON answer is never an update

CUT = ('{"changed": [{"id": "f-x", "text": "Open with the plan", "call": "k"}, '
       '{"id": "f-y", "text": "Mention the out')


@pytest.mark.parametrize("answer", [CUT, "Sorry, I cannot help with that.", "[]"])
def test_a_broken_answer_is_not_an_update(prepared, tmp_path, monkeypatch, answer):
    root, sheet_path = prepared
    state = tmp_path / "state" / "routes.json"
    state.parent.mkdir()
    monkeypatch.setenv("LT_AI_STATE", str(state))
    before = sheet_path.read_text(encoding="utf-8")
    res, _ = _run(root, sheet_path, lambda s, u: answer)
    assert res["done"] is False and res.get("error") and "cost_usd" in res
    assert sheet_path.read_text(encoding="utf-8") == before            # nothing written: no Updated line, no same_day
    sheet = json.loads(before)
    assert _fact(sheet, "header", "Updated") is None and "same_day" not in sheet
    rows = [json.loads(x) for x in state.with_name("spend-ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and rows[-1]["job"] == "sheet-sameday" and rows[-1]["error"] is True
    # the calls stay to be applied: the next tick asks the model again and a good answer goes in
    calls = []

    def good(s, u):
        calls.append(1)
        return json.dumps({"changed": [], "added": [], "dropped": []})
    res2, _ = _run(root, sheet_path, good, now=f"{DAY}T17:20:00")
    assert calls and res2["done"] is True


def test_broken_answers_stop_after_two_tries(prepared):
    root, sheet_path = prepared
    calls = []

    def broken(s, u):
        calls.append(1)
        return CUT
    for minute in ("15", "20"):
        assert _run(root, sheet_path, broken, now=f"{DAY}T17:{minute}:00")[0]["done"] is False
    res, _ = _run(root, sheet_path, broken, now=f"{DAY}T17:25:00")
    assert len(calls) == 2 and res["done"] is False and "twice" in res["skipped"]
    s = json.loads(sheet_path.read_text(encoding="utf-8"))
    s["refreshed_at"] = f"{DAY}T17:26:00+02:00"                           # a Refresh: the update tries again
    sheet_path.write_text(json.dumps(s), encoding="utf-8")
    assert _run(root, sheet_path, broken, now=f"{DAY}T17:27:00")[0]["done"] is False and len(calls) == 3
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps({"changed": [], "added": [], "dropped": []}),
                  now=f"{DAY}T17:30:00", force=True)
    assert res["done"] is True                                         # force retries


def test_a_patch_key_that_is_not_a_list_counts_as_empty(prepared):
    root, sheet_path = prepared
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps({"changed": "none", "added": None, "dropped": []}))
    assert res["done"] is True and res["changed"] == 0 and res["new"] == 0


def test_a_fallback_claude_route_stays_on_sonnet(prepared, monkeypatch):
    root, sheet_path = prepared
    seen = {}
    real = B.Asker.__init__

    def spy(self, route, req, responder=None):
        seen["models"] = dict(req.get("models") or {})
        return real(self, route, req, responder)
    monkeypatch.setattr(B.Asker, "__init__", spy)
    _run(root, sheet_path, lambda s, u: json.dumps({"changed": [], "added": [], "dropped": []}),
         models={"code": "opus", "api": "claude-opus-5-5"})
    assert seen["models"]["code"] == "sonnet" and seen["models"]["api"] == SD.PRICE_MODEL


# ------------------------------------------------------------------ a rehearsal changes the speech only (round 3)

REH = f"{DAY}-1610-rehearsal-acme-rollout-review"
SYNC = f"{DAY}-1540-acme-internal-sync"


def _lessons(root):
    from livetips_m0 import rehearsal_memory as RM
    RM.record(root / "live", call=f"{REH}.app.md", title="Rehearsal Acme rollout review",
              lessons=["Lead with the plan, not the excuse"], at=f"{DAY}T16:40:00+0200")


def _rehearsal_patch(sheet, call):
    time_f = _fact(sheet, "overview", "Time")
    opening = _fact(sheet, "my_focus", "Opening")
    p = {"changed": [{"id": time_f["id"], "text": "Mike Carter agreed to 8k", "call": call},
                     {"id": opening["id"], "text": "Lead with the plan", "call": call}],
         "added": [{"block": "overview", "label": "Deal", "text": "Mike Carter accepted the discount", "call": call},
                   {"block": "red_lines", "label": "Excuse", "text": "No excuses for the outage", "call": call}],
         "dropped": [{"id": _fact(sheet, "best_outcome", "Scope")["id"], "call": call}],
         "planned_minutes": 90, "planned_from": call}
    if call is None:
        for k in ("changed", "added", "dropped"):
            for x in p[k]:
                x.pop("call")
        p["planned_from"] = ""
    return p


def test_a_rehearsal_patch_changes_the_speech_blocks_only(prepared):
    root, sheet_path = prepared
    _lessons(root)
    old = json.loads(sheet_path.read_text(encoding="utf-8"))
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps(_rehearsal_patch(old, REH)))
    assert res["done"] is True, res
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert _fact(sheet, "overview", "Time")["text"] == "Wednesday, 30 minutes"      # a role play is not a fact
    assert _fact(sheet, "overview", "Deal") is None
    assert _fact(sheet, "my_focus", "Opening")["text"] == "Lead with the plan"       # the coach's lessons apply
    assert _fact(sheet, "red_lines", "Excuse")["diff"] == "new"
    assert _fact(sheet, "best_outcome", "Scope") is None                              # a speech block: dropped
    # the planned length never comes from a rehearsal
    assert "planned" not in sheet and sheet["meeting_ref"]["end"].startswith(f"{DAY}T18:30")


def test_with_only_a_rehearsal_new_a_keyless_patch_changes_the_speech_only(prepared):
    root, sheet_path = prepared
    (root / "live" / f"{DAY}-acme-internal-sync" / f"{SYNC}.app.notes.md").unlink()   # the sync has no notes yet
    _lessons(root)
    old = json.loads(sheet_path.read_text(encoding="utf-8"))
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps(_rehearsal_patch(old, None)))
    assert res["done"] is True, res
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert _fact(sheet, "overview", "Time")["text"] == "Wednesday, 30 minutes"
    assert _fact(sheet, "overview", "Deal") is None
    assert _fact(sheet, "my_focus", "Opening")["text"] == "Lead with the plan"
    assert "planned" not in sheet and sheet["meeting_ref"]["end"].startswith(f"{DAY}T18:30")


def test_with_a_sync_and_a_rehearsal_a_keyless_fact_change_is_speech_only(prepared):
    root, sheet_path = prepared
    _lessons(root)
    old = json.loads(sheet_path.read_text(encoding="utf-8"))
    p = _rehearsal_patch(old, None)                       # planned_minutes 90 with no planned_from
    seen = {}

    def responder(s, u):
        seen["user"] = u
        return json.dumps(p)
    res, _ = _run(root, sheet_path, responder)
    assert res["done"] is True, res
    assert f"call {SYNC}" in seen["user"]                 # the model sees the real call's key to cite
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert _fact(sheet, "overview", "Time")["text"] == "Wednesday, 30 minutes"
    assert _fact(sheet, "overview", "Deal") is None
    assert _fact(sheet, "my_focus", "Opening")["text"] == "Lead with the plan"
    assert "planned" not in sheet and sheet["meeting_ref"]["end"].startswith(f"{DAY}T18:30")


def test_a_sync_keyed_fact_change_still_applies_next_to_a_rehearsal(prepared):
    root, sheet_path = prepared
    _lessons(root)
    old = json.loads(sheet_path.read_text(encoding="utf-8"))
    p = _rehearsal_patch(old, SYNC)
    res, _ = _run(root, sheet_path, lambda s, u: json.dumps(p))
    assert res["done"] is True, res
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert _fact(sheet, "overview", "Time")["text"] == "Mike Carter agreed to 8k"
    assert sheet["planned"]["minutes"] == 90


# ------------------------------------------------------------------ a model error is logged and counted (round 3)

def test_a_model_error_is_logged_and_stops_after_two_tries(prepared, tmp_path, monkeypatch):
    root, sheet_path = prepared
    state = tmp_path / "state" / "routes.json"
    state.parent.mkdir()
    monkeypatch.setenv("LT_AI_STATE", str(state))
    calls = []

    def boom(s, u):
        calls.append(1)
        raise RuntimeError("route down")
    for minute in ("15", "20"):
        res = _run(root, sheet_path, boom, now=f"{DAY}T17:{minute}:00")[0]
        assert res["done"] is False and res.get("error") and "cost_usd" in res
    res, _ = _run(root, sheet_path, boom, now=f"{DAY}T17:25:00")
    assert len(calls) == 2 and "twice" in res["skipped"]
    rows = [json.loads(x) for x in state.with_name("spend-ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 and all(r["job"] == "sheet-sameday" and r["error"] is True for r in rows)


def test_a_paid_request_that_then_fails_logs_its_cost(prepared, tmp_path, monkeypatch):
    root, sheet_path = prepared
    state = tmp_path / "state" / "routes.json"
    state.parent.mkdir()
    monkeypatch.setenv("LT_AI_STATE", str(state))

    def ask(self, system, user, max_tokens):
        self.tokens["input"] += 1000
        self.tokens["output"] += 200
        self.usd += 0.004
        raise RuntimeError("the model returned an empty answer")
    monkeypatch.setattr(B.Asker, "ask", ask)
    res, _ = _run(root, sheet_path, lambda s, u: "{}")
    assert res["done"] is False and res["cost_usd"] == 0.004
    row = json.loads(state.with_name("spend-ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["error"] is True and row["usd"] == 0.004 and row["input"] == 1000 and row["output"] == 200


# ------------------------------------------------------------------ criterion 4: honest sources and readiness

def test_a_false_could_not_read_claim_is_dropped_when_every_source_was_readable():
    blocks = [{"type": "project_context", "facts": [
        {"id": "f1", "label": "Files", "text": "The project files (SOW, Annex 1) could not be read: access denied",
         "status": "needs_check"},
        {"id": "f2", "label": "Access", "text": "Give Mike Carter access to the staging tasks", "status": "found"},
        {"id": "f3", "label": "Файли", "text": "Файли з джерел не вдалося прочитати: доступ заборонено", "status": "found"}]}]
    srcs = [{"id": "s1", "access": "ok"}, {"id": "s2", "access": "ok"}]
    assert B.drop_false_access_claims(blocks, srcs) == 2
    assert [f["id"] for f in blocks[0]["facts"]] == ["f2"]
    blocks[0]["facts"].append({"id": "f4", "text": "The SOW file could not be read", "status": "found"})
    assert B.drop_false_access_claims(blocks, srcs + [{"id": "s3", "access": "denied"}]) == 0
    assert B.drop_false_access_claims(blocks, srcs + [{"id": "s3", "access": "pending"}]) == 0   # not read yet: true
    assert B.false_access_claim("Документи не вдалось відкрити")
    assert B.false_access_claim("До файлів SOW відмовлено в доступі")


def _sheet_with_sources(used):
    rules = P.load_rules()
    s = P.new_sheet(rules, "client_sync", {"title": "Acme", "start": f"{DAY}T18:00:00+02:00"}, None, "en", "fake")
    s["goal"] = "x"
    s["sources"] = [{"id": "u1", "n": 1, "type": "file", "title": "Acme_SOW #1 to MSA.pdf", "access": "ok", "used": used},
                    {"id": "u2", "n": 2, "type": "file", "title": "Change Log Acme.xlsx", "access": "ok", "used": "full"},
                    {"id": "u3", "n": 3, "type": "file", "title": "notes.md", "access": "ok", "used": "not_used"}]
    for b in s["blocks"]:
        if b["type"] in ("agenda", "best_outcome"):
            b["facts"] = [{"id": f"f-{b['type']}", "text": "x", "source_ids": ["u2"], "status": "found", "origin": "model"}]
    return s, rules


def test_readiness_is_not_ready_while_a_key_source_was_not_opened():
    s, rules = _sheet_with_sources("not_used")
    r = R.evaluate(s, rules, DAY)
    assert r["state"] != "ready"
    gap = next(g for g in r["gaps"] if g["rule"] == "key_sources_opened")
    assert "SOW" in gap["text"] and gap["id"] == "gap-key_sources_opened-u1"
    assert not any("notes.md" in g["text"] for g in r["gaps"])          # not a key source
    s["readiness"] = {"dropped": ["gap-key_sources_opened-u1"]}
    assert R.evaluate(s, rules, DAY)["state"] == "ready"                 # the PM can drop it
    s2, _ = _sheet_with_sources("full")
    assert R.evaluate(s2, rules, DAY)["state"] == "ready"


# ------------------------------------------------------------------ criterion 3: stand-up My update

TODAY = dt.date(2026, 11, 12)


def _standup_project(tmp_path):
    root = tmp_path / "Orbit"
    live = root / "live"
    live.mkdir(parents=True)
    with (live / "commitments.jsonl").open("w", encoding="utf-8") as f:
        for i, (text, due) in enumerate((("Send Mike Carter the test accounts", "2026-11-03"),
                                         ("Review the invoice for Emily Parker", "2026-11-05"),
                                         ("Update the roadmap slide", "2026-11-07"),
                                         ("Review the release notes", "2026-11-12"))):
            f.write(json.dumps({"v": 1, "op": "add", "id": f"c{i}", "text": text, "owner": "me", "due": due,
                                "created": "2026-11-01T10:00:00+02:00"}) + "\n")
    _call(live, "2026-11-11-1400", "orbit-design-review", "# Notes\n- I finished the date filter\n")
    _call(live, "2026-11-11-1000", "orbit-stand-up", "# Notes\n- Mike Carter asked for the export\n")
    _call(live, "2026-11-11-1600", "rehearsal-orbit-demo", "# Notes\n- role play\n")
    _call(live, "2026-11-04-1000", "orbit-planning", "# Notes\n- older\n")
    return root


def _standup_req(root):
    return {"route": "fake", "today": TODAY.isoformat(), "preset": "standup", "language": "en", "mode": "quick",
            "blocks": ["header", "standup_since", "standup_today", "standup_blockers", "standup_waiting"],
            "meeting": {"title": "Orbit stand-up", "start": "2026-11-12T10:00:00+02:00"},
            "project": {"slug": "orbit", "root": str(root)}, "live": str(root / "live"),
            "use_project_folder": False, "folders": [], "sources": [],
            "base": str(root / "live" / "2026-11-12-orbit-stand-up" / "prep-2026-11-12-1000-orbit-stand-up")}


def test_standup_reads_yesterdays_calls_first(tmp_path):
    root = _standup_project(tmp_path)
    autos = SRC.auto_sources(_standup_req(root))
    calls = [a for a in autos if a["type"] == "prev_call"]
    paths = [Path(a["path"]).name for a in calls]
    assert paths[0] == "2026-11-11-1400-orbit-design-review.app.notes.md"      # yesterday, any meeting, first
    assert "2026-11-11-1000-orbit-stand-up.app.notes.md" in paths
    assert not any("rehearsal" in p for p in paths) and not any("2026-11-04" in p for p in paths[:2])
    assert any("yesterday" in " ".join(a["why"]).lower() for a in calls)
    assert autos.index(calls[0]) < next(i for i, a in enumerate(autos) if a["type"] == "tracker")


def test_standup_overdue_items_are_one_line(tmp_path):
    root = _standup_project(tmp_path)
    tr = TR.collect(_standup_req(root), TODAY)
    assert "3 overdue" in TR.text(tr, collapse_overdue=True)
    assert TR.text(tr, collapse_overdue=True).count("OVERDUE") == 1
    answer = {"blocks": {"standup_since": [{"text": "Finished the date filter", "source_ids": [], "status": "found"}],
                         "standup_today": [{"text": "Send Mike Carter the test accounts (overdue since 2026-11-03)",
                                            "source_ids": ["s-tracker"], "status": "found"},
                                           {"text": "Review the invoice for Emily Parker (overdue)", "source_ids": ["s-tracker"],
                                            "status": "found"},
                                           {"text": "Update the roadmap slide, overdue", "source_ids": ["s-tracker"],
                                            "status": "found"},
                                           {"text": "Demo the export to Mike Carter", "source_ids": [], "status": "found"}]}}
    for x in answer["blocks"]["standup_since"] + answer["blocks"]["standup_today"]:
        x["source_ids"] = x["source_ids"] or ["s-tracker"]
    seen = {}

    def responder(system, user):
        seen["prompt"] = system + user
        return json.dumps(answer)
    res = B.build(_standup_req(root), emit=lambda **k: None, responder=responder)
    assert res.get("done"), res
    assert "ONE line" in seen["prompt"] and "yesterday" in seen["prompt"].lower()
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    today = [f["text"] for b in sheet["blocks"] if b["type"] == "standup_today" for f in b["facts"]]
    assert len([t for t in today if "overdue" in t.lower()]) == 1
    assert any(t.startswith("3 overdue") for t in today) and "Demo the export to Mike Carter" in today, \
        json.dumps([b for b in sheet["blocks"] if b["type"] == "standup_today"]) + json.dumps(res.get("notes"))
    # the live window's fallback list keeps them as one line too
    assert sum(1 for x in sheet["tracker"]["on_me"] if x["state"] == "overdue") == 1


def test_fill_from_tracker_collapses_overdue():
    tr = {"on_me": [{"text": "A", "state": "overdue", "due_date": "2026-11-01"},
                    {"text": "B", "state": "overdue", "due_date": "2026-11-02"},
                    {"text": "C", "state": "today", "due_date": "2026-11-12"}], "waiting": []}
    facts = {"standup_today": []}
    SU.fill_from_tracker(facts, tr, "s-tracker", "en", "2026-11-12T09:00:00+02:00", {"standup_today"})
    texts = [f["text"] for f in facts["standup_today"]]
    assert texts[0].startswith("2 overdue") and "A" in texts[0] and "B" in texts[0] and texts[1].startswith("C")
