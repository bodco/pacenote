"""Open the meeting in the right place (W15, parity D11; the Mac's LiveTipsCore/MeetingLaunch.swift and
LiveTips/MeetingLauncher.swift, same rules): the link tells the platform, this computer tells the ways it can open
(Chrome profiles by their email, the Google Meet app of a profile, the Teams and Zoom apps, the default browser), and
the person's own past choices rank them. A series with a way that worked opens at once; anything new asks once.

  python -m livetips_m0.meeting_launch plan   --link <url> [--series s] [--organizer domain] [--invited a,b]
  python -m livetips_m0.meeting_launch record --link <url> --way <id> [--series s] [--organizer d] [--wrong]
Prints one JSON line: plan {ok, platform, auto, ways: [{id, kind, profile, account, label, argv | url}]};
record {ok}. The shell runs `argv` (Chrome with a profile) or opens `url` (an app's own link, the browser).
History: <support>/meeting-launches.json (the Mac's file name).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import functools
import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MEET_APP_ID = "kjgfgldnnfoeklkmfkjfagphfepbbdan"  # the Google Meet web app Chrome installs


def platform_of(link: str) -> str:
    l = (link or "").lower()
    if "meet.google.com" in l:
        return "meet"
    if "teams.microsoft.com" in l or "teams.live.com" in l:
        return "teams"
    if "zoom.us" in l or l.startswith("zoommtg:"):
        return "zoom"
    return "other"


class Way:
    def __init__(self, kind: str, profile: str = "", account: str = ""):
        self.kind = kind
        self.profile = profile.lower()
        a = account.lower()
        self.account = "" if a == self.profile else a

    @property
    def join_as(self) -> str:
        return self.account or (self.profile if "@" in self.profile else "")

    @property
    def id(self) -> str:
        if not self.profile:
            return self.kind
        return self.kind + ":" + self.profile + ("|" + self.account if self.account else "")

    @staticmethod
    def from_id(s: str):
        kind, _, rest = s.partition(":")
        if kind not in ("chrome", "meetApp", "teamsApp", "zoomApp", "browser"):
            return None
        prof, _, acct = rest.partition("|")
        return Way(kind, prof, acct)

    def __eq__(self, o):
        return isinstance(o, Way) and o.id == self.id

    def __hash__(self):
        return hash(self.id)


def parse_local_state(text: str) -> list:
    """Chrome's Local State: profile.info_cache -> [{dir, name, email, accounts}], sorted by folder."""
    try:
        cache = json.loads(text)["profile"]["info_cache"]
    except (ValueError, KeyError, TypeError):
        return []
    out = [{"dir": d, "name": v.get("name") or d, "email": (v.get("user_name") or "").lower(), "accounts": []}
           for d, v in cache.items() if isinstance(v, dict)]
    return sorted(out, key=lambda p: (len(p["dir"]), p["dir"]))


def accounts_of(prefs_text: str) -> list:
    try:
        return [(a.get("email") or "").lower() for a in json.loads(prefs_text).get("account_info", []) if a.get("email")]
    except (ValueError, AttributeError):
        return []


def key_of(p: dict) -> str:
    return p["email"] or p["name"].lower()


def profile_dir(key: str, profiles: list):
    k = key.lower()
    for p in profiles:
        if p["email"] and p["email"] == k:
            return p["dir"]
    for p in profiles:
        if not p["email"] and p["name"].lower() == k:
            return p["dir"]
    return None


def ways(platform: str, profiles: list, meet_dirs=(), teams_app=False, zoom_app=False, invited=()) -> list:
    inv = [a.lower() for a in invited if "@" in a]
    w = []

    def add(x):
        if x not in w:
            w.append(x)
    if platform == "meet":
        apps = [p for p in profiles if p["dir"] in meet_dirs]
        if not inv:
            for p in apps:
                add(Way("meetApp", key_of(p)))
        for a in inv:
            knows = [p for p in apps if p["email"] == a or a in p["accounts"]]
            for p in knows + [p for p in apps if p not in knows]:
                add(Way("meetApp", key_of(p), a))
        for p in profiles:
            known = [a for a in inv if a == p["email"] or a in p["accounts"]]
            if not known:
                add(Way("chrome", key_of(p)))
            for a in known:
                add(Way("chrome", key_of(p), a))
    else:
        if platform == "teams" and teams_app:
            add(Way("teamsApp"))
        if platform == "zoom" and zoom_app:
            add(Way("zoomApp"))
        for p in profiles:
            add(Way("chrome", key_of(p)))
    add(Way("browser"))
    return w


