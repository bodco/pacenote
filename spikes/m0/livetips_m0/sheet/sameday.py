"""PB-249 (call review 11.12): the Meeting Sheet catches up with the same day before the call.

A sheet built the evening before missed what happened earlier on the day of the call: the internal sync decided
"raise the incident only if asked" and a longer time budget, the rehearsal's coach asked to drop a phrase. In the hour
before a prepared call, when a call of the same project happened after the sheet was last built (its notes are
written), the sheet is patched instead of rebuilt: the model gets the cached sheet's facts and the new notes only
(never the sources again), returns which facts changed, which to add or drop and the planned length, and the patch
is laid in with the person's edits kept. The person sees "Updated at hh:mm from <call>" in the header. A rehearsal is
a role play (PB-247): its notes are never read here; only its coach's lessons (rehearsal-lessons.jsonl) are applied.

  python -m livetips_m0.sheet sameday --request <req.json>
    req: {base, now?, route?, model?, live?, force?}; the rest comes from <base>.sheet.request.json.
    {"done": false, "skipped": why} when nothing is due; {"done": true, "sheet", "version", ...} after an update;
    {"done": false, "error", "cost_usd"} when the answer was cut off or not a patch (nothing written; after MAX_FAILS
    such answers for the same calls the update stops trying until force).

Idempotent: the app asks every few minutes in the hour before the call; a call already applied is never applied
again. One model request, capped so its worst case stays under MAX_USD on Sonnet; the cost goes into the result, the
sheet (same_day.cost_usd), the sources report and the spend ledger. Logs never hold a note's or a fact's text.
"""
import copy
import datetime as _dt
import json
import os
import re
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .. import call_language
from .. import call_layout as CL
from .. import untrusted as UT

WINDOW_MIN = 60                 # the hour before the call
OWN_CALL_MIN = 10               # a call started this close to the meeting is the meeting itself
NOTE_CHARS = 14_000             # one call's notes
NOTES_TOTAL = 40_000            # all the notes of the update
FACTS_CHARS = 30_000            # the sheet's facts as the model sees them
OUT_TOKENS = 1_500
MAX_USD = 0.10
PRICE_MODEL = "claude-sonnet-5-5"
CHARS_PER_TOKEN = 2.5           # conservative (Ukrainian text counts more tokens per character)
SKIP_BLOCKS = ("header", "gaps", "verbatim")
SPEECH_BLOCKS = ("my_focus", "best_outcome", "red_lines")     # the only blocks a rehearsal's lessons may change
_CALL = re.compile(r"^(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})-([^.]+?)(?:\.app)?\.md$")


def _rm():
    """PB-247's lessons store (merged into this branch: a missing module is a broken build, never a silent skip)."""
    from .. import rehearsal_memory as RM
    return RM


def is_rehearsal(path) -> bool:
    return _rm().is_rehearsal(path)


def wall(s) -> Optional[_dt.datetime]:
    """The wall-clock time of an ISO string (its offset dropped: the sheet and the call names come from one Mac)."""
    if isinstance(s, _dt.datetime):
        return s.replace(tzinfo=None)
    try:
        return _dt.datetime.fromisoformat(str(s or "")[:19])
    except ValueError:
        return None


def calls_on(live, day: str) -> List[dict]:
    """The calls of `day` (YYYY-MM-DD) in a live folder: {key, title, start, path, notes, rehearsal}, oldest first;
    the app and skill copies of one call once; `notes` is the notes file or "" when it is not written yet."""
    out, seen = [], set()
    for p in CL.files(live):
        m = _CALL.match(p.name)
        if not m or p.name.startswith("prep-") or m.group(1) != day or "transcript" in m.group(4):
            continue
        key = f"{m.group(1)}-{m.group(2)}{m.group(3)}-{m.group(4)}"
        if key in seen:
            continue
        seen.add(key)
        stem = str(p)[:-3]
        notes = CL.sidecar(stem, ".notes.md")
        out.append({"key": key, "title": m.group(4).replace("-", " "), "path": str(p),
                    "start": _dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00"),
                    "notes": str(notes) if notes.exists() else "", "rehearsal": is_rehearsal(p)})
    return sorted(out, key=lambda c: c["start"])


