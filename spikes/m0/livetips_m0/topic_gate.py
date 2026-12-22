"""PB-105 (owner 25.11): one answer per topic. On a client call the same answer came back every 10-30 s: the other
side asked about one subject in a dozen lines, each line got a card (the question-to-anyone route is rate exempt,
a forced-red ask skips the topic diet, answers of searches pass no diet at all) and the model reworded every card,
so the gist, phrase and exact-topic checks missed them. Two answers 6 s apart even said the opposite ("X was not in
Phase 2", "X was in Phase 2").

The gate, shared by the engine and by the replay below (the same function on a saved call's cards). It holds the
cards that answer a question or a topic (rules/diet.yaml > topic_gate > triggers) from a line of the other side, the
streamed gist, the heard card and the answers of the searches the engine starts by itself. A warning (a new
requirement, a promise of the PM, a wrong number) and a tip from the PM's own line are never held.

1. Same topic within window_s of the last card on it: the card is shown only when the other side asks again with new
   wording or new facts (a number or a name not seen on the topic, read the same way on every branch: _new_fact,
   review round 13), judged on the other side's trigger line (never on the card's text: the model rewords every
   card); a request worded as a command ("Please walk us through...", "Поясніть...") asks too, and a short question
   ("How much does it cost?", new_ask_short_max stems) needs one new word, not new_ask_words_min. Otherwise
   topic_repeat. An answer the engine searched itself has no line of its own: it is shown when it brings a number or
   a name the topic has not shown, or when the topic's cards only put the answer off. A topic gets 1 + reask_max cards; past that only a direct
   question to the PM with a number or a name not seen on it passes. A held card keeps the topic alive, so a topic
   asked about without a break gets one card per window_s since its last shown one, as a re-ask (review round 8).
2. The PM (or a teammate: a voice on the PM's side) answered the topic aloud after its card, in words of the topic and
   of the card's answer: follow-ups are topic_covered, unless the trigger line brings a number or a name not seen on
   the topic yet, or it is a new direct question to the PM in new words (shown as a re-ask, orange).
3. A card shown as a re-ask is never red (red is for a new direct question).
4. A card that states the opposite of a card shown in the last contradiction_window_s on the same fact (a yes and a
   no to one question, or a clause with and one without a negation naming one number and name) is not shown. A yes
   and a no say the opposite only when both cards answer one question (same_question: their trigger lines or search
   questions); on one topic label they may answer two (review round 10). A clause names one fact only on one
   question too: not when each question names a thing the other does not (review round 11: "Ledgerly sync was in
   Stage 4" and "Export to Bluebird is not in Stage 4" were held as opposite).

Topic sameness has its own matcher, not topic_similarity_min: the model's topic strings for one subject differ by
language and inflection ("Ціни Ledgerly і Bluebird", "Синхронізація цін Ledgerly", "Ledgerly and Bluebird prices"), so it
compares 5-letter stems by overlap of the smaller set; two topics with different numbers are two topics. A key that is
a sentence (a search's question, a gist) needs more than half of the topic's stems (same_topic), and a card is judged
and recorded on its one best matching topic (TopicGate._best).

No model, no network, no files: plain sets, a few per card.

    python -m livetips_m0.topic_gate --md <call>.app.md [--json]     # before and after on a saved call

The replay re-filters the cards the call showed, in their order, with the call's transcript for the PM's and the
teammates' lines. A card the live gate would have dropped may have let another card through (one call fewer in
flight), so it is an estimate of the live effect, not a live replay.
"""
import argparse
import json
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

WORD = re.compile(r"[\w'ʼ’]+")
NUM = re.compile(r"^\d[\d.,]*$")
CLAUSE = re.compile(r"[.;:!?,\n()]+|\s[-\N{EN DASH}]\s|\b(?:but|while|whereas|але|проте|однак|а)\b", re.I)

DEFAULTS = {"enabled": True, "window_s": 600, "cover_window_s": 180, "topic_overlap_min": 0.5, "reask_max": 2, "alive_on_repeat": True,
            "triggers": ["direct_question", "red_direct_question", "question_to_others", "question_any", "topic_primer",
                         "reflect", "add_fact", "none"],
            "new_ask_words_min": 2, "new_ask_short_max": 2, "new_ask_share_min": 0.5, "cover_words_min": 6, "cover_overlap_min": 2, "contradiction_window_s": 60,
            "contradiction_anchors_min": 2, "same_question_min": 0.6,
            "point_overlap_min": 0.75, "point_stems_min": 3, "same_point_min": 0.85, "question_stale_s": 120,
            "gist_overlap_min": 0.6, "gist_stems_min": 3}
DIRECT = ("direct_question", "red_direct_question")     # a direct question to the PM
QUESTION_TRIGGERS = DIRECT + ("question_to_others", "question_any")


def trigger_name(trigger) -> str:
    """PB-316: a trigger as the rules write it. The model also returns "red direct_question", with a space, and that
    card then skipped the gate as if it were a warning."""
    return re.sub(r"[\s-]+", "_", str(trigger or "none").strip().lower())


# Function words of English and Ukrainian (and the words every card has), never a topic or a new wording.
STOP = set("""
the and for are was were with that this what which who whom whose why how when where there here than then them they
their our ours your yours you his her its it's from into onto about over under after before again also just only
very really some any all each every much many more most such same other another can could would should will shall
may might must have has had having been being does did doing done get got make made let lets like well yeah yes
okay ok right so now one two not no don't didn't isn't wasn't aren't weren't can't won't doesn't haven't hasn't
asks ask asked asking question say says said tell told know think want need see look going thing things way
i'll i'm i've i'd
також тому тоді коли якщо щоб чи що як де хто який яка яке які цей ця це ці той та те ті там тут вже ще лише
тільки дуже більш більше менш все всі весь вся було був була були буде будуть бути є має мають може можна треба
так ні не або але проте однак для від до при про під над між через після перед без його її їх наш наша наше наші
ваш ваша ваше ваші мене тебе нас вас вони воно вона він ми ви ти я мені тобі нам вам їм зараз сьогодні просто
питає питання каже сказав сказала знає хоче треба зробити зроблено робота
""".split())

NEG = set("""not no never nothing none without cannot can't won't isn't wasn't aren't weren't didn't doesn't don't
haven't hasn't hadn't couldn't shouldn't wouldn't не ні немає нема ніколи ніхто ніщо нічого жодного жодної жоден без""".split())


def _words(text: str) -> List[str]:
    return [w.strip("'ʼ’") for w in WORD.findall(str(text or ""))]


LATIN = re.compile(r"^[a-z]+$")
SUFFIX = ("ing", "ed", "es", "s", "e")


def stems(text: str, n: int = 5) -> set:
    """Content stems of a text: numbers whole, words of 3+ letters cut to n, function words out. An English word
    loses one ending first, so "price", "prices" and "pricing" (or "date" and "dates") are one stem."""
    out = set()
    for w in _words(text):
        lw = w.lower().replace("ʼ", "'").replace("’", "'")
        if NUM.match(lw):
            out.add(lw.rstrip(".,"))
        elif len(lw) >= 3 and lw not in STOP and not lw.isdigit():
            if len(lw) >= 4 and LATIN.match(lw):
                lw = next((lw[:-len(s)] for s in SUFFIX if lw.endswith(s) and len(lw) - len(s) >= 3), lw)
            out.add(lw[:n])
    return out


