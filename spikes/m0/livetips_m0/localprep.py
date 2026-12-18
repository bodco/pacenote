"""Pacenote 0.8.5 (owner): a preparation on this Mac (Ollama), for when neither the Claude API nor Claude Code
can run, and to compare it with them. A local model does not read files by itself well, so this module builds the
context pack (the skill's brief rules, the project config, the previous calls of this meeting, the digest, the
files the PM added, the Current State page of the Notion mirror) and asks the model once.

  python -m livetips_m0.localprep --request <request.json>

The request is the same call the app gives Claude Code (rules/ai.yaml > local). Progress goes to stdout as JSON
lines {"stage": ...}; the last line is {"ok", "duration_s", "tokens": {"input", "output"}, "model", "error"}.
Nothing leaves the Mac.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

from . import call_language, call_layout, prompt_additions as PA
from . import untrusted as UT
from . import rehearsal_memory as RM

PACK_CHARS = 120_000          # about 35-40K tokens: what a 26-35B model on a 32 GB Mac can hold with room to answer
NUM_CTX = 65_536


def say(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def read_text(p: str, cap: int) -> str:
    try:
        if p.lower().endswith((".docx", ".doc", ".rtf", ".odt", ".pages")):
            r = subprocess.run(["textutil", "-convert", "txt", "-stdout", p], capture_output=True, text=True, timeout=30, encoding="utf-8")
            t = r.stdout
        else:
            t = Path(p).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""
    # 0.9.7: the mark is inside the cap (a second slice by the caller used to cut it off, so the model never knew)
    if len(t) <= cap:
        return t
    mark = "\n[... cut by Pacenote at %d of %d characters]" % (cap, len(t))
    return t[:max(0, cap - len(mark))] + mark


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def previous_calls(live: str, title: str, n: int = 3, exclude=()) -> List[str]:
    """The same pick as the app's previousCallsBlock: transcripts of this meeting by title, newest first.
    PB-109: `exclude` holds call keys (file name without .app and .md) the PM took out of the series or picked into
    another one; they are skipped and do not take a slot."""
    want = slug(title)
    exclude = set(exclude or ())
    out, stems = [], set()
    try:
        names = sorted((str(p) for p in call_layout.files(live)), key=os.path.basename, reverse=True)
    except OSError:
        return []
    for full in names:
        name = os.path.basename(full)
        m = re.match(r"^(\d{4}-\d\d-\d\d-\d{4}-[^.]+)(\.app)?\.md$", name)
        if not m:
            continue
        core = slug(m.group(1)[16:])
        if not want or not (core == want or (min(len(core), len(want)) >= 4 and (want in core or core in want))):
            continue
        if m.group(1) in stems or m.group(1) in exclude:
            continue
        if RM.is_rehearsal(full) and not RM.is_rehearsal_title(title):   # PB-247: practice is not a previous call
            continue
        stems.add(m.group(1))
        named = str(call_layout.sidecar(full[:-3], ".named.md"))
        out.append(named if os.path.exists(named) else full)
        if len(out) == n:
            break
    return out


def current_state(notion_dirs: List[str]) -> List[str]:
    hits = []
    for d in notion_dirs:
        for root, _, files in os.walk(d):
            for f in files:
                if f.endswith(".md") and "current state" in f.lower().replace("-", " ").replace("_", " "):
                    hits.append(os.path.join(root, f))
    return sorted(hits, key=lambda p: -os.path.getmtime(p))[:2]


def talk_rules(skill: str) -> str:
    """0.9.7 (owner, 11.11): references/talk.md, the PM's own speech per slide, put into the talk prompt as it is."""
    t = read_text(os.path.join(skill or "", "references/talk.md"), 20_000) if skill else ""
    return ("\n\n## The talk rules (references/talk.md), follow them exactly\n" + t) if t else ""


def skill_rules(skill: str) -> str:
    parts = []
    for ref in ("references/sweep.md", "references/speech.md"):
        t = read_text(os.path.join(skill, ref), 40_000)
        if t:
            parts.append(f"## {ref}\n{t}")
    return "\n\n".join(parts)


