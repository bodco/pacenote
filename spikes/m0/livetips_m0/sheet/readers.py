"""0.10.0 (Meeting Sheet, phase 2): readers of local files, shared by every AI route (the packed ways get text, never
bytes; before 0.10.0 a PDF reached the packed ways as UTF-8 garbage).

read(path) -> {"text", "kind", "chars", "pages"?, "slides"?, "sheets"?, "error"?, "unsupported"?}
  pdf   pdftotext when installed, else PDFKit through JavaScript for Automation (osascript, macOS), else a small
        pure-Python reader for simple PDFs (Flate streams, Tj/TJ text), else unsupported with the reason.
  pptx  slide order from ppt/presentation.xml (sldIdLst and its relationships, as the app's PptxOrder), hidden
        slides skipped, the speaker notes kept. Slide n is the position in the show, not the file number.
  xls   the same as xlsx (the old format, BIFF8 in a compound file, stdlib only); Excel 95 and older: old_format.
  xlsx  every visible sheet by name (hidden ones skipped, hidden_skipped = N), as tab-separated rows (shared strings, inline strings, numbers,
        dates, the last computed value of a formula), stdlib only. More than max_rows rows: cut, and the result
        says how much (cut = {unit, read, total}).
  docx  paragraphs, headings, lists, tables (nested ones too), content controls and text boxes (word/document.xml), stdlib only;
        .doc/.rtf/.odt/.pages through textutil on a Mac.
  csv, md, txt, json, yaml, html (tags stripped): as text.
A file that gives no text says why: why = encrypted | old_format | image | no_text | damaged | unsupported (PB-116,
the prep screen shows it per source in the PM's language). Nothing here talks to the network.
"""
import html as _html
import os
import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path
from typing import Dict, List, Optional
from xml.etree import ElementTree as ET

TEXT_EXT = (".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".log", ".markdown", ".jsonl", ".ndjson")
HTML_EXT = (".html", ".htm")
TEXTUTIL_EXT = (".doc", ".rtf", ".odt", ".pages")
SUPPORTED = TEXT_EXT + HTML_EXT + TEXTUTIL_EXT + (".pdf", ".pptx", ".xlsx", ".xls", ".docx")

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
}


def kind_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return ext[1:] if ext else ""


def supported(path: str) -> bool:
    return path.lower().endswith(SUPPORTED)


def _done(text: str, kind: str, **extra) -> dict:
    text = text or ""
    out = {"text": text, "kind": kind, "chars": len(text)}
    out.update(extra)
    return out


def _fail(kind: str, reason: str, unsupported: bool = False, why: str = "") -> dict:
    out = {"text": "", "kind": kind, "chars": 0, "error": reason}
    if unsupported:
        out["unsupported"] = True
    if why:
        out["why"] = why
    return out


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".webp", ".svg")
OLD_OFFICE_EXT = (".ppt",)
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"      # an encrypted .docx/.xlsx/.pptx is an OLE container, not a zip


