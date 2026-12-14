"""PB-122 engine-T5: an in-memory server built from the SX3 object contract (docs/specs/PB-122-object-contract.md).

It is a `Transport`, so the client code runs against it with no socket. It enforces the contract rather than playing
a script: required fields, `id_taken`, idempotent `init`, `replaces_stale`, the size and SHA-256 of the bytes that were
really PUT compared with what `confirm` claims, a failure count per path with `flagged` from the third failure, the
problem bodies of section 4, and no token on a presigned URL. Knobs inject faults.

All hosts are the placeholders of the contract. Nothing here is a real address, key or token.
"""
import base64
import hashlib
import json
import re
import urllib.parse
import uuid

from livetips_m0.sx3 import api as A

API = "https://api.example.invalid"
STORAGE = "https://storage.example.invalid/o/"
TOKEN = "TEST-ONLY-session-token"
INIT_REQUIRED = ("object_id", "project_id", "kind", "bytes", "chunk_log2", "hmac_plain", "origin", "object_key")
KINDS = {"transcript", "transcript_app", "notes", "notes_app", "brief", "brief_app", "sheet_md", "work_archive",
         "web_pages", "google_copy", "register", "lessons", "recording", "recording_meta", "project_file",
         "text_extract"}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _problem(status, type_, code, message="", headers=None, **extra):
    body = {"type": type_, "code": code, "message": message or code}
    body.update(extra)
    return A.Response(status, dict(headers or {}), json.dumps(body).encode())