QWORDS = set("""what why how when where which who whom whose is are was were do does did can could will would should
have has any anything що чому як коли де куди який яка яке які хто чи скільки навіщо""".split())
# words a spoken question often opens with before its question word ("So what...", "And how...", "А що...")
FILLERS = set("""so and but okay ok well then also now right а і й ну так то ок гаразд добре""".split())
VOCATIVE = re.compile(r"^\s*[\w'ʼ’]+\s*,")


def is_question(text: str, words: frozenset = frozenset(QWORDS)) -> bool:
    """A question by its mark, or by its question word (speech to text often drops the "?"): the first word, or the
    first after a leading name with a comma ("Alex, what...") and filler words ("So what...", "А що..."). Only a
    question word in that place counts, so "It is planned" and "So it is planned" stay statements."""
    t = str(text or "")
    if "?" in t:
        return True
    for i, w in enumerate(x.lower() for x in _words(t)[:4]):
        if w in words:
            return True
        if not (w in FILLERS or (i == 0 and VOCATIVE.match(t))):
            return False
    return False


# review round 9: a request worded as a command asks too ("Please walk us through...", "Поясніть..."): the other
# side's follow-up often has this shape, with no "?" and no question word
REQUEST = set("""tell walk talk explain show give describe share clarify remind send help outline elaborate
розкажіть розкажи поясніть поясни покажіть покажи скажіть скажи опишіть опиши нагадайте нагадай надішліть надішли
уточніть уточни дайте дай підкажіть підкажи можете можеш могли поясните розкажете покажете підкажете""".split())
POLITE = {"please", "будь", "ласка"}
# the words right after the verb that belong to the request ("walk us through", "можете нам пояснити")
REQUEST_TAIL = set("""me us them through about on over more б би мені нам пояснити розповісти показати сказати
описати підказати про""".split())


def _request_end(text: str) -> Optional[int]:
    """Where the request's opener ends (an index into _words), or None when the line is no request: its verb in the
    place of a question word, the first word or the first after a leading name with a comma, filler words and
    "please" / "будь ласка" ("Alex, please walk us through..."), then the verb's own small words."""
    t = str(text or "")
    ws = [x.lower() for x in _words(t)]
    for i, w in enumerate(ws[:5]):
        if w in REQUEST:
            j = i + 1
            while j < len(ws) and ws[j] in REQUEST_TAIL:
                j += 1
            return j
        if not (w in FILLERS or w in POLITE or (i == 0 and VOCATIVE.match(t))):
            return None
    return None


def is_request(text: str) -> bool:
    """A request worded as a command (_request_end). Only the other side's line is read this way (new_ask): a PM's
    answer that opens with "Give me a second, ..." still covers its topic."""
    return _request_end(text) is not None


# words that ask but say nothing new in a re-ask (new_ask), matched whole: the question words stems() keeps
# ("скільки", "навіщо") and the words that only check the answer given ("Are you sure?", "Is that correct?", "Точно?")
ASK_ONLY = QWORDS | set("""sure correct true certain exactly accurate точно правда правильно вірно впевнені впевнений
впевнена""".split())
# a short question passes with one new word only when it is plainly asked: a "?" or a wh-word opener. An auxiliary
# opener is no such sign on a short line ("Would be great.", "Should work.", "Is fine." are remarks)
WH = frozenset("""what why how when where which who whom whose що чому як коли де куди який яка яке які хто скільки
навіщо""".split())


def is_ask(text: str) -> bool:
    return is_question(text) or is_request(text)


def ask_body(text: str) -> str:
    """The words of an ask that can be new: a request without its opener ("Please explain the X" -> "the X"), so
    the request words are no new wording; a question as it is (its own words are content: "reminders", "sharing")."""
    t = str(text or "")
    end = _request_end(t)
    if end is None:
        return t
    at = list(WORD.finditer(t))         # the rest of the line as said, its sentence marks kept (_names reads them)
    return t[at[end].start():] if end < len(at) else ""


def unaddressed(text: str) -> str:
    """The line with the name it is addressed to replaced by "you" ("So Mike, what..." -> "So you, what..."): who is
    asked is no new fact on a capped topic (review round 9: "So Mike," let a repeat through as a new name). A name
    after it stays one ("Mike, Bluebird at 40?"), and so does a name at the end ("...with Okta, Mike?" can not be
    told from "...with Okta, Azure?")."""
    t = str(text or "")
    for m in list(re.finditer(r"[\w'ʼ’]+", t))[:4]:
        w = m.group(0).lower()
        if w in FILLERS or w in POLITE:
            continue
        if NUM.match(w):                        # "500, is that the seat count?": a number is no addressee
            return t
        return t[:m.start()] + "you" + t[m.end():] if t[m.end():].lstrip().startswith(",") else t
    return t


DEFER = re.compile(r"\b(?:let me (?:check|confirm|find out|look)|i(?:'ll| will) (?:check|confirm|find out|look into)|"
                   r"get back to you|follow up|not sure|i don't know|need to check|перевірю|уточню|з'ясую|зʼясую|"
                   r"повернуся|повернусь|не знаю|не впевнен)", re.I)


def numbers(text: str) -> set:
    return {w.rstrip(".,") for w in _words(text) if NUM.match(w)}


def _ukrainian(st: set) -> bool:
    """A key in Ukrainian: any Cyrillic word. Not the script of most words: the English words of a Ukrainian label
    are names ("Календар дзвінків і Notion", "Ризики Quokka і Kestrel")."""
    return any(re.search(r"[а-яіїєґ]", x) for x in st)


def overlap(a: set, b: set) -> float:
    """Shared stems over the smaller set: a short topic string matches the longer one that contains it. Two keys
    with numbers and no number in common are two topics ("Phase 2" and "Phase 3"). One shared word between two keys
    of two or more words is two subjects of one product ("Ledgerly pricing" and "Ledgerly roadmap", "Phase 2 scope"
    and "Phase 2 budget"), unless one key is English and the other Ukrainian (a translation: "QUOKKA risk" and
    "Ризики Quokka"). Two Ukrainian keys are never a translation, also with an English name in one of them (review
    round 9: "Календар дзвінків і Notion" and "Тестові дзвінки" were one topic). Known limits: two shared words still
    match ("Ledgerly Pro pricing" and "Ledgerly Pro roadmap"), an English and a Ukrainian key on two subjects of one
    product still match ("Ledgerly roadmap" and "Ціни Ledgerly"), and a one-word key matches every longer key that has
    its word."""
    if not (a and b):
        return 0.0
    na, nb = {x for x in a if NUM.match(x)}, {x for x in b if NUM.match(x)}
    if na and nb and not na & nb:
        return 0.0
    both = a & b
    wa, wb = a - na, b - nb                     # the words: a shared number alone does not make one subject
    if len(wa & wb) <= 1 and min(len(wa), len(wb)) >= 2 and _ukrainian(wa) == _ukrainian(wb):
        return 0.0
    return len(both) / min(len(a), len(b))


