"""The access token of the Pacenote account, asked from the Windows shell by a core step while it runs.

The refresh token turns over on every use and the server ends the session when an older one comes back, so exactly one
place may spend it: the shell, one refresh at a time (win/app/src-tauri/src/session.rs). A step started by the shell
gets the saved session WITHOUT the refresh token, marked `"access": "shell"`, and asks for an access token over the
pipes it already has:

    step -> shell (one stdout line)   {"need": "access", "stale": false}      stale: the last one was refused (401)
    shell -> step (one stdin line)    {"access_token": "...", "for": 840}     good for that many seconds
                                      {"ended": true}                         the server ended this session
                                      {"signed_in": false}                    signed out, or another account signed in
                                      {"offline": "why"}                      the session stays, nothing was refreshed
                                      {"answer": {"error": ...}} or {"error": "why"}      the server refused

A session with its own refresh token (tests, any other caller) is not touched by this module: those callers refresh as
before. Nothing here is written to a file, a log or a command line.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from typing import Any, Optional

MARK = "shell"
_lock = threading.Lock()
_source: Any = None                 # the stdin the request came from; the shell's answers follow on it
_token: Optional[str] = None
_until = 0.0


def held(session: Any) -> bool:
    """The shell keeps this session's refresh token: ask it, never refresh here."""
    return isinstance(session, dict) and session.get("access") == MARK


def signed(session: Any) -> bool:
    """There is a session to make requests with."""
    return isinstance(session, dict) and bool(session.get("refresh_token") or held(session))


def _line(stream) -> str:
    raw = stream.readline()
    return raw.decode("utf-8") if isinstance(raw, bytes) else raw


def read_request(stream=None) -> Any:
    """The step's JSON request: its first line, with stdin left open for the shell's answers. A request spread over
    several lines (typed by hand) is read to the end. ValueError when it is not JSON; nothing at all is {}."""
    global _source, _token, _until
    stream = stream or getattr(sys.stdin, "buffer", None) or sys.stdin
    first = _line(stream)
    try:
        req = json.loads(first or "{}")
    except ValueError:
        rest = stream.read()
        req = json.loads(first + (rest.decode("utf-8") if isinstance(rest, bytes) else rest))
    with _lock:
        _source, _token, _until = stream, None, 0.0
    return req


def expired() -> bool:
    """The token this step holds has run out by its own clock (asked again before a request, not after a 401)."""
    return _token is not None and time.monotonic() >= _until


def ask(stale: bool = False) -> dict:
    """An access token from the shell, or why there is none (see above). `stale`: the server refused the last one."""
    global _token, _until
    with _lock:
        if _token is not None and not stale and time.monotonic() < _until:
            return {"access_token": _token}
        if _source is None:
            return {"offline": "Pacenote did not answer"}
        out = sys.__stdout__
        out.write(json.dumps({"need": "access", "stale": bool(stale)}) + "\n")
        out.flush()
        try:
            a = json.loads(_line(_source) or "null")
        except (ValueError, OSError):
            a = None
        if not isinstance(a, dict):
            return {"offline": "Pacenote did not answer"}
        t = a.get("access_token")
        if isinstance(t, str) and t:
            secs = a.get("for")
            _token, _until = t, time.monotonic() + (secs if isinstance(secs, (int, float)) else 60)
        else:
            _token = None
        return a
