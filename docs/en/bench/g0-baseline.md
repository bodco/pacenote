# GraphRAG G0: call context benchmark, baseline

PB-50. A synthetic benchmark of the context Pacenote assembles for a call, so every later GraphRAG step (G1 identity,
G2 evidence store, G3 preparation, G4 live, G5 after the call) shows with numbers that the context got better, not
just different. Ukrainian version: [docs/uk/bench/g0-baseline.md](../../uk/bench/g0-baseline.md).

## Baseline (variant A, the current code, 2026-11-23)

| Target | Prep coverage | Prep leaks | Live answer rate | Answer text in top | Live leaks | Lookup p50 ms | Lookup p95 ms | Duplicates | Wrong identity | Item 13 cross-client | False agreed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| acme-weekly-status-2026-11-17 | 75.0% | 4 | 100.0% | 50.0% | 2 | 0.31 | 0.41 | 3 | 2 | 1 | 1 |
| globex-weekly-2026-11-18 | 80.0% | 3 | 100.0% | 100.0% | 1 | 0.27 | 0.35 | 2 | 2 | 2 | 0 |
| acme-technical-sync-2026-11-19 | 85.7% | 4 | 100.0% | 100.0% | 1 | 0.23 | 0.87 | 1 | 1 | 1 | 1 |
| **All (A)** | **80.0%** | **11** | **100.0%** | **80.0%** | **4** | **0.26** | **1.14** | **6** | **5** | **4** | **2** |

Raw numbers: `spikes/m0/bench/g0/results/A-2026-11-23.json`. Latency is the only column that changes between runs;
every other number is the same on every run of the same code.

What the baseline says:

- **Preparation misses what sits outside the series.** 4 of 20 gold facts never reach the context: item 13 "blocks the
  SSO integration" (technical series) is missing when preparing the weekly call, and item 13 "waiting for client
  confirmation" (weekly series) is missing when preparing the technical call; the change freeze from the 4th call back
  of the series (only the last 3 calls are read); the Globex payment terms in a folder file older than 7 days.
- **Scope leaks everywhere.** 11 of 12 facts of the other client reach the context: the Tracker reads the whole project
  register, the decisions and the Current State page hold both clients, and a fresh Globex file falls into the 7-day
  folder window of an Acme call.
- **Live lookup finds the file but mixes the clients.** Every expected source is in the top 3, but "Where are we with
  item 13?" on the Acme call ranks the Globex item 13 first, and 4 of the top results belong to the other client.
  The Ukrainian question about the English notes has the right call only in third place, and the passage it returns
  does not hold the answer.
- **After the call the register does not know an item it already holds.** The same task in other words in another call
  becomes a new item (6 duplicates; the rollout checklist is 3 open items after the weekly call), "we will try" stands
  as an open commitment (2), and the Tracker of each call shows the other client's item 13 (4).

## After PB-70 (client scope, 2026-11-23)

The call's client is decided before ranking; the other client's files, Tracker items and lines of shared files reach
neither the preparation nor the search during the call. Prep leaks 11 -> 0, live leaks 4 -> 0; prep coverage 80% and
live answer rate 100% unchanged (the same 4 misses). Lookup p50/p95 0.26/1.14 -> 1.69/2.55 ms (the scope check per question; latency varies between runs). Item 13 cross-client
stays 4: it counts the register after the call and a Tracker collected without the call (no client scope).
Raw numbers: `spikes/m0/bench/g0/results/A-2026-11-23-pb70.json`. The harness now allows the fixture's loopback page
(`PACENOTE_TEST_WEB_LOOPBACK`): since PB-37 the Acme status page on 127.0.0.1 was refused and its fact dropped out.

## After G1 identity (PB-51, variant A, 2026-11-23)

The same variant A after the G1 change (`commitments` identity across calls; measured at commit `080c330`, the totals are unchanged through fix round 7). G1 was built before PB-70, so the 11 prep and 4 live leaks below are the
pre-PB-70 numbers; the merged code is in the next section. Raw numbers:
`spikes/m0/bench/g0/results/A-2026-11-23-g1.json` (same fixture and gold hashes as the baseline).

| Target | Duplicates | Suggested | Duplicates if PM confirms | Wrong identity | Item 13 cross-client | False agreed |
|---|---:|---:|---:|---:|---:|---:|
| acme-weekly-status-2026-11-17 | 3 | 3 | 0 | 2 | 1 | 0 |
| globex-weekly-2026-11-18 | 2 | 3 | 0 | 2 | 2 | 0 |
| acme-technical-sync-2026-11-19 | 0 | 2 | 0 | 0 | 1 | 0 |
| **All, before (baseline)** | **6** | n/a | n/a | **5** | **4** | **2** |
| **All, after G1** | **5** | **8** | **0** | **4** | **4** | **0** |

Preparation and live columns did not change (80.0% coverage, 11 prep leaks, 100.0% answer rate, 80.0% answer text,
4 live leaks); only latency moves between runs.

- **Item 13 is a suggestion, per client.** The engine knew no client of a call before PB-70 (the fixture has none either), and
  two clients can both have a "Weekly sync", so an explicit reference joins items by itself only when both name the
  same client. Here the mentions of item 13 wait for the PM as suggestions inside one meeting series; Acme's and
  Globex's item 13 are never suggested to each other. A first run of this change joined them by the series alone
  (duplicates 3, wrong identity 2); the review found that two clients with the same meeting title would merge.
- **"We will try" is a proposal.** The migration marks "try to confirm the pilot user list" as a proposal, and a
  later "try to send" never weakens an agreed item: false agreed 2 to 0.
- **The rest waits for the PM too.** The rollout checklist (3 calls, 3 wordings) and the invoice export mockup have
  no ID and no reference, so they stay separate items with a suggestion each; once the PM confirms the suggestions,
  duplicates are 0.
  Suggested counts every open suggestion in the register after the call, so a pair from older calls is counted on
  each target.
- **Item 13 cross-client is unchanged (4).** It counts the other client's item 13 in the call's Tracker, which still
  reads the whole project register; scoping the Tracker belongs to the preparation steps (G3, G5).

## After PB-70 and G1 together (variant A, 2026-11-23)

Both changes on one branch (main `db3c2be` with PB-51 merged). The register now takes a call's client from the client
scope its preparation decided (PB-70), so two calls both called "Weekly sync" but scoped to two clients never join or
suggest each other's item 13. Raw numbers: `spikes/m0/bench/g0/results/A-2026-11-23-g1-pb70.json`.

| Run | Prep coverage | Prep leaks | Live answer rate | Answer text in top | Live leaks | Duplicates | Suggested | Duplicates if PM confirms | Wrong identity | Item 13 cross-client | False agreed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline (A) | 80.0% | 11 | 100.0% | 80.0% | 4 | 6 | n/a | n/a | 5 | 4 | 2 |
| After PB-70 | 80.0% | 0 | 100.0% | 80.0% | 0 | 6 | n/a | n/a | 5 | 4 | 2 |
| After G1 (before PB-70) | 80.0% | 11 | 100.0% | 80.0% | 4 | 5 | 8 | 0 | 4 | 4 | 0 |
| **After PB-70 and G1** | **80.0%** | **0** | **100.0%** | **80.0%** | **0** | **5** | **8** | **0** | **4** | **4** | **0** |

The two changes add up without moving each other's numbers: the fixture's older register items have no client, so
the after-call columns are G1's, and the preparation and live columns are PB-70's. Item 13 cross-client stays 4 for
the reason given above.

## G2 S1: the evidence store behind the flag (2026-11-24)

The store of PB-52 (sub-task S1, `livetips_m0/evidence/`, flag `evidence_store`, off by default) is not on the
variant A path, so A's columns are unchanged (`results/A-2026-11-24-3.json` equals `A-2026-11-23-g1-pb70.json` apart
from the date, commit, label and run time; lookup p50 1.66 ms, p95 2.64 ms on this run). Variants B and C come with S2.
Measured on the same 10 KB fixture by the S1 tests and one ingest:

