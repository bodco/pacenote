"""Ask threads, block B4 (spec research/spec-pacenote-ask-threads.md, owner 07.12): the call's threads go into its notes.

After the call, ## Meeting notes gets ### Questions during the call: every question the PM typed, with its time, the
final answer of the thread and its sources; a question the search could not answer says so. The code writes it from
<call>.app.threads.jsonl (no model, no tokens). The app (MeetingNotes.parse), the call page, Copy/Export and the
Notion page read the same section. "On me" is not touched (owner 07.12: it keeps coming from the meeting's results).
"""
import json
from pathlib import Path

from livetips_m0 import callnotes

APP = Path(__file__).resolve().parents[3]


def E(**o):
    return json.dumps(dict({"schema_version": 1, "engine": "app", "kind": "thread"}, **o), ensure_ascii=False)


EVENTS = [
    E(thread="q1", step="q1", event="status", status="searching", q="Was Stripe in Phase 2?", at="10:41:02"),
    E(thread="q1", step="q1", event="preliminary", preliminary=True, gist="No, Stripe was not in Phase 2", at="10:41:04"),
    E(thread="q1", step="q1", event="final", answered=True, short="Yes, Stripe subscriptions were in Phase 2",
      sources=[{"ref": "research/phase-2-scope.md", "quote": "in scope"}, {"ref": "https://docs.stripe.com/billing"}],
      changed={"was": "No, Stripe was not in Phase 2", "now": "Yes, Stripe subscriptions were in Phase 2"}, at="10:41:20"),
    E(thread="q1", step="q1", event="status", status="found", at="10:41:20"),
    E(thread="q1", step="s2", event="status", status="searching", q="and the price sync?", parent="q1", at="10:43:00"),
    E(thread="q1", step="s2", event="final", answered=True, short="Moved to Phase 3", at="10:43:15"),
    E(thread="q1", step="s2", event="status", status="found", at="10:43:15"),
    E(thread="q2", step="q2", event="status", status="searching", q="Budget left?", at="10:50:00"),
    E(thread="q2", step="q2", event="final", answered=False, short="", at="10:50:30"),
    E(thread="q2", step="q2", event="status", status="not_found", at="10:50:30"),
    E(thread="q3", step="q3", event="status", status="searching", q="the price?", at="10:55:00"),
    E(thread="q3", step="q3", event="clarify", options=["Phase 2 price", "Pilot price"], at="10:55:05"),
    E(thread="q3", step="q3", event="status", status="clarify", at="10:55:05"),
]


def call(tmp_path, events=EVENTS, app_copy=True):
    live = tmp_path / "proj" / "live"
    live.mkdir(parents=True)
    md = live / ("2026-12-07-1040-weekly.app.md" if app_copy else "2026-12-07-1040-weekly.md")
    md.write_text("[10:40:00] Me (en): hello\n", encoding="utf-8")
    th = live / "2026-12-07-1040-weekly.app.threads.jsonl"
    th.write_text("\n".join(events) + "\n", encoding="utf-8")
    return md


def test_threads_file_is_found_for_the_app_copy_and_the_plain_transcript(tmp_path):
    md = call(tmp_path)
    assert callnotes.threads_file(md).name == "2026-12-07-1040-weekly.app.threads.jsonl"
    md2 = call(tmp_path / "b", app_copy=False)
    assert callnotes.threads_file(md2).name == "2026-12-07-1040-weekly.app.threads.jsonl"
    named = md2.with_name("2026-12-07-1040-weekly.named.md")
    named.write_text("x", encoding="utf-8")
    assert callnotes.threads_file(named).name == "2026-12-07-1040-weekly.app.threads.jsonl"


