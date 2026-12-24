#!/usr/bin/env python3
"""PB-368: a read-only report of the files that stay on the Pacenote server after their call was deleted.

Before PB-361 "Delete everywhere" left the server copy of some calls behind. This tool tells the signed-in person how
much is left, per server project. It changes nothing: every request is a GET (one function, method fixed, no body, no
redirect), and there is no delete option.

Usage (the access token comes from an environment variable, named by --token-env, never from the command line):
    python tools/deleted_calls_left.py --server https://<server> [--token-env PACENOTE_ACCESS_TOKEN]
        [--local <local_slug>=<project folder> ...]

What counts as deleted (proof): for a call id on an object, `GET /v1/calls/{id}[?org_id=]` answers 410 (the contract's
"existed and is not served any more"), or the id is in a `deleted` list of `GET /v1/sync[?org_id=]` and the call answers 404 (a
call answered with 200 is live). Anything else (404, 403, a throttle, a server error, a network error, a missing or malformed call id)
is "not sure", never "left over". Absence from sync proves nothing.

A call is told by its file names, not by its folder: two calls of one day with one slug share a folder. The group of an
object is (owner, `<date>-<hhmm>-<slug>` read from its file name under `live/`; a prep file is its own group). Not every
file of a call carries a call id (a brief, a sheet or an archive does not), so a group is left over only when exactly one
call id is on its objects and that call is proved deleted. No id, several ids, an unproved id, a name under `live/` that
does not parse, or another owner: "not sure". Only paths outside `live/` with no call id are project files, counted apart.

Counted: objects of state `confirmed` or `pending_verification`. Files are distinct `rel_path` (a path-less object
counts as one file by its id), revisions are objects, bytes their sum. A project whose listing fails is "not read".
"Came back": a left-over file whose path exists in the local project folder given with --local (the folder of the
project whose slug equals the server project's `local_slug`); without --local the answer is "unknown", not 0.

Output: counts and 8-character id prefixes only. No project name, slug, title, path, folder or server message.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional, Tuple

COUNTED_STATES = ("confirmed", "pending_verification")
PAGE_LIMIT = 200
MAX_PAGES = 1000
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

Http = Callable[[str, Dict[str, str]], Tuple[int, bytes]]     # (url, headers) -> (status, body); always a GET


class SignInAgain(Exception):
    """The server answered 401: the access token is missing or expired."""


class ListingFailed(Exception):
    """A page of a listing could not be read: a partial count is never reported."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):    # noqa: D401 - urllib hook
        return None


def urllib_http(timeout: float = 30.0) -> Http:
    opener = urllib.request.build_opener(_NoRedirect)

    def send(url: str, headers: Dict[str, str]) -> Tuple[int, bytes]:
        req = urllib.request.Request(url, data=None, method="GET", headers=headers)
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.read(65536)
            except (OSError, ValueError, http.client.HTTPException):
                return e.code, b""
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            return 0, b""

    return send


class ReadOnlyClient:
    """The only door to the network. `_request` refuses every method but the read one before anything is sent."""

    def __init__(self, base: str, token: str, http: Http):
        base = (base or "").strip().rstrip("/")
        if not (re.match(r"^https://[^/]+$", base) or re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", base)):
            raise ValueError("the server must be an https address (or localhost)")
        self._base, self._token, self._http = base, token, http

    def __repr__(self) -> str:                                            # never the token
        return "ReadOnlyClient(<base>)"

    def _request(self, method: str, path: str) -> Tuple[int, Any]:
        if method != "GET":
            raise ValueError("this tool only reads")
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/json",
                   "Pacenote-Problems": "2", "User-Agent": "Pacenote-deleted-calls-report"}
        code, body = self._http(self._base + path, headers)
        if code == 401:
            raise SignInAgain()
        try:
            data = json.loads(body.decode("utf-8")) if body else None
        except (UnicodeDecodeError, ValueError):
            data = None
        return code, data

    def get(self, path: str) -> Tuple[int, Any]:
        return self._request("GET", path)


def org_query(org_id: str) -> str:
    return "?org_id=" + org_id if _UUID.match(org_id or "") else ""


def _items(data: Any) -> Optional[list]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return None


# ---------------------------------------------------------------- reading the server

