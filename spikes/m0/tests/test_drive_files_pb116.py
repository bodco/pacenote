"""PB-116 (SX2): a file from Google Drive is read in full, or the prep screen says what was cut and why.

The owner's case: a Word file stored in Drive (a .docx, not a native Google Doc) was connected to an Expert prep and
almost every field came back "Not found". Uploaded files are downloaded by the app (Drive files.get alt=media after
"Confirm in Google"; only an old .xls goes through a temporary Google Sheets copy) to a temporary folder, parsed
here, on this Mac, and deleted: only the text copy <project>/live/google/google-file-<id16>.md stays (owner, 26.11). Fixtures are built in the test (stdlib
zip + XML, a compound file for .xls, one per type), with invented data only (Emily Parker, Mike Carter, Lumenfield).
No network.
"""
import json
import struct
import zipfile
import zlib
from pathlib import Path

from livetips_m0.sheet import build as B
from livetips_m0.sheet import readers as RD
from livetips_m0.sheet import schema as S
from livetips_m0.sheet import size as Z
from livetips_m0.sheet import sources as SRC

FID = "1PacenoteFixtureIdXYZ"
DOC_URL = f"https://docs.google.com/document/d/{FID}/edit?usp=drive_link&ouid=1&rtpof=true&sd=true"
SHEET_URL = f"https://docs.google.com/spreadsheets/d/{FID}/edit?usp=drive_link&rtpof=true"
SLIDES_URL = f"https://docs.google.com/presentation/d/{FID}/edit?usp=drive_link&rtpof=true"
FILE_URL = f"https://drive.google.com/file/d/{FID}/view?usp=drive_link"

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
SS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
REL = "http://schemas.openxmlformats.org/package/2006/relationships"


# ---------------------------------------------------------------- fixtures

def _p(text, style=None, num=None):
    ppr = ""
    if style or num is not None:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
              (f'<w:numPr><w:ilvl w:val="{num}"/><w:numId w:val="1"/></w:numPr>' if num is not None else "") + "</w:pPr>"
    return f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>"


def make_docx(path):
    """A company overview as a Word template makes it: the body sits in content controls (w:sdt), with a heading, a
    list, a table (one cell with a nested table) and only the contact name outside the controls."""
    nested = "<w:tbl><w:tr><w:tc>" + _p("Renewal") + "</w:tc><w:tc>" + _p("March 2027") + "</w:tc></w:tr></w:tbl>"
    table = ("<w:tbl>"
             "<w:tr><w:tc>" + _p("Name") + "</w:tc><w:tc>" + _p("Role") + "</w:tc></w:tr>"
             "<w:tr><w:tc>" + _p("Emily Parker") + "</w:tc><w:tc>" + _p("VP Operations") + "</w:tc></w:tr>"
             "<w:tr><w:tc>" + _p("Contract") + "</w:tc><w:tc>" + nested + "</w:tc></w:tr>"
             "</w:tbl>")
    sdt = ("<w:sdt><w:sdtPr><w:alias w:val=\"Overview\"/></w:sdtPr><w:sdtContent>"
           + _p("Company overview", "Heading1")
           + _p("Lumenfield sells lighting software to 40 hospitals.")
           + _p("Headcount 120", num=0) + _p("Offices in Denver and Austin", num=1)
           + table + "</w:sdtContent></w:sdt>")
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{_p("Mike Carter")}{sdt}<w:sectPr/></w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", doc)


def _sheet_xml(rows):
    out = []
    for i, row in enumerate(rows, 1):
        cells = "".join(cell.format(r=i) for cell in row)
        out.append(f'<row r="{i}">{cells}</row>')
    return f'<?xml version="1.0"?><worksheet {SS}><sheetData>{"".join(out)}</sheetData></worksheet>'


