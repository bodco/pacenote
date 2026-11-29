"""PB-107 (owner 25.11): the brief guard. The ready phrase of a tip (the sentence the PM says to the other side) keeps
the brief's rules: its "do not say" and "do not promise" items, the dates of its facts, the facts it gives as done and
the things it marks as outside our control. Pure text matching on the brief, parsed once when it is loaded: no model
call, no file read on the tip path.

A sentence of the phrase that breaks a rule is cut; a day word ("today", "yesterday") that does not match the date of
its fact is replaced by that date. A tip whose whole phrase breaks a rule loses the phrase; the engine drops it when
nothing else is left and logs the rule (timing outcome "brief_rule"). The engine checks the gist the same way where
it is the line to say: an answer's, and a tip's whose phrase is gone. The brief's main goal (the ask) is a card when
the other side opens its topic (Guard.goal_hit).

`python -m livetips_m0.brief_guard --md <call>.app.md` replays a saved call: every shown phrase through the guard.
"""
import argparse
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

DEFAULTS = {"enabled": True, "goal_cooldown_s": 300, "lexicon": {}}

TOKEN = re.compile(r"\d+(?:[.,:]\d+)*|[^\W\d_]+", re.U)
# review round 11: a Ukrainian apostrophe is part of its word ("зобов'язання" is one word, not two stems), in any glyph
APOS = re.compile(r"(?<=[а-яіїєґ])['’ʼ](?=[а-яіїєґ])", re.I | re.U)
NO_VALUE = re.compile(r"\b(?:not|never|won't|can't|cannot|don't|without|no|не|без)\b", re.I | re.U)
LATIN =re.compile(r"^[a-z]+$")
CYR = re.compile(r"[\u0400-\u04ff]")
SENT = re.compile(r"(?<=[.!?;])\s+")
CITE = re.compile(r"\s*\[\d+(?:,\s*\d+)*\]|<!--.*?-->")
LABEL = re.compile(r"^\*\*(.+?):\*\*\s*")
CONFLICT = re.compile(r"\((?:джерела розходяться|sources disagree|перевірити|check|conflict|застаріло|old)\)", re.I)

# the brief's own cues
SAY = re.compile(r"\b(?:do not|don't|never|not to)\s+(?:say|mention|show|name|tell|discuss|talk about|call)\b|"
                 r"\bне\s+(?:згадува\w*|згадуєм\w*|згадуйте|кажемо|казати|кажіть|говори\w*|називати|називаємо|називає|"
                 r"називайте|показува\w*|показуєм\w*|розповіда\w*|обговорюємо|обговорювати)\b", re.I | re.U)
PROMISE = re.compile(r"\b(?:do not|don't|never|not to)\s+promise\b|\bне\s+обіця(?:ти|ємо|йте|й)\b|\bбез\s+обіцян\w*",
                     re.I | re.U)
# review round 3: who must not be told is no topic ("Do not tell the client", "Клієнту не казати", "tell Mike about it")
TELL = re.compile(r"(?:tell|казати|кажемо|кажіть|говори\w*|розповіда\w*)$", re.I | re.U)
AUDIENCE = {"the", "a", "our", "to", "client", "clients", "customer", "customers", "them", "him", "her", "us",
            "anyone", "anybody", "клієнту", "клієнтам", "клієнтові", "замовнику", "замовникам", "їм", "йому", "їй"}
TO_AUDIENCE = re.compile(r"\s+(?:to\s+(?:the\s+)?(?:client|clients|customer|customers|them|him|her)|"
                         r"клієнту|клієнтам|клієнтові|замовнику|їм|йому|їй)\b", re.U)
TO_NAME = re.compile(r"\s+to\s+([A-Z][a-z]+)\b")
# words of rules/diet.yaml that are a subject of their own next to a banned topic ("The invoice is due on Friday");
# work words (an update, a migration, a version) may be the topic's own work, so they never are
SUBJECT_KEYS = {"#invoice", "#payment", "#webhook"}
PROMISE_ONLY = {"#estimate"}                      # a value of a "do not promise" item, a topic elsewhere
BACK = re.compile(r"\b(?:of it|for it|that is|that's|it is|it's|it will|it would|для неї|на неї)\b", re.I | re.U)
PRON_REF = {"це", "цього", "it", "this", "that", "нічого"}
NEG_AFTER = re.compile(r"\s+(?:і|й|та|and|but|але)\s+(?:не|not|do not|don't)\s", re.I | re.U)
EXCEPT = re.compile(r"\b(?:понад|крім|окрім|beyond|except|other than|apart from)\b", re.I | re.U)
QUOTED = re.compile(r"[«\"“]([^»\"”]{3,80})[»\"”]")
GOAL_LINE = re.compile(r"^\*\*(?:Мета|Ціль|Goal|Purpose):\*\*\s*(.+)$", re.I | re.U)
HEDGE = re.compile(r"^(?:likely|probably|maybe|perhaps|ймовірно|імовірно|мабуть|можливо|найімовірніше|"
                   r"скоріше за все)\s*[:,]\s*", re.I | re.U)
MAIN_GOAL = re.compile(r"(?:головна мета(?: дзвінка)?|основна мета|main goal|the ask)\s*[:\-]\s*(.+)", re.I | re.U)
DONE = re.compile(r"\b(?:оновлено|закрито|закриті|виправлено|прибрано|видалено|розгорнуто|скасовано|зроблено|завершено|"
                  r"оновив|оновили|видалив|видалили|розгорнув|розгорнули|прибрав|прибрали|закрили|виправили|"
                  r"перевірено|перевірили|done|fixed|closed|upgraded|updated|removed|deployed|resolved|completed|patched|"
                  r"checked)\b", re.I | re.U)
OPEN = re.compile(r"\b(?:не|ще не)\s+\w+(?:но|то|ний|на|ні)\b|\bнемає\b|\bнема\b|\bпрострочен\w*|\bчекаємо\b|"
                  r"\bnot (?:yet )?(?:done|fixed|created|paid|confirmed|closed|resolved|built|started)\b|\bpending\b|"
                  r"\bwaiting\b|\boverdue\b", re.I | re.U)
OUTSIDE = re.compile(r"\bмовчить\b|\bне відповіда\w*|\bвідповід\w*(?:\s+\S+){0,5}?\s+(?:ще\s+)?(?:немає|нема)\b|"
                     r"\bчекаємо(?:\s+\S+){0,2}\s+відповід\w*|\bдо відповіді\b|\bзалежить від (?!нас)|"
                     r"\bпоза нашим контролем\b|\bне від нас\b|\bне залежить від нас\b|\boutside (?:of )?our control\b|"
                     r"\bnot (?:in|under) our control\b|\bout of our hands\b|\bdepends on (?!us)|"
                     r"\bwaiting (?:for|on) (?:their|an?|the) (?:answer|reply|response|approval)\b|"
                     r"\bno (?:answer|reply|response) (?:yet|from)\b|\bhas(?:n't| not) (?:answered|replied|responded)\b",
                     re.I | re.U)
# review round 10: the cues whose subject is the party itself ("Keyhaven (Sarah) has not replied", "Bluebird мовчить")
REPLY_CUE = re.compile(r"мовчить|не відповіда|has(?:n't| not) (?:answered|replied|responded)", re.I | re.U)
DATE_DM = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?!\.?\d)")
CONDITION = re.compile(r"\b(?:коли|як тільки|після того,? як|щойно|when|once|after|as soon as|if|якщо)\s+(?:\S+\s+){0,5}?$",
                       re.I | re.U)
# review round 6: a sentence of the brief that asks, and the words before a done verb that make it a need or a plan
ASKED = re.compile(r"\?[\W\d_]*$|^\W*(?:чи|is|are|was|were|did|does|whether)\b", re.I | re.U)
NEEDED = re.compile(r"\b(?:must|should|needs? to|has to|have to|will|shall|is to|are to|має|мають|треба|потрібно|"
                    r"необхідно|повинн\w*|слід|буде|будуть)\b(?:\s+\S+){0,2}?\s*$", re.I | re.U)
DATE_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
# review round 1: a version is no date ("оновлено до версії 8.3", "iOS build 2.3", "Node 20.11", "upgraded to 1.12")
VERSION_BEFORE = re.compile(r"(?:\bv|\bver\.?|\bversions?|\bbuild|\breleases?|\bверсі\w*|\bреліз\w*|\bбілд\w*|\bзбірк\w*|"
                            r"\b(?:upgrad|updat|bump|оновл|онови)\w*\s+(?:\S+\s+){0,2}?(?:to|до))\s*$", re.I | re.U)
NAME_BEFORE = re.compile(r"\b([A-Za-z][A-Za-z]*[A-Z][A-Za-z]*|[A-Z][A-Za-z]+)[\s-]+$")
NOT_PRODUCT = {"on", "since", "by", "from", "until", "before", "after", "as", "of", "at", "in", "till", "the"} | {
    m.lower() for m in ("January February March April May June July August September October November December "
                        "Monday Tuesday Wednesday Thursday Friday Saturday Sunday").split()}
# review round 3: "let's meet / talk / sync on Phase 4 next week" dates the talk, not Phase 4; "the price sync" is no talk
MEETING = re.compile(r"\b(?:call|meeting|meet|talk|discuss\w*|demo|catch-up|let'?s sync|sync (?:up|on|about)|дзвін\w*|зустріч\w*|"
                     r"зустрін\w*|поговор\w*|обговор\w*)\b", re.I | re.U)
NOT_NAME = {"we", "our", "new", "all", "both", "each", "also", "today", "yesterday", "last", "now", "here", "this"}
# review round 10: where a word starts a sentence part, as any word may be capitalized there; links and mails are no
# words of the brief's text
SEGMENT = re.compile(r"[:()\[\]\"«»“”]|\s[-\u2013]\s", re.U)
URLISH = re.compile(r"\S+@\S+|\b(?:https?://|www\.)\S+|`[^`]*`|\b[\w.-]+\.(?:com|io|org|net|dev|app|ai)\b\S*", re.I | re.U)
DATE_WORDS = {"deadline", "due", "eta", "date", "dated", "until", "till"}
# the work itself: "the Gatewall fix", "the Gatewall patch" are the done fact, not other work
ACTION = {"fix", "fixes", "patch", "patches", "update", "updates", "upgrade", "upgrades", "rollout", "deployment",
          "deploy", "#patch", "#update", "#migration"}
STARTS = re.compile(r"\b(?:start\w*|begin\w*|ship\w*|deliver\w*|launch\w*|release\w*|ready|live|done|почн\w*|стартує|"
                    r"запуст\w*|готов\w*)\b", re.I | re.U)

# the phrase's cues
COMMIT = re.compile(r"\b(?:i will|i'll|we will|we'll|we can(?!'t|not)|i can(?!'t|not)|let me|i'm going to|we're going to|i am going to|"
                    r"we are going to|get you|give you|send you|promise|guarantee|"
                    r"зробимо|зроблю|надішлю|надішлемо|дам|дамо|повернусь|повернуся|повернемося|назву|назвемо|можемо|"
                    r"обіцяю|гарантую|буде готов\w*)\b", re.I | re.U)
NEGATED = re.compile(r"\b(?:not|never|won't|can't|cannot|don't|without|no)\s+(?:\w+\s+){0,4}?(?:promis\w*|commit\w*|dates?|deadlines?)\b|"
                     r"\bbefore (?:we|i) (?:commit|promise)\w*|\b(?:не|без|не можу|не можемо)\s+(?:\w+\s+){0,2}?(?:обіця\w*|дат\w*|термін\w*)",
                     re.I | re.U)
DATE_VALUE = re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|"
                        r"january|february|march|april|june|july|august|september|october|november|december|"
                        r"next (?:week|month)|end of (?:the )?(?:day|week|month)|within \d+ (?:days?|weeks?)|"
                        r"in \d+ (?:days?|weeks?)|понеділ(?:ок|ка|ку)|вівтор(?:ок|ка|ку)|серед(?:а|у|и|ою)|четвер(?:а|у|ом)?|"
                        r"п['’]ятниц(?:я|і|ю)|субот(?:а|и|у)|неділ(?:я|і|ю)|завтра|наступного тижня|"
                        r"до кінця (?:дня|тижня|місяця)|(?:січ|берез|квіт|трав|черв|лип|серп|верес|жовт|груд)(?:ень|ня|ні)|"
                        r"лют(?:ий|ого|ому)|листопад(?:а|і)?)\b|"
                        # review round 5: "15.12.2026" and "2026-12-15" too; "8.3.1" stays a version
                        r"(?<![\d.])(?!24/7\b)\d{1,2}[./]\d{1,2}(?:\.20\d\d(?![\d.]\d)|(?!\d|\.\d))|\b20\d\d-\d\d-\d\d\b",
                        re.I | re.U)
COMPLETE = re.compile(r"\b(?:done|ready|live|fixed|finished|resolved|working|готов\w*|запрац\w*|зроблен\w*)\b", re.I | re.U)
# review round 7: a comparison names no exception of a free promise ("at no cost, like we did with Gatewall")
COMPARE = re.compile(r"\b(?:like(?!\s+to\b)|as with|same as|just as|as we did|як і|як із|як з|як для|так само як)\b[^,;]*",
                     re.I | re.U)
