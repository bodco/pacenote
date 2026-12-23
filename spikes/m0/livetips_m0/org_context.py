"""The rest of an organization project's shared context on Windows (parity G4): the Mac's LiveTipsCore/OrgContext.swift.
Beside the card and the registers (org_projects.py):
- current state: markdown up to 8 KB with a version (GET/PUT {base}/state, If-Match from the second write on); after a
  call with decisions or risks the call page offers "Update the project state?" with the diff before it goes;
- the map of sources (GET/POST/DELETE {base}/sources): Drive folders and files, Notion pages and databases, links;
- the file index (GET {base}/index, DELETE {base}/index/{ref}, POST .../index/search);
- history with Restore (GET {base}/history, POST .../history/{id}/restore): card, state and sources.
Pure rules; the requests are org_projects' ops. Like the Mac, the preparation does not read any of this yet (SEC-01).
"""
from __future__ import annotations

import json
import urllib.parse
from typing import Any, List, Optional, Tuple

STATE_LIMIT = 8192
DESCRIPTION_LIMIT = 600
DIMENSIONS = 1024
RECENT = "## Recent"
SOURCE_KINDS = ("drive_folder", "drive_file", "notion_page", "notion_db", "url")


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def person(o: Any) -> Tuple[str, str]:
    if isinstance(o, dict):
        return _s(o.get("id")).lower(), _s(o.get("name"))
    return _s(o).lower(), ""


# ---------------------------------------------------------------- current state

