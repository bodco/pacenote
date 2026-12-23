"""The Google Meet record of a call (parity C9; the Mac's MeetAfterCall.swift, MeetSpeakers.swift, GoogleMeetText in
GoogleCore.swift and GoogleService.meet). rules/google.yaml > meet, rules/voices.yaml > meet.

After End call the shell asks this module 1.5, 4, 10 and 20 minutes after the end (Meet writes the record a few
minutes late), only for a calendar event with a Meet link and a Google account that allowed the Meet scope
(gcal.EXTRA["meet"], meetings.space.readonly). The call page's Google Meet record runs the same read on a click.
What it does with a record:
  - <stem>.meet.md: the participants and, when someone turned on transcription in Meet, Meet's transcript;
  - <stem>.speakers.json: the unnamed voices get Meet names (named_by "meet": by time with Meet's transcript, else
    only one unnamed voice and one free participant), every other unnamed voice offers the participants first
    (source "meet"), and "meet" and "rev" are set. The voice library does not learn from these names
    (call_speakers keeps Remember this voice off for named_by "meet"). The PM's own names are never given.
Nothing is sent anywhere but Google's Meet and Calendar APIs, read only. Names and tokens never reach a log: the answer
has counts (the question's labels carry names for the call page only).

Which conference is the call's follows the Mac's MeetPick (rules/google.yaml > meet.find, meet.ask): by the meeting
code kept with the call (state/meet-events.json "meetCode", the Mac's history.json meetCode) or, on the call page,
taken from the calendars of the call's day; without a code only a conference that can be no other meeting. Anything
else is a question on the call page (up to 6 meetings with their time and participants, or None of these); the read
after End call (--auto) writes nothing then.

  python -m livetips_m0.gmeet read --transcript <stem>.md [--link <url>] [--code abc-defg-hij] [--start <iso>]
                                   [--end <iso>] [--title <t>] [--lang en|uk] [--data <folder>] [--auto]
  python -m livetips_m0.gmeet pick --transcript <stem>.md --conference conferenceRecords/<id> [--title] [--lang] [--data]
      stdin {"client": {...}, "accounts": [{"email", "refresh_token", "scopes", "calendars"}]} (gcal.events_request)
      -> {"ok": true, "found": false, "reason": "no_record"|"not_meet"|"no_account"|"unclear"}
       | {"ok": true, "found": false, "reason": "ask", "ask": [{"conference", "label"}]}
       | {"ok": true, "found": true, "participants": n, "named": k, "transcript": bool, "file": <.meet.md>}
       | {"ok": false, "error": "reconnect"|"offline"|"no_scope"|"google"|"no_start"|"bad_conference", "status": n}
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import call_layout, callinfo, gcal, gdrive

API = "https://meet.googleapis.com/v2/"
WAITS = [90, 150, 360, 600]        # seconds between the tries: 1.5, 4, 10 and 20 min after the end (MeetAfterCall.waits)
MIN_VOTES, MIN_SHARE = 3, 0.7

TEXT = {
    "en": {"participants": "Participants", "transcript": "Meet transcript",
           "none": "Transcription was not turned on in Meet for this call."},
    "uk": {"participants": "Учасники", "transcript": "Транскрипт Meet",
           "none": "Для цього дзвінка в Meet не вмикали транскрипцію."},
}

CODE_RE = re.compile(r"meet\.google\.com/([a-z]{3}-[a-z]{4}-[a-z]{3})")
LINE_RE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\] .+? \[(S\d+)\] \(\w+\): ", re.M)
TIME_RE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]", re.M)


class MeetError(Exception):
    def __init__(self, status: int, kind: str = "google"):
        super().__init__(f"meet {status} {kind}")
        self.status, self.kind = status, kind


# --- pure parts (CoreChecks: meet code, transcript lines, names, MeetSpeakers) ---

def meet_code(link: Optional[str]) -> Optional[str]:
    """GoogleEvent.meetCode: "abc-defg-hij" from a meet.google.com link."""
    m = CODE_RE.search(link or "")
    return m.group(1) if m else None


def is_meet(link: Optional[str]) -> bool:
    """A Zoom or Teams call has no Meet record (MeetAfterCall.schedule's guard)."""
    return meet_code(link) is not None or "meet.google.com" in (link or "")


def parse_time(s) -> Optional[dt.datetime]:
    if not isinstance(s, str) or not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def iso(d: dt.datetime) -> str:
    """ISO8601DateFormatter's default: UTC, whole seconds, Z."""
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def display_name(p: dict) -> str:
    """participants.list item: a signed-in, anonymous or phone participant's display name (GoogleMeetText.name)."""
    for k in ("signedinUser", "anonymousUser", "phoneUser"):
        v = p.get(k)
        n = v.get("displayName") if isinstance(v, dict) else None
        if isinstance(n, str) and n:
            return n
    return "?"


def transcript_text(entries: List[dict], names: Dict[str, str], start: dt.datetime) -> str:
    """Transcript entries into "[HH:MM:SS] Name: text" lines from the call start (GoogleMeetText.transcript)."""
    out = []
    for e in entries:
        text = e.get("text")
        if not isinstance(text, str) or not text:
            continue
        who = names.get(e.get("participant") or "", "?")
        t = parse_time(e.get("startTime")) or start
        s = max(0, int((t - start).total_seconds()))
        out.append("[%02d:%02d:%02d] %s: %s" % (s // 3600, (s // 60) % 60, s % 60, who, text))
    return "\n".join(out)


def spoken(entries: List[dict], names: Dict[str, str]) -> List[dict]:
    """Who spoke when: [{"name", "start", "end"}] (MeetSpeakers.spoken); an unknown speaker is left out."""
    out = []
    for e in entries:
        who = names.get(e.get("participant") or "")
        a = parse_time(e.get("startTime"))
        if not who or who == "?" or a is None:
            continue
        out.append({"name": who, "start": a, "end": parse_time(e.get("endTime")) or a + dt.timedelta(seconds=3)})
    return out


def lines(md: str) -> List[Tuple[int, str]]:
    """The other side's tagged lines "[HH:MM:SS] Them [S2] (en): ..." as (seconds of the day, speaker id)."""
    return [(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)), m.group(4)) for m in LINE_RE.finditer(md)]


def normal(s: str) -> str:
    """Case and accents folded, anything but letters and digits a space (MeetSpeakers.normal)."""
    f = "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").casefold()
    return re.sub(r"[\W_]+", " ", f).strip()


