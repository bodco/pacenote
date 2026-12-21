"""W15 (parity C3): export of a past call, in the core (doc_export.py; DocMD of DocMarkdown.swift)."""
import zipfile

from livetips_m0 import doc_export as dx

K = "2026-12-04-1000-weekly-sync"
NOTES = "# Weekly sync\n\n## Summary\n\nMike and Emily agreed on the plan.\n\n## Decisions\n\n- Ship on **Friday**\n  - with *notes*\n\n## Action items\n\n- [ ] Mike: send the deck\n"


def call(tmp_path):
    f = tmp_path / "live" / "2026-12-04-weekly-sync"
    f.mkdir(parents=True)
    md = f / f"{K}.app.md"
    md.write_text("# Weekly sync\n\n[10:00:01] Mike: hello\n", encoding="utf-8")
    (f / f"{K}.app.notes.md").write_text(NOTES, encoding="utf-8")
    return md


def test_parse_reads_headings_lists_todos_and_inline_like_docmd():
    b = dx.parse("# T\n## Sec\n- a **b** *c* `d`\n  - inner\n- [x] done\n> q\n---\ntext")
    assert [x.kind for x in b] == ["h1", "h2", "bullet", "bullet", "todo", "quote", "rule", "para"]
    assert b[3].level == 1 and b[4].checked
    runs = b[2].runs
    assert [(r.text, r.bold, r.italic, r.code) for r in runs] == [("a ", False, False, False), ("b", True, False, False),
                                                                  (" ", False, False, False), ("c", False, True, False), (" ", False, False, False), ("d", False, False, True)]
    assert dx.inline("2*3 and snake_case")[0].text == "2*3 and snake_case"


def test_the_draft_has_the_title_the_time_and_the_chosen_sections(tmp_path):
    md = call(tmp_path)
    d = dx.draft(md)
    assert d["sections"] == ["Summary", "Decisions", "Action items"] and d["title"] == "Weekly sync"
    assert d["text"].startswith("# Weekly sync\n\n2026-12-04 10:00\n") and "## Decisions" in d["text"]
    d = dx.draft(md, include=["Summary"], with_transcript=True)
    assert "## Decisions" not in d["text"] and "## Transcript" in d["text"] and "Mike: hello" in d["text"]


def test_save_writes_markdown_and_a_word_file_with_real_styles(tmp_path):
    p = dx.save(NOTES, "md", tmp_path / "out", "Weekly: sync?")
    assert p.name == "Weekly- sync-.md" and p.read_text(encoding="utf-8") == NOTES
    p2 = dx.save(NOTES, "md", tmp_path / "out", "Weekly: sync?")
    assert p2.name == "Weekly- sync- (2).md"
    w = dx.save(NOTES, "docx", tmp_path / "out", "Weekly sync")
    with zipfile.ZipFile(w) as z:
        assert z.testzip() is None
        doc = z.read("word/document.xml").decode()
        assert '<w:pStyle w:val="Title"/>' in doc and '<w:pStyle w:val="Heading1"/>' in doc
        assert '<w:ilvl w:val="1"/>' in doc and "<w:b/>" in doc and "\u2610 " in doc
        assert set(z.namelist()) >= {"[Content_Types].xml", "word/styles.xml", "word/numbering.xml"}


def test_an_unknown_format_is_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        dx.save("x", "exe", tmp_path, "t")
