"""The Day screen's rules for a client without Swift (the Windows client, PB-449, parity E9).

The same rules as the Mac's app/Sources/LiveTipsCore/DayPlan.swift (DayPlan, ProjectColours, DayContext), DayDue.swift
and ProjectKey.swift, checked by the same vectors (tests/test_day_plan.py and CoreChecks DayPlanChecks.swift). Pure,
apart from `colours_op`, which keeps the colours of projects in `<support>/project-colours.json`: the Mac's file, its
keys ("project:<slug>", "workspace:<name>", "name:<folded name>") and its shape ({"slots", "chosen", "version"}).

A day is midnight to midnight in the user's zone: `tz` is a tzinfo, or None for the computer's own zone. Times are
aware datetimes; every comparison is made on the instant, so a day of 23 or 25 hours is counted right.

  python -m livetips_m0.day_plan colours   (stdin: {"op": "get"} or {"op": "set", "key": "project:<slug>", "slot": n|null})
    -> {"ok": true, "colours": {key: slot}, "chosen": [key, ...], "offered": [0, 1, 2, 3, 5, 7]}
  python -m livetips_m0.day_plan day       (stdin: {"op": "day" | "join", "now", "day"?, "events", "recordings", "id"?})
    -> the Day screen of one day (PB-403, `day_op`); join keeps the PM's choice in `<support>/day-choices.json`
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------- one call on the time line


@dataclass(frozen=True)
class Slot:
    """One call. `id` is one occurrence (the calendar event id holds the start), so a moved meeting is a new slot."""
    id: str
    start: datetime
    end: datetime

    def __post_init__(self):
        object.__setattr__(self, "start", _utc(self.start))
        object.__setattr__(self, "end", _utc(self.end))

    def overlaps(self, o: "Slot") -> bool:
        """Back to back is not an overlap."""
        return self.id != o.id and self.start < o.end and o.start < self.end


def _utc(d: datetime) -> datetime:
    """Every instant is kept in UTC: Python compares and subtracts two times of one zone by the wall clock."""
    return d.astimezone(timezone.utc)


def _local(d: datetime, tz) -> datetime:
    return d.astimezone(tz) if tz is not None else d.astimezone()


def _midnight(day: date, tz) -> datetime:
    if tz is not None:
        return _utc(datetime.combine(day, time(), tzinfo=tz))
    return _utc(datetime.combine(day, time()).astimezone())      # a naive time is read in the computer's zone


def _key(d: datetime) -> float:
    return d.timestamp()


# ---------------------------------------------------------------- days


def bounds(day: datetime, tz=None) -> tuple[datetime, datetime]:
    """Midnight to midnight in the user's calendar (23 or 25 hours on the days the clock changes)."""
    d = _local(day, tz).date()
    return _midnight(d, tz), _midnight(d + timedelta(days=1), tz)


def on(day: datetime, calls: list[Slot], tz=None) -> list[Slot]:
    """The calls of a day by start. A call over midnight belongs to the day it starts on."""
    lo, hi = bounds(day, tz)
    return sorted((c for c in calls if lo <= c.start < hi), key=lambda c: (_key(c.start), _key(c.end), c.id))


def strip(day: datetime, calls: list[Slot] | None = None, tz=None) -> list[datetime]:
    """The days of the strip: Monday to Friday of the week of `day`; Saturday and Sunday join when `day` is one of
    them or a call is on them."""
    today = _local(day, tz).date()
    back = today.weekday()                                  # Monday = 0, whatever the locale starts with
    out = []
    for i in range(7):
        d = _midnight(today + timedelta(days=i - back), tz)
        if i < 5 or i == back or on(d, calls or [], tz):
            out.append(d)
    return out