def rank(ws: list, history: list, platform: str, series: str, organizer: str, invited=(), pinned=None):
    """LaunchRanking.rank: (ordered ways, auto)."""
    inv = {a.lower() for a in invited}
    mine = [h for h in history if h.get("platform") == platform]

    def score(w):
        s = [h for h in mine if h.get("way") == w.id and series and h.get("series") == series]
        o = [h for h in mine if h.get("way") == w.id and organizer and h.get("organizer") == organizer and h.get("ok")]
        a = [h for h in mine if h.get("way") == w.id and h.get("ok")]
        s_ok = sum(1 for h in s if h.get("ok"))
        last_bad = bool(s) and not s[-1].get("ok")
        latest = max([h.get("at", "") for h in s + o + a] or [""])
        return (-1 if last_bad else s_ok, len(o), len(a), 1 if w.join_as in inv else 0, latest)
    idx = {w.id: i for i, w in enumerate(ws)}

    def cmp(x, y):
        if pinned == x.id:
            return -1
        if pinned == y.id:
            return 1
        a, b = score(x), score(y)
        if a != b:
            return -1 if a > b else 1
        return idx[x.id] - idx[y.id]
    order = sorted(ws, key=functools.cmp_to_key(cmp))
    if not order:
        return [], False
    if pinned == order[0].id:
        return order, True
    sc = score(order[0])
    return order, sc[0] > 0 or (sc[0] == 0 and sc[1] > 0)


def set_query(link: str, name: str, value: str) -> str:
    u = urlsplit(link)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != name] + [(name, value)]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), u.fragment))


def zoom_app(link: str):
    u = urlsplit(link)
    if not (u.hostname or "").endswith("zoom.us"):
        return None
    parts = [p for p in u.path.split("/") if p]
    for i, p in enumerate(parts):
        if p in ("j", "w", "s") and i + 1 < len(parts):
            q = [("action", "join"), ("confno", parts[i + 1])]
            pwd = dict(parse_qsl(u.query)).get("pwd")
            if pwd:
                q.append(("pwd", pwd))
            return "zoommtg://zoom.us/join?" + urlencode(q)
    return None


def teams_app(link: str) -> str:
    i = link.find("teams.microsoft.com/")
    return "msteams:/" + link[i + len("teams.microsoft.com/"):] if i >= 0 else link


def url_for(link: str, w: Way) -> str:
    p = platform_of(link)
    if p == "meet" and w.kind in ("chrome", "meetApp"):
        return set_query(link, "authuser", w.join_as) if w.join_as else link
    if p == "teams" and w.kind in ("chrome", "browser"):
        return set_query(set_query(link, "msLaunch", "false"), "suppressPrompt", "true")
    if p == "zoom" and w.kind == "zoomApp":
        return zoom_app(link) or link
    if p == "teams" and w.kind == "teamsApp":
        return teams_app(link)
    return link


def label(w: Way, lang: str = "en") -> str:
    uk = lang == "uk"
    if w.kind == "chrome":
        return ("Chrome, " if not uk else "Chrome, ") + (w.profile or "") + (f" ({w.account})" if w.account else "")
    if w.kind == "meetApp":
        return ("Google Meet app, " if not uk else "Застосунок Google Meet, ") + w.profile + (f" ({w.account})" if w.account else "")
    if w.kind == "teamsApp":
        return "Microsoft Teams" if not uk else "Застосунок Microsoft Teams"
    if w.kind == "zoomApp":
        return "Zoom" if not uk else "Застосунок Zoom"
    return "Default browser" if not uk else "Браузер за замовчуванням"


# ---- this computer (Windows; on another OS only the default browser)

def chrome_exe():
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if p.exists():
                return str(p)
    return None


def chrome_data():
    la = os.environ.get("LOCALAPPDATA")
    return Path(la) / "Google" / "Chrome" / "User Data" if la else None


