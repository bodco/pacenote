"""The call's recording copied to the user's own Google Drive (parity A21) for the Windows client, in the core.

A port of the Mac's Drive side (`LiveTips/DriveRecordings.swift`, `LiveTipsCore/DriveCore.swift`, rules/google.yaml >
scopes.export): drive.file only, so Pacenote sees nothing in Drive but the files and folders it made
(My Drive > Pacenote > <project>). The original recording stays on this PC.

- Folders: the ids Pacenote made are kept per Google account in `<data>/drive-folders.json`, the Mac's
  DriveFolderStore (the same keys). The PM may move the folder in Drive (to a shared drive, into a shared folder); the
  id survives the move, so Pacenote writes by the id while Drive gives it. A new "Pacenote" is made only when no id is
  saved. A saved folder Drive says is gone (404, trash, access taken away) stops the upload with
  `folder_unavailable` and the page offers Create a new folder; no network, 401, 429 or 5xx keeps the id.
- Upload: resumable, 8 MB pieces; a dropped piece asks Google how much it kept and goes on from there (5 tries,
  2, 4, 8 ... seconds apart). Each part's copy is stamped into `<stem>.recording.json` (driveID, driveLink,
  driveAccount, driveFolderID, driveKind, driveError) under the recorder's lock, every other field kept.
- Transcript in Drive (Settings `transcriptDrive`: off | with_recording | every_call): "<date> <title>.md" in the same
  folder, header and spoken lines only (DriveTranscript.render), updated in place (the same file id) when its text
  changed, state in `<stem>.drive.json` (DriveTranscriptMeta).
Every Drive request passes supportsAllDrives=true.

Secrets never touch a file here: the shell passes the Google client and the accounts' refresh tokens on stdin (from
Credential Manager); access tokens live only in this process. Output is JSON lines on stdout without any token.

    python -m livetips_m0.gdrive upload     --data <dir> --transcript <md>   stdin {"client", "accounts"}
        progress lines {"progress": {"done": MB, "total": MB}}, then {"ok", "link", "transcript_link", "error"}
    python -m livetips_m0.gdrive transcript --data <dir> --transcript <md> [--create]   the transcript only
    python -m livetips_m0.gdrive recreate   --data <dir> --transcript <md>   forget the gone folders, upload again
    python -m livetips_m0.gdrive root       --data <dir>                     each account's Pacenote folder as Drive says
    python -m livetips_m0.gdrive reset      --data <dir> --email <e>         Use default: forget the account's folders
    python -m livetips_m0.gdrive view       --data <dir> --transcript <md>   the call page's Drive line, no network
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import call_layout, callinfo, gcal, recording

DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
ROOT_NAME = "Pacenote"
STORE_FILE = "drive-folders.json"
CHUNK = 8 * 1024 * 1024
RETRIES = 5
TRANSCRIPT_MIME = "text/markdown"
FOLDER_GONE = "folder_unavailable"


# ---------------------------------------------------------------- the folder store (DriveFolderStore)

def load_store(data) -> dict:
    try:
        d = json.loads((Path(data) / STORE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    if not isinstance(d, dict):
        d = {}
    accts = d.get("accounts") if isinstance(d.get("accounts"), dict) else {}
    out = {"schema": d.get("schema", 1) if isinstance(d.get("schema"), int) else 1, "accounts": {}}
    for k, a in accts.items():
        if not isinstance(a, dict):
            continue
        acc: dict = {"projects": {}}
        r = _folder(a.get("root"))
        if r:
            acc["root"] = r
        for name, f in (a.get("projects") or {}).items() if isinstance(a.get("projects"), dict) else []:
            ff = _folder(f)
            if ff:
                acc["projects"][name] = ff
        out["accounts"][str(k).lower()] = acc
    return out


def _folder(f) -> Optional[dict]:
    if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not f["id"]:
        return None
    return {"id": f["id"], "name": str(f.get("name") or ""), "driveId": str(f.get("driveId") or "")}


def save_store(data, s: dict) -> None:
    p = Path(data) / STORE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(s, ensure_ascii=False, indent=2, sort_keys=True))
    os.replace(tmp, p)


def account_of(s: dict, email: str) -> dict:
    return s["accounts"].get(email.lower()) or {"projects": {}}


def set_root(s: dict, email: str, f: Optional[dict]) -> None:
    a = account_of(s, email)
    if f:
        a["root"] = f
    else:
        a.pop("root", None)
    s["accounts"][email.lower()] = a


def set_project(s: dict, email: str, project: str, f: Optional[dict]) -> None:
    a = account_of(s, email)
    if f:
        a["projects"][project] = f
    else:
        a["projects"].pop(project, None)
    s["accounts"][email.lower()] = a


def reset(s: dict, email: str) -> None:
    s["accounts"].pop(email.lower(), None)


# ---------------------------------------------------------------- what a Drive answer means (DriveFolderState)

def folder_state(status: int, body: dict) -> str:
    """'ok', 'unavailable' (404, trash, no way to add to it, access gone) or 'retry' (no network, 401, 429, 5xx, rate)."""
    if status == 200:
        if body.get("trashed") is True:
            return "unavailable"
        caps = body.get("capabilities")
        if isinstance(caps, dict) and caps.get("canAddChildren") is False:
            return "unavailable"
        return "ok"
    if status == 404:
        return "unavailable"
    if status == 403:
        errs = ((body.get("error") or {}).get("errors") or []) if isinstance(body.get("error"), dict) else []
        reasons = {e.get("reason") for e in errs if isinstance(e, dict)}
        if reasons & {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded"}:
            return "retry"
        return "unavailable"
    return "retry"


def kind(drive_id: Optional[str]) -> str:
    return "shared_drive" if drive_id else "my_drive"


def confirmed(rng: Optional[str]) -> Optional[int]:
    """'bytes=0-8388607' -> 8388608 (what Google kept of a resumable upload)."""
    if not rng:
        return None
    try:
        return int(rng.rsplit("-", 1)[1]) + 1
    except (IndexError, ValueError):
        return None


def query_name(name: str) -> str:
    return name.replace("\\", "\\\\").replace("'", "\\'")


# ---------------------------------------------------------------- names (RecordingNames, DriveTranscript)

def _start(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def _local(dt: datetime) -> datetime:
    return dt.astimezone() if dt.tzinfo else dt


def _file_number(file: str) -> Optional[int]:
    m = re.search(r"\.recording-([0-9]+)\.", file)
    return int(m.group(1)) if m else None


def _suffix(p: dict, parts: List[dict]) -> str:
    cp = p.get("callPart")
    if not isinstance(cp, int) or cp < 2:
        n = _file_number(p.get("file", ""))
        return f" (part {n})" if n else ""
    before = []
    for b in parts:
        if b.get("file") == p.get("file"):
            break
        before.append(b)
    used = {_suffix(b, parts) for b in before}
    if f" (part {cp})" not in used:
        return f" (part {cp})"
    m = max(2, len([b for b in before if b.get("callPart") == cp]) + 1)
    while f" (part {cp}, file {m})" in used:
        m += 1
    return f" (part {cp}, file {m})"


def part_name(title: str, p: dict, parts: List[dict]) -> str:
    """'2026-11-05 14.30 Weekly sync.mp4', '... (part 2).mp4' (RecordingNames.driveName); no title: the file name."""
    if not title:
        return p.get("file", "recording.mp4")
    st = _start(p.get("started", "")) or datetime.now(timezone.utc)
    ext = ".m4a" if p.get("kind") == "audio" else ".mp4"
    return _local(st).strftime("%Y-%m-%d %H.%M") + " " + title.replace("/", "-") + _suffix(p, parts) + ext


def transcript_name(title: str, start: datetime) -> str:
    clean = title.replace("/", "-").strip()
    return _local(start).strftime("%Y-%m-%d %H.%M") + " " + (clean or "Call") + ".md"


_LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?)(?: \[(S\d+)\])? \((\w+)\): (.*)$")
_TIMING = re.compile(r" \(\d+(?:\.\d+)?s\)$")


def lines(text: str) -> List[Tuple[str, str, str]]:
    """'[14:30:05] Mike (en): Hi (2.1s)' -> ('14:30:05', 'Mike', 'Hi'); an unnamed 'Them [S2]' is 'Them 2'."""
    out = []
    for s in text.split("\n"):
        m = _LINE.match(s.rstrip("\r"))
        if not m:
            continue
        who = m.group(2) + (" " + m.group(3)[1:] if m.group(3) else "")
        t = _TIMING.sub("", m.group(5)).strip()
        if t:
            out.append((m.group(1), who, t))
    return out


def render(title: str, start: datetime, minutes: Optional[int], project: str, participants: List[str], text: str) -> str:
    """The transcript file Drive gets, in English (DriveTranscript.render); 'stayed on this PC' instead of the Mac."""
    s = "# " + (title or "Call") + "\n\n- Date: " + _local(start).strftime("%Y-%m-%d %H:%M") + "\n"
    if minutes and minutes > 0:
        s += f"- Duration: {minutes} min\n"
    if project:
        s += "- Project: " + project + "\n"
    if participants:
        s += "- Participants: " + ", ".join(participants) + "\n"
    s += "\n## Transcript\n\n"
    ls = lines(text)
    if not ls:
        s += "_No speech was transcribed._\n"
    for t, who, said in ls:
        s += f"**{t} {who}:** {said}\n\n"
    return s + "---\nMade by Pacenote. The audio stayed on this PC.\n"


def fnv(s: str) -> str:
    """FNV-1a 64 of the UTF-8 text, hex: the transcript goes again only when it changed (DriveTranscript.hash)."""
    h = 0xcbf29ce484222325
    for b in s.encode("utf-8"):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return format(h, "x")


def transcript_source(md: Path) -> Path:
    named = call_layout.sidecar(callinfo.stem_of(md), ".named.md")
    return named if named.exists() else md


def drive_meta_path(md: Path) -> Path:
    return call_layout.sidecar(callinfo.stem_of(md), ".drive.json")


def load_drive_meta(md: Path) -> dict:
    try:
        d = json.loads(drive_meta_path(md).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_drive_meta(md: Path, d: dict) -> None:
    p = call_layout.sidecar_mk(callinfo.stem_of(md), ".drive.json")
    base = {"schema": 1, "fileID": "", "link": "", "name": "", "folderID": "", "kind": "", "account": "", "hash": "",
            "error": ""}
    base.update({k: v for k, v in d.items()})
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(base, ensure_ascii=False, indent=2, sort_keys=True))
    os.replace(tmp, p)


# ---------------------------------------------------------------- the recording state (<stem>.recording.json)

def update_meta(md: Path, change: Callable[[dict], bool]) -> Optional[dict]:
    """RecordingMeta.updateExisting: read, change and save under the recorder's lock; a missing or broken file is never
    replaced; `change` returns False to write nothing."""
    p = recording.meta_path(str(md))
    if not p.exists():
        return None
    with open(str(p) + ".lock", "a", encoding="utf-8") as lk:
        call_layout._lock_exclusive(lk)
        try:
            d = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(d, dict) or not change(d):
            return None
        tmp = p.with_name(p.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True))
        os.replace(tmp, p)
        return d


def not_uploaded(meta: dict) -> List[dict]:
    return [p for p in meta.get("parts") or [] if isinstance(p, dict) and not p.get("driveID")
            and float(p.get("seconds") or 0) > 0]


def stamp(meta: dict, file: str, sent: dict, account: str, folder: str) -> bool:
    for p in meta.get("parts") or []:
        if isinstance(p, dict) and p.get("file") == file:
            p.update({"driveID": sent["id"], "driveLink": sent["link"], "driveAccount": account, "driveError": "",
                      "driveFolderID": folder, "driveKind": kind(sent.get("driveId"))})
            return True
    return False


def mark_error(meta: dict, file: str, why: str) -> bool:
    for p in meta.get("parts") or []:
        if isinstance(p, dict) and p.get("file") == file:
            p["driveError"] = why[:300]
            return True
    return False


# ---------------------------------------------------------------- HTTP

class DriveError(Exception):
    def __init__(self, status: int, msg: str = ""):
        super().__init__(f"drive {status} {msg}".strip())
        self.status, self.msg = status, msg


class FolderGone(Exception):
    pass


class Offline(Exception):
    pass


Http = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, Dict[str, str], bytes]]


def _http(method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""
    except (urllib.error.URLError, OSError):
        return 0, {}, b""


def _json(b: bytes) -> dict:
    try:
        o = json.loads(b or b"{}")
        return o if isinstance(o, dict) else {}
    except ValueError:
        return {}


def _message(o: dict) -> str:
    e = o.get("error")
    return str(e.get("message") or "")[:200] if isinstance(e, dict) else ""


class Drive:
    """One account's Drive, with an access token from its refresh token; `http` and `sleep` are swapped in tests."""

    def __init__(self, token: Callable[[], str], http: Http = _http, sleep: Callable[[float], None] = time.sleep,
                 say: Callable[[dict], None] = lambda o: None):
        self._token_fn, self.http, self.sleep, self.say = token, http, sleep, say
        self._token: Optional[str] = None

    def token(self, fresh: bool = False) -> str:
        if fresh or not self._token:
            self._token = self._token_fn()
        return self._token

    def call(self, method: str, url: str, body: Optional[bytes] = None, ctype: Optional[str] = None,
             extra: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, str], bytes]:
        def go(tok):
            h = {"Authorization": f"Bearer {tok}"}
            if ctype:
                h["Content-Type"] = ctype
            h.update(extra or {})
            return self.http(method, url, h, body)
        st, hd, b = go(self.token())
        if st == 401:
            st, hd, b = go(self.token(fresh=True))
        return st, hd, b

    def check(self, fid: str) -> Tuple[str, dict]:
        url = f"{API}/{urllib.parse.quote(fid)}?supportsAllDrives=true&fields=id,name,trashed,driveId,capabilities(canAddChildren)"
        st, _, b = self.call("GET", url)
        o = _json(b)
        return folder_state(st, o), o

    def find_or_make(self, name: str, parent: Optional[str]) -> str:
        q = f"name = '{query_name(name)}' and mimeType = '{FOLDER_MIME}' and trashed = false"
        q += f" and '{parent}' in parents" if parent else " and 'root' in parents"
        url = API + "?" + urllib.parse.urlencode({"q": q, "fields": "files(id)", "supportsAllDrives": "true",
                                                  "includeItemsFromAllDrives": "true", "corpora": "allDrives"})
        st, _, b = self.call("GET", url)
        if st == 0:
            raise Offline()
        if st != 200:
            raise DriveError(st, _message(_json(b)))      # no list, no new folder
        files = _json(b).get("files") or []
        if files and isinstance(files[0], dict) and files[0].get("id"):
            return files[0]["id"]
        meta = {"name": name, "mimeType": FOLDER_MIME}
        if parent:
            meta["parents"] = [parent]
        st, _, b = self.call("POST", API + "?fields=id&supportsAllDrives=true", json.dumps(meta).encode(),
                             "application/json; charset=UTF-8")
        o = _json(b)
        if st != 200 or not o.get("id"):
            raise Offline() if st == 0 else DriveError(st, _message(o))
        return o["id"]

    def root_id(self, store: dict, email: str) -> str:
        r = account_of(store, email).get("root")
        if r:
            state, info = self.check(r["id"])
            if state == "retry":
                raise Offline()
            if state == "unavailable":
                raise FolderGone()
            name, did = str(info.get("name") or r["name"]), str(info.get("driveId") or "")
            if name != r["name"] or did != r["driveId"]:
                set_root(store, email, {"id": r["id"], "name": name, "driveId": did})
            return r["id"]
        fid = self.find_or_make(ROOT_NAME, None)
        set_root(store, email, {"id": fid, "name": ROOT_NAME, "driveId": ""})
        return fid

    def folder_id(self, store: dict, email: str, project: str) -> str:
        p = account_of(store, email)["projects"].get(project)
        if p:
            state, _ = self.check(p["id"])
            if state == "retry":
                raise Offline()
            if state == "unavailable":
                raise FolderGone()
            return p["id"]
        root = self.root_id(store, email)
        fid = self.find_or_make(project, root)
        set_project(store, email, project, {"id": fid, "name": project,
                                            "driveId": (account_of(store, email).get("root") or {}).get("driveId", "")})
        return fid

    def forget_gone(self, store: dict, email: str, project: Optional[str]) -> None:
        a = account_of(store, email)
        for name, f in list(a["projects"].items()):
            if (project is None or name == project) and self.check(f["id"])[0] == "unavailable":
                set_project(store, email, name, None)
        r = a.get("root")
        if r and self.check(r["id"])[0] == "unavailable":
            set_root(store, email, None)

    @staticmethod
    def _sent(o: dict) -> dict:
        fid = o["id"]
        return {"id": fid, "link": o.get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view",
                "driveId": o.get("driveId") or ""}

    def send_small(self, text: str, name: str, file_id: Optional[str], parent: Optional[str]) -> dict:
        boundary = "pacenote-" + uuid.uuid4().hex
        meta: dict = {"name": name}
        if not file_id:
            meta["mimeType"] = TRANSCRIPT_MIME
            if parent:
                meta["parents"] = [parent]
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" + json.dumps(meta)
                + f"\r\n--{boundary}\r\nContent-Type: {TRANSCRIPT_MIME}; charset=UTF-8\r\n\r\n").encode() \
            + text.encode("utf-8") + f"\r\n--{boundary}--\r\n".encode()
        q = "uploadType=multipart&supportsAllDrives=true&fields=id,webViewLink,driveId"
        url = f"{UPLOAD}/{file_id}?{q}" if file_id else f"{UPLOAD}?{q}"
        st, _, b = self.call("PATCH" if file_id else "POST", url, body, f"multipart/related; boundary={boundary}")
        o = _json(b)
        if st == 200 and o.get("id"):
            return self._sent(o)
        if not file_id and st in (403, 404):
            raise FolderGone()
        raise Offline() if st == 0 else DriveError(st, _message(o))

    def send(self, path: Path, name: str, mime: str, parent: str) -> dict:
        """Resumable upload in 8 MB pieces; returns {id, link, driveId}."""
        total = path.stat().st_size if path.exists() else 0
        if total <= 0:
            raise DriveError(0, "no_file")
        url = UPLOAD + "?uploadType=resumable&supportsAllDrives=true&fields=id,webViewLink,driveId"
        st, hd, b = self.call("POST", url, json.dumps({"name": name, "parents": [parent], "mimeType": mime}).encode(),
                              "application/json; charset=UTF-8",
                              {"X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(total)})
        session = hd.get("location")
        if st != 200 or not session:
            if st == 404:
                raise FolderGone()
            raise Offline() if st == 0 else DriveError(st, _message(_json(b)))
        offset, retries = 0, 0
        while True:
            self.say({"progress": {"done": offset // 1_000_000, "total": total // 1_000_000}})
            with open(path, "rb") as f:
                f.seek(offset)
                piece = f.read(CHUNK)
            rng = f"bytes {offset}-{offset + len(piece) - 1}/{total}"
            st, hd, b = self.http("PUT", session, {"Authorization": f"Bearer {self.token()}", "Content-Range": rng}, piece)
            if st in (200, 201):
                o = _json(b)
                if not o.get("id"):
                    raise DriveError(st, "no id")
                return self._sent(o)
            if st == 308:
                offset = confirmed(hd.get("range")) or 0       # no Range: Google kept nothing yet
                retries = 0
                continue
            if st == 401:
                self.token(fresh=True)
            if not (st == 0 or st >= 500 or st in (401, 429)) or retries >= RETRIES:
                raise Offline() if st == 0 else DriveError(st, _message(_json(b)))
            retries += 1
            self.sleep(2.0 ** retries)
            st2, hd2, _ = self.http("PUT", session, {"Authorization": f"Bearer {self.token()}",
                                                     "Content-Range": f"bytes */{total}"}, b"")
            if st2 == 308:
                offset = confirmed(hd2.get("range")) or 0


# ---------------------------------------------------------------- the jobs

def pick_account(settings: dict, accounts: List[dict]) -> Optional[dict]:
    """The account Settings name, else the first one that allowed Drive (drive.file) and has a token."""
    ok = [a for a in accounts if DRIVE_FILE in (a.get("scopes") or []) and a.get("refresh_token")]
    want = (settings.get("driveAccount") or "").lower()
    return next((a for a in ok if a.get("email", "").lower() == want), None) or (ok[0] if ok else None)


def _drive_for(client: dict, acc: dict, http: Http, sleep, say, post) -> Drive:
    return Drive(lambda: gcal.access_token(client, acc["refresh_token"], post=post), http=http, sleep=sleep, say=say)


def _header(md: Path, meta: dict) -> Tuple[str, datetime, Optional[int], str, List[str]]:
    h = callinfo.header(md)
    title = meta.get("title") or h.get("title") or md.stem
    start = None
    parts = [p for p in meta.get("parts") or [] if isinstance(p, dict)]
    if parts:
        start = _start(parts[0].get("started", ""))
    if not start:
        try:
            start = datetime.fromisoformat(h.get("start", ""))
        except ValueError:
            start = datetime.fromtimestamp(md.stat().st_mtime, timezone.utc)
    secs = sum(float(p.get("seconds") or 0) for p in parts)
    minutes = int(round(secs / 60)) if secs else None
    try:
        text = transcript_source(md).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    who: List[str] = []
    for _, w, _ in lines(text):
        if w not in who:
            who.append(w)
    return title, start, minutes, meta.get("project") or h.get("project") or "", who[:30]


def sync_transcript(md: Path, drive: Drive, store: dict, email: str, create: bool) -> dict:
    """The call's transcript in Drive: made when `create`, else only updated when it is there and changed."""
    dm = load_drive_meta(md)
    if not dm.get("fileID") and not create:
        return {"ok": True, "skipped": True}
    meta = recording.load_meta(str(md))
    title, start, minutes, project, who = _header(md, meta)
    try:
        text = render(title, start, minutes, project, who, transcript_source(md).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {"ok": False, "error": "no_transcript"}
    h = fnv(text)
    name = transcript_name(title, start)
    if dm.get("fileID") and dm.get("hash") == h and dm.get("name") == name:
        return {"ok": True, "link": dm.get("link", ""), "same": True}
    try:
        folder = dm.get("folderID") or drive.folder_id(store, email, project or "Calls")
        try:
            sent = drive.send_small(text, name, dm.get("fileID") or None, folder)
        except DriveError as e:
            if not dm.get("fileID") or e.status != 404:
                raise
            folder = drive.folder_id(store, email, project or "Calls")      # the old copy is gone: a new one
            sent = drive.send_small(text, name, None, folder)
    except FolderGone:
        save_drive_meta(md, {**dm, "error": FOLDER_GONE})
        return {"ok": False, "error": FOLDER_GONE}
    except Offline:
        return {"ok": False, "error": "offline"}
    except DriveError as e:
        save_drive_meta(md, {**dm, "error": str(e)[:300]})
        return {"ok": False, "error": "drive", "status": e.status}
    save_drive_meta(md, {**dm, "fileID": sent["id"], "link": sent["link"], "name": name, "folderID": folder,
                         "kind": kind(sent["driveId"]), "account": email, "hash": h, "error": ""})
    return {"ok": True, "link": sent["link"]}


def upload(data, md: Path, client: dict, accounts: List[dict], http: Http = _http, sleep=time.sleep,
           say=lambda o: None, post=gcal._post) -> dict:
    s = recording.load(data)
    acc = pick_account(s, accounts)
    if not acc:
        return {"ok": False, "error": "no_account"}
    email = acc["email"].lower()
    drive = _drive_for(client, acc, http, sleep, say, post)
    store = load_store(data)
    meta = recording.load_meta(str(md))
    mode = s.get("transcriptDrive", "off")
    out: dict = {"ok": True, "account": email}
    try:
        todo = not_uploaded(meta)
        for part in todo:
            path = recording.folder(str(md)) / os.path.basename(str(part.get("file", "")))
            if not path.exists():
                continue
            project = meta.get("project") or "Calls"
            try:
                folder = drive.folder_id(store, email, project)
                sent = drive.send(path, part_name(meta.get("title", ""), part, meta.get("parts") or []),
                                  "audio/mp4" if part.get("kind") == "audio" else "video/mp4", folder)
            except FolderGone:
                update_meta(md, lambda m: mark_error(m, part["file"], FOLDER_GONE))
                return {"ok": False, "error": FOLDER_GONE, "account": email}
            except Offline:
                return {"ok": False, "error": "offline", "account": email}
            except DriveError as e:
                update_meta(md, lambda m: mark_error(m, part["file"], str(e)))
                return {"ok": False, "error": "drive", "status": e.status, "account": email}
            update_meta(md, lambda m: stamp(m, part["file"], sent, email, folder))
            out["link"] = sent["link"]
        if not out.get("link"):
            done = [p for p in recording.load_meta(str(md)).get("parts") or [] if isinstance(p, dict) and p.get("driveLink")]
            if done:
                out["link"] = done[-1]["driveLink"]
        if mode != "off" and (todo or mode == "every_call" or load_drive_meta(md).get("fileID")):
            t = sync_transcript(md, drive, store, email, create=True)
            out["transcript_link"] = t.get("link", "")
            if not t.get("ok"):
                out["transcript_error"] = t.get("error")
    except gcal.GoogleError as e:
        return {"ok": False, "error": "reconnect" if e.kind == "invalid_grant" else "token", "account": email}
    finally:
        save_store(data, store)
    return out


def recreate(data, md: Path, client: dict, accounts: List[dict], http: Http = _http, sleep=time.sleep,
             say=lambda o: None, post=gcal._post) -> dict:
    """Create a new folder: forget only the saved folders Drive says are gone, clear the parts' folder_unavailable,
    then upload again. A folder that is only out of reach for now is kept."""
    acc = pick_account(recording.load(data), accounts)
    if not acc:
        return {"ok": False, "error": "no_account"}
    store = load_store(data)
    meta = recording.load_meta(str(md))
    try:
        _drive_for(client, acc, http, sleep, say, post).forget_gone(store, acc["email"], meta.get("project") or "Calls")
    except gcal.GoogleError:
        return {"ok": False, "error": "token"}
    save_store(data, store)

    def clear(m):
        hit = False
        for p in m.get("parts") or []:
            if isinstance(p, dict) and p.get("driveError") == FOLDER_GONE:
                p["driveError"] = ""
                hit = True
        return hit
    update_meta(md, clear)
    dm = load_drive_meta(md)
    if dm.get("error") == FOLDER_GONE:
        save_drive_meta(md, {**dm, "error": "", "folderID": "", "fileID": ""})
    return upload(data, md, client, accounts, http=http, sleep=sleep, say=say, post=post)


def roots(data, client: dict, accounts: List[dict], http: Http = _http, post=gcal._post) -> dict:
    """Settings: each Drive account's Pacenote folder as Drive answers now (name, shared drive or not, state)."""
    store = load_store(data)
    out = []
    for a in accounts:
        if DRIVE_FILE not in (a.get("scopes") or []):
            continue
        email = a.get("email", "").lower()
        r = account_of(store, email).get("root")
        row = {"email": email, "name": (r or {}).get("name", ""), "kind": kind((r or {}).get("driveId")),
               "state": "none" if not r else "retry"}
        if r and a.get("refresh_token"):
            try:
                st, info = _drive_for(client, a, http, time.sleep, lambda o: None, post).check(r["id"])
                row["state"] = st
                if st == "ok":
                    row["name"], row["kind"] = info.get("name") or r["name"], kind(info.get("driveId"))
                    row["link"] = f"https://drive.google.com/drive/folders/{r['id']}"
            except gcal.GoogleError:
                row["state"] = "retry"
        out.append(row)
    return {"ok": True, "accounts": out}


def view(md: Path) -> dict:
    """The call page's Drive line from the files only: each part's copy, the errors, the transcript's copy."""
    meta = recording.load_meta(str(md))
    parts = [{"file": p.get("file", ""), "link": p.get("driveLink", ""), "error": p.get("driveError", ""),
              "kind": p.get("driveKind", "")}
             for p in meta.get("parts") or [] if isinstance(p, dict) and float(p.get("seconds") or 0) > 0]
    dm = load_drive_meta(md)
    gone = any(p["error"] == FOLDER_GONE for p in parts) or dm.get("error") == FOLDER_GONE
    return {"ok": True, "parts": parts, "pending": sum(1 for p in parts if not p["link"]),
            "link": next((p["link"] for p in reversed(parts) if p["link"]), ""),
            "transcript_link": dm.get("link", ""), "folder_gone": gone,
            "error": next((p["error"] for p in parts if p["error"] and p["error"] != FOLDER_GONE), dm.get("error", "")
                          if dm.get("error") != FOLDER_GONE else "")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.gdrive")
    ap.add_argument("cmd", choices=["upload", "transcript", "recreate", "root", "reset", "view"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--transcript")
    ap.add_argument("--email")
    ap.add_argument("--create", action="store_true")
    a = ap.parse_args(argv)

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)

    md = Path(a.transcript) if a.transcript else None
    if a.cmd in ("upload", "transcript", "recreate", "view") and (not md or not md.exists()):
        say({"ok": False, "error": "no_transcript"})
        return 2
    if a.cmd == "view":
        say(view(md))
        return 0
    if a.cmd == "reset":
        s = load_store(a.data)
        reset(s, a.email or "")
        save_store(a.data, s)
        say({"ok": True})
        return 0
    req = json.loads(sys.stdin.read() or "{}")
    client, accounts = req.get("client") or {}, [x for x in req.get("accounts") or [] if isinstance(x, dict)]
    if not client.get("client_id"):
        say({"ok": False, "error": "no_client"})
        return 2
    if a.cmd == "root":
        say(roots(a.data, client, accounts))
        return 0
    if a.cmd == "upload":
        say(upload(a.data, md, client, accounts, say=say))
        return 0
    if a.cmd == "recreate":
        say(recreate(a.data, md, client, accounts, say=say))
        return 0
    acc = pick_account(recording.load(a.data), accounts)
    if not acc:
        say({"ok": False, "error": "no_account"})
        return 0
    store = load_store(a.data)
    try:
        say(sync_transcript(md, _drive_for(client, acc, _http, time.sleep, say, gcal._post), store, acc["email"].lower(),
                            a.create))
    except gcal.GoogleError:
        say({"ok": False, "error": "token"})
    finally:
        save_store(a.data, store)
    return 0


if __name__ == "__main__":
    sys.exit(main())
