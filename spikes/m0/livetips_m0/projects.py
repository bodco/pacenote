"""Projects for a client without the Mac's Swift registry (the Windows shell, parity row D12, slice 2).

The Mac keeps its projects in <support>/projects.json (LiveTipsCore/Projects.swift, ProjectRegistry); this module reads
and writes the same file with the same keys, so a folder registered on one client means the same project on the other.
The rules are the Mac's, re-homed here:

  slug        WorkspaceScanner.slug: drop what is not a letter, digit, space, _ or -, lower case, runs of space or _
              become -, empty is "project"; taken from the folder's last name, a clash gets -2, -3 ...
  folder name ProjectSetup.folderName: / : \\ become spaces, spaces collapse, leading dots go, 80 characters at most
  new folder  ProjectSetup.newFolder: <parent>/<name>, then "<name> 2", "<name> 3" while the path exists
  links       ProjectSetup.links: http(s) with a dotted host, each once, 20 at most
  glossary    ProjectSetup.glossary: split on , or a new line, 80 characters a term, case-blind once, 300 at most
  default     DefaultProjectsFolder.resolve (PB-208): the work folder when set, else ~/work when it exists, else
              ~/Pacenote Projects, made when missing
  remove      ProjectRegistry.exclude (PB-196): the root goes to `excluded`, the project leaves the list; looked up by
              slug, never by place; a folder that is gone is never touched

  python -m livetips_m0.projects list    --support <dir> [--home <dir>]
  python -m livetips_m0.projects create  --support <dir> --request <req.json> [--home <dir>]
  python -m livetips_m0.projects use     --support <dir> --slug <slug>
  python -m livetips_m0.projects remove  --support <dir> --slug <slug>
  python -m livetips_m0.projects adopt   --support <dir> --root <dir> [--name <n>]   an existing calls folder

Each prints one JSON object; {"error": ...} with exit code 1 on a refused action.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

DEFAULT_WORKSPACE = "My calls"
PROJECTS_FOLDER = "Pacenote Projects"
MY_WORKSPACE = "My workspace"
LINKS_MAX, GLOSSARY_MAX, TERM_MAX, ABOUT_MAX, NAME_MAX = 20, 300, 80, 2000, 80


class Refused(Exception):
    """An action the user asked for that cannot be done; the message is shown (an i18n key and its values)."""

    def __init__(self, key: str, **values):
        super().__init__(key)
        self.key, self.values = key, values


def slug(name: str) -> str:
    s = re.sub(r"[^\w\s_-]", "", name or "", flags=re.UNICODE)
    s = s.replace(" ", " ")
    s = re.sub(r"[\s_]+", "-", s.strip().lower())
    return s or "project"


def fold(s: str) -> str:
    """ProjectKey.fold: case and separators do not tell two projects apart."""
    return re.sub(r"[\s_\-]+", "", (s or "").lower())


def folder_name(name: str) -> str:
    s = re.sub(r"[/:\\]", " ", name or "")
    s = " ".join(s.split())
    s = s.lstrip(".").strip()
    return s[:NAME_MAX].strip()


def new_folder(parent, name: str, exists=os.path.exists) -> str:
    n = folder_name(name)
    if not parent or not n:
        return ""
    base = Path(parent) / n
    if not exists(str(base)):
        return str(base)
    i = 2
    while exists(str(Path(parent) / f"{n} {i}")):
        i += 1
    return str(Path(parent) / f"{n} {i}")


def links(text: str) -> list:
    out = []
    for raw in re.split(r"[\s,;]+", text or ""):
        u = raw.strip("<>()\"'")
        m = re.match(r"^https?://([^/\s?#]+)", u, flags=re.I)
        if not m or "." not in m.group(1).strip("."):
            continue
        if u not in out:
            out.append(u)
        if len(out) >= LINKS_MAX:
            break
    return out


def glossary(text: str) -> list:
    out, seen = [], set()
    for raw in re.split(r"[,\n]", text or ""):
        t = raw.strip()[:TERM_MAX].strip()
        if not t or t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append(t)
        if len(out) >= GLOSSARY_MAX:
            break
    return out


def norm(p: str, home: str | None = None) -> str:
    if not p:
        return ""
    s = str(p)
    if s.startswith("~"):
        s = str(Path(home or Path.home())) + s[1:]
    s = os.path.normpath(s)
    return s.rstrip("/\\") or s


def same_path(a: str, b: str) -> bool:
    return os.path.normcase(norm(a)) == os.path.normcase(norm(b))


def default_folder(current: str, home, exists=os.path.isdir, make=None) -> dict:
    """PB-208: {"root": <folder or "">, "created": bool, "error": str|None}. `current` is the work folder setting."""
    if (current or "").strip():
        return {"root": current, "created": False, "error": None}
    h = Path(home)
    if exists(str(h / "work")):
        return {"root": str(h / "work"), "created": False, "error": None}
    target = h / PROJECTS_FOLDER
    if exists(str(target)):
        return {"root": str(target), "created": False, "error": None}
    try:
        (make or (lambda p: Path(p).mkdir(parents=True, exist_ok=True)))(str(target))
        return {"root": str(target), "created": True, "error": None}
    except OSError as e:
        return {"root": "", "created": False, "error": str(e)}


def _project(d: dict) -> dict:
    """A Project as the Mac decodes it: every key but the name has a default."""
    name = str(d.get("name") or "").strip()
    p = {
        "name": name, "slug": str(d.get("slug") or name.lower()), "root": str(d.get("root") or ""),
        "config": str(d.get("config") or ""), "status": str(d.get("status") or "active"),
        "workspace": str(d.get("workspace") or ""), "defaultLanguage": str(d.get("defaultLanguage") or ""),
        "clientLanguage": str(d.get("clientLanguage") or ""), "audienceDefault": str(d.get("audienceDefault") or "auto"),
        "about": str(d.get("about") or ""), "client": str(d.get("client") or ""), "goal": str(d.get("goal") or ""),
        "glossary": list(d.get("glossary") or []), "links": list(d.get("links") or []),
    }
    rest = {k: v for k, v in d.items() if k not in p}
    return {**rest, **p}


class Registry:
    def __init__(self, support):
        self.support = Path(support)
        self.path = self.support / "projects.json"
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        self.raw = raw if isinstance(raw, dict) else {}
        self.projects = [_project(p) for p in self.raw.get("projects") or [] if isinstance(p, dict) and p.get("name")]
        self.workspaces = [w for w in self.raw.get("workspaces") or [] if isinstance(w, dict) and w.get("name")]
        self.excluded = [str(x) for x in self.raw.get("excluded") or []]
        self._default_workspace()

    def _default_workspace(self):
        if not any(w.get("name") == DEFAULT_WORKSPACE for w in self.workspaces):
            self.workspaces.insert(0, {"name": DEFAULT_WORKSPACE, "root": str(self.support), "projects": [], "notionValue": ""})

    def save(self):
        self._default_workspace()
        out = dict(self.raw)
        out.update({"projects": self.projects, "workspaces": self.workspaces, "excluded": self.excluded})
        self.support.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def by_slug(self, s: str):
        return next((p for p in self.projects if p["slug"] == s), None)

    def by_root(self, root: str):
        return next((p for p in self.projects if p["root"] and same_path(p["root"], root)), None)

    def free_slug(self, s: str) -> str:
        if not self.by_slug(s):
            return s
        i = 2
        while self.by_slug(f"{s}-{i}"):
            i += 1
        return f"{s}-{i}"

    @property
    def last_used(self) -> str:
        v = str(self.raw.get("lastUsed") or "")
        return v[len("project:"):] if v.startswith("project:") else ""

    def use(self, s: str):
        if not self.by_slug(s):
            raise Refused("projects.err.gone")
        self.raw["lastUsed"] = "project:" + s
        import datetime as dt
        at = dict(self.raw.get("lastUsedAt") or {})
        at["project:" + s] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.raw["lastUsedAt"] = at

    def add(self, name: str, root: str, workspace: str = "") -> dict:
        known = self.by_root(root)
        if known:
            raise Refused("projects.err.known", name=known["name"])
        self.excluded = [x for x in self.excluded if not same_path(x, root)]
        p = _project({"name": name, "slug": self.free_slug(slug(Path(root).name)), "root": norm(root), "workspace": workspace})
        self.projects.append(p)
        self.projects.sort(key=lambda x: x["name"].lower())
        return p

    def exclude(self, s: str) -> bool:
        p = self.by_slug(s)
        if not p:
            return False
        root = p["root"]
        if root and not any(same_path(x, root) for x in self.excluded):
            self.excluded.append(root)
        self.projects = [x for x in self.projects if x["slug"] != s]
        if self.last_used == s:
            self.raw.pop("lastUsed", None)
        return True

    def view(self, home=None) -> dict:
        rows = []
        for p in self.projects:
            if p.get("status") == "archived":
                continue
            rows.append({"slug": p["slug"], "name": p["name"], "root": p["root"],
                         "missing": bool(p["root"]) and not os.path.isdir(norm(p["root"], home)),
                         "language": p.get("defaultLanguage") or "",
                         # set in the language picker; before it the wizard wrote the window's language by itself
                         "callLanguages": (p.get("defaultLanguage") or "") if p.get("languagePicked") is True else "",
                         "clientLanguage": p.get("clientLanguage") or "", "about": p.get("about") or "",
                         "serverSync": p.get("serverSync") is True,
                         "storage_mode": p.get("storage_mode") if p.get("storage_mode") in ("server", "server_copy") else "local"})
        cur = self.last_used if self.by_slug(self.last_used) else ""
        return {"projects": rows, "current": cur}


def work_root(support) -> str:
    try:
        cfg = json.loads((Path(support) / "config.json").read_text(encoding="utf-8"))
        return str(cfg.get("workRoot") or "") if isinstance(cfg, dict) else ""
    except (OSError, ValueError):
        return ""


def parent_for(reg: Registry, req: dict, home) -> str:
    """ProjectSetup.parent: the chosen workspace, else a workspace with a root that is not the app folder, else
    <work folder>/My workspace (the work folder made by PB-208 when it is not set)."""
    want = str(req.get("workspace") or "")
    for w in reg.workspaces:
        if want and w.get("name") == want and w.get("root"):
            return norm(w["root"], home)
    for w in reg.workspaces:
        if w.get("name") != DEFAULT_WORKSPACE and w.get("root"):
            return norm(w["root"], home)
    d = default_folder(work_root(reg.support), home)
    return str(Path(norm(d["root"], home)) / MY_WORKSPACE) if d["root"] else ""


def languages(value) -> str:
    """CallLanguageDefaults.clean: "uk+en" of a value, two or three letter codes, no repeats, at most five."""
    out: list[str] = []
    for x in re.split(r"[+, ]+", str(value or "").strip().lower()):
        c = re.split(r"[-_]", x)[0]
        if re.fullmatch(r"[a-z]{2,3}", c) and c not in out:
            out.append(c)
    return "+".join(out[:5])


def set_languages(p: dict, req: dict) -> None:
    """The project's call languages (first is main) and the client's ("" = the same)."""
    p["defaultLanguage"] = languages(req.get("language"))
    p["clientLanguage"] = languages(req.get("clientLanguage"))
    p["languagePicked"] = bool(p["defaultLanguage"])


def create(support, req: dict, home=None) -> dict:
    """The New project wizard's finish: makes the folder (only the folder, as the Mac), registers it and makes it the
    current project. req: name, folderMode new|existing, existing (path), workspace, about, client, goal, language,
    clientLanguage, glossary (text), links (text)."""
    home = home or str(Path.home())
    reg = Registry(support)
    name = folder_name(str(req.get("name") or ""))
    if not name:
        raise Refused("projects.err.name")
    if req.get("folderMode") == "existing":
        root = norm(str(req.get("existing") or ""), home)
        if not root or not os.path.isdir(root):
            raise Refused("projects.err.folder")
    else:
        parent = parent_for(reg, req, home)
        root = new_folder(parent, name)
        if not root:
            raise Refused("projects.err.noWork")
    known = reg.by_root(root)
    if known:
        raise Refused("projects.err.known", name=known["name"])
    try:
        Path(root).mkdir(parents=True, exist_ok=True)
    except OSError:
        raise Refused("projects.err.make")
    p = reg.add(name, root)
    if req.get("folderMode") != "existing":
        # QA live (0.36.1): "New projects start in ..." (Settings > Storage): a folder the wizard made is empty, so it
        # takes the default at once, as on the Mac (ProjectWizard: only a new folder; an existing one needs the move)
        from . import storage_prefs
        mode = storage_prefs.new_project_mode(Path(support))
        if mode in ("server", "server_copy"):
            p["storage_mode"] = mode
            storage_prefs.created(Path(support), p["slug"])
    p["about"] = str(req.get("about") or "").strip()[:ABOUT_MAX]
    p["client"] = str(req.get("client") or "").strip()[:200]
    p["goal"] = str(req.get("goal") or "").strip()[:ABOUT_MAX]
    set_languages(p, req)
    p["glossary"] = glossary(str(req.get("glossary") or ""))
    p["links"] = links(str(req.get("links") or ""))
    reg.use(p["slug"])
    reg.save()
    return {"created": p["slug"], "root": p["root"], **reg.view(home)}


def adopt(support, root: str, name: str = "") -> dict:
    """A calls folder the Windows client used before projects (Documents\\<product>) becomes a project once, so its
    calls stay listed; a folder the user removed (excluded) is not brought back."""
    reg = Registry(support)
    root = norm(root)
    if not root or not os.path.isdir(root) or reg.by_root(root) or any(same_path(x, root) for x in reg.excluded):
        return {"adopted": None, **reg.view()}
    p = reg.add(name.strip() or Path(root).name, root)
    if not reg.last_used:
        reg.use(p["slug"])
    reg.save()
    return {"adopted": p["slug"], **reg.view()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m livetips_m0.projects")
    ap.add_argument("cmd", choices=["list", "create", "use", "remove", "adopt", "default", "language"])
    ap.add_argument("--support", required=True)
    ap.add_argument("--request", default="")
    ap.add_argument("--slug", default="")
    ap.add_argument("--root", default="")
    ap.add_argument("--name", default="")
    ap.add_argument("--home", default="")
    a = ap.parse_args(argv)
    home = a.home or None
    try:
        if a.cmd == "list":
            out = Registry(a.support).view(home)
        elif a.cmd == "create":
            req = json.loads(Path(a.request).read_text(encoding="utf-8")) if a.request else {}
            out = create(a.support, req, home)
        elif a.cmd == "use":
            reg = Registry(a.support)
            reg.use(a.slug)
            reg.save()
            out = reg.view(home)
        elif a.cmd == "remove":
            reg = Registry(a.support)
            if not reg.exclude(a.slug):
                raise Refused("projects.err.gone")
            reg.save()
            out = reg.view(home)
        elif a.cmd == "language":
            req = json.loads(Path(a.request).read_text(encoding="utf-8")) if a.request else {}
            reg = Registry(a.support)
            p = reg.by_slug(str(req.get("slug") or ""))
            if not p:
                raise Refused("projects.err.gone")
            set_languages(p, req)
            reg.save()
            out = reg.view(home)
        elif a.cmd == "default":
            out = default_folder(work_root(a.support), home or str(Path.home()))
        else:
            out = adopt(a.support, a.root, a.name)
    except Refused as e:
        print(json.dumps({"error": e.key, "values": e.values}, ensure_ascii=False), flush=True)
        return 1
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
