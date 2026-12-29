"""W15 (parity D13, PB-109): call series the PM puts together by hand, the Mac's CallSeriesBook and its picker.

Without an entry a series is the calls of one project with the same title (title key, letters and digits only). The
book adds a manual series (a name, the title keys whose calls still join by themselves, calls picked by hand) and calls
taken out ("alone"). A call is in one series at most, and a series and its calls always share the project. The book is
<support>/call-series.json, the same file and shape as on the Mac (Application Support/LiveTips/call-series.json).
Nothing is added without the PM's click; suggestions are only suggestions.

  python -m livetips_m0.call_series view --root <project> --file <call .md>  [--q <search>]
  python -m livetips_m0.call_series <create|add|take_out|rename> --root <project>   (JSON on stdin)
Prints JSON. `prep_request(root, title)` gives localprep's series keys (series_name, series_calls, series_open,
series_exclude) for the brief, as PrepRunner.seriesPrep does.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import List, Optional

from . import call_layout
from . import callinfo
from . import commitments as C

FILE = "call-series.json"
CALL_MD = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})-.+\.md$")
SKIP = (".notes.md", ".brief.md", ".named.md", ".agenda.md")


def support_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def title_key(title: str) -> str:
    """CallSeriesBook.titleKey: lower case, letters and digits only."""
    return re.sub(r"[\W_]", "", (title or "").lower())


# ---------- the book ----------

def load() -> dict:
    p = support_dir() / FILE
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"series": [], "alone": []}
    except (OSError, ValueError):
        try:                                     # as the Mac: an unreadable book is put aside, never overwritten
            p.replace(p.with_name("call-series.unreadable-%d.json" % int(time.time())))
        except OSError:
            pass
        return {"series": [], "alone": []}
    if not isinstance(b, dict):
        return {"series": [], "alone": []}
    series = [s for s in b.get("series") or [] if isinstance(s, dict) and s.get("id")]
    for s in series:
        s.setdefault("titles", []); s.setdefault("calls", []); s.setdefault("name", ""); s.setdefault("project", "")
    return {"series": series, "alone": [a for a in b.get("alone") or [] if isinstance(a, str)]}


def save(book: dict) -> None:
    d = support_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (FILE + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(book, f, ensure_ascii=False, indent=2)
    tmp.replace(d / FILE)


def alone_key(project: str, file: str) -> str:
    return project + "|" + C.call_key(file)


def is_alone(book: dict, file: str, project: str) -> bool:
    return alone_key(project, file) in book["alone"]


def manual(book: dict, file: str, title: str, project: str) -> Optional[dict]:
    """The manual series of a call: picked by hand, else by its title (unless the call was taken out)."""
    k = C.call_key(file)
    for s in book["series"]:
        if s["project"] == project and k in s["calls"]:
            return s
    if is_alone(book, file, project):
        return None
    return manual_by_title(book, title, project)


def manual_by_title(book: dict, title: str, project: str) -> Optional[dict]:
    t = title_key(title)
    if not t:
        return None
    return next((s for s in book["series"] if s["project"] == project and t in s["titles"]), None)


def by_id(book: dict, sid: str) -> Optional[dict]:
    return next((s for s in book["series"] if s["id"] == sid), None)


def create(book: dict, project: str, name: str, title: Optional[str], calls=(), sid: Optional[str] = None) -> dict:
    t = title_key(title or "")
    if t:                                        # a title belongs to one series of a project
        for s in book["series"]:
            if s["project"] == project:
                s["titles"] = [x for x in s["titles"] if x != t]
    s = {"id": sid or "s-" + uuid.uuid4().hex[:8], "project": project, "name": " ".join((name or "").split()),
         "titles": [t] if t else [], "calls": []}
    book["series"].append(s)
    for f in calls:
        add(book, f, s["id"])
    return s


def add(book: dict, file: str, sid: str) -> None:
    """Puts a call into a series: it leaves any other series and is no longer alone."""
    s = by_id(book, sid)
    if not s:
        return
    k, p = C.call_key(file), s["project"]
    for o in book["series"]:
        if o["project"] == p:
            o["calls"] = [x for x in o["calls"] if x != k]
    book["alone"] = [a for a in book["alone"] if a != p + "|" + k]
    s["calls"].append(k)


def take_out(book: dict, file: str, project: str) -> None:
    """Takes a call out of its series (manual or automatic): it stays alone until the PM picks it into one."""
    k = C.call_key(file)
    for o in book["series"]:
        if o["project"] == project:
            o["calls"] = [x for x in o["calls"] if x != k]
    if project + "|" + k not in book["alone"]:
        book["alone"].append(project + "|" + k)


def rename(book: dict, sid: str, name: str) -> None:
    n = " ".join((name or "").split())
    s = by_id(book, sid)
    if n and s:
        s["name"] = n


# ---------- the calls ----------

def calls(root) -> List[dict]:
    """Every call of the project (its live folder), newest first, one per call key."""
    out, seen = [], set()
    files = [p for p in call_layout.files(Path(root) / "live") if CALL_MD.match(p.name) and not p.name.endswith(SKIP)]
    for p in sorted(files, key=lambda p: p.name, reverse=True):
        k = C.call_key(str(p))
        if k in seen:
            continue
        seen.add(k)
        m = CALL_MD.match(p.name)
        try:
            title = callinfo.header(p).get("title") or ""
        except (OSError, ValueError):
            title = ""
        out.append({"id": p.name, "file": str(p), "key": k, "title": title or k[16:].replace("-", " "),
                    "date": "%s-%s-%s" % m.group(1, 2, 3), "time": "%s:%s" % m.group(4, 5)})
    return out


def members(book: dict, call: dict, project: str, everything: List[dict]) -> List[dict]:
    """The series of a saved call, newest first (the call itself included)."""
    s = manual(book, call["file"], call["title"], project)
    if s:
        return [c for c in everything if c["key"] in s["calls"] or
                (title_key(c["title"]) in s["titles"] and not is_alone(book, c["file"], project)
                 and _picked_elsewhere(book, c, project) in (None, s["id"]))]
    if is_alone(book, call["file"], project):
        return [call]
    return automatic(book, call["title"], project, everything)


def _picked_elsewhere(book: dict, c: dict, project: str) -> Optional[str]:
    return next((s["id"] for s in book["series"] if s["project"] == project and c["key"] in s["calls"]), None)


def automatic(book: dict, title: str, project: str, everything: List[dict]) -> List[dict]:
    """The calls of the project with that title that are not alone and not in a manual series."""
    t = title_key(title)
    return [c for c in everything if t and title_key(c["title"]) == t and not is_alone(book, c["file"], project)
            and _picked_elsewhere(book, c, project) is None and manual_by_title(book, c["title"], project) is None]


def candidates(everything: List[dict], excluding: set, q: str = "") -> List[dict]:
    q = (q or "").strip().lower()
    return [c for c in everything if c["key"] not in excluding and (not q or q in c["title"].lower() or q in c["date"])]


def suggested(cands: List[dict], titles: List[str], limit: int = 5) -> List[dict]:
    """Candidates with a similar title (CallSeriesBook.suggested; speaker names are not read on Windows yet)."""
    keys = [k for k in (title_key(t) for t in titles) if k]
    out = []
    for c in cands:
        k = title_key(c["title"])
        if (k and any(x == k or (min(len(x), len(k)) >= 4 and (x in k or k in x)) for x in keys)) or \
                any(C.similar(t, c["title"], 0.5) for t in titles):
            out.append(c)
        if len(out) >= limit:
            break
    return out


def _row(c: dict) -> dict:
    return {k: c[k] for k in ("id", "title", "date", "time")}


def view(root, file: str, q: str = "") -> dict:
    project = Path(root).name
    book = load()
    everything = calls(root)
    me = next((c for c in everything if c["id"] == Path(file).name or c["key"] == C.call_key(file)), None)
    if not me:
        return {"ok": False, "error": "This call is not in the project"}
    s = manual(book, me["file"], me["title"], project)
    mine = members(book, me, project, everything)
    keys = {c["key"] for c in mine}
    cands = candidates(everything, keys, q)
    sugg = suggested([c for c in candidates(everything, keys) if c["key"] != me["key"]],
                     [s["name"]] + [c["title"] for c in mine] if s else [c["title"] for c in mine])
    return {"ok": True, "project": project, "id": s["id"] if s else "", "name": s["name"] if s else me["title"],
            "manual": bool(s), "members": [_row(c) for c in mine], "suggested": [_row(c) for c in sugg],
            "earlier": [_row(c) for c in cands[:60]]}


def _ensure(book: dict, me: dict, project: str, everything: List[dict]) -> dict:
    """The manual series to change: the one the call is in, or a new one made from the call on the first change (by
    its title, so its automatic series comes along; a call taken out is picked by hand), as the Mac's picker."""
    s = manual(book, me["file"], me["title"], project)
    if s:
        return s
    alone = is_alone(book, me["file"], project)
    return create(book, project, me["title"], None if alone else me["title"], [me["file"]] if alone else [])