def series_previous(r: dict, n: int = 3) -> List[str]:
    """PB-109: the previous calls of this call for the brief. The app sends `series_calls` for a series the PM put
    together by hand (its calls can have other titles; an empty list means none, no title fallback) and
    `series_exclude` for calls taken out of the series; without them it is the old pick by title."""
    if isinstance(r.get("series_calls"), list):         # PB-247: a rehearsal in the series gives its lessons only
        keep = RM.is_rehearsal_title(r.get("title", ""))
        return [p for p in r["series_calls"] if isinstance(p, str) and p and (keep or not RM.is_rehearsal(p))][:n]
    return previous_calls(r["live"], r["title"], n, exclude=r.get("series_exclude") or ())


def rehearsal_lessons(r: dict) -> str:
    """PB-247: the coach's lessons of a rehearsal of this call (rehearsal_memory.for_call: the series the app sent,
    else a rehearsal whose title names this call, last 14 days), as a prompt block; "" when there are none."""
    try:
        return RM.prompt_block(RM.for_call(r.get("live") or "", r.get("title", ""), calls=r.get("series_calls") or ()))
    except Exception:  # noqa: BLE001  (lessons never fail a preparation)
        return ""


_OPEN_CALL = re.compile(r"\[([^\[\]]+)\]\s*$")


def _open_of_rehearsal(line: str) -> bool:
    """PB-247: a series_open line of an item a rehearsal added (an older register keeps them until the cleanup)."""
    m = _OPEN_CALL.search(line)
    return bool(m) and RM.is_rehearsal(m.group(1))


def series_open_text(r: dict) -> str:
    """PB-109: the open commitments of a series the PM put together, as the app lists them (listed first)."""
    keep = RM.is_rehearsal_title(r.get("title", ""))     # PB-247: the app ends each line with " [<call key>]"
    lines = [str(x) for x in (r.get("series_open") or []) if str(x).strip() and (keep or not _open_of_rehearsal(str(x)))]
    if not lines:
        return ""
    name = r.get("series_name") or r.get("title", "")
    return (f'Open commitments of the series "{name}" (list them first in the brief\'s "Previous meetings" section, '
            "before anything else; check each against newer sources):\n" + "\n".join(lines))


def build_pack(r: dict) -> tuple:
    """The context pack and the labels used (0.8.5 shape). 0.9.7: picked by priority in prepcontext, see build_pack_ex."""
    pack, used, _, _ = build_pack_ex(r)
    return pack, used


def build_pack_ex(r: dict, route: str = "local") -> tuple:
    """0.9.7 (owner, case of 11.11): (pack, used, manifest, summary). The pinned sources (call context, deck, files
    the PM added) come first and whole; the project state next; the previous calls; then the folders the PM added by
    match and date instead of the alphabet. Nothing is cut silently: a compressed source says so in the pack and in
    the manifest (prep.json)."""
    from . import prepcontext
    previous = []
    lessons = rehearsal_lessons(r)
    if lessons:
        previous.append(("Lessons from the rehearsal of this call", lessons))
    if r.get("use_project_folder", True) and series_open_text(r):
        previous.append(("Open commitments of this series", series_open_text(r)))
    if r.get("use_project_folder", True) and r.get("include_prev", True):
        for p in series_previous(r):
            previous.append(("Previous call of this meeting: " + os.path.basename(p), read_text(p, 25_000)))
    return prepcontext.build(r, previous=previous, route=route)


