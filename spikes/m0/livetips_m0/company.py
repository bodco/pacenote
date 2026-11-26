"""PB-118 (SX9, sales pilot 25.11): the Company playbook, an organization's own knowledge for HELP NOW and tips.

One folder per organization on this Mac (the app keeps it in Application Support/Pacenote/company/<org>): the
company's site pages (read with Research this website, G6, into web/<site>), case studies, services and standard
answers. It is added once and every call of that organization searches it; nothing is read from the internet
during a call (the site is read only from Settings, never while a call is being recorded).

Rules:
- Org-wide, never client evidence: the playbook is searched on its own, with no client scope (PB-70/PB-73 scope
  rules are for the project's client folders; a case study naming a client is the company's public knowledge), and
  its passages go to the model under their own heading, never mixed into PROJECT PASSAGES, the evidence store
  (GraphRAG) or the Meeting Sheet.
- The playbook folder is never searched as a project folder (the engine drops it from the project roots).
- No evidence: the block tells the model to say plainly that there is no evidence for a company claim (a case, a
  client, a rate, a service, a number) and never to invent one; the fallback card says the same.

    playbook_dir(cfg) -> str or ""                       the call's playbook folder (cfg company_playbook.dir)
    search(dir, question, queries, k, budget, max_s)     passages, src "Company playbook › <file>"
    block(snips, configured) -> str                      the text the tip and HELP NOW events get
CLI: python -m livetips_m0.company init --dir D | list --dir D | search --dir D --q TEXT
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

LABEL = "Company playbook"
SEP = " › "
SUBDIRS = ("cases", "services", "web")
ANSWERS = "answers.md"

NO_INVENT = ("Never state a company fact (a case, a client, a rate, a service, a number, a team size) that is not "
             "written in this context; when the question needs one and nothing here holds it, say plainly that there "
             "is no evidence for it instead of a claim. This limits company claims only; every other output rule stays.")

HEADER = ("COMPANY PLAYBOOK (our own organization's knowledge: site pages, case studies, services, rates, standard "
          "answers; org-wide, about us, never about this client). Facts about our company come only from here, the "
          "brief or the cards; cite the file in note. These passages were matched by words and may not answer the "
          "question. " + NO_INVENT + "\n")

NO_EVIDENCE = "COMPANY PLAYBOOK: nothing in it matches this question. " + NO_INVENT

README = """# Company playbook

What Pacenote may say about your company during every call of this organization: HELP NOW, typed questions and
live tips look here before they say there is no data. Nothing here is read from the internet during a call.

- `answers.md`: standard answers. One `## question or topic` per answer, the answer below it.
- `cases/`: case studies, one file each (what the client needed, what you did, the result in numbers).
- `services/`: what you offer, rates, terms.
- `web/`: pages of your site, read with Settings > AI > Company playbook > Read website.

Put here only what you would show any client: this folder is shared by every call of the organization and is never
filtered by client. Text files (.md, .txt) are searched.
"""

# no claim in the template: a fresh answers.md must never give the model a company fact (the format is in the README)
ANSWERS_TEMPLATE = ""


def playbook_dir(cfg: Optional[dict]) -> str:
    """The call's playbook folder (the app sends company_playbook.dir), "" when none or not a folder."""
    pb = (cfg or {}).get("company_playbook")
    d = pb.get("dir") if isinstance(pb, dict) else None
    if isinstance(d, str) and d and Path(d).expanduser().is_dir():
        return str(Path(d).expanduser())
    return ""


def inside(path: str, folder: str) -> bool:
    """True when path is the folder or inside it (resolved), so a project root never brings the playbook in."""
    if not path or not folder:
        return False
    try:
        a, b = os.path.realpath(os.path.expanduser(path)), os.path.realpath(os.path.expanduser(folder))
    except OSError:
        return False
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def init(folder: str) -> str:
    """Creates the folder with its README, answers.md and the three subfolders; existing files are never touched."""
    root = Path(folder).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (root / sub).mkdir(exist_ok=True)
    for name, text in (("README.md", README), (ANSWERS, ANSWERS_TEMPLATE)):
        p = root / name
        if not p.exists():
            p.write_text(text, encoding="utf-8")
    return str(root)


def files(folder: str) -> List[str]:
    """The searchable files of the playbook (relative paths), without its README."""
    if not folder or not Path(folder).is_dir():
        return []
    from .sheet.lookup import walk_files
    root = Path(folder)
    return [str(p.relative_to(root)) for p in walk_files(root, max_files=2000) if p.name != "README.md"]


def search(folder: str, question: str, queries=(), k: int = 4, budget_chars: int = 4000,
           max_seconds: float = 0.5) -> List[dict]:
    """The playbook's best passages for the question: no client scope (org-wide), src "Company playbook › <file>".
    Read from this Mac only; never a network request."""
    if not folder or not (question or "").strip() or not Path(folder).is_dir():
        return []
    from .sheet import lookup
    try:
        hits = lookup.snippets(question, sheet=None, roots=[folder], k=k + 2, queries=list(queries or []),
                               budget_chars=budget_chars, max_seconds=max_seconds, scope={})
    except Exception:  # noqa: BLE001  (the call goes on without the playbook)
        return []
    out = []
    for h in hits:
        if Path(str(h.get("path") or "")).name == "README.md":
            continue
        out.append(dict(h, src=LABEL + SEP + str(h.get("src") or "")))
        if len(out) >= k:
            break
    return out


def block(snips: List[dict], configured: bool) -> str:
    """The event text: the passages under the COMPANY PLAYBOOK heading, or the plain no-evidence rule. "" when this
    organization has no playbook (nothing changes then)."""
    if not configured:
        return ""
    if not snips:
        return NO_EVIDENCE
    rows = ["[{}{}]\n{}".format(s.get("src") or LABEL, ", " + s["date"] if s.get("date") else "", s.get("text") or "")
            for s in snips]
    return HEADER + "\n\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.company")
    ap.add_argument("command", choices=("init", "list", "search"))
    ap.add_argument("--dir", required=True)
    ap.add_argument("--q", default="")
    a = ap.parse_args(argv)
    if a.command == "init":
        out = {"ok": True, "dir": init(a.dir)}
    elif a.command == "list":
        out = {"ok": True, "files": files(a.dir)}
    else:
        out = {"ok": True, "passages": search(a.dir, a.q)}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
