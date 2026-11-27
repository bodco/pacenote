"""PB-112 (SX5): the Meeting Sheet of a sales call prepared by the call's method (rules/sales.yaml > prep.gaps).

Only when the sheet was built with Sales on (sheet["sales"], set by build.py). For every criterion of the method in
the Qualification block that is not known yet (level other than green):
- a question for the call, q-method-<key> in the Questions block (the criterion's first ask), unless a question about
  the criterion is already there (the budget question of settings.auto_questions stays as it is);
- a row f-gap-crit-<key> on top of the Gaps block: "<criterion>: unknown, ask on the call" (or "partly known"), then
  what is known with its sources, what is missing, where else to look and the question;
- a not_found criterion fact gets value.ask, so the app says "Unknown, ask on the call" instead of "Not found".
The rows and questions follow the criteria: a criterion that becomes known (or leaves the method) loses its row and
question, unless the user edited them; a deleted one never comes back. Sales off: clear() takes back what is left.
Review round 1: a fact the PM typed in (status edited) is known; a red one reads "known, a risk"; an approach method
(judge: seller, Challenger) gets nothing (prepares()). The live brief leaves the rows out (derive.render_md) and
brief_covers() skips the method's checklist questions.
"""
import datetime as _dt
from typing import Dict, List, Optional, Tuple

from . import readiness as R

GAP_PREFIX = "f-gap-crit-"
Q_PREFIX = "q-method-"
R_LEVELS = ("green", "yellow", "red", "unknown")


def active(sheet: dict) -> bool:
    return isinstance(sheet.get("sales"), dict)


def _lang(sheet: dict) -> str:
    lang = str(sheet.get("language") or "en")[:2]
    return lang if lang in ("en", "uk") else "en"


def _t(d, lang: str) -> str:
    d = d if isinstance(d, dict) else {}
    return str(d.get(lang) or d.get("en") or "")


def _ask(crit: dict, lang: str) -> str:
    asks = (crit.get("ask") or {}).get(lang) or (crit.get("ask") or {}).get("en") or []
    return str(asks[0]) if asks else ""


def _ours(f: dict, prefix: str) -> bool:
    """A row or question of this module the user did not edit (those are kept as they are)."""
    return str(f.get("id", "")).startswith(prefix) and f.get("origin") == "readiness" and f.get("status") != "edited"


def _sentence(s: str) -> str:
    s = s.strip()
    return s if not s or s[-1] in ".?!" else s + "."


def prepares(sheet: dict, rules: dict) -> bool:
    """The sheet is prepared by its method: Sales on, a visible Qualification block, and a method about the client
    (an approach such as Challenger, judge: seller, lists the seller's own moves: nothing to find out before the call)."""
    qual = R._block(sheet, "qualification")
    if not active(sheet) or qual is None or qual.get("visible", True) is False:
        return False
    return ((rules.get("sales_methods") or {}).get(R._method(rules, qual)) or {}).get("judge") != "seller"


def open_criteria(sheet: dict, rules: dict) -> List[Tuple[dict, str, Optional[dict]]]:
    """(criterion, level, fact) of the method's criteria not known yet, in the method's order. No visible
    Qualification block: none (a hidden block is not asked about, like settings.auto_questions); an approach
    method (judge: seller): none."""
    if not prepares(sheet, rules):
        return []
    qual = R._block(sheet, "qualification")
    out = []
    for c in R._criteria(rules, R._method(rules, qual)):
        level, fact = R._level(qual, c["key"])
        if level != "green":
            out.append((c, level, fact))
    return out


def _known(fact: Optional[dict], level: str) -> bool:
    from .derive import is_placeholder
    if not fact or is_placeholder(fact.get("text")):
        return False
    if fact.get("status") == "edited":
        return True                   # the PM typed it in (the app has no level picker, the level stays unknown)
    return level != "unknown" and fact.get("status") != "not_found"


