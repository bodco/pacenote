"""What's new on Windows (W15, parity E6): the Mac's WhatsNew rules (LiveTipsCore/WhatsNew.swift) over
rules/whatsnew-windows.yaml. After an update the window shows the items newer than the last version this person
saw and not newer than the running one, newest first; a first start saves the running version and shows nothing
(the Mac's onboarding does the same for a new person); Settings > Help > What's new lists every item by version.

    python -m livetips_m0.whats_new view --current <x.y.z> [--lang en|uk]
    python -m livetips_m0.whats_new seen --current <x.y.z>
Prints one JSON line {ok, pending: [{id, version, title, body}], history: [{version, items}], last_seen}.
The last seen version is kept in <support>/state/whatsnew.json.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml

from .rules import DEFAULT_RULES
from .window_actions import support_dir

FILE = "whatsnew-windows.yaml"
FACTS = {"os:windows"}


def vt(v: str) -> tuple:
    """AppVersion's order: numbers part by part; anything that is not a version sorts first."""
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(p) for p in parts[:3]) + (0,) * (3 - len(parts[:3])) if parts else (-1,)


def items(path: Path = None) -> list:
    try:
        d = yaml.safe_load((path or DEFAULT_RULES / FILE).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for x in d.get("items") or []:
        if isinstance(x, dict) and x.get("id") and x.get("version"):
            w = [c.strip() for c in str(x.get("when") or "").split(",") if c.strip() and c.strip() != "always"]
            out.append({"id": str(x["id"]), "version": str(x["version"]), "when": w, "setup_step": x.get("setup_step"),
                        "title_en": str(x.get("title_en") or ""), "title_uk": str(x.get("title_uk") or ""),
                        "body_en": str(x.get("body_en") or ""), "body_uk": str(x.get("body_uk") or "")})
    return out


def applies(i: dict, facts=FACTS) -> bool:
    return all(c in facts for c in i["when"]) and not i.get("setup_step")


def pending(xs: list, last_seen, current: str, facts=FACTS) -> list:
    """WhatsNew.pending: newer than last seen, not newer than current, applying here; newest first."""
    if not last_seen:
        return []
    got = [i for i in xs if vt(last_seen) < vt(i["version"]) <= vt(current) and applies(i, facts)]
    return sorted(got, key=lambda i: vt(i["version"]), reverse=True)


def history(xs: list, facts=FACTS) -> list:
    """WhatsNew.history: every item grouped by version, newest first."""
    order, by = [], {}
    for i in xs:
        if not applies(i, facts):
            continue
        if i["version"] not in by:
            order.append(i["version"])
        by.setdefault(i["version"], []).append(i)
    return [{"version": v, "items": by[v]} for v in sorted(order, key=vt, reverse=True)]


def state_path() -> Path:
    return support_dir() / "state" / "whatsnew.json"


def last_seen():
    try:
        v = json.loads(state_path().read_text(encoding="utf-8")).get("lastSeen")
        return v if isinstance(v, str) and v else None
    except (OSError, ValueError, AttributeError):
        return None


def save(version: str) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"lastSeen": version}), encoding="utf-8", newline="")
    os.replace(tmp, p)


def shown(i: dict, lang: str) -> dict:
    uk = lang == "uk"
    return {"id": i["id"], "version": i["version"], "title": i["title_uk" if uk else "title_en"],
            "body": i["body_uk" if uk else "body_en"]}


def view(current: str, lang: str = "en", path: Path = None) -> dict:
    xs = items(path)
    seen = last_seen()
    if seen is None:                 # a first start: nothing to show, the running version is the start
        save(current)
    return {"pending": [shown(i, lang) for i in pending(xs, seen, current)],
            "history": [{"version": h["version"], "items": [shown(i, lang) for i in h["items"]]} for h in history(xs)],
            "last_seen": seen or current}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.whats_new")
    ap.add_argument("op", choices=["view", "seen"])
    ap.add_argument("--current", required=True)
    ap.add_argument("--lang", default="en")
    a = ap.parse_args(argv)
    try:
        if vt(a.current) == (-1,):
            raise ValueError("not a version: " + a.current)
        if a.op == "seen":
            if vt(a.current) > vt(last_seen() or ""):
                save(a.current)
            out = {"ok": True, "last_seen": last_seen()}
        else:
            out = {"ok": True, **view(a.current, a.lang)}
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": str(e)[:300]}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