def match(ls: List[Tuple[int, str]], spk: List[dict], participants: List[str], named: Dict[str, str],
          merged: Optional[Dict[str, str]] = None, me=(), resolve: Callable[[str], str] = lambda n: n,
          tz=None, min_votes: int = MIN_VOTES, min_share: float = MIN_SHARE) -> Dict[str, str]:
    """Names for unnamed speaker ids (MeetSpeakers.match). `named`: sid -> name already given; `merged`: sid -> the
    sid it joined; `me`: the PM's names, never given; `resolve`: a spelling -> the name the voice library keeps;
    `tz`: the zone the transcript's clock is in (this PC's when None)."""
    merged = merged or {}

    def root(s):
        seen = set()
        while s in merged and s not in seen:
            seen.add(s)
            s = merged[s]
        return s
    mine = {normal(m) for m in me if normal(m)}

    def is_me(n):
        return normal(n) in mine or normal(resolve(n)) in mine
    taken = {normal(resolve(n)) for n in named.values()}
    unnamed = {root(s) for _, s in ls if not named.get(root(s))}
    out: Dict[str, str] = {}
    if spk:
        def sec(d):
            d = d.astimezone(tz) if tz else d.astimezone()
            return d.hour * 3600 + d.minute * 60 + d.second
        iv = [(sec(x["start"]) - 2, sec(x["end"]) + 2, resolve(x["name"])) for x in spk if not is_me(x["name"])]
        votes: Dict[str, Dict[str, int]] = {}
        for t, sid in ls:
            s = root(sid)
            if s not in unnamed:
                continue
            for n in {n for a, b, n in iv if a <= t <= b}:
                v = votes.setdefault(s, {})
                v[n] = v.get(n, 0) + 1
        ranked = []
        for s, v in votes.items():
            best, c = min(v.items(), key=lambda kv: (-kv[1], kv[0]))      # most votes, then the first name
            ranked.append((s, best, c, c / sum(v.values())))
        ranked.sort(key=lambda r: (r[2], r[0]), reverse=True)              # the clearest voice first
        for s, n, c, share in ranked:
            if c >= min_votes and share >= min_share and normal(n) not in taken:
                out[s] = n
                taken.add(normal(n))
        return out
    free = [n for n in map(resolve, participants) if not is_me(n) and normal(n) not in taken]
    if len(unnamed) == 1 and len({normal(n) for n in free}) == 1:
        out[next(iter(unnamed))] = free[0]
    return out


