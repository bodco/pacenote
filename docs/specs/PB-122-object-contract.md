# PB-122 contract-T1 (SX3): object format, route contract, error shapes

Status: contract for the SX3 build (server as the single source of truth). Written 11.12.2026 for PB-224. Source
specs: `research/pacenote-server-sot-spec-2026-11-25.md` (sections 2.3, 3.1, 5.1 to 5.5, 7, 8.4; the owner's answers of
04.12 and 09.12 are final) and `docs/specs/PB-122-sx3-breakdown.md` (section 1 decisions, collision matrix 3.1).
Graph routes come from `docs/specs/PB-56-g7-server-graph.md` (sections 3, 6, 7) and are not redesigned here.

Who reads this: server-T1 copies every path block of section 5 into the server's `openapi.yaml` (the app-only file,
never `openapi/v1.yaml`); engine-T3 and app-T2 implement section 2 and the client side of section 5; server-T5a, T9 and
later tests read `Fixtures/sx3/vectors.json`. The vectors are produced by `tools/sx3_vectors.py`; if this text and the
vectors ever disagree, the script is wrong or the text is wrong, and a follow-up of this contract task fixes both.

Not verified against the server repo: this task has no access to it. The existing problem body of the server (section
4) is taken from what the app reads today (`PacenoteServer.planProblem`, `PacenoteServer.quota`); server-T1 checks
the blocks against the real error handler and reports differences back as a follow-up here.

## 1. Decisions of this contract (technical, not asked of the owner)

1. **The client mints `object_id` and the object key.** `object_id` is a random UUID made on the Mac before encryption;
   the server accepts it at `init` and answers `409 id_taken` if it is used by anyone. Reason: the header binds the id
   (section 2.4), and encrypting before the server is reachable lets a `pending` file be prepared offline. An `object_id`
   is never reused, not even after a delete (spec 2.3). A new revision of the same file is a new `object_id` with a new
   key and a new `nonce_prefix`.
2. **The object key travels once, over TLS, inside `init`** (`object_key`, standard base64 of the 32 bytes). The server
   wraps it with the owner's content key and stores `wrapped_key`. It comes back only from `download`, in the same
   field, for a viewer the access rules allow. It is never in a URL, a query string or a log.
3. **AAD binds only the header, the chunk index and the final flag.** It never contains the organization, project or
   call id, a path or a bucket key, because the move job (spec 2.2) copies ciphertext to a new prefix without
   decrypting. The bucket key (the tree path) is not authenticated and not secret; access is always decided by the
   server (spec 2.2).
4. **Ciphertext is reproducible from a small journal.** A resumable upload restarts after a crash by encrypting again.
   The client therefore persists, per upload, `object_id`, the object key and `nonce_prefix` (in its upload journal,
   not in a log). With the same plaintext these give the same bytes, so parts already in the bucket stay valid. If the
   source file changed meanwhile, the upload is abandoned and a new revision starts.
5. **Part size is a server answer, not a constant.** `init` returns `part_size`; the client must not hard-code a size.
   The provider's limits belong to ops-T1 (`PB-122-hetzner-facts.md`).
6. **The server completes the multipart upload** from the parts it lists in the bucket when `confirm` arrives; the
   client sends no part tags.
7. **Mode names** on the wire are `m1`, `m2`, `m3` (spec 1A.1: local only, server only, server plus a local copy).
8. **`graph/slice` is a POST**, as in PB-56 section 6 (the call context is the body). The `GET ...slice?project=` of
   SX3 section 5.1 was a working name.
9. **Hashes are lowercase hex** without a prefix (`sha256_cipher`, `hmac_plain`). PB-56's `content_hash` keeps its own
   `sha256:` form; it is a different field and is not changed here.

## 2. Object format, version 1

One object is one file: a 28-byte header, then one or more sealed chunks. Everything is big-endian.

### 2.1 Header (28 bytes, plaintext, authenticated)

| Offset | Size | Field | Value |
|---|---|---|---|
| 0 | 4 | magic | `50 4E 4F 42` (ASCII `PNOB`) |
| 4 | 1 | version | `01`. Any other value is refused (`bad_header`) |
| 5 | 1 | flags | `00`. Non-zero is refused (reserved for a later version) |
| 6 | 1 | chunk_log2 | plaintext chunk size is `2^chunk_log2`. Readers accept 6 to 26 (64 B to 64 MiB). Writers use **20 (1 MiB)**; the small sizes exist so vectors and tests stay tiny |
| 7 | 1 | reserved | `00`. Non-zero is refused |
| 8 | 16 | object_id | the raw bytes of the UUID the client minted |
| 24 | 4 | nonce_prefix | 4 random bytes from a CSPRNG, one per object |

### 2.2 Chunks

The plaintext is cut into pieces of exactly `2^chunk_log2` bytes; the last piece is 1 to `2^chunk_log2` bytes. Each
piece is sealed with AES-256-GCM (96-bit nonce, 128-bit tag, tag appended to the ciphertext), so a sealed chunk is
`piece length + 16` bytes. The stride between chunk starts is `2^chunk_log2 + 16`.

