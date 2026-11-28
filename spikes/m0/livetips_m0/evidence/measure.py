"""PB-53 G3 S4 (spec 12.5): the first real index, measured with counts only, on this Mac.

    <support>/evidence/g3-measure/<uid>.jsonl     one line per build with the flag on ("build") and one per owner
                                                  review ("review"); never synced, never sent

A line holds numbers, booleans and a few fixed words only (`check_line` enforces it before any write): no text, no
names, no paths, no reasons. A call is known by a 16-hex hash of the store uid and the call's stem, so a refresh and
its review land on the same call without the stem itself. The usage event `evidence_prep` (usage.py) carries the
same kind of counts. `evidence related --review <stem>` prints the block from the snapshot (no store, no network, no
model) and records useful, not useful and wrong per item kind; `evidence measure --report` sums the log (12.5 step 4).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, TextIO

from . import related as REL
from . import store as S

SCHEMA = "pacenote.evidence.g3measure/1"
ROUTES = ("api", "code", "local", "openai", "codex", "gemini")
CLASSES = ("ready", "partial", "stale", "empty", "links_only", "unavailable", "off")
KINDS = ("claim", "edge", "snippet", "topic")
ANSWERS = {"u": "useful", "n": "not_useful", "c": "wrong_client", "f": "wrong_fact", "o": "outdated", "s": "skipped"}
VIAS = ("seed", "hop1", "hop2", "text", "topic")
CALL_KINDS = ("transcript", "notes", "brief", "sheet", "link_sidecar")
FILE_KINDS = ("file", "web_page", "project_state")
BUILD_INTS = ("items", "linked", "passages", "topics", "via_seed", "via_hop1", "via_hop2", "via_text", "via_topic",
              "chars", "chars_headers", "packed", "tokens", "growth_chars", "taken_dropped", "hits_taken",
              "not_packed", "other_series", "older_call", "old_file", "outside_window", "cited_facts", "cited_items")
BUILD_BOOLS = ("partial", "stale", "vectors", "truncated", "left_out", "saved", "not_packed_known")
ENUMS = {"schema": (SCHEMA,), "kind": ("build", "review"), "route": ROUTES + ("other",), "readiness": CLASSES + ("other",)}
HEX16 = re.compile(r"^[0-9a-f]{16}$")
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
PACKED_USED = ("full", "truncated", "summarized")
BAR = {"precision": 0.5, "cited_share": 0.6, "p95_ms": 3000, "growth_chars": 15300, "calls": 10}


class NotCounts(ValueError):
    """A line that would hold something other than counts: never written."""


def log_path(store_path) -> Path:
    p = Path(store_path)
    return p.parent / "g3-measure" / (p.stem + ".jsonl")


def call_hash(uid: str, stem: str) -> str:
    return REL.sha16((uid or "") + "\n" + REL.nfc(stem or ""))


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_line(line: dict) -> dict:
    """Raise NotCounts unless every key is known and every value a number, a boolean or a fixed word."""
    for k, v in line.items():
        if k in ENUMS:
            if v not in ENUMS[k]:
                raise NotCounts(k)
        elif k == "call":
            if not (isinstance(v, str) and HEX16.match(v)):
                raise NotCounts(k)
        elif k == "at":
            if not (isinstance(v, str) and ISO.match(v)):
                raise NotCounts(k)
        elif k == "ms":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise NotCounts(k)
        elif k in BUILD_INTS or k == "items_reviewed":
            if isinstance(v, bool) or not isinstance(v, int):
                raise NotCounts(k)
        elif k in BUILD_BOOLS:
            if not isinstance(v, bool):
                raise NotCounts(k)
        elif k == "counts":
            if not isinstance(v, dict):
                raise NotCounts(k)
            for kind, by in v.items():
                if kind not in KINDS or not isinstance(by, dict):
                    raise NotCounts(k)
                for ans, n in by.items():
                    if ans not in ANSWERS.values() or isinstance(n, bool) or not isinstance(n, int):
                        raise NotCounts(k)
        else:
            raise NotCounts(k)
    return line


def append(store_path, line: dict) -> Path:
    """One line, appended in one write; the folder 0700 and the file 0600 (Application Support only)."""
    check_line(line)
    p = log_path(store_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    data = (json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(str(p), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return p


def read_log(path) -> List[dict]:
    out = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
            if isinstance(line, dict) and line.get("schema") == SCHEMA:
                out.append(check_line(line))
        except (ValueError, NotCounts):
            continue                    # a damaged or foreign line is not counted
    return out


# ---------------------------------------------------------------- the build's line (12.5 step 2)

def _key_series(call_key: str) -> str:
    return re.sub(r"^\d{4}-\d\d-\d\d(?:-\d{4})?-", "", call_key or "")


def _window(doc: dict, meeting_title: str) -> Dict[str, int]:
    """Items from outside A's window, by what their first quote rests on: a call of another series, an older call of
    this series (past the 3 A reads, as nothing A carries is in the block), a project file A did not read."""
    src = {s.get("uri"): s for s in doc.get("sources") or []}
    series = REL._series(meeting_title)
    out = {"other_series": 0, "older_call": 0, "old_file": 0}
    for it in doc.get("items") or []:
        if it.get("section") == "topics":
            continue
        s = src.get(((it.get("quote_uris") or [None])[0])) or {}
        if s.get("kind") in CALL_KINDS and s.get("call_key"):
            out["older_call" if series and _key_series(s["call_key"]) == series else "other_series"] += 1
        elif s.get("kind") in FILE_KINDS:
            out["old_file"] += 1
    out["outside_window"] = sum(out.values())
    return out


def _not_packed(ev: dict, sheet: dict, req: dict) -> Optional[int]:
    """Items dropped as taken whose taken sources A did not pack on the route used (cut by the folder budget, failed
    access, skipped). None when the store cannot be read again."""
    dropped = (ev.get("block") or {}).get("_taken_src") or {}
    if not dropped:
        return 0
    rows = [s for s in sheet.get("sources") or [] if not REL.is_ev_row(s) and s.get("used") in PACKED_USED
            and not (s.get("path") and os.path.isdir(os.path.expanduser(s["path"])))]
    tracker_packed = any(s.get("id") == "s-tracker" for s in rows)
    taken = REL.build_inputs(req, rows, None)["taken"]
    st = REL.open_store(req)
    if st is None:
        return None
    try:
        root = os.path.expanduser((req.get("project") or {}).get("root") or req.get("root") or "")
        packed, _n, _m = REL.source_ids(st, taken["paths"], root=root, stems=taken["stems"])
    finally:
        st.close()
    n = 0
    for sids in dropped.values():
        if sids:
            n += not (set(sids) & set(packed))
        else:
            n += not tracker_packed     # taken through a Tracker task only
    return n


def build_line(ev: dict, sheet: dict, route: str, req: dict, now: Optional[str] = None) -> dict:
    from ..sheet import prompt as PR
    block = ev.get("block") or {}
    rd = block.get("readiness") or {}
    items = block.get("items") or []
    counts = block.get("counts") or {}
    kids = {c["id"]: c for c in ev.get("children") or []}
    rows = {s.get("id"): s for s in sheet.get("sources") or []}
    packed = [i for i in kids if (rows.get(i) or {}).get("used") not in (None, "skipped")]
    cited: Dict[str, int] = {}
    n_facts = 0
    for b in sheet.get("blocks") or []:
        for f in b.get("facts") or []:
            ids = [i for i in f.get("source_ids") or [] if str(i).startswith(REL.CHILD_PREFIX)]
            n_facts += bool(ids)
            for i in ids:
                cited[i] = 1
    growth = sum(len(PR.source_block(kids[i], kids[i].get("text") or "")) for i in packed)
    growth += (len(PR.EVIDENCE_SENTENCE) + 1) if packed else 0
    try:
        np_ = _not_packed(ev, sheet, req)
    except Exception:  # noqa: BLE001  counts only; the build never fails because of the log
        np_ = None
    cls = rd.get("class")
    line = {"schema": SCHEMA, "kind": "build", "at": now or _now(),
            "call": call_hash(Path(ev.get("store_path") or "").stem, REL.call_stem(req)),
            "route": route if route in ROUTES else "other", "readiness": cls if cls in CLASSES else "other",
            "partial": "partial" in (rd.get("classes") or []), "stale": "stale" in (rd.get("classes") or []),
            "vectors": bool(block.get("vectors")), "truncated": bool(block.get("truncated")),
            "left_out": any((rows.get(i) or {}).get("reason") == REL.LINES["left_out"] for i in kids),
            "saved": ev.get("saved") is not False,
            "items": len(items), "chars": sum(len(i.get("text_rendered") or "") for i in items),
            "chars_headers": sum(len(PR.source_block(c, c.get("text") or "")) for c in kids.values()),
            "packed": len(packed), "tokens": sum(int((rows.get(i) or {}).get("size_tokens") or 0) for i in packed),
            "growth_chars": growth, "ms": float(counts.get("selection_ms") or 0),
            "taken_dropped": len(block.get("_taken_src") or {}), "hits_taken": int(counts.get("hits_taken") or 0),
            "not_packed": int(np_ or 0), "not_packed_known": np_ is not None,
            "cited_facts": n_facts, "cited_items": len(cited)}
    for sec in REL.SECTIONS:
        line[sec] = sum(1 for i in items if i.get("section") == sec)
    for v in VIAS:
        line["via_" + v] = sum(1 for i in items if i.get("via") == v)
    line.update(_window(ev.get("snapshot") or {}, ((req.get("meeting") or {}).get("title") or req.get("title") or "")))
    return check_line(line)


def record_build(ev: dict, sheet: dict, route: str, req: dict) -> bool:
    """The build's one call (flag on): the measure line and the usage event. Never raises, never touches the sheet,
    its notes or the result; a stderr line with no path or text when the line cannot be written."""
    try:
        sp = ev.get("store_path") or ""
        line = build_line(ev, sheet, route, req)
        from .. import usage
        usage.log("evidence_prep", {"readiness": line["readiness"], "linked": line["linked"], "passages": line["passages"],
                                "topics": line["topics"], "chars": line["chars"], "ms": int(line["ms"]),
                                "vectors": line["vectors"]})
        if not sp:
            return False
        append(sp, line)
        return True
    except Exception as e:  # noqa: BLE001
        print("evidence measure: line not written ({})".format(type(e).__name__), file=sys.stderr)
        return False


# ---------------------------------------------------------------- the owner's review (12.5 step 3)

def _item_text(it: dict) -> str:
    q = (it.get("quotes") or [{}])[0]
    loc = q.get("locator") or {}
    where = (q.get("uri") or "") + REL._lines(loc)
    body = it.get("text") or q.get("quote") or ""
    tail = " (AI summary, not evidence)" if it.get("section") == "topics" else ""
    return "[{}] {}\n{}{}\n{}".format(it.get("n") or "", it.get("reason") or "", body, tail, where).rstrip()


PROMPT = "Useful? u useful, n not useful, c wrong client, f wrong fact, o outdated, s skip: "


def review(uid: str, stem: str, store_path=None, config=None, answers: Optional[Iterable[str]] = None,
           ask: Optional[Callable[[str], Optional[str]]] = None, out: Optional[TextIO] = None) -> dict:
    """Prints the snapshot's block (as G4 would load it: pending hides applied, no store open, no network, no model)
    and records one answer per item as counts per item kind. answers: the answers in item order (u, n, c, f, o, s);
    else ask(prompt) per item (None: no more answers, the rest is skipped)."""
    out = out or sys.stderr
    try:
        sp = Path(store_path) if store_path else S.store_path(uid)
    except S.Refused as e:
        return {"ok": False, "error": str(e)}
    doc = REL.load_snapshot(uid, stem, config=config, store_path=str(sp))
    if doc is None:
        return {"ok": False, "error": "no snapshot"}
    items = doc.get("items") or []
    given = list(answers) if answers is not None else None
    counts: Dict[str, Dict[str, int]] = {}
    for n, it in enumerate(items):
        print(_item_text(it) + "\n", file=out)
        a = None
        if given is not None:
            a = given[n] if n < len(given) else "s"
        else:
            for _try in range(3):
                got = ask(PROMPT) if ask else None
                if got is None:
                    break
                if got.strip().lower()[:1] in ANSWERS:
                    a = got
                    break
        key = ANSWERS.get((a or "s").strip().lower()[:1])
        if key is None:
            return {"ok": False, "error": "answers are u, n, c, f, o or s"}
        kind = it.get("kind") if it.get("kind") in KINDS else "topic" if it.get("section") == "topics" else "snippet"
        counts.setdefault(kind, {})
        counts[kind][key] = counts[kind].get(key, 0) + 1
    line = {"schema": SCHEMA, "kind": "review", "at": _now(), "call": call_hash(sp.stem, stem),
            "items_reviewed": len(items), "counts": counts}
    append(sp, line)
    return {"ok": True, "items": len(items), "counts": counts}


def stdin_ask(prompt: str) -> Optional[str]:
    print(prompt, end="", file=sys.stderr, flush=True)
    got = sys.stdin.readline()
    return got if got else None


# ---------------------------------------------------------------- the report (12.5 step 4)

def _pct(values: List[float], p: float) -> Optional[float]:
    """Nearest rank: the smallest value with at least p of the values at or below it."""
    if not values:
        return None
    v = sorted(values)
    k = max(1, -(-int(round(p * 100)) * len(v) // 100))
    return v[min(len(v), k) - 1]


def report(lines: List[dict]) -> dict:
    """The summary of 12.5 step 4 from the log: a call counts once, with its latest build and its latest review."""
    builds = [x for x in lines if x.get("kind") == "build"]
    last_b: Dict[str, dict] = {}
    last_r: Dict[str, dict] = {}
    for x in sorted(lines, key=lambda x: x.get("at") or ""):
        (last_b if x.get("kind") == "build" else last_r)[x["call"]] = x
    calls = list(last_b.values())
    ans = {a: 0 for a in ANSWERS.values()}
    by_kind: Dict[str, Dict[str, int]] = {}
    for r in last_r.values():
        for kind, by in (r.get("counts") or {}).items():
            for a, n in by.items():
                ans[a] += n
                by_kind.setdefault(kind, {a2: 0 for a2 in ANSWERS.values()})[a] += n
    shown = sum(n for a, n in ans.items() if a != "skipped")
    items = sum(c["items"] for c in calls)
    outside = sum(c["outside_window"] for c in calls)
    cited = sum(1 for c in calls if c["cited_facts"] > 0)
    ms = [float(x["ms"]) for x in builds]
    growth = [c["growth_chars"] for c in calls]
    readiness: Dict[str, int] = {}
    for c in calls:
        readiness[c["readiness"]] = readiness.get(c["readiness"], 0) + 1
    out = {"builds": len(builds), "calls": len(calls), "calls_reviewed": len(last_r), "readiness": readiness,
           "items_shown": items, "answers": ans, "by_kind": by_kind,
           "precision": round(ans["useful"] / shown, 4) if shown else None,
           "wrong": ans["wrong_client"] + ans["wrong_fact"] + ans["outdated"], "wrong_client": ans["wrong_client"],
           "outside_window": {"items": outside, "share": round(outside / items, 4) if items else None,
                              "other_series": sum(c["other_series"] for c in calls),
                              "older_call": sum(c["older_call"] for c in calls),
                              "old_file": sum(c["old_file"] for c in calls)},
           "calls_cited": cited,
           "prompt_growth": {"max_chars": max(growth) if growth else None, "p50_chars": _pct(growth, 0.5),
                             "max_tokens": max((c["tokens"] for c in calls), default=None)},
           "selection_ms": {"p50": _pct(ms, 0.5), "p95": _pct(ms, 0.95)},
           "taken_dropped": sum(c["taken_dropped"] for c in calls), "not_packed": sum(c["not_packed"] for c in calls),
           "left_out": sum(1 for c in calls if c["left_out"])}
    p95 = out["selection_ms"]["p95"]
    out["bar"] = {"enough_calls": len(calls) >= BAR["calls"],
                  "half_useful": out["precision"] is not None and out["precision"] >= BAR["precision"],
                  "no_wrong_client": ans["wrong_client"] == 0,
                  "cited_in_6_of_10": bool(calls) and cited >= BAR["cited_share"] * len(calls),
                  "p95_within_3s": p95 is not None and p95 <= BAR["p95_ms"],
                  "growth_within_15300": bool(growth) and max(growth) <= BAR["growth_chars"],
                  # the log holds counts only: an item from a hidden or revoked source is the G0 gate's check
                  "no_hidden_or_revoked": "not measured by this log"}
    return out