# the pronoun as the object of a free promise ("we will cover it once, at no cost"), not "when it is done"
PRON_OBJ = re.compile(r"\b(?:it|this|them|його|її|це|їх)\b(?=\s*(?:[,.;!?]|$|now\b|once\b|too\b|today\b|again\b|"
                      r"for free|free\b|at no\b|at our\b|безкоштовн|зараз\b|теж\b|один раз))", re.I | re.U)
# review round 7: who a "ready / live" word is said of: the words just before it, without the copula ("Bluebird will
# be live"); they stop at our own doing ("I can prepare a ready text", "I will have the Bluebird reminder ready")
COPULA = {"will", "be", "ll", "is", "are", "was", "going", "to", "should", "would", "shall", "must", "fully", "also",
          "then", "already", "completely", "буде", "будуть", "вже", "повністю", "теж", "також"}
DETERMINER = {"a", "an", "the", "our", "my", "your", "their", "its", "this", "that", "these", "those"}
OUR_DOING = {"i", "we", "you", "they", "me", "us", "can", "let", "have", "has", "get", "got", "prepare", "send", "draft",
             "write", "make", "put", "keep", "bring", "share", "я", "ми", "підготую", "підготуємо", "надішлю",
             "надішлемо", "зробимо", "зроблю", "матимемо", "матиму", "напишу", "напишемо"}
HOURS_VALUE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:-\s*\d+\s*)?(?:hours?|hrs?|h|год\w*|годин\w*)\b", re.I | re.U)
PRICE_VALUE = re.compile(r"\$\s?\d[\d,.]*|\b\d[\d,.\s]*\s?(?:usd|dollars?|долар\w*|грн|eur|євро)\b", re.I | re.U)
# in progress: a verb with an object ("we are patching it") and a state with none ("not upgraded yet")
# review round 14: the be-verb of any subject, and any adverb between it and the verb or "being" ("We are currently
# patching", "Gatewall is still being updated", "We are in the middle of patching"); "not" and "done" are no adverb
BE = r"(?:\b(?:am|is|are)|['’](?:re|m|s))\s+"
ADV = r"(?:(?:still|now|right now|also|already|again|just|busy|even|[a-z]+ly|in the (?:middle|process) of)\s+)*"
INPROG_VERB = re.compile(BE + ADV + r"(?:patching|fixing|working on|updating|upgrading|deploying|removing|resolving|"
                         r"closing|finishing|rolling out)\b|"
                         r"\b(?:will|going to) (?:patch|fix|update|upgrade|deploy|close)\b|"
                         r"\b(?:патчимо|виправляємо|оновлюємо|розгортаємо|закриваємо|працюємо над)\b", re.I | re.U)
# the subject words of a verb with no object that say nothing of what is patched ("we are patching now")
INPROG_WHO = {"we", "i", "they", "team", "us", "you", "ми", "я", "вони", "команда"}
INPROG_STATE = re.compile(r"\b(?:is|are)\s+" + ADV + r"being\s+" + ADV +
                          r"(?:patched|fixed|updated|upgraded|worked on|deployed|rolled out)\b|\bin progress\b|\bunderway\b|"
                          r"\bnot (?:yet )?(?:done|fixed|finished|closed|deployed|upgraded|updated|patched)\b|"
                          r"\bв роботі\b|\bу процесі\b|\bще не (?:оновлено|виправлено|закрито|зроблено)\b", re.I | re.U)
# review round 13: a state or a verb negated in its own clause confirms the done fact ("Gatewall is not in progress",
# "Nothing on Gatewall is in progress", "Ми більше не оновлюємо Gatewall"); the "not done" states are the slip itself
NEG_BEFORE = re.compile(r"(?:\bnot|n['’]t|\bno longer|\bnever|(?<!\w)не)(?:\s+(?:still|really|currently|actually|"
                        r"going to|вже|зараз))*\s+$", re.I | re.U)
NEG_SUBJ = re.compile(r"^\s*(?:nothing|none|no\s+\w+|ніщо|нічого)\b", re.I | re.U)
NEG_STATE = re.compile(r"^(?:not|ще не)\b", re.I | re.U)
# "not in progress yet", "ще не в роботі": not started, so not done either; the negation confirms nothing
NOT_YET = re.compile(r"\b(?:yet|ще)\b", re.I | re.U)
# review round 13: our delivery of the waiting party's work by a date ("We will ship Bluebird by Friday")
DELIVER = re.compile(r"(?:\b(?:will|shall|can|going to)|['’]ll)\s+(?:(?:also|then|still|be able to|try to)\s+)?"
                     r"(?:ship|deliver|integrate|finish|complete|launch|deploy|release|connect|enable|roll out|"
                     r"go live with|set up)\b|"
                     r"(?<!\w)(?:запустимо|запущу|інтегруємо|інтегрую|завершимо|завершу|підключимо|підключу|викотимо|"
                     r"випустимо|розгорнемо|здамо|закінчимо|закінчу)(?!\w)", re.I | re.U)


def negated_at(clause: str, after: str = "") -> bool:
    """The clause before a match negates it: "is not ", "isn't ", "вже не ", or a clause that opens with "nothing";
    never with "yet" or "ще" in the clause ("not in progress yet" says it has not started)."""
    rest = re.split(r"[,;:.!?]", after)[0]
    return bool(NEG_BEFORE.search(clause) or NEG_SUBJ.search(clause)) and not NOT_YET.search(clause + " " + rest)


# review round 8: "it" of a new issue, not of the done fact ("If anything else comes up, we will fix it")
NEW_ISSUE = re.compile(r"\b(?:if|in case|якщо|коли)\b[^,;.]*\b(?:anything|something|another|other|new|else|"
                       r"щось|інш\w*|нов\w*)\b", re.I | re.U)
INPROG_IT = re.compile(r"\bonce it is done\b|\bwhen (?:it is|it's) (?:done|fixed|ready)\b", re.I | re.U)
OBJ_END = re.compile(r"[,;:.!?]|\s(?:on|for|as|and|once|by|in|at|with|after|before|until|when|so|to|this week|"
                     r"і|й|та|на|для|до|коли|після)\s", re.I | re.U)
FOLLOW_UP = {"i", "we", "will", "ll", "i'll", "we'll", "can", "confirm", "let", "know", "tell", "inform", "notify",
             "come", "back", "write", "ping", "follow", "up", "and", "then", "as", "soon", "in", "writing", "also"}
OBJ_YOU = {"you", "them", "everyone", "everybody", "us", "him", "her", "client", "clients", "вас", "вам", "тебе", "клієнта"}
OBJ_PRON = {"it", "this", "that", "these", "those", "його", "її", "це", "їх"}
OBJ_FILL = {"the", "our", "your", "their", "a", "an", "now", "still", "currently", "right", "again", "yet", "all",
            "зараз", "ще", "наш", "наша", "наші", "наше", "вже",
            # where the done fact sits, not other work ("patching the Gatewall servers")
            "server", "servers", "instance", "instances", "environment", "environments", "everywhere", "prod",
            "production", "сервер", "сервери", "серверах", "серверів"}
DAYWORD = re.compile(r"\b(today|yesterday|сьогодні|вчора|учора)\b", re.I | re.U)
FUTURE = re.compile(r"\b(?:will|i'll|we'll|going to|shall|let me|буду|будемо|надішлю|напишу|зроблю|підтверджу|"
                    r"повернусь|повернуся)\b", re.I | re.U)
# review round 4: the words around a done verb that name no other work ("was upgraded since", "has been fixed as of")
NUM_AFTER = re.compile(r"[\s#№-]*\d+\b(?:\s*(?:,|and|or|&|і|й|та|або)\s*#?\d+\b)*", re.U)
NUM_BEFORE = re.compile(r"\b(\d+)(?:-?(?:й|а|та|ій|ої|ою|st|nd|rd|th))?\s*$", re.U)
DATE_FILL = {"was", "were", "has", "have", "had", "been", "got", "just", "already", "since", "as", "of", "until", "by",
             "from", "before", "after", "successfully", "fully", "finally", "було", "вже", "успішно",
             # who did it and which build: no other work ("Our team updated Gatewall", "the latest Gatewall version")
             "team", "latest", "newest", "new", "version", "versions", "build", "release", "everything", "команда",
             "остання", "останню", "нову", "версію", "версія"}
ANCHOR_PREP = re.compile(r"\b(?:as of|since|until|by|from|before|after)\s+$", re.I)
PEOPLE_LINE = re.compile(r"^(?:our side|their side|participants|учасники|хто вони|who they are|decision maker)",
                         re.I | re.U)
PEOPLE_MARK = re.compile(r"\((?:веде|відповідальний|owner|lead):\s*([^)]+)\)", re.I | re.U)
PRONOUN_OBJ = re.compile(r"^\s*(?:it|this|that|them|це|цього|його|її|їх)\b", re.I | re.U)
PRONOUN_END = re.compile(r"\b(?:it|this|that|це)\s*(?:\w+\s*)?$", re.I | re.U)
UNTIL = re.compile(r"\s(?:до|until|before|поки)\s", re.I | re.U)
WINDOW = re.compile(r"\b(?:within|in|after|протягом|через)\s+(?:the\s+)?(?:next\s+)?$", re.I | re.U)
# review round 8: the clauses of a sentence, and the future a "ready / live" word must stand in to be a date for them
CLAUSE_CUT = re.compile(r"[,;:]|\s(?:and|but|і|й|та|але)\s", re.I | re.U)
FUTURE_FRAME = re.compile(r"(?:\b(?:will|shall|going to|буде|будуть|матимемо|матиме|матиму|запрацює|запрацюють|"
                          r"запустимо|запустять)\b|'ll\b)", re.I | re.U)
DEADLINE = re.compile(r"\b(?:by|before|until|till|до|не пізніше)\s+(?:the\s+)?$", re.I | re.U)
YEAR = re.compile(r"\b(20\d\d)\b")
# review round 2: the clause a value is named in, and our own follow-up a date may belong to
CLAUSE = re.compile(r"[^,;]+")
FOLLOWUP_DATE = re.compile(r"\b(?:i will|i'll|we will|we'll|let me|i can|we can|i am going to|i'm going to)\s+"
                           r"(?:\w+\s+){0,2}?(?:send|confirm|come back|get back|follow up|share|write|update you|"
                           r"circle back|recap)\b|\b(?:надішлю|надішлемо|підтверджу|підтвердимо|повернусь|повернуся|"
                           r"повернемося|напишу|напишемо)\b", re.I | re.U)
# review round 9: a date that is ours, not given for the topic: asked of them ("I'll ask Bluebird for a date"), their
# own date passed on ("share their date once they reply"), or the day of our update about it ("update you on Phase 4
# on Monday")
# review round 12: "follow up with Boxwell on the date", "push Boxwell for a date" ask it of them too
# (a name right after "follow up with", "for a / their date" after push or press: "I'll follow up with a date for
# Boxwell" and "We will push Boxwell for Friday" give a date)
ASK_DATE = re.compile(r"\b(?:ask|asking|chase|chasing|request|requesting|nudge|ping|remind|check with|"
                      r"follow up with(?=\s+(?-i:[A-Z]))|"
                      r"(?:push|pushing|press|pressing)(?=\s+(?:\w+\s+){0,2}?for\s+(?:a|their|the)\s+(?:dates?|deadlines?)\b)|"
                      r"спитаю|спитаємо|запитаю|запитаємо|попрошу|попросимо|нагадаю|нагадаємо|уточню|уточнимо)\b",
                      re.I | re.U)
THEIR_DATE = re.compile(r"\b(?:their|їхн\w*)\s+(?:\w+\s+)?$", re.I | re.U)
ABOUT_AFTER = re.compile(r"^\s*(?:(?:to\s+)?(?:you|them|us)\s+|(?:до\s+)?(?:вас|вам|них)\s+)?"
                         r"(?:on|about|regarding|re|про|щодо)\b", re.I | re.U)
# review round 14: the shape of our own note as a follow-up's object ("a recap on X", "the X notes"): its prepositions,
# the deadline words before the date, and the words that make it a clause, not a noun ("a note that Phase 4 starts")
OBJ_PREP = {"on", "of", "about", "regarding", "re", "for", "in", "from", "по", "щодо", "про", "для", "у", "в"}
# what our note carries is a deliverable ("an email with the Phase 4 plan"), not a note about it
OBJ_WITH = {"with", "containing", "including", "plus", "з", "із", "зі"}
OBJ_TAIL = {"by", "on", "before", "until", "till", "at", "in", "the", "до", "не", "пізніше", "у", "в", "на"}
OBJ_CLAUSE = {"that", "when", "once", "if", "which", "who", "because", "so", "will", "is", "are", "be", "starts",
              "start", "що", "коли", "як", "якщо", "щоб", "буде", "почнеться"}
