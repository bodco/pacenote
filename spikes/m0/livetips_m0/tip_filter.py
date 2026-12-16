"""PB-248 (owner 11.12, call review 2026-12-11): fewer and better live cards. Plain text checks, no model, no files.

The owner's review of his calls found many repeated tips, risk cards about everyday things that are no project risk,
"❓" on greetings and exclamations, project search cards for small talk and "No direct answer in the project" cards. The engine (engine.py) and the replay (tip_replay.py) share these checks:

- risk_area(text): a risk card is shown only for money, a deadline, the scope, access or a dependency of the project
  (rules/risks.yaml > live_card > areas); RiskGate keeps one card per topic per window_s (5 minutes), and on a daily or
  a stand-up (risks_notes_only) a risk goes to the notes only.
- work_question(text): a real question with content, not a greeting or small talk: the only kind that starts a
  project search card ("heard").
- who_label(who, names, uk): the name on a card comes from the speaker map; anything else (a cluster tag "[S4]", a
  word like "Speaker") becomes "the client".
- wrong_script(text, lang): a card's text in the other alphabet than the call's language (uk: Cyrillic, else Latin);
  the replay counts such gists (the engine's own language checks, say_lang.py, stay as they are).

The "❓" marker itself is made by the recorder (recorder/src/transcriber.py > question_item), which keeps its own copy
of the greeting and fragment rules (it does not import the engine); tests/test_tip_filter_pb248.py keeps them in step.
"""
import re
from typing import Iterable, Optional

from . import topic_gate

# rules/risks.yaml > live_card: the same values; the yaml wins when it is there (engine.load_risk_rules)
DEFAULTS = {
    "window_s": 300,
    "notes_only_titles": r"stand[\s-]?up|daily|дейлі|стендап|щоденн|планерк|scrum",
    # fix round 3 (review: "hours", "late", "later", "waiting", "block..." let everyday risks through): words of the
    # project only; a word that also names everyday things ("платформ" for плат-, "терміново", "ключовий") is left out
    "areas": {
        "money": r"\$|€|₴|\b(?:prices?|pricing|costs?|budget\w*|invoic\w*|payments?|paid|paying|refund\w*|"
                 r"charg(?:e|es|ed|ing)|fees?|money|"
                 r"discount\w*|subscription\w*|billing|revenue|margin|estimat\w*|overrun\w*|unbillable)\b|"
                 r"цін[аиуі]\b|ціною|вартіст\w*|бюджет\w*|інвойс\w*|оплат\w*|платіж\w*|сплат\w*|грош\w*|кошт\w*|"
                 r"списан\w*|списуват\w*|"
                 r"знижк\w*|підписк\w*|ставк\w*|оцінк\w*|естімейт\w*",
        "deadline": r"\b(?:deadlines?|due date|delay\w*|slip\w*|timeline\w*|schedul\w*|releas\w*|launch\w*|"
                    r"go[\s-]?live|milestone\w*|sprint\w*|on time|postpon\w*)\b|"
                    r"дедлайн\w*|термін(?!ов)\w*|строк\w*|реліз\w*|запуск\w*|відклад\w*|спринт\w*|не встигн\w*",
        "scope": r"\b(?:scope|requirement\w*|features?|phases?|change requests?|out of scope|extra work|unpaid|"
                 r"free of charge|for free|contract\w*|deliverable\w*|specs?|specification\w*)\b|"
                 r"скоуп\w*|вимог\w*|фіч\w*|функціонал\w*|фаз[аиуі]\b|фазою|безкоштов\w*|"
                 r"контракт\w*|договір\w*|договор\w*|специфікац\w*|тз\b",
        "access": r"\b(?:access\w*|permission\w*|credential\w*|logins?|passwords?|vpn|admin rights|api keys?|tokens?|"
                  r"sandbox)\b|доступ\w*|акаунт\w*|аккаунт\w*|логін\w*|пароль\w*|токен\w*",
        "dependency": r"\b(?:depend\w*|blocker\w*|blocked by|blocking|approv\w*|third[\s-]party|vendors?|"
                      r"integrat\w*|apis?|sign[\s-]?off|on their side|client side)\b|"
                      r"залеж\w*|блокер\w*|заблок\w*|блокує\w*|погодж\w*|апрув\w*|підрядник\w*|інтеграц\w*|"
                      r"з їхнього боку",
    },
    # an everyday cause is no project risk, whatever area word it has ("the SIM card may block the release"): a SIM
    # card, the power, a UPS, the mobile network, home internet, a device, health, the weather, travel, family
    # (words that are also software or payments terms, "router", "generator", "visa", "traffic", are left out)
    "everyday": r"(?<![-\w])ups\b|\b(?:sim(?:[\s-]?cards?)?|lte|[345]g|wi-?fi|power (?:outage|cut|went|is out)|"
                r"electricity|blackout|outage at home|battery|charger|phone (?:battery|signal)|"
                r"home internet|internet at home|weather|sick|doctor|flu|kids?|school|flight|airport)\b|"
                r"сім[\s-]?карт\w*|сімк\w*|світл[оаі]\b|електр(?:ик|оенерг|опостач)\w*|"
                r"(?:відключен|вимкнен)\w* (?:світла|живлення|електр\w*)|дбж|акумулятор\w*|батаре\w*|зарядк\w*|"
                r"мобільн\w* зв.яз\w*|інтернет\w* вдома|домашн\w* інтернет\w*|погод[аиіу]\b|погодою|хвор\w*|лікар\w*|"
                r"дитин\w*|діт(?:и|ей)\b|школ\w*|тривог\w*|укритт\w*|аеропорт\w*",
}

