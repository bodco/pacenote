"""PB-52 G2 (S1): the evidence store CLI, JSON on stdout, one interface for the app and the skill (spec section 11.6).

    python -m livetips_m0.evidence <command> --project-uid <uid> [--store <file>] --root <project folder> ...

    status    the store's counts, the applied request ids (--request-id asks about one)
    ingest    deterministic pass: --hidden-calls, --revoked, --web-dirs, --tracker, --valid-from (tests and the bench
              only), --quiet-seconds, --no-embed
    pass      ingest, then LLM extraction of the pending revisions on the evidence route (S3): --route, --model,
              --settings-json (ceilings, poll_s, local_overflow: go on with the model on this Mac at a ceiling,
              off by default), --no-extract (the switch "Use AI to read sources" off)
    estimate  the pending segments and the cost of extracting them on --route, typical to cap
    exclude   the state-only pass: --hidden-calls and/or --revoked (full current lists), --request-id
    forget    PB-6: --calls (the app's deleted calls, the list only grows), --request-id: every source of those calls
              goes `forgotten` and their text is purged at once (queued like exclude while a pass holds the lock)
    override  one pm_override row: --target --key --field --value --at --via, --request-id (any field is stored;
              in S1 search applies only reject and supersede)
    search    --query, --as-of, --exclude, --mode, --k, scope from --scope-json or --title/--companies (decide)
    card      --entity
    topics    S4: detect topics and summarise the pending and stale ones now (no extraction), on --route with the
              pass's settings, ceilings and call pause: "Topic summaries: only when asked" (lazy) runs this
    global    S4: ask_global --query: topics found by topic_fts and aliases, their passing summary sentences and the
              dated timeline of their members (--as-of, --exclude, scope as search; never --mode live)
    meeting   PB-158: --request-json: before a preparation, the AI reads the few documents closest to the meeting,
              once (cached), under the fixed daily allowance; never a transcript or notes
    related   PB-53 G3: --preview --request-json (the block a build would select), --stem (the snapshot), --review
              <stem> (G3 S4: prints the snapshot's items and records useful, not useful or wrong per item as counts
              in g3-measure/<uid>.jsonl; --answers u,n,c,f,o,s instead of asking)
    measure   PB-53 G3 S4: --report, the summary of the count-only measure log (spec 12.5 step 4)
    rebuild   derived tables again from the files; pm_override rows and source states are kept
    vacuum    purge revoked and forgotten sources and superseded snippets nobody cites, then facts left without
              evidence
    delete    the store file, its WAL, lock, log, snapshots and ledgers
    reap      PB-382: end the passes of this data folder (--config) whose app is gone (evidence/orphans.py); the app
              runs it at launch, a pass runs it when worker.lock is taken
    export-batch  PB-122 graph-T10 (PB-56 section 9): the local store as batches for the server graph. --object-map
              (the app's source uri -> object, roster, id map), --out <dir> (batch files and manifest.json),
              --dry-run (counts, excluded, unmapped and predicted rejects, writes nothing), --responses <answers by
              ingest_id> (verify against the manifest, queue every rejected revision for re-extraction, print the rejects
              list and whether the local store may go). It never sends and never deletes the store (evidence/upload.py)

Refuses without --project-uid or --store (never derives a key from a path) and when the flag evidence_store is off.
`exclude` and `override` wait at most 2 seconds for the project lock; while a pass holds it they append the request
to the state-request log, which every writer applies first and every reader treats as denied while pending.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import time
import uuid
from pathlib import Path

from .. import client_scope as CS
from . import enabled
from . import ingest as IG
from . import search as SE
from . import store as S


def _settle_s() -> float:
    """PB-273: rules/index.yaml > gentle > pass > settle_s (a call file still being written waits for the next pass)."""
    from .. import gentle as GT
    try:
        return float(GT.load()["pass"].get("settle_s") or 0)
    except (TypeError, ValueError):
        return 0.0


def _list(values) -> list:
    out = []
    for v in values or []:
        v = v.strip()
        if v.startswith("["):
            try:
                out += [str(x) for x in json.loads(v)]
                continue
            except ValueError:
                pass
        if v.startswith("@") and os.path.exists(v[1:]):
            out += _list([Path(v[1:]).read_text(encoding="utf-8")])
            continue
        out += [x.strip() for x in v.replace("\n", ",").split(",") if x.strip()]
    return out


def _store(a, create: bool = True, readonly: bool = False) -> S.Store:
    if not a.project_uid and not a.store:
        raise S.Refused("--project-uid or --store is required")
    path = a.store or S.store_path(a.project_uid)
    if not create and not Path(path).exists():
        raise S.Refused("no store yet")
    st = S.Store.open(path=path, uid=a.project_uid or "", root=a.root or "", slug=a.slug or "", readonly=readonly)
    _OPENED.append(st)
    return st


# W3: the stores a command opened, closed when it returns (an in-process caller, such as the G0 bench or a test, then
# leaves no database file open: Windows cannot move or delete an open file)
_OPENED: list = []


def _scope(a, root: str):
    if a.scope_json:
        sc = json.loads(Path(a.scope_json[1:]).read_text(encoding="utf-8") if a.scope_json.startswith("@") else a.scope_json)
        return sc or None
    if a.title or a.companies:
        return CS.decide(root, a.title or "", _list(a.companies))
    return None


def cmd_status(a) -> dict:
    st = _store(a, create=False, readonly=True)
    c = lambda sql: st.one(sql)[0]
    out = {"ok": True, "uid": st.meta("evidence_uid"), "schema": st.meta("schema_version"), "fts5": st.fts,
           "sources": {r[0]: r[1] for r in st.q("SELECT state, count(*) FROM source GROUP BY state")},
           "revisions": c("SELECT count(*) FROM revision"), "snippets": c("SELECT count(*) FROM snippet"),
           "entities": c("SELECT count(*) FROM entity"), "claims": c("SELECT count(*) FROM claim"),
           "edges": c("SELECT count(*) FROM edge"), "pending_extraction": c("SELECT count(*) FROM revision WHERE"
                                                                             " extract_state='pending'"),
           "label_universe": st.meta_json("label_universe", []), "last_pass": st.meta("last_pass"),
           # S3: segments a model answer could not fill (invalid twice, or one snippet still cut at the output cap)
           "segments_invalid": c("SELECT count(DISTINCT seg_hash) FROM run_item WHERE status='invalid'"),
           "segments_truncated": c("SELECT count(DISTINCT seg_hash) FROM run_item WHERE error LIKE 'truncated%'"),
           "last_extract": dict(st.one("SELECT id, status, route, model, usd, pct_before, pct_after, seconds, error, ended_at FROM run"
                                       " WHERE kind='extract' ORDER BY id DESC LIMIT 1") or {}),
           "applied_requests": sorted(st.applied_ids()), "pending_requests": [r["request_id"] for r in st.pending_requests()],
           # PB-6: the deleted calls this store forgot; the app sends the forget again for a ledger key not listed here
           "forgotten_calls": sorted(st.meta_json("forgotten_calls", []) or [])}
    if a.request_id:
        out["request"] = {"id": a.request_id, "applied": a.request_id in st.applied_ids()}
    if not st.fts:
        out["note"] = "FTS5 missing: search falls back to a word scan"
    out["topics"] = {r[0]: r[1] for r in st.q("SELECT state, count(*) FROM topic GROUP BY state")}    # S4
    from .related import coverage
    out["coverage"] = coverage(st)      # PB-53 G3 (8): current revisions of active sources, done or not needed
    from . import worker as W
    out["today"] = W.day_use()          # PB-158: today's AI use of project memory, every project and AI together
    if a.sizes:
        out["sizes"] = sizes(st)
    return out


def sizes(st: S.Store, top: int = 10) -> dict:
    """PB-165: what fills a store (`status --sizes`; it reads every snippet, so the app never asks for it). Bytes of the
    file and its write-ahead log, free pages, and per source kind the sources, revisions (superseded ones are kept as
    history), snippets with their text and vector bytes; the sources with the most revisions; the extraction cache."""
    c = lambda sql: st.one(sql)[0] or 0
    wal = Path(str(st.path) + "-wal")
    page = c("PRAGMA page_size")
    out = {"file_bytes": st.path.stat().st_size if st.path.exists() else 0,
           "wal_bytes": wal.stat().st_size if wal.exists() else 0,
           "free_bytes": c("PRAGMA freelist_count") * page, "kinds": {}}
    for r in st.q("SELECT kind, count(*) FROM source GROUP BY kind"):
        out["kinds"][r[0]] = {"sources": r[1], "revisions": 0, "superseded": 0, "snippets": 0, "superseded_snippets": 0,
                              "text_bytes": 0, "vec_bytes": 0}
    for r in st.q("SELECT s.kind, count(*), sum(r.superseded_at IS NOT NULL) FROM revision r JOIN source s ON s.id=r.source_id"
                  " GROUP BY s.kind"):
        out["kinds"].setdefault(r[0], {}).update(revisions=r[1], superseded=r[2] or 0)
    for r in st.q("SELECT s.kind, count(*), sum(r.superseded_at IS NOT NULL), sum(length(CAST(sn.text AS BLOB))),"
                  " sum(coalesce(length(sn.vec), 0)) FROM snippet sn JOIN revision r ON r.id=sn.revision_id"
                  " JOIN source s ON s.id=r.source_id GROUP BY s.kind"):
        out["kinds"].setdefault(r[0], {}).update(snippets=r[1], superseded_snippets=r[2] or 0, text_bytes=r[3] or 0,
                                                 vec_bytes=r[4] or 0)
    out["top_sources"] = [{"uri": r[0], "kind": r[1], "revisions": r[2], "snippets": r[3]} for r in st.q(
        "SELECT s.uri, s.kind, count(DISTINCT r.id) AS n, count(sn.id) FROM source s JOIN revision r ON r.source_id=s.id"
        " LEFT JOIN snippet sn ON sn.revision_id=r.id GROUP BY s.id ORDER BY n DESC, count(sn.id) DESC LIMIT ?", (top,))]
    out["segment_cache"] = {"rows": c("SELECT count(*) FROM segment_cache"),
                            "bytes": c("SELECT sum(length(CAST(output AS BLOB))) FROM segment_cache")}
    out["evidence_rows"] = c("SELECT count(*) FROM evidence")
    out["run_items"] = c("SELECT count(*) FROM run_item")
    # Every table and index (the full-text shadow tables included): bytes from dbstat when SQLite has it, rows always.
    names = [r[0] for r in st.q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    try:
        used = {r[0]: r[1] for r in st.q("SELECT name, sum(pgsize) FROM dbstat GROUP BY name")}
    except Exception:  # noqa: BLE001  (SQLite built without dbstat)
        used = {}
    tables = {}
    for n in names:
        try:
            rows = c('SELECT count(*) FROM "{}"'.format(n.replace('"', '""')))
        except Exception:  # noqa: BLE001  (a virtual table the build cannot read)
            rows = None
        tables[n] = {"rows": rows, "bytes": used.get(n)}
    for n, b in used.items():
        tables.setdefault(n, {"rows": None, "bytes": b})                  # indexes: bytes only
    out["tables"] = dict(sorted(tables.items(), key=lambda kv: -(kv[1]["bytes"] or 0)))
    return out


def _reap(a) -> dict:
    """PB-382: passes of this data folder whose app is gone are ended (a test replaces this)."""
    from . import orphans as ORPH
    from .. import gentle as GT
    try:
        return ORPH.reap(config=a.config or "", log=GT._stderr_line)
    except Exception as e:  # noqa: BLE001  the sweep never fails the command that asked for it
        return {"ok": False, "ended": 0, "error": type(e).__name__}


def cmd_reap(a) -> dict:
    """PB-382: the app runs this at launch; one result line, the app writes one app.log line when something ended."""
    return dict(_reap(a), ok=True)


def _cut(e: BaseException, lim) -> bool:
    """An interrupt the pass's own watcher caused (a hold, the wall time, the app gone), not a broken store."""
    return isinstance(e, sqlite3.OperationalError) and bool(lim.cut) and "interrupt" in str(e).lower()


