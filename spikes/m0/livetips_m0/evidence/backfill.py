"""PB-122 graph-T13 (SX3 spec 5.5, owner's answer 5): backfill of the graph for the owner's own calls.

Calls with no local extraction are extracted lazily on the owner's Mac, newest first, in the background, under that
person's cost ceiling. Answer 5: automatic for calls of the last 90 days; older calls only on request, with the
estimated cost shown first. No Mac extracts another person's call (a lead's AI never sees a rep's transcript through
this path).

    plan(store, owners, uploader_id, now)      the pending transcripts split into `auto` (own, last 90 days, newest
                                               first), `older` (own, older, newest first), and a count of the calls
                                               left out because the owner is another person or unknown. Changes nothing.
    run_auto(store, root, owners, uploader_id) one extraction pass over `auto` only, under the fixed daily allowance
                                               (worker `backfill` setting: stops with "daily_allowance"). Nothing queued:
                                               no pass starts, no request goes out.
    older_estimate(...)                        the estimate of the older calls (the cost shown first)
    run_older(..., confirmed=True)             the older calls, only after the person confirmed the estimate

Ownership is an input, not a guess: `owners` maps a call's source uri, exactly the store's `source.uri` (for a call
found under the project: the path relative to the project root with forward slashes, `ingest._rel`), to the raw user id of the person who recorded it; a file name or a stem never
matches. Only a call whose owner is exactly `uploader_id` is queued. A call with no entry, an
empty owner or another owner is never queued (fails closed). The store has no owner column on purpose: who owns a call
is the account's knowledge, passed in by the app.

Run as `python -m livetips_m0.evidence.backfill --project-uid <uid> --root <dir> --owners-json @<file>` (the last output
line is the result). The module keeps to the shared allowance and the call pause of the worker; it adds no ceiling of
its own.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

from . import ingest as IG
from . import store as S
from . import worker as W

DAYS = 90                                   # answer 5: the automatic window, from the call's start


def owner_of(owners: Dict[str, str], uri: str) -> str:
    """The raw user id the app gave for this call, "" when it gave none. Only the exact source uri matches: two people
    who record the same meeting get the same file name, so a file name or a stem is no proof of who owns a call."""
    v = owners.get(uri)
    return str(v) if v else ""


def _age_days(valid_from: str, now: _dt.datetime) -> Optional[float]:
    try:
        d = _dt.datetime.fromisoformat(str(valid_from).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=_dt.timezone.utc)
    return (now - d).total_seconds() / 86400.0


def _newest(row: dict):
    return (row["age_days"] if row["age_days"] is not None else 1e9, -row["id"])


def plan(store: S.Store, owners: Dict[str, str], uploader_id: str, now: Optional[_dt.datetime] = None,
         days: int = DAYS, extractor: Optional[str] = None) -> dict:
    """Pending transcript revisions of the person's own calls. `auto` is the last `days` days, `older` the rest (a call
    whose date cannot be read counts as older: it costs only when the person asks). Newest first in both."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    # pending only: a call already read by an older rules version is the rules re-read's job (spec 5.5), not this path's
    auto, older, foreign = [], [], 0
    for r in W.pending_revisions(store, now=now, extractor=extractor):
        if r["kind"] != "transcript":
            continue                         # files, web pages and notes are not calls: not this path
        if not uploader_id or owner_of(owners or {}, r["uri"]) != uploader_id:
            foreign += 1                     # another person's call, or no proof of who owns it: never queued
            continue
        # the call's date is its first revision's: a later revision (a renamed speaker) is dated by the file's mtime
        first = store.one("SELECT min(valid_from) FROM revision WHERE source_id=?", (r["sid"],))
        started = (first[0] if first and first[0] else None) or r["valid_from"]
        age = _age_days(started, now)
        row = {"id": r["id"], "uri": r["uri"], "valid_from": started, "age_days": age}
        (auto if age is not None and age <= days else older).append(row)
    return {"auto": sorted(auto, key=_newest), "older": sorted(older, key=_newest), "foreign": foreign}


def _settings(settings: Optional[dict]) -> dict:
    # the allowance only: no ceiling saved before, never another cloud AI by choice, summaries wait until asked
    return dict(settings or {}, backfill=True, topics="lazy", local_overflow=False)


def _run(store: S.Store, root: str, ids: List[int], settings: Optional[dict], transport, **kw) -> dict:
    if not ids:
        return {"status": "nothing", "queued": 0}          # no pass, no request, no run row
    out = W.Pass(store, root, _settings(settings), transport, **kw).run(only=ids)
    out["queued"] = len(ids)
    return out


def run_auto(store: S.Store, root: str, owners: Dict[str, str], uploader_id: str, settings: Optional[dict] = None,
             transport=None, now: Optional[_dt.datetime] = None, **kw) -> dict:
    p = plan(store, owners, uploader_id, now)
    out = _run(store, root, [r["id"] for r in p["auto"]], settings, transport, **kw)
    out.update(older=len(p["older"]), foreign=p["foreign"])
    return out


