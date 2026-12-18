"""SX3 graph upload (PB-285, SX3 F5): the app's own graph goes to the server through the SX3 worker.

`evidence/upload.py` (graph-T10) is the ingest client: it plans the runs of the local evidence store and checks the counts.
This module is the host side of it, for one project and one worker session:

    GraphSync.delta()      after a call: the runs the server has not accepted yet (`graph/ingest`), then the PM's own
                           overrides (`graph/override`). A run already accepted is not sent again; a part answered
                           `objects_not_confirmed` waits for the next pass.
    GraphSync.counts_ok()  the migration check (M1 -> M2 or M3, before the flip): everything that is local is on the
                           server, the answers' counts match the manifest, and every override that was sent is read back
                           from `graph/edits`. True / False / "wait" (an object is not confirmed yet: the worker waits).
    GraphSync.backfill()   the 90-day backfill, once per project after the migration: the owner's own calls without a
                           local extraction are read newest first (`evidence/backfill.run_auto`, the person's daily
                           allowance is the cost ceiling), then uploaded. Resumable: the pending revisions are the state,
                           `graph_backfill.json` only says that it ran and how it ended.

Routes (server `team/server-next`, read, not changed): `POST /v1/graph/ingest`, `POST /v1/graph/override`,
`GET /v1/graph/edits`, all with `org_id`. There is no `graph/state` route there: `upload.sync_states` is not used here
(a hidden, excluded or deleted call is the server's own state through the app's call routes, PB-56 section 6).

Nothing secret is logged or returned: no token, no key, no server body, no text of a call. Reports carry counts and codes.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import api as A
from .workspace import CONFIRMED, _atomic_write

OVERRIDE = "graph/override"
OVERRIDE_FIELDS = ("confirm", "reject", "supersede", "rename", "lock")   # graph_admin.OverrideIn.field
TARGETS = ("entity", "claim", "edge")
REGISTER_KEYS = ("t:", "d:", "r:", "x:")                                   # the D40 register's, never overridden here
WAIT = "wait"
WAIT_ALLOWANCE_S = 6 * 3600                  # after "the daily allowance is used up" the backfill is not tried again for a while
BACKFILL_FILE = "graph_backfill.json"
GRAPH_FILE = "graph.json"
_NS = uuid.UUID(fields=(0x6c1d5a0e, 0x2f77, 0x4b1a, 0x8e, 0x31, 0x5d9b2c4a7f10))


class GraphUnavailable(Exception):
    """The graph cannot be reached for a reason that is not the server's: no organization given, no way to read the store."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _reason(e: A.ApiError) -> str:
    t = (e.type or "") + " " + (e.code or "")
    if "content_changed" in t:
        return "content_hash"                          # the file changed after the local extraction: queued for re-reading
    if "rules_too_old" in t:
        return "rules_too_old"
    return (e.type or e.code or "rejected").rsplit("/", 1)[-1][:60]


def adapt(batch: dict, body: dict) -> dict:
    """The server's 200 of `graph/ingest` as the answer `upload.verify` reads. The server counts what it accepted per class and
    what it rejected per code; a class' rejected count is what the batch held and the server did not take."""
    acc = body.get("accepted") if isinstance(body.get("accepted"), dict) else {}
    counts = {}
    for c in ("snippets", "entities", "claims", "edges"):
        got, want = int(acc.get(c) or 0), len(batch.get(c) or [])
        counts[c] = {"accepted": got, "rejected": max(0, want - got)}
    return {"status": "accepted", "counts": counts, "run_state": body.get("run_state")}


