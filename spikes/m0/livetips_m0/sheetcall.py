"""The Meeting Sheet for a client without the Mac's Swift (the Windows shell; parity rows D5, D3, D6, B15, B21, B25).

The Mac builds the sheet's request in Swift (SheetRunner.requestJSON, SheetDraft.request), runs `python -m
livetips_m0.sheet build|refresh`, and keeps the rest of the flow in Swift: the sheet lookup, the edits (SheetEdit),
Versions > Use, the snapshot for freshness, the late adoption into a running call. This module is that flow in the
core, so the shell only starts it and draws the result. Every AI route stays in sheet/build.py (Claude Code runs
`claude -p` there, the API key the same with ANTHROPIC_API_KEY, the other AIs packed).

  python -m livetips_m0.sheetcall prepare  --request <req.json>   progress lines, then {"prepared": ...}
  python -m livetips_m0.sheetcall draft    --request <req.json> --what sources|candidates|size
  python -m livetips_m0.sheetcall find     --request <req.json>   the call's sheet {base, sheet, versions, brief, fresh}
  python -m livetips_m0.sheetcall view     --sheet <x.sheet.json>
  python -m livetips_m0.sheetcall edit     --sheet <x.sheet.json> --op <op.json>   SheetEdit, then readiness
  python -m livetips_m0.sheetcall version  --sheet <x.sheet.json> --n <N>          Versions > Use, then derive
  python -m livetips_m0.sheetcall sameday  --request <req.json>   PB-249, the hour before the call
  python -m livetips_m0.sheetcall site     --request <req.json> --what plan|fetch   research a site
  python -m livetips_m0.sheetcall presets  [--app-root <dir>]
  python -m livetips_m0.sheetcall adopt    --base <b> --transcript <md> [--inbox <f>] [--late]

The prepare request (the shell's words): project {root, slug, name}, title, when ("YYYY-MM-DD HH:MM", default now),
languages, context, mode, preset, blocks, sources [{path} | {path, type: "folder"} | {uri} | {text, title}],
use_project_folder (default true), route (api | code), claude (the CLI), has_key, app_root, event {id, start, end,
where}, refresh, base, options, live {transcript, inbox}, correction.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import call_language
from . import call_layout as CL
from . import freshness as FR
from . import prepcall
from . import prepfail

LIVE_CONTEXT = ("Prepared during the call: the transcript so far ({file}) is one of the sources; use what was asked, "
                "agreed and left open.")
CORRECTION = ("Latest explicit correction from the PM for THIS call (overrides conflicting earlier prep):\n{c}\n\n"
              "Earlier context:\n{ctx}")
# CallEngine.adoptPrep / adoptLatePrep: the files of a sheet the call takes
DEFAULT_PRESET = "client_sync"             # SheetPipeline.preset
TIMEOUT_S, MIN_CLAUDE = 1500, "2.1.163"


def _say(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def _when(req) -> dt.datetime:
    w = str(req.get("when") or "").strip().replace(" ", "T")
    try:
        t = dt.datetime.fromisoformat(w[:16])
        return t
    except ValueError:
        return dt.datetime.now()


def slug_tail(name: str) -> str:
    """prep-<YYYY-MM-DD-HHMM>-<slug>.sheet.json -> slug."""
    m = re.match(r"^prep-\d{4}-\d\d-\d\d-\d{4}-(.+?)\.sheet\.json$", name)
    return m.group(1) if m else ""


def sheets_on_disk(root) -> list:
    """Every current sheet (prep-*.sheet.json, not a .v<N> copy) under <root>/live, newest name first."""
    live = Path(root) / "live"
    out = []
    if not live.is_dir():
        return []
    for p in live.rglob("prep-*.sheet.json"):           # rglob, not glob: a call folder keeps it in .work/
        out.append(p)
    return sorted(out, key=lambda p: p.name, reverse=True)


def base_of_sheet(p) -> str:
    """The base of a sheet file; a call folder keeps it in .work/, the base is the call folder's name."""
    p = Path(p)
    d = p.parent.parent if p.parent.name == CL.WORK_DIR else p.parent
    return str(d / p.name[: -len(".sheet.json")])


def find(root, title: str, day: str) -> str | None:
    """MeetingSheetService.findPathOnDisk: a sheet of this title (by slug) on the call's day."""
    s = prepcall.slugify(title)
    for p in sheets_on_disk(root):
        if slug_tail(p.name) == s and p.name[5:15] == day:
            return str(p)
    return None


