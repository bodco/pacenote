"""PB-116 (SX2): a file from Google Drive is read in full, or the prep screen says what was cut and why.

The owner's case: a Word file stored in Drive (a .docx, not a native Google Doc) was connected to an Expert prep and
almost every field came back "Not found". Uploaded files are downloaded by the app (Drive files.get alt=media after
"Confirm in Google", nothing written to Drive) to <project>/live/google/google-file-<id16>.<ext> and parsed here, on
this Mac. Fixtures are built in the test (stdlib zip + XML, one per type), with invented data only (Emily Parker,
Mike Carter, Lumenfield). No network.
"""
import json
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
    make_xlsx(_copy(tmp_path, "xlsx"))
    s, text = _check(SHEET_URL, _req(tmp_path))
    assert s["type"] == "gsheet" and s["access"] == "ok" and s["read"] == {"state": "full"}
    assert "[sheet Contacts]" in text and "[sheet Budget]" in text and "[sheet Notes (hidden)]" in text
    assert "Emily Parker\tVP Operations" in text
    assert "Total\t2400" in text and "SUM(" not in text          # a formula is its value
    assert "Kickoff\t2026-12-01" in text                          # a date cell is a date, not 46357
    assert "Mike Carter owns the pilot" in text                   # the hidden sheet is read too


def test_pptx_slide_text_and_notes(tmp_path):
    make_pptx(_copy(tmp_path, "pptx"))
    s, text = _check(SLIDES_URL, _req(tmp_path))
    assert s["type"] == "gslides" and s["access"] == "ok" and s["read"] == {"state": "full"}
    assert "Lumenfield pilot" in text and "Go live with 3 hospitals in January" in text
    assert "Speaker notes: Emily Parker asks about the budget" in text


def test_pdf_in_drive(tmp_path):
    make_pdf(_copy(tmp_path, "pdf"))
    s, text = _check(FILE_URL, _req(tmp_path))
    assert s["type"] == "drive_file" and s["access"] == "ok" and s["read"] == {"state": "full"}
    assert "Emily Parker" in text and "90 hours" in text


def test_csv_in_drive(tmp_path):
    _copy(tmp_path, "csv").write_text("name,role\nEmily Parker,VP Operations\n", encoding="utf-8")
    s, text = _check(DOC_URL, _req(tmp_path))
    assert s["access"] == "ok" and s["read"] == {"state": "full"} and "Emily Parker,VP Operations" in text


# ---------------------------------------------------------------- cut and not read

def test_xlsx_over_the_row_limit_says_how_much_was_read(tmp_path):
    p = _copy(tmp_path, "xlsx")
    make_xlsx(p, extra_rows=2003)
    r = RD.read(str(p))
    assert r["cut"] == {"unit": "rows", "read": 2000 + 4 + 1, "total": 2005 + 4 + 1}
    s, _ = _check(SHEET_URL, _req(tmp_path))
    assert s["access"] == "ok" and s["read"] == {"state": "cut", "unit": "rows", "read": 2005, "total": 2010}
    assert SRC.cut_line(s["read"]) == "only 2005 of 2010 rows were read (size limit)"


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
    img = _copy(tmp_path, "png")
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    s, _ = _check(FILE_URL, _req(tmp_path))
    assert s["access"] == "unsupported" and s["read"] == {"state": "none", "why": "image"}
    img.unlink()
    enc = _copy(tmp_path, "docx")
    enc.write_bytes(RD.OLE_MAGIC + b"\0" * 64)                     # a password-protected Word file
    s, _ = _check(DOC_URL, _req(tmp_path))
    assert s["read"] == {"state": "none", "why": "encrypted"}
    enc.unlink()
    xls = _copy(tmp_path, "xls")
    xls.write_bytes(RD.OLE_MAGIC + b"\0" * 64)
    s, _ = _check(SHEET_URL, _req(tmp_path))
    assert s["read"] == {"state": "none", "why": "old_format"} and ".xlsx" in s["access_reason"]
    xls.unlink()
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
    assert s1["reason"] == "only 2005 of 2010 rows were read (size limit)"
