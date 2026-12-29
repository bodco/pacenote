"""The Statistics screen's numbers (W15, parity E3; the Mac's LiveTips/StatsScreen.swift, CallStats.swift and
CallMetrics in HomeStats.swift, same rules): a period (this week, last week, this month, the last 30 days, today or
chosen days), the same days one period back to compare with, the minutes of every day, the calls of the period, how
they went, the period in short and the AI spend of this month.

  python -m livetips_m0.call_stats --period week [--from D --to D] [--day D] [--sales] [--me Me] [--ledger P] [--cap N]
stdin: {"calls": [{"id", "date": "YYYY-MM-DD", "time": "HH:MM" | null, "title", "minutes": n | null}], "root": <project>}
       (the shell's own list of calls, so this screen counts the calls Home shows).
Prints one JSON line with the numbers; the window words and draws them.

A week runs Monday to Sunday. The bars cover the whole period; the numbers count what has happened so far, and the
period before covers the same stretch one period back (a week: the same days of the week before).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import call_layout, call_lists
from .transcript import LINE_RE

PERIODS = ("week", "lastweek", "month", "30", "today", "custom")


def _date(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def _month_add(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.month - 1 + n, 12)
    return dt.date(d.year + y, m + 1, 1)


def period_range(period: str, today: dt.date, frm: Optional[dt.date] = None, to: Optional[dt.date] = None):
    """[start, end) of the bars (StatsScreen.range)."""
    ws = today - dt.timedelta(days=today.weekday())
    if period == "today":
        return today, today + dt.timedelta(days=1)
    if period == "lastweek":
        return ws - dt.timedelta(days=7), ws
    if period == "month":
        s = today.replace(day=1)
        return s, _month_add(s, 1)
    if period == "30":
        return today - dt.timedelta(days=29), today + dt.timedelta(days=1)
    if period == "custom" and frm and to:
        a, b = min(frm, to), max(frm, to)
        return a, b + dt.timedelta(days=1)
    return ws, ws + dt.timedelta(days=7)


def back(period: str, start: dt.date, end: dt.date, day: bool):
    """How far the period before lies (StatsScreen.model `back`): a function from a date to the same date before."""
    if day or period == "today":
        return lambda d: d - dt.timedelta(days=1)
    if period in ("week", "lastweek"):
        return lambda d: d - dt.timedelta(days=7)
    if period == "month":
        def m(d):
            p = _month_add(d.replace(day=1), -1)
            last = (_month_add(p, 1) - dt.timedelta(days=1)).day
            return p.replace(day=min(d.day, last))
        return m
    span = end - start
    return lambda d: d - span


def _stamp(c: dict) -> dt.datetime:
    t = c.get("time") or "00:00"
    try:
        h, mi = (int(x) for x in t.split(":")[:2])
    except ValueError:
        h, mi = 0, 0
    return dt.datetime.combine(_date(c["date"]), dt.time(h, mi))


def duration_min(md: Path) -> float:
    """Minutes between the first and the last line of the transcript (CallHistory.duration)."""
    first = last = None
    try:
        for raw in md.read_text(encoding="utf-8", errors="replace").splitlines():
            m = LINE_RE.match(raw)
            if not m:
                continue
            h, mi, s = (int(x) for x in m.group(1).split(":"))
            v = h * 3600 + mi * 60 + s
            first = v if first is None else first
            last = v
    except OSError:
        return 0.0
    return max(0.0, (last - first) / 60.0) if first is not None else 0.0


def metrics(md: Path, me: str) -> dict:
    """CallMetrics: the talk share (with more than 50 words), decisions and open questions of the call picture."""
    out = {"talk_share": None, "decisions": 0, "unanswered": 0, "has_picture": False}
    try:
        text = md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    words = mine = 0
    for raw in text.splitlines():
        m = LINE_RE.match(raw)
        if not m:
            continue
        n = len(m.group(5).split())
        words += n
        if m.group(2).strip() == me:
            mine += n
    if words > 50:
        out["talk_share"] = mine / words
    sits = call_lists.situations(md)
    lists = call_lists.read(md)
    if sits or any(lists.get(k) for k in ("decisions", "tasks", "risks")):
        out["has_picture"] = True
        out["decisions"] = len(lists.get("decisions") or [])
        last = next((s for s in reversed(sits) if s.get("source") != "call_page"), sits[-1] if sits else {})
        asks = last.get("asks") or []
        out["unanswered"] = len([a for a in asks if isinstance(a, dict) and a.get("type") != "update"
                                 and a.get("unheard") is not True and a.get("what")])
    return out


def sales_known(md: Path):
    p = call_layout.sidecar_of(md, ".sales.json")
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cs = o.get("criteria") or []
    return {"method": str(o.get("method") or "").upper(), "known": len([c for c in cs if c.get("state") == "known"]),
            "total": len(cs)}


def month_spend(ledger: Optional[str], today: dt.date) -> float:
    """The month's Claude spend from the tips engine's counter (cost.BudgetGuard, state/spend.json on Windows; {"YYYY-MM": usd})."""
    if not ledger:
        return 0.0
    try:
        return float(json.loads(Path(ledger).read_text(encoding="utf-8")).get(today.strftime("%Y-%m"), 0.0))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0.0


def compute(calls: List[dict], root: Path, period: str, today: dt.date, now: dt.datetime, me: str = "Me",
            frm=None, to=None, day=None, sales_only=False, ledger=None, cap=0.0, scope=None, names=None) -> dict:
    live = Path(root) / "live"
    rows = []
    for c in calls:
        try:
            when = _stamp(c)
        except (KeyError, ValueError):
            continue
        md = next(iter(sorted(live.rglob(c["id"]))), None) if live.exists() else None
        rows.append({"c": c, "when": when, "md": md})
    for r in rows:
        md = r["md"]
        r["sales"] = bool(md and call_layout.sidecar_of(md, ".sales.json").exists())
        mins = r["c"].get("minutes")
        r["minutes"] = float(mins) if isinstance(mins, (int, float)) else (duration_min(md) if md else 0.0)
        r["prepared"] = bool(md and call_layout.sidecar_of(md, ".brief.md").exists())
    if sales_only:
        rows = [r for r in rows if r["sales"]]
    if scope is not None:      # PB-450: one project, or the projects of one workspace (the Mac's scope menu)
        rows = [r for r in rows if (r["c"].get("project") or "") in scope]
    rs, re_ = period_range(period, today, frm, to)
    start, end = (day, day + dt.timedelta(days=1)) if day else (rs, re_)
    dts = lambda d: dt.datetime.combine(d, dt.time())  # noqa: E731
    this = sorted([r for r in rows if dts(start) <= r["when"] < dts(end)], key=lambda r: r["when"])
    shown_end = min(dts(end), now)
    b = back(period, start, end, day is not None)
    ps = dts(b(start))
    pe = ps + (max(shown_end, dts(start)) - dts(start))
    prev = [r for r in rows if ps <= r["when"] < pe]
    bars = []
    d = rs
    while d < re_:
        on = [r for r in rows if dts(d) <= r["when"] < dts(d + dt.timedelta(days=1))]
        parts: dict = {}
        for r in on:      # PB-450: the day's minutes by project, as the colours of the Mac's chart; "" is the rest
            k = r["c"].get("project") or ""
            parts[k] = parts.get(k, 0.0) + r["minutes"]
        bars.append({"date": d.isoformat(), "minutes": round(sum(r["minutes"] for r in on), 1), "calls": len(on),
                     "parts": [{"key": k, "minutes": round(m, 1)} for k, m in parts.items()]})
        d += dt.timedelta(days=1)
    totals: dict = {}
    for b in bars:
        for part in b["parts"]:
            totals[part["key"]] = totals.get(part["key"], 0.0) + part["minutes"]
    legend = [{"key": k, "name": (names or {}).get(k, "") if k else ""} for k in sorted(totals, key=lambda k: (k == "", -totals[k], k))]
    for r in this:
        r["m"] = metrics(r["md"], me) if r["md"] else metrics(Path("-"), me)
    mins = sum(r["minutes"] for r in this)
    shares = [r["m"]["talk_share"] for r in this if r["m"]["talk_share"] is not None]

    def per_call(xs):
        return round(sum(r["m"]["decisions"] for r in xs) / len(xs), 1) if xs else None
    by_day = {}
    for r in this:
        k = r["when"].date().isoformat()
        e = by_day.setdefault(k, {"date": k, "minutes": 0.0, "calls": 0})
        e["minutes"] += r["minutes"]
        e["calls"] += 1
    busiest = max(by_day.values(), key=lambda e: e["minutes"]) if by_day and not day and period != "today" else None
    longest = max(this, key=lambda r: r["minutes"]) if this else None
    sales = [r for r in this if r["sales"]]
    known = [k for k in (sales_known(r["md"]) for r in sales if r["md"]) if k and k["total"]]
    return {
        "ok": True,
        "range": {"start": rs.isoformat(), "end": re_.isoformat()},
        "period": {"start": start.isoformat(), "end": end.isoformat(), "kind": "day" if (day or period == "today") else
                   "week" if period in ("week", "lastweek") else "month" if period == "month" else "period"},
        "this": {"calls": len(this), "minutes": round(mins, 1), "prepared": len([r for r in this if r["prepared"]])},
        "prev": {"calls": len(prev), "minutes": round(sum(r["minutes"] for r in prev), 1)},
        "busiest": {**busiest, "minutes": round(busiest["minutes"])} if busiest else None,
        "bars": bars,
        "legend": legend,
        "calls": [{"id": r["c"]["id"], "title": r["c"].get("title") or "", "date": r["when"].date().isoformat(),
                   "time": r["c"].get("time"), "minutes": round(r["minutes"], 1), "prepared": r["prepared"],
                   "sales": r["sales"], "project": r["c"].get("project") or ""} for r in this],
        "quality": {"talk_share": round(sum(shares) / len(shares), 3) if shares else None,
                    "no_decision": len([r for r in this if r["m"]["has_picture"] and r["m"]["decisions"] == 0]),
                    "unanswered": sum(r["m"]["unanswered"] for r in this),
                    "per_call_prepared": per_call([r for r in this if r["prepared"]]),
                    "per_call_unprepared": per_call([r for r in this if not r["prepared"]])},
        "short": {"average": round(mins / len(this), 1) if this else None,
                  "longest": {"title": longest["c"].get("title") or "", "minutes": round(longest["minutes"], 1)}
                  if longest and longest["minutes"] > 0 else None,
                  "sales": len(sales),
                  "sales_known": {"method": next((k["method"] for k in known if k["method"]), ""),
                                  "known": sum(k["known"] for k in known), "total": sum(k["total"] for k in known)}
                  if known else None},
        "ai": {"spent": round(month_spend(ledger, today), 2), "cap": cap},
    }


def with_projects(calls: List[dict], default: str = "", scope: str = ""):
    """PB-450: every call gets the colour key of its project (the one its title names, else the window's own, as the
    Day screen reads it: day_plan._title_project). The scope "p:<slug>" or "w:<workspace>" says which projects stay."""
    from . import day_plan
    try:
        reg = day_plan.reg_projects()
        workspaces = _workspaces_of()
    except Exception:  # noqa: BLE001 - no registry: no project, every call is grey
        reg, workspaces = [], {}
    own = "project:" + default if default else ""
    out = [{**c, "project": day_plan._title_project(c.get("title") or "", reg) or own} for c in calls if isinstance(c, dict)]
    names = {"project:" + slug: name or slug for slug, name, _ in reg}
    keep = None
    if scope.startswith("p:"):
        keep = {"project:" + scope[2:]}
    elif scope.startswith("w:"):
        keep = {"project:" + s for s, w in workspaces.items() if w == scope[2:]}
    return out, keep, names


def _workspaces_of() -> dict:
    from . import day_plan, projects as P
    return {str(p["slug"]): str(p.get("workspace") or "") for p in P.Registry(day_plan.support_dir()).projects if p.get("slug")}


def scopes_of() -> dict:
    """The scope menu of the Mac's statistics: the projects (not archived) and the workspaces."""
    from . import day_plan, projects as P
    try:
        r = P.Registry(day_plan.support_dir())
        return {"projects": sorted(({"slug": str(p["slug"]), "name": str(p.get("name") or p["slug"])} for p in r.projects
                                    if p.get("slug") and p.get("status") != "archived"), key=lambda x: x["name"].lower()),
                "workspaces": sorted(str(w["name"]) for w in r.workspaces if w.get("name"))}
    except Exception:  # noqa: BLE001
        return {"projects": [], "workspaces": []}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", default="week", choices=PERIODS)
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--day")
    ap.add_argument("--sales", action="store_true")
    ap.add_argument("--me", default="Me")
    ap.add_argument("--ledger")
    ap.add_argument("--cap", type=float, default=0.0)
    ap.add_argument("--now")
    ap.add_argument("--project", default="", help="the project of a call whose title names none (the window's own)")
    ap.add_argument("--scope", default="", help="p:<slug> or w:<workspace>: only these calls")
    a = ap.parse_args(argv)
    try:
        req = json.loads(sys.stdin.read() or "{}")
        now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now()
        calls, scope, names = with_projects(req.get("calls") or [], a.project, a.scope)
        out = compute(calls, Path(req.get("root") or "."), a.period, now.date(), now, a.me,
                      _date(a.frm) if a.frm else None, _date(a.to) if a.to else None, _date(a.day) if a.day else None,
                      a.sales, a.ledger, a.cap, scope, names)
        out["scopes"] = scopes_of()
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
