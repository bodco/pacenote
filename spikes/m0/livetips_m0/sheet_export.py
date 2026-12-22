"""Export of a Meeting Sheet (parity C12) for the Windows client, in the core: the Mac's SheetExport
(`LiveTipsCore/MeetingSheetOps.swift`) and SheetExportView (`LiveTips/MeetingSheetExport.swift`) re-homed.

The formats: Markdown, HTML (for the PDF, which the shell prints with the system's Edge, and for Copy as rich text),
Word (.docx, through doc_export's writer, the same as the call notes) and the plain text a Google Doc is made from.
Sources go as footnotes ([^n], superscripts in HTML) or as a link next to each fact. The blocks: all the sheet shows,
a choice of block ids, or "For a colleague" without the internal blocks (My focus, Red lines). A value replaced by a
newer one and a fact marked gone are never exported. Nothing is sent to anyone here.

    python -m livetips_m0.sheet_export render --sheet <prep-*.sheet.json> --format md|html|docx|copy
        [--sources footnotes|inline] [--template all|colleague|pick] [--blocks id,id] [--out <file>]
        [--sources-title "Sources"]
Prints one JSON line: {ok, path} with --out, else {ok, text} (copy: {ok, text, html}).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import List, Optional

from . import doc_export

INTERNAL = {"my_focus", "red_lines"}
# blocks a "nothing found" rule never hides (MeetingSheet.nothingFound)
ALWAYS = {"header", "gaps", "qualification"}


def nothing_found(b: dict) -> bool:
    facts = b.get("facts") or []
    if b.get("type") in ALWAYS or b.get("edited_by_user") or not facts:
        return False
    return all(f.get("status") == "not_found" or f.get("superseded_by") for f in facts)


def shown_blocks(s: dict) -> List[dict]:
    bl = [b for b in s.get("blocks") or [] if isinstance(b, dict) and b.get("visible", True)
          and not (b.get("only_if_data") and not b.get("facts")) and not nothing_found(b)]
    return sorted(bl, key=lambda b: b.get("order", 0))


def blocks(s: dict, picked: Optional[List[str]] = None, colleague: bool = False) -> List[dict]:
    out = []
    for b in shown_blocks(s):
        if picked is not None and b.get("id") not in picked:
            continue
        if colleague and b.get("type") in INTERNAL:
            continue
        c = dict(b)
        c["facts"] = [f for f in b.get("facts") or [] if isinstance(f, dict) and not f.get("superseded_by")]
        out.append(c)
    return out


def _source(s: dict, sid: str) -> Optional[dict]:
    return next((x for x in s.get("sources") or [] if isinstance(x, dict) and x.get("id") == sid), None)


def cited(s: dict, bl: List[dict]) -> List[dict]:
    ids = {i for b in bl for f in b["facts"] for i in f.get("source_ids") or []}
    return sorted([x for x in s.get("sources") or [] if isinstance(x, dict) and x.get("id") in ids], key=lambda x: x.get("n", 0))


def status_note(f: dict) -> str:
    st = f.get("status")
    if st == "not_found":
        return " (unknown, ask on the call)" if (f.get("value") or {}).get("ask") else " (not found)"
    return {"needs_check": " (check)", "conflict": " (sources disagree)", "stale": " (old)"}.get(st, "")


def link(src: dict) -> Optional[str]:
    if src.get("uri"):
        return src["uri"]
    return "file://" + src["path"] if src.get("path") else None


def _verbatim_ok(b: dict) -> bool:
    v = b.get("verbatim") or {}
    return v.get("status") == "ok" and bool((v.get("text") or "").strip())


def markdown(s: dict, sources: str = "footnotes", picked=None, colleague=False) -> str:
    bl = blocks(s, picked, colleague)
    out = "# " + (s.get("title") or "") + "\n\n"
    if s.get("goal"):
        out += "**Goal:** " + s["goal"] + "\n\n"
    for b in bl:
        out += "## " + (b.get("title") or "") + "\n\n"
        if b.get("type") == "verbatim":
            v = b.get("verbatim") or {}
            out += ((v.get("text") or "").strip("\n") if _verbatim_ok(b) else "> Not copied: " + (v.get("error") or "")) + "\n\n"
            continue
        if not b["facts"]:
            out += "- Not found\n\n"
            continue
        for f in b["facts"]:
            if f.get("diff") == "gone":
                continue
            line = "- " + (f"**{f['label']}:** " if f.get("label") else "") + (f.get("text") or "") + status_note(f)
            for sid in f.get("source_ids") or []:
                src = _source(s, sid)
                if not src:
                    continue
                if sources == "footnotes":
                    line += f"[^{src.get('n')}]"
                elif link(src):
                    line += f" ([{src.get('n')}]({link(src)}))"
                else:
                    line += f" ({src.get('n')})"
            out += line + "\n"
        out += "\n"
    cs = cited(s, bl)
    if cs:
        if sources == "footnotes":
            for src in cs:
                out += f"[^{src.get('n')}]: " + (src.get("title") or "") + (" " + link(src) if link(src) else "") + "\n"
        else:
            out += "## Sources\n\n"
            for src in cs:
                out += f"{src.get('n')}. " + (src.get("title") or "") + (" " + link(src) if link(src) else "") + "\n"
    return out


def esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def html(s: dict, sources: str = "footnotes", picked=None, colleague=False) -> str:
    """The same content as the Markdown, footnotes as numbered superscripts; A4-friendly, no remote resources."""
    bl = blocks(s, picked, colleague)
    out = ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>' + esc(s.get("title", "")) + "</title><style>"
           "@page{size:A4;margin:16mm}"
           "body{font:13px 'Segoe UI',Helvetica,Arial,sans-serif;color:#1d1d1f;margin:0 auto;max-width:720px}"
           "h1{font-size:22px}h2{font-size:15px;margin-top:20px;border-bottom:1px solid #ddd;padding-bottom:3px}"
           "li{margin:3px 0}sup{color:#0058b0}.st{color:#e8590c}.src{font-size:11px;color:#555}</style></head><body>")
    out += "<h1>" + esc(s.get("title", "")) + "</h1>"
    if s.get("goal"):
        out += "<p><b>Goal:</b> " + esc(s["goal"]) + "</p>"
    for b in bl:
        out += "<h2>" + esc(b.get("title", "")) + "</h2>"
        if b.get("type") == "verbatim":
            v = b.get("verbatim") or {}
            out += ('<div style="white-space:pre-wrap">' + esc(v.get("text", "")) + "</div>") if _verbatim_ok(b) \
                else ('<p class="st">Not copied: ' + esc(v.get("error", "")) + "</p>")
            continue
        out += "<ul>"
        if not b["facts"]:
            out += '<li class="st">Not found</li>'
        for f in b["facts"]:
            if f.get("diff") == "gone":
                continue
            li = "<li>" + (f"<b>{esc(f['label'])}:</b> " if f.get("label") else "") + esc(f.get("text", ""))
            note = status_note(f)
            if note:
                li += '<span class="st">' + esc(note) + "</span>"
            for sid in f.get("source_ids") or []:
                src = _source(s, sid)
                if not src:
                    continue
                if sources == "footnotes":
                    li += f"<sup>{src.get('n')}</sup>"
                elif link(src):
                    li += f' <a href="{esc(link(src))}">[{src.get("n")}]</a>'
                else:
                    li += f" [{src.get('n')}]"
            out += li + "</li>"
        out += "</ul>"
    cs = cited(s, bl)
    if cs:
        out += '<h2>Sources</h2><ol class="src">'
        for src in cs:
            l = link(src)
            out += f'<li value="{src.get("n")}">' + esc(src.get("title", "")) + (f' <a href="{esc(l)}">{esc(l)}</a>' if l else "") + "</li>"
        out += "</ol>"
    return out + "</body></html>"


_FOOT_DEF = re.compile(r"^\[\^(\d+)\]: ")
_FOOT_REF = re.compile(r"\[\^(\d+)\]")


def plain_notes(md: str, sources_title: str = "Sources") -> str:
    """Word and Google Docs have no footnotes here: [^n] becomes [n] and the notes a numbered list at the end."""
    out, notes = [], []
    for l in md.split("\n"):
        m = _FOOT_DEF.match(l)
        if m:
            notes.append(m.group(1) + ". " + l[m.end():])
        else:
            out.append(_FOOT_REF.sub(r" [\1]", l))
    if notes:
        out += ["## " + sources_title, ""] + notes
    return "\n".join(out)


def load(path) -> dict:
    s = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(s, dict):
        raise ValueError("not a sheet")
    return s


def render(s: dict, fmt: str, sources="footnotes", template="all", picked=None, sources_title="Sources") -> dict:
    colleague = template == "colleague"
    pick = picked if template == "pick" else None
    if fmt == "html":
        return {"text": html(s, sources, pick, colleague)}
    md = markdown(s, sources, pick, colleague)
    if fmt == "copy":
        return {"text": md, "html": html(s, sources, pick, colleague)}
    if fmt == "docx":
        return {"blocks": doc_export.parse(plain_notes(md, sources_title))}
    return {"text": md}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.sheet_export")
    ap.add_argument("cmd", choices=["render"])
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--format", choices=["md", "html", "docx", "copy"], required=True)
    ap.add_argument("--sources", choices=["footnotes", "inline"], default="footnotes")
    ap.add_argument("--template", choices=["all", "colleague", "pick"], default="all")
    ap.add_argument("--blocks", default="")
    ap.add_argument("--sources-title", default="Sources")
    ap.add_argument("--out")
    a = ap.parse_args(argv)

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)
    try:
        s = load(a.sheet)
    except (OSError, ValueError):
        say({"ok": False, "error": "no_sheet"})
        return 2
    picked = [x for x in a.blocks.split(",") if x] if a.template == "pick" else None
    r = render(s, a.format, a.sources, a.template, picked, a.sources_title)
    if a.format == "docx":
        if not a.out:
            say({"ok": False, "error": "no_out"})
            return 2
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        doc_export.write_docx(r["blocks"], out)
        say({"ok": True, "path": str(out)})
        return 0
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(r["text"])
        os.replace(tmp, out)
        say({"ok": True, "path": str(out)})
        return 0
    say({"ok": True, **r})
    return 0


if __name__ == "__main__":
    sys.exit(main())
