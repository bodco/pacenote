"""The deck of a Presentation call (rules/presentation.yaml), re-homed from the Mac app (LiveTips/Deck.swift DeckReader,
LiveTipsCore/Presentation.swift PptxOrder, DeckOwners, TalkTime) so the Windows client reads a deck the same way.

What it does, files in and JSON out (nothing is sent anywhere):
  python -m livetips_m0.deck read --file talk.pptx --decks <support>/decks
      reads a PowerPoint file (.pptx, the slide XML inside the zip, in the show order, hidden slides left out, the speaker
      notes kept) or a text outline (.md, .txt) into <decks>/<id>/deck.json and prints it.
  python -m livetips_m0.deck talk --deck <dir>/deck.json --stem <call stem> --minutes 25 [--owners "5-9 Mike"]...
      writes the plain talk <stem>.slides.json (titles, the first lines of the deck text, even budgets over the talk
      minutes, the owners) and copies the deck to <stem>.deck.json: the recorder picks the slides up by itself, as
      after "Attach presentation" on the Mac (SlideSync.attachDeckLive). A full talk needs Prepare.

PDF and Keynote files need macOS (PDFKit, Keynote); on Windows the reader says so (error "format")."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import call_layout

FORMATS = {".pptx": "PowerPoint", ".md": "Text", ".txt": "Text", ".markdown": "Text"}
MAC_ONLY = {".pdf": "PDF", ".key": "Keynote", ".ppt": "PowerPoint"}


class DeckError(Exception):
    """code: format (not readable here), unreadable, empty"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


# ---------- PptxOrder (Presentation.swift) ----------

def attr(s: str, name: str) -> Optional[str]:
    m = re.search(r'(?:^|\s)' + re.escape(name) + r'="([^"]*)"', s)
    return m.group(1) if m else None


def unescape(s: str) -> str:
    t = s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'")
    t = re.sub(r"&#([0-9]+);", lambda m: chr(int(m.group(1))) if int(m.group(1)) < 0x110000 else " ", t)
    t = re.sub(r"&#x([0-9a-fA-F]+);", lambda m: chr(int(m.group(1), 16)) if int(m.group(1), 16) < 0x110000 else " ", t)
    return t.replace("&amp;", "&")


def slide_files(files: List[str], presentation: str, rels: str) -> List[str]:
    """The slide XML files in the show order: presentation.xml <p:sldIdLst> r:ids resolved through its rels; the
    file numbers when presentation.xml cannot be read."""
    def num(s: str) -> int:
        d = "".join(ch for ch in os.path.basename(s) if ch.isdigit())
        return int(d) if d else 0
    found = [f for f in files if re.match(r"^ppt/slides/slide[0-9]+\.xml$", f)]
    target: Dict[str, str] = {}
    for r in rels.split("<Relationship ")[1:]:
        rid, t = attr(r, "Id"), attr(r, "Target")
        if rid and t and "slides/slide" in t:
            target[rid] = t[1:] if t.startswith("/") else (t if t.startswith("ppt/") else "ppt/" + t)
    ordered: List[str] = []
    a, b = presentation.find("<p:sldIdLst"), presentation.find("</p:sldIdLst>")
    if a >= 0 and b > a:
        for e in presentation[a:b].split("<p:sldId ")[1:]:
            rid = attr(e, "r:id")
            t = target.get(rid or "")
            if t and t in found and t not in ordered:
                ordered.append(t)
    return ordered or sorted(found, key=num)


def hidden(xml: str) -> bool:
    """<p:sld ... show="0">: the slide is hidden in the show."""
    a = xml.find("<p:sld ")
    if a < 0:
        return False
    b = xml.find(">", a)
    head = xml[a:b if b > 0 else len(xml)]
    return 'show="0"' in head or 'show="false"' in head


