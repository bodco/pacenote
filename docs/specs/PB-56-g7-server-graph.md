# PB-56: Team graph on the server (GraphRAG G7, over shared registers)

Status: spec, step 1 of PB-56. No product code, no schema migration and no endpoint in this step. Everything below is
behind the storage modes of SX3 and ships with the server release of SX3.

Sources read for this spec: `research/pacenote-server-sot-spec-2026-11-25.md` (SX3 / PB-122: sections 0, 1, 1A, 2, 3,
4.2 to 4.6, 5, 6, 7, 8, 9.1, 9.3, 9.4 and 14 with the owner decisions of 04.12; sections 9.2 and 10 to 13 were not
read, so nothing here depends on them), `docs/specs/PB-52-g2-evidence-store.md` (sections 5.1 to 5.3, 6, 7, 8.4, 8.5, 11, 13.1 and
14; the local SQLite store this spec moves to Postgres; 8.1 to 8.3, 8.6, 9, 13.2 to 13.4 are cited only as PB-52 itself
cites them), a grep of `docs/specs/PB-54-g4-live.md` (the live budget) and the tail of `docs/specs/PB-55-g5-after-call.md`,
and the D40 entries of `CHANGELOG.md` (shared registers). The server repo `bodco/pacenote-server` is not readable from
this worktree: **every Postgres table, column and endpoint name below is a working name to verify against the server
code**, and every existing server fact (RLS, `objects`, `calls`, D40 item ids, `user_keys`) is taken from SX3 or the D40
changelog entries, not from the code. What D40 does is taken only from those changelog entries: stable item ids, edits of
status, owner and due date by the task owner, the call author and the author's lead, delete for everyone by the author
and the lead. A D40 **merge** of two items is not in them; this spec does not assume one (section 4.3).

**Numbering.** "SX3 decision N" is an owner decision of SX3 section 14.1. "Decision N" without a prefix is a decision of
this spec, in the list at the end.

Owner decisions this spec implements (SX3 section 14.1, 04.12). They are not reopened. Two decisions of this spec touch
SX3 decision 10, both inside it: decision 11 (an optional organization policy, off by default) and decision 12 (a member
removed from a project, a case SX3 does not cover):

- **19**: GraphRAG extraction runs on the Mac that recorded the call, with the person's own AI account. The extracted
  graph is uploaded and stored on the server. The server stores and queries the graph **without AI** (no model call, no
  server AI cost). For a call the Mac downloads the project's graph slice into the temporary folder.
- **10**: project members search each other's material. Permission = project membership. Server full-text search, no
  AI; semantic (vector) search later.
- **A1 to A3**: three storage modes. M1 (local only) keeps the local SQLite graph of PB-52 and is **not** on the server;
  M2 and M3 have the server graph. An organization can forbid M1.
- **3**: a private call is stored on the server and visible only to its owner, never in a colleague's search or slice.
- **9**: voice prints never leave the Mac.

## 0. Scope: what "G7" means here

SX3 section 5.6 says G7 is "partly delivered" by SX3: the project graph is shared between members of an org project.
This spec is that delivered part, in full detail. Two things stay **outside** it and are not designed here: a graph
across projects or across an organization, and semantic (vector) search on the server. A member only ever sees the
graph of projects they belong to.

"Over shared registers" (the task name) means: the tasks, decisions and risks of an org project already have a stable
server id and shared authority through D40 (the shared registers). The team graph uses those ids as the keys of its
task, decision and risk entities (section 3.4), so the graph and the Tracker never disagree about what an item is.

What this spec adds, in one list:

1. the Postgres data model for the graph, per organization and project (section 2);
2. the upload format and the server-side merge of graphs from several Macs (sections 3 and 4);
3. visibility by project membership, private calls and object kinds (section 5);
4. the query API for preparation and for the live call, with a latency budget (section 6);
5. the graph slice a Mac downloads for a call (section 7);
6. how the G0 gold set and the CQ metrics run against the server graph (section 8);
7. the migration of the existing local graphs (section 9);
8. cost and limits (section 10) and tests (section 11).

### 0.1 The invariant everything is built on

> A **shared row** (entity, claim, edge) holds only a deterministic key and enumerated fields. **All content, all
> visibility and all encryption sit on rows that belong to exactly one call, one object or one person** (snippet,
> evidence, name observation, ingest batch; a client alias and an override belong to the person who wrote them).

Why: a merged claim or entity has no single owner. If display text or visibility lived on the shared row, then one
member's private call, delete, hide, leaving the organization, move to M1, or crypto-delete would either leak into or
break a colleague's rows. With the invariant:

- what a viewer sees of a shared row is **computed from the owned rows that pass for that viewer**, never from a cache
  on the shared row (the same rule PB-52 section 11.2 applies to one person's store, now applied across owners);
- deleting or hiding one owner's rows can only remove that owner's contribution; a shared row with no remaining owned
  row is removed by the vacuum step (section 4.7);
- the owner's DEK encrypts the content of the owner's rows (SX3 section 3.3), so a crypto-delete of one person makes
  exactly their rows unreadable and leaves nobody else's text damaged.

Every section below is checked against this sentence.

## 1. Problem

PB-52 gave one Mac a local evidence store. Under SX3 the project is shared and the Mac holds nothing permanently in M2,
so three things break:

- Two members' Macs extract calls of the same project. Each has only its own view; nothing joins "SSO" in Mike's call
  with "the login problem" in Emily's call.
- A person preparing for a call must see what colleagues established, but only what they may see (non-private calls,
  non-owner-only kinds, own client), and must be able to quote where it came from.
- The local store is a temporary file in M2 (SX3 5.6): something durable must hold the graph, answer a bounded live
  query and survive a Mac being replaced.

Goals:

- SG-1. One durable project graph per org project, per-viewer correct at query time, built without AI on the server.
- SG-2. Merge without duplicates, without silent overwrite and without cross-owner leaks.
- SG-3. Preparation retrieval and the live slice answer inside named latency budgets (section 6.4).
- SG-4. The G0 gold set and CQ metrics measure the server graph with the same gold (section 8).
- SG-5. Existing local graphs migrate with no new extraction cost (section 9).

Non-goals: AI on the server, vectors on the server, a graph across projects, a lead's view of the graph (SX3 3.2: leads
do not see graph items), a new UI, a change to the extraction prompt, schema or rules (`rules/evidence.yaml` is shared
as it is), a phone client (PB-29 is after SX3).

## 2. Data model (Postgres)

### 2.1 Where it lives and what it keys on

- One logical graph per **project** (`project_id`), under its **organization** (`org_id`). A personal project in a
  personal organization has a graph of one person, built the same way. Every graph row carries `org_id` and
  `project_id`; row level security on both, like `objects` (SX3 2.3), set from the session, never from a request field.
- `project_id` is the server project id, not the Mac's `evidence_uid` (PB-52 section 4). The Mac keeps
  `evidence_uid` only for a temporary workspace file and for the M1 store; the migration maps the one to the other
  (section 9).
- All times are UTC `timestamptz`. Content time (`valid_from`, `said_at`) and observation time follow PB-52 section 6
  unchanged: replay runs on content time only.
- Display text (snippet text, names, claim values) is stored **[enc]** with the DEK of the row's owner (SX3 3.3).
  Columns the server queries (keys, lexemes, ids, times, enums, visibility) are not encrypted. The operator can read
  lexemes, which SX3 3.3 and its open question 1 already accept.

### 2.2 Tables

Working names, `graph_` prefix. Columns marked `(vis)` are the denormalized visibility inputs of section 5.3.