# Greetings, checks of the line and small talk: never a question to the PM ("How are you?", "Can you hear me?").
SMALL_TALK = re.compile(
    r"\b(?:how are you|how(?:'s| is) it going|how are things|how was your (?:day|weekend|holiday)|what's up|"
    r"can you (?:hear|see) me|do you hear me|are you there|is it (?:ok|okay) if i|good (?:morning|afternoon|evening)|"
    r"hello|hi there|nice to (?:meet|see) you|how's the weather|did you have (?:lunch|a good)|"
    r"як справи|як ти(?= *[?,.!]| *$| там)|як ви(?= *[?,.!]| *$| там)|як життя|як вихідні|ви мене чуєте|мене чути|"
    r"чуєте мене|мене видно|ви тут|привіт|добрий день|доброго ранку|добрий вечір)\b", re.I)
# words that only fill a greeting ("How are you doing today, guys?"): recorder QCARD_SMALL_REST holds the same
SMALL_REST = set("""doing today there guys everyone everybody folks again both team still сьогодні там всі усі
вам тобі нормально друзі колеги взагалі хлопці""".split())
_QWORDS = set("""what why how when where which who whom whose is are was were do does did can could will would
should have has any що чому як коли де куди який яка яке які хто чи скільки навіщо""".split())
_FILLERS = set("""so and but okay ok well then also now right а і й ну так то ок гаразд добре""".split())

WORD = re.compile(r"[\w'ʼ’]+")
CYR = re.compile(r"[а-яіїєґ]", re.I)
LAT = re.compile(r"[a-z]", re.I)


def _compile(cfg: Optional[dict]) -> dict:
    c = dict(DEFAULTS, **(cfg or {}))
    areas = dict(DEFAULTS["areas"], **(c.get("areas") or {}))
    return {"window_s": float(c["window_s"]), "notes_only": re.compile(str(c["notes_only_titles"]), re.I),
            "areas": {k: re.compile(v, re.I) for k, v in areas.items()},
            "everyday": re.compile(str(c.get("everyday") or DEFAULTS["everyday"]), re.I)}


_DEFAULT = _compile(None)


def load_rules(root=None) -> dict:
    """rules/risks.yaml > live_card (window_s, notes_only_titles; areas only when the yaml names them), else {}."""
    from pathlib import Path
    try:
        import yaml
        p = Path(root or Path(__file__).resolve().parents[3] / "rules") / "risks.yaml"
        d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, ImportError, ValueError):
        return {}
    v = d.get("live_card") if isinstance(d, dict) else None
    return dict(v) if isinstance(v, dict) else {}