def _head(p: str, n: int = 8) -> bytes:
    try:
        with open(p, "rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


def read(path: str) -> dict:
    p = os.path.expanduser(path)
    k = kind_of(p)
    if not os.path.exists(p):
        return _fail(k, "file not found")
    if os.path.isdir(p):
        return _fail(k, "a folder, not a file", True)
    if not os.access(p, os.R_OK):
        return _fail(k, "no permission to read the file")
    try:
        low = p.lower()
        if low.endswith((".docx", ".xlsx", ".pptx")) and _head(p) == OLE_MAGIC:
            return _fail(k, "the file is protected with a password", True, "encrypted")
        if low.endswith(OLD_OFFICE_EXT):
            return _fail(k, f"the old .{k} format is not read: save it as .{k}x", True, "old_format")
        if low.endswith(".xls"):
            return read_xls(p)
        if low.endswith(IMAGE_EXT):
            return _fail(k, "an image: Pacenote reads no text from images", True, "image")
        if low.endswith(TEXT_EXT):
            text = Path(p).read_text(encoding="utf-8", errors="replace")
            if text.startswith(READ_HEAD) and COPY_NAME.match(os.path.basename(p)):
                return _from_copy(text)
            return _done(text, k)
        if low.endswith(HTML_EXT):
            return _done(html_text(Path(p).read_text(encoding="utf-8", errors="replace")), k)
        if low.endswith(".pdf"):
            return read_pdf(p)
        if low.endswith(".pptx"):
            return read_pptx(p)
        if low.endswith(".xlsx"):
            return read_xlsx(p)
        if low.endswith(".docx"):
            return read_docx(p)
        if low.endswith(TEXTUTIL_EXT):
            return read_textutil(p)
    except zipfile.BadZipFile:
        return _fail(k, "the file is damaged (not a valid Office file)", why="damaged")
    except PermissionError:
        return _fail(k, "no permission to read the file")
    except Exception as e:  # noqa: BLE001  one bad file never stops the others
        return _fail(k, f"cannot read: {type(e).__name__}", why="damaged")
    return _fail(k, f"{k or 'this'} files are not read (supported: pdf, pptx, xlsx, docx, csv, md, txt)", True,
                 "unsupported")


# ---------------------------------------------------------------- a Drive download: text only, the original deleted

READ_HEAD = "<!-- pacenote-read "
COPY_NAME = re.compile(r"^google-file-[A-Za-z0-9_-]{1,64}\.md$")
ORIGINAL_NAME = re.compile(r"^google-file-[A-Za-z0-9_-]{1,64}\.(?!md$)[A-Za-z0-9]{1,5}$")
_KEEP = ("kind", "cut", "why", "error", "unsupported", "pages", "hidden_skipped")


def _from_copy(text: str) -> dict:
    """The text copy of a Drive download: the first line keeps what the reader said of the original (kind, cut, why),
    so a file that was cut or not read still says so after the original is gone."""
    import json
    head, _, body = text.partition("\n")
    try:
        meta = json.loads(head[len(READ_HEAD):].rsplit("-->", 1)[0])
    except ValueError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    kind = meta.get("kind") or "md"
    if meta.get("error"):
        return _fail(kind, meta["error"], bool(meta.get("unsupported")), meta.get("why") or "")
    return _done(body, kind, **{k: meta[k] for k in ("cut", "pages", "hidden_skipped") if meta.get(k)})


def extract(src: str, out: str) -> dict:
    """PB-116 (owner, 26.11): a Drive file is downloaded only for this: the app writes it to a temporary folder (0700),
    this reads it and writes its text to `out` (<project>/live/google/google-file-<id16>.md, with the read state on
    the first line), and the original is deleted here in any case (read, error, interrupt); the app deletes its
    folder too. Only the text stays, never the original file."""
    import json
    tmp = out + ".part"
    if not os.path.isfile(src):
        # the download is gone (a sweep on quit, or another run migrated it first): a good copy is never replaced
        return {"ok": False, "error": "the downloaded file is gone"}
    try:
        r = read(src)
        meta = {k: r[k] for k in _KEEP if r.get(k)}
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(READ_HEAD + json.dumps(meta, ensure_ascii=False) + " -->\n" + (r.get("text") or ""))
        os.replace(tmp, out)
        return {"ok": True, "path": out, "kind": r.get("kind"), "chars": r.get("chars", 0),
                **{k: meta[k] for k in ("cut", "why") if k in meta}}
    finally:
        for f in (src, tmp):
            try:
                os.remove(f)
            except OSError:
                pass


def text_copy(path: str) -> str:
    """PB-116 (owner, 26.11): an original Drive download an earlier version kept in live/google (google-file-<id>.docx,
    .xlsx, .pdf ...) becomes its text copy (.md) and is deleted. Any other path is given back as it is."""
    p = os.path.expanduser(path)
    if not ORIGINAL_NAME.match(os.path.basename(p)) or not os.path.isfile(p):
        return path
    out = os.path.splitext(p)[0] + ".md"
    try:
        newer = os.path.getmtime(out) >= os.path.getmtime(p)
    except OSError:
        newer = False
    if newer:                                     # the text copy is already the newer one: only the original goes
        try:
            os.remove(p)
        except OSError:
            pass
        return out
    extract(p, out)
    return out


def html_text(t: str) -> str:
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = _html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


# ---------------------------------------------------------------- PDF

def read_pdf(p: str) -> dict:
    tool = shutil.which("pdftotext") or next((x for x in ("/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext")
                                              if os.path.exists(x)), None)
    if tool:
        try:
            r = subprocess.run([tool, "-layout", "-enc", "UTF-8", p, "-"], capture_output=True, timeout=120)
            if r.returncode == 0:
                text = r.stdout.decode("utf-8", "replace")
                pages = text.count("\f") + (1 if text and not text.endswith("\f") else 0)
                if text.strip():
                    return _done(_pages_marked(text.split("\f")), "pdf", pages=pages, reader="pdftotext")
        except (OSError, subprocess.SubprocessError):
            pass
    text = _pdfkit(p)
    if text is not None and text.strip():
        parts = text.split("\f")
        return _done(_pages_marked(parts), "pdf", pages=len(parts), reader="pdfkit")
    try:
        parts = pdf_pages_simple(Path(p).read_bytes())
    except Exception:  # noqa: BLE001
        parts = []
    if any(x.strip() for x in parts):
        return _done(_pages_marked(parts), "pdf", pages=len(parts), reader="simple")
    try:
        encrypted = b"/Encrypt" in Path(p).read_bytes()
    except OSError:
        encrypted = False
    if encrypted:
        return _fail("pdf", "the PDF is protected with a password", True, "encrypted")
    return _fail("pdf", "no text layer could be read (a scanned PDF, or no PDF reader on this Mac)", True, "no_text")


def _pages_marked(parts: List[str]) -> str:
    """Page marks let a fact point to its page (locator.page)."""
    out = []
    for i, t in enumerate(parts):
        if t.strip():
            out.append(f"[page {i + 1}]\n{t.strip()}")
    return "\n\n".join(out)


JXA = """ObjC.import('PDFKit');
function run(argv) {
  var d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (!d || d.isNil()) return '';
  var out = [];
  for (var i = 0; i < d.pageCount; i++) { var s = d.pageAtIndex(i).string; out.push(s && !s.isNil() ? s.js : ''); }
  return out.join('\\f');
}"""


def _pdfkit(p: str) -> Optional[str]:
    if not os.path.exists("/usr/bin/osascript"):
        return None
    try:
        r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", JXA, p], capture_output=True, timeout=120)
        return r.stdout.decode("utf-8", "replace").rstrip("\n") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)


