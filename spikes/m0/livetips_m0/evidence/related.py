"""PB-53 GraphRAG G3 (S1): related evidence in call preparation (docs/specs/PB-53-g3-related-evidence-in-preparation.md).

    select(store, *, meeting, scope, as_of, taken, exclude, ...) -> block      sections 5.1-5.4, no model call
    source_ids(store, paths, *, root, stems=())                                  the one path converter (5.1)
    walk(store, roots, *, k, ...)                                                the hop walk moved from the bench (5.2 step 3)
    render(item, label)                                                          the child source's text (6.2)
    for_build(req, raw, tracker)                                                 the build's entry (4.2)
    write_snapshot(ev, sheet, base, root)                                        snapshot, ledger, write-time check (7)
    reconcile_snapshots(store)                                                   the store's writers call it (7.2)
    clean_sheet_files(base, tomb)                                                S5: facts after a revoke (16 S5)
    load_snapshot(uid, stem)                                                     G4's loader, no store open (7.3)

Behind the flag `evidence_store`: the build always imports this module (to drop the block rows a request carries)
but calls the selection only when the flag is on; with the flag off no store is opened. The store is opened
read-only (never written, never locked); the block is built from the store alone, without any route input, so its
bytes are the same on every AI route. Strings of the reason lines and the readiness lines are English here (S3 moves
them to rules/i18n with the UK texts).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import ingest as IG
from . import search as SE
from . import iface as IF
from . import store as S

RULES_DIR = Path(__file__).resolve().parents[4] / "rules"
PREP_DEFAULTS = {"chars": 12000, "chars_with_headers": 15000, "items": 20, "linked": 14, "passages": 4,
                 "topic_sentences": 6, "topics": 2, "seeds": 12, "hops": 2, "nodes": 40, "roots": 12, "frontier": 6,
                 "k": 40, "ms": 3000, "per_source": 3, "reason_chars": 160, "quote_chars": 300, "passage_chars": 900,
                 "source_chars": 100, "sentence_chars": 400, "stale_days": 3, "embed_timeout_s": 2,
                 "rerank": False, "rerank_weight": 0.9}
PARENT_ID = "s-evidence"
CHILD_PREFIX = "s-ev-"
PARENT_TITLE = "Related evidence (project memory)"
LINES = {
    "unavailable": "Project memory was not used: {reason}. The usual sources were used.",
    "empty": "Project memory is not ready yet. The usual sources were used.",
    "links_only": "Project memory has links from the task register only.",
    "partial": "Project memory covers {done} of {total} parts; older files may be missing.",
    "stale": "Project memory was last updated {when}. Newer changes are in the usual sources only.",
    "ready": "Project memory: {n} related items.",
    "scope_stale": "Kept to {client}'s own folders: the folder list changed after the last memory update.",
    "left_out": "Project memory left out: no room on this model",
    "off": "Project memory was switched off for this sheet.",
    "truncated": "Project memory stopped at its time limit; the items found so far are used.",
    "gone": "its source is no longer available",
    "not_saved": "Saved for the call: no.",
    "facts_removed": "{n} facts were removed with their source.",
    "facts_removed_one": "1 fact was removed with its source.",
}
SECTIONS = ("linked", "passages", "topics")
MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class Unavailable(Exception):
    pass


def load_prep(rules_dir: Optional[Path] = None) -> dict:
    try:
        import yaml
        r = yaml.safe_load((Path(rules_dir or RULES_DIR) / "evidence.yaml").read_text(encoding="utf-8")) or {}
        return dict(PREP_DEFAULTS, **(r.get("prep") or {}))
    except (OSError, ValueError, ImportError):
        return dict(PREP_DEFAULTS)


def sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def item_id(key: str) -> str:
    return sha16(key)


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def posix(p: str) -> str:
    """W3: a file path with forward slashes, the form of the store's root-relative uris (a no-op on macOS)."""
    return p.replace(os.sep, "/") if os.sep != "/" else p


def is_ev_row(s: dict) -> bool:
    sid = str(s.get("id") or "")
    return sid == PARENT_ID or sid.startswith(CHILD_PREFIX) or s.get("type") in ("evidence", "evidence_item")


# ---------------------------------------------------------------- paths to store sources (5.1)

def source_map(store: IF.EvidenceStore) -> List[dict]:
    return [{"id": r["id"], "uri": nfc(r["uri"]), "kind": r["kind"], "call_key": r["call_key"], "ext_id": r["ext_id"],
             "title": r["title"], "state": r["state"]} for r in store.q("SELECT * FROM source ORDER BY id")]


def _ext_id(url: str) -> Optional[str]:
    from ..sheet import sources as SRC
    g = SRC.google_link(url)
    if g:
        return g[1][:16]
    m = re.search(r"([0-9a-f]{32})", url.replace("-", ""))
    return m.group(1) if m and "notion" in url else None


def _under_root(s: dict) -> bool:
    """A store source that is a file under the project root: a file kind (or the commitments register) kept by a
    root-relative uri; never a Tracker row, a link (http, notion:, crm:, google:) or a path outside the root. A file
    name with a colon in it stays a file (the kind decides, the scheme list only guards links)."""
    uri = s["uri"] or ""
    return s["kind"] in IG.FILE_KINDS + ("register",) and bool(uri) and not uri.startswith(
        ("/", "~", "http://", "https://", "notion:", "crm:", "google:")) and not os.path.isabs(uri)   # W3: a drive path too


def source_ids(store: IF.EvidenceStore, paths: Iterable[str], *, root: str = "", stems: Iterable[str] = (),
               smap: Optional[List[dict]] = None, live_dirs: Iterable[str] = ()) -> Tuple[set, int, int]:
    """Store source ids (ints) for paths in any form the build holds: absolute, ~, relative, a folder, NFD names, a
    Google or Notion URL (by ext_id), "tracker" (the register files and the store's Tracker), and the call's stems.
    Returns (ids, unmatched paths, root_moved 0 or 1)."""
    smap = smap if smap is not None else source_map(store)
    rp_root = posix(nfc(os.path.realpath(os.path.expanduser(root)))) if root else ""
    hint = posix(nfc(store.meta("root_hint") or ""))
    moved = int(bool(rp_root and hint and rp_root != hint))
    ids, unmatched = set(), 0
    for raw in paths or ():
        raw = str(raw or "").strip()
        if not raw:
            continue
        got = set()
        if raw == "tracker":
            got = {s["id"] for s in smap if s["kind"] in ("tracker", "register")}
        elif re.match(r"^https?://", raw):
            ext = _ext_id(raw)
            got = {s["id"] for s in smap if ext and s["ext_id"] == ext} if ext else \
                {s["id"] for s in smap if s["kind"] == "web_page"}         # strict: an unticked page with no ext_id
        else:
            p = posix(nfc(os.path.realpath(os.path.expanduser(raw if os.path.isabs(os.path.expanduser(raw)) or not root
                                                              else os.path.join(root, raw)))))
            if rp_root and (p == rp_root or rp_root.startswith(p.rstrip("/") + "/")):
                # the project root (or a folder above it) is a folder too (5.1 step 4): every file source under it,
                # the ones the store keeps by a root-relative path, plus an absolute uri under the path given; never a
                # Tracker row or a link
                got = {s["id"] for s in smap if _under_root(s)}
            k = p[len(rp_root) + 1:] if rp_root and p.startswith(rp_root + "/") else p
            if k != rp_root:
                got |= {s["id"] for s in smap if k and (posix(s["uri"]) == k or posix(s["uri"]).startswith(k.rstrip("/") + "/"))}
        if got:
            ids |= got
        else:
            unmatched += 1
    for stem in stems or ():
        stem = nfc(stem)
        if not stem:
            continue
        ids |= {s["id"] for s in smap if s["call_key"] == stem or s["uri"].rsplit("/", 1)[-1].startswith(stem + ".")}
    return ids, unmatched, moved


# ---------------------------------------------------------------- readiness (8) and coverage

def coverage(store: IF.EvidenceStore) -> dict:
    r = store.one("SELECT count(*), sum(CASE WHEN rv.extract_state IN ('done','not_needed') THEN 1 ELSE 0 END)"
                  " FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.state='active' AND rv.superseded_at IS NULL")
    return {"done": int(r[1] or 0), "total": int(r[0] or 0)}


def _when(iso: str) -> str:
    try:
        d = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return "{} {}, {:02d}:{:02d}".format(MON[d.month - 1], d.day, d.hour, d.minute)
    except ValueError:
        return str(iso)


# PB-289: PRAGMA quick_check reads the whole store file (about 120 s on an 11 GB store). It runs in the background
# pass (check_integrity, at most once per INTEGRITY_MAX_AGE_H or again after a failure); a preparation only reads the
# record it leaves in meta.
INTEGRITY_KEY = "integrity_check"
INTEGRITY_MAX_AGE_H = 24


def integrity(store: IF.EvidenceStore) -> Optional[dict]:
    """The last background check {"ok", "result", "ms", "at"}, or None (never checked, or an unreadable record)."""
    try:
        rec = json.loads(store.meta(INTEGRITY_KEY) or "null")
    except ValueError:
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("ok"), bool) else None


def write_integrity(store: IF.EvidenceStore, rec: dict) -> None:
    with store.conn:
        store.set_meta(INTEGRITY_KEY, json.dumps(rec, sort_keys=True))


def integrity_due(store: IF.EvidenceStore, now: Optional[_dt.datetime] = None) -> bool:
    rec = integrity(store)
    if not rec or not rec["ok"]:
        return True
    try:
        at = _dt.datetime.fromisoformat(str(rec.get("at")).replace("Z", "+00:00"))
        return (now or _dt.datetime.now(_dt.timezone.utc)) - at >= _dt.timedelta(hours=INTEGRITY_MAX_AGE_H)
    except (TypeError, ValueError):
        return True


def check_integrity(store: IF.EvidenceStore) -> dict:
    """PRAGMA quick_check, timed: {"ok", "result" (the first line, short), "ms", "at"}. Read only; the caller writes.
    A locked or busy store (OperationalError) is raised, never recorded as a damaged one."""
    t0 = time.monotonic()
    try:
        row = store.one("PRAGMA quick_check")
        result = str(row[0]) if row else ""
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as e:
        result = "{}: {}".format(type(e).__name__, e)
    return {"ok": result.lower() == "ok", "result": result[:200], "ms": int((time.monotonic() - t0) * 1000),
            "at": S.now_utc()}


def readiness(store: IF.EvidenceStore, taken_paths: Iterable[str] = (), now: Optional[_dt.datetime] = None, prep=None) -> dict:
    """Class (empty, links_only, partial, stale, ready; partial and stale can both hold) and the parent row's lines.
    No whole-store scan (PB-289): the integrity result is the background pass's record; a store that cannot be read
    is Unavailable."""
    try:
        return _readiness(store, taken_paths, now, prep)
    except sqlite3.DatabaseError as e:
        raise Unavailable("the store could not be read ({})".format(type(e).__name__))


def _readiness(store: IF.EvidenceStore, taken_paths: Iterable[str], now: Optional[_dt.datetime], prep) -> dict:
    P = prep or load_prep()
    rec = integrity(store)
    if rec is not None and not rec["ok"]:
        raise Unavailable("the store failed its check")
    last_pass = store.meta("last_pass") or None
    active = store.one("SELECT count(*) FROM source WHERE state='active'")[0]
    out = {"class": "ready", "last_pass": last_pass, "lines": []}
    if not last_pass or not active:
        out.update({"class": "empty"})
        return out
    cov = coverage(store)
    out.update(cov)
    extract_on, on_demand = True, False
    try:
        from . import worker as W
        app = W.app_settings()
        extract_on = app.get("extract") is not False
        on_demand = app.get("mode") == "on_demand"
    except Exception:  # noqa: BLE001
        pass
    on_demand = on_demand or store.meta("ai_mode") == "on_demand"     # the app's last pass (a build has no env)
    ran = store.one("SELECT 1 FROM run WHERE kind='extract' LIMIT 1")
    classes = []
    if on_demand:
        pass        # PB-158: unread documents are the normal state (read before a preparation), not a partial memory
    elif not extract_on or not ran:
        classes.append("links_only")
    elif cov["done"] < cov["total"]:
        classes.append("partial")
    now = now or _dt.datetime.now(_dt.timezone.utc)
    try:
        lp = _dt.datetime.fromisoformat(last_pass.replace("Z", "+00:00"))
        newer = any(os.path.getmtime(p) > lp.timestamp() for p in taken_paths
                    if re.search(r"\.(notes\.md|md)$", p) and "/live/" in p.replace(os.sep, "/") and os.path.exists(p))
        if (now - lp).days >= int(P["stale_days"]) or newer:
            classes.append("stale")
    except (ValueError, OSError):
        pass
    out["class"] = classes[0] if classes else "ready"
    out["classes"] = classes or ["ready"]
    return out


def readiness_lines(rd: dict, n: int, scope: Optional[dict] = None, scope_stale: bool = False) -> List[str]:
    c = rd.get("class")
    if c in ("unavailable", "empty", "off"):
        return [LINES[c].format(reason=rd.get("reason") or "")]
    lines = []
    for k in rd.get("classes") or [c]:
        if k == "links_only":
            lines.append(LINES[k])
        elif k == "partial":
            lines.append(LINES[k].format(done=rd.get("done"), total=rd.get("total")))
        elif k == "stale":
            lines.append(LINES[k].format(when=_when(rd.get("last_pass") or "")))
    if not lines or rd.get("class") == "ready":
        lines.append(LINES["ready"].format(n=n))
    elif n:
        lines.append(LINES["ready"].format(n=n))
    if scope_stale and scope and scope.get("client"):
        lines.append(LINES["scope_stale"].format(client=str(scope["client"]).capitalize()))
    return lines


