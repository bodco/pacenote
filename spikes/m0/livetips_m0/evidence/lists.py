"""Project memory's lists and the sheet wizard's choices for a thin shell (Windows parity B16): the pure rules of the
Mac's LiveTipsCore/Evidence.swift (EvidenceLists, EvidenceRequests) and EvidencePrep.swift (EvidencePrep,
EvidencePreview, EvidenceSourcesText.wizard), so `evidence.app` only reads files and runs the engine.

- hidden calls: the transcript file names of a project's hidden calls (the engine reduces them to stems);
- revoked: a Google or Notion document a sheet reported as denied or not found joins the list, one read again
  leaves it; a Notion page the mirror lost or archived joins it the same way (owner decision 24.11, option a);
- requests: every state request (exclude, forget) is kept until `evidence status` lists its id as applied and sent
  again otherwise; an exclude is never replayed as stored, a fresh one with the current lists goes instead;
- forget: the deleted-call ledger only grows; a store that does not list all of it gets the full list again;
- the wizard: the PM's choices (off, unticked item ids, unticked files) by series, and the preview's lines.
Nothing here runs a process or prints; only `mirror_ids` reads files (the `_notion/` folder).
"""
from __future__ import annotations

import datetime as _dt
import os
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

PARENT_ID = "s-evidence"
MAX_UNTICKED = 200
ITEM_ID = re.compile(r"^[0-9a-f]{16}$")
HEX32 = re.compile(r"[0-9a-fA-F]{32}")


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.expanduser(p or ""))).rstrip("\\/")


# ---------------------------------------------------------------- hidden calls

def hidden_calls(records: Iterable[dict], slug: str, root: str) -> List[str]:
    """EvidenceLists.hiddenCalls: the file names of this project's hidden calls (by its slug or its folder)."""
    r = _norm(root)
    out = set()
    for rec in records:
        if not isinstance(rec, dict) or rec.get("hidden") is False:
            continue
        f = str(rec.get("file") or "")
        if not f:
            continue
        if (slug and rec.get("project") == slug) or (r and _norm(f).startswith(r + os.sep)):
            out.add(f.replace("\\", "/").rsplit("/", 1)[-1])
    return sorted(out)


# ---------------------------------------------------------------- revoked documents

def google_id(uri: str) -> Optional[str]:
    """A Google file id from a Docs, Sheets, Slides or Drive link; None for anything else."""
    try:
        u = urlparse(str(uri or ""))
    except ValueError:
        return None
    if not (u.hostname or "").endswith("google.com"):
        return None
    parts = u.path.split("/")
    if "d" in parts:
        i = parts.index("d")
        if i + 1 < len(parts) and parts[i + 1]:
            return parts[i + 1]
    return (parse_qs(u.query).get("id") or [""])[0] or None


def notion_id(uri: str) -> Optional[str]:
    """A Notion page id (32 hex, no dashes) from a notion.so or notion.site link; None for anything else."""
    try:
        u = urlparse(str(uri or ""))
    except ValueError:
        return None
    host = u.hostname or ""
    if not (host.endswith("notion.so") or host.endswith("notion.site")):
        return None
    last = ([p for p in u.path.split("/") if p] or [""])[-1].replace("-", "")
    if len(last) < 32:
        return None
    k = last[-32:].lower()
    return k if all(c in "0123456789abcdef" for c in k) else None


def revoked(current: List[str], sources: Iterable[dict]) -> List[str]:
    """After a sheet reported its sources' access: denied or not_found joins, ok leaves; others change nothing."""
    out = set(current)
    for s in sources:
        if not isinstance(s, dict):
            continue
        uri = str(s.get("uri") or "")
        k = google_id(uri) or notion_id(uri)
        if not k:
            continue
        a = str(s.get("access") or "")
        if a in ("denied", "not_found"):
            out.add(k)
        elif a == "ok":
            out.discard(k)
    return sorted(out)


def notion_key32(s: str) -> Optional[str]:
    h = str(s or "").replace("-", "").lower()
    return h if len(h) == 32 and all(c in "0123456789abcdef" for c in h) else None


def notion_revoked(current: List[str], lost: Set[str], archived: Set[str], live: Set[str]) -> List[str]:
    """EvidenceLists.notionRevoked: a lost page joins when its file is in this project, an archived one unless the same
    id is live again; a page leaves only when it is live and not lost; an id whose file is gone stays; Google ids are
    never touched here."""
    out = set(current)
    for i in current:
        k = notion_key32(i)
        if k and k in live and k not in lost:
            out.discard(i)
    out |= lost & (live | archived)
    out |= archived - live
    return sorted(out)


def mirror_lost(state) -> Set[str]:
    lost = state.get("lost") if isinstance(state, dict) else None
    if not isinstance(lost, dict):
        return set()
    return {k for k in (notion_key32(x) for x in lost) if k}


def page_id(file_name: str, head: str = "") -> Optional[str]:
    """A mirror file's page id: the 32 hex in its name, else its header's `notion_id:` line."""
    m = HEX32.search(file_name)
    if m:
        return m.group(0).lower()
    for line in head.splitlines():
        if line.startswith("notion_id:"):
            return notion_key32(line[len("notion_id:"):].strip())
    return None


