"""PB-52 G2 (S1): deterministic ingest of a project into its evidence store (spec sections 5, 6 and 7.1).

    ingest(store, root, hidden_calls=None, revoked=None, web_dirs=(), valid_from=None, embedder=None, ...) -> report
    apply_state(store, hidden_calls=None, revoked=None)    the state-only pass (no model, network or embed request)
    apply_pending(store)                                    the unapplied lines of the state-request log, in file order
    relabel(store, added)                                   the snippet split on an added label (spec section 5.2)

Free and exact: no model request. Vectors only through the `embedder` the caller passes (the loopback bge-m3 server,
or a stub in tests); without one, vec stays NULL and a later pass fills it.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import struct
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .. import call_layout as CL
from .. import rehearsal_memory as RM
from .. import client_scope as CS
from .. import commitments as CM
from .. import identity as ID
from .. import notion_links as NL
from ..sheet import lookup as LK
from . import store as S

CALL_KINDS = ("transcript", "notes", "brief", "sheet", "link_sidecar")
NO_EXTRACT = ("brief", "sheet", "link_sidecar", "register", "tracker")
FILE_KINDS = ("file", "transcript", "notes", "brief", "sheet", "link_sidecar", "project_state", "web_page")
# PB-273: a brief is written over minutes by a preparation (settle_s). Notes are not: the pass right after a call's
# notes must read them, and a sheet's every revision is its own record.
SETTLE_KINDS = ("brief",)
START_RX = re.compile(r"^-\s*(?:Start|Початок):\s*(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d(?::\d\d)?)", re.M)
STAMP_RX = re.compile(r"^\s*(?:-\s*)?\[(\d{1,2}):(\d\d)(?::(\d\d))?\]")
SPEAKER_RX = re.compile(r"^\s*\[[\d:]+\]\s*([^:(]{1,60}?)\s*(?:\((?:yue|haw|[a-z]{2})\))?:")
DATE_RX = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
NOTION_ID_RX = re.compile(r"([0-9a-f]{32})|([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
GOOGLE_COPY_RX = re.compile(r"^google-file-([A-Za-z0-9_-]{1,64})\.[^.]+$")
SECTION = {"decisions": "d", "рішення": "d", "risks": "r", "ризики": "r"}


# ---------------------------------------------------------------- text and time

def normalise(text: str) -> str:
    """Line endings normalised and trailing spaces dropped (spec section 5.2 item 2)."""
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(ln.rstrip() for ln in t.split("\n")).strip("\n")


def read_text(path: str) -> str:
    from ..sheet import readers
    p = str(path)
    from ..sheet import verbatim as V
    clean = V.sheet_file_text(p)          # PB-102 (review round 1): a sheet file is stored without its Verbatim copies
    if clean is not None:
        return normalise(LK._jsonl_text(clean) if p.endswith(".json") else clean)
    if p.endswith((".json", ".jsonl")):
        try:
            return normalise(LK._jsonl_text(Path(p).read_text(encoding="utf-8", errors="replace")))
        except OSError:
            return ""
    r = readers.read(p)
    return normalise(r.get("text") or "")


# ---------------------------------------------------------------- PB-359: a data file is kept up to a limit

SOURCE_DEFAULTS = {"data_chars": 200000, "prose_chars": 2000000,
                   "data_ext": [".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xlsx", ".xls", ".log", ".txt"],
                   "heal_batch": 500, "compact_free_ratio": 0.5, "compact_min_free_bytes": 64 * 1024 * 1024,
                   "compact_max_live_bytes": 2 * 1024 ** 3, "compact_disk_margin_bytes": 256 * 1024 * 1024}
CUT_KINDS = ("file",)       # transcripts, notes, briefs, sheets, decisions, the register and the Tracker: never cut
CUT_META = "cut_sources"    # meta: {source id: {"kept": characters, "bytes": file size}} of the cut active sources


def source_rules(rules_dir=None) -> dict:
    """rules/index.yaml > evidence_sources over SOURCE_DEFAULTS (a missing file, key or yaml module keeps the default)."""
    out = dict(SOURCE_DEFAULTS)
    try:
        import yaml
        from .. import gentle as GT
        doc = yaml.safe_load((Path(rules_dir or GT.RULES_DIR) / "index.yaml").read_text(encoding="utf-8")) or {}
        sec = doc.get("evidence_sources") if isinstance(doc, dict) else None
        if isinstance(sec, dict):
            out.update({k: v for k, v in sec.items() if k in SOURCE_DEFAULTS and v is not None})
    except Exception:  # noqa: BLE001
        pass
    return out


def char_limit(path_or_uri: str, rules: dict) -> int:
    """The characters a file of a cut kind keeps: data_chars for a table or data file, prose_chars for the rest."""
    ext = os.path.splitext(str(path_or_uri))[1].lower()
    data = {str(x).lower() for x in rules.get("data_ext") or ()}
    return int(rules["data_chars"] if ext in data else rules["prose_chars"]) or 0


def _cut_text(text: str, limit: int) -> str:
    """The first `limit` characters, ended at the last line end when one is in the second half (whole rows)."""
    if len(text) <= limit:
        return text
    at = text.rfind("\n", 0, limit + 1)
    return text[:at if at >= limit // 2 else limit]


def read_capped(path: str, kind: str, rules: dict) -> tuple:
    """(text, cut) of one file: read_text for a kind that is never cut or a file under its limit (the same text, so
    the same content hash as before PB-359); a longer one keeps its first char_limit characters at a line end and
    cut = {"kept": characters, "bytes": size on disk}. A text file over the limit in bytes is never read whole: at most
    limit + 1 characters come off the disk. Office files and PDFs are parsed by their reader and cut after it."""
    if kind not in CUT_KINDS:
        return read_text(path), None
    limit = char_limit(path, rules)
    p = str(path)
    try:
        size = os.path.getsize(p)
    except OSError:
        return read_text(path), None
    if limit <= 0:
        return read_text(path), None
    from ..sheet import readers
    from ..sheet import verbatim as V
    low = p.lower()
    if size > limit and low.endswith(readers.TEXT_EXT) and not V.SHEET_FILE.search(p):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                raw = f.read(limit + 1)
        except OSError:
            return "", None
        if len(raw) > limit:
            head = _cut_text(raw, limit)
            raw = None
            if low.endswith((".json", ".jsonl")):
                head = LK._jsonl_text(head)
            elif head.startswith(readers.READ_HEAD) and readers.COPY_NAME.match(os.path.basename(p)):
                head = readers._from_copy(head).get("text") or ""
            text = _cut_text(normalise(head), limit)
            return text, {"kept": len(text), "bytes": size}
    text = read_text(path)
    if len(text) <= limit:
        return text, None
    text = _cut_text(text, limit)
    return text, {"kept": len(text), "bytes": size}


def cut_reason(cut: dict) -> str:
    return "cut: first {} characters of a {}-byte file".format(int(cut.get("kept") or 0), int(cut.get("bytes") or 0))


def _local_utc(day: str, clock: str = "00:00:00") -> str:
    """A local wall time of this Mac (the recorder writes call starts without a zone) as full UTC."""
    if len(clock) == 5:
        clock += ":00"
    return S.utc(_dt.datetime.fromisoformat("{}T{}".format(day, clock)))


def _name_day(rel: str) -> str:
    m = DATE_RX.search(os.path.basename(rel)) or DATE_RX.search(rel)
    if not m:
        return ""
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return ""


def call_start(text: str, rel: str) -> str:
    """The transcript header "- Start: YYYY-MM-DD HH:MM:SS" (local time, spec section 6), else the date in the
    folder or file name at 00:00 local; "" when neither."""
    m = START_RX.search(text[:2000] or "")
    if m:
        try:
            return _local_utc(m.group(1), m.group(2))
        except ValueError:
            pass
    d = _name_day(rel)
    return _local_utc(d) if d else ""


def line_times(text: str, start_utc: str) -> Dict[int, str]:
    """{line number: UTC} of the transcript's [HH:MM:SS] lines: local clock times on the call start's local date,
    the next date once the clock goes past midnight."""
    if not start_utc:
        return {}
    start = _dt.datetime.fromisoformat(start_utc.replace("Z", "+00:00")).astimezone()
    day = start.date()
    out, prev = {}, None
    for n, ln in enumerate(text.split("\n"), 1):
        m = STAMP_RX.match(ln)
        if not m:
            continue
        sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
        if prev is not None and sec < prev:
            day = day + _dt.timedelta(days=1)
        prev = sec
        local = _dt.datetime.combine(day, _dt.time(sec // 3600 % 24, sec // 60 % 60, sec % 60))
        out[n] = S.utc(local)
    return out


def first_valid_from(kind: str, rel: str, text: str, mtime: float, observed: str) -> str:
    """valid_from of revision 1 (spec section 6): a transcript starts at its call start; every other file-backed kind at
    the later of its mtime and the date in its name at 00:00 local. Never later than observed_at."""
    if kind == "transcript":
        v = call_start(text, rel)
        if v:
            return min(v, observed)
    cands = [S.utc(mtime)] if mtime else []
    d = _name_day(rel)
    if d:
        cands.append(_local_utc(d))
    v = max(cands) if cands else observed
    return min(v, observed)


def next_valid_from(prev_from: str, mtime: float, observed: str) -> str:
    """Revision 2 and later: the mtime when it is later than the previous revision's valid_from (cut to observed_at),
    otherwise observed_at (a restore or a sync with an older mtime never shows the change too early)."""
    m = S.utc(mtime) if mtime else ""
    if m and m > prev_from:
        return min(m, observed)
    return max(observed, prev_from)


# ---------------------------------------------------------------- vectors

def pack(vec) -> Optional[bytes]:
    if vec is None:
        return None
    vals = [float(x) for x in vec]
    return struct.pack("<{}e".format(len(vals)), *vals)


class LoopbackEmbedder:
    """The bundled bge-m3 server on 127.0.0.1 (embed_server.py). Down or slow: None, vectors stay NULL."""

    def __init__(self, port: int = 11435, timeout: float = 20.0, batch: int = 0, pacer=None):
        self.port, self.timeout, self.requests = port, timeout, 0
        # PB-166: a pass (gentle()) sends small batches with a pause after each and stops while the app holds project
        # memory or the Mac is under load; a preparation's one-line query (related.py) keeps batch 0: one request
        self.batch, self.pacer = max(0, int(batch)), pacer
        self.server_cpu_s = None            # PB-273: the server's CPU seconds from its last reply (None: not ours)
        self.server_backend = None          # PB-273: "coreml" or "cpu" from its last reply
        # PB-347: a pass's PassLimits.held: a request in flight is given up at a hold (checked every stop_poll_s)
        self.stop: Optional[Callable[[], bool]] = None
        self.stop_poll_s = 0.5

    @classmethod
    def gentle(cls, port: int = 11435, timeout: float = 20.0, limits=None) -> "LoopbackEmbedder":
        """The embedder of a pass: rules/index.yaml > gentle (batch, pause, load yield, the app's hold file, the
        indexer CPU budget: the server's CPU from its replies plus this process). limits (PB-347): the pass's
        PassLimits; it counts the server's CPU, and a hold ends a budget sleep and a request in flight."""
        from .. import gentle as GT
        from .. import routing as R
        cfg = GT.load()
        hold = Path(R.default_state_path()).with_name(str(cfg.get("hold_file") or "index-hold.json"))
        e = cls(port, timeout, batch=int(cfg["pass"].get("batch") or 8))
        # review r1: the budget paces only while the server answers on CoreML (on the CPU model a batch costs 80-160
        # CPU seconds and the budget would stop the pass after almost every batch); None = no budget
        e.pacer = GT.Pacer(cfg, hold_path=hold,
                           cpu_meter=lambda: (e.server_cpu_s or 0.0) + time.process_time()
                           if e.server_backend not in (None, "cpu") else None)
        if limits is not None:
            limits.server_cpu = lambda: e.server_cpu_s
            e.stop = e.pacer.stop = limits.held
        return e

    def __call__(self, texts: List[str]):
        if not self.batch or (len(texts) <= self.batch and self.pacer is None):
            return self._one(texts)
        if not self._up():
            return None                     # down: no pacing, no wait (the vectors stay NULL as before)
        out: list = []
        for j in range(0, len(texts), self.batch):
            if self.pacer is not None and not self.pacer.go():
                break                       # held, on battery or under load: stop this source, never wait for it to
                                            # end (the pause between batches does run inside the source's write)
            part = texts[j:j + self.batch]
            got = self._one(part)
            if got is None or len(got) != len(part):
                break                       # down or slow: the rest stays NULL and embed_missing catches up later
            out.extend(got)
        return out or None                  # callers zip: the vectors that came back go to the first texts

    def _up(self) -> bool:
        import socket
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                return True
        except OSError:
            return False

    def _post(self, body: bytes):
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:{}/api/embed".format(self.port), data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError):
            return None

    def _post_or_stop(self, body: bytes):
        """PB-347: the request on a helper thread while stop() is polled; at a hold the answer is given up (the pass
        stops within a second; the server finishes that one batch and its answer is dropped with the thread)."""
        import threading
        box: list = []
        t = threading.Thread(target=lambda: box.append(self._post(body)), name="embed-request", daemon=True)
        t.start()
        while t.is_alive():
            t.join(self.stop_poll_s)
            if t.is_alive() and self.stop():
                return None
        return box[0] if box else None

    def _one(self, texts: List[str]):
        if not self._up():
            return None
        if self.stop is not None and self.stop():
            return None
        self.requests += 1
        body = json.dumps({"model": "bge-m3", "input": texts}).encode("utf-8")
        d = self._post(body) if self.stop is None else self._post_or_stop(body)
        if not isinstance(d, dict):
            return None
        if isinstance(d.get("cpu_s"), (int, float)):
            self.server_cpu_s = float(d["cpu_s"])
        if isinstance(d.get("backend"), str):
            self.server_backend = d["backend"]
        return d.get("embeddings")


# ---------------------------------------------------------------- the walk

def _rel(root: str, p: str) -> str:
    return os.path.relpath(p, root).replace(os.sep, "/")


def classify_live(rel: str) -> Optional[dict]:
    """A file under live/: its kind, origin and call key, or None (logs, service files, the register)."""
    name = rel.rsplit("/", 1)[-1]
    parts = rel.split("/")
    if parts[:2] == ["live", "google"]:
        m = GOOGLE_COPY_RX.match(name)
        return {"kind": "file", "origin": "primary", "ext_id": m.group(1)[:16] if m else None} if m else None
    if ".work" in parts and "web" in parts:
        if name.endswith(".txt"):
            return {"kind": "web_page", "origin": "primary"}
        return None
    p = CL.parse(name)
    if not p:
        return None
    rest = p["rest"]
    key = ID.call_stem(name)
    if rest.endswith(".notion.json"):
        return {"kind": "link_sidecar", "origin": "pm", "call_key": key}
    if rest in (".notes.md", ".app.notes.md"):
        return {"kind": "notes", "origin": "derived", "call_key": key}
    if rest in (".brief.md", ".app.brief.md"):
        return {"kind": "brief", "origin": "derived", "call_key": key}
    if rest in (".sheet.md", ".sheet.json"):
        return {"kind": "sheet", "origin": "derived", "call_key": key}
    if rest in (".md", ".app.md"):
        return {"kind": "transcript", "origin": "primary", "call_key": key}
    return None


def _notion_ext(path: str) -> Optional[str]:
    m = NOTION_ID_RX.search(os.path.basename(path))
    if not m:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                m = NOTION_ID_RX.search(f.read(2000))
        except OSError:
            m = None
    return (m.group(1) or m.group(2)).replace("-", "").lower() if m else None


SYNC_EXCLUSIONS_FILE = ("sx3", "project-exclusions.json")      # under the support folder (app ProjectExclusionStore)
SYNC_EXCLUDED_WHY = "excluded from sync"


def project_exclusions(slug: str):
    """PB-422: the sync exclusion list of the project `slug`, the one the Mac applies to every sync op
    (`<support>/sx3/project-exclusions.json`, {slug: {"exclusions": Exclusions.to_dict(), ...}}). A project with no
    list of its own, or a file that cannot be read, has the defaults (never an empty list)."""
    from ..sx3 import exclusions as X
    try:
        d = json.loads(S.support_dir().joinpath(*SYNC_EXCLUSIONS_FILE).read_text(encoding="utf-8"))
        e = d.get(slug) if slug and isinstance(d, dict) else None
        if isinstance(e, dict) and isinstance(e.get("exclusions"), dict):
            return X.Exclusions.from_dict(e["exclusions"])
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return X.default_config()


def _sync_excluded(out: Dict[str, dict], exclusions) -> set:
    """PB-422: the uris of `out` the sync exclusions hide, decided as sx3.inventory does: only the person's own files
    (a file the classifier calls Pacenote's, and a recording, are never excluded), with the file's size."""
    from ..sx3 import classify as C
    from ..sx3 import exclusions as X
    hidden = set()
    for rel, info in out.items():
        if C.classify(rel).origin == C.ORIGIN_PACENOTE or X.is_protected(rel):
            continue
        try:
            size = os.path.getsize(info["path"])
        except OSError:
            size = None
        if exclusions.decide(rel, size) is not None:
            hidden.add(rel)
    return hidden


def walk(root: str, web_dirs: Iterable[str] = (), exclusions=None, dropped: Optional[set] = None) -> Dict[str, dict]:
    """{uri: {kind, origin, path, call_key, ext_id, title}} of every file source of the project (spec section 5.1).
    PB-422: without the files the sync exclusions hide (`exclusions`, sx3.exclusions.Exclusions; None: the defaults);
    their uris go to `dropped` when it is given."""
    from ..sheet import sources as SRC
    from ..sx3 import exclusions as X
    out: Dict[str, dict] = {}
    files, _excluded = SRC.folder_files(root)
    for c in files:
        rel = _rel(root, c["path"])
        if rel.startswith("pacenote/") and rel.rsplit("/", 1)[-1] in ("decisions.md", "answer-cards.md"):
            out[rel] = {"kind": "project_state", "origin": "primary", "path": c["path"]}
        else:
            out[rel] = {"kind": "file", "origin": "primary", "path": c["path"]}
    live = os.path.join(root, "live")
    for d, dirs, names in os.walk(live):
        dirs[:] = sorted(x for x in dirs if x in (".work", "web") or not x.startswith(".")
                         or os.path.basename(d) == ".work")
        for n in sorted(names):
            if n.startswith("."):
                continue
            p = os.path.join(d, n)
            rel = _rel(root, p)
            info = classify_live(rel)
            if info:
                out[rel] = dict(info, path=p)
    notion = os.path.join(root, "_notion")
    for d, dirs, names in os.walk(notion):
        dirs[:] = sorted(x for x in dirs if not x.startswith((".", "_archived")))
        for n in sorted(names):
            p = os.path.join(d, n)
            if n.startswith(".") or not n.lower().endswith((".md", ".txt")):
                continue
            rel = _rel(root, p)
            kind = "project_state" if "current state" in n.lower() else "file"
            out[rel] = {"kind": kind, "origin": "derived" if kind == "project_state" else "primary", "path": p,
                        "ext_id": _notion_ext(p)}
    # PB-422 (spec 1A.5): a file excluded from sync is not project memory either. The web folders below are outside
    # the project folder and never synced, so the list does not apply to them
    hidden = _sync_excluded(out, exclusions if exclusions is not None else X.default_config())
    for rel in hidden:
        del out[rel]
    if dropped is not None:
        dropped |= hidden
    for wd in web_dirs or ():
        wd = os.path.realpath(os.path.expanduser(wd))
        for d, dirs, names in os.walk(wd):
            dirs[:] = sorted(x for x in dirs if not x.startswith("."))
            for n in sorted(names):
                if n.endswith(".txt") and not n.startswith("."):
                    p = os.path.join(d, n)
                    out[p] = {"kind": "web_page", "origin": "primary", "path": p}
    return out


# ---------------------------------------------------------------- marks

def path_marks(rel: str) -> set:
    """The word rule of client_scope.side on a path: every folder and file-name word (and two-word name). Not cut to
    the label universe: a folder created later must find the mark without a relabel (spec section 5.3)."""
    parts = rel.split("/")
    parts[-1] = os.path.splitext(parts[-1])[0]
    return set().union(*(CS._names(p) for p in parts))


def _client_set(names: Iterable[str], labels: set) -> str:
    return "|".join(sorted(set(names) & labels))


# ---------------------------------------------------------------- ingest

class Ctx:
    def __init__(self, store: S.Store, root: str, universe: List[str], labels: List[str], embedder, observed: str,
                 valid_from: Optional[str], between: Optional[Callable] = None, limits=None):
        self.store, self.conn, self.root = store, store.conn, root
        self.universe, self.labels = set(universe), set(labels)
        self.embedder, self.observed, self.valid_from = embedder, observed, valid_from
        self.between = between
        self.limits = limits                # PB-347: gentle.PassLimits of a real pass (None: no hold, budget or log)
        self.to_embed: List[tuple] = []     # PB-347: (source id, [(snippet id, text)]) embedded after the write commits
        self.stems, self.rids = deny_lists(store)
        self.forgotten = forgotten_calls(store)
        self.rules = source_rules()         # PB-359: rules/index.yaml > evidence_sources
        self.report = {"new_revisions": 0, "unchanged": 0, "touched": 0, "moved": 0, "deleted": 0, "skipped": 0,
                       "embed_requests": 0, "vectors_copied": 0, "sources": 0, "forgotten": 0,
                       "cut": 0, "cut_bytes": 0, "cut_kept": 0}


def deny_lists(store: S.Store) -> tuple:
    """(call stems, document ids) a source is denied for from its first write: the lists the last state-only pass
    applied plus what the store already denies (spec section 5.2 item 8, section 12: there is no window)."""
    stems = set(store.meta_json("hidden_calls", []) or [])
    stems |= {r[0] for r in store.q("SELECT call_key FROM source WHERE state='excluded' AND state_reason='hidden call'")
              if r[0]}
    rids = set(store.meta_json("revoked", []) or [])
    rids |= {r[0] for r in store.q("SELECT ext_id FROM source WHERE state='revoked' AND ext_id IS NOT NULL")}
    return stems, rids


def born_state(ctx: Ctx, kind: str, call_key: Optional[str], ext_id: Optional[str]) -> tuple:
    if call_key and call_key in ctx.forgotten:        # PB-6: checked before the hidden list (a deleted call)
        return "forgotten", FORGOTTEN_WHY
    if kind in CALL_KINDS and call_key and call_key in ctx.stems:
        return "excluded", "hidden call"
    if call_key and RM.is_rehearsal(call_key):        # PB-247: a rehearsal is never project memory
        return "excluded", REHEARSAL_WHY
    if ext_id and ext_id in ctx.rids:
        return "revoked", "no longer shared"
    return "active", None


def ingest(store: S.Store, root: str, *, hidden_calls=None, revoked=None, web_dirs=(), valid_from=None,
           embedder=None, tracker_path: Optional[str] = None, voices: Optional[Dict[str, str]] = None, slug: str = "",
           quiet_s: float = 600.0, call_active: bool = False, between: Optional[Callable] = None,
           progress: Optional[Callable[[int, int], None]] = None, settle_s: float = 0.0, limits=None) -> dict:
    """One deterministic pass. The caller holds the project lock. Pending state requests are applied first, between
    sources (the stand-in for segments in S1) and before return. progress(done, total) (PB-158): before a file, at most
    once per whole percent (a project of thousands of files does not redraw Settings thousands of times).
    settle_s (PB-273, rules/index.yaml > gentle > pass > settle_s for a real pass): a call's brief changed less than
    this long ago is still being written and waits for the next pass, like a transcript (quiet_s).
    limits (PB-347, gentle.PassLimits): checked between files and between chunks of vectors. At a hold or a spent
    budget the pass stops its work there: what it wrote stays, the files it did not reach, the deleted-file marks, the
    Tracker and the voices wait for the next pass (report "stopped": "hold" or "budget"), last_pass is not moved, and
    the pending requests, the lists, the purge of deleted calls and the snapshots still run before return."""
    root = os.path.realpath(os.path.expanduser(root))
    observed = S.now_utc()
    if slug:
        with store.conn:
            store._meta_defaults(store.meta("evidence_uid") or store.path.stem, root, slug)
    apply_pending(store)
    # the pass's lists first, so a hidden or revoked source is never active between two sources (section 12)
    apply_state(store, hidden_calls=hidden_calls, revoked=revoked)
    started_lists = (store.meta("hidden_calls"), store.meta("revoked"))
    universe = CS.label_universe(root)
    old_uni = set(store.meta_json("label_universe", []) or [])
    added = sorted(set(universe) - old_uni)
    halt = (lambda: bool(limits.stop())) if limits is not None else (lambda: False)
    ctx = Ctx(store, root, universe, CS.labels(root), embedder, observed, valid_from, between, limits)
    # PB-382: the shortening first. The relabel reads a whole stored revision in one step, and a store written before
    # PB-359 holds exports of 200 million characters: no pass ever ended its first step, so none moved forward
    healed = heal_cut(ctx)
    # PB-382: stopped between revisions at a hold or the budget; the next pass relabels the rest
    rep_relabel = relabel(store, set(universe), added, stop=halt, done=limits.done if limits is not None else None) if added and old_uni is not None else {}
    sync_hidden: set = set()
    found = walk(root, web_dirs, exclusions=project_exclusions(slug or store.meta("slug_hint") or ""),
                 dropped=sync_hidden)
    if sync_hidden:
        # PB-422: an indexed file the person excluded from sync since leaves the active memory now, also in a pass a
        # hold or the budget stops (the deleted-file marks below wait for a whole pass); it comes back like a deleted
        # file that returned once the pattern is gone
        with store.conn:
            for uri in sorted(sync_hidden):
                n = store.conn.execute("UPDATE source SET state='deleted', state_reason=?, state_at=? WHERE uri=?"
                                       " AND state='active'", (SYNC_EXCLUDED_WHY, observed, uri)).rowcount
                ctx.report["deleted"] += n
    now = time.time()
    # in-progress transcripts wait for the next pass (spec section 5.2 item 7)
    for uri in [u for u, i in found.items() if i["kind"] == "transcript"]:
        try:
            busy = call_active or (now - os.path.getmtime(found[uri]["path"]) < quiet_s)
        except OSError:
            busy = True
        if busy:
            found[uri]["busy"] = True
    if settle_s and settle_s > 0:                         # PB-273: a call file still being written
        for uri in [u for u, i in found.items() if i["kind"] in SETTLE_KINDS]:
            try:
                if now - os.path.getmtime(found[uri]["path"]) < settle_s:
                    found[uri]["busy"] = True
            except OSError:
                found[uri]["busy"] = True
    known ={r["uri"]: r for r in store.q("SELECT * FROM source WHERE kind IN ({})".format(",".join("?" * len(FILE_KINDS))),
                                          FILE_KINDS)}
    # 1. the vanished paths and the hashes of the new ones; 2. match moves; 3. ingest; 4. mark the rest deleted
    # only active sources become deleted: a revoked or hidden source stays denied when its file goes away
    vanished = [r for u, r in known.items() if u not in found and r["state"] == "active"]
    # PB-6: a file of a deleted call is never read into the store, so it never takes over a moved source either
    new = {u: i for u, i in found.items() if u not in known and not i.get("busy")
           and i.get("call_key") not in ctx.forgotten}
    texts: Dict[str, str] = {}
    for u, i in list(new.items()):
        if halt():                        # PB-347: a call started; the files not read yet wait for the next pass
            new.pop(u)
            continue
        # PB-359: at most the limit of a data or prose file; only short texts stay in memory until ingest_file
        t, i["cut"] = read_capped(i["path"], i["kind"], ctx.rules)
        i["hash"] = S.sha(t)
        if len(t) <= int(ctx.rules["data_chars"] or 0):
            texts[u] = t
        t = None
    moves = _match_moves(store, vanished, new)
    with store.conn:
        for old, u in moves:
            i = found[u]
            store.conn.execute("UPDATE source SET uri=?, call_key=?, last_checked=? WHERE id=?",
                               (u, i.get("call_key"), observed, old["id"]))
            state, why = born_state(ctx, i["kind"], i.get("call_key"), old["ext_id"])
            if state != "active":
                store.conn.execute("UPDATE source SET state=?, state_reason=?, state_at=? WHERE id=?",
                                   (state, why, observed, old["id"]))
            remark_path(ctx, old["id"], u)
            try:
                st = os.stat(i["path"])
                store.conn.execute("UPDATE revision SET mtime=?, size=? WHERE source_id=? AND superseded_at IS NULL",
                                   (st.st_mtime, st.st_size, old["id"]))
            except OSError:
                pass
            ctx.report["moved"] += 1
    moved_new = {u for _o, u in moves}
    moved_old = {o["id"] for o, _u in moves}
    ingest_register(ctx)
    order = sorted(found, key=lambda u: (found[u]["kind"] == "link_sidecar", u))
    last_pct = -1
    work = ("new_revisions", "touched", "forgotten")
    for n, u in enumerate(order):
        if halt():
            break
        pct = n * 100 // len(order)
        if progress and pct != last_pct:
            last_pct = pct
            progress(n, len(order))
        if limits is not None:
            limits.progress("files", n, len(order))
        i = found[u]
        if i.get("busy") or u in moved_new:
            ctx.report["skipped" if i.get("busy") else "unchanged"] += 1
            continue
        before = sum(ctx.report[k] for k in work)
        ingest_file(ctx, u, i, texts.get(u))
        if limits is not None:
            if sum(ctx.report[k] for k in work) > before:
                limits.done()           # an unchanged file is no unit: a budget stop always leaves real progress
            if limits.checkpoint_due():
                store.checkpoint()
        if between:
            between()
        if apply_pending(store):
            ctx.stems, ctx.rids = deny_lists(store)
            ctx.forgotten = forgotten_calls(store)
    stopped = halt()
    if not stopped:
        # PB-347: after a stop a path not reached may be the new place of a vanished source: the marks wait
        with store.conn:
            for r in vanished:
                if r["id"] in moved_old:
                    continue
                if r["kind"] == "transcript" and found.get(r["uri"], {}).get("busy"):
                    continue
                # still active: a hide, revoke or forget applied between sources (apply_pending) is never written over
                store.conn.execute("UPDATE source SET state='deleted', state_reason='file deleted', state_at=? WHERE id=?"
                                   " AND state='active'", (observed, r["id"]))
                ctx.report["deleted"] += 1
        ingest_tracker(ctx, tracker_path)
        ingest_voices(ctx, voices)
    if ctx.report["cut"] and limits is not None:
        limits.log("evidence pass: cut {} files on read, {} bytes on disk, {} characters kept".format(
            ctx.report["cut"], ctx.report["cut_bytes"], ctx.report["cut_kept"]))
    # PB-359: a store written before the limit is shortened before any vector is asked for (the embedding of the
    # snippets that go would spend the budget); units of heal_batch snippets, stopped by a hold or the budget
    late = heal_cut(ctx) if not halt() else {"files": 0, "snippets": 0, "left": healed.get("left") or None}
    for k in ("files", "snippets", "chars_before", "chars_after"):
        late[k] = late.get(k, 0) + healed.get(k, 0)         # with what the start of the pass shortened
    late["fts"] = late.get("fts") or healed.get("fts") or ""
    ctx.report["heal"] = late
    # a hide, unhide or revoke applied while the pass ran is newer than the lists it started with: that list stays
    # (section 13.1; the app may have quit before it could send it again)
    apply_state(store, hidden_calls=hidden_calls if store.meta("hidden_calls") == started_lists[0] else None,
                revoked=revoked if store.meta("revoked") == started_lists[1] else None)
    if not halt():
        embed_missing(ctx)              # stops at a hold or the budget too; the vectors left are caught up later
    with store.conn:
        # the relabel at the start is done: the universe is kept even after a stop, so it never runs twice
        # (PB-382: a relabel stopped part way keeps the old universe, so the next pass relabels the rest)
        if not rep_relabel.get("left"):
            store.set_meta("label_universe", json.dumps(sorted(universe)))
            store.set_meta("label_tree_hash", S.sha("\n".join(sorted(universe))))
        store.set_meta("labels", json.dumps(sorted(ctx.labels)))
        store.set_meta("root_hint", root)
        if not stopped:                 # every file was read (vectors still missing are not a stale store)
            store.set_meta("last_pass", observed)
    sync_cut_marks(store)               # PB-359: a restore or an unrevoke wrote state_reason NULL over the mark
    apply_pending(store)
    purge_forgotten(store)      # PB-6: whatever of a deleted call reached the store on any path goes before the pass ends
    _reconcile(store)           # PB-53 G3: deleted files, moves and Tracker items gone reach the snapshots
    ctx.report["sources"] = store.one("SELECT count(*) FROM source")[0]
    if rep_relabel:
        ctx.report["relabel"] = rep_relabel
    if limits is not None:
        ctx.report["stopped"] = limits.reason
        store.checkpoint()
    return ctx.report


def ingest_sidecars(store: S.Store, root: str) -> int:
    """Every changed <stem>.notion.json of the project (deterministic, free; the (mtime, size) pre-check), so an
    override keyed notion:<page id> resolves whichever order the notes, the sidecar and the click arrive in."""
    root = os.path.realpath(os.path.expanduser(root))
    uni = store.meta_json("label_universe", []) or CS.label_universe(root)
    ctx = Ctx(store, root, uni, store.meta_json("labels", []) or [], None, S.now_utc(), None)
    n = 0
    for uri, info in walk(root, exclusions=project_exclusions(store.meta("slug_hint") or "")).items():
        if info["kind"] == "link_sidecar":
            ingest_file(ctx, uri, info)
            n += 1
    return n


def _match_moves(store: S.Store, vanished: List, new: Dict[str, dict]) -> List[tuple]:
    """One to one by content hash: exactly one vanished active source and exactly one new path with that hash."""
    by_hash_old: Dict[str, list] = {}
    for r in vanished:
        if r["state"] != "active":
            continue
        h = store.one("SELECT content_hash FROM revision WHERE source_id=? AND superseded_at IS NULL", (r["id"],))
        if h:
            by_hash_old.setdefault(h[0], []).append(r)
    by_hash_new: Dict[str, list] = {}
    for u, i in new.items():
        by_hash_new.setdefault(i["hash"], []).append(u)
    out = []
    for h, olds in by_hash_old.items():
        news = by_hash_new.get(h, [])
        if len(olds) == 1 and len(news) == 1 and new[news[0]]["kind"] == olds[0]["kind"]:
            out.append((olds[0], news[0]))
    return out


def _source(ctx: Ctx, uri: str, info: dict, title: str = "") -> int:
    r = ctx.store.one("SELECT id FROM source WHERE uri=?", (uri,))
    if r:
        ctx.conn.execute("UPDATE source SET last_checked=?, call_key=coalesce(?, call_key), ext_id=coalesce(?, ext_id)"
                         " WHERE id=?", (ctx.observed, info.get("call_key"), info.get("ext_id"), r[0]))
        return r[0]
    state, why = born_state(ctx, info["kind"], info.get("call_key"), info.get("ext_id"))
    cur = ctx.conn.execute("INSERT INTO source(kind, uri, title, origin, call_key, state, state_reason, state_at, first_seen,"
                           " last_checked, ext_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (info["kind"], uri, title or uri.rsplit("/", 1)[-1], info["origin"], info.get("call_key"),
                            state, why, ctx.observed if why else None, ctx.observed, ctx.observed, info.get("ext_id")))
    return cur.lastrowid