def make_xlsx(path, extra_rows=0):
    """Three sheets: Contacts (shared strings), Budget (a formula with its cached value, a date) and Notes (hidden).
    extra_rows adds that many rows to Contacts (for the size limit)."""
    shared = ["Name", "Role", "Emily Parker", "VP Operations", "Item", "Amount", "Total", "Kickoff", "Mike Carter owns the pilot"]
    sst = f'<?xml version="1.0"?><sst {SS}>' + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>"
    contacts = [['<c r="A{r}" t="s"><v>0</v></c>', '<c r="B{r}" t="s"><v>1</v></c>'],
                ['<c r="A{r}" t="s"><v>2</v></c>', '<c r="B{r}" t="s"><v>3</v></c>']]
    contacts += [[f'<c r="A{{r}}" t="inlineStr"><is><t>Row {k}</t></is></c>'] for k in range(extra_rows)]
    budget = [['<c r="A{r}" t="s"><v>4</v></c>', '<c r="B{r}" t="s"><v>5</v></c>'],
              ['<c r="A{r}"><v>1</v></c>', '<c r="B{r}"><v>1200</v></c>'],
              ['<c r="A{r}" t="s"><v>6</v></c>', '<c r="B{r}"><f>SUM(B2:B2)*2</f><v>2400</v></c>'],
              ['<c r="A{r}" t="s"><v>7</v></c>', '<c r="B{r}" s="1"><v>46357</v></c>']]
    notes = [['<c r="A{r}" t="s"><v>8</v></c>']]
    wb = (f'<?xml version="1.0"?><workbook {SS} {R}><sheets>'
          '<sheet name="Contacts" sheetId="1" r:id="rId1"/><sheet name="Budget" sheetId="2" r:id="rId2"/>'
          '<sheet name="Notes" sheetId="3" state="hidden" r:id="rId3"/></sheets></workbook>')
    rels = (f'<?xml version="1.0"?><Relationships xmlns="{REL}">'
            + "".join(f'<Relationship Id="rId{i}" Type="ws" Target="worksheets/sheet{i}.xml"/>' for i in (1, 2, 3))
            + "</Relationships>")
    styles = (f'<?xml version="1.0"?><styleSheet {SS}><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/>'
              '</cellXfs></styleSheet>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/styles.xml", styles)
        z.writestr("xl/worksheets/sheet1.xml", _sheet_xml(contacts))
        z.writestr("xl/worksheets/sheet2.xml", _sheet_xml(budget))
        z.writestr("xl/worksheets/sheet3.xml", _sheet_xml(notes))


def make_pptx(path):
    slide = (f'<?xml version="1.0"?><p:sld {P} {A}><p:cSld><p:spTree>'
             '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Lumenfield pilot</a:t></a:r></a:p></p:txBody></p:sp>'
             '<p:sp><p:nvSpPr><p:nvPr/></p:nvSpPr><p:txBody><a:p><a:r><a:t>Go live with 3 hospitals in January</a:t></a:r></a:p></p:txBody></p:sp>'
             '</p:spTree></p:cSld></p:sld>')
    notes = (f'<?xml version="1.0"?><p:notes {P} {A}><p:cSld><p:spTree>'
             '<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Emily Parker asks about the budget</a:t></a:r></a:p></p:txBody></p:sp>'
             '</p:spTree></p:cSld></p:notes>')
    rels = (f'<?xml version="1.0"?><Relationships xmlns="{REL}">'
            '<Relationship Id="rId1" Type="notesSlide" Target="../notesSlides/notesSlide1.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide)
        z.writestr("ppt/slides/_rels/slide1.xml.rels", rels)
        z.writestr("ppt/notesSlides/notesSlide1.xml", notes)


def make_pdf(path, encrypted=False):
    """One page, one Flate content stream: every reader on a Mac (pdftotext, PDFKit, the small one) gets its text."""
    content = zlib.compress(b"BT /F1 12 Tf 72 720 Td (Lumenfield budget is 90 hours, owner Emily Parker) Tj ET")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    trailer = b"/Encrypt 9 0 R " if encrypted else b""
    out += b"trailer\n<< /Size %d /Root 1 0 R %s>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, trailer, x)
    Path(path).write_bytes(bytes(out))


# ---------------------------------------------------------------- helpers

def _copy(root, ext):
    folder = root / "live" / "google"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"google-file-{FID[:16]}.{ext}"


def _confirm(root, ext, make):
    """What the app does after Confirm in Google: the download in a temporary folder, `sheet extract` into the text
    copy, the download deleted. Returns the copy; asserts that no original is left anywhere."""
    dl = root / "drive-downloads" / "one"
    dl.mkdir(parents=True, exist_ok=True)
    src = dl / f"google-file-{FID[:16]}.{ext}"
    make(src)
    out = _copy(root, "md")
    res = RD.extract(str(src), str(out))
    assert res["ok"] and out.exists()
    _no_original(root)
    return out


def _no_original(root):
    left = [p for p in root.rglob(f"google-file-{FID[:16]}.*") if p.suffix != ".md"]
    assert left == [], left


def _req(root, **g):
    return {"project": {"root": str(root)}, "google": dict({"connected": True}, **g)}


def _check(url, req):
    s = SRC.normalize([{"uri": url}])[0]
    texts = {}
    SRC.check(s, req, texts, "codex", Z.load_windows())
    return s, texts.get(s["id"], "")


# ---------------------------------------------------------------- one test per type (each fails on main)

def test_docx_behind_a_docs_link_is_read_in_full(tmp_path):
    # the owner's case: a .docx opened in Drive has a docs.google.com/document link; the Docs API refuses it, the PM
    # confirms it in Google and the app keeps the download. Before PB-116 the copy was ignored for a Docs link and the
    # reader skipped content controls, so only the name outside them came through.
    if hasattr(RD, "extract"):
        _confirm(tmp_path, "docx", make_docx)
    else:  # before PB-116 the app kept the download itself as the copy: fail on what is read, not on a missing name
        make_docx(_copy(tmp_path, "docx"))
    s, text = _check(DOC_URL, _req(tmp_path, status={FID: "not_native"}))
    assert s["type"] == "gdoc" and s["access"] == "ok" and s["read"] == {"state": "full"}
    for want in ("Mike Carter", "# Company overview", "Lumenfield sells lighting software to 40 hospitals.",
                 "- Headcount 120", "  - Offices in Denver and Austin", "| Emily Parker | VP Operations |",
                 "Renewal", "March 2027"):
        assert want in text, want


def test_docx_reader_reads_content_controls(tmp_path):
    # the reader alone: before PB-116 it gave only "Mike Carter", the one paragraph outside the content controls
    p = tmp_path / "Company overview.docx"
    make_docx(p)
    text = RD.read(str(p))["text"]
    assert "Lumenfield sells lighting software" in text and "| Emily Parker | VP Operations |" in text


def test_xlsx_every_sheet_by_name_formulas_as_values(tmp_path):
    _confirm(tmp_path, "xlsx", make_xlsx)
    s, text = _check(SHEET_URL, _req(tmp_path))
    # round 3 (owner 26.11): the hidden sheet is skipped, never read, and the count survives the text copy
    assert s["type"] == "gsheet" and s["access"] == "ok" and s["read"] == {"state": "full", "hidden": 1}, s
    assert "[sheet Contacts]" in text and "[sheet Budget]" in text and "Notes" not in text
    assert "Emily Parker\tVP Operations" in text
    assert "Total\t2400" in text and "SUM(" not in text          # a formula is its value
    assert "Kickoff\t2026-12-01" in text                          # a date cell is a date, not 46357
    assert "Mike Carter owns the pilot" not in text               # the hidden sheet is not read


def test_xlsx_hidden_sheets_skipped_on_this_mac_too(tmp_path):
    # round 3: the same rule for a local Excel file, everywhere
    p = tmp_path / "Plan.xlsx"
    make_xlsx(p)
    r = RD.read(str(p))
    assert r["hidden_skipped"] == 1 and "Mike Carter owns the pilot" not in r["text"]
    assert [x["name"] for x in r["sheets"]] == ["Contacts", "Budget"]
    s = SRC.normalize([{"path": str(p)}])[0]
    SRC.check(s, {}, {}, "codex", Z.load_windows())
    assert s["read"] == {"state": "full", "hidden": 1}


def test_google_sheet_copy_with_hidden_sheets_says_so(tmp_path):
    # round 3: a native Google Sheet (or an .xls converted by Google) skips hidden sheets; GoogleText.sheet writes the
    # count, and the read state carries it, also with a cut
    c = _copy(tmp_path, "md")
    c.write_text("# Budget\n\n## Plan\n| A |\n(1 of 3 rows included)\n\n(2 hidden sheets skipped)\n", encoding="utf-8")
    s, _ = _check(SHEET_URL, _req(tmp_path, copies={FID: str(c)}))
    assert s["read"] == {"state": "cut", "unit": "rows", "read": 1, "total": 3, "hidden": 2}, s
    # a deck or a note never says "hidden sheets"
    p = tmp_path / "notes.md"
    p.write_text("(2 hidden sheets skipped)", encoding="utf-8")
    s = SRC.normalize([{"path": str(p)}])[0]
    SRC.check(s, {}, {}, "codex", Z.load_windows())
    assert s["read"] == {"state": "full"}


def test_pptx_slide_text_and_notes(tmp_path):
    _confirm(tmp_path, "pptx", make_pptx)
    s, text = _check(SLIDES_URL, _req(tmp_path))
    assert s["type"] == "gslides" and s["access"] == "ok" and s["read"] == {"state": "full"}
    assert "Lumenfield pilot" in text and "Go live with 3 hospitals in January" in text
    assert "Speaker notes: Emily Parker asks about the budget" in text


def test_pdf_in_drive(tmp_path):
    _confirm(tmp_path, "pdf", make_pdf)
    s, text = _check(FILE_URL, _req(tmp_path))
    assert s["type"] == "drive_file" and s["access"] == "ok" and s["read"] == {"state": "full"}
    assert "Emily Parker" in text and "90 hours" in text


def test_csv_in_drive(tmp_path):
    _confirm(tmp_path, "csv", lambda p: p.write_text("name,role\nEmily Parker,VP Operations\n", encoding="utf-8"))
    s, text = _check(DOC_URL, _req(tmp_path))
    assert s["access"] == "ok" and s["read"] == {"state": "full"} and "Emily Parker,VP Operations" in text


# ---------------------------------------------------------------- cut and not read

def test_xlsx_over_the_row_limit_says_how_much_was_read(tmp_path):
    p = _copy(tmp_path, "xlsx")
    make_xlsx(p, extra_rows=2003)
    r = RD.read(str(p))
    # Contacts 2000 of 2005, Budget 4 of 4; the hidden Notes sheet is skipped (round 3)
    assert r["cut"] == {"unit": "rows", "read": 2000 + 4, "total": 2005 + 4}
    p.unlink()
    _confirm(tmp_path, "xlsx", lambda q: make_xlsx(q, extra_rows=2003))      # the cut survives the original's deletion
    s, _ = _check(SHEET_URL, _req(tmp_path))
    assert s["access"] == "ok" and s["read"] == {"state": "cut", "unit": "rows", "read": 2004, "total": 2009, "hidden": 1}
    assert SRC.cut_line(s["read"]) == "only 2004 of 2009 rows were read (size limit)"


def test_google_sheet_copy_with_rows_left_out_is_cut(tmp_path):
    # GoogleText.sheet (LiveTipsCore/GoogleCore.swift) writes "(N of M rows included)" under a sheet it cut
    copy = tmp_path / "google-sheet-x.md"
    copy.write_text("# Plan\n\n## Contacts\n| Emily Parker |\n(400 of 950 rows included)\n\n## Budget\n| 1 |\n", encoding="utf-8")
    s, _ = _check(SHEET_URL, _req(tmp_path, copies={FID: str(copy)}))
    assert s["read"] == {"state": "cut", "unit": "rows", "read": 400, "total": 950}
    copy.write_text("# Plan\n\n## A\n| 1 |\n(100 of 120 sheets included)\n", encoding="utf-8")
    s, _ = _check(SHEET_URL, _req(tmp_path, copies={FID: str(copy)}))
    assert s["read"] == {"state": "cut", "unit": "sheets", "read": 100, "total": 120}


def test_office_file_behind_a_docs_link_says_confirm_in_google(tmp_path):
    s, _ = _check(DOC_URL, _req(tmp_path, status={FID: "not_native"}))
    assert s["access"] == "denied" and s["fix_action"] == "confirm_google"
    assert s["read"] == {"state": "none", "why": "not_native"} and "uploaded file" in s["access_reason"]
    s, _ = _check(DOC_URL, _req(tmp_path, status={FID: "denied"}))
    assert s["read"] == {"state": "none", "why": "no_access"}


def test_unreadable_files_say_why(tmp_path):
    # a file that gives no text keeps a text copy with only its read state: it says why, never Confirm in Google again
    _confirm(tmp_path, "png", lambda p: p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20))
    s, _ = _check(FILE_URL, _req(tmp_path))
    assert s["access"] == "unsupported" and s["read"] == {"state": "none", "why": "image"}
    assert s.get("fix_action") != "confirm_google"
    _confirm(tmp_path, "docx", lambda p: p.write_bytes(RD.OLE_MAGIC + b"\0" * 64))   # a password-protected Word file
    s, _ = _check(DOC_URL, _req(tmp_path))
    assert s["read"] == {"state": "none", "why": "encrypted"}
    _copy(tmp_path, "md").unlink()
    ppt = _copy(tmp_path, "ppt")                                   # an original an earlier version kept
    ppt.write_bytes(RD.OLE_MAGIC + b"\0" * 64)
    s, _ = _check(SLIDES_URL, _req(tmp_path))
    assert s["read"] == {"state": "none", "why": "old_format"} and ".pptx" in s["access_reason"]
    _no_original(tmp_path)                                         # read through its text copy, then deleted
    _copy(tmp_path, "md").unlink()
    pdf = _copy(tmp_path, "pdf")
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\ntrailer\n<< /Encrypt 2 0 R >>\n%%EOF\n")
    assert RD.read(str(pdf))["why"] == "encrypted"


def test_a_local_file_says_the_same(tmp_path):
    # a file the PM added from this Mac goes through the same readers and says the same; a missing file keeps its
    # access line only (no read state)
    p = tmp_path / "notes.md"
    p.write_text("Emily Parker", encoding="utf-8")
    s = SRC.normalize([{"path": str(p)}])[0]
    SRC.check(s, {}, {}, "codex", Z.load_windows())
    assert s["access"] == "ok" and s["read"] == {"state": "full"}
    s = SRC.normalize([{"path": str(tmp_path / "gone.md")}])[0]
    SRC.check(s, {}, {}, "codex", Z.load_windows())
    assert s["access"] == "denied" and "read" not in s


# ---------------------------------------------------------------- the build reports the cut

def test_build_marks_a_cut_file_as_truncated(tmp_path):
    root = tmp_path / "Lumenfield"
    (root / "live").mkdir(parents=True)
    x = root / "plan.xlsx"
    make_xlsx(x, extra_rows=2003)
    req = {"preset": "sales_intro", "route": "fake", "language": "en", "blocks": ["header", "overview", "gaps"],
           "meeting": {"title": "Lumenfield intro", "start": "2026-11-27T16:00:00+02:00"},
           "participants": {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker"}]},
           "project": {"slug": "lumenfield", "root": str(root)}, "today": "2026-11-26",
           "sources": [{"id": "s1", "path": str(x)}],
           "base": str(root / "live" / "prep-2026-11-27-1600-lumenfield-intro"), "method": "bant"}
    answer = {"goal": "Pilot", "blocks": {"overview": [{"label": "Who", "text": "Emily Parker runs operations.",
                                                         "source_ids": ["s1"], "status": "found"}]}}
    res = B.build(req, emit=lambda **k: None, responder=lambda s, u: json.dumps(answer))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert S.validate(sheet) == []
    s1 = next(s for s in sheet["sources"] if s["id"] == "s1")
    assert s1["used"] == "truncated" and s1["read"]["state"] == "cut"
    assert s1["reason"] == "only 2004 of 2009 rows were read (size limit)" and s1["read"]["hidden"] == 1


# ---------------------------------------------------------------- review 1: Word table rows and cells in content controls

def _docx_body(path, body):
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}<w:sectPr/></w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)


