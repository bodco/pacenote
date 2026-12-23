"""What was changed on the phone or by a colleague comes back to this computer (PB-321, PB-323, PB-325; parity C10): the
Mac's CallPullCore.swift and the pull of CallSyncService.swift.

GET /v1/sync of every organization the person is in, the personal workspace included, from where the last pull stopped.
My calls in it that are on this computer are read again, and an item whose rev is newer than the one last seen is taken:
a task into the commitments register (done, dropped, open, text, owner, due day), a decision or a risk into the call's
lists as an edit of the call page; its status stays in <stem>.sync.json and goes back with the next send. The notes added
on the phone go into the call's notes (phone_notes). The server's newer item wins, as on the Mac. The cursor of an
organization moves only when every page was read and every call of it was taken, so a call missed now comes again.

  python -m livetips_m0.call_pull --api <server> --app-version <v>
    stdin {"session", "lang", "in_work": [transcripts whose notes are being written], "sx3", "me_label", "my_name"}
    -> {"ok", "merged", "files": [transcripts changed], "error"?, "session"?, "ended"?}

Files in <data>, as the Mac's: server-sync-cursors.json {"<email>|<org id>": cursor}, server-sync-phone-pending.json
{"<call id>": "<org id or empty>"}, my calls that changed while they were not here or had no notes yet.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import call_layout, call_lists, call_page_edit, callinfo, commitments, gmeet, phone_notes, register_view, shell_access
from . import call_sync as S

CURSORS = "server-sync-cursors.json"
PENDING = "server-sync-phone-pending.json"
CAP = 200
PAGES = 20
SWEEP_DAYS, SWEEP_QUIET_S = 30, 180
CALL_MD = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-.+\.md$")
NOT_CALLS = (".notes.md", ".brief.md", ".named.md", ".agenda.md", ".meet.md")
THEM = {"en": "Them", "uk": "Вони"}             # app/Resources/i18n: callEdit.them


# MARK: the rules (CallPullCore.swift)

def _s(v) -> str:
    return v if isinstance(v, str) else ""


def _int(v) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def sync_page(o) -> Optional[dict]:
    if not isinstance(o, dict) or not isinstance(o.get("cursor"), str):
        return None
    rows = o.get("changed") if isinstance(o.get("changed"), list) else []
    gone = o.get("deleted") if isinstance(o.get("deleted"), list) else []
    return {"changed": [{"id": c["id"].lower(), "owner": _s(c.get("owner_id")).lower()}
                        for c in rows if isinstance(c, dict) and isinstance(c.get("id"), str)],
            "deleted": [x.lower() for x in gone if isinstance(x, str)], "cursor": o["cursor"], "more": o.get("more") is True}


def sync_path(org: str, cursor: str) -> str:
    q = [x for x in (S.org_query(org).lstrip("?"), "since=" + urllib.parse.quote(cursor, safe="-_.~") if cursor else "") if x]
    return "/v1/sync" + ("?" + "&".join(q) if q else "")


def targets(me: dict) -> List[Tuple[str, str]]:
    """(cursor key, organization to ask in): "" asks in the personal workspace, as every send does."""
    out = [(g["id"], "" if g["kind"] == "personal" else g["id"]) for g in me["orgs"]]
    return out if any(g["kind"] == "personal" for g in me["orgs"]) else out + [("", "")]


def remote_items(call: dict, part: str) -> List[dict]:
    out = []
    for i in call.get(part) if isinstance(call.get(part), list) else []:
        if isinstance(i, dict) and isinstance(i.get("id"), str) and _int(i.get("rev")) is not None:
            out.append({"id": i["id"].lower(), "rev": i["rev"], "status": _s(i.get("status")), "text": _s(i.get("text")),
                        "assignee": _s(i.get("assignee")).strip(), "due": _s(i.get("due_date"))[:10],
                        "owner": _s(i.get("owner_user_id")).lower()})
    return out


def newer(remote: List[dict], part: str, state: dict) -> List[dict]:
    """Items this computer knows by id whose server rev is newer than the one it last saw."""
    refs = state["items"].get(part) or {}
    keys = {_s(r.get("id")).lower(): k for k, r in reversed(list(refs.items()))}
    return [{"part": part, "key": keys[r["id"]], "item": r} for r in remote
            if r["id"] in keys and r["rev"] > (_int(refs[keys[r["id"]]].get("rev")) or 0)]


def new_text(c: dict) -> Optional[str]:
    """The server's text, cleaned as the lists clean theirs, when it is not the one held under the item's key."""
    t = call_lists.plain(c["item"]["text"])
    k = S.item_key(t)
    if not k or k == c["key"] or re.fullmatch(re.escape(k) + r"#[0-9]+", c["key"]):
        return None
    return t


def keyed(texts: Iterable[str]) -> List[str]:
    """The keys of the texts as call_sync.with_ids makes them ("#2" for the same text twice)."""
    seen: Dict[str, int] = {}
    out = []
    for t in texts:
        base = S.item_key(t)
        seen[base] = seen.get(base, 0) + 1
        out.append(base + "#{}".format(seen[base]) if seen[base] > 1 else base)
    return out


def given_to_me(r: dict, uid: str, names: Iterable[str]) -> bool:
    mine = {n.strip().lower() for n in names if n.strip()}
    return bool(uid) and r["owner"] == uid.lower() or r["assignee"].lower() in mine


def adopt(changes: List[dict], uid: str, names: List[str], cids: Dict[str, str], state: dict) -> None:
    """The newer revs into the state; an item with a new text moves to its new key and keeps its id."""
    for c in changes:
        items, r = state["items"].get(c["part"]) or {}, c["item"]
        ref = items.get(c["key"])
        if ref is None:
            continue
        ref["rev"] = r["rev"]
        if cids.get(c["key"]) and c["part"] == "tasks":
            ref["cid"] = cids[c["key"]]
        k, v = ("assignee", r["assignee"] if given_to_me(r, uid, names) else "") if c["part"] == "tasks" else ("status", r["status"])
        if v:
            ref[k] = v
        else:
            ref.pop(k, None)
        t = new_text(c)
        if t is None:
            continue
        del items[c["key"]]
        base = key = S.item_key(t)
        n = 1
        while key in items:
            n += 1
            key = base + "#{}".format(n)
        items[key] = ref


def task_events(c: dict, r: dict, uid: str, names: List[str], at: str) -> List[dict]:
    """The register events that bring one item to the server's status, text, owner and due day."""
    ev, st = [], c.get("status")
    if r["status"] == "done" and st != "done":
        ev.append({"op": "done", "id": c["id"], "at": at, "source": "server"})
    elif r["status"] == "dropped" and st != "dropped":
        ev.append({"op": "drop", "id": c["id"], "at": at})
    elif r["status"] == "open" and st not in commitments.LIVE:      # a proposal is open for the server
        ev.append({"op": "reopen", "id": c["id"], "at": at})
    edit: Dict[str, Any] = {}
    text = call_lists.plain(r["text"])
    if text and S.item_key(text) != S.item_key(_s(c.get("text"))):
        edit["text"] = text[:2000]
    owner = _s(c.get("owner")).strip()
    mine = owner.lower() in ("", "me")
    if given_to_me(r, uid, names):
        if not mine:
            edit["owner"] = "me"
    elif r["assignee"] and (mine or owner.lower() != r["assignee"].lower()):
        edit["owner"] = r["assignee"]
    day = S.due_date(_s(c.get("due")), S._created_day(c))
    local = day.isoformat() if day else ""
    if r["due"] != local:
        edit["due"] = r["due"]
    if edit:
        ev.append(dict(edit, op="edit", id=c["id"], at=at))
    return ev


