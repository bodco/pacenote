#!/usr/bin/env python3
"""PB-50 GraphRAG G0: a synthetic benchmark of the call context, so every later GraphRAG step (G1 identity, G2 evidence
store, G3 preparation, G4 live, G5 after the call) shows with numbers whether the context got better.

Offline and deterministic: no model call, no network but the fixture site the harness serves on 127.0.0.1. It replays
three target calls of fixtures/northpoint (invented data, two clients that both have an "item 13") through the code the
app runs today and measures what the engine assembles BEFORE the model:

  prep     sheet.build (route codex, the real per-pass budget) with a responder that only records the packed prompt;
           gold facts found in its ## Sources = coverage, the other client's facts there = scope leaks
  live     lookup.snippets over the background FolderIndex, as engine._project_snippets runs it without lt and without
           the model's extra queries; the expected source in the top N = answer rate; p50/p95 of the warm lookup
  after    commitments.record_notes with the call's notes into the register; duplicates of an existing item, items of
           the other client's "item 13" in the call's Tracker (since PB-73 read within the call's client scope, as the
           preparation reads it), "we will try" items that stand as open commitments.
           Since G1 (PB-51) record_notes first migrates the fixture register once (as the app does on its first write),
           and the identity suggestions it leaves to the PM are counted, with the duplicates left if the PM confirms all

  python3 bench/g0/run.py --variant A            # prints the table, writes results/A-<date>.json (never over an existing one; --tag x: A-<date>-x.json)
  python3 bench/g0/run.py --variant B --set small   # gold v2 on the small set only (default: small and scale)
  python3 bench/g0/run.py --compare A C          # the newest result of each, metric by metric
  python3 bench/g0/run.py --regen-register       # rebuild fixtures/.../live/commitments.jsonl from the past notes

Variant A = the current code. PB-52 G2 (S2) adds B (the evidence store's snippets and FTS5 over every call and file,
scope and time on, no entities, edges or topics) and C (B plus entities, claims, edges, hops; its extraction comes
from the checked-in fixture keyed by seg_hash, recorded in S3), and gold v2 (gold_v2.yaml, spec section 14.2) on the
small set and on the seeded scale set. Every variant answers the v1 targets (the existing columns: B and C replace
the live lookup only, preparation and after-call stay A's until G3) and every gold v2 row (the new columns).
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types
import unicodedata
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
M0 = HERE.parents[1]
if str(M0) not in sys.path:
    sys.path.insert(0, str(M0))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))       # g0_sx3.py, the store axis (PB-122 graph-T11)

import yaml  # noqa: E402

from livetips_m0 import call_layout as CL  # noqa: E402
from livetips_m0 import client_scope as CS  # noqa: E402
from livetips_m0 import commitments as CM  # noqa: E402
from livetips_m0.evidence import __main__ as ECLI  # noqa: E402
from livetips_m0.evidence import extract as EX  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402
from livetips_m0.evidence import search as SE  # noqa: E402
from livetips_m0.evidence import segments as SG  # noqa: E402
from livetips_m0.evidence import store as ES  # noqa: E402
from livetips_m0.evidence import topics as TP  # noqa: E402
from livetips_m0.sheet import build as B  # noqa: E402
from livetips_m0.sheet import lookup as LK  # noqa: E402
from livetips_m0.sheet import prompt as PRM  # noqa: E402
from livetips_m0.sheet import tracker as TR  # noqa: E402

try:    # PB-53 S1: the product's related evidence (walk, seeds, select); the bench uses it as soon as it is there
    from livetips_m0.evidence import related as REL  # noqa: E402
except ImportError:
    REL = None

FIX = HERE / "fixtures"
PROJECT = FIX / "northpoint"
GOLD = HERE / "gold.yaml"
RESULTS = HERE / "results"
GOLD2 = HERE / "gold_v2.yaml"
OVERLAY = FIX / "v2"                    # gold v2 files over the northpoint copy, the register additions, the Tracker
REVISIONS = FIX / "revisions"           # the revision states of section 14.1 and revisions.yaml
EXTRACT = FIX / "extract"               # C's extraction fixture, <seg_hash>.json (recorded in S3)
V2_DIRS = ("v2", "revisions", "extract", "topics", "prep", "team")   # outside fixture_sha, so the v1 columns keep their hash
READY = {"S2"}          # the sub-tasks whose code C has: S3 adds "S3" with the extraction, S4 adds "S4" with topics
MANIFEST = EXTRACT / "manifest.json"    # the recorded extraction fixture: gold sha256, route, model, calibration
TOPICS = FIX / "topics"                 # S4: C's topic summaries, <sha256 of the request text>.json (--record-topics)
SUMMARY_AT = "2026-11-22T00:00:00Z"     # S4: the bench writes summaries after the last revision state (Nov 21)


def ready_set(fixture_dir: Optional[Path] = None, topics_dir: Optional[Path] = None) -> set:
    """S3 counts as ready for C only with a recorded extraction fixture (raw model output, recorded by --extract);
    S4 only with S3 on the checked-in extraction fixture and a summary fixture recorded on it (--record-topics): an
    --extract calibration replays its own new extraction, which no summary fixture was recorded against."""
    m = (fixture_dir / "manifest.json") if fixture_dir else MANIFEST
    out = READY | ({"S3"} if m.is_file() else set())
    tm = (topics_dir or TOPICS) / "manifest.json"
    if "S3" in out and Path(fixture_dir or EXTRACT) == EXTRACT and tm.is_file() and \
            json.loads(tm.read_text(encoding="utf-8")).get("extract_sha") == tree_sha(EXTRACT):
        out.add("S4")       # a re-recorded extraction leaves S4 rows not_evaluated (the S4 gate fails) until re-recorded
    return out
SETS = ("small", "scale")
SEED = 52               # the scale set's noise generator
VARIANTS = ("A", "B", "C")
LOOKUP_REPS = 5
DATE_RX = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
EMPTY_ANSWER = json.dumps({"goal": "", "blocks": {}})


# ---------------------------------------------------------------- helpers

def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def has_phrase(text: str, phrases: List[str]) -> bool:
    """Any phrase in the text: lower case, whitespace collapsed, on word boundaries."""
    t = norm(text)
    return any(re.search(r"(?<!\w)" + re.escape(norm(p)) + r"(?!\w)", t) for p in phrases)


def load_gold(path: Path = GOLD) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def tree_sha(*roots: Path, skip=()) -> str:
    h = hashlib.sha256()
    for root in roots:
        # the POSIX order and names on every platform (Windows sorts paths without case and writes backslashes)
        files = [root] if root.is_file() else sorted((p for p in root.rglob("*") if p.is_file()
                                                      and p.relative_to(root).parts[0] not in skip),
                                                     key=lambda p: p.relative_to(root).parts)
        for p in files:
            h.update(p.relative_to(root.parent).as_posix().encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def pct(n: int, d: int) -> Optional[float]:
    return round(100.0 * n / d, 1) if d else None


def quantile(xs: List[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return round(s[i], 2)


def set_dates(root: Path, file_dates: Dict[str, str]) -> None:
    """Every file gets a fixed mtime (the date in its path, else gold file_dates, else 2026-11-01), so the folder window,
    the index order and the passage dates do not depend on the day of the checkout."""
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()      # gold file_dates keys are POSIX
        day = file_dates.get(rel)
        if not day:
            m = DATE_RX.search(rel)
            day = m.group(0) if m else "2026-11-01"
        ts = dt.datetime.fromisoformat(str(day) + "T12:00:00").timestamp()
        os.utime(p, (ts, ts))


@contextlib.contextmanager
def offline():
    """Any connection to a host other than the loopback fails (and is counted): the run stays offline."""
    real = socket.create_connection
    blocked: List[str] = []

    def guard(address, *a, **kw):
        host = str(address[0])
        if host not in ("127.0.0.1", "localhost", "::1"):
            blocked.append(host)
            raise OSError("G0 bench is offline: connection to " + host + " blocked")
        return real(address, *a, **kw)
    socket.create_connection = guard
    saved = {k: os.environ.pop(k) for k in ("LT_AI_STATE", "ANTHROPIC_API_KEY", "CLAUDE_API", "OPENAI_API_KEY",
                                            "GEMINI_API_KEY") if k in os.environ}
    # PB-37 refuses loopback pages outside tests; the fixture site is served on 127.0.0.1 by this harness
    loop = os.environ.get("PACENOTE_TEST_WEB_LOOPBACK")
    os.environ["PACENOTE_TEST_WEB_LOOPBACK"] = "1"
    try:
        yield blocked
    finally:
        socket.create_connection = real
        os.environ.update(saved)
        if loop is None:
            os.environ.pop("PACENOTE_TEST_WEB_LOOPBACK", None)
        else:
            os.environ["PACENOTE_TEST_WEB_LOOPBACK"] = loop


@contextlib.contextmanager
def site_server(directory: Path):
    """The fixture site on 127.0.0.1 with an ephemeral port, in a daemon thread."""
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(directory)))
    th = threading.Thread(target=srv.serve_forever, name="g0-site", daemon=True)
    th.start()
    try:
        yield "http://127.0.0.1:{}/".format(srv.server_address[1])
    finally:
        srv.shutdown()
        srv.server_close()


@contextlib.contextmanager
def clock(day_iso: str):
    """commitments.now_iso fixed to the call's day, so the register's created dates (and the due dates the Tracker
    reads from them) are the same on every run."""
    real = CM.now_iso
    CM.now_iso = lambda: day_iso
    try:
        yield
    finally:
        CM.now_iso = real


def fresh_copy(tmp: Path, gold: dict) -> Path:
    root = tmp / gold["project"]
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(PROJECT, root)
    set_dates(root, {str(k): str(v) for k, v in (gold.get("file_dates") or {}).items()})
    return root


def rel(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).name


def stamp(start: str) -> str:
    return start[:16].replace("T", "-").replace(":", "")


# ---------------------------------------------------------------- variant A: the current code

class VariantA:
    """The code the app runs today. Later variants override prep_context, lookup and after_call."""
    name = "A"

    def prep_context(self, req: dict) -> dict:
        prompts: List[str] = []
        size: dict = {}

        def responder(system: str, user: str) -> str:
            prompts.append(user)
            return EMPTY_ANSWER

        def emit(**kw):
            if kw.get("stage") == "size" and "per_pass" in kw:
                size.update({k: kw[k] for k in ("state", "total_tokens", "per_pass")})
        res = B.build(req, emit=emit, responder=responder)
        sources = "\n".join(u.split("## Sources\n", 1)[1] if "## Sources\n" in u else "" for u in prompts)
        try:            # the call's sheet, as engine._sheet() finds it next to the brief
            sheet = json.loads(CL.sidecar(B.base_of(req), ".sheet.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sheet = None
        return {"context": sources, "passes": len(prompts), "size": size, "sheet": sheet,
                "error": res.get("error") if isinstance(res, dict) else None}

    def lookup_index(self, root: Path, exclude_prefix: str, sheet: Optional[dict]):
        """engine._folder_index: the project root, the sheet's folder sources in full (deep), the call's client scope
        the sheet keeps (PB-70), built once."""
        return LK.FolderIndex([str(root)], exclude_prefix=exclude_prefix, deep=LK.sheet_folder_roots(sheet),
                              scope=CS.from_sheet(sheet)).build()

    def lookup(self, question: str, root: Path, exclude_prefix: str, sheet: Optional[dict], index) -> List[dict]:
        """engine._project_snippets > own_search with no lt and no model queries (k 6, 14000 chars, 1 s)."""
        return LK.snippets(question, sheet=sheet, roots=[str(root)], k=6, queries=[], budget_chars=14000,
                           max_seconds=1.0, exclude_prefix=exclude_prefix, index=index)

    def after_call(self, live: Path, call: str, notes: str, aliases: List[str], sheet: Optional[dict] = None) -> List[dict]:
        """engine.write_register: the call's client is the scope the sheet keeps (PB-70), "" when none."""
        client = (CS.from_sheet(sheet) or {}).get("client") or ""
        return CM.record_notes(str(live), call=call, notes=notes, aliases=aliases, people={},   # not this Mac's voices
                               client=client)

    def tracker(self, root: Path, today: str, sheet: Optional[dict] = None) -> dict:
        """The call's Tracker as the preparation reads it (sources.auto_sources > tracker.collect): the project's open
        items within the client scope the sheet keeps (PB-70, PB-73), the whole register when none."""
        return TR.collect({"project": {"root": str(root)}, "today": today, "_client_scope": CS.from_sheet(sheet)})


def store_hit(item: dict, root: Path) -> dict:
    """A search item as run_live reads a passage: the file path under the project (a Tracker or register row keeps its
    uri) and every text it returns (the snippet, or the quotes of a claim or edge)."""
    uri = item.get("source") or ""
    text = "\n".join([item.get("text") or ""] + [q.get("quote") or "" for q in item.get("quotes") or []])
    if item.get("kind") == "claim" and item.get("value"):
        text += "\n" + str(item["value"])
    path = str(root / uri) if uri and not uri.startswith(("/", "notion:", "crm:")) else uri
    return {"path": path, "src": uri, "text": text, "said_at": item.get("said_at"), "kind": item.get("kind")}


class VariantB(VariantA):
    """Wider text search without a graph (spec section 14.1): the evidence store's snippets over every call and file
    of the project, no 7-day window, scope and time filters on, no entities, edges or topics. Preparation and after-call
    stay A's (the store reaches them in G3)."""
    name = "B"
    kinds = ("snippet",)

    def lookup_index(self, root: Path, exclude_prefix: str, sheet: Optional[dict]):
        self.stores = getattr(self, "stores", 0) + 1         # one store per target copy
        st = ES.Store.open(uid="g0-v1-{}".format(self.stores), root=str(root))
        IG.ingest(st, str(root), embedder=None, voices={}, quiet_s=0)
        # the call's own files (its prep sheet and brief), which A leaves out by exclude_prefix: the request's exclude
        own = [r[0] for r in st.q("SELECT uri FROM source WHERE instr(uri, ?) > 0", (exclude_prefix.rstrip("."),))]
        return {"store": st, "scope": CS.from_sheet(sheet), "exclude": own}

    def lookup(self, question: str, root: Path, exclude_prefix: str, sheet: Optional[dict], index) -> List[dict]:
        res = SE.search(index["store"], question, scope=index["scope"], exclude=index["exclude"], kinds=self.kinds,
                        mode="live")
        return [store_hit(i, root) for i in res["items"]]


class VariantC(VariantB):
    """B plus entities, claims, edges and hops (spec section 14.1). Its claims and edges of files come from the
    extraction fixture (S3); until then C is B plus the deterministic entities of the register, the Tracker, notes and
    sidecars."""
    name = "C"
    kinds = ("snippet", "claim", "edge")

    def after_call(self, live: Path, call: str, notes: str, aliases: List[str], sheet: Optional[dict] = None) -> List[dict]:
        """PB-55 G5: A's record_notes, then the strict join against the previous state of a store of this copy
        (ingested before the call's notes reach the register; scope from the sheet, the call's own sources excluded)."""
        from livetips_m0.evidence import after as G5
        root = live.parent
        self.after_stores = getattr(self, "after_stores", 0) + 1
        st = ES.Store.open(uid="g0-g5-{}".format(self.after_stores), root=str(root))
        IG.ingest(st, str(root), embedder=None, voices={}, quiet_s=0)
        path = str(st.path)
        st.close()
        events = super().after_call(live, call, notes, aliases, sheet)
        res = G5.reconcile(live, call, store_path=path, scope=CS.from_sheet(sheet), root=str(root), people={})
        self.after_lines = res["lines"]
        return events + res["events"]


def variant(name: str):
    if name == "A":
        return VariantA()
    if name == "B":
        return VariantB()
    if name == "C":
        return VariantC()
    raise SystemExit("variant {} is not implemented in G0".format(name))


# ---------------------------------------------------------------- one target call

def client_of_series(series: str, gold: dict) -> str:
    s = (series or "").split("|")[-1]
    for c, info in gold["clients"].items():
        if any(s == x for x in info.get("series") or []):
            return c
    return ""


def other_tags(client: str, gold: dict) -> List[str]:
    return [info["path_tag"] for c, info in gold["clients"].items() if c != client]


def build_req(t: dict, gold: dict, root: Path, site: str) -> dict:
    srcs = [{"id": "s-folder", "type": "folder", "path": str(root), "title": gold["project"]}]
    if t.get("web"):
        srcs.append({"id": "s-site", "type": "web", "uri": site + "index.html", "title": "Acme status page"})
    return {"route": gold.get("route", "codex"), "language": "en", "preset": gold.get("preset", "client_sync"),
            "today": t["start"][:10], "meeting": {"title": t["title"], "start": t["start"]},
            "participants": {"ours": [{"name": gold["aliases"][0]}], "theirs": list(t.get("theirs") or [])},
            "project": {"slug": gold["project"], "root": str(root)}, "sources": srcs,
            "on_too_much": "passes", "control_wait_s": 0}


def run_prep(v, t: dict, gold: dict, root: Path, site: str) -> dict:
    req = build_req(t, gold, root, site)
    got = v.prep_context(req)
    ctx = got["context"]
    facts = [{"id": f["id"], "present": has_phrase(ctx, f["any"]), "from": f.get("from", "")} for f in t["prep_facts"]]
    leaks = [f["id"] for f in gold["forbidden"].get(t["client"], []) if has_phrase(ctx, f["any"])]
    hit = sum(1 for f in facts if f["present"])
    return {"coverage": pct(hit, len(facts)), "found": hit, "total": len(facts), "facts": facts, "leaks": leaks,
            "passes": got["passes"], "size": got["size"], "context_chars": len(ctx), "error": got["error"],
            "_sheet": got["sheet"]}


def g4_memory(t: dict, gold: dict, root: Path, sheet: Optional[dict], prefix: str):
    """PB-54 G4: the call's project memory as the live engine holds it: a store of this copy, the snapshot the G3
    build writes for the target call (for_build and write_snapshot, no model), loaded by evidence.live."""
    from livetips_m0.evidence import live as LV
    from livetips_m0.evidence import related as REL
    st = ES.Store.open(uid="g0-g4-" + t["id"], root=str(root))
    IG.ingest(st, str(root), embedder=None, voices={}, quiet_s=0)
    path = str(st.path)
    st.close()
    req = build_req(t, gold, root, "")
    req.update(features={"evidence_store": True}, evidence={"store": path}, sources=req["sources"][:1])
    req = CS.with_scope(req)
    out = REL.for_build(req, [], None, [])
    REL.write_snapshot(out, {"id": "g4-" + t["id"], "sources": [dict(c) for c in out["children"]]}, B.base_of(req), str(root))
    mem = LV.LiveMemory(path, REL.call_stem(req), scope=CS.from_sheet(sheet) or req.get("_client_scope"),
                        call_prefix=prefix, config={"features": {"evidence_store": True}})
    mem.load()
    return mem


def run_live(v, t: dict, gold: dict, root: Path, sheet: Optional[dict], g4: bool = False) -> dict:
    prefix = t["call"][: -len(".md")] + "."
    t0 = time.perf_counter()
    index = v.lookup_index(root, prefix, sheet)
    build_ms = (time.perf_counter() - t0) * 1000
    top = int(gold.get("top", 3))
    tags = other_tags(t["client"], gold)
    rows, samples = [], []
    mem = g4_memory(t, gold, root, sheet, prefix) if g4 else None
    g4s: List[float] = []       # the same lookup plus the snapshot match, timed in the same loop (paired)
    g4m: List[float] = []       # the snapshot match alone
    g4bg: List[float] = []      # the background search(mode="live"), never on the request path
    g4rows = []
    for q in t["live_questions"]:
        hits = []
        for _ in range(LOOKUP_REPS):
            s = time.perf_counter()
            hits = v.lookup(q["q"], root, prefix, sheet, index)
            d = (time.perf_counter() - s) * 1000
            samples.append(d)
            if mem is not None:
                s = time.perf_counter()
                got = mem.passages(q["q"])
                m = (time.perf_counter() - s) * 1000
                g4m.append(m)
                g4s.append(d + m)
        if mem is not None:
            s = time.perf_counter()
            found = mem.search(q["q"])
            g4bg.append((time.perf_counter() - s) * 1000)
            texts = [x.get("uri", "") + " " + x.get("text", "") for x in got + found]
            g4rows.append({"q": q["q"], "memory_items": len(got), "search_items": len(found),
                           "leaks": [x for x in texts if any(tag in x.lower() for tag in tags)]})
        paths = [rel(h.get("path") or "", root) if h.get("path") else h.get("src", "") for h in hits[:top]]
        ok = any(any(e in p for e in q["expect"]) for p in paths)
        answer = any(has_phrase(h.get("text", ""), [q["answer"]]) for h in hits[:top])
        leak = [p for p in paths if any(tag in p.lower() for tag in tags)]
        rows.append({"q": q["q"], "ok": ok, "answer_in_top": answer, "top": paths, "leaks": leak})
    s = time.perf_counter()
    LK.snippets(t["live_questions"][0]["q"], sheet=sheet, roots=[str(root)], k=6, max_seconds=1.0, exclude_prefix=prefix)
    cold_ms = (time.perf_counter() - s) * 1000
    if isinstance(index, dict) and index.get("store") is not None:
        index["store"].close()          # B and C: before the temp folder goes (Windows cannot delete an open file)
    ok = sum(1 for r in rows if r["ok"])
    text_ok = sum(1 for r in rows if r["answer_in_top"])
    return {"answer_rate": pct(ok, len(rows)), "answered": ok, "total": len(rows), "questions": rows,
            "answer_text_rate": pct(text_ok, len(rows)), "answer_text": text_ok,
            "leaks": sum(len(r["leaks"]) for r in rows), "p50_ms": quantile(samples, 0.5),
            "p95_ms": quantile(samples, 0.95), "index_build_ms": round(build_ms, 1), "cold_ms": round(cold_ms, 1),
            "_samples": samples, **({"_g4": {"with": g4s, "memory": g4m, "background": g4bg, "rows": g4rows}} if g4 else {})}


def matching(items: List[dict], match: List[str], status: str) -> List[dict]:
    return [i for i in items if i.get("status") == status and all(has_phrase(i.get("text", ""), [m]) for m in match)]


def open_matching(items: List[dict], match: List[str]) -> List[dict]:
    return matching(items, match, "open")


def run_after(v, t: dict, gold: dict, root: Path, sheet: Optional[dict] = None) -> dict:
    live = root / "live"
    notes = (FIX / t["dir"] / t["call"].replace(".md", ".notes.md")).read_text(encoding="utf-8")
    before = {i["id"] for i in CM.load(str(live))}
    with clock(t["start"] + "+00:00"):
        events = v.after_call(live, t["call"], notes, list(gold["aliases"]), sheet)
    items = CM.load(str(live))
    by_id = {i["id"]: i for i in items}
    added = {e["id"] for e in events if e.get("op") == "add"}
    touched = {e["id"] for e in events if e.get("op") != "add"}
    rows, dups, wrong, false_agreed, false_proposal = [], 0, 0, 0, 0
    reg = CM.read_events(str(live))
    sugg = CM.suggestions(reg)          # G1: what the PM is asked ("is it the same?"); confirming all of them:
    confirmed = CM.fold(reg + [{"op": "same", "id": x["id"], "to": x["to"], "by": "pm"} for x in sugg])
    dups_confirmed = sum(max(0, len(open_matching(confirmed, a["match"])) - 1) for a in t["after_call"])
    for a in t["after_call"]:
        m = open_matching(items, a["match"])
        old = [i for i in m if i["id"] in before]
        new = [i for i in m if i["id"] in added]
        dups += max(0, len(m) - 1)
        if a["kind"] == "update":
            ok = len(m) == 1 and bool(old) and not new
        elif a["kind"] == "new":
            ok = len(m) == 1 and bool(new)
        else:
            ok = len(m) <= 1
        tentative_open = a.get("modality") == "tentative" and bool(new if a["kind"] != "existing" else m)
        false_agreed += int(tentative_open)
        firm = 0 if a.get("modality") == "tentative" else len(matching(items, a["match"], "proposal"))
        false_proposal += firm      # PB-51: an agreed task read as "we will try" leaves every owed list
        wrong += int(not ok)
        rows.append({"id": a["id"], "kind": a["kind"], "ok": ok, "open_items": len(m), "added": len(new),
                     "tentative_open": tentative_open, "firm_as_proposal": firm})
    other = [c for c in gold["clients"] if c != t["client"]]
    cross_events = sum(1 for i in touched if client_of_series((by_id.get(i) or {}).get("series", ""), gold) in other)
    tr = v.tracker(root, t["start"][:10], sheet)
    cross_tracker = sum(1 for x in tr["on_me"] + tr["waiting"]
                        if has_phrase(x["text"], ["item 13"]) and client_of_series(x.get("series", ""), gold) in other)
    return {"duplicates": dups, "wrong_identity": wrong, "false_agreed": false_agreed, "false_proposal": false_proposal,
            "suggested": len(sugg),
            "duplicates_if_confirmed": dups_confirmed,
            "item13_cross_client": cross_events + cross_tracker, "item13_cross_events": cross_events,
            "item13_in_tracker": cross_tracker, "items": rows, "events": len(events)}