def _watch(lim, st: S.Store) -> None:
    """PB-382: every statement of this pass on the store's connection ends at a hold, the wall time or when the app
    that started the pass is gone (the request child of an extraction with it)."""
    from . import worker as W
    lim.attach(st.conn)
    st.progress_restore = lim.restore
    lim.on_gone.append(W.cancel_requests)
    lim.watch()


def cmd_ingest(a) -> dict:
    st = _store(a)
    wl = st.worker_lock(0.0)
    reaped = None
    if not wl:
        reaped = _reap(a)                       # PB-382: a pass an earlier app run left behind holds the lock
        if reaped.get("ended"):
            wl = st.worker_lock(5.0)
    if not wl:
        out = {"ok": False, "status": "busy", "why": "another pass is running"}
        if reaped and reaped.get("ended"):
            out["reaped"] = reaped["ended"]
        return out
    with S.held(wl):
        pl = st.project_lock(2.0)
        if not pl and not reaped:
            reaped = _reap(a)                   # PB-382: an orphan may hold only the project lock (topics, meeting)
            if reaped.get("ended"):
                pl = st.project_lock(5.0)
        if not pl:
            out = {"ok": False, "status": "busy", "why": "the project is locked"}
            if reaped and reaped.get("ended"):
                out["reaped"] = reaped["ended"]
            return out
        with S.held(pl):
            run = st.conn.execute("INSERT INTO run(kind, started_at, status) VALUES ('ingest', ?, 'running')",
                                  (S.now_utc(),)).lastrowid
            st.conn.commit()
            st.conn.execute("UPDATE run SET status='failed', error='killed' WHERE status='running' AND id<>?", (run,))
            st.conn.commit()
            lim = _limits()         # PB-347: the hold, the wall time and the CPU budget, the evidence.log lines
            _watch(lim, st)
            lim.start()
            rep: dict = {}
            ext = None
            try:
                try:
                    rep = IG.ingest(st, a.root, hidden_calls=_list(a.hidden_calls) if a.hidden_calls is not None else None,
                                    revoked=_list(a.revoked) if a.revoked is not None else None,
                                    web_dirs=_list(a.web_dirs), valid_from=S.utc(a.valid_from) if a.valid_from else None,
                                    embedder=None if a.no_embed else IG.LoopbackEmbedder.gentle(limits=lim),
                                    tracker_path=a.tracker, quiet_s=float(a.quiet_seconds), slug=a.slug or "",
                                    progress=_progress if a.progress else None, settle_s=_settle_s(), limits=lim)
                except Exception as e:
                    if not _cut(e, lim):
                        lim.detach()
                        st.progress_restore = None
                        lim.end("failed", error=type(e).__name__)
                        raise
                    raise
                rep["compact"] = compact_pass(st, lim, rep)     # PB-359: once nothing is over the limit and most is free
                if lim.reason:
                    pass                        # held or out of budget: no extraction and no topics in this pass
                elif a.cmd == "pass" and not a.no_extract:
                    from . import worker as W
                    s = dict(W.app_settings(), **_settings(a))
                    with st.conn:               # PB-158: readiness in a build (no app env) knows the app's mode
                        st.set_meta("ai_mode", s.get("mode") or "always")
                    # "Use AI to read sources" off in the app (LT_EVIDENCE_LIMITS extract: false): like --no-extract, no
                    # run row and no request; an unreadable setting still runs the worker, which ends the pass failed
                    # PB-158: the app's default (mode on_demand) sends nothing in the background: memory is the vectors
                    # and the links ingest just wrote; documents are read before a preparation (`meeting`)
                    if (s.get("extract") is not False or s.get("limits_error")) and s.get("mode") != "on_demand":
                        lim.sql_hold = False    # the extraction waits a hold out between its requests (PB-166)
                        try:
                            ext = W.extract_pass(st, a.root, _settings(a))
                        finally:
                            lim.sql_hold = True
                    elif s.get("mode") == "on_demand":
                        from . import topics as T
                        lim.progress("topics", 0, 1)
                        try:                        # free and deterministic; summaries are not written in this mode
                            with lim.sql_guard(st.conn):
                                T.detect(st, stop=lim.held)
                        except (T.Stopped, sqlite3.OperationalError) as e:
                            if _cut(e, lim):
                                raise
                            if not lim.held():      # an interrupt is a hold; any other SQLite error stays an error
                                raise
                            lim.reason = "hold"
                if IG._reconcile(st):               # PB-53 G3 (7.2): no log line is dropped before the snapshots
                    st.compact_log()                # under both locks (section 13.1)
            except sqlite3.OperationalError as e:
                if not _cut(e, lim):
                    lim.detach()
                    st.progress_restore = None
                    raise
                # PB-382: a statement ended by the watcher: what was committed stays, the rest was rolled back
                lim.reason = lim.reason or lim.cut
                if st.conn.in_transaction:
                    st.conn.rollback()
            except BaseException:
                lim.detach()
                st.progress_restore = None
                raise
    integ = {"ok": True, "ran": False}
    if not lim.reason:                          # PB-347: a held or spent pass leaves the check to the next one
        lim.progress("integrity", 0, 1)
        integ = integrity_pass(st, lim)
        if integ.get("held"):
            lim.reason = "hold"
    lim.detach()                                # the end writes below are never cut
    st.progress_restore = None
    if lim.cut and not lim.reason:
        lim.reason = lim.cut
    if lim.parent_gone:
        lim.reason = "parent"
    status = {"hold": "held", "budget": "budget", "parent": "orphan"}.get(lim.reason, "done")
    _end_run(st, run, status)                   # PB-347: done only after the topics and the integrity check
    st.checkpoint()
    lim.end(status, files=rep.get("new_revisions", 0), vectors=rep.get("embed_requests", 0), cut=rep.get("cut", 0),
            shortened=(rep.get("heal") or {}).get("files", 0))
    out = {"ok": True, "status": status, "report": rep, "integrity": integ}
    if reaped and reaped.get("ended"):
        out["reaped"] = reaped["ended"]
    if ext is not None:
        out.update(extract=ext, status=ext["status"] if status == "done" else status)
    return out