# ---------------------------------------------------------------- query vector (2 s, 5.1)

def query_vector(text: str, port: int = 11435, timeout: float = 2.0):
    if os.environ.get("LT_EVIDENCE_NO_VECTORS") == "1":
        return None
    got = IG.LoopbackEmbedder(port=port, timeout=timeout)([text])
    return got[0] if got else None


# ---------------------------------------------------------------- the hop walk (moved from the bench's hop_items)

class _Stop(Exception):
    pass


def walk(store: IF.EvidenceStore, roots: List[str], *, k: int, hops: int = 2, roots_cap: int = 6, frontier_cap: int = 6,
         keep: Optional[Callable[[dict], bool]] = None, nodes: int = 0, deadline: Optional[Callable[[], bool]] = None,
         ctx: Optional[SE.Prepared] = None, scope=None, as_of=None, exclude=(), suggestions: bool = True,
         names: Optional[dict] = None) -> Tuple[List[dict], List[dict], dict]:
    """The edges walked and the claims of entities one and two edges away from the roots, the bench's hop_items order:
    roots in order, each card's edges in entity_card's order (no same_as, nothing seen), then the new neighbours'
    claims newest first, the next frontier capped. keep drops an item before the k cut; nodes caps the cards; ms is
    a safety stop checked before every card. suggestions=False (the product) never follows a suggested edge and
    leaves out suggested claims.
    Returns (items, paths parallel to items, stats)."""
    def card(eid):
        if nodes and stats["cards"] >= nodes:
            stats["nodes_cut"] = True
            raise _Stop
        if deadline and deadline():
            stats["truncated"] = True
            raise _Stop
        stats["cards"] += 1
        c = SE.entity_card(store, eid, ctx=ctx) if ctx is not None else \
            SE.entity_card(store, eid, scope=scope, as_of=as_of, exclude=exclude)
        c = c or {}
        if names is not None and c.get("name"):
            names[eid] = c["name"]
        return c

    stats = {"cards": 0, "truncated": False, "nodes_cut": False}
    seen = set(roots)
    out, meta, took = [], [], set()

    def add(it, m):
        if not suggestions and it.get("status") == "suggestion":
            return
        if keep is None or keep(it):
            out.append(it)
            meta.append(m)
    try:
        for root in roots[:roots_cap]:
            frontier = [root]
            trail = {root: []}
            for depth in range(hops):
                nxt = []
                for eid in frontier:
                    c = card(eid)
                    for e in c.get("edges") or []:
                        other = e.get("dst") if e.get("src") == eid else e.get("src")
                        if not other or other in seen or e.get("rel") == "same_as":
                            continue
                        # spec 5.2 step 3: the product walks accepted edges only; a suggested edge is not a path,
                        # so its far end is neither reached nor marked seen (a later accepted route stays open)
                        if not suggestions and e.get("status") == "suggestion":
                            continue
                        seen.add(other)
                        nxt.append(other)
                        trail[other] = trail[eid] + [(eid, e.get("rel"), other)]
                        if e.get("id") not in took:
                            took.add(e.get("id"))
                            add(dict(e, hop=True), {"root": root, "depth": depth + 1, "path": trail[other]})
                for eid in nxt:
                    c = card(eid)
                    claims = sorted(c.get("claims") or [], key=lambda x: (x.get("said_at") or "", x["id"]), reverse=True)
                    for cl in claims:
                        add(dict(cl, hop=True), {"root": root, "depth": depth + 1, "path": trail[eid]})
                frontier = nxt[:frontier_cap]
                if len(out) >= k:
                    return out[:k], meta[:k], stats
    except _Stop:
        pass
    return out[:k], meta[:k], stats


# ---------------------------------------------------------------- seeds (5.2 step 2)

def _series(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")


def _call_label(call_key: str) -> str:
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)(?:-\d{4})?-(.+)$", call_key or "")
    if not m:
        return call_key or ""
    name = m.group(4).replace("-", " ")
    return "{} {} {}".format(MON[int(m.group(2)) - 1], int(m.group(3)), name[:1].upper() + name[1:])


def seeds(store: IF.EvidenceStore, ctx: SE.Prepared, meeting: dict, user_note: str = "", limit: int = 12) -> List[dict]:
    as_of = ctx["as_of"] or ""
    series = _series(meeting.get("title") or "")
    client = str((ctx.get("scope") or {}).get("client") or "").lower()
    stamp = (as_of or "")[:16].replace("T", "-").replace(":", "")
    out, have = [], set()

    def put(eid, name, why, kind, extra=None):
        if eid and eid not in have and len(out) < limit:
            have.add(eid)
            out.append(dict({"id": eid, "name": name, "why": why, "kind": kind}, **(extra or {})))
    # 1. open register tasks of this series or naming the client, newest first, at most 6
    seen_items, tasks = set(), []
    for it in ctx["fold"].values():
        if id(it) in seen_items or it.get("status") != "open":
            continue
        seen_items.add(id(it))
        ser = str(it.get("series") or "")
        if (series and (ser == series or series in str(it.get("call") or ""))) or (
                client and client in str(it.get("text") or "").lower()):
            tasks.append(it)
    tasks.sort(key=lambda it: (str(it.get("created") or ""), str(it.get("id"))), reverse=True)
    n = 0
    for it in tasks:
        if n >= 6 or not SE.entity_state(store, it["id"], ctx["as_of"], ctx["fold"]):
            continue
        n += 1
        owner = str(it.get("owner") or "")
        bits = "open" + (" on " + owner if owner and owner.lower() != "me" else "")
        put(it["id"], str(it.get("text") or it["id"]), bits + (", from the " + _call_label(it.get("call")) if it.get("call") else ""),
            "task", {"ids": list(it.get("ids") or [it["id"]])})
    # 2. decisions and risks carried by the last 3 calls of the series, at most 4
    keys = [r[0] for r in store.q("SELECT DISTINCT call_key FROM source WHERE call_key IS NOT NULL AND call_key<>''"
                                  " ORDER BY call_key DESC") if r[0][16:] == series and r[0][:15] < stamp][:3]
    n = 0
    if keys:
        for r in store.q("SELECT DISTINCT e.id, s.call_key FROM entity e JOIN entity_rev er ON er.entity_id=e.id JOIN revision rv"
                         " ON rv.id=er.revision_id JOIN source s ON s.id=rv.source_id JOIN _src x ON x.id=s.id AND x.cls='pass'"
                         " JOIN _ent v ON v.id=e.id"
                         " WHERE e.type IN ('decision','risk') AND s.call_key IN (SELECT value FROM json_each(?))"
                         " AND rv.valid_from<=? AND (rv.valid_to IS NULL OR rv.valid_to>?) ORDER BY s.call_key DESC, e.id",
                         (json.dumps(keys), as_of or "9999", as_of or "9999")):
            st = SE.entity_state(store, r["id"], ctx["as_of"], ctx["fold"])
            if n >= 4 or not st or st.get("status") == "superseded":
                continue
            n += 1
            put(r["id"], st.get("name") or r["id"], "Decision from the " + _call_label(r["call_key"]), "decision",
                {"call": r["call_key"]})
    # 3. people on the invite through visible aliases, at most 2
    n = 0
    for p in meeting.get("theirs") or []:
        name = str((p or {}).get("name") if isinstance(p, dict) else p or "").strip()
        if not name or n >= 2:
            continue
        for r in store.q("SELECT DISTINCT a.entity_id FROM alias a JOIN _ent v ON v.id=a.entity_id JOIN entity e"
                         " ON e.id=a.entity_id WHERE e.type='person' AND a.alias_norm IN (?, ?) ORDER BY a.entity_id",
                         (S.norm_alias(name), S.norm_alias(name.split()[0]))):
            if SE.entity_state(store, r[0], ctx["as_of"], ctx["fold"]):
                n += 1
                put(r[0], name.split()[0], name.split()[0] + " is on the invite", "person")
                break
    # 4. entities whose visible alias occurs in the title, the agenda or the note
    text = " ".join([meeting.get("title") or ""] + list(meeting.get("agenda") or []) + [user_note or ""])
    qn = " " + S.norm_alias(" ".join(SE.WORD.findall(text))) + " "
    for r in store.q("SELECT DISTINCT a.entity_id, a.alias_norm, a.origin FROM alias a JOIN _ent v ON v.id=a.entity_id"
                     " ORDER BY a.entity_id, a.alias_norm"):
        an = " " + " ".join(SE.WORD.findall(r["alias_norm"])) + " "
        if len(an.strip()) < 3 or an not in qn or r["entity_id"] in have:
            continue
        if SE._alias_ok(store, r["alias_norm"], r["origin"], r["entity_id"], ctx["fold"]):
            st = SE.entity_state(store, r["entity_id"], ctx["as_of"], ctx["fold"])
            if st:
                put(r["entity_id"], st.get("name") or r["entity_id"], "named in the call", "alias")
    return out


# ---------------------------------------------------------------- keys, taken, ranking, rendering

def item_key(it: dict, store: IF.EvidenceStore) -> str:
    k = it.get("kind")
    if k == "claim":
        return "claim:" + str(it.get("nkey"))
    if k == "edge":
        return "edge:{}|{}|{}|{}".format(it.get("src"), it.get("rel"), it.get("dst"), it.get("modality"))
    if k == "snippet":
        return "snippet:{}:{}".format(it.get("source"), sha16(it.get("text") or ""))
    if k == "topic":
        keys = []
        for c in it.get("cites") or []:
            if c["kind"] == "claim":
                r = store.one("SELECT nkey FROM claim WHERE id=?", (c["id"],))
                keys.append("claim:" + (r[0] if r else ""))
            else:
                r = store.one("SELECT src_id, rel, dst_id, modality FROM edge WHERE id=?", (c["id"],))
                keys.append("edge:" + ("|".join(r) if r else ""))
        return "topic:" + sha16((it.get("text") or "") + "\n" + "\n".join(sorted(keys)))
    return "{}:{}".format(k, it.get("id"))


def _quotes(it: dict) -> List[dict]:
    if it.get("kind") == "snippet":
        return [{"source_id": (it.get("source_ids") or [None])[0], "locator": it.get("locator") or {},
                 "skind": it.get("skind")}]
    return list(it.get("quotes") or [])


def taken_test(taken_ids: set, taken_tasks: set, fold: Dict[str, dict]) -> Callable[[dict], bool]:
    """keep(item): True when the item has a passing quote preparation does not already carry (5.2 step 6)."""
    def quote_taken(q):
        if q.get("source_id") in taken_ids:
            return True
        ev = (q.get("locator") or {}).get("event_id")
        if ev and taken_tasks:
            it = fold.get(str(ev))
            ids = set(it.get("ids") or [it.get("id")]) if it else {str(ev)}
            return bool(ids & taken_tasks)
        return False

    def keep(it):
        qs = _quotes(it)
        return not qs or not all(quote_taken(q) for q in qs)
    keep.quote_taken = quote_taken      # type: ignore[attr-defined]  the kept item shows only its untaken quotes
    return keep


def _date(iso: Optional[str], year: bool = True) -> str:
    try:
        d = _dt.date.fromisoformat(str(iso)[:10])
        return "{} {}{}".format(MON[d.month - 1], d.day, " " + str(d.year) if year else "")
    except ValueError:
        return ""