def act(root, op: str, body: dict) -> dict:
    project = Path(root).name
    book = load()
    everything = calls(root)
    find = lambda f: next((c for c in everything if c["id"] == Path(f or "").name), None)   # noqa: E731
    me = find(body.get("file"))
    if not me:
        return {"ok": False, "error": "This call is not in the project"}
    if op == "rename":
        rename(book, _ensure(book, me, project, everything)["id"], str(body.get("name") or ""))
    elif op == "add":
        other = find(body.get("call"))
        if not other:                            # calls of another project are never members
            return {"ok": False, "error": "That call is not in the project"}
        add(book, other["file"], _ensure(book, me, project, everything)["id"])
    elif op == "take_out":
        other = find(body.get("call")) or me
        if manual(book, me["file"], me["title"], project) is None and other["key"] != me["key"]:
            _ensure(book, me, project, everything)
        take_out(book, other["file"], project)
    else:
        return {"ok": False, "error": "Unknown series action"}
    save(book)
    return view(root, me["file"])


def prep_request(root, title: str, n: int = 3) -> dict:
    """localprep's series keys for a call still to come (PrepRunner.seriesPrep): {} when the book has nothing for the
    project, so the brief works exactly as before."""
    project = Path(root).name
    book = load()
    if not any(s["project"] == project for s in book["series"]) and not any(a.startswith(project + "|") for a in book["alone"]):
        return {}
    s = manual_by_title(book, title, project)
    if not s:
        ex = sorted({a.split("|", 1)[1] for a in book["alone"] if a.startswith(project + "|")} |
                    {k for o in book["series"] if o["project"] == project for k in o["calls"]})
        return {"series_exclude": ex}
    everything = calls(root)
    mine = [c for c in everything if c["key"] in s["calls"] or (title_key(c["title"]) in s["titles"]
            and not is_alone(book, c["file"], project) and _picked_elsewhere(book, c, project) in (None, s["id"]))]
    files = []
    for c in mine[:n]:
        named = call_layout.sidecar_of(c["file"], ".named.md")
        files.append(str(named) if named.exists() else c["file"])
    keys = {c["key"] for c in mine}
    items = [i for i in C.load_real(str(Path(root) / "live")) if i.get("status") == "open" and C.call_key(i.get("call", "")) in keys]
    open_lines = ["- %s: %s%s [%s]" % ("me" if i.get("mine") else (i.get("owner") or "them"), i.get("text", ""),
                                       " (due %s)" % i["due"] if i.get("due") else "", C.call_key(i.get("call", "")))
                  for i in items[:15]]
    return {"series_name": s["name"], "series_calls": files, "series_open": open_lines}


