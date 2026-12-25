"""PB-399: My focus lists the PM's own fields (Settings > Meeting Sheet: Budget, Decision maker, Next step, ...). The model
answers them in the my_focus block, but the same answer often stands in another block (the qualification's Budget and
Authority, the action items' Next step) and My focus said "Not found" next to it. After the build a focus field with no
answer takes the live fact of another block that means the same, with that fact's sources, so the answer is shown once
and cited. A field nobody answers stays as it was (one "not found" fact; the app shows those on one line).

Pure logic over the sheet's blocks: no files, no model."""
import copy
import re
from typing import List

from .derive import is_placeholder

# what a focus field means in the other blocks: the labels and the criterion keys (rules/sales.yaml) that answer it
ALIASES = {
    "budget": ("budget", "бюджет"),
    "decision maker": ("authority", "economic buyer", "decision maker", "decision makers", "decider", "лпр",
                       "особа що ухвалює рішення", "хто ухвалює рішення"),
    "next step": ("next step", "next steps", "наступний крок", "наступні кроки"),
}
LIVE = ("found", "needs_check", "edited")
# blocks that never answer a field: the field's own block, the gaps list, the meeting header and the questions to ask
SKIP = ("my_focus", "gaps", "header", "questions", "verbatim", "red_lines")


def _n(s) -> str:
    return re.sub(r"[\W_]+", " ", str(s or "").lower(), flags=re.U).strip()


def _answers(block: dict, f: dict, names: set) -> bool:
    if block.get("type") in SKIP or block.get("type") == "custom" or f.get("superseded_by") or f.get("status") not in LIVE:
        return False
    if is_placeholder(f.get("text")):
        return False
    return _n(f.get("label")) in names or _n((f.get("value") or {}).get("key")) in names


def _has_answer(f: dict) -> bool:
    return f.get("status") in LIVE + ("conflict", "stale") or f.get("origin") == "user" or bool(f.get("superseded_by"))


def fill(blocks: List[dict], focus: List[str], checked_at: str) -> int:
    """Fills each field of `focus` that My focus holds no answer for from another block's live fact. Returns how many
    fields got an answer. Never touches the source block, a fact the person wrote or edited, or an answer the model gave."""
    mine = next((b for b in blocks if b.get("type") == "my_focus"), None)
    if mine is None or mine.get("edited_by_user"):
        return 0
    facts = mine.setdefault("facts", [])
    done = 0
    for field in focus or []:
        key = _n(field)
        if not key:
            continue
        names = {key} | {_n(a) for a in ALIASES.get(key, ())}      # _n also turns a key's "_" into a space
        have = [f for f in facts if _n(f.get("label")) == key]
        if any(_has_answer(f) for f in have):
            continue
        src = next((f for b in sorted(blocks, key=lambda b: b.get("order", 0)) for f in b.get("facts") or []
                    if _answers(b, f, names)), None)
        if src is None:
            continue
        new = {"id": have[0]["id"] if have else "f-focus-" + key.replace(" ", "-"), "label": field, "text": src["text"],
               "source_ids": list(src.get("source_ids") or []), "locator": copy.deepcopy(src.get("locator") or {}),
               "checked_at": checked_at, "status": src["status"], "origin": "model"}
        for k in ("as_of", "from_web", "keywords"):
            if src.get(k):
                new[k] = copy.deepcopy(src[k])
        if have:
            facts[facts.index(have[0])] = new
            for extra in have[1:]:
                facts.remove(extra)
        else:
            facts.append(new)
        done += 1
    return done