def key_of(card: dict) -> Tuple[set, bool]:
    """(what a card is about, whether that is a topic label). The label is the model's short topic string; an answer
    has none, so its question (q) or, last, its gist: a sentence, not a label."""
    for k in ("topic", "q", "gist"):
        s = stems(re.sub(r"^\s*find:\s*", "", str(card.get(k) or ""), flags=re.I))
        if s:
            return s, k == "topic"
    return set(), False


def topic_key(card: dict) -> set:
    return key_of(card)[0]


def same_topic(a: set, b: set, labels: bool, m: float = 0.5) -> float:
    """overlap(a, b) when the two keys are one topic, else 0. Two labels match at m. When one key is a sentence (a
    search's question, a gist) it must hold most of the other key's words, more than half: a long question shares a
    couple of common words ("payment", "status") with many topics (review round 6: it held a new subject as a
    repeat of a 4-word topic it shared 2 words with)."""
    r = overlap(a, b)
    return r if r >= m and (labels or r > 0.5) else 0.0


def card_text(card: dict) -> str:
    items = " ".join(str(x.get("text") if isinstance(x, dict) else x) for x in (card.get("items") or []))
    return " ".join(str(card.get(k) or "") for k in ("gist", "phrase", "detail", "why")) + " " + items


def claim_text(card: dict) -> str:
    """What a card states. A tip's gist says what was asked ("Mike asks if X was in Phase 2"), so a tip states its
    phrase and items; an answer's gist is the answer itself."""
    items = " ".join(str(x.get("text") if isinstance(x, dict) else x) for x in (card.get("items") or []))
    head = str(card.get("gist") or "").lstrip("🔎 ") if card.get("kind") == "answer" else ""
    return ". ".join(s for s in (head, str(card.get("phrase") or ""), items) if s.strip())


# after a negation: what is missing is knowledge, not the fact ("No information on X", "немає даних")
UNKNOWN = set("""information info data details detail answer answers record records mention direct ready clear word
news update інформації інфо даних деталей відповіді згадки прямої новин""".split())


def _neg(w: str) -> bool:
    lw = w.lower()
    return lw in NEG or lw.endswith("n't")


def clauses(text: str) -> List[Tuple[bool, set]]:
    """(negated, anchors) per clause. Anchors: numbers and names (a capitalised word that does not open a sentence,
    a Latin word inside Cyrillic text), cut to 5 letters. Negated: a negation at most 3 words before an anchor ("was
    not in Phase 2"); a clause whose negation is further away ("not done yet, an item of Phase 3") is left out."""
    out = []
    for sent in re.split(r"[.!?\n]+", str(text or "")):
        first = True
        for cl in CLAUSE.split(sent):
            ws = _words(cl)
            if not ws:
                continue
            cyr = sum(1 for w in ws if re.search(r"[а-яіїєґ]", w.lower())) > len(ws) / 2
            anchors, at = set(), []
            for i, w in enumerate(ws):
                lw = w.lower().replace("ʼ", "'").replace("’", "'")
                if NUM.match(lw):
                    anchors.add(lw.rstrip(".,"))
                    at.append(i)
                elif len(lw) >= 3 and lw not in STOP and lw not in NEG and (
                        (w[0].isupper() and not (first and i == 0)) or (cyr and re.match(r"^[a-z_]+$", lw) and len(lw) >= 4)):
                    anchors.add(lw[:5])
                    at.append(i)
            first = False
            negs = [i for i, w in enumerate(ws) if _neg(w)]
            # "No information on X", "немає даних про X": nothing is known, the clause states nothing either way
            if any(i + 1 < len(ws) and ws[i + 1].lower() in UNKNOWN for i in negs):
                continue
            near = any(0 < a - n <= 3 for n in negs for a in at)
            if anchors and (near or not negs):
                out.append((near, anchors))
    return out


YES = {"yes", "yeah", "yep", "так", "да", "авжеж"}
NO = {"no", "nope", "ні", "нет"}
# the first word stands alone: a comma, a full stop, a colon, a semicolon, a "!", a spaced dash or the end after it
FIRST = re.compile(r"^[^\w]*(\w+)(?:\s*[,.;:!]|\s+[-\N{EN DASH}]\s|\s*$)")
# codriver.not_found_card: the heard question's search found no answer (says so, then the nearest known thing)
NOT_FOUND = re.compile(r"^\W*(?:No direct answer in the project|У проєкті прямої відповіді нема)", re.I)


def no_claim(card: dict) -> bool:
    """A card that answers nothing: the not-found answer to a heard card. It states no fact (its "Nearest: ..." is
    a lead, not the answer), so it contradicts no card and no card contradicts it (review round 5)."""
    return card.get("kind") == "answer" and bool(NOT_FOUND.match(str(card.get("gist") or "")))


def verdict(card: dict) -> int:
    """+1 / -1 when the card's answer opens with a stand-alone yes or no ("Mike asks if X: no, ..." / "Yes, X was
    ..."), else 0. A word that opens a phrase is no verdict: "No ready answer", "No information on...", "No problem",
    "Так само", "Так що" (review round 5)."""
    text = claim_text(card)
    if card.get("kind") == "answer" and ":" in text.split(".")[0]:
        text = text.split(":", 1)[1]           # "<who> asks if ...: no, ..." the answer follows the colon
    m = FIRST.match(text)
    w = m.group(1).lower() if m else ""
    return 1 if w in YES else (-1 if w in NO else 0)


# words a spoken line often opens with that are no name ("Because we planned it.", "Sorry, was...", "Дякую. ...")
OPENERS = set("""because thank thanks sorry sure great actually basically honestly look listen wait alright cool
perfect good fine understood got right бо дякую вибачте зрозуміло слухайте дивіться чудово""".split())


def _names(text: str) -> set:
    """The numbers and names of a question: a number, a capitalised word (cut to 5). The word that opens the line is
    a name too ("Okta SSO support", a search's question) unless it is a question, filler, request, small word or a
    usual opener (OPENERS). The same holds for the word that opens each later sentence (review round 13: "...in
    Stage 4? Thank you." and "Because we planned it. Was the...?" were two questions by "Thank" and "Was"; "Okay.
    Okta SSO, ..." still names Okta)."""
    out = set()
    for sent in re.split(r"[.!?\n]+(?=\s|$)", str(text or "")):     # "v2.1" opens no sentence
        for i, w in enumerate(_words(sent)):
            lw = w.lower().replace("ʼ", "'").replace("’", "'")     # "I’d" is a small word, as in clauses
            if NUM.match(lw):
                out.add(lw.rstrip(".,"))
            elif w[0].isupper() and len(lw) >= 3 and lw not in STOP and not (i == 0 and (
                    lw in QWORDS or lw in FILLERS or lw in REQUEST or lw in POLITE or lw in NEG or lw in OPENERS)):
                out.add(lw[:5])
    return out


def line_anchors(text: str) -> set:
    """The numbers and names a line says (what a new fact is): its clauses' anchors. A word that opens a sentence is
    no name here ("Customers keep asking", "Quick one", "Support for..."), so a new name that opens the line
    ("Azure for Ledgerly SSO?") is a known limit; a topic remembers those words as its own (record)."""
    t = str(text or "")
    return numbers(t) | {a for _, x in clauses(t) for a in x}