def compact_pass(st: S.Store, lim, rep: dict) -> dict:
    """PB-359: the store compacted (Store.compact) after a pass that was not held, shortened every
    over-limit file (nothing left) and merged the full-text index after it, and runs while no call is on (the hold file and call-active.json)."""
    from . import worker as W
    heal = rep.get("heal") or {}
    # a budget stop is no reason to wait (the vectors still missing can end every pass on budget for weeks): the
    # copy is bounded by compact_max_live_bytes; a hold or a call is
    if lim.reason == "hold" or heal.get("left") != 0 or heal.get("fts") == "waits" or lim.held() or W.call_active():
        return {"ran": False, "why": "waits"}
    seen = [0.0, False]

    def held() -> bool:                     # call-active.json at most twice a second (asked every 5000 SQLite steps)
        now = time.monotonic()
        if now - seen[0] >= 0.5:
            seen[:] = [now, W.call_active()]
        return bool(getattr(lim, "cut", "")) or lim.held() or seen[1]
    try:
        return st.compact(IG.source_rules(), held=held, log=lim.log)
    except sqlite3.Error as e:              # a busy or refusing store: the next pass tries again
        return {"ran": False, "why": type(e).__name__}


def _limits():
    """PB-347: the limits of a pass (gentle.pass_limits; a test replaces this)."""
    from .. import gentle as GT
    return GT.pass_limits()