**Canonical form (one way to write every length):**

- An empty plaintext is **one** chunk with an empty piece (16 bytes, tag only). Zero chunks is invalid.
- A plaintext that is an exact multiple of the chunk size ends with a full last chunk. There is never an extra empty
  chunk after a full one, so a final chunk of 16 bytes is valid only as chunk 0 (`bad_length` otherwise).
- Chunk `i` starts at byte `28 + i * stride`. The object has `ceil((bytes - 28) / stride)` chunks.

### 2.3 Nonce

`nonce(i) = nonce_prefix (4 bytes) || i as a 64-bit big-endian integer`, 12 bytes. The index never repeats inside an
object, and a key encrypts exactly one object once, so a (key, nonce) pair is never reused. A writer never seals the
same chunk index twice under one key with different plaintext (the journal of decision 4 makes a restart produce
identical bytes).

### 2.4 AAD (authenticated, not encrypted)

`aad(i, final) = header (28 bytes) || i as a 64-bit big-endian integer || final (1 byte: 01 for the last chunk, else 00)`

37 bytes. What each part defeats:

| Attack | Why it fails |
|---|---|
| Flip a byte in the header, body or tag | the header is in every chunk's AAD; body and tag are checked by GCM |
| Drop a middle chunk | every later chunk's index no longer matches its nonce and AAD |
| Drop the last chunk | the new last chunk was sealed with `final = 00`, and a reader opens the last chunk with `final = 01` (this is the only protection against cutting at a chunk boundary) |
| Drop the first chunk | indexes shift |
| Swap two chunks, even of equal size | index is in the nonce and the AAD |
| Append a chunk (even a copy of a real one) | the old last chunk is then opened with `final = 00` and fails |
| Cut inside the last chunk | the tag fails |
| Serve object A for object B | `object_id` is in the header, and the reader passes the id it asked for (`wrong_object`) |

### 2.5 Keys and randomness

- Object key: 32 bytes from a CSPRNG, fresh for every object (every revision).
- `nonce_prefix`: 4 bytes from a CSPRNG, fresh for every object.
- Dedup key: 32 bytes, one per person, held by the Mac (Keychain) and wrapped on the server (spec 3.1). It never
  encrypts anything; it only keys `hmac_plain`.
- The vectors use synthetic, visibly labelled keys (`TEST-ONLY-...`). A real key is never in a fixture, a log or a
  commit.

### 2.6 Hashes

- `sha256_cipher` = SHA-256 of the **whole object** (header and all sealed chunks), lowercase hex. This is what `confirm`
  carries and what the server compares (spec 3.1).
- `hmac_plain` = HMAC-SHA256 with the person's dedup key over the plaintext bytes **as uploaded** (after the allowlist
  strip of `.speakers.json`, spec 2.4), lowercase hex. It is sent in `init` and used by `lookup`.
- `bytes` = the length of the whole object. It is the only length the server needs to tell a reader which chunk is the
  last one (section 2.7).

### 2.7 Readers

**Whole object, streaming.** A reader opens chunk `i` with `final = (i is the last chunk)`. It hands plaintext to the
caller only after that chunk's tag verifies, and it reports success only after the last chunk verified. A stream that
ends before the reader has verified a chunk opened as final is a failure, not a short file. It must never treat "end of
data" as success without a verified final chunk.

**Range reads (recordings).** The reader needs `bytes` from the API answer (not from the bucket's `Content-Length`,
which an attacker with bucket access could change; the API value is the one confirmed by the server). From `bytes` it
computes the chunk count, the final chunk and the plaintext length (`bytes - 28 - 16 * chunks`). It fetches whole
sealed chunks by HTTP range, opens each with its own index and final flag, and so reads any region without the rest.

**Multipart upload.** S3 parts are plain byte ranges of the finished ciphertext. A part boundary has no relation to a
chunk boundary, and the part size comes from the server (decision 5). Single `PUT` is used when `bytes` is at most
`single_put_max` from `init`.

### 2.8 Reader algorithm and error codes

1. Fewer than `28 + 16` bytes: `bad_length`.
2. Wrong magic, version, flags or reserved byte, or `chunk_log2` outside 6 to 26: `bad_header`.
3. `object_id` in the header differs from the id asked for: `wrong_object`.
4. Compute the chunk count from the length; a last chunk shorter than 16 bytes, or exactly 16 bytes when the count is
   above 1: `bad_length`.
5. Open every chunk as in 2.4; any tag failure: `auth_failed`.

Readers must refuse on any of these. The code names the first failing check and is informational: an implementation
may fold all of them into one "cannot open" result, but it must never return partial plaintext as success.

### 2.9 Golden vectors

`Fixtures/sx3/vectors.json` holds:

- `vectors`: seven objects (empty, one short text, exactly one chunk, one chunk plus one byte, exactly two chunks,
  three chunks with a short last one, and one with the production chunk size). Each has the key, ids, plaintext,
  `header_hex`, the nonce and AAD of chunk 0, the whole `object_hex`, `bytes`, `sha256_cipher` and `hmac_plain`.
