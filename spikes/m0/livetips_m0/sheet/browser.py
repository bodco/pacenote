"""W15 (parity E5): the pure part of the Pacenote browser on Windows, the Mac's LiveTipsCore/BrowserCapture.swift.

What a page is (a LinkedIn profile, its detail page, a company page, any site), the capture plan shown before
anything opens (one page, or a LinkedIn profile plus the detail pages the person ticks), the pause between pages
(3 to 6 s), the contact scrubber (emails and phone numbers are never kept, only their count) and the two files of
a capture (<slug>-<yyyyMMdd-HHmmss>.html and .txt). The window that reads the pages is the shell's browser.rs; the
parsing of a capture into a source is web.captured_sources; `sheetcall capture` saves one into the call's folder.

    python -m livetips_m0.sheet.browser plan --url <typed or shown address> [--sections experience,skills]
prints {ok, url, plan} or {ok: false, error: "bad_address"}.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

SECTIONS = ["experience", "education", "skills", "certifications", "languages"]
SECTION_TITLES = {"experience": "Experience", "education": "Education", "skills": "Skills",
                  "certifications": "Certifications", "languages": "Languages"}
PAUSE = (3.0, 6.0)
MAX_SCROLLS = 40


def from_input(raw: str):
    """What was typed in the address box: "lumenfield.example" -> https://lumenfield.example. Only http(s)."""
    s = (raw or "").strip()
    if not s or " " in s:
        return None
    low = s.lower()
    if low.startswith(("http://", "https://")):
        return s if urlsplit(s).hostname else None
    if "://" in low or low.startswith(("mailto:", "javascript:", "file:", "data:")):
        return None
    u = "https://" + s
    h = urlsplit(u).hostname or ""
    return u if "." in s and "." in h else None


def is_linkedin(u: str) -> bool:
    h = (urlsplit(u).hostname or "").lower()
    return h == "linkedin.com" or h.endswith(".linkedin.com")


def _segments(u: str) -> list:
    return [p for p in urlsplit(u).path.split("/") if p]


def kind(u: str) -> str:
    if not is_linkedin(u):
        return "web"
    seg = [s.lower() for s in _segments(u)]
    if seg[:1] == ["in"] and len(seg) >= 2:
        return "linkedin_detail" if len(seg) >= 4 and seg[2] == "details" else "linkedin_profile"
    if seg[:1] in (["company"], ["school"]):
        return "linkedin_company"
    return "linkedin_other"


def profile_base(u: str):
    seg = _segments(u)
    if not is_linkedin(u) or len(seg) < 2 or seg[0].lower() != "in":
        return None
    return f"https://www.linkedin.com/in/{seg[1]}/"


def slug(u: str) -> str:
    b = profile_base(u)
    if b:
        raw = _segments(b)[1]
    else:
        p = urlsplit(u)
        raw = (p.hostname or "page").replace("www.", "") + "-" + p.path
    out, dash = "", False
    for ch in raw.lower():
        if ("a" <= ch <= "z") or ("0" <= ch <= "9"):
            out += ch
            dash = False
        elif not dash and out:
            out += "-"
            dash = True
    out = out.rstrip("-")
    if len(out) > 48:
        out = out[:48].rstrip("-")
    return out or "page"


def plan(u: str, sections=None) -> dict:
    """The capture plan: one page, or a LinkedIn profile and the detail pages of the ticked sections, in order."""
    k = kind(u)
    base = profile_base(u)
    if k != "linkedin_profile" or not base:
        return {"start": u, "kind": k, "offers_sections": False, "steps": [{"url": u, "section": None}]}
    chosen = [s for s in SECTIONS if sections is None or s in sections]
    steps = [{"url": base, "section": None}] + [{"url": f"{base}details/{s}/", "section": s} for s in chosen]
    return {"start": base, "kind": k, "offers_sections": True, "steps": steps, "sections": SECTIONS}


def pause(unit: float) -> float:
    u = min(max(unit, 0.0), 1.0)
    return PAUSE[0] + (PAUSE[1] - PAUSE[0]) * u


