"""One authorized step against the Pacenote server for a thin shell (Windows): the account's session comes on stdin
without its refresh token, and the step asks the shell for an access token when it needs one (`shell_access`). With a
session that has its own refresh token the turned-over session goes back in the answer, as `call_sync` does it.

    out = run_step(req, api, version, handler, http=None)

`req` is the shell's stdin object; `handler(api: call_sync.Api, req) -> dict` makes the requests. The answer gets
`session` when the refresh token turned over and `ended: true` when the server ended the session (the shell forgets it).
Without a saved session the answer is `{"ok": false, "error": "not signed in"}` and nothing is sent. Offline and server
errors become `{"ok": false, "error", "code"?}`; nothing here prints a token, a URL or a server body.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Optional, Tuple

from . import call_sync as CS
from . import shell_access


class StepError(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code, self.text = code, text


def obj(d: bytes) -> Any:
    try:
        return json.loads(d or b"null")
    except ValueError:
        return None


def fields(req: dict) -> dict:
    """A step's fields as the Windows shell sends them (server.rs `request`: at the top level, next to `op` and the
    account's `session`), or nested under `args` (the older shape some callers and tests use)."""
    a = req.get("args")
    return a if isinstance(a, dict) else req


def page_of(a: dict) -> str:
    """The name of a page's open copy (`page`). The shell keeps the account's session under `session` (a dict), so the
    page's name is never read from there; a string `session` is the older nested shape."""
    p = a.get("page")
    if isinstance(p, str):
        return p
    s = a.get("session")
    return s if isinstance(s, str) else ""


def get_json(api: "CS.Api", path: str, ok=(200,)) -> Any:
    """GET path; the JSON answer, or StepError with the server's plain problem text."""
    code, d = api.call("GET", path)
    if code not in ok:
        raise StepError(code, CS.problem_text(d, code))
    return obj(d)


def send_json(api: "CS.Api", method: str, path: str, body: Any, ok=(200, 201, 204)) -> Tuple[int, Any]:
    code, d = api.call(method, path, CS.json_bytes(body) if body is not None else None)
    if code not in ok:
        raise StepError(code, CS.problem_text(d, code))
    return code, obj(d)


def run_step(req: dict, api_url: str, version: str, handler: Callable[["CS.Api", dict], dict],
             http: Optional[CS.Http] = None, now: Optional[float] = None) -> dict:
    session = req.get("session") if isinstance(req.get("session"), dict) else None
    if not shell_access.signed(session):
        return {"ok": False, "error": "not signed in", "signed_in": False}
    try:
        api = CS.Api(api_url, session, http or CS.urllib_http(), version, now)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    try:
        out = handler(api, req)
    except CS.NotSignedIn:
        out = {"ok": False, "error": "not signed in", "signed_in": False}
    except CS.Offline:
        out = {"ok": False, "error": "offline", "offline": True}
    except StepError as e:
        out = {"ok": False, "error": e.text, "code": e.code}
    except CS.ServerError as e:
        out = {"ok": False, "error": str(e), "code": getattr(e, "code", None)}
    if api.ended:
        out["ended"] = True
    elif api.session is not None and api.session != session:
        out["session"] = api.session
    return out
