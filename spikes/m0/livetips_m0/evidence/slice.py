"""PB-122 graph-T8 (PB-56 section 7, SX3 5.3): the slice loader.

The server builds a viewer-specific, bounded, read-only export of the project graph (the slice, PB-56 7.2). This module
loads it into a temporary SQLite file of the PB-52 G2 schema, so the live lookup (search(mode="live"), PB-54) and the
extraction catalog (PB-52 8.3, the dedupe hint) run on local data and unchanged. The file is opened through iface.open_store
("sqlite"), so what comes back is an ordinary EvidenceStore.

    load_slice(src, path=None, workdir=None) -> EvidenceStore   a full slice into a new file (refused when it exists)
    apply_delta(store, src) -> report                             a delta: removals first, then additions, one transaction
    apply_changes(store, changes) -> report                       the removal feed of GET /v1/graph/changes
    remove(store, kind, ref) -> report                            one removal (run, call, object, owner, ref)
    info(store) -> dict                                           seq, sel_hash, truncated, ... from the header
    catalog(store, view, limit=60) -> list                        the extraction catalog over the slice (dedupe hint)
    wipe(store)                                                   close and delete the file and its -wal and -shm

WIRE SHAPE (assumed from PB-56 2.2 and 7.2; graph-T6, the server, is not merged in this repo and the object contract
`docs/specs/PB-122-object-contract.md` does not exist yet, so this table is the one place to change when T6 differs).
NDJSON, one object per line, `src` is a path (gzip detected by its first bytes), bytes, text or an iterable of lines
or dicts. Line 1 is the header; the rest may come in any order:

    {"header":  {seq, full, sel_hash, fold_version, rules_versions, generated_at, items, truncated, client_list, members}}
    {"snippet": {run_id, owner_id, call_id, object_id, object_kind, object_rev, extractor_id, content_hash, ord, text,
                 locator, heading, said_at, valid_from, valid_to, speaker, marks: [{kind, pos, name}], client_set,
                 title, origin_class}}
    {"entity":  {id, type, name, client, status, origin, merged_into}}
    {"name":    {entity_id, alias_norm, name, run_id, ord, owner_id, call_id, said_at, status, lang}}
    {"claim":   {subject, predicate, modality, nkey, value, said_by, said_at, due, status, confidence, client_set}}
    {"edge":    {src, rel, dst, modality, status, confidence, first_said_at, last_said_at, client_set}}
    {"evidence": {target: claim|edge, key (the nkey, or src|rel|dst|modality), run_id, ord, quote, q_start, q_end,
                  said_by, value}}
    {"merge":   {kind: same|split|reject, a, b, scope}}
    {"override": {target, target_key, field, value, at, via}}     the viewer's PM edits (PB-56 4.6) that search honors:
                                                                  reject and supersede; the file's pm_override table
    {"removed": {kind, ref}}   (a delta only) kind is a short kind (run|call|object|owner|ref) or a change-feed kind of
                               PB-56 7.4 (call_private, member_left, run_superseded, ...); an unknown kind or an empty
                               ref refuses the whole delta (SliceError), so a misspelled removal never leaves rows behind

A name or evidence row that cites no snippet but carries `ref` (a register-derived row, PB-56 3.7) gets a carrier
snippet of its own run `ref:<ref>` (text = the line's `text`, else the name or the quote), so `removed ref` removes
exactly it. Rows are keyed by natural keys (run_id and ord, nkey), never by a server row id.

Mapping, decided here: a synthetic `source` per object (uri `server:<object_id>`; the object kinds of calls keep their
kind, every other kind is `file`), a synthetic `revision` per run (so the local UNIQUE (revision_id, ord) never meets two
runs' copies and a run removal deletes exactly that revision's rows), `origin` of every entity, alias and claim is `llm`
(visibility then comes from passing evidence and alias_seen, as for the owner's own extraction), `client_set` and
`entity.name` are the viewer-computed values of the lines, and header `client_list` becomes meta `label_universe` (a
scoped live request is otherwise "stale" and only rows under own folders pass; a slice has no folders). run, owner, call
and object of every synthetic revision live in the side table `slice_run` of this file, not in the G2 schema. The slice
has no vectors (PB-56 decision 3a): snippet.vec and alias.vec stay NULL and live mode runs on names and full text.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional

from . import iface as IF

SIDE = """
CREATE TABLE IF NOT EXISTS slice_run (
  run_id TEXT PRIMARY KEY, revision_id INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
  source_id INTEGER NOT NULL, owner_id TEXT NOT NULL DEFAULT '', call_id TEXT NOT NULL DEFAULT '',
  object_id TEXT NOT NULL DEFAULT '', object_rev INTEGER, extractor_id TEXT NOT NULL DEFAULT '', ref TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS slice_run_call ON slice_run(call_id);
CREATE INDEX IF NOT EXISTS slice_run_obj ON slice_run(object_id);
CREATE INDEX IF NOT EXISTS slice_run_owner ON slice_run(owner_id);
CREATE INDEX IF NOT EXISTS slice_run_ref ON slice_run(ref);
CREATE TABLE IF NOT EXISTS slice_name (
  entity_id TEXT NOT NULL, run_id TEXT NOT NULL, name TEXT NOT NULL, said_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (entity_id, run_id, name));
CREATE TABLE IF NOT EXISTS slice_value (
  claim_id INTEGER NOT NULL, run_id TEXT NOT NULL, value TEXT, said_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (claim_id, run_id));
"""

CALL_OBJECT_KINDS = ("transcript", "notes", "brief", "sheet", "link_sidecar")
REMOVAL_KINDS = {"call_private": "call", "call_hidden": "call", "call_deleted": "call", "object_revoked": "object",
                 "member_left": "owner", "run_superseded": "run", "run_deleted": "run", "register_retired": "ref"}
CHANGE_COLUMN = {"run": "run_id", "call": "call_id", "object": "object_id", "owner": "owner_id", "ref": "ref"}
# change-feed kinds that are not removals (PB-56 graph_change): their rows arrive as a delta or a full slice (PB-56 7.3)
NON_REMOVAL_KINDS = frozenset(("call_public", "call_unhidden", "object_restored", "member_back", "revision_closed",
                               "client_list", "fold_version"))
HEADER_META = ("seq", "full", "sel_hash", "fold_version", "rules_versions", "generated_at", "items", "truncated",
               "client_list", "members")


class SliceError(Exception):
    """A slice or delta the loader refuses; nothing was written."""


def removal_column(kind) -> Optional[str]:
    """The slice_run column a removal kind matches, for the short kind (run, call, object, owner, ref) and for the
    change-feed kind (call_private, member_left, ...); None for anything else."""
    k = _s(kind)
    return CHANGE_COLUMN.get(REMOVAL_KINDS.get(k, k))


# ---------------------------------------------------------------- reading

def read_lines(src) -> List[dict]:
    """All lines of `src` as dicts, read to the end before anything is written (a cut gzip stream or a bad line raises
    SliceError and leaves the store as it was)."""
    try:
        if isinstance(src, Path) or (isinstance(src, str) and "\n" not in src and not src.lstrip().startswith("{")
                                     and os.path.exists(src)):
            src = Path(src).read_bytes()
        if isinstance(src, (bytes, bytearray)):
            raw = bytes(src)
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            items: Iterable = raw.decode("utf-8").split("\n")
        elif isinstance(src, str):
            items = src.split("\n")
        else:
            items = src
        out = []
        for ln in items:
            if isinstance(ln, (bytes, bytearray)):
                ln = bytes(ln).decode("utf-8")
            if isinstance(ln, str):
                if not ln.strip():
                    continue
                ln = json.loads(ln)
            if not isinstance(ln, dict) or len(ln) != 1:
                raise SliceError("a slice line is one object with one key")
            out.append(ln)
        return out
    except SliceError:
        raise
    except (OSError, EOFError, ValueError, UnicodeDecodeError) as e:        # gzip.BadGzipFile is an OSError
        raise SliceError("the slice stream is cut or not valid: {}".format(type(e).__name__)) from e


def _split(lines: List[dict]):
    if not lines or "header" not in lines[0] or not isinstance(lines[0]["header"], dict):
        raise SliceError("the first line of a slice is its header")
    by: Dict[str, List[dict]] = {}
    unknown = 0
    for ln in lines[1:]:
        (k, v), = ln.items()
        if k == "removed" and not isinstance(v, dict):
            raise SliceError("a removal line is an object with kind and ref")
        if k in ("snippet", "entity", "name", "claim", "edge", "evidence", "merge", "override", "removed") and isinstance(v, dict):
            by.setdefault(k, []).append(v)
        else:
            unknown += 1                    # a kind a later server adds: counted, never an error
    return lines[0]["header"], by, unknown


# ---------------------------------------------------------------- opening and closing

def load_slice(src, path=None, workdir=None) -> IF.EvidenceStore:
    """A full slice into a new temporary file of the G2 schema. `path` must not exist (or be empty); without it a file
    is made in `workdir`. The caller passes the call's workspace as `workdir` (PB-56 7.1, owner decision 19: the slice
    file lives in the workspace and is wiped after the call); the system temp folder is only the fallback for tests and
    tools. A failed load removes the file."""
    header, by, _unknown = _split(read_lines(src))
    if not header.get("full", True):
        raise SliceError("a delta needs a loaded slice: use apply_delta")
    if path is None:
        fd, p = tempfile.mkstemp(prefix="slice-", suffix=".sqlite", dir=str(workdir) if workdir else None)
        os.close(fd)
        path = Path(p)
    else:
        path = Path(path)
        if path.exists() and path.stat().st_size:
            raise SliceError("the slice file exists: a slice is loaded into a new file")
    st = IF.open_store("sqlite", path=str(path), uid="slice")
    try:
        with st.conn:
            st.conn.executescript(SIDE)
        _apply(st, header, by, delta=False, unknown=_unknown)
    except Exception:
        wipe(st)
        raise
    return st


def apply_delta(store: IF.EvidenceStore, src) -> dict:
    """A delta (header full false): its removals first, then its additions, in one local transaction. The old slice plus
    the delta holds the same rows as a full slice at the new seq (PB-56 7.3). A delta without an integer seq, or older
    than the loaded slice, is refused."""
    header, by, _unknown = _split(read_lines(src))
    if header.get("full", False):
        raise SliceError("a full slice is loaded into a new file: use load_slice")
    if store.meta("slice_seq", "") == "":
        raise SliceError("no slice is loaded in this file")
    seq, held = header.get("seq"), store.meta_json("slice_seq", None)
    if not isinstance(seq, int) or isinstance(seq, bool):
        raise SliceError("a delta header carries its seq")
    if isinstance(held, int) and seq < held:
        raise SliceError("a delta older than the loaded slice")       # an equal seq (nothing changed) is fine
    return _apply(store, header, by, delta=True, unknown=_unknown)


def wipe(store: IF.EvidenceStore) -> None:
    """Close the store and delete its file with the WAL and SHM files (the slice is wiped after the call, SX3 4.2)."""
    path = Path(store.path)
    try:
        store.close()
    except sqlite3.Error:
        pass
    for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def info(store: IF.EvidenceStore) -> dict:
    out = {k: store.meta_json("slice_" + k, None) for k in HEADER_META}
    out["loaded"] = out["seq"] is not None
    out["report"] = store.meta_json("slice_report", None) or {"dropped": 0, "unknown": 0}
    return out


def catalog(store: IF.EvidenceStore, view: dict, limit: int = 60) -> List[dict]:
    """The extraction catalog (PB-52 8.3) over the slice: the dedupe hint that saves tokens and is never an authority
    (PB-56 4.1: the server folds). The slice carries no folders, so scope is the slice's own client list, by marks."""
    from . import extract as EX
    labels = list(store.meta_json("slice_client_list", []) or [])
    return EX.catalog(store, view, "", labels=labels, limit=limit)