```sql
-- One row per project: the version counter and the settings the graph needs.
CREATE TABLE graph_project (
  project_id    uuid PRIMARY KEY,
  org_id        uuid NOT NULL,
  seq           bigint NOT NULL DEFAULT 0,      -- bumped under the advisory lock by every run activation, event,
                                                -- change row and state change (sections 3.2 and 7.3)
  full_seq      bigint NOT NULL DEFAULT 0,      -- last seq of a change a delta cannot carry (section 7.3)
  fold_version  int NOT NULL,                   -- version of the server's fold rules (section 4.2)
  created_at    timestamptz NOT NULL
);

-- The canonical client list of a project (section 5.5). Empty for a one-client project.
CREATE TABLE graph_client (                     -- shared row: key only
  project_id    uuid NOT NULL,
  client_id     text NOT NULL,                  -- canonical slug, e.g. 'acme'
  PRIMARY KEY (project_id, client_id)
);
CREATE TABLE graph_client_alias (               -- folder names members use for the same client; owned by its uploader
  project_id    uuid NOT NULL,
  alias_norm    text NOT NULL,
  client_id     text NOT NULL,
  owner_id      uuid NOT NULL,                  -- the member whose upload carried the name
  display_enc   bytea,                          -- the name as that member wrote it [enc, owner DEK]; the client's
                                                -- display name is the newest readable confirmed alias
  status        text NOT NULL,                  -- confirmed, suggested
  PRIMARY KEY (project_id, alias_norm, owner_id)
);

-- One extraction run of one unit (section 3.6): the unit of replacement.
CREATE TABLE graph_run (
  run_id        uuid PRIMARY KEY,               -- minted by the Mac per extraction run of a unit
  project_id uuid NOT NULL, owner_id uuid NOT NULL,
  object_id     uuid NOT NULL, object_rev int NOT NULL,
  extractor_id  text NOT NULL,                  -- the unit is (object_id, object_rev, extractor_id)
  parts         int NOT NULL,                   -- number of batches of this run
  supersedes    uuid,                           -- the run of the same unit this one replaces
  state         text NOT NULL,                  -- staging, active, superseded, expired, deleted
  seq           bigint,                         -- graph_project.seq at activation (section 7.3)
  created_at    timestamptz NOT NULL
);
-- unique (object_id, object_rev, extractor_id) WHERE state = 'active': one active run per unit

-- Snippet: the only place source text lives. Owned by one object revision and by exactly one run of it (3.6).
CREATE TABLE graph_snippet (
  id            bigserial PRIMARY KEY,
  org_id uuid NOT NULL, project_id uuid NOT NULL,
  owner_id      uuid NOT NULL,                  -- (vis) the object's owner
  call_id       uuid,                           -- (vis) NULL for a project file
  object_id     uuid NOT NULL,                  -- the verified `objects` row (SX3 2.3); excluded files have none
  object_kind   text NOT NULL,                  -- (vis) copy of objects.kind: transcript, notes, project_file, brief, ...
  object_rev    int NOT NULL,
  content_hash  text NOT NULL,                  -- sha256 of the normalized text of that revision (section 3.5)
  ord           int NOT NULL,
  text_enc      bytea NOT NULL,                 -- [enc, owner DEK], at most about 1800 characters (PB-52 section 5.2)
  lex           tsvector NOT NULL,              -- lexemes, 'simple' configuration (section 6.5)
  locator       jsonb NOT NULL,                 -- lines, chars, page, t, heading, same as PB-52 snippet.locator
  said_at       timestamptz,
  valid_from    timestamptz NOT NULL,           -- the revision's content time (PB-52 section 6)
  valid_to      timestamptz,
  speaker_ref   text,                           -- person key (section 3.4), never a voice vector
  marks         jsonb NOT NULL DEFAULT '[]',    -- client marks, uploaded by the Mac (section 5.5)
  vis_class     text NOT NULL,                  -- (vis) copied from objects.visibility_class
  private       boolean NOT NULL,               -- (vis) copied from the call
  state         text NOT NULL DEFAULT 'staged', -- (vis) staged, active, hidden, revoked, deleted, superseded (5.2);
                                                -- it follows its run: staged until activation, superseded with it (3.6)
  run_id        uuid NOT NULL,                  -- the one run that owns it; never shared between runs, so another
                                                -- run of the same revision brings its own copy (3.6)
  UNIQUE (run_id, ord)
);
-- Same-run invariant: a graph_name or graph_evidence row may cite only a snippet with its own run_id (checked at ingest
-- and by a constraint trigger). That is what makes ON DELETE CASCADE below safe: deleting a run's snippets removes only
-- rows of that same run, never rows of another (active) run.
-- indexes: GIN(lex); (project_id, state, owner_id); (call_id); (object_id, object_rev)

CREATE TABLE graph_entity (                     -- shared row: key only
  project_id    uuid NOT NULL,
  id            text NOT NULL,                  -- key of section 3.4; the same key in two projects is two rows
  PRIMARY KEY (project_id, id),
  type          text NOT NULL,                  -- person, client, task, decision, risk, topic, document, system, call
  origin        text NOT NULL,                  -- register, tracker, member, llm, pm
  merged_into   text,                           -- cache of the current merge, derived from graph_merge (section 4.3)
  pm_locked     boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL
);

CREATE TABLE graph_name (                       -- name observations: owned, replaces entity.name and alias
  id            bigserial PRIMARY KEY,
  project_id    uuid NOT NULL,
  entity_id     text NOT NULL,                  -- (project_id, entity_id) references graph_entity
  owner_id      uuid NOT NULL,                  -- (vis)
  call_id       uuid,                           -- (vis)
  snippet_id    bigint REFERENCES graph_snippet(id) ON DELETE CASCADE,  -- NULL only for register-derived names;
                                                -- a snippet of this row's own run (same-run invariant above)
  ref           text,                           -- register-derived names: 'd40:<item id>@<version>' (section 3.7)
  run_id        uuid,                           -- the run that wrote it (section 3.6); NULL for register-derived rows
  ingest_id     uuid,                           -- the batch of that run, provenance only, never part of a key
  seq           bigint,                         -- register-derived rows only, stamped under the lock (section 7.3)
  object_kind   text NOT NULL,                  -- (vis) copy of the snippet's object kind; 'register_item' otherwise
  said_at       timestamptz NOT NULL,           -- the snippet's said_at, or the D40 item's creation time
  name_enc      bytea NOT NULL,                 -- [enc, owner DEK]
  alias_norm    text NOT NULL,                  -- casefolded, whitespace collapsed (queried)
  lex           tsvector NOT NULL,
  origin        text NOT NULL,                  -- member (roster mapped to a user), register, tracker, llm, pm
  status        text NOT NULL,                  -- confirmed, suggested, rejected
  vis_class text NOT NULL, private boolean NOT NULL, state text NOT NULL   -- (vis)
);
-- unique (project_id, entity_id, alias_norm, owner_id, coalesce(snippet_id, 0), coalesce(ref, ''), coalesce(run_id, nil))

CREATE TABLE graph_claim (                      -- shared row: key and enums only, no value
  id            bigserial PRIMARY KEY,
  project_id    uuid NOT NULL,
  subject_id    text NOT NULL,
  predicate     text NOT NULL,                  -- status, due, owner, decided, risk_level, waiting_for, value, said
  modality      text NOT NULL,                  -- proposal, expectation, confirmation, statement
  nkey          text NOT NULL,                  -- subject|predicate|modality|sha1(normalized value):10 (PB-52 section 6)
  UNIQUE (project_id, nkey)
);
CREATE TABLE graph_edge (                       -- shared row: key and enums only
  id            bigserial PRIMARY KEY,
  project_id    uuid NOT NULL,
  src_id        text NOT NULL,
  rel           text NOT NULL,                  -- the PB-52 relation list
  dst_id        text NOT NULL,
  modality      text NOT NULL,
  UNIQUE (project_id, src_id, rel, dst_id, modality)
);

CREATE TABLE graph_evidence (                   -- the owned content: one row per (claim or edge, snippet, quote, run)
  id            bigserial PRIMARY KEY,
  target        text NOT NULL,                  -- 'claim' or 'edge'
  target_id     bigint NOT NULL,
  project_id    uuid NOT NULL,
  snippet_id    bigint REFERENCES graph_snippet(id) ON DELETE CASCADE,  -- NULL only for register-derived rows;
                                                -- a snippet of this row's own run (same-run invariant above)
  ref           text,                           -- register-derived rows: 'd40:<item id>@<version>' (section 3.7)
  owner_id      uuid NOT NULL,                  -- (vis)
  call_id       uuid,                           -- (vis)
  quote_enc     bytea NOT NULL,                 -- [enc, owner DEK], at most 300 characters
  q_start int NOT NULL, q_end int NOT NULL,     -- offsets inside the snippet text, recomputed by the server
  value_enc     bytea,                          -- claim value text and due date as the owner's extraction stated them [enc]
  said_by       text,                           -- person key (section 3.4)
  said_at       timestamptz NOT NULL,
  confidence    real,
  extractor_id  text NOT NULL,                  -- <rules_version>:<prompt hash>:10 (SX3 5.5)
  run_id        uuid,                           -- the run that wrote it (section 3.6); NULL for register-derived rows
  ingest_id     uuid,                           -- the batch of that run, provenance only, never part of a key
  seq           bigint,                         -- register-derived rows only, stamped under the lock (section 7.3)
  status        text NOT NULL,                  -- accepted, suggestion
  indep_key     text NOT NULL,                  -- independence group for confirmation counting (section 4.5)
  origin_class  text NOT NULL,                  -- primary, derived (PB-52 section 7.4)
  object_kind   text NOT NULL,                  -- (vis) the source kind; 'register_item' for register-derived rows
  vis_class text NOT NULL, private boolean NOT NULL, state text NOT NULL   -- (vis)
);
-- unique (target, target_id, owner_id, coalesce(snippet_id, 0), coalesce(ref, ''), q_start, coalesce(run_id, nil)):
-- the run is part of the key, so a re-extracted identical quote is a NEW row beside the old superseded one (3.6),
-- while the same run's batch sent again under another ingest_id writes nothing new (3.2)

CREATE TABLE graph_merge (                      -- entity merge and split events, never edited, replayed for the current view
  id bigserial PRIMARY KEY, project_id uuid NOT NULL,
  kind text NOT NULL,                           -- same, split, reject
  a text NOT NULL, b text NOT NULL,
  by text NOT NULL,                             -- fold (automatic key join), member (user id), register (D40)
  by_user uuid, at timestamptz NOT NULL,
  scope text NOT NULL,                          -- project or personal (section 4.6)
  seq bigint NOT NULL                           -- stamped under the advisory lock (section 7.3)
);
CREATE TABLE graph_override (                   -- PM edits: confirm, reject, supersede, rename, lock; owned by by_user
  id bigserial PRIMARY KEY, project_id uuid NOT NULL,
  target text NOT NULL, target_key text NOT NULL,   -- the natural keys of PB-52 section 6, never row ids
  field text NOT NULL, value_enc bytea,         -- [enc, by_user's DEK]
  by_user uuid NOT NULL, scope text NOT NULL,   -- project or personal
  at timestamptz NOT NULL,
  seq bigint NOT NULL                           -- stamped under the advisory lock (section 7.3)
);

CREATE TABLE graph_batch (                      -- the raw validated upload, kept to rebuild and to move (section 4.8)
  ingest_id     uuid PRIMARY KEY,
  run_id        uuid,                           -- NULL only for a batch rejected before its run was known
  part          int,                            -- 1..graph_run.parts; unique (run_id, part)
  project_id uuid NOT NULL, owner_id uuid NOT NULL, call_id uuid, object_id uuid,
  extractor_id text NOT NULL, rules_version text NOT NULL,
  payload_enc   bytea NOT NULL,                 -- compressed, [enc, owner DEK]
  payload_hash  text NOT NULL,                  -- sha256 of the validated payload, for (run_id, part) retries (3.2)
  counts        jsonb NOT NULL,                 -- accepted and rejected per class (section 3.3)
  state         text NOT NULL,                  -- staged, applied, superseded, expired, rejected, deleted
  received_at   timestamptz NOT NULL
);

CREATE TABLE graph_change (                     -- the change feed for open slices and deltas (sections 7.3, 7.4)
  seq bigint NOT NULL, project_id uuid NOT NULL,
  kind text NOT NULL,                           -- removals: call_private, call_hidden, call_deleted, object_revoked,
                                                --   member_left, run_superseded, run_deleted, register_retired;
                                                -- returns: call_public, call_unhidden, object_restored, member_back;
                                                -- other: revision_closed (valid_to set), client_list, fold_version
  ref uuid NOT NULL, at timestamptz NOT NULL,
  PRIMARY KEY (project_id, seq)
);

CREATE TABLE graph_rules (                      -- what the server accepts (section 3.3)
  rules_version text PRIMARY KEY, schema_json jsonb NOT NULL, enums jsonb NOT NULL,
  hedge_words jsonb NOT NULL, min_accepted boolean NOT NULL
);
```

Notes:

- **Every reference between graph rows is a `(project_id, id)` pair** (`subject_id`, `src_id`, `dst_id`, `entity_id`,
  `merged_into`, the merge and override keys), so the same key in two projects can never meet. Row states used in the
  copies: `staged`, `active`, `hidden`, `revoked`, `deleted`, `superseded`; run states: `staging`, `active`,
  `superseded`, `expired`, `deleted`; batch states: `staged`, `applied`, `superseded`, `expired`, `rejected`, `deleted`.
- **There is no `value`, `name`, `status`, `client`, `said_at` or `said_by` cache on `graph_claim`, `graph_edge` or
  `graph_entity`.** PB-52 keeps such caches for display and says access never reads them; here they would also
  cross owners, so they are dropped. A claim's value, date, speaker and quotes are derived from the passing
  `graph_evidence` rows at query time (section 6.2). The cost is a join; the benefit is that no cache can outlive an
  owner's delete.
- `graph_snippet` keeps **only snippets cited by evidence or a name observation** (the Mac uploads those), not whole
  transcripts. Whole text is already in the SX3 full-text index and in the objects; the graph needs the quote anchor
  and its neighbours. This bounds duplication (section 10).
- `vis_class`, `private` and `state` are copies of the call and the object. They are kept equal by one server trigger
  on `objects.visibility_class`, `calls.private` and the hide, revoke and delete paths, in the same transaction as the
  change. On a hide, unhide, revoke or restore it updates `vis_class` and `private` on every row but leaves a `staged`
  or `superseded` row's `state` alone (activation reads the source state, section 3.6). A **delete** has no such
  exemption: it removes the call's or object's rows in every state, staged and superseded included, and sets a run
  still `staging` to `deleted`, so its later parts are refused (`409 run_deleted`). The project membership trigger (a member removed from or added back to a project, a person leaving the
  organization) copies nothing, since membership is read at query time (section 5.3), but writes the `member_left` or
  `member_back` change under the advisory lock. A test (section 11.3) compares every copy with its source after every
  state change (`state` of `staged` and `superseded` rows excepted, as above).
- RLS on every table: the session's org, plus the viewer predicate of section 5.3 on the content tables.

## 3. Upload

### 3.1 What the Mac sends

The Mac that recorded the call extracts it (SX3 decision 19). One extraction of one **unit**, that is one (object
revision, `extractor_id`), is one **run**; a run is sent as one or more **batches** (parts):

```
POST /v1/graph/ingest
{
  "ingest_id": "<uuid minted by the Mac>",          // idempotency key of this batch
  "run_id": "<uuid minted by the Mac>", "part": 1, "parts": 3,   // section 3.6
  "project_id": "...", "call_id": "...",             // NULL for a project file
  "extractor_id": "<rules_version>:<hash>:10", "rules_version": "...",
  "base_seq": 1234,                                  // the slice version the Mac folded against; a hint only
  "supersedes": "<run_id>",                          // the active run of the same unit this run replaces (3.6)
  "object": {"object_id": "...", "rev": 3, "content_hash": "sha256:..."},   // the run's one object revision
  "snippets": [{"ref": "s1", "object_id": "...", "rev": 3, "ord": 7, "text": "...", "locator": {...},
                "said_at": "...", "speaker": "person:...", "marks": [...]}],
  "entities": [{"key": "e-ab12...", "type": "system", "names": [{"text": "SSO", "lang": "en", "snippet": "s1"}]}],
  "claims":   [{"subject": "e-ab12...", "predicate": "status", "modality": "proposal", "value": "...",
                "confidence": 0.82, "evidence": [{"snippet": "s1", "quote": "...", "q": [10, 60], "said_by": "person:..."}]}],
  "edges":    [{"src": "...", "rel": "blocks", "dst": "...", "modality": "confirmation", "evidence": [ ... ]}],
  "label_universe": ["acme", "globex"]               // the uploader's folder slugs, for section 5.5
}
```

Every snippet of the batch must be of the run's object revision, and every part carries the snippets its own evidence
and names cite: a run never relies on a snippet the server already holds from another run (section 3.6).
The same `object`, `extractor_id`, `parts` and `supersedes` must come in every part of a run, otherwise the batch is rejected. It is the validated extraction output of
PB-52 (section 8.4 already ran on the Mac). Everything in it is a **claim by
the Mac**; the server trusts none of it (section 3.3). A batch is capped by `ingest_max_items` and `ingest_max_mb`
(named parameters, section 10); a larger run is sent as several batches by segment boundary, all with the same `run_id`
and `parts`.

### 3.2 Idempotency and atomicity

- `ingest_id` is the idempotency key of a batch. The same `ingest_id` twice returns the first answer and writes nothing.
  A crash between "server applied" and "Mac heard the answer" is safe: the Mac re-sends the same id.
- `(run_id, part)` is a second idempotency key: a part the server already holds, sent again under another `ingest_id`,
  returns the first answer and writes nothing when its payload hash (`graph_batch.payload_hash`) is equal, and is
  rejected `409 part_differs`
  otherwise (the Mac starts a new run). Evidence and name rows are keyed by `run_id`, never by `ingest_id`, so a re-sent
  part cannot add rows.
