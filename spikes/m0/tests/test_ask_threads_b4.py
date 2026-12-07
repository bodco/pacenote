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
        return "## Meeting notes\n### TL;DR\nShort.\n### Action items\n- [10:45] Me: send the scope"
    sec = callnotes.make_meeting(md, "notes", "[10:40:00] Me (en): hello", "en", ask)
    assert "### Questions during the call" in sec and "Was Stripe in Phase 2?" in sec
    assert "Was Stripe in Phase 2?" not in seen[0], "no tokens spent on the threads"
    acts = callnotes.parse_meeting(callnotes.put_meeting("# N\n", sec))["actions"]
    assert [a["text"] for a in acts] == ["Me: send the scope"], "On me / action items untouched by threads"


def test_notion_page_has_the_questions_section():
    src = (APP / "spikes/m0/livetips_m0/wrapup_notion.py").read_text(encoding="utf-8")
    assert '"threads": "Questions during the call"' in src and '"threads": "Питання під час дзвінка"' in src
    assert '(T["threads"], "threads"' in src


def test_swift_reads_and_shows_the_section():
    mn = (APP / "app/Sources/LiveTipsCore/MeetingNotes.swift").read_text(encoding="utf-8")
    assert '"questions during the call": "threads"' in mn and "public var threads: [Item]" in mn
    page = (APP / "app/Sources/LiveTips/CallPage.swift").read_text(encoding="utf-8")
    assert "m.threads" in page and 'L("page.mn.threads")' in page
    for lang in ("en", "uk"):
        d = json.loads((APP / f"app/Resources/i18n/{lang}.json").read_text(encoding="utf-8"))
        assert d.get("page.mn.threads"), lang