# 0.9.7 (owner, case of 11.11): the talk of a presentation on the packed ways. The colleague's slides get their text
# too, as a backup for when the colleague drops out (shown folded in the window, never as cards).
SLIDES_SYS = """You write the talk of a presentation for the PM's call window, from the deck's slide texts, the
PM's speech documents and the brief. Answer with one JSON object and nothing else:
{{"slides": [{{"n", "title", "who", "speaker", "sec", "body", "numbers", "qa", "short", "skip"}}], "talk_min", "qa_min"}}
One entry per deck slide, n = the deck slide number, title from the deck. Keep "who" ("me", "shared", "other") and
"speaker" exactly as the lines above set them; the "sec" budgets of all slides together fit the talk time given above.
body: a list of {{"k": "p" | "s" | "h" | "c", "t": "<one paragraph>"}} (1-4 paragraphs) in {CALL_LANG}: what the PM
himself says on this slide, a real speech in the first person, never a retelling of the slide ("this slide shows" is
wrong), sized to its "sec" (about 2 words per second), taken from the speech documents when they have the slide (keep
their wording and numbers), else from the deck text and its speaker notes; never invent. The talk rules below decide.
numbers: up to 6 figures of the slide as short strings. qa: 1-2 likely questions {{"q", "a", "keywords"}} with answers
from the material. short: one sentence the slide can be reduced to. skip: true on the 1-3 PM slides that matter least.
EVERY slide gets body, numbers, qa and short, the colleague's ("other") slides too: they are the PM's backup when the
colleague drops out. No long dashes.
""" + UT.RULE       # PB-24 (SEC-01): the deck and the speech documents are fenced sources


def as_slides(s: str) -> dict:
    """The talk object from a model reply ({"slides": [...]}, or a bare list); {} when unusable."""
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (s or "").strip())
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j and s.lstrip().startswith("{"):
        try:
            v = json.loads(s[i:j + 1])
            if isinstance(v, dict) and isinstance(v.get("slides"), list):
                v["slides"] = [x for x in v["slides"] if isinstance(x, dict) and x.get("title")]
                return v
        except ValueError:
            pass
    lst = [x for x in as_list(s[s.find("["):] if "[" in s else "") if isinstance(x, dict) and x.get("title")]
    return {"slides": lst} if lst else {}


def with_context_line(brief: str, summary: dict, lang: str) -> str:
    from .prepcontext import summary_line, with_line
    return with_line(brief, summary_line(summary, lang)) if summary else brief


OPEN_SYS = """From the notes of the earlier calls and the material, list what is still OPEN for the next call. Be
exhaustive: a missing item costs the PM more than a repeated one. Write in {BRIEF_LANG}. No long dashes. Sections:
## Questions to the other side not answered yet (who asked, when, what is missing)
## Questions to us not answered yet
## Action items (owner, what, due, status: done / not done / unknown, with the source)
## Promises in flight (ours and theirs, with dates)
## Dates and deadlines ahead (expiries, releases, holidays, reports)
## People (who joined, left or is replaced; anyone in the invitation who has left the project)
## Questions to ask on the call (what may have changed since the newest source and matters for this call)"""

REVIEW_SYS = """You review a Live Brief for a project manager's call like a demanding senior PM. Compare it with the
open items list and the notes. List concretely what is missing, wrong, vague, unsupported by the sources, or in the
wrong language ({BRIEF_LANG} expected), section by section; also any "confirm / verify / check before the call" homework
for the PM, which must become a question on the call or go. No praise, only the fixes, numbered. No long dashes."""

REVISE_SYS = """Rewrite the Live Brief applying every fix of the review, using only the notes and the material (never
invent). Keep its first line, its sections and their order; keep everything correct that the review did not touch.
Write in {BRIEF_LANG}, quotes and ready phrases in {CALL_LANG}. No long dashes. Answer with the whole brief only."""

LANGS = {"uk": "Ukrainian", "en": "English", "es": "Spanish", "de": "German", "pl": "Polish", "ru": "Russian"}


def lang_name(code) -> str:
    """'uk' -> 'Ukrainian'; a code the resolver has a name for (it, pt, nl...) gets it; any other is written as the code."""
    c = call_language.normalize(code) or "en"
    return LANGS.get(c) or call_language.language_name(c)