- **One transaction per batch.** The rows of one batch commit together or not at all, in state `staged` (section 3.6).
  A batch that fails validation entirely writes nothing except a `graph_batch` row with `state = rejected` and the
  counts, so the Mac can show why.
- **Activation is one transaction.** The transaction that stores the last missing part of a run also activates the
  run: its staged rows (snippets, evidence, names) become `active` (or `hidden`, `revoked` when the source changed
  meanwhile, section 3.6), the run it supersedes and that run's rows, snippets
  included, become `superseded`, its merge events are written and `graph_project.seq` is bumped (section 3.6). Nothing
  of a run is visible before that commit, and nothing of the replaced run disappears before it.
- **"All parts present" is checked under a lock.** Every batch transaction, after writing its staged rows, takes the
  `graph_run` row `FOR UPDATE` and only then counts the run's stored parts in a **new statement** (under READ COMMITTED
  each statement takes a fresh snapshot, so the count sees a part committed while it waited). Two last parts arriving
  in parallel are therefore serialized on that row: the second one to get the lock sees all parts and activates; the
  run can never stay `staging` with every part stored. Lock order is always the run row first, then the project
  advisory lock below, so the two cannot deadlock.
- **Order independence.** The server never depends on the order in which batches arrive. All shared rows are upserts on
  deterministic keys (`ON CONFLICT DO NOTHING`), evidence rows are keyed by owner and run, and name joins are events
  replayed by `at` (section 4.3). Two members' runs arriving in either order, or the same batch twice, produce the same
  graph. This is a tested property (section 11.2).
- A per-project transaction-level advisory lock (held until commit) is taken **only** at the end of a transaction, for
  the short activation step (merge events, `seq` bump, the run's
  `seq`) and for other `seq` stamps (events, changes, register rows, section 7.3); row upserts run without it, so two
  members ingesting at once do not queue behind each other (the run row lock above covers one run only, never a
  project). Every `seq` is therefore assigned in lock order, and a
  reader that saw `seq = n` can never later meet a new row or event stamped `n` or below.

### 3.3 What the server checks (a named subset of PB-52 section 8.4)

| PB-52 check | On the server | Note |
|---|---|---|
| 1 schema | yes | against `graph_rules.schema_json` for the batch's `rules_version`; unknown version below `min_accepted` is rejected whole, `409 rules_too_old` |
| 2 enums | yes | types, relations, predicates, modality from `graph_rules.enums` |
| 3 quote is a substring | **yes, authoritative** | section 3.5; the server recomputes offsets, never trusts the Mac's |
| 4 `known_id` exists | not needed | the server resolves every reference by key itself (section 4.1) |
| 5 relation ends and quote words | yes | failing becomes `suggestion`, as locally |
| 6 client check | yes, by marks | section 5.5 |
| 7 caps per segment | yes | 40 entities, 60 claims, 60 relations per segment, extras dropped and counted |
| 8 `pm_override` | server side | the server applies its own overrides at fold; an override never gets overwritten by a batch |
| 9 modality guard | yes | `confirmation` from a derived source becomes `statement`; a hedge word in the quote (`hedge_words` copied from `rules/evidence.yaml`) makes it `proposal` |

Plus checks that exist only because the writer is another machine:

- **Ownership.** Every `object_id` in the batch must be an `objects` row with `verified_at` set whose `owner_id` is the
  session user (for a call) or whose uploader is the session user (for a project file of an org project). A member can
  therefore only create evidence from **their own** objects: they can never put words into a colleague's call, and no
  Mac extracts another person's call (SX3 5.5). Excluded files (SX3 1A.5) have no `objects` row, so no batch can
  reference them. A batch that arrives before its objects are `verified_at` is answered `425 objects_not_confirmed`;
  the Mac keeps the batch as a `pending` file in its workspace (SX3 4.2: a pending file is never wiped).
- **Visibility is the server's.** `vis_class`, `private` and `state` are copied from the object and the call. A
  `visibility` field in the batch is ignored (SX3 5.5).
- **Content hash.** `object.content_hash` must equal the server's own normalized hash of that revision (section 3.5),
  otherwise the batch is rejected for that revision (the file changed after extraction; the Mac re-extracts it).
- **Rules file parity.** The server keeps the pinned `rules/evidence.yaml` and `evidence_schema.json` of each accepted
  `rules_version` in `graph_rules`; a parity test (section 11.1) compares them with the repo's copy.

### 3.4 Keys: no Mac-relative id reaches the server

PB-52 ids are partly local: `me`, `person:<casefold>` from the voice library (which stays on the Mac), `d-` keyed by a
call file stem, `c-` from one person's register, and `evidence_uid`. The server needs ids that mean the same thing for
every member:

| Type | Server key | How the Mac gets it |
|---|---|---|
| person, a project member | `u:<user_id>` | `me` becomes the uploader's `u:`. A roster name (the SX3 2.4 roster has only `name`, `side`, `src`) becomes a `u:` only when it equals, casefolded, the display name of a member in the `members` list the slice header carries (members of the project are already visible to members, D40), or the person confirmed it in the speaker screen; anything else is a `p:` key plus a `same_as` suggestion to the member it resembles |
| person, not a member | `p:<sha1(norm name)>:10` within the project | joins by name only; a near match is a suggestion, never a merge (PB-52 section 7.1) |
| task, decision, risk | the **D40 item id** (`t:`, `d:`, `r:` + server id) | the call sync already gives every item a stable id (CHANGELOG D40, server 0.7.0); the Mac keeps the map local id to server id and sends the server id |
| task, decision, risk not yet synced | `x:<owner_id>:<local id>` | owner-only (the register is an owner-only object); replaced by the D40 key when the sync assigns one, by a `same` merge event with `by = fold` (section 4.3) |
| client | `client:<canonical slug>` | from `graph_client` (section 5.5) |
| call | `call:<call_id>` | the server call id |
| everything the model finds | `e-<sha1(type|norm name)>:10` | unchanged from PB-52 section 7.1; the server recomputes it from the type and name and ignores the Mac's value if it differs |

Voice vectors, `.voices.json` and the voice library never appear in a batch (SX3 decision 9); the suffix test of SX3 2.4
already covers the sidecars, and a server test rejects any batch field that looks like a vector (a number array above a
small length).

### 3.5 Quote check on the server

The server holds the transcripts, notes and text project files (SX3 3.3 reads and decrypts them for the full-text
index). To check a quote it needs the **same normalization the Mac used**:

- `normalize_v1`: line endings to `\n`, trailing spaces dropped (PB-52 section 5.2 item 2), then whitespace collapse
  and case fold for the quote comparison (PB-52 section 8.4 item 3). It is written once as a pure function with a shared
  test-vector file (`rules/normalize_v1.vectors.json`, input and expected output) that both the recorder and the server
  run in their test suites. A mismatch fails a test, never a call.
- For a **text object** (transcript, notes, `.md`, `.txt`, `.html`), the server re-derives the normalized text of the
  uploaded revision, takes `sha256` (compared with `content_hash`), checks that the snippet text equals the slice at the
  locator, and that the quote is a substring of the snippet text. It then recomputes `q_start` and `q_end`.
- For a **binary project file** (pdf, docx, pptx, xlsx, doc, rtf, odt, pages) the Mac's text comes from its readers
  (`sheet/readers.py`). SX3 3.3 says the server reads, decrypts and segments a project file for the full-text index,
  but not how it gets text out of a binary format. **Whether the server has readers for these formats, and whether they
  give the same text as the Mac's, is to verify against the server code** (like `pg_trgm` in section 4.1). If it has
  none, or they differ, the three options of decision 6 apply. Until that is settled, such a quote is checked only for
  internal consistency (quote inside snippet, snippet hash given) and marked `verified = 'client'`; text quotes are
  `verified = 'server'`. Search can show the difference.

### 3.6 Replace, supersede and re-extraction

- The **unit** is (object revision, `extractor_id`): a call's transcript, its notes, or one project file revision, under
  one extractor. The unit of replacement is a **run** of that unit (`graph_run`), never a single batch. A unit has at
  most one `active` run.
- **Snippets belong to one run.** A run writes its own copy of every snippet it cites, keyed `(run_id, ord)`, even when
  another run of the same revision (an abandoned one, the one it supersedes, or another `extractor_id`) holds the same
  text. Evidence and names cite only snippets of their own run (section 2.2). A snippet's state is therefore always its
  run's state, and expiring, superseding or deleting one run can never touch another run's snippets or, through
  `ON DELETE CASCADE`, its evidence and names. The cost is a duplicate of cited snippet text while an old run waits for
  the vacuum and across coexisting extractor versions (section 10); server queries dedupe it (section 6.2 step 3) and a
  slice takes one run per revision (section 7.2).
- **Staging.** Each batch of a run writes its rows as `staged` (its snippets included). Staged rows are
  class `ignored` for every viewer (section 5.3), so a half-uploaded run is invisible.
- **Activation.** When the last of `parts` arrives, the same transaction activates the run (section 3.2): staged rows
  (snippets, evidence, names) become `active`; if `supersedes` names the unit's active run, that run, its batches and its
  rows, snippets included, become `superseded` and a `run_superseded` change is written. A visibility change that landed
  while the run was staging (the call hidden, the object revoked or deleted) is not lost: the copy trigger (section 2.2)
  leaves staged rows `staged`, and activation sets each row's state from its object and call at that moment (`active`,
  `hidden`, `revoked`, or `deleted`), never blindly `active`. The run's identity (`run_id`) is part of the evidence and name keys, so an
  identical quote found again is a **new row beside the old one**: the new row is `active`, the old one `superseded` and
  deleted by the vacuum after its grace period. Items the new run did not find disappear with the old rows. A replace
  therefore leaves either the old run or the new run visible, never neither and never a mix.
- **A second run without `supersedes`.** If the unit already has an active run and a new run does not name it in
  `supersedes`, its first batch is answered `409 unit_active` with the active `run_id`; the Mac either names it (a
  deliberate re-extraction) or drops the run. A run whose `supersedes` is no longer the active run (another run won
  meanwhile) is answered `409 supersedes_stale`, with the same choice. Two members cannot both write a unit: the ownership
  check (section 3.3) admits only the object's owner; the owner's second Mac gets the same `409`.
- **An abandoned run.** A run still `staging` after `ingest_run_ttl` (named parameter, section 10; proposal 24 hours,
  not measured) becomes `expired`; the vacuum deletes its staged rows (its own snippets, and with them by cascade its own
  evidence and names) and its batches. The active run is untouched, including a later run of the same unit that cites
  the same text: that run holds its own snippet copies (test 11.2).
- Rules-version changes follow SX3 5.5: the owner's Mac re-extracts its own calls on its next preparation under its
  cost ceiling; versions coexist (each is its own unit) and the server ranks the newest `extractor_id` of an object revision first; a call whose owner has
  left stays at its old version. The server never re-extracts anything (no AI); a **server fold-rules** change
  (`fold_version`) is a rebuild from `graph_batch` (section 4.8), not an extraction.

### 3.7 Register-derived rows are written by the server, not uploaded

"Over shared registers" has to say who writes what. The tasks, decisions and risks of an org project live in Postgres
as D40 items (shared, with their own authority), while the register **files** (`commitments.jsonl`, `lessons.md`) are
owner-only objects (SX3 3.2). The graph therefore does **not** read register files for colleagues:

- A **server projection job**, in the same transaction as every D40 write (create, a status, owner or due change,
  delete; the writes the D40 changelog entries describe) of a non-private call, writes: the entity (`origin = register`, key `t:`, `d:`, `r:` + item id), a name
  observation (owner = the item's call owner, `ref = d40:<item id>@<version>`, no snippet) and claims for `status`,
  `owner` and `due` with one evidence row each (`ref` as above, `object_kind = register_item`, `origin_class = primary`,
  `indep_key = d40:<item id>`). Visibility comes from the call (private calls project nothing for others) and the kind
  `register_item` is a shared kind, so members see these rows exactly as they see the items in the Tracker today, and no
  more. The Mac uploads no register item to the graph.
- A later D40 edit retires the old rows (`superseded`) and writes new ones. A D40 delete removes them. Both stamp the
  new rows' `seq` and write a `register_retired` change under the advisory lock (section 7.3). The register authority
  (section 4.6) is unchanged.
- **To verify against the server code**: that the D40 items of a member removed from the project (section 5.2) stay in
  the Tracker for the others. The register rows here follow the graph rule of section 5.3 (fail closed); if the Tracker
  keeps showing them, decision 12 decides whether the graph should match it.
- The owner's own **unsynced** register items (M1 history before a project moves to M2 or M3) enter at migration as
  owner-only `x:` entities (section 9) until the sync gives them a D40 id.
- Model claims about a task (for example "item 13 blocks SSO") are uploaded by the Mac as ordinary batch rows whose
  `src` or `dst` is the D40 key.

## 4. Merge of graphs from several Macs

### 4.1 Entity resolution

The fold is done by the **server**; the Mac's pre-fold against its slice is only a hint that saves tokens (it feeds the
catalog of PB-52 section 8.3) and is never an authority. This makes the result independent of which slice a Mac had.