class GraphSync:
    """The graph of one project. `ph` is the `ProjectHost`; `uid` is the evidence store's project uid (the store file is
    `<support>/evidence/<uid>.sqlite`, never derived from a path), `org_id` the organization of the server project."""

    def __init__(self, ph, org_id: str, uid: str):
        self.ph = ph
        self.org_id = org_id
        self.uid = uid
        self.state_dir: Path = ph.base
        self.last: dict = {}                               # the last `delta` answer (a report for the worker)

    # ---- the store -----------------------------------------------------------------------------------------------

    def _path(self) -> Path:
        from ..evidence import store as S
        return Path(S.store_path(self.uid))

    def has_store(self) -> bool:
        try:
            return self._path().exists()
        except Exception:                                  # a bad uid is no store
            return False

    def _open(self):
        from ..evidence import store as S
        return S.Store.open(path=str(self._path()), uid=self.uid, root=str(self.ph.root or ""))

    # ---- what the app knows and the store does not ---------------------------------------------------------------

    def ctx(self):
        from ..evidence import upload as UP
        me = self.ph.session.me()
        objects: Dict[str, dict] = {}
        for o in self.ph.session.api.list_objects(self.ph.project_id):
            rel = o.get("rel_path")
            if o.get("state") != CONFIRMED or o.get("owner_id") != me or not isinstance(rel, str) or not rel:
                continue
            objects[rel] = {"object_id": o.get("object_id"), "rev": o.get("rev") or 1, "call_id": o.get("call_id")}
        return UP.Ctx(project_id=self.ph.project_id, uploader_id=me, objects=objects)

    def owners(self, ctx=None) -> Dict[str, str]:
        """Source uri -> the raw user id of the person who recorded it, from the server's own listing (an object's owner).
        A call with no confirmed object has no entry, so the backfill never reads it (it fails closed)."""
        ctx = ctx or self.ctx()
        return {rel: ctx.uploader_id for rel in ctx.objects}

    # ---- the transport -------------------------------------------------------------------------------------------

    def send(self, path: str, payload: dict) -> dict:
        """`send(path, payload)` of `upload.py`. A part the server refused is a `rejected` answer with its reason; a part it
        could not take yet (425, 429, 5xx, no network) raises, so the run stays pending; a 401 and `sx3_not_enabled` raise
        too (the worker's observer has seen them and acts)."""
        try:
            _st, body = self.ph.session.api.graph_post(self.org_id, path, payload)
        except (A.Unauthorized, A.NotEnabled, A.RetryLater, A.QuotaExceeded, A.UpgradeRequired, A.ServerError):
            raise
        except A.ApiError as e:
            if e.status == 425:
                return {"status": "pending", "reason": "objects_not_confirmed"}
            if e.status in (404, 409, 422, 413):
                return {"status": "rejected", "reason": _reason(e)}
            raise
        return adapt(payload, body) if path == "graph/ingest" else body

    # ---- ingest ----------------------------------------------------------------------------------------------------

    def delta(self) -> dict:
        """The runs of the local store the server has not accepted, then the overrides. {"ok", "status", ...} as
        `upload.delta`, plus `overrides`. A project with no store has nothing to send."""
        from ..evidence import upload as UP
        if not self.has_store():
            return {"ok": True, "status": "nostore", "verified": True, "pending": [], "rejects": [], "mismatches": [],
                    "overrides": {"sent": 0, "pending": 0, "unplaced": 0}}
        st = self._open()
        try:
            ctx = self.ctx()
            before = set(UP._ledger(st)["accepted_runs"])
            res = UP.delta(st, ctx, self.send)
            if res.get("ok"):
                # a run accepted now may be the target an earlier override did not find: those are tried again
                grew = bool(set(UP._ledger(st)["accepted_runs"]) - before)
                res["overrides"] = self.send_overrides(st, ctx, retry_unplaced=grew)
            return res
        finally:
            st.close()

    # ---- overrides (PB-56 4.6: the PM's own edits live only in the local store until now) -------------------------

    def _override_rows(self, st, ctx) -> List[dict]:
        from ..evidence import upload as UP
        out = []
        for r in st.q("SELECT id, target, target_key, field, value, at FROM pm_override WHERE via<>'register' ORDER BY id"):
            if r["target"] not in TARGETS or r["field"] not in OVERRIDE_FIELDS:
                out.append({"skip": "unsupported", "id": r["id"]})
                continue
            key = str(r["target_key"])
            if r["target"] == "entity":
                key = UP.entity_key(key, ctx)
            elif r["target"] == "edge":
                p = key.split("|")
                if len(p) == 4:
                    key = "|".join([UP.entity_key(p[0], ctx), p[1], UP.entity_key(p[2], ctx), p[3]])
            if key.startswith(REGISTER_KEYS) and r["target"] != "edge":
                out.append({"skip": "register", "id": r["id"]})              # D40's: the register owns it
                continue
            val = None if r["value"] is None else str(r["value"])[:600]
            if r["field"] == "rename" and not val:
                out.append({"skip": "unsupported", "id": r["id"]})
                continue
            rid = str(uuid.uuid5(_NS, "|".join((ctx.project_id, r["target"], key, r["field"], val or "", str(r["at"])))))
            body = {"project_id": ctx.project_id, "target": r["target"], "target_key": key[:600], "field": r["field"],
                    "scope": "personal", "request_id": rid}
            if val is not None:
                body["value"] = val
            out.append({"id": r["id"], "rid": rid, "body": body})
        return out

    def _led(self, st) -> dict:
        from ..evidence import upload as UP
        led = UP._ledger(st)
        led.setdefault("overrides_sent", [])
        led.setdefault("overrides_unplaced", [])
        return led

    def send_overrides(self, st, ctx, retry_unplaced: bool = False) -> dict:
        """Send the overrides not sent yet. 200: sent. A refused one (404, 409, 413, 422: the server has no such item, the
        graph run is not there or the key is the register's): `unplaced`, reported, not sent as written and not read back,
        so it never holds the flip; it is tried again when a later pass gets a new run accepted (`retry_unplaced`). 425 and
        any other failure leave it `pending` for the next pass."""
        from ..evidence import upload as UP
        led = self._led(st)
        sent, unplaced = set(led["overrides_sent"]), set(led["overrides_unplaced"])
        if retry_unplaced:
            unplaced = set()
        n_sent = n_pending = n_unplaced = n_skipped = 0
        for row in self._override_rows(st, ctx):
            if row.get("skip"):
                n_skipped += 1
                continue
            rid = row["rid"]
            if rid in sent:
                n_sent += 1
                continue
            if rid in unplaced:
                n_unplaced += 1
                continue
            try:
                got = self.send(OVERRIDE, row["body"])
            except (A.Unauthorized, A.NotEnabled):
                raise
            except Exception:                              # network, 429, 5xx: the next pass sends it again
                n_pending += 1
                continue
            status = got.get("status") if isinstance(got, dict) else None
            if status == "rejected":
                unplaced.add(rid)
                n_unplaced += 1
                continue
            if status == "pending":
                n_pending += 1
                continue
            sent.add(rid)
            n_sent += 1
        led["overrides_sent"] = sorted(sent)
        led["overrides_unplaced"] = sorted(unplaced)
        UP._save(st, led)
        return {"sent": n_sent, "pending": n_pending, "unplaced": n_unplaced, "skipped": n_skipped}

    def overrides_read_back(self, st, ctx) -> int:
        """How many of the overrides sent are NOT in the server's `graph/edits` (0 when all are). Unreadable: raises."""
        led = self._led(st)
        sent = set(led["overrides_sent"])
        if not sent:
            return 0
        edits = self.ph.session.api.graph_edits(self.org_id, self.ph.project_id)
        have = {(o.get("target"), o.get("target_key"), o.get("field")) for o in edits.get("overrides") or []
                if isinstance(o, dict) and o.get("by_me")}
        missing = 0
        for row in self._override_rows(st, ctx):
            if row.get("rid") in sent:
                b = row["body"]
                if (b["target"], b["target_key"], b["field"]) not in have:
                    missing += 1
        return missing

    # ---- the migration check -----------------------------------------------------------------------------------

    def counts_ok(self) -> Any:
        """`graph_counts_match` of `Migration.verify`: True when the local graph is on the server and the counts match,
        "wait" when an object of a call is not confirmed yet, False otherwise. No local store: nothing to move (True).
        Raises `GraphUnavailable` when the graph cannot be checked (the verify blocks, fail closed)."""
        if not self.has_store():
            return True
        try:
            return self._counts_ok()
        except (A.NetworkError, A.RetryLater, A.ServerError):
            return WAIT                                    # the server could not answer now: the worker polls again

    def _counts_ok(self) -> Any:
        res = self.delta()
        self.last = res
        if res.get("status") == "busy":
            return WAIT
        if not res.get("ok"):
            return False
        if res.get("mismatches"):
            return False
        if res.get("pending"):
            return WAIT                                    # objects_not_confirmed or an unanswered part: the worker waits
        ov = res.get("overrides") or {}
        if ov.get("pending"):
            return WAIT                                    # an override could not be sent now (network, 429, 425): polled again
        st = self._open()
        try:
            missing = self.overrides_read_back(st, self.ctx())
        finally:
            st.close()
        return missing == 0

    # ---- the backfill ------------------------------------------------------------------------------------------

    def _bf_path(self) -> Path:
        return self.state_dir / BACKFILL_FILE

    def backfill_state(self) -> dict:
        try:
            d = json.loads(self._bf_path().read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _bf_save(self, d: dict) -> None:
        _atomic_write(self._bf_path(), json.dumps(d, sort_keys=True).encode("utf-8"))

    def backfill(self, progress: Optional[Callable[[dict], None]] = None, settings: Optional[dict] = None,
                 transport=None, now=None, max_passes: int = 50) -> dict:
        """One go of the backfill: extraction passes over the owner's calls of the last 90 days (newest first, under the
        person's daily allowance) with an upload after each, until nothing is left or a pass stops. `status`:
        `done` (the project never runs it again), `waiting` (the allowance, a call in progress or no route: the app sends
        the op again later, nothing is lost), `nothing` (no store), `busy` (another run holds the store)."""
        from ..evidence import backfill as BF
        from ..evidence import ingest as IG
        from ..evidence import store as S
        from ..evidence import worker as W
        state = self.backfill_state()
        if state.get("state") == "done":
            return {"status": "done", "again": False, "calls_done": state.get("calls", 0), "calls_total": state.get("calls", 0)}
        if not self.has_store():
            return {"status": "nothing", "again": False, "calls_done": 0, "calls_total": 0}
        if state.get("state") == "waiting" and (state.get("wait_until") or 0) > time.time():
            return {"status": "waiting", "again": True, "why": state.get("why"), "calls_done": state.get("calls", 0),
                    "calls_total": state.get("total", 0)}                # the daily allowance is used up: not asked again today
        ctx = self.ctx()
        owners = self.owners(ctx)
        st = self._open()
        try:
            wl = st.worker_lock(0.0)
            pl = st.project_lock(2.0) if wl else None
            if not wl or not pl:
                for lk in (pl, wl):
                    if lk:
                        lk.close()
                return {"status": "busy", "again": True, "calls_done": 0, "calls_total": 0}
            try:
                s = dict(W.app_settings(), **(settings or {}))
                # an op queued by an upload pass carries no folder: the store's own hint, as the backfill CLI does
                root = str(self.ph.root or st.meta("root_hint") or "")
                IG.apply_pending(st)
                total0 = len(BF.plan(st, owners, ctx.uploader_id, now)["auto"])
                state.setdefault("started_at", time.time())
                state.update(state="running", total=max(state.get("total", 0), total0))
                self._bf_save(state)
                why = ""
                for n in range(max_passes):
                    left = len(BF.plan(st, owners, ctx.uploader_id, now)["auto"])
                    if progress:
                        progress({"calls_done": max(0, state["total"] - left), "calls_total": state["total"]})
                    if left == 0:
                        break
                    if s.get("extract") is False:
                        why = "off"
                        break
                    out = BF.run_auto(st, root, owners, ctx.uploader_id, s, transport, now)
                    status = str(out.get("status") or "")
                    if status not in ("done", "nothing"):
                        why = status or "stopped"            # ceiling (the daily allowance), paused_call, off, failed
                        break
                    if status == "nothing":
                        break
                    if len(BF.plan(st, owners, ctx.uploader_id, now)["auto"]) >= left:
                        why = "no_progress"                  # a pass settled nothing (every revision failed): not looped
                        break
            finally:
                lk_list = (pl, wl)
                for lk in lk_list:
                    try:
                        lk.close()
                    except Exception:
                        pass
        finally:
            st.close()
        # what was read now goes up (a call whose object is not confirmed yet stays pending for the next pass)
        sent = self.delta()
        st = self._open()
        try:
            left = len(BF.plan(st, owners, ctx.uploader_id, now)["auto"])
        finally:
            st.close()
        done_calls = max(0, state.get("total", 0) - left)
        finished = left == 0 and not why and not sent.get("pending")
        state.update(state="done" if finished else "waiting", calls=done_calls, ended_at=time.time() if finished else None,
                     why=why or None, wait_until=time.time() + WAIT_ALLOWANCE_S if why == "ceiling" else None)
        self._bf_save(state)
        out = {"status": "done" if finished else "waiting", "again": not finished, "why": why or None,
               "calls_done": done_calls, "calls_total": state.get("total", 0), "uploaded_pending": len(sent.get("pending") or [])}
        if progress:
            progress({"calls_done": done_calls, "calls_total": state.get("total", 0)})
        return out

    # ---- the project's graph settings (given by an op, kept for the ops that do not carry them) -----------------

    @staticmethod
    def remember(base: Path, org_id: Optional[str], uid: Optional[str]) -> None:
        if org_id and uid:
            _atomic_write(Path(base) / GRAPH_FILE, json.dumps({"org_id": org_id, "uid": uid}).encode("utf-8"))

    @staticmethod
    def recall(base: Path) -> Optional[dict]:
        try:
            d = json.loads((Path(base) / GRAPH_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) and d.get("org_id") and d.get("uid") else None
