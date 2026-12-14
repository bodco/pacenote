"""SX3 sync exclusions (spec 1A.5) and path-based cloud-folder detection (spec 4.6).

The matcher is pure: relative POSIX paths in, a rule id (or None) out, no disk access, size optional (so the app can
ask which already uploaded paths a new pattern hits). Exclusions cover only the person's own files: Pacenote's data is
protected before every rule, including the person's patterns (`is_protected`, and `protected=True` from the caller for
anything the classifier calls `pacenote`).

Pattern language (gitignore-like, no negation): case-insensitive (NFC + casefold, so a macOS decomposed name matches);
`\\` is a separator; a trailing `/` matches folders only (and everything inside); `*` and `?` do not cross `/`; `**`
as a whole segment crosses folders; a pattern with a `/` inside (or a leading `/`) is anchored to the project folder,
one without matches at any depth; `!` and `#` are not special except that a `#` line is a comment; an empty pattern or
a bare `/` matches nothing. Under-matching is the dangerous direction (the file would leave the Mac), so every doubt
in the matcher errs toward matching.

Sizes: 1 MB = 1,000,000 bytes (what Finder and Explorer show; the spec does not say, and a file shown as "205 MB" must
not slip under a 200 MB limit, so the doubt goes toward excluding); a limit excludes files strictly larger than it.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .classify import _RECORDING, _RECORDING_META

MB = 1_000_000

# Spec 1A.5 `sync_exclude_defaults`: named parameters copied into every new project and editable per project.
SYNC_EXCLUDE_DEFAULTS: Dict[str, object] = {
    "patterns": ("logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"),
    "archive_exts": (".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".dmg", ".iso"),
    "exclude_archive_mb": 50,
    "exclude_file_mb": 200,
}

RULE_ARCHIVE_SIZE = "size:archive"     # an archive above `exclude_archive_mb`
RULE_FILE_SIZE = "size:file"           # any file above `exclude_file_mb`


def _fold(s: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).casefold())


def _seg_regex(seg: str) -> str:
    out = []
    for ch in re.sub(r"\*+", "*", seg):
        out.append("[^/]*" if ch == "*" else "[^/]" if ch == "?" else re.escape(ch))
    return "".join(out)


class _Compiled:
    __slots__ = ("rx", "dir_only")

    def __init__(self, rx, dir_only: bool):
        self.rx, self.dir_only = rx, dir_only

    def match(self, path: str, is_dir: bool) -> bool:
        return (is_dir or not self.dir_only) and self.rx.fullmatch(path) is not None


def _compile(pattern: str) -> Optional[_Compiled]:
    s = _fold(pattern).replace("\\", "/").strip()
    if not s or s.startswith("#"):
        return None
    dir_only = s.endswith("/")
    leading = s.startswith("/")
    segs = [x for x in s.split("/") if x not in ("", ".")]
    if not segs or ".." in segs:
        return None
    anchored = leading or len(segs) > 1
    parts = []
    for i, seg in enumerate(segs):
        last = i == len(segs) - 1
        if seg == "**":
            parts.append(".+" if last else "(?:[^/]+/)*")
        else:
            parts.append(_seg_regex(seg) + ("" if last else "/"))
    return _Compiled(re.compile(("" if anchored else "(?:.*/)?") + "".join(parts), re.DOTALL), dir_only)


def _norm_rel(rel: str) -> str:
    s = unicodedata.normalize("NFC", rel).replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return "/".join(x for x in s.split("/") if x not in ("", "."))


def is_protected(rel: str) -> bool:
    """A Pacenote recording or its `.recording.json` in `video/`, by name alone (spec 1A.5: recordings are never
    affected). The classifier calls a recording without its listing `own` to stay safe for deletes; for exclusions the
    same doubt must go the other way, so the name is enough here."""
    parts = _norm_rel(rel).split("/")
    return (len(parts) == 2 and parts[0].casefold() == "video"
            and bool(_RECORDING.match(parts[1]) or _RECORDING_META.match(parts[1])))


class Exclusions:
    """One project's exclusion list: ordered patterns, archive extensions and the two size limits."""

    def __init__(self, patterns: Iterable[str] = (), archive_exts: Iterable[str] = SYNC_EXCLUDE_DEFAULTS["archive_exts"],
                 exclude_archive_mb: Optional[float] = SYNC_EXCLUDE_DEFAULTS["exclude_archive_mb"],
                 exclude_file_mb: Optional[float] = SYNC_EXCLUDE_DEFAULTS["exclude_file_mb"]):
        self.patterns: List[str] = list(patterns)
        self.archive_exts: List[str] = list(archive_exts)
        self.exclude_archive_mb = exclude_archive_mb
        self.exclude_file_mb = exclude_file_mb
        self._key: Optional[Tuple[str, ...]] = None
        self._rules: List[Tuple[str, _Compiled]] = []
        self._dir_cache: Dict[str, int] = {}

    def to_dict(self) -> dict:
        return {"patterns": list(self.patterns), "archive_exts": list(self.archive_exts),
                "exclude_archive_mb": self.exclude_archive_mb, "exclude_file_mb": self.exclude_file_mb}

    @classmethod
    def from_dict(cls, d: dict) -> "Exclusions":
        """A missing key falls back to the default; only an explicit null switches a size limit off."""
        D = SYNC_EXCLUDE_DEFAULTS
        return cls(d.get("patterns", ()), d.get("archive_exts", D["archive_exts"]),
                   d.get("exclude_archive_mb", D["exclude_archive_mb"]), d.get("exclude_file_mb", D["exclude_file_mb"]))

    def _compiled(self) -> List[Tuple[str, _Compiled]]:
        key = tuple(self.patterns)
        if key != self._key:                      # the list is editable: recompile when it changed
            self._rules = [(p, c) for p in self.patterns if (c := _compile(p)) is not None]
            self._dir_cache = {}
            self._key = key
        return self._rules

    def _dir_hit(self, d: str, rules) -> int:
        """Index of the first rule that hits the folder `d` or one of its parents; len(rules) when none does."""
        hit = self._dir_cache.get(d)
        if hit is None:
            parent = d.rpartition("/")[0]
            hit = self._dir_hit(parent, rules) if parent else len(rules)
            for i, (_, c) in enumerate(rules[:hit]):
                if c.match(d, True):
                    hit = i
                    break
            self._dir_cache[d] = hit
        return hit

    def decide(self, rel: str, size: Optional[int] = None, protected: bool = False) -> Optional[str]:
        """The id of the rule that excludes the file `rel`, or None. The id is the pattern as the person wrote it, or
        `RULE_ARCHIVE_SIZE` / `RULE_FILE_SIZE`. Patterns are tried in list order (first match wins), then the archive
        limit, then the file limit. `protected` (and `is_protected`) win over everything."""
        rel = _norm_rel(rel)
        if protected or not rel or is_protected(rel):
            return None
        rules = self._compiled()
        folded = _fold(rel)
        parent = folded.rpartition("/")[0]
        hit = self._dir_hit(parent, rules) if parent else len(rules)
        for i, (_, c) in enumerate(rules[:hit]):
            if c.match(folded, False):
                hit = i
                break
        if hit < len(rules):
            return rules[hit][0]
        if size is not None:
            name = folded.rpartition("/")[2]
            if (self.exclude_archive_mb is not None and size > self.exclude_archive_mb * MB
                    and any(name.endswith(_fold(e)) for e in self.archive_exts)):
                return RULE_ARCHIVE_SIZE
            if self.exclude_file_mb is not None and size > self.exclude_file_mb * MB:
                return RULE_FILE_SIZE
        return None