def hours(day: datetime, calls: list[Slot], tz=None) -> tuple[int, int]:
    """The hours the time line shows: 9 to 17, longer when a call starts earlier or ends later."""
    lo, hi = 9, 17
    _, end_of_day = bounds(day, tz)
    for c in on(day, calls, tz):
        lo = min(lo, _local(c.start, tz).hour)
        if c.end >= end_of_day:
            hi = 24
            continue
        e = _local(c.end, tz)
        hi = max(hi, e.hour + 1 if e.minute > 0 else e.hour)
    return lo, hi


def due_of(due: datetime | None, done: bool, now: datetime, tz=None) -> str:
    """DayDue: overdue, today, week (up to Sunday of this week), later, none (no date), done. A finished task is
    never overdue: it has its own group."""
    if done:
        return "done"
    if due is None:
        return "none"
    today, day = _local(now, tz).date(), _local(due, tz).date()
    if day < today:
        return "overdue"
    if day == today:
        return "today"
    nxt = today + timedelta(days=7 - today.weekday())
    return "week" if day < nxt else "later"


# ---------------------------------------------------------------- side by side


def lanes(calls: list[Slot]) -> dict[str, tuple[int, int]]:
    """Where a call stands when several overlap: (its column, the columns of its group). Calls that touch each other,
    also through a third one, share one set of columns, so blocks never cover each other. Of two calls that start
    together the longer one comes first."""
    out: dict[str, tuple[int, int]] = {}
    group: list[tuple[str, int]] = []
    ends: list[datetime] = []
    until = None

    def close():
        for gid, col in group:
            out[gid] = (col, len(ends))
        group.clear()
        ends.clear()

    for c in sorted(calls, key=lambda c: (_key(c.start), -_key(c.end), c.id)):
        if until is None or c.start >= until:
            close()
        free = next((i for i, e in enumerate(ends) if e <= c.start), None)
        if free is not None:
            ends[free] = c.end
            group.append((c.id, free))
        else:
            ends.append(c.end)
            group.append((c.id, len(ends) - 1))
        until = c.end if until is None else max(until, c.end)
    close()
    return out


# ---------------------------------------------------------------- which one are you joining

_APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)   # Foundation's JSONEncoder writes a Date as seconds since it