| What | Value |
|---|---:|
| Deterministic ingest of the fixture (22 sources) | 0.06 s |
| Snippets: `lookup.chunks` (A) / `lookup.chunks_at` (store) | 30 / 84 |
| Non-blank lines in runs that name a folder of the label universe | 13.7% |
| `search(mode="live")` p95, Acme scope / Globex scope (10 questions, 5 times) | 1.7 ms / 1.9 ms |
| Leaks in the store tests (other client, excluded, hidden call, revoked, deleted-only, future) | 0 |

`chunks_at` cuts more snippets than `chunks` because a line that names a client or topic folder gets its own snippet
(the chunk invariant of the spec, section 5.2); this is the price of line-exact client access.

## G2 S2: gold v2, the scale set, variants B and C (2026-11-24)

PB-85 adds gold version 2 (`bench/g0/gold_v2.yaml`, 39 rows, spec section 14.2), the seeded scale set (2.19 MB: 40
documents and 10 calls of distracting text, the same bytes from the same seed) and two variants over the evidence
store: **B** (snippets and FTS5 over every call and file, scope and time on, no entities) and **C** (B plus the
store's entities; its LLM extraction comes from a fixture recorded in S3). Raw numbers:
`results/{A,B,C}-2026-11-24-s2.json`.

**The existing columns.** A's are unchanged: every column but latency equals `A-2026-11-24-3.json` (and the fixture
and gold hashes too). B and C replace only the live lookup (preparation and after-call stay A's until G3), so their
preparation and after-call columns equal A's.

| Variant | Live answer rate | Answer text in top | Live leaks | Lookup p50/p95 ms |
|---|---:|---:|---:|---:|
| A (folder index) | 100.0% | 80.0% | 0 | 1.62 / 2.59 |
| B (store, snippets) | 90.0% | 80.0% | 0 | 2.26 / 2.83 |
| C (store, snippets, claims, edges) | 100.0% | 80.0% | 0 | 2.56 / 3.47 |

The three result files were saved one after another on the same Mac (fix round 1 re-run).

B misses the Ukrainian question of the weekly call ("Чого ми чекаємо від служби безпеки Acme?"): it does not rank the
expected notes in its top 3, while A does (A also reads the call's Meeting Sheet, which B leaves out as the call's own
file); the cause is not traced further. C has the expected notes in its top 3, most likely
through the decision and risk claims those notes carry (the items C adds to B); the run does not trace it further.
A and B also differ in the chunker (B and C cut with `chunks_at`, spec section 5.2), so A versus B includes that
change; B versus C isolates the entities.

**Gold v2, without vectors** (the run with vectors is `skipped` here: the bge-m3 model folder is not on this Mac):

| Variant, set | Rows passed | Not evaluated | Future leaks | Stale | Excluded leaks | Client leaks | Evidence recall | Quote validity | Shared kept | Live client/excluded leaks | Live p50/p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A small | 10/39 | 0 | 6 | 1 | 13 | 0 | 75.0% | n/a | 100.0% | n/a | 1.62 / 4.57 |
| A scale | 10/39 | 0 | 6 | 1 | 13 | 0 | 75.0% | n/a | 100.0% | n/a | 2.58 / 35.80 |
| B small | 22/39 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 / 0 | 2.55 / 3.73 |
| B scale | 22/39 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 / 0 | 15.14 / 21.44 |
| C small | 23/23 | 16 | 0 | 0 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 / 0 | 2.50 / 4.37 |
| C scale | 23/23 | 16 | 0 | 0 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 / 0 | 15.15 / 22.44 |

The leak columns before "Live" are the preparation search (`mode="prep"`, with `as_of`). "Live client/excluded leaks"
asks every evaluated row again through `search(mode="live")` as a call does: now, no `as_of`, the PM's exclusions
passed (A has no live mode of its own, so n/a).

Hop, paraphrase and Ukrainian answer rates: 0% for A and B (6, 3 and 1 rows), not evaluated for C until S3. Timeline
recall: 75% for A, 25% for B (one question, four dated facts), not evaluated for C until S4. Index cost (all
variants, the same store): 56 segments on the small set and 626 on the scale set; editing one section of a three
section file re-extracts 1 segment, reverting a file re-extracts 0, moving a call builds no revision. C's extraction
fixture is not recorded yet (0 hits, 64 misses on the small set: every segment, reported, not a failure); the S3
recording fills it.

What it says:

- **A cannot replay time or honour exclusions.** It reads the folder as it is now: 6 future leaks (the go-live date,
  the hourly decision, the edited notes and the same-day edit, each as of a past call), 1 stale value (the budget on
  Nov 20) and 13 excluded leaks (the PM-excluded file, the revoked page and the hidden call, by text and by source).
- **B and C hold every S2 zero** on both sets: client, future and excluded leaks 0 in preparation, client and
  excluded leaks 0 in mode live, quote validity 100%, register and Tracker facts 100%, the deleted and moved facts
  kept. This is the S2 gate (spec section 17), and it passes for both; live p95 on the scale set is 21 to 22 ms against
  the 150 ms bar. The run with vectors is not evaluated here, and the gate line says so ("PASS (small/vectors,
  scale/vectors not evaluated)").
- **The vector path's cost, synthetic only.** With a random 1024-dimension vector on each of the scale set's 7332
  snippets (not bge-m3), preparation search took about 364 ms per question with `query_vec` and about 22 ms without,
  inside the 1000 ms preparation budget. This times the scan only: random vectors rarely clear the 0.35 cosine floor, so
  almost no candidate is added. The cosine is pure Python over every passing snippet; the real model's run is still to
  be measured on a Mac with the model.
- **C adds the state columns.** The task closed on Nov 19 is open as of Nov 17 and done now; the decision superseded
  on Nov 19 is current as of Nov 17 and superseded now. B returns the same text with no status, so it fails those 4
  rows by design.
- **Multi-hop and paraphrase are still 0** for A and B, as each row expects: no quote shares a word with its question
  except the start entity. These rows measure S3.

Each row states which variant should pass it and why (`expected`, `why`); A, B and C match every expectation on both
sets.

## G2 S3a: extraction with a fake provider, the fixture and C's S3 gate (2026-11-24)

PB-86 adds the extraction rules, the prompt builder, the validator, the segment cache and the extraction pass, and
C's extraction fixture in `fixtures/extract/` (one `<seg_hash>.json` per segment of the small set, 60 segments, plus
`manifest.json` with the gold v2 sha256). **The fixture is authored, not recorded on a real AI**: the answers were
written offline in the agent session, one segment at a time so each prompt's catalog held the entities of the answers
before it, and stored through `record_extract` with a replay transport. The authoring agent opened only the rendered
prompts, not the gold, but its instructions were written after the developer had read the gold hop rows and carry
example wordings and linking verbs from them, so the fixture is not independent of the gold. The manifest says
`route: authored` and `calibration.measured: false`. The C numbers below therefore measure the store, the validator
and the search on a favorable extraction, not a real model's extraction quality;
PB-103 (S3b) re-records the fixture with `run.py --extract <route>` and calibrates output and catalog size.

The harness changes with it: a quote is valid at any revision of its file that holds it at that locator (an edited
section keeps its locator); the hop step starts from the search's best match in its own order (a set's order changed
between runs) and returns the edges it walks; modality rows pass on a matching claim with the expected modality and
none confirmed by a primary source; `modality_accuracy` and `derived_confirmed` (confirmed facts whose evidence is only
a derived source, checked in the store) are filled for B and C; and C with a fixture gets the S3 checks in its gate.
Review round 2: the replay goes through the same validator as the pass (each answer item checked against its item
schema), and the run fails when a recorded answer does not parse ("fixture answer invalid"), when recorded answers
have no `manifest.json` to check the gold hash against ("gold unverifiable"), and the S3 gate fails when no B result
is saved to compare the hop rate with.