1. **Deterministic keys first.** Members, clients, calls, tasks, decisions and risks have keys from section 3.4. The same
   key from two members is the same entity (a task the D40 register already shares is one node for everybody).
2. **Model-found entities** join by `e-<sha1(type|norm name)>:10`, as in PB-52: "the SSO integration" in Mike's call and
   in Emily's is one node with two name observations and two sets of evidence. No client is in the key, so a hop from a
   shared file into a client's file works; client scope sits on the evidence (section 5.5).
3. **Near matches** are suggestions, never merges. PB-52 uses alias vector cosine at least 0.85 or edit distance at most
   2 on names of 6 or more characters. The server has no vectors, so it uses the edit-distance rule on `alias_norm` with
   `pg_trgm` (to verify that the extension is available) plus the **Mac's hint**: a Mac whose slice held the candidate
   sends `near: [{"to": "e-...", "cos": 0.88}]` in the batch; the server stores it as a suggestion only, with the
   uploader as author.
4. **Two clients, one name.** When the same name is used for two different things by two clients, the second gets
   `e-<sha1(type|name|client)>` and no `same_as` is created across clients (PB-52 section 7.1, unchanged).
5. **Alias poisoning.** An `llm` name observation only matters for a viewer when its own snippet passes for them;
   a wrong alias from one member never changes what another member's evidence says. A suggested alias is never
   used as a graph step end without `include_suggestions`.

### 4.2 Fold version

`graph_project.fold_version` names the server's merge rules (which key joins and near-match thresholds). It is bumped
only by a server release; the rebuild of section 4.8 replays `graph_batch` under the new rules. A batch written under
an older `fold_version` is valid input: the rules only change how keys join, never what a quote says.

### 4.3 Merges are events

Two entity keys become one by a `graph_merge` row (`kind = same`), never by deleting or rewriting a row. The current
view replays the events dated at or before `as_of` (PB-52 section 11.2 step 2: a merge applies only when its `at` is not
after `as_of`). `graph_entity.merged_into` is a cache of the replay for speed and is never read for access or for a
replay. Who writes events:

- `by = register`: reserved for a D40 merge or split of two items. The D40 changelog entries describe none, so the
  server writes no such event until D40 has one (to verify against the server code). Two members' tasks that are the
  same thing are, until then, a suggested `same_as` that a member confirms (`by = member`).
- `by = fold`: an automatic key join (for example a `x:` key replaced by its D40 key), written at run activation
  (section 3.2), never by a staged batch.
- `by = member`: a person confirming a suggested merge, with the scope rule of section 4.6.

A `reject` event stops the same pair from being suggested again (PB-52 section 7.3, now keyed per project).

### 4.4 Conflicts

Two members can state different things about one subject. The server **never overwrites**:

- A claim's identity includes its modality and a hash of its value (`nkey`). Two different values are two claims; the same
  statement from two members is one claim with two evidence rows.
- When two non-superseded claims share `(subject, predicate)` and differ in value, a query returns them as a
  `conflict` pair: both rows, each with its own quote, speaker, owner, `said_at`, newest `confirmation` first, then
  the proposal with its date. It does not choose a winner. A due date that Mike's call confirmed as Nov 20 and Emily's
  call proposed as Nov 27 is shown as the confirmed date and the proposal, labelled.
- A conflict ends by a `supersede` override (section 4.6) or by the later claim being a confirmation from the item's
  owner (the D40 authority for tasks).
- Modality rules are PB-52 section 7.2 unchanged: a `proposal` never becomes a `confirmation` by itself; a later
  confirming quote is a second claim row; if the confirming row is excluded, revoked, rejected or later than `as_of`,
  only the proposal is left.

### 4.5 Provenance and confirmation counting

Every returned claim or edge carries, per passing evidence row: the **quote** (at most 300 characters), the
**locator** (file, lines, time), the **call and its owner** ("from Mike's call, Nov 12", the same wording D40 already
shows in the Tracker), `said_by`, `said_at`, `extractor_id` and the batch (`ingest_id`) that wrote it.

"Confirmed" follows PB-52 section 7.4: `modality = confirmation` and at least one `primary` or `pm` evidence row; derived
evidence (notes, briefs, sheets, topic summaries) never counts as independent. A team adds one rule: **independent
sources are counted by `indep_key`, not by row**:

- a transcript: the key of its **meeting group** (section 4.9), so two members who both recorded the same meeting count
  once;
- a project file: the `sha256` of its normalized text, so the same shared file uploaded by two members counts once;
- notes, briefs, sheets: `derived`, never counted.

"Said in 2 sources" therefore means two different meetings or two different documents.

### 4.6 Several people editing (PM edits with a team)

PB-52 says PM edits always win. With several members "the PM" is not one person. The rules here keep that sentence true
for each person and avoid a silent fight between members. The open part is decision 1.

- **Tasks, decisions, risks**: edited through the D40 register with its existing authority (the task owner, the call
  author and their lead change status, owner, due; the author and the lead delete for everyone). A register edit
  reaches the graph only through the projection of section 3.7 (new register rows), never as a graph override. One
  authority, no second one.
- **Everything else** (confirm or reject a suggested edge, name, claim or `same_as`; supersede a decision; lock an entity):
  written as `graph_override` with the editor's `by_user`. Default `scope = personal`: it changes only that person's
  results. A member with project authority (the project owner or the organization admin) can **promote** an edit to
  `scope = project`. Overrides are keyed by natural key and survive rebuilds. An extraction never overwrites a field with
  an override and never re-suggests a rejected pair.
- A personal override is part of the viewer's query (`WHERE scope = 'project' OR by_user = viewer`), so it needs no
  copy and disappears with its author.
- An override is an **owned row** of its author (invariant 0.1): its `value_enc` is under the author's DEK. When the
  author leaves the organization or is crypto-deleted, their overrides, promoted ones included, are removed by the
  vacuum and the graph falls back to what the evidence says. A promoted edit that must outlive its author is made again
  by another member with project authority.

### 4.7 Vacuum

