"""SX3 host adapters (PB-122-int-E, integration decisions D2, D3, D4, D6, D8): the ports every SX3 module asks for,
built over `SX3Api`.

Every module under `sx3/` is a library with injected ports. This file implements them for one project, so the worker
(`sx3/worker.py`) can run the migration, the local delete, the switches and the M3 mirror against the real server:

- `server`: `objects()` (the person's listing, every page), `download(obj, dest)`, `delete(ids)`,
  `pending_elsewhere()`, `org_forbids_m1()`. Field mapping of D2: `rel_path` -> `rel`, `bytes` -> `size`,
  `state == "confirmed"` -> `confirmed`, `expires_at < now` -> `expired`, `owner_id == me` -> `mine`.
- `status(object_id)`: the shape `server_blockers` reads. `wrapped_key` is present when the server says `confirmed`
  (it confirms only with a wrapped key stored and never returns the key), `flagged_at` from `flagged`.
- `uploader(item)` for `Migration`, `upload_own(rel, path)` for `Mirror`, `upload_pending(workspace)` (D6) and
  `fetch(items, dest, call)` (D8) over `Transfer`.
- `inventory`, `build_archives`, `hmac_file`, `unpack`, `is_cloud_synced`, `voice_store_has` (never proven here, so a
  `.speakers.json` is never removed), `graph_counts_match` (PB-285: moves the local graph to the server and checks the
  counts, see `sx3/graph.py`; True when the project has no graph settings or no store) and `restore_graph` (answers True,
  nothing deletes the local evidence store yet), `set_mode` (D4, given by the worker).

State on disk, all under `<support>/sx3/<project>/` (never inside the project folder): `migration.json` (the migration
manifest), `switch.json` (the copy manifest; `Switcher` and `Mirror` share it and its `.run` lock, so the mirror state
lives in it too), `own.json` and `uploads.json` (Transfer's records of own files and of workspace files), `parts/`,
`tmp/`, `aside/`, `exclusions.json`, `workspace.json` (the project's workspace folder, last named by an op),
`mode.json` (the mode the app last acked, D4) and `voices/` (what the speakers split took out of a workspace call's
`.speakers.json`, saved before that file is confirmed and wiped). The overwritten folder is
`<support>/sx3/overwritten/<project>/`.

Fail closed: an unknown person id, a listing that breaks on any page, or an answer without the fields a rule needs
raises, and the module that asked keeps every file. Nothing here prints or logs a key, a token or a URL.
"""
from __future__ import annotations

import base64
import contextlib
import dataclasses
import datetime as _dt
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Optional

from .. import call_layout as CL
from . import api as A
from . import archive as AR
from . import classify as C
from . import crypto
from . import exclusions as X
from . import inventory as INV
from . import parts as PT
from . import speakers as S
from .graph import GraphSync
from .localdelete import LocalDelete
from .migrate import (CALL_NOT_SYNCED, SPLIT_SUFFIX, STOP_REASONS, WORK_DIR, Migration, MigrationManifest, _safe_rel,
                      is_server_twin, is_voice_print, is_work_lock, is_work_path, pause_reason, work_unit)
from .mirror import Mirror
from .switch import Switcher
from .transfer import RetryPolicy, Transfer, UploadOutcome, UploadSpec
from .workspace import (CONFIRMED, NOT_SENT_REASONS, PENDING, WIPEABLE, ManifestError, Workspace, _atomic_write,
                        held_reason, is_not_synced, is_waiting, retry_delay, upload_note)

WIRE = {"M1": "m1", "M2": "m2", "M3": "m3"}
ENGINE = {v: k for k, v in WIRE.items()}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
NOT_PROVEN = "voice_store_not_proven"
# PB-122-int-F: server v0.22.0 (objects_api.py CALL_KINDS) refuses these kinds without the server id of their call, and
# the call row must be this person's in this project. The id comes from the call's sync record; a call that has none
# (not synced yet, removed, or deleted on another device) keeps its files pending with this reason, with no request.
CALL_KINDS = frozenset(("transcript", "transcript_app", "notes", "notes_app", "recording", "recording_meta"))
READ_BACK_WAIT = "awaiting_read_back"          # G8: an object the server has and has not read back yet
_SAFE_UID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")        # evidence.store.UID_RX
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_VIDEO_STEM = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{4}-[^./]+)\.recording(?:-\d+)?\.(?:mp4|m4a|json)$")


def never_sent(rel: str) -> bool:
    """A file that never goes to the server and never counts as waiting: a voice print, a writer's lock file in a
    call's `.work/` (the app never registers one; an entry an older build made stays out of every count), or the server's
    copy a switch to M1 left beside a differing `.work/` file."""
    return is_voice_print(rel) or is_work_lock(rel) or is_server_twin(rel)


def _sync_records(root: Path, rel: str) -> List[Path]:
    """Where the call sync keeps the record of the call that `rel` (a project path) belongs to, most likely first:
    `CallSync.statePath` puts `<stem>.sync.json` beside the transcript (in the call folder's `.work/`), so the app's
    `X.app.md` has `X.app.sync.json`. A recording names its call by the stem; its folder is `live/<date>-<slug>/`, or
    `live/` in the flat layout."""
    parts = rel.split("/")
    name = parts[-1]
    if len(parts) == 2 and parts[0] == "video":
        m = _VIDEO_STEM.match(name)
        p = CL.parse(m.group(1) + ".md") if m else None
        if not p:
            return []
        key, app_first = p["key"], True
        folders = [root / "live" / CL.folder_name(p["date"], p["slug"]) / CL.WORK_DIR, root / "live"]
    elif parts[0] == "live" and len(parts) in (2, 3):
        p = CL.parse(name)
        if not p or p["prep"]:
            return []
        if len(parts) == 3 and parts[1] != CL.folder_name(p["date"], p["slug"]):
            return []
        key, app_first = p["key"], p["rest"].startswith(".app.")
        folders = [root / "live" / parts[1] / CL.WORK_DIR] if len(parts) == 3 else [root / "live"]
    else:
        return []
    names = [key + ".app.sync.json", key + ".sync.json"]
    if not app_first:
        names.reverse()
    return [f / n for f in folders for n in names]


