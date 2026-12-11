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
    "areas": {
        "money": r"\$|€|₴|\b(?:prices?|pricing|costs?|budget\w*|invoic\w*|pay\w*|paid|refund\w*|charg\w*|fees?|money|"
                 r"rates?|discount\w*|subscription\w*|billing|revenue|margin|hours?|estimate\w*|overrun\w*)\b|"
                 r"цін\w*|вартіст\w*|бюджет\w*|інвойс\w*|оплат\w*|плат\w*|грош\w*|кошт\w*|рахун\w*|знижк\w*|"
                 r"підписк\w*|ставк\w*|годин\w*|оцінк\w*",
        "deadline": r"\b(?:deadlines?|dates?|due|delay\w*|slip\w*|late|later|timeline\w*|schedul\w*|releas\w*|launch\w*|"
                    r"go[\s-]?live|milestone\w*|sprint\w*|on time|in time|postpon\w*|behind)\b|"
                    r"дедлайн\w*|термін\w*|строк\w*|дат[аиуі]\b|затрим\w*|запізн\w*|реліз\w*|запуск\w*|"
                    r"відклад\w*|спринт\w*|вчасно|не встиг\w*",
        "scope": r"\b(?:scope|requirement\w*|features?|phases?|change requests?|out of scope|extra work|unpaid|"
                 r"free of charge|for free|contract\w*|deliverable\w*|specs?|specification\w*)\b|"
                 r"скоуп\w*|обсяг\w*|вимог\w*|фіч\w*|функціонал\w*|фаз\w*|додатков\w*|безкоштов\w*|"
                 r"контракт\w*|договір\w*|договор\w*|специфікац\w*|тз\b",
        "access": r"\b(?:access\w*|permission\w*|credential\w*|logins?|accounts?|passwords?|vpn|admin\w*|keys?|tokens?|"
                  r"sandbox|production access|prod access)\b|"
                  r"доступ\w*|прав[аио]?\b|акаунт\w*|аккаунт\w*|логін\w*|пароль\w*|ключ\w*|токен\w*",
        "dependency": r"\b(?:depend\w*|block\w*|waiting|wait for|approv\w*|third[\s-]party|vendors?|suppliers?|"
                      r"integrat\w*|apis?|sign[\s-]?off|on their side|client side)\b|"
                      r"залеж\w*|блок\w*|чека\w*|погодж\w*|апрув\w*|підрядник\w*|інтеграц\w*|з їхнього боку",
    },
}

# Greetings, checks of the line and small talk: never a question to the PM ("How are you?", "Can you hear me?").
SMALL_TALK = re.compile(
    r"\b(?:how are you|how(?:'s| is) it going|how are things|how was your (?:day|weekend|holiday)|what's up|"
    r"can you (?:hear|see) me|do you hear me|are you there|is it (?:ok|okay) if i|good (?:morning|afternoon|evening)|"
    r"hello|hi there|nice to (?:meet|see) you|how's the weather|did you have (?:lunch|a good)|"
    r"як справи|як ти|як ви\b|як життя|як вихідні|ви мене чуєте|мене чути|чуєте мене|мене видно|ви тут|"
    r"привіт|добрий день|доброго ранку|добрий вечір)\b", re.I)

WORD = re.compile(r"[\w'ʼ’]+")
CYR = re.compile(r"[а-яіїєґ]", re.I)
LAT = re.compile(r"[a-z]", re.I)


def _compile(cfg: Optional[dict]) -> dict:
    c = dict(DEFAULTS, **(cfg or {}))
    areas = dict(DEFAULTS["areas"], **(c.get("areas") or {}))
    return {"window_s": float(c["window_s"]), "notes_only": re.compile(str(c["notes_only_titles"]), re.I),
            "areas": {k: re.compile(v, re.I) for k, v in areas.items()}}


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
    """The project area a risk names (money, deadline, scope, access, dependency), else None: not a project risk."""
    areas = (_compile(cfg) if cfg else _DEFAULT)["areas"]
    t = str(text or "")
    return next((k for k, rx in areas.items() if rx.search(t)), None)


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
        if not any(rx.search(str(text or "")) for rx in self.cfg["areas"].values()):
            return "risk_not_project"
        st = topic_gate.stems(text)
        w = self.cfg["window_s"]
        for s, at in self.shown:
            if now - at <= w and st and s and len(st & s) / min(len(st), len(s)) >= 0.5:
                return "risk_repeat"
        self.shown = [(s, at) for s, at in self.shown if now - at <= w] + [(st, now)]
        return None


def _near(a: str, b: str) -> bool:
    sa, sb = topic_gate.stems(a), topic_gate.stems(b)
    return bool(sa and sb) and len(sa & sb) / min(len(sa), len(sb)) >= 0.34


def topic_left(tip_topic: str, then_topic: str, now_topic: str) -> bool:
    """PB-248: the call picture's topic when the trigger line ended (then_topic) is not the topic now, and the tip is
    not on the topic now either: the talk left the tip's subject. Unknown (an empty topic) is never left."""
    if not (str(tip_topic or "").strip() and str(then_topic or "").strip() and str(now_topic or "").strip()):
        return False
    return not _near(then_topic, now_topic) and not _near(tip_topic, now_topic)


def small_talk(text: str) -> bool:
    return bool(SMALL_TALK.search(str(text or "")))


def work_question(text: str) -> bool:
    """A question with work content: asked (topic_gate.is_ask: "?", a question word or a request), not a greeting or
    small talk, and at least two content words ("How are you?" has none, "Can you send the invoice?" has two)."""
    t = str(text or "")
    asks = topic_gate.is_ask(t) or bool(re.match(r"^\W*(?:whether|if|чи)\b", t, re.I))   # "whether the app..."
    if not asks:
        return False
    if small_talk(t):                   # a greeting with a real question after it still asks
        t = SMALL_TALK.sub(" ", t)
    body = " ".join(w for w in WORD.findall(t) if w.lower() not in topic_gate.ASK_ONLY)
    return len(topic_gate.stems(body)) >= 2


GENERIC_WHO = re.compile(r"\[|\bS\d+\b|speaker|співрозмовник|спікер|unknown|невідом|someone|хтось", re.I)


def who_label(who: str, names: Iterable[str], uk: bool) -> str:
    """The name on a card: a name of the speaker map as is; a cluster tag, "Speaker 4" or a name the map does not have
    becomes "the client" (owner 11.12: never a wrong or made-up name)."""
    w = " ".join(str(who or "").split())
    known = {" ".join(str(n).split()).lower() for n in names or () if str(n).strip()}
    if w and not GENERIC_WHO.search(w) and w.lower() in known:
        return w
    return "Клієнт" if uk else "The client"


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