def adopt_all(tasks: List[dict], project: str, title: str, call: str, them: str, at: str) -> List[dict]:
    """A call whose tasks still come from its notes takes them into the register first, so a change has an item to land on."""
    seen: Set[str] = set()
    out = []
    for k in tasks:
        text = _s(k.get("text")).strip()
        if not text or call_lists.is_nothing(text):
            continue
        who = _s(k.get("owner")).strip()
        mine = k["mine"] if isinstance(k.get("mine"), bool) else not who
        owner = "me" if mine else who or them
        cid = commitments.make_id(call, owner, text)
        if cid in seen:
            continue
        seen.add(cid)
        out.append({"op": "add", "id": cid, "text": text[:2000], "owner": owner, "project": project,
                    "series": commitments.series_key(project, title), "call": os.path.basename(call), "t": _s(k.get("t")),
                    "created": at, "due": _s(k.get("due")), "by": "sync"})
    return out


# MARK: one call

def _title(t: str) -> str:
    try:
        return callinfo.header(Path(t)).get("title") or Path(t).stem
    except (OSError, ValueError):
        return Path(t).stem


def apply_tasks(changes: List[dict], t: str, slug: str, uid: str, names: List[str], lang: str) -> Optional[Dict[str, str]]:
    """The register takes the changes; the register id of every one that found its item, by key. None when a register
    cannot be written now (the read-only copy of a project on the server, M3): it takes none, so those items keep their old rev and the server's values stay the newer ones."""
    live, at = call_layout.live_folder(t), commitments.now_iso()
    lists = call_lists.read(Path(t))
    try:
        reg = S.register_items(t)
        if not reg:
            commitments.append(live, adopt_all(lists["tasks"], slug, _title(t), t, THEM["uk" if lang == "uk" else "en"], at))
            reg = S.register_items(t)
        rows = S.tasks(reg, lists, "")
        cids = {k: r["_cid"] for k, r in zip(keyed(r["text"] for r in rows), rows) if r.get("_cid")}
        items = {c["id"]: c for c in reg}
        events: Dict[str, List[dict]] = {}
        landed: Dict[str, str] = {}
        for ch in changes:
            c = items.get(cids.get(ch["key"], ""))
            if c is not None:
                landed[ch["key"]] = c["id"]
                ev = task_events(c, ch["item"], uid, names, at)
                if ev:
                    events[c["id"]] = ev
        if events:      # every copy of an item keeps its history, as a tick in the window (register_view.act)
            registers = register_view.registers(live)
            if any(f.exists() and not os.access(f, os.W_OK) for f in map(commitments.path_for, registers)):
                return None                         # none of the copies, not only some of them
            for f in registers:
                held = {x for i in commitments.load(f) for x in [i["id"], *(i.get("ids") or [])]}
                ev = [e for cid, es in events.items() if cid in held for e in es]
                if ev:
                    commitments.append(f, ev)
        return landed
    except OSError:
        return None