class FakeObjectsServer(A.Transport):
    def __init__(self, single_put_max=1 << 20):
        self.single_put_max = single_put_max
        self.objects = {}            # object_id -> dict
        self.bucket = {}             # object_id -> bytes actually PUT
        self.calls = []              # (method, kind, has_auth, has_pacenote_header)
        self.sessions = {}           # object_id -> the init body (idempotency)
        self.path_failures = {}      # path tuple -> count of checksum mismatches
        self.path_flagged = set()
        self.current = {}            # path tuple -> object_id of the confirmed current revision
        # knobs
        self.quota_blocked = False
        self.paused_for = None       # retry_after_s while uploads are paused
        self.min_version_block = None
        self.corrupt_puts = 0        # the next N PUTs store one flipped byte (a natural checksum mismatch)
        self.async_confirm = 0       # the next N confirms answer 202 and finish on the first poll
        self.network_errors = 0      # the next N requests raise NetworkError
        self.transient_5xx = 0       # the next N requests answer 502
        self.expire_session_on_confirm = 0   # the next N confirms answer 410 upload_expired
        self.multipart = False       # init answers mode multipart
        self.gone_downloads = {}     # object_id -> reason
        self.expire_presign_once = 0 # the next N bucket requests answer 403 (an expired signature)
        self.bucket_5xx = 0          # the next N bucket requests answer 503 (storage busy)
        # multipart (engine-T6)
        self.part_size = 5 << 20     # the server's answer in `init`; a test sets a small one
        self.parts = {}              # object_id -> {part_number: bytes} the bucket holds for the open session
        self.part_puts = []          # (object_id, part_number) of every part PUT that reached the bucket
        self.confirm_calls = []      # (object_id, number of parts the bucket held) of every confirm that reached it
        self.incomplete_confirms = 0 # confirms that arrived while a part was missing or of the wrong size
        self.expire_session_on_parts = 0   # the next N parts calls answer 410 upload_expired

    # ------------------------------------------------------------ the Transport

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        if self.network_errors:
            self.network_errors -= 1
            raise A.NetworkError("ConnectionResetError")
        if self.transient_5xx:
            self.transient_5xx -= 1
            return A.Response(502, {}, b"bad gateway")
        parts = urllib.parse.urlsplit(url)
        if url.startswith(STORAGE):
            return self._bucket(method, parts, headers, body, sink)
        assert url.startswith(API), "request to an unknown host"
        has_auth = headers.get("authorization") == "Bearer " + TOKEN
        self.calls.append((method, parts.path, has_auth, "pacenote-problems" in headers))
        if not has_auth:
            return _problem(401, "forbidden", "no_session")
        assert headers.get("pacenote-problems") == "2", "the app sends Pacenote-Problems: 2"
        if self.min_version_block:
            return _problem(426, "upgrade", "client_too_old", "Update Pacenote", min_version=self.min_version_block)
        payload = json.loads(body.decode()) if isinstance(body, (bytes, bytearray)) and body else None
        path = parts.path
        if method == "POST" and path == "/v1/objects/init":
            return self._init(payload)
        m = re.fullmatch(r"/v1/objects/([0-9a-f-]{36})/(confirm|download)", path)
        if method == "POST" and m:
            return self._confirm(m.group(1), payload) if m.group(2) == "confirm" else self._download(m.group(1), payload)
        m = re.fullmatch(r"/v1/objects/([0-9a-f-]{36})/parts", path)
        if m and method in ("GET", "POST"):
            return self._parts(method, m.group(1), payload)
        m = re.fullmatch(r"/v1/objects/([0-9a-f-]{36})", path)
        if method == "GET" and m:
            return self._get(m.group(1))
        return _problem(404, "not_found", "no_route")

    # ------------------------------------------------------------ routes

    def _path_of(self, o):
        return (o["project_id"], o.get("call_id"), o["kind"], o.get("rel_path"))

    def _init(self, p):
        if not isinstance(p, dict):
            return _problem(422, "invalid", "bad_body")
        for f in INIT_REQUIRED:
            if f not in p:
                return _problem(422, "invalid", "missing_field", f)
        try:
            uuid.UUID(p["object_id"]); uuid.UUID(p["project_id"])
            key = base64.b64decode(p["object_key"], validate=True)
        except (ValueError, TypeError):
            return _problem(422, "invalid", "malformed")
        if len(key) != 32 or p["kind"] not in KINDS or not _HEX64.match(p["hmac_plain"]) \
                or not 6 <= p["chunk_log2"] <= 26 or not isinstance(p["bytes"], int) or p["bytes"] < 44 \
                or p["origin"] not in ("pacenote", "own") or "org_id" in p or "owner_id" in p:
            return _problem(422, "invalid", "malformed")
        oid = p["object_id"]
        if oid in self.sessions:
            if self.sessions[oid] != p:
                return _problem(409, "conflict", "id_taken")
            return self._init_answer(oid, 200)
        if self.paused_for:
            return _problem(503, "retry_later", "uploads_paused", retry_after_s=self.paused_for,
                            headers={"retry-after": str(self.paused_for)})
        if self.quota_blocked:
            return _problem(402, "quota", "quota_exceeded", quota="storage_mb", limit=500, used=500.5,
                            used_mb=500.5, resets_at=None)
        cur = self.current.get((p["project_id"], p.get("call_id"), p["kind"], p.get("rel_path")))
        if p.get("replaces") != cur and (p.get("replaces") or cur):
            return _problem(409, "conflict", "replaces_stale")
        rev = 1 + sum(1 for o in self.objects.values() if self._path_of(o) == (p["project_id"], p.get("call_id"),
                                                                               p["kind"], p.get("rel_path")))
        self.sessions[oid] = dict(p)
        self.objects[oid] = {**{k: p.get(k) for k in ("project_id", "call_id", "kind", "rel_path", "bytes",
                                                      "hmac_plain", "chunk_log2", "object_key", "replaces")},
                             "multipart": self.multipart or p["bytes"] > self.single_put_max,
                             "part_size": self.part_size, "object_id": oid, "rev": rev, "state": "uploading", "verified_at": None,
                             "backup_verified_at": None, "confirm_failures": 0, "flagged": False}
        return self._init_answer(oid, 201)

    def _init_answer(self, oid, status):
        o = self.objects[oid]
        body = {"object_id": oid, "rev": o["rev"], "single_put_max": self.single_put_max,
                "expires_at": "2026-12-12T00:00:00Z"}
        if o["multipart"]:
            body.update(mode="multipart", part_size=o["part_size"], part_count=-(-o["bytes"] // o["part_size"]))
        else:
            body.update(mode="single", put={"url": STORAGE + oid + "?sig=PLACEHOLDER", "method": "PUT",
                                            "headers": {"Content-Type": "application/octet-stream"}})
        return A.Response(status, {}, json.dumps(body).encode())

    def _confirm(self, oid, p):
        o = self.objects.get(oid)
        if o is None:
            return _problem(404, "not_found", "not_found")
        if not isinstance(p, dict) or not _HEX64.match(str(p.get("sha256_cipher"))) or not isinstance(p.get("bytes"), int):
            return _problem(422, "invalid", "malformed")
        if o["state"] == "confirmed":
            return self._state(oid, 200)
        if self.expire_session_on_confirm:
            self.expire_session_on_confirm -= 1
            return _problem(410, "gone", "object_gone", reason="upload_expired")
        if o["multipart"]:
            held = self.parts.get(oid, {})
            self.confirm_calls.append((oid, len(held)))
            count = -(-o["bytes"] // o["part_size"])
            if sorted(held) != list(range(1, count + 1)) or any(
                    len(held[n]) != min(o["part_size"], o["bytes"] - (n - 1) * o["part_size"]) for n in held):
                self.incomplete_confirms += 1       # the real server would not complete a half object
                return self._mismatch(oid)
            self.bucket[oid] = b"".join(held[n] for n in sorted(held))
        data = self.bucket.get(oid, b"")
        if len(data) != p["bytes"] or len(data) != o["bytes"]:
            return self._mismatch(oid)
        if self.async_confirm:
            self.async_confirm -= 1
            o["state"] = "pending_verification"
            o["claimed"] = p["sha256_cipher"]
            return self._state(oid, 202)
        if hashlib.sha256(data).hexdigest() != p["sha256_cipher"]:
            return self._mismatch(oid)
        return self._finish(oid)

    def _parts(self, method, oid, payload):
        o = self.objects.get(oid)
        if o is None or not o["multipart"] or o["state"] == "confirmed":
            return _problem(404, "not_found", "not_found")
        if self.expire_session_on_parts:
            self.expire_session_on_parts -= 1
            return _problem(410, "gone", "object_gone", reason="upload_expired")
        held = self.parts.setdefault(oid, {})
        if method == "GET":
            body = {"part_size": o["part_size"],
                    "uploaded": [{"part_number": n, "bytes": len(held[n])} for n in sorted(held)]}
            return A.Response(200, {}, json.dumps(body).encode())
        count = -(-o["bytes"] // o["part_size"])
        nums = (payload or {}).get("part_numbers")
        if not isinstance(nums, list) or not nums or len(nums) > 100 \
                or not all(isinstance(n, int) and 1 <= n <= count for n in nums):
            return _problem(422, "invalid", "malformed")
        body = {"parts": [{"part_number": n, "url": "{}{}?part={}&sig=PLACEHOLDER".format(STORAGE, oid, n),
                           "method": "PUT", "headers": {}, "expires_at": "2026-12-12T00:00:00Z"} for n in nums]}
        return A.Response(200, {}, json.dumps(body).encode())

    def _mismatch(self, oid):
        o = self.objects[oid]
        path = self._path_of(o)
        n = self.path_failures[path] = self.path_failures.get(path, 0) + 1
        o["confirm_failures"] = n
        if n >= 3:
            self.path_flagged.add(path)
            o["flagged"] = True
        return _problem(409, "conflict", "checksum_mismatch", failures=n, flagged=n >= 3)

    def _finish(self, oid):
        o = self.objects[oid]
        o["state"], o["verified_at"] = "confirmed", "2026-12-11T20:00:00Z"
        self.current[self._path_of(o)] = oid
        return self._state(oid, 200)

    def _state(self, oid, status):
        o = self.objects[oid]
        body = {"object_id": oid, "rev": o["rev"], "state": o["state"], "verified_at": o["verified_at"],
                "backup_verified_at": o["backup_verified_at"],
                "local_delete_ok": bool(o["verified_at"] and o["backup_verified_at"])}
        return A.Response(status, {}, json.dumps(body).encode())

    def _get(self, oid):
        o = self.objects.get(oid)
        if o is None:
            return _problem(404, "not_found", "not_found")
        if o["state"] == "pending_verification":      # the background read-back finishes on the first poll
            if hashlib.sha256(self.bucket[oid]).hexdigest() == o["claimed"]:
                self._finish(oid)
            else:
                self._mismatch(oid)
                o["state"] = "uploading"
        body = json.loads(self._state(oid, 200).body)
        body.update(confirm_failures=o["confirm_failures"], flagged=o["flagged"], bytes=o["bytes"])
        return A.Response(200, {}, json.dumps(body).encode())

    def _download(self, oid, p):
        o = self.objects.get(oid)
        if o is None or o["state"] != "confirmed":
            return _problem(404, "not_found", "not_found")
        if oid in self.gone_downloads:
            return _problem(410, "gone", "object_gone", reason=self.gone_downloads[oid])
        if not isinstance(p, dict) or p.get("purpose") not in ("own", "open", "prep"):
            return _problem(422, "invalid", "malformed")
        body = {"url": STORAGE + oid + "?sig=PLACEHOLDER", "method": "GET", "expires_at": "2026-12-11T20:05:00Z",
                "object_key": o["object_key"], "bytes": o["bytes"],
                "sha256_cipher": hashlib.sha256(self.bucket[oid]).hexdigest(), "rev": o["rev"], "kind": o["kind"]}
        return A.Response(200, {}, json.dumps(body).encode())

    # ------------------------------------------------------------ the bucket (presigned URLs, no token)

    def _bucket(self, method, parts, headers, body, sink):
        self.calls.append((method, "bucket", "authorization" in headers, "pacenote-problems" in headers))
        if self.expire_presign_once:
            self.expire_presign_once -= 1
            return A.Response(403, {}, b"<Error>SignatureDoesNotMatch</Error>")
        if self.bucket_5xx:
            self.bucket_5xx -= 1
            return A.Response(503, {}, b"<Error>SlowDown</Error>")
        oid = parts.path[len("/o/"):]
        part = urllib.parse.parse_qs(parts.query).get("part")
        if method == "PUT" and part:
            o = self.objects.get(oid)
            data = body if isinstance(body, (bytes, bytearray)) else body.read()
            assert int(headers["content-length"]) == len(data), "Content-Length must match the body"
            n = int(part[0])
            if (o is None or not o["multipart"] or o["state"] == "confirmed"
                    or not 1 <= n <= -(-o["bytes"] // o["part_size"])
                    or len(data) != min(o["part_size"], o["bytes"] - (n - 1) * o["part_size"])):
                return A.Response(400, {}, b"<Error>InvalidPart</Error>")
            if self.corrupt_puts:
                self.corrupt_puts -= 1
                data = data[:-1] + bytes([data[-1] ^ 1])
            self.parts.setdefault(oid, {})[n] = bytes(data)
            self.part_puts.append((oid, n))
            return A.Response(200, {}, b"")
        if method == "PUT":
            data = body if isinstance(body, (bytes, bytearray)) else body.read()
            assert int(headers["content-length"]) == len(data), "Content-Length must match the body"
            data = bytes(data)
            if self.corrupt_puts:
                self.corrupt_puts -= 1
                data = data[:-1] + bytes([data[-1] ^ 1])
            self.bucket[oid] = data
            return A.Response(200, {}, b"")
        if method == "GET" and oid in self.bucket:
            sink.write(self.bucket[oid])
            return A.Response(200, {}, b"")
        return A.Response(404, {}, b"<Error>NoSuchKey</Error>")

    # ------------------------------------------------------------ helpers for tests

    def seed_confirmed(self, object_id, object_bytes, key, project_id, kind="notes", rel_path=None, call_id=None):
        """Put a ready object (for example a golden vector) on the server as a confirmed current revision."""
        self.objects[object_id] = {"object_id": object_id, "project_id": project_id, "call_id": call_id, "kind": kind,
                                   "rel_path": rel_path, "bytes": len(object_bytes), "rev": 1,
                                   "object_key": base64.b64encode(key).decode(), "state": "confirmed",
                                   "verified_at": "2026-12-11T19:00:00Z", "backup_verified_at": None,
                                   "confirm_failures": 0, "flagged": False}
        self.bucket[object_id] = bytes(object_bytes)