def test_each_question_with_time_final_answer_and_sources(tmp_path):
    items = callnotes.thread_items(call(tmp_path), "en")
    assert items[0].startswith("[10:41:02] Was Stripe in Phase 2?")
    assert "Yes, Stripe subscriptions were in Phase 2" in items[0]
    assert "research/phase-2-scope.md" in items[0] and "https://docs.stripe.com/billing" in items[0]
    assert "No, Stripe was not" not in items[0], "the preliminary answer never goes into the notes"
    assert items[1].startswith("[10:43:00]") and "and the price sync?" in items[1] and "Moved to Phase 3" in items[1]


def test_unanswered_and_vague_questions_say_so_in_the_call_language(tmp_path):
    en = callnotes.thread_items(call(tmp_path), "en")
    assert any("Budget left?" in x and "not found in the sources" in x for x in en)
    assert any("the price?" in x and "needs a detail" in x and "Phase 2 price" in x for x in en)
    uk = callnotes.thread_items(call(tmp_path / "u"), "uk")
    assert any("Budget left?" in x and "не знайдено в джерелах" in x for x in uk)
    assert any("the price?" in x and "треба уточнити" in x for x in uk)


def test_a_thread_still_searching_at_the_end_is_marked_unfinished(tmp_path):
    ev = [E(thread="q9", step="q9", event="status", status="searching", q="Who owns billing?", at="11:00:00")]
    items = callnotes.thread_items(call(tmp_path, ev), "en")
    assert len(items) == 1 and "Who owns billing?" in items[0] and "no answer before the call ended" in items[0]


def test_no_threads_file_or_no_threads_gives_no_section(tmp_path):
    md = call(tmp_path, [])
    assert callnotes.thread_items(md, "en") == []
    sec = "## Meeting notes\n### TL;DR\nShort."
    assert callnotes.with_threads(sec, []) == sec
    lone = tmp_path / "lone.md"
    lone.write_text("x", encoding="utf-8")
    assert callnotes.thread_items(lone, "en") == []


def test_section_goes_into_meeting_notes_and_parse_reads_it(tmp_path):
    items = callnotes.thread_items(call(tmp_path), "en")
    sec = "## Meeting notes\n### TL;DR\nShort.\n### Open questions\n- [10:30] Who signs?\n### Unclear\n- [10:31] a noise"
    out = callnotes.with_threads(sec, items)
    assert "### Questions during the call" in out
    assert out.index("### Questions during the call") < out.index("### Unclear")
    notes = callnotes.put_meeting("# Notes\n\n## Details\nx\n", out)
    m = callnotes.parse_meeting(notes)
    assert len(m["threads"]) == 4
    assert m["threads"][0]["t"] == "10:41:02" and m["threads"][0]["text"].startswith("Was Stripe in Phase 2?")
    assert [x["text"] for x in m["open"]] == ["Who signs?"], "open questions stay as they were"
    # a second pass (notes made again) replaces the section, never doubles it
    again = callnotes.with_threads(out, items)
    assert again.count("### Questions during the call") == 1 and callnotes.parse_meeting(
        callnotes.put_meeting("# Notes\n", again))["threads"] == m["threads"]


def test_make_meeting_adds_the_threads_without_asking_the_model_about_them(tmp_path):
    md = call(tmp_path)
    seen = []

    def ask(system, user, n):
        seen.append(user)
        return ("## Meeting notes\n### TL;DR\nShort.\n### Action items\n- [10:45] **Me**: send the scope\n### Evidence\n"
                '- {"list": "action", "n": 1, "t": "10:45:00", "quote": "I will send the scope after the call", "side": "us"}')
    sec = callnotes.make_meeting(md, "notes", "[10:40:00] Me (en): hello\n[10:45:00] Me (en): I will send the scope after the call",
                                 "en", ask)
    assert "### Questions during the call" in sec and "Was Stripe in Phase 2?" in sec
    assert "Was Stripe in Phase 2?" not in seen[0], "no tokens spent on the threads"
    acts = callnotes.parse_meeting(callnotes.put_meeting("# N\n", sec))["actions"]
    assert [a["text"] for a in acts] == ["**Me**: send the scope"], "On me / action items untouched by threads"


