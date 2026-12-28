"""Where projects are kept by default, on Windows (parity G8): the first-run choice, the account default and the mode
the server keeps per project (the Mac's StorageFirstRun.swift, StorageSettings.swift, StorageServerSync.swift and
StorageServerSyncService.swift).

- The account default lives on the server (`GET`/`PUT /v1/me/storage`); this PC keeps a cache in
  `<data>/state/storage-prefs.json`. A cached default counts only when a person confirmed it here or it came from the
  server (PB-311); a default chosen here that has not reached the server is sent first and never replaced by the
  server's answer (PB-285).
- The first-run screen is due while the person is signed in and has confirmed nothing. Existing users (a project of
  their own already on this PC) get the copy mode suggested, new accounts the server mode (Pacenote server alone), as
  StorageFirstRun.suggested does; where a PC does not offer it (`OFFERED`), the copy mode. Confirming saves the
  default and, with "Use this for all my projects", names the projects to move; this module moves nothing.
- The mode of a project known to the server (`GET`/`PUT /v1/projects/{id}/storage`) is reconciled as on the Mac: an
  empty folder follows the server's M2, a project made here in M2 or M3 that the server still has in M1 is pushed, and
  every other difference waits as a request the person confirms. Never during a call.

    python -m livetips_m0.storage_prefs --api <server> --app-version <v>
    stdin {op, session, args}; ops: status, confirm {mode, apply_all}, set_default {mode}, reconcile, dismiss {slug}.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import call_sync as CS
from . import server_step as SS
from . import shell_access

OPS = ("status", "confirm", "set_default", "reconcile", "dismiss")
MODES = ("local", "server", "server_copy")
WIRE = {"local": "m1", "server": "m2", "server_copy": "m3"}
FROM_WIRE = {v: k for k, v in WIRE.items()}
# The modes this PC offers (G8). Every mode, as on the Mac (Bohdan, 0.36.1); the M2 workspace is workspace_m2. Taking
# one out again hides it in the window, and sx3_drive refuses a move to it (m2_later).
OFFERED = MODES
PREFS = "state/storage-prefs.json"


def support() -> Path:
    return Path(os.environ.get("LT_SUPPORT_DIR") or ".")


def prefs_path(data: Path) -> Path:
    return Path(data) / PREFS


def load(data: Path) -> dict:
    try:
        o = json.loads(prefs_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        o = {}
    return o if isinstance(o, dict) else {}


def save(data: Path, o: dict) -> None:
    p = prefs_path(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(o, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="")
    os.replace(tmp, p)


def mode_of(v: Any) -> Optional[str]:
    return v if v in MODES else None


def wire_mode(v: Any) -> Optional[str]:
    return FROM_WIRE.get(str(v or "").lower())


# ---------------------------------------------------------------- the pure rules

def trusted_default(cached: Optional[str], confirmed: bool) -> Optional[str]:
    """PB-311: a cached default counts only with the marker that a person chose it or the server sent it."""
    return cached if confirmed else None


def new_project_mode(data: Path) -> str:
    """QA live (0.36.1): the mode a project the wizard makes starts in (the Mac's StorageWizardDefault.mode): the account
    default when a person confirmed it or the server sent it, else this PC only. Offline: only the cache is read."""
    st = load(data)
    m = trusted_default(mode_of(st.get("default")), bool(st.get("confirmed")))
    return m if m in OFFERED else "local"


def default_to_push(cached: Optional[str], confirmed: bool, dirty: bool) -> Optional[str]:
    return trusted_default(cached, confirmed) if dirty else None


def server_default_applies(asked: Optional[str], now: Optional[str], dirty: bool) -> bool:
    """PB-285: the server's answer replaces the cache only when nothing was chosen here while it was on its way."""
    return not dirty and asked == now


def audience(stored: Optional[str], own_projects: int) -> str:
    """The first answer wins; without one, a project of the person's own on this PC makes an existing user."""
    return stored if stored in ("existing", "newAccount") else ("existing" if own_projects > 0 else "newAccount")


def suggested(aud: str, offered=OFFERED) -> str:
    """Answer 10: M3 for existing users, M2 for new accounts (M3 where this PC does not offer M2)."""
    m = "server_copy" if aud == "existing" else "server"
    return m if m in offered else "server_copy"


def decision(mode: str, apply_all: bool, projects: List[dict]) -> dict:
    """StorageFirstRun.confirm and StorageApplyAllPlan: who moves, who is skipped (M1 forbidden by the organization)."""
    todo = [p for p in projects if p["mode"] != mode] if apply_all else []
    skipped = [p for p in todo if mode == "local" and not p.get("m1_allowed", True)]
    moves = [p for p in todo if p not in skipped]
    return {"default": mode, "apply_all": apply_all, "moves": [p["slug"] for p in moves], "skipped": [p["slug"] for p in skipped],
            "skipped_orgs": list(dict.fromkeys(p.get("org_name") or "" for p in skipped if p.get("org_name")))}


def decide(local: str, server: Optional[str], last: Optional[str], folder_empty: Optional[bool], busy: bool,
           org: Optional[str] = None) -> tuple:
    """StorageServerSync.decide: ('keep',), ('adopt', m), ('push', m) or ('ask', m). PB-331: the organization's mode
    (`org_mode`) wins over the member's and is never pushed over; files on this PC still move only after a choice."""
    if busy or server is None:
        return ("keep",)
    target = org or server
    if target == local:
        return ("keep",)
    if org is None and last == "local" and local != "local" and server == "local":
        return ("push", local)
    if local == "local" and target == "server" and folder_empty is True:
        return ("adopt", "server")
    return ("ask", target)


# PB-331 (StorageModeScope): the agreed mode and the waiting requests are kept per account and project, `<user id>|<slug>`;
# an old key (the slug alone) goes to the account signed in, and an entry of another account is never read for this one.
SEP = "|"


def scope_key(account: str, slug: str) -> str:
    return account + SEP + slug if account else slug


def migrate(all_: Dict[str, str], account: str) -> Dict[str, str]:
    if not account:
        return dict(all_)
    out = {k: v for k, v in all_.items() if SEP in k}
    for slug, v in all_.items():
        if SEP not in slug:
            out.setdefault(scope_key(account, slug), v)
    return out


def for_account(all_: Dict[str, str], account: str) -> Dict[str, str]:
    if not account:
        return {k: v for k, v in all_.items() if SEP not in k}
    pre = account + SEP
    return {k[len(pre):]: v for k, v in all_.items() if k.startswith(pre)}


def account_of(me: Optional[dict]) -> str:
    return str((me or {}).get("user_id") or "")


# PB-331 (parity G8, PB-455): a move or switch that ended failed is kept per account and project, so Settings > Storage
# shows it with Try again. The step code says which step stopped (never a file or a project name); nothing retries by
# itself. The Mac's StorageSwitchFailure and StorageWaitRow.
STEPS = ("upload", "fetch", "verify", "download", "files", "mode", "memory", "offline", "worker", "calls", "folder", "other")
_STEP_OF = {
    "calls": ("calls_not_synced", "call_not_synced"),
    "folder": ("folder_missing", "folder_unreadable"),
    "upload": ("incomplete", "files_not_uploaded", "stopped", "server_error", "parts_incomplete", "invalid", "replaces_stale"),
    "fetch": ("needs_fetch", "files_not_fetched", "source_missing"),
    "verify": ("not_verified", "verification_pending", "verify_failed", "hmac_mismatch", "checksum_mismatch"),
    "download": ("download_failed", "server_changed"),
    "files": ("kept_files", "conflict"),
    "mode": ("mode_not_set", "not_settled", "flip_failed", "plan_changed", "bad_switch"),
    "memory": ("graph_restore_missing", "graph_not_restored"),
    "offline": ("offline", "unauthorized", "not_enabled"),
    "worker": ("exited", "timeout", "not_running", "error", "unexpected"),
}
STEP_FOR = {r: s for s, rs in _STEP_OF.items() for r in rs}


def step_for(reason: Optional[str]) -> str:
    """StorageSwitchFailure.step(for:): the step a reason word belongs to; the end of the i18n key
    `storage.failed.step.<step>`."""
    return STEP_FOR.get(reason or "", "other")


def set_failure(data: Path, account: str, slug: str, target: str, kind: str, reason: str, now: float) -> dict:
    """Keeps the failed end of a move: the target, the kind (`m1_to_m3`), the engine's word and its step code."""
    f = {"target": target, "kind": kind, "reason": reason, "step": step_for(reason), "at": int(now)}
    st = load(data)
    all_ = dict(st.get("failures") or {})
    all_[scope_key(account, slug)] = f
    st["failures"] = all_
    save(data, st)
    return f


def clear_failure(data: Path, account: str, slug: str) -> None:
    st = load(data)
    all_ = dict(st.get("failures") or {})
    if all_.pop(scope_key(account, slug), None) is not None:
        st["failures"] = all_
        save(data, st)


def wait_rows(projects: List[dict], requests: Dict[str, str], failures: Dict[str, dict]) -> List[dict]:
    """StorageWaitRow.rows: a project with a request (a mode the server keeps it in, not its own) or whose last move
    stopped, unless the project's mode already meets it. `requests` and `failures` are this account's (slug -> ...).
    A failure of another target than the row's is not the row's own. Name order."""
    out = []
    for p in projects:
        cur = p.get("mode")
        asked = requests.get(p["slug"])
        asked = asked if asked in MODES and asked != cur else None
        f = failures.get(p["slug"])
        failed = f if isinstance(f, dict) and f.get("target") in MODES and f["target"] != cur else None
        target = asked or (failed["target"] if failed else None)
        if target is None:
            continue
        row = {"slug": p["slug"], "name": p.get("name") or p["slug"], "mode": target}
        if failed and failed["target"] == target:
            row["failure"] = {"step": failed.get("step") or step_for(failed.get("reason")), "reason": str(failed.get("reason") or ""),
                              "kind": str(failed.get("kind") or "")}
        out.append(row)
    return sorted(out, key=lambda r: r["name"].lower())


def folder_empty(root: Any) -> Optional[bool]:
    try:
        names = os.listdir(str(root))
    except FileNotFoundError:
        return True
    except OSError:
        return None
    return not any(not n.startswith(".") for n in names)


def in_call(data: Path) -> bool:
    try:
        from .evidence import app as E
        return bool(E.call_active(Path(data) / "state" / "ai-state.json"))
    except Exception:  # noqa: BLE001 (unreadable: nothing runs, as during a call)
        return True


# ---------------------------------------------------------------- the account and the projects

def me_of(api) -> dict:
    raw = SS.get_json(api, "/v1/me")
    me = CS.parse_me(raw) or {}
    pol = {str(g.get("id")): g.get("policy") for g in raw.get("organizations") or [] if isinstance(g, dict)}
    me["policies"] = {k: v for k, v in pol.items() if isinstance(v, dict)}
    return me


def own_projects(data: Path, me: Optional[dict]) -> List[dict]:
    """The person's projects (the sample project left out) with their mode and whether their organization allows M1."""
    from . import projects
    out = []
    for p in projects.Registry(data).projects:
        if p.get("sample"):
            continue
        org, m1, org_name = "", True, ""
        if me:
            org = CS.org_for_call("", False, CS.home_org(p), me)
            m1 = ((me.get("policies") or {}).get(org) or {}).get("allow_local_only") is not False
            o = CS.me_org(me, org)
            org_name = "" if (o is None or o.get("kind") == "personal") else str(o.get("name") or "")
        out.append({"slug": p["slug"], "name": p.get("name") or p["slug"], "mode": mode_of(p.get("storage_mode")) or "local",
                    "m1_allowed": m1, "org_name": org_name})
    return out


def refresh_default(api, data: Path) -> dict:
    """StorageServerSyncService.refreshAccountDefault: drop an unconfirmed cache, send a dirty one, else read the server."""
    st = load(data)
    if not st.get("confirmed") and (st.get("default") or st.get("dirty")):
        for k in ("default", "dirty", "synced_default"):
            st.pop(k, None)
        save(data, st)
    push = default_to_push(mode_of(st.get("default")), bool(st.get("confirmed")), bool(st.get("dirty")))
    if push:
        return push_default(api, data, push)
    asked = mode_of(st.get("default"))
    try:
        code, body = api.call("GET", "/v1/me/storage")
    except CS.Offline:
        return st
    if code != 200:
        return st
    try:
        m = wire_mode((json.loads(body or b"{}") or {}).get("default_mode"))
    except (ValueError, AttributeError):
        m = None
    now = load(data)
    if not server_default_applies(asked, mode_of(now.get("default")), bool(now.get("dirty"))) or m is None:
        return now
    now.update(default=m, confirmed=True, synced_default=True)
    save(data, now)
    return now


def push_default(api, data: Path, m: str) -> dict:
    st = load(data)
    try:
        code, _ = api.call("PUT", "/v1/me/storage", CS.json_bytes({"default_mode": WIRE[m]}))
    except CS.Offline:
        code = 0
    if code == 200:
        st.pop("dirty", None)
        st["synced_default"] = True
    else:
        st["dirty"] = True                                      # tried again at the next start
    save(data, st)
    return st


def choose_default(api, data: Path, m: str) -> dict:
    st = load(data)
    st.update(default=m, confirmed=True, dirty=True)
    save(data, st)
    return push_default(api, data, m)


def project_path(sid: str) -> str:
    safe = "".join(c for c in sid if c.isalnum() or c in "-_")
    return f"/v1/projects/{safe}/storage"


def known_to_server(p: dict, synced: dict) -> bool:
    """`synced` is this account's (slug -> mode)."""
    return bool(p.get("root")) and not p.get("sample") and bool(
        p.get("serverSync") or p.get("orgProjectID") or mode_of(p.get("storage_mode")) in ("server", "server_copy") or p.get("slug") in synced)


def created(data: Path, slug: str) -> None:
    """Review of 18e09be9 (the Mac's projectCreated): the wizard made a project in M2 or M3; it starts as agreed in M1,
    for the account signed in at the next reconcile, so that reconcile sends the new mode (push) instead of asking
    whether to review a move the server never made."""
    st = load(data)
    st["created"] = sorted(set(st.get("created") or []) | {slug})
    save(data, st)


def reconcile(api, data: Path, server_id: Callable[[str], str], busy: Callable[[str], bool] = lambda s: False,
              account: str = "") -> dict:
    from . import projects
    st = load(data)
    synced: Dict[str, str] = migrate(dict(st.get("synced") or {}), account)
    made = [str(s) for s in st.get("created") or []]
    for s in made:
        synced.setdefault(scope_key(account, s), "local")
    requests: Dict[str, str] = migrate(dict(st.get("requests") or {}), account)
    mine = for_account(synced, account)
    out: Dict[str, str] = {}
    for p in list(projects.Registry(data).projects):
        if not known_to_server(p, mine):
            continue
        slug = p["slug"]
        try:
            sid = server_id(slug)
            code, body = api.call("GET", project_path(sid))
        except (CS.Offline, CS.ServerError, SS.StepError, CS.NotSignedIn):
            continue
        if code != 200:
            continue
        try:
            ans = json.loads(body or b"{}") or {}
            server, org = wire_mode(ans.get("mode")), wire_mode(ans.get("org_mode"))
        except (ValueError, AttributeError):
            server, org = None, None
        reg = projects.Registry(data)
        now = reg.by_slug(slug)
        if now is None or server is None:
            continue
        local = mode_of(now.get("storage_mode")) or "local"
        k = scope_key(account, slug)
        b = busy(slug)
        first = decide(local, server, None, None, b, org)
        empty = None if first == ("keep",) else folder_empty(now.get("root"))
        d = decide(local, server, mode_of(synced.get(k)), empty, b, org)
        if d[0] == "adopt" and d[1] not in OFFERED:
            # G8: while "only on the server" is not offered on this PC, an empty project does not become it by itself;
            # the request waits under Waiting for you with "comes later", and the project stays on this PC
            d = ("ask", d[1])
        if d[0] == "keep":
            if not b and (org or server) == local:
                synced[k] = local
                requests.pop(k, None)
            out[slug] = "keep"
        elif d[0] == "adopt":
            now["storage_mode"] = d[1]
            reg.save()
            synced[k] = d[1]
            requests.pop(k, None)
            out[slug] = "adopt"
        elif d[0] == "push":
            try:
                c, _ = api.call("PUT", project_path(sid), CS.json_bytes({"mode": WIRE[d[1]]}))
            except CS.Offline:
                c = 0
            if c == 200:
                synced[k] = d[1]
            out[slug] = "push" if c == 200 else "push_failed"
        else:
            requests[k] = d[1]
            out[slug] = "ask"
    st = load(data)
    st.update(synced=synced, requests=requests)
    left = [s for s in st.pop("created", None) or [] if s not in made]   # `made` is in `synced` for this account now
    if left:
        st["created"] = left                                    # made while the server was asked: the next one takes it
    save(data, st)
    return out


def sx3_server_id(api, data: Path) -> Callable[[str], str]:
    def sid(slug: str) -> str:
        from . import sx3_drive
        return sx3_drive.context(api, data, slug)[3]
    return sid


def status(api, data: Path, me: dict) -> dict:
    st = refresh_default(api, data)
    projects = own_projects(data, me)
    if st.get("audience") not in ("existing", "newAccount"):
        st["audience"] = audience(None, len(projects))
        save(data, st)
    aud = st["audience"]
    acct = account_of(me)
    reqs = for_account(migrate(dict(st.get("requests") or {}), acct), acct)
    fails = for_account(migrate(dict(st.get("failures") or {}), acct), acct)
    return {"ok": True, "default": trusted_default(mode_of(st.get("default")), bool(st.get("confirmed"))),
            "due": not st.get("confirmed"), "audience": aud, "suggested": suggested(aud), "offered": list(OFFERED),
            "projects": projects, "org_note": any(not p["m1_allowed"] for p in projects), "in_call": in_call(data),
            # PB-331: a request, or a move that stopped (with its step code); the rows of Waiting for you
            "requests": wait_rows(projects, reqs, fails)}


def step(api, req: dict, data: Optional[Path] = None, server_id: Optional[Callable[[str], str]] = None) -> dict:
    from . import server_step as SS
    data = data or support()
    a = SS.fields(req)
    op = req.get("op")
    if op == "status":
        return status(api, data, me_of(api))
    if op in ("confirm", "set_default"):
        m = mode_of(a.get("mode"))
        if m is None or m not in OFFERED:
            return {"ok": False, "error": "bad_mode"}
        me = me_of(api)
        st = choose_default(api, data, m)
        out = {"ok": True, "default": m, "saved": not st.get("dirty")}
        if op == "confirm" or a.get("apply_all"):
            out["decision"] = decision(m, bool(a.get("apply_all")), own_projects(data, me))
        return out
    if op == "reconcile":
        if in_call(data):
            return {"ok": True, "skipped": "call"}
        return {"ok": True, "projects": reconcile(api, data, server_id or sx3_server_id(api, data),
                                                  account=account_of(me_of(api)) if api is not None else "")}
    if op == "dismiss":
        st = load(data)
        acct = account_of(me_of(api)) if api is not None else ""
        req_ = migrate(dict(st.get("requests") or {}), acct)
        req_.pop(scope_key(acct, str(a.get("slug") or "")), None)
        st["requests"] = req_
        save(data, st)
        return {"ok": True}
    return {"ok": False, "error": "unknown op"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.storage_prefs")
    ap.add_argument("--api", required=True)
    ap.add_argument("--app-version", default="dev")
    a = ap.parse_args(argv)
    try:
        req = shell_access.read_request()       # the shell keeps stdin open for the access token (session.rs)
    except ValueError:
        req = {}
    if not isinstance(req, dict) or req.get("op") not in OPS:
        out = {"ok": False, "error": "unknown op"}
    else:
        out = SS.run_step(req, a.api, a.app_version, lambda api, r: step(api, r))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