# ---------------------------------------------------------------- applying

def _s(v) -> str:
    return "" if v is None else str(v)


def _apply(store, header: dict, by: Dict[str, List[dict]], delta: bool, unknown: int = 0) -> dict:
    conn = store.conn
    rep = {"removed_runs": 0, "runs": 0, "snippets": 0, "entities": 0, "names": 0, "claims": 0, "edges": 0,
           "evidence": 0, "dropped": 0, "merges": 0}
    at = _s(header.get("generated_at")) or "1970-01-01T00:00:00Z"
    # a removal the file cannot match (unknown kind, no ref) would leave rows a viewer may no longer see: refuse the
    # whole delta before anything is written
    for r in by.get("removed", []) if delta else []:         # a full slice goes into a new file: nothing to remove
        if not removal_column(r.get("kind")) or not _s(r.get("ref")):
            raise SliceError("a removal line names no known kind and ref")
    # a run delivered again replaces its copy: the same run id is never held twice (a register carrier `ref:<ref>` too)
    again = {_s(s.get("run_id")) for s in by.get("snippet", [])}
    again |= {"ref:" + _s(r.get("ref")) for r in by.get("name", []) + by.get("evidence", [])
              if r.get("ref") and not r.get("run_id")}
    with conn:
        for r in by.get("removed", []):
            rep["removed_runs"] += _remove(store, _s(r.get("kind")), _s(r.get("ref")))
        for run in again:
            if run and conn.execute("SELECT 1 FROM slice_run WHERE run_id=?", (run,)).fetchone():
                _remove(store, "run", run)
        runs = _snippets(store, by.get("snippet", []), by.get("name", []), by.get("evidence", []), at, rep)
        for e in by.get("entity", []):
            eid = _s(e.get("id"))
            if not eid:
                rep["dropped"] += 1
                continue
            conn.execute("INSERT INTO entity(id, type, name, client, status, origin, updated_at) VALUES (?,?,?,?,?,?,?)"
                         " ON CONFLICT(id) DO UPDATE SET type=excluded.type, name=excluded.name, client=excluded.client,"
                         " status=excluded.status, updated_at=excluded.updated_at",
                         (eid, _s(e.get("type")) or "topic", _s(e.get("name")) or eid, _s(e.get("client")),
                          e.get("status"), "llm", at))
            rep["entities"] += 1
        for e in by.get("entity", []):
            eid, tgt = _s(e.get("id")), e.get("merged_into")
            if eid and tgt and tgt != eid and conn.execute("SELECT 1 FROM entity WHERE id=?", (tgt,)).fetchone():
                conn.execute("UPDATE entity SET merged_into=?, merged_at=? WHERE id=?", (tgt, at, eid))
        _names(store, by.get("name", []), runs, at, rep)
        for c in by.get("claim", []):
            if not conn.execute("SELECT 1 FROM entity WHERE id=?", (_s(c.get("subject")),)).fetchone() or not c.get("nkey"):
                rep["dropped"] += 1
                continue
            said_by = c.get("said_by") if conn.execute("SELECT 1 FROM entity WHERE id=?", (_s(c.get("said_by")),)).fetchone() else None
            conn.execute("INSERT INTO claim(subject_id, predicate, value, modality, said_by, said_at, due, client_set, status,"
                         " origin, confidence, nkey) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(nkey) DO UPDATE SET"
                         " value=excluded.value, said_by=excluded.said_by, said_at=excluded.said_at, due=excluded.due,"
                         " client_set=excluded.client_set, status=excluded.status, confidence=excluded.confidence",
                         (_s(c.get("subject")), _s(c.get("predicate")) or "said", None if c.get("value") is None else str(c["value"]),
                          _s(c.get("modality")) or "statement", said_by, _s(c.get("said_at")) or at, c.get("due"),
                          _s(c.get("client_set")), _s(c.get("status")) or "accepted", "llm", c.get("confidence"), c["nkey"]))
            rep["claims"] += 1
        for g in by.get("edge", []):
            a, b = _s(g.get("src")), _s(g.get("dst"))
            if not conn.execute("SELECT 1 FROM entity WHERE id=?", (a,)).fetchone() or \
                    not conn.execute("SELECT 1 FROM entity WHERE id=?", (b,)).fetchone():
                rep["dropped"] += 1
                continue
            mod = _s(g.get("modality")) or "statement"
            first = _s(g.get("first_said_at")) or at
            conn.execute("INSERT INTO edge(src_id, rel, dst_id, modality, client_set, status, origin, confidence, first_said_at,"
                         " last_said_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(src_id, rel, dst_id, modality) DO UPDATE SET"
                         " client_set=excluded.client_set, status=excluded.status, confidence=excluded.confidence,"
                         " first_said_at=excluded.first_said_at, last_said_at=excluded.last_said_at",
                         (a, _s(g.get("rel")) or "mentions", b, mod, _s(g.get("client_set")), _s(g.get("status")) or "accepted",
                          "llm", g.get("confidence"), first, _s(g.get("last_said_at")) or first))
            rep["edges"] += 1
        _evidence(store, by.get("evidence", []), runs, rep)
        for m in by.get("merge", []):
            a, b, kind = _s(m.get("a")), _s(m.get("b")), _s(m.get("kind"))
            have = lambda x: conn.execute("SELECT 1 FROM entity WHERE id=?", (x,)).fetchone()    # noqa: E731
            if kind == "same" and a != b and have(a) and have(b):
                conn.execute("UPDATE entity SET merged_into=?, merged_at=? WHERE id=? AND merged_into IS NULL", (a, at, b))
            elif kind == "split" and have(b):
                conn.execute("UPDATE entity SET merged_into=NULL, merged_at=NULL WHERE id=? AND merged_into=?", (b, a))
            rep["merges"] += 1
        for o in by.get("override", []):
            row = (_s(o.get("target")), _s(o.get("target_key")), _s(o.get("field")),
                   None if o.get("value") is None else str(o["value"]), _s(o.get("at")) or at, _s(o.get("via")) or "server")
            if row[0] and row[1] and row[2] and not conn.execute(
                    "SELECT 1 FROM pm_override WHERE target=? AND target_key=? AND field=? AND value IS ? AND at=? AND via=?",
                    row).fetchone():
                conn.execute("INSERT INTO pm_override(target, target_key, field, value, at, via) VALUES (?,?,?,?,?,?)", row)
        _settle(store)
        for k in HEADER_META:
            if k in header:
                store.set_meta("slice_" + k, json.dumps(header[k]))
        if "client_list" in header:
            store.set_meta("label_universe", json.dumps(sorted(_s(x) for x in header.get("client_list") or [])))
        rep["runs"] = len(runs)
        rep["unknown"] = unknown
        # what the file could not take stays visible: a server whose field names differ gives an empty slice that says so
        seen = store.meta_json("slice_report", None) or {"dropped": 0, "unknown": 0}
        store.set_meta("slice_report", json.dumps({"dropped": seen["dropped"] + rep["dropped"],
                                                   "unknown": seen["unknown"] + unknown}))
    return rep


