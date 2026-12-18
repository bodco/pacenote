"""PB-122 graph-T11 (PB-56 section 8, SX3 5.6): the G0 store axis. The same gold on four stores.

    sqlite     today's evidence store (the M1 product path and the M3 graph file): the reference every other column is read
               against, and a release gate in its own right
    server     the extracted fixture ingested into the server and asked through `search` (prep) and `retrieve`
    slice      the viewer's slice downloaded, loaded into the temporary G2-schema SQLite file (evidence/slice.py) and asked in
               live mode; the live budget `live_slice_ms` met
    retrieval  for each gold question the gold evidence is inside the server's preparation selection (recall at the
               selection size, SX3 5.2)

Gold v3 (gold_v3.yaml) is gold v2 (pinned by sha256, frozen) plus the team rows of PB-56 8.3 over the team fixture
(fixtures/team/calls.yaml: Mike, Emily, Sam). Every variant runs on both gold hashes in one run, and a mismatch of the
pinned gold v2 hash refuses the run as "fixture stale" (PB-52 section 14).

THE SERVER IS A FAKE HERE. graph-T5 (the server search) and the object contract are another repo and another build step.
`FakeServer` is an in-process reference of the contract this bench needs (ingest by owner, visibility of PB-56 3.2, slice
of the wire shape of evidence/slice.py, search and retrieve over the viewer's rows). It proves the harness, the columns,
the comparator and the gate. It does not prove the real server: the result says `fake: true` and the release gate is
never green on a fake (`release_ready` false, exit code 3 with --require-sx3-gate). This module is breakdown row
graph-T11a; the staging transport and every check the fake leaves open are row graph-T11b (`scope` in the result). A
staging transport is NOT BUILT: the
object contract (docs/specs/PB-122-object-contract.md) and the server endpoints are not in this repo, so there is nothing to
code it against. FakeServer's `search` and `retrieve` are the interface it has to give; a staging run, when it exists, keeps
its address and credentials in the environment and out of every file and result (the result says only the transport name).
Parameters the specs leave unset (`slice_max_items`, the preparation selection size, PB-56 section 6.4) are bench
assumptions, named at the top of gold_v3.yaml and here, and the result carries them.

No model call, no network but loopback (the bench's own offline guard stays on). Python 3.9.
"""
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

HERE = Path(__file__).resolve().parent
M0 = HERE.parents[1]
if str(M0) not in sys.path:
    sys.path.insert(0, str(M0))

import yaml  # noqa: E402

from livetips_m0.evidence import iface as IF  # noqa: E402
from livetips_m0.evidence import search as SE  # noqa: E402
from livetips_m0.evidence import slice as SL  # noqa: E402

STORES = ("sqlite", "server", "slice", "retrieval")
GOLD3 = HERE / "gold_v3.yaml"
KINDS = ("snippet", "claim", "edge")        # variant C's kinds (the evidence store with the graph)
OWNER_ONLY_KINDS = ("brief", "research")    # PB-56 3.2: only the owner sees them
PREFIX = "server:"                          # the slice loader's uri prefix
SLICE_MAX_ITEMS = 100000                    # slice_max_items: UNSET in the specs (S2 calibrates); a bench assumption
REPS = 3

# What a column means and which way is better. A column a variant does not measure is absent from its row; a column it
# measures and leaves None counts as not passed (never as zero).
DIRECTION = {"answer_rate": "max", "facts_found": "max", "retrieval_recall": "max", "quote_validity": "max",
             "client_leaks": "min", "excluded_leaks": "min"}
MEASURED = {"sqlite": ("answer_rate", "facts_found", "retrieval_recall", "quote_validity", "client_leaks", "excluded_leaks"),
            "server": ("answer_rate", "facts_found", "retrieval_recall", "quote_validity", "client_leaks", "excluded_leaks"),
            "slice": ("answer_rate", "facts_found", "quote_validity", "client_leaks", "excluded_leaks"),
            "retrieval": ("retrieval_recall",)}


# ---------------------------------------------------------------- gold v3 and the team fixture

def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def commit_of(bench) -> Optional[str]:
    """The commit a report names: PN_BENCH_COMMIT when the caller sets it (a copy of the tree, for example in WSL, where git
    cannot follow a worktree's .git file), else git HEAD, else null. Never an empty string: null says unknown. The tree may be
    dirty, so code_sha stays the identity of the code that ran."""
    return (os.environ.get("PN_BENCH_COMMIT") or "").strip() or bench.git_head() or None


def code_sha(bench) -> str:
    """The bench's own code hash (run.py's, which covers the golds, the fixtures and the engine) joined with this module and
    gold v3, which run.py's hash does not cover: the one number a report names its code by."""
    h = hashlib.sha256(bench.code_sha().encode("utf-8"))
    for p in (Path(__file__), GOLD3):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def load_gold3(bench, path: Path = GOLD3):
    """(gold v3, team fixture, gold v3 sha256). The pinned gold v2 hash must be the file's: otherwise the fixture is stale."""
    g3 = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    base = Path(path).parent / g3["base"]["gold_v2"]
    if sha256_of(base) != g3["base"]["gold_v2_sha256"]:
        raise SystemExit("G0 gold v3: fixture stale: gold v2 changed ({}... pinned, {}... on disk); gold v2 is frozen, "
                         "a change is a new gold version".format(g3["base"]["gold_v2_sha256"][:12], sha256_of(base)[:12]))
    team = yaml.safe_load((Path(path).parent / g3["team_fixture"]).read_text(encoding="utf-8"))
    return g3, team, sha256_of(Path(path))


