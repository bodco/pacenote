"""Follow-up email draft after a call (Pacenote 0.8, F6, idea 04; rules/followup.yaml). Prints JSON
{"subject", "body", "lang"}; nothing is sent: the app shows it to edit, copy or open in Mail.

  python -m livetips_m0.followup --md <transcript> [--lang auto] [--model claude-sonnet-...]
"""
import argparse
import json
import re
from pathlib import Path
from . import call_layout

import yaml

from . import call_language, callinfo, followup_learn, prompt_additions as PA
from .oneshot import ask_json, emit
from .rules import DEFAULT_RULES

TRANSCRIPT_MISSING = "transcript_missing"      # PB-122-int-H: the error code the app shows as a sentence


def resolve_language(md: Path, lang: str) -> str:
    explicit = call_language.normalize(lang)
    if explicit:
        return explicit
    text = md.read_text(encoding="utf-8", errors="replace")
    return call_language.output_language(md, text)


def rules() -> dict:
    p = DEFAULT_RULES / "followup.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def build_user(md: Path) -> str:
    sit = callinfo.last_item(md, "situation") or {}
    head = callinfo.header(md)
    parts = ["CALL: {} ({})".format(head["title"], head["start"])]
    if sit:
        # 0.8.7.1: the PM's edits on the call page win over the transcript (rules/followup.yaml > model_prompt)
        note = " (as the PM corrected it on the call page; it wins over the transcript)" if sit.get("edited") else ""
        parts.append("CALL PICTURE (decisions, the PM's actions, promises of the other side, open questions)" + note + ":\n" +
                     "\n".join(picture_lines(sit)))
    try:      # 0.10.0 (Meeting Sheet, phase 7): what the preparation wanted and the call did not settle
        from .sheet.aftercheck import followup_lines
        open_ = followup_lines(md)
    except Exception:  # noqa: BLE001
        open_ = []
    plan = sales_plan_lines(md)
    if plan:      # S1 (rules/sales.yaml > after_call > followup): the mutual action plan goes into the email
        parts.append("MUTUAL ACTION PLAN (sales call; put it in the email as a short list with owners and dates):\n" + "\n".join(plan))
    if open_:
        parts.append("FROM THE MEETING SHEET CHECK (ask or propose these in the email when they fit):\n" + "\n".join(open_))
    changed = changed_lines(md)
    if changed:      # PB-55 G5 (flag evidence_store only): the notes' ### What changed, without times and sources
        parts.append("WHAT CHANGED AGAINST EARLIER CALLS (from project memory; write an update of an existing task as an "
                     "update, not a new promise; nothing here is agreed unless the transcript says so):\n" + "\n".join(changed))
    parts.append("TRANSCRIPT:\n" + callinfo.transcript_text(md, 60000))
    return "\n\n".join(parts)


def changed_lines(md: Path) -> list:
    """PB-55 G5: the ### What changed lines of the call's notes as short statements, without the time and the Source
    part (no locators in an email); [] when the notes have none (always with the flag evidence_store off)."""
    from .callnotes import parse_meeting
    p = call_layout.place(md.name[:-3].replace(".named", "") + ".notes.md", md.parent)
    try:
        notes = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for it in parse_meeting(notes).get("changed") or []:
        body = re.split(r"\s(?:Source|Джерело):\s", it.get("text") or "")[0].strip()
        if body and not re.match(r"(?:Maybe the same as|Можливо, те саме)", body):   # a possible match is not for the email
            out.append("- " + body)
    return out


def sales_plan_lines(md: Path) -> list:
    """S1: the mutual action plan and the next step of a sales call, from <stem>.sales.json (edited on the call page)."""
    p = call_layout.sidecar_of(str(md), ".sales.json") if str(md).endswith(".md") else call_layout.sidecar(str(md), ".sales.json")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = ["- {}{}{}".format(m.get("step", ""), " · owner: " + m["owner"] if m.get("owner") else "",
                             " · due: " + m["due"] if m.get("due") else "")
           for m in d.get("mutual_plan") or [] if m.get("step")]
    ns = d.get("next_step") or {}
    if out and ns.get("what"):
        out.append("- Next step: {}{}".format(ns["what"], " · due: " + ns["due"] if ns.get("due") else ""))
    return out


def _due(a: dict) -> str:
    return "(" + a["due"] + ")" if a.get("due") else ""


def picture_lines(sit: dict) -> list:
    return (["Decision: " + d for d in sit.get("decisions") or []] +
            ["PM will: {} {}".format(a.get("what", ""), _due(a)) for a in sit.get("actions") or []] +
            ["{} will: {} {}".format(a.get("who", ""), a.get("what", ""), _due(a)) for a in sit.get("theirs") or []] +
            # PB-104: an ask from a span with the PM's mic muted in Pacenote may have been answered aloud
            [("Not heard (the PM's mic was muted in Pacenote, maybe answered aloud): " if a.get("unheard") else "Open: ")
             + a.get("what", "") for a in sit.get("asks") or [] if a.get("type") != "update"])