def remark_path(ctx: Ctx, sid: int, uri: str) -> None:
    """A moved source: the path marks of every snippet of every revision from the new path, and client_set again
    from the path, heading and line marks, as write_snippets would write them (spec sections 5.2 item 6 and 5.3)."""
    pmarks = path_marks(uri) if not uri.startswith("/") else set()
    for (snid,) in ctx.store.q("SELECT sn.id FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id WHERE rv.source_id=?",
                               (sid,)):
        ctx.conn.execute("DELETE FROM snippet_mark WHERE snippet_id=? AND kind='path'", (snid,))
        ctx.conn.executemany("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?,?,0,?)",
                             [(snid, "path", n) for n in pmarks])
        names = {r[0] for r in ctx.store.q("SELECT name FROM snippet_mark WHERE snippet_id=? AND kind IN"
                                           " ('path','heading','line')", (snid,))}
        ctx.conn.execute("UPDATE snippet SET client_set=? WHERE id=?", (_client_set(names, ctx.labels), snid))


def _forgotten_file(ctx: Ctx, uri: str, info: dict) -> bool:
    """PB-6: a file of a deleted call (Put Back from the Trash, a copy at another path, a rebuild) is never read: its
    source row is kept or born `forgotten` with no revision, so search and the purge never meet its text."""
    key = info.get("call_key")
    if not key or key not in ctx.forgotten:
        return False
    src = ctx.store.one("SELECT id, state FROM source WHERE uri=?", (uri,))
    with ctx.conn:
        if src is None:
            ctx.conn.execute("INSERT INTO source(kind, uri, title, origin, call_key, state, state_reason, state_at,"
                             " first_seen, last_checked, ext_id) VALUES (?,?,?,?,?, 'forgotten',?,?,?,?,?)",
                             (info["kind"], uri, uri.rsplit("/", 1)[-1], info["origin"], key, FORGOTTEN_WHY, ctx.observed,
                              ctx.observed, ctx.observed, info.get("ext_id")))
        elif src["state"] != "forgotten":
            ctx.conn.execute("UPDATE source SET state='forgotten', state_reason=?, state_at=?, last_checked=? WHERE id=?",
                             (FORGOTTEN_WHY, ctx.observed, ctx.observed, src["id"]))
        else:
            ctx.conn.execute("UPDATE source SET last_checked=? WHERE id=?", (ctx.observed, src["id"]))
    ctx.report["forgotten"] += 1
    return True