def _end_run(st: S.Store, run: int, status: str) -> None:
    """The ingest run row's end: a short write after the locks are gone (the integrity check runs without them)."""
    try:
        with st.conn:
            st.conn.execute("UPDATE run SET status=?, ended_at=? WHERE id=?", (status, S.now_utc(), run))
    except sqlite3.OperationalError:
        pass                                    # a busy store: the next pass marks a row left running as failed


def integrity_pass(st: S.Store, limits=None) -> dict:
    """PB-289: the store's integrity check moved here from the preparation path (a whole-file read, about 120 s on an
    11 GB store). After both locks are released: a plain read in WAL, so neither the 2 s waiters on the project lock
    nor the read before a preparation (`meeting`, which skips its read while the worker lock is held) wait for it.
    The project lock is taken for the short meta write alone. Runs when the record is missing, failed or older than
    a day; two passes checking at once only repeat a read. limits (PB-347): a hold interrupts the check within about a
    second (nothing is recorded, the next pass checks again)."""
    from . import related as REL
    try:
        if not REL.integrity_due(st):
            return {"ok": True, "ran": False}
        if limits is not None:
            try:
                with limits.sql_guard(st.conn):
                    rec = REL.check_integrity(st)
            except sqlite3.OperationalError:
                if limits.held():
                    return {"ok": True, "ran": False, "held": True}
                raise
        else:
            rec = REL.check_integrity(st)
        pl = st.project_lock(2.0)
        if pl:
            with S.held(pl):
                REL.write_integrity(st, rec)
        return {"ok": rec["ok"], "ms": rec["ms"], "ran": True}
    except Exception as e:  # noqa: BLE001  a store that refuses the write: the pass result stays, the next pass retries
        return {"ok": False, "ran": False, "error": type(e).__name__}


def _progress(done: int, total: int) -> None:
    """PB-158 (--progress): a JSON line at most once per whole percent while a pass ingests; the result stays the
    last line."""
    global _progress_closed
    if _progress_closed:
        return
    try:
        print(json.dumps({"progress": round(done / total, 3) if total else 1.0}), flush=True)
    except (BrokenPipeError, ConnectionResetError, ValueError, OSError):
        # PB-350: the app closed the channel; the pass goes on and only stops printing progress. Python's exit flush
        # of the dead stdout would raise again, so point stdout at devnull.
        _progress_closed = True
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass


_progress_closed = False


def cmd_meeting(a) -> dict:
    """PB-158: before a preparation, the AI reads the few documents closest to its meeting (rules/evidence.yaml
    meeting_read), once: a read document is done and its parts cached, so the next preparation sends nothing for it.
    Never a transcript or notes. Busy locks, no AI chosen, AI reading off or the daily allowance used: nothing is
    sent and the preparation goes on with the memory as it is."""
    from . import related as REL
    from . import worker as W
    if not a.request_json:
        return {"ok": False, "error": "meeting needs --request-json"}
    raw_req = Path(a.request_json[1:]).read_text(encoding="utf-8") if a.request_json.startswith("@") else a.request_json
    req = CS.with_scope(json.loads(raw_req))
    inp = REL.build_inputs(req, [], None)
    m = inp["meeting"]
    names = [str(p.get("name") if isinstance(p, dict) else p or "") for p in m.get("theirs") or []]
    query = " ".join([m.get("title") or ""] + list(m.get("agenda") or []) + [inp["user_note"] or ""] + names).strip()
    s = dict(W.app_settings(), **_settings(a))
    if s.get("extract") is False:
        return {"ok": True, "status": "off", "documents": 0, "today": W.day_use()}
    st = _store(a, create=False)
    wl = st.worker_lock(0.0)
    if not wl:
        return {"ok": True, "status": "busy", "documents": 0, "today": W.day_use()}
    with S.held(wl):
        pl = st.project_lock(2.0)
        if not pl:
            return {"ok": True, "status": "busy", "documents": 0, "today": W.day_use()}
        with S.held(pl):
            IG.apply_pending(st)
            qvec = REL.query_vector(query) if query else None
            revs = W.meeting_docs(st, query, scope=inp["scope"], query_vec=qvec)
            out = {"ok": True, "status": "done", "documents": len(revs), "vectors": qvec is not None}
            if revs:
                run = W.meeting_pass(st, a.root or st.meta("root_hint") or "", revs, _settings(a))
                out.update(status=run["status"], read=run.get("segments_done", 0), requests=run.get("requests", 0))
    out["today"] = W.day_use()
    return out