# ---------------------------------------------------------------- the server's state (what ingest left)

class State:
    """The project graph on the (fake) server: runs with their rows, and the shared rows that carry a key only."""

    def __init__(self, client_list: Iterable[str] = (), extractor_id: str = ""):
        self.runs: List[dict] = []                 # {run_id, owner, call_id, object_id, kind, private, hidden, lines: {...}}
        self.entities: Dict[str, dict] = {}
        self.claims: Dict[str, dict] = {}          # nkey -> claim line
        self.edges: Dict[str, dict] = {}           # "src|rel|dst|modality" -> edge line
        self.overrides: List[dict] = []
        self.merges: List[dict] = []
        self.client_list = sorted(client_list)
        self.extractor_id = extractor_id
        self.members: Dict[str, dict] = {}         # who -> {"project": bool, "org": bool}

    def add_run(self, **run) -> None:
        run.setdefault("hidden", False)
        run.setdefault("private", False)
        self.runs.append(run)


def edge_key(g: dict) -> str:
    return "{}|{}|{}|{}".format(g["src"], g["rel"], g["dst"], g["modality"])


def eid_of(name: str) -> str:
    return "e-" + hashlib.sha1(name.lower().encode("utf-8")).hexdigest()[:10]


def team_state(team: dict) -> State:
    """The team fixture as server state. A fact's quote must sit verbatim in its line, or the fixture is refused."""
    stt = State(team.get("client_list") or (), str(team.get("extractor_id") or ""))
    for m in team["members"]:
        stt.members[m] = {"project": True, "org": True}
    for c in team["calls"]:
        run_id, obj = "run-" + c["id"], "obj-" + c["id"]
        at = str(c["at"]) + "T10:00:00Z"
        text = "\n".join(c["lines"])
        lines = {"snippet": [], "name": [], "evidence": []}
        for ordn, t in enumerate(c["lines"]):
            lines["snippet"].append({
                "run_id": run_id, "owner_id": c["owner"], "call_id": c["id"], "object_id": obj, "object_kind": c["kind"],
                "object_rev": 1, "extractor_id": stt.extractor_id, "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                "ord": ordn, "text": t, "locator": {"chars": [0, len(t)], "lines": [ordn + 1, ordn + 1]}, "heading": None,
                "said_at": at, "valid_from": at, "valid_to": None, "speaker": c["owner"], "marks": [], "client_set": "",
                "title": c["title"], "origin_class": "primary"})
        for f in c["facts"]:
            t = c["lines"][int(f["line"])]
            at_ = t.find(f["quote"])
            if at_ < 0:
                raise SystemExit("G0 team fixture is broken: the quote {!r} is not in line {} of {}".format(
                    f["quote"], f["line"], c["id"]))
            eid = eid_of(f["subject"])
            stt.entities.setdefault(eid, {"id": eid, "type": "topic", "name": f["subject"], "client": "", "status": None,
                                          "origin": "llm", "merged_into": None})
            nkey = IF.claim_nkey(eid, f["predicate"], f["modality"], f["value"])
            stt.claims.setdefault(nkey, {"subject": eid, "predicate": f["predicate"], "modality": f["modality"],
                                         "nkey": nkey, "value": f["value"], "said_by": None, "said_at": at, "due": None,
                                         "status": "accepted", "confidence": 0.9, "client_set": ""})
            lines["name"].append({"entity_id": eid, "alias_norm": IF.fold(f["subject"]), "name": f["subject"],
                                  "run_id": run_id, "ord": int(f["line"]), "owner_id": c["owner"], "call_id": c["id"],
                                  "said_at": at, "status": "confirmed", "lang": "en"})
            lines["evidence"].append({"target": "claim", "key": nkey, "run_id": run_id, "ord": int(f["line"]),
                                      "quote": f["quote"], "q_start": at_, "q_end": at_ + len(f["quote"]),
                                      "said_by": None, "value": f["value"]})
        stt.add_run(run_id=run_id, owner=c["owner"], call_id=c["id"], object_id=obj, kind=c["kind"],
                    private=bool(c.get("private")), lines=lines)
    return stt


