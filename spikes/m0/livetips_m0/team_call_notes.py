"""PB-451 (parity E7, M21; Mac PB-329): what the lead's page of a colleague's call shows, read from the server's answer.
The rules are the Mac's TeamCallNotes.swift. The summary on the server is the call's whole notes file, so it is read with
the owner's own parser (`callnotes.parse_meeting`) and list rule (`call_lists.resolve`) into the blocks of the owner's
call page; the other sections of the notes, or the whole text when it has no "## Meeting notes", become plain blocks
(headings, items, paragraphs) with every Markdown mark taken off. Pure: no file, no request, no log.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import call_lists as CL
from . import callnotes as CN

# "I", "me", "you" and their Ukrainian forms as an owner in the notes: the person whose call it is.
FIRST_PERSON = {"i", "me", "you", "myself", "я", "мене", "мені", "ти", "ви", "тобі", "вам"}
PEOPLE_HEADS = ("participants", "учасники")
OURS_WORDS, THEIRS_WORDS = ("ours", "наші"), ("theirs", "їхні")
TIME_RX = re.compile(r"^\[([0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?)\]\s*")
END_TIME_RX = re.compile(r"\s*\[([0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?)\]\s*$")
NOTES_KEYS = ("tldr", "recap", "recap_note", "decisions", "actions", "open", "risks", "topics", "unclear", "changed", "threads", "client_recap")


def minutes(s: Any) -> int:
    """Seconds to whole minutes, to the nearest one (the owner's page: at least 1); 0 stays 0."""
    n = s if isinstance(s, (int, float)) and not isinstance(s, bool) else 0
    return 0 if n <= 0 else max(1, int(n / 60 + 0.5))


def whose(who: Any, owner: str) -> str:
    w = who.strip() if isinstance(who, str) else ""
    return owner if owner and w.lower() in FIRST_PERSON else w


def _timed(s: str) -> Tuple[str, str]:
    """A leading or closing "[10:06:29]" taken off as the time."""
    for rx in (TIME_RX, END_TIME_RX):
        m = rx.search(s)
        if m:
            return m.group(1), (s[:m.start()] + s[m.end():]).strip()
    return "", s


def people(notes: str) -> dict:
    """The participants line of the notes' header, "**Participants:** ours: Mike; theirs: Emily, David" (or names only)."""
    out: Dict[str, List[str]] = {"ours": [], "theirs": [], "other": []}
    for raw in (notes or "").split("\n"):
        l = raw.strip()
        if l.startswith("## "):
            break
        m = re.match(r"^\*\*([^*]+):\*\*\s*", l)
        if not m or m.group(1).strip().lower() not in PEOPLE_HEADS:
            continue
        for part in l[m.end():].split(";"):
            s, side = part.strip(), "other"
            for key, words in (("ours", OURS_WORDS), ("theirs", THEIRS_WORDS)):
                w = next((x for x in words if s.lower().startswith(x + ":")), None)
                if w:
                    side, s = key, s[len(w) + 1:]
            out[side] += [n.strip() for n in s.split(",") if n.strip()]
        break
    return out


def blocks(notes: str, skip_meeting_notes: bool = False) -> List[dict]:
    """The notes as plain blocks: no "#" marks, no list markers, no bracketed times (they go to `t`). Left out: the header
    (the page header says it once), the "## Meeting notes" section when `skip_meeting_notes` (the page shows it as blocks),
    "### Evidence" (the code's JSON) and the coverage line."""
    out: List[dict] = []
    in_meeting = in_evidence = seen_section = False
    for raw in (notes or "").split("\n"):
        l = raw.strip()
        if not l:
            continue
        if l.startswith("Coverage: "):
            in_meeting = False
            continue
        h = re.match(r"^(#{1,6})\s+", l)
        if h:
            level, title = len(h.group(1)), l[h.end():].strip()
            if level == 1:
                continue                                  # "# Call notes: <title>": the page header has the title
            if level == 2:
                seen_section, in_meeting, in_evidence = True, title.lower() == "meeting notes" and skip_meeting_notes, False
            if level >= 3:
                in_evidence = title.lower().startswith("evidence")
            if in_meeting or in_evidence:
                continue
            t, text = _timed(CL.plain(title))
            if text:
                out.append({"kind": "heading", "t": t, "text": text})
            continue
        if in_meeting or in_evidence:
            continue
        if not seen_section and re.match(r"^\*\*[^*]+:\*\*", l):
            continue                                       # the header lines
        if l.startswith("{") and l.endswith("}"):
            continue                                       # a JSON line outside Evidence
        l = re.sub(r"^(>\s*)+", "", l)
        kind = "text"
        m = re.match(r"^([-*•+]|[0-9]{1,2}[.)])\s+", l)
        if m:
            kind, l = "item", re.sub(r"^\[[ xX]\]\s+", "", l[m.end():])        # a check box
        t, text = _timed(l.strip())
        text = CL.plain(text)
        if text:
            out.append({"kind": kind, "t": t, "text": text})
    while out and out[-1]["kind"] == "heading":            # a heading with nothing under it
        out.pop()
    return out


def _parse(body: str) -> Optional[dict]:
    mn = CN.parse_meeting(body) if body else None
    return mn if mn and any(mn.get(k) for k in NOTES_KEYS) else None


def page(d: dict, owner: str = "") -> dict:
    """The page of a colleague's call. `owner`: the name of the person whose call it is ("" when unknown)."""
    body = d.get("summary") if isinstance(d.get("summary"), str) else ""
    notes = _parse(body)
    mine = CL.resolve([], body or None)
    lists = dict(mine)
    if d.get("decisions"):
        lists["decision_items"] = CL.decision_items([{"text": x["text"], "by": x["who"]} for x in d["decisions"]])
        lists["decisions_from"] = "pm"
    lists["decision_items"] = [dict(i, by=whose(i.get("by"), owner)) for i in lists["decision_items"]]
    lists["decisions"] = [i["text"] for i in lists["decision_items"]]
    done: List[bool] = []
    if d.get("tasks"):
        seen, tasks = set(), []
        for x in d["tasks"]:
            if x.get("status") == "dropped":               # a dropped task is gone from the owner's page too
                continue
            text = CL.plain(x.get("text"))
            if not text or CL.is_nothing(text) or text.lower() in seen:
                continue
            seen.add(text.lower())
            tasks.append({"owner": whose(CL.plain(x.get("who")), owner), "text": text, "due": x.get("due") or "", "mine": None, "t": ""})
            done.append(x.get("status") == "done")
        lists["tasks"], lists["tasks_from"] = tasks, "pm"
    else:
        lists["tasks"] = [dict(t, owner=whose(t["owner"], owner)) for t in mine["tasks"]]
        done = [False for _ in lists["tasks"]]
    if d.get("risks"):
        lists["risk_items"] = CL.clean_items([{"text": x["text"]} for x in d["risks"]])
        lists["risks_from"] = "pm"
    lists["risks"] = [i["text"] for i in lists["risk_items"]]
    server = [p for p in d.get("participants") or [] if isinstance(p, dict) and (p.get("name") or "").strip()]
    ppl = ({"ours": [p["name"] for p in server if p.get("internal")], "theirs": [p["name"] for p in server if not p.get("internal")], "other": []}
           if server else people(body))
    return {"notes": notes, "lists": lists, "task_done": done, "rest": blocks(body, notes is not None), "people": ppl,
            "minutes": minutes(d.get("duration_s"))}


def tabs(d: dict, p: dict, analysis_allowed: bool) -> List[str]:
    """The sections of the page, in order. One Analysis: the call's numbers and, where the level allows, its analysis."""
    return (["summary"] + (["discussed"] if p["notes"] is not None and p["rest"] else []) + ["decisions", "tasks", "risks", "sheet"]
            + (["sales"] if d.get("sales") else []) + (["analysis"] if d.get("analysis") or analysis_allowed else []))
