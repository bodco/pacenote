"""SX3 inventory and dry run (spec 8.2 step 1, 1A.5): what a project folder would send, without sending anything.

`build_inventory(root, exclusions)` walks the project folder (symbolic links are neither followed nor listed for
upload), classifies every file (`classify`), applies the exclusions to the person's own files only, and returns:

- `upload`: the files that go to the server, with kind, origin, size and `needs_split` for the manifest. Never an
  excluded file and never a `mac_only` sidecar (voice prints stay on the Mac);
- `excluded`: count, bytes and a few example paths per rule (the pattern as written, or a size rule id), first match
  wins, so the per-rule sums equal the excluded total;
- `recordings` (bytes shown separately: "about 2.4 GB, of which recordings 2.1 GB"), `mac_only`, `pacenote`;
- `removable_m2`: the Pacenote files that M2 would remove from the Mac afterwards (origin `pacenote`, goes to the
  server). Zero when the folder is cloud-synced (spec 4.6): nothing is deleted there;
- `cloud`: the provider when the folder is in a known cloud location (by path; the File Provider attribute and shared
  Drive folders are the app's job).

The local evidence store lives in the application support folder, not in the project folder, so it is not part of this
walk; the migration adds it as its own step (engine-T8).
"""
from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from typing import Dict, List, NamedTuple, Optional

from . import classify as C
from . import exclusions as X

EXAMPLES = 5


class Entry(NamedTuple):
    rel: str
    size: int
    kind: str
    origin: str
    sidecar_class: Optional[str]
    needs_split: bool
    protected: bool = False


@dataclass
class Bucket:
    count: int = 0
    bytes: int = 0
    examples: List[str] = field(default_factory=list)

    def add(self, rel: str, size: int) -> None:
        self.count += 1
        self.bytes += size
        if len(self.examples) < EXAMPLES:
            self.examples.append(rel)

    def to_dict(self) -> dict:
        return {"count": self.count, "bytes": self.bytes, "examples": list(self.examples)}


@dataclass
class Inventory:
    root: str
    cloud: Optional[str] = None
    upload: List[Entry] = field(default_factory=list)
    upload_total: Bucket = field(default_factory=Bucket)
    excluded: Dict[str, Bucket] = field(default_factory=dict)
    excluded_total: Bucket = field(default_factory=Bucket)
    recordings: Bucket = field(default_factory=Bucket)
    mac_only: Bucket = field(default_factory=Bucket)
    pacenote: Bucket = field(default_factory=Bucket)
    removable_m2: Bucket = field(default_factory=Bucket)
    skipped_links: int = 0
    unreadable: int = 0

    def summary(self) -> dict:
        """The dry-run report: JSON-able, no per-file list (examples only)."""
        return {"root": self.root, "cloud": self.cloud, "upload": self.upload_total.to_dict(),
                "excluded": {"total": self.excluded_total.to_dict(),
                             "rules": {k: v.to_dict() for k, v in self.excluded.items()}},
                "recordings": self.recordings.to_dict(), "mac_only": self.mac_only.to_dict(),
                "pacenote": self.pacenote.to_dict(), "removable_m2": self.removable_m2.to_dict(),
                "skipped_links": self.skipped_links, "unreadable": self.unreadable}


def _walk(root: str, inv: Inventory) -> Dict[str, int]:
    sizes: Dict[str, int] = {}
    for dp, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for d in list(dirs):
            if os.path.islink(os.path.join(dp, d)):
                dirs.remove(d)                       # a linked folder is not followed and not uploaded
                inv.skipped_links += 1
        for f in sorted(files):
            p = os.path.join(dp, f)
            try:
                st = os.lstat(p)
            except OSError:
                inv.unreadable += 1
                continue
            if stat.S_ISLNK(st.st_mode):
                inv.skipped_links += 1
            elif stat.S_ISREG(st.st_mode):
                sizes[os.path.relpath(p, root).replace(os.sep, "/")] = st.st_size
    return sizes


def build_inventory(root, exclusions: Optional[X.Exclusions] = None, home=None) -> Inventory:
    """Scan `root` and decide, per file, what would be uploaded (nothing is read beyond the file's size)."""
    root = os.fspath(root)
    ex = exclusions if exclusions is not None else X.default_config()
    inv = Inventory(root=root, cloud=X.cloud_folder_on_disk(root, home))
    sizes = _walk(root, inv)
    names = set(sizes)
    for rel in sorted(sizes):
        size = sizes[rel]
        c = C.classify(rel, names)
        protected = c.origin == C.ORIGIN_PACENOTE or X.is_protected(rel)
        rule = None if protected else ex.decide(rel, size)
        if rule is not None:
            inv.excluded.setdefault(rule, Bucket()).add(rel, size)
            inv.excluded_total.add(rel, size)
            continue
        if c.origin == C.ORIGIN_PACENOTE:
            inv.pacenote.add(rel, size)
        if c.sidecar_class == C.CLASS_MAC_ONLY:
            inv.mac_only.add(rel, size)
            continue
        inv.upload.append(Entry(rel, size, c.kind, c.origin, c.sidecar_class, c.needs_split, protected))
        inv.upload_total.add(rel, size)
        if c.kind == "recording":
            inv.recordings.add(rel, size)
        if c.origin == C.ORIGIN_PACENOTE and inv.cloud is None:
            inv.removable_m2.add(rel, size)
    return inv


def dry_run(root, exclusions: Optional[X.Exclusions] = None, home=None) -> dict:
    """The migration dry run of spec 8.2 step 1 as a JSON-able dict (nothing is uploaded, nothing is changed)."""
    return build_inventory(root, exclusions, home).summary()
