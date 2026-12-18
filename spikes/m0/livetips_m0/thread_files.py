"""Ask threads B3 (spec research/spec-pacenote-ask-threads.md, owner 07.12): the files a thread's search may see.

The whole project folder and the folders added to the call, live/ (earlier call transcripts) and _notion/ (the
local Notion copy) included. Never: what the index never reads (rules/index.yaml skip_dirs: .git, node_modules,
secrets, archives, generated runs), hidden folders, files whose name says secret/token/password, the folder's
.livetipsignore, binary files, the other client's files (PB-70 client scope), anything outside the folders (a symlink
that leads out included). Read-only: nothing here writes.

One backend contract (list_files, read_file, grep, available): "local" reads this Mac's folders. Owner 07.12: when
Settings say the server is the source of truth, the thread must search the server's files of the project instead;
ServerFiles is that backend's place (cfg sources_of_truth = "server"). Until the server side exists it refuses
honestly, never local files in its place.
"""
import fnmatch
import os
import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import client_scope

NA = "(not available)"
# rules/index.yaml > skip_dirs (tests check that every one of them is here), plus build output
SKIP_DIRS = {".git", "node_modules", "repos", "_archived", ".livetips-index", "__pycache__", ".venv", "venv",
             ".idea", ".vscode", ".Trash", ".cache", "Secrets", "secrets", "_to_delete", "_archive", "_Archive",
             "runs", "_judge", "worktrees", "build", "dist", ".build"}
SKIP_DIR_GLOBS = ("wt-*",)
# review PB-179 r3: private keys and certificates too (id_rsa, *.pem, *.key, *.p12, *.pfx), anchored so a name like
# key-decisions.md stays readable
SECRET_NAME = re.compile(r"(secret|credential|password|token|\.env$|apikey|api_key|^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$"
                         r"|\.(pem|key|p12|pfx)$)", re.I)
IGNORE_FILE = ".livetipsignore"
MAX_BYTES = 2 * 1024 * 1024          # a bigger file is not read (exports are cut by the index the same way)
GREP_FILES_MAX = 4000                # files one grep walks at most
OUT_MAX = 12000


class SourcesUnavailable(Exception):
    pass


_SKIP_FOLDED = {d.casefold() for d in SKIP_DIRS}


def _skip_dir(name: str) -> bool:
    # case does not matter: a Mac disk is case-insensitive, so SECRETS/ is Secrets/ (client_scope folds names too)
    low = name.casefold()
    return low in _SKIP_FOLDED or name.startswith(".") or any(fnmatch.fnmatchcase(low, g) for g in SKIP_DIR_GLOBS)


def _load_ignore(base: Path) -> Tuple[list, list]:
    """The folder's .livetipsignore (recorder/src/semantic.py load_ignore: the same gitignore subset)."""
    names, anchored = [], []
    try:
        lines = (base / IGNORE_FILE).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return names, anchored
    for ln in lines:
        pat = ln.strip()
        if not pat or pat.startswith("#") or pat.startswith("!"):
            continue
        dir_only = pat.endswith("/")
        pat = pat.rstrip("/")
        lead = pat.startswith("/")
        pat = pat.lstrip("/")
        if pat:
            (anchored if lead or "/" in pat else names).append((pat.casefold(), dir_only))
    return names, anchored


def _ignored(parts: tuple, is_dir: bool, ignore) -> bool:
    """Patterns and names are compared case-folded (the Mac disk is case-insensitive)."""
    names, anchored = ignore
    if not parts:
        return False
    parts = tuple(p.casefold() for p in parts)
    for pat, dir_only in names:
        if (is_dir or not dir_only) and fnmatch.fnmatchcase(parts[-1], pat):
            return True
    rel = "/".join(parts)
    return any((is_dir or not dir_only) and fnmatch.fnmatchcase(rel, pat) for pat, dir_only in anchored)


def _clip(text: str, n: int = OUT_MAX) -> str:
    return text if len(text) <= n else text[:n] + "\n[... cut]"


