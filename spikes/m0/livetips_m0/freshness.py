"""Brief freshness and the preparation's own text (parity row D6), re-homed from the Mac's Swift (LiveTips/Freshness.swift,
PacenoteCalls BriefFreshness.swift, LiveTips/PrepDoc.swift) for a client without them. The rules are rules/freshness.json.

  check(base, roots, call_day, now)   {prepared_at, age: {n, unit}, changes, files, stale}; nothing runs by itself
  snapshot(base, extra, refresh_of)   <base>.prep.json after a preparation or a refresh (not after a reused sheet)
  save_brief(base, text, support)     the PM's correction: .brief.orig.md kept once, the brief replaced atomically, one
                                      brief_edit line in <support>/edits.jsonl (the lines removed and added)
  toggle(base, line)                  a checklist line `- [ ]` / `- [x]` flipped, nothing logged

  python -m livetips_m0.freshness check --base <prep base> --roots <dir>[,<dir>...] [--call-day YYYY-MM-DD]
  python -m livetips_m0.freshness save  --base <prep base> --text-file <f> --support <dir>
  python -m livetips_m0.freshness toggle --base <prep base> --line <n>
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

from . import call_layout

RULES_FILE = Path(__file__).resolve().parents[3] / "rules" / "freshness.json"
DEFAULTS = {"ignore": ["live/", ".livetips-index/", ".git/", "node_modules/", ".DS_Store", "Tools/"],
            "ignore_hidden": True, "max_files_scanned": 4000, "stale_after_hours": 24}
EDIT_LINES, EDIT_CHARS = 40, 300


def rules(path=None) -> dict:
    out = dict(DEFAULTS)
    try:
        raw = json.loads(Path(path or RULES_FILE).read_text(encoding="utf-8"))
        for k in DEFAULTS:
            if k in raw:
                out[k] = raw[k]
    except (OSError, ValueError):
        pass
    return out


def brief_path(base) -> Path:
    return call_layout.sidecar(base, ".brief.md")


def prepared_at(base):
    """prepared_at of <base>.prep.json, else the brief's creation time (an edit does not make a brief fresh)."""
    snap = call_layout.sidecar(base, ".prep.json")
    try:
        v = json.loads(snap.read_text(encoding="utf-8")).get("prepared_at")
        if v:
            t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            return t.timestamp()
    except (OSError, ValueError, AttributeError):
        pass
    b = brief_path(base)
    try:
        st = b.stat()
    except OSError:
        return None
    born = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else None)
    return born or st.st_mtime


def changes(since: float, roots, r: dict) -> list:
    """Files under the roots changed after `since`, newest first; each file once; the scan stops past max files."""
    ignore = set(r["ignore"])
    skip_dirs = {x.rstrip("/") for x in ignore if x.endswith("/")}
    skip_files = {x for x in ignore if not x.endswith("/")}
    seen, out, scanned = set(), [], 0
    limit = int(r["max_files_scanned"])
    for root in roots:
        if not root or root in seen:
            continue
        seen.add(root)
        p = Path(root)
        if p.is_file():
            try:
                if p.stat().st_mtime > since:
                    out.append((p.stat().st_mtime, str(p)))
            except OSError:
                pass
            continue
        if not p.is_dir():
            continue
        stop = False
        for d, dirs, files in os.walk(p):
            dirs[:] = [x for x in dirs if x not in skip_dirs and not (r["ignore_hidden"] and x.startswith("."))]
            for f in files:
                if f in skip_files or (r["ignore_hidden"] and f.startswith(".")):
                    continue
                scanned += 1
                if scanned > limit:
                    stop = True
                    break
                fp = os.path.join(d, f)
                try:
                    m = os.path.getmtime(fp)
                except OSError:
                    continue
                if m > since and fp not in {x[1] for x in out}:
                    out.append((m, fp))
            if stop:
                break
    out.sort(reverse=True)
    return [f for _, f in out]


