"""PB-55 GraphRAG G5: after the call, what was said against the previous state (docs/specs/PB-55-g5-after-call.md).

Behind the flag `evidence_store`: callnotes imports this module only when the app passed `--evidence` with the flag
on. No model call and no network request: the store is opened read-only, the only write is to the commitments
register (op same and op edit, by app-auto, source g5).

    reconcile(folder, call, cfg=..., scope=..., ...) -> {"lines": [...], "events": [...], "store": bool}
    with_changes(section, lines)   the ### What changed block at the end of ## Meeting notes (before ### Unclear)
"""
from __future__ import annotations

import datetime as _dt
import json
import os
from pathlib import Path
from typing import Dict, List, Optional

from . import enabled
from . import related as REL
from . import search as SE
from . import store as S
from .. import client_scope as CS
from .. import commitments as CM
from .. import identity as ID

HEAD = "### What changed"
LIVE = CM.LIVE

WORDS = {
    "en": {"updated": "Updated, not new: «{text}» is the task «{earlier}» of {when}.",
           "due": " Due: {due} (was {was}).", "due_new": " Due: {due}.",
           "maybe": "Maybe the same as «{earlier}» of {when}, not linked: {why}.",
           "new": "New: «{text}».",
           "decision": "May replace the decision «{title}»: «{quote}»{derived}.",
           "derived": " (from notes)", "source": " Source: {where}.",
           "register": "commitments register, line {n}", "file": "{uri}, line {n}",
           "why_many": "several earlier tasks look alike", "why_modality": "one of them is said as \"we will try\"",
           "why_client": "the earlier task has no client, only the meeting title matches"},
    "uk": {"updated": "Оновлено, не нове: «{text}» це задача «{earlier}» від {when}.",
           "due": " Термін: {due} (було {was}).", "due_new": " Термін: {due}.",
           "maybe": "Можливо, те саме, що «{earlier}» від {when}, не пов'язано: {why}.",
           "new": "Нове: «{text}».",
           "decision": "Може замінити рішення «{title}»: «{quote}»{derived}.",
           "derived": " (з нотаток)", "source": " Джерело: {where}.",
           "register": "реєстр задач, рядок {n}", "file": "{uri}, рядок {n}",
           "why_many": "кілька попередніх задач схожі", "why_modality": "одну з них сказано як \"спробуємо\"",
           "why_client": "у попередньої задачі немає клієнта, збігається лише назва зустрічі"},
}


def store_file(cfg) -> str:
    """The store of the --evidence block ({"features": {"evidence_store": true}, "evidence": {"uid"|"store"}}); ""
    with the flag off or without a uid (the same reading as evidence.live.LiveMemory.for_call)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    if not enabled(cfg):
        return ""
    ev = cfg.get("evidence") if isinstance(cfg.get("evidence"), dict) else {}
    try:
        return str(ev.get("store") or (S.store_path(ev["uid"]) if ev.get("uid") else ""))
    except S.Refused:
        return ""


def _words(lang: str) -> dict:
    return WORDS["uk" if (lang or "").startswith("uk") else "en"]


def _q(s: str, n: int = 160) -> str:
    """A quote inside « »: one line, no straight double quotes, no long dash, cut at n."""
    t = " ".join(str(s or "").replace(chr(0x2014), "-").replace("«", "").replace("»", "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _add_events(events: List[dict]) -> Dict[str, dict]:
    return {str(e["id"]): e for e in events if e.get("op") == "add"}


def _lines_of(folder) -> Dict[str, int]:
    """The register line (from 1) of each add event, the locator of a task."""
    out: Dict[str, int] = {}
    p = CM.path_for(folder)
    try:
        raw = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for n, ln in enumerate(raw, 1):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("op") == "add" and e.get("id"):
            out.setdefault(str(e["id"]), n)
    return out


def _seconds(at) -> float:
    """An event's time as seconds (Python writes a local offset, Swift ISO 8601 with Z); -1 when missing."""
    try:
        d = _dt.datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
        return (d if d.tzinfo else d.astimezone()).timestamp()
    except (TypeError, ValueError):
        return -1.0


def _hand_due(events: List[dict], ids) -> Optional[tuple]:
    """The latest due the PM set by hand on one of these ids (an edit with a due, not from notes, a rewrite or G5):
    (seconds, register index, due), None when the PM never set one; equal times go to the later event. An empty due
    is a due the PM cleared (the call page writes only changed fields, a server pull an empty due only over one)."""
    ids = {str(x) for x in ids}
    got = [(_seconds(e.get("at")), n, str(e["due"])) for n, e in enumerate(events)
           if e.get("op") == "edit" and str(e.get("id")) in ids and e.get("due") is not None
           and e.get("source") not in ("notes", "rewrite", "g5")]
    return max(got) if got else None