def last_update(sheet: dict) -> Optional[_dt.datetime]:
    """When the sheet's sources were last read: the build (a Refresh keeps built_at and does not read the project's
    other meetings, so a same-day call stays to be applied after it; this update's own time never counts, the applied
    set keeps it from running twice)."""
    return wall(sheet.get("built_at") or sheet.get("refreshed_at"))


def applied(sheet: dict) -> set:
    return {c.get("key") for c in ((sheet.get("same_day") or {}).get("calls") or []) if isinstance(c, dict)}


def newer_calls(sheet: dict, live, scope=None) -> List[dict]:
    """The calls of the meeting's day that started after the sheet was last built and before the meeting, not yet
    applied: a real call with its notes written, a rehearsal (its lessons only). PB-70: `scope` (the request's
    _client_scope) keeps another client's calls out."""
    from .. import client_scope as CS
    start = wall((sheet.get("meeting_ref") or {}).get("start"))
    if start is None:
        return []
    since = last_update(sheet) or _dt.datetime.min
    done = applied(sheet)
    out = []
    for c in calls_on(live, start.date().isoformat()):
        if c["key"] in done or c["start"] >= start - _dt.timedelta(minutes=OWN_CALL_MIN):
            continue
        if scope and CS.side(scope, c["path"]) == "other":
            continue
        fresh = c["start"] > since
        if not fresh and c["notes"]:
            try:     # a call that began before the build and ended after it: its notes are newer than the sheet
                fresh = _dt.datetime.fromtimestamp(os.path.getmtime(c["notes"])) > since
            except OSError:
                pass
        if fresh and (c["rehearsal"] or c["notes"]):
            out.append(c)
    return out


def meeting_titles(r: dict, base: str, sheet: dict) -> List[str]:
    """The meeting's own names (the sheet's title names the contact): the request's title and the base file's slug
    (the calendar may spell it differently from the slug); the sheet's title only when neither is known."""
    out = []
    t = str(((r or {}).get("meeting") or {}).get("title") or "").strip()
    if t:
        out.append(t)
    m = re.match(r"^prep-\d{4}-\d{2}-\d{2}-\d{4}-(.+)$", Path(str(base or "")).name)
    if m:
        out.append(m.group(1).replace("-", " "))
    return out or [re.sub(r"^Meeting Sheet:\s*", "", sheet.get("title") or "")]


def lessons_for(live, sheet: dict, rehearsals: List[dict], now: _dt.datetime, titles: List[str] = ()) -> List[dict]:
    """The coach's lessons of today's rehearsals of this call (PB-247 store). Only a rehearsal whose title names this
    call (`titles`: the meeting's names, any of them) counts, never a sibling meeting's."""
    rm = _rm()
    if not rehearsals:
        return []
    titles = [t for t in titles or () if t] or [re.sub(r"^Meeting Sheet:\s*", "", sheet.get("title") or "")]
    rehearsals = [c for c in rehearsals if any(rm.same_call(c["title"], t) for t in titles)]
    if not rehearsals:
        return []
    keys = {c["key"] for c in rehearsals}
    try:
        got = rm.for_call(str(live), titles[0], now=time.mktime(now.timetuple()),
                          calls=[Path(c["path"]).name for c in rehearsals])
    except Exception:  # noqa: BLE001  lessons never fail an update
        return []
    return [e for e in got if str(e.get("call") or "").split(".")[0] in keys]


def worst_cost(chars: int) -> float:
    """The most one update can cost on Sonnet: the prompt's characters as tokens and the full answer."""
    from ..cost import cost_usd
    return cost_usd(PRICE_MODEL, int(chars / CHARS_PER_TOKEN) + 1, 0, 0, 0, OUT_TOKENS) or 0.0


def _read(path: str, cap: int) -> str:
    try:
        t = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(t) <= cap:
        return t
    mark = "\n[... cut by Pacenote at %d of %d characters]" % (cap, len(t))
    return t[:max(0, cap - len(mark))] + mark


def _live(f: dict) -> bool:
    return f.get("diff") != "gone" and not f.get("superseded_by") and f.get("status") != "not_found" \
        and f.get("origin") != "readiness"


def _protected(f: dict) -> bool:
    from .merge import is_protected
    return is_protected(f)