# --- the voice library and the PM's names ---

def voice_lib(data: Optional[Path]) -> dict:
    if not data:
        return {}
    try:
        o = json.loads((Path(data) / "voices" / "voices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return o if isinstance(o, dict) else {}


def resolver(lib: dict) -> Callable[[str], str]:
    """VoiceBook.resolve: the name a spelling is kept under (aliases followed, at most 5 steps)."""
    raw = lib.get("aliases") if isinstance(lib.get("aliases"), dict) else {}
    al = {str(k).strip().lower(): v for k, v in raw.items() if isinstance(v, str)}

    def resolve(name: str) -> str:
        n = (name or "").strip()
        for _ in range(5):
            nx = al.get(n.lower())
            if not nx or nx.strip().lower() == n.lower():
                break
            n = nx
        return n
    return resolve


def my_names(data: Optional[Path]) -> List[str]:
    """AppConfig.nameAliases (settings.json nameAliases)."""
    if not data:
        return []
    try:
        st = json.loads((Path(data) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    v = st.get("nameAliases") if isinstance(st, dict) else None
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


# --- the Meet API (GoogleService.meet) ---

def _get(d: gdrive.Drive, url: str) -> dict:
    st, _, raw = d.call("GET", url)
    if st != 200:
        raise MeetError(st, "offline" if st == 0 else ("no_scope" if st == 403 else "google"))
    return gdrive._json(raw)


def meet_accounts(accounts: list) -> list:
    return [a for a in accounts if isinstance(a, dict) and a.get("refresh_token")
            and all(s in (a.get("scopes") or []) for s in gcal.EXTRA["meet"])]


# --- which conference is this call's (LiveTipsCore.MeetPick, rules/google.yaml > meet.find and meet.ask) ---

MAX_SHIFT = 600          # without a code the conference has to start this close to the call (MeetPick.maxShift)
ASK_MAX = 6              # the question shows at most this many meetings (CallPage.getMeet)
CODE_NEAR = 1800         # the calendar's events this close to the call's start (MeetPick.code)
NAME_RE = re.compile(r"^conferenceRecords/[A-Za-z0-9_-]+$")


def conferences(items: list, account: str) -> List[dict]:
    """One account's conferenceRecords.list items: {"name", "start", "end" (None while it runs), "accounts"}."""
    out = []
    for o in items or []:
        if not isinstance(o, dict) or not isinstance(o.get("name"), str):
            continue
        s = parse_time(o.get("startTime"))
        if s is None:
            continue
        out.append({"name": o["name"], "start": s, "end": parse_time(o.get("endTime")), "accounts": [account]})
    return out


def merged(found: List[dict]) -> List[dict]:
    """The same conference seen by two accounts is one."""
    out: List[dict] = []
    for c in found:
        same = next((x for x in out if x["name"] == c["name"]), None)
        if same:
            same["accounts"] += [a for a in c["accounts"] if a not in same["accounts"]]
        else:
            out.append({**c, "accounts": list(c["accounts"])})
    return out


def choose(found: List[dict], by_code: bool, start: dt.datetime, end: dt.datetime, complete: bool = True):
    """("none", None), ("one", conference) or ("ask", [conferences, the closest first]). With the code the conference of
    that code; without it only one that can be no other meeting: the only one of the window, started within 10 minutes
    of the call, overlapping it, and every account read (`complete`)."""
    near = sorted(merged(found), key=lambda c: abs((c["start"] - start).total_seconds()))
    if not near:
        return "none", None
    first = near[0]
    if by_code:
        return "one", first
    fits = abs((first["start"] - start).total_seconds()) <= MAX_SHIFT and first["start"] < end and \
        (first["end"] is None or first["end"] > start)
    return ("one", first) if len(near) == 1 and fits and complete else ("ask", near)


def code_of(events: List[dict], title: str, start: dt.datetime, end: dt.datetime) -> Optional[str]:
    """The meeting code of a call that has none kept, from the calendar of its day (MeetPick.code): events that start
    within 30 minutes of the call and overlap it. The one with the call's title wins; without such a title only when
    the one event there is a Meet. None when it is not clear."""
    near = [e for e in events if abs((e["start"] - start).total_seconds()) < CODE_NEAR and e["start"] < end and e["end"] > start]
    same = [e for e in near if normal(title) and normal(e["title"]) == normal(title)]
    codes = {e.get("code") or "" for e in (same or near)}
    if len(codes) != 1:
        return None
    return next(iter(codes)) or None


def label(c: dict, people: List[str], tz=None) -> str:
    """"10:02-10:41 · Mike Brown, Emily Clark +2": one answer of the question (MeetPick.label)."""
    def hm(d):
        return (d.astimezone(tz) if tz else d.astimezone()).strftime("%H:%M")
    time = hm(c["start"]) + ("-" + hm(c["end"]) if c.get("end") else "")
    who = ", ".join(people[:4]) + (f" +{len(people) - 4}" if len(people) > 4 else "")
    return time + " · " + who if who else time


def _q(s: str) -> str:
    return urllib.parse.quote(s, safe="")


class _Drives:
    """One Drive client (one access token) per account for the whole read."""

    def __init__(self, client: dict, accounts: list, http, post):
        self.by = {a.get("email", ""): a for a in accounts}
        self.client, self.http, self.post, self.made = client, http, post, {}

    def __call__(self, email: str) -> gdrive.Drive:
        if email not in self.made:
            a = self.by[email]
            self.made[email] = gdrive.Drive(lambda a=a: gcal.access_token(self.client, a["refresh_token"], post=self.post),
                                            http=self.http)
        return self.made[email]


def find(client: dict, accounts: list, code: Optional[str], start: dt.datetime, end: dt.datetime,
         http=None, post=None):
    """Every conference of the window (from 1 h before the call to its end) in every Meet account, then MeetPick.
    The last error is raised only when nothing was found."""
    drives = _Drives(client, meet_accounts(accounts), http or gdrive._http, post or gcal._post)
    found: List[dict] = []
    last: Optional[Exception] = None
    for email in drives.by:
        try:
            f = f'start_time>="{iso(start - dt.timedelta(hours=1))}" AND start_time<="{iso(end)}"'
            if code:
                f = f'space.meeting_code="{code}" AND ' + f
            o = _get(drives(email), API + "conferenceRecords?pageSize=100&filter=" + _q(f))
            found += conferences(o.get("conferenceRecords") or [], email)
        except (MeetError, gcal.GoogleError) as e:
            last = e
    kind, val = choose(found, bool(code), start, end, complete=last is None)
    if kind == "none" and last:
        raise last
    return kind, val, drives


def _names(d: gdrive.Drive, name: str) -> Dict[str, str]:
    ps = _get(d, API + f"{name}/participants?pageSize=100").get("participants") or []
    return {p["name"]: display_name(p) for p in ps if isinstance(p, dict) and isinstance(p.get("name"), str)}


def _people(names: Dict[str, str]) -> List[str]:
    return sorted({n for n in names.values() if n != "?"})


def record(drives: _Drives, c: dict) -> dict:
    """The record of one conference, through the first account that can read it: participants always, the transcript
    only when someone turned it on in Meet."""
    last: Exception = MeetError(0, "google")
    for email in c["accounts"]:
        d = drives(email)
        try:
            names = _names(d, c["name"])
            text, spk = "", []
            trs = _get(d, API + f"{c['name']}/transcripts").get("transcripts") or []
            tr = trs[0].get("name") if trs and isinstance(trs[0], dict) else None
            if tr:
                entries, page = [], ""
                for _ in range(40):
                    e = _get(d, API + f"{tr}/entries?pageSize=100" + (f"&pageToken={_q(page)}" if page else ""))
                    entries += [x for x in e.get("transcriptEntries") or [] if isinstance(x, dict)]
                    page = e.get("nextPageToken") or ""
                    if not page:
                        break
                text, spk = transcript_text(entries, names, c["start"]), spoken(entries, names)
            return {"participants": _people(names), "transcript": text, "account": email, "started": c["start"], "spoken": spk}
        except (MeetError, gcal.GoogleError) as e:
            last = e
    raise last


def people(drives: _Drives, c: dict) -> List[str]:
    """Who was there, for the question which meeting it was; empty when it cannot be read."""
    for email in c["accounts"]:
        try:
            return _people(_names(drives(email), c["name"]))
        except (MeetError, gcal.GoogleError):
            continue
    return []


def read(client: dict, accounts: list, code: Optional[str], start: dt.datetime, end: dt.datetime,
         http=None, post=None) -> Optional[dict]:
    """The record of a call only when it is sure which conference it was (MeetPick); None otherwise."""
    kind, c, drives = find(client, accounts, code, start, end, http=http, post=post)
    return record(drives, c) if kind == "one" else None


def calendar_code(client: dict, accounts: list, title: str, start: dt.datetime, end: dt.datetime,
                  get=None, post=None) -> Optional[str]:
    """CalendarService.meetCode: the code of a past call from the ticked Google calendars of its day. Errors give no
    code (the read then goes on without one)."""
    get, post = get or gcal._get, post or gcal._post
    evs: List[dict] = []
    for acc in accounts or []:
        if not isinstance(acc, dict) or not acc.get("refresh_token") or \
                not all(s in (acc.get("scopes") or []) for s in gcal.CALENDAR):
            continue
        try:
            token = gcal.access_token(client, acc["refresh_token"], post=post)
            for c in get(gcal.API + "/users/me/calendarList?minAccessRole=reader&maxResults=250", token).get("items") or []:
                cal = {"id": c.get("id", ""), "primary": bool(c.get("primary"))}
                if not cal["id"] or not gcal.calendar_on(cal, acc.get("calendars") or {}):
                    continue
                q = urllib.parse.urlencode({"timeMin": iso(start - dt.timedelta(seconds=CODE_NEAR)),
                                            "timeMax": iso(start + dt.timedelta(seconds=CODE_NEAR)),
                                            "singleEvents": "true", "orderBy": "startTime", "maxResults": "50"})
                for o in get(f"{gcal.API}/calendars/{_q(cal['id'])}/events?{q}", token).get("items") or []:
                    ev = gcal.parse_event(o, acc.get("email", ""), cal["id"])
                    if ev:
                        evs.append(ev)
        except (gcal.GoogleError, OSError, KeyError, ValueError):
            continue
    rows = [{"title": e["title"], "start": parse_time(e["start"]), "end": parse_time(e["end"]), "code": e.get("meet")}
            for e in gcal.merge(evs)]
    return code_of([r for r in rows if r["start"] and r["end"]], title, start, end)


# --- the call's files (MeetAfterCall.apply) ---

def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    call_layout.replace_service(tmp, p)                 # G8: the M3 copy's file is read-only on Windows


def apply(md: Path, m: dict, title: str = "", lang: str = "en", data: Optional[Path] = None, tz=None) -> int:
    """Writes <stem>.meet.md and names the voices in <stem>.speakers.json. Returns how many voices were named.
    `md` is the call's transcript itself (the Mac's call page derives it from the .meet.md path, which in a call
    folder lands in .work/ and misses the transcript; Windows passes the transcript)."""
    md = Path(md)
    w = TEXT.get(lang, TEXT["en"])
    started = m["started"].astimezone(tz) if tz else m["started"].astimezone()
    out = "# Google Meet" + (": " + title if title else "") + "\n\n" + started.strftime("%Y-%m-%d %H:%M") + " · " + \
        m.get("account", "") + "\n\n## " + w["participants"] + "\n\n"
    out += "\n".join("- " + p for p in m["participants"]) + "\n"
    out += "\n## " + w["transcript"] + "\n\n" + (m["transcript"] or w["none"]) + "\n"
    _write(call_layout.sidecar_of(md, ".meet.md"), out)

    sp = call_layout.sidecar_of(md, ".speakers.json")
    try:
        o = json.loads(sp.read_text(encoding="utf-8"))
        text = md.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return 0
    clusters = o.get("clusters") if isinstance(o, dict) else None
    if not isinstance(clusters, dict):
        return 0
    resolve = resolver(voice_lib(data))
    named = {s: c["name"] for s, c in clusters.items() if isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"]}
    me = my_names(data)
    merged = o.get("merged") if isinstance(o.get("merged"), dict) else {}
    got = match(lines(text), m["spoken"], m["participants"], named, merged=merged, me=me, resolve=resolve, tz=tz)
    # every unnamed voice offers the participants first (one click in the window or on the call page)
    offer = [n for n in map(resolve, m["participants"]) if not any(normal(x) == normal(n) for x in me)]
    for sid, c in list(clusters.items()):
        if not isinstance(c, dict):
            continue
        if sid in got:
            c["name"], c["named_by"] = got[sid], "meet"
        elif not (c.get("name") or ""):
            old = [x for x in (c.get("suggestions") or []) if isinstance(x, dict) and x.get("name") not in offer]
            c["suggestions"] = ([{"name": n, "source": "meet"} for n in offer] + old)[:4]
    o["meet"] = {"participants": m["participants"], "named": len(got), "transcript": bool(m["spoken"])}
    o["rev"] = (o.get("rev") if isinstance(o.get("rev"), int) else 0) + 1
    _write(sp, json.dumps(o, ensure_ascii=False, sort_keys=True))
    return len(got)


def call_times(md: Path) -> Tuple[Optional[dt.datetime], Optional[dt.datetime]]:
    """The call page's start and end when the shell has no calendar event: the transcript's Start and its last line
    (the Mac: the record's end, else its minutes, else an hour)."""
    try:
        s = callinfo.header(Path(md)).get("start") or ""
        start = dt.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").astimezone()
        text = Path(md).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None, None
    every = [int(h) * 3600 + int(mi) * 60 + int(se) for h, mi, se in TIME_RE.findall(text)]
    if not every:
        return start, start + dt.timedelta(hours=1)
    last = every[-1] - (start.hour * 3600 + start.minute * 60 + start.second)
    return start, start + dt.timedelta(seconds=last + (86400 if last < 0 else 0))


def _errors(e: Exception) -> dict:
    if isinstance(e, gcal.GoogleError):
        return {"ok": False, "error": "reconnect" if e.kind == "invalid_grant" else "google", "status": e.status}
    return {"ok": False, "error": e.kind, "status": e.status}


def _saved(md: Path, m: dict, title: str, lang: str, data: Optional[Path]) -> dict:
    if not m["participants"]:
        return {"ok": True, "found": False, "reason": "no_record"}
    n = apply(Path(md), m, title=title, lang=lang, data=data)
    return {"ok": True, "found": True, "participants": len(m["participants"]), "named": n,
            "transcript": bool(m["spoken"]), "file": str(call_layout.sidecar_of(Path(md), ".meet.md"))}


def run(req: dict, md: Path, link: Optional[str], code: Optional[str], start: Optional[str], end: Optional[str],
        title: str = "", lang: str = "en", data: Optional[Path] = None, auto: bool = False,
        http=None, post=None, get=None) -> dict:
    """`auto`: the read after End call, which writes only a sure conference ("unclear" otherwise, the call page asks).
    The call page's click without a kept code first takes it from the calendars of the call's day; when it is still
    not clear the answer lists the meetings to ask about (`ask`) and nothing is written."""
    if link and not is_meet(link):
        return {"ok": True, "found": False, "reason": "not_meet"}
    accounts = meet_accounts(req.get("accounts") or [])
    if not accounts or not req.get("client"):
        return {"ok": True, "found": False, "reason": "no_account"}
    code = code or meet_code(link)
    a, b = parse_time(start), parse_time(end)
    if a is None:
        a, b2 = call_times(md)
        b = b or b2
    if a is None:
        return {"ok": False, "error": "no_start"}
    b = max(b or a + dt.timedelta(hours=1), a)
    if not code and not auto:
        code = calendar_code(req["client"], req.get("accounts") or [], title, a, b, get=get, post=post)
    try:
        kind, c, drives = find(req["client"], accounts, code, a, b, http=http, post=post)
        if kind == "none":
            return {"ok": True, "found": False, "reason": "no_record"}
        if kind == "ask":
            if auto:
                return {"ok": True, "found": False, "reason": "unclear"}
            return {"ok": True, "found": False, "reason": "ask",
                    "ask": [{"conference": x["name"], "label": label(x, people(drives, x))} for x in c[:ASK_MAX]]}
        m = record(drives, c)
    except (MeetError, gcal.GoogleError) as e:
        return _errors(e)
    return _saved(md, m, title, lang, data)


def pick(req: dict, md: Path, conference: str, title: str = "", lang: str = "en", data: Optional[Path] = None,
         http=None, post=None) -> dict:
    """The PM's answer to the question which meeting it was: that conference's record, then the same files."""
    if not NAME_RE.match(conference or ""):
        return {"ok": False, "error": "bad_conference"}
    accounts = meet_accounts(req.get("accounts") or [])
    if not accounts or not req.get("client"):
        return {"ok": True, "found": False, "reason": "no_account"}
    drives = _Drives(req["client"], accounts, http or gdrive._http, post or gcal._post)
    last: Exception = MeetError(404, "google")
    for email in drives.by:
        try:
            got = conferences([_get(drives(email), API + conference)], email)
            if not got:
                continue
            return _saved(md, record(drives, got[0]), title, lang, data)
        except (MeetError, gcal.GoogleError) as e:
            last = e
    return _errors(last)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.gmeet")
    ap.add_argument("op", choices=["read", "pick"])
    ap.add_argument("--transcript", required=True)
    ap.add_argument("--link")
    ap.add_argument("--code")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--title", default="")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--data")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--conference")
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        req = {}
    req = req if isinstance(req, dict) else {}
    data = Path(a.data) if a.data else None
    if a.op == "pick":
        out = pick(req, Path(a.transcript), a.conference or "", a.title, a.lang, data)
    else:
        out = run(req, Path(a.transcript), a.link, a.code, a.start, a.end, a.title, a.lang, data, auto=a.auto)
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