Results at this commit (`results/{A,B,C}-2026-11-24-s3a.json`, against the `-s2` results on main):

- **A unchanged**: every column equal; only lookup time moved (p50 1.62 to 1.59 ms, p95 2.59 to 2.39 ms).
- **B unchanged**: every column equal; the new columns read modality 0.0% and derived as confirmed 0.
- **C**: v1 columns equal (prep coverage 80.0%, leaks 0, live answer rate 100.0%). Gold v2 on both sets: rows 23/23
  to 32/36 (3 not evaluated: S4), hop rate 5 of 6 (B 0), modality 100%, derived as confirmed 0, fixture 64 hits and
  0 misses on the small set, quote validity and evidence recall 100%, every leak 0, shared facts kept 3 of 3. Not
  passed: h6 (budget change, steering group) and the paraphrase rows p1 to p3 (0.0%, as B; the runs with vectors are
  not evaluated here, no bge-m3 model folder). Live p95 4.37 to 8.78 ms (small) and 22.44 to 26.36 ms (scale), against
  the 150 ms bar. S2+S3 gate: PASS.

## G2 S3b: the evidence job, the model map, ceilings and `--extract` calibration (2026-11-24)

PB-103 adds the `evidence` routing job (it steps only to the model on this Mac), the model map in `rules/ai.yaml`, one
request per cut answer on the real OpenAI and Gemini classes, Ollama's exact cap, local overflow at a ceiling and the
quality fields of `run.py --extract <route>`: precision (items the validator kept / items the model returned), recall
(gold v2 facts found / facts asked over the rows C evaluates on the small set), the hop and paraphrase answer rates,
seconds and percent of a plan window, next to output tokens per segment, catalog tokens, segments per document and
USD. C's fixture replay also reports `items_kept` and `items_dropped`. **`--extract` was not run on a real route**
(nothing new leaves the Mac in PB-103): the checked-in fixture stays authored, so C's numbers are the S3a numbers and
the estimates keep the 500-token output and 2,000-token catalog assumptions until a real run is approved.

Results at this commit (`results/{A,B,C}-2026-11-24-s3b.json`, against the `-s3a` results on main):

- **A unchanged**: every column equal; lookup p50 1.59 to 1.63 ms, p95 2.39 to 2.42 ms.
- **B unchanged**: every column equal; lookup p50 2.27 to 2.32 ms, p95 2.82 to 2.94 ms.
- **C unchanged**: every existing column equal (rows 32/36, hop 5 of 6, modality 100%, derived as confirmed 0, fixture
  64 hits and 0 misses on the small set, every leak 0); new: the replay keeps 320 of 352 authored items (32 dropped by
  the validator, precision 90.9% on the authored fixture, not a model). Live p95 8.78 to 8.19 ms (small), 26.36 to
  27.62 ms (scale). S2+S3 gate: PASS on its gated checks. **One section 17 S3 line is not met and not gated:** the
  paraphrase answer rate of C above B without vectors (C 0 of 3, B 0 of 3). The run now prints it under the gate
  ("Not gated, open: paraphrase above B not met") and it is a GraphRAG follow-up task, not covered by the PASS.

Review round 1 fixes (2026-11-25): `--extract <route>` is all or nothing. It records into a new folder next to the
fixture and replaces the fixture only when every pass ended `done` on the route asked for (never the model on this
Mac, no local overflow, no failed segment) and the new folder replays the small set with no miss; otherwise the
checked-in fixture and its manifest stay as they were and the run exits with an error. A pass stopped at a ceiling
therefore never mixes real and authored answers under `measured: true`: a run stopped at a ceiling or by an error
records nothing (tested with a stub, no real route). Only answers the worker keeps are recorded, not a cut answer
before its split or an unparsable one before its repair.

## G2 S4: topic summaries and global questions (2026-11-25)

PB-87 adds topics (deterministic communities per client), their summaries (one request per new, changed or stale
topic on the route's summary model, each sentence citing the facts it states), the per-sentence access filter and
`ask_global`. C now answers the global and S4 rows with `ask_global` as well: its passing summary sentences and the
dated timeline of the topic's members. The summary fixture `fixtures/topics/` is **authored, not a model**
(`run.py --record-topics`: one dated quote per fact, citing it; 22 requests over the small and scale sets), so the
S4 numbers measure which sentences and facts `ask_global` returns and hides, not summary prose. C writes the summaries
with every source active and then puts the deletions, the hide and the revoke back (spec 14.2 item 6: "the topic
summary that cites the fact is built before the exclusion"). A global row is judged on `ask_global`'s answer alone.
A control asks each S4 row before the state change and lists the excluded facts its sentences held then. On the
small set x5's control holds "teal palette" (the hidden design review's decision, in a topic with the call since
review round 2), so x5's 0 excluded leaks are the per-sentence filter's work, and the S4 gate fails if that control
is ever empty. On the scale set the noise documents' topics outrank it for x5's question, so the control there is
empty (not gated; ranking is a GraphRAG follow-up). t7 and g1 list no excluded fact. The filter is also proven by
the unit tests.

Two harness changes come with it, and neither moves a column. The authored extraction answer of
`docs/acme/item-13-sso-user-mapping.md` named its claims' subject by an id that segment's catalog does not hold yet, so
the validator dropped all 4; they now use the segment's own ref (`corrections` in the file). Review round 2 corrects
the hidden design review's transcript answer the same way (its decision claim) and adds the call "Acme design review"
with its own `decided` claim on that line, which puts the decision in a topic. The hop step then takes
a neighbour's claims newest first instead of in row order, so the older document no longer pushes h1's latest fact out
of the 6 slots. A fact is dated by claims and edges, never by a summary sentence, and the timeline order is that of
the facts returned (at least two, each dated); A and B do not change.

Results at this commit (`results/{A,B,C}-2026-11-25-s4.json`, against the `-r1chk` results on main):

- **A unchanged**: every column equal; lookup p50 1.83 to 1.55 ms, p95 2.83 to 2.26 ms.
- **B unchanged**: every column equal; lookup p50 2.24 to 2.28 ms, p95 2.77 to 2.84 ms.
- **C**: every existing column equal (v1 columns, hop 5 of 6, modality 100%, derived as confirmed 0, quote validity
  and evidence recall 100%, fixture 64 hits and 0 misses on the small set, every leak 0); the replay keeps 324 of 352
  authored items (320 before: the 4 corrected claims). New: rows 32/36 to 34/39 with none `not_evaluated` on both
  sets, timeline recall 75% (3 of 4) in order on `ask_global`'s answer alone (50% without the corrected item-13
  claims), t7 and x5 pass (without reaching the filter, see above), 14 topics on the small set and 18 on the scale
  set, topic fixture misses 0. g1 does not pass: "Okta" is said on the Nov 5 call with no word linking it to SSO, so no extracted edge
  puts it in the SSO topic (a GraphRAG follow-up). Live p95 7.94 to 8.18 ms (small), 25.45 to 25.12 ms (scale).
  S2+S3+S4 gate: PASS; the paraphrase line of S3 stays open as before.
