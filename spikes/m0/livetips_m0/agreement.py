"""PB-149: a quiet card when the other side contradicts an earlier agreement (rules/commitments.yaml > agreement_check).

PB-153: the after-call notes model records each agreement's terms on its register item (op terms: kind decision,
assumption, target or proposal, the condition as said, the due date as YYYY-MM-DD, the quote). Nothing here reads a
kind or a condition from words: an item without terms (every record older than PB-153) gives no card. During the call a line of the other side that asserts an agreement or a date ("we agreed",
"you promised", "by Friday") is looked up in the register items the engine read at the call start: regular
expressions and set arithmetic only, no model call, no file read. A card only on positive evidence: one register item
clearly about the same thing (two candidates as close: no card) whose condition was not said and is not known as met,
that was a target or a proposal while the line says it was agreed, or whose day differs from the day the line names.
Nothing here invents a condition: it is the one the notes recorded.

    Index(items)                    once per call start (the register's items, folded)
    asserts(text) -> bool           the cheap pre-filter on every line
    Index.check(text) -> dict|None  {"item", "reason", "condition", "state", "said_day"} or None
    card(hit, ...) -> dict          the window item (kind agreement_mismatch)
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Dict, List, Optional

KINDS = ("decision", "assumption", "target", "proposal")

# what the other side says when it holds us to an agreement
ASSERT_RX = re.compile(
    r"(?<!\w)(?:(?:we|you|they|i)\s+(?:had\s+|have\s+|all\s+)?agreed|agreed\s+(?:that|on|to)|as\s+(?:we\s+)?agreed|"
    r"you\s+(?:promised|said|told\s+us|committed)|(?:we\s+were|it\s+was|that\s+was)\s+promised|the\s+deal\s+was|"
    r"per\s+our\s+agreement|домовил\w*|домовля\w*|за\s+домовленіст\w*|обіця\w*|пообіця\w*|ви\s+(?:казали|сказали)|"
    r"погодил\w*)", re.I)
# PB-149 review r10: weekdays and months are whole words from a closed list of forms, never a prefix ("середовищі",
# "середини", "четвертого", "серед", "by 3 decisions" name no day). Ukrainian weekdays in the cases a deadline takes
# (до середи, у середу, середа, середою); the apostrophe of п'ятниця in any of its three forms or none.
_UK_WD = {0: ("понеділок", "понеділка", "понеділку", "понеділком"), 1: ("вівторок", "вівторка", "вівторку", "вівторком"),
          2: ("середа", "середу", "середи", "середою"), 3: ("четвер", "четверга", "четвергу", "четвергом"),
          4: ("пятниця", "пятницю", "пятниці", "пятницею"), 5: ("субота", "суботу", "суботи", "суботою"),
          6: ("неділя", "неділю", "неділі", "неділею")}
WEEKDAYS = {w: i for i, w in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))}
WEEKDAYS.update({f: i for i, forms in _UK_WD.items() for f in forms})
_WD = "(?:" + "|".join(sorted((w.replace("пя", "п['ʼ’]?я") for w in WEEKDAYS), key=len, reverse=True)) + ")"
# English months: the full name or a standard abbreviation (with or without a dot). Month first takes a day number or
# "the" ("December 3", "Dec. 3rd", "May the 5th"); day first only a full name other than May ("3 December", "the
# other 2 may slip" is no date) or with "of" ("the 2nd of May")
_FULL = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
         "december")
MONTHS = {m: i + 1 for i, m in enumerate(_FULL)}
MONTHS.update({a: i + 1 for i, a in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                                "nov", "dec"))})
MONTHS["sept"] = 9
_MON = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")(?!\w)\.?"
_ORD = r"\d{1,2}(?:st|nd|rd|th)?(?!\w)"
_DAY_FIRST = r"(?:" + "|".join(m for m in _FULL if m != "may") + r")(?!\w)"
_DM = r"(?:\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|" + _ORD + r"\s+of\s+" + _MON + "|" + _ORD + r"\s+" + _DAY_FIRST + "|" + \
      _MON + r"\s+(?:the\s+)?" + _ORD + ")"
DAY_RX = re.compile(r"(?<!\w)(?:{}|{})(?!\w)".format(_WD, _DM), re.I)
# "by Friday", "до п'ятниці", "until 12.12": a date the other side holds us to
DATE_ASSERT_RX = re.compile(r"(?<!\w)(?:by|until|till|до|на)\s+(?:the\s+|this\s+|next\s+|цієї\s+|наступн\w+\s+)?"
                            r"(?:{}|{}|tomorrow|end\s+of\s+(?:the\s+)?(?:day|week|month)|завтра|кінця\s+\w+)(?!\w)"
                            .format(_WD, _DM), re.I)
STOP = {"the", "and", "for", "with", "from", "about", "this", "that", "our", "their", "them", "his", "her", "your",
        "you", "we", "was", "were", "would", "will", "be", "been", "is", "are", "it", "its", "of", "to", "on", "in",
        "by", "at", "as", "if", "an", "a", "all", "can", "need", "get", "got", "make", "ready", "done", "send", "have",
        "had", "has", "said", "agreed", "agree", "promised", "promise", "told", "us", "deal", "per", "so", "then",
        "yes", "no", "not", "but", "just", "also", "still", "already", "would", "should", "could", "there", "here",
        "until", "till", "end", "week", "day", "month", "next", "tomorrow", "once", "provided", "assuming", "long",
        "soon", "condition", "які", "що", "це", "ми", "ви", "вони", "нам", "вам", "для", "про", "щодо", "буде", "було",
        "мали", "має", "має", "до", "на", "та", "і", "й", "як", "якщо", "тільки", "умови", "після", "того", "щойно",
        "домовились", "домовилися", "обіцяли", "казали", "сказали", "готово", "готова", "готовий", "надіслати"}
WORD_RX = re.compile(r"[^\W\d_][\w'ʼ’]*", re.U)
# a request or a question names a date without holding us to it ("Can you send the API docs by Friday?")
REQUEST_RX = re.compile(r"\?\s*$|^\s*(?:can|could|would|will)\s+you\b|^\s*(?:please|чи|можете|могли\s+б)\b", re.I)
# A line with a date but no "we agreed" holds us to it only on positive evidence: it is addressed to us or says it is
# needed, expected or due ("We need the API docs by Friday", "you said ... by Friday", "should be ready by Friday").
HOLD_RX = re.compile(r"(?<!\w)(?:you|your|yours|need\w*|expect\w*|want\w*|would\s+like|(?:i|we)['ʼ’]d\s+like|requir\w*|should|"
                     r"supposed|due|must|ha(?:s|ve)\s+to|мус\w*|waiting|wait\s+for|ready|receiv\w*|get\s+(?:the|it|them|this|that)|"
                     r"have\s+(?:the|it|them)|arriv\w*|deadline|ви|вам|вас|ваш\w*|потрібн\w*|треба|чека\w*|очіку\w*|"
                     r"має\s+бути|мали\s+б|мають\s+бути|повинн\w*|маєте|отрима\w*|готов\w*)(?!\w)", re.I)
# The speaker or a third person takes the dated action on themselves ("I'll review the API docs by Friday", "I think
# we'll review it by Friday", "Emily will review it by Friday", "Let's review it by Friday", "я перегляну до пʼятниці"):
# it holds nobody to anything. A receiving or wanting verb is not taking it on ("we'll need it", "I'd like it", "we'll
# get it"), and a condition in the sentence ("we can only start if ...") is not either.
_NOT_DOING = r"(?:need|want|expect|require|like|love|get(?!\s+you\b)(?![^.!?]*\bto\s+you\b)|receive|be|wait|only|start|begin)"
SELF_RX = re.compile(
    # a doer: I, we, or a capitalized name (not "You", "It", "This", "That": those are us or the thing itself)
    r"(?<!\w)(?:(?:[Ii]|[Ww]e|(?!(?:You|It|This|That|There|Here|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b)[A-Z][a-z]+)"
    r"(?i:['ʼ’]ll|['ʼ’]d|\s+will|\s+shall|\s+can|\s+plan\s+to|\s+(?:am|are|is)\s+going\s+to|['ʼ’](?:m|re|s)\s+going\s+to)"
    r"(?i:\s+try\s+to)?\s+(?!(?i:" + _NOT_DOING + r")\b)[A-Za-z]+|(?i:let['ʼ’]s|let\s+(?:me|us)))(?!\w)|"
    r"(?i:^\s*(?:(?:добре|гаразд|так|окей|тоді|отже)[,\s]+)*(?:я\s+(?!(?:чекаю|очікую|хочу|потребую|прошу)\b)\w+[ую]|"
    r"ми\s+(?!(?:чекаємо|очікуємо|хочемо|потребуємо|просимо)\b)\w+(?:емо|ємо|имо|їмо)))(?!\w)")
COND_WORDS_RX = re.compile(r"(?<!\w)(?:if|once|unless|only|after|якщо|тільки|лише|після)(?!\w)", re.I)
# "I agreed to review it by Friday", "Обіцяю надіслати", "Я погодила": the speaker's own promise or a third party's
# agreement ("They agreed the API docs are useful"), not an agreement they hold us to
SELF_AGREED_RX = re.compile(r"(?<!\w)(?:(?:i|they)\s+(?:had\s+|have\s+|all\s+)?agreed|я\s+\w*\s*(?:погодил|домовил|"
                            r"обіцял|пообіцял|погоджу)\w*|ми\s+(?:по)?обіцял\w*|(?:по)?обіцяю|(?:по)?обіцяємо|погоджуюсь|погоджуюся)(?!\w)", re.I)
# a marker that alone says nothing binding ("You said the API docs look fine", "As you said, ...", "Ми домовляємось
# про ..."): it counts only with a date or a "would / you'd / will" in the same sentence ("You said it would be ready")
WEAK_RX = re.compile(r"(?<!\w)(?:as\s+)?you\s+(?:said|told\s+us)|ви\s+(?:казали|сказали)|домовля\w*", re.I)
BIND_RX = re.compile(r"(?<!\w)(?:would|will|shall|was\s+going\s+to|were\s+going\s+to|буде|будуть|будете|мали\s+б?|"
                     r"мають|має|\w+(?:ете|єте|ите|їте))(?!\w)|['ʼ’](?:d|ll)(?!\w)", re.I)
# the speaker's own done or ongoing action after the marker ("As agreed, I sent you ...", "I'm sending it today",
# "Як домовились, надішлю ...", "я надіслала"); waiting, needing or getting is not doing it
_WAITING = r"(?:wait|expect|hop|need|want|count|look|ask|receiv|request|get|got|still)\w*"
SELF_DONE_RX = re.compile(
    r"(?<!\w)(?:i|we)(?:\s+(?:already|just|have|had)|['ʼ’](?:ve|d))?\s+(?!" + _WAITING + r"\b)"
    r"(?:sent|shared|delivered|did|done|finished|gave|given|provided|made|wrote|written|built|uploaded|\w+ed)(?!\w)|"
    r"(?<!\w)(?:i['ʼ’]m|i\s+am|we['ʼ’]re|we\s+are)\s+(?!" + _WAITING + r")\w+ing(?!\w)|"
    r"(?<!\w)я\s+\w+(?:ла|в)(?!\w)|(?<!\w)ми\s+\w+ли(?!\w)", re.I)
# the clause right after a Ukrainian marker opens with a first-person verb and no pronoun ("Як домовились, надішлю")
UK_OWN_LEAD_RX = re.compile(r"^\s*,?\s*(?:що\s+)?\w+(?:у|ю|емо|ємо|имо|їмо)(?!\w)", re.I)
# an opinion, not a deliverable ("We agreed the API docs are useful"): no card when the sentence has no day either
OPINION_RX = re.compile(r"(?<!\w)(?:is|are|was|were|looks?|seems?|sounds?)\s+(?:\w+\s+)?(?:useful|fine|good|great|ok|"
                        r"okay|helpful|clear|important|nice|better|worse|valuable|interesting|a\s+good\s+start)(?!\w)|"
                        r"(?<!\w)(?:корисн|добр|гарн|зрозуміл|важлив|нормальн)\w*(?!\w)", re.I)
# the speaker or a third person takes the action on themselves after the marker ("As agreed, I will send you ...",
# "Ми домовились, що я надішлю ...")
SELF_AFTER_UK_RX = re.compile(r"(?<!\w)(?:я\s+(?!(?:чекаю|очікую|хочу|потребую|прошу|отримаю)\b)\w+[ую]|"
                              r"ми\s+(?!(?:чекаємо|очікуємо|хочемо|потребуємо|просимо|отримаємо)\b)"
                              r"\w+(?:емо|ємо|имо|їмо))(?!\w)", re.I)
# a denied marker ("I don't think we agreed ...", "We did not agree ...", "Не думаю, що ми домовлялись", "ми не
# домовлялись"): a negation right before it, with only "think", "that", "we" and the like between ("The API docs are
# not ready and you promised them" is no denial)
NEG_BEFORE_RX = re.compile(r"(?<!\w)(?:don['ʼ’]t|do\s+not|doesn['ʼ’]t|does\s+not|didn['ʼ’]t|did\s+not|not|never|не|ніколи)"
                           r"(?:\s+(?:think|believe|recall|remember|that|we|you|ever|really|думаю|пам['ʼ’]ятаю|що|ми|ви),?)"
                           r"{0,3}\s+$", re.I)
THANKS_RX = re.compile(r"(?<!\w)(?:thank\s+you|thanks|дякую(?:\s+вам)?)(?!\w)", re.I)
# the words around a condition's own when another register item IS that condition ("share the API credentials" is
# the condition "if we get the API credentials"): handing it over, nothing else
DELIVER = {"share", "sends", "sent", "provi", "give", "gives", "grant", "deliv", "надіс", "надат", "надав", "дати",
           "дасть", "перед", "поділ"}


def stems(text: str) -> set:
    """Content words cut to 5 letters (so "документацію" and "документація" are one), no stop words, no day names."""
    out = set()
    for w in WORD_RX.findall((text or "").lower()):
        if len(w) < 3 or w in STOP or DAY_RX.fullmatch(w) or w[:5] in STOP:
            continue
        out.add(w[:5])
    return out


def asserts(text: str) -> bool:
    """The pre-filter on every line: the other side holds us to an agreement or a date."""
    t = text or ""
    return bool(ASSERT_RX.search(t) or DATE_ASSERT_RX.search(t))


def _holds(sentence: str) -> bool:
    """A sentence with a date holds us to it ("We need it by Friday. Is that okay?" holds in its first sentence; "Can
    you send it by Friday?" and "I'll review it by Friday" hold nobody): not a question or a request, not the speaker's (or a third person's)
    own dated action, and it says the date is on us (addressed to us, needed, expected, due). The own action is read
    in the clause that names the date ("I'll review it by Friday if you send the link" is still their promise; "we
    can only start if the docs arrive by Friday" is not)."""
    if REQUEST_RX.search(sentence):
        return False
    cut = COND_WORDS_RX.search(sentence)
    main = sentence[:cut.start()] if cut else sentence
    if DATE_ASSERT_RX.search(main) and SELF_RX.search(main):
        return False
    return bool(HOLD_RX.search(THANKS_RX.sub(" ", sentence)))     # "Thank you, ... by Friday works" is no "you"


def _sentences(text: str) -> List[str]:
    """Sentences end at a dot followed by a space, so "12.12" stays whole."""
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", text or "") if p.strip()]


# a comma, a semicolon, "and" or "but" open another clause ("You promised a discount, the API docs are confusing";
# "You promised the API docs and we need the invoice by Monday": the Monday is the invoice's). Transcript punctuation
# is loose, so a run-on with none of them stays one clause.
CLAUSE_RX = re.compile(r"\s*[,;]\s*|\s+(?:and|but|while|та|і|й|а|але)\s+", re.I)


def _clause(sentence: str, m) -> str:
    """The clause of the sentence that holds the match m."""
    starts = [c.end() for c in CLAUSE_RX.finditer(sentence) if c.end() <= m.start()]
    ends = [c.start() for c in CLAUSE_RX.finditer(sentence) if c.start() >= m.end()]
    return sentence[(starts[-1] if starts else 0):(ends[0] if ends else len(sentence))]


def _agreed_at(s: str):
    """The agreement marker that holds us in one sentence, None when none does: a marker that is not the speaker's own
    or a third party's, a weak marker ("you said") only with a date or a "would" form, and no own action of the
    speaker after the marker ("As agreed, I will send you the API docs by Friday" is their promise)."""
    for m in ASSERT_RX.finditer(s):
        if SELF_AGREED_RX.match(s, m.start()) or any(o.start() <= m.start() < o.end()
                                                     for o in SELF_AGREED_RX.finditer(s)):
            continue
        if NEG_BEFORE_RX.search(s[:m.start()]):
            continue
        rest = s[m.end():]
        if WEAK_RX.match(s, m.start()) and not (DATE_ASSERT_RX.search(s) or BIND_RX.search(rest)):
            continue
        cut = COND_WORDS_RX.search(rest)
        clause = rest[:cut.start()] if cut else rest
        if SELF_RX.search(clause) or SELF_AFTER_UK_RX.search(clause) or SELF_DONE_RX.search(clause):
            continue
        if re.match(r"[^\x00-\x7f]", m.group(0)) and UK_OWN_LEAD_RX.match(rest):
            continue
        if OPINION_RX.search(rest) and not (DAY_RX.search(s) or DATE_ASSERT_RX.search(s)):
            continue
        return m
    return None


def day_of(text: str) -> Optional[tuple]:
    """("wd", 0..6) for a weekday, ("dm", {(day, month), ...}) for a date with every reading it can have, None when
    the text names neither or several days."""
    found: List[tuple] = []
    for d in (_norm_day(m.group(0)) for m in DAY_RX.finditer(text or "")):
        if d and not any(same_day(d, f) for f in found):
            found.append(d)
    return found[0] if len(found) == 1 else None


def same_day(a: Optional[tuple], b: Optional[tuple]) -> bool:
    """The same weekday, or two dates with a reading in common: "12/5" (December 5 in the US, 12 May elsewhere) is the
    same day as "5.12" and as "December 5", never another day than either."""
    if not a or not b or a[0] != b[0]:
        return False
    return a[1] == b[1] if a[0] == "wd" else bool(a[1] & b[1])


def _dm(readings: set) -> Optional[tuple]:
    ok = frozenset((d, m) for d, m in readings if 1 <= d <= 31 and 1 <= m <= 12)
    return ("dm", ok) if ok else None


def _norm_day(s: str) -> Optional[tuple]:
    s = re.sub(r"['ʼ’]", "", s.lower().strip())
    if s in WEEKDAYS:                                   # the exact form, never a prefix (review r10)
        return ("wd", WEEKDAYS[s])
    m = re.match(r"(\d{1,2})([./])(\d{1,2})", s)
    if m:
        a, b = int(m.group(1)), int(m.group(3))
        # "5.12" is day.month (the Ukrainian and European way); "12/5" is month/day in the US and day/month elsewhere,
        # so a slash date keeps both readings and differs from another date only when no reading matches
        return _dm({(a, b), (b, a)} if m.group(2) == "/" else {(a, b)})
    m = (re.match(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)", s)
         or re.match(r"([a-z]+)\.?\s+(?:the\s+)?(\d{1,2})", s))
    if m:
        a, b = m.groups()
        day, mon = (a, b) if a.isdigit() else (b, a)
        if mon in MONTHS:                               # the exact name or abbreviation
            return _dm({(int(day), MONTHS[mon])})
    return None


def terms_of(it: dict) -> dict:
    """PB-153: the item's recorded terms (op terms of the after-call notes), cleaned; {} for an item without them."""
    t = it.get("terms") if isinstance(it.get("terms"), dict) else {}
    if not t:
        return {}
    kind = str(t.get("kind") or "").strip().lower()
    cond = re.sub(r"\s+", " ", str(t.get("condition") or "")).strip()
    return {"kind": kind if kind in KINDS else "", "condition": cond, "due": iso_day(t.get("due_date")),
            "quote": str(t.get("quote") or "")}


def _words(s: str) -> List[str]:
    """The words of s in lower case with one apostrophe form, for finding the recorded condition in the item's text."""
    return [w.replace("’", "'").replace("ʼ", "'") for w in WORD_RX.findall((s or "").lower())]


def _without(text: str, cond: str) -> Optional[str]:
    """PB-153 review r2: the item's text with its recorded condition cut out, found as the same words in a row (case,
    spaces, punctuation and apostrophe forms aside); None when the text does not hold the condition. When the text says
    it after another connector ("once we get ..." for "if we get ..."), the leading words are dropped one at a time
    while 2+ content words are left. A plain word search, nothing here decides what a condition is: the notes recorded
    it."""
    c, t = _words(cond), _words(text)
    full = True                         # the whole condition is tried once even with one content word ("if approved")
    while c and t and (stems(" ".join(c)) if full else len(stems(" ".join(c))) >= 2):
        for i in range(len(t) - len(c) + 1):
            if t[i:i + len(c)] == c:
                return " ".join(t[:i] + t[i + len(c):])
        c, full = c[1:], False
    return None


def iso_day(s) -> Optional[tuple]:
    """("iso", date) for a YYYY-MM-DD date, None for anything else."""
    import datetime as _dt
    s = str(s or "").strip()
    try:
        return ("iso", _dt.date.fromisoformat(s)) if len(s) == 10 else None
    except ValueError:
        return None


def differs(said: Optional[tuple], due: Optional[tuple]) -> bool:
    """The day the line names is not the recorded due date: a weekday another weekday, a date with no reading of it."""
    if not said or not due:
        return False
    d = due[1]
    if said[0] == "wd":
        return said[1] != d.weekday()
    return (d.day, d.month) not in said[1]


def _call_label(item: dict) -> tuple:
    """(DD.MM, title) of the call the item was said on, from its transcript name (YYYY-MM-DD-HHMM-<slug>)."""
    name = Path(str(item.get("call") or "")).name
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)(?:-\d{4})?-?([^.]*)", name)
    if m:
        return "{}.{}".format(m.group(3), m.group(2)), m.group(4).replace("-", " ").strip()
    c = str(item.get("created") or "")
    return ("{}.{}".format(c[8:10], c[5:7]) if len(c) >= 10 else ""), ""


CLOSED = ("done", "dropped")
CALL_FOLDER_RX = re.compile(r"^\d{4}-\d{2}-\d{2}-[^.]")       # live/<YYYY-MM-DD>-<slug>/, never live/sources/


def project_items(register_dir) -> List[dict]:
    """PB-149 review r6: every item the project's registers hold, for the agreement check only (read once at the call
    start). The live run writes the register next to the transcript as on main: live/ for a flat call, the call folder
    live/<YYYY-MM-DD>-<slug>/ for a foldered one (the window's items and ticks, the notes' tasks go there too). So the
    check reads live/commitments.jsonl and every live/<call folder>/commitments.jsonl. Each file is folded on its own
    (its joins, splits and rollbacks are its own), then the items are merged by id: the project's register first; an
    item another file closed (done or dropped) is closed, so a tick in any copy gives no card. Review r7: copies of
    the same agreement with other ids (recorded on two calls of a series) are one item too (_merge_copies). A file
    that cannot be read is skipped. Writes nothing."""
    from . import call_layout
    from . import commitments as register
    from . import rehearsal_memory as RM
    d = Path(register_dir)
    live = d.parent if call_layout.is_call_folder(d) else d
    files = [live]
    try:
        files += sorted(p for p in live.iterdir() if p.is_dir() and CALL_FOLDER_RX.match(p.name)
                        and call_layout.is_call_folder(p) and not RM.is_rehearsal(p / "x"))   # PB-247
    except OSError:
        pass
    if d not in files:
        files.append(d)
    out: List[dict] = []
    seen: Dict[str, dict] = {}
    for f in files:
        try:
            items = register.load(f)
        except Exception:  # noqa: BLE001  (one bad file never empties the index)
            continue
        for it in items:
            if register.from_rehearsal(it):     # PB-247: an older project register may still hold a rehearsal's items
                continue
            ids = [str(x) for x in (it.get("ids") or []) + [it.get("id")] if x]
            had = next((seen[x] for x in ids if x in seen), None)
            if had is None:
                out.append(it)
                had = it
            else:
                if it.get("status") in CLOSED and had.get("status") not in CLOSED:
                    had.update({k: it.get(k, "") for k in ("status", "done_at", "done_source", "done_call")})
                if not terms_of(had) and terms_of(it):   # PB-153: a copy without terms takes the recorded ones
                    had["terms"] = dict(it["terms"])
            for x in ids:
                seen.setdefault(x, had)
    return _merge_copies(out)


def _when(it: dict) -> str:
    """The item's call day (YYYY-MM-DD from its transcript name, else its created), for the earliest copy."""
    m = re.match(r"^(\d{4}-\d\d-\d\d)", Path(str(it.get("call") or "")).name)
    return m.group(1) if m else str(it.get("created") or "")[:10] or "9999"


def _fits(a, b) -> bool:
    return not a or not b or a == b


def _merge_copies(items: List[dict]) -> List[dict]:
    """PB-149 review r7: the same agreement recorded on two calls of a series is one item (each call folder folds
    alone, so the join one register would do never happens, and two ids tied in the lookup: no card ever). Copies
    are the same agreement with the same owner, client and content words and no other day, condition or kind (one
    side empty is no conflict: a later call that only mentions it has no condition said again). One copy is kept
    whole, never a mix, so the card's date is the call that said what it shows: the earliest copy with a condition,
    else the earliest with a day, else the earliest with a kind, else the earliest. A close in any copy wins, as for one id. Compared only inside a
    bucket of the same owner, client and content words (cheap at the call start)."""
    low = lambda it, k: str(it.get(k) or "").strip().lower()          # noqa: E731
    rows = []
    for it in items:
        text = str(it.get("text") or "")
        tm = terms_of(it)                       # PB-153: the recorded terms only
        cond = " ".join(sorted(stems(tm.get("condition", ""))))
        day = tm.get("due")
        rows.append((not cond, day is None, not tm.get("kind"), _when(it), it, cond, day, tm.get("kind", ""),
                     (low(it, "owner") or "me", low(it, "client"), frozenset(stems(text)))))
    rows.sort(key=lambda r: r[:4])
    out: List[dict] = []
    groups: Dict[tuple, list] = {}
    for _nc, _nd, _nk, _w, it, cond, day, kind, key in rows:
        kept = None
        if key[2]:
            kept = next((g for g in groups.get(key, ()) if _fits(g[1], cond) and _fits(g[2], day)
                         and _fits(g[3], kind)), None)
        if kept is None:
            merged = dict(it)
            out.append(merged)
            groups.setdefault(key, []).append([merged, cond, day, kind])
            continue
        had = kept[0]
        kept[1], kept[2], kept[3] = kept[1] or cond, kept[2] or day, kept[3] or kind   # what the group says
        if it.get("status") in CLOSED and had.get("status") not in CLOSED:
            had.update({k: it.get(k, "") for k in ("status", "done_at", "done_source", "done_call")})
    return out


class Index:
    """The register's items of the project, read once when the call starts. check() is set arithmetic only."""

    def __init__(self, items: List[dict]):
        self.items = []
        for it in items or []:
            if not isinstance(it, dict) or it.get("status") == "dropped" or not it.get("text"):
                continue
            text = str(it.get("text") or "")
            tm = terms_of(it)                       # PB-153: kind, condition and due only from the recorded terms
            cond = tm.get("condition", "")
            # the words that are the condition's own (not the item's: "API" in "send the API docs if we get the API
            # credentials"), so a line that names the item does not count as naming its condition; none left: only
            # the condition said again in other words would hide the card, and that is not read, so it shows
            rest = _without(text, cond)
            own = stems(cond) - stems(rest if rest is not None else text) if cond else set()
            clients = {str(x.get("client") or "").strip().lower() for x in [it] + list(it.get("history") or [])} - {""}
            # the words a line is matched on: the item's outside its recorded condition ("You promised the pricing
            # page" is "send the pricing page if Mike approves the budget"), all of them when fewer than 2 are left
            body = stems(rest) if rest is not None else set()
            self.items.append({"item": it, "stems": stems(text), "match": body if len(body) >= 2 else stems(text),
                               "cond": cond, "cond_stems": stems(cond),
                               "cond_own": own, "clients": clients,
                               "kind": tm.get("kind", ""), "day": tm.get("due")})

        self.clients = set().union(*(e["clients"] for e in self.items)) if self.items else set()

    def __len__(self) -> int:
        return len(self.items)

    def visible(self, e: dict, client: str) -> bool:
        """Never another client's agreement (PB-70): an item of a known client counts only on that client's call; with
        the call's client unknown, only while the project's register knows at most one client."""
        if not e["clients"]:
            return True
        return client in e["clients"] if client else len(self.clients) <= 1

    def _best(self, said: set, client: str = "") -> Optional[dict]:
        """The one item clearly about what the line says: 2+ common content words and half of the item's. Two items as
        close: None (a card only on positive evidence)."""
        scored = []
        for e in self.items:
            if not self.visible(e, client):
                continue
            common = len(said & e["match"])
            if common >= 2 and common / max(1, len(e["match"])) >= 0.5:
                scored.append((common / max(1, len(e["match"])) + common / 100.0, e))
        if not scored:
            return None
        scored.sort(key=lambda x: -x[0])
        if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 1e-9:
            return None
        return scored[0][1]

    def condition_state(self, e: dict, client: str = "") -> tuple:
        """("met" | "open" | "unknown", the register item that says so). Only one item that IS the condition counts:
        it holds all of the condition's content words and nothing else but handing it over or its owner's name
        ("share the API credentials", owner Emily). "rotate the API credentials on staging" shares the words but is
        another thing: "unknown". Two such items: "unknown". Never a guess: "unknown" asks, "met" hides the card."""
        want = e["cond_stems"]
        if len(want) < 2:
            return "unknown", None
        found = []
        for o in self.items:
            if o is e or not self.visible(o, client) or not want <= o["stems"]:
                continue
            if (o["stems"] - want) <= (DELIVER | stems(str(o["item"].get("owner") or ""))):
                found.append(o)
        if len(found) != 1:
            return "unknown", None
        st = found[0]["item"].get("status")
        return ("met" if st == "done" else "open" if st in ("open", "proposal") else "unknown"), found[0]["item"]

    def check(self, text: str, client: str = "") -> Optional[dict]:
        """client: the call's known client in lower case ("" = not known). The item, the day and "agreed" come from the
        clause that holds us (the marker's, else the date's), never from another sentence or clause of the line ("You
        promised the API docs. We also need the invoice by Monday." says nothing about the API docs' day; "You promised
        a discount, the API docs are confusing" is about a discount). A clause with no topic of its own ("you promised
        them", "as agreed") reads its sentence. The condition said anywhere in the line still means no condition card
        (it only ever hides one)."""
        if not self.items or not asserts(text):
            return None
        line_said = stems(text)
        for s in _sentences(text):
            m = _agreed_at(s)
            d = DATE_ASSERT_RX.search(s)
            if m is None and not (d and _holds(s)):   # "can you send it by Friday?" asks
                continue
            anchor = m if m is not None else d
            span = _clause(s, anchor)
            if not stems(span) - stems(anchor.group(0)):
                span = s
            hit = self._check_clause(span, m is not None, bool(REQUEST_RX.search(s)), line_said, client)
            if hit:
                return hit
        return None

    def _check_clause(self, s: str, agreed: bool, asks: bool, line_said: set, client: str) -> Optional[dict]:
        e = self._best(stems(s), client)
        if e is None or e["item"].get("status") == "done":
            return None
        it = e["item"]
        by_day = DATE_ASSERT_RX.search(s)        # the day they hold us to: "by Friday", not "we agreed on Monday that"
        # a question never gives the day ("You promised the API docs by Monday?"), and the day counts only in a clause
        # that names the item ("... and we need the invoice by Monday" is the invoice's)
        said_day = day_of(by_day.group(0)) if by_day and not asks and stems(_clause(s, by_day)) & e["match"] else None
        state, by = self.condition_state(e, client) if e["cond"] else ("", None)
        reason = ""
        if e["cond"] and not (e["cond_own"] & line_said) and state != "met":
            reason = "condition"
        elif agreed and e["kind"] in ("target", "proposal"):
            reason = "target"
        elif differs(said_day, e["day"]):
            reason = "date"
        if not reason:
            return None
        return {"item": it, "reason": reason, "condition": e["cond"], "state": state, "state_item": by,
                "said_day": said_day, "kind": e["kind"]}


TEXT = {
    "en": {"gist": "Possible mismatch with what was agreed", "agreed": "Agreed", "said": "Said", "condition": "Condition",
           "met": "met", "open": "not met yet: {} is still open", "unknown": "not confirmed",
           "kind_target": "a target, not a promise", "kind_proposal": "a proposal, not a promise",
           "source": "Source", "call": "call", "notes": "call notes", "note": "from the commitments register",
           "say_condition": "Just to be precise: on {dm} we agreed \"{text}\" on the condition {cond}.",
           "say_open": " That condition is still open, so the date depends on it.",
           "say_unknown": " Can we check together whether that is in place?",
           "say_target": "Just to be precise: on {dm} we set \"{text}\" as a target, not a firm promise. "
                         "Let's agree on the date now.",
           "say_proposal": "Just to be precise: on {dm} we discussed \"{text}\" as a proposal, not a firm promise. "
                           "Let's agree on it now.",
           "say_date": "My notes from {dm} say \"{text}\". Let's check which date we both have."},
    "uk": {"gist": "Можлива розбіжність з домовленістю", "agreed": "Домовились", "said": "Казали", "condition": "Умова",
           "met": "виконана", "open": "ще не виконана: {} ще відкрито", "unknown": "не підтверджено",
           "kind_target": "орієнтир, не обіцянка", "kind_proposal": "пропозиція, не обіцянка",
           "source": "Джерело", "call": "дзвінок", "notes": "нотатки дзвінка", "note": "з реєстру домовленостей",
           "say_condition": "Уточню: {dm} ми домовились \"{text}\" за умови: {cond}.",
           "say_open": " Ця умова ще не виконана, тож строк залежить від неї.",
           "say_unknown": " Давайте разом перевіримо, чи вона вже виконана?",
           "say_target": "Уточню: {dm} ми поставили \"{text}\" як орієнтир, а не тверду обіцянку. "
                         "Давайте зараз узгодимо дату.",
           "say_proposal": "Уточню: {dm} ми обговорили \"{text}\" як пропозицію, а не тверду обіцянку. "
                           "Давайте зараз про це домовимось.",
           "say_date": "У моїх нотатках від {dm}: \"{text}\". Давайте звіримо, яка дата у нас обох."},
}


def _due(it: dict) -> str:
    """The item's due as the register says it, else the due date the notes recorded (YYYY-MM-DD)."""
    due = str(it.get("due") or "").strip()
    if due:
        return due
    d = terms_of(it).get("due")
    return d[1].isoformat() if d else ""


def reply(hit: dict, lang: str) -> str:
    """The ready reply in the call's output language (en or uk; another language gets the English one)."""
    tx = TEXT["uk" if lang == "uk" else "en"]
    dm, _title = _call_label(hit["item"])
    dm = dm or ("раніше" if lang == "uk" else "earlier")
    text = str(hit["item"].get("text") or "").strip().rstrip(".")
    if hit["reason"] == "condition":
        out = tx["say_condition"].format(dm=dm, text=text, cond=hit["condition"])
        return out + (tx["say_open"] if hit["state"] == "open" else tx["say_unknown"])
    if hit["reason"] == "target":
        return tx["say_proposal" if hit.get("kind") == "proposal" else "say_target"].format(dm=dm, text=text)
    due = _due(hit["item"])
    if due and due.lower() not in text.lower():
        text = "{} ({})".format(text, due)
    return tx["say_date"].format(dm=dm, text=text)


def card(hit: dict, *, t: str, src: str, who: str, ui_lang: str, call_lang: str, uid: str) -> dict:
    """The window item: the gist and labels in the window language, the reply in the call's output language, the
    agreed wording, the condition and its known state, the sources (call and date, call notes)."""
    tx = TEXT["uk" if ui_lang == "uk" else "en"]
    it = hit["item"]
    dm, title = _call_label(it)
    head = tx["said"] if hit["reason"] == "target" else tx["agreed"]      # a target was said, not agreed
    agreed = "{}{}: {}".format(head, (" " + dm) if dm else "", str(it.get("text") or "").strip())
    due = _due(it)
    if due and due.lower() not in agreed.lower():
        agreed += " ({})".format(due)
    items = [agreed]
    if hit["reason"] == "target":
        items.append(tx["kind_proposal"] if hit["kind"] != "target" else tx["kind_target"])
    if hit["condition"]:
        st = hit["state"] or "unknown"
        state = tx["open"].format('"' + str((hit.get("state_item") or {}).get("text") or "") + '"') if st == "open" \
            else tx[st]
        items.append("{}: {} ({})".format(tx["condition"], hit["condition"], state))
    srcs = [" ".join(x for x in (tx["call"], dm, title) if x)]
    if it.get("source") == "notes":
        srcs.append(tx["notes"])
    items.append("{}: {}".format(tx["source"], ", ".join(s for s in srcs if s)))
    return {"schema_version": 1, "engine": "app", "kind": "agreement_mismatch", "level": "info", "uid": uid,
            "t": t, "at": t, "src": src, "who": who, "gist": tx["gist"], "phrase": reply(hit, call_lang),
            "items": items, "topic": str(it.get("text") or "")[:80], "reason": hit["reason"], "commitment": it.get("id", ""),
            "note": tx["note"]}
