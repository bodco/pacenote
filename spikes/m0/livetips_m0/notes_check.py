"""PB-256 (call review 11.12): the notes checked against the transcript, by code, after the model wrote them.

- header(): the title, date, time, length and participants of the notes come from the transcript and the Meeting Sheet,
  never from the model ("1 hour 28 minutes" for an 85-minute call).
- is_internal(): an internal call is one whose invite has no external attendee (the Meeting Sheet's participants: none
  on their side, or the audience set to team). Its notes follow the owner's language rule (INTERNAL_LANGUAGE).
- verify(): every item of ### Decisions and ### Action items of the Meeting notes is looked up in the transcript by the
  quote the model gave for it under ### Evidence (the same request); an item whose quote is not there leaves the lists
  for ### Unclear, a found one takes the time of its transcript line; one without an evidence line leaves for ### Unclear
  too, also when the answer has no ### Evidence at all (fix round 5: fail-closed, make_meeting asks once more first).
  Fix round 6: a repeated list heading joins the first one before the check (merge_lists), as parse_meeting reads it.
  clean() is the same clean-up without the quote check, only for notes already saved. Items then
  lose their duplicates (same owner, similar words and numbers), status statements ("the fix is live"), relative due dates (turned into
  YYYY-MM-DD from the call date; fix round 6: a due that is then no date by itself leaves the item for ### Unclear,
  whatever its words) and owners that are no person ("Speaker 2", or a company the evidence
  marks so): those become "us" or "them". A name heard on the call stays.
- drop_full_lists(): once the Meeting notes are written, the full notes lose their own ## Decisions and ## Action items,
  so the notes file has one of each (also when the check left a Meeting list empty: the unchecked full list never
  stands in for it; only a Meeting notes answer without that heading keeps the full one). A relative day in an item's text ("send it tomorrow") becomes its due date too.
Nothing here talks to the network or prints transcript text."""
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .agreement import WEEKDAYS as _WDAYS, _WD     # whole weekday words, never a prefix ("серед", "четвертий")
from .commitments import SPEAKER_OWNER

INTERNAL_LANGUAGE = "uk"          # owner rule: internal notes, analyses and handoffs in Ukrainian (rules/notes.yaml)
EVIDENCE_HEAD = "### Evidence"
CLIENT_RECAP_HEAD = "### Client recap"
TERMS_HEAD = "### Agreement terms"           # callnotes.TERMS_HEAD (PB-153), numbered by the action items
REGISTER_HEAD = "### Decision register"      # callnotes.REGISTER_HEAD (PB-127), numbered by the decisions
# fix round 4: a due said as a time of the call day ("now", "ASAP", "this afternoon", "зараз", "під вечір"), lowercase
SAME_DAY = re.compile(r"(?<!from )\bnow\b|\basap\b|right away|immediately|\bthis (?:morning|afternoon|evening)\b|\btonight\b"
                      r"|(?<!\w)(?:зараз|одразу|відразу|негайно|терміново|ввечері|увечері)(?!\w)|під вечір|до вечора")

