"""The PM dictionary and the suggested "heard as" variants for a client without Swift (the Windows client, W15; parity
A8b, PB-255). The Mac's twins are LiveTipsCore/HeardSuggestions.swift and Settings > Transcription > Dictionary.

The dictionary is config.json "dictionary" ([{"word": "Lumenfield", "heard": ["Lumen field"]}]): the correct words go
into the recognizer's prompt, the variants are replaced in the transcript (recorder/src/transcriber.py). After a call the
recorder writes <support>/heard-suggestions.json (recorder/src/heard_variants.py); a waiting suggestion only puts the
word into the prompt. Add moves the variant into the dictionary, Dismiss hides the pair for good.

  python -m livetips_m0.pm_dictionary get                       -> {"ok", "dictionary", "suggestions"}
  python -m livetips_m0.pm_dictionary save    (stdin: {"dictionary": [...]})
  python -m livetips_m0.pm_dictionary accept  (stdin: {"project", "word", "heard"})
  python -m livetips_m0.pm_dictionary dismiss (stdin: {"project", "word", "heard"})
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

SCHEMA = "pacenote.heard-suggestions/1"
MAX_WORD = 60
MAX_ROWS = 300


def support_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def _clean(s) -> str:
    return re.sub(r"\s+", " ", s if isinstance(s, str) else "").strip()


def entries(v) -> list[dict]:
    """The transcriber's dictionary_entries rule: empty or too long words dropped, a word twice kept once with its
    variants joined, a variant equal to its word dropped; "heard" may be one comma-separated string."""
    out: list[dict] = []
    seen: dict = {}
    for e in v if isinstance(v, list) else []:
        if isinstance(e, str):
            e = {"word": e}
        if not isinstance(e, dict):
            continue
        w = _clean(e.get("word"))
        if not w or len(w) > MAX_WORD:
            continue
        h = e.get("heard") or []
        h = h.split(",") if isinstance(h, str) else h if isinstance(h, list) else []
        heard = []
        for x in (_clean(x) for x in h):
            if x and x.casefold() != w.casefold() and x.casefold() not in {y.casefold() for y in heard}:
                heard.append(x)
        if w.casefold() in seen:
            cur = seen[w.casefold()]
            cur["heard"] += [x for x in heard if x.casefold() not in {y.casefold() for y in cur["heard"]}]
            continue
        row = {"word": w, "heard": heard}
        seen[w.casefold()] = row
        out.append(row)
    return out[:MAX_ROWS]


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)


def config_path(root: Path) -> Path:
    return root / "config.json"


def suggestions_path(root: Path) -> Path:
    return root / "heard-suggestions.json"


def dictionary(root: Path) -> list[dict]:
    cfg = _read(config_path(root))
    return entries(cfg.get("dictionary")) if isinstance(cfg, dict) else []


def save(root: Path, rows) -> list[dict]:
    """config.json "dictionary" replaced; every other key of the file stays as it is."""
    cfg = _read(config_path(root))
    cfg = cfg if isinstance(cfg, dict) else {}
    cfg["dictionary"] = entries(rows)
    _write(config_path(root), cfg)
    return cfg["dictionary"]


def suggestions(root: Path, dict_rows: list[dict] | None = None) -> list[dict]:
    """One row per (project, word, variant) in the file's order; a variant the dictionary has for that word is left out
    (HeardSuggestions.load)."""
    o = _read(suggestions_path(root))
    if not isinstance(o, dict) or o.get("schema") != SCHEMA:
        return []
    have = {(e["word"].casefold(), h.casefold()) for e in (dict_rows if dict_rows is not None else dictionary(root)) for h in e["heard"]}
    out, seen = [], set()
    for r in o.get("suggestions") or []:
        if not isinstance(r, dict):
            continue
        w = _clean(r.get("word"))
        if not w:
            continue
        p = r.get("project") if isinstance(r.get("project"), str) else ""
        for h in r.get("heard") or []:
            h = _clean(h)
            key = (p, w.casefold(), h.casefold())
            if not h or h.casefold() == w.casefold() or (w.casefold(), h.casefold()) in have or key in seen:
                continue
            seen.add(key)
            out.append({"project": p, "word": w, "heard": h, "count": r.get("count") if isinstance(r.get("count"), int) else 0})
    return out


def remove(root: Path, s: dict, dismiss: bool) -> bool:
    """The suggestion taken off the file; Dismiss also remembers the pair so it is never suggested again. Other rows,
    projects and keys stay. False when the file is missing or unreadable."""
    path = suggestions_path(root)
    o = _read(path)
    if not isinstance(o, dict) or o.get("schema") != SCHEMA:
        return False
    word, heard, project = _clean(s.get("word")).casefold(), _clean(s.get("heard")).casefold(), s.get("project") or ""
    rows = []
    for r in o.get("suggestions") or []:
        if isinstance(r, dict) and (r.get("project") or "") == project and _clean(r.get("word")).casefold() == word:
            left = [h for h in r.get("heard") or [] if _clean(h).casefold() != heard]
            if not left:
                continue
            r = {**r, "heard": left}
        rows.append(r)
    o["suggestions"] = rows
    if dismiss:
        o["dismissed"] = [d for d in o.get("dismissed") or [] if isinstance(d, dict)] + [{"word": _clean(s.get("word")), "heard": _clean(s.get("heard"))}]
    _write(path, o)
    return True


def accept(root: Path, s: dict) -> list[dict]:
    """The variant joins the dictionary row of the same word (any case), else a new row; then it leaves the file."""
    word, heard = _clean(s.get("word")), _clean(s.get("heard"))
    if not word or not heard:
        raise ValueError("a suggestion needs its word and what was heard")
    rows = dictionary(root)
    for r in rows:
        if r["word"].casefold() == word.casefold():
            if heard.casefold() not in {h.casefold() for h in r["heard"]}:
                r["heard"].append(heard)
            break
    else:
        rows.append({"word": word, "heard": [heard]})
    rows = save(root, rows)
    remove(root, s, dismiss=False)
    return rows


def view(root: Path) -> dict:
    d = dictionary(root)
    return {"ok": True, "dictionary": d, "suggestions": suggestions(root, d)}


def main(argv: list[str]) -> int:
    op = argv[0] if argv else "get"
    root = support_dir()
    try:
        body = {} if op == "get" else json.loads(sys.stdin.read() or "{}")
        if op == "save":
            save(root, body.get("dictionary"))
        elif op == "accept":
            accept(root, body)
        elif op == "dismiss":
            remove(root, body, dismiss=True)
        elif op != "get":
            raise ValueError(f"unknown op {op}")
        print(json.dumps(view(root), ensure_ascii=False))
        return 0
    except (ValueError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
