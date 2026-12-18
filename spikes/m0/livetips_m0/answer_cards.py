"""Answer cards of a project as a list (rules/sales.yaml > answer_cards), re-homed from LiveTipsCore/AnswerCardsCore.swift
for the Windows client: <project>/pacenote/answer-cards.md, "## question or topic", the answer below, optional Tags,
Use when, Type and the battlecard or price lines. The text above the first card stays as it is, so the file stays
hand-editable. The engine reads the same file (sales.load_cards). Also the call page's Sales edits (<stem>.sales.json,
LiveTips/Sales.swift SalesSummary).

  python -m livetips_m0.answer_cards list --root <project>
  python -m livetips_m0.answer_cards save --root <project> --cards <json file>   the whole list, preamble kept
  python -m livetips_m0.answer_cards add --root <project> --card '{"title": ..., "answer": ...}'
  python -m livetips_m0.answer_cards sales-fix --md <transcript> --key pain --state known
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Tuple

from . import call_layout

TYPES = ("answer", "competitor", "price")
FIELDS = (("they win:", "theyWin"), ("we win:", "weWin"), ("trap:", "trap"), ("limit:", "limit"))


def path(root: str) -> Path:
    return Path(root) / "pacenote" / "answer-cards.md"


def blank(title: str = "") -> dict:
    return {"title": title, "answer": "", "tags": "", "useWhen": "", "type": "", "theyWin": "", "weWin": "", "trap": "", "limit": ""}


def kind(c: dict) -> str:
    if c.get("type") in TYPES:
        return c["type"]
    if "competitor" in [t.strip().lower() for t in str(c.get("tags") or "").split(",")]:
        return "competitor"
    return "price" if str(c.get("limit") or "").strip() else "answer"


def parse(text: str) -> Tuple[str, List[dict]]:
    pre: List[str] = []
    cards: List[dict] = []
    cur = None
    body: List[str] = []

    def close():
        nonlocal cur, body
        if cur is not None:
            cur["answer"] = "\n".join(body).strip()
            cards.append(cur)
        cur, body = None, []
    for ln in text.split("\n"):
        if ln.startswith("## "):
            close()
            cur = blank(ln[3:].strip())
        elif cur is not None:
            low = ln.strip().lower()
            val = ln.split(":", 1)[1].strip() if ":" in ln else ""
            if low.startswith("tags:"):
                cur["tags"] = val
            elif low.startswith("use when:"):
                cur["useWhen"] = val
            elif low.startswith("type:"):
                cur["type"] = val.lower() if val.lower() in TYPES else ""
            else:
                f = next((k for pre_, k in FIELDS if low.startswith(pre_)), None)
                if f:
                    cur[f] = val
                else:
                    body.append(ln)
        else:
            pre.append(ln)
    close()
    for c in cards:
        c["kind"] = kind(c)
    return "\n".join(pre).strip(), cards


def _clean(s) -> str:
    return str(s or "").replace(chr(0x2014), "-").strip()


def markdown(c: dict) -> str:
    one = lambda s: _clean(s).replace("\n", " ")  # noqa: E731
    out = "## " + one(c.get("title")) + "\n" + _clean(c.get("answer")) + "\n"
    if _clean(c.get("tags")):
        out += "Tags: " + one(c.get("tags")) + "\n"
    if _clean(c.get("useWhen")):
        out += "Use when: " + one(c.get("useWhen")) + "\n"
    if c.get("type") in TYPES:
        out += "Type: " + c["type"] + "\n"
    k = kind(c)
    for label, key, on in (("They win", "theyWin", "competitor"), ("We win", "weWin", "competitor"),
                           ("Trap", "trap", "competitor"), ("Limit", "limit", "price")):
        if k == on and _clean(c.get(key)):
            out += label + ": " + one(c.get(key)) + "\n"
    return out


def render(preamble: str, cards: List[dict]) -> str:
    parts = [preamble + "\n"] if preamble else []
    parts += [markdown(c) for c in cards if _clean(c.get("title"))]
    return "\n".join(parts)


def append(card: dict, text: str) -> str:
    base = text.strip()
    return ("# Answer cards\n" if not base else base + "\n") + "\n" + markdown(card)


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def read(root: str) -> Tuple[str, List[dict]]:
    try:
        return parse(path(root).read_text(encoding="utf-8"))
    except OSError:
        return "", []


# ---------- the call page's Sales section (<stem>.sales.json) ----------

def next_state(s: str) -> str:
    """unknown -> partial -> known -> unknown (a click on the state chip)"""
    return "partial" if s == "unknown" else "known" if s == "partial" else "unknown"


def sales_path(md: str) -> Path:
    return call_layout.sidecar_of(md, ".sales.json")


def sales_fix(md: str, key: str, state: str = "") -> dict:
    """One criterion of the call's Sales section moves on (or to `state`); the method score is computed again."""
    from .sales import method_score, deal_risks
    p = sales_path(md)
    d = json.loads(p.read_text(encoding="utf-8"))
    crit = [c for c in d.get("criteria") or [] if isinstance(c, dict)]
    for c in crit:
        if (c.get("criterion") or c.get("key")) == key:
            c["state"] = state if state in ("unknown", "partial", "known") else next_state(str(c.get("state") or "unknown"))
            c["edited"] = True
    if isinstance(d.get("scorecard"), dict):
        d["scorecard"]["known"] = sum(1 for c in crit if c.get("state") == "known")
    try:
        d["method_score"] = method_score(d)
        d["risks"] = deal_risks(d)
    except Exception:  # noqa: BLE001  - an older file without the fields keeps its old numbers
        pass
    _write(p, json.dumps(d, ensure_ascii=False, indent=1))
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.answer_cards")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("list", "save", "add"):
        s = sub.add_parser(n)
        s.add_argument("--root", required=True)
        if n == "save":
            s.add_argument("--cards", required=True)
        if n == "add":
            s.add_argument("--card", required=True)
    f = sub.add_parser("sales-fix")
    f.add_argument("--md", required=True)
    f.add_argument("--key", required=True)
    f.add_argument("--state", default="")
    g = sub.add_parser("sales")
    g.add_argument("--md", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            pre, cards = read(a.root)
            out = {"ok": True, "file": str(path(a.root)), "exists": path(a.root).exists(), "preamble": pre, "cards": cards}
        elif a.cmd == "save":
            pre, _ = read(a.root)
            cards = json.loads(Path(a.cards).read_text(encoding="utf-8"))
            _write(path(a.root), render(pre, [c for c in cards if isinstance(c, dict)]))
            out = {"ok": True, "count": len(read(a.root)[1])}
        elif a.cmd == "add":
            p = path(a.root)
            text = p.read_text(encoding="utf-8") if p.exists() else ""
            _write(p, append(json.loads(a.card), text))
            out = {"ok": True, "count": len(read(a.root)[1])}
        elif a.cmd == "sales-fix":
            out = {"ok": True, "sales": sales_fix(a.md, a.key, a.state)}
        else:
            p = sales_path(a.md)
            out = {"ok": True, "sales": json.loads(p.read_text(encoding="utf-8")) if p.exists() else None}
    except (OSError, ValueError) as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