def _pdf_string(s: bytes) -> str:
    out, i = bytearray(), 0
    esc = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}
    while i < len(s):
        c = s[i:i + 1]
        if c == b"\\" and i + 1 < len(s):
            n = s[i + 1:i + 2]
            if n in esc:
                out += esc[n]; i += 2; continue
            m = re.match(rb"[0-7]{1,3}", s[i + 1:i + 4])
            if m:
                out.append(int(m.group(0), 8) & 0xFF); i += 1 + len(m.group(0)); continue
            i += 2; continue
        out += c; i += 1
    b = bytes(out)
    if b.startswith(b"\xfe\xff"):
        return b[2:].decode("utf-16-be", "replace")
    return b.decode("latin-1")


def _content_text(data: bytes) -> str:
    """Text operators of one content stream: (..) Tj, [..] TJ, ' and \"; T* / Td / TD / ET start a new line."""
    out: List[str] = []
    for m in re.finditer(rb"\((?:\\.|[^\\)])*\)\s*(?:Tj|'|\")|\[(?:\\.|[^\]])*\]\s*TJ|T\*|ET|-?\d*\.?\d+\s+-?\d*\.?\d+\s+T[dD]", data, re.S):
        tok = m.group(0)
        if tok.endswith(b"TJ"):
            out.append("".join(_pdf_string(x[1:-1]) for x in re.findall(rb"\((?:\\.|[^\\)])*\)", tok)))
        elif tok.endswith((b"Tj", b"'", b'"')):
            out.append(_pdf_string(re.match(rb"\(((?:\\.|[^\\)])*)\)", tok).group(1)))
        else:
            out.append("\n")
    text = "".join(x if x == "\n" else x + "" for x in out)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def pdf_pages_simple(raw: bytes) -> List[str]:
    """A last resort without any PDF tool: the text of Flate or plain content streams, in file order, one entry per
    stream that has text operators. Good for simple generated PDFs; a scanned or CID-font PDF gives nothing."""
    pages = []
    for m in _STREAM.finditer(raw):
        data = m.group(1)
        head = raw[max(0, m.start() - 300):m.start()]
        if b"/FlateDecode" in head:
            try:
                data = zlib.decompress(data)
            except zlib.error:
                continue
        elif b"/Filter" in head:
            continue
        if b"Tj" in data or b"TJ" in data:
            t = _content_text(data)
            if t:
                pages.append(t)
    return pages


# ---------------------------------------------------------------- Office (zip + XML)

def _xml(z: zipfile.ZipFile, name: str) -> Optional[ET.Element]:
    try:
        return ET.fromstring(z.read(name))
    except KeyError:
        return None


def _rels(z: zipfile.ZipFile, name: str) -> Dict[str, str]:
    d, f = os.path.split(name)
    root = _xml(z, f"{d}/_rels/{f}.rels")
    out = {}
    if root is None:
        return out
    for r in root.findall("rel:Relationship", NS):
        tgt = r.get("Target", "")
        if not tgt.startswith("/"):
            tgt = os.path.normpath(os.path.join(d, tgt)).replace("\\", "/")
        else:
            tgt = tgt.lstrip("/")
        out[r.get("Id", "")] = tgt
    return out


def _texts(el: Optional[ET.Element], para_tag: str, text_tag: str) -> List[str]:
    if el is None:
        return []
    out = []
    for para in el.iter(para_tag):
        t = "".join(x.text or "" for x in para.iter(text_tag)).strip()
        if t:
            out.append(t)
    return out


