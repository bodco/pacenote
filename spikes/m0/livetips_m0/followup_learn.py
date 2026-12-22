"""The follow-up's learning on Windows (W15, parity C5; rules/learning.yaml). The Mac does this in
FollowUpModel (AfterCall.swift: lessons, logHandEdits, the followup_instruction record); on Windows the core does it
for `livetips_m0.followup --learn`, with the same edits.jsonl in the line's support folder (LT_SUPPORT_DIR).
"""
from pathlib import Path

from . import callinfo, learning
from .window_actions import edit_log_add

KINDS = {"followup_instruction", "followup_edit"}


def lessons(log: Path = None) -> tuple:
    """(the prompt block, how many standing corrections) of the PM's recurring follow-up corrections."""
    items = learning.standing(learning.load(log or learning.default_log()), KINDS)
    return learning.prompt(items), len(items)


def _lines(d: dict) -> list:
    text = "{}\n{}".format((d or {}).get("subject", ""), (d or {}).get("body", ""))
    return [x.strip() for x in text.split("\n") if x.strip()]


def hand_edits(written: dict, now: dict) -> tuple:
    """(removed, added): the lines the PM changed by hand since the AI wrote the draft (logHandEdits)."""
    a, b = _lines(written), _lines(now)
    removed = [x[:300] for x in a if x not in set(b)][:20]
    added = [x[:300] for x in b if x not in set(a)][:20]
    return removed, added


def _who(md: Path) -> tuple:
    try:
        h = callinfo.header(md)
        return h.get("title") or md.stem, h.get("project") or ""
    except OSError:
        return md.stem, ""


def log_edits(md: Path, written: dict, now: dict, log: Path = None) -> bool:
    """One followup_edit record when the text changed; False when nothing did."""
    removed, added = hand_edits(written, now)
    if not removed and not added:
        return False
    title, project = _who(md)
    edit_log_add("followup_edit", title, project, str(md), {"removed": removed, "added": added}, log=log)
    return True


def log_instruction(md: Path, text: str, log: Path = None) -> None:
    title, project = _who(md)
    edit_log_add("followup_instruction", title, project, str(md), {"text": text}, log=log)