- `negatives`: damaged objects with the key and the id to open them with, and the expected error code. They cover a
  flipped header, body and tag byte, a dropped first, middle and last chunk (also at an exact multiple), a swapped
  pair, an appended copy, truncation, the wrong key, the wrong id, an unknown version and a chunk size out of range.
  Another implementation replays the stored bytes and needs no mutation code of its own.

Rules for users of the file: a writer must produce `object_hex` byte for byte from the given key, id, nonce prefix,
plaintext and `chunk_log2`; a reader must open every `vectors` entry and refuse every `negatives` entry. The file is
regenerated only by `python tools/sx3_vectors.py --write`; `tools/tests/test_sx3_vectors.py` fails if it differs.
The reference script is standard-library only and is a test tool, never production crypto.

## 3. Conventions of every route below

- Base `https://api.example.invalid` is a placeholder; the real host is the app's existing server setting.
- Auth, session and organization come from the existing session token. **`org_id` and `owner_id` are never in a
  request**; they come from the session.
- Ids are UUID strings, times are RFC 3339 UTC strings, sizes are integer bytes.
- Every route is behind the platform switch `sx3_enabled` (server-T1): when it is off the answer is `404` with
  `problem_not_enabled` (section 4), so an app treats it as "feature absent".
- No route logs query text, paths, names or keys. Audit rows carry counts and reasons only.
- Every JSON error is a problem body (section 4). The app sends `Pacenote-Problems: 2` as today.
- A client older than the minimum version gets `426` on every route (section 4).
- Retries: `init` with the same body for the same `object_id` and owner is idempotent (returns the same session, `200`).
  `confirm` of an already confirmed object returns the same `confirmed` answer. `DELETE` of a deleted object is `410`.

## 4. Error shapes

Provenance: the `402` body is the shape the app reads today. The `426` text "Update Pacenote" comes from the breakdown
(server-T11, app-T13). **The meaning of `410` is this contract's own choice**: neither SX3 spec nor the breakdown
defines it beyond naming it in the row of this task and in the engine's error mapping, so `410 gone` here means "this
object or upload session existed and is not served any more", with `reason` saying why. A follow-up of this task changes
it if the owner or the server pipeline sees it differently.

One body for every non-2xx answer of the routes below. `type` and `code` are stable and machine-read; `message` is
English text for logs and never shown to the person (the app maps `code` to its own EN and UK text).

```yaml
components:
  schemas:
    Problem:
      type: object
      required: [type, code, message]
      properties:
        type: {type: string, enum: [quota, plan, gone, upgrade, retry_later, conflict, forbidden, not_found, not_enabled, invalid]}
        code: {type: string}
        message: {type: string}
    problem_quota:                      # 402. Keeps the shape old apps read (`quota`, `limit`, `used_mb`).
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          required: [quota, limit, used]
          properties:
            type: {type: string, enum: [quota]}
            code: {type: string, enum: [quota_exceeded]}
            quota: {type: string, enum: [storage_mb, recording_hours]}
            limit: {type: integer, description: JSON integer, so a 0.12 app that reads `limit` as an Int still works}
            used: {type: number}
            used_mb: {type: number, description: only when quota is storage_mb, for apps before 0.18}
            resets_at: {type: string, format: date-time, nullable: true}
    problem_gone:                       # 410. The object exists for this viewer but its bytes are no longer served.
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          required: [reason]
          properties:
            type: {type: string, enum: [gone]}
            code: {type: string, enum: [object_gone]}
            reason: {type: string, enum: [deleted, expired, purged, upload_expired]}
            at: {type: string, format: date-time, nullable: true}
    problem_upgrade:                    # 426. Release guard (spec 8.4).
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          required: [min_version]
          properties:
            type: {type: string, enum: [upgrade]}
            code: {type: string, enum: [client_too_old]}
            message: {type: string, enum: [Update Pacenote]}
            min_version: {type: string}
    problem_retry_later:                # 503 with a Retry-After header (the incident switch `uploads_paused`).
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          required: [retry_after_s]
          properties:
            type: {type: string, enum: [retry_later]}
            code: {type: string, enum: [uploads_paused]}
            retry_after_s: {type: integer}
    problem_not_enabled:                # 404 while `sx3_enabled` is off
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          properties:
            type: {type: string, enum: [not_enabled]}
            code: {type: string, enum: [sx3_not_enabled]}
    problem_conflict:                   # 409
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          properties:
            type: {type: string, enum: [conflict]}
            code: {type: string, enum: [id_taken, checksum_mismatch, replaces_stale, run_deleted, part_differs, rules_too_old, unit_active, supersedes_stale]}
            failures: {type: integer, description: for checksum_mismatch, the count on this path (spec 7)}
            flagged: {type: boolean, description: for checksum_mismatch, true from the third failure}
    problem_forbidden:                  # 403 with type forbidden (a plan answer keeps its existing `type: plan` shape)
      allOf:
        - $ref: '#/components/schemas/Problem'
        - type: object
          properties:
            type: {type: string, enum: [forbidden]}
            code: {type: string, enum: [policy_closed, not_a_member, local_only_forbidden, not_owner]}
```

