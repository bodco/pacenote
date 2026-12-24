"""SX3 classifier (spec 2.3, 2.4, 8.5): the `kind` and the `origin` of a file in a project folder, and the class of every
call sidecar suffix.

`origin` is `pacenote` only for the known call layout and for the exact file names Pacenote's code writes in
`live/sources/`, `live/google/` and `.work/`. Everything else is `own`, including a file the person put into one of
those folders. `own` files are never removed from the Mac and never overwritten in an M3 copy, so every doubt
ends as `own`. `origin` says nothing about who may read a file (that follows the path, spec 3.2).

Classes of a call sidecar (spec 2.4): `upload` (goes to the server as it is) and `mac_only` (voice prints: never
leaves the Mac). `.speakers.json` is `upload` after the allowlist split (engine-T2), see NEEDS_SPLIT. A suffix with no
class here fails tests/test_sx3_classify.py: a new file cannot ship without saying whether it holds voice data.

Pure functions on relative POSIX paths from the project folder; the only file access is classify_tree.
"""
from __future__ import annotations

import os
import re
from typing import Collection, Dict, NamedTuple, Optional

from .. import call_layout as CL

ORIGIN_PACENOTE = "pacenote"
ORIGIN_OWN = "own"
CLASS_UPLOAD = "upload"
CLASS_MAC_ONLY = "mac_only"

# Every suffix passed to a sidecar helper by recorder/src, recorder/bin (`lt`'s `sc`), spikes/m0/livetips_m0 and
# app/Sources (scan of 11.12.2026, `lt` added 17.12.2026 by PB-122-int-F; the tests keep this list complete). The Swift
# app writes the same names with an ".app" stem; see sidecar_class. A writer's `.lock` file has no class (it is `own`
# here); `.notes-owed` (PB-377) names a manifest entry only, never a file on disk; the migration and the workspace upload leave it out by name (migrate.is_work_lock), as the app's register does.
_UPLOAD = (
    ".actions.jsonl .agenda.json .analysis.json .app.context.md .app.held.jsonl .app.llm.jsonl .app.run.json .app.summary.json "
    ".app.threads.jsonl .app.timing.jsonl .app.tips.jsonl .brief.md .brief.orig.md .brief.prev.md .brief.preverify.md "
    ".cards-fired.jsonl .cards.json .clean.md .context-correction.txt .context.json .crm-log.json .crm.json .crm.md "
    ".decision-register.json .deck.json .digest.md .drive.json .edits.jsonl .facts.json .feedback.jsonl .inbox.jsonl "
    ".judge .late.jsonl .meet.md .named.md .notes-owed .notes.md .notion-blocks.json .notion-blocks.pending.json .notion-page.json .notion.json "
    ".outlang.json .outline.json .phone-notes.json .polls.jsonl .prep-usage.json .prep.json .prompts.json .quality.json .sales.json "
    ".semantic-summary.json .semantic.jsonl .semantic.npz .sheet-check.json .sheet-live.json .sheet.json .sheet.md "
    ".sheet.request.json .sheet.reuse.json .sheet.sameday-fails.json .sheet.sources.json .slides.json .slides.prev.json "
    ".speakers.json .state.json .sync.json .threads.jsonl "
    ".timing.jsonl .tips.jsonl .verify.json"
).split()
_MAC_ONLY = (".voices.json",)

SIDECAR_CLASS: Dict[str, str] = {**{s: CLASS_UPLOAD for s in _UPLOAD}, **{s: CLASS_MAC_ONLY for s in _MAC_ONLY}}
# Suffixes the code builds from a number: ".sheet.v<N>.json" (build.py, MeetingSheetView.swift).
SIDECAR_PATTERNS = ((re.compile(r"^\.sheet\.v\d+\.json$"), CLASS_UPLOAD),)
# Uploaded only after the voice vectors and unknown keys are removed (engine-T2, spec 2.4).
NEEDS_SPLIT = frozenset({".speakers.json"})


def sidecar_class(suffix: str) -> Optional[str]:
    """`upload`, `mac_only` or None (no class: the suffix test fails, and a file with it is `own`)."""
    if not suffix.startswith("."):
        return None
    for s in (suffix, "." + suffix[len(".app."):] if suffix.startswith(".app.") else None):
        if s is None:
            continue
        if s in SIDECAR_CLASS:
            return SIDECAR_CLASS[s]
        for rx, cls in SIDECAR_PATTERNS:
            if rx.match(s):
                return cls
    return None


def _split_needed(suffix: str) -> bool:
    return suffix in NEEDS_SPLIT or (suffix.startswith(".app.") and "." + suffix[len(".app."):] in NEEDS_SPLIT)


class Classified(NamedTuple):
    kind: str                       # an `objects.kind` of spec 2.3
    origin: str                     # "pacenote" or "own"
    sidecar_class: Optional[str] = None    # for a call sidecar in .work/: "upload" or "mac_only"
    needs_split: bool = False       # `.speakers.json`: upload only the allowlisted keys


_OWN = Classified("project_file", ORIGIN_OWN)

_VISIBLE_KIND = {".md": "transcript", ".app.md": "transcript_app", ".notes.md": "notes", ".app.notes.md": "notes_app",
                 ".brief.md": "brief", ".app.brief.md": "brief_app"}
