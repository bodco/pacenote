# PB-26: Phase 0 backups (off-server Postgres backups, second-location bucket copy, restore tests, master key copies)

Status: spec only. No product code, no server change, no deploy (owner, 04.12.2026). Task PB-26 (Ops, "Server backup to a
Storage Box off the server"), extended by SX3 decision 12: before the switch release, Postgres backups off the API server,
a bucket copy in a second location, monthly restore tests including objects, two offline copies of the master key.

Sources read: server ADR section 12.3 and 4.1 (research/pacenote-server-adr-2026-11-14), the SX3 spec in this repo
(`research/pacenote-server-sot-spec-2026-11-25.md`, sections 2.2, 3.1, 8.1, 9), and the current server repo
`bodco/pacenote-server`: `scripts/backup.sh`, `scripts/restore_test.sh`, `scripts/restore_test_from_mac.py`,
`scripts/server-deploy.sh`, `scripts/systemd/pacenote-backup.*`, `compose.yaml`, `src/pacenote_server/health.py`.

**Not verified in this step.** No web access was available, so no price page and no Hetzner feature page was read. Every price
below is a named parameter, never a number. Every Hetzner capability marked **(verify)** must be confirmed by the owner's
ordering step (section 12) or by the build task before the design that depends on it is built. The list is in section 14.

Public repo rule: this document names no hostnames, addresses, user names or key file paths. Secrets appear by variable name only.

## 1. What exists today and what this spec changes

Today (server repo working tree as read in this step; git history was not read, so "today" means the files as found):

| Piece | State today |
|---|---|
| Nightly dump | `backup.sh`, timer 03:15 UTC (random delay up to 10 min): `pg_dump -Fc` piped to `age -r $PN_BACKUP_AGE_RECIPIENT`, file `pacenote-<UTC>.dump.age`, refuses files under 1 KB, local copies older than 30 days deleted |
| Off-server copy | Hook only: if `PN_BACKUP_TARGET` is set, `rsync --delete` mirrors the folder to a Storage Box over SSH port 23. By the script's own comment it is not set yet (decision 15.11.2026, reminder 15.12), so **no copy leaves the server today**; the server `.env` itself was not read |
| Private key | One age identity, kept in the owner's secrets folder (per the `backup.sh` header comment; the ADR describes that folder as cloud-synced); the server cannot read its own backups. One logical copy (plus whatever the cloud sync holds). Called "the only copy" in `restore_test_from_mac.py` |
| Restore test | `restore_test_from_mac.py`: streams the newest **local** dump from the server to the Mac, decrypts it, streams the plain dump into a throwaway Postgres container **on the API server** (`--network none`), prints "restored N users, N orgs, N calls" next to the live counts. Manual, not scheduled |
| Marker and alert | `last-ok` timestamp file in the backup folder; the 15-minute health job (`health.py`, service `backup`) turns its age into ok, warning or alarm and posts to the Slack webhook (`PN_HEALTH_SLACK_WEBHOOK`) |
| Pre-migration dump | `server-deploy.sh:60-62` writes a **plain** `pre-<tag>.dump` (mode 600) on the server disk and keeps the newest 10 **by count, with no age limit**. With rare releases a dump can stay for months, so today the "removed from backups within 30 days" promise (ADR 12.1, PRIVACY) can be exceeded |
| Objects | None. The server has no bucket yet; SX3 adds `pn-prod-content`, `pn-prod-media`, `pn-prod-backup` |
| `PN_MASTER_KEY` | In the server `.env` and in the owner's secrets file. No offline copy. ADR risk table: loss = loss of all content on the server |

What is wrong for the switch release, in order of severity:

1. A lost or wiped server takes every backup with it. A compromised server could also wipe an off-site mirror, because the
   current hook uses `rsync --delete` with a key the server holds.
2. The restore test reads the server's own folder, runs on the production host, compares counts with a live database that has
   moved on, and never touches an object or a decrypted field.
3. One copy of the age identity; no offline copy of the master key (only the server `.env` and the owner's secrets file). In the SX3 world (server is the single source of truth) losing
   either one is unrecoverable loss of customer content, and the ADR's old mitigation ("the data still lives on the Macs")
   no longer holds in mode M2.
4. Nothing protects the objects at all.
5. Plaintext pre-migration dumps are kept by count only, so they can outlive the 30-day deletion promise (section 6).

The spec is split in two stages so the first one does not wait for SX3 build:

- **Stage A (can start now, independent of SX3):** 29-day age prune of nightly and `pre-*.dump` files on the server,
  off-server dump copy, immutability, manifest, second age recipient, key copies, monitoring, restore test of Postgres only,
  rebuild drill.
- **Stage B (with the SX3 build, before the switch release):** bucket copy in the second location (already designed in SX3
  2.2, referenced here, not redesigned), restore test extended with objects.

The release gate is the checklist in section 10.

## 2. What is backed up

| Item | Backed up? | Where | How | Note |
|---|---|---|---|---|
| Postgres database `pacenote` (all tables and RLS policies; the roles are not in the dump, see the next row) | yes | Storage Box (dumps) | `pg_dump -Fc` + age | Holds wrapped per-person keys (DEK), `objects` index, graph and full-text index (SX3 5.1), audit |
| Postgres roles `pn_owner`, `pn_api` | no, rebuilt | repo `scripts/init-roles.sh` | recreated on a new server; `restore_test.sh` already does this | passwords come from the secrets file |
| Bucket `pn-prod-content` (text, archives, project files) | yes (stage B) | `pn-prod-backup`, second location | nightly incremental copy, SX3 2.2 | objects are already ciphertext (app-side AES-256-GCM) |
| Bucket `pn-prod-media` (recordings) | yes (stage B) | `pn-prod-backup`, second location | same | largest volume; retention per organization (90 days default) |
| `PN_MASTER_KEY` | yes | two offline copies + owner's secrets file (see decision 4) | section 5 | without it every dump and object is unreadable |
| age private identity (backup key) | yes | two offline copies + owner's secrets folder (Drive-synced, see decision 4) | section 5 | without it no dump is readable |
| Server `.env` | no, rebuilt | owner's secrets file holds each value by variable name | restored by hand at rebuild | the rebuild drill proves the list is complete |
| Docker images, code | no, rebuilt | git tag + `deploy_from_mac.py <tag>` | | |
| Caddy data, Cloudflare origin certificate, DNS, Cloudflare and Hetzner settings | no | Cloudflare and Hetzner consoles | rebuilt by hand per the ADR section 20 | out of scope; the rebuild drill lists the steps |
| `pre-<tag>.dump` on the server disk (written before each migration) | yes, a backup in the sense of the deletion promise | local only, never copied off the server | `pg_dump -Fc`, plaintext today; age-encrypted after Stage A (decision 10) | holds the same personal data and wrapped DEKs as the nightly dump, so it falls under the 30-day ceiling of section 6 (age cap is a Stage A requirement, not an option) |
| Staging (`pn-staging-*`, staging database) | no | | | never real data |
| Server logs | no | | 14-day retention | contain no content |
| Paid Hetzner server snapshots | off (owner decision 14.11) | | | decision 12 asks whether to revisit |

**Recovery objectives (proposed, decision 3):**

| | Today | Stage A target |
|---|---|---|
| RPO, database | up to 24 h (nightly), and only if the server survives | up to 6 h with a dump every 6 h (decision 3 offers nightly and WAL) |
| RPO, objects | n/a | objects are written once and never overwritten (SX3 2.2); the copy job lags by at most one night. Lost objects are those uploaded after the last copy run |
| RTO, server lost, buckets intact | undefined | 4 h to a working API on a new server (proven by the drill, section 8) |
| RTO, bucket lost | n/a | hours to days depending on volume (about 3.5 TB at steady state for 50 users filming every call, half of the 7.1 TB total of SX3 9.2); copy back from `pn-prod-backup` at the speed of the network (not measured, verify in the drill with a small project) |

A database restored from a dump older than the objects it indexes leaves **orphan objects** (bytes in a bucket with no
`objects` row, so no key to unwrap them). After a restore the clients must re-confirm objects they still hold locally
(Macs keep a local original until `verified_at`, SX3 8.3). This is a dependency on the SX3 build, listed as V6 in section 14.

## 3. Where (locations and accounts)

Principle: a copy must survive (a) loss of the API server, (b) loss of its Hetzner location (Helsinki), (c) a compromised
server or a compromised server credential, (d) an operator mistake. Not covered: loss of the whole Hetzner account
(see decision 2).

| Data | Primary | Second copy | Immutability layer |
|---|---|---|---|
| Postgres dumps | server disk (under 30 days: 29-day prune every 6 h, section 6) | **Hetzner Storage Box** in Falkenstein or Nuremberg, not Helsinki (recommended, decision 1) | daily Storage Box snapshots, made and deleted only with the Hetzner account (console or API), never by the server's SSH sub-account **(verify: Storage Box snapshots, sub-accounts and their rights)** |
| Objects | `pn-prod-content`, `pn-prod-media` (Helsinki) | `pn-prod-backup` (Falkenstein or Nuremberg), SX3 2.2 | copy credential without delete, delete-only credential used only by the deletion sweep, versioning, object lock if available (all **verify**) |

Why Storage Box for the dumps and not the bucket (recommendation, decision 1): the dumps and the objects then sit on two
different products, so a bucket-side mistake (lifecycle rule, credential, versioning off) cannot empty both. The SX3 table
in 2.2 lists the dump in `pn-prod-backup` too; if decision 1 is accepted, that row changes to "bucket copy only" and the
dump moves here. The alternative (dump into `pn-prod-backup`) is cheaper to operate (one target) and is option B of decision 1.

**Replacing `rsync --delete`.** The mirror with `--delete` is replaced by: upload new files (no mirror delete), then prune
the live folder of dumps older than 13 days **with the same upload sub-account** (a Storage Box sub-account is limited to a
directory, not to "write but not delete", V1). So the server **can** delete live files on the box; the protection is the
snapshots, which the sub-account cannot touch. The real guarantee is therefore: a wiped or malicious server can destroy the
live folder, but every dump that existed at the last daily snapshot survives for 14 days. Dumps made after the last snapshot
and before an attack (up to about a day) are not protected. That residual loss is accepted under decision 2; if it is not,
use option C there (the Mac pulls from the server and the server holds no write credential to the second location). If
snapshots cannot be protected from the sub-account (V1), option C or B applies instead.

**Connection.** SSH key pair per purpose: a server upload key (variable `PN_BACKUP_SSH_KEY_FILE`, file mode 600 on the server,
pinned host key via `PN_BACKUP_KNOWN_HOSTS`), and a separate key for the restore test on the owner's Mac (reads dumps,
reads dumps and uploads the `restore-test-ok` marker; like any sub-account it is limited to its directory, not to read-only
rights, so it can also write and delete there, V1). The destination stays in `PN_BACKUP_TARGET` (existing variable).

## 4. Encryption

**Dumps.** age (X25519) to **two recipients**: `PN_BACKUP_AGE_RECIPIENT` (existing, identity A) and a new
`PN_BACKUP_AGE_RECIPIENT_2` (identity B, offline only, never on a computer in daily use). Either identity alone opens every
dump, so one lost identity does not lose all backups. The server holds only public keys. A dump still contains plaintext
metadata (ids, times, organization structure, `objects` rows), so the dump is sensitive on its own and stays encrypted
everywhere it is stored, including on the server disk (decision 10 for the pre-migration dump, which also gets the 30-day
age cap of section 6).

**Content fields inside the dump** are `[enc]` (AES-256-GCM with each person's DEK, the DEK wrapped by `PN_MASTER_KEY`, ADR
section 11). `PN_MASTER_KEY` is **not** in the database and not in the dump, so reading content from a stolen dump needs both
the age identity and the master key. The restore test checks both ends (section 7).

**Objects.** The Mac encrypts each object with its own data key before upload (SX3 3.1); the key is wrapped and stored in
`objects.wrapped_key`. The bucket and its copy hold ciphertext only, so the copy job needs no extra encryption and the second
location sees nothing readable. Provider-side encryption is not assumed (**verify**, and not needed for the design).

**Who holds what:**

| Secret | Daily-use holder | Offline copies | Needed for |
|---|---|---|---|
| age identity A | owner's secrets folder (Drive-synced, used from the Mac for the restore test; decision 4) | copy 1, copy 2 | decrypt dumps |
| age identity B | nobody (offline only) | copy 1, copy 2 | decrypt dumps if A is lost |
| `PN_MASTER_KEY` | server `.env`; owner's Mac for the restore test | copy 1, copy 2 | unwrap DEKs: read any content |
| Storage Box and bucket credentials | server `.env` (write side), owner's Mac (read side) | none (re-issued in the Hetzner console) | access to the copies |
| Hetzner account | owner, 2FA | recovery codes in the owner's password manager | everything |

The two copies of each secret are in different physical places (section 5). No person other than the owner holds a usable
key unless decision 5 says so.

## 5. Master key and age identity: the two offline copies

SX3 8.1 item 4 and ADR risk table: "two copies outside the server (secrets file and offline), a rotation procedure".

**Format.** Each copy is a printed sheet (the key as text plus a QR code, the key's SHA-256 fingerprint, the variable name, the
date, the version number), sealed in a tamper-evident envelope, one sheet per secret (`PN_MASTER_KEY`, identity A, identity
B). No digital copy outside the places in section 4. Printing happens on a trusted printer; the clipboard history is cleared.

**Places (recommendation, decision 5).** Two different physical locations, each a locked, fire-resistant place under the
owner's control, in different buildings. Neither in a cloud drive, a photo library or a chat. The actual places and who may
open them are written only in the private runbook, never in this repo.

**Written recovery procedure** (a separate private runbook, not in this public repo; this spec fixes its contents):

1. Where each sealed copy is, who may open it, how to prove access.
2. How to type or scan a key into the Mac without logging it (no shell history, no screen sharing, no cloud clipboard).
3. Check the typed key against the fingerprint on the sheet before use.
4. Restore steps (section 8), in order, with expected output.
5. What to do after opening a copy (re-seal and record, or generate a new generation of the key if exposed).
6. Master key rotation: re-wrap all DEKs (ADR 11, no re-encryption of data); a new generation gets new sheets, the old sheets are kept 30 days (the oldest dump) and then destroyed.

**Readability check.** Every 6 months, in turn: the owner scans or types one copy's key into the Mac, compares its fingerprint
with the one recorded in the runbook, and compares the fingerprint of the key in the server `.env` (via the fingerprint line
printed by a one-line command, not the key). Then the copy is re-sealed. Once a year both copies are checked, once a year
the second location is visited. The date goes on the board.

**Today's gap.** `restore_test_from_mac.py` calls the age identity "the only copy"; the `backup.sh` header comment and ADR 12.3
place it in the owner's secrets folder, which the ADR describes as cloud-synced. So it is one logical copy that
also sits in a cloud sync.
Phase 0 closes the gap with identity B and the two sheets. Whether keys may stay in a Drive-synced folder at all is decision 4.

## 6. Schedule and retention

| Job | When | What | Keeps |
|---|---|---|---|
| Dump to local disk | every 6 h at 03:15, 09:15, 15:15, 21:15 UTC (recommended, decision 3; today only 03:15) | `backup.sh`: dump, age, size check, manifest; prune by minutes, not days (`-mmin +41760`, 29 days), on every run | under 30 days on the server, thinned: all dumps for 3 days, then one per day, so the count stays near 30 and the 40 GB disk is not filled (a free-space guard stops the job below 15 % free and alarms) |
| Pre-migration dump prune | every `backup.sh` run (every 6 h) **and** every deploy | delete `pre-*.dump` (and `pre-*.dump.age`) older than 29 days (`-mmin +41760`), in addition to the existing keep-10 rule | under 30 days, at most 10 files |
| Upload to Storage Box | same run, after the local file is complete | upload the `.dump.age` and its `.manifest.json`, prune live files older than 13 days (same sub-account, section 3), then write `offsite-ok` | live folder on the box 13 days |
| Box snapshots | daily | Hetzner-side snapshot of the box | 14 snapshots |
| Bucket copy (stage B) | nightly | SX3 2.2 copy job, sets `backup_verified_at` | current objects as long as they live; noncurrent versions and delete markers 28 days |
| Deletion sweep (stage B) | nightly | SX3 3.1 | removes deleted objects from all three buckets |
| Restore test, monthly | 1st week of each month | section 7 | report kept 12 months |
| Rebuild drill | every 6 months and before the switch release | section 8 | report kept 24 months |
| Key readability check | every 6 months | section 5 | |

**Retention vs the deletion promise.** PRIVACY says deleted data leaves backups within 30 days, and a person's DEK is
destroyed at once but stays wrapped in dumps (SX3 3.1). A dump must therefore be gone from every place **30 days after it was
made**, in all four places that hold a dump:

- **Server disk, nightly dumps:** today `backup.sh` uses `find -mtime +30` once a day, which deletes a file only when it is at
  least 31 full days old and then waits for the next run, so a dump can live about 32 days. Stage A prunes with
  `-mmin +41760` (29 days) on every 6-hourly run: worst case 29 days 6 h.
- **Server disk, pre-migration dumps (`pre-*.dump`):** today kept by count (10) with no age limit. Stage A adds the same
  29-day age prune, run from `backup.sh` (so it fires even when there is no release for months) and from `server-deploy.sh`:
  worst case 29 days 6 h. The keep-10 rule stays as an extra cap.
- **Box live folder:** pruned at 13 days on every 6-hourly upload run: a file leaves the live folder by 13 days 6 h.
- **Box snapshots:** daily, kept 14. The last snapshot that can hold a dump is taken before the live prune removes it, so
  by 13 days 6 h after the dump; it is kept 14 days: worst case 27 days 6 h plus Hetzner's expiry lag, which leaves about
  2 days of margin. **Verify** the snapshot timing and expiry lag in V1.

Never raise one of these numbers without revisiting the others (decision 9). The same 30-day ceiling applies to noncurrent
bucket versions (28 days).

**Manifest.** Next to each dump `backup.sh` writes `pacenote-<UTC>.manifest.json`, plain (no content, no names): dump file
name, byte size, SHA-256 of the **encrypted** file, dump time, schema version (Alembic head), row counts of the main
tables (`users`, `organizations`, `calls`, `call_summaries`, `decisions`, `tasks`; plus `objects` and the largest
`objects.created_at` once that table exists, stage B: it comes with SX3 and is not in the server migrations today).
The counts are taken in the same snapshot as the dump (the dump uses an exported snapshot, so the numbers match exactly, not
approximately). The manifest is what the restore test compares against: **never against the live database**, which has moved on.

## 7. Monthly restore test

Purpose: prove that a backup can be read, restored and used by someone who has only the offline material, without trusting the
API server. A backup never restored is not a backup (ADR 12.3).

**Where it runs (recommendation, decision 7).** On the owner's Mac with Docker (throwaway Postgres, no network), reading
from the **second location** (Storage Box and `pn-prod-backup`), never from the server. The keys never leave the Mac. The
production API server takes no part, so the test also works while the server is dead. It replaces the current server-side
`restore_test.sh` flow for the monthly run; the old script stays for the post-backup smoke check (`--backup-now`).

**Script outline** (build task; a script `restore_test_full` in the server repo, name proposed, not written here):

```
inputs:   latest dump on the box (default) or a chosen one, N object samples (default 20), size cap (default 10 GB)
secrets:  age identity A (Mac), PN_MASTER_KEY (Mac), box read key, bucket read credential (all by variable name, never printed)

1. list the box: newest dump + manifest; also pick one dump from the oldest snapshot (proves the snapshot layer)
2. download dump + manifest; verify SHA-256 of the encrypted file against the manifest   -> FAIL "corrupt or tampered"
3. age -d with identity A; every 6 months also with identity B
4. pg_restore into a throwaway pgvector/pgvector:0.8.0-pg17 container, --network none, roles created like restore_test.sh,
   --exit-on-error                                                                       -> FAIL "dump does not restore"
5. compare counts with the manifest (exact match, per table); schema head equals manifest   -> FAIL "counts differ"
6. field check: pick 3 rows with [enc] fields (a title, a summary body, a participant), unwrap the DEK with PN_MASTER_KEY,
   AES-256-GCM decrypt; plaintext must be valid UTF-8 and, for JSON fields, parse   -> FAIL "master key does not open data"
7. object sample (stage B): from the restored `objects` table choose N rows with deleted_at null and backup_verified_at not null:
   at least 5 recordings (media), at least 10 content objects, the 3 newest, the oldest. For each: GET from pn-prod-backup,
   SHA-256 of the bytes equals `sha256_cipher` of the row, size equals `bytes`           -> FAIL "object missing or damaged"
   Decrypt 2 objects with their unwrapped keys; the plaintext starts with the expected container header.
8. integrity both ways (stage B):
   rows -> objects: every row with backup_verified_at older than 36 h before the dump has an object in pn-prod-backup
   objects -> rows: list pn-prod-backup; objects older than the dump time with no live row are "leftovers"
   (SX3 2.2: must be zero after the sweep; report the count, WARN above 0, FAIL above 1 % of objects)
9. tear down the container, delete the plain dump, the plain object bytes and the temp folder (shred not needed on an encrypted Mac volume)
10. write the report: one line + a JSON file, and upload the success marker `restore-test-ok` to the box status folder
```

**Success check.** All of the following, in one run:

- dump decrypts, restores without an error, counts match the manifest exactly;
- at least 3 `[enc]` fields decrypt with the master key from the owner's Mac, and (every 6 months, with the key check of section 5) with the key typed
  from an offline copy, which also proves the sheet is correct;
- all sampled objects exist in the second location and match their checksums (stage B); recordings included;
- no row without an object, leftovers within the rule above.

The report line reads like this: `restore test 2026-xx-xx: dump of <UTC> restored, 12 users, 3 orgs, 410 calls, 2310 objects
(manifest match; the objects count appears from stage B); 20 objects sampled, 20 checksums ok, 3 fields decrypted; rows without object 0, leftovers 0; duration 11 min`.
This is the "restored N calls" report required by ADR 12.3.

**Failure handling.** Any FAIL: the report goes to Slack at once with the failing step, the board gets a P1 task under the
Ops feature, and the next regular dump is treated as unproven until a re-test passes. A restore test is repeated the day
after any change to `backup.sh`, to the bucket layout or to the key handling.

**Cost of the test.** Egress of the sampled bytes (sample cap 10 GB; Hetzner traffic between locations and out of Object
Storage is a parameter, **verify**, V2 in section 14) and the owner's time (about 20 minutes with the script). If it runs on a
temporary server instead (decision 7 option B), add the server hours, which are a parameter too.

## 8. Rebuild drill (full recovery rehearsal)

Not the same as the monthly test: it proves that the **whole service** returns, including `.env`, roles, migrations and the
bucket switch. Every 6 months and once before the switch release.

1. Create a throwaway Hetzner Cloud server in the same project and a different location, from the cloud-init used for production (ADR section 20). Token for creating it is `PN_HCLOUD_TOKEN` in the owner's secrets file (a project token with the minimum rights), read at run time.
2. Deploy the release tag with `deploy_from_mac.py` against the new host. The script has the production host and its pinned host key as constants, so a build task adds a `--host` option (and a pinned key for it) before the first drill.
3. Build `.env` from the owner's secrets file by variable name only; any missing variable is a finding.
4. Restore the newest dump from the box (the Mac streams it, as `restore_test_from_mac.py` does) **with owners and grants kept** (the throwaway test in section 7 uses `--no-owner` like `restore_test.sh`, a real restore must not), run migrations, start the API on a test hostname, call `/healthz` and the console. **Isolation check:** log in as a test user of organization A and confirm the API role cannot read a row of organization B (RLS with `FORCE` survived the restore, ADR section 7).
5. Point the test API at `pn-prod-backup` read-only (a drill setting) and download one recording and one text object through the API as a test user: proves that keys, rows and objects belong together.
6. Record the elapsed time against the RTO of section 2, destroy the server, clear the test hostname.

The master key is given to the temporary server at run time, only for this drill; the server is destroyed in the same session.
If the drill finds an expired credential, a missing variable or a step not written down, the runbook is fixed before the
drill counts as passed.

**Tamper drill (once at setup, and after any change of credentials).** From the production server's own upload credential:
delete a dump on the box and, in stage B, try to delete an object in `pn-prod-backup` with the copy credential.
Use a dump **older than the last snapshot** (a dump newer than it is unprotected by design, section 3). Expected: the box snapshot still has the dump; the bucket refuses the delete or object lock keeps the version. If any
delete succeeds without a recoverable copy, stop and go back to decision 2.

## 9. Monitoring and alerts

Alerts go to the existing Slack webhook (`PN_HEALTH_SLACK_WEBHOOK`) and the console health summary that `health.py` already
feeds; an email alert is not part of today's job and is not assumed. Because a dead server cannot report on itself, the monthly test (runs on the Mac) and the existing GitHub Actions
`uptime` check carry their own alert path.

| Signal | Source | Warning | Alarm |
|---|---|---|---|
| Local dump age | `last-ok` marker (exists, health service `backup`). Today `health.py` uses 26 h / 50 h (`BACKUP_OK_HOURS`, `BACKUP_WARN_HOURS`); proposed with 6-hourly dumps: | over 8 h | over 26 h |
| Pre-migration dump age | health job: oldest `pre-*.dump*` in `/opt/pacenote/backups` | over 29 days 12 h (the 6-hourly prune missed a run) | over 30 days (the deletion promise is broken) |
| **Off-site** copy age | new `offsite-ok` marker written only after the box upload succeeded; health job reads it like `last-ok` | over 8 h | over 26 h |
| Dump size anomaly | `backup.sh` compares with the median of the last 7 dumps | under 50 % or over 300 % | under 1 KB (exists, run fails) |
| Box free space | upload step prints the free space (`df` over SSH) | over 80 % used | over 90 % |
| Bucket copy lag (stage B) | health job: oldest `objects` row with `backup_verified_at` null and `created_at` older than 36 h; count | any row older than 36 h | any older than 72 h |
| Box snapshot present | the Mac test lists the snapshot area (**verify**: the box exposes it to SSH) | | no snapshot in 36 h |
| Restore test age | marker `restore-test-ok` uploaded by the Mac test to the box status folder; `backup.sh` pulls it to `/opt/pacenote/backups`, health reads it | over 35 days | over 45 days |
| Restore test result | the Mac test posts its own report to Slack | a WARN line | a FAIL line |
| Key readability check due | board task, every 6 months | | overdue 30 days |
| Server down | GitHub Actions `uptime`, every 15 minutes (exists) | | on failure |

Build tasks: extend `health.py` with the services `offsite` and `restore` (same ok, warning, alarm model as `backup`), and
bucket lag in stage B. Thresholds are constants next to `BACKUP_OK_HOURS`. A human backstop: a recurring monthly board task
"Run the restore test" so the alarm is not the only reminder.

## 10. Release gate (what must be true before the switch release ships)

Checked by the owner on the production server, not by the builder alone:

- [ ] Dumps reach the Storage Box in the second location; `offsite-ok` is fresh (section 9).
- [ ] Tamper drill passed (section 8).
- [ ] Second age recipient configured; both identities tested against one dump.
- [ ] Two sealed offline copies each of `PN_MASTER_KEY`, identity A, identity B; written recovery procedure exists; one copy read back and its fingerprint matched.
- [ ] Bucket copy `pn-prod-backup` in the second location, `backup_verified_at` filled for all objects older than a night (stage B).
- [ ] Monthly restore test passed twice in a row, once with a real recording sampled (stage B) and once with the key from an offline copy.
- [ ] Rebuild drill passed within the RTO.
- [ ] Alerts fire: each alert of section 9 was triggered once on purpose (stale marker, fake lag) and reached Slack.
- [ ] No dump of any kind (nightly or `pre-*.dump`) older than 30 days on the server, on the box or in a box snapshot; the age prune of section 6 is in `backup.sh` and `server-deploy.sh`.
- [ ] PRIVACY text says backups are kept up to 30 days (it does today, ADR 12.1); nothing in this spec lengthens it.

## 11. Cost

No figure is stated: prices were not read in this step. Parameters (each written down with the date it was read, from the
Hetzner price pages, at ordering):

| Parameter | Meaning |
|---|---|
| `P_sb` | Storage Box, monthly, the smallest plan whose size covers `V_dump x (4 per day x 13 days) + margin`. ADR estimated EUR 3-4 (never checked; the ADR's own sources report Hetzner price changes in 2026, so re-check) |
| `V_dump` | size of one encrypted dump: **not measured**, the first week of Stage A records it. At 5 to 50 users with text in `[enc]` fields it is expected to be small compared with the box, but the graph and full-text index (SX3 5.1) can make it grow |
| `P_snap` | Storage Box snapshots: included or charged per snapshot (**verify**) |
| Bucket copy | `P_base`, `T_inc`, `P_tb` of SX3 9.1. The copy holds `TB_c + TB_m`, half of the "stored in total" column of SX3 9.2: about 0.03 TB for 5 users with sound only, about 0.35 TB for 5 users with video, about 3.5 TB for 50 users filming every call (volumes from the SX3 estimates, not prices) |
| Traffic | cost of the nightly copy between locations, and of restore tests (sample cap 10 GB per month): **verify** in the ordering step; the SX3 task asks for the same |
| Drill | temporary server hours twice a year: server price per hour times a few hours |
| Owner's time | monthly test 20 min, 6-monthly drill and key check a few hours |

Decision 11 asks the owner to set a monthly ceiling for this line once the build task has filled the parameters. If the bucket
copy is a large share of the storage bill, that is an input to the quota numbers of SX3 9.4, not a reason to skip the copy.

## 12. Owner's manual steps

Nothing here is done by the team. Secrets are named, not shown.

1. **Order the Storage Box** in Falkenstein or Nuremberg (not Helsinki), smallest plan that fits section 11, SSH enabled, WebDAV and SMB off. Read and write down the price and the term (monthly cancellation: **verify**).
2. Create **a sub-account for the server** (limited to one directory, SSH only; it uploads dumps and prunes the live folder after 13 days, section 3) and a **second sub-account** for the Mac test (it reads dumps and uploads the `restore-test-ok` marker into a `status/` folder; like the first one it is limited to a directory, not to read-only rights; both sub-accounts must see the same directory so the server's nightly job can read the marker, **verify** that sub-accounts and a shared directory root exist, V1). Enable the daily snapshot plan, keep 14 (**verify** the limit of snapshots on the plan).
3. Generate the two SSH key pairs **on the Mac**; install the public keys on the sub-accounts; put the upload private key on the server as a mode-600 file and set `PN_BACKUP_SSH_KEY_FILE`, `PN_BACKUP_KNOWN_HOSTS`, `PN_BACKUP_TARGET` in the server `.env`. The Mac test key stays on the Mac (file variable `PN_STORAGEBOX_TEST_KEY_FILE`, proposed name, see decision 4 for where it lives).
4. **Generate age identity B** on an offline or trusted machine; print it (section 5); put only the public part into `PN_BACKUP_AGE_RECIPIENT_2` on the server and in the secrets file.
5. **Print and seal** the sheets for `PN_MASTER_KEY`, identity A and identity B; place copy 1 and copy 2 (decision 5).
6. In the Hetzner console create the bucket `pn-prod-backup` in the second location with versioning (and object lock if available, which must be chosen **at creation**: verify), then the three credentials of SX3 2.2: `PN_S3_BACKUP_ACCESS_KEY` (copy: put, list, head, get), `PN_S3_BACKUP_DELETE_ACCESS_KEY` (delete only, for the sweep), and a read credential for the Mac test (`PN_S3_RESTORE_ACCESS_KEY`, proposed name). Matching `_SECRET_KEY` variables. **Verify** that Hetzner can scope credentials per permission; if not, decision 2 applies. Stage B only.
7. Create the project token `PN_HCLOUD_TOKEN` with minimum rights for the drill, stored only in the secrets file.
8. Add recurring board tasks: monthly restore test, 6-monthly key readability check and rebuild drill.
9. **Approve the one-time deletion** of `pre-*.dump` files already older than 30 days on the server (they exist today if
   releases were rare). The team lists them by name and date only; deleting them needs the owner's OK (repo rule). The new `backup.sh` with the age prune is deployed only after this OK,
   because its first run deletes them.
10. Review and approve each stage's checklist in section 10 on the production server.

## 13. Rollback

Phase 0 is additive and reversible without touching product behavior.

- **Off-site copy:** unset `PN_BACKUP_TARGET`; the job returns to today's local-only behavior. Cancel the box when its last dump is older than 30 days (nothing older is kept, so nothing lingers beyond the deletion promise). The age prune of nightly and `pre-*.dump` files on the server is **not** rolled back with the rest: it is what keeps the server inside the promise.
- **Dump frequency, manifest, second recipient:** all backwards compatible. Old dumps stay readable with identity A. Removing recipient B only affects future dumps.
- **Health services `offsite` and `restore`:** removing them leaves `backup` as today.
- **Bucket copy (stage B):** set the copy job off; objects stay in the primary buckets; `backup_verified_at` stays null and SX3's local-delete rule is unaffected because it depends on `verified_at`, not on the copy.
- **Key sheets:** nothing to roll back. Opening a copy is recorded; re-seal or re-issue.
- **A bad change to `backup.sh`:** the previous version is in the release tag; `deploy_from_mac.py --rollback`. The restore test is repeated the next day (section 7).
- If the bucket cannot be made immutable at an acceptable cost, the release gate is not met and the switch release does not ship; that is the intended brake, not a failure to roll back.

## 14. Open items to verify (all Hetzner facts and one dependency)

| # | Item | Needed by |
|---|---|---|
| V1 | Storage Box: sub-accounts, directory limit, SSH/rsync on port 23, snapshots, their maximum count, retention by count or by days and the lag before an expired snapshot is removed (section 6 needs at most about 2 days), whether snapshots count against the box quota, whether a sub-account can delete them | stage A, ordering |
| V2 | Storage Box and Object Storage prices, included traffic, price once or per bucket, traffic charges between locations | decision 11 |
| V3 | Object Storage: per-credential permissions, object lock (must it be set at bucket creation), versioning, lifecycle for noncurrent versions, checksum headers | stage B (SX3 2.2 already lists them) |
| V4 | Whether Hetzner's Storage Box in Falkenstein or Nuremberg and Object Storage in the other location are both available in the owner's project | ordering |
| V5 | Real size of a dump at the first users | week 1 of stage A |
| V6 | After a database restore from a dump older than the objects, how clients re-confirm objects (SX3 8.3). Needs a line in the SX3 build task | stage B |

## 15. Decisions for Bohdan

Each decision: the question, why it arises, options, recommendation. Decisions 1 to 5 and 11 block the order step; the rest
can be answered while Stage A is built.

**1. Where do the Postgres dumps go: a Storage Box or the bucket?**
Why: ADR 12.3 says a Storage Box or object storage in the EU; SX3 2.2 puts the dump in `pn-prod-backup`. Both cannot be right.
Options: (A) Storage Box in another location, the bucket holds only the object copy; (B) `pn-prod-backup` holds both, one target to operate; (C) both, dumps in two places.
Recommendation: A. Two products means one mistake or credential problem cannot empty both. (C) later if the budget allows. If A, the SX3 table row of 2.2 changes.

**2. What stops a compromised server or credential from deleting the off-site copy?**
Why: the current hook is `rsync --delete` with a server-held key; Hetzner may not scope bucket credentials per permission (V3) and Storage Box snapshots may be deletable by the sub-account (V1).
Options: (A) Storage Box snapshots + sub-account, bucket with scoped credentials and object lock, same Hetzner project; (B) as A but the backup resources in a **separate Hetzner project** with its own account credentials (a lost server token cannot reach it); (C) the Mac pulls the copy from the server (the server holds no write credential to the second location); (D) a second EU provider (new subprocessor, DPA, PRIVACY change).
Recommendation: A if the verify items pass, otherwise B; C only for the dumps if even B fails. D not in phase 0. The tamper drill (section 8) decides.

**3. How much data may be lost (RPO), and how often is the database dumped?**
Why: in SX3 mode M2 the server is the only copy; a nightly dump means up to a day of calls and rows lost, plus orphan objects after a restore.
Options: (A) nightly as today; (B) every 6 hours; (C) continuous WAL archiving to the second location (RPO minutes, more moving parts: restore order, archive checks).
Recommendation: B for Stage A. Revisit C when the database is large enough that dumps take long or the owner will not accept 6 hours. RTO target 4 hours.

**4. May the master key and the age identity stay in the Drive-synced secrets folder?**
Why: the owner's convention is one secrets file on Drive. A Drive account takeover would give an attacker the age identity, the master key and the box credentials: everything needed to read content.
Options: (A) keep as today, rely on 2FA and the two offline copies; (B) move master key and age identity out of Drive into the Mac's local keychain (not synced) and the offline sheets, keep box and bucket credentials in the secrets file; (C) offline only, typed in for every test.
Recommendation: B. It changes the owner's single-file habit for two secrets, hence the question. The monthly test then reads the two from the keychain.

**5. Who holds the second offline copy, and does anyone besides the owner?**
Why: with one holder, an accident to the owner is a total loss of customer content and no one can restore.
Options: (A) both copies the owner's, in two separate secured places; (B) copy 2 with a trusted person or the company lawyer, sealed, with written opening rules; (C) split 2 of 3 (two places and a trusted person).
Recommendation: A now (no customers yet); B or C at the first paying team, together with DPA and lawyer review (SX3 decision 13).

**6. A second age recipient (identity B, offline)?**
Why: identity A is on one Mac; losing it loses every dump.
Options: (A) one identity, two copies; (B) two identities, each with two copies, both recipients on every dump.
Recommendation: B. The cost is one more sheet and a few bytes per dump.

**7. Where does the monthly restore test run?**
Why: the test needs the age identity and the master key and a clean database.
Options: (A) the owner's Mac with Docker, reading from the second location; (B) a temporary Hetzner server created for the test; (C) a CI runner.
Recommendation: A monthly (keys stay on the Mac); B for the 6-monthly rebuild drill, with the key given at run time. Not C (keys in CI). Note: A is a change to ADR 12.3, which runs the monthly test on a temporary server; the reason is that the keys then never leave the Mac and the test costs no server hours. If you choose A, the ADR gets a line pointing here.

**8. How often is the full rebuild drill run?**
Why: a monthly database test does not prove `.env`, roles, migrations, DNS steps and the bucket switch.
Options: (A) once before the switch release only; (B) every 6 months and before the switch; (C) every quarter.
Recommendation: B.

**9. Retention: stay at 30 days everywhere, or add a longer monthly archive?**
Why: PRIVACY promises deleted data leaves backups within 30 days; a longer archive would break it or need a new text. The alignment is under 30 days on the server for both nightly and pre-migration dumps (29-day prune every 6 h), 13 days live plus 14 snapshots on the box, 28 days on versions (section 6).
Options: (A) 30 days ceiling everywhere; (B) 30 days plus a 12-month monthly archive (needs PRIVACY change and crypto-delete reasoning).
Recommendation: A.

**10. Encrypt the pre-migration dump (`pre-<tag>.dump`) that now lies unencrypted on the server disk?**
Why: it holds all plaintext metadata and the wrapped DEKs; the nightly dump is encrypted, this one is not. It is kept by count (ten), not by age, so with rare releases it outlives the 30-day promise.
Not a choice: the 30-day age prune of section 6 (from `backup.sh` and the deploy script) applies under every option below; it is a Stage A requirement because it is what the PRIVACY text already promises.
Options: (A) plaintext as today, with the age prune; (B) pipe it through age like the nightly one, with the age prune (a small change in the deploy script, a later build task); (C) B and also remove it once the migration is confirmed healthy.
Recommendation: B, the existing restore tool already decrypts age on the Mac. C is optional.
Consequence of the age prune: more than 29 days after a deploy its pre-migration dump is gone, so a manual schema rollback that late uses a nightly dump instead (`server-deploy.sh` only writes and prunes the file; no script in the server repo reads it).

**11. Monthly ceiling for the phase 0 infrastructure.**
Why: prices were not read (section 11); the object-storage copy scales with recordings (up to about 3.5 TB for 50 users filming every call).
Options: (A) approve the Storage Box plan and the object copy at the prices found at ordering, up to a stated monthly cap; (B) approve the Storage Box only and decide the bucket copy once SX3 is closer to the build.
Recommendation: A with a cap that you set after the ordering step shows the real numbers, and the bucket copy sized against SX3 quotas (9.4). The ADR estimate of EUR 3-4 for the Storage Box alone is unverified.

**12. Reconsider paid Hetzner server snapshots (declined 14.11)?**
Why: a faster server rebuild; but the dump plus the drill already cover the data, and snapshots do not cover the buckets.
Options: (A) stay off; (B) weekly snapshots (about a fifth of the server price, unverified).
Recommendation: A. The drill measures the RTO; turn snapshots on only if the drill misses 4 hours.

**13. Order of work.**
Why: Stage A does not depend on SX3; the bucket copy does.
Options: (A) Stage A now, Stage B inside the SX3 build; (B) both at the end with SX3.
Recommendation: A, since today there is no off-server copy at all, and the first 15.12 reminder is already set.
