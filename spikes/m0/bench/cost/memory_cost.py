#!/usr/bin/env python3
"""PB-157: what project memory would send to an AI, measured with the engine's own ingest and estimate, no model request.

    python3 bench/cost/memory_cost.py size              # the repo (git archive of HEAD) and the G0 bench fixture
    python3 bench/cost/memory_cost.py size --root DIR   # any project folder (the owner's folder with live/ calls)
    python3 bench/cost/memory_cost.py bench             # the bench fixture only, with its calls per day
    python3 bench/cost/memory_cost.py daily --days 7    # the repo's last 7 full days, replayed from git history
    python3 bench/cost/memory_cost.py notes             # facts the after-call notes give with no AI request
    python3 bench/cost/memory_cost.py call_size         # one new call of 45,000 and 60,000 characters (assumed sizes)
    python3 bench/cost/memory_cost.py all               # size + daily + notes into results/<date>.json

Nothing here sends text anywhere. Tokens are the engine's estimate (rules/ai.yaml chars_per_token per route, the
same `worker.tokens` the app's estimate uses), not a provider tokenizer. Stores and the repo copy live in
spikes/m0/runs/pb157 (ignored by git); LT_SUPPORT_DIR points there, never at the Mac's Application Support.
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
M0 = HERE.parents[1]
REPO = M0.parents[1]
RUNS = M0 / "runs" / "pb157"
os.environ["LT_EVIDENCE"] = "1"
os.environ["LT_SUPPORT_DIR"] = str(RUNS / "support")
sys.path.insert(0, str(M0))

from livetips_m0.evidence import extract as X  # noqa: E402
from livetips_m0.evidence import ingest as IG  # noqa: E402
from livetips_m0.evidence import segments as SG  # noqa: E402
from livetips_m0.evidence import store as S  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402

G0 = M0 / "bench" / "g0"
# the route and the model each estimate is priced on: the two cheapest API models of cost.py PRICES (equal prices),
# the two plan routes (tokens only, the plan has no price per token) and the model on this Mac
ROUTES = (("api", "haiku-5-5"), ("openai", "gpt-6-luna"), ("code", ""), ("codex", ""), ("local", ""))
CALL_KINDS = ("transcript", "notes")


def git(*args: str, binary: bool = False):
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=True)
    return r.stdout if binary else r.stdout.decode("utf-8")


def wipe(p: Path) -> None:
    if p.is_dir():
        shutil.rmtree(p)
    for suffix in ("", "-wal", "-shm", ".lock"):
        q = Path(str(p) + suffix)
        if q.is_file():
            q.unlink()


def export(commit: str, dest: Path) -> None:
    """The tracked files of `commit` (what the project folder holds without the ignored live/ calls)."""
    wipe(dest)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit, binary=True))) as t:
        t.extractall(dest)          # this repo's own archive (no filter= on the Mac's Python 3.9)


def g0():
    """bench/g0/run.py as a module (its own sys.path and constants)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("g0run", G0 / "run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["g0run"] = mod
    spec.loader.exec_module(mod)
    return mod


def bench_store(name: str):
    """The prep gold's project of the G0 bench (gold v2 small set plus the prep overlay, as `run.py` builds it for the
    9 of 9 hop facts), ingested with no extraction and no topics: (store, root). The run's stores live in RUNS."""
    rb = g0()
    base = RUNS / "bench" / name
    wipe(base)
    os.environ["LT_SUPPORT_DIR"] = str(RUNS / ("support-" + name))
    gold, gold2 = rb.load_gold(rb.GOLD), rb.load_gold(rb.GOLD2)
    sha = __import__("hashlib").sha256(rb.GOLD2.read_bytes()).hexdigest()
    ctx = rb.build_prep(base, gold, gold2, sha, extract=False, topics=False)
    return ctx["store"], Path(ctx["root"])


def store_dir(root: Path) -> Path:
    """runs/pb157/stores, or a new temp folder when that sits inside the project folder (the store never lives in the
    project folder, so `size --root` on a checkout of this repo would be refused)."""
    d = RUNS / "stores"
    r = os.path.realpath(str(root)).rstrip(os.sep) + os.sep
    if (os.path.realpath(str(d)) + os.sep).startswith(r):
        import tempfile
        return Path(tempfile.mkdtemp(prefix="pb157-stores-"))
    return d


def open_store(name: str, root: Path) -> S.Store:
    path = store_dir(root) / (name + ".sqlite")
    wipe(path)
    return S.Store.open(path=str(path), uid=name, root=str(root))


def group_of(uri: str, kind: str) -> str:
    if kind in CALL_KINDS:
        return "calls (" + kind + ")"
    parts = uri.split("/")
    return parts[0] + "/" if len(parts) > 1 else "(top level)"


def pending_segments(st: S.Store):
    """(revision row, segment) of every segment a pass would send: pending revisions, segments not in the cache."""
    ex = X.extractor_id(X.load_rules())
    for r in W.pending_revisions(st, extractor=ex):
        for seg in SG.of_revision(st, r["id"]):
            if st.one("SELECT 1 FROM segment_cache WHERE seg_hash=? AND extractor=?", (seg["seg_hash"], ex)):
                continue
            yield r, seg


def seed_cache(st: S.Store) -> int:
    """Mark every pending segment as already read (as a finished pass leaves it), so the next estimate counts only
    what changed after this point."""
    ex = X.extractor_id(X.load_rules())
    rows = [(seg["seg_hash"], ex, "{}", S.now_utc()) for _r, seg in pending_segments(st)]
    with st.conn:
        st.conn.executemany("INSERT OR IGNORE INTO segment_cache(seg_hash, extractor, output, last_used) VALUES (?,?,?,?)",
                            rows)
    return len(rows)


def estimates(st: S.Store, root: Path) -> dict:
    out = {}
    for route, model in ROUTES:
        e = W.estimate(st, str(root), route, settings={"model": model} if model else {})
        out[route] = {k: e.get(k) for k in ("model", "segments", "documents", "chars", "tokens_in", "tokens_out_typical",
                                             "tokens_out_cap", "usd_typical", "usd_cap", "typical_out",
                                             "catalog_tokens")}
    return out


def breakdown(st: S.Store) -> dict:
    """Segments, characters and text tokens (api estimate, the source text only) per top-level folder or call kind."""
    g = defaultdict(lambda: {"documents": set(), "segments": 0, "chars": 0, "text_tokens": 0})
    for r, seg in pending_segments(st):
        b = g[group_of(r["uri"], r["kind"])]
        b["documents"].add(r["id"])
        b["segments"] += 1
        b["chars"] += seg["chars"]
        rows = st.q("SELECT text FROM snippet WHERE id IN ({})".format(",".join("?" * len(seg["snippet_ids"]))),
                    seg["snippet_ids"])
        b["text_tokens"] += W.tokens("\n".join(t["text"] for t in rows), "api")
    out = {k: dict(v, documents=len(v["documents"])) for k, v in g.items()}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["segments"]))


