"""PB-280 (SX3 F2): the live fallback of a call. A question the prepared material and the local memory do not cover is
sent to the server's `POST /v1/retrieve` with mode `live` (spec 5.3: asynchronous, `live_fetch_ms` = 800, the tip never
waits for it; an unreachable server is skipped silently and the call goes on with the local material).

Rules:
- Nothing here raises into a tip: every failure gives [] and an outcome word (`timeout`, `offline`, `401`, `422`, ...).
- The question text is never logged or kept: the log row has the time, the outcome, the item count and the elapsed ms.
- The server address, the organization, the project and the token come from the child's environment (the
  `NOTION_TOKEN` way: set by the app for this process only, never in `start.json`, never in a file, never logged).
  Without all four there is no object and not one request.
- The mode words are the route's (`RetrieveIn.mode`: `prepare | live`). The app and the contract say the same;
  `tools/tests/test_sx3_retrieve_mode.py` fails when they drift.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import quote

from .api import NetworkError, Transport, UrllibTransport

MODE_PREPARE = "prepare"
MODE_LIVE = "live"
LIVE_FETCH_MS = 800                    # PB-56 section 11: the Mac's deadline for the whole request, network included
MAX_QUESTION_CHARS = 300               # the route's title limit; a question is cut, never refused
MAX_ITEMS = 4
MAX_TEXT_CHARS = 700
ENV_BASE, ENV_ORG, ENV_PROJECT, ENV_TOKEN = ("PACENOTE_LIVE_BASE", "PACENOTE_LIVE_ORG", "PACENOTE_LIVE_PROJECT",
                                             "PACENOTE_LIVE_TOKEN")
ENV_LOG = "PACENOTE_LIVE_LOG"         # the folder of the timing log (the app's support folder, sx3)
ENV_EXPIRES = "PACENOTE_LIVE_EXPIRES"   # epoch seconds: the access token's end; after it no request is made
LOG_NAME = "live-retrieve.jsonl"
LOG_MAX_BYTES = 256 * 1024

_LOG_LOCK = threading.Lock()


def clean_question(text) -> str:
    """The route refuses control characters; a question becomes one line of at most MAX_QUESTION_CHARS."""
    s = "".join(" " if (ord(c) < 32 or ord(c) == 127) else c for c in str(text or ""))
    return " ".join(s.split())[:MAX_QUESTION_CHARS].strip()


def body_for(project_id: str, question: str, now_iso: str) -> dict:
    """The live request in the route's flat shape: the mode, the project, the time and the question as `query`.
    No context lists, no `call_id`: the route refuses extra fields and a live query needs only the question."""
    return {"mode": MODE_LIVE, "project_id": project_id, "as_of": now_iso, "query": question}


def passages_of(answer: dict) -> List[dict]:
    """The route's `items` as the engine's passages {"src", "date", "text"}, each flagged `server` (PB-56 6.1: the
    window can tell it came from the server). Items without text are dropped; the list is capped."""
    out: List[dict] = []
    items = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        text = " ".join(str(it.get("text") or it.get("quote") or "").split())[:MAX_TEXT_CHARS]
        if not text:
            continue
        frm = it.get("from") if isinstance(it.get("from"), dict) else {}
        out.append({"src": "server", "date": str(frm.get("said_at") or "")[:10], "text": text, "source": "server"})
        if len(out) == MAX_ITEMS:
            break
    return out


class LiveRetrieve:
    def __init__(self, base: str, org_id: str, project_id: str, token: Callable[[], str],
                 transport: Optional[Transport] = None, log_dir: Optional[Path] = None,
                 timeout_ms: int = LIVE_FETCH_MS, clock: Callable[[], float] = time.perf_counter,
                 expires: Optional[float] = None):
        self._expires = expires
        self._base = base.rstrip("/")
        self._org = org_id
        self._project = project_id
        self._token = token
        self._transport = transport or UrllibTransport()
        self._log = (Path(log_dir) / LOG_NAME) if log_dir else None
        self._timeout_ms = max(50, int(timeout_ms))
        self._clock = clock

    def __repr__(self) -> str:                      # never the token, the address or the project
        return "LiveRetrieve(<server>)"

    @classmethod
    def from_env(cls, env=None, log_dir: Optional[Path] = None, transport: Optional[Transport] = None):
        """None unless the app gave this process all four values (flag on, M2 or M3, signed in)."""
        e = os.environ if env is None else env
        base, org, proj, tok = (str(e.get(k) or "").strip() for k in (ENV_BASE, ENV_ORG, ENV_PROJECT, ENV_TOKEN))
        if not (base.startswith("https://") or base.startswith("http://127.0.0.1") or base.startswith("http://localhost")):
            return None
        if not (org and proj and tok):
            return None
        try:
            exp = float(e.get(ENV_EXPIRES)) if e.get(ENV_EXPIRES) else None
        except ValueError:
            exp = None
        if log_dir is None and e.get(ENV_LOG):
            log_dir = Path(str(e.get(ENV_LOG))).expanduser()
        return cls(base, org, proj, lambda: tok, transport=transport, log_dir=log_dir, expires=exp)

    def query(self, question: str, now_iso: Optional[str] = None) -> List[dict]:
        """The server's passages for an uncovered question, or [] (any failure). At most `timeout_ms` of wall time."""
        q = clean_question(question)
        if not q:
            return []
        t0 = self._clock()
        outcome, items = "error", []
        if self._expires is not None and time.time() >= self._expires:
            self._record("expired", 0, 0)       # the call outlived the access token: local material only
            return []
        try:
            iso = now_iso or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            data = json.dumps(body_for(self._project, q, iso), separators=(",", ":")).encode("utf-8")
            headers = {"Authorization": "Bearer " + self._token(), "Content-Type": "application/json",
                       "Accept": "application/json", "Pacenote-Problems": "2", "User-Agent": "Pacenote"}
            url = self._base + "/v1/retrieve?org_id=" + quote(self._org.lower(), safe="")
            resp = self._transport.request("POST", url, headers, data, None, self._timeout_ms / 1000.0)
            elapsed = (self._clock() - t0) * 1000
            if resp.status != 200:
                outcome = str(resp.status)
            elif elapsed > self._timeout_ms:
                outcome = "late"                 # answered, but past the deadline: dropped, the tip is not held for it
            else:
                try:
                    items = passages_of(json.loads(resp.body.decode("utf-8")))
                    outcome = "ok" if items else "empty"
                except (ValueError, UnicodeDecodeError):
                    outcome = "bad_body"
        except NetworkError as e:
            outcome = "timeout" if "timeout" in str(e).lower() else "offline"
        except Exception:  # noqa: BLE001  (the call goes on with the local material)
            outcome = "error"
        self._record(outcome, (self._clock() - t0) * 1000, len(items))
        return items

    def _record(self, outcome: str, ms: float, n: int) -> None:
        if self._log is None:
            return
        row = {"t": int(time.time()), "outcome": outcome, "ms": int(round(ms)), "n": n}
        try:
            with _LOG_LOCK:
                self._log.parent.mkdir(parents=True, exist_ok=True)
                if self._log.exists() and self._log.stat().st_size > LOG_MAX_BYTES:
                    os.replace(self._log, self._log.with_suffix(".jsonl.1"))
                with open(self._log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, separators=(",", ":")) + "\n")
        except OSError:
            pass


def quantile(values: List[float], q: float) -> Optional[float]:
    """Nearest-rank quantile (no interpolation); None for an empty list."""
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(-(-q * len(s) // 1)) - 1))]


def latency_report(log_path) -> Dict[str, object]:
    """p50 and p95 of the time from question to answer over every request that went out (answered, refused, late or
    timed out: a request that ran into the 800 ms limit counts at its full time, so the p95 cannot hide behind the
    limit), the count of each outcome, and how many fell back to the local material (everything but `ok`)."""
    rows: List[dict] = []
    try:
        for line in Path(log_path).read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                rows.append(r)
    except OSError:
        pass
    answered = [float(r["ms"]) for r in rows if r.get("outcome") != "expired" and isinstance(r.get("ms"), (int, float))]
    outcomes: Dict[str, int] = {}
    for r in rows:
        k = str(r.get("outcome"))
        outcomes[k] = outcomes.get(k, 0) + 1
    return {"count": len(rows), "answered": len(answered), "p50_ms": quantile(answered, 0.5),
            "p95_ms": quantile(answered, 0.95), "outcomes": outcomes,
            "fallback": sum(1 for r in rows if r.get("outcome") != "ok")}