def other_names(qa: str, qb: str) -> bool:
    """Each of two questions names a number or a name the other does not: two questions ("Was the Ledgerly sync in
    Stage 4?" and "Is the export to Bluebird in Stage 4?"). A question that names nothing ("So when did it ship?") is
    no other question. The opener words and the name a question is addressed to are left out."""
    na, nb = _names(unaddressed(ask_body(qa))), _names(unaddressed(ask_body(qb)))
    return bool(na - nb and nb - na)


def same_question(qa: str, qb: str, m: float = 0.6) -> bool:
    """Two cards answer one question: their questions (trigger line, or a search's question) share at least m of the
    smaller one's stems, and neither names a number or a name the other does not, while the other names one of its
    own (other_names: "SSO with Okta" and "SSO with Azure", "Phase 2" and "Phase 3" are two questions). The name a question is
    addressed to is left out (unaddressed). A question not known is no question in common (review round 10: a yes
    to "can the prices sync?" and a no to "is there an annual discount?" on one topic label were held as opposite)."""
    ta, tb = unaddressed(ask_body(qa)), unaddressed(ask_body(qb))
    sa, sb = stems(ta), stems(tb)
    if not (sa and sb):
        return False
    if other_names(ta, tb):
        return False
    return len(sa & sb) / min(len(sa), len(sb)) >= m


def near(a: str, b: str, m: float = 0.34) -> bool:
    """PB-248: two topic labels of the call picture are on one subject (a third of the smaller one's stems shared)."""
    sa, sb = stems(a), stems(b)
    return bool(sa and sb) and len(sa & sb) / min(len(sa), len(sb)) >= m


def same_question_both(qa: str, qb: str, m: float = 0.6) -> bool:
    """PB-248: the two questions share at least m of the larger one's stems (same_question uses the smaller one)."""
    sa, sb = stems(unaddressed(ask_body(qa))), stems(unaddressed(ask_body(qb)))
    return bool(sa and sb) and len(sa & sb) / max(len(sa), len(sb)) >= m


def question_of(card: dict, line_text: str = "") -> str:
    """What a card answers: its trigger line, else an answer's question (q)."""
    return str(line_text or "").strip() or re.sub(r"^\s*find:\s*", "", str(card.get("q") or ""), flags=re.I)


def contradicts(a: dict, b: dict, anchors_min: int = 2, sim: float = 0.5, qa: str = "", qb: str = "",
                qmin: float = 0.6) -> bool:
    """b says the opposite of a on one fact. Both are on one topic, and either their answers open with opposite yes
    and no to one question (same_question on qa and qb, the cards' questions: question_of), or a clause of each
    names the same fact (anchors_min shared anchors, the anchor sets at least 60% the same, so "not in Phase 2" and
    "planned for Phase 3" are two facts) and one of them negates it, and the two questions do not each name a thing
    of their own (other_names: "Ledgerly sync was in Stage 4" and "Export to Bluebird is not in Stage 4" answer two). A not-found answer states nothing (no_claim)."""
    (ka, la), (kb, lb) = key_of(a), key_of(b)
    if no_claim(a) or no_claim(b) or not same_topic(ka, kb, la and lb, sim):
        return False
    qa, qb = question_of(a, qa), question_of(b, qb)
    if verdict(a) * verdict(b) == -1 and same_question(qa, qb, qmin):
        return True
    if other_names(qa, qb):
        return False
    ca, cb = clauses(claim_text(a)), clauses(claim_text(b))
    return any(na != nb and same_fact(xa, xb, anchors_min) for na, xa in ca for nb, xb in cb)


def same_fact(xa: set, xb: set, anchors_min: int = 2) -> bool:
    """Two clauses name one fact: a number and a name in common ("X ... Phase 2"), anchors_min in all, and the
    anchor sets mostly the same (a clause listing five things is not about one of them)."""
    both = xa & xb
    return (len(both) >= anchors_min and any(NUM.match(x) for x in both) and any(not NUM.match(x) for x in both)
            and len(both) / len(xa | xb) >= 0.6)


@dataclass
class Topic:
    key: set
    seen: set                       # stems the topic has: its keys, the trigger lines, the cards' text
    anchors: set                    # numbers and names said or shown on it
    first_at: float
    last_at: float
    uids: set = field(default_factory=set)
    covered_at: Optional[float] = None
    reasks: int = 0                 # cards shown on it as a re-ask while it stays alive
    answer: set = field(default_factory=set)    # stems of what its cards answered (phrase, items, an answer's gist)
    theirs: bool = False            # asked by the other side (not the PM, not a teammate)
    label: bool = True              # its key is a topic label (not a question or a gist): same_topic
    shown_at: Optional[float] = None    # its last card on screen (last_at also moves on a held repeat)
    deferred: bool = False          # a card on it put the answer off ("let me confirm and get back to you")
    answered: bool = False          # a card on it stated something else (a card with no claim, a streamed gist, neither)
    asked: Dict[str, str] = field(default_factory=dict)    # PB-248: uid -> the question its card answers (replaced)


@dataclass
class Shown:
    uid: str
    at: float
    card: dict
    q: str = ""                     # what it answers (question_of): its trigger line or its search's question


@dataclass
class Point:
    """PB-248: what a card on screen says (its gist), for the same-point update."""
    uid: str
    at: float
    key: set
    text: str
    own: bool = False               # a "what is going on" card from the PM's own line: updated, never updates


def point_text(card: dict) -> str:
    """The card's point: its gist without the leading emoji and label ("🔎", "Risk:")."""
    return re.sub(r"^[^\w«“\"]+", "", str(card.get("gist") or "")).strip()


# PB-248 fix round 3: a card that passes on the other side's question ("Mike asks: ...", "Emily питає, ...")
RELAY = re.compile(r"^[^\W\d][\w.'’ -]{0,40}?\s(?:asks|is asking|wants to know|питає|запитує|питають|цікавиться)\b[\s:,-]*",
                   re.I | re.U)


def relayed(point: str) -> str:
    """The question a card's point passes on ("Mike asks: what breaks?" -> "what breaks?"), else ""."""
    m = RELAY.match(point or "")
    return point[m.end():].strip() if m else ""


GIST_SMALL = stems("""whether if already still again there someone somebody nobody anyone client питання запитання чи вже досі
знову хтось ніхто клієнт""")


def gist_stems(text: str) -> set:
    """PB-316: what a gist is about: without "Mike asks" and the words every relayed question has ("whether", "already")."""
    return stems(relayed(text) or text) - GIST_SMALL


def two_facts(a: str, b: str) -> bool:
    """PB-316: two gists each name a number or a name the other does not ("... with Okta", "... with Azure"): two
    answers, however alike the rest of the words."""
    a, b = relayed(a) or a, relayed(b) or b
    na, nb = _names(a), _names(b)
    return bool(na - nb and nb - na)


