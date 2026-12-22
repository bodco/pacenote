"""The HubSpot step of Delete call (W15, parity C11; PB-6 spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 HubSpot
and Extras), the Mac's CallDeleteHubSpot.run, CallDelete.hubspotExtras and CallDeleteExtrasRun.hubspot, same rules
over the Windows HubSpot files of `livetips_m0.hubspot` (`<stem>.crm.json`, `<stem>.crm-log.json`):

- the Call (the `hubspot` place): the link's portal is checked against the key's portal first (another portal sends no
  DELETE); DELETE the stored Call id; a 404 is already gone only after one search by `hs_call_external_id =
  pacenote:<call key>` also finds no Call (a Call found that way is deleted too); a search that fails is failed. The
  Call id leaves `.crm.json` once the Call is gone;
- Made from this call: the notes and tasks Pacenote created (the latest `create` line per object, ok and not undone),
  default keep (D2). Each is checked against its own portal, then must still carry the `updatedAt` Pacenote logged
  (Undo's rule without its window: changed in HubSpot since is failed `changed`); a line without a logged revision
  (written before this step) is shown with "Delete it by hand in HubSpot" and never sent. A deleted or already gone
  object has its create line marked undone, so it is never listed again;
- ids are digits only, so nothing can change a request path. Nothing from the transcript is sent.

    python -m livetips_m0.call_delete_hubspot plan   --md <transcript>                (no key needed)
    python -m livetips_m0.call_delete_hubspot call   --md <transcript>   stdin {"key"}
    python -m livetips_m0.call_delete_hubspot extras --md <transcript>   stdin {"key"}
Prints one JSON line: plan {ok, linked, call, portal, extras: [{type, id, name, at, url, ok, why}]};
call and extras {ok, state: deleted|already_gone|failed, error[, items]}.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import hubspot as H

EXTRA_TYPES = ("tasks", "notes")      # the objects Windows creates; the Call is the place, deals and companies stay
NOT_CONNECTED = "HubSpot is not connected"
NO_IDS = "no HubSpot ids recorded for this call"
NO_PORTAL = "the HubSpot portal of this call is not known"
OTHER_PORTAL = "the HubSpot key now belongs to another portal"
CHANGED = "changed in HubSpot since Pacenote wrote it"
BY_HAND = "by_hand"                    # no revision logged: call.delete.extras.contactByHand


def is_id(s) -> bool:
    return isinstance(s, str) and s.isascii() and s.isdigit()


def _url(t: str, portal: str, oid: str) -> str:
    if not portal or not oid:
        return ""
    if t == "tasks":
        return f"https://app.hubspot.com/tasks/{portal}/view/all/task/{oid}"
    return f"https://app.hubspot.com/contacts/{portal}/record/0-46/{oid}"


def extras(md) -> list:
    """CallDelete.hubspotExtras over the Windows log: oldest first, a later create line of the same object wins."""
    log = H._read(H.log_path(md), [])
    latest, order = {}, []
    for x in log if isinstance(log, list) else []:
        if not isinstance(x, dict) or x.get("object") not in EXTRA_TYPES or x.get("action") != "create" or x.get("result") != "ok":
            continue
        k = f"{x['object']}/{x.get('id', '')}"
        if k not in latest:
            order.append(k)
        if k not in latest or (x.get("at") or 0) >= (latest[k].get("at") or 0):
            latest[k] = x
    out = []
    for k in order:
        x = latest[k]
        if x.get("undone"):
            continue
        oid, portal, rev = str(x.get("id") or ""), str(x.get("portal") or ""), str(x.get("revision") or "")
        why = None if is_id(oid) else "no_id"
        why = why or (None if portal else "no_portal") or (None if rev else BY_HAND)
        out.append({"type": x["object"], "id": oid if is_id(oid) else "", "name": str(x.get("label") or ""),
                    "at": x.get("at"), "url": _url(x["object"], portal, oid), "portal": portal, "revision": rev,
                    "ok": why is None, "why": why})
    return out


def plan(md) -> dict:
    rec = H._read(H.link_path(md), None)
    rec = rec if isinstance(rec, dict) else {}
    cid = rec.get("callId") if is_id(rec.get("callId")) else ""
    return {"linked": bool(rec.get("portalId")), "call": bool(cid), "portal": str(rec.get("portalId") or ""),
            "extras": extras(md)}


def _forget(md, cid: str, portal: str) -> None:
    """The Call id leaves `.crm.json` while the link names the same portal (CRMTimelineLogger.forget)."""
    p = H.link_path(md)
    rec = H._read(p, None)
    if isinstance(rec, dict) and rec.get("callId") == cid and str(rec.get("portalId") or "") == portal:
        rec["callId"] = ""
        H._write(p, rec)


def _failed(e: H.CRMError) -> dict:
    return {"state": "failed", "error": e.message or f"HTTP {e.code}"}


def delete_call(md, hs) -> dict:
    """CallDeleteHubSpot.run, without the call queue (Windows writes a call's HubSpot rows one click at a time)."""
    rec = H._read(H.link_path(md), None)
    rec = rec if isinstance(rec, dict) else {}
    portal = str(rec.get("portalId") or "")
    stored = rec.get("callId") if is_id(rec.get("callId")) else ""
    key = H.call_key(md)
    if not portal:
        return {"state": "failed", "error": NO_PORTAL}
    try:
        if hs.portal_id() != portal:
            return {"state": "failed", "error": OTHER_PORTAL}
        if stored:
            try:
                hs.delete("calls", stored)
                _forget(md, stored, portal)
                return {"state": "deleted"}
            except H.CRMError as e:
                if e.code != 404:
                    raise
        hit = hs.find_call(key)
        if hit is not None and not is_id(hit):
            return {"state": "failed", "error": "unexpected answer from HubSpot"}
        if not hit or hit == stored:          # nothing found, or the search lags the delete that answered 404
            if stored:
                _forget(md, stored, portal)
            return {"state": "already_gone"}
        try:
            hs.delete("calls", hit)
            state = "deleted"
        except H.CRMError as e:
            if e.code != 404:
                raise
            state = "already_gone"
        if stored:
            _forget(md, stored, portal)
        return {"state": state}
    except H.CRMError as e:
        return _failed(e)


def _ts(s: str):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def unchanged(revision: str, current: str) -> bool:
    """CRMSyncLog.unchanged: the same instant to the millisecond; anything unreadable is changed."""
    a, b = _ts(revision), _ts(current)
    return a is not None and b is not None and abs(a - b) < 0.001


def _mark_gone(md, t: str, oid: str) -> None:
    """CRMSyncLog.recordGone: every good write of the object is marked undone, only while the log is there."""
    p = H.log_path(md)
    log = H._read(p, None)
    if not isinstance(log, list):
        return
    for x in log:
        if isinstance(x, dict) and x.get("object") == t and str(x.get("id")) == oid and x.get("result") == "ok":
            x["undone"] = True
    H._write(p, log)


def _one(md, hs, x: dict, portal_now: str) -> dict:
    if not x["ok"]:
        return {"state": "failed", "error": NO_IDS if x["why"] == "no_id" else (NO_PORTAL if x["why"] == "no_portal" else BY_HAND)}
    if x["portal"] != portal_now:
        return {"state": "failed", "error": OTHER_PORTAL}
    try:
        try:
            cur = str(hs.call("GET", f"/crm/v3/objects/{x['type']}/{x['id']}").get("updatedAt") or "")
        except H.CRMError as e:
            if e.code == 404:
                return {"state": "already_gone"}
            raise
        if not unchanged(x["revision"], cur):
            return {"state": "failed", "error": CHANGED}
        try:
            hs.delete(x["type"], x["id"])
        except H.CRMError as e:
            if e.code != 404:
                raise
            return {"state": "already_gone"}
        return {"state": "deleted"}
    except H.CRMError as e:
        return _failed(e)


def delete_extras(md, hs) -> dict:
    """Every listed object in turn, even after a failure; the first failure is the answer (Retry runs them again)."""
    items = extras(md)
    try:
        portal_now = hs.portal_id() if items else ""
    except H.CRMError as e:
        return {**_failed(e), "items": []}
    results = []
    for x in items:
        r = _one(md, hs, x, portal_now)
        if r["state"] in ("deleted", "already_gone"):
            _mark_gone(md, x["type"], x["id"])
        results.append({"type": x["type"], "id": x["id"], "name": x["name"], **r})
    failed = next((r for r in results if r["state"] == "failed"), None)
    state = "failed" if failed else ("deleted" if any(r["state"] == "deleted" for r in results) else "already_gone")
    return {"state": state, "error": failed["error"] if failed else None, "items": results}


def main(argv=None, stdin=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.call_delete_hubspot")
    ap.add_argument("op", choices=["plan", "call", "extras"])
    ap.add_argument("--md", required=True)
    a = ap.parse_args(argv)
    try:
        if a.op == "plan":
            out = {"ok": True, **plan(a.md)}
        else:
            req = json.loads((stdin or sys.stdin).read() or "{}")
            key = str(req.get("key") or "")
            if not key:
                out = {"state": "failed", "error": NOT_CONNECTED}
            else:
                hs = H.HubSpot(key)
                out = delete_call(a.md, hs) if a.op == "call" else delete_extras(a.md, hs)
            out["ok"] = out["state"] != "failed"
    except Exception as e:  # noqa: BLE001 (one line the shell can show)
        out = {"ok": False, "error": str(e)[:300]}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