def draft(md: Path, lang: str = "auto", model: str = "claude-sonnet-5-5", provider=None, lessons: str = "",
          store: dict = None) -> dict:
    lang = resolve_language(md, lang)
    r = rules()
    system = r.get("model_prompt", "Write a short follow-up email after a work call.").format(LANG=call_language.language_name(lang))
    if lessons.strip():                       # 0.8.5 (rules/learning.yaml): the PM's recurring corrections
        system += "\n\n" + lessons.strip()
    system = PA.append(system, "followup", store)      # PB-8: the PM's additions last, after every rule
    obj, usd = ask_json(system, build_user(md), model, 1500, provider)
    obj = obj or {}
    body = str(obj.get("body") or "").replace(chr(0x2014), "-").strip()
    return {"subject": str(obj.get("subject") or "").replace(chr(0x2014), "-").strip(), "body": body, "lang": lang, "cost_usd": usd}


def revise(md: Path, current: dict, instruction: str, lang: str = "auto", model: str = "claude-sonnet-5-5", provider=None,
           store: dict = None) -> dict:
    """0.8.5: the PM's instruction applied to the current draft (rules/followup.yaml > revise)."""
    lang = resolve_language(md, lang)
    r = rules()
    system = r.get("revise_prompt", "Revise the email as the PM asks.").format(LANG=call_language.language_name(lang))
    system = PA.append(system, "followup", store)      # PB-8
    user = "CURRENT DRAFT:\nSubject: {}\n\n{}\n\nTHE PM'S INSTRUCTION: {}\n\n{}".format(
        current.get("subject", ""), current.get("body", ""), instruction, build_user(md))
    obj, usd = ask_json(system, user, model, 1500, provider)
    obj = obj or {}
    return {"subject": str(obj.get("subject") or current.get("subject") or "").replace(chr(0x2014), "-").strip(),
            "body": str(obj.get("body") or current.get("body") or "").replace(chr(0x2014), "-").strip(), "lang": lang, "cost_usd": usd}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, type=Path)
    ap.add_argument("--lang", default="auto")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--lessons", type=Path, help="a text file with the PM's recurring corrections (rules/learning.yaml)")
    ap.add_argument("--draft", type=Path, help="JSON {subject, body}: the draft to revise")
    ap.add_argument("--instruction", default="")
    ap.add_argument("--learn", action="store_true",
                    help="W15 (C5, Windows): the lessons from edits.jsonl, and log the instruction and hand edits there")
    ap.add_argument("--written", type=Path, help="JSON {subject, body}: the draft as the AI last wrote it (hand edits)")
    ap.add_argument("--edits-only", action="store_true", help="with --learn: only log the hand edits of --draft")
    ap.add_argument("--no-stamp", action="store_true",
                    help="write no prompt stamp next to the call (its files are a temporary copy from the server)")
    a = ap.parse_args(argv)
    if a.learn:                # W15 (C5): hand edits first, as the Mac's logHandEdits before a write or a revise
        current = json.loads(a.draft.read_text(encoding="utf-8")) if a.draft and a.draft.exists() else None
        written = json.loads(a.written.read_text(encoding="utf-8")) if a.written and a.written.exists() else None
        logged = bool(current and written and followup_learn.log_edits(a.md, written, current))
        if a.edits_only:
            emit({"ok": True, "logged": logged})
            return 0
    store = PA.load()      # PB-8: the additions this run starts with go into the prompt and the stamp
    try:
        learned = 0
        if a.instruction and a.draft:
            if a.learn:
                followup_learn.log_instruction(a.md, a.instruction)
            res = revise(a.md, json.loads(a.draft.read_text(encoding="utf-8")), a.instruction, a.lang, a.model, store=store)
        else:
            lessons = a.lessons.read_text(encoding="utf-8") if a.lessons and a.lessons.exists() else ""
            if a.learn and not lessons:
                lessons, learned = followup_learn.lessons()
            res = draft(a.md, a.lang, a.model, lessons=lessons, store=store)
        if a.learn:
            res["lessons"] = followup_learn.lessons()[1] if a.instruction and a.draft else learned
        if a.md.exists() and not a.no_stamp:
            PA.write_stamps(a.md, ("followup",), store)      # PB-8: which prompt wrote the draft or its revision
        emit(dict(res, ok=True))
    except FileNotFoundError as e:      # PB-122-int-H (BUG L): a project on the server wipes a call's files once the server confirmed
        # them, so the transcript can be gone before or during the draft; the app turns the code into a sentence (or restores the call)
        if a.md.is_file():
            emit({"ok": False, "error": str(e)[:300]})        # something else is missing: say what, not the transcript
        else:
            emit({"ok": False, "error": TRANSCRIPT_MISSING})
        return 1
    except Exception as e:  # noqa: BLE001
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