def _snippets(store, lines: List[dict], names: List[dict], evid: List[dict], at: str, rep: dict) -> Dict[str, int]:
    """Source, revision and snippet rows; {run_id: revision_id} of every run the slice names, carriers of `ref` rows
    included."""
    conn = store.conn
    runs: Dict[str, int] = {}
    ords: Dict[str, int] = {}

    def run_of(line: dict, run_id: str, ref: str, obj: str, title: str, kind: str, extractor: str, ch: str,
               vfrom: str, vto, rev, owner: str, call: str, origin: str) -> int:
        if run_id in runs:
            return runs[run_id]
        uri = "server:" + (obj or "ref:" + ref)
        src = conn.execute("SELECT id FROM source WHERE uri=?", (uri,)).fetchone()
        if src:
            sid = src[0]
        else:
            sid = conn.execute("INSERT INTO source(kind, uri, title, origin, call_key, state, first_seen) VALUES (?,?,?,?,?,?,?)",
                               (kind, uri, title or uri, origin, call or None, "active", at)).lastrowid
        rid = conn.execute("INSERT INTO revision(source_id, content_hash, chars, valid_from, valid_to, observed_at,"
                           " superseded_at, extract_state, extractor) VALUES (?,?,?,?,?,?,?,?,?)",
                           (sid, ch, 0, vfrom or at, vto, at, vto, "done", extractor or None)).lastrowid
        conn.execute("INSERT INTO slice_run(run_id, revision_id, source_id, owner_id, call_id, object_id, object_rev,"
                     " extractor_id, ref) VALUES (?,?,?,?,?,?,?,?,?)", (run_id, rid, sid, owner, call, obj, rev, extractor, ref))
        runs[run_id] = rid
        return rid

    def put(rid: int, run_id: str, ordn: int, text: str, locator, heading, speaker, said_at, client_set: str, marks) -> None:
        loc = locator if isinstance(locator, dict) else {}
        head = heading if heading is not None else loc.get("heading")
        sid = conn.execute("INSERT INTO snippet(revision_id, ord, text, locator, heading, speaker, said_at, client_set)"
                           " VALUES (?,?,?,?,?,?,?,?)", (rid, ordn, text, json.dumps(loc, ensure_ascii=False), head, speaker,
                                                         said_at, client_set)).lastrowid
        for m in marks or []:
            if isinstance(m, dict) and m.get("name") is not None:
                conn.execute("INSERT OR IGNORE INTO snippet_mark(snippet_id, kind, pos, name) VALUES (?,?,?,?)",
                             (sid, _s(m.get("kind")), int(m.get("pos") or 0), _s(m["name"])))
        if store.fts:
            conn.execute("INSERT INTO snippet_fts(rowid, text, heading) VALUES (?,?,?)", (sid, text, head or ""))
        conn.execute("UPDATE revision SET chars=chars+? WHERE id=?", (len(text), rid))
        rep["snippets"] += 1

    for s in lines:
        run_id, text = _s(s.get("run_id")), s.get("text")
        if not run_id or not isinstance(text, str) or s.get("ord") is None:
            rep["dropped"] += 1
            continue
        kind = _s(s.get("object_kind"))
        rid = run_of(s, run_id, "", _s(s.get("object_id")), _s(s.get("title")), kind if kind in CALL_OBJECT_KINDS else "file",
                     _s(s.get("extractor_id")), _s(s.get("content_hash")), _s(s.get("valid_from")) or _s(s.get("said_at")),
                     s.get("valid_to"), s.get("object_rev"), _s(s.get("owner_id")), _s(s.get("call_id")),
                     _s(s.get("origin_class")) or "primary")
        put(rid, run_id, int(s["ord"]), text, s.get("locator"), s.get("heading"), s.get("speaker"), s.get("said_at"),
            _s(s.get("client_set")), s.get("marks"))
    # carriers: register-derived rows have a ref and no snippet of a run
    for kind, rows, field in (("name", names, "name"), ("evidence", evid, "quote")):
        for r in rows:
            ref = _s(r.get("ref"))
            if not ref or r.get("run_id"):
                continue
            run_id = "ref:" + ref
            if run_id in runs:
                continue
            text = _s(r.get("text")) or _s(r.get(field)) or ref
            rid = run_of(r, run_id, ref, "", ref, "file", "", "", _s(r.get("said_at")), None, None, _s(r.get("owner_id")),
                         _s(r.get("call_id")), "primary")
            put(rid, run_id, 0, text, {}, None, None, r.get("said_at"), "", [])
    return runs


