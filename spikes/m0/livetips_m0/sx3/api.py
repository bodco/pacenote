"""PB-122 engine-T5 (SX3): the client side of the object routes (contract 3, 4, 5).

What lives here: one small HTTP seam (`Transport`), the problem body of the contract mapped to exceptions, and the
calls the transfer needs (`init`, `confirm`, `get_object`, `download_info`, the presigned PUT and GET). Retrying and
the decision what a state means for a file belong to `transfer.py`; this module only says what the server answered.

Security rules kept here:
- The session token goes only to the API base. A presigned storage URL gets no `Authorization` header and no
  Pacenote header (the signature is the credential there).
- No redirect is followed, so a token can never be forwarded to another host.
- Exceptions and reprs never carry a request body, a URL with a signature, the object key or the token.
"""
from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import BinaryIO, Callable, Dict, NamedTuple, Optional, Tuple, Union

_ERROR_BODY_CAP = 64 * 1024
_COPY_STEP = 1 << 20


class Response(NamedTuple):
    status: int
    headers: Dict[str, str]     # keys lower-cased
    body: bytes                 # empty when the body went to a sink


class NetworkError(Exception):
    """The request did not get an answer (no route, reset, timeout). Never carries the URL."""


class Transport:
    """The seam every request goes through. Tests pass a fake that serves the contract in memory."""

    def request(self, method: str, url: str, headers: Optional[Dict[str, str]] = None,
                body: Union[bytes, BinaryIO, None] = None, sink: Optional[BinaryIO] = None,
                timeout: float = 60.0) -> Response:
        """Send one request. `body` is bytes or a binary file (then `Content-Length` is in `headers`). On a 2xx answer
        with a `sink`, the body is written to the sink and `Response.body` is empty. Raises NetworkError."""
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D401 - urllib hook
        return None


