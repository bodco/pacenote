# PB-122 (SX3): implementation breakdown

Status: tech lead step, no product code, no server change, no deploy. Written 09.12.2026 for the approved spec
`research/pacenote-server-sot-spec-2026-11-25.md` (revision 2) with the owner answers of 09.12 (spec 14.1.2, final).
Prerequisite specs: `docs/specs/PB-26-phase0-backups.md`, `docs/specs/PB-56-g7-server-graph.md`.
Revised 10.12.2026 after review round 1: new pipelines server-T13, server-T14, app-T14, app-T15, app-T16; one owner
or a chain per shared file (3.1); PB-26 depends on ops-T2 only; PB-26 decision 2 left to the owner.

Names: "spec N.N" is a section of the SX3 spec; "decision N" is a numbered owner decision (spec 14.1); "answer N" is an
owner answer of 09.12 (spec 14.1.2). `server:` is the server repo (`~/code/Bodco/Pacenote/server`, read-only here);
`app/S` is `app/Sources`.

## 0. What was read, and how far to trust the citations

- **App base:** branch `team/PB-122-sx3-breakdown`, HEAD `89bce4c5`, clean. **Server base:** local branch `main` at
  `c35ce22` (reported from `.git/refs/heads/main:1`); `.git/packed-refs:3` lists `origin/main` at `2d81d08`, a different
  commit, so the local server tree may not be what is deployed. Alembic head `0028`
  (`server:migrations/versions/0028_call_analysis_read_gate.py:32`), next free number `0029`. The spec said 0025; the code
  is three migrations ahead. Every build task re-reads its base before editing.
- **Citation marks.** A citation without a mark was re-read by me in this step. A citation marked `†` was reported by an
  exploration step and **not re-read**; the build task re-greps it first. The spec's own line numbers are stale (for
  example PRIVACY "account and server" is now `PRIVACY.md:16`†, the spec says `:14`), so none is reused here.
- **Not run:** no test, no build, no Swift (Windows host, `swift` not installed), no web page (section 5). Nothing in this
  document is measured; every size is an estimate.

### 0.1 What today's code looks like (facts the split rests on)

| Area | Fact | Cite |
|---|---|---|
| Object storage | none: no S3 client, no bucket setting, no `PN_S3_*` name anywhere | grep of `src`, `migrations`, `tests`, `scripts`, `pyproject.toml`† |
| Files on the server | only the company playbook sits in Postgres (`playbook_blobs`, 20 MB per file) | `server:src/pacenote_server/playbook.py:30-33`† |
| `call_assets` | Drive links only, no bytes; the write has no quota check | `calls.py:754-755`; `0001_init.py:162-172`† |
| Quota check | `storage_check`, summed by `app.org_storage_bytes` over sealed columns only | `calls.py:327`; `0005_platform.py:95-111`† |
| Plans | data, not code: `plans`, frozen `plan_versions`, per-org `plan_overrides`; the quota catalog is `catalog.yaml`; **a quota a plan does not name is closed at 0** | `0010_plans_as_data.py:74-119`†; `0001_init.py:53`; `plans.py:276-291`. An organization is resolved through its own stored `plan_id` and `plan_version` (`plans.py:342-345`), so it stays on the version it was pinned to |
| Recording-hours quota | does not exist (nearest is `tip_minutes`) | grep `recording_hours`† |
| Encryption | AES-256-GCM sealed fields, DEK wrapped by `PN_MASTER_KEY`, crypto-delete nulls the DEK | `crypto.py:49,70`; `config.py:14`; `0012_inactive_accounts.py:51`; `main.py:425` |
| Dedup key (`hmac_plain`) | does not exist | grep `dedup`† |
| Org policies | jsonb `organizations.policy`, read by `app.org_flag(org, key, default)`; strict `PolicyPatch`; only two keys need the paid module; defaults are duplicated | `0001_init.py:54,281`; `orgs.py:107,119,639`; `main.py:471`† |
| Policy keys SX3 needs | `share_transcripts`, `share_recordings`, `project_member_search`, `allow_local_only`: none exist; `storage_mode` and `default_storage_mode` do not exist either | grep over `src`, `migrations`, `tests`† |
| Views log | no `call_views` table: a lead's view is an audit row `call_viewed_by_manager`; "Who viewed my calls" reads those rows | `calls.py:618,633`; `analysis_part.py:188`; `0016_team_calls.py:7-8`† |
| Search | `GET /v1/team/search` decrypts up to 2000 calls and matches words in Python, no index; no `tsvector` anywhere | `team.py:33,267`; grep `tsvector`† |
| Projects | personal `projects` (name `bytea`, per owner) and org `org_projects` with `org_project_members` | `0001_init.py:112`; `0006_org_management.py:583,592` |
| Health check services | `CHECK (service IN ('postmark','notion','hubspot','api','backup'))` | `0020_health_check.py:26` |
| Deletion | call delete removes Postgres rows and tombstones the call; account delete nulls the DEK; org delete is a cascade; no purge job for encrypted rows; no object cleanup (no objects) | `calls.py:662-663`; `main.py:425`; `0022_delete_organization.py:26-41`† |
| Jobs | no job framework: a SQL function or a CLI command plus a shell script on a systemd timer | `cli.py:127-152`†; `scripts/systemd/*.timer`† |
| Minimum client version | exists on neither side. The app sends `User-Agent: Pacenote/<ver> (macOS)`; any other server answer shows as `HTTP <code>` | `PacenoteAccount.swift:951-953`†; grep `min_client`, `426`† |
| Backups today | `pg_dump` + age nightly; off-site hook is `rsync -a --delete` and unset; 30-day prune by `-mtime +30`; `pre-*.dump` is **plain** and kept by count (10), not by age | `server:scripts/backup.sh:22-30` (`:28` re-read); `scripts/server-deploy.sh:64-72` (`:71` re-read) |
| Backup health | markers aged 26 h / 50 h | `health.py:40` |
| Console | pages register through `web.register`; nav links `base.html:34-47`; org policy form lists keys by hand; per-org overrides exist | `console/web.py:590-598`†; `templates/base.html:34-47`; `orgzone.py:698`; `templates/org/policy.html:6`; `platzone.py:366` |
| Router wiring | one block of `register` calls | `main.py:453-467` |
| Tests/CI | `test_rls.py` forces RLS on every table; `pytest` gates `openapi/v1.yaml` against a snapshot; CI = ruff, pytest, pip-audit, gitleaks, Trivy | `tests/test_rls.py:81-86`†; `tests/test_api_v1_compat.py:73-80`†; `.github/workflows/ci.yml`† |
| App sync | per-project `serverSync` (default false); the sync state file carries `skip` ("Don't sync this call"); header says the Mac is the source of truth and the transcript never goes | `Projects.swift:31`; `CallSyncCore.swift:4-10`; `CallSyncService.swift:404`† |
| App network | JSON in memory only: no multipart, no presigned, no streaming upload | `PacenoteAccount.swift:941-972`† |
| App crypto | CryptoKit for hashing only; **no AES-GCM, no streaming file hash, no per-user data key** | `SecretStore.swift:7-17`†; grep `AES.GCM`† |
| Folder watching | FSEvents only for the search index; no cloud-synced folder detection | `IndexService.swift:31,226-244`†; grep `CloudStorage`, `Mobile Documents`† |
| Local graph store | `evidence/store.py` (SQLite, schema v1), used by about seven call sites; `visible_entities` is not found (nearest `visible_aliases`) | `evidence/store.py:25,262`†; `evidence/search.py:564`† |
| Names with no code behind them | `lessons.md` (only `learning.py:79` `tip_lessons()` and a temp file in `AfterCall.swift:70`), Settings > Storage pane, min-version message | greps†. The plan below uses only what exists; the spec names stay working names |
| Gate | `gate.py` maps a `server/` path to **no steps** (role security only) with the comment "the server has its own checks (later)"; the separate server repo has no rule at all; Swift runs only on the Mac over SSH | `private/team/gate.py:38,61` (re-read); the rest of the table `:44-61`† |

## 1. Decisions of this breakdown (tech lead)

These are technical; they are not asked of the owner.

1. **Where the client engine lives.** CLAUDE.md says new logic goes to the Python core or the server, and the Windows
   client reuses that core. So classify, archive, encrypt, hash, exclusions, inventory, manifest, upload, download,
   migration and switch logic go into a new Python package `spikes/m0/livetips_m0/sx3/` (next to `evidence/`), run as a
   JSON-lines worker that Swift drives the way it drives the evidence worker (`EvidenceService.swift:55`†). Swift owns
   what only the Mac can do: UI, Keychain (it passes the session token to the worker over stdin, never argv or env),
   FSEvents, the File Provider attribute, the recorder's project directory, the mode state. Bonus: every engine test
   runs on this Windows machine in WSL; only the thin Swift part needs the Mac.
   *Consequence:* AES-GCM in the core needs a new dependency (`cryptography`, which the server already uses for the same
   primitive: `server:pyproject.toml:13`, `crypto.py:15`). The first pipeline that adds it (PB-122-engine-T3) goes to **Security** and to a license and size check
   of the packaged recorder. **Fallback if that is refused:** crypto and hashing stay in Swift (CryptoKit), everything
   else stays Python; the shared test vectors (contract-T1) make the two interchangeable.
2. **One contract first.** PB-122-contract-T1 fixes the object format (chunking, nonce scheme, AAD, header), the API
   contract of every new route and the golden vectors. Server, engine and app build against it; nobody waits for the
   other repo's code. App-only routes go to `server:openapi.yaml`, not `openapi/v1.yaml`, so the public snapshot gate
   is untouched (`server:openapi.yaml:1290`† shows the precedent).
3. **Wiring scaffold owns the shared files; no shared file is edited by two open pipelines.** Among the SX3 pipelines,
   server-T1 alone edits `cli.py`, `config.py`, `compose.yaml`, `pyproject.toml` and the lockfile, owns `main.py`
   (only server-T2 follows it there, after T1 has merged, at the `/v1/me` lines; see 3.1), and it
   edits `.env.example` only after PB-26-T1 has merged its backup names there (PB-26 comes first, see 3.1). It creates
   the hook module `sx3.py` with the **complete** list of SX3 route modules (`storage_modes`, `objects_api`,
   `search_api`, `clientguard`, `graph_ingest`, `graph_search`, `graph_slice`, `graph_admin`), each registered only once
   its file exists, and copies **every** SX3 path block of the contract (contract-T1) into `server:openapi.yaml`. Later
   pipelines create their module and never edit `sx3.py` or `openapi.yaml`; a route that must differ from the contract
   goes back to contract-T1 as a follow-up, and server-T1's owner re-copies it. Guards in server-T1's tests: a module that
   exists but fails to import raises (it is never skipped silently), and a release check `sx3.missing()` lists modules
   not yet present, which must be empty before the switch release (section 7.1). This is how parallel server pipelines
   avoid the router block `main.py:453-467`.