def _snippet_id(conn, run_id: str, ordn) -> Optional[int]:
    r = conn.execute("SELECT sn.id FROM snippet sn JOIN slice_run sr ON sr.revision_id=sn.revision_id"
                     " WHERE sr.run_id=? AND sn.ord=?", (run_id, int(ordn or 0))).fetchone()
    return r[0] if r else None


def _names(store, rows: List[dict], runs: Dict[str, int], at: str, rep: dict) -> None:
    conn = store.conn
    for n in rows:
        eid = _s(n.get("entity_id"))
        run_id = _s(n.get("run_id")) or ("ref:" + _s(n.get("ref")) if n.get("ref") else "")
        sid = _snippet_id(conn, run_id, n.get("ord")) if run_id else None
        an = _s(n.get("alias_norm")) or IF.fold(_s(n.get("name")))
        if not eid or not an or sid is None or not conn.execute("SELECT 1 FROM entity WHERE id=?", (eid,)).fetchone():
            rep["dropped"] += 1
            continue
        conn.execute("INSERT INTO alias(alias_norm, entity_id, lang, origin, status) VALUES (?,?,?,?,?)"
                     " ON CONFLICT(alias_norm, entity_id) DO UPDATE SET status=excluded.status",
                     (an, eid, _s(n.get("lang")), "llm", _s(n.get("status")) or "confirmed"))
        conn.execute("INSERT OR IGNORE INTO alias_seen(alias_norm, entity_id, snippet_id) VALUES (?,?,?)", (an, eid, sid))
        conn.execute("INSERT OR IGNORE INTO slice_name(entity_id, run_id, name, said_at) VALUES (?,?,?,?)",
                     (eid, run_id, _s(n.get("name")) or an, _s(n.get("said_at"))))
        rep["names"] += 1


