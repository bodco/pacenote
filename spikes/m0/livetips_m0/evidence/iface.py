"""PB-122 graph-T7 (SX3 5.6, PB-56 8.1): the evidence store behind an interface.

The evidence code (search, related, and later the server graph client) talks to a store through this surface only.
SQLite is the first implementation and is unchanged; a second one (the server graph, PB-56) has to give the same
surface. Three cuts:

    open_store(kind="sqlite", **kw) -> EvidenceStore     the one place a store is opened (was Store.open)
    apply_extraction(store, revision_id, items, ...)     the one write path for validated items
    the read functions                                   search.prepare / search / entity_card / ask_global and
                                                         related.* take an EvidenceStore, not the SQLite class

The pure helpers of PB-56 8.1 (`fold`, `find_quote`, `claim_nkey`) are public here and delegate to the SQLite store
module, so a second implementation shares one definition of them. `visible_entities` has no single function yet: it is
the scope filter that `search.prepare` builds (temp tables `_ent`, `_claim`, `_edge`); it stays inside `search.py`
until the slice loader (graph-T8) and the server variant need it as its own function.

`conn` (a DB-API connection speaking SQLite SQL) is part of the surface for now: the read functions still run their
SQL on it, so any implementation that serves them must offer a SQLite-compatible connection (the temporary G2-schema
file of graph-T8 does). No top-level import of `store` here: the module loads without the SQLite code (flag off, W2).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, List, Optional, Protocol, runtime_checkable

KINDS = ("sqlite",)

# What a store must have: the attributes and methods search.py and related.py use (checked by isinstance on
# EvidenceStore). The worker lock and the state-request log stay SQLite-store details (the worker opens a Store itself).
# search.prepare also sets one plain attribute, `_side`, on the store it is given.
SURFACE = ("path", "readonly", "fts", "conn", "close", "meta", "meta_json", "set_meta", "project_lock",
           "pending_requests", "q", "one", "apply_extraction")


@runtime_checkable
class EvidenceStore(Protocol):
    path: Path
    readonly: bool
    fts: bool
    conn: Any

    def close(self) -> None: ...

    def meta(self, key: str, default: str = "") -> str: ...

    def meta_json(self, key: str, default=None): ...

    def set_meta(self, key: str, value: str) -> None: ...

    def project_lock(self, timeout: float = 2.0): ...

    def pending_requests(self) -> List[dict]: ...

    def q(self, sql: str, args: Iterable = ()) -> list: ...

    def one(self, sql: str, args: Iterable = ()): ...

    def apply_extraction(self, revision_id: int, items: dict, **kw) -> dict: ...


def _sqlite():
    from . import store as S          # late: the interface loads without the SQLite code
    return S


def open_store(kind: str = "sqlite", **kw) -> EvidenceStore:
    """Open a store of `kind` (path, uid, root, slug, readonly as Store.open). An unknown kind is refused with the
    same exception the CLI uses, and nothing is created."""
    S = _sqlite()
    if kind != "sqlite":
        raise S.Refused("unknown store kind: {!r} (known: {})".format(kind, ", ".join(KINDS)))
    return S.Store.open(**kw)


def apply_extraction(store: EvidenceStore, revision_id: int, items: dict, **kw) -> dict:
    """The write path of validated items, whichever store holds them. SQLite: store.apply_extraction."""
    return store.apply_extraction(revision_id, items, **kw)


def fold(s: str) -> str:
    return _sqlite().fold(s)


def find_quote(text: str, quote: str):
    return _sqlite().find_quote(text, quote)


def claim_nkey(subject: str, predicate: str, modality: str, value) -> str:
    return _sqlite().claim_nkey(subject, predicate, modality, value)