def ingest_file(ctx: Ctx, uri: str, info: dict, text: Optional[str] = None) -> None:
    if _forgotten_file(ctx, uri, info):
        return
    path = info["path"]
    try:
        st = os.stat(path)
    except OSError:
        return
    src = ctx.store.one("SELECT * FROM source WHERE uri=?", (uri,))
    act = ctx.store.one("SELECT * FROM revision WHERE source_id=? AND superseded_at IS NULL", (src["id"],)) if src else None
    if act and act["mtime"] == st.st_mtime and act["size"] == st.st_size:
        ctx.report["unchanged"] += 1
        if src["state"] == "deleted":          # came back with the same text
            with ctx.conn:
                ctx.conn.execute("UPDATE source SET state=?, state_reason=?, state_at=? WHERE id=?",
                                 born_state(ctx, src["kind"], src["call_key"], src["ext_id"]) + (ctx.observed, src["id"]))
        return
    rules = getattr(ctx, "rules", None) or source_rules()
    if text is None:
        text, cut = read_capped(path, info["kind"], rules)     # PB-359: a data file up to its limit
    else:
        cut = info.get("cut")
    h = S.sha(text)
    if cut:
        ctx.report["cut"] += 1
        ctx.report["cut_bytes"] += int(cut["bytes"])
        ctx.report["cut_kept"] += int(cut["kept"])
    with ctx.conn:
        if src and src["state"] == "deleted":
            ctx.conn.execute("UPDATE source SET state=?, state_reason=?, state_at=? WHERE id=?",
                             born_state(ctx, src["kind"], src["call_key"], src["ext_id"]) + (ctx.observed, src["id"]))
        if act and act["content_hash"] == h:
            ctx.conn.execute("UPDATE revision SET mtime=?, size=? WHERE id=?", (st.st_mtime, st.st_size, act["id"]))
            if info["kind"] in CUT_KINDS:
                mark_cut(ctx.store, src["id"], cut)
            ctx.report["touched"] += 1
            return
        title = text.split("\n", 1)[0][:200] if info["kind"] == "web_page" else ""
        sid = _source(ctx, uri, info, title)
        if info["kind"] in CUT_KINDS:
            mark_cut(ctx.store, sid, cut)
        if act:
            vf = ctx.valid_from or next_valid_from(act["valid_from"], st.st_mtime, ctx.observed)
            ctx.conn.execute("UPDATE revision SET superseded_at=?, valid_to=? WHERE id=?", (ctx.observed, vf, act["id"]))
        else:
            vf = ctx.valid_from or first_valid_from(info["kind"], uri, text, st.st_mtime, ctx.observed)
        cur = ctx.conn.execute(
            "INSERT INTO revision(source_id, content_hash, mtime, size, chars, valid_from, observed_at, extract_state)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (sid, h, st.st_mtime, st.st_size, len(text), vf, ctx.observed,
             "not_needed" if info["kind"] in NO_EXTRACT else "pending"))
        rid = cur.lastrowid
        if info["kind"] != "link_sidecar":
            # PB-359: a cut file, or one whose earlier text was over the limit (a store not healed yet), copies
            # vectors only from the first snippets of its earlier revisions, never loading all of them
            big = bool(cut) or (info["kind"] in CUT_KINDS and (ctx.store.one(
                "SELECT max(chars) FROM revision WHERE source_id=? AND id<>?", (sid, rid))[0] or 0) > char_limit(uri, rules))
            write_snippets(ctx, sid, rid, uri, info["kind"], text, vf, bounded=big)
        ctx.report["new_revisions"] += 1
        if info["kind"] == "notes":
            notes_items(ctx, sid, rid, uri)
        elif info["kind"] == "link_sidecar":
            sidecar_items(ctx, sid, rid, uri, text)
        elif info["kind"] == "project_state" and uri.endswith("decisions.md"):
            decisions_md_items(ctx, sid, rid)
    embed_pending(ctx)


