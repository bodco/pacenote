"""PB-256 (call review 11.12): the notes checked against the transcript, by code, after the model wrote them.

- header(): the title, date, time, length and participants of the notes come from the transcript and the Meeting Sheet,
  never from the model ("1 hour 28 minutes" for an 85-minute call).
- is_internal(): an internal call is one whose invite has no external attendee (the Meeting Sheet's participants: none
  on their side, or the audience set to team). Its notes follow the owner's language rule (INTERNAL_LANGUAGE).
- verify(): every item of ### Decisions and ### Action items of the Meeting notes is looked up in the transcript by the
  quote the model gave for it under ### Evidence (the same request); an item whose quote is not there leaves the lists
  for ### Unclear, a found one takes the time of its transcript line, one without an evidence line is kept. Items then
  lose their duplicates (same owner, similar words and numbers), status statements ("the fix is live"), relative due dates (turned into
  YYYY-MM-DD from the call date, or left out) and owners that are no person ("Speaker 2", or a company the evidence
  marks so): those become "us" or "them". A name heard on the call stays.
- drop_full_lists(): once the Meeting notes are written, the full notes lose their own ## Decisions and ## Action items,
  so the notes file has one of each.
Nothing here talks to the network or prints transcript text."""
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

INTERNAL_LANGUAGE = "uk"          # owner rule: internal notes, analyses and handoffs in Ukrainian (rules/notes.yaml)
EVIDENCE_HEAD = "### Evidence"
CLIENT_RECAP_HEAD = "### Client recap"
TERMS_HEAD = "### Agreement terms"           # callnotes.TERMS_HEAD (PB-153), numbered by the action items

WORDS = {
    "en": {"date": "Date and time", "length": "length", "people": "Participants", "ours": "ours", "theirs": "theirs",
           "h": "h", "min": "min", "us": "us", "them": "them", "unclear_head": "### Unclear",
           "not_found": "Not found in the transcript, left out of {what}: {text}",
           "decisions": "Decisions", "actions": "Action items"},
    "uk": {"date": "Дата і час", "length": "тривалість", "people": "Учасники", "ours": "наші", "theirs": "їхні",
           "h": "год", "min": "хв", "us": "ми", "them": "вони", "unclear_head": "### Unclear",
           "not_found": "Не знайдено в транскрипті, прибрано з {what}: {text}",
           "decisions": "Decisions", "actions": "Action items"},
}