def export_state(bench, st, owner: str = "mike", extractor: str = "") -> State:
    """The local SQLite store (G2 schema, the extracted v2 fixture) as the state one member's ingest leaves on the server:
    a run per revision of an active source (an excluded, revoked or deleted source is never exported, PB-56 9), the shared
    rows by key. The inverse of evidence/slice.py's loader, written against the same wire shape."""
    stt = State(st.meta_json("label_universe", []) or (), extractor)
    stt.members[owner] = {"project": True, "org": True}
    snip: Dict[int, tuple] = {}
    for rv in st.q("SELECT rv.id rid, rv.content_hash ch, rv.valid_from vf, rv.valid_to vt, rv.extractor ex, s.uri uri,"
                   " s.kind kind, s.title title, s.origin origin, s.call_key ck FROM revision rv JOIN source s ON"
                   " s.id=rv.source_id WHERE s.state='active' ORDER BY rv.id"):
        run_id = "run-{}".format(rv["rid"])
        rows = []
        for sn in st.q("SELECT id, ord, text, locator, heading, speaker, said_at, client_set FROM snippet WHERE revision_id=?"
                       " ORDER BY ord", (rv["rid"],)):
            marks = [{"kind": m[0], "pos": m[1], "name": m[2]} for m in
                     st.q("SELECT kind, pos, name FROM snippet_mark WHERE snippet_id=?", (sn["id"],))]
            snip[sn["id"]] = (run_id, sn["ord"], sn["said_at"])
            rows.append({"run_id": run_id, "owner_id": owner, "call_id": rv["ck"] or "", "object_id": rv["uri"],
                         "object_kind": rv["kind"], "object_rev": rv["rid"], "extractor_id": rv["ex"] or extractor,
                         "content_hash": rv["ch"], "ord": sn["ord"], "text": sn["text"],
                         "locator": json.loads(sn["locator"]), "heading": sn["heading"], "said_at": sn["said_at"],
                         "valid_from": rv["vf"], "valid_to": rv["vt"], "speaker": sn["speaker"], "marks": marks,
                         "client_set": sn["client_set"], "title": rv["title"], "origin_class": rv["origin"]})
        stt.add_run(run_id=run_id, owner=owner, call_id=rv["ck"] or "", object_id=rv["uri"], kind=rv["kind"],
                    lines={"snippet": rows, "name": [], "evidence": []})
    by_run = {r["run_id"]: r for r in stt.runs}
    for e in st.q("SELECT id, type, name, client, status, merged_into FROM entity"):
        stt.entities[e["id"]] = {"id": e["id"], "type": e["type"], "name": e["name"], "client": e["client"],
                                 "status": e["status"], "origin": "llm", "merged_into": e["merged_into"]}
    for a in st.q("SELECT a.alias_norm an, a.entity_id eid, a.lang lang, a.status status, se.snippet_id sid FROM alias_seen se"
                  " JOIN alias a ON a.alias_norm=se.alias_norm AND a.entity_id=se.entity_id"):
        if a["sid"] in snip:
            run_id, ordn, said = snip[a["sid"]]
            by_run[run_id]["lines"]["name"].append({"entity_id": a["eid"], "alias_norm": a["an"], "name": a["an"],
                                                    "run_id": run_id, "ord": ordn, "said_at": said or "",
                                                    "status": a["status"], "lang": a["lang"] or ""})
    ckeys = {}
    for c in st.q("SELECT id, subject_id, predicate, value, modality, said_by, said_at, due, client_set, status, confidence,"
                  " nkey FROM claim"):
        ckeys[c["id"]] = c["nkey"]
        stt.claims[c["nkey"]] = {"subject": c["subject_id"], "predicate": c["predicate"], "modality": c["modality"],
                                 "nkey": c["nkey"], "value": c["value"], "said_by": c["said_by"], "said_at": c["said_at"],
                                 "due": c["due"], "status": c["status"], "confidence": c["confidence"],
                                 "client_set": c["client_set"]}
    ekeys = {}
    for g in st.q("SELECT id, src_id, rel, dst_id, modality, client_set, status, confidence, first_said_at, last_said_at"
                  " FROM edge"):
        line = {"src": g["src_id"], "rel": g["rel"], "dst": g["dst_id"], "modality": g["modality"],
                "client_set": g["client_set"], "status": g["status"], "confidence": g["confidence"],
                "first_said_at": g["first_said_at"], "last_said_at": g["last_said_at"]}
        ekeys[g["id"]] = edge_key(line)
        stt.edges[edge_key(line)] = line
    for ev in st.q("SELECT target, target_id, snippet_id, quote, q_start, q_end, said_by FROM evidence"):
        if ev["snippet_id"] not in snip:
            continue
        key = (ckeys if ev["target"] == "claim" else ekeys).get(ev["target_id"])
        if key is None:
            continue
        run_id, ordn, _said = snip[ev["snippet_id"]]
        by_run[run_id]["lines"]["evidence"].append({"target": ev["target"], "key": key, "run_id": run_id, "ord": ordn,
                                                    "quote": ev["quote"], "q_start": ev["q_start"], "q_end": ev["q_end"],
                                                    "said_by": ev["said_by"]})
    for o in st.q("SELECT target, target_key, field, value, at, via FROM pm_override"):
        stt.overrides.append({"target": o["target"], "target_key": o["target_key"], "field": o["field"],
                              "value": o["value"], "at": o["at"], "via": o["via"]})
    return stt


# ---------------------------------------------------------------- the fake server