class LocalFiles:
    """The project folder and the added folders on this Mac."""
    backend = "local"

    def __init__(self, roots: List[str], scope: Optional[dict] = None):
        self.roots: List[Path] = []
        for r in roots or []:
            if r and os.path.isdir(r):
                p = Path(os.path.realpath(os.path.expanduser(r)))
                if p not in self.roots:
                    self.roots.append(p)
        self.scope = scope
        self._ignore = {r: _load_ignore(r) for r in self.roots}

    def available(self) -> bool:
        return True

    # ------------------------------------------------------------ what may be seen
    def _root_of(self, real: Path) -> Optional[Path]:
        for r in self.roots:
            if real == r or r in real.parents:
                return r
        return None

    def _allowed(self, real: Path, is_dir: bool) -> bool:
        root = self._root_of(real)
        if root is None:
            return False
        parts = real.relative_to(root).parts
        dirs = parts if is_dir else parts[:-1]
        if any(_skip_dir(d) for d in dirs):
            return False
        if not is_dir and (parts[-1].startswith(".") or SECRET_NAME.search(parts[-1])):
            return False
        for i in range(1, len(parts) + 1):
            if _ignored(parts[:i], is_dir or i < len(parts), self._ignore[root]):
                return False
        return client_scope.side(self.scope, str(real)) != "other"

    def resolve(self, ref: str, want_dir: bool = False) -> Optional[Path]:
        """A path the model gave (relative to a folder, or absolute inside one) as a real allowed path, else None.
        The real path is checked, so a symlink that leads out of the folders is refused."""
        ref = str(ref or "").strip()
        if not ref or "\x00" in ref:
            return None
        cands = []
        if ref.startswith(("/", "~")):
            cands.append(Path(os.path.expanduser(ref)))
        else:
            cands += [r / ref for r in self.roots]
        for c in cands:
            try:
                real = Path(os.path.realpath(c))
            except (OSError, ValueError):
                continue
            if not real.exists() or real.is_dir() != want_dir:
                continue
            if self._allowed(real, want_dir):
                return real
        return None

    def rel(self, real: Path) -> str:
        root = self._root_of(real)
        return real.relative_to(root).as_posix() if root else str(real)

    def _walk(self, start: Optional[Path] = None):
        """Every allowed text-looking file under the folders (or under one allowed folder), sorted."""
        bases = [start] if start else self.roots
        n = 0
        for base in bases:
            for dirpath, dirs, fnames in os.walk(base):
                d = Path(dirpath)
                dirs[:] = sorted(x for x in dirs if not os.path.islink(d / x) and self._allowed(d / x, True))
                for f in sorted(fnames):
                    p = d / f
                    if os.path.islink(p):
                        real = Path(os.path.realpath(p))
                        if not real.is_file() or not self._allowed(real, False):
                            continue
                    elif not self._allowed(p, False):
                        continue
                    n += 1
                    if n > GREP_FILES_MAX:
                        return
                    yield p

    @staticmethod
    def _text(p: Path) -> Optional[str]:
        try:
            if p.stat().st_size > MAX_BYTES:
                return None
            data = p.read_bytes()
        except OSError:
            return None
        if b"\x00" in data[:4096]:
            return None
        return data.decode("utf-8", errors="replace")

    # ------------------------------------------------------------ the tools
    def list_files(self, path: str = "", pattern: str = "*", limit: int = 200) -> str:
        if str(path or "").strip() in ("", ".", "/"):
            bases = self.roots
        else:
            b = self.resolve(path, want_dir=True)
            if b is None:
                return NA
            bases = [b]
        out = []
        for b in bases:
            try:
                kids = sorted(b.iterdir())
            except OSError:
                continue
            for k in kids:
                is_dir = k.is_dir()
                real = Path(os.path.realpath(k))
                if not self._allowed(real, is_dir) or (k.is_symlink() and self._root_of(real) is None):
                    continue
                if not is_dir and not fnmatch.fnmatchcase(k.name, pattern or "*"):
                    continue
                out.append(self.rel(k) + ("/" if is_dir else ""))
                if len(out) >= limit:
                    break
        return "\n".join(out) or "(empty)"

    def read_file(self, path: str, offset: int = 1, lines: int = 200) -> str:
        p = self.resolve(path)
        text = self._text(p) if p else None
        if text is None:
            return NA
        rows = text.splitlines()
        start = max(1, int(offset or 1))
        n = max(1, min(int(lines or 200), 800))
        part = rows[start - 1:start - 1 + n]
        body = "\n".join("%d\t%s" % (start + i, r[:2000]) for i, r in enumerate(part))
        left = len(rows) - (start - 1 + len(part))
        head = "%s (%d lines)\n" % (self.rel(p), len(rows))
        return _clip(head + body + ("\n[... %d more lines]" % left if left > 0 else ""))

    def grep(self, pattern: str, path: str = "", limit: int = 60) -> str:
        pat = str(pattern or "").strip()
        if not pat:
            return "(empty pattern)"
        try:
            rx = re.compile(pat, re.I)
        except re.error:
            rx = re.compile(re.escape(pat), re.I)
        if str(path or "").strip() in ("", ".", "/"):
            files = self._walk()
        else:
            d = self.resolve(path, want_dir=True)
            f = None if d else self.resolve(path)
            if d is None and f is None:
                return NA
            files = self._walk(d) if d else [f]
        out = []
        for p in files:
            text = self._text(p)
            if text is None:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    out.append("%s:%d: %s" % (self.rel(p), i, line.strip()[:300]))
                    if len(out) >= limit:
                        return _clip("\n".join(out) + "\n[... more matches]")
        return _clip("\n".join(out)) if out else "(no matches)"