class TopicGate:
    """The per-call memory of topics and shown cards. Not thread safe on its own: the engine calls it under its lock."""

    def __init__(self, cfg: Optional[dict] = None):
        c = dict(DEFAULTS, **(cfg or {}))
        self.cfg = c
        self.enabled = bool(c["enabled"])
        self.topics: List[Topic] = []
        self.shown: List[Shown] = []
        self.points: List[Point] = []   # PB-248: the cards on screen in window_s, by what they say

    # ---- the questions
    def _best(self, key: set, label: bool, now: float, uid: str = "", card: Optional[dict] = None) -> Optional[Topic]:
        """The one alive topic a key is on: the best match, then the most recent (review round 6: judging on every
        match let a capped neighbour that shared two common words hold a card whose own topic had re-asks left)."""
        w, m = float(self.cfg["window_s"]), float(self.cfg["topic_overlap_min"])
        scored = [(same_topic(key, t.key, label and t.label, m), t.last_at, i) for i, t in enumerate(self.topics)
                  if now - t.last_at <= w and not (uid and uid in t.uids)]
        scored = [x for x in scored if x[0] > 0]
        if scored:
            return self.topics[max(scored)[2]]
        return self._by_gist(key, now, uid, card) if label and card else None

    def _by_gist(self, key: set, now: float, uid: str, card: dict) -> Optional[Topic]:
        """PB-316: the model names one subject in new words on every card, so the topic labels share nothing while the
        gists still say the same thing. The latest alive topic whose card's gist shares gist_overlap_min of the smaller
        gist's stems with this one, gist_stems_min of them at least. Not when the labels or the gists each name a number
        or a name the other does not. "Mike asks if ..." is left out: the asker is no subject."""
        text = point_text(card)
        mine = gist_stems(text)
        n, m = int(self.cfg["gist_stems_min"]), float(self.cfg["gist_overlap_min"])
        w, nums = float(self.cfg["window_s"]), {x for x in key if NUM.match(x)}
        if len(mine) < n:
            return None
        for p in sorted(self.points, key=lambda p: p.at, reverse=True):
            if p.uid == uid or now - p.at > w:
                continue
            theirs = gist_stems(p.text)
            both = mine & theirs
            if len(both) < n or len(both) / min(len(mine), len(theirs)) < m or two_facts(text, p.text):
                continue
            for t in self.topics:
                tn = {x for x in t.key if NUM.match(x)}
                if p.uid in t.uids and uid not in t.uids and t.label and now - t.last_at <= w and not (nums and tn and not nums & tn):
                    return t
        return None

    def new_ask(self, line_text: str, topics: List[Topic], question: bool = False) -> bool:
        """The other side asks again with new wording (a question with enough stems the topic has not had) or new
        facts (a number not seen on it). A statement on the topic is talk, not a new ask. question: the router took
        the line for a question (its own reading, which sent it down a question route)."""
        if not (question or is_ask(line_text)):
            return False
        # who is asked is no new wording either ("..., Emily?"), nor a question word ("Скільки...", as "how much" in
        # English) or a check of the answer given ("Are you sure?", "Точно?")
        body = ask_body(unaddressed(line_text))
        st = stems(" ".join(w for w in _words(body) if w.lower() not in ASK_ONLY))
        seen = set().union(*(t.seen for t in topics)) if topics else set()
        if self._new_fact(unaddressed(line_text), topics):     # a number or a name not seen on it (review round 13)
            return True
        new = st - seen
        # review round 15: a short question has one or two content words ("How much does it cost?", "And the
        # timeline?"), so one new word of them is a new wording when it is plainly asked (WH); else new_ask_words_min
        short = len(st) <= int(self.cfg["new_ask_short_max"]) and is_question(unaddressed(line_text), WH)
        need = 1 if short else int(self.cfg["new_ask_words_min"])
        return len(new) >= need and len(new) / max(1, len(st)) >= float(self.cfg["new_ask_share_min"])

    def _new_fact(self, line_text: str, topics: List[Topic]) -> bool:
        anchors = set().union(*(t.anchors for t in topics)) if topics else set()
        return bool(line_anchors(line_text) - anchors)

    def brings_fact(self, card: dict, line_text: str, now: float, uid: str = "") -> bool:
        """The line has a number or a name its topic has not had (_new_fact on the card's one best topic)."""
        key, label = key_of(card)
        best = self._best(key, label, now, uid, card) if self.enabled and key else None
        return best is not None and self._new_fact(unaddressed(line_text), [best])

    def gated(self, trigger: str) -> bool:
        """The cards that answer a question or a topic; warnings (a new requirement, a promise, a wrong number) never."""
        return self.enabled and trigger_name(trigger) in set(self.cfg["triggers"])

    def judge(self, card: dict, line_text: str, now: float, uid: str = "", searched: bool = False,
              ours: bool = False, direct: bool = False, question: bool = False,
              now_topic: str = "") -> Tuple[Optional[str], bool]:
        """(why it is not shown or None, whether it is a re-ask on a topic shown in the window). A re-ask is never red.
        searched: an answer the engine searched by itself (no line of its own) passes with a number or a name the
        topic has not shown. ours: the trigger line is a teammate's, which is no re-ask on the other side's topic.
        direct: a direct question to the PM; on a covered topic it still passes as a re-ask when asked in new words.
        question: the router (or the heard check) took the trigger line for a question, "?" or not."""
        if not self.enabled:
            return None, False
        key, label = key_of(card)
        if not key:
            return None, False
        best = self._best(key, label, now, uid, card)
        if best is None:
            return None, False
        hits = [best]                           # the cap, the cover and the window of that one topic
        # PB-248: the PM's answer aloud holds follow-ups for cover_window_s (the old 3 minutes), not the whole window
        covered = best.covered_at is not None and now - best.covered_at <= float(self.cfg["cover_window_s"])
        # review round 8: held repeats keep a topic alive (alive_on_repeat), so a topic the other side asks about
        # without a break gets one card per window_s since its last shown one, as a re-ask (orange, never red), and is
        # never held for good; not once the PM answered it (covered), not on a teammate's line, not a search's answer
        shown = best.shown_at if best.shown_at is not None else best.last_at
        talk = ours and best.theirs             # a teammate talking on the other side's question asks nothing again
        due = not (searched or covered or talk) and now - shown >= float(self.cfg["window_s"])
        if due:
            why = None
        elif best.reasks >= int(self.cfg["reask_max"]):
            # the topic had its re-asks (1 + reask_max cards in its window); a direct question to the PM with a number
            # or a name not seen on it is a new fact and still passes, as on a covered topic (review round 8; the line
            # itself a question: the model labels a remark to the PM a direct question too)
            fresh = (direct and not talk and not searched and (question or is_ask(line_text))
                     and self._new_fact(unaddressed(line_text), hits))
            why = None if fresh else "topic_repeat"
        elif searched:
            # a topic whose cards only put the answer off has no answer yet: the search's answer is the first one
            fresh = (best.deferred and not best.answered and not covered) or self._new_fact(claim_text(card), hits)
            why = None if fresh else ("topic_covered" if covered else "topic_repeat")
        elif covered:
            # PB-248: the PM's answer covers the question its card answered; a direct question to the PM that is
            # another question on the topic still gets its card (call review: a useful follow-up tip was held)
            # (both ways: a long new question that holds the short answered one is still another question; a check of
            # the answer, "Are you sure?", has under 3 content stems and asks nothing new)
            body = stems(" ".join(w for w in _words(ask_body(unaddressed(line_text))) if w.lower() not in ASK_ONLY))
            other_q = bool(best.asked) and len(body) >= 3 and not any(
                q and same_question(q, line_text, float(self.cfg["same_question_min"]))
                and same_question_both(q, line_text, float(self.cfg["same_question_min"])) for q in best.asked.values())
            fresh = self._new_fact(unaddressed(line_text), hits) or (
                direct and not ours and (other_q and (question or is_ask(line_text)) or self.new_ask(line_text, hits, question)))
            why = None if fresh else "topic_covered"
        elif ours and any(t.theirs for t in hits):
            why = "topic_repeat"                # a teammate talking on the client's question does not ask it again
        else:
            why = None if self.new_ask(line_text, hits, question) else "topic_repeat"
        # PB-248 (owner 11.12): a question first asked more than question_stale_s ago is not repeated once the call
        # picture's topic (now_topic) is another one; a new number or name on it still passes as a new fact
        if (not why and now_topic and now - best.first_at > float(self.cfg["question_stale_s"])
                and not near(" ".join(str(card.get(k) or "") for k in ("topic", "q", "gist")), now_topic)
                and not self._new_fact(unaddressed(line_text), hits)):
            why = "topic_old_question"
        if why and self.cfg["alive_on_repeat"]:  # still asked about: the window runs from now, the card is in Earlier
            best.last_at = max(best.last_at, now)
        return why, True

    def _opposite(self, s: Shown, card: dict, line_text: str) -> bool:
        return contradicts(s.card, card, int(self.cfg["contradiction_anchors_min"]), float(self.cfg["topic_overlap_min"]),
                           s.q, question_of(card, line_text), float(self.cfg["same_question_min"]))

    def contradiction(self, card: dict, now: float, uid: str = "", line_text: str = "") -> Optional[str]:
        """line_text: the card's trigger line (what it answers), else its q."""
        if not self.enabled:
            return None
        w = float(self.cfg["contradiction_window_s"])
        for s in self.shown:
            if s.uid != uid and now - s.at <= w and self._opposite(s, card, line_text):
                return "contradicts"
        return None

    def contradicted(self, card: dict, now: float, uid: str = "", line_text: str = "") -> List[Shown]:
        """The cards shown in the last minute that this one says the opposite of. For an answer to the PM's own
        question (never held): the engine takes these away, so the two are never on screen together."""
        if not self.enabled:
            return []
        w = float(self.cfg["contradiction_window_s"])
        return [s for s in self.shown if s.uid != uid and s.card is not card and now - s.at <= w
                and self._opposite(s, card, line_text)]

    # ---- the bookkeeping
    def record(self, card: dict, line_text: str, now: float, uid: str = "", reask: bool = False,
               theirs: bool = False, opens: bool = True) -> None:
        """A card is on screen (a streamed gist too, then its full card under the same uid): its topic is fresh
        again; reask: it was shown as a re-ask (judge said so), counted once per uid; theirs: its trigger line is the
        other side's. opens False: a warning or a tip from the PM's own line (never held) is kept for the
        contradiction check only; it answers no topic, so a direct question after it is judged as new (review round
        5). Its streamed gist, recorded before the trigger was known, leaves the topic it opened."""
        if not self.enabled:
            return
        uid = uid or "_" + str(id(card))      # "_": no uid of its own, a retract can not take it away
        self.shown = [s for s in self.shown if s.uid != uid and now - s.at <= float(self.cfg["contradiction_window_s"])]
        self.shown.append(Shown(uid, now, card, question_of(card, line_text)))
        w = float(self.cfg["window_s"])
        self.points = [p for p in self.points if now - p.at <= w and p.uid != uid]
        if not uid.startswith("_") and point_text(card):
            # fix round 3: a "what is going on" card (topic_primer) from the PM's own line opens no topic, but a later
            # card on the same point (meaning or words, below) still takes its place
            if opens or str(card.get("trigger") or "") == "topic_primer":
                self.points.append(Point(uid, now, stems(point_text(card)), point_text(card), own=not opens))
        if not opens:
            for t in self.topics:
                t.uids.discard(uid)
            self.topics = [t for t in self.topics if t.uids]
            return
        # a topic past its window is never matched again (judge, cover): dropped, not rescanned on every card
        self.topics = [t for t in self.topics if now - t.last_at <= w or uid in t.uids]
        key, label = key_of(card)
        if not key:
            return
        text = card_text(card) + " " + str(line_text or "")
        seen = key | stems(text)
        # wider than _new_fact reads a later line (more anchors only hold more): a name that opens the asked line or
        # the topic label is the topic's too, so "Okta" said first and then mid-sentence is no new name
        anchors = line_anchors(text) | _names(str(line_text or "")) | _names(str(card.get("topic") or ""))
        answer = stems(claim_text(card))
        claim = claim_text(card).strip()
        defers = bool(DEFER.search(claim.replace("’", "'")))
        states = bool(claim) and not defers
        # its own topic (a streamed gist or a heard card recorded it under this uid), else the one topic judge decided
        # on: never a second topic, so a neighbour gets no re-ask, no uid and no fresh window from it
        hits = [t for t in self.topics if uid in t.uids]
        if not hits:
            best = self._best(key, label, now, uid, card)
            hits = [best] if best is not None else []
        q = question_of(card, line_text)
        if not hits:
            self.topics.append(Topic(set(key), seen, anchors, now, now, {uid}, answer=answer, theirs=theirs, label=label,
                                     shown_at=now, deferred=defers, answered=states, asked={uid: q}))
            return
        for t in hits:
            t.asked.setdefault(uid, q)
            t.deferred = t.deferred or defers
            t.answered = t.answered or states
            if reask and uid not in t.uids:
                t.reasks += 1
            t.seen |= seen
            t.anchors |= anchors
            t.answer |= answer
            t.theirs = t.theirs or theirs
            t.last_at = t.shown_at = now
            t.uids.add(uid)

    def replaced(self, uid: str) -> List[str]:
        """PB-248 (owner 11.12): a re-ask updates the topic's card instead of adding one. The uids of the earlier cards
        on the topic this uid was recorded on that answer the same question (same_question on their trigger lines or
        search questions; two questions on one topic keep two cards), never a "_" row (no card of its own)."""
        for t in self.topics:
            if uid in t.uids:
                q, m = t.asked.get(uid, ""), float(self.cfg["same_question_min"])
                # fix round 3: both questions' stems (same_question_both), as the PM-answer check: a short question
                # shares most of its few words with another question on the same thing ("who reads the report?",
                # "what if the report is late?")
                return sorted(u for u in t.uids if u != uid and not u.startswith("_") and q and t.asked.get(u)
                              and same_question(t.asked[u], q, m) and same_question_both(t.asked[u], q, m))
        return []

    def point_texts(self, uid: str) -> Tuple[str, List[Tuple[str, str]]]:
        """(this card's point, [(uid, point) of the earlier cards on screen in window_s]): what the engine asks the
        embedding model about, outside its lock (same_point)."""
        me = next((p for p in self.points if p.uid == uid), None)
        if me is None:
            return "", []
        return me.text, [(p.uid, p.text) for p in self.points if p.uid != uid and p.at <= me.at]

    def updates(self, uid: str, same_meaning: Iterable[str] = ()) -> List[str]:
        """PB-248 (owner 11.12): the earlier cards this one updates (they are taken away, it takes their place):
        the same question on its topic (replaced), the same point by meaning (same_meaning: uids the embedding model
        found, engine.same_point) or by words (the gists share point_overlap_min of the smaller one's stems, each with
        point_stems_min or more). The updated cards leave the points, so a third card on the point updates the second."""
        me = next((p for p in self.points if p.uid == uid), None)
        out = set(self.replaced(uid)) | set(same_meaning or ())
        if me is not None and not me.own:
            n, m = int(self.cfg["point_stems_min"]), float(self.cfg["point_overlap_min"])
            ask = relayed(me.text)
            for p in self.points:
                if not (p.uid != uid and p.at <= me.at and len(me.key) >= n and len(p.key) >= n
                        and len(me.key & p.key) / min(len(me.key), len(p.key)) >= m):
                    continue
                # fix round 3: two cards that pass on a question ("Mike asks: ...") make one point only when they pass
                # on one question; the asker and the thing asked about are shared by two questions on it ("who reads
                # the report?", "what if the report is late?")
                other = relayed(p.text)
                if ask and other and not same_question_both(ask, other, float(self.cfg["same_question_min"])):
                    continue
                out.add(p.uid)
        out ={u for u in out if u != uid and not u.startswith("_")}
        self.points = [p for p in self.points if p.uid not in out]
        return sorted(out)

    def forget(self, uid: str) -> None:
        """A retracted card: its topic is free again (a retracted gist must not silence a topic for minutes)."""
        if not uid:
            return
        self.shown = [s for s in self.shown if s.uid != uid]
        self.points = [p for p in self.points if p.uid != uid]
        keep = []
        for t in self.topics:
            t.uids.discard(uid)
            if t.uids:
                keep.append(t)
        self.topics = keep

    def cover(self, text: str, now: float, teammate: bool = False) -> None:
        """The PM or a teammate said the answer: a line (not a question) on a topic shown before that repeats words
        of its cards' answer (phrase, items) answers it. A teammate answers the other side's questions; on a talk
        among teammates (an internal call) their lines are the talk itself, only the PM's answer counts. The line must
        say a word of the topic itself (a shared date or name alone is another point), and covering does not restart
        the topic's window. A deferral ("let me check and get back to you", "я уточню") answers nothing."""
        if not self.enabled or len(_words(text)) < int(self.cfg["cover_words_min"]) or is_question(text) \
                or DEFER.search(text.replace("’", "'")):
            return
        st = stems(text)
        for t in self.topics:
            if teammate and not t.theirs:
                continue
            on_it = {x for x in t.key & st if not NUM.match(x)}
            if now - t.last_at <= float(self.cfg["window_s"]) and on_it and len(st & t.answer) >= int(self.cfg["cover_overlap_min"]):
                t.covered_at = now