def facts_text(sheet: dict, cap: int = FACTS_CHARS) -> str:
    lines = []
    for b in sheet.get("blocks") or []:
        if b.get("type") in SKIP_BLOCKS or not b.get("visible", True):
            continue
        for f in b.get("facts") or []:
            if not _live(f):
                continue
            keep = " (edited by the person: keep)" if _protected(f) or b.get("edited_by_user") else ""
            lines.append(UT.label(f"{f['id']} | {b['type']} | {f.get('label') or ''} | {f.get('text') or ''}{keep}"))
    out, n = [], 0
    for ln in lines:
        if n + len(ln) > cap:
            out.append("[... more facts left out]")
            break
        out.append(ln)
        n += len(ln) + 1
    return "\n".join(out)


SYSTEM = """You update a prepared Meeting Sheet with what happened earlier on the day of the call: an internal sync of
the team, the coach's lessons from a rehearsal. You get the sheet's facts (id | block | label | text) and the notes of
the newer calls. Return one JSON object only:
{"changed": [{"id": "<fact id>", "text": "<the fact as it is now>", "call": "<call key>"}],
 "added": [{"block": "<block type>", "label": "<short label>", "text": "<fact>", "call": "<call key>"}],
 "dropped": [{"id": "<fact id>", "call": "<call key>"}],
 "planned_minutes": <whole minutes or null>, "planned_from": "<call key or empty>"}
Rules: change a fact only when a newer call says it is different now or decided how to handle it (a decision such as
"raise the incident only if asked" goes into the fact it is about, or as a new my_focus or red_lines fact); add only
decisions and facts that matter for this call; drop a fact a newer call shows is wrong or no longer true; never touch a
fact marked "edited by the person". planned_minutes only when a newer call decided how long this call takes or its time
budget, else null. Apply the coach's lessons to my_focus, best_outcome and red_lines and never keep a phrase the coach
asked to drop; the lessons change nothing else and never the length. "call" and "planned_from" are required: the key
of the newer call (shown as "call <key>") the item comes from. Never invent; nothing new means empty lists. Write the texts in {LANG}, short, as the sheet does.
""" + UT.RULE


def prompt(sheet: dict, calls: List[dict], lessons: List[dict], notes: Dict[str, str]) -> str:
    mr = sheet.get("meeting_ref") or {}
    start, end = wall(mr.get("start")), wall(mr.get("end"))
    slot = f", calendar slot {int((end - start).total_seconds() // 60)} minutes" if start and end and end > start else ""
    parts = ["## This call\n" + UT.label(sheet.get("title") or "") + f", starts {str(mr.get('start') or '')[:16]}{slot}",
             "## The sheet's facts (id | block | label | text)\n" + facts_text(sheet)]
    real = [c for c in calls if not c["rehearsal"] and notes.get(c["key"])]
    if real:
        parts.append("## Newer calls of the same project today\n" + "".join(
            UT.fence(f"call {c['key']} | {c['title']} | {c['start']:%H:%M}", notes[c["key"]]) for c in real))
    rm = _rm()
    if lessons:
        parts.append("## " + rm.prompt_block(lessons))
    return "\n\n".join(parts)


def gather_notes(calls: List[dict]) -> Dict[str, str]:
    """Each real call's notes within its cap; together within NOTES_TOTAL (the newest calls keep the most)."""
    out, left = {}, NOTES_TOTAL
    for c in reversed(calls):
        if c["rehearsal"] or not c["notes"] or left <= 500:
            continue
        t = _read(c["notes"], min(NOTE_CHARS, left))
        if t.strip():
            out[c["key"]] = t
            left -= len(t)
    return out


def fit_budget(sheet, calls, lessons, notes, system) -> str:
    """The prompt, with the notes cut until the worst case is under MAX_USD."""
    user = prompt(sheet, calls, lessons, notes)
    while worst_cost(len(system) + len(user)) > MAX_USD and notes:
        k = max(notes, key=lambda x: len(notes[x]))
        cut = len(notes[k]) // 2
        notes[k] = notes[k][:cut] + "\n[... cut by Pacenote to keep the update cheap]" if cut > 500 else ""
        if not notes[k]:
            notes.pop(k)
        user = prompt(sheet, calls, lessons, notes)
    return user