def _sdt(inner):
    return "<w:sdt><w:sdtPr/><w:sdtContent>" + inner + "</w:sdtContent></w:sdt>"


def test_docx_table_row_inside_a_content_control(tmp_path):
    # a template's repeating row: w:tbl/w:sdt/w:sdtContent/w:tr (read before the first round, lost by it)
    p = tmp_path / "rows.docx"
    row = "<w:tr><w:tc>" + _p("Emily Parker") + "</w:tc><w:tc>" + _p("VP Operations") + "</w:tc></w:tr>"
    _docx_body(p, "<w:tbl><w:tr><w:tc>" + _p("Name") + "</w:tc><w:tc>" + _p("Role") + "</w:tc></w:tr>" + _sdt(row) + "</w:tbl>")
    text = RD.read(str(p))["text"]
    assert "| Name | Role |" in text and "| Emily Parker | VP Operations |" in text


def test_docx_table_cell_inside_a_content_control(tmp_path):
    # a field in a cell: w:tr/w:sdt/w:sdtContent/w:tc
    p = tmp_path / "cells.docx"
    _docx_body(p, "<w:tbl><w:tr><w:tc>" + _p("Owner") + "</w:tc>" + _sdt("<w:tc>" + _p("Mike Carter") + "</w:tc>")
               + "</w:tr></w:tbl>")
    assert "| Owner | Mike Carter |" in RD.read(str(p))["text"]


