"""Notes added on the phone after a call (PB-323), taken into the call's notes on this computer: the Mac's
CallPhoneNotes.swift and CallSyncService.takePhoneNotes.

The contract is the Mac's: GET /v1/calls/{id}/phone-notes?device=D gives {"notes": [{"id", "text", "created_at"}]}, not the
ones another computer has claimed; POST .../claim {ids, device} gives {"claimed": [ids]} (the first computer wins, a claim
lapses after 24 h); POST .../confirm {ids, device}. The order is claim, append (on the disk), ledger, confirm: each step
may repeat, the marker in the notes and the ledger stop a second copy. The notes file is never
made from a phone note (the notes writer skips a call that has one): the note waits on the server until it is there.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from . import call_layout, call_lists

MAX_TEXT = 8000
MAX_PER_READ = 50
ID_RX = re.compile(r"[a-z0-9_-]{1,64}")
TEXTS = {"en": ("From your phone, {time}", "From your phone"),      # app/Resources/i18n: call.fromPhone, fromPhoneNoTime
         "uk": ("З вашого телефона, {time}", "З вашого телефона")}


def parse(o) -> Optional[List[dict]]:
    """The notes of the answer; None when it is not one. A row without a usable id or text is left out."""
    rows = o.get("notes") if isinstance(o, dict) else None
    if not isinstance(rows, list):
        return None
    seen, out = set(), []
    for r in rows:
        nid = r.get("id").lower() if isinstance(r, dict) and isinstance(r.get("id"), str) else ""
        text = r["text"].strip() if nid and isinstance(r.get("text"), str) else ""
        if not ID_RX.fullmatch(nid) or nid in seen or not text:
            continue
        seen.add(nid)
        out.append({"id": nid, "text": text[:MAX_TEXT], "at": r.get("created_at") if isinstance(r.get("created_at"), str) else ""})
        if len(out) >= MAX_PER_READ:
            break
    return out


def marker(nid: str) -> str:
    return "<!-- pn-phone-note:" + nid + " -->"


def stamp(at: str) -> str:
    """The note's time in this computer's zone, "" when the server's time cannot be read."""
    try:
        d = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).astimezone().strftime("%Y-%m-%d %H:%M")


def block(n: dict, lang: str = "en") -> str:
    """A `## From your phone, <time>` section. A line that starts like a heading, a "Coverage:" line or a comment is made
    plain, so the note cannot open a section of its own or close the marker."""
    with_time, plain = TEXTS["uk" if lang == "uk" else "en"]
    t = stamp(n.get("at") or "")
    body = []
    for ln in n["text"].replace("<!--", "< !--").replace("-->", "-- >").replace("\r\n", "\n").split("\n"):
        lead = ln.lstrip(" \t")
        body.append("\\" + lead if lead.startswith(("#", "Coverage: ")) else ln)
    return "## " + (with_time.replace("{time}", t) if t else plain) + "\n" + marker(n["id"]) + "\n" + "\n".join(body) + "\n"


def appended(text: str, notes: List[dict], lang: str = "en") -> str:
    """The notes with the blocks at the end; what was there stays byte for byte, in the file's own line ends."""
    if not notes:
        return text
    add = ("" if text.endswith("\n") else "\n") + "".join("\n" + block(n, lang) for n in notes)
    return text + (add.replace("\n", "\r\n") if "\r\n" in text else add)


def read_text(p) -> Optional[str]:
    try:
        return Path(p).read_bytes().decode("utf-8", errors="surrogateescape")
    except OSError:
        return None