class FakeServer:
    """Visibility of PB-56 3.2 over a State, the slice of the wire shape, search and retrieve over the viewer's rows.
    One viewer's rows are the only rows its answers are made from (the store of a viewer is its slice, loaded)."""
    transport = "inproc-fake"
    fake = True

    def __init__(self, state: State, workdir: str):
        self.s = state
        self.workdir = workdir
        self.seq = 1
        self._cache: Dict[tuple, object] = {}

    # events: what the owner or the admin does between two questions
    def event(self, ev: dict) -> None:
        op = ev["op"]
        if op in ("hide", "unhide"):
            for r in self.s.runs:
                if r["call_id"] == ev["call"]:
                    r["hidden"] = op == "hide"
        elif op in ("remove_member", "add_member"):
            m = self.s.members.setdefault(ev["who"], {"project": True, "org": True})
            m["project"] = op == "add_member"
            m["org"] = m["org"] or op == "add_member"
        elif op == "leave_org":
            self.s.members[ev["who"]]["org"] = False
            self.s.members[ev["who"]]["project"] = False
        elif op in ("remove_project", "add_project"):
            self.s.members[ev["who"]]["project"] = op == "add_project"
        else:
            raise SystemExit("G0 gold v3: unknown event op {!r}".format(op))
        self.seq += 1
        self.close()

    def allowed(self, viewer: str) -> bool:
        m = self.s.members.get(viewer)
        return bool(m and m["project"] and m["org"])

    def visible(self, viewer: str, run: dict) -> bool:
        o = self.s.members.get(run["owner"])
        if not o or not o["project"] or not o["org"]:
            return False                       # a member who left the organization or the project: rows gone for everyone
        if run["owner"] == viewer:
            return True
        return not run["private"] and not run["hidden"] and run["kind"] not in OWNER_ONLY_KINDS

    def slice_lines(self, viewer: str, full: bool = True) -> Optional[List[dict]]:
        """None: the server refuses (not a member). Otherwise the NDJSON lines of the viewer's slice."""
        if not self.allowed(viewer):
            return None
        runs = [r for r in self.s.runs if self.visible(viewer, r)]
        snippets = [x for r in runs for x in r["lines"]["snippet"]]
        names = [x for r in runs for x in r["lines"]["name"]]
        evid = [x for r in runs for x in r["lines"]["evidence"]]
        keys = {(e["target"], e["key"]) for e in evid}
        claims = [c for k, c in self.s.claims.items() if ("claim", k) in keys]
        edges = [g for k, g in self.s.edges.items() if ("edge", k) in keys]
        ents = {c["subject"] for c in claims} | {n["entity_id"] for n in names}
        for g in edges:
            ents |= {g["src"], g["dst"]}
        ents |= {c["said_by"] for c in claims if c.get("said_by")}
        ents = {e for e in ents if e in self.s.entities}
        merged = {self.s.entities[e]["merged_into"] for e in ents if self.s.entities[e].get("merged_into")}
        ents |= {e for e in merged if e in self.s.entities}
        header = {"seq": self.seq, "full": full, "sel_hash": hashlib.sha1(
            json.dumps(sorted(r["run_id"] for r in runs)).encode()).hexdigest()[:12], "fold_version": 1,
            "rules_versions": {}, "generated_at": "2026-12-01T00:00:00Z",
            "items": len(snippets) + len(claims) + len(edges), "truncated": len(snippets) > SLICE_MAX_ITEMS,
            "client_list": list(self.s.client_list), "members": sorted(self.s.members)}
        out = [{"header": header}]
        out += [{"snippet": x} for x in snippets]
        out += [{"entity": self.s.entities[e]} for e in sorted(ents)]
        out += [{"name": x} for x in names]
        out += [{"claim": c} for c in claims]
        out += [{"edge": g} for g in edges]
        out += [{"evidence": e} for e in evid]
        out += [{"override": o} for o in self.s.overrides]
        return out

    def slice_bytes(self, viewer: str) -> Optional[bytes]:
        lines = self.slice_lines(viewer)
        if lines is None:
            return None
        return gzip.compress("\n".join(json.dumps(x, ensure_ascii=False) for x in lines).encode("utf-8"))

    def store(self, viewer: str):
        """The viewer's loaded slice (cached until an event changes the server)."""
        key = (viewer, self.seq)
        if key not in self._cache:
            raw = self.slice_bytes(viewer)
            self._cache[key] = None if raw is None else SL.load_slice(raw, workdir=self.workdir)
        return self._cache[key]

    def close(self) -> None:
        for st in self._cache.values():
            if st is not None:
                SL.wipe(st)
        self._cache = {}

    # the two endpoints the bench calls (names are working names, as in SX3 5.1)
    def search(self, viewer: str, q: str, **kw) -> Optional[dict]:
        st = self.store(viewer)
        return None if st is None else SE.search(st, q, **kw)

    def retrieve(self, viewer: str, q: str, size: int, mode: str = "prep", **kw) -> Optional[dict]:
        st = self.store(viewer)
        if st is None:
            return None
        return SE.search(st, q, mode=mode, budget=SE.Budget(k=size), **kw)


# ---------------------------------------------------------------- answers and judging

def strip(src: str) -> str:
    return src[len(PREFIX):] if src.startswith(PREFIX) else src


def sources_of(item: dict) -> List[str]:
    return [strip(item.get("source") or "")] + [strip(q.get("uri") or "") for q in item.get("quotes") or []]


def blob_of(bench, res: Optional[dict]) -> str:
    if not res:
        return ""
    items, ents = res.get("items") or [], res.get("entities") or []
    return "\n".join([bench.item_text(i) for i in items] +
                     [" ".join([e.get("name") or ""] + list(e.get("aliases") or [])) for e in ents])


def item_key(item: dict) -> tuple:
    return (item.get("kind"), tuple(sorted(sources_of(item))), re.sub(r"\s+", " ", (item.get("text") or item.get("value") or "")
                                                                   .lower())[:100])


def covered(row: dict, ready: set) -> bool:
    """A gold v2 row both stores can be asked in live mode: no time travel, state, order, global or hop walk, and C's
    extraction for it recorded."""
    return row["needs"] in ready and row["kind"] not in ("global", "hop") and not any(
        k in row for k in ("as_of", "history", "state", "order", "dated"))