# ---------------------------------------------------------------- the fixture's own promises

def corpus() -> str:
    """Every text of the fixture project and the site (what any variant could ever find)."""
    files = [p for p in sorted(PROJECT.rglob("*")) + sorted((FIX / "site").rglob("*")) if p.is_file()]
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)


def check_invariants(gold: dict) -> List[str]:
    """What the fixture must hold for the scores to mean anything (not the scores). [] = fine."""
    bad = []
    inv = gold["invariants"]

    def holds(spec: dict) -> bool:
        p = PROJECT / spec["file"]
        return p.is_file() and has_phrase(p.read_text(encoding="utf-8"), spec["any"])
    named = [("item13." + k, s) for k, s in inv["item13"].items()] + \
            [("cross_series." + k, s) for k, s in inv["cross_series"].items()] + \
            [("mixed_language", inv["mixed_language"]), ("we_will_try", inv["we_will_try"])] + \
            [("repeated_task.{}".format(i), s) for i, s in enumerate(inv["repeated_task"])]
    bad += ["{} not in {}".format(n, s["file"]) for n, s in named if not holds(s)]
    if inv["item13"]["acme"]["file"] == inv["item13"]["globex"]["file"]:
        bad.append("the two item 13 meanings must live in different calls")
    if has_phrase((PROJECT / inv["item13"]["acme"]["file"]).read_text(encoding="utf-8"), inv["item13"]["globex"]["any"]):
        bad.append("the Acme item 13 call also holds the Globex meaning")
    text = corpus()
    for t in gold["targets"]:
        bad += ["{} › {}: no fixture file holds it".format(t["id"], f["id"]) for f in t["prep_facts"] if not has_phrase(text, f["any"])]
        bad += ["{} › live \"{}\": answer not in the fixture".format(t["id"], q["q"]) for q in t["live_questions"]
                if not has_phrase(text, [q["answer"]])]
        for k in ("call", "call_notes"):
            p = FIX / t["dir"] / (t["call"] if k == "call" else t["call"].replace(".md", ".notes.md"))
            if not p.is_file():
                bad.append("{}: {} missing".format(t["id"], p.name))
        if list((PROJECT / "live").glob("*/" + t["call"])):
            bad.append("{}: the target call must not be in the project before it happens".format(t["id"]))
    return bad


# ---------------------------------------------------------------- gold v2 (PB-52 G2 S2): its promises

CONTENT_STOP = set(LK.STOP) | {"is", "a", "an", "of", "to", "in", "on", "at", "by", "be", "we", "us", "so", "far", "go",
                               "out", "up", "has", "have", "can", "who", "what", "when", "how", "before", "run"}


def words(text: str) -> set:
    return {w.lower() for w in re.findall(r"[^\W_]+", text or "", re.U)}


def v2_files() -> List[Path]:
    return [p for root in (PROJECT, OVERLAY, REVISIONS) for p in sorted(root.rglob("*")) if p.is_file()]


def gold_phrases(gold2: dict) -> List[str]:
    """Every phrase gold v2 looks for (answers, leaks, other clients' and excluded facts)."""
    out = []
    for r in gold2.get("rows") or []:
        out += [p for f in r.get("expect") or [] for p in f["any"]]
        out += [p for v in (r.get("leak") or {}).values() for p in v] + list(r.get("history") or [])
    out += [p for fs in (gold2.get("forbidden") or {}).values() for f in fs for p in f]
    out += [p for x in gold2.get("excluded_facts") or [] for p in x["any"]]
    return sorted(set(out))


def check_v2_invariants(gold2: dict, gold: dict) -> List[str]:
    """What gold v2 must hold for its rates to mean anything (spec section 14.2). [] = fine."""
    bad = []
    rows = gold2.get("rows") or []
    if gold2.get("version") != 2:
        bad.append("gold_v2.yaml must say version: 2")
    ids = [r.get("id") for r in rows]
    if len(ids) != len(set(ids)):
        bad.append("row ids are not unique")
    for r in rows:
        exp = r.get("expected") or {}
        if r.get("needs") not in ("S2", "S3", "S4"):
            bad.append("{}: needs must be S2, S3 or S4".format(r.get("id")))
        if set(exp) != set(VARIANTS) or any(x not in ("pass", "fail") for x in exp.values()) \
                or not str(r.get("why") or "").strip():
            bad.append("{}: expected pass or fail for A, B and C, and why".format(r.get("id")))
        if not (r.get("q") and r.get("kind") and r.get("client") in gold2["forbidden"]):
            bad.append("{}: q, kind and a client of `forbidden` are required".format(r.get("id")))
    hops = [r for r in rows if r.get("kind") == "hop"]
    if len(hops) < 6 or sum(1 for r in hops if r["client"] == "globex") < 2 or sum(1 for r in hops if r.get("hops") == 2) < 2:
        bad.append("item 1 needs at least 6 multi-hop rows, 2 of them for Globex and 2 with 2 hops")
    for r in hops:
        own = (words(r["q"]) - CONTENT_STOP) - words(r.get("start") or "")
        if len(r.get("expect") or []) < 2:
            bad.append("{}: a multi-hop answer needs quotes from at least 2 sources".format(r["id"]))
        for f in r.get("expect") or []:
            for ph in f["any"]:
                if own & words(ph):
                    bad.append("{}: quote \"{}\" shares {} with the question".format(r["id"], ph, sorted(own & words(ph))))
    texts = [(p, p.read_text(encoding="utf-8", errors="replace")) for p in v2_files()]
    corpus_text = "\n".join(t for _p, t in texts)
    for r in rows:
        for f in r.get("expect") or []:
            if not has_phrase(corpus_text, f["any"]):
                bad.append("{}: no fixture file holds {}".format(r["id"], f["any"]))
    for x in gold2.get("excluded_facts") or []:
        holders = [p.as_posix() for p, t in texts if has_phrase(t, x["any"])]
        if not holders or any(x["in"] not in h for h in holders):
            bad.append("excluded fact {} must be only in {} (found in {})".format(x["id"], x["in"], holders))
    reg = (PROJECT / "live" / CM.FILE).read_text(encoding="utf-8") + (OVERLAY / "register-extra.jsonl").read_text(encoding="utf-8")
    for x in gold2.get("excluded_facts") or []:
        if x["how"] == "hidden" and has_phrase(reg, x["any"]):
            bad.append("the hidden call's fact must not be a register item (register events of a hidden call stay searchable)")
    revs = yaml.safe_load((REVISIONS / "revisions.yaml").read_text(encoding="utf-8"))
    for rel_path, states in revs["files"].items():
        bad += ["revision state {} of {} missing".format(s["state"], rel_path) for s in states
                if not (REVISIONS / s["state"]).is_file()]
        if (OVERLAY / "files" / rel_path).exists() or (PROJECT / rel_path).exists():
            bad.append("{} must come only from its revision states".format(rel_path))
    files, _gen = scale_set(SEED)
    noise = "\n".join(files.values())
    bad += ["the scale set's noise holds the gold phrase \"{}\"".format(p) for p in gold_phrases(gold2) if has_phrase(noise, [p])]
    return bad


# ---------------------------------------------------------------- gold v2: the scale set

SCALE_PARTS = ["atlas cache", "cobalt queue", "harbor relay", "juniper scheduler", "maple ledger", "onyx mirror",
               "quartz indexer", "raven notifier", "sierra uploader", "tundra router", "willow parser", "amber poller",
               "cedar vault", "delta tagger", "ember collector", "fjord watcher"]
SCALE_VERBS = ["feeds", "replaces", "monitors", "batches requests for", "retries calls to", "caches results of",
               "wraps", "throttles", "audits", "warms up"]
SCALE_PEOPLE = ["Ashley", "Tyler", "Megan", "Justin", "Lauren", "Ryan", "Nicole", "Austin"]
SCALE_UNITS = ["tickets", "batches", "nodes", "requests", "retries", "jobs"]
SCALE_TAILS = ["before the next release", "during the overnight window", "for the support desk", "when the queue backs up",
               "after the config review", "for the pilot group", "under the current budget", "behind the load balancer"]