def _settings(a) -> dict:
    s = {}
    if a.settings_json:
        raw = Path(a.settings_json[1:]).read_text(encoding="utf-8") if a.settings_json.startswith("@") else a.settings_json
        s = json.loads(raw)
    if a.route:
        s["route"] = a.route
    if a.model:
        s["model"] = a.model
    return s


def cmd_estimate(a) -> dict:
    from . import worker as W
    st = _store(a, create=False, readonly=True)
    s = _settings(a)
    return dict(W.estimate(st, a.root or st.meta("root_hint"), s.get("route") or "api", settings=s), ok=True)


def _state_request(a, kind: str, payload: dict) -> dict:
    st = _store(a)
    rid = a.request_id or str(uuid.uuid4())
    pl = st.project_lock(2.0)
    if not pl:
        st.append_request(kind, payload, rid)
        return {"ok": True, "status": "queued", "request_id": rid}
    with S.held(pl):
        IG.apply_pending(st)
        if kind == "override" and a.root:
            IG.ingest_sidecars(st, a.root)
        applied = IG.apply_request(st, {"request_id": rid, "kind": kind, "payload": payload, "at": S.now_utc()})
        if applied and not IG._reconcile(st):
            # PB-53 G3 (13): the snapshots did not follow; the line in the log keeps the loader dropping it until the
            # next writer reconciles (its request id is applied already, so that writer only reconciles and compacts)
            st.append_request(kind, payload, rid)
    return {"ok": True, "status": "applied" if applied else "already applied", "request_id": rid}


def cmd_exclude(a) -> dict:
    out = []
    if a.hidden_calls is not None:
        out.append(_state_request(a, "hidden_calls", {"hidden_calls": _list(a.hidden_calls)}))
    if a.revoked is not None:
        if out:
            a.request_id = (a.request_id or "") and a.request_id + "-revoked"
        out.append(_state_request(a, "revoked", {"revoked": _list(a.revoked)}))
    if not out:
        return {"ok": False, "error": "exclude needs --hidden-calls and/or --revoked"}
    return out[0] if len(out) == 1 else {"ok": True, "requests": out}


def cmd_forget(a) -> dict:
    """PB-6: a call deleted with its files leaves project memory (spec 4.4 Pacenote)."""
    if a.calls is None:
        return {"ok": False, "error": "forget needs --calls"}
    return _state_request(a, "forgotten_calls", {"calls": _list(a.calls)})


def cmd_override(a) -> dict:
    if not (a.key and a.field):
        return {"ok": False, "error": "override needs --key and --field"}
    payload = {"target": a.target or "entity", "key": a.key, "field": a.field, "value": a.value,
               "at": S.utc(a.at) if a.at else S.now_utc(), "via": a.via or "app"}
    return _state_request(a, "override", payload)


def cmd_search(a) -> dict:
    st = _store(a, create=False, readonly=a.mode == "live")
    root = a.root or st.meta("root_hint")
    res = SE.search(st, a.query or "", scope=_scope(a, root), as_of=a.as_of, exclude=_list(a.exclude), mode=a.mode,
                    budget=SE.Budget(k=a.k, ms=150 if a.mode == "live" else 1000),
                    include_suggestions=a.include_suggestions)
    res.pop("candidates", None)
    return dict(res, ok=True)


def cmd_topics(a) -> dict:
    """S4: detect and summarise now under both locks (one pass at a time across projects, section 13.1)."""
    from . import worker as W
    st = _store(a, create=False)
    wl = st.worker_lock(0.0)
    if not wl:
        return {"ok": False, "status": "busy", "why": "another pass is running"}
    with S.held(wl):
        pl = st.project_lock(2.0)
        if not pl:
            return {"ok": False, "status": "busy", "why": "the project is locked"}
        with S.held(pl):
            IG.apply_pending(st)
            run = W.topics_pass(st, a.root or st.meta("root_hint"), _settings(a))
            if IG._reconcile(st):
                st.compact_log()
    return {"ok": True, "status": run["status"], "run": run}


def cmd_global(a) -> dict:
    if a.mode == "live":
        return {"ok": False, "error": "ask_global is not for the live path"}
    st = _store(a, create=False)
    root = a.root or st.meta("root_hint")
    res = SE.ask_global(st, a.query or "", scope=_scope(a, root), as_of=a.as_of, exclude=_list(a.exclude), mode=a.mode,
                        include_suggestions=a.include_suggestions)
    return dict(res, ok=True)


def cmd_card(a) -> dict:
    st = _store(a, create=False)
    root = a.root or st.meta("root_hint")
    card = SE.entity_card(st, a.entity or "", scope=_scope(a, root), as_of=a.as_of, exclude=_list(a.exclude))
    return {"ok": card is not None, "card": card}


DERIVED = ("evidence", "alias_seen", "alias", "claim", "edge", "entity_mark", "entity_rev", "entity_source", "entity", "snippet_mark",
           "snippet", "revision", "topic_cite", "topic_sentence", "topic_member", "topic_source", "topic", "run_item")