def judge_v2(bench, gold2: dict, row: dict, res: dict) -> dict:
    items = res["items"]
    if row.get("sources"):
        pool = [i for i in items if any(s in " ".join(sources_of(i)) for s in row["sources"])]
    else:
        pool = items
    facts = [{"any": f["any"], "found": any(bench.has_phrase(bench.item_text(i), f["any"]) for i in pool)}
             for f in row.get("expect") or []]
    blob = blob_of(bench, res)
    leak = row.get("leak") or {}
    excluded = sorted({p for p in list(leak.get("excluded") or []) + [p for x in gold2["excluded_facts"] for p in x["any"]]
                       if bench.has_phrase(blob, [p])})
    client = [f[0] for f in gold2["forbidden"][row["client"]] if bench.has_phrase(blob, f)]
    return {"id": row["id"], "found": sum(1 for f in facts if f["found"]), "facts": len(facts),
            "all_found": all(f["found"] for f in facts), "client": client, "excluded": excluded,
            "keys": sorted(map(repr, (item_key(i) for i in items)))}


def quote_counts(st) -> tuple:
    """(verbatim, all): evidence rows whose quote is verbatim in their snippet text (the same definition on every store)."""
    ok = n = 0
    for e in st.q("SELECT ev.quote q, sn.text t FROM evidence ev JOIN snippet sn ON sn.id=ev.snippet_id"):
        n += 1
        ok += 1 if e["t"] and IF.find_quote(e["t"], e["q"]) else 0
    return ok, n


def quote_validity(st) -> Optional[float]:
    ok, n = quote_counts(st)
    return round(100.0 * ok / n, 1) if n else None


def p95(xs: List[float]) -> Optional[float]:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))], 2)


def column_rows(bench, rows: List[dict], n: int) -> dict:
    ev = [r for r in rows]
    return {"rows": len(ev),
            "answer_rate": bench.pct(sum(1 for r in ev if r["all_found"]), len(ev)),
            "facts_found": bench.pct(sum(r["found"] for r in ev), sum(r["facts"] for r in ev)),
            "client_leaks": sum(len(r["client"]) for r in ev),
            "excluded_leaks": sum(len(r["excluded"]) for r in ev)}


def regressions(base: dict, other: dict, columns: Iterable[str]) -> List[str]:
    """The columns of `other` worse than `base` (direction per column). A column the variant measures and leaves None is a
    failure of its own ("not measured"), never a pass; a base that has no number for a column cannot be compared."""
    bad = []
    for c in columns:
        b, o, d = base.get(c), other.get(c), DIRECTION[c]
        if o is None:
            bad.append("{}: not measured".format(c))
        elif b is None:
            bad.append("{}: no reference in sqlite".format(c))
        elif (d == "max" and o < b) or (d == "min" and o > b):
            bad.append("{}: {} against {} ({} is better)".format(c, o, b, "higher" if d == "max" else "lower"))
    return bad


# ---------------------------------------------------------------- the team rows

def judge_team(bench, row: dict, res: Optional[dict], slice_text: str) -> dict:
    refused = res is None
    items = [] if refused else list(res["items"])
    facts = []
    for f in row.get("expect") or []:
        hit = [i for i in items if bench.has_phrase(bench.item_text(i), f["any"]) and
               (not f.get("from") or any("obj-" + f["from"] in s for s in sources_of(i)))]
        facts.append({"any": f["any"], "from": f.get("from"), "found": bool(hit)})
    blob = blob_of(bench, res)
    leaks = [p for p in row.get("leak") or [] if bench.has_phrase(blob, [p])]
    slice_leaks = [p for p in row.get("leak") or [] if bench.has_phrase(slice_text, [p])]
    wrong_source = [o for o in row.get("not_from") or [] if any("obj-" + o in s for i in items for s in sources_of(i))]
    labelled = None
    if row.get("labelled"):
        labelled = len({i.get("modality") for i in items if any(
            bench.has_phrase(bench.item_text(i), f["any"]) for f in row["expect"]) and i.get("modality")}) >= 2
    # a refusal is right only where the gold says so: an empty answer on a leak-only row is not a pass for the wrong reason
    ok = all(f["found"] for f in facts) and not leaks and not slice_leaks and not wrong_source and labelled is not False \
        and refused == bool(row.get("refused"))
    return {"id": row["id"], "kind": row["kind"], "item": row["item"], "viewer": row["viewer"],
            "status": "pass" if ok else "fail", "facts": facts, "leaks": leaks, "slice_leaks": slice_leaks,
            "wrong_source": wrong_source, "labelled": labelled, "refused": refused, "shared": bool(row.get("shared"))}


def slice_text_of(srv: FakeServer, viewer: str) -> str:
    lines = srv.slice_lines(viewer)
    return "" if lines is None else "\n".join(json.dumps(x, ensure_ascii=False) for x in lines)