def mirror_ids(notion_dir: str) -> Tuple[Set[str], Set[str]]:
    """(live, archived) page ids of the `.md` files under a `_notion/` folder; hidden folders are skipped."""
    live, archived = set(), set()
    if not os.path.isdir(notion_dir):
        return live, archived
    for d, dirs, files in os.walk(notion_dir):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        top = os.path.relpath(d, notion_dir).replace("\\", "/").split("/")[0]
        for f in files:
            if not f.endswith(".md") or f.startswith("."):
                continue
            head = ""
            if not HEX32.search(f):
                try:
                    with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                        head = fh.read(2000)
                except OSError:
                    head = ""
            k = page_id(f, head)
            if k:
                (archived if top == "_archived" else live).add(k)
    return live, archived


# ---------------------------------------------------------------- the requests (EvidenceRequests)

def is_exclude(r: dict) -> bool:
    a = r.get("args") or []
    return len(a) > 2 and a[2] == "exclude"


def is_forget(r: dict) -> bool:
    a = r.get("args") or []
    return len(a) > 2 and a[2] == "forget"


def applied_ids(status: dict) -> Set[str]:
    """`applied_requests` of `evidence status`; a `-revoked` suffix the engine adds counts for its base id too."""
    ids = [str(x) for x in (status.get("applied_requests") or [])]
    return set(ids) | {x[: -len("-revoked")] for x in ids if x.endswith("-revoked")}


def add(reqs: dict, r: dict) -> dict:
    pend = list(reqs.get("pending") or [])
    if not any(p.get("id") == r.get("id") for p in pend):
        pend.append(r)
    return dict(reqs, pending=pend)


def applied(reqs: dict, ids: Set[str]) -> dict:
    return dict(reqs, pending=[p for p in reqs.get("pending") or [] if p.get("id") not in ids])


def to_resend(reqs: dict, ids: Set[str]) -> List[dict]:
    """Unapplied requests to send again as they were; an exclude never (a fresh one goes instead)."""
    return [p for p in reqs.get("pending") or [] if p.get("id") not in ids and not is_exclude(p)]


def stale_excludes(reqs: dict, ids: Set[str]) -> bool:
    return any(p.get("id") not in ids and is_exclude(p) for p in reqs.get("pending") or [])


def drop(reqs: dict, which) -> dict:
    return dict(reqs, pending=[p for p in reqs.get("pending") or [] if not which(p)])


def after_delete(reqs: dict) -> dict:
    """After the project's memory is deleted the sent requests go with the store; the revoked list stays, so a document
    that lost access never comes back as active in the next index."""
    return {"pending": [], "revoked": list(reqs.get("revoked") or [])}


def forget_missing(ledger: List[str], status: dict) -> List[str]:
    have = set(status.get("forgotten_calls") or [])
    return [k for k in ledger if k not in have]


def resync(passed_hidden: List[str], passed_revoked: List[str], hidden: List[str], revoked_now: List[str]):
    """After a pass: each list that changed while the pass ran goes again; None for one that did not."""
    return (None if set(passed_hidden) == set(hidden) else sorted(hidden),
            None if set(passed_revoked) == set(revoked_now) else sorted(revoked_now))


# ---------------------------------------------------------------- the wizard's choices (EvidencePrep)

def valid_item_id(s) -> bool:
    return isinstance(s, str) and bool(ITEM_ID.match(s))


def is_linkedin(s: str) -> bool:
    return "linkedin.com/" in str(s or "").lower()


def ref_key(src: dict) -> Optional[str]:
    """DraftRef.key: the path; a pathless Tracker is "tracker"; a LinkedIn profile has none; else the link."""
    p = str(src.get("path") or "").strip()
    if p:
        return p
    t = src.get("type")
    if t == "tracker":
        return "tracker"
    if t in ("linkedin", "linkedin_manual"):
        return None
    u = str(src.get("uri") or "").strip()
    return None if not u or is_linkedin(u) else u


def exclude_paths(sources: List[dict], remembered_paths: Optional[List[str]] = None) -> List[str]:
    """Every source the PM unticked, plus the remembered ones of the series not ticked now; never a LinkedIn link."""
    ticked = {k for k in (ref_key(s) for s in sources if s.get("checked")) if k}
    out = {k for k in (ref_key(s) for s in sources if not s.get("checked")) if k}
    for r in remembered_paths or []:
        k = str(r or "").strip()
        if k and k not in ticked and not is_linkedin(k):
            out.add(k)
    return sorted(out)


def exclude_items(unticked: Iterable[str]) -> List[str]:
    return sorted({u for u in unticked if valid_item_id(u)})


def choices_request(c: Optional[dict]) -> dict:
    """The request's `evidence` field: only valid values."""
    c = c or {}
    d = {"exclude_paths": [str(p) for p in c.get("exclude_paths") or [] if str(p).strip()],
         "exclude_items": exclude_items(c.get("unticked") or [])}
    if c.get("off") is True:
        d["off"] = True
    return d