def risk_area(text: str, cfg: Optional[dict] = None) -> Optional[str]:
    """The project area a risk names (money, deadline, scope, access, dependency), else None: not a project risk. A
    risk with an everyday cause (a SIM card, the power, a UPS, the mobile network, health...) is none either."""
    c = _compile(cfg) if cfg else _DEFAULT
    t = str(text or "")
    if c["everyday"].search(t):
        return None
    return next((k for k, rx in c["areas"].items() if rx.search(t)), None)


def risks_notes_only(meta: Optional[dict], cfg: Optional[dict] = None) -> bool:
    """A daily or a stand-up: risks stay in the call picture and the notes, no card (owner 11.12). Told by the call's
    title or by its Meeting Sheet preset."""
    meta = meta or {}
    if str(meta.get("preset") or meta.get("sheet_preset") or "") == "standup":
        return True
    rx = (_compile(cfg) if cfg else _DEFAULT)["notes_only"]
    return bool(rx.search(str(meta.get("title") or "")))


class RiskGate:
    """One risk card per topic per window_s. A topic is the risk's own words (topic_gate.stems, the same matcher as the
    tip gate, so "Ledgerly price sync" and "price sync in Ledgerly" are one)."""

    def __init__(self, cfg: Optional[dict] = None):
        self.cfg = _compile(cfg)
        self.shown = []                 # (stems, at)

    def why_not(self, text: str, now: float, meta: Optional[dict] = None) -> Optional[str]:
        """None: show the card (and remember it). Else risk_notes_only, risk_not_project or risk_repeat."""
        if risks_notes_only(meta) or self.cfg["notes_only"].search(str((meta or {}).get("title") or "")):
            return "risk_notes_only"
        t = str(text or "")
        if self.cfg["everyday"].search(t) or not any(rx.search(t) for rx in self.cfg["areas"].values()):
            return "risk_not_project"
        st = topic_gate.stems(text)
        w = self.cfg["window_s"]
        for s, at in self.shown:
            if now - at <= w and st and s and len(st & s) / min(len(st), len(s)) >= 0.5:
                return "risk_repeat"
        self.shown = [(s, at) for s, at in self.shown if now - at <= w] + [(st, now)]
        return None


_near = topic_gate.near


def topic_left(tip_topic: str, then_topic: str, now_topic: str) -> bool:
    """PB-248: the call picture's topic when the trigger line ended (then_topic) is not the topic now, and the tip is
    not on the topic now either: the talk left the tip's subject. Unknown (an empty topic) is never left."""
    if not (str(tip_topic or "").strip() and str(then_topic or "").strip() and str(now_topic or "").strip()):
        return False
    return not _near(then_topic, now_topic) and not _near(tip_topic, now_topic)


def small_talk(text: str) -> bool:
    return bool(SMALL_TALK.search(str(text or "")))


def only_small_talk(text: str) -> bool:
    """A greeting or a check of the line with nothing else: left after it, no word of 4+ letters other than a
    question word, a filler, a greeting filler (SMALL_REST) or a capitalised name. "Як справи з релізом?" and "Hello,
    what's the status?" ask; "Hi Mike, how are you today?" does not. The recorder's only_small_talk is the same."""
    t = str(text or "")
    if not SMALL_TALK.search(t):
        return False
    rest = WORD.findall(SMALL_TALK.sub(" ", t))
    skip = _QWORDS | _FILLERS | SMALL_REST
    return not [w for w in rest if len(w) >= 4 and w.lower() not in skip and not w[0].isupper()]


def work_question(text: str) -> bool:
    """A question with work content: asked (topic_gate.is_ask: "?", a question word or a request), not a greeting or
    small talk, and at least two content words ("How are you?" has none, "Can you send the invoice?" has two)."""
    t = str(text or "")
    asks = topic_gate.is_ask(t) or bool(re.match(r"^\W*(?:whether|if|чи)\b", t, re.I))   # "whether the app..."
    if not asks or only_small_talk(t):
        return False
    greeted = small_talk(t)
    if greeted:                         # a greeting with a real question after it still asks ("Як справи з релізом?")
        t = SMALL_TALK.sub(" ", t)
    body = " ".join(w for w in WORD.findall(t) if w.lower() not in topic_gate.ASK_ONLY)
    return len(topic_gate.stems(body)) >= (1 if greeted else 2)


