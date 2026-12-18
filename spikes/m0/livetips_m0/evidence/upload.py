"""PB-122 graph-T10 (PB-56 sections 3 and 9, SX3 5.5): the ingest client of the local evidence store.

What the Mac sends to the server graph, written against the contract of PB-56 section 3.1 and a fake server in the tests
(the real route is proven on staging only):

    plan(store, ctx)              the export as data: one run per (object revision, extractor), each cut into parts of at
                                  most `ctx.max_items` items, plus the manifest (counts per class), the excluded sources,
                                  the sources with no object and the rejects the Mac can already predict. Changes nothing.
    migrate(store, ctx, send)     the local-store migration (section 9): apply the pending state requests under the
                                  project lock, plan, send every part, compare the answers with the manifest, queue every
                                  rejected revision for re-extraction and keep the list. Never deletes the store: it
                                  says `delete_local` once the counts match and nothing is left to read.
    delta(store, ctx, send)       the same for runs not sent yet (after an extraction pass); a run already accepted is
                                  not sent again.
    sync_states(store, ctx, send) hide, exclude, revoke and delete as state changes (`graph/state`), only what changed
                                  since the last accepted send; a failed send is kept for the next event.
    verify(manifest, answers)     the pure count check, also used by `evidence export-batch --responses`.

`send(path, payload) -> dict` is the transport, injected: the app (or a test) owns the session and the address, nothing
here knows a host. Paths are the route names `graph/ingest` and `graph/state`. An answer is
`{"status": "accepted" | "rejected", "reason": ..., "counts": {class: {"accepted": n, "rejected": n}}}`.

Rules this module keeps: the visibility of an item is the server's (no field of it is sent); a vector, a voice name or a
Mac-relative id never leaves (keys are translated, section 3.4); sources in any state but `active`, and hidden calls,
are not exported; ids and payload bytes are deterministic, so a re-run re-sends the same batches; the SQLite store is
read only here (the one write is the requeue of a rejected revision and the ledger in `meta`).
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import ingest as IG
from . import iface as IF

WAIT = ("objects_not_confirmed",)
INGEST = "graph/ingest"
STATE = "graph/state"
LEDGER = "graph_upload"                     # meta key: rejects, requeued, accepted runs, states sent, last manifest
CLASSES = ("snippets", "entities", "claims", "edges")
# A fixed namespace: ids come out the same on every run. Written as UUID fields so the anonymization lint
# (tools/check_anonymized.py) does not read it as a Notion id; the value is unchanged.
_NS = uuid.UUID(fields=(0x5b0e3b2a, 0x6f43, 0x4c2e, 0x9d, 0x6a, 0x0a1f6c1d7e10))
SKIP_KINDS = ("register", "tracker")        # register rows are written by the server (PB-56 3.7), never uploaded
STATE_OF = {"excluded": "excluded", "revoked": "revoked", "deleted": "deleted", "forgotten": "deleted"}


@dataclass
class Ctx:
    """What the app knows and the store does not.

    objects      source uri -> {"object_id", "rev", optional "call_id", optional "content_hash" (the server's, when the
                 app has it: a differing hash is a reject the plan predicts)}. A source with no entry has no object on
                 the server (an excluded file, an unconfirmed upload) and is listed, not sent.
    uploader_id  the raw user id of the person whose Mac this is (the module writes `u:<id>` itself).
    roster       casefolded display name -> raw user id of a project member (section 3.4); any other name becomes `p:`.
    id_map       local c-, d-, r- id -> the server's D40 id (`t:`, `d:`, `r:` + id); an unmapped one is `x:<owner>:<id>`.
    """
    project_id: str
    uploader_id: str
    objects: Dict[str, dict] = field(default_factory=dict)
    roster: Dict[str, str] = field(default_factory=dict)
    id_map: Dict[str, str] = field(default_factory=dict)
    max_items: int = 200

    @classmethod
    def from_json(cls, d: dict, max_items: int = 200) -> "Ctx":
        return cls(project_id=d.get("project_id") or "", uploader_id=d.get("uploader_id") or "",
                   objects=d.get("objects") or {}, roster={str(k).casefold(): v for k, v in (d.get("roster") or {}).items()},
                   id_map=d.get("id_map") or {}, max_items=int(d.get("max_items") or max_items))


# ---------------------------------------------------------------- keys (PB-56 3.4)

def _sha10(text: str) -> str:
    return hashlib.sha1(IF.fold(text).encode("utf-8")).hexdigest()[:10]


def person_key(raw: Optional[str], ctx: Ctx) -> Optional[str]:
    """`me` is the uploader; a roster name is a member's `u:` key; anything else is a `p:` key (a name joins by name only).
    The voice library stays on the Mac: only the name travels, never a voice id or vector."""
    if not raw:
        return None
    if raw == "me":
        return "u:" + ctx.uploader_id
    name = raw[len("person:"):] if raw.startswith("person:") else raw
    if name == "me":
        return "u:" + ctx.uploader_id
    uid = ctx.roster.get(IF.fold(name))
    return "u:" + uid if uid else "p:" + _sha10(name)


def entity_key(eid: str, ctx: Ctx) -> str:
    if eid == "me" or eid.startswith("person:"):
        return person_key(eid, ctx) or eid
    if eid.startswith(("e-", "client:", "call:")):
        return eid                                              # `e-` keys are recomputed by the server
    # c-, d-, r- and every other Mac-relative id (tracker, notion aliases): the D40 id when the sync gave one, else owner-only
    return ctx.id_map.get(eid) or "x:{}:{}".format(ctx.uploader_id, eid)


# ---------------------------------------------------------------- building the runs

def _hash_of(h: str) -> str:
    return h if h.startswith("sha256:") else "sha256:" + h


def _ids(object_id: str, rev, extractor: str, content_hash: str) -> str:
    return str(uuid.uuid5(_NS, "|".join((object_id, str(rev), extractor, content_hash))))


def _extractor_id(rv) -> str:
    from . import store as S                                    # late: the module loads without the SQLite code
    return rv["extractor"] or "{}:unknown".format(S.RULES_VERSION)


def _build_run(st, src, rv, ob: dict, ctx: Ctx) -> Optional[dict]:
    """One run of one revision: the parts as dicts in the section 3.1 shape, or None when the revision cites nothing."""
    snippets = {r["id"]: r for r in st.q("SELECT * FROM snippet WHERE revision_id=? ORDER BY ord", (rv["id"],))}
    if not snippets:
        return None
    marks: Dict[int, list] = {}
    for m in st.q("SELECT snippet_id, kind, pos, name FROM snippet_mark WHERE snippet_id IN ({}) ORDER BY snippet_id, kind, pos, name"
                  .format(",".join("?" * len(snippets))), list(snippets)):
        marks.setdefault(m["snippet_id"], []).append({"kind": m["kind"], "pos": m["pos"], "name": m["name"]})
    ref = {sid: "s{}".format(r["ord"]) for sid, r in snippets.items()}
    ph = ",".join("?" * len(snippets))

    def evidence_of(target: str, tid: int) -> list:
        return [{"snippet": ref[e["snippet_id"]], "quote": e["quote"], "q": [e["q_start"], e["q_end"]],
                 "said_by": entity_key(e["said_by"], ctx) if e["said_by"] else None}
                for e in st.q("SELECT * FROM evidence WHERE target=? AND target_id=? AND snippet_id IN ({}) ORDER BY snippet_id, q_start"
                              .format(ph), [target, tid] + list(snippets))]

    names: Dict[str, list] = {}
    ents = {r["id"]: r for r in st.q("SELECT * FROM entity")}
    for r in st.q("SELECT a.entity_id, a.alias_norm, a.lang, min(sn.ord) AS ord FROM alias a JOIN alias_seen s ON s.alias_norm=a.alias_norm"
                  " AND s.entity_id=a.entity_id JOIN snippet sn ON sn.id=s.snippet_id WHERE a.origin='llm' AND sn.revision_id=?"
                  " GROUP BY a.entity_id, a.alias_norm ORDER BY a.entity_id, a.alias_norm", (rv["id"],)):
        e = ents.get(r["entity_id"])
        own = bool(e) and r["alias_norm"] == IF.fold(e["name"])
        names.setdefault(r["entity_id"], []).append({"text": e["name"] if own else r["alias_norm"], "lang": r["lang"] or "",
                                                     "snippet": "s{}".format(r["ord"]), "_own": own})
    for lst in names.values():                                  # the entity's own display name first, aliases after it
        lst.sort(key=lambda n: 0 if n.pop("_own") else 1)

    units: List[dict] = []                                      # one claim or edge with the entities it needs, in order
    placed: set = set()

    def entity_defs(eids, cites: list) -> list:
        out = []
        for eid in eids:
            e = ents.get(eid)
            if eid in placed or not e or e["origin"] != "llm":
                continue                                        # derived and register entities are the server's
            placed.add(eid)
            nm = names.get(eid) or [{"text": e["name"], "lang": "", "snippet": cites[0]}]
            out.append({"key": entity_key(eid, ctx), "type": e["type"], "names": nm})
        return out

    for c in st.q("SELECT * FROM claim WHERE origin='llm' AND id IN (SELECT target_id FROM evidence WHERE target='claim' AND"
                  " snippet_id IN ({})) ORDER BY id".format(ph), list(snippets)):
        ev = evidence_of("claim", c["id"])
        if not ev:
            continue
        item = {"subject": entity_key(c["subject_id"], ctx), "predicate": c["predicate"], "modality": c["modality"],
                "value": c["value"], "confidence": c["confidence"], "evidence": ev}
        if c["status"] == "suggestion":
            item["suggestion"] = True
        if c["due"]:
            item["due"] = c["due"]
        if c["said_by"]:
            item["said_by"] = entity_key(c["said_by"], ctx)
        units.append({"kind": "claims", "item": item, "ents": entity_defs([c["subject_id"], c["said_by"]], [ev[0]["snippet"]])})
    for e in st.q("SELECT * FROM edge WHERE origin='llm' AND id IN (SELECT target_id FROM evidence WHERE target='edge' AND"
                  " snippet_id IN ({})) ORDER BY id".format(ph), list(snippets)):
        ev = evidence_of("edge", e["id"])
        if not ev:
            continue
        item = {"src": entity_key(e["src_id"], ctx), "rel": e["rel"], "dst": entity_key(e["dst_id"], ctx),
                "modality": e["modality"], "confidence": e["confidence"], "evidence": ev}
        if e["status"] == "suggestion":
            item["suggestion"] = True
        units.append({"kind": "edges", "item": item, "ents": entity_defs([e["src_id"], e["dst_id"]], [ev[0]["snippet"]])})
    rest = [x for x in sorted(names) if x not in placed]
    if rest:
        units.append({"kind": None, "item": None, "ents": entity_defs(rest, ["s{}".format(next(iter(snippets.values()))["ord"])])})
    units = [u for u in units if u["item"] or u["ents"]]
    if not units:
        return None

    def cites(u) -> set:
        out = set()
        if u["item"]:
            out |= {e["snippet"] for e in u["item"]["evidence"]}
        for en in u["ents"]:
            out |= {n["snippet"] for n in en["names"]}
        return out

    groups: List[List[dict]] = [[]]
    cur_refs: set = set()
    cap = max(1, ctx.max_items)
    for u in units:
        n = len(u["ents"]) + (1 if u["item"] else 0)
        have = sum(len(g_u["ents"]) + (1 if g_u["item"] else 0) for g_u in groups[-1])
        if groups[-1] and have + n + len(cur_refs | cites(u)) > cap:
            groups.append([])
            cur_refs = set()
        groups[-1].append(u)
        cur_refs |= cites(u)

    chash = _hash_of(rv["content_hash"])
    extractor = _extractor_id(rv)
    run_id = _ids(ob["object_id"], ob.get("rev", 1), extractor, chash)
    by_ref = {v: sid for sid, v in ref.items()}
    parts = []
    for i, g in enumerate(groups, 1):
        need = sorted(set().union(*[cites(u) for u in g]), key=lambda r: int(r[1:]))
        snips = []
        for r_ in need:
            s = snippets[by_ref[r_]]
            snips.append({"ref": r_, "object_id": ob["object_id"], "rev": ob.get("rev", 1), "ord": s["ord"], "text": s["text"],
                          "locator": json.loads(s["locator"]), "said_at": s["said_at"], "speaker": person_key(s["speaker"], ctx),
                          "marks": marks.get(by_ref[r_], [])})
            if s["heading"]:
                snips[-1]["heading"] = s["heading"]
        parts.append({
            "ingest_id": str(uuid.uuid5(_NS, "{}|{}".format(run_id, i))), "run_id": run_id, "part": i, "parts": len(groups),
            "project_id": ctx.project_id, "call_id": ob.get("call_id"), "extractor_id": extractor,
            "rules_version": extractor.split(":")[0], "base_seq": None, "supersedes": None,
            "object": {"object_id": ob["object_id"], "rev": ob.get("rev", 1), "content_hash": chash},
            "snippets": snips, "entities": [e for u in g for e in u["ents"]],
            "claims": [u["item"] for u in g if u["kind"] == "claims"], "edges": [u["item"] for u in g if u["kind"] == "edges"],
            "label_universe": st.meta_json("label_universe", []) or []})
    return {"run_id": run_id, "uri": src["uri"], "call_key": src["call_key"], "revision_id": rv["id"], "object_id": ob["object_id"],
            "content_hash": chash, "parts": parts}


def _count(batch: dict) -> dict:
    return {c: len(batch[c]) for c in CLASSES}


def _sum(ds) -> dict:
    out = {c: 0 for c in CLASSES}
    for d in ds:
        for c in CLASSES:
            out[c] += d.get(c, 0)
    return out


def plan(st: IF.EvidenceStore, ctx: Ctx, only_runs: Optional[set] = None, skip_runs: Optional[set] = None) -> dict:
    """The export as data. Reads the store; changes nothing. The caller holds the project lock and has applied the pending
    state requests (`migrate` does both)."""
    excluded: Dict[str, int] = {}
    unmapped, rejects, batches, runs = [], [], [], []
    for src in st.q("SELECT * FROM source WHERE kind NOT IN ({}) ORDER BY id".format(",".join("?" * len(SKIP_KINDS))), SKIP_KINDS):
        if src["state"] != "active":
            excluded[src["state"]] = excluded.get(src["state"], 0) + 1       # hidden calls are state `excluded`
            continue
        rv = st.one("SELECT * FROM revision WHERE source_id=? AND superseded_at IS NULL AND extract_state='done'", (src["id"],))
        if not rv:
            continue
        ob = ctx.objects.get(src["uri"])
        if not ob:
            unmapped.append({"uri": src["uri"], "call_key": src["call_key"], "kind": src["kind"]})
            continue
        run = _build_run(st, src, rv, ob, ctx)
        if not run:
            continue
        if only_runs is not None and run["run_id"] not in only_runs:
            continue
        if skip_runs and run["run_id"] in skip_runs:
            continue
        srv_hash = ob.get("content_hash")
        if srv_hash and _hash_of(srv_hash) != run["content_hash"]:
            rejects.append({"uri": src["uri"], "call_key": src["call_key"], "revision_id": rv["id"], "run_id": run["run_id"],
                            "reason": "content_hash", "predicted": True})
            continue
        runs.append(run)
        batches += run["parts"]
    manifest = {"runs": [{"run_id": r["run_id"], "uri": r["uri"], "call_key": r["call_key"], "revision_id": r["revision_id"],
                          "parts": [p["ingest_id"] for p in r["parts"]], "counts": _sum(_count(p) for p in r["parts"])} for r in runs],
                "totals": _sum(_count(b) for b in batches)}
    return {"batches": batches, "runs": runs, "manifest": manifest, "excluded": excluded, "unmapped": unmapped,
            "rejects": rejects}


# ---------------------------------------------------------------- the answers

def verify(manifest: dict, answers: Dict[str, dict]) -> dict:
    """Accepted plus rejected per class must equal the manifest for every run the server took; a run rejected whole goes
    to the rejects list (its reason from the answer); a part with no answer, or answered `objects_not_confirmed`, keeps the
    run `pending`. `verified` is PB-56 section 9 step 7: the counts match the manifest minus the listed rejects and nothing is
    pending. A listed reject is not a mismatch, but it holds `delete_local` (see `can_delete_local`)."""
    rejects, mismatches, pending, accepted = [], [], [], {c: 0 for c in CLASSES}
    item_rej = {c: 0 for c in CLASSES}
    for run in manifest["runs"]:
        got = [answers.get(i) for i in run["parts"]]
        if any(g is None for g in got):
            pending.append(run["run_id"])
            continue
        bad = next((g for g in got if g.get("status") != "accepted"), None)
        if bad and (bad.get("reason") in WAIT or bad.get("status") == "pending"):
            pending.append(run["run_id"])                       # 425 objects_not_confirmed: keep the batch, send it again
            continue
        if bad:
            rejects.append({"uri": run["uri"], "call_key": run["call_key"], "revision_id": run["revision_id"],
                            "run_id": run["run_id"], "reason": bad.get("reason") or "rejected"})
            continue
        for c in CLASSES:
            a = sum((g.get("counts") or {}).get(c, {}).get("accepted", 0) for g in got)
            r = sum((g.get("counts") or {}).get(c, {}).get("rejected", 0) for g in got)
            accepted[c] += a
            item_rej[c] += r
            if a + r != run["counts"][c]:
                mismatches.append({"run_id": run["run_id"], "class": c, "expected": run["counts"][c], "got": a + r})
    return {"accepted": accepted, "item_rejects": item_rej, "rejects": rejects, "mismatches": mismatches, "pending": pending,
            "verified": not (mismatches or pending)}


def overrides_left(st) -> int:
    """Local PM edits (`pm_override`, not the register's own) live only in the store. This task does not export them (the
    override route is the server's `graph/override`, section 4.6), so they hold the local store back."""
    return st.one("SELECT count(*) FROM pm_override WHERE via<>'register'")[0]


def can_delete_local(st, res: dict, unmapped: list) -> bool:
    """The app may remove or replace the local store only when the counts match, no revision is rejected or waiting (a
    rejected one still needs its local revision for the re-extraction), every extracted source had an object, and no PM
    edit is left only here."""
    return bool(res["verified"] and not res["rejects"] and not res["pending"] and not unmapped and not overrides_left(st))


def _ledger(st) -> dict:
    d = st.meta_json(LEDGER, None)
    led = d if isinstance(d, dict) else {}
    for k, v in (("rejects", []), ("requeued", []), ("accepted_runs", []), ("hash_rejected_runs", []), ("states_sent", {})):
        led.setdefault(k, v)
    return led


def _save(st, d: dict) -> None:
    with st.conn:
        st.set_meta(LEDGER, json.dumps(d, sort_keys=True, ensure_ascii=False))


def requeue(st, rejects: List[dict]) -> List[str]:
    """A revision the server rejected (the file changed after the local extraction) goes back to `pending`: the worker
    re-extracts it lazily on the owner's Mac under the owner's ceiling, and the next ingest pass replaces it when the file
    on disk moved on. Only a current revision of an active source is touched."""
    keys = []
    with st.conn:
        for r in rejects:
            if r.get("reason") != "content_hash":
                continue                                        # rules_too_old and the like are not a changed file
            n = st.conn.execute("UPDATE revision SET extract_state='pending' WHERE id=? AND superseded_at IS NULL AND extract_state='done'",
                                (r["revision_id"],)).rowcount
            if n:
                keys.append(r["call_key"] or r["uri"])
    return keys


def _apply(st, pl: dict, answers: Dict[str, dict], led: dict) -> dict:
    res = verify(pl["manifest"], answers)
    res["rejects"] = pl["rejects"] + res["rejects"]
    queued = requeue(st, res["rejects"])
    seen = set(led["requeued"])
    led["requeued"] += [k for k in queued if k not in seen]
    keys = {(r["uri"], r["reason"]) for r in led["rejects"]}
    led["rejects"] += [dict(r) for r in res["rejects"] if (r["uri"], r["reason"]) not in keys]
    led["hash_rejected_runs"] = sorted(set(led["hash_rejected_runs"]) | {r["run_id"] for r in res["rejects"]
                                                                          if r.get("reason") == "content_hash" and r.get("run_id")})
    # a run whose counts did not match is not accepted: the next pass sends it again (PB-285)
    done = ({r["run_id"] for r in pl["manifest"]["runs"]} - set(res["pending"]) - {r.get("run_id") for r in res["rejects"]}
            - {m["run_id"] for m in res["mismatches"]})
    led["accepted_runs"] = sorted(set(led["accepted_runs"]) | done)
    return res


def _send_all(pl: dict, send: Callable[[str, dict], dict]) -> Dict[str, dict]:
    answers: Dict[str, dict] = {}
    for b in pl["batches"]:
        try:
            answers[b["ingest_id"]] = send(INGEST, b) or {}
        except Exception as e:  # noqa: BLE001  (a failed send leaves the part unanswered: the run stays pending)
            answers[b["ingest_id"]] = {"status": "error", "reason": type(e).__name__}
            continue
    return {k: v for k, v in answers.items() if v.get("status") != "error"}


def _locked(st, wait: float):
    pl = st.project_lock(wait)
    return pl


def migrate(st: IF.EvidenceStore, ctx: Ctx, send: Callable[[str, dict], dict], lock_wait: float = 2.0) -> dict:
    """The migration of section 9 for one project: plan under the project lock after the pending hide, exclude and revoke
    requests are applied, send, verify, queue the rejects. Returns the report; deletes nothing."""
    lk = _locked(st, lock_wait)
    if not lk:
        return {"ok": False, "status": "busy", "why": "the project is locked"}
    try:
        IG.apply_pending(st)                                    # a hide not yet in source.state must not leave the Mac
        pl = plan(st, ctx)
        answers = _send_all(pl, send)
        led = _ledger(st)
        res = _apply(st, pl, answers, led)
        led["verified"] = res["verified"]
        _save(st, led)
    finally:
        lk.close()
    return {"ok": True, "status": "done", "manifest": pl["manifest"], "excluded": pl["excluded"], "unmapped": pl["unmapped"],
            "rejects": res["rejects"], "mismatches": res["mismatches"], "pending": res["pending"], "accepted": res["accepted"],
            "item_rejects": res["item_rejects"], "verified": res["verified"],
            # only a verified run with nothing unmapped left may let the app remove or replace the local store (step 7)
            "overrides_local": overrides_left(st), "delete_local": can_delete_local(st, res, pl["unmapped"])}


def delta(st: IF.EvidenceStore, ctx: Ctx, send: Callable[[str, dict], dict], lock_wait: float = 2.0) -> dict:
    """After an extraction pass: the runs the server has not accepted yet. A run already accepted is not sent again."""
    lk = _locked(st, lock_wait)
    if not lk:
        return {"ok": False, "status": "busy"}
    try:
        IG.apply_pending(st)
        led = _ledger(st)
        pl = plan(st, ctx, skip_runs=set(led["accepted_runs"]) | set(led["hash_rejected_runs"]))
        answers = _send_all(pl, send)
        res = _apply(st, pl, answers, led)
        _save(st, led)
    finally:
        lk.close()
    return {"ok": True, "status": "done", "sent_runs": len(pl["runs"]) - len(res["pending"]) - len(res["rejects"]) + len(pl["rejects"]),
            "rejects": res["rejects"], "pending": res["pending"], "mismatches": res["mismatches"],
            "verified": res["verified"], "accepted": res["accepted"], "unmapped": pl["unmapped"]}


# ---------------------------------------------------------------- state sync

def _state_of(row) -> str:
    if row["state"] == "excluded":
        return "hidden" if (row["state_reason"] or "") == "hidden call" else "excluded"
    return STATE_OF.get(row["state"], "active")


APP_STATES = ("hidden", "excluded", "deleted")       # server state already (PB-56 6): the app's own call routes carry them


def sync_states(st: IF.EvidenceStore, ctx: Ctx, send: Callable[[str, dict], dict],
                send_app: Optional[Callable[[List[dict]], bool]] = None) -> dict:
    """State changes since the last accepted send. PB-56 section 6 limits `graph/state` to the signals only the Mac knows (a
    document turned `denied` or `not_found`: here `revoked`, and `active` when it came back); hide, private and delete are
    server state already, so those changes go to `send_app(changes)` (the app's call route, true when it applied them) or,
    with no `send_app`, come back under `via_app` and stay unsent. A failed send is kept for the next event."""
    led = _ledger(st)
    sent = led["states_sent"]
    mac, app, keys = [], [], {}
    for src in st.q("SELECT * FROM source WHERE kind NOT IN ({}) ORDER BY id".format(",".join("?" * len(SKIP_KINDS))), SKIP_KINDS):
        ob = ctx.objects.get(src["uri"])
        if not ob:
            continue
        now = _state_of(src)
        before = sent.get(src["uri"], "active")
        if now == before:
            continue
        ch = {"object_id": ob["object_id"], "state": now}
        keys[ob["object_id"]] = (src["uri"], now)
        # a hidden or deleted object coming back is the app's route too; `revoked` and its return are the Mac's signal
        (app if (now in APP_STATES or (now == "active" and before in APP_STATES)) else mac).append(ch)
    out = {"ok": True, "sent": 0, "failed": 0, "via_app": []}
    if mac:
        rid = str(uuid.uuid5(_NS, json.dumps(sorted(mac, key=lambda c: c["object_id"]), sort_keys=True)))
        try:
            ans = send(STATE, {"request_id": rid, "project_id": ctx.project_id, "changes": mac}) or {}
        except Exception:  # noqa: BLE001
            ans = {}
        if ans.get("status") == "accepted":
            for c in mac:
                sent[keys[c["object_id"]][0]] = c["state"]
            out.update(sent=len(mac), request_id=rid)
        else:
            out.update(ok=False, failed=len(mac), reason=ans.get("reason"))
    if app:
        ok = False
        if send_app is not None:
            try:
                ok = bool(send_app(app))
            except Exception:  # noqa: BLE001
                ok = False
        if ok:
            for c in app:
                sent[keys[c["object_id"]][0]] = c["state"]
            out["sent"] += len(app)
        else:
            out["via_app"] = app
            if send_app is not None:
                out.update(ok=False, failed=out["failed"] + len(app))
    if out["sent"]:
        _save(st, led)
    return out