def server_call_id(root, rel: str) -> Optional[str]:
    """The server id of the call `rel` belongs to, from the call's sync record (field `callID`), or None: no record, an
    unreadable one, no id, or a call removed from the server or deleted on another device. Reads only the disk."""
    if root is None or not isinstance(rel, str):
        return None
    for p in _sync_records(Path(root), rel):
        if os.path.islink(p) or not p.is_file():
            continue
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None                                       # fail closed: a broken record never names a call
        if not isinstance(st, dict):
            return None
        cid = st.get("callID")
        if st.get("removed") is True or st.get("deletedElsewhere") is True:
            return None
        return cid.lower() if isinstance(cid, str) and _UUID.match(cid) else None
    return None


_CALL_FILE = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}-[^/]+$")


def call_file(rel: str) -> bool:
    """A file of a recorded call by its name and place (`live/`, `video/`); a preparation (`prep-...`) is not one."""
    return rel.split("/", 1)[0] in ("live", "video") and _CALL_FILE.match(rel.rsplit("/", 1)[-1]) is not None


def engine_mode(wire: Any) -> Optional[str]:
    """`m2` -> `M2`; None for anything else (the caller refuses)."""
    return ENGINE.get(str(wire or "").lower())


def store_mode(support, project_id: str, wire: str) -> None:
    """`<support>/sx3/<project id>/mode.json`: the mode the ops of the project run in."""
    if _SAFE_ID.match(project_id) and wire in ENGINE:
        d = Path(support) / "sx3" / project_id
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / "mode.json", json.dumps({"mode": wire, "at": time.time()}).encode("utf-8"))