def write_snippets(ctx: Ctx, sid: int, rid: int, uri: str, kind: str, text: str, vf: str,
                   bounded: bool = False) -> List[int]:
    """Snippets of one revision by lookup.chunks_at on the label universe, with marks, FTS rows, said_at and vectors
    (a text-equal snippet of an earlier revision of the same source keeps its said_at and copies its vector).
    bounded (PB-359): only earlier snippets with an ord below this revision's snippet count plus EARLIER_SLACK."""
    chunks = LK.chunks_at(text, ctx.universe)
    earlier = {}
    sql = ("SELECT sn.text, sn.said_at, sn.vec FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id"
           " WHERE rv.source_id=? AND rv.id<>?")
    args: tuple = (sid, rid)
    if bounded:
        sql += " AND sn.ord<?"
        args += (len(chunks) + EARLIER_SLACK,)
    for r in ctx.store.q(sql + " ORDER BY rv.id", args):
        earlier.setdefault(r["text"], (r["said_at"], r["vec"]))
    times = line_times(text, call_start(text, uri) or vf) if kind == "transcript" else {}
    pmarks = path_marks(uri) if not uri.startswith("/") else set()
    ids, need = [], []
    for n, c in enumerate(chunks):
        loc = {"lines": c["lines"], "chars": c["chars"]}
        if c["heading"]:
            loc["heading"] = c["heading"]
            loc["path"] = c["path"]
        said = vf
        speaker = None
        if kind == "transcript":
            ts = [times[k] for k in range(c["lines"][0], c["lines"][1] + 1) if k in times]
            if ts:
                said = max(ts)                  # the latest line of the snippet: never visible before it was said
                m = STAMP_RX.match(c["text"])
                if m:
                    loc["t"] = m.group(0).strip().lstrip("-").strip().strip("[]")
            sp = {SPEAKER_RX.match(ln).group(1).strip() for ln in c["text"].split("\n") if SPEAKER_RX.match(ln)}
            if len(sp) == 1:
                pid = ID.person_id(sp.pop())
                speaker = ID.ME if pid == ID.ME else "person:" + pid
        elif c["text"] in earlier:
            said = earlier[c["text"]][0] or vf
        vec = earlier.get(c["text"], (None, None))[1]
        names = set(pmarks)
        for _lv, title in c["path"]:
            names |= CS._names(title) & ctx.universe
        for ms in c["marks"].values():
            names |= set(ms)
        cur = ctx.conn.execute("INSERT INTO snippet(revision_id, ord, text, locator, heading, speaker, said_at, client_set, vec)"
                               " VALUES (?,?,?,?,?,?,?,?,?)",
                               (rid, n, c["text"], json.dumps(loc, ensure_ascii=False), c["heading"] or None,
                                speaker, said,
                                _client_set(names, ctx.labels), vec))
        snid = cur.lastrowid
        ids.append(snid)
        write_marks(ctx.conn, snid, pmarks, c, ctx.universe)
        if ctx.store.fts:
            ctx.conn.execute("INSERT INTO snippet_fts(rowid, text, heading) VALUES (?,?,?)", (snid, c["text"], c["heading"] or ""))
        if vec is not None:
            ctx.report["vectors_copied"] += 1
        else:
            need.append((snid, c["text"]))
    # PB-347: the embed request runs after this write commits (embed_pending), never inside it: a request with its
    # pauses and pacing could hold the write lock for minutes and every other command failed with "database is locked"
    if need and ctx.embedder is not None:
        ctx.to_embed.append((sid, need))
    return ids


def embed_pending(ctx: Ctx) -> None:
    """The vectors of the snippets a file just wrote, outside its transaction, then one short write. A hidden or
    revoked source is never sent to the embed server (its state is read again here); embed_missing catches up once
    it is active, and when the request stops early (a hold, the battery, the load, the server down)."""
    todo, ctx.to_embed = ctx.to_embed, []
    for sid, need in todo:
        r = ctx.store.one("SELECT state FROM source WHERE id=?", (sid,))
        if not r or r[0] != "active":
            continue
        vecs = ctx.embedder([t for _i, t in need])
        if vecs:
            ctx.report["embed_requests"] += 1
            with ctx.conn:
                ctx.conn.executemany("UPDATE snippet SET vec=? WHERE id=?",
                                     [(pack(v), snid) for (snid, _t), v in zip(need, vecs)])


MISSING_CHUNK = 64     # PB-347: snippets per embed_missing unit under a pass's limits (8 batches of the gentle embedder)


def embed_missing(ctx: Ctx) -> None:
    """The current snippets of active file sources with no vector: a source restored from hidden or revoked, or a
    pass when the embed server was down. Without limits one embed request for all of them; with a pass's limits
    (PB-347) chunks of MISSING_CHUNK, each written in its own short transaction, with the hold and the budget checked
    between chunks and a progress line; a chunk that comes back short (the embedder stopped) ends it."""
    if ctx.embedder is None:
        return
    lim = ctx.limits
    sql = ("SELECT sn.id, sn.text FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
           " ON s.id=rv.source_id WHERE s.state='active' AND rv.superseded_at IS NULL AND sn.vec IS NULL"
           " AND s.kind IN ({}){{}} ORDER BY sn.id{{}}".format(",".join("?" * len(FILE_KINDS))))
    if lim is None:
        rows = ctx.store.q(sql.format("", ""), FILE_KINDS)
        if not rows:
            return
        vecs = ctx.embedder([r["text"] for r in rows])
        if vecs:
            ctx.report["embed_requests"] += 1
            with ctx.conn:
                ctx.conn.executemany("UPDATE snippet SET vec=? WHERE id=?", [(pack(v), r["id"]) for r, v in zip(rows, vecs)])
        return
    total = ctx.store.one(sql.format("", "").replace("sn.id, sn.text", "count(*)").replace(" ORDER BY sn.id", ""),
                          FILE_KINDS)[0]
    last, done = 0, 0
    while done < total and not lim.stop():
        lim.progress("embedding", done, total)
        rows = ctx.store.q(sql.format(" AND sn.id>?", " LIMIT ?"), FILE_KINDS + (last, MISSING_CHUNK))
        if not rows:
            break
        last = rows[-1]["id"]
        vecs = ctx.embedder([r["text"] for r in rows]) or []
        if vecs:
            ctx.report["embed_requests"] += 1
            with ctx.conn:
                ctx.conn.executemany("UPDATE snippet SET vec=? WHERE id=?", [(pack(v), r["id"]) for r, v in zip(rows, vecs)])
            lim.done()
            if lim.checkpoint_due():
                ctx.store.checkpoint()
        done += len(rows)
        if len(vecs) < len(rows):
            break


# ---------------------------------------------------------------- PB-359: the cut mark and the healing of a store

EARLIER_SLACK = 64      # earlier snippets past this revision's count a cut file still copies vectors from


def mark_cut(store: S.Store, sid: int, cut: Optional[dict]) -> None:
    """Inside the caller's transaction: the source's cut mark (meta cut_sources and, while active, state_reason
    "cut: ..."), or no mark when its current text is whole."""
    m = store.meta_json(CUT_META, {}) or {}
    key = str(sid)
    if cut:
        m[key] = {"kept": int(cut["kept"]), "bytes": int(cut["bytes"])}
        store.conn.execute("UPDATE source SET state_reason=? WHERE id=? AND state='active'", (cut_reason(m[key]), sid))
    elif key in m:
        m.pop(key)
        store.conn.execute("UPDATE source SET state_reason=NULL WHERE id=? AND state='active' AND state_reason LIKE 'cut:%'",
                           (sid,))
    else:
        return
    store.set_meta(CUT_META, json.dumps(m, sort_keys=True))


def sync_cut_marks(store: S.Store) -> int:
    """The cut marks of the active sources again from meta cut_sources (a restore from deleted, an unrevoke or an
    unhide writes state_reason NULL; a hide or a revoke writes its own reason, which wins while it lasts). Returns
    the number of rows written."""
    m = store.meta_json(CUT_META, {}) or {}
    n = 0
    with store.conn:
        for key, cut in m.items():
            n += store.conn.execute("UPDATE source SET state_reason=? WHERE id=? AND state='active' AND"
                                    " state_reason IS NOT ?", (cut_reason(cut), int(key), cut_reason(cut))).rowcount
    return n


def _first_ord_past(store: S.Store, rid: int, limit: int) -> Optional[int]:
    """The smallest ord of a snippet of the revision that starts at or after character `limit` (its locator chars),
    by a binary search on the (revision_id, ord) index: no scan of a revision's snippets. None when there is none."""
    def start(o: int):
        r = store.one("SELECT ord, locator FROM snippet WHERE revision_id=? AND ord>=? ORDER BY ord LIMIT 1", (rid, o))
        if not r:
            return None, None
        try:
            return r["ord"], int((json.loads(r["locator"]).get("chars") or [0])[0])
        except (ValueError, TypeError, AttributeError, IndexError):
            return r["ord"], 0              # no offsets: taken as kept (heal_cut then leaves the revision as it is)
    top = store.one("SELECT max(ord) FROM snippet WHERE revision_id=?", (rid,))[0]
    if top is None:
        return None
    o, c = start(top)
    if c is None or c < limit:
        return None
    # past(o): the first snippet at or after ord o starts past the limit; monotonic in o (starts grow with ord)
    lo, hi = 0, top
    while lo < hi:
        mid = (lo + hi) // 2
        _o, c = start(mid)
        if c is not None and c >= limit:
            hi = mid
        else:
            lo = mid + 1
    return start(lo)[0]


def heal_cut(ctx: Ctx) -> dict:
    """PB-359: the revisions of cut-kind sources (current and superseded) stored over their limit before PB-359 are
    shortened to it in place: the snippets that start past the limit go, heal_batch per short transaction (their FTS
    rows with them; snippet_mark, alias_seen and evidence follow by their snippet id indexes), except a snippet an
    evidence row (a claim, an edge) or an alias_seen row points to. A hold or the budget stops it between units; the
    next pass goes on (a revision is marked done, chars lowered, only when its tail is gone). Returns
    {"files", "snippets", "chars_before", "chars_after", "left"}."""
    store, conn, rules, lim = ctx.store, ctx.conn, ctx.rules, ctx.limits
    rep = {"files": 0, "snippets": 0, "chars_before": 0, "chars_after": 0, "left": 0}
    floor = min(int(rules["data_chars"] or 0), int(rules["prose_chars"] or 0))
    if floor <= 0:
        return rep
    rows = [r for r in store.q("SELECT rv.id, rv.source_id, rv.chars, rv.size, rv.superseded_at, s.uri FROM revision rv"
                               " JOIN source s ON s.id=rv.source_id WHERE s.kind IN ({}) AND rv.chars>? ORDER BY rv.chars"
                               " DESC, rv.id".format(",".join("?" * len(CUT_KINDS))), CUT_KINDS + (floor,))
            if r["chars"] > char_limit(r["uri"], rules)]
    batch = max(1, int(rules.get("heal_batch") or 500))
    stop = (lambda: bool(lim.stop())) if lim is not None else (lambda: False)
    for n, r in enumerate(rows):
        if stop():
            rep["left"] = len(rows) - n
            break
        if lim is not None:
            lim.progress("shortening", n, len(rows))
        limit = char_limit(r["uri"], rules)
        first = _first_ord_past(store, r["id"], limit)
        cursor = first
        while cursor is not None:
            part = store.q("SELECT sn.id, sn.ord, sn.text, sn.heading FROM snippet sn WHERE sn.revision_id=? AND sn.ord>=?"
                           " AND NOT EXISTS (SELECT 1 FROM evidence e WHERE e.snippet_id=sn.id)"
                           " AND NOT EXISTS (SELECT 1 FROM alias_seen a WHERE a.snippet_id=sn.id)"
                           " ORDER BY sn.ord LIMIT ?", (r["id"], cursor, batch))
            if not part:
                break
            with conn:
                if store.fts:
                    conn.executemany("INSERT INTO snippet_fts(snippet_fts, rowid, text, heading) VALUES ('delete',?,?,?)",
                                     [(p["id"], p["text"], p["heading"] or "") for p in part])
                    store.set_meta(FTS_MERGE_META, "1")     # the index keeps delete markers until it is merged
                conn.executemany("DELETE FROM snippet WHERE id=?", [(p["id"],) for p in part])
            rep["snippets"] += len(part)
            cursor = part[-1]["ord"] + 1
            if lim is not None:
                lim.done()
                if lim.checkpoint_due():
                    store.checkpoint()
            if stop():
                break
        if stop():
            rep["left"] = len(rows) - n
            break
        # the characters kept: the end of the last snippet before the cut (of the last one when nothing was cut)
        prev = store.one("SELECT locator FROM snippet WHERE revision_id=? AND ord<? ORDER BY ord DESC LIMIT 1",
                         (r["id"], first if first is not None else 2 ** 62))
        try:
            kept = int(json.loads(prev[0]).get("chars")[1]) if prev else 0
        except (ValueError, TypeError, AttributeError, IndexError):
            continue                        # a locator without offsets: never marked healed without a cut
        kept = max(0, min(int(kept), limit))
        with conn:
            conn.execute("UPDATE revision SET chars=? WHERE id=?", (kept, r["id"]))
            if r["superseded_at"] is None:
                mark_cut(store, r["source_id"], {"kept": kept, "bytes": int(r["size"] or 0)})
        rep["files"] += 1
        rep["chars_before"] += int(r["chars"])
        rep["chars_after"] += kept
        if lim is not None:
            lim.done()
    if rep["files"] or rep["snippets"]:
        if lim is not None:
            lim.log("evidence pass: shortened {} stored files, {} to {} characters, {} snippets removed, {} left".format(
                rep["files"], rep["chars_before"], rep["chars_after"], rep["snippets"], rep["left"]))
    rep["fts"] = merge_fts(ctx) if rep["left"] == 0 and not stop() else "waits"
    return rep