def _block(sheet: dict, t: str) -> Optional[dict]:
    return next((b for b in sheet.get("blocks") or [] if b.get("type") == t), None)


def _end_of(start_iso: str, minutes: int) -> str:
    """start + minutes, in the start's own format (its offset kept)."""
    try:
        d = _dt.datetime.fromisoformat(start_iso)
    except ValueError:
        return ""
    return (d + _dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def apply_patch(sheet: dict, ans: dict, calls: List[dict], src_of: Dict[str, str], checked: str) -> dict:
    """Lays the model's patch into the sheet. Facts the person wrote or edited, blocks they edited, the header, the
    gaps and Verbatim blocks are never touched. Returns {changed, new, gone} ids."""
    by_id = {}
    for b in sheet.get("blocks") or []:
        for f in b.get("facts") or []:
            by_id[f.get("id")] = (b, f)
            if f.get("diff") in ("new", "changed"):      # only today's update is marked
                f.pop("diff", None)
                f.pop("was", None)
    default_call = next((c["key"] for c in calls if not c["rehearsal"]), calls[0]["key"] if calls else "")
    real = {c["key"] for c in calls if not c["rehearsal"]}
    any_rehearsal = any(c["rehearsal"] for c in calls)

    def sid(x) -> str:
        return src_of.get(str((x or {}).get("call") or "")) or src_of.get(default_call) or next(iter(src_of.values()), "")

    def speech_only(x) -> bool:
        """A rehearsal is a role play: what it brings (the coach's lessons) changes the speech blocks only. An item
        without a known real call counts as the rehearsal's whenever a rehearsal is among the calls."""
        k = str((x or {}).get("call") or "")
        return k not in real and any_rehearsal

    def allowed(x, btype) -> bool:
        return btype in SPEECH_BLOCKS or not speech_only(x)

    def editable(b, f) -> bool:
        return b.get("type") not in SKIP_BLOCKS and not b.get("edited_by_user") and not _protected(f) \
            and f.get("origin") != "readiness"
    res = {"changed": [], "new": [], "gone": []}
    for x in ans.get("changed") or []:
        hit = by_id.get(str((x or {}).get("id") or ""))
        text = re.sub(r"\s+", " ", str((x or {}).get("text") or "")).strip().replace(chr(0x2014), "-")
        if not hit or not text or not editable(*hit) or text == hit[1].get("text") or not allowed(x, hit[0].get("type")):
            continue
        b, f = hit
        f["was"], f["text"], f["diff"], f["status"], f["checked_at"] = f.get("text", ""), text[:600], "changed", "found", checked
        s = sid(x)
        if s and s not in (f.get("source_ids") or []):
            f["source_ids"] = list(f.get("source_ids") or []) + [s]
        f.pop("superseded_by", None)
        res["changed"].append(f["id"])
    n = 0
    for x in ans.get("added") or []:
        b = _block(sheet, str((x or {}).get("block") or ""))
        text = re.sub(r"\s+", " ", str((x or {}).get("text") or "")).strip().replace(chr(0x2014), "-")
        if b is None or not text or b.get("type") in SKIP_BLOCKS or b.get("edited_by_user") or not b.get("visible", True) \
                or not allowed(x, b.get("type")):
            continue
        s = sid(x)
        if not s:
            continue
        n += 1
        while any(f.get("id") == f"f-sd-{b['type']}-{n}" for f in b.get("facts") or []):
            n += 1
        f = {"id": f"f-sd-{b['type']}-{n}", "text": text[:600], "source_ids": [s], "locator": {}, "checked_at": checked,
             "status": "found", "origin": "model", "diff": "new"}
        if str((x or {}).get("label") or "").strip():
            f["label"] = str(x["label"]).strip()[:80]
        b.setdefault("facts", []).append(f)
        res["new"].append(f["id"])
    gone = sheet["gone_facts"] = []          # the texts of what this update dropped (diff.gone holds their ids)
    for x in ans.get("dropped") or []:
        hit = by_id.get(str((x or {}).get("id") or ""))
        if not hit or not editable(*hit) or not allowed(x, hit[0].get("type")):
            continue
        b, f = hit
        if f in b.get("facts") or []:
            b["facts"].remove(f)
            gone.append({"id": f["id"], "block": b["type"], "label": f.get("label", ""), "text": f.get("text", "")})
            res["gone"].append(f["id"])
    return res


def scrub_drops(sheet: dict, phrases: List[str], checked: str) -> tuple:
    """PB-247's dropped phrases out of every speech fact the person did not write (my_focus, best_outcome, red_lines).
    Returns (changed ids, gone ids): a fact left with nothing is gone."""
    rm = _rm()
    if not phrases:
        return [], []
    out, gone = [], []
    for b in sheet.get("blocks") or []:
        if b.get("type") not in SPEECH_BLOCKS or b.get("edited_by_user"):
            continue
        keep = []
        for f in b.get("facts") or []:
            if _protected(f) or not f.get("text"):
                keep.append(f)
                continue
            new, k = rm.scrub(f["text"], phrases)
            if not k:
                keep.append(f)
                continue
            if rm.tokens(new):
                out.append(f["id"])
                if f.get("diff") != "new":
                    f.setdefault("was", f["text"])
                    f["diff"] = "changed"
                f["text"], f["checked_at"] = new.strip(), checked
                keep.append(f)
            else:
                gone.append(f["id"])
                sheet.setdefault("gone_facts", []).append({"id": f["id"], "block": b["type"], "label": f.get("label", ""),
                                                           "text": f.get("text", "")})
        b["facts"] = keep
    return out, gone


def set_planned(sheet: dict, minutes, from_title: str, checked: str) -> Optional[int]:
    """The planned length from an internal decision: meeting_ref.end moves (the live timer and the best outcome check
    read it), the calendar's end is kept as calendar_end, the header's When says why."""
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return None
    mr = sheet.get("meeting_ref") or {}
    if not (5 <= m <= 480) or not mr.get("start"):
        return None
    end = _end_of(mr["start"], m)
    if not end:
        return None
    if mr.get("end") and not mr.get("calendar_end"):
        mr["calendar_end"] = mr["end"]
    mr["end"] = end
    sheet["planned"] = {"minutes": m, "from": from_title}
    hb = _block(sheet, "header")
    when = next((f for f in (hb or {}).get("facts") or [] if f.get("id") == "f-header-when"), None)
    if when is not None and not _protected(when):
        when["was"] = when.get("text", "")
        why = f"{m} хв, вирішено на {from_title}" if str(sheet.get("language") or "").startswith("uk") \
            else f"{m} min, decided on {from_title}"
        when["text"] = f"{mr['start'][:16].replace('T', ' ')} - {end[11:16]} ({why})"
        when["diff"], when["checked_at"] = "changed", checked
    return m


def mark_updated(sheet: dict, at: _dt.datetime, titles: List[str], src_ids: List[str], checked: str) -> None:
    """The header line the person sees: "Updated at hh:mm from <call>"."""
    hb = _block(sheet, "header")
    if hb is None:
        return
    uk = str(sheet.get("language") or "").startswith("uk")
    text = (f"Оновлено о {at:%H:%M} з " if uk else f"Updated at {at:%H:%M} from ") + ", ".join(titles)
    hb["facts"] = [f for f in hb.get("facts") or [] if f.get("id") != UPDATED_ID]
    hb["facts"].insert(0, {"id": UPDATED_ID, "label": "Оновлено" if uk else "Updated", "text": text, "source_ids": src_ids or ["s-meeting"],
                           "locator": {}, "checked_at": checked, "status": "found", "origin": "model"})


UPDATED_ID = "f-header-updated"


ANSWER_KEYS = ("changed", "added", "dropped")
MAX_FAILS = 2                   # broken answers for one set of calls before the update stops trying (force retries)


def answer_of(text: str) -> Optional[dict]:
    """The model's patch, or None when the answer is not one (prose, or a JSON object cut off by the token limit: then
    the first object found is a nested fact without the patch's keys). A non-list value of a key counts as empty."""
    from . import prompt as PR
    ans = PR.as_json(text, want="changed")
    if not isinstance(ans, dict) or not any(k in ans for k in ANSWER_KEYS):
        return None
    for k in ANSWER_KEYS:
        if not isinstance(ans.get(k), list):
            ans[k] = []
    return ans


def _fails_path(base: str) -> Path:
    return CL.sidecar(base, ".sheet.sameday-fails.json")


def _fails(base: str, key: str) -> int:
    try:
        d = json.loads(_fails_path(base).read_text(encoding="utf-8"))
        return int(d.get("n") or 0) if d.get("key") == key else 0
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def _note_fail(base: str, key: str) -> None:
    try:
        p = _fails_path(base)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"key": key, "n": _fails(base, key) + 1}), encoding="utf-8")
    except OSError:
        pass


