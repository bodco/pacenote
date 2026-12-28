"""Pacenote 0.8.5 (owner: "summaries that never drop details, so the context is not lost"): full notes of one call,
written once after the call, which later preparations read instead of the whole transcript (rules/notes.yaml).

  python -m livetips_m0.callnotes --md <transcript.md> [--model claude-sonnet-5-5] [--lang auto|<code>]

Writes <stem>.notes.md next to the transcript. Two guards against lost details:
1. The transcript is read in parts (about 25,000 characters each, on line breaks), each part gets its notes, then
   one pass merges them by topic.
2. A coverage check: every number, date, time, ticket key, domain or address, and every question of the call is
   looked up in the notes; the missing ones go back to the model with their transcript lines, and it adds them
   where they belong. The notes end with the coverage line ("Coverage: numbers 41/42, keys 6/6, questions 14/15").
0.9.5.2: one more request writes ## Meeting notes (readable, grouped, every item with its time) at the top of the
notes; --meeting writes only that section for an older call (rules/notes.yaml, schema 2).
Prints one JSON line {"ok", "path", "coverage", "cost_usd", "error"}.
PB-377: one run per call at a time; a second one makes no request, prints {"ok": false, "busy": true} and exits with 75.
"""
import argparse
import contextlib
import hashlib
import json
import collections
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import call_language, call_layout, filelock, prepfail, prompt_additions as PA, routing, thread_files
from . import rehearsal_memory as RM
from .transcript import hms_to_s, muted_spans
from typing import Dict, List, Optional

PART_CHARS = 25_000
LANGS = call_language.NAMES


def call_title(md, text: str = "") -> str:
    """The call's title as the person typed it: the transcript header's "# Live transcript: <title>" (QA call 21.12:
    the notes said "zoom live test with northwind", the file name's slug); the slug only for a transcript without it."""
    m = re.match(r"\ufeff?# Live transcript:[ \t]*(.+)", text or "")
    t = re.sub(r"\.app$", "", m.group(1).strip()) if m else ""
    return t or re.sub(r"^\d{4}-\d\d-\d\d-\d{4}-", "", Path(str(md)).name.split(".")[0]).replace("-", " ")


def call_lang(text: str, default: str = "uk") -> str:
    """0.9.1 (owner): the notes are written in the language the call was held in, not the app's interface language.
    The majority of the transcript lines' language tags ("[13:01:04] Я (uk): ..."), else the header's first language."""
    tags = call_language._TAG.findall(text)
    if tags:
        return collections.Counter(tags).most_common(1)[0][0]
    m = call_language._HEADER.search(text)
    return m.group(1) if m else default

def notes_lang(md: Path, text: str, lang: str = "auto", meta: dict = None) -> str:
    """PB-32 (FB2, D56): `auto` is the call's output language (rules/output_language.yaml): the PM's choice for this call,
    else the dominant language of the call (the line-tag majority until the recorder stores one), never the interface
    language. An explicit code is taken as given."""
    c = call_language.normalize(lang)
    if c:
        return c
    tr = md.parent / md.name.replace(".named.md", ".md")
    out = call_language.output_language(tr, text, meta)
    return internal_language(md, tr, out)


def internal_language(md: Path, tr: Path, resolved: str) -> str:
    """PB-256 (owner rule): the notes of an internal call (notes_check.is_internal) are in INTERNAL_LANGUAGE unless the
    PM chose a language for this call. When that differs from the PB-32 language, it is kept as the call's choice
    (set_by "internal"), so the rest of the call follows and no artifact shows as out of date; the toggle changes it."""
    from . import notes_check as NC
    try:
        if call_language.read_sidecar(tr)["output_language"] or not NC.is_internal(NC.sheet_of(md)):
            return resolved
        if resolved != NC.INTERNAL_LANGUAGE:
            call_language.write_sidecar(tr, output_language=NC.INTERNAL_LANGUAGE, set_by="internal")
        return NC.INTERNAL_LANGUAGE
    except Exception as e:  # noqa: BLE001  the notes are written whatever happens
        print("internal language: " + str(e)[:200], file=sys.stderr)
        return resolved


def _written_in(md: Path, artifact: str, lang: str) -> None:
    """PB-32: remember the language an artifact was written in (the per-call sidecar); never fails the notes."""
    try:
        call_language.write_sidecar(md.parent / md.name.replace(".named.md", ".md"), artifact=artifact, written_in=lang)
    except Exception as e:  # noqa: BLE001
        print("language sidecar: " + str(e)[:200], file=sys.stderr)


PART_SYS = """You take notes of one part of a work call for the project manager (the PM, "Я" or "Me" in the transcript).
These notes replace the transcript for later preparations, so nothing that matters may be lost. Write in {LANG};
keep quotes, names, product and ticket names, numbers, dates, times and addresses exactly as said (quotes in the
original language). Speech recognition garbles names: keep the spelling and add the likely name in brackets.
Speaker labels can be wrong. Never invent. No long dashes.
{NAMES}
Use these headings:
### Topics
For every topic: who said what (by name), the numbers and dates, what was decided or left open, 1-3 short quotes.
### Questions
Every question: who asked whom, the answer (fully / partly / not answered) and what exactly was answered.
Between a "--- microphone muted HH:MM:SS ---" ("--- мікрофон вимкнено ...") line and the next "microphone on"
("мікрофон увімкнено") or "microphone muted until the end of the call" ("мікрофон вимкнено до кінця дзвінка") line,
which ends the span, the PM's microphone was off in Pacenote: the PM's words there are not in the transcript,
so a question to the PM in that span is "not heard (mic muted)", never "not answered".
### Decisions
Who decided: the decision (the name only when it is clear).
### Action items
Owner: what, by when (as said).
### Promises
Ours (the PM's team) and theirs, with dates.
### Concerns and mood
### Facts and numbers
Every number, date, time, estimate, price, ticket key, domain, address, version said in this part, one line each,
with what it refers to."""

MERGE_SYS = """You merge the notes of the parts of one work call into the call's full notes. Keep every detail of every
part (numbers, dates, names, quotes, questions and their answers): merging means grouping by topic and removing
exact repeats, never shortening. Write in {LANG}. No long dashes. Start with ## Summary: the title, date, time, length
and participants above it are written by the app (PB-256), never by you.
## Summary
5-8 lines: what the call was about and what came out of it.
Then these sections: ## Topics, ## Questions, ## Decisions, ## Action items, ## Promises, ## Concerns and mood,
## Open after the call, ## Facts and numbers."""

FIX_SYS = """These details of the call are missing from its notes. Add each one where it belongs in the notes (the
right topic, question, action item or the Facts and numbers list), with what it refers to, using the transcript
lines given. Change nothing else. Answer with the full notes. Write in {LANG}. No long dashes."""

# PB-174: the coverage fix asks for the additions only (the full notes again took the longest of all requests, about
# as long as writing them); the code puts each line under its heading, so nothing already in the notes can change or go.
FIX_ADD_SYS = """These details of the call are missing from its notes. For each one write one line to add, with what
it refers to, using the transcript lines given, and the heading of the notes it belongs under (the right topic,
question, action item or the Facts and numbers list). Answer only with the additions, nothing else, in this form:
@@ <the heading line copied exactly from the notes>
- <line to add>
Write in {LANG}. No long dashes."""

_ADD_AT = re.compile(r"^@@\s*(.+?)\s*$")


def _head_key(line: str) -> str:
    return norm(line.strip().lstrip("#").strip().rstrip(":"))


def add_lines(notes: str, answer: str) -> Optional[str]:
    """PB-174: the notes with the fix answer's lines added under their headings (an unknown heading: under Facts and
    numbers, or a new one at the end); None when the answer is not in that form (no "@@" heading, for example the full
    notes again) or has no line to add, so the caller falls back to the full rewrite. Never removes or changes a line."""
    adds: List[tuple] = []
    head = None
    for raw in answer.splitlines():
        m = _ADD_AT.match(raw.strip())
        if m:
            head = m.group(1)
        elif head is not None and raw.strip() and not raw.strip().startswith(("```", "#")):
            line = raw.strip()
            adds.append((head, line if line.startswith(("-", "*")) else "- " + line))
    if not adds:
        return None
    lines = notes.rstrip("\n").split("\n")
    heads = [(i, len(l) - len(l.lstrip("#")), _head_key(l)) for i, l in enumerate(lines) if l.startswith("#")]
    facts = next((i for i, _, k in heads if k == "facts and numbers"), None)
    by_at: Dict[int, List[str]] = {}
    tail: List[str] = []
    for h, line in adds:
        at = next((i for i, _, k in heads if h and k == _head_key(h)), facts)
        if at is None:
            tail.append(line)
        else:
            by_at.setdefault(at, []).append(line)
    for at in sorted(by_at, reverse=True):          # from the bottom, so the earlier indexes stay right
        level = len(lines[at]) - len(lines[at].lstrip("#"))
        end = next((i for i, lv, _ in heads if i > at and lv <= level), len(lines))
        while end > at + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = by_at[at]
        heads = [(i + (len(by_at[at]) if i >= end else 0), lv, k) for i, lv, k in heads]
    if tail:
        lines += ["", "## Facts and numbers"] + tail
    return "\n".join(lines) + "\n"