FTS_MERGE_META = "fts_merge_pending"
FTS_MERGE_PAGES = 500       # one unit: SQLite FTS5 'merge' with -N, about N pages of the full-text index


def merge_fts(ctx: Ctx) -> str:
    """PB-359: after the healing deleted snippets, the full-text index holds their delete markers (it grows, it does
    not shrink) until its segments are merged. FTS5 'merge' in units of FTS_MERGE_PAGES, each its own short
    transaction, a hold interrupting a unit (rolled back) and stopping the loop, the budget checked between units.
    "done" once a unit does no more work (the flag goes), "waits" when stopped, "" when nothing was pending."""
    store, conn, lim = ctx.store, ctx.conn, ctx.limits
    if store.meta(FTS_MERGE_META) != "1" or not store.fts:
        return ""
    stop = (lambda: bool(lim.stop())) if lim is not None else (lambda: False)
    while not stop():
        before = conn.total_changes
        try:
            if lim is not None:
                with lim.sql_guard(conn, 2000):
                    with conn:
                        conn.execute("INSERT INTO snippet_fts(snippet_fts, rank) VALUES ('merge', ?)", (-FTS_MERGE_PAGES,))
            else:
                with conn:
                    conn.execute("INSERT INTO snippet_fts(snippet_fts, rank) VALUES ('merge', ?)", (-FTS_MERGE_PAGES,))
        except sqlite3.OperationalError:
            if lim is not None and lim.held():
                lim.reason = lim.reason or "hold"
                return "waits"
            raise
        if lim is not None:
            lim.done()
            if lim.checkpoint_due():
                store.checkpoint()
        if conn.total_changes - before < 2:    # the statement itself is one change: no segment was written
            with conn:
                conn.execute("DELETE FROM meta WHERE key=?", (FTS_MERGE_META,))
            return "done"
    return "waits"


def write_marks(conn, snid: int, pmarks: set, chunk: dict, universe: set) -> None:
    rows = [(snid, "path", 0, n) for n in pmarks]
    for lv, title in chunk["path"]:
        rows += [(snid, "heading", int(lv), n) for n in CS._names(title) & universe]
    for ln, ms in chunk["marks"].items():
        rows += [(snid, "line", int(ln), n) for n in ms]
    conn.executemany("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?,?,?,?)", rows)


# ---------------------------------------------------------------- deterministic entities

def _entity(ctx: Ctx, eid: str, etype: str, name: str, origin: str, sid: Optional[int], marks: Dict[str, Iterable[str]],
            status: Optional[str] = None, client: str = "", rid: Optional[int] = None) -> None:
    """rid: the revision that carries the entity (a decision or risk is visible at as_of only through one, 11.2)."""
    ctx.conn.execute("INSERT INTO entity(id, type, name, client, status, origin, updated_at) VALUES (?,?,?,?,?,?,?)"
                     " ON CONFLICT(id) DO UPDATE SET name=CASE WHEN entity.pm_locked=1 THEN entity.name ELSE excluded.name END,"
                     " status=coalesce(excluded.status, entity.status), updated_at=excluded.updated_at",
                     (eid, etype, name, client, status, origin, ctx.observed))
    for kind, names in marks.items():
        ctx.conn.executemany("INSERT OR IGNORE INTO entity_mark(entity_id, kind, name) VALUES (?,?,?)",
                             [(eid, kind, n) for n in names if n])
    if sid:
        ctx.conn.execute("INSERT OR IGNORE INTO entity_source(entity_id, source_id) VALUES (?,?)", (eid, sid))
    if rid:
        ctx.conn.execute("INSERT OR IGNORE INTO entity_rev(entity_id, revision_id) VALUES (?,?)", (eid, rid))


def _alias(conn, an: str, eid: str, origin: str, status: str = "confirmed") -> None:
    an = S.norm_alias(an)
    if an:
        conn.execute("INSERT OR IGNORE INTO alias(alias_norm, entity_id, lang, origin, status) VALUES (?,?,?,?,?)",
                     (an, eid, "", origin, status))


def _claim(ctx: Ctx, subj: str, pred: str, value: str, modality: str, rid: int, quote: str, origin: str = "deterministic",
           status: str = "accepted") -> Optional[int]:
    """A deterministic claim with one evidence row on the revision's snippet that holds the quote."""
    for s in ctx.store.q("SELECT id, text, said_at, speaker FROM snippet WHERE revision_id=? ORDER BY ord", (rid,)):
        hit = S._find_quote(s["text"], quote)
        if not hit:
            continue
        nkey = S.claim_nkey(subj, pred, modality, value)
        ctx.conn.execute("INSERT OR IGNORE INTO claim(subject_id, predicate, value, modality, said_at, status, origin, nkey)"
                         " VALUES (?,?,?,?,?,?,?,?)", (subj, pred, value, modality, s["said_at"], status, origin, nkey))
        cid = ctx.store.one("SELECT id FROM claim WHERE nkey=?", (nkey,))[0]
        ctx.conn.execute("INSERT OR IGNORE INTO evidence(target, target_id, snippet_id, quote, q_start, q_end, said_by)"
                         " VALUES ('claim',?,?,?,?,?,?)", (cid, s["id"], s["text"][hit[0]:hit[1]][:300], hit[0], hit[1],
                                                         S.known(ctx.conn, s["speaker"])))
        ctx.conn.execute("UPDATE claim SET said_at=min(said_at, ?) WHERE id=?", (s["said_at"], cid))
        return cid
    return None


ITEM_RX = re.compile(r"^\s*[-*]\s+(?:\[[\d:]+\]\s*)?(?:\*\*[^*]{1,60}\*\*\s*:?\s*)?(.+?)\s*$")


def section_items(text: str) -> List[tuple]:
    """("d" or "r", item text) of the Decisions and Risks sections of call notes (en and uk headings)."""
    out, cur = [], None
    for ln in text.split("\n"):
        h = CS.HEADING.match(ln.strip())
        if h:
            cur = SECTION.get(h.group(2).strip().strip(":").casefold())
            continue
        if cur:
            m = ITEM_RX.match(ln)
            if m and not CM.NOTHING.match(m.group(1).strip()):
                out.append((cur, m.group(1).strip()))
    return out


def _call_marks(stem: str, text: str) -> Dict[str, set]:
    p = CL.parse(stem + ".md")
    series = CS.slug(p["slug"]) if p else ""
    m = CS.CALL_NAME.match(stem.lower())
    return {"series": {series} if series else set(), "call": {m.group(1)} if m else set(),
            "text": CS._names(text)}


def notes_items(ctx: Ctx, sid: int, rid: int, uri: str) -> None:
    """The decisions and risks of call notes as d- and r- entities with one claim each (spec section 7.1)."""
    stem = ID.call_stem(uri)
    text = "\n".join(r["text"] for r in ctx.store.q("SELECT text FROM snippet WHERE revision_id=? ORDER BY ord", (rid,)))
    for kind, item in section_items(text):
        eid = ID.item_id(kind, stem, item)
        _entity(ctx, eid, "decision" if kind == "d" else "risk", item, "g1", sid, _call_marks(stem, item), rid=rid)
        _alias(ctx.conn, item, eid, "g1")
        _claim(ctx, eid, "decided" if kind == "d" else "risk_level", item, "statement", rid, item)


