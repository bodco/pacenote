"""Call folders (rules/call_layout.yaml, Bohdan 19.11.2026): one folder per call, live/<YYYY-MM-DD>-<slug>/, with the
transcript, notes, brief and Meeting Sheet on top and every service file in .work/. File names do not change; a file
still directly in live/ keeps the old flat rule. Mirrors LiveTipsCore/CallLayout.swift; recorder/src/call_layout.py is
an identical copy (pytest checks both against each other and against the rules file)."""
from __future__ import annotations

import os
import re
import stat
import time
from pathlib import Path

WORK_DIR = ".work"
VISIBLE_CALL = {".md", ".app.md", ".notes.md", ".app.notes.md", ".brief.md", ".app.brief.md"}
VISIBLE_PREP = {".sheet.md"}
QUIET_S = 600
_NAME = re.compile(r"^(prep-)?(\d{4}-\d{2}-\d{2})-(\d{4})-([^.]+)(\..+)$")


def parse(name: str):
    """'prep-2026-11-18-1515-x.sheet.json' -> dict(prep, date, key, slug, rest) or None."""
    m = _NAME.match(name)
    if not m:
        return None
    return {"prep": bool(m.group(1)), "date": m.group(2), "key": f"{m.group(2)}-{m.group(3)}-{m.group(4)}",
            "slug": m.group(4), "rest": m.group(5)}


def folder_name(date: str, slug: str) -> str:
    return f"{date}-{slug}"


def visible(name: str) -> bool:
    p = parse(name)
    if not p:
        return False
    return p["rest"] in (VISIBLE_PREP if p["prep"] else VISIBLE_CALL)


def is_call_folder(d) -> bool:
    d = Path(d)
    if d.name == WORK_DIR:
        return is_call_folder(d.parent)
    return d.name != "live" and d.parent.name == "live"


def folder(live, date: str, slug: str, create: bool = False) -> Path:
    f = Path(live) / folder_name(date, slug)
    if create:
        (f / WORK_DIR).mkdir(parents=True, exist_ok=True)
    return f


def place(name: str, d) -> Path:
    """Where the call file `name` lives, given the folder its transcript is in."""
    d = Path(d)
    if d.name == WORK_DIR:
        d = d.parent
    if not is_call_folder(d) or visible(name):
        return d / name
    return d / WORK_DIR / name


def is_service(p) -> bool:
    """A service file of a call: in a call folder's .work/, a call name that is not one of the visible ones. The read-only
    copy of a project on the server (M3) lets the app rewrite only these (sx3/mirror._app_written)."""
    p = Path(p)
    return p.parent.name == WORK_DIR and is_call_folder(p.parent) and parse(p.name) is not None and not visible(p.name)


def replace_service(src, dst) -> None:
    """os.replace for the app's own service file. In the M3 copy it is read-only, and Windows never replaces a read-only
    file (a rename on the Mac does), so the flag is cleared first, for a service file only; the mirror takes the new
    bytes as the app's own and leaves the file writable. Any other file, a visible one above all, is replaced as before,
    so a read-only one still fails and the caller refuses."""
    if os.name == "nt" and is_service(dst) and os.path.exists(dst) and not os.access(dst, os.W_OK):
        os.chmod(dst, stat.S_IREAD | stat.S_IWRITE)
    os.replace(src, dst)


def sidecar(stem, suffix: str) -> Path:
    """Replaces `stem + suffix` (stem = the transcript without '.md', e.g. '.../X.app')."""
    s = str(stem)
    return place(os.path.basename(s) + suffix, os.path.dirname(s))


def sidecar_mk(stem, suffix: str) -> Path:
    """sidecar() for a file about to be written: its folder (a call folder's .work/) is created first."""
    p = sidecar(stem, suffix)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def sidecar_of(transcript, suffix: str) -> Path:
    t = str(transcript)
    return sidecar(t[:-3] if t.endswith(".md") else t, suffix)


def live_folder(file) -> Path:
    d = Path(file).parent
    if d.name == WORK_DIR:
        return d.parent.parent
    return d.parent if is_call_folder(d) else d