def row(crit: dict, level: str, fact: Optional[dict], gaps: dict, lang: str, checked_at: str) -> dict:
    """One Gaps row of a criterion: never an empty "Not found", always what to do about it."""
    words = gaps.get("words") or {}
    places = gaps.get("places") or {}
    look = gaps.get("look") or {}
    key = crit["key"]
    name = _t(crit.get("name"), lang) or key
    known = _known(fact, level)
    risk = known and level == "red"   # known, just bad ("No budget this year"): not "partly known"
    state = _t(words.get("risk" if risk else "partial" if known else "unknown"), lang)
    where = [p for p in (look.get(key) or look.get("default") or []) if p in places]
    ask = _ask(crit, lang)
    parts = []
    if known:
        parts.append(f"{_t(words.get('known'), lang)}: {fact['text']}")
    explain = _t(crit.get("explain"), lang)
    if explain and not risk:
        parts.append(f"{_t(words.get('missing'), lang)}: {explain}")
    if where:
        parts.append(f"{_t(words.get('look'), lang)}: " + ", ".join(_t(places[p], lang) for p in where))
    if ask:
        parts.append(f"{_t(words.get('ask'), lang)}: {ask}")
    r = {"id": GAP_PREFIX + key, "label": f"{name}: {state}", "text": " ".join(_sentence(p) for p in parts),
         "source_ids": list(fact.get("source_ids") or []) if known else [],
         "locator": dict(fact.get("locator") or {}) if known else {}, "checked_at": checked_at, "status": "found",
         "origin": "readiness", "value": {"key": key, "level": level if level in R_LEVELS else "unknown",
                                          "look": where, "ask": ask}}
    if fact:
        r["about"] = fact["id"]
    if known and fact.get("from_web"):
        r["from_web"] = True          # PB-37: the row copies a researched fact's text, so it stays local like it
    return r



def clear(sheet: dict) -> None:
    """Sales off: the rows, questions and value.ask this module wrote go away (edited ones stay)."""
    for b in sheet.get("blocks") or []:
        if b.get("type") in ("questions", "gaps"):
            b["facts"] = [f for f in b.get("facts") or [] if not (_ours(f, Q_PREFIX) or _ours(f, GAP_PREFIX))]
        if b.get("type") == "qualification":
            for f in b.get("facts") or []:
                if isinstance(f.get("value"), dict):
                    f["value"].pop("ask", None)


def apply(sheet: dict, rules: dict, today: R.DateLike = None) -> Dict[str, List[str]]:
    """Questions and Gaps rows by the method. Idempotent. Returns the question and row ids now on the sheet."""
    if not active(sheet):
        clear(sheet)
        return {"questions": [], "gaps": []}
    lang = _lang(sheet)
    gaps_rules = rules.get("sales_gaps") or {}
    day = (R._date(today) or _dt.date.today()).isoformat()
    open_ = open_criteria(sheet, rules)
    want = {c["key"] for c, _, _ in open_}
    deleted = {x for x in sheet.get("deleted_facts") or [] if isinstance(x, str)}
    # not_found criterion facts: the question to ask instead of "Not found" (the app shows it); others lose it
    qual = R._block(sheet, "qualification")
    for f in (qual or {}).get("facts") or []:
        if isinstance(f.get("value"), dict):
            f["value"].pop("ask", None)
    for c, _, f in open_:
        if f and f.get("status") == "not_found":
            f.setdefault("value", {})["ask"] = _ask(c, lang) or _t((gaps_rules.get("words") or {}).get("unknown"), lang)
    # questions for the call: one per open criterion not asked yet
    q = R._block(sheet, "questions")
    if q is not None:
        q["facts"] = [f for f in q.get("facts") or [] if not (_ours(f, Q_PREFIX) and (f.get("value") or {}).get("key") not in want)]
    present = {f["id"] for _, f in R._facts(sheet)}
    # the settings' own question about a criterion (q-readiness-budget) deleted by the user: no method one instead
    settings_q = {}
    for aq in (rules.get("settings") or {}).get("auto_questions") or []:
        settings_q.setdefault(aq.get("criterion"), set()).add(aq.get("id"))
    qids = []
    for c, _, _ in open_:
        qid = Q_PREFIX + c["key"]
        if qid in present:
            qids.append(qid)
            continue
        ask = _ask(c, lang)
        if q is None or not ask or qid in deleted or settings_q.get(c["key"], set()) & deleted or R._asked(sheet, c["key"]):
            continue
        q["facts"].append({"id": qid, "label": _t(c.get("name"), lang) or c["key"], "text": ask, "source_ids": [],
                           "locator": {}, "checked_at": day, "status": "found", "origin": "readiness",
                           "value": {"key": c["key"]}})
        qids.append(qid)
    # the Gaps rows, on top of the block in the method's order; a sheet without the block (the PM removed it, or a
    # preset without it) gets none: the block is never put back by itself
    g = R._block(sheet, "gaps")
    if g is None:
        return {"questions": qids, "gaps": []}
    rest = [f for f in g.get("facts") or [] if not _ours(f, GAP_PREFIX)]
    kept = {f["id"] for f in rest}
    rows = [row(c, lvl, f, gaps_rules, lang, day) for c, lvl, f in open_
            if GAP_PREFIX + c["key"] not in kept and GAP_PREFIX + c["key"] not in deleted]
    g["facts"] = rows + rest
    return {"questions": qids, "gaps": [r["id"] for r in rows]}