WORDS = {
    "en": {"date": "Date and time", "length": "length", "people": "Participants", "ours": "ours", "theirs": "theirs",
           "h": "h", "min": "min", "us": "us", "them": "them", "unclear_head": "### Unclear",
           "not_found": "Not found in the transcript, left out of {what}: {text}",
           "no_quote": "No quote from the transcript given, left out of {what}: {text}",
           "undated": "Due \"{due}\" is no date, left out of the item: {text}",
           "decisions": "Decisions", "actions": "Action items"},
    "uk": {"date": "Дата і час", "length": "тривалість", "people": "Учасники", "ours": "наші", "theirs": "їхні",
           "h": "год", "min": "хв", "us": "ми", "them": "вони", "unclear_head": "### Unclear",
           "not_found": "Не знайдено в транскрипті, прибрано з {what}: {text}",
           "no_quote": "Немає цитати з транскрипту, прибрано з {what}: {text}",
           "undated": "Термін без дати \"{due}\", прибрано з пункту: {text}",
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


def drop_block(section: str, head: str) -> str:
    """The section without one ### block (its heading and lines up to the next heading)."""
    ls = section.split("\n")
    at, end = _bounds(ls, head)
    return section if at is None else "\n".join(ls[:at] + ls[end:])


def drop_full_lists(notes: str) -> str:
    """The full notes' ## Decisions and ## Action items go once the Meeting notes hold theirs (### Decisions, ###
    Action items): one of each in the file. Without a Meeting notes section nothing changes."""
    from .callnotes import meeting_text
    sec = meeting_text(notes).split("\n")
    # fix round 2: both lists go once the Meeting notes have either list heading, even with every item checked out of
    # it; an answer with neither (empty, cut, refused) keeps the full lists, so nothing is lost
    if not any(_bounds(sec, h)[0] is not None for h in ("### decisions", "### action items")):
        return notes
    has = {"## decisions", "## action items"}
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
    """The same person by the first name, spelling aside ("Mike T." and "Mike Turner")."""
    x = [w for w in _norm(a).split() if len(w) > 1]
    y = [w for w in _norm(b).split() if len(w) > 1]
    return bool(x and y) and (x[0] == y[0] or (min(len(x[0]), len(y[0])) >= 5 and x[0][:5] == y[0][:5]))


def _same(a: str, b: str, share: float = 0.6) -> bool:
    """The same item said twice: similar words (commitments.similar) and the same numbers ("item 5" is not "item 8")."""
    from .commitments import similar
    return similar(a, b, share) and sorted(re.findall(r"\d+", a)) == sorted(re.findall(r"\d+", b))


_EV_BOLD = re.compile(r"^\*\*\s*evidence\s*:?\s*\*\*\s*:?$", re.I)
_EV_HEAD = re.compile(r"^(?:#{2,4}\s*evidence\s*:?|\*\*\s*evidence\s*:?\s*\*\*\s*:?)$", re.I)


def take_evidence(section: str) -> Tuple[str, Dict[Tuple[str, int], dict], bool]:
    """(the section without ### Evidence, {(list, n): evidence}, whether the section had the heading)."""
    out, keep, on, seen = {}, [], False, False
    for l in section.split("\n"):
        s = l.strip()
        if s.startswith("#") or _EV_BOLD.match(s):     # fix round 5: "## Evidence", "**Evidence:**" too
            on = bool(_EV_HEAD.match(s))
            if on:
                seen = True
                continue
        if not on:
            keep.append(l)
            continue
        body = re.sub(r"^[-*•]\s+", "", s)
        try:
            o = json.loads(body[body.find("{"):body.rfind("}") + 1])
        except ValueError:            # fix round 3: a line JSON cannot read (a straight " inside the quote) still counts
            o = _loose_evidence(body)
        try:
            k = (str(o.get("list") or "").lower()[:6], int(o.get("n") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
        if k[0] in ("decisi", "action") and k[1] >= 1:
            # fix round 6: the first line for a number wins; a second one (a restarted numbering under a repeated
            # heading) never gives another item's quote
            out.setdefault(("decision" if k[0] == "decisi" else "action", k[1]), o)
    return "\n".join(keep), out, seen


def _loose_evidence(body: str) -> dict:
    """The fields of an evidence line JSON cannot read, by pattern: list, n, t, quote (up to the next key), side, and
    person/status when false/true."""
    o: dict = {}
    for k, rx in (("list", r'"list"\s*:\s*"(\w+)"'), ("n", r'"n"\s*:\s*(\d+)'), ("t", r'"t"\s*:\s*"([\d:]*)"'),
                  ("side", r'"side"\s*:\s*"(\w*)"'),
                  ("quote", r'"quote"\s*:\s*"(.*?)"\s*(?:,\s*"(?:t|n|list|side|person|status|due)"\s*:|\}\s*$)')):
        m = re.search(rx, body)
        if m:
            o[k] = m.group(1)
    for k in ("person", "status"):
        m = re.search(r'"' + k + r'"\s*:\s*(true|false)', body)
        if m:
            o[k] = m.group(1) == "true"
    return o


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


_WD_RX = re.compile(r"(?<!\w)" + _WD + r"(?!\w)", re.I)


def _weekday(s: str) -> Optional[int]:
    """The weekday a text names by a whole word form (agreement.WEEKDAYS), None when none."""
    m = _WD_RX.search(s or "")
    return _WDAYS.get(re.sub(r"['ʼ’]", "", m.group(0).lower())) if m else None


# words that need the call day to be a date ("end of January" or "after the estimate" do not)
RELATIVE = re.compile(r"(?<!\w)(?:today|tonight|tomorrow|yesterday|" + _WD + "|"
                      r"(?:next|this|coming) (?:week|month)|end of (?:the |this |next )?(?:day|week|month)|eod|eow|"
                      r"in \w+ (?:days?|weeks?)|сьогодні|завтра|післязавтра|наступн\w* (?:тижн\w*|тиждень|місяц\w*)|"
                      r"(?:цього|цей) (?:тижн\w*|тиждень|місяц\w*)|кін\w* (?:дня|тижн\w*|місяц\w*)|через \w+ (?:дн\w*|тижн\w*))(?!\w)", re.I)
# fix round 2: a relative day inside an item's text, with its preposition ("by Friday", "до п'ятниці"). Fix round 3:
# also a weekday with next/this ("next Tuesday"), a bare weekday that ends a clause or comes before a part of the day
# ("send it Monday", "call them Friday morning"), and a start ("з понеділка", "from Monday"), which is dated in place,
# never made the due. "the Friday release notes" and "tomorrow's demo" name no day. Only what to_iso can date.
_PREP = r"(?:by|on|for|until|till|before|due|до|у|в|на|не пізніше)"
_START = r"(?:from|since|starting|after|з|із|від|після)"
_NEXT = r"(?:next|this|coming|наступн\w*|цього|цей|цю)"
_DAYPART = r"(?:morning|afternoon|evening|night|eod|вранці|зранку|вдень|ввечері|увечері)"
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "один": 1, "одну": 1, "два": 2, "дві": 2,
        "три": 3, "чотири": 4, "пять": 5}
_N = r"(?:\d{1,2}|a|an|one|two|three|four|five|один|одну|два|дві|три|чотири|п['’]?ять)"
_WEEK_END = r"(?:до\s+)?кін(?:ця|ець)\s+(?:цього\s+|наступного\s+)?(?:дня|тижня|місяця)|end of (?:the |this |next )?(?:day|week|month)"
_WD_TAIL = r"(?:\s+(?:next week|наступного тижня))?(?!\w)(?!['’]s)(?!\.\w)"
TEXT_RELATIVE = re.compile(
    r"(?:,\s*)?(?<!\w)(?:(?P<p1>" + _PREP + "|" + _START + r")\s+)?(?:the\s+)?(?:" + _WEEK_END + r"|day after tomorrow|tomorrow|"
    r"today|tonight|yesterday|eod|eow|(?:this|next|coming) (?:week|month)|in " + _N + r" (?:days?|weeks?)|"
    r"через " + _N + r" (?:дн\w*|тиж\w*)|через тиждень|післязавтра|завтра|сьогодні|в?чора|учора|"
    r"(?:цього|наступного) (?:тижня|місяця)|(?:наступн\w*|цей) (?:тиждень|місяць)|на наступному тижні)(?!\w)(?!['’]s)"
    r"|(?:,\s*)?(?<!\w)(?P<p2>" + _PREP + "|" + _START + r")\s+(?:the\s+)?(?:" + _NEXT + r"\s+)?" + _WD + _WD_TAIL +
    r"|(?:,\s*)?(?<!\w)" + _NEXT + r"\s+" + _WD + _WD_TAIL +
    r"|(?:,\s*)?(?<![\w'’])" + _WD + r"(?:\s+(?:next week|наступного тижня))?"     # fix round 5: "Thursday next week"
    r"(?!\w)(?!['’]s)(?!\.\w)(?=\s*(?:[,.;)]|$)|\s+" + _DAYPART + r"(?!\w))", re.I)
_START_RX = re.compile(r"^\s*,?\s*" + _START + r"\s", re.I)
# a day after these words is written in place, never cut out ("and Friday", "move it to Friday", "is Friday")
_CONJ_RX = re.compile(r"(?<!\w)(?:and|or|to|is|was|than|the|this|і|й|та|або|чи|це)\s*$", re.I)
# a day after these words names no date at all: a habit or a past day ("every Friday", "last Friday", "кожної п'ятниці")
_NO_DAY_RX = re.compile(r"(?<!\w)(?:every|each|last|past|кожн\w*|минул\w*|попередн\w*)\s+$", re.I)


def _no_day(text: str, start: int) -> bool:
    return bool(_NO_DAY_RX.search(text[:start]))
# a relative day the check cannot date ("in a few days", "через кілька днів"), counted apart, never stripped
_UNDATED = re.compile(r"(?<!\w)(?:in a few (?:days|weeks)|через кілька (?:днів|тижнів)|найближчим часом|soon)(?!\w)", re.I)


def relative_in_text(text: str):
    """The relative day an item's text names ("send it tomorrow", "до п'ятниці") as a match, None when none. A day
    after "every" or "last" ("every Friday", "минулої п'ятниці") is no due and no date: skipped."""
    s = str(text or "")
    return next((m for m in TEXT_RELATIVE.finditer(s) if not _no_day(s, m.start())), None)


def dates_in_text(what: str, due: str, day: Optional[_dt.date], may_due: bool = True) -> Tuple[str, str, int]:
    """The relative days of a text dated from the call day: (text, due, how many were changed). A day that ends a clause
    becomes the due when there is none or it is the same (may_due); another day, a past day, a start ("з понеділка"),
    a day after "and" or one mid-sentence is written in place as YYYY-MM-DD, its preposition kept."""
    n = 0
    for _ in range(6):
        rel = relative_in_text(what)
        iso_t = to_iso(rel.group(0).strip(" ,"), day) if rel else ""
        if not iso_t:
            break
        prep = rel.group("p1") or rel.group("p2") or ""
        tail = re.match(r"\s*(?:[,.;)]|$)", what[rel.end():])       # the day ends a clause
        past = day is not None and iso_t < day.isoformat()
        start = bool(_START_RX.match(rel.group(0)))
        conj = bool(_CONJ_RX.search(what[:rel.start()]))
        if may_due and (not due or due == iso_t) and tail and not (past or start or conj):
            rest = what[rel.end():]
            if re.fullmatch(r"\s*\.\s*", rest):          # "send it next Tuesday." -> "send it", the due follows
                rest = ""
            what = re.sub(r"\s+([,.;)])", r"\1", re.sub(r"\s{2,}", " ", what[:rel.start()] + rest)).strip(" ,;")
            n += int(due != iso_t)
            due = iso_t
        else:
            lead = ", " if rel.group(0).startswith(",") else " "
            what = what[:rel.start()] + lead + (prep + " " if prep else "") + iso_t + what[rel.end():]
            what = re.sub(r"\s{2,}", " ", what).strip(" ,;")
            n += 1
    return what, due, n


def _loose_relative(text: str) -> bool:
    """For counts(): a relative day the wide RELATIVE sees in a text, apart from the undated ones ("in a few days",
    counted apart) and a day used as a word of a name ("tomorrow's demo", "the Friday release notes")."""
    s = str(text or "")
    if relative_in_text(s):
        return True
    und = [m.span() for m in _UNDATED.finditer(s)]
    for m in RELATIVE.finditer(s):
        if any(a <= m.start() and m.end() <= b for a, b in und) or _no_day(s, m.start()):
            continue
        after = s[m.end():]
        if re.match(r"\.\w", after):
            continue                       # "Monday.com": a product, no day
        if " " not in m.group(0) and (re.match(r"['’]s\b", after) or (re.search(r"(?<!\w)the\s+$", s[:m.start()], re.I)
                                                                      and re.match(r"\s+[^\W\d]", after))):
            continue                       # "tomorrow's demo", "the Friday release notes": a name, no day
        return True
    return False


# fix round 6: weekday abbreviations, read in a due only (to_iso), never in free text where "sat" or "wed" are words
_ABBR = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "thu": "thursday",
         "thur": "thursday", "thurs": "thursday", "fri": "friday", "sat": "saturday", "sun": "sunday",
         "пн": "понеділок", "вт": "вівторок", "ср": "середа", "чт": "четвер", "пт": "пятниця", "сб": "субота",
         "нд": "неділя"}
_ABBR_RX = re.compile(r"(?<!\w)(" + "|".join(sorted(_ABBR, key=len, reverse=True)) + r")(?!\w)\.?")
# fix round 6: a due that names its date without the call day: a month (EN, or UK in closed forms as agreement.py
# keeps weekdays: "січня", "у січні", never a prefix such as "червоний"), a numeric date of a real day and month
# ("15.01" day first, "1/15" month first; "1.5 weeks" and "24/7" are none), a year or a quarter. "May" only next to a
# day number.
_UK_MONTHS = ("січень січня січні лютий лютого лютому березень березня березні квітень квітня квітні травень травня "
              "травні червень червня червні липень липня липні серпень серпня серпні вересень вересня вересні жовтень "
              "жовтня жовтні листопад листопада листопаді грудень грудня грудні").split()
_UNIT = r"(?!\s*(?:weeks?|days?|months?|hours?|hrs?|h|тиж\w*|дн\w*|місяц\w*|год\w*)(?!\w))"
_ABSOLUTE = re.compile(
    r"(?<!\w)(?:january|february|march|april|june|july|august|september|october|november|december|jan|feb|mar|apr|"
    r"jun|jul|aug|sep|sept|oct|nov|dec|" + "|".join(_UK_MONTHS) + r")(?!\w)|(?<!\w)may\s+\d|\d(?:st|nd|rd|th)?\s+(?:of\s+)?may(?!\w)"
    r"|(?<![\d.,/])(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])(?:\.(?:\d{4}|\d{2}))?(?![\d.,/])" + _UNIT +
    r"|(?<![\d.,/])(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/(?:\d{4}|\d{2}))?(?![\d.,/])" + _UNIT +
    r"|(?<!\d)20\d\d(?!\d)|(?<!\w)q[1-4](?!\w)", re.I)
# a due that says there is none yet: left out quietly, never an Unclear line
_PLACEHOLDER = re.compile(r"^(?:tbd|tba|tbc|n/?a|none|unknown|not set|\?+|[-–]+|невідомо|не визначено|немає|нема)\.?$", re.I)


def is_absolute(due: str) -> bool:
    """A due that is a date by itself: YYYY-MM-DD, a month, a numeric date, a year or a quarter."""
    s = str(due or "").strip()
    return bool(re.search(r"\d{4}-\d\d-\d\d", s) or _ABSOLUTE.search(s))


def undated(due: str) -> bool:
    """Fix round 6 (fail-closed): a due the check cannot keep: said, but no date by itself ("within two weeks",
    "протягом тижня", "до наступної зустрічі", "next sprint"), whatever its words. Not a list of relative words."""
    s = str(due or "").strip()
    return bool(s) and not is_absolute(s)


def to_iso(due: str, day: Optional[_dt.date]) -> str:
    """A said due as YYYY-MM-DD from the call day: an ISO date as it is, today, tomorrow, the day after tomorrow, a
    weekday (its next one after the call day, the same day counts only as "today"), next week (its Monday), the end of
    the week (Friday) or of the month; "" when it is none of these."""
    s = _ABBR_RX.sub(lambda a: _ABBR[a.group(1)], str(due or "").strip().lower())   # fix round 6: "Tue next week"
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
    if re.search(r"\byesterday\b|(?<!\w)в?чора|(?<!\w)учора", s):          # fix round 2: a past day, written in place
        return (day - _dt.timedelta(1)).isoformat()
    n = re.search(r"(?:\bin|через)\s+(" + _N + r")\s+(day|week|дн|тиж)", s) or re.search(r"через (тиждень)", s)
    if n:                                                  # "in two weeks", "через 3 дні", "через тиждень"
        k = 1 if n.group(1) == "тиждень" else (int(n.group(1)) if n.group(1).isdigit()
                                               else _NUM.get(re.sub(r"['’]", "", n.group(1)), 0))
        unit = 7 if n.group(1) == "тиждень" or n.group(2) in ("week", "тиж") else 1
        return (day + _dt.timedelta(k * unit)).isoformat() if k else ""
    if re.search(r"end of next week|кін\w* наступного тижня", s):
        return (day + _dt.timedelta(7 - day.weekday() + 4)).isoformat()
    if re.search(r"(?:next|coming) month|наступн\w* місяц\w*", s):    # by the end of next month
        nxt = (day.replace(day=28) + _dt.timedelta(4)).replace(day=28) + _dt.timedelta(4)
        return (nxt - _dt.timedelta(nxt.day)).isoformat()
    if re.search(r"\btomorrow\b|\bзавтра", s):
        return (day + _dt.timedelta(1)).isoformat()
    if re.search(r"\btoday\b|\beod\b|сьогодні|до кінця дня|end of (?:the )?day", s):
        return day.isoformat()
    if re.search(r"end of (?:the |this )?month|кін\w* (?:цього )?місяц|this month|цього місяця|цей місяць", s):
        nxt = (day.replace(day=28) + _dt.timedelta(4))
        return (nxt - _dt.timedelta(nxt.day)).isoformat()
    if re.search(r"end of (?:the |this )?week|\beow\b|кін\w* (?:цього )?тижн|this week|цього тижня|цей тиждень", s):
        return (day + _dt.timedelta((4 - day.weekday()) % 7)).isoformat()
    wd = _weekday(s)
    if re.search(r"(?:next|coming) week|наступн\w* (?:тижн|тиждень)", s) and wd is None:
        return (day + _dt.timedelta(7 - day.weekday())).isoformat()
    if wd is not None:
        if re.search(r"next week|наступн\w* (?:тижн|тиждень)", s):   # "Tuesday next week": that day of the next week
            return (day + _dt.timedelta(7 - day.weekday() + wd)).isoformat()
        return (day + _dt.timedelta((wd - day.weekday()) % 7 or 7)).isoformat()
    if SAME_DAY.search(s):              # fix round 4: last, so "у п'ятницю ввечері" or "next week, not now" keep their day
        return day.isoformat()
    return ""


def is_relative(due: str) -> bool:
    """A due that names a day by words ("tomorrow", "next week", "у п'ятницю"), not a YYYY-MM-DD date."""
    s = str(due or "").strip()
    return bool(s) and not re.fullmatch(r"\d{4}-\d\d-\d\d", s) and bool(RELATIVE.search(s) or SAME_DAY.search(s.lower()))


def _head_key(l: str) -> str:
    """A heading as parse_meeting reads it: "###  Decisions:" is "### decisions"."""
    s = l.strip()
    return "### " + s[4:].strip().lower().rstrip(":") if s.startswith("### ") else s.lower().rstrip(":")


def _end(ls: List[str], at: int) -> int:
    """Where the block of the heading at `at` ends: the next heading of level 1-3 (a "#### " line is in the block, as
    parse_meeting reads it)."""
    return next((i for i in range(at + 1, len(ls)) if ls[i].lstrip().startswith("#")
                 and not ls[i].lstrip().startswith("####")), len(ls))


def _bounds(ls: List[str], head: str) -> Tuple[Optional[int], int]:
    key = _head_key(head)
    at = next((i for i, l in enumerate(ls) if _head_key(l) == key), None)
    if at is None:
        return None, 0
    return at, _end(ls, at)


LIST_HEADS = ("### Decisions", "### Action items")


def merge_lists(section: str) -> str:
    """Fix round 6: the check reads what parse_meeting reads. A repeated ### Decisions, ### Action items, ### Agreement
    terms, ### Decision register or ### Unclear joins the first one (in order, so the numbers go on), and a line under
    the two lists that is no bullet ("1. ...", a plain line) becomes one, so no item reaches the notes unchecked."""
    ls = section.split("\n")
    for head in LIST_HEADS + (TERMS_HEAD, REGISTER_HEAD, "### Unclear"):
        at, end = _bounds(ls, head)
        if at is None:
            continue
        key = _head_key(head)
        while True:
            nxt = next((i for i in range(end, len(ls)) if _head_key(ls[i]) == key), None)
            if nxt is None:
                break
            nend = _end(ls, nxt)
            body = [l for l in ls[nxt + 1:nend] if l.strip()]
            del ls[nxt:nend]
            ins = end
            while ins > at + 1 and not ls[ins - 1].strip():
                ins -= 1
            ls[ins:ins] = body
            at, end = _bounds(ls, head)
        if head in LIST_HEADS:
            keep, last = [], None
            for l in ls[at + 1:end]:
                s = l.strip()
                if not s:
                    keep.append(l)
                elif re.match(r"^[-*•]\s+", s):
                    keep.append(l)
                    last = len(keep) - 1
                elif l[:1] in (" ", "\t") and last is not None and not re.match(r"^\d{1,2}[.)]\s+", s):
                    keep[last] = keep[last].rstrip() + " " + s       # a wrapped line joins its item
                else:
                    keep.append("- " + re.sub(r"^(?:#+\s*|\d{1,2}[.)]\s+)", "", s))
                    last = len(keep) - 1
            ls[at + 1:end] = keep
    return "\n".join(ls)


def _item_lines(ls: List[str], head: str) -> List[int]:
    at, end = _bounds(ls, head)
    if at is None:
        return []
    return [i for i in range(at + 1, end) if ls[i].strip() and re.match(r"^\s*[-*•]\s+", ls[i])]


def _label(o: str) -> bool:
    """A speaker label, no person: "Speaker 2", "Speaker Two", "Speaker A", "SPEAKER_01", "Unknown speaker", "S1"."""
    o = o.strip()
    return bool(GENERIC.match(o) or SPEAKER_OWNER.match(o) or re.search(r"\bspeaker[\s_-]*\d|\bспікер\s*\d|\bS\d\b", o, re.I))


def _owner_ok(owner: str, e: dict) -> bool:
    """A person of the call: not empty, not a speaker label ("Speaker 2", "S1", a channel name) and not what the
    model's evidence marks as no person (a company, a team, a product). A name heard on the call stays as it is."""
    o = owner.strip()
    if not o or _label(o):
        return False
    return e.get("person") is not False


def lacks_evidence(section: str) -> bool:
    """Fix round 5: an answer with decisions or action items and no ### Evidence at all (skipped or cut before it):
    make_meeting asks once more, and verify() keeps none of its items."""
    from .call_lists import is_nothing
    rest, ev, _ = take_evidence(section)
    ls = merge_lists(rest).split("\n")
    items = [i for h in LIST_HEADS for i in _item_lines(ls, h)
             if not is_nothing(re.sub(r"^\s*[-*•]\s+", "", ls[i]))]
    return bool(items) and not ev


def verify(section: str, transcript: str, md=None, lang: str = "en", aliases: List[str] = (),
           sheet: Optional[dict] = None) -> Tuple[str, dict]:
    """The verification pass over one ## Meeting notes section (see the module text), fail-closed (fix round 5): an
    item reaches ### Decisions or ### Action items only when its quote is found in the transcript; an item with no
    evidence line goes to ### Unclear, whether the answer has ### Evidence or not. Then clean() fixes what stays.
    Returns the section and the counts {decisions, actions, not_found, no_quote, no_evidence, duplicates, status,
    dates, owners} for notes.log (numbers only)."""
    return _check(section, transcript, md, lang, aliases, gate=True)


def clean(section: str, transcript: str, md=None, lang: str = "en", aliases: List[str] = ()) -> Tuple[str, dict]:
    """Only the clean-up of verify(), no quote check: duplicates, status lines, relative dates and owners that are no
    person. For notes that are already saved (their ### Evidence is gone), such as the criterion 6 replay; never the
    path of a new answer."""
    return _check(section, transcript, md, lang, aliases, gate=False)


def _check(section: str, transcript: str, md, lang: str, aliases, gate: bool) -> Tuple[str, dict]:
    from .commitments import notes_task
    W = _w(lang)
    section, ev, _ = take_evidence(section)
    section = merge_lists(section)          # fix round 6: every list heading, as parse_meeting reads them
    no_ev = gate and not ev and lacks_evidence(section)
    ls_t = lines(transcript)
    day = call_date(md or "", transcript)
    pm = [a for a in aliases if a.strip()]
    pm_who = {"я", "me", "pm"} | {a.lower() for a in pm}
    ls = section.split("\n")
    stats = {"decisions": 0, "actions": 0, "not_found": 0, "no_quote": 0, "no_evidence": int(no_ev), "duplicates": 0,
             "status": 0, "dates": 0, "owners": 0}
    unclear: List[str] = []
    drop = set()
    seen_actions: List[Tuple[str, str, Optional[int]]] = []
    seen_decisions: List[Tuple[str, Optional[int]]] = []
    amap: Dict[int, int] = {}          # action item number before the check -> after it (### Agreement terms follow)
    dmap: Dict[int, int] = {}          # fix round 4: the same for decisions (### Decision register follows)
    from .call_lists import is_nothing
    for kind, head in (("decision", "### Decisions"), ("action", "### Action items")):
        items = []
        for i in _item_lines(ls, head):
            if not is_nothing(re.sub(r"^\s*[-*•]\s+", "", ls[i])):
                items.append(i)        # fix round 4: "- None" is no item: it takes no number and goes to no Unclear
        for n, i in enumerate(items, 1):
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
            at = find_quote(str(e.get("quote") or ""), ls_t, near) if e and gate else None
            if gate and not e:                 # fix round 5: no evidence line, with or without ### Evidence (skipped,
                stats["no_quote"] += 1         # cut): the item is not checked, so it never stays as if it were
                drop.add(i)
                unclear.append(("[" + t + "] " if t else "") + W["no_quote"].format(
                    what=W["decisions" if kind == "decision" else "actions"], text=text))
                continue
            if gate and at is None:
                stats["not_found"] += 1
                drop.add(i)
                unclear.append(("[" + t + "] " if t else "") + W["not_found"].format(
                    what=W["decisions" if kind == "decision" else "actions"], text=text))
                continue
            if at is not None:
                t = ls_t[at]["t"]
            if kind == "decision":
                text, _, k = dates_in_text(text, "", day, may_due=False)   # "starts next week" -> "starts 2026-12-14"
                stats["dates"] += k
                if any(_same(text, x, 0.7) for x, _ in seen_decisions):
                    stats["duplicates"] += 1
                    drop.add(i)
                    continue
                seen_decisions.append((text, at))
                stats["decisions"] += 1
                dmap[n] = stats["decisions"]
                ls[i] = f"- [{t}] {text}" if t else f"- {text}"
                continue
            if e.get("status") is True:
                stats["status"] += 1
                drop.add(i)
                continue
            tk = notes_task(text)
            owner, what, due = tk["owner"], tk["what"], tk["due"]
            if (owner or gate) and not _owner_ok(owner, e):   # clean(): a line with no **Owner** is kept as written
                side = str(e.get("side") or "").lower()
                if side not in ("us", "them"):
                    line = ls_t[at] if at is not None else _line_at(ls_t, t)
                    side = "us" if line and (line["who"].lower() in pm_who or any(_same_name(line["who"], a) for a in pm)) else "them"
                owner = W[side]
                stats["owners"] += 1
            said = ""
            if not re.search(r"\d{4}-\d\d-\d\d", due) and is_absolute(due):
                iso = ""                       # fix round 6: "Fri, Dec 18" is its own date, never re-dated as a weekday
            else:
                iso = to_iso(due, day) or (str(e.get("due") or "") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(e.get("due") or "")) else "")
            if iso:
                stats["dates"] += int(iso != due.strip())
                due = iso
            elif _PLACEHOLDER.match(due.strip()):
                due = ""                       # "TBD", "-": no due said
            elif undated(due):                 # fix round 6: fail-closed, any due that is no date leaves the field
                stats["dates"] += 1
                said, due = due.strip(), ""
            what, due, k = dates_in_text(what, due, day)    # fix round 2: "send it tomorrow" -> "(due: <its date>)"
            stats["dates"] += k
            dup = next((k for k, (o, w, a) in enumerate(seen_actions) if o.lower() == owner.lower() and _same(w, what)), None)
            if dup is not None:
                stats["duplicates"] += 1
                drop.add(i)
                continue
            seen_actions.append((owner, what, at))
            stats["actions"] += 1
            amap[n] = stats["actions"]
            ls[i] = (f"- [{t}] " if t else "- ") + (f"**{owner}**: " if owner else "") + what + (f" (due: {due})" if due else "")
            if said and not due:               # the item stays; what was said for its due is kept in ### Unclear
                unclear.append(("[" + t + "] " if t else "") + W["undated"].format(
                    due=said, text=(f"{owner}: " if owner else "") + what))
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
    r_at, r_end = _bounds(ls, REGISTER_HEAD)
    if r_at is not None:               # fix round 4: rows still carry the model's numbers; with_register gives words later
        for k in range(r_at + 1, r_end):
            body = re.sub(r"^[-*•]\s+", "", ls[k].strip())
            try:
                o = json.loads(body[body.find("{"):body.rfind("}") + 1])
                n = int(o["n"])
            except (ValueError, TypeError, KeyError, AttributeError):
                continue               # no number (a row already in words): as it is
            if n in dmap:
                o["n"] = dmap[n]
                ls[k] = "- " + json.dumps(o, ensure_ascii=False)
            else:
                drop.add(k)            # its decision left the list (not found, a repeat, no quote)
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
    ls = merge_lists(section).split("\n")
    acts = [notes_task(_TIME.sub("", re.sub(r"^\s*[-*•]\s+", "", ls[i]).strip())) for i in _item_lines(ls, "### Action items")]
    dup = sum(1 for k, a in enumerate(acts) if any(b["owner"].lower() == a["owner"].lower() and similar(a["what"], b["what"])
                                                    for b in acts[:k]))
    # fix round 3: the wide RELATIVE, so a form the text pass does not date still counts (an honest replay number)
    # fix round 6: every due that is no date counts, whatever its words (undated), not only the known relative ones
    rel = sum(1 for a in acts if (undated(a["due"]) and not _PLACEHOLDER.match(a["due"].strip()))
              or _loose_relative(a["what"]))
    # a relative day in the text the check cannot date ("in a few days", "через кілька днів"), counted apart
    left = sum(1 for a in acts if not _loose_relative(a["what"]) and _UNDATED.search(a["what"]))
    other = sum(1 for a in acts if a["due"].strip() and not re.fullmatch(r"\d{4}-\d\d-\d\d", a["due"].strip()))
    spk = sum(1 for a in acts if not a["owner"].strip() or _label(a["owner"]))
    return {"actions": len(acts), "decisions": len(_item_lines(ls, "### Decisions")), "duplicates": dup,
            "relative_dates": rel, "undated_relative": left, "non_iso_dues": other, "speaker_owners": spk,
            "decisions_sections": section.count("\n### Decisions"), "actions_sections": section.count("\n### Action items")}