def paragraphs(xml: str) -> List[str]:
    out = []
    for p in xml.split("</a:p>"):
        t = "".join(re.findall(r"<a:t>(.*?)</a:t>", p, flags=re.S))
        t = unescape(t).strip()
        if t:
            out.append(t)
    return out


def notes_target(rels: str) -> Optional[str]:
    for r in rels.split("<Relationship ")[1:]:
        if (attr(r, "Type") or "").endswith("/notesSlide"):
            return attr(r, "Target")
    return None


def notes_text(xml: str) -> str:
    """Only the body placeholder of a notes page: not the slide image, the slide number or the header."""
    body = [s for s in xml.split("<p:sp>")[1:] if 'type="body"' in s]
    return "\n".join(paragraphs("\n".join(body)))


def pptx_slides(path: str) -> List[dict]:
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise DeckError("unreadable", str(e))
    with z:
        names = z.namelist()

        def read(n: str) -> str:
            try:
                return z.read(n).decode("utf-8", "replace")
            except KeyError:
                return ""
        order = slide_files(names, read("ppt/presentation.xml"), read("ppt/_rels/presentation.xml.rels"))
        if not order:
            raise DeckError("unreadable", "no slides")
        out: List[dict] = []
        for pos, name in enumerate(order):
            xml = read(name)
            if hidden(xml):
                continue
            paras = paragraphs(xml)
            base = os.path.basename(name)
            tgt = notes_target(read(f"ppt/slides/_rels/{base}.rels"))
            notes = notes_text(read("ppt/notesSlides/" + os.path.basename(tgt))) if tgt else ""
            n = len(out) + 1
            s = {"n": n, "title": (paras[0] if paras else "")[:120], "text": "\n".join(paras[1:])}
            if notes:
                s["notes"] = notes
            if pos + 1 != n:
                s["src"] = pos + 1
            out.append(s)
        return out


# ---------- text outline (PptxOrder.outlineLevel, outlineBlocks) ----------

SLIDE_WORD = r"^(#{1,6}\s+)?(slide|слайд)\s*[0-9]+([:.)]|\s|$)"


def _level(line: str) -> Optional[int]:
    m = re.match(r"^(#{1,6})\s+", line)
    return len(m.group(1)) if m else None


def outline_plan(lines: List[str]) -> dict:
    t = [l.strip() for l in lines]
    if any(re.match(SLIDE_WORD, l, flags=re.I) for l in t):
        return {"marked": True, "level": 0, "slide_word": True, "skip": set()}
    count: Dict[int, int] = {}
    for l in t:
        v = _level(l)
        if v is not None:
            count[v] = count.get(v, 0) + 1
    levels = sorted(count)
    lv = next((k for k in levels if count[k] >= 2), None)
    if lv is not None:
        skip = set()
        top = levels[0]
        if top < lv and count[top] == 1:
            title = next((l for l in t if _level(l) == top), None)
            if title:
                skip.add(title)
        return {"marked": True, "level": lv, "slide_word": False, "skip": skip}
    if len(count) == 1:
        return {"marked": True, "level": levels[0], "slide_word": False, "skip": set()}
    return {"marked": "---" in t, "level": 0, "slide_word": False, "skip": set()}


def _starts(line: str, plan: dict) -> bool:
    if plan["slide_word"]:
        return bool(re.match(SLIDE_WORD, line, flags=re.I))
    return plan["level"] > 0 and _level(line) == plan["level"]


def outline_blocks(text: str) -> List[Tuple[str, str]]:
    lines = text.splitlines()
    plan = outline_plan(lines)
    strip = re.compile(r"^(#{1,6}\s+|(slide|слайд)\s*[0-9]+[:.)]?\s*)", re.I)
    blocks: List[List[str]] = []
    cur: List[str] = []
    seen = False
    headed = plan["marked"] and (plan["slide_word"] or plan["level"] > 0)
    for l in lines:
        t = l.strip()
        if t in plan["skip"]:
            continue
        starts = (t == "---" or _starts(t, plan)) if plan["marked"] else not t
        if starts:
            seen = True
            if cur:
                blocks.append(cur)
            cur = []
        if headed and not seen:
            continue
        if t == "---" or not t:
            continue
        c = strip.sub("", t)
        if c:
            cur.append(c)
    if cur:
        blocks.append(cur)
    return [(b[0][:120], "\n".join(b[1:])) for b in blocks]


