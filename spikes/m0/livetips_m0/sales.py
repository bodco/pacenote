"""Sales mode (Pacenote 0.8.7, rules/sales.yaml): the qualification tracker of the call picture, the sales tips
(objection, qualify, pain, next_step, competitor, signal), answer cards and the after-call summary (<stem>.sales.json).
Off unless the call's cfg has sales.enabled."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import call_layout
from typing import Dict, List, Optional

ORDER = {"unknown": 0, "partial": 1, "known": 2}
DECIDER_KEYS = ("authority", "economic_buyer", "decision")
QUOTE_WORDS = 20        # D49: a quote that leaves the call page is at most 20 words


def short_quote(s, n: int = QUOTE_WORDS) -> str:
    """PB-113 (D49): a quote cut to n words ("..." when cut)."""
    w = str(s or "").split()
    return " ".join(w) if len(w) <= n else " ".join(w[:n]) + "..."


def plan_from_sheet(sheet: Optional[dict], keys: List[str], method: Optional[str] = None,
                    default_method: str = "general") -> Optional[List[str]]:
    """PB-113 (SX6): the call plan of the prep, the method's criteria the Meeting Sheet's Qualification block has not
    known yet (level other than green, the same rule as the prep's Gaps rows, PB-112), in the method's order.
    None: no prep with a visible Qualification block (no plan), or a block built with another method than the call's
    (the block's own method, a block without one is the default method's, as the sheet and the call page read it;
    methods can share criteria, so the keys alone do not tell). Without the call's method: a block whose criteria are
    all outside this method."""
    from .sheet.readiness import _block, _level, _live
    qual = _block(sheet, "qualification") if isinstance(sheet, dict) else None
    if qual is None or qual.get("visible", True) is False:
        return None
    if method and str(qual.get("method") or default_method).strip() != method:
        return None
    seen = {(f.get("value") or {}).get("key") for f in qual.get("facts") or [] if isinstance(f, dict) and _live(f)} - {None}
    if seen and not seen & set(keys):
        return None
    return [k for k in keys if _level(qual, k)[0] != "green"]


def method_score(d: dict) -> dict:
    """PB-113 (SX6, rules/sales.yaml > after_call > method_score): the call against its method, from the tracker's
    own criteria (no second model call). A criterion: 0 not covered, 1 partly, 2 covered; skipped = None (N/A).
    Plan vs fact: the points of the planned criteria over 2 x planned (skipped ones leave the plan; criteria
    outside the plan are a bonus, never a minus); share None without a plan. The next step: set (what, date and
    owner), no_owner, no_date or none. The app computes the same (LiveTipsCore SalesScore, Fixtures/sales-score)."""
    crit = [c for c in d.get("criteria") or [] if isinstance(c, dict)]
    rows = []
    for c in crit:
        skip = bool(c.get("skip"))
        rows.append({"key": str(c.get("criterion") or c.get("key") or ""), "score": None if skip else ORDER.get(c.get("state"), 0),
                     "quote": short_quote(c.get("quote")), "t": str(c.get("t") or "")})
    plan = d.get("plan")
    by = {r["key"]: r for r in rows}
    planned = [by[k] for k in plan or [] if k in by and by[k]["score"] is not None]
    points = sum(r["score"] for r in planned)
    ns = d.get("next_step") if isinstance(d.get("next_step"), dict) else {}
    what, due, owner = (str(ns.get(k) or "").strip() for k in ("what", "due", "owner"))
    status = "none" if not what else "no_date" if not due else "no_owner" if not owner else "set"
    return {"criteria": rows,
            "plan": {"has": plan is not None, "planned": len(planned), "points": points,
                     "covered": sum(1 for r in planned if r["score"] == 2), "partly": sum(1 for r in planned if r["score"] == 1),
                     "bonus": sum(1 for r in rows if r["key"] not in (plan or []) and (r["score"] or 0) > 0),
                     # half up, as the app rounds (round() would give 0.12 for 1 of 8 points, the app 0.13)
                     "share": int(points * 100.0 / (2 * len(planned)) + 0.5) / 100.0 if planned else None},
            "next_step": status}


def deal_risks(d: dict) -> List[dict]:
    """PB-113 (SX6): the deal's risks by rule, never a model's guess: no next step with a date, nobody known who
    decides, a stakeholder against, an objection left without an answer, a competitor named, a price over the limit."""
    out: List[dict] = []
    ns = d.get("next_step") if isinstance(d.get("next_step"), dict) else {}
    if not (str(ns.get("what") or "").strip() and str(ns.get("due") or "").strip()):
        out.append({"kind": "no_next_step", "what": ""})
    crit = {str(c.get("criterion") or c.get("key") or ""): c for c in d.get("criteria") or [] if isinstance(c, dict)}
    people = [p for p in d.get("stakeholders") or [] if isinstance(p, dict)]
    if not any(p.get("role") == "decider" for p in people) and \
            not any((crit.get(k) or {}).get("state") == "known" for k in DECIDER_KEYS):
        out.append({"kind": "no_decider", "what": ""})
    out += [{"kind": "against", "what": str(p.get("name") or "")} for p in people
            if p.get("name") and (p.get("role") == "blocker" or p.get("stance") == "against")]
    out += [{"kind": "objection_open", "what": str(o.get("what") or "")} for o in d.get("objections") or []
            if isinstance(o, dict) and o.get("what") and not str(o.get("answer") or "").strip()]
    out += [{"kind": "competitor", "what": str(c.get("name") or "")} for c in d.get("competitors") or [] if isinstance(c, dict) and c.get("name")]
    out += [{"kind": "over_limit", "what": str(b.get("what") or "")} for b in d.get("limit_breach") or [] if isinstance(b, dict) and b.get("what")]
    return out[:8]


def next_call(d: dict, limit: int = 5) -> List[dict]:
    """PB-113 (SX6): a short "for the next call" list: the planned criteria not covered yet (all criteria without a
    plan; skipped ones never), each with its question (d["asks"]), then objections without an answer, then the next
    step when it has no date."""
    sc = method_score(d)
    plan = d.get("plan")
    asks = d.get("asks") if isinstance(d.get("asks"), dict) else {}
    out = [{"kind": "criterion", "key": r["key"], "what": str(asks.get(r["key"]) or "")} for r in sc["criteria"]
           if r["score"] is not None and r["score"] < 2 and (plan is None or r["key"] in plan) and r["key"] != "next_step"]
    out += [{"kind": "objection", "key": "", "what": str(o.get("what") or "")} for o in d.get("objections") or []
            if isinstance(o, dict) and o.get("what") and not str(o.get("answer") or "").strip()]
    if sc["next_step"] in ("none", "no_date"):       # always on the list, even when it is full
        return out[:limit - 1] + [{"kind": "next_step", "key": "", "what": ""}]
    return out[:limit]


def words(s: str) -> set:
    return {w for w in re.findall(r"[\w']+", (s or "").lower()) if len(w) > 2}


CARD_TYPES = ("answer", "competitor", "price")
# S1: battlecard and price-limit lines of a card (rules/sales.yaml > answer_cards > fields)
CARD_FIELDS = {"they win:": "they_win", "we win:": "we_win", "trap:": "trap", "limit:": "limit"}


def parse_cards(text: str) -> List[dict]:
    """answer-cards.md: "## question or topic", the answer below, optional "Tags:" and "Use when:" lines.
    S1: optional "Type: answer|competitor|price", battlecard lines "They win:", "We win:", "Trap:" and a price
    "Limit:". A card without Type but with "Tags: competitor" is a competitor card (older files keep working)."""
    cards, cur = [], None
    for ln in (text or "").splitlines():
        if ln.startswith("## "):
            if cur:
                cards.append(cur)
            cur = {"title": ln[3:].strip(), "answer": [], "tags": [], "use_when": "", "type": "",
                   "they_win": "", "we_win": "", "trap": "", "limit": ""}
        elif cur is not None:
            low = ln.strip().lower()
            field = next((f for pre, f in CARD_FIELDS.items() if low.startswith(pre)), None)
            if low.startswith("tags:"):
                cur["tags"] = [t.strip().lower() for t in ln.split(":", 1)[1].split(",") if t.strip()]
            elif low.startswith("use when:"):
                cur["use_when"] = ln.split(":", 1)[1].strip()
            elif low.startswith("type:"):
                t = ln.split(":", 1)[1].strip().lower()
                cur["type"] = t if t in CARD_TYPES else ""
            elif field:
                cur[field] = ln.split(":", 1)[1].strip()
            elif ln.strip():
                cur["answer"].append(ln.strip())
    if cur:
        cards.append(cur)
    for c in cards:
        c["answer"] = " ".join(c["answer"])
        if not c["type"]:
            c["type"] = "competitor" if "competitor" in c["tags"] else ("price" if c["limit"] else "answer")
    return cards


def card_lines(c: dict, lang: str = "en") -> List[str]:
    """The battlecard or limit lines of a card, labelled ("We win: ...", "Limit: ...")."""
    uk = lang == "uk"
    return [(ua if uk else en) + ": " + c[f]
            for f, en, ua in (("we_win", "We win", "Ми сильніші"), ("they_win", "They win", "Вони сильніші"),
                              ("trap", "Ask", "Спитайте"), ("limit", "Limit", "Межа")) if c.get(f)]


def card_text(c: dict, lang: str = "en") -> str:
    """S1: a card in one line for the model and the tips: the answer plus its battlecard or limit lines."""
    return " ".join(p for p in [c.get("answer") or ""] + card_lines(c, lang) if p).strip()


def price_limits(cards: List[dict]) -> List[dict]:
    """S1: the price cards with a Limit line (rules/sales.yaml > tips > price_limit)."""
    return [c for c in cards or [] if c.get("type") == "price" and c.get("limit")]


def crm_stage(brief_path) -> str:
    """S1: the deal stage of the CRM snapshot next to the brief (<base>.brief.md -> <base>.crm.md, "- Stage:")."""
    if not brief_path:
        return ""
    p = Path(str(brief_path))
    name = p.name
    p = call_layout.place((name[: -len(".brief.md")] if name.endswith(".brief.md") else p.stem) + ".crm.md", p.parent)
    try:
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip().lower().startswith("- stage:"):
                return ln.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


def match_stage(rules: dict, crm_name: str) -> str:
    """S1: a generic stage key (rules/sales.yaml > stages) for a CRM stage name, or "" when none matches."""
    low = re.sub(r"[\s_-]+", "", (crm_name or "").lower())
    if not low:
        return ""
    for key, st in (rules.get("stages") or {}).items():
        if any(str(w).lower() in low for w in st.get("words") or []):
            return key
    return ""


def load_cards(root: str) -> List[dict]:
    p = Path(root or ".") / "pacenote" / "answer-cards.md"
    try:
        return parse_cards(p.read_text(encoding="utf-8"))
    except OSError:
        return []


def best_card(text: str, cards: List[dict], min_share: float = 0.34) -> Optional[dict]:
    """The card whose title, tags and use-when share the most words with the text (at least a third of its words)."""
    w = words(text)
    best, score = None, 0.0
    for c in cards:
        cw = words(c["title"] + " " + " ".join(c["tags"]) + " " + c["use_when"])
        if not cw:
            continue
        sc = len(w & cw) / len(cw)
        if sc > score:
            best, score = c, sc
    return best if score >= min_share else None


def ranked_cards(text: str, cards: List[dict], k: int = 3, min_share: float = 0.2) -> List[dict]:
    """0.8.7 (H4.5): the cards that match the text best (title, tags, use-when and answer words), best first."""
    w = words(text)
    scored = []
    for i, c in enumerate(cards or []):
        head = words(c["title"] + " " + " ".join(c["tags"]) + " " + c["use_when"])
        body = words(c.get("answer", ""))
        if not head and not body:
            continue
        sc = len(w & head) / max(1, len(head)) + 0.5 * len(w & body) / max(1, len(body | w))
        if sc >= min_share:
            scored.append((-sc, i, c))
    return [c for _, _, c in sorted(scored, key=lambda x: (x[0], x[1]))[:k]]


def cards_block(text: str, cards: List[dict]) -> str:
    """0.8.7 (H4.5, rules/sales.yaml > ask_order): answer cards go before the brief and the project memory."""
    hits = ranked_cards(text, cards)
    if not hits:
        return ""
    return ("ANSWER CARDS (sales mode: look here FIRST, then the brief and the project memory; when a card answers, "
            "use its answer and say it comes from the card):\n" +
            "\n".join("- " + c["title"] + ": " + card_text(c) for c in hits) + "\n\n")


def observed_seller(meta: Optional[dict]) -> bool:
    """0.8.7 (H2, rules/sales.yaml > coach): the PM watches someone else sell (interview observer, coach call mentor)."""
    meta = meta or {}
    role = meta.get("hiring_role") or meta.get("coach_role") or ""
    return (meta.get("call_type") == "interview" and role == "observer") or \
        (meta.get("call_type") == "coach" and role == "mentor")


class SalesTracker:
    def __init__(self, rules: dict, method: str = "", lang: str = "uk", cards: Optional[List[dict]] = None,
                 planned_s: float = 1800.0):
        self.rules = rules or {}
        methods = self.rules.get("methods") or {}
        self.method = method if method in methods else self.rules.get("default_method", "general")
        self.spec = methods.get(self.method) or {"criteria": []}
        self.judge = "seller" if self.spec.get("judge") == "seller" else "client"     # S1
        self.lang = lang if lang in ("en", "uk") else "en"     # PB-381: fixed texts of another language fall back to English
        self.cards = cards or []
        self.planned_s = max(300.0, float(planned_s or 1800))
        self.deal: Dict[str, dict] = {c["key"]: {"criterion": c["key"], "state": "unknown", "what": "", "quote": "", "t": ""}
                                      for c in self.spec.get("criteria", [])}
        self.objections: List[dict] = []
        self.next_step: dict = {}
        self.signals: List[dict] = []
        # S1 (rules/sales.yaml > call_picture): the deal blocks beyond qualification
        self.competitors: List[dict] = []
        self.price_talk: List[dict] = []
        self.limit_breach: List[dict] = []
        self.stakeholders: List[dict] = []
        self.mutual_plan: List[dict] = []
        self.stage = ""            # the generic stage key (rules/sales.yaml > stages), "" when unknown
        self.stage_crm = ""        # the CRM's own stage name
        self.pm_fixed: Dict[str, dict] = {}
        self.fired: set = set()
        self.observed = False        # 0.8.7 (H2): tips address the seller the PM watches (rules/sales.yaml > coach)
        self.plan: Optional[List[str]] = None   # PB-113 (SX6): the prep's plan (plan_from_sheet), None = no prep plan
        self.q_last: Optional[float] = None     # PB-114 (SX7): when the last qualify reminder came (s into the call)
        self.q_window = 0                       # PB-114: how many of the time windows (25/50/75%) are used up

    # ---- the call picture
    def criteria_text(self) -> str:
        return "\n".join("{} | {} | {}".format(c["key"], c["name"]["en"], c["explain"]["en"]) for c in self.spec.get("criteria", []))

    def set_stage(self, crm_name: str) -> None:
        """S1: the CRM's deal stage; its generic stage sets the focus (which criteria are asked first)."""
        self.stage_crm = str(crm_name or "")[:60]
        self.stage = match_stage(self.rules, self.stage_crm)

    def focus(self) -> List[str]:
        return list(((self.rules.get("stages") or {}).get(self.stage) or {}).get("focus") or [])

    def extra(self) -> tuple:
        cp = self.rules.get("call_picture") or {}
        key, rule = cp.get("key", ""), cp.get("rule", "")
        if self.judge == "seller":        # S1: an approach (Challenger) tracks what the seller does
            rule += "\n" + cp.get("judge_seller", "")
        rule += "\nQUALIFICATION CRITERIA (" + self.method + "; key | name | meaning):\n" + self.criteria_text()
        lim = price_limits(self.cards)
        if lim and cp.get("key_limits"):  # S1: price limits only from cards with Type price
            key += ", " + cp["key_limits"]
            rule += "\n" + cp.get("rule_limits", "") + "\nPRICE LIMITS:\n" + \
                "\n".join("- " + c["title"] + ": " + c["limit"] for c in lim[:8])
        return key, rule

    def update(self, sit: dict) -> None:
        for d in sit.get("deal") or []:
            k = str(d.get("criterion") or "")
            if k not in self.deal or k in self.pm_fixed:
                continue
            st = d.get("state") if d.get("state") in ORDER else "unknown"
            if ORDER[st] >= ORDER[self.deal[k]["state"]]:
                self.deal[k] = {"criterion": k, "state": st, "what": str(d.get("what") or "")[:160],
                                "quote": str(d.get("quote") or "")[:200], "t": str(d.get("t") or "")}
        for o in sit.get("objections") or []:
            if o.get("what") and not any(words(o["what"]) and len(words(o["what"]) & words(x["what"])) * 2 >= len(words(o["what"])) for x in self.objections):
                self.objections.append({"what": str(o["what"])[:160], "answer": str(o.get("answer") or "")[:200], "t": str(o.get("t") or "")})
        if (sit.get("next_step") or {}).get("what"):
            self.next_step = {k: str(v or "") for k, v in sit["next_step"].items() if k in ("what", "due", "owner")}
        for s in sit.get("signals") or []:
            if s.get("what") and s["what"] not in [x["what"] for x in self.signals]:
                self.signals.append({"what": str(s["what"])[:160], "t": str(s.get("t") or "")})
        self._update_blocks(sit)

    def _update_blocks(self, sit: dict) -> None:
        """S1: competitors, prices, limit breaches, stakeholders and the mutual action plan; kept across steps."""
        for c in sit.get("competitors") or []:
            name = str(c.get("name") or "").strip()[:60]
            if name and not any(x["name"].lower() == name.lower() for x in self.competitors):
                self.competitors.append({"name": name, "what": str(c.get("what") or "")[:160], "t": str(c.get("t") or "")})
        for pt in sit.get("price_talk") or []:
            what = str(pt.get("what") or "").strip()[:160]
            if what and what not in [x["what"] for x in self.price_talk]:
                self.price_talk.append({"who": "us" if pt.get("who") == "us" else "them", "what": what, "t": str(pt.get("t") or "")})
        for b in sit.get("limit_breach") or []:
            what = str(b.get("what") or "").strip()[:160]
            if what and price_limits(self.cards) and what not in [x["what"] for x in self.limit_breach]:
                self.limit_breach.append({"what": what, "limit": str(b.get("limit") or "")[:160], "t": str(b.get("t") or "")})
        roles = ("decider", "champion", "blocker", "influencer", "user", "unknown")
        stances = ("for", "neutral", "against", "unknown")
        for p in sit.get("stakeholders") or []:
            name = str(p.get("name") or "").strip()[:60]
            if not name:
                continue
            role = p.get("role") if p.get("role") in roles else "unknown"
            stance = p.get("stance") if p.get("stance") in stances else "unknown"
            cur = next((x for x in self.stakeholders if x["name"].lower() == name.lower()), None)
            if cur is None:
                self.stakeholders.append({"name": name, "role": role, "stance": stance,
                                          "quote": str(p.get("quote") or "")[:200], "t": str(p.get("t") or "")})
                continue
            if role != "unknown":          # a known role or stance is never forgotten by a later "unknown"
                cur["role"] = role
            if stance != "unknown":
                cur["stance"] = stance
            if p.get("quote"):
                cur.update(quote=str(p["quote"])[:200], t=str(p.get("t") or cur["t"]))
        for m in sit.get("mutual_plan") or []:
            step = str(m.get("step") or "").strip()[:160]
            if not step:
                continue
            cur = next((x for x in self.mutual_plan if words(x["step"]) and
                        len(words(x["step"]) & words(step)) * 2 >= len(words(step))), None)
            row = {"step": step, "owner": str(m.get("owner") or "")[:40], "due": str(m.get("due") or "")[:30]}
            if cur is None:
                self.mutual_plan.append(row)
            else:
                cur.update({k: v for k, v in row.items() if v})
        self.mutual_plan = self.mutual_plan[:12]
        self.stakeholders = self.stakeholders[:12]

    def set_plan(self, sheet: Optional[dict]) -> None:
        """PB-113 (SX6): the plan is taken once, from the prep as it was when the call started."""
        if self.plan is None:
            self.plan = plan_from_sheet(sheet, list(self.deal), self.method, self.rules.get("default_method", "general"))

    def fix(self, key: str, state: str, what: str = "") -> None:
        """The PM's click in the Deal tab wins over the model (rules/learning.yaml > deal_edit). PB-113: "skip" marks
        a criterion as left out on purpose (N/A in the score), "unskip" counts it again."""
        if key in self.deal and state in ("skip", "unskip"):
            self.deal[key] = dict(self.deal[key], skip=state == "skip")
            self.pm_fixed[key] = self.deal[key]
        elif key in self.deal and state in ORDER:
            self.deal[key] = dict(self.deal[key], state=state, what=what or self.deal[key]["what"])
            self.pm_fixed[key] = self.deal[key]

    def known(self) -> int:
        return sum(1 for d in self.deal.values() if d["state"] == "known")

    def item(self) -> dict:
        """The Deal tab's data for the tips window."""
        crit = []
        for c in self.spec.get("criteria", []):
            d = self.deal.get(c["key"], {})
            crit.append(dict(d, key=c["key"], name=c["name"].get(self.lang) or c["name"]["en"]))
        rec = {"kind": "deal", "method": self.method, "method_name": (self.spec.get("name") or {}).get(self.lang, self.method),
               "chip": bool(self.spec.get("chip")), "known": self.known(), "total": len(crit), "criteria": crit,
               "objections": self.objections, "next_step": self.next_step, "signals": self.signals, **self._blocks()}
        if self.pm_fixed:       # PB-130: a continued call keeps the PM's fixes; a call with none writes the record as before
            rec["pm_fixed"] = sorted(self.pm_fixed)
        return rec

    def restore(self, rec: dict) -> None:
        """PB-130 (Continue call): the deal of the earlier parts from their last "deal" record."""
        for c in rec.get("criteria") or []:
            k = str((c or {}).get("key") or (c or {}).get("criterion") or "")
            if k in self.deal:
                self.deal[k] = {"criterion": k, "state": c.get("state") if c.get("state") in ORDER else "unknown",
                                "what": str(c.get("what") or ""), "quote": str(c.get("quote") or ""), "t": str(c.get("t") or "")}
        for k in ("objections", "signals", "competitors", "price_talk", "limit_breach", "stakeholders", "mutual_plan"):
            if isinstance(rec.get(k), list):
                setattr(self, k, [dict(x) for x in rec[k] if isinstance(x, dict)])
        if isinstance(rec.get("next_step"), dict):
            self.next_step = dict(rec["next_step"])
        for k in ("stage", "stage_crm"):
            if rec.get(k):
                setattr(self, k, str(rec[k]))
        self.pm_fixed = {k: self.deal[k] for k in rec.get("pm_fixed") or [] if k in self.deal}

    def _blocks(self) -> dict:
        """S1: the deal blocks for the Deal tab and the summary; the stage only when the CRM has one."""
        st = (self.rules.get("stages") or {}).get(self.stage) or {}
        return {"competitors": self.competitors, "price_talk": self.price_talk, "limit_breach": self.limit_breach,
                "stakeholders": self.stakeholders, "mutual_plan": self.mutual_plan, "stage": self.stage,
                "stage_crm": self.stage_crm, "stage_name": (st.get("name") or {}).get(self.lang, "")}

    # ---- tips (rules/sales.yaml > tips); each fires once
    def _tip(self, kind: str, key: str, gist: str, phrase: str, t: str, level: str = "orange") -> Optional[dict]:
        uid = "sales-" + kind + "-" + key
        if uid in self.fired:
            return None
        self.fired.add(uid)
        tip = {"kind": "tip", "sales": kind, "uid": uid, "level": level, "gist": gist, "phrase": phrase, "src": t,
               "label": kind}
        if self.observed:
            pre = (self.rules.get("coach_prefix") or {}).get(self.lang) or ("Продавцю: " if self.lang == "uk" else "Seller: ")
            tip.update(gist=pre + gist, to="seller")
        return tip

    def _open(self, planned_only: bool) -> List[dict]:
        """PB-114 (SX7): the criteria still open (unknown, not skipped, not next_step), the stage's focus first, then
        the method's order. planned_only: only the prep's plan (without a prep plan every criterion is planned)."""
        focus = self.focus()          # S1: the stage's criteria are asked first, then the method's order
        crit = sorted(self.spec.get("criteria", []), key=lambda c: focus.index(c["key"]) if c["key"] in focus else len(focus))
        plan = set(self.plan) if planned_only and self.plan is not None else None
        return [c for c in crit if c["key"] != "next_step" and (plan is None or c["key"] in plan)
                and self.deal.get(c["key"], {}).get("state") == "unknown" and not self.deal.get(c["key"], {}).get("skip")]

    def seed_qualify(self, last_s: Optional[float]) -> None:
        """PB-130: a continued call keeps the earlier parts' reminder pace. `last_s` = when the last qualify reminder of
        the earlier parts came (s into the call), None when none came: the gap counts from it and the time windows it
        had reached stay used up, as if the call had not stopped."""
        if last_s is None:
            return
        q = (self.rules.get("tips") or {}).get("qualify") or {}
        q = q if isinstance(q, dict) else {}
        last_s = max(0.0, float(last_s))
        self.q_last = last_s
        reached = sum(1 for w in q.get("windows") or (0.25, 0.5, 0.75) if last_s >= float(w) * self.planned_s)
        self.q_window = max(self.q_window, reached)

    def _qualify(self, sit: dict, elapsed_s: float, pause: bool) -> Optional[dict]:
        """PB-114 (SX7, rules/sales.yaml > tips > qualify): one reminder about an open criterion when the client
        touches its topic (any open criterion), at a pause or when a time window is reached (planned criteria only);
        never in the first minutes and at most one per gap. Each criterion is reminded once."""
        q = (self.rules.get("tips") or {}).get("qualify") or {}
        q = q if isinstance(q, dict) else {}
        if elapsed_s < float(q.get("quiet_s", 180)):
            return None
        if self.q_last is not None and elapsed_s - self.q_last < float(q.get("gap_s", 300)):
            return None
        fresh = lambda c: "sales-qualify-" + c["key"] not in self.fired  # noqa: E731
        near = {str(k) for k in sit.get("adjacent") or [] if isinstance(k, str)}
        pick = next((c for c in self._open(False) if c["key"] in near and fresh(c)), None)
        reached = sum(1 for w in q.get("windows") or (0.25, 0.5, 0.75) if elapsed_s >= float(w) * self.planned_s)
        window = reached > self.q_window
        if pick is None and (pause or window):
            pick = next((c for c in self._open(True) if fresh(c)), None)
        if pick is None:
            return None
        uk = self.lang == "uk"
        ask = (pick.get("ask") or {}).get(self.lang) or (pick.get("ask") or {}).get("en") or [""]
        name = pick["name"].get(self.lang) or pick["name"]["en"]
        if self.judge == "seller":      # S1: Challenger, a step of the seller not done yet
            head = "Ще не зроблено: " if uk else "Not done yet: "
        else:
            head = "Ще не зʼясовано: " if uk else "Not clear yet: "
        self.q_last = elapsed_s
        self.q_window = max(self.q_window, reached)     # a late reminder uses up the earlier windows too
        return self._tip("qualify", pick["key"], head + name, ask[0], "")

    def _final(self) -> Optional[dict]:
        """PB-114 (SX7): the one card 5 minutes before the end: the planned criteria still open and the next step
        with a date when there is none yet."""
        uk = self.lang == "uk"
        opened = self._open(True)
        no_step = not (self.next_step.get("what") and self.next_step.get("due"))
        if not opened and not no_step:
            return None
        if not opened:
            gist = "Немає наступного кроку з датою" if uk else "No next step with a date yet"
        else:
            gist = ("Не покрито: " if uk else "Not covered: ") + ", ".join(
                c["name"].get(self.lang) or c["name"]["en"] for c in opened[:5]) + \
                ((". І наступний крок з датою" if uk else ". And a next step with a date") if no_step else "")
        if no_step:
            phrase = "Запропонуйте конкретний крок і дату зараз." if uk else "Propose a concrete step and a date now."
        else:
            ask = opened[0].get("ask") or {}
            phrase = (ask.get(self.lang) or ask.get("en") or [""])[0]
        return self._tip("next_step", "end", gist, phrase, "")

    def tips(self, sit: dict, elapsed_s: float, recent_text: str = "", pause: bool = False) -> List[dict]:
        uk = self.lang == "uk"
        out: List[Optional[dict]] = []
        for o in self.objections:
            c = best_card(o["what"], self.cards)
            ans = (c or {}).get("answer") or o.get("answer") or ""
            out.append(self._tip("objection", o["what"][:40], o["what"], ans, o.get("t", "")))
        left = self.planned_s - elapsed_s
        # PB-114 (SX7): replaces "after 40% of the call or 10 minutes before the end"; the last 5 minutes get the
        # final card instead
        if left > 300:
            out.append(self._qualify(sit, elapsed_s, pause))
        # S1: the pain criterion of each method (SPIN problem, Sandler surface problem)
        pain = next((self.deal[k] for k in ("pain", "identify_pain", "problem", "surface_problem") if k in self.deal), None)
        if pain and pain["state"] == "partial":
            out.append(self._tip("pain", "pain", ("Біль без масштабу: " if uk else "Pain without its size: ") + pain["what"],
                                 "Що буде, якщо нічого не змінювати?" if uk else "What happens if nothing changes?", pain["t"]))
        if left <= 300:
            out.append(self._final())
        for s in self.signals:
            out.append(self._tip("signal", s["what"][:40], s["what"], "Закріпіть: запропонуйте наступний крок зараз." if uk
                                 else "Lock it in: propose the next step now.", s.get("t", "")))
        named = recent_text + " " + " ".join(x["name"] + " " + x["what"] for x in self.competitors)
        for c in self.cards:
            if c.get("type") == "competitor" and words(c["title"]) & words(named):
                out.append(self._tip("competitor", c["title"][:40], c["title"], card_text(c, self.lang), ""))
        out += self._block_tips(elapsed_s)
        return [x for x in out if x]

    def _block_tips(self, elapsed_s: float) -> List[Optional[dict]]:
        """S1 (rules/sales.yaml > tips): price_limit (red) and stakeholder."""
        uk = self.lang == "uk"
        out: List[Optional[dict]] = []
        lim = price_limits(self.cards)
        for b in self.limit_breach:
            c = next((x for x in lim if b["limit"] and (words(x["limit"]) & words(b["limit"]) or words(x["title"]) & words(b["limit"]))),
                     lim[0] if lim else None)
            limit = (c or {}).get("limit") or b["limit"]
            phrase = ("Уточню, що ми можемо зробити, і повернуся з точною пропозицією." if uk else
                      "Let me check what we can do and come back with an exact offer.")
            if c and c.get("answer"):
                phrase = c["answer"]
            out.append(self._tip("price_limit", b["what"][:40], ("Понад межу: " if uk else "Over the limit: ") + limit,
                                 phrase, b.get("t", ""), level="red"))
        if elapsed_s >= 0.4 * self.planned_s and not any(p["role"] == "decider" for p in self.stakeholders) \
                and not any(self.deal.get(k, {}).get("state") == "known" for k in ("authority", "economic_buyer", "decision")):
            out.append(self._tip("stakeholder", "decider", "Невідомо, хто вирішує" if uk else "Not known who decides",
                                 "Хто ще, крім вас, погоджуватиме це рішення?" if uk else
                                 "Who else besides you will sign off on this?", ""))
        for p in self.stakeholders:
            if p["role"] == "blocker" or p["stance"] == "against":
                out.append(self._tip("stakeholder", "blocker-" + p["name"][:30],
                                     ("Проти: " if uk else "Against: ") + p["name"] + (": " + p["quote"] if p["quote"] else ""),
                                     ("Що {} має побачити, щоб погодитися?" if uk else
                                      "What would {} need to see to be comfortable with this?").format(p["name"]), p.get("t", "")))
        return out

    # ---- after the call (rules/sales.yaml > after_call)
    def summary(self, pm_share: Optional[float] = None, open_questions: int = 0) -> dict:
        d = {"method": self.method, "criteria": list(self.deal.values()), "objections": self.objections,
             "next_step": self.next_step, "signals": self.signals, **self._blocks(),
             "scorecard": {"known": self.known(), "total": len(self.deal), "pm_talk_share": pm_share,
                           "open_questions": open_questions, "next_step_with_date": bool(self.next_step.get("due"))}}
        # PB-113 (SX6, rules/sales.yaml > after_call > method_score): the prep's plan and each criterion's question
        # are kept with the call; the score, the deal risks and the next-call list are computed from the same data
        pick = lambda c: ((c.get("ask") or {}).get(self.lang) or (c.get("ask") or {}).get("en") or [""])[0]  # noqa: E731
        d.update(plan=self.plan, asks={c["key"]: pick(c) for c in self.spec.get("criteria", [])})
        d.update(method_score=method_score(d), risks=deal_risks(d), next_call=next_call(d))
        return d

    def write(self, path: Path, **kw) -> None:
        path.write_text(json.dumps(self.summary(**kw), ensure_ascii=False, indent=1), encoding="utf-8")


def methods_json(rules, lang: str = "en") -> dict:
    """The methods for the app's pickers (Start call, Settings > Projects): names, descriptions and criteria."""
    s = rules.sales or {}
    pick = lambda d: (d or {}).get(lang) or (d or {}).get("en") or ""  # noqa: E731
    out = []
    for key, m in (s.get("methods") or {}).items():
        kind = m.get("kind") or "qualification"
        out.append({"key": key, "name": pick(m.get("name")), "desc": pick(m.get("desc")), "chip": bool(m.get("chip")),
                    # PB-111 (SX4): core methods first in the picker, the rest under More; the "when to use" line; badge
                    "tier": "core" if m.get("tier") == "core" else "more", "when": pick(m.get("when")),
                    "recommended": bool(m.get("recommended")),
                    "kind": kind, "kind_name": pick((s.get("kinds") or {}).get(kind)) or kind,
                    "judge": "seller" if m.get("judge") == "seller" else "client",
                    "criteria": [{"key": c["key"], "name": pick(c.get("name")), "explain": pick(c.get("explain"))}
                                 for c in m.get("criteria") or []]})
    return {"ok": True, "default": s.get("default_method", "general"), "methods": out}


def main(argv=None) -> int:
    import argparse
    from .rules import Rules
    ap = argparse.ArgumentParser()
    ap.add_argument("--methods", action="store_true")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--cards", default="", help="a project folder: list its answer cards")
    a = ap.parse_args(argv)
    if a.cards:
        cards = load_cards(a.cards)
        print(json.dumps({"ok": True, "count": len(cards), "titles": [c.get("title", "") for c in cards]}, ensure_ascii=False))
        return 0
    print(json.dumps(methods_json(Rules(), a.lang), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
