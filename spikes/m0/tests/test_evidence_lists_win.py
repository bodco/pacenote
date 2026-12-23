"""Windows parity B16: hidden calls, revoked documents, the forget of deleted calls and the sheet wizard's preview and
choices in the core (livetips_m0.evidence.lists and the ops of livetips_m0.evidence.app), the rules of the Mac's
EvidenceLists, EvidenceRequests, EvidencePrep and EvidenceService."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0.evidence import app as A  # noqa: E402
from livetips_m0.evidence import lists as L  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
IID = "0123456789abcdef"
IID2 = "fedcba9876543210"
PAGE = "1f2e3d4c" * 4         # Notion page ids (32 hex), made at run time so no literal id sits in the repo
PAGE2 = "aaaabbbb" * 4


# ---------------------------------------------------------------- pure rules

def test_hidden_calls_are_the_project_file_names_by_slug_or_folder(tmp_path):
    root = str(tmp_path / "nw")
    recs = [{"file": str(tmp_path / "nw" / "live" / "2026-12-01-1000-weekly.md"), "project": ""},
            {"file": str(tmp_path / "other" / "2026-12-02-1000-intro.md"), "project": "northwind"},
            {"file": str(tmp_path / "co" / "live" / "2026-12-03-1000-demo.md"), "project": "contoso"},
            {"file": str(tmp_path / "nw" / "live" / "2026-12-04-1000-x.md"), "hidden": False}]
    assert L.hidden_calls(recs, "northwind", root) == ["2026-12-01-1000-weekly.md", "2026-12-02-1000-intro.md"]


def test_google_and_notion_ids_from_links():
    assert L.google_id("https://docs.google.com/document/d/abc123/edit") == "abc123"
    assert L.google_id("https://drive.google.com/open?id=xyz") == "xyz"
    assert L.google_id("https://example.com/d/abc") is None
    assert L.notion_id(f"https://www.notion.so/team/Plan-{PAGE}") == PAGE
    assert L.notion_id("https://www.notion.so/short") is None


def test_revoked_joins_on_denied_and_leaves_on_ok():
    src = [{"uri": "https://docs.google.com/document/d/g1/edit", "access": "denied"},
           {"uri": f"https://www.notion.so/{PAGE}", "access": "not_found"},
           {"uri": "https://docs.google.com/document/d/g2/edit", "access": "ok"},
           {"path": "C:/x.md", "access": "denied"}]
    assert L.revoked(["g2", "keep"], src) == sorted(["g1", PAGE, "keep"])


def test_notion_revoked_follows_the_mirror():
    # lost and in this project joins; archived and not live joins; live and not lost leaves; a gone id stays
    out = L.notion_revoked([PAGE2, "gone" * 8, "g1"], lost={PAGE}, archived={"b" * 32}, live={PAGE, PAGE2})
    assert out == sorted([PAGE, "b" * 32, "gone" * 8, "g1"])
    assert L.notion_revoked([], lost={"c" * 32}, archived=set(), live=set()) == []   # lost elsewhere: not this project


def test_mirror_ids_by_name_or_header(tmp_path):
    d = tmp_path / "_notion"
    (d / "Meetings").mkdir(parents=True)
    (d / "_archived").mkdir()
    (d / ".hidden").mkdir()
    (d / "Meetings" / f"Weekly [{PAGE}].md").write_text("x", encoding="utf-8")
    (d / "_archived" / "Old.md").write_text(f"---\nnotion_id: {PAGE2}\n---\n", encoding="utf-8")
    (d / ".hidden" / f"x [{'d' * 32}].md").write_text("x", encoding="utf-8")
    assert L.mirror_ids(str(d)) == ({PAGE}, {PAGE2})
    assert L.mirror_lost({"lost": {PAGE.upper(): {}, "nope": {}}}) == {PAGE}


def test_requests_kept_until_applied_and_excludes_never_replayed():
    ex = {"id": "e1", "args": ["-m", "x", "exclude"]}
    fg = {"id": "f1", "args": ["-m", "x", "forget"]}
    ov = {"id": "o1", "args": ["-m", "x", "override"]}
    r = {"pending": [], "revoked": ["g1"]}
    for x in (ex, fg, ov, ov):
        r = L.add(r, x)
    assert [p["id"] for p in r["pending"]] == ["e1", "f1", "o1"]
    ids = L.applied_ids({"applied_requests": ["o1-revoked"]})
    assert ids == {"o1-revoked", "o1"}
    assert [p["id"] for p in L.to_resend(r, ids)] == ["f1"] and L.stale_excludes(r, ids)
    assert L.after_delete(r) == {"pending": [], "revoked": ["g1"]}
    assert L.forget_missing(["a", "b"], {"forgotten_calls": ["a"]}) == ["b"]
    assert L.resync(["a"], ["g"], ["a"], ["g", "h"]) == (None, ["g", "h"])


def test_wizard_choices_like_the_mac():
    srcs = [{"path": "C:/p/a.md", "checked": True}, {"path": "C:/p/b.md", "checked": False},
            {"type": "tracker", "checked": False}, {"uri": "https://www.linkedin.com/in/mike", "checked": False},
            {"type": "web", "uri": "https://example.com", "checked": False}]
    assert L.exclude_paths(srcs, ["C:/p/a.md", "C:/p/old.md", "https://linkedin.com/in/emily"]) == \
        ["C:/p/b.md", "C:/p/old.md", "https://example.com", "tracker"]
    assert L.toggled([IID], IID2, False) == [IID, IID2] and L.toggled([IID, IID2], IID, True) == [IID2]
    assert L.toggled([], "not-an-id", False) == []
    assert L.choices_request({"off": True, "unticked": [IID2, "bad", IID], "exclude_paths": ["a", " "]}) == \
        {"exclude_paths": ["a"], "exclude_items": [IID, IID2], "off": True}
    assert L.preview_request({"off": True, "unticked": [IID], "exclude_paths": ["a"]}) == {"exclude_paths": ["a"]}
    assert L.remembered(False, True, [IID], []) is None and L.remembered(True, False, [], []) is None
    assert L.remembered(True, True, [IID], ["a"]) == {"off": True, "unticked": [IID], "exclude_paths": ["a"]}
    assert L.series_key("  Weekly   Sync ") == "title:weekly sync" and L.series_key("x", "s1") == "event:s1"


def test_preview_lines():
    raw = {"ok": True, "readiness": "partial", "items": [{"item_id": IID, "reason": "Decided on Nov 3"},
                                                         {"item_id": "bad"}],
           "readiness_info": {"class": "partial", "classes": ["partial", "stale"], "done": 3, "total": 5,
                              "last_pass": "2026-11-20T14:10:00Z"}}
    p = L.parse_preview(raw)
    assert [i["item_id"] for i in p["items"]] == [IID]
    lines = L.wizard_lines(p, False, "en", UTC)
    assert [x["key"] for x in lines] == ["ev.src.partial", "ev.src.stale", "ev.wiz.items.one"]
    assert lines[1]["vars"]["when"] == "Nov 20, 14:10"
    assert L.when("2026-11-20T14:10:00Z", "uk", UTC) == "20 лист., 14:10"
    assert L.wizard_lines(p, True) == [{"key": "ev.wiz.off"}] and L.wizard_lines(None, False) == [{"key": "ev.wiz.checking"}]
    empty = L.parse_preview({"ok": True, "readiness_info": {"class": "empty"}})
    assert L.wizard_lines(empty, False) == [{"key": "ev.src.empty"}]
    assert L.parse_preview({"ok": False}) is None


# ---------------------------------------------------------------- the app's ops

def _support(tmp_path, cfg=None):
    sup = tmp_path / "sup"
    sup.mkdir()
    (tmp_path / "nw" / "live").mkdir(parents=True)
    (sup / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Northwind", "slug": "northwind", "root": str(tmp_path / "nw"), "evidence_uid": "u-nw"}]}),
        encoding="utf-8")
    if cfg is not None:
        (sup / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return sup


class Engine:
    """The engine CLI: answers by command; `refuse` makes the given commands busy, `crash` raises on them."""

    def __init__(self, status=None, refuse=(), crash=(), related=None):
        self.calls, self.status, self.refuse, self.crash, self.related = [], status or {"ok": True}, set(refuse), set(crash), related

    def __call__(self, args, env, on_line=lambda _: None, **_):
        cmd = args[2]
        self.calls.append(args)
        if cmd in self.crash:
            raise OSError("engine gone")
        if cmd in self.refuse:
            return {"ok": False, "status": "busy"}
        if cmd == "status":
            return dict(self.status)
        if cmd == "related":
            req = json.loads(Path(args[args.index("--request-json") + 1][1:]).read_text(encoding="utf-8"))
            self.seen = req
            return self.related or {"ok": False}
        return {"ok": True, "status": "done"}

    def cmds(self):
        return [a[2] for a in self.calls]

    def arg(self, cmd, flag, n=-1):
        a = [x for x in self.calls if x[2] == cmd][n]
        return json.loads(a[a.index(flag) + 1])


def _app(sup, engine):
    return A.App(sup, sup / "state" / "ai-state.json", run=engine, now=lambda: T0, alive=lambda _: True)


def _call(tmp_path, name="2026-12-01-1000-weekly.md"):
    f = tmp_path / "nw" / "live" / name
    f.write_text("transcript", encoding="utf-8")
    return str(f)


def test_hide_sends_the_full_hidden_list_and_show_again_sends_it_shorter(tmp_path):
    sup, e = _support(tmp_path), Engine()
    a, b = _call(tmp_path), _call(tmp_path, "2026-12-02-1000-intro.md")
    app = _app(sup, e)
    assert app.hide(a, True)["sent"] and app.hide(b, True)["sent"]
    assert e.arg("exclude", "--hidden-calls") == ["2026-12-01-1000-weekly.md", "2026-12-02-1000-intro.md"]
    app.hide(a, False)
    assert e.arg("exclude", "--hidden-calls") == ["2026-12-02-1000-intro.md"]
    assert "--revoked" not in e.calls[-1]
    assert [c["file"] for c in app.hidden_list()["calls"]] == [b]


def test_hide_with_the_flag_off_keeps_the_list_and_sends_nothing(tmp_path):
    sup, e = _support(tmp_path, {"features": {"evidence_store": False}}), Engine()
    out = _app(sup, e).hide(_call(tmp_path), True)
    assert out["ok"] and not out["sent"] and e.calls == []


def test_a_refused_exclude_stays_pending_and_resend_sends_a_fresh_one(tmp_path):
    sup = _support(tmp_path)
    (sup / "evidence").mkdir()
    (sup / "evidence" / "u-nw.sqlite").write_bytes(b"")
    a = _call(tmp_path)
    busy = Engine(refuse={"exclude"})
    out = _app(sup, busy).hide(a, True)
    assert out["ok"] and not out["sent"] and out["status"] == "busy"
    kept = json.loads(A.requests_path(sup, "u-nw").read_text())["pending"]
    assert len(kept) == 1 and kept[0]["args"][2] == "exclude"
    e = Engine(status={"ok": True, "applied_requests": []})
    _app(sup, e).resend()
    assert e.cmds() == ["status", "exclude"] and e.arg("exclude", "--hidden-calls") == ["2026-12-01-1000-weekly.md"]
    new_id = e.calls[-1][e.calls[-1].index("--request-id") + 1]
    assert [p["id"] for p in json.loads(A.requests_path(sup, "u-nw").read_text())["pending"]] == [new_id]
    done = Engine(status={"ok": True, "applied_requests": [new_id]})
    _app(sup, done).resend()
    assert done.cmds() == ["status"] and json.loads(A.requests_path(sup, "u-nw").read_text())["pending"] == []


def test_an_interrupted_exclude_was_kept_before_it_ran(tmp_path):
    sup = _support(tmp_path)
    with pytest.raises(OSError):
        _app(sup, Engine(crash={"exclude"})).hide(_call(tmp_path), True)
    assert len(json.loads(A.requests_path(sup, "u-nw").read_text())["pending"]) == 1
    assert json.loads(A.hidden_path(sup).read_text())["calls"]            # the hide itself is kept


def test_forget_keeps_the_ledger_and_sends_the_full_list_then_vacuum(tmp_path):
    sup, e = _support(tmp_path), Engine()
    app = _app(sup, e)
    app.forget(_call(tmp_path))
    out = app.forget(_call(tmp_path, "2026-12-02-1000-intro.app.md"))
    assert out["sent"] and out["calls"] == 2
    assert e.cmds() == ["forget", "vacuum", "forget", "vacuum"]
    assert e.arg("forget", "--calls") == ["2026-12-01-1000-weekly", "2026-12-02-1000-intro"]
    assert sum(1 for p in json.loads(A.requests_path(sup, "u-nw").read_text())["pending"] if p["args"][2] == "forget") == 1


def test_a_delete_while_memory_is_off_is_caught_up_at_the_next_start(tmp_path):
    sup = _support(tmp_path, {"features": {"evidence_store": False}})
    e = Engine()
    assert _app(sup, e).forget(_call(tmp_path))["status"] == "kept" and e.calls == []
    A.set_flag(sup, True)
    (sup / "evidence").mkdir()
    (sup / "evidence" / "u-nw.sqlite").write_bytes(b"")
    e2 = Engine(status={"ok": True, "forgotten_calls": []})
    _app(sup, e2).resend()
    assert e2.cmds() == ["status", "forget", "vacuum"] and e2.arg("forget", "--calls") == ["2026-12-01-1000-weekly"]
    e3 = Engine(status={"ok": True, "forgotten_calls": ["2026-12-01-1000-weekly"],
                        "applied_requests": [p["id"] for p in json.loads(A.requests_path(sup, "u-nw").read_text())["pending"]]})
    _app(sup, e3).resend()
    assert e3.cmds() == ["status"]


def test_a_refused_forget_goes_again_and_no_vacuum_runs(tmp_path):
    sup = _support(tmp_path)
    e = Engine(refuse={"forget"})
    out = _app(sup, e).forget(_call(tmp_path))
    assert not out["sent"] and e.cmds() == ["forget"]
    e2 = Engine(status={"ok": True})        # no store yet: the forget goes with the full list (a store holding only it)
    _app(sup, e2).resend()
    assert e2.cmds() == ["forget", "vacuum"]


def test_call_files_delete_hooks_the_forget_and_never_fails_on_it(tmp_path, monkeypatch):
    from livetips_m0 import call_files as CF
    seen = []
    monkeypatch.setattr(CF, "delete", lambda f: {"ok": True, "state": "deleted", "moved": 1, "register": 0})
    monkeypatch.setattr(A.App, "forget", lambda self, file: seen.append(file) or (_ for _ in ()).throw(OSError("x")))
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    assert CF.main(["delete", "--file", "C:/p/live/2026-12-01-1000-weekly.md"]) == 0
    assert seen == ["C:/p/live/2026-12-01-1000-weekly.md"]


def test_sheet_finished_updates_revoked_and_sends_only_on_a_change(tmp_path):
    sup, e = _support(tmp_path), Engine()
    sheet = tmp_path / "nw" / "live" / "prep.sheet.json"
    sheet.write_text(json.dumps({"sources": [{"uri": "https://docs.google.com/document/d/g1/edit", "access": "denied"}]}),
                     encoding="utf-8")
    app = _app(sup, e)
    assert app.sheet_finished(str(sheet), str(tmp_path / "nw"))["status"] == "changed"
    assert e.arg("exclude", "--revoked") == ["g1"] and "--hidden-calls" not in e.calls[-1]
    assert app.sheet_finished(str(sheet), str(tmp_path / "nw"))["status"] == "same" and len(e.calls) == 1


def test_mirror_finished_revokes_a_lost_page_of_the_project(tmp_path):
    sup, e = _support(tmp_path), Engine()
    nd = tmp_path / "nw" / "_notion"
    nd.mkdir()
    (nd / f"Plan [{PAGE}].md").write_text("x", encoding="utf-8")
    st = A.mirror_state_path(sup)
    st.parent.mkdir(parents=True)
    st.write_text(json.dumps({"lost": {PAGE: {"db": "tasks", "why": "403"}}}), encoding="utf-8")
    assert _app(sup, e).mirror_finished()["changed"] == ["northwind"]
    assert e.arg("exclude", "--revoked") == [PAGE]
    assert _app(sup, e).mirror_finished()["changed"] == []


def test_delete_of_the_store_keeps_the_revoked_list(tmp_path):
    sup, e = _support(tmp_path), Engine()
    A._write_json(A.requests_path(sup, "u-nw"), {"pending": [{"id": "x", "args": []}], "revoked": ["g1"]})
    assert _app(sup, e).delete("northwind")["ok"]
    assert json.loads(A.requests_path(sup, "u-nw").read_text()) == {"pending": [], "revoked": ["g1"]}


def test_a_pass_carries_the_lists(tmp_path):
    sup, e = _support(tmp_path), Engine()
    app = _app(sup, e)
    app.hide(_call(tmp_path), True)
    A._write_json(A.requests_path(sup, "u-nw"), {"pending": [], "revoked": ["g1"]})
    app.tick("index_now")
    assert e.arg("pass", "--hidden-calls") == ["2026-12-01-1000-weekly.md"] and e.arg("pass", "--revoked") == ["g1"]


def test_preview_runs_the_read_only_selection_with_the_unticked_files(tmp_path):
    sup = _support(tmp_path)
    e = Engine(related={"ok": True, "items": [{"item_id": IID, "reason": "Agreed on Nov 3"}],
                        "readiness_info": {"class": "ready", "classes": ["ready"]}})
    req = {"project": {"root": str(tmp_path / "nw"), "slug": "northwind"}, "title": "Weekly sync",
           "sources": [{"path": str(tmp_path / "nw" / "a.md")}]}
    out = _app(sup, e).preview(req, "en", {"off": False, "unticked": [IID], "exclude_paths": ["C:/p/b.md"]})
    assert out["preview"]["items"][0]["item_id"] == IID
    assert out["lines"] == [{"key": "ev.wiz.items.one", "vars": {"n": "1"}}]
    args = e.calls[-1]
    assert args[2] == "related" and "--preview" in args and "--json" in args
    assert e.seen["evidence"] == {"exclude_paths": ["C:/p/b.md"]} and e.seen["project"]["evidence_uid"] == "u-nw"
    assert not list((sup / "state").glob("evidence-preview-*"))          # the request file is gone again


def test_preview_off_or_outside_a_project_says_nothing(tmp_path):
    sup = _support(tmp_path, {"features": {"evidence_store": False}})
    assert _app(sup, Engine()).preview({"project": {"root": str(tmp_path / "nw")}})["on"] is False
    sup2 = tmp_path / "s2"
    sup2.mkdir()
    (sup2 / "projects.json").write_text('{"projects": []}', encoding="utf-8")
    out = _app(sup2, Engine()).preview({"project": {"root": str(tmp_path / "x")}})
    assert out["preview"] is None and out["status"] == "not a project"


def test_choices_are_remembered_per_series_and_go_into_the_build(tmp_path):
    sup, e = _support(tmp_path), Engine()
    app = _app(sup, e)
    assert app.remember("Weekly sync", "", True, [IID], ["C:/p/b.md"])["status"] == "saved"
    assert app.remember("weekly   SYNC", "", True, [IID], ["C:/p/b.md"])["status"] == "same"
    assert app.choices("Weekly sync")["choices"] == {"off": True, "unticked": [IID], "exclude_paths": ["C:/p/b.md"]}
    req = A.apply_prep({"project": {"root": str(tmp_path / "nw")}, "title": "Weekly Sync"}, sup)
    assert req["evidence"] == {"exclude_paths": ["C:/p/b.md"], "exclude_items": [IID], "off": True}
    assert app.remember("Weekly sync", "", False, [], [])["status"] == "saved"
    assert app.choices("Weekly sync")["choices"] == {}