4. **Quotas stay in plans-as-data, no `plan_quotas` or `org_quotas` tables.** The spec's names (9.4) map to what exists:
   plan defaults = new published `plan_versions`; per-org override = `plan_overrides` (`platzone.py:366`). Hazard found:
   a quota that a plan version does not name is closed at 0 (`plans.py:279`) and an organization is pinned to its
   `plan_version`, so shipping a new quota key without new versions would answer `402` to everyone. Server T6 therefore
   publishes the versions and re-pins organizations in the same migration, and its first test is "an org on an old
   version can upload".
   `storage_mb` keeps its name and legacy 402 shape (old apps read it) and gains the bytes of current non-recording
   objects; `recording_hours` is new; `recording_retention_days` is a retention value, not a counter.
5. **Policies stay in `organizations.policy`** with SQL helper functions that carry the plan-based defaults (Team and
   Enterprise: `share_transcripts`, `share_recordings` on; `project_member_search` on for org projects;
   `allow_local_only` on). One place for defaults, replacing the duplicate in `orgs.py` and `main.py`.
6. **Views.** `open` and `prep` views are new `reason` values on the existing audit action `call_viewed_by_manager`; no
   new table. "Who viewed my calls" (`app.my_call_views`) is extended to read them.
7. **Where the mode lives.** `projects.storage_mode` for personal projects; `org_project_members.storage_mode` per
   member for org projects (answer 11, each member chooses for their own material); `users.default_storage_mode` for
   the account default; the exclusion list as an encrypted column next to the mode.
8. **Binary project files** (PB-56 decision 6): option (a). The Mac uploads extracted text as a derived object kind
   `text_extract` (same visibility as its file, counted as text). The server gets no document readers.
9. **PB-56 technical decisions 3, 5, 7, 9, 10:** take the recommendations (live lookup on names and full text only;
   suggested-then-confirmed client list; keep `graph_batch`; safety caps; `ts_rank_cd` first).
10. **The uncovered-question live fetch (spec 5.3) and G4 are not part of SX3 build.** Spec 5.6 says G4 is a new spec.
    SX3 builds the server `retrieve` with `mode=live` as an endpoint (server T11) and the slice; the app-side live
    fallback waits for the G4 spec.
11. **PB-26 decisions settled here, not asked** (PB-26 section 15): 3 RPO: a dump every 6 hours (B); 6 second age
    recipient: yes, offline identity B; 7 restore test: on the owner's Mac with Docker or a scratch database, the
    6-monthly drill on a temporary server; 8 drill: every 6 months and before the switch; 9 retention: 30 days
    everywhere, no longer archive; 10 pre-migration dump: encrypted with age and capped at 29 days; 12 paid Hetzner
    snapshots: stay off until the drill misses 4 hours; 13 order: stage A now, stage B inside the SX3 build. Decision 1
    (Storage Box for dumps, bucket for objects) is settled as the spec recommends. **Decision 2 (what protects the copy)
    is not settled here:** PB-26 section 15 gives it to the owner, so it is question 3 of section 6 (same Hetzner project
    or a separate one), with a recommendation that depends on the facts of section 5 rows 5 and 9. Until he answers,
    the code builds for both (the copy credential has no delete method either way). Decisions 2, 4, 5 and 11 are the
    owner's and appear in section 6.
12. **Answer 6 supersedes a PB-26 rollback line.** PB-26 section 13 says that switching the bucket copy job off leaves
    the local-delete rule unaffected because it depends only on `verified_at`. After answer 6 a local original is
    removed only when `backup_verified_at` is also set, so switching the copy job off **stops local deletes** (nothing is
    lost, the Mac keeps its files). The build tasks and PB-26-T9 follow the answer; PB-26 section 13 needs that line
    corrected when its build starts.
13. **PB-56 coverage.** The graph split follows PB-56 section 13 (steps S1 to S5) with sections 9, 12 and the decision
    list read; PB-56 sections 2 to 8 and 11 were not read in full here, so each graph task re-reads its own PB-56
    sections before it plans.
14. **Server pipelines need their own gate.** `gate.py` runs nothing for `server/`. PB-122-ops-T2 (team tooling) adds a
    gate step for the server repo (ruff + pytest with local Postgres, as its CI) and a server worktree helper. Without it
    no server pipeline can be verified by the team.

## 2. Pipelines

Reading the tables. **Size:** S under 150 changed lines, M 150 to 350, L 350 to 600 (tests included, estimates). Nothing
is above about 600; a pipeline that grows past it is split by its own task. **Failing first:** the test that is written
before the code and fails on the base. **Proof:** what the reviewer or the owner can see. Verification host: `py` = WSL
(`wsltest.py`) on this machine, `swift` = Mac over SSH (RC 75 means "Swift not verified"), `srv` = server pytest through
the ops-T2 gate. Migration numbers are reserved in section 2.9.

### 2.1 Cross-cutting and tooling

| Key | Repo | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|---|
| PB-122-contract-T1 | app | Object format (chunk size, nonce and AAD scheme, header, truncation and reorder protection), the API contract of every new route (init, parts, confirm, download, lookup, delete, search, retrieve, slice, ingest, project storage), error shapes (402, 410, 426), golden vectors made by a reference script | 3.1, 5.1, 2.3 | new `docs/specs/PB-122-object-contract.md`, `Fixtures/sx3/vectors.json`, `tools/sx3_vectors.py` | `tools/tests/test_sx3_vectors.py`: vectors regenerate byte-identical; a flipped byte, a dropped chunk and a swapped chunk each fail to decrypt | vectors file + doc; both repos' later tests read it | M | none |
| PB-122-ops-T1 | none (doc) | Verify the Hetzner facts of section 5 with web access and fill that table | 9.1, 2.2, PB-26 14 | new `docs/specs/PB-122-hetzner-facts.md` only | a grep check in the task fails on the empty template and on any row that has neither an `https://` URL plus a `dd.mm.yyyy` date nor the words "not verified" | the doc and the passing check; nothing read from memory | S | none |
| PB-122-ops-T2 | team tooling | Server-repo gate step and worktree helper (`ruff`, `pytest`, openapi snapshot check) | 8.5 | `private/team/gate.py`, `private/team/products/*.json` (tooling, Release = Team tooling) | a diff under the server repo returns the new steps | gate run on a trivial server diff is green | S | none |

### 2.2 PB-26 backups (server repo; stage A first, see section 3)