def _evidence(store, rows: List[dict], runs: Dict[str, int], rep: dict) -> None:
    conn = store.conn
    for e in rows:
        target, key = _s(e.get("target")), _s(e.get("key"))
        run_id = _s(e.get("run_id")) or ("ref:" + _s(e.get("ref")) if e.get("ref") else "")
        sid = _snippet_id(conn, run_id, e.get("ord")) if run_id else None
        if target == "claim":
            t = conn.execute("SELECT id FROM claim WHERE nkey=?", (key,)).fetchone()
        elif target == "edge":
            parts = key.split("|")
            t = conn.execute("SELECT id FROM edge WHERE src_id=? AND rel=? AND dst_id=? AND modality=?", parts).fetchone() \
                if len(parts) == 4 else None
        else:
            t = None
        if t is None or sid is None or e.get("q_start") is None or e.get("q_end") is None:
            rep["dropped"] += 1
            continue
        by = e.get("said_by") if conn.execute("SELECT 1 FROM entity WHERE id=?", (_s(e.get("said_by")),)).fetchone() else None
        conn.execute("INSERT OR IGNORE INTO evidence(target, target_id, snippet_id, quote, q_start, q_end, said_by)"
                     " VALUES (?,?,?,?,?,?,?)", (target, t[0], sid, _s(e.get("quote"))[:300], int(e["q_start"]), int(e["q_end"]), by))
        if target == "claim":
            val = e["value"] if "value" in e else conn.execute("SELECT value FROM claim WHERE id=?", (t[0],)).fetchone()[0]
            conn.execute("INSERT OR REPLACE INTO slice_value(claim_id, run_id, value, said_at) VALUES (?,?,?,?)",
                         (t[0], run_id, None if val is None else str(val),
                          _s(conn.execute("SELECT said_at FROM snippet WHERE id=?", (sid,)).fetchone()[0])))
        rep["evidence"] += 1