def apply_lists(changes: List[dict], t: str, held: Optional[List[str]] = None) -> Set[Tuple[str, str]]:
    """A decision or risk edited on the phone goes into the call's lists; (part, key) of what was written. One not found
    (edited or removed here meanwhile) writes nothing."""
    done: Set[Tuple[str, str]] = set()
    lists = call_lists.read(Path(t))
    for part in ("decisions", "risks"):
        want = {c["key"]: new_text(c) for c in changes if c["part"] == part and new_text(c)}
        rows = [{"text": i["text"], "by": i.get("by") or ""} for i in lists["decision_items" if part == "decisions" else "risk_items"]]
        hit = []
        for key, r in zip(keyed(r["text"] for r in rows), rows):
            if key in want:
                r["text"] = want[key]
                hit.append((part, key))
        if hit:
            try:
                call_page_edit.save(Path(t), part, rows)
                done.update(hit)
            except OSError:
                if held is not None:
                    held.append(t)
            except ValueError:
                pass
    return done


def merge(api: "S.Api", t: str, org: str, me: dict, slug: str = "", names: Iterable[str] = (), lang: str = "en",
          held: Optional[List[str]] = None) -> Optional[int]:
    """Reads one of my calls again and takes the newer items: how many, None to try again later. The caller holds the
    call's lock (call_sync.call_lock). `held` gets the call when a file here could not take a change now."""
    path = S.state_path(t)
    kind, started, _ = S.read_state(path)
    if kind == "failed":
        return None
    if kind == "missing" or not started["callID"]:
        return 0
    code, d = api.call("GET", "/v1/calls/{}{}".format(started["callID"], S.org_query(org)))
    if code in (404, 410):
        return 0                                    # gone: the next send says so
    call = S._json_obj(d) if code == 200 else None
    if not call:
        return None
    kind, st, _ = S.read_state(path)
    if kind == "failed":
        return None
    if kind == "missing" or not os.path.exists(t) or st["callID"] != started["callID"]:
        return 0                                    # deleted here while it was read: nothing is made again
    changes = [c for part in S.ITEM_PARTS for c in newer(remote_items(call, part), part, st)]
    if not changes:
        return 0
    started = json.loads(json.dumps(st))
    uid, mine = me["user_id"], [me["name"], *names]
    tasks = [c for c in changes if c["part"] == "tasks"]
    cids = apply_tasks(tasks, t, slug, uid, mine, lang) if tasks else {}
    if cids is None:
        cids = {}
        if held is not None:
            held.append(t)
    written = apply_lists(changes, t, held)
    landed = [c for c in changes if (c["key"] in cids if c["part"] == "tasks"
                                     else new_text(c) is None or (c["part"], c["key"]) in written)]
    if not landed:
        return 0
    adopt(landed, uid, mine, cids, st)
    saved, _ = S.commit(st, path, started)
    return len(landed) if saved is not None else None