The vacuum runs in the same transaction as a delete, a state change and a run activation, and nightly as a safety net.
It deletes, in this order: staged rows and batches of `expired` runs (section 3.6; a snippet belongs to one run, so
this never reaches another run's rows); evidence, name and snippet rows with `state` in `deleted` or `superseded` after
their grace period;
`graph_name` rows with no snippet and no register origin left; claims and edges with **no evidence row at all**;
entities with no name observation, no claim or edge end, no D40 key and no override; snippets no evidence or name cites
(except snippets of an older revision that an accepted claim still cites, kept for replay as in PB-52 section 13.4).
No shared row survives without an owned row. A claim whose evidence is only a colleague's private call is never
orphaned in a way a viewer can see: it has no passing row for them (section 6.2).

### 4.8 Rebuild and move from batches

`graph_batch` keeps every applied batch (validated, compressed, encrypted with the owner's DEK). The graph tables are a
**projection** of the batches of `active` runs plus the D40 registers and the overrides; a rebuild replays only active
runs, never staged, superseded or expired ones. That gives three things:

- a fold-rules change is a rebuild, not a re-extraction (no AI);
- the move job of SX3 2.2 (a person leaves an organization and takes their calls to their personal organization) copies
  the person's batches into the new project namespace and re-projects them there, while the old project simply drops
  that owner's evidence (their claims that only they stated vanish, shared ones stay);
- delete is exact: a call's batches and rows are removed in one transaction (SX3 3.1, 4.5).

Cost: one more copy of the graph content (compressed). It is a decision (7), because the alternative is to move rows
by `UPDATE` and to rebuild nothing.

### 4.9 The same meeting recorded by two members

Mike and Emily both record the Monday sync. Two calls, two transcripts, two extractions. The server does **not** merge
the calls. It creates a **meeting group** candidate when two calls of one project overlap in time by at least
`meeting_overlap_min` (named parameter; proposal 10 minutes, not measured) **and** share at least one attendee or company,
or when both carry the same calendar event id (that alone is enough, when the Mac has one). **A private or hidden call
is never a candidate**, and a call that becomes private or hidden leaves its group (its `indep_key` falls back to its
own), so a suggestion can never tell another member or the project owner that such a call exists. A candidate is a
`same_as` suggestion between `call:` entities; the call owners (or the project owner) confirm it. Until confirmed, the two transcripts count as two independent
sources; after confirmation they share one `indep_key` (section 4.5). Claims from both calls fold by `nkey` into the same
claim with two evidence rows either way. Decision 4 asks whether the grouping should be automatic.

## 5. Permissions

### 5.1 The rule

**Permission = project membership** (SX3 decision 10), evaluated **at query time** from the current membership, never
from a copy. A member who is removed from the project or the organization stops getting results at once. Their own
material then:

- **leaves the organization**: moves to their personal organization by the move job, and disappears from the old
  project's results when the rows are updated (SX3 3.2 and 2.2);
- **is removed from the project but stays in the organization**: SX3 does not say. This spec fails closed: the rows
  that person owns in the project (calls, uploaded project files, register-derived rows of their calls) are not visible
  to the others while they are not a member (section 5.3), and come back if they are added again. Decision 12 asks
  whether the project should keep them instead.

A graph row is visible to a viewer when all of these hold:

1. the viewer is a member of `project_id` now;
2. the row's `state` passes for the viewer (section 5.2);
3. the row's owner is the viewer, **or** the owner is a member of `project_id` now, the row is not `private`, its
   `vis_class` is `call` or `project_member`, and the source kind is one of the **shared kinds**: transcript, notes (and
   `.app.` variants) of a non-private call, project files of an org project (SX3 3.2 and 5.4, open question 2 (a)),
   and `register_item`;
4. the row is not of an object the request excludes (`exclude`, section 6.1);
5. the client scope passes (section 5.5).

### 5.2 Which rows are hidden from whom: denied and ignored, across owners

PB-52 section 11.2 classes a failing row as **denied** (strict: the claim is dropped if any row is denied) or **ignored**
(absence: the claim stays on its other rows). Across owners the strict rule alone is wrong: one member's private call,
hide or revocation would erase a claim a colleague independently evidenced. Because a claim's value and quotes are now
computed from the passing rows only (section 2.2), ignoring a row a viewer may not see cannot leak it: the statement a
claim stands for is the same statement its passing rows make (the `nkey` holds the value hash). One table, one place:

| Row condition | Owner (own viewer) | Another member | Class |
|---|---|---|---|
| source of another **client** than the request's scope (PB-70) | not shown | not shown | **denied** (strict; unchanged from PB-52) |
| call is `private` | shown | row not visible | **ignored** for others |
| call hidden by its owner | not shown (their own choice) | not shown (decision 8) | **denied** for the owner, **ignored** for others |
| owner-only kind (brief, sheet, `.work`, web page, Google copy, register file) | shown | row not visible | **ignored** for others |
| object revoked (Google or Notion access lost, signal from the Mac), where the viewer could otherwise see it | not shown | not shown | **denied** (strict, like PB-52 `revoked`) |
| call or object deleted | gone | gone | rows removed (section 4.7) |
| owner removed from the project, still in the organization (5.1) | n/a | rows of that owner not visible | **ignored** for others (fail closed; decision 12) |
| history before the viewer joined, when the organization turned `graph_history_from_join` on (decision 11) | n/a | rows said before the viewer's join date not visible | **ignored** for that viewer |
| object in the request's `exclude` (section 6.1) | not used | not used | **ignored** |
| rows of a run still `staging` (section 3.6) | not shown | not shown | **ignored** |
| rows of a superseded run | not shown | not shown | **ignored**; the active run holds the truth |

In every case the claim, edge, entity and name that a viewer sees must have at least one passing evidence (or name)
row; a claim with none is not returned. The classification lives in **one SQL function**, `graph_class` in section 5.3
(`'ignored' | 'denied' | 'pass'`), applied to every owned row that carries content (snippet, evidence, name), so a new
state is put in one class in one place, as in PB-52. Every row of this table is one line of that function.

### 5.3 Visibility in SQL

The visibility inputs `owner_id`, `call_id`, `private`, `vis_class`, `object_kind` and `state` are columns on every owned
row that carries content (snippet, evidence, name; section 2.2), so the check is a function call inside the candidate
query, never a post-filter on a ranked list (PB-52 section 11.2, steps 1 and 2). Every row is **classed**, not dropped,
because section 6.2 needs to know whether a claim also has a denied row. The request context `r` holds the session's
viewer, the project, the client `scope`, the `exclude` list (object ids) and the viewer's `member_since` with the
organization's `graph_history_from_join` flag:

```
graph_class(row, object_id, marks, said_at, valid_from, r) =  -- object_id, marks: the row's snippet's (NULL for register rows);
                                                     -- valid_from: the snippet's, or the register row's said_at
  CASE
    WHEN NOT is_member(r.viewer, r.project)                                    THEN 'none'    -- the endpoint returns nothing
    WHEN row.state IN ('staged','deleted','superseded')                        THEN 'ignored' -- staging or retired run
    WHEN object_id = ANY(r.exclude)                                            THEN 'ignored' -- section 6.1
    WHEN row.owner_id <> r.viewer AND (
           NOT is_member(row.owner_id, r.project)                                             -- owner removed (5.1)
        OR row.private OR row.vis_class NOT IN ('call','project_member')
        OR NOT shared_kind(row.object_kind)
        OR (r.history_from_join AND coalesce(said_at, valid_from) < r.member_since) )               THEN 'ignored' -- not this viewer's to see
    WHEN row.state = 'revoked'                                                 THEN 'denied'
    WHEN row.state = 'hidden' AND row.owner_id = r.viewer                      THEN 'denied'
    WHEN row.state = 'hidden'                                                  THEN 'ignored'
    WHEN client_side(marks, r.scope) = 'other'                                 THEN 'denied'  -- PB-70, strict
    ELSE 'pass' END

classed_evidence(r) = SELECT e.*, s.marks, s.valid_from, s.valid_to,
                        graph_class(e, s.object_id, s.marks, e.said_at, coalesce(s.valid_from, e.said_at), r) AS class
                      FROM graph_evidence e LEFT JOIN graph_snippet s ON s.id = e.snippet_id
                      WHERE e.project_id = r.project
classed_name(r)     = the same over graph_name n LEFT JOIN graph_snippet s ON s.id = n.snippet_id, with n.said_at
                      and coalesce(s.valid_from, n.said_at)
classed_snippet(r)  = the same over graph_snippet s, with its own object_id, marks, said_at and valid_from
```

Order matters and is the point of the single function: a row the viewer may not see at all is **ignored first**, so
another member's private row can never turn into a denial (or a signal) for a viewer who was never allowed to know it;
only rows the viewer could otherwise see can be denied. Time is a separate axis applied after the class: a `pass` row
that is not valid at `as_of` (section 6.2 step 2) counts as absent. A claim or edge is returned when it has at least one
`pass` row valid at `as_of` and no `denied` row. `is_member` (current membership) and `shared_kind` (transcript, notes,
`project_file` of an org project, `register_item`) are stable SQL functions over tables that already exist. The viewer is
the authenticated session, never a request field. Every endpoint of section 6 reads content through `classed_evidence`,
`classed_name` and `classed_snippet` and nothing else; a full-text candidate (section 6.2 step 3) is a `classed_snippet`
row with class `pass`.

### 5.4 Private calls and the lead

- A **private call**: its snippets, evidence, names and batches are stored (SX3 decision 3) and visible only to the
  owner. Flipping a call to private (or back) updates the copies in one transaction and writes a `call_private`
  (or `call_public`) change (sections 7.3 and 7.4); the call vanishes from colleagues' results and open slices, or
  comes back in the next delta.
- A **lead** (D37) and C-level see no graph items (SX3 3.2 table). The graph endpoints do not accept a lead role as a
  reason for access. Opening a transcript behind a graph result is the SX3 `open` view with its own log, not a graph
  right.
- An **admin** or **staff** never read graph content: the staff console shows counts only.
- Every `retrieve`, `slice` and `search` writes an audit event with **counts and latency only, no query text** (SX3 5.1),
  and the colleague-material rule of SX3 3.2 (purpose `prep`, once per preparation per call) applies to graph evidence
  downloaded in a slice, so the owner sees "used in a colleague's preparation".

### 5.5 Client scope with different folder trees

PB-52 decides own, other and shared at query time from a **label universe** that comes from one person's folder tree.
Members' trees differ (Mike has `docs/acme`, Emily has `clients/acme-corp`), and the server has no folder tree.

- The project has a **canonical client list** on the server (`graph_client`, plus `graph_client_alias` mapping folder
  names to a client). It is built from uploads: the first batch that carries a slug creates a `suggested` alias; the
  project owner (or the member whose call it is) confirms it. Alias rows are owned by the member whose upload carried
  the name (invariant 0.1). A mark resolves to a client only through **confirmed** aliases; if confirmed aliases of two
  owners map one name to two different clients, the name resolves to none and counts as `unmapped` (fail closed below).
  A one-client project has an empty list, and `decide()`
  returning no scope means "everything of the project that is not denied or ignored", as in PB-52.
- The Mac computes `marks` per snippet exactly as PB-52 section 5.3 does (path, heading and line marks) and maps each
  name to a canonical `client_id` when it can, using the list it downloaded with the slice. A name it cannot map is
  uploaded as `unmapped:<slug>`.
- At query time the Mac sends its own `scope` (the result of `decide()`: its client and its others, mapped to canonical
  ids), and the server evaluates the PB-52 rules (path, then heading, then line marks) in SQL. **Fail closed:** a mark
  that is an `unmapped:` slug, or a canonical client other than the request's own, counts as **other**, so a name nobody
  mapped yet costs coverage, never a leak.
- A change of the canonical list (an alias confirmed) re-evaluates at query time; nothing is re-uploaded. Who maintains
  the list and whether it is automatic is decision 5.
- The server-side client check of section 3.3 (check 6) uses the same marks; it drops a quote whose own text names
  another client than its snippet's marks.

## 6. Query API for preparation and for the live call

Working endpoint names. Four come from SX3 section 5.1: `retrieve`, `graph/slice`, `graph/ingest` and `search`; the
other four (`graph/changes`, `graph/entity`, `graph/override`, `graph/state`) are new in this spec. Every endpoint checks
RLS and section 5, reads content only through the classed rows of section 5.3, never logs query text, and runs no model.

| Endpoint | Used for | Notes |
|---|---|---|
| `POST /v1/retrieve` | preparation (`mode=prepare`) and the live fallback (`mode=live`) | the graph part of SX3 5.2 and 5.3 |
| `POST /v1/graph/slice` | the project slice for a call (section 7) | SX3 names `GET ...slice?project=`; it is a POST here because the call context (attendees, companies, series, terms) is the body |
| `GET /v1/graph/changes?project=&since=` | removal changes for an open slice (section 7.4) | tiny, kinds and ids only |
| `POST /v1/graph/ingest` | upload (section 3) | |
| `POST /v1/search` | team search, graph items included (SX3 5.4) | |
| `GET /v1/graph/entity/{id}` | entity card: claims and edges of one entity, dated | PB-52 `entity_card` |
| `POST /v1/graph/override` | an edit of section 4.6 | idempotent by `request_id`, as PB-52 section 11.6 |
| `POST /v1/graph/state` | signals only the Mac knows: a Google or Notion document turned `denied` or `not_found` | idempotent by `request_id`; hide, private and delete are server state already |

### 6.1 `retrieve` request and answer (graph part)

```
POST /v1/retrieve
{ "project_id": "...", "mode": "prepare" | "live",
  "as_of": "<call start, UTC>",                         // prep: the call start; live: now
  "scope": {"client": "acme", "others": ["globex"]},    // the Mac's decide(), canonical ids (section 5.5)
  "context": {"series": "...", "attendees": ["u:...", "p:..."], "companies": ["Acme"], "title": "...", "terms": [...]},
  "query": "text or null",                              // live: the uncovered question
  "budget": {"k": 6, "chars": 14000, "ms": 1000, "hops": 2}, "include_suggestions": false,
  "exclude": ["<object ids of this call's own files>"] }
-> { "items": [ {"kind": "claim|edge|snippet|entity", "text": "...", "quote": "...", "locator": {...},
                 "from": {"call_id": "...", "owner": "Mike", "said_at": "...", "extractor_id": "..."},
                 "modality": "...", "origin_class": "primary|derived", "confirmations": 2,
                 "conflict_with": null, "why": "item 13 -> blocks -> SSO", "source": "server", "score": 0.0} ],
     "objects": [ {"object_id": "...", "reason": "series|entity|term|recency", "owner": "Mike", "bytes": 0} ],  // prep only
     "truncated": false, "seq": 1234, "ms": 0 }
```

- As built (PB-280, server `RetrieveIn` on team/server-next): the request is flat and refuses extra fields. There is no
  `context` object, no `query` and no `budget`. The live question goes in `title` (its words are matched one by one),
  the context lists are top-level `attendees` and `terms`, and the size is `limit` (live 1..10). Full-text matches come
  back in `selection[]` with `snippet` (live only), graph rows in `items[]` (`entity`, `claim`, `edge`; no `snippet` kind yet).
- `mode=prepare` returns the graph items **and** the object selection of SX3 5.2 (ranked objects with a reason), so G3's
  `auto_sources` becomes one retrieval rule. The Mac downloads only the selection (cap `prep_max_mb`).
- `mode=live` returns at most a few graph items and snippets, no object selection, no `ask_global`, no hops above 1, and
  every item carries `source: "server"` so the UI can flag it (SX3 5.6, G4 requirement).
- `exclude` is the PB-52 `exclude`: the call's own files for G5's "what changed". Rows whose snippet is of an excluded
  object are class **ignored** (the `exclude` line of `graph_class`, section 5.3).

### 6.2 Order of a query (PB-52 section 11.2, moved to SQL)

1. **Access**: `classed_evidence` (section 5.3). A claim or edge passes when at least one evidence row passes and no
   row is denied (the strict classes of section 5.2: other client, revoked, and a call the viewer hid themselves). Quotes, `said_at`, `said_by`, first
   and last said, value, confirmations and the `conflict_with` pair are computed from the passing rows only.
2. **Time**: with `as_of`, a revision is valid when `valid_from <= as_of` and (`valid_to` is null or `valid_to > as_of`);
   snippets need `said_at <= as_of`; a claim is current while a passing row sits on a valid revision; merges, supersedes
   and statuses are replayed from events dated at or before `as_of` (section 4.3). A PM rejection of an extracted claim
   corrects the store, not the world, and applies in every replay (PB-52 section 11.2 step 2). Personal overrides of the
   viewer apply; those of others do not (section 4.6).
3. **Candidates**: Postgres full-text on `graph_snippet.lex` of `pass` rows of `classed_snippet` (`simple` configuration,
   `unaccent`), and `graph_name.lex` of `pass` rows of `classed_name` /
   `alias_norm` against the context's attendees, companies, series and terms. Two active runs of one object revision
   under different `extractor_id`s (section 3.6) can hold two copies of a cited snippet; candidates keep **one snippet
   per `(object_id, object_rev, locator character range)`**, the copy of the newest `extractor_id`, before ranking
   (keyed on the range, not on `ord`, because the chunker may number differently under another rules version; the
   text is encrypted, the locator is not), so a copy never takes a
   second place in the "2 items per source" cap or counts as a duplicate (section 8.4). No vectors (SX3 non-goal), so a question
   in another language than the text is found only through names and aliases, the same weakness PB-52 section 14.2 item 2
   reports for the no-vector run. A Ukrainian stemming dictionary is a server option to verify, not assumed.
4. **Graph step**: from matched entities, up to `hops` steps (a recursive CTE, fan-out per hop capped by `graph_fanout`,
   a named parameter) over accepted edges whose evidence passed 1 and 2 and **whose both ends are visible entities**. An
   entity is visible when at least one claim, edge or name row passes for the viewer, or it has a register or member key
   whose own rows pass. A name or an entity that is not visible is never returned and never appears in a `why` path.
5. **Rank**: full-text rank, entity match, path length, recency, primary confirmations counted by `indep_key`
   (section 4.5); at most 2 items per source. The Postgres rank is `ts_rank_cd`, not the BM25 of SQLite FTS5, so scores
   differ from the local store; whether that is acceptable is decided by the G0 `server` gate (section 8) and decision 10
   below.
6. **Budget**: stop at `k`, `chars` or `ms`, whichever first, and say `truncated`. A statement timeout
   (`graph_query_timeout_ms`) cancels a runaway query and returns the items found so far.

### 6.3 Team search

`POST /v1/search` is the SX3 5.4 team search with graph items added: the same CTE, the same ranking, the footer
`search.team.m1Note` when a member keeps the project in M1. A hit shows a snippet and, for a graph item, the quote and
"from Mike's call, Nov 12". Opening the whole file is the SX3 `open` view. It does not search other projects.

### 6.4 Latency budget

All numbers are **named parameters and targets, none measured**. They are measured first by the G0 `server` variant on a
staging Postgres with synthetic data (section 8), then re-set.

| Parameter | Meaning | Value | Source |
|---|---|---|---|
| `live_fetch_ms` | the Mac's deadline for `retrieve mode=live`, network included; the tip never waits for it | 800 | SX3 5.3 |
| `live_server_ms` | the server's share of it (query only) | target 250, not measured | this spec; leaves the rest for TLS and the network |
| `live_slice_ms` | `search(mode="live")` on the local slice file | 150 | PB-52 11.4, PB-54 |
| `prep_retrieve_ms` | server time of `retrieve mode=prep` | target 2000, not measured | this spec |
| `slice_build_ms` | server time to build and stream a slice of `slice_max_items` | target 3000, not measured | this spec |
| `slice_max_items` | cap on items in a slice | named parameter, no value yet (S2 calibrates) | SX3 5.3 |
| `graph_query_timeout_ms` | statement timeout of a graph query | 1500, not measured | this spec |
| `slice_poll_s` | how often an open call asks for removal changes | 60, not measured | this spec |
| `ingest_p95_ms` | one batch of `ingest_max_items` | target 5000, not measured | this spec |

Rules: the live fallback never blocks a tip (SX3 5.3: a late answer is dropped); a server miss is silent; the query is
always bounded by `k`, `chars` and the timeout. Index design to reach the targets: `GIN(lex)`; btree on
`(project_id, state, owner_id)`, `(call_id)`, `(snippet_id)` and `(target, target_id)`; the visibility CTE joins on
columns that are already denormalized (no per-row call lookup). The first measurement decides whether materialized
per-project views are needed; none is assumed.

## 7. The graph slice for a call

### 7.1 What it is

A **viewer-specific, bounded, read-only export** of the project graph, built by the server and loaded by the Mac into the
temporary SQLite file of the PB-52 schema, so the live lookup (PB-52 section 11.4, PB-54) runs on local data and the
call needs no server for its normal tips. In M2 the file lives in the workspace and is wiped after the call (SX3 4.2).

### 7.2 Contents and selection

```
POST /v1/graph/slice  { project_id, as_of, scope, context, max_items, since_seq?, sel_hash?, export? = "own" }
-> application/x-ndjson, gzip:
   line 1: {"header": {"seq", "full", "sel_hash", "fold_version", "rules_versions", "generated_at", "items",
                       "truncated", "client_list", "members"}}
   then:   {"snippet": ...} {"entity": ...} {"name": ...} {"claim": ...} {"edge": ...} {"evidence": ...} {"merge": ...}
           (a delta adds {"removed": {"kind", "ref"}} lines; every owned row, snippets included, carries its own
            run_id or ref, owner_id, call_id, object_id)
```

- Only rows that pass section 5 **for this viewer**: the project's non-private shared-kind graph items, plus the viewer's
  own items including private ones. The server resolves entity names, claim values and quotes for the viewer and writes
  them as plain text over TLS (it can unwrap the owners' DEKs, SX3 3.1; one unwrap per distinct owner per request).
- **Selection** is by relevance to the call, not "everything": seeds from the context (attendees, companies, series,
  terms) through names and keys, then `hops` steps, then the newest items of those entities, ranked by the section 6.2
  rank, cut at `slice_max_items` (SX3 5.3: beyond it the server keeps the most relevant). `truncated` says so; the call
  then relies on the `retrieve live` fallback for the rest.
- **Snippets** are only the ones cited by an included evidence or name row (the quote anchor with its neighbours), not
  whole transcripts. Each snippet line is the copy of the run that cites it (section 3.6). **One run per object
  revision**: when a revision has active runs under several `extractor_id`s, the slice takes only the run of the newest
  `extractor_id` (a complete extraction of the same unit), so a slice never holds two copies of a snippet. A delta that
  brings a newer extractor's run of a revision adds a `removed {"kind": "run"}` line for each older active run of that
  revision (a no-op on a Mac that does not hold it), so the old slice plus the delta still equals a full slice.
  The material of the call is downloaded separately as objects (SX3 5.2).
- **No vectors** are in the slice (the server has none). Decision 3 decides how live lookup behaves without them.
- The loader writes the G2 tables and fills the G2 cache columns (`claim.said_at`, `entity.name`, ...) from the
  viewer-computed values, creating a synthetic `source` per object and a synthetic `revision` per run of an object
  revision (`uri = server:<object id>`), so the local `UNIQUE (revision_id, ord)` of PB-52 never meets two runs' copies
  and a run removal deletes exactly that revision's rows. A delta is applied removals first, then additions, in one
  local transaction. The local live reader is unchanged. The local client-scope check still runs on the marks (defense in depth).
- `export = own` (a field of the same request, not the client `scope`: no cap, private included, the person's own active
  runs only) is the same endpoint; it feeds the **M3 read-only graph file** (SX3 1A.4) and the download of M2 or M3 to M1 (SX3 1A.3).

### 7.3 Version

`graph_project.seq` is bumped, under the advisory lock of section 3.2, by every run activation, override, merge event,
register projection and `graph_change` row. Everything a delta needs therefore carries a `seq` stamped in lock order:

| What changed | Where its `seq` is |
|---|---|
| a run activated (new rows) | `graph_run.seq`; its rows are the run's rows |
| a run superseded or deleted (rows gone) | a `run_superseded` or `run_deleted` change |
| a register item projected or retired (section 3.7) | the register rows' own `seq`; a `register_retired` change |
| an override or a merge event | its own `seq`; one that applies to the viewer makes the refresh a full slice |
| a call made private, hidden, deleted, an object revoked, an owner removed | a removal change (section 7.4) |
| a call made public or unhidden, an object restored, an owner added back | a return change |
| a revision closed (`valid_to` set by a newer revision) | a `revision_closed` change |
| the client list, `fold_version` | a `client_list` or `fold_version` change; also sets `graph_project.full_seq` |

The slice header carries the `seq` it was built at, `truncated`, and `sel_hash`: a hash of the selected entity ids
(after merges) and of the request's `context` and `scope`. The Mac sends `seq` back as `base_seq` in an ingest (a hint,
section 3.1) and, with `sel_hash`, as `since_seq` to refresh a slice of a prepared call within `workspace_max_days`
(SX3 4.2). The server's fold never depends on `base_seq`.

For a refresh the server **re-runs the selection** of section 7.2 at the current `seq` and compares its `sel_hash` with
the Mac's. It answers a **full slice** (header `full: true`) when any of these hold:

- the selected entity set, the `context` or the `scope` differ (`sel_hash` differs): a new edge, name or merge made other
  entities reachable, or some fell out;
- the old or the new slice is `truncated`;
- `full_seq > since_seq` (client list, `fold_version`);
- an override or merge event that applies to this viewer (project scope, or their own personal one) has a `seq` above
  `since_seq`;
- the viewer's membership or `member_since` changed after `since_seq`;
- `since_seq` is older than the change-feed retention (`graph_change_days`, named parameter, not set).

Otherwise it answers a **delta** (header `full: false`), restricted to the selected entities and passed through section
5 for this viewer: the rows of runs activated after `since_seq` and register rows stamped after it, each only where it
touches a selected entity; the removal changes after it (section 7.4); and for each return or `revision_closed` change
after it, the current rows of that call, object or owner (`member_back`) for the selected entities. Every row in a slice or delta, snippets
included, carries its own `run_id` (or the register `ref`), its `owner_id`, `call_id` and `object_id`, so the Mac can
apply a removal change to exactly the rows it names: a `run_superseded` removes the old run's snippets, evidence and
names, and the new run's activation delivers its own snippet copies in the same delta; a `member_left` removes that
owner's rows. Under these conditions the old slice with the delta applied has the same rows as a full slice built at
the new `seq` (test 11.5); in every other case the server does not try and sends the full slice.

### 7.4 Changes during a call: hide, private, delete, revoke, leave

The tip path makes no network call (PB-52 11.4, SX3 5.3). A change that lands while a call is open reaches the slice in
two ways:

- **A background poll**, `GET /v1/graph/changes?since=<seq>` every `slice_poll_s`: the removal changes `call_private`,
  `call_hidden`, `call_deleted`, `object_revoked`, `member_left` (an owner who left the organization or was removed from
  the project), `run_superseded`, `run_deleted`, `register_retired`. The app deletes the named call's, object's, run's or
owner's (`member_left`, matched on the rows' `owner_id`) rows from
  the temporary file (the same operation PB-52 requires of G4 for a hide or revoke) before the next tip. The poll is a
  background request, never on the tip's critical path; an unreachable server skips it silently.
- **Which viewer gets which change.** A change is part of a viewer's feed (and of a delta) only when the call, object
  or run it names had rows that passed `graph_class` for that viewer just before the change: the viewer owns it, or it
  was of a shared kind, not private, not hidden and its owner a member. A `run_superseded`, `call_deleted` or
  `call_hidden` of a private call, of an owner-only object, or of a call already hidden is therefore never sent to a
  colleague, so the feed cannot tell anyone that such a call exists. A return change follows the same rule after the
  change. `client_list` and `fold_version` carry no call or object and only set `full_seq`.
- **The author's own Mac** applies its own hide, private flip and revoke locally at once (it knows), as PB-52 does.

Known limit, stated plainly: until the next successful poll, a colleague's open call can quote an item that has just been
made private or hidden, for at most `slice_poll_s` plus an outage. After the call the workspace is wiped, so nothing
stays. Everything the person was allowed to see when the slice was built is, by definition, already seen by them.

## 8. G0 gold set and CQ metrics against the server graph

Extraction is unchanged and still on the Mac, so the prompt, schema, rules, evidence model, gold set and CQ definitions
carry over (SX3 5.6). What is new is the store and the search implementation, and **team** behavior.

### 8.1 Store interface and variants

SX3 5.6 splits the evidence code behind a store interface (`fold`, `find_quote`, `claim_nkey`, `visible_entities`,
`search`). The Postgres store is its second implementation. The four G0 variants of SX3 5.6 run on the same fixtures and
the same gold hash:

1. `sqlite`: today's; also the M1 product path and the M3 graph file; its own gate.
2. `server`: the **extracted fixture is ingested through the real `graph/ingest` endpoint** of a staging Postgres and
   queried through `retrieve` and `search`. No column may regress against `sqlite` (PB-52 G0 gate wording).
3. `slice`: the viewer's slice is downloaded, loaded into the temporary SQLite and queried in live mode; the same answers
   as `server` for the covered questions, `live_slice_ms` met.
4. `retrieval`: for each gold question the gold evidence is inside the server's preparation selection (recall at the
   selection size).