def state(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or ("body_md" not in o and "version" not in o):
        return None
    v = o.get("version")
    by = person(o.get("updated_by"))
    return {"body": _s(o.get("body_md")), "version": v if isinstance(v, str) else str(v) if isinstance(v, int) else "0",
            "updated_by_id": by[0], "updated_by_name": by[1], "updated_at": _s(o.get("updated_at")),
            "changed": o.get("changed") is True}


def fits(body: str) -> bool:
    return len(body.encode("utf-8")) <= STATE_LIMIT


def state_headers(version: str) -> dict:
    """The first write needs no If-Match; every later one does (the server answers 428 without it)."""
    v = str(version or "0").strip('"')
    return {} if v == "0" else {"If-Match": '"' + v + '"'}


def outcome(status: int, problem: str = "") -> str:
    """saved, newer (409, 412, 428: someone saved first or the state exists already), too_long, read_only, gone, plan,
    failed."""
    if status in (200, 201):
        return "saved"
    if status in (409, 412, 428):
        return "newer"
    if status == 413 or (status == 422 and "8 KB" in problem):
        return "too_long"
    if status == 403:
        return "plan" if problem == "plan" else "read_only"
    if status == 404:
        return "gone"
    if status == 402:
        return "plan"
    return "failed"


def suggest(current: str, day: str, decisions: List[str], risks: List[str]) -> str:
    """After a call: the state with this call's decisions and risks added under "## Recent" (newest first, no
    duplicates), cut to 8 KB by dropping the oldest lines of that part."""
    def clean(x):
        return str(x).replace("\n", " ").strip()
    new = ["- {}: Decision: {}".format(day, clean(d)) for d in decisions if clean(d)] + \
          ["- {}: Risk: {}".format(day, clean(r)) for r in risks if clean(r)]
    lines = current.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    at = next((i for i, l in enumerate(lines) if l.strip() == RECENT), None)
    if at is not None:
        head, rest = lines[:at], lines[at + 1:]
        end = next((i for i, l in enumerate(rest) if l.startswith("## ") or l.startswith("# ")), len(rest))
        recent, tail = [l for l in rest[:end] if l.strip()], rest[end:]
    else:
        head, recent, tail = lines, [], []
        if head:
            head = head + [""]
    have = {l.lower() for l in recent}
    recent = [l for l in new if l.lower() not in have] + recent

    def build():
        out = head + [RECENT] + recent
        if tail:
            out = out + [""] + tail
        return "\n".join(out) + "\n"
    text = build()
    while not fits(text) and recent:
        recent.pop()
        text = build()
    return text


def diff(old: str, new: str) -> List[Tuple[str, str]]:
    """A line diff (longest common subsequence): ("same"|"added"|"removed", line)."""
    a = old.split("\n") if old else []
    b = new.split("\n") if new else []
    n, m = len(a), len(b)
    if n * m > 400_000:
        return [("removed", x) for x in a] + [("added", x) for x in b]
    t = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            t[i][j] = t[i + 1][j + 1] + 1 if a[i] == b[j] else max(t[i + 1][j], t[i][j + 1])
    out, i, j = [], 0, 0
    while i < n and j < m:
        if a[i] == b[j]:
            out.append(("same", a[i]))
            i, j = i + 1, j + 1
        elif t[i + 1][j] >= t[i][j + 1]:
            out.append(("removed", a[i]))
            i += 1
        else:
            out.append(("added", b[j]))
            j += 1
    return out + [("removed", x) for x in a[i:]] + [("added", x) for x in b[j:]]


def compact(d: List[Tuple[str, str]], context: int = 2) -> List[Optional[Tuple[str, str]]]:
    """Only the changed lines and up to `context` lines around them (None for what is skipped)."""
    keep = set()
    for k, (kind, _l) in enumerate(d):
        if kind != "same":
            keep.update(range(max(0, k - context), min(len(d) - 1, k + context) + 1))
    out: List[Optional[Tuple[str, str]]] = []
    for k, x in enumerate(d):
        if k in keep:
            out.append(x)
        elif not out or out[-1] is not None:
            out.append(None)
    return out


# ---------------------------------------------------------------- map of sources

def source(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("id"), str) or _s(o.get("kind")) not in SOURCE_KINDS or not _s(o.get("ref")):
        return None
    by = person(o.get("added_by"))
    s = {"id": o["id"].lower(), "kind": o["kind"], "ref": o["ref"], "title": _s(o.get("title")), "note": _s(o.get("note")),
         "added_by_id": by[0], "added_by_name": by[1], "added_at": _s(o.get("added_at"))}
    s["link"] = link(s)
    return s


def sources(a: Any) -> Optional[List[dict]]:
    return [s for s in (source(o) for o in a) if s] if isinstance(a, list) else None


def recognize(text: str) -> Optional[Tuple[str, str]]:
    """What the PM pasted: a Drive folder or file, a Notion page or database, or another https link. Drive keeps only
    the id; Notion and links keep the URL."""
    s = (text or "").strip()
    try:
        u = urllib.parse.urlsplit(s)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host:
        return None
    parts = [x for x in u.path.split("/") if x]
    q = urllib.parse.parse_qs(u.query)
    if host == "drive.google.com":
        if "folders" in parts and parts.index("folders") + 1 < len(parts):
            return "drive_folder", parts[parts.index("folders") + 1]
        if "d" in parts and parts.index("d") + 1 < len(parts):
            return "drive_file", parts[parts.index("d") + 1]
        if q.get("id"):
            return "drive_file", q["id"][0]
    if host == "docs.google.com" and "d" in parts and parts.index("d") + 1 < len(parts):
        return "drive_file", parts[parts.index("d") + 1]
    if host == "notion.so" or host.endswith(".notion.so") or host.endswith(".notion.site"):
        return ("notion_db" if "v" in q else "notion_page"), s
    return "url", s


def source_body(kind: str, ref: str, title: str, note: str) -> dict:
    return {"kind": kind, "ref": ref, "title": title[:200], "note": note[:500]}


def link(s: dict) -> str:
    """Where a source opens (only https)."""
    if s["kind"] == "drive_folder":
        return "https://drive.google.com/drive/folders/" + urllib.parse.quote(s["ref"], safe="")
    if s["kind"] == "drive_file":
        return "https://drive.google.com/file/d/" + urllib.parse.quote(s["ref"], safe="") + "/view"
    return s["ref"] if s["ref"].startswith("https://") else ""


# ---------------------------------------------------------------- file index

def file(o: Any) -> Optional[dict]:
    if not isinstance(o, dict) or not _s(o.get("source_ref")):
        return None
    by = person(o.get("indexed_by"))
    sc = o.get("score")
    name, desc = o.get("name"), o.get("description")
    return {"ref": o["source_ref"], "mime": _s(o.get("mime")), "name": name if isinstance(name, str) else None,
            "description": desc if isinstance(desc, str) else None, "modified": _s(o.get("modified_time")),
            "indexed_at": _s(o.get("indexed_at")), "has_embedding": o.get("has_embedding") is True,
            "indexed_by_id": by[0], "indexed_by_name": by[1],
            "score": float(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None,
            # the one who indexed it left the organization: name and description cannot be opened; index it again
            "needs_reindex": not isinstance(name, str) or not isinstance(desc, str)}


def files(a: Any) -> Optional[List[dict]]:
    return [f for f in (file(o) for o in a) if f] if isinstance(a, list) else None


def index_path(base: str, ref: str) -> str:
    """{base}/index/{ref}: a "/" in the ref stays a path separator, the rest is percent-encoded."""
    return base + "/index/" + urllib.parse.quote(ref, safe="/!$&'()*+,=:@-._~")


def describe(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= DESCRIPTION_LIMIT:
        return flat
    cut = flat[:DESCRIPTION_LIMIT - 1]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > DESCRIPTION_LIMIT // 2 else cut) + "\u2026"


def search_body(text: str, vector: Optional[List[float]] = None, k: int = 10) -> dict:
    o: dict = {"k": min(50, max(1, k))}
    if vector is not None and len(vector) == DIMENSIONS:
        o["vector"] = vector
    else:
        o["text"] = text[:200]
    return o


# ---------------------------------------------------------------- history

def change(o: Any) -> Optional[dict]:
    if not isinstance(o, dict):
        return None
    i = o.get("id")
    cid = i if isinstance(i, str) else str(i) if isinstance(i, int) and not isinstance(i, bool) else None
    if cid is None:
        return None
    by = person(o.get("by"))
    c = {"id": cid, "entity": _s(o.get("entity")), "field": _s(o.get("field")), "ref": _s(o.get("ref")), "at": _s(o.get("at")),
         "by_id": by[0], "by_name": by[1], "old": o.get("old"), "new": o.get("new")}
    c["restorable"] = c["entity"] in ("card", "state", "source")     # register items are changed in the registers
    c["verb"] = verb(c)
    return c


def history(a: Any) -> Optional[List[dict]]:
    return [c for c in (change(o) for o in a) if c] if isinstance(a, list) else None


def short(v: Any, limit: int = 80) -> str:
    """A short form of a value in a history row: text cut, a source by its title or ref, lists joined."""
    if v is None:
        return ""
    if isinstance(v, str):
        s = v
    elif isinstance(v, dict):
        if _s(v.get("title")):
            s = v["title"]
        elif isinstance(v.get("ref"), str):
            s = v["ref"]
        elif isinstance(v.get("text"), str):
            s = v["text"]
        else:
            s = ", ".join("{}: {}".format(k, short(v[k], 30)) for k in sorted(v))
    elif isinstance(v, list):
        s = ", ".join(short(x, 30) for x in v)
    elif isinstance(v, bool):
        s = "true" if v else "false"
    else:
        s = json.dumps(v) if not isinstance(v, (int, float)) else str(v)
    flat = s.replace("\n", " ").strip()
    return flat[:limit - 1] + "\u2026" if len(flat) > limit else flat


def named(v: Any, field: str, members: List[dict]) -> Any:
    """An owner change holds a person's id; the row shows their name from the project's people."""
    if not field.endswith("owner_user_id") or not isinstance(v, str) or not v:
        return v
    m = next((x for x in members if x.get("id", "").lower() == v.lower()), None)
    return (m.get("name") or "?") if m else "?"


def verb(c: dict) -> str:
    if c["entity"] == "source":
        return "added" if c.get("old") is None else "removed" if c.get("new") is None else "changed"
    if c["entity"] == "item" and c["field"].endswith(".deleted"):
        return "removed"
    return "changed"


def row(c: dict, members: List[dict]) -> dict:
    """A history row for the window: the short old and new values, names for owners."""
    return dict(c, old_text=short(named(c.get("old"), c["field"], members)), new_text=short(named(c.get("new"), c["field"], members)))