def _cut(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _cut_lines(text: str, n: int) -> str:
    text = str(text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n]
    return cut[:cut.rfind("\n")].rstrip() if "\n" in cut else cut.rstrip()


def _lines(loc: dict) -> str:
    ln = (loc or {}).get("lines")
    return ", lines {}-{}".format(ln[0], ln[1]) if isinstance(ln, list) and len(ln) == 2 else ""


def _suffix(it: dict) -> str:
    out = []
    if it.get("modality") == "proposal":
        out.append("proposal only")
    if it.get("modality") == "expectation":
        out.append("expected, not agreed")
    if it.get("derived_only"):
        out.append("from notes only")
    if int(it.get("confirmations") or 0) >= 2:
        out.append("said in 2 sources")
    return ("; " + "; ".join(out)) if out else ""


def reason_line(it: dict, seeds_by: dict, names: dict, P: dict) -> str:
    via = it["via"]
    if via == "topic":
        r = "AI summary of the topic {}, written from {} facts. Not evidence.".format(
            it.get("topic_label") or "this call", len(it.get("cites") or []))
        return _cut(r, P["reason_chars"])
    if via == "seed":
        sd = seeds_by.get(it["root"]) or {}
        if sd.get("kind") == "decision":
            r = sd.get("why") or "Decision of the series"
        elif sd.get("kind") == "person":
            r = "{}; said by {} on {}".format(sd.get("why"), sd.get("name"), _date(it.get("said_at"), False))
        else:
            r = "About {} ({})".format(sd.get("name"), sd.get("why")) if sd.get("why") else "About " + str(sd.get("name"))
    elif via in ("hop1", "hop2"):
        sd = seeds_by.get(it["root"]) or {}
        steps = [names.get(it["root"]) or sd.get("name") or it["root"]]
        for _a, rel, b in it.get("path") or []:
            steps += [rel, names.get(b) or b]
        short = (sd.get("why") or "").split(",")[0]
        r = "Linked to {}{} through: {}".format(sd.get("name"), " (" + short + ")" if short else "", " -> ".join(steps))
    elif it.get("matched"):
        r = "Matches the call: " + ", ".join(it["matched"][:6])
    elif it.get("by_vector"):
        r = "Close in meaning to the call topic"
    else:
        r = "Matches the call"
    return _cut(r + _suffix(it), P["reason_chars"])


def render(it: dict, label: str, P: dict) -> str:
    """The child source's text, the bytes the model sees (6.2)."""
    head = "[{}] {}".format(label, it["reason"])
    if it["kind"] == "topic":
        refs = ", ".join(it.get("frefs") or [])
        return (head + "\n" + _cut(it.get("text"), P["sentence_chars"]) + " (AI summary, not evidence"
                + ("; cites " + refs if refs else "") + ")")
    if it["kind"] == "snippet":
        body = _cut_lines(it.get("text"), P["passage_chars"])
        loc = it.get("locator") or {}
    else:
        q = (it.get("quotes") or [{}])[0]
        body = '"{}" ({})'.format(_cut(q.get("quote"), P["quote_chars"]), it.get("modality") or "statement")
        loc = q.get("locator") or {}
    src = "{}, {}, {}{}".format(it.get("src_title") or "", _date(it.get("said_at")), it.get("uri") or "", _lines(loc))
    return head + "\n" + body + "\n" + _cut(src, P["source_chars"])


def child_row(it: dict, text: str) -> dict:
    title = "Project memory: {}{}".format(it.get("src_title") or it.get("uri") or "", (", " + _date(it.get("said_at")))
                                          if it.get("said_at") else "")
    row = {"id": CHILD_PREFIX + it["item_id"], "type": "evidence_item", "title": title[:80], "text": text, "auto": True,
           "parent": PARENT_ID, "reason": it["reason"], "why": ["related evidence", it["reason"]],
           "item_id": it["item_id"], "item_kind": it["kind"]}
    if it.get("said_at"):
        row["modified_at"] = str(it["said_at"])[:10]
        row["said_at"] = it["said_at"]
    return row


def _score(it: dict, as_of: Optional[str], text_max: float) -> float:
    via = it["via"]
    if via == "topic":
        return 0.5
    s = {"seed": 3.0, "hop1": 2.0, "hop2": 1.0}.get(via, 0.0)
    if via == "text" and text_max > 0:
        s += max(0.0, float(it.get("score") or 0.0)) / text_max
    if it.get("modality") == "confirmation" and int(it.get("confirmations") or 0) >= 1:
        s += 1.0
    if int(it.get("confirmations") or 0) >= 2:
        s += 0.5
    try:
        days = (_dt.date.fromisoformat(str(as_of)[:10]) - _dt.date.fromisoformat(str(it.get("said_at"))[:10])).days
        s += 1.0 if days <= 14 else 0.5 if days <= 60 else 0.0
    except ValueError:
        pass
    if it.get("open"):
        s += 1.0
    if it.get("derived_only"):
        s -= 1.0
    return round(s, 6)


# ---------------------------------------------------------------- select (5.2)

def select(store: Optional[IF.EvidenceStore], *, meeting: dict, scope: Optional[dict], as_of, taken: Optional[dict] = None,
           exclude: Iterable[str] = (), exclude_items: Iterable[str] = (), user_note: str = "", vectors: bool = True,
           parts: Optional[tuple] = None, prep: Optional[dict] = None, root: str = "", stems: Iterable[str] = (),
           now: Optional[_dt.datetime] = None, embed_port: int = 11435, rerank: Optional[bool] = None) -> dict:
    """The related evidence block for one call. Read-only; no model call; no route input. rerank: None follows
    prep.rerank; True or False is the request's setting (PB-150, rerank.py)."""
    P = dict(prep or load_prep())
    t0 = time.monotonic()
    ms = int(P["ms"] or 0)
    # PB-289: `ms` is the time of the ranked part (seeds, walk, search, topics) and starts once the store is ready
    # (readiness, the source map, prepared). prepared() cannot stop half way, and on a big store it took most of the
    # 3 s (2.8 s on a cold 3 GB store), so a clock started before it found 0 items. setup_ms tells the setup's time.
    t1 = [t0]
    deadline = (lambda: (time.monotonic() - t1[0]) * 1000 > ms) if ms > 0 else None
    taken = taken or {}
    block = {"items": [], "vectors": False, "truncated": False, "counts": {}, "readiness": {"class": "ready"},
             "scope_stale": False}
    as_of = S.utc(as_of) if as_of else None
    try:
        if store is None:
            raise Unavailable("no project memory for this project")
        rd = readiness(store, taken.get("paths") or (), now, P)
    except (Unavailable, S.Refused) as e:
        block["readiness"] = {"class": "unavailable", "reason": str(e)}
        return block
    except Exception as e:  # noqa: BLE001  a corrupt file, a schema error: the build goes on
        block["readiness"] = {"class": "unavailable", "reason": "the store could not be read ({})".format(type(e).__name__)}
        return block
    block["readiness"] = rd
    if rd["class"] == "empty":
        return block
    smap = source_map(store)
    titles = {s["id"]: s["title"] or s["uri"] for s in smap}
    uris = {s["id"]: s["uri"] for s in smap}
    taken_ids, n_tu, moved = source_ids(store, taken.get("paths") or (), root=root, smap=smap,
                                        stems=taken.get("stems") or ())
    excl_ids, n_eu, _m = source_ids(store, exclude, root=root, stems=stems, smap=smap)
    block["counts"].update(taken_unmatched=n_tu, exclude_unmatched=n_eu, root_moved=moved, taken_sources=len(taken_ids),
                           excluded_sources=len(excl_ids))
    ctx = SE.prepared(store, scope, as_of, sorted(excl_ids), topics=not tuple(parts or ()) == ("text",))
    block["counts"]["prepared"] = 1
    t1[0] = time.monotonic()
    block["counts"]["setup_ms"] = round((t1[0] - t0) * 1000, 1)
    block["scope_stale"] = ctx["stale"]
    keep0 = taken_test(taken_ids, set(taken.get("tasks") or ()), ctx["fold"])
    dropped: Dict[str, List[int]] = {}

    def keep(it):
        # PB-53 G3 S4 (12.5 step 2): the same test; an item it drops (in the walk, the search or below) is recorded
        # once with the taken store sources it rests on, so the measure log can count "taken but not packed"
        ok = keep0(it)
        if not ok:
            try:
                k = item_key(it, store)
            except Exception:  # noqa: BLE001  a key that cannot be made: the item is still dropped, only not counted
                return ok
            dropped.setdefault(k, sorted({q.get("source_id") for q in _quotes(it) if q.get("source_id") in taken_ids}))
        return ok
    keep.quote_taken = keep0.quote_taken        # type: ignore[attr-defined]
    block["_taken_src"] = dropped               # private: never in the counts the preview returns, never in a file
    cands: List[dict] = []
    names: Dict[str, str] = {}
    sd: List[dict] = []
    text_only = tuple(parts or ()) == ("text",)
    if not text_only:
        sd = seeds(store, ctx, meeting, user_note, int(P["seeds"]))
        cards = {"n": 0}
        for s in sd:
            if (P["nodes"] and cards["n"] >= int(P["nodes"])) or (deadline and deadline()):
                block["truncated"] = bool(deadline and deadline())
                break
            cards["n"] += 1
            c = SE.entity_card(store, s["id"], ctx=ctx) or {}
            names[s["id"]] = c.get("name") or s["name"]
            for cl in c.get("claims") or []:
                if cl.get("status") == "suggestion":
                    continue
                cands.append(dict(cl, via="seed", root=s["id"], path=[], open=s.get("kind") == "task"))
        # walk roots (PB-53-S2B): the people on the invite first, then the other seeds in seed order; the call is with
        # them, and a series' own tasks are mostly in the Tracker already. Only the walk's order changes: the seeds,
        # their claims and the topic query keep the order of 5.2 step 2. roots = seeds, so every seed is walked.
        roots = [s["id"] for s in sd if s.get("kind") == "person"] + [s["id"] for s in sd if s.get("kind") != "person"]
        hop, meta, stats = walk(store, roots, k=10 ** 6, hops=int(P["hops"]), roots_cap=int(P["roots"]),
                                frontier_cap=int(P["frontier"]), keep=keep,
                                nodes=max(1, int(P["nodes"]) - cards["n"]) if P["nodes"] else 0,
                                deadline=deadline, ctx=ctx, suggestions=False, names=names)
        block["truncated"] = block["truncated"] or stats["truncated"]
        block["counts"]["cards"] = cards["n"] + stats["cards"]
        for it, m in zip(hop, meta):
            cands.append(dict(it, via="hop1" if m["depth"] == 1 else "hop2", root=m["root"], path=m["path"]))
    # text search (step 4): the call's words (and the seed names for C); taken items leave before the cut
    query = " ".join([meeting.get("title") or ""] + list(meeting.get("agenda") or []) + [user_note or ""]
                     + ([s["name"] for s in sd] if not text_only else []))
    qvec = None
    if vectors and query.strip():
        qvec = query_vector(query, embed_port, float(P["embed_timeout_s"]))
    block["vectors"] = qvec is not None
    left = max(1, int(ms - (time.monotonic() - t1[0]) * 1000)) if ms > 0 else 0
    res = SE.search(store, query, kinds=("snippet",) if text_only else ("snippet", "claim", "edge"), mode="prep",
                    budget=SE.Budget(k=int(P["k"]), chars=0, ms=left), keep=keep, query_vec=qvec, ctx=ctx)
    block["counts"]["hits_taken"] = res.get("taken_dropped", 0)
    words = [w.lower() for w in SE.WORD.findall(query) if w.lower() not in SE.STOP and len(w) > 2]
    for it in res["items"]:
        low = (it.get("text") or "").lower() + " " + " ".join((q.get("quote") or "").lower() for q in it.get("quotes") or [])
        matched = list(dict.fromkeys(w for w in words if w in low))
        if not matched and it.get("subject_name"):
            matched = [str(it["subject_name"])]         # found through an entity the call names
        cands.append(dict(it, via="text", root=None, path=[], matched=matched,
                          by_vector=not matched and qvec is not None))
    # over `ms` inside the search or before the topics: the ranked part is kept and the block says so (5.4)
    if deadline and deadline():
        block["truncated"] = True
    # topics (step 5)
    if not text_only and sd and not block["truncated"]:
        g = SE.ask_global(store, " ".join(s["name"] for s in sd[:3]), ctx=ctx, max_topics=int(P["topics"]))
        for t in g.get("topics") or []:
            fref: Dict[tuple, str] = {}         # 6.2: the topic's facts as ordinal refs f1, f2, ... (never row ids)
            for sent in t.get("sentences") or []:
                for c in sent.get("cites") or []:
                    fref.setdefault((c.get("kind"), c.get("id")), "f{}".format(len(fref) + 1))
            for sent in t.get("sentences") or []:
                refs = [fref[(c.get("kind"), c.get("id"))] for c in sent.get("cites") or []]
                cands.append(dict(sent, via="topic", root=None, path=[], topic_label=t.get("label"), modality=None,
                                  frefs=refs))
    # one item per key, first (best route) wins; drop taken and unticked items (step 6)
    xitems = {str(x) for x in exclude_items or ()}
    seen, items = set(), []
    for it in cands:
        if it.get("kind") != "topic" and not _quotes(it):
            continue                    # every item carries a quote and a locator
        if it.get("kind") in ("claim", "edge") and not it.get("quotes"):
            continue
        key = item_key(it, store)
        if key in seen:
            continue
        seen.add(key)
        if it.get("kind") != "topic" and not keep(it):
            block["counts"]["taken_dropped"] = block["counts"].get("taken_dropped", 0) + 1
            continue
        it = dict(it, item_key=key, item_id=item_id(key))
        if it["item_id"] in xitems:
            it["unticked"] = True       # never shown; cut still counts its text, so a same-text copy does not come back
        if it.get("kind") in ("claim", "edge"):
            # a kept fact never shows a quote preparation already carries: the taken quotes go, so the source line,
            # the per-source count and the snapshot follow the first untaken one (5.2 step 6)
            qs = [q for q in it["quotes"] if not keep.quote_taken(q)]
            if len(qs) != len(it["quotes"]):
                it["quotes"] = qs
                it["said_at"] = qs[0].get("said_at") or it.get("said_at")
        q0 = _quotes(it)[0] if it.get("kind") != "topic" else {}
        sid = q0.get("source_id")
        it["source_id"] = sid
        it["src_title"] = titles.get(sid) or it.get("title") or ""
        it["uri"] = uris.get(sid) or it.get("source") or ""
        it["derived_only"] = it.get("kind") != "topic" and (
            it.get("origin") == "derived" if it.get("kind") == "snippet" else int(it.get("confirmations") or 0) == 0)
        if it.get("kind") == "claim" and it.get("predicate") == "status" and str(it.get("value")).lower() == "open":
            it["open"] = True
        items.append(it)
    tmax = max([float(i.get("score") or 0) for i in items if i["via"] == "text" and not i.get("unticked")] + [0.0])
    for it in items:
        it["section"] = "topics" if it["via"] == "topic" else "passages" if it["kind"] == "snippet" else "linked"
        it["rank"] = _score(it, as_of, tmax)
        it["reason"] = reason_line(it, {s["id"]: s for s in sd}, names, P)
    items.sort(key=lambda i: (-i["rank"], "".join(chr(0x10FFFF - ord(c)) for c in str(i.get("said_at") or "")),
                              i["item_key"]))
    # PB-150: the optional rerank by the call's query vector (preparation only, local, silent fallback), before the cut
    if (P.get("rerank") is True) if rerank is None else bool(rerank):
        from . import rerank as RR
        items, info = RR.apply(store, items, qvec, P)
        block["rerank"] = info
    else:
        block["rerank"] = {"used": False, "why": "off"}
    block["items"] = cut(items, P, text_only)
    block["counts"]["selection_ms"] = round((time.monotonic() - t0) * 1000, 1)
    block["_seeds"], block["_names"], block["_budget"] = sd, names, P     # for the snapshot (7.1), never in a file as is
    block["_fold"], block["_as_of"] = ctx["fold"], ctx["as_of"]
    return block


def cut(items: List[dict], P: dict, text_only: bool = False) -> List[dict]:
    """The binding cut (5.4): section limits, at most per_source items per store source, at most `items` items,
    `chars` of item text and `chars_with_headers` through source_block(); topics never above a fact."""
    from ..sheet import prompt as PR
    lim = {"linked": int(P["linked"]), "passages": int(P["passages"]), "topics": int(P["topic_sentences"])}
    if text_only:
        lim = {"passages": int(P["items"])}
    used = {k: 0 for k in SECTIONS}
    per_src: Dict = {}
    topics_seen: set = set()
    # PB-53-S2B: rows of one source that render to the same text (two claims of one task, its due date and its owner,
    # on one quoted line with the same reason; or a claim and an edge on one line) are one item for the PM: the first
    # in rank order stays, a copy takes no place in any limit. An item the PM unticked is never shown, and its text
    # counts as shown from the start, so a same-text copy under another item_id does not bring it back (PM edits win).
    shown: set = {(it["source_id"], render(it, "E99", P)) for it in items
                  if it.get("unticked") and it.get("source_id") is not None}
    chars = hchars = 0
    out = []
    for it in sorted(items, key=lambda i: (i["section"] == "topics",)):     # stable: facts before topic sentences
        if it.get("unticked"):
            continue
        sec = it["section"]
        if used.get(sec, 0) >= lim.get(sec, 0) or len(out) >= int(P["items"]):
            continue
        if sec == "topics" and it.get("topic") not in topics_seen and len(topics_seen) >= int(P["topics"]):
            continue
        text = render(it, "E99", P)
        if it.get("source_id") is not None and (it["source_id"], text) in shown:
            continue
        if it.get("source_id") is not None and per_src.get(it["source_id"], 0) >= int(P["per_source"]):
            continue
        row = child_row(it, text)
        h = len(PR.source_block(row, text))
        if (int(P["chars"]) > 0 and chars + len(text) > int(P["chars"])) or (
                int(P["chars_with_headers"]) > 0 and hchars + h > int(P["chars_with_headers"])):   # <= 0: no limit
            continue
        chars += len(text)
        hchars += h
        used[sec] = used.get(sec, 0) + 1
        if it.get("source_id") is not None:
            per_src[it["source_id"]] = per_src.get(it["source_id"], 0) + 1
            shown.add((it["source_id"], text))
        if sec == "topics":
            topics_seen.add(it.get("topic"))
        out.append(it)
    order = {s: i for i, s in enumerate(SECTIONS)}
    out.sort(key=lambda i: order[i["section"]])          # stable within a section: rank order
    for n, it in enumerate(out, 1):
        it["n"] = "E{}".format(n)
        it["text_rendered"] = render(it, it["n"], P)
    return out


def children(block: dict) -> List[dict]:
    return [child_row(it, it["text_rendered"]) for it in block.get("items") or []]


# ---------------------------------------------------------------- the build's entry (4.2)

def _request_fields(req: dict, notes: List[str]) -> dict:
    ev = req.get("evidence")
    if ev is None:
        return {"off": False, "exclude_paths": [], "exclude_items": []}
    if not isinstance(ev, dict):
        notes.append("Project memory: the request's evidence field was not understood and was ignored.")
        return {"off": False, "exclude_paths": [], "exclude_items": []}
    out = {"off": ev.get("off") is True}
    bad = 0
    for k in ("exclude_paths", "exclude_items"):
        v = ev.get(k) or []
        if not isinstance(v, list):
            bad += 1
            v = []
        good = [str(x) for x in v if isinstance(x, str) and x.strip()]
        bad += len(v) - len(good)
        out[k] = good
    if bad:
        notes.append("Project memory: {} value(s) of the request's evidence field were not understood and were ignored."
                     .format(bad))
    return out


def call_stem(req: dict) -> str:
    from ..sheet import build as B
    b = os.path.basename(B.base_of(req))
    return b[len("prep-"):] if b.startswith("prep-") else b


LINK_TYPES = ("gdoc", "gsheet", "gslides", "drive_file", "notion", "web")


def build_inputs(req: dict, raw: List[dict], tracker: Optional[dict]) -> dict:
    """What select needs from the build, route-free: meeting, scope, as_of, taken (paths and tasks), exclude, stems."""
    from ..sheet import sources as SRC
    # a folder gives its window; a file read by some sections only (PB-101 custom blocks) is not taken whole
    paths = [os.path.expanduser(s["path"]) for s in raw
             if s.get("path") and not s.get("sections") and not os.path.isdir(os.path.expanduser(s["path"]))]
    paths += SRC.folder_taken(raw, req)
    # a link the build reads (Google, Notion, web) is taken too: its local copy (_notion/..., live/google/...) matches
    # by ext_id in source_ids, so the block never repeats a page preparation already carries
    paths += [s.get("uri") or s.get("url") for s in raw if s.get("type") in LINK_TYPES and not s.get("sections")
              and (s.get("uri") or s.get("url"))]
    # an earlier call of the series is taken whole: its notes and its transcript carry the same call
    tstems = sorted({re.sub(r"(\.app)?(\.notes|\.named)?\.md$", "", os.path.basename(s["path"]))
                     for s in raw if s.get("type") == "prev_call" and s.get("path")})
    tasks = set()
    for x in ((tracker or {}).get("on_me") or []) + ((tracker or {}).get("waiting") or []):
        tasks |= {str(i) for i in x.get("ids") or []}
    m = req.get("meeting") or {}
    theirs = (req.get("participants") or {}).get("theirs") or []
    agenda = m.get("agenda") or req.get("agenda") or []
    agenda = [str(a) for a in agenda] if isinstance(agenda, list) else [str(agenda)]
    return {"meeting": {"title": m.get("title") or req.get("title") or "", "start": m.get("start"), "theirs": theirs,
                        "agenda": agenda},
            "scope": req.get("_client_scope"), "as_of": m.get("start"), "taken": {"paths": paths, "tasks": sorted(tasks), "stems": tstems},
            "user_note": req.get("instructions") or "", "stems": [call_stem(req)],
            "root": os.path.expanduser((req.get("project") or {}).get("root") or req.get("root") or "")}


def store_file(req: dict) -> str:
    """The store file of the request's project ("" when the request names none)."""
    ev = req.get("evidence") if isinstance(req.get("evidence"), dict) else {}
    uid = (req.get("project") or {}).get("evidence_uid") or ev.get("uid") or ""
    try:
        return str(ev.get("store") or (str(S.store_path(uid)) if uid else ""))
    except S.Refused:
        return ""


def open_store(req: dict) -> Optional[IF.EvidenceStore]:
    path = store_file(req)
    if not path:
        return None
    return IF.open_store(path=path, readonly=True)


def for_build(req: dict, raw: List[dict], tracker: Optional[dict], notes: List[str]) -> dict:
    """The block for one build: {"block", "children", "parent", "snapshot", "store_path"}; never raises (a failure
    is `unavailable`)."""
    fields = _request_fields(req, notes)
    if fields["off"]:
        block = {"items": [], "readiness": {"class": "off"}}
        return {"block": block, "children": [], "parent": parent_row([], {"class": "off"}, False, None),
                "snapshot": snapshot_doc(None, block, req), "store_path": store_file(req)}
    st = None
    try:
        inp = build_inputs(req, raw, tracker)
        try:
            st = open_store(req)
        except S.Refused as e:
            raise Unavailable(str(e))
        feats = req.get("features") if isinstance(req.get("features"), dict) else {}
        rr = feats.get("evidence_rerank")       # PB-150: the request's setting wins over prep.rerank when it is a bool
        block = select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                       exclude=fields["exclude_paths"], exclude_items=fields["exclude_items"], user_note=inp["user_note"],
                       root=inp["root"], stems=inp["stems"], rerank=rr if isinstance(rr, bool) else None)
    except Unavailable as e:
        block = {"items": [], "readiness": {"class": "unavailable", "reason": str(e)}}
    except Exception as e:  # noqa: BLE001  selection never fails the build
        block = {"items": [], "readiness": {"class": "unavailable", "reason": "selection failed ({})".format(type(e).__name__)}}
    snap = None
    try:
        snap = snapshot_doc(st if block.get("items") or block.get("_seeds") else None, block, req)
    except Exception:  # noqa: BLE001  a snapshot that cannot be assembled: the block is not used (strict)
        block = {"items": [], "readiness": {"class": "unavailable", "reason": "the snapshot could not be written"}}
        snap = snapshot_doc(None, block, req)
    finally:
        if st is not None:
            st.close()
    kids = children(block)
    return {"block": block, "children": kids, "parent": None, "snapshot": snap, "store_path": store_file(req)}


