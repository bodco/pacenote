"""A held call for a client's call page, and a plain word search over a project's calls (Windows slice 3, rows E2 and
C6 of docs/parity.md). Files in, JSON out: no key, nothing sent, nothing written.

  python -m livetips_m0.call_history page --md <transcript>
      {"ok", "title", "start", "lines": [{"t", "who", "text"}], "tips": [{"t", "kind", "gist", "detail", "phrase"}],
       "quality": <the call's .quality.json or null>, "cut": true when the transcript was longer than the page shows,
       "lists": {"decisions": [{"t", "text", "by"}], "risks": [{"t", "text"}], "decisions_from", "risks_from"}}
      (the lists by call_lists' one rule; the call page edits them through livetips_m0.call_page_edit)
  python -m livetips_m0.call_history search --root <project folder> --q "<words>" [--k 20]
      {"ok", "hits": [{"id", "title", "date", "t", "text"}]}: the word match of the call memory (memory.word_passages,
      transcripts and their notes, rehearsals left out), best first; `id` is the transcript's file name.

The tips are the cards the PM saw, by the rule the local quality numbers count them with (quality.shown_cards), so the
page and the numbers agree. The Mac reads the same files in Swift (CallPage.swift); Windows reads them here.
"""
import argparse
import json
from pathlib import Path
from typing import List, Optional

from . import call_layout, call_lists, callinfo, memory, quality
from .oneshot import emit

MAX_LINES = 5000            # a three-hour call has about 3000 lines; more is a job for the folder
MAX_TIPS = 500
MAX_HITS = 50


def shown_tips(md: Path, rules: Optional[dict] = None) -> List[dict]:
    """The cards the PM saw in the call, once each, in the order they came."""
    r = rules or quality.load_rules()
    recs = quality.jl(call_layout.sidecar_of(md, ".tips.jsonl"))      # the file quality.compute counts
    out: List[dict] = []
    for c in quality.shown_cards(recs, r["shown_kinds"]):
        out.append({"t": str(c.get("t") or c.get("at") or ""), "kind": str(c.get("kind") or ""),
                    "gist": str(c.get("gist") or c.get("q") or ""), "detail": str(c.get("detail") or ""),
                    "phrase": str(c.get("phrase") or "")})
        if len(out) >= MAX_TIPS:
            break
    return out


def quality_of(md: Path) -> Optional[dict]:
    p = call_layout.sidecar_of(md, ".quality.json")
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def page(md: Path) -> dict:
    md = Path(md)
    if not md.is_file():
        return {"ok": False, "error": "transcript_missing"}
    head = callinfo.header(md)
    ls = callinfo.lines(md, max_chars=10 ** 9)
    lists = lists_of(md)
    return {"ok": True, "title": head["title"], "start": head["start"], "lines": ls[:MAX_LINES],
            "cut": len(ls) > MAX_LINES, "tips": shown_tips(md), "quality": quality_of(md), "lists": lists,
            "notes_shown": notes_shown(md, lists)}


def notes_shown(md: Path, lists: dict) -> Optional[str]:
    """PB-400: the notes the call page shows, without the sections its Decisions and Risks were read from (the page
    shows and edits those lists); None without notes."""
    p = call_lists.notes_path(md)
    try:
        text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
    except OSError:
        return None
    if text is None:
        return None
    return call_lists.notes_without_lists(text, lists.get("decisions_from", "none"), lists.get("risks_from", "none"))


def lists_of(md: Path) -> dict:
    """W15 (E2): the Decisions and Risks the call page shows and edits (CallLists, the PM's edit first)."""
    try:
        r = call_lists.read(md)
    except (OSError, ValueError):
        r = call_lists.resolve([], None)
    from .call_page_edit import agenda_of
    try:
        agenda = agenda_of(md)
    except OSError:
        agenda = []
    return {"decisions": r["decision_items"], "risks": r["risk_items"], "agenda": agenda, "tasks": r["tasks"],
            "decisions_from": r["decisions_from"], "risks_from": r["risks_from"]}


def search(root: Path, q: str, k: int = 20, also=()) -> dict:
    """Word search over the project's calls; `also` adds folders that hold more calls of it (G8: the temporary
    workspace of a project kept on the Pacenote server alone, where its calls wait for the upload)."""
    k = max(1, min(int(k), MAX_HITS))
    hits = []
    for p in memory.word_passages(Path(root), q, k=k, also=[Path(x) for x in also] or None):
        md = p["file"]
        hits.append({"id": md.name, "title": callinfo.header(md)["title"], "date": md.name[:10], "t": p["t"],
                     "text": p["text"][:600]})
    return {"ok": True, "hits": hits}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pg = sub.add_parser("page")
    pg.add_argument("--md", required=True, type=Path)
    se = sub.add_parser("search")
    se.add_argument("--root", required=True, type=Path)
    se.add_argument("--q", required=True)
    se.add_argument("--k", type=int, default=20)
    se.add_argument("--also", action="append", type=Path, default=[])
    a = ap.parse_args(argv)
    try:
        emit(page(a.md) if a.cmd == "page" else search(a.root, a.q, a.k, a.also))
    except Exception as e:  # noqa: BLE001
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