def sources(st: S.Store) -> dict:
    by_kind = {r["kind"]: r["n"] for r in st.q("SELECT kind, count(*) n FROM source WHERE state='active' GROUP BY kind")}
    return {"active": sum(by_kind.values()), "by_kind": by_kind,
            "to_read": st.one("SELECT count(*) FROM revision WHERE extract_state='pending' AND superseded_at IS NULL")[0]}


def calls_by_day(st: S.Store, days: int = 7, today: dt.date = None) -> dict:
    """The call parts (transcripts and notes) a read would send, per call date (from the call's file name), and the
    mean per day over the last `days` days before `today` and over the days that had a call."""
    from livetips_m0 import identity as ID
    g = defaultdict(lambda: {"calls": set(), "parts": 0, "chars": 0, "text_tokens": 0})
    for r, seg in pending_segments(st):
        if r["kind"] not in CALL_KINDS:
            continue
        b = g[IG._name_day(r["uri"]) or "undated"]
        b["calls"].add(ID.call_stem(r["uri"]))
        b["parts"] += 1
        b["chars"] += seg["chars"]
        rows = st.q("SELECT text FROM snippet WHERE id IN ({})".format(",".join("?" * len(seg["snippet_ids"]))),
                    seg["snippet_ids"])
        b["text_tokens"] += W.tokens("\n".join(t["text"] for t in rows), "api")
    by = {k: dict(v, calls=len(v["calls"])) for k, v in sorted(g.items())}
    today = today or dt.date.today()
    lo = (today - dt.timedelta(days=days)).isoformat()
    last = [v for k, v in by.items() if lo <= k < today.isoformat()]
    dated = [v for k, v in by.items() if k != "undated"]

    def mean(xs, f):
        return round(sum(x[f] for x in xs) / len(xs), 1) if xs else 0

    return {"by_day": by, "last_days": days, "last_days_mean": {f: round(sum(x[f] for x in last) / days, 1)
                                                                for f in ("calls", "parts", "text_tokens")},
            "call_day_mean": {f: mean(dated, f) for f in ("calls", "parts", "text_tokens")}, "call_days": len(dated)}