_LINE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]\s+([^:(\[]+?)(?:\s*\[S\d+\])?(?:\s*\([\w+-]+\))?:\s*(.*)$")
_STARTED = re.compile(r"^---\s*(?:call started|дзвінок почався)\s+(\d\d:\d\d:\d\d)\s*---", re.M | re.I)
_START_HEAD = re.compile(r"^- (?:Start|Початок):\s*(\d{4}-\d\d-\d\d)", re.M)
_TIME = re.compile(r"^\[(\d{1,2}:\d\d(?::\d\d)?)\]\s*")
GENERIC = re.compile(r"^(?:speaker|спікер|мовець|говорець|participant|учасник|other|інший|співрозмовник|unknown|невідомо|s)"
                     r"\s*\d*$", re.I)
PM_WORDS = {"я", "me", "pm", "ми", "us", "we", "вони", "them", "they", "наші", "ours", "theirs", "їхні"}


def _w(lang: str) -> dict:
    return WORDS["uk" if lang == "uk" else "en"]


def _secs(h: str, m: str, s: str) -> int:
    return int(h) * 3600 + int(m) * 60 + int(s)


def _hms(n: int) -> str:
    n %= 86400
    return "%02d:%02d:%02d" % (n // 3600, n // 60 % 60, n % 60)


def call_date(md, text: str = "") -> Optional[_dt.date]:
    """The call day: the transcript header's Start, else the file name's YYYY-MM-DD."""
    m = _START_HEAD.search(text or "") or re.match(r"^(\d{4}-\d\d-\d\d)", Path(str(md)).name)
    try:
        return _dt.date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def lines(text: str) -> List[dict]:
    """The transcript's spoken lines: time (seconds from the first line, a call past midnight keeps counting), the
    time as written, the speaker and the words."""
    out, first, day = [], None, 0
    for raw in (text or "").splitlines():
        m = _LINE.match(raw.strip())
        if not m:
            continue
        s = _secs(*m.group(1, 2, 3))
        if first is None:
            first = s
        if s + day < first - 12 * 3600:    # the clock went past midnight
            day += 86400
        out.append({"s": s + day, "t": "%s:%s:%s" % m.group(1, 2, 3), "who": m.group(4).strip(), "text": m.group(5)})
    return out


def speakers(text: str) -> List[str]:
    """The named speakers of the transcript, in the order they first speak ("Speaker 2" and the channel names out)."""
    seen: List[str] = []
    for ln in lines(text):
        w = ln["who"]
        if w and not GENERIC.match(w) and w.lower() not in PM_WORDS and w not in seen:
            seen.append(w)
    return seen


def sheet_of(md) -> Optional[dict]:
    """The call's Meeting Sheet (as the notes' sheet check finds it), None when there is none."""
    try:
        from .sheet import aftercheck
        base = Path(str(md))
        for tail in (".named.md", ".app.md"):
            if base.name.endswith(tail):
                base = base.with_name(base.name[:-len(tail)] + ".md")
        for cand in (Path(str(md)), base):
            s = aftercheck.load(aftercheck.sheet_for(cand))
            if isinstance(s, dict):
                return s
    except Exception:  # noqa: BLE001  no sheet: no participants and not internal
        return None
    return None


def participants(sheet: Optional[dict]) -> Dict[str, List[str]]:
    p = (sheet or {}).get("participants") or {}
    out = {}
    for side in ("ours", "theirs"):
        out[side] = [str(x.get("name") or "").strip() for x in p.get(side) or [] if isinstance(x, dict)
                     and str(x.get("name") or "").strip() and str(x.get("name")).strip().lower() not in ("you", "ви", "я")]
    return out


def is_internal(sheet: Optional[dict]) -> bool:
    """Owner decision (PB-256): an internal call has no external attendee in the invite or the Sheet. The Sheet's
    audience set to team, or an invite (the sheet's event) with nobody on their side. No sheet: not known, not internal."""
    if not isinstance(sheet, dict):
        return False
    if str(sheet.get("audience") or "").lower() == "team":
        return True
    p = sheet.get("participants")
    return (isinstance(p, dict) and isinstance(p.get("theirs"), list) and not p["theirs"]
            and bool((sheet.get("meeting_ref") or {}).get("event_id")))


def header(md, text: str, title: str, lang: str, sheet: Optional[dict] = None, aliases: List[str] = ()) -> str:
    """The notes' first lines, by code: the title, the date with the start and end time and the length (from the
    "call started" mark, else the first line, to the last line), and the participants by side (the Sheet's, else the
    named speakers of the transcript)."""
    W = _w(lang)
    ls = lines(text)
    out = [f"# Call notes: {title}"]
    d = call_date(md, text)
    if ls:
        first = ls[0]["s"]
        st = _STARTED.search(text or "")
        start = _secs(*st.group(1).split(":")) if st else min(x["s"] for x in ls)
        if start < first - 12 * 3600:
            start += 86400
        end = max(x["s"] for x in ls)
        mins = max(0, round((end - start) / 60))
        span = (f"{mins // 60} {W['h']} {mins % 60} {W['min']}" if mins >= 60 else f"{mins} {W['min']}")
        out.append(f"**{W['date']}:** {d.isoformat() + ', ' if d else ''}{_hms(start)} - {_hms(end)} ({W['length']} {span})")
    elif d:
        out.append(f"**{W['date']}:** {d.isoformat()}")
    p = participants(sheet)
    heard = [s for s in speakers(text) if not any(_same_name(s, x) for x in p["ours"] + p["theirs"] + list(aliases))]
    if p["ours"] or p["theirs"]:
        sides = [f"{W['ours']}: {', '.join(p['ours'])}" if p["ours"] else "",
                 f"{W['theirs']}: {', '.join(p['theirs'] + heard)}" if p["theirs"] or heard else ""]
        out.append(f"**{W['people']}:** " + "; ".join(x for x in sides if x))
    elif heard:
        out.append(f"**{W['people']}:** " + ", ".join(heard))
    return "\n".join(out) + "\n"


def with_header(notes: str, head: str) -> str:
    """The model's answer without anything above its first "## " heading, under the code's header."""
    ls = notes.split("\n")
    at = next((i for i, l in enumerate(ls) if l.startswith("## ")), None)
    body = "\n".join(ls[at:]) if at is not None else notes.strip()
    return head + "\n" + body.lstrip("\n")


def drop_full_lists(notes: str) -> str:
    """The full notes' ## Decisions and ## Action items go once the Meeting notes hold theirs (### Decisions, ###
    Action items): one of each in the file. Without a Meeting notes section nothing changes."""
    from .callnotes import meeting_text
    sec = meeting_text(notes).split("\n")
    has = {h for h in ("## decisions", "## action items") if _item_lines(sec, "#" + h)}   # only lists it really holds
    if not has:
        return notes
    ls, out, skip = notes.split("\n"), [], False
    for l in ls:
        if l.startswith("## ") or l.startswith("Coverage: "):
            skip = l.strip().lower().rstrip(":") in has
        if not skip:
            out.append(l)
    return "\n".join(out)


# ---------------------------------------------------------------- the verification pass
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(s or "").lower())).strip()


def _same_name(a: str, b: str) -> bool:
    """The same person by the first name, spelling aside ("Anastasiia L." and "Anastasia Lemeshko")."""
    x = [w for w in _norm(a).split() if len(w) > 1]
    y = [w for w in _norm(b).split() if len(w) > 1]
    return bool(x and y) and (x[0] == y[0] or (min(len(x[0]), len(y[0])) >= 5 and x[0][:5] == y[0][:5]))


def _same(a: str, b: str, share: float = 0.6) -> bool:
    """The same item said twice: similar words (commitments.similar) and the same numbers ("item 5" is not "item 8")."""
    from .commitments import similar
    return similar(a, b, share) and sorted(re.findall(r"\d+", a)) == sorted(re.findall(r"\d+", b))


def take_evidence(section: str) -> Tuple[str, Dict[Tuple[str, int], dict], bool]:
    """(the section without ### Evidence, {(list, n): evidence}, whether the section had the heading)."""
    out, keep, on, seen = {}, [], False, False
    for l in section.split("\n"):
        s = l.strip()
        if s.startswith("#"):
            on = s.lower().rstrip(":") == EVIDENCE_HEAD.lower()
            if on:
                seen = True
                continue
        if not on:
            keep.append(l)
            continue
        body = re.sub(r"^[-*•]\s+", "", s)
        try:
            o = json.loads(body[body.find("{"):body.rfind("}") + 1])
            k = (str(o.get("list") or "").lower()[:6], int(o.get("n") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
        if k[0] in ("decisi", "action") and k[1] >= 1:
            out[("decision" if k[0] == "decisi" else "action", k[1])] = o
    return "\n".join(keep), out, seen


def find_quote(quote: str, ls: List[dict], near: Optional[int] = None) -> Optional[int]:
    """The index of the transcript line the quote was said on (it may run over the next line or two), the one nearest
    to `near` (seconds) when it was said more than once; None when it is not there. Case, punctuation and spaces aside;
    a quote of at least 4 words of which 80% are on the same 1-3 lines counts (speech recognition differs a little)."""
    q = _norm(quote)
    if len(q) < 8:
        return None
    norm = [_norm(x["text"]) for x in ls]
    qw = [w for w in q.split() if len(w) > 2]
    hits = []
    for i in range(len(ls)):
        win = " ".join(norm[i:i + 3])
        if q in win:
            hits.append(i)
        elif len(qw) >= 4:
            have = set(win.split())
            if sum(w in have for w in qw) >= 0.8 * len(qw) and any(w in norm[i].split() for w in qw):
                hits.append(i)
    if not hits:
        return None
    if near is None:
        return hits[0]
    return min(hits, key=lambda i: abs(ls[i]["s"] - near))


WEEKDAYS = (("monday", "понеділ"), ("tuesday", "вівтор"), ("wednesday", "серед"), ("thursday", "четвер"),
            ("friday", "п'ятниц", "п’ятниц", "пятниц"), ("saturday", "субот"), ("sunday", "неділ"))
# words that need the call day to be a date ("end of January" or "after the estimate" do not)
RELATIVE = re.compile(r"\b(?:today|tonight|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                      r"(?:next|this|coming) (?:week|month)|end of (?:the |this |next )?(?:day|week|month)|eod|eow|"
                      r"in \w+ (?:days?|weeks?)|сьогодні|завтра|післязавтра|понеділ\w*|вівтор\w*|серед\w*|четвер\w*|"
                      r"п['’]?ятниц\w*|субот\w*|неділ\w*|наступн\w* (?:тижн\w*|тиждень|місяц\w*)|"
                      r"(?:цього|цей) (?:тижн\w*|тиждень|місяц\w*)|кін\w* (?:дня|тижн\w*|місяц\w*)|через \w+ (?:дн\w*|тижн\w*))\b", re.I)


def to_iso(due: str, day: Optional[_dt.date]) -> str:
    """A said due as YYYY-MM-DD from the call day: an ISO date as it is, today, tomorrow, the day after tomorrow, a
    weekday (its next one after the call day, the same day counts only as "today"), next week (its Monday), the end of
    the week (Friday) or of the month; "" when it is none of these."""
    s = str(due or "").strip().lower()
    m = re.search(r"\b(\d{4}-\d\d-\d\d)\b", s)
    if m:
        try:
            return _dt.date.fromisoformat(m.group(1)).isoformat()
        except ValueError:
            return ""
    if day is None or not s:
        return ""
    if re.search(r"day after tomorrow|післязавтра", s):
        return (day + _dt.timedelta(2)).isoformat()
    if re.search(r"\btomorrow\b|\bзавтра", s):
        return (day + _dt.timedelta(1)).isoformat()
    if re.search(r"\btoday\b|\btonight\b|\beod\b|сьогодні|до кінця дня|end of (?:the )?day", s):
        return day.isoformat()
    if re.search(r"end of (?:the )?month|кін\w* місяц", s):
        nxt = (day.replace(day=28) + _dt.timedelta(4))
        return (nxt - _dt.timedelta(nxt.day)).isoformat()
    if re.search(r"end of (?:the |this )?week|\beow\b|кін\w* (?:цього )?тижн", s):
        return (day + _dt.timedelta((4 - day.weekday()) % 7)).isoformat()
    if re.search(r"next week|наступн\w* тижн|наступного тижня", s) and not any(w in s for ws in WEEKDAYS for w in ws):
        return (day + _dt.timedelta(7 - day.weekday())).isoformat()
    for wd, names in enumerate(WEEKDAYS):
        if any(n in s for n in names):
            if re.search(r"next week|наступн\w* тижн", s):      # "Tuesday next week": that day of the next week
                return (day + _dt.timedelta(7 - day.weekday() + wd)).isoformat()
            return (day + _dt.timedelta((wd - day.weekday()) % 7 or 7)).isoformat()
    return ""


def is_relative(due: str) -> bool:
    """A due that names a day by words ("tomorrow", "next week", "у п'ятницю"), not a YYYY-MM-DD date."""
    s = str(due or "").strip()
    return bool(s) and not re.fullmatch(r"\d{4}-\d\d-\d\d", s) and bool(RELATIVE.search(s))


def _bounds(ls: List[str], head: str) -> Tuple[Optional[int], int]:
    at = next((i for i, l in enumerate(ls) if l.strip().lower().rstrip(":") == head.lower()), None)
    if at is None:
        return None, at or 0
    end = next((i for i in range(at + 1, len(ls)) if ls[i].lstrip().startswith("#")), len(ls))
    return at, end


def _item_lines(ls: List[str], head: str) -> List[int]:
    at, end = _bounds(ls, head)
    if at is None:
        return []
    return [i for i in range(at + 1, end) if ls[i].strip() and re.match(r"^\s*[-*•]\s+", ls[i])]


def _owner_ok(owner: str, e: dict) -> bool:
    """A person of the call: not empty, not a speaker label ("Speaker 2", "S1", a channel name) and not what the
    model's evidence marks as no person (a company, a team, a product). A name heard on the call stays as it is."""
    o = owner.strip()
    if not o or GENERIC.match(o) or re.search(r"\bspeaker\s*\d|\bспікер\s*\d|\bS\d\b", o, re.I):
        return False
    return e.get("person") is not False


def verify(section: str, transcript: str, md=None, lang: str = "en", aliases: List[str] = (),
           sheet: Optional[dict] = None) -> Tuple[str, dict]:
    """The verification pass over one ## Meeting notes section (see the module text). Returns the section and the
    counts {decisions, actions, not_found, duplicates, status, dates, owners} for notes.log (numbers only)."""
    from .commitments import notes_task, similar
    W = _w(lang)
    section, ev, has_ev = take_evidence(section)
    ls_t = lines(transcript)
    day = call_date(md or "", transcript)
    pm = [a for a in aliases if a.strip()]
    pm_who = {"я", "me", "pm"} | {a.lower() for a in pm}
    ls = section.split("\n")
    stats = {"decisions": 0, "actions": 0, "not_found": 0, "unchecked": 0, "duplicates": 0, "status": 0, "dates": 0,
             "owners": 0}
    unclear: List[str] = []
    drop = set()
    seen_actions: List[Tuple[str, str, Optional[int]]] = []
    seen_decisions: List[Tuple[str, Optional[int]]] = []
    amap: Dict[int, int] = {}          # action item number before the check -> after it (### Agreement terms follow)
    for kind, head in (("decision", "### Decisions"), ("action", "### Action items")):
        for n, i in enumerate(_item_lines(ls, head), 1):
            raw = ls[i]
            body = re.sub(r"^\s*[-*•]\s+", "", raw).strip()
            tm = _TIME.match(body)
            t, text = (tm.group(1), body[tm.end():].strip()) if tm else ("", body)
            e = ev.get((kind, n)) or {}
            near = None
            src = e.get("t") or t
            m2 = re.match(r"^(\d{1,2}):(\d\d)(?::(\d\d))?$", str(src or ""))
            if m2 and ls_t:
                near = _secs(m2.group(1), m2.group(2), m2.group(3) or "0")
                if near < ls_t[0]["s"] - 12 * 3600:
                    near += 86400
            at = find_quote(str(e.get("quote") or ""), ls_t, near) if e else None
            if not e:
                stats["unchecked"] += 1        # no evidence line (an older or cut answer): kept, not judged
            elif at is None:
                stats["not_found"] += 1
                drop.add(i)
                unclear.append(("[" + t + "] " if t else "") + W["not_found"].format(
                    what=W["decisions" if kind == "decision" else "actions"], text=text))
                continue
            if at is not None:
                t = ls_t[at]["t"]
            if kind == "decision":
                if any(_same(text, x, 0.7) for x, _ in seen_decisions):
                    stats["duplicates"] += 1
                    drop.add(i)
                    continue
                seen_decisions.append((text, at))
                stats["decisions"] += 1
                ls[i] = f"- [{t}] {text}" if t else f"- {text}"
                continue
            if e.get("status") is True:
                stats["status"] += 1
                drop.add(i)
                continue
            tk = notes_task(text)
            owner, what, due = tk["owner"], tk["what"], tk["due"]
            if (owner or has_ev) and not _owner_ok(owner, e):   # no **Owner** in an answer without ### Evidence: kept as written
                side = str(e.get("side") or "").lower()
                if side not in ("us", "them"):
                    line = ls_t[at] if at is not None else _line_at(ls_t, t)
                    side = "us" if line and (line["who"].lower() in pm_who or any(_same_name(line["who"], a) for a in pm)) else "them"
                owner = W[side]
                stats["owners"] += 1
            iso = to_iso(due, day) or (str(e.get("due") or "") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(e.get("due") or "")) else "")
            if iso:
                stats["dates"] += int(iso != due.strip())
                due = iso
            elif is_relative(due):
                stats["dates"] += 1
                due = ""
            dup = next((k for k, (o, w, a) in enumerate(seen_actions) if o.lower() == owner.lower() and _same(w, what)), None)
            if dup is not None:
                stats["duplicates"] += 1
                drop.add(i)
                continue
            seen_actions.append((owner, what, at))
            stats["actions"] += 1
            amap[n] = stats["actions"]
            ls[i] = (f"- [{t}] " if t else "- ") + (f"**{owner}**: " if owner else "") + what + (f" (due: {due})" if due else "")
    t_at, t_end = _bounds(ls, TERMS_HEAD)
    if t_at is not None and drop:
        for k in range(t_at + 1, t_end):
            body = re.sub(r"^[-*•]\s+", "", ls[k].strip())
            try:
                o = json.loads(body[body.find("{"):body.rfind("}") + 1])
                o["n"] = amap[int(o.get("n") or 0)]
                ls[k] = "- " + json.dumps(o, ensure_ascii=False)
            except (ValueError, TypeError, AttributeError, KeyError):
                if ls[k].strip():
                    drop.add(k)
    out = [l for k, l in enumerate(ls) if k not in drop]
    if unclear:
        at, end = _bounds(out, W["unclear_head"])
        add = ["- " + x for x in unclear]
        if at is None:
            out = out + [W["unclear_head"]] + add
        else:
            while end > at + 1 and not out[end - 1].strip():
                end -= 1
            out = out[:end] + add + out[end:]
    return "\n".join(out), stats


def _line_at(ls: List[dict], t: str) -> Optional[dict]:
    m = re.match(r"^(\d{1,2}):(\d\d)(?::(\d\d))?$", t or "")
    if not m or not ls:
        return None
    s = _secs(m.group(1), m.group(2), m.group(3) or "0")
    return min(ls, key=lambda x: abs(x["s"] % 86400 - s))


def counts(section: str, md=None, transcript: str = "") -> dict:
    """For the replay of the review: duplicates (same owner, similar words), relative dates and "Speaker N" owners in
    the Action items of one Meeting notes section. Numbers only."""
    from .commitments import notes_task, similar
    ls = section.split("\n")
    acts = [notes_task(_TIME.sub("", re.sub(r"^\s*[-*•]\s+", "", ls[i]).strip())) for i in _item_lines(ls, "### Action items")]
    dup = sum(1 for k, a in enumerate(acts) if any(b["owner"].lower() == a["owner"].lower() and similar(a["what"], b["what"])
                                                    for b in acts[:k]))
    rel = sum(1 for a in acts if is_relative(a["due"]))
    other = sum(1 for a in acts if a["due"].strip() and not re.fullmatch(r"\d{4}-\d\d-\d\d", a["due"].strip()))
    spk = sum(1 for a in acts if not a["owner"].strip() or GENERIC.match(a["owner"].strip())
              or re.search(r"\bspeaker\s*\d|\bспікер\s*\d", a["owner"], re.I))
    return {"actions": len(acts), "decisions": len(_item_lines(ls, "### Decisions")), "duplicates": dup,
            "relative_dates": rel, "non_iso_dues": other, "speaker_owners": spk,
            "decisions_sections": section.count("\n### Decisions"), "actions_sections": section.count("\n### Action items")}