def _found(c: dict) -> int:
    return sum(c[k][0] for k in ("numbers", "keys", "addresses", "questions"))


MEETING_SYS = """You write the meeting notes of one work call that people will read (Pacenote 0.9.5.2, owner:
"readable meeting notes, grouped by best practice, no important detail lost, not overloaded"). You get the call's full
notes (they keep every detail) and its transcript with times. Write in {LANG}. No long dashes. Never invent.
Rules:
- Short, plain sentences. Group by topic, not by the order of speaking. Merge repeats.
- Keep what a reader needs: who, numbers, dates, decisions, owners. Leave out small talk and filler.
- Not overloaded: every action item said (PB-256: they are the call's only task list, one task a line), at most 5 open questions,
  at most 5 risks, 2-4 points per topic, one line each. A detail that does not change what a reader does or knows stays in the full notes.
- Never write "heard", "unclear", "(heard ...)" or "inaudible" inside the notes. Speech recognition garbles names: write
  the real name (use the names below and the full notes); what stays doubtful goes once into ### Unclear at the end.
- A voice labeled "Speaker N" was not named: in the text call that person "the client" (or "a colleague" when it is
  clearly our side), in {LANG}; as an action item owner "us" or "them" as below. Never a person's name guessed from the
  invite, the project or what was said.
- Every item starts with the time of the transcript line where it was said, copied as [HH:MM:SS] (not in ### Recap).
- Use EXACTLY these headings in English (the app reads them), the text under them in {LANG}. Leave out a heading
  that has nothing under it, except TL;DR, Recap and Topics.
{NAMES}
Format:
## Meeting notes
### TL;DR
2-3 sentences: what the call was about and what came out of it.
### Recap
3-6 numbered points that answer a colleague who missed the call and asks "what happened on the call?". Tell it the
way the PM would retell it to a teammate: plain spoken words, from the PM's side ("I asked", "they said" is fine), in
the order of the call. Each point: "1. **Short title.** 2-4 sentences: what was said or asked, what came of it, the
numbers and names that matter, and who now waits for what from whom." No times here. You may end with one line
without a number on where things stand overall (for example: no blockers, moving on).
### Decisions
- [HH:MM:SS] **Who decided**: the decision (the person who made or confirmed it, several names joined with ", "; when
  nobody is clear, write the decision alone, without a name)
### Action items
- [HH:MM:SS] **Owner**: what (due: YYYY-MM-DD, only if a day was said)
  One line per commitment: a task someone will do after the call; the same task said twice is one line. A status or a
  fact ("the fix is live", "the payments work now") is no action item. Owner: the named person who will do it, else
  "us" or "them" (in {LANG}); never "Speaker 2", never a company or anyone who was not on the call. A day said in
  words ("tomorrow", "Friday", "next week") is written as its date, read with the calendar below; "next Wednesday"
  is the first Wednesday after the call day, as "Wednesday" is.
### Evidence
- {"list": "decision", "n": 1, "t": "HH:MM:SS", "quote": ""}
- {"list": "action", "n": 1, "t": "HH:MM:SS", "quote": "", "side": "", "person": true, "status": false}
- {"list": "promise", "n": 1, "t": "HH:MM:SS", "quote": "", "side": "", "person": true, "status": false}
  Right after ### Action items, never left out when there are decisions, action items or promises (the app does not
  read it as notes; without it no decision, action item or promise is kept). One line per item of ### Decisions (list
  "decision"), of ### Action items (list "action") and of the numbered # PROMISES of the input (list "promise", n its
  number there; PB-259), each in its order (n starts again at 1 in each list), each one JSON object on one
  line; an item without its line is not kept. quote: the exact words of the transcript the item rests on, copied in
  the transcript's own language, never translated or retold (one line, max 200 characters); t: the time of that
  transcript line; side (action items only): "us" when the PM's side does it, "them" when the other side does;
  person: false when the owner you wrote is a company, a team or a product, not a person; status: true when the item
  is a state or a fact, not a task. The app checks every quote against the transcript: an item that no words of the
  transcript back is no decision or action item, leave it out. Inside text values use « » for quotes, never a
  straight double quote.
### Open questions
- [HH:MM:SS] a question or blocker left open (a question to the PM asked while the PM's microphone was muted in
  Pacenote, between a "--- microphone muted HH:MM:SS ---" line and the next "--- microphone on" or "--- microphone muted
  until the end of the call" line, is not open: the PM's answer was not recorded)
### Risks
- [HH:MM:SS] a conditional threat said on the call: what may go wrong and what it depends on, max 16 words ("the
  pilot moves if the accounts come after Friday"). Not every problem is a risk: a bug being fixed now is not.
### Topics
4-8 topics in the call's order, each:
#### Topic title [HH:MM:SS]
Outcome: one line.
- [HH:MM:SS] 2-4 points: who said what, numbers, dates
### Unclear
- one line per doubtful name or fact (leave the heading out when nothing is doubtful)
### Decision register
- {"n": 1, "area": "", "door": "", "context": "", "replaces": 0}
  One line per item of ### Decisions, in the same order (n = its number, from 1), each one JSON object on one line.
  area: one of AREAS below when one fits (copied exactly), else a short area of 1-3 words; door: "one-way" or
  "two-way" ONLY when said outright on the call, else ""; context: one short sentence, from the transcript, on why or
  in what situation it was decided; replaces: the number of the ACTIVE DECISION below that this decision really
  replaces (contradicts or reverses it; not a related topic or a refinement), else 0. Leave the heading out when
  there are no decisions. Inside text values use « » for quotes, never a straight double quote.
{INTERNAL}{CAL}
Example of one topic:
#### Pilot readiness [10:06:12]
Outcome: the pilot starts November 10 if the test accounts come by Friday.
- [10:06:18] David's manager needs one more approval, as the accounts reach finance data.
- [10:06:29] David can send them Friday if the permissions list comes today.
Answer with the section only, starting with "## Meeting notes"."""
MEETING_TAIL = 'Answer with the section only, starting with "## Meeting notes".'

# PB-153 (rules/commitments.yaml > agreement_terms): with the Agreement check on, the notes model records the terms of
# each action item; the live path only compares these fields. Placed last, so a cut answer loses only this section.
TERMS_SYS = """### Agreement terms
- {"n": 1, "kind": "decision", "condition": "", "due": "", "quote": ""}
  One line per item of ### Action items, in the same order (n = its number, from 1), each one JSON object on one line.
  kind: "decision" (agreed as a firm commitment), "assumption" (what both sides take as given), "target" (a date or a
  goal we aim for, not promised) or "proposal" (offered or "we will try", not agreed). condition: the condition said
  aloud for it, copied in the speaker's words ("if we get the API credentials"), else "". A courtesy or hedge ("if it
  helps", "if possible") and an indirect question or a request ("ask Mike if the budget is approved") are no condition.
  due: the due date as YYYY-MM-DD only when a day was said, read with the calendar below, else "". quote: the exact
  words of the transcript the kind, condition and due rest on (one line, max 200 characters). When unsure: kind "",
  condition "", due "". Never invent. Inside text values use « » for quotes, never a straight double quote.
{CAL}
"""
TERMS_HEAD = "### Agreement terms"
TERM_KINDS = ("decision", "assumption", "target", "proposal")


def calendar_of(name: str) -> str:
    """The call day and the next 21 days with their weekdays, so the model copies a date and never counts days."""
    import datetime as _dt
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)", Path(str(name)).name)
    if not m:
        return "Calendar: the call date is not known, so due is \"\" unless a full date was said."
    try:
        d0 = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return "Calendar: the call date is not known, so due is \"\" unless a full date was said."
    days = ["{} {}".format((d0 + _dt.timedelta(i)).isoformat(), (d0 + _dt.timedelta(i)).strftime("%A")) for i in range(22)]
    return "Calendar (the first line is the call day):\n" + "\n".join(days)


def _norm_quote(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[«»\"“”„'ʼ’`]", "", str(s or "").lower())).strip()


def _iso(s: str) -> str:
    import datetime as _dt
    s = str(s or "").strip()
    try:
        return _dt.date.fromisoformat(s).isoformat() if len(s) == 10 else ""
    except ValueError:
        return ""