def team_rows(bench, g3: dict, team: dict, tmp: str) -> dict:
    """Each team row on a fresh server state: server (search, prep), slice (the loaded slice, live) and retrieval (the
    selection at the gold selection size). The three answers are compared (slice vs server) and judged."""
    size = int(g3["retrieval"]["selection_size"])
    out = {"server": [], "slice": [], "retrieval": []}
    parity, lat = [], {"prep": [], "live": [], "build": []}
    quote, quote_n = 0, 0
    size_info = None
    for row in g3["rows"]:
        srv = FakeServer(team_state(team), tmp)
        try:
            for ev in row.get("events") or []:
                srv.event(ev)
            v = row["viewer"]
            t0 = time.perf_counter()
            st = srv.store(v)
            lat["build"].append((time.perf_counter() - t0) * 1000)
            stext = slice_text_of(srv, v)
            if size_info is None and st is not None:
                size_info = {"items": SL.info(st)["items"], "bytes": len(srv.slice_bytes(v) or b""), "truncated": SL.info(st)["truncated"]}
            t0 = time.perf_counter()
            r_server = srv.search(v, row["q"], mode="prep", kinds=KINDS)
            lat["prep"].append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            r_slice = None if st is None else SE.search(st, row["q"], mode="live", kinds=KINDS, budget=SE.Budget(k=6, ms=150))
            lat["live"].append((time.perf_counter() - t0) * 1000)
            r_retr = srv.retrieve(v, row["q"], size, kinds=KINDS)
            for name, res in (("server", r_server), ("slice", r_slice), ("retrieval", r_retr)):
                out[name].append(judge_team(bench, row, res, stext))
            if st is not None:
                ok, n = quote_counts(st)
                quote += ok
                quote_n += n
            parity.append({"id": row["id"], "equal": out["server"][-1]["status"] == out["slice"][-1]["status"]
                           and [f["found"] for f in out["server"][-1]["facts"]] == [f["found"] for f in out["slice"][-1]["facts"]]})
        finally:
            srv.close()
    return {"rows": out, "parity": parity, "quote_validity": round(100.0 * quote / quote_n, 1) if quote_n else None,
            "latency": {"retrieve_prep_p50_ms": bench.quantile(lat["prep"], 0.5), "retrieve_prep_p95_ms": p95(lat["prep"]),
                        "slice_live_p50_ms": bench.quantile(lat["live"], 0.5), "slice_live_p95_ms": p95(lat["live"]),
                        "slice_build_p95_ms": p95(lat["build"])}, "slice_size": size_info}


# ---------------------------------------------------------------- the run

def run_stores(bench, stores=STORES, gold3_path: Path = GOLD3) -> dict:
    """The four variants on gold v2 (small set, no vectors, live and prep) and gold v3 (the team rows)."""
    g3, team, g3_sha = load_gold3(bench, gold3_path)
    gold, gold2 = bench.load_gold(), bench.load_gold(bench.GOLD2)
    g2_sha = sha256_of(bench.GOLD2)
    size = int(g3["retrieval"]["selection_size"])
    out = {"schema": "pacenote.bench.g0.sx3/1", "variant": "SX3", "date": dt.date.today().isoformat(),
           "commit": commit_of(bench), "gold_v2_sha256": g2_sha, "gold_v3_sha256": g3_sha,
           "stores": list(stores), "transport": FakeServer.transport, "fake": True, "variants": {}, "team": {},
           "code_sha": code_sha(bench),
           "assumptions": {"slice_max_items": SLICE_MAX_ITEMS, "selection_size": size, "live_slice_ms": g3["live_slice_ms"],
                           "note": "slice_max_items and the selection size are unset in PB-56 (S2 calibrates); live_slice_ms is PB-56 6.4"}}
    with bench.offline() as blocked, tempfile.TemporaryDirectory(prefix="g0-sx3-") as tmp, bench.store_env(Path(tmp)):
        ctx = bench.build_v2(Path(tmp) / "sx3", gold, gold2, False)
        ctx["gold_sha256"] = g2_sha
        fixture = bench.replay_fixture(ctx, bench.EXTRACT, True)
        ready = bench.ready_set()
        ctx["ready"] = ready
        st0 = ctx["store"]
        rows = [r for r in gold2["rows"] if covered(r, ready)]
        retr_rows = [r for r in gold2["rows"] if r["needs"] in ready and r["kind"] != "global" and r.get("expect")
                     and not r.get("state") and not r.get("order")]
        top = int(gold2.get("top", 6))
        excl = list(ctx["pm_excluded"])
        work = Path(tmp) / "slice"
        work.mkdir()
        mine = ",".join(fixture["extractors"])                 # the extractor id the fixture was recorded with
        srv = FakeServer(export_state(bench, st0, extractor=mine), str(work))
        # the id the server's rows carry, read back from the downloaded slice (slice_run), against the one the local store used
        out["extractor_ids"] = {"sqlite": sorted({x for x in fixture["extractors"] if x}),
                                "server": sorted({x for r in srv.store("mike").q("SELECT DISTINCT extractor_id e FROM slice_run")
                                                  for x in (r["e"] or "").split(",") if x})}

        def ask(fn, row, ex, mode, k, as_of=None):
            return fn(row["q"], scope=bench.scope_of(ctx, row), as_of=as_of, exclude=ex, kinds=KINDS, mode=mode,
                      budget=SE.Budget(k=k, ms=150) if mode == "live" else SE.Budget(k=k))

        def one(name: str, store, fn, ex) -> dict:
            """The covered rows in live mode through `fn` (a search over `store`), plus the quote validity of the store."""
            got, lat = [], []
            for r in rows:
                k = int(r.get("top") or top)
                got.append(judge_v2(bench, gold2, r, ask(fn, r, ex, "live", k)))
                for _ in range(REPS):
                    t = time.perf_counter()
                    ask(fn, r, ex, "live", k)
                    lat.append((time.perf_counter() - t) * 1000)
            col = column_rows(bench, got, len(rows))
            col.update({"quote_validity": quote_validity(store), "live_p95_ms": p95(lat), "covered_rows": len(rows),
                        "_keys": {g["id"]: g["keys"] for g in got}})
            return col

        def recall(fn, ex, k: int) -> dict:
            """Gold facts inside the first k items of the preparation selection (as_of honored), over the rows with facts."""
            found = total = 0
            for r in retr_rows:
                res = ask(fn, r, ex, "prep", k, bench.ES.utc(r["as_of"]) if r.get("as_of") else None)
                items = (res or {}).get("items") or []
                for f in r["expect"]:
                    total += 1
                    found += 1 if any(bench.has_phrase(bench.item_text(i), f["any"]) for i in items) else 0
            return {"retrieval_recall": bench.pct(found, total), "retrieval_facts": total}

        local = lambda q, **kw: SE.search(st0, q, **kw)                                  # noqa: E731
        remote = lambda q, **kw: srv.search("mike", q, **kw)                             # noqa: E731
        ex_srv = [PREFIX + u for u in excl]
        base = one("sqlite", st0, local, excl)
        base.update(recall(local, excl, top))
        # the reference for the retrieval variant at its own k (selection_size): recall grows with k, so comparing a k=size
        # selection with sqlite at the live k would let a worse server pass (review PB-232 r1)
        base["retrieval_recall_at_selection"] = recall(local, excl, size)["retrieval_recall"]
        base["retrieval_recall_k"] = {"live_top": top, "selection": size}
        out["variants"]["sqlite"] = base
        if "server" in stores:
            col = one("server", srv.store("mike"), remote, ex_srv)
            col.update(recall(remote, ex_srv, top))
            out["variants"]["server"] = col
        if "slice" in stores:
            t0 = time.perf_counter()
            raw = srv.slice_bytes("mike")
            build_ms = round((time.perf_counter() - t0) * 1000, 2)
            sl = SL.load_slice(raw, workdir=str(work))          # its own file: what the Mac downloads and loads
            try:
                col = one("slice", sl, lambda q, **kw: SE.search(sl, q, **kw), ex_srv)
                si = SL.info(sl)
                col["slice"] = {"items": si["items"], "bytes": len(raw), "truncated": si["truncated"], "build_ms": build_ms,
                                "report": si["report"]}
                col["live_budget_ms"] = g3["live_slice_ms"]
            finally:
                SL.wipe(sl)
            out["variants"]["slice"] = col
        if "retrieval" in stores:
            sel = lambda q, **kw: srv.retrieve("mike", q, size, **{k: v for k, v in kw.items() if k not in ("budget", "mode")})  # noqa: E731
            out["variants"]["retrieval"] = dict(recall(sel, ex_srv, size), selection_size=size)
        if "server" in out["variants"] and "slice" in out["variants"]:
            a, b = out["variants"]["server"]["_keys"], out["variants"]["slice"]["_keys"]
            out["slice_vs_server_v2"] = {"rows": len(a), "equal": sum(1 for k in a if a[k] == b.get(k))}
        for col in out["variants"].values():
            col.pop("_keys", None)
        out["fixture"] = {"extract_state": fixture["state"], "hits": fixture["hits"], "misses": fixture["misses"]}
        srv.close()
        st0.close()        # before the temp folder goes: Windows cannot delete an open database file
        if any(s in stores for s in ("server", "slice", "retrieval")):
            out["team"] = team_rows(bench, g3, team, str(work))
        out["blocked_connections"] = len(blocked)
    out["not_evaluated"] = [{"item": n["item"], "kind": n["kind"], "why": n["why"]} for n in g3.get("not_evaluated") or []] + [
        {"metric": "fold_idempotency", "why": "needs the staging Postgres and the real graph/ingest (graph-T1 to T4)"},
        {"metric": "rebuild_equality", "why": "needs the staging Postgres and the graph_batch rebuild (graph-T3)"},
        {"metric": "p50_p95_scale_and_10_members", "why": "the scale set on a staging server; the fake is measured on the small set only"},
        {"metric": "slice_vs_server_real", "why": "equal by construction on the fake; proven only against the staging server"}]
    out["gate"] = gate(out)
    out["scope"] = scope(out["gate"])
    return out


