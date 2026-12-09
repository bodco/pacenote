"""PB-195: Call memory (the Search window) finds a finished call and its summary in a project folder and in its workspace.

The tester's calls sit in call folders (live/<date>-<slug>/ with <stem>.app.md and <stem>.app.notes.md). Folder scope
found nothing from the summary and the workspace scope answered with an empty card."""
import json
import shutil

from conftest import FIX
from livetips_m0 import memory
from livetips_m0.providers import FakeProvider

STEM = "2026-12-08-1000-outstaff-sync"


def _project(tmp_path, notes=True):
    """tmp/My workspace/Outstaff clients/live/<call folder>/ with the transcript and the summary (Mike and Emily only)."""
    ws = tmp_path / "My workspace"
    proj = ws / "Outstaff clients"
    call = proj / "live" / "2026-12-08-outstaff-sync"
    (call / ".work").mkdir(parents=True)
    md = call / (STEM + ".app.md")
    shutil.copy(FIX / "demo-call.md", md)
    if notes:
        (call / (STEM + ".app.notes.md")).write_text(
            "# Meeting notes\n\n### Decisions\n- Mike and Emily agreed on the quarterly invoice cadence.\n", encoding="utf-8")
    return ws, proj, md


def _passages(prompt):
    """The passages part of the model prompt, without the QUESTION line (the question words are always there)."""
    return prompt.split("\n\n", 1)[1]


def _call(folder, stem, line):
    """One call folder with a transcript of one line."""
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / (stem + ".app.md")
    md.write_text("# Live transcript: %s\n\n- Start: %s 09:00:00\n\n[09:00:01] Me (en): %s\n" % (stem[16:], stem[:10], line),
                  encoding="utf-8")
    return md


def _model(seen=None):
    def resp(model, user):
        if seen is not None:
            seen.append(user)
        return json.dumps({"answer": "Answer.", "quote": "add a CSV download to the report", "passage": 0, "found": True})
    return FakeProvider(resp)


def test_folder_scope_finds_the_transcript_of_a_call_folder(tmp_path):
    _, proj, md = _project(tmp_path)
    r = memory.ask(proj, "CSV download report", None, "fake", "en", _model())
    assert r["found"] and r["file"] == str(md) and r["t"] == "10:00:24" and r["date"] == "2026-12-08"


def test_folder_scope_finds_a_word_that_only_the_summary_has(tmp_path):
    _, proj, md = _project(tmp_path)
    seen = []
    r = memory.ask(proj, "quarterly invoice cadence", None, "fake", "en", _model(seen))
    assert seen and "Mike and Emily agreed" in _passages(seen[0])          # the summary reaches the model
    assert r["found"] and r["file"] == str(md)                             # and the card points at the call, not at the notes file


def test_workspace_scope_finds_the_call_of_a_project_inside_it(tmp_path):
    ws, _, md = _project(tmp_path)
    r = memory.ask(ws, "CSV download report", None, "fake", "en", _model())
    assert r["found"] and r["file"] == str(md) and r["t"] == "10:00:24" and r["title"] == "demo-call"


def test_workspace_scope_finds_a_summary_word(tmp_path):
    ws, _, md = _project(tmp_path)
    r = memory.ask(ws, "quarterly invoice cadence", None, "fake", "en", _model())
    assert r["found"] and r["file"] == str(md)


def test_an_index_hit_on_the_summary_opens_the_call_with_its_moment(tmp_path, monkeypatch):
    ws, proj, md = _project(tmp_path)
    notes = md.with_name(STEM + ".app.notes.md")
    hit = {"path": str(notes), "preview": "Mike and Emily agreed on the quarterly invoice cadence."}
    for root in (proj, ws):
        monkeypatch.setattr(memory, "index_snippets", lambda lt, r, q, k=8, timeout=25.0: [hit])
        r = memory.ask(root, "invoice cadence", ["py", "lt"], "fake", "en", _model())
        assert r["found"] and r["file"] == str(md) and r["title"] == "demo-call", root


def test_an_index_older_than_the_call_does_not_hide_the_new_call(tmp_path, monkeypatch):
    """Memory.swift always passes --lt; the index (no score floor) returns 8 hits of older calls and none of the new one."""
    _, proj, md = _project(tmp_path)
    old = proj / "live" / "2026-11-01-old"
    old.mkdir()
    for i in range(8):
        f = old / f"2026-11-0{i + 1}-1000-old{i}.md"
        f.write_text("# Live transcript: old\n\n[10:00:01] Me (en): budget talk %d.\n" % i, encoding="utf-8")
    hits = [{"path": str(old / f"2026-11-0{i + 1}-1000-old{i}.md"), "preview": "budget talk %d." % i} for i in range(8)]
    monkeypatch.setattr(memory, "index_snippets", lambda lt, r, q, k=8, timeout=25.0: hits)
    seen = []
    r = memory.ask(proj, "CSV download", ["py", "lt"], "fake", "en", _model(seen))
    assert "add a CSV download to the report" in _passages(seen[0])      # a transcript line of the new call, not the question
    assert r["found"]