def account_orgs(client: ReadOnlyClient) -> Tuple[List[str], int]:
    """(organization ids of /v1/me, the personal workspace first as "" = no org_id; organizations with an unusable id).
    Raises ListingFailed."""
    code, me = client.get("/v1/me")
    if code != 200 or not isinstance(me, dict):
        raise ListingFailed()
    orgs, bad = [""], 0
    for g in me.get("organizations") or []:
        if not isinstance(g, dict) or g.get("kind") == "personal":
            continue
        if isinstance(g.get("id"), str) and _UUID.match(g["id"]):
            orgs.append(g["id"])
        else:
            bad += 1
    return orgs, bad


def server_projects(client: ReadOnlyClient, org_id: str) -> List[dict]:
    code, data = client.get("/v1/projects" + org_query(org_id))
    rows = _items(data) if code == 200 else None
    if rows is None:
        raise ListingFailed()
    return [p for p in rows if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]]


def project_objects(client: ReadOnlyClient, project_id: str) -> List[dict]:
    """Every object of a project, every revision (current_only=false), every page. Any failed page raises."""
    items: List[dict] = []
    cursor = ""
    for _ in range(MAX_PAGES):
        q = {"project_id": project_id, "current_only": "false", "limit": str(PAGE_LIMIT)}
        if cursor:
            q["cursor"] = cursor
        code, data = client.get("/v1/objects?" + urllib.parse.urlencode(q))
        if code != 200 or not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ListingFailed()
        items += [o for o in data["items"] if isinstance(o, dict)]
        nxt = data.get("next_cursor")
        if not nxt:
            return items
        if not isinstance(nxt, str) or nxt == cursor:
            raise ListingFailed()
        cursor = nxt
    raise ListingFailed()


def sync_tombstones(client: ReadOnlyClient, org_id: str) -> Optional[set]:
    """Ids in the `deleted` lists of /v1/sync from the start, or None when it cannot be read whole (then only a 410
    proves a deletion)."""
    out: set = set()
    since = ""
    for _ in range(MAX_PAGES):
        parts = []
        if org_query(org_id):
            parts.append("org_id=" + org_id)
        if since:
            parts.append("since=" + urllib.parse.quote(since, safe=""))
        code, data = client.get("/v1/sync" + ("?" + "&".join(parts) if parts else ""))
        if code != 200 or not isinstance(data, dict):
            return None
        out |= {str(x).lower() for x in data.get("deleted") or [] if isinstance(x, str)}
        cur = data.get("cursor")
        if data.get("more") is not True:
            return out
        if not isinstance(cur, str) or not cur or cur == since:
            return None
        since = cur
    return None


def call_verdict(client: ReadOnlyClient, call_id: str, org_id: str, tombstones: Optional[set]) -> str:
    """"deleted" (proved) or "unsure" or "live". Never guesses."""
    code, _ = client.get("/v1/calls/" + urllib.parse.quote(call_id, safe="") + org_query(org_id))
    if code == 410:
        return "deleted"
    if code == 200:
        return "live"
    if tombstones is not None and call_id in tombstones and code == 404:
        return "deleted"                    # the tombstone says so and the call is not served any more
    if code in (0, 408, 429) or code >= 500:
        return "noanswer"                   # a throttled or failed run is not final: run again
    return "unsure"


# ---------------------------------------------------------------- the report

def safe_rel(rel: Any) -> Optional[List[str]]:
    """The parts of a server-supplied relative path, or None for an empty, absolute, drive or `..` path."""
    if not isinstance(rel, str) or not rel.strip() or any(ord(c) < 32 or ord(c) == 127 for c in rel):
        return None
    for flavour in (PurePosixPath(rel), PureWindowsPath(rel)):
        if flavour.is_absolute() or flavour.anchor or flavour.drive or ".." in flavour.parts:
            return None
    parts = [p for p in PurePosixPath(rel.replace("\\", "/")).parts if p not in (".", "")]
    return parts or None


def came_back(root: Optional[str], rel: Any) -> Optional[bool]:
    """True/False: the file exists in the local project folder. None: unknown (no folder, or an unusable path)."""
    parts = safe_rel(rel)
    if not root or parts is None:
        return None
    p = Path(root).joinpath(*parts)
    try:
        return p.is_file() and not os.path.islink(p)
    except OSError:
        return None