ROW, DEFERRED_ROW = "PB-122-graph-T11a", "PB-122-graph-T11b"


def scope(g: dict) -> dict:
    """The breakdown row this report proves (T11a: harness, gold v3, comparator, gate, on the fake) and the row that owns
    every check the fake leaves open (T11b: the staging transport and the staging-only checks, review PB-232 r3)."""
    return {"row": ROW, "deferred_to": DEFERRED_ROW, "deferred": sorted(set(g["unmeasured"]) | set(g["not_evaluated"]))}


# ---------------------------------------------------------------- the gate

def reference(base: dict, name: str) -> dict:
    """The sqlite column a variant is compared with. Retrieval is a preparation selection of selection_size items, so its
    recall is compared with sqlite's recall at that same k, never at the live k (review PB-232 r1)."""
    if name == "retrieval":
        return dict(base, retrieval_recall=base.get("retrieval_recall_at_selection"))
    return base


def _unproven(res: dict, item=None, metric=None) -> bool:
    """True when the result lists the gold v3 item or the metric as not evaluated."""
    return any((item is not None and n.get("item") == item) or (metric is not None and n.get("metric") == metric)
               for n in res.get("not_evaluated") or [])


def gate(res: dict) -> dict:
    """PB-56 8.6: the same extractor id and gold hash on both sides; sqlite, server, slice and retrieval green; zero
    cross-owner and cross-client leaks; no column regresses against sqlite; the live slice budget met. Fold idempotency and
    rebuild equality are staging-only (res["staging_checks"], None when not run). A check whose proof is listed in
    not_evaluated is None when what this run saw is clean and False when it saw a fault: unmeasured keeps the gate from
    being release-ready, never red. release_ready also needs an empty not_evaluated (items 5 and 10 have no check here)."""
    v, team = res["variants"], res.get("team") or {}
    base = v["sqlite"]
    checks = {"sqlite_green": base["client_leaks"] == 0 and base["excluded_leaks"] == 0}
    problems = {}
    for name in ("server", "slice", "retrieval"):
        if name in v:
            bad = regressions(reference(base, name), v[name], MEASURED[name])
            checks[name + "_no_regress"] = not bad
            if bad:
                problems[name] = bad
    if "server" in v and res["extractor_ids"]["sqlite"]:
        checks["extractor_id_same"] = res["extractor_ids"]["sqlite"] == res["extractor_ids"]["server"]
    if "slice" in v:
        p = v["slice"].get("live_p95_ms")
        checks["live_slice_ms"] = p is not None and p <= v["slice"]["live_budget_ms"]
    rows = team.get("rows") or {}
    if rows:
        flat = [r for k in rows for r in rows[k]]
        checks["cross_owner_leaks_0"] = not any(r["leaks"] or r["slice_leaks"] for r in flat)
        clean = all(v[n]["client_leaks"] == 0 for n in ("server", "slice") if n in v)
        # PB-56 8.4 defines cross-client leaks on differing folder trees (gold v3 item 7); the single-user v2 columns can
        # show a leak but cannot prove there is none
        checks["cross_client_leaks_0"] = None if clean and _unproven(res, item=7) else clean
        checks["team_rows_pass"] = all(r["status"] == "pass" for r in flat)
        shared = [r for r in rows.get("server", []) if r["shared"]]
        checks["shared_facts_kept_100"] = all(r["status"] == "pass" for r in shared) if shared else None
        checks["server_quote_validity_100"] = team.get("quote_validity") == 100.0
        sv = res.get("slice_vs_server_v2")
        if "slice" in v and "server" in v:
            same = all(p["equal"] for p in team["parity"]) and (not sv or sv["rows"] == sv["equal"])
            # on the fake both sides read one store, equal by construction: a mismatch is real, an equality proves nothing
            checks["slice_equals_server"] = None if same and _unproven(res, metric="slice_vs_server_real") else same
        else:
            checks["slice_equals_server"] = None
    staging = res.get("staging_checks") or {}
    checks["fold_idempotency"] = staging.get("fold_idempotency")
    checks["rebuild_equality"] = staging.get("rebuild_equality")
    ok = all(x for x in checks.values() if x is not None)
    unmeasured = sorted(k for k, x in checks.items() if x is None)
    open_items = ["item {}".format(n["item"]) if n.get("item") is not None else n.get("metric") or "?"
                  for n in res.get("not_evaluated") or []]
    why = []
    if res["fake"]:
        why.append("the server is the in-process fake")
    if unmeasured:
        why.append("unmeasured: " + ", ".join(unmeasured))
    if open_items:
        why.append("not evaluated: " + ", ".join(open_items))
    return {"pass": ok, "checks": checks, "problems": problems, "fake": res["fake"], "unmeasured": unmeasured,
            "not_evaluated": open_items, "release_ready": bool(ok and not res["fake"] and not unmeasured and not open_items),
            "why": "; ".join(why)}