def same(a: str, b: str) -> bool:
    def k(u):
        p = urlsplit(u or "")
        return ((p.hostname or "").lower().replace("www.", "") + p.path).rstrip("/")
    return bool(a) and k(a) == k(b)


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<![\w+])\+?\(?\d(?:[\d\s()-]|\.(?=\d)){6,}\d(?!\w)")
YEARS = re.compile(r"^\(?\d{4}\)?\s*[-.]?\s*\(?\d{4}\)?$")


def scrub(s: str):
    """Emails and phone numbers cut; returns (text, how many)."""
    n = 0

    def em(_m):
        nonlocal n
        n += 1
        return "[email removed]"

    out = EMAIL.sub(em, s)

    def ph(m):
        nonlocal n
        found = m.group(0)
        digits = sum(c.isdigit() and c.isascii() for c in found)
        if digits < 9 or digits > 15 or YEARS.match(found.strip()):
            return found
        n += 1
        return "[phone removed]"

    return PHONE.sub(ph, out), n


def scrub_html(html: str):
    """The same, between tags only, so attributes and markup stay."""
    out, n = [], 0
    for part in re.split(r"(<[^>]*>)", html):
        if part.startswith("<") and part.endswith(">"):
            out.append(part)
        else:
            t, k = scrub(part)
            out.append(t)
            n += k
    return "".join(out), n


def _attr(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def assemble(start: str, kind_: str, parts: list, signed_in: bool, at: datetime, folder: Path) -> dict:
    """CaptureFiles.assemble: the page from its parts (contacts removed) and the text file, written to `folder`.
    parts: [{url, title, html, text, section}]. Returns the CapturedPage (html_path, text_path, pages, ...)."""
    at = at.astimezone(timezone.utc)
    base = slug(start) + "-" + at.strftime("%Y%m%d-%H%M%S")
    html_path, text_path = folder / (base + ".html"), folder / (base + ".txt")
    removed, body, text, pages = 0, "", "", []
    for p in parts:
        h, _ = scrub_html(str(p.get("html") or ""))
        t, k = scrub(str(p.get("text") or ""))
        removed += k
        url, title, sec = str(p.get("url") or start), str(p.get("title") or ""), p.get("section")
        body += (f'<article data-pacenote-page="{_attr(url)}" data-pacenote-title="{_attr(title)}"'
                 + (f' data-pacenote-section="{_attr(sec)}"' if sec else "") + ">\n" + h + "\n</article>\n")
        text += ("\n\n" if text else "") + f"=== {title} ({url})\n" + t
        pages.append({"url": url, "title": title, "chars": len(t), "section": sec})
    title = str(parts[0].get("title") or "") if parts else ""
    title = title or start
    when = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = ("<!doctype html>\n"
           f'<html><head><meta charset="utf-8"><title>{_attr(title)}</title>\n'
           f'<meta name="pacenote:url" content="{_attr(start)}">\n'
           f'<meta name="pacenote:captured_at" content="{when}">\n'
           f'<meta name="pacenote:kind" content="{kind_}">\n'
           f'<meta name="pacenote:pages" content="{len(parts)}">\n'
           f'<meta name="pacenote:session" content="{"signed_in" if signed_in else "none"}">\n'
           f"</head><body>\n{body}</body></html>\n")
    text_doc = f"{title}\n{start}\nCaptured {when} in the Pacenote browser\n\n{text}\n"
    folder.mkdir(parents=True, exist_ok=True)
    html_path.write_text(doc, encoding="utf-8", newline="")
    text_path.write_text(text_doc, encoding="utf-8", newline="")
    return {"url": start, "title": title, "captured_at": when, "kind": kind_, "html_path": str(html_path),
            "text_path": str(text_path), "pages": pages, "signed_in": bool(signed_in), "contacts_removed": removed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.sheet.browser")
    ap.add_argument("op", choices=["plan"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--sections", default=None)
    a = ap.parse_args(argv)
    u = from_input(a.url)
    if not u:
        print(json.dumps({"ok": False, "error": "bad_address"}))
        return 1
    secs = None if a.sections is None else [x for x in a.sections.split(",") if x]
    print(json.dumps({"ok": True, "url": u, "plan": plan(u, secs)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