class UrllibTransport(Transport):
    """Standard-library transport. Redirects are never followed."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0) -> Response:
        req = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))
        try:
            with self._opener.open(req, timeout=timeout) as r:
                status, head = r.status, {k.lower(): v for k, v in r.headers.items()}
                if sink is None:
                    return Response(status, head, r.read())
                while True:
                    piece = r.read(_COPY_STEP)
                    if not piece:
                        return Response(status, head, b"")
                    sink.write(piece)
        except urllib.error.HTTPError as e:
            head = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
            try:
                data = e.read(_ERROR_BODY_CAP)
            except (OSError, http.client.HTTPException):
                data = b""
            return Response(e.code, head, data)
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise NetworkError(type(e).__name__) from None


# ---------------------------------------------------------------- problems (contract section 4)

class ApiError(Exception):
    """A non-2xx answer. `type` and `code` are the stable machine fields of the problem body."""

    def __init__(self, status: int, type_: str = "", code: str = "", message: str = ""):
        super().__init__("{} {}/{}".format(status, type_ or "-", code or "-"))
        self.status = status
        self.type = type_
        self.code = code
        self.message = message[:300]


class QuotaExceeded(ApiError):                      # 402: files stay pending, the host shows the limit
    def __init__(self, status, type_, code, message, quota="", limit=None, used=None, resets_at=None):
        super().__init__(status, type_, code, message)
        self.quota, self.limit, self.used, self.resets_at = quota, limit, used, resets_at


class ObjectGone(ApiError):                         # 410: reason is deleted, expired, purged or upload_expired
    def __init__(self, status, type_, code, message, reason="", at=None):
        super().__init__(status, type_, code, message)
        self.reason, self.at = reason, at


class UpgradeRequired(ApiError):                    # 426: "Update Pacenote"
    def __init__(self, status, type_, code, message, min_version=""):
        super().__init__(status, type_, code, message)
        self.min_version = min_version


class RetryLater(ApiError):                         # 503 uploads_paused, 429 rate limit: the caller decides when
    def __init__(self, status, type_, code, message, retry_after_s=None):
        super().__init__(status, type_, code, message)
        self.retry_after_s = retry_after_s


class Conflict(ApiError):                           # 409
    def __init__(self, status, type_, code, message, failures=None, flagged=False):
        super().__init__(status, type_, code, message)
        self.failures, self.flagged = failures, bool(flagged)


class Unauthorized(ApiError):                       # 401: the session is missing or expired, sign in again
    pass


class Forbidden(ApiError):                          # 403 (forbidden or the existing plan problem)
    pass


class NotFound(ApiError):                           # 404 not_found
    pass


class NotEnabled(ApiError):                         # 404 sx3_not_enabled: the feature is absent on this server
    pass


class Invalid(ApiError):                            # 422
    pass


class ServerError(ApiError):                        # 5xx other than 503 uploads_paused
    pass


class StorageError(ApiError):                       # a presigned PUT or GET was refused (body is not a problem)
    pass


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def problem_from_response(resp: Response) -> ApiError:
    """Map one non-2xx answer of the API to its exception. Unknown or non-JSON bodies still map by status."""
    try:
        body = json.loads(resp.body.decode("utf-8")) if resp.body else {}
    except (UnicodeDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    s = resp.status
    t, c, m = (str(body.get(k) or "") for k in ("type", "code", "message"))
    if s == 402:
        return QuotaExceeded(s, t or "quota", c or "quota_exceeded", m, quota=str(body.get("quota") or ""),
                             limit=body.get("limit"), used=body.get("used"), resets_at=body.get("resets_at"))
    if s == 410:
        return ObjectGone(s, t or "gone", c or "object_gone", m, reason=str(body.get("reason") or ""),
                          at=body.get("at"))
    if s == 426:
        return UpgradeRequired(s, t or "upgrade", c or "client_too_old", m or "Update Pacenote",
                               min_version=str(body.get("min_version") or ""))
    if s in (404, 503) and (t == "not_enabled" or c == "sx3_not_enabled"):
        return NotEnabled(s, t or "not_enabled", c or "sx3_not_enabled", m)   # the feature is off: never "retry later"
    if s == 503 or s == 429:
        after = _int_or_none(body.get("retry_after_s"))
        if after is None:
            after = _int_or_none(resp.headers.get("retry-after"))
        return RetryLater(s, t or "retry_later", c or ("uploads_paused" if s == 503 else "rate_limited"), m,
                          retry_after_s=after)
    if s == 409:
        return Conflict(s, t or "conflict", c, m, failures=_int_or_none(body.get("failures")),
                        flagged=body.get("flagged"))
    if s == 401:
        return Unauthorized(s, t or "unauthorized", c, m)
    if s == 403:
        return Forbidden(s, t or "forbidden", c, m)
    if s == 404:
        if t == "not_enabled" or c == "sx3_not_enabled":
            return NotEnabled(s, t or "not_enabled", c or "sx3_not_enabled", m)
        return NotFound(s, t or "not_found", c, m)
    if s == 422:
        return Invalid(s, t or "invalid", c, m)
    if s >= 500:
        return ServerError(s, t, c, m)
    return ApiError(s, t, c, m)


# ---------------------------------------------------------------- the client

class SX3Api:
    """The object routes of contract section 5 that a transfer needs."""

    def __init__(self, base_url: str, transport: Transport, token_provider: Callable[[], str],
                 user_agent: str = "Pacenote", timeout: float = 60.0, allow_insecure_storage: bool = False):
        self._base = base_url.rstrip("/")
        self._transport = transport
        self._token = token_provider
        self._ua = user_agent
        self._timeout = timeout
        self._allow_insecure_storage = allow_insecure_storage
        # PB-122-int-E: told about every 401, not-enabled answer and missing answer of an API route, also where an
        # engine module turns the exception into "unknown" (the worker then asks for a token or reports the error)
        self.observer: Optional[Callable[[Exception], None]] = None

    def _observe(self, err: Exception) -> None:
        if self.observer is not None:
            try:
                self.observer(err)
            except Exception:
                pass

    def __repr__(self) -> str:                      # never the token
        return "SX3Api(<base>)"

    # -- API routes (token, problem mapping)

    def _json(self, method: str, path: str, payload: Optional[dict] = None) -> Tuple[int, dict]:
        headers = {"Authorization": "Bearer " + self._token(), "Pacenote-Problems": "2",
                   "User-Agent": self._ua, "Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            resp = self._transport.request(method, self._base + path, headers, data, None, self._timeout)
        except NetworkError as e:
            self._observe(e)
            raise
        if not 200 <= resp.status < 300:
            err = problem_from_response(resp)
            self._observe(err)
            raise err
        if resp.status == 204 or not resp.body:
            return resp.status, {}
        try:
            body = json.loads(resp.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ServerError(resp.status, "", "bad_body", "answer is not JSON") from None
        if not isinstance(body, dict):
            raise ServerError(resp.status, "", "bad_body", "answer is not an object")
        return resp.status, body

    def init(self, request: dict) -> Tuple[int, dict]:
        """POST /v1/objects/init. 201 created or 200 the same session again (idempotent, contract 3)."""
        return self._json("POST", "/v1/objects/init", request)

    def confirm(self, object_id: str, sha256_cipher: str, size: int) -> Tuple[int, dict]:
        """POST /v1/objects/{id}/confirm. 200 confirmed, 202 the hash is being read back (poll `get_object`)."""
        return self._json("POST", "/v1/objects/{}/confirm".format(object_id),
                          {"sha256_cipher": sha256_cipher, "bytes": size})

    def get_object(self, object_id: str) -> dict:
        return self._json("GET", "/v1/objects/{}".format(object_id))[1]

    def download_info(self, object_id: str, purpose: str = "own") -> dict:
        """POST /v1/objects/{id}/download: the presigned GET and the unwrapped object key (never log the answer)."""
        return self._json("POST", "/v1/objects/{}/download".format(object_id), {"purpose": purpose})[1]

    # -- routes of the integration block (PB-122-int-E): listing, delete, the project's storage mode, the pending report

    def me_id(self) -> str:
        """GET /v1/me: the signed-in person's id (`user.id`). Raises ServerError when the answer has none."""
        body = self._json("GET", "/v1/me")[1]
        user = body.get("user") if isinstance(body.get("user"), dict) else {}
        uid = user.get("id") or body.get("id")
        if not isinstance(uid, str) or not uid:
            raise ServerError(200, "", "bad_body", "no user id in the answer")
        return uid

    def list_objects(self, project_id: str, call_id: Optional[str] = None, kind: Optional[str] = None,
                     current_only: bool = True, limit: int = 200, max_pages: int = 1000) -> list:
        """GET /v1/objects for a project, every page (`next_cursor`). An error on any page raises: a partial listing
        is never returned, since a missing object would look like "nothing to keep"."""
        items: list = []
        cursor: Optional[str] = None
        for _ in range(max_pages):
            q = {"project_id": project_id, "current_only": "true" if current_only else "false", "limit": str(limit)}
            if call_id:
                q["call_id"] = call_id
            if kind:
                q["kind"] = kind
            if cursor:
                q["cursor"] = cursor
            body = self._json("GET", "/v1/objects?" + urllib.parse.urlencode(q))[1]
            page = body.get("items")
            if not isinstance(page, list):
                raise ServerError(200, "", "bad_body", "object list has no items")
            items += [o for o in page if isinstance(o, dict)]
            nxt = body.get("next_cursor")
            if not nxt:
                return items
            if not isinstance(nxt, str) or nxt == cursor:
                raise ServerError(200, "", "bad_body", "object list cursor does not advance")
            cursor = nxt
        raise ServerError(200, "", "bad_body", "object list has too many pages")

    def delete_object(self, object_id: str) -> bool:
        """DELETE /v1/objects/{id}. True on 204 and on 410 (already deleted); every other answer raises."""
        try:
            self._json("DELETE", "/v1/objects/{}".format(urllib.parse.quote(object_id, safe="")))
        except ObjectGone:
            return True
        return True

    def project_storage(self, project_id: str) -> dict:
        """GET /v1/projects/{id}/storage: mode, exclusions, allowed_modes, other_mac_pending."""
        return self._json("GET", "/v1/projects/{}/storage".format(urllib.parse.quote(project_id, safe="")))[1]

    def set_project_storage(self, project_id: str, mode: str, exclusions: Optional[list] = None) -> dict:
        """PUT /v1/projects/{id}/storage. `mode` is the wire word (`m1`, `m2`, `m3`)."""
        payload: dict = {"mode": mode}
        if exclusions is not None:
            payload["exclusions"] = list(exclusions)
        return self._json("PUT", "/v1/projects/{}/storage".format(urllib.parse.quote(project_id, safe="")),
                          payload)[1]

    def report_pending(self, project_id: str, files: int, calls: int, oldest: Optional[str]) -> None:
        """PUT /v1/projects/{id}/storage/pending: how many files of the project wait on this Mac (feeds the other
        Macs' `other_mac_pending`). Body shape not verified against the server source (PB-122-int-E note)."""
        self._json("PUT", "/v1/projects/{}/storage/pending".format(urllib.parse.quote(project_id, safe="")),
                   {"pending": files > 0, "files": int(files), "calls": int(calls), "oldest": oldest})

    # -- the project graph (PB-285, routes of the server's graph_ingest.py and graph_admin.py; both take `org_id`)

    def graph_post(self, org_id: str, route: str, payload: dict) -> Tuple[int, dict]:
        """POST /v1/<route>?org_id=: `graph/ingest` (one part of one extraction run) or `graph/override`."""
        return self._json("POST", "/v1/{}?{}".format(route, urllib.parse.urlencode({"org_id": org_id})), payload)

    def graph_edits(self, org_id: str, project_id: str) -> dict:
        """GET /v1/graph/edits: the caller's own overrides, merges and meeting groups of the project (the read-back)."""
        q = urllib.parse.urlencode({"org_id": org_id, "project_id": project_id})
        return self._json("GET", "/v1/graph/edits?" + q)[1]

    # -- presigned storage URLs (no token, no Pacenote header)

    def _check_storage_url(self, url: str) -> None:
        scheme = urllib.parse.urlsplit(url).scheme
        if scheme != "https" and not (self._allow_insecure_storage and scheme == "http"):
            raise StorageError(0, "storage", "bad_url", "presigned URL is not https")

    def put_bytes(self, put: dict, body: BinaryIO, size: int) -> None:
        """PUT the finished object to the presigned URL of `init` (single PUT)."""
        url = str(put.get("url") or "")
        self._check_storage_url(url)
        headers = {str(k): str(v) for k, v in (put.get("headers") or {}).items()
                   if str(k).lower() not in ("authorization", "pacenote-problems", "content-length")}
        headers["Content-Length"] = str(size)
        resp = self._transport.request(str(put.get("method") or "PUT"), url, headers, body, None, self._timeout)
        if not 200 <= resp.status < 300:
            raise self._storage_error(resp)

    def get_to(self, url: str, sink: BinaryIO) -> None:
        """GET the presigned URL into `sink`."""
        self._check_storage_url(url)
        resp = self._transport.request("GET", url, {}, None, sink, self._timeout)
        if not 200 <= resp.status < 300:
            raise self._storage_error(resp)

    @staticmethod
    def _storage_error(resp: Response) -> ApiError:
        if resp.status >= 500:
            return ServerError(resp.status, "storage", "storage_unavailable", "")
        return StorageError(resp.status, "storage", "storage_refused", "")