def test_notion_page_has_the_questions_section():
    src = (APP / "spikes/m0/livetips_m0/wrapup_notion.py").read_text(encoding="utf-8")
    assert '"threads": "Questions during the call"' in src and '"threads": "Питання під час дзвінка"' in src
    assert '(T["threads"], "threads"' in src


def test_swift_reads_and_shows_the_section():
    mn = (APP / "app/Sources/LiveTipsCore/MeetingNotes.swift").read_text(encoding="utf-8")
    assert '"questions during the call": "threads"' in mn and "public var threads: [Item]" in mn
    # PB-329: the section moved into the shared CallNotesListBlocks, drawn by the owner's call page and the lead's
    blocks = (APP / "app/Sources/LiveTips/CallNotesBlocks.swift").read_text(encoding="utf-8")
    assert "m?.threads" in blocks and 'L("page.mn.threads")' in blocks
    assert blocks.count('= ["decisions", "tasks", "risks", "open", "threads"]') == 2, "threads shown by default"
    for f in ("CallPage.swift", "TeamTab.swift"):
        assert "CallNotesListBlocks(" in (APP / "app/Sources/LiveTips" / f).read_text(encoding="utf-8"), f
    for lang in ("en", "uk"):
        d = json.loads((APP / f"app/Resources/i18n/{lang}.json").read_text(encoding="utf-8"))
        assert d.get("page.mn.threads"), lang


# ---------------------------------------------------------------- PB-179 r5: B4 against the team fix rounds (r1-r4)

def test_a_search_that_broke_is_not_written_as_not_found(tmp_path):
    """r3/r4: the engine writes a final with answered=false and an error, then status failed; the notes must not
    read it as "the project has no answer"."""
    ev = [E(thread="q4", step="q4", event="status", status="searching", q="Who approved the budget?", at="11:00:00"),
          E(thread="q4", step="q4", event="preliminary", preliminary=True, gist="Mike did", at="11:00:02"),
          E(thread="q4", step="q4", event="final", answered=False, error="TimeoutError", at="11:00:30"),
          E(thread="q4", step="q4", event="status", status="failed", at="11:00:30"),
          E(thread="q5", step="q5", event="status", status="searching", q="Server copy?", at="11:01:00"),
          E(thread="q5", step="q5", event="final", answered=False, error="server_sources_unavailable", at="11:01:01"),
          E(thread="q5", step="q5", event="status", status="failed", at="11:01:01")]
    en = callnotes.thread_items(call(tmp_path, ev), "en")
    assert len(en) == 2
    for x in en:
        assert "search failed" in x and "not found" not in x, x
    assert "Mike did" not in en[0], "the unchecked preliminary answer never goes into the notes"
    uk = callnotes.thread_items(call(tmp_path / "u", ev), "uk")
    assert all("пошук не вдався" in x and "не знайдено" not in x for x in uk), uk


def test_the_spend_limit_is_written_as_the_limit_not_as_not_found(tmp_path):
    """r1: the limit before the search (on_thread) and in the middle of it (_thread_deep) is status limit, no final."""
    ev = [E(thread="q6", step="q6", event="status", status="searching", q="Pilot dates?", at="11:02:00"),
          E(thread="q6", step="q6", event="status", status="limit", at="11:02:00"),
          E(thread="q7", step="q7", event="status", status="searching", q="Contract owner?", at="11:03:00"),
          E(thread="q7", step="q7", event="status", status="limit", route="prep", model="m", at="11:03:20")]
    en = callnotes.thread_items(call(tmp_path, ev), "en")
    assert len(en) == 2 and all("spend limit" in x and "not found" not in x for x in en), en
    uk = callnotes.thread_items(call(tmp_path / "u", ev), "uk")
    assert all("ліміт витрат" in x for x in uk), uk