TO_VERB = re.compile(r"\b(?:to\s+(?!you\b|them\b|us\b|me\b)\w+|щоб)\b", re.I | re.U)
FIRST_PERSON = re.compile(r"\b(?:i|we|i'll|we'll|i'm|we're|let me|let's|let us|us|я|ми)\b", re.I | re.U)
# review round 12: a date word taken from them is theirs ("I'll get a date from Boxwell and forward it", "дату від
# Boxwell"), not a weekday ("a date from Monday")
DATE_FROM = re.compile(r"^\s+(?:from|від)\s+(?:them\b|них\b|(?:the\s+)?([A-Z][\w-]+))", re.U)
GIVE_YOU = re.compile(r"\b(?:get|give|send|bring)\s+(?:you|u)\b|\b(?:дам|дамо|надішлю|надішлемо)\s+(?:вам|тобі)\b",
                      re.I | re.U)
# review round 10 (fix 11): our commitment to the listener, the frame a date for the waiting item is promised in
# ("I will get you ...", "You will have ...", "I expect ...", "Я дам вам ...", "Ви матимете ...")
WE_COMMIT = re.compile(r"\b(?:i|we|you)(?:['’]ll|\s+will|\s+shall|\s+should|\s+can(?!['’]t|not)|\s+are going to|"
                       r"['’]re going to|['’]m going to|\s+am going to)\b|\blet me\b|\b(?:get|give|send|bring)\s+you\b|"
                       r"\b(?:i|we)\s+(?:expect|am expecting|are expecting)\b|\b(?:i['’]m|we['’]re)\s+expecting\b|"
                       r"(?<!\w)(?:дам|дамо|надішлю|надішлемо|передам|передамо|назву|назвемо|повідомлю|повідомимо|"
                       r"матимемо|матиму|матимете|отримаємо|отримаю|отримаєте|очікую|очікуємо)(?!\w)", re.I | re.U)
WE_NEG = re.compile(r"\b(?:not|never|no longer)\b|n['’]t\b|(?<!\w)(?:не|ні)(?!\w)", re.I | re.U)
# what we will have or get from them ("We will have the Boxwell export", "We will get Bluebird on board")
RECEIVE = re.compile(r"\s+(?:(?:also|then|still|finally)\s+)?(?:have|get|receive|obtain)\b", re.I | re.U)
RECEIVE_UK = {"матимемо", "отримаємо", "отримаю", "матимете", "отримаєте", "матиму"}
# our own step toward them ("get in touch with Bluebird", "reply to Bluebird", "email Bluebird"): its date is ours
CONTACT = re.compile(r"\b(?:get in touch|touch base|reach out|contact|e-?mail|write to|reply to|respond to|call|ping|"
                     r"chase|nudge|remind|follow up with|speak|talk|meet)\b|(?<!\w)(?:зв['’]яжусь|зв['’]яжуся|"
                     r"зв['’]яжемось|зв['’]яжемося|подзвоню|подзвонимо|напишу|напишемо|нагадаю|нагадаємо)(?!\w)",
                     re.I | re.U)
# the head of our own note about the topic, beside own_work ("send you an update on the fee plan by Friday")
NOTE_HEAD = {"update", "status", "оновлення", "статус"}
# the party's answer: "the Brightpay answer", "a reply from Bluebird", "відповідь Brightpay"
ANSWER_T = {"answer", "answers", "reply", "replies", "response", "responses", "feedback", "decision", "approval",
            "approve", "approves", "respond", "responds", "decide", "decides", "відпо", "рішен", "погод"}
# the words of a waiting line that name no item: its state, its answer, the time it has waited
WAIT_NOISE = ANSWER_T | {"waiting", "wait", "replied", "answered", "responded", "yet", "since", "still", "back", "heard",
                         "hear", "немає", "нема", "мовчи", "чекає", "чекаємо", "досі",
                         # how long it has waited ("for 3 months", "for a few weeks")
                         "day", "days", "week", "weeks", "month", "months", "year", "years", "while", "ages", "long",
                         "two", "three", "four", "five", "six", "several", "few", "couple", "over", "almost", "nearly",
                         "more", "than", "днів", "тижні", "тижня", "тижде", "місяц", "років", "кільк", "близь", "досі"}
# "it" or "their" in a clause points back at the party named before it ("Bluebird is open, I will get you a date for it")
PARTY_REF = re.compile(r"\b(?:it|them|their|they)\b|(?<!\w)(?:це|цього|його|її|їх|їхн\w*)(?!\w)", re.I | re.U)
WAIT_PREP = re.compile(r"\b(?:on|about|regarding|for|про|щодо|стосовно)\s+(.+?)(?=[,;.!?(]|$)", re.I | re.U)
# a label that sorts a line, not the item we wait for ("**Vendor:** Waiting for Brightpay")
WAIT_LABEL = {"vendor", "vendors", "partner", "partners", "client", "status", "risk", "risks", "blocker", "blockers",
              "open", "question", "questions", "waiting", "dependency", "dependencies", "external", "outside",
              "context", "note", "notes",
              # Cyrillic as the 5-letter stems terms() gives
              "вендо", "партн", "ризик", "блоке", "залеж", "відкр", "стату", "конте"}
SUBJECT_VERB = re.compile(r"\b(?:will|shall|is|are|'ll|буде|будуть)\b|'ll\b", re.I | re.U)
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

STOP = {"the", "and", "for", "with", "that", "this", "from", "have", "has", "will", "they", "them", "their", "what",
        "when", "which", "there", "been", "were", "your", "our", "ours", "also", "only", "just", "more", "than", "then",
        "into", "like", "some", "such", "very", "still", "about", "after", "before", "not", "never", "say", "mention",
        "promise", "you", "its", "are", "was", "can", "all", "any", "one", "but", "who", "how", "why", "yes", "out",
        "про", "щодо", "цього", "його", "їхні", "наших", "нашим", "також", "тільки", "лише", "якщо", "після", "перед",
        "через", "можна", "треба", "потрібно", "нічого", "нічо", "кажемо", "казат", "згаду", "назив", "обіця",
        "показ", "говор", "підні", "обгов", "розпо", "внутр", "окрем", "задач", "наступ", "ніколи", "почут", "думку",
        "думка", "отрим", "спита", "hear", "get", "obtain", "ask", "agree", "узгод", "домов", "дізна", "представ",
        "red", "flag", "next", "step", "status", "стату",
        # review round 11: no topic of a rule ("Do not promise anything that depends on ...", "яких немає")
        "anything", "something", "nothing", "everything", "depends", "depend", "немає", "яких",
        "others", "інших", "інші", "іншим"}
# review round 6: short function words that never stay in a "do not mention" group ("ключі на ML" is ключі and ML)
FUNC = {"на", "до", "за", "по", "від", "для", "під", "над", "при", "без", "із", "зі", "та", "чи", "це", "не", "ще",
        "як", "що", "ми", "ви", "їх", "to", "of", "in", "on", "at", "by", "or", "an", "as", "is", "it", "we", "no", "if",
        "be", "do", "so", "up"}
ENDINGS = {"", "а", "я", "у", "ю", "і", "и", "е", "є", "о", "ї", "й", "ом", "ем", "єм", "ів", "їв", "ей", "ам", "ям",
           "ами", "ями", "ах", "ях", "ою", "ею", "єю", "ій", "ої", "ий", "ого", "ому", "им", "их", "ими"}
ASK_STOP = {"почут", "думку", "думка", "думає", "отрим", "спита", "узгод", "домов", "дізна", "hear", "get", "obtain",
            "ask", "agree", "learn", "find"}


class Rule:
    __slots__ = ("id", "kind", "text", "values", "topic", "need", "exc", "groups", "quote", "about", "allowed", "bound", "whole", "item", "lone")

    def __init__(self, rid: str, kind: str, text: str, **kw):
        self.id, self.kind, self.text = rid, kind, text
        self.values: Set[str] = kw.get("values") or set()
        self.topic: Set[str] = kw.get("topic") or set()
        self.need = kw.get("need", 1)
        self.exc: Set[str] = kw.get("exc") or set()
        self.groups: List[Set[str]] = kw.get("groups") or []
        self.quote: str = kw.get("quote", "")
        self.about: Set[str] = kw.get("about") or set()      # the names of its label ("Stripe: status"): the phrase needs one
        self.allowed: Set[str] = set()                        # values the brief gives as facts on other topics (h:30)
        self.bound: Set[str] = kw.get("bound") or set()      # its numbers written next to a topic word ("Фазу 4")
        self.whole: Set[str] = kw.get("whole") or set()      # its Cyrillic words of 4 or 5 letters, written in full
        self.item: Set[str] = kw.get("item") or set()        # what an "outside" rule waits for ("the fee plan")
        self.lone: bool = kw.get("lone", False)              # the item names the wait without the party

    def brief(self) -> dict:
        return {"id": self.id, "kind": self.kind, "text": self.text[:100]}


def version_like(text: str, m, month: str, year: bool) -> bool:
    """A d.m that is a version, not a date: after a version cue or a product name, or a one-digit month without a
    year ("8.3"; a brief writes 08.03)."""
    if not year and len(month) < 2:
        return True
    before = text[:m.start()]
    if VERSION_BEFORE.search(before):
        return True
    n = NAME_BEFORE.search(before)
    # "Updated 12.03", "Deadline 20.03": a capitalized verb or date word is no product
    return bool(n) and n.group(1).lower() not in NOT_PRODUCT | NOT_NAME | DATE_WORDS and not DONE.fullmatch(n.group(1))


def unit_values(text: str) -> Set[str]:
    """The values a fact line gives with a unit, as "h:30" (hours) and "p:29" (a price)."""
    return {f"{unit}:{n}" for unit, rx in (("h", HOURS_VALUE), ("p", PRICE_VALUE))
            for m in rx.finditer(text) for n in re.findall(r"\d+", m.group().replace(",", ""))}


def date_value(sent: str):
    """A date named in a sentence (DATE_VALUE), a version number left out ("we moved to PHP 8.2")."""
    for m in DATE_VALUE.finditer(sent):
        g = m.group()
        if g[0].isdigit() and "-" not in g:       # an ISO date is never a version
            parts = re.split(r"[./]", g)
            month = parts[1]
            if version_like(sent, m, month.zfill(2) if "/" in g else month, len(parts) > 2):
                continue
        return m
    return None


def people_of(text: str) -> Set[str]:
    """The names of a people line or mark, Latin and Cyrillic (review round 4: "(відповідальний: Девід)")."""
    return {w.lower() for w in re.findall(r"\b[A-Z][a-z]{2,}\b|\b[А-ЯІЇЄҐ][а-яіїєґ']{2,}\b", text or "", re.U)}


def skeleton(name: str) -> str:
    """The first letter and the consonants of a name in Latin letters: Девід and David, Майк and Mike, Сара and Sarah,
    Грег and Greg, Джон and John, Емілі and Emily are one person."""
    lat = "".join(TRANSLIT.get(c, c) for c in name.lower()).replace("dzh", "j")
    return lat[:1] + re.sub(r"[aeiouyhw']", "", lat[1:])