def rebuild(st: S.Store, root: str, **kw) -> dict:
    """Derived tables again from the files (free, spec section 13.4). pm_override rows the PM wrote (not via the
    register), state_request rows and the source rows stay, so a hidden or revoked source keeps its state for the
    whole rebuild and is never searchable or embedded in between."""
    with st.conn:
        for t in DERIVED:
            st.conn.execute("DELETE FROM {}".format(t))
        st.conn.execute("DELETE FROM pm_override WHERE via='register'")
        if st.fts:
            st.conn.execute("INSERT INTO snippet_fts(snippet_fts) VALUES ('rebuild')")
            st.conn.execute("INSERT INTO topic_fts(topic_fts) VALUES ('rebuild')")
        st.set_meta("label_universe", "[]")
    return IG.ingest(st, root, **kw)


def vacuum(st: S.Store) -> dict:
    """Purge revoked sources and superseded snippets nobody cites, then, in the same transaction, every claim and
    edge left with no evidence and every llm alias with no alias_seen row (spec sections 6 and 13.4). A claim or edge
    a revoked source quotes goes first, with all its evidence, even when another file quotes it too (spec 13.4).
    PB-6: forgotten sources (deleted calls) are purged first (IG.purge_forgotten); the final VACUUM drops the freed
    pages, so their text is not left in the file."""
    forgot = IG.purge_forgotten(st)
    with st.conn:
        c = st.conn
        c.execute("DROP TABLE IF EXISTS _gone")
        c.execute("CREATE TEMP TABLE _gone AS SELECT DISTINCT ev.target, ev.target_id FROM evidence ev"
                  " JOIN snippet sn ON sn.id=ev.snippet_id JOIN revision r ON r.id=sn.revision_id"
                  " JOIN source s ON s.id=r.source_id WHERE s.state='revoked'")
        n_cl = c.execute("DELETE FROM claim WHERE id IN (SELECT target_id FROM _gone WHERE target='claim')").rowcount
        n_ed = c.execute("DELETE FROM edge WHERE id IN (SELECT target_id FROM _gone WHERE target='edge')").rowcount
        # S4: a summary sentence citing a purged fact goes whole (never left with fewer cites), its topic re-summarised
        gone_s = "SELECT tc.sentence_id FROM topic_cite tc JOIN _gone g ON g.target=tc.target AND g.target_id=tc.target_id"
        c.execute("UPDATE topic SET state='stale' WHERE state='ready' AND id IN (SELECT topic_id FROM topic_sentence"
                  " WHERE id IN ({}))".format(gone_s))
        if st.fts:
            for r in c.execute("SELECT id, text FROM topic_sentence WHERE id IN ({})".format(gone_s)).fetchall():
                c.execute("INSERT INTO topic_fts(topic_fts, rowid, text) VALUES ('delete', ?, ?)", (r[0], r[1]))
        c.execute("DELETE FROM topic_sentence WHERE id IN ({})".format(gone_s))
        for t in ("evidence", "topic_cite"):
            c.execute("DELETE FROM {} WHERE EXISTS (SELECT 1 FROM _gone g WHERE g.target={}.target AND"
                      " g.target_id={}.target_id)".format(t, t, t))
        c.execute("DROP TABLE _gone")
        n_rev = c.execute("DELETE FROM revision WHERE source_id IN (SELECT id FROM source WHERE state='revoked')").rowcount
        n_sn = c.execute("DELETE FROM snippet WHERE revision_id IN (SELECT id FROM revision WHERE superseded_at IS NOT"
                         " NULL) AND id NOT IN (SELECT snippet_id FROM evidence)").rowcount
        n_cl += c.execute("DELETE FROM claim WHERE id NOT IN (SELECT target_id FROM evidence WHERE target='claim')").rowcount
        n_ed += c.execute("DELETE FROM edge WHERE id NOT IN (SELECT target_id FROM evidence WHERE target='edge')").rowcount
        st.conn.execute("DELETE FROM alias WHERE origin='llm' AND NOT EXISTS (SELECT 1 FROM alias_seen s WHERE"
                        " s.alias_norm=alias.alias_norm AND s.entity_id=alias.entity_id)")
        if st.fts:
            st.conn.execute("INSERT INTO snippet_fts(snippet_fts) VALUES ('rebuild')")
    st.conn.execute("VACUUM")
    from .related import vacuum_snapshots
    snaps = vacuum_snapshots(st)        # PB-53 G3 (7.2, 7.5): snapshots after 30 days, ledgers of stems with no sheet
    return {"revisions": n_rev + forgot["revisions"], "snippets": n_sn + forgot["snippets"],
            "claims": n_cl + forgot["claims"], "edges": n_ed + forgot["edges"], "snapshots": snaps["snapshots"],
            "ledgers": snaps["ledgers"], "forgotten": forgot}


def cmd_rebuild(a) -> dict:
    st = _store(a)
    pl = st.project_lock(2.0)
    if not pl:
        return {"ok": False, "status": "busy"}
    with S.held(pl):
        IG.apply_pending(st)
        rep = rebuild(st, a.root, embedder=None if a.no_embed else IG.LoopbackEmbedder.gentle(),
                      quiet_s=float(a.quiet_seconds))
    return {"ok": True, "report": rep}


def cmd_vacuum(a) -> dict:
    st = _store(a, create=False)
    pl = st.project_lock(2.0)
    if not pl:
        return {"ok": False, "status": "busy"}
    with S.held(pl):
        IG.apply_pending(st)            # a revoke still in the request log is purged by this vacuum, not the next
        return {"ok": True, "report": vacuum(st)}