def pptx_order(z: zipfile.ZipFile) -> List[str]:
    """The slide parts in show order: presentation.xml sldIdLst through its relationships (the app's PptxOrder).
    A deck without a readable list falls back to the file numbers."""
    pres = _xml(z, "ppt/presentation.xml")
    rels = _rels(z, "ppt/presentation.xml")
    order = []
    if pres is not None:
        lst = pres.find("p:sldIdLst", NS)
        for s in (lst if lst is not None else []):
            rid = s.get("{%s}id" % NS["r"])
            if rid in rels and rels[rid] in z.namelist():
                order.append(rels[rid])
    if not order:
        names = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        order = sorted(names, key=lambda n: int(re.findall(r"\d+", n)[-1]))
    return order


def read_pptx(p: str) -> dict:
    with zipfile.ZipFile(p) as z:
        slides, n = [], 0
        hidden = 0
        for part in pptx_order(z):
            root = _xml(z, part)
            if root is None:
                continue
            if root.get("show") in ("0", "false"):
                hidden += 1
                continue
            n += 1
            paras = _texts(root, "{%s}p" % NS["a"], "{%s}t" % NS["a"])
            title = ""
            for sp in root.iter("{%s}sp" % NS["p"]):
                ph = sp.find(".//p:nvPr/p:ph", NS)
                if ph is not None and ph.get("type") in ("title", "ctrTitle"):
                    title = " ".join(_texts(sp, "{%s}p" % NS["a"], "{%s}t" % NS["a"]))
                    break
            if not title and paras:
                title = paras[0]
            notes = ""
            for tgt in _rels(z, part).values():
                if "notesSlide" in tgt:
                    nroot = _xml(z, tgt)
                    body = []
                    if nroot is not None:
                        for sp in nroot.iter("{%s}sp" % NS["p"]):
                            ph = sp.find(".//p:nvPr/p:ph", NS)
                            if ph is not None and ph.get("type") == "body":
                                body += _texts(sp, "{%s}p" % NS["a"], "{%s}t" % NS["a"])
                    notes = "\n".join(body)
            body_text = "\n".join(x for x in paras if x != title)
            slides.append({"n": n, "title": title, "text": body_text, "notes": notes, "part": part})
    lines = []
    for s in slides:
        lines.append(f"[slide {s['n']}] {s['title']}\n{s['text']}".rstrip()
                     + (f"\nSpeaker notes: {s['notes']}" if s["notes"] else ""))
    return _done("\n\n".join(lines), "pptx", slides=slides, hidden_skipped=hidden)


def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "").group(0):
        n = n * 26 + (ord(ch) - 64)
    return max(0, n - 1)


DATE_FORMATS = set(range(14, 23)) | {45, 46, 47}      # the built-in date and time number formats of Excel


def _is_date_code(code: str) -> bool:
    """A custom number format that shows a date or a time (d, m, y, h, s outside quotes, no digit placeholders)."""
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code or "").lower()
    return bool(re.search(r"[dmyhs]", code)) and not re.search(r"[0#]", code.replace("0.", "").replace(".0", ""))


def _date_styles(z: zipfile.ZipFile) -> set:
    """The cell style indexes (s="n") whose number format is a date or a time."""
    st = _xml(z, "xl/styles.xml")
    if st is None:
        return set()
    custom = set()
    fmts = st.find("s:numFmts", NS)
    for f in (fmts if fmts is not None else []):
        if _is_date_code(f.get("formatCode", "")):
            custom.add(int(f.get("numFmtId", "0")))
    out = set()
    xfs = st.find("s:cellXfs", NS)
    for i, xf in enumerate(xfs if xfs is not None else []):
        n = int(xf.get("numFmtId", "0") or 0)
        if n in DATE_FORMATS or n in custom:
            out.add(i)
    return out


def _excel_date(v: str, base1904: bool = False) -> str:
    import datetime as _dt
    try:
        f = float(v)
    except ValueError:
        return v
    d = _dt.datetime(1904, 1, 1) if base1904 else _dt.datetime(1899, 12, 30)
    d = d + _dt.timedelta(days=f)
    if f < 1:                                   # a time of day only
        return d.strftime("%H:%M")
    return d.strftime("%Y-%m-%d") if abs(f - int(f)) < 1e-9 else d.strftime("%Y-%m-%d %H:%M")


