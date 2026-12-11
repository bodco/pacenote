"""SX3 `.speakers.json` split (spec 2.4, 4.4): what may leave the Mac, and what stays in the voice store.

`split_speakers` rewrites the file from an allowlist. Everything the allowlist drops (the voice vectors `centroid`, `embs`
and `lib_added`, keys added later, values of another shape) is returned as the residue, a list of
`{"path": [...], "value": ...}` entries. The residue goes to the Mac's voice store keyed by call id (`save_residue`) and is
put back by `merge_back` when the call is opened on this Mac, so nothing the allowlist drops is lost at the wipe.

The allowed values are strings, numbers, booleans, nulls and objects of those, so no list of numbers can pass: the only
lists left are `suggestions` and `roster` (lists of objects) and `skipped` (a list of strings).

Pure functions, except `save_residue` and `load_residue`, which take the store folder as a parameter (the host passes
`Application Support/Pacenote/voices/`; no path is written here).
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

Residue = List[Dict[str, Any]]

STORE_PREFIX = "speakers-"      # the store file of a call: speakers-<call id>.json
_CALL_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")
# The key of a residue in the store is the name of the speakers file in the `.work` folder, `<stem>.speakers.json` or
# `<stem>.app.speakers.json`: one call folder can hold more than one stem, and each file has its own vectors.
_VARIANT = re.compile(r"^[^/\\\x00]+\.speakers\.json$")


# ---------------------------------------------------------------- shapes

def _is_num(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:           # an integer too large for a float
        return False


def _is_str(v: Any) -> bool:
    return isinstance(v, str)


def _opt(check: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda v: v is None or check(v)


def _str_or_num(v: Any) -> bool:
    return _is_str(v) or _is_num(v)


# A shaper returns (ok, kept, extras). `extras` are residue entries with paths relative to the value; when ok is False
# the caller moves the whole value to the residue.
Shaped = Tuple[bool, Any, Residue]


def _scalar(check: Callable[[Any], bool]) -> Callable[[Any], Shaped]:
    return lambda v: (True, v, []) if check(v) else (False, None, [])


def _object(fields: Mapping[str, Callable[[Any], bool]]) -> Callable[[Any], Shaped]:
    """A flat object: the listed keys with scalar checks; any other key goes to the extras; a listed key of another
    shape makes the whole object not ok."""
    def shape(v: Any) -> Shaped:
        if not isinstance(v, dict):
            return False, None, []
        kept, extras = {}, []
        for k in sorted(v, key=str):
            if k in fields:
                if not fields[k](v[k]):
                    return False, None, []
                kept[k] = v[k]
            else:
                extras.append({"path": [k], "value": v[k]})
        return True, kept, extras
    return shape


def _opt_object(fields: Mapping[str, Callable[[Any], bool]]) -> Callable[[Any], Shaped]:
    inner = _object(fields)
    return lambda v: (True, None, []) if v is None else inner(v)


def _list_of_objects(fields: Mapping[str, Callable[[Any], bool]]) -> Callable[[Any], Shaped]:
    inner = _object(fields)

    def shape(v: Any) -> Shaped:
        if not isinstance(v, list):
            return False, None, []
        kept, extras = [], []
        for i, item in enumerate(v):
            ok, k, ex = inner(item)
            if not ok:
                return False, None, []
            kept.append(k)
            extras.extend({"path": [i] + e["path"], "value": e["value"]} for e in ex)
        return True, kept, extras
    return shape


def _map_of(check: Callable[[Any], bool]) -> Callable[[Any], Shaped]:
    def shape(v: Any) -> Shaped:
        if isinstance(v, dict) and all(isinstance(k, str) and check(x) for k, x in v.items()):
            return True, dict(v), []
        return False, None, []
    return shape


def _list_of(check: Callable[[Any], bool]) -> Callable[[Any], Shaped]:
    def shape(v: Any) -> Shaped:
        return (True, list(v), []) if isinstance(v, list) and all(check(x) for x in v) else (False, None, [])
    return shape


_QUOTE = {"t": _opt(_str_or_num), "text": _opt(_is_str)}

# Per speaker in `clusters` (spec 2.4). The real writers put None into name, side, first, last_quote, how and score.
_CLUSTER_FIELDS: Dict[str, Callable[[Any], Shaped]] = {
    "name": _scalar(_opt(_is_str)), "side": _scalar(_opt(_is_str)), "seconds": _scalar(_opt(_is_num)),
    "first": _scalar(_opt(_str_or_num)), "how": _scalar(_opt(_is_str)), "score": _scalar(_opt(_is_num)),
    "named_by": _scalar(_opt(_is_str)),
    "sample": _opt_object({"start": _is_num, "end": _is_num}),
    "first_quote": _opt_object(_QUOTE), "last_quote": _opt_object(_QUOTE),
    "suggestions": _list_of_objects({"name": _is_str, "score": _opt(_is_num)}),    # score None: offered by roster, not by voice
}

_TOP: Dict[str, Callable[[Any], Shaped]] = {
    "roster": _list_of_objects({"name": _opt(_is_str), "side": _opt(_is_str), "src": _opt(_is_str)}),
    "overrides": _map_of(_is_str), "merged": _map_of(_is_str),
    "remember": _map_of(lambda x: isinstance(x, bool)), "skipped": _list_of(_is_str),
    "rev": _scalar(_is_num), "updated": _scalar(_is_str), "source": _scalar(_is_str), "edited_at": _scalar(_is_num),
}


def _shape_clusters(v: Any) -> Shaped:
    if not isinstance(v, dict):
        return False, None, []
    kept, extras = {}, []
    for sid in sorted(v, key=str):
        c = v[sid]
        if not isinstance(c, dict):
            extras.append({"path": [sid], "value": c})
            continue
        kc = {}
        for k in sorted(c, key=str):
            shaper = _CLUSTER_FIELDS.get(k)
            ok, kept_v, ex = shaper(c[k]) if shaper else (False, None, [])
            if ok:
                kc[k] = kept_v
                extras.extend({"path": [sid, k] + e["path"], "value": e["value"]} for e in ex)
            else:
                extras.append({"path": [sid, k], "value": c[k]})
        kept[sid] = kc
    return True, kept, extras


# ---------------------------------------------------------------- split and merge

def split_speakers(data: Any) -> Tuple[dict, Residue]:
    """(upload, residue) for a parsed `.speakers.json`. Raises ValueError when `data` is not an object.
    The input is not changed. Splitting `upload` again gives `(upload, [])`."""
    if not isinstance(data, dict):
        raise ValueError("speakers file is not an object")
    upload: dict = {}
    residue: Residue = []
    for key in sorted(data, key=str):
        value = data[key]
        if key == "clusters":
            shaped = _shape_clusters(value)
        elif key in _TOP:
            shaped = _TOP[key](value)
        else:
            shaped = (False, None, [])
        ok, kept, extras = shaped
        if ok:
            upload[key] = kept
            residue.extend({"path": [key] + e["path"], "value": e["value"]} for e in extras)
        else:
            residue.append({"path": [key], "value": copy.deepcopy(value)})
    return upload, residue


def canonical_bytes(obj: Any) -> bytes:
    """Fixed JSON bytes: sorted keys, no spaces, UTF-8, no NaN. The same data always gives the same bytes."""
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError) as e:
        raise ValueError("not serializable as JSON: %s" % e)


def split_speakers_bytes(raw: bytes) -> Tuple[bytes, Residue]:
    """The file as bytes in, the bytes to upload and the residue out. Raises ValueError for anything that is not a JSON
    object: a file that cannot be parsed is never uploaded as it is, it might hold vectors. NaN and Infinity are refused
    too: the residue could not be saved (canonical_bytes), so the file stays out of the archive instead."""
    def _no_constant(name: str) -> Any:
        raise ValueError("speakers file holds %s" % name)
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise ValueError("speakers file is not valid JSON: %s" % type(e).__name__)
    upload, residue = split_speakers(data)
    return canonical_bytes(upload), residue


def merge_back(upload: dict, residue: Residue) -> dict:
    """Put the residue into a copy of `upload`. An entry whose parent is gone is skipped (the call was edited on the
    server meanwhile); a key the file has again is not overwritten (the file's value is newer)."""
    out = copy.deepcopy(upload)
    for entry in residue:
        path, value = entry.get("path"), entry.get("value")
        if not isinstance(path, list) or not path:
            continue
        node: Any = out
        for step in path[:-1]:
            if isinstance(node, dict) and isinstance(step, str) and step in node:
                node = node[step]
            elif isinstance(node, list) and isinstance(step, int) and not isinstance(step, bool) and 0 <= step < len(node):
                node = node[step]
            else:
                node = None
                break
        last = path[-1]
        if isinstance(node, dict) and isinstance(last, str) and last not in node:
            node[last] = copy.deepcopy(value)
    return out


# ---------------------------------------------------------------- the voice store (4.4)

def _store_file(store: Path, call_id: str) -> Path:
    if not isinstance(call_id, str) or not _CALL_ID.match(call_id):
        raise ValueError("call id is not a safe file name")
    return Path(store) / (STORE_PREFIX + call_id + ".json")


def _read_store(path: Path) -> Dict[str, Residue]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    try:
        doc = json.loads(raw.decode("utf-8"))
        speakers = doc["speakers"]
        if not isinstance(speakers, dict) or not all(
                _VARIANT.match(k) and isinstance(v, list) for k, v in speakers.items()):
            raise ValueError("bad shape")
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        raise ValueError("the voice store file of this call is damaged")
    return speakers


def load_residue(store, call_id: str) -> Dict[str, Residue]:
    """`{file name: residue}` kept for the call; {} when there is none.
    A damaged file raises ValueError (it is never read as empty, a save would then destroy the vectors)."""
    return _read_store(_store_file(store, call_id))


def save_residue(store, call_id: str, residues: Mapping[str, Residue]) -> Path:
    """Keep the residue of each speakers file of the call, keyed by the file's name (`<stem>.speakers.json`).
    New entries are merged by path into what is stored, so a later residue (also an empty one) never erases vectors
    saved before. The write is atomic. Returns the file."""
    path = _store_file(store, call_id)
    for k in residues:
        if not _VARIANT.match(k):
            raise ValueError("not a speakers file suffix")
    current = _read_store(path)
    changed = False
    for k, residue in residues.items():
        # merged by path: a path in the new residue replaces the stored value, a stored path the new residue
        # does not have stays (a later split of a file that no longer has the vectors must not erase them)
        by_path = {json.dumps(e["path"]): e for e in current.get(k, [])}
        for e in residue:
            by_path[json.dumps(e["path"])] = {"path": list(e["path"]), "value": e["value"]}
        merged = [by_path[p] for p in sorted(by_path)]
        if merged and merged != current.get(k):
            current[k] = merged
            changed = True
    if not changed:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    data = canonical_bytes({"version": 1, "call_id": call_id, "speakers": current})
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path