def _due_after_join(events: List[dict], it: dict, o: dict) -> Optional[str]:
    """The due the joined task must have (review PB-55 round 6, spec section 4): the latest hand due of either task
    when the PM set one, else this call's due when it names one, else None (the earlier task's due stays)."""
    hands = [h for h in (_hand_due(events, o.get("ids") or [o["id"]]), _hand_due(events, it.get("ids") or [it["id"]])) if h]
    if hands:
        return max(hands)[2]
    due = str(it.get("due") or "").strip()
    return due[:40] if due else None


def _joined(items: List[dict], oid: str) -> dict:
    return next((i for i in items if oid in (i.get("ids") or [i["id"]])), {})


def _visible(item: dict, fold: Dict[str, dict]) -> bool:
    """The store's scoped fold shows the item open or as a proposal at as_of (another client's events never pass)."""
    return any((fold.get(x) or {}).get("status") in LIVE for x in item.get("ids") or [item["id"]])


def _own_ids(st: S.Store) -> set:
    """The task ids (entity ids and their aliases) the scoped store puts on this scope's client (side own of
    search.prepare: the written client, a series, call or text mark naming it). Read right after SE.prepared."""
    out = {r[0] for r in st.q("SELECT id FROM _eside WHERE side='own'")}
    out |= {r[0] for r in st.q("SELECT a.alias_norm FROM alias a JOIN _eside e ON e.id=a.entity_id WHERE e.side='own'")}
    return out


def _on_client(o: dict, own: set) -> bool:
    return any(x in own or S.norm_alias(x) in own for x in (o.get("ids") or [o["id"]]))


def _close(a: dict, b: dict, names: set) -> bool:
    ra, rb = CM._ref(a), CM._ref(b)
    if ra and ra == rb:
        return True
    return any(CM.close_text(x, y, names) for x in CM._texts(a) for y in CM._texts(b))


def _call_end(md: Optional[Path]) -> Optional[str]:
    try:
        return _dt.datetime.fromtimestamp(os.stat(md).st_mtime, _dt.timezone.utc).isoformat(timespec="seconds")
    except (OSError, TypeError):
        return None


def reconcile(folder, call: str, *, cfg=None, store_path: str = "", scope: Optional[dict] = None, root: str = "",
              md: Optional[Path] = None, as_of: Optional[str] = None, lang: str = "en",
              people: Optional[Dict[str, str]] = None, replaces: Optional[List[dict]] = None,
              write: bool = True) -> dict:
    """Joins this call's tasks to the one earlier open task each repeats (section 4 of the note), writes the joins and
    due edits to the register, and returns the section lines. No lines when the store is off, missing or unreadable."""
    out = {"lines": [], "events": [], "store": False}
    sp = store_path or store_file(cfg)
    if not sp:
        return out
    as_of = as_of or _call_end(md)
    if md is not None and not as_of:
        return out                                          # no call end: a fold at "now" could see later calls
    try:
        st = S.Store.open(path=sp, readonly=True)
    except Exception:  # noqa: BLE001  a missing, damaged or newer store: the notes stay as today
        return out
    try:
        return _reconcile(st, folder, call, scope=scope, root=root, md=md, as_of=as_of, lang=lang,
                          people=people, replaces=replaces or [], write=write)
    finally:
        st.close()


def _one_client(st: S.Store, root: str) -> bool:
    """At most one client folder in the project: the client labels of the store's last full pass (meta labels, the
    folders a meeting series or an earlier sheet names, never every folder) with those the project names now. A store
    without a finished pass (no last_pass or no labels yet) is not known to have one client: fails closed."""
    labels = st.meta_json("labels", None)
    if not st.meta("last_pass") or not isinstance(labels, list):
        return False
    now: List[str] = []
    if root and os.path.isdir(root):
        now = CS.labels(root)
    return len(set(labels) | set(now)) <= 1


