"""Pacenote 0.8.8 (rules/decisions.yaml > dedupe): the Notion pages made from one call, kept next to the call in
<stem>.notion.json {"decisions": {key: {"id", "url"}}, "risks": {...}, "tasks": {...}}. The key is the normalized
text, so the same decision of the same call is never written twice (by a click or by the automatic add)."""
import json
import re
from pathlib import Path
from . import call_layout
from typing import Optional

KINDS = ("decisions", "risks", "tasks")


def norm(text: str) -> str:
    """Lower case, letters and digits only, single spaces (any script)."""
    return " ".join(re.sub(r"[^\w]+", " ", (text or "").lower().replace("_", " ")).split())


def path_for(md) -> Path:
    s = str(md)
    return call_layout.sidecar(s[:-3] if s.endswith(".md") else s, ".notion.json")


def load(md) -> dict:
    try:
        d = json.loads(path_for(md).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get(md, kind: str, text: str) -> Optional[dict]:
    if not md:
        return None
    return (load(md).get(kind) or {}).get(norm(text))


SIMILAR_SHARE = 0.6        # PB-130: commitments.similar word share for a reworded item of the same call


def get_similar(md, kind: str, text: str, among=()) -> Optional[dict]:
    """PB-130 (a continued call rebuilds its lists once over both parts): the page of this call's item with the same text,
    or a similar one (commitments.similar on the normalized text) among the keys `among` only: the items recorded before
    this run, so two different items of the same run never merge. A similar match is kept as an alias key, so the next
    run finds it exactly. A mutable `among` (continued_pool) loses the page an item takes, so one part 1 item is never
    taken by two different items of this run."""
    had = get(md, kind, text)
    if had or not md or not among:
        _claim(md, kind, had, among)
        return had
    from .commitments import similar
    key = norm(text)
    for k, v in (load(md).get(kind) or {}).items():
        if k in among and isinstance(v, dict) and v.get("id") and similar(k, key, SIMILAR_SHARE):
            put(md, kind, text, v.get("id", ""), v.get("url", ""))
            _claim(md, kind, v, among)
            return v
    return None


def _claim(md, kind: str, page, among) -> None:
    """Every key of `page` (its text and alias keys) leaves the pool `among` when it is a set."""
    if not isinstance(among, set) or not isinstance(page, dict) or not page.get("id"):
        return
    among.difference_update(k for k, v in (load(md).get(kind) or {}).items()
                            if isinstance(v, dict) and v.get("id") == page["id"])


def continued_pool(md, kind: str, texts) -> set:
    """PB-130: continued_keys without the pages this run's own texts already match exactly, so an exact match takes its
    part 1 item first and a similar text of the same run never takes it as well."""
    pool = continued_keys(md, kind)
    if pool:
        for t in texts:
            _claim(md, kind, get(md, kind, t), pool)
    return pool


def continued_keys(md, kind: str) -> set:
    """PB-130: for a continued call (its transcript holds a resume marker) the keys of `kind` recorded before this run,
    the set get_similar may match against; a normal call gets an empty set, so it keeps the exact rule."""
    if not md:
        return set()
    from .live import RESUME_RX
    try:
        text = Path(md).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    if not any(RESUME_RX.match(ln.strip()) for ln in text.splitlines()):
        return set()
    return set(load(md).get(kind) or {})


def put(md, kind: str, text: str, page_id: str, url: str = "") -> None:
    if not md:
        return
    d = load(md)
    d.setdefault(kind, {})[norm(text)] = {"id": page_id or "", "url": url or ""}
    p = path_for(md)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(p)