def measure(name: str, root: Path, st=None) -> dict:
    if st is None:
        st = open_store(name, root)
        IG.ingest(st, str(root), quiet_s=0)
    try:
        return {"root": str(root.relative_to(REPO)) if root.is_relative_to(REPO) else "(given folder)",
                "sources": sources(st), "estimate": estimates(st, root), "breakdown": breakdown(st),
                "calls_by_day": calls_by_day(st)}
    finally:
        st.close()


def _mtime_day(p: Path):
    try:
        return dt.date.fromtimestamp(os.stat(p).st_mtime).isoformat()
    except OSError:
        return None


def files_changed_by_day(root: Path, st: S.Store = None, days: int = 7, today: dt.date = None) -> dict:
    """Files of the project folder last modified on each of the last `days` days before `today` (modification date
    only: a file changed on two days counts on the later one). Hidden folders are skipped; names are not kept.
    With the folder's ingested store `st`: per day also the parts, characters and text tokens (api estimate) of the
    non-call documents a read would send, every part of the file counted (an upper bound: a pass re-reads only the
    parts whose text changed), and tokens_in = text tokens plus the per-part instructions and catalog of the api
    estimate."""
    today = today or dt.date.today()
    lo = today - dt.timedelta(days=days)
    keys = [(lo + dt.timedelta(days=i)).isoformat() for i in range(days)]
    by = {k: 0 for k in keys}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            if f.startswith("."):
                continue
            day = _mtime_day(Path(dirpath) / f)
            if day in by:
                by[day] += 1
    out = {"by_day": by, "mean": round(sum(by.values()) / days, 1)}
    if st is None:
        return out
    est = W.estimate(st, str(root), "api", settings={"model": "haiku-5-5"})
    text_all = sum(v["text_tokens"] for v in breakdown(st).values())
    per_part = (int(est.get("tokens_in") or 0) - text_all) / max(1, int(est.get("segments") or 0))
    g = {k: {"documents": set(), "parts": 0, "chars": 0, "text_tokens": 0} for k in keys}
    for r, seg in pending_segments(st):
        if r["kind"] in CALL_KINDS:
            continue
        day = _mtime_day(root / r["uri"])
        if day not in g:
            continue
        b = g[day]
        b["documents"].add(r["id"])
        b["parts"] += 1
        b["chars"] += seg["chars"]
        rows = st.q("SELECT text FROM snippet WHERE id IN ({})".format(",".join("?" * len(seg["snippet_ids"]))),
                    seg["snippet_ids"])
        b["text_tokens"] += W.tokens("\n".join(t["text"] for t in rows), "api")
    read = {k: dict(v, documents=len(v["documents"]), tokens_in=round(v["text_tokens"] + v["parts"] * per_part))
            for k, v in g.items()}
    out["read_by_day"] = read
    out["overhead_tokens_per_part"] = round(per_part, 1)
    out["read_mean"] = {f: round(sum(v[f] for v in read.values()) / days, 1)
                        for f in ("documents", "parts", "text_tokens", "tokens_in")}
    out["read_max"] = busiest_day(read)
    return out


