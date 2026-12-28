"""A call's preparation for a client without the Mac's PrepRunner (the Windows shell, parity row D3, slice 2).

The Mac app builds the packed request in Swift (PrepRunner.start: the fields below, the base name
<project>/live/<date>-<slug>/prep-<date-time>-<slug>) and runs `python -m livetips_m0.apiprep --request` when it has
the Claude API key and no Claude Code. This module does the same request in the core, so the Windows shell only
starts it with the key in the child's environment (ANTHROPIC_API_KEY), and it adopts the chosen preparation into the
call the way CallEngine.adoptPrep copies a preparation picked in Start call: each file of the base next to the
call's transcript, never over a file the call already has.

  python -m livetips_m0.prepcall prepare --project <dir> --title <t> --langs en,uk --skill <dir> --state <dir>
                                         [--context-file <f>] [--model <id>]
  python -m livetips_m0.prepcall adopt --base <prep base> --transcript <call .md>

Each prints JSON lines; the last one is the result ({"prepared": ...} or {"adopted": [...]}).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import sys
from pathlib import Path

from . import call_layout
from . import call_series

# The files of a preparation the call takes (CallEngine.adoptPrep's list, without the CRM link: H2 never by name).
CONTEXT_CAP = 20_000         # the PM's call context, as the Start call field holds it


def slugify(s: str) -> str:
    """The recorder's slug (transcriber.slugify), so the preparation lands in the folder of the call it is for."""
    s = re.sub(r"[^\w\s-]", "", s or "", flags=re.UNICODE).strip().lower()
    return re.sub(r"[\s_]+", "-", s)[:60] or "meeting"


def base_for(project_dir, title: str, when: dt.datetime) -> Path:
    """<project>/live/<YYYY-MM-DD>-<slug>/prep-<YYYY-MM-DD-HHMM>-<slug> (PrepRunner: call folders)."""
    slug = slugify(title)
    folder = call_layout.folder(Path(project_dir) / "live", f"{when:%Y-%m-%d}", slug, create=True)
    return folder / f"prep-{when:%Y-%m-%d-%H%M}-{slug}"


def langs_of(text: str) -> list:
    out = []
    for code in (text or "").split(","):
        c = code.strip().lower()
        if 2 <= len(c) <= 3 and c.isalpha() and c not in out:
            out.append(c)
    return out or ["en"]


def request(project_dir, title: str, when: dt.datetime, langs: list, context: str, skill: str, model: str) -> dict:
    """The packed request the Mac app writes to state/localprep-request.json (PrepRunner.start), for one project
    folder: no project registry, no config, no Notion mirror besides <project>/_notion, no lt (no digest, no check)."""
    root = str(Path(project_dir))
    base = base_for(project_dir, title, when)
    return {
        "title": " ".join((title or "").split())[:200], "when": f"{when:%Y-%m-%d %H:%M}",
        "project_name": Path(root).name, "root": root, "config": "", "audience": "auto", "call_type": "auto",
        "languages": langs, "context": (context or "")[:CONTEXT_CAP], "files": [], "folders": [],
        "live": str(Path(root) / "live"), "notion": [str(Path(root) / "_notion")], "skill": skill, "base": str(base),
        "model": model, "use_project_folder": True, "brief_lang": langs[0],
        **call_series.prep_request(root, title),     # W15 (D13): a series the PM put together by hand
    }


def _last_json(text: str) -> dict:
    for line in reversed((text or "").splitlines()):
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict):
            return v
    return {}


class _Tee(io.TextIOBase):
    """The progress lines go on to the shell as they come and are kept for the result."""

    def __init__(self, keep, out):
        self.keep, self.out = keep, out

    def write(self, s):
        self.keep.write(s)
        return self.out.write(s)

    def flush(self):
        self.out.flush()


def prepare(req: dict, state_dir, run=None) -> dict:
    """Runs the Claude API way (apiprep) on `req`; its progress lines go to stdout as they come. Returns the result
    with the base and the brief's path when the brief was written."""
    from . import apiprep
    state = Path(state_dir)
    state.mkdir(parents=True, exist_ok=True)
    path = state / "localprep-request.json"
    path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(_Tee(buf, sys.stdout)):
        code = (run or apiprep.main)(["--request", str(path)])
    res = _last_json(buf.getvalue())
    brief = call_layout.sidecar(req["base"], ".brief.md")
    ok = code == 0 and bool(res.get("ok")) and brief.exists()
    out = {"prepared": ok, "base": req["base"], "brief": str(brief) if ok else None,
           "error": None if ok else (res.get("error") or "the preparation wrote no brief"),
           "cost_usd": res.get("cost_usd"), "duration_s": res.get("duration_s")}
    return out


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def adopt(base, transcript, root=None) -> list:
    """Copies each file of the preparation `base` next to the call's transcript (CallEngine.adoptPrep, a prep chosen
    in Start call). Only a prep-* base in the same project's live folder as the call; an existing file of the call
    is never replaced. Returns the suffixes copied. G8 (M2): a call recorded in the temporary workspace takes a
    preparation of its project's own folder too, when the shell names that folder (`root`)."""
    base, md = Path(str(base)), Path(str(transcript))
    if not base.name.startswith("prep-") or not md.name.endswith(".md"):
        return []
    live = call_layout.live_folder(md)
    if not _inside(base.parent, live) and not (root and _inside(base.parent, Path(str(root)) / "live")):
        return []
    stem = str(md)[:-3]
    done = []
    # the list is written out here so the SX3 suffix scan (sx3/classify.py) can read each one
    for ext in (".brief.md", ".cards.json", ".facts.json", ".outline.json", ".slides.json", ".deck.json", ".sheet.json",
                ".prompts.json", ".prep-usage.json"):
        src = call_layout.sidecar(base, ext)
        if not src.exists():
            continue
        dst = call_layout.sidecar_mk(stem, ext)
        if dst.exists():
            continue
        tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
        done.append(ext)
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.prepcall")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--project", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--langs", default="en")
    p.add_argument("--skill", default="")
    p.add_argument("--state", required=True)
    p.add_argument("--context-file", default="")
    p.add_argument("--model", default="")
    a = sub.add_parser("adopt")
    a.add_argument("--base", required=True)
    a.add_argument("--transcript", required=True)
    a.add_argument("--root", default="")
    args = ap.parse_args(argv)
    if args.cmd == "adopt":
        print(json.dumps({"adopted": adopt(args.base, args.transcript, root=args.root or None)}), flush=True)
        return 0
    if not args.title.strip():
        print(json.dumps({"prepared": False, "error": "Give the call a title"}), flush=True)
        return 1
    context = ""
    if args.context_file:
        try:
            context = Path(args.context_file).read_text(encoding="utf-8")
        except OSError:
            context = ""
    req = request(args.project, args.title, dt.datetime.now(), langs_of(args.langs), context, args.skill, args.model)
    res = prepare(req, args.state)
    print(json.dumps(res, ensure_ascii=False), flush=True)
    return 0 if res["prepared"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
