"""Export of a past call (W15, parity C3; the Mac's ExportPanel in CallExport.swift and DocMD in DocMarkdown.swift):
the call's notes as Markdown, the sections to include, the text editable before it goes out, then a Markdown file or
a Word file with real heading styles and bullet lists. Edits change only the export, never the call notes.
Notion and Google Docs export wait for those integrations on Windows.

  python -m livetips_m0.doc_export draft --file <transcript> [--sections a,b] [--transcript]
  python -m livetips_m0.doc_export save  --format md|docx --out <dir> --title <t>    (stdin: the Markdown)
Prints one JSON line: draft {ok, title, sections: [names], text}; save {ok, path}.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import call_layout


# ---- reading Markdown (DocMD.inline, DocMD.parse)

@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


@dataclass
class Block:
    kind: str            # h1 h2 h3 h4 para bullet todo quote rule
    runs: list = field(default_factory=list)
    level: int = 0       # bullet indent 0..2
    checked: bool = False

    @property
    def plain(self) -> str:
        return "".join(r.text for r in self.runs)


def inline(s: str) -> list:
    out, buf = [], []
    bold = italic = False
    c = list(s)
    i = 0

    def flush():
        if buf:
            out.append(Run("".join(buf), bold=bold, italic=italic))
            buf.clear()

    def closes(m: str, start: int) -> bool:
        return "".join(c).find(m, start) >= 0

    while i < len(c):
        if c[i] == "`" and "`" in c[i + 1:]:
            end = c.index("`", i + 1)
            flush()
            out.append(Run("".join(c[i + 1:end]), code=True))
            i = end + 1
            continue
        if c[i] == "*" and i + 1 < len(c) and c[i + 1] == "*" and (bold or closes("**", i + 2)):
            flush()
            bold = not bold
            i += 2
            continue
        if c[i] == "*" and (italic or (i + 1 < len(c) and c[i + 1] not in (" ", "*") and closes("*", i + 1))):
            flush()
            italic = not italic
            i += 1
            continue
        if c[i] == "_" and ((italic and (i + 1 == len(c) or not c[i + 1].isalpha())) or
                            (not italic and (i == 0 or not c[i - 1].isalpha()) and i + 1 < len(c) and c[i + 1] != " " and closes("_", i + 1))):
            flush()
            italic = not italic
            i += 1
            continue
        buf.append(c[i])
        i += 1
    flush()
    return out or [Run("")]


_H = re.compile(r"^(#{1,6})\s+")
_TODO = re.compile(r"^[-*•]\s+\[( |x|X)\]\s+")
_BULLET = re.compile(r"^([-*•]|[0-9]{1,3}[.)])\s+")


def parse(md: str) -> list:
    out = []
    for raw in md.split("\n"):
        ws = re.match(r"^[ \t]*", raw).group(0)
        indent = sum(4 if ch == "\t" else 1 for ch in ws)
        line = raw.strip(" \t\r")
        if not line:
            continue
        if line in ("---", "***"):
            out.append(Block("rule"))
            continue
        m = _H.match(line)
        if m:
            n = len(m.group(1))
            out.append(Block({1: "h1", 2: "h2", 3: "h3"}.get(n, "h4"), inline(line[m.end():])))
            continue
        m = _TODO.match(line)
        if m:
            out.append(Block("todo", inline(line[m.end():]), checked=m.group(1).lower() == "x"))
            continue
        m = _BULLET.match(line)
        if m:
            out.append(Block("bullet", inline(line[m.end():]), level=min(indent // 2, 2)))
            continue
        if line.startswith("> "):
            out.append(Block("quote", inline(line[2:])))
            continue
        out.append(Block("para", inline(line)))
    return out


# ---- Word (.docx)

def _x(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _runs(rs) -> str:
    out = []
    for r in rs:
        pr = ("<w:b/>" if r.bold else "") + ("<w:i/>" if r.italic else "") + \
             ('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' if r.code else "")
        out.append("<w:r>" + (f"<w:rPr>{pr}</w:rPr>" if pr else "") + f'<w:t xml:space="preserve">{_x(r.text)}</w:t></w:r>')
    return "".join(out)


def document_xml(blocks) -> str:
    body = []

    def p(style, extra, runs):
        return "<w:p><w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + extra + "</w:pPr>" + runs + "</w:p>"
    for b in blocks:
        if b.kind in ("h1", "h2", "h3", "h4"):
            body.append(p({"h1": "Title", "h2": "Heading1", "h3": "Heading2", "h4": "Heading3"}[b.kind], "", _runs(b.runs)))
        elif b.kind == "bullet":
            body.append(p("ListParagraph", f'<w:numPr><w:ilvl w:val="{b.level}"/><w:numId w:val="1"/></w:numPr>', _runs(b.runs)))
        elif b.kind == "todo":
            body.append(p("ListParagraph", "", _runs([Run("☑ " if b.checked else "☐ ")] + b.runs)))
        elif b.kind == "quote":
            body.append(p("Quote", "", _runs(b.runs)))
        elif b.kind == "rule":
            body.append(p("", '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="BFBFBF"/></w:pBdr>', ""))
        else:
            body.append(p("", "", _runs(b.runs)))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(body) +
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
            'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>')


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
STYLES = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {W}>
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="200"/></w:pPr><w:rPr><w:b/><w:sz w:val="40"/><w:szCs w:val="40"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="320" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/><w:szCs w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="60"/><w:ind w:left="720"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:left="567"/></w:pPr><w:rPr><w:i/><w:color w:val="595959"/></w:rPr></w:style>
</w:styles>'''
_LV = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="{ch}"/><w:lvlJc w:val="left"/>'
              f'<w:pPr><w:ind w:left="{720 + 360 * i}" w:hanging="360"/></w:pPr></w:lvl>' for i, ch in enumerate("•◦▪"))
NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W}><w:abstractNum w:abstractNumId="0">'
             f'<w:multiLevelType w:val="hybridMultilevel"/>{_LV}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
SETTINGS = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {W}><w:compat><w:compatSetting w:name="compatibilityMode" '
            'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
      '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
      '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
      '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/></Types>')
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{_R}officeDocument" Target="word/document.xml"/></Relationships>')
DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_R}styles" Target="styles.xml"/><Relationship Id="rId2" Type="{_R}numbering" Target="numbering.xml"/>'
            f'<Relationship Id="rId3" Type="{_R}settings" Target="settings.xml"/></Relationships>')


def write_docx(blocks, path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in (("[Content_Types].xml", CT), ("_rels/.rels", RELS), ("word/_rels/document.xml.rels", DOC_RELS),
                           ("word/document.xml", document_xml(blocks)), ("word/styles.xml", STYLES),
                           ("word/numbering.xml", NUMBERING), ("word/settings.xml", SETTINGS)):
            z.writestr(name, text)


# ---- the draft

def title_of(transcript) -> str:
    try:
        for line in Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()[:20]:
            if line.startswith("# "):
                return line[2:].strip()
    except OSError:
        pass
    p = call_layout.parse(Path(transcript).name)
    return (p["slug"].replace("-", " ").capitalize() if p else Path(transcript).stem)


def notes_path(transcript) -> Path | None:
    p = call_layout.sidecar_of(transcript, ".notes.md")
    return p if p.exists() else None


def sections(notes: str) -> list:
    """[(heading, body)] of the notes' "## " sections; text before the first one is dropped (it is the title)."""
    out, cur, buf = [], None, []
    for line in notes.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(buf).strip()))
            cur, buf = line[3:].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf).strip()))
    return out