def take_terms(notes: str, transcript: str) -> tuple:
    """PB-153: (the notes without ### Agreement terms, {action number: terms}). Validation only, nothing is read from
    the words here: a kind outside the four is none, a due that is not a real YYYY-MM-DD date is none, and a line whose
    quote is not in the transcript (case, spaces and quote marks aside) keeps no kind, condition or due."""
    lines, out, on, keep = notes.split("\n"), {}, False, []
    said = _norm_quote(transcript)
    for l in lines:
        s = l.strip()
        if s.startswith("Coverage: "):          # the trailing coverage line is the notes', as in take_register()
            on = False
        if s.startswith("#"):
            on = s.lower().rstrip(":") == TERMS_HEAD.lower()
            if on:
                continue
        if not on:
            keep.append(l)
            continue
        if not s:
            continue
        body = re.sub(r"^[-*•]\s+", "", s)
        try:
            o = json.loads(body[body.find("{"):body.rfind("}") + 1])
            n = int(o.get("n") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
        quote = re.sub(r"\s+", " ", str(o.get("quote") or "")).strip()[:200]
        if n < 1 or not quote or len(_norm_quote(quote)) < 8 or _norm_quote(quote) not in said:
            continue
        kind = str(o.get("kind") or "").strip().lower()
        out[n] = {"kind": kind if kind in TERM_KINDS else "",
                  "condition": re.sub(r"\s+", " ", str(o.get("condition") or "")).strip()[:120],
                  "due_date": _iso(o.get("due")), "quote": quote}
    return "\n".join(keep), out

MEETING_HEAD = "## Meeting notes"
TIME_RX = re.compile(r"^\[(\d{1,2}:\d\d(?::\d\d)?)\]\s*")


def put_meeting(notes: str, section: str) -> str:
    """rules/notes.yaml (schema 2): the ## Meeting notes section goes before the first "## " section of the full notes,
    or replaces the one there. Everything else of the notes stays as it was."""
    section = section.strip()
    if not section.startswith(MEETING_HEAD):
        section = MEETING_HEAD + "\n" + section
    section = section.replace(chr(0x2014), "-")
    lines = notes.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == MEETING_HEAD), None)
    if start is not None:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ") or lines[i].startswith("Coverage: ")), len(lines))
        rest = lines[:start] + lines[end:]
    else:
        rest, start = lines, next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))
    return "\n".join(rest[:start] + section.split("\n") + [""] + rest[start:]).rstrip() + "\n"


def meeting_text(notes: str) -> str:
    """The ## Meeting notes section of the notes, "" when there is none."""
    lines = notes.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == MEETING_HEAD), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ") or lines[i].startswith("Coverage: ")), len(lines))
    return "\n".join(lines[start:end]).strip()


def _item(s: str) -> dict:
    m = TIME_RX.match(s)
    return {"t": m.group(1) if m else "", "text": s[m.end():].strip() if m else s.strip()}


def parse_meeting(notes: str) -> dict:
    """The section as data: tldr, decisions, actions, open, risks (schema 3), topics [{title, t, outcome, points}],
    unclear, changed (PB-55 G5: ### What changed). The same reading as the app's MeetingNotes.parse (LiveTipsCore)."""
    out = {"tldr": "", "recap": [], "recap_note": "", "decisions": [], "actions": [], "open": [], "risks": [], "topics": [], "unclear": [],
           "changed": [], "threads": [], "client_recap": []}
    keys = {"tl;dr": "tldr", "recap": "recap", "client recap": "client_recap",     # PB-256: internal calls, in English
            "decisions": "decisions", "action items": "actions", "open questions": "open",
            "risks": "risks", "ризики": "risks", "topics": "topics", "unclear": "unclear", "what changed": "changed",
            "questions during the call": "threads", "питання під час дзвінка": "threads"}
    cur = None
    for raw in meeting_text(notes).split("\n")[1:]:
        l = raw.strip()
        if not l:
            continue
        if l.startswith("### "):
            cur = keys.get(l[4:].strip().lower().rstrip(":"))
            continue
        if l.startswith("#### ") and cur == "topics":
            title = l[5:].strip()
            m = re.search(r"\s*\[(\d{1,2}:\d\d(?::\d\d)?)\]\s*$", title)
            out["topics"].append({"title": title[:m.start()].strip() if m else title, "t": m.group(1) if m else "",
                                  "outcome": "", "points": []})
            continue
        body = re.sub(r"^[-*•]\s+", "", l)
        bullet = body != l
        if cur == "tldr":
            out["tldr"] = (out["tldr"] + " " + body).strip()
        elif cur == "recap":   # 0.26.1: numbered points; a line without a number is the closing note
            n = re.match(r"^\d{1,2}[.)]\s+", body)
            if n or bullet:
                out["recap"].append(body[n.end():].strip() if n else body)
            else:
                out["recap_note"] = (out["recap_note"] + " " + body).strip()
        elif cur == "topics" and out["topics"]:
            tp = out["topics"][-1]
            m = re.match(r"^(?:\*\*)?(?:Outcome|Підсумок|Результат)(?:\*\*)?:\s*(?:\*\*)?\s*", body, re.I)
            if m and not bullet:
                tp["outcome"] = body[m.end():].strip()
            else:
                tp["points"].append(_item(body))
        elif cur in ("decisions", "actions", "open", "risks", "unclear", "changed", "threads"):
            out[cur].append(_item(body))
        elif cur == "client_recap":
            out[cur].append(body)
    return out


CLIENT_RECAP_SYS = """### Client recap
  Internal call only: when the team agreed what to tell the client, 3-6 lines in English ready to send to the client
  (no internal names, prices or opinions that were not agreed for the client). Leave the heading out otherwise.
"""


def make_meeting(md: Path, notes: str, transcript: str, lang: str, ask, names: str = "", store: dict = None,
                 agreements: bool = False, aliases: List[str] = (), box: dict = None) -> str:
    """One request: the readable ## Meeting notes from the full notes and the transcript with times. PB-153: with the
    Agreement check on, the same request also gives ### Agreement terms (take_terms reads it). PB-256: the same
    request gives ### Evidence (a quote per decision and action item), and the code checks the lists against the
    transcript (notes_check.verify); an internal call may add the English ### Client recap. PB-259: the full notes'
    ## Promises, numbered by code, get evidence lines in the same request and the same check
    (notes_check.check_promises); the checked lines go to box["promises"] for the caller (notes_check.put_promises),
    the unconfirmed ones to ### Unclear."""
    from . import notes_check as NC
    L = call_language.language_name(lang)
    active = active_decisions(md)
    sheet = NC.sheet_of(md)
    internal = NC.is_internal(sheet)
    sys_ = (MEETING_SYS.replace("{LANG}", L).replace("{NAMES}", names).replace("{CAL}", calendar_of(md.name))
            .replace("{INTERNAL}", CLIENT_RECAP_SYS if internal else ""))
    if agreements:
        sys_ = sys_.replace(MEETING_TAIL, TERMS_SYS.replace("{CAL}", "(the calendar is above)") + MEETING_TAIL)
    sys_ = PA.append(PA.append(sys_, "summary", store), "recap", store)   # PB-8
    promises = [p for p in NC.promise_items(notes) if not p["group"] and not p["nothing"]]
    plist = ("# PROMISES (the full notes' ## Promises, numbered by the app)\n"
             + "\n".join(f"{p['n']}. {p['raw']}" for p in promises) + "\n\n") if promises else ""
    user = f"Call file: {md.name}.\n\n{register_input(active, area_options(md))}\n\n{plist}# FULL NOTES\n{notes[:60000]}\n\n# TRANSCRIPT\n{transcript[:150000]}"
    sec = ask(sys_, user, 8000)   # PB-256: room for ### Evidence

    def no_promise_lines(s: str) -> bool:
        return bool(promises) and not any(k[0] == "promise" for k in NC.take_evidence(s or "")[1])
    retried = 0
    # fix round 5: items but no ### Evidence (skipped or cut): asked once more; the second answer is taken only when it
    # has evidence lines, else verify keeps none of the first one's items (its TL;DR, Recap and Topics stay).
    # PB-259: the same when the promises got no evidence line; the second answer then wins only with promise lines.
    first_bare = NC.lacks_evidence(sec)
    if first_bare or no_promise_lines(sec):
        retried = 1
        try:
            again = ask(sys_, user + "\n\nThe previous answer had no ### Evidence"
                        + (" lines for # PROMISES" if not first_bare else "") + ": give it right after ### Action items.", 8000)
        except Exception as e:  # noqa: BLE001
            print("meeting notes: the second ask failed: " + type(e).__name__, file=sys.stderr)
            again = ""
        if NC.take_evidence(again or "")[1] and (first_bare or not no_promise_lines(again)):
            sec = again
    i = sec.find(MEETING_HEAD)
    sec = sec[i:] if i >= 0 else MEETING_HEAD + "\n" + sec
    ev = NC.take_evidence(sec)[1]
    sec, stats = checked_meeting(sec, transcript, md, lang, aliases, sheet, active, internal,
                                 names + "\n" + NC.people_of(notes))     # PB-259 r1: the header's names too
    stats["retried"] = retried
    if NC.promise_block(notes) is not None:      # PB-259: the full notes' promises, checked like the lists
        checked, unclear, pst = NC.check_promises(notes, transcript, md, lang, aliases, ev=ev, actions_sec=sec,
                                                  gate=True, sheet=sheet, names=names)
        sec = NC.with_unclear(sec, unclear, lang)
        stats.update({"promise_" + k: v for k, v in pst.items()})
        if box is not None:
            box["promises"] = NC.promise_block(checked)
    print("notes check: " + " ".join(f"{k}={v}" for k, v in stats.items()), file=sys.stderr)   # numbers only
    sec = with_muted(sec, muted_items(transcript, lang))
    return with_threads(sec, thread_items(md, lang))