def _scoped_call(tmp_path, sources):
    """A project with two clients' folders (Acme is this call's client, Globex the other one) and a Meeting Sheet
    that keeps the scope, as the preparation writes it."""
    root = tmp_path / "proj"
    for d in ("clients/acme", "clients/globex"):
        (root / d).mkdir(parents=True)
    ev = [E(thread="q8", step="q8", event="status", status="searching", q="Rollout date?", at="11:05:00"),
          E(thread="q8", step="q8", event="final", answered=True, short="May 4", sources=sources, at="11:05:20")]
    md = call(tmp_path, ev)
    scope = {"client": "acme", "others": ["globex"], "root": str(root),
             "folders": {"acme": ["clients/acme"], "globex": ["clients/globex"]}, "why": "test"}
    # <project>/live/<base>.sheet.json, the preparation's sheet for the call (the window reads the .app.md copy)
    (md.parent / "2026-12-07-1040-weekly.sheet.json").write_text(
        json.dumps({"schema": "pacenote.sheet/1", "id": "s1", "client_scope": scope}), encoding="utf-8")
    return md, root


def test_sources_in_the_notes_hide_secrets_private_keys_and_hidden_files(tmp_path):
    """r3/r4: what the search may never read never shows as a source in the notes, Copy/Export or Notion either."""
    srcs = [{"ref": r} for r in ("research/key-decisions.md", "id_rsa", "deploy/server.pem", "certs/client.p12",
                                 "Secrets/notes.md", "SECRETS/plan.md", ".env", "docs/api_token.txt",
                                 "node_modules/x/readme.md", "https://example.com/rollout",
                                 "deploy/prod.pem:12", "keys/id_ed25519:3", "certs/web.key#L4")]
    md, _ = _scoped_call(tmp_path, srcs)
    line = callnotes.thread_items(md, "en")[0]
    assert "May 4" in line
    assert "research/key-decisions.md" in line and "https://example.com/rollout" in line
    for bad in ("id_rsa", "server.pem", "client.p12", "Secrets/", "SECRETS/", ".env", "api_token", "node_modules",
                "prod.pem", "id_ed25519", "web.key"):
        assert bad not in line, (bad, line)


def test_sources_hidden_without_a_sheet_and_by_the_projects_ignore_file(tmp_path):
    """No Meeting Sheet (no scope known): the name rules still hide a key; .livetipsignore hides what it names."""
    ev = [E(thread="q9", step="q9", event="status", status="searching", q="Launch plan?", at="11:06:00"),
          E(thread="q9", step="q9", event="final", answered=True, short="June 1",
            sources=[{"ref": "id_rsa"}, {"ref": "research/plan.md"}, {"ref": "private/x.md"}], at="11:06:20")]
    md = call(tmp_path, ev)
    (tmp_path / "proj" / ".livetipsignore").write_text("private/\n", encoding="utf-8")
    line = callnotes.thread_items(md, "en")[0]
    assert "research/plan.md" in line and "id_rsa" not in line and "private/x.md" not in line, line


def test_sources_in_the_notes_keep_the_client_boundary(tmp_path):
    """PB-70: another client's file never shows as a source in this call's notes (relative or absolute ref)."""
    other = tmp_path / "proj" / "clients" / "globex" / "x.md"
    md, _ = _scoped_call(tmp_path, [{"ref": "clients/acme/plan.md"}, {"ref": "clients/globex/plan.md"},
                                    {"ref": str(other)}])
    line = callnotes.thread_items(md, "en")[0]
    assert "clients/acme/plan.md" in line
    assert "globex" not in line, line


def test_an_answer_whose_sources_are_all_hidden_keeps_the_answer_without_a_sources_bracket(tmp_path):
    md, _ = _scoped_call(tmp_path, [{"ref": "id_rsa"}, {"ref": "clients/globex/plan.md"}])
    line = callnotes.thread_items(md, "en")[0]
    assert line.endswith("May 4") and "sources" not in line, line