def demote(card: dict) -> dict:
    """A re-ask is never red: orange, and the gist's red mark becomes the orange one."""
    if card.get("level") == "red":
        card["level"] = "orange"
        g = str(card.get("gist") or "")
        if g.startswith(("🎯", "🔴")):
            card["gist"] = "🟠" + g[1:]
    return card


def as_cfg(v) -> dict:
    """The gate's settings from a config value: a dict as is, a plain true or false as "enabled" (review round 5:
    "topic_gate": false left the gate on, true stopped the engine at start), anything else as none."""
    if isinstance(v, bool):
        return {"enabled": v}
    return dict(v) if isinstance(v, dict) else {}


def load_rules(root: Optional[Path] = None) -> dict:
    import yaml
    root = root or Path(__file__).resolve().parents[3] / "rules"
    p = root / "diet.yaml"
    d = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    return dict(DEFAULTS, **(d.get("topic_gate") or {}))


# ---------- replay on a saved call ----------
def team_names(speakers: dict) -> set:
    """Voices on the PM's side: a cluster marked team, or a roster entry marked team with the cluster's name (the
    order of the recorder's VoiceTracker.side_for, without the people library that lives on the Mac)."""
    roster = {str(r.get("name")): r.get("side") for r in (speakers.get("roster") or []) if isinstance(r, dict)}
    out = set()
    for sid, c in (speakers.get("clusters") or {}).items():
        if not isinstance(c, dict):
            continue
        side = c.get("side") or roster.get(str(c.get("name") or ""))
        if side == "team":
            out.add(sid)
    return out