def default_config(extra_patterns: Sequence[str] = (), **overrides) -> Exclusions:
    """A fresh list holding the defaults (Restore defaults = call this again) plus the person's own patterns."""
    d = SYNC_EXCLUDE_DEFAULTS
    patterns = list(d["patterns"])
    patterns += [p for p in extra_patterns if p not in patterns]
    return Exclusions(patterns, overrides.get("archive_exts", d["archive_exts"]),
                      overrides.get("exclude_archive_mb", d["exclude_archive_mb"]),
                      overrides.get("exclude_file_mb", d["exclude_file_mb"]))


def matches_pattern(pattern: str, rel: str) -> bool:
    """Does one pattern hit `rel`? For "this new exclusion matches N files already on the server" (spec 1A.5)."""
    return Exclusions([pattern], exclude_archive_mb=None, exclude_file_mb=None).decide(rel) is not None


# ---------------------------------------------------------------- cloud-synced folders (spec 4.6, by path)

_CLOUD_STORAGE_PROVIDERS = (("googledrive", "google_drive"), ("onedrive", "onedrive"), ("dropbox", "dropbox"),
                            ("icloud", "icloud"), ("box", "box"), ("pcloud", "pcloud"), ("proton", "proton_drive"))
_HOME_FOLDERS = re.compile(
    r"(?P<n>dropbox|google drive|googledrive|onedrive|icloud drive|iclouddrive|box sync|box|pcloud drive)(?:[ \-].*)?")