def test_the_index_keeps_room_for_word_matches(tmp_path, monkeypatch):
    """The same case with the slot cap undone: the new call's line is pushed out, so the test above guards INDEX_SLOTS."""
    monkeypatch.setattr(memory, "INDEX_SLOTS", 8)
    _, proj, _ = _project(tmp_path)
    old = proj / "live" / "2026-11-01-old"
    old.mkdir()
    hits = []
    for i in range(8):
        f = old / f"2026-11-0{i + 1}-1000-old{i}.md"
        f.write_text("# Live transcript: old\n\n[10:00:01] Me (en): budget talk %d.\n" % i, encoding="utf-8")
        hits.append({"path": str(f), "preview": "budget talk %d." % i})
    monkeypatch.setattr(memory, "index_snippets", lambda lt, r, q, k=8, timeout=25.0: hits)
    ps = memory.gather(proj, "CSV download", ["py", "lt"])
    assert not any("CSV download" in p["text"] for p in ps)


def test_a_workspace_scan_skips_the_folders_the_index_skips(tmp_path):
    ws, _, _ = _project(tmp_path)
    for name in ("_archive", "Secrets", ".hidden", "Private notes"):
        d = ws / name / "live" / "2026-12-06-x"
        d.mkdir(parents=True)
        (d / "2026-12-06-0900-x.md").write_text("# Live transcript: x\n\n[09:00:01] Me (en): zebra pricing walk.\n", encoding="utf-8")
    (ws / ".livetipsignore").write_text("Private notes/\n", encoding="utf-8")
    assert memory.ask(ws, "zebra pricing", None, "fake", "en", _model())["found"] is False


def test_another_project_of_the_workspace_is_not_read_in_project_scope(tmp_path):
    ws, proj, md = _project(tmp_path)
    other = ws / "Other client" / "live" / "2026-12-07-other"
    other.mkdir(parents=True)
    (other / "2026-12-07-0900-other.app.md").write_text(
        "# Live transcript: other\n\n- Start: 2026-12-07 09:00:00\n\n[09:00:01] Me (en): zebra pricing walk.\n", encoding="utf-8")
    assert memory.ask(proj, "zebra pricing", None, "fake", "en", _model())["found"] is False
    assert memory.ask(ws, "zebra pricing", None, "fake", "en", _model())["found"] is True


# Blocker 1 of the review: the app passes Workspace.root (WorkspaceScanner.callFolder), which is the workspace folder, its
# "* General" folder or the folder a live/ link points to; the workspace's projects come as --also <project root>.

def _ws_with_project(tmp_path):
    ws, proj, md = _project(tmp_path)
    return ws, proj, md


def test_workspace_with_its_own_live_reads_its_calls_and_its_projects(tmp_path):
    ws, proj, md = _ws_with_project(tmp_path)
    own = _call(ws / "live" / "2026-12-07-all-hands", "2026-12-07-0900-all-hands", "zebra pricing walk.")
    assert memory.ask(ws, "zebra pricing", None, "fake", "en", _model(), also=[proj])["file"] == str(own)
    assert memory.ask(ws, "CSV download report", None, "fake", "en", _model(), also=[proj])["file"] == str(md)


def test_workspace_with_a_general_folder_reads_its_calls_and_the_sibling_projects(tmp_path):
    ws, proj, md = _ws_with_project(tmp_path)
    general = ws / "My workspace General"
    own = _call(general / "live" / "2026-12-07-all-hands", "2026-12-07-0900-all-hands", "zebra pricing walk.")
    assert memory.ask(general, "zebra pricing", None, "fake", "en", _model(), also=[proj])["file"] == str(own)
    assert memory.ask(general, "CSV download report", None, "fake", "en", _model(), also=[proj])["file"] == str(md)


def test_workspace_without_live_or_general_reads_its_projects(tmp_path):
    ws, proj, md = _ws_with_project(tmp_path)
    assert memory.ask(ws, "CSV download report", None, "fake", "en", _model(), also=[proj])["file"] == str(md)
    assert memory.ask(ws, "CSV download report", None, "fake", "en", _model())["file"] == str(md)   # the folder scan fallback


def test_the_projects_given_replace_the_folder_scan(tmp_path):
    """With --also the registry decides: a folder the registry left out (archived, excluded) is not read."""
    ws, proj, _ = _ws_with_project(tmp_path)
    _call(ws / "Old client" / "live" / "2026-12-01-old", "2026-12-01-0900-old", "zebra pricing walk.")
    assert memory.ask(ws, "zebra pricing", None, "fake", "en", _model(), also=[proj])["found"] is False


def test_the_command_line_takes_the_projects_as_the_app_passes_them(tmp_path, monkeypatch, capsys):
    ws, proj, md = _ws_with_project(tmp_path)
    general = ws / "My workspace General"
    general.mkdir()
    monkeypatch.setattr(memory, "ask_json", lambda system, user, model, max_tokens, provider=None:
                        ({"answer": "Answer.", "quote": "add a CSV download to the report", "passage": 0, "found": True}, 0.0))
    assert memory.main(["--root", str(general), "--q", "CSV download report", "--also", str(proj), "--lang", "en"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["found"] and out["file"] == str(md)


def test_two_summary_passages_of_one_call_both_reach_the_model(tmp_path):
    _, proj, md = _project(tmp_path)
    notes = md.with_name(STEM + ".app.notes.md")
    notes.write_text("# Meeting notes\n\n- zebra pricing first.\n" + "\n" * 10 + "- zebra pricing second.\n", encoding="utf-8")
    seen = []
    memory.ask(proj, "zebra pricing", None, "fake", "en", _model(seen))
    assert "first" in _passages(seen[0]) and "second" in _passages(seen[0])