def read_xlsx(p: str, max_rows: int = 2000) -> dict:
    """PB-116: every visible sheet by name, a formula as its last computed value, a date as a date; more than max_rows
    rows in a sheet: the first max_rows, and cut = {unit: rows, read, total}. A hidden sheet is skipped, never read
    (owner 26.11, the 0.10.0 rule), and counted in hidden_skipped."""
    with zipfile.ZipFile(p) as z:
        shared = []
        ss = _xml(z, "xl/sharedStrings.xml")
        if ss is not None:
            for si in ss.findall("s:si", NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["s"])))
        dates = _date_styles(z)
        wb = _xml(z, "xl/workbook.xml")
        rels = _rels(z, "xl/workbook.xml")
        sheets, hidden = [], 0
        if wb is not None:
            for sh in wb.iter("{%s}sheet" % NS["s"]):
                rid = sh.get("{%s}id" % NS["r"])
                if sh.get("state") in ("hidden", "veryHidden"):
                    hidden += 1
                    continue
                sheets.append((sh.get("name", ""), rels.get(rid, "")))
        out, info = [], []
        read_rows = total_rows = 0
        for name, part in sheets:
            root = _xml(z, part) if part else None
            if root is None:
                continue
            rows, n_rows = [], 0
            for row in root.iter("{%s}row" % NS["s"]):
                cells: Dict[int, str] = {}
                for c in row.findall("s:c", NS):
                    t = c.get("t")
                    v = c.find("s:v", NS)
                    if t == "s" and v is not None:
                        try:
                            val = shared[int(v.text)]
                        except (ValueError, IndexError, TypeError):
                            val = ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter("{%s}t" % NS["s"]))
                    elif t == "b":
                        val = "TRUE" if v is not None and v.text == "1" else "FALSE"
                    else:
                        val = v.text if v is not None and v.text else ""
                        if val and t in (None, "n") and c.get("s") and int(c.get("s")) in dates:
                            val = _excel_date(val)
                    cells[_col_index(c.get("r", ""))] = val.strip()
                if any(cells.values()):
                    n_rows += 1
                    if len(rows) < max_rows:
                        width = max(cells) + 1
                        rows.append("\t".join(cells.get(i, "") for i in range(width)))
            read_rows += len(rows)
            total_rows += n_rows
            info.append({"name": name, "rows": len(rows), "total_rows": n_rows})
            out.append(f"[sheet {name}]\n" + "\n".join(rows))
    extra = {"cut": {"unit": "rows", "read": read_rows, "total": total_rows}} if total_rows > read_rows else {}
    return _done("\n\n".join(out), "xlsx", sheets=info, hidden_skipped=hidden, **extra)


# ---------------------------------------------------------------- the old Excel format (.xls), stdlib only