_HOME_PROVIDER = {"dropbox": "dropbox", "google drive": "google_drive", "googledrive": "google_drive",
                  "onedrive": "onedrive", "icloud drive": "icloud", "iclouddrive": "icloud", "box sync": "box",
                  "box": "box", "pcloud drive": "pcloud"}
_DRIVE_ROOTS = frozenset(_fold(x) for x in ("My Drive", "Мій диск", "Shared drives", "Спільні диски"))


def _segments(path: str) -> List[str]:
    return [_fold(x) for x in path.replace("\\", "/").split("/") if x]


def _after_home(segs: List[str], home: Optional[str]) -> Optional[List[str]]:
    if home:
        h = _segments(home)
        if h and segs[:len(h)] == h:
            return segs[len(h):]
    for i in range(min(len(segs), 4)):            # [c:] / [mnt, c] then users|home / <name> / ...
        if segs[i] in ("users", "home") and i + 2 <= len(segs) and (i == 0 or segs[:i][0] in ("mnt",) or segs[0].endswith(":")):
            return segs[i + 2:]
    return None


def cloud_folder(path: str, home: Optional[str] = None) -> Optional[str]:
    """The provider (`google_drive`, `onedrive`, `dropbox`, `icloud`, `box`, `pcloud`, `file_provider`, ...) when the
    path lies in a known cloud-synced location, else None. None means "not known by path", not "local": the app also
    checks the File Provider attribute and shared Drive folders. A pure string function (it never touches the disk, so
    Mac and Windows paths are testable anywhere); the leaning is toward reporting cloud, since a false positive only
    blocks a local delete."""
    segs = _segments(path)
    for i in range(len(segs) - 2):
        if segs[i] == "library" and segs[i + 1] == "cloudstorage":
            name = segs[i + 2]
            return next((p for k, p in _CLOUD_STORAGE_PROVIDERS if name.startswith(k)), "file_provider")
    for i in range(len(segs) - 1):
        if segs[i] == "library" and segs[i + 1] == "mobile documents":
            return "icloud"
    if len(segs) >= 2 and segs[0] == "volumes" and segs[1].startswith("googledrive"):
        return "google_drive"
    if any(s in _DRIVE_ROOTS for s in segs[:3]):  # G:\My Drive, /mnt/g/My Drive, localized names
        return "google_drive"
    rest = _after_home(segs, home)
    if rest:
        m = _HOME_FOLDERS.fullmatch(rest[0])
        if m:
            return _HOME_PROVIDER[m.group("n")]
    return None


def cloud_folder_on_disk(path, home=None) -> Optional[str]:
    """`cloud_folder` for the path as given and for its real path (a symbolic link into a cloud folder counts)."""
    h = os.fspath(home) if home is not None else str(Path.home())
    p = os.fspath(path)
    found = cloud_folder(p, h)
    if found:
        return found
    try:
        real = os.path.realpath(p)
    except OSError:
        return None
    return cloud_folder(real, h) if real != p else None
