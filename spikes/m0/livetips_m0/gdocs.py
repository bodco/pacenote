"""Google Docs for the Windows client (parity F1, C3, C12), in the core.

Export (rules/google.yaml > export): a Word file (the same .docx as Download .docx) uploaded to My Drive of the chosen
Google account with conversion to a Google Doc, drive.file only; the shell opens the doc in the browser. Nothing is
shared with anyone. The account is the one that allowed Drive (Settings > Google Drive names it, else the first).

Secrets never touch a file here: the shell passes the Google client and the refresh tokens on stdin; access tokens
live only in this process. Output is one JSON line without any token.

    python -m livetips_m0.gdocs export --data <dir> --file <docx> --title <t>    stdin {"client", "accounts"}
        -> {"ok", "link", "account"} | {"ok": false, "error": no_account|reconnect|token|offline|drive}

Links (rules/google.yaml > links, the Mac's GoogleService.readLinks and GoogleText): the Google Docs, Sheets and
Slides links of a preparation are read through the PM's accounts that allowed the "links" scopes (documents,
spreadsheets, presentations readonly) and kept as Markdown in <project>/live/google/google-<kind>-<id16>.md; the
sheet's sources then read those copies (sheet/sources.py, google.copies and google.status). sheetcall.prepare calls
read_links with the client and tokens the shell put in PN_GOOGLE for that child only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from . import gcal, gdrive, recording

DOC_MIME = "application/vnd.google-apps.document"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def multipart(name: str, convert_to: str, media: bytes, media_type: str, boundary: str) -> bytes:
    """GoogleImport.body: the metadata (name, the Google type to convert to) and the file in one request."""
    meta = json.dumps({"name": name, "mimeType": convert_to})
    return (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: {media_type}\r\n\r\n").encode() + media + f"\r\n--{boundary}--\r\n".encode()


def doc_name(title: str) -> str:
    t = (title or "").replace("/", "-").strip()
    return t[:200] or "Pacenote"


def export(data, docx: Path, title: str, client: dict, accounts: list, http=gdrive._http, post=gcal._post) -> dict:
    acc = gdrive.pick_account(recording.load(data), accounts)
    if not acc:
        return {"ok": False, "error": "no_account"}
    email = acc["email"].lower()
    d = gdrive.Drive(lambda: gcal.access_token(client, acc["refresh_token"], post=post), http=http)
    b = "pacenote-" + uuid.uuid4().hex
    body = multipart(doc_name(title), DOC_MIME, docx.read_bytes(), DOCX_MIME, b)
    try:
        st, _, raw = d.call("POST", gdrive.UPLOAD + "?uploadType=multipart&fields=id,webViewLink", body,
                            f"multipart/related; boundary={b}")
    except gcal.GoogleError as e:
        return {"ok": False, "error": "reconnect" if e.kind == "invalid_grant" else "token", "account": email}
    o = gdrive._json(raw)
    if st == 200 and o.get("id"):
        return {"ok": True, "account": email,
                "link": o.get("webViewLink") or f"https://docs.google.com/document/d/{o['id']}/edit"}
    return {"ok": False, "error": "offline" if st == 0 else "drive", "status": st, "account": email}


# ---------------------------------------------------------------- links (GoogleLink, GoogleText)

LINK_RE = re.compile(r"https://(docs|drive)\.google\.com/[^\s<>\"')\]]+")
_ID = re.compile(r"[A-Za-z0-9_-]+")


def parse_link(u: str) -> Optional[Tuple[str, str]]:
    """GoogleLink.parse: (doc|sheet|slides|file, id) of a docs.google.com or drive.google.com link."""
    for marker, kind in (("/document/d/", "doc"), ("/spreadsheets/d/", "sheet"), ("/presentation/d/", "slides"),
                         ("/file/d/", "file"), ("open?id=", "file")):
        i = u.find(marker)
        if i >= 0:
            m = _ID.match(u, i + len(marker))
            if m and len(m.group(0)) >= 10:
                return kind, m.group(0)
    return None


def find_links(text: str) -> List[dict]:
    """GoogleLink.find: every Google link of the text once (by id), trailing punctuation cut."""
    out: List[dict] = []
    for m in LINK_RE.finditer(text or ""):
        u = m.group(0).strip(".,;:")
        g = parse_link(u)
        if g and not any(x["id"] == g[1] for x in out):
            out.append({"kind": g[0], "id": g[1], "url": u})
    return out


def _run_text(el: dict) -> Optional[str]:
    if "textRun" in el:
        return (el["textRun"] or {}).get("content")
    if "person" in el:
        return ((el["person"] or {}).get("personProperties") or {}).get("name")
    if "richLink" in el:
        return ((el["richLink"] or {}).get("richLinkProperties") or {}).get("title")
    return None


def _content(items: list) -> str:
    out = ""
    for el in items or []:
        if "paragraph" in el:
            p = el["paragraph"] or {}
            line = "".join(t for t in (_run_text(e) for e in p.get("elements") or []) if t).strip("\n\r")
            if not line.strip():
                continue
            style = (p.get("paragraphStyle") or {}).get("namedStyleType") or ""
            if style == "TITLE":
                out += "\n# " + line + "\n"
            elif style.startswith("HEADING_") and style[8:].isdigit():
                out += "\n" + "#" * min(6, int(style[8:]) + 1) + " " + line + "\n"
            elif p.get("bullet") is not None:
                out += "  " * int((p["bullet"] or {}).get("nestingLevel") or 0) + "- " + line + "\n"
            else:
                out += line + "\n"
        elif "table" in el:
            out += "\n"
            for row in (el["table"] or {}).get("tableRows") or []:
                cells = [_content(c.get("content") or []).replace("\n", " ").strip() for c in row.get("tableCells") or []]
                out += "| " + " | ".join(cells) + " |\n"
            out += "\n"
    return out


def doc_text(o: dict) -> str:
    """GoogleText.doc: documents.get with includeTabsContent; headings "#", list items "- ", tables "a | b"."""
    out = "# " + (o.get("title") or "Google Doc") + "\n"
    bodies: list = []

    def tabs(ts):
        for tab in ts:
            title = (tab.get("tabProperties") or {}).get("title")
            b = (tab.get("documentTab") or {}).get("body")
            if isinstance(b, dict):
                bodies.append((title, b))
            tabs(tab.get("childTabs") or [])
    if o.get("tabs"):
        tabs(o["tabs"])
    elif isinstance(o.get("body"), dict):
        bodies.append((None, o["body"]))
    for title, b in bodies:
        if len(bodies) > 1 and title:
            out += "\n# " + title + "\n"
        out += _content(b.get("content") or [])
    return out


def _texts(els: list) -> List[str]:
    t: List[str] = []
    for e in els or []:
        te = (e.get("shape") or {}).get("text")
        if isinstance(te, dict):
            s = "".join((x.get("textRun") or {}).get("content") or "" for x in te.get("textElements") or []).strip()
            if s:
                t.append(s)
        t += _texts((e.get("elementGroup") or {}).get("children") or [])
        for r in (e.get("table") or {}).get("tableRows") or []:
            cells = ["".join((x.get("textRun") or {}).get("content") or ""
                             for x in ((c.get("text") or {}).get("textElements") or [])).strip()
                     for c in r.get("tableCells") or []]
            t.append("| " + " | ".join(cells) + " |")
    return t


def slides_text(o: dict) -> str:
    """GoogleText.slides: the text of each slide and its speaker notes."""
    out = "# " + (o.get("title") or "Google Slides") + "\n"
    for i, s in enumerate(o.get("slides") or []):
        out += f"\n## Slide {i + 1}\n" + "\n".join(_texts(s.get("pageElements") or [])) + "\n"
        notes = " ".join(_texts((((s.get("slideProperties") or {}).get("notesPage") or {}).get("pageElements")) or []))
        if notes:
            out += "Speaker notes: " + notes + "\n"
    return out


def sheet_text(title: str, ranges: list, max_rows: int = 400, total_sheets: Optional[int] = None,
               hidden_skipped: int = 0) -> str:
    """GoogleText.sheet: each sheet as rows "a | b", at most max_rows; the cut lines sheet/sources.py reads."""
    out = "# " + title + "\n"
    for r in ranges:
        name = (r.get("range") or "").split("!")[0].strip("'")
        rows = r.get("values") or []
        out += "\n## " + name + "\n"
        for row in rows[:max_rows]:
            out += "| " + " | ".join(str(c).replace("\n", " ") for c in row) + " |\n"
        if len(rows) > max_rows:
            out += f"({max_rows} of {len(rows)} rows included)\n"
    if total_sheets is not None and total_sheets > len(ranges):
        out += f"\n({len(ranges)} of {total_sheets} sheets included)\n"
    if hidden_skipped > 0:
        out += f"\n({hidden_skipped} hidden sheet{'' if hidden_skipped == 1 else 's'} skipped)\n"
    return out


def visible_titles(meta: dict) -> Tuple[List[str], int]:
    titles, hidden = [], 0
    for s in meta.get("sheets") or []:
        p = s.get("properties") or {}
        if not isinstance(p.get("title"), str):
            continue
        if p.get("hidden") is True:
            hidden += 1
        else:
            titles.append(p["title"])
    return titles, hidden


class LinkError(Exception):
    def __init__(self, status: int, msg: str = ""):
        super().__init__(msg or f"Google answered {status}")
        self.status = status


def _get(d: gdrive.Drive, url: str) -> dict:
    st, _, raw = d.call("GET", url)
    if st != 200:
        raise LinkError(st, "no network" if st == 0 else f"Google answered {st}")
    return gdrive._json(raw)


def read_one(d: gdrive.Drive, kind: str, gid: str) -> str:
    """GoogleService.read: the text of one native Google file."""
    q = urllib.parse.quote
    if kind == "doc":
        return doc_text(_get(d, f"https://docs.googleapis.com/v1/documents/{gid}?includeTabsContent=true"))
    if kind == "slides":
        return slides_text(_get(d, f"https://slides.googleapis.com/v1/presentations/{gid}"))
    if kind == "sheet":
        meta = _get(d, f"https://sheets.googleapis.com/v4/spreadsheets/{gid}?fields="
                       + q("properties.title,sheets.properties(title,hidden)", safe=""))
        titles, hidden = visible_titles(meta)
        ranges = []
        if titles:
            qs = "&".join("ranges=" + q("'" + t.replace("'", "''") + "'", safe="") for t in titles[:20])
            ranges = _get(d, f"https://sheets.googleapis.com/v4/spreadsheets/{gid}/values:batchGet?{qs}").get("valueRanges") or []
        return sheet_text((meta.get("properties") or {}).get("title") or "Google Sheet", ranges,
                          total_sheets=len(titles), hidden_skipped=hidden)
    raise LinkError(-1, "a Drive file is read after Confirm in Google")


def links_accounts(accounts: list) -> list:
    return [a for a in accounts if a.get("refresh_token") and all(s in (a.get("scopes") or []) for s in gcal.EXTRA["links"])]


def read_links(text: str, folder, client: dict, accounts: list, http=gdrive._http, post=gcal._post, now=None) -> dict:
    """GoogleService.readLinks: {"connected", "copies": {id: path}, "status": {id: ok|denied|not_native},
    "problems": ["<url>: <why>"], "links": [url]}. Every link ends in copies or problems."""
    links = find_links(text)
    out = {"connected": bool(accounts), "copies": {}, "status": {}, "problems": [], "links": [x["url"] for x in links]}
    if not links or not accounts:
        return out
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ok_accounts = links_accounts(accounts)
    stamp = (now or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="seconds")
    for l in links:
        got, last, not_native = None, "", False
        for a in ok_accounts:
            d = gdrive.Drive(lambda a=a: gcal.access_token(client, a["refresh_token"], post=post), http=http)
            try:
                got = read_one(d, l["kind"], l["id"])
                break
            except gcal.GoogleError as e:
                last = "reconnect the Google account" if e.kind == "invalid_grant" else str(e)
            except LinkError as e:
                last = str(e)
                not_native = not_native or e.status == 400       # GoogleDriveCopy.notNative
        if got is None:
            out["problems"].append(l["url"] + ": " + (last or "no Google account allowed reading Google links"))
            out["status"][l["id"]] = "not_native" if not_native else "denied"
            continue
        path = folder / f"google-{l['kind']}-{l['id'][:16]}.md"
        head = f"<!-- Read from Google ({l['url']}) at {stamp}. Pacenote keeps this copy on this PC. -->\n"
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(head + got)
        except OSError:
            out["problems"].append(l["url"] + ": the copy could not be written")
            out["status"][l["id"]] = "denied"
            continue
        out["copies"][l["id"]] = str(path)
        out["status"][l["id"]] = "ok"
    return out


def from_env(text: str, folder, env=os.environ) -> Optional[dict]:
    """sheetcall.prepare's hook: PN_GOOGLE ({client, accounts}, put there by the shell for this child only) is read
    and removed at once, so no later child (Claude Code, the readers) inherits a token. None without it."""
    raw = env.pop("PN_GOOGLE", "")
    if not raw:
        return None
    try:
        req = json.loads(raw)
    except ValueError:
        return None
    client = req.get("client") or {}
    accounts = [x for x in req.get("accounts") or [] if isinstance(x, dict)]
    if not client.get("client_id"):
        return {"connected": False}
    return read_links(text, folder, client, accounts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.gdocs")
    ap.add_argument("cmd", choices=["export"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--file")
    ap.add_argument("--title", default="")
    a = ap.parse_args(argv)
    req = json.loads(sys.stdin.read() or "{}")
    client = req.get("client") or {}
    accounts = [x for x in req.get("accounts") or [] if isinstance(x, dict)]

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)
    if not client.get("client_id"):
        say({"ok": False, "error": "no_client"})
        return 2
    if not a.file or not Path(a.file).is_file():
        say({"ok": False, "error": "no_file"})
        return 2
    say(export(a.data, Path(a.file), a.title, client, accounts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