def parent_row(kids: List[dict], rd: dict, left_out: bool, block: Optional[dict], scope=None,
               saved: bool = True) -> dict:
    lines = readiness_lines(rd, len(kids), scope, bool((block or {}).get("scope_stale")))
    if left_out:
        lines.append(LINES["left_out"])
    if (block or {}).get("truncated"):
        lines.append(LINES["truncated"])
    if not saved:                       # the snapshot write failed (section 13): G4 runs as today
        lines.append(LINES["not_saved"])
    return {"id": PARENT_ID, "type": "evidence", "title": PARENT_TITLE, "auto": True, "access": "ok",
            "used": "full" if kids and not left_out else "not_used", "reason": " ".join(lines),
            "why": ["related evidence"], "readiness": rd.get("class")}


# ---------------------------------------------------------------- snapshot, ledger, reconcile, loader (7)
#
# <support>/evidence/snapshots/<uid>/<stem>.evidence.json   the latest build's items, replaced whole (7.1, 7.2)
# <support>/evidence/ledger/<uid>/<stem>.json               which store sources each s-ev row rests on (7.5)
# Both are rewritten only by the rules of 7.4 (remove, never add); the reconcile reads the store's state, the loader
# and the write-time check also every line of the state-request log (strict).

SNAP_SCHEMA = "pacenote.evidence.snapshot/1"
LEDGER_SCHEMA = "pacenote.evidence.ledger/1"
SNAP_LIMITS = {"rests_on": 5, "cards": 12, "aliases": 8, "card_claims": 5, "quotes": 3}
SNAP_MAX_BYTES = 64 * 1024
SNAP_DAYS = 30
SEALED = ("seeds", "sources", "items", "cards", "removed")
WHY = {"excluded": "hidden call", "revoked": "no longer shared", "deleted": "file deleted", "forgotten": "deleted call",
       "unknown": "source no longer available", "rejected": "you rejected it"}


def snap_dir(store_path) -> Path:
    p = Path(store_path)
    return p.parent / "snapshots" / p.stem


def ledger_dir(store_path) -> Path:
    p = Path(store_path)
    return p.parent / "ledger" / p.stem


def snap_lock(store_path, timeout: float = 10.0):
    """The snapshot folder's lock (taken after the project lock, never before it, 7.2)."""
    d = snap_dir(store_path)
    d.mkdir(parents=True, exist_ok=True)
    return S._flock(d / ".lock", timeout)