def stored_mode(support, project_id: str) -> Optional[str]:
    """The wire mode of `store_mode`, None when there is none."""
    try:
        d = json.loads((Path(support) / "sx3" / project_id / "mode.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    m = d.get("mode") if isinstance(d, dict) else None
    return m if m in ENGINE else None


def wire_mode(engine: str) -> str:
    return WIRE[engine]


def _iso(ts: Optional[float]) -> Optional[str]:
    if not isinstance(ts, (int, float)):
        return None
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _expired(at: Any, now: float) -> bool:
    if not isinstance(at, str) or not at:
        return False
    try:
        t = _dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    return t.timestamp() < now


class FolderMissing(ValueError):
    """PB-438: the project folder is not there (an unmounted disk). A ValueError, so every older caller still refuses
    the op; the worker names it `folder_missing` instead of `bad_op`."""


class DownloadFailed(Exception):
    """One object could not be brought down. Carries only a reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _MemManifest:
    """A throwaway ManifestPort for downloads into a fragment (the module that asked keeps its own records)."""

    def __init__(self) -> None:
        self._d: Dict[str, dict] = {}

    def get(self, key: str) -> Optional[dict]:
        e = self._d.get(key)
        return dict(e) if e else None

    def update(self, key: str, **fields: Any) -> None:
        self._d.setdefault(key, {}).update(fields)


def exclusions_of(value: Any) -> Optional[X.Exclusions]:
    """The exclusion list from the app: a list of the person's patterns, added to the defaults (an empty list never
    sends `.git/`, `node_modules/` or logs), or the dict of `Exclusions.to_dict` (the whole list, sizes included).
    None when nothing usable was given."""
    if isinstance(value, dict):
        return X.Exclusions.from_dict(value)
    if isinstance(value, (list, tuple)) and all(isinstance(p, str) for p in value):
        return X.default_config(list(value))
    return None


class Session:
    """What every project of one worker run shares: the API client, the dedup key, the support folder, the person's
    id and the mode handshake (`set_mode(project_id, engine_mode) -> bool`, given by the worker)."""

    def __init__(self, api: A.SX3Api, dedup_key: bytes, support, *, retry: Optional[RetryPolicy] = None,
                 set_mode: Optional[Callable[[str, str], bool]] = None, sleep: Callable[[float], None] = time.sleep):
        if not isinstance(dedup_key, (bytes, bytearray)) or len(dedup_key) != 32:
            raise ValueError("dedup key must be 32 bytes")
        self.api = api
        self._dedup = bytes(dedup_key)
        self.support = Path(support)
        self.retry = retry or RetryPolicy()
        self.set_mode_cb = set_mode
        self.sleep = sleep
        self._me: Optional[str] = None
        self._lock = threading.Lock()

    def __repr__(self) -> str:                       # never the key
        return "Session(<support>)"

    @property
    def dedup_key(self) -> bytes:
        return self._dedup

    def me(self) -> str:
        with self._lock:
            if self._me is None:
                self._me = self.api.me_id()            # raises: an unknown person never makes `mine` False
            return self._me

    def project(self, project_id: str, root=None, *, slug: Optional[str] = None, workspace=None,
                exclusions: Any = None, cloud_synced: bool = False, graph_org: Optional[str] = None,
                graph_uid: Optional[str] = None) -> "ProjectHost":
        return ProjectHost(self, project_id, root, slug=slug, workspace=workspace, exclusions=exclusions,
                           cloud_synced=cloud_synced, graph_org=graph_org, graph_uid=graph_uid)

    def hmac_file(self, path) -> str:
        with open(path, "rb") as f:
            return crypto.hmac_plain_stream(f, self._dedup)

    @property
    def workspace_root(self) -> Path:
        return self.support / "workspace"

    def save_mode(self, project_id: str, wire: str) -> None:
        """D4: the mode the app acked (and read back from projects.json) is the mode the next ops run in."""
        store_mode(self.support, project_id, wire)


class ServerPort:
    """The `server` port of `sx3.switch` and `sx3.mirror` for one project."""

    def __init__(self, ph: "ProjectHost", on_download: Optional[Callable[[], None]] = None):
        self.ph = ph
        self.on_download = on_download

    def objects(self) -> List[dict]:
        me = self.ph.session.me()
        now = time.time()
        out = []
        for o in self.ph.session.api.list_objects(self.ph.project_id):
            out.append({"object_id": o.get("object_id"), "rel": o.get("rel_path"), "kind": o.get("kind"),
                        "origin": o.get("origin"), "hmac_plain": o.get("hmac_plain"),
                        "size": int(o.get("bytes") or 0), "mine": o.get("owner_id") == me,
                        "expired": _expired(o.get("expires_at"), now), "confirmed": o.get("state") == CONFIRMED,
                        "call_id": o.get("call_id")})
        return out

    def download(self, obj: Any, dest) -> None:
        oid = obj.get("object_id") if isinstance(obj, dict) else getattr(obj, "object_id", None)
        dest = Path(dest)
        out = self.ph.transfer(_MemManifest(), None).download(str(oid), dest.parent, dest.name, purpose="own")
        if out.state != "downloaded":
            raise DownloadFailed(out.reason or "failed")
        if self.on_download is not None:
            with contextlib.suppress(Exception):
                self.on_download()

    def delete(self, ids: Iterable[str]) -> bool:
        for oid in ids:
            self.ph.session.api.delete_object(str(oid))      # 204 and 410 are success; anything else raises
        return True

    def _storage(self) -> dict:
        return self.ph.session.api.project_storage(self.ph.project_id)

    def pending_elsewhere(self) -> Optional[List[str]]:
        v = self._storage().get("other_mac_pending")
        if v is True:
            return ["another Mac"]
        if v is False:
            return []
        return None                                            # unknown: the switch to M1 is refused

    def org_forbids_m1(self) -> Optional[bool]:
        allowed = self._storage().get("allowed_modes")
        if not isinstance(allowed, list):
            return None
        return "m1" not in [str(m).lower() for m in allowed]


class ProjectHost:
    """The ports of one project (server project id `project_id`, folder `root`)."""

    def __init__(self, session: Session, project_id: str, root=None, *, slug: Optional[str] = None, workspace=None,
                 exclusions: Any = None, cloud_synced: bool = False, graph_org: Optional[str] = None,
                 graph_uid: Optional[str] = None):
        if not isinstance(project_id, str) or not _SAFE_ID.match(project_id):
            raise ValueError("bad project id")
        self.session = session
        self.project_id = project_id
        self.root = Path(root) if root else None
        self.slug = slug
        self.cloud_synced = bool(cloud_synced)
        self.base = session.support / "sx3" / project_id
        self.base.mkdir(parents=True, exist_ok=True)
        if workspace:
            self._workspace(workspace)                          # refused unless `<support>/workspace/<name>`
            _atomic_write(self.base / "workspace.json", json.dumps({"dir": str(workspace)}).encode("utf-8"))
            self.workspace: Optional[Path] = Path(workspace)
        else:
            self.workspace = self._stored("workspace.json", "dir", Path)
        ex = exclusions_of(exclusions)
        if ex is not None:
            _atomic_write(self.base / "exclusions.json", json.dumps(ex.to_dict(), sort_keys=True).encode("utf-8"))
        self.exclusions = ex if ex is not None else self._stored_exclusions()
        if graph_org is not None or graph_uid is not None:
            if not (_UUID.match(str(graph_org or "")) and _SAFE_UID.match(str(graph_uid or ""))):
                raise ValueError("org_id must be a uuid and uid a project uid")
            GraphSync.remember(self.base, graph_org, graph_uid)         # kept for the ops that do not carry them
        g = GraphSync.recall(self.base)
        self.graph_cfg: Optional[dict] = g

    # ---- paths and records ---------------------------------------------------------------------------------------

    def _stored(self, name: str, key: str, cast=str):
        try:
            d = json.loads((self.base / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        v = d.get(key) if isinstance(d, dict) else None
        return cast(v) if isinstance(v, str) and v else None

    def acked_mode(self) -> Optional[str]:
        """The engine mode the app last acked for this project (D4), or None when it never did."""
        return engine_mode(self._stored("mode.json", "mode"))

    def _stored_exclusions(self) -> X.Exclusions:
        try:
            d = json.loads((self.base / "exclusions.json").read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return X.Exclusions.from_dict(d)
        except (OSError, ValueError):
            pass
        return X.default_config()

    @property
    def overwritten_dir(self) -> Path:
        return self.session.support / "sx3" / "overwritten" / self.project_id

    def manifest(self, name: str) -> MigrationManifest:
        return MigrationManifest(self.base / name, self.root)

    def transfer(self, manifest, journal: Optional[str]) -> Transfer:
        tmp = self.base / "tmp" / ("up-" + (journal or "dl"))
        tmp.mkdir(parents=True, exist_ok=True)
        j = PT.Journal(self.base / "parts" / journal) if journal else None
        return Transfer(self.session.api, manifest, retry=self.session.retry, sleep=self.session.sleep, tmp_dir=tmp,
                        journal=j)

    def _need_root(self) -> Path:
        if self.root is None or not self.root.is_dir():
            raise FolderMissing("project folder is missing")
        return self.root

    # ---- small ports ---------------------------------------------------------------------------------------------

    def hmac_file(self, path) -> str:
        return self.session.hmac_file(path)

    def inventory(self, root) -> list:
        return INV.build_inventory(root, self.exclusions).upload

    def is_cloud_synced(self, path) -> bool:
        if self.cloud_synced:
            return True                                        # the app saw a File Provider or a shared folder
        return X.cloud_folder_on_disk(path) is not None

    @staticmethod
    def voice_store_has(rel: str) -> bool:
        return False                                          # the voice-store move is not proven in this block

    def graph(self) -> Optional[GraphSync]:
        """The graph of this project (PB-285), or None while the app has not said which organization and which evidence
        store the project has (`org_id` and `uid` on an op; kept after the first)."""
        return GraphSync(self, self.graph_cfg["org_id"], self.graph_cfg["uid"]) if self.graph_cfg else None

    def graph_counts_match(self):
        """The check before the flip (spec 8.2 step 3): the local graph is on the server and the counts match. True / False /
        "wait" (an object is not confirmed yet). Without the app's graph settings nothing is known about a store: True."""
        g = self.graph()
        return True if g is None else g.counts_ok()

    @staticmethod
    def restore_graph(project_id: str) -> bool:
        return True                                           # D3: nothing left the Mac, nothing to bring back

    def status(self, object_id: str) -> dict:
        m = self.session.api.get_object(object_id)
        st = m.get("state")
        return {"state": st, "verified_at": m.get("verified_at"), "backup_verified_at": m.get("backup_verified_at"),
                "wrapped_key": "stored" if st == CONFIRMED else None,
                "flagged_at": "flagged" if m.get("flagged") else None}

    @staticmethod
    def unpack(obj: Any, path) -> List[tuple]:
        rel = obj.get("rel") if isinstance(obj, dict) else getattr(obj, "rel", None)
        base = str(rel).rsplit("/", 1)[0] if isinstance(rel, str) and "/" in rel else ""
        members = AR.unpack(Path(path).read_bytes())
        return [("{}/.work/{}".format(base, n) if base else ".work/" + n, data) for n, data in members.items()]

    def build_archives(self, root, unit: str) -> list:
        """engine-T2 for one folder that holds a `.work/`: one archive per call (members are project paths), and the
        researched pages of a one-call folder as their own objects (`members` is the page itself)."""
        try:
            built = AR.build_folder_archives(root, unit)
        except (ValueError, OSError):
            return []
        out = []
        for call, res in sorted(built.items()):
            if res.data is None:
                continue
            out.append(SimpleNamespace(rel=AR.archive_rel(unit, call), kind="work_archive", data=res.data,
                                       stripped=res.stripped, call=call, residue=dict(res.residue),
                                       members=tuple("{}/{}/{}".format(unit, WORK_DIR, n) for n in res.entries)))
        if len(built) == 1:
            call = next(iter(built))
            try:
                up = AR.upload_objects(root, unit, call)
            except (ValueError, OSError):
                up = None
            for o in (up.objects if up else ()):
                if o.kind == "web_pages":
                    out.append(SimpleNamespace(rel=o.rel, kind="web_pages", data=o.data, stripped=False,
                                               members=(o.rel,)))
        return out

    # ---- uploads -------------------------------------------------------------------------------------------------

    def _current(self, rel_path: str) -> Optional[dict]:
        """The current confirmed object of a path inside the project, or None."""
        for o in self.session.api.list_objects(self.project_id):
            if o.get("rel_path") == rel_path and o.get("state") == CONFIRMED:
                return o
        return None

    def _upload(self, tr: Transfer, manifest, spec: UploadSpec, hmac_plain: Optional[str]) -> UploadOutcome:
        """`Transfer.upload`, and once more after `replaces_stale`: a confirm the server took but the record missed
        (a kill) left a current revision. Same bytes: that object is adopted. Other bytes: it is replaced."""
        out = tr.upload(spec)
        if out.state == CONFIRMED or out.reason != "replaces_stale":
            return out
        try:
            cur = self._current(spec.rel_path or "")
        except (A.ApiError, A.NetworkError):
            return out
        if cur is not None and hmac_plain and cur.get("hmac_plain") == hmac_plain:
            manifest.update(spec.manifest_key, state=CONFIRMED, object_id=cur.get("object_id"), rev=cur.get("rev"),
                            hmac_plain=hmac_plain, confirm_failures=0, flagged=False, awaiting_object_id=None,
                            verified_at=cur.get("verified_at"), local_delete_ok=bool(cur.get("local_delete_ok")))
            return UploadOutcome(CONFIRMED, None, cur.get("object_id"), cur.get("rev"),
                                 bool(cur.get("local_delete_ok")))
        again = dataclasses.replace(spec, replaces=cur.get("object_id") if cur else None)
        if again.replaces == spec.replaces:
            return out
        return tr.upload(again)

    def _built_source(self, key: str, data: bytes) -> Path:
        d = self.base / "tmp" / "built"
        d.mkdir(parents=True, exist_ok=True)
        p = d / (hashlib.sha256(key.encode("utf-8")).hexdigest()[:32] + ".bin")
        _atomic_write(p, bytes(data))
        return p

    def migration_uploader(self, manifest: MigrationManifest,
                           after: Optional[Callable[[], None]] = None) -> Callable[[Any], Any]:
        tr = self.transfer(manifest, "migration")

        def up(item):
            try:
                if item.awaiting_object_id:
                    return tr.check_verification(item.key)        # engine-T6 host rule: never a new revision now
                call_id = None
                if item.kind in CALL_KINDS:
                    call_id = server_call_id(self.root, item.rel)
                    if call_id is None:                           # no request: stays pending, counted in `pending`
                        return UploadOutcome(PENDING, CALL_NOT_SYNCED)
                tmp = None
                src = item.source
                if item.data is not None:
                    src = tmp = self._built_source(item.key, item.data)
                try:
                    try:
                        h = self.hmac_file(src)
                    except OSError:
                        h = None
                    spec = UploadSpec(manifest_key=item.key, source=Path(src), project_id=self.project_id,
                                      kind=item.kind, dedup_key=self.session.dedup_key, rel_path=item.rel,
                                      origin=item.origin, stripped=bool(item.stripped), replaces=item.replaces,
                                      call_id=call_id)
                    return self._upload(tr, manifest, spec, h)
                finally:
                    if tmp is not None:
                        with contextlib.suppress(OSError):
                            os.unlink(tmp)
            finally:
                if after is not None:
                    with contextlib.suppress(Exception):
                        after()
        return up

    def upload_own(self, rel: str, path) -> bool:
        """An own file of an M3 folder (sx3.mirror): one object per path, origin `own`."""
        own = self.manifest("own.json")
        tr = self.transfer(own, "own")
        e = own.get(rel) or {}
        replaces = e.get("object_id") if e.get("state") == CONFIRMED else e.get("replaces")
        try:
            h = self.hmac_file(path)
        except OSError:
            return False
        spec = UploadSpec(manifest_key=rel, source=Path(path), project_id=self.project_id, kind="project_file",
                          dedup_key=self.session.dedup_key, rel_path=rel, origin="own", replaces=replaces)
        out = self._upload(tr, own, spec, h)
        if out.state != CONFIRMED:
            own.update(rel, replaces=replaces)
        return out.state == CONFIRMED

    # ---- the engine objects --------------------------------------------------------------------------------------

    def migration(self, *, conditions=None, events=None, after_upload=None) -> Migration:
        root = self._need_root()
        man = self.manifest("migration.json")
        from .move_calls import kept_here                          # PB-438: a call kept here (Don't sync) is never sent
        from ..task_flow import hidden_call                        # nor one removed from the list of calls
        sup = self.session.support
        return Migration(self.project_id, root, man, inventory=self.inventory,
                         uploader=self.migration_uploader(man, after_upload), build_archives=self.build_archives,
                         conditions=conditions, events=events,
                         call_kept_here=lambda rel: kept_here(root, rel, hidden=lambda t: hidden_call(sup, t)))

    def copy_calls(self, *, conditions=None) -> Migration:
        """M3: the uploader of the calls recorded into the project folder after the project came to the server (Windows
        records them there; QA live, 53ddc1eb: none of their files ever went up). The move's own loop over `copy_inventory`,
        with a manifest of its own, so the move's record stays what the move sent."""
        man = self.manifest("copy-calls.json")
        return Migration(self.project_id, self._need_root(), man, inventory=self.copy_inventory,
                         uploader=self.migration_uploader(man), build_archives=self.build_archives, conditions=conditions)

    def copy_inventory(self, root) -> list:
        """The call files the copy manifest does not know yet: a visible file by its path (a known one is the server's, and
        an edit of it is restored, never sent), a `.work/` folder whole when one of its call files is unknown, as its
        archive is built from the whole folder. A folder with a known file missing waits for the mirror to bring it back,
        so a smaller archive never replaces the complete one. Own files, preparations and the graph are not call files."""
        known = self.manifest("switch.json").entries()
        gone = {work_unit(r) for r in known if work_unit(r) is not None and not os.path.lexists(self.root / r)}
        out, units = [], {}
        for it in self.inventory(root):
            rel = it.rel if hasattr(it, "rel") else it["rel"]
            if never_sent(rel) or rel.startswith("live/graph/"):
                continue
            unit = work_unit(rel)
            if unit is not None:
                units.setdefault(unit, []).append((rel, it))
            elif call_file(rel) and getattr(it, "origin", None) == "pacenote" and rel not in known:
                out.append(it)
        for unit, items in units.items():
            if unit not in gone and any(call_file(r) and r not in known for r, _ in items):
                out += [it for _, it in items]
        return out

    def local_delete(self, mode: str = "M2", events=None) -> LocalDelete:
        return LocalDelete(self.migration(events=events), status=self.status, mode=mode,
                           is_cloud_synced=self.is_cloud_synced, voice_store_has=self.voice_store_has, events=events)

    def switcher(self, mode: str, *, on_download=None, events=None, before_object=None) -> Switcher:
        root = self._need_root()
        return Switcher(self.project_id, root, self.manifest("switch.json"), mode=mode,
                        server=ServerPort(self, on_download), hmac_file=self.hmac_file, set_mode=self.set_mode,
                        status=self.status, inventory=self.inventory, is_cloud_synced=self.is_cloud_synced,
                        voice_store_has=self.voice_store_has, unpack=self.unpack, pending_here=self.pending_here,
                        restore_graph=self.restore_graph, aside_dir=self.base / "aside", tmp_dir=self.base / "tmp",
                        events=events, before_object=before_object)

    def mirror(self, mode: str = "M3", events=None) -> Mirror:
        root = self._need_root()
        return Mirror(self.project_id, root, self.manifest("switch.json"), mode=mode, server=ServerPort(self),
                      hmac_file=self.hmac_file, inventory=self.inventory, upload_own=self.upload_own,
                      unpack=self.unpack, overwritten_dir=self.overwritten_dir, tmp_dir=self.base / "tmp",
                      events=events)

    def set_mode(self, project_id: str, mode: str) -> bool:
        if self.session.set_mode_cb is None or project_id != self.project_id:
            return False
        return self.session.set_mode_cb(project_id, mode) is True

    def retire_migration(self) -> None:
        """After a switch back to M1 finished: the migration manifest names server objects that no longer exist. It
        is moved aside (never deleted), so a later move to the server starts a fresh migration."""
        for name in ("migration", "copy-calls"):
            p = self.base / (name + ".json")
            if p.exists():
                os.replace(p, self.base / "{}.{}.retired.json".format(name, int(time.time())))

    # ---- the workspace (D6, D8) ----------------------------------------------------------------------------------

    def _workspace(self, wsdir) -> tuple:
        """(Workspace, prefix) of a project's workspace folder. Only `<support>/workspace/<name>` is accepted: the root
        itself or another folder would read a manifest in the wrong place and report nothing pending."""
        d = Path(wsdir)
        if not d.is_absolute() or not d.name or not _SAFE_ID.match(d.name) \
                or os.path.normcase(os.path.abspath(d.parent)) != os.path.normcase(
                    os.path.abspath(self.session.workspace_root)):
            raise ValueError("workspace must be a folder in the support folder's workspace/")
        # G8: a confirmed file is hashed again with the same keyed hash right before it is removed
        return Workspace(d.parent, verify=lambda path, e: self.hmac_file(path) == e.get("hmac_plain"),
                         hold=getattr(self, "workspace_hold", None)), d.name

    def pending_here(self) -> Optional[List[str]]:
        """This Mac's pending workspace files of the project. Without a known workspace folder: [] when nothing in the
        whole workspace is pending, None otherwise (unknown: the switch to M1 is refused)."""
        if self.workspace is not None:
            if not self.workspace.parent.is_dir():
                return []
            ws, prefix = self._workspace(self.workspace)
            ws.forget_gone_calls(prefix)                       # PB-367: a deleted call never holds back the switch to M1
            return sorted(r for r, e in ws.entries().items()
                          if r.startswith(prefix + "/") and isinstance(e, dict) and e.get("state") == PENDING
                          and not never_sent(r))
        root = self.session.workspace_root
        if not (root / "manifest.json").exists():
            return []
        Workspace(root).forget_gone_calls()
        anything = [r for r, e in Workspace(root).entries().items()
                    if isinstance(e, dict) and e.get("state") == PENDING and not never_sent(r)]
        return None if anything else []

    def upload_pending(self, wsdir, conditions=None) -> dict:
        """D6: one pass over the project's pending workspace files. Each is stamped, uploaded and confirmed in the
        workspace manifest only when the server confirmed exactly the stamped bytes. `.work` files go only inside
        the call's archive, voice prints never. A call whose every file is confirmed is wiped (`wipe_call`).
        Returns `files`, `calls`, `confirmed`, `oldest`, `stopped` (a STOP_REASONS code or None), `wiped_calls`
        (PB-328: how many calls this pass wiped, a count only), and from PB-332
        `waiting`, `not_synced`, `retry_at`, `items` (see `pending_summary`). PB-332: a pending file that is not sent says
        why on its workspace entry (`Workspace.note_upload`): one that must not go up (never sent, a link, its file gone,
        a `.work` file with no call folder or that is not Pacenote's) is held and never counted; one that keeps failing
        backs off up to an hour and counts as not synced; neither is waiting, so the 5 minute pass ends.
        PB-279: `conditions` (as for the migration) is read before each new file and each call archive; on a pause
        (call, battery under 20%, metered network) nothing new starts, what is confirmed stays, the rest stays pending, the
        call wipe is skipped and the answer carries `paused` (the reason). A pause is not a stop."""
        paused: List[str] = []
        conditions = conditions or getattr(self, "pending_conditions", None)    # the worker sets the attribute

        def halt() -> bool:
            why = pause_reason(conditions)
            if why:
                paused.append(why)
            return bool(why)

        ws, prefix = self._workspace(wsdir)
        side = self.manifest("uploads.json")
        tr = self.transfer(side, "uploads")
        confirmed_now: List[str] = []
        stopped: Optional[str] = None
        if Path(wsdir).parent.is_dir():
            ws.forget_gone_calls(prefix)                       # PB-367: a deleted or moved call leaves no entry
        ents = ws.entries() if Path(wsdir).parent.is_dir() else {}
        mine = {r: e for r, e in ents.items() if r.startswith(prefix + "/") and isinstance(e, dict)}
        # PB-367: a call whose transcript was registered and is gone (deleted or moved, a file of it left behind): what
        # is left of it is never sent; it stays on the disk with its entry, held like a missing file
        left_behind = ws.left_behind_calls(mine)
        names = {r[len(prefix) + 1:] for r in mine}
        now = time.time()

        def note(rel: str, reason: Optional[str], backoff: bool = False, kind=None, call_id=None) -> None:
            """PB-332: every pending file the pass does not send says why on its entry (codes and ids only). A file
            that must not go up is held with no retry; a failure backs off 5, 10, 20, 40 minutes, then every hour."""
            prev = upload_note(mine.get(rel))
            tries = int(prev.get("tries") or 0) + 1 if backoff else 0
            if reason is not None and not (isinstance(reason, str) and re.match(r"^[a-z0-9_]{1,40}$", reason)):
                reason = "not_confirmed"
            if not backoff and prev and prev.get("reason") == reason and prev.get("retry_at") is None \
                    and not prev.get("tries") and (kind is None or prev.get("kind") == kind) \
                    and (call_id is None or prev.get("call_id") == call_id):
                return                                         # the same note: no manifest transaction each pass
            with contextlib.suppress(ValueError, ManifestError):
                ws.note_upload(rel, kind=kind or prev.get("kind"), call_id=call_id or prev.get("call_id"), reason=reason,
                               retry_at=now + retry_delay(tries) if backoff else None, tries=tries)

        def describe(rel: str, prel: str) -> tuple:
            c = C.classify(prel, names)
            cid = server_call_id(ws.root / prefix, prel) if c.kind in CALL_KINDS else None
            return c.kind, cid

        raw: List[str] = []
        units: Dict[str, List[str]] = {}
        for rel, e in sorted(mine.items()):
            if e.get("state") != PENDING:
                continue
            prel = rel[len(prefix) + 1:]
            why_held = held_reason(e)
            path = ws.root / rel
            if never_sent(prel):
                note(rel, "never_sent")                        # never leaves the Mac
                continue
            if os.path.islink(path):
                note(rel, "link")
                continue
            if not path.is_file() or e.get("call") in left_behind:
                note(rel, "missing")                           # the entry stays: a writer may be about to write it
                continue
            work = is_work_path(prel)
            u = work_unit(prel) if work else None
            if work and not u:
                note(rel, "no_call_folder")                    # a .work file at the project root has no call archive
                continue
            if e.get("flagged") or (not work and (side.get(rel) or {}).get("flagged")):
                note(rel, "flagged")                           # a flagged file is never retried by itself
                continue
            if why_held == "not_in_archive" and not prel.lower().endswith(SPLIT_SUFFIX) \
                    and C.classify(prel, names).kind not in ("work_archive", "web_pages"):
                continue                                       # still not Pacenote's: no archive holds it
            retry_at = upload_note(e).get("retry_at")
            if why_held not in (None, CALL_NOT_SYNCED) and why_held not in NOT_SENT_REASONS and why_held != "flagged" \
                    and isinstance(retry_at, (int, float)) and retry_at > now:
                continue                                       # backing off: not before retry_at
            if why_held in NOT_SENT_REASONS or why_held == "flagged":
                note(rel, None)                                # the reason is gone: it waits again
            if work:
                units.setdefault(u, []).append(rel)
            else:
                raw.append(rel)
        for rel in raw:
            if halt():
                break
            prel = rel[len(prefix) + 1:]
            out = self._upload_ws_file(ws, tr, side, rel, prel, names, server_oid=mine[rel].get("object_id"))
            if out is not None and out.state == CONFIRMED:
                confirmed_now.append(rel)
            elif out is not None and out.reason in STOP_REASONS:
                stopped = out.reason
                break
            elif out is None or out.reason == "changed_since_upload":
                # being written, edited or unreadable: tried again after the first backoff step (5 minutes, as before)
                note(rel, "changed_since_upload" if out is not None else "unreadable", backoff=True,
                     kind=describe(rel, prel)[0])
            elif out.state == "flagged" or out.reason == "flagged":
                note(rel, "flagged", kind=describe(rel, prel)[0])
            elif out.reason == "verification_pending" and getattr(ws, "verify", None) is not None:
                # G8 strict mode (Windows M2): the server has the bytes and has not read them back yet. That is a wait,
                # not a failure: it is not held or backed off, so the pass after the read-back wipes the call
                note(rel, None)
            else:
                kind, cid = describe(rel, prel)
                note(rel, out.reason or "not_confirmed", backoff=True, kind=kind, call_id=cid)
        if stopped is None and not paused:
            for unit, rels in sorted(units.items()):
                if halt():
                    break
                got, why = self._upload_ws_unit(ws, tr, side, prefix, Path(wsdir), unit, rels, halt)
                confirmed_now += got
                if paused:
                    break
                if why == READ_BACK_WAIT:
                    for rel in rels:
                        note(rel, None)                        # G8: waits for the server's read-back, not held
                    continue
                if why is not None:
                    stopped = why
                    break
                for rel in rels:
                    if rel in got:
                        continue
                    # the archive went but this file is not in it (a file that is not Pacenote's, a speakers file whose
                    # voices are not saved), or the archive did not go
                    prel = rel[len(prefix) + 1:]
                    if rel.lower().endswith(SPLIT_SUFFIX):
                        note(rel, "voices_not_saved", backoff=True, kind="work")
                    elif C.classify(prel, names).kind not in ("work_archive", "web_pages"):
                        note(rel, "not_in_archive", kind="work")   # stays on this Mac, never retried, never counted
                    else:
                        note(rel, "not_confirmed", backoff=True, kind="work")
        calls = {mine[r].get("call") for r in confirmed_now if mine[r].get("call")}
        after = ws.entries()
        wiped_calls = 0                 # PB-328: how many calls this pass wiped, so the app can log it (a count, no names)
        for call in sorted(calls) if not paused else ():
            group = [e for r, e in after.items() if isinstance(e, dict) and e.get("call") == call]
            if group and all(e.get("state") in WIPEABLE for e in group):
                if ws.wipe_call(call).get("wiped"):
                    wiped_calls += 1
        out = dict(self.pending_summary(ws, prefix), confirmed=len(confirmed_now), stopped=stopped, wiped_calls=wiped_calls)
        if paused:
            out["paused"] = paused[0]
        return out

    @staticmethod
    def pending_summary(ws: Workspace, prefix: str) -> dict:
        """`files`, `calls`, `oldest`: what is not on the server yet and should be (waiting or not synced; the count the
        server is told). PB-332: `waiting` (the next pass sends it: pending, not held, not a file that never leaves the
        Mac; the same rule as WorkspaceService.waitingEntries), `not_synced` (held after failing), `retry_at` (the
        earliest retry, ISO) and `items` (kind, call_id, reason of each such file; no path, no content). A file that must
        not go up (NOT_SENT_REASONS) is in none of them."""
        pend = {r: e for r, e in ws.entries().items()
                if r.startswith(prefix + "/") and isinstance(e, dict) and e.get("state") == PENDING
                and not never_sent(r[len(prefix) + 1:])}
        wait = {r: e for r, e in pend.items() if is_waiting(e)}
        held = {r: e for r, e in pend.items() if is_not_synced(e)}
        due = dict(wait, **held)
        times = [t for e in due.values() for t in [e.get("updated_at") or e.get("prepared_at")]
                 if isinstance(t, (int, float))]
        retries = [t for e in held.values() for t in [upload_note(e).get("retry_at")] if isinstance(t, (int, float))]
        items = [{"kind": upload_note(e).get("kind") or "file", "call_id": upload_note(e).get("call_id"),
                  "reason": held_reason(e) or "queued"} for _, e in sorted(due.items())]
        return {"files": len(due), "calls": len({e.get("call") for e in due.values() if e.get("call")}),
                "oldest": _iso(min(times)) if times else None, "waiting": len(wait), "not_synced": len(held),
                "retry_at": _iso(min(retries)) if retries else None, "items": items}

    def _stamp(self, ws: Workspace, rel: str, path: Path) -> Optional[str]:
        """Hash the file and record it, with the size and mtime seen before hashing (an edit after it never
        confirms). None when it is not there, is being written, or is no longer pending."""
        try:
            st = os.stat(path)
            h = self.hmac_file(path)
            st2 = os.stat(path)
        except OSError:
            return None
        if (st.st_size, st.st_mtime_ns) != (st2.st_size, st2.st_mtime_ns):
            return None
        try:
            ws.stamp(rel, h, size=st.st_size, mtime_ns=st.st_mtime_ns)
        except ValueError:
            return None
        return h

    def _server_call_id(self, object_id: Optional[str]) -> Optional[str]:
        """PB-367: the call id the server keeps for the object this workspace file came from (a call opened from the
        server has no sync record on this Mac: it is inside the call's archive). None when unknown or not a call id."""
        if not isinstance(object_id, str) or not _SAFE_ID.match(object_id):
            return None
        try:
            meta = self.session.api.get_object(object_id)
        except (A.ApiError, A.NetworkError):
            return None
        cid = meta.get("call_id") if isinstance(meta, dict) else None
        return cid.lower() if isinstance(cid, str) and _UUID.match(cid) else None

    def _upload_ws_file(self, ws: Workspace, tr: Transfer, side, rel: str, prel: str, names,
                        server_oid: Optional[str] = None) -> Optional[UploadOutcome]:
        """PB-367: `server_oid` is the object the workspace entry names (a server copy that was edited, or a file this
        Mac confirmed before): without a record in `uploads.json` the edit goes as its new revision (`replaces`), and a
        call kind takes the call id from that object when the call's sync record is not on this Mac."""
        path = ws.root / rel
        if os.path.islink(path) or not path.is_file():
            return None
        e = side.get(rel) or {}
        if e.get("awaiting_object_id"):
            out = tr.check_verification(rel)
            if out.state == CONFIRMED:
                h = (side.get(rel) or {}).get("hmac_plain")
                if not (h and ws.confirm(rel, h, out.object_id, verified_at=self._verified(side, rel))):
                    return UploadOutcome(PENDING, "changed_since_upload", out.object_id)
            return out
        c = C.classify(prel, names)
        call_id = None
        if c.kind in CALL_KINDS:
            call_id = server_call_id(ws.root / rel[:len(rel) - len(prel) - 1], prel)
            if call_id is None and server_oid:
                call_id = self._server_call_id(server_oid)
            if call_id is None:                                # no hash, no request: the next pass looks again
                if e.get("last_reason") != CALL_NOT_SYNCED:
                    side.update(rel, last_reason=CALL_NOT_SYNCED)
                return UploadOutcome(PENDING, CALL_NOT_SYNCED)
        h = self._stamp(ws, rel, path)
        if h is None:
            return None
        replaces = e.get("object_id") if e.get("state") == CONFIRMED else e.get("replaces")
        if not replaces and isinstance(server_oid, str) and _SAFE_ID.match(server_oid):
            replaces = server_oid                              # PB-367: an edited server copy is its new revision
        spec = UploadSpec(manifest_key=rel, source=path, project_id=self.project_id, kind=c.kind,
                          dedup_key=self.session.dedup_key, rel_path=prel, origin=c.origin, replaces=replaces,
                          call_id=call_id)
        out = self._upload(tr, side, spec, h)
        if out.state == CONFIRMED and self._verified(side, rel) is None:
            # G8: confirmed but not read back by the server yet: wait for it as for a 202 (the next pass asks)
            side.update(rel, awaiting_object_id=out.object_id)
            return UploadOutcome(PENDING, "verification_pending", out.object_id)
        if out.state == CONFIRMED and e.get("last_reason"):
            side.update(rel, last_reason=None)
        if out.state == CONFIRMED and not ws.confirm(rel, h, out.object_id, verified_at=self._verified(side, rel)):
            return UploadOutcome(PENDING, "changed_since_upload", out.object_id)   # the next pass sends it again
        return out

    # G8 strict mode: the call's archive is on the server and waits for its read-back (a wait, not a failure: PB-332's
    # back-off would hold the members as not synced and delay the wipe after the read-back by up to an hour)
    def _upload_ws_unit(self, ws: Workspace, tr: Transfer, side, prefix: str, wsdir: Path, unit: str,
                        rels: List[str], halt=None) -> tuple:
        """The `.work` files of one call folder: stamped first, then the call's archive (and its researched pages)
        uploaded; a member is confirmed only when every object of the folder was."""
        hashes = {}
        for rel in rels:
            h = self._stamp(ws, rel, ws.root / rel)
            if h is not None:
                hashes[rel] = h
        objs = self.build_archives(wsdir, unit)
        covered: Dict[str, str] = {}
        vat: Dict[str, Optional[str]] = {}
        for o in objs:
            if halt is not None and halt():
                return [], None                                # a pause: no member is confirmed, the next pass redoes it
            key = prefix + "/" + o.rel
            src = self._built_source(key, o.data)
            try:
                e = side.get(key) or {}
                held = None if e.get("awaiting_object_id") else self._same_confirmed(e, src)
                if e.get("awaiting_object_id"):
                    out = tr.check_verification(key)
                elif held is not None:
                    out = held                                 # same bytes already confirmed: no new revision
                else:
                    replaces = e.get("object_id") if e.get("state") == CONFIRMED else e.get("replaces")
                    spec = UploadSpec(manifest_key=key, source=src, project_id=self.project_id, kind=o.kind,
                                      dedup_key=self.session.dedup_key, rel_path=o.rel, origin="pacenote",
                                      stripped=bool(o.stripped), replaces=replaces)
                    out = self._upload(tr, side, spec, self.hmac_file(src))
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(src)
            if out.state == CONFIRMED and self._verified(side, key) is None:
                side.update(key, awaiting_object_id=out.object_id)     # G8: not read back yet, as a 202
                return [], READ_BACK_WAIT
            if out.state != CONFIRMED:
                if out.reason == "verification_pending" and getattr(ws, "verify", None) is not None:
                    return [], READ_BACK_WAIT
                return [], out.reason if out.reason in STOP_REASONS else None
            for m in o.members:
                covered[prefix + "/" + m] = out.object_id
                vat[prefix + "/" + m] = self._verified(side, key)
        kept = self._keep_vectors(objs)
        done = []
        for rel, h in sorted(hashes.items()):
            if rel.lower().endswith(SPLIT_SUFFIX) and rel.rsplit("/", 1)[-1] not in kept:
                continue                                       # its vectors are not saved: never confirmed, never wiped
            if rel in covered and ws.confirm(rel, h, covered[rel], verified_at=vat.get(rel)):
                done.append(rel)
        return done, None

    @staticmethod
    def _verified(side, key: str) -> Optional[str]:
        """G8: when the server read the object of `key` back (the upload record's `verified_at`), else None."""
        v = (side.get(key) or {}).get("verified_at")
        return v if isinstance(v, str) and v else None

    def _same_confirmed(self, e: dict, src: Path) -> Optional[UploadOutcome]:
        """PB-122-int-F: a built object whose bytes are what this Mac last confirmed for its path, and which the server
        still holds as confirmed, is that object again (a pass that changed nothing uploads nothing). None: upload."""
        oid, h = e.get("object_id"), e.get("hmac_plain")
        if e.get("state") != CONFIRMED or not oid or not h:
            return None
        try:
            if self.hmac_file(src) != h:
                return None
            meta = self.session.api.get_object(str(oid))
        except (OSError, A.ApiError, A.NetworkError):
            return None                                        # the upload decides (and says offline when it is)
        if meta.get("state") != CONFIRMED:
            return None
        return UploadOutcome(CONFIRMED, None, str(oid), meta.get("rev"), bool(meta.get("local_delete_ok")))

    def _keep_vectors(self, objs) -> set:
        """Before a stripped `.speakers.json` is confirmed (and so may be wiped), what the split took out (the voice
        vectors) is saved in this project's voice store under the support folder. The names whose residue is safe."""
        safe = set()
        for o in objs:
            residue = getattr(o, "residue", None)
            call = getattr(o, "call", None)
            if not isinstance(residue, dict) or not call:
                continue
            try:
                if residue:
                    S.save_residue(self.base / "voices", call, residue)
                safe |= set(residue)
            except (OSError, ValueError):
                continue
        return safe

    def fetch(self, items: Iterable[dict], dest, call: Optional[str], purpose: str = "prep") -> dict:
        """D8: download server objects into the workspace as `downloaded` with a fresh `prepared_at` and the
        upcoming call's key. `{"done": [rel], "failed": [{"rel", "code"}]}`."""
        if purpose not in ("own", "open", "prep"):
            purpose = "prep"
        ws, prefix = self._workspace(dest)
        frag = self.base / "tmp" / "fetch"
        frag.mkdir(parents=True, exist_ok=True)
        done, failed = [], []
        for n, it in enumerate(items):
            rel = _safe_rel(it.get("rel")) if isinstance(it, dict) else None
            oid = it.get("object_id") if isinstance(it, dict) else None
            if rel is None or not isinstance(oid, str) or is_voice_print(rel):
                failed.append({"rel": str(it.get("rel") if isinstance(it, dict) else ""), "code": "bad_item"})
                continue
            out = self.transfer(_MemManifest(), None).download(oid, frag, "f{}-{}".format(os.getpid(), n),
                                                                purpose=purpose)
            if out.state != "downloaded":
                failed.append({"rel": rel, "code": out.reason or "failed"})
                continue
            try:
                h = self.hmac_file(out.path)
                ok = ws.add_downloaded(prefix + "/" + rel, str(out.path), h, oid, call=call)
            except (OSError, ValueError):
                ok = False
            if ok:
                done.append(rel)
            else:
                failed.append({"rel": rel, "code": "not_replaced"})   # a pending or edited file is never replaced
            with contextlib.suppress(OSError):
                os.unlink(out.path)
        return {"done": done, "failed": failed}


def decode_dedup_key(text: Any) -> Optional[bytes]:
    try:
        raw = base64.b64decode(str(text or ""), validate=True)
    except (ValueError, TypeError):
        return None
    return raw if len(raw) == 32 else None