# MARK: the pull

def _read_map(p: Path) -> Dict[str, str]:
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in o.items() if isinstance(v, str)} if isinstance(o, dict) else {}


def _write_map(p: Path, m: Dict[str, str]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    phone_notes.write_text(p, json.dumps(m, indent=2, sort_keys=True))


def _workspaces(data: Path) -> List[Tuple[Path, dict]]:
    """The temporary folders of the projects kept only on the server (M2, workspace_m2 of parity G8). A call whose files
    have left this computer has no transcript there, so nothing is written for it: its id waits until it is opened."""
    try:
        from . import workspace_m2
    except ImportError:                 # a build without M2
        return []
    return [(Path(workspace_m2.project_dir(data, p)), p) for p in workspace_m2.m2_projects(data)]


def _transcripts(data: Path) -> Iterable[Tuple[Path, dict]]:
    """Every call's transcript in the projects of this computer, with its project."""
    from . import projects
    roots = [(Path(p["root"]), p) for p in projects.Registry(data).projects if p.get("root")]
    for root, p in roots + _workspaces(data):
        live = root / "live"
        if not live.is_dir():
            continue
        for f in call_layout.files(live):
            if CALL_MD.match(f.name) and not f.name.endswith(NOT_CALLS):
                yield f, p


def sweep_calls(data: Path, now: float, sx3: bool = False) -> List[Tuple[str, dict]]:
    """CallSyncService.sweep: the calls of the last 30 days, newest first. Not the hidden ones, and not one whose
    transcript was written in the last minutes (a call that runs or is being finished sends itself at its end)."""
    from .evidence import app as evidence_app
    try:
        rows = json.loads(evidence_app.hidden_path(Path(data)).read_text(encoding="utf-8")).get("calls")
        hidden = {os.path.basename(_s(r.get("file"))) for r in rows if isinstance(r, dict)} if isinstance(rows, list) else set()
    except (OSError, ValueError, AttributeError):
        hidden = set()
    out = []
    for f, p in _transcripts(data):
        start = S.call_start(str(f))
        if start is None or start <= now - SWEEP_DAYS * 86400 or f.name in hidden or not S.project_syncs(p, sx3):
            continue
        try:
            if now - f.stat().st_mtime < SWEEP_QUIET_S:
                continue
        except OSError:
            continue
        out.append((start, str(f), p))
    return [(t, p) for _, t, p in sorted(out, key=lambda x: (-x[0], x[1]))]


def _sweep(data: Path, api: "S.Api", me: dict, push: dict) -> int:
    """Sends what changed in those calls; one that fails keeps its error in its own record. How many had something to send."""
    n = 0
    for t, p in sweep_calls(data, push["now"], push["sx3"]):
        r = S.sync_call(t, p, api.session, me=me, **push)
        n += bool(r.get("sent"))
        if r.get("session"):
            api.session, api.access = r["session"], None
        if r.get("ended"):
            api.ended, api.session = True, None
            raise S.NotSignedIn()
        if r.get("error") in ("offline", "not_signed_in"):
            raise S.NotSignedIn() if r["error"] == "not_signed_in" else S.Offline("offline")
    return n


def known_calls(data: Path) -> Tuple[Dict[str, Tuple[str, dict]], bool]:
    """The server's call id -> (transcript, project) of every call here that is on the server, and whether a record could
    not be read now (then no cursor moves; a damaged one would hold them forever, so it does not)."""
    out: Dict[str, Tuple[str, dict]] = {}
    unreadable = False
    for f, p in _transcripts(data):
        kind, st, damaged = S.read_state(S.state_path(str(f)))
        if kind == "failed" and not damaged:
            unreadable = True
        if kind == "state" and st["callID"] and not st["removed"] and not st["deletedElsewhere"]:
            out[st["callID"].lower()] = (str(f), p)
    return out, unreadable


def pull(data: Path, session: Optional[dict], server_url: str, http: Optional["S.Http"] = None, app_version: str = "dev",
         lang: str = "en", in_work: Iterable[str] = (), sx3: bool = False, me_label: str = "Me", my_name: str = "",
         device: str = "", now: Optional[float] = None, sweep: bool = False) -> dict:
    """`sweep` (the first pull after the app starts): first the calls of the last 30 days send what changed."""
    data = Path(data)
    if not shell_access.signed(session):
        return {"ok": False, "error": "not_signed_in", "merged": 0, "files": []}
    now = time.time() if now is None else now
    http = http or S.urllib_http()
    try:
        api = S.Api(server_url, session, http, app_version, now)
    except ValueError:
        return {"ok": False, "error": "no_server", "merged": 0, "files": []}
    out: Dict[str, Any] = {"ok": True, "merged": 0, "files": []}
    try:
        code, d = api.call("GET", "/v1/me")
        me = S.parse_me(S._json_obj(d)) if code == 200 else None
        if me is None or not me["user_id"]:
            raise S.ServerError(code, S.problem_text(d, code))
        push = dict(server_url=server_url, http=http, data=data, device=device or S.device_key(data), app_version=app_version,
                    me_label=me_label, my_name=my_name, sx3=sx3, now=now)
        if sweep:
            out["swept"] = _sweep(data, api, me, push)
        if not _pull(data, api, me, out, lang, list(in_work), push):
            out["ok"] = False
            out.setdefault("error", "later")
    except S.NotSignedIn:
        out.update(ok=False, error="not_signed_in")
    except S.Offline as e:
        out.update(ok=False, error=str(e) or "offline")
    except S.ServerError as e:
        out.update(ok=False, error=e.why)
    if api.ended:
        out["ended"] = True
    elif api.session is not None and api.session != session:
        out["session"] = api.session
    return out


def _pull(data: Path, api: "S.Api", me: dict, out: dict, lang: str, in_work: List[str], push: dict) -> bool:
    calls, unreadable = known_calls(data)
    uid, names = me["user_id"].lower(), gmeet.my_names(data)
    cursors, pending = _read_map(data / CURSORS), _read_map(data / PENDING)
    old_cursors, old_pending = dict(cursors), dict(pending)
    email, all_ok = (api.session or {}).get("email") or me["email"], not unreadable
    send: List[str] = []
    try:
        for org_id, org in targets(me):
            key, ids, ok = email + "|" + org_id, [], True
            cursor = cursors.get(key, "")
            for _ in range(PAGES):
                code, d = api.call("GET", sync_path(org, cursor))
                page = sync_page(S._json_obj(d)) if code == 200 else None
                if page is None:
                    ok = False
                    break
                for c in page["changed"]:
                    if S.same_account(c["owner"], uid):
                        if c["id"] in calls:
                            ids.append(c["id"])
                        else:
                            pending[c["id"]] = org
                for x in page["deleted"]:
                    pending.pop(x, None)
                cursor = page["cursor"]
                if not page["more"]:
                    break
            if not ok:
                all_ok = False
                continue
            ids += sorted(x for x, o in pending.items() if o == org and x in calls)
            for cid in dict.fromkeys(ids):
                t, p = calls[cid]
                got = _one(data, api, cid, t, p, org, me, names, lang, in_work, pending, push["device"])
                if got is None:
                    ok = False
                    continue
                n, notes = got
                if n + notes:
                    out["merged"] += n + notes
                    out["files"].append(t)
                if notes:
                    send.append(cid)
            if ok and not unreadable:
                cursors[key] = cursor
            all_ok = all_ok and ok
    finally:
        # the calls to read again are saved before the cursors move past them
        pending = dict(sorted(pending.items())[:CAP])
        if pending != old_pending:
            _write_map(data / PENDING, pending)
        if cursors != old_cursors:
            _write_map(data / CURSORS, cursors)
    for cid in send:            # the notes with the phone's words go to the server now
        t, p = calls[cid]
        r = S.sync_call(t, p, api.session, **push)
        if r.get("session"):
            api.session, api.access = r["session"], None
        if r.get("ended"):
            api.ended, api.session = True, None
            break
    return all_ok


def _one(data: Path, api: "S.Api", cid: str, t: str, p: dict, org: str, me: dict, names: List[str], lang: str,
         in_work: List[str], pending: Dict[str, str], device: str) -> Optional[Tuple[int, int]]:
    """One call: (items taken, phone notes taken), None when it has to be read again."""
    with S.call_lock(data, t, 0) as held:
        if not held:
            return None                             # it is being sent now
        blocked: List[str] = []
        n = merge(api, t, org, me, _s(p.get("slug")), names, lang, blocked)
        kind, st, _ = S.read_state(S.state_path(t))
        if n is None or kind == "failed":
            return None
        if kind == "missing" or not os.path.exists(t):
            pending.pop(cid, None)
            return n, 0
        what, k = phone_notes.take(api, t, st["callID"], S.org_query(org), device, lang, in_work)
        if what == "wait" or (blocked and what == "done"):
            pending[cid] = org
        elif what == "done":
            pending.pop(cid, None)
        elif not n:
            return None
        else:                                       # the items are in, the notes are asked for again
            pending[cid] = org
        return n, k


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Changes made on the phone or by a colleague: one JSON line out")
    ap.add_argument("--api", default="")
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    data = Path(os.environ["LT_SUPPORT_DIR"]) if os.environ.get("LT_SUPPORT_DIR") else None
    try:
        req = shell_access.read_request()
    except ValueError:
        req = None
    if not isinstance(req, dict) or data is None:
        sys.stdout.write(json.dumps({"ok": False, "error": "bad_request"}) + "\n")
        return 2
    work = req.get("in_work")
    out = pull(data, req.get("session"), a.api, app_version=a.app_version, lang=_s(req.get("lang")) or "en",
               in_work=[x for x in work if isinstance(x, str)] if isinstance(work, list) else [], sx3=req.get("sx3") is True, sweep=req.get("sweep") is True,
               me_label=_s(req.get("me_label")) or "Me", my_name=_s(req.get("my_name")))
    sys.stdout.write(json.dumps(out, sort_keys=True, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