def is_gated(r: dict) -> Optional[str]:
    """Which saved cards the gate sees: 'tip' (an automatic tip), 'auto' (an answer the engine searched by itself)
    or 'typed' (the answer to the PM's own question: never dropped as a repeat, still checked and remembered).
    Answers: 'heard' (the heard card), 'heard_answer' (its answer: only the contradiction check), 'searched' (an
    answer the engine searched by itself; replay turns one on a typed question's q into 'typed'), 'typed' (the
    answer to the PM's own question: never held, remembered)."""
    kind = r.get("kind")
    if kind == "tip":
        # HELP NOW (no uid; PB-119: "sos..." for an answer card and the model's update in its place), the wrap-up
        if not r.get("uid") or str(r.get("uid")).startswith(("wrap", "sos")):
            return None
        return "tip"
    if kind == "answer":
        if r.get("trigger") in ("heard", "heard_answer"):
            return r["trigger"]
        if r.get("auto") or str(r.get("gist") or "").startswith("🔎"):
            return "searched"
        return "typed"
    return None


def replay(recs: List[dict], lines: list, team: set, cfg: dict, trace: Optional[list] = None) -> Tuple[List[dict], List[dict]]:
    """(the rows a live gate would have written, the dropped cards with why). Lines and cards go in time order; a
    partial row is judged with its full row (the same uid) and both stay or go together. A saved row has no router
    signals, so a question without "?" is read by is_ask alone (the live gate also takes the router's)."""
    from .situation import hms_to_s
    gate = TopicGate(cfg)
    by_t: Dict[str, list] = {}
    for ln in lines:
        by_t.setdefault(ln.t, []).append(ln)

    def line_at(t: str, trigger: str):
        """The card's line: lines carry the second only, so when the PM and the other side spoke in one second, a
        question card's line is the other side's (review round 6: the PM's was taken and the repeat never held)."""
        at = by_t.get(t) or [None]
        if trigger in QUESTION_TRIGGERS:
            return next((ln for ln in at if ln.speaker != "me"), at[0])
        return at[0]
    full = {r["uid"]: r for r in recs if r.get("kind") == "tip" and r.get("uid") and not r.get("partial")}
    pending = sorted(((hms_to_s(ln.t) or 0, ln) for ln in lines if ln.speaker == "me" or ln.stag in team),
                     key=lambda x: x[0])
    out, dropped, decided = [], [], {}
    now_topic = ""
    # the PM's typed questions: a search on the same question (the one its answer said "searching" for, or the quiet
    # one the model asked for next to its answer) is the answer to the PM's question too, never held, and it takes
    # away the cards it contradicts (review round 10); an auto row (the engine's proactive search) stays gated
    typed_q = set()
    for r in recs:
        kind = is_gated(r)
        if kind == "typed" and r.get("q"):
            typed_q.add(str(r["q"]))
        elif kind == "searched" and not r.get("auto") and str(r.get("q") or "") in typed_q:
            kind = "typed"
        uid = r.get("uid") or ""
        if r.get("kind") == "situation" and r.get("topic"):
            now_topic = str(r["topic"])         # PB-248: the call picture's topic at this point of the call
        if r.get("kind") == "retract" and uid:
            gate.forget(uid)
            if decided.get(uid) is False:
                continue
            out.append(r)
            continue
        if kind is None:
            out.append(r)
            continue
        if uid and uid in decided:
            if decided[uid] is not False:
                out.append(decided[uid] if not r.get("partial") and isinstance(decided[uid], dict) else r)
            continue
        at = hms_to_s(str(r.get("at") or r.get("t") or "")[:8])
        if at is None:
            out.append(r)
            continue
        while pending and pending[0][0] <= at:
            t, ln = pending.pop(0)
            gate.cover(ln.text, t, teammate=ln.speaker != "me")
        card = full.get(uid, r) if r.get("partial") else r
        src = line_at(str(r.get("src") or ""), str(card.get("trigger") or ""))
        trigger = src.text if src is not None and kind in ("tip", "heard") else str(r.get("q") or "")
        own = kind == "tip" and (src is not None and src.speaker == "me" or not gate.gated(card.get("trigger") or "none"))
        line_of = kind in ("tip", "heard") and src is not None and src.speaker != "me"
        ours, theirs = line_of and src.stag in team, line_of and src.stag not in team
        why, rep = None, False
        if kind == "typed" or own:              # the PM asked, a warning, the PM's own line: shown, remembered
            pass
        elif kind == "heard_answer":
            why = gate.contradiction(card, at, uid, trigger)
        else:
            why, rep = gate.judge(card, trigger, at, uid, searched=kind == "searched", ours=ours,
                                  direct=str(card.get("trigger") or "") in DIRECT,
                                  now_topic=now_topic if kind in ("tip", "heard") else "")
            why = why or gate.contradiction(card, at, uid, trigger)
        if trace is not None:
            trace.append((r.get("at"), kind, why, rep, trigger, card))
        if why:
            dropped.append(dict(card, _why=why))
            if uid:
                decided[uid] = False
            continue
        if rep:
            card = demote(dict(card))
        gate.record(card, trigger, at, uid, reask=rep, theirs=theirs, opens=not own)
        upd = gate.updates(uid) if uid and not own and kind == "tip" else []   # as the engine: tips (_tip_diet)
        if upd:                                 # PB-248: the same point updates its card (the engine retracts the old)
            card = dict(card, _update_of=upd)
        if kind == "typed":                     # never held: the cards it says the opposite of are taken away
            for s in gate.contradicted(card, at, uid, trigger):
                gate.forget(s.uid)
                n = len(out)
                out[:] = [x for x in out if not (x is s.card or (not s.uid.startswith("_") and x.get("uid") == s.uid))]
                if len(out) < n:
                    dropped.append(dict(s.card, _why="contradicted_later"))
                if not s.uid.startswith("_"):
                    decided[s.uid] = False
        if uid:
            decided[uid] = card
        out.append(dict(r, level=card.get("level"), gist=card.get("gist")) if r.get("partial") else card)
    return out, dropped