def preview_request(c: Optional[dict]) -> dict:
    """The preview's `evidence` field: the unticked files only (the ticks stay in the wizard by item id)."""
    return {"exclude_paths": [str(p) for p in (c or {}).get("exclude_paths") or [] if str(p).strip()]}


def toggled(unticked: List[str], item_id: str, ticked: bool) -> List[str]:
    u = [x for x in unticked if x != item_id]
    if not ticked and valid_item_id(item_id):
        u.append(item_id)
    return u[-MAX_UNTICKED:]


def remembered(on: bool, off: bool, unticked: List[str], paths: List[str]) -> Optional[dict]:
    """The choices a series keeps; None when there is nothing to keep, and always with the flag off."""
    if not on:
        return None
    c: dict = {}
    if off:
        c["off"] = True
    u = [x for x in unticked if valid_item_id(x)][-MAX_UNTICKED:]
    if u:
        c["unticked"] = u
    p = [str(x) for x in paths if str(x).strip() and not is_linkedin(x)]
    if p:
        c["exclude_paths"] = p
    return c or None


def series_key(title: str, series: str = "") -> str:
    s = str(series or "").strip()
    if s:
        return "event:" + s
    t = " ".join(str(title or "").lower().split())
    return "title:" + t if t else ""


# ---------------------------------------------------------------- the preview (EvidencePreview, wizard lines)

def parse_preview(o) -> Optional[dict]:
    if not isinstance(o, dict) or o.get("ok") is not True:
        return None
    items = []
    for i in o.get("items") or []:
        if isinstance(i, dict) and valid_item_id(i.get("item_id")):
            items.append({"item_id": i["item_id"], "n": str(i.get("n") or ""), "section": str(i.get("section") or ""),
                          "reason": str(i.get("reason") or ""), "text": str(i.get("text") or "")})
    rd = o.get("readiness_info") if isinstance(o.get("readiness_info"), dict) else {}
    readiness = {"cls": str(rd.get("class") or o.get("readiness") or ""), "classes": list(rd.get("classes") or []),
                 "done": rd.get("done"), "total": rd.get("total"), "last_pass": rd.get("last_pass"),
                 "reason": rd.get("reason"), "scope_stale": bool(rd.get("scope_stale"))}
    return {"readiness": readiness, "items": items}


MONTHS = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
          "uk": ["січ.", "лют.", "бер.", "квіт.", "трав.", "черв.", "лип.", "серп.", "вер.", "жовт.", "лист.", "груд."]}


def when(iso: str, lang: str = "en", tz=None) -> str:
    """"Nov 20, 14:10" (uk "20 лист., 14:10") in local time; the text as it is when it is no time."""
    try:
        t = _dt.datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return str(iso or "")
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    t = t.astimezone(tz)
    uk = str(lang).startswith("uk")
    m = MONTHS["uk" if uk else "en"][t.month - 1]
    hm = f"{t.hour:02d}:{t.minute:02d}"
    return f"{t.day} {m}, {hm}" if uk else f"{m} {t.day}, {hm}"


def readiness_lines(r: dict, lang: str = "en", tz=None) -> List[dict]:
    """EvidenceSourcesText.readiness, without the scope line (the wizard has no client yet)."""
    c = r.get("cls")
    if c == "off":
        return [{"key": "ev.src.off"}]
    if c == "unavailable":
        return [{"key": "ev.src.unavailable", "vars": {"reason": str(r.get("reason") or "")}}]
    if c == "empty":
        return [{"key": "ev.src.empty"}]
    out: List[dict] = []
    classes = r.get("classes") or [c]
    if "links_only" in classes:
        out.append({"key": "ev.src.linksOnly"})
    elif "partial" in classes and r.get("done") is not None and r.get("total") is not None:
        out.append({"key": "ev.src.partial", "vars": {"done": str(r["done"]), "total": str(r["total"])}})
    if "stale" in classes:
        out.append({"key": "ev.src.stale", "vars": {"when": when(r.get("last_pass") or "", lang, tz)}})
    return out


def wizard_lines(p: Optional[dict], off: bool, lang: str = "en", tz=None) -> List[dict]:
    """EvidenceSourcesText.wizard: off, checking, or the readiness and how many items the build would add."""
    if off:
        return [{"key": "ev.wiz.off"}]
    if p is None:
        return [{"key": "ev.wiz.checking"}]
    out = readiness_lines(p["readiness"], lang, tz)
    if p["readiness"].get("cls") in ("unavailable", "empty", "off"):
        return out
    n = len(p["items"])
    out.append({"key": "ev.src.none"} if not n else
               {"key": "ev.wiz.items.one" if n == 1 else "ev.wiz.items", "vars": {"n": str(n)}})
    return out


def ledger_keys(ledger) -> List[str]:
    calls = ledger.get("calls") if isinstance(ledger, dict) else None
    return sorted({str(k) for k in calls or [] if k})


def remember_choice(store: Dict[str, dict], key: str, c: Optional[dict]) -> Dict[str, dict]:
    out = dict(store)
    if not key:
        return out
    if c is None:
        out.pop(key, None)
    else:
        out[key] = c
    return out