def busiest_day(read: dict) -> dict:
    """The one day with the most parts (tokens_in breaks a tie), its whole row and its date; never fields of different
    days put together."""
    if not read:
        return {}
    day = max(read, key=lambda k: (read[k]["parts"], read[k]["tokens_in"]))
    row = read[day]
    return dict({f: row[f] for f in ("documents", "parts", "chars", "text_tokens", "tokens_in") if f in row}, day=day)


def size(root: str = "") -> dict:
    if root:
        # the owner's folder: its ingested text is deleted after the run (success or error); only numbers are returned
        p = Path(root).expanduser().resolve()
        d = store_dir(p)
        path = d / "given.sqlite"
        wipe(path)
        st = S.Store.open(path=str(path), uid="given", root=str(p))
        try:
            IG.ingest(st, str(p), quiet_s=0)
            changed = files_changed_by_day(p, st)
            return {"given": dict(measure("given", p, st), files_changed_by_day=changed)}
        finally:
            try:
                st.close()          # measure closes it too; a second close must not hide the run's own error
            except Exception:
                pass
            wipe(path)
            if d != RUNS / "stores":
                shutil.rmtree(d, ignore_errors=True)
    head = git("rev-parse", "--short", "HEAD").strip()
    snap = RUNS / "repo"
    export("HEAD", snap)
    st, broot = bench_store("size")
    return {"repo": dict(measure("repo", snap), commit=head), "bench": measure("bench", broot, st)}


def commit_before(day: dt.date) -> str:
    return git("rev-list", "-1", "--first-parent", "--before={} 00:00".format(day.isoformat()), "HEAD").strip()


def apply_diff(c0: str, c1: str, dest: Path) -> list:
    """Bring the copy of c0 in `dest` to c1, file by file; the changed paths."""
    raw = git("diff", "--no-renames", "--name-status", "-z", c0, c1).split("\0")
    changed = []
    for st, path in zip(raw[0::2], raw[1::2]):
        p = dest / path
        if st == "D":
            if p.is_file():
                p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(git("show", "{}:{}".format(c1, path), binary=True))
        changed.append(path)
    return changed


def daily(days: int = 7, end: dt.date = None) -> dict:
    """Each of the last `days` full days: the files that changed on the first-parent history of HEAD that day,
    ingested over the day before with every earlier segment marked read; what a pass would send for that day."""
    end = end or dt.date.today()
    first = end - dt.timedelta(days=days)
    snap = RUNS / "daily"
    c0 = commit_before(first)
    export(c0, snap)
    st = open_store("daily", snap)
    out = {"from": first.isoformat(), "to": (end - dt.timedelta(days=1)).isoformat(), "start_commit": c0[:9], "days": []}
    try:
        IG.ingest(st, str(snap), quiet_s=0)
        seed_cache(st)
        for i in range(days):
            day = first + dt.timedelta(days=i)
            c1 = commit_before(day + dt.timedelta(days=1))
            changed = apply_diff(c0, c1, snap) if c1 != c0 else []
            IG.ingest(st, str(snap), quiet_s=0)
            row = {"day": day.isoformat(), "commit": c1[:9], "changed_files": len(changed),
                   "estimate": estimates(st, snap), "breakdown": breakdown(st)}
            seed_cache(st)
            out["days"].append(row)
            c0 = c1
    finally:
        st.close()
    api = [d["estimate"]["api"] for d in out["days"]]
    out["mean"] = {k: round(sum(a[k] or 0 for a in api) / len(api), 1) for k in
                   ("segments", "documents", "tokens_in", "tokens_out_typical", "tokens_out_cap", "usd_typical", "usd_cap")}
    out["max"] = {k: max(a[k] or 0 for a in api) for k in ("segments", "tokens_in", "usd_cap")}
    return out