def _canon(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def seal(doc: dict) -> dict:
    doc["sha256"] = hashlib.sha256(_canon({k: doc.get(k) for k in SEALED}).encode("utf-8")).hexdigest()
    return doc


def _write_private(path: Path, obj) -> None:
    """Mode 0600, a temp file in the same folder renamed over the target."""
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".", suffix=".part")
    try:
        if hasattr(os, "fchmod"):          # Windows has none; mkstemp makes the file private there too
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Optional[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


# -- assembly (in the build, while the store is open and the prepared context of select is on its connection)

def _uris(store: IF.EvidenceStore, sql: str, args: tuple, cap: int) -> List[str]:
    """Uris of passing sources (this request's _src), newest first, at most cap."""
    rows = store.q("SELECT s.uri, max(coalesce(rv.valid_from, s.first_seen)) AS t FROM source s JOIN _src x ON x.id=s.id"
                   " AND x.cls='pass' LEFT JOIN revision rv ON rv.source_id=s.id WHERE s.id IN (" + sql + ")"
                   " GROUP BY s.uri ORDER BY t DESC, s.uri LIMIT ?", args + (cap,))
    return [nfc(r[0]) for r in rows]


_EV_SRC = ("SELECT rv.source_id FROM evidence ev JOIN snippet sn ON sn.id=ev.snippet_id JOIN revision rv"
           " ON rv.id=sn.revision_id")


def _entity_uris(store: IF.EvidenceStore, eid: str, cap: int) -> List[str]:
    """The sources an entity's name can be read from: where it was seen, its aliases were seen, or its facts are said."""
    sql = ("SELECT source_id FROM entity_source WHERE entity_id=?"
           " UNION SELECT rv.source_id FROM entity_rev er JOIN revision rv ON rv.id=er.revision_id WHERE er.entity_id=?"
           " UNION SELECT rv.source_id FROM alias_seen a JOIN snippet sn ON sn.id=a.snippet_id JOIN revision rv"
           " ON rv.id=sn.revision_id WHERE a.entity_id=?"
           " UNION " + _EV_SRC + " JOIN claim cl ON ev.target='claim' AND cl.id=ev.target_id WHERE cl.subject_id=?"
           " UNION " + _EV_SRC + " JOIN edge e ON ev.target='edge' AND e.id=ev.target_id WHERE e.src_id=? OR e.dst_id=?")
    return _uris(store, sql, (eid,) * 6, cap)


def _alias_uris(store: IF.EvidenceStore, eid: str, alias_norm: str, cap: int) -> List[str]:
    sql = ("SELECT rv.source_id FROM alias_seen a JOIN snippet sn ON sn.id=a.snippet_id JOIN revision rv"
           " ON rv.id=sn.revision_id WHERE a.entity_id=? AND a.alias_norm=?")
    return _uris(store, sql, (eid, alias_norm), cap)


def _edge_uris(store: IF.EvidenceStore, a: str, rel: str, b: str, cap: int) -> List[str]:
    sql = (_EV_SRC + " JOIN edge e ON ev.target='edge' AND e.id=ev.target_id WHERE e.rel=?"
           " AND ((e.src_id=? AND e.dst_id=?) OR (e.src_id=? AND e.dst_id=?))")
    return _uris(store, sql, (rel, a, b, b, a), cap)


def _cite_uris(store: IF.EvidenceStore, cites: List[dict], cap: int) -> List[str]:
    ids = [[c.get("kind"), int(c.get("id") or 0)] for c in cites or []]
    if not ids:
        return []
    sql = (_EV_SRC + " WHERE EXISTS (SELECT 1 FROM json_each(?) j WHERE json_extract(j.value, '$[0]')=ev.target"
           " AND json_extract(j.value, '$[1]')=ev.target_id)")
    return _uris(store, sql, (json.dumps(ids),), cap)


def override_keys(it: dict) -> List[List[str]]:
    """The (target, target_key) pairs a PM rejection of this item would use (search.py, pm_override)."""
    if it.get("kind") == "claim" and it.get("nkey"):
        return [["claim", str(it["nkey"])]]
    if it.get("kind") == "edge":
        return [["edge", "{}|{}|{}|{}".format(it.get("src"), it.get("rel"), it.get("dst"), it.get("modality"))]]
    return []


def _snap_quotes(it: dict, rev_of: Dict[int, Optional[int]], P: dict) -> List[dict]:
    if it.get("kind") == "topic":
        return []
    if it.get("kind") == "snippet":
        sid = (it.get("source_ids") or [None])[0]
        return [{"quote": _cut_lines(it.get("text"), int(P["passage_chars"])), "uri": nfc(it.get("uri") or ""),
                 "source_id": sid, "revision_id": it.get("revision_id"), "locator": it.get("locator") or {},
                 "said_at": it.get("said_at")}]
    return [{"quote": _cut(q.get("quote"), int(P["quote_chars"])), "uri": nfc(q.get("uri") or ""),
             "source_id": q.get("source_id"), "revision_id": rev_of.get(q.get("source_id")),
             "locator": q.get("locator") or {}, "said_at": q.get("said_at")}
            for q in (it.get("quotes") or [])[:SNAP_LIMITS["quotes"]]]


def snapshot_doc(store: Optional[IF.EvidenceStore], block: dict, req: dict, now: Optional[str] = None) -> dict:
    """The snapshot of one build (7.1). store: the store select used, still open with its prepared context (None when
    nothing was selected: items [] and readiness say why)."""
    L = SNAP_LIMITS
    cap = L["rests_on"]
    P = dict(PREP_DEFAULTS, **(block.get("_budget") or {}))
    # PB-53 G3 S3: the classes (partial and stale can both hold) and the stale scope stay, so the app can say each
    # readiness line of section 8 in the PM's language
    rd = {k: v for k, v in (block.get("readiness") or {}).items() if k != "lines"}
    if block.get("scope_stale"):
        rd["scope_stale"] = True
    items = block.get("items") or []
    scope = req.get("_client_scope") if isinstance(req.get("_client_scope"), dict) else None
    m = req.get("meeting") or {}
    sp = store_file(req)
    doc = {"schema": SNAP_SCHEMA, "evidence_uid": Path(sp).stem if sp else "", "stem": call_stem(req),
           "sheet_id": str(req.get("sheet_id") or ""), "built_at": now or S.now_utc(),
           "as_of": S.utc(m.get("start")) if m.get("start") else None,
           "scope": {"client": scope.get("client"), "others": scope.get("others") or [],
                     "folders": scope.get("folders") or {}, "why": scope.get("why")} if scope else None,
           "vectors": bool(block.get("vectors")), "readiness": rd,
           "budget": {"chars": P["chars"], "items": P["items"],
                      "used_chars": sum(len(i.get("text_rendered") or "") for i in items),
                      "truncated": bool(block.get("truncated"))},
           "seeds": [], "store_created_at": "", "sources": [], "items": [], "cards": [], "removed": []}
    if store is None:
        return seal(doc)
    doc["store_created_at"] = store.meta("created_at")
    rows = {nfc(r["uri"]): r for r in store.q("SELECT * FROM source")}
    rev_of = {r[0]: r[1] for r in store.q("SELECT source_id, max(id) FROM revision WHERE superseded_at IS NULL"
                                          " GROUP BY source_id")}
    ent_cache: Dict[str, List[str]] = {}

    def ent(eid: str) -> List[str]:
        if eid not in ent_cache:
            ent_cache[eid] = _entity_uris(store, eid, cap)
        return ent_cache[eid]
    seeds_by: Dict[str, dict] = {}
    for sd in block.get("_seeds") or []:
        r = ent(sd["id"])
        if sd.get("call"):              # its reason names the call: it rests on that call's sources only (strict)
            r = _uris(store, "SELECT id FROM source WHERE call_key=?", (sd["call"],), cap)
        if not r and sd.get("kind") == "task":
            r = _uris(store, "SELECT id FROM source WHERE kind IN ('register','tracker')", (), cap)
        seeds_by[sd["id"]] = {"id": sd["id"], "name": sd.get("name"), "type": sd.get("kind"), "why": sd.get("why"),
                              "rests_on": r}
    names = block.get("_names") or {}
    for it in items:
        qs = _snap_quotes(it, rev_of, P)
        own = list(dict.fromkeys(q["uri"] for q in qs if q["uri"]))[:cap]
        path: List[dict] = []
        if it.get("via") == "topic":
            # a summary sentence was written from all its cited facts: every source, uncapped (any-source rule)
            path = [{"topic": it.get("topic_label") or "", "rests_on": _cite_uris(store, it.get("cites"), 10 ** 6)}]
        elif it.get("via") in ("seed", "hop1", "hop2") and it.get("root"):
            path = [{"id": it["root"], "rests_on": (seeds_by.get(it["root"]) or {}).get("rests_on") or own}]
            for a, rel, b in it.get("path") or []:
                path.append({"edge": rel, "rests_on": _edge_uris(store, a, rel, b, cap) or own})
                path.append({"id": b, "rests_on": ent(b) or own})
        elif it.get("subject_name") and it.get("matched") == [str(it["subject_name"])]:
            path = [{"id": it.get("subject"), "rests_on": ent(it.get("subject")) or own}]
        doc["items"].append({
            "n": it.get("n"), "sheet_source_id": CHILD_PREFIX + it["item_id"], "item_id": it["item_id"],
            "item_key": it["item_key"], "kind": it.get("kind"), "section": it.get("section"),
            "text": _cut(it.get("text"), int(P["quote_chars"])), "quotes": qs, "modality": it.get("modality"),
            "status": it.get("status"), "confirmations": int(it.get("confirmations") or 0),
            "derived_only": bool(it.get("derived_only")), "path": path, "reason": it.get("reason"),
            "score": it.get("rank_before", it.get("rank")), "override_keys": override_keys(it),
            # every quote's source, also quotes not kept above: a later hide of any of them removes the item
            "quote_uris": list(dict.fromkeys([q["uri"] for q in qs] + [nfc(q.get("uri") or "") for q in it.get("quotes") or []
                                                                      if q.get("uri")]))})
    # cards: the seeds' entity cards, at most 12, the name and every visible alias with the sources they rest on
    for sid, sd in seeds_by.items():
        if len(doc["cards"]) >= L["cards"]:
            break
        fold = block.get("_fold") or {}
        er = SE.entity_state(store, sid, block.get("_as_of"), fold)        # the state at as_of, as the request sees it
        if not er or not sd["rests_on"]:
            continue
        aliases = []
        for an in SE.visible_aliases(store, sid, fold)[:L["aliases"]]:
            aliases.append({"alias": an, "rests_on": _alias_uris(store, sid, an, cap) or ent(sid) or sd["rests_on"],
                            "override_keys": [["alias", an]]})
        claims = [r[0] for r in store.q("SELECT cl.nkey FROM claim cl JOIN _claim x ON x.id=cl.id WHERE cl.subject_id=?"
                                        " ORDER BY cl.said_at DESC, cl.nkey LIMIT ?", (sid, L["card_claims"]))]
        doc["cards"].append({"id": sid, "name": names.get(sid) or er.get("name") or sd["name"],
                             "name_rests_on": ent(sid) or sd["rests_on"], "status": er.get("status"), "aliases": aliases,
                             "claims": ["claim:" + c for c in claims]})
    doc["seeds"] = [s for s in seeds_by.values() if s["rests_on"]]       # a name with no source to rest on is not kept
    for u in _used_uris(doc):
        r = rows.get(u)
        if r is None:
            raise ValueError("a snapshot uri with no source row")
        doc["sources"].append({"uri": u, "call_key": r["call_key"], "ext_id": r["ext_id"], "title": r["title"],
                               "kind": r["kind"], "origin": r["origin"], "source_id": r["id"],
                               "first_seen": r["first_seen"], "revision_id": rev_of.get(r["id"])})
    return fit(doc)


def _size(doc: dict) -> int:
    sealed = dict(doc, sha256="0" * 64)         # the size as written, with its seal
    return len(json.dumps(sealed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1


def _used_uris(doc: dict) -> List[str]:
    used: List[str] = []
    for s in doc.get("seeds") or []:
        used += s.get("rests_on") or []
    for c in doc.get("cards") or []:
        used += (c.get("name_rests_on") or []) + [u for a in c.get("aliases") or [] for u in a.get("rests_on") or []]
    for it in doc.get("items") or []:
        used += [q.get("uri") for q in it.get("quotes") or []] + [u for p in it.get("path") or [] for u in p.get("rests_on") or []]
        used += it.get("quote_uris") or []
    return list(dict.fromkeys(used))


def _trim(doc: dict, rests: int, quotes: int) -> None:
    for s in doc.get("seeds") or []:
        s["rests_on"] = s["rests_on"][:rests]
    for c in doc.get("cards") or []:
        c["name_rests_on"] = c["name_rests_on"][:rests]
        for a in c.get("aliases") or []:
            a["rests_on"] = a["rests_on"][:rests]
    for it in doc.get("items") or []:
        it["quotes"] = it["quotes"][:quotes]
        for p in it.get("path") or []:
            if p.get("topic") is None:          # the any-source lists (topic cites, quote_uris) are never shortened
                p["rests_on"] = p["rests_on"][:rests]


def fit(doc: dict) -> dict:
    """At most 64 KB (7.1). First fewer listed supports per name (newest kept) and fewer quotes per item: the rules
    then drop a name or an item sooner, a coverage loss, never a leak; then aliases beyond 1 per card; only then the
    last items leave, then cards. Source entries nothing refers to any more go with them."""
    for rests, quotes in ((3, 2), (1, 1)):
        if _size(doc) <= SNAP_MAX_BYTES:
            break
        _trim(doc, rests, quotes)
        need = set(_used_uris(doc))
        doc["sources"] = [s for s in doc.get("sources") or [] if s["uri"] in need]
    while _size(doc) > SNAP_MAX_BYTES and (doc.get("items") or doc.get("cards")):
        many = max(doc.get("cards") or [], key=lambda c: len(c.get("aliases") or []), default=None)
        if many is not None and len(many.get("aliases") or []) > 1:
            many["aliases"].pop()
        else:
            (doc["items"] if doc.get("items") else doc["cards"]).pop()
        need = set(_used_uris(doc))
        doc["sources"] = [s for s in doc.get("sources") or [] if s["uri"] in need]
    return seal(doc)


def drop_items(doc: Optional[dict], item_ids: Iterable[str]) -> bool:
    """The build's client filter held back a line of these items (a store leak or a mangled item): they leave the
    snapshot whole, before the write, with every source entry nothing else rests on. True when the doc changed."""
    ids = set(item_ids)
    if not doc or not ids or not any(it.get("item_id") in ids for it in doc.get("items") or []):
        return False
    doc["items"] = [it for it in doc["items"] if it.get("item_id") not in ids]
    used = set(_used_uris(doc))
    doc["sources"] = [s for s in doc.get("sources") or [] if s["uri"] in used]
    seal(doc)
    return True


def check_snapshot(doc: dict) -> List[str]:
    """The invariant write_snapshot checks: every uri in a rests_on or a quote has an entry in sources; the size."""
    have = {s["uri"] for s in doc.get("sources") or []}
    need = set()
    for s in doc.get("seeds") or []:
        need |= set(s.get("rests_on") or [])
    for c in doc.get("cards") or []:
        need |= set(c.get("name_rests_on") or []) | {u for a in c.get("aliases") or [] for u in a.get("rests_on") or []}
    for it in doc.get("items") or []:
        need |= {q.get("uri") for q in it.get("quotes") or []} | set(it.get("quote_uris") or [])
        need |= {u for p in it.get("path") or [] for u in p.get("rests_on") or []}
    errs = ["a uri without a sources entry ({})".format(sha16(str(u))) for u in sorted(need - have, key=str)]
    if _size(doc) > SNAP_MAX_BYTES:
        errs.append("the snapshot is over 64 KB")
    return errs


# -- the rules of 7.4: one function for the snapshot, and the same judges (item as a whole) for the ledger

def follow_moves(doc: dict, rows: Dict[int, dict]) -> bool:
    """A moved source keeps its row: the snapshot's uri and call_key (and every reference to the uri) follow (7.1)."""
    ren: Dict[str, str] = {}
    changed = False
    for s in doc.get("sources") or []:
        r = rows.get(s.get("source_id"))
        if not r or r["first_seen"] != s.get("first_seen"):
            continue
        if nfc(r["uri"]) != s["uri"]:
            ren[s["uri"]] = nfc(r["uri"])
            s["uri"] = nfc(r["uri"])
            changed = True
        if r["call_key"] != s.get("call_key"):
            s["call_key"] = r["call_key"]
            changed = True
    if ren:
        def fix(us):
            return [ren.get(u, u) for u in us or []]
        for x in doc.get("seeds") or []:
            x["rests_on"] = fix(x.get("rests_on"))
        for c in doc.get("cards") or []:
            c["name_rests_on"] = fix(c.get("name_rests_on"))
            for a in c.get("aliases") or []:
                a["rests_on"] = fix(a.get("rests_on"))
        for it in doc.get("items") or []:
            for q in it.get("quotes") or []:
                q["uri"] = ren.get(q.get("uri"), q.get("uri"))
            it["quote_uris"] = fix(it.get("quote_uris"))
            for p in it.get("path") or []:
                p["rests_on"] = fix(p.get("rests_on"))
    if changed:
        seal(doc)
    return changed


def apply_rules(doc: dict, judge: Callable[[dict], Optional[str]], rejected: Callable[[list], bool],
                at: Optional[str] = None) -> bool:
    """7.4 on one snapshot, in place. judge(source entry) -> None (still active) or the state it left for: "excluded",
    "revoked", "unknown" (denied) or "deleted". Removes items whole, names, aliases, seeds and source entries; never
    adds. True when the snapshot changed (it is then sealed again)."""
    at = at or S.now_utc()
    bad: Dict[str, str] = {}
    for s in doc.get("sources") or []:
        j = judge(s)
        if j:
            bad[s["uri"]] = j
    denied = {u for u, j in bad.items() if j != "deleted"}
    changed = False

    def left(us):
        return [u for u in us or [] if u not in bad]

    def why_of(us):
        js = [bad[u] for u in us or [] if u in bad]
        j = next((x for x in js if x != "deleted"), js[0] if js else "unknown")
        return WHY.get(j, WHY["unknown"])
    dropped: set = set()
    seeds = []
    for sd in doc.get("seeds") or []:
        r = left(sd.get("rests_on"))
        if not r:
            dropped.add(sd["id"])
            changed = True
            continue
        if r != sd.get("rests_on"):
            sd["rests_on"], changed = r, True
        seeds.append(sd)
    cards = []
    for c in doc.get("cards") or []:
        r = left(c.get("name_rests_on"))
        if not r:
            dropped.add(c["id"])
            changed = True
            continue
        if r != c.get("name_rests_on"):
            c["name_rests_on"], changed = r, True
        keep_a = []
        for a in c.get("aliases") or []:
            ra = left(a.get("rests_on"))
            if not ra or rejected(a.get("override_keys") or []):
                changed = True
                continue
            if ra != a.get("rests_on"):
                a["rests_on"], changed = ra, True
            keep_a.append(a)
        c["aliases"] = keep_a
        cards.append(c)
    items = []
    for it in doc.get("items") or []:
        why = WHY["rejected"] if rejected(it.get("override_keys") or []) else None
        qs = it.get("quotes") or []
        qu = it.get("quote_uris") or [q.get("uri") for q in qs]
        if not why and any(u in denied for u in qu):
            why = why_of(qu)
        if not why and qu and all(u in bad for u in qu):
            why = why_of(qu)
        if not why and any(q.get("uri") in denied for q in qs):
            why = why_of([q.get("uri") for q in qs])
        kept_q = [q for q in qs if q.get("uri") not in bad]
        if not why and qs and not kept_q:
            why = why_of([q.get("uri") for q in qs])
        for p in it.get("path") or []:
            if why:
                break
            rs = p.get("rests_on") or []
            if p.get("topic") is not None and any(u in bad for u in rs):
                why = why_of(rs)                # an AI summary sentence: strict, any of its sources
            elif p.get("id") in dropped or not left(rs):
                why = why_of(rs) if any(u in bad for u in rs) else WHY["unknown"]
        if why:
            doc.setdefault("removed", []).append({"item_id": it["item_id"], "at": at, "why": why})
            changed = True
            continue
        if len(kept_q) != len(qs):
            it["quotes"], changed = kept_q, True
        if it.get("quote_uris") and any(u in bad for u in it["quote_uris"]):
            it["quote_uris"], changed = [u for u in it["quote_uris"] if u not in bad], True
        for p in it.get("path") or []:
            r = left(p.get("rests_on"))
            if r != p.get("rests_on"):
                p["rests_on"], changed = r, True
        items.append(it)
    srcs = [s for s in doc.get("sources") or [] if s["uri"] not in bad]
    changed = changed or len(srcs) != len(doc.get("sources") or [])
    doc.update(seeds=seeds, cards=cards, items=items, sources=srcs)
    if changed:
        seal(doc)
    return changed


def store_judge(store: IF.EvidenceStore) -> Tuple[Callable, Dict[int, dict]]:
    """The reconcile's judge: by source_id with the first_seen guard; judge(s, snapshot store_created_at) counts every
    source as unknown when the store was created again (7.1)."""
    rows = {r["id"]: dict(r) for r in store.q("SELECT id, uri, call_key, ext_id, state, first_seen FROM source")}
    created = store.meta("created_at")

    def judge(s: dict, snap_created: Optional[str] = None) -> Optional[str]:
        if snap_created and snap_created != created:
            return "unknown"
        r = rows.get(s.get("source_id"))
        if not r or r["first_seen"] != s.get("first_seen"):
            return "unknown"
        st = r["state"]
        return None if st == "active" else st if st in ("excluded", "revoked", "deleted", "forgotten") else "unknown"
    return judge, rows


def store_rejected(store: IF.EvidenceStore) -> set:
    """Every PM rejection the store holds: pm_override reject rows (claims and edges, G2 11.6) and aliases whose
    status is rejected (an alias has no pm_override target in G2; search hides it by that status)."""
    out = {(r[0], r[1]) for r in store.q("SELECT target, target_key FROM pm_override WHERE field='reject'")}
    out |= {("alias", r[0]) for r in store.q("SELECT alias_norm FROM alias WHERE status='rejected'")}
    return out


def read_log(store_path) -> List[dict]:
    """Every complete line of the state-request log, read without the store."""
    p = Path(str(Path(store_path).with_suffix("")) + ".state-requests.jsonl")
    try:
        raw = p.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for ln in raw.split("\n")[:-1]:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("kind"):
            out.append(e)
    return out


def log_judge(lines: List[dict]) -> Tuple[Callable, set]:
    """Every log line counts as pending (7.3): the union of the hidden call stems and revoked ids of any line, and
    every override line with field reject."""
    stems, revoked, rej, forgot = set(), set(), set(), set()
    for e in lines:
        p = e.get("payload") or {}
        if e["kind"] == "hidden_calls":
            stems |= set(IG._stems(p.get("hidden_calls") or []))
        elif e["kind"] == "revoked":
            revoked |= set(IG._revoked_ids(p.get("revoked") or []))
        elif e["kind"] == "forgotten_calls":        # PB-6: a deleted call
            forgot |= set(IG._stems(p.get("calls") or []))
        elif e["kind"] == "override" and p.get("field") == "reject" and p.get("key"):
            rej.add((str(p.get("target") or "entity"), str(p["key"])))

    def judge(s: dict) -> Optional[str]:
        if s.get("call_key") and s["call_key"] in forgot:
            return "forgotten"
        if s.get("call_key") and s["call_key"] in stems:
            return "excluded"
        ext = s.get("ext_id")
        if ext and (ext in revoked or ext[:16] in revoked):
            return "revoked"
        return None
    return judge, rej


def rejected_test(rej: set) -> Callable[[list], bool]:
    """True when one of the override keys is rejected. An alias line the loader cannot resolve matches every alias
    with the same normalised text (strict)."""
    alias_norms = {S.norm_alias(k) for t, k in rej if t in ("alias", "entity")}

    def test(keys) -> bool:
        return any((t, k) in rej or (t == "alias" and S.norm_alias(k) in alias_norms) for t, k in keys or [])
    return test


def _both(*judges) -> Callable[[dict], Optional[str]]:
    def judge(s):
        for j in judges:
            r = j(s)
            if r:
                return r
        return None
    return judge


# -- ledger (7.5)

def _ohash(t: str, k: str) -> str:
    return hashlib.sha256("{}|{}".format(t, k).encode("utf-8")).hexdigest()


def ledger_entry(item: dict, sources: Dict[str, dict], at: str) -> dict:
    """refs (source_id, first_seen, call_key, ext_id, role) and the hashes of the override keys; no text, no name."""
    refs, seen = [], set()

    def add(u, role):
        s = sources.get(u)
        if s and (s["source_id"], role) not in seen:
            seen.add((s["source_id"], role))
            refs.append({"source_id": s["source_id"], "first_seen": s["first_seen"], "call_key": s.get("call_key"),
                         "ext_id": s.get("ext_id"), "role": role})
    for u in item.get("quote_uris") or [q.get("uri") for q in item.get("quotes") or []]:
        add(u, "quote")
    for p in item.get("path") or []:
        for u in p.get("rests_on") or []:
            add(u, "quote" if p.get("topic") is not None else "path")
    return {"refs": refs, "override_hashes": sorted(_ohash(t, k) for t, k in item.get("override_keys") or []),
            "first_built": at, "last_built": at}


def ledger_rules(led: dict, judge: Callable, rejected_hashes: set, rows: Optional[Dict[int, dict]] = None,
                 at: Optional[str] = None) -> bool:
    """7.4 on each ledger entry, item as a whole: a denied or unmatched ref, a rejected key, or every quote ref
    deleted makes a tombstone (its refs deleted: a call_key is a name); a path ref is judged strictly (any denied).
    A moved source's call_key follows (7.1)."""
    at = at or S.now_utc()
    changed = False
    for iid, e in list((led.get("items") or {}).items()):
        if "removed" in e:
            continue
        for r in e.get("refs") or []:
            row = (rows or {}).get(r.get("source_id"))
            if row and row["first_seen"] == r.get("first_seen") and row["call_key"] != r.get("call_key"):
                r["call_key"], changed = row["call_key"], True
        js = [(r.get("role"), judge(r)) for r in e.get("refs") or []]
        quotes = [j for role, j in js if role == "quote"]
        hard = [j for _r, j in js if j and j != "deleted"]
        why = None
        if set(e.get("override_hashes") or []) & rejected_hashes:
            why = WHY["rejected"]
        elif hard:
            why = WHY.get(hard[0], WHY["unknown"])
        elif quotes and all(quotes):
            why = WHY["deleted"]
        if why:
            led["items"][iid] = {"removed": at, "why": why}
            changed = True
    return changed


def _sheet_ids(base: str) -> Optional[set]:
    """item_ids of every s-ev row in the stem's sheet files (.sheet.json and every .sheet.v{n}.json, source ids
    only); None when the folder cannot be read."""
    stem = os.path.basename(base)
    out, seen = set(), False
    for d in _sheet_dirs(base):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        seen = True
        for n in names:
            if n == stem + ".sheet.json" or re.match(re.escape(stem) + r"\.sheet\.v\d+\.json$", n):
                sh = _read_json(Path(d) / n) or {}
                out |= {str(s.get("id"))[len(CHILD_PREFIX):] for s in sh.get("sources") or []
                        if str(s.get("id") or "").startswith(CHILD_PREFIX)}
    return out if seen else None


def _sheet_dirs(base: str) -> List[str]:
    """Where the stem's sheet files live: the call's sidecar folder (call_layout) and the base's own folder."""
    from .. import call_layout as CL
    return list(dict.fromkeys([str(CL.sidecar(base, ".sheet.json").parent), os.path.dirname(base)]))


def _has_sheet(base: str) -> Optional[bool]:
    """True when a sheet file of the stem exists; None when the base's folder cannot be reached."""
    if not os.path.isdir(os.path.dirname(base)):
        return None
    stem = os.path.basename(base)
    for d in _sheet_dirs(base):
        try:
            if any(n.startswith(stem + ".sheet.") and n.endswith(".json") for n in os.listdir(d)):
                return True
        except OSError:
            continue
    return False


# -- S5: the built sheet files after a revoke (owner answer (a) to question 1, 25.11)
#
# Every fact whose source_ids are all tombstoned s-ev items is removed from every sheet file of the stem (.sheet.json,
# each .sheet.v{n}.json, .sheet.sources.json, .sheet.md and the derived brief, cards, facts, agenda); the tombstoned
# rows keep only their id, item_id and the keys the app needs to decode them. Local, no model call, temp file and
# rename. A fact with another source stays as it was. The parent row counts the removed facts ("removed_facts").

GONE_ROW_KEYS = ("title", "reason", "modified_at", "said_at", "path", "uri", "text", "left_out")


def blank_row(s: dict) -> None:
    """A tombstoned s-ev row: id, n, item_id and access stay; the title and the reason are blank (spec 7.5)."""
    for k in GONE_ROW_KEYS:
        s.pop(k, None)
    s.update(title="", reason=LINES["gone"], used="skipped", why=[], type="evidence_item", parent=PARENT_ID)


def facts_line(n: int) -> str:
    return LINES["facts_removed_one"] if n == 1 else LINES["facts_removed"].format(n=n)


_FACTS_LINE = re.compile(r"\s*(?:1 fact was removed with its source\.|\d+ facts were removed with their source\.)")


def _count_removed(sheet: dict, n: int) -> None:
    """Adds n to the parent row's removed_facts and keeps one line for it at the end of its reason."""
    p = next((s for s in sheet.get("sources") or [] if s.get("id") == PARENT_ID), None)
    if p is None or n <= 0:
        return
    p["removed_facts"] = int(p.get("removed_facts") or 0) + n
    p["reason"] = (_FACTS_LINE.sub("", p.get("reason") or "").strip() + " " + facts_line(p["removed_facts"])).strip()


def drop_facts(sheet: dict, tomb: set) -> List[Tuple[str, str]]:
    """Removes every fact whose source_ids are all in `tomb` (s-ev ids) and blanks those rows; a fact with no
    source_ids or with another source is left as it is. Returns the (id, text) of the removed facts."""
    removed: List[Tuple[str, str]] = []
    if not tomb:
        return removed
    for b in sheet.get("blocks") or []:
        keep = []
        for f in b.get("facts") or []:
            ids = f.get("source_ids") or []
            if ids and all(i in tomb for i in ids):
                removed.append((str(f.get("id") or ""), str(f.get("text") or "")))
            else:
                keep.append(f)
        if len(keep) != len(b.get("facts") or []):
            b["facts"] = keep
    for s in sheet.get("sources") or []:
        if s.get("id") in tomb and (s.get("title") or s.get("reason") != LINES["gone"] or
                                    any(k in s for k in GONE_ROW_KEYS if k not in ("title", "reason"))):
            blank_row(s)
    _count_removed(sheet, len(removed))
    return removed


def drop_traces(sheet: dict, removed: set, texts: set) -> bool:
    """The other places a removed fact's text can sit in a sheet: the refresh's gone_facts and diff ids, and the
    `was` of a fact that replaced it."""
    ch = False
    ids = {i for i, _t in removed}
    gf = sheet.get("gone_facts")
    if isinstance(gf, list):
        keep = [g for g in gf if (str(g.get("id") or ""), str(g.get("text") or "")) not in removed
                and str(g.get("text") or "") not in texts]
        if len(keep) != len(gf):
            gone_ids = {g.get("id") for g in gf} - {g.get("id") for g in keep}
            sheet["gone_facts"], ch = keep, True
            d = sheet.get("diff")
            if isinstance(d, dict) and isinstance(d.get("gone"), list):
                d["gone"] = [i for i in d["gone"] if i not in gone_ids]
    have = {f.get("id") for b in sheet.get("blocks") or [] for f in b.get("facts") or []}
    d = sheet.get("diff")
    if isinstance(d, dict):
        for k in ("new", "changed"):
            if isinstance(d.get(k), list) and any(i in ids and i not in have for i in d[k]):
                d[k] = [i for i in d[k] if not (i in ids and i not in have)]
                ch = True
    gone = ids - have                   # removed from this file (another version may keep the same id)
    for b in sheet.get("blocks") or []:
        for f in b.get("facts") or []:
            if f.get("was") is not None and str(f["was"]) in texts:
                f.pop("was")
                ch = True
            ch = _unlink(f, gone) or ch
    return ch


def _unlink(f: dict, gone: set) -> bool:
    """A kept fact never names a removed one (the schema checks conflict_with): the removed ids leave conflict_with
    and superseded_by moves to a newer fact that is left. A conflict or an older value with no partner left is
    needs_check, as the build marks a conflict with no partner (the PM checks it)."""
    cw = f.get("conflict_with")
    sup = f.get("superseded_by")
    if not (isinstance(cw, list) and any(i in gone for i in cw)) and sup not in gone:
        return False
    left = [i for i in cw if i not in gone] if isinstance(cw, list) else cw
    if isinstance(cw, list):
        if left:
            f["conflict_with"] = left
        else:
            f.pop("conflict_with")
    if sup is not None and sup in gone:
        if left:
            f["superseded_by"] = left[0]
        else:
            f.pop("superseded_by")
    if not left and f.get("status") in ("conflict", "stale"):
        f["status"] = "needs_check"
    return True


def _write_text(path: Path, text: str) -> None:
    """Temp file in the same folder and rename (the files keep the mode the build gave them)."""
    tmp = path.with_name(path.name + ".s5tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


def _sheet_files(base: str) -> Optional[List[Path]]:
    """The stem's .sheet.json and every .sheet.v{n}.json; None when no folder of the stem can be read."""
    stem = os.path.basename(base)
    out, seen = [], False
    for d in _sheet_dirs(base):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        seen = True
        out += [Path(d) / n for n in names
                if n == stem + ".sheet.json" or re.match(re.escape(stem) + r"\.sheet\.v\d+\.json$", n)]
    return out if seen else None


def _patch_report(rep: dict, sheet: dict, tomb: set) -> bool:
    """.sheet.sources.json: the tombstoned rows blanked, the parent's reason and every row's fact count from the
    cleaned sheet (the report is not built again: it holds the build's passes and failures)."""
    cites: Dict[str, int] = {}
    for b in sheet.get("blocks") or []:
        for f in b.get("facts") or []:
            for i in f.get("source_ids") or []:
                cites[i] = cites.get(i, 0) + 1
    parent = next((s for s in sheet.get("sources") or [] if s.get("id") == PARENT_ID), None)
    before = json.dumps(rep, sort_keys=True)
    old_reason = None
    for r in rep.get("sources") or []:
        if r.get("id") in tomb:
            for k in GONE_ROW_KEYS:
                r.pop(k, None)
            r.update(title="", reason=LINES["gone"], used="skipped")
        elif r.get("id") == PARENT_ID and parent is not None:
            old_reason = r.get("reason")
            r["reason"] = parent.get("reason")
        if "facts" in r:
            r["facts"] = cites.get(r.get("id"), 0)
    if old_reason is not None and isinstance(rep.get("notes"), list):
        rep["notes"] = [parent.get("reason") if n == old_reason else n for n in rep["notes"]]
    if isinstance(rep.get("counts"), dict):
        st: Dict[str, int] = {}
        for r in rep.get("sources") or []:
            st[r.get("used", "")] = st.get(r.get("used", ""), 0) + 1
        rep["counts"] = st
    return json.dumps(rep, sort_keys=True) != before


def clean_sheet_files(base: str, tomb: set) -> Optional[int]:
    """Every sheet file of the stem without the facts resting only on `tomb` (s-ev ids). Idempotent: a file is
    written only when it changes. The derived files and .sheet.md are written from the cleaned .sheet.json before
    it, so an interrupted run is finished by the next one. None when the stem's folder cannot be reached or a sheet
    file changed between the read and the write (the next reconcile tries again)."""
    files = _sheet_files(base)
    if files is None:
        return None
    from ..sheet import build as B
    from ..sheet import derive as D
    from .. import call_layout as CL
    docs = []
    removed: set = set()
    for p in files:
        sh = _read_json(p)
        if not isinstance(sh, dict):
            continue
        was = json.dumps(sh, sort_keys=True)
        removed |= set(drop_facts(sh, tomb))
        docs.append([p, sh, was, _mtime(p)])
    texts = {t for _i, t in removed if t}
    for d in docs:
        drop_traces(d[1], removed, texts)
        d[2] = json.dumps(d[1], sort_keys=True) != d[2]
    latest = next((d for d in docs if d[0].name == os.path.basename(base) + ".sheet.json"), None)
    if latest is not None and latest[2]:
        sh = latest[1]
        p_rep = CL.sidecar(base, ".sheet.sources.json")
        rep = _read_json(p_rep)
        if isinstance(rep, dict) and _patch_report(rep, sh, tomb):
            _write_text(p_rep, json.dumps(rep, ensure_ascii=False, indent=1) + "\n")
        p_md = CL.sidecar(base, ".sheet.md")
        if p_md.exists():
            _write_text(p_md, D.render_md(sh))
        D.rewrite(sh, base, _write_text)
    raced = False
    for p, sh, ch, mt in sorted(docs, key=lambda d: d[0].name.endswith(".sheet.json") and ".sheet.v" not in d[0].name):
        if not ch:
            continue
        if _mtime(p) != mt:             # a build or the app wrote it since the read: not overwritten, tried again
            raced = True
            continue
        B._write_json(str(p), sh)       # the build's writer: temp file and rename; .sheet.json last
    return None if raced else len(removed)


def _mtime(p: Path) -> Optional[int]:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return None


def _sheet_sig(base: str, tomb: set) -> Optional[str]:
    """What the last clean read: the tombstones and every sheet file's size and mtime, taken before the read (a build
    that writes a version during or after the clean changes it, so the next reconcile looks again)."""
    files = _sheet_files(base)
    if files is None:
        return None
    parts = sorted(tomb)
    for p in files:
        try:
            s = p.stat()
            parts.append("{}:{}:{}".format(p.name, s.st_size, s.st_mtime_ns))
        except OSError:
            continue
    return sha16("\n".join(parts))


def clean_ledger_sheets(led: dict, root: str) -> Optional[int]:
    """S5 for one ledger: when it holds a tombstone and the stem's sheet files changed since the last clean (or a
    tombstone is new), clean them and remember what was read (`sheets_sig`, no name). None: nothing to do or the
    stem's folder cannot be reached (the next reconcile tries again)."""
    tomb = {CHILD_PREFIX + iid for iid, e in (led.get("items") or {}).items() if "removed" in e}
    sb = led.get("sheet_base") or ""
    if not tomb or not sb or (not root and not os.path.isabs(sb)):
        return None
    base = sb if os.path.isabs(sb) else os.path.join(root, sb)
    sig = _sheet_sig(base, tomb)
    if sig is None or sig == led.get("sheets_sig"):
        return None
    n = clean_sheet_files(base, tomb)
    if n is None:
        return None
    # the signature taken before the read: a file a build writes while the clean runs is not recorded as seen (the
    # next reconcile reads the files once more after this clean's own writes, finds nothing and then settles)
    led["sheets_sig"] = sig
    return n


# -- write (the build), reconcile (the store's writers), load (G4), vacuum

def write_snapshot(ev: dict, sheet: dict, base: str, root: str, now: Optional[str] = None) -> set:
    """The build's write, under the snapshot folder's lock, before the sheet files are written (7.2, 7.5): the
    write-time re-check of the new snapshot (current states with the store opened read-only, plus every log line),
    the ledger merge, rules and prune, then both files (the ledger first). Returns the ids of the sheet's s-ev rows to
    blank: a tombstone, a row with no ledger entry, or, with the store unreadable, a row this build did not select.
    Never raises. The check and the write fail apart (section 13): when only the write fails (disk full, permissions,
    the lock held), the rows are judged by the check as on success, `ev["saved"]` is False (the parent row says "Saved
    for the call: no") and the old snapshot is removed when the lock is held, so G4 finds none. When the check itself
    cannot run, every row this build did not select is blanked (as with the store unreadable, 7.5). A stderr line
    with counts only (no path, no text)."""
    now = now or S.now_utc()
    rows_ev = [s for s in sheet.get("sources") or [] if str(s.get("id") or "").startswith(CHILD_PREFIX)]
    all_ev = {s["id"] for s in rows_ev}
    doc = ev.get("snapshot")
    sp = ev.get("store_path") or ""
    if not sp or doc is None:
        return all_ev
    selected = {it.get("sheet_source_id") for it in doc.get("items") or []}
    gone: Optional[set] = None          # set once the check has run: the rows are judged even if the write fails
    lk = st = None
    try:
        try:
            lk = snap_lock(sp)
        except OSError:                 # the snapshot folder cannot be made: the check still runs, nothing is written
            lk = None
        from ..sheet import build as B
        doc["sheet_id"] = str(sheet.get("id") or doc.get("sheet_id") or "")
        doc["sheet_version"] = B.next_version(base)          # the version this build is about to write
        lj, rej = log_judge(read_log(sp))
        try:
            st = IF.open_store(path=sp, readonly=True) if Path(sp).exists() else None
        except Exception:  # noqa: BLE001  missing, corrupt, newer schema: no states at write time
            st = None
        rows: Dict[int, dict] = {}
        if st is not None:
            sj, rows = store_judge(st)
            created = doc.get("store_created_at") or None
            judge = _both(lambda s: sj(s, created), lj)
            rej = rej | store_rejected(st)
            follow_moves(doc, rows)
        else:
            judge = lj          # this build's selection just saw the states; the log still counts (rows it did not
            #                     select are blanked below, 7.5)
        apply_rules(doc, judge, rejected_test(rej), now)
        errs = check_snapshot(doc)
        if errs:
            raise ValueError("; ".join(errs))
        lp = ledger_dir(sp) / (doc["stem"] + ".json")
        led = _read_json(lp) or {}
        if led.get("schema") != LEDGER_SCHEMA or not isinstance(led.get("items"), dict):
            led = {"schema": LEDGER_SCHEMA, "stem": doc["stem"], "items": {}}
        rp = os.path.realpath(os.path.expanduser(root)) if root else ""
        rel = posix(os.path.relpath(os.path.realpath(base), rp)) if rp and os.path.realpath(base).startswith(
            rp.rstrip(os.sep) + os.sep) else base
        led["sheet_base"] = rel
        if doc.get("store_created_at") and led.get("store_created_at") not in (None, "", doc["store_created_at"]):
            for iid, e in list(led["items"].items()):       # refs of a store created again name other sources
                if "removed" not in e:
                    led["items"][iid] = {"removed": now, "why": WHY["unknown"]}
        led["store_created_at"] = doc.get("store_created_at") or led.get("store_created_at") or ""
        srcs = {s["uri"]: s for s in doc.get("sources") or []}
        for it in doc.get("items") or []:
            e = ledger_entry(it, srcs, now)
            old = led["items"].get(it["item_id"])
            if old and "removed" not in old:
                have = {(r["source_id"], r["role"]) for r in old.get("refs") or []}
                old["refs"] = (old.get("refs") or []) + [r for r in e["refs"] if (r["source_id"], r["role"]) not in have]
                old["override_hashes"] = sorted(set(old.get("override_hashes") or []) | set(e["override_hashes"]))
                old["last_built"] = now
            else:
                led["items"][it["item_id"]] = e         # new, or a tombstone selected again (its source restored)
        for r in doc.get("removed") or []:
            led["items"][r["item_id"]] = {"removed": r["at"], "why": r["why"]}      # removed by this check
        ledger_rules(led, judge, {_ohash(t, k) for t, k in rej}, rows, now)
        keep = (_sheet_ids(base) or set()) | {s["id"][len(CHILD_PREFIX):] for s in rows_ev}
        led["items"] = {k: v for k, v in sorted(led["items"].items()) if k in keep}
        kept = {it["sheet_source_id"] for it in doc.get("items") or []}
        # S5: the facts of this sheet resting only on these rows are removed before it is written (the build kept
        # them from the previous sheet); only real tombstones, never rows blanked because the store is unreadable
        ev["tombstones"] = {s["id"] for s in rows_ev if "removed" in (led["items"].get(s["id"][len(CHILD_PREFIX):]) or {})}
        gone = set()
        for s in rows_ev:
            e = led["items"].get(s["id"][len(CHILD_PREFIX):])
            # with the store unreadable or the lock not held (the ledger read may race a reconcile), only this
            # build's own selection is vouched for
            if e is None or "removed" in e or ((st is None or lk is None) and s["id"] not in kept):
                gone.add(s["id"])
        if lk is None:
            raise TimeoutError("the snapshot folder is locked")
        # the ledger first: a snapshot is never on disk without the ledger that vouches for its rows
        _write_private(lp, led)
        _write_private(snap_dir(sp) / (doc["stem"] + ".evidence.json"), doc)
        ev["saved"] = True
        return gone
    except Exception as e:  # noqa: BLE001
        ev["saved"] = False
        checked = gone is not None
        if not checked:                 # the check could not run: only this build's own selection is vouched for,
            #                             less any item the rules already removed before the failure
            gone = {i for i in all_ev if i not in selected}
            gone |= {CHILD_PREFIX + str(r.get("item_id")) for r in doc.get("removed") or []} & all_ev
        if lk is not None and doc.get("stem"):     # G4 finds no snapshot rather than one of an earlier version
            try:
                (snap_dir(sp) / (str(doc.get("stem") or "") + ".evidence.json")).unlink()
            except OSError:
                pass
        sys.stderr.write("evidence: snapshot not saved ({}{}); {} row(s) kept, {} blanked\n".format(
            type(e).__name__, "" if checked else ", not re-checked", len(all_ev - gone), len(gone)))
        return gone
    finally:
        if st is not None:
            st.close()
        if lk is not None:
            lk.close()


def reconcile_snapshots(store: IF.EvidenceStore, now: Optional[str] = None) -> dict:
    """Idempotent: every snapshot and ledger of this store against its current state (7.2): removes, never adds;
    a moved source's uri and call_key follow. A local file rewrite under the snapshot folder's lock. S5: then, for
    each ledger holding a tombstone, the stem's sheet files lose every fact resting only on tombstoned items
    (clean_ledger_sheets); a failure there is counted and retried, never stops the other ledgers."""
    now = now or S.now_utc()
    sd, ld = snap_dir(store.path), ledger_dir(store.path)
    rep = {"snapshots": 0, "ledgers": 0, "removed": 0, "sheet_facts": 0}
    if not sd.is_dir() and not ld.is_dir():
        return rep
    lk = snap_lock(store.path)
    if lk is None:
        raise TimeoutError("the snapshot folder is locked")
    try:
        sj, rows = store_judge(store)
        rej = store_rejected(store)
        for f in sorted(sd.glob("*.evidence.json")) if sd.is_dir() else []:
            doc = _read_json(f)
            if not doc or doc.get("schema") != SNAP_SCHEMA:
                continue
            created = doc.get("store_created_at") or None
            n0 = len(doc.get("removed") or [])
            ch = follow_moves(doc, rows) if not (created and created != store.meta("created_at")) else False
            ch = apply_rules(doc, lambda s, c=created: sj(s, c), rejected_test(rej), now) or ch
            if ch:
                _write_private(f, doc)
                rep["snapshots"] += 1
                rep["removed"] += len(doc.get("removed") or []) - n0
        for f in sorted(ld.glob("*.json")) if ld.is_dir() else []:
            led = _read_json(f)
            if not led or led.get("schema") != LEDGER_SCHEMA:
                continue
            created = led.get("store_created_at") or None
            ch = ledger_rules(led, lambda s, c=created: sj(s, c), {_ohash(t, k) for t, k in rej}, rows, now)
            try:
                n = clean_ledger_sheets(led, store.meta("root_hint") or "")
            except Exception as e:  # noqa: BLE001  one stem's sheet files never stop the ledgers (its tombstone is
                #                     still written; no sheets_sig, so the next reconcile tries the files again)
                n = None
                rep["sheet_failures"] = rep.get("sheet_failures", 0) + 1
                sys.stderr.write("evidence: sheet files of 1 stem not cleaned ({}); the next reconcile tries again\n"
                                 .format(type(e).__name__))
            if n is not None:
                rep["sheet_facts"] += n
                ch = True
            if ch:
                _write_private(f, led)
                rep["ledgers"] += 1
    finally:
        lk.close()
    return rep


def reconcile_quietly(store: IF.EvidenceStore) -> bool:
    """For the store's writers: True when the reconcile went through. A failure is retried by the next writer, and
    the log is not compacted before a reconcile succeeds. A failure is logged with counts (spec 13): on stderr (the
    error's type, the snapshot and ledger files waiting, failures so far; no path, no text) and in the store's meta
    `snapshot_reconcile` (failures, last error, when), reset by the next success."""
    try:
        reconcile_snapshots(store)
    except Exception as e:  # noqa: BLE001
        rec = {"failures": 0}
        try:
            sd, ld = snap_dir(store.path), ledger_dir(store.path)
            n_s = len(list(sd.glob("*.evidence.json"))) if sd.is_dir() else 0
            n_l = len(list(ld.glob("*.json"))) if ld.is_dir() else 0
            rec = store.meta_json("snapshot_reconcile", None) or rec
            rec = {"failures": int(rec.get("failures") or 0) + 1, "last_error": type(e).__name__, "at": S.now_utc(),
                   "snapshots": n_s, "ledgers": n_l}
            sys.stderr.write("evidence: snapshot reconcile failed ({}); {} snapshot(s) and {} ledger(s) wait for the next"
                             " writer, {} failure(s) so far\n".format(rec["last_error"], n_s, n_l, rec["failures"]))
            if not store.conn.in_transaction:       # never commit a writer's open transaction early
                with store.conn:
                    store.set_meta("snapshot_reconcile", json.dumps(rec, sort_keys=True))
        except Exception:  # noqa: BLE001  a read-only or broken store: the stderr line is the log
            pass
        return False
    try:
        if store.meta("snapshot_reconcile") and not store.conn.in_transaction:
            with store.conn:
                store.set_meta("snapshot_reconcile", "")
    except Exception:  # noqa: BLE001
        pass
    return True


def load_snapshot(uid: str, stem: str, config=None, store_path=None) -> Optional[dict]:
    """G4's loader (7.3): None with the flag off or a damaged file; no store open, no network, no model. Every line
    of the state-request log counts as pending (strict)."""
    from . import enabled
    if not enabled(config):
        return None
    try:
        sp = Path(store_path) if store_path else S.store_path(uid)
    except S.Refused:
        return None
    doc = _read_json(snap_dir(sp) / (stem + ".evidence.json"))
    if not doc or doc.get("schema") != SNAP_SCHEMA:
        return None
    if doc.get("sha256") != seal(dict(doc))["sha256"]:
        return None
    lj, rej = log_judge(read_log(sp))
    apply_rules(doc, lj, rejected_test(rej))
    return doc


def changed_items(doc: dict, store_path=None, uid: str = "") -> Optional[int]:
    """PB-53 G3 S3 (7.4, 9.1): how many of the snapshot's items have a quote whose source got a newer revision since
    the build ("2 items changed in their files since this preparation"). The store is opened read-only (never
    written, no project lock); None when it cannot be read. A source matched by id with the first_seen guard only."""
    try:
        sp = Path(store_path) if store_path else S.store_path(uid)
        if not sp.exists():
            return None
        st = IF.open_store(path=str(sp), readonly=True)
    except Exception:  # noqa: BLE001  no count is better than a failed loader call
        return None
    try:
        guard = {s.get("source_id"): s.get("first_seen") for s in doc.get("sources") or []}
        cur = {r[0]: (r[1], r[2]) for r in st.q("SELECT s.id, s.first_seen, max(rv.id) FROM source s JOIN revision rv"
                                                   " ON rv.source_id=s.id AND rv.superseded_at IS NULL GROUP BY s.id")}
        n = 0
        for it in doc.get("items") or []:
            for q in it.get("quotes") or []:
                sid, rev = q.get("source_id"), q.get("revision_id")
                row = cur.get(sid)
                if rev is not None and row is not None and row[0] == guard.get(sid, row[0]) and row[1] != rev:
                    n += 1
                    break
        return n
    except Exception:  # noqa: BLE001
        return None
    finally:
        st.close()


def vacuum_snapshots(store: IF.EvidenceStore, now: Optional[_dt.datetime] = None) -> dict:
    """vacuum(): a snapshot 30 days after its call's as_of; a ledger only when its stem's folder exists and holds no
    sheet file of the stem (an unreachable folder is not "files gone"). Under the snapshot folder's lock."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    rep = {"snapshots": 0, "ledgers": 0}
    sd, ld = snap_dir(store.path), ledger_dir(store.path)
    if not sd.is_dir() and not ld.is_dir():
        return rep
    lk = snap_lock(store.path)
    if lk is None:
        return dict(rep, status="busy")
    try:
        for f in sorted(sd.glob("*.evidence.json")) if sd.is_dir() else []:
            doc = _read_json(f) or {}
            try:
                t = _dt.datetime.fromisoformat(str(doc.get("as_of") or doc.get("built_at")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if (now - t).days >= SNAP_DAYS:
                f.unlink()
                rep["snapshots"] += 1
        root = store.meta("root_hint")
        for f in sorted(ld.glob("*.json")) if ld.is_dir() else []:
            sb = (_read_json(f) or {}).get("sheet_base") or ""
            if not sb or (not root and not os.path.isabs(sb)):
                continue
            base = sb if os.path.isabs(sb) else os.path.join(root, sb)
            if _has_sheet(base) is False:   # None: unreachable, the ledger stays
                f.unlink()
                rep["ledgers"] += 1
    finally:
        lk.close()
    return rep