def _reconcile(st: S.Store, folder, call: str, *, scope, root, md, as_of, lang, people, replaces, write) -> dict:
    W = _words(lang)
    people = ID.voice_aliases() if people is None else people
    stem = ID.call_stem(call)
    own, _unmatched, _moved = REL.source_ids(st, [], root=root, stems=[stem, CM.call_key(call)])
    ctx = SE.prepared(st, scope, as_of=as_of, exclude=sorted(own))
    fold = ctx["fold"]
    scoped = bool(scope and scope.get("client"))
    known = scoped or _one_client(st, root)
    # "suggest" (a client unknown, the same series title) joins only when the store puts the earlier task on this
    # scope's client: two clients can share a title such as "Weekly sync". A scope means two clients (decide())
    on_client = _own_ids(st) if scoped else None
    events = CM.read_events(folder)
    items = CM.fold(events)
    rej = CM._rejected(events)
    adds = _add_events(events)
    names = {w for i in items for w in CM.words(i.get("owner", ""))} | {w for v in (people or {}).values() for w in CM.words(v)}
    mine = [i for i in items if i["status"] in LIVE and CM.in_call(i, call)
            and all(CM.call_key(h.get("call")) == CM.call_key(call) for h in CM.history_of(i))]
    pool = [o for o in items if o["status"] in LIVE and not CM.in_call(o, call) and _visible(o, fold)
            and not CM.from_rehearsal(o)]                   # PB-247: never compared with a rehearsal's items
    new_events: List[dict] = []
    asks: Dict[str, Optional[tuple]] = {}
    now = CM.now_iso()
    for it in mine:
        near = [o for o in pool if o.get("created", "") < it.get("created", "")
                and ID.same_person(it.get("owner") or "me", o.get("owner") or "me", people, strict=True)
                and ID.scope_match(CM._scoped(it), CM._scoped(o)) and _close(it, o, names)
                and not CM._is_rejected(rej, it, o)]
        cands = [o for o in near if on_client is None or ID.scope_match(CM._scoped(it), CM._scoped(o)) == "link"
                 or _on_client(o, on_client)]
        if not cands:
            if near and known:                              # only the title matches: the PM decides, never a join
                asks[it["id"]] = (sorted(near, key=lambda o: (-CM._overlap(it, o), o.get("created", "")))[0],
                                  W["why_client"])
            continue
        same_mod = [o for o in cands if (o["status"] == "proposal") == (it["status"] == "proposal")]
        best = sorted(cands, key=lambda o: (-CM._overlap(it, o), o.get("created", "")))[0]
        if not known:
            # the store passes every client without a scope: no join and no line, so no other client's task is quoted
            asks[it["id"]] = None
        elif len(near) > 1:                                 # an unlabelled look-alike still makes it a question
            asks[it["id"]] = (best, W["why_many"])
        elif not same_mod:
            asks[it["id"]] = (best, W["why_modality"])
        else:
            o = same_mod[0]
            new_events.append({"op": "same", "id": it["id"], "to": o["id"], "by": "app-auto", "source": "g5", "at": now})
            # the op same alone can move a due (G1 fold: the later text or owner edit brings its due, an empty due
            # takes the other's), so the due is checked on the folded result, and one G5 edit sets it when it differs
            want = _due_after_join(events, it, o)
            got = str(_joined(CM.fold(events + new_events), o["id"]).get("due") or "").strip()
            if want is not None and want != got:
                new_events.append({"op": "edit", "id": o["id"], "due": want, "source": "g5", "by": "app-auto", "at": now,
                                   "call": call})
            pool = [p for p in pool if p["id"] != o["id"]]      # one earlier task takes one mention of this call
    events = events + new_events
    items = CM.fold(events)
    lines_at = _lines_of(folder)
    adds = _add_events(events)
    # "was" is the earlier task's due before this call: its own due edits (notes, the PM) count, this call's joins
    # and G5's due edit for this call do not; the same on a rerun, when the join is already in the register
    here_ids = {x for x, a in adds.items() if CM.call_key(a.get("call")) == CM.call_key(call)}
    prior = {str(x): i for i in CM.fold([e for e in events if not (
        (e.get("op") == "same" and (str(e.get("id")) in here_ids or str(e.get("to") or "") in here_ids))
        or (e.get("op") == "edit" and e.get("source") == "g5" and CM.call_key(e.get("call")) == CM.call_key(call)))])
        for x in (i.get("ids") or [i["id"]])}
    out = {"lines": [], "events": new_events, "store": True}
    for it in items:
        if it["status"] not in LIVE or not CM.in_call(it, call):
            continue
        hist = CM.history_of(it)
        here = [h for h in hist if CM.call_key(h.get("call")) == CM.call_key(call)]
        earlier = [h for h in hist if CM.call_key(h.get("call")) != CM.call_key(call)]
        t = str((adds.get(str(here[0].get("id"))) or {}).get("t") or "") if here else ""
        pre = "[{}] ".format(t) if t else ""
        if earlier:
            first = earlier[0]
            if not any(x in fold for x in [first.get("id")]):
                continue                                    # an earlier mention this scope may not see: no line
            fa = adds.get(str(first.get("id"))) or {}
            when = str(fa.get("created") or first.get("created") or "")[:10]
            was = str((prior.get(str(first.get("id"))) or fa).get("due") or "").strip()
            due = str(it.get("due") or "").strip()
            s = W["updated"].format(text=_q(here[0].get("text") if here else it.get("text")), earlier=_q(first.get("text")),
                                    when=when)
            if due and was and due != was:
                s += W["due"].format(due=_q(due, 40), was=_q(was, 40))
            elif due and not was:
                s += W["due_new"].format(due=_q(due, 40))
            n = lines_at.get(str(first.get("id")))
            if not n:
                continue                                    # no locator for the earlier task: no line (evidence rule)
            out["lines"].append(pre + s + W["source"].format(where=W["register"].format(n=n)))
        elif it["id"] in asks:
            if asks[it["id"]] is None:
                continue
            o, why = asks[it["id"]]
            fa = adds.get(str(o["id"])) or {}
            when = str(fa.get("created") or o.get("created") or "")[:10]
            s = W["maybe"].format(earlier=_q(o.get("text")), when=when, why=why)
            n = lines_at.get(str(o["id"]))
            if not n:
                continue                                    # no locator for the earlier task: no line (evidence rule)
            out["lines"].append(pre + s + W["source"].format(where=W["register"].format(n=n)))
        else:
            out["lines"].append(pre + W["new"].format(text=_q(it.get("text"))))
    if known:                                               # without a scope a decision of another client could pass
        out["lines"] += _decisions(st, ctx, replaces, W)
    if write and new_events:                                # written once the lines are built: no join without its line
        CM.append(folder, new_events)
    return out