def earlier(root, title: str, day: str, own: str | None = None) -> str | None:
    """PB-174: the series' newest sheet of an older day (not this base's own)."""
    s = prepcall.slugify(title)
    for p in sheets_on_disk(root):
        if slug_tail(p.name) == s and p.name[5:15] < day and str(p) != own:
            return str(p)
    return None


def versions(sheet_path) -> list:
    p = Path(sheet_path)
    stem = p.name[: -len(".json")]
    out = []
    for q in p.parent.glob(stem + ".v*.json"):
        m = re.search(r"\.v(\d+)\.json$", q.name)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def deny_read(project_root: str, support: str, others) -> list:
    """PrepSecurity.readDenies: never the app's folder (keys, sessions) or another project's folder."""
    out = []
    for d in [support] + [o for o in others or [] if o]:
        if d and Path(d).resolve() != Path(project_root).resolve():
            g = str(Path(d)).replace("\\", "/")
            out += [f"Read({g}/**)", f"Grep({g}/**)", f"Glob({g}/**)"]
    return out


def request(req: dict, now: dt.datetime | None = None) -> dict:
    """SheetRunner.requestJSON for the shell's request: the build or refresh request of sheet/build.py."""
    proj = req.get("project") or {}
    root = str(proj.get("root") or "")
    title = " ".join(str(req.get("title") or "").split())[:200]
    when = _when(req) if req.get("when") else (now or dt.datetime.now())
    langs = prepcall.langs_of(",".join(req.get("languages") or []))
    refresh = bool(req.get("refresh")) or bool(req.get("live"))
    base = str(req.get("base") or "") if refresh and req.get("base") else str(prepcall.base_for(root, title, when))
    tz = dt.datetime.now().astimezone().tzinfo
    meeting = {"title": title, "start": when.replace(tzinfo=tz).isoformat(timespec="seconds"),
               "tz": dt.datetime.now().astimezone().strftime("%z")}
    ev = req.get("event") or {}
    for k_src, k_dst in (("id", "event_id"), ("start", "start"), ("end", "end"), ("where", "where")):
        if ev.get(k_src):
            meeting[k_dst] = ev[k_src]
    context = str(req.get("context") or "")[: prepcall.CONTEXT_CAP]
    sources = []
    for s in req.get("sources") or []:
        if not isinstance(s, dict):
            continue
        if s.get("type") == "web_page" and s.get("uri"):     # a page read by Research a site (webfetch)
            sources.append({k: s[k] for k in ("type", "uri", "title", "path", "parent_uri", "empty", "cut", "why")
                            if k in s})
            continue
        if s.get("uri"):
            sources.append({"uri": s["uri"], **({"title": s["title"]} if s.get("title") else {})})
        elif s.get("text"):
            sources.append({"type": "text", "text": str(s["text"])[:200_000], "title": s.get("title") or "Pasted text"})
        elif s.get("path"):
            p = str(s["path"])
            item = {"path": p, "title": s.get("title") or Path(p).name}
            if s.get("type") == "folder" or Path(p).is_dir():
                item["type"] = "folder"
                if s.get("days"):
                    item["days"] = int(s["days"])
            sources.append(item)
    live = req.get("live") or {}
    if live.get("transcript"):
        sources.append({"path": live["transcript"], "type": "transcript", "title": "The call so far"})
        context = (context + "\n" if context else "") + LIVE_CONTEXT.format(file=Path(live["transcript"]).name)
    if req.get("correction"):
        context = CORRECTION.format(c=str(req["correction"]).strip(), ctx=context)
    route = str(req.get("route") or "api")
    support = str(req.get("app_root") or "")
    day = when.strftime("%Y-%m-%d")
    own = str(CL.sidecar(base, ".sheet.json"))
    early = earlier(root, title, day, own) if root else None
    # PB-381: the brief language picked by hand ("language", any language of the list) wins over the call's first one
    out = {
        "meeting": meeting, "participants": {"ours": [], "theirs": []},
        "preset": str(req.get("preset") or DEFAULT_PRESET), "language": call_language.normalize(req.get("language")) or langs[0], "languages": langs,
        "route": route, "model": str(req.get("model") or ""),
        "project": {"slug": str(proj.get("slug") or Path(root).name.lower()), "root": root, "config": ""},
        "call_type": str(req.get("call_type") or "auto"), "audience": str(req.get("audience") or "auto"),
        "context": context, "sources": sources, "folders": [], "options": dict(req.get("options") or {}),
        "use_project_folder": req.get("use_project_folder", True) is not False,
        "live": str(Path(root) / "live"), "base": base, "app_root": support,
        "google": dict(req.get("google") or {"connected": False}), "notion": {"connected": False},
        "auto_pick": 12, "on_too_much": "passes", "timeout": TIMEOUT_S, "min_claude": MIN_CLAUDE,
        "deny_read": deny_read(root, support, req.get("other_roots")), "claude": str(req.get("claude") or ""),
        "control": str(Path(support) / "state" / "sheet-control.json") if support else "",
        "control_wait_s": 0 if live else 30, "chain": [route], "models": {},
        "reuse": not refresh, "mode": str(req.get("mode") or "quick"),
    }
    if req.get("plan") in ("passes", "compress"):
        out["plan"] = out["on_too_much"] = req["plan"]     # the PM's choice when the sources do not fit one pass
    if req.get("goal"):
        out["goal"] = str(req["goal"])[:500]
    if req.get("blocks"):
        out["blocks"] = req["blocks"]
        out.pop("auto_pick", None)
    if early:
        out["earlier_sheet"] = early
    if route == "api" and req.get("max_budget_usd"):
        out["max_budget_usd"] = float(req["max_budget_usd"])
    if isinstance(req.get("features"), dict) and proj.get("evidence_uid"):   # B16: the related evidence block
        out["features"] = dict(req["features"])
        out["project"]["evidence_uid"] = str(proj["evidence_uid"])
        if isinstance(req.get("evidence"), dict):
            out["evidence"] = req["evidence"]
    return out