def _scheme_registered(name: str) -> bool:
    if os.name != "nt":
        return False
    import winreg  # noqa: PLC0415
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_CLASSES_ROOT):
        try:
            with winreg.OpenKey(root, rf"Software\Classes\{name}\shell\open\command" if root == winreg.HKEY_CURRENT_USER else rf"{name}\shell\open\command"):
                return True
        except OSError:
            continue
    return False


def environment():
    exe, data = chrome_exe(), chrome_data()
    profiles, meet = [], []
    if exe and data and (data / "Local State").exists():
        profiles = parse_local_state((data / "Local State").read_text(encoding="utf-8", errors="replace"))
        for p in profiles:
            prefs = data / p["dir"] / "Preferences"
            if prefs.exists():
                p["accounts"] = accounts_of(prefs.read_text(encoding="utf-8", errors="replace"))
            if (data / p["dir"] / "Web Applications" / "Manifest Resources" / MEET_APP_ID).exists():
                meet.append(p["dir"])
    return {"chrome": exe, "profiles": profiles, "meet_dirs": meet,
            "teams_app": _scheme_registered("msteams"), "zoom_app": _scheme_registered("zoommtg")}


def launch_of(link: str, w: Way, env: dict) -> dict:
    url = url_for(link, w)
    if w.kind in ("chrome", "meetApp"):
        d = profile_dir(w.profile, env["profiles"])
        if not (d and env.get("chrome")):
            return {}
        argv = [env["chrome"], f"--profile-directory={d}"]
        if w.kind == "meetApp":
            argv += [f"--app-id={MEET_APP_ID}", f"--app-launch-url-for-shortcuts-menu-item={url}"]
        else:
            argv.append(url)
        return {"argv": argv}
    return {"url": url}


# ---- history

def history_path() -> Path:
    base = os.environ.get("LT_SUPPORT_DIR") or str(Path.home() / ".pacenote")
    return Path(base) / "meeting-launches.json"


def load_history(p: Path | None = None) -> list:
    try:
        h = json.loads((p or history_path()).read_text(encoding="utf-8"))
        return h if isinstance(h, list) else []
    except (OSError, ValueError):
        return []


def record(link: str, way_id: str, series: str = "", organizer: str = "", ok: bool = True, p: Path | None = None) -> None:
    """A start that opened (ok) or Wrong place (the last start of this series with this way turns false)."""
    p = p or history_path()
    h = load_history(p)
    plat = platform_of(link)
    if ok:
        h.append({"at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "platform": plat,
                  "series": series, "organizer": organizer, "way": way_id, "ok": True})
    else:
        for e in reversed(h):
            if e.get("way") == way_id and e.get("series") == series:
                e["ok"] = False
                break
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(h[-500:], ensure_ascii=False, indent=1), encoding="utf-8")


def plan(link: str, series: str = "", organizer: str = "", invited=(), env=None, history=None, lang="en", pinned=None) -> dict:
    env = env if env is not None else environment()
    plat = platform_of(link)
    ws = ways(plat, env["profiles"], env["meet_dirs"], env["teams_app"], env["zoom_app"], invited)
    order, auto = rank(ws, history if history is not None else load_history(), plat, series, organizer, invited, pinned)
    out = []
    for w in order:
        l = launch_of(link, w, env)
        if l:
            out.append({"id": w.id, "kind": w.kind, "profile": w.profile, "account": w.account, "label": label(w, lang), **l})
    return {"platform": plat, "auto": bool(auto and out and out[0]["id"] == order[0].id), "ways": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["plan", "record"])
    ap.add_argument("--link", required=True)
    ap.add_argument("--series", default="")
    ap.add_argument("--organizer", default="")
    ap.add_argument("--invited", default="")
    ap.add_argument("--way", default="")
    ap.add_argument("--wrong", action="store_true")
    ap.add_argument("--lang", default="en")
    a = ap.parse_args(argv)
    try:
        u = urlsplit(a.link.strip())
        if u.scheme.lower() not in ("https", "http", "zoommtg", "msteams"):
            raise ValueError("not a meeting link")
        if a.op == "plan":
            out = {"ok": True, **plan(a.link.strip(), a.series, a.organizer, [x for x in a.invited.split(",") if x], lang=a.lang)}
        else:
            if not Way.from_id(a.way):
                raise ValueError("unknown way")
            record(a.link.strip(), a.way, a.series, a.organizer, ok=not a.wrong)
            out = {"ok": True}
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