def _short(x: Any) -> str:
    return str(x or "")[:8]


_NAME = re.compile(r"^(prep-)?(\d{4}-\d{2}-\d{2})-(\d{4})-([^.]+)\..+$")      # call_layout._NAME, copied: no engine import


def group_key(o: dict, cid: Optional[str]) -> Optional[str]:
    """The group of one object: (owner, call), or None for a project file (outside `live/`, no call id)."""
    owner = str(o.get("owner_id") or "").lower() + "|"
    parts = safe_rel(o.get("rel_path"))
    if parts and parts[0] != "live":
        return owner + "c:" + cid if cid else None
    if parts and parts[0] == "live":
        m = _NAME.match(parts[-1])
        if m:
            return owner + "k:" + (m.group(1) or "") + m.group(2) + "-" + m.group(3) + "-" + m.group(4)
    return owner + ("c:" + cid if cid else "u:" + str(o.get("object_id")))


def _stats(rows: List[dict]) -> Tuple[set, int, int]:
    files = {(o["rel_path"] if isinstance(o.get("rel_path"), str) and o["rel_path"] else "id:" + str(o.get("object_id")))
             for o in rows}
    size = sum(o["bytes"] for o in rows if isinstance(o.get("bytes"), int) and o["bytes"] > 0)
    return files, len(rows), size


def analyze_project(client: ReadOnlyClient, project: dict, org_id: str, tombstones: Optional[set],
                    local_root: Optional[str]) -> dict:
    """The numbers of one server project. Raises ListingFailed (the project is then "not read").

    A call is its folder `live/<folder>/`: not every file of a call carries a call id (the brief, the Meeting Sheet and
    the work archive do not), so objects are grouped by folder. A folder is proved deleted only when exactly one call id
    is on its objects and that call is proved deleted; no id, several ids or an unproved id make the whole folder
    "not sure". Objects outside any call folder are project files and are only counted apart."""
    objs = [o for o in project_objects(client, project["id"]) if o.get("state") in COUNTED_STATES]
    groups: Dict[str, List[dict]] = {}
    project_files: List[dict] = []
    for o in objs:
        cid = o.get("call_id") if isinstance(o.get("call_id"), str) and _UUID.match(o["call_id"]) else None
        key = group_key(o, cid.lower() if cid else None)
        if key is None:
            project_files.append(o)
        else:
            groups.setdefault(key, []).append(o)
    verdicts: Dict[str, str] = {}
    left = {"calls": 0, "files": 0, "revisions": 0, "bytes": 0, "back_files": 0, "back_unknown": 0, "ids": []}
    unsure = {"calls": 0, "files": 0, "revisions": 0, "bytes": 0, "no_call_id_calls": 0, "no_answer_calls": 0}
    left_ids: set = set()
    live_calls = 0
    for key in sorted(groups):
        rows = groups[key]
        ids = {o["call_id"].lower() for o in rows if isinstance(o.get("call_id"), str) and _UUID.match(o["call_id"])}
        cid = next(iter(ids)) if len(ids) == 1 else ""
        if cid:
            if cid not in verdicts:
                verdicts[cid] = call_verdict(client, cid, org_id, tombstones)
            v = verdicts[cid]
        else:
            v = "unsure"
        if v == "live":
            live_calls += 1
            continue
        files, revs, size = _stats(rows)
        if v == "deleted":
            left_ids.add(cid)
            left["files"] += len(files)
            left["revisions"] += revs
            left["bytes"] += size
            for f in files:
                r = None if f.startswith("id:") else came_back(local_root, f)
                if r is None:
                    left["back_unknown"] += 1
                elif r:
                    left["back_files"] += 1
        else:
            unsure["calls"] += 1
            unsure["files"] += len(files)
            unsure["revisions"] += revs
            unsure["bytes"] += size
            unsure["no_call_id_calls"] += 0 if ids else 1
            unsure["no_answer_calls"] += 1 if v == "noanswer" else 0
    left["calls"] = len(left_ids)
    left["ids"] = sorted(_short(c) for c in left_ids)
    left["local_checked"] = bool(local_root)
    pf, pr, pb = _stats(project_files)
    return {"id": _short(project["id"]), "left": left, "not_sure": unsure, "live_calls": live_calls,
            "not_call_files": {"files": len(pf) if project_files else 0, "revisions": pr, "bytes": pb}}