NOTES_SYS = """You read one transcript of an earlier work call and write notes for the project manager (the PM) who
prepares the next call of the same meeting. Only what the transcript says; never invent. Speaker labels can be wrong
and names garbled. Write in {BRIEF_LANG}, no long dashes. Exactly these parts:
Date and length (from the file name and the times).
Discussed: 4-8 lines, what was said, with 1-3 short quotes in the original language.
Questions: every question asked, who asked, answered fully / partly / not.
Action items: who, what, when (as said).
Promises from our side (the PM's team), with dates.
The other side's concerns and moods (in one or two lines).
Open after the call: what is still unanswered or undecided.
""" + UT.RULE       # PB-24 (SEC-01)

BRIEF_SYS = """You prepare the PM for a work call: a Live Brief the PM reads before the call and keeps open during it.
Use only the material given (notes of earlier calls, project config, Current State, digest, the PM's context and
files). Never invent facts, names, numbers or dates; when something is unknown or may be old, say so in a few words
and go on with the most likely reading. Never give the PM homework before the call ("confirm", "verify", "check
whether"): the PM has only this brief and the call itself, no place to look things up (2026-11-12, owner). A gap that
matters for the call's goal becomes a question to ask on the call, in the checklist or the speech; a gap that does
not matter is left out. Newer facts win. Write the brief in {BRIEF_LANG}: this is the language resolved for this call and it overrides any language the
project config or any other material asks for; quotes and ready phrases in the call language ({CALL_LANG}).
No long dashes. Be concrete and detailed (1500-2500 words): dates, numbers, ticket keys, who said what.

Start with exactly this first line: {HEAD}
Then a short header: audience, call language, the call time, participants from the invitation (mark anyone the
material says has left the project as not expected), a freshness line (the newest source and what you cannot see),
the update period (since the last call of this meeting) and what was already said there and must not be repeated.

Before choosing questions, reconcile THIS call's participants, their roles, goal and named source document with the latest PM context. A repeated title does not imply the same interviewee. Explicit current corrections override older calls and saved instructions. If two sources really conflict and no current correction resolves them, put a short "Needs confirmation" section before the checklist (real conflicts only, at most 3, never things that are simply unknown): the likely reading first and what it rests on, then the other one in a line; do not silently reuse either interviewee's questions. With no conflict, leave the section out. Start with a "Live essentials" section: the goal, interviewee and role, primary document, 3-5 key facts/red lines and the open conflicts, if any. Keep that section below 180 words; preserve the detailed brief below it.

Then these sections, in this order, with these headings:
## 1. Checklist
"- [ ] **topic:** what to cover and what to get" lines (6-10), then "**Decisions to obtain:**" (a), (b), (c)...
## 1a. Previous meetings
One paragraph per earlier call (newest first, all of them): what was discussed with short quotes. Then
"**Open after N calls:**" with Questions (answered or not), Action items (owner, due, status), Promises in flight,
the other side's concerns.
## 2. Topic map
"- topic: \"keyword\", \"keyword\" (in every call language) -> one-line status" (8-12 lines).
## 3. Commitments in flight
Our side: ...; Their side: ...
## 4. Red lines
Decided items not to reopen, what never to say to this side, out of scope, who decides.
## 5. Names and aliases
Each person with the spellings speech recognition may produce; garbled product names.
## 7. Insight Bank
15-30 one-line insights with numbers and sources (date or document).
## Sources
What was read, what is old, what was not available.

Do not write a section 6 (the speech is written separately).

""" + UT.RULE       # PB-24 (SEC-01): also in the pack itself (prepcontext), for every pass that gets the material

SPEECH_SYS = """You write the PM's speech for the call: the update the PM gives when asked, from the brief and the notes.
In the call language ({CALL_LANG}); the explanation lines in {BRIEF_LANG}. No long dashes. Only facts from the material;
a point the material does not support is left out or asked as a question to the others, never marked for the PM to
check first. The full texts are said to the other side as they are: confident,
client-ready sentences ("Two-step login is on dev. Did your team try it?"), never notes to self ("I need to confirm
whether...") and never internal details the red lines exclude. Format, exactly:
## 6. My update
<one line in {BRIEF_LANG}: the period it covers>
Opening: "<one ready sentence>"
1. <short point, max 8 words>
   > <the full text to read aloud: 1-3 sentences, with the facts, dates and names of that point>
2. ...
6-9 points: what changed since the last call, open questions to the other side, what comes next. Every point has its
"> " full text."""