def _clear_fails(base: str) -> None:
    try:
        _fails_path(base).unlink()
    except OSError:
        pass


def _ledger(route: str, model: str, tokens: dict, usd: float, error: bool = False) -> None:
    """One line in <state>/spend-ledger.jsonl (job sheet-sameday): Settings > Usage counts it. No text."""
    st = os.environ.get("LT_AI_STATE")
    if not st:
        return
    try:
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": "sheet-sameday", "route": route, "model": model,
               "input": int(tokens.get("input") or 0), "output": int(tokens.get("output") or 0), "cache_read": 0,
               "cache_write": 0, "usd": round(usd, 6), "error": bool(error)}
        if os.environ.get("LT_CALL"):
            row["call"] = os.environ["LT_CALL"]
        with open(Path(st).with_name("spend-ledger.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001  the ledger never breaks an update
        pass


def _spent(asker, prompt_chars: Optional[int]) -> tuple:
    """(tokens, usd) of the request. An account route reports no price: its API equivalent on Sonnet. With nothing
    reported at all after an answer, the cap's estimate (prompt_chars), never 0; after an error with no tokens, 0
    (a missing key or CLI never shows spend that did not happen)."""
    tokens = dict(asker.tokens)
    usd = float(asker.usd or 0.0)
    if not usd and (tokens.get("input") or tokens.get("output")):
        from ..cost import cost_usd
        usd = cost_usd(PRICE_MODEL, int(tokens.get("input") or 0), 0, 0, 0, int(tokens.get("output") or 0)) or 0.0
    if not usd and prompt_chars:
        usd = worst_cost(prompt_chars)
    return tokens, usd


def run(req: dict, emit=None, responder: Optional[Callable[[str, str], str]] = None) -> dict:
    from . import build as B
    from . import derive as D
    from . import presets as P
    from . import readiness as R
    from . import schema as S
    from . import size as Z
    emit = emit or B.say
    t0 = time.time()
    base = os.path.expanduser(req.get("base") or "")
    if not base:
        return {"done": False, "error": "sameday needs base (the sheet's path without .sheet.json)", "code": 3}
    p_sheet = CL.sidecar(base, ".sheet.json")
    try:
        raw0 = p_sheet.read_text(encoding="utf-8")
        sheet = json.loads(raw0)
    except (OSError, ValueError):
        return {"done": False, "skipped": "no sheet"}
    try:
        saved = json.loads(CL.sidecar(base, ".sheet.request.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    r = dict(saved if isinstance(saved, dict) else {})
    r.update({k: v for k, v in req.items() if v not in (None, "")})
    now = wall(req.get("now")) or _dt.datetime.now()
    start = wall((sheet.get("meeting_ref") or {}).get("start"))
    if start is None:
        return {"done": False, "skipped": "the sheet has no start time"}
    left = (start - now).total_seconds() / 60
    if not req.get("force") and not (0 < left <= WINDOW_MIN):
        return {"done": False, "skipped": "only in the hour before the call", "minutes_left": int(left)}
    live = os.path.expanduser(r.get("live") or "") or str(CL.live_folder(Path(base)))
    from .. import client_scope as CS
    r = CS.with_scope(r)                  # PB-70: another client's calls never reach this client's sheet
    calls = newer_calls(sheet, live, r.get("_client_scope"))
    lessons = lessons_for(live, sheet, [c for c in calls if c["rehearsal"]], now, meeting_titles(r, base, sheet))
    lesson_keys = {str(e.get("call") or "").split(".")[0] for e in lessons}
    calls = [c for c in calls if not c["rehearsal"] or c["key"] in lesson_keys]   # a rehearsal brings its lessons only
    if not calls:
        return {"done": False, "skipped": "nothing new since the sheet was built"}
    notes = gather_notes(calls)
    calls = [c for c in calls if c["rehearsal"] or c["key"] in notes]
    if not calls:
        return {"done": False, "skipped": "the newer calls have no notes yet"}
    lang = call_language.language_name(sheet.get("language"))      # PB-381: the sheet's own language, any of the list
    system = SYSTEM.replace("{LANG}", lang)
    user = fit_budget(sheet, calls, lessons, notes, system)
    calls = [c for c in calls if c["rehearsal"] or c["key"] in notes]
    # the broken-answer count is per set of calls and per sheet state: a Refresh (new refreshed_at) starts it again
    fail_key = ",".join(sorted(c["key"] for c in calls)) + "|" + str(sheet.get("refreshed_at") or sheet.get("built_at") or "")
    if not req.get("force") and _fails(base, fail_key) >= MAX_FAILS:
        return {"done": False, "skipped": "the update failed twice for these calls (a broken answer or an AI error); a Refresh or force retries"}
    emit(progress=0.2, stage="model", calls=len(calls))
    route = r.get("route") or sheet.get("route") or "code"
    # Claude: Sonnet, whatever model built the sheet (the update is small; the cap is set for Sonnet), on the chosen
    # route and on a Claude route the chain falls back to
    sonnet = {"code": "sonnet", "api": PRICE_MODEL}.get(Z.route_key(route))
    if sonnet:
        r["model"] = req.get("model") or sonnet
    r["models"] = dict(r.get("models") or {}, code="sonnet", api=PRICE_MODEL)
    asker = B.Asker(route, r, responder)
    try:
        text = asker.ask(system, user, OUT_TOKENS)
    except Exception as e:  # noqa: BLE001
        # an empty answer, a route error or a timeout may come after a paid request: logged and counted as a failure
        tokens, usd = _spent(asker, None)
        _ledger(asker.route, asker.model or "", tokens, usd, error=True)
        _note_fail(base, fail_key)
        return {"done": False, "error": str(e)[:300], "code": 5, "route": asker.route, "cost_usd": round(usd, 4)}
    tokens, usd = _spent(asker, None if responder is not None else len(system) + len(user))
    ans = answer_of(text)
    if ans is None:
        # a cut-off or non-JSON answer is never an update: nothing is written, the calls stay to be applied
        _ledger(asker.route, asker.model or "", tokens, usd, error=True)
        _note_fail(base, fail_key)
        return {"done": False, "error": "the model's answer was not a sheet update (cut off or not JSON)", "code": 5,
                "route": asker.route, "cost_usd": round(usd, 4)}
    old = copy.deepcopy(sheet)
    checked = B.now_iso()
    # the newer calls as sources of the sheet
    srcs = sheet.setdefault("sources", [])
    nmax = max([int(s.get("n") or 0) for s in srcs] or [0])
    src_of: Dict[str, str] = {}
    for c in calls:
        sid = "s-sd-" + re.sub(r"[^a-z0-9]+", "-", c["key"].lower())[:60]
        src_of[c["key"]] = sid
        if any(s.get("id") == sid for s in srcs):
            continue
        nmax += 1
        row = {"id": sid, "n": nmax, "type": "prev_call", "access": "ok", "used": "full", "auto": True,
               "title": f"Same-day call: {c['title']} ({c['start']:%H:%M})" + (" (coach's lessons only)" if c["rehearsal"] else ""),
               "why": ["same project, same day, after the sheet was built"]}
        if not c["rehearsal"]:
            row["path"] = c["notes"]
        else:
            row["path"] = str(Path(live) / "rehearsal-lessons.jsonl")
        srcs.append(row)
    d = apply_patch(sheet, ans, calls, src_of, checked)
    titles = {c["key"]: c["title"] for c in calls}
    # the planned length comes from a real call only: never a rehearsal's, never a guess when only a rehearsal is new
    pk = str(ans.get("planned_from") or "")
    real_titles = {c["key"]: c["title"] for c in calls if not c["rehearsal"]}
    planned_from = real_titles.get(pk) or ("" if pk in titles or any(c["rehearsal"] for c in calls)
                                           else next(iter(real_titles.values()), ""))
    minutes = set_planned(sheet, ans.get("planned_minutes"), planned_from, checked) \
        if ans.get("planned_minutes") and planned_from else None
    rm = _rm()
    scrubbed, scrub_gone = scrub_drops(sheet, rm.drops(lessons), checked)
    for fid in scrubbed:
        if fid not in d["changed"] and fid not in d["new"]:
            d["changed"].append(fid)
    for fid in scrub_gone:
        for k in ("changed", "new"):
            if fid in d[k]:
                d[k].remove(fid)
        d["gone"].append(fid)
    n_false = B.drop_false_access_claims(sheet.get("blocks") or [], sheet.get("sources") or [])
    mark_updated(sheet, now, [c["title"] for c in calls], list(src_of.values()), checked)
    sheet["refreshed_at"] = checked
    sheet["same_day"] = {"at": checked, "calls": [{"key": c["key"], "title": c["title"], "rehearsal": c["rehearsal"]}
                                                 for c in calls] + list((old.get("same_day") or {}).get("calls") or []),
                         "changed": len(d["changed"]), "new": len(d["new"]), "gone": len(d["gone"]),
                         "planned_minutes": minutes, "route": asker.route, "model": asker.model or "",
                         "tokens": tokens, "cost_usd": round(usd, 4)}
    sheet["diff"] = {"new": d["new"], "changed": d["changed"], "gone": d["gone"]}
    n = B.next_version(base)
    sheet.setdefault("versions", []).append({"n": n, "built_at": checked, "route": asker.route, "model": asker.model or "",
                                             "note": "same-day update"})
    rules = P.load_rules()
    dropped = (old.get("readiness") or {}).get("dropped") or []
    sheet["readiness"] = {"dropped": dropped}
    R.apply(sheet, rules, now.date().isoformat(), r.get("settings") or {}, r.get("app_root"))
    errs = S.validate(sheet, P.method_names(rules))
    if errs:
        _ledger(asker.route, asker.model or "", tokens, usd, error=True)
        _note_fail(base, fail_key)
        return {"done": False, "error": "the updated sheet is invalid", "errors": errs[:20], "code": 1,
                "cost_usd": round(usd, 4)}
    try:
        changed_meanwhile = p_sheet.read_text(encoding="utf-8") != raw0
    except OSError:
        changed_meanwhile = True
    if changed_meanwhile:
        # an edit or a build landed while the model answered: never written over; the next tick tries again
        _ledger(asker.route, asker.model or "", tokens, usd)
        return {"done": False, "skipped": "the sheet changed during the update", "cost_usd": round(usd, 4)}
    B._write_json(str(CL.sidecar(base, f".sheet.v{n}.json")), sheet)
    B._write_json(str(p_sheet), sheet)
    p_md = CL.sidecar(base, ".sheet.md")
    p_md.parent.mkdir(parents=True, exist_ok=True)
    p_md.write_text(D.render_md(sheet), encoding="utf-8")
    written = D.derive(sheet, base)
    try:
        CL.sidecar(base, B.REUSE_SUFFIX).unlink()      # a later plain Prepare never returns the sheet before this
    except OSError:
        pass
    p_rep = CL.sidecar(base, ".sheet.sources.json")
    try:
        rep = json.loads(p_rep.read_text(encoding="utf-8"))
        if isinstance(rep, dict):
            rep.setdefault("notes", []).append(
                "Same-day update at {:%H:%M} from {} call(s): {} changed, {} new, {} dropped; {:.4f} USD ({} in, {} out tokens)."
                .format(now, len(calls), len(d["changed"]), len(d["new"]), len(d["gone"]), usd,
                        tokens.get("input", 0), tokens.get("output", 0)))
            B._write_json(str(p_rep), rep)
    except (OSError, ValueError):
        pass
    _ledger(asker.route, asker.model or "", tokens, usd)
    _clear_fails(base)
    res = {"done": True, "sheet": str(p_sheet), "version": n, "readiness": sheet["readiness"]["state"],
           "updated_from": [c["title"] for c in calls], "changed": len(d["changed"]), "new": len(d["new"]),
           "gone": len(d["gone"]), "planned_minutes": minutes, "route": asker.route, "model": asker.model or "",
           "tokens": tokens, "cost_usd": round(usd, 4), "duration_s": int(time.time() - t0), "derived": written}
    if n_false:
        res["notes"] = [f"{n_false} fact(s) said files could not be read while every source was readable: dropped."]
    emit(progress=1.0, stage="done")
    return res
