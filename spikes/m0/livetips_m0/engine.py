"""Event-driven tip engine: local signals -> (classify) -> tip -> diet -> window file.

Times: every timestamp in spans is "call seconds of day" from the injected clock, so it can be
compared with the recorder's seg_end. Monotonic time is used for durations of model calls.
"""
import functools
import json
import os
import re
import threading
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import jsonschema

from . import call_layout
from . import call_language
from . import prepfail
from . import say_lang
from . import usage
from . import codriver
from . import topic_gate
from . import topic_meaning
from . import tip_filter
from . import brief_guard
from . import contested
from . import agenda as agenda_mod
from . import time_budget
from . import agreement
from . import call_mode
from . import commitments as register
from . import rehearsal_memory
from .cost import cost_usd
from .prompt import disabled_triggers
from .providers import HedgedProvider
from .signals import Detector
from .situation import jaccard, next_situation, fresh_asks, streamed_head, _dicts_with
from .transcript import Line, hms_to_s, s_to_hms

WORD = re.compile(r"\w+", re.UNICODE)

# Meeting concept in code (2026-10-23, from the skill's hiring.md, presentation.md, SKILL.md "Tip diet").
# Coach role: money, dates and scope asked of the PM get a red "no numbers now" tip.
COACH_MONEY_CUES = ["price", "cost", "rate", "salary", "start date", "notice period", "budget",
                    "цінов", "вартіст", "ставк", "зарплат", "дата старту", "дату старту", "бюджет"]
COACH_MONEY_WORDS = {"ціна", "ціни", "ціну", "ціні", "ціною", "rate", "rates", "cost", "costs"}
MEETING_EXEMPT_PER_MIN = 2           # hiring tips ignore the orange rate, max 2 per minute
INTERVIEWER_ANSWER_WORDS = 40        # a them answer this long gets at most one "Уточни" tip
INTERVIEWER_MORE_WORDS = 150        # 2026-11-02: and one more for every 150 words the same answer goes on
TEAM_TIPS_PER_HOUR = 12              # team audience: non-red model tips per hour
QA_SHARE_MAX = 0.40                  # presentation Q&A: the PM's share below this for QA_WINDOW_S
QA_WINDOW_S = 60
PACING = re.compile(r"(time left|minutes? left|min left|pace|pacing|behind schedule|skip (the )?slides?|speed up|"
                    r"хвилин\w* (лишил|залишил)|залишилось \d+ ?хв|лишилось \d+ ?хв|темп|пропусти слайд|прискор|\bтаймінг|⏱)",
                    re.I | re.U)
OBSERVER_EVENT = ("Interview, role observer: the other side asked the candidate a question. Give ONE orange tip: gist = "
                  "the interviewer's question VERBATIM (merge rephrasings into one question, the 7-word limit does not "
                  "apply), phrase = what a strong answer contains, 4-5 sentences in the interview language, note = "
                  "'for comparison, not to say' written in the tips language. Never analyse the PM. trigger direct_question.")
# 0.9.x (owner, 2026-11-04): the interviewer gets answers to the other side's questions to them, and never a tip
# that answers for the interviewee.
GIST_REPEAT_S = 300                  # a non-red gist repeated within 5 minutes is dropped (rules/diet.yaml)
GIST_REPEAT_MIN = 0.6                # token overlap of the gists' content words
_GIST_LABELS = {"clarify", "уточни", "уточнити", "add", "додай", "fix", "зафіксуй", "ask", "спитай", "now", "зараз", "що"}


def gist_core(gist: str) -> set:
    """The content words of a gist: no emoji, no label words ("Clarify:", "Уточни"), no short words."""
    words = re.findall(r"[\w'ʼ’]+", gist.lower())
    return {w for w in words if len(w) > 2 and w not in _GIST_LABELS}


def jaccard_sets(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _other_agreement(a: dict, b: dict) -> bool:
    """PB-149: two agreement cards about different register items share the gist and the reply's template, but they are
    not a repeat of each other (each item is still once a call: Engine.agreements_shown)."""
    if a.get("kind") != "agreement_mismatch" or b.get("kind") != "agreement_mismatch":
        return False
    return (a.get("commitment") or a.get("topic") or "") != (b.get("commitment") or b.get("topic") or "")


RED_LATE_FACTOR = 2                  # a red tip may land up to 2 x stale_after_s after its speech (shown as late)
CORRECTION_MAX = 2000                # the PM's correction: who, goal, document; long text belongs in the prep
ANSWER_IN_PRIMARY_NOTE = ("\nThe other side stated something (not a question) that the prepared material answers: give the ready "
                          "answer, proof or caveat from the fact book, the cards or the brief, with fact_ids and the source. Skip only "
                          "when it was said aloud already or nothing concrete answers it.")
INTERVIEWER_ROLE_NOTE = ("\nThe PM is the interviewer (also in discovery interviews). When the other person asks the PM a question, "
                         "answer it for the PM from the brief and the facts. Otherwise never answer on behalf of the interviewee "
                         "or repeat their answer as a PM statement: give one open follow-up question, or nothing when it is "
                         "already answered. Address the current speaker, not the person named in an older brief.")
INTERVIEWER_EVENT = ("Interview, role interviewer: the other person (a candidate, or a colleague or user in a discovery or "
                     "research interview) just gave a long answer to the PM's question. Give ONE orange tip: gist starting with "
                     "'🟠 ' and 'Clarify: ' in the tips language, phrase = ONE open follow-up question the PM can ask now, in the "
                     "interview language, that digs into what was just said: the last concrete case (when, who, what happened next), "
                     "how often or how many, show it on screen, why it is done that way, what it costs or breaks; or the next "
                     "checklist or card question the answer leads to (cards Q1-Qn, their follow-ups). Never a yes/no or leading "
                     "question, never suggest answers. Skip only when the answer already gave a concrete case with numbers and "
                     "the next checklist question was asked. trigger add_fact.")
COACH_QUESTION_EVENT = ("Interview, role coach: the PM is being asked a question. Give ONE red tip: gist = what is asked, "
                        "phrase = a ready opening sentence, items = situation, action, result with a number, only from the "
                        "brief, the fact book or the cards. trigger direct_question.")
COACH_MONEY_EVENT = ("Interview, role coach: the other side asks about money, dates or scope (price, rate, salary, start date, "
                     "notice period, budget). Give ONE red tip: gist like '🔴 No numbers now' in the tips language, phrase = a calm sentence that "
                     "defers the number (for example 'I would like to understand the scope first and come back with a "
                     "number'), never a number. trigger direct_question.")
QA_EVENT = ("Presentation Q&A: someone in the audience asks a question after the talk. Answer it with one fact from the "
            "brief, the fact book or the cards, or skip. Never a timing or pacing tip. trigger direct_question.")


def meeting_role(meta: Optional[dict]) -> str:
    """observer, interviewer or coach on an interview call (legacy "candidate" = coach), else ""."""
    meta = meta or {}
    if meta.get("call_type") != "interview":
        return ""
    r = meta.get("hiring_role") or ""
    return "coach" if r == "candidate" else r


_HEAD_STR = r'"{}"\s*:\s*"((?:[^"\\]|\\.)*)"'


def partial_head(buf: str) -> Optional[dict]:
    """gist, level and topic from a streaming tip JSON once all three are complete (topic may be
    absent for red tips: red is shown on gist + level). None while incomplete or for a skip."""
    if '"skip"' in buf[:40]:
        return None
    out = {}
    for k in ("gist", "level", "topic"):
        m = re.search(_HEAD_STR.format(k), buf)
        if m:
            try:
                out[k] = json.loads('"' + m.group(1) + '"')
            except ValueError:
                return None
    if not out.get("gist") or out.get("level") not in ("red", "orange", "info"):
        return None
    if out["level"] != "red" and "topic" not in out:
        return None
    return out


# 0.9.2 (rules/ai.yaml > openai): a model running on after its answer writes stray tokens ("ેણ", "_REALTYPE").
# Call languages are written in these scripts; letters of any other one in a tip mean the text is garbled.
TIP_SCRIPTS = ("LATIN", "CYRILLIC", "GREEK")
GARBLED_TOKEN = re.compile(r"(?<![\w/.])_[A-Z]{4,}\b")


def garbled(obj: dict, keys=("gist", "detail", "why", "phrase", "note", "source", "items")) -> Optional[str]:
    """Why a tip's text looks garbled ("foreign script", "token"), else None."""
    parts = []
    for k in keys:
        v = obj.get(k)
        parts += v if isinstance(v, list) else [v]
    text = " ".join(str(x) for x in parts if x)
    if sum(1 for ch in text if unicodedata.category(ch)[0] in "LM"
           and not unicodedata.name(ch, "").startswith(TIP_SCRIPTS + ("COMBINING", "MODIFIER LETTER"))) >= 2:
        return "foreign script"
    if GARBLED_TOKEN.search(text):
        return "token"
    return None


DECIDE_ITEM = re.compile(r"\b(agree|decide|approve|confirm|sign off)|погод|виріш|затверд|підтверд|узгод", re.I)


def decided_on(item: str, decisions: List[str]) -> bool:
    """A decision of the call shares 2+ word stems (5 letters) with the agenda item."""
    stems = lambda t: {w[:5] for w in re.findall(r"[\w'’]{4,}", t.lower())}  # noqa: E731
    want = stems(re.sub(DECIDE_ITEM, " ", item))
    return any(len(want & stems(d)) >= 2 for d in decisions)


def first_json(text: str) -> Optional[dict]:
    i = text.find("{")
    while i >= 0:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[i:])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = text.find("{", i + 1)
    return None



def load_active_decisions(project_dir: str, limit: int = 30) -> list:
    """0.8.8 (rules/decisions.yaml > snapshot): <project>/pacenote/decisions.md, written before the preparation."""
    if not project_dir:
        return []
    try:
        from .decision_notion import parse_snapshot
        return parse_snapshot((Path(project_dir) / "pacenote" / "decisions.md").read_text(encoding="utf-8"))[:limit]
    except (OSError, ValueError):
        return []


def decision_conflict_card(d: dict, c: dict, t: str, uk: bool) -> dict:
    """The card of rules/decisions.yaml > during_call: "<DD.MM> decided: X (who)" and one sentence to remind them."""
    date = str(d.get("date") or "")
    dm = "{}.{}".format(date[8:10], date[5:7]) if len(date) >= 10 else date
    who = " ({})".format(d["stated_by"]) if d.get("stated_by") else ""
    gist = "{} {}: {}{}".format(dm, "вирішили" if uk else "decided", d.get("title", ""), who).strip()
    remind = str(c.get("remind") or "").replace(chr(0x2014), "-").strip()
    return {"schema_version": 1, "engine": "app", "kind": "decision_conflict", "level": "info", "t": t, "at": t,
            "src": c.get("t") or t, "who": str(c.get("who") or ""), "gist": gist, "items": [remind] if remind else []}

def threads_path(cfg: dict, out_dir: Path, stem: str) -> Path:
    """Ask threads: <call>.app.threads.jsonl next to the tips file the window reads (live mode passes tips_out)."""
    tips = str(cfg.get("tips_out") or "")
    if tips.endswith(".tips.jsonl"):
        return Path(tips[:-len(".tips.jsonl")] + ".threads.jsonl")
    return call_layout.sidecar(out_dir / stem, ".app.threads.jsonl")


class JsonlWriter:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, obj: dict) -> None:
        with self.lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, default=lambda o: str(type(o).__name__)) + "\n")


def _contested_cfg_of(eng) -> dict:
    """PB-251: the engine's contested settings (an engine built without __init__ in a test has the defaults)."""
    return getattr(eng, "contested_cfg", None) or contested.DEFAULTS


def _contested_pool_of(eng) -> Tuple[str, str]:
    """PB-251: the call picture's PREPARED FACTS and FOUND blocks; ("", "") for an object that is no full engine."""
    pool = getattr(eng, "_contested_pool", None)
    return pool() if pool is not None and hasattr(eng, "contested_cfg") else ("", "")


class PhraseLangWriter(JsonlWriter):
    """PB-106: the tips file's writer; every tip, answer and card with a phrase passes `check` (the phrase language
    backstop) right before it is written, whichever path made it."""

    def __init__(self, path: Path, check: Callable[[dict], dict]):
        super().__init__(path)
        self.check = check
        self.gate: Optional[Callable[[dict], bool]] = None   # PB-250: the call mode (False: held, not for the window)

    def write(self, obj: dict) -> None:
        if self.gate is not None and isinstance(obj, dict) and not self.gate(obj):
            return
        # PB-251: a card with items or a detail passes too (a contested fact is taken out of them, _phrase_backstop);
        # r6: a gist too, so no path can write a card whose gist states a contested fact
        if isinstance(obj, dict) and (obj.get("phrase") or obj.get("items") or obj.get("detail") or obj.get("details")
                                      or obj.get("gist")):
            obj = self.check(obj)
            if obj is None:          # PB-251 r6: a card whose gist states a contested fact (_phrase_backstop final)
                return
        super().write(obj)


# 2026-10-26 review: the engine keeps a running picture of the call (Haiku, every ~10 s) instead of
# judging every line alone: the topic and whose it is, open asks to the PM, what the PM took on,
# decisions, which speech points were said. The window shows it as a status line and an "On me" panel.
SITUATION_SYS = """You keep the running state of a video call for a project manager (the PM). The PM's lines are labelled "{me}"; the PM is addressed as: {aliases}. The PM's own projects: {projects}. Participants: {people}. Today: {today}.
Return JSON only, no prose:
{{"topic": "<what is discussed now, max 6 words, in {lang}>", "owner": "<who leads this topic: a name, PM, or empty; never a transcript channel label>", "mine": true|false, "floor": "<who speaks now: a name or PM>",
 "asks": [{{"id": "a1", "t": "<HH:MM:SS of the line>", "who": "<name>", "what": "<what the PM is asked, max 12 words, in {lang}>", "type": "question|request|update"}}],
 "actions": [{{"id": "m1", "what": "<what the PM must do, max 12 words, in {lang}>", "due": "<day or date, or empty>", "from": "<who asked, or PM>"}}],
 "decisions": ["<a decision made on this call, max 14 words, in {lang}>"],
 "speech_done": [<numbers of the PM's speech points already said aloud by the PM>]}}
Rules:
- mine = the topic is about the PM's projects or work, or the PM is asked or assigned something in it. Someone else's update about their own project is not mine.
- asks = OPEN questions or requests TO THE PM: by name, by "you" after the PM spoke, or about the PM's projects; also a request said in the third person ("Alex will check"). type update = the PM is asked for their status or given the floor for their update (also by a nickname or short form of the PM's name, "давай", "твоя черга", "over to you", or the host moving to the PM's projects). Remove an ask once the PM answered it or did it. Questions to other people, and questions the PM asked others, are not asks.
- actions = only what the PM personally took on in the PM's own lines ("{me}": "I will...", "я зроблю...") or what someone explicitly assigned to the PM by name or "you" in reply to the PM (keep them until the call ends, update the due date when it changes). The PM taking an item over counts too: "це на мені", "я беру", "беру на себе", "I'll take it", "that's on me" said by the PM after an item makes that item the PM's action. NEVER an item from someone else's update about their own work, even in the first person ("I will prepare the report for Brian" said by another speaker is THEIR task), never a task for another named person, never a general to-do of the team. When unsure who owns it, leave it out.
- decisions = only decisions actually agreed aloud, keep them all.
- speech_done = only points the PM said aloud in the PM's own lines ("{me}"); nobody else's update counts. Empty until the PM gives the update.
- Keep the ids of items you keep; new items get new ids. Never invent: only what was said."""

SITUATION_STRONG = re.compile(r"(\?|\b(you|your|ти|тобі|тебе|твій|твоя|ваш|вам|вас|can you|could you|зможеш|можеш|глянь|подивись|перевір|скинь|надішли|зроби)\b)", re.I)

# "Your turn", "your turn soon", "pause: you can start" (PM sync review 2026-10-23).
TURN_GIST = re.compile(r"(твоя черга|твій черг|черга .{0,12}тебе|можеш почати|your turn|you can start|over to you)", re.I)


