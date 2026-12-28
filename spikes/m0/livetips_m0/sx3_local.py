"""G8 on Windows: a project's sync exclusions and the state of its copy in M3, kept on this PC (no server call here).

The Mac keeps the same two things in Swift: `ProjectExclusionStore` and `ExclusionEditor` (ProjectStoragePage.swift)
and the removed list and restore notices of `M3CopyService` (its `Choices`, `passResult` and `notices`). The matcher
and every file rule stay in the engine (`sx3.exclusions`, `sx3.mirror`); this module only keeps the lists and decides
what the window shows.

Files under `<data>/sx3/`:
- `project-exclusions.json`: {slug: {"exclusions": Exclusions.to_dict, "remove_on_server": false}}, the Mac's shape. A
  project with no entry has the defaults. `sx3_drive` sends the list with every worker op, so the engine applies it to
  the move, the switch and every pass of the copy.
- `m3-copy/<slug>.json`: {"still": [...], "kept": [...], "deleted": [...], "notices": [{"file", "days"}]}. `still` is
  what the last done pass listed as removed from the folder but still on the server; Keep hides a file from the list
  and calls nothing on the server.

Excluding more in M2 or M3 cannot be counted against the server yet (the Mac's `uploadedMatches` is not wired either):
it is applied as `applyUncounted`, and nothing is removed from the server.
"""
from __future__ import annotations

import json
import os
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

from .sx3 import exclusions as X

EXCL_FILE = "project-exclusions.json"
COPY_DIR = "m3-copy"
KEEP_DAYS = 30                                    # M3Copy.keepDaysDefault, the engine's overwritten_keep_days
OWN_UPLOAD_HELD = "own_upload_held"
ON_SERVER = ("server", "server_copy")
EDITS = ("get", "add", "remove", "reset", "limit", "folder")