Which status carries what:

| Status | Body | When |
|---|---|---|
| 402 | `problem_quota` | `init` would pass `storage_mb` or `recording_hours`. Files stay `pending` on the Mac, nothing is wiped (spec 4.3, 7) |
| 403 | `problem_forbidden` or the existing plan problem | policy closed (a lead without `share_transcripts`), not a member, an organization that forbids `m1` |
| 404 | `problem_not_enabled` or `not_found` | `sx3_enabled` off; or an object the viewer cannot see (never `403`, to not reveal that it exists) |
| 409 | `problem_conflict` | `id_taken` on `init`; `checksum_mismatch` on `confirm`; `replaces_stale` when `replaces` is not the current revision; the graph codes are PB-56's, unchanged |
| 410 | `problem_gone` | the object is deleted, past retention, purged after replacement, or its upload session expired. `reason` says which; the app shows the retention or "deleted" text and offers Export where spec 4.5 does |
| 422 | `Problem` with `type: invalid` | a malformed field |
| 426 | `problem_upgrade` | a Pacenote user agent below the minimum version. Other agents (skill, browser) are never blocked |
| 503 | `problem_retry_later` | `uploads_paused`. Only `init` and `parts`; downloads and reads keep working |

## 5. Routes (copy-ready OpenAPI)

Server-T1 copies these blocks as they are. `$ref`s point to the schemas of section 4 and to the schemas at the end of
this section.