def when_line(transcript) -> str:
    p = call_layout.parse(Path(transcript).name)
    if not p:
        return ""
    k = p["key"]
    try:
        d = _dt.datetime.strptime(k[:15], "%Y-%m-%d-%H%M")
        return d.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return p["date"]


def draft(transcript, include=None, with_transcript: bool = False, transcript_label: str = "Transcript") -> dict:
    t = Path(transcript)
    title = title_of(t)
    np = notes_path(t)
    secs = sections(np.read_text(encoding="utf-8", errors="replace")) if np else []
    names = [h for h, _ in secs]
    chosen = set(names if include is None else include)
    md = f"# {title}\n"
    w = when_line(t)
    if w:
        md += f"\n{w}\n"
    for h, body in secs:
        if h in chosen and body:
            md += f"\n## {h}\n\n{body}\n"
    if with_transcript:
        try:
            md += f"\n## {transcript_label}\n\n" + t.read_text(encoding="utf-8", errors="replace") + "\n"
        except OSError:
            pass
    return {"title": title, "sections": names, "text": md, "notes": bool(np)}


def safe_name(title: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", title).strip(" .") or "Call"
    return s[:80]


def save(text: str, fmt: str, out_dir, title: str, path=None) -> Path:
    """Writes the export: to `path` (the place the Save dialog gave; it asked about overwriting), else into `out_dir`
    under the title's name with " (2)" and on when the name is taken."""
    if fmt not in ("md", "docx"):
        raise ValueError("unknown format")
    if path:
        p = Path(path)
        if p.suffix.lower() != "." + fmt:
            p = p.with_name(p.name + "." + fmt)
        if fmt == "md":
            p.write_text(text, encoding="utf-8")
        else:
            write_docx(parse(text), p)
        return p
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = safe_name(title)
    p = out_dir / f"{base}.{fmt}"
    n = 2
    while p.exists():
        p = out_dir / f"{base} ({n}).{fmt}"
        n += 1
    if fmt == "md":
        p.write_text(text, encoding="utf-8")
    else:
        write_docx(parse(text), p)
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["draft", "save"])
    ap.add_argument("--file")
    ap.add_argument("--sections")
    ap.add_argument("--transcript", action="store_true")
    ap.add_argument("--transcript-label", default="Transcript")
    ap.add_argument("--format", default="docx")
    ap.add_argument("--out")
    ap.add_argument("--title", default="Call")
    ap.add_argument("--path")
    a = ap.parse_args(argv)
    try:
        if a.op == "draft":
            if not a.file:
                raise ValueError("--file is needed")
            inc = None if a.sections is None else [s for s in a.sections.split("\x1f") if s]
            out = {"ok": True, **draft(a.file, inc, a.transcript, a.transcript_label)}
        else:
            if not (a.out or a.path):
                raise ValueError("--out or --path is needed")
            out = {"ok": True, "path": str(save(sys.stdin.read(), a.format, a.out, a.title, a.path))}
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