def sidecar_items(ctx: Ctx, sid: int, rid: int, uri: str, text: str) -> None:
    """<stem>.notion.json: notion:<page id> aliases on the call's d-, r- and task entities (spec section 7.1). A key
    with no matching item creates the d- entity from the key alone, so the alias always has an entity."""
    try:
        d = json.loads(Path(os.path.join(ctx.root, uri)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    stem = ID.call_stem(uri)
    for kind in ("decisions", "risks"):
        for key, v in (d.get(kind) or {}).items():
            pid = (v or {}).get("id") if isinstance(v, dict) else ""
            eid = ID.item_id(kind[0], stem, key)
            _entity(ctx, eid, "decision" if kind == "decisions" else "risk", key, "g1", sid,
                    _call_marks(stem, key), rid=rid)
            if pid:
                _alias(ctx.conn, ID.notion_alias(pid), eid, "notion")
    tasks = d.get("tasks") or {}
    if tasks:
        for r in ctx.store.q("SELECT e.id, e.name FROM entity e JOIN entity_mark m ON m.entity_id=e.id"
                             " WHERE e.type='task' AND m.kind='callstem' AND m.name=?", (stem,)):
            v = tasks.get(NL.norm(r["name"]))
            if isinstance(v, dict) and v.get("id"):
                _alias(ctx.conn, ID.notion_alias(v["id"]), r["id"], "notion")


def decisions_md_items(ctx: Ctx, sid: int, rid: int) -> None:
    """pacenote/decisions.md lines (decision_notion.parse_snapshot): d- ids keyed by date and title; a call's decision
    with the same title is only a same_as suggestion (spec section 7.1)."""
    from ..decision_notion import parse_snapshot
    text = "\n".join(r["text"] for r in ctx.store.q("SELECT text FROM snippet WHERE revision_id=? ORDER BY ord", (rid,)))
    for it in parse_snapshot(text):
        eid = ID.register_decision_id(it["date"], it["title"])
        _entity(ctx, eid, "decision", it["title"], "g1", sid, {"text": CS._names(it["title"])}, rid=rid)
        _alias(ctx.conn, it["title"], eid, "g1")
        _claim(ctx, eid, "decided", it["title"], "statement", rid, it["title"])
        for r in ctx.store.q("SELECT id FROM entity WHERE type='decision' AND id<>? AND id LIKE 'd-%'", (eid,)):
            other = ctx.store.one("SELECT name FROM entity WHERE id=?", (r["id"],))[0]
            if NL.norm(other) == NL.norm(it["title"]):
                _same_as(ctx, eid, r["id"], rid, it["title"])


def _same_as(ctx: Ctx, a: str, b: str, rid: int, quote: str) -> None:
    for s in ctx.store.q("SELECT id, text, said_at FROM snippet WHERE revision_id=? ORDER BY ord", (rid,)):
        hit = S._find_quote(s["text"], quote)
        if not hit:
            continue
        ctx.conn.execute("INSERT OR IGNORE INTO edge(src_id, rel, dst_id, modality, status, origin, first_said_at, last_said_at)"
                         " VALUES (?,?,?,?,?,?,?,?)", (a, "same_as", b, "statement", "suggestion", "deterministic",
                                                       s["said_at"], s["said_at"]))
        e = ctx.store.one("SELECT id FROM edge WHERE src_id=? AND rel='same_as' AND dst_id=? AND modality='statement'", (a, b))
        ctx.conn.execute("INSERT OR IGNORE INTO evidence(target, target_id, snippet_id, quote, q_start, q_end) VALUES"
                         " ('edge',?,?,?,?,?)", (e[0], s["id"], s["text"][hit[0]:hit[1]], hit[0], hit[1]))
        return


# ---------------------------------------------------------------- the register

REGISTER = "live/commitments.jsonl"
PM_OPS = ("edit", "same", "split", "reject", "drop", "done", "agree", "reopen", "tentative")


def event_time(e: dict) -> str:
    for k in ("at", "created"):
        v = e.get(k)
        if v:
            try:
                return S.utc(str(v))
            except ValueError:
                continue
    return ""


def register_events(store: S.Store, raw: str) -> List[dict]:
    """The register's events with every project slug the project ever had normalised to the uid, before fold and
    before any G1 key function (spec section 13.4)."""
    hist = set(store.meta_json("slug_history", []) or [])
    uid = store.meta("evidence_uid")
    out = []
    for n, ln in enumerate(raw.split("\n"), 1):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("op") and e.get("id"):
            e = dict(e, _line=n)
            if hist and str(e.get("project") or "") in hist:
                e["project"] = uid
            out.append(e)
    return out


def forgotten_item_ids(events: List[dict], stems) -> set:
    """PB-6: the register ids a deleted call added (op add with that call)."""
    return {str(e.get("id")) for e in events if e.get("op") == "add" and e.get("call")
            and ID.call_stem(str(e["call"])) in stems}


def drop_forgotten(events: List[dict], stems) -> List[dict]:
    """PB-6: the register's events without every event of an item a deleted call added (its add, edits, ticks and
    links), so none of its text is indexed again (a rebuild, the next change of the register)."""
    if not stems:
        return events
    ids = forgotten_item_ids(events, stems)
    return [e for e in events if str(e.get("id")) not in ids] if ids else events


REHEARSAL_WHY = "rehearsal"


def drop_rehearsals(events: List[dict]) -> List[dict]:
    """PB-247: the register's events without every event of an item a rehearsal added (a register written before the
    fix still has them until the owner's cleanup); read-side only, the file is not changed."""
    ids = {str(e.get("id")) for e in events if e.get("op") == "add" and e.get("call") and RM.is_rehearsal(str(e["call"]))}
    return [e for e in events if str(e.get("id")) not in ids] if ids else events


def _event_text(e: dict) -> str:
    op = e.get("op")
    if op == "add":
        bits = [str(e.get("text") or "")]
        for k in ("owner", "due"):
            if e.get(k):
                bits.append("{} {}".format(k, e[k]))
        return "task: " + ", ".join(bits)
    if op == "edit":
        return "edit {}: {}".format(e.get("id"), ", ".join("{} {}".format(k, e[k]) for k in ("text", "owner", "due") if e.get(k)))
    return "{} {}".format(op, e.get("id"))


def ingest_register(ctx: Ctx) -> None:
    """live/commitments.jsonl: one snippet per event (said_at = the event's time), tasks as entities from
    commitments.fold() with their G1 and Tracker aliases, PM events as pm_override rows with via = register. The
    register is small, so every change refolds the whole file (which also covers op migrate and op rollback)."""
    path = os.path.join(ctx.root, REGISTER)
    try:
        st = os.stat(path)
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    info = {"kind": "register", "origin": "pm"}
    src = ctx.store.one("SELECT * FROM source WHERE uri=?", (REGISTER,))
    act = ctx.store.one("SELECT * FROM revision WHERE source_id=? AND superseded_at IS NULL", (src["id"],)) if src else None
    events = register_events(ctx.store, raw)
    kept = drop_rehearsals(events)                                  # PB-247: a rehearsal's items never come in
    # a register a rehearsal wrote into has its own hash, so a store that took it in before the fix folds it again once
    h = S.sha(raw) if len(kept) == len(events) else S.sha(raw + "\n#pb247-rehearsals-dropped")
    if act and act["content_hash"] == h:
        return
    events = drop_forgotten(kept, ctx.forgotten)                    # PB-6: a deleted call's items
    times = [t for t in (event_time(e) for e in events) if t]
    with ctx.conn:
        sid = _source(ctx, REGISTER, info, "commitments register")
        vf = min(times) if times else ctx.observed
        if act:
            ctx.conn.execute("UPDATE revision SET superseded_at=?, valid_to=? WHERE id=?", (ctx.observed, ctx.observed, act["id"]))
        rid = ctx.conn.execute("INSERT INTO revision(source_id, content_hash, mtime, size, chars, valid_from, observed_at,"
                               " extract_state) VALUES (?,?,?,?,?,?,?, 'not_needed')",
                               (sid, h, st.st_mtime, st.st_size, len(raw), vf, ctx.observed)).lastrowid
        items = CM.fold([{k: v for k, v in e.items() if k != "_line"} for e in events])
        # the side of an event is the item_side of the add events with its own id, as filter_register decides it
        # (its written client first, PB-73): pos k = the k-th such add (an id with any add on another client's side
        # is other), names stored uncut
        adds: Dict[str, List[list]] = {}
        for e in events:
            if e.get("op") == "add":
                series = CS.slug(str(e.get("series") or "").split("|")[-1])
                m = CS.CALL_NAME.match(os.path.basename(str(e.get("call") or "")).lower())
                marks = [("rtext", x) for x in CS._names(str(e.get("text") or ""))]
                marks += [("rseries", series)] if series else []
                marks += [("rcall", m.group(1))] if m else []
                marks += [("rclient", c) for c in CS.item_clients(e)]      # PB-73: the client it was written with
                adds.setdefault(str(e["id"]), []).append(marks)
        for n, e in enumerate(events):
            txt = _event_text(e)
            raw_e = {k: v for k, v in e.items() if k != "_line"}
            loc = {"lines": [e["_line"], e["_line"]], "event_id": e.get("id"), "op": e.get("op"), "event": raw_e}
            snid = ctx.conn.execute("INSERT INTO snippet(revision_id, ord, text, locator, said_at) VALUES (?,?,?,?,?)",
                                    (rid, n, txt, json.dumps(loc, ensure_ascii=False), event_time(e) or vf)).lastrowid
            ctx.conn.executemany("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?,?,?,?)",
                                 [(snid, kind, k, name) for k, marks in enumerate(adds.get(str(e["id"]), []))
                                  for kind, name in marks])
            if ctx.store.fts:
                ctx.conn.execute("INSERT INTO snippet_fts(rowid, text, heading) VALUES (?,?,?)", (snid, txt, ""))
        by_tracker: Dict[str, dict] = {}
        for it in items:
            series = CS.slug(str(it.get("series") or "").split("|")[-1])
            m = CS.CALL_NAME.match(os.path.basename(str(it.get("call") or "")).lower())
            clients = CS.item_clients(it)                                  # PB-73: kept only when there is one
            marks = {"series": {series} if series else set(), "call": {m.group(1)} if m else set(),
                     "text": CS._names(it.get("text") or ""), "client": clients if len(clients) == 1 else set(),
                     "callstem": {ID.call_stem(str(h.get("call") or "")) for h in CM.history_of(it) if h.get("call")}}
            # PB-73: the client mark is redone, never kept: a later join with another client's mention drops it
            ctx.conn.execute("DELETE FROM entity_mark WHERE entity_id=? AND kind='client'", (it["id"],))
            _entity(ctx, it["id"], "task", it.get("text") or it["id"], "g1", sid, marks, status=it.get("status"))
            for x in it.get("ids") or []:
                if x != it["id"]:
                    _alias(ctx.conn, x, it["id"], "g1")
            tid = ID.tracker_id(it)
            if tid:
                _alias(ctx.conn, tid, it["id"], "tracker")
                first = by_tracker.get(tid)
                if first and ID.tracker_scope(first, it):
                    ctx.conn.execute("UPDATE entity SET merged_into=?, merged_at=? WHERE id=?",
                                     (first["id"], it.get("created") and S.utc(it["created"]) or vf, it["id"]))
                else:
                    by_tracker.setdefault(tid, it)
        ctx.conn.execute("DELETE FROM pm_override WHERE via='register'")
        for e in events:
            if e.get("op") in PM_OPS and e.get("by") not in ("app-auto",):
                val = {k: e[k] for k in ("to", "text", "owner", "due") if e.get(k) is not None}
                ctx.conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES"
                                 " ('entity',?,?,?,?, 'register')",
                                 (e["id"], e["op"], json.dumps(val, ensure_ascii=False) if val else None,
                                  event_time(e) or vf))
        ctx.report["new_revisions"] += 1


def register_events_at(store: S.Store, as_of: Optional[str], passing: bool = False) -> List[dict]:
    """The active register revision's events up to `as_of`. passing: only the events whose snippet the request may
    see (`_snip` cls pass of search.prepare), the events filter_register keeps for the scope (section 5.3)."""
    rows = store.q("SELECT sn.locator, sn.said_at FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                   " ON s.id=rv.source_id{} WHERE s.kind='register' AND rv.superseded_at IS NULL ORDER BY sn.ord".format(
                       " JOIN _snip x ON x.sid=sn.id AND x.cls='pass'" if passing else ""))
    events = []
    for r in rows:
        if as_of and (r["said_at"] or "") > as_of:
            continue
        e = locator_event(r["locator"])
        if e is not None:
            events.append(e)
    return events


def register_fold_at(store: S.Store, as_of: Optional[str], passing: bool = False) -> Dict[str, dict]:
    """{task id: item} from the active register revision's events folded up to `as_of` (spec section 11.2 step 2):
    a task closed after `as_of` is open in that replay. passing: fold only the events the request may see, so a name,
    status or join that comes from another client's events never reaches the request (PB-84 review round 4)."""
    out = {}
    for it in CM.fold(register_events_at(store, as_of, passing)):
        for x in it.get("ids") or [it["id"]]:
            out[x] = it
    return out


# ---------------------------------------------------------------- Tracker snapshot and voices

def tracker_snapshot_path(uid: str) -> Optional[str]:
    state = os.environ.get("LT_AI_STATE")
    if not state or not uid:
        return None
    return str(Path(state).expanduser().parent / "tracker-snapshot" / (uid + ".json"))


def ingest_tracker(ctx: Ctx, path: Optional[str]) -> None:
    """The Tracker snapshot the app writes (spec section 5.2 item 5): one source per item, diffed item by item. No
    file keeps the last ingested state; an item missing from a present file is deleted."""
    path = path or tracker_snapshot_path(ctx.store.meta("evidence_uid"))
    if not path or not os.path.exists(path):
        return
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return
    seen = set()
    with ctx.conn:
        for it in items:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            raw_id = str(it["id"])
            uri = raw_id if raw_id.startswith(("notion:", "crm:")) else ID.notion_alias(raw_id)
            seen.add(uri)
            txt = "{} ({})".format(it.get("text") or "", ", ".join(
                "{} {}".format(k, it[k]) for k in ("status", "owner", "due") if it.get(k)))
            h = S.sha(json.dumps(it, sort_keys=True, ensure_ascii=False))
            sid = _source(ctx, uri, {"kind": "tracker", "origin": "primary"}, str(it.get("text") or uri)[:200])
            ctx.conn.execute("UPDATE source SET state='active', state_reason=NULL WHERE id=? AND state='deleted'", (sid,))
            act = ctx.store.one("SELECT * FROM revision WHERE source_id=? AND superseded_at IS NULL", (sid,))
            if act and act["content_hash"] == h:
                continue
            vf = S.utc(it["last_edited"]) if it.get("last_edited") else ctx.observed
            if act:
                ctx.conn.execute("UPDATE revision SET superseded_at=?, valid_to=? WHERE id=?", (ctx.observed, max(vf, act["valid_from"]), act["id"]))
            rid = ctx.conn.execute("INSERT INTO revision(source_id, content_hash, chars, valid_from, observed_at, extract_state)"
                                   " VALUES (?,?,?,?,?, 'not_needed')", (sid, h, len(txt), max(vf, act["valid_from"]) if act else vf,
                                                                        ctx.observed)).lastrowid
            snid = ctx.conn.execute("INSERT INTO snippet(revision_id, ord, text, locator, said_at) VALUES (?,?,?,?,?)",
                                    (rid, 0, txt, json.dumps({"field": "item", "uri": uri, "text": it.get("text"),
                                                              "status": it.get("status")}, ensure_ascii=False),
                                     vf)).lastrowid
            if ctx.store.fts:
                ctx.conn.execute("INSERT INTO snippet_fts(rowid, text, heading) VALUES (?,?,?)", (snid, txt, ""))
            linked = ctx.store.one("SELECT a.entity_id, en.origin FROM alias a JOIN entity en ON en.id=a.entity_id"
                                   " WHERE a.alias_norm=? AND a.origin='tracker'", (S.norm_alias(uri),))
            eid = linked[0] if linked else "e-" + ID._sha10("task|" + uri)
            ctx.conn.execute("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?, 'item', 0, ?)",
                             (snid, eid))
            # the item's own entity follows every snapshot; a register task linked by its Tracker id keeps the register's
            if not linked or linked[1] == "tracker":
                _entity(ctx, eid, "task", str(it.get("text") or uri), "tracker", sid,
                        {"text": CS._names(str(it.get("text") or ""))}, status=it.get("status"))
                _alias(ctx.conn, uri, eid, "tracker")
            else:
                ctx.conn.execute("INSERT OR IGNORE INTO entity_source(entity_id, source_id) VALUES (?,?)", (eid, sid))
            ctx.report["new_revisions"] += 1
        for r in ctx.store.q("SELECT id, uri FROM source WHERE kind='tracker' AND state='active'"):
            if r["uri"] not in seen:
                ctx.conn.execute("UPDATE source SET state='deleted', state_reason='not in the Tracker', state_at=? WHERE id=?",
                                 (ctx.observed, r["id"]))


def ingest_voices(ctx: Ctx, aliases: Optional[Dict[str, str]]) -> None:
    """People of the voice library: person:<casefold> entities with their aliases (origin voices)."""
    al = ID.voice_aliases() if aliases is None else aliases
    if not al:
        return
    with ctx.conn:
        for spelling, kept in al.items():
            pid = ID.person_id(kept, al)
            eid = "me" if pid == ID.ME else "person:" + pid
            _entity(ctx, eid, "person", kept, "voices", None, {})
            _alias(ctx.conn, spelling, eid, "voices")
            _alias(ctx.conn, kept, eid, "voices")


