"""W15 (parity C13, own analysis): the call analysis job of the Mac (LiveTipsCore CallAnalysisJob, CallAnalysisRuns,
LiveTips CallAnalysisService) in the core, for a client without the Swift job (Windows).

One run for one call and one preset: the `too_short` gate, the preset's criteria in the call's language, one prompt
(`call_analysis.prompt`, the transcript cut to the character cap by the same window as CallAnalysisJob.window), one
route (the key or Claude Code, pinned by the shell), the answer validated by `call_analysis.validate` (one retry for a
malformed answer), the monthly cap on a metered route, and the validated run added in front of `<stem>.analysis.json`
(the same file as on the Mac: version 1, at most 5 runs, latest first, written 0600). Every exit before a request makes
none. A client with no organization resolves the call to the personal preset (CallAnalysisTeamType rule 5, the
default preset), source `personal`; "Analyse again with" another preset stores `person_choice` ("For me only").

C13 (slice 5): the run after every call (`auto`, CallAnalysisService.afterCall): only while the person's switch is on
(`analysisAuto` in settings.json, else CallAnalysisJob.autoDefault over the last `/v1/me` of the person signed in now,
`<state>/me-analysis.json`, call_analysis_team), and never for a call that has a run unless it is the whole of a
continued call. Sales takes its method's criteria (rules/sales.yaml): the call's method from `<stem>.sales.json`, else
the preset's `method_default`; none read means no request (`no_method_criteria`). One run of a call at a time
(`<stem>.analysis.json.lock`, a lock a crashed run never keeps); `delete` removes every run of the call (never under a
run), the call itself stays.

  python -m livetips_m0.call_analysis_run view   --md <call .md> [--user <id>]
  python -m livetips_m0.call_analysis_run run    --md <call .md> [--preset <key>] [--state <dir>]
  python -m livetips_m0.call_analysis_run auto   --md <call .md> [--state <dir>] [--user <id>]
  python -m livetips_m0.call_analysis_run delete --md <call .md>
Prints the view as JSON; `run` and `auto` add `code` ("ok", or why no run was written: auto_off, has_run, running,
too_short, month_cap, invalid_answer, key_rejected, no_credit, route_failed, unreadable, no_method_criteria) and `why`
(the AI's own words); `delete` gives `code` "deleted" or "running".
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path
from typing import List, Optional

from . import call_analysis as CA
from . import call_analysis_team as CAT
from . import call_language
from . import call_layout
from . import filelock
from .transcript import LINE_RE

RULES = Path(__file__).resolve().parents[3] / "rules" / "call-analysis.yaml"
SUFFIX = ".analysis.json"
MAX_RUNS = 5
VERSION = 1
MAX_CHARS = 24000
MONTH_CAP_USD = 2.0
SPEND_FILE = "call-analysis-spend.json"
MODEL = "claude-sonnet-5-5"
ME_LABELS = ("Я", "Me")
METERED = CA.METERED_ROUTES


# ---------- the transcript ----------

def seconds(t: str) -> Optional[int]:
    p = (t or "").split(":")
    if len(p) != 3 or not all(x.isdigit() for x in p):
        return None
    return int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2])


def _overrides(md: Path) -> dict:
    """The call's speakers.json `overrides` (line time -> the speaker the person moved it to); {} when there is none."""
    try:
        o = json.loads(call_layout.sidecar_of(str(md), ".speakers.json").read_text(encoding="utf-8"))
        ov = o.get("overrides") if isinstance(o, dict) else None
        return ov if isinstance(ov, dict) else {}
    except (OSError, ValueError):
        return {}


def parse(md: Path) -> List[dict]:
    """The raw transcript's lines ("[10:00:01] Я (uk): ..."), the person's own marked `me`: the microphone's label in
    either language, unless the person moved the line to another speaker (as the call page counts it). Names, merges
    and voice prints change no label, so they change no count."""
    out = []
    moved = _overrides(Path(md))
    for raw in Path(md).read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE_RE.match(raw)
        if m:
            t, label, _tag, lang, text = m.groups()
            out.append({"t": t, "text": text.strip(), "me": label.strip() in ME_LABELS and t not in moved, "lang": lang or ""})
    return out