def test_docx_nested_table_is_read_once(tmp_path):
    p = tmp_path / "nested.docx"
    make_docx(p)
    assert RD.read(str(p))["text"].count("March 2027") == 1


# ---------------------------------------------------------------- review 1: the old Excel format (.xls)

def _rec(t, data=b""):
    return struct.pack("<HH", t, len(data)) + data


def _str16(s, length=2):
    """An XLUnicodeString (2-byte length) or ShortXLUnicodeString (1-byte length), 16-bit characters."""
    head = struct.pack("<H", len(s)) if length == 2 else bytes([len(s)])
    return head + b"\x01" + s.encode("utf-16-le")


def _cell(row, col, ixfe=0):
    return struct.pack("<HHH", row, col, ixfe)


def _bof(dt):
    return _rec(0x0809, struct.pack("<HHHHII", 0x0600, dt, 0, 0, 0, 0))


def _xf(fmt):
    return _rec(0x00E0, struct.pack("<HH", 0, fmt) + b"\0" * 16)


def _rk_int(n):
    return (n << 2) | 2


def _biff_workbook(extra_rows=0, encrypted=False):
    """Three sheets like the .xlsx fixture: Contacts (shared strings, one split over a CONTINUE record), Budget (RK,
    MULRK, a number formula, a string formula, a boolean, a date) and Notes (hidden, a LABEL)."""
    strings = ["Name", "Role", "Emily Parker", "VP Operations", "Item", "Amount", "Total", "Kickoff"]
    sst = struct.pack("<II", len(strings), len(strings))
    for s in strings[:-1]:
        sst += struct.pack("<H", len(s)) + b"\x00" + s.encode("latin-1")
    # the last string, "Kickoff": "Kick" in the SST record, "off" in a CONTINUE record with its own flag byte (16-bit)
    sst_rec = _rec(0x00FC, sst + struct.pack("<H", 7) + b"\x00" + b"Kick")
    cont_rec = _rec(0x003C, b"\x01" + "off".encode("utf-16-le"))
    lsst = lambda r, c, i: _rec(0x00FD, _cell(r, c) + struct.pack("<I", i))      # noqa: E731
    contacts = [lsst(0, 0, 0), lsst(0, 1, 1), lsst(1, 0, 2), lsst(1, 1, 3)]
    contacts += [_rec(0x0203, _cell(2 + k, 0) + struct.pack("<d", 1000 + k)) for k in range(extra_rows)]
    budget = [lsst(0, 0, 4), lsst(0, 1, 5),
              _rec(0x027E, _cell(1, 0) + struct.pack("<I", _rk_int(1))),
              _rec(0x00BD, struct.pack("<HH", 1, 1) + struct.pack("<HI", 0, _rk_int(1200))
                   + struct.pack("<HI", 0, _rk_int(7)) + struct.pack("<H", 2)),
              lsst(2, 0, 6),
              _rec(0x0006, _cell(2, 1) + struct.pack("<d", 2400.0) + b"\0" * 6 + b"\x02\x00\x00"),
              lsst(3, 0, 7),
              _rec(0x0203, _cell(3, 1, 1) + struct.pack("<d", 46357.0)),
              _rec(0x0204, _cell(4, 0) + _str16("Owner")),
              _rec(0x0006, _cell(4, 1) + b"\x00\x00\x00\x00\x00\x00\xff\xff" + b"\0" * 6 + b"\x02\x00\x00"),
              _rec(0x0207, _str16("Mike Carter")),
              _rec(0x0205, _cell(5, 0) + b"\x01\x00")]
    notes = [_rec(0x0204, _cell(0, 0) + _str16("Emily Parker signs on Friday"))]
    sheets = [("Contacts", 0, contacts), ("Budget", 0, budget), ("Notes", 1, notes)]
    head = [_bof(0x0005)] + ([_rec(0x002F, b"\x01\x00" + b"\0" * 52)] if encrypted else [])
    head += [_rec(0x0022, struct.pack("<H", 0)), _xf(0), _xf(14)]
    tail = [sst_rec, cont_rec, _rec(0x000A)]
    bound_len = sum(len(_rec(0x0085, b"\0" * 6 + _str16(n, 1))) for n, _, _ in sheets)
    pos = sum(len(r) for r in head) + bound_len + sum(len(r) for r in tail)
    bounds, bodies = [], []
    for name, hidden, recs in sheets:
        bounds.append(_rec(0x0085, struct.pack("<IBB", pos, hidden, 0) + _str16(name, 1)))
        body = _bof(0x0010) + b"".join(recs) + _rec(0x000A)
        bodies.append(body)
        pos += len(body)
    return b"".join(head + bounds + tail + bodies)