def write_text(p, text: str) -> None:
    p = Path(p)
    tmp = p.with_name(p.name + ".{}.phone.tmp".format(os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(text.encode("utf-8", errors="surrogateescape"))
            f.flush()
            os.fsync(f.fileno())                # on the disk before the server hears that it was taken
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()


# MARK: the ledger, <stem>.phone-notes.json: what was taken, to put it back after the notes are written again

def _stem(t) -> str:
    t = str(t)
    return t[:-3] if t.endswith(".md") else t


def read_ledger(t) -> List[dict]:
    try:
        o = json.loads(Path(call_layout.sidecar(_stem(t), ".phone-notes.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = o.get("taken") if isinstance(o, dict) else None
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("text"), str)] \
        if isinstance(rows, list) else []


def add_ledger(t, notes: List[dict]) -> None:
    rows = read_ledger(t)
    have = {r["id"] for r in rows}
    rows += [{"id": n["id"], "text": n["text"], "at": n["at"]} for n in notes if n["id"] not in have]
    write_text(call_layout.sidecar_mk(_stem(t), ".phone-notes.json"), json.dumps({"taken": rows}, ensure_ascii=False, sort_keys=True))


class Kept:
    """The phone notes of a call while its notes are written again. `put_back` returns those that were in the file when
    the rewrite started and those taken while it ran; one the person deleted by hand before stays deleted."""

    def __init__(self, transcript):
        self.t = Path(transcript)
        text = read_text(call_lists.notes_path(self.t)) or ""
        self.gone: Set[str] = {r["id"] for r in read_ledger(self.t) if marker(r["id"]) not in text}

    def put_back(self, lang: str = "en") -> int:
        p = call_lists.notes_path(self.t)
        text = read_text(p)
        if text is None:
            return 0
        missing = [r for r in read_ledger(self.t) if r["id"] not in self.gone and marker(r["id"]) not in text]
        if missing:
            write_text(p, appended(text, missing, lang))
        return len(missing)


# MARK: one call

def claimed(o) -> Optional[Set[str]]:
    """The ids this computer may take, of {"claimed": [ids]}; None when the answer is not that."""
    ids = o.get("claimed") if isinstance(o, dict) else None
    return {x.lower() for x in ids} if isinstance(ids, list) and all(isinstance(x, str) for x in ids) else None


def take(api, transcript, call_id: str, query: str, device: str, lang: str = "en", in_work: Iterable[str] = ()) -> tuple:
    """("done", how many were added), ("wait", 0): the call's notes are not written yet or the answer is not known here,
    read it again next time without holding the cursor, or ("retry", 0): a step did not get through, the cursor stays."""
    from . import call_sync as S
    base = "/v1/calls/{}/phone-notes".format(call_id)

    def post(step: str, ids: List[str]) -> tuple:
        return api.call("POST", "{}/{}{}".format(base, step, query), S.json_bytes({"ids": ids, "device": device}))

    code, d = api.call("GET", "{}{}{}device={}".format(base, query, "&" if query else "?", urllib.parse.quote(device, safe="")))
    if code in (403, 404, 410) or code == 503 and b"pwa_write_not_enabled" in (d or b""):
        return "done", 0
    if code != 200:
        return "retry", 0
    notes = parse(S._json_obj(d))
    if notes is None:                           # a server with another shape of the notes: ticks and edits go on without them
        return "wait", 0
    if not notes:
        return "done", 0
    p = Path(call_lists.notes_path(Path(transcript)))
    text = read_text(p)
    busy = os.path.normcase(str(transcript)) in {os.path.normcase(str(x)) for x in in_work}
    had = {r["id"] for r in read_ledger(transcript)}
    known = [n["id"] for n in notes if n["id"] in had or text is not None and marker(n["id"]) in text]
    new = [n for n in notes if n["id"] not in known]
    if new and (text is None or busy or not os.access(p, os.W_OK)):     # no notes yet, or a read-only copy: claim nothing
        return "wait", 0
    mine: List[dict] = []
    if new:
        code, d = post("claim", [n["id"] for n in new])
        got = claimed(S._json_obj(d)) if code == 200 else None
        if got is None:
            return "retry", 0
        mine = [n for n in new if n["id"] in got]                       # the rest is another computer's
    if mine:
        try:
            now = read_text(p)                  # read again: the markers decide, a second write of one note adds nothing
            if now is None:
                return "retry", 0
            fresh = [n for n in mine if marker(n["id"]) not in now]
            if fresh:
                write_text(p, appended(now, fresh, lang))
            add_ledger(transcript, mine)
        except OSError:
            return "retry", 0
    ids = known + [n["id"] for n in mine]
    if ids:
        code, _ = post("confirm", ids)
        if not (200 <= code < 300 or code == 404):
            return "retry", 0
    return "done", len(mine)