# ---------------------------------------------------------------- the state-only pass and the request log

def _stems(calls: Iterable[str]) -> List[str]:
    return sorted({ID.call_stem(str(c)) for c in calls or () if str(c).strip()})


def _revoked_ids(ids: Iterable[str]) -> List[str]:
    out = set()
    for x in ids or ():
        x = str(x).strip()
        if not x:
            continue
        x = x.split(":", 1)[1] if x.startswith(("notion:", "google:")) else x
        out.add(x.replace("-", "").lower() if NOTION_ID_RX.fullmatch(x) else x)
        out.add(x[:16])
    return sorted(out)


def apply_state(store: S.Store, hidden_calls=None, revoked=None) -> dict:
    """The state-only pass (spec sections 5.1 and 5.2 item 6): sources of hidden calls -> excluded, revoked documents
    -> revoked, and back to active when they leave the list. Each list is the full current list; None keeps the
    current state. The applied lists are kept in meta so a source written later is born denied (deny_lists).
    A local SQLite write only: no model, network or embed request."""
    now = S.now_utc()
    rep = {"excluded": 0, "revoked": 0, "restored": 0}
    with store.conn:
        if hidden_calls is not None:
            stems = _stems(hidden_calls)
            store.set_meta("hidden_calls", json.dumps(stems))
            ph = ",".join("?" * len(CALL_KINDS))
            for r in store.q("SELECT id, call_key, state, state_reason FROM source WHERE kind IN ({})".format(ph), CALL_KINDS):
                hide = r["call_key"] in stems
                if hide and r["state"] in ("active", "deleted"):
                    store.conn.execute("UPDATE source SET state='excluded', state_reason='hidden call', state_at=? WHERE id=?",
                                       (now, r["id"]))
                    rep["excluded"] += 1
                elif not hide and r["state"] == "excluded" and r["state_reason"] == "hidden call":
                    store.conn.execute("UPDATE source SET state='active', state_reason=NULL, state_at=? WHERE id=?", (now, r["id"]))
                    rep["restored"] += 1
        # PB-247: a rehearsal's source written before the fix leaves the active memory (a state, nothing deleted)
        for r in store.q("SELECT id, call_key FROM source WHERE state='active' AND call_key IS NOT NULL"):
            if RM.is_rehearsal(r["call_key"]):
                store.conn.execute("UPDATE source SET state='excluded', state_reason=?, state_at=? WHERE id=?",
                                   (REHEARSAL_WHY, now, r["id"]))
                rep["excluded"] += 1
        if revoked is not None:
            ids = set(_revoked_ids(revoked))
            store.set_meta("revoked", json.dumps(sorted(ids)))
            for r in store.q("SELECT id, ext_id, state, state_reason FROM source WHERE ext_id IS NOT NULL"):
                rv = r["ext_id"] in ids
                if rv and r["state"] in ("active", "deleted"):
                    store.conn.execute("UPDATE source SET state='revoked', state_reason='no longer shared', state_at=?"
                                       " WHERE id=?", (now, r["id"]))
                    rep["revoked"] += 1
                elif not rv and r["state"] == "revoked":
                    store.conn.execute("UPDATE source SET state='active', state_reason=NULL, state_at=? WHERE id=?", (now, r["id"]))
                    rep["restored"] += 1
    _reconcile(store)
    return rep


# ---------------------------------------------------------------- PB-6: a deleted call leaves project memory

FORGOTTEN_WHY = "deleted call"


def forgotten_calls(store: S.Store) -> set:
    """The call stems deleted from Pacenote (meta forgotten_calls) and the call keys of every forgotten source."""
    out = set(store.meta_json("forgotten_calls", []) or [])
    out |= {r[0] for r in store.q("SELECT DISTINCT call_key FROM source WHERE state='forgotten' AND call_key IS NOT NULL")}
    return out


def locator_event(locator) -> Optional[dict]:
    """The event object of a register snippet's locator, or None when the locator is not JSON, not an object or holds
    no event object (the one parser of register locators: search, the purge, the fold)."""
    try:
        e = json.loads(locator).get("event")
    except (ValueError, TypeError, AttributeError):
        return None
    return e if isinstance(e, dict) else None


def register_snippet_events(store: S.Store) -> list:
    """(snippet id, event) of every register snippet, all revisions, whose locator holds an event object (search's
    deny list and the purge); a bad locator is skipped."""
    out = []
    for r in store.q("SELECT sn.id, sn.locator FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                     " ON s.id=rv.source_id WHERE s.kind='register'"):
        e = locator_event(r["locator"])
        if e is not None:
            out.append((r["id"], e))
    return out


def forget(store: S.Store, calls) -> dict:
    """`evidence forget --calls`: the calls deleted with their files (the app sends the full list of its deleted-call
    ledger). The list only grows: a key is never lifted here, so a forgotten call never comes back by itself (owner
    decision D1; a restore is a follow-up). Every source of those calls, active, deleted or hidden, goes `forgotten`;
    apply_state never restores that state and born_state gives it to a file that comes back. Then the purge."""
    stems = forgotten_calls(store) | set(_stems(calls))
    now = S.now_utc()
    n = 0
    with store.conn:
        store.set_meta("forgotten_calls", json.dumps(sorted(stems)))
        for k in sorted(stems):
            n += store.conn.execute("UPDATE source SET state='forgotten', state_reason=?, state_at=? WHERE call_key=?"
                                    " AND state<>'forgotten'", (FORGOTTEN_WHY, now, k)).rowcount
    rep = {"forgotten": n, "calls": len(stems), "purge": purge_forgotten(store)}
    _reconcile(store)
    return rep


def purge_forgotten(store: S.Store) -> dict:
    """The text of forgotten calls out of the store, modeled on the revoked purge of vacuum: the revisions with their
    snippets, every claim and edge they quote (with all its evidence, as for a revoked file), the topic sentences that
    cite a purged fact (the topics go `stale`; a topic held only by the call's own entities goes whole, _forget_topics),
    the extraction cache rows of their segments, the call's register events and task entities, every entity the call
    alone made (its decisions and risks, model-made names seen only in it) and the model-made aliases seen only in it.
    The FTS index is rebuilt. A no-op when nothing is left to purge."""
    rep = {"revisions": 0, "snippets": 0, "claims": 0, "edges": 0, "entities": 0, "topics": 0}
    stems = forgotten_calls(store)
    if not stems:
        return rep
    revs = [r[0] for r in store.q("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.state='forgotten'")]
    events = register_snippet_events(store)
    task_ids = forgotten_item_ids([e for _i, e in events], stems)
    reg_snips = [i for i, e in events if str(e.get("id")) in task_ids]
    tasks_left = [t for t in task_ids if store.one("SELECT 1 FROM entity WHERE id=?", (t,))]
    if not revs and not reg_snips and not tasks_left:
        return rep
    c = store.conn
    with c:
        for t in _FORGET_TEMPS:
            c.execute("DROP TABLE IF EXISTS temp.{}".format(t))
        c.execute("CREATE TEMP TABLE _frev(id INTEGER PRIMARY KEY)")
        c.executemany("INSERT INTO _frev VALUES (?)", [(x,) for x in revs])
        c.execute("CREATE TEMP TABLE _fsn(id INTEGER PRIMARY KEY)")
        c.execute("INSERT INTO _fsn SELECT id FROM snippet WHERE revision_id IN (SELECT id FROM _frev)")
        c.executemany("INSERT OR IGNORE INTO _fsn VALUES (?)", [(x,) for x in reg_snips])
        c.execute("CREATE TEMP TABLE _ftask(id TEXT PRIMARY KEY)")
        c.executemany("INSERT OR IGNORE INTO _ftask VALUES (?)", [(x,) for x in task_ids])
        # the facts these snippets quote, and every entity the call touched (checked for other backing below)
        c.execute("CREATE TEMP TABLE _gone AS SELECT DISTINCT target, target_id FROM evidence WHERE snippet_id IN"
                  " (SELECT id FROM _fsn)")
        c.execute("CREATE TEMP TABLE _fent(id TEXT PRIMARY KEY)")
        c.execute("INSERT OR IGNORE INTO _fent SELECT entity_id FROM entity_source WHERE source_id IN"
                  " (SELECT id FROM source WHERE state='forgotten')")
        c.execute("INSERT OR IGNORE INTO _fent SELECT entity_id FROM entity_rev WHERE revision_id IN (SELECT id FROM _frev)")
        c.execute("INSERT OR IGNORE INTO _fent SELECT entity_id FROM alias_seen WHERE snippet_id IN (SELECT id FROM _fsn)")
        c.execute("INSERT OR IGNORE INTO _fent SELECT subject_id FROM claim WHERE id IN (SELECT target_id FROM _gone"
                  " WHERE target='claim')")
        for col in ("src_id", "dst_id"):
            c.execute("INSERT OR IGNORE INTO _fent SELECT {} FROM edge WHERE id IN (SELECT target_id FROM _gone"
                      " WHERE target='edge')".format(col))
        c.execute("DELETE FROM _fent WHERE id IN ('me') OR id IN (SELECT id FROM entity WHERE origin='voices')")
        # topics that read or cite any of it go `stale` (spec 4.4 step 3, as vacuum does for a revoked file); the
        # sentences citing a purged fact go whole. Captured before the cites go.
        c.execute("CREATE TEMP TABLE _ftop(id INTEGER PRIMARY KEY)")
        c.execute("INSERT OR IGNORE INTO _ftop SELECT topic_id FROM topic_source WHERE source_id IN"
                  " (SELECT id FROM source WHERE state='forgotten')")
        c.execute("INSERT OR IGNORE INTO _ftop SELECT x.topic_id FROM topic_input x JOIN _gone g ON g.target=x.target AND"
                  " g.target_id=x.target_id")
        c.execute("CREATE TEMP TABLE _fsent(id INTEGER PRIMARY KEY)")
        c.execute("INSERT OR IGNORE INTO _fsent SELECT x.sentence_id FROM topic_cite x JOIN _gone g ON g.target=x.target"
                  " AND g.target_id=x.target_id")
        # every claim and edge a forgotten snippet quotes goes with all its evidence (as for a revoked file)
        for t in ("evidence", "topic_cite", "topic_input"):
            c.execute("DELETE FROM {t} WHERE EXISTS (SELECT 1 FROM _gone g WHERE g.target={t}.target AND"
                      " g.target_id={t}.target_id)".format(t=t))
        rep["claims"] = c.execute("DELETE FROM claim WHERE id IN (SELECT target_id FROM _gone WHERE target='claim')").rowcount
        rep["edges"] = c.execute("DELETE FROM edge WHERE id IN (SELECT target_id FROM _gone WHERE target='edge')").rowcount
        c.execute("DELETE FROM segment_cache WHERE seg_hash IN (SELECT seg_hash FROM run_item WHERE revision_id IN"
                  " (SELECT id FROM _frev) AND seg_hash IS NOT NULL)")
        rep["snippets"] = c.execute("SELECT count(*) FROM _fsn").fetchone()[0]
        c.execute("DELETE FROM snippet WHERE id IN (SELECT id FROM _fsn)")
        rep["revisions"] = c.execute("DELETE FROM revision WHERE id IN (SELECT id FROM _frev)").rowcount
        # the entities the call alone made: nothing else backs them any more; its register items always go
        c.execute("CREATE TEMP TABLE _fdel(id TEXT PRIMARY KEY)")
        c.execute("INSERT INTO _fdel SELECT id FROM _ftask WHERE id IN (SELECT id FROM entity)")
        c.execute("INSERT OR IGNORE INTO _fdel SELECT f.id FROM _fent f JOIN entity en ON en.id=f.id WHERE"
                  " NOT EXISTS (SELECT 1 FROM entity_source es JOIN source s ON s.id=es.source_id WHERE"
                  " es.entity_id=f.id AND s.state<>'forgotten')"
                  " AND NOT EXISTS (SELECT 1 FROM entity_rev er WHERE er.entity_id=f.id)"
                  " AND NOT EXISTS (SELECT 1 FROM claim cl WHERE cl.subject_id=f.id)"
                  " AND NOT EXISTS (SELECT 1 FROM alias_seen a WHERE a.entity_id=f.id)")
        for col in ("src_id", "dst_id"):
            rep["edges"] += c.execute("DELETE FROM edge WHERE {} IN (SELECT id FROM _fdel)".format(col)).rowcount
        rep["claims"] += c.execute("DELETE FROM claim WHERE subject_id IN (SELECT id FROM _fdel)").rowcount
        # the second wave: a sentence citing a fact of those entities goes too, its topic goes stale
        orphan = ("(target='claim' AND target_id NOT IN (SELECT id FROM claim)) OR"
                  " (target='edge' AND target_id NOT IN (SELECT id FROM edge))")
        c.execute("INSERT OR IGNORE INTO _fsent SELECT sentence_id FROM topic_cite WHERE " + orphan)
        c.execute("INSERT OR IGNORE INTO _ftop SELECT topic_id FROM topic_input WHERE " + orphan)
        for t in ("evidence", "topic_cite", "topic_input"):
            c.execute("DELETE FROM {} WHERE {}".format(t, orphan))
        rep["topics"] = _forget_topics(store)
        c.execute("UPDATE claim SET said_by=NULL WHERE said_by IN (SELECT id FROM _fdel)")
        c.execute("UPDATE evidence SET said_by=NULL WHERE said_by IN (SELECT id FROM _fdel)")
        c.execute("UPDATE entity SET merged_into=NULL WHERE merged_into IN (SELECT id FROM _fdel)")
        c.execute("DELETE FROM pm_override WHERE target='entity' AND target_key IN (SELECT id FROM _fdel)")
        rep["entities"] = c.execute("DELETE FROM entity WHERE id IN (SELECT id FROM _fdel)").rowcount
        # a model-made alias of a surviving entity seen only in the call goes now, not at the next vacuum
        c.execute("DELETE FROM alias WHERE origin='llm' AND entity_id IN (SELECT id FROM _fent) AND NOT EXISTS"
                  " (SELECT 1 FROM alias_seen s WHERE s.alias_norm=alias.alias_norm AND s.entity_id=alias.entity_id)")
        if store.fts:
            c.execute("INSERT INTO snippet_fts(snippet_fts) VALUES ('rebuild')")
        for t in _FORGET_TEMPS:
            c.execute("DROP TABLE IF EXISTS temp.{}".format(t))
    return rep


_FORGET_TEMPS = ("_frev", "_fsn", "_fent", "_ftask", "_gone", "_fdel", "_ftop", "_fsent", "_flost")


def _forget_topics(store: S.Store) -> int:
    """Inside purge_forgotten's transaction, after _fsent (the sentences citing a purged fact), _ftop (the topics that
    read the call) and _fdel are built: those sentences go (with their topic_fts rows), the call's own entities and
    register items leave every topic; a topic left with no member goes whole, so its label keeps none of the call's
    words; every other touched topic goes `stale` for the next summarise and, when it lost a member, takes the name of
    its top remaining member (topics._label). Returns the number of topics deleted."""
    c = store.conn
    gone_m = "entity_id IN (SELECT id FROM _fdel) OR entity_id IN (SELECT id FROM _ftask)"
    c.execute("CREATE TEMP TABLE _flost AS SELECT DISTINCT topic_id AS id FROM topic_member WHERE " + gone_m)
    c.execute("INSERT OR IGNORE INTO _ftop SELECT id FROM _flost")
    c.execute("INSERT OR IGNORE INTO _ftop SELECT topic_id FROM topic_sentence WHERE id IN (SELECT id FROM _fsent)")
    c.execute("DELETE FROM topic_member WHERE " + gone_m)
    empty = [r[0] for r in c.execute("SELECT id FROM _ftop WHERE NOT EXISTS (SELECT 1 FROM topic_member m WHERE"
                                     " m.topic_id=_ftop.id)").fetchall()]
    if store.fts:
        for r in c.execute("SELECT id, text FROM topic_sentence WHERE id IN (SELECT id FROM _fsent) OR topic_id IN"
                           " (SELECT id FROM _ftop WHERE NOT EXISTS (SELECT 1 FROM topic_member m WHERE"
                           " m.topic_id=_ftop.id))").fetchall():
            c.execute("INSERT INTO topic_fts(topic_fts, rowid, text) VALUES ('delete', ?, ?)", (r[0], r[1]))
    c.execute("DELETE FROM topic_sentence WHERE id IN (SELECT id FROM _fsent)")
    c.executemany("DELETE FROM topic WHERE id=?", [(t,) for t in empty])
    c.execute("UPDATE topic SET state='stale' WHERE state='ready' AND id IN (SELECT id FROM _ftop)")
    for (tid,) in c.execute("SELECT id FROM _flost WHERE id IN (SELECT id FROM topic)").fetchall():
        top = c.execute("SELECT m.entity_id, en.name FROM topic_member m LEFT JOIN entity en ON en.id=m.entity_id"
                        " WHERE m.topic_id=? ORDER BY m.weight DESC, m.entity_id LIMIT 1", (tid,)).fetchone()
        c.execute("UPDATE topic SET label=? WHERE id=?", ((top[1] or top[0])[:120], tid))
    return len(empty)


def _reconcile(store: S.Store) -> bool:
    """PB-53 G3 (7.2): after a writer commits, every snapshot and ledger of the store follows its state (outside the
    writer's transaction; a failure is retried by the next writer)."""
    from .related import reconcile_quietly
    return reconcile_quietly(store)


def apply_request(store: S.Store, req: dict) -> bool:
    """One request of the log in one transaction with its state_request row; a re-sent request id is a no-op."""
    rid = req["request_id"]
    if store.one("SELECT 1 FROM state_request WHERE request_id=?", (rid,)):
        return False
    kind, p = req["kind"], req.get("payload") or {}
    if kind == "hidden_calls":
        apply_state(store, hidden_calls=p.get("hidden_calls") or [])
    elif kind == "forgotten_calls":
        forget(store, p.get("calls") or [])
    elif kind == "revoked":
        apply_state(store, revoked=p.get("revoked") or [])
    elif kind == "override":
        write_override(store, p)
    with store.conn:
        store.conn.execute("INSERT OR IGNORE INTO state_request(request_id, kind, payload, received_at, applied_at)"
                           " VALUES (?,?,?,?,?)", (rid, kind, json.dumps(p, ensure_ascii=False), req.get("at") or S.now_utc(),
                                                   S.now_utc()))
    return True


def apply_pending(store: S.Store) -> int:
    """Every log line whose request id has no state_request row, in file order (the caller holds the project lock)."""
    n = 0
    for req in store.pending_requests():
        n += 1 if apply_request(store, req) else 0
    return n


def write_override(store: S.Store, p: dict) -> None:
    """One pm_override row (spec section 11.6). Keys stay natural (alias keys such as notion:<page id> are resolved
    whenever overrides are read, never at write time)."""
    with store.conn:
        store.conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES (?,?,?,?,?,?)",
                           (p.get("target") or "entity", str(p["key"]), str(p["field"]), p.get("value"),
                            S.utc(p["at"]) if p.get("at") else S.now_utc(), p.get("via") or "app"))
    _reconcile(store)


