"""The call page's row-by-row edit for a client without Swift (the Windows client, W15; parity E2). The Mac's twin is
LiveTips/CallPageEdit.swift `save`: an edit appends a new call picture ("situation") line to the call's tips file with
`source: call_page` and `lists` naming the edited list, so the file keeps its history and call_lists takes the PM's
edit first for that list only (an edit that leaves a list empty counts: the PM removed everything on purpose).
Tasks are not here: they are edited in the commitments register (L4).
The agenda (the Mac's CallPageEdit.saveAgenda, HomeData.agenda): a new agenda line `kind: agenda, final: true,
source: call_page` with every item and its state (todo, now, done, skip), the last agenda line is the call's agenda.

  python -m livetips_m0.call_page_edit --md <transcript>
      (stdin: {"list": "decisions"|"risks"|"agenda", "items": [...]}) -> {"ok": true, "lists": <call_history.lists_of>}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import call_layout, call_lists
from .oneshot import emit

LISTS = ("decisions", "risks")
AGENDA_STATES = ("todo", "now", "raised", "done", "skip")
MAX_ITEMS = 100
MAX_TEXT = 2000         # the server's own limit of an item's text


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


def _add_line(path: Path, line: str) -> None:
    """One line at the end of the call's tips file. In the read-only copy of a project on the server (M3) Windows refuses
    an append, so the whole file is replaced as the app's own write (call_layout.replace_service)."""
    if path.exists() and not os.access(path, os.W_OK) and call_layout.is_service(path):
        tmp = path.with_name("{}.{}.tmp".format(path.name, os.getpid()))
        try:
            tmp.write_bytes(path.read_bytes() + line.encode("utf-8"))
            call_layout.replace_service(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(line)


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
    _add_line(path, json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n")
    from .call_history import lists_of
    return {"ok": True, "lists": lists_of(md)}


def agenda_of(md) -> list:
    """The call's agenda (HomeData.agenda): the last agenda line of the first tips file that has one."""
    for p in call_lists.tips_paths(Path(md)):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for ln in reversed(text.splitlines()):
            if '"agenda"' not in ln:
                continue
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("kind") != "agenda" or not isinstance(o.get("items"), list):
                continue
            out = []
            for d in o["items"]:
                if isinstance(d, dict) and isinstance(d.get("text"), str) and d["text"]:
                    st = d.get("state") if isinstance(d.get("state"), str) else ("done" if d.get("done") is True else "now" if d.get("cur") is True else "todo")
                    out.append({"text": d["text"], "state": st})
            return out
    return []


def save_agenda(md: Path, items, now: str | None = None) -> dict:
    """The PM's agenda replaces the call's (CallPageEdit.saveAgenda): text without em dashes, empty rows dropped."""
    md = Path(md)
    if not md.is_file():
        raise ValueError("transcript_missing")
    rows = []
    for it in (items if isinstance(items, list) else [])[:MAX_ITEMS]:
        text = _clean(it.get("text") if isinstance(it, dict) else it)
        if not text:
            continue
        st = it.get("state") if isinstance(it, dict) else "todo"
        st = st if st in AGENDA_STATES else "todo"
        rows.append({"text": text, "state": st, "done": st == "done", "cur": st == "now"})
    o = {"kind": "agenda", "final": True, "items": rows, "source": "call_page",
         "edited": now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    path = tips_file(md)
    path.parent.mkdir(parents=True, exist_ok=True)
    _add_line(path, json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n")
    from .call_history import lists_of
    return {"ok": True, "lists": lists_of(md)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, type=Path)
    a = ap.parse_args(argv)
    try:
        body = json.loads(sys.stdin.read() or "{}")
        name = str(body.get("list") or "")
        emit(save_agenda(a.md, body.get("items")) if name == "agenda" else save(a.md, name, body.get("items")))
    except (ValueError, OSError) as e:
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