def claude_signed_in(cli: str):
    """`claude auth status --json` with no API key in the environment: True, False, or None (could not tell)."""
    if not cli:
        return None
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    try:
        r = subprocess.run([cli, "auth", "status", "--json"], capture_output=True, text=True, timeout=20, env=env,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    t = r.stdout or ""
    i = t.find("{")
    try:
        v = json.loads(t[i:]) if i >= 0 else {}
    except ValueError:
        return None
    return v.get("loggedIn") if isinstance(v.get("loggedIn"), bool) else None


def _atomic_copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def adopt(base, transcript, late: bool = False, inbox: str = "") -> list:
    """CallEngine.adoptPrep (at the start: never over a file the call has) and adoptLatePrep (a sheet made during the
    call: replaces the call's files, keeps the old brief as .brief.prev.md, and tells the tips engine to read it)."""
    base, md = str(base), Path(str(transcript))
    if not Path(base).name.startswith("prep-") or not md.name.endswith(".md"):
        return []
    live = CL.live_folder(md)
    if not prepcall._inside(Path(base).parent, live):
        return []
    stem = str(md)[:-3]
    done = []
    if late:
        brief = CL.sidecar(stem, ".brief.md")
        if brief.exists():
            _atomic_copy(brief, CL.sidecar_mk(stem, ".brief.prev.md"))
    # the list is written out here so the SX3 suffix scan (sx3/classify.py) can read each one
    for ext in (".brief.md", ".cards.json", ".facts.json", ".outline.json", ".slides.json", ".deck.json", ".sheet.json",
                ".agenda.json", ".prep-usage.json"):
        src = CL.sidecar(base, ext)
        if not src.exists():
            continue
        dst = CL.sidecar_mk(stem, ext)
        if dst.exists() and not late:
            continue
        _atomic_copy(src, dst)
        done.append(ext)
    if late and done and inbox:
        try:
            with open(inbox, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": dt.datetime.now().strftime("%H:%M:%S"), "text": "refresh context"}) + "\n")
        except OSError:
            pass
    return done


def google_links(req: dict, emit=_say, env=None) -> None:
    """F1 (rules/google.yaml > links): the Google links of the context, the sources and the invitation's attachments
    are read through the PM's Google accounts first (gdocs.read_links); the request then carries google.copies and
    google.status, and every link found is a source, so its access shows in the readiness."""
    from . import gdocs
    env = os.environ if env is None else env
    uris = [str(s.get("uri")) for s in req.get("sources") or [] if isinstance(s, dict) and s.get("uri")]
    text = "\n".join([str(req.get("context") or "")] + [str(x) for x in req.get("attachments") or []] + uris)
    if "PN_GOOGLE" not in env:
        return
    if not gdocs.find_links(text):
        env.pop("PN_GOOGLE", None)
        return
    emit(progress=0.01, stage="google")
    root = str((req.get("project") or {}).get("root") or "")
    g = gdocs.from_env(text, Path(root) / "live" / "google", env)
    if g is None:
        return
    req["google"] = {k: g[k] for k in ("connected", "copies", "status") if k in g}
    have = set(uris)
    req["sources"] = list(req.get("sources") or []) + [{"uri": u} for u in g.get("links") or [] if u not in have]
    if g.get("problems"):
        print(json.dumps({"google_problems": len(g["problems"])}), file=sys.stderr, flush=True)


def crm_snapshot(req: dict, r: dict, env=None) -> None:
    """F4 (rules/crm.yaml > snapshot): with HubSpot connected (PN_HUBSPOT, this child only) and participants' emails in
    the request or its context, <base>.crm.md is taken before the build and is one of its sources."""
    if "PN_HUBSPOT" not in (os.environ if env is None else env):
        return
    from . import hubspot
    p = hubspot.for_prepare({**req, "base": r["base"]}, env)
    if p:
        r["sources"] = list(r.get("sources") or []) + [{"path": p, "title": "From HubSpot"}]


def note_org_prep(root: str) -> None:
    """G4: an organization project's card line "changed since your last prep" counts from now (never fails a prep)."""
    try:
        from . import org_projects
        org_projects.note_prep(root)
    except Exception:
        pass


def prepare(req: dict, emit=_say, build=None) -> dict:
    """One preparation: the setup check (PB-192), the sheet's build or refresh, the snapshot, the late adoption."""
    hub = os.environ.pop("PN_HUBSPOT", None)      # F4: out of the env before any child can inherit it
    route = str(req.get("route") or "api")
    cli = str(req.get("claude") or "")
    signed = claude_signed_in(cli) if route == "code" else None
    cause = prepfail.setup(route, bool(req.get("has_key")), bool(cli), signed)
    if cause:
        return {"prepared": False, "cause": cause, "key": prepfail.key(cause), "error": prepfail.key(cause)}
    if not str((req.get("project") or {}).get("root") or ""):
        return {"prepared": False, "cause": "no_project", "key": "sheet.noProject.offer", "error": "no project"}
    if not str(req.get("title") or "").strip():
        return {"prepared": False, "cause": "no_title", "key": "prep.err.title", "error": "Give the call a title"}
    google_links(req, emit)
    if os.environ.get("LT_EVIDENCE_APPLY") == "1":    # Windows: project memory's request keys come from the core (B16)
        from .evidence import app as EVA
        EVA.apply_prep(req, EVA.support())
    r = request(req)
    crm_snapshot(req, r, {"PN_HUBSPOT": hub} if hub else {})
    refresh = bool(req.get("refresh")) or bool(req.get("live"))
    base = r["base"]
    sheet_p = CL.sidecar(base, ".sheet.json")
    if refresh and not sheet_p.exists():
        refresh = False
        r["reuse"] = not req.get("live")
    if not refresh:
        brief = CL.sidecar(base, ".brief.md")
        if brief.exists() and not sheet_p.exists():
            _atomic_copy(brief, CL.sidecar_mk(base, ".brief.prev.md"))
    old_at = FR.prepared_at(base) if refresh else None
    if r.get("control"):
        Path(r["control"]).parent.mkdir(parents=True, exist_ok=True)
        Path(r["control"]).write_text('{"actions": []}', encoding="utf-8")
    if build is None:
        from .sheet import build as B
        build = B.build
    try:
        res = build(r, refresh=refresh, emit=emit)
    except Exception as e:  # noqa: BLE001 - the classifier names it
        res = {"error": str(e)}
    if res.get("error") or not res.get("done"):
        err = str(res.get("error") or "the sheet was not built")
        if res.get("errors"):                      # the schema's own words, so a log or Details says what broke
            err += ": " + "; ".join(str(x) for x in res["errors"][:5])
            print(json.dumps({"sheet_errors": res["errors"][:20]}, ensure_ascii=False), file=sys.stderr, flush=True)
        live = req.get("live") or {}
        cause = prepfail.runtime(route, err)
        return {"prepared": False, "cause": cause, "key": prepfail.key(cause), "error": err[:400], "base": base,
                "live": bool(live)}
    reused = bool(res.get("reused"))
    if not reused:
        FR.snapshot(base, {"route": res.get("route") or route, "cost_usd": res.get("cost_usd"),
                           "duration_s": res.get("duration_s")},
                    refresh_of=dt.datetime.fromtimestamp(old_at).isoformat(timespec="seconds") if old_at else "")
    live = req.get("live") or {}
    adopted = adopt(base, live["transcript"], late=True, inbox=str(live.get("inbox") or "")) if live.get("transcript") else []
    if os.environ.get("LT_EVIDENCE_APPLY") == "1":    # B16: the sources' access and the wizard's choices of the series
        from .evidence import app as EVA
        from .evidence import lists as EVL
        root = str((req.get("project") or {}).get("root") or "")
        EVA.after("sheet_finished", sheet=str(sheet_p), root=root)
        ev = req.get("evidence") if isinstance(req.get("evidence"), dict) else None
        if ev is not None and not live:
            EVA.after("remember", title=str(req.get("title") or ""), series=str((req.get("event") or {}).get("series") or ""),
                      off=ev.get("off") is True, unticked=EVL.exclude_items(ev.get("exclude_items") or []),
                      paths=[str(x) for x in ev.get("exclude_paths") or []])
    brief = CL.sidecar(base, ".brief.md")
    note_org_prep(str((req.get("project") or {}).get("root") or ""))
    return {"prepared": True, "base": base, "sheet": str(sheet_p), "brief": str(brief) if brief.exists() else None,
            "readiness": res.get("readiness"), "reused": reused, "cost_usd": res.get("cost_usd"),
            "route": res.get("route") or route, "notes": res.get("notes") or [], "adopted": adopted,
            "version": res.get("version")}


def draft(req: dict, what: str) -> dict:
    """The wizard's look before a build: the sources' access, the folder candidates, the size against the pass."""
    from .sheet import size as Z
    from .sheet import sources as SRC
    r = request(req)
    if what == "sources":
        srcs, _t, sugg = SRC.collect(r)
        return {"sources": srcs, "suggestions": sugg}
    if what == "candidates":
        return SRC.candidates(r, int(req.get("limit") or 40))
    srcs, _t, _s = SRC.collect(r)
    rep = Z.report(srcs, r.get("route") or "api", r.get("model") or None, None, req.get("plan"))
    rep["sources"] = [{k: s.get(k) for k in ("id", "n", "type", "title", "access", "size_tokens")} for s in srcs]
    return rep


def _read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _write(p, obj):
    p = Path(p)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _facts(s):
    for b in s.get("blocks") or []:
        for f in b.get("facts") or []:
            yield b, f


def _fact(s, fid):
    return next((f for _b, f in _facts(s) if f.get("id") == fid), None)


def _block_title(t: str) -> str:
    try:
        from .sheet import presets as P
        return ((P.load_rules().get("blocks") or {}).get(t) or {}).get("title") or t
    except Exception:  # noqa: BLE001
        return t


def add_fact(s: dict, block_type: str, text: str, now: str, label=None):
    t = (text or "").strip()
    if not t:
        return None
    blocks = s.setdefault("blocks", [])
    b = next((x for x in blocks if x.get("type") == block_type), None)
    if b is None:
        order = max([x.get("order", 0) for x in blocks] or [0]) + 1
        b = {"id": "b-" + block_type, "type": block_type, "title": _block_title(block_type), "visible": True,
             "only_if_data": False, "order": order, "facts": [], "edited_by_user": True}
        blocks.append(b)
    taken = {f.get("id") for _b, f in _facts(s)} | set(s.get("deleted_facts") or [])
    n = len(b.get("facts") or []) + 1
    while f"u-{block_type}-{n}" in taken:
        n += 1
    fid = f"u-{block_type}-{n}"
    f = {"id": fid, "text": t, "source_ids": [], "checked_at": now, "status": "edited", "origin": "user"}
    if label:
        f["label"] = label
    b.setdefault("facts", []).append(f)
    b["edited_by_user"] = True
    return fid


def _researched(s, f) -> bool:
    web = {x.get("id") for x in s.get("sources") or [] if x.get("type") == "web_page"}
    return bool(f.get("from_web")) or any(i in web for i in f.get("source_ids") or [])


def apply_edit(s: dict, op: dict, now: str | None = None) -> bool:
    """SheetEdit (MeetingSheetOps.swift) on the sheet's JSON: True when the sheet changed."""
    now = now or _now()
    kind = op.get("op")
    if kind == "edit_fact":
        t = (op.get("text") or "").strip()
        if not t:
            return False
        for b, f in _facts(s):
            if f.get("id") == op.get("fact"):
                if f.get("text") == t and f.get("status") == "edited":
                    return False
                f.update({"text": t, "status": "edited", "checked_at": now})
                f.pop("conflict_with", None)
                b["edited_by_user"] = True
                return True
        return False
    if kind == "add_fact":
        return add_fact(s, str(op.get("block") or "questions"), op.get("text") or "", now, op.get("label")) is not None
    if kind == "delete_fact":
        fid = op.get("fact")
        home = next((b for b, f in _facts(s) if f.get("id") == fid), None)
        if home is None:
            return False
        gone = {fid} | {f.get("id") for _b, f in _facts(s) if f.get("superseded_by") == fid}
        for _b, f in _facts(s):
            if f.get("id") in gone:
                continue
            cw = f.get("conflict_with") or []
            if gone & set(cw):
                left = [x for x in cw if x not in gone]
                if left:
                    f["conflict_with"] = left
                else:
                    f.pop("conflict_with", None)
                    if f.get("status") == "conflict":
                        f["status"] = "needs_check"
        for b in s.get("blocks") or []:
            b["facts"] = [f for f in b.get("facts") or [] if f.get("id") not in gone]
        home["edited_by_user"] = True
        d = list(s.get("deleted_facts") or [])
        if fid not in d:
            d.append(fid)
        s["deleted_facts"] = d
        return True
    if kind == "block":
        blocks = s.get("blocks") or []
        i = next((k for k, b in enumerate(blocks) if b.get("id") == op.get("block")), None)
        a = op.get("action")
        if i is None:
            return False
        if a == "hide":
            blocks[i]["visible"] = False
        elif a == "show":
            blocks[i]["visible"] = True
        elif a == "delete":
            blocks.pop(i)
            return True
        elif a in ("up", "down"):
            order = sorted(range(len(blocks)), key=lambda k: blocks[k].get("order", 0))
            pos = order.index(i)
            other = pos - 1 if a == "up" else pos + 1
            if not 0 <= other < len(order):
                return False
            for k, bi in enumerate(order):
                blocks[bi]["order"] = k
            j = order[other]
            blocks[i]["order"], blocks[j]["order"] = blocks[j]["order"], blocks[i]["order"]
        else:
            return False
        blocks[i]["edited_by_user"] = True
        return True
    if kind == "settle":
        a = _fact(s, op.get("fact"))
        if not a:
            return False
        group = {a["id"]} | set(a.get("conflict_with") or [])
        keep = op.get("keep")
        if keep:
            if keep not in group:
                return False
            for b in s.get("blocks") or []:
                b["facts"] = [f for f in b.get("facts") or [] if f.get("id") not in group or f.get("id") == keep]
                for f in b["facts"]:
                    if f.get("id") == keep:
                        f.update({"status": "edited", "checked_at": now})
                        f.pop("conflict_with", None)
                        b["edited_by_user"] = True
            return True
        web = False
        for _b, f in _facts(s):
            if f.get("id") in group:
                f["status"] = "needs_check"
                f.pop("conflict_with", None)
                web = web or _researched(s, f)
        if op.get("question"):
            q = add_fact(s, "questions", op["question"], now)
            if q and web:
                _fact(s, q)["from_web"] = True
        return True
    if kind == "gap":
        r = s.get("readiness") or {}
        g = next((x for x in r.get("gaps") or [] if x.get("id") == op.get("gap")), None)
        a = op.get("action")
        if not g:
            return False
        if a == "drop_check" or (a == "mark_checked" and not g.get("fact")):
            d = list(r.get("dropped") or [])
            if g["id"] not in d:
                d.append(g["id"])
            r["dropped"] = d
        elif a == "mark_checked":
            for b, f in _facts(s):
                if f.get("id") == g["fact"]:
                    f.update({"status": "edited", "checked_at": now})
                    f.pop("conflict_with", None)
                    b["edited_by_user"] = True
        elif a == "add_question":
            q = add_fact(s, "questions", op.get("question") or g.get("text") or "", now)
            f = _fact(s, g.get("fact")) if g.get("fact") else None
            if q and f and any(_researched(s, x) for x in [f] + [_fact(s, c) for c in f.get("conflict_with") or []] if x):
                _fact(s, q)["from_web"] = True
        else:
            return False
        r["gaps"] = [x for x in r.get("gaps") or [] if x.get("id") != g["id"]]
        if r.get("state") != "ready":
            left = r["gaps"]
            r["state"] = "ready" if not left else ("not_ready" if any(x.get("severity") == "blocker" for x in left) else "almost")
        s["readiness"] = r
        return True
    if kind == "accept_diff":
        for b in s.get("blocks") or []:
            b["facts"] = [f for f in b.get("facts") or [] if f.get("diff") != "gone"]
            for f in b["facts"]:
                f.pop("diff", None)
        s.pop("diff", None)
        return True
    return False


def edit(sheet_path, op: dict, app_root: str = "") -> dict:
    """An edit saved: the whole sheet written (keys the client does not know stay as they were), the readiness
    computed again (SheetDoc.recheck), the live files derived again so the call reads the corrected sheet."""
    from .sheet import derive as D
    from .sheet import presets as P
    from .sheet import readiness as R
    s = _read(sheet_path)
    if not apply_edit(s, op):
        return {"changed": False, "sheet": s}
    rules = P.load_rules()
    R.apply(s, rules, None, {}, app_root or None)
    _write(sheet_path, s)
    base = base_of_sheet(sheet_path)
    try:
        D.derive(s, base)
        md = CL.sidecar_mk(base, ".sheet.md")
        md.write_text(D.render_md(s), encoding="utf-8")
    except Exception:  # noqa: BLE001 - the sheet is saved; the derived files are rebuilt on the next build
        pass
    return {"changed": True, "sheet": s}


def use_version(sheet_path, n: int) -> dict:
    """Versions > Use: the current sheet becomes .v<max+1>, the chosen version the current one, then derive."""
    from .sheet import derive as D
    p = Path(sheet_path)
    stem = p.name[: -len(".json")]
    chosen = p.with_name(f"{stem}.v{int(n)}.json")
    if not chosen.exists():
        return {"used": False}
    nxt = max(versions(p) or [0]) + 1
    shutil.copyfile(p, p.with_name(f"{stem}.v{nxt}.json"))
    _atomic_copy(chosen, p)
    s = _read(p)
    base = base_of_sheet(p)
    written = D.derive(s, base)
    md = CL.sidecar_mk(base, ".sheet.md")
    md.write_text(D.render_md(s), encoding="utf-8")
    return {"used": True, "saved_as": nxt, "written": written}


def view(sheet_path) -> dict:
    s = _read(sheet_path)
    base = base_of_sheet(sheet_path)
    brief = CL.sidecar(base, ".brief.md")
    return {"sheet": s, "base": base, "versions": versions(sheet_path),
            "brief": brief.read_text(encoding="utf-8") if brief.exists() else None}


def find_call(req: dict) -> dict:
    """The sheet of the call the window is about (title and day), with its freshness."""
    root = str((req.get("project") or {}).get("root") or "")
    title = str(req.get("title") or "")
    day = (_when(req) if req.get("when") else dt.datetime.now()).strftime("%Y-%m-%d")
    p = find(root, title, day) if root and title.strip() else None
    if not p:
        return {"found": False}
    base = base_of_sheet(p)
    roots = ([root] if req.get("use_project_folder", True) is not False else []) + [
        str(s.get("path")) for s in req.get("sources") or [] if isinstance(s, dict) and s.get("path")]
    out = view(p)
    out.pop("sheet", None)
    s = _read(p)
    return {"found": True, "sheet_path": p, **out, "readiness": s.get("readiness"), "title": s.get("title"),
            "fresh": FR.check(base, roots, day)}


def site(req: dict, what: str) -> int:
    """Research a site (SheetSiteResearch): webplan, then webfetch of the ticked pages into the call's .work/web."""
    from .sheet import web as W
    support = Path(str(req.get("app_root") or "."))
    state = support / "state" / "sheet"
    state.mkdir(parents=True, exist_ok=True)
    cancel = str(state / "site-cancel")
    try:
        os.remove(cancel)
    except OSError:
        pass
    if what == "plan":
        body = {"url": req.get("url"), "depth": 2, "max_pages": 30, "respect_robots": True,
                "goal": req.get("goal") or "", "call_type": "", "audience": "", "route": req.get("route") or "api",
                "cancel_path": cancel}
    else:
        plan = copy.deepcopy(req.get("plan") or {})
        ticked = set(req.get("ticked") or [])
        for pg in plan.get("pages") or []:
            pg["planned"] = pg.get("url") in ticked
        lim = plan.get("limits") if isinstance(plan.get("limits"), dict) else {}
        lim["max_pages"] = len(ticked)
        plan["limits"] = lim
        r = request(req)
        host = re.sub(r"[^\w.-]", "_", str(plan.get("domain") or "site"))
        out_dir = CL.sidecar_mk(r["base"], ".sheet.json").parent / "web" / host     # the call's .work folder
        body = {"plan": plan, "out_dir": str(out_dir), "delay": 1.0, "cancel_path": cancel, "progress": True}
    rp = state / f"site-{what}.request.json"
    rp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return W.cli("webplan" if what == "plan" else "webfetch", str(rp))


def capture(req: dict) -> dict:
    """E5 (Windows): a page read in the Pacenote browser (the shell wrote its parts to
    <app_root>/state/sheet/browser-capture.json, never a path from the request) saved as two files in the call's
    .work/web/browser folder, contacts removed, and the stored web page source Prepare adds."""
    from .sheet import browser as BR
    from .sheet import web as W
    support = Path(str(req.get("app_root") or "."))
    cap = json.loads((support / "state" / "sheet" / "browser-capture.json").read_text(encoding="utf-8"))
    start = str(cap.get("start") or "")
    if not BR.from_input(start):
        raise ValueError("bad_address")
    r = request(req)
    folder = CL.sidecar_mk(r["base"], ".sheet.json").parent / "web" / "browser"
    page = BR.assemble(start, str(cap.get("kind") or BR.kind(start)), list(cap.get("parts") or []),
                       bool(cap.get("signed_in")), dt.datetime.now(dt.timezone.utc), folder)
    got = W.captured_sources([{"html": page["html_path"], "txt": page["text_path"], "url": page["url"],
                               "title": page["title"], "captured_at": page["captured_at"]}])["sources"][0]
    source = {"type": "web_page", "uri": page["url"], "title": got.get("title") or page["title"],
              "path": page["text_path"], "why": ["captured in the Pacenote browser"]}
    if got.get("used") == "not_used" or got.get("access") not in (None, "ok"):
        source["empty"] = True
    return {"page": {k: v for k, v in page.items()}, "source": source}


def presets(app_root: str = "") -> dict:
    from .sheet import presets as P
    rules = P.load_rules()
    return {"presets": P.all_presets(rules, app_root or None),
            "blocks": {k: {"title": v.get("title"), "fields": v.get("fields")} for k, v in (rules.get("blocks") or {}).items()},
            "default": DEFAULT_PRESET}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.sheetcall")
    ap.add_argument("cmd", choices=["prepare", "draft", "find", "view", "edit", "version", "sameday", "site", "presets",
                                    "adopt", "capture"])
    ap.add_argument("--request", default="")
    ap.add_argument("--sheet", default="")
    ap.add_argument("--op", default="")
    ap.add_argument("--n", type=int, default=0)
    ap.add_argument("--what", default="")
    ap.add_argument("--app-root", default="")
    ap.add_argument("--base", default="")
    ap.add_argument("--transcript", default="")
    ap.add_argument("--inbox", default="")
    ap.add_argument("--late", action="store_true")
    a = ap.parse_args(argv)
    req = _read(a.request) if a.request else {}

    def out(o, code=0):
        print(json.dumps(o, ensure_ascii=False), flush=True)
        return code
    try:
        if a.cmd == "prepare":
            r = prepare(req)
            return out(r, 0 if r.get("prepared") else 1)
        if a.cmd == "draft":
            return out(draft(req, a.what or "sources"))
        if a.cmd == "find":
            return out(find_call(req))
        if a.cmd == "view":
            return out(view(a.sheet))
        if a.cmd == "edit":
            return out(edit(a.sheet, _read(a.op), a.app_root))
        if a.cmd == "version":
            return out(use_version(a.sheet, a.n))
        if a.cmd == "sameday":
            from .sheet import sameday as SD
            res = SD.run({"base": req.get("base"), "route": req.get("route"), "app_root": req.get("app_root")})
            res.pop("code", None)
            return out(res)
        if a.cmd == "site":
            return site(req, a.what or "plan")
        if a.cmd == "presets":
            return out(presets(a.app_root))
        if a.cmd == "capture":
            return out(capture(req))
        return out({"adopted": adopt(a.base, a.transcript, a.late, a.inbox)})
    except (OSError, ValueError, KeyError) as e:
        return out({"error": str(e)}, 3)


if __name__ == "__main__":
    sys.exit(main())