```yaml
paths:
  /v1/objects/init:
    post:
      operationId: sx3ObjectInit
      summary: Start (or resume) the upload of one new object revision
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ObjectInitRequest'}
      responses:
        '200': {description: same init seen again, returns the same session, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectInitResponse'}}}}
        '201': {description: session created, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectInitResponse'}}}}
        '402': {description: quota, content: {application/json: {schema: {$ref: '#/components/schemas/problem_quota'}}}}
        '403': {description: not allowed, content: {application/json: {schema: {$ref: '#/components/schemas/problem_forbidden'}}}}
        '404': {description: not enabled or project not visible, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
        '409': {description: id_taken or replaces_stale, content: {application/json: {schema: {$ref: '#/components/schemas/problem_conflict'}}}}
        '410': {description: the project or call was deleted, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
        '426': {description: client too old, content: {application/json: {schema: {$ref: '#/components/schemas/problem_upgrade'}}}}
        '503': {description: uploads paused, content: {application/json: {schema: {$ref: '#/components/schemas/problem_retry_later'}}}}
  /v1/objects/{object_id}/parts:
    parameters:
      - {name: object_id, in: path, required: true, schema: {type: string, format: uuid}}
    get:
      operationId: sx3ObjectPartsList
      summary: Parts the bucket already has (for resume)
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectPartsList'}}}}
        '410': {description: upload session expired, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
    post:
      operationId: sx3ObjectPartsSign
      summary: Presigned PUT URLs for the parts the client names
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ObjectPartsRequest'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectPartsSigned'}}}}
        '410': {description: upload session expired, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
        '503': {description: uploads paused, content: {application/json: {schema: {$ref: '#/components/schemas/problem_retry_later'}}}}
  /v1/objects/{object_id}/confirm:
    parameters:
      - {name: object_id, in: path, required: true, schema: {type: string, format: uuid}}
    post:
      operationId: sx3ObjectConfirm
      summary: Tell the server the bytes are in the bucket, with the hash of the whole object
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ObjectConfirmRequest'}
      responses:
        '200': {description: confirmed (verified_at is set), content: {application/json: {schema: {$ref: '#/components/schemas/ObjectState'}}}}
        '202': {description: size checked, hash being read back in the background; poll GET /v1/objects/{object_id}, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectState'}}}}
        '409': {description: checksum_mismatch (the app uploads again as a new revision), content: {application/json: {schema: {$ref: '#/components/schemas/problem_conflict'}}}}
        '410': {description: upload session expired, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
  /v1/objects/{object_id}/download:
    parameters:
      - {name: object_id, in: path, required: true, schema: {type: string, format: uuid}}
    post:
      operationId: sx3ObjectDownload
      summary: Access check, then a 5-minute presigned GET and the unwrapped object key
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ObjectDownloadRequest'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectDownload'}}}}
        '403': {description: policy closed, content: {application/json: {schema: {$ref: '#/components/schemas/problem_forbidden'}}}}
        '404': {description: not visible to this viewer, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
        '410': {description: deleted, expired or purged, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
  /v1/objects/lookup:
    post:
      operationId: sx3ObjectLookup
      summary: Which of these files does the server already hold unchanged (by hmac_plain)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ObjectLookupRequest'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectLookupResponse'}}}}
        '404': {description: project not visible, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
  /v1/objects/{object_id}:
    parameters:
      - {name: object_id, in: path, required: true, schema: {type: string, format: uuid}}
    get:
      operationId: sx3ObjectGet
      summary: Metadata of one object, with verified_at and backup_verified_at
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectMeta'}}}}
        '404': {description: not visible, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
        '410': {description: deleted or expired, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
    delete:
      operationId: sx3ObjectDelete
      summary: Delete one revision (sets deleted_at, clears the key; bytes go by the sweep within 30 days)
      responses:
        '204': {description: deleted}
        '403': {description: only the owner deletes, content: {application/json: {schema: {$ref: '#/components/schemas/problem_forbidden'}}}}
        '404': {description: not visible, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
        '410': {description: already deleted, content: {application/json: {schema: {$ref: '#/components/schemas/problem_gone'}}}}
  /v1/objects:
    get:
      operationId: sx3ObjectList
      summary: Objects the viewer may see, for a project or a call
      parameters:
        - {name: project_id, in: query, required: true, schema: {type: string, format: uuid}}
        - {name: call_id, in: query, schema: {type: string, format: uuid}}
        - {name: kind, in: query, schema: {type: string}}
        - {name: current_only, in: query, schema: {type: boolean, default: true}}
        - {name: cursor, in: query, schema: {type: string}}
        - {name: limit, in: query, schema: {type: integer, minimum: 1, maximum: 500, default: 200}}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ObjectList'}}}}
  /v1/search:
    post:
      operationId: sx3Search
      summary: Team search over transcripts, notes, project files and graph items (access first, then ranking)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/SearchRequest'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/SearchResponse'}}}}
        '403': {description: policy project_member_search is off and the viewer is not the owner or a lead within share_transcripts, content: {application/json: {schema: {$ref: '#/components/schemas/problem_forbidden'}}}}
        '429': {description: rate limit, content: {application/json: {schema: {$ref: '#/components/schemas/Problem'}}}}
  /v1/retrieve:
    post:
      operationId: sx3Retrieve
      summary: Preparation (mode prep) and the uncovered-question fetch (mode live). Graph part as PB-56 section 6.1
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/RetrieveRequest'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/RetrieveResponse'}}}}
  /v1/graph/slice:
    post:
      operationId: sx3GraphSlice
      summary: The project's graph slice for a call, NDJSON (shape owned by PB-56 section 7)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/GraphSliceRequest'}
      responses:
        '200': {description: ok, content: {application/x-ndjson: {schema: {type: string}}}}
  /v1/graph/changes:
    get:
      operationId: sx3GraphChanges
      summary: Removal changes for an open slice (PB-56 section 7.4)
      parameters:
        - {name: project, in: query, required: true, schema: {type: string, format: uuid}}
        - {name: since, in: query, required: true, schema: {type: integer}}
      responses:
        '200': {description: ok, content: {application/json: {schema: {type: object, additionalProperties: true}}}}
  /v1/graph/ingest:
    post:
      operationId: sx3GraphIngest
      summary: Upload one batch of an extraction run (shape owned by PB-56 section 3.1)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/GraphIngestRequest'}
      responses:
        '200': {description: applied, or the first answer again for a repeated ingest_id, content: {application/json: {schema: {type: object, additionalProperties: true}}}}
        '409': {description: part_differs, rules_too_old, unit_active, supersedes_stale or run_deleted (PB-56 sections 3.2, 3.6), content: {application/json: {schema: {$ref: '#/components/schemas/problem_conflict'}}}}
  /v1/projects/{project_id}/storage:
    parameters:
      - {name: project_id, in: path, required: true, schema: {type: string, format: uuid}}
    get:
      operationId: sx3ProjectStorageGet
      summary: This person's storage mode and exclusion list for a project
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ProjectStorage'}}}}
    put:
      operationId: sx3ProjectStoragePut
      summary: Set this person's mode and exclusion list (the mode is per member for org projects)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/ProjectStoragePut'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/ProjectStorage'}}}}
        '403': {description: local_only_forbidden (the organization forbids m1 and the grace period is over), content: {application/json: {schema: {$ref: '#/components/schemas/problem_forbidden'}}}}
  /v1/me/storage:
    get:
      operationId: sx3MeStorageGet
      summary: The account default mode
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/MeStorage'}}}}
    put:
      operationId: sx3MeStoragePut
      summary: Set the account default mode (new projects start here)
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/MeStorage'}
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/MeStorage'}}}}
  /v1/me/call-views:
    get:
      operationId: sx3MeCallViews
      summary: Who viewed my calls, with the purpose (existing route, gains `reason`)
      responses:
        '200': {description: ok, content: {application/json: {schema: {$ref: '#/components/schemas/CallViews'}}}}
```

