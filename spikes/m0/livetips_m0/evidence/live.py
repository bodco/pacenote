"""PB-54 GraphRAG G4: project memory during the live call (docs/specs/PB-54-g4-live.md).

The one interface the live engine calls (owner decision 27.11: the source behind it can later be a server-made
snapshot without touching the tip path):

    LiveMemory.for_call(cfg, brief_path, scope, call_prefix) -> LiveMemory | None   None: flag off or no uid
    mem.load()             the G3 snapshot into memory (call start, background); no store open, no network, no model
    mem.passages(text)     in-memory match for HELP NOW and typed questions (the request path)
    mem.search(text)       search(mode="live") on the read-only store, for background callers only
    mem.cached(text)       a finished background search of this question, else []

Before every use one stat of the snapshot file and of the state-request log: a change (the reconcile rewrote the
snapshot after a hide or revoke, or a request is still pending in the log) reloads the snapshot and clears the cached
background results (G2 section 11.4). Nothing here raises into a tip: every failure gives None or [].
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional

from . import enabled
from . import related as REL
from . import search as SE
from . import store as S
from ..sheet import lookup as LK

LIMITS = {"items": 4, "chars": 4000, "quote_chars": 300, "search_k": 4, "search_chars": 6000}
# No ms cut on the store search: it runs off the request path, and search() checks the time only after all its
# queries, so on a busy Mac a cut turned a finished result into nothing (fix round 2).


def stem_of_brief(brief_path) -> str:
    """The snapshot's stem (related.call_stem: the sheet base without "prep-") from the call's brief path."""
    name = Path(str(brief_path or "")).name
    if not name.endswith(".brief.md"):
        return ""
    base = name[: -len(".brief.md")]
    return base[len("prep-"):] if base.startswith("prep-") else base


def _norm_scope(sc: Optional[dict]):
    if not isinstance(sc, dict) or not sc.get("client"):
        return None
    return (sc.get("client"), tuple(sorted(sc.get("others") or [])))


def _under(uri: str, folders: List[str]) -> bool:
    u = REL.nfc(uri or "")
    return any(u == f or u.startswith(f.rstrip("/") + "/") for f in (REL.nfc(x) for x in folders) if f)


def late_client(doc: dict, scope: Optional[dict]) -> dict:
    """G3 7.4: when the call's scope differs from the build's, keep only what rests on the own client's folders of
    today's scope (items, card names, aliases); everything else is dropped for this call."""
    if _norm_scope(scope) is None or _norm_scope(scope) == _norm_scope(doc.get("scope")):
        return doc
    own = list((scope.get("folders") or {}).get(scope["client"]) or [])

    def ok(uris) -> bool:
        uris = [u for u in uris or [] if u]
        return bool(uris) and all(_under(u, own) for u in uris)
    items = []
    for it in doc.get("items") or []:
        uris = list(it.get("quote_uris") or []) + [q.get("uri") for q in it.get("quotes") or []]
        if ok(uris) and all(ok(p.get("rests_on")) for p in it.get("path") or []):
            items.append(it)
    cards = []
    for c in doc.get("cards") or []:
        if ok(c.get("name_rests_on")):
            cards.append(dict(c, aliases=[a for a in c.get("aliases") or [] if ok(a.get("rests_on"))]))
    return dict(doc, items=items, cards=cards, late_client=True)