def checked_meeting(sec: str, transcript: str, md, lang: str, aliases, sheet, active: List[dict],
                    internal: bool, names: str = ""):
    """PB-256: the model's ## Meeting notes after the check, one sequence for make_meeting and the tests. Fix round 4:
    the check runs first and renumbers the ### Decision register rows by the model's decision numbers (a dropped or
    repeated decision's row goes); only then the rows take the decisions' final words (with_register), so a decision
    whose text the check rewrote ("next week" -> its date) keeps its row."""
    from . import notes_check as NC
    sec, stats = NC.verify(sec, transcript, md, lang, aliases, sheet, names)
    sec = with_register(sec, active)
    if not internal:                     # fix round 2: a Client recap only on an internal call
        sec = NC.drop_block(sec, NC.CLIENT_RECAP_HEAD)
    return sec, stats


# ---------------------------------------------------------------- PB-127: the Decisions register's fields
REGISTER_HEAD = "### Decision register"


def _snapshot_path(md: Path) -> Path:
    """<project>/pacenote/decisions.md, the snapshot the app keeps (decision_notion --snapshot)."""
    return call_layout.live_folder(md).parent / "pacenote" / "decisions.md"


def _snapshot(md: Path) -> str:
    """The snapshot's text; "" when there is none."""
    try:
        snap = _snapshot_path(md)
        return snap.read_text(encoding="utf-8", errors="replace") if snap.exists() else ""
    except OSError:
        return ""


def active_decisions(md: Path) -> List[dict]:
    """The project's active decisions from the snapshot; [] when there is none. No Notion request here."""
    from .decision_notion import parse_snapshot
    return parse_snapshot(_snapshot(md))[:30]


def area_options(md: Path) -> List[str]:
    """The Decisions database's own Area options, kept beside the snapshot; [] for a snapshot older than PB-127."""
    from .decision_notion import read_areas
    return read_areas(_snapshot_path(md))


def register_input(active: List[dict], areas: List[str] = None) -> str:
    """AREAS (the database's own options, else the areas the register already uses), one per line so an option with a
    comma stays whole, and the numbered ACTIVE DECISIONS for ### Decision register."""
    areas = areas or sorted({a.strip() for d in active for a in (d.get("area") or "").split(",") if a.strip()})
    rows = ["{}. {} ({})".format(i + 1, d["title"], d.get("date", "")) for i, d in enumerate(active)]
    return "# AREAS\n{}\n\n# ACTIVE DECISIONS\n{}".format("\n".join("- " + a for a in areas) or "(none)", "\n".join(rows) or "(none)")


def _register_rows(section: str) -> List[tuple]:
    """(line index, parsed object or None) of each line under ### Decision register."""
    lines, out, on = section.split("\n"), [], False
    for k, l in enumerate(lines):
        s = l.strip()
        if s.startswith("#"):
            on = s.lower().rstrip(":") == REGISTER_HEAD.lower()
            continue
        if on and s:
            body = re.sub(r"^[-*•]\s+", "", s)
            try:
                o = json.loads(body[body.find("{"):body.rfind("}") + 1])
            except ValueError:
                o = None
            out.append((k, o if isinstance(o, dict) else None))
    return out


def with_register(section: str, active: List[dict]) -> str:
    """The model's numbers turned into words the register can be matched by later: "decision" the decision's text (as the
    call page shows it) and "replaces" the active decision's title, never a bare number. Lines that do not parse are dropped."""
    from .call_lists import decision_items
    decs = [d["text"] for d in decision_items(parse_meeting(section)["decisions"])]
    rows = _register_rows(section)
    lines = section.split("\n")
    drop = {k for k, _ in rows}
    keep = []
    for k, o in rows:
        if o is None:
            continue
        try:
            n, r = int(o.get("n") or 0), int(o.get("replaces") or 0)
        except (TypeError, ValueError):
            continue
        if not 1 <= n <= len(decs):
            continue
        row = {"decision": decs[n - 1], "area": str(o.get("area") or "").strip(), "door": str(o.get("door") or "").strip(),
               "context": str(o.get("context") or "").replace(chr(0x2014), "-").strip()}
        if 1 <= r <= len(active):
            row["replaces"] = active[r - 1]["title"]
        keep.append((k, "- " + json.dumps(row, ensure_ascii=False)))
    out = [l for k, l in enumerate(lines) if k not in drop]
    if not keep:
        return "\n".join(l for l in out if l.strip().lower().rstrip(":") != REGISTER_HEAD.lower())
    at = next(i for i, l in enumerate(out) if l.strip().lower().rstrip(":") == REGISTER_HEAD.lower())
    return "\n".join(out[:at + 1] + [l for _, l in keep] + out[at + 1:])


def register_in(section: str) -> List[dict]:
    """The ### Decision register lines of a Meeting notes section as the model wrote them (after with_register)."""
    return [o for _, o in _register_rows(section) if o and o.get("decision")]


def register_path(md: Path) -> Path:
    """PB-127: <stem>.decision-register.json in the call's .work/, beside the notes (one stem for X.md and X.named.md)."""
    from .call_lists import _stem
    return call_layout.sidecar(re.sub(r"\.named$", "", _stem(md)), ".decision-register.json")


def take_register(md: Path, notes: str) -> str:
    """PB-127: the ### Decision register leaves the notes for its own file, so the notes stay readable everywhere they
    are read (the call page, an edit of it, the preparation, the evidence, the server copy) and the register is not
    lost when the PM edits the Meeting notes. The file is written every time the Meeting notes are (an empty list when
    the call has no decisions); the notes come back without the heading."""
    lines = notes.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == MEETING_HEAD), None)
    if start is None:
        return notes
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ") or lines[i].startswith("Coverage: ")), len(lines))
    sec = lines[start:end]
    at = next((i for i, l in enumerate(sec) if l.strip().lower().rstrip(":") == REGISTER_HEAD.lower()), None)
    rows = register_in("\n".join(sec)) if at is not None and not RM.is_rehearsal(md) else []   # PB-247: none from a rehearsal
    if at is not None:
        stop = next((i for i in range(at + 1, len(sec)) if sec[i].lstrip().startswith("#")), len(sec))
        sec = sec[:at] + sec[stop:]
    p = register_path(md)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return "\n".join(lines[:start] + sec + lines[end:])


