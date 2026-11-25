"""PB-53 GraphRAG G3 (S1): related evidence in call preparation (docs/specs/PB-53-g3-related-evidence-in-preparation.md).

    select(store, *, meeting, scope, as_of, taken, exclude, ...) -> block      sections 5.1-5.4, no model call
    source_ids(store, paths, *, root, stems=())                                  the one path converter (5.1)
    walk(store, roots, *, k, ...)                                                the hop walk moved from the bench (5.2 step 3)
    render(item, label)                                                          the child source's text (6.2)
    for_build(req, raw, tracker)                                                 the build's entry (4.2)

Behind the flag `evidence_store`: the build imports this module only when the flag is on. The store is opened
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
import time
import unicodedata
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import ingest as IG
from . import search as SE
from . import store as S

RULES_DIR = Path(__file__).resolve().parents[4] / "rules"
PREP_DEFAULTS = {"chars": 12000, "chars_with_headers": 15000, "items": 20, "linked": 10, "passages": 4,
                 "topic_sentences": 6, "topics": 2, "seeds": 12, "hops": 2, "nodes": 40, "roots": 6, "frontier": 6,
                 "k": 40, "ms": 3000, "per_source": 2, "reason_chars": 160, "quote_chars": 300, "passage_chars": 900,
                 "source_chars": 100, "sentence_chars": 400, "stale_days": 3, "embed_timeout_s": 2}
PARENT_ID = "s-evidence"
CHILD_PREFIX = "s-ev-"
PARENT_TITLE = "Related evidence (project memory)"
LINES = {
    "unavailable": "Project memory was not used: {reason}. The usual sources were used.",
    "empty": "Project memory is not indexed yet. The usual sources were used.",
    "links_only": "Project memory has links from the task register only.",
    "partial": "Project memory covers {done} of {total} parts; older files may be missing.",
    "stale": "Project memory was last updated {when}. Newer changes are in the usual sources only.",
    "ready": "Project memory: {n} related items.",
    "scope_stale": "Kept to {client}'s own folders: the folder list changed after the last index.",
    "left_out": "Project memory left out: no room on this model",
    "off": "Project memory was switched off for this sheet.",
    "truncated": "Project memory stopped at its time limit; the items found so far are used.",
    "gone": "its source is no longer available",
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


def is_ev_row(s: dict) -> bool:
    sid = str(s.get("id") or "")
    return sid == PARENT_ID or sid.startswith(CHILD_PREFIX) or s.get("type") in ("evidence", "evidence_item")


# ---------------------------------------------------------------- paths to store sources (5.1)

def source_map(store: S.Store) -> List[dict]:
    return [{"id": r["id"], "uri": nfc(r["uri"]), "kind": r["kind"], "call_key": r["call_key"], "ext_id": r["ext_id"],
             "title": r["title"], "state": r["state"]} for r in store.q("SELECT * FROM source ORDER BY id")]


def _ext_id(url: str) -> Optional[str]:
    from ..sheet import sources as SRC
    g = SRC.google_link(url)
    if g:
        return g[1][:16]
    m = re.search(r"([0-9a-f]{32})", url.replace("-", ""))
    return m.group(1) if m and "notion" in url else None


def source_ids(store: S.Store, paths: Iterable[str], *, root: str = "", stems: Iterable[str] = (),
               smap: Optional[List[dict]] = None, live_dirs: Iterable[str] = ()) -> Tuple[set, int, int]:
    """Store source ids (ints) for paths in any form the build holds: absolute, ~, relative, a folder, NFD names, a
    Google or Notion URL (by ext_id), "tracker" (the register files and the store's Tracker), and the call's stems.
    Returns (ids, unmatched paths, root_moved 0 or 1)."""
    smap = smap if smap is not None else source_map(store)
    rp_root = nfc(os.path.realpath(os.path.expanduser(root))) if root else ""
    hint = nfc(store.meta("root_hint") or "")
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
            p = nfc(os.path.realpath(os.path.expanduser(raw if os.path.isabs(os.path.expanduser(raw)) or not root
                                                        else os.path.join(root, raw))))
            keys = [p]
            if rp_root and (p == rp_root or p.startswith(rp_root + "/")):
                keys = [p[len(rp_root) + 1:] if p != rp_root else ""]
            for k in keys:
                got |= {s["id"] for s in smap if k and (s["uri"] == k or s["uri"].startswith(k + "/"))}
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

def coverage(store: S.Store) -> dict:
    r = store.one("SELECT count(*), sum(CASE WHEN rv.extract_state IN ('done','not_needed') THEN 1 ELSE 0 END)"
                  " FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.state='active' AND rv.superseded_at IS NULL")
    return {"done": int(r[1] or 0), "total": int(r[0] or 0)}


def _when(iso: str) -> str:
    try:
        d = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return "{} {}, {:02d}:{:02d}".format(MON[d.month - 1], d.day, d.hour, d.minute)
    except ValueError:
        return str(iso)


def readiness(store: S.Store, taken_paths: Iterable[str] = (), now: Optional[_dt.datetime] = None, prep=None) -> dict:
    """Class (empty, links_only, partial, stale, ready; partial and stale can both hold) and the parent row's lines."""
    P = prep or load_prep()
    ok = store.one("PRAGMA quick_check")
    if not ok or str(ok[0]).lower() != "ok":
        raise Unavailable("the store failed its check")
    last_pass = store.meta("last_pass") or None
    active = store.one("SELECT count(*) FROM source WHERE state='active'")[0]
    out = {"class": "ready", "last_pass": last_pass, "lines": []}
    if not last_pass or not active:
        out.update({"class": "empty"})
        return out
    cov = coverage(store)
    out.update(cov)
    extract_on = True
    try:
        from . import worker as W
        extract_on = W.app_settings().get("extract") is not False
    except Exception:  # noqa: BLE001
        pass
    ran = store.one("SELECT 1 FROM run WHERE kind='extract' LIMIT 1")
    classes = []
    if not extract_on or not ran:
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


def walk(store: S.Store, roots: List[str], *, k: int, hops: int = 2, roots_cap: int = 6, frontier_cap: int = 6,
         keep: Optional[Callable[[dict], bool]] = None, nodes: int = 0, deadline: Optional[Callable[[], bool]] = None,
         ctx: Optional[SE.Prepared] = None, scope=None, as_of=None, exclude=(), suggestions: bool = True,
         names: Optional[dict] = None) -> Tuple[List[dict], List[dict], dict]:
    """The edges walked and the claims of entities one and two edges away from the roots, the bench's hop_items order:
    roots in order, each card's edges in entity_card's order (no same_as, nothing seen), then the new neighbours'
    claims newest first, the next frontier capped. keep drops an item before the k cut; nodes caps the cards; ms is
    a safety stop checked before every card. suggestions=False leaves out suggested edges and claims (the product).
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


def seeds(store: S.Store, ctx: SE.Prepared, meeting: dict, user_note: str = "", limit: int = 12) -> List[dict]:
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
            put(r["id"], st.get("name") or r["id"], "Decision from the " + _call_label(r["call_key"]), "decision")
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

def item_key(it: dict, store: S.Store) -> str:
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
        return head + "\n" + _cut(it.get("text"), P["sentence_chars"]) + " (AI summary, not evidence)"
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

def select(store: Optional[S.Store], *, meeting: dict, scope: Optional[dict], as_of, taken: Optional[dict] = None,
           exclude: Iterable[str] = (), exclude_items: Iterable[str] = (), user_note: str = "", vectors: bool = True,
           parts: Optional[tuple] = None, prep: Optional[dict] = None, root: str = "", stems: Iterable[str] = (),
           now: Optional[_dt.datetime] = None, embed_port: int = 11435) -> dict:
    """The related evidence block for one call. Read-only; no model call; no route input."""
    P = dict(prep or load_prep())
    t0 = time.monotonic()
    ms = int(P["ms"] or 0)
    deadline = (lambda: (time.monotonic() - t0) * 1000 > ms) if ms > 0 else None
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
    block["scope_stale"] = ctx["stale"]
    keep = taken_test(taken_ids, set(taken.get("tasks") or ()), ctx["fold"])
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
        hop, meta, stats = walk(store, [s["id"] for s in sd], k=10 ** 6, hops=int(P["hops"]), roots_cap=int(P["roots"]),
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
    left = max(1, int(ms - (time.monotonic() - t0) * 1000)) if ms > 0 else 0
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
    # topics (step 5)
    if not text_only and sd and not (deadline and deadline()):
        g = SE.ask_global(store, " ".join(s["name"] for s in sd[:3]), ctx=ctx, max_topics=int(P["topics"]))
        for t in g.get("topics") or []:
            for sent in t.get("sentences") or []:
                cands.append(dict(sent, via="topic", root=None, path=[], topic_label=t.get("label"), modality=None))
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
            continue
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
    tmax = max([float(i.get("score") or 0) for i in items if i["via"] == "text"] + [0.0])
    for it in items:
        it["section"] = "topics" if it["via"] == "topic" else "passages" if it["kind"] == "snippet" else "linked"
        it["rank"] = _score(it, as_of, tmax)
        it["reason"] = reason_line(it, {s["id"]: s for s in sd}, names, P)
    items.sort(key=lambda i: (-i["rank"], "".join(chr(0x10FFFF - ord(c)) for c in str(i.get("said_at") or "")),
                              i["item_key"]))
    block["items"] = cut(items, P, text_only)
    block["counts"]["selection_ms"] = round((time.monotonic() - t0) * 1000, 1)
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
    chars = hchars = 0
    out = []
    for it in sorted(items, key=lambda i: (i["section"] == "topics",)):     # stable: facts before topic sentences
        sec = it["section"]
        if used.get(sec, 0) >= lim.get(sec, 0) or len(out) >= int(P["items"]):
            continue
        if sec == "topics" and it.get("topic") not in topics_seen and len(topics_seen) >= int(P["topics"]):
            continue
        if it.get("source_id") is not None and per_src.get(it["source_id"], 0) >= int(P["per_source"]):
            continue
        text = render(it, "E99", P)
        row = child_row(it, text)
        h = len(PR.source_block(row, text))
        if chars + len(text) > int(P["chars"]) or hchars + h > int(P["chars_with_headers"]):
            continue
        chars += len(text)
        hchars += h
        used[sec] = used.get(sec, 0) + 1
        if it.get("source_id") is not None:
            per_src[it["source_id"]] = per_src.get(it["source_id"], 0) + 1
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


def build_inputs(req: dict, raw: List[dict], tracker: Optional[dict]) -> dict:
    """What select needs from the build, route-free: meeting, scope, as_of, taken (paths and tasks), exclude, stems."""
    from ..sheet import sources as SRC
    paths = [os.path.expanduser(s["path"]) for s in raw
             if s.get("path") and not os.path.isdir(os.path.expanduser(s["path"]))]   # a folder gives its window
    paths += SRC.folder_taken(raw, req)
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


def open_store(req: dict) -> Optional[S.Store]:
    ev = req.get("evidence") if isinstance(req.get("evidence"), dict) else {}
    uid = (req.get("project") or {}).get("evidence_uid") or ev.get("uid") or ""
    path = ev.get("store") or (str(S.store_path(uid)) if uid else "")
    if not path:
        return None
    return S.Store.open(path=path, readonly=True)


def for_build(req: dict, raw: List[dict], tracker: Optional[dict], notes: List[str]) -> dict:
    """The block for one build: {"block", "children", "parent"}; never raises (a failure is `unavailable`)."""
    fields = _request_fields(req, notes)
    if fields["off"]:
        return {"block": {"items": [], "readiness": {"class": "off"}}, "children": [],
                "parent": parent_row([], {"class": "off"}, False, None)}
    st = None
    try:
        inp = build_inputs(req, raw, tracker)
        try:
            st = open_store(req)
        except S.Refused as e:
            raise Unavailable(str(e))
        block = select(st, meeting=inp["meeting"], scope=inp["scope"], as_of=inp["as_of"], taken=inp["taken"],
                       exclude=fields["exclude_paths"], exclude_items=fields["exclude_items"], user_note=inp["user_note"],
                       root=inp["root"], stems=inp["stems"])
    except Unavailable as e:
        block = {"items": [], "readiness": {"class": "unavailable", "reason": str(e)}}
    except Exception as e:  # noqa: BLE001  selection never fails the build
        block = {"items": [], "readiness": {"class": "unavailable", "reason": "selection failed ({})".format(type(e).__name__)}}
    finally:
        if st is not None:
            st.close()
    kids = children(block)
    return {"block": block, "children": kids, "parent": None}


def parent_row(kids: List[dict], rd: dict, left_out: bool, block: Optional[dict], scope=None) -> dict:
    lines = readiness_lines(rd, len(kids), scope, bool((block or {}).get("scope_stale")))
    if left_out:
        lines.append(LINES["left_out"])
    if (block or {}).get("truncated"):
        lines.append(LINES["truncated"])
    return {"id": PARENT_ID, "type": "evidence", "title": PARENT_TITLE, "auto": True, "access": "ok",
            "used": "full" if kids and not left_out else "not_used", "reason": " ".join(lines),
            "why": ["related evidence"], "readiness": rd.get("class")}