def _outcome(md: str) -> dict:
    """The decisions and the open questions a call left (the Mac's OutcomeCache, as call_stats.metrics reads them)."""
    from . import call_lists
    out = {"decisions": [], "questions": []}
    try:
        p = Path(md)
        out["decisions"] = [str(d.get("text") or "") for d in call_lists.read(p).get("decision_items") or [] if d.get("text")]
        sits = call_lists.situations(p)
        last = next((s for s in reversed(sits) if s.get("source") != "call_page"), sits[-1] if sits else {})
        out["questions"] = [str(a["what"]) for a in last.get("asks") or []
                            if isinstance(a, dict) and a.get("type") != "update" and a.get("unheard") is not True and a.get("what")]
    except (OSError, ValueError):
        pass
    return out


def _iso_time(s: str):
    try:
        return dt.datetime.fromisoformat(str(s or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def page(root, file: str) -> dict:
    """PB-450: the page of a series (the Mac's DaySeries): its name and project, what is left open (the promises not
    kept, the PM's first, then the questions the last call left), what changed since the call before (its decisions
    and what was closed after it), the past calls with their decisions, and the decisions in force (the project's
    decisions.md snapshot). Every number comes from the calls; nothing is written."""
    from . import agreement, decision_notion
    root = Path(root)
    project = root.name
    book = load()
    everything = calls(root)
    me = next((c for c in everything if c["id"] == Path(file).name or c["key"] == C.call_key(file)), None)
    if not me:
        return {"ok": False, "error": "This call is not in the project"}
    s = manual(book, me["file"], me["title"], project)
    mine = members(book, me, project, everything)             # newest first
    keys = {c["key"] for c in mine}
    started = {c["key"]: _iso_time("%sT%s:00" % (c["date"], c["time"])) for c in mine}
    outcomes = {c["key"]: _outcome(c["file"]) for c in mine}

    def minutes(c):
        from . import call_history
        try:
            m = (call_history.quality_of(Path(c["file"])) or {}).get("call", {}).get("minutes")
        except OSError:
            m = None
        return int(m) if isinstance(m, (int, float)) else None

    items = [i for i in agreement.project_items(root / "live") if i.get("status") != "dropped"
             and C.call_key(i.get("call", "")) in keys]
    left = []
    opened = sorted((i for i in items if i.get("status") == "open"),
                    key=lambda i: (0 if (i.get("owner") or "me").lower() == "me" else 1, i.get("created", "")))
    for i in opened:
        made = _iso_time(i.get("created"))
        n = sum(1 for c in mine if started[c["key"]] and made
                and started[c["key"]].replace(tzinfo=None) >= made.replace(tzinfo=None) - dt.timedelta(hours=1))
        src = next((c for c in mine if c["key"] == C.call_key(i.get("call", ""))), None)
        left.append({"id": "c" + i["id"], "text": i.get("text", ""), "who": "me" if (i.get("owner") or "me").lower() == "me" else i.get("owner", ""),
                     "due": i.get("due", ""), "n": max(1, n), "since": (i.get("created") or "")[:10], "call": src["id"] if src else ""})
    if mine:
        n, since = 1, mine[0]["date"]
        for q in outcomes[mine[0]["key"]]["questions"]:
            n, since = 1, mine[0]["date"]
            for c in mine[1:]:
                if not any(C.similar(o, q, 0.5) for o in outcomes[c["key"]]["questions"]):
                    break
                n, since = n + 1, c["date"]
            left.append({"id": "q" + q, "text": q, "who": "", "due": "", "n": n, "since": since, "call": mine[0]["id"], "question": True})
    changed = []
    if mine:
        for d in outcomes[mine[0]["key"]]["decisions"]:
            changed.append({"id": "d" + d, "text": d, "who": "", "kind": "decided", "call": mine[0]["id"]})
        before = started[mine[1]["key"]] if len(mine) > 1 else None
        if before:
            for i in items:
                done = _iso_time(i.get("done_at"))
                if i.get("status") == "done" and done and done.replace(tzinfo=None) > before.replace(tzinfo=None):
                    changed.append({"id": "x" + i["id"], "text": i.get("text", ""), "kind": "closed", "call": "",
                                    "who": "me" if (i.get("owner") or "me").lower() == "me" else i.get("owner", "")})
    past = [{"id": c["id"], "title": c["title"], "date": c["date"], "time": c["time"], "minutes": minutes(c),
             "decisions": outcomes[c["key"]]["decisions"]} for c in mine]
    force = []
    try:
        snap = root / "pacenote" / "decisions.md"
        force = [{"title": d["title"], "date": d["date"]} for d in decision_notion.parse_snapshot(snap.read_text(encoding="utf-8"))][:10]
    except OSError:
        pass
    return {"ok": True, "id": s["id"] if s else "", "name": (s["name"] if s else "") or me["title"], "project": project,
            "titles": sorted(({title_key(t) for t in (s or {}).get("titles", [])} | {title_key(c["title"]) for c in mine}) - {""}),
            "calls": past, "left": left, "changed": changed, "force": force}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["view", "page", "create", "add", "take_out", "rename"])
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--file", default="")
    ap.add_argument("--q", default="")
    a = ap.parse_args(argv)
    try:
        if a.op == "view":
            out = view(a.root, a.file, a.q)
        elif a.op == "page":
            out = page(a.root, a.file)
        else:
            body = json.loads(sys.stdin.read() or "{}")
            out = act(a.root, "add" if a.op == "create" else a.op, body if isinstance(body, dict) else {})
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": str(e)[:300]}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
