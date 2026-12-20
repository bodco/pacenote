"""The call page's row-by-row edit for a client without Swift (the Windows client, W15; parity E2). The Mac's twin is
LiveTips/CallPageEdit.swift `save`: an edit appends a new call picture ("situation") line to the call's tips file with
`source: call_page` and `lists` naming the edited list, so the file keeps its history and call_lists takes the PM's
edit first for that list only (an edit that leaves a list empty counts: the PM removed everything on purpose).
Tasks are not here: they are edited in the commitments register (L4).

  python -m livetips_m0.call_page_edit --md <transcript>   (stdin: {"list": "decisions"|"risks", "items": [...]})
      -> {"ok": true, "lists": <call_history.lists_of>}
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import call_lists
from .oneshot import emit

LISTS = ("decisions", "risks")
MAX_ITEMS = 100
MAX_TEXT = 1000


def _clean(v) -> str:
    return (v if isinstance(v, str) else "").replace(chr(0x2014), "-").strip()[:MAX_TEXT]


def tips_file(md: Path) -> Path:
    """The tips file that holds the call picture (CallPageEdit.tipsFile): the first that exists, else the app's."""
    paths = call_lists.tips_paths(md)
    return next((p for p in paths if p.exists()), paths[0])


def last_situation(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for ln in reversed(text.splitlines()):
        if "situation" not in ln:
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("kind") == "situation":
            return o
    return {}


def save(md: Path, name: str, items, now: str | None = None) -> dict:
    """One list replaced by the PM's rows. Decisions keep the owner a decision with the same text has now; the other
    list and the asks of the last picture stay as they are."""
    md = Path(md)
    if name not in LISTS:
        raise ValueError(f"unknown list {name}")
    if not md.is_file():
        raise ValueError("transcript_missing")
    rows = []
    for it in (items if isinstance(items, list) else [])[:MAX_ITEMS]:
        text = _clean(it.get("text") if isinstance(it, dict) else it)
        if text:
            rows.append({"text": text, "by": _clean(it.get("by")) if isinstance(it, dict) else ""})
    path = tips_file(md)
    o = dict(last_situation(path))
    o["kind"] = "situation"
    if name == "decisions":
        known = {i["text"].lower(): i["by"] for i in call_lists.read(md)["decision_items"] if i.get("by")}
        o["decisions"] = [r["text"] for r in rows]
        by = [r["by"] or known.get(r["text"].lower(), "") for r in rows]
        if any(by):
            o["decision_owners"] = by
        else:
            o.pop("decision_owners", None)
    else:
        o["risks"] = [{"what": r["text"]} for r in rows]
    o["edited"] = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    o["source"] = "call_page"
    o["lists"] = [name]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n")
    from .call_history import lists_of
    return {"ok": True, "lists": lists_of(md)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, type=Path)
    a = ap.parse_args(argv)
    try:
        body = json.loads(sys.stdin.read() or "{}")
        emit(save(a.md, str(body.get("list") or ""), body.get("items")))
    except (ValueError, OSError) as e:
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