def age(seconds: float) -> dict:
    s = max(0, int(seconds))
    if s >= 2 * 86400:
        return {"n": s // 86400, "unit": "days"}
    if s >= 3600:
        return {"n": s // 3600, "unit": "h"}
    return {"n": max(1, s // 60), "unit": "min"}


def check(base, roots, call_day: str = "", now: float | None = None, r: dict | None = None) -> dict:
    r = r or rules()
    t = prepared_at(base)
    if t is None:
        return {"prepared_at": None, "stale": False, "changes": 0, "files": [], "age": None}
    now = now if now is not None else dt.datetime.now().timestamp()
    files = changes(t, roots, r)
    made_day = dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d")
    old = now - t > float(r["stale_after_hours"]) * 3600 and (not call_day or call_day != made_day)
    return {"prepared_at": dt.datetime.fromtimestamp(t).isoformat(timespec="seconds"), "age": age(now - t),
            "changes": len(files), "files": files[:30], "stale": bool(files) or old}


def snapshot(base, extra: dict | None = None, refresh_of: str = "", now: dt.datetime | None = None) -> Path:
    when = (now or dt.datetime.now().astimezone()).isoformat(timespec="seconds")
    obj = {"prepared_at": when, "by": "app", "refresh_of": refresh_of or ""}
    for k, v in (extra or {}).items():
        if v is not None and k not in obj:
            obj[k] = v
    p = call_layout.sidecar_mk(base, ".prep.json")
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _write(p: Path, text: str):
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, p)


def _lines(text: str) -> list:
    return [x.strip()[:EDIT_CHARS] for x in (text or "").splitlines() if x.strip()]


def title_of(text: str) -> str:
    for line in (text or "").splitlines():
        if "Live Brief:" in line:
            t = line.split("Live Brief:", 1)[1].split(" (prep", 1)[0].strip()
            return t or "Call"
    return "Call"


def save_brief(base, text: str, support, now: dt.datetime | None = None) -> dict:
    """PrepDoc.save: nothing is written when the text is the same."""
    b = brief_path(base)
    old = b.read_text(encoding="utf-8")
    if old == text:
        return {"saved": False}
    orig = call_layout.sidecar(base, ".brief.orig.md")
    if not orig.exists():
        shutil.copyfile(b, orig)
    _write(b, text)
    before, after = _lines(old), _lines(text)
    removed = [x for x in before if x not in set(after)][:EDIT_LINES]
    added = [x for x in after if x not in set(before)][:EDIT_LINES]
    title = title_of(text)
    rec = {"v": 2, "at": (now or dt.datetime.now().astimezone()).isoformat(timespec="seconds"), "kind": "brief_edit",
           "when": "before the call", "title": title, "series": re.sub(r"[^\w]", "", title.lower()),
           "project": b.parent.parent.name if b.parent.name != call_layout.WORK_DIR else b.parent.parent.parent.name,
           "surface": "prep", "removed": removed, "added": added, "file": b.name}
    sp = Path(support)
    sp.mkdir(parents=True, exist_ok=True)
    with open(sp / "edits.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"saved": True, "removed": len(removed), "added": len(added)}


BOX = re.compile(r"^(\s*)[-*] \[( |x|X)\] (.*)$")


def toggle(base, line: int) -> dict:
    b = brief_path(base)
    text = b.read_text(encoding="utf-8")
    lines = text.split("\n")
    if not 0 <= line < len(lines):
        return {"toggled": False}
    m = BOX.match(lines[line].rstrip("\r"))
    if not m:
        return {"toggled": False}
    done = m.group(2) == " "
    lines[line] = f"{m.group(1)}- [{'x' if done else ' '}] {m.group(3)}"
    _write(b, "\n".join(lines))
    return {"toggled": True, "done": done}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.freshness")
    ap.add_argument("cmd", choices=["check", "save", "toggle"])
    ap.add_argument("--base", required=True)
    ap.add_argument("--roots", default="")
    ap.add_argument("--call-day", default="")
    ap.add_argument("--text-file", default="")
    ap.add_argument("--support", default="")
    ap.add_argument("--line", type=int, default=-1)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            out = check(a.base, [x for x in a.roots.split(",") if x], a.call_day)
        elif a.cmd == "save":
            out = save_brief(a.base, Path(a.text_file).read_text(encoding="utf-8"), a.support)
        else:
            out = toggle(a.base, a.line)
    except OSError as e:
        print(json.dumps({"error": str(e)}), flush=True)
        return 1
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