The bench is the caller, not a model: it replays the checked-in extraction fixture (PB-52 section 14.1) through the same
validators (PB-52 8.4 plus the section 3.3 server checks). No real calls, no model call (D57: G0 stays synthetic).

### 8.2 Two synthetic members

To measure team behavior the bench splits the fixture's calls and files between two synthetic members, **Mike** (owner of
the first set) and **Emily** (owner of the second), plus **Sam**, a project member with no calls. It ingests each member's
batches under that member's session. The single-member numbers of `sqlite` and `server` must be equal (same gold, same
answers) before the two-member rows are read.

### 8.3 Gold for the team (a new version, gold v3)

Gold v2 is frozen (PB-52 section 14.2 freeze: its `sha256` is in every results file). Team rows are **gold v3**: v2 plus
the rows below, with its own hash and its own extraction fixture recorded once on a cheap route. Each row carries
`needs:` like PB-52. All invented, American names, same two clients.

1. **Colleague's fact visible**: Sam asks what Mike's non-private call established; the answer quotes it and says
   "from Mike's call".
2. **Private never leaks**: a fact only in Emily's private call; Sam and Mike never get it, as a snippet, claim, edge,
   entity name, alias or slice row. Emily gets it.
3. **Ignored, not denied**: a fact stated in Emily's private call **and** in Mike's call: Sam still gets it, quoted from
   Mike's call only, dated by Mike's call.
4. **Owner-only kinds**: a fact only in Emily's brief or researched page: never visible to Mike or Sam.
5. **Independent confirmation**: the same meeting recorded by both (before and after the meeting-group
   confirmation: two sources, then one); the same shared file uploaded by both counts once.
6. **Conflict**: Mike's call confirms a due date, Emily's call proposes another: both returned, labelled, confirmed first,
   nothing overwritten.
7. **Different folder trees**: Mike's `docs/acme` and Emily's `clients/acme-corp` for one client: an Acme call sees both;
   a Globex call sees neither; an unmapped slug is not visible to anyone but its own client scope.
8. **Hide**: Emily hides a call; Sam's results lose it (decision 8) and a claim also evidenced by Mike's call stays.
9. **Membership**: Sam is removed; he gets nothing at once. Mike leaves the organization: his calls leave the project's
   results, claims only he stated vanish, shared ones stay, and his rebuild in the personal organization answers the same.
   Emily is removed from the project but stays in the organization: her calls' rows vanish for Mike and Sam and come
   back when she is added again (decision 12).
10. **History for a new member** (decision 11): a member added after the calls sees them or does not, per the decision.

