"""The commitments register for a client without Swift (the Windows client, W15; parity B14 and E4): Home's On you
and what others promised you, read and ticked by the same fold the Mac and the tips engine use
(livetips_m0.commitments, rules/commitments.yaml). A call writes its register next to its transcript (live/ for a flat
call, its call folder live/<date>-<slug>/ otherwise, as on main), so the list reads every register of the project the
way the agreement check does (agreement.project_items: one item per id, a close in any copy wins, copies of one
agreement merged). A tick appends an op line to every register that holds the item, so each file keeps its history.
Rehearsals never show.

  python -m livetips_m0.register_view list --folder <project>/live
      -> {"ok", "mine": [item], "theirs": [item], "done": [item]}   item: {"id", "text", "owner", "due", "call",
         "created", "status", "proposal"}
  python -m livetips_m0.register_view done|reopen|drop|agree --folder <project>/live --id <item id>
      -> the list again
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import agreement, call_layout, commitments
from .oneshot import emit

OPS = ("done", "reopen", "drop", "agree")
MAX_OPEN = 50
MAX_DONE = 10


def _item(i: dict) -> dict:
    return {"id": i["id"], "text": i.get("text", ""), "owner": i.get("owner") or "me", "due": i.get("due", ""),
            "call": i.get("call", ""), "created": i.get("created", ""), "status": i.get("status", ""),
            "proposal": i.get("status") == "proposal",
            "notion_page": i.get("notion_page", ""), "crm_task": i.get("crm_task", "")}   # E4: shown once, as its task


def registers(folder) -> list:
    """<project>/live and its call folders (rehearsals left out), the folders that may hold a commitments.jsonl."""
    live = Path(folder)
    out = [live]
    try:
        out += sorted(p for p in live.iterdir() if p.is_dir() and agreement.CALL_FOLDER_RX.match(p.name)
                      and call_layout.is_call_folder(p))
    except OSError:
        pass
    return out


def view(folder) -> dict:
    items = agreement.project_items(folder)
    live = sorted((i for i in items if i.get("status") in commitments.LIVE), key=lambda i: commitments._neg(i.get("created", "")))
    done = sorted((i for i in items if i.get("status") == "done"), key=lambda i: commitments._neg(i.get("done_at", "")))
    mine = [_item(i) for i in live if (i.get("owner") or "me").lower() == "me"][:MAX_OPEN]
    theirs = [_item(i) for i in live if (i.get("owner") or "me").lower() != "me"][:MAX_OPEN]
    return {"ok": True, "mine": mine, "theirs": theirs, "done": [_item(i) for i in done[:MAX_DONE]]}


def act(folder, op: str, cid: str) -> dict:
    if op not in OPS:
        raise ValueError(f"unknown op {op}")
    held = []
    for f in registers(folder):
        try:
            if any(cid == i["id"] or cid in (i.get("ids") or []) for i in commitments.load_real(f)):
                held.append(f)
        except (OSError, ValueError):
            continue
    if not held:
        raise ValueError("no such item")
    for f in held:
        commitments.mark(f, cid, op, "manual")
    return view(folder)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("list",) + OPS)
    ap.add_argument("--folder", required=True, type=Path)
    ap.add_argument("--id", default="")
    a = ap.parse_args(argv)
    try:
        emit(view(a.folder) if a.op == "list" else act(a.folder, a.op, a.id))
    except (ValueError, OSError) as e:
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