def decision_register(md: Path) -> List[dict]:
    """PB-127: the call's decision register lines (register_path), [] for older notes (they have none)."""
    try:
        v = json.loads(register_path(md).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [o for o in v if isinstance(o, dict) and o.get("decision")] if isinstance(v, list) else []


def muted_items(transcript: str, lang: str) -> List[str]:
    """PB-104: one line per span the PM's mic was muted in Pacenote (the recorder's markers), no model involved."""
    times = TIME_ANY.findall(transcript or "")
    out = []
    for a, b in muted_spans(transcript):
        end = b or (times[-1] if times else "")
        mins = max(0, round((hms_to_s(end) - hms_to_s(a)) / 60)) if end and end >= a else None
        if lang == "uk":
            till = (" до " + end if end else " до кінця дзвінка") + (f" ({mins} хв)" if mins is not None else "")
            out.append(f"[{a}] Ваш мікрофон був вимкнений у Pacenote{till}: ваших слів за цей час немає в транскрипті, "
                       "тож на питання до вас тоді ви могли відповісти вголос.")
        else:
            till = (" until " + end if end else " until the end of the call") + (f" ({mins} min)" if mins is not None else "")
            out.append(f"[{a}] Your mic was muted in Pacenote{till}: your own words from this time are not in the "
                       "transcript, so questions to you then may have been answered aloud.")
    return out


TIME_ANY = re.compile(r"^\[(\d\d:\d\d:\d\d)\]", re.M)


def with_muted(section: str, items: List[str]) -> str:
    """PB-104: the muted spans go under ### Unclear of the meeting notes (the heading is added when the model left it out)."""
    if not items:
        return section
    lines = section.rstrip().split("\n")
    at = next((i for i, l in enumerate(lines) if l.strip().lower().rstrip(":") == "### unclear"), None)
    if at is None:
        return "\n".join(lines + ["### Unclear"] + ["- " + x for x in items])
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    while end > at + 1 and not lines[end - 1].strip():
        end -= 1
    return "\n".join(lines[:end] + ["- " + x for x in items] + lines[end:])


# ---------------------------------------------------------------- ask threads B4: the call's questions in its notes
THREADS_HEAD = "### Questions during the call"
THREAD_WORDS = {
    "en": {"not_found": "not found in the sources", "clarify": "needs a detail", "open": "no answer before the call ended",
           "failed": "search failed, no checked answer", "limit": "the spend limit stopped the search", "sources": "sources"},
    "uk": {"not_found": "не знайдено в джерелах", "clarify": "треба уточнити", "open": "немає відповіді до кінця дзвінка",
           "failed": "пошук не вдався, перевіреної відповіді немає", "limit": "пошук зупинив ліміт витрат",
           "sources": "джерела"},
}


def _threads_scope(md):
    """PB-179 r5: the call's client scope, as the search during the call had it (engine._client_scope): the
    preparation's sheet (<base>.sheet.json), else decided from the project folder and the call's file name."""
    from . import client_scope as CS
    from .sheet import aftercheck
    base = Path(str(md))
    for tail in (".named.md", ".app.md"):
        if base.name.endswith(tail):
            base = base.with_name(base.name[:-len(tail)] + ".md")
            break
    try:
        for cand in (base, Path(str(md))):
            sheet = aftercheck.load(aftercheck.sheet_for(cand))
            if sheet is not None:
                return CS.from_sheet(sheet)
        return CS.decide(str(call_layout.live_folder(md).parent), "", [], base.name)
    except Exception:  # noqa: BLE001  no scope known: the name rules still hide secrets
        return None


def threads_file(md) -> Optional[Path]:
    """<call>.app.threads.jsonl (engine._thread_event) next to the transcript: the app copy, the plain or the .named one."""
    t = str(md)
    for tail in (".named.md", ".app.md", ".md"):
        if t.endswith(tail):
            t = t[:-len(tail)]
            break
    for stem in (t + ".app", t):
        p = call_layout.sidecar(stem, ".threads.jsonl")
        if p.is_file():
            return p
    return None


def thread_items(md, lang: str) -> List[str]:
    """One line per question the PM asked (a follow-up is its own line): its time, the question, the final answer and
    its sources, or why there is none. Code only, no model: the preliminary answer never goes in."""
    p = threads_file(md)
    if p is None:
        return []
    W = THREAD_WORDS["uk" if lang == "uk" else "en"]
    steps: Dict[str, dict] = {}
    try:
        rows = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for raw in rows:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("kind") != "thread" or not e.get("step"):
            continue
        st = steps.setdefault(e["step"], {"q": "", "at": "", "status": "", "final": None, "options": []})
        ev = e.get("event")
        if ev == "status":
            if e.get("status") == "searching" and e.get("q") and not st["q"]:
                st["q"], st["at"] = str(e["q"]).strip(), str(e.get("at") or "")
            if e.get("status"):
                st["status"] = e["status"]
        elif ev == "final":
            st["final"] = e
        elif ev == "clarify":
            st["options"] = [str(o) for o in e.get("options") or [] if o]
            st["status"] = "clarify"
    out = []
    scope, root = None, None
    for st in steps.values():
        if not st["q"]:
            continue
        f = st["final"] or {}
        head = (f"[{st['at']}] " if st["at"] else "") + st["q"]
        if f.get("answered") and str(f.get("short") or "").strip():
            if root is None:
                scope, root = _threads_scope(md), str(call_layout.live_folder(md).parent)
            # PB-179 r5: only sources the search itself may read (no secrets, keys, hidden or other-client files)
            refs = [str(x.get("ref")) for x in f.get("sources") or [] if isinstance(x, dict) and x.get("ref")
                    and thread_files.ref_shown(str(x.get("ref")), scope, root)]
            line = f"{head} → {str(f['short']).strip()}"
            if refs:
                line += f" ({W['sources']}: {', '.join(dict.fromkeys(refs))})"
        elif st["status"] == "clarify":
            line = f"{head} → {W['clarify']}" + (f": {' / '.join(st['options'])}" if st["options"] else "")
        elif st["status"] == "limit":
            # r1: the spend limit stopped the search (before it or midway): the limit, not "not found"
            line = f"{head} → {W['limit']}"
        elif st["status"] == "failed" or f.get("error"):
            # r3/r4: a search that broke (an error, the server's files not reachable) is not "nothing found"
            line = f"{head} → {W['failed']}"
        elif st["final"] is not None or st["status"] == "not_found":
            line = f"{head} → {W['not_found']}"
        else:
            line = f"{head} → {W['open']}"
        out.append(line)
    return out


def with_threads(section: str, items: List[str]) -> str:
    """The ### Questions during the call section: after the open questions, before ### Unclear; a second pass
    replaces it."""
    lines = section.rstrip().split("\n")
    at = next((i for i, l in enumerate(lines) if l.strip().lower().rstrip(":") == THREADS_HEAD.lower()), None)
    if at is not None:
        end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("#")), len(lines))
        lines = lines[:at] + lines[end:]
    if not items:
        return "\n".join(lines) if at is not None else section
    block = [THREADS_HEAD] + ["- " + x for x in items]
    unclear = next((i for i, l in enumerate(lines) if l.strip().lower().rstrip(":") == "### unclear"), None)
    if unclear is None:
        return "\n".join(lines + block)
    return "\n".join(lines[:unclear] + block + lines[unclear:])