# ---------------------------------------------------------------- removing

def remove(store: IF.EvidenceStore, kind: str, ref: str) -> dict:
    """Remove the rows of a call, object, run, owner or register ref from the file, in one transaction. A removal that
    names nothing held is a no-op (PB-56 7.2). `kind` is the short kind or the change-feed kind; any other is a
    SliceError."""
    if not removal_column(kind):
        raise SliceError("unknown removal kind")
    with store.conn:
        n = _remove(store, kind, ref)
        _settle(store)
    return {"removed_runs": n}


def apply_changes(store: IF.EvidenceStore, changes: Iterable[dict]) -> dict:
    """The removal feed (PB-56 7.4): {"kind": "call_private" | "call_hidden" | "call_deleted" | "object_revoked" |
    "member_left" | "run_superseded" | "run_deleted" | "register_retired", "ref": id}; the short kinds (run, call,
    object, owner, ref) are taken too. Return changes and the other known kinds (NON_REMOVAL_KINDS) are not removals and
    are counted as `skipped` (they arrive as a delta or a full slice, PB-56 7.3). A kind the file does not know, or a
    removal with no ref, is counted as `unknown`, kept in info()["report"], and never stops the other removals."""
    rep = {"removed_runs": 0, "skipped": 0, "unknown": 0}
    with store.conn:
        for c in changes:
            c = c if isinstance(c, dict) else {}
            kind, ref = _s(c.get("kind")), _s(c.get("ref"))
            if kind in NON_REMOVAL_KINDS:
                rep["skipped"] += 1
            elif not removal_column(kind) or not ref:
                rep["unknown"] += 1
            else:
                rep["removed_runs"] += _remove(store, kind, ref)
        _settle(store)
        if rep["unknown"]:
            seen = store.meta_json("slice_report", None) or {}
            store.set_meta("slice_report", json.dumps({"dropped": seen.get("dropped", 0),
                                                       "unknown": seen.get("unknown", 0) + rep["unknown"]}))
    return rep