def _cut(text: str, n: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _slug(stem: str) -> str:
    """The title part of a call or preparation stem (YYYY-MM-DD-HHMM-<slug>), as lt prep-check matches them."""
    m = re.match(r"^\d{4}-\d\d-\d\d-\d{4}-(.+)$", stem or "")
    return m.group(1) if m else ""


def find_stem(store_path, sheet_id: str, call_stem: str = "") -> str:
    """The stem of the snapshot written for this sheet: the call's own brief and sheet are copies of the preparation's
    (lt prep-check adopts them under the call's file name), so the call's name is not the preparation's stem; the
    sheet id is the same in both. A sheet id names the day and a person, so two calls of one day can share it: when
    the call's title slug is known, only a snapshot of the same slug counts. The newest match wins; "" when none."""
    if not sheet_id:
        return ""
    want = _slug(call_stem)
    best = ("", "")
    try:
        files = sorted(REL.snap_dir(store_path).glob("*.evidence.json"))
    except OSError:
        return ""
    for f in files:
        doc = REL._read_json(f) or {}
        stem = str(doc.get("stem") or f.name[: -len(".evidence.json")])
        if str(doc.get("sheet_id") or "") != sheet_id or (want and _slug(stem) != want):
            continue
        if str(doc.get("built_at") or "") >= best[1]:
            best = (stem, str(doc.get("built_at") or ""))
    return best[0]


class LiveMemory:
    def __init__(self, store_path, stem: str, scope: Optional[dict] = None, call_prefix: str = "", config=None,
                 sheet_id: str = ""):
        self.store_path = Path(store_path)
        self.stem = stem
        self.sheet_id = sheet_id
        self.scope = scope
        self.call_prefix = os.path.basename(call_prefix or "")
        self.config = config
        self.doc: Optional[dict] = None
        self._sig = None
        self._cache: Dict[str, List[dict]] = {}
        self._items: List[tuple] = []
        self._gen = 0               # bumped by every load(): a search that overlapped a reload keeps nothing
        self._lock = threading.Lock()

    @classmethod
    def for_call(cls, cfg: dict, brief_path, scope: Optional[dict], call_prefix: str = "",
                 sheet_id: str = "") -> Optional["LiveMemory"]:
        """None with the flag off (cfg features or LT_EVIDENCE=1) or without the project's uid. The stem: the config's,
        else the brief's when it is the preparation's own (prep-...), else found by the sheet id at load()."""
        cfg = cfg if isinstance(cfg, dict) else {}
        if not enabled(cfg):
            return None
        ev = cfg.get("evidence") if isinstance(cfg.get("evidence"), dict) else {}
        try:
            sp = ev.get("store") or (str(S.store_path(ev["uid"])) if ev.get("uid") else "")
        except S.Refused:
            sp = ""
        if not sp:
            return None
        bp = Path(str(brief_path or "")).name
        stem = str(ev.get("stem") or (stem_of_brief(brief_path) if bp.startswith("prep-") else ""))
        return cls(sp, stem, scope, call_prefix, cfg, sheet_id=str(sheet_id or ""))

    # ------------------------------------------------------------ the snapshot (the source behind the interface)
    def _paths(self) -> tuple:
        """The files whose change means "reload": the snapshot, the state-request log, the store and its WAL. Strings
        built once per stem, so the check on the request path is four os.stat calls."""
        if getattr(self, "_paths_for", None) != self.stem:
            sp = str(self.store_path)
            self._paths_cache = (str(REL.snap_dir(self.store_path) / (self.stem + ".evidence.json")),
                                 str(self.store_path.with_suffix("")) + ".state-requests.jsonl", sp, sp + "-wal")
            self._paths_for = self.stem
        return self._paths_cache

    def _signature(self):
        """A state-only pass during the call writes the store (its WAL, or the file itself once the writer's last
        connection checkpoints and removes the WAL), the reconcile rewrites the snapshot, a pending request is a log
        line: any of them reloads, so neither the snapshot nor a cached background result outlives a hide or revoke."""
        out = []
        for p in self._paths():
            try:
                st = os.stat(p)
                out.append((st.st_ino, st.st_size, st.st_mtime_ns))
            except OSError:
                out.append(None)
        return tuple(out)

    def load(self, resolve: bool = True) -> Optional[dict]:
        """resolve: find the stem by the sheet id when it is not known (call start, background only)."""
        if resolve and not self.stem and self.sheet_id:
            self.stem = find_stem(self.store_path, self.sheet_id, self.call_prefix.rstrip(".").split(".")[0])
        sig = self._signature()
        doc = None
        if self.stem:
            try:
                doc = REL.load_snapshot("", self.stem, config=self.config, store_path=self.store_path)
            except Exception:  # noqa: BLE001  a damaged file: the call runs as today
                doc = None
        if doc is not None:
            doc = late_client(doc, self.scope)
        index = self._index(doc) if doc else []
        with self._lock:
            # the same files as the last load (the call start's load and a request's reload racing): the cached
            # background results stay; any change of the snapshot, the log or the store drops them (G2 11.4)
            changed = self._gen == 0 or (sig, self.stem) != (self._sig, getattr(self, "_loaded_stem", None))
            self.doc, self._sig, self._items, self._loaded_stem = doc, sig, index, self.stem
            if changed:
                self._cache = {}
                self._gen += 1
        return doc

    @staticmethod
    def _index(doc: dict) -> List[tuple]:
        """Per item, once per load: its terms, the normalised names and aliases of its path cards, its passage; so the
        match on the request path is set arithmetic only."""
        cards = {c.get("id"): c for c in doc.get("cards") or []}
        titles = {s.get("uri"): s.get("title") or "" for s in doc.get("sources") or []}
        out = []
        for it in doc.get("items") or []:
            names = []
            for p in it.get("path") or []:
                c = cards.get(p.get("id"))
                if c:
                    names += [c.get("name") or ""] + [a.get("alias") or "" for a in c.get("aliases") or []]
            hay = " ".join([it.get("text") or "", it.get("reason") or ""] + [x.get("quote") or "" for x in it.get("quotes") or []]
                           + names)
            said = [" " + S.norm_alias(" ".join(LK.WORD_RX.findall(a))) + " " for a in names if len(a.strip()) >= 3]
            out.append((set(LK.terms(hay)), said, LiveMemory._passage(it, titles)))
        return out

    def _fresh(self) -> Optional[dict]:
        """One stat of the snapshot and of the log; a change reloads (a hide or revoke during the call)."""
        if self._signature() != self._sig:
            return self.load(resolve=False)
        return self.doc

    # ------------------------------------------------------------ the request path: memory only
    def passages(self, text: str, k: Optional[int] = None, chars: Optional[int] = None) -> List[dict]:
        """The snapshot items that match the question, as {"src", "date", "text"} passages; [] when none."""
        try:
            doc = self._fresh()
        except Exception:  # noqa: BLE001
            return []
        if not doc or not doc.get("items") or not (text or "").strip():
            return []
        k = int(k or LIMITS["items"])
        chars = int(chars or LIMITS["chars"])
        q = set(LK.terms(text))
        qn = " " + S.norm_alias(" ".join(LK.WORD_RX.findall(text))) + " "
        scored = []
        for n, (terms, said_names, passage) in enumerate(self._items):
            hit = len(q & terms)
            said = sum(1 for a in said_names if a in qn)
            if said or hit >= 2:
                scored.append((-(hit + 2 * said), n, passage))
        scored.sort(key=lambda x: (x[0], x[1]))
        out, used = [], 0
        for _s, _n, p in scored:
            if used + len(p["text"]) > chars:
                continue
            out.append(dict(p))
            used += len(p["text"])
            if len(out) >= k:
                break
        return out

    @staticmethod
    def _passage(it: dict, titles: Dict[str, str]) -> dict:
        qs = it.get("quotes") or []
        uri = (qs[0].get("uri") if qs else "") or ""
        said = (qs[0].get("said_at") if qs else "") or ""
        lines = [_cut(it.get("reason"), 160)] if it.get("reason") else []
        if it.get("kind") == "snippet" or not qs:
            lines.append(_cut(it.get("text"), LIMITS["quote_chars"]))
        else:
            if _cut(it.get("text"), 9999) != _cut(qs[0].get("quote"), 9999):
                lines.append(_cut(it.get("text"), 200))
            lines += ['"{}" ({})'.format(_cut(x.get("quote"), LIMITS["quote_chars"]), it.get("modality") or "statement")
                      for x in qs[:2]]
        return {"src": titles.get(uri) or uri or "project memory", "date": str(said)[:10], "text": "\n".join(lines),
                "uri": uri}

    # ------------------------------------------------------------ background only: the store
    def search(self, text: str) -> List[dict]:
        """search(mode="live") for a question the snapshot does not answer. Opens the store read-only in the calling
        thread (one connection per call), no query vector, no topics; the call's own files are dropped. The result is
        kept for cached(). A hide or revoke that lands while it runs (the snapshot reloads, now or by the check after
        the search) drops the whole result: it was read before the hide (G2 11.4)."""
        key = " ".join(LK.terms(text))
        if not key:
            return []
        try:
            self._fresh()
            with self._lock:
                gen = self._gen
            st = S.Store.open(path=self.store_path, readonly=True)
        except Exception:  # noqa: BLE001  no store yet, corrupt, newer schema: the call runs as today
            return []
        try:
            res = SE.search(st, text, scope=self.scope, kinds=("snippet", "claim", "edge"), mode="live",
                            budget=SE.Budget(k=LIMITS["search_k"] + 2, chars=LIMITS["search_chars"],
                                             ms=0, hops=1))
        except Exception:  # noqa: BLE001
            return []
        finally:
            st.close()
        out = []
        for it in res.get("items") or []:
            uri = it.get("source") or ""
            uris = [uri] + [q.get("uri") or "" for q in it.get("quotes") or []]
            # the call's own files, and this preparation's own sheet and brief (prep-<stem>.*): derived from the rest
            own = [x for x in (self.call_prefix, ("prep-" + self.stem + ".") if self.stem else "") if x]
            if any(x in os.path.basename(u) for u in uris if u for x in own):
                continue
            body = it.get("text") or ""
            if it.get("kind") == "claim" and it.get("value"):
                body += " (" + str(it["value"]) + ")"
            out.append({"src": it.get("title") or uri or "project memory", "date": str(it.get("said_at") or "")[:10],
                        "text": _cut(body, 900), "uri": uri})
            if len(out) >= LIMITS["search_k"]:
                break
        try:
            self._fresh()           # a hide during the search that no request has reloaded for yet
        except Exception:  # noqa: BLE001
            return []
        with self._lock:
            if self._gen != gen:
                return []
            self._cache[key] = out
        return out

    def cached(self, text: str) -> List[dict]:
        try:
            self._fresh()
        except Exception:  # noqa: BLE001
            return []
        with self._lock:
            return list(self._cache.get(" ".join(LK.terms(text))) or [])