class _Cfb:
    """A reader of the compound file (OLE2) that holds an .xls: the FAT, the directory and the mini stream."""
    END = 0xFFFFFFFE

    def __init__(self, raw: bytes):
        import struct
        if raw[:8] != OLE_MAGIC or len(raw) < 512:
            raise ValueError("not a compound file")
        self.raw, self.st = raw, struct
        u16 = lambda o: struct.unpack_from("<H", raw, o)[0]     # noqa: E731
        u32 = lambda o: struct.unpack_from("<I", raw, o)[0]     # noqa: E731
        self.ssz, self.mssz = 1 << u16(0x1E), 1 << u16(0x20)
        self.cutoff = u32(0x38)
        difat = [u32(0x4C + 4 * i) for i in range(109)]
        nxt, n_difat = u32(0x44), u32(0x48)
        per = self.ssz // 4
        for _ in range(n_difat):                                  # DIFAT sectors past the 109 in the header
            if nxt >= 0xFFFFFFFA:
                break
            vals = struct.unpack_from("<%dI" % per, raw, self._off(nxt))
            difat += list(vals[:-1])
            nxt = vals[-1]
        self.fat: List[int] = []
        for s in difat[:u32(0x2C)]:
            if s < 0xFFFFFFFA:
                self.fat += struct.unpack_from("<%dI" % per, raw, self._off(s))
        self.dirs = []
        d = self._chain_bytes(u32(0x30))
        for i in range(0, len(d) - 127, 128):
            nl = struct.unpack_from("<H", d, i + 64)[0]
            name = d[i:i + max(0, nl - 2)].decode("utf-16-le", "replace")
            self.dirs.append((name, d[i + 66], struct.unpack_from("<I", d, i + 116)[0],
                              struct.unpack_from("<I", d, i + 120)[0]))
        self.minifat: List[int] = []
        mf = self._chain_bytes(u32(0x3C)) if u32(0x40) else b""
        self.minifat = list(struct.unpack_from("<%dI" % (len(mf) // 4), mf)) if mf else []
        root = self.dirs[0] if self.dirs else ("", 5, self.END, 0)
        self.ministream = self._chain_bytes(root[2])[:root[3]]

    def _off(self, s: int) -> int:
        return (s + 1) * self.ssz

    def _chain(self, start: int, table: List[int]) -> List[int]:
        out, s = [], start
        while s < 0xFFFFFFFA and s < len(table) and len(out) <= len(table):
            out.append(s)
            s = table[s]
        return out

    def _chain_bytes(self, start: int) -> bytes:
        if start >= 0xFFFFFFFA:
            return b""
        return b"".join(self.raw[self._off(s):self._off(s) + self.ssz] for s in self._chain(start, self.fat))

    def stream(self, name: str) -> Optional[bytes]:
        for n, typ, start, size in self.dirs:
            if typ == 2 and n.lower() == name.lower():
                if size < self.cutoff:
                    secs = self._chain(start, self.minifat)
                    return b"".join(self.ministream[s * self.mssz:(s + 1) * self.mssz] for s in secs)[:size]
                return self._chain_bytes(start)[:size]
        return None


def _biff_records(data: bytes, pos: int):
    """(type, body, offset) of the BIFF records from pos until the substream's EOF."""
    import struct
    while pos + 4 <= len(data):
        t, n = struct.unpack_from("<HH", data, pos)
        yield t, data[pos + 4:pos + 4 + n], pos
        pos += 4 + n
        if t == 0x000A:                                           # EOF
            return


class _Chunks:
    """The SST record and its CONTINUE records: a string's characters may go on in the next record, which then
    starts with its own flag byte (8-bit or 16-bit characters)."""

    def __init__(self, parts: List[bytes]):
        self.parts, self.i, self.o = parts, 0, 0

    def _fit(self):
        while self.i < len(self.parts) and self.o >= len(self.parts[self.i]):
            self.i, self.o = self.i + 1, 0

    def take(self, n: int) -> bytes:
        out = b""
        while n > 0:
            self._fit()
            if self.i >= len(self.parts):
                raise ValueError("SST ends early")
            b = self.parts[self.i][self.o:self.o + n]
            out, self.o, n = out + b, self.o + len(b), n - len(b)
        return out

    def chars(self, cch: int, high: bool) -> str:
        out = []
        while cch > 0:
            if self.i < len(self.parts) and self.o >= len(self.parts[self.i]):
                self.i, self.o = self.i + 1, 0
                high = bool(self.take(1)[0] & 1)                  # a CONTINUE record: a fresh flag byte
            w = 2 if high else 1
            room = (len(self.parts[self.i]) - self.o) // w if self.i < len(self.parts) else 0
            k = min(cch, max(room, 1))
            b = self.take(k * w)
            out.append(b.decode("utf-16-le" if high else "latin-1", "replace"))
            cch -= k
        return "".join(out)


def _xl_string(b: bytes, o: int, len_bytes: int = 2) -> str:
    """An XLUnicodeString (2-byte length) or ShortXLUnicodeString (1-byte length) of BIFF8 at offset o."""
    import struct
    cch = struct.unpack_from("<H", b, o)[0] if len_bytes == 2 else b[o]
    flags = b[o + len_bytes]
    s = b[o + len_bytes + 1:]
    return s[:cch * 2].decode("utf-16-le", "replace") if flags & 1 else s[:cch].decode("latin-1", "replace")


def _rk(v: int) -> float:
    import struct
    if v & 2:
        n = float(struct.unpack("<i", struct.pack("<I", v))[0] >> 2)
    else:
        n = struct.unpack("<d", struct.pack("<Q", (v & 0xFFFFFFFC) << 32))[0]
    return n / 100 if v & 1 else n


def _num(f: float) -> str:
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else "%.15g" % f


def read_xls(p: str, max_rows: int = 2000) -> dict:
    """PB-116 (review 1): the old Excel format (BIFF8 in a compound file), the same way as .xlsx: every sheet by name
    (a hidden one skipped and counted, as in .xlsx), strings, numbers, booleans, a formula as its last computed value,
    dates as dates. A password-protected file says so; an Excel 95 or older file (BIFF5) is not read (old_format).
    Round 3 (owner 26.11): this reads .xls files on this Mac only; an .xls in Drive is read through a temporary Google
    Sheets copy (GoogleService.readConverted), never downloaded."""
    import struct
    cfb = _Cfb(Path(p).read_bytes())
    wb = cfb.stream("Workbook")
    if wb is None:
        if cfb.stream("Book") is not None:
            return _fail("xls", "an Excel 95 or older file is not read: save it as .xlsx", True, "old_format")
        return _fail("xls", "no workbook in the file", why="damaged")
    sheets, sst_parts, xf_fmt, custom_dates = [], [], [], set()
    hidden = 0
    base1904 = False
    last = None
    for t, b, _ in _biff_records(wb, 0):
        if t == 0x002F:                                           # FILEPASS
            return _fail("xls", "the file is protected with a password", True, "encrypted")
        if t == 0x0022 and len(b) >= 2:                           # DATEMODE
            base1904 = struct.unpack_from("<H", b)[0] == 1
        elif t == 0x0085 and len(b) >= 8:                         # BOUNDSHEET
            if b[5] == 0 and b[4] != 0:                           # a hidden worksheet: skipped, counted
                hidden += 1
            elif b[5] == 0:                                       # a worksheet (not a chart or a macro sheet)
                sheets.append((_xl_string(b, 6, 1), struct.unpack_from("<I", b)[0]))
        elif t == 0x00FC:                                         # SST
            sst_parts = [b]
        elif t == 0x003C and last == "sst":                       # CONTINUE of the SST
            sst_parts.append(b)
            continue
        elif t == 0x041E and len(b) >= 5:                         # FORMAT
            if _is_date_code(_xl_string(b, 2)):
                custom_dates.add(struct.unpack_from("<H", b)[0])
        elif t == 0x00E0 and len(b) >= 4:                         # XF
            xf_fmt.append(struct.unpack_from("<H", b, 2)[0])
        last = "sst" if t == 0x00FC else None
    shared: List[str] = []
    if sst_parts:
        ch = _Chunks(sst_parts)
        unique = struct.unpack_from("<I", sst_parts[0], 4)[0]
        ch.take(8)
        try:
            for _ in range(unique):
                cch = struct.unpack("<H", ch.take(2))[0]
                flags = ch.take(1)[0]
                runs = struct.unpack("<H", ch.take(2))[0] if flags & 8 else 0
                ext = struct.unpack("<I", ch.take(4))[0] if flags & 4 else 0
                shared.append(ch.chars(cch, bool(flags & 1)))
                ch.take(4 * runs + ext)
        except (ValueError, struct.error):
            pass                                                  # a short table: the strings read so far
    dates = {i for i, f in enumerate(xf_fmt) if f in DATE_FORMATS or f in custom_dates}

    def val(ixfe: int, f: float) -> str:
        return _excel_date(repr(f), base1904) if ixfe in dates else _num(f)

    out, info = [], []
    read_rows = total_rows = 0
    for name, pos in sheets:
        grid: Dict[int, Dict[int, str]] = {}
        pending = None                                            # a string formula: its value is the next STRING
        for t, b, _ in _biff_records(wb, pos):
            try:
                if t in (0x0203, 0x027E, 0x00FD, 0x0204, 0x0205, 0x0006, 0x00BD):
                    row, col = struct.unpack_from("<HH", b)
                cell = None
                if t == 0x0203:                                   # NUMBER
                    cell = val(struct.unpack_from("<H", b, 4)[0], struct.unpack_from("<d", b, 6)[0])
                elif t == 0x027E:                                 # RK
                    cell = val(struct.unpack_from("<H", b, 4)[0], _rk(struct.unpack_from("<I", b, 6)[0]))
                elif t == 0x00BD:                                 # MULRK
                    for k in range((len(b) - 6) // 6):
                        ixfe, rk = struct.unpack_from("<HI", b, 4 + 6 * k)
                        grid.setdefault(row, {})[col + k] = val(ixfe, _rk(rk))
                elif t == 0x00FD:                                 # LABELSST
                    i = struct.unpack_from("<I", b, 6)[0]
                    cell = shared[i] if i < len(shared) else ""
                elif t == 0x0204:                                 # LABEL
                    cell = _xl_string(b, 6)
                elif t == 0x0205:                                 # BOOLERR
                    cell = ("TRUE" if b[6] else "FALSE") if b[7] == 0 else "#ERROR"
                elif t == 0x0006:                                 # FORMULA: the last computed value
                    res = b[6:14]
                    if res[6:8] == b"\xff\xff":
                        kind = res[0]
                        if kind == 0:
                            pending = (row, col)
                        elif kind == 1:
                            cell = "TRUE" if res[2] else "FALSE"
                        elif kind == 2:
                            cell = "#ERROR"
                    else:
                        cell = val(struct.unpack_from("<H", b, 4)[0], struct.unpack("<d", res)[0])
                elif t == 0x0207 and pending:                     # STRING after a string formula
                    grid.setdefault(pending[0], {})[pending[1]] = _xl_string(b, 0).strip()
                    pending = None
                if cell is not None:
                    grid.setdefault(row, {})[col] = cell.strip()
            except (struct.error, IndexError):
                continue
        rows, n_rows = [], 0
        for r in sorted(grid):
            cells = grid[r]
            if any(cells.values()):
                n_rows += 1
                if len(rows) < max_rows:
                    rows.append("\t".join(cells.get(i, "") for i in range(max(cells) + 1)))
        read_rows += len(rows)
        total_rows += n_rows
        info.append({"name": name, "rows": len(rows), "total_rows": n_rows})
        out.append(f"[sheet {name}]\n" + "\n".join(rows))
    extra = {"cut": {"unit": "rows", "read": read_rows, "total": total_rows}} if total_rows > read_rows else {}
    return _done("\n\n".join(out), "xls", sheets=info, hidden_skipped=hidden, **extra)


_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _docx_text(el: ET.Element, boxes: Optional[List[ET.Element]] = None) -> str:
    """The text of a paragraph or a cell: runs, tabs and line breaks (deleted text, w:delText, is not read).
    PB-116 (review 10): a text box (w:txbxContent) is not glued to the paragraph that anchors it; it goes to boxes, to be
    read as its own blocks. Word stores a text box twice (mc:Choice and mc:Fallback), so mc:Fallback is skipped."""
    w = NS["w"]
    out: List[str] = []

    def walk(node: ET.Element) -> None:
        for x in node:
            if x.tag == "{%s}Fallback" % _MC:
                continue
            if x.tag == "{%s}txbxContent" % w:
                if boxes is not None:
                    boxes.append(x)
                continue
            if x.tag == "{%s}t" % w:
                out.append(x.text or "")
            elif x.tag == "{%s}tab" % w:
                out.append("\t")
            elif x.tag in ("{%s}br" % w, "{%s}cr" % w):
                out.append("\n")
            walk(x)

    walk(el)
    return "".join(out).strip()


_DOCX_WRAPPERS = ("customXml", "smartTag", "ins")


def _docx_children(parent: ET.Element, name: str) -> List[ET.Element]:
    """PB-116 (review 1): the rows of a table or the cells of a row, also when a template wraps them in a content
    control (w:sdt/w:sdtContent) or another wrapper. Only direct children, so a nested table is read once, by its cell."""
    w = NS["w"]
    out: List[ET.Element] = []
    for el in parent:
        if el.tag == "{%s}%s" % (w, name):
            out.append(el)
        elif el.tag == "{%s}sdt" % w:
            content = el.find("w:sdtContent", NS)
            if content is not None:
                out += _docx_children(content, name)
        elif el.tag in tuple("{%s}%s" % (w, x) for x in _DOCX_WRAPPERS):
            out += _docx_children(el, name)
    return out


def _docx_blocks(parent: ET.Element, lines: List[str]) -> None:
    """PB-116: paragraphs, tables and content controls (w:sdt) in document order, at any depth: a company template
    keeps most of its text inside content controls, which the first reader skipped."""
    w = NS["w"]
    for el in parent:
        if el.tag == "{%s}p" % w:
            boxes: List[ET.Element] = []
            t = _docx_text(el, boxes)
            if not t:
                for b in boxes:
                    _docx_blocks(b, lines)
                continue
            style = el.find("w:pPr/w:pStyle", NS)
            sv = (style.get("{%s}val" % w) if style is not None else "") or ""
            m = re.match(r"(?i)heading\s*(\d)", sv)
            if m:
                lines.append("#" * int(m.group(1)) + " " + t)
            elif re.match(r"(?i)title$", sv):
                lines.append("# " + t)
            elif el.find("w:pPr/w:numPr", NS) is not None or re.match(r"(?i)list", sv):
                lvl = el.find("w:pPr/w:numPr/w:ilvl", NS)
                depth = int(lvl.get("{%s}val" % w, "0")) if lvl is not None else 0
                lines.append("  " * depth + "- " + t)
            else:
                lines.append(t)
            for b in boxes:
                _docx_blocks(b, lines)
        elif el.tag == "{%s}tbl" % w:
            for tr in _docx_children(el, "tr"):
                cells = []
                for tc in _docx_children(tr, "tc"):
                    sub: List[str] = []
                    _docx_blocks(tc, sub)                 # a cell holds paragraphs, nested tables, content controls
                    cells.append(" ".join(x.strip() for x in sub if x.strip()).replace("|", "/"))
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
        elif el.tag == "{%s}sdt" % w:
            content = el.find("w:sdtContent", NS)
            if content is not None:
                _docx_blocks(content, lines)
        elif el.tag in ("{%s}customXml" % w, "{%s}smartTag" % w, "{%s}ins" % w):
            _docx_blocks(el, lines)


def read_docx(p: str) -> dict:
    with zipfile.ZipFile(p) as z:
        root = _xml(z, "word/document.xml")
    if root is None:
        return _fail("docx", "no document part", why="damaged")
    lines: List[str] = []
    body = root.find("w:body", NS)
    if body is not None:
        _docx_blocks(body, lines)
    return _done("\n".join(lines), "docx")


def read_textutil(p: str) -> dict:
    k = kind_of(p)
    if not os.path.exists("/usr/bin/textutil"):
        return _fail(k, f".{k} is read through textutil, which only a Mac has", True)
    r = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", p], capture_output=True, timeout=60)
    if r.returncode != 0:
        return _fail(k, "textutil could not convert the file")
    return _done(r.stdout.decode("utf-8", "replace"), k)