def _counts(rows: List[dict], cfg: dict) -> dict:
    """tips+answers as shown (once per uid, partial rows folded into their card) and cards per topic by this gate's
    matcher (a card joins the first earlier group it matches), the clustering behind "cards per topic"."""
    seen, cards = set(), []
    for r in rows:
        if is_gated(r) is None or r.get("partial"):
            continue
        k = r.get("uid") or (r.get("src"), r.get("at"), r.get("gist"))
        if k in seen:
            continue
        seen.add(k)
        cards.append(r)
    groups: List[List[set]] = []
    for c in cards:
        key, label = key_of(c)
        if not key:
            continue
        for g in groups:
            if any(same_topic(key, k, label and kl, float(cfg["topic_overlap_min"])) for k, kl in g):
                g.append((key, label))
                break
        else:
            groups.append([(key, label)])
    sizes = sorted((len(g) for g in groups), reverse=True)
    return {"tips_and_answers": len(cards), "tips": sum(1 for c in cards if c.get("kind") == "tip"),
            "answers": sum(1 for c in cards if c.get("kind") == "answer"),
            "red": sum(1 for c in cards if c.get("level") == "red"), "topics": len(groups), "per_topic_top": sizes[:6]}


def _lag_p95(md: Path, tips: Path, rules: dict) -> Optional[int]:
    from . import quality
    from .report import jl, pct
    recs = jl(tips)
    first = quality.first_shown(recs)
    lags = [x for x in (quality.card_lag(c, first, rules["lag_cap_s"]) for c in quality.tip_cards(recs)) if x is not None]
    p = pct(lags, .95)
    return None if p is None else int(round(p))


def me_label(md: Path) -> str:
    """The PM's label from the transcript head ("- Channels: Me = microphone, ..."), "Me" when there is none."""
    head = Path(md).read_text(encoding="utf-8", errors="replace")[:2000] if Path(md).exists() else ""
    m = re.search(r"^- Channels:\s*(.+?)\s*=\s*microphone", head, re.M)
    return m.group(1).strip() if m else "Me"


def load_saved(md: Path, cfg: Optional[dict] = None) -> Tuple[Path, List[dict], List[dict], List[dict]]:
    """(tips file, its rows, the rows after the gate, the dropped cards) of a saved call."""
    from . import call_layout
    from .report import jl
    from .transcript import load_call
    md = Path(md)
    tips = call_layout.sidecar_of(md, ".tips.jsonl")
    spk = call_layout.sidecar_of(md, ".speakers.json")
    speakers = json.loads(spk.read_text(encoding="utf-8")) if spk.exists() else {}
    recs = jl(tips)
    after, dropped = replay(recs, load_call(md, me_label(md)), team_names(speakers), cfg or load_rules())
    return tips, recs, after, dropped


def compare(md: Path, cfg: Optional[dict] = None) -> dict:
    """Before (the call's own tips file) and after (the same cards through the gate), with CQ2's numbers for both."""
    from . import quality
    md = Path(md)
    cfg = cfg or load_rules()
    qr = quality.load_rules()
    tips, recs, after, dropped = load_saved(md, cfg)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "after.tips.jsonl"
        f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in after), encoding="utf-8")
        res = {}
        for name, path, rows in (("before", tips, recs), ("after", f, after)):
            q = quality.compute(md, tips=path, rules=qr)["local"]
            res[name] = dict(_counts(rows, cfg), cq2={k: q[k] for k in ("tips_shown", "repeats", "max_per_topic", "topics",
                                                                         "tip_lag_p50_s", "tip_lag_p90_s", "rated", "used",
                                                                         "partly", "not_useful", "hidden", "pinned")},
                             tip_lag_p95_s=_lag_p95(md, path, qr))
    why: Dict[str, int] = {}
    for x in dropped:
        why[x["_why"]] = why.get(x["_why"], 0) + 1
    res["dropped"] = why
    res["_dropped"] = dropped
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--md", required=True, help="the call's transcript (<stem>.app.md)")
    ap.add_argument("--json", action="store_true", help="print the numbers only")
    ap.add_argument("--dropped", action="store_true", help="also list the dropped cards (time, why, gist): call text, keep it off the repo")
    a = ap.parse_args(argv)
    res = compare(Path(a.md))
    dropped = res.pop("_dropped")
    print(json.dumps(res, ensure_ascii=False, indent=None if a.json else 2))
    if a.dropped:
        for x in dropped:
            print(x.get("at"), x["_why"], x.get("level"), "|", x.get("topic") or x.get("q"), "|", str(x.get("gist"))[:80])
    return 0


if __name__ == "__main__":
    sys.exit(main())