_URL = re.compile(r"^https?://", re.I)


def ref_shown(ref: str, scope: Optional[dict] = None, root: Optional[str] = None) -> bool:
    """A source a thread answer names (a path or a URL, as the model wrote it) may be shown in the call's notes, Copy,
    Export and Notion page only when the search itself could read it (PB-179 r5): a web URL, or a path with no hidden or
    skipped folder (Secrets/, node_modules/, ...), no hidden file, no secret, private key or certificate name, not in
    the project's .livetipsignore and not another client's (PB-70). By name only: the file need not exist."""
    r = str(ref or "").strip()
    if not r or "\x00" in r:
        return False
    if _URL.match(r):
        return True
    base = (scope or {}).get("root") or root
    p = r.replace("\\", "/")
    absolute = p.startswith(("/", "~")) or re.match(r"^[A-Za-z]:/", p) is not None
    full = os.path.expanduser(p) if absolute else (os.path.join(base, p) if base else p)
    rel = p
    if absolute and root:
        try:
            rr = os.path.relpath(os.path.realpath(full), os.path.realpath(os.path.expanduser(root)))
            if not rr.startswith(".."):
                rel = rr.replace("\\", "/")
        except ValueError:
            pass
    parts = tuple(x for x in rel.split("/") if x not in ("", "."))
    if not parts:
        return False
    # the name as written and without a line locator ("server.pem:12", "web.key#L4", "id_rsa (line 3)")
    bare = re.split(r"[:#( ]", parts[-1], maxsplit=1)[0]
    if any(n.startswith(".") or SECRET_NAME.search(n) for n in (parts[-1], bare)):
        return False
    if any(_skip_dir(d) for d in parts[:-1] if d != "~"):
        return False
    if root and (not absolute or rel != p):          # a path inside the project: its .livetipsignore too
        ignore = _load_ignore(Path(os.path.expanduser(root)))
        if any(_ignored(parts[:i], i < len(parts), ignore) for i in range(1, len(parts) + 1)):
            return False
    return client_scope.side(scope, full) != "other"


class ServerFiles:
    """The server's files of the project (owner 07.12: when the server is the source of truth). Same contract as
    LocalFiles; not built yet, so every call says so and the thread reports it instead of reading stale local files."""
    backend = "server"

    def __init__(self, cfg: dict):
        self.cfg = cfg or {}

    def available(self) -> bool:
        return False

    def _no(self, *a, **k):
        raise SourcesUnavailable("the server's project files are not available yet")

    list_files = read_file = grep = _no


def files_for(cfg: dict, roots: List[str], scope: Optional[dict] = None):
    """The thread's file backend: the server's when Settings say it is the source of truth, else this Mac's."""
    if str((cfg or {}).get("sources_of_truth") or "").lower() == "server":
        return ServerFiles(cfg)
    return LocalFiles(roots, scope=scope)
