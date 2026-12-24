"""Rehearsal of a presentation (Pacenote 0.8, F6, idea 10; rules/rehearsal.yaml). Nothing is recorded: the PM
goes through the steps with a timer, then answers 3-4 hard questions in writing and gets a short assessment.

  python -m livetips_m0.rehearse questions --base <prep base> [--lang en] [--model ...]
  python -m livetips_m0.rehearse score --base <prep base> --answers <answers.json> [--lang en] [--model ...]
<prep base> = the path of the preparation without .brief.md. Prints JSON.
"""
import argparse
import json
from pathlib import Path

import yaml

from . import call_layout, call_language
from .oneshot import ask_json, emit
from .rules import DEFAULT_RULES


def lang_name(base: str, lang: str = "en") -> str:
    """PB-381: the name of the language the preparation is written in (its Meeting Sheet says it), else of `lang`, the
    call's language the app sends; any language of the list."""
    try:
        sheet = json.loads(Path(call_layout.sidecar(base, ".sheet.json")).read_text(encoding="utf-8"))
        own = call_language.normalize(sheet.get("language"))
    except (OSError, ValueError, AttributeError):
        own = None
    return call_language.language_name(own or lang)


def rules() -> dict:
    p = DEFAULT_RULES / "rehearsal.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def material(base: str) -> str:
    parts = []
    for ext, cap in ((".brief.md", 20000), (".outline.json", 12000), (".slides.json", 16000), (".facts.json", 8000)):
        p = Path(base + ext)
        if p.exists():
            parts.append("{}:\n{}".format(ext.strip(".").upper(), p.read_text(encoding="utf-8", errors="replace")[:cap]))
    return "\n\n".join(parts) or "(no preparation)"


def _slide(v):
    try:
        n = int(v)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def questions(base: str, lang: str = "en", model: str = "claude-sonnet-5-5", provider=None, who: str = "") -> dict:
    """0.8.5: each question comes with why it is likely and the slide it is about ("items"); "questions" stays the
    plain list for older callers."""
    r = rules()
    n = int(r.get("questions", 4))
    system = r.get("questions_prompt", "Ask {N} hard client questions about this presentation.").format(
        N=n, LANG=lang_name(base, lang), WHO=who or "the client")
    obj, usd = ask_json(system, material(base), model, 1400, provider)
    items = []
    for q in (obj or {}).get("questions") or []:
        d = q if isinstance(q, dict) else {"q": q}
        text = nodash(d.get("q")).strip()
        if text:
            items.append({"q": text, "why": nodash(d.get("why")).strip(), "slide": _slide(d.get("slide"))})
    items = items[:n]
    return {"ok": True, "questions": [x["q"] for x in items], "items": items, "who": who, "cost_usd": usd}


def score(base: str, answers: list, lang: str = "en", model: str = "claude-sonnet-5-5", provider=None) -> dict:
    r = rules()
    system = r.get("score_prompt", "Score each answer 1-5 with one line of feedback.").format(LANG=lang_name(base, lang))
    user = material(base) + "\n\nQUESTIONS AND THE PM'S WRITTEN ANSWERS:\n" + "\n\n".join(
        "Q{}: {}\nA{}: {}".format(i + 1, a.get("q", ""), i + 1, a.get("a", "") or "(no answer)") for i, a in enumerate(answers))
    obj, usd = ask_json(system, user, model, 1500, provider)
    obj = obj or {}
    got = obj.get("answers") or []
    items = [scored(a, got[i] if i < len(got) else {}) for i, a in enumerate(answers)]
    return {"ok": True, "answers": items, "overall": nodash(obj.get("overall")), "cost_usd": usd}


def nodash(v) -> str:
    return str(v or "").replace(chr(0x2014), "-")


def scored(a: dict, s: dict) -> dict:
    """One answer with its score clamped to 1-5 (0 when the model gave none) and the feedback."""
    try:
        sc = max(1, min(5, int(s.get("score", 0))))
    except (TypeError, ValueError):
        sc = 0
    return {"q": a.get("q", ""), "score": sc, "feedback": nodash(s.get("feedback")), "better": nodash(s.get("better")),
            "slide": _slide(s.get("slide")) or _slide(a.get("slide"))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["questions", "score"])
    ap.add_argument("--base", required=True)
    ap.add_argument("--answers", type=Path)
    ap.add_argument("--lang", default="en")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--who", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "questions":
            emit(questions(a.base, a.lang, a.model, who=a.who))
        else:
            emit(score(a.base, json.loads(a.answers.read_text(encoding="utf-8")), a.lang, a.model))
    except Exception as e:  # noqa: BLE001
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