def _remove(store, kind: str, ref: str) -> int:
    col = removal_column(kind)
    if not col or not ref:
        return 0
    conn = store.conn
    rows = conn.execute("SELECT run_id, revision_id, source_id FROM slice_run WHERE {}=?".format(col), (ref,)).fetchall()
    runs = [r[0] for r in rows]
    marks = ",".join("?" * len(runs))
    claims = [r[0] for r in conn.execute("SELECT DISTINCT claim_id FROM slice_value WHERE run_id IN ({})".format(marks), runs)] \
        if runs else []
    ents = [r[0] for r in conn.execute("SELECT DISTINCT entity_id FROM slice_name WHERE run_id IN ({})".format(marks), runs)] \
        if runs else []
    for run_id, rev_id, src_id in rows:
        if store.fts:
            for sn in conn.execute("SELECT id, text, heading FROM snippet WHERE revision_id=?", (rev_id,)).fetchall():
                conn.execute("INSERT INTO snippet_fts(snippet_fts, rowid, text, heading) VALUES ('delete',?,?,?)",
                             (sn[0], sn[1], sn[2] or ""))
        conn.execute("DELETE FROM slice_value WHERE run_id=?", (run_id,))
        conn.execute("DELETE FROM slice_name WHERE run_id=?", (run_id,))
        conn.execute("DELETE FROM revision WHERE id=?", (rev_id,))      # snippet, mark, evidence, alias_seen cascade
        conn.execute("DELETE FROM slice_run WHERE run_id=?", (run_id,))
        if not conn.execute("SELECT 1 FROM revision WHERE source_id=?", (src_id,)).fetchone():
            conn.execute("DELETE FROM source WHERE id=?", (src_id,))
    # only what a removed run fed is recomputed from the rows left (value and date of a claim, name of an entity); every
    # other cache column keeps the viewer-computed value of its line
    for cid in claims:
        if conn.execute("SELECT 1 FROM evidence WHERE target='claim' AND target_id=?", (cid,)).fetchone():
            conn.execute("UPDATE claim SET said_at=coalesce((SELECT min(sn.said_at) FROM evidence ev JOIN snippet sn ON"
                         " sn.id=ev.snippet_id WHERE ev.target='claim' AND ev.target_id=claim.id AND sn.said_at IS NOT NULL),"
                         " said_at), value=coalesce((SELECT v.value FROM slice_value v WHERE v.claim_id=claim.id ORDER BY"
                         " v.said_at DESC, v.run_id LIMIT 1), value) WHERE id=?", (cid,))
    for eid in ents:
        conn.execute("UPDATE entity SET name=coalesce((SELECT n.name FROM slice_name n WHERE n.entity_id=entity.id ORDER BY"
                     " n.said_at DESC, n.name LIMIT 1), id) WHERE id=?", (eid,))
    return len(rows)