GENERIC_WHO = re.compile(r"\[|\bS\d+\b|speaker|співрозмовник|спікер|unknown|невідом|someone|хтось", re.I)
COLLEAGUE = re.compile(r"colleague|колег", re.I)     # PB-254: an unnamed voice of our side (engine.SpeakerNames.who)


def _nobody(w: str, uk: bool) -> str:
    """PB-254: who an unnamed voice is on a card: "A colleague" for our side, else "The client"."""
    if COLLEAGUE.search(w or ""):
        return "Колега" if uk else "A colleague"
    return "Клієнт" if uk else "The client"


def who_label(who: str, names: Iterable[str], uk: bool) -> str:
    """The name on a card: a name of the speaker map as is; a cluster tag, "Speaker 4" or a name the map does not have
    becomes "the client", "a colleague" for our side (owner 11.12, PB-254: never a wrong or made-up name)."""
    w = " ".join(str(who or "").split())
    known = {" ".join(str(n).split()).lower() for n in names or () if str(n).strip()}
    if w and not GENERIC_WHO.search(w) and w.lower() in known:
        return w
    return _nobody(w, uk)


SPEAKER_TAG = re.compile(r"(?:\b(?:Other side|Other|Інша сторона|Співрозмовник|Speaker|Colleague|Колега)\s*)?\[S\d+\]|"
                         r"\b(?:Speaker|Спікер|Співрозмовник)\s*#?\d+\b", re.I)


def plain_names(text: str, uk: bool) -> str:
    """PB-248: a cluster tag ("Other [S4]", "[S4]"; a bare "S3" is left, it is often a product name) or a numbered
    speaker ("Speaker 4") in a card's text becomes "the client" (owner 11.12: names come from the speaker map, "the
    client" when unsure), PB-254: "a colleague" for a "Colleague [S2]" of our side; capitalised when it opens the text."""
    t = str(text or "")
    own = re.sub(r"[«“\"].*?[»”\"]", " ", SPEAKER_TAG.sub(" ", t))      # a quoted line keeps its own language
    cyr, lat = len(CYR.findall(own)), len(LAT.findall(own))
    ua = cyr > lat if cyr + lat else uk                                   # the card's own language
    client, colleague = ("клієнт", "колега") if ua else ("the client", "a colleague")
    t = SPEAKER_TAG.sub(lambda m: colleague if COLLEAGUE.search(m.group(0)) else client, t)
    return re.sub(r"^(\W*)(" + client + "|" + colleague + ")", lambda m: m.group(1) + m.group(2)[0].upper() + m.group(2)[1:], t)


def plain_who(who: str, uk: bool) -> str:
    """PB-248: the "who" of a card: a cluster tag or "Speaker 4" becomes "the client" ("a colleague" for our side,
    PB-254), a name stays."""
    w = " ".join(str(who or "").split())
    return _nobody(w, uk) if w and GENERIC_WHO.search(w) else w


def wrong_script(text: str, lang: str) -> bool:
    """The text is in the other alphabet than lang: Ukrainian wants Cyrillic letters to be most of the letters, any
    other language Latin ones. Quotes are left out (a quoted question stays as it was said), and so are names (a
    capitalised Latin word in Ukrainian text) and short texts."""
    t = re.sub(r"[«“\"].*?[»”\"]", " ", str(text or ""))
    words = [w for w in WORD.findall(t) if len(w) >= 3]
    if lang == "uk":
        words = [w for w in words if not (LAT.match(w[0]) and w[0].isupper())]
    cyr = sum(1 for w in words if CYR.search(w))
    lat = sum(1 for w in words if LAT.search(w) and not CYR.search(w))
    if cyr + lat < 3:
        return False
    return cyr * 2 < cyr + lat if lang == "uk" else lat * 2 < cyr + lat