### 8.4 New metrics (added to the results JSON next to PB-52 section 14.3)

| Metric | Meaning | Must be |
|---|---|---|
| Cross-owner leaks | items from another member's private call, owner-only kind or not-yet-visible history, in any viewer's result or slice | 0 |
| Cross-client leaks (server) | PB-70 leaks with members' differing folder trees | 0 |
| Shared facts kept | a fact held by a hidden or private call and a visible one still answered | 100% |
| Server quote validity | returned quotes verbatim at their locator, text objects | 100% |
| Fold idempotency | graph after the runs in any order, a batch sent twice (same or another `ingest_id`) and a run superseded by an identical run, compared with a canonical dump (rows of active runs only, snippets included; no `run_id`, `ingest_id`, row or snippet ids or `seq`, a citation written as the snippet's `(object_id, object_rev, ord)`; superseded and expired rows left out) | identical |
| Rebuild equality | graph rebuilt from `graph_batch` against the live graph | identical |
| Slice vs server | answers of `slice` against `server` for covered questions | equal |
| Slice size | items, bytes, `truncated`, build ms at `slice_max_items` | reported |
| p50 / p95 ms | `retrieve prep`, `retrieve live`, slice build, on the small and scale sets, 2 and 10 synthetic members | reported against section 6.4 |

Existing columns stay: coverage, leaks, live answer, answer text, duplicates, wrong identity, hop and paraphrase rates,
excluded leaks, future leaks, index cost.

### 8.5 CQ and telemetry

CQ1 to CQ5 score the person's calls on the Mac from the workspace files before the wipe and send events, never content
(SX3 5.6). This spec adds to the events: `graph_store = server`, `source_mix` (own and colleague items used),
`slice_items`, `slice_truncated`, `uncovered_fetch` (asked, answered in time, shown, dropped), `fetch_ms`, and the
project's `storage_mode`, so a regression splits by release, route, store and mode on the CQ5 console page. The server
logs counts and latency only, no content.

### 8.6 Release gate

The same `extractor_id` and gold hash on both sides; `sqlite` and `server` and `slice` and `retrieval` green; zero
cross-owner and cross-client leaks; fold idempotency and rebuild equality identical; the section 6.4 targets met or
re-set with the measured number written down.

## 9. Migration of existing local graphs

This is step 3 of SX3 section 6 and step 3 of 8.2, in detail. It runs per project when it moves from M1 to M2 or M3
(SX3 1A.3). A project that stays in M1 keeps its local graph and is not on the server.

1. **Order.** Objects first (calls, files; each `verified_at` set), then the graph. The server's ownership and content-hash
   checks (section 3.3) need the objects.
2. **Export on the Mac.** A CLI command (`evidence export-batch`, working name, same JSON interface as PB-52 section
   11.6) turns the local SQLite into runs, one per source revision and `extractor_id` (a unit, section 3.6), each sent as one or
   more batches, with the section 3.4 key
   translation: `me` and voice-library names become `u:` keys through the roster (names with no member become `p:`),
   local `c-`, `d-`, `r-` ids become D40 server ids through the local map, or `x:<owner>:<id>` when the sync has not yet
   assigned one. **Voice data is never exported.**
3. **What is excluded before upload.** Sources in `state` `excluded`, `revoked` or `deleted`, hidden calls (the app also
   sets the server's call hidden state before the upload, so they are never visible between the two steps), and files
   under the sync exclusions (they have no object, so the server would reject them anyway). Their rows are not exported.
4. **Quote validation.** The server validates every quote against the uploaded object (section 3.5). A batch for a
   revision whose `content_hash` differs (the file changed after the local extraction) is rejected for that revision and
   the revision is queued for lazy re-extraction on the owner's Mac (SX3 5.5). Rejected counts are shown in the dry run
   and after.
5. **Overrides.** Local `pm_override` rows become `graph_override` with `by_user` the person and `scope = personal`;
   register events are already the D40 path. A person's local PM edits therefore keep winning **for them**, and never
   silently become another member's truth (decision 1).
6. **Several members' stores.** Each member's Mac migrates its own project material. The server folds them by section 4.1;
   duplicates (the same shared file extracted on both Macs) become one entity set with two evidence groups and one
   `indep_key` (section 4.5), not two confirmations. A member who stays in M1 contributes nothing (SX3 1A.2).
7. **Verify, then delete.** The ingest counts (accepted and rejected per class) must match the export manifest minus the
   listed rejects; only then does SX3 8.2 step 3 pass, and the local store is removed (M2) or replaced by the read-only
   graph file (M3), after the server confirms (SX3 6, item 3). Calls with no local extraction are backfilled lazily by the
   owner's Mac (SX3 5.5; its open question 5 decides automatic or on request).
8. **Back to M1.** SX3 1A.3: `slice export=own` downloads the person's own batches into a new local store in the G2 schema;
   their personal overrides come with them; colleagues' items stay on the server; only then the person's graph rows are
   deleted by section 4.7. Claims that a colleague also evidenced stay for the colleague.
9. **Rollback of a bad ingest.** A run is the unit: `graph_run.state = deleted` retires its batches and rows, its own
   snippets included and no other run's (a `run_deleted` change); a run that never completed expires (section 3.6). No migration step is
   irreversible before the local store is removed.

## 10. Cost and limits

No money figure is given (prices are parameters of SX3 9.1, not verified). Quantities come from PB-52 and SX3; anything
else says "not measured".

- **Server AI cost: none** (SX3 decision 19). **AI cost for team context** moves to the Mac: the extraction catalog (PB-52
  section 8.3) can now hold project-wide entities, so its token size grows with team size and history; it keeps its
  PB-52 cap, and the slice cut (`slice_max_items`) is what bounds it. S3 of PB-52 measures catalog tokens; this spec adds a
  10-member project to that measurement.
- **Storage.** Graph rows are Postgres rows, not bucket objects, and follow the Postgres backup (SX3 2.2). They do not count
  in `text_mb` (SX3 9.4: "the graph, the index and backups do not count"). That leaves them unbounded by quota, so the
  limits below are safety caps (decision 9 below). Size drivers: cited snippets (at most about 1800 characters each, PB-52
  section 5.2) plus lexemes plus indexes, held once per run (section 3.6), so a re-extraction doubles a unit's snippet
  text until the vacuum removes the superseded copy, and coexisting extractor versions keep one copy each; evidence quotes (at most 300 characters); name observations; `graph_batch`
  (a compressed copy, decision 7); per segment at most 40 entities, 60 claims and 60 relations (PB-52 8.4). Rows per call
  and bytes per row are **not measured**; S2 reports them on the scale set and with 10 members over 12 months of
  synthetic calls.
- **Limits (named parameters; values are to calibrate):**

| Parameter | Meaning | Value |
|---|---|---|
| `ingest_max_items`, `ingest_max_mb` | one batch | not set; S2 |
| `graph_rows_max_call` | evidence rows one call may add | not set; S2 |
| `graph_rows_max_project` | all rows of one project | not set; S2 |
| `graph_ingest_rate` | batches per user per hour | not set |
| `slice_max_items` | items in a slice | not set (SX3 5.3) |
| `prep_max_mb` | download per preparation | not set (SX3 5.2) |
| `graph_fanout`, `hops` | graph step | proposal 20 per hop, hops 2 (prep) and 1 (live), not measured |
| `graph_query_timeout_ms` | statement timeout | 1500, not measured |
| `ingest_run_ttl` | how long a run may stay `staging` before it expires (section 3.6) | proposal 24 hours, not measured |
| `graph_change_days` | how long `graph_change` rows are kept for deltas and polls (section 7.3) | not set |

- **At a cap**: the server answers `413` with the counts; the Mac splits by segment or keeps the batch `pending`
  (SX3 4.3: a pending file is never wiped) and the owner sees the reason. Nothing is silently dropped.
- **Postgres load**: ingest is a transaction of upserts; query is read-only with a statement timeout; the advisory lock
  covers only the short activation and `seq` step (section 3.2). The API server is one host today; SX3 9.3 names graph
  queries and retrieval as new, unmeasured load on it and plans the 8 GB step above about 20 active seats; whether graph
  load needs the next size step is an input from the first measurement, not a design change.
- **Retention.** The graph keeps what the text keeps (SX3 decision 11: text kept, recordings 90 days). A recording's expiry
  does not touch the graph. `history_months` limits what the server shows, not what it keeps (SX3 4.5), and applies to
  graph results the same way.

## 11. Tests

All on a staging Postgres and **synthetic data only** (no real calls, no real clients). They are listed here so the build
steps know the bar; none is written in this step.

### 11.1 Unit and contract

- `normalize_v1` parity: one vector file, run in the recorder and the server suites.
- `rules/evidence.yaml` and `evidence_schema.json` parity with the pinned `graph_rules` rows; enums and hedge word lists.
- Server checks of section 3.3, one test each: schema, enum, quote not found, quote across a snippet edge, cap, modality
  guard (derived `confirmation` becomes `statement`; a hedge word makes a `proposal`), client check, vector-like field
  rejected, `rules_too_old`, an object of another owner, an object not yet verified (`425`), a changed `content_hash`.
- Key translation (section 3.4): `me` becomes the uploader's `u:`, an unknown speaker becomes `p:`, the Mac's `e-` id is
  recomputed, `x:` becomes the D40 key by a `same` merge event.

### 11.2 Fold properties

- **Idempotent**: the same batch twice under the same `ingest_id`, and the same part of a run under another `ingest_id`,
  write nothing new; a changed payload under a held `(run_id, part)` is `409 part_differs`; a run that supersedes an
  identical run gives the same canonical dump (section 8.4) after activation.
- **Order independent**: the batches of 3 synthetic members in every permutation (a seeded sample for large sets) give an
  identical canonical dump.
- **Concurrent**: two members ingesting overlapping entities at the same time (parallel transactions) give no duplicate
  and no deadlock; the advisory lock never covers a row upsert.
- **Atomic**: a failure injected at every statement of an ingest leaves nothing partial; a run of 3 parts that
  supersedes an active run shows the old run (and nothing of the new) after parts 1 and 2, the new run (and nothing of
  the old) after part 3, never neither and never a mix; a run abandoned after part 2 expires and the old run stays.
- **Runs never share snippets**: run A of a unit uploads part 1 and is abandoned (after a `409 part_differs` or
  `409 supersedes_stale`); run B of the same unit, citing the same snippet text, uploads all parts and activates; then A
  expires and the vacuum runs. B's snippets, evidence and names are all still `active` and the canonical dump equals the
  one before the expiry. Also: a run superseded by an identical run leaves the unit findable by full-text (section 6.2
  step 3) and the canonical dump identical; a constraint test rejects an evidence or name row citing a snippet of
  another run.
- **Last parts in parallel**: the last two parts of a run committed in parallel transactions always activate the run
  exactly once.
- **Visibility during staging**: a call hidden (or an object revoked) while its run is staging; after activation the
  run's rows are `hidden` (or `revoked`), never `active`. A call deleted while its run is staging: its staged rows are
  gone in the delete's transaction and the next part gets `409 run_deleted`.
- **Seq order**: under concurrent activations, events and register writes, no row or event commits with a `seq` at or
  below one a reader has already seen.
- **Rebuild equality**: a replay of the batches of active runs equals the live graph; a `fold_version` bump changes only joins.

### 11.3 Visibility matrix (the main security test)

Three synthetic members (Mike, Emily, Sam) and an outsider with no membership, one org, two projects, two clients, every
row kind (transcript, notes, project file, brief, sheet, web page, Google copy, register file) and every state (staged,
active, private, hidden, revoked, deleted, superseded), an owner removed from the project, an `exclude` list and the
`graph_history_from_join` policy on and off. For every viewer and every endpoint (`retrieve prep`, `retrieve live`,
`search`, `slice`, `entity`, `changes`) the test asserts the exact set of visible rows against a table of expectations,
including a **claim with one private and one public row**, an **edge in two clients' files** (strict), `conflict` pairs,
and `why` paths that never pass through an invisible entity. Also: the copies `vis_class`, `private` and `state` equal
their source after every state change (the `state` of staged and superseded rows excepted, section 2.2, and set from
the source at activation); RLS blocks a direct query with another org's session; a lead role gets no graph
rows; the outsider gets nothing.

### 11.4 Deletion, leaving and keys

Delete a call: its snippets, evidence, names and batches are gone in the same transaction as `deleted_at`; a shared claim
stays with its other owner's rows and recounts its confirmations. Crypto-delete of one person (DEK destroyed): only their
rows become unreadable and nobody else's text is damaged. Leaving an organization: the move job re-projects their
batches in the personal organization, the old project loses only their evidence. M2 to M1: download, verify, then delete.
Slice: one DEK unwrap per owner per request.

### 11.5 Slice and live

The slice equals `retrieve` for covered questions; selection order and the cut at `slice_max_items`; under the
conditions of section 7.3, the old slice plus a `since_seq` delta has the same rows as a full slice at the new `seq`
(for every kind of the section 7.3 table, a return change included, and a `run_superseded` by an identical run whose
delta must deliver the new run's snippet copies, and a newer `extractor_id` run of a revision the slice holds, whose
delta must remove the older run), and each listed exception gets `full: true`; a `member_left` applied
to an open slice removes exactly that owner's rows; a
removal change applied to a temporary file removes the call from the local live answers before the next
tip; a poll that fails changes nothing; the local live reader returns within `live_slice_ms` on the scale set; the
`retrieve live` fallback never blocks (a late answer is dropped) and its items are flagged `server`.

### 11.6 Migration

Local SQLite to batches to server to slice to the same G0 answers (the `sqlite`, `server`, `slice` triple on the same
fixture); a changed file rejected by `content_hash`; excluded and hidden sources never leave the Mac; counts match the
manifest; the local store is kept until the match; two members' stores of one project fold to one graph; the way back
to M1 restores a store in the G2 schema with the person's own items.

### 11.7 Load (staging)

2 and 10 synthetic members, 12 months of synthetic calls, the scale set's noise: p50 and p95 of every section 6.4 row;
ingest p95; slice build; Postgres memory and the effect of a vacuum run on query latency.

## 12. Risks

| Risk | Mitigation |
|---|---|
| A member's Mac uploads wrong or fabricated claims | ownership check (own objects only), server quote check, modality guard; a wrong interpretation stays tagged to its owner and call, conflicts are shown, not resolved silently |
| Colleagues' text reaching the preparing person's AI account | inherent in SX3 decisions 7b and 10 (SX3 3.2, open question 3 there); the graph text is **untrusted data** for the prompt, never instructions |
| Another member's private fact leaks through structure (an edge or an entity name) | no cache on shared rows; every returned field is computed from passing rows; the visibility matrix test (11.3) |
| Server operator reads lexemes | accepted in SX3 3.3 and its open question 1; display text stays [enc] |
| Ranking differs from SQLite BM25 and G0 regresses | measured by the `server` variant; decision 10 |
| Slice shows an item made private seconds ago | change-feed poll; stated limit in 7.4 |
| Canonical client list unmaintained | fail closed: coverage loss, never a leak (5.5); decision 5 |
| `graph_batch` adds a second copy of graph content | compressed; caps; decision 7 |
| The server repo differs from the SX3 description | all names are working names; step S1 starts by reading the server code and correcting this spec |

## 13. Build steps (for planning, not part of this step)

- **S1** Tables, RLS, trigger copies of visibility, `graph/ingest` with the section 3.3 checks, fold, vacuum, rebuild.
  Tests 11.1 to 11.4.
- **S2** `retrieve`, `search`, entity card, the visibility CTE and the latency indexes; the scale set and the measured
  numbers that fill the parameters of sections 6.4 and 10.
- **S3** Slice, changes feed, the loader into the PB-52 schema (Mac), the live fallback; tests 11.5.
- **S4** Overrides and merge events with the D40 authority; the canonical client list; meeting groups.
- **S5** G0 variants `server`, `slice`, `retrieval`, gold v3 and its fixture, the new metrics; the migration command and
  test 11.6.

Each step is its own task with its own review; the visibility matrix is the gate of S1 and S2.

## Підсумок українською

Командний граф на сервері (G7) зберігає граф проєкту в Postgres (за організацією й проєктом) і запитує його без AI.
Видобування лишається на Маку, що записав дзвінок, з AI-акаунтом людини. Мак вантажить на сервер пакет (`graph/ingest`),
а сервер перевіряє кожну цитату проти збереженого тексту, бере видимість з дзвінка, а не від клієнта, і зводить
сутності за детермінованими ключами: учасники `u:`, задачі, рішення й ризики за id спільних реєстрів D40, решта
`e-<sha1>`. Головний принцип: спільні рядки (сутність, твердження, зв'язок) тримають лише ключ, а увесь зміст,
видимість і шифрування лежать на рядках, що належать одному дзвінку чи об'єкту (сніпет, доказ, ім'я, пакет). Тому
приватний дзвінок, приховування, видалення чи вихід колеги не ламають чужі рядки: те, що бачить людина, рахується
лише з рядків, що для неї проходять. Права: членство в проєкті на момент запиту, приватні дзвінки лише власнику, лід
графа не бачить. Клієнтський скоуп PB-70 діє через канонічний список клієнтів проєкту, а невідоме ім'я закрите за
замовчуванням. Конфлікти не перезаписуються: показуються обидва твердження з цитатами й походженням. Для дзвінка Мак
завантажує зріз графа (обмежений `slice_max_items`, без векторів) у тимчасовий SQLite у схемі G2; зміни під час
дзвінка (приватний, прихований, видалений) доходять фоновим опитуванням. G0 крутиться на сервері через справжній
ендпоінт з двома синтетичними учасниками, командні питання входять у золоту версію 3. Міграція вантажить уже
видобуті локальні графи без нової вартості, з перевіркою цитат і лічильників. Ліміти й затримки названі
параметрами і ще не виміряні. Одиниця заміни - прогін (run) одного об'єкта й екстрактора: його пакети невидимі, доки
не прийде останній, і тоді старий прогін змінюється новим в одній транзакції. Рядки учасника, якого прибрали з
проєкту, ховаються від інших (закрито за замовчуванням), а дельта зрізу будується з `seq`, які ставляться під одним
блокуванням. Нижче 12 рішень для Bohdan.

## Decisions for Bohdan

Each decision has a recommendation. Nothing here reopens SX3 decisions 10 and 19, the three modes, no server AI or no
server vectors. Decision 11 only asks whether an organization may **narrow** SX3 decision 10 for history; with the
recommended default, SX3 decision 10 applies unchanged.

**1. Who may change the shared graph when several people are on a project?**
Why it arises: PB-52 says the PM's edits always win, which is clear for one person. In a project a confirm, reject,
merge or supersede by Mike changes what Emily sees.
Options: (a) a personal overlay by default (it changes only the editor's results), promotion to the project by the
project owner or organization admin; tasks, decisions and risks follow the D40 authority; (b) every member's edit is a
project edit, last write wins, audited; (c) only the project owner edits the graph.
Recommendation: (a). It keeps "my edits win" true for each person, never lets one member silently rewrite another's
view, and reuses the D40 authority for registers.

**2. Topic summaries and global questions ("what happened with SSO since October") in M2 and M3.**
Why it arises: PB-52 stores topic summaries written by a model. The server has no AI, and a summary over colleagues'
text, written on one person's AI account, has no single owner or visibility.
Options: (a) no stored summaries on the server in this release; the Mac builds a summary on demand from the slice, on the
person's own AI account, and shows it without storing it; (b) the Mac stores a summary on the server, scoped to its author,
shown to others only per sentence when every claim it cites passes for them; (c) a project curator's Mac writes shared
summaries.
Recommendation: (a) for the first release (nothing new to protect, no stale summary), with (b) as a later step if the
cost of asking again proves high.

**3. Live lookup without vectors in the slice.**
Why it arises: the server has no vectors (SX3 non-goal), so the slice has none; PB-52 live mode uses stored vectors between
rows (alias against snippet), which would be lost.
Options: (a) live mode runs on names, aliases and full-text only; (b) the Mac embeds the slice's items locally (bge-m3)
in the background after the slice arrives, into the temporary file only (time and battery not measured, capped by
`slice_max_items`); (c) the server stores Mac-computed vectors (excluded by SX3's non-goal, listed only for completeness).
Recommendation: (a) at first, measure the G0 `slice` variant against `sqlite`, and add (b) only if the answer rate
drops.

**4. Two members record the same meeting: group the calls automatically?**
Why it arises: two transcripts of one meeting would count as two independent confirmations.
Options: (a) the server proposes a meeting group (time overlap, shared attendee or calendar event id) and the call owners
or the project owner confirm; (b) group automatically when the calendar event id matches, otherwise propose; (c) never
group, count as two.
Recommendation: (b). A matching calendar event id is a strong signal; everything weaker waits for a person.

**5. Who maintains the canonical client list of a multi-client project?**
Why it arises: members' folder trees name clients differently, and the server has no tree. Section 5.5 fails closed, so an
unmapped name costs coverage.
Options: (a) suggested automatically from uploads, confirmed by the project owner or the call's owner; (b) set only by the
project owner; (c) fully automatic by name similarity.
Recommendation: (a). Automatic confirmation by similarity could join two real clients and leak between them.

**6. Extracted text of binary project files (pdf, docx, pptx, xlsx and others).**
Why it arises: for these files the Mac's readers produce the text. SX3 3.3 says the server reads project files for the
full-text index but not how it reads binary formats, and the server code was not read for this spec: **whether the
server has readers for them, and whether their text equals the Mac's, is to verify**. If it has none, the server cannot
verify such quotes, and the full-text index cannot hold these files either. If it has readers whose text equals the
Mac's, this decision is not needed.
Options: (a) the Mac uploads the extracted text as a derived object (`text_extract`) with the same visibility as the file,
counted as text; (b) the server gets its own readers (a new dependency and attack surface); (c) quotes from binary files
stay `verified = client` and are not full-text indexed.
Recommendation: (a). It is small, keeps the server simple, and makes quote verification and search uniform.

**7. Keep the raw validated batches (`graph_batch`)?**
Why it arises: they make a fold-rules change a rebuild, make moving a person's calls between organizations exact, and make
deletes exact; they cost one more compressed copy of the graph.
Options: (a) keep them (encrypted with the owner's DEK); (b) keep none, move or rebuild rows by `UPDATE` and by asking the
owners' Macs to re-extract.
Recommendation: (a). Re-extraction costs the person AI money and is impossible for a person who has left.

**8. Does one member hiding a call also remove it from colleagues' results?**
Why it arises: "hide" on Home is today a personal list action; on a shared graph its meaning is open. Private is the
existing way to keep a call from colleagues.
Options: (a) hide excludes the call from everyone's graph results, claims also evidenced elsewhere stay; (b) hide affects
only the owner's results; (c) hide is removed for M2 and M3 projects in favor of private.
Recommendation: (a). A person who hides a call is saying "do not use this", and wrongly keeping it visible costs more
than wrongly hiding it. The app text must say so.

**9. Graph limits and quota.**
Why it arises: the graph does not count in `text_mb` (SX3 9.4), so nothing bounds it today.
Options: (a) safety caps per call and per project only (section 10), values set after S2 measures; (b) count the graph in
`text_mb`; (c) a separate `graph_mb` quota in the staff console.
Recommendation: (a) now, with (c) as a later console field if the first measurements show a heavy project. (b) would
charge twice for text the person already pays for.

**10. Ranking on the server: accept `ts_rank_cd` or add a BM25 extension.**
Why it arises: SQLite FTS5 ranks by BM25; the Postgres built-in ranking differs, and the G0 `server` gate allows no
regression. A BM25 extension is a new dependency on a self-run Postgres (availability to verify).
Options: (a) built-in `ts_rank_cd`, measure with G0, adjust weights; (b) a BM25 extension from the start; (c) rank the top
candidates again in the application with a BM25 formula over the lexemes.
Recommendation: (a), then (c) if G0 shows a regression; (b) only if both fail. Decide after the first G0 `server` run.

**11. May an organization limit what a newly added member sees of the project's history?**
Why it arises: SX3 decision 10 gives members the material of the project, and nothing in SX3 says whether that includes calls
recorded before the member joined. This is an optional narrowing, not a change of SX3 decision 10.
Options: (a) no limit, a new member sees the full non-private history (SX3 decision 10 and D40 as they are, where a new
member sees the project registers); (b) always only from the join date forward; (c) an organization policy
`graph_history_from_join`, off by default, which turns (b) on for that organization.
Recommendation: (c) with the default off, so SX3 decision 10 holds unchanged. It is one `member_since` comparison in the
visibility expression and lets a cautious organization choose (b) without a release.

**12. A member removed from a project but still in the organization: do their calls stay in the project's graph?**
Why it arises: SX3 3.2 says what happens when a person leaves the organization (the move job), not when they are only
removed from one project. Their calls and uploaded files still belong to the project, so the choice is open. Section 5.3
fails closed until it is decided; the D40 Tracker behavior for the same case is to verify against the server code.
Options: (a) hide the person's rows from the others while they are not a member, show them again if they are added back
(the current text); (b) keep everything the person contributed visible to the remaining members, as project material;
(c) keep register items (tasks, decisions, risks) visible, as the Tracker may already do, and hide calls and files.
Recommendation: (a) for the first release: it cannot show more than the person would expect after removal, and it is one
line of `graph_class`. Move to (c) if the server check shows the Tracker keeps such items, so the graph and the Tracker do
not disagree.