def _settle(store) -> None:
    """After any change: rows that lost their evidence go (and the entities nothing refers to), so a removed owner's text
    stays nowhere in the file."""
    c = store.conn
    c.execute("DELETE FROM alias WHERE origin='llm' AND NOT EXISTS (SELECT 1 FROM alias_seen a WHERE a.alias_norm=alias.alias_norm"
              " AND a.entity_id=alias.entity_id)")
    c.execute("DELETE FROM claim WHERE NOT EXISTS (SELECT 1 FROM evidence ev WHERE ev.target='claim' AND ev.target_id=claim.id)")
    c.execute("DELETE FROM slice_value WHERE claim_id NOT IN (SELECT id FROM claim)")
    c.execute("DELETE FROM edge WHERE NOT EXISTS (SELECT 1 FROM evidence ev WHERE ev.target='edge' AND ev.target_id=edge.id)")
    c.execute("UPDATE entity SET merged_into=NULL, merged_at=NULL WHERE merged_into IS NOT NULL AND merged_into NOT IN"
              " (SELECT id FROM entity)")
    unused = ("SELECT id FROM entity en WHERE NOT EXISTS (SELECT 1 FROM claim WHERE subject_id=en.id OR said_by=en.id)"
              " AND NOT EXISTS (SELECT 1 FROM edge WHERE src_id=en.id OR dst_id=en.id)"
              " AND NOT EXISTS (SELECT 1 FROM alias WHERE entity_id=en.id)"
              " AND NOT EXISTS (SELECT 1 FROM evidence WHERE said_by=en.id)"
              " AND NOT EXISTS (SELECT 1 FROM entity o WHERE o.merged_into=en.id)")
    while True:
        gone = [r[0] for r in c.execute(unused).fetchall()]
        if not gone:
            break
        c.executemany("DELETE FROM entity WHERE id=?", [(g,) for g in gone])
    c.execute("DELETE FROM slice_name WHERE entity_id NOT IN (SELECT id FROM entity)")