def _nsec(n, size):
    return max(1, -(-n // size))


def _cfb(stream, name="Workbook"):
    """A compound file (version 3, 512-byte sectors) with one stream; under 4096 bytes it goes to the mini stream.
    Sector 0 is the FAT, 1 the directory, 2 the mini FAT (when used), then the data."""
    END, FREE, FATSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD
    ssz, mini = 512, len(stream) < 4096
    fat = [FATSECT, END]
    if mini:
        nm = _nsec(len(stream), 64)
        minifat = [i + 1 for i in range(nm - 1)] + [END]
        fat.append(END)
        ms_first, ms_n = len(fat), _nsec(nm * 64, ssz)
        fat += [ms_first + i + 1 for i in range(ms_n - 1)] + [END]
        data = struct.pack("<128I", *(minifat + [FREE] * (128 - len(minifat)))) + stream.ljust(ms_n * ssz, b"\0")
        root_start, root_size, start = ms_first, nm * 64, 0
    else:
        first, n = len(fat), _nsec(len(stream), ssz)
        fat += [first + i + 1 for i in range(n - 1)] + [END]
        data = stream.ljust(n * ssz, b"\0")
        root_start, root_size, start = END, 0, first
    assert len(fat) <= 128

    def entry(nm, typ, child, st, size):
        e = (nm.encode("utf-16-le") + b"\0\0").ljust(64, b"\0") + struct.pack("<HBB", len(nm) * 2 + 2, typ, 1)
        return e + struct.pack("<III", FREE, FREE, child) + b"\0" * 36 + struct.pack("<IIi", st, size, 0)
    dirs = (entry("Root Entry", 5, 1, root_start, root_size) + entry(name, 2, FREE, start, len(stream))).ljust(ssz, b"\0")
    head = bytearray(512)
    head[0:8] = RD.OLE_MAGIC
    struct.pack_into("<HHHHH", head, 0x18, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIII", head, 0x2C, 1, 1, 0, 4096, 2 if mini else END, 1 if mini else 0, END, 0)
    struct.pack_into("<109I", head, 0x4C, *([0] + [FREE] * 108))
    return bytes(head) + struct.pack("<128I", *(fat + [FREE] * (128 - len(fat)))) + dirs + data


def make_xls(path, extra_rows=0, encrypted=False):
    Path(path).write_bytes(_cfb(_biff_workbook(extra_rows, encrypted)))


def test_xls_every_sheet_by_name_formulas_as_values(tmp_path):
    # round 3 (owner 26.11): this reader is for an .xls on this Mac; an .xls in Drive goes through a temporary Google
    # Sheets copy in the app (GoogleDriveTemp, CoreChecks). The hidden sheet is skipped and counted.
    p = tmp_path / "Budget.xls"
    make_xls(p)
    s = SRC.normalize([{"path": str(p)}])[0]
    texts = {}
    SRC.check(s, {}, texts, "codex", Z.load_windows())
    text = texts.get(s["id"], "")
    assert s["access"] == "ok" and s["read"] == {"state": "full", "hidden": 1}, s
    assert "[sheet Contacts]" in text and "[sheet Budget]" in text and "Notes" not in text
    assert "Emily Parker\tVP Operations" in text
    assert "1\t1200\t7" in text                                   # RK and MULRK numbers
    assert "Total\t2400" in text                                  # a formula is its last computed value
    assert "Kickoff\t2026-12-01" in text                          # split over a CONTINUE record; a date is a date
    assert "Owner\tMike Carter" in text                           # a string formula: its STRING record
    assert "TRUE" in text and "Emily Parker signs on Friday" not in text   # the hidden sheet is not read


def test_xls_in_regular_sectors_and_over_the_row_limit(tmp_path):
    p = tmp_path / "big.xls"
    make_xls(p, extra_rows=2003)                                  # over 4096 bytes: regular sectors, not the mini stream
    assert p.stat().st_size > 4096 + 1024
    r = RD.read(str(p))
    assert r["kind"] == "xls" and r["cut"] == {"unit": "rows", "read": 2000 + 6, "total": 2005 + 6}   # Notes is hidden
    assert r["hidden_skipped"] == 1
    assert "1000" in r["text"] and "Mike Carter" in r["text"]


def test_xls_with_a_password_or_too_old_says_why(tmp_path):
    p = tmp_path / "locked.xls"
    make_xls(p, encrypted=True)
    assert RD.read(str(p))["why"] == "encrypted"
    old = tmp_path / "excel95.xls"
    old.write_bytes(_cfb(_biff_workbook(), name="Book"))
    r = RD.read(str(old))
    assert r["why"] == "old_format" and ".xlsx" in r["error"]
    junk = tmp_path / "junk.xls"
    junk.write_bytes(b"not an excel file")
    assert RD.read(str(junk))["why"] == "damaged"


# ---------------------------------------------------------------- owner 26.11: no downloaded file stays on disk

def test_extract_after_a_parse_error_keeps_no_original(tmp_path):
    out = _confirm(tmp_path, "docx", lambda p: p.write_bytes(b"PK\x03\x04 broken"))
    s, _ = _check(DOC_URL, _req(tmp_path))
    assert s["access"] == "unsupported" and s["read"] == {"state": "none", "why": "damaged"}
    assert out.read_text(encoding="utf-8").startswith(RD.READ_HEAD)


def test_extract_cancelled_in_the_middle_keeps_no_original(tmp_path, monkeypatch):
    dl = tmp_path / "drive-downloads" / "one"
    dl.mkdir(parents=True)
    src = dl / f"google-file-{FID[:16]}.docx"
    make_docx(src)
    out = _copy(tmp_path, "md")

    def stop(_p):
        raise KeyboardInterrupt                                    # the app stops the sidecar in the middle
    monkeypatch.setattr(RD, "read", stop)
    try:
        RD.extract(str(src), str(out))
    except KeyboardInterrupt:
        pass
    _no_original(tmp_path)
    assert not out.exists() and not Path(str(out) + ".part").exists()


def test_extract_of_a_gone_download_keeps_the_good_copy(tmp_path):
    out = _confirm(tmp_path, "docx", make_docx)
    before = out.read_text(encoding="utf-8")
    res = RD.extract(str(tmp_path / "drive-downloads" / "one" / f"google-file-{FID[:16]}.docx"), str(out))
    assert res["ok"] is False and out.read_text(encoding="utf-8") == before


def test_extract_command_of_the_sidecar(tmp_path, capsys):
    from livetips_m0.sheet import __main__ as M
    dl = tmp_path / "drive-downloads" / "one"
    dl.mkdir(parents=True)
    src = dl / f"google-file-{FID[:16]}.xlsx"
    make_xlsx(src)
    out = _copy(tmp_path, "md")
    assert M.main(["extract", "--src", str(src), "--out", str(out)]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] and res["kind"] == "xlsx" and out.exists()
    _no_original(tmp_path)
    bad = dl / "google-file-other.pdf"
    bad.write_bytes(b"%PDF")
    assert M.main(["extract", "--src", str(bad), "--out", str(tmp_path / "x.txt")]) == 2   # only a .md copy
    assert not bad.exists()


def test_an_original_an_earlier_version_kept_becomes_text(tmp_path):
    # before the owner's rule the download stayed in live/google as it was: the next check keeps only its text
    make_xlsx(_copy(tmp_path, "xlsx"), extra_rows=2003)
    s, text = _check(SHEET_URL, _req(tmp_path))
    assert s["access"] == "ok" and s["copy"].endswith(".md") and "Emily Parker" in text
    assert s["read"] == {"state": "cut", "unit": "rows", "read": 2004, "total": 2009, "hidden": 1}
    _no_original(tmp_path)
    s, text = _check(SHEET_URL, _req(tmp_path))                   # and reads the same from the text copy next time
    assert s["read"]["state"] == "cut" and "Emily Parker" in text and RD.READ_HEAD not in text


def test_a_local_note_with_the_google_cut_words_is_full(tmp_path):
    # review 1: "(N of M rows included)" means a cut only in a Google Sheet copy
    p = tmp_path / "notes.md"
    p.write_text("Mike Carter wrote:\n(5 of 10 rows included)\n", encoding="utf-8")
    s = SRC.normalize([{"path": str(p)}])[0]
    SRC.check(s, {}, {}, "codex", Z.load_windows())
    assert s["read"] == {"state": "full"}


# ---------------------------------------------------------------- privacy text (review round 10)

def test_privacy_policy_names_the_xls_temporary_copy_and_drive_downloads():
    """The only write to Drive besides exports and recordings is the temporary .xls copy: the policy must say so."""
    root = Path(__file__).resolve().parents[3]
    en = (root / "PRIVACY.md").read_text(encoding="utf-8")
    uk = (root / "PRIVACY.uk.md").read_text(encoding="utf-8")
    assert "temporary Google Sheets copy" in en and "deletes that copy permanently" in en
    assert "Excel, CSV or PowerPoint" in en and "downloaded file is deleted right after reading" in en
    assert "тимчасову копію Google Sheets" in uk and "видаляє цю копію назавжди" in uk
    assert "Excel, CSV чи PowerPoint" in uk and "завантажений файл видаляється одразу після читання" in uk


# ---------------------------------------------------------------- review 10: Word text boxes (w:txbxContent)

MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def test_docx_text_box_is_read_once_on_its_own_line(tmp_path):
    # Word saves a text box twice: mc:Choice (DrawingML) and mc:Fallback (VML) hold the same w:txbxContent.
    # Before: both copies were read and glued to the anchor paragraph ("Company factsLumenfield ...Lumenfield ...").
    p = tmp_path / "box.docx"
    box = "<w:txbxContent>" + _p("Lumenfield serves 40 hospitals") + _p("Contact: Sarah Miller") + "</w:txbxContent>"
    run = ("<w:r><mc:AlternateContent><mc:Choice Requires=\"wps\"><w:drawing><wps:txbx>" + box +
           "</wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict><v:textbox>" + box +
           "</v:textbox></w:pict></mc:Fallback></mc:AlternateContent></w:r>")
    body = "<w:p><w:r><w:t>Company facts</w:t></w:r>" + run + "</w:p>" + _sdt(_p("Mike Carter"))
    doc = (f'<?xml version="1.0" encoding="UTF-8"?><w:document {W} {MC} '
           'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" xmlns:v="urn:schemas-microsoft-com:vml">'
           f'<w:body>{body}<w:sectPr/></w:body></w:document>')
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", doc)
    lines = RD.read(str(p))["text"].splitlines()
    assert lines == ["Company facts", "Lumenfield serves 40 hospitals", "Contact: Sarah Miller", "Mike Carter"]