```yaml
components:
  schemas:
    ObjectKind:
      type: string
      enum: [transcript, transcript_app, notes, notes_app, brief, brief_app, sheet_md, work_archive, web_pages,
             google_copy, register, lessons, recording, recording_meta, project_file, text_extract]
    StorageMode: {type: string, enum: [m1, m2, m3]}
    ObjectInitRequest:
      type: object
      required: [object_id, project_id, kind, bytes, chunk_log2, hmac_plain, origin, object_key]
      properties:
        object_id: {type: string, format: uuid, description: minted by the client, decision 1}
        project_id: {type: string, format: uuid}
        call_id: {type: string, format: uuid, nullable: true, description: empty for project folder files}
        kind: {$ref: '#/components/schemas/ObjectKind'}
        rel_path: {type: string, nullable: true, description: path inside the project folder; encrypted at rest by the server}
        bytes: {type: integer, description: length of the whole object, section 2.6}
        chunk_log2: {type: integer, minimum: 6, maximum: 26}
        hmac_plain: {type: string, pattern: '^[0-9a-f]{64}$'}
        stripped: {type: boolean, default: false}
        origin: {type: string, enum: [pacenote, own]}
        object_key: {type: string, description: standard base64 of the 32-byte object key, over TLS only}
        replaces: {type: string, format: uuid, nullable: true, description: the current revision this one replaces}
    ObjectInitResponse:
      type: object
      required: [object_id, rev, mode, expires_at]
      properties:
        object_id: {type: string, format: uuid}
        rev: {type: integer}
        mode: {type: string, enum: [single, multipart]}
        single_put_max: {type: integer, description: bytes; at or below it the client uses one PUT}
        put:
          type: object
          description: present when mode is single
          properties:
            url: {type: string, example: 'https://storage.example.invalid/o/PLACEHOLDER'}
            method: {type: string, enum: [PUT]}
            headers: {type: object, additionalProperties: {type: string}}
        part_size: {type: integer, description: bytes; present when mode is multipart, never a client constant}
        part_count: {type: integer}
        expires_at: {type: string, format: date-time, description: the upload session expires; later calls answer 410 upload_expired}
    ObjectPartsRequest:
      type: object
      required: [part_numbers]
      properties:
        part_numbers: {type: array, items: {type: integer, minimum: 1}, maxItems: 100}
    ObjectPartsSigned:
      type: object
      required: [parts]
      properties:
        parts:
          type: array
          items:
            type: object
            required: [part_number, url, method, expires_at]
            properties:
              part_number: {type: integer}
              url: {type: string, example: 'https://storage.example.invalid/o/PLACEHOLDER?part=1'}
              method: {type: string, enum: [PUT]}
              headers: {type: object, additionalProperties: {type: string}}
              expires_at: {type: string, format: date-time}
    ObjectPartsList:
      type: object
      required: [part_size, uploaded]
      properties:
        part_size: {type: integer}
        uploaded:
          type: array
          items:
            type: object
            required: [part_number, bytes]
            properties:
              part_number: {type: integer}
              bytes: {type: integer}
    ObjectConfirmRequest:
      type: object
      required: [sha256_cipher, bytes]
      properties:
        sha256_cipher: {type: string, pattern: '^[0-9a-f]{64}$'}
        bytes: {type: integer}
    ObjectState:
      type: object
      required: [object_id, rev, state, verified_at, backup_verified_at, local_delete_ok]
      properties:
        object_id: {type: string, format: uuid}
        rev: {type: integer}
        state: {type: string, enum: [uploading, pending_verification, confirmed, deleted]}
        verified_at: {type: string, format: date-time, nullable: true}
        backup_verified_at: {type: string, format: date-time, nullable: true}
        local_delete_ok:
          type: boolean
          description: true only when verified_at and backup_verified_at are both set (answer 6 of 09.12). The Mac never computes this itself
    ObjectMeta:
      allOf:
        - $ref: '#/components/schemas/ObjectState'
        - type: object
          properties:
            project_id: {type: string, format: uuid}
            call_id: {type: string, format: uuid, nullable: true}
            owner_id: {type: string, format: uuid}
            kind: {$ref: '#/components/schemas/ObjectKind'}
            rel_path: {type: string, nullable: true}
            bytes: {type: integer}
            sha256_cipher: {type: string}
            hmac_plain: {type: string}
            stripped: {type: boolean}
            origin: {type: string, enum: [pacenote, own]}
            current: {type: boolean}
            visibility_class: {type: string, enum: [owner_only, call, project_member]}
            created_at: {type: string, format: date-time}
            expires_at: {type: string, format: date-time, nullable: true}
            confirm_failures: {type: integer}
            flagged: {type: boolean}
    ObjectList:
      type: object
      required: [items]
      properties:
        items: {type: array, items: {$ref: '#/components/schemas/ObjectMeta'}}
        next_cursor: {type: string, nullable: true}
    ObjectDownloadRequest:
      type: object
      required: [purpose]
      properties:
        purpose:
          type: string
          enum: [own, open, prep]
          description: own = the owner's own use (no audit row); open = a colleague or lead opens the file; prep = a preparation download of a colleague's item. The server also decides the purpose from the viewer; a client that names a less strict one than the truth is ignored
    ObjectDownload:
      type: object
      required: [url, method, expires_at, object_key, bytes, sha256_cipher, rev, kind]
      properties:
        url: {type: string, example: 'https://storage.example.invalid/o/PLACEHOLDER?sig=PLACEHOLDER'}
        method: {type: string, enum: [GET]}
        expires_at: {type: string, format: date-time, description: 5 minutes after issue}
        object_key: {type: string, description: standard base64 of the unwrapped 32-byte key, for this viewer, over TLS}
        bytes: {type: integer, description: the value a range reader trusts for the final chunk, section 2.7}
        sha256_cipher: {type: string}
        rev: {type: integer}
        kind: {$ref: '#/components/schemas/ObjectKind'}
        owner_id: {type: string, format: uuid}
    ObjectLookupRequest:
      type: object
      required: [project_id, items]
      properties:
        project_id: {type: string, format: uuid}
        items:
          type: array
          maxItems: 500
          items:
            type: object
            required: [ref, kind, hmac_plain]
            properties:
              ref: {type: string, description: the client's own label, echoed back}
              call_id: {type: string, format: uuid, nullable: true}
              kind: {$ref: '#/components/schemas/ObjectKind'}
              rel_path: {type: string, nullable: true}
              hmac_plain: {type: string}
    ObjectLookupResponse:
      type: object
      required: [items]
      properties:
        items:
          type: array
          items:
            type: object
            required: [ref, state]
            properties:
              ref: {type: string}
              state: {type: string, enum: [same, changed, new], description: same = the current revision of that path has this hmac_plain}
              object_id: {type: string, format: uuid, nullable: true}
              rev: {type: integer, nullable: true}
              verified_at: {type: string, format: date-time, nullable: true}
              backup_verified_at: {type: string, format: date-time, nullable: true}
    SearchRequest:
      type: object
      required: [project_id, query]
      properties:
        project_id: {type: string, format: uuid}
        query: {type: string, maxLength: 500}
        limit: {type: integer, minimum: 1, maximum: 50, default: 20}
        cursor: {type: string, nullable: true}
    SearchResponse:
      type: object
      required: [hits, m1_note]
      properties:
        hits:
          type: array
          items:
            type: object
            required: [object_id, kind, owner, snippet, rank]
            properties:
              object_id: {type: string, format: uuid}
              call_id: {type: string, format: uuid, nullable: true}
              kind: {$ref: '#/components/schemas/ObjectKind'}
              owner: {type: object, properties: {user_id: {type: string, format: uuid}, name: {type: string}}}
              snippet: {type: string, description: server-made, plain text, a few lines}
              rank: {type: number}
              said_at: {type: string, format: date-time, nullable: true}
        next_cursor: {type: string, nullable: true}
        m1_note: {type: boolean, description: true when a member keeps this project in m1; the app shows the footer without naming the member}
    RetrieveRequest:
      type: object
      required: [project_id, mode]
      description: the graph fields are PB-56 section 6.1 verbatim (as_of, scope, context, query, budget, include_suggestions, exclude)
      properties:
        project_id: {type: string, format: uuid}
        mode: {type: string, enum: [prepare, live]}
        as_of: {type: string, format: date-time}
        scope: {type: object, additionalProperties: true}
        context: {type: object, additionalProperties: true, description: 'series, attendees, companies, title, terms, and for the object part also the time window'}
        query: {type: string, nullable: true}
        budget: {type: object, additionalProperties: true}
        include_suggestions: {type: boolean}
        exclude: {type: array, items: {type: string, format: uuid}}
        call_id: {type: string, format: uuid, nullable: true, description: lets the server write one prep audit row per preparation per call}
    RetrieveResponse:
      type: object
      required: [items, objects, truncated]
      description: items, truncated, seq and ms are PB-56 section 6.1; objects is the object selection of SX3 5.2 (empty in mode live)
      properties:
        items: {type: array, items: {type: object, additionalProperties: true}}
        objects:
          type: array
          items:
            type: object
            required: [object_id, reason, owner, bytes]
            properties:
              object_id: {type: string, format: uuid}
              rev: {type: integer}
              kind: {$ref: '#/components/schemas/ObjectKind'}
              reason: {type: string, enum: [series, entity, term, recency]}
              owner: {type: string}
              bytes: {type: integer}
        truncated: {type: boolean}
        prep_max_mb_applied: {type: boolean, description: the selection was cut by the prep_max_mb cap}
        seq: {type: integer}
        ms: {type: integer}
    GraphSliceRequest:
      type: object
      required: [project_id]
      description: PB-56 section 7, verbatim
      properties:
        project_id: {type: string, format: uuid}
        as_of: {type: string, format: date-time}
        scope: {type: object, additionalProperties: true}
        context: {type: object, additionalProperties: true}
        max_items: {type: integer}
        since_seq: {type: integer, nullable: true}
        sel_hash: {type: string, nullable: true}
        export: {type: string, enum: [own], description: opt-in own-material export mode of PB-56 section 7.2; omitted means an ordinary slice}
    GraphIngestRequest:
      type: object
      required: [ingest_id, run_id, part, parts, project_id, extractor_id, rules_version, object]
      description: PB-56 section 3.1, verbatim. Further fields (snippets, entities, claims, edges, label_universe, base_seq, supersedes, call_id) are as PB-56 lists them
      additionalProperties: true
      properties:
        ingest_id: {type: string, format: uuid}
        run_id: {type: string, format: uuid}
        part: {type: integer}
        parts: {type: integer}
        project_id: {type: string, format: uuid}
        extractor_id: {type: string}
        rules_version: {type: string}
        object: {type: object, additionalProperties: true}
    ProjectStorage:
      type: object
      required: [mode, exclusions, allowed_modes, other_mac_pending]
      properties:
        mode: {$ref: '#/components/schemas/StorageMode'}
        exclusions: {type: array, items: {type: string}, description: gitignore-like patterns (spec 1A.5); paths are content, kept encrypted by the server}
        allowed_modes: {type: array, items: {$ref: '#/components/schemas/StorageMode'}}
        local_only_grace_ends_at: {type: string, format: date-time, nullable: true}
        other_mac_pending: {type: boolean, description: another Mac of this person still has pending files for the project (spec 1A.3)}
    ProjectStoragePut:
      type: object
      required: [mode]
      properties:
        mode: {$ref: '#/components/schemas/StorageMode'}
        exclusions: {type: array, items: {type: string}}
    MeStorage:
      type: object
      required: [default_mode]
      properties:
        default_mode: {$ref: '#/components/schemas/StorageMode'}
    CallViews:
      type: object
      description: the existing answer (the app reads `items[]` with call_id, title, viewer_name, viewer_email, at in TeamCalls.views) plus `reason` on each item. Server-T1 keeps every field of the live block and only adds `reason`
      required: [items]
      properties:
        items:
          type: array
          items:
            type: object
            properties:
              call_id: {type: string}
              title: {type: string}
              viewer_name: {type: string}
              viewer_email: {type: string}
              at: {type: string, format: date-time}
              reason: {type: string, enum: [manager_view, open, prep], description: new; an app that does not read it ignores it}
```