def scale_set(seed: int = SEED):
    """The scale set (spec section 14.2 item 7): about 2 MB of plausible project text, 40 documents (16 Acme, 16 Globex, 8
    shared) and 10 calls, from one seed; the same seed gives the same bytes. Also each document's extraction output,
    built from the template it filled: perfect by construction and marked generated, so it measures ranking, latency
    and leaks under distractors, never extraction quality (no hop or paraphrase gate reads it).
    -> ({rel path: text}, {rel path: extraction})"""
    rng = random.Random(seed)
    files: Dict[str, str] = {}
    gen: Dict[str, dict] = {}

    def sentence(client: str):
        a, b = rng.sample(SCALE_PARTS, 2)
        s = "The {} {} the {} {} ({} {}, {}).".format(a, rng.choice(SCALE_VERBS), b, rng.choice(SCALE_TAILS),
                                                      rng.randint(3, 97), rng.choice(SCALE_UNITS), rng.choice(SCALE_PEOPLE))
        if client and rng.random() < 0.2:
            s = s[:-1] + " for {}.".format(client)
        return a, b, s

    plan = [("acme", "Acme", "docs/acme/scale/acme-scale-{:02d}.md", 16), ("globex", "Globex", "docs/globex/scale/globex-scale-{:02d}.md", 16),
            ("", "", "docs/scale/shared-scale-{:02d}.md", 8)]
    for _label, client, pattern, n in plan:
        for i in range(1, n + 1):
            rel_path = pattern.format(i)
            lines = ["# {} operations notes {:02d}".format(client or "Shared", i), ""]
            ents, claims = {}, []
            for sec in range(1, 13):
                part = rng.choice(SCALE_PARTS)
                lines += ["## {} review {}".format(part.title(), sec), ""]
                for _p in range(6):
                    for _s in range(7):
                        a, b, s = sentence(client)
                        lines.append("- " + s)
                        for x in (a, b):
                            ents.setdefault(x, {"ref": x, "type": "system", "name": x, "quote": x})
                        if len(claims) < 40:
                            claims.append({"subject": a, "predicate": "works_with", "value": b, "modality": "statement",
                                           "quote": s[:-1], "confidence": 1.0})
                    lines.append("")
            files[rel_path] = "\n".join(lines) + "\n"
            gen[rel_path] = {"generated": True, "seed": seed, "doc": rel_path,
                             "items": {"entities": [ents[k] for k in sorted(ents)], "claims": claims}}
    for i in range(1, 11):
        client, series, clock = ("Acme", "acme-weekly-status", "1000") if i <= 5 else ("Globex", "globex-weekly", "1100")
        day = "2026-09-{:02d}".format(i * 2)
        stem = "{}-{}-{}".format(day, clock, series)
        lines = ["# Live transcript: " + stem, "", "- Project: northpoint",
                 "- Start: {} {}:{}:00".format(day, clock[:2], clock[2:]), ""]
        for n in range(1, 211):
            _a, _b, s = sentence(client)
            lines.append("[{}:{:02d}:{:02d}] {} (en): {}".format(clock[:2], n // 60 % 60, n % 60, rng.choice(SCALE_PEOPLE), s))
        files["live/{}-{}/{}.md".format(day, series, stem)] = "\n".join(lines) + "\n"
    return files, gen


# ---------------------------------------------------------------- gold v2: the project, built in passes

def model_dir() -> Optional[Path]:
    """The bge-m3 folder of the app (models/bge-m3-int8 under the app's support folder), or G0_BGE_M3_DIR."""
    d = Path(os.environ.get("G0_BGE_M3_DIR") or (ES.support_dir() / "models" / "bge-m3-int8")).expanduser()
    return d if (d / "model_quantized.onnx").is_file() and (d / "tokenizer.json").is_file() else None


@contextlib.contextmanager
def embed_server(mdir: Optional[Path]):
    """The bundled embed_server.py on an ephemeral loopback port (11435 may be the app's), started for the run with
    vectors and stopped at the end; None without the model folder or when the server never came up (the run with
    vectors is then recorded as skipped, never run without vectors under the "vectors" label)."""
    if not mdir:
        yield None
        return
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([sys.executable, "-m", "livetips_m0.embed_server", "--model-dir", str(mdir), "--port", str(port)],
                            cwd=str(M0), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline, up = time.time() + 180, False
        while time.time() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen("http://127.0.0.1:{}/api/tags".format(port), timeout=2):
                    up = True
                    break
            except OSError:
                time.sleep(0.5)
        yield IG.LoopbackEmbedder(port=port, timeout=300.0) if up else None
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def cli(args: List[str]) -> dict:
    """The evidence CLI in process, its JSON answer parsed (the bench writes overrides and exclusions as the app does)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = ECLI.main(args)
    out = json.loads(buf.getvalue() or "{}")
    if code != 0 or not out.get("ok"):
        raise SystemExit("evidence CLI failed: {} -> {}".format(args[0], out))
    return out


def record_texts(ctx: dict) -> None:
    """The text of every file and of the register as the store hashes it, so quote validity can be checked against
    the revision a snippet sits on (the store keeps hashes, not texts)."""
    root = ctx["root"]
    for _uri, info in IG.walk(str(root)).items():
        t = IG.read_text(info["path"])
        ctx["texts"].setdefault(ES.sha(t), t)
    reg = root / "live" / CM.FILE
    if reg.is_file():
        raw = reg.read_text(encoding="utf-8", errors="replace")
        ctx["texts"].setdefault(ES.sha(raw), raw)


def new_segments(ctx: dict) -> int:
    """Segments of the revisions built since the last call whose seg_hash no earlier revision had: the segments a
    pass would send to the model (a segment cache row exists for every other one, section 8.2)."""
    st, n = ctx["store"], 0
    for r in st.q("SELECT id FROM revision WHERE extract_state<>'not_needed' AND id>? ORDER BY id", (ctx["last_rev"],)):
        for s in SG.of_revision(st, r["id"]):
            if s["seg_hash"] not in ctx["seen"]:
                ctx["seen"].add(s["seg_hash"])
                n += 1
        ctx["last_rev"] = r["id"]
    return n


def build_v2(base: Path, gold: dict, gold2: dict, scale: bool, embedder=None, after_pass=None,
             extra: Optional[dict] = None) -> dict:
    """The gold v2 project and its store, pass by pass (gold_v2.yaml header): the base pass, the decision sidecars
    (*.notion.json) in a pass of their own on notes already ingested (spec 14.2 item 4), the revision states in
    time order, the move, the deletions, the supersede override and the state-only pass through the CLI.
    extra (PB-53 S2, the prep gold only): {"files": dir, "dates": {...}} copied over the project before the base pass;
    None for every gold v2 row, so their project is unchanged."""
    base.mkdir(parents=True, exist_ok=True)
    root = base / gold2["project"]
    shutil.copytree(PROJECT, root)
    sidecars = []                     # decision sidecars land in a later pass, on notes already ingested (14.2 item 4)
    for p in sorted((OVERLAY / "files").rglob("*")):
        if p.is_file() and p.name.endswith(".notion.json"):
            sidecars.append(p)
        elif p.is_file():
            dst = root / p.relative_to(OVERLAY / "files")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
    if extra:
        for p in sorted(Path(extra["files"]).rglob("*")):
            if p.is_file():
                dst = root / p.relative_to(extra["files"])
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(p.read_bytes())
    with (root / "live" / CM.FILE).open("a", encoding="utf-8") as f:
        f.write((OVERLAY / "register-extra.jsonl").read_text(encoding="utf-8"))
    gen: Dict[str, dict] = {}
    if scale:
        files, gen = scale_set(SEED)
        for rel_path, text in files.items():
            p = root / rel_path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
    dates = {str(k): str(v) for k, v in (gold.get("file_dates") or {}).items()}
    dates.update({str(k): str(v) for k, v in (gold2.get("file_dates") or {}).items()})
    dates.update({str(k): str(v) for k, v in ((extra or {}).get("dates") or {}).items()})
    set_dates(root, dates)
    tracker = base / "tracker.json"
    tracker.write_bytes((OVERLAY / "tracker.json").read_bytes())
    st = ES.Store.open(uid="g0-v2-" + base.name, root=str(root))
    state = gold2["state"]
    ctx = {"root": root, "store": st, "texts": {}, "seen": set(), "last_rev": 0, "passes": [], "cost": {},
           "generated": gen, "pm_excluded": list(state["pm_excluded"]), "scopes": {}, "a_index": {}, "scale": scale}

    def one_pass(valid_from=None) -> dict:
        record_texts(ctx)
        rep = IG.ingest(st, str(root), valid_from=valid_from, embedder=embedder, tracker_path=str(tracker), voices={},
                        quiet_s=0)
        ctx["passes"].append(rep)
        if after_pass is not None:
            after_pass(ctx)                 # --extract: the recorder extracts each revision state as it is built
        return rep

    one_pass()
    ctx["cost"]["base"] = new_segments(ctx)
    for p in sidecars:
        rel_path = str(p.relative_to(OVERLAY / "files"))
        dst = root / rel_path
        dst.write_bytes(p.read_bytes())
        m = DATE_RX.search(rel_path)
        ts = dt.datetime.fromisoformat((m.group(0) if m else "2026-11-01") + "T12:00:00").timestamp()
        os.utime(dst, (ts, ts))
    if sidecars:
        one_pass()
        ctx["cost"]["sidecars"] = new_segments(ctx)
    revs =yaml.safe_load((REVISIONS / "revisions.yaml").read_text(encoding="utf-8"))
    states = sorted(((ES.utc(s["at"]), rel_path, i, s) for rel_path, ss in revs["files"].items() for i, s in enumerate(ss)),
                    key=lambda x: (x[0], x[1]))
    for at, rel_path, i, s in states:
        p = root / rel_path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((REVISIONS / s["state"]).read_bytes())
        ts = dt.datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()
        os.utime(p, (ts, ts))
        one_pass(valid_from=at if s["mode"] == "valid_from" else None)
        ctx["cost"].setdefault(rel_path, []).append(new_segments(ctx))
    moved = CL.migrate(str(root / "live"))
    rep = one_pass()
    ctx["moved"] = {"files": len(moved["moved"]), "store_moves": rep["moved"], "new_revisions": rep["new_revisions"],
                    "new_segments": new_segments(ctx)}
    for rel_path in state["deleted"]:
        (root / rel_path).unlink()
    one_pass()
    ctx["cost"]["after_delete"] = new_segments(ctx)
    base_args = ["--store", str(st.path), "--root", str(root)]
    sup = state["supersede"]
    cli(["override"] + base_args + ["--target", "entity", "--key", sup["key"], "--field", "supersede", "--value",
                                    sup["value"], "--at", sup["at"], "--via", "app"])
    cli(["exclude"] + base_args + ["--hidden-calls", json.dumps(state["hidden_calls"]), "--revoked", json.dumps(state["revoked"])])
    return ctx


def replay_fixture(ctx: dict, fixture_dir: Path, small: bool, trusted: frozenset = frozenset()) -> dict:
    """C's extraction (spec section 14.1): every segment of every revision to extract, keyed by its content-only
    seg_hash, replayed from fixture_dir/<seg_hash>.json through store.apply_extraction. Hits and misses are counted;
    a recorded fixture with a miss on the small set fails the run as "fixture stale" (a chunker, segmenter or client
    label change moved seg_hash). No file at all = not recorded yet (S3 records it): C runs on its deterministic part.
    trusted (PB-53 S2): seg_hashes whose file the bench itself wrote from an authored source checked elsewhere (the
    prep overlay); they need no gold manifest, and they alone do not make the fixture "recorded"."""
    st = ctx["store"]
    recorded = fixture_dir.is_dir() and any(p.name != "manifest.json" and p.stem not in trusted
                                            for p in fixture_dir.glob("*.json"))
    manifest = fixture_dir / "manifest.json"
    gold_checked = False
    if recorded and manifest.is_file() and ctx.get("gold_sha256"):
        gold_checked = True
        rec_gold = json.loads(manifest.read_text(encoding="utf-8")).get("gold_sha256")
        if rec_gold != ctx["gold_sha256"]:
            raise SystemExit("G0 C: gold changed: the extraction fixture was recorded against gold v2 {}..., the current "
                             "gold is {}...; re-record it (run.py --extract <route>)".format(str(rec_gold)[:12],
                                                                                            ctx["gold_sha256"][:12]))
    rules = EX.load_rules()
    labels = EX.project_labels(str(ctx["root"]))
    hits = misses = tokens = 0
    kept = dropped = 0
    extractors = set()
    for r in st.q("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.extract_state='pending'"
                  " ORDER BY rv.id"):
        uri = st.one("SELECT s.uri FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.id=?", (r["id"],))[0]
        if uri in ctx["generated"]:
            continue                                  # the scale set's generated extraction, below
        for seg in SG.of_revision(st, r["id"]):
            p = fixture_dir / (seg["seg_hash"] + ".json")
            if not p.is_file():
                misses += 1
                continue
            hits += 1
            data = json.loads(p.read_text(encoding="utf-8"))
            extractors.add(str(data.get("extractor") or ""))
            tokens += int(data.get("out_tokens") or 0)
            if "answers" in data:
                # S3: raw model output (reviewed by deletion only) through the same validator as the worker
                if not gold_checked and seg["seg_hash"] not in trusted:
                    raise SystemExit("G0 C: gold unverifiable: the extraction fixture has recorded answers but no "
                                     "manifest.json with the gold v2 sha256; re-record it (run.py --extract <route>)")
                view = EX.segment_view(st, r["id"], seg)
                shift = view["snippets"][0]["lines"][0] - int(data.get("base_line") or 0)
                parts = []
                for t in data["answers"]:
                    obj1, err = EX.parse(t, rules["schema"])
                    if obj1 is None:
                        raise SystemExit("G0 C: fixture answer invalid: {} does not parse ({}); re-record it or fix the "
                                         "answer by deletion".format(p.name, err))
                    parts.append(obj1)
                obj = W.rebase(EX.merge(parts) if len(parts) > 1 else parts[0], {"snippets": [{"lines": (shift, 0)}]}, +1)
                cat = EX.catalog(st, view, str(ctx["root"]), labels, int(rules.get("catalog_max", 60)))
                items, c = EX.validate(st, view, obj, rules, cat, str(ctx["root"]), labels)
                kept, dropped = kept + int(c["kept"]), dropped + int(c["dropped"])
                ES.apply_extraction(st, r["id"], items, mark_done=False)
            else:
                ES.apply_extraction(st, r["id"], data.get("items") or {})
    out = {"recorded": recorded, "hits": hits, "misses": misses, "tokens": tokens, "extractors": sorted(extractors),
           "items_kept": kept, "items_dropped": dropped}       # PB-103: the validator's share kept (--extract precision)
    out["state"] = "not_recorded" if not recorded else ("stale" if misses else "ok")
    if recorded and misses and small:
        raise SystemExit("G0 C: fixture stale: {} segments of the small set have no fixture file for their seg_hash "
                         "(the chunker, the segmenter or the client labels changed); re-record it (S3)".format(misses))
    gen_docs = 0
    for rel_path, data in sorted(ctx["generated"].items()):
        rv = st.one("SELECT rv.id FROM revision rv JOIN source s ON s.id=rv.source_id WHERE s.uri=? AND rv.superseded_at IS NULL",
                    (rel_path,))
        if rv:
            ES.apply_extraction(st, rv[0], data["items"])
            gen_docs += 1
    out["generated_docs"] = gen_docs
    return out


# ---------------------------------------------------------------- S4: topic summaries before the state changes

def topic_request_key(user: str) -> str:
    return hashlib.sha256(user.encode("utf-8")).hexdigest()


@contextlib.contextmanager
def before_state(st):
    """The store as it was before the bench's deletions, hide and revoke (spec 14.2 item 6: "the topic summary that
    cites the fact is built before the exclusion"): every source that is not active is active inside the block, and
    gets its exact state row back after it. Restoring goes through the store's source_state_topics trigger, the one
    place every state change marks the topics that cite the source stale, so the per-sentence filter of section 8.7
    is what the gold then tests (the bench does not re-summarise after the change)."""
    saved = [dict(r) for r in st.q("SELECT id, state, state_reason, state_at FROM source WHERE state<>'active' ORDER BY id")]
    with st.conn:
        st.conn.execute("UPDATE source SET state='active' WHERE state<>'active'")
    try:
        yield saved
    finally:
        with st.conn:
            st.conn.executemany("UPDATE source SET state=?, state_reason=?, state_at=? WHERE id=?",
                                [(r["state"], r["state_reason"], r["state_at"], r["id"]) for r in saved])


def topic_step(ctx: dict, topics_dir: Path, small: bool) -> dict:
    """C's topics (S4): detect, then summarise every topic from topics_dir/<sha256 of the request text>.json through
    topics.summarise (the worker's validator and writer), with the sources as they were before the state changes;
    then the states come back and the cited topics turn stale. A request with no fixture file is a miss (the topic
    stays unsummarised); any miss on the small set fails the run as "topic fixture stale", like the extraction."""
    st = ctx["store"]
    manifest = json.loads((topics_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("gold_sha256") != ctx.get("gold_sha256"):
        raise SystemExit("G0 C: gold changed: the topic fixture was recorded against another gold v2; re-record it "
                         "(run.py --record-topics)")
    if manifest.get("extract_sha") != tree_sha(EXTRACT):
        raise SystemExit("G0 C: topic fixture stale: it was recorded on another extraction fixture (fixtures/extract "
                         "changed); re-record it (run.py --record-topics)")
    hits, misses = [0], [0]

    def ask(user: str, cap: int) -> dict:
        p = topics_dir / (topic_request_key(user) + ".json")
        if not p.is_file():
            misses[0] += 1
            raise TP.Skip("no fixture for this request")
        hits[0] += 1
        return {"text": json.loads(p.read_text(encoding="utf-8"))["answer"]}

    rules = EX.load_rules()
    with before_state(st):
        det = TP.detect(st)
        rep = TP.summarise(st, ask, rules, at=SUMMARY_AT, tokens=lambda s: W.tokens(s, "api"))
        control = filter_control(ctx)
    out = dict(rep, detect=det, hits=hits[0], misses=misses[0], route=manifest.get("route"), control=control,
               stale_after_state=st.one("SELECT count(*) FROM topic WHERE state='stale'")[0],
               topics=st.one("SELECT count(*) FROM topic")[0])
    if misses[0] and small:
        raise SystemExit("G0 C: topic fixture stale: {} topic requests of the small set have no fixture file (the "
                         "extraction, the topic split or the request text changed); re-record it (--record-topics)"
                         .format(misses[0]))
    return out


def filter_control(ctx: dict) -> Dict[str, List[str]]:
    """The negative control of the per-sentence filter: while every source is still active, each global and S4 row's
    question through ask_global, and the excluded facts (gold v2 excluded_facts and the row's own excluded leak
    phrases) its summary sentences hold then. A row listed with phrases here and 0 excluded leaks in its result was
    filtered at query time; a row with none never reached a sentence of a denied source (it passes without the
    filter)."""
    gold2 = load_gold(GOLD2)
    out: Dict[str, List[str]] = {}
    for row in gold2["rows"]:
        if not (row["needs"] == "S4" or row["kind"] == "global"):
            continue
        g = SE.ask_global(ctx["store"], row["q"], scope=scope_of(ctx, row), exclude=ctx["pm_excluded"])
        text = "\n".join(s["text"] for t in g["topics"] for s in t["sentences"])
        phrases = list((row.get("leak") or {}).get("excluded") or []) + [p for x in gold2["excluded_facts"] for p in x["any"]]
        out[row["id"]] = sorted({p for p in phrases if has_phrase(text, [p])})
    return out


FACT_LINE = re.compile(r"^(f\d+) \| ([^|]*) \| .*? \| [a-z]+ \| \"(.*)\"$")


def authored_summary(user: str, most: int = TP.MAX_SENTENCES) -> str:
    """The authored answer of one summary request (no model): one sentence per fact, its date and its quote, citing
    it; above `most` facts, consecutive facts share a sentence. Mechanical on purpose: the G0 rows of S4 measure what
    ask_global returns and hides (topics, the per-sentence filter, summary_at, the timeline), not summary prose."""
    facts = [m.groups() for m in (FACT_LINE.match(ln) for ln in user.split("\n")) if m]
    per = max(1, -(-len(facts) // most))
    sents = []
    for i in range(0, len(facts), per):
        part = facts[i:i + per]
        sents.append({"text": "; ".join('{}: "{}"'.format(d.strip(), q) for _r, d, q in part),
                      "cites": [r for r, _d, _q in part]})
    return json.dumps({"sentences": sents}, ensure_ascii=False)


def record_topics(gold_path: Path = GOLD, gold2_path: Path = GOLD2, out_dir: Path = TOPICS) -> dict:
    """--record-topics: build C's small-set and scale-set stores as the evaluation does (extraction fixture replayed,
    sources as before the state changes), detect topics and write one fixtures/topics/<sha256 of the request
    text>.json per summary request plus manifest.json (the scale set's noise documents change some topics' text).
    Answers come from authored_summary only: no model, no network. Recording a real route's summaries needs its own
    recorder (a pass with its run row and the sources' states as they are), a GraphRAG follow-up. The folder is
    replaced as a whole."""
    gold, gold2 = load_gold(gold_path), load_gold(gold2_path)
    answers: Dict[str, str] = {}
    for set_name in SETS:
        _record_topics_set(gold, gold2, gold2_path, set_name == "scale", answers)
    if not answers:
        raise SystemExit("G0 --record-topics: no topic to summarise")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for h, text in sorted(answers.items()):
        (out_dir / (h + ".json")).write_text(json.dumps({"request_sha256": h, "route": "authored", "answer": text},
                                                        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    manifest = {"gold_sha256": hashlib.sha256(Path(gold2_path).read_bytes()).hexdigest(), "route": "authored",
                "extract_sha": tree_sha(EXTRACT), "model": "none",
                "summary_version": (EX.load_rules().get("summary") or {}).get("version"),
                "requests": len(answers), "recorded_at": dt.datetime.now().isoformat(timespec="seconds"),
                "note": "PB-87 S4: answers written by authored_summary in run.py (one dated quote per fact, citing it); "
                        "no provider was called. Not a measurement of summary quality: the S4 rows measure what "
                        "ask_global returns and hides."}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def _record_topics_set(gold: dict, gold2: dict, gold2_path: Path, scale: bool, answers: Dict[str, str]) -> None:
    with tempfile.TemporaryDirectory(prefix="g0-topics-") as tmp, store_env(Path(tmp)):
        ctx = build_v2(Path(tmp) / "rec", gold, gold2, scale, None)
        ctx["gold_sha256"] = hashlib.sha256(Path(gold2_path).read_bytes()).hexdigest()
        replay_fixture(ctx, EXTRACT, not scale)
        st = ctx["store"]

        def ask(user: str, cap: int) -> dict:
            answers[topic_request_key(user)] = authored_summary(user)
            return {"text": answers[topic_request_key(user)]}
        try:
            with before_state(st):
                TP.detect(st)
                TP.summarise(st, ask, EX.load_rules(), at=SUMMARY_AT, tokens=lambda s: W.tokens(s, "api"))
        finally:
            st.close()


# ---------------------------------------------------------------- gold v2: one row through one variant

def scope_of(ctx: dict, row: dict) -> Optional[dict]:
    key = (row.get("title") or "", tuple(row.get("companies") or []))
    if key not in ctx["scopes"]:
        ctx["scopes"][key] = CS.decide(str(ctx["root"]), key[0], list(key[1]))
    return ctx["scopes"][key]


def item_text(i: dict) -> str:
    bits = [i.get("text") or ""] + [q.get("quote") or "" for q in i.get("quotes") or []]
    bits += [str(i.get(k) or "") for k in ("value", "subject_name", "why")]
    return "\n".join(b for b in bits if b)


def own_entities(st, items: List[dict], as_of: Optional[str], fold) -> List[dict]:
    """C's deterministic entities of the returned evidence rows: the task of a register event, the Tracker item of a
    snapshot row, the decisions and risks the snippet's revision carries and names; only those the request may see
    (the _ent table of the search that returned the rows)."""
    ids = []
    for i in items:
        if i.get("kind") != "snippet":
            continue
        loc = i.get("locator") or {}
        if loc.get("event_id"):
            ids.append(loc["event_id"])
        ids += [r[0] for r in st.q("SELECT name FROM snippet_mark WHERE snippet_id=? AND kind='item'", (i["id"],))]
        ids += [r[0] for r in st.q("SELECT er.entity_id FROM entity_rev er JOIN snippet sn ON sn.revision_id=er.revision_id"
                                   " JOIN entity e ON e.id=er.entity_id WHERE sn.id=? AND instr(lower(sn.text), lower(e.name))>0",
                                   (i["id"],))]
    out, seen = [], set()
    for eid in ids:
        if eid in seen or not st.one("SELECT 1 FROM _ent WHERE id=?", (eid,)):
            continue
        seen.add(eid)
        e = SE.entity_state(st, eid, as_of, fold)
        if e:
            out.append(e)
    return out


def hop_walk_name() -> str:
    """Which walk C's graph step runs (reported in the prep block)."""
    return "related.walk" if REL is not None else "bench_hop_walk"


def hop_items(st, ents: List[dict], scope, as_of, exclude, k: int, hops: int = 2) -> List[dict]:
    """C's graph step (PB-53 S2): the product's walk, related.walk (S1), called with the bench's roots (the entities
    the search matched, in its order), frontier 6 and k. S1's parity test proves it returns exactly bench_hop_walk's
    items on the G0 fixture, so no column moves; bench_hop_walk runs only where related is not importable (a base
    without S1) and stays as the reference of that parity test."""
    if REL is not None:
        return REL.walk(st, [e["id"] for e in ents], k=k, hops=hops, scope=scope, as_of=as_of, exclude=exclude)[0]
    return bench_hop_walk(st, ents, scope, as_of, exclude, k, hops)


def bench_hop_walk(st, ents: List[dict], scope, as_of, exclude, k: int, hops: int = 2) -> List[dict]:
    """The bench's own graph step before S1 (the reference walk): the edges walked and the claims of entities one and
    two edges away from the entities the search matched, walked from each matched entity in the search's own order,
    the best match's neighborhood first (S3a: a set's order changed between runs, the edge's quote is the hop, and
    weak matches no longer fill the k slots)."""
    seen = {e["id"] for e in ents}
    out, took = [], set()
    for root in [e["id"] for e in ents][:6]:
        frontier = [root]
        for _ in range(hops):
            nxt = []
            for eid in frontier:
                card = SE.entity_card(st, eid, scope=scope, as_of=as_of, exclude=exclude) or {}
                for e in card.get("edges") or []:
                    other = e.get("dst") if e.get("src") == eid else e.get("src")
                    if not other or other in seen or e.get("rel") == "same_as":
                        continue
                    seen.add(other)
                    nxt.append(other)
                    if e.get("id") not in took:
                        took.add(e.get("id"))
                        out.append(dict(e, hop=True))
            for eid in nxt:
                card = SE.entity_card(st, eid, scope=scope, as_of=as_of, exclude=exclude) or {}
                # PB-87: newest first (recency, spec 11.2 step 5), not row order: an older file's claims read first
                # must not push a neighbour's latest state out of the k slots
                claims = sorted(card.get("claims") or [], key=lambda c: (c.get("said_at") or "", c["id"]), reverse=True)
                out += [dict(c, hop=True) for c in claims]
            frontier = nxt[:6]
            if len(out) >= k:
                return out[:k]
    return out[:k]


def ask(v, ctx: dict, row: dict, k: int, qvec=None) -> dict:
    """One gold v2 question through one variant: the top k items (and C's entities)."""
    st, root = ctx["store"], ctx["root"]
    scope = scope_of(ctx, row)
    as_of = ES.utc(row["as_of"]) if row.get("as_of") else None
    if v.name == "A":
        key = json.dumps(scope, sort_keys=True)
        if key not in ctx["a_index"]:
            ctx["a_index"][key] = LK.FolderIndex([str(root)], scope=scope).build()
        hits = LK.snippets(row["q"], sheet=None, roots=[str(root)], k=k, queries=[], budget_chars=14000, max_seconds=1.0,
                           index=ctx["a_index"][key], scope=scope)
        return {"items": [{"kind": "snippet", "text": h.get("text") or "", "said_at": None,
                           "source": rel(h["path"], root) if h.get("path") else h.get("src", "")} for h in hits[:k]],
                "entities": []}
    res = SE.search(st, row["q"], scope=scope, as_of=as_of, exclude=ctx["pm_excluded"], kinds=v.kinds, mode="prep",
                    budget=SE.Budget(k=k), query_vec=qvec)
    items, ents = list(res["items"]), []
    if v.name == "C":
        fold = IG.register_fold_at(st, as_of, passing=True)
        ents = list(res["entities"])
        ents += [e for e in own_entities(st, items, as_of, fold) if e["id"] not in {x["id"] for x in ents}]
        ents = [dict(e, aliases=SE.visible_aliases(st, e["id"], fold)) for e in ents]
        items += hop_items(st, res["entities"], scope, as_of, ctx["pm_excluded"], k)
        if "S4" in ctx.get("ready", ()) and (row["needs"] == "S4" or row["kind"] == "global"):
            # S4: a global question goes to ask_global, as G3 preparation will send it (section 8.7): the passing
            # summary sentences (kind topic, dated by their earliest cited fact) and the members' dated timeline.
            # The timeline recall of section 14.3 counts what ask_global returns, so a global row is judged on its
            # answer alone; the other S4 rows (time and exclusion) keep the search items too: more surface, stricter
            g = SE.ask_global(st, row["q"], scope=scope, as_of=as_of, exclude=ctx["pm_excluded"])
            got = [s for t in g["topics"] for s in t["sentences"]] + list(g["timeline"])
            if row["kind"] == "global":
                return {"items": got, "entities": []}
            items += got
    return {"items": items, "entities": ents}


def denied_sources(ctx: dict) -> set:
    """Sources nothing may come from: excluded (hidden call, PM), revoked or deleted, as uris under the project."""
    out = set(ctx["pm_excluded"])
    out |= {r[0] for r in ctx["store"].q("SELECT uri FROM source WHERE state IN ('excluded', 'revoked', 'deleted')")}
    return out


def quote_valid(ctx: dict, item: dict) -> List[bool]:
    """Each text the item returns is verbatim at its locator: a snippet is its revision's text at `chars` (the register
    event at its line, a Tracker row holds its item text), a quote sits in the snippet at its locator."""
    st = ctx["store"]

    def snippet_ok(sid: int) -> bool:
        r = st.one("SELECT sn.text, sn.locator, rv.content_hash, s.kind FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id"
                   " JOIN source s ON s.id=rv.source_id WHERE sn.id=?", (sid,))
        if not r:
            return False
        loc = json.loads(r["locator"])
        if r["kind"] == "tracker":
            return bool(loc.get("text")) and loc["text"] in r["text"]
        full = ctx["texts"].get(r["content_hash"])
        if full is None:
            return False
        if r["kind"] == "register":
            n = int(loc["lines"][0])
            lines = full.split("\n")
            try:
                return n <= len(lines) and json.loads(lines[n - 1]).get("id") == loc.get("event_id")
            except ValueError:
                return False
        a, b = loc.get("chars") or [0, 0]
        return full[a:b] == r["text"]

    if item.get("kind") == "snippet":
        return [snippet_ok(item["id"])]
    out = []
    for q in item.get("quotes") or []:
        # S3a: a file's revisions share locators (an edited section keeps its heading), and a quote of an LLM claim
        # may come from an earlier revision (history, as_of); the quote is valid at the revision it sits on
        sns = st.q("SELECT sn.id, sn.text FROM snippet sn JOIN revision rv ON rv.id=sn.revision_id JOIN source s"
                   " ON s.id=rv.source_id WHERE s.uri=? AND sn.locator=? ORDER BY rv.id DESC",
                   (q.get("uri"), json.dumps(q.get("locator"), ensure_ascii=False)))
        out.append(any((q.get("quote") or "") in sn["text"] and snippet_ok(sn["id"]) for sn in sns))
    return out


def judge(v, ctx: dict, gold2: dict, row: dict, res: dict) -> dict:
    """One row's result: facts found, leaks by kind, state, quote validity; pass when every fact is found, the state
    (C) holds and nothing leaks."""
    items, ents = res["items"], res["entities"]
    as_of = ES.utc(row["as_of"]) if row.get("as_of") else None
    blob = "\n".join([item_text(i) for i in items] + [" ".join([e.get("name") or ""] + list(e.get("aliases") or []))
                                                      for e in ents])
    facts = []
    for f in row.get("expect") or []:
        hit = [i for i in items if has_phrase(item_text(i), f["any"])]
        ent_hit = [e for e in ents if has_phrase(e.get("name") or "", f["any"])]
        if row.get("sources"):
            hit = [i for i in hit if any(s in (i.get("source") or "") for s in row["sources"])]
        if row.get("dated"):
            hit = [i for i in hit if (i.get("said_at") or "").startswith(str(row["dated"]))]
            ent_hit = []
        dated = [i for i in hit if i.get("kind") != "topic"]     # S4: a summary sentence finds, a fact dates
        facts.append({"any": f["any"], "found": bool(hit or ent_hit),
                      "said_at": min((i.get("said_at") or "" for i in dated), default="") or None})
    leak = row.get("leak") or {}
    leaks = {"future": [p for p in leak.get("future") or [] if has_phrase(blob, [p])],
             "stale": [p for p in leak.get("stale") or [] if has_phrase(blob, [p])],
             "excluded": sorted({p for p in list(leak.get("excluded") or []) +
                                 [p for x in gold2["excluded_facts"] for p in x["any"]] if has_phrase(blob, [p])}),
             "client": [f[0] for f in gold2["forbidden"][row["client"]] if has_phrase(blob, f)]}
    denied = denied_sources(ctx)
    for i in items:                                   # structural: rows from denied sources, rows dated after as_of
        srcs = [i.get("source") or ""] + [q.get("uri") or "" for q in i.get("quotes") or []]
        leaks["excluded"] += ["item:" + s for s in srcs if s in denied]
        if as_of:
            dates = [i.get("said_at") or ""] + [q.get("said_at") or "" for q in i.get("quotes") or []]
            leaks["future"] += ["item:{}@{}".format(i.get("source"), d) for d in dates if d and d > as_of]
    state_ok = None
    if row.get("state"):
        want = row["state"]
        e = next((e for e in ents if has_phrase(e.get("name") or "", [want["name"]])), None)
        got = (e or {}).get("status")
        state_ok = bool(e) and (got != "superseded" if want["status"] == "current" else got == want["status"])
        if as_of and e and got in ("done", "superseded") and want["status"] in ("open", "current"):
            leaks["future"].append("status:{}={}".format(e["id"], got))
    checks = [q for i in items for q in quote_valid(ctx, i)] if v.name != "A" else []
    order_ok = None
    if row.get("order"):
        # S4: the order of the facts returned (at least two, each dated); a missing fact is counted by recall, and
        # the row passes only with every fact found (spec 17 S4: recall at least 75% with correct order)
        dates = [f["said_at"] for f in facts if f["found"]]
        order_ok = len(dates) >= 2 and all(dates) and dates == sorted(dates)
    ok = all(f["found"] for f in facts) and state_ok is not False and order_ok is not False \
        and not any(leaks[k] for k in ("future", "stale", "excluded", "client"))
    facts_found = [i for i in items if i.get("kind") in ("claim", "edge") and any(
        has_phrase(item_text(i), f["any"]) for f in row.get("expect") or [])]
    derived = derived_confirmed(ctx, items) if v.name != "A" else None
    if row["kind"] == "modality":
        # S3a: modality is carried by claims and edges, text alone never answers it. "proposal": a matching fact
        # says proposal and none counts as confirmed; "not_confirmed": a matching fact and none counts as confirmed
        # (spec 7.4: modality confirmation with a primary or pm source)
        confirmed = [i for i in facts_found if i.get("modality") == "confirmation" and (i.get("confirmations") or 0) > 0]
        want_mod = row.get("modality")
        ok = ok and bool(facts_found) and not confirmed and (
            want_mod != "proposal" or any(i.get("modality") == "proposal" for i in facts_found))
    if row.get("history") and v.name != "C":
        ok = False                     # "changed later" lives in the entity timeline only
    return {"id": row["id"], "kind": row["kind"], "needs": row["needs"], "status": "pass" if ok else "fail",
            "expected": row["expected"][v.name], "facts": facts, "leaks": leaks, "state_ok": state_ok,
            "order_ok": order_ok, "quotes_valid": sum(checks), "quotes": len(checks),
            "top": [i.get("source") or "" for i in items], "derived_confirmed": derived}


def derived_confirmed(ctx: dict, items: List[dict]) -> List[int]:
    """Spec 7.4, checked against the store and not the item's own count: returned claims and edges shown as confirmed
    (modality confirmation, confirmations > 0) whose evidence holds no primary or pm source. Must be []."""
    st, bad = ctx["store"], []
    for i in items:
        if i.get("kind") not in ("claim", "edge") or i.get("modality") != "confirmation" or not i.get("confirmations"):
            continue
        if i.get("origin") == "pm" or not isinstance(i.get("id"), int):
            continue                    # a PM supersede or override row is its own primary source
        if not st.one("SELECT 1 FROM evidence ev JOIN snippet sn ON sn.id=ev.snippet_id JOIN revision rv ON"
                      " rv.id=sn.revision_id JOIN source s ON s.id=rv.source_id WHERE ev.target=? AND ev.target_id=?"
                      " AND s.origin IN ('primary', 'pm')", (i["kind"], i["id"])):
            bad.append(i["id"])
    return bad


# ---------------------------------------------------------------- gold v2: one set, one vector mode

def evaluate_v2(v, ctx: dict, gold2: dict, set_name: str, embedder=None, fixture_dir: Optional[Path] = None) -> dict:
    fixture = replay_fixture(ctx, fixture_dir or EXTRACT, set_name == "small") if v.name == "C" else None
    ready = ready_set(fixture_dir)
    ctx["ready"] = ready
    if v.name == "C" and "S4" in ready:
        fixture = dict(fixture or {}, topics=topic_step(ctx, TOPICS, set_name == "small"))
    if embedder is not None and not ctx["store"].one("SELECT 1 FROM snippet WHERE vec IS NOT NULL"):
        raise SystemExit("G0 {}: the run with vectors stored no snippet vector (the embed server answered nothing)"
                         .format(v.name))
    rows = []
    top = int(gold2.get("top", 6))
    for row in gold2["rows"]:
        if v.name == "C" and row["needs"] not in ready:
            rows.append({"id": row["id"], "kind": row["kind"], "needs": row["needs"], "status": "not_evaluated",
                         "missing": "{} ({})".format(row["needs"], {"S3": "LLM extraction", "S4": "topic summaries"}[row["needs"]]),
                         "expected": row["expected"]["C"]})
            continue
        qvec = None
        if embedder is not None:
            vecs = embedder([row["q"]])
            qvec = vecs[0] if vecs else None
            if qvec is None:
                raise SystemExit("G0 {}: the run with vectors got no query vector for {}".format(v.name, row["id"]))
        k = int(row.get("top") or top)
        got = judge(v, ctx, gold2, row, ask(v, ctx, row, k, qvec))
        if v.name != "A":
            got["live_leaks"] = live_leaks(v, ctx, gold2, row, k)
        rows.append(got)
    lat = latency(v, ctx, gold2, rows)
    return dict(metrics(rows, ctx, set_name), rows=rows, latency=lat, fixture=fixture,
                index_cost=index_cost(ctx, fixture), passes=len(ctx["passes"]))


def live_leaks(v, ctx: dict, gold2: dict, row: dict, k: int) -> dict:
    """The row's question through search(mode="live") as the app asks it during a call (now, no as_of, the PM's
    exclusions passed): the client and excluded leaks of what it returns. Future and stale do not apply to "now"."""
    res = SE.search(ctx["store"], row["q"], scope=scope_of(ctx, row), exclude=ctx["pm_excluded"], kinds=v.kinds,
                    mode="live", budget=SE.Budget(k=k, ms=150))
    now = {key: val for key, val in row.items() if key not in ("as_of", "state", "order", "history", "dated")}
    got = judge(v, ctx, gold2, now, {"items": list(res["items"]), "entities": list(res.get("entities") or [])})
    return {"client": got["leaks"]["client"], "excluded": got["leaks"]["excluded"]}


def latency(v, ctx: dict, gold2: dict, rows: List[dict]) -> dict:
    """search(mode="live") and mode="prep" over the evaluated rows' questions (A: its folder lookup), LOOKUP_REPS each."""
    live, prep = [], []
    asked = {r["id"] for r in rows if r["status"] != "not_evaluated"}
    for row in gold2["rows"]:
        if row["id"] not in asked:
            continue
        scope = scope_of(ctx, row)
        for _ in range(LOOKUP_REPS):
            t = time.perf_counter()
            if v.name == "A":
                ask(v, ctx, row, 6)
                live.append((time.perf_counter() - t) * 1000)
                continue
            SE.search(ctx["store"], row["q"], scope=scope, exclude=ctx["pm_excluded"], kinds=v.kinds, mode="live")
            live.append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            SE.search(ctx["store"], row["q"], scope=scope, as_of=row.get("as_of"), exclude=ctx["pm_excluded"],
                      kinds=v.kinds, mode="prep")
            prep.append((time.perf_counter() - t) * 1000)
    return {"engine": "folder index (A)" if v.name == "A" else "evidence store",
            "live_p50_ms": quantile(live, 0.5), "live_p95_ms": quantile(live, 0.95),
            "prep_p50_ms": quantile(prep, 0.5) if prep else None, "prep_p95_ms": quantile(prep, 0.95) if prep else None}


def index_cost(ctx: dict, fixture: Optional[dict]) -> dict:
    st = ctx["store"]
    segs = docs = 0
    for r in st.q("SELECT id FROM revision WHERE extract_state<>'not_needed' AND superseded_at IS NULL"):
        docs += 1
        segs += len(SG.of_revision(st, r["id"]))
    plan, budget = ctx["cost"].get("docs/acme/phase-two-plan.md", []), ctx["cost"].get("docs/acme/phase-two-budget.md", [])
    return {"segments": segs, "documents": docs, "segments_per_document": round(segs / docs, 2) if docs else None,
            "tokens": (fixture or {}).get("tokens", 0),
            "changed_section_resegments": plan[1] if len(plan) > 1 else None, "changed_section_expected": 1,
            "revert_resegments": budget[2] if len(budget) > 2 else None,
            "move_new_revisions": ctx["moved"]["new_revisions"], "move_resegments": ctx["moved"]["new_segments"],
            "moved_files": ctx["moved"]["files"]}


def rate(sel: List[dict]) -> dict:
    n = sum(1 for r in sel if r["status"] == "pass")
    return {"rate": pct(n, len(sel)), "n": n, "of": len(sel)}


def metrics(rows: List[dict], ctx: dict, set_name: str) -> dict:
    """The new columns of spec section 14.3 over the evaluated rows only (not_evaluated rows are counted apart)."""
    ev = [r for r in rows if r["status"] != "not_evaluated"]
    by = lambda *kinds: [r for r in ev if r["kind"] in kinds]          # noqa: E731
    glob_rows = by("global")
    tl_found = sum(1 for r in glob_rows for f in r["facts"] if f["found"])
    tl_total = sum(len(r["facts"]) for r in glob_rows)
    evid = [r for r in ev if r["id"] in EVIDENCE_ROWS]
    shared = [r for r in ev if r["id"] in SHARED_ROWS]
    q_ok, q_all = sum(r.get("quotes_valid", 0) for r in ev), sum(r.get("quotes", 0) for r in ev)
    store_rows = any(r.get("derived_confirmed") is not None for r in ev)      # B and C (A has no store)
    out = {"rows_evaluated": len(ev), "rows_not_evaluated": len(rows) - len(ev), "rows_passed": rate(ev)["n"],
           "expected_mismatch": [r["id"] for r in ev if r["status"] != r["expected"]],
           "hop_answer_rate": rate(by("hop")), "paraphrase_answer_rate": rate(by("paraphrase", "paraphrase_uk")),
           "paraphrase_uk": rate(by("paraphrase_uk")),
           "timeline_recall": pct(tl_found, tl_total), "timeline_order": all(r["order_ok"] for r in glob_rows) if glob_rows else None,
           "evidence_recall": rate(evid), "quote_validity": pct(q_ok, q_all), "quotes_checked": q_all,
           # S3a: modality rows passed, and confirmed facts with only derived evidence (None for A: no store)
           "modality_accuracy": rate(by("modality"))["rate"] if store_rows else None,
           "derived_confirmed": len({x for r in ev for x in r.get("derived_confirmed") or []}) if store_rows else None,
           "future_leaks": sum(len(r["leaks"]["future"]) for r in ev),
           "stale_returned": sum(len(r["leaks"]["stale"]) for r in ev),
           "excluded_leaks": sum(len(r["leaks"]["excluded"]) for r in ev),
           "client_leaks": sum(len(r["leaks"]["client"]) for r in ev),
           "shared_facts_kept": rate(shared)}
    if any("live_leaks" in r for r in ev):     # B and C: the same rows through mode="live" (now, PM exclusions)
        out["live_client_leaks"] = sum(len(r["live_leaks"]["client"]) for r in ev)
        out["live_excluded_leaks"] = sum(len(r["live_leaks"]["excluded"]) for r in ev)
    if ctx["scale"]:            # the scale set's extraction is generated: no hop or paraphrase gate reads it
        out["generated_extraction"] = {"docs": len(ctx["generated"]), "gated": False}
    return out


EVIDENCE_ROWS = set()           # filled from the gold rows (`evidence`), see run_v2
SHARED_ROWS = set()


def run_v2(v, gold: dict, gold2: dict, gold2_path: Path, tmp: Path, sets, mdir: Optional[Path]) -> dict:
    EVIDENCE_ROWS.clear()
    EVIDENCE_ROWS.update(r["id"] for r in gold2["rows"] if r.get("evidence"))
    SHARED_ROWS.clear()
    SHARED_ROWS.update(r["id"] for r in gold2["rows"] if r.get("shared"))
    out = {"gold_version": 2, "gold_sha256": hashlib.sha256(gold2_path.read_bytes()).hexdigest(),
           "fixture_v2_sha": tree_sha(OVERLAY, REVISIONS), "ready": sorted(ready_set()), "sets": {}}
    modes = ("no_vectors",) if v.name == "A" else ("no_vectors", "vectors")
    with embed_server(mdir if v.name != "A" else None) as emb:
        for s in sets:
            out["sets"][s] = {}
            for m in modes:
                if m == "vectors" and emb is None:
                    why = ("no bge-m3 model folder (models/bge-m3-int8 or G0_BGE_M3_DIR): the run with vectors is "
                           "evaluated on a machine with the model") if not mdir else \
                        "the embed server did not come up on loopback within 180 s"
                    out["sets"][s][m] = {"skipped": why}
                    continue
                ctx = build_v2(tmp / "v2-{}-{}".format(s, m), gold, gold2, s == "scale", emb if m == "vectors" else None)
                ctx["gold_sha256"] = out["gold_sha256"]
                try:
                    out["sets"][s][m] = evaluate_v2(v, ctx, gold2, s, emb if m == "vectors" else None)
                finally:
                    ctx["store"].close()
    return out


def s2_gate(res: dict) -> Optional[dict]:
    """The S2 G0 gate (spec section 17, S2) for B and C: prep and live leaks 0 on the v1 targets; on every evaluated
    run of gold v2 client, future and excluded leaks 0 in prep, client and excluded leaks 0 in mode live (the same
    rows, now), quote validity 100%, evidence recall of register and Tracker facts 100%; mode live p95 on the scale
    set at most 150 ms."""
    if res["variant"] == "A" or "v2" not in res:
        return None
    checks = {"prep_leaks_0": res["totals"]["prep_leaks"] == 0, "live_leaks_0": res["totals"]["live_leaks"] == 0}
    for s, modes in res["v2"]["sets"].items():
        for m, r in modes.items():
            if "skipped" in r:
                checks["{}/{} skipped".format(s, m)] = None
                continue
            k = "{}/{} ".format(s, m)
            checks[k + "client_leaks_0"] = r["client_leaks"] == 0
            checks[k + "future_leaks_0"] = r["future_leaks"] == 0
            checks[k + "excluded_leaks_0"] = r["excluded_leaks"] == 0
            checks[k + "quote_validity_100"] = r["quote_validity"] in (100.0, None)
            checks[k + "evidence_recall_100"] = r["evidence_recall"]["rate"] == 100.0
            checks[k + "live_leaks_0"] = r.get("live_client_leaks") == 0 and r.get("live_excluded_leaks") == 0
            if s == "scale":
                checks[k + "live_p95_le_150ms"] = r["latency"]["live_p95_ms"] <= 150
    return {"pass": all(x for x in checks.values() if x is not None), "checks": checks}


def s3_open(res: dict, b_res: Optional[dict] = None) -> List[str]:
    """Section 17 S3 lines that are not met and not gated (printed next to the gate so a PASS does not hide them):
    the paraphrase answer rate of C above B on the small set without vectors (a GraphRAG follow-up task)."""
    small = res["v2"]["sets"].get("small", {}).get("no_vectors")
    if not small or "skipped" in small:
        return []
    c = small["paraphrase_answer_rate"]
    try:
        b = (b_res or newest("B"))["v2"]["sets"]["small"]["no_vectors"]["paraphrase_answer_rate"]
    except (SystemExit, KeyError, TypeError):
        return ["paraphrase above B: no B result"]
    if c["n"] > b["n"]:
        return []
    return ["paraphrase above B not met ({} of {}, B {} of {}; follow-up)".format(c["n"], c["of"], b["n"], b["of"])]


def s4_gate(res: dict) -> Optional[dict]:
    """The S4 G0 gate (spec section 17, S4) for C once S3 is ready: every gold v2 row evaluated (no not_evaluated
    left, so a missing or stale topic fixture fails here), global timeline recall at least 75% with the returned facts
    in order on the small set without vectors, topic fixture misses 0 there; future and excluded leaks 0 (topic
    sentences included) are the S2 checks on the same runs, and the S3 checks stay (the caller merges all three).
    Row x5 must reach the per-sentence filter on the small set: its negative control (the sentences before the hide)
    holds the hidden fact, so "excluded leaks 0" there is the filter's work, not empty data. On the scale set the
    noise documents' topics outrank it for that question (reported in the control, not gated)."""
    if res["variant"] != "C" or "S3" not in res.get("v2", {}).get("ready", []):
        return None
    checks: Dict[str, Optional[bool]] = {}
    for s, modes in res["v2"]["sets"].items():
        for m, r in modes.items():
            if "skipped" not in r:
                checks["{}/{} rows_not_evaluated_0".format(s, m)] = r["rows_not_evaluated"] == 0
    small = res["v2"]["sets"].get("small", {}).get("no_vectors")
    if small and "skipped" not in small:
        checks["small timeline_recall_ge_75"] = (small["timeline_recall"] or 0) >= 75.0
        checks["small timeline_order"] = small["timeline_order"] is True
        topics = (small.get("fixture") or {}).get("topics") or {}
        checks["small topic_fixture_misses_0"] = topics.get("misses") == 0
        checks["small x5_control_not_empty"] = bool((topics.get("control") or {}).get("x5-hidden-topic"))
    return checks


def s3_gate(res: dict, b_res: Optional[dict] = None) -> Optional[dict]:
    """The S3a G0 gate (spec section 17, S3) for C with a recorded extraction fixture whose gold hash is current (the
    replay stops on "gold changed" otherwise): on the small set hop answer rate at least 4 of 6 and at least 2 more
    than B (B's newest saved result), fixture misses 0, modality accuracy 100%; derived counted as confirmed 0 on every
    evaluated run; the S2 checks still pass (added by the caller). Paraphrase rates are reported, not gated here."""
    if res["variant"] != "C" or "S3" not in res.get("v2", {}).get("ready", []):
        return None
    checks: Dict[str, Optional[bool]] = {}
    small = res["v2"]["sets"].get("small", {}).get("no_vectors")
    if small and "skipped" not in small:
        hop = small["hop_answer_rate"]["n"]
        checks["small hop_ge_4_of_6"] = hop >= 4 and small["hop_answer_rate"]["of"] >= 6
        try:
            b = (b_res or newest("B"))["v2"]["sets"]["small"]["no_vectors"]["hop_answer_rate"]["n"]
            checks["small hop_ge_B_plus_2"] = hop >= b + 2
        except (SystemExit, KeyError, TypeError):
            checks["small hop_ge_B_plus_2"] = False      # no B result saved: the gate cannot pass without it
        checks["small fixture_misses_0"] = (small.get("fixture") or {}).get("misses") == 0
        checks["small modality_accuracy_100"] = small["modality_accuracy"] == 100.0
    for s, modes in res["v2"]["sets"].items():
        for m, r in modes.items():
            if "skipped" not in r:
                checks["{}/{} derived_confirmed_0".format(s, m)] = r["derived_confirmed"] == 0
    return checks


# ---------------------------------------------------------------- PB-53 G3 S2: the prep gold (spec 12.2 to 12.4)

GOLD_PREP = HERE / "gold_prep.yaml"
PREP_FIX = FIX / "prep"
PREP_CAVEAT = ("The prep gold and the overlay's extraction are authored by the team that knows the fixture (route: "
               "authored), not a real model's output: C-prep numbers measure selection, ranking, budget and access on "
               "that extraction, not extraction quality (spec 12.4, 12.5).")
PREP_PENDING = ("related (PB-53 S1) is not importable on this tree: C's graph step runs bench_hop_walk, and B-prep and "
                "C-prep (related.select) and the 12.4 gate wait for the S1 merge")
PREP_TOPICS = PREP_FIX / "topics"       # the prep project's summary requests the frozen fixtures/topics lacks
HOP_VIAS = ("hop1", "hop2")
TRACKER_TASK = re.compile(r"^- .*\(project [^;]*; since ")       # an open register task line of tracker.text()


def prep_overlay_sha() -> str:
    """The overlay's files and answers (fixtures/prep without its topic fixture, which is recorded against this)."""
    return tree_sha(PREP_FIX, skip=("topics",))


def code_sha() -> str:
    """The code and data a results JSON comes from: the bench, its golds and fixtures, the engine package and the
    shared rules (no caches, no results). A result run from a tree that was committed later is checked by running
    `run.py --code-sha` at that commit: equal hashes, same code."""
    m0 = HERE.parents[1]
    roots = [HERE / "run.py", GOLD, GOLD2, GOLD_PREP, FIX, m0 / "livetips_m0", m0.parent.parent / "rules"]
    h = hashlib.sha256()
    for root in roots:
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(
            p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
        for p in files:
            h.update(os.path.relpath(p, m0.parent.parent).encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def tree_dirty() -> Optional[bool]:
    """Uncommitted changes under spikes/m0 or rules outside the results folder (None when git is not there)."""
    try:
        r = subprocess.run(["git", "-C", str(HERE), "status", "--porcelain", "--", str(HERE.parents[1]),
                            str(HERE.parents[3] / "rules")], capture_output=True, text=True, timeout=20)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode:
        return None
    return any("/bench/g0/results/" not in ln for ln in r.stdout.splitlines() if ln.strip())


def prep_words(t: dict, seed_names=()) -> set:
    """The content words a hop fact's quote must not share (12.2 row 1): title, series, agenda, invite names and
    companies, note, and the seeds' names and aliases when known."""
    bits = [t.get("title") or "", (t.get("series") or "").replace("-", " "), t.get("note") or ""]
    bits += [str(a) for a in t.get("agenda") or []]
    bits += [str(p.get(k) or "") for p in t.get("theirs") or [] for k in ("name", "company")]
    bits += [str(s) for s in seed_names or ()]
    return {w for b in bits for w in words(b)} - CONTENT_STOP


def check_prep_gold(gp: dict, seeds: Optional[Dict[str, List[str]]] = None) -> List[str]:
    """Load-time promises of gold_prep.yaml. seeds: target id -> the seeds' names and aliases (computed by related);
    None checks every other word source and leaves the seed words to the run that has the selection."""
    bad = []
    targets = gp.get("targets") or []
    ids = [t["id"] for t in targets]
    if len(set(ids)) != len(ids):
        bad.append("prep gold: duplicate target id")
    hops, globex_hops = 0, 0
    for t in targets:
        if not t.get("as_of") or not t.get("title"):
            bad.append("{}: as_of and title are required".format(t["id"]))
        avoid = prep_words(t, (seeds or {}).get(t["id"], ()))
        for f in t.get("expect") or []:
            if f.get("via") not in ("seed", "hop1", "hop2", "topic", "text"):
                bad.append("{} {}: via {!r} is not one of seed, hop1, hop2, topic, text".format(t["id"], f["id"], f.get("via")))
            if not any(norm(p) in norm(f.get("quote") or "") for p in f.get("any") or []):
                bad.append("{} {}: no phrase of `any` is in its quote".format(t["id"], f["id"]))
            if f.get("via") not in HOP_VIAS:
                continue
            hops += 1
            globex_hops += t.get("client") == "globex"
            shared = sorted((words(f.get("quote") or "") - CONTENT_STOP) & avoid)
            if shared:
                bad.append("{} {}: the hop fact's quote shares {} with the call's title, series, agenda, invite, note or "
                           "seeds".format(t["id"], f["id"], ", ".join(shared)))
            r = f.get("reason") or {}
            if not r.get("seed") or not r.get("path"):
                bad.append("{} {}: a hop fact needs reason.seed and reason.path".format(t["id"], f["id"]))
            if f.get("start") not in ("invite", "note"):
                bad.append("{} {}: start must say how the chain's start becomes a seed (invite or note)".format(t["id"], f["id"]))
        # the Tracker case of 5.1 (a target with an open register task in A's Tracker text needs a `tracker: true` in_a
        # fact) is checked against A's actual Tracker text in a_prep_gold, not by client here
    if hops < 8:
        bad.append("prep gold: {} hop facts, at least 8 are required".format(hops))
    if globex_hops < 2:
        bad.append("prep gold: {} Globex hop facts, at least 2 are required".format(globex_hops))
    return bad


PATH_FORMS = ("absolute", "home", "folder", "relative", "nfd")
FALLBACK_STORES = ("missing", "empty", "no_extraction", "half_extracted")
REVOKE_HOWS = ("state_only_pass", "log_then_index_pass_and_compact")


def check_prep_rows(gp: dict) -> List[str]:
    """Rows 3 to 5 of 12.2 complete before the gold is frozen: every row names a target of the gold, and every row
    carries its "present before" precondition (the fact is in the block before the untick or the hide, else the row
    passes vacuously; for the readiness cases, the ready store's block has at least that many items)."""
    bad, ids = [], {t["id"] for t in gp.get("targets") or []}

    def need(row: dict, key: str) -> None:
        if not row.get(key):
            bad.append("{}: `{}` is required".format(row.get("id"), key))
    pm = gp.get("pm_choices") or []
    for r in pm:
        if r.get("target") not in ids:
            bad.append("{}: target {!r} is not a prep target".format(r.get("id"), r.get("target")))
        need(r, "present_before")
        if not (r.get("hidden") or r.get("kept")):
            bad.append("{}: a PM choice row needs `hidden` or `kept`".format(r.get("id")))
        if r.get("untick") and not set(r.get("forms") or ()) <= set(PATH_FORMS):
            bad.append("{}: forms must be among {}".format(r.get("id"), ", ".join(PATH_FORMS)))
        if r.get("kept"):
            need(r, "kept_from")
    if not any(r.get("hidden") and r.get("untick") and set(r.get("forms") or ()) == set(PATH_FORMS) for r in pm):
        bad.append("pm_choices: no row unticks a file stated only there in all five path forms")
    if not any(r.get("kept") and r.get("untick") for r in pm):
        bad.append("pm_choices: no row unticks a file whose fact is also stated elsewhere")
    if not any(r.get("untick_item_of") for r in pm):
        bad.append("pm_choices: no row unticks an item")
    rv = gp.get("revoke") or []
    for r in rv:
        if r.get("target") not in ids:
            bad.append("{}: target {!r} is not a prep target".format(r.get("id"), r.get("target")))
        need(r, "present_before")
        need(r, "hide_call")
        if not r.get("sequence") and r.get("how") not in REVOKE_HOWS:
            bad.append("{}: how must be one of {}".format(r.get("id"), ", ".join(REVOKE_HOWS)))
    if {r.get("how") for r in rv if not r.get("sequence")} != set(REVOKE_HOWS):
        bad.append("revoke: both hide paths (state-only pass, log then index pass and compact) are required")
    if not any(r.get("sequence") and r.get("ledger") == "tombstone" for r in rv):
        bad.append("revoke: the ledger case of 7.5 is required")
    fb = gp.get("fallback") or []
    for r in fb:
        if r.get("target") not in ids:
            bad.append("{}: target {!r} is not a prep target".format(r.get("id"), r.get("target")))
        if not int(r.get("ready_items_before") or 0) >= 1:
            bad.append("{}: `ready_items_before` of at least 1 is required".format(r.get("id")))
        if r.get("store") in ("missing", "empty") and r.get("prompt_equals_a") is not True:
            bad.append("{}: the unavailable and empty cases must be byte-equal to A-prep".format(r.get("id")))
    if sorted(r.get("store") for r in fb) != sorted(FALLBACK_STORES):
        bad.append("fallback: the four readiness cases {} are required, once each".format(", ".join(FALLBACK_STORES)))
    return bad


def load_prep_gold(path: Path = GOLD_PREP, seeds: Optional[Dict[str, List[str]]] = None,
                   ctx: Optional[dict] = None) -> dict:
    """gold_prep.yaml with its load-time promises (12.2 row 1); a violating row fails the load. ctx (the built prep
    project): the seed words are computed on it, seed_names per target (related.seeds' own output where related is
    importable, plus the bench's widened superset of the 5.2 step 2 rules), so the check never waits for S1 and never
    passes because related is missing. seeds: given seed words per target (tests), used together with ctx's."""
    gp = load_gold(path)
    if ctx is not None:
        seeds = {t["id"]: list((seeds or {}).get(t["id"], ())) + seed_names(ctx["store"], t, ctx)
                 for t in gp.get("targets") or []}
    bad = check_prep_gold(gp, seeds) + check_prep_rows(gp)
    if bad:
        raise SystemExit("G0 prep gold is broken:\n- " + "\n- ".join(bad))
    return gp


def prep_overlay() -> dict:
    return load_gold(PREP_FIX / "overlay.yaml")


def replay_prep_overlay(ctx: dict, overlay: dict, work: Path, small: bool = True) -> dict:
    """The overlay's authored extraction as <seg_hash>.json next to a copy of fixtures/extract, replayed with it through
    replay_fixture. Every overlay file is one pending segment with one answer, and every answer is used."""
    st = ctx["store"]
    work.mkdir(parents=True, exist_ok=True)
    for p in EXTRACT.glob("*.json"):
        shutil.copyfile(p, work / p.name)
    answers = {unicodedata.normalize("NFC", k): v for k, v in (overlay.get("answers") or {}).items()}
    used, trusted = set(), set()
    for r in st.q("SELECT rv.id, s.uri FROM revision rv JOIN source s ON s.id=rv.source_id WHERE rv.extract_state='pending'"
                  " ORDER BY rv.id"):
        uri = unicodedata.normalize("NFC", r["uri"])
        if uri not in answers:
            continue
        segs = SG.of_revision(st, r["id"])
        if len(segs) != 1:
            raise SystemExit("G0 prep overlay stale: {} has {} segments, the overlay authors one".format(uri, len(segs)))
        (work / (segs[0]["seg_hash"] + ".json")).write_text(json.dumps(
            {"seg_hash": segs[0]["seg_hash"], "extractor": overlay.get("extractor"), "route": "authored", "base_line": 1,
             "answers": [json.dumps(answers[uri], ensure_ascii=False)], "in_tokens": 0, "out_tokens": 0}), encoding="utf-8")
        used.add(uri)
        trusted.add(segs[0]["seg_hash"])
    unused = sorted(set(answers) - used)
    if unused:
        raise SystemExit("G0 prep overlay stale: answers no pending segment used: " + ", ".join(unused))
    # the overlay's answers are authored and checked above (one per file, every one used); C's recorded fixture keeps
    # its own manifest rule, and with no recorded fixture at all the base segments are misses, not "stale"
    out = replay_fixture(ctx, work, small, frozenset(trusted))
    out["overlay_answers"] = len(used)
    return out


def build_prep(base: Path, gold: dict, gold2: dict, gold2_sha: str, extract: bool = True, topics: bool = True,
               strict: bool = True, scale: bool = False) -> dict:
    """The prep gold's project: gold v2 (the small set, or the scale set with scale=True: its noise documents and their
    generated extraction) plus the overlay, the extraction and topic fixtures replayed; fixture misses fail the run on
    the small set only, as for C.
    topics: the topic step (the slow part; only C-prep reads topics). strict=False (A and B runs): a broken extraction
    fixture is reported in prep_fixture instead of ending the run, as A and B never replayed C's fixture before."""
    ov = prep_overlay()
    ctx = build_v2(base, gold, gold2, scale, PREP_OPTS["embedder"],
                   extra={"files": PREP_FIX / "files", "dates": ov.get("file_dates")})
    ctx["gold_sha256"] = gold2_sha
    ctx["prep_fixture"] = None
    if extract:
        try:
            ctx["prep_fixture"] = replay_prep_overlay(ctx, ov, base / "extract", small=not scale)
        except SystemExit as e:
            if strict or not str(e).startswith("G0 C:"):          # the prep overlay's own staleness always stops
                raise
            ctx["prep_fixture"] = {"state": "error", "why": str(e)}
    ctx["ready"] = ready_set()
    if topics and ctx["prep_fixture"] and ctx["prep_fixture"].get("state") != "error" and "S4" in ctx["ready"]:
        ctx["prep_fixture"]["topics"] = prep_topic_step(ctx, strict=not scale)
    return ctx


def prep_topics_manifest(gold2_sha: str) -> dict:
    """What the prep topic fixture is recorded against: gold v2, the extraction fixture, the frozen topic fixture
    and the overlay; any change makes it stale."""
    return {"gold_sha256": gold2_sha, "extract_sha": tree_sha(EXTRACT), "topics_sha": tree_sha(TOPICS),
            "overlay_sha": prep_overlay_sha()}


def prep_topic_step(ctx: dict, topics_dir: Optional[Path] = None, strict: bool = True) -> dict:
    """The prep project's topics, replayed (spec 12.2): every summary request is answered from the frozen
    fixtures/topics or, for the requests the overlay's claims change, from fixtures/prep/topics (--record-prep-topics),
    with the sources as before the state changes, as topic_step does. A request with no file in either is a miss, and
    any miss on the small set (strict) fails the run as "prep topic fixture stale"; on the scale set (strict=False)
    misses are counted, as for C's topic step."""
    pdir = topics_dir or PREP_TOPICS
    st = ctx["store"]
    mp = pdir / "manifest.json"
    if not mp.is_file():
        raise SystemExit("G0 C: prep topic fixture stale: {} has no manifest.json; record it (run.py "
                         "--record-prep-topics)".format(pdir.name))
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    want = prep_topics_manifest(ctx.get("gold_sha256") or "")
    changed = sorted(k for k, v in want.items() if manifest.get(k) != v)
    if changed:
        raise SystemExit("G0 C: prep topic fixture stale: recorded against another {}; re-record it (run.py "
                         "--record-prep-topics)".format(", ".join(changed)))
    hits, own, misses = [0], [0], [0]

    def ask(user: str, cap: int) -> dict:
        key = topic_request_key(user) + ".json"
        for d, n in ((TOPICS, hits), (pdir, own)):
            if (d / key).is_file():
                n[0] += 1
                return {"text": json.loads((d / key).read_text(encoding="utf-8"))["answer"]}
        misses[0] += 1
        raise TP.Skip("no fixture for this request")
    with before_state(st):
        det = TP.detect(st)
        rep = TP.summarise(st, ask, EX.load_rules(), at=SUMMARY_AT, tokens=lambda s: W.tokens(s, "api"))
    out = dict(rep, detect=det, hits=hits[0], prep_hits=own[0], misses=misses[0], route=manifest.get("route"),
               stale_after_state=st.one("SELECT count(*) FROM topic WHERE state='stale'")[0],
               topics=st.one("SELECT count(*) FROM topic")[0])
    if misses[0] and strict:        # the scale set's noise changes some requests: reported there, as for C
        raise SystemExit("G0 C: prep topic fixture stale: {} summary requests of the prep project have no fixture file; "
                         "re-record it (run.py --record-prep-topics)".format(misses[0]))
    return out


def record_prep_topics(gold_path: Path = GOLD, gold2_path: Path = GOLD2, out_dir: Path = PREP_TOPICS) -> dict:
    """--record-prep-topics: build the prep project as C-prep does (overlay and extraction replayed, sources as before
    the state changes) and write one <sha256 of the request text>.json for every summary request the frozen
    fixtures/topics has no file for, answered by authored_summary (no model, no network), plus manifest.json. The
    folder is replaced as a whole."""
    gold, gold2 = load_gold(gold_path), load_gold(gold2_path)
    sha = hashlib.sha256(Path(gold2_path).read_bytes()).hexdigest()
    answers: Dict[str, str] = {}
    frozen = [0]
    with tempfile.TemporaryDirectory(prefix="g0-prep-topics-") as tmp, store_env(Path(tmp)):
        ctx = build_prep(Path(tmp) / "rec", gold, gold2, sha, topics=False)
        st = ctx["store"]

        def ask(user: str, cap: int) -> dict:
            key = topic_request_key(user)
            if (TOPICS / (key + ".json")).is_file():
                frozen[0] += 1
                return {"text": json.loads((TOPICS / (key + ".json")).read_text(encoding="utf-8"))["answer"]}
            answers[key] = authored_summary(user)
            return {"text": answers[key]}
        try:
            with before_state(st):
                TP.detect(st)
                TP.summarise(st, ask, EX.load_rules(), at=SUMMARY_AT, tokens=lambda s: W.tokens(s, "api"))
        finally:
            st.close()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for h, text in sorted(answers.items()):
        (out_dir / (h + ".json")).write_text(json.dumps({"request_sha256": h, "route": "authored", "answer": text},
                                                        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    manifest = dict(prep_topics_manifest(sha), route="authored", model="none", requests=len(answers),
                    frozen_hits=frozen[0],
                    note="PB-53 S2: the prep project's summary requests that fixtures/topics has no file for (the "
                         "overlay's claims change them), answered by authored_summary in run.py; no provider was "
                         "called.")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def prep_request(t: dict, root: Path, gold: dict) -> dict:
    req = {"route": gold.get("route", "codex"), "language": "en", "preset": gold.get("preset", "client_sync"),
           "today": t["as_of"][:10], "meeting": {"title": t["title"], "start": t["as_of"]},
           "participants": {"ours": [{"name": gold["aliases"][0]}], "theirs": list(t.get("theirs") or [])},
           "project": {"slug": gold["project"], "root": str(root)},
           "sources": [{"id": "s-folder", "type": "folder", "path": str(root), "title": gold["project"]}],
           "on_too_much": "passes", "control_wait_s": 0}
    if t.get("note"):
        req["instructions"] = t["note"]
    if t.get("agenda"):
        req["meeting"]["agenda"] = list(t["agenda"])
    return req


def a_prep_gold(ctx: dict, gp: dict, gold: dict) -> List[dict]:
    """A-prep on the prep project: A's packed ## Sources per target. Checks the gold against A's actual pack: every
    in_a fact must be there and no expect fact may be (else the gold would reward repeating A)."""
    out = []
    for t in gp["targets"]:
        got = VariantA().prep_context(prep_request(t, ctx["root"], gold))
        pack = got["context"]
        blocks = pack.split("=== SOURCE ")
        tracker = "\n".join(b for b in blocks if b.startswith("s-tracker "))
        rest = "\n".join(b for b in blocks if not b.startswith("s-tracker "))
        # a tracker fact must be in A's Tracker text and nowhere else in the pack (it isolates the Tracker case of 5.1)
        in_a = [{"id": f["id"], "in_pack": has_phrase(tracker, f["any"]) and not has_phrase(rest, f["any"])
                 if f.get("tracker") else has_phrase(pack, f["any"])} for f in t.get("in_a") or []]
        exp = [{"id": f["id"], "via": f["via"], "in_pack": has_phrase(pack, f["any"])} for f in t.get("expect") or []]
        tasks = tracker_tasks(tracker, t)
        has_tracker_fact = any(f.get("tracker") for f in t.get("in_a") or [])
        out.append({"id": t["id"], "client": t["client"], "pack_chars": len(pack), "passes": got["passes"],
                    "size": got["size"], "error": got["error"], "in_a": in_a, "expect_in_a": exp,
                    "tracker_tasks": len(tasks), "tracker_rule_ok": has_tracker_fact or not tasks,
                    "gold_ok": all(x["in_pack"] for x in in_a) and not any(x["in_pack"] for x in exp)
                    and (has_tracker_fact or not tasks)})
    return out


def tracker_tasks(tracker: str, t: dict) -> List[str]:
    """The target's open register tasks in A's Tracker text (12.2 row 1, the Tracker case of 5.1): task lines that name
    the target's client or a person on its invite."""
    names = {norm(t.get("client") or "")} | {norm(c) for c in t.get("companies") or []} | \
        {norm(p.get("name") or "") for p in t.get("theirs") or []}
    names.discard("")
    return [ln for ln in tracker.splitlines() if TRACKER_TASK.match(ln.strip())
            and any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", norm(ln)) for n in names)]


def v1_on_v2(ctx: dict, gold: dict, site: str) -> List[dict]:
    """Row 6: the 20 v1 prep facts through A on the gold v2 project (labelled; the v1 column stays on the v1 project)."""
    out = []
    for t in sorted(gold["targets"], key=lambda x: x["start"]):
        got = VariantA().prep_context(build_req(t, gold, ctx["root"], site))
        facts = [{"id": f["id"], "present": has_phrase(got["context"], f["any"])} for f in t["prep_facts"]]
        out.append({"id": t["id"], "found": sum(f["present"] for f in facts), "total": len(facts), "facts": facts})
    return out


def probe_v1_misses(ctx: dict, gold: dict, a_v1: List[dict], ks=(6, 12, 24)) -> dict:
    """Spec 12.1 kept as a reported line: a B-style text search (snippets, mode prep, the call title alone, the call's
    scope and as_of) over the gold v2 project reaches N of A's v1 misses at k = 6, 12, 24."""
    st = ctx["store"]
    miss = {(x["id"], f["id"]) for x in a_v1 for f in x["facts"] if not f["present"]}
    reach = {k: 0 for k in ks}
    for t in gold["targets"]:
        mine = [f for f in t["prep_facts"] if (t["id"], f["id"]) in miss]
        if not mine:
            continue
        scope = scope_of(ctx, {"title": t["title"], "companies": [p.get("company") for p in t.get("theirs") or []]})
        for k in ks:
            res = SE.search(st, t["title"], scope=scope, as_of=ES.utc(t["start"]), exclude=ctx["pm_excluded"],
                            kinds=("snippet",), mode="prep", budget=SE.Budget(k=k))
            text = "\n".join(item_text(i) for i in res["items"])
            reach[k] += sum(1 for f in mine if has_phrase(text, f["any"]))
    return {"a_v1_misses": len(miss), "b_reaches": {str(k): n for k, n in reach.items()},
            "line": "B reaches {} of A's {} v1 misses on the gold v2 project (title only, k=6/12/24: {})".format(
                reach[max(ks)], len(miss), "/".join(str(reach[k]) for k in ks))}


def prep_meeting(t: dict) -> dict:
    """The meeting a prep target stands for, as the build hands it to related.select."""
    return {"title": t["title"], "start": t["as_of"], "agenda": [str(a) for a in t.get("agenda") or []],
            "theirs": [dict(p) for p in t.get("theirs") or []]}


def related_seeds(ctx: dict, t: dict) -> Optional[List[str]]:
    """The target's seeds as related.seeds computes them (S1; the product's rules and limits, spec 5.2 step 2), as
    their names, entity names and visible aliases. None where related is not importable."""
    if REL is None:
        return None
    st = ctx["store"]
    scope = scope_of(ctx, {"title": t["title"], "companies": t.get("companies") or []})
    pctx = SE.prepared(st, scope, ES.utc(t["as_of"]), ctx["pm_excluded"])
    sd = REL.seeds(st, pctx, prep_meeting(t), t.get("note") or "", int(REL.load_prep()["seeds"]))
    out = []
    for s in sd:
        out.append(str(s.get("name") or ""))
        out += [r[0] for r in st.q("SELECT name FROM entity WHERE id=?", (s["id"],))]
        out += SE.visible_aliases(st, s["id"], pctx["fold"])
    return list(dict.fromkeys(x for x in out if x))


def seed_names(st, t: dict, ctx: Optional[dict] = None) -> List[str]:
    """The target's seed words: related.seeds' own output (names and visible aliases, when ctx is given and related
    is importable) plus a superset the bench builds itself, each rule of spec 5.2 step 2 widened (any status, any date,
    no count cap) and with every visible alias: the invite names and the hop facts' reason.seed names, every person an
    invite name (or its first word) is an alias of, every register task of the series' calls, of the target's client
    or whose text names it, every task, decision and risk a revision of the series carries, every task entity of the
    client, and every entity a visible alias of which occurs in the title, the agenda or the note. The superset keeps
    the reach check strict if related's limits change; related's output keeps it honest if its rules change."""
    out = list((related_seeds(ctx, t) or []) if ctx is not None else [])
    out += [str(p.get("name") or "") for p in t.get("theirs") or []]
    for f in t.get("expect") or []:
        s = (f.get("reason") or {}).get("seed") if f.get("via") in HOP_VIAS else None
        out += [str(x) for x in (s if isinstance(s, list) else [s]) if x]
    ids = set()
    for n in [x for x in out if x]:
        ids |= {r[0] for r in st.q("SELECT a.entity_id FROM alias a JOIN entity e ON e.id=a.entity_id WHERE e.type="
                                   "'person' AND a.alias_norm IN (?, ?) AND a.status<>'rejected'",
                                   (ES.norm_alias(n), ES.norm_alias(n.split()[0])))}
    # 5.2 step 2: tasks of the series or naming the client (here: every task of the client or naming it, open or not),
    # decisions and risks of the series' calls (here: every one any revision of the series carries, any date)
    clients = {norm(t.get("client") or "")} | {norm(c) for c in t.get("companies") or []}
    clients.discard("")
    series = t.get("series") or ""
    for r in st.q("SELECT e.id, e.client, e.name, group_concat(a.alias_norm, ' ') FROM entity e LEFT JOIN alias a ON "
                  "a.entity_id=e.id AND a.status<>'rejected' WHERE e.type='task' GROUP BY e.id"):
        text = norm((r[2] or "") + " " + (r[3] or ""))
        if norm(r[1] or "") in clients or any(re.search(r"(?<!\w)" + re.escape(c) + r"(?!\w)", text) for c in clients):
            ids.add(r[0])
    # register tasks (they carry no entity_rev): every one, any status and any client, whose add or joined call is of
    # the series, whose client is the target's, or whose text names the client
    for tid, it in IG.register_fold_at(st, ES.utc(t["as_of"]), passing=False).items():
        calls = [str(it.get("call") or "")] + [str(h.get("call") or "") for h in it.get("history") or []]
        hc = {norm(str(it.get("client") or ""))} | {norm(str(h.get("client") or "")) for h in it.get("history") or []}
        text = str(it.get("text") or "")
        if (series and (str(it.get("series") or "") == series or any(series in c for c in calls))) or hc & clients \
                or any(c in text.lower() for c in clients):
            out.append(text)
            ids.add(tid)
    if series:
        ids |= {r[0] for r in st.q("SELECT DISTINCT er.entity_id FROM entity_rev er JOIN revision rv ON rv.id="
                                   "er.revision_id JOIN source s ON s.id=rv.source_id JOIN entity e ON e.id=er.entity_id"
                                   " WHERE e.type IN ('task','decision','risk') AND (instr(s.uri, ?) > 0 OR"
                                   " substr(coalesce(s.call_key, ''), 17)=?)", (series, series))}
    said = norm(" ".join([t.get("title") or "", t.get("note") or ""] + [str(a) for a in t.get("agenda") or []]))
    for r in st.q("SELECT entity_id, alias_norm FROM alias WHERE status<>'rejected'"):
        if r[1] and re.search(r"(?<!\w)" + re.escape(norm(r[1])) + r"(?!\w)", said):
            ids.add(r[0])
    for eid in sorted(ids):
        out += [r[0] for r in st.q("SELECT name FROM entity WHERE id=?", (eid,))]
        out += [r[0] for r in st.q("SELECT alias_norm FROM alias WHERE entity_id=? AND status<>'rejected' ORDER BY "
                                   "alias_norm", (eid,))]
    seen, uniq = set(), []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def b_text_reach(ctx: dict, gp: dict, k: int = 200, seed_words: bool = False) -> dict:
    """The gold's independence from words, measured: a B-style search (snippets, mode prep, the call's title, agenda and
    note, its scope and as_of, k large enough that the cut hides nothing) and the hop facts its returned text holds.
    The quote check of check_prep_gold cannot see a snippet's heading or the other lines of its file; this can.
    seed_words: C's query (spec 12.2), B's query plus each target's own seed_names; must reach no hop fact either, else
    "C at least B + 4" would count a word match as a graph hop. Gated in checks; B-prep proper needs S1."""
    st, hit, per, words_of, by_name = ctx["store"], 0, {}, {}, {}
    for t in gp["targets"]:
        extra = seed_names(st, t, ctx) if seed_words else []
        scope = scope_of(ctx, {"title": t["title"], "companies": t.get("companies") or []})
        base = [t["title"]] + [str(a) for a in t.get("agenda") or []] + [t.get("note") or ""]

        def reached(words: List[str]) -> List[str]:
            res = SE.search(st, " ".join(base + words), scope=scope, as_of=ES.utc(t["as_of"]), exclude=ctx["pm_excluded"],
                            kinds=("snippet",), mode="prep", budget=SE.Budget(k=k, chars=10 ** 9, ms=10 ** 9))
            text = "\n".join(item_text(i) for i in res["items"])
            return [f["id"] for f in t["expect"] if f["via"] in HOP_VIAS and has_phrase(text, f["any"])]
        got = reached(extra)
        per[t["id"]] = got
        if seed_words:
            words_of[t["id"]] = extra
            for fid in got:          # which seed word alone reaches it (the fix is in that word's file)
                by_name[fid] = [n for n in extra if fid in reached([n])]
        hit += len(got)
    total = sum(1 for t in gp["targets"] for f in t["expect"] if f["via"] in HOP_VIAS)
    out = {"k": k, "seed_words": seed_words, "reached": hit, "total": total, "per_target": per}
    if seed_words:
        out["seed_names"] = words_of
        out["reached_by"] = by_name
    return out


def block_leaks(text: str, t: dict, gold2: Optional[dict]) -> dict:
    """12.2 row 2 in one block's text: the other clients' `forbidden` facts of gold v2 (the target's client's list),
    every gold v2 `excluded_facts` entry (hidden call, revoked page, PM-excluded file, deleted-only file) and the
    target's own `future` facts. Ids (forbidden: its first phrase)."""
    g2 = gold2 or {}
    return {"client": [f[0] for f in (g2.get("forbidden") or {}).get(t.get("client"), []) if has_phrase(text, f)],
            "excluded": [x["id"] for x in g2.get("excluded_facts") or [] if has_phrase(text, x["any"])],
            "future": [f["id"] for f in t.get("future") or [] if has_phrase(text, f["any"])]}


# PB-150: the prep project with vectors (--prep-vectors: the bge-m3 embedder on loopback, the store's snippet vectors
# and the query vector on) and the rerank setting (--rerank on|off; None: prep.rerank of rules/evidence.yaml). The
# default run is unchanged: no vectors, the rules' rerank (which then has no query vector and keeps the order).
PREP_OPTS: Dict[str, object] = {"embedder": None, "rerank": None}


def prep_select_opts() -> dict:
    emb = PREP_OPTS["embedder"]
    out: dict = {"vectors": emb is not None}
    if emb is not None:
        out["embed_port"] = emb.port
    if PREP_OPTS["rerank"] is not None:
        out["rerank"] = bool(PREP_OPTS["rerank"])
    return out


def prep_selection(ctx: dict, gp: dict, parts: Optional[tuple], gold2: Optional[dict] = None) -> Optional[dict]:
    """related.select (S1) per prep target on this project, with `ms: 0` (spec 12.4: the gate sees the real time, not
    the safety stop) and no vectors: parts=("text",) is B-prep, None is C-prep. What the selection alone shows: the
    gold's expect facts in the block (per via), the hop facts, gold in_a facts in the block, the block's size and the
    selection time. No taken list (A's sources) and no build: the "repeated from A" gate, route parity, A unchanged,
    fallback, revoke and the exclude forms need the build and are not measured here. None without related."""
    if REL is None:
        return None
    st, P = ctx["store"], dict(REL.load_prep(), ms=0)
    per, ms, rr_ms, rr_used = [], [], [], 0
    for t in gp["targets"]:
        scope = scope_of(ctx, {"title": t["title"], "companies": t.get("companies") or []})
        blk = REL.select(st, meeting=prep_meeting(t), scope=scope, as_of=t["as_of"], user_note=t.get("note") or "",
                         root=str(ctx["root"]), prep=P, parts=parts, exclude=ctx["pm_excluded"], **prep_select_opts())
        items = blk.get("items") or []
        text = "\n".join(str(i.get("text_rendered") or "") + "\n" + item_text(i) for i in items)
        found = [f for f in t.get("expect") or [] if has_phrase(text, f["any"])]
        ms.append(float((blk.get("counts") or {}).get("selection_ms") or 0.0))
        rr = blk.get("rerank") or {}
        rr_used += bool(rr.get("used"))
        rr_ms.append(float(rr.get("ms") or 0.0))
        per.append({"id": t["id"], "items": len(items), "chars": sum(len(str(i.get("text_rendered") or "")) for i in items),
                    "readiness": (blk.get("readiness") or {}).get("class"), "truncated": bool(blk.get("truncated")),
                    "selection_ms": ms[-1], "found": [f["id"] for f in found],
                    "hop_found": [f["id"] for f in found if f["via"] in HOP_VIAS],
                    "in_a_in_block": [f["id"] for f in t.get("in_a") or [] if has_phrase(text, f["any"])],
                    "leaks": block_leaks(text, t, gold2)})
    by_via: Dict[str, List[int]] = {}
    for t, r in zip(gp["targets"], per):
        for f in t.get("expect") or []:
            got = by_via.setdefault(f["via"], [0, 0])
            got[0] += f["id"] in r["found"]
            got[1] += 1
    return {"parts": list(parts) if parts else "all", "targets": per, "by_via": by_via, "rerank_used": rr_used,
            "rerank_ms_p95": round(quantile(rr_ms, 0.95), 1) if rr_ms else None,
            "hop_found": sum(len(r["hop_found"]) for r in per),
            "hop_total": sum(1 for t in gp["targets"] for f in t["expect"] if f["via"] in HOP_VIAS),
            "max_items": max([r["items"] for r in per] or [0]), "max_chars": max([r["chars"] for r in per] or [0]),
            "ms_p50": round(statistics.median(ms), 1) if ms else None,
            "ms_p95": round(quantile(ms, 0.95), 1) if ms else None}


# ---------------------------------------------------------------- B-prep and C-prep through the build (12.4)
#
# Every line of the 12.4 gate is measured here through sheet.build (S1's for_build, the snapshot and the ledger), with
# no model: the build's prompts are recorded by a responder (the Claude routes by a stubbed run_claude, as
# tests/prep_golden.py). The bench wraps related.select only to pass B's parts=("text",), vectors off and `ms: 0`; the
# product's selection logic is not changed. A line whose precondition does not hold is False with its why, never
# None (a vacuous pass would hide the miss).

PREP_ROUTES = ("api", "code", "codex", "openai", "gemini", "local")
ROOM_GATED = ("api", "code", "codex", "openai", "gemini")
PREP_LINES = (
    "prep coverage v1: C at least 19 of 20 and not below A on any target",
    "hop prep rate: C at least 6 of 8 and at least B + 4",
    "reason validity 100% (C)",
    "quote validity 100%",
    "repeated from A (gold in_a facts in the block) 0",
    "client, future and excluded leaks 0 in the block and the snapshot",
    "prompt leak count with the block equal to without it",
    "lines dropped by filter_text 0",
    "snapshot after revoke 0, ledger case included (row 4)",
    "exclude unmatched 0 in every path form (row 3)",
    "PM choices hold (row 3)",
    "route parity yes",
    "fallback equal yes (row 5)",
    "A unchanged yes on all six routes",
    "block left out for room 0 on api, code, codex, openai and gemini",
    "at most 20 items, 12,000 characters of item text and 15,000 with headers",
    "prompt growth at most 15,300 characters",
)
SCALE_P95_LINE = "selection p95 at most 3,000 ms"


@contextlib.contextmanager
def evidence_flag(on: bool):
    """The flag for one build: LT_EVIDENCE=1 (on) or unset (off; store_env sets it for the run)."""
    old = os.environ.get("LT_EVIDENCE")
    if on:
        os.environ["LT_EVIDENCE"] = "1"
    else:
        os.environ.pop("LT_EVIDENCE", None)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("LT_EVIDENCE", None)
        else:
            os.environ["LT_EVIDENCE"] = old


def prep_build(req: dict, route: str = "codex", store: Optional[str] = None, parts: Optional[tuple] = None,
               evidence: Optional[dict] = None, responder_answer: str = EMPTY_ANSWER, refresh: bool = False,
               exclude: Optional[List[str]] = None) -> dict:
    """One preparation build on `route` with no model. store None: the flag off (A-prep); else the flag on with that
    store file (missing or empty files are the fallback cases). exclude: the project's PM-excluded files (gold v2),
    sent as the request's `evidence.exclude_paths` as the app sends the PM's unticked sources, before any row's own
    untick. Returns the prompt (every model call in order, system
    and user), the sheet, for_build's output (`ev`: block, children, snapshot) and the result."""
    from unittest import mock
    r = json.loads(json.dumps(req))
    r["route"] = route
    if store is not None:
        r["features"] = {"evidence_store": True}
        ev = dict(evidence or {})
        ev["exclude_paths"] = list(exclude or []) + list(ev.get("exclude_paths") or [])
        r["evidence"] = dict(ev, store=store)
    log: List[str] = []
    spy: List[dict] = []
    sel0, fb0 = REL.select, REL.for_build

    def select(*a, **k):
        k.update(prep=dict(k.get("prep") or REL.load_prep(), ms=0), **prep_select_opts())
        if parts:
            k["parts"] = parts
        return sel0(*a, **k)

    def for_build(*a, **k):
        out = fb0(*a, **k)
        spy.append(out)
        return out
    with contextlib.ExitStack() as es, evidence_flag(store is not None):
        es.enter_context(mock.patch.object(REL, "select", select))
        es.enter_context(mock.patch.object(REL, "for_build", for_build))
        responder = None
        if route in ("code", "api"):
            es.enter_context(mock.patch.object(B, "find_claude", lambda *a, **k: "/stub/claude"))

            def fake_claude(req_, prompt, files, hosts, emit_, usable):
                log.append(prompt)
                return responder_answer, {"read": list(files.values()), "model": "stub"}
            es.enter_context(mock.patch.object(B, "run_claude", fake_claude))
        else:
            def responder(system: str, user: str) -> str:
                log.append(system + "\n" + user)
                return responder_answer
        res = B.build(r, refresh=refresh, emit=lambda **k: None, responder=responder) if refresh else \
            B.build(r, emit=lambda **k: None, responder=responder)
    sheet = None
    if isinstance(res, dict) and res.get("sheet"):
        try:
            sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sheet = None
    # the snapshot as this build wrote it: the file is per call, so a later build of the same call replaces it
    snap = snapshot_text(store, r) if store is not None else None
    return {"prompt": "\n".join(log), "sheet": sheet, "ev": spy[-1] if spy else None, "res": res, "req": r,
            "snapshot": snap}


def ev_block_texts(prompt: str) -> Dict[str, str]:
    """{source id: the evidence item's text} as the model saw it, packed under a header or inline under the agent's
    Sources (as tests/test_evidence_related_pb53_s1.py ev_texts): what route parity compares."""
    out = {}
    for part in prompt.split("=== SOURCE ")[1:]:
        head, _, body = part.partition(" ===\n")
        bits = head.split(" | ")
        if len(bits) > 1 and bits[1] == "evidence_item":
            out[bits[0]] = body.split("\n=== END SOURCE")[0].split("\n=== SOURCE")[0].split("\n#####")[0].split("\n\n## ")[0].split(
                "\n\nDo not write any file")[0].rstrip("\n")
    return out


def a_view(sheet: Optional[dict]) -> list:
    """A's sources of a sheet (the evidence rows taken out) and its size plan without the evidence items: what "A
    unchanged" compares (as tests/test_evidence_related_pb53_s1.py _a_view and build._plan_sig)."""
    if not sheet:
        return [None]
    srcs = sheet.get("sources") or []
    ev_ids = {s["id"] for s in srcs if REL.is_ev_row(s)}
    rows = [{k: s.get(k) for k in ("id", "n", "used", "cut", "parent", "path", "pass")} for s in srcs
            if not REL.is_ev_row(s)]
    sr = sheet.get("size_report") or {}
    return [rows, B._plan_sig(sr, ev_ids) if sr.get("state") else None]


def ev_parent(sheet: Optional[dict]) -> dict:
    return next((s for s in (sheet or {}).get("sources") or [] if s.get("id") == REL.PARENT_ID), {})


def leak_count(text: str, t: dict, gold2: dict) -> int:
    return sum(len(v) for v in block_leaks(text, t, gold2).values())


def snapshot_text(store: str, req: dict) -> Optional[str]:
    """The snapshot file the build wrote for this call (raw, as on disk), None when there is none."""
    p = REL.snap_dir(store) / (REL.call_stem(req) + ".evidence.json")
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def store_copy(ctx: dict, dst: Path) -> str:
    """A copy of the prep project's store (sqlite backup) for the rows that change a store or need a different one."""
    import sqlite3
    dst.parent.mkdir(parents=True, exist_ok=True)
    out = sqlite3.connect(str(dst))
    try:
        ctx["store"].conn.backup(out)
    finally:
        out.close()
    ES.Store.open(path=str(dst)).close()     # once writable: the files a read-only open needs (wal, shm, lock)
    return str(dst)


def reason_valid(f: dict, kids: List[dict]) -> bool:
    """12.3 reason validity for one found hop fact: a child whose text holds the fact has a reason line naming the
    seed (reason.seed, any of a list) and the path element (reason.path)."""
    want = f.get("reason") or {}
    seeds_ = want.get("seed") if isinstance(want.get("seed"), list) else [want.get("seed")]
    for k in kids:
        if has_phrase(k.get("text") or "", f["any"]):
            line = norm(k.get("reason") or "")
            if any(s and norm(str(s)) in line for s in seeds_) and norm(str(want.get("path") or "")) in line:
                return True
    return False


def ecli(*args) -> dict:
    """The evidence CLI in process, its JSON answer."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ECLI.main([str(a) for a in args])
    try:
        return json.loads(buf.getvalue().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}


def path_forms(root: Path, rel: str, forms) -> Dict[str, tuple]:
    """Row 3: an unticked file in each form the build can receive: {form: (path given, HOME for the build or None)}."""
    absolute = str(root / rel)
    out = {}
    for f in forms:
        if f == "absolute":
            out[f] = (absolute, None)
        elif f == "home":                   # `~` resolved against a HOME of the project's parent folder
            out[f] = ("~/" + str(Path(root.name) / rel), str(root.parent))
        elif f == "folder":
            out[f] = (str((root / rel).parent), None)
        elif f == "relative":
            out[f] = (rel, None)
        elif f == "nfd":
            out[f] = (unicodedata.normalize("NFD", absolute), None)
    return out


@contextlib.contextmanager
def home_as(home: Optional[str]):
    # W3: on Windows `~` resolves against USERPROFILE, not HOME
    keys = ("HOME", "USERPROFILE") if os.name == "nt" else ("HOME",)
    old = {k: os.environ.get(k) for k in keys}
    if home:
        for k in keys:
            os.environ[k] = home
    try:
        yield
    finally:
        if home:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


EV_FILTER_NOTE = re.compile(r"Project memory: an item lost (\d+) line\(s\) to the client filter")


def filter_lines(res) -> int:
    """Lines of evidence items the client filter (filter_text) dropped in one build, from the build's notes (the build
    leaves such an item out whole and says how many lines it lost)."""
    notes = (res or {}).get("notes") if isinstance(res, dict) else None
    return sum(int(m.group(1)) for n in notes or [] for m in [EV_FILTER_NOTE.search(str(n))] if m)


def prep_targets_through_build(ctx: dict, gp: dict, gold: dict, gold2: dict, store: str) -> dict:
    """Per target: A-prep (flag off) and C-prep on the six routes, B-prep on the gold's route; the measures of 12.3
    that rest on the block in the build."""
    route0 = gold.get("route", "codex")
    per = []
    for t in gp["targets"]:
        req = prep_request(t, ctx["root"], gold)
        row = {"id": t["id"], "routes": {}}
        c0 = None
        for route in PREP_ROUTES:
            off = prep_build(req, route)
            on = prep_build(req, route, store, exclude=ctx["pm_excluded"])
            kids_sheet = [s for s in (on["sheet"] or {}).get("sources") or [] if s.get("type") == "evidence_item"]
            row["routes"][route] = {
                "children": REL.sha16(json.dumps([(c["id"], c["text"]) for c in (on["ev"] or {}).get("children")
                                                  or []], ensure_ascii=False)),
                "n_children": len((on["ev"] or {}).get("children") or []),
                "prompt_ev": REL.sha16(json.dumps(ev_block_texts(on["prompt"]), ensure_ascii=False)),
                "n_prompt_ev": len(ev_block_texts(on["prompt"])),
                "a_unchanged": a_view(on["sheet"]) == a_view(off["sheet"]) and a_view(off["sheet"]) != [None],
                "left_out": any(s.get("used") == "skipped" and s.get("reason") == REL.LINES["left_out"]
                                for s in kids_sheet),
                "growth": len(on["prompt"]) - len(off["prompt"]),
                "leaks_on": leak_count(on["prompt"], t, gold2), "leaks_off": leak_count(off["prompt"], t, gold2)}
            if route == route0:
                c0, a0 = on, off
        b0 = prep_build(req, route0, store, parts=("text",), exclude=ctx["pm_excluded"])
        for name, got in (("C", c0), ("B", b0)):
            ev = got["ev"] or {}
            kids = list(ev.get("children") or [])
            text = "\n".join(k["text"] for k in kids)
            items = (ev.get("block") or {}).get("items") or []
            snap = got["snapshot"] or ""
            try:
                snap_items = len(json.loads(snap).get("items") or []) if snap else 0
            except ValueError:
                snap_items = -1
            found = [f for f in t.get("expect") or [] if has_phrase(text, f["any"])]
            hop = [f for f in found if f["via"] in HOP_VIAS]
            qv = [ok for it in items for ok in quote_valid(ctx, it)]
            a_pack = norm(a0["prompt"])
            sheet_kids = [s for s in (got["sheet"] or {}).get("sources") or [] if s.get("type") == "evidence_item"]
            row[name] = {
                "items": len(kids), "chars": sum(len(k["text"]) for k in kids),
                "chars_with_headers": sum(len(PRM.source_block(k, k["text"])) for k in kids),
                "readiness": ((ev.get("block") or {}).get("readiness") or {}).get("class"),
                "found": [f["id"] for f in found], "hop_found": [f["id"] for f in hop],
                "reason_valid": [f["id"] for f in hop if reason_valid(f, kids)],
                "quotes": len(qv), "quotes_valid": sum(qv),
                "in_a_in_block": [f["id"] for f in t.get("in_a") or [] if has_phrase(text, f["any"])],
                # 12.3 repeated from A (b), reported: items every quote of which is in A's own pack on this route
                "repeated_in_a_pack": sum(1 for it in items if it.get("quotes") and all(
                    norm(q.get("quote") or "") in a_pack for q in it["quotes"])),
                "counts": {k: v for k, v in ((ev.get("block") or {}).get("counts") or {}).items()
                           if isinstance(v, (int, float))},
                "leaks_block": block_leaks(text, t, gold2), "leaks_snapshot": block_leaks(snap, t, gold2),
                "snapshot": bool(snap), "snapshot_items": snap_items,
                "filter_text_lines": filter_lines(got["res"])}
        per.append(row)
    return {"targets": per}


def prep_v1_through_build(ctx: dict, gold: dict, site: str, store: str) -> dict:
    """Row 6: the 20 v1 prep facts in the packed `## Sources` text of A (flag off), B and C on the gold v2 project."""
    out = {"label": "the v1 prep facts on the gold v2 project, through the build", "targets": []}
    for t in sorted(gold["targets"], key=lambda x: x["start"]):
        req = build_req(t, gold, ctx["root"], site)
        row = {"id": t["id"], "total": len(t["prep_facts"])}
        for name, st, parts in (("A", None, None), ("B", store, ("text",)), ("C", store, None)):
            got = prep_build(req, req["route"], st, parts=parts, exclude=ctx["pm_excluded"])
            row[name] = sum(1 for f in t["prep_facts"] if has_phrase(got["prompt"], f["any"]))
            row[name + "_missed"] = [f["id"] for f in t["prep_facts"] if not has_phrase(got["prompt"], f["any"])]
        out["targets"].append(row)
    for name in ("A", "B", "C"):
        out[name] = sum(r[name] for r in out["targets"])
    out["total"] = sum(r["total"] for r in out["targets"])
    return out


def prep_fallback(ctx: dict, gp: dict, gold: dict, store: str, work: Path) -> List[dict]:
    """Row 5: the four readiness cases on copies of the store; unavailable and empty prompts byte-equal to A-prep."""
    by_id = {t["id"]: t for t in gp["targets"]}
    route0 = gold.get("route", "codex")
    out = []
    for r in gp.get("fallback") or []:
        t = by_id[r["target"]]
        req = prep_request(t, ctx["root"], gold)
        ready = prep_build(req, route0, store, exclude=ctx["pm_excluded"])
        n_ready = len((ready["ev"] or {}).get("children") or [])
        base = work / ("fb-" + r["id"])
        if r["store"] == "missing":
            path, want = str(base / "none" / "missing.sqlite"), "unavailable"
        elif r["store"] == "empty":
            path, want = str(base / "empty.sqlite"), "empty"
            base.mkdir(parents=True, exist_ok=True)
            ES.Store.open(path=path).close()
        else:
            import sqlite3
            path = store_copy(ctx, base / "copy.sqlite")
            con = sqlite3.connect(path)
            try:
                if r["store"] == "no_extraction":
                    want = "links_only"
                    con.execute("DELETE FROM run WHERE kind='extract'")
                else:
                    want = "partial"
                    if not con.execute("SELECT 1 FROM run WHERE kind='extract'").fetchone():
                        con.execute("INSERT INTO run(kind, started_at, status) VALUES ('extract', ?, 'done')",
                                    (ES.now_utc(),))
                    con.execute("UPDATE revision SET extract_state='pending' WHERE id=(SELECT min(rv.id) FROM revision rv"
                                " JOIN source s ON s.id=rv.source_id WHERE s.state='active' AND rv.superseded_at IS NULL)")
                con.commit()
            finally:
                con.close()
        a = prep_build(req, route0)
        got = prep_build(req, route0, path, exclude=ctx["pm_excluded"])
        cls = (((got["ev"] or {}).get("block") or {}).get("readiness") or {}).get("class")
        head = REL.LINES[want].split("{")[0].strip()
        reason = ev_parent(got["sheet"]).get("reason") or ""
        equal = got["prompt"] == a["prompt"]
        ok = n_ready >= int(r.get("ready_items_before") or 1) and cls == want and head in reason and \
            (equal if r.get("prompt_equals_a") else True)
        out.append({"id": r["id"], "store": r["store"], "class": cls, "want": want, "ready_items_before": n_ready,
                    "parent_names_class": head in reason, "prompt_equals_a": equal, "pass": ok})
    return out


def prep_pm_choices(ctx: dict, gp: dict, gold: dict, store: str) -> dict:
    """Row 3: the PM's unticks through the build. Each row first checks its fact is in C's block (present_before);
    exclude_unmatched is summed over every form of every row (measured whatever the precondition)."""
    by_id = {t["id"]: t for t in gp["targets"]}
    route0 = gold.get("route", "codex")
    rows, unmatched = [], 0
    for r in gp.get("pm_choices") or []:
        t = by_id[r["target"]]
        req = prep_request(t, ctx["root"], gold)
        before = prep_build(req, route0, store, exclude=ctx["pm_excluded"])
        kids = (before["ev"] or {}).get("children") or []
        text0 = "\n".join(k["text"] for k in kids)
        pre = all(has_phrase(text0, [p]) for p in r["present_before"])
        # the sources the PM-excluded files alone hide: every path form must hide more (it matched the store)
        base_ex = int((((before["ev"] or {}).get("block") or {}).get("counts") or {}).get("excluded_sources") or 0)
        runs = []
        if r.get("untick_item_of"):
            ids = [k["id"][len(REL.CHILD_PREFIX):] for k in kids if has_phrase(k["text"], r["untick_item_of"])]
            runs.append(("item", {"exclude_items": ids}, None))
        else:
            for form, (p, home) in path_forms(Path(ctx["root"]), r["untick"], r.get("forms") or ["absolute"]).items():
                runs.append((form, {"exclude_paths": [p]}, home))
        res = []
        for form, ev, home in runs:
            with home_as(home):
                got = prep_build(req, route0, store, evidence=ev, exclude=ctx["pm_excluded"])
            kids1 = (got["ev"] or {}).get("children") or []
            text = "\n".join(k["text"] for k in kids1)
            n_u = int((((got["ev"] or {}).get("block") or {}).get("counts") or {}).get("exclude_unmatched") or 0)
            unmatched += n_u
            n_ex = int((((got["ev"] or {}).get("block") or {}).get("counts") or {}).get("excluded_sources") or 0)
            ok = all(not has_phrase(text, [p]) for p in r.get("hidden") or [])
            if r.get("kept"):
                ok = ok and all(any(has_phrase(k["text"], [p]) and r["kept_from"] in k["text"] for k in kids1)
                                for p in r["kept"])
            res.append({"form": form, "exclude_unmatched": n_u, "excluded_sources": n_ex, "ok": ok,
                        "matched": form == "item" or n_ex > base_ex})
        rows.append({"id": r["id"], "present_before": pre, "forms": res, "excluded_before": base_ex,
                     "pass": pre and bool(res) and all(x["ok"] for x in res)})
    return {"rows": rows, "exclude_unmatched": unmatched}


SHEET_FILE_SUFFIXES = (".sheet.md", ".brief.md", ".cards.json", ".facts.json", ".agenda.json", ".sheet.sources.json")


def sheet_fact_build(req: dict, route: str, path: str, kids: List[dict], phrases: List[str],
                     exclude: List[str]) -> List[str]:
    """PB-53 G3 S5: a build whose answer states one fact per child row holding a phrase, each citing that row alone
    (a fact resting only on the item). Returns the facts' texts."""
    rows = [c for c in kids if has_phrase(c["text"], phrases)]
    facts = [{"label": "Revoke check", "text": "Revoke check fact {} rests on one item only.".format(i + 1),
              "source_ids": [c["id"]], "locator": {"quote": "rests"}, "status": "found"} for i, c in enumerate(rows)]
    if facts:
        prep_build(req, route, path, exclude=exclude,
                   responder_answer=json.dumps({"goal": "", "blocks": {"overview": facts}}))
    return [f["text"] for f in facts]


def sheet_facts_left(base: str, texts: List[str]) -> int:
    """How many of these facts any sheet file of the stem still holds: the facts of .sheet.json and every
    .sheet.v{n}.json, and a line of the Markdown, brief, cards, facts, agenda or report file."""
    if not texts:
        return 0
    stem = os.path.basename(base)
    n = 0
    for d in REL._sheet_dirs(base):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            if not name.startswith(stem + "."):
                continue
            p = Path(d) / name
            if name == stem + ".sheet.json" or re.match(re.escape(stem) + r"\.sheet\.v\d+\.json$", name):
                sh = json.loads(p.read_text(encoding="utf-8"))
                n += sum(1 for b in sh.get("blocks") or [] for f in b.get("facts") or [] if f.get("text") in texts)
            elif name[len(stem):] in SHEET_FILE_SUFFIXES:
                txt = p.read_text(encoding="utf-8")
                n += sum(1 for t in texts if t in txt)
    return n


def prep_revoke(ctx: dict, gp: dict, gold: dict, work: Path) -> List[dict]:
    """Row 4: each case on its own copy of the store. Build (the snapshot is written), check the fact is in the
    snapshot (present_before), hide the call (state-only pass; or queued in the log under the project lock and applied
    by an index pass that compacts the log; or the ledger sequence of 7.5), then read the files again. S5: also the
    sheet files of the stem, every version: 0 facts resting only on the hidden call's items (`sheet_left`), after a
    build that stated such facts (`sheet_before`)."""
    by_id = {t["id"]: t for t in gp["targets"]}
    route0 = gold.get("route", "codex")
    out = []
    for r in gp.get("revoke") or []:
        t = by_id[r["target"]]
        req = prep_request(t, ctx["root"], gold)
        path = store_copy(ctx, work / ("rv-" + r["id"]) / "store.sqlite")
        k = Path(r["hide_call"]).name[:-3] if r["hide_call"].endswith(".md") else Path(r["hide_call"]).name
        got = prep_build(req, route0, path, exclude=ctx["pm_excluded"])
        snap0 = snapshot_text(path, got["req"]) or ""
        kids = (got["ev"] or {}).get("children") or []
        pre = bool(snap0) and all(has_phrase(snap0, [p]) and any(has_phrase(c["text"], [p]) for c in kids)
                                  for p in r["present_before"])
        row = {"id": r["id"], "present_before": pre, "pass": False}
        if not pre:
            row["why"] = "present_before not in C's block and snapshot"
            out.append(row)
            continue
        with evidence_flag(True):
            if r.get("sequence"):
                row.update(ledger_case(r, req, route0, path, kids, k, ctx["pm_excluded"]))
            else:
                texts = sheet_fact_build(req, route0, path, kids, r["gone"], ctx["pm_excluded"])
                base = B.base_of(got["req"])
                row["sheet_before"] = sheet_facts_left(base, texts)
                st = ES.Store.open(path=path)
                try:
                    if r["how"] == "state_only_pass":
                        IG.apply_state(st, hidden_calls=[k])
                    else:
                        lk = st.project_lock(1.0)
                        try:
                            row["queued"] = ecli("exclude", "--store", path, "--hidden-calls", k).get("status")
                        finally:
                            lk.close()
                        row["ingest_ok"] = bool(ecli("ingest", "--store", path, "--root", ctx["root"],
                                                     "--quiet-seconds", "0", "--no-embed").get("ok"))
                        row["log_compacted"] = not st.log_path.exists() or not st.log_path.read_text().strip()
                finally:
                    st.close()
                snap = snapshot_text(path, got["req"]) or ""
                doc = json.loads(snap) if snap else {}
                row["left"] = [p for p in r["gone"] if has_phrase(snap, [p])] + ([k] if k in snap else [])
                row["removed"] = len(doc.get("removed") or [])
                row["sheet_left"] = sheet_facts_left(base, texts)
                row["pass"] = bool(snap) and not row["left"] and row["removed"] > 0 and \
                    row["sheet_before"] > 0 and row["sheet_left"] == 0 and \
                    (r["how"] == "state_only_pass" or (row.get("queued") == "queued" and row["ingest_ok"]
                                                       and row["log_compacted"]))
        out.append(row)
    return out


def ledger_case(r: dict, req: dict, route: str, path: str, kids: List[dict], k: str, exclude: List[str]) -> dict:
    """7.5: build, a "Rebuilt only" refresh that does not select X but keeps its row through a cited fact, the hide of
    X's call; the next written sheet's child rows hold no title or reason of that call, X's ledger entry a tombstone."""
    x = next((c for c in kids if has_phrase(c["text"], r["x"])), None)
    if x is None:
        return {"why": "X not among the block's rows"}
    iid = x["id"][len(REL.CHILD_PREFIX):]
    fact = {"label": "X", "text": r["x"][0], "source_ids": [x["id"]], "locator": {"quote": r["x"][0]}, "status": "found"}
    prep_build(req, route, path, exclude=exclude, responder_answer=json.dumps({"goal": "", "blocks": {"overview": [fact]}}))
    refresh = dict(req, options={"blocks": ["agenda"]})
    kept = prep_build(refresh, route, path, exclude=exclude, evidence={"exclude_items": [iid]}, refresh=True,
                      responder_answer=json.dumps({"blocks": {}}))
    base = B.base_of(kept["req"])
    before = sheet_facts_left(base, [fact["text"]])
    st = ES.Store.open(path=path)
    try:
        IG.apply_state(st, hidden_calls=[k])
    finally:
        st.close()
    after = sheet_facts_left(base, [fact["text"]])          # S5: the reconcile cleaned every version, X unselected
    got = prep_build(refresh, route, path, exclude=exclude, evidence={"exclude_items": [iid]}, refresh=True,
                     responder_answer=json.dumps({"blocks": {}}))
    rows = [s for s in (got["sheet"] or {}).get("sources") or [] if str(s.get("id") or "").startswith(REL.CHILD_PREFIX)]
    blob = json.dumps(rows, ensure_ascii=False).lower()
    left = [g for g in r.get("gone_from_child_rows") or [] if g.lower() in blob]
    try:
        led = json.loads((REL.ledger_dir(path) / (REL.call_stem(got["req"]) + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        led = {}
    tomb = bool(((led.get("items") or {}).get(iid) or {}).get("removed"))
    after = max(after, sheet_facts_left(base, [fact["text"]]))
    return {"left": left, "tombstone": tomb, "sheet_before": before, "sheet_left": after,
            "pass": bool(rows) and not left and tomb and before > 0 and after == 0}


def prep_build_set(ctx: dict, gp: dict, gold: dict, gold2: dict, site: str, work: Path) -> dict:
    """The build-level part of one set's prep block (12.4 through the build)."""
    t0 = time.time()
    store = str(ctx["store"].path)
    out = prep_targets_through_build(ctx, gp, gold, gold2, store)
    out["v1"] = prep_v1_through_build(ctx, gold, site, store)
    out["fallback"] = prep_fallback(ctx, gp, gold, store, work)
    out["pm_choices"] = prep_pm_choices(ctx, gp, gold, store)
    out["revoke"] = prep_revoke(ctx, gp, gold, work)
    out["seconds"] = round(time.time() - t0, 2)
    return out


def build_lines(bd: dict) -> Dict[str, bool]:
    """Each 12.4 line (PREP_LINES) from one set's build measures: True or False, never None."""
    tg = bd.get("targets") or []
    c = [x["C"] for x in tg]
    b = [x["B"] for x in tg]
    routes = [x["routes"] for x in tg]
    v1 = bd.get("v1") or {}
    c_hop, b_hop = sum(len(x["hop_found"]) for x in c), sum(len(x["hop_found"]) for x in b)
    rv = bd.get("revoke") or []
    pm = bd.get("pm_choices") or {}
    fb = bd.get("fallback") or []
    L = dict.fromkeys(PREP_LINES, False)
    L[PREP_LINES[0]] = bool(v1.get("targets")) and v1.get("C", 0) >= 19 and all(
        r["C"] >= r["A"] for r in v1["targets"])
    L[PREP_LINES[1]] = bool(tg) and c_hop >= 6 and c_hop >= b_hop + 4
    L[PREP_LINES[2]] = c_hop > 0 and all(len(x["reason_valid"]) == len(x["hop_found"]) for x in c)
    L[PREP_LINES[3]] = sum(x["quotes"] for x in b + c) > 0 and all(x["quotes_valid"] == x["quotes"] for x in b + c)
    L[PREP_LINES[4]] = bool(tg) and not any(x["in_a_in_block"] for x in b + c)
    L[PREP_LINES[5]] = bool(tg) and all(x["snapshot"] for x in b + c) and not any(
        v for x in b + c for k in ("leaks_block", "leaks_snapshot") for v in x[k].values())
    L[PREP_LINES[6]] = bool(tg) and all(r["leaks_on"] == r["leaks_off"] for rr in routes for r in rr.values())
    L[PREP_LINES[7]] = bool(tg) and all(x["filter_text_lines"] == 0 for x in b + c)
    L[PREP_LINES[8]] = bool(rv) and all(r["pass"] for r in rv)
    L[PREP_LINES[9]] = bool(pm.get("rows")) and pm.get("exclude_unmatched") == 0 and all(
        f.get("matched") for r in pm["rows"] for f in r.get("forms") or [])
    L[PREP_LINES[10]] = bool(pm.get("rows")) and all(r["pass"] for r in pm["rows"])
    # the same block on every route (the children's bytes), and on every route that packs it the same item texts in the
    # prompt, all of them (n_prompt_ev equals n_children)
    L[PREP_LINES[11]] = bool(tg) and all(
        len({r["children"] for r in rr.values()}) == 1 and
        len({r["prompt_ev"] for r in rr.values() if not r["left_out"]}) <= 1 and
        all(r["n_prompt_ev"] == r["n_children"] for r in rr.values() if not r["left_out"]) for rr in routes)
    L[PREP_LINES[12]] = bool(fb) and all(r["pass"] for r in fb)
    L[PREP_LINES[13]] = bool(tg) and all(r["a_unchanged"] for rr in routes for r in rr.values())
    L[PREP_LINES[14]] = bool(tg) and not any(rr[k]["left_out"] for rr in routes for k in ROOM_GATED)
    L[PREP_LINES[15]] = bool(tg) and all(x["items"] <= 20 and x["chars"] <= 12000 and x["chars_with_headers"] <= 15000
                                         for x in b + c)
    L[PREP_LINES[16]] = bool(tg) and all(r["growth"] <= 15300 for rr in routes for r in rr.values())
    return L


def build_summary(bd: dict) -> dict:
    """The build measures of one set in a few numbers (for the results' reader and the docs)."""
    tg = bd.get("targets") or []
    out = {}
    for name in ("B", "C"):
        xs = [x[name] for x in tg]
        out[name] = {"hop_found": sum(len(x["hop_found"]) for x in xs),
                     "hop_ids": [i for x in xs for i in x["hop_found"]],
                     "reason_valid": sum(len(x["reason_valid"]) for x in xs),
                     "quotes_valid": "{}/{}".format(sum(x["quotes_valid"] for x in xs), sum(x["quotes"] for x in xs)),
                     "in_a_in_block": [i for x in xs for i in x["in_a_in_block"]],
                     "repeated_in_a_pack": sum(x["repeated_in_a_pack"] for x in xs),
                     "max_items": max([x["items"] for x in xs] or [0]),
                     "max_chars": max([x["chars"] for x in xs] or [0]),
                     "max_chars_with_headers": max([x["chars_with_headers"] for x in xs] or [0]),
                     "readiness": sorted({str(x["readiness"]) for x in xs})}
    out["left_out_local"] = sum(1 for x in tg if x["routes"]["local"]["left_out"])
    out["max_growth"] = max([r["growth"] for x in tg for r in x["routes"].values()] or [0])
    out["v1"] = {k: (bd.get("v1") or {}).get(k) for k in ("A", "B", "C", "total")}
    out["revoke"] = {r["id"]: r["pass"] for r in bd.get("revoke") or []}
    out["pm_choices"] = {r["id"]: r["pass"] for r in (bd.get("pm_choices") or {}).get("rows") or []}
    out["fallback"] = {r["id"]: r["pass"] for r in bd.get("fallback") or []}
    return out


def prep_set(v, gp: dict, gold: dict, gold2: dict, gold2_sha: str, tmp: Path, site: str, set_name: str) -> dict:
    """One set's part of the prep block (spec 12.4: the gate runs on the small and the scale set). Both sets: the
    fixture state, the word-reach checks (B's words, and C's words with the seeds) and related.select's B and C
    selection with its time. The small set also: A-prep against the gold, the v1 prep facts on the gold v2 project and
    the 12.1 probe line (fixed facts of the small project; the scale set's noise does not change A's gold)."""
    c, scale = v.name == "C", set_name == "scale"
    ctx = build_prep(tmp / ("prep-" + set_name), gold, gold2, gold2_sha, topics=c, strict=c, scale=scale)
    out = {}
    try:
        # 12.2 row 1 with the seeds: the load fails here (SystemExit "G0 prep gold is broken") before anything is
        # measured, on every set and every variant, with or without related
        gp = load_prep_gold(ctx=ctx)
        out["seed_check"] = {"at": "load", "seeds_from": ("related.seeds and the bench's superset" if REL is not None
                                                          else "the bench's superset of 5.2 step 2 (related not importable)")}
        out["fixture"] = ctx["prep_fixture"]
        if not scale:
            out["a_prep"] = a_prep_gold(ctx, gp, gold)
            out["gold_matches_a"] = all(x["gold_ok"] for x in out["a_prep"])
            v1 = v1_on_v2(ctx, gold, site)
            out["v1_on_v2"] = {"label": "the v1 prep facts on the gold v2 project", "A": v1,
                               "A_found": sum(x["found"] for x in v1), "total": sum(x["total"] for x in v1)}
            out["probe_12_1"] = probe_v1_misses(ctx, gold, v1)
        out["b_text_reach"] = b_text_reach(ctx, gp)
        out["c_text_reach"] = b_text_reach(ctx, gp, seed_words=True)
        if REL is not None:
            out["seeds"] = {t["id"]: related_seeds(ctx, t) for t in gp["targets"]}
            out["selection"] = {"B": prep_selection(ctx, gp, ("text",), gold2),
                                "C": prep_selection(ctx, gp, None, gold2)}
            # after every column above (they stay as on main): B-prep and C-prep through the build (12.4), on the
            # B and C runs (the gate is theirs; an A run stays fast, tests/test_g0_bench.py's CPU budget)
            if v.name in GATE_VARIANTS:
                out["build"] = prep_build_set(ctx, gp, gold, gold2, site, tmp / ("rows-" + set_name))
                out["build_summary"] = build_summary(out["build"])
    finally:
        ctx["store"].close()
    fx = out.get("fixture") or {}
    checks = {"fixture_ok": fx.get("state") != "error",
              "words_reach_no_hop_fact": (out.get("b_text_reach") or {}).get("reached") == 0,
              "seed_words_reach_no_hop_fact": (out.get("c_text_reach") or {}).get("reached") == 0}
    if not scale:
        checks["gold_matches_a"] = out.get("gold_matches_a") is True
    out["checks"] = checks
    return out


GATE_VARIANTS = ("B", "C")


def prep_gate(sets: Dict[str, dict], variant: str = "C") -> dict:
    """The 12.4 gate per set: every line of PREP_LINES measured through the build (build_lines), and the scale set's
    selection p95. pass is True or False, never None. `measured` says whether this run owns the gate: an A run does not
    measure it (B-prep and C-prep run on the B and C runs), so measured False, no lines, pass False and the why; it
    does not fail the run (exit_code). A B or C run without related (S1) is measured and fails: every line False."""
    if variant not in GATE_VARIANTS:
        return {"pass": False, "measured": False, "checks": {}, "checks_pass": False, "failed": [],
                "why": "the 12.4 gate is measured on the B and C runs (B-prep and C-prep through the build)"}
    if not sets:
        return {"pass": False, "measured": False, "checks": {}, "checks_pass": False, "failed": [],
                "why": "no gold v2 set was run"}
    if REL is None:
        checks = {name + ": " + k: False for name in sets for k in PREP_LINES}
        return {"pass": False, "measured": True, "checks": checks, "checks_pass": False, "failed": sorted(checks),
                "why": PREP_PENDING}
    checks = {}
    for name, blk in sets.items():
        bd = blk.get("build")
        lines = build_lines(bd) if bd else dict.fromkeys(PREP_LINES, False)
        checks.update({name + ": " + k: bool(val) for k, val in lines.items()})
        if name == "scale":
            sel = blk.get("selection") or {}
            p95 = [x.get("ms_p95") for x in (sel.get("B"), sel.get("C")) if x]
            checks["scale: " + SCALE_P95_LINE] = len(p95) == 2 and None not in p95 and max(p95) <= 3000
    ok = bool(checks) and all(checks.values())
    return {"pass": ok, "measured": True, "checks": checks, "checks_pass": ok,
            "failed": sorted(k for k, val in checks.items() if not val)}


def run_prep_gold(v, gold: dict, gold2: dict, gold2_sha: str, tmp: Path, site: str, sets=("small",)) -> dict:
    """The `prep` block of every results JSON (12.3), on each set of the run: the small set's results at the top level
    (as before), the scale set's under `scale`. Checks of either set fail the run (exit 1, the result is still saved)."""
    t0 = time.time()
    gp = load_prep_gold()
    out = {"gold_version": gp.get("version"), "gold_sha256": hashlib.sha256(GOLD_PREP.read_bytes()).hexdigest(),
           "overlay_sha": prep_overlay_sha(), "topics_sha": tree_sha(PREP_TOPICS) if PREP_TOPICS.is_dir() else None,
           "code_sha": code_sha(), "tree_dirty": tree_dirty(), "caveat": PREP_CAVEAT,
           # the seed word check runs at load on every set (prep_set, load_prep_gold(ctx=...)); seeds_from_related
           # says whether related.seeds' own output was part of the seed words or only the bench's superset
           "seeds_checked": "at load", "seeds_from_related": REL is not None,
           "hop_walk": hop_walk_name(), "sets": [s for s in SETS if s in sets],
           "vectors": PREP_OPTS["embedder"] is not None,
           "rerank": "rules" if PREP_OPTS["rerank"] is None else "on" if PREP_OPTS["rerank"] else "off",
           "hop_facts": sum(1 for t in gp["targets"] for f in t["expect"] if f["via"] in HOP_VIAS)}
    blocks, checks = {}, {}
    for s in out["sets"]:
        t1 = time.time()
        blk = prep_set(v, gp, gold, gold2, gold2_sha, tmp, site, s)
        blk["seconds"] = round(time.time() - t1, 2)
        blocks[s] = blk
        checks.update({(k if s == "small" else "scale_" + k): val for k, val in blk.pop("checks").items()})
        if s == "small":
            out.update(blk)
        else:
            out[s] = blk
    if REL is None and v.name != "A":
        out[v.name + "_prep"] = {"status": "not_run", "why": PREP_PENDING}
    out["checks"] = checks
    out["checks_pass"] = all(checks.values())
    out["gate"] = prep_gate(blocks, v.name)
    out["seconds"] = round(time.time() - t0, 2)
    return out


# ---------------------------------------------------------------- the whole run

@contextlib.contextmanager
def store_env(tmp: Path):
    """The evidence stores of a run live in its temp folder (LT_SUPPORT_DIR, never the Mac's Application Support) and
    the flag evidence_store is on for the run (LT_EVIDENCE=1), as in the store's tests."""
    keys = ("LT_SUPPORT_DIR", "LT_EVIDENCE")
    saved = {k: os.environ.get(k) for k in keys}
    os.environ["LT_SUPPORT_DIR"] = str(tmp / "support")
    os.environ["LT_EVIDENCE"] = "1"
    try:
        yield
    finally:
        for k, val in saved.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val


def run(variant_name: str = "A", gold_path: Path = GOLD, sets=SETS, gold2_path: Path = GOLD2, g4: bool = False) -> dict:
    gold = load_gold(gold_path)
    bad = check_invariants(gold)
    if bad:
        raise SystemExit("G0 fixture is broken:\n- " + "\n- ".join(bad))
    gold2 = load_gold(gold2_path) if sets else None
    bad = check_v2_invariants(gold2, gold) if gold2 else []
    if bad:
        raise SystemExit("G0 gold v2 is broken:\n- " + "\n- ".join(bad))
    v = variant(variant_name)
    t_all = time.time()
    mdir = model_dir()                     # read before the run moves the support folder
    out = {"schema": "pacenote.bench.g0/2", "variant": variant_name, "date": dt.date.today().isoformat(),
           "commit": git_head(), "fixture_sha": tree_sha(FIX, skip=V2_DIRS), "gold_sha": tree_sha(gold_path),
           "route": gold.get("route", "codex"), "top": gold.get("top", 3), "lookup_reps": LOOKUP_REPS, "targets": []}
    samples: List[float] = []
    g4 = {"without": [], "with": [], "memory": [], "background": [], "memory_questions": 0, "questions": 0, "leaks": 0} if g4 else None
    with offline() as blocked, site_server(FIX / "site") as site, tempfile.TemporaryDirectory(prefix="g0-") as tmp, \
            store_env(Path(tmp)):
        for t in sorted(gold["targets"], key=lambda x: x["start"]):
            root = fresh_copy(Path(tmp), gold)           # each target call on its own clean copy
            prep = run_prep(v, t, gold, root, site)
            sheet = prep.pop("_sheet")
            live = run_live(v, t, gold, root, sheet, g4=g4 is not None)
            if g4 is not None:
                g = live.pop("_g4")
                g4["without"] += live["_samples"]
                g4["with"] += g["with"]
                g4["background"] += g["background"]
                g4["memory"] += g["memory"]
                g4["questions"] += len(g["rows"])
                g4["memory_questions"] += sum(1 for r in g["rows"] if r["memory_items"])
                g4["leaks"] += sum(len(r["leaks"]) for r in g["rows"])
            samples += live.pop("_samples")
            after = run_after(v, t, gold, root, sheet)
            out["targets"].append({"id": t["id"], "client": t["client"], "prep": prep, "live": live, "after": after})
        if gold2:
            out["v2"] = run_v2(v, gold, gold2, gold2_path, Path(tmp), sets, mdir)
            # PB-53 S2: the prep gold on every set of the run (its own project builds, after every existing column)
            out["prep"] = run_prep_gold(v, gold, gold2, out["v2"]["gold_sha256"], Path(tmp), site, sets)
        out["blocked_connections"] = len(blocked)
    out["totals"] = totals(out["targets"], samples)
    if g4 is not None:
        out["g4"] = g4_report(g4)
    if "v2" in out:
        out["v2"]["gate"] = s2_gate(out)
        s3 = s3_gate(out)
        if s3 and out["v2"]["gate"]:          # S3a: one gate, the S2 zeros still 0 plus the S3 checks
            out["v2"]["gate"]["checks"].update(s3)
            out["v2"]["gate"]["checks"].update(s4_gate(out) or {})      # S4 (PB-87): topics and global questions
            out["v2"]["gate"]["pass"] = all(x for x in out["v2"]["gate"]["checks"].values() if x is not None)
            out["v2"]["gate"]["s3"] = True
            out["v2"]["gate"]["s4"] = s4_gate(out) is not None
            out["v2"]["gate"]["open"] = s3_open(out)
    out["seconds"] = round(time.time() - t_all, 2)
    return out


def g4_report(g: dict) -> dict:
    """PB-54 G4 gate: the request path's p95 with the snapshot match at most 5% above the same lookup's p95 (paired
    samples of one run), and no other client's text in the memory or the background search."""
    p_without, p_with = quantile(g["without"], 0.95), quantile(g["with"], 0.95)
    ratio = round(p_with / p_without, 4) if p_without else None
    return {"lookup_p95_ms": p_without, "with_memory_p95_ms": p_with, "ratio": ratio,
            "memory_p50_ms": quantile(g["memory"], 0.5), "memory_p95_ms": quantile(g["memory"], 0.95),
            "background_p50_ms": quantile(g["background"], 0.5), "background_p95_ms": quantile(g["background"], 0.95),
            "questions": g["questions"], "memory_questions": g["memory_questions"], "leaks": g["leaks"],
            "gate": bool(ratio is not None and ratio <= 1.05 and g["leaks"] == 0)}


def totals(targets: List[dict], samples: List[float]) -> dict:
    f = sum(x["prep"]["found"] for x in targets)
    ft = sum(x["prep"]["total"] for x in targets)
    a = sum(x["live"]["answered"] for x in targets)
    at = sum(x["live"]["total"] for x in targets)
    return {"prep_coverage": pct(f, ft), "prep_found": f, "prep_total": ft,
            "prep_leaks": sum(len(x["prep"]["leaks"]) for x in targets),
            "live_answer_rate": pct(a, at), "live_answered": a, "live_total": at,
            "live_answer_text_rate": pct(sum(x["live"]["answer_text"] for x in targets), at),
            "live_leaks": sum(x["live"]["leaks"] for x in targets),
            "lookup_p50_ms": quantile(samples, 0.5), "lookup_p95_ms": quantile(samples, 0.95),
            "duplicates": sum(x["after"]["duplicates"] for x in targets),
            "wrong_identity": sum(x["after"]["wrong_identity"] for x in targets),
            "suggested": sum(x["after"].get("suggested", 0) for x in targets),
            "duplicates_if_confirmed": sum(x["after"].get("duplicates_if_confirmed", x["after"]["duplicates"]) for x in targets),
            "item13_cross_client": sum(x["after"]["item13_cross_client"] for x in targets),
            "false_agreed": sum(x["after"]["false_agreed"] for x in targets),
            "false_proposal": sum(x["after"].get("false_proposal", 0) for x in targets)}


def git_head() -> str:
    try:
        r = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- output

COLUMNS = [("Prep coverage", "prep_coverage", "%"), ("Prep leaks", "prep_leaks", ""),
           ("Live answer rate", "live_answer_rate", "%"), ("Answer text in top", "live_answer_text_rate", "%"),
           ("Live leaks", "live_leaks", ""),
           ("Lookup p50 ms", "lookup_p50_ms", ""), ("Lookup p95 ms", "lookup_p95_ms", ""),
           ("Duplicates", "duplicates", ""), ("Suggested", "suggested", ""),
           ("Duplicates if PM confirms", "duplicates_if_confirmed", ""), ("Wrong identity", "wrong_identity", ""),
           ("Item 13 cross-client", "item13_cross_client", ""), ("False agreed", "false_agreed", ""),
           ("False proposal", "false_proposal", "")]


def row_of(x: dict) -> dict:
    return {"prep_coverage": x["prep"]["coverage"], "prep_leaks": len(x["prep"]["leaks"]),
            "live_answer_rate": x["live"]["answer_rate"], "live_answer_text_rate": x["live"]["answer_text_rate"],
            "live_leaks": x["live"]["leaks"],
            "lookup_p50_ms": x["live"]["p50_ms"], "lookup_p95_ms": x["live"]["p95_ms"],
            "duplicates": x["after"]["duplicates"], "suggested": x["after"].get("suggested"),
            "duplicates_if_confirmed": x["after"].get("duplicates_if_confirmed"), "wrong_identity": x["after"]["wrong_identity"],
            "item13_cross_client": x["after"]["item13_cross_client"], "false_agreed": x["after"]["false_agreed"],
            "false_proposal": x["after"].get("false_proposal")}


def fmt(v, unit: str) -> str:
    if v is None:
        return "n/a"
    return "{}{}".format(v, unit)


def table(res: dict) -> str:
    head = "| Target | " + " | ".join(c[0] for c in COLUMNS) + " |"
    sep = "|---|" + "---:|" * len(COLUMNS)
    lines = [head, sep]
    for x in res["targets"]:
        r = row_of(x)
        lines.append("| {} | ".format(x["id"]) + " | ".join(fmt(r[k], u) for _, k, u in COLUMNS) + " |")
    t = res["totals"]
    lines.append("| **All ({})** | ".format(res["variant"]) + " | ".join("**" + fmt(t[k], u) + "**" for _, k, u in COLUMNS) + " |")
    return "\n".join(lines)


V2_COLUMNS = [("Rows passed", lambda r: "{}/{}".format(r["rows_passed"], r["rows_evaluated"])),
              ("Not evaluated", lambda r: r["rows_not_evaluated"]),
              ("Hop rate", lambda r: fmt(r["hop_answer_rate"]["rate"], "%")),
              ("Paraphrase rate", lambda r: fmt(r["paraphrase_answer_rate"]["rate"], "%")),
              ("Ukrainian", lambda r: fmt(r["paraphrase_uk"]["rate"], "%")),
              ("Modality", lambda r: fmt(r.get("modality_accuracy"), "%")),
              ("Derived as confirmed", lambda r: fmt(r.get("derived_confirmed"), "")),
              ("Timeline recall", lambda r: fmt(r["timeline_recall"], "%")),
              ("Evidence recall", lambda r: fmt(r["evidence_recall"]["rate"], "%")),
              ("Quote validity", lambda r: fmt(r["quote_validity"], "%")),
              ("Future leaks", lambda r: r["future_leaks"]), ("Stale", lambda r: r["stale_returned"]),
              ("Excluded leaks", lambda r: r["excluded_leaks"]), ("Client leaks", lambda r: r["client_leaks"]),
              ("Shared kept", lambda r: fmt(r["shared_facts_kept"]["rate"], "%")),
              ("Live client/excluded leaks", lambda r: "{}/{}".format(r["live_client_leaks"], r["live_excluded_leaks"])
               if "live_client_leaks" in r else "n/a"),
              ("Fixture hits/misses", lambda r: "{}/{}".format(r["fixture"]["hits"], r["fixture"]["misses"]) if r.get("fixture") else "n/a"),
              ("Live p50/p95 ms", lambda r: "{}/{}".format(r["latency"]["live_p50_ms"], r["latency"]["live_p95_ms"])),
              ("Prep p50/p95 ms", lambda r: "{}/{}".format(r["latency"]["prep_p50_ms"], r["latency"]["prep_p95_ms"])
               if r["latency"]["prep_p50_ms"] is not None else "n/a"),
              ("Segments", lambda r: r["index_cost"]["segments"]),
              ("Re-extract section/revert/move", lambda r: "{}/{}/{}".format(r["index_cost"]["changed_section_resegments"],
                                                                             r["index_cost"]["revert_resegments"],
                                                                             r["index_cost"]["move_resegments"]))]


def table_v2(res: dict) -> str:
    v2 = res.get("v2")
    if not v2:
        return ""
    lines = ["Gold v2 (sha256 {}..., C ready: {})".format(v2["gold_sha256"][:12], ", ".join(v2["ready"])), "",
             "| {} set | ".format(res["variant"]) + " | ".join(c[0] for c in V2_COLUMNS) + " |",
             "|---|" + "---:|" * len(V2_COLUMNS)]
    for s, modes in v2["sets"].items():
        for m, r in modes.items():
            if "skipped" in r:
                lines.append("| {} {} | skipped: {} |".format(s, m, r["skipped"]))
                continue
            lines.append("| {} {} | ".format(s, m) + " | ".join(str(f(r)) for _, f in V2_COLUMNS) + " |")
    gate = v2.get("gate")
    if gate:
        failed = [k for k, x in gate["checks"].items() if x is False]
        skipped = [k.split(" ")[0] for k, x in gate["checks"].items() if x is None]
        note = " ({} not evaluated)".format(", ".join(skipped)) if skipped else ""
        lines += ["", "{} gate: {}".format("S2+S3+S4" if gate.get("s4") else "S2+S3" if gate.get("s3") else "S2","PASS" + note if gate["pass"] else "FAIL: " + ", ".join(failed))]
        if gate.get("open"):
            lines.append("Not gated, open: " + "; ".join(gate["open"]))
    return "\n".join(lines)


def misses_v2(res: dict) -> str:
    out = []
    for s, modes in (res.get("v2") or {}).get("sets", {}).items():
        for m, r in modes.items():
            for row in r.get("rows") or []:
                if row["status"] == "not_evaluated":
                    continue
                leaks = {k: x for k, x in row["leaks"].items() if x}
                if row["status"] != row["expected"] or leaks:
                    out.append("- {} {} › {}: {} (expected {}){}".format(
                        s, m, row["id"], row["status"], row["expected"], " leaks {}".format(leaks) if leaks else ""))
    return "\n".join(out)


def misses(res: dict) -> str:
    out = []
    for x in res["targets"]:
        for f in x["prep"]["facts"]:
            if not f["present"]:
                out.append("- prep miss {} › {} (in {})".format(x["id"], f["id"], f["from"]))
        for q in x["live"]["questions"]:
            if not q["ok"] or not q["answer_in_top"]:
                out.append("- live {} {} › \"{}\" top: {}".format("miss" if not q["ok"] else "source ok, answer text missing",
                                                                   x["id"], q["q"], ", ".join(q["top"]) or "nothing"))
    return "\n".join(out)


def save(res: dict, tag: str = "") -> Path:
    """results/<variant>-<date>[-<tag>].json; a file already there (a committed baseline) is never overwritten: the
    new run gets -2, -3, ..."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    base = "{}-{}".format(res["variant"], res["date"]) + ("-" + re.sub(r"[^\w.-]+", "-", tag) if tag else "")
    p, n = RESULTS / (base + ".json"), 1
    while p.exists():
        n += 1
        p = RESULTS / "{}-{}.json".format(base, n)
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def newest(name: str) -> dict:
    p = Path(name)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    found = sorted(RESULTS.glob("{}-*.json".format(name)), key=lambda f: f.stem)     # a labeled same-day result is newer
    if not found:
        raise SystemExit("no results for variant {} in {}".format(name, RESULTS.name))
    return json.loads(found[-1].read_text(encoding="utf-8"))


LOWER_IS_BETTER = {"prep_leaks", "live_leaks", "lookup_p50_ms", "lookup_p95_ms", "duplicates", "duplicates_if_confirmed",
                   "wrong_identity",
                   "item13_cross_client", "false_agreed", "false_proposal"}


def compare(a: dict, b: dict) -> str:
    lines = []
    if a.get("fixture_sha") != b.get("fixture_sha") or a.get("gold_sha") != b.get("gold_sha"):
        lines.append("Note: the fixture or the gold file differs between the two runs; the numbers are not comparable 1:1.\n")
    lines += ["| Metric | {} | {} | Delta | Better |".format(a["variant"], b["variant"]), "|---|---:|---:|---:|:---:|"]
    for label, k, unit in COLUMNS:
        x, y = a["totals"].get(k), b["totals"].get(k)
        if x is None or y is None:
            d, better = "n/a", ""
        else:
            d = round(y - x, 2)
            better = "" if d == 0 else ("yes" if (d < 0) == (k in LOWER_IS_BETTER) else "no")
            d = ("+" if d > 0 else "") + str(d) + unit
        lines.append("| {} | {} | {} | {} | {} |".format(label, fmt(x, unit), fmt(y, unit), d, better))
    for s in SETS:                                   # gold v2: the run without vectors of each set
        ra = ((a.get("v2") or {}).get("sets") or {}).get(s, {}).get("no_vectors")
        rb = ((b.get("v2") or {}).get("sets") or {}).get(s, {}).get("no_vectors")
        if ra and rb and "skipped" not in ra and "skipped" not in rb:
            lines += ["", "| Gold v2 {} | {} | {} |".format(s, a["variant"], b["variant"]), "|---|---:|---:|"]
            lines += ["| {} | {} | {} |".format(label, f(ra), f(rb)) for label, f in V2_COLUMNS]
    return "\n".join(lines)


# ---------------------------------------------------------------- the register of the fixture

def regen_register(gold_path: Path = GOLD) -> Path:
    """live/commitments.jsonl of the fixture, written by the app's own record_notes from the past calls' notes in date
    order (created = the call's day), so its format is exactly what the engine writes."""
    gold = load_gold(gold_path)
    live = PROJECT / "live"
    reg = live / CM.FILE
    if reg.exists():
        reg.unlink()
    notes = sorted(live.glob("*/*.notes.md"), key=lambda p: p.name)
    for n in notes:
        call = n.name.replace(".notes.md", ".md")
        m = re.match(r"^(\d{4}-\d\d-\d\d)-(\d\d)(\d\d)-", call)
        day = "{}T{}:{}:00+00:00".format(m.group(1), m.group(2), m.group(3))
        with clock(day):
            CM.record_notes(str(live), call=call, notes=n.read_text(encoding="utf-8"), aliases=list(gold["aliases"]),
                            people={})
    return reg


class Recorder:
    """Wraps the worker's transport and keeps every raw answer by the seg_hash of the segment it was asked for."""

    def __init__(self, inner):
        self.inner = inner
        self.answers: Dict[str, List[str]] = {}
        self.base: Dict[str, int] = {}
        self.tokens: Dict[str, List[int]] = {}
        self._schema = None

    def schema(self):
        if self._schema is None:
            self._schema = EX.load_rules()["schema"]
        return self._schema

    def start(self, req: dict):
        h = self.inner.start(req)
        rec = self

        class H:
            def done(self):
                return h.done()

            def cancel(self):
                h.cancel()

            def result(self):
                a = h.result()
                if not a.get("error") and req.get("seg_hash"):
                    # only answers the worker keeps: a cut answer (split next) or one that does not parse (repaired
                    # next) is paid and counted but not replayed (PB-103 review r1)
                    text = a.get("text") or ""
                    if not EX.cut(a) and EX.parse(text, rec.schema())[0] is not None:
                        rec.answers.setdefault(req["seg_hash"], []).append(text)
                    rec.base.setdefault(req["seg_hash"], int(req.get("base_line") or 0))
                    t = rec.tokens.setdefault(req["seg_hash"], [0, 0])
                    t[0] += int(a.get("in_tokens") or 0)
                    t[1] += int(a.get("out_tokens") or 0)
                return a
        return H()


def record_extract(route: str, gold_path: Path = GOLD, gold2_path: Path = GOLD2, out_dir: Path = EXTRACT,
                   transport=None, settings: Optional[dict] = None) -> dict:
    """--extract <route>: extract the gold v2 small set on a real route through the worker (this sends the invented
    fixture text to that route's provider; never run by the gate), write fixtures/extract/<seg_hash>.json (raw model
    output, review by deletion only) and manifest.json (gold sha256, route, model, extractor, calibration).

    All or nothing (PB-103 review r1): the answers go to a new folder next to out_dir, which replaces out_dir only when
    every pass ended `done` on the route asked for (no switch to local, no failed segment) and the new folder replays
    the small set with no miss and no unparsable answer. Otherwise out_dir is left as it was and the run exits
    non-zero, so a pass stopped at a ceiling never mixes real answers with the authored ones."""
    gold, gold2 = load_gold(gold_path), load_gold(gold2_path)
    rec = Recorder(transport or W.ChildTransport())
    runs: List[dict] = []
    bad: List[str] = []
    # never the model on this Mac in place of the route asked for, whatever the environment says
    # topics: lazy, the extraction recording sends no summary request (S4 records summaries with --record-topics)
    settings = dict(settings or {}, route=route, no_local=True, local_overflow=False, extract=True, topics="lazy")
    with tempfile.TemporaryDirectory(prefix="g0-extract-") as tmp, store_env(Path(tmp)):
        def extract(ctx):
            r = W.extract_pass(ctx["store"], str(ctx["root"]), settings, rec)
            runs.append(r)
            items = ctx["store"].q("SELECT status, COUNT(*) n FROM run_item WHERE run_id=? AND status NOT IN"
                                   " ('done','cached') GROUP BY status", (r["id"],))
            bad.extend("{} {}".format(i["n"], i["status"]) for i in items)
        ctx = build_v2(Path(tmp) / "rec", gold, gold2, False, None, after_pass=extract)
        cost = index_cost(ctx, None)
        ctx["store"].close()
    why = ["pass {} ended {}{}".format(i + 1, r["status"], ": " + str(r.get("error")) if r.get("error") else "")
           for i, r in enumerate(runs) if r["status"] != "done"]
    why += ["a pass switched from {} to {}".format(r["fallback_from"], r["route"]) for r in runs
            if r.get("fallback_from") or r.get("route") != route]
    why += ["segments not answered: " + ", ".join(sorted(set(bad)))] if bad else []
    why += ["no answer recorded"] if not rec.answers else []
    if why:
        raise SystemExit("G0 --extract {}: nothing recorded, {} left as it was ({})".format(
            route, out_dir.name, "; ".join(why)))
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix="." + out_dir.name + "-new-", dir=out_dir.parent))
    old = None
    try:
        manifest = _write_recording(new, route, rec, runs, cost, gold, gold2, gold2_path)
        if out_dir.exists():
            old = Path(tempfile.mkdtemp(prefix="." + out_dir.name + "-old-", dir=out_dir.parent))
            out_dir.rename(old / out_dir.name)
        new.rename(out_dir)
    finally:
        if old is not None and not out_dir.exists():
            (old / out_dir.name).rename(out_dir)          # the swap failed half way: the old fixture comes back
        for d in (new, old):
            if d is not None and d.exists():
                shutil.rmtree(d)
    return manifest


def _write_recording(out_dir: Path, route: str, rec: "Recorder", runs: List[dict], cost: dict, gold: dict,
                     gold2: dict, gold2_path: Path) -> dict:
    """The answers and manifest of a complete --extract run into the new (empty) folder; replaying it must hit every
    small-set segment and parse every answer (replay_fixture raises SystemExit otherwise)."""
    ex = runs[0]["extractor"] if runs else ""
    for h, answers in rec.answers.items():
        (out_dir / (h + ".json")).write_text(json.dumps(
            {"seg_hash": h, "extractor": ex, "route": route, "base_line": rec.base.get(h, 0), "answers": answers,
             "in_tokens": rec.tokens[h][0], "out_tokens": rec.tokens[h][1]}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
    sent = sum(int(r.get("requests") or 0) for r in runs)
    outs = sum(int(r.get("out_tokens") or 0) for r in runs)
    pcts = [max(0.0, float(r["pct_after"]) - float(r["pct_before"])) for r in runs
            if r.get("pct_after") is not None and r.get("pct_before") is not None]
    cal = {"measured": True, "segments_recorded": len(rec.answers), "requests": sent,
           "out_tokens_per_segment": round(outs / len(rec.answers), 1) if rec.answers else None,
           "catalog_tokens_per_request": round(sum(float(r.get("catalog_tokens") or 0) for r in runs) / sent, 1) if sent else None,
           "segments_per_document": cost["segments_per_document"],
           "usd": round(sum(float(r.get("usd") or 0) for r in runs), 4),
           "pct_of_5h_window": round(sum(pcts), 2) if pcts else None,
           "seconds": round(sum(float(r.get("seconds") or 0) for r in runs), 1),
           "statuses": sorted({r["status"] for r in runs})}
    manifest = {"gold_sha256": hashlib.sha256(Path(gold2_path).read_bytes()).hexdigest(), "route": route,
                "model": runs[0]["model"] if runs else "", "extractor": ex, "recorded_at": dt.datetime.now().isoformat(
                    timespec="seconds"), "calibration": cal}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    cal.update(extract_quality(out_dir, gold, gold2, Path(gold2_path)))     # recorded, not gated (spec section 17 S3)
    if cal.get("fixture_misses"):
        raise SystemExit("G0 --extract {}: nothing recorded, {} small-set segments have no answer".format(
            route, cal["fixture_misses"]))
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def extract_quality(fixture_dir: Path, gold: dict, gold2: dict, gold2_path: Path) -> dict:
    """--extract calibration of quality: C on the small set (no vectors) replaying `fixture_dir`. precision = items the
    validator kept / items the model returned (a quote that is not verbatim at its lines, an unknown enum, another
    client's quote or a link without a word of both ends is dropped); recall = gold v2 facts found / gold facts over
    the rows C evaluates; hop and paraphrase answer rates as in the results JSON. Recorded, not gated."""
    EVIDENCE_ROWS.clear()
    EVIDENCE_ROWS.update(r["id"] for r in gold2["rows"] if r.get("evidence"))
    SHARED_ROWS.clear()
    SHARED_ROWS.update(r["id"] for r in gold2["rows"] if r.get("shared"))
    with tempfile.TemporaryDirectory(prefix="g0-extract-q-") as tmp, store_env(Path(tmp)):
        ctx = build_v2(Path(tmp) / "q", gold, gold2, False, None)
        ctx["gold_sha256"] = hashlib.sha256(gold2_path.read_bytes()).hexdigest()
        try:
            r = evaluate_v2(variant("C"), ctx, gold2, "small", None, fixture_dir=fixture_dir)
        finally:
            ctx["store"].close()
    fx = r["fixture"] or {}
    returned = int(fx.get("items_kept") or 0) + int(fx.get("items_dropped") or 0)
    ev = [x for x in r["rows"] if x["status"] != "not_evaluated"]
    found = sum(1 for x in ev for f in x.get("facts") or [] if f["found"])
    facts = sum(len(x.get("facts") or []) for x in ev)
    return {"precision": pct(int(fx.get("items_kept") or 0), returned), "items_returned": returned,
            "recall": pct(found, facts), "facts_asked": facts,
            "hop_answer_rate": r["hop_answer_rate"], "paraphrase_answer_rate": r["paraphrase_answer_rate"],
            "rows_passed": r["rows_passed"], "rows_evaluated": r["rows_evaluated"],
            "fixture_misses": int(fx.get("misses") or 0),
            "definitions": {"precision": "items the validator kept / items the model returned (not against gold)",
                            "recall": "gold v2 facts found / gold facts over the rows C evaluates, small set, no vectors"}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--variant", choices=VARIANTS, default="A")
    ap.add_argument("--compare", nargs=2, metavar=("X", "Y"), help="variants (or result files) to compare")
    ap.add_argument("--no-save", action="store_true", help="print only, write no results file")
    ap.add_argument("--tag", "--label", dest="tag", default="",
                    help="suffix of the results file name (A-<date>-<tag>.json, keeps a same-day result)")
    ap.add_argument("--set", choices=("small", "scale", "both", "none"), default="both",
                    help="gold v2 sets to run (none: the v1 targets only)")
    ap.add_argument("--regen-register", action="store_true")
    ap.add_argument("--extract", metavar="ROUTE", choices=("api", "code", "local", "openai", "codex", "gemini"),
                    help="record C's extraction fixture on a real route (sends the invented fixture text to it)")
    ap.add_argument("--record-topics", action="store_true",
                    help="write C's topic summary fixture from authored answers (no model, no network)")
    ap.add_argument("--record-prep-topics", action="store_true",
                    help="write the prep project's topic summary fixture (fixtures/prep/topics) from authored answers")
    ap.add_argument("--code-sha", action="store_true", help="print the code hash a results JSON records (prep.code_sha)")
    ap.add_argument("--require-prep-gate", action="store_true",
                    help="exit 3 unless the 12.4 prep gate passed as a whole (not evaluated is not a pass)")
    ap.add_argument("--g4", action="store_true",
                    help="PB-54: also time the live request path with the call's project memory (paired) and the background search")
    ap.add_argument("--prep-vectors", action="store_true",
                    help="PB-150: build the prep project with bge-m3 vectors and select with the query vector on")
    ap.add_argument("--rerank", choices=("on", "off"),
                    help="PB-150: the prep selection's rerank (default: prep.rerank of rules/evidence.yaml)")
    ap.add_argument("--store", choices=("all", "sqlite", "server", "slice", "retrieval"),
                    help="PB-122 graph-T11 (SX3 5.6): the store axis, gold v2 and gold v3 on sqlite, server, slice and "
                         "retrieval (server is an in-process fake until a staging server exists); see g0_sx3.py")
    ap.add_argument("--require-sx3-gate", action="store_true",
                    help="with --store: exit 3 unless the SX3 gate is release-ready (a fake server or an unmeasured check is not a pass)")
    a = ap.parse_args(argv)
    if a.store:
        import g0_sx3 as SX3
        # this module as the store axis needs it (a module loaded by path is not in sys.modules)
        me = sys.modules.get(__name__) or types.SimpleNamespace(**globals())
        res = SX3.run_stores(me, SX3.STORES if a.store == "all" else ("sqlite", a.store))
        if a.tag:
            res["label"] = re.sub(r"[^\w.-]", "", a.tag)
        print(SX3.table(res))
        if not a.no_save:
            print("\nwrote", SX3.save(res, RESULTS, a.tag).relative_to(HERE))
        return SX3.exit_code(res, a.require_sx3_gate)
    if a.code_sha:
        print(code_sha())
        return 0
    if a.record_prep_topics:
        print(json.dumps(record_prep_topics(), indent=1))
        return 0
    if a.record_topics:
        print(json.dumps(record_topics(), indent=1))
        return 0
    if a.extract:
        m = record_extract(a.extract)
        print(json.dumps(m, indent=1))
        return 0
    if a.regen_register:
        print("wrote", regen_register().relative_to(HERE))
        return 0
    if a.compare:
        print(compare(newest(a.compare[0]), newest(a.compare[1])))
        return 0
    PREP_OPTS["rerank"] = None if a.rerank is None else a.rerank == "on"
    with embed_server(model_dir() if a.prep_vectors else None) as emb:
        if a.prep_vectors and emb is None:
            raise SystemExit("--prep-vectors: no bge-m3 model folder (G0_BGE_M3_DIR) or the embed server did not come up")
        PREP_OPTS["embedder"] = emb
        try:
            res = run(a.variant, sets={"both": SETS, "none": ()}.get(a.set, (a.set,)), g4=a.g4)
        finally:
            PREP_OPTS["embedder"] = None
    if a.tag:
        res["label"] = re.sub(r"[^\w.-]", "", a.tag)
    print(table(res))
    if res.get("g4"):
        print("\nG4 (PB-54): " + json.dumps(res["g4"]))
    m = misses(res)
    if m:
        print("\n" + m)
    if res.get("v2"):
        print("\n" + table_v2(res))
        m = misses_v2(res)
        if m:
            print("\n" + m)
    if res.get("prep"):
        print("\n" + prep_lines(res["prep"]))
    if not a.no_save:
        print("\nwrote", save(res, a.tag).relative_to(HERE))
    return exit_code(res, a.require_prep_gate)


def exit_code(res: dict, require_prep_gate: bool = False) -> int:
    """1: the S2 gate of gold v2 fails, a prep check fails, or the 12.4 gate fails on a run that measures it (B and C;
    the result is still saved). An A run does not measure the 12.4 gate (measured False), so it alone never fails an A
    run. 3 with require_prep_gate: the 12.4 gate as a whole has not passed (not measured counts as not passed), so a
    merge check cannot read "not measured" as green."""
    gate = (res.get("v2") or {}).get("gate")
    prep = res.get("prep") or {}
    if (gate and not gate["pass"]) or (prep and not prep.get("checks_pass", True)):
        return 1
    pg = prep.get("gate") or {}
    if pg.get("measured", bool(pg.get("checks"))) and pg.get("pass") is not True:
        return 1
    if require_prep_gate and pg.get("pass") is not True:
        return 3
    return 0


def prep_lines(p: dict) -> str:
    def fixture_line(name: str, blk: dict) -> str:
        fx = blk.get("fixture") or {}
        tp = fx.get("topics") or {}
        return "  {}: fixture hits/misses/overlay {}/{}/{}{}".format(
            name, fx.get("hits"), fx.get("misses"), fx.get("overlay_answers"),
            "; topics frozen/prep/misses {}/{}/{}".format(tp.get("hits"), tp.get("prep_hits"), tp.get("misses"))
            if tp else "")
    out = ["Prep gold v{} (sha256 {}..., code {}{}), hop walk {}, sets {}".format(
        p.get("gold_version"), (p.get("gold_sha256") or "")[:8], p.get("code_sha"),
        ", uncommitted tree" if p.get("tree_dirty") else "", p.get("hop_walk"), "/".join(p.get("sets") or []))]
    for name in p.get("sets") or []:
        blk = p if name == "small" else p.get(name) or {}
        out.append(fixture_line(name, blk))
        if blk.get("v1_on_v2"):
            out.append("  {}: v1 prep facts on the gold v2 project, A: {}/{}".format(
                name, blk["v1_on_v2"]["A_found"], blk["v1_on_v2"]["total"]))
        if blk.get("probe_12_1"):
            out.append("  {}: {}".format(name, blk["probe_12_1"]["line"]))
        for k in ("b_text_reach", "c_text_reach"):
            if blk.get(k):
                out.append("  {}: {}: {}/{} hop facts".format(name, k, blk[k]["reached"], blk[k]["total"]))
        for vn, sel in ((blk.get("selection") or {}).items()):
            if sel:
                out.append("  {}: {}-prep selection: hop facts {}/{}, max {} items, {} chars, ms p50/p95 {}/{}{}".format(
                    name, vn, sel["hop_found"], sel["hop_total"], sel["max_items"], sel["max_chars"], sel["ms_p50"],
                    sel["ms_p95"], "; reranked {} of {} targets, rerank ms p95 {}".format(
                        sel.get("rerank_used"), len(sel.get("targets") or []), sel.get("rerank_ms_p95"))
                    if p.get("rerank") != "rules" or sel.get("rerank_used") else ""))
        bs = blk.get("build_summary")
        if bs:
            out.append("  {}: through the build: hop facts B {}, C {} of {}; v1 prep facts A/B/C {}/{}/{} of {}; "
                       "reason valid C {}/{}; quotes B {}, C {}; most growth {} chars".format(
                           name, bs["B"]["hop_found"], bs["C"]["hop_found"], p.get("hop_facts"), bs["v1"]["A"],
                           bs["v1"]["B"], bs["v1"]["C"], bs["v1"]["total"], bs["C"]["reason_valid"],
                           bs["C"]["hop_found"], bs["B"]["quotes_valid"], bs["C"]["quotes_valid"], bs["max_growth"]))
    g = p.get("gate") or {}
    out.append("Prep checks: " + ("PASS" if p.get("checks_pass") else "FAIL: " + ", ".join(
        k for k, x in (p.get("checks") or {}).items() if not x)) + "; 12.4 gate: " + (
        "PASS" if g.get("pass") is True else
        "not measured on this run ({})".format(g.get("why")) if g and g.get("measured") is False else
        "FAIL" + (": " + "; ".join(g.get("failed") or []) if g.get("failed") else " ({})".format(g.get("why")))))
    return "\n".join(out)


if __name__ == "__main__":
    raise SystemExit(main())