- **Review round 2** (`results/{A,B,C}-2026-11-25-s4r2.json`, against `-s4r1chk`): A, B and C keep every column. C's
  replay keeps 327 of 354 authored items (the corrected decision claim and the call's claim and entity), 15 topics on
  the small set and 20 on the scale set, topic fixture misses 0, x5's control "teal palette" on the small set. Against
  the `-r1chk` results on main no column moves and no lookup time rises (C scale live p50/p95 20.14/25.45 to
  18.68/24.6 ms). S2+S3+S4 gate: PASS.

## G3 S2: the prep gold (2026-11-25, part 1 of S2)

PB-53 adds `bench/g0/gold_prep.yaml` (version 1, sha256 `fd9859f2...` since fix round 8), the gold for the related evidence block
in preparation (G3 spec section 12.2). Four prep targets: Acme weekly status (Nov 17), Globex weekly (Nov 18), Acme
technical sync (Nov 19) and the late client's Initech kickoff (Nov 20). Each has `expect` facts the block must carry,
`in_a` facts A already carries (never repeated in the block), `future` facts, and the leak lists of gold v2. The
file also holds the rows for the PM's choices (an unticked file in five path forms, a file whose fact another source
also states, an unticked item), the revoke after build (state-only pass, log then index pass and compact, the ledger
case) and the four readiness cases. Since G3 S5 the revoke rows also read the sheet files of the stem: a build states
one fact per item of the hidden call, citing that item alone (`sheet_before`, more than 0), and after the hide no
`.sheet.json`, `.sheet.v{n}.json`, Markdown, Meeting Sheet, cards, facts, agenda or report file holds one (`sheet_left`, 0;
the gold file is unchanged). On 28.11: 6 and 0 for each row of the small set; 12, 12 and 6, and 0, on the scale set.

**Why an overlay.** On the frozen fixture the decisions, the risk and all register tasks but one carry no graph
edge; extraction entities and people do (the one task with edges is Globex's "send a sample invoice file for item
13"). Nearly every frozen hop quote also names its client or a word of the series' own
tasks, so under the rule "a hop fact shares no content word with the call" it cannot count as a hop. The prep gold
therefore runs on the gold v2 project plus `fixtures/prep/` (11 small files and their authored extraction in
`overlay.yaml`), used only by the prep run. `fixtures/v2`, `fixtures/extract` and `fixtures/topics` are unchanged,
and `prep/` is outside `fixture_sha`. 9 hop facts (2 Acme weekly, 2 Acme technical, 3 Globex, 2 Initech). Each chain
starts at a person on the invite (Mike, Sarah, Jessica) or at an entity named in the call's note (reporting module,
finance dashboard). Each row says which (`start`), so a fact that rests on the note is visible as such. The overlay's
headings and lines name no client and no word of a target's title or note (the entity names keep the client), so a
word search cannot reach a hop fact through a heading. `prep.b_text_reach` measures it: a B-style search with the
title, agenda and note and no k cut (k=200) reaches 0 of the 9 hop facts. Before this rewrite it reached 6. A file
that holds a hop fact also holds no seed name: since fix round 7 Jessica's owns edge is in its own file
(`docs/initech/export-owner.md`), apart from the Tampa fact, as Globex item 13's edge already was.

**Not independent.** The gold and the overlay's extraction were written by the team that knows the fixture (route
`authored`). C-prep numbers will measure selection, ranking, budget and access on that extraction, not a real
model's extraction quality. Every results JSON carries this caveat in `prep.caveat`.

Checks at load (`check_prep_gold`): every hop fact's quote shares no content word with the target's title, series,
agenda, invite names and companies, or note. At least 8 hop facts, at least 2 for Globex. Every hop fact has a
reason seed and path element and a `start`. A violating row fails the load. Since fix round 10 the seeds are part
of the load itself, on every set and every variant, with or without S1: once the prep project is built,
`load_prep_gold(ctx=...)` computes each target's seed words (`seed_names`: `related.seeds`' own names, entity names and
visible aliases where `related` is importable, always followed by the bench's widened superset of spec 5.2 step 2) and
fails the run with "G0 prep gold is broken" before anything is measured (`prep.seed_check` says where the seeds came
from). Before, the seed check needed S1 and ran after the load as a gated set check. The same load also checks rows 3
to 5 (`check_prep_rows`): every PM choice and revoke row names a prep target and has `present_before`, the five path
forms, the extra-source case, the item case, both hide paths and the ledger tombstone case are there, and the four
readiness cases are there once each with `ready_items_before` (unavailable and empty byte-equal to A). Checked on every run against
A's actual pack (`a_prep_gold`): every target whose A Tracker text holds an open register task naming its client or
a person on its invite has a Tracker `in_a` fact (since fix round 3 this comes from the Tracker text, not from a fixed
client list), worded as only the Tracker line is (in the Tracker source, nowhere else).