## 6. How an upload and a download go (for the implementers)

Upload of one file (client side, engine-T5 and app-T2):

1. `lookup` with `hmac_plain`; `same` means skip (a changed or new file goes on).
2. Mint `object_id`, key and `nonce_prefix`; write them to the upload journal; seal the file (section 2).
3. `init` (with `replaces` for a changed file). `402` or `503` leave the file `pending` and nothing is lost.
4. Single `PUT`, or `GET parts` for what the bucket has, `POST parts` for the missing numbers, `PUT` each. A restart
   repeats from step 4 with the same ciphertext.
5. `confirm` with `sha256_cipher` and `bytes`. `200` confirmed; `202` poll `GET /v1/objects/{object_id}`; `409` a
   mismatch, start again as a new revision (the third failure on one path sets `flagged`).
6. The local original may be removed only when `local_delete_ok` is true (confirmed and in the backup too).

Download: `download` (names the purpose), `GET` the URL, open with the key and the id asked for, never write plaintext
to disk before the final chunk verified when the destination is a durable file.

## 7. Not covered here (so nobody assumes)

- **PB-56 routes `GET /v1/graph/entity/{id}`, `POST /v1/graph/override` and `POST /v1/graph/state`** are not in this
  contract. Only server-T1 edits `openapi.yaml`, so each needs a contract follow-up before its graph task starts.
