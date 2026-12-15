"""PB-247: the one-time cleanup of rehearsal records written into the projects' memory before the fix.

  python -m livetips_m0.rehearsal_cleanup --root <project folder> [--root ...] [--show-text]
      lists, by rehearsal call id, what is still in each project's memory (changes nothing)
  python -m livetips_m0.rehearsal_cleanup --root <project folder> --apply --owner-ok
      removes exactly what the listing shows; only after the owner's OK, both flags are required

What it lists and removes:
  - register: items a rehearsal added to the project's live/commitments.jsonl or to a call folder's own register.
    Removed the way a deleted call leaves its register (CommitmentRegister.removeCall, PB-6): an op "move" per item
    with an empty "to" and reason "rehearsal", append only; nothing is rewritten.
  - decisions: the rows of a rehearsal's <stem>.decision-register.json (its file is written back as an empty list).
Already isolated without a cleanup (read filters): the search index, the evidence store (a rehearsal's sources are
excluded on its next pass), the previous calls of a preparation, the digest. Not reached from here: the Notion
Decisions DB and the server copy of a call; the listing says so.
Prints JSON. Never prints a transcript; an item's text only with --show-text.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import call_layout
from . import commitments as CM
from . import rehearsal_memory as RM

NOT_REACHED = ["Notion Decisions DB rows added from a rehearsal (check the Decisions DB by the call's date)",
               "the server copy of a rehearsal call (Account > calls)"]


def _registers(live: Path) -> list:
    out = [live] if (live / "commitments.jsonl").exists() else []
    try:
        out += sorted(p for p in live.iterdir() if p.is_dir() and call_layout.is_call_folder(p)
                      and (p / "commitments.jsonl").exists())
    except OSError:
        pass
    return out


def _register_items(folder: Path) -> list:
    """The live items of this register a rehearsal added (by the call of their add event)."""
    events = CM.read_events(folder)
    gone = {str(e.get("id")) for e in events if e.get("op") == "move"}
    items = []
    for e in events:
        cid = str(e.get("id") or "")
        if e.get("op") == "add" and cid and cid not in gone and RM.is_rehearsal(str(e.get("call") or "")):
            items.append({"id": cid, "call": CM.call_key(str(e.get("call"))), "text": str(e.get("text") or "")})
            gone.add(cid)
    return items


def _decision_files(live: Path) -> list:
    out = []
    for p in sorted(live.rglob("*.decision-register.json")):
        if RM.is_rehearsal(p):
            try:
                rows = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(rows, list) and rows:
                out.append({"path": str(p), "call": p.name.split(".")[0], "rows": rows})
    return out


def scan(root) -> dict:
    """What a rehearsal left in one project's memory (read only)."""
    live = Path(root) / "live"
    regs = [{"register": str(f / "commitments.jsonl"), "items": _register_items(f)} for f in _registers(live)]
    return {"project": str(root), "registers": [r for r in regs if r["items"]], "decisions": _decision_files(live)}


def apply(found: dict) -> dict:
    """Removes what scan() found. Append-only for the registers; returns the counts."""
    n_items = n_rows = 0
    for r in found["registers"]:
        folder = Path(r["register"]).parent
        CM.append(folder, [{"op": "move", "id": it["id"], "to": "", "reason": "rehearsal", "at": CM.now_iso()}
                           for it in r["items"]])
        n_items += len(r["items"])
    for d in found["decisions"]:
        p = Path(d["path"])
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("[]\n", encoding="utf-8")
        os.replace(tmp, p)
        n_rows += len(d["rows"])
    return {"items_removed": n_items, "decision_rows_removed": n_rows}


def _public(found: dict, show_text: bool) -> dict:
    regs = [{"register": r["register"], "count": len(r["items"]),
             "items": [{k: v for k, v in it.items() if show_text or k != "text"} for it in r["items"]]}
            for r in found["registers"]]
    decs = [{"path": d["path"], "call": d["call"], "count": len(d["rows"]),
             **({"rows": [str(x.get("decision") or "") for x in d["rows"]]} if show_text else {})}
            for d in found["decisions"]]
    return {"project": found["project"], "registers": regs, "decisions": decs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="List (default) or remove rehearsal records in the projects' memory.")
    ap.add_argument("--root", action="append", required=True, help="a project folder (the one with live/)")
    ap.add_argument("--apply", action="store_true", help="remove what the listing shows (needs --owner-ok too)")
    ap.add_argument("--owner-ok", action="store_true", help="the owner approved this exact listing")
    ap.add_argument("--show-text", action="store_true", help="show the items' text in the listing")
    a = ap.parse_args(argv)
    if a.apply and not a.owner_ok:
        print(json.dumps({"ok": False, "error": "--apply needs --owner-ok: run the listing first and get the owner's OK"}))
        return 2
    found = [scan(r) for r in a.root]
    out = {"ok": True, "applied": False, "projects": [_public(f, a.show_text) for f in found], "not_reached": NOT_REACHED}
    if a.apply:
        out["applied"] = True
        out["result"] = [dict(apply(f), project=f["project"]) for f in found]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
