"""W15 (A14): the speakers of a call on its page, for the Windows client (the Mac's CallSpeakers.swift).

The raw transcript (<stem>.md) keeps the recorder's tags ("[10:00:24] Other [S2] (en): ..."); the names, merges and
line fixes live in the call's speakers.json, the data `recorder/src/fromfile.py edit` writes and named.md is made from.
`view` gives the page what named.md says; `plan` turns a typed rename or "Said by" into fromfile.py edit arguments
(a name another speaker already has is the same person: a merge, not two Mikes). The edit itself runs
`fromfile.py edit` from the recorder (the shell, `speakers.rs`).

  python -m livetips_m0.call_speakers view --md <transcript> [--me Me]
  python -m livetips_m0.call_speakers plan --md <transcript> (--rename S2=Mike | --line 00:12:04=Emily | --merge S3=S1
                                           | --remember S2=on|off | --side S2=team|client)
Prints one JSON line."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import call_layout

RX = re.compile(r"^\[(\d\d:\d\d:\d\d)\]\s+(.+?)(?:\s+\[(S\d+)\])?\s+\((\w{2,})\):\s?(.*)$")
SIDE = ("team", "client")


def snapshot_path(md: Path) -> Path:
    return call_layout.sidecar_of(md, ".speakers.json")


def voices_path(md: Path) -> Path:
    return call_layout.sidecar_of(md, ".voices.json")


def _num(sid: str) -> int:
    try:
        return int(sid[1:])
    except ValueError:
        return 0


def _read(p: Path) -> Optional[dict]:
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return o if isinstance(o, dict) else None


class Speakers:
    def __init__(self, md_text: str, snapshot: Optional[dict], voices_file: Optional[dict], me: str = "Me"):
        self.lines: List[Dict[str, Any]] = []
        for raw in md_text.splitlines():
            m = RX.match(raw)
            if not m:
                continue
            label = m.group(2).strip()
            self.lines.append({"id": len(self.lines), "t": m.group(1), "label": label, "tag": m.group(3),
                               "lang": m.group(4), "text": m.group(5), "me": label == me})
        self.editable = snapshot is not None
        o = snapshot or {}
        self.overrides: Dict[str, str] = {k: v for k, v in (o.get("overrides") or {}).items() if isinstance(v, str)}
        self.merged: Dict[str, str] = {k: v for k, v in (o.get("merged") or {}).items() if isinstance(v, str)}
        self.edited_at = o.get("edited_at") if isinstance(o.get("edited_at"), (int, float)) else None
        cl = o.get("clusters") if isinstance(o.get("clusters"), dict) else {}
        rem = o.get("remember") if isinstance(o.get("remember"), dict) else {}
        auto = set((voices_file or {}).get("auto") or [])
        call_remember = (voices_file or {}).get("remember", True) is not False
        self.voices = voices_file is not None or any((c or {}).get("embs") for c in cl.values() if isinstance(c, dict))
        self.speakers: List[Dict[str, Any]] = []
        for sid in sorted(cl, key=_num):
            if sid in self.merged:
                continue
            c = cl[sid] if isinstance(cl[sid], dict) else {}
            named_by = c.get("named_by") if isinstance(c.get("named_by"), str) else None
            # the default as fromfile.py edit learns it: a roster or Meet name, or a public call, waits for the PM
            default = True if voices_file is None else (call_remember and sid not in auto and named_by != "meet")
            name = c.get("name") if isinstance(c.get("name"), str) and c.get("name") else None
            self.speakers.append({
                "id": sid, "name": name, "seconds": float(c.get("seconds") or 0),
                "side": c.get("side") if c.get("side") in SIDE else None,
                "suggestions": [s["name"] for s in (c.get("suggestions") or []) if isinstance(s, dict) and isinstance(s.get("name"), str)],
                "namedBy": named_by, "remember": bool(rem.get(sid, default)) if isinstance(rem.get(sid, default), bool) else default,
                "display": name or "Speaker " + sid[1:],
            })

    def resolve(self, sid: str) -> str:
        s, seen = sid, set()
        while s in self.merged and s not in seen:
            seen.add(s)
            s = self.merged[s]
        return s

    def owner(self, line: dict) -> Optional[str]:
        s = self.overrides.get(line["t"]) or line["tag"]
        return self.resolve(s) if s else None

    def speaker(self, sid: str) -> Optional[dict]:
        return next((s for s in self.speakers if s["id"] == sid), None)

    def display(self, line: dict) -> str:
        s = self.owner(line)
        if s is None:
            return line["label"]
        sp = self.speaker(s)
        return sp["display"] if sp else "Speaker " + s[1:]

    def is_me(self, line: dict) -> bool:
        return bool(line["me"]) and line["t"] not in self.overrides

    def ranked(self) -> List[dict]:
        n: Dict[str, int] = {}
        for ln in self.lines:
            s = self.owner(ln)
            if s:
                n[s] = n.get(s, 0) + 1
        return [{"sid": k, "lines": v} for k, v in sorted(n.items(), key=lambda kv: (-kv[1], _num(kv[0])))]

    def sid_named(self, name: str) -> Optional[str]:
        k = name.strip().lower()
        return next((s["id"] for s in self.speakers if (s["name"] or "").lower() == k), None) if k else None

    # fromfile.py edit arguments

    def plan_rename(self, sid: str, name: str) -> Optional[List[str]]:
        n = name.strip()
        if not n:
            return None
        other = self.sid_named(n)
        if other and other != sid:
            return ["--merge", f"{sid}={other}"]
        return ["--name", f"{sid}={n}"]

    def plan_line(self, t: str, name: str) -> Optional[List[str]]:
        n = name.strip()
        if not n:
            return None
        s = self.sid_named(n)
        return ["--fix", f"{t}={s}"] if s else ["--fix", f"{t}=@{n}"]

    def view(self) -> dict:
        counts = {r["sid"]: r["lines"] for r in self.ranked()}
        return {
            "editable": self.editable, "voices": self.voices, "editedAt": self.edited_at,
            "speakers": [dict(s, lines=counts.get(s["id"], 0)) for s in self.speakers],
            "lines": [{"t": ln["t"], "who": self.display(ln), "sid": self.owner(ln), "me": self.is_me(ln), "text": ln["text"]}
                      for ln in self.lines],
        }


def load(md: Path, me: str = "Me") -> Speakers:
    try:
        text = md.read_text(encoding="utf-8")
    except OSError:
        text = ""
    return Speakers(text, _read(snapshot_path(md)), _read(voices_path(md)), me)


_SID = re.compile(r"^S\d{1,3}$")
_T = re.compile(r"^\d\d:\d\d:\d\d$")


def plan(s: Speakers, a) -> dict:
    """The fromfile.py edit arguments of one step, checked: unknown speakers or lines, empty names refuse."""
    ids = {x["id"] for x in s.speakers}
    times = {ln["t"] for ln in s.lines}
    args: List[str] = []
    for x in a.rename:
        sid, _, name = x.partition("=")
        if sid not in ids:
            return {"ok": False, "error": "no_speaker"}
        p = s.plan_rename(sid, name)
        if p is None:
            return {"ok": False, "error": "empty_name"}
        args += p
    for x in a.line:
        t, _, name = x.partition("=")
        if t not in times or not _T.match(t):
            return {"ok": False, "error": "no_line"}
        p = s.plan_line(t, name)
        if p is None:
            return {"ok": False, "error": "empty_name"}
        args += p
    for x in a.merge:
        src, _, dst = x.partition("=")
        if src not in ids or dst not in ids or src == dst:
            return {"ok": False, "error": "no_speaker"}
        args += ["--merge", f"{src}={dst}"]
    for x in a.remember:
        sid, _, v = x.partition("=")
        if sid not in ids or v not in ("on", "off"):
            return {"ok": False, "error": "no_speaker"}
        args += ["--remember", f"{sid}={v}"]
    for x in a.side:
        sid, _, v = x.partition("=")
        if sid not in ids or v not in SIDE:
            return {"ok": False, "error": "no_speaker"}
        args += ["--side", f"{sid}={v}"]
    if not s.editable:
        return {"ok": False, "error": "not_editable"}
    if not args:
        return {"ok": False, "error": "nothing"}
    assert all(_SID.match(x.split("=")[0]) or _T.match(x.split("=")[0]) for x in args[1::2])
    return {"ok": True, "args": args}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote call speakers for the Windows client: one JSON line out")
    ap.add_argument("op", choices=("view", "plan"))
    ap.add_argument("--md", required=True)
    ap.add_argument("--me", default="Me")
    for k in ("rename", "line", "merge", "remember", "side"):
        ap.add_argument("--" + k, action="append", default=[])
    a = ap.parse_args(argv)
    s = load(Path(a.md), a.me)
    out = {"ok": True, **s.view()} if a.op == "view" else plan(s, a)
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