def facts(lines: List[dict]) -> dict:
    a = seconds(lines[0]["t"]) if lines else None
    b = seconds(lines[-1]["t"]) if lines else None
    d = (b - a if b >= a else b + 86400 - a) if a is not None and b is not None else 0
    own = sum(1 for ln in lines if ln["me"])
    # a click is stopped by the duration only; the own-lines limit stops the automatic run only (_run)
    reason = "duration" if d < CA.MIN_DURATION_S else "own_lines" if own < CA.MIN_OWN_LINES else None
    return {"duration_s": d, "own_lines": own, "lang": CA.transcript_lang(lines), "too_short": reason == "duration",
            "limits": {"reason": reason, "minutes": max(d, 0) // 6 / 10, "own_lines": own,
                       "min_minutes": CA.MIN_DURATION_S / 60, "min_own_lines": CA.MIN_OWN_LINES}}


def window(lines: List[dict], max_chars: int = MAX_CHARS, anchors=()) -> List[dict]:
    """CallAnalysisJob.window: a call that fits goes whole; a longer one keeps whole lines by turns from the start, the
    end and around each anchor time, each line once, until nothing more fits."""
    size = [len(CA.render(ln)) + 1 for ln in lines]
    if sum(size) <= max_chars:
        return list(lines)
    n = len(lines)
    streams = [list(range(n)), list(reversed(range(n)))]
    for a in anchors:
        s = seconds(a)
        i = next((k for k, ln in enumerate(lines) if (seconds(ln["t"]) or -1) >= s), None) if s is not None else None
        if i is None:
            continue
        around = [i]
        for k in (1, 2, 3):
            around += [x for x in (i - k, i + k) if 0 <= x < n]
        streams.append(around)
    kept, used, pos, open_ = set(), 0, [0] * len(streams), set(range(len(streams)))
    while open_:
        for s in range(len(streams)):
            if s not in open_:
                continue
            while pos[s] < len(streams[s]) and streams[s][pos[s]] in kept:
                pos[s] += 1
            if pos[s] >= len(streams[s]):
                open_.discard(s)
                continue
            i = streams[s][pos[s]]
            if used + size[i] > max_chars:      # a stream whose next line does not fit stops there
                open_.discard(s)
                continue
            kept.add(i)
            used += size[i]
            pos[s] += 1
    return [lines[i] for i in sorted(kept)]


# ---------- the presets ----------

def presets() -> dict:
    import yaml
    return yaml.safe_load(RULES.read_text(encoding="utf-8")) or {}


def preset_of(rules: dict, key: str) -> Optional[dict]:
    return next((p for p in rules.get("presets") or [] if p.get("key") == key), None)


def resolved(rules: dict) -> dict:
    """A client with no organization: the personal space's preset (rule 5), the file's default."""
    key = rules.get("default_preset") or "regular"
    return {"preset": key if preset_of(rules, key) else "regular", "source": "personal"}


def source_of(preset: str, res: dict) -> str:
    """CallAnalysisRuns.source: the call's own preset keeps its source; any other is the person's choice."""
    return res["source"] if preset == res["preset"] else "person_choice"


# ---------- the runs file ----------

def runs_path(md) -> Path:
    return call_layout.sidecar_of(str(md), SUFFIX)


def lock_path(md) -> Path:
    return Path(str(runs_path(md)) + ".lock")     # a writer's lock, left out of every upload by name (sx3/migrate.is_work_lock)