def build_report(client: ReadOnlyClient, local: Dict[str, str]) -> dict:
    projects: List[dict] = []
    seen: set = set()
    matched: set = set()
    tomb_cache: Dict[str, Optional[set]] = {}
    orgs, not_read = account_orgs(client)
    for org_id in orgs[1:] + orgs[:1]:               # organizations first, the personal workspace last
        try:
            rows = server_projects(client, org_id)
        except ListingFailed:
            not_read += 1
            continue
        for p in rows:
            if p["id"] in seen:                 # the same project is never counted twice
                continue
            seen.add(p["id"])
            slug = p.get("local_slug") if isinstance(p.get("local_slug"), str) else ""
            own = p.get("org_id") if isinstance(p.get("org_id"), str) and _UUID.match(p["org_id"]) else org_id
            if own not in tomb_cache:
                tomb_cache[own] = sync_tombstones(client, own)
            if slug in local:
                matched.add(slug)
            try:
                projects.append(analyze_project(client, p, own, tomb_cache[own], local.get(slug)))
            except ListingFailed:
                projects.append({"id": _short(p["id"]), "not_read": True})
    return {"projects": projects, "workspaces_not_read": not_read, "local_unmatched": len(set(local) - matched)}


def render(report: dict) -> str:
    out = ["Deleted calls left on the server (read only, nothing was changed)"]
    for p in report["projects"]:
        if p.get("not_read"):
            out.append("project {}: not read (a page of the listing failed; no partial count)".format(p["id"]))
            continue
        L, U = p["left"], p["not_sure"]
        back = ("{} files came back to the local folder, {} not checked".format(L["back_files"], L["back_unknown"])
                if L["local_checked"] else "came back to the local folder: unknown (no --local folder)")
        out.append("project {}: left over: {} calls, {} files, {} revisions, {} bytes; {}".format(
            p["id"], L["calls"], L["files"], L["revisions"], L["bytes"], back))
        if L["ids"]:
            out.append("  left-over call ids: " + ", ".join(L["ids"]))
        out.append("  not sure: {} calls ({} with no call id, {} with no answer from the server: run again), "
                   "{} files, {} revisions, {} bytes".format(U["calls"], U["no_call_id_calls"], U["no_answer_calls"],
                                                             U["files"], U["revisions"], U["bytes"]))
        N = p["not_call_files"]
        out.append("  not call files (project files, not judged): {} files, {} revisions, {} bytes".format(
            N["files"], N["revisions"], N["bytes"]))
    if report.get("local_unmatched"):
        out.append("{} --local folder(s) matched no server project".format(report["local_unmatched"]))
    if report["workspaces_not_read"]:
        out.append("{} workspace(s) not read".format(report["workspaces_not_read"]))
    if not report["projects"] and not report["workspaces_not_read"]:
        out.append("no server projects")
    return "\n".join(out) + "\n"


def parse_local(pairs: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for s in pairs:
        slug, sep, folder = s.partition("=")
        if sep and slug and folder:
            out[slug] = folder
    return out


def main(argv=None, http: Optional[Http] = None, environ=None) -> int:
    env = os.environ if environ is None else environ
    ap = argparse.ArgumentParser(description="Read-only report of server files left by deleted calls (PB-368)")
    ap.add_argument("--server", required=True, help="the Pacenote server address (https)")
    ap.add_argument("--token-env", default="PACENOTE_ACCESS_TOKEN", help="name of the variable that holds the access token")
    ap.add_argument("--local", action="append", default=[], metavar="SLUG=FOLDER",
                    help="a local project folder, to count the files that came back (repeatable)")
    a = ap.parse_args(argv)
    token = env.get(a.token_env, "")
    if not token:
        print("No access token in the variable named by --token-env.", file=sys.stderr)
        return 2
    try:
        client = ReadOnlyClient(a.server, token, http or urllib_http())
    except ValueError:
        print("The server must be an https address.", file=sys.stderr)
        return 2
    try:
        report = build_report(client, parse_local(a.local))
    except SignInAgain:
        print("Sign in again: the access token was refused.", file=sys.stderr)
        return 3
    except ListingFailed:
        print("The account could not be read.", file=sys.stderr)
        return 4
    sys.stdout.write(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