CARDS_SYS = """From the brief, write the instant cards of the call, following the skill's rules below. Answer with
one JSON list and nothing else: 15-25 cards {{"id","triggers","on","level","gist","phrase","note","cooldown_s"}};
triggers are lowercase distinctive phrases in every call language ({LANGS}), never one common word; gist in
{BRIEF_LANG} with an emoji; phrase in {CALL_LANG}, ready to say. Keep each card short."""

FACTS_SYS = """From the brief and the notes, write the fact book of the call, following the skill's rules below.
Answer with one JSON list and nothing else: 40-70 facts {{"id","title","text","keywords","source"}}; text with the
numbers, dates and names (one or two sentences); keywords in every call language ({LANGS}); source = the call date
or the document. Never invent a fact. A fact taken from a file the PM added (the primary document) gets
"primary": true and a source naming the file and its section; its points on what is missing and its ready answers
stay whole sentences, one fact per point (0.9.2)."""


def ollama_chat(url: str, model: str, system: str, user: str, on_tokens, max_out: int = 6000) -> dict:
    # 0.8.5: a cap on every pass and a repeat penalty: one pass looped for 25 minutes without them
    # 0.8.5: "think": false. Gemma 4 thinks by default and the thinking ate each pass's output cap (empty notes and
    # speech in the second test); the brief needs the answer, not the reasoning.
    body = json.dumps({"model": model, "stream": True, "keep_alive": "5m", "think": False,
                       "options": {"num_ctx": NUM_CTX, "temperature": 0.3, "num_predict": max_out, "repeat_penalty": 1.1},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
    from .providers import ensure_ollama
    ensure_ollama(url)                  # 0.8.6: starts Ollama when it is not running
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", data=body, headers={"Content-Type": "application/json"})
    text, last, n = [], {}, 0
    with urllib.request.urlopen(req, timeout=3600) as resp:
        for raw in resp:
            if not raw.strip():
                continue
            ev = json.loads(raw)
            if ev.get("error"):
                raise RuntimeError(ev["error"])
            piece = (ev.get("message") or {}).get("content") or ""
            if piece:
                text.append(piece)
                n += 1
                if n % 200 == 0:
                    on_tokens(n)
            if ev.get("done"):
                last = ev
    last["text"] = "".join(text)
    return last


def as_list(s: str) -> list:
    """A JSON list from a model reply; a list cut off by the output cap keeps its complete objects."""
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (s or "").strip())
    i = s.find("[")
    if i < 0:
        return []
    j = s.rfind("]")
    try:
        v = json.loads(s[i:j + 1]) if j > i else None
        if isinstance(v, list):
            return v
    except ValueError:
        pass
    k = s.rfind("},")
    while k > i:
        try:
            v = json.loads(s[i:k + 1] + "]")
            return v if isinstance(v, list) else []
        except ValueError:
            k = s.rfind("},", i, k)
    return []


def split_parts(text: str) -> tuple:
    """The one-pass answer (kept for tests and the fallback): BRIEF, CARDS and FACTS parts."""
    def part(name: str) -> str:
        m = re.search(r"===%s===\s*(.*?)(?====[A-Z]+===|\Z)" % name, text, re.S)
        return m.group(1).strip() if m else ""
    brief = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", part("BRIEF"))
    return brief, as_list(part("CARDS")), as_list(part("FACTS"))


def clean_md(t: str) -> str:
    return re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", (t or "").strip())


def insert_speech(brief: str, speech: str) -> str:
    """The speech goes in as section 6, before the Insight Bank."""
    speech = clean_md(speech)
    if not speech:
        return brief
    if not speech.lstrip().startswith("## "):
        speech = "## 6. My update\n" + speech
    m = re.search(r"^## (?:7\.|.*insight)", brief, re.M | re.I)
    return (brief[:m.start()] + speech.strip() + "\n\n" + brief[m.start():]) if m else brief.rstrip() + "\n\n" + speech.strip() + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", required=True)
    a = ap.parse_args(argv)
    r = json.loads(Path(a.request).read_text(encoding="utf-8"))
    t0 = time.time()
    res = {"ok": False, "duration_s": 0, "tokens": {"input": 0, "output": 0}, "model": r.get("model", ""), "error": None,
           "sources": [], "passes": []}
    url, model = r.get("url") or "http://127.0.0.1:11434", r["model"]

    caps = {"notes": 2500, "brief": 7000, "speech": 3000, "cards": 5000, "facts": 8000, "open": 3000, "review": 2500,
            "revise": 9000}

    def ask(name: str, system: str, user: str) -> str:
        t = time.time()
        out = ollama_chat(url, model, system, user, lambda n: say(stage="writing", pass_=name, pieces=n), caps.get(name, 6000))
        res["tokens"]["input"] += int(out.get("prompt_eval_count") or 0)
        res["tokens"]["output"] += int(out.get("eval_count") or 0)
        res["passes"].append({"pass": name, "s": int(time.time() - t), "in": int(out.get("prompt_eval_count") or 0),
                              "out": int(out.get("eval_count") or 0)})
        return out.get("text", "")

    try:
        call_codes = r.get("languages") or ["uk"]
        call_lang = lang_name(call_codes[0])
        # PB-32 (FB2, D56): the brief is in the call language the app resolved (brief_lang), never the interface language
        brief_lang = lang_name(r.get("brief_lang") or call_codes[0])
        langs = ", ".join(lang_name(c) for c in call_codes)
        title = UT.label(r["title"])      # PB-24 (SEC-01): the title comes from an invite, it stays on one line
        head = f'# Live Brief: {title} (prep, {r.get("when", "")}, local model {model})'
        call = (f'Call: "{title}", {r.get("when", "")}. Project: {r.get("project_name", "")}. Audience: '
                f'{r.get("audience", "auto")}. Meeting type: {r.get("call_type", "auto")}. Call languages: {langs}.')

        # Pass 1: notes of each earlier call of this meeting (rules/ai.yaml > local)
        say(stage="pack")
        notes = []
        prev = series_previous(r) if r.get("use_project_folder", True) else []
        for i, p in enumerate(prev):
            # rules/notes.yaml > preparation: an older call with full notes is read from them (no notes pass)
            stem = re.sub(r"(\.named)?\.md$", "", p)
            saved = str(call_layout.sidecar(stem, ".notes.md"))
            if i > 0 and os.path.exists(saved) and not r.get("own_notes"):
                notes.append(UT.fence("Notes: " + os.path.basename(saved), read_text(saved, 40_000)))   # PB-24 (SEC-01)
                res["sources"].append("Call notes: " + os.path.basename(saved))
                continue
            say(stage="model", pass_="notes", n=i + 1, of=len(prev))
            n = ask("notes", NOTES_SYS.format(BRIEF_LANG=brief_lang),      # PB-24 (SEC-01): the transcript is data
                    f"{call}\n\n" + UT.fence("Transcript " + os.path.basename(p), read_text(p, 60_000)))
            notes.append(UT.fence("Notes: " + os.path.basename(p), n))   # PB-24: written from the transcript, still data
            res["sources"].append("Previous call of this meeting: " + os.path.basename(p))
        pack, used, manifest, ctx = build_pack_ex(dict(r, include_prev=False))   # the notes stand for the transcripts
        res["sources"] += used
        res["context_summary"] = ctx       # the whole manifest goes to <base>.context.json
        notes_txt = "\n\n".join(notes) or "(no earlier calls of this meeting found)"

        # Pass 2: the brief, every section but the speech
        say(stage="model", pass_="brief")
        brief = clean_md(ask("brief", PA.append(BRIEF_SYS.format(BRIEF_LANG=brief_lang, CALL_LANG=call_lang, HEAD=head), "brief"),
                             f"{call}\n\n## Notes of the earlier calls (newest first)\n{notes_txt}\n\n## Material\n{pack}"))
        if not brief:
            raise RuntimeError("the model returned no brief")

        if r.get("deep"):
            # 0.8.5 (owner: can a local model come near Sonnet in 5-7 passes?): open items, a review, a revision
            say(stage="model", pass_="open")
            open_items = ask("open", OPEN_SYS.format(BRIEF_LANG=brief_lang),
                             f"{call}\n\n## Notes of the earlier calls (newest first)\n{notes_txt}\n\n## Material\n{pack}")
            say(stage="model", pass_="review")
            review = ask("review", REVIEW_SYS.format(BRIEF_LANG=brief_lang),
                         f"{call}\n\n## The brief\n{brief}\n\n## Open items\n{open_items}\n\n## Notes of the earlier calls\n{notes_txt}")
            say(stage="model", pass_="revise")
            revised = clean_md(ask("revise", REVISE_SYS.format(BRIEF_LANG=brief_lang, CALL_LANG=call_lang),
                                   f"{call}\n\n## The brief\n{brief}\n\n## The review\n{review}\n\n## Open items\n{open_items}"
                                   f"\n\n## Notes of the earlier calls\n{notes_txt}\n\n## Material\n{pack}"))
            if len(revised) > len(brief) * 0.6:
                brief = revised
            notes_txt += "\n\n## Open items\n" + open_items

        # Pass 3: the speech with full texts, then the cards and the facts
        say(stage="model", pass_="speech")
        speech = ask("speech", SPEECH_SYS.format(BRIEF_LANG=brief_lang, CALL_LANG=call_lang),
                     f"{call}\n\n## The brief\n{brief}\n\n## Notes of the last call\n{notes[0] if notes else '(none)'}"
                     + ("\n\n## " + rehearsal_lessons(r) if rehearsal_lessons(r) else ""))      # PB-247
        brief = insert_speech(brief, speech)
        say(stage="model", pass_="cards")
        rules = read_text(os.path.join(r["skill"], "references/sweep.md"), 40_000)
        m = re.search(r"\*\*Instant cards.*?(?=^## Refresh)", rules, re.S | re.M)
        cr = m.group(0) if m else rules[:15000]
        cards = as_list(ask("cards", CARDS_SYS.format(BRIEF_LANG=brief_lang, CALL_LANG=call_lang, LANGS=langs),
                            f"{call}\n\n## The skill's rules for cards and facts\n{cr}\n\n## The brief\n{brief}"))
        say(stage="model", pass_="facts")
        facts = as_list(ask("facts", FACTS_SYS.format(LANGS=langs),
                            f"{call}\n\n## The skill's rules for cards and facts\n{cr}\n\n## The brief\n{brief}\n\n## Notes of the earlier calls\n{notes_txt}"))

        base = r["base"]
        brief = with_context_line(brief, ctx, r.get("brief_lang") or "en")
        from .prepcontext import write_context
        write_context(base, manifest, ctx)
        call_layout.sidecar_mk(base, ".brief.md").write_text(brief.rstrip() + "\n\nSources (local model): " + "; ".join(res["sources"]) + "\n",
                                            encoding="utf-8")
        if cards:
            call_layout.sidecar_mk(base, ".cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
        if facts:
            call_layout.sidecar_mk(base, ".facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
        if r.get("lt"):
            say(stage="check")
            fix = ["--fix"] if not cards else []
            chk = subprocess.run(r["lt"] + ["prep-check", base + ".md"] + fix, capture_output=True, text=True, timeout=60, encoding="utf-8")
            m = re.search(r'"verdict"\s*:\s*"([^"]*)"', chk.stdout)
            res["check"] = m.group(1) if m else chk.stdout.strip()[-200:]
        res["ok"] = True
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{type(e).__name__}: {e}"[:400]
    res["duration_s"] = int(time.time() - t0)
    say(**res)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