- **Dedup key provisioning.** No route here says how the person's dedup key reaches the server (to wrap it) or a second
  Mac. Until a follow-up adds one, `lookup` cannot answer `same` across Macs.
- **`object_id` is minted by the client** (decision 1), a departure from the wording of spec 3.1 ("asks the API for
  presigned URLs for a new `object_id`"). It is a technical choice made here, for the reasons given there.
- **Spec 1A.6 key texts, the migration and switch flows, and the graph's internals** are other pipelines; graph routes
  here only point to PB-56, which owns their shapes.
- **Deleting a whole call or account** goes through the existing call and account routes (server-T8a), not through
  `DELETE /v1/objects/{object_id}`, which deletes one revision.
- **The export route** (spec 4.5) is built client-side from `list` and `download`; no new route.
- **Staff console routes, health services, the 80% quota mail and the retention notice** are server-internal; the
  `402` body here is the only quota shape the app reads.
- **Move job, sweeps, full-text indexing** have no client route.
- **The field `visibility_class` is informational**; the server decides access (spec 3.2) and ignores any client value.
- **Exact limits** (`part_size`, `single_put_max`, `prep_max_mb`, `slice_max_items`, search rate limits) are server
  parameters returned or enforced by the server; this contract fixes their names, not their values.
- **Not verified against the server repo**: the problem body of section 4 and the pagination style (`cursor`); the
  existing `/v1/me/call-views` block is described only by the added `reason` field, and server-T1 reconciles it with the
  live block in `openapi.yaml`.
- **Retention of non-current revisions** (30 days) means `GET` of a replaced revision works until the sweep; after it
  `410 purged`.
- **Hetzner limits** (multipart sizes, checksum headers, lifecycle) are ops-T1's table; nothing here depends on them.