| Key | Repo | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|---|
| PB-26-T1 | server | `backup.sh` stage A: every 6 h, 29-day prune by minutes for nightly and `pre-*.dump*`, `pre-*.dump` encrypted with age in `server-deploy.sh`, second recipient `PN_BACKUP_AGE_RECIPIENT_2`, snapshot-consistent manifest, size-anomaly check, free-space guard. Also owns `server-deploy.sh` for the whole SX3 build: it replaces the per-timer blocks (`server-deploy.sh:19-62`, five blocks that each install and enable one named unit) with one loop that installs and enables every `scripts/systemd/pacenote-*.timer` and its `.service`, so later pipelines add unit files only | PB-26 6, 4 | `scripts/backup.sh`, `scripts/server-deploy.sh`, `scripts/systemd/pacenote-backup.timer`, `.env.example` (the backup names `PN_BACKUP_TARGET`, `PN_BACKUP_SSH_KEY_FILE`, `PN_BACKUP_KNOWN_HOSTS`, `PN_BACKUP_AGE_RECIPIENT_2`, names only), new `tests/test_backup_scripts.py`, new `tests/test_deploy_timers.py` | a 40-day-old `pre-x.dump` is still there after the run (fails today); manifest counts equal the dump's snapshot; a run with a 100-byte dump fails; a new `pacenote-x.timer` dropped into a temp `scripts/systemd/` is installed and enabled by the deploy loop with stub `sudo` and `systemctl` (fails today: only named units are installed) | pytest with stub `docker`, `pg_dump`, `age`, `sudo`, `systemctl` on PATH; manifest example in the test; the five existing timers are still enabled | M | PB-122-ops-T2 (verification only: the code can be written in parallel, it is verified and merged after ops-T2) |
| PB-26-T2 | server | Off-site step without a mirror delete: upload new, prune live files older than 13 days, `offsite-ok` marker, pull `restore-test-ok`, print box free space; target can be a local folder (tests) or the box | PB-26 3, 6 | new `scripts/offsite.sh`, one call line in `scripts/backup.sh`, new `tests/test_offsite.py` | deleting a local dump must not delete the remote one (the `--delete` mirror does today) | pytest against a local-folder target | M | PB-26-T1 |
| PB-26-T3 | server | Health services `offsite` and `restore` plus the pre-dump age alarm; thresholds next to `BACKUP_OK_HOURS` | PB-26 9 | migration `0029` (CHECK at `0020:26`; it adds **every** service name the build needs at once: `offsite`, `restore`, `bucketcopy` for PB-26-T9 and `objects` for server-T13, so no later pipeline widens the CHECK), `health.py`, `tests/test_health.py` | inserting service `offsite` violates the CHECK today; a 31-day `pre-*.dump` raises an alarm | pytest; alarm rows | S | PB-122-ops-T2 (verification); first migration |
| PB-26-T4 | server | `restore_test_full.py` for the owner's Mac: newest dump from the target, hash vs manifest, age decrypt (A, and B twice a year), restore into a throwaway database, exact counts, 3 `[enc]` fields decrypted with the master key, report line + JSON + Slack + marker | PB-26 7 | new `scripts/restore_test_full.py`, new `tests/test_restore_test_full.py` (restores into the CI test database, no Docker needed) | tampered dump fails "corrupt"; a dump from a wrong schema fails "counts differ"; a wrong master key fails "master key does not open data" | pytest; the report line of PB-26 7 | M | PB-26-T1 (manifest format) |
| PB-26-T5 | server | Key procedure as code and text: `key_fingerprint.py` (prints only a SHA-256 fingerprint, never the key), runbook EN/UK (procedure, sheet template with empty fields, 6-month readability check, rotation, who opens what), recurring-task list | PB-26 5 | new `scripts/key_fingerprint.py`, `docs/en/backups.md`, `docs/uk/backups.md`, new tests | the key string must not appear in stdout, stderr or an exception of any test run | pytest; EN/UK parity check; reviewer reads the runbook with no key value anywhere | M | PB-122-ops-T2 (verification) |
| PB-26-T6 | server | Rebuild drill tooling: `deploy_from_mac.py --host` with a pinned host key, `rebuild_drill.py` with a dry-run, an env-completeness check that compares variable **names** of `.env.example` and `compose.yaml` with the secrets file names | PB-26 8 | `scripts/deploy_from_mac.py`, new `scripts/rebuild_drill.py`, new tests | the env check reports a name missing from a fake secrets file and prints no value | pytest | M | PB-26-T1 (the drill restores a T1 dump; T6 itself passes `PN_BACKUP_AGE_RECIPIENT_2` through `deploy_from_mac.py`) |
| PB-26-T7 | ops | **Needs the ordered Storage Box.** Live set-up with the owner: sub-accounts, variables, first real off-site run, snapshot plan, tamper drill, key readability check | PB-26 10, 12 | none (server `.env`, console, runbook) | n/a | checklist items 1, 2, 3 of PB-26 section 10 ticked by the owner | S | PB-26-T1, T2, T5; the order |
| PB-26-T8 | ops | **Needs the Storage Box.** First real restore test from the box with a key typed from an offline sheet; every alert triggered once on purpose | PB-26 7, 9 | none | n/a | checklist items 6 (Postgres part), 8 | S | PB-26-T3, T4, T7 |
| PB-26-T9 | server | Stage B: bucket copy job (put, list, head, get credential; never delete), `backup_verified_at`, bucket-lag health service, separate delete-only credential used only by the deletion sweep | spec 2.2; PB-26 stage B | new `src/pacenote_server/bucketcopy.py`, new `scripts/systemd/pacenote-bucketcopy.timer` and `.service` (enabled by PB-26-T1's deploy loop; `server-deploy.sh` is not edited), `health.py` (service `bucketcopy`, already in the `0029` CHECK; no migration), tests | an object whose copy has a wrong hash is not marked `backup_verified_at`; the copy credential's client has no delete method | pytest against the fake store; a lag test | M | PB-122-server-T4, PB-122-server-T7a, PB-26-T3 |
| PB-26-T10 | server | `restore_test_full` object steps: sample 5 recordings and 10 text objects, hash vs `sha256_cipher`, rows-vs-objects both ways, orphan procedure after a restore from an older dump (PB-26 V6) | PB-26 7 steps 7 and 8, 2 | `scripts/restore_test_full.py`, tests, `docs/en/backups.md` and `docs/uk/backups.md` | a missing object and a leftover each fail the run | pytest with the fake store | M | PB-26-T4, PB-26-T9 |
| PB-26-T11 | ops | **Needs the ordered second-location bucket.** Create it, live copy, two restore tests in a row (one with a real recording, one with the key from an offline copy), rebuild drill, tamper drill on the bucket | PB-26 10 | none | n/a | all remaining items of PB-26 section 10 | S | PB-26-T8, T9, T10, server-T12; the order |

### 2.3 Server SX3 (server repo)

| Key | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|
| PB-122-server-T1 | Wiring scaffold and object store: all `PN_S3_*` settings, `objectstore.py` (interface, in-memory fake, S3 client: presign put and get, multipart parts, head, copy, delete; capability flags for checksum, lock, versioning filled from the verified facts), `sx3.py` hook with the complete module list and a `require_enabled` dependency (platform setting `sx3_enabled`, default off: every later SX3 route answers "not enabled" until it is on), every SX3 path block of the contract in `openapi.yaml`, `AGENTS.md` line about per-area RLS tests (section 1, decision 3) | 2.2, 3.1 | `main.py`, `cli.py`, `config.py`, `compose.yaml`, `.env.example` (`PN_S3_*` names only, after PB-26-T1's backup names), `pyproject.toml`, lockfile, `AGENTS.md`, `openapi.yaml` (SX3 path blocks), new `objectstore.py`, `sx3.py`, `tests/test_objectstore.py`, `tests/test_sx3_registry.py` | import of `objectstore` fails; a route registered through `sx3.py` answers "not enabled" while `sx3_enabled` is off; a listed module that is absent is skipped and reported by `sx3.missing()`, one that exists but raises on import fails the app start; presigned URLs for a multipart upload round-trip against a local S3 test double | pytest + pip-audit + Trivy green with the new dependency; **Security** reviews the dependency | L | contract-T1, PB-26-T1 (`.env.example` order) |
| PB-122-server-T2 | Policy helpers: `share_transcripts`, `share_recordings`, `project_member_search`, `allow_local_only`, `org_local_grace_days` as SQL functions with plan defaults; `PolicyPatch`, defaults and `GET /v1/me` expose them | 3.2, 1A.2, answers 2, 3 | migration `0030`, `orgs.py`, `main.py` only at the `/v1/me` lines named in T1's hook, `tests/test_orgs.py` | Team org: `share_transcripts` is true by default; Solo: false; patching `project_member_search` is rejected today | pytest; one place for defaults (no duplicate left) | M | server-T1 |
| PB-122-server-T3 | Storage mode data: `projects.storage_mode`, `org_project_members.storage_mode`, `users.default_storage_mode`, encrypted exclusion list, endpoints to read and set them, `allow_local_only` enforcement with the grace period, "another Mac still has pending files" flag | 1A.2, 1A.3, 1A.5 | migration `0031`, new `storage_modes.py` (already listed in `sx3.py`), `tests/test_storage_modes.py`, `tests/test_rls_sx3_modes.py` | an org that forbids M1 rejects setting M1; a member's mode is invisible to other members | pytest; the routes match the `openapi.yaml` blocks server-T1 copied | M | server-T2 |
| PB-122-server-T4 | `objects` table (all fields of spec 2.3, `text_extract` kind added, `retention_started_at`, `confirm_failures` and `flagged_at` included from the start), per-person dedup key, RLS with the visibility classes of 3.2, `app.can_open_object` | 2.3, 3.2, 3.1 | migration `0032`, new `tests/test_rls_sx3_objects.py` | the visibility matrix: owner, lead with policy on and off, project member with policy on and off, admin, staff; a private call is owner-only; `FORCE` guard passes | the matrix test is the review gate | L | server-T2, server-T3 |
| PB-122-server-T5a | Upload API: init, multipart part URLs, confirm with `sha256_cipher` (size by HEAD, hash by header if the facts allow, else background read-back), `verified_at`, `wrapped_key` from the key the Mac sends over TLS, dedup lookup by `hmac_plain`, new revision per change, quota hook; each mismatch adds one to `confirm_failures` of that path, the third sets `flagged_at` and the confirm answer says `flagged` (spec 7, checksum row) | 3.1, 2.3, 7 | new `objects_api.py` (already listed in `sx3.py`), new `objects_quota.py` (a pass-through interface that T6 fills), `tests/test_objects_upload.py` | a confirm with a wrong hash leaves the object unconfirmed; the third mismatch on one path sets `flagged_at`, the second does not; `object_id` never reused; `org_id` and `owner_id` come from the session | pytest with the fake store | L | server-T1, server-T4, contract-T1 |
| PB-122-server-T5b | Download, list, delete: access check, presigned GET (5 min) with the key unwrapped over TLS, `open` and `prep` audit rows, per-object delete marks `deleted_at` and clears the key | 3.1, 3.2, 4.5 | `objects_api.py`, `tests/test_objects_download.py` | a lead without the policy gets 403; a project member's open writes an audit row with reason `open`; no query text is logged | pytest | M | server-T5a |
| PB-122-server-T6 | Quotas: catalog keys `recording_hours` and `recording_retention_days`, new published plan versions with the 9.4 numbers, organizations re-pinned, `app.org_storage_bytes` adds current non-recording objects, `app.org_recording_seconds`, 402 through `plans.quota_problem`, 80% warning mail | 9.4, decision 16 | `catalog.yaml`, `plans.py`, `entitlements.py` (usage lines), migration `0033`, `objects_quota.py` (created by T5a), `mail.py` (the 80% template), tests | an org on an old plan version can still upload (the closed-at-0 hazard); at 100% the upload is `402` and the legacy shape is kept for old apps | pytest; `/v1/me` usage shows both measures | M | server-T5a |
| PB-122-server-T7a | Sweeps: deletion sweep (content, media, backup with the delete-only credential), purge of replaced revisions after 30 days, background read-back confirm, timers | 2.2, 3.1, 2.3 | new `sx3jobs.py`, `scripts/sx3_jobs.sh`, new `scripts/systemd/pacenote-sx3-*.timer` and `.service` (enabled by PB-26-T1's deploy loop; `server-deploy.sh` is not edited), tests | a deleted object is gone in all three buckets of the fake store; a replaced revision survives 29 days and not 31 | pytest with a clock | M | server-T5b (it needs the delete marks) |
| PB-122-server-T7b | Retention: recording expiry by `expires_at`, `retention_started_at` for migrated recordings (answer 4), 14-day notice mail with the list, org override up to the staff ceiling | 9.4, 4.5, 6 item 7 | `sx3jobs.py`, `mail.py` templates, tests | a migrated 200-day-old recording is not expired on upload; the notice is sent once, 14 days before | pytest with a clock | M | server-T7a, server-T6 |
| PB-122-server-T8a | Deletion semantics: delete call also marks its objects, clears keys, deletes index and graph rows in the same transaction (an extensible purge function); `app.account_delete` and the org-delete trigger mark objects first (a cascade alone would drop the rows and leave the bytes) | 3.1, 4.5 | migration `0034`, `calls.py` (the delete route only), tests | delete an org: every object has `deleted_at` before the cascade (fails with a cascade alone); delete a call: no readable key left | pytest | M | server-T5b |
| PB-122-server-T8b | Move job: server-side copy to the new prefix, checksum check, row update, old object deleted last, retried; used when a person leaves an organization | 2.2, 3.2 | `sx3jobs.py`, tests | kill the job after the copy: the old key still opens; a failed copy never leaves a call without a valid object | pytest | M | server-T7a |
| PB-122-server-T9 | Full-text index: segments with `tsvector`, decrypt of the object format in memory, index on `verified_at`, rows deleted with the object | 3.3, 5.1 | migration `0035`, new `fts.py`, new `fts_jobs.py` and its new `scripts/systemd/pacenote-fts.timer` and `.service` (polls `verified_at`; does not touch `sx3jobs.py`; enabled by PB-26-T1's deploy loop, `server-deploy.sh` is not edited), tests with the contract vectors | a vector object is indexed and found; no plaintext is stored; deleting the object removes its rows | pytest | L | server-T5a, contract-T1 (parallel with T5b) |
| PB-122-server-T10a | Search: `POST /v1/search` for project members (policy `project_member_search`) and the lead within `share_transcripts`, access first then ranking, audit with counts only, rate limit | 5.4, answer 2 | new `search_api.py` (already listed in `sx3.py`), tests | a private call, an excluded file and a member of another project are never in results; policy off removes member results | the visibility test is the gate | M | server-T9, server-T2, server-T4 |
| PB-122-server-T10b | Retrieve (full-text part): context in (project, series, attendees, terms, window), ranked selection out with reason and owner, `prep_max_mb` cap, `prep` audit once per preparation per call, `mode=live` accepted | 5.2, 5.3 | `search_api.py`, tests | a colleague's non-private transcript is selected with owner and reason; a brief or sheet never is | pytest | M | server-T10a |
| PB-122-server-T11 | Release guard and incident switch: minimum client version read from `platform_settings` (off by default), a `426` problem with the text "Update Pacenote" for Pacenote user agents older than it, `uploads_paused` switch that makes init return a retry-later answer (the `sx3_enabled` gate itself is T1's) | 8.4, 11 | new `clientguard.py` (already listed in `sx3.py`), tests | an old agent gets 426 once the setting is set; another agent (skill, browser) is never blocked | pytest | S | server-T1 |
| PB-122-server-T12 | Bucket settings as code: `scripts/bucket_setup.py` checks and applies, idempotently, the settings of spec 2.2 (private, versioning, lifecycle for noncurrent versions and delete markers if supported, object lock if chosen at creation) with a `--check` mode for staging and for the PB-26 checklist; the owner creates the buckets, the script never creates credentials | 2.2 | new `scripts/bucket_setup.py`, tests | a public or unversioned bucket in the fake store fails `--check` | pytest; run live in PB-26-T11 and on staging | S | server-T1 |
| PB-122-server-T13 | Staff alert for flagged objects (spec 7, checksum row): a health check `objects` counts objects with `flagged_at` set, alarms on any, Slack through the existing path (`health.py:106-133`), counts only, never a name or path | 7, 9.4 | `health.py` (one check), `tests/test_health.py` | one flagged object gives state `alarm` and a Slack text with a count and no path (fails today: no such service) | pytest | S | server-T5a, PB-26-T9 (`health.py` chain) |
| PB-122-server-T14 | "Who viewed my calls" with purposes (answer 2c, spec 3.2): `app.my_call_views` returns the `reason` (`open`, `prep`, the existing manager view) and the openers who are project members, still on calls and project files the person owns; `GET /v1/me/call-views` passes the reason | 3.2, answer 2c | migration `0040` (replaces the function of `0016_team_calls.py:28`), `team.py` (the route at `:312-316` only), `tests/test_team_call_views.py` | a `prep` audit row written by server-T5b is returned with reason `prep`; a view by a member of another project is never returned (fails today: the function reads only `call_viewed_by_manager` without reason) | pytest; the route's block in `openapi.yaml` (app routes, `openapi.yaml:2428`) is updated by server-T1 from the contract | S | server-T5b |

### 2.4 Engine (app repo, Python core `spikes/m0/livetips_m0/sx3/`; verify on `py`)

Never edit the two `call_layout.py` copies (they must stay byte-identical); the package only reads `VISIBLE_CALL`,
`VISIBLE_PREP` and the sidecar names (`recorder/src/call_layout.py:16-18`†). New code obeys the W2 portability rules
(`spikes/m0/tests/test_windows_portability.py`†; locks only through `livetips_m0.filelock`).

| Key | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|
| PB-122-engine-T1 | Classifier: kind per file, `origin` (`pacenote` only for known layout names and the exact names Pacenote's code writes in `live/sources/`, `live/google/`, `.work/`; everything unknown is `own`), suffix test with default-classify over every `sidecar` writer | 2.3, 2.4, 8.5 | new `sx3/classify.py`, `tests/test_sx3_classify.py` | fixture folder: a file the person put into `live/sources/` is `own`; a new sidecar suffix without a class fails the suffix test | pytest; the origin fixture of 8.5 | M | none |
| PB-122-engine-T2 | `.speakers.json` allowlist split (vectors, `lib_added` and unknown keys go to a voice-store file keyed by call id), deterministic `.work` archive builder | 2.4 | new `sx3/speakers.py`, `sx3/archive.py`, tests | the acceptance test of 2.4 on the unpacked plaintext: no number list, no `.voices.json`, byte-identical twice; Verbatim, pasted text, a researched page and an email address are present | pytest | M | engine-T1 |
| PB-122-engine-T3 | Object crypto per the contract: per-object key, chunked AES-256-GCM, streaming SHA-256, HMAC-SHA256 with the dedup key; dependency added | 3.1, 2.3 | new `sx3/crypto.py`, the core's requirements file (located by the task), tests | the golden vectors; truncation, reorder and a wrong key fail | pytest; **Security** review of the dependency | M | contract-T1 |
| PB-122-engine-T4 | Exclusion matcher (gitignore-like, case-insensitive, `*`, `**`, trailing `/`), defaults as named parameters, size limits, inventory and dry-run builder (counts and sizes per rule), path-based cloud-folder detection | 1A.5, 8.2 step 1 | new `sx3/exclusions.py`, `sx3/inventory.py`, tests | `aws-logs/` and `presentments/*.csv` match; a 201 MB file and a 51 MB `.zip` are excluded; recordings in `video/` never are | pytest | M | engine-T1 |
| PB-122-engine-T5 | Transfer, single PUT: API client, confirm, download and decrypt into the workspace, retries, 402, 410 and 426 mapping, a fake server built from the contract | 3.1, 4.3 | new `sx3/api.py`, `sx3/transfer.py`, `tests/fake_objects_server.py`, tests | confirm answered "mismatch" keeps the file pending and retries as a new revision; after the third mismatch the manifest marks the file `flagged`, keeps it on disk and tells the host (spec 7); 402 keeps the file pending | pytest | M | engine-T3, contract-T1 |
| PB-122-engine-T6 | Multipart resumable upload: part state persisted, a restart continues from the parts the bucket has, never a half object counted confirmed | 3.1, 8.3 | `sx3/transfer.py`, `sx3/parts.py` (new), tests | kill the process after every part; resume completes with an identical object | pytest kill-at-every-step harness | M | engine-T5 |
| PB-122-engine-T7 | Workspace manifest: states `downloaded`, `pending`, `confirmed`, atomic writes with `filelock`, wipe rules (never `pending`), workspace max days, app-start wipe | 4, 4.2 | new `sx3/workspace.py`, tests | property test: no wipe sequence removes a `pending` file; a crash mid-write leaves a readable manifest | pytest + portability test | M | none |
| PB-122-engine-T8 | Migration upload loop per project: inventory, order (upcoming calls first, text before recordings), pause hooks (call active, battery under 20%, metered), resume from the manifest, files added while running; a recording or transcript listed in the call's `recording.json` with a Drive file id but gone locally is emitted as a `needs_fetch` event for the host (spec 8.2 item 2), never skipped and never an error | 8.2 steps 1-2 | new `sx3/migrate.py`, tests | kill at every step resumes; a file added during the run joins the manifest; a missing local recording with a Drive id yields `needs_fetch` and stays `pending` | pytest | L | engine-T2, T4, T6, T7 |
| PB-122-engine-T9 | Verify, flip signal, local delete rules: delete only if `verified_at` **and** `backup_verified_at` (answer 6), `origin = pacenote`, mode M2, folder not cloud-synced, person confirmed; second scan finds nothing new | 8.2 steps 3-5, 8.3, 4.6 | `sx3/migrate.py`, new `sx3/localdelete.py`, tests | an unconfirmed object, an object without `backup_verified_at`, an `own` file and a file in a cloud-synced folder are each still on disk byte-identical; an injected checksum mismatch blocks | pytest, the 8.5 list | L | engine-T8, server-T5a |
| PB-122-engine-T10 | Switch data movement: M2 to M3 (download into the folder, `hmac_plain` check, read-only), M3 to M2 (remove matching copy files, save a differing one aside first), M2 or M3 to M1 (download own objects, verify, flip, then server delete; refused while another Mac has pending files); own files byte-identical across all six switches | 1A.3, 8.3 | new `sx3/switch.py`, tests | an interrupted download keeps the project in M2 and deletes nothing on the server | pytest, six-switch test | L | engine-T9 |
| PB-122-engine-T11 | M3 mirror logic: manifest compare, restore a changed, deleted or renamed Pacenote file from the server, `overwritten/` folder with `overwritten_keep_days`, new files from other apps treated as `own` | 1A.4 | new `sx3/mirror.py`, tests | a copy file edited by another process is restored and the edited version is saved aside; a new file by another app is uploaded, never deleted | pytest | M | engine-T10 |
| PB-122-engine-T12 | Export: zip in the folder layout built from the server for a person's calls and project files | 4.5 | new `sx3/export.py`, tests | zip contents equal the fixture layout; an expired recording is listed as missing, not silently absent | pytest | M | engine-T5 |

### 2.5 App, Swift (verify on `swift`; Mac only)

**i18n has one owner at a time.** `app/Resources/i18n/en.json` and `uk.json` change together (the global check
`interfaceStrings()` fails on a mismatch, `app/S/CoreChecks/main.swift:172-186`†). Owners in order: app-T13 (its
`sync.update.*` keys), then app-T1, which writes the **whole** SX3 key block EN and UK: every key of spec 1A.6 plus the
texts every row below names (flagged files, viewer purposes, Drive fetch, the workspace and switch texts), then legal-T3.
No other pipeline edits these two files. A pipeline that finds a key missing does not add it: it opens an
`app-i18n` follow-up that runs alone on those files. **Checks:** app-T1 creates the `SX3Checks.swift` runner (one line in
`main.swift`) and one empty stub file per later app pipeline (`SX3Checks/<key>.swift`, for example `SX3Checks/T6.swift`);
each pipeline fills only its own stub, so nobody edits the runner after app-T1. New views go to new files:
`SettingsView.swift`, `CallPage.swift`, `main.swift` and `transcriber.py` are too large to take more than a hook.

| Key | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|
| PB-122-app-T13 | **Ships in an earlier release.** Old-client handling: `426` shown as "Update Pacenote" instead of `HTTP 426`, sync stops cleanly, text EN and UK | 8.4 | `PacenoteServer.swift`, `PacenoteAccount.swift`, `CallSyncCore.swift` (`outcome()`), i18n, CHANGELOG | a 426 answer maps to the new message (today it is "stop" with an HTTP code) | CoreChecks; release note | S | none |
| PB-122-app-T1 | Mode model and flag: `StorageMode`, `Project.storageMode` (registry JSON stays readable, default local), account default, org policy fields decoded, feature flag `sx3` default off, `SX3Checks.swift` runner with the stub files (see the intro), the whole SX3 i18n key block | 1A.1, 1A.2, 1A.6 | `Projects.swift`, new `StorageMode.swift`, new `SX3Checks.swift`, new `SX3Checks/*.swift` stubs, `main.swift` (one runner line), `en.json`, `uk.json` | an old `projects.json` loads as M1; a project with an unknown mode falls back to M1; every key a row of 2.5 names exists in EN and UK | CoreChecks | L | app-T13 (i18n order) |
| PB-122-app-T2 | Engine bridge: worker service speaking JSON lines, token over stdin, dedup key as a new Keychain `Key` case, progress and state for the UI, pause rules | 8.2, 3.1 | new `SX3Engine.swift`, `SecretStore.swift` (one case), `PacenoteServer.swift` (token accessor) | the token never appears in the process arguments or the log (check on the spawn arguments) | CoreChecks + a fake worker | M | app-T1, engine-T5 (protocol) |
| PB-122-app-T3 | Workspace and call lifecycle: workspace folder, the recorder's project directory pointed at it in M2 and M3, files marked pending when written, wipe only when every file is confirmed, app-start wipe, 24-hour banner, "server unreachable" line, a call starts with no server | 4, 4.2, 4.3 | new `WorkspaceService.swift`, `CallEngine.swift` and `RecordingCore.swift` (hooks only) | a call with the server down leaves every file pending and wipes nothing | CoreChecks; the engine-T7 tests | L | engine-T7, app-T2 |
| PB-122-app-T6 | Sync by mode: in M2 and M3 no Sync toggle and no "Don't sync this call"; M1 unchanged (answer 8); the call-page line says where the call is; the Postgres sheet copy still leaves the Verbatim block out (answer 2d), the block goes only in the `sheet_md` object; the CoreChecks pin of the Verbatim line is updated | 1A.1, 2.1, decisions 3, 15 | `SettingsSearchUI.swift` (toggle at `:284-293`†), `CallSyncService.swift`, `CallSyncCore.swift`, `ServerSyncRow.swift`, `CallPage.swift` (the "where the call is" line, hook only), `CoreChecks/main.swift` (the pin at `:2716`†) | in M2 `setSkip` is refused; in M1 it still works | CoreChecks | M | app-T13, app-T1 |
| PB-122-app-T4 | First-start screen (M3 preselected for existing users, M2 for new accounts, nothing moves until confirmed), project wizard step, account default, org-forbids-M1 note and grace banner | 8.0, 1A.2, answer 10 | new `StorageFirstRun.swift`, `ProjectWizard.swift`, `Onboarding.swift` (step list `:14`†) only if the task finds that is where the screen mounts | existing user sees M3 preselected; a new account sees M2; closing the screen changes no project | CoreChecks + appshots (design review) | M | app-T1 |
| PB-122-app-T5a | Settings > Storage pane: account default, "Use this for all my projects" dialog with counts and skipped organizations, copy sizes, voice store size and delete, overwritten folder, the list of `flagged` files (third checksum mismatch, spec 7) | 1A.2, 4.4, 7 | new `StorageSettingsPane.swift`, `SettingsView.swift` (pane list `:912`†, group `:930`†, switch `:1010`† and the title keys) | the pane exists in the list and in search; the dialog lists skipped projects | CoreChecks + appshots | M | app-T1, app-T4 |
| PB-122-app-T5b | Per-project Storage page: mode choice, exclusion list UI (folder picker, patterns, defaults, counts, restore defaults, confirmation when files are already on the server) | 1A.5, 1A.6 | new `ProjectStoragePage.swift`, `SettingsSearchUI.swift` (one section link) | adding an exclusion that matches uploaded files shows the count before removal; cancel keeps the list | CoreChecks + appshots | M | app-T6, app-T5a, engine-T4 |
| PB-122-app-T7 | Migration UI and cloud-folder detection: dry-run screen, progress, pause states, the two confirmation texts, File Provider attribute and known cloud paths | 8.2, 4.6 | new `StorageMigrationView.swift`, new `CloudFolder.swift` | a folder under a cloud path is reported synced and never offered for local delete | CoreChecks + appshots | M | engine-T9, app-T2, app-T5a |
| PB-122-app-T8 | M3 host: FSEvents on the copy files, read-only permissions, restore notice, synced-folder notice, own-file watcher (new or changed own files upload; a locally removed own file is listed "still on the server") | 1A.4, 4.6 | new `ProjectFolderWatcher.swift`, `M3CopyService.swift`, `OwnFilesView.swift` | a deleted own file is never deleted on the server by itself | CoreChecks + appshots | L | engine-T11, app-T2 |
| PB-122-app-T9 | Switch flows: M1 to M2 or M3, M2 and M3 both ways, back to M1 with the expired-recordings count, "kept on another Mac", refused states | 1A.3 | new `StorageSwitchFlow.swift` | a refused switch changes nothing | CoreChecks | M | engine-T10, app-T7 |
| PB-122-app-T10 | Delete, export and retention UI: delete dialogs offer Export first (PB-6 interplay), in-app 14-day notice, Settings > Account > Export | 4.5, PB-6 | `CallDelete*.swift` (to be located)†, `CallSyncCore.swift` (`canDelete` `:666`†), `AccountSettingsPane.swift` | in M2 delete without a choice deletes nothing | CoreChecks | M | server-T8a, engine-T12, app-T6 |
| PB-122-app-T11 | Team notes and search UI: `search.team.m1Note`, `team.list.m1Note`, `storage.m1.teamNote`, the team search screen on `POST /v1/search` | 1A.6, 5.4 | new `SX3TeamNotes.swift`, `TeamTab.swift` (lead list and team search, mount lines; search entry at `:115`), `TeamCalls.swift` (the search path at `:135` moves to `POST /v1/search`), `CallPage.swift` (one mount line) | the M1 note shows when a member keeps the project in M1 and does not name them | CoreChecks + appshots | M | server-T10a, app-T1, app-T6 (`CallPage.swift` order) |
| PB-122-app-T12 | Preparation through the server: for M2 and M3 call `retrieve`, download the selection into the workspace, run the existing AI step; M1 untouched | 5.2, decision 7b | `PrepRunner.swift`, `MeetingSheetPrep.swift` (hooks only), new `ServerPrep.swift` | an M1 project makes no retrieve call; an M2 project with the server down says "needs the server" and builds no partial brief | CoreChecks + G0 `sqlite` regression | L | server-T10b, engine-T5, app-T3 |
| PB-122-app-T14 | Drive fallback in the migration (spec 8.2 item 2): on the engine's `needs_fetch`, download the file by its Drive id from `recording.json` into the workspace with the existing `drive.file` access, hand it back to the engine, never delete anything in Drive, never give the server a Drive token; "Upload recordings to Google Drive" becomes off by default after the switch while a person who had it on keeps it (decision 5) | 8.2 item 2, decision 5 | new `SX3DriveFetch.swift`, `DriveRecordings.swift` (the read by file id; the `recording.json` meta handling is at `:319-359`), `DriveCore.swift`† and the toggle's default (located by the task) | a `needs_fetch` for a call with a Drive id ends in a workspace file the engine confirms; the fetch path makes no Drive delete call; a person with the setting on still has it on after the switch, a new account has it off | CoreChecks with a fake Drive client | M | engine-T8, app-T2 |
| PB-122-app-T15 | "Who viewed my calls" with purposes (answer 2c): the existing list shows "opened by a lead", "opened by a project member" and "used in a colleague's preparation", no content | 3.2, answer 2c | `TeamCalls.swift` (`View` and `views()` at `:313-321` decode `reason`), `TeamTab.swift` (the list near `:937`) | a `prep` row renders the "used in a colleague's preparation" text; an old server answer without `reason` still renders as today | CoreChecks + appshots | S | server-T14, app-T11 (`TeamTab.swift`, `TeamCalls.swift` order) |
| PB-122-app-T16 | Opening another person's material and reopening an old call (spec 3.2, 4.2 item 6, spec 7 "lead opens a rep's recording"): a lead or project member opening a transcript, recording or file downloads it through server-T5b into the workspace as `downloaded`, the same for the person's own old call in M2 and M3; everything opened is wiped when the call page closes; never cached in the team list | 3.2, 4.2 item 6, 7 | new `RemoteOpen.swift`, `TeamTab.swift` (the open action only), `CallPage.swift` (open and close hooks only) | after the call page closes no file of that call is left in the workspace; a file that is `pending` (own unsaved edit) is never wiped; with the server down the page says so and shows nothing stale | CoreChecks + the engine-T7 wipe tests | M | server-T5b, engine-T5, engine-T7, app-T3, app-T15 (`TeamTab.swift` order), app-T11 (`CallPage.swift` order) |

### 2.6 PB-56 graph (maps to PB-56 section 13 steps S1 to S5; each PB-56 step is cut to the sizes below)

PB-56 decisions: technical ones follow section 1; the product ones go to section 6, question 8. Until answered, the
pipelines build on the recommended defaults and say so in the task, because each is cheap to change before release.

| Key | Repo | Goal | PB-56 | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|---|
| PB-122-graph-T1 | server | Graph tables, RLS, visibility trigger copies, graph classes | S1, 2, 5 | migration `0036`, `tests/test_rls_sx3_graph.py` | visibility matrix of PB-56 11.3 (first half) | the matrix is the S1 gate | L | server-T4, server-T10a |
| PB-122-graph-T2 | server | `graph/ingest`: the 3.3 checks, quote check against the stored text, idempotency, atomic runs, `graph_batch` | S1, 3 | migration `0037`, new `graph_ingest.py`, tests | a fabricated quote is rejected and counted; a replay is a no-op | tests 11.1 | L | graph-T1, server-T9 |
| PB-122-graph-T3 | server | Fold and merge (entity resolution, fold version, conflicts, provenance), vacuum, rebuild; graph rows join the purge function of server-T8a | S1, 4 | `graph_fold.py` new, migration `0038`, tests | two members extracting one project do not duplicate; deleting a call removes its rows at once | tests 11.2, 11.4 | L | graph-T2, server-T8a |
| PB-122-graph-T4 | server | Retrieve graph part and the visibility CTE, latency indexes | S2, 6 | `search_api.py` (retrieve), migration `0039`, tests | a private call's entity never appears through an edge | matrix second half | L | graph-T3, server-T10b |
| PB-122-graph-T5 | server | Search and entity card; scale set and the measured numbers that fill the PB-56 limits | S2, 6, 10 | new `graph_search.py`, new `tools` scale script, tests | latency budget test on the scale set | measured numbers in the PR | M | graph-T4 |
| PB-122-graph-T6 | server | Slice and changes feed | S3, 7 | new `graph_slice.py`, tests | an item made private is dropped from the next poll | tests 11.5 | M | graph-T4 |
| PB-122-graph-T7 | app | Store interface split (the call sites of `Store`, cut at `Store.open`, `apply_extraction` and the read functions) with the SQLite implementation unchanged | 8.1, SX3 5.6 | `evidence/store.py`, `search.py`, `related.py` (call sites only), new `evidence/iface.py` | G0 `sqlite` results identical before and after | G0 report | L | none |
| PB-122-graph-T8 | app | Slice loader into a temporary G2-schema SQLite file for live lookup and extraction dedupe | S3 | new `evidence/slice.py`, tests | live lookup on the loaded slice answers the covered gold questions | G0 `slice` variant | M | graph-T6, graph-T7 |
| PB-122-graph-T9 | server | Overrides and merge events with D40 authority, canonical client list, meeting groups | S4 | `graph_fold.py`, new `graph_admin.py`, tests | a member's override changes only their own results | tests 11.3 | M | graph-T3 |
| PB-122-graph-T10 | app | Ingest client: delta after extraction, hide, exclude and revoke state sync, `evidence export-batch` and the local-store migration with the rejects list | S5, 9, SX3 5.5 | new `evidence/upload.py`, `evidence/__main__.py` (one command), tests | a local store with a changed file is rejected for that revision and queued for re-extraction | test 11.6 | L | graph-T2, graph-T7 |
| PB-122-graph-T11a | app | G0 store axis on the in-process fake server: variants `sqlite`, `server`, `slice`, `retrieval` on one gold hash, gold v3 and the team fixture, new metrics, the comparator and the release gate wiring, merged dark (a run without `--store` is the old bench) | S5, 8 | `spikes/m0/bench/g0/`, tests | no column regresses against `sqlite` on the fake | G0 report: `sqlite` green, every measured check green, `release_ready` false on the fake (exit 3 with `--require-sx3-gate`), the open checks listed in its `not_evaluated` and `unmeasured` and carried by T11b | L | graph-T7, graph-T8 |
| PB-122-graph-T11b | app | G0 against the staging server: the staging transport in place of the fake (address and credentials from the environment only), `staging_checks` filled, the checks T11a leaves open: gold v3 `item 5` (meeting group), `item 7` (folder trees) and `item 10` (history for a member added later), `cross_client_leaks_0`, `slice_equals_server` with `slice_vs_server_real`, `fold_idempotency`, `rebuild_equality`, `p50_p95_scale_and_10_members` | S5, 8, SX3 5.6 | `spikes/m0/bench/g0/`, tests | the gate is `release_ready` only when every check above is measured on staging | G0 report on staging | M | graph-T1 to T4, graph-T5, graph-T6, graph-T9, graph-T11a |
| PB-122-graph-T12a | server | Telemetry fields `store`, `source_mix`, `retrieval` counts, `storage_mode` accepted on `call_quality` and `tip_scored` | SX3 5.6 | `server:src/pacenote_server/analytics_events.yaml`, `analytics.py`, analytics tests | an event without `storage_mode` is rejected | analytics tests | S | server-T3 |
| PB-122-graph-T12b | app | The Swift and Python emitters send those fields | SX3 5.6 | the analytics emitters (to be located by the task) | an M1 call event carries `storage_mode = local` | CoreChecks + pytest | S | graph-T12a |
| PB-122-graph-T13 | app | Backfill: automatic in the background for the owner's calls of the last 90 days, newest first, under the person's cost ceiling (answer 5); older calls only on request with the estimate shown; no Mac extracts another person's call | SX3 5.5 | new `evidence/backfill.py`, `evidence/worker.py` (ceiling hook), `EvidenceService.swift` (hook) | the ceiling stops the run with the existing "daily_allowance" stop (`worker.py:539`†); a colleague's call is never queued | CoreChecks + pytest | M | graph-T10; may follow the switch release |

### 2.7 PRIVACY, TERMS, docs, app promise texts (ship only with the switch release)

Answer 7: **no DPA or pilot agreement text.** The texts must not say or imply that a DPA exists or that the pilot is
covered by one. Decision 13 is unchanged: DPA and lawyer review come before the first paying team and are a business
step, not a pipeline. The pilot's real calls go to the server on the owner's own decision.

| Key | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|
| PB-122-legal-T1 | PRIVACY and TERMS, EN and UK, line for line: the modes paragraph, audio promise, recording, "your calls and projects on the Pacenote server", Google, account and server, deletion and 30-day wording, backups "in Germany" (valid for either German location, not for Helsinki), organizations and project-member search, TERMS beta and export paragraphs | 10 | `PRIVACY.md`, `PRIVACY.uk.md`, `TERMS.md`, `TERMS.uk.md` only | a parity script finds EN and UK line counts and anchors out of step; the acceptance grep lists hits | EN/UK parity, em dash lint, grep list; the lawyer-question list is not touched | M | none (merges at release) |
| PB-122-legal-T2 | README, `docs/en` and `docs/uk` live-tips (sync and account sections, call page, offline lines, Verbatim and researched-pages lines), `docs/team/README*`, `docs/parity.md` entry, CHANGELOG Unreleased entry | 10, CLAUDE.md | those files only | the doc grep of 10 lists hits | EN/UK parity; every hit triaged | M | app-T13 (`CHANGELOG.md` order: app-T13 owns it first, then legal-T2 alone) |
| PB-122-legal-T3 | App promise strings: i18n keys of the section 10 table, tips window EN and UK tables, InfoPlist strings, `rules/*.yaml` lines, the `mem.consent.local` pin (`EvidenceChecks.swift:347`†), the triage file of every grep hit | 10 | `app/Resources/i18n/*.json`, `tips.js`, `InfoPlist/*`, `rules/*.yaml`, `EvidenceChecks.swift`, new `docs/specs/PB-122-grep-triage.md` | the acceptance greps find untriaged hits | CoreChecks i18n parity + the triage file complete | L | app-T1 and every app pipeline of 2.5 merged (it is the last owner of `en.json` and `uk.json`) |

### 2.8 Console (server repo)

| Key | Goal | Spec | Files it may touch | Failing first | Proof | Size | Builds on |
|---|---|---|---|---|---|---|---|
| PB-122-console-T1 | Organization admin policy form: `share_transcripts`, `share_recordings`, `project_member_search`, `allow_local_only`, retention up to the staff ceiling | 3.2, 9.4, answer 3 | `console/orgzone.py` (key list `:698`), `templates/org/policy.html` (labels `:6`), `tests/test_console_org.py` | the form cannot save `project_member_search` today | pytest | M | server-T2 |
| PB-122-console-T2 | Staff Quotas page: the new keys per plan version and per organization, override with audit "who, key, old, new", takes effect at once | 9.4, decision 16 | new `console/quotasui.py`, `console/web.py` (register line near `:590-598`†), `templates/base.html` (nav `:34-47`), tests | an override changes the limit with no release and writes the audit row | pytest | M | server-T6 |
| PB-122-console-T3 | Storage health (counts only, never names or content): objects and bytes per organization and kind, backup lag, unverified count; `min_client_version` and `uploads_paused` controls | 9.4, 8.4, 11 | new `console/storageui.py`, `console/web.py`, `templates/base.html`, tests | a staff view contains no path or title | pytest | S | console-T2, server-T11, server-T7a |

### 2.9 Reserved migration numbers (the chain is linear; a migration pipeline renumbers at merge if order changes)

`0029` PB-26-T3, `0030` server-T2, `0031` server-T3, `0032` server-T4, `0033` server-T6, `0034` server-T8a, `0035`
server-T9, `0036` to `0039` graph-T1 to T4, `0040` server-T14, later graph tasks take the next free numbers from `0041`
in merge order. Server-T5a, T5b, T7a, T7b, T8b, T10a, T10b, T11, T12 and T13 and PB-26-T9 add no migration (every
`objects` column, `retention_started_at`, `confirm_failures` and `flagged_at` included, is in `0032`; every new health
service name is in `0029`).

## 3. Dependencies, parallel lanes and chains

### 3.1 Shared files (the collision matrix)

Rule: no file is edited by two pipelines that are open at the same time. Every row below is either one owner or a chain
(the next pipeline starts editing the file only after the previous one has merged). There is no "append-only" exception.

| File | Single owner or order |
|---|---|
| `server:.env.example` | chain: PB-26-T1 (backup names), then server-T1 (`PN_S3_*` names). Nobody else |
| `server:main.py`, `cli.py`, `config.py`, `compose.yaml`, `pyproject.toml`, lockfile | server-T1, then server-T2 (the `/v1/me` lines of `main.py` only); nobody else |
| `server:sx3.py`, `server:openapi.yaml` (SX3 path blocks and the `/v1/me/call-views` block) | server-T1 only (complete module list and every contract block, section 1 decision 3); a contract change is a follow-up run of the same owner, alone on these files |
| `server:scripts/server-deploy.sh` | PB-26-T1 only (the timer loop); server-T7a, server-T9 and PB-26-T9 add new unit files and do not edit it |
| `app:en.json`, `uk.json` | chain: app-T13, then app-T1 (whole SX3 key block), then legal-T3; an `app-i18n` follow-up runs alone (2.5 intro) |
| `app:CHANGELOG.md` | chain: app-T13 (its own release), then legal-T2 (the switch release entry); nobody else |
| `app:SX3Checks.swift` runner | app-T1 only; each later app pipeline edits only its own stub `SX3Checks/<key>.swift` |
| `app:CoreChecks/main.swift` | chain: app-T1 (the runner line), then app-T6 (the Verbatim pin near `:2716`†); nobody else |
| `server:team.py` | server-T14 only (the call-views route) |
| `app:TeamTab.swift`, `TeamCalls.swift` | chain: app-T11, then app-T15, then app-T16 (`TeamTab.swift` only) |
| `app:CallPage.swift` | chain: app-T6, then app-T11, then app-T16 (hooks only) |
| `app:DriveRecordings.swift`, `DriveCore.swift` | app-T14 only |
| `server:objects_api.py`, `objects_quota.py` | chain: T5a creates both, then T5b (`objects_api.py`), T6 (`objects_quota.py`) |
| `server:mail.py` | chain: T6 then T7b |
| `server:fts_jobs.py`, `fts.py` | T9 only |
| `server:analytics_events.yaml`, `analytics.py` | graph-T12a only |
| `server:docs/en/backups.md`, `docs/uk/backups.md` | PB-26-T5 creates them; PB-26-T10 appends (chain) |
| `app:PacenoteServer.swift` | chain: app-T13, then app-T2 |
| `server:openapi/v1.yaml` and snapshot | untouched by SX3 |
| `server:tests/test_rls.py` | untouched; new RLS cases go in `tests/test_rls_sx3_<area>.py` (the guard at `test_rls.py:81-86`† checks every table anyway; server-T1 records this in `AGENTS.md`) |
| `server:sx3jobs.py` | chain: T7a, then T7b, then T8b |
| `server:search_api.py` | chain: T10a, T10b, graph-T4 |
| `server:health.py`, `tests/test_health.py` | chain: PB-26-T3, then PB-26-T9, then server-T13 |
| `server:scripts/restore_test_full.py` | chain: PB-26-T4, then PB-26-T10 |
| `server:graph_fold.py` | chain: graph-T3, then graph-T9 |
| `server:scripts/backup.sh`, `scripts/deploy_from_mac.py` | chain inside PB-26: T1, then T2 (`backup.sh`); T1, then T6 (`deploy_from_mac.py` is T6 only) |
| `server:console/web.py`, `templates/base.html` | chain: console-T2 then console-T3 (console-T1 touches neither) |
| `server:calls.py` | only server-T8a, the delete route only (the file is 833 lines, not otherwise touched) |
| `app:Projects.swift` | app-T1 only |
| `app:CallSyncCore.swift`, `SettingsSearchUI.swift` | chain: app-T13, then app-T6, then app-T5b and app-T10 |
| `app:SettingsView.swift` | app-T5a only |
| `app:call_layout.py` (both copies) | nobody |
| `app:evidence/store.py`, `search.py`, `related.py` | graph-T7 only, then graph-T10 touches `__main__.py` only |
| `app:PRIVACY*.md`, `TERMS*.md` | legal-T1 only |

### 3.2 Lanes and chains

- **Start on day one, all parallel; their file lists are disjoint** (checked pairwise against the tables): contract-T1,
  ops-T1, ops-T2, engine-T1, engine-T7, graph-T7, legal-T1, app-T13 (sole owner of `en.json`, `uk.json` and
  `CHANGELOG.md` in this wave). PB-26-T1, T3 and T5 are written on day one too, in parallel with ops-T2 and with each
  other (disjoint files), and are verified and merged as soon as ops-T2 has merged: **every PB-26 code task depends on
  ops-T2** and on no SX3 task.
- **Chains (must run in this order):**
  - PB-26: ops-T2 first; T1 then T2; T1 then T4 then T10; T1 then T6; T3 then T9 then server-T13 (`health.py`; T9 also
    needs server-T4 and T7a). PB-26-T1 merges before server-T1 (`.env.example`).
  - Server: PB-26-T1 and contract-T1, then T1, then T2 (it edits `main.py`) and, once T2 has merged, T3 (T2 and T3 share only the migration chain
    order and `orgs.py`/`storage_modes.py` are disjoint, so they can be built in parallel and merged T2 then T3), then T4,
    then T5a. After T5a, in parallel (disjoint files): T5b (`objects_api.py`), T6 (`objects_quota.py`, `mail.py`, catalog,
    plans), T9 (`fts.py`, `fts_jobs.py`), T11 (`clientguard.py`); T12 (`bucket_setup.py`) can start right after T1.
    After T5b: T7a (`sx3jobs.py`) and T8a (`calls.py`, migration `0034`) in parallel. T7b after T7a and T6 (shares
    `sx3jobs.py` and `mail.py`); T8b after T7b (shares `sx3jobs.py`); T10a after T9, T2, T4; T10b after T10a; T14
    after T5b (alone on `team.py`); T13 after T5a and PB-26-T9 (`health.py`).
  - Engine: contract-T1 then T3 then T5 then T6; T1 then T2 and T4 in parallel; T8 after T2, T4, T6, T7; then T9, T10,
    T11 in order; T12 after T5.
  - App Swift: T13, then T1 (i18n order), then T2 and T4 in parallel; T3 after T2 and engine-T7; T6 after T13 and T1;
    T5a after T4; T5b after T6 and T5a; T7 after engine-T9; T8 after engine-T11; T9 after T7; T10 after server-T8a and
    T6; T11 after server-T10a and T6 (`CallPage.swift`); T12 after server-T10b and T3; T14 after engine-T8 and T2; T15
    after server-T14 and T11 (`TeamTab.swift`, `TeamCalls.swift`); T16 after T15, T3 and server-T5b. No two of them edit
    `en.json` or `uk.json` (app-T1 wrote the keys).
  - Graph: server chain T1 to T6 as listed; graph-T7 starts at once; T8 after T6 and T7; T10 after T2 and T7; T11a after T8; T11b last;
    T13 after T10.
  - Console: T1 after server-T2 (parallel with everything else); T2 then T3.
  - Legal: T1 any time; T2 after app-T13 has merged (`CHANGELOG.md`); both merge to the release branch only; T3 after
    every app pipeline of 2.5 (last owner of `en.json` and `uk.json`).
- **Cross-repo edges.** contract-T1 is what lets the engine (fake server) and the server (fake store) be built in
  parallel. Beyond it, these pipelines need server code that exists first (build order, not file overlap): engine-T9
  needs server-T5a; app-T10 needs server-T8a; app-T11 needs server-T10a; app-T12 needs server-T10b; app-T15 needs
  server-T14; app-T16 needs server-T5b; graph-T8 needs
  graph-T6 (server); graph-T10 needs graph-T2 (server); graph-T12b needs graph-T12a; PB-26-T9 needs server-T4 and
  T7a; PB-26-T11 needs server-T12. The first real end-to-end test (engine against the server) is a staging test
  (section 7.2, item 3).
- **Server pipelines on the team's own worktrees need ops-T2.** Until it merges, no server pipeline can be verified.
- Swift-only verification needs the Mac (RC 75 = "Swift not verified"); a pipeline that is Swift-only and could not be
  verified returns Needs client with that sentence, never a green claim.

## 4. PB-26 first: what can start now and what needs the order

PB-26 is marked Done in Notion but only its spec exists (task text). There is no off-server backup, no Storage Box
and no second-location bucket today (`backup.sh:28`: the hook is unset by the script's own header comment†). Decision 12
makes real backups a precondition of the switch release; "first" means first in the queue and first in production,
because no object may exist before its backup does.

**Stage A (needs no order and no SX3 code; it needs only the team tooling PB-122-ops-T2, without which no server
change can be verified; ops-T2 is S and starts on day one):**

| Task | Needs the order? | Notes |
|---|---|---|
| PB-26-T1 dump hardening, manifest, second recipient, age cap | no | deploy of the new `backup.sh` waits for the owner's OK to delete old `pre-*.dump` files (PB-26 12 step 9; question 6). The team lists them by name and date only |
| PB-26-T2 off-site step | no (tests use a local target) | goes live only through PB-26-T7 |
| PB-26-T3 health services | no | migration `0029` is the first of the chain |
| PB-26-T4 restore test, Postgres part | no (tests restore into the CI database) | first real run is PB-26-T8 |
| PB-26-T5 key fingerprint tool and runbook | no | the runbook states procedure only: places, openers and sheets live in a private runbook outside any repo. **No key value, hostname, address or key file path in any file** |
| PB-26-T6 rebuild drill tooling | no | the drill itself needs a throwaway Cloud server and `PN_HCLOUD_TOKEN` (question 3) |

**Needs the ordered resources:** PB-26-T7 (Storage Box live), PB-26-T8 (first real restore and alerts), PB-26-T11
(second-location bucket live, two restore tests, tamper drill). **Stage B code** (PB-26-T9, T10) needs the `objects`
table (server-T4, T7a) and can be written and tested against the fake store before the bucket exists. PB-26-T9 also needs
the capability facts of section 5 (checksum header, versioning, credential scoping) to choose between its two verify
paths; both paths are coded and the capability flag picks one.

**Two offline copies of the master key:** procedure only (PB-26-T5 and the owner's steps 4 and 5 of PB-26 12). The
sheets, the places and who may open them are the owner's; nothing about them is committed. Readability check every 6
months goes on the board as a recurring task.

## 5. Hetzner facts marked "verify" in the spec

**Result: none of them is verified.** In this step the web was not reachable: `curl` was denied by the sandbox, the
`WebSearch` permission was not granted, and the sub-agent that was asked to read the pages had no page fetch tool. Nothing
below is recalled from memory: no price, no plan name, no location list. Date of the attempt: 09.12.2026. A second attempt
(a bare `curl`, and an agent type that lists a page fetch tool) failed the same way: `curl` denied, no fetch tool,
`WebSearch` not granted. PB-122-ops-T1 reads them. The URLs are section indexes named in the spec and PB-26; the verifying task finds the exact sub-pages.

| # | Fact | Page to read | Date read | Result | If the answer is "no" the design does this |
|---|---|---|---|---|---|
| 1 | Object Storage locations usable for buckets (the spec assumes Falkenstein, Nuremberg, Helsinki) | https://www.hetzner.com/storage/object-storage/ and https://docs.hetzner.com/storage/object-storage/ | attempted 09.12.2026 | **not verified** | the second location is whatever differs from Helsinki; if none, question 2 returns to the owner |
| 2 | Base price model, included storage and traffic, extra TB stored, extra TB egress, ingress, traffic between locations, one base price per account or per bucket | same | attempted 09.12.2026 | **not verified**, no figure | spec 9.1 already gives both formulas; the cost line stays parameters until read; the owner's cap (question 4) cannot be sized without it |
| 3 | Object lock, and whether it must be chosen at bucket creation | docs index above | attempted 09.12.2026 | **not verified** | no lock: protection is the no-delete copy credential plus versioning plus the box snapshots; the tamper drill decides |
| 4 | Bucket versioning and lifecycle for noncurrent versions and delete markers | docs index above | attempted 09.12.2026 | **not verified** | no lifecycle: the deletion sweep deletes versions itself (spec 2.2) |
| 5 | Per-credential permissions (a key without delete, read-only keys, bucket-scoped keys) | docs index above | attempted 09.12.2026 | **not verified** | no scoping: PB-26 decision 2 option B (backup resources in a separate Hetzner project with its own credentials) or the Mac pulls the copy |
| 6 | Content checksum on upload (`x-amz-checksum-*`, Content-MD5) and ETag meaning for multipart | docs index above | attempted 09.12.2026 | **not verified** | no checksum header: confirm reads the object once in the background and hashes it (spec 3.1), already a coded path in server-T5a |
| 7 | Presigned PUT and GET, presigned multipart parts, limits (max object size, part size, part count) for multi-GB recordings | docs index above | attempted 09.12.2026 | **not verified** | no presigned parts: the Mac uploads through short-lived signed single parts the API issues one by one; recordings are chunked below the limit by the format (contract-T1) |
| 8 | Storage Box plans, price, locations, billing term, included traffic | https://www.hetzner.com/storage/storage-box/ and https://docs.hetzner.com/storage/storage-box/ | attempted 09.12.2026 | **not verified**, no figure, no plan name | the order step waits for this; question 1 is worded as a sizing rule |
| 9 | Storage Box access: SSH and rsync port, sub-accounts, directory limit, read-only option, snapshots (count, plan, whether a sub-account can delete them, counting against quota) | same | attempted 09.12.2026 | **not verified** | snapshots deletable by the sub-account: PB-26 decision 2 option B or C (the Mac pulls) |
| 10 | Cloud: price of the server in use and the 8 GB step, IPv4 | https://www.hetzner.com/cloud/ | attempted 09.12.2026 | **not verified**, no figure | cost formulas stay parameters |
| 11 | S3 API compatibility with presigned v4 and the region and endpoint names | docs index above | attempted 09.12.2026 | **not verified** | the settings are `PN_S3_ENDPOINT` and `PN_S3_REGION`, so a wrong guess is a configuration value, not a code change |

## 6. Questions for Bohdan

Product and purchase choices only. Everything technical was decided in section 1 and is not asked. Nothing here
reopens the 19 decisions or the answers of 09.12.

1. **Which Storage Box to order, and where.** Needed before PB-26-T7. I cannot name a plan or a price: the Hetzner pages
   were not readable (section 5), so any figure would be invented.
   - (a) The smallest plan that fits the sizing rule `size of one encrypted dump x 4 a day x 13 days + margin`,
     in Falkenstein. (b) The same in Nuremberg. (c) The same in Helsinki (not recommended: it is the location of the API
     server, so one site loss takes both copies).
   - **Recommendation:** (a), after PB-122-ops-T1 reads the plans and confirms Falkenstein offers Storage Box, and after
     the first week of dumps gives the real dump size (until then the size is not measured). You read the price on the
     order page and tell me the plan; I will not pick one from memory.
2. **Where the second-location bucket copy lives.** Spec 2.2 says Falkenstein or Nuremberg.
   - (a) Nuremberg, so that the API server (Helsinki), the Storage Box (Falkenstein) and the bucket copy (Nuremberg) are
     three different sites. (b) Falkenstein, together with the Storage Box. (c) Another provider (new subprocessor, PRIVACY
     change: not recommended now).
   - **Recommendation:** (a) if Object Storage is available there for your project; otherwise (b). PRIVACY says
     "backups in Germany", true for both (a) and (b), false for Helsinki.
3. **What the order needs from you.** Account access is yours: nobody on the team holds the Hetzner login. You (or you
   with me in a session) do the following in the Hetzner console and put each value into your secrets file
   under the names below; I need only the names to be present, never the values:
   Storage Box and sub-accounts with their SSH keys: `PN_BACKUP_TARGET`, `PN_BACKUP_SSH_KEY_FILE`,
   `PN_BACKUP_KNOWN_HOSTS`, `PN_STORAGEBOX_TEST_KEY_FILE`; the second age recipient (public part only):
   `PN_BACKUP_AGE_RECIPIENT_2`; buckets (production content and media, backup, staging) with the endpoint and region:
   `PN_S3_ENDPOINT`, `PN_S3_REGION`, `PN_S3_ACCESS_KEY`, `PN_S3_SECRET_KEY`, `PN_S3_BACKUP_ACCESS_KEY`,
   `PN_S3_BACKUP_SECRET_KEY`, `PN_S3_BACKUP_DELETE_ACCESS_KEY`, `PN_S3_BACKUP_DELETE_SECRET_KEY`,
   `PN_S3_RESTORE_ACCESS_KEY`, `PN_S3_RESTORE_SECRET_KEY`; the rebuild-drill token `PN_HCLOUD_TOKEN`. The `PN_S3_*` and
   `PN_STORAGEBOX_*` names are proposals (the spec and PB-26 use these); say if you prefer others.
   - Options: (a) you create everything and I wire names only; (b) I write you a click-by-click checklist per item first.
   - **Recommendation:** (b) first, then (a). Also decide the one detail that is yours, PB-26 decision 2 (what protects
     the copy; the breakdown does not settle it, section 1 item 11): whether the backup resources sit in
     the same Hetzner project as production or in a separate project with its own login (a lost server token then cannot
     reach the backups). Recommendation: a separate project if the facts (section 5, items 5 and 9) say credentials
     cannot be scoped; the same project otherwise.
4. **Monthly ceiling for the backup infrastructure.** Prices are unread, so I cannot propose a number.
   - (a) You set a cap once ops-T1 has read the prices; the order is placed only within it. (b) Order only the Storage Box
     now and decide the bucket copy when the server pipelines are closer to done.
   - **Recommendation:** (a), with the bucket copy sized against the quotas of spec 9.4. The bucket copy is a large share of
     the bill only with video for every call (spec 9.2).
5. **Where the key copies live, and whether two keys leave the Drive-synced secrets file.** Today the master key and the
   backup age identity sit in the synced secrets folder, one logical copy plus whatever the cloud sync holds
   (PB-26 section 1). Both are unrecoverable if lost: with the server as the source of truth they carry customer content.
   - (a) Keep them where they are and rely on 2FA plus two offline copies. (b) Move the master key and the age identity
     out of the synced folder into the Mac's local Keychain plus the two printed copies; box and bucket credentials stay in
     the secrets file. (c) Offline only, typed in for each test.
   - Also: who holds the second printed copy. (i) You, in two separate secured places. (ii) One copy with a trusted person
     or your lawyer, sealed.
   - **Recommendation:** (b) and (i) now; revisit (ii) at the first paying team, together with the DPA and lawyer review
     of decision 13. You also need a printer you trust and two physical places; tell me if you have neither.
6. **One-time deletion of old plain `pre-*.dump` files on the server.** They are plaintext, kept by count (10) and not by
   age, so some may be older than the 30 days PRIVACY promises. The new script deletes them on its first run. The team
   lists them by name and date for you first (repo rule: nothing is deleted without your OK).
   - (a) Approve after seeing the list. (b) Keep them aside until the first off-site copy exists. **Recommendation:** (a).
7. **Staging buckets.** Spec 8.5 tests on staging buckets with synthetic data. (a) Create `pn-staging-*` buckets in the
   same account with their own credentials (small cost, price unread). (b) Test only against the local S3 test double and
   skip real-bucket staging until the end. **Recommendation:** (a) for the multipart and checksum behavior, because the
   Hetzner facts of section 5 cannot be proven by a test double.
8. **PB-56 product choices** (each has a recommendation in PB-56; the repo does not record whether they were answered; if you
   already answered them in Notion, ignore this item). Until you answer, the graph pipelines build on the recommended
   default, which is cheap to change before release:
   - decision 1: the shared graph keeps a personal overlay, promotion by the project owner or organization admin (a);
   - decision 2: no stored topic summaries on the server in the first release (a);
   - decision 4: two members' calls of one meeting are grouped automatically when the calendar event id matches (b);
   - decision 8: hiding a call removes it from colleagues' results (a);
   - decision 11: an organization policy `graph_history_from_join`, off by default (c);
   - decision 12: a member removed from a project but still in the organization: their rows are hidden from the others (a).
   **Recommendation:** accept all six.

## 7. Order of the release

### 7.1 What must land before the switch release (decision 12, spec 8.1)

| Precondition | Closed by |
|---|---|
| 1 Postgres backups off the API server, 30 days | PB-26-T1, T2, T3, T5, T7 |
| 2 Bucket copy in a second location, `backup_verified_at` filled | PB-26-T9, T11 with server-T4, T7a |
| 3 Monthly restore test, objects included, twice in a row (one with a recording, one with a key from an offline sheet) | PB-26-T4, T8, T10, T11 |
| 4 Two offline copies of the master key, written procedure, one copy read back | PB-26-T5 and the owner's steps (question 5) |
| Rebuild drill within the 4-hour objective, tamper drill, every alert fired once | PB-26-T6, T8, T11 |
| Old-client handling already in users' hands | app-T13 shipped at least one app release earlier |
| All of server T1 to T14, engine T1 to T12, app T1 to T16, graph T1 to T12 (T13 may follow), console T1 to T3, legal T1 to T3; `sx3.missing()` is empty | their own gates; the PB-26 section 10 checklist is ticked by the owner on production, not by the builder |

DPA and lawyer review (decision 13) is a business step before the first **paying** team. It is not a build gate, and by
answer 7 the PRIVACY and TERMS texts carry no DPA or pilot-agreement wording.

### 7.2 What can ship before the switch, behind M1

1. **Now, in production, no flag:** PB-26 stage A (T1, T2, T3, T5, T6 merged; T7 live after the order). Backups come
   before any object exists. Stage A depends on ops-T2 only, on no SX3 pipeline.
2. **App release before the switch:** app-T13 only ("Update Pacenote" handling). Without it an old app shows "HTTP 426" and
   cannot be told apart from an outage (section 0.1).
3. **Server release, dark:** server T1 to T14, console T1 to T3, graph server tasks T1 to T6, T9 and T12a. Migrations
   only add tables and functions; the new routes answer "not enabled" until the platform setting `sx3_enabled` is turned
   on (the gate is built in server-T1; the controls are in console-T3). Staging first with the test double and the staging buckets; production only after PB-26-T7 is
   live and the bucket copy of PB-26-T11 exists. Quotas ship with their plan versions (server-T6, tested for the
   old-version hazard).
4. **App code, merged dark:** engine, app T1 to T16 and graph app tasks behind the `sx3` flag (default off). With the flag
   off the app behaves as today and the M1 regression guards run: CoreChecks and the G0 `sqlite` variant (spec 5.6).
   Nothing in PRIVACY, TERMS, README, docs or the app's promise strings changes before the switch, because they would be
   false: legal T1 to T3 wait on an integration branch.
5. **Not before the switch:** the minimum client version setting (turned on with the release), the first-start screen
   visible to users, any text change.

### 7.3 The switch release itself

Server first (already deployed dark), then the app release that turns the flag on with the legal texts, docs and
CHANGELOG, the first-start screen (M3 preselected for existing users, M2 for new accounts, nothing moves until the person
confirms) and the minimum client version. The owner's own first run is the release (spec 8.5); a dry run on a copy of the
owner's folders needs his OK.

**What the switch release does not carry:** the in-call part of decision 7b, the uncovered-question live fetch during a
call (spec 5.3). The server accepts `mode=live` (server-T10b), but the app-side fallback waits for the G4 spec (section 1
item 10, spec 5.6). In the switch release a call in M2 or M3 answers uncovered questions only from what the preparation
downloaded; the release note must not promise a live server lookup during the call.

### 7.4 After the switch

graph-T13 (backfill) if it is not ready; the G4 spec and its live fallback (spec 5.6 and decision 10 of section 1); PB-29
(PWA, postponed); the lawyer and DPA step before the first paying team; semantic search.

## 8. Risks of this plan and what was not checked

| Risk | Handling |
|---|---|
| Hetzner capabilities may differ from the spec (section 5) and break the verify paths | ops-T1 first; both paths are coded behind capability flags; the tamper drill decides |
| A new quota key closes at 0 for organizations pinned to old plan versions | server-T6 publishes versions and re-pins in one migration; first test is the old-version upload |
| An org cascade delete drops `objects` rows and strands bytes | server-T8a marks objects before the cascade; first test fails with a cascade alone |
| `cryptography` in the packaged core (size, license, Security) | Security review at engine-T3; the Swift-crypto fallback in section 1 |
| Shared files (i18n, CHANGELOG, `sx3.py`, `openapi.yaml`, `server-deploy.sh`, `health.py`) | one owner or a chain per file (section 3.1); app-T1 and server-T1 write the full key block and module list up front, so later pipelines do not touch them |
| Swift cannot be verified on this machine | `mac_build.py`; if the Mac is off, "Swift not verified" and the task waits |
| Server worktree has no gate | ops-T2 is a prerequisite of every server pipeline |
| Local server `main` differs from `origin/main` | each server pipeline re-reads its base; the build starts from the deployed tag |
| Sizes are estimates; a pipeline may pass 600 lines | the dev splits it in the task and says so in the card |
| Citations marked `†` | re-grepped by the build task before it edits |
| Not checked in this step | no tests, no builds, no Swift, no web, no production state, the server `.env`, the Notion board state of PB-26 and of the PB-56 decisions |