def context_windows(lines, end: float, span: float, bucket: float, tail_s: float = 90):
    """Split the call so far into the earlier lines and the live tail (0.8.3, prompt caching).

    The border between them moves in fixed `bucket` steps, not with every new line, so every request inside
    one bucket starts with the same earlier lines and reads them from the cache. The tail is at least
    `tail_s` seconds and at most `tail_s + bucket`. Lines are in time order and have `t_s`."""
    cut = ((end - tail_s) // bucket) * bucket if bucket else end - tail_s
    lines = [l for l in lines if l.t_s <= end]
    earlier = [l for l in lines if cut - span < l.t_s <= cut]
    return earlier, [l for l in lines if l.t_s > cut]


# 2026-10-26 client call: 16 red tips in 33 min, most for questions to the room. Red is for the PM:
# addressed by name or "you", a new request, the PM's commitment, or an open ask the call picture found.
RED_TRIGGERS = ("new_requirement", "pm_commitment", "contradicts_decision", "pm_factual_error",
                "scope_pushback", "value_doubt")


def demote_red(obj: dict, trigger: str, span: dict) -> None:
    if obj.get("level") != "red" or span.get("to_pm") or span.get("force_level") or obj.get("trigger", trigger) in RED_TRIGGERS:
        return
    obj["level"] = "orange"
    if obj.get("gist", "").startswith(("🎯", "🔴")):
        obj["gist"] = "🟠" + obj["gist"][1:]


def tip_timing(span: dict, c, done: float) -> None:
    span["tip_ttft_ms"] = c.ms(c.t_first_token)
    span["tip_gist_ms"] = c.ms(c.t_gist)
    span["tip_ms"] = c.ms(c.t_done)
    if c.t_gist is not None:
        span["gist_at"] = span["tip_start"] + (c.t_gist - c.t_start)
    span["tip_done"] = done


SOURCE_MAX = 160


def tip_detail(obj: dict) -> str:
    """Theme pass stage 3 (2026-11-19): the quieter line under the key line. The model wrote "why" before."""
    return str(obj.get("detail") or obj.get("why") or "").strip()


def tip_source(obj: dict, sources: Optional[Callable[[List[str]], str]] = None) -> str:
    """Theme pass stage 3: where the tip comes from ("Release plan · Nov 14"). The model's own source first,
    else the sources of the facts it used (fact_ids, from the fact book and the cards). The old free-text note
    is left as it is: it was not always a source ("for comparison, not to say"), the windows still read it."""
    src = str(obj.get("source") or "").strip()
    if not src and sources and obj.get("fact_ids"):
        try:
            src = sources([str(x) for x in obj.get("fact_ids") or []]) or ""
        except Exception:
            src = ""
    src = re.sub(r"^(sources?|джерела|джерело)\s*:\s*", "", src, flags=re.I)
    return src[:SOURCE_MAX]


def tip_item(obj: dict, uid: str, line: Line, trigger: str, done: float, late: bool,
             sources: Optional[Callable[[List[str]], str]] = None) -> dict:
    item = {"schema_version": 1, "engine": "app", "uid": uid, "t": s_to_hms(done), "src": line.t, "kind": "tip",
            "level": obj.get("level", "orange"), "gist": obj["gist"], "detail": tip_detail(obj), "phrase": obj.get("phrase", ""),
            "items": obj.get("items", []), "note": obj.get("note", ""), "source": tip_source(obj, sources), "topic": obj.get("topic", ""),
            "trigger": obj.get("trigger", trigger), "fact_ids": obj.get("fact_ids", []),
            "at": s_to_hms(done), "late": late}
    return {k: v for k, v in item.items() if v not in ("", [], None) or k == "late"}


SOS_EVENT = ("HELP NOW pressed: the PM is speaking and cannot type. Give ONE red tip now: gist starting with "
                     "'🆘 ', the next sentence the PM can say right now (answer to the open question, a fact with its number, "
                     "or a bridge such as 'Let me give you the exact number after the call.'), up to 2 fact lines. Never skip. Add \"answered\": false when no concrete fact answers the open question (a deeper search then starts by itself).")
ASK_TAIL = (" The PM's text is an instruction to understand, not search words: it may be a fragment, refer to an earlier "
            "ask or to what is happening on the call; work out what the PM needs right now from the moment of the call. "
            "Add \"answered\": true only when your answer gives that; a nearby fact from the brief is not an answer. "
            "When the context here does not hold it but the project may (earlier calls, research and notes in the project "
            "folder, Notion pages), add \"search\": \"<what to find, in your own words>\"; the project is then searched. "
            "Never skip a typed question: when the answer is not here, gist says what is known nearest and phrase is a "
            "sentence the PM can say right now (an honest bridge such as checking and coming back with a date).")


# 2026-11-02 (owner, two calls): "Anything else you wanted to go over today?" got "Nope, my list is closed" while four
# brief items were still open, and "що я там ще забув?" got "no question to you". The wrap check lists what is not
# covered yet: agenda items and the brief's "Decisions to obtain", checked against the whole transcript.
ANY_ELSE = re.compile(r"\b(anything else|any(thing)? other (questions?|items?|topics?|things?)|what else|something else|"
                      r"anything (you wanted|we should|i('m| am) (missing|forgetting))|is that (all|everything)|"
                      r"щось ще|що ще (є|в тебе|у вас|обговори|додати)|ще якісь (питання|теми)|є ще (питання|щось)|"
                      r"чи все|це все\?)", re.I | re.U)
WRAP_SAY = re.compile(r"\b(my list is|that'?s (all|it) from (me|my side)|nothing else from (me|my side)|i think we covered|"
                      r"we covered (everything|it all)|по всьому пройшли|все пройшли|в мене все|у мене все|більше питань нема|"
                      r"ми все покрили|покрили з того)", re.I | re.U)
WRAP_ASK = re.compile(r"(забув|забула|пропустив|не спитав|не обговорили|що ще|що лишилось|що залишилось|forgot|forget|missed|"
                      r"what else|not covered|what is left|what's left|anything left)", re.I | re.U)
WRAP_GAP_S = 300
WRAP_MIN_S = 480          # not in the first 8 minutes of the call
WRAP_EVENT = ("WRAP CHECK: the call may be ending (someone asked whether there is anything else, the PM said he is done, "
              "or the PM asked what he forgot). Compare the WHOLE CALL TRANSCRIPT below with the AGENDA and DECISIONS TO "
              "OBTAIN. Give ONE red tip: gist like '🎯 Not covered yet: N' in the tips language; items = up to 5 items "
              "that were NOT really talked about or NOT obtained (an item only named in passing counts as not covered; "
              "the agenda states are a hint, the transcript decides; never list an item marked [skip], the PM dropped it), each a short line the PM can raise now; phrase = "
              "one sentence in the call language to raise the first one (for example 'One more thing before we go: ...'). "
              "When everything was covered: gist '✅ All covered' in the tips language, items = the 1-2 next steps with "
              "owner and date heard on the call, or 'next step has no date' when none was said. Never skip.")


def not_answered(obj: Optional[dict]) -> bool:
    return (not obj) or bool(obj.get("skip")) or obj.get("answered") is False


def search_roots(cfg: Optional[dict]) -> List[str]:
    """The folders a search may read: the project folder and the folders added to the call, never the Company
    playbook (PB-118: it has its own block, with no client scope). The one place for it: the engine's own search and
    the CLI ways of a thread (thread_agent, review PB-179 r3: they took the raw folders) both use this."""
    from . import company
    cfg = cfg or {}
    pb = company.playbook_dir(cfg)
    roots: List[str] = []
    for d in [cfg.get("project_root")] + list(cfg.get("extra_dirs") or []):
        if isinstance(d, str) and d and d not in roots and Path(d).is_dir():
            if pb and company.inside(d, pb):
                continue
            roots.append(d)
    return roots


def no_ready_answer(kind: str, uk: bool, searching: bool = True, playbook: bool = False,
                    say_uk: Optional[bool] = None) -> dict:
    """The card when the model has no answer: the gist in the tips language, the phrase in the call's (PB-106)."""
    gist = ("🆘 " if kind == "sos" else "") + ("Готової відповіді немає, шукаю в папці проєкту" if uk else
                                                   "No ready answer, searching the project folder")
    if searching and playbook:   # PB-118 r1: the playbook holds nothing for it, the project folder is searched next
        gist = ("🆘 " if kind == "sos" else "") + ("Немає підтвердження в плейбуці компанії, шукаю в папці проєкту" if uk else
                                                       "No evidence in the company playbook, searching the project folder")
    if not searching:
        gist = "Готової відповіді немає" if uk else "No ready answer"
        if playbook:     # PB-118 (SX9): the Company playbook was searched too and holds nothing for it
            gist = ("🆘 " if kind == "sos" else "") + ("Немає підтвердження ні в брифі, ні в плейбуці компанії" if uk else
                                                           "No evidence in the brief or the company playbook")
    phrase = ("Дайте мені хвилину, я перевірю і скажу точно." if (uk if say_uk is None else say_uk)
              else "Give me a minute, I will check and tell you exactly.")
    return {"gist": gist, "phrase": phrase, "level": "info", "topic": kind}


def request_item(obj: dict, kind: str, text: str, src: str, done: float,
                 sources: Optional[Callable[[List[str]], str]] = None) -> dict:
    item = {"schema_version": 1, "engine": "app", "t": s_to_hms(done), "src": src,
            "kind": "tip" if kind == "sos" else "answer", "level": "red" if kind == "sos" else obj.get("level", "info"),
            "gist": obj.get("gist", ""), "detail": tip_detail(obj), "phrase": obj.get("phrase", ""), "items": obj.get("items", []),
            "note": obj.get("note", ""), "source": tip_source(obj, sources), "at": s_to_hms(done)}
    if kind == "ask":
        item["q"] = text
    return {k: v for k, v in item.items() if v not in ("", [], None)}


SPEECH_JSON = re.compile(r"^##\s*speech\.json\s*\n(\{.*?\})\s*$", re.M | re.S)
SPEECH_SECTION = re.compile(r"^##\s*(?:\d+\.\s*)?(?:Мій спіч|Твій спіч|My speech|Your speech|My update|Мій апдейт)[^\n]*\n(.*?)(?=^##\s|\Z)",
                            re.M | re.S | re.I)


def speech_cards(text: str) -> List[dict]:
    """Speech cards already written to a tips file, oldest first."""
    out = []
    for ln in text.splitlines():
        if '"speech"' not in ln:
            continue
        try:
            it = json.loads(ln)
        except ValueError:
            continue
        if it.get("kind") == "speech":
            out.append(it)
    return out


def speech_from_brief(brief_text: str, default_gist: str):
    """The ready "## speech.json" item of the brief, else one built from the speech section, else None."""
    return speech_json(brief_text) or speech_section(brief_text, default_gist)


def speech_json(brief_text: str):
    m = SPEECH_JSON.search(brief_text)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def speech_section(brief_text: str, default_gist: str) -> Optional[dict]:
    """The speech section of the brief. A "> " line right under a point is that point's full text (speech.md)."""
    m = SPEECH_SECTION.search(brief_text)
    if not m:
        return None
    body = [l.strip() for l in m.group(1).splitlines() if l.strip() and not l.startswith("#")]
    quoted = lambda l: l.startswith('"') or l.startswith("“")  # noqa: E731
    gist = next((l.strip("* ") for l in body if l.startswith("**")), default_gist)
    phrase = next((l.strip('"“” ') for l in body if quoted(l)), "")
    items: list = []
    for l in body:
        if l.startswith(">"):
            full = l.lstrip("> ").strip()
            if items and full:
                last = items[-1] if isinstance(items[-1], dict) else {"text": items[-1], "full": ""}
                last["full"] = (last["full"] + " " + full).strip()
                items[-1] = last
            continue
        if not l.startswith("**") and not quoted(l):
            items.append(l.lstrip("-* "))
    return {"gist": gist, "phrase": phrase, "items": items[:12]}


def speech_point(x):
    """A speech point as the window takes it: a plain string, or {"text", "full"} when it has a full text."""
    if isinstance(x, dict):
        text, full = str(x.get("text") or "").strip(), str(x.get("full") or "").strip()
        return {"text": text, "full": full} if full and full != text else text
    return str(x)


def point_text(x) -> str:
    """The short line of a speech point."""
    return str(x.get("text") or "") if isinstance(x, dict) else str(x)


def similar_topic(topic: str, topics: List[str], sim: float) -> bool:
    return bool(topic) and any(jaccard(topic, t) >= sim for t in topics)


def same_tip(obj: dict, shown: dict, sim: float) -> bool:
    """The same gist, or a topic close enough to one already shown."""
    return obj.get("gist", "") == shown.get("gist") or similar_topic(obj.get("topic", ""), [shown.get("topic", "")], sim)


def mentions_money(text: str) -> bool:
    tl = text.lower()
    words = re.findall(r"[\w'ʼ’]+", tl)
    if any(w in COACH_MONEY_WORDS for w in words):
        return True
    return any((c in tl) if " " in c else any(w.startswith(c) for w in words)
               for c in COACH_MONEY_CUES if c not in ("rate", "cost"))


# 2026-11-02 (a discovery interview): the PM's "Мхм", "Ну да", "Ok" were taken as his last question, so the
# clarify tip stopped after the first answers. Short acknowledgements are skipped when looking for the question.
BACKCHANNEL = set("""мхм мг ага ахам угу ну да так та ок окей ok okay yes yeah yep right sure got it i see понятно зрозуміло
ясно добре норм нормально класно супер цікаво interesting cool nice great т е тобто 100 точно звісно ясне ага-ага""".split())


# PB-119: words that tie a question to what was just said (rules/diet.yaml > moved_on): pronouns anywhere in it,
# linking words only as its first word ("And does it...", "А скільки...")
MOVED_ON_FOLLOW_UP = tuple("""it its that those these this them they same це цього цим цієї воно його її їх ці цей ця
той ті""".split())
MOVED_ON_FOLLOW_UP_OPEN = tuple("""and also plus а і й та також ще""".split())
# PB-119 review r4: phrases with which the other side opens a new subject (rules/diet.yaml > moved_on > shift). Word
# overlap cannot tell "What does a seat cost?" (still the price) from a new subject, so only these say "moved on".
# "Another question" or "наступне питання" often opens a follow-up on the same subject, so they are not in it.
MOVED_ON_SHIFT = ("let us talk about", "let's talk about", "let us move on", "let's move on", "moving on",
                  "next topic", "another topic", "a different topic", "change the subject", "on another note",
                  "давайте поговоримо про", "давайте про інше", "давайте перейдемо", "перейдемо до", "інша тема",
                  "наступна тема", "змінимо тему")
# PB-119 review r5: a shift phrase right after one of these words is negated ("We are not moving on yet"). "No" and
# "ні" are left out: "No, let's move on" is a real shift.
MOVED_ON_NEGATION = frozenset("""not never don't aren't isn't won't не""".split())


def _on_topic(key: set, words: set) -> bool:
    """PB-119 review r2: a later line touches a tip's topic. Whole content words (topic_gate.stems with no cut) match
    by their 5-letter stem, as the topic gate does; two Cyrillic words also by a shared start of max(3, shorter - 2)
    letters, since topic_gate.stems strips endings of Latin words only ("ціна", "ціну", "ціною"; "бюджет",
    "бюджету"). A false match keeps the tip, as before PB-119."""
    cut = {w[:5] for w in key}
    for w in words:
        if w[:5] in cut:
            return True
        if CYRILLIC.match(w):
            for k in key:
                n = max(3, min(len(w), len(k)) - 2)
                if CYRILLIC.match(k) and len(k) >= n and len(w) >= n and w[:n] == k[:n]:
                    return True
    return False


def help_now_hold(question: str, lang: str, rule: Optional[dict]) -> Optional[Tuple[str, str]]:
    """PB-176 (rules/diet.yaml > help_now_hold): the holding line HELP NOW shows at once while the model answers, as
    (kind, line), or None (no line in this language, or no rule). question is the other side's open question ("" when
    there is none): the first kind whose pattern matches it, else "question"; no question: "other". No model call."""
    rule = rule or {}
    lang = str(lang or "")
    pick = None
    if question.strip():
        # the last sentence, its leading fillers off, so "^when" means a question that starts with "when"
        tail = [s for s in re.split(r"(?<=[.!?])\s+", question.strip()) if s.strip()][-1]
        fill = "|".join(re.escape(str(w)) for w in (rule.get("fillers") or []))
        if fill:
            tail = re.sub(r"^\W*(?:(?:{})\b[\s,]*)+".format(fill), "", tail, flags=re.I)
        tail = tail.strip(" \t,;:-")
        for k in rule.get("kinds") or []:
            if any(re.search(p, tail, re.I) for p in (k.get("match") or [])):
                pick = (str(k.get("name") or "question"), k)
                break
        pick = pick or ("question", rule.get("question") or {})
    else:
        pick = ("other", rule.get("other") or {})
    line = str(pick[1].get(lang) or "").strip()
    return (pick[0], line) if line else None


CYRILLIC = re.compile(r"^[а-щьюяєіїґ'ʼ’]+$")
# PB-119 review r3: tags that name a kind of card, not its subject (rules/sales.yaml > help_now_card > generic_tags)
CARD_GENERIC_TAGS = ("competitor", "competitors", "objection", "objections", "answer", "faq", "general", "конкурент",
                     "конкуренти", "заперечення", "відповідь")


def help_now_card(question: str, cards: List[dict], rule: Optional[dict] = None) -> Optional[dict]:
    """PB-119 (rules/sales.yaml > help_now_card): the answer card HELP NOW shows at once for the other side's question,
    or None. A card matches when the question has 1) one of its subject tags (not a kind of card such as
    "competitor"; every word of a tag of several words), 2) its whole title of at least stems_min content words, or
    3) for a competitor card, the competitor's name said as a name (_rival_named). "Use when" only ranks the matches.
    Words match whole (_card_word: an English ending is dropped, so "price", "pricing" are one word, but "north" is not
    "Northwind"; Ukrainian forms of one word too: "ціна", "ціну"). One subject tag is enough ("What is your pricing?"
    gets the price card). Title words alone never match ("too high a risk" is no hit for "Price is too high"), nor does
    one word of a one-word title ("security" for "Security"). Among matches the card with the most shared words of its
    title, tags and use-when wins, the first one on a tie. Review r7 (owner 28.11, option b): no match is sure enough
    to skip the model (a whole name may still miss the question: "We use Northwind Analytics today, can you import our
    dashboards?"), so the model always follows the card (Engine.on_request)."""
    rule = rule or {}
    q = topic_gate.stems(question, 99)
    if not q:
        return None
    generic = {str(t).lower() for t in rule.get("generic_tags", CARD_GENERIC_TAGS)}
    need = int(rule.get("stems_min", 2))

    def hit(s: str) -> bool:
        return any(_card_word(s, w) for w in q)
    best, score = None, 0
    for c in cards or []:
        title = topic_gate.stems(c["title"], 99)
        tag = any(all(hit(s) for s in st) for st in
                  (topic_gate.stems(t, 99) if t.lower() not in generic else set() for t in c["tags"]) if st)
        whole_title = len(title) >= need and all(hit(s) for s in title)
        rival = (_rival_named(c["title"], question, generic)
                 if c.get("type") == "competitor" or "конкурент" in c["tags"] else "")
        if not (tag or whole_title or rival):
            continue
        head = topic_gate.stems(c["title"] + " " + " ".join(c["tags"]) + " " + c["use_when"], 99)
        sc = sum(1 for s in head if hit(s))
        if sc > score:
            best, score = c, sc
    return best


def _same_text(a: str, b: str) -> bool:
    """PB-119 review r7: the same sentence apart from case, spaces and punctuation."""
    def norm(x: str) -> str:
        return " ".join(re.sub(r"[^\w]+", " ", str(x or "").lower()).split())
    return bool(norm(a)) and norm(a) == norm(b)


def _rival_named(title: str, question: str, generic: set) -> str:
    """PB-119 review r3: a competitor card's name (the first word of a title of up to 3 words, not a kind of card word)
    said in the question as a name: with a capital letter and not as its first word ("Is Acme cheaper?", "Чим ви
    кращі за Акме?"), so a phrase title ("Old competitor card", "Cheaper alternatives") is no hit for "Is it old?".
    Returns the name in lower case, or "" when it is not said."""
    parts = re.findall(r"[\w'ʼ’-]+", title)
    if not parts or len(parts) > 3 or not parts[0][:1].isupper():
        return ""
    first = parts[0].lower()
    if first in generic or first.rstrip("s") in generic:
        return ""
    # the first word of every sentence has its capital anyway ("Thanks. Old setups...")
    said = [w for part in re.split(r"[.!?…]+", question) for w in re.findall(r"[\w'ʼ’-]+", part)[1:]]
    return first if any(w[:1].isupper() and _card_word(first, w.lower()) for w in said) else ""


# PB-119 review r4: Ukrainian noun and adjective endings, longest first (_uk_stem)
UK_ENDINGS = tuple(sorted("""ами ями ого ому ими ою ею єю ах ях ові еві єві ом ем ям ів їв ій ий ая яя их ім а я у ю е
є і ї и о ь""".split(), key=len, reverse=True))


def _uk_stem(w: str) -> str:
    """A Ukrainian word without its ending (the longest of UK_ENDINGS that leaves at least 3 letters): "ціна", "ціну",
    "ціною" -> "цін"; "плата" -> "плат", "план" stays "план"; "цінний" -> "цінн"."""
    for e in UK_ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[:-len(e)]
    return w


def _card_word(a: str, b: str) -> bool:
    """PB-119 review r3, r4: two whole content words (topic_gate.stems(..., 99)) are one word for a card match: equal
    (an English word has lost its ending there), or two Cyrillic words equal once their Ukrainian ending is removed
    (_uk_stem: "ціна", "ціну", "ціною"; "безпека", "безпеки"; not "план" and "плата", "кошти" and "кошик", "ціна" and
    "цінний" or "цінуємо"). A form that also changes its stem ("безпеці") is no match: the model answers."""
    if a == b:
        return True
    if not (CYRILLIC.match(a) and CYRILLIC.match(b)):
        return False
    return _uk_stem(a) == _uk_stem(b)


def is_backchannel(text: str) -> bool:
    t = (text or "").strip()
    if "?" in t:
        return False
    words = re.findall(r"[\w'ʼ’-]+", t.lower())
    return len(words) <= 1 or (len(words) <= 4 and all(w in BACKCHANNEL for w in words))


def question_said(text: str, limit: int = 100) -> str:
    """PB-169 r1: the question in a line as it was said, for a quote on a card: from the first sentence with "?" to
    the last one ("... реліз експорту? Так?" keeps the question, not only the tag), the whole line when none has one.
    Over `limit` the end is kept from a word boundary with a leading "…", so the "?" is never cut off (a long
    preamble goes instead)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    parts = re.split(r"(?<=[.!?…])\s+", t)
    asked = [n for n, s in enumerate(parts) if "?" in s]
    s = " ".join(parts[asked[0]:asked[-1] + 1]) if asked else t
    if len(s) <= limit:
        return s
    tail = s[-(limit - 1):]
    cut = tail.find(" ")
    return "…" + (tail[cut + 1:] if 0 <= cut < len(tail) - 1 else tail)


def last_question_and_answer(hist: List[Line]):
    """The PM's last real line (acknowledgements skipped) and the other side's lines after it (newest first)."""
    answer = []
    for h in reversed(hist):
        if h.speaker == "me":
            if is_backchannel(h.text):
                continue
            return h, answer
        answer.append(h)
    return None, answer


OWNER_DATE = (re.compile(r"\b(by|till|until|до|на|в)\s+(monday|tuesday|wednesday|thursday|friday|понеділ|вівтор|серед|четвер|п.ятниц|завтра|tomorrow|\d{1,2}[./]\d{1,2})"),
              re.compile(r"\b(i will|i'll|я зроблю|я візьму|беру на себе|will do|візьм)"))


def turn_resolved(trigger: str, after: List[Line]) -> Optional[str]:
    if trigger not in ("your_turn", "direct_question"):
        return None
    pm = [h for h in after if h.speaker == "me"]
    if len(pm) >= 2 or any(len(h.text) > 80 for h in pm):
        return "pm_answered"
    if len([h for h in after if h.speaker == "them"]) >= 3 and not pm:
        return "talk_moved_on"
    return None


def owner_or_date_said(trigger: str, after: List[Line]) -> Optional[str]:
    if trigger != "fix_owner_date":
        return None
    txt = " ".join(h.text for h in after).lower()
    return "owner_or_date_said" if any(r.search(txt) for r in OWNER_DATE) else None


def numbers_said(obj: Optional[dict], after: List[Line]) -> Optional[str]:
    if not (obj and obj.get("topic")):
        return None
    said = " ".join(h.text for h in after).lower()
    nums = re.findall(r"\d[\d.,]*", " ".join([obj.get("phrase", "")] + [point_text(x) for x in (obj.get("items") or [])]))
    return "numbers_already_said" if nums and all(n in said for n in nums) else None


def hedge_delays(models: dict, after_s: Optional[dict]) -> dict:
    """Seconds to wait before a second request, per model id (the shortest of its roles)."""
    after = dict({"classify": 2.0, "tip": 3.0}, **(after_s or {}))
    by_model = {}
    for role, mid in models.items():
        if mid and role in after:
            by_model[mid] = min(after[role], by_model.get(mid, after[role]))
    return by_model


def raise_tip_tokens(cfg: dict) -> None:
    mt = cfg.setdefault("max_tokens", {})
    if isinstance(mt, dict) and mt.get("tip", 0) and mt["tip"] < 900:
        mt["tip"] = 900                   # 300 cut the two best tips of the PM sync (long Ukrainian phrase); 900 since the why line (2026-11-05)


def _due(a: dict) -> str:
    return " (" + a["due"] + ")" if a.get("due") else ""


def picture_items(sit: dict, uk: bool) -> List[str]:
    """The call picture as summary lines: decisions, what is on the PM and on them, risks, open asks."""
    L = (lambda u, e: u if uk else e)  # noqa: E731
    items = [L("Рішення: ", "Decision: ") + d for d in sit.get("decisions") or []]
    items += [L("На мені: ", "On me: ") + a.get("what", "") + _due(a) for a in sit.get("actions") or []]
    items += [L("За ними: ", "On them: ") + a.get("who", "") + ": " + a.get("what", "") + _due(a) for a in sit.get("theirs") or []]
    items += [L("Ризик: ", "Risk: ") + r.get("what", "") for r in sit.get("risks") or []]
    # PB-104: an ask from a span with the PM's mic muted in Pacenote was maybe answered aloud: "not heard", not "unanswered"
    items += [(L("Не почуто (мікрофон вимкнено в Pacenote): ", "Not heard (mic muted in Pacenote): ") if a.get("unheard")
               else L("Без відповіді: ", "Unanswered: ")) + a.get("what", "") + (" · " + a["who"] if a.get("who") else "")
              for a in sit.get("asks") or [] if a.get("type") != "update"]
    return items


def missed_speech(speech_items: List[str], done, uk: bool) -> List[str]:
    """Speech points never said, only when some were said (otherwise the speech did not happen at all)."""
    done = set(done or [])
    missed = [x for i, x in enumerate(speech_items) if i not in done]
    if not (speech_items and missed and len(missed) < len(speech_items)):
        return []
    return [("Не сказав зі спічу: " if uk else "Not said from the speech: ") + x for x in missed[:5]]


def passages(snips: List[dict]) -> str:
    return "\n\n".join("[{}{}]\n{}".format(x["src"], ", " + x["date"] if x["date"] else "", x["text"]) for x in snips)


def unique_sources(snips: List[dict]) -> List[str]:
    srcs = []
    for x in snips:
        if x["src"] not in srcs:
            srcs.append(x["src"])
    return srcs


def find_event(text: str, snips: List[dict]) -> str:
    if snips:
        found = passages(snips)
        return ("The PM asked to search the project folder: " + text + ". Below are passages found in the project "
            "files (newest facts win when they disagree). Answer as one tip: gist = the answer in a few words, "
            "phrase = a sentence the PM can say if useful, items = up to 4 facts with numbers, dates and owners, "
            "note = the file names used. Only what the passages, the brief or the call say; when the answer is "
            "not there, say so in the gist and name the closest thing found.\n\nPASSAGES FROM THE PROJECT FOLDER:\n" + found)
    return ("The PM asked to search the project folder: " + text + ". The search found nothing in the project "
            "files. Answer from the brief, the fact book, the current state and the call if they cover it; "
            "otherwise gist = 'Nothing found in the project folder'.")


def find_item(obj: dict, srcs: List[str], text: str, src: str, done: float, uk: bool = False) -> dict:
    note = obj.get("note") or ""
    if srcs and not note:
        note = ("Джерела: " if uk else "Sources: ") + ", ".join(srcs[:4])     # PB-106 r3: in the tips language
    item = {"schema_version": 1, "engine": "app", "t": s_to_hms(done), "src": src, "kind": "answer",
            "level": obj.get("level", "info"), "gist": "🔎 " + str(obj.get("gist", "")).lstrip("🔎 "),
            "phrase": obj.get("phrase", ""), "items": obj.get("items", []), "note": note, "at": s_to_hms(done),
            "q": "find: " + text, "sources": srcs[:6]}
    return {k: v for k, v in item.items() if v not in ("", [], None)}


def ask_span(line: Line, a: dict, now: float, perf: Optional[dict] = None) -> dict:
    """perf (PB-174): the call picture's stage times (sit_start, sit_asks_at, sit_early), so a replay splits an ask's
    lag into the wait for the picture, the picture's own model call and the tip (latency_audit asks)."""
    return {"line_id": line.line_id, "src": line.t, "speaker": line.speaker, "seg_end": line.seg_end,
            "written": line.written, "available_at": now, "route": "situation", **(perf or {}),
            "event": "Open {} to the PM from {}: {}. Give the PM the answer or the next step: gist = what is asked, "
                     "phrase = a ready sentence, items = 1-2 facts from the brief, fact book or call. Skip if the PM "
                     "already answered.".format(a.get("type", "question"), a.get("who", "someone"), a.get("what", "")),
            "force_level": "red"}


def merge_hits(results) -> List[dict]:
    """Index hits of several queries, one per (path, preview start), best score first."""
    seen, hits = set(), []
    for res in results:
        for h in res:
            key = (h.get("path"), (h.get("preview") or "")[:60])
            if key not in seen:
                seen.add(key)
                hits.append(h)
    hits.sort(key=lambda h: -(h.get("score") or 0))
    return hits


def fit_snippets(hits: List[dict], budget_chars: int, hit_text) -> List[dict]:
    """Up to 10 passages that fit the character budget, in hit order."""
    out, used = [], 0
    for h in hits:
        body = hit_text(h)
        if not body or used + len(body) > budget_chars:
            continue
        used += len(body)
        out.append({"src": h.get("rel") or Path(h.get("path") or "").name, "date": h.get("date") or "", "text": body})
        if len(out) >= 10:
            break
    return out


def pacing_tip(obj: dict, trigger: str) -> bool:
    """A non-red tip about time or pacing (in a presentation the recorder owns the time line)."""
    if obj.get("level") == "red":
        return False
    text = " ".join([obj.get("gist", ""), obj.get("topic", ""), obj.get("phrase", "")])
    return trigger == "timer_checkpoint" or obj.get("trigger") == "timer_checkpoint" or bool(PACING.search(text))


_STOP = {"what", "when", "which", "where", "will", "would", "could", "should", "with", "have", "this", "that", "your",
         "they", "them", "there", "about", "from", "does", "коли", "який", "яка", "яке", "які", "хто", "скільки", "буде",
         "можна", "чи", "щодо", "також", "якщо", "вони", "ваша", "ваш", "наша", "наш", "цього", "цей", "ця", "що"}


def brief_covers(question: str, brief: str, share: float = 0.6) -> bool:
    """The brief already speaks about the question: most of its content words (by a 5-letter stem, so Ukrainian
    endings match) are in the brief and the fact book. A background search starts only when it does not."""
    words = [w.lower() for w in re.findall(r"[^\W_]{4,}", question or "", re.U)]
    stems = {w[:5] for w in words if w not in _STOP}
    if not stems:
        return True
    # PB-112: the method's questions on the checklist (Sales on, a sheet without an agenda block) are questions, not
    # answers: their lines do not count (Sales off has none)
    text = "\n".join(ln for ln in (brief or "").splitlines() if "<!-- agenda:q-method-" not in ln).lower()
    if not text.strip() or text.strip().startswith("(no brief)") and len(text.strip()) < 20:
        return False
    hit = sum(1 for st in stems if st in text)
    return hit / len(stems) >= share


# PB-430: the app's shared sentence for no AI signed in (i18n ai.none, en and uk; a test keeps them equal)
NO_AI_SENTENCE = {
    "en": "No AI is connected: sign in to one or add a key in Settings > AI.",
    "uk": "Жодного AI не підключено: увійдіть в акаунт або додайте ключ у Налаштування > AI.",
}


def deep_item(res: dict, uk: bool) -> dict:
    """The card fields of a deep folder lookup result (or of its failure)."""
    if res.get("error") and prepfail.no_ai(str(res["error"])):
        # PB-430: no AI is signed in: the shared sentence (the window adds Open Settings > AI), never the raw text,
        # which stays in the call's llm log row
        return {"gist": NO_AI_SENTENCE["uk" if uk else "en"], "level": "info", "no_ai": True}
    if res.get("error"):
        return {"gist": ("🔎 Пошук у папці не вдався: " if uk else "🔎 The folder search failed: ") + str(res["error"])[:90],
                "level": "info"}
    note = ("Джерела: " if uk else "Sources: ") + ", ".join(res["sources"]) if res.get("sources") else ""
    return {"gist": "🔎 " + str(res.get("gist", "")).lstrip("🔎 "), "phrase": res.get("phrase", ""),
            "items": [str(x) for x in (res.get("items") or [])][:4], "level": "info", "note": note}


def numbers_seen(text: str, corpus: str) -> bool:
    """Every number of two or more characters in the text also appears in the (lower-case) corpus."""
    for n in re.findall(r"\d[\d.,]*\d|\d", text or ""):
        n = n.rstrip(".,")
        if n and len(n) > 1 and n not in corpus:
            return False
    return True


def check_numbers(obj: dict, corpus: str) -> dict:
    items = [i for i in (obj.get("items") or []) if numbers_seen(point_text(i) + " " + (i.get("full", "") if isinstance(i, dict) else ""), corpus)]
    dropped = len(obj.get("items") or []) - len(items)
    obj["items"] = items
    if dropped:
        obj["_dropped_items"] = dropped
    if obj.get("phrase") and not numbers_seen(obj["phrase"], corpus):
        obj["_unseen_number_in_phrase"] = True
    return obj


def situation_due(since: Optional[float], interval: float, strong: bool) -> bool:
    """Time for a new call picture: the first one, every interval, or 3 s after a strong line."""
    return since is None or since >= interval or (strong and since >= 3)


def commitment_card(c: dict, t: str, uk: bool) -> dict:
    mine = (c.get("owner") or "me") == "me"
    who = ("На мені" if mine else "На них") if uk else ("On me" if mine else "On them")
    return {"schema_version": 1, "engine": "app", "kind": "commitment_done", "level": "info", "t": t, "at": t,
            "src": t, "id": c["id"], "text": c.get("text", ""), "owner": c.get("owner") or "me",
            "gist": who + " · " + ("Зроблено? " if uk else "Done? ") + c.get("text", "")}


def speech_out(item: dict, now: float, default_gist: str, note: str) -> dict:
    """The speech card as the window shows it."""
    out = {"schema_version": 1, "engine": "app", "uid": "speech", "t": s_to_hms(now), "src": s_to_hms(now), "kind": "speech",
           "level": "info", "gist": item.get("gist") or default_gist, "phrase": item.get("phrase", ""),
           "items": [p for p in (speech_point(x) for x in (item.get("items") or [])) if point_text(p)][:14], "note": note, "at": s_to_hms(now)}
    return {k: v for k, v in out.items() if v not in ("", [], None)}


def add_queries(qs: List[str], obj: Optional[dict]) -> None:
    """New, non-empty queries from the model, case-insensitively unique."""
    for q in (obj or {}).get("queries") or []:
        if isinstance(q, str) and q.strip() and q.strip().lower() not in [x.lower() for x in qs]:
            qs.append(q.strip())


def pm_share(lines: List[Line]) -> float:
    me = sum(len(h.text) for h in lines if h.speaker == "me")
    return me / (sum(len(h.text) for h in lines) or 1)


def pm_leads(share: float, was: bool, presentation: bool) -> bool:
    """Hysteresis: in at 65% (55% in a presentation), out below 55%."""
    if was:
        return share >= 0.55
    return share > (0.55 if presentation else 0.65)


def with_deep_note(note: Optional[str], uk: bool, fast: bool = False) -> str:
    if fast:     # 0.9.6: the call agent answers in seconds (Orbit: 3-11 s)
        return (note + " · " if note else "") + ("шукаю в папках проєкту, кілька секунд" if uk else "searching the project folders, a few seconds")
    return (note + " · " if note else "") + ("шукаю глибше в папці проєкту, ~1 хв" if uk else "searching the project folder, about 1 min")


def repeats_speech(obj: dict, speech_phrase: str) -> bool:
    return bool(speech_phrase and obj.get("phrase") and jaccard(obj["phrase"], speech_phrase) >= 0.45)


def line_span(line: Line, sig, now: float) -> dict:
    """The timing record of one transcript line, filled in as it goes through the engine."""
    return {"line_id": line.line_id, "src": line.t, "speaker": line.speaker, "seg_end": line.seg_end,
            "written": line.written, "available_at": now, "signals": sig.tags,
            "to_pm": bool(sig.name_vocative or (sig.question and sig.second_person))}


def strong_line(line: Line, sig) -> bool:
    """The other side names the PM or says something that changes the picture of the call."""
    return line.speaker == "them" and bool(sig.name_vocative or sig.name_mention or SITUATION_STRONG.search(line.text))


def spans_enough(lines: List[Line], seconds: float = 100) -> bool:
    return bool(lines) and lines[-1].t_s - lines[0].t_s >= seconds


def asks_the_pm(sig) -> bool:
    """A question to the PM by name or "you", not about a third person."""
    return bool((sig.name_vocative or (sig.question and sig.second_person)) and not sig.third_person)


def route_when_off(sig) -> Optional[str]:
    """The trigger is switched off for this meeting: a question or a name still goes to classify,
    except for the PM's own commitments and new requirements."""
    if (sig.question or sig.name_mention) and sig.trigger_hint not in ("pm_commitment", "new_requirement"):
        return "classify"
    return None


@dataclass
class TipRun:
    """One tip request on its way from the model to the window."""
    line: Line
    trigger: str
    span: dict
    gate: Optional[dict]
    uid: str
    shown: Optional[bool] = False     # early gist: False not yet, True on screen, None decided against
    kept: bool = False                # the early gist was on screen when the full tip arrived
    obj: Optional[dict] = None
    done: float = 0.0
    side: Optional[str] = None        # PB-105: the trigger line's side (SpeakerNames.side), read once per tip


class Engine:
    def __init__(self, *, cfg: dict, rules, provider, prompt, out_dir: Path, stem: str,
                 clock: Callable[[], float], budget=None):
        self.cfg = cfg
        self.context_revision = 0
        self.correction_path = call_layout.sidecar(out_dir / stem, ".context-correction.txt")
        self._agenda_backup = None
        try:
            self.context_correction = self.correction_path.read_text(encoding="utf-8")[:CORRECTION_MAX]
        except OSError:
            self.context_correction = ""
        self.rules = rules
        self.provider = provider
        self.prompt = prompt
        self.clock = clock
        self.budget = budget
        self.detector = Detector(rules, cfg.get("name_aliases", []))
        self.models = cfg["models"]                      # {"classify": id, "tip": id}
        self._setup_hedging(provider, cfg)
        self.ttl = cfg.get("cache_ttl", "1h")
        self.direct_enabled = cfg.get("direct_route", True)
        self.classify_enabled = bool(self.models.get("classify"))
        self.periodic_s = cfg.get("periodic_classify_s", 20)
        d = rules.diet
        self.tip_frequency = str(cfg.get("tip_frequency") or "normal").lower()      # PB-121 (SX12): Settings > AI > Tips
        # the level scales every gap of the automatic cards: the orange rate, co-driver reflection and topic cards
        self.freq_k = float((d.get("tip_frequency") or {}).get(self.tip_frequency, 1.0))
        self.rate_s = cfg.get("active_rate_seconds", d["active_rate_seconds"]) * self.freq_k
        self.pm_window = d["pm_speaking_window_s"]
        self.topic_sim = d["topic_similarity_min"]
        self.stale_s = d["stale_after_s"]
        self.moved_on = dict({"enabled": False,"late_after_s": self.stale_s, "lines_min": 2, "follow_up": MOVED_ON_FOLLOW_UP,
                              "follow_up_open": MOVED_ON_FOLLOW_UP_OPEN, "shift": MOVED_ON_SHIFT},
                             **(d.get("moved_on") or {}))
        # PB-139: the meaning check of the moved-on rule (local embeddings); None = meaning.enabled false, words alone
        meaning = dict(topic_meaning.DEFAULTS, **(self.moved_on.get("meaning") or {}))
        self.topic_meaning = topic_meaning.MeaningCheck(meaning) if meaning.get("enabled") else None
        self.history: List[Line] = []
        # Result application nests local state helpers; model requests stay outside this lock.
        self.lock = threading.RLock()
        self._fidx_lock = threading.Lock()        # 0.10.0 (Meeting Sheet, hardening): the folder index
        self.pool = ThreadPoolExecutor(max_workers=cfg.get("max_parallel_calls", 4))
        self.futures = []
        self.tips: List[dict] = []
        self._hold_open: set = set()              # PB-176: uids of HELP NOW holding lines no answer has replaced yet
        # ask threads (spec 07.12): typed questions as threads, their own file and their own pool (not the 2 slots
        # and the 12 per call of the automatic searches); only the spend limit stops them
        self.threads: Dict[str, dict] = {}
        self.thread_futures: list = []
        self._thread_pool: Optional[ThreadPoolExecutor] = None
        self.out_threads = JsonlWriter(threads_path(cfg, out_dir, stem))
        self.last_nonred_emit: Optional[float] = None
        self.last_classify_at: Optional[float] = None
        self.classify_busy = False
        self.classify_pending: Optional[Line] = None
        self.tipped_lines = set()
        self.out_tips = PhraseLangWriter(Path(cfg["tips_out"]) if cfg.get("tips_out") else
                                         call_layout.sidecar(out_dir / stem, ".app.tips.jsonl"),
                                         lambda o: self._phrase_backstop(o, final=True))
        self.out_llm = JsonlWriter(call_layout.sidecar(out_dir / stem, ".app.llm.jsonl"))
        self.out_timing = JsonlWriter(call_layout.sidecar(out_dir / stem, ".app.timing.jsonl"))
        # PB-250: the call mode (call_mode.py). No call_kind in the config: full, as before; "auto": from the calendar
        self.out_held = JsonlWriter(call_layout.sidecar(out_dir / stem, ".app.held.jsonl"))
        self.mode_asked: List[int] = []
        self.call_kind, self.tips_mode, self.mode_source = "", "full", "default"
        if cfg.get("call_kind"):
            self.call_kind, self.tips_mode, self.mode_source = call_mode.resolve(cfg.get("call_kind"), self._mode_meta())
        self.out_tips.gate = self._mode_gate
        self.tip_validator = jsonschema.Draft202012Validator(rules.model_tip_schema)
        self.cls_validator = jsonschema.Draft202012Validator(rules.classify_schema)
        self.paused = False
        self.tips_set: Optional[bool] = None     # 0.8.5: the Tips switch (None: by the call type, off for Transcript)
        # The first tip call writes the prompt cache; parallel first calls would each pay the write.
        self.tip_cache_warm = threading.Event()
        self.tip_warm_lock = threading.Lock()
        self.red_repeat_s = d.get("red_repeat_window_s", 60)
        # PB-105: one answer per topic (rules/diet.yaml > topic_gate); its state is read and changed under self.lock
        self.topic_gate = topic_gate.TopicGate(dict(topic_gate.as_cfg(d.get("topic_gate")),
                                                    **topic_gate.as_cfg(cfg.get("topic_gate"))))
        # PB-107: the brief's rules for every ready phrase (rules/diet.yaml > brief_guard), parsed once per brief text
        self.brief_cfg = {**brief_guard.DEFAULTS, **brief_guard.as_cfg(d.get("brief_guard")),
                          **brief_guard.as_cfg(cfg.get("brief_guard"))}
        self._bg: Optional[brief_guard.Guard] = None
        self._bg_text: Optional[str] = None
        self._bg_lock = threading.Lock()      # its own: callers may hold self.lock or diet_lock
        self._bg_failed = False               # a check error of this brief text is already logged
        self.goal_card_at = -1e9
        self.brief_guard()                    # parsed at the start (tens of ms on a real brief), never on a tip
        self.diet_lock = threading.Lock()     # diet check + "shown" bookkeeping are one step
        # Names the PM gave to voices in the tips window (<stem>.speakers.json, written by the recorder).
        self.speakers = SpeakerNames(cfg.get("speakers_file"))
        self.clarified_for: Dict[int, int] = {}   # interviewer: PM question line id -> answer words at the last "Уточни"
        # 2026-10-23 PM sync review: a question to anyone on the call may be one the PM is expected to
        # answer or add to; the addressee is ignored (cfg "answer_any", on by default).
        self.answer_any = cfg.get("answer_any", True)
        # 0.10.0 co-driver (owner 2026-11-12, livetips_m0.codriver): prompter cards on new topics, every question
        # of anyone answered or searched with a "heard" card, reflections; cfg "codriver" (on by default)
        self.codriver = bool(self.answer_any and cfg.get("codriver", True))
        self.cd_primer_topics: List[str] = []
        self.cd_primer_at: Optional[float] = None
        self.cd_reflect_at: Optional[float] = None
        self.cd_reflect_topics: List[str] = []
        self.cd_heard: List[tuple] = []          # (question, at) of the heard cards shown
        # 2026-10-26: "Зафіксуй / Можеш додати" by the periodic classify only when proactive is on.
        self.proactive = cfg.get("proactive", False)
        self.situation: dict = {}
        self.sit_busy = False
        self.sit_pending = False
        self.sit_last_at: Optional[float] = None
        self.sit_paced_at: Optional[float] = None    # PB-174: the last round that restarted the interval
        self.sit_pending_paced = False               # PB-174: a line due on the interval waits for the running round
        self.sit_last_line = -1
        self.sit_interval = cfg.get("situation_interval_s", 10)
        self.sit_enabled = cfg.get("situation", True) and bool(self.models.get("classify"))
        self.sit_asks_tipped = set()
        self.sit_heads: Dict[int, tuple] = {}    # PB-174: last new line id -> (revision, streamed head) until it is in
        self.sit_on_text = None                  # PB-174: the running picture round's stream callback
        self.sit_waiting: Optional[bool] = None  # PB-174: a line not yet due waits for tick() (True: a strong one)
        self.mute_spans: List[list] = []         # PB-104: [[start, end or None], ...] HH:MM:SS, the PM's mic muted in Pacenote
        self.speech_items: List[str] = []
        self.speech_item: Optional[dict] = None
        self.ask_log: List[dict] = []
        # Pacenote 0.8 (F5): the agenda as a contract and the commitments register (rules/agenda.yaml,
        # rules/commitments.yaml). The register lives in the call's folder (<project>/live/commitments.jsonl).
        self.agenda_items: List[tuple] = []
        self.agenda_ids = []
        self.agenda_full: List[str] = []       # 2026-11-02: the full text of each item (the strip shortens it)
        self.agenda_obtain = ""                 # the brief's "Decisions to obtain" text (the wrap check)
        self.agenda_done: set = set()
        self.agenda_now = -1
        self.agenda_raised: set = set()      # 0.9.7: stable ids of the items that were "now" at least once this call
        self.agenda_manual: Dict[int, str] = {}
        self.agenda_sent: Optional[list] = None
        # PB-253-B, by stable item id: the points of a list item [(text, ticked)], the covered points ((id, text)),
        # when the model last changed an item's state (the 120 s hold), and the done items waiting for their hold
        self.agenda_point_texts: Dict[str, list] = {}
        self.agenda_covered: set = set()
        self.agenda_changed: Dict[str, float] = {}
        self.agenda_pending: set = set()
        self.register_dir = cfg.get("register_dir") or ""
        # 0.8.7 (rules/sales.yaml): sales mode on top of any call type; None = off, nothing changes
        self.t_started = clock()
        self.time_coach = time_budget.TimeCoach(cfg.get("planned_min"))     # PB-253-C: the real time budget
        self._setup_sales(cfg, rules)
        self.commit_proposed: set = set()
        self.onme_ticked: Dict[str, bool] = {}
        # 0.8.5 (owner): an On me line the PM marked "not mine" or reworded in the window; norm text -> new text ("" = drop)
        self.onme_fixed: Dict[str, str] = {}
        # 0.9.4: tip ratings from the window, "<card>|<t>|<gist>" -> {verdict, reasons, comment, tip}; the last one wins
        self.tip_ratings: Dict[str, dict] = {}
        # 0.8.6 (rules/commitments.yaml > mine): lines the PM made his with "Mine" in the window
        self.onme_mine: List[dict] = []
        self.risks_shown: set = set()
        self.open_commitments = self._load_commitments(cfg, rules)
        # 0.8.8 (rules/decisions.yaml): the project's active decisions from the local snapshot, never from Notion live
        self.active_decisions = load_active_decisions(cfg.get("project_dir") or "")
        self.conflicts_shown: set = set()
        # PB-251 (rules/diet.yaml > contested): prepared facts contradicted on this call, each shown once, then kept out
        self.contested_cfg = contested.cfg(getattr(rules, "diet", None))
        self.contested: List[dict] = []
        self.contested_shown: set = set()
        # PB-149: Settings > AI > Tips > Agreement check (owner 29.11: off by default). Off: no index; nothing of the check
        # runs on the live path. PB-153: the call picture is never asked for a kind or a condition; the after-call notes
        # record the terms (callnotes --agreements), the live path only compares them.
        self.agreement_on = bool(cfg.get("agreement_check", False) and cfg.get("commitments", True) and self.register_dir)
        # the register's items for the agreement check, read once here (never per line); None = off
        self.agreement_index = self._load_agreements(cfg)
        self.agreements_shown: set = set()
        # PB-130 (Continue call): the earlier parts' lines are context only: no tip, card or answer starts from a line at
        # or below this id; the 40 % Sales rule counts the earlier parts' recorded seconds too.
        self.context_until = -1
        self.context_last_t = ""
        self.context_first_t = ""
        self.prior_seconds = 0.0
        if self.context_correction:
            self._apply_correction_to_prompt()      # a restarted engine keeps the PM's correction of this call
        raise_tip_tokens(cfg)

    def _setup_sales(self, cfg, rules):
        self.sales = None
        sc = cfg.get("sales") or {}
        if isinstance(sc, dict) and sc.get("enabled"):
            from .sales import SalesTracker, load_cards, crm_stage
            self.sales = SalesTracker(*self._sales_config(cfg, rules, sc), load_cards(cfg.get("project_dir") or ""),
                                      float(cfg.get("planned_min") or 30) * 60)
            try:        # S1: the CRM snapshot's deal stage sets the focus of the sales tips
                self.sales.set_stage(crm_stage(getattr(getattr(self, "prompt", None), "_brief_path", None)))
            except Exception:  # noqa: BLE001
                pass
            self._sales_plan()

    def _sales_plan(self) -> None:
        """PB-113 (SX6): the call plan from the prep's Meeting Sheet (taken once; tried again at the end when the
        call started before the sheet was there)."""
        try:
            self.sales.set_plan(self._sheet())
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _sales_config(cfg, rules, sc):
        language = "en" if str(cfg.get("ui_lang") or "").startswith("en") else "uk"
        return getattr(rules, "sales", {}) or {}, str(sc.get("method") or ""), language

    def _setup_hedging(self, provider, cfg: dict) -> None:
        """M2 hedging: a second request when the first one is slow (cfg "hedge", on by default)."""
        hg = cfg.get("hedge", {}) if isinstance(cfg.get("hedge"), dict) else {}
        routed = getattr(provider, "name", "") == "routed"
        if routed:   # 0.8.2: the app's monthly API limit stops the key, not Claude Code
            provider.api_blocked = lambda: bool(self.budget and self.budget.state() == "hard")
        if not hg.get("enabled", True) or isinstance(provider, HedgedProvider):
            return
        by_model = hedge_delays(self.models, hg.get("after_s"))
        if routed:   # a second request only on the API: Claude Code is slow to start and spends the plan
            provider.wrap("api", lambda p: HedgedProvider(p, by_model, on_extra=self._extra_usage))
        else:
            self.provider = HedgedProvider(provider, by_model, on_extra=self._extra_usage)

    def _load_commitments(self, cfg: dict, rules) -> List[dict]:
        """Open commitments of this meeting series from the register (rules/commitments.yaml)."""
        if not (cfg.get("commitments", True) and self.register_dir):
            return []
        try:
            m = self.meta()
            return register.open_items(self.register_dir, register.series_key(m.get("project", ""), m.get("title", "")),
                                       int((getattr(rules, "commitments", None) or {}).get("open_limit", 15)))
        except Exception:  # noqa: BLE001  (the register is a helper; tips go on without it)
            return []

    def _load_agreements(self, cfg: dict) -> Optional[agreement.Index]:
        """PB-149 (rules/commitments.yaml > agreement_check): every item of the project's registers (open, proposal and
        done, no cap; live/commitments.jsonl and each call folder's, agreement.project_items), folded once at the call
        start. Only with cfg agreement_check true (the app's setting, off by default) and the register."""
        if not getattr(self, "agreement_on", False):
            return None
        try:
            return agreement.Index(agreement.project_items(self.register_dir))
        except Exception:  # noqa: BLE001  (a helper like the register: tips go on without it)
            return None

    def _agreement_client(self) -> str:
        """The call's client (PB-70 client scope) for the agreement check, read once a call and only when the
        project's register knows a client at all; "" when not sure."""
        if getattr(self, "_agree_client", None) is None:
            try:
                self._agree_client = str((self._client_scope() or {}).get("client") or "").strip().lower()
            except Exception:  # noqa: BLE001
                self._agree_client = ""
        return self._agree_client

    def _reply_lang(self, line: Line) -> str:
        """The language of a phrase to say, as the agreement card takes it: "uk" or "en"."""
        return "uk" if self._say_lang(line) == "uk" else "en"

    # ---------- PB-106: the phrase to say is in the call's output language ----------
    def _explicit_lang(self) -> Optional[str]:
        """The PM's Output language choice for this call: the outlang sidecar, the config, the call's meta."""
        side = None
        if self.cfg.get("call_file"):
            try:
                side = call_language.read_sidecar(self.cfg["call_file"])["output_language"]
            except Exception:  # noqa: BLE001  (an unreadable sidecar is no choice)
                side = None
        for c in (side, self.cfg.get("output_language"), self.meta().get("output_language")):
            if call_language.normalize(c):
                return call_language.normalize(c)
        return None

    def _theirs(self, line: Optional[Line]) -> Optional[str]:
        """The language of a line of the other side (not the PM, not a teammate), else None."""
        if line is None or line.speaker == "me" or self.speakers.side(line) == "team":
            return None
        return call_language.normalize(line.lang)

    def _recent_lang(self) -> Optional[str]:
        """The language most of the last 20 lines were spoken in (a tie: the newest)."""
        recent = [c for c in (call_language.normalize(h.lang) for h in list(getattr(self, "history", [])[-20:])) if c]
        if not recent:
            return None
        last = {c: i for i, c in enumerate(recent)}
        return max(last, key=lambda c: (recent.count(c), last[c]))

    def _say_lang(self, line: Optional[Line] = None) -> str:
        """The language of a phrase said to the other side (two letters): the PM's Output language choice for this
        call, else the language the other side spoke on the trigger line or last (the language of the moment), else
        the language of most of the last 20 lines, else the first language of Start call, else en. Never the tips or
        interface language."""
        langs = list(self.meta().get("langs") or [])
        return (self._explicit_lang() or self._theirs(line) or self._theirs(self._last_theirs()) or self._recent_lang()
                or call_language.normalize(line.lang if line else None)
                or (call_language.normalize(langs[0]) if langs else None) or call_language.DEFAULT)

    def _say_ok(self, phrase: str, line: Optional[Line] = None) -> bool:
        """A phrase fits the one language `_say_lang` names for its line (the PM's choice first); no second language
        is accepted, not even right after a switch (fix round 1: a Ukrainian phrase passed at the switch moment)."""
        return not say_lang.wrong_language(phrase, self._say_lang(line))

    def _line_at(self, src) -> Optional[Line]:
        """The transcript line a card was made for (its "src"), so a card in flight is judged by its own moment."""
        if not src:
            return None
        for h in reversed(list(getattr(self, "history", []))):
            if h.t == src:
                return h
        return None

    def _last_theirs(self) -> Optional[Line]:
        for h in reversed(list(getattr(self, "history", [])[-20:])):
            if self._theirs(h):
                return h
        return None

    def _tips_code(self) -> str:
        """PB-381: the tips language as its code, any language of the list (call_language.NAMES), "uk" when unset.
        Fixed labels still ask _ui_uk() (Ukrainian or else English); what the model writes follows this code."""
        return call_language.normalize(self.cfg.get("tips_lang") or self.meta().get("tips_lang")) or "uk"

    def _tips_name(self) -> str:
        """PB-381: the tips language as a model is told it ("Polish")."""
        return call_language.language_name(self._tips_code())

    def _lang_spec(self) -> str:
        """The language words for a lookup's prompt: the tips language, and the phrase's own when it differs."""
        tips = call_language.language_name(self._tips_code())
        say = call_language.language_name(self._say_lang())
        return tips if say == tips else "{} (the phrase, said aloud to the other side: {})".format(tips, say)

    def _phrase_backstop(self, obj: dict, final: bool = False) -> dict:
        """The last check before a card is written: a phrase in the other script than the call's output language
        is never shown, the card goes on without it. The PM's own speech card and a phrase labelled for a teammate
        ("→ Emily: ...") are left as they are. Logged to the timing file.
        PB-251: first a contested fact is taken out of its items and sentences, whichever path made the card.
        r6: final (the tips file writer, every card passes it) also checks the gist, so no path can forget it. A
        card the PM asked for got its honest gist at the source (_contested_answer: HELP NOW, a typed question, the
        folder search, the wrap checkpoint, an asked search in _answer_held), and an automatic tip, answer or risk
        was dropped by its own gate; a gist that still states a contested fact here is a path that skipped both, and
        its card is not written (None, a timing row with late=True), never a second "no longer holds" card.
        The call at the source (final=False) leaves the gist to those gates."""
        if final and obj.get("kind") in self.CONTESTED_KINDS and self._contested_gist(obj):
            self.out_timing.write({"outcome": "contested_fact", "late": True, "uid": obj.get("uid"),
                                   "kind": obj.get("kind"), "trigger": obj.get("trigger"), "src": obj.get("src"),
                                   "emit_at": self.clock()})
            return None
        self._contested_scrub(obj)
        phrase = obj.get("phrase")
        if obj.get("kind") == "speech" or not isinstance(phrase, str) or phrase.startswith(say_lang.TEAM_MARK):
            return obj
        line = self._line_at(obj.get("src")) or self._last_theirs()
        if self._say_ok(phrase, line):
            return obj
        want = self._say_lang(line)
        obj.pop("phrase", None)        # fix round 2: in place, so the card kept in self.tips loses it too
        self.out_timing.write({"outcome": "phrase_wrong_language", "uid": obj.get("uid"), "src": obj.get("src"),
                               "kind": obj.get("kind"), "want": want, "emit_at": self.clock()})
        return obj

    def _helper_tips(self) -> Optional[str]:
        """The tips language the helper text check uses: uk or en (the window's two); any other: no check."""
        code = call_language.normalize(self.cfg.get("tips_lang") or self.meta().get("tips_lang") or "uk")
        return code if code in ("uk", "en") else None

    @staticmethod
    def _strip_label(obj: dict) -> None:
        """A "→ Name:" label the model wrote goes: only the engine labels a phrase to a teammate."""
        ph = obj.get("phrase")
        if isinstance(ph, str) and ph.startswith(say_lang.TEAM_MARK.strip()):
            obj["phrase"] = re.sub(r"^→\s*(?:[^:\n]{1,40}:\s*)?", "", ph)

    def _helper_lang(self, obj: dict, keep: bool, line: Optional[Line] = None, q: str = "",
                     phrase_ok: Optional[bool] = None, strip: bool = True, items: bool = False) -> Optional[str]:
        """The model's helper text before it is shown (PB-106 acceptance 2): gist, detail and note in the tips
        language, never wholly in the other one, never two in one line. A detail or note that fails goes (the card
        stays). A gist that fails: `keep` False, the caller drops the card; `keep` True (a red card, a question to
        the PM, an answer the PM asked for) the engine writes the gist itself in the tips language: the question
        quoted, else a pointer to what is left below (the phrase only if it passes the phrase check, `phrase_ok`).
        Returns "mixed" or "other" when the gist failed, else None. `strip` False: the label is the engine's own."""
        if strip:
            self._strip_label(obj)
        tips = self._helper_tips()
        if not tips:
            return None
        for k in ("detail", "why", "note"):
            if isinstance(obj.get(k), str) and say_lang.off_line(obj[k], tips):
                obj.pop(k)
        if items and isinstance(obj.get("items"), list):
            # PB-169: on an answer card a bullet wholly in the other language goes (the card stays); a bullet with
            # English terms stays, and other card kinds keep their bullets as before (r1)
            obj["items"] = [i for i in obj["items"] if not say_lang.other_bullet(point_text(i), tips)]
        gist = str(obj.get("gist") or "")
        off = say_lang.off_line(gist, tips)
        if off and keep:
            if phrase_ok is None:
                ph = str(obj.get("phrase") or "").strip()
                phrase_ok = bool(ph) and self._say_ok(ph, line or self._last_theirs())
            obj["gist"] = self._own_gist(gist, line, q, phrase_ok, bool(obj.get("items") or tip_detail(obj)))
        return off

    @staticmethod
    def _as_said(q: str, line: Optional[Line]) -> str:
        """PB-169: a question quoted on a card is what was said: when the model translated it (the line is in another
        script than the quote), the line's own words are quoted instead."""
        if line is None or not (line.text or "").strip() or not call_language.normalize(line.lang):
            return q
        return question_said(line.text) if say_lang.wrong_language(q, line.lang) else q

    _ASKS_QUOTE = re.compile(r"\b(asks|is asking|питає|запитує)(\s*[:,]?\s*)([«“\"])(.+?)([»”\"])", re.I)

    def _requote(self, obj: dict, line: Optional[Line]) -> None:
        """PB-169: the question after "asks" in a gist ("🟠 Mike asks: «...»") is quoted as it was said, and the word
        "asks" is in the tips language. Only that quote: a quoted source title or term stays as the model wrote it."""
        gist = obj.get("gist")
        if not isinstance(gist, str):
            return
        word = {"uk": "питає", "en": "asks"}.get(self._helper_tips() or "")

        def fix(m):
            q = self._as_said(m.group(4), line) if line is not None else m.group(4)
            return (word or m.group(1)) + m.group(2) + m.group(3) + q + m.group(5)
        obj["gist"] = self._ASKS_QUOTE.sub(fix, gist, count=1)

    def _own_gist(self, gist: str, line: Optional[Line], q: str, phrase: bool, facts: bool) -> str:
        """The engine's gist in the tips language for a card whose gist failed the language check: the model's
        leading mark ("🆘 ", "🔎 ") kept, then who asks what (quoted, in the language it was said in) or a pointer
        to what is left below, or that the answer came in the wrong language."""
        uk = self._ui_uk()
        lead = re.match(r"^[^\w«“\"]*", gist).group(0)
        said = re.sub(r"[«»“”\"]", "", (q or (line.text if line else "") or "").strip())[:120]
        if said and line is not None and not q:
            who = self.speakers.who(line) or line.label
            body = ("{} питає: «{}»" if uk else "{} asks: “{}”").format(who, said)
        elif said:
            body = ("Питання: «{}»" if uk else "Question: “{}”").format(said)
        elif phrase:
            body = "Готова фраза нижче" if uk else "Ready phrase below"
        elif facts:
            body = "Факти нижче" if uk else "Facts below"
        else:
            body = ("Відповідь прийшла не тією мовою, спробуй ще раз" if uk
                    else "The answer came in the wrong language, try again")
        return lead + body

    def _tip_lang(self, run: "TipRun") -> Optional[str]:
        """A tip's language before it is shown: a phrase in the wrong language goes (to a teammate of our side who
        spoke the tips language it stays, labelled with the name); then a gist wholly in the other language or mixing
        two stops the tip, or on a red card and a question to the PM is written by the engine instead. A red card
        with nothing left under such a gist (no phrase, facts or detail) is not shown."""
        obj = run.obj
        self._strip_label(obj)
        phrase = obj.get("phrase")
        if isinstance(phrase, str) and phrase.strip():
            want = self._say_lang(run.line)
            if not self._say_ok(phrase, run.line):
                # fix round 2: only a teammate who spoke the tips language on this line gets a phrase in it; a
                # teammate speaking the call's language gets no label (the phrase goes, as for the other side)
                if (run.line.speaker != "me" and self.speakers.side(run.line) == "team"
                        and call_language.normalize(run.line.lang) == self._tips_code()
                        and not say_lang.wrong_language(phrase, self._tips_code())):
                    who = self.speakers.who(run.line) or run.line.label
                    obj["phrase"] = "{}{}: {}".format(say_lang.TEAM_MARK, who, phrase)
                else:
                    obj.pop("phrase", None)
                    run.span["phrase_lang"] = {"dropped": True, "want": want}
        question = run.trigger == "direct_question"
        answer = run.trigger == "question_any" or obj.get("trigger") == "question_any"
        if answer:
            self._requote(obj, run.line)
        keep = obj.get("level") == "red" or question
        off = self._helper_lang(obj, keep, run.line if question else None,
                                phrase_ok=bool(str(obj.get("phrase") or "").strip()), strip=False,
                                items=answer or question)
        if off:
            run.span["gist_lang"] = off + ("_rewritten" if keep else "")
            if keep and not question and not (obj.get("phrase") or obj.get("items") or tip_detail(obj)):
                return "gist_language"
            return None if keep else "gist_language"
        return None

    def _agreement_card(self, line: Line, now: float) -> None:
        """PB-149: the other side holds us to an agreement or a date and the register says otherwise (a condition, a
        target, another day): one quiet card, at most once per register item a call. No model call: the index of the
        call start and set arithmetic. Keeps the brief's rules (guard_phrase) and the tip frequency (the diet)."""
        idx = self.agreement_index
        if not idx or line.speaker == "me" or meeting_role(self.meta()) or not agreement.asserts(line.text):
            return
        if self.speakers.side(line) == "team":
            return
        try:
            hit = idx.check(line.text, self._agreement_client() if idx.clients else "")
        except Exception:  # noqa: BLE001  (no card, the line goes on)
            return
        if not hit:
            return
        key = str(hit["item"].get("id") or str(hit["item"].get("text") or "")[:80])   # = the card's commitment or topic
        with self.lock:
            if key in self.agreements_shown:
                return
        stamp = str(line.t).replace(":", "")
        obj = agreement.card(hit, t=s_to_hms(now), src=line.t, who=self.speakers.who(line),
                             ui_lang="uk" if self._ui_uk() else "en", call_lang=self._reply_lang(line),
                             uid="agree" + stamp)
        rec = {"line_id": line.line_id, "src": line.t, "reason": hit["reason"], "emit_at": now}
        reply = obj.get("phrase")
        if self.guard_phrase(obj, drop=True):
            self.out_timing.write(dict(rec, outcome="agreement_brief_rule"))
            return
        if obj.get("phrase") != reply:          # the reply is one thought: a cut part leaves none of it, the facts stay
            obj.pop("phrase", None)
        with self.diet_lock:
            why = self._diet(obj, now)
            if why:
                self.out_timing.write(dict(rec, outcome="agreement_held", diet=why))
                return
            with self.lock:
                self.agreements_shown.add(key)
                self.last_nonred_emit = now
                self.tips.append(dict(obj, _at=now))
        self.out_tips.write(obj)
        usage.log("tip_shown", {"kind": "agreement_mismatch"})
        self.out_timing.write(dict(rec, outcome="agreement_card"))

    # ---------- input ----------
    def add_context(self, lines: List[Line]) -> None:
        """PB-130: the earlier parts of a continued call enter the history as context only (no detector, situation, wrap
        or tip route). The first call picture then sends only the new part as NEW LINES."""
        if not lines:
            return
        with self.lock:
            self.history.extend(lines)
            self.context_until = max(h.line_id for h in lines)
            self.sit_last_line = max(self.sit_last_line, self.context_until)
            self.context_last_t = lines[-1].t            # PB-130: in call order, so a call past midnight keeps its span
            self.context_first_t = self.context_first_t or lines[0].t

    def _in_context_time(self, t) -> bool:
        """PB-130: a HH:MM:SS time inside the earlier parts' span (first to last context line). A span that crosses
        midnight wraps; a part 2 time after midnight is past a span that does not."""
        a, b, t = self.context_first_t, self.context_last_t, str(t or "")
        if not (a and b and t):
            return False
        return a <= t <= b if a <= b else (t >= a or t <= b)

    def seed_from_tips(self, path) -> None:
        """PB-130: what the earlier parts already showed (one read of the call's tips file): the risk, decision and
        "Done?" cards, the agreement cards (PB-149), the topic cards, the Sales tips fired and the deal, and the last call picture, so part 2 never
        shows them again and starts from part 1's picture."""
        try:
            raw = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except (OSError, TypeError):
            return
        recs = []
        for ln in raw:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                recs.append(r)
        sit = deal = None
        with self.lock:
            for r in recs:
                kind = r.get("kind")
                if kind == "risk":
                    g = re.sub(r"^(?:Risk|Ризик):\s*", "", str(r.get("gist") or ""))
                    self.risks_shown.add(g[:60].lower())
                elif kind == "agreement_mismatch" and (r.get("commitment") or r.get("topic")):
                    self.agreements_shown.add(str(r.get("commitment") or r.get("topic")))     # PB-149: once a call
                elif kind == "commitment_done" and r.get("id"):
                    self.commit_proposed.add(str(r["id"]))
                elif kind == "decision_conflict":
                    m = re.match(r"^\S+\s+(?:decided|вирішили):\s*(.*?)(?:\s+\([^()]*\))?$", str(r.get("gist") or ""))
                    if m:
                        self.conflicts_shown.add(m.group(1)[:60].lower())
                elif kind == "tip" and r.get("trigger") == "contested_fact" and isinstance(r.get("contested"), dict):
                    self._contested_add(r["contested"])         # PB-251: contested for the rest of the call
                elif kind == "tip" and r.get("trigger") == "topic_primer" and r.get("topic"):
                    self.cd_primer_topics.append(str(r["topic"]))
                elif kind == "tip" and r.get("uid") == time_budget.CARD_UID:
                    self.time_coach.card_done = True            # PB-253-C: the owner and date card is once a call
                elif kind == "situation":
                    sit = r
                elif kind == "deal":
                    deal = r
                if kind == "tip" and r.get("sales") and r.get("uid") and getattr(self, "sales", None) is not None:
                    self.sales.fired.add(str(r["uid"]))
            if sit is not None:
                self.situation = {k: v for k, v in sit.items() if k not in ("schema_version", "engine", "kind", "t", "at",
                                                                            "minutes_left", "budget_min", "budget_from")}
                for a in self.situation.get("asks") or []:
                    if isinstance(a, dict):
                        self.sit_asks_tipped.add((a.get("t"), (a.get("what") or "")[:40]))
            if deal is not None and getattr(self, "sales", None) is not None:
                self.sales.restore(deal)
            if getattr(self, "sales", None) is not None and hasattr(self.sales, "seed_qualify"):
                self.sales.seed_qualify(self._last_qualify_s(recs))

    def _last_qualify_s(self, recs: list) -> Optional[float]:
        """PB-130 with PB-114: when the earlier parts' last qualify reminder came, in seconds into the call: their
        recorded time minus how long before the last record of the tips file it was (None: no reminder came)."""
        def sec(r):
            m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})$", str(r.get("t") or ""))
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None
        times = [s for s in (sec(r) for r in recs) if s is not None]
        q = [s for s in (sec(r) for r in recs if r.get("kind") == "tip" and r.get("sales") == "qualify") if s is not None]
        if not q or not times:
            return None
        return max(0.0, float(getattr(self, "prior_seconds", 0.0) or 0.0) - max(0, max(times) - q[-1]))

    def on_line(self, line: Line) -> None:
        now = self.clock()
        with self.lock:
            self.history.append(line)
        if hasattr(self.prompt, "say_lang"):      # PB-106: the tip prompt names the phrase language of this moment
            self.prompt.say_lang = call_language.language_name(self._say_lang(line))
        if line.speaker == "me" or self.speakers.side(line) == "team":
            with self.lock:                   # PB-105: the PM or a teammate answered aloud: no follow-up cards
                self.topic_gate.cover(line.text, now, teammate=line.speaker != "me")
        self._every_fifth_line(line)
        self._hear_time(line, now)            # PB-253-C: "we have 20 minutes", "I have some time", goodbyes
        sig = self.detector.detect(line)
        span = line_span(line, sig, now)
        self._mode_hear(line, sig)            # PB-250: when the PM was addressed or given the turn
        if self.paused or self._budget_stops() or self.tips_off():
            return
        if self._wrap_due(line):
            with self.lock:
                self.last_wrap_at = now
            self.on_request("wrap")
        self._time_card(now)
        self._closing_card(now)               # PB-252: promises and what is not covered, at T-5 or on a goodbye
        self._maybe_situation(line, sig, now)
        # rules/diet.yaml > stale_after_s: an old line still counts for the agenda, the situation and the brief
        # reload above; it only never starts an automatic tip (no model call for speech nobody waits on now)
        if self._expired(line):
            self.out_timing.write({"line_id": line.line_id, "src": line.t, "outcome": "historical_line"})
            return
        why = call_mode.shows(self.tips_mode, {"kind": "tip", "uid": "line", "src": line.t}, self.mode_asked)
        if why:                               # PB-250: no tip request for a card the mode would hold
            self.out_timing.write({"line_id": line.line_id, "src": line.t, "outcome": why})
            return
        self._goal_card(line, now)
        self._agreement_card(line, now)
        if self._meeting_route(line, sig, span, now):
            return
        if meeting_role(self.meta()) == "observer":
            return                            # observer: only the question tips above, nothing after the answer
        self._dispatch_line(line, sig, span, now)

    def _dispatch_line(self, line, sig, span, now):
        route = self._route(line, sig, span)
        if route == "direct":
            span["route"] = "direct"
            self._submit_tip(line, sig.trigger_hint, span)
        elif route == "classify":
            self._classify_route(line, sig, span)
        elif self._periodic_due(line, now):
            span["route"] = "periodic"
            self._submit_classify(line, span)

    def _every_fifth_line(self, line: Line) -> None:
        if line.line_id % 5:
            return
        if hasattr(self.prompt, "refresh_facts") and self.prompt.refresh_facts():
            self.out_timing.write({"line_id": line.line_id, "src": line.t, "outcome": "facts_reloaded"})
        self.reload_prep()

    def _meeting_route(self, line: Line, sig, span: dict, now: float) -> bool:
        mh = self.meeting_hint(line, sig, now)
        if not mh:
            return False
        span["route"] = "direct"
        span["meeting"] = mh["kind"]
        span["event"] = mh["event"]
        if mh.get("level"):
            span["force_level"] = mh["level"]
        if mh.get("exempt"):
            span["rate_exempt"] = True
        self._submit_tip(line, mh["trigger"], span)
        return True

    def _route(self, line: Line, sig, span: dict) -> Optional[str]:
        route = sig.route if self.direct_enabled else ("classify" if sig.route else None)
        if not route and self.answer_any and line.speaker == "them" and sig.question:
            route = "classify"                # a question to anyone: the PM may answer or add (2026-10-23)
        # Meeting concept (2026-10-23): triggers the skill switches off for this call type / audience.
        if route and sig.trigger_hint in disabled_triggers(getattr(self.prompt, "meta", None)):
            span["off"] = sig.trigger_hint
            route = route_when_off(sig)
        return route

    def _classify_route(self, line: Line, sig, span: dict) -> None:
        if not self.classify_enabled:
            span["route"] = "tip_only"
            self._submit_tip(line, sig.trigger_hint, span)
            return
        if not (self.cfg.get("parallel_tip", True) and asks_the_pm(sig)):
            span["route"] = "classify"
            self._submit_classify(line, span)
            return
        # 2026-10-26 replay: a question to anyone ran Sonnet in parallel 30 times per call for 3 tips;
        # now only a question to the PM (by name or "you") runs in parallel, others wait for classify.
        # 2026-10-23: a likely trigger runs classify and the tip at once; classify only vetoes the
        # tip before it is shown (saves the 1.3 s classify step on about 20% of tips).
        span["route"] = "parallel"
        span["gate"] = {"event": threading.Event(), "need_tip": None, "obj": None}
        tip_span = dict(span)
        self._submit_classify(line, span)
        self._submit_tip(line, sig.trigger_hint, tip_span)

    def _periodic_due(self, line: Line, now: float) -> bool:
        return bool(self.proactive and line.speaker == "them" and self.classify_enabled and (
            self.last_classify_at is None or now - self.last_classify_at >= self.periodic_s))

    # ---------- model roles ----------
    def _windows(self, line: Line):
        """The earlier lines (up to `context_earlier_s` back, cut at `context_bucket_s` steps) and the live tail."""
        with self.lock:
            hist = [h for h in self.history if h.line_id <= line.line_id]
        return context_windows(hist, line.t_s, self.cfg.get("context_earlier_s", 240), self.cfg.get("context_bucket_s", 120))

    def _earlier(self, line: Line) -> List[str]:
        earlier, _ = self._windows(line)
        return ["[{}] {}: {}".format(h.t, self.speakers.who(h), h.text[:300]) for h in earlier][-80:]

    def _tail(self, line: Line) -> List[str]:
        _, tail = self._windows(line)
        return ["[{}] {}: {}".format(h.t, self.speakers.who(h), h.text) for h in tail][-60:]

    def _state(self, sit_head: Optional[dict] = None) -> dict:
        """tips_given carries the numbers already shown (review 2026-10-23: "63 h" was shown three times
        because the state held only gists). sit_head (PB-174): the streamed picture of an early ask tip."""
        with self.lock:
            recent = [t for t in self.tips if not t.get("partial")][-10:]
        given = []
        for t in recent:
            nums = sorted(set(re.findall(r"\d[\d.,:%]*", " ".join([t.get("phrase", "")] + [point_text(x) for x in (t.get("items") or [])]))))
            given.append(t["gist"] + ((" [" + ", ".join(nums[:6]) + "]") if nums else ""))
        st = {"tips_given": given, "now": s_to_hms(self.clock())}
        rated = [r for r in getattr(self, "tip_ratings", {}).values() if r["verdict"] != "used"][-8:]
        if rated:                    # 0.9.4 (rules/learning.yaml > tip_rating): the PM's ratings in this call
            st["pm_ratings"] = [{k: v for k, v in r.items() if v} for r in rated]
        rows = contested.state_rows(list(getattr(self, "contested", None) or []))
        if rows:                     # PB-251: prepared facts contradicted on this call (prompt.py: STATE_RULE)
            st["contested"] = rows
        sit = sit_head or self.situation
        if sit:
            st["situation"] = {"topic": sit.get("topic", ""), "owner": sit.get("owner", ""), "mine": sit.get("mine"),
                               "open_asks_to_pm": [a.get("what", "") for a in sit.get("asks") or [] if not a.get("unheard")][:4]}   # PB-104
        return st

    # ---------- freshness checks (code, not prompt) ----------
    def _after(self, line: Line) -> List[Line]:
        with self.lock:
            return [h for h in self.history if h.line_id > line.line_id]

    def _age(self, line: Line) -> float:
        """Age of the source audio, allowing calls to cross midnight."""
        # the end of speech; without a timing record the time the line arrived (a 28 s segment is not old when it lands)
        end = line.seg_end if line.seg_end is not None else (line.written if line.written is not None else line.t_s)
        age = self.clock() - end
        return age + 86400 if age < -43200 else age

    def _expired(self, line: Line, limit: Optional[float] = None) -> bool:
        return self._age(line) > (self.stale_s if limit is None else limit)

    def _moved_on(self, run: "TipRun", obj: dict) -> Optional[str]:
        """PB-119 (SX10, rules/diet.yaml > moved_on): a late automatic tip whose topic the talk has left. Late = its
        trigger line ended more than late_after_s ago, never less than stale_after_s (review r2: a 15 s tip is on time,
        as the late flag of the card says), so only the tips shown late today are judged: a red one (up to
        RED_LATE_FACTOR x stale_after_s) and a co-driver card. Left = at least lines_min real lines (no "yeah", "mm")
        of the other side came after it, one of them opens a new subject in so many words (a shift phrase: "Let us talk
        about...", "Перейдемо до..."; review r4: word overlap alone dropped "What does a seat cost?" after "pricing"),
        one of them is a new question (not a follow-up: "And does it handle...", "those"), and no real line after it,
        the PM's too, touches the tip's topic or its trigger line (_on_topic: word forms of one Ukrainian word match).
        Only the other side's lines are counted toward lines_min, the shift and the new question. A warning, a
        meeting-role tip and a tip from the PM's own line (_topic_free) are never dropped here.
        Review r5: off by default (rules/diet.yaml > moved_on > enabled). Word overlap cannot see the same subject in
        other words ("Let us talk about money" after a pricing tip), so the rule stays opt-in; a negated shift phrase
        ("We are not moving on yet") never counts.
        PB-139: before a drop the meaning check (_moved_on_meaning) can still keep the tip; it never drops one."""
        mo = self.moved_on
        if not mo.get("enabled", False) or self._topic_free(run, obj):
            return None
        if self._age(run.line) <= max(float(mo.get("late_after_s", self.stale_s)), float(self.stale_s)):
            return None
        real = [h for h in self._after(run.line) if not is_backchannel(h.text)]
        after = [h for h in real if h.speaker != "me" and self.speakers.side(h) != "team"]
        if len(after) < int(mo.get("lines_min", 2)):
            return None
        follow = {w.lower() for w in mo.get("follow_up") or ()}
        opens = {w.lower() for w in mo.get("follow_up_open") or ()}

        def new_question(text: str) -> bool:
            words = re.findall(r"[\w'ʼ’]+", text.lower())
            return (topic_gate.is_question(text) and not follow & set(words)
                    and not (words and words[0] in opens))
        shifts = [str(p).lower().replace("’", "'").replace("ʼ", "'") for p in mo.get("shift") or ()]

        def opens_new_subject(text: str) -> bool:
            words = re.findall(r"[\w']+", text.lower().replace("’", "'").replace("ʼ", "'"))
            for p in shifts:
                pw = re.findall(r"[\w']+", p)
                for i in range(len(words) - len(pw) + 1) if pw else ():
                    if words[i:i + len(pw)] == pw and not (i and words[i - 1] in MOVED_ON_NEGATION):
                        return True
            return False
        if not any(opens_new_subject(h.text) for h in after):
            return None                   # nobody said the subject changed: unknown keeps the tip (as main)
        if not any(new_question(h.text) for h in after):
            return None                   # no new question of the other side: a statement or a follow-up
        key = topic_gate.stems(obj.get("topic") or obj.get("gist") or "", 99) | topic_gate.stems(run.line.text, 99)
        if not key:
            return None
        # any real line still on the topic keeps the tip, the PM's too: only the counting above is the other side's
        if _on_topic(key, topic_gate.stems(" ".join(h.text for h in real), 99)):
            return None
        return self._moved_on_meaning(run, obj, real)

    def _moved_on_meaning(self, run: "TipRun", obj: dict, real: List[Line]) -> Optional[str]:
        """PB-139: the words say the talk moved on; ask the local embedding model (topic_meaning.py) whether a real
        line after the trigger, the PM's too, is still on the tip's subject in other words ("Let us talk about money"
        after a pricing tip). It only keeps tips: same subject, or no answer in timeout_s, keeps the tip. The verdict
        is cached on the run per number of lines and tip text (the early gist and the full tip ask twice) and written to its
        timing row (moved_on_meaning: verdict, sim, ms) so replays can count the checks and their time."""
        chk = self.topic_meaning
        if chk is None:
            return "topic_moved_on"
        key = " ".join(str(x) for x in (obj.get("topic"), obj.get("gist"), run.line.text) if x)
        # the streamed gist often has no topic yet: its verdict is reused only for the same tip text and lines
        key_id = zlib.crc32(key.encode("utf-8"))
        got = run.span.get("moved_on_meaning")
        if not isinstance(got, dict) or got.get("lines") != len(real) or got.get("key") != key_id:
            got = dict(chk.same_subject(key, [h.text for h in real]), lines=len(real), key=key_id)
            run.span["moved_on_meaning"] = got
        return "topic_moved_on" if got.get("verdict") == "moved" else None

    def stale(self, line: Line, trigger: str, obj: Optional[dict] = None) -> Optional[str]:
        """Review 2026-10-23: in 38 of 52 late tips the trigger was already resolved when the tip came.
        A question to the PM or the PM's turn is closed once the PM has spoken after it (two or more
        of the PM's lines, or one long one), or once two other lines moved the talk on without it.
        "Fix owner/date" is closed when an owner or a date was named after the trigger."""
        if self._expired(line):
            return "expired"
        after = self._after(line)
        if not after:
            return None
        return turn_resolved(trigger, after) or owner_or_date_said(trigger, after) or numbers_said(obj, after)

    def validate_facts(self, obj: dict, line: Line) -> dict:
        """Numbers in items must exist in the brief, the fact book, the cards or the transcript so far
        (review 2026-10-23: 17 invented facts in 72 weak app tips). Offending items are dropped; a
        phrase with an unseen number loses the number to the gist's topic only when nothing is left."""
        corpus = self.prompt.corpus()
        with self.lock:
            corpus += " " + " ".join(h.text for h in self.history[-400:])
        return check_numbers(obj, corpus.lower())

    def _budget_stops(self) -> bool:
        """The app's own API limit is reached and this call has no way around the key."""
        if not (self.budget and self.budget.state() == "hard"):
            return False
        return not (getattr(self.provider, "name", "") == "routed" and self.provider.can_run_without_api())

    def _bill(self, c):
        """Count what a model call cost against the app's budget; the rounded price rides on the completion."""
        usd = cost_usd(c.model, c.input_tokens, c.cache_write_5m, c.cache_write_1h, c.cache_read, c.output_tokens)
        if self.budget and usd:
            self.budget.add(usd)
        c.usd = round(usd, 6) if usd is not None else None
        return c

    def _extra_usage(self, c) -> None:
        """The losing request of a hedged pair finished: it is billed, so it counts."""
        self._bill(c)
        self.out_llm.write({"at": s_to_hms(self.clock()), "role": "hedge_extra", "model": c.model,
                            "ttft_ms": c.ms(c.t_first_token), "total_ms": c.ms(c.t_done),
                            "input": c.input_tokens, "cache_read": c.cache_read, "cache_write_5m": c.cache_write_5m,
                            "cache_write_1h": c.cache_write_1h, "output": c.output_tokens,
                            "usd": c.usd, "error": c.error})

    def _call(self, role: str, line: Line, event: str, on_text=None, provider=None, model=None):
        if role == "tip" and meeting_role(self.meta()) == "interviewer":
            event += INTERVIEWER_ROLE_NOTE
        user = self.prompt.user(role, event, self._tail(line), self._state(self._sit_head(line) if role == "tip" else None),
                                self._earlier(line))
        max_tokens = self.cfg.get("max_tokens", {}).get(role, 60 if role == "classify" else 300)
        extra = (self.cfg.get("request_extra") or {}).get(role)
        # 2026-11-06 (owner): a typed question goes to the preparation's model (provider + model given)
        c = (provider or self.provider).complete(model=model or self.models[role], system=self.prompt.blocks, user=user,
                                                 max_tokens=max_tokens, cache_ttl=self.ttl, extra=None if provider else extra,
                                                 on_text=on_text)
        self._bill(c)
        self.out_llm.write({"at": s_to_hms(self.clock()), "role": role + ("_prep" if provider else ""), "model": c.model, "line_id": line.line_id,
                            "ttft_ms": c.ms(c.t_first_token), "gist_ms": c.ms(c.t_gist), "total_ms": c.ms(c.t_done),
                            "input": c.input_tokens, "cache_read": c.cache_read, "cache_write_5m": c.cache_write_5m,
                            "cache_write_1h": c.cache_write_1h, "output": c.output_tokens,
                            "usd": c.usd, "error": c.error,
                            "stop": c.stop_reason, "hedge": c.hedge,
                            # 0.9.2: what a cut answer said is kept too (an audit needs it); model output, never the prompt
                            "reasoning": c.reasoning_tokens or None, "incomplete": c.incomplete, "retried": c.retried,
                            "tail": c.tail or None, "route": getattr(c, "route", None),
                            "text_head": c.text[:160] if c.text else None,
                            "text": c.text if (self.cfg.get("debug_log_text") and not c.error) else None})
        return c

    def _submit_classify(self, line: Line, span: dict) -> None:
        with self.lock:
            if self.classify_busy:
                self.classify_pending = line      # coalesce: only the newest waiting line is classified next
                span["coalesced"] = True
                self.out_timing.write(dict(span, outcome="classify_coalesced"))
                return
            self.classify_busy = True
            self.last_classify_at = self.clock()
        self.futures.append(self.pool.submit(self._run_classify, line, span))

    def _run_classify(self, line: Line, span: dict) -> None:
        try:
            span["classify_start"] = self.clock()
            c = self._call("classify", line, "classify")
            span["classify_done"] = self.clock()
            span["classify_ms"] = c.ms(c.t_done)
            obj = first_json(c.text) if not c.error else None
            if c.error or obj is None or list(self.cls_validator.iter_errors(obj)):
                self._classify_failed(span, c)
            else:
                self._classified(line, span, obj)
        finally:
            self._classify_next()

    def _classify_failed(self, span: dict, c) -> None:
        span["outcome"] = "classify_error" if c.error else "classify_invalid"
        span["error"] = c.error
        if span.get("gate") is not None:
            g = span.pop("gate")
            g["need_tip"] = None                # no verdict: the tip decides
            g["event"].set()
        self.out_timing.write(span)

    def _classified(self, line: Line, span: dict, obj: dict) -> None:
        span["classify"] = obj
        if span.get("gate") is not None:
            gate = span.pop("gate")
            gate["need_tip"] = bool(obj.get("need_tip"))
            gate["obj"] = obj
            gate["event"].set()
            span["outcome"] = "classify_for_parallel"
        elif obj.get("need_tip"):
            if self.codriver and obj.get("trigger") in ("question_any", "reflect"):
                why = self._codriver_gate(line, span, obj)
                if why:
                    span["outcome"] = why
                    self.out_timing.write(span)
                    return
            if obj.get("trigger") == "answer_in_primary":
                why = self._aip_blocked(obj)
                if why:
                    span["outcome"] = why
                    self.out_timing.write(span)
                    return
                span["event"] = (span.get("event") or "answer_in_primary") + ANSWER_IN_PRIMARY_NOTE
            self._submit_tip(line, obj.get("trigger", "none"), span, level_hint=obj.get("level"))
            return
        else:
            span["outcome"] = "no_tip"
        self.out_timing.write(span)

    def _aip_blocked(self, obj: dict) -> Optional[str]:
        """0.9.2 (rules/diet.yaml > answer_in_primary): at most N such tips in 10 minutes, never twice on one topic."""
        cfg = (self.rules.diet or {}).get("answer_in_primary") or {}
        now = self.clock()
        with self.lock:
            shown = [t for t in self.tips if t.get("trigger") == "answer_in_primary" and not t.get("partial")]
        if sum(1 for t in shown if t.get("_at", -1e9) >= now - 600) >= int(cfg.get("per_10_min", 2)):
            return "aip_rate"
        topic = str(obj.get("topic") or "")
        if cfg.get("once_per_topic", True) and topic and any(jaccard(topic, str(t.get("topic") or "")) >= self.topic_sim
                                                            for t in shown):
            return "aip_same_topic"
        return None

    def _classify_next(self) -> None:
        with self.lock:
            nxt = self.classify_pending
            self.classify_pending = None
            self.classify_busy = False
        if nxt is not None:
            self._submit_classify(nxt, {"line_id": nxt.line_id, "src": nxt.t, "speaker": nxt.speaker,
                                        "seg_end": nxt.seg_end, "written": nxt.written,
                                        "available_at": self.clock(), "route": "classify_pending"})

    def _submit_tip(self, line: Line, trigger: str, span: dict, level_hint: Optional[str] = None) -> None:
        with self.lock:
            if line.line_id in self.tipped_lines:
                span["outcome"] = "dup_line"
                self.out_timing.write(span)
                return
            if line.line_id <= self.context_until:        # PB-130: an earlier part's line is context only
                span["outcome"] = "context_line"
                self.out_timing.write(span)
                return
            self.tipped_lines.add(line.line_id)
        span["context_revision"] = self.context_revision
        self.futures.append(self.pool.submit(self._run_tip, line, trigger, span))

    def _run_tip(self, line: Line, trigger: str, span: dict) -> None:
        limit = self.stale_s * 2.5 if trigger in codriver.TRIGGERS else None     # 0.10.0 co-driver
        if self._expired(line, limit) or span.get("context_revision", self.context_revision) != self.context_revision:
            self.out_timing.write(dict(span, outcome="obsolete_before_request"))
            return
        span["tip_start"] = self.clock()
        run = TipRun(line, trigger, span, span.pop("gate", None),        # parallel route: classify's verdict arrives here
                     "a{}-{}".format(line.line_id, int(span["tip_start"] * 1000) % 1000000))
        event = span.get("event") or trigger
        if trigger == "direct_question" and "COMPANY PLAYBOOK" not in event:
            cb = self._company_block(line.text)      # PB-118 (SX9): a question to the PM ("what is your rate?") too
            if cb:
                event += "\n\n" + cb
        c = self._tip_call(line, event, functools.partial(self._early_gist, run))
        run.done = self.clock()
        self._tip_search(c, span, line)
        run.kept = run.shown is True
        tip_timing(span, c, run.done)
        outcome = self._judge_tip(run, c)
        if outcome:
            span["outcome"] = outcome
            if run.kept:
                self._retract(run.uid)
            self.out_timing.write(span)
            return
        self._emit_tip(run)

    def _tip_search(self, c, span: dict, line: Optional[Line] = None) -> None:
        """2026-11-10 (owner): a tip (or a skip) may ask for a search of the project ("search"): the model saw that
        someone needs something from the PM that the context does not hold. Runs quietly, a card only when found."""
        obj = first_json(c.text) if not c.error else None
        if self.codriver and isinstance(obj, dict) and obj.get("skip") and str(obj.get("heard") or "").strip():
            self._heard(obj, span, line)      # 0.10.0 co-driver: heard, searching, the answer follows
            return
        want = str((obj or {}).get("search") or "").strip() if isinstance(obj, dict) else ""
        if not want or not self.cfg.get("deep_lookup", True) or self._economy() or not self._lookup_ok():
            return
        span["search"] = want[:200]
        self._start_deep(want, "quiet")

    def _tip_call(self, line: Line, event: str, on_text):
        if self.tip_cache_warm.is_set():
            return self._call("tip", line, event, on_text=on_text)
        with self.tip_warm_lock:
            c = self._call("tip", line, event, on_text=on_text)
            if not c.error:
                self.tip_cache_warm.set()
        return c

    # Streamed gist (2026-10-23): as soon as the gist, level and topic are complete in the stream, run the
    # diet on them and show the gist; the full tip replaces it by uid.
    def _early_gist(self, run: "TipRun", buf: str) -> None:
        if run.shown or not self.cfg.get("stream_gist", True):
            return
        part = partial_head(buf)
        if not part:
            return
        if run.span.get("force_level"):
            part["level"] = run.span["force_level"]
        if garbled(part):
            run.shown = None                   # wait for the full tip: it is judged (and dropped) there
            return
        if self.meeting_block(part, run.trigger, run.span) or self._contested_gist(part):
            run.shown = None                   # PB-251: a gist that states a contested fact waits for its full tip
            return
        if part["level"] == "red" and "topic" not in part and not self._topic_free(run, part):
            return                             # PB-105: a gated red line waits for its topic (streamed next): judged
                                               # by its gist alone, a repeat on that topic came through red
        now = self.clock()
        hold = self._early_hold(run)
        if hold == "wait":
            return                             # classify still running: the gist waits for its verdict
        # PB-106: a gist in the wrong language never shows early; checked before admission, so an early card that is
        # not shown never counts against the full one (it would hold it as a repeat)
        tips = self._helper_tips()
        off = bool(tips) and say_lang.off_line(str(part.get("gist") or ""), tips)
        if hold or off or self._moved_on(run, part) or not self._early_admit(run, part, now):
            run.shown = None                   # decided: wait for the full tip, no early card
            return
        self._show_early(run, part, now)

    def _early_hold(self, run: "TipRun") -> Optional[str]:
        if run.span.get("context_revision", self.context_revision) != self.context_revision:
            return "drop"
        if self.stale(run.line, run.trigger):
            return "drop"                      # the trigger is already resolved: no early card
        gate = run.gate
        if gate is None:
            return None
        if not gate["event"].is_set():
            return "wait"
        return "drop" if gate["need_tip"] is False else None

    def _early_admit(self, run: "TipRun", part: dict, now: float) -> bool:
        exempt = bool(run.span.get("rate_exempt"))
        with self.diet_lock:
            if self._topic_judge(run, part, now) or self._diet(part, now, exempt=exempt, reask=self._plain_reask(run, part, now)):
                return False
            with self.lock:                    # counts for the rate and same-topic checks at once
                if part["level"] != "red":
                    self.last_nonred_emit = now
                self._topic_record(run, part, now)     # PB-105: a re-ask is orange from its first shown row
                self.tips.append(dict(part, uid=run.uid, partial=True, _at=now, _exempt=exempt))
        return True

    # PB-105 (rules/diet.yaml > topic_gate): one answer per topic, a re-ask never red, no card against a recent one
    def _topic_judge(self, run: "TipRun", obj: dict, now: float, full: bool = False) -> Optional[str]:
        """Why the card is not shown (topic_repeat, topic_covered, contradicts) or None. A re-ask (span topic_reask)
        passes the diet of its own level and is made orange in _topic_record. The streamed gist decides for its full
        tip: the full tip of a gist on screen is only checked for a contradiction. Meeting-role tips and every tip of an
        interview call keep their own limits; a warning (rules/diet.yaml > topic_gate > triggers) and a tip from the PM's own line are never held."""
        if self._topic_free(run, obj):
            run.span.pop("topic_reask", None)  # a warning keeps its level even if its streamed line looked like a re-ask
            return None
        trigger = self._topic_trigger(run, obj)
        if run.side is None:
            run.side = self.speakers.side(run.line)
        with self.lock:
            if run.kept:
                why, rep = None, bool(run.span.get("topic_reask"))
            else:
                hist = getattr(self, "sit_topics", None) or []   # PB-248: the call picture's topic now
                why, rep = self.topic_gate.judge(obj, run.line.text, now, run.uid, ours=run.side == "team",
                                                 direct=trigger in topic_gate.DIRECT, question=self._routed_question(run),
                                                 now_topic=hist[-1][1] if hist else "")
            if not why and full:
                why = self.topic_gate.contradiction(obj, now, run.uid, run.line.text)
        if why:
            run.span["topic_gate"] = why
            return why
        run.span.pop("topic_gate", None)       # a streamed line held earlier, its full card passes
        if rep:
            run.span["topic_reask"] = True
        else:                                  # a gist judged a re-ask, held, then its topic retracted: not a re-ask now
            run.span.pop("topic_reask", None)
        return None

    def _plain_reask(self, run: "TipRun", obj: dict, now: float) -> bool:
        """PB-316: a re-ask whose line brings no number or name the topic has not had, so the same gist is the same
        answer. With one it may be another answer: it is shown and takes the earlier card's place."""
        with self.lock:
            return bool(run.span.get("topic_reask")) and not self.topic_gate.brings_fact(obj, run.line.text, now, run.uid)

    @staticmethod
    def _routed_question(run: "TipRun") -> bool:
        """The router's question signal on the line ("?" or a question word in its first two words): speech to text
        drops the mark (review round 4). Its own reading of the line, never the model's label nor the route name (the
        question-to-anyone route takes statements too: "The weather is nice today")."""
        return "question" in (run.span.get("signals") or [])

    @staticmethod
    def _topic_trigger(run: "TipRun", obj: dict) -> str:
        """The card's own trigger, else the run's (a streamed line has no trigger of its own)."""
        run_trigger = run.trigger if run.trigger not in (None, "", "none") else None
        return topic_gate.trigger_name(obj.get("trigger") or run_trigger)

    def _topic_free(self, run: "TipRun", obj: dict) -> bool:
        """True when the topic gate never holds this tip: a warning by either trigger (the run's or the card's own, as
        the saved card and the replay read it), a meeting-role tip, any tip of an interview call (the other side mostly
        answers, so a held tip would not come back, review 26.11) and a tip from the PM's own line."""
        run_trigger = run.trigger if run.trigger not in (None, "", "none") else None
        warning = (not self.topic_gate.gated(self._topic_trigger(run, obj))
                   or (run_trigger and not self.topic_gate.gated(run_trigger)))
        return bool(run.span.get("meeting") or meeting_role(self.meta()) or run.line.speaker == "me" or warning)

    def _same_point(self, run: "TipRun") -> List[str]:
        """PB-248 fix round 3: the earlier cards on screen whose point the local embedding model (topic_meaning, the
        moved_on > meaning server) finds the same as this tip's gist (cosine at least topic_gate > same_point_min).
        Asked outside self.lock (the model may take up to its timeout); [] when the model is off, down or slow, then
        the gists' words decide (TopicGate.updates)."""
        chk = getattr(self, "topic_meaning", None)
        text = topic_gate.point_text(run.obj)
        if chk is None or not text or run.line is None or self._topic_free(run, run.obj):
            return []
        w = float(self.topic_gate.cfg["window_s"])
        with self.lock:
            pts = [(p.uid, p.text) for p in self.topic_gate.points if p.uid != run.uid and run.done - p.at <= w]
        if not pts:
            return []
        sims = chk.similarities(text, [t for _, t in pts])
        m = float(self.topic_gate.cfg["same_point_min"])
        return [u for (u, _), s in zip(pts, sims or []) if s >= m]

    def _topic_record(self, run: "TipRun", obj: dict, now: float, final: bool = False,
                      same: Optional[List[str]] = None) -> None:
        """Called under self.lock with the card that goes on screen, after its diet: a re-ask becomes orange here.
        same: the cards the embedding model found on the same point (_same_point)."""
        if run.span.get("meeting"):
            return
        reask = bool(run.span.get("topic_reask"))
        if reask:
            topic_gate.demote(obj)
        theirs = run.line.speaker != "me" and run.side != "team"     # side read in _topic_judge; None: not gated
        # a warning or a tip from the PM's own line answers no topic: kept for the contradiction check only (review r5)
        # PB-248: the card's trigger as the gate reads it (a "what is going on" card from the PM's line is a point too)
        card = obj if obj.get("trigger") else dict(obj, trigger=self._topic_trigger(run, obj))
        self.topic_gate.record(card, run.line.text, now, run.uid, reask=reask, theirs=theirs and run.side is not None,
                               opens=not self._topic_free(run, obj))
        # PB-248: the same point within window_s (the same question again, or the same gist by meaning or words)
        # updates the earlier card, it is no second card. Only for the full tip, after its last check (_tip_diet is the
        # last step), so a tip dropped later never leaves the PM with no card
        if final:
            for u in self.topic_gate.updates(run.uid, same or ()):
                self.tips[:] = [t for t in self.tips if t.get("uid") != u]
                self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "retract", "uid": u, "replaced_by": run.uid})

    def _show_early(self, run: "TipRun", part: dict, now: float) -> None:
        line = run.line
        seg_end0 = line.seg_end if line.seg_end is not None else line.t_s
        self.out_tips.write({"schema_version": 1, "engine": "app", "uid": run.uid, "partial": True, "t": s_to_hms(now),
                             "src": line.t, "kind": "tip", "level": part["level"], "gist": part["gist"], "at": s_to_hms(now)})
        run.shown = True
        run.span["shown_at"] = now
        run.span["e2e_shown_s"] = round(now - seg_end0, 2)

    def _retract(self, uid: str) -> None:
        with self.lock:
            self.tips[:] = [t for t in self.tips if t.get("uid") != uid]
            self.topic_gate.forget(uid)        # PB-105: a retracted gist does not hold its topic
        self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "retract", "uid": uid})

    def _judge_tip(self, run: "TipRun", c) -> Optional[str]:
        """None: the tip goes out. Otherwise the outcome that stopped it (span carries the details)."""
        span = run.span
        if span.get("context_revision", self.context_revision) != self.context_revision:
            return "context_changed"
        obj, why = self._parse_tip(c, span)
        if why:
            return why
        if span.get("force_level"):
            obj["level"] = span["force_level"]
        if run.trigger in codriver.TRIGGERS:
            obj["trigger"] = run.trigger           # 0.10.0 co-driver: the diets know the card by its trigger
            if run.trigger == "topic_primer" and not obj.get("items"):
                span["gist"] = obj.get("gist")
                return "primer_no_facts"           # a topic card retelling the talk, with nothing from the sources
            if run.trigger == "topic_primer":
                obj["gist"] = codriver.primer_gist(obj.get("gist"))     # Z3: 📌, never 🟢
        run.obj = obj
        for step in (self._tip_blocked, self._tip_vetoed, self._tip_stale, self._tip_unseen_number, self._tip_lang,
                     self._tip_brief, self._tip_contested,
                     self._tip_aip_repeat, self._tip_diet):
            outcome = step(run)
            if outcome:
                span["gist"] = obj.get("gist")
                return outcome
        return None

    def _parse_tip(self, c, span: dict):
        """(the tip, None) or (None, why it is not one): a failed call, bad JSON or schema, a skip."""
        obj = first_json(c.text) if not c.error else None
        if c.error or obj is None:
            span["error"] = c.error
            return None, "tip_error" if c.error else "tip_invalid"
        bad = self._schema_error(obj)
        if bad:
            span["error"] = bad
            return None, "tip_invalid"
        if not obj.get("skip"):
            g = garbled(obj)
            if g:
                span["error"] = "garbled: " + g
                return None, "tip_invalid"
        if obj.get("skip"):
            span["reason"] = obj.get("reason")
            return None, "skip"
        return obj, None

    def _schema_error(self, obj: dict) -> Optional[str]:
        errs = list(self.tip_validator.iter_errors(obj))
        if not errs:
            return None
        best = jsonschema.exceptions.best_match(errs)
        return "{}: {}".format("/".join(str(p) for p in best.absolute_path), best.message[:160])

    def _tip_aip_repeat(self, run: "TipRun") -> Optional[str]:
        """0.9.2 (diet.yaml > answer_in_primary > once_per_topic): an answer to a statement built on a fact an earlier
        such answer used is the same answer in other words (04.11: "no structure" twice in a minute)."""
        if run.trigger != "answer_in_primary" and run.obj.get("trigger") != "answer_in_primary":
            return None
        ids = {str(x) for x in run.obj.get("fact_ids") or []}
        with self.lock:
            used = {str(x) for t in self.tips if t.get("trigger") == "answer_in_primary" and not t.get("partial")
                    for x in t.get("fact_ids") or []}
        return "aip_same_facts" if ids & used else None

    def _tip_blocked(self, run: "TipRun") -> Optional[str]:
        return self.meeting_block(run.obj, run.obj.get("trigger", run.trigger), run.span)

    def _tip_vetoed(self, run: "TipRun") -> Optional[str]:
        gate = run.gate
        if gate is None:
            return None
        gate["event"].wait(2.0)
        if gate["need_tip"] is False:
            return "classify_vetoed"
        if gate.get("obj") and gate["obj"].get("trigger") and run.trigger == "none":
            run.trigger = gate["obj"]["trigger"]
        return None

    def _tip_stale(self, run: "TipRun") -> Optional[str]:
        demote_red(run.obj, run.trigger, run.span)
        why = self.stale(run.line, run.obj.get("trigger", run.trigger), run.obj)
        # 0.10.0 co-driver: a topic card or an answer to anyone's question is still worth it a little later
        if why == "expired" and run.trigger in codriver.TRIGGERS and not self._expired(run.line, self.stale_s * 2.5):
            why = None
        # a red warning (a wrong number, a promise to stop) is worth showing late: up to twice the window, marked late
        if why == "expired" and run.obj.get("level") == "red" and not self._expired(run.line, self.stale_s * RED_LATE_FACTOR):
            why = None
        if not why and not run.kept:     # PB-119: a gist already on screen came in time; it is not taken away
            why = self._moved_on(run, run.obj)
        if not why and not run.kept:
            why = self._topic_left(run, run.obj)
        return "stale_" + why if why else None

    def _topic_left(self, run: "TipRun", obj: dict) -> Optional[str]:
        """PB-248 (owner 11.12): the call picture moved to another topic after the trigger line and the tip is not on
        the new one (tip_filter.topic_left): dropped. A direct question to the PM that is still open (stale() above
        found no answer of the PM after it) is shown, marked late, while it is at most topic_gate > question_stale_s
        old (2 minutes); an older one is dropped too (owner: an old question is not repeated once the topic changed).
        Warnings and the PM's own lines are never dropped. Fix round 3: the topics compared are the call picture's (the
        model's own words for the talk); before a drop the local embedding model (topic_meaning, as _moved_on_meaning)
        may still find a real line after the trigger on the tip's subject in other words, and that keeps the tip."""
        if self._topic_free(run, obj) or run.line is None:
            return None
        hist = list(getattr(self, "sit_topics", []) or [])
        if not hist:
            return None
        end = run.line.seg_end if run.line.seg_end is not None else run.line.t_s
        then = next((tp for at, tp in reversed(hist) if at <= end), "")
        if not tip_filter.topic_left(str(obj.get("topic") or obj.get("gist") or ""), then, hist[-1][1]):
            return None
        chk = getattr(self, "topic_meaning", None)
        if chk is not None:
            real = [h.text for h in self._after(run.line) if not is_backchannel(h.text)][-6:]
            key = " ".join(str(x) for x in (obj.get("topic"), obj.get("gist"), run.line.text) if x)
            got = chk.same_subject(key, real) if real else {"verdict": "unavailable"}
            run.span["topic_left_meaning"] = {k: got.get(k) for k in ("verdict", "sim", "ms")}
            if got.get("verdict") == "same":
                return None
        if (self._topic_trigger(run, obj) in topic_gate.DIRECT
                and self._age(run.line) <= float(self.topic_gate.cfg["question_stale_s"])):
            run.span["late_topic"] = True
            return None
        return "topic_changed"

    def _tip_unseen_number(self, run: "TipRun") -> Optional[str]:
        obj = self.validate_facts(run.obj, run.line)
        if obj.get("_dropped_items"):
            run.span["dropped_items"] = obj.pop("_dropped_items")
        return "unseen_number" if obj.pop("_unseen_number_in_phrase", False) else None

    def _tip_brief(self, run: "TipRun") -> Optional[str]:
        """PB-107: the phrase keeps the brief's rules; before the diet, so a dropped card never records its topic."""
        return self.guard_phrase(run.obj, run.span, drop=True)

    # ---------- PB-107: the brief guard ----------
    def brief_guard(self) -> Optional[brief_guard.Guard]:
        """The rules of the brief now loaded: parsed when the brief text changes (start, a preparation that landed),
        never per tip. None when the guard is off or there is no brief."""
        text = getattr(self.prompt, "_brief", "") or ""
        if text is self._bg_text:
            return self._bg
        with self._bg_lock:                   # one parse per brief text, also when a tip sees it before refresh
            if text is not self._bg_text:
                g = None
                if self.brief_cfg.get("enabled", True) and text.strip() and text.strip() != "(no brief)":
                    try:
                        g = brief_guard.Guard(text, brief_guard.call_date_of(getattr(self.prompt, "_brief_path", None),
                                                                             text), self.brief_cfg)
                    except Exception as e:  # noqa: BLE001  (a brief the parser cannot read: tips go on as before)
                        g = None
                        # logged once per brief text: the error's class only, never the brief
                        self.out_timing.write({"outcome": "brief_guard_error", "error": type(e).__name__,
                                               "emit_at": self.clock()})
                self._bg, self._bg_text, self._bg_failed = g, text, False
            return self._bg

    def _brief_guard_failed(self, e: Exception) -> None:
        """A check of the brief's rules raised: logged once per brief text, the error's class only, never the text."""
        with self._bg_lock:
            if self._bg_failed:
                return
            self._bg_failed = True
        self.out_timing.write({"outcome": "brief_guard_error", "error": type(e).__name__, "emit_at": self.clock()})

    def guard_phrase(self, obj: dict, span: Optional[dict] = None, drop: bool = False) -> Optional[str]:
        """Cuts the sentences of obj["phrase"] that break a rule of the brief and re-dates a wrong "today" or
        "yesterday". "brief_rule" when the card is not shown: drop allowed, the whole phrase broke a rule and the card
        has no facts of its own; otherwise the card goes on without the phrase. Every change is logged (the span, or
        the timing file)."""
        g = self.brief_guard()
        phrase = obj.get("phrase") or ""
        gist = obj.get("gist") or ""
        if g is None or not g.active or not (phrase.strip() or gist.strip()):
            return None
        # review round 5: the check fails open like the parse: on an error the card goes out as it is, logged once
        try:
            new, log = g.check(phrase)
            # review round 1: the gist too where it is what you say: an answer's gist is the answer, and the tips
            # window shows the gist when the phrase is gone. A tip's gist with its phrase says what the other side
            # said ("Mike wants Phase 4 by Friday"): no rule of ours, and a tip with no phrase is never dropped on it
            lead = re.match(r"^[^\w\d]*", gist).group()
            said = obj.get("kind") in ("answer", "card") or bool(phrase.strip()) and not new.strip()
            new_gist, glog = g.check(gist[len(lead):]) if said else (gist, [])
        except Exception as e:  # noqa: BLE001
            self._brief_guard_failed(e)
            return None
        if not log and not glog:
            return None
        log = log + glog
        rec = {"cut": sum(1 for x in log if "cut" in x), "redated": sum(1 for x in log if "date" in x),
               "rules": sorted({r["id"] for x in log for r in x["rules"]}),
               "kinds": sorted({r["kind"] for x in log for r in x["rules"]})}
        if glog:
            rec["gist"] = True
            obj["gist"] = lead + (new_gist.strip() or ("Звір з брифом перед відповіддю" if self._ui_uk()
                                                       else "Check the brief before you answer"))
        # nothing left to say: the phrase was cut whole, or there was none and the gist was cut whole
        gone = not new.strip() if phrase.strip() else bool(glog) and not new_gist.strip()
        if phrase.strip():
            if new.strip():
                obj["phrase"] = new
            else:
                obj.pop("phrase", None)
        if span is not None:
            span["brief_guard"] = rec
        else:
            self.out_timing.write({"outcome": "brief_rewrite", "src": obj.get("src"), "kind": obj.get("kind"),
                                   "brief_guard": rec, "emit_at": self.clock()})
        if gone and drop and not obj.get("items"):
            return "brief_rule"
        return None

    def _goal_card(self, line: Line, now: float) -> None:
        """PB-107: the brief's main goal (the ask) as a card when the other side opens its topic, at most once in
        rules/diet.yaml > brief_guard > goal_cooldown_s. No model call."""
        if line.speaker == "me" or now - self.goal_card_at < float(self.brief_cfg.get("goal_cooldown_s", 300)):
            return
        if meeting_role(self.meta()):         # an interview call (any role) keeps its own cards
            return
        g = self.brief_guard()
        if g is None or not g.goal:
            return
        try:
            hit = g.goal_hit(line.text)
        except Exception as e:  # noqa: BLE001  (review round 5: no card, the line goes on)
            self._brief_guard_failed(e)
            return
        if not hit or self.speakers.side(line) == "team":
            return
        self.goal_card_at = now
        uk = self._ui_uk()
        t = s_to_hms(now)
        gist = ("🎯 Твоя мета: " if uk else "🎯 Your ask: ") + g.goal
        # a uid and a card name per line: the tips window keys a card by its uid and holds the same card name back for
        # 10 minutes (feed.js cardPasses), so a later goal card is a new card (review rounds 1 and 2)
        stamp = str(line.t).replace(":", "")
        self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "card", "card": "brief-goal-" + stamp,
                             "uid": "goal" + stamp,
                             "level": "orange", "gist": gist[:160], "src": line.t, "t": t, "at": t,
                             "note": "мета з брифу" if uk else "goal from the brief"})
        self.out_timing.write({"line_id": line.line_id, "src": line.t, "outcome": "goal_card", "emit_at": now})

    def _tip_diet(self, run: "TipRun") -> Optional[str]:
        with self.diet_lock:
            why = self._topic_judge(run, run.obj, run.done, full=True)    # PB-105, also for a gist on screen
            if why:
                return why
            # a gist already on screen is kept: no diet for its full tip
            verdict = None if run.kept else self._diet(run.obj, run.done, exempt=bool(run.span.get("rate_exempt")),
                                                       reask=self._plain_reask(run, run.obj, run.done))
            if not verdict:
                same = self._same_point(run)
                with self.lock:
                    if not run.kept and run.obj.get("level") != "red":
                        self.last_nonred_emit = run.done
                    self._topic_record(run, run.obj, run.done, final=True, same=same)
        return "diet_" + verdict if verdict else None

    def _emit_tip(self, run: "TipRun") -> None:
        line, span, done = run.line, run.span, run.done
        seg_end = line.seg_end if line.seg_end is not None else line.t_s
        item = tip_item(run.obj, run.uid, line, run.trigger, done, late=(done - seg_end) > self.stale_s or bool(run.span.get("late_topic")),
                        sources=getattr(self.prompt, "fact_sources", None))
        for k in ("gist", "phrase", "detail"):     # PB-248: no cluster tag or "Speaker 4" on a card, "the client"
            if isinstance(item.get(k), str):
                item[k] = tip_filter.plain_names(item[k], self._ui_uk())
        if not getattr(run, "partial", False):
            usage.log("tip_shown", {"kind": str(item.get("kind", ""))[:40]})     # 0.8.7 (M): the kind only
        with self.lock:
            self.tips[:] = [t for t in self.tips if not (t.get("uid") == run.uid and t.get("partial"))]
            self.tips.append(dict(item, _at=done, _exempt=bool(span.get("rate_exempt"))))
            if item["level"] != "red":
                self.last_nonred_emit = done
        self.out_tips.write(item)
        span.update(outcome="emitted", emit_at=done, level=item["level"], e2e_s=round(done - seg_end, 2))
        if span.get("gist_at") is not None:
            span["e2e_gist_s"] = round(span["gist_at"] - seg_end, 2)
        span["gist"] = item["gist"]
        self.out_timing.write(span)

    # ---------- diet (code, not prompt) ----------
    def _phrase_repeat(self, obj: dict, now: float) -> bool:
        """The same answer in other words (the client call repeated "we can only speak to our module" 8
        times): a phrase this close to one shown in the last 10 minutes is noise, at any level."""
        ph = obj.get("phrase") or ""
        if len(ph.split()) < 5:
            return False
        with self.lock:
            shown = [t.get("phrase", "") for t in self.tips if t.get("_at", -1e9) >= now - 600 and not t.get("partial")
                     and not _other_agreement(obj, t)]
        return any(p and jaccard(ph, p) >= self.cfg.get("phrase_repeat_min", 0.42) for p in shown)

    def _gist_repeat(self, obj: dict, now: float) -> bool:
        """Review of the calls of 2026-11-02/03: in a discovery interview 11 of 31 tips repeated a gist shown
        23-77 s before ("Deal stages from the first contact" three times), each with its own topic string, so the
        topic diet and the window's exact-topic merge missed them. A non-red gist this close to one shown in the
        last GIST_REPEAT_S is the same tip again. PB-316: the shown one may be red too (the first answer of a question
        to the PM is), then two gists that each name a number or a name of their own stay two answers."""
        core = gist_core(obj.get("gist") or "")
        if len(core) < 3:
            return False
        with self.lock:
            shown = [(t.get("gist", ""), "red" in (t.get("level"), obj.get("level"))) for t in self.tips
                     if t.get("_at", -1e9) >= now - GIST_REPEAT_S and not t.get("partial") and not _other_agreement(obj, t)]
        return any(jaccard_sets(core, gist_core(g)) >= GIST_REPEAT_MIN
                   and not (red and topic_gate.two_facts(topic_gate.point_text(obj), topic_gate.point_text({"gist": g})))
                   for g, red in shown)

    def _diet(self, obj: dict, now: float, exempt: bool = False, reask: bool = False) -> Optional[str]:
        """reask (PB-316): a red card the topic gate took for a plain re-ask (_plain_reask) goes on screen orange, so its gist is checked as
        an orange one's; the rest of its diet stays that of its own level."""
        if self._phrase_repeat(obj, now):
            return "phrase_repeat"
        if (obj.get("level") != "red" or reask) and self._gist_repeat(obj, now):
            return "gist_repeat"
        if obj.get("level") == "red":
            return self._red_diet(obj, now)
        if self.presenting(now):
            return "presenting"
        why = self._team_diet(obj, now)
        if why:
            return why
        if exempt:
            return self._exempt_diet(now)
        return self._rate_diet(obj, now)

    def _red_diet(self, obj: dict, now: float) -> Optional[str]:
        """A red tip is never rate-limited, but the same red tip twice within a minute is noise
        (two lines of one turn can both trigger "your turn")."""
        with self.lock:
            recent = [t for t in self.tips if t.get("level") == "red" and t.get("_at", -1e9) >= now - self.red_repeat_s]
        if any(same_tip(obj, t, self.topic_sim) for t in recent):
            return "red_repeat"
        # 2026-10-26 replay: one question in two or three lines gave three red tips in 20 s.
        if any(t.get("_at", -1e9) >= now - self.cfg.get("red_burst_s", 15) for t in recent):
            return "red_burst"
        return None

    def _team_diet(self, obj: dict, now: float) -> Optional[str]:
        """Team calls: no info tips (the PM did not ask; window asks and SOS do not pass the diet) and
        at most TEAM_TIPS_PER_HOUR non-red model tips per hour."""
        if self.meta().get("audience") != "team":
            return None
        if obj.get("trigger") in codriver.TRIGGERS:
            return None                        # 0.10.0 co-driver: own gates (codriver_gate, primer gap)
        if obj.get("level") == "info":
            return "team_info"
        with self.lock:
            uids = {t.get("uid") or id(t) for t in self.tips if t.get("level") != "red" and "_at" in t
                    and t["_at"] >= now - 3600 and t.get("kind", "tip") == "tip"}
        return "team_hour_cap" if len(uids) >= TEAM_TIPS_PER_HOUR else None

    def _exempt_diet(self, now: float) -> Optional[str]:
        """Hiring tips ignore the orange rate (hiring.md "Live tips by role"), max 2 per minute."""
        with self.lock:
            n = len({t.get("uid") for t in self.tips if t.get("_exempt") and t.get("_at", -1e9) >= now - 60})
        return "meeting_rate" if n >= MEETING_EXEMPT_PER_MIN else None

    def _rate_diet(self, obj: dict, now: float) -> Optional[str]:
        cd = obj.get("trigger") in ("question_any", "topic_primer")     # 0.10.0 co-driver: not held by the rate
        if not cd and self.last_nonred_emit is not None and now - self.last_nonred_emit < self.rate_s:
            return "rate"
        with self.lock:
            pm_recent = any(h.speaker == "me" and h.written is not None and 0 <= now - h.written <= self.pm_window
                            for h in self.history[-6:])
            topics = [t.get("topic", "") for t in self.tips if t.get("_at", -1e9) >= now - 600]
        if pm_recent:
            return "pm_speaking"
        return "same_topic" if similar_topic(obj.get("topic", ""), topics, self.topic_sim) else None

    # ---------- meeting concept and live mode ----------
    def meta(self) -> dict:
        return getattr(getattr(self, "prompt", None), "meta", None) or {}

    def set_meeting(self, change: dict) -> bool:
        """call_type / audience / hiring_role changed in the window's menu (status.json). Every meeting
        rule in the engine reads the prompt's meta live, so a change applies from the next line."""
        changed = self.prompt.set_meeting(change) if hasattr(self.prompt, "set_meeting") else False
        if changed:
            with self.lock:
                self.clarified_for.clear()
            self._presenting = False
        return changed

    # ---------- PB-250: call modes by call type (call_mode.py) ----------
    def _mode_hear(self, line: Line, sig) -> None:
        if line.speaker == "them" and call_mode.pm_asked(sig):
            s = hms_to_s(line.t)
            if s is not None:
                with self.lock:
                    self.mode_asked = (self.mode_asked + [s])[-50:]

    def _mode_gate(self, obj: dict) -> bool:
        """The tips file writer's check: True shows the row; a held row goes to <stem>.app.held.jsonl. The PM's own
        asks (HELP NOW, a typed question, its search) carry _pm_ask, taken off here, so the file stays as before."""
        if obj.pop("_pm_ask", False):
            return True
        why = call_mode.shows(self.tips_mode, obj, list(self.mode_asked))
        if not why:
            return True
        self.out_held.write(dict(obj, held=why))
        return False

    def set_call_kind(self, value) -> dict:
        """The call type picked in the tips window ("auto": back to the series' default, from the calendar). The new
        mode applies from the next card; the window gets a call_mode row."""
        self.call_kind, self.tips_mode, self.mode_source = call_mode.resolve(value, self._mode_meta())
        return self.emit_call_mode()

    def _mode_meta(self) -> dict:
        """The calendar side of the call type: title, audience, people, type; a stand-up Meeting Sheet counts too."""
        m = dict(self.meta())
        if self.cfg.get("standup"):
            m["preset"] = "standup"
        return m

    def emit_call_mode(self) -> dict:
        row = {"schema_version": 1, "engine": "app", "kind": "call_mode", "call_kind": self.call_kind,
               "tips_mode": self.tips_mode, "source": self.mode_source, "t": s_to_hms(self.clock())}
        self.out_tips.write(row)
        return row

    def _is_question(self, line: Line, sig=None) -> bool:
        if sig is not None and sig.question:
            return True
        words = re.findall(r"[\w'ʼ’]+", line.text.lower())
        return "?" in line.text or (bool(words) and any(w in self.detector.q for w in words[:2]))

    def meeting_hint(self, line: Line, sig, now: float) -> Optional[dict]:
        """Routing by meeting concept (hiring.md "Live tips by role", presentation.md Q&A). Returns
        {kind, trigger, event, level?, exempt?} for a line that goes straight to a tip, or None."""
        meta = self.meta()
        role = meeting_role(meta)
        if line.speaker != "them":
            return None
        by_role = {"observer": self._observer_hint, "coach": self._coach_hint, "interviewer": self._interviewer_hint}
        if role in by_role:
            return by_role[role](line, sig)
        if meta.get("call_type") == "presentation" and self._is_question(line, sig) and self.qa_mode(now):
            return {"kind": "presentation_qa", "trigger": "direct_question", "event": QA_EVENT}
        return None

    def _observer_hint(self, line: Line, sig) -> Optional[dict]:
        if self._is_question(line, sig) and not sig.name_mention:
            return {"kind": "observer_question", "trigger": "direct_question", "event": OBSERVER_EVENT,
                    "level": "orange", "exempt": True}
        return None

    def _coach_hint(self, line: Line, sig) -> Optional[dict]:
        if mentions_money(line.text):
            return {"kind": "coach_money", "trigger": "direct_question", "event": COACH_MONEY_EVENT, "level": "red"}
        if self._is_question(line, sig):
            return {"kind": "coach_question", "trigger": "direct_question", "event": COACH_QUESTION_EVENT, "level": "red"}
        return None

    def _interviewer_hint(self, line: Line, sig) -> Optional[dict]:
        """One clarifying tip per long answer to the PM's last question."""
        with self.lock:
            hist = [h for h in self.history if h.line_id <= line.line_id]
        q, answer = last_question_and_answer(hist)
        if q is None:
            return None
        if not (self._is_question(q) or len(re.findall(r"[\w'ʼ’]+", q.text)) >= 6):   # the PM asks; Whisper drops "?"
            return None
        words = sum(len(h.text.split()) for h in answer)
        # one clarify per answer, and one more for every INTERVIEWER_MORE_WORDS the answer goes on (a 5-minute story)
        need = self.clarified_for[q.line_id] + INTERVIEWER_MORE_WORDS if q.line_id in self.clarified_for else INTERVIEWER_ANSWER_WORDS
        if words < need:
            return None
        with self.lock:
            self.clarified_for[q.line_id] = words
        return {"kind": "interviewer_clarify", "trigger": "add_fact", "event": INTERVIEWER_EVENT,
                "level": "orange", "exempt": True}

    def qa_mode(self, now: float) -> bool:
        """Presentation Q&A: the PM spoke before, and the PM's share of the last QA_WINDOW_S seconds
        (characters) is below QA_SHARE_MAX over a window that covers most of it."""
        with self.lock:
            hist = list(self.history)
        if not any(h.speaker == "me" for h in hist):
            return False
        recent = [h for h in hist if h.t_s >= now - QA_WINDOW_S]
        if not recent or now - min(h.t_s for h in hist) < QA_WINDOW_S:
            return False
        me = sum(len(h.text) for h in recent if h.speaker == "me")
        tot = sum(len(h.text) for h in recent) or 1
        return me / tot < QA_SHARE_MAX

    def meeting_block(self, obj: dict, trigger: str, span: dict) -> Optional[str]:
        """Model tips the meeting concept does not allow, checked on the streamed gist and the full tip."""
        meta = self.meta()
        if not meta.get("turn_tips", self.cfg.get("turn_tips", False)) and TURN_GIST.search(obj.get("gist", "") or ""):
            return "turn_tip"                 # 2026-10-23: the PM starts on their own, never on a "your turn" tip
        if repeats_speech(obj, getattr(self, "speech_phrase", "")):
            return "speech_repeat"            # the speech card is already on screen
        return self._role_block(obj, trigger, span, meta)

    def _role_block(self, obj, trigger, span, meta):
        if meeting_role(meta) == "observer" and not span.get("meeting"):
            return "role_observer"            # after the answer: nothing (no add_fact, no fix_owner_date)
        if (meeting_role(meta) == "interviewer" and trigger == "add_fact" and not span.get("to_pm")
                and obj.get("phrase") and "?" not in obj["phrase"]):
            return "interviewer_answer"       # a statement for the PM would answer for the interviewee
        if meta.get("call_type") == "presentation" and pacing_tip(obj, trigger):
            return "presentation_timing"      # the recorder owns the time line
        return None

    def presenting(self, now: float) -> bool:
        """The skill's live mode (read_delta detect_mode): presenting when the PM has more than 65% of
        the talk (characters) over the last 120 s, back to discussion below 55%. A presentation call is
        presenting whenever the PM leads the talk (above 55%). Only red tips pass while presenting."""
        meta = getattr(self.prompt, "meta", {}) or {}
        if meta.get("call_type") == "interview":
            return False
        with self.lock:
            recent = [h for h in self.history if h.t_s >= now - 120 - 30]
        if not spans_enough(recent):
            return False
        was = getattr(self, "_presenting", False)
        self._presenting = pm_leads(pm_share(recent), was, meta.get("call_type") == "presentation")
        return self._presenting

    # ---------- the PM's speech from the brief, at the start ----------
    def correct_context(self, text: str) -> None:
        """rules/live_prep.yaml > correction: the PM's correction wins over the old prep in every later request.
        It goes into the cached brief block (not into each request), old in-flight answers are dropped, the old
        agenda is put aside until the new prep lands (restore_agenda brings it back when the prep fails)."""
        text = text.strip()[:CORRECTION_MAX]
        if not text:
            return
        with self.lock:
            self.context_correction = text
            self.context_revision += 1
            self.situation = None
            if not getattr(self, "_agenda_backup", None):
                self._agenda_backup = self._agenda_snapshot()
            self._agenda_previous = None
        self._apply_correction_to_prompt()
        try:
            self.correction_path.write_text(text, encoding="utf-8")
        except OSError:
            self.out_timing.write({"outcome": "correction_persistence_failed"})
        self.set_agenda_items("", remember=False)
        self.out_tips.write({"kind": "context_reset"})

    def restore_agenda(self) -> None:
        """The prep after a correction failed or was cancelled: the agenda put aside comes back with its states."""
        with self.lock:
            b, self._agenda_backup = getattr(self, "_agenda_backup", None), None
            if not b:
                return
            self.agenda_items, self.agenda_full, self.agenda_done, self.agenda_now, self.agenda_manual, self.agenda_obtain, self.agenda_ids = b
        self._emit_agenda()

    def _apply_correction_to_prompt(self) -> None:
        if hasattr(self.prompt, "set_correction"):
            self.prompt.set_correction(self.correction_block().strip())

    def correction_block(self) -> str:
        if not self.context_correction:
            return ""
        return "\nLATEST EXPLICIT PM CORRECTION FOR THIS CALL (supersedes conflicting earlier context; do not use obsolete participants or checklist):\n" + self.context_correction

    def reload_prep(self) -> bool:
        """A preparation that landed after the start: reload the brief and the facts, show the speech
        and a short notice in the window (2026-10-27, owner)."""
        if not hasattr(self.prompt, "refresh_brief"):
            return False
        had = bool(getattr(self.prompt, "_brief", ""))
        try:
            changed = self.prompt.refresh_brief()
        except Exception:  # noqa: BLE001
            return False
        if not changed:
            return False
        with self.lock:
            self.context_revision += 1
            self._agenda_backup = None        # the new brief owns the agenda now
        if hasattr(self.prompt, "refresh_facts"):
            self.prompt.refresh_facts()
        t = s_to_hms(self.clock())
        self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "notice", "level": "info", "t": t, "at": t,
                             "gist": ("Preparation updated: the tips use the corrected text" if had else
                                      "Preparation ready: the brief, the facts and the cards are loaded")})
        if self.speech_item is None and self.cfg.get("speech_card", True):
            self.speech_card(self.prompt._brief)
        self.set_agenda_items(self.prompt._brief)
        self.brief_guard()                    # PB-107: the new brief's rules, parsed here and not on a tip
        return True

    def _ui_uk(self) -> bool:
        """2026-10-27 (owner): labels and gists follow the window language (tips_lang); a phrase to say follows the call."""
        return (self.cfg.get("tips_lang") or self.meta().get("tips_lang", "uk")) == "uk"

    def tips_off(self) -> bool:
        """rules/meeting.yaml > tips: off by the switch, or a Transcript call; asks typed by the PM still answer."""
        if self.tips_set is not None:
            return not self.tips_set
        if self.tip_frequency == "off":                 # PB-121 (SX12): Settings > AI > Tips > Off is the default; HELP NOW still answers
            return True
        return (self.meta().get("tips") == "off") or (self.meta().get("call_type") == "transcript")

    def speech_card(self, brief_text: str) -> Optional[dict]:
        """The skill shows "Твій спіч" from the brief as the first card (no model call). The brief carries
        it as a ready item under "## speech.json"; without one, the "спіч / speech" section is used."""
        if not brief_text or self.tips_off() or self._restore_speech():
            return None
        default = "🟢 Твій спіч" if self._ui_uk() else "🟢 Your speech"
        item = speech_from_brief(brief_text, default)
        if not item:
            return None
        out = speech_out(item, self.clock(), default, item.get("note", "бриф" if self._ui_uk() else "brief"))
        self._remember_speech(out)
        self.out_tips.write(out)
        return out

    def _remember_speech(self, it: dict) -> None:
        self.speech_phrase = it.get("phrase", "")
        self.speech_items = [point_text(x) for x in (it.get("items") or [])]
        self.speech_item = it

    def _restore_speech(self) -> bool:
        """An engine restart must not show the speech twice: the card already in the tips file comes back."""
        try:
            prev = self.out_tips.path.read_text(encoding="utf-8", errors="replace")
            if '"kind": "speech"' not in prev and '"kind":"speech"' not in prev:
                return False
            for it in speech_cards(prev):
                self._remember_speech(it)
            return True
        except (OSError, AttributeError):
            return False

    # ---------- requests from the tips window (asks, HELP NOW) ----------
    def on_request(self, kind: str, text: str = "") -> None:
        """kind: "ask" (a question typed in the window), "find" (search the project folder, then answer)
        or "sos" (HELP NOW). Never rate-limited."""
        if kind == "sos":            # 0.8.7 (M): the event only, never the text
            usage.log("help_now")
        elif kind != "wrap":
            usage.log("ask_typed")
        now = self.clock()
        with self.lock:
            last = self.history[-1] if self.history else None
        line = last or Line(-1, s_to_hms(now), "them", "", None, "en", "")
        span = {"line_id": line.line_id, "src": s_to_hms(now), "request": kind, "available_at": now}
        if kind == "sos":
            base = dict(span)
            # review r7: "sos", not a line tip's "h": quality.is_help_now still tells HELP NOW apart after the call
            uid = "sos{}-{}".format(line.line_id, int(now * 1000) % 1000000)
            shown = None
            try:
                pick = self._card_pick()
                if pick:
                    # review r10: None unless the card is in the tips file (the one commit point of _card_answer)
                    shown = self._card_answer(span, pick[0], pick[1], uid)
            except Exception as e:  # noqa: BLE001  review r6: a malformed rules file never ends the engine; the model answers
                span = dict(base, card_error=type(e).__name__)
            if shown is not None:
                # review r6, r7 (owner 28.11, option b): the card shows at once and the model still answers as on main,
                # whatever the match; its answer takes the card's place, marked "updated"; with the API limit reached
                # (below) the card alone stays, since a card costs nothing
                span = dict(base, route="update", card_uid=uid, _card_phrase=shown,
                            **({"card_error": span["card_error"]} if "card_error" in span else {}))
        if self._budget_stops():
            return
        if kind == "sos" and shown is None and self._hold_line(span, line, uid):
            # PB-176: the answer takes the holding line's place; if none ever does, the line is taken back
            self.futures.append(self.pool.submit(self._run_held, kind, text, line, span, uid))
            return
        self.futures.append(self.pool.submit(self._run_request, kind, text, line, span))

    def _hold_line(self, span: dict, line: Line, uid: str) -> bool:
        """PB-176 (rules/diet.yaml > help_now_hold): HELP NOW with no card waits 2-3 s for the model; a holding line
        that fits the open question shows at once, in the call language, as its own kind "hold" (never a tip or an
        answer: no gist, no level, not in self.tips, so the topic gate, the report and the latency numbers never see
        it). The answer written later under the same uid replaces it in the window. True when the line was written."""
        rule = (getattr(getattr(self, "rules", None), "diet", None) or {}).get("help_now_hold") or {}
        if not rule or rule.get("enabled") is False:
            return False
        if meeting_role(self.meta()) in ("observer", "coach") or getattr(getattr(self, "sales", None), "observed", False):
            return False                       # the PM is not the one who answers the other side: nothing to say
        last = getattr(self, "_sos_answer_s", None)
        if last is not None and last < float(rule.get("skip_under_s", 1.0)):
            # the answers of this call come in under a second: the answer is there before a line would help
            span["hold_skipped"] = "fast"
            return False
        try:
            lang = self._say_lang(line)
            pick = help_now_hold(self._card_question(), lang, rule)
            if not pick:
                return False
            now = self.clock()
            item = {"schema_version": 1, "engine": "app", "kind": "hold", "uid": uid, "t": s_to_hms(now),
                    "at": s_to_hms(now), "src": span["src"], "phrase": pick[1], "hold": pick[0], "lang": lang}
            self.guard_phrase(item, {})        # PB-107: a line the brief rules out is not shown
            if not str(item.get("phrase") or "").strip():
                return False
            with self.lock:
                self._hold_open.add(uid)
            self.out_tips.write(item)
            span.update({"hold_uid": uid, "hold": pick[0], "hold_at": self.clock()})
            return True
        except Exception as e:  # noqa: BLE001  HELP NOW never fails for its holding line; the model answers as before
            span["hold_error"] = type(e).__name__
            return uid in self._hold_open

    def _run_held(self, kind: str, text: str, line: Line, span: dict, uid: str) -> None:
        """PB-176: the request behind a holding line. Whatever happens in it, the line never stays on screen alone."""
        try:
            self._run_request(kind, text, line, span)
        finally:
            with self.lock:
                left = uid in self._hold_open
                self._hold_open.discard(uid)
            if left:
                self._retract(uid)

    def _card_pick(self) -> Optional[tuple]:
        """PB-119 (SX10, rules/sales.yaml > help_now_card): the prepared answer card HELP NOW shows at once in sales
        mode, as (card, question), or None (the model answers as before) without a clear match. Pure: it
        writes nothing, so a failure here leaves no half-shown card (request falls back to the model)."""
        sales = getattr(self, "sales", None)
        rule = (getattr(sales, "rules", None) or {}).get("help_now_card") or {}
        if sales is None or not sales.cards or rule.get("enabled") is False:
            return None
        q = self._card_question()
        if not q:
            return None                  # the latest real line is the PM's, a teammate's or no question: the model
        card = help_now_card(q, [c for c in sales.cards if c.get("answer")], rule)
        if not card:
            return None
        if getattr(self, "_last_card", None) == (card["title"], q):
            return None                  # a second press on the same question: the card did not help, the model answers
        return card, q

    def _card_answer(self, span: dict, card: dict, q: str, uid: str) -> Optional[str]:
        """Show the card picked by _card_pick: no model, no folder search, no queue behind the tips, so the first text
        comes in milliseconds. The model's answer that follows takes its place by the uid.
        Review r10: in three steps, so the engine never guesses afterwards whether the card is on screen. 1) Build it
        and run the PB-107 brief guard as on every answer, with no state changed; a card whose whole answer breaks the
        brief is not shown (None: the model answers as on main). 2) Add it and write it: the one commit point; a failed
        write takes it back out of the tips and raises (the model answers, no "update" of a card never seen). 3) After
        the write, the topic gate and its retracts; a failure there keeps the card (card_error in its timing row).
        Returns the answer shown (after the guard) once the card is in the tips file."""
        from .sales import card_lines
        sales = self.sales
        uk = self._ui_uk()
        obj = {"gist": "🆘 " + card["title"], "phrase": card["answer"], "items": card_lines(card, "uk" if uk else "en"),
               "source": ("Картка відповіді: " if uk else "Answer card: ") + card["title"]}
        if getattr(sales, "observed", False):     # Coach mode: as every sales tip, addressed to the seller
            pre = (sales.rules.get("coach_prefix") or {}).get("uk" if uk else "en") or ("Продавцю: " if uk else "Seller: ")
            obj["gist"] = "🆘 " + pre + card["title"]
        ents = self._contested_live()
        if ents and any(contested.restates_any(str(x), ents, _contested_cfg_of(self)) is not None
                        for x in [obj["gist"], obj["phrase"]] + list(obj["items"])):
            # review PB-251 r4: a prepared card that states a contested fact is not shown (scrubbing it could leave
            # its title alone, with no "no longer holds"); the model answers, through _contested_answer
            span["card_contested"] = True
            return None
        done = self.clock()
        item = request_item(obj, "sos", "", span["src"], done)
        if getattr(sales, "observed", False):
            item["to"] = "seller"
        item["uid"] = uid
        said = bool(str(item.get("phrase") or "").strip())
        self.guard_phrase(item, span)      # PB-107: the card is an answer the PM may say, as the model's
        phrase = str(item.get("phrase") or "")
        if said and not phrase.strip():
            span.pop("brief_guard", None)  # the model's own guard result goes there; the card's is a flag
            span["card_brief_cut"] = True
            return None                    # the brief rules out the whole answer: no card, the model answers
        with self.lock:
            self.tips.append(item)
        try:
            self.out_tips.write(item)
        except Exception:
            with self.lock:
                self.tips[:] = [t for t in self.tips if t is not item]
            raise
        written = self.clock()
        self._last_card = (card["title"], q)      # a second press on this question goes to the model
        span.update({"outcome": "emitted", "route": "card", "emit_at": done, "first_text_at": written,
                     "card": card["title"][:80]})
        try:
            with self.lock:
                gone = self._topic_supersede(item, q, done)   # PB-105: as every HELP NOW answer
            for g in gone:
                if g != uid:
                    self._retract(g)
        except Exception as e:  # noqa: BLE001  the card is on screen: it stays, the model still follows
            span["card_error"] = type(e).__name__
        try:
            self.out_timing.write(span)
        except Exception as e:  # noqa: BLE001  the card is on screen; the update row carries the error
            span["card_error"] = type(e).__name__
        return phrase

    def _card_question(self) -> str:
        """The question a HELP NOW card may answer: the latest real line (no "yeah", "mm"), only when it is the other
        side's and a question (a dropped "?" still counts, topic_gate.is_question). An older question the PM already
        answered, or a newer line without a question word, gets no card: the model reads the talk."""
        with self.lock:
            hist = list(self.history)
        for h in reversed(hist):
            if is_backchannel(h.text):
                continue
            if h.speaker == "me" or self.speakers.side(h) == "team":
                return ""
            return h.text if topic_gate.is_question(h.text) else ""
        return ""

    # ---------- "Search the project" from the tips window (2026-10-26) ----------
    FIND_QUERIES = ("You turn a question asked during a call into search queries for a project folder "
                    "(notes, transcripts, specs, Notion and Jira exports). Return JSON only: "
                    "{\"queries\": [\"...\", \"...\", \"...\"]}: 2-4 short keyword queries (2-6 words), mixing "
                    "Ukrainian and English when the folder may hold both, names and ticket keys kept as written.")

    def _find_queries(self, text: str) -> List[str]:
        qs = [text]
        try:
            c = self._bill(self.provider.complete(model=self.models["classify"], system=[{"text": self.FIND_QUERIES}],
                                                  user="Question: " + text, max_tokens=150, cache_ttl=None,
                                                  extra=(self.cfg.get("request_extra") or {}).get("classify")))
            add_queries(qs, first_json(c.text) if not c.error else None)
        except Exception:  # noqa: BLE001  (the question itself is still searched)
            pass
        return qs[:5]

    @staticmethod
    def _hit_text(h: dict, width: int = 1800) -> str:
        """The text around a search hit: a window of the file for text files, the preview otherwise."""
        prev = (h.get("preview") or "").strip()
        path = h.get("path") or ""
        if path and Path(path).suffix.lower() in (".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".html", ".eml"):
            try:
                raw = Path(path).read_text(encoding="utf-8", errors="replace")
                key = re.sub(r"\s+", " ", prev.strip("…. "))[:50]
                flat = re.sub(r"\s+", " ", raw)
                i = flat.find(key) if key else -1
                if i < 0:
                    i = 0
                a = max(0, i - width // 3)
                return flat[a:a + width]
            except OSError:
                pass
        return prev

    def _search_roots(self) -> List[str]:
        """The project folder and every folder added to the call (2026-11-06: the added ones were searched only by
        the Claude Code lookup, so a typed question never saw them)."""
        return search_roots(self.cfg)

    def _company_block(self, text: str, only_found: bool = False) -> str:
        """PB-118 (SX9): the Company playbook's passages for the text (org-wide, no client scope, searched here on the
        Mac, never the internet), or the plain no-evidence rule; "" when the call's organization has no playbook."""
        from . import company
        pb = company.playbook_dir(self.cfg)
        if not pb or not (text or "").strip():
            return ""
        snips = company.search(pb, text, max_seconds=float(self.cfg.get("company_search_s", 0.5)))
        if only_found and not snips:
            return ""
        return company.block(snips, True)

    def _sheet(self):
        """0.10.0 (Meeting Sheet, phase 7): the call's Meeting Sheet next to its brief, or None (read each time: small)."""
        from .sheet.lookup import load_sheet_near
        try:
            return load_sheet_near(getattr(self.prompt, "_brief_path", None))
        except Exception:  # noqa: BLE001
            return None

    def _client_scope(self, sheet=None) -> Optional[dict]:
        """PB-70: the call's client scope. With a Meeting Sheet: what the preparation decided (an old sheet without
        client_scope, or "hide nothing", gives None). Without a sheet: decided from the project folder, the call's
        title and file (once per call); with no companies here only earlier sheets can back a client folder.
        None = nothing is hidden."""
        from . import client_scope as CS
        if sheet is None:
            sheet = self._sheet()
        if sheet is not None:
            return CS.from_sheet(sheet)
        key = (self.cfg.get("project_root"), self.cfg.get("title"), self.cfg.get("call_file"))
        if getattr(self, "_cscope_key", None) != key:
            try:
                self._cscope = CS.decide(str(key[0] or ""), str(key[1] or ""), [], str(key[2] or ""))
            except Exception:  # noqa: BLE001
                self._cscope = None
            self._cscope_key = key
        return self._cscope

    def _lookup_ok(self) -> bool:
        """0.10.0: something to search: a folder, or the call's Meeting Sheet."""
        return bool(self._search_roots()) or self._sheet() is not None

    def _call_prefix(self) -> str:
        """0.10.0 (Meeting Sheet, hardening): the name prefix of this call's own files (<base>.app.md, <base>.brief.md,
        <base>.sheet.json, ...), so the folder search never offers the call itself as a source."""
        name = Path(str(self.cfg.get("call_file") or "")).name
        for suf in (".app.md", ".md"):
            if name.endswith(suf):
                return name[: -len(suf)] + "."
        return (name + ".") if name else ""

    def _folder_index(self, roots: List[str]):
        """0.10.0 (Meeting Sheet, hardening): the folders' search index, built once in the background (call start or
        first question) and rebuilt lazily in the background when older than lookup_refresh_s (default 300 s); the
        current one answers meanwhile. None when off (cfg lookup_index false)."""
        from .sheet.lookup import FolderIndex, sheet_folder_roots
        # 0.10.0 (Meeting Sheet, folders): the sheet's folder sources are indexed in full (deep), next to the roots
        try:
            deep = sheet_folder_roots(self._sheet())
        except Exception:  # noqa: BLE001
            deep = []
        if (not roots and not deep) or self.cfg.get("lookup_index") is False:
            return None
        scope = self._client_scope()
        key = (tuple(str(r) for r in roots[:4]), self._call_prefix(), tuple(deep), (scope or {}).get("client"))
        with self._fidx_lock:
            cur = getattr(self, "_fidx", None)
            if cur is None or cur.key != key:
                cur = self._fidx = FolderIndex(roots[:4], exclude_prefix=key[1], deep=deep,
                                               ttl=float(self.cfg.get("lookup_refresh_s", 300)), scope=scope).start()
                self._fidx_next = None
            elif cur.stale() and getattr(self, "_fidx_next", None) is None:
                nxt = self._fidx_next = FolderIndex(roots[:4], exclude_prefix=key[1], ttl=cur.ttl, deep=deep,
                                                    scope=scope)

                def swap():
                    nxt.build()
                    with self._fidx_lock:
                        if self._fidx_next is nxt:
                            self._fidx, self._fidx_next = nxt, None
                threading.Thread(target=swap, name="pacenote-folder-index-refresh", daemon=True).start()
        return cur

    def prewarm_lookup(self) -> None:
        """0.10.0 (Meeting Sheet, hardening): start reading the folders at call start, so the first HELP NOW is fast."""
        try:
            self._folder_index(self._search_roots())
        except Exception:  # noqa: BLE001
            pass
        self._memory()          # PB-54 G4: the call's project memory snapshot, loaded in the background

    # ---------- PB-54 GraphRAG G4: project memory during the call (docs/specs/PB-54-g4-live.md) ----------
    _MEM_LOCK = threading.Lock()
    MEMORY_HEAD = ("PROJECT MEMORY (prepared for this call from the project's calls, notes and files; each item "
                   "with its source and date; newest facts win, a proposal is not a decision):\n")

    def _memory(self):
        """The call's evidence.live.LiveMemory, or None (flag evidence_store off, or no project uid from the app).
        Built once, its snapshot loaded in a background thread; with the flag off nothing of the store is imported."""
        with self._MEM_LOCK:
            if "_mem" in self.__dict__:
                return self._mem
            self._mem = None
            from . import evidence as EVF           # the flag only (json, os)
            if not (EVF.enabled(self.cfg) and isinstance(self.cfg.get("evidence"), dict)):
                return None
            try:
                from .evidence.live import LiveMemory
                sheet = self._sheet()
                self._mem = LiveMemory.for_call(self.cfg, getattr(self.prompt, "_brief_path", None),
                                                self._client_scope(sheet), self._call_prefix(),
                                                sheet_id=str((sheet or {}).get("id") or ""))
            except Exception:  # noqa: BLE001  (the call runs as without project memory)
                self._mem = None
            if self._mem is not None:
                threading.Thread(target=self._mem.load, name="pacenote-memory-load", daemon=True).start()
            return self._mem

    def _memory_passages(self, q: str, span: Optional[dict] = None) -> List[dict]:
        """HELP NOW and typed questions: the snapshot items that match (memory only, no file, store or model), or a
        finished background search of the same question. Nothing matched: the store is searched in a background
        thread (an unexpected topic); its items reach the deep lookup and a repeat of the question."""
        mem = self._memory()
        live = self._server_live()
        if (mem is None and live is None) or not (q or "").strip():
            return []
        got = (mem.passages(q) or mem.cached(q)) if mem is not None else []
        if not got and mem is not None:
            self._memory_search_later(mem, q)
        if not got and live is not None:
            got = self._server_live_cached(q)     # PB-280: an earlier uncovered question, answered in time
            if not got:
                self._server_live_later(live, q)
        if span is not None:
            span["memory_items"] = len(got)
        return got

    # ---------- PB-280 (SX3 F2): the uncovered question asks the server (spec 5.3, mode live, 800 ms) ----------
    def _server_live(self):
        """livetips_m0.sx3.live_retrieve.LiveRetrieve, or None. The app gives the child the server address, the
        organization, the project and the token by environment only when the flag is on, the project is M2 or M3 and the
        person is signed in; without them nothing of the sx3 package is imported and no request is made."""
        with self._MEM_LOCK:
            if "_srv_live" in self.__dict__:
                return self._srv_live
            self._srv_live, self._srv_cache = None, {}
            if not os.environ.get("PACENOTE_LIVE_TOKEN"):
                return None
            try:
                from .sx3.live_retrieve import LiveRetrieve
                self._srv_live = LiveRetrieve.from_env()       # the timing log folder comes from PACENOTE_LIVE_LOG
            except Exception:  # noqa: BLE001  (the call runs on the local material)
                self._srv_live = None
            return self._srv_live

    @staticmethod
    def _srv_key(q: str) -> str:
        return " ".join((q or "").lower().split())[:300]

    def _server_live_cached(self, q: str) -> List[dict]:
        with self._MEM_LOCK:
            return list(getattr(self, "_srv_cache", {}).get(self._srv_key(q)) or [])

    def _server_live_now(self, live, q: str) -> List[dict]:
        """One bounded request (never raises); the answer is kept for a repeat of the question."""
        try:
            items = live.query(q)
        except Exception:  # noqa: BLE001
            items = []
        if items:
            with self._MEM_LOCK:
                cache = self._srv_cache
                if len(cache) >= 32:
                    cache.pop(next(iter(cache)))
                cache[self._srv_key(q)] = items
        return items

    def _server_live_later(self, live, q: str) -> None:
        with self._MEM_LOCK:
            if getattr(self, "_srv_busy", 0) >= 1:
                return
            self._srv_busy = 1

        def run():
            try:
                self._server_live_now(live, q)
            finally:
                with self._MEM_LOCK:
                    self._srv_busy = 0
        threading.Thread(target=run, name="pacenote-server-live", daemon=True).start()

    def _memory_search_later(self, mem, q: str) -> None:
        with self._MEM_LOCK:
            if getattr(self, "_mem_searching", 0) >= 1:
                return
            self._mem_searching = 1

        def run():
            try:
                mem.search(q)
            finally:
                with self._MEM_LOCK:
                    self._mem_searching = 0
        threading.Thread(target=run, name="pacenote-memory-search", daemon=True).start()

    def _memory_block(self, q: str, span: Optional[dict] = None) -> str:
        snips = self._memory_passages(q, span)
        return ("\n\n" + self.MEMORY_HEAD + passages(snips)) if snips else ""

    def _deep_snippets(self, question: str) -> List[dict]:
        """The deep lookup's passages (a background thread): the folders' as before, with project memory first when
        it is on (the snapshot, else the store's search(mode="live"), which takes as long as its queries here)."""
        snips = self._project_snippets(question, budget_chars=36000, k=10, max_s=3.0)
        mem = self._memory()
        live = self._server_live()
        if mem is None and live is None:
            return snips
        try:
            extra = (mem.passages(question) or mem.cached(question) or mem.search(question)) if mem is not None else []
        except Exception:  # noqa: BLE001
            extra = []
        if not extra and not snips and live is not None:     # PB-280: nothing local covers it: the server, 800 ms at most
            extra = self._server_live_cached(question) or self._server_live_now(live, question)
        extra = self._no_contested(extra)     # PB-251 r1: project memory may hold the contested claim too
        seen = {(x.get("src"), (x.get("text") or "")[:60]) for x in snips}
        return [x for x in extra if (x.get("src"), (x.get("text") or "")[:60]) not in seen] + snips

    def _no_contested(self, snips: List[dict]) -> List[dict]:
        """PB-251: search passages without a contested claim (livetips_m0.contested.drop_snippets)."""
        ents = list(getattr(self, "contested", None) or [])
        return contested.drop_snippets(list(snips or []), ents, _contested_cfg_of(self)) if ents and snips else snips

    def _project_snippets(self, text: str, budget_chars: int = 14000, k: int = 6, max_s: Optional[float] = None) -> List[dict]:
        roots, lt = self._search_roots(), self.cfg.get("lt_cmd")
        sheet = self._sheet()
        if not roots and not sheet:
            return []
        qs = self._find_queries(text)
        # 0.10.0 (Meeting Sheet, phase 7, PM 12.11: "it must work, do not tie it to Claude"): the shared search here on
        # the Mac (sheet facts with their source numbers, the sheet's files, the folders; no Ollama, no lt needed)
        # first; the semantic index (lt search) adds what it finds when it is there.
        # 0.10.0 (Meeting Sheet, hardening): HELP NOW and typed questions must not be slower than 0.9.7: the folders
        # come from the background index (FolderIndex), the whole search has lookup_max_s (default 1 s), and it runs
        # next to the lt search instead of before it.
        from concurrent.futures import ThreadPoolExecutor as _TP
        budget_s = float(max_s if max_s is not None else self.cfg.get("lookup_max_s", 1.0))
        scope = self._client_scope(sheet)       # PB-70: another client's passages never reach the answer

        def own_search() -> List[dict]:
            try:
                from .sheet import lookup
                fidx = self._folder_index(roots)
                return lookup.snippets(text, sheet=sheet, roots=roots[:4], k=max(k, 6), queries=qs[1:],
                                       budget_chars=budget_chars, max_seconds=budget_s,
                                       exclude_prefix=self._call_prefix(), index=fidx, scope=scope)
            except Exception:  # noqa: BLE001  (the index search below still runs)
                return []
        own_ex = _TP(max_workers=1)
        own_f = own_ex.submit(own_search)
        idx: List[dict] = []
        if roots and lt:
            from .context import index_snippets
            jobs = [(q, r) for r in roots[:4] for q in qs]
            with _TP(max_workers=min(12, len(jobs)) or 1) as ex:      # parallel, one overall wait (QA: up to 100 s in a row)
                results = list(ex.map(lambda j: index_snippets(lt, Path(j[1]), j[0], k=k, timeout=15.0), jobs))
            hits = merge_hits(results)
            if scope:
                from . import client_scope as CS
                hits = [h for h in hits if CS.side(scope, h.get("path") or "") != "other"]
            idx = fit_snippets(hits, budget_chars, self._hit_text)
        try:
            own = own_f.result(timeout=budget_s + 1.0)
        except Exception:  # noqa: BLE001  (over the budget: the answer goes without the folders)
            own = []
        own_ex.shutdown(wait=False)
        # PB-251: never a contested Sheet fact, nor a sentence that restates it (the Mac search and the index alike)
        own, idx = self._no_contested(own), self._no_contested(idx)
        if not own:
            return idx
        out, used, seen = [], 0, set()
        own_files = {x.get("src") for x in own}
        idx = [x for x in idx if x.get("src") not in own_files]      # a file the shared search already gave
        for x in own[: max(4, k)] + idx + own[max(4, k):]:
            key = (x.get("src"), (x.get("text") or "")[:60])
            if key in seen or used + len(x.get("text") or "") > budget_chars:
                continue
            seen.add(key)
            used += len(x.get("text") or "")
            out.append({"src": x["src"], "date": x.get("date") or "", "text": x["text"]})
            if len(out) >= 10:
                break
        return out

    # ---------- the preparation's model for questions and the deep lookup (2026-11-06, owner) ----------
    FAST_PREP_ROUTES = ("api", "openai", "gemini")

    def _prep_route(self) -> str:
        routes = (self.cfg.get("ai") or {}).get("routes") or {}
        return routes.get("prep") or ""

    def _prep_provider(self):
        """The provider of the preparation job (Settings > AI), built once; None when the app did not send it."""
        if not hasattr(self, "_prepp"):
            self._prepp = None
            if self._prep_route():
                try:
                    from .routing import provider_from_cfg
                    from .secret_store import load_secret
                    self._prepp = provider_from_cfg(self.cfg, lambda n: load_secret(n, self.cfg.get("secrets_file")),
                                                    job="prep", env_route=False)
                except Exception:  # noqa: BLE001  (questions then stay on the tips model)
                    self._prepp = None
        return self._prepp

    def _deep_model(self) -> str:
        return self.cfg.get("deep_model_id") or "claude-sonnet-5-5"

    # ---------- ask threads (spec research/spec-pacenote-ask-threads.md, owner 07.12) ----------
    CLAUDE_FAMILY_IDS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}

    def _thread_route(self) -> Tuple[object, str, str, bool]:
        """(provider, model, route, model_fixed) of a thread's search: the way and model chosen for the preparation
        (Settings > AI > Preparation) on every way, never the hardcoded deep model. cfg thread_route / thread_model
        win; no preparation way known: the tips way and model (route "tips")."""
        ai = self.cfg.get("ai") or {}
        route = str(self.cfg.get("thread_route") or self._prep_route() or "")
        prov = None
        if route:
            prov = self._prep_provider() if route == self._prep_route() else self._route_provider(route)
        if route == "local" and prov is None:
            # PB-318 privacy: a local way that could not be built never drops to the tips way (it may be an API);
            # no provider: the thread says it failed
            return None, self.models["tip"], "local", False
        if not route or prov is None:
            return self.provider, self.models["tip"], "tips", False
        model = str(self.cfg.get("thread_model") or "") or self._route_model(route)
        return prov, model, route, route == "codex"     # the ChatGPT account (Codex) takes no model choice

    def _route_model(self, route: str) -> str:
        """The model a way runs for the preparation job (Settings > AI > Preparation)."""
        ai = self.cfg.get("ai") or {}
        if route in ("api", "code"):
            from .routing import cc_model
            alias = str((ai.get("claude_models") or {}).get("prep") or "sonnet")
            return self.CLAUDE_FAMILY_IDS.get(cc_model(alias), alias)
        if route == "openai":
            from .openai_provider import job_model
            return job_model("prep", (ai.get("openai_models") or {}).get("prep"))
        if route == "gemini":
            from .gemini_provider import job_model as gemini_job_model
            return gemini_job_model("prep", (ai.get("gemini_models") or {}).get("prep"))
        if route == "codex":
            from .codex_provider import MODEL as CODEX_MODEL
            return CODEX_MODEL
        return self.models["tip"]

    def _route_provider(self, route: str):
        """The provider of a way other than the preparation's (cfg thread_route), built once; None on failure."""
        cache = self.__dict__.setdefault("_thread_provs", {})
        if route not in cache:
            try:
                from .routing import provider_from_cfg
                from .secret_store import load_secret
                ai = dict(self.cfg.get("ai") or {})
                ai["routes"] = dict(ai.get("routes") or {}, prep=route)
                cache[route] = provider_from_cfg(dict(self.cfg, ai=ai), lambda n: load_secret(n, self.cfg.get("secrets_file")),
                                                 job="prep", env_route=False)
            except Exception:  # noqa: BLE001
                cache[route] = None
        return cache[route]

    def _thread_pool_get(self) -> ThreadPoolExecutor:
        with self.lock:
            if self._thread_pool is None:
                self._thread_pool = ThreadPoolExecutor(max_workers=int(self.cfg.get("thread_workers", 12)),
                                                       thread_name_prefix="thread")
            return self._thread_pool

    def threads_busy(self) -> bool:
        return any(not f.done() for f in list(self.thread_futures))

    def thread_state(self, tid: str) -> Optional[dict]:
        """A thread's current state: status, the one current answer (the final one, else None), the preliminary
        answer while no final one replaced it, and its steps."""
        with self.lock:
            st = self.threads.get(tid)
            if st is None:
                return None
            return {"status": st["status"], "answer": st.get("answer"), "preliminary": st.get("preliminary"),
                    "steps": [dict(s) for s in st["steps"]]}

    def _thread_event(self, tid: str, sid: str, event: str, **fields) -> None:
        row = {"schema_version": 1, "engine": "app", "kind": "thread", "thread": tid, "step": sid, "event": event,
               "at": s_to_hms(self.clock())}
        row.update({k: v for k, v in fields.items() if v not in ("", [], None)})
        if event in ("preliminary", "final"):
            self._contested_thread(row)       # PB-251 r1: a thread's answer never states a contested fact either
        self.out_threads.write(row)

    def _thread_status(self, tid: str, sid: str, status: str, **fields) -> None:
        with self.lock:
            if tid in self.threads:
                self.threads[tid]["status"] = status
        self._thread_event(tid, sid, "status", status=status, **fields)

    def on_thread(self, sid: str, text: str, parent: Optional[str] = None) -> None:
        """A question typed in the Questions tab (inbox kind "thread"). sid: this step's id; parent: the thread it
        follows up, else it starts its own thread (thread id = sid). The tips feed gets one thin thread_ref row per
        thread, never an answer card. The tips model's quick answer comes marked preliminary; the search always runs
        and its final answer replaces it."""
        usage.log("ask_typed")
        tid = parent if parent else sid
        now = self.clock()
        with self.lock:
            new = tid not in self.threads
            st = self.threads.setdefault(tid, {"status": "searching", "steps": [], "answer": None, "preliminary": None})
            step = {"id": sid, "q": text, "done": threading.Event(), "pre_done": threading.Event()}
            st["steps"].append(step)
            st["status"] = "searching"
        self._thread_event(tid, sid, "status", status="searching", q=text, parent=parent)
        if new:
            self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "thread_ref", "thread": tid, "q": text,
                                 "t": s_to_hms(now), "at": s_to_hms(now), "src": s_to_hms(now)})
        if self._budget_stops():
            step["pre_done"].set()
            step["done"].set()
            self._thread_status(tid, sid, "limit")
            return
        ctx = self._thread_context(tid, sid)
        pool = self._thread_pool_get()
        self.thread_futures.append(pool.submit(self._thread_quick, tid, step, text))
        self.thread_futures.append(pool.submit(self._thread_deep, tid, step, text, ctx))

    def _thread_quick(self, tid: str, step: dict, text: str) -> None:
        """The tips model's quick answer, shown as preliminary until the search answers (never after it)."""
        try:
            with self.lock:
                last = self.history[-1] if self.history else None
            line = last or Line(-1, s_to_hms(self.clock()), "them", "", None, "en", "")
            c = self._call("tip", line, self._ask_event(text))
            obj = first_json(c.text) if not c.error else None
            if not obj or obj.get("skip") or not str(obj.get("gist") or "").strip():
                return
            self._helper_lang(obj, True, q=text, items=True)
            with self.lock:
                if step["done"].is_set():
                    return                    # the final answer is already there: a late quick answer is dropped
                pre = {"gist": str(obj.get("gist") or ""), "phrase": str(obj.get("phrase") or ""),
                       "items": list(obj.get("items") or [])[:4], "model": c.model}
                step["preliminary"] = pre
                self.threads[tid]["preliminary"] = pre
                self._thread_event(tid, step["id"], "preliminary", preliminary=True, **pre)
        except Exception as e:  # noqa: BLE001  the search still answers
            self.out_llm.write({"at": s_to_hms(self.clock()), "role": "thread_quick_error", "error": type(e).__name__})
        finally:
            step["pre_done"].set()

    def _thread_deep(self, tid: str, step: dict, text: str, ctx: dict) -> None:
        from . import deep
        t0 = self.clock()
        res: dict = {}
        prov, model, route, fixed = self.provider, self.models["tip"], "tips", False
        switched_from = ""
        try:
            prov, model, route, fixed = self._thread_route()
            # the quick answer usually comes first: the search waits a little for it, so it can say what changed
            step["pre_done"].wait(float(self.cfg.get("thread_preliminary_wait_s", 8.0)))
            pre = step.get("preliminary")
            if pre:
                ctx = dict(ctx, preliminary=pre["gist"])
            res = self._thread_attempt(prov, model, route, text, ctx)
            # PB-318: a local way that is set but not running (a failed CONNECTION) tries the next way allowed in
            # Settings > AI (the PM's chain); never a way outside it, never the tips way
            if route == "local" and self._conn_failed(res):
                for r2 in self._thread_fallback_routes(prov, route):
                    if self.budget is not None and self.budget.state() == "hard" and r2 in self.FAST_PREP_ROUTES:
                        res = {"answered": False, "error": "limit", "cost_usd": 0.0, "billed_usd": 0.0}
                        continue                  # a plan way (code, codex) later in the chain costs nothing more
                    p2 = self._route_provider(r2)
                    if p2 is None:
                        continue
                    m2 = self._route_model(r2)
                    switched_from = switched_from or route
                    prov, model, route, fixed = p2, m2, r2, r2 == "codex"
                    res = self._thread_attempt(p2, m2, r2, text, ctx)
                    if not self._conn_failed(res):
                        break
        except Exception as e:  # noqa: BLE001
            res = {"error": type(e).__name__}
        # the agent's loop bills each turn as it ends (thread_agent.run, billed_usd); only the rest is added here
        rest = round(float(res.get("cost_usd") or 0.0) - float(res.get("billed_usd") or 0.0), 6)
        if self.budget and rest > 0:
            try:
                self.budget.add(rest)
            except OSError:               # an unwritable ledger never takes the PM's answer away
                pass
        done = self.clock()
        self.out_llm.write({"at": s_to_hms(done), "role": "thread_lookup", "q": text[:200], "secs": round(done - t0, 1),
                            "route": route, "model": model, "answered": res.get("answered"), "error": res.get("error"),
                            "cost_usd": res.get("cost_usd"), "tool_calls": res.get("tool_calls"),
                            "web_queries": res.get("web_queries")})
        sid = step["id"]
        clarify = [str(x) for x in (res.get("clarify") or []) if str(x).strip()][:3]
        with self.lock:
            step["done"].set()
            st = self.threads[tid]
            pre = step.get("preliminary")
            if res.get("error") == "limit" and not res.get("answered"):
                # the app's spend limit stopped the search midway: the PM sees the limit, not "not found"
                st["status"] = "limit"
                self._thread_event(tid, sid, "status", status="limit", route=route, model=model)
                return
            if clarify and not res.get("answered"):
                st["status"] = "clarify"
                self._thread_event(tid, sid, "clarify", options=clarify, route=route, model=model)
                self._thread_event(tid, sid, "status", status="clarify")
                return
            ans = {k: res.get(k) for k in ("short", "say", "details", "facts", "sources") if res.get(k)}
            ans["answered"] = res.get("answered") is True
            err = res.get("error")
            if err and not ans["answered"] and prepfail.no_ai(str(err), route):
                err = prepfail.NO_AI_CODE      # PB-430: the window says no AI is signed in; the raw text is in the row above
            fin = dict(ans, route=route, model=model, model_fixed=fixed or None, error=err,
                       switched_from=switched_from or None)
            if ans["answered"]:
                fin["replaces"] = "preliminary" if pre else None
                if pre and res.get("contradicts_preliminary") is True and ans.get("short"):
                    fin["changed"] = {"was": pre["gist"], "now": ans["short"]}
                st["preliminary"] = None
            step["answer"] = ans
            st["answer"] = ans
            # review PB-179 r3 (B1): a search that broke (an error, the server's files not reachable) is not "nothing
            # found": the PM must not read a failure as "the project has no answer"
            st["status"] = "found" if ans["answered"] else ("failed" if res.get("error") else "not_found")
            self._thread_event(tid, sid, "final", **fin)
            self._thread_event(tid, sid, "status", status=st["status"])

    def _thread_attempt(self, prov, model: str, route: str, text: str, ctx: dict) -> dict:
        """One search of a thread on one way: the agentic loop, then the passages lookup. Always a result dict."""
        from . import deep
        try:
            if not self._thread_files().available():
                # owner 07.12: the server is the source of truth and its files are not reachable: say so, never
                # answer from this Mac's copies instead
                return {"answered": False, "error": "server_sources_unavailable"}
            # B3: the agentic search (tools over the folders, the registers, the web) on the preparation's way;
            # a way with no tool loop, or a loop that failed (not the spend limit), falls back to the passages
            from . import thread_agent
            res = thread_agent.search(self, prov, model, route, text, ctx, self._lang_spec())
            if res is not None and res.get("error") and res.get("error") != "limit":
                spent = float(res.get("cost_usd") or 0.0)
                agent_error = str(res.get("error"))
                self.out_llm.write({"at": s_to_hms(self.clock()), "role": "thread_agent_failed", "q": text[:200],
                                    "route": route, "model": model, "error": res.get("error"), "cost_usd": spent})
                billed = float(res.get("billed_usd") or 0.0)
                if self.budget is not None and self.budget.state() == "hard" and (
                        route in self.FAST_PREP_ROUTES or (route == "tips" and self._budget_stops())):
                    # review PB-179 r2: the fallback is one more paid answer; over the limit the PM sees the limit
                    return {"answered": False, "error": "limit", "cost_usd": spent, "billed_usd": billed}
                res = dict(deep.thread_lookup(prov, model, text, ctx, self._lang_spec(),
                                              self._deep_snippets(text)) or {})
                res["cost_usd"] = float(res.get("cost_usd") or 0.0) + spent
                res["billed_usd"] = billed
                if not res.get("answered") and not res.get("error"):
                    # the passages alone said nothing, but the real search broke: that is a failure, not
                    # "not found" (review PB-179 r3, B1)
                    res["error"] = agent_error
                return res
            if res is None:
                res = deep.thread_lookup(prov, model, text, ctx, self._lang_spec(), self._deep_snippets(text)) or {}
            return res
        except Exception as e:  # noqa: BLE001
            return {"error": type(e).__name__}

    # PB-318: the error names of a failed CONNECTION (the server is not running or not reachable). A timeout, a
    # missing model or a broken answer is not one: those say the way is there but did not answer.
    CONN_ERRORS = ("urlerror", "connectionrefused", "connectionerror", "connectionreset", "connectionabort",
                   "remotedisconnected", "newconnectionerror", "maxretryerror")

    def _conn_failed(self, res) -> bool:
        err = str((res or {}).get("error") or "").lower().replace(" ", "")
        if (res or {}).get("answered") or not err:
            return False
        return any(err.startswith(n) for n in self.CONN_ERRORS)

    def _thread_fallback_routes(self, prov, route: str) -> list:
        """PB-318: the ways a thread's search may try after `route` failed to connect: the connected ways of the PM's
        chain (Settings > AI, same rules as the app's own jobs: routing.chain_order, job prep). No chain sent or
        auto off: none (fail closed, so a local-only project never reaches an API)."""
        from .routing import chain_from, chain_order
        ai = self.cfg.get("ai") or {}
        if not ai.get("auto", True):
            return []
        chain = chain_from(ai.get("chain")) if "chain" in ai else chain_from(os.environ.get("LT_AI_CHAIN"))
        if not chain:
            return []
        legs = getattr(prov, "legs", None)
        from .routing import ROUTES
        connected = {r for r, leg in legs.items() if leg is not None} if isinstance(legs, dict) else set(ROUTES)
        return [r for r in chain_order("prep", route, chain, connected, True)[1:] if r != "local"]

    def _thread_files(self):
        """B3: the files a thread may read: this Mac's project folder and added folders (client scope applied), or
        the server's project files when Settings make the server the source of truth (cfg sources_of_truth)."""
        from . import thread_files
        return thread_files.files_for(self.cfg, self._search_roots(), self._client_scope())

    def _thread_context(self, tid: str, sid: str) -> dict:
        """The last minutes of the call (cfg thread_context_s, 5 min), the brief, the Meeting Sheet, the agenda and
        the thread's earlier steps. Everything goes to the model as data inside tags (deep.thread_lookup)."""
        from .transcript import hms_to_s
        win = float(self.cfg.get("thread_context_s", 300))
        now = self.clock() % 86400
        with self.lock:
            hist = list(self.history)
            st = self.threads.get(tid) or {"steps": []}
            earlier = [{"q": s["q"], "answer": (s.get("answer") or {}).get("short")
                        or (s.get("preliminary") or {}).get("gist") or ""}
                       for s in st["steps"] if s["id"] != sid]
        lines = []
        for h in hist:
            try:
                age = (now - hms_to_s(h.t)) % 86400
            except (ValueError, AttributeError):
                continue
            if age <= win:
                lines.append("{}: {}".format(h.speaker, h.text))
        return {"transcript": lines[-80:], "brief": self._thread_brief(), "sheet": self._thread_sheet(),
                "agenda": self._thread_agenda(), "thread": earlier}

    def _thread_brief(self) -> str:
        p = getattr(self.prompt, "_brief_path", None)
        try:
            return Path(str(p)).read_text(encoding="utf-8")[:20000] if p and Path(str(p)).is_file() else ""
        except OSError:
            return ""

    def _thread_sheet(self) -> str:
        sheet = self._sheet()
        if not sheet:
            return ""
        try:
            from .sheet.derive import render_md
            return render_md(sheet)[:12000]
        except Exception:  # noqa: BLE001
            return json.dumps(sheet, ensure_ascii=False)[:12000]

    def _thread_agenda(self) -> List[str]:
        with self.lock:
            return list(getattr(self, "agenda_full", None) or [t for t, _ in self.agenda_items])

    def _economy(self) -> bool:
        """0.9.6 Б1: economy mode (the state/economy file, switched by hand, read on every question)."""
        from .agent import economy_on
        return economy_on(self.cfg)

    def _ask_on_prep(self) -> bool:
        """A typed question is answered by the preparation's model when that way answers in seconds (never in economy
        mode: the tips model then)."""
        return bool(self.cfg.get("ask_on_prep_model", True)) and self._prep_route() in self.FAST_PREP_ROUTES \
            and not self._economy() and self._prep_provider() is not None

    def _deep_via_claude_code(self) -> bool:
        """Claude Code reads the folders itself when the preparation runs on Claude (account or key); with no
        preparation way known (an older app, the skill) it follows the tips way as before."""
        from . import deep
        # 0.10.0 (Meeting Sheet, phase 7, PM 12.11): the search is ours on every way and the route's model answers;
        # Claude Code reading the folders itself only when switched on (deep_claude_code: true in the sidecar config).
        if not self.cfg.get("deep_claude_code", False):
            return False
        route = self._prep_route() or ((self.cfg.get("ai") or {}).get("routes") or {}).get("tips") or "api"
        return route in ("code", "api") and bool(deep.claude_path(self.cfg))

    def _open_question(self, line: Optional[Line]) -> str:
        """HELP NOW has no text: the last question of the other side (or the last line) is what to look up."""
        with self.lock:
            hist = list(self.history)[-6:]
        for h in reversed(hist):
            if h.speaker != "me" and "?" in (h.text or ""):
                return h.text
        return (hist[-1].text if hist else (line.text if line else "")) or ""

    def _run_find(self, text: str, line: Line, span: dict) -> None:
        span["tip_start"] = self.clock()
        snips = self._project_snippets(text)
        c = self._call("tip", line, find_event(text, snips))
        done = self.clock()
        obj = first_json(c.text) if not c.error else None
        if not obj or obj.get("skip"):
            obj = {"gist": "Search failed: " + c.error[:80]} if c.error else {}
        # PB-106 r3: "nothing found" is decided here, and the engine's own gist is in the tips language (before: the
        # English line on a Ukrainian window was rewritten into a quote of the question, the PM never saw "nothing found")
        none = not c.error and (not obj or "Nothing found" in str(obj.get("gist", "")))
        uk = self._ui_uk()
        if none and (uk or not obj.get("gist")):     # an English window keeps the model's own words
            obj["gist"] = "Нічого не знайдено в папці проєкту" if uk else "Nothing found in the project folder"
        elif c.error and uk:
            obj["gist"] = "Пошук не вдався, спробуй ще раз"       # the error itself stays in the timing row
        if not snips or none:
            self._start_deep(text, "ask")
        self._helper_lang(obj, True, q=text)                            # PB-106: the PM's own search
        item = find_item(obj, unique_sources(snips), text, span["src"], done, uk=uk)
        self.guard_phrase(item, span)          # PB-107: the PM's own search keeps its card, a breaking sentence goes
        self._contested_answer(item)           # PB-251 r6: the PM's own search keeps a gist, never the contested fact
        self._phrase_backstop(item)          # PB-106 r2: at the source, before tips, ask log and gate read it
        with self.lock:
            self.tips.append(item)
        item["_pm_ask"] = True                 # PB-250: the PM's own search; every call mode shows it
        self.out_tips.write(item)
        span.update({"outcome": "emitted", "emit_at": done, "tip_ms": c.ms(c.t_done), "error": c.error,
                     "find_snippets": len(snips)})
        self.out_timing.write(span)

    # Rewrite only on an edit verb next to the speech; show on "where / show (me) my speech ..." (QA 26.10).
    SPEECH_ASK = re.compile(r"(додай|добав|прибери|видали|зміни|переп[иі]ши|онови|скороти|встав|допиши|add|remove|change|rewrite|update|shorten|put)\b.{0,60}(спіч|speech|апдейт|update)"
                            r"|(спіч|speech|апдейт)\w*.{0,40}\b(додай|прибери|зміни|переп[иі]ши|онови|скороти|add|remove|change|rewrite|shorten)", re.I)
    SPEECH_SHOW = re.compile(r"^\W*(де|покажи|show|where|дай|відкрий|open)\b.{0,40}(спіч|speech|мій апдейт|my update)", re.I)

    def _emit_speech(self, obj: dict, note: str = "") -> dict:
        out = speech_out(obj, self.clock(), "🟢 Твій спіч" if self._ui_uk() else "🟢 Your speech", note or obj.get("note", ""))
        changed = [point_text(x) for x in (out.get("items") or [])] != self.speech_items
        self._remember_speech(out)
        if changed and self.situation:
            with self.lock:
                self.situation["speech_done"] = []      # numbers of the old points mean nothing now (QA 26.10)
        self.out_tips.write(out)
        return out

    def _run_speech_request(self, text: str, line: Line, span: dict) -> bool:
        """2026-10-26: "де мій спіч?" shows the speech; "додай X у спіч" rewrites it in place (one card)."""
        if self.speech_item and self.SPEECH_SHOW.search(text):
            self._emit_speech(self.speech_item)
            span.update({"outcome": "speech_shown"})
            self.out_timing.write(span)
            return True
        cur = self.speech_item or {}
        event = ("The PM asks about the speech (the PM's own update for this call): " + text + ". CURRENT SPEECH: " +
                 json.dumps({"gist": cur.get("gist", ""), "phrase": cur.get("phrase", ""), "items": cur.get("items", [])},
                            ensure_ascii=False) + ". Return the FULL updated speech as JSON {\"gist\": \"🟢 ...\", "
                 "\"phrase\": \"<opening sentence>\", \"items\": [{\"text\": \"<point, max 8 words>\", \"full\": \"<the full text to read aloud, "
                 "1-4 sentences>\"}, ...up to 12; a group name is a plain string], \"note\": \"<what changed>\"}: "
                 "apply the request, keep every point that was not asked to change, use only the brief, the fact book, "
                 "the cards, the project current state and the call. With no speech yet, build it from the brief.")
        c = self._call("tip", line, event)
        obj = first_json(c.text) if not c.error else None
        if not obj or not (obj.get("items") or obj.get("phrase")):
            return False
        self._emit_speech(obj, note=obj.get("note", ""))
        span.update({"outcome": "speech_updated", "tip_ms": c.ms(c.t_done)})
        self.out_timing.write(span)
        self.ask_log.append({"q": text, "a": "speech updated: " + str(obj.get("note", ""))[:120]})
        return True

    FIND_ASK = re.compile(r"\b(знайди|пошукай|шукай|де лежить|в якому файлі|у файлі|в папці|у папці|файл\w*|документ\w*|специфікац\w*|"
                          r"find|search|look up|which file|in the files?|in the folder|docs?|documents?|spec\w*)\b", re.I)

    def _run_request(self, kind: str, text: str, line: Line, span: dict) -> None:
        card_phrase = span.pop("_card_phrase", "")      # PB-119 r7: the card's answer, never in the timing row
        if kind == "ask" and self._about_speech(text):
            span["tip_start"] = self.clock()
            if self._run_speech_request(text, line, span):
                return
        # 2026-10-27 (owner): no separate folder button; a question about files or "find/search" goes to the folder search.
        if kind == "ask" and self.FIND_ASK.search(text):
            kind = "find"
        if kind == "find":
            self._run_find(text, line, span)
            return
        if kind == "ask" and WRAP_ASK.search(text) and (self.agenda_items or self.agenda_obtain):
            kind = "wrap"
        if kind == "wrap":
            self._run_wrap(line, span)
            return
        event = SOS_EVENT if kind == "sos" else self._ask_event(text, span)
        if kind == "sos":            # 2026-11-06 (owner): HELP NOW also gets the folders' passages for the open question
            q = self._open_question(line)
            snips = self._project_snippets(q, budget_chars=6000) if q.strip() else []
            if snips:
                event += "\n\nPASSAGES FROM THE PROJECT FOLDERS (search for the open question; newest facts win):\n" + passages(snips)
            event += self._memory_block(q, span)        # PB-54 G4: project memory, "" with the flag off
            cb = self._company_block(q)                 # PB-118 (SX9): the Company playbook before "no data"
            if cb:
                event += "\n\n" + cb
        event = self._sales_cards_first(kind, text) + event   # 0.8.7 (H4.5): answer cards first in sales mode
        span["tip_start"] = self.clock()
        strong = kind == "ask" and self._ask_on_prep()
        c = self._call("tip", line, event, provider=self._prep_provider(), model=self._deep_model()) if strong \
            else self._call("tip", line, event)
        if strong and c.error:       # the preparation's way is out: the tips model answers as before
            c = self._call("tip", line, event)
        if strong and not c.error:
            span["ask_model"] = "prep"
        done = self.clock()
        card_uid = span.get("card_uid") if kind == "sos" else None
        if card_uid:                 # PB-119 r6: after a card, a model with nothing better leaves the card as it is
            raw = first_json(c.text) if not c.error else None
            if not raw or raw.get("skip") or not_answered(raw):
                # no "No ready answer" over the card, but the deeper search starts as on main; its answer comes apart
                if self.cfg.get("deep_lookup", True) and self._lookup_ok():
                    want = str((raw or {}).get("search") or "").strip()
                    self._start_deep(want or text or (line.text if line else ""), kind)   # the query as on main
                    span["deep"] = True
                span.update({"outcome": "card_kept", "emit_at": done, "tip_ms": c.ms(c.t_done), "error": c.error})
                self.out_timing.write(span)
                return
        obj = self._request_answer(c, kind, text, line)
        self._helper_lang(obj, True, q=text if kind == "ask" else "", items=True)     # PB-106: the PM asked, never dropped
        item = request_item(obj, kind, text, span["src"], done, sources=getattr(self.prompt, "fact_sources", None))
        hold_uid = span.get("hold_uid") if kind == "sos" and not card_uid else None
        if card_uid:                 # PB-119 r6: the answer takes the card's place in the window, marked "updated"
            item.update({"uid": card_uid, "updated": True})
        elif hold_uid:               # PB-176: the answer takes the holding line's place (no "updated": it was no answer)
            item["uid"] = hold_uid
        said = bool(str(item.get("phrase") or "").strip())
        self.guard_phrase(item, span)          # PB-107: never held, only the sentence that breaks the brief goes
        self._contested_answer(item)           # PB-251 r1: the gist too, as the PM asked (never dropped)
        self._phrase_backstop(item)            # PB-106 r2: at the source, before tips, ask log and gate read it
        if card_uid and said and not str(item.get("phrase") or "").strip():
            # merge with PB-107: the guard cut the model's whole answer; the prepared card stays, no empty "updated"
            span.update({"outcome": "card_kept", "emit_at": done, "tip_ms": c.ms(c.t_done), "error": c.error})
            self.out_timing.write(span)
            return
        if card_uid and card_phrase and _same_text(item.get("phrase", ""), card_phrase):
            # review r7: the model gave the card's own answer back (it reads the cards first): no swap, no "updated";
            # r10: both compared after the brief guard, as the PM sees them
            span.update({"outcome": "card_kept", "same": True, "emit_at": done, "tip_ms": c.ms(c.t_done),
                         "error": c.error})
            self.out_timing.write(span)
            return
        if kind == "ask":
            self._log_ask(text, obj)
        # PB-105: a typed answer that says "searching" gets a uid (as the heard card has), so the search's answer that
        # says the opposite can take it away; request_item does not copy the mark
        if kind == "ask" and obj.pop("_searching", False) and self.topic_gate.enabled:
            item["uid"] = "r{}-{}".format(line.line_id, int(done * 1000) % 1000000)
        gone: List[str] = []
        with self.lock:
            if card_uid:
                self.tips[:] = [t for t in self.tips if t.get("uid") != card_uid]
                # r10: the card's topic record goes with it, so its answer words never count as said in the gate
                self.topic_gate.forget("_" + card_uid)
            self.tips.append(item)
            if kind in ("ask", "sos"):         # PB-105: never held, remembered for the automatic cards after it
                gone = self._topic_supersede(item, text or self._open_question(line), done)
        if kind != "wrap":
            item["_pm_ask"] = True             # PB-250: the PM asked; every call mode shows it
        self.out_tips.write(item)
        written = self.clock()
        if hold_uid:
            with self.lock:
                self._hold_open.discard(hold_uid)
        for uid in gone:
            if uid not in (card_uid, hold_uid):      # never the card or the holding line this answer just replaced
                self._retract(uid)
        span.update({"outcome": "emitted", "emit_at": done, "tip_ms": c.ms(c.t_done), "error": c.error})
        if kind == "sos":            # PB-119 (SX10): the answer's first text in the tips file, for latency_audit
            span.update({"route": span.get("route") or "model", "first_text_at": written})
            if span["route"] == "model":     # PB-176: how fast the model answers HELP NOW on this call (skip_under_s)
                self._sos_answer_s = written - float(span.get("available_at", written))
        self.out_timing.write(span)

    def wrap_event(self) -> str:
        st = agenda_mod.states(self.agenda_items, self.agenda_done, self.agenda_now, self.agenda_manual, self._raised_idx())
        full = self.agenda_full or [t for t, _ in self.agenda_items]
        ag = "\n".join("{}. [{}] {}".format(i, s, t) for i, (t, s) in enumerate(zip(full, st))) or "(none)"
        with self.lock:
            hist = list(self.history)
        lines = ["[{}] {}: {}".format(h.t, self.speakers.who(h), h.text) for h in hist if not is_backchannel(h.text)]
        text, cap = "\n".join(lines), int(self.cfg.get("wrap_transcript_chars", 60000))
        if len(text) > cap:
            text = "…\n" + text[-cap:]
        return (WRAP_EVENT + "\n\nAGENDA (number. [state] item):\n" + ag + "\n\nDECISIONS TO OBTAIN:\n"
                + (self.agenda_obtain or "(none in the brief)") + "\n\nWHOLE CALL TRANSCRIPT:\n" + text)

    def _run_wrap(self, line: Line, span: dict) -> None:
        with self.lock:
            self.last_wrap_at = self.clock()
        span["tip_start"] = self.clock()
        c = self._call("tip", line, self.wrap_event())
        done = self.clock()
        obj = first_json(c.text) if not c.error else None
        if not obj or obj.get("skip") or not obj.get("gist"):
            return
        self._helper_lang(obj, True)                                    # PB-106: a red wrap card
        item = request_item(obj, "wrap", "", span["src"], done, sources=getattr(self.prompt, "fact_sources", None))
        item.update(kind="tip", level="red", trigger="timer_checkpoint", uid="wrap" + span["src"].replace(":", ""))
        self.guard_phrase(item, span)          # PB-107: the open items stay, a sentence that breaks the brief goes
        self._contested_answer(item)           # PB-251 r6: what is still open, without the contested fact's sentence
        self._phrase_backstop(item)          # PB-106 r2: at the source, before tips, ask log and gate read it
        with self.lock:
            self.tips.append(item)
        self.out_tips.write(item)
        span.update({"outcome": "emitted", "emit_at": done, "route": "wrap", "error": c.error})
        self.out_timing.write(span)

    def _wrap_due(self, line: Line) -> bool:
        """Someone asks whether there is anything else, or the PM says he is done (once per WRAP_GAP_S)."""
        if not (self.agenda_items or self.agenda_obtain):
            return False
        rx = ANY_ELSE if line.speaker == "them" else WRAP_SAY
        if not rx.search(line.text or ""):
            return False
        with self.lock:
            first = self.history[0].t_s if self.history else line.t_s
        if line.t_s - first < WRAP_MIN_S:        # "anything else I'm forgetting?" 4 min in is about the item, not the end
            return False
        tc = getattr(self, "time_coach", None)
        if tc is not None and not tc.wrap_allowed(self.time_budget(), self._elapsed()):
            return False                         # PB-253-C: not before 85 % of a known budget, unless both said goodbye
        last = getattr(self, "last_wrap_at", None)
        return last is None or self.clock() - last >= WRAP_GAP_S

    # ---------- PB-253-C: the real time budget (logic in livetips_m0/time_budget.py) ----------
    def _elapsed(self, now: Optional[float] = None) -> float:
        now = self.clock() if now is None else now
        return max(0.0, now - getattr(self, "t_started", now)) + float(getattr(self, "prior_seconds", 0.0) or 0.0)

    def time_budget(self, now: Optional[float] = None) -> "time_budget.Budget":
        return self.time_coach.resolve(self.time_coach.sheet(self._sheet, self.clock() if now is None else now))

    def time_status(self, now: Optional[float] = None) -> dict:
        """minutes_left, budget_min and budget_from for the window (on the situation record)."""
        if getattr(self, "time_coach", None) is None:
            return {}
        return self.time_coach.status(self.time_budget(now), self._elapsed(now))

    def _hear_time(self, line: Line, now: float) -> None:
        if getattr(self, "time_coach", None) is None or line.line_id <= getattr(self, "context_until", -1):   # PB-130: an earlier part's line is context only
            return
        side = "me" if line.speaker == "me" or self.speakers.side(line) == "team" else "them"   # a teammate is our side
        try:
            line_s = line.t_s
        except Exception:  # noqa: BLE001
            line_s = None
        what = self.time_coach.hear(line.text, side, line_s, self._elapsed(now))
        if what:
            b = self.time_budget(now)
            self.out_timing.write({"line_id": line.line_id, "src": line.t, "outcome": "time_budget", "why": what,
                                   "budget_min": b.minutes, "budget_from": b.source})

    def _time_card(self, now: float) -> None:
        """Once a call, at 60-70 % of a known budget: the goals and agenda items still without an owner or a date."""
        tc = getattr(self, "time_coach", None)
        if tc is None or tc.card_done or self.paused:
            return
        b, elapsed = self.time_budget(now), self._elapsed(now)
        if not tc.ask_due(b, elapsed) or self._budget_stops() or self.tips_off():
            return
        tc.card_done = True
        if meeting_role(self.meta()):         # an interview call (any role) keeps its own cards, as _goal_card
            return
        st = agenda_mod.states(self.agenda_items, self.agenda_done, self.agenda_now, self.agenda_manual, self._raised_idx())
        full = self.agenda_full or [t for t, _ in self.agenda_items]
        gaps = time_budget.missing(time_budget.goals(zip(full, st), tc.sheet(self._sheet, now)),
                                   time_budget.promises(self.situation))
        t = s_to_hms(now)
        self.out_timing.write({"src": t, "outcome": "time_owner_date", "n": len(gaps), "budget_min": b.minutes,
                               "budget_from": b.source, "emit_at": now})
        if not gaps:
            return
        txt = time_budget.card_texts(gaps, self._ui_uk(), self._say_lang() == "uk")
        item = {"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "trigger": "timer_checkpoint",
                "uid": time_budget.CARD_UID, "src": t, "t": t, "at": t, "gist": txt["gist"], "items": txt["items"],
                "phrase": txt["phrase"], "note": "час дзвінка" if self._ui_uk() else "call time"}
        self.guard_phrase(item)               # PB-107: a sentence that breaks the brief goes, as in _run_wrap
        self._contested_answer(item)          # PB-251: agenda text that restates a contested fact
        self._phrase_backstop(item)
        with self.lock:
            self.tips.append(dict(item, _at=now))
        self.out_tips.write(item)

    def _closing_card(self, now: float) -> None:
        """PB-252 (owner 15.12): once a call, 5 minutes before the end of a known budget or when both sides say goodbye
        (the first goodbye when the budget is a guess; never in the first 10 minutes): our promises with their dates, theirs, and the agenda items and best outcome points of
        the Sheet not covered yet. From the call picture, no model call."""
        tc = getattr(self, "time_coach", None)
        if tc is None or getattr(self, "_closing_done", False) or self.paused:
            return
        b, elapsed = self.time_budget(now), self._elapsed(now)
        due = b.known and b.total_s - elapsed <= time_budget.CLOSING_BEFORE_S
        if b.known:   # review r1: one "see you at the demo" mid-call is no end; with a known end both sides say goodbye
            bye = tc.both_said_bye(elapsed) and min(tc.bye_at.values()) >= time_budget.CLOSING_MIN_S
        else:         # a recent goodbye after 10 minutes, never one 4 minutes in
            bye = any(at >= time_budget.CLOSING_MIN_S and elapsed - at <= time_budget.GOODBYE_RECENT_S
                      for at in tc.bye_at.values())
        if not (due or bye) or elapsed < time_budget.CLOSING_MIN_S or self._budget_stops() or self.tips_off():
            return
        if meeting_role(self.meta()):         # an interview call (any role) keeps its own cards, as _time_card
            self._closing_done = True
            return
        st = agenda_mod.states(self.agenda_items, self.agenda_done, self.agenda_now, self.agenda_manual, self._raised_idx())
        full = self.agenda_full or [t for t, _ in self.agenda_items]
        uk = self._ui_uk()
        txt = time_budget.closing_texts(self.situation, zip(full, st), tc.sheet(self._sheet, now), uk)
        t = s_to_hms(now)
        if not txt["items"]:      # review r1: nothing to list yet, the card waits (logged once), it is not spent
            if not getattr(self, "_closing_empty_logged", False):
                self._closing_empty_logged = True
                self.out_timing.write({"src": t, "outcome": "closing_card_empty", "why": "time" if due else "bye",
                                       "budget_min": b.minutes, "budget_from": b.source, "emit_at": now})
            return
        self._closing_done = True
        self.out_timing.write({"src": t, "outcome": "closing_card", "n": len(txt["items"]), "why": "time" if due else "bye",
                               "budget_min": b.minutes, "budget_from": b.source, "emit_at": now})
        item = {"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "trigger": "timer_checkpoint",
                "uid": time_budget.CLOSING_UID, "src": t, "t": t, "at": t, "gist": txt["gist"], "items": txt["items"],
                "note": "з картини дзвінка, без перевірки" if uk else "from the call picture, unchecked"}
        self._contested_answer(item)          # PB-251: an item that restates a contested fact
        with self.lock:
            self.tips.append(dict(item, _at=now))
        self.out_tips.write(item)

    def _sales_cards_first(self, kind: str, text: str) -> str:
        """0.8.7 (H4.5, rules/sales.yaml > ask_order): in sales mode an ask or HELP NOW sees the matching answer
        cards before the brief and the project memory; HELP NOW matches the last lines of the call."""
        sales = getattr(self, "sales", None)
        if sales is None or not sales.cards or kind not in ("ask", "sos"):
            return ""
        from .sales import cards_block
        q = text
        if kind == "sos" or not q.strip():
            with self.lock:
                q = " ".join(ln.text for ln in list(self.history)[-6:])
        return cards_block(q, sales.cards)

    def _about_speech(self, text: str) -> bool:
        return bool(self.SPEECH_ASK.search(text) or (self.speech_item and self.SPEECH_SHOW.search(text)))

    def _ask_event(self, text: str, span: Optional[dict] = None) -> str:
        hist = ""
        if self.ask_log:
            hist = " Earlier asks in this call (the PM may refer to them, e.g. 'more detail', 'and the other one'): " + \
                   " | ".join("Q: {} A: {}".format(x["q"], x["a"]) for x in self.ask_log[-5:]) + "."
        event = "The PM typed a question in the tips window: " + text + "." + hist + " Answer it like a short chat reply (gist = the answer in a few words, items = details when asked for detail). Everything in the brief counts (the PM's speech, open questions, blocks), as do the fact book, the cards, the project current state, the call situation and the transcript. Never answer 'no answer' to a follow-up of an earlier answer: build on it. Skip only if nothing in the context answers it, then say so in the gist."
        # 2026-10-27 (owner): without a preparation the brief is empty; the project folder still holds the answer.
        snips = self._project_snippets(text, budget_chars=9000)
        if snips:
            event += "\n\nPASSAGES FROM THE PROJECT FOLDER (search for this question; newest facts win):\n" + passages(snips)
        event += self._memory_block(text, span)         # PB-54 G4: project memory, "" with the flag off
        cb = self._company_block(text)                  # PB-118 (SX9): the Company playbook, its own block
        if cb:
            event += "\n\n" + cb
        return event + ASK_TAIL

    def _request_answer(self, c, kind: str, text: str, line: Line) -> dict:
        """The model's answer to an ask or HELP NOW; never empty: a bridge phrase and a deeper search when it has none."""
        obj = first_json(c.text) if not c.error else None
        unanswered = not_answered(obj) or (kind == "ask" and obj.get("answered") is not True)   # 2026-11-06: a typed question without "answered": true digs
        uk = self._ui_uk()
        if not obj or obj.get("skip"):
            from . import company
            obj = no_ready_answer(kind, uk, self.cfg.get("deep_lookup", True) and self._lookup_ok(),
                                  say_uk=self._say_lang(line) == "uk",
                                  playbook=bool(company.playbook_dir(self.cfg)) and not c.error)
        # 2026-11-10 (owner, MinuteDesk KT #2): the model decides whether the project must be searched and for what
        # ("search"), from the moment and the PM's intent; no rule on the PM's words. Answered but with a search: the
        # search runs quietly and its card comes only when it found something.
        want = str(obj.get("search") or "").strip() if isinstance(obj, dict) else ""
        query = (text + " | " + want) if want and text else (want or text or (line.text if line else ""))
        if unanswered and kind in ("ask", "sos") and self.cfg.get("deep_lookup", True) and self._lookup_ok():
            self._start_deep(query, kind)
            obj["note"] = with_deep_note(obj.get("note"), uk, fast=self.agent_fast())
            obj["_searching"] = True          # PB-105: its search's answer may take this card away (_run_request)
        elif want and kind == "ask" and self.cfg.get("deep_lookup", True) and self._lookup_ok():
            # PB-105 (review round 10): still the answer to the PM's typed question: never held, it takes away the
            # quick answer it contradicts, so the quick answer gets a uid too (without the "searching" note)
            self._start_deep(query, "quiet", typed=True)
            obj["_searching"] = True
        obj.pop("search", None)
        return obj

    # ---------- deep lookup with Claude Code (2026-10-27) ----------
    # ---------- 0.10.0 co-driver (owner 2026-11-12, livetips_m0.codriver) ----------
    def _quick_passages(self, text: str, budget_chars: int = 6000) -> str:
        """The shared search here on the Mac (sheet facts, the sheet's files, the folders' index) within ~1 s; no lt,
        no model. Text for the tip's PROJECT PASSAGES, or ""."""
        roots = self._search_roots()
        sheet = self._sheet()
        if not roots and sheet is None:
            return ""
        try:
            from .sheet import lookup
            snips = lookup.snippets(text, sheet=sheet, roots=roots[:4], k=6, queries=self._find_queries(text)[1:],
                                    budget_chars=budget_chars, max_seconds=float(self.cfg.get("codriver_search_s", 1.0)),
                                    exclude_prefix=self._call_prefix(), index=self._folder_index(roots),
                                    scope=self._client_scope(sheet))
        except Exception:  # noqa: BLE001
            return ""
        return codriver.passages_text(self._no_contested(snips), budget_chars)   # PB-251

    def _codriver_gate(self, line: Line, span: dict, obj: dict) -> Optional[str]:
        """question_any: every real question of the others, with passages; reflect: at most one per
        codriver_reflect_gap_s (90 s), never twice on one topic in 10 minutes."""
        trig = obj.get("trigger")
        now = self.clock()
        who = self.speakers.who(line)
        if trig == "reflect":
            topic = str(obj.get("topic") or "")
            with self.lock:
                if self.cd_reflect_at is not None and now - self.cd_reflect_at < float(self.cfg.get("codriver_reflect_gap_s", 90)) * self.freq_k:
                    return "reflect_gap"
                if topic and any(jaccard(topic, t) >= self.topic_sim for t in self.cd_reflect_topics[-5:]):
                    return "reflect_same_topic"
                self.cd_reflect_at = now
                self.cd_reflect_topics.append(topic)
            span["event"] = codriver.event_for("reflect", who=who, lang=self._tips_name())
            return None
        text = " ".join(h.text for h in self._after_tail(line))
        span["event"] = codriver.event_for("question_any", who=who, passages=self._quick_passages(text), lang=self._tips_name())
        cb = self._company_block(text)                  # PB-118 (SX9): auto tips look in the Company playbook too
        if cb:
            span["event"] += "\n\n" + cb
        span["rate_exempt"] = True
        return None

    def _after_tail(self, line: Line) -> List[Line]:
        """The question line with the two lines before it (a question often spans two ASR lines)."""
        with self.lock:
            hist = [h for h in self.history if h.line_id <= line.line_id]
        return hist[-3:]

    def _heard(self, obj: dict, span: dict, line: Optional[Line] = None) -> None:
        """A real question the context does not answer: a card at once, then the search's answer (found or not)."""
        q = codriver.heard_text(obj.get("heard"))
        now = self.clock()
        if not codriver.looks_like_question(q):       # Z3 (2026-11-14): never a heard card for a statement
            span["heard"] = "not_question"
            return
        q = self._as_said(q, line)                    # PB-169: the question as it was said, not a translation of it
        if not tip_filter.work_question(q):            # PB-248: no project search for a greeting or small talk
            span["heard"] = "not_work_question"
            return
        # PB-248: the name comes from the speaker map (the voice that asked), "the client" when it has none
        known = self.speakers.name(line.t, line.stag) if line is not None and line.speaker != "me" else None
        obj = dict(obj, heard=q, who=tip_filter.who_label(known or "", [known] if known else [], self._ui_uk()))
        asked = line.text if line is not None else q
        uid = "h{}-{}".format(span.get("line_id", 0), int(now * 1000) % 1000000)
        ours = line is not None and self.speakers.side(line) == "team"
        with self.diet_lock, self.lock:
            if any(codriver.same_question(q, x) and now - at < 240 for x, at in self.cd_heard):
                span["heard"] = "dup"
                return
            # one search at a time per 20 s: two halves of one question gave two cards 7 s apart (replay 12.11)
            if self.cd_heard and now - self.cd_heard[-1][1] < float(self.cfg.get("codriver_heard_gap_s", 20)):
                span["heard"] = "gap"
                return
            # PB-105: a question on a topic answered on screen a moment ago gets no card and no search
            # a heard card is a question (looks_like_question above); one to the PM may still reopen a covered topic
            hist = getattr(self, "sit_topics", None) or []
            why, rep = (None, False) if meeting_role(self.meta()) else self.topic_gate.judge(
                {"q": q}, asked, now, uid, ours=ours, direct=bool(span.get("to_pm")), question=True,
                now_topic=hist[-1][1] if hist else "")
            if why:
                span["heard"] = why
                return
            self.cd_heard.append((q, now))
            # theirs: a teammate's answer aloud covers a topic the other side opened with a heard card (review r5)
            self.topic_gate.record({"kind": "answer", "q": q}, asked, now, uid, reask=rep,
                                   theirs=line is not None and not ours)
        uk = self._ui_uk()
        card = codriver.heard_card(obj, uid, str(span.get("src") or ""), s_to_hms(now), uk, self.agent_fast())
        with self.lock:
            self.tips.append(dict(card, _at=now))
        self.out_tips.write(card)
        span["heard"] = q[:200]
        want = str(obj.get("search") or "").strip()
        query = (q + " | " + want) if want else q
        with self.lock:
            self.__dict__.setdefault("cd_heard_uid", {})[query] = (uid, card.get("who", ""))
        self._start_deep(query, "heard")

    def _maybe_primer(self, sit: dict, line: Line) -> None:
        """Prompter: a topic card when the call moves to a new topic (called under self.lock)."""
        if not self.codriver or not self.cfg.get("codriver_primer", True) or self.presenting(self.clock()):
            return
        topic = str(sit.get("topic") or "").strip()
        now = self.clock()
        sim = lambda a, b: jaccard(a, b) >= self.topic_sim      # noqa: E731
        if not codriver.primer_due(topic, self.cd_primer_topics, self.cd_primer_at,
                                   now, float(self.cfg.get("codriver_primer_gap_s", 60)) * self.freq_k, sim):   # PB-121
            return
        # a card on this topic in the last minute already says it (replay 12.11: a primer next to a pushback tip)
        if any(t.get("_at", -1e9) >= now - 60 and sim(topic, str(t.get("topic") or "")) for t in self.tips):
            return
        prev = getattr(self, "_cd_topic_seen", "")
        self._cd_topic_seen = topic
        if not prev or not sim(prev, topic):
            return                             # a topic counts once it holds for two pictures in a row
        self.cd_primer_at = now
        self.cd_primer_topics.append(topic)
        span = {"line_id": line.line_id, "src": line.t, "speaker": line.speaker, "seg_end": line.seg_end,
                "written": line.written, "available_at": now, "route": "primer", "topic": topic,
                "context_revision": self.context_revision}
        self.futures.append(self.pool.submit(self._run_primer, line, topic, span))

    def _run_primer(self, line: Line, topic: str, span: dict) -> None:
        span["event"] = codriver.event_for("topic_primer", topic=topic, passages=self._quick_passages(topic),
                                           lang=self._tips_name())
        cb = self._company_block(topic, only_found=True)    # PB-118: a primer gets the playbook only when it holds the topic
        if cb:
            span["event"] += "\n\n" + cb
        span["rate_exempt"] = True
        self._run_tip(line, "topic_primer", span)

    def _start_deep(self, question: str, kind: str, auto: bool = False, typed: bool = False) -> None:
        if not self.cfg.get("deep_lookup", True) or not question.strip():
            return
        with self.lock:
            running = getattr(self, "deep_running", 0)
            done = getattr(self, "deep_count", 0)
            if running >= 2 or done >= int(self.cfg.get("deep_max_per_call", 12)):
                return
            self.deep_running = running + 1
            self.deep_count = done + 1
            tail = ["{}: {}".format(h.speaker, h.text) for h in list(self.history)[-8:]]
        threading.Thread(target=self._run_deep, args=(question, kind, tail, auto, typed), daemon=True).start()

    def _run_deep(self, question: str, kind: str, tail: List[str], auto: bool = False, typed: bool = False) -> None:
        """kind says how the answer is shown ("quiet": silent when not found); auto and typed say who asked: auto, a
        search the engine started for a question to the PM; typed, the quiet search the PM's typed question asked for."""
        from . import deep
        uk = self._ui_uk()
        t0 = self.clock()
        lang = self._lang_spec()                  # PB-106: the phrase in the call's output language
        try:
            res = None
            agent = self._call_agent()       # 0.9.6 (owner): one agent session for the call, behind a flag
            if agent is not None:
                res = agent.ask(question, tail, lang)
                if res.get("error"):         # the agent failed: the 0.9.5.4 lookup answers, the agent's spend still counts
                    if self.budget and res.get("cost_usd"):
                        self.budget.add(float(res["cost_usd"]))
                    self.out_llm.write({"at": s_to_hms(self.clock()), "role": "call_agent_error", "error": res.get("error"),
                                        "cost_usd": res.get("cost_usd")})
                    res = None
                else:
                    res["via"] = "agent"
            economy = self._economy()
            if res is not None:
                pass
            elif not self._lookup_ok() and not self._deep_via_claude_code():
                res = {"error": "no project folder for this call"}     # 0.10.0: nothing to search, no model call
            elif economy:
                # 0.9.6 Б1: Claude Code on the PM's Claude account (no key in the child); signed out or failed: the
                # folders are searched here and the tips model answers. 0.10.0: Claude Code only when switched on.
                use_cc = self.cfg.get("deep_claude_code", False) and deep.claude_path(self.cfg)
                res = deep.lookup(self.cfg, question, tail, lang, economy=True) if use_cc else {"error": "local"}
                if res.get("error"):
                    if use_cc:
                        self.out_llm.write({"at": s_to_hms(self.clock()), "role": "deep_account_error", "error": res.get("error"),
                                            "economy": True})
                    res = deep.local_lookup(self.provider, self.models["tip"], question, tail, lang,
                                            self._deep_snippets(question), passages)
            elif self._deep_via_claude_code():
                res = deep.lookup(self.cfg, question, tail, lang)
            else:     # 2026-11-06 (owner): every other way searches the folders here and asks the preparation's model
                prov = self._prep_provider()
                # 0.10.0: no preparation way known: the tips model answers (the deep model id may not be of this way)
                prov, model = (prov, self._deep_model()) if prov is not None else (self.provider, self.models["tip"])
                res = deep.local_lookup(prov, model, question, tail, lang,
                                        self._deep_snippets(question), passages)
        finally:
            with self.lock:
                self.deep_running = max(0, getattr(self, "deep_running", 1) - 1)
        if self.budget and res.get("cost_usd"):
            self.budget.add(float(res["cost_usd"]))
        done = self.clock()
        row = {"at": s_to_hms(done), "role": "deep_lookup", "q": question[:200], "secs": round(done - t0, 1),
               "answered": res.get("answered"), "error": res.get("error"), "cost_usd": res.get("cost_usd")}
        if res.get("via") == "agent":         # 0.9.6: the call agent answered (the golden rows stay as they were)
            row.update(via="agent", turns=res.get("turns"))
        if economy:
            row["economy"] = True
        self.out_llm.write(row)
        if kind == "quiet" and (res.get("error") or res.get("skipped") or res.get("answered") is not True):
            return                            # a search the model asked for on its own: "not found" stays silent
        if not res.get("error"):
            self._helper_lang(res, True, q=question.split(" | ")[0], items=True)    # PB-106: the model's text, not the engine's
        body = deep_item(res, uk)
        if kind == "heard":                   # 0.10.0 co-driver: the heard card gets its answer, found or not
            if res.get("error") or res.get("answered") is not True:
                # PB-248 (owner 11.12): never a "No direct answer in the project" card; the heard card goes away
                with self.lock:
                    uid, _ = self.__dict__.get("cd_heard_uid", {}).pop(question, ("", ""))
                if uid:
                    self._retract(uid)
                self.out_timing.write({"outcome": "search_error" if res.get("error") else "search_not_found",
                                       "route": "answer_heard", "emit_at": done})
                return
            body["trigger"] = "heard_answer"
            with self.lock:           # the answer takes the heard card's place in the window (same uid)
                uid, who = self.__dict__.get("cd_heard_uid", {}).pop(question, ("", ""))
                self.tips[:] = [t for t in self.tips if not (uid and t.get("uid") == uid)]
            body.update(uid=uid, who=who)
        out = {"schema_version": 1, "engine": "app", "t": s_to_hms(done), "src": s_to_hms(t0), "kind": "answer",
               "q": question.split(" | ")[0], "at": s_to_hms(done), **body}
        out = {k: v for k, v in out.items() if v not in ("", [], None)}
        self._phrase_backstop(out)             # PB-106 r2: at the source, before tips, ask log and gate read it
        # PB-105: auto, a search the engine started for a question to the PM, is gated like its own searches; the
        # search a typed question asked for answers the PM (never held, review round 10)
        if self._answer_held(out, question, "auto_ask" if auto else ("ask" if typed else kind), done):
            return
        if kind in ("ask", "quiet"):
            self._log_ask(question, out)
        with self.lock:
            self.tips.append(out)
        if typed or (kind in ("ask", "sos") and not auto):
            out["_pm_ask"] = True              # PB-250: the search the PM's own question started
        self.out_tips.write(out)

    # ---------- the call agent (0.9.6, owner 2026-11-06; livetips_m0.agent) ----------
    def _agent_caps(self):
        if not hasattr(self, "_acaps"):
            from .cost import ProviderCaps
            self._acaps = ProviderCaps.from_cfg(self.cfg)
        return self._acaps

    def _agent_key(self) -> str:
        try:
            from .secret_store import load_secret
            return load_secret(self.cfg.get("api_key_env", "CLAUDE_API"), self.cfg.get("secrets_file"))
        except KeyError:
            return ""

    def _call_agent(self):
        """The call's agent when it may answer now (flag on, not economy, SDK, key, Claude under its limit, the call's
        agent budget left, a folder to search); None sends the question to the 0.9.5.4 lookup. Built on first use."""
        from . import agent as agent_mod
        if not (self.cfg.get("agent") or {}).get("enabled") or not self._search_roots():
            return None
        why = agent_mod.why_not(self.cfg, "key" if getattr(self, "_agent_obj", None) else self._agent_key(), self._agent_caps())
        if why:
            if why != getattr(self, "_agent_why", None):
                self._agent_why = why
                self.out_llm.write({"at": s_to_hms(self.clock()), "role": "call_agent_off", "why": why})
            return None
        with self.lock:
            a = getattr(self, "_agent_obj", None)
            if a is None:
                state = (self.cfg.get("ai") or {}).get("state")
                a = agent_mod.CallAgent(self.cfg, self._agent_key(), AgentContext(self),
                                        state_dir=str(Path(state).parent) if state else None)
                self._agent_obj = a
        if a.refresh() or getattr(self, "_agent_eco", None) is None:     # 0.9.6 Б1: economy on or off, live
            if bool(a.a.get("economy")) != getattr(self, "_agent_eco", False):
                self.out_llm.write({"at": s_to_hms(self.clock()), "role": "call_agent_profile", "economy": bool(a.a.get("economy")),
                                    "model": a.a.get("model")})
            self._agent_eco = bool(a.a.get("economy"))
        if not a.call_budget_left():
            if getattr(self, "_agent_why", None) != "call_budget":
                self._agent_why = "call_budget"
                self.out_llm.write({"at": s_to_hms(self.clock()), "role": "call_agent_off", "why": "call_budget",
                                    "spent": round(a.spent, 4)})
            return None
        return a

    def agent_fast(self) -> bool:
        """The card's note promises seconds, not a minute, when the agent will answer."""
        try:
            return self._call_agent() is not None
        except Exception:  # noqa: BLE001
            return False

    # ---------- background searches of the call agent (0.9.6 point 2, owner 2026-11-06) ----------
    def _maybe_proactive(self, question: str, who: str = "") -> bool:
        """The other side asked the PM something the brief does not cover: a low-priority search by the call agent
        (flag agent.proactive). Skipped in economy mode, while a deep lookup runs, within proactive_gap_s of the last
        one, for a question already searched, and when the background share of the call is spent."""
        ac = (self.cfg.get("agent") or {})
        q = " ".join((question or "").split())
        if not ac.get("proactive") or not q or not self.cfg.get("deep_lookup", True):
            return False
        if self._economy():                   # 0.9.6 Б1: economy mode stops the background searches
            self.out_llm.write({"at": s_to_hms(self.clock()), "role": "proactive_skip", "why": "economy", "q": q[:120]})
            return False
        agent = self._call_agent()
        if agent is None:
            return False
        from .agent import agent_cfg
        a = agent_cfg(self.cfg)
        now = self.clock()

        def skip(why):
            self.out_llm.write({"at": s_to_hms(now), "role": "proactive_skip", "why": why, "q": q[:120]})
            return False
        key = q.lower()[:80]
        with self.lock:
            seen = self.__dict__.setdefault("_bg_seen", set())
            if key in seen:
                return False
            seen.add(key)
            if getattr(self, "deep_running", 0) > 0 or getattr(self, "_bg_running", False):
                return skip("busy")
            last = getattr(self, "_bg_last_at", None)
            if last is not None and now - last < float(a.get("proactive_gap_s") or 0):
                return skip("gap")
        if not agent.bg_budget_left():
            return skip("budget")
        if brief_covers(q, AgentContext(self).brief()):
            return skip("in_brief")
        with self.lock:
            self._bg_running = True
            self._bg_last_at = now
            tail = ["{}: {}".format(h.speaker, h.text) for h in list(self.history)[-8:]]
        threading.Thread(target=self._run_proactive, args=(agent, q, who, tail), daemon=True).start()
        return True

    def _run_proactive(self, agent, question: str, who: str, tail: List[str]) -> None:
        try:
            self._proactive_round(agent, question, who, tail)
        finally:
            with self.lock:
                self._bg_running = False

    def _proactive_round(self, agent, question: str, who: str, tail: List[str]) -> None:
        uk = self._ui_uk()
        t0 = self.clock()
        try:
            res = agent.ask(question, tail, self._lang_spec(), background=True, who=who)
        except Exception as e:  # noqa: BLE001
            res = {"error": "the call agent failed: " + type(e).__name__, "cost_usd": 0.0}
        if self.budget and res.get("cost_usd"):
            self.budget.add(float(res["cost_usd"]))
        done = self.clock()
        self.out_llm.write({"at": s_to_hms(done), "role": "proactive_lookup", "q": question[:200], "secs": round(done - t0, 1),
                            "answered": res.get("answered"), "error": res.get("error"), "skipped": res.get("skipped"),
                            "cost_usd": res.get("cost_usd"), "turns": res.get("turns")})
        # Quiet: a card only when the sources hold the answer (no "not found" noise during the call).
        if res.get("error") or res.get("skipped") or res.get("answered") is not True:
            return
        off = self._helper_lang(res, False, items=True)     # PB-106: a card nobody asked for, in the wrong language: not shown
        if off:
            self.out_timing.write({"outcome": "gist_language", "kind": "answer", "gist_lang": off, "q": question[:200],
                                   "emit_at": done})
            return
        out = {"schema_version": 1, "engine": "app", "t": s_to_hms(done), "src": s_to_hms(t0), "kind": "answer",
               "q": question, "who": who, "at": s_to_hms(done), "auto": True, **deep_item(res, uk)}
        out = {k: v for k, v in out.items() if v not in ("", [], None)}
        self._phrase_backstop(out)             # PB-106 r2: at the source, before tips and the gate read it
        if self._answer_held(out, question, "proactive", done):
            return
        with self.lock:
            self.tips.append(out)
        self.out_tips.write(out)

    def _topic_supersede(self, card: dict, question: str, now: float) -> List[str]:
        """PB-105, under self.lock: an answer to the PM's own question (typed, HELP NOW, the search for a typed one) is
        never held. It is remembered for the cards after it, and the cards of the last minute it says the opposite of
        are taken away (the uids to retract after the lock), so two contradicting cards are never on screen together.
        Not on an interview call (nothing is held or taken away there)."""
        c = dict(card, q=question)
        uid = str(card.get("uid") or "")
        if uid.startswith("sos"):
            # PB-119 review r8: a HELP NOW card and its update are kept as "_" rows, as main's HELP NOW rows without a
            # uid: a later answer that contradicts them never takes them away
            uid = "_" + uid
        self.topic_gate.record(c, question, now, uid)
        if meeting_role(self.meta()):
            return []
        return [s.uid for s in self.topic_gate.contradicted(c, now, uid, question) if not s.uid.startswith("_")]

    def _answer_held(self, out: dict, question: str, kind: str, now: float) -> bool:
        """PB-105 (rules/diet.yaml > topic_gate): True when a search's answer is not shown. The engine's own searches
        (quiet, proactive, auto_ask: the search a question to the PM starts by itself) pass the topic gate (with a
        number or a name the topic has not shown) and the contradiction check, and one shown on a topic already shown
        is one of its re-asks (as in the replay); the answer to a heard card only the contradiction check (the heard
        card passed the gate), and a held one takes its heard card away. The answer to a typed question and HELP NOW
        is never held: it takes away the cards it contradicts (_topic_supersede); the quiet search a typed question
        asked for comes here as "ask" (_run_deep typed)."""
        uid = str(out.get("uid") or "")
        gone: List[str] = []
        # PB-107: the brief's rules first; an answer keeps its gist (the answer itself) when its phrase goes
        self.guard_phrase(out)
        if kind in ("ask", "sos", "typed") or meeting_role(self.meta()):
            self._contested_answer(out)     # PB-251 r1: an answer the PM asked for keeps a gist, never the contested fact
        self._contested_scrub(out)          # PB-251: the answer without the items and sentences of a contested fact
        with self.diet_lock, self.lock:
            why, rep = None, False
            if meeting_role(self.meta()):       # an interview call: nothing is held (as its tips, _topic_judge)
                kind = "typed"
            searched = kind in ("quiet", "proactive", "auto_ask")
            # PB-251: an answer nobody typed whose gist is a contested fact is not shown (a typed one keeps its gist)
            if kind not in ("ask", "sos", "typed") and self._contested_gist(out):
                why = "contested_fact"
            elif searched:                      # no line of its own: shown when it brings a new number or name
                why, rep = self.topic_gate.judge(out, question, now, uid, searched=True)
            if not why and (searched or kind == "heard"):
                why = self.topic_gate.contradiction(out, now, uid, question)
            if not why and kind in ("ask", "sos"):
                gone = self._topic_supersede(out, question, now)
            elif not why:                       # a searched answer on a shown topic is one of its re-asks (replay too)
                self.topic_gate.record(out, question, now, uid, reask=rep)
        for u in gone:
            self._retract(u)
        if not why:
            return False
        self.out_timing.write({"outcome": why, "route": "answer_" + kind, "src": out.get("src"), "emit_at": now})
        if kind == "heard" and uid:
            self._retract(uid)
        return True

    def _log_ask(self, question: str, answer: dict) -> None:
        """Earlier asks go into the next ask's prompt ("more detail", "and the other one"). PB-106 r2: a phrase in
        the wrong language was never shown, so it is not remembered either."""
        phrase = str(answer.get("phrase", ""))
        if phrase and not phrase.startswith(say_lang.TEAM_MARK) and not self._say_ok(phrase, self._last_theirs()):
            phrase = ""
        self.ask_log.append({"q": question, "a": (str(answer.get("gist", "")) + " " + phrase)[:200]})

    # ---------- situation tracker (2026-10-26) ----------
    def _maybe_situation(self, line: Line, sig, now: float) -> None:
        if not self.sit_enabled:
            return
        # Backchannels remain in history for the next substantive update. Never suppress yes/no decisions.
        if line.text.strip().lower().strip(".,! …") in {"mhm", "mm-hmm", "uh-huh", "угу", "мгм", "ага"}:
            return
        strong = strong_line(line, sig)
        due, paced = self._sit_due(now, strong)
        if not due:
            with self.lock:                   # PB-174: tick() runs a strong one when it is due (see tick)
                self.sit_waiting = bool(self.sit_waiting) or strong
            return
        self._start_situation(now, paced)

    def _sit_due(self, now: float, strong: bool) -> tuple:
        """(due, paced): a picture round is due on the interval (paced), or 3 s after any round for a strong line.
        PB-174 round 1 review: a round started early by a strong line ("Does that sound right to everyone?"), also as
        a rerun after a busy round, no longer restarts the interval, so a weak ask said seconds after it is still due
        on the interval instead of waiting for the next line. At most one paced round per interval plus the strong
        ones, 3 s apart or more; never two at once (a due line during a round reruns after it)."""
        since = None if self.sit_last_at is None else now - self.sit_last_at
        if not self.cfg.get("situation_early_off_pace", True):      # the rule before PB-174: every round restarts it
            return situation_due(since, self.sit_interval, strong), True
        since_paced = None if self.sit_paced_at is None else now - self.sit_paced_at
        if since is None or situation_due(since_paced, self.sit_interval, False):
            return True, True
        return situation_due(since, self.sit_interval, strong), False

    def _start_situation(self, now: float, paced: bool = True) -> None:
        with self.lock:
            self.sit_waiting = None
            if self.sit_busy:
                self.sit_pending = True
                self.sit_pending_paced = self.sit_pending_paced or paced
                return
            self.sit_busy = True
            self.sit_last_at = now
            if paced:
                self.sit_paced_at = now
        self.futures.append(self.pool.submit(self._run_situation))

    def tick(self) -> None:
        """PB-174 (lag): called by the live loop and the replay every fraction of a second. A line that came before
        the picture's interval was over (an ask said 8 s after the last round) used to wait for the next line said
        after it, seconds later or never on a pause. Now a strong waiting line (a name, "you", a question) gets its
        round as soon as it is due, 3 s after the last round, and that round does not restart the interval. A weak
        line still waits for the next line (round 1 review: a timer that also fired on a weak line, "Okay, that makes
        sense to me.", took the interval just before an ask said seconds later, so the ask waited for the next
        interval: bench --dense p50 8 s to 13 s; firing only after a pause of a whole interval still cost 9 s / 16 s,
        because a line arrives only once it is said). Same limits: never two rounds at once."""
        self._time_card(self.clock())         # PB-253-C: the owner and date card at 60-70 % of the budget
        self._closing_card(self.clock())      # PB-252: the closing card 5 minutes before the end
        if not self.sit_enabled or not self.sit_waiting or self.sit_busy or not self.cfg.get("situation_tick", True):
            return
        if self.paused or self._budget_stops() or self.tips_off():
            return
        now = self.clock()
        due, paced = self._sit_due(now, True)
        if due:
            self._start_situation(now, paced)

    def _run_situation(self) -> None:
        try:
            self._situation_round()
        except Exception as e:  # noqa: BLE001  (the state is a helper; tips go on without it)
            self.out_timing.write({"outcome": "situation_error", "error": repr(e)[:200]})
        finally:
            self._situation_done()

    def _situation_done(self) -> None:
        with self.lock:
            self.sit_busy = False
            again, paced = self.sit_pending, self.sit_pending_paced
            self.sit_pending = self.sit_pending_paced = False
        if again:
            with self.lock:
                self.sit_waiting = None       # this round reads every new line, the waiting ones too
                self.sit_busy = True
                self.sit_last_at = self.clock()
                if paced:                     # PB-174: a rerun for a strong line only keeps the interval running
                    self.sit_paced_at = self.sit_last_at
            self.futures.append(self.pool.submit(self._run_situation))

    def _situation_round(self) -> None:
        with self.lock:
            hist = list(self.history)
            last_done = self.sit_last_line
            revision = self.context_revision
        new = [h for h in hist if h.line_id > last_done]
        if not new:
            return
        perf = {"sit_start": self.clock()}
        on_head = None
        if self.cfg.get("situation_stream_asks", True):
            # PB-174 (lag): the asks are the fifth key of the picture; the rest (actions, decisions, the sales blocks)
            # streams on for seconds. An ask's answer tip starts as soon as the asks are complete in the stream.
            on_head = functools.partial(self._early_asks, hist, new, revision, perf)
        self.sit_on_text = on_head        # one round at a time (sit_busy); _situation_ask keeps its two arguments
        try:
            obj = self._situation_ask([h for h in hist if h.line_id <= last_done][-12:], new)
        finally:
            self.sit_on_text = None
        perf.setdefault("sit_asks_at", self.clock())
        if revision != self.context_revision:
            return
        if not isinstance(obj, dict):
            return
        pm_words = sum(len(h.text.split()) for h in new if h.speaker == "me")
        self._apply_situation(obj, hist, new, pm_words, revision, perf)

    def _apply_situation(self, obj, hist, new, pm_words, revision, perf=None):
        # Revision check and every derived local write form one transaction. No model/network wait here.
        with self.lock:
            if revision != self.context_revision:
                return
            sit = next_situation(obj, self.situation or {}, pm_words, new[-1].t_s, self.cfg.get("ask_ttl_s", 360))
            self._publish_situation(sit, new[-1].line_id)
            self.sit_heads.clear()                      # the whole picture is in: tips read it, not a streamed head
            self._maybe_primer(sit, new[-1])
            self._asks_to_tips(sit, hist, dict(perf or {}, sit_early=False))
            self._agenda_from_model(obj)
            self._commitments_done(obj)
            self._contested_cards(obj)          # PB-251: before the risks, so a risk on a contested fact is held
            self._risk_cards(sit)
            self._conflict_cards(obj)

    def _early_asks(self, hist: List[Line], new: List[Line], revision: int, perf: dict, buf: str) -> None:
        """PB-174 (lag): the streamed picture's asks, once complete, go to their answer tips at once, by the same rules
        as the whole picture (_asks_to_tips: once per ask, the other side's line, not stale, not tipped); the whole
        picture later finds them taken. The tip's state reads this head (topic, owner, mine, open asks), as it would
        read the published picture."""
        if "sit_asks_at" in perf:
            return
        try:
            self._early_asks_now(hist, new, revision, perf, buf)
        except Exception as e:  # noqa: BLE001  (never into the provider's stream: the whole picture still comes)
            perf.setdefault("sit_asks_at", self.clock())
            self.out_timing.write({"outcome": "early_asks_error", "error": repr(e)[:200], "emit_at": self.clock()})

    def _early_asks_now(self, hist: List[Line], new: List[Line], revision: int, perf: dict, buf: str) -> None:
        head = streamed_head(buf)
        if head is None:
            return
        perf["sit_asks_at"] = self.clock()
        with self.lock:
            if revision != self.context_revision:
                return
            asks = fresh_asks(_dicts_with(head.get("asks"), "what", limit=6), new[-1].t_s, self.cfg.get("ask_ttl_s", 360))
            if not asks:
                return
            sit = dict(self.situation or {}, asks=asks)
            if "topic" in head:                         # the keys before the asks parsed: the head's own picture
                sit.update(topic=str(head.get("topic") or "")[:80], owner=str(head.get("owner") or "")[:40],
                           mine=bool(head.get("mine")))
            self.sit_heads.clear()                      # only the newest head is read (_sit_head); a failed picture
            self.sit_heads[new[-1].line_id] = (revision, self.mark_unheard(sit))   # leaves one, not one per round
            self._asks_to_tips({"asks": asks}, hist, dict(perf, sit_early=True))

    def _sit_head(self, line: Line) -> Optional[dict]:
        """The streamed picture a tip on this line reads while the whole one is still coming (PB-174), else None. A
        head of an earlier context (a correction, a new brief) is never read."""
        with self.lock:
            if not self.sit_heads:
                return None
            last = max(self.sit_heads)
            revision, sit = self.sit_heads[last]
            ok = revision == self.context_revision and last > self.sit_last_line and line.line_id <= last
            return sit if ok else None

    def _situation_ask(self, ctx: List[Line], new: List[Line]):
        """One model call for the picture of the call; returns its JSON (or None) and logs what it cost. The stream
        goes to sit_on_text (PB-174: the round's early asks)."""
        on_text = self.sit_on_text
        max_tokens = int(self.cfg.get("situation_max_tokens", 900))
        if any(_contested_pool_of(self)):
            # PB-251 r2: "contested" is the last key; on the 08.12 replay 5 of 59 pictures reached 900 tokens (8 of 60
            # over 900 with the raise, max 1036) and a cut JSON loses the whole round. Only the tokens written are billed.
            max_tokens += int(_contested_cfg_of(self).get("extra_tokens", 400))
        c = self._bill(self.provider.complete(model=self.models["classify"], system=[{"text": self._situation_system()}],
                                              user=self._situation_user(ctx, new),
                                              max_tokens=max_tokens, cache_ttl=None,
                                              extra=(self.cfg.get("request_extra") or {}).get("classify"),
                                              on_text=on_text))
        self.out_llm.write({"at": s_to_hms(self.clock()), "role": "situation", "model": c.model, "line_id": new[-1].line_id,
                            "total_ms": c.ms(c.t_done), "ttft_ms": c.ms(c.t_first_token), "input": c.input_tokens,
                            "output": c.output_tokens, "usd": c.usd, "error": c.error, "route": getattr(c, "route", None),
                            "incomplete": c.incomplete, "text_head": None if c.error else c.text[:160]})
        return first_json(c.text) if not c.error else None

    def _situation_system(self) -> str:
        import datetime as _dt
        meta = self.meta()
        lang = self._tips_name()        # PB-381: any language of the list, not only Ukrainian or English
        sysmsg = SITUATION_SYS.format(me=meta.get("me_label", "Me"), aliases=", ".join(meta.get("name_aliases", [])) or "-",
                                      projects=", ".join(meta.get("pm_projects") or [meta.get("project", "")]) or "-",
                                      people=", ".join(meta.get("participants") or []) or "unknown",
                                      today=_dt.date.today().strftime("%A %Y-%m-%d"), lang=lang)
        return sysmsg + self._situation_extra_rules() + self.correction_block()

    def _situation_user(self, ctx: List[Line], new: List[Line]) -> str:
        fmt = lambda h: "[{}] {}: {}".format(h.t, self.speakers.who(h), h.text[:400])  # noqa: E731
        speech = "\n".join("{}. {}".format(i, x) for i, x in enumerate(self.speech_items)) or "(none)"
        user = "PREVIOUS STATE: {}\n\nPM SPEECH POINTS:\n{}\n\nEARLIER LINES (context):\n{}\n\nNEW LINES:\n{}".format(
            json.dumps(self.situation or {}, ensure_ascii=False), speech, "\n".join(fmt(h) for h in ctx) or "-",
            "\n".join(fmt(h) for h in new[-60:]))
        return self._situation_extra_input() + user

    def add_mine(self, raw: str, from_id: str = "", from_text: str = "") -> None:
        """0.8.6: "Mine" on a transcript line, a tip or an "on them" item. Shown at once with the raw text; the call
        picture words it as a short action and marks it from = "mine<n>"."""
        raw = re.sub(r"\s+", " ", str(raw or "")).strip()[:240]
        if raw:
            typed = from_text == "@typed"         # typed by the PM in the On me tab: his words stay as they are
            self.onme_mine.append({"n": len(self.onme_mine) + 1, "raw": raw, "from_id": from_id,
                                   "from_text": "" if typed else from_text, "typed": typed})

    def fix_onme(self, sit: dict) -> dict:
        """The PM's On me corrections win over the model: "not mine" lines go, reworded ones keep his words."""
        mine = getattr(self, "onme_mine", None) or []
        if mine:
            acts = list(sit.get("actions") or [])
            for m in mine:
                if m.get("typed"):
                    acts = [a for a in acts if str(a.get("from", "")).strip().lower() != "mine{}".format(m["n"])]
                if m.get("typed") or not any(str(a.get("from", "")).strip().lower() == "mine{}".format(m["n"]) for a in acts):
                    acts.append({"id": "mine{}".format(m["n"]), "what": m["raw"][:120], "due": "", "from": "mine{}".format(m["n"])})
            gone = {re.sub(r"\W+", " ", m["from_text"]).strip().lower() for m in mine if m.get("from_text")}
            theirs = [t for t in (sit.get("theirs") or []) if re.sub(r"\W+", " ", str(t.get("what", ""))).strip().lower() not in gone]
            sit = dict(sit, actions=acts, theirs=theirs)
        if not self.onme_fixed or not sit.get("actions"):
            return sit
        from .commitments import norm_text
        out = []
        for a in sit.get("actions") or []:
            k = norm_text(a.get("what", ""))
            if k in self.onme_fixed:
                if not self.onme_fixed[k]:
                    continue
                a = dict(a, what=self.onme_fixed[k])
            out.append(a)
        return dict(sit, actions=out)

    def mic_mute(self, on: bool, t: str) -> None:
        """PB-104: the recorder's mute marker (live.py reads it from the transcript). Read again after a rewrite: no change."""
        with self.lock:
            spans = self.mute_spans
            if on and (not spans or spans[-1][1] is not None) and not any(sp[0] == t for sp in spans):
                spans.append([t, None])
            elif not on and spans and spans[-1][1] is None and t >= spans[-1][0]:
                spans[-1][1] = t

    def muted_at(self, t: str) -> bool:
        """The PM's mic was muted in Pacenote at this transcript time (HH:MM:SS)."""
        return bool(t) and any(sp[0] <= t and (sp[1] is None or t <= sp[1]) for sp in self.mute_spans)

    def mark_unheard(self, sit: dict) -> dict:
        """PB-104: asks to the PM from a muted span: the PM may have answered aloud, Pacenote did not hear it."""
        if not self.mute_spans or not sit.get("asks"):
            return sit
        return dict(sit, asks=[dict(a, unheard=True) if self.muted_at(str(a.get("t") or "")) else a for a in sit["asks"]])

    def _publish_situation(self, sit: dict, line_id: int) -> None:
        sit = self.mark_unheard(self.fix_onme(sit))
        with self.lock:
            self.sit_last_line = line_id
            changed = sit != self.situation
            self.situation = sit
            # PB-248: the picture's topic over time, for a tip whose talk moved on (_topic_left); the last 50 are enough
            topic = str(sit.get("topic") or "").strip()
            hist = self.__dict__.setdefault("sit_topics", [])
            if topic and (not hist or hist[-1][1] != topic):
                hist.append((self.clock(), topic))
                del hist[:-50]
        if changed:
            now = self.clock()
            self.out_tips.write(dict(sit, schema_version=1, engine="app", kind="situation", t=s_to_hms(now), at=s_to_hms(now),
                                     **self.time_status(now)))      # PB-253-C: minutes_left from the real budget
            if getattr(self, "sales", None) is not None:
                self._sales_step(sit, now)

    def _sales_step(self, sit: dict, now: float) -> None:
        """0.8.7 (rules/sales.yaml): the Deal tab's state and the sales tips (each once; the same limits as other tips)."""
        self.sales.update(sit)
        from .sales import observed_seller
        self.sales.observed = observed_seller(self.meta())   # 0.8.7 (H2): the role can change in the window
        hms = s_to_hms(now)
        self.out_tips.write(dict(self.sales.item(), schema_version=1, engine="app", t=hms, at=hms))
        recent = " ".join(str(a.get("what", "")) for a in (sit.get("objections") or []))
        # PB-114 (SX7): a pause = the client finished and the floor just passed to the PM (the last line heard is the
        # PM's and the one before it the client's); a PM monologue is no pause
        with self.lock:
            tail = list(self.history[-2:])
        pause = len(tail) == 2 and tail[0].speaker == "them" and tail[1].speaker == "me"
        # PB-130: + the earlier parts' recorded time
        prior = getattr(self, "prior_seconds", 0.0)
        for tip in self.sales.tips(sit, max(0.0, now - self.t_started) + prior, recent, pause=pause):
            if self.paused or self.tips_off():
                break
            self.out_tips.write(dict(tip, schema_version=1, engine="app", t=hms, at=hms))

    def sales_fix(self, key: str, state: str, what: str = "") -> None:
        if getattr(self, "sales", None) is not None:
            self.sales.fix(key, state, what)
            hms = s_to_hms(self.clock())
            self.out_tips.write(dict(self.sales.item(), schema_version=1, engine="app", t=hms, at=hms))

    def _asks_to_tips(self, sit: dict, hist: List[Line], perf: Optional[dict] = None) -> None:
        """A new open question or request to the PM that no tip covered yet (a third-person request, an
        implicit question) gets one red "answer" tip, once per ask."""
        for a in sit.get("asks") or []:
            line = self._ask_line(a, hist)
            if line is None:
                continue
            self._submit_tip(line, "direct_question", ask_span(line, a, self.clock(), perf))
            # 2026-10-27 (owner): with no preparation, a question to the PM also starts a search of the project
            # folder at once, so the answer may be there before the PM has to ask for it.
            if a.get("type") == "question" and (getattr(self.prompt, "_brief", "") or "(no brief)").strip() == "(no brief)":
                self._start_deep(a.get("what", ""), "ask", auto=True)
            elif a.get("type") == "question":
                self._maybe_proactive(a.get("what", ""), a.get("who") or self.speakers.who(line))   # 0.9.6 point 2

    def _ask_line(self, a: dict, hist: List[Line]) -> Optional[Line]:
        """The other side's line an ask came from, when it still needs a tip (each ask is looked at once)."""
        key = (a.get("t"), (a.get("what") or "")[:40])
        if a.get("type") == "update" or key in self.sit_asks_tipped:
            return None
        self.sit_asks_tipped.add(key)
        line = next((h for h in reversed(hist) if h.t == a.get("t")), None)
        if line is None or line.speaker != "them" or line.line_id <= self.context_until:     # PB-130: not on an earlier part
            return None
        with self.lock:
            if line.line_id in self.tipped_lines:
                return None
        return None if self.stale(line, "direct_question") else line

    # ---------- agenda and commitments register (Pacenote 0.8, F5) ----------
    def _situation_extra_rules(self) -> str:
        ag, cm = getattr(self.rules, "agenda", {}) or {}, getattr(self.rules, "commitments", {}) or {}
        keys = ['"theirs": [{"who": "<name>", "what": "<what they promised, max 12 words, in the call\'s language>", "due": "<day or date, or empty>", "t": "<HH:MM:SS>"}]']
        rules = ["- " + cm.get("model_rule_theirs", "theirs = promises other people made to the PM's side on this call.")]
        if cm.get("model_rule_not_commitments"):      # 0.8.7: reports of done work are not commitments
            rules.append("- " + cm["model_rule_not_commitments"])
        if getattr(self, "sales", None) is not None:  # 0.8.7: the qualification tracker (rules/sales.yaml > call_picture)
            k, r = self.sales.extra()
            if k:
                keys.append(k)
                rules.append("- " + r)
        if getattr(self, "active_decisions", None):     # 0.8.8 (rules/decisions.yaml > model_rule)
            dc = getattr(self.rules, "decisions", {}) or {}
            keys.append('"conflicts": [{"n": <number of the ACTIVE DECISION>, "who": "<name>", "t": "<HH:MM:SS>", '
                        '"remind": "<one short sentence the PM can say to remind them, in the call\'s language>"}]')
            rules.append("- " + " ".join(str(dc.get("model_rule", "conflicts = someone contradicts an ACTIVE DECISION.")).split()))
        rk = getattr(self.rules, "risks", {}) or {}
        keys.append('"risks": [{"what": "<what may go wrong and on what it depends, max 16 words, in the call\'s language>", "who": "<name>", "t": "<HH:MM:SS>"}]')
        rules.append("- " + rk.get("model_rule", "risks = conditional threats said on this call."))
        if self.agenda_items:
            keys += ['"agenda_now": <number or -1>', '"agenda_done": [<numbers; "<n>.<k>" for a point of a list item>]',
                     '"agenda_evidence": [{"n": <number or "<n>.<k>">, "t": "<HH:MM:SS>", '
                     '"quote": "<the exact words of the outcome from the transcript, 3 to 12 words>"}]']
            rules.append("- " + ag.get("model_rule", "agenda_now = the AGENDA item discussed now; agenda_done = items discussed."))
        if self.open_commitments:
            keys.append('"done_commitments": ["<id>"]')
            rules.append("- " + cm.get("model_rule_done", "done_commitments = ids of OPEN COMMITMENTS said to be done."))
        facts, found = _contested_pool_of(self)
        if facts or found:      # PB-251: something prepared or found to contradict; the key last and short (max_tokens)
            keys.append('"contested": [{"id": "<fact id or A<n>>", "who": "<name or PM>", "t": "<HH:MM:SS>", '
                        '"what": "<claim>", "said": "<against it>", "say": "<honest sentence>"}]')
            lang = self._tips_name()
            rules.append("- " + " ".join(str(_contested_cfg_of(self).get("model_rule") or "").split()).replace("{lang}", lang))
        return "\nAlso return these keys in the same JSON object: {}.\n{}".format(", ".join(keys), "\n".join(rules))

    def rate_tip(self, value) -> None:
        """tip_feedback from the window: 'verdict|card|t|gist[|r=a,b][|c=comment]' (skill/references/window.md)."""
        v = str(value or "")
        verdict, sep, rest = v.partition("|")
        if not sep or verdict not in ("used", "partly", "not_useful"):
            return
        comment, reasons = "", []
        i = rest.rfind("|c=")
        if i >= 0:
            comment, rest = rest[i + 3:].strip(), rest[:i]
        i = rest.rfind("|r=")
        if i >= 0:
            reasons, rest = [r for r in rest[i + 3:].split(",") if r.strip()], rest[:i]
        gist = rest.split("|", 2)[-1]
        with self.lock:
            self.tip_ratings.pop(rest, None)
            self.tip_ratings[rest] = {"verdict": verdict, "reasons": reasons, "comment": comment[:300], "tip": gist[:120]}

    def _situation_extra_input(self) -> str:
        parts = []
        if self.mute_spans:        # PB-104: the PM's own lines are missing there, so silence is not "no answer"
            parts.append("THE PM'S MICROPHONE WAS MUTED IN PACENOTE (the PM's lines from these times are not in the transcript; "
                         "the PM may have spoken and answered aloud, so never take a missing PM line there as no answer): "
                         + ", ".join("{} to {}".format(a, b or "now") for a, b in self.mute_spans)
                         + ". Keep an ask to the PM from these times in asks (it is shown as not heard, not as unanswered) "
                         "unless another speaker's line shows it was answered or dropped.")
        if self.agenda_items:
            full = getattr(self, "agenda_full", None) or [t for t, _ in self.agenda_items]
            # review r1: the model sees what needs no more evidence (ticked, proven, or set done or skip by the PM)
            done = {i for i, s in enumerate(self._agenda_states()) if s in ("done", "skip")} | {
                i for i, x in enumerate(self.agenda_ids) if x in self.agenda_pending}
            parts.append("AGENDA:\n" + "\n".join("{}. {}{}".format(i, "[done] " if i in done else "", t) + "".join(  # PB-253-B: points
                "\n   {}.{} {}{}".format(i, k, "[covered] " if c else "", pt) for k, (_, pt, c) in enumerate(self._agenda_points(i), 1))
                for i, t in enumerate(full)))
        left = [c for c in self.open_commitments if c["id"] not in self.commit_proposed]
        if left:
            parts.append("OPEN COMMITMENTS (from earlier calls; id | owner | what):\n" + "\n".join(
                "{} | {} | {}{}".format(c["id"], c.get("owner") or "me", c.get("text", ""), " | due " + c["due"] if c.get("due") else "")
                for c in left))
        if getattr(self, "active_decisions", None):     # 0.8.8: the register's active decisions of this project (the snapshot)
            parts.append("ACTIVE DECISIONS OF THE PROJECT (number | date | decision | stated by):\n" + "\n".join(
                "{} | {} | {} | {}".format(i, d.get("date", ""), d.get("title", ""), d.get("stated_by", ""))
                for i, d in enumerate(self.active_decisions)))
        facts, found = _contested_pool_of(self)
        if facts:                   # PB-251: what the PM prepared; a participant may contradict it
            parts.append("PREPARED FACTS (the Meeting Sheet; id | block | label | text):\n" + facts)
        if found:                   # PB-251: what the search found on this call; the PM may have said the opposite
            parts.append("FOUND BY THE PROJECT SEARCH ON THIS CALL (id | found at | what it says):\n" + found)
        if getattr(self, "contested", None):
            amap = {contested.found_key(a): aid for aid, a in (getattr(self, "_cfound_ids", None) or {}).items()}
            ids = [amap.get(e["id"], "") if e["id"].startswith("A:") else e["id"] for e in self.contested]
            # review PB-251 r2: the Sheet twins of a contested claim and the answers found to say it again
            ids += sorted((amap.get(i, "") if i.startswith("A:") else i) for i in self.contested_shown
                          if i not in {e["id"] for e in self.contested})
            ids = list(dict.fromkeys(ids))
            if any(ids):
                parts.append("ALREADY CONTESTED (never return these again): " + ", ".join(i for i in ids if i))
        if self.onme_fixed:          # 0.8.5: the PM's own On me corrections in this call
            parts.append("THE PM CORRECTED HIS ON-ME LIST (never put lines like the removed ones on him again; use his wording):\n" + "\n".join(
                ("removed: " + k) if not v else ("reworded: {} -> {}".format(k, v)) for k, v in list(self.onme_fixed.items())[-12:]))
        if getattr(self, "onme_mine", None):           # 0.8.6: the PM made these his ("Mine"): add each to actions, worded short
            parts.append("THE PM MADE THESE HIS (add each to actions as a short action in the call language, with the due date "
                         "when one was said, and set its from to the given tag):\n" + "\n".join(
                             "mine{} | {}".format(m["n"], m["raw"]) for m in self.onme_mine[-12:] if not m.get("typed")))
        return "\n\n".join(parts) + ("\n\n" if parts else "")

    def _agenda_snapshot(self):
        return (list(self.agenda_items), list(self.agenda_full), set(self.agenda_done),
                self.agenda_now, dict(self.agenda_manual), self.agenda_obtain, list(self.agenda_ids))

    def undo_agenda_refresh(self) -> None:
        with self.lock:
            previous = getattr(self, "_agenda_previous", None)
            if not previous:
                return
            self._agenda_previous = None
            self.context_revision += 1
            self.situation = None
            self.agenda_items, self.agenda_full, self.agenda_done, self.agenda_now, self.agenda_manual, self.agenda_obtain, self.agenda_ids = previous
            # review r1: a refresh that kept an id but changed its points is undone too
            self.agenda_point_texts = dict(getattr(self, "_agenda_previous_points", None) or self.agenda_point_texts)
            self._agenda_previous_points = None
        self.agenda_sent = None
        self._emit_agenda()

    def _inherit_agenda(self, previous, old_manual):
        self.agenda_done = {i for i, old in previous.items() if old["state"] == "done"}
        self.agenda_now = next((i for i, old in previous.items() if old["state"] == "now"), -1)
        self.agenda_manual = {i: old_manual[old["id"]] for i, old in previous.items() if old["id"] in old_manual}

    def set_agenda_items(self, brief_text: str, remember: bool = True) -> None:
        """Retain same-call identities and states; ambiguous legacy matches stay open."""
        ag = getattr(self.rules, "agenda", {}) or {}
        full = agenda_mod.full_items(brief_text, int(ag.get("max_items", 20)))
        pts = agenda_mod.points(brief_text, int(ag.get("max_items", 20)))
        texts = self.agenda_point_texts
        with self.lock:
            if (full == list(zip(self.agenda_full, [d for _, d in self.agenda_items]))
                    and pts == [texts.get(x) or [] for x in self.agenda_ids]):
                self.agenda_obtain = agenda_mod.to_obtain(brief_text)
                return
            if remember and self.agenda_items:
                self._agenda_previous = self._agenda_snapshot()
                self._agenda_previous_points = dict(texts)
            old_strip = self.agenda_strip()
            old_manual = {self.agenda_ids[i]: state for i, state in self.agenda_manual.items()}
            previous = agenda_mod.match_identities(old_strip, brief_text, full)
            self.agenda_ids = agenda_mod.assign_ids(previous, len(full))
            texts.update(zip(self.agenda_ids, pts))
            self.agenda_items = [(agenda_mod.shorten(t, int(ag.get("max_chars", 60))), d) for t, d in full]
            self.agenda_full = [t for t, _ in full]
            self.agenda_obtain = agenda_mod.to_obtain(brief_text)
            self._inherit_agenda(previous, old_manual)
        self._emit_agenda()

    def _raised_idx(self) -> set:
        """0.9.7: the indexes of the items raised this call (kept by stable id, so a refreshed agenda keeps them)."""
        ids = list(getattr(self, "agenda_ids", []) or [])
        raised = getattr(self, "agenda_raised", None)
        if raised is None:
            raised = self.agenda_raised = set()
        now = [self.agenda_now] if 0 <= self.agenda_now < len(ids) else []
        for i in now + [i for i, v in self.agenda_manual.items() if v == "now" and i < len(ids)]:
            raised.add(ids[i])
        return {i for i, x in enumerate(ids) if x in raised}

    def agenda_strip(self) -> List[dict]:
        with self.lock:
            st = agenda_mod.states(self.agenda_items, self.agenda_done, self.agenda_now, self.agenda_manual, self._raised_idx())
            full = getattr(self, "agenda_full", None) or [t for t, _ in self.agenda_items]
            out = [dict({"id": identity, "text": t, "done": s == "done", "cur": s == "now", "state": s}, **({"full": f} if f != t else {}))
                   for (t, _), s, f, identity in zip(self.agenda_items, st, full, self.agenda_ids)]
            for i, x in enumerate(out):          # PB-253-B: a list item carries its points, a plain item stays as it was
                pts = self._agenda_points(i)
                if pts:
                    x["points"] = [{"id": key, "text": t, "covered": c} for key, t, c in pts]
            return out

    def _agenda_points(self, i: int) -> list:
        """PB-253-B: [(key "<item id>.<k>", text, covered)] for item i's points (k from 1); [] for a plain item."""
        ids = self.agenda_ids
        if not 0 <= i < len(ids):
            return []
        cov = getattr(self, "agenda_covered", None) or set()
        pts = (getattr(self, "agenda_point_texts", None) or {}).get(ids[i]) or []
        # covered is kept by item id and point text, so a refresh that reorders or inserts points moves no mark
        return [("{}.{}".format(ids[i], k), t, bool(ticked) or (ids[i], t) in cov) for k, (t, ticked) in enumerate(pts, 1)]

    def _agenda_states(self, now: Optional[int] = None) -> List[str]:
        """PB-253-B: the strip's states without recording anything (the hold compares them; _raised_idx records)."""
        ids = self.agenda_ids
        raised = {i for i, x in enumerate(ids) if x in (getattr(self, "agenda_raised", None) or set())}
        if 0 <= self.agenda_now < len(ids):
            raised.add(self.agenda_now)         # the current item is raised once it is left
        return agenda_mod.states(self.agenda_items, self.agenda_done, self.agenda_now if now is None else now,
                                 self.agenda_manual, raised)

    def _emit_agenda(self, final: bool = False) -> None:
        with self.lock:
            if not self.agenda_items and not self.agenda_sent:
                return
            if final:                            # PB-253-B: a done still in its hold reaches the final strip
                pending = getattr(self, "agenda_pending", None) or set()
                self.agenda_done |= {i for i, x in enumerate(self.agenda_ids) if x in pending}
                pending.clear()
            strip = self.agenda_strip()
            if strip == self.agenda_sent and not final:
                return
            self.agenda_sent = strip
            t = s_to_hms(self.clock())
            out = {"schema_version": 1, "engine": "app", "kind": "agenda", "t": t, "at": t,
                   "gist": "Агенда" if self._ui_uk() else "Agenda", "items": strip,
                   "can_undo": bool(getattr(self, "_agenda_previous", None))}
            if final:
                out["final"] = True
            self.out_tips.write(out)

    def _agenda_from_model(self, obj: dict) -> None:
        if not self.agenda_items:
            return
        n = len(self.agenda_items)
        ag = getattr(self.rules, "agenda", {}) or {}

        def num(x):                     # 3 / "3" -> (3, 0); "3.2" -> (3, 2), the second point of item 3
            if isinstance(x, float) and not x.is_integer():
                return None             # an unquoted 3.10 reads as 3.1: a point number must be a string
            m = re.fullmatch(r"\s*(\d{1,3})(?:\.(\d{1,3}))?\s*", str(x))
            return (int(m.group(1)), int(m.group(2) or 0)) if m and int(m.group(1)) < n else None
        claimed = {num(x) for x in (obj.get("agenda_done") or [])} - {None}
        evidence: Dict[tuple, list] = {}
        for e in (obj.get("agenda_evidence") or [])[:4]:     # rules/agenda.yaml: at most 4 entries per reply
            if isinstance(e, dict) and num(e.get("n")) is not None:
                evidence.setdefault(num(e.get("n")), []).append(str(e.get("quote") or ""))
        min_words = int(ag.get("evidence_min_words", 3))
        # PB-253-B: an item or a point is done only when the model's quote of its outcome is in the call; the call
        # is normalised once and searched under the caller's lock (_apply_situation holds the RLock), bounded by 4
        # quotes and the 20000-start cap in agenda.quote_found
        with self.lock:
            lines = [h.text for h in self.history] if evidence else []
        words = agenda_mod.call_words(lines)
        found = {key for key, qs in evidence.items() if any(agenda_mod.quote_found(q, lines, min_words, words) for q in qs)}
        # 0.9.2 (rules/agenda.yaml > model_rule, audit 04.11: "agree the Sales priority" ticked with no yes from anyone):
        # an item to agree or decide is done only when the call picture holds a decision on its subject.
        decisions = [str(x) for x in (obj.get("decisions") or []) + list((self.situation or {}).get("decisions") or [])]
        full = getattr(self, "agenda_full", None) or []
        texts = [str(full[i]) if i < len(full) else str(self.agenda_items[i][0]) for i in range(n)]
        now = (num(obj.get("agenda_now", -1)) or (-1, 0))[0]
        with self.lock:
            ids, pending = self.agenda_ids, self.agenda_pending
            proven = found.__contains__
            refused = set()
            for i, k in sorted(claimed):
                pts = self._agenda_points(i)
                if k:
                    if k <= len(pts) and not pts[k - 1][2]:
                        if proven((i, k)):
                            self.agenda_covered.add((ids[i], pts[k - 1][1]))
                        else:
                            refused.add(i)
                elif i not in self.agenda_done and ids[i] not in pending:
                    if proven((i, 0)) and (not DECIDE_ITEM.search(texts[i]) or decided_on(texts[i], decisions)):
                        pending.add(ids[i])
                    else:
                        refused.add(i)
            for i in range(n):                  # a list item is done when all its points are covered
                pts = self._agenda_points(i)
                if pts and all(c for _, _, c in pts) and i not in self.agenda_done:
                    pending.add(ids[i])
            # PB-253-B (no flicker): the model changes an item's state at most once per hold_s; the PM's states are exempt
            hold, t = float(ag.get("hold_s", 120)), self.clock()
            free = lambda i: i in self.agenda_manual or t - self.agenda_changed.get(ids[i], float("-inf")) >= hold  # noqa: E731
            before = self._agenda_states()
            for x in list(pending):
                i = ids.index(x) if x in ids else -1
                if i < 0 or i in self.agenda_done:
                    pending.discard(x)
                elif free(i):
                    self.agenda_done.add(i)
                    pending.discard(x)
            cand = now if 0 <= now < n and now not in self.agenda_done else -1
            if cand != self.agenda_now:
                mid, sim = self._agenda_states(), self._agenda_states(cand)
                if all(free(i) for i in range(n) if mid[i] != sim[i]):
                    self.agenda_now = cand
                elif cand >= 0 and free(cand) and ids[cand] not in pending:
                    # review r1: held back from now, it is still talked about: raised (one change), never "Not raised"
                    self.agenda_raised.add(ids[cand])
            for i in refused:                   # discussed but not proven: raised, never done
                if free(i) and i not in self.agenda_done and ids[i] not in pending:
                    self.agenda_raised.add(ids[i])
            self._raised_idx()
            after = self._agenda_states()
            for i in range(n):
                if before[i] != after[i] and i not in self.agenda_manual:
                    self.agenda_changed[ids[i]] = t
        self._emit_agenda()

    def set_agenda_state(self, value: str) -> None:
        """Stable ID (legacy index accepted) and state from the window; resolve under the refresh lock."""
        with self.lock:
            try:
                idx, state = str(value).split("|", 1)
                i = self.agenda_ids.index(idx) if idx in self.agenda_ids else int(str(idx).lstrip("ab"))
            except ValueError:
                return
            if state not in ("todo", "now", "done", "skip") or not 0 <= i < len(self.agenda_items):
                return
            if state == "now":
                self.agenda_manual = {k: v for k, v in self.agenda_manual.items() if v != "now"}
            self.agenda_manual[i] = state
        self._emit_agenda()

    def _commitments_done(self, obj: dict) -> None:
        """An open commitment said to be done: a quiet card "Done? <item>"; only the PM's click closes it."""
        ids = {c["id"]: c for c in self.open_commitments}
        for cid in obj.get("done_commitments") or []:
            c = ids.get(str(cid))
            if not c or c["id"] in self.commit_proposed:
                continue
            self.commit_proposed.add(c["id"])
            self.out_tips.write(commitment_card(c, s_to_hms(self.clock()), self._ui_uk()))

    def _risk_cards(self, sit: dict) -> None:
        """A new risk: one quiet card in Earlier (rules/risks.yaml > during_call), never red. 0.9.6 (owner, 05.11):
        a risk the PM said himself is not shown, he just said it; it stays in the call picture and the wrap-up.
        PB-248: a card only for a project risk, one per topic in 5 minutes, none on a daily or a stand-up
        (tip_filter.RiskGate); the risk itself stays in the call picture and the notes either way."""
        if getattr(self, "risk_gate", None) is None:
            self.risk_gate = tip_filter.RiskGate(tip_filter.load_rules())
        for r in sit.get("risks") or []:
            key = r.get("what", "")[:60].lower()
            if key in self.risks_shown:
                continue
            if self._in_context_time(r.get("t")):
                continue                    # PB-130: said in an earlier part of the call (it had its card then, or the PM said it)
            self.risks_shown.add(key)
            if self._is_pm(r.get("who", "")):
                continue
            if self._contested_gist({"gist": r.get("what", "")}):   # PB-251: a risk built on a contested fact
                self.out_timing.write({"outcome": "contested_fact", "route": "risk", "src": r.get("t"), "emit_at": self.clock()})
                continue
            why = self.risk_gate.why_not(r.get("what", ""), self.clock(), self.meta())
            if why:
                self.out_timing.write({"outcome": why, "route": "risk", "src": r.get("t"), "emit_at": self.clock()})
                continue
            t = s_to_hms(self.clock())
            self.out_tips.write({"schema_version": 1, "engine": "app", "kind": "risk", "level": "info", "t": t, "at": t,
                                 "src": r.get("t") or t,
                                 # PB-248: never "Speaker 4" or a cluster tag, "the client" then (a name stays)
                                 "who": tip_filter.plain_who(r.get("who", ""), self._ui_uk()),
                                 "gist": ("Ризик: " if self._ui_uk() else "Risk: ")
                                 + tip_filter.plain_names(r.get("what", ""), self._ui_uk())})

    def _is_pm(self, who: str) -> bool:
        """The call picture names the PM "PM", by the "me" label or by one of the PM's names."""
        w = " ".join(str(who or "").lower().replace(".", " ").split())
        if not w:
            return False
        meta = self.meta()
        names = {"pm", "me", "я", str(meta.get("me_label", "")).lower()} | {str(a).lower() for a in (meta.get("name_aliases") or []) + list(self.cfg.get("name_aliases") or [])}
        names = {" ".join(n.replace(".", " ").split()) for n in names if n.strip()}
        return w in names

    def _conflict_cards(self, obj: dict) -> None:
        """0.8.8 (rules/decisions.yaml > during_call): someone contradicts an active decision: one quiet card, each
        decision once a call, never the main card, never red."""
        for c in obj.get("conflicts") or [] if getattr(self, "active_decisions", None) else []:
            if not isinstance(c, dict):
                continue
            try:
                d = self.active_decisions[int(c.get("n"))]
            except (TypeError, ValueError, IndexError):
                continue
            key = d.get("title", "")[:60].lower()
            if not key or key in self.conflicts_shown:
                continue
            self.conflicts_shown.add(key)
            t = s_to_hms(self.clock())
            self.out_tips.write(decision_conflict_card(d, c, t, self._ui_uk()))

    # ---------- PB-251: contested facts (rules/diet.yaml > contested, livetips_m0.contested) ----------
    def _contested_pool(self) -> Tuple[str, str]:
        """What the call picture may find contradicted: the Meeting Sheet's facts (id | block | label | text) and the
        project search's answers of this call (A<n>, with the PM's lines just before each). Built once per round."""
        c = self.contested_cfg
        if not c.get("enabled", True):
            return "", ""
        with self.lock:
            answers = [t for t in self.tips if t.get("kind") == "answer" and not t.get("partial")
                       and t.get("trigger") != "heard" and t.get("gist") and not contested.is_honest(t["gist"])]
            key = (self.sit_last_line, len(answers), self.context_revision)
            if getattr(self, "_cpool_key", None) == key:
                return self._cpool
        facts_text, facts = "", {}
        sheet = self._sheet()
        if sheet is not None:
            from .sheet import sameday
            facts_text = sameday.facts_text(sheet, int(c.get("facts_chars", 3000)))
            for ln in facts_text.splitlines():
                parts = ln.split(" | ", 3)
                if len(parts) == 4:
                    facts[parts[0].strip()] = parts[3].replace(" (edited by the person: keep)", "").strip()
        found = getattr(self, "_cfound", None)
        if found is None:
            found = self._cfound = []
        seen = {(a.get("at"), a.get("q")) for a in found}
        found.extend(a for a in answers if (a.get("at"), a.get("q")) not in seen)
        recent = list(enumerate(found, 1))[-int(c.get("found_max", 6)):]
        pm_lines = {i: self._pm_lines_before(a) for i, a in recent}
        found_text = contested.found_block(recent, pm_lines)
        pool = (facts_text, found_text)
        with self.lock:
            self._cfacts = facts
            self._cfound_ids = {"A{}".format(i): a for i, a in enumerate(found, 1)}
            self._cpool, self._cpool_key = pool, key
        return pool

    def _pm_lines_before(self, a: dict) -> List[str]:
        """The PM's lines of found_pm_window_s before an answer's search started, up to its arrival (criterion 3: the
        PM said "hardcoded" a minute before the search found "editable"). Prompt input only, never logged."""
        c = self.contested_cfg
        try:
            lo = hms_to_s(str(a.get("src") or a.get("at") or "")) - float(c.get("found_pm_window_s", 180))
            hi = hms_to_s(str(a.get("at") or a.get("t") or ""))
        except (TypeError, ValueError):
            return []
        with self.lock:
            lines = [h for h in self.history if h.speaker == "me" and lo <= hms_to_s(h.t) <= hi]
        return ["[{}] {}".format(h.t, h.text[:240]) for h in lines][-int(c.get("found_pm_lines", 4)):]

    def _contested_add(self, rec: dict, pm_vs_search: bool = False) -> Optional[dict]:
        """Under self.lock: one contested fact for the rest of the call (its card's "contested" record, or the call
        picture's entry); None when it is already there."""
        return self._contested_add_why(rec)[0]

    def _contested_add_why(self, rec: dict) -> Tuple[Optional[dict], str]:
        """_contested_add with the reason a record adds nothing ("no_id", "already", "twin"), for the timing row."""
        cid = str(rec.get("id") or "").strip()
        if not cid:
            return None, "no_id"
        if cid in self.contested_shown:
            return None, "already"
        self.contested_shown.add(cid)
        e = contested.entry(rec, str(rec.get("fact") or ""), rec.get("filter", True) is not False)
        c = _contested_cfg_of(self)
        # review PB-251 r2: every Sheet fact that states the same claim is contested with it (no card of its own)
        for fid, text in (getattr(self, "_cfacts", None) or {}).items():
            if fid not in self.contested_shown and contested.twin_sentence(text, e, c):
                self.contested_shown.add(fid)
                self._contested_skip(fid, "twin_sheet")
        twin = contested.same_claim(e, self.contested, c)
        if twin is not None:            # the same claim under another id: one card a call
            if e["filter"] and not twin.get("filter", True):
                twin["filter"] = True   # a participant now contradicts what the PM-vs-search card showed: kept out too
            return None, "twin"
        self.contested.append(e)
        return e, ""

    def _contested_who(self, c: dict, cid: str) -> str:
        """Under self.lock. review PB-251 r4 (08.12 replay, 2 of 6 runs): the call picture named the PM as the speaker
        of a client's "today in live it is the same", and the Dec 5 fact was dropped as the PM's own. The speaker is
        taken from the transcript: the lines within speaker_window_s of the record's t; of a PM line and a
        participant's line there, the one sharing more words with `said` (a tie: the participant, a fact someone else
        denied is denied even when the PM agrees; with a PM line near, a participant's line with no word of `said`
        never wins; no PM line near: the participant's line). Sets c["who"] to that participant's label and
        writes a timing row (id only). No line near t: the model's `who`."""
        who = str(c.get("who") or "")
        if not self._is_pm(who):
            return who
        try:
            t = hms_to_s(str(c.get("t") or ""))
        except (TypeError, ValueError):
            return who
        w = float(_contested_cfg_of(self).get("speaker_window_s", 20))
        near = [h for h in getattr(self, "history", None) or [] if abs(h.t_s - t) <= w]
        if not near:
            return who
        said = contested.words(str(c.get("said") or ""))

        def best(lines):
            return max(((len(contested.words(h.text) & said), -abs(h.t_s - t), h) for h in lines),
                       key=lambda x: (x[0], x[1]), default=None)
        them = best([h for h in near if h.speaker != "me"])
        me = best([h for h in near if h.speaker == "me"])
        if them is None or (me is not None and (me[0] > them[0] or not them[0])):
            return who              # with a PM line near, the participant's line must share a word with `said`
        c["who"] = str(them[2].label or "")[:60]
        self._contested_skip(cid, "who_from_transcript")
        return c["who"]

    def _contested_skip(self, cid: str, why: str) -> None:
        """review PB-251 r3: a timing row for every contested record that adds no card (its id and the reason, never
        its text), once per id and reason a call, so a replay shows what the call picture returned and why it went."""
        seen = getattr(self, "_contested_skips", None)
        if seen is None:
            seen = self._contested_skips = set()
        key = (str(cid)[:80], why)
        if key in seen or not hasattr(self, "out_timing"):
            return
        seen.add(key)
        self.out_timing.write({"outcome": "contested_skip", "id": key[0], "why": why, "emit_at": self.clock()})

    def _contested_cards(self, obj: dict) -> None:
        """PB-251: the call picture's "contested": a participant contradicted a Sheet fact or a found answer (one tip at
        once, then the fact is kept out of every later card), or the PM said the opposite of a found answer (the tip
        only: the search found the likely truth). Each fact once a call; an earlier part's line is context only."""
        if not _contested_cfg_of(self).get("enabled", True) or not hasattr(self, "contested_shown"):
            return
        for c in obj.get("contested") or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or "").strip()
            with self.lock:
                facts, found = getattr(self, "_cfacts", {}) or {}, getattr(self, "_cfound_ids", {}) or {}
                if cid in found:            # the PM against the search: the tip only, nothing is kept out
                    # its id is the answer's text, not A<n>: part 2 numbers its answers from A1 again (review r1)
                    rec = dict(c, id=contested.found_key(found[cid]), fact=str(found[cid].get("gist") or ""), filter=not self._is_pm(c.get("who", "")))
                    if not rec["filter"] and self._found_on_screen(found[cid]):
                        # PB-316: the found answer is still in front of the PM: no "the search found otherwise" card
                        # over it. Held before _contested_add_why, so the claim is not spent: it may come once the
                        # answer has left the screen
                        self._contested_skip(cid, "found_on_screen")
                        continue
                elif cid in facts and not self._is_pm(self._contested_who(c, cid)):
                    # the PM against his own Sheet: a slip or a correction he knows, never a fact kept out of the tips.
                    # review PB-251 r4: the speaker is the transcript's, not the model's `who` (_contested_who)
                    what = str(c.get("what") or "")
                    if what and contested.unbound(what, facts[cid]):
                        # review r3 (08.12 replay): the right claim under another fact's id; the fact it comes from
                        to = contested.rebind(what, facts, _contested_cfg_of(self))
                        if to and to != cid:
                            self._contested_skip(cid, "rebound")
                            cid = to
                    rec = dict(c, id=cid, fact=facts[cid], filter=True)
                else:
                    # review r3: every record that adds nothing gets a timing row (id and reason, never its text)
                    self._contested_skip(cid or "-", "pm_own_sheet" if cid in facts else ("unknown_id" if cid else "no_id"))
                    continue
                if self._in_context_time(c.get("t")):
                    self._contested_skip(cid, "context_time")
                    continue
                if rec.get("what") and rec.get("fact") and contested.unbound(str(rec["what"]), str(rec["fact"])):
                    self._contested_skip(cid, "what_unbound")    # kept, the prepared text is its claim (entry)
                e, why = self._contested_add_why(rec)
                if e is None:
                    self._contested_skip(cid, why)
            if e is None:
                continue
            now = self.clock()
            self.out_timing.write({"outcome": "contested", "id": cid, "filter": e["filter"], "src": e.get("t"),
                                   "emit_at": now})
            if self.paused or self.tips_off():
                self._contested_skip(cid, "paused")     # contested, no card (review r3: visible in the replay)
                continue
            t = s_to_hms(now)
            card = contested.card(e, "cf{}".format(zlib.crc32(e["id"].encode("utf-8")) % 1000000), t, self._ui_uk(),
                                  pm_vs_search=cid in found and not e["filter"])
            with self.lock:
                self.tips.append(dict(card, _at=now))
            self.out_tips.write(card)

    def _found_on_screen(self, answer: dict) -> bool:
        """Under self.lock. PB-316: a found answer counts as on screen while it is still among the call's cards (not
        retracted, not taken out by a newer one) and younger than contested.found_on_screen_s (default 300 s, the
        window tip_replay counts a repeat in)."""
        if not any(t is answer for t in self.tips):
            return False
        at = answer.get("_at")
        if at is None:      # the search answers (find, deep lookup) are appended without _at: their shown time is `at`
            try:
                at = hms_to_s(str(answer.get("at") or answer.get("t") or ""))
            except (TypeError, ValueError):
                return False
        return at is not None and 0 <= self.clock() - float(at) < float(_contested_cfg_of(self).get("found_on_screen_s", 300))

    def _contested_live(self) -> List[dict]:
        with self.lock:
            return [e for e in getattr(self, "contested", None) or [] if e.get("filter", True)]

    def _contested_gist(self, obj: dict) -> bool:
        """The card's gist states a contested fact (the card is not shown)."""
        ents = self._contested_live()
        if not ents or obj.get("trigger") == "contested_fact":
            return False
        return contested.restates_any(str(obj.get("gist") or ""), ents, _contested_cfg_of(self)) is not None

    def _contested_answer(self, obj: dict) -> None:
        """PB-251 r1: an answer the PM asked for (HELP NOW, a typed question, its search, a thread) is never dropped:
        a gist that states a contested fact loses that sentence, or says the prepared version does not hold."""
        ents = self._contested_live()
        if not ents or not isinstance(obj, dict):
            return
        hit = contested.honest_gist(obj, ents, self._ui_uk(), _contested_cfg_of(self))
        if hit is not None:
            self.out_timing.write({"outcome": "contested_gist", "uid": obj.get("uid"), "kind": obj.get("kind"),
                                   "id": hit.get("id"), "src": obj.get("src"), "emit_at": self.clock()})

    def _contested_thread(self, row: dict) -> None:
        """PB-251 r1: a Questions tab answer (the quick one: gist, phrase, items; the search's: short, say, details,
        facts) is shown as asked, without the contested claim: its headline as _contested_answer, the rest scrubbed."""
        ents = self._contested_live()
        if not ents:
            return
        c = _contested_cfg_of(self)
        for head, phrase in (("gist", "phrase"), ("short", "say")):
            if not row.get(head):
                continue
            tmp = {"gist": row[head], "phrase": row.get(phrase) or ""}
            hit = contested.honest_gist(tmp, ents, self._ui_uk(), c)
            if hit is not None:
                row[head] = tmp["gist"]
                if tmp.get("phrase") and tmp["phrase"] != (row.get(phrase) or ""):
                    row[phrase] = tmp["phrase"]       # the honest phrase in place of one that states the claim
                self.out_timing.write({"outcome": "contested_gist", "kind": "thread", "id": hit.get("id"),
                                       "emit_at": self.clock()})
        n = contested.scrub(row, ents, c)
        if n:
            self.out_timing.write({"outcome": "contested_cut", "kind": "thread", "cut": n, "emit_at": self.clock()})

    # the cards a contested fact is kept out of; the PM's own speech, the agenda and the call summary are his own text
    CONTESTED_KINDS = ("tip", "answer", "card", "fact", "risk")

    def _contested_scrub(self, obj: dict) -> int:
        ents = self._contested_live()
        if not ents or not isinstance(obj, dict) or obj.get("kind") not in self.CONTESTED_KINDS:
            return 0
        n = contested.scrub(obj, ents, _contested_cfg_of(self))
        if n:
            self.out_timing.write({"outcome": "contested_cut", "uid": obj.get("uid"), "kind": obj.get("kind"),
                                   "src": obj.get("src"), "cut": n, "emit_at": self.clock()})
        return n

    def _tip_contested(self, run: "TipRun") -> Optional[str]:
        """PB-251: a tip whose gist states a contested fact is not shown; one that only has it in an item or a sentence
        goes on without them, unless nothing of its own is left."""
        if self._contested_gist(run.obj):
            return "contested_fact"
        ents = self._contested_live()
        if ents:
            n = contested.scrub(run.obj, ents, _contested_cfg_of(self))
            if n:
                run.span["contested_cut"] = n
                if contested.empty(run.obj):
                    return "contested_fact"
        return None

    def commitment_closed(self, cid: str) -> None:
        self.commit_proposed.add(str(cid))

    def write_register(self) -> List[dict]:
        if not (self.cfg.get("commitments", True) and self.register_dir and self.cfg.get("call_file")):
            return []
        if rehearsal_memory.is_rehearsal(self.cfg["call_file"]):    # PB-247: a role play promises nothing
            self.out_timing.write({"outcome": "rehearsal_isolated", "what": "register"})
            return []
        sit = self.fix_onme(self.situation or {})
        m = self.meta()
        try:                        # PB-51 x PB-70: the register's client is the call's client scope ("" = not sure)
            client = str((self._client_scope() or {}).get("client") or "")
        except Exception:  # noqa: BLE001
            client = ""
        return register.record_call(self.register_dir, call=self.cfg["call_file"], project=m.get("project", ""),
                                    title=self.cfg.get("title") or m.get("title", ""), actions=sit.get("actions") or [],
                                    theirs=sit.get("theirs") or [], ticked=self.onme_ticked, by="app",
                                    replaces={"mine{}".format(m["n"]): m["from_id"] for m in getattr(self, "onme_mine", []) if m.get("from_id")},
                                    client=client)

    def final_wrapup(self) -> Optional[dict]:
        """P2 (26.10): at the end, the window gets what the call picture holds: decisions, what is on the PM,
        open asks and the speech points never said. No model call."""
        sit = self.mark_unheard(self.situation or {})
        self._emit_agenda(final=True)
        if getattr(self, "sales", None) is not None and self.cfg.get("call_md"):
            try:                     # 0.8.7: the Sales section and the scorecard of the call page (<stem>.sales.json)
                md = Path(self.cfg["call_md"])
                asks = [a for a in (sit.get("asks") or []) if a.get("type") != "update" and not a.get("unheard")]   # PB-104
                self._sales_plan()
                self.sales.write(call_layout.sidecar_of(md, ".sales.json") if md.name.endswith(".md") else call_layout.sidecar(md, ".sales.json"),
                                 open_questions=len(asks))
            except Exception as e:  # noqa: BLE001
                self.out_timing.write({"outcome": "sales_error", "error": repr(e)[:200]})
        try:
            self.write_register()
        except Exception as e:  # noqa: BLE001
            self.out_timing.write({"outcome": "register_error", "error": repr(e)[:200]})
        uk = self._ui_uk()
        L = (lambda u, e: u if uk else e)  # noqa: E731
        items = picture_items(sit, uk) + missed_speech(self.speech_items, sit.get("speech_done"), uk)
        if not items:
            return None
        now = self.clock()
        out = {"schema_version": 1, "engine": "app", "uid": "call-picture", "t": s_to_hms(now), "src": s_to_hms(now),
               "kind": "wrapup", "level": "info", "gist": L("📋 Підсумок дзвінка", "📋 Call summary"),
               "items": items[:24], "note": L("з картини дзвінка, без перевірки", "from the call picture, unchecked"),
               "at": s_to_hms(now)}
        self.out_tips.write(out)
        return out

    def drain(self, timeout: float = 60.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pending = [f for f in self.futures if not f.done()]
            if not pending:
                break
            time.sleep(0.2)
        self.pool.shutdown(wait=False)
        a = getattr(self, "_agent_obj", None)
        if a is not None:                      # 0.9.6: the call agent's session ends with the call
            a.close()


class AgentContext:
    """The call agent's own tools (livetips_m0.agent): what the engine already knows, read on demand. Since 0.9.6 Б2
    the data comes from pn_tools (the same functions the preparation gets through pn_mcp); brief() stays here, as
    brief_covers() decides the background searches on its text."""

    def __init__(self, engine):
        self.e = engine

    def _scope(self) -> Optional[dict]:
        """PB-70: the call's client scope, so the tools leave another client's files and calls out."""
        f = getattr(self.e, "_client_scope", None)
        return f() if callable(f) else None

    def search(self, query: str) -> str:
        from . import pn_tools
        return pn_tools.search(self.e._search_roots(), query, self.e.cfg.get("lt_cmd"), scope=self._scope())

    def transcript(self, query: str, last: int = 40) -> str:
        from . import pn_tools
        with self.e.lock:
            hist = list(self.e.history)
        return pn_tools.transcript(hist, query, last)

    def brief(self) -> str:
        p = self.e.prompt
        return (getattr(p, "_brief", "") or "(no brief)") + "\n\n" + (p.blocks[2]["text"] if len(p.blocks) > 2 else "")

    def past_calls(self, query: str) -> str:
        root = self.e.cfg.get("project_root")
        if not root:
            return ""
        from . import pn_tools
        lt = self.e.cfg.get("lt_cmd")
        return pn_tools.past_calls(root, 3, query, lt if isinstance(lt, list) else None, scope=self._scope())

    def commitments(self, open_only: bool = True) -> str:
        from . import pn_tools
        return pn_tools.commitments(self.e.cfg.get("project_root"), open_only, scope=self._scope())

    def decisions(self, area=None) -> str:
        from . import pn_tools
        return pn_tools.decisions(self.e.cfg.get("project_root"), area, scope=self._scope())

    def project_state(self) -> str:
        from . import pn_tools
        return pn_tools.project_state(self.e.cfg.get("project_root"), scope=self._scope())


class SpeakerNames:
    """Display names for the other side's lines, as in the skill (@@SPEAKERS): the PM names a voice in
    the tips window, the recorder writes <stem>.speakers.json (clusters, merges, per-line fixes), and
    the prompt shows "Name" instead of "Them [S2]". Re-read when the file changes. Unnamed voices keep
    the label and tag ("Them [S3]"); the PM's own lines keep the PM label."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.mtime = None
        self.clusters, self.merged, self.overrides = {}, {}, {}
        self.roster = {}

    def _load(self):
        if not self.path:
            return
        try:
            m = self.path.stat().st_mtime
        except OSError:
            return
        if m == self.mtime:
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.mtime = m
        g = lambda k: d.get(k) if isinstance(d.get(k), dict) else {}
        self.clusters, self.merged, self.overrides = g("clusters"), g("merged"), g("overrides")
        self.roster = {str(r.get("name")): r.get("side") for r in (d.get("roster") or []) if isinstance(r, dict)}

    def _sid(self, t, sid):
        s, seen = self.overrides.get(t) or sid, set()
        while s in self.merged and s not in seen:
            seen.add(s)
            s = self.merged[s]
        return s

    def name(self, t, sid):
        self._load()
        s = self._sid(t, sid)
        if isinstance(s, str) and s.startswith("name:"):
            return s[5:]
        c = self.clusters.get(s) if s else None
        return c.get("name") if isinstance(c, dict) and c.get("name") else None

    def side(self, line) -> str:
        """PB-105: "team" for the PM and a voice on the PM's side (the cluster's side, else the roster's side of its
        name, as the recorder's VoiceTracker.side_for without the people library), "client", or "" unknown."""
        if line.speaker == "me":
            return "team"
        self._load()
        s = self._sid(line.t, line.stag)
        c = self.clusters.get(s) if isinstance(s, str) else None
        side = c.get("side") if isinstance(c, dict) else None
        name = self.name(line.t, line.stag)
        return side or (self.roster.get(name) if name else None) or ""

    def who(self, line) -> str:
        if line.speaker == "me":
            return line.label
        n = self.name(line.t, line.stag)
        if n:
            return n
        if line.stag and self.side(line) == "team":
            # PB-254: an unnamed voice of our side is "a colleague" (cards keep that, tip_filter.plain_names), never a
            # name guessed from the invite; any other unnamed voice stays "Other [S3]", "the client" on a card
            colleague = "Колега" if re.search(r"[А-Яа-яЇїІіЄєҐґ]", line.label or "") else "Colleague"
            return "{} [{}]".format(colleague, line.stag)
        return "{} [{}]".format(line.label, line.stag) if line.stag else line.label