# ---------------------------------------------------------------- relabel on an added label (spec section 5.2)

def relabel(store: S.Store, universe: set, added: List[str], stop: Optional[Callable[[], bool]] = None,
            done: Optional[Callable[[], None]] = None) -> dict:
    """Split stored snippets where the invariant now asks for a cut, from snippet.text alone (superseded revisions
    included): new rows with ord renumbered, their marks, and every evidence row re-anchored by its offset inside the
    old snippet to the new piece that holds the whole quote. A quote that crosses a new cut is dropped. Claims, edges
    and pm_override rows keep their natural keys. In the same transaction, every topic that read a relabelled
    revision's source loses its summary and goes `pending` (S4, section 8.7). No model, network or embed request.
    A stopped relabel goes on where it ended: `relabel_at` in meta holds the last finished revision and the labels it
    was cut with (other labels start it again), written with that revision. `done()` counts a finished revision as a
    unit of the pass, so the time limit ends it between two revisions."""
    rep = {"added": list(added), "revisions": 0, "split": 0, "dropped_quotes": 0, "topics_invalidated": 0}
    add = set(added)
    revs = [r[0] for r in store.q(
        "SELECT DISTINCT sn.revision_id FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
        " ON s.id=rv.source_id WHERE s.kind NOT IN ('register','tracker') ORDER BY sn.revision_id")]
    key = hashlib.sha256(json.dumps([sorted(universe), sorted(add)], ensure_ascii=False).encode()).hexdigest()[:16]
    at = store.meta_json("relabel_at", {}) or {}
    last = int(at.get("revision") or 0) if at.get("key") == key else 0
    revs = [r for r in revs if r > last]
    seen_to = last

    def mark(rid: int) -> None:
        store.set_meta("relabel_at", json.dumps({"key": key, "revision": rid}))

    labels = set(store.meta_json("labels", []) or [])
    for n, rid in enumerate(revs):
        if stop is not None and stop():
            rep["left"] = len(revs) - n         # PB-382: the universe stays old, the next pass goes on from here
            if seen_to > last:
                with store.conn:
                    mark(seen_to)               # also past the revisions that needed no cut
            return rep
        rows = store.q("SELECT * FROM snippet WHERE revision_id=? ORDER BY ord", (rid,))
        if not any(add & CS._names(r["text"]) for r in rows):
            seen_to = rid
            continue
        src = store.one("SELECT s.uri FROM source s JOIN revision rv ON rv.source_id=s.id WHERE rv.id=?", (rid,))[0]
        pmarks = path_marks(src) if not src.startswith("/") else set()
        with store.conn:
            sid = store.one("SELECT source_id FROM revision WHERE id=?", (rid,))[0]
            rep["topics_invalidated"] += S.invalidate_topics(store.conn, [sid])
            plan = []
            for r in rows:
                loc = json.loads(r["locator"])
                l0, c0 = loc.get("lines", [1, 1])[0], loc.get("chars", [0, 0])[0]
                pieces = LK.chunks_at(r["text"], universe, width=10 ** 9)
                path = [list(p) for p in loc.get("path") or []]
                plan.append((r, loc, l0, c0, pieces, path))
            # PB-382: a new piece takes the vector of a snippet with the same text of the same file (any revision),
            # read in one go per revision. It was one lookup by text per piece over the whole snippet table: no
            # index has the text, so each was a full read of the store (hours on an 11 GB store, inside one step).
            wanted = {pc["text"] for _r, _l, _a, _b, pieces, _p in plan if len(pieces) > 1 for pc in pieces}
            known: Dict[str, bytes] = {}
            if wanted:
                for t, v in store.conn.execute("SELECT sn.text, sn.vec FROM revision rv JOIN snippet sn"
                                               " ON sn.revision_id=rv.id WHERE rv.source_id=? AND sn.vec IS NOT NULL",
                                               (sid,)):
                    if t in wanted and t not in known:
                        known[t] = v
            for r, *_rest in plan:
                store.conn.execute("UPDATE snippet SET ord=-ord-1 WHERE id=?", (r["id"],))
            ordn = 0
            for r, loc, l0, c0, pieces, path in plan:
                if len(pieces) <= 1:
                    store.conn.execute("UPDATE snippet SET ord=? WHERE id=?", (ordn, r["id"]))
                    ordn += 1
                    _remark(store, r["id"], pmarks, path, r["text"], l0, universe)
                    continue
                ev = store.q("SELECT * FROM evidence WHERE snippet_id=?", (r["id"],))
                seen = store.q("SELECT * FROM alias_seen WHERE snippet_id=?", (r["id"],))
                for pc in pieces:
                    a, b = pc["chars"]
                    nloc = dict(loc, lines=[l0 + pc["lines"][0] - 1, l0 + pc["lines"][1] - 1], chars=[c0 + a, c0 + b])
                    nid = store.conn.execute(
                        "INSERT INTO snippet(revision_id, ord, text, locator, heading, speaker, said_at, client_set, vec)"
                        " VALUES (?,?,?,?,?,?,?,?,NULL)",
                        (rid, ordn, pc["text"], json.dumps(nloc, ensure_ascii=False), r["heading"], r["speaker"], r["said_at"],
                         _client_set(set(pmarks) | {n for ms in pc["marks"].values() for n in ms}, labels))).lastrowid
                    ordn += 1
                    if pc["text"] in known:
                        store.conn.execute("UPDATE snippet SET vec=? WHERE id=?", (known[pc["text"]], nid))
                    _remark(store, nid, pmarks, path, pc["text"], l0 + pc["lines"][0] - 1, universe)
                    if store.fts:
                        store.conn.execute("INSERT INTO snippet_fts(rowid, text, heading) VALUES (?,?,?)",
                                           (nid, pc["text"], r["heading"] or ""))
                    for e in ev:
                        if e["q_start"] >= a and e["q_end"] <= b:
                            store.conn.execute("INSERT OR IGNORE INTO evidence(target, target_id, snippet_id, quote, q_start,"
                                               " q_end, said_by) VALUES (?,?,?,?,?,?,?)",
                                               (e["target"], e["target_id"], nid, e["quote"], e["q_start"] - a, e["q_end"] - a,
                                                e["said_by"]))
                    for s_ in seen:
                        if S._find_quote(pc["text"], s_["alias_norm"]):
                            store.conn.execute("INSERT OR IGNORE INTO alias_seen VALUES (?,?,?)",
                                               (s_["alias_norm"], s_["entity_id"], nid))
                for e in ev:
                    if not any(e["q_start"] >= pc["chars"][0] and e["q_end"] <= pc["chars"][1] for pc in pieces):
                        rep["dropped_quotes"] += 1
                if store.fts:
                    store.conn.execute("INSERT INTO snippet_fts(snippet_fts, rowid, text, heading) VALUES ('delete',?,?,?)",
                                       (r["id"], r["text"], r["heading"] or ""))
                store.conn.execute("DELETE FROM snippet WHERE id=?", (r["id"],))
                rep["split"] += 1
            rep["revisions"] += 1
            mark(rid)
        seen_to = rid
        if done is not None:
            done()
    with store.conn:
        store.set_meta("label_universe", json.dumps(sorted(universe)))
        store.set_meta("relabel_at", "{}")
    return rep


def _remark(store: S.Store, snid: int, pmarks: set, path: List, text: str, first_line: int, universe: set) -> None:
    store.conn.execute("DELETE FROM snippet_mark WHERE snippet_id=?", (snid,))
    rows = [(snid, "path", 0, n) for n in pmarks]
    for lv, title in path:
        rows += [(snid, "heading", int(lv), n) for n in CS._names(title) & universe]
    for i, ln in enumerate(text.split("\n")):
        if ln.strip() and not CS.HEADING.match(ln.strip()):
            rows += [(snid, "line", first_line + i, n) for n in CS._names(ln) & universe]
    store.conn.executemany("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?,?,?,?)", rows)