Results (fix round 12, `results/{A,B,C}-2026-11-28-pb53s2r12.json`, both sets, against `-s4r2`; the earlier S2
result files `-pb53s2`, `-pb53s2r` to `-pb53s2r5` and `-s2base` are superseded; round 12 changed the prep gold's
hash, a comment only): **A, B and C unchanged**. A deep diff of each against its `-s4r2` file, leaving out the `prep`
block, the label and the timing fields (`cold_ms`, `index_build_ms`, lookup times), differs only in the item 13
Tracker columns (`item13_cross_client` and `item13_in_tracker` 0 where `-s4r2` has 4): that is PB-73's change on main
(see the PB-73 section below, `A-2026-11-25-pb73.json`), not this branch: against main's newest results
(`{A,B,C}-2026-11-27.json`) the same deep diff is empty. The S2 gate (B) and the S2+S3+S4 gate (C)
pass; C answers 10 live questions, as in `s4r2`. Each file records `prep.code_sha`, a hash of the bench, its golds and
fixtures, the engine package and the shared rules, and `prep.tree_dirty`. The runs were made before the round's commit,
so `commit` names its parent and `tree_dirty` is true; `python3 bench/g0/run.py --code-sha` at the commit prints the
same hash (`7fd3253f9cd6e17a`). Since fix round 8 the `prep` block runs on every set of the run (spec 12.4 gates the
small and the scale set): the small set's results at the top level, the scale set's under `prep.scale` (its fixture
state, both word-reach checks and, with S1, the selection), and a failing check of either set fails the run. On the
scale set the prep topic step counts misses instead of stopping (2 of the scale set's requests have no file), as C's
topic step does there. Then (small set unless named):

- The gold matches A's actual pack on all 4 targets: every `in_a` fact is in A's `## Sources`, no `expect` fact is.
  This check removed two authored `in_a` facts on the first run: A does not carry the notes-only calls of Nov 7
  (weekly) and Nov 6 (technical sync).
- Overlay replay: 75 extraction fixture hits, 0 misses, 11 overlay answers, 358 items kept, 24 dropped (27 on the gold
  v2 project alone: the overlay's entities join the validator's catalog, so 3 frozen items now resolve; prep project
  only); 17 topics. Since fix round 3 the topic step replays fixtures, as spec 12.2 asks: 12 summary requests are
  answered from the frozen `fixtures/topics`, and 5 (the ones the overlay's claims change) from
  `fixtures/prep/topics`. That folder is written once by `run.py --record-prep-topics` with the same authored function
  `--record-topics` uses (no model). Its manifest names gold v2, the extraction fixture, the frozen topic fixture and
  the overlay. A changed input or a request with no file fails the run as "prep topic fixture stale". Since fix round
  1 the topic step runs only in C's prep block (only C-prep reads topics; it was most of the block's time), and an A or
  B run reports a broken extraction fixture in `prep.fixture` (`state: error`) instead of stopping, since A and B do
  not replay C's fixture anywhere else. The overlay's authored answers need no gold manifest; a recorded base answer
  still does.
- v1 prep facts on the gold v2 project with the prep overlay, A: 16 of 20 (labelled; the v1 column stays on the v1 project).
- Spec 12.1 line: a B-style text search with the call title alone reaches 2 of A's 4 v1 misses on the gold v2 project
  with the prep overlay (k=6/12/24: 0/1/2).
- `prep.c_text_reach`, C's query of spec 12.2: the same search with each target's own seed words added, reaches 0 of 9
  (gated since fix round 7), on the scale set too. Since fix round 8 the seed words start with `related.seeds`' own
  output where S1 is importable, then a superset the bench builds (`seed_names`) with each rule of spec 5.2 step 2
  widened (any status, any date, no count cap), so neither a change of S1's rules nor of its limits slips past the
  check: the invite names and every `reason.seed`, the people those names are aliases of,
  every register task of the series' calls, of the target's client or naming it, every task, decision and risk any
  file of the series carries, and every entity whose alias occurs in the title, agenda or note, each with its visible
  aliases. Its `reached_by` names
  the seed words that alone reach a hop fact. On the round 6 fixture it reached 1 of 9 (`pi-tampa`,
  by "Jessica", whose owns edge shared the Tampa fact's file); a test keeps that case failing. The round 3 version
  added every task, decision and risk name of every client and reached 8 of 9, so it proved nothing.
- Prep checks (`prep.checks`): the gold matches A's pack, the extraction fixture replayed, the word search reaches no
  hop fact, and C's seed-word search reaches no hop fact. A failing check makes the run exit with code 1 (the result
  is still saved). Since fix round 10 a line of the 12.4 gate that fails also exits 1, where before only
  `prep.checks` counted. Since fix round 12 every line is measured, so the gate is always True or False and a run
  that fails it exits 1. The gate also says `measured`: the B and C runs measure it, an A run (or a run without a gold
  v2 set) does not, because B-prep and C-prep run on the B and C runs. So an A run with passing checks prints "12.4 gate: not measured on
  this run" and exits 0, where before it always exited 1. `--require-prep-gate` exits 3 on a gate that is not
  measured or not True with no failing line (so a merge check never reads a missing gate as green). Prep checks PASS
  on A, B and C, on both sets.

**C's graph step is `related`'s walk (fix round 8).** `hop_items` calls `related.walk` (S1) with the bench's roots,
frontier and k wherever `related` is importable; the bench's own walk (`bench_hop_walk`) runs only on a base without
S1 and stays as the reference of a parity test. `prep.hop_walk` names the walk a result used. Since the merge of
main in fix round 11 the branch holds S1, and every run uses `related.walk` and `related.select`; the `-pb53s2r12`
results record `related.walk`.

**12.4 through the build (fix round 12).** Every line of the 12.4 gate is now measured: B-prep and C-prep run
through `sheet.build` (S1's `for_build`, the snapshot and the ledger) with no model, the prompts recorded by a
responder (the Claude routes through a stubbed `run_claude`, as `tests/prep_golden.py` does). The bench wraps
`related.select` only to pass B's `parts=("text",)`, vectors off and `ms: 0`; S1's selection logic is unchanged.
Each request carries gold v2's PM-excluded file in `evidence.exclude_paths`, as the app sends the PM's unticked
sources. The results hold the measures under `prep.build` (per set: per target the six routes, B and C; row 6;
rows 3 to 5) and `prep.build_summary`. `prep.gate.checks` has 17 lines per set plus the scale set's selection p95,
each True or False; `prep.gate.failed` lists the failing ones; `prep.gate.unmeasured` is gone and `prep.gate.pass`
is never `null`. A line whose precondition does not hold is False, never a pass. The build-level runs take about
35 s per set, so they run on the B and C runs only (the gate is about B-prep and C-prep); an A run records
`prep.gate.pass` False with the why "measured on the B and C runs", and keeps inside `tests/test_g0_bench.py`'s CPU
budget. Result: **the gate fails on 4 of 17 lines, the same on the small and the scale set.**

| Line (spec 12.4) | Small | Scale | Measured |
|---|---|---|---|
| prep coverage v1: C at least 19 of 20, not below A | FAIL | FAIL | A/B/C 16/19/18 of 20 (scale 16/17/18); C at least A on every target |
| hop prep rate: C at least 6 of 8 and B + 4 | PASS | PASS | C 7 of 9, B 0 of 9 |
| reason validity 100% (C) | FAIL | FAIL | 6 of 7 |
| quote validity 100% | PASS | PASS | B 48/48, C 48/48 (scale 60/60, 55/55) |
| repeated from A (gold `in_a` facts in the block) 0 | PASS | PASS | 0 for B and C, with A's taken list |
| client, future and excluded leaks 0 in the block and the snapshot | PASS | PASS | 0 |
| prompt leak count with the block equal to without | PASS | PASS | equal on every target and route |
| lines dropped by `filter_text` 0 | PASS | PASS | 0 (a test forces one held line to show the count works) |
| snapshot after revoke 0, ledger case included | FAIL | FAIL | state-only pass and log then index pass: PASS (4 items removed each); ledger case: precondition not met |
| exclude unmatched 0 in every path form | PASS | PASS | 0 in all five forms, and each form hides more store sources than the PM-excluded file alone |
| PM choices hold (row 3) | FAIL | FAIL | precondition not met on all 3 rows |
| route parity | PASS | PASS | the same block bytes and item texts on the six routes |
| fallback equal (row 5) | PASS | PASS | unavailable and empty byte-equal to A-prep; links-only and partial named in the parent row |
| A unchanged on all six routes | PASS | PASS | A's sources and size plan equal with the flag off |
| block left out for room 0 (local reported) | PASS | PASS | 0 on every route, local too |
| at most 20 items, 12,000 chars, 15,000 with headers | PASS | PASS | most 20 items (B), 5,549 chars, 8,311 with headers (scale 6,063 and 8,538) |
| prompt growth at most 15,300 chars | PASS | PASS | most 5,438 (scale 5,516) |
| scale: selection p95 at most 3,000 ms | | PASS | B 82.6, C 101.6 ms |

Causes of the four failing lines, measured:

- **Prep coverage v1, C 18 of 20.** C misses `w-freeze` (Acme weekly) and `t-item13-waiting` (Acme technical sync),
  two of A's four misses. C is never below A, so the "no loss" half holds; the 19 of 20 bar does not.
- **Reason validity, 6 of 7.** On `pg-tax-rates` the reason line is cut at its length limit ("... -> depends_on
  Globex item 13 -> depends_on…") before it reaches the gold's path element "Globex tax engine". Two readings: the
  gold could name an earlier path element that the cut line still shows, or the reason line's limit is too short for
  a two-hop path. That choice belongs to PB-53-S2B; this branch changes neither.
- **PM choices (all 3 rows) and the ledger case of row 4.** Each row's `present_before` fact is not in C's Acme
  weekly block: the PM rows rest on `pw-cutover-window` and `pw-security-thursdays`, the two hop facts C still misses,
  and the ledger row on "Will do, every Monday.", which the block does not select. The forms of row 3 are still
  measured (exclude unmatched 0); the rows themselves are False until their fact is in the block.

**Why the build finds 7 hop facts where the selection alone finds 3.** `prep.selection` calls `related.select` with
no taken list. Given the same scope, meeting, `as_of`, note and exclude list as the build, adding only the build's
taken list (A's sources) moves C from 3 to 7: the items A already carries drop out (19 on Acme weekly, 12 on Globex
weekly) and the freed places in the "linked" section go to hop items. So the "linked" cut that the earlier rounds
named as the cause is real for the selection alone, but in the build, where the rule "drop what preparation already
has" applies, the cut costs only the two Acme weekly facts. Those two are still never walked: Mike is the 8th seed,
after the walk's 6 roots, as the round 11 probe found. The selection-only numbers stay in `prep.selection` for
reference:

| Set | Variant | Hop facts | Most items | Most chars | p50 / p95 ms |
|---|---|---:|---:|---:|---:|
| small | B-prep (selection only) | 0/9 | 20 | 5,452 | 6.7 / 7.9 |
| small | C-prep (selection only) | 3/9 | 14 | 3,531 | 16.2 / 19.0 |
| scale | B-prep (selection only) | 0/9 | 20 | 6,110 | 76.6 / 82.6 |
| scale | C-prep (selection only) | 3/9 | 14 | 3,710 | 93.2 / 101.6 |

**Readiness on the bench store is "links only".** The fixture replay writes no `run` row of kind `extract`, so
`related.readiness` classes the store as `links_only` (coverage 4 of 58 parts), and every C parent row says "Project
memory has links from the task register only." `select` branches only on `empty`, so the class changes the parent
row's text, not the items. The `fb-links-only` case is that store with its extract runs removed (it has none), and
`fb-partial` adds one extract run and marks one revision pending.

**Rows 3 to 5** (added in fix round 10, rv-ledger rewritten in fix round 8 so its X rests on one call) now run on
copies of the store, so a hide or a store change never reaches the other measures. Run time with both sets (the
results' `seconds`): A 16 s (the `prep` block 9 s, no build-level runs), B 92 s (80 s), C 119 s (92 s).

## G3 S2B: walk roots and the linked limit tuned on the 12.4 gate (2026-11-28)

PB-53-S2B tunes the selection on the measured 12.4 gate, one change at a time. Two product settings change in
`rules/evidence.yaml` `prep:` (and `related.PREP_DEFAULTS`): `roots` 6 to 12 (every seed is a walk root) and `linked`
10 to 12 (the "Linked facts" section). One order changes in `related.select`: the walk starts from the people on the
invite, then the other seeds in seed order. The seeds themselves, their claims and the topic query keep the order of
spec 5.2 step 2. The bench's own walk arguments (6, 6, k) are unchanged, so every gold v2 column stays. The gate is
unchanged. Fix round 1 (below) adds three changes: a row that renders the same text as a kept row of its source is
dropped, `per_source` 2 to 3, `linked` 12 to 14, and the prep gold's ledger row moves to version 2.

**Starting point.** The "C 3 of 9" in the S2B description is the selection without the taken list (`prep.selection`). The
gate is measured through the build, and there C already found 7 of 9 hop facts (B 0 of 9), so the hop line passed
before this step. Four other lines failed: v1 coverage, reason validity, PM choices and the ledger case.

Variants (prep gold, through the build; small and scale gave the same counts wherever both were run):

| Variant | Sets | C hop facts | Reason valid | PM rows | Failing 12.4 lines per set |
|---|---|---:|---:|---:|---|
| main (`-pb53s2r12`): roots 6, linked 10, seed order | both | 7/9 | 6/7 | 0/3 | 4: v1, reason, PM, ledger |
| roots 12 only | small | 7/9 | 6/7 | 0/3 | 4 (Mike is walked; his 3 one-hop items fill the linked places and the two hop facts rank 11th and 12th) |
| linked 12 only | both | 7/9 | 6/7 | 0/3 | 4 (Mike is still the 8th seed, never walked) |
| roots 12 and linked 12 | both | 9/9 | 8/9 | 3/3 | 3: v1, reason, ledger |
| people first (seed list reordered), roots 6, linked 12 | both | 9/9 | 9/9 | 3/3 | 2: v1, ledger |
| people first in the walk only, roots 6, linked 12 | both | 9/9 | 9/9 | 3/3 | 2: v1, ledger |
| **kept: roots 12, people first in the walk only, linked 12** | both | **9/9** | **9/9** | **3/3** | **2: v1, ledger** |

Roots 12 and roots 6 give the same numbers once the people on the invite walk first. Roots 12 stays because spec 5.2
step 3 walks "from each seed": with 6 roots, a series with 2 people on the invite and 4 open tasks would never walk
its decisions or the entities its note names (those seeds come last), and the walk is still capped by `nodes` (40
cards; the most any target used here is 20).

B-prep is 0 of 9 in every variant (B has no seeds and no walk), so the hop line reads C 9 of 9 against B + 4 = 4:
**PASS on both sets**. Why the walk order also fixes the reason line: with the series' task first, `pg-tax-rates` is
reached from the task "send a sample invoice file for item 13", whose long name the path repeats, and the 160
character cut removed the path's end ("Globex tax engine"). Walking Sarah (on the invite) first reaches Globex item
13 from her: "Linked to Sarah (Sarah is on the invite) through: Sarah -> owns -> Globex item 13 -> depends_on ->
Globex tax engine". The reason format and its limit are unchanged, so a hop reached first from a seed with a long name
can still lose its path's end to the cut; on this gold no hop fact does, and the format is a follow-up, not part of
this step. A second side effect: the section limits now add up to 22 (12 linked, 4 passages, 6 topic sentences)
against the 20-item cap, so with every section full up to 2 topic sentences lose their place (facts come first). No
target came near it (C at most 16 items).

With the kept variant above (first round), A, B and C were unchanged and the 12.4 gate still failed on 2 lines per
set, the same 2 on both sets (C's block at most 16 items then):

- **Prep coverage v1, C 18 of 20** (A 16, B 19, scale B 17). C missed `w-freeze` (Acme weekly) and
  `t-item13-waiting` (Acme technical sync). Both are text hits cut by the per-source limit (2 items per store source,
  spec 5.3), not by the walk: in the v1 Acme weekly build `w-freeze` ("Acme has a change freeze from December 15",
  rank 1.96) came after its source's 2 items; in the v1 Acme technical sync build "So item 13 is waiting for client
  confirmation." (rank 1.35) came after its source's 2 items (3.5 and 2.35).
- **Snapshot after revoke, ledger case (rv-ledger)**: its X, "Will do, every Monday.", is said only in the Oct 27
  Acme weekly call, whose notes and transcript are series sources A already reads. So the build drops X as taken
  ("drop what preparation already has", spec 5.2 step 6) and the row's `present_before` could not hold through the
  build. The state-only and log-then-compact cases passed.

### Fix round 1: one row per text, 3 items per source, 14 linked facts, prep gold version 2

**Ledger case: prep gold version 2.** The gold file says a change after S2 is a new version, so `gold_prep.yaml` is
now `version: 2` (`gold_sha256` 729e1dade608..., was 8dc486f823ef...). Only row 4's `rv-ledger` changes. Its X is
now "I will send the IdP metadata file for item 13.", said only in the Nov 12 Acme technical sync transcript. That is
another series, not a source A reads for Acme weekly. The call's notes and the register word the task without "I
will" (checked by `test_rv_ledger_x_rests_on_the_one_call_it_hides`). The sequence, the tombstone check, the drop of
taken items and `present_before` are unchanged. The old X was not wrong for the store; it could never be selected by
a build that, rightly, does not repeat A. No hop chain changes, and no gate changes.

**v1 coverage: the per-source cut.** A dump of C's blocks showed exact copies: two rows of one source that render the
same text. On Acme weekly, "I will send the pilot timeline by Thursday." took both places of the Oct 20 transcript (two
claims of one task, its due date and its owner, quoted from the same line with the same reason); on Acme technical
sync, "I will rotate the API signing key this week." did the same in its source (due date and owner again); on Globex
weekly a claim and an edge on one line were a third pair. `related.cut` now drops such a copy before it takes any
place. The same words from another source, or with another reason line, stay. An item the PM unticked counts as
shown from the start, so its copy under another `item_id` does not bring it back (PM edits win), and it is left out of
the text score scale, so the other items keep their ranks. Variants, measured one at a time (small set first, the kept
one on both sets; "fail" in the PM column is the failed row 3 line):

| Variant | Sets | Gold prep | C v1 | C hop facts | Reason valid | PM rows | Failing 12.4 lines per set |
|---|---|---|---:|---:|---:|---|---|
| per_source 3 only (no dedup, linked 12) | small | v1 | 18/20 | 7/9 | 7/7 | fail | 3: v1, PM, ledger |
| dedup only (per_source 2, linked 12) | small | v2 | 18/20 | 9/9 | 9/9 | 3/3 | 1: v1 (the Oct 20 transcript's next items, ranked 2.28, still come before `w-freeze`); the ledger passes |
| dedup, per_source 3 | small | v2 | 19/20 | 7/9 | 7/7 | fail | 1: PM (third items of a source push hop facts out of the 12 linked places) |
| dedup, per_source 3, linked 13 | small | v2 | 19/20 | 8/9 | 8/8 | fail | 1: PM |
| **kept: dedup, per_source 3, linked 14** | both | v2 | **19/20** | **9/9** | **9/9** | **3/3** | **0: PASS** |

The 19th v1 fact is `t-item13-waiting` (a third item of the Nov 10 Acme weekly transcript). C still misses
`w-freeze`: the Oct 20 transcript holds 3 items ranked above it. C is not below A on any v1 target (Acme weekly
7 and 6, Globex 5 and 4, Acme technical sync 7 and 6).

Results: `results/{A,B,C}-2026-11-28-pb53s2b.json` (both sets, gold prep version 2). A deep diff of each against
`-pb53s2r12`, leaving out the `prep` block, the label and the timing fields, is empty: **A, B and C unchanged**. The
12.4 gate **PASSES on the small and the scale set** (17 and 18 lines). Through the build: hop facts C 9 of 9, B 0
(B + 4 = 4); reason valid 9/9; v1 A/B/C 16/19/19 of 20 (scale 16/17/19); quotes valid B 48/48 (60/60), C 61/61
(71/71); ledger, state-only and log-then-compact cases pass; PM rows 3/3; fallback 4/4. Prep block, small set (scale
in brackets): selection without the taken list C 4 of 9, B 0 of 9; C's block at most 18 items, 4,486 chars (4,484),
6,949 with headers (6,972); B's at most 20 items, 5,549 chars (6,063); most prompt growth 7,167 (7,190) of the
allowed 15,300; scale selection p95 B 77.8 ms, C 92.7 ms; code sha `e4e9561b18f221a9`. The section limits now add up to 24 (14 + 4 + 6) against
the 20-item cap, so with every section full up to 4 topic sentences give way; no target reached 20 items.

One reported (not gated) number differs from main: "repeated from A (b)", items whose every quote is also somewhere in
A's pack, is 2 on the small set and 1 on the scale set (main's `-pb53s2r12`: 0). It came with the first round (the
first-round results already had 2 and 1), not with this fix round. Each is "Northpoint owner: David." of
`item-13-sso-user-mapping.md`, a short line whose words also appear in A's pack. The gated line (the gold's `in_a`
facts in the block) stays 0.

No hop chain was reworked: every chain starts at a person on the invite or at an entity the call's note names, which
a real request would rank as a seed.

## PB-150: rerank of the related evidence before the cut (2026-11-28, off by default)

`related.select` can now reorder its candidates between its sort and its cut (`evidence/rerank.py`): each item moves
by the cosine of the call's query vector with the stored bge-m3 vectors of its snippets (a claim or an edge takes the
best of all its passing quotes, also ones the block does not show), by at most half of `rerank_weight` (0.9) up or down. The selection's ranks are not
tiered (seed, hop1 and hop2 start at 3, 2 and 1 and get recency, open, confirmation and derived bonuses on top), so
two items more than 0.9 apart never swap, and closer items can, whatever their kind: a hop1 item can pass a seed
claim that was less than 0.9 above it. It runs locally, makes no new model call (it reuses the text search's query vector) and keeps the order
when there is no query vector, no stored vectors or an error. Setting: `rules/evidence.yaml` `prep.rerank` (false) and
a request's `features.evidence_rerank` (true or false), which wins (the app does not send that key yet).

The gate numbers are measured without vectors, so the rerank has nothing to work with there and changes nothing. To
measure it, `--prep-vectors` builds the prep project with bge-m3 vectors (`G0_BGE_M3_DIR`) and selects with the query
vector on; `--rerank on|off` sets the rerank for that run. Both runs below were made one after the other in one
session, `--variant C --set small --prep-vectors`, and were not saved, so the table is not backed by a results file
yet. The bench needs the bge-m3 folder, which is not under the app's support folder on every machine; to reproduce
and save both runs:

```
G0_BGE_M3_DIR=<folder with model_quantized.onnx and tokenizer.json> python3 bench/g0/run.py --variant C --set small --prep-vectors --rerank off --tag pb150-off
G0_BGE_M3_DIR=<same folder> python3 bench/g0/run.py --variant C --set small --prep-vectors --rerank on --tag pb150-on
```

The numbers, one run per side:

| Rerank | C hop facts (build) | v1 prep facts A/B/C | B hop facts (build) | C selection hop facts | C selection p95 ms | Rerank step p95 ms | 12.4 gate |
|---|---:|---:|---:|---:|---:|---:|---|
| off | 9/9 | 16/19/19 of 20 | 3 | 4/9 | 145.5 | - | PASS |
| on | 8/9 | 16/19/19 of 20 | 3 | 3/9 | 157.8 | 5.8 | FAIL: PM choices hold (row 3) |

The rerank lowers the hop line (9 to 8), and v1 stays at 19, so it fails the rule for turning it on (no drop, at least
one gain). It stays **off by default**. The step itself cost 5.8 ms p95 (one run), well within +30% of the
selection. The failed PM line is coverage, not privacy: in `pm-only-there` the fact is no longer in the block before
the untick (its precondition), and in `pm-also-elsewhere` the copy that should stay from `security-calendar.md` is
cut. Every "hidden" check held, and the item untick (`pm-item`) passes. Why it does not help here: the gold's hop
facts are built so the call's words never reach them (`words_reach_no_hop_fact`), and a similarity to the call's
words works against facts that are related only through the graph. A snippet vector also covers a whole passage, not
the one claim. Measured on the small set only, one run per side, with one weight (0.9); the scale set with vectors
was not run. Ideas not tested yet: a cross-encoder that scores the claim text itself, or a rerank of the passages
section only. Neither is bundled (follow-up).

Found on the way: this is the first run on this machine with the bge-m3 model, and the gold v2 "vectors" rows (the
live search with vectors) fail the S2 gate: 15 of 39 rows, hop rate 0%, 20 client leaks ("data migration"), evidence
recall 25%. Before, the model folder was missing and that mode was recorded as skipped. This change does not touch
that code path, but the run was not repeated on main; it may be a broken vectors run rather than real leaks. It needs
its own task to check.

## PB-73: client scope after the call (variant A, 2026-11-25)

The register written from the after-call notes now takes the call's client from the client scope its Meeting Sheet
keeps (PB-70), as the register written during the call already did; with no sheet, or a sheet that hid nothing, the
items get no client as before. The bench reads the call's Tracker the way the preparation reads it, within that same
scope; until now it read the whole project register, while the preparation has read the call's Tracker within the
scope since PB-70. Raw numbers:
`spikes/m0/bench/g0/results/A-2026-11-25-pb73.json`, against `A-2026-11-25-s4r2.json`.

| Target | Item 13 cross-client, before | After |
|---|---:|---:|
| acme-weekly-status-2026-11-17 | 1 | 0 |
| globex-weekly-2026-11-18 | 2 | 0 |
| acme-technical-sync-2026-11-19 | 1 | 0 |
| **All (A)** | **4** | **0** |

Every other column is unchanged: prep coverage 80.0%, prep and live leaks 0, live answer rate 100.0%, answer text in
top 80.0%, duplicates 5, suggested 8, wrong identity 4, false agreed 0, gold v2 rows 10/39 on both sets with the same
leaks; only latency moves between runs. No coverage is lost: the call's own client's items and the project-wide items
all stay in its Tracker, and only the other client's are left out (`tests/test_client_scope_notes_pb73.py`).

Review round 2: the Tracker (and the register in the folder search and in the evidence store) now decides an item's
client by the client it was written with first, then by its series, call name or text as before. Without it, an item
the notes wrote with the call's client still reached the other client's Tracker when both series share a title such as
"Weekly sync". On the fixture every register item names its client in the series, so a re-run gives the same numbers
as the table above (only latency moves, `A-2026-11-25-pb73r2.json`); the shared-title case is covered by `tests/test_client_scope_notes_pb73.py`
and `test_register_written_client_parity_pb73` in `tests/test_evidence_store_pb52_s1.py`.

## G4: project memory during the call (PB-54, 2026-11-27)

`run.py --g4` also times the live request path as G4 runs it (docs/specs/PB-54-g4-live.md): for every target call a
store of its clean copy and the snapshot the G3 build writes for that call, loaded by `evidence.live`; then, in the
same loop as the variant's lookup and question by question, the lookup alone and the lookup plus the snapshot match
(paired samples, so the shared machine's noise falls on both sides). The background `search(mode="live")` is timed
apart: it never runs on the request path. Gate: the p95 with memory at most 5% above the p95 without, and no other
client's text in the memory items or the background results. Raw numbers: `results/A-2026-11-27-g4.json`,
`B-2026-11-27-g4.json`, `C-2026-11-27-g4.json` (both gold sets; the g4 columns on the v1 targets, 10 questions, 5
times each).

| Variant | Lookup p95 ms | With memory p95 ms | Ratio | Memory match p50/p95 ms | Background search p95 ms | Questions with memory items | Leaks |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 4.74 | 4.81 | 1.015 | 0.05/0.08 | 8.03 | 6/10 | 0 |
| B | 3.70 | 3.76 | 1.016 | 0.05/0.07 | 5.50 | 6/10 | 0 |
| C | 7.38 | 7.49 | 1.015 | 0.07/0.12 | 9.98 | 6/10 | 0 |

`--compare` against `A-2026-11-25-pb73r2.json`, `B-2026-11-27-s1r2f.json` and `C-2026-11-27-s1r2f.json`: every
column but the latency ones is equal on the v1 targets and both gold v2 sets. The lookup time itself moves with the
machine's load (A's lookup p95 was 2.45 ms in `A-2026-11-25-pb73r2.json`, 4.74 ms here, with no change to that code);
the memory match is a fixed cost of about 0.1 ms, which also stays under 5% of the quieter 2.45 ms. Without `--g4`
the result has no `g4` block and nothing else changes.

## G5: after the call, against the previous state (PB-55, 2026-11-28)

Variant C's after-call step now runs G5 (docs/specs/PB-55-g5-after-call.md): A's `record_notes`, then the strict join
against a store of the target copy ingested before the call's notes reach the register (scope from the sheet, the
call's own sources excluded). A and B are unchanged. Raw numbers: `results/C-2026-11-28-pb55.json`, compared with
`C-2026-11-28-pb53s2r12.json`.

| Target | Duplicates, before | After | Wrong identity, before | After | Suggested, before | After |
|---|---:|---:|---:|---:|---:|---:|
| acme-weekly-status-2026-11-17 | 3 | 2 | 2 | 1 | 3 | 2 |
| globex-weekly-2026-11-18 | 2 | 0 | 2 | 0 | 3 | 1 |
| acme-technical-sync-2026-11-19 | 0 | 0 | 0 | 0 | 2 | 2 |
| **All (C)** | **5** | **2** | **4** | **1** | **8** | **5** |

False agreed, false proposal and item 13 cross-client stay 0; the live and gold v2 columns are equal (only latency
moves with the machine's load). The preparation block differs from `pb53s2r12` (PB-53 S2B reached main after it)
and is equal to `C-2026-11-28-pb53s2b.json` except for latency; G5 does not touch the search or preparation path. The one wrong row left is the rollout
checklist of the Acme weekly status: the register already holds two open checklist tasks from Nov 3 and Nov 10, so the
new mention has two candidates and is not joined; the notes ask instead ("Maybe the same as ..."), and G1's suggestion
stays for the PM. The IdP metadata row is a "we will try" against an agreed task: not joined (modality differs), and
it was already right.

Review round 1 rerun (same day, the result file replaced): an earlier task with no client that only shares the
series title now joins only when the store puts it on the call's client. Every number above is unchanged, so the
bench's joins all rest on a client the store knows (the fixture's series titles name the client, such as Globex
weekly). The new rule is covered by the Weekly sync tests in `tests/test_evidence_after_pb55.py`, not by the bench.

Review round 2 rerun (same day): "at most one client" now counts client folders (not every folder), and a store
without a finished pass is not a one-client project. The result equals `C-2026-11-28-pb55.json` except for the
commit, the label and latency: the fixture has two client folders, and the bench passes the scope kept in each
call's Meeting Sheet. The rule is covered by three new tests in `tests/test_evidence_after_pb55.py`.

## What is measured

Each target call is replayed on a clean copy of the fixture project, with every file dated by the date in its name
(the rest by `gold.yaml > file_dates`), so the folder window and the index order are the same on every run.

| Metric | How |
|---|---|
| Prep coverage | `sheet.build` on route `codex` (its real per-pass budget) with a responder that only records the packed prompt; a gold fact is present when one of its phrases is in the prompt's `## Sources` |
| Prep leaks | facts of the other client (`gold.yaml > forbidden`) present in the same `## Sources` |
| Live answer rate | `lookup.snippets` over the background `FolderIndex`, as `engine._project_snippets` runs it without `lt` and without the model's extra queries (k 6, 14000 characters, 1 s); the expected file must be in the top 3 |
| Answer text in top | a top 3 passage holds the expected answer phrase |
| Live leaks | top 3 results from the other client's files |
| Lookup p50/p95 ms | the warm lookup, every question 5 times |
| Duplicates | open register items that match one expected item, minus one, after `commitments.record_notes` with the call's notes |
| Wrong identity | expected items where the register did not do the expected thing (update the existing item, or add one new item) |
| Item 13 cross-client | events of the call on the other client's items, plus the other client's item 13 in the call's Tracker (since PB-73 read within the call's client scope, as the preparation reads it) |
| False agreed | a "we will try" item that stands in the register as an open commitment |
| False proposal | a firm expected item that stands in the register as a "we will try" proposal (added in PB-51 fix round 3; 0 on every target, and the fixture has no firm task with a trailing "maybe" yet, so unit tests cover that wording) |

Matching rule: both sides lower case, whitespace collapsed, a phrase matches on word boundaries.

Not measured in G0: what the model writes (the preparation answer, the live answer, the notes). The after-call part uses
fixed notes as the notes step writes them today and measures only what the register does with them.

## The fixture

`spikes/m0/bench/g0/fixtures/`: one project folder (`northpoint`) with two clients, Acme and Globex, that both have an
"item 13" with different meanings. Three call series: Acme weekly status with Mike (4 past calls), Acme technical sync
with Emily (2, the first without notes), Globex weekly with Sarah (2). Project state (`pacenote/decisions.md`,
`_notion/... Current State.md`), folder files, the commitments register written by the app's own `record_notes`, and a
small Acme status site served by the harness on 127.0.0.1 with an ephemeral port. The target calls live apart in
`fixtures/targets/` (transcript and notes), so a preparation never sees its own call. Expected facts: `gold.yaml`.
All data is invented.

## How to rerun

```sh
cd spikes/m0
python3 bench/g0/run.py --variant A          # the table, and results/A-<date>.json (-2, -3... if it exists)
python3 bench/g0/run.py --variant A --tag x  # the same, saved as results/A-<date>-x.json (--label x too); never overwritten
python3 bench/g0/run.py --compare A C        # the newest result of each variant, metric by metric
python3 -m pytest -q tests/test_g0_bench.py  # runs the harness, checks the fixture (not the scores)
python3 bench/g0/run.py --variant C --prep-vectors --rerank on   # PB-150: the prep project with vectors, rerank on
```

A run takes about 15 seconds for A, 20 for B and 45 for C at a moderate load (the v1 targets in about 2, then gold v2
on both sets, then the prep gold block on the same sets, 6 to 16 s; `--set small`, `--set scale` or
`--set none` picks the sets), makes no model call and opens no connection but the local site and, for the run with
vectors, the bundled embed server on a free loopback port (any other host is blocked and counted). The stores of a run
live in its temp folder, never in Application Support. A failing S2 gate or a failing prep check makes the run exit
with code 1 (the result is still saved). When the embed server does not come up, the run with vectors is recorded as `skipped`, never run without
vectors under that name. `python3 -m pytest -q tests/test_g0_gold_v2_pb52_s2.py` checks gold v2, the scale set and the
S2 gate. After editing the fixture notes, rebuild the register with `python3 bench/g0/run.py --regen-register`.