def outline_slides(text: str) -> List[dict]:
    return [{"n": i + 1, "title": t, "text": x} for i, (t, x) in enumerate(outline_blocks(text))]


# ---------- reading ----------

def deck_id(path: str) -> str:
    """The Mac's id: SHA-1 of "path|mtime|size", 16 hex characters."""
    try:
        st = os.stat(path)
        stamp = f"{path}|{st.st_mtime}|{st.st_size}"
    except OSError:
        stamp = f"{path}|0|0"
    return hashlib.sha1(stamp.encode("utf-8")).hexdigest()[:16]


def read(path: str, decks: str) -> dict:
    ext = Path(path).suffix.lower()
    if ext in MAC_ONLY:
        raise DeckError("format", MAC_ONLY[ext])
    if ext == ".pptx":
        slides = pptx_slides(path)
    else:
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            raise DeckError("unreadable", str(e))
        slides = outline_slides(text)
    if not slides:
        raise DeckError("empty")
    did = deck_id(path)
    d = Path(decks) / did
    d.mkdir(parents=True, exist_ok=True)
    info = {"id": did, "file": path, "format": FORMATS.get(ext, "Text"), "slides": slides,
            "readAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "dir": str(d)}
    (d / "deck.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


# ---------- owners and the plain talk (DeckOwners, TalkTime, SlideSync.attachDeckLive) ----------

def parse_owners(line: str, speakers: List[str], count: int) -> Optional[Tuple[List[int], str]]:
    """ "slides 5-9 Mike", "1, 14 all", "10-13 me", "5-9 Ганна", "1, 14 усі": the slides and the owner, or None."""
    text = line.strip()
    for w in ("slides", "slide", "слайди", "слайд"):
        if text.lower().startswith(w):
            text = text[len(w):].strip()
            break
    m = re.match(r"^[0-9][0-9 ,–-]*", text)
    if not m:
        return None
    nums, who = m.group(0), text[m.end():].strip()
    if not who:
        return None
    slides: List[int] = []
    for part in re.split(r"[, ]", nums):
        if not part:
            continue
        ends = [int(x) for x in re.split(r"[-–]", part) if x.isdigit()]
        if len(ends) == 1:
            slides.append(ends[0])
        elif len(ends) == 2 and ends[0] <= ends[1]:
            slides += list(range(ends[0], ends[1] + 1))
        else:
            return None
    slides = sorted({s for s in slides if 1 <= s <= count})
    if not slides:
        return None
    low = who.lower()
    if low in ("me", "я", "мене", "мої"):
        return slides, "me"
    if low in ("all", "everyone", "shared", "усі", "всі", "спільний", "спільні"):
        return slides, "all"
    name = next((s for s in speakers if s.lower() == low or s.lower().startswith(low + " ")), None)
    if name is None and len(who) <= 40:
        name = who
    return (slides, name) if name else None


def who_of(owner: str) -> Tuple[str, str]:
    return ("me", "") if owner == "me" else ("shared", "") if owner == "all" else ("other", owner)


def talk_minutes(duration: int, qa: int, qa_on: bool) -> int:
    return max(1, duration - (qa if qa_on else 0))


def plain_talk(info: dict, minutes: int, owners: Optional[Dict[int, str]] = None, qa_min: int = 0,
               speakers: Optional[List[str]] = None) -> dict:
    """slides.json without Prepare: each slide's title, the first three lines of its text and an even budget of the
    talk minutes (at least 30 s), the owner of each slide. The Mac writes the same from the deck (attachDeckLive)."""
    slides = info.get("slides") or []
    sec = max(30, (max(1, int(minutes)) * 60) // max(1, len(slides)))
    out = []
    for s in slides:
        w, sp = who_of((owners or {}).get(int(s["n"]), "me"))
        row = {"n": s["n"], "title": s.get("title", ""), "who": w, "sec": sec,
               "body": [{"k": "p", "t": l} for l in str(s.get("text") or "").split("\n") if l.strip()][:3]}
        if sp:
            row["speaker"] = sp
        out.append(row)
    title = Path(str(info.get("file") or "talk")).stem
    o = {"title": title, "slides": out, "talk_min": int(minutes), "qa_min": int(qa_min)}
    if speakers:
        o["speakers"] = list(speakers)
    return o


def adopt(base: str, transcript: str) -> dict:
    """The talk prepared before the call (<base>.slides.json, .deck.json, .outline.json) as the call's own files, as
    the Mac's adoptPrep does at the start; the recorder and the tips window pick them up by themselves."""
    t = str(transcript)
    stem = t[:-3] if t.endswith(".md") else t
    files = {}
    for ext in (".slides.json", ".deck.json", ".outline.json"):
        src = Path(call_layout.sidecar(base, ext))
        if src.is_file():
            dst = call_layout.sidecar_mk(stem, ext)
            tmp = dst.with_name(dst.name + ".tmp")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
            files[ext] = str(dst)
    return {"ok": bool(files), "files": files}


def write_talk(info: dict, stem: str, minutes: int, owners: Optional[Dict[int, str]] = None, qa_min: int = 0,
               speakers: Optional[List[str]] = None) -> dict:
    """<stem>.slides.json and <stem>.deck.json (call_layout.sidecar: the call's work folder, as on the Mac)."""
    talk = plain_talk(info, minutes, owners, qa_min, speakers)
    p = Path(call_layout.sidecar(stem, ".slides.json"))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(talk, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    Path(call_layout.sidecar(stem, ".deck.json")).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "slides_json": str(p), "count": len(talk["slides"]), "sec": talk["slides"][0]["sec"] if talk["slides"] else 0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.deck")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ad = sub.add_parser("adopt")
    ad.add_argument("--base", required=True, help="the talk prepared before the call, without .slides.json")
    ad.add_argument("--md", required=True, help="the call's transcript")
    r = sub.add_parser("read")
    r.add_argument("--file", required=True)
    r.add_argument("--decks", required=True)
    t = sub.add_parser("talk")
    t.add_argument("--deck", required=True, help="deck.json from read")
    t.add_argument("--stem", required=True, help="the call's transcript path without .md")
    t.add_argument("--minutes", type=int, default=25)
    t.add_argument("--qa", type=int, default=0)
    t.add_argument("--owners", action="append", default=[], help='"5-9 Mike", "1, 14 all"')
    t.add_argument("--speaker", action="append", default=[])
    a = ap.parse_args(argv)
    try:
        if a.cmd == "read":
            info = read(a.file, a.decks)
            print(json.dumps({"ok": True, **info}, ensure_ascii=False))
            return 0
        if a.cmd == "adopt":
            out = adopt(a.base, a.md)
            print(json.dumps(out, ensure_ascii=False))
            return 0 if out["ok"] else 1
        info = json.loads(Path(a.deck).read_text(encoding="utf-8"))
        owners: Dict[int, str] = {}
        for line in a.owners:
            p = parse_owners(line, a.speaker, len(info.get("slides") or []))
            if p:
                for n in p[0]:
                    owners[n] = p[1]
        print(json.dumps(write_talk(info, a.stem, a.minutes, owners, a.qa, a.speaker), ensure_ascii=False))
        return 0
    except DeckError as e:
        print(json.dumps({"ok": False, "error": e.code, "detail": str(e)}, ensure_ascii=False))
        return 1
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "error": "unreadable", "detail": str(e)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