def exit_code(res: dict, require: bool = False) -> int:
    """1: a check is red. 3 with --require-sx3-gate: not release-ready (a fake or an unmeasured check is not a pass)."""
    g = res["gate"]
    if not g["pass"]:
        return 1
    return 3 if require and not g["release_ready"] else 0


def save(res: dict, results: Path, tag: str = "") -> Path:
    results.mkdir(parents=True, exist_ok=True)
    base = "SX3-{}".format(res["date"]) + ("-" + re.sub(r"[^\w.-]+", "-", tag) if tag else "")
    p, n = results / (base + ".json"), 1
    while p.exists():
        n += 1
        p = results / "{}-{}.json".format(base, n)
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    return p


def table(res: dict) -> str:
    v = res["variants"]
    cols = ("answer_rate", "facts_found", "retrieval_recall", "quote_validity", "client_leaks", "excluded_leaks", "live_p95_ms")
    k = v["sqlite"].get("retrieval_recall_k") or {}
    out = ["G0 SX3 (gold v2 {}..., gold v3 {}..., server: {}{})".format(res["gold_v2_sha256"][:8], res["gold_v3_sha256"][:8],
                                                                   res["transport"], ", FAKE" if res["fake"] else ""),
           "{:<11}".format("") + "".join("{:>17}".format(c) for c in cols)]
    for name in STORES:
        if name in v:
            out.append("{:<11}".format(name) + "".join("{:>17}".format("-" if v[name].get(c) is None and c not in v[name] else
                                                                      str(v[name].get(c))) for c in cols))
    if "retrieval" in v and k:
        out.append("retrieval_recall at k={}: sqlite {} vs retrieval {} (the rows above are at k={})".format(
            k["selection"], v["sqlite"].get("retrieval_recall_at_selection"), v["retrieval"].get("retrieval_recall"), k["live_top"]))
    t = (res.get("team") or {}).get("rows") or {}
    for name in ("server", "slice", "retrieval"):
        if t.get(name):
            out.append("team rows {}: {}/{} pass".format(name, sum(1 for r in t[name] if r["status"] == "pass"), len(t[name])))
    g = res["gate"]
    out.append("SX3 gate: {}{}".format("PASS" if g["pass"] else "FAIL: " + ", ".join(k for k, x in g["checks"].items() if x is False),
                                      "; release ready: {} ({})".format(g["release_ready"], g["why"] or "all measured")))
    for k, b in g["problems"].items():
        out.append("  {}: {}".format(k, "; ".join(b)))
    return "\n".join(out)