_CALL_FOLDER = re.compile(r"^(\d{4}-\d{2}-\d{2})-([^.]+)$")
# CaptureFiles.base: BrowserURL.slug (a-z, 0-9 and single dashes, at most 48 characters) + "-" + yyyyMMdd-HHmmss
_CAPTURE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-\d{8}-\d{6}\.(?:html|txt)$")
# GoogleDriveCopy.fileName and GoogleService.copy: google-file-<id16>.<ext> and google-<doc|sheet|slides|file>-<id16>.md
_GOOGLE_FILE = re.compile(r"^google-file-[A-Za-z0-9_-]{1,16}\.[A-Za-z0-9]{1,5}$")
_GOOGLE_LINK = re.compile(r"^google-(?:doc|sheet|slides|file)-[A-Za-z0-9_-]{1,16}\.md$")
# sheet/web.py: <slug of the host>-<slug of the path>[-<n>].txt in .work/web/<host>/ (MeetingSheetDraft.siteFolder)
_WEB_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
_WEB_PATH = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.txt$")


def _web_page(host: str, name: str) -> bool:
    """`name` starts with web.py's slug of the folder's host (no "www.") and a dash; any other name is the person's."""
    h = host.lower()
    h = h[4:] if h.startswith("www.") else h
    prefix = re.sub(r"[^a-z0-9]+", "-", h).strip("-")[:48].strip("-") + "-"
    return len(prefix) > 1 and name.startswith(prefix) and bool(_WEB_PATH.match(name[len(prefix):]))
# RecordingFiles: <stem>.recording[-n].mp4|m4a and <stem>.recording.json in <project>/video/
_STEM = r"\d{4}-\d{2}-\d{2}-\d{4}-[^./]+"
_RECORDING = re.compile(rf"^({_STEM})\.recording(?:-\d+)?\.(?:mp4|m4a)$")
_RECORDING_META = re.compile(rf"^({_STEM})\.recording\.json$")


def _call_file(folder_date_slug: Optional[str], name: str, where: str) -> Optional[Classified]:
    """A file of the call layout. `where`: "flat" (legacy, directly in live/), "top" (a call folder) or "work"."""
    p = CL.parse(name)
    if not p:
        return None
    if folder_date_slug is not None and folder_date_slug != CL.folder_name(p["date"], p["slug"]):
        return None
    visible = CL.visible(name)
    rest = p["rest"]
    if visible and where in ("flat", "top"):
        return Classified("sheet_md" if p["prep"] else _VISIBLE_KIND[rest], ORIGIN_PACENOTE)
    if not visible and where in ("flat", "work"):
        cls = sidecar_class(rest)
        if cls is not None:
            return Classified("work_archive", ORIGIN_PACENOTE, cls, _split_needed(rest))
    return None


def _norm(rel: str) -> Optional[str]:
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    parts = rel.split("/")
    if not rel or any(x in ("", ".", "..") for x in parts):
        return None
    return rel


def classify(rel: str, names: Optional[Collection[str]] = None) -> Classified:
    """Kind and origin of the file at `rel`, a path inside the project folder.

    `names` is the set of every relative path in the folder. A recording counts as Pacenote's only when its
    `.recording.json` is in `names` (spec 2.3); without `names` it is `own`, since a doubt never makes a file removable."""
    rel = _norm(rel)
    if rel is None:
        return _OWN
    parts = rel.split("/")
    name = parts[-1]
    if parts[0] == "live":
        r = parts[1:]
        if not r:
            return _OWN
        if len(r) == 1:
            if name == "commitments.jsonl":
                return Classified("register", ORIGIN_PACENOTE)
            if name == "lessons.md":
                return Classified("lessons", ORIGIN_PACENOTE)
            return _call_file(None, name, "flat") or _OWN
        if r[0] == "sources" and len(r) == 2 and _CAPTURE.match(name):
            return Classified("project_file", ORIGIN_PACENOTE)
        if r[0] == "google" and len(r) == 2 and (_GOOGLE_FILE.match(name) or _GOOGLE_LINK.match(name)):
            return Classified("google_copy", ORIGIN_PACENOTE)
        if r[0] in ("sources", "google") or not _CALL_FOLDER.match(r[0]):
            return _OWN
        folder = r[0]
        if len(r) == 2:
            return _call_file(folder, name, "top") or _OWN
        if r[1] == CL.WORK_DIR:
            if len(r) == 3:
                return _call_file(folder, name, "work") or _OWN
            if len(r) == 5 and r[2] == "web" and _WEB_HOST.match(r[3]) and _web_page(r[3], name):
                return Classified("web_pages", ORIGIN_PACENOTE)
        return _OWN
    if parts[0] == "video" and len(parts) == 2:
        m = _RECORDING_META.match(name)
        if m:
            return Classified("recording_meta", ORIGIN_PACENOTE)
        m = _RECORDING.match(name)
        if m:
            if names is None or f"video/{m.group(1)}.recording.json" not in names:
                return _OWN
            return Classified("recording", ORIGIN_PACENOTE)
    return _OWN


def classify_tree(root) -> Dict[str, Classified]:
    """Every file under the project folder `root` (relative POSIX path -> Classified). Symbolic links are not followed."""
    root = os.fspath(root)
    rels = []
    for dp, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            rels.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
    names = set(rels)
    return {r: classify(r, names) for r in rels}