def _decisions(st: S.Store, ctx, replaces: List[dict], W: dict) -> List[str]:
    """May-replace lines: the decision register's `replaces` (the model's reading, PB-127) looked up among the
    decisions the scoped store shows; a decision this request may not see gives no line."""
    out = []
    for row in replaces:
        title = str(row.get("replaces") or "").strip()
        if not title:
            continue
        ids = [r[0] for r in st.q("SELECT a.entity_id FROM alias a JOIN entity e ON e.id=a.entity_id"
                                  " WHERE a.alias_norm=? AND e.type='decision'", (S.norm_alias(title),))]
        for eid in dict.fromkeys(ids):
            card = SE.entity_card(st, eid, ctx=ctx)
            quotes = [q for c in (card or {}).get("claims") or [] for q in c.get("quotes") or []]
            if not quotes:
                continue
            # the decision register or a call's files only: G5 quotes no folder file (spec section 5)
            q = next((x for x in quotes if str(x.get("uri") or "").startswith(("pacenote/", "live/"))
                      and ((x.get("locator") or {}).get("lines") or [])
                      and str(x.get("quote") or "").strip()), None)
            if q is None:
                continue                                    # a quote without a file and line is not evidence: no line
            where = W["file"].format(uri=q["uri"], n=q["locator"]["lines"][0])
            derived = W["derived"] if q.get("origin") == "derived" else ""
            out.append(W["decision"].format(title=_q(title), quote=_q(q.get("quote")), derived=derived)
                       + W["source"].format(where=where))
            break
    return out


def with_changes(section: str, lines: List[str]) -> str:
    """### What changed at the end of the ## Meeting notes section (before ### Unclear), replacing an earlier one; the
    section unchanged when there are no lines and none was there."""
    rows = section.rstrip().split("\n")
    at = next((i for i, l in enumerate(rows) if l.strip().lower().rstrip(":") == HEAD.lower()), None)
    if at is not None:
        end = next((i for i in range(at + 1, len(rows)) if rows[i].lstrip().startswith("#")), len(rows))
        rows = rows[:at] + rows[end:]
        while rows and not rows[-1].strip():
            rows.pop()
    if not lines:
        return "\n".join(rows)
    block = [HEAD] + ["- " + x for x in lines]
    un = next((i for i, l in enumerate(rows) if l.strip().lower().rstrip(":") == "### unclear"), None)
    if un is None:
        return "\n".join(rows + block)
    return "\n".join(rows[:un] + block + rows[un:])