def parts(text: str, size: int = PART_CHARS) -> List[str]:
    """Whole lines, at most `size` characters a part. PB-174: as many parts as before, but of even size (the parts are
    asked side by side, so the longest decides; a full part and a small rest wait for the full one)."""
    out = _fill(text, size)
    if len(out) > 1:
        longest = max(len(x) for x in text.splitlines(keepends=True))      # a part ends on a whole line
        even = _fill(text, min(size, -(-len(text) // len(out)) + longest))
        if len(even) == len(out):
            return even
    return out


def _fill(text: str, size: int) -> List[str]:
    out, cur = [], []
    n = 0
    for line in text.splitlines(keepends=True):
        if n + len(line) > size and cur:
            out.append("".join(cur)); cur, n = [], 0
        cur.append(line); n += len(line)
    if cur:
        out.append("".join(cur))
    return out


LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\]\s+([^:(\[]+?)(?:\s*\[S\d+\])?(?:\s*\([\w+-]+\))?:\s*(.*)$")
KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")
NUM = re.compile(r"(?<![\w.])\d+(?:[.,:]\d+)*(?:\s?%)?")
ADDR = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:com|pro|io|net|org|ua|dev|app|co)\b|https?://\S+", re.I)
SMALL = {str(i) for i in range(0, 11)}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower())


def details(transcript: str) -> dict:
    """What the notes must keep: numbers, ticket keys, addresses and the questions, each with its line."""
    found = {"numbers": {}, "keys": {}, "addresses": {}, "questions": []}
    for raw in transcript.splitlines():
        m = LINE.match(raw.strip())
        if not m:
            continue
        t, who, text = m.groups()
        for k in KEY.findall(text):
            found["keys"].setdefault(k, raw)
        for a in ADDR.findall(text):
            found["addresses"].setdefault(a.lower(), raw)
        for n in NUM.findall(text):
            n = n.strip()
            if n in SMALL or re.fullmatch(r"\d\d:\d\d:\d\d", n):
                continue
            found["numbers"].setdefault(n, raw)
        if text.strip().endswith("?") and len(text.split()) >= 4:
            found["questions"].append((text.strip(), raw))
    return found


def covered(notes: str, d: dict) -> dict:
    n = norm(notes)
    digits = re.sub(r"[^\d]", " ", notes)
    res = {}
    for kind in ("numbers", "keys", "addresses"):
        miss = [v for k, v in d[kind].items() if norm(k) not in n and not (kind == "numbers" and re.sub(r"\D", "", k) and
                                                                               re.search(r"\b%s\b" % re.sub(r"\D", "", k), digits))]
        res[kind] = (len(d[kind]) - len(miss), len(d[kind]), miss)
    qmiss = []
    for q, raw in d["questions"]:
        words = [w for w in re.findall(r"\w{5,}", q.lower())][:6]
        if words and sum(w in n for w in words) < max(1, len(words) // 2):
            qmiss.append(raw)
    res["questions"] = (len(d["questions"]) - len(qmiss), len(d["questions"]), qmiss)
    return res


def coverage_line(c: dict) -> str:
    return "Coverage: " + ", ".join(f"{k} {c[k][0]}/{c[k][1]}" for k in ("numbers", "keys", "addresses", "questions") if c[k][1])


def names_block(aliases: List[str], config: str) -> str:
    """rules/notes.yaml > names: who the PM is and the project's names and terms, to correct garbled words."""
    out = []
    if aliases:
        out.append("The PM is " + " / ".join(aliases) + ' ("Я", "Me" or any of these names in the transcript).')
    if config and Path(config).exists():
        t = Path(config).read_text(encoding="utf-8", errors="replace")
        keep = [l for l in t.splitlines() if re.search(r"\|.*\||alias|Whisper|name|term|глосар|glossary|team|команд", l, re.I)]
        txt = "\n".join(keep)[:8000]
        if txt:
            out.append("Names and terms of the project (from its config): use them to correct garbled words; write the real "
                       "name with what was heard in brackets, e.g. Sentry (heard \"Send Trends\").\n" + txt)
    return "\n".join(out)


def make_meeting_only(md: Path, model: str, lang: str, provider=None, aliases: List[str] = None, config: str = "",
                      meta: dict = None, evidence: str = "", agreements: bool = False) -> dict:
    """0.9.5.2: Make meeting notes for a call whose notes have no ## Meeting notes section (one request, about $0.05)."""
    from .oneshot import provider_from_env
    from .cost import cost_usd
    prov = provider or provider_from_env()
    usd = [0.0]

    def ask(system: str, user: str, max_tokens: int) -> str:
        c = prov.complete(model=model, system=[{"text": system}], user=user, max_tokens=max_tokens, cache_ttl=None)
        if c.error:
            raise RuntimeError("model request failed: " + str(c.error)[:200])
        usd[0] += cost_usd(c.model, c.input_tokens, c.cache_write_5m, c.cache_write_1h, c.cache_read, c.output_tokens) or 0
        return c.text.strip()

    out = call_layout.place(md.name[:-3].replace(".named", "") + ".notes.md", md.parent)
    named = call_layout.place(md.name[:-3] + ".named.md", md.parent) if not md.name.endswith(".named.md") else md
    text = (named if named.exists() else md).read_text(encoding="utf-8", errors="replace")
    lang = notes_lang(md, text, lang, meta)
    notes = out.read_text(encoding="utf-8")
    store = PA.load()      # PB-8: the additions this run starts with go into the prompt and the stamp
    from . import notes_check as NC
    box: dict = {}
    sec = make_meeting(md, notes, text, lang, ask, names_block(aliases or [], config), store, agreements, aliases or [],
                       box=box)
    notes = take_register(md, put_meeting(NC.put_promises(notes, box.get("promises")), sec))   # PB-259: checked promises
    notes = NC.drop_full_lists(notes)              # PB-256: one Decisions and one Action items
    notes, terms = take_terms(notes, text) if agreements else (notes, None)     # PB-153: never into the notes file
    checked = _write_then_check(out, md, notes, text, lang, ask)
    _written_in(md, "meeting_notes", lang)
    PA.write_stamps(md, ("summary", "recap"), store)      # PB-8: which prompt wrote them
    _register_tasks(md, notes, aliases, terms=terms)
    _what_changed(out, md, checked, lang, evidence)         # PB-55 G5: flag evidence_store only
    rehearsal_lessons(md, checked, text, ask)               # PB-247: a rehearsal only
    return {"ok": True, "path": str(out), "coverage": None, "cost_usd": round(usd[0], 4), "parts": 0, "error": None}


def _write(out: Path, text: str) -> None:
    """Whole file at once (a reader never sees half of the notes)."""
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, out)


def _register_tasks(md: Path, notes: str, aliases: List[str], rewrite: bool = False, terms: dict = None) -> None:
    """0.12.2 (L4): the notes' Action items complete the call's commitments register (<live folder>/commitments.jsonl,
    commitments.record_notes); the notes are kept whatever happens. 0.26.2: on Rewrite notes the owners of this call's
    untouched items follow the new names first (commitments.migrate_owners). PB-73: the new items take the call's client
    from the client scope its Meeting Sheet keeps (PB-70), "" when there is no sheet or it hid nothing."""
    try:
        from . import commitments
        call = md.name.replace(".named.md", ".md")
        if rewrite:
            commitments.migrate_owners(md.parent, call=call, notes=notes, aliases=aliases or [])
        commitments.record_notes(md.parent, call=call, notes=notes, aliases=aliases or [], client=_sheet_client(md),
                                 terms=terms)
    except Exception as e:  # noqa: BLE001
        print("register from notes: " + str(e)[:200], file=sys.stderr)


LESSONS_SYS = """You read the notes and the end of the transcript of a REHEARSAL: the project manager practised a call with
an AI playing the client, and a coach gave a debrief. Take only the coach's advice on how the PM should run the real
call: what to change, which wording to stop using, what to say instead. Never take what the AI client said, decided or
agreed: it was a role play. Keep each lesson to one short sentence in the language of the debrief. In "drop" put the
PM's own phrases the coach asked to stop saying, copied word for word from the transcript (3 to 12 words each); in
"say" the better wording the coach suggested. No debrief in the material: return empty lists. No long dashes.
Return JSON only: {"lessons": ["..."], "drop": ["..."], "say": ["..."]}"""


def rehearsal_lessons(md: Path, notes: str, transcript: str, ask) -> Optional[dict]:
    """PB-247: the coach's debrief of a rehearsal goes to <project>/live/rehearsal-lessons.jsonl (rehearsal_memory),
    for the next preparation of the call it rehearsed; it replaces an earlier debrief of the same call (Rewrite notes).
    Nothing for a call that is not a rehearsal; a failure never touches the notes. Logs counts only, never text."""
    if not RM.is_rehearsal(md):
        return None
    try:
        from .engine import first_json
        user = "## The notes\n" + (notes or "")[:30_000] + "\n\n## The end of the transcript\n" + (transcript or "")[-15_000:]
        obj = first_json(ask(LESSONS_SYS, user, 1500))
        if not isinstance(obj, dict):          # an answer that cannot be read never wipes an earlier debrief
            print("rehearsal lessons: no JSON in the answer", file=sys.stderr)
            return None
        call = md.name.replace(".named.md", ".md")
        title = re.sub(r"^\d{4}-\d\d-\d\d-\d{4}-", "", call.split(".")[0]).replace("-", " ")
        e = RM.record(call_layout.live_folder(md), call=call, title=title, lessons=obj.get("lessons"),
                      drop=obj.get("drop"), say=obj.get("say"))
        print("rehearsal lessons: {} lessons, {} to drop, {} to say".format(len(e["lessons"]), len(e["drop"]), len(e["say"])),
              file=sys.stderr)
        return e
    except Exception as e:  # noqa: BLE001
        print("rehearsal lessons: " + type(e).__name__, file=sys.stderr)
        return None


def _what_changed(out: Path, md: Path, notes: str, lang: str, evidence: str) -> str:
    """PB-55 GraphRAG G5 (docs/specs/PB-55-g5-after-call.md): only when the app passed --evidence with the flag
    evidence_store on. This call's tasks against the previous state of the project memory (read-only, no model, no
    network): a task that repeats one earlier open task joins it in the register, and ### What changed goes into the
    Meeting notes. Without --evidence nothing of the store is imported; any failure keeps the notes as they are.
    PB-247: a rehearsal is never compared and never carries its register into the project's."""
    if not evidence or RM.is_rehearsal(md):
        return notes
    try:
        cfg = json.loads(evidence)
        from .evidence import after as G5
        if not G5.store_file(cfg) or not os.path.isfile(G5.store_file(cfg)):
            return notes                                    # no store: no section and no register write
        call = md.name.replace(".named.md", ".md")
        # the project's register (live/commitments.jsonl), the one the store, the Tracker and the call page read; a call
        # in a call folder brings its own register there first (window items and ticks, the notes' tasks), also when
        # the notes have no ## Meeting notes section (review PB-55 round 6); without the section no join and no lines
        reg = call_layout.live_folder(md)
        _carry_register(md, call, reg)
        if MEETING_HEAD not in notes:
            return notes
        from . import client_scope as CS
        from .sheet import aftercheck
        try:
            scope = CS.from_sheet(aftercheck.load(aftercheck.sheet_for(md)))
        except Exception:  # noqa: BLE001
            scope = None
        res = G5.reconcile(reg, call, cfg=cfg, scope=scope, root=str(reg.parent),
                           md=call_layout.place(call, md.parent), lang=lang, replaces=decision_register(md))
        if not res.get("store"):
            return notes
        sec = meeting_text(notes)
        new = notes.replace(sec, G5.with_changes(sec, res["lines"]), 1)
        if new != notes:
            _write(out, new)
        return new
    except Exception as e:  # noqa: BLE001
        print("what changed: " + str(e)[:200], file=sys.stderr)
        return notes


def _carry_register(md: Path, call: str, reg: Path) -> int:
    """PB-55 G5 (flag evidence_store only): a call kept in a call folder has its own register next to the transcript
    (the call window writes it during the call and _register_tasks adds the notes' tasks to it, both as on main). This
    call's events of that register (and of the call folder when the app passed the .named.md from .work/) are copied
    into the project's register, the one G5, the store and the Tracker read, so the window's items and ticks and the
    notes' tasks are one task there. Idempotent: an event already in the project's register is never written twice;
    the call folder's register is left as it is. A notes due edit is left out when the item there already has a due
    or the PM edited its due, a Rewrite notes owner edit when the PM edited its owner there (call page), so a rerun
    never replaces what the PM set by hand (review PB-55 round 4). Any other change from the call folder (a server
    due or done, a call-page edit made there) is not copied over a later hand change of the same kind in the project's
    register: a due, owner or text edit, or a done, drop or reopen, compared by time (review PB-55 round 5). Returns
    the number of events copied."""
    from . import commitments as CM
    dirs = [md.parent] + ([md.parent.parent] if md.parent.name == call_layout.WORK_DIR else [])

    def key(e: dict) -> str:
        return json.dumps(dict({"v": 1}, **e), ensure_ascii=False, sort_keys=True)

    before = CM.read_events(reg)
    have = {key(e) for e in before}
    items = {str(x): it for it in CM.fold(before) for x in (it.get("ids") or [it.get("id")])}
    hand: Dict[str, set] = {}               # id -> fields the PM edited by hand in the project's register
    for e in before:
        if e.get("op") == "edit" and e.get("source") not in ("notes", "rewrite", "g5"):
            hand.setdefault(str(e.get("id")), set()).update(f for f in ("due", "owner") if e.get(f) is not None)

    def kept_there(e: dict) -> bool:
        if e.get("op") != "edit" or e.get("source") not in ("notes", "rewrite"):
            return False
        it = items.get(str(e.get("id")))
        if not it:
            return False                     # first run: the item is new there, the call folder's value goes in
        ids = [str(x) for x in (it.get("ids") or [it.get("id")])]
        set_by_hand = set().union(*(hand.get(x, set()) for x in ids))
        return ((e.get("due") is not None and (bool(it.get("due")) or "due" in set_by_hand))
                or (e.get("owner") is not None and "owner" in set_by_hand))

    # review PB-55 round 5: the latest hand change per item and kind in the project's register (a call-page or
    # Tracker edit of due, owner or text; a done, drop or reopen); an older event of the same kind from the call
    # folder (a server change, a call-page edit made there) is not copied over it, the project's register wins a tie
    status = ("done", "drop", "reopen")
    latest: Dict[tuple, float] = {}
    for e in before:
        if e.get("source") in ("notes", "rewrite", "g5"):
            continue
        kinds = [f for f in ("due", "owner", "text") if e.get(f) is not None] if e.get("op") == "edit" else \
            (["status"] if e.get("op") in status else [])
        for k in kinds:
            latest[(str(e.get("id")), k)] = max(latest.get((str(e.get("id")), k), -1.0), _at_seconds(e.get("at")))

    def newer_there(e: dict, k: str) -> bool:
        it = items.get(str(e.get("id")))
        ids = [str(x) for x in (it.get("ids") or [it.get("id")])] if it else [str(e.get("id"))]
        mine = _at_seconds(e.get("at"))
        return any(latest.get((x, k), -2.0) >= mine for x in ids)

    def unless_newer_there(e: dict) -> Optional[dict]:
        if e.get("op") in status:
            return None if newer_there(e, "status") else e
        if e.get("op") != "edit":
            return e
        gone = [f for f in ("due", "owner", "text") if e.get(f) is not None and newer_there(e, f)]
        if not gone:
            return e
        rest = {k: v for k, v in e.items() if k not in gone}
        return rest if any(rest.get(f) is not None for f in ("due", "owner", "text")) else None

    new: List[dict] = []
    for d in dirs:
        if CM.path_for(d).resolve() == CM.path_for(reg).resolve():
            continue
        evs = CM.read_events(d)
        ids = {str(e.get("id")) for e in evs if e.get("op") == "add" and CM.call_key(e.get("call")) == CM.call_key(call)}
        for e in evs:
            if not (str(e.get("id")) in ids or str(e.get("to") or "") in ids) or kept_there(e):
                continue
            e = unless_newer_there(e)
            if e is not None and key(e) not in have:
                have.add(key(e))
                new.append(e)
    CM.append(reg, new)
    return len(new)


def _at_seconds(at) -> float:
    """An event's time as seconds (the Python side writes a local offset, Swift ISO 8601 with Z or an offset); -1 when
    it is missing or unreadable, so such an event counts as the oldest."""
    import datetime as _dt
    try:
        d = _dt.datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
        return (d if d.tzinfo else d.astimezone()).timestamp()
    except (TypeError, ValueError):
        return -1.0


def _sheet_client(md: Path) -> str:
    """PB-73: the client of the scope kept in the call's Meeting Sheet (<stem>.sheet.json next to the transcript), as
    engine.write_register takes it during the call; "" when there is no sheet, it is unreadable or it hid nothing."""
    try:
        from . import client_scope as CS
        from .sheet import aftercheck
        return str((CS.from_sheet(aftercheck.load(aftercheck.sheet_for(md))) or {}).get("client") or "")
    except Exception:  # noqa: BLE001
        return ""


def _write_then_check(out: Path, md: Path, notes: str, text: str, lang: str, ask, started=None) -> str:
    """0.10.0 (Meeting Sheet, hardening): the notes are written first, so they are never late because of the sheet
    check (one more model request); its section is added to the file when it comes. PB-174: `started` is the check
    already running beside the notes requests (a future of _sheet_run); the notes wait for it only here."""
    _write(out, notes)
    checked = _sheet_check(md, notes, text, lang, ask) if started is None else _sheet_apply(notes, started, lang)
    if checked != notes:
        try:
            _write(out, checked)
        except OSError as e:
            print("sheet check: " + str(e)[:200], file=sys.stderr)
    return checked


def _sheet_check(md: Path, notes: str, text: str, lang: str, ask) -> str:
    """0.10.0 (Meeting Sheet, phase 7): the sheet's questions and best outcome checked against the call (one request,
    only when the call has a sheet); the notes are kept whatever happens."""
    try:
        from .sheet import aftercheck
        return aftercheck.add_to_notes(md, notes, text, lang, ask)
    except Exception as e:  # noqa: BLE001
        print("sheet check: " + str(e)[:200], file=sys.stderr)
        return notes


def _sheet_run(md: Path, text: str, lang: str, ask) -> Optional[dict]:
    """PB-174: the sheet check on its own (it needs only the transcript and the sheet); None when there is no sheet or
    it failed, so the notes are kept whatever happens."""
    try:
        from .sheet import aftercheck
        return aftercheck.run(md, text, lang, ask)
    except Exception as e:  # noqa: BLE001
        print("sheet check: " + str(e)[:200], file=sys.stderr)
        return None


def _sheet_apply(notes: str, started, lang: str) -> str:
    try:
        from .sheet import aftercheck
        return aftercheck.apply(notes, started.result(), lang)
    except Exception as e:  # noqa: BLE001
        print("sheet check: " + str(e)[:200], file=sys.stderr)
        return notes


class _Steps:
    """PB-174: how long each step of the notes run took (ms), for notes.log and the result's steps_ms."""

    def __init__(self, t0: Optional[float] = None):
        self.t0 = time.monotonic() if t0 is None else t0      # main() passes its own start, so the total is the run's
        self.ms: Dict[str, int] = {}

    def timed(self, name: str, fn, *a, **k):
        t = time.monotonic()
        try:
            return fn(*a, **k)
        finally:
            self.ms[name] = self.ms.get(name, 0) + int((time.monotonic() - t) * 1000)

    def line(self) -> str:
        self.ms["total"] = int((time.monotonic() - self.t0) * 1000)
        return "notes steps (ms): " + " ".join(f"{k}={v}" for k, v in self.ms.items())


PARALLEL_PARTS = 4      # PB-174: part requests at once (a 2-hour call has about 6 parts)
_RUN_STARTED: Optional[float] = None      # PB-174: set by main(), so the steps' total counts from the run's start


def side_by_side(prov) -> bool:
    """PB-174: whether the notes may ask several requests at once. Not for the model on this Mac (one local model
    serving several long requests at once would only make each slower and risk the request timeout)."""
    route = getattr(prov, "preferred", "") or ""
    chain = getattr(prov, "chain", None) or []
    return not (getattr(prov, "name", "") == "ollama" or route == "local" or (chain and chain[0] == "local"))


def made_line(model: str, used: dict) -> str:
    """The end of the notes' last line: when and by which model, and PB-132 the AI route that answered ("via gemini"),
    read by the call page (LiveTipsCore MeetingNotes.madeVia)."""
    m = used.get("model") or model
    via = " via " + used["route"] if used.get("route") else ""
    return f"Made {time.strftime('%Y-%m-%d %H:%M')} by {m}{via}."


def make_notes(md: Path, model: str, lang: str, provider=None, aliases: List[str] = None, config: str = "",
               rewrite: bool = False, meta: dict = None, evidence: str = "", agreements: bool = False) -> dict:
    from .oneshot import provider_from_env
    from .cost import cost_usd
    steps = _Steps(_RUN_STARTED)
    prov = provider or steps.timed("provider", provider_from_env)
    usd = [0.0]
    used = {}       # PB-132: the last AI that answered (after a switch on no credit, the one that took over)
    lock = threading.Lock()     # PB-174: the parts and the sheet check ask at the same time

    def ask(system: str, user: str, max_tokens: int, note_route: bool = True) -> str:
        c = prov.complete(model=model, system=[{"text": system}], user=user, max_tokens=max_tokens, cache_ttl=None)
        if c.error:
            raise RuntimeError("model request failed: " + str(c.error)[:200])
        u = cost_usd(c.model, c.input_tokens, c.cache_write_5m, c.cache_write_1h, c.cache_read, c.output_tokens)
        with lock:
            usd[0] += u or 0
            if note_route and getattr(c, "route", None):
                used.update(route=c.route, model=c.model or model)
        return c.text.strip()

    def ask_sheet(system: str, user: str, max_tokens: int) -> str:
        # PB-174: the sheet check now answers before the made line is written; the line names the AI of the notes only
        return ask(system, user, max_tokens, note_route=False)

    named = call_layout.place(md.name[:-3] + ".named.md", md.parent) if not md.name.endswith(".named.md") else md
    src = named if named.exists() else md
    text = src.read_text(encoding="utf-8", errors="replace")
    lang = notes_lang(md, text, lang, meta)
    L = call_language.language_name(lang)
    title = call_title(md, text)
    ps = parts(text)
    names = names_block(aliases or [], config)
    store = PA.load()      # PB-8: one snapshot for the whole run, so the prompts and the stamp agree
    merge_sys = PA.append(PA.append(MERGE_SYS.format(LANG=L, TITLE=title), "notes", store), "summary", store)   # PB-8: its ## Summary too
    part_sys = PA.append(PART_SYS.format(LANG=L, NAMES=names), "notes", store)
    # PB-174: every request whose input is final runs at once: the sheet check (transcript and sheet only) from the
    # start, the parts side by side (each its own slice of the transcript); merge, fix and meeting notes stay in order,
    # each needs the one before. Same prompts, same model, same answers in the same places as one after another.
    # The model on this Mac keeps the old order (side_by_side).
    wide = side_by_side(prov)
    with ThreadPoolExecutor(max_workers=min(len(ps), PARALLEL_PARTS) if wide else 1, thread_name_prefix="notes") as pool, \
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="notes-sheet") as side:
        sheet = side.submit(steps.timed, "sheet_check", _sheet_run, md, text, lang, ask_sheet) if wide else None
        part_notes = steps.timed("parts", lambda: list(pool.map(
            lambda ip: ask(part_sys, f"Call file: {md.name}. Part {ip[0] + 1} of {len(ps)}.\n\n{ip[1]}", 6000), enumerate(ps))))
        notes = part_notes[0] if len(ps) == 1 else steps.timed("merge", ask,
            merge_sys,
            f"Call file: {md.name}.\n\n" + "\n\n".join(f"## Part {i + 1}\n{n}" for i, n in enumerate(part_notes)), 12000)
        if len(ps) == 1:
            notes = steps.timed("merge", ask, merge_sys, f"Call file: {md.name}.\n\n## Part 1\n{notes}", 10000)
        d = details(text)
        c = covered(notes, d)
        miss = [raw for k in ("numbers", "keys", "addresses", "questions") for raw in (c[k][2] if k != "questions" else c[k][2])]
        if miss:
            uniq = list(dict.fromkeys(miss))[:120]
            fix_user = "## Missing details (transcript lines)\n" + "\n".join(uniq) + "\n\n## The notes\n" + notes
            # PB-174: the additions only, placed by code; the old full rewrite when they cannot be placed or add nothing
            added = add_lines(notes, steps.timed("fix", ask, PA.append(FIX_ADD_SYS.format(LANG=L), "notes", store), fix_user, 6000))
            c_added = covered(added, d) if added else None
            if added and _found(c_added) > _found(c):
                notes, c = added, c_added
            else:
                notes = steps.timed("fix_full", ask, PA.append(FIX_SYS.format(LANG=L), "notes", store), fix_user, 12000)
                c = covered(notes, d)
        from . import notes_check as NC
        notes = NC.with_header(notes, NC.header(md, text, title, lang, NC.sheet_of(md), aliases or []))     # PB-256: by code
        notes = notes.rstrip() + "\n\n" + coverage_line(c) + ". " + made_line(model, used) + "\n"
        failed: list = []
        terms = None
        try:   # 0.9.5.2 (rules/notes.yaml schema 2): the readable meeting notes; the full notes are kept whatever happens
            box: dict = {}
            sec = steps.timed("meeting", make_meeting, md, notes, text, lang, ask, names, store, agreements,
                              aliases or [], box=box)
            # PB-127: register to its file; PB-259: the full notes' promises as the check left them
            notes = take_register(md, put_meeting(NC.put_promises(notes, box.get("promises")), sec))
            notes = NC.drop_full_lists(notes)            # PB-256: one Decisions and one Action items
            if agreements:
                notes, terms = take_terms(notes, text)          # PB-153: the terms go to the register, never into the notes
        except Exception as e:  # noqa: BLE001
            print("meeting notes: " + str(e)[:200], file=sys.stderr)
            failed.append("meeting_notes")
            try:   # PB-259 (PB-256 review): the full lists still get the clean-up, without the quote check
                notes = NC.clean_full(notes, text, md, lang, aliases or [], NC.sheet_of(md), names)
                print("notes check: the Meeting notes failed, the full lists cleaned without the quote check", file=sys.stderr)
            except Exception as e2:  # noqa: BLE001
                print("notes check: skipped, the full lists stay unchecked: " + type(e2).__name__, file=sys.stderr)
        out = call_layout.place(md.name[:-3].replace(".named", "") + ".notes.md", md.parent)
        checked = steps.timed("write_and_sheet_wait", _write_then_check, out, md, notes, text, lang, ask_sheet, sheet)
    _written_in(md, "notes", lang)
    if "meeting_notes" not in failed:      # recorded only once written: a failed step stays "out of date" and can be retried
        _written_in(md, "meeting_notes", lang)
    PA.write_stamps(md, ("notes", "summary") + (() if "meeting_notes" in failed else ("recap",)), store)   # PB-8
    steps.timed("register", _register_tasks, md, notes, aliases, rewrite, terms=terms)
    steps.timed("what_changed", _what_changed, out, md, checked, lang, evidence)         # PB-55 G5: flag evidence_store only
    steps.timed("rehearsal_lessons", rehearsal_lessons, md, checked, text, ask)        # PB-247: a rehearsal only
    print(steps.line() + f" parts_n={len(ps)} side_by_side={int(wide)}", file=sys.stderr)          # PB-174: notes.log
    return {"ok": True, "path": str(out), "coverage": coverage_line(c), "cost_usd": round(usd[0], 4), "parts": len(ps),
            "error": None, "failed_steps": failed, "steps_ms": dict(steps.ms)}


BUSY_EXIT = 75          # PB-377: another run writes this call's notes (EX_TEMPFAIL); the apps show no failure for it
BUSY_WAIT_S = 1.0       # the Mac app's own look at the lock holds it for a moment


def run_lock_path(md) -> Path:
    """PB-377: one lock file per call in the app's state folder, named by the call's tag (CallTag.of on the Mac): the
    same for the .md and .named.md copy and after the call moves to another project, and never a file of the project."""
    stem = re.sub(r"(\.named)?\.md$", "", Path(str(md)).name)
    tag = hashlib.sha256(stem.encode("utf-8")).hexdigest()[:12]
    return Path(routing.default_state_path()).parent / "notes-running" / (tag + ".lock")


@contextlib.contextmanager
def one_writer(md):
    """PB-377: one run at a time writes a call's notes, across app restarts too (a run outlives an app that quit). The
    lock is held for the whole run and goes with the process. Yields False when another run has it; a state folder that
    cannot hold a lock never stops the notes."""
    f = None
    try:
        p = run_lock_path(md)
        p.parent.mkdir(parents=True, exist_ok=True)
        f = open(p, "a+", encoding="utf-8")       # noqa: SIM115 - held for the whole run, closed below
        mine = filelock.lock(f, BUSY_WAIT_S)
    except OSError as e:
        print("notes lock: not available, writing without it: " + type(e).__name__, file=sys.stderr)
        mine = True
    try:
        yield mine
    finally:
        if f is not None:
            f.close()


def main(argv=None) -> int:
    t_main = time.monotonic()       # PB-174: the steps' total starts here (the imports before it are not counted)
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--lang", default="auto", help="auto: the call's output language (PB-32); or a code such as uk, en, pl")
    ap.add_argument("--aliases", default="", help="the PM's names, comma separated")
    ap.add_argument("--project-config", default="")
    ap.add_argument("--meeting", action="store_true",
                    help="0.9.5.2: only the ## Meeting notes section when the notes exist (else the full notes)")
    ap.add_argument("--rewrite", action="store_true",
                    help="0.26.2: the full notes again over the existing ones (the speakers changed), owners migrated")
    ap.add_argument("--evidence", default="",
                    help="PB-55 G5: the project memory block the app passes with the flag evidence_store on")
    ap.add_argument("--agreements", action="store_true",
                    help="PB-153: Settings > AI > Tips > Agreement check is on: record each action item's terms")
    ap.add_argument("--phone-notes", default="", choices=("", "en", "uk"),
                    help="Windows: the notes taken from the phone go back in this language after the file is written")
    a = ap.parse_args(argv)
    with one_writer(a.md) as mine:
        if mine:
            return _run(a, t_main)
    print(json.dumps({"ok": False, "busy": True, "path": None, "coverage": None, "cost_usd": None,
                      "error": "another run is writing the notes of this call"}))
    return BUSY_EXIT


def _run(a, t_main: float) -> int:
    notes_file = call_layout.place(Path(a.md).name[:-3].replace(".named", "") + ".notes.md", Path(a.md).parent)
    if os.name == "nt" and notes_file.exists() and not os.access(notes_file, os.W_OK):
        # G8: the read-only copy of a project on the server (M3); a new text would be put back from the server by its
        # check, so nothing is asked of the AI and nothing is written
        print(json.dumps({"ok": False, "path": None, "coverage": None, "cost_usd": None, "error": "read_only_copy"}))
        return 1
    fn = make_meeting_only if a.meeting and not a.rewrite and notes_file.exists() else make_notes
    kw = {"rewrite": True} if a.rewrite else {}
    if a.evidence:
        kw["evidence"] = a.evidence
    if a.agreements:
        kw["agreements"] = True
    kept = None
    if getattr(a, "phone_notes", ""):
        from . import phone_notes
        kept = phone_notes.Kept(a.md.replace(".named.md", ".md"))
    global _RUN_STARTED
    _RUN_STARTED = t_main
    try:
        res = fn(Path(a.md), a.model, a.lang, aliases=[x.strip() for x in a.aliases.split(",") if x.strip()],
                         config=a.project_config, **kw)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "path": None, "coverage": None, "cost_usd": None, "error": f"{type(e).__name__}: {e}"[:400]}
        # PB-430: the app's notice says no AI is signed in (with Settings > AI), not "could not be written"
        if prepfail.no_ai(str(e), os.environ.get("LT_AI_ROUTE", "")):
            res["code"] = prepfail.NO_AI_CODE
    if kept is not None:
        with contextlib.suppress(OSError):
            kept.put_back(a.phone_notes)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
