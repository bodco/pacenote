"""The tips window's learning and register actions, for a shell that has no Swift (the Windows client, W15).

The Mac app does the same in Prompter.swift (`handleAction`, `cardedit`) and EditLog.swift; the files and their lines
are the same, so the engine, the skill, the Notion wrap-up and learning.py read them unchanged:

- inbox setting lines {"t", "kind": "setting", "key", "value"} for the tips engine (tip_feedback, onme_state, ...),
- <stem>.edits.jsonl next to the transcript (a card or an On me line corrected in the window),
- <support>/edits.jsonl, one record per correction for learning (EditLog, v 2),
- <stem>.cards.json (a prepared card changed or removed), <stem>.actions.jsonl (hide and pin, hashed card ids),
- the commitments register of the project (Mark done on a "Done?" card).

  python -m livetips_m0.window_actions   (stdin: {"msg": {...}, "call": {"file", "inbox", "title", "project",
                                           "call_type"}, "context": {"app_version", "route"}})
Prints {"ok": true, "did": [...]} or {"ok": false, "error": ...}. Nothing leaves the computer.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import call_layout, commitments

RATINGS = ("used", "partly", "not_useful")
REASONS = ("wrong_fact", "late", "too_long", "off_topic", "not_for_client")


def support_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def hms() -> str:
    return _dt.datetime.now().strftime("%H:%M:%S")


def iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def series_key(title: str) -> str:
    """'PM Stand-Up' -> 'pmstandup' (EditLog.seriesKey)."""
    return re.sub(r"[\W_]", "", (title or "").lower())


def surface(kind: str) -> str:
    """Where a correction was made (EditLog.surface, rules/learning.yaml > record)."""
    if kind.startswith("card_") or kind in ("tip_rating", "rename") or kind.startswith("speaker_"):
        return "live"
    if kind in ("brief_edit", "talk_edit", "rehearsal_apply"):
        return "prep"
    if kind.startswith("followup") or kind in ("call_page_edit", "deal_edit", "summary_edit"):
        return "after"
    if kind.startswith("speakers_") or kind.startswith("voice_"):
        return "speakers"
    return "other"


def stored_id(card_id: str) -> str:
    """A card id as the actions file keeps it (TipActionID.stored): 'h:' + 8 bytes of SHA-256, never the text."""
    return "h:" + hashlib.sha256(card_id.encode("utf-8")).digest()[:8].hex()


def json_line(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def append(path, line: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def edit_log_add(kind: str, title: str, project: str, file: str = "", fields: dict | None = None,
                 call_type: str = "", context: dict | None = None, log: Path | None = None) -> dict:
    """One record of <support>/edits.jsonl, as EditLog.add writes it."""
    r = dict(fields or {})
    r.update({"v": 2, "at": iso_now(), "kind": kind, "title": title, "series": series_key(title), "project": project})
    r.setdefault("surface", surface(kind))
    if call_type and "meeting_type" not in r:
        r["meeting_type"] = call_type
    for k, v in (context or {}).items():
        r.setdefault(k, v)
    if file:
        r["file"] = os.path.basename(file)
    append(log or (support_dir() / "edits.jsonl"), json_line(r))
    return r


class Call:
    def __init__(self, c: dict, context: dict | None = None):
        self.file = str(c.get("file") or "")
        self.inbox = str(c.get("inbox") or "")
        self.title = str(c.get("title") or "Call")
        self.project = str(c.get("project") or "")
        self.call_type = str(c.get("call_type") or "")
        self.context = context or {}
        self.did: list = []

    @property
    def stem(self) -> str:
        return self.file[:-3] if self.file.endswith(".md") else self.file

    def setting(self, key: str, value) -> None:
        if not self.inbox:
            raise ValueError("No call is running")
        append(self.inbox, json_line({"t": hms(), "kind": "setting", "key": key, "value": value}))
        self.did.append("setting:" + key)

    def inbox_line(self, d: dict) -> None:
        if not self.inbox:
            raise ValueError("No call is running")
        append(self.inbox, json_line(dict(d, t=hms())))
        self.did.append("inbox:" + str(d.get("kind", "")))

    def log(self, kind: str, fields: dict) -> None:
        edit_log_add(kind, self.title, self.project, self.stem, fields, self.call_type, self.context)
        self.did.append("edits:" + kind)

    def cardedit(self, d: dict) -> None:
        """Prompter.swift `cardedit`: kept next to the transcript, logged, the prepared card changed, the engine told."""
        if not self.file:
            return
        rec = dict(d, at=hms())
        append(call_layout.sidecar(self.stem, ".edits.jsonl"), json_line(rec))
        self.log("card_" + str(d.get("action") or "edit"), d)
        card = d.get("card")
        if isinstance(card, str) and card:
            update_prepared_card(self.stem, card, d)
        if self.inbox:
            after = json.dumps(d.get("after"), ensure_ascii=False, sort_keys=True, separators=(",", ":")) \
                if isinstance(d.get("after"), dict) else ""
            self.setting("card_edit", f"{d.get('action', 'edit')} {d.get('kind', '')} {after}")


def update_prepared_card(stem: str, card_id: str, d: dict) -> bool:
    p = call_layout.sidecar(stem, ".cards.json")
    try:
        cards = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(cards, list):
        return False
    i = next((n for n, c in enumerate(cards) if isinstance(c, dict) and c.get("id") == card_id), None)
    if i is None:
        return False
    if d.get("action") == "remove":
        cards.pop(i)
    elif isinstance(d.get("after"), dict):
        a = d["after"]
        if isinstance(a.get("gist"), str) and a["gist"]:
            cards[i]["gist"] = a["gist"]
        if isinstance(a.get("phrase"), str):
            cards[i]["phrase"] = a["phrase"]
        if isinstance(a.get("items"), list):
            cards[i]["items"] = [str(x) for x in a["items"]]
    Path(p).write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def _s(d: dict, k: str) -> str:
    v = d.get(k)
    return v if isinstance(v, str) else ""


# The page's actions this module answers; the shell sends only these here.
ACTIONS = ("said", "rate", "edit", "onme-toggle", "onme-fix", "agenda-undo", "agenda", "commitment-done", "onme-mine",
           "name-speaker", "clear-speakers", "hide", "pin", "correct-context")


def handle(msg: dict, call: Call) -> list:
    a = _s(msg, "action")
    if a == "menu" and _s(msg, "item") == "clear-speakers":
        a = "clear-speakers"
    if a == "said":
        call.setting("tip_feedback", "used|" + _s(msg, "key"))
    elif a == "rate":
        v, key = _s(msg, "verdict"), _s(msg, "key")
        if v not in RATINGS or not key:
            return call.did
        reasons = [r for r in (msg.get("reasons") or []) if r in REASONS]
        comment = _s(msg, "comment").replace("|", "/").strip()
        val = v + "|" + key
        if reasons:
            val += "|r=" + ",".join(reasons)
        if comment:
            val += "|c=" + comment[:300]
        call.setting("tip_feedback", val)
        call.log("tip_rating", {"surface": "live", "verdict": v, "reasons": reasons, "comment": comment[:300],
                                "tip_kind": _s(msg, "kind"), "card": _s(msg, "card"),
                                "before": {"text": (_s(msg, "say") or _s(msg, "gist"))[:300]}, "key": key})
    elif a == "edit":
        c = dict(msg)
        c["action"] = "edit"
        c["key"] = msg.get("id") or ""
        call.cardedit(c)
    elif a == "onme-toggle":
        done = msg.get("done") is True
        cid, text = _s(msg, "id"), _s(msg, "text")
        call.cardedit({"action": "onme_done" if done else "onme_open", "kind": "onme", "key": cid, "after": {"text": text}})
        if cid.startswith("m:") and text:
            call.setting("onme_state", text + "|" + ("done" if done else "open"))
    elif a == "onme-fix":
        text, new = _s(msg, "text"), _s(msg, "newText").strip()
        if not text:
            return call.did
        call.cardedit({"action": "onme_remove" if not new else "onme_edit", "kind": "onme", "key": msg.get("id") or "",
                       "before": {"text": text}, "after": {"text": new}})
        call.setting("onme_fix", text + "|" + new)
    elif a == "agenda-undo":
        call.setting("agenda_undo", "1")
    elif a == "agenda":
        call.cardedit({"action": "agenda", "kind": "agenda", "key": msg.get("id") or "",
                       "after": {"text": _s(msg, "title"), "state": _s(msg, "state")}})
        if _s(msg, "id") and _s(msg, "state"):
            call.setting("agenda_state", _s(msg, "id") + "|" + _s(msg, "state"))
    elif a == "commitment-done":
        cid = _s(msg, "id")
        if not cid.startswith("c-"):
            return call.did
        if call.file:
            commitments.mark(call_layout.live_folder(call.file), cid, "done", "detected", call.file)
            call.did.append("register:done")
        call.setting("commitment_closed", cid)
    elif a == "onme-mine":
        text = _s(msg, "text").replace("|", " ")
        if not text.strip():
            return call.did
        src = "@typed" if msg.get("typed") is True else _s(msg, "fromText").replace("|", " ")
        call.setting("onme_mine", text + "|" + _s(msg, "fromId") + "|" + src)
    elif a == "name-speaker":
        sid, name, side = _s(msg, "speakerId"), _s(msg, "name"), _s(msg, "side")
        if not re.fullmatch(r"S[0-9]+", sid) or not name:
            return call.did
        call.setting("speaker_name", sid + "|" + name)
        if side:
            call.setting("speaker_side", sid + "|" + side)
    elif a == "clear-speakers":
        call.setting("speakers_clear", True)
    elif a in ("hide", "pin"):
        cid = _s(msg, "id")
        if not call.file or not cid:
            return call.did
        row = {"t": hms(), "action": a, "id": stored_id(cid)}
        if a == "pin":
            row["on"] = msg.get("pinned") if isinstance(msg.get("pinned"), bool) else True
        append(call_layout.sidecar(call.stem, ".actions.jsonl"), json_line(row))
        call.did.append("actions:" + a)
    elif a == "correct-context":
        text = _s(msg, "text").strip()
        if not text:
            return call.did
        # The correction reaches the engine at once. A new live preparation is a second step the Windows client does
        # not run yet, so the agenda is restored as on the Mac when that step cannot start.
        call.inbox_line({"kind": "context_correction", "text": text})
        call.inbox_line({"kind": "context_restore_agenda"})
    return call.did


def main(argv=None) -> int:
    try:
        req = json.loads(sys.stdin.read() or "{}")
        msg = req.get("msg") if isinstance(req.get("msg"), dict) else {}
        call = Call(req.get("call") if isinstance(req.get("call"), dict) else {},
                    req.get("context") if isinstance(req.get("context"), dict) else {})
        did = handle(msg, call)
        print(json.dumps({"ok": True, "did": did}))
        return 0
    except Exception as e:  # one JSON answer, always
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