def recording_meta(transcript) -> Path:
    """<project>/video/<stem>.recording.json, the call's metadata (RecordingFiles.metaPath in Swift): <stem> is the
    transcript's name without ".named", ".md" and ".app"."""
    t = str(transcript)
    t = t[:-len(".named.md")] + ".md" if t.endswith(".named.md") else t
    name = os.path.basename(t)
    stem = name[:-3] if name.endswith(".md") else name
    stem = stem[:-4] if stem.endswith(".app") else stem
    return live_folder(t).parent / "video" / (stem + ".recording.json")


def _lock_exclusive(f) -> None:
    """Blocking exclusive lock on an open lock file, released when it is closed. flock on macOS/Linux; msvcrt on
    Windows (no fcntl there). Self-contained on purpose: this file is copied into the recorder as is."""
    try:
        import fcntl
    except ImportError:
        import msvcrt
        f.seek(0)
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.02)
    fcntl.flock(f, fcntl.LOCK_EX)


def save_spoken(transcript, secs: dict, dominant=None) -> Path:
    """PB-30/PB-32 (D56): keep what the recorder heard in the call's metadata, where both output-language readers look:
    `languages` = seconds of speech per language of the written lines (LangShare.total), `dominant_language` = the
    language spoken most. The recorder calls it when the recording ends and again after the end-of-call transcript
    correction. Every other field (the app's recording parts) is kept; one flock with the app's RecordingMeta.update;
    atomic; raises OSError."""
    import json
    p = recording_meta(transcript)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(str(p) + ".lock", "a", encoding="utf-8") as lk:
        _lock_exclusive(lk)
        try:
            d = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            d = None
        if not isinstance(d, dict):
            d = {}
        for k, v in (("schema", 1), ("title", ""), ("project", ""), ("parts", [])):     # the fields the app requires
            d.setdefault(k, v)
        d["languages"] = {str(k): round(float(v), 1) for k, v in sorted((secs or {}).items())
                          if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0}
        if dominant:
            d["dominant_language"] = str(dominant)
        else:
            d.pop("dominant_language", None)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), "utf-8")
        os.replace(tmp, p)
    return p


def files(live) -> list[Path]:
    """Visible call files of a live folder in both layouts (flat first, then the top of each call folder)."""
    live, out = Path(live), []
    if not live.is_dir():
        return out
    for p in sorted(live.iterdir()):
        if p.name.startswith("."):
            continue
        if p.is_file():
            out.append(p)
        elif p.is_dir() and "." not in p.name and re.match(r"^\d{4}-\d{2}-\d{2}-", p.name):
            out.extend(c for c in sorted(p.iterdir()) if not c.name.startswith("."))
    return out


def migrate(live, now: float | None = None, quiet: float = QUIET_S) -> dict:
    """Moves flat call files of `live` into call folders. Move only, nothing deleted or overwritten; idempotent."""
    live, now = Path(live), time.time() if now is None else now
    rep = {"moved": [], "conflicts": [], "skipped_busy": [], "failed": []}
    if not live.is_dir():
        return rep
    by_key: dict[str, list] = {}
    for p in sorted(live.iterdir()):
        n = parse(p.name)
        if n:
            by_key.setdefault(n["key"], []).append((p, n))
    for key in sorted(by_key):
        items = by_key[key]
        if any(now - p.stat().st_mtime < quiet for p, _ in items):
            rep["skipped_busy"].append(key)
            continue
        for p, n in items:
            to = place(p.name, folder(live, n["date"], n["slug"], create=True))
            renamed = False
            if to.exists():
                # PB-349: the name is taken: this file moves with a ".conflict-N" suffix (nothing overwritten or deleted),
                # so the next start has nothing to retry. It stays in live/ only when 99 suffixes are taken.
                to = next((q for q in (place(p.name + f".conflict-{i}", to.parent) for i in range(2, 100)) if not q.exists()), None)
                if to is None:
                    rep["conflicts"].append(str(p))
                    continue
                renamed = True
            try:
                os.rename(p, to)
                rep["moved"].append((str(p), str(to)))
                if renamed:
                    rep.setdefault("renamed", []).append((str(p), str(to)))
            except OSError as e:
                rep["failed"].append(f"{p}: {e}")
    return rep