def older_estimate(store: S.Store, root: str, owners: Dict[str, str], uploader_id: str, route: str,
                   settings: Optional[dict] = None, now: Optional[_dt.datetime] = None,
                   ids: Optional[List[int]] = None) -> dict:
    """What the older own calls cost, to show before anything is sent. `ids` narrows it to calls the person picked."""
    older = plan(store, owners, uploader_id, now)["older"]
    chosen = [r["id"] for r in older if ids is None or r["id"] in set(ids)]
    est = W.estimate(store, root, route, settings=settings, only=chosen)
    est.update(calls=len(chosen), ids=chosen)
    return est


def run_older(store: S.Store, root: str, owners: Dict[str, str], uploader_id: str, settings: Optional[dict] = None,
              transport=None, now: Optional[_dt.datetime] = None, confirmed: bool = False,
              ids: Optional[List[int]] = None, **kw) -> dict:
    """Older own calls, only after the person confirmed the estimate. Unconfirmed: the estimate comes back and nothing is
    sent. The daily allowance still applies, so a large backlog goes on over several days."""
    s = dict(settings or {})
    if not confirmed:
        route = s.get("route") or os.environ.get("LT_AI_ROUTE") or ""
        return {"status": "needs_confirm", "queued": 0,
                "estimate": older_estimate(store, root, owners, uploader_id, route, s, now, ids)}
    older = plan(store, owners, uploader_id, now)["older"]
    return _run(store, root, [r["id"] for r in older if ids is None or r["id"] in set(ids)], s, transport, **kw)


# ---------------------------------------------------------------- the command line (the app starts this)

def _json(v: str):
    return json.loads(Path(v[1:]).read_text(encoding="utf-8") if v.startswith("@") else v)


def _parent_watch(st: S.Store):
    """PB-382: only the app-gone check of a pass (no hold and no wall time: the backfill keeps its own allowance)."""
    from .. import gentle as GT
    lim = GT.PassLimits(dict(GT.DEFAULTS, evidence_pass=dict(GT.DEFAULTS["evidence_pass"], max_wall_s=0, max_cpu_s=0)))
    lim.sql_hold = False
    lim.attach(st.conn)
    st.progress_restore = lim.restore
    lim.on_gone.append(W.cancel_requests)
    lim.watch()
    return lim


def main(argv=None, transport=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.evidence.backfill")
    ap.add_argument("--project-uid", required=True)
    ap.add_argument("--root", default="")
    ap.add_argument("--owners-json", required=True,
                    help="uploader_id and calls (source uri to owner id) as JSON, or @file")
    ap.add_argument("--route", default="")
    ap.add_argument("--settings-json", default="")
    ap.add_argument("--older", action="store_true", help="the calls older than 90 days (the estimate unless --confirm)")
    ap.add_argument("--confirm", action="store_true", help="with --older: the person saw the estimate and agreed")
    ap.add_argument("--ids", default="", help="with --older: comma separated revision ids the person picked")
    a = ap.parse_args(argv)
    try:
        om = _json(a.owners_json)
        uploader, owners = str(om.get("uploader_id") or ""), dict(om.get("calls") or {})
        settings = dict(W.app_settings(), **(_json(a.settings_json) if a.settings_json else {}))
        if a.route:
            settings["route"] = a.route
        ids = [int(x) for x in a.ids.split(",") if x.strip()] or None
        path = S.store_path(a.project_uid)
        if settings.get("extract") is False:
            out = {"ok": True, "status": "off", "queued": 0}
        elif not Path(path).exists():
            out = {"ok": True, "status": "nostore", "queued": 0}
        else:
            st = S.Store.open(path=path, uid=a.project_uid, root=a.root or "")
            wl = st.worker_lock(0.0)
            pl = st.project_lock(2.0) if wl else None
            if not wl or not pl:
                out = {"ok": True, "status": "busy", "queued": 0}
            else:
                with S.held(wl), S.held(pl):
                    watch = _parent_watch(st)       # PB-382: it ends when the app that started it is gone
                    try:
                        IG.apply_pending(st)
                        root = a.root or st.meta("root_hint") or ""
                        if a.older:
                            out = run_older(st, root, owners, uploader, settings, transport, confirmed=a.confirm, ids=ids)
                        else:
                            out = run_auto(st, root, owners, uploader, settings, transport)
                        out["ok"] = True
                    finally:
                        watch.detach()
        out["today"] = W.day_use()
    except Exception as e:                          # one JSON line is the contract, whatever fails
        out = {"ok": False, "status": "failed", "error": "{}: {}".format(type(e).__name__, str(e)[:200])}
    print(json.dumps(out, default=str))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