def _drop(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def _holding(md):
    """The call's run lock, taken without waiting: the open file, or None when a run of this call holds it. A run that
    crashed leaves the file but no lock, so it never blocks the next one."""
    lk = lock_path(md)
    lk.parent.mkdir(parents=True, exist_ok=True)
    f = open(lk, "a+", encoding="utf-8")
    if filelock.try_lock(f):
        return f
    f.close()
    return None


def _release(f, md) -> None:
    filelock.unlock(f)
    f.close()
    _drop(lock_path(md))


class Unreadable(Exception):
    pass


def load_runs(md) -> List[dict]:
    p = runs_path(md)
    if not p.exists():
        return []
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Unreadable()
    if not isinstance(o, dict) or o.get("version") != VERSION or not isinstance(o.get("runs"), list):
        raise Unreadable()                      # not this format, or a newer app's: never replaced
    for r in o["runs"]:
        if not (isinstance(r, dict) and r.get("id") and r.get("at") and isinstance(r.get("result"), dict)):
            raise Unreadable()
    return o["runs"]


def add_run(md, run: dict) -> List[dict]:
    old = load_runs(md)
    runs = ([run] + old)[:MAX_RUNS]             # no shareable run without an organization (CallAnalysisRuns.adding)
    p = runs_path(md)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".analysis-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            json.dump({"version": VERSION, "runs": runs}, f, ensure_ascii=False, indent=2, sort_keys=True)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return runs


# ---------- the month's spend ----------

def spent(state: Optional[Path], now: dt.datetime) -> float:
    if not state:
        return 0.0
    try:
        o = json.loads((Path(state) / SPEND_FILE).read_text(encoding="utf-8"))
        return float(o.get("usd") or 0) if o.get("month") == now.strftime("%Y-%m") else 0.0
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0


def add_spend(state: Optional[Path], now: dt.datetime, usd: float) -> None:
    if not state or not usd or usd <= 0:
        return
    Path(state).mkdir(parents=True, exist_ok=True)
    total = spent(state, now) + usd
    (Path(state) / SPEND_FILE).write_text(json.dumps({"month": now.strftime("%Y-%m"), "usd": total}, sort_keys=True), encoding="utf-8")


# ---------- the job ----------

# ---------- the Sales method (CallAnalysisService.methodCriteria) ----------

def output_lang(md, f: dict) -> str:
    """PB-381: the language the analysis is written in: the call's output language when the person chose one
    (rules/output_language.yaml, any language of the list), else the language most lines are in."""
    try:
        chosen = call_language.read_sidecar(md)["output_language"]
    except (OSError, ValueError, KeyError, TypeError):
        chosen = None
    return chosen or f["lang"]


def _methods(lang: str) -> List[dict]:
    from . import sales
    from .rules import Rules
    try:
        return sales.methods_json(Rules(), lang).get("methods") or []
    except Exception:  # noqa: BLE001  (no rules read: no method, so no Sales run)
        return []


def method_for(md, preset: dict, lang: str):
    """The call's method (rules/sales.yaml key) from `<stem>.sales.json`, else the preset's `method_default`, with its
    criteria [{key, name, explain}] in the call's language; no criteria when the engine does not know the method."""
    key = ""
    try:
        o = json.loads(call_layout.sidecar_of(str(md), ".sales.json").read_text(encoding="utf-8"))
        key = o.get("method") if isinstance(o, dict) and isinstance(o.get("method"), str) else ""
    except (OSError, ValueError):
        pass
    key = key or str(preset.get("method_default") or "")
    m = next((x for x in _methods(lang) if x.get("key") == key), None)
    return key, [{"key": c["key"], "name": c.get("name", ""), "explain": c.get("explain", "")} for c in (m or {}).get("criteria") or []]


# ---------- the run after every call ----------

def auto_on_for(data, user: str) -> bool:
    """CallAnalysisJob.autoOn: `analysisAuto` in `<data>/settings.json` as the person left it, else the default of the
    last `/v1/me` of `user` (never another person's, never signed out)."""
    setting = None
    try:
        o = json.loads((Path(data) / "settings.json").read_text(encoding="utf-8"))
        setting = o.get("analysisAuto") if isinstance(o, dict) else None
    except (OSError, ValueError):
        pass
    if isinstance(setting, bool):
        return setting
    return CAT.auto_default(CAT.read_cache(Path(data) / "state", user) if user else None)


def auto(md, data, user: str = "", state: Optional[Path] = None, ask=None, now: Optional[dt.datetime] = None,
         route: Optional[str] = None) -> dict:
    """The run after a call (trigger auto)."""
    return run(md, None, state or Path(data) / "state", ask, now, route=route, trigger="auto", auto_on=auto_on_for(data, user))


def delete(md) -> dict:
    """A9 (7.3): every run of the call goes, the call stays; never while a run of this call holds its lock."""
    md = Path(md)
    f = _holding(md)
    if f is None:
        return dict(view(md), ok=False, code="running")
    try:
        _drop(runs_path(md))
    finally:
        _release(f, md)
    if runs_path(md).exists():
        return dict(view(md), ok=False, code="failed")
    return dict(view(md), code="deleted")


def view(md, data=None, user: str = "") -> dict:
    """What the call page shows: the runs (latest first, each with the preset's names and criteria names in the call's
    language), the presets for "Analyse again with", and whether the call is long enough; with `data`, the person's
    after-call switch as it resolves (`auto`) and as they left it (`auto_setting`, None: the default)."""
    md = Path(md)
    rules = presets()
    lines = parse(md) if md.is_file() else []
    f = facts(lines)
    lang = f["lang"] if f["lang"] in ("en", "uk") else "en"
    try:
        runs = load_runs(md)
        unreadable = False
    except Unreadable:
        runs, unreadable = [], True
    names = {}
    for p in rules.get("presets") or []:
        for c in p.get("criteria") or []:
            names[(p["key"], c["key"])] = CA._text(c, "name", lang)
    if any(str(c.get("criterion", "")).startswith(CA.METHOD_PREFIX) for r in runs for c in r["result"].get("criteria") or []):
        for m in _methods(lang):
            for c in m.get("criteria") or []:
                for p in rules.get("presets") or []:
                    if p.get("method_criteria"):
                        names[(p["key"], CA.METHOD_PREFIX + m["key"] + "." + c["key"])] = c.get("name", "")
    shown = []
    for r in runs:
        p = preset_of(rules, r.get("preset", "")) or {}
        res = r["result"]
        shown.append({"id": r["id"], "at": r["at"], "preset": r.get("preset", ""), "preset_name": CA._text(p, "name", lang) if p else r.get("preset", ""),
                      "for_me_only": r.get("preset_source") == "person_choice", "route": r.get("route", ""),
                      "state": res.get("state", ""), "score": res.get("score"), "summary": res.get("summary", ""),
                      "went_well": [names.get((r.get("preset"), k), k) for k in res.get("went_well") or []],
                      "next_time": [names.get((r.get("preset"), k), k) for k in res.get("next_time") or []],
                      "criteria": [dict(c, name=names.get((r.get("preset"), c.get("criterion")), c.get("criterion", "")))
                                   for c in res.get("criteria") or []]})
    out = {"ok": True, "runs": shown, "unreadable": unreadable, "too_short": f["too_short"], "limits": f["limits"],
            "default": resolved(rules)["preset"],
            "presets": [{"key": p["key"], "name": CA._text(p, "name", lang), "needs_method": bool(p.get("method_criteria"))}
                        for p in rules.get("presets") or []]}
    if data is not None:
        try:
            o = json.loads((Path(data) / "settings.json").read_text(encoding="utf-8"))
            setting = o.get("analysisAuto") if isinstance(o, dict) else None
        except (OSError, ValueError):
            setting = None
        out["auto_setting"] = setting if isinstance(setting, bool) else None
        out["auto"] = auto_on_for(data, user)
    return out


def run(md, preset: Optional[str] = None, state: Optional[Path] = None, ask=None, now: Optional[dt.datetime] = None,
        method_key: str = "", method=(), route: Optional[str] = None, trigger: str = "click", auto_on: bool = True,
        whole_call: bool = False) -> dict:
    """One run (CallAnalysisJob.run). `trigger` "click" (the call page) or "auto" (after the call: only with `auto_on`,
    never for a call that has a run unless `whole_call`). `ask(system, user)` gives {"ok", "text", "model", "route",
    "usd"} or {"ok": False, "error"}; by default call_analysis.ask_once."""
    md = Path(md)
    if trigger == "auto" and not auto_on:
        return {"ok": False, "code": "auto_off"}
    if not md.is_file():
        return {"ok": False, "code": "no_transcript"}
    f = _holding(md)
    if f is None:
        return {"ok": False, "code": "running"}
    try:
        return _run(md, preset, state, ask, now, method_key, method, route, trigger, whole_call)
    finally:
        _release(f, md)


def _run(md: Path, preset, state, ask, now, method_key, method, route, trigger, whole_call) -> dict:
    now = now or dt.datetime.now().astimezone()
    rules = presets()
    res = resolved(rules)
    key = preset or res["preset"]
    p = preset_of(rules, key)
    if not p:
        return {"ok": False, "code": "no_preset"}
    try:
        old = load_runs(md)
    except Unreadable:
        return {"ok": False, "code": "unreadable"}
    if trigger == "auto" and old and not whole_call:
        return {"ok": False, "code": "has_run"}
    lines = parse(md)
    f = facts(lines)
    if f["too_short"] or (trigger == "auto" and f["limits"]["reason"]):     # few own lines stop the automatic run only
        return {"ok": False, "code": "too_short", "limits": f["limits"]}
    lang = output_lang(md, f)
    if p.get("method_criteria") and not method:
        method_key, method = method_for(md, p, lang if lang in ("en", "uk") else "en")     # fixed criteria texts
    its = CA.items(p, method_key, method, lang)
    if its is None:
        return {"ok": False, "code": "no_method_criteria"}
    sent = window(lines)
    pr = CA.prompt(p, its, sent, max_chars=MAX_CHARS + 1, lang=lang)
    ask = ask or (lambda s, u: CA.ask_once(s, u, MODEL))
    criteria = [{"key": i["key"], "weight": i["weight"], "na_allowed": i["na_allowed"]} for i in its]
    vlines = [{"t": ln["t"], "text": ln["text"]} for ln in lines]
    pinned = route or os.environ.get("LT_AI_ROUTE") or "api"      # the shell pins one route: the key or Claude Code
    for _attempt in (1, 2):
        if pinned in METERED and spent(state, now) >= MONTH_CAP_USD:
            return {"ok": False, "code": "month_cap"}             # a metered route over the month's cap is not asked
        a = ask(pr["system"], pr["user"])
        if not a.get("ok"):
            why = str(a.get("error") or "")
            low = why.lower()
            code = "key_rejected" if ("401" in low or "403" in low or "invalid x-api-key" in low or "authentication" in low) \
                else "no_credit" if ("credit" in low or "quota" in low or "billing" in low) else "route_failed"
            return {"ok": False, "code": code, "why": why[:300]}
        route = a.get("route") or pinned
        if route in METERED and a.get("usd"):
            add_spend(state, now, float(a["usd"]))
        ans = CA.parse_answer(a.get("text") or "")
        v = CA.validate(ans, criteria, vlines, {}, f["duration_s"], max(f["own_lines"], CA.MIN_OWN_LINES)) if ans is not None else None
        if v is None:
            continue
        stored = {"id": str(uuid.uuid4()), "at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "preset": key, "preset_source": source_of(key, res), "route": route, "model": a.get("model") or route,
                  "result": v}
        try:
            add_run(md, stored)
        except Unreadable:
            return {"ok": False, "code": "unreadable"}
        except OSError as e:
            return {"ok": False, "code": "write_failed", "why": str(e)[:200]}
        return dict(view(md), code="ok")   # by hand the own-lines limit never stops it; thin_evidence still applies
    return {"ok": False, "code": CA.INVALID_ANSWER}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["view", "run", "auto", "delete"])
    ap.add_argument("--md", required=True, type=Path)
    ap.add_argument("--preset", default="")
    ap.add_argument("--state", type=Path)
    ap.add_argument("--user", default="")
    a = ap.parse_args(argv)
    data = Path(os.environ["LT_SUPPORT_DIR"]) if os.environ.get("LT_SUPPORT_DIR") else (a.state.parent if a.state else None)
    try:
        if a.op == "view":
            out = view(a.md, data, a.user)
        elif a.op == "delete":                   # "running" is an outcome the page shows, not an error
            out = delete(a.md)
            out = dict(out, ok=True) if out.get("code") in ("deleted", "running") else dict(out, error="The analysis was not deleted")
        else:                                    # a skip or a failure is the run's outcome: the page shows it by code
            r = run(a.md, a.preset or None, a.state) if a.op == "run" else auto(a.md, data or Path("."), a.user, a.state)
            out = r if r.get("ok") else dict(view(a.md, data, a.user), code=r.get("code", "failed"), why=r.get("why", ""))
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "code": "failed", "why": str(e)[:300]}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