def calls() -> dict:
    """Per call of the bench fixture (transcript plus notes): what reading one new call sends, on the api estimate."""
    st, _root = bench_store("calls")
    try:
        per = defaultdict(lambda: {"segments": 0, "chars": 0})
        for r, seg in pending_segments(st):
            if r["kind"] in CALL_KINDS:
                from livetips_m0 import identity as ID
                c = per[ID.call_stem(r["uri"])]
                c["segments"] += 1
                c["chars"] += seg["chars"]
        n = len(per)
        return {"calls": n, "segments_per_call": round(sum(c["segments"] for c in per.values()) / n, 2) if n else 0,
                "chars_per_call": round(sum(c["chars"] for c in per.values()) / n) if n else 0,
                "max_chars": max((c["chars"] for c in per.values()), default=0)}
    finally:
        st.close()


def call_size(sizes=(45000, 60000)) -> dict:
    """One new call at a given transcript length: Fixtures/golden-call.md (a recorder transcript, 5.6K characters)
    repeated up to `chars` and stored as live/<call>.md of a scratch project; the engine's estimate of reading it.
    The lengths are assumptions (spec section 9 assumes 45,000 characters; the follow-up caps a transcript at 60,000):
    the owner's real calls live in the ignored live/ folder, not in the repo."""
    src = (REPO / "Fixtures" / "golden-call.md").read_text(encoding="utf-8")
    head, body = src.split("\n\n", 1)
    out = {}
    for n in sizes:
        text = head + "\n\n"
        while len(text) < n:
            text += body.rstrip("\n") + "\n"
        root = RUNS / "callproj"
        wipe(root)
        (root / "live").mkdir(parents=True)
        (root / "live" / "2026-01-05-1000-golden-call.md").write_text(text[:n], encoding="utf-8")
        st = open_store("callproj", root)
        try:
            IG.ingest(st, str(root), quiet_s=0)
            out[str(n)] = estimates(st, root)
        finally:
            st.close()
    return out


def notes() -> dict:
    """What the deterministic ingest of the bench fixture already holds with no AI request: the decisions and risks
    of the after-call notes, the register's tasks and agreements, their claims; by type and origin."""
    st, _root = bench_store("notes")
    try:
        ents = {"{} ({})".format(r["type"], r["origin"]): r["n"] for r in
                st.q("SELECT type, origin, count(*) n FROM entity GROUP BY type, origin ORDER BY n DESC")}
        claims = {"{} ({})".format(r["predicate"], r["origin"]): r["n"] for r in
                  st.q("SELECT predicate, origin, count(*) n FROM claim GROUP BY predicate, origin ORDER BY n DESC")}
        edges = st.one("SELECT count(*) FROM edge")[0] if st.one(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='edge'") else None
        notes_files = st.one("SELECT count(*) FROM source WHERE kind='notes' AND state='active'")[0]
        return {"notes_files": notes_files, "entities": ents, "claims": claims, "edges": edges,
                "claims_total": sum(claims.values()), "entities_total": sum(ents.values())}
    finally:
        st.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=("size", "bench", "daily", "notes", "calls", "call_size", "all"))
    ap.add_argument("--root", default="", help="size: a project folder instead of the repo and the bench fixture")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--end", default="", help="daily: the day after the last measured day (default today)")
    ap.add_argument("--save", default="", help="write the JSON here (default: print only)")
    a = ap.parse_args(argv)
    end = dt.date.fromisoformat(a.end) if a.end else None
    if a.cmd == "size":
        res = size(a.root)
    elif a.cmd == "bench":
        st, broot = bench_store("bench")
        res = measure("bench", broot, st)
    elif a.cmd == "daily":
        res = daily(a.days, end)
    elif a.cmd == "notes":
        res = notes()
    elif a.cmd == "calls":
        res = calls()
    elif a.cmd == "call_size":
        res = call_size()
    else:
        res = {"measured_at": dt.datetime.now().isoformat(timespec="seconds"), "size": size(),
               "daily": daily(a.days, end), "calls": calls(), "call_size": call_size(), "notes": notes()}
    text = json.dumps(res, indent=1, ensure_ascii=False, default=str)
    if a.save:
        Path(a.save).write_text(text + "\n", encoding="utf-8")
        print("wrote", a.save)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