def _atomic(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read(path: Path) -> Optional[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def safe_rel(rel: Any) -> bool:
    """M3Copy.safeRel: a relative POSIX path inside the project folder."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
        return False
    return all(p not in ("", ".", "..") for p in rel.split("/")) and ":" not in rel.split("/")[0]


# ---------------------------------------------------------------- the exclusion list

def _key(p: str) -> str:
    return unicodedata.normalize("NFC", p).casefold().replace("\\", "/")


def defaults() -> dict:
    return X.default_config().to_dict()


def _clean(d: Any) -> dict:
    """The list as the engine reads it back (`Exclusions.from_dict`), so a hand-edited file never reaches the worker."""
    if not isinstance(d, dict):
        return defaults()
    e = X.Exclusions.from_dict({k: d[k] for k in ("patterns", "archive_exts", "exclude_archive_mb", "exclude_file_mb") if k in d})
    out = e.to_dict()
    out["patterns"] = [p for p in out["patterns"] if isinstance(p, str)]
    out["archive_exts"] = [p for p in out["archive_exts"] if isinstance(p, str)]
    for k in ("exclude_archive_mb", "exclude_file_mb"):
        v = out[k]
        out[k] = v if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0) else X.SYNC_EXCLUDE_DEFAULTS[k]
    return out


def _all(data: Path) -> Dict[str, dict]:
    d = _read(data / "sx3" / EXCL_FILE) or {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, dict)}


def exclusions(data: Path, slug: str) -> dict:
    """The project's list; a project with none saved has the defaults."""
    e = _all(data).get(slug)
    return _clean(e.get("exclusions")) if e else defaults()


def save_exclusions(data: Path, slug: str, lst: dict) -> None:
    all_ = _all(data)
    was = all_.get(slug) or {}
    all_[slug] = {"exclusions": _clean(lst), "remove_on_server": was.get("remove_on_server") is True}
    _atomic(data / "sx3" / EXCL_FILE, all_)


def adding(lst: dict, raw: Any) -> dict:
    """SyncExclusions.adding: a blank pattern, a `#` comment or one already listed changes nothing."""
    p = raw.strip() if isinstance(raw, str) else ""
    if not p or p.startswith("#") or any(_key(q) == _key(p) for q in lst["patterns"]):
        return lst
    return {**lst, "patterns": lst["patterns"] + [p]}


def removing(lst: dict, pattern: Any) -> dict:
    return {**lst, "patterns": [q for q in lst["patterns"] if q != pattern]}


def folder_pattern(folder: Any, root: Any) -> Optional[str]:
    """SyncExclusions.folderPattern: a folder inside the project folder as an anchored folder pattern (`/aws-logs/`);
    None for the project folder itself or a folder outside it."""
    if not isinstance(folder, str) or not isinstance(root, str) or not folder or not root:
        return None
    f = Path(os.path.normpath(os.path.abspath(folder))).parts
    r = Path(os.path.normpath(os.path.abspath(root))).parts
    norm = lambda parts: [os.path.normcase(x) for x in parts]
    if len(r) < 2 or len(f) <= len(r) or norm(f[:len(r)]) != norm(r):
        return None
    return "/" + "/".join(f[len(r):]) + "/"


def top_folders(root: str, limit: int = 200) -> List[str]:
    """The first-level folders of the project folder, for "Add folder" (Windows has no folder picker here). Links and
    Pacenote's own `.sx3-tmp` are left out."""
    try:
        with os.scandir(root) as it:
            names = [e.name for e in it if e.is_dir(follow_symlinks=False) and e.name != ".sx3-tmp"]
    except OSError:
        return []
    return sorted(names, key=str.casefold)[:limit]


def widens(new: dict, old: dict) -> bool:
    """SyncExclusions.widens: whether `new` could exclude a file `old` lets through."""
    old_p = {_key(p) for p in old["patterns"]}
    old_e = {_key(p) for p in old["archive_exts"]}
    if any(_key(p) not in old_p for p in new["patterns"]):
        return True
    if new["exclude_archive_mb"] is not None and any(_key(e) not in old_e for e in new["archive_exts"]):
        return True

    def lower(n, w):
        return n is not None and (w is None or n < w)
    return lower(new["exclude_archive_mb"], old["exclude_archive_mb"]) or lower(new["exclude_file_mb"], old["exclude_file_mb"])


def edit_exclusions(data: Path, slug: str, args: dict, mode: str, root: str) -> dict:
    """One change of the list (ExclusionEditor.propose with no server count): {ok, exclusions, changed, uncounted}.
    `uncounted` says the change excludes more in a project on the server: applied, nothing removed from the server."""
    action = args.get("action") or "get"
    if action not in EDITS:
        return {"ok": False, "error": "bad_action"}
    cur = exclusions(data, slug)
    if action == "get":
        return {"ok": True, "exclusions": cur, "defaults": cur == defaults(), "changed": False, "uncounted": False,
                "folders": top_folders(root)}
    if action == "add":
        new = adding(cur, args.get("pattern"))
    elif action == "remove":
        new = removing(cur, args.get("pattern"))
    elif action == "reset":
        new = defaults()
    elif action == "folder":
        f = args.get("folder")
        if isinstance(f, str) and f and not os.path.isabs(f):
            f = os.path.join(root, f)                           # a name from `folders`
        p = folder_pattern(f, root)
        if p is None:
            return {"ok": False, "error": "outside_project", "exclusions": cur}
        new = adding(cur, p)
    else:
        which = {"file": "exclude_file_mb", "archive": "exclude_archive_mb"}.get(args.get("which"))
        mb = args.get("mb")
        if which is None or not (mb is None or (isinstance(mb, (int, float)) and not isinstance(mb, bool))):
            return {"ok": False, "error": "bad_limit", "exclusions": cur}
        new = {**cur, which: None if mb is None else max(1, mb)}
    if new == cur:
        return {"ok": True, "exclusions": cur, "defaults": cur == defaults(), "changed": False, "uncounted": False}
    try:
        save_exclusions(data, slug, new)
    except OSError:
        return {"ok": False, "error": "not_saved", "exclusions": cur}
    return {"ok": True, "exclusions": new, "defaults": new == defaults(), "changed": True,
            "uncounted": mode in ON_SERVER and widens(new, cur)}


# ---------------------------------------------------------------- the copy in M3

def _copy_file(data: Path, slug: str) -> Path:
    return data / "sx3" / COPY_DIR / (slug + ".json")


def copy_doc(data: Path, slug: str) -> dict:
    d = _read(_copy_file(data, slug)) or {}
    lst = lambda k: [x for x in d.get(k) or [] if safe_rel(x)]
    notes = [n for n in d.get("notices") or [] if isinstance(n, dict) and safe_rel(n.get("file"))]
    return {"still": lst("still"), "kept": lst("kept"), "deleted": lst("deleted"), "notices": notes}


def visible(doc: dict) -> List[str]:
    hidden = set(doc["kept"]) | set(doc["deleted"])
    return sorted(set(doc["still"]) - hidden)


def view(data: Path, slug: str) -> dict:
    doc = copy_doc(data, slug)
    return {"removed": visible(doc), "notices": doc["notices"], "keep_days": KEEP_DAYS}


def apply_pass(data: Path, slug: str, answer: Optional[dict]) -> dict:
    """M3CopyService.apply for one `mirror` answer. Busy, refused or no answer changes nothing; a done pass adds the
    restore notices (a file changed outside Pacenote whose edited version was saved aside) and replaces the removed
    list, unless the engine held the own files (`own_upload_held`): then the list and the choices stay."""
    doc = copy_doc(data, slug)
    new: List[dict] = []
    if isinstance(answer, dict) and answer.get("event") == "mirror" and answer.get("status") == "done":
        have = {n["file"] for n in doc["notices"]}
        for o in answer.get("overwritten") or []:
            if isinstance(o, dict) and safe_rel(o.get("rel")) and o.get("aside") and o["rel"] not in have:
                n = {"file": o["rel"], "days": KEEP_DAYS}
                doc["notices"].append(n)
                new.append(n)
                have.add(o["rel"])
        if answer.get("reason") != OWN_UPLOAD_HELD:
            doc["still"] = sorted({r for r in answer.get("own_removed") or [] if safe_rel(r)})
            s = set(doc["still"])                              # a file back in the folder drops its old choice
            doc["kept"] = [r for r in doc["kept"] if r in s]
            doc["deleted"] = [r for r in doc["deleted"] if r in s]
        _atomic(_copy_file(data, slug), doc)
    return {"removed": visible(doc), "notices": doc["notices"], "new_notices": new, "keep_days": KEEP_DAYS}


def keep(data: Path, slug: str, rel: Any) -> dict:
    """Keep: the file stays on the server and leaves the list. Nothing is called on the server."""
    doc = copy_doc(data, slug)
    if rel in visible(doc):
        doc["kept"].append(rel)
        _atomic(_copy_file(data, slug), doc)
    return view(data, slug)


def dismiss(data: Path, slug: str, file: Any) -> dict:
    doc = copy_doc(data, slug)
    left = [n for n in doc["notices"] if n["file"] != file]
    if len(left) != len(doc["notices"]):
        doc["notices"] = left
        _atomic(_copy_file(data, slug), doc)
    return view(data, slug)