TRANSLIT = dict(zip("абвгґдеєжзиіїйклмнопрстуфхцчшщьюя'",
                    ["a", "b", "v", "g", "g", "d", "e", "ie", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o",
                     "p", "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "iu", "ia", ""]))


def need_of(n: int) -> int:
    """Hits a topic of n terms needs: all of 1 or 2, else 60% (at least 2)."""
    return n if n <= 2 else max(2, math.ceil(0.6 * n))


def norm(s: str) -> str:
    return " ".join(TOKEN.findall(APOS.sub("", (s or "").lower())))


def call_date_of(path, brief: str = "", default: Optional[dt.date] = None) -> dt.date:
    """The call's date: the YYYY-MM-DD the call's files start with, else the brief's "When:" line, else today."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)", Path(str(path or "")).name)
    if not m:
        m = re.search(r"\*\*When:\*\*\s*(\d{4})-(\d\d)-(\d\d)", brief or "")
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    return default or dt.date.today()


class Guard:
    """The rules of one brief. check() cuts what breaks them out of a phrase; nothing here blocks or reads a file."""

    def __init__(self, brief: str, call_date: dt.date, cfg: Optional[dict] = None):
        cfg = dict(DEFAULTS, **(cfg or {}))
        self.call_date = call_date
        self.lex = [(k, re.compile(r"(?<![\w$])(?:" + "|".join(v) + r")(?![\w])", re.I | re.U))
                    for k, v in (cfg.get("lexicon") or {}).items() if v]
        # review round 9: no lexicon (no brief_guard block in rules/diet.yaml) is no guard: its rules would be bare
        # word bans ("годин" cut every sentence with hours)
        self.enabled = bool(cfg.get("enabled", True)) and bool(self.lex)
        ow = cfg.get("own_work") or []
        self.own_work = re.compile("|".join(f"(?:{w})" for w in ow), re.I | re.U) if ow else None
        self.rules: List[Rule] = []
        self._waits: Set[Tuple[frozenset, frozenset]] = set()   # the (party, item) of every "outside" rule made
        self.done: Set[str] = set()                   # subjects the brief gives as done (Latin names)
        self.dated: Dict[str, Set[dt.date]] = {}      # subject -> the dates of its done facts
        self.subjects: Set[str] = set()               # every subject a done or open fact speaks about
        self.open_terms: Dict[str, Set[str]] = {}     # subject -> the words of its facts still open ("price" of Stripe)
        self.done_terms: Dict[str, Set[str]] = {}     # subject -> the words of its done facts ("webhook" of Stripe)
        self.people: Set[str] = set()
        self._strong: Set[str] = set()                # words the brief shows as names (review round 10)
        self._lower: Set[str] = set()                 # words the brief writes in lowercase, never a name
        self.freq: Dict[str, int] = {}
        self.goal, self.goal_kw = "", set()
        if self.enabled and brief and brief.strip() != "(no brief)":
            self._parse(brief)

    # ---------- terms ----------
    def terms(self, text: str) -> Set[str]:
        low = APOS.sub("", (text or "").lower())
        out, spans = set(), []
        for key, rx in self.lex:
            for m in rx.finditer(low):
                out.add("#" + key)
                spans.append(m.span())
        for m in TOKEN.finditer(low):
            if any(a <= m.start() < b for a, b in spans):
                continue
            w = m.group()
            if w[0].isdigit():
                if not re.search(r"[.:]", w):          # a date or a time is no topic
                    out.add(w.replace(",", ""))
            elif LATIN.match(w):
                if len(w) >= 3 and w not in STOP:
                    out.add(w)
            elif len(w) >= 4 and w[:5] not in STOP and w not in STOP:
                out.add(w[:5])
        return out

    def group_terms(self, text: str) -> Tuple[Set[str], Set[str]]:
        """(the terms of a "do not mention" item, its words written in full). Review round 6: terms() drops a word under 3
        Latin or 4 Cyrillic letters, so "UX-збої" and "ключі на ML" left one stem that cut every sentence with it. A
        short word of a hyphenated word and an acronym stay, as "~ux", "~бот", "~ml"; a function word ("на") never
        does. A Cyrillic word of 4 or 5 letters is its own stem ("ключі"): written in full, not cut. The rule keeps
        that only for a one-word item, where the word alone cuts; a group of several keeps the stem ("ключів на ML")."""
        out = self.terms(text)
        for m in TOKEN.finditer(text or ""):
            w = m.group()
            low = w.lower()
            if w[0].isdigit() or low in out or low in STOP or low in FUNC or len(w) < 2:
                continue
            short = len(w) < 3 or (CYR.search(w) and len(w) < 4)
            hyph = text[m.start() - 1:m.start()] == "-" or text[m.end():m.end() + 1] == "-"
            if short and (hyph or (w.isupper() and len(w) <= 4)):
                out.add("~" + low)
        # a name ("Майку") keeps its stem: its forms are other words of the brief's people
        whole = {m.group().lower() for m in TOKEN.finditer(text or "")
                 if CYR.search(m.group()) and 4 <= len(m.group()) <= 5 and m.group()[0].islower()
                 and m.group().lower() in out}
        return out, whole

    @staticmethod
    def _short_hits(sent: str, g: Set[str], whole: Set[str]) -> Set[str]:
        """The short words and the whole words of a group a sentence names: a Latin one as a whole word ("UX", never
        inside "luxury"), a Cyrillic one in its forms: its base and a noun ending ("боті", "ключів", "ключами"; not
        "ключовою", "тегування")."""
        need = {t for t in g if t.startswith("~") or t in whole}
        if not need:
            return set()
        out = set()
        for w in (x.lower() for x in TOKEN.findall(sent or "") if not x[0].isdigit()):
            for t in need:
                b = t.lstrip("~")
                if w == b:
                    out.add(t)
                elif CYR.search(b):
                    # a 5-letter word drops its last vowel and then needs an ending ("ключі": "ключів", never "ключ");
                    # a shorter one only gets one ("бот": "боті"; "таке" is never "так")
                    cut = len(b) == 5 and b[-1] in "аяуюіиеєоїй"
                    base = b[:-1] if cut else b
                    end = w[len(base):]
                    if w.startswith(base) and end in ENDINGS and (end or not cut):
                        out.add(t)
        return out

    def adjacent(self, text: str, keys: Optional[Set[str]] = None) -> Set[str]:
        """The numbers a text writes next to a word of the lexicon ("Phase 4", "Phases 3 and 4", "Phase #4", "Фазу 4",
        "4 фаза", "у 4-й фазі"), of the given keys only when given. A value word is no label ("40 hours",
        "2027 цін")."""
        out: Set[str] = set()
        low = (text or "").lower()
        for key, rx in self.lex:
            if (keys is None or key in keys) and key not in ("date", "price", "hours", "budget", "free"):
                for m in rx.finditer(low):
                    n = NUM_AFTER.match(low[m.end():])
                    if n:
                        out |= set(re.findall(r"\d+", n.group()))
                    n = NUM_BEFORE.search(low[:m.start()])
                    if n:
                        out.add(n.group(1))
        return out

    def topic_terms(self, text: str, topic: Set[str], bound: Set[str], ts: Optional[Set[str]] = None) -> Set[str]:
        """The terms of a text as a topic sees them. Review round 4: a number the rule writes next to its topic word
        ("Фазу 4", bound) counts only next to that word in the text too: "We spent 4 hours on Phase 2" names no Phase
        4. A number the rule names on its own ("the contract for 2027") counts anywhere."""
        ts = self.terms(text) if ts is None else ts
        nums = bound & ts
        if not nums:
            return ts
        return ts - (nums - self.adjacent(text, {t[1:] for t in topic if t.startswith("#")}))

    def _latin(self, text: str) -> Set[str]:
        """The Latin names of a text (products, services): the subjects of facts. People are no subject."""
        return {w for w in (m.group().lower() for m in TOKEN.finditer(text or ""))
                if LATIN.match(w) and len(w) >= 3 and w not in STOP and w not in ("qa", "dev", "prod", "usd")
                and w not in self.people}

    def _names(self, text: str) -> Set[str]:
        """The proper names of a brief line (Gatewall, Paystream, GATEWALL): the subjects its facts speak about."""
        return {w.lower() for w in TOKEN.findall(text or "")
                if LATIN.match(w.lower()) and (w[0].isupper() or any(c.isupper() for c in w[1:]))} & self._latin(text)

    def _name_evidence(self, lines) -> None:
        """Review round 10: which capitalized words of the brief are names. A word is one when the brief writes it
        capitalized inside a sentence ("we moved to Paystream"), in capitals or mixed case (MFA, PayPal), in a Ukrainian
        sentence ("Gatewall оновлено"), or right before a done verb ("Gatewall updated"). A word the brief also writes in
        lowercase in an English sentence ("the client"), and one capitalized only where any word is (the first word of a
        sentence or a label: "Client portal login fixed", "**Current state:**"), is not. A word in capitals or in a
        Ukrainian sentence stays a name when an English sentence writes it in lowercase too ("NGINX", "Nginx оновлено"
        and "nginx upgraded")."""
        sure: Set[str] = set()
        lower: Set[str] = set()
        for lab, txt, _ in lines:
            for sent in SENT.split(URLISH.sub(" ", txt)):
                cyr = bool(CYR.search(sent))
                for seg in SEGMENT.split(sent):
                    toks = list(TOKEN.finditer(seg))
                    first = next((j for j, m in enumerate(toks) if not m.group()[0].isdigit()), None)
                    for j, m in enumerate(toks):
                        w = m.group()
                        lw = w.lower()
                        if not LATIN.match(lw):
                            continue
                        if w == lw:
                            if not cyr:
                                lower.add(lw)
                            continue
                        nxt = toks[j + 1].group() if j + 1 < len(toks) else ""
                        if cyr or sum(c.isupper() for c in w) > 1:
                            sure.add(lw)
                        elif j != first or DONE.fullmatch(nxt):
                            self._strong.add(lw)
            sure |= {w.lower() for w in TOKEN.findall(lab) if LATIN.match(w.lower())
                     and (CYR.search(lab) or sum(c.isupper() for c in w) > 1)}     # "**Paystream вебхук:**"
        self._lower = lower - sure
        self._strong |= sure

    def _name_ok(self, w: str) -> bool:
        return (w not in NOT_NAME | NOT_PRODUCT and not DONE.fullmatch(w) and not OPEN.fullmatch(w)
                and w not in self.people and w not in self._lower)

    def _subject_names(self, label: str, text: str, fallback: bool = False) -> Set[str]:
        """Review round 10: the subjects a fact line speaks about, one filter for the done, the dated and the waiting
        party: its text's names, and its label's (with fallback, the label's only when the text has none). The one
        word of a label counts when the text names it too ("**Stripe:** Stripe webhook fixed"; never "**Daily Stand
        Up:** ... (Stand Up notes)"), or when the text names nothing ("**Gatewall:** Updated to the latest version")."""
        words = [w.lower() for w in TOKEN.findall(label) if not w[0].isdigit()]
        lab = {n for n in self._names(label) if self._name_ok(n)}
        txt = {n for n in self._names(text) if self._name_ok(n)}
        out = {n for n in txt if n in self._strong or [n] == words}
        if fallback and out:
            return out
        return out | {n for n in lab if n in self._strong or (words == [n] and (n in txt or not txt))}

    def _wait_item(self, label: str, sent: str, who: Set[str]) -> Tuple[Set[str], bool]:
        """Review round 10 (fix 11): what a waiting line waits for, and whether it names the wait on its own: the words
        after its "on / about / for / про" ("on the fee plan", "про fee plan") do; its label ("**Export:**", when the
        label sorts nothing, as "Vendor" does) counts only next to the party ("the Boxwell export", never "the CSV
        export"). Never the party, its contact, a name, a date or the waiting itself ("for the reply from Bluebird")."""
        # the names the brief shows as names, in the label too ("**Red flag: Boxwell і Bluebird:**" names no item of Bluebird;
        # the capital of "**Fee plan:**" is no name)
        drop = who | self.people | self._names(sent) | (self._names(label) & self._strong)

        def keep(text: str) -> Set[str]:
            return {t for t in self.terms(text) if t not in drop and t not in WAIT_NOISE and not t.startswith("#date")
                    and not t[0].isdigit() and not DATE_VALUE.fullmatch(t)}
        item: Set[str] = set()
        for m in WAIT_PREP.finditer(sent):
            item |= keep(m.group(1))
        if item:
            return item, True
        if self.terms(label) & WAIT_LABEL:
            return set(), False
        return keep(label), False

    def _wait_named(self, text: str, r: Rule) -> bool:
        """The text names what rule r waits for. A rule with no item: its party. An item the line names in its text
        ("on the fee plan"): the item (all of it), or the party with its answer ("the Brightpay answer"). An item of the
        label only: the party, with the item or its answer ("the Boxwell export", never "the CSV export")."""
        t = self.terms(text)
        party = bool(r.topic & t)
        if not r.item:
            return party
        item = len(r.item & t) >= need_of(len(r.item))
        if r.lone:
            return item or (party and bool(t & ANSWER_T))
        return party and (item or bool(t & ANSWER_T))

    def _committed_date(self, sent: str, r: Rule) -> bool:
        """Review round 10 (fix 11): one structural rule for a date we promise for what rule r waits on. A date mark
        that is not ours, with our commitment before it in its clause ("I will get you", "You will have", "I expect",
        "I promise", "можемо"), no negation between them, and the clause naming what we wait for: the item or the
        party's answer ("I will get you the Brightpay answer by Friday", "You will have the Brightpay fee plan by
        Friday"), the date word for the party ("I will get you a date today, as soon as Bluebird replies"), or (for a
        line with no item) the party as what we will have or get ("We will have the Boxwell export by Friday"). Our
        own step toward them (a contact, a reminder, a call, our message about it) keeps its date."""
        sourced = self._sourced(sent)
        for at, value in self._date_marks(sent):
            if self._mark_ours(sent, at, value, sourced):
                continue
            start = max([c.end() for c in CLAUSE_CUT.finditer(sent[:at])] or [0])
            nxt = CLAUSE_CUT.search(sent, at)
            clause = sent[start:nxt.start() if nxt else len(sent)]
            if MEETING.search(clause):
                continue
            commit = max(list(WE_COMMIT.finditer(sent, start, at)) + list(COMMIT.finditer(sent, start, at)),
                         key=lambda c: c.start(), default=None)
            # a contact verb is no answer and names nothing ("I will reply to Bluebird by Friday")
            plain = CONTACT.sub(" ", clause)
            t = self.terms(plain)
            item = bool(r.item) and len(r.item & t) >= need_of(len(r.item))
            # the party in the clause, or named elsewhere in the sentence for "it" or the date word ("I will ask
            # Bluebird and give you a date on Friday")
            party = bool(r.topic & t) or bool((PARTY_REF.search(clause) or not value) and
                                              r.topic & self.terms(CONTACT.sub(" ", sent)))
            answer = party and bool(t & ANSWER_T)
            if r.item:
                named = (item and (r.lone or party)) or answer or (not value and party)
            else:
                received = bool(commit and (RECEIVE.match(sent[commit.end():at]) or
                                            commit.group().lower() in RECEIVE_UK))
                named = party and (answer or not value or received)
            if not named:
                continue
            # for an item the line names, anyone's future too ("Emily will get back to us with the fee plan by Friday")
            if commit is None and item and r.lone:
                commit = max(FUTURE_FRAME.finditer(sent, start, at), key=lambda c: c.start(), default=None)
            if commit is None or WE_NEG.search(sent[commit.start():at]):
                continue
            obj = sent[commit.end():at]
            if (CONTACT.search(obj) or self._own_work_in(obj)) and not (item or answer or not value):
                continue                          # "We will get in touch with Bluebird", "the Bluebird reminder"
            return True
        return False

    def _party_before(self, sent: str, m) -> Set[str]:
        """Review round 10: the name right before a "has not replied" cue is the party we wait for, its contact in
        brackets or not ("Keyhaven (Sarah) has not replied yet"); "Approval depends on ..." names no party."""
        if not REPLY_CUE.match(m.group()):
            return set()
        toks = TOKEN.findall(re.sub(r"\([^)]*\)", " ", sent[:m.start()]))
        w = toks[-1] if toks else ""
        return {w.lower()} if w[:1].isupper() and self._name_ok(w.lower()) and w.lower() in self._names(w) else set()

    # ---------- parse ----------
    @staticmethod
    def _lines(brief: str) -> Iterable[Tuple[str, str, Optional[bool]]]:
        """(label, text, conflict) of every bullet and paragraph line, up to the sources list. A checklist item (the
        agenda, the speech to read) has conflict None: it holds rules, never facts."""
        for raw in brief.splitlines():
            s = raw.strip()
            if re.match(r"^#+\s*(?:\d+\.\s*)?(?:Джерела|Sources|Conflicts and gaps|Конфлікти)", s, re.I):
                break
            if not s or s.startswith("#") or s.startswith(">"):
                continue
            check = bool(re.match(r"^[-*]\s+\[[ xX]\]", s))
            s = re.sub(r"^[-*]\s+(?:\[[ xX]\]\s+)?", "", s)
            conflict = bool(CONFLICT.search(s))
            s = CITE.sub("", s)
            m = LABEL.match(s)
            label, text = (m.group(1), s[m.end():]) if m else ("", s)
            yield label, CONFLICT.sub("", text).strip(), (None if check else conflict)

    def _parse(self, brief: str) -> None:
        lines = list(self._lines(brief))
        for lab, txt, _ in lines:                 # people: the participants' lines and "(lead: Mike)" marks
            if PEOPLE_LINE.match(lab):
                self.people |= people_of(txt)
            for who in PEOPLE_MARK.findall(txt):
                self.people |= people_of(who)
        # a person the brief names in Cyrillic is the same person in Latin letters in a fact ("David виправив ...
        # (відповідальний: Девід)"): never a subject of the fact. The first name of a label (its product or service,
        # "**Sure:**"; not "**Nginx: David**") never is
        skel = {s for s in (skeleton(p) for p in self.people if CYR.search(p)) if len(s) >= 2}
        if skel:
            labels = {m.group().lower() for m in (re.search(r"[A-Za-z]+", lab) for lab, _, _ in lines) if m}
            self.people |= {w.lower() for w in re.findall(r"\b[A-Z][a-z]{2,}\b", brief)
                            if skeleton(w) in skel and w.lower() not in labels}
        self._name_evidence(lines)
        rule_lines = {i for i, (lab, txt, _) in enumerate(lines) if SAY.search(txt) or PROMISE.search(txt)}
        # review round 2: each fact line's terms and numbers once (they were recomputed for every rule and line)
        # review round 5: only values of a unit ("30 hours", "29 USD"), each kept with its unit; the parts of dates,
        # clock times and years are no value ("15:00" allowed "15 hours")
        facts = [(self.terms(lab + " " + txt), unit_values(txt))
                 for i, (lab, txt, _) in enumerate(lines) if i not in rule_lines]
        for ts, _ in facts:
            for t in ts:
                self.freq[t] = self.freq.get(t, 0) + 1
        n = 0
        for lab, txt, conflict in lines:
            for sent in SENT.split(txt):
                for cue, kind in ((PROMISE, "promise"), (SAY, "say")):
                    m = cue.search(sent)
                    if m:
                        n += 1
                        self._rule(f"r{n}", kind, lab, sent, m)
                        break
            self._facts(lab, txt, conflict)
        for r in self.rules:                      # a value the brief states on another topic is a fact, not a slip
            if r.kind in ("name", "promise"):
                for ts, nums in facts:
                    if len(r.topic & ts) < max(1, r.need):
                        r.allowed |= nums
                # "Phase 3 takes 3 hours" names the hours all the same
                r.allowed = {v for v in r.allowed if v.split(":", 1)[1] not in r.topic}
        self._goal(brief, lines)

    def _clause(self, sent: str, m) -> Tuple[str, str]:
        """(the words before the cue, the object after it) of the clause holding the cue: up to ":" and to the next
        negated clause ("Mike does not name the figures and does not agree the scope"). With nothing after the cue but
        a time limit ("... не обговорюємо до відповіді David") the object is the words before it."""
        before = sent[:m.start()]
        before = re.split(r"[,;:]\s*", before)[-1]
        words = before.split()
        if len(words) == 1 and words[0][:1].isupper() and LATIN.match(words[0].lower()):
            words = []                            # "Mike не називає...": the one who must not say it is no topic
        words = [w for w in words if w.lower().strip(".,!?") not in AUDIENCE and w.lower() not in self.people]
        after =re.split(r"[:.]\s", sent[m.end():] + " ")[0]
        after = NEG_AFTER.split(after)[0]
        after = UNTIL.split(" " + after)[0]
        after = TO_AUDIENCE.sub(" ", after)
        after = TO_NAME.sub(lambda x: " " if x.group(1).lower() in self.people else x.group(0), after)
        if TELL.search(m.group()):                # "tell the client / Mike / them (about) ...": the object is after them
            toks = after.split()
            eng = m.group().lower().endswith("tell")

            def told(j: int) -> bool:             # "tell Mike about it": a name the brief lists, or one before "about"
                w = toks[j].strip(".,!?")
                nxt = toks[j + 1].lower() if j + 1 < len(toks) else ""
                return w.lower() in self.people or (eng and w[:1].isupper() and bool(LATIN.match(w.lower()))
                                                    and nxt in ("", "about", "that"))
            while toks and (toks[0].lower().strip(".,!?") in AUDIENCE or told(0)):
                toks.pop(0)
            if toks and toks[0].lower() in ("about", "про"):
                toks.pop(0)
            after = " ".join(toks)
        if not self.terms(after) and words:
            if any(w.lower().strip(".,!?") in PRON_REF for w in words):
                # "Девіду про це не казати": "це" is the clause before, the name is who is told; neither is a topic
                words = [w for w in words if not w[:1].isupper()
                         and w.lower().strip(".,!?") not in PRON_REF | {"про", "about"}]
            return "", " ".join(words)
        return " ".join(words), after

    def _rule(self, rid: str, kind: str, label: str, sent: str, m) -> None:
        before, obj = self._clause(sent, m)
        if not self.terms(before + " " + obj):
            return
        quotes = QUOTED.findall(obj)
        if quotes and kind == "say":
            for j, q in enumerate(quotes):
                self.rules.append(Rule(f"{rid}q{j}", "quote", sent, quote=norm(q)))
            return
        if kind == "promise":
            self._promise_rules(rid, label, sent, before, obj)
            return
        exc: Set[str] = set()
        e = EXCEPT.search(obj)
        if e:
            exc = self.terms(obj[e.end():])
            obj = obj[:e.start()]
        allt = self.terms(before + " " + obj)
        bound = self.adjacent(before + " " + obj)
        values = {t for t in allt if t in ("#date", "#price", "#hours", "#budget", "#free")}
        topic = {t for t in allt if t not in values}
        if kind == "say" and values - {"#free"}:
            if not topic and label:
                topic = {t for t in self.terms(label) if t not in values}
            if not topic:
                return                            # review round 3: "Дат не називати" alone would cut every date
            self.rules.append(Rule(rid, "name", sent, values=values, topic=topic, need=need_of(len(topic)),
                                   bound=bound))
        elif kind == "say":
            obj = re.sub(r"\([^)]*\)", " ", obj)
            parts = [self.group_terms(g) for g in re.split(r",|;|/|\s(?:і|й|та|and|or|або)\s", obj)]
            groups = [g for g, _ in parts if g]
            if groups:
                # "Stripe: we never call it a bug": a rule about "it" holds for the subject of its label only
                pron = PRONOUN_OBJ.match(obj) or PRONOUN_END.search(before)
                self.rules.append(Rule(rid, "mention", sent, groups=groups, about=self._names(label) if pron else set(),
                                       bound=bound, whole=set().union(*(w for g, w in parts if len(g) == 1))))

    def _promise_rules(self, rid: str, label: str, sent: str, before: str, obj: str) -> None:
        """Review round 12: a two-part "do not promise" item ("дат по Bluebird і безкоштовно нічого понад Gatewall",
        "a release date for the Boxwell export and a price for Phase 4") is split on "," ";" "/" і й та and or або,
        as the mention branch does, into one rule per part: the value of one part never binds the topic of another,
        and one part's topic does not raise the hits the other needs. A part with values and no topic ("dates or
        prices for Phase 4") takes the topic of the next part when that one has a value too, else the topic of the
        whole item (as one rule did). A part with a topic and no value is an item of its own (no rule, as in round
        11: "Do not promise a tool, a demo date, ..."), unless "і / and / or / або" ties it to the part before ("a
        free update and the update in Phase 2", "a date for the Boxwell export and the Paystream fix") or to the part
        after it ("changes in Mike's or Emily's hours"): then it takes those values. Equal parts make one rule. A topic of numbers only ("3" of "3DS") is no topic of its own. The words before the cue belong
        to every part; an exception ("понад Gatewall") to its own part, and a bare topic right after it ("понад
        Gatewall і Quillbase") is more of that exception, so "безкоштовно нічого понад Gatewall і дат по Bluebird"
        still makes the date rule."""
        vals = ("#date", "#price", "#hours", "#budget", "#free")
        shared = self.terms(before)
        parts = []
        bits = re.split(r"(,|;|/|\s(?:і|й|та|and|or|або)\s)", re.sub(r"\([^)]*\)", " ", obj))
        everything: Set[str] = set()
        pending: Optional[Tuple[Set[str], str]] = None
        for k in range(0, len(bits), 2):
            chunk, joined = bits[k], k > 0 and bits[k - 1].strip() not in (",", ";", "/")
            exc: Set[str] = set()
            e = EXCEPT.search(chunk)
            if e:
                exc, chunk = self.terms(chunk[e.end():]), chunk[:e.start()]
            ts = self.terms(chunk)
            v = {t for t in ts if t in vals} | (ts & PROMISE_ONLY)   # round 11: an estimate is promised, no topic
            t = ts - v - PROMISE_ONLY
            everything |= t
            if parts and parts[-1][3] and not e and t and not v:
                parts[-1][3] |= t                 # "понад Gatewall і Quillbase": both are the exception
                continue
            if t and not v:
                if not (joined and parts and parts[-1][0]):
                    pending = (t, chunk)          # a topic-only item of a list makes no rule, unless "or" ties it
                    continue                      # to the next part ("changes in Mike's or Emily's hours")
                v = set(parts[-1][0])
            if v and joined and pending:
                parts.append([set(v), pending[0], pending[1], set()])
            pending = None
            if all(x.isdigit() for x in t):
                t = set()
            if v or exc:
                parts.append([v, t, chunk, exc])
        if not parts:
            return
        for j, p in enumerate(parts):             # a part with values and no topic ("dates or prices for Phase 4")
            if p[0] - {"#free"} and not p[1]:     # "nothing free beyond Gatewall" holds on its own, it takes none
                nxt = parts[j + 1] if j + 1 < len(parts) else None
                p[1] = set(nxt[1]) if nxt and nxt[1] and nxt[0] else set(everything)
            if not p[0]:                          # the value said before the cue
                p[0] = {t for t in shared if t in vals}
        many, made = len(parts) > 1, set()
        for j, (values, topic, chunk, part_exc) in enumerate(parts):
            topic = (topic | {t for t in shared if t not in vals}) - PROMISE_ONLY
            if not topic and label:
                topic = {t for t in self.terms(label) if t not in values} - part_exc
            if not values:
                continue                          # review round 11: a topic alone names nothing a sentence can promise
            if not topic and values != {"#free"}:
                continue                          # "Do not promise dates" alone would cut our own follow-up date
            key = (frozenset(values), frozenset(topic), frozenset(part_exc))
            if key in made:
                continue
            made.add(key)
            self.rules.append(Rule(f"{rid}p{j}" if many else rid, "promise", sent, values=values, topic=topic,
                                   need=need_of(len(topic)), exc=part_exc,
                                   bound=self.adjacent(before + " " + chunk)))

    def _facts(self, label: str, text: str, conflict: Optional[bool]) -> None:
        if conflict is None:
            return                                 # a checklist item: what to say, not a fact
        full = (label + ": " + text) if label else text
        # review round 1: the names of the label and of the text together ("**Release:** Emily deployed the new API"
        # is about the API too), but not the one who did it: the name just before the done verb when the text names
        # what was done after it ("Emily deployed the API"; "Gatewall оновлено" keeps Gatewall)
        tnames = {n for n in self._names(text) if n not in NOT_NAME and not DONE.fullmatch(n) and not OPEN.fullmatch(n)}
        d0 = DONE.search(text)
        actor = NAME_BEFORE.search(text[:d0.start()]) if d0 else None
        if actor and actor.group(1).lower() in tnames and \
                self._names(re.split(r"[,;]", text[d0.end():])[0]) - {actor.group(1).lower()}:
            tnames.discard(actor.group(1).lower())
        subj = self._names(label) | tnames
        # review round 10: what triggers a cut or a new date (the done, the dated, the waiting party) takes only the
        # names the brief shows as names; the broad set above still holds a cut back (an open side, another subject)
        strict = self._subject_names(label, text) & (self._names(label) | tnames)
        if OUTSIDE.search(text):
            for sent in SENT.split(text):
                if OUTSIDE.search(sent):
                    # review round 6: any one name is enough ("Відповіді David (Brightpay) ... немає" is about
                    # Brightpay alone too); a weekday or a month ("since Monday") and a state word ("Waiting") are none
                    who = self._subject_names(label, sent, fallback=True) or \
                        self._party_before(sent, OUTSIDE.search(sent))
                    if who:
                        # review round 10 (fix 11): what we wait for, when the line names it ("on the fee plan", the
                        # label "Export"); one rule per party and item, however often the brief repeats the line
                        item, lone = self._wait_item(label, sent, who)
                        key = (frozenset(who), frozenset(item))
                        if key not in self._waits:
                            self._waits.add(key)
                            self.rules.append(Rule(f"o{len(self.rules) + 1}", "outside", sent, values={"#date"},
                                                   topic=who, need=1, item=item, lone=lone))
        if not subj:
            return
        self.subjects |= subj
        if OPEN.search(full) or conflict:          # still open, or the sources disagree: its words are an open side
            for s in subj:
                self.open_terms.setdefault(s, set()).update(self.terms(full) - subj - self.people)
            return
        # review round 6: a question ("Is the Stripe webhook fixed?", "Чи виправлено ...?") and a need ("must be fixed",
        # "має бути оновлено") state nothing done: the line is an open side, its dates no date of a done fact
        parts: List[str] = []
        for s in SENT.split(text):
            if parts and not re.search(r"[^\W\d_]", s):
                parts[-1] += " " + s              # "... fixed? 12.03": the date goes with its sentence
            else:
                parts.append(s)
        stated = " ".join(s for s in parts if not ASKED.search(s))
        asked = " ".join(s for s in parts if ASKED.search(s) and DONE.search(s))
        sfull = (label + ": " + stated) if label else stated
        if asked:                                  # "Export closed. Is the webhook fixed?": the webhook is open
            # review round 10: the open side of the line's own done fact is keyed by its names, never by a label word
            # ("**Webhook:** The Brightpay webhook is fixed. Is the export checked?" leaves no open "webhook")
            for s in strict:
                self.open_terms.setdefault(s, set()).update(self.terms(asked) - subj - self.people)
        d = DONE.search(sfull)
        if (not d and DONE.search(full)) or (d and NEEDED.search(re.split(r"[,;]", sfull[:d.start()])[-1])):
            for s in subj:
                self.open_terms.setdefault(s, set()).update(self.terms(full) - subj - self.people)
            return
        if not d or CONDITION.search(sfull[:d.start()]):
            return                                 # "when nginx is fixed, confirm in writing": not done yet
        self.done |= strict
        for s in strict:
            self.done_terms.setdefault(s, set()).update(self.terms(sfull) - subj - self.people)
        for d in self._dates(sfull):
            for s in strict:
                self.dated.setdefault(s, set()).add(d)

    def done_subjects(self) -> Set[str]:
        return set(self.done)

    def _dates(self, text: str, nearest: bool = False) -> List[dt.date]:
        """The d.m and ISO dates of a text. A yearless d.m of the brief is this year, or last year when it is more
        than 40 days ahead (a fact is past); of a phrase (nearest), the year that puts it nearest the call date
        (review round 5: "15.01" on a November call is next January). A date with no such day (29.02) is skipped."""
        out, y, call = [], self.call_date.year, self.call_date
        for m in DATE_DM.finditer(text):
            if version_like(text, m, m.group(2), bool(m.group(3))):
                continue                          # "версії 8.3", "Node 20.11": never a fact's date
            day, month = int(m.group(1)), int(m.group(2))
            years = [int(m.group(3))] if m.group(3) else [y - 1, y, y + 1] if nearest else [y, y - 1]
            ds = []
            for yy in years:
                try:
                    ds.append(dt.date(yy, month, day))
                except ValueError:
                    pass
            if not ds:
                continue
            if m.group(3):
                d = ds[0]
            elif nearest:
                d = min(ds, key=lambda x: abs((x - call).days))
            else:
                if ds[0].year != y:
                    continue                      # 29.02 that is no day this year: skipped, as before
                d = ds[0]
                if d > call + dt.timedelta(days=40):
                    if len(ds) < 2:
                        continue                  # 29.02 of a leap year 40 days ahead: no day last year
                    d = ds[1]
            out.append(d)
        for m in DATE_ISO.finditer(text):
            try:
                out.append(dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
            except ValueError:
                pass
        return out

    def _goal(self, brief: str, lines) -> None:
        ask = ""
        for lab, txt, _ in lines:
            m = MAIN_GOAL.search(lab + ": " + txt) if lab else MAIN_GOAL.search(txt)
            if m:
                ask = m.group(1)
                break
        if not ask:
            for raw in brief.splitlines():
                m = GOAL_LINE.match(raw.strip())
                if m:
                    ask = re.split(r",\s+|;\s+|\.\s+", CITE.sub("", m.group(1)))[0]
                    break
        ask = HEDGE.sub("", CITE.sub("", ask).strip()).strip().rstrip(".")   # review round 8: no "Likely:" opener
        kw = {t for t in self.terms(ask) if t not in ASK_STOP}
        kw -= {w.lower() for w in re.findall(r"\b[A-Z][a-z]+\b", ask)}      # people named in the goal are no topic
        # review round 8: a person in Cyrillic too, in any form: one the brief names ("з Емілією" is Емілі), or a
        # capitalized word inside the goal (its first word is a verb: "Погодити"); never a word of the lexicon
        known = {skeleton(p) for p in self.people}
        kw -= {t for m in re.finditer(r"\b[А-ЯІЇЄҐ][а-яіїєґ']{2,}", ask, re.U)
               if skeleton(m.group()) in known or re.search(r"[^\W\d_]", ask[:m.start()])
               for t in self.terms(m.group()) if not t.startswith("#")}
        if ask and kw:
            self.goal, self.goal_kw = ask, kw

    # ---------- the goal card ----------
    def goal_hit(self, text: str) -> bool:
        """The other side's line opens the goal's topic: 2 of its words (1 when the goal has one)."""
        if not self.goal_kw:
            return False
        return len(self.goal_kw & self.terms(text)) >= min(2, len(self.goal_kw))

    # ---------- checking a phrase ----------
    @property
    def active(self) -> bool:
        return self.enabled and bool(self.rules or self.dated or self.done_subjects())

    def _subjects_near(self, sents: List[str], i: int, pool: Set[str]) -> Set[str]:
        """The subjects a sentence speaks about: its own, else those of the nearest earlier sentence of the phrase
        ("We are patching it now" after "Our Gatewall version..."). Never the gist's: the card's topic may name a
        service the sentence is not about."""
        for s in [sents[i]] + sents[:i][::-1]:
            hit = self._latin(s) & pool
            if hit:
                return hit
        return set()

    def _breaks(self, sent: str, phrase_terms: Set[str], sents: List[str], i: int) -> List[Rule]:
        st = self.terms(sent)
        low = sent.lower()
        question = sent.rstrip().endswith("?")
        promised = bool(COMMIT.search(sent)) and not NEGATED.search(sent) and not question
        restates = bool(SAY.search(sent) or PROMISE.search(sent))     # "we never call it a bug": the rule itself
        # a date for a call about the topic ("a separate call about Phase 4 next week") is no date of the topic
        dv = date_value(sent)
        clause = re.split(r"[,;]", sent[:dv.start()])[-1] if dv else ""
        dated = bool(dv) and not (MEETING.search(clause) and not STARTS.search(sent))
        own = self._own_date(sent)                # review round 9: asked of them, or the day of our own update
        out = []
        for r in self.rules if not restates else []:
            if r.kind == "quote":
                if r.quote and r.quote in norm(sent):
                    out.append(r)
            elif r.kind == "mention":
                if r.about and not r.about & phrase_terms:
                    continue                      # "Stripe: never call it a bug" is about Stripe only
                for g in r.groups:
                    hit = ((g & self.topic_terms(sent, g, r.bound, st)) - r.whole) | self._short_hits(sent, g, r.whole)
                    rare = {t for t in hit if self.freq.get(t, 0) == 0}
                    # a name said only in the rule is enough when the rest of it is in the other language ("Scanly-скан"
                    # against an English phrase); "the Keyhaven discount" needs both words
                    anchor = (any(LATIN.match(t) and len(t) >= 4 for t in rare) and not CYR.search(sent)
                              and all(CYR.search(t) for t in g - hit))
                    if hit and (anchor or ((rare or hit == g) and len(hit) >= (1 if len(g) == 1 else need_of(len(g))))):
                        out.append(r)
                        break
            elif r.kind == "name":
                at, date = None, False            # where the sentence names the value (hours, a price, a date)
                if "#hours" in r.values:
                    at = self._new_value(HOURS_VALUE, sent, r)
                if at is None and r.values & {"#price", "#budget"}:
                    at = self._new_value(PRICE_VALUE, sent, r)
                if at is None and "#date" in r.values and dated and not question and not self._past(sent) and not own:
                    # review round 14: the first date that is not ours, never the day of our own note before it
                    at, date = self._given_date(sent), True
                    # and a date for a talk about the topic after it is none either ("... so we can discuss it on a
                    # separate call next week")
                    if at is not None and MEETING.search(re.split(r"[,;]", sent[:at])[-1]) and not STARTS.search(sent):
                        at = None
                # review round 2: the topic said before the value, not anywhere in the phrase ("On Phase 4 let's talk
                # separately, I will send the recap by Friday" names no date for Phase 4)
                if at is not None and len(r.topic & self._value_context(sents, i, at, r, date)) >= r.need:
                    out.append(r)
                elif ("#date" in r.values and promised and "#date" in st and not own
                      and len(r.topic & self.topic_terms(sent, r.topic, r.bound, st)) >= r.need):
                    out.append(r)
            elif r.kind == "promise":
                if not promised or (r.exc and self._excepted(r.exc, sents, i)) or \
                        len(r.topic & self.topic_terms(sent, r.topic, r.bound, st)) < r.need:
                    continue
                if self._promised_value(sent, st, r, dated, own, sents, i):
                    out.append(r)
            elif r.kind == "outside":
                if question or NEGATED.search(sent) or not self._wait_named(sent, r):
                    continue
                # "I will get you a date for it", "it will be live by Friday"; "I will come back to you by Friday" is ours
                # review round 7: the ready word counts only when it is said of them or of "it", never of our own
                # message ("I can prepare a ready text for Bluebird by Friday" is our follow-up)
                # review round 8: and only in a future frame, with a date that is not our own follow-up ("Brightpay
                # is live, and I will send the recap tomorrow" is a true state and our follow-up)
                theirs = self._their_date(sent) and self._theirs_complete(sent, r.topic | r.item)
                # review round 13: our delivery of their work by a date is a date for it too ("We will ship Bluebird
                # by Friday"); a contact or our own message ("remind Bluebird", "send Bluebird the recap") is not
                # review round 10 (fix 11): our commitment to a date for the item or its answer, one structural rule
                if self._committed_date(sent, r) or theirs or \
                        (dated and not own and (self._they_date(sent, r) or self._we_deliver(sent, r))):
                    out.append(r)
        done = self.done_subjects()
        if done and not question and self._in_progress(low, sents, i, done):
            subj = self._subjects_near(sents, i, done | set(self.open_terms))
            # a done subject with an open side the sentence speaks about ("the Stripe price sync is not closed yet"
            # while the Stripe webhook is done) is no slip. A subject the brief has open lines for too counts only
            # when the sentence speaks of what its done fact says ("the Stripe webhook"): the brief's other words may
            # be in the other language
            mixed = {s for s in subj if s in self.open_terms}
            if subj and subj <= done and not any(self.open_terms[s] & st for s in mixed) and all(
                    self.done_terms.get(s, set()) & st for s in mixed):
                out.append(Rule("done", "done", ", ".join(sorted(subj))))
        return out

    def _promised_value(self, sent: str, st: Set[str], r: Rule, dated: bool, own: bool, sents: List[str],
                        i: int) -> bool:
        """Review round 11: a promise breaks the rule only when it names what the rule forbids to promise, as a "name"
        rule does: a date that is not our own follow-up, "free", a figure (hours, a price) the brief does not state as
        a fact, or the word itself ("a price", "the estimate") outside a talk or a call about it. "We can discuss Phase
        4 on a separate call", "I will send you the Phase 4 plan in a few hours" and "We will not give a price for Phase
        4 yet" promise none of it. Hours count only as a figure; a figure counts only for the topic said before it
        ("..., and Phase 3 took 120 hours" is Phase 3's)."""
        v = r.values
        if "#date" in v and ("#date" in st or dated) and not own:
            return True
        if "#free" in v and "#free" in st and not self._free_refused(sent):
            return True
        word = not MEETING.search(sent) and not NO_VALUE.search(sent)    # the value word itself, said as given
        for key, rx in (("#hours", HOURS_VALUE), ("#price", PRICE_VALUE), ("#budget", PRICE_VALUE)):
            if key not in v:
                continue
            at = self._new_value(rx, sent, r)
            if at is not None:
                if len(r.topic & self._value_context(sents, i, at, r)) >= r.need:
                    return True
            elif key != "#hours" and not rx.search(sent) and key in st and word:
                return True
        return "#estimate" in v and "#estimate" in st and word

    def _free_refused(self, sent: str) -> bool:
        """Review round 12: "free" said in a negated clause is a refusal, not a promise ("Безкоштовно цього не робимо,
        але можемо обговорити це окремо", "We will not do it for free"): the commit word of another clause of the
        sentence promises nothing free, and a negation of another clause ("It will not take long and we will do it for
        free") refuses nothing. The words of the free match itself ("at no cost") are no negation."""
        low = APOS.sub("", sent.lower())
        rx = next((x for k, x in self.lex if k == "free"), None)
        if rx is None:
            return False
        for m in rx.finditer(low):
            a = max([0] + [c.end() for c in CLAUSE_CUT.finditer(low, 0, m.start())])
            b = next((c.start() for c in CLAUSE_CUT.finditer(low, m.end())), len(low))
            # the negation next to the free word or its verb: "not do it for free", "безкоштовно не робимо"
            # ("No problem, we will do it for free" and "No problem we will do it for free" promise it)
            near = " ".join(low[a:m.start()].split()[-5:]) + " " + " ".join(low[m.end():b].split()[:2])
            if NO_VALUE.search(near) and not re.match(r"\W*no\s+(?:problem|worries)\b", low[a:m.start()]):
                continue
            return False                         # one free word said as given is a promise
        return True

    def _excepted(self, exc: Set[str], sents: List[str], i: int) -> bool:
        """The promise of sentence i is about the rule's exception: the sentence names it outside a comparison clause
        ("We will fix Quillbase at no cost, like we did with Gatewall" is about Quillbase; "Gatewall we will cover at
        no cost" is about Gatewall), or it says "it" and names nothing else while an earlier sentence of the phrase
        names the exception ("Gatewall is affected. We are patching it now, free of charge"): "it" as the promise's
        object, not "when it is done" or "those images". Never only another sentence ("Gatewall is done at our cost. We will fix the Quillbase images at no cost too")."""
        own = COMPARE.sub(" ", sents[i])
        if exc & self.terms(own):
            return True
        rest = re.sub(r"^\W*\w+", " ", own)       # a capital opener ("Sure", "Today") is no name
        if not PRON_OBJ.search(own) or self._names(rest) - self.people - exc:
            return False
        return any(exc & self.terms(COMPARE.sub(" ", s)) for s in sents[:i])

    def _theirs_complete(self, sent: str, topic: Set[str]) -> bool:
        """A "ready / done / live" word of the sentence is said of the waiting party, of something of theirs or of
        "it" ("Bluebird will be live", "We will have Bluebird live", "it will be ready"). Not when it stands before
        its noun ("a ready text") or is said of our own message ("the Bluebird reminder", "Текст для Bluebird")."""
        for m in COMPLETE.finditer(sent):
            before = re.split(r"[,;:]|\s(?:and|but|і|й|та|але)\s", sent[:m.start()])[-1]
            words = TOKEN.findall(before.lower())
            while words and words[-1] in COPULA:
                words.pop()
            if not words or words[-1] in DETERMINER or words[-1] in OUR_DOING:
                continue                          # "prepare a ready text": the word is before its noun
            np: List[str] = []
            for w in reversed(words):
                if w in OUR_DOING:
                    break
                np.append(w)
            if self.own_work and any(self.own_work.fullmatch(w) for w in np):
                continue                          # our own message to them
            if (set(np) & OBJ_PRON or (set(np) | self.terms(" ".join(np))) & topic) and self._future_frame(sent, m):
                return True
        return False

    def _future_frame(self, sent: str, m) -> bool:
        """Review round 8: the "ready / live" word of match m is said of the future in its own clause ("will be live",
        "will have Bluebird live", "буде готовий", "запрацює", "ready by Friday"), not a present or past state
        ("Bluebird is live", "запрацював 23.11")."""
        cuts = [c.end() for c in CLAUSE_CUT.finditer(sent[:m.start()])]
        nxt = CLAUSE_CUT.search(sent, m.end())
        clause = sent[cuts[-1] if cuts else 0:nxt.start() if nxt else len(sent)]
        if FUTURE_FRAME.search(clause) or FUTURE_FRAME.fullmatch(m.group()):
            return True
        # a deadline, not any day: "ready by Friday", "готовий до п'ятниці"; "went live on Monday" is a past state
        dv = date_value(clause)
        return bool(dv) and bool(DEADLINE.search(clause[:dv.start()])) and not self._past(clause)

    def _their_date(self, sent: str) -> bool:
        """Review round 8: the sentence names a date that is not our own follow-up: a date whose clause has "I will send
        / update you / come back" before it is ours ("Bluebird is ready, I will update you on Friday")."""
        for m in DATE_VALUE.finditer(sent):
            g = m.group()
            if g[0].isdigit() and "-" not in g:
                parts = re.split(r"[./]", g)
                if version_like(sent, m, parts[1].zfill(2) if "/" in g else parts[1], len(parts) > 2):
                    continue
            if not FOLLOWUP_DATE.search(CLAUSE_CUT.split(sent[:m.start()])[-1]):
                return True
        return False

    def _date_marks(self, sent: str) -> List[Tuple[int, bool]]:
        """Where the sentence names a date: (start, a value) for "Friday", "15.12" (versions left out), (start, a word)
        for "date", "deadline", "термін"."""
        marks = []
        for m in DATE_VALUE.finditer(sent):
            g = m.group()
            if g[0].isdigit() and "-" not in g:
                parts = re.split(r"[./]", g)
                if version_like(sent, m, parts[1].zfill(2) if "/" in g else parts[1], len(parts) > 2):
                    continue
            marks.append((m.start(), True))
        low = sent.lower()
        for key, rx in self.lex:
            if key == "date":
                marks += [(m.start(), False) for m in rx.finditer(low)]
        return marks

    def _own_date(self, sent: str) -> bool:
        """Review round 9: every date the sentence names is ours, never one given to the listener for the topic: a date
        asked of them or a day of our own asking ("I'll ask Bluebird for a date tomorrow", "I will chase Bluebird today"),
        their date passed on ("share their date once they reply"), or the day of our update about the topic ("I will
        update you on Phase 4 on Monday", "come back to you on the Boxwell export by Friday"). "We will send you Phase
        4 by Friday" (the topic itself by a date) and "I will get you a date for it" are not ours."""
        marks = self._date_marks(sent)
        if not marks:
            return False
        sourced = self._sourced(sent)
        return all(self._mark_ours(sent, at, value, sourced) for at, value in marks)

    def _given_date(self, sent: str) -> Optional[int]:
        """Review round 14: where the sentence names the first date value that is not ours ("I will send you the Phase 4
        recap by Friday, and Phase 4 starts on Monday": Monday), None when every date value is ours."""
        sourced = self._sourced(sent)
        return next((at for at, value in self._date_marks(sent)
                     if value and not self._mark_ours(sent, at, value, sourced)), None)

    def _sourced(self, sent: str) -> Set[int]:
        sourced = set()                           # review round 12: "a date from Boxwell" is their date
        for key, rx in self.lex:
            if key == "date":
                for m in rx.finditer(sent.lower()):
                    f = DATE_FROM.match(sent[m.end():])
                    # "I will get you a date from Boxwell" still gives the listener a date
                    if f and not (f.group(1) and DATE_VALUE.match(f.group(1))) and \
                            not GIVE_YOU.search(sent[:m.start()]):
                        sourced.add(m.start())
        return sourced

    def _mark_ours(self, sent: str, at: int, value: bool, sourced: Set[int]) -> bool:
        if not value and at in sourced:
            return True
        clause = CLAUSE_CUT.split(sent[:at])[-1]
        ask = None
        # the mark's own word too: "push Boxwell for a" + "date" (the clause ends where the mark starts)
        for ask in ASK_DATE.finditer(clause + (sent[at:].split() or [""])[0]):
            pass
        # "We will ask Emily to start Phase 4 on Monday": the day of the work they are asked to do is not ours
        if (ask is not None and not (value and TO_VERB.search(clause[ask.end():]))) or \
                (not value and THEIR_DATE.search(sent[:at])):
            return True
        cue = None
        for cue in FOLLOWUP_DATE.finditer(clause):
            pass
        # review round 14: "send you a recap on the Boxwell export by Friday" is the day of our own note about it
        return bool(value and cue is not None and (ABOUT_AFTER.match(clause[cue.end():]) or
                                                   self._own_work_obj(clause[cue.end():])))

    def _own_work_obj(self, obj: str) -> bool:
        """Review round 14: the object between our follow-up verb and its date is our own note about the topic: a plain
        noun phrase headed by a word of own_work ("you a recap on the Boxwell export", "the Phase 4 agenda", "підсумок
        по Фазі 4"). Not the topic itself ("you Phase 4", "the Phase 4 plan"), a forbidden value in it ("a recap with
        the release date", "the Phase 4 recap with the price", "40 hours"), or a clause ("a note that Phase 4 starts")."""
        if not self.own_work or HOURS_VALUE.search(obj) or PRICE_VALUE.search(obj) or STARTS.search(obj) or \
                self.terms(obj) & {"#date", "#price", "#hours", "#budget", "#free", "#estimate"}:
            return False                          # "a note about Phase 4 starting on Monday" carries the date
        words = TOKEN.findall(obj.lower())
        if not words or set(words) & (OBJ_CLAUSE | OBJ_WITH):
            return False
        while words and (words[0] in OBJ_YOU or words[0] in {"to", "до"}):
            words.pop(0)
        while words and words[-1] in OBJ_TAIL:
            words.pop()
        head = words[:next((k for k, w in enumerate(words) if w in OBJ_PREP), len(words))]
        if head and head[-1] == "up" and len(head) > 1:
            head.pop()                             # "a follow-up on Phase 4"
        # review round 10 (fix 11): "an update on the fee plan" is our note too, as "a recap on" is
        return bool(head) and (bool(self.own_work.fullmatch(head[-1])) or head[-1] in NOTE_HEAD)

    def _they_date(self, sent: str, r: Rule) -> bool:
        """Review round 9: the waiting party (or its work) is the subject of a future date in a clause whose subject has
        no "I" or "we": "Boxwell will approve it by Friday", "The Boxwell export release date is March 20", "David will
        get back to us with the fee plan by Friday" (review round 10: "us" after the verb is no subject). A past state
        ("Bluebird went quiet on Monday") and our own follow-up next to it are not. Our own commitment ("we will have
        the Boxwell approval by Friday") is _committed_date's."""
        if self._past(sent):
            return False
        topic = r.topic | r.item
        for at, value in self._date_marks(sent):
            if not value:
                continue
            start = max([c.end() for c in CLAUSE_CUT.finditer(sent[:at])] or [0])
            nxt = CLAUSE_CUT.search(sent, at)
            clause = sent[start:nxt.start() if nxt else len(sent)]
            v = SUBJECT_VERB.search(clause)
            if not v or v.start() > at - start:
                continue
            subj = clause[:v.start()]
            if FIRST_PERSON.search(subj) or WE_COMMIT.search(subj) or self._own_work_in(subj):
                continue                          # "The email to Bluebird will be ready by Friday" is our message
            dateword = any(k == "date" and rx.search(subj.lower()) for k, rx in self.lex)
            future = bool(FUTURE_FRAME.search(clause))
            if (future or dateword) and self.terms(subj) & topic and self._wait_named(clause, r):
                return True
        return False

    def _we_deliver(self, sent: str, r: Rule) -> bool:
        """Review round 13: a delivery verb whose own object is the waiting party or its work, with a date after it in
        the same clause: "We will ship Bluebird by Friday", "We will finish the Boxwell integration by Friday". "We
        will ship the report to Bluebird", "finish the Bluebird email" (our own message) and "will not ship" are not."""
        if self._past(sent):
            return False
        marks = [at for at, value in self._date_marks(sent) if value]
        for m in DELIVER.finditer(sent):
            start = max([c.end() for c in CLAUSE_CUT.finditer(sent[:m.start()])] or [0])
            if NEG_BEFORE.search(sent[start:m.start()]):
                continue                          # "We will not ship", "Ми (ще) не запустимо"
            nxt = CLAUSE_CUT.search(sent, m.end())
            end = nxt.start() if nxt else len(sent)
            if not any(m.end() <= at < end for at in marks):
                continue
            obj = OBJ_END.split(" " + sent[m.end():end] + " ")[0]
            if self.terms(obj) & (r.topic | r.item) and self._wait_named(sent[start:end], r) and \
                    not self._own_work_in(obj):
                return True
        return False

    def _own_work_in(self, text: str) -> bool:
        return bool(self.own_work) and any(self.own_work.fullmatch(w) for w in TOKEN.findall(text.lower()))

    def _in_progress(self, low: str, sents: List[str], i: int, done: Set[str]) -> bool:
        """The sentence says a done fact is still in progress: the verb's object ("patching it", "fixing the Paystream
        webhook") or the state's subject ("Gatewall is not upgraded yet") is the done fact itself: its subject, a
        pronoun or the words of that subject's own done fact. Review round 1: "I will update you on Gatewall",
        "working on the Gatewall documentation", "the Gatewall config change is in progress" are other work."""
        own = self._subjects_near(sents, i, done)
        known = set(own)
        for s in own:
            known |= self.done_terms.get(s, set())

        def is_fact(words: List[str]) -> bool:
            words = [w for w in words if w not in OBJ_FILL and w not in OBJ_PRON]
            return not (self.terms(" ".join(words)) - known - self.people - ACTION)

        it = INPROG_IT.search(low)
        # "once it is done": "it" is the done fact unless the sentence names other work it may stand for (review round
        # 2: "I will send the Gatewall report once it is done" waits on the report)
        if it and is_fact([w for w in TOKEN.findall(low[:it.start()] + " " + low[it.end():])
                           if w not in FOLLOW_UP and w not in OBJ_YOU]):
            return True

        for m in INPROG_STATE.finditer(low):
            clause = re.split(r"[,;:]", low[:m.start()])[-1]
            if not NEG_STATE.match(m.group()) and negated_at(clause, low[m.end():]):
                continue                          # review round 13: "Gatewall is not in progress" confirms it
            if is_fact(TOKEN.findall(clause)):
                return True
        for m in INPROG_VERB.finditer(low):
            if negated_at(re.split(r"[,;:]", low[:m.start()])[-1], low[m.end():]):
                continue                          # "Ми більше не оновлюємо Gatewall", "we are not going to patch it"
            rest = low[m.end():]
            chunk = OBJ_END.split(" " + rest + " ")[0]
            words = [w for w in TOKEN.findall(chunk) if w not in OBJ_FILL]
            if not words:
                # "we are patching now": the subject is the sentence's own; "working on Monday on ..." names none;
                # review round 14: any be-verb counts now, so the subject must be "we" or the done fact itself ("The
                # dashboard is updating now" is other work)
                who = [w for w in TOKEN.findall(re.split(r"[,;:]", low[:m.start()])[-1])
                       if w not in OBJ_FILL and w not in OBJ_PRON and w not in INPROG_WHO]
                # "Gatewall is working on all servers" says it runs there: a named subject never "works on" a place
                if not [w for w in TOKEN.findall(re.split(r"[,;:.!?]", rest)[0]) if w not in OBJ_FILL] and \
                        (not who or (is_fact(who) and "working on" not in m.group())):
                    return True
                continue
            if words[0] in OBJ_YOU and all(w in OBJ_YOU or w in OBJ_PRON for w in words):
                continue                          # "update you", "inform them"; "the client portal" is an object
            if all(w in OBJ_PRON for w in words) and NEW_ISSUE.search(low):
                continue                          # review round 8: "if anything else comes up, we will fix it"
            if is_fact(words):
                return True
        return False

    @staticmethod
    def _new_value(rx, sent: str, r: Rule) -> Optional[int]:
        """Where the sentence names a value (hours, a price) the brief does not give as a fact of another topic, in
        the same unit."""
        unit = "h" if rx is HOURS_VALUE else "p"
        for m in rx.finditer(sent):
            if WINDOW.search(sent[:m.start()]):
                continue                          # "a recap within 24 hours": a follow-up window, not the estimate
            nums = {f"{unit}:{n}" for n in re.findall(r"\d+", m.group().replace(",", ""))}
            if not nums or not nums <= r.allowed:
                return m.start()
        return None

    def _value_context(self, sents: List[str], i: int, at: int, r: Rule, date: bool = False) -> Set[str]:
        """The terms a value at `at` of sentence i can be said about: the phrase up to the end of the value's clause,
        never what comes after it ("Phase 3 took 120 hours. Phase 4 we discuss on a separate call"). A date in our own
        follow-up ("..., I will send the recap by Friday") is about the follow-up, unless the topic is named between
        the promise and the date ("we will send you Phase 4 by Friday"). Review round 3: the clause takes the topic
        said before it only when it names no subject of its own ("Phase 4 we discuss separately. Phase 3 took 120
        hours", "... The Gatewall upgrade took 6 hours"); "The estimate is about 30 hours" still takes it."""
        sent = sents[i]
        span = next((m.span() for m in CLAUSE.finditer(sent) if m.start() <= at < m.end()), (0, len(sent)))
        if date:
            cue = None
            for cue in FOLLOWUP_DATE.finditer(sent[:at]):
                pass
            if cue is not None:
                return self.topic_terms(sent[cue.start():at], r.topic, r.bound)
        own = self.topic_terms(sent[span[0]:span[1]], r.topic, r.bound)
        if len(r.topic & own) >= r.need or self._own_subject(sent[span[0]:span[1]], sent[span[0]:at], r):
            return own
        ctx = own | self.topic_terms(sent[:span[0]], r.topic, r.bound)
        for s in sents[:i]:
            ctx |= self.topic_terms(s, r.topic, r.bound)
        return ctx

    def _own_subject(self, clause: str, before: str, r: Rule) -> bool:
        """The clause names a subject other than the rule's topic: a name the brief's facts speak about (Gatewall), or
        a subject word of rules/diet.yaml ("The invoice is due on Friday"; never a value word such as "estimate"), or
        a sibling of the topic, its word right before another number ("Phase 3" against Phase 4)."""
        if BACK.search(before):
            return False                          # "For Ledgerly that is about 40 hours": "that" is the earlier topic
        if (self._latin(clause) & self.subjects) - r.topic:
            return True
        bt = self.terms(before)
        if (bt & SUBJECT_KEYS) - r.topic:
            return True
        nums = {t for t in r.topic if t.isdigit()}
        keys = {t[1:] for t in r.topic if t.startswith("#")}
        if not nums or not keys:
            return False
        for key, rx in self.lex:
            if key in keys:
                for m in rx.finditer(before.lower()):
                    n = re.match(r"\s*(\d+)\b", before[m.end():])
                    if n and n.group(1) not in nums:
                        return True
        return False

    def _past(self, sent: str) -> bool:
        """A date before the call ("in December 2025", "on 18.11"): a past fact, not a date named for the future."""
        if any(int(y) < self.call_date.year for y in YEAR.findall(sent)):
            return True
        ds = self._dates(sent, nearest=True)
        return bool(ds) and all(d < self.call_date for d in ds) and not re.search(
            r"\b(?:monday|tuesday|wednesday|thursday|friday|tomorrow|next|завтра|наступн\w*)\b", sent, re.I)

    def _about_fact(self, sent: str, subj: Set[str]) -> bool:
        """Review round 4: the done verb's subject and object are the done fact itself (its subject, a pronoun, the
        words of its done fact, where it sits), not other work of the same subject ("Stripe closed the dispute
        yesterday" while the brief dates the Stripe webhook)."""
        known = set(subj) | self.people | ACTION
        for s in subj:
            known |= self.done_terms.get(s, set())
        low = DAYWORD.sub(" ", sent.lower())
        for d in DONE.finditer(low):
            before = re.split(r"[,;:]", low[:d.start()])[-1]
            after = OBJ_END.split(" " + low[d.end():] + " ")[0]
            words = [w for w in TOKEN.findall(before + " " + after)
                     if w not in OBJ_FILL and w not in OBJ_PRON and w not in DATE_FILL and not DONE.fullmatch(w)]
            if self.terms(" ".join(words)) - known:
                return False
        return True

    def _anchor_days(self, sent: str, sents: List[str], i: int) -> Tuple[str, List[str]]:
        """Day words of a sentence about a dated fact, matched to the call date; a wrong one becomes the fact's date."""
        if not DAYWORD.search(sent) or FUTURE.search(sent) or not DONE.search(sent) or not self.dated:
            return sent, []
        subj = self._subjects_near(sents, i, set(self.dated))
        dates = set().union(*(self.dated[s] for s in subj)) if subj else set()
        if len(dates) != 1 or not self._about_fact(sent, subj):
            return sent, []
        fact = next(iter(dates))
        fixed: List[str] = []

        def sub(m):
            w = m.group(1).lower()
            day = self.call_date - dt.timedelta(days=1 if w in ("yesterday", "вчора", "учора") else 0)
            if day == fact:
                return m.group(0)
            fixed.append(w)
            if w in ("сьогодні", "вчора", "учора"):
                return fact.strftime("%d.%m")
            en = f"{MONTHS[fact.month - 1]} {fact.day}"
            return en if ANCHOR_PREP.search(sent[:m.start()]) else "on " + en
        return DAYWORD.sub(sub, sent), fixed

    def check(self, phrase: str) -> Tuple[str, List[dict]]:
        """(the phrase that keeps the rules, what was changed). An empty phrase: every sentence broke a rule."""
        if not self.active or not (phrase or "").strip():
            return phrase, []
        sents = [s for s in SENT.split(phrase.strip()) if s.strip()]
        pterms = self.terms(phrase)
        kept, log = [], []
        for i, s in enumerate(sents):
            hit = self._breaks(s, pterms, sents, i)
            if hit:
                log.append({"cut": s[:200], "rules": [r.brief() for r in hit]})
                continue
            s2, fixed = self._anchor_days(s, sents, i)
            if fixed:
                log.append({"date": s[:200], "to": s2[:200], "rules": [{"id": "date", "kind": "date", "text": ",".join(fixed)}]})
            kept.append(s2)
        return (" ".join(kept) if log else phrase), log


def load_cfg(root: Optional[Path] = None) -> dict:
    import yaml
    root = root or Path(__file__).resolve().parents[3] / "rules"
    p = root / "diet.yaml"
    d = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    return dict(DEFAULTS, **as_cfg(d.get("brief_guard")))


def as_cfg(v) -> dict:
    """The guard's settings from a config value: a dict as is, a plain true or false as "enabled" (review round 1:
    "brief_guard: false" left the guard on, "true" stopped the engine at start), anything else as none."""
    if isinstance(v, bool):
        return {"enabled": v}
    return dict(v) if isinstance(v, dict) else {}


SAID = ("tip", "answer")        # review round 3: the engine guards no "card" row (the goal card is the brief's own words)


def replay(md: Path, cfg: Optional[dict] = None) -> dict:
    """Every shown phrase of a saved call through the guard of its brief: how many broke a rule, and how many break
    one after the guard (a second pass over the guarded phrase, by the same rules). The gists the engine checks too
    (an answer's, a tip's whose phrase is gone) are counted apart. Only the rows the engine guards live."""
    from . import call_layout
    brief_p = call_layout.sidecar_of(md, ".brief.md")
    tips_p = call_layout.sidecar_of(md, ".tips.jsonl")
    brief = brief_p.read_text(encoding="utf-8") if brief_p.exists() else ""
    g = Guard(brief, call_date_of(md, brief), cfg if cfg is not None else load_cfg())
    rows = [json.loads(x) for x in tips_p.read_text(encoding="utf-8").splitlines() if x.strip()] if tips_p.exists() else []
    before, after, changed = 0, 0, []
    phrases, gists, gists_broke = 0, 0, 0
    for r in rows:
        if r.get("kind") not in SAID or r.get("partial"):
            continue
        out = ""
        if r.get("phrase"):
            phrases += 1
            out, log = g.check(r["phrase"])
            if log:
                before += 1
                changed.append({"at": r.get("at"), "kind": r.get("kind"), "log": log, "kept": bool(out.strip())})
                if g.check(out)[1]:
                    after += 1
        gist = re.sub(r"^[^\w\d]*", "", str(r.get("gist") or ""))
        # as Engine.guard_phrase (review round 1): an answer's gist, a tip's when its phrase was cut whole; review
        # round 6: a tip that never had a phrase is not checked there, so it is not counted here
        if gist and (r.get("kind") != "tip" or (r.get("phrase") and not out.strip())):
            gists += 1
            gout, glog = g.check(gist)
            if glog:
                gists_broke += 1
                changed.append({"at": r.get("at"), "kind": r.get("kind") + " gist", "log": glog, "kept": True})
                if g.check(gout)[1]:
                    after += 1
    return {"phrases": phrases, "rules": len(g.rules), "done_subjects": len(g.done_subjects()),
            "dated_subjects": len(g.dated), "goal": bool(g.goal), "broke_before": before, "broke_after": after,
            "gists": gists, "gists_broke": gists_broke, "_changed": changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--md", required=True, help="the call's transcript (<stem>.app.md)")
    ap.add_argument("--list", action="store_true", help="also list what was cut or re-dated: call text, keep it off the repo")
    a = ap.parse_args(argv)
    res = replay(Path(a.md))
    changed = res.pop("_changed")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if a.list:
        for c in changed:
            for x in c["log"]:
                print(c["at"], c["kind"], [r["kind"] for r in x["rules"]], "|", x.get("cut") or x.get("date"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