@dataclass
class Choices:
    """The calls the PM chose where several overlap: event id to the start of that call (the Mac's day-choices.json)."""
    joined: dict[str, datetime] = field(default_factory=dict)

    def join(self, c: Slot, among: list[Slot]) -> None:
        """Joining a call takes back the choice of any call at the same time (Swap)."""
        for o in among:
            if o.overlaps(c):
                self.joined.pop(o.id, None)
        self.joined[c.id] = _utc(c.start)

    def prune(self, now: datetime, days: int = 30) -> None:
        """Choices older than `days` go, so the file stays small."""
        edge = _utc(now) - timedelta(days=days)
        self.joined = {k: v for k, v in self.joined.items() if v >= edge}

    def to_json(self) -> dict:
        return {"joined": {k: (v - _APPLE_EPOCH).total_seconds() for k, v in sorted(self.joined.items())}}

    @classmethod
    def from_json(cls, raw) -> "Choices":
        j = raw.get("joined") if isinstance(raw, dict) else None
        out = {}
        for k, v in (j if isinstance(j, dict) else {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[str(k)] = _APPLE_EPOCH + timedelta(seconds=v)
        return cls(out)

    def __eq__(self, o) -> bool:
        return isinstance(o, Choices) and {k: _key(v) for k, v in self.joined.items()} == {k: _key(v) for k, v in o.joined.items()}


def standing(c: Slot, among: list[Slot], choices: Choices) -> tuple:
    """How a call stands against the others at the same time: ("alone",), ("ask", [ids]) (the screen asks),
    ("joined", [ids]) (the others stay as a row to swap to) or ("left", id) (the PM joins another call). A call left
    for another one does not compete any more: with A chosen over B, a call C that overlaps only B is alone."""
    rivals = sorted((o for o in among if o.overlaps(c)), key=lambda o: (_key(o.start), o.id))
    if not rivals:
        return ("alone",)
    if c.id in choices.joined:
        return ("joined", [r.id for r in rivals])
    j = next((r for r in rivals if r.id in choices.joined), None)
    if j is not None:
        return ("left", j.id)
    open_ = [r for r in rivals if not any(o.overlaps(r) and o.id in choices.joined for o in among)]
    return ("ask", [r.id for r in open_]) if open_ else ("alone",)


# ---------------------------------------------------------------- what was recorded


@dataclass(frozen=True)
class Recording:
    """A recorded call as the day needs it: `title` is the slug both sides use."""
    file: str
    title: str
    start: datetime

    def __post_init__(self):
        object.__setattr__(self, "start", _utc(self.start))


def recordings(recs: list[Recording], calls: list[tuple[Slot, str]]) -> dict[str, str]:
    """Which recording belongs to which call of the day: the same title started from half an hour before the call to its
    end; or, for a renamed call, a start from 10 minutes before to the end when only one call was on at that moment.
    With two calls at that time and another title Pacenote does not guess. One recording per call (the nearest start),
    one call per recording."""
    out: dict[str, str] = {}
    used: set[str] = set()

    def take(pairs):
        for cid, f, _gap in sorted(pairs, key=lambda p: (p[2], p[0], p[1])):
            if cid not in out and f not in used:
                out[cid] = f
                used.add(f)

    def gap(r: Recording, sl: Slot) -> float:
        return abs((r.start - sl.start).total_seconds())

    take([(sl.id, r.file, gap(r, sl)) for r in recs for sl, title in calls
          if r.title and title == r.title and sl.start - timedelta(minutes=30) <= r.start < sl.end])
    pairs = []
    for r in recs:
        if r.file in used:
            continue
        live = [sl for sl, _ in calls if sl.start - timedelta(minutes=10) <= r.start < sl.end]
        if len(live) == 1:
            pairs.append((live[0].id, r.file, gap(r, live[0])))
    take(pairs)
    return out


def opening(calls: list[Slot], choices: Choices, now: datetime) -> str | None:
    """The call the screen opens on: the next one, counted as next until 5 minutes after its start (the same rule as
    Up next), else one still going; None when the day is over. A call left for another one is never opened by itself."""
    now = _utc(now)
    open_ = sorted((c for c in calls if standing(c, calls, choices)[0] != "left" and c.end > now),
                   key=lambda c: (_key(c.start), c.id))
    nxt = next((c for c in open_ if c.start > now - timedelta(minutes=5)), None)
    pick = nxt or (open_[-1] if open_ else None)
    return pick.id if pick else None


# ---------------------------------------------------------------- one key per project (ProjectKey.swift)


def fold(s: str) -> str:
    """ProjectKey.fold: case, spaces, dashes and underscores do not tell two projects apart."""
    return re.sub(r"[\s_\-]+", "", (s or "").lower())


def project_key(raw: str, projects: list[tuple[str, str]], workspaces: list[str]) -> str:
    """ProjectKey.key: projects are (slug, name), workspaces names. A workspace key is "workspace:<name>"; an unknown
    name is "other:<folded>"; "" is no project."""
    if any(slug == raw for slug, _ in projects):
        return raw
    f = fold(raw)
    for slug, name in projects:
        if fold(slug) == f or fold(name) == f:
            return slug
    for w in workspaces:
        if fold(w) == f:
            return "workspace:" + w
    return "other:" + f if f else ""


# ---------------------------------------------------------------- the colour of a project


def _slots(m) -> dict[str, int]:
    if not isinstance(m, dict):
        return {}
    return {str(k): v for k, v in m.items()
            if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < ProjectColours.COUNT}


class ProjectColours:
    """Every project gets a colour once and keeps it: a project added later never recolours the others. When the PM
    gives a project the automatic colour of another one, that other one moves to a free colour, if there is one. The
    PM's choice (PB-373) is kept apart from the automatic ones and nothing but the PM changes it. Slots 4 and 6 (the
    second blue and the second green) are never given automatically and never offered."""
    COUNT = 8
    # blue, green, terracotta, plum, mustard, brown: the same list as PNProjectPalette.automatic (themes.daybook.js)
    AUTOMATIC = [0, 1, 2, 3, 5, 7]
    CURRENT_VERSION = 2

    def __init__(self, slots=None, chosen=None, version: int = CURRENT_VERSION):
        self.slots = _slots(slots or {})
        self.chosen = _slots(chosen or {})
        self.version = version

    def copy(self) -> "ProjectColours":
        return ProjectColours(dict(self.slots), dict(self.chosen), self.version)

    def __eq__(self, o) -> bool:
        return isinstance(o, ProjectColours) and (self.slots, self.chosen, self.version) == (o.slots, o.chosen, o.version)

    def slot(self, project: str | None) -> int | None:
        """The project's slot (the PM's choice first); None for a call without a project (drawn in grey)."""
        if project is None:
            return None
        return self.chosen.get(project, self.slots.get(project))

    def is_chosen(self, project: str | None) -> bool:
        return project is not None and project in self.chosen

    def _least_used(self) -> int:
        used: dict[int, int] = {}
        for k in set(self.slots) | set(self.chosen):
            s = self.slot(k)
            if s is not None:
                used[s] = used.get(s, 0) + 1
        return min(self.AUTOMATIC, key=lambda s: (used.get(s, 0), s))

    def assign(self, projects: list[str]) -> bool:
        """Gives every new project the least used automatic colour, the first of the order when equal."""
        changed = False
        for p in projects:
            if p and p not in self.slots and p not in self.chosen:
                self.slots[p] = self._least_used()
                changed = True
        return changed

    def set(self, project: str, slot: int | None) -> None:
        """The PM's own choice; None = Automatic (the choice goes, the project takes a colour again). A colour that is
        not offered is ignored."""
        if not project:
            return
        if slot is None:
            self.chosen.pop(project, None)
            self.slots.pop(project, None)
            self.assign([project])
            return
        if isinstance(slot, bool) or slot not in self.AUTOMATIC:
            return
        self.chosen[project] = slot
        for k in sorted(self.slots):
            if k != project and k not in self.chosen and self.slots[k] == slot:
                used = {self.slot(x) for x in set(self.slots) | set(self.chosen)}
                free = next((a for a in self.AUTOMATIC if a not in used), None)
                if free is None:
                    break
                self.slots[k] = free

    @staticmethod
    def key_of_project_key(k: str) -> str | None:
        """The colour key of a ProjectKey key (a slug, "workspace:<name>" or "other:<folded name>"; "" = no project)."""
        if not k:
            return None
        if k.startswith("workspace:"):
            return k
        if k.startswith("other:"):
            return "name:" + k[len("other:"):]
        return "project:" + k

    @staticmethod
    def key(raw: str, projects: list[tuple[str, str]], workspaces: list[str]) -> str | None:
        """One key per project: "project:<slug>" for a project of the registry (found by its name or its slug),
        "workspace:<name>", else "name:<folded name>"; None for no project. What is written exactly wins."""
        if any(slug == raw for slug, _ in projects):
            return ProjectColours.key_of_project_key(raw)
        p = next((slug for slug, name in projects if name == raw), None)
        if p is not None:
            return ProjectColours.key_of_project_key(p)
        if raw in workspaces:
            return "workspace:" + raw
        return ProjectColours.key_of_project_key(project_key(raw, projects, workspaces))

    @staticmethod
    def canonical(key: str, projects: list[tuple[str, str]], workspaces: list[str]) -> str:
        """An old key as it is written now: "name:<name or slug>" of a known project becomes "project:<slug>"."""
        if not key.startswith("name:"):
            return key
        return ProjectColours.key(key[len("name:"):], projects, workspaces) or key

    def fold(self, canon) -> bool:
        """Folds an old file once: keys that mean one project become one, a project on slot 4 or 6 takes a free automatic
        colour. The PM's choices keep their colours. Sorted, so it gives the same answer every time; again on the
        folded file it changes nothing. True when something changed."""
        before = self.copy()

        def merge(m: dict[str, int]) -> dict[str, int]:
            out: dict[str, int] = {}
            for k in sorted(m):
                c = canon(k)
                if c not in out or k == c:
                    out[c] = m[k]
            return out

        self.slots, self.chosen = merge(self.slots), merge(self.chosen)
        for k in list(self.slots):
            if k in self.chosen:
                del self.slots[k]
        freed = sorted(k for k, v in self.slots.items() if v not in self.AUTOMATIC)
        for k in freed:
            del self.slots[k]
        for k in freed:
            if k not in self.chosen:
                self.slots[k] = self._least_used()
        self.version = self.CURRENT_VERSION
        return self != before

    def to_json(self) -> dict:
        return {"chosen": dict(sorted(self.chosen.items())), "slots": dict(sorted(self.slots.items())), "version": self.version}

    @classmethod
    def from_json(cls, raw) -> "ProjectColours":
        raw = raw if isinstance(raw, dict) else {}
        v = raw.get("version")
        return cls(raw.get("slots"), raw.get("chosen"), v if isinstance(v, int) and not isinstance(v, bool) else 1)


# ---------------------------------------------------------------- the call's context (DayContext)

_PEOPLE = re.compile(r"^(учасники|participants|attendees)\s*:", re.IGNORECASE)


def _is_people(line: str) -> bool:
    return _PEOPLE.search(line.strip(" \t")) is not None


def context_shown(context: str) -> str:
    """The context without the line "Participants: ..." (the people have their own place on the screen)."""
    return "\n".join(x for x in context.split("\n") if not _is_people(x))


def context_stored(typed: str, old: str) -> str:
    """What was typed, with the line of people of the old context after it; a line of people typed by hand wins."""
    if any(_is_people(x) for x in typed.split("\n")):
        return typed
    line = next((x for x in old.split("\n") if _is_people(x)), None)
    return typed if line is None else typed + "\n" + line


# ---------------------------------------------------------------- the file (Windows)


def support_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def colours_path() -> Path:
    return support_dir() / "project-colours.json"


def _registry() -> tuple[list[tuple[str, str]], list[str]]:
    from livetips_m0 import projects as reg
    r = reg.Registry(support_dir())
    return [(str(p["slug"]), str(p["name"])) for p in r.projects if p.get("slug")], [str(w["name"]) for w in r.workspaces]


def _read(path: Path) -> ProjectColours:
    try:
        return ProjectColours.from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return ProjectColours()


def _write(path: Path, c: ProjectColours) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(c.to_json(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def colours_op(op: str, body: dict) -> dict:
    """get: the colours of the registry's projects (an old file folded, a new project given its colour); set: the PM's
    colour of one key (slot None = Automatic). The file is written only when it changed."""
    if op not in ("get", "set"):
        return {"ok": False, "error": f"unknown op {op}"}
    projects, workspaces = _registry()
    path = colours_path()
    c = _read(path)
    before = c.copy()
    c.fold(lambda k: ProjectColours.canonical(k, projects, workspaces))
    c.assign(["project:" + slug for slug, _ in projects])
    if op == "set":
        key = body.get("key") if isinstance(body, dict) else None
        slot = body.get("slot") if isinstance(body, dict) else None
        if isinstance(key, str) and key and (slot is None or (isinstance(slot, int) and not isinstance(slot, bool))):
            c.set(key, slot)
    if c != before:
        _write(path, c)
    shown = {k: c.slot(k) for k in sorted(set(c.slots) | set(c.chosen))}
    return {"ok": True, "colours": shown, "chosen": sorted(c.chosen), "offered": list(ProjectColours.AUTOMATIC)}


# ---------------------------------------------------------------- the Day screen of the Windows window (PB-403)


def choices_path() -> Path:
    return support_dir() / "day-choices.json"


def _when(v) -> datetime | None:
    """An ISO time; a time without a zone is read in the computer's zone."""
    if not isinstance(v, str) or not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo is not None else d.astimezone()


def _title_project(title: str, projects: list[tuple[str, str, str]]) -> str | None:
    """The colour key of a project named in the call's title (DayModel.project: a project named in the title). The
    series and the project last used with the calendar are the Mac's other sources; Windows has no such memory yet."""
    t = (title or "").lower()
    for slug, name, status in projects:
        if status != "archived" and ((name and name.lower() in t) or (slug and slug.lower() in t)):
            return "project:" + slug
    return None


def _items(raw, kind: str) -> list[tuple[Slot, str]]:
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"]:
            continue
        start = _when(e.get("start"))
        if start is None:
            continue
        end = _when(e.get("end"))
        if end is None and kind == "recording":
            m = e.get("minutes")
            end = start + timedelta(minutes=m if isinstance(m, int) and not isinstance(m, bool) and m > 0 else 15)
        if end is None or end <= start:
            continue
        out.append((Slot(e["id"], start, end), str(e.get("title") or "")))
    return out


def _read_choices() -> Choices:
    try:
        return Choices.from_json(json.loads(choices_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Choices()


def _write_choices(c: Choices) -> None:
    path = choices_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(c.to_json(), ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, path)


def day_op(op: str, body: dict) -> dict:
    """day: the whole Day screen of one day from the calendar's events and the recorded calls (the strip of the week,
    the hours, every call of the day with its lane, its project's colour and how it stands against the calls at the
    same time, the call the screen opens on). join: the PM joins one of the calls at the same time (also Swap); the
    choice is kept in the Mac's `<support>/day-choices.json`. Nothing is guessed: two open calls at one time ask."""
    if op not in ("day", "join", "calls"):
        return {"ok": False, "error": f"unknown op {op}"}
    body = body if isinstance(body, dict) else {}
    now = _when(body.get("now"))
    if now is None:
        return {"ok": False, "error": "now"}
    if op == "calls":
        return calls_view(body, now)
    events = _items(body.get("events"), "event")
    recs = _items(body.get("recordings"), "recording")
    # a recording joins its call (DayPlan.recordings): that call is over, and the recording is not a second block
    rec_of = recordings([Recording(s.id, t, s.start) for s, t in recs], events)
    recs = [(s, t) for s, t in recs if s.id not in set(rec_of.values())]
    choices = _read_choices()
    ahead = [s for s, _ in events if s.end > _utc(now) and s.id not in rec_of]   # what is over does not compete
    if op == "join":
        pick = next((s for s in ahead if s.id == body.get("id")), None)
        if pick is None:
            return {"ok": False, "error": "id"}
        choices.join(pick, ahead)
        choices.prune(now)
        _write_choices(choices)
    shown = _when(str(body.get("day")) + "T12:00:00") if isinstance(body.get("day"), str) else None
    shown = shown or now
    every = [s for s, _ in events] + [s for s, _ in recs]
    try:
        r = reg_projects()
        col = colours_op("get", {})["colours"]                  # a new project gets its colour, as DayModel.colour
    except Exception:  # noqa: BLE001 - no registry: every call is grey
        r, col = [], {}
    titles = {s.id: t for s, t in events + recs}
    kinds = {s.id: "recording" for s, _ in recs}

    def slot(sid: str):
        k = _title_project(titles.get(sid, ""), r)
        return k, (col.get(k) if k else None)

    def row(s: Slot, ln: dict) -> dict:
        k, sl = slot(s.id)
        rec = s.id in kinds or s.id in rec_of
        over = rec or s.end <= _utc(now)
        st = ("alone",) if over else standing(s, ahead, choices)
        out = {"id": s.id, "kind": kinds.get(s.id, "event"), "start": s.start.isoformat(), "end": s.end.isoformat(),
               "lane": list(ln.get(s.id, (0, 1))), "project": k, "slot": sl, "over": over, "standing": list(st)}
        if s.id in rec_of:
            out["record"] = rec_of[s.id]
        return out

    todays = on(shown, every)
    ln = lanes(todays)
    rows = [row(s, ln) for s in todays]
    days = strip(shown, every)
    fmt = lambda d: _local(d, None).date().isoformat()            # noqa: E731
    dots = {fmt(d): [slot(s.id)[1] for s in on(d, every)] for d in days}
    first = opening(ahead, choices, now)
    # the next call may be on another day than the one shown: its own row comes with it (its lane on its own day)
    pick = next((s for s in ahead if s.id == first), None)
    open_row = row(pick, lanes(on(pick.start, every))) if pick is not None else None
    return {"ok": True, "day": fmt(bounds(shown)[0]), "strip": [fmt(d) for d in days], "hours": list(hours(shown, every)),
            "rows": rows, "dots": dots, "opening": first, "opening_row": open_row}


def calls_view(body: dict, now: datetime) -> dict:
    """calls (PB-450, DayCalls.swift): the PM's recorded calls by day, the newest first, each in its project's colour,
    narrowed by a project and a search. A call's project is the one its title names, else the window's own
    (`default_project`, a slug). `days[].kind` is today, yesterday or date (the window words them); `projects` is the
    filter's list (CallFilter.projects: the projects that have calls); `total` counts the calls before the filter so
    the window can tell "no calls yet" from "no call matches"."""
    try:
        r = reg_projects()
        col = colours_op("get", {})["colours"]
    except Exception:  # noqa: BLE001 - no registry: every call is grey
        r, col = [], {}
    names = {slug: name or slug for slug, name, _ in r}
    own = "project:" + str(body.get("default_project")) if body.get("default_project") else None
    only = str(body.get("project") or "")
    q = str(body.get("q") or "").strip().lower()
    today = _local(now, None).date()
    rows = []
    for c in body.get("calls") or []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        try:
            day = date.fromisoformat(str(c.get("date") or ""))
        except ValueError:
            continue
        key = _title_project(str(c.get("title") or ""), r) or own
        rows.append({**{k: c.get(k) for k in ("id", "title", "time", "minutes", "hasNotes", "onServer") if k in c},
                     "date": day.isoformat(), "project": key, "slot": col.get(key) if key else None,
                     "projectName": names.get(key[8:], "") if key else ""})
    total = len(rows)
    seen = {x["project"]: x["projectName"] for x in rows if x["project"]}
    projects = sorted(({"key": k, "name": n} for k, n in seen.items()), key=lambda p: p["name"].lower())
    rows = [x for x in rows if (not only or x["project"] == only)
            and (not q or q in (x.get("title") or "").lower() or q in x["projectName"].lower() or q in x["date"])]
    days: dict = {}
    for x in sorted(rows, key=lambda x: (x["date"], x.get("time") or ""), reverse=True):
        days.setdefault(x["date"], []).append(x)
    out = [{"day": d, "kind": "today" if d == today.isoformat() else "yesterday" if d == (today - timedelta(days=1)).isoformat() else "date",
            "calls": cs} for d, cs in days.items()]
    return {"ok": True, "days": out, "projects": projects, "total": total, "shown": len(rows)}


def reg_projects() -> list[tuple[str, str, str]]:
    from livetips_m0 import projects as reg
    return [(str(p["slug"]), str(p.get("name") or ""), str(p.get("status") or "active"))
            for p in reg.Registry(support_dir()).projects if p.get("slug")]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in ("colours", "day"):
        print(json.dumps({"ok": False, "error": "usage: day_plan colours|day"}))
        return 2
    try:
        body = json.loads(sys.stdin.read() or "{}")
        body = body if isinstance(body, dict) else {}
        if argv[0] == "day":
            out = day_op(str(body.get("op") or "day"), body)
        else:
            out = colours_op(str(body.get("op") or "get"), body)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get("ok") else 2
    except Exception as e:  # noqa: BLE001 - the shell shows the reason
        print(json.dumps({"ok": False, "error": type(e).__name__}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
