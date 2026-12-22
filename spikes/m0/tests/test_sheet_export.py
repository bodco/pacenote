"""Meeting Sheet export for the Windows client (parity C12): the Mac's SheetExport checks of CoreChecks
(sheetCore0100 > export, verbatim, round 2) on the same fixture, the Word file, and the Google Doc upload with Drive
faked."""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from livetips_m0 import doc_export, gcal, gdocs, gdrive, recording
from livetips_m0 import sheet_export as X

FIX = Path(__file__).parent / "fixtures" / "sheet" / "sales-intro-lumenfield.sheet.json"


def base():
    return json.loads(FIX.read_text(encoding="utf-8"))


def test_markdown_footnotes_inline_colleague_and_picked():
    s = base()
    md = X.markdown(s)
    assert md.startswith("# Meeting Sheet: Emily Parker") and "## About the company" in md
    assert "[^1]" in md and "[^1]: Lumenfield - About https://lumenfield.example/about" in md
    assert "(sources disagree)" in md and "(not found)" in md
    inline = X.markdown(s, "inline")
    assert "([1](https://lumenfield.example/about))" in inline and "[^" not in inline
    col = X.markdown(s, colleague=True)
    assert "## My focus" not in col and "## Red lines" not in col and "## Overview" in col
    assert [b["id"] for b in X.blocks(s, ["b-overview"])] == ["b-overview"]
    html = X.html(s)
    assert "<sup>1</sup>" in html and "<h2>Sources</h2>" in html
    assert chr(0x2014) not in html and chr(0x2014) not in md
    assert X.esc('<a & "b">') == "&lt;a &amp; &quot;b&quot;&gt;"


def test_replaced_values_gone_facts_and_verbatim():
    s = base()
    blk = next(b for b in s["blocks"] if b["facts"])
    old = dict(blk["facts"][0], id="f-old", text="OLD-VALUE-7731", superseded_by=blk["facts"][0]["id"])
    gone = dict(blk["facts"][0], id="f-gone", text="GONE-VALUE-7731", diff="gone")
    blk["facts"] += [old, gone]
    s["blocks"].append({"id": "b-verbatim-aa11", "type": "verbatim", "title": "Demo script", "visible": True, "order": 99,
                        "facts": [], "verbatim": {"status": "ok", "text": "## 2. Export\r\n\r\nExports run **every** night.\r\n"}})
    s["blocks"].append({"id": "b-verbatim-bb22", "type": "verbatim", "title": "Broken", "visible": True, "order": 100,
                        "facts": [], "verbatim": {"status": "failed", "error": "file not found: gone.md"}})
    md = X.markdown(s)
    assert "OLD-VALUE-7731" not in md and "GONE-VALUE-7731" not in md
    assert "## Demo script\n\n## 2. Export\r\n\r\nExports run **every** night.\r\n\n" in md
    assert "> Not copied: file not found: gone.md" in md and "## Broken\n\n- Not found" not in md
    h = X.html(s)
    assert "Exports run **every** night." in h and "Not copied: file not found: gone.md" in h


def test_word_file_has_numbered_sources_instead_of_footnotes(tmp_path):
    s = base()
    plain = X.plain_notes(X.markdown(s), "Sources")
    assert "[^" not in plain and " [1]" in plain and "## Sources" in plain and "\n1. Lumenfield - About" in plain
    out = tmp_path / "s.docx"
    doc_export.write_docx(X.render(s, "docx")["blocks"], out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert "Emily Parker" in xml and "Heading" in xml


def test_cli_writes_the_file_and_copy_gives_both(tmp_path):
    env_dir = Path(__file__).parents[1]
    out = tmp_path / "x.md"
    r = subprocess.run([sys.executable, "-m", "livetips_m0.sheet_export", "render", "--sheet", str(FIX), "--format", "md",
                        "--template", "colleague", "--out", str(out)], cwd=env_dir, capture_output=True, text=True)
    assert json.loads(r.stdout)["ok"] and "## Red lines" not in out.read_text(encoding="utf-8")
    assert b"\r\n" not in out.read_bytes().replace(b"\r\n\r\nExports", b"")
    r = subprocess.run([sys.executable, "-m", "livetips_m0.sheet_export", "render", "--sheet", str(FIX), "--format", "copy",
                        "--template", "pick", "--blocks", "b-overview"], cwd=env_dir, capture_output=True, text=True)
    o = json.loads(r.stdout)
    assert o["ok"] and o["text"].count("\n## ") == 1 and o["html"].startswith("<!DOCTYPE html>")


def test_google_doc_is_uploaded_with_conversion(tmp_path):
    docx = tmp_path / "s.docx"
    doc_export.write_docx(X.render(base(), "docx")["blocks"], docx)
    got = {}

    def http(method, url, headers, body):
        assert headers["Authorization"] == "Bearer at"
        got["url"], got["body"] = url, body
        return 200, {}, b'{"id": "d1"}'
    acc = [{"email": "mike@example.com", "refresh_token": "rt", "scopes": [gdrive.DRIVE_FILE]}]
    r = gdocs.export(tmp_path, docx, "Meeting Sheet: Emily/Parker", {"client_id": "c"}, acc, http=http,
                     post=lambda u, f: {"access_token": "at"})
    assert r == {"ok": True, "account": "mike@example.com", "link": "https://docs.google.com/document/d/d1/edit"}
    assert "uploadType=multipart" in got["url"]
    head = got["body"][:400].decode("latin-1")
    assert '"mimeType": "application/vnd.google-apps.document"' in head and "Emily-Parker" in head
    assert gdocs.export(tmp_path, docx, "t", {"client_id": "c"}, [], http=http)["error"] == "no_account"

    def expired(u, f):
        raise gcal.GoogleError(400, "invalid_grant")
    assert gdocs.export(tmp_path, docx, "t", {"client_id": "c"}, acc, http=http, post=expired)["error"] == "reconnect"
    assert recording.load(tmp_path)["drive"] == "manual"