def cmd_delete(a) -> dict:
    if not a.project_uid and not a.store:
        raise S.Refused("--project-uid or --store is required")
    path = Path(a.store or S.store_path(a.project_uid))
    gone = []
    for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm"), path.with_suffix(".lock"),
              path.with_suffix(".state-requests.jsonl"), path.with_suffix(".state-requests.lock")):
        if p.exists():
            p.unlink()
            gone.append(p.name)
    for sub in ("snapshots", "ledger"):         # PB-53 G3: the ledger goes with the snapshots (7.5)
        d = path.parent / sub / path.stem
        if d.is_dir():
            shutil.rmtree(d)
            gone.append(sub + "/" + path.stem)
    return {"ok": True, "deleted": gone}


def _json_arg(v: str):
    return json.loads(Path(v[1:]).read_text(encoding="utf-8") if v.startswith("@") else v)


def cmd_export_batch(a) -> dict:
    """PB-122 graph-T10: plan, write or verify the migration batches (see upload.py); the app owns the transport."""
    from . import upload as UP
    if not a.object_map:
        return {"ok": False, "error": "export-batch needs --object-map"}
    ctx = UP.Ctx.from_json(_json_arg(a.object_map), max_items=a.max_items)
    st = _store(a, create=False)
    out = Path(a.out) if a.out else None
    lk = st.project_lock(2.0)
    if not lk:
        return {"ok": False, "status": "busy", "why": "the project is locked"}
    with S.held(lk):
        IG.apply_pending(st)            # a hide still in the request log must not leave the Mac
        if a.responses:
            if not out or not (out / "manifest.json").exists():
                return {"ok": False, "error": "--responses needs the --out folder of the export (manifest.json)"}
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            pl = {"manifest": manifest, "rejects": manifest.get("predicted_rejects") or []}
            led = UP._ledger(st)
            res = UP._apply(st, pl, _json_arg(a.responses), led)
            led["verified"] = res["verified"]
            UP._save(st, led)
            return {"ok": True, "status": "verified" if res["verified"] else "not verified", "verified": res["verified"],
                    "rejects": res["rejects"], "mismatches": res["mismatches"], "pending": res["pending"],
                    "accepted": res["accepted"], "item_rejects": res["item_rejects"],
                    "requeued": led["requeued"], "overrides_local": UP.overrides_left(st),
                    "delete_local": UP.can_delete_local(st, res, manifest.get("unmapped") or [])}
        pl = UP.plan(st, ctx)
    rep = {"ok": True, "dry_run": bool(a.dry_run), "manifest": pl["manifest"], "excluded": pl["excluded"],
           "unmapped": pl["unmapped"], "rejects": pl["rejects"], "batches": [b["ingest_id"] for b in pl["batches"]]}
    if not a.dry_run:
        if not out:
            return {"ok": False, "error": "export-batch needs --out (or --dry-run)"}
        out.mkdir(parents=True, exist_ok=True)
        for b in pl["batches"]:
            (out / "batch-{}.json".format(b["ingest_id"])).write_text(json.dumps(b, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        extra = dict(pl["manifest"], unmapped=pl["unmapped"], predicted_rejects=pl["rejects"])
        (out / "manifest.json").write_text(json.dumps(extra, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return rep


def cmd_related(a) -> dict:
    """PB-53 G3 (9.2): the block a build of this request would select, read-only (the store is never written and the
    project lock never taken). --request-json: the sheet request as the app sends it to the build."""
    from .. import client_scope as CS
    from ..sheet import build as BUILD
    from . import related as REL
    if a.review:
        # PB-53 G3 S4 (12.5 step 3): the snapshot only (no store open, no network, no model); counts to the local log
        from . import measure as M
        ans = _list(a.answers) if a.answers else None
        return M.review(a.project_uid or "", a.review, store_path=a.store or None, config=a.config or None,
                        answers=ans, ask=None if ans is not None else M.stdin_ask)
    if a.stem:
        # the snapshot as G4 would load it (7.3): no store open, every log line counts
        doc = REL.load_snapshot(a.project_uid or "", a.stem, config=a.config or None, store_path=a.store or None)
        if doc is None:
            return {"ok": False, "error": "no snapshot"}
        out = {"ok": True, "snapshot": doc}
        if a.changes:                   # PB-53 G3 S3 (7.4): items whose file has a newer revision, store read-only
            out["changed"] = REL.changed_items(doc, a.store or None, a.project_uid or "")
        return out
    if not (a.preview and a.request_json):
        return {"ok": False, "error": "related needs --stem, or --preview and --request-json"}
    raw_req = Path(a.request_json[1:]).read_text(encoding="utf-8") if a.request_json.startswith("@") else a.request_json
    req = CS.with_scope(json.loads(raw_req))
    if a.store or a.project_uid:
        req["evidence"] = dict(req.get("evidence") if isinstance(req.get("evidence"), dict) else {},
                               store=str(a.store or S.store_path(a.project_uid)))
    # the build's own source list (auto sources and auto_pick included), so the taken files and the ids are the build's
    req["sources"] = [s for s in req.get("sources") or [] if not REL.is_ev_row(s)]
    notes: list = []
    # PB-101: the request's custom blocks with the build's ids, so their own sources are the build's too (throwaway)
    blocks = BUILD.request_blocks(req, BUILD.P.load_rules().get("blocks") or {}) if req.get("blocks") else []
    raw, tracker = BUILD.gather_sources(req, notes, digest=lambda _r: "", blocks=blocks)
    raw = [s for s in raw if not REL.is_ev_row(s)]
    out = REL.for_build(req, raw, tracker, notes)
    block = out["block"]
    rd = block.get("readiness") or {}
    items = [{"item_id": i["item_id"], "n": i["n"], "section": i["section"], "reason": i["reason"],
              "text": i["text_rendered"]} for i in block.get("items") or []]
    res = {"ok": True, "readiness": rd.get("class"), "lines": REL.readiness_lines(rd, len(items), req.get("_client_scope"),
                                                                                  bool(block.get("scope_stale"))),
           "items": items, "counts": block.get("counts") or {}, "notes": notes,
           # PB-53 G3 S3: the readiness as data, so the wizard says it in the PM's language
           "readiness_info": dict({k: v for k, v in rd.items() if k != "lines"},
                                  scope_stale=bool(block.get("scope_stale")))}
    if not a.json:
        res["text"] = "\n\n".join(i["text"] for i in items)
    return res


def cmd_measure(a) -> dict:
    """PB-53 G3 S4 (12.5 step 4): the report of the measure log, counts only; reads one local file."""
    from . import measure as M
    if not a.report:
        return {"ok": False, "error": "measure needs --report"}
    if not a.project_uid and not a.store:
        raise S.Refused("--project-uid or --store is required")
    path = M.log_path(a.store or S.store_path(a.project_uid))
    if not path.exists():
        return {"ok": False, "error": "no measure log yet"}
    return dict(M.report(M.read_log(path)), ok=True)


COMMANDS = {"status": cmd_status, "measure": cmd_measure, "related": cmd_related, "ingest": cmd_ingest, "pass": cmd_ingest, "exclude": cmd_exclude,
            "override": cmd_override, "forget": cmd_forget, "search": cmd_search, "card": cmd_card, "rebuild": cmd_rebuild,
            "vacuum": cmd_vacuum, "delete": cmd_delete, "estimate": cmd_estimate, "topics": cmd_topics,
            "global": cmd_global, "meeting": cmd_meeting, "export-batch": cmd_export_batch, "reap": cmd_reap}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.evidence")
    ap.add_argument("cmd", choices=sorted(COMMANDS))
    ap.add_argument("--project-uid", default="")
    ap.add_argument("--store", default="")
    ap.add_argument("--root", default="")
    ap.add_argument("--slug", default="")
    ap.add_argument("--config", default="")
    ap.add_argument("--hidden-calls", action="append")
    ap.add_argument("--revoked", action="append")
    ap.add_argument("--calls", action="append", help="forget: the deleted calls' stems or file names (PB-6)")
    ap.add_argument("--web-dirs", action="append")
    ap.add_argument("--tracker", default=None)
    ap.add_argument("--valid-from", default="")
    ap.add_argument("--quiet-seconds", default="600")
    ap.add_argument("--no-embed", action="store_true")
    ap.add_argument("--no-extract", action="store_true")
    ap.add_argument("--progress", action="store_true", help="pass: a JSON line {progress} per whole percent (PB-158)")
    ap.add_argument("--route", default="", choices=("", "api", "code", "local", "openai", "codex", "gemini"))
    ap.add_argument("--model", default="")
    ap.add_argument("--settings-json", default="")
    ap.add_argument("--request-id", default="")
    ap.add_argument("--target", default="entity")
    ap.add_argument("--key", default="")
    ap.add_argument("--field", default="", help="stored as given; in S1 search applies only reject and supersede")
    ap.add_argument("--value", default=None)
    ap.add_argument("--at", default="")
    ap.add_argument("--via", default="app")
    ap.add_argument("--query", default="")
    ap.add_argument("--entity", default="")
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--exclude", action="append")
    ap.add_argument("--mode", default="prep", choices=("prep", "live", "after"))
    ap.add_argument("--k", type=int, default=6)
    ap.add_argument("--include-suggestions", action="store_true")
    ap.add_argument("--scope-json", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--companies", action="append")
    # PB-53 G3: evidence related --preview --request-json @req.json [--json]
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--request-json", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--stem", default="")
    ap.add_argument("--changes", action="store_true", help="with --stem: count items changed in their files (store read-only)")
    # PB-53 G3 S4: evidence related --review <stem> [--answers u,n,...]; evidence measure --report
    ap.add_argument("--review", default="", help="the call's stem: print its block and record the owner's answers")
    ap.add_argument("--answers", action="append", help="with --review: one answer per item in order (u, n, c, f, o, s)")
    ap.add_argument("--report", action="store_true", help="with measure: the summary of the measure log")
    # PB-122 graph-T10: evidence export-batch --object-map @map.json --out <dir> [--dry-run | --responses @answers.json]
    ap.add_argument("--object-map", default="", help="export-batch: project id, uploader id, roster, id map, objects by source uri")
    ap.add_argument("--out", default="", help="export-batch: the folder of batch files and manifest.json")
    ap.add_argument("--dry-run", action="store_true", help="export-batch: counts and predicted rejects, nothing written")
    ap.add_argument("--responses", default="", help="export-batch: the server's answers by ingest_id; verifies, queues rejects")
    ap.add_argument("--max-items", type=int, default=200, help="export-batch: items per batch when the map sets none")
    ap.add_argument("--sizes", action="store_true", help="with status: what fills the store (PB-165; reads every snippet)")
    return ap


GENTLE_CMDS = ("pass", "ingest", "rebuild")


def lower_priority(argv) -> bool:
    """PB-166: a pass, an ingest or a rebuild runs at background priority (rules/index.yaml > gentle > pass), whoever
    starts it. Only in a process of its own (the entry point below), never in a caller that imports main()."""
    if not argv or argv[0] not in GENTLE_CMDS:
        return False
    from .. import gentle as GT
    p = GT.load()["pass"]
    GT.apply_priority(int(p.get("nice") or 0), bool(p.get("background", True)), bool(p.get("io_throttle", True)))
    return True


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    if not enabled(a.config or None):
        print(json.dumps({"ok": False, "error": "evidence_store is off"}))
        return 2
    mark = len(_OPENED)
    try:
        out = COMMANDS[a.cmd](a)
    except S.Refused as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 2
    finally:
        while len(_OPENED) > mark:
            try:
                _OPENED.pop().close()
            except Exception:  # noqa: BLE001  already closed by the command
                pass
    try:
        print(json.dumps(out, ensure_ascii=False, default=str))
    except (BrokenPipeError, OSError, ValueError):
        pass                                    # PB-382: the app that would read it is gone
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    lower_priority(sys.argv[1:])
    sys.exit(main())
