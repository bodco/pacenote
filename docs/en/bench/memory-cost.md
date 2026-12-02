# Project memory: what reading costs (PB-157, 2026-12-01, updated 2026-12-02)

What project memory would send to an AI before it reads anything: the first read, a typical day of updates, and the
same project read without AI. Ukrainian version: [docs/uk/bench/memory-cost.md](../../uk/bench/memory-cost.md).

Three cloud AI runs were made for this page, all on the bench's invented fixture (section 3): two on the ChatGPT Plus
plan (2026-12-01 and 2026-12-02, 61 requests each) and one on the Claude Max plan (2026-12-02, 61 requests). Around the
two 2026-12-02 runs the app's usage probe read the accounts' windows 6 times (before and after each run, plus one check
of each account before; one "Reply with OK" request each, no bench or project text). No project text of the owner was sent anywhere. Every other count comes from the engine's own ingest and
estimate (the code the app runs before a pass), run on the texts that would be sent. Tokens are the engine's estimate (characters per token
per route from `rules/ai.yaml`), not a provider tokenizer. Raw numbers: `spikes/m0/bench/cost/results/`.

## Words used here

- **Source**: one file, call transcript or call notes of the project.
- **Part**: what one AI request reads. A source is cut into parts of at most 6,000 characters; **one part = one
  request**.
- **Index (first read)**: reading every part of the project once. After that only changed parts are read again
  (a part whose text did not change is free).
- **Tokens in**: per request, the part's text plus the fixed instructions (1,801 tokens on Claude, 1,384 on OpenAI,
  1,420 on this Mac; the same in every request) plus the list of known people and things (the catalog, assumed 2,000
  tokens until measured on a real model). **Tokens out**: the answer, assumed 500 per part (cap 2,000).

## 1. What a read sends

Two projects (plus the code repository as a daily file-change reference):

- **Pacenote (the owner's real project folder)**: measured on 2026-12-01 by running `memory_cost.py size --root` on the
  owner's Mac. The numbers of that run (no text) were copied into `results/owner-size-2026-12-01.json` by hand, so that
  file is a summary, not the command's raw output. It holds 213 active sources, of which 202
  documents are read by AI (193 files, 4 call transcripts, 4 call notes, 1 project state; the other 11 are the
  commitments register, briefs, sheets and link sidecars that are not sent to AI).
- **Pacenote code repository (changed files reference)**: the tracked files of this repository at `36ef850` exported
  with `git archive`, replayed day by day over 7 full days (2026-11-23 to 2026-11-29) from git history. The owner's
  project folder run has dated calls (`calls_by_day`). By the 2026-12-02 decision, this benchmark uses the code
  repository as the stand-in for daily file changes. Its 111 commits on main in those 7 days reflect a busy code
  repository. Measuring daily changes in the actual project folder is separate follow-up work (section 6).
- **Bench fixture**: the G0 prep project (gold v2 small set plus the prep overlay, as `run.py` builds it for the 9 of
  9 run): invented calls and documents of two clients. Its files do not change by day, so its day is the mean over the
  13 days that had a call.

| What | Sources | Parts | Tokens in / out (Claude estimate) |
|---|---:|---:|---:|
| Pacenote (owner's project folder), first read | 202 documents (213 active sources) | 1,230 | 5,492,643 / 615,000 |
| Pacenote (owner's project folder), a call day (mean of 4 call days, 1 call) | 1 call (transcript + notes) | 10.8 | 68,121 / 5,375 (text: 27,260) |
| Pacenote (owner's project folder), last 7 days mean (calls, 0.3 calls/day) | 2 calls in 7 days (transcript + notes) | 3.6 | 22,397 / 1,786 (text: 8,822) |
| Pacenote code repo, first read | 389 files | 2,856 | 13,780,459 / 1,428,000 |
| Pacenote code repo, median day of file changes (2026-11-23) | 161 changed files, 40 of them read by AI | 288 | 1,404,644 / 144,000 |
| Pacenote code repo, busiest day of file changes (2026-11-27) | 216 changed files, 58 of them read by AI | 662 | 3,304,099 / 331,000 |
| Bench fixture, first read | 54 documents (58 active: 28 files, 9 transcripts, 15 notes, 2 state) | 61 | 236,147 / 30,500 |
| Bench fixture, a call day (1.2 calls) | transcripts and notes | 1.8 | 6,968 / 900 |

On OpenAI (`gpt-6-luna`), the owner's Pacenote project folder first read is **4,738,989 input tokens** (4.74M vs 5.49M
on `haiku-5-5`, and 4,809,999 on `gemma4:26b`), with the same 615,000 typical output tokens (cap 2,460,000).

**Where the owner's Pacenote first read goes (and how a client project differs):**

- `research/`: **181 of 202 documents**, **1,151 of 1,230 parts** (94% of parts, 85% of text tokens: 694,183 of
  817,413).
- Calls: 4 transcripts (22 parts, 53,955 text tokens) and 4 call notes (21 parts, 55,086 text tokens), together 43 parts
  (109,041 text tokens, 13% of text).
- Everything else: `_notion/` 17 parts, `qa/` 7, top-level files 6, `docs/` 5, `pacenote/` 1 (13 documents, 36 parts,
  14,189 text tokens).
- **A client project looks different.** The owner's Pacenote folder is heavily research-heavy (181 of 202 documents,
  almost all of the first read) and has only 4 calls. A typical client project has far fewer research documents and
  more calls, so its first read is smaller and calls make up a larger share of its daily reads.

**Overhead dominates input tokens.** Of the 5.49M Claude input tokens in the owner's Pacenote first read, only
**817K (15%) are project text**; 2.22M (40%) are the fixed instructions repeated in every request and 2.46M (45%) are
the assumed catalog. On the code repository (2,856 parts: `spikes/` 1,112, `docs/` 631, `rules/` 405, top-level 171,
`skill/` 104, rest 433), only **2.92M (21%) of 13.78M input tokens are project text** (37% instructions, 41% catalog).
The per-request overhead, not the text, is most of the cost.

**Real calls in the owner's Pacenote folder (`calls_by_day`):** 4 call days total, 1 call each (transcript plus notes):
2026-11-18 (2 parts, 5,219 chars, 2,662 text tokens), 2026-11-20 (16 parts, 84,784 chars, 44,627 text tokens),
2026-11-24 (11 parts, 54,096 chars, 22,094 text tokens), and 2026-11-25 (14 parts, 75,311 chars, 39,658 text tokens).
Mean across the 4 call days: 1.0 call, 10.8 parts (43 / 4), 27,260 text tokens. Mean across the last 7 days before
2026-12-01 (2026-11-24 to 2026-11-30, 2 calls): 0.3 calls/day, 3.6 parts/day (25 / 7), 8,822 text tokens/day.

Each of the 7 code-repo days (parts): 288, 218, 253, 309, 662, 295, 182; mean 315, median 288. Changed files those
days: 161, 136, 172, 179, 216, 156, 96. The documents read by AI are only those with a part not read before, so they are
fewer: 40, 94, 71, 37, 58, 56, 29 (why each other changed file was not read was not broken down).

**Changed files per day in the owner's folder: not measured; the code repository above stands in for it (decision
of 2026-12-02), and the real-folder run is a follow-up task.** `memory_cost.py size --root` now writes, per day of
the last 7, the files last modified that day and the parts, characters, text tokens and input tokens (text plus the
per-part instructions and catalog) a read of those files would send (`files_changed_by_day.read_by_day`). It counts
every part of a changed file, so it is an upper bound (a pass re-reads only the parts whose text changed), and it knows
only the last modification date (a file changed on two days counts on the later one). It was checked on this
repository's `docs/` folder; the follow-up runs it once on the owner's Mac (section 6). The run keeps
only numbers: the store it ingests the folder's text into is deleted when the run ends, also after an error.

## 2. As a share of plan limits and in USD

The table uses two anchors already in the repository:

- **0.5% of a 5-hour limit per request**: `pct_per_request_assumed` in `rules/evidence.yaml`, what a pass counts on a
  plan account that reports no usage. It applies to both Claude Max (route `code`) and ChatGPT Plus (route `codex`).
- **62,500 tokens per 1% of a 5-hour limit**: spec PB-52 section 9, one Codex preparation took 4% of a 5-hour window
  and is assumed to be 250K tokens.

**Measured on 2026-12-02** with the app's usage probe (`usage_probe.py`, read right before and right after each cloud
run of section 3; the probe reads the account's windows without sending bench or project text). Readings are whole
percent, and other work on the same account in those minutes counts too, so each delta is an upper bound for the run:

| Plan, route | Requests | 5-hour window, before > after | Weekly, before > after | Per request, at most |
|---|---:|---|---|---|
| ChatGPT Plus, `codex` (17 minutes) | 61 | 0% > 14% | 0% > 2% | 0.23% of 5 hours, 0.033% of the week |
| Claude Max, `code` (12 minutes) | 61 | not in the probe's reading | 43% > 43% | under 1 point of the week for 61 requests (at most 1.64 points per 100 requests) |

What this says about the anchors:

- **ChatGPT Plus: 0.23% a request, not 0.5%, on the bench's small parts.** The token anchor is consistent with this
  run once cached input counts at full weight (one run, whole-percent readings): the run's 277,170 input, 561,920 cached input and 40,337 output tokens are 62,816 tokens per point, against
  the assumed 62,500. Most of a request is the route's own fixed text, not the part (13,756 input tokens a request,
  cached included, against the engine's estimate of 3,436), so a larger part of the owner's folder adds little: about
  0.24% a request by tokens (an estimate, not measured on the owner's parts).
- **Weekly is about one seventh of the 5-hour share on ChatGPT Plus** (2 against 14 points; with whole-percent readings
  between about a fifth and a tenth). The ChatGPT Plus weekly column below is the measured 5-hour column divided by 7.
- **Claude Max's readings carried only the week**, both the probe's and the usage of all 61 answers, so the 5-hour
  columns stay assumed for Claude, and a pass on `code` finds no 5-hour reading and counts the assumed 0.5% a request.
  Its week did not move a full point in 61 requests, while this agent's own session ran on the same account. The
  Claude Max weekly column below is therefore a ceiling, not a measurement: parts times 1/61 point a request (about
  1.64 points per 100 requests, not rounded down).
- **The token column understates `codex`.** The engine's token estimate leaves out the route's own fixed text: on this
  run about 10,300 input tokens a request above the estimate, or about 11,750 against the estimate with the measured
  catalog (13,756 against 3,436 minus 2,000 plus 573 = 2,009). So on ChatGPT Plus the measured column (0.23% a
  request) is the one to read; the token column stays for comparison.

Why the 2026-12-01 run got no reading: the `codex` route runs the CLI with `--ephemeral` by default (owner note of
2026-11-12, `codex_provider.py`), which keeps no session log and so reports no usage; that is also why a pass on this
route counts the assumed 0.5% a request. The probe is the one call that keeps its log.

USD is on the cheapest API models in `cost.py` (Haiku 5.5 and GPT-6 Luna, both $0.10 in and $0.50 out per 1M
tokens, with the fixed prompt prefix priced at the unseen-cache 5-minute write rate of $0.125 per 1M), from typical
output (500 tokens/part) to the output cap (2,000 tokens/part). It does not include topic summaries.

**Output above the cap.** The Claude Max run (route `code`, which sets no output limit) wrote 2,209 output tokens a
part, above the 2,000 the "to" figures assume. On an API key each request is capped at 2,000, but an answer cut at the
cap is split and read again, so longer answers cost more there too. At 2,209 a part (same input, the extra requests of
the split not counted) the owner's first read on Haiku 5.5 is about **$1.96**, not $1.83, and the code repo's busiest
day about $1.09 (`usd_haiku_at_measured_out` in `summary.json`). Whether the plan route's answer holds more than the
API's would was not traced; the extra requests of a split are not counted either.

| What | % of a 5-hour limit, 0.5% per request (assumed; what the app counts on both plans) | % of a 5-hour limit, 62.5K tokens per % (engine estimate, ChatGPT Plus) | % of a 5-hour limit, ChatGPT Plus, measured 0.23% per request scaled by parts | % of the week, ChatGPT Plus, the same scaled (5-hour / 7) | % of the week, Claude Max, at most (1/61 point per request) | USD, Haiku 5.5 | USD, GPT-6 Luna | On this Mac (gemma4:26b) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Pacenote (owner's project folder), first read | 615% | 86% | 283% | 40% | at most 20.2% | $0.91 to $1.83 | $0.82 to $1.75 | 5.4 hours |
| Pacenote (owner's project folder), a call day (1 call) | 5.4% | 1.0% | 2.5% | 0.4% | at most 0.18% | $0.01 to $0.02 | $0.01 to $0.02 | 4 minutes |
| Pacenote (owner's project folder), last 7 days mean (calls) | 1.8% | 0.3% | 0.8% | 0.1% | at most 0.06% | under $0.01 | under $0.01 | 1 minute |
| Pacenote code repo, first read | 1,428% | 211% | 657% | 94% | at most 47% | $2.22 to $4.36 | $1.99 to $4.13 | 13.2 hours |
| Pacenote code repo, median day of file changes | 144% | 21% | 66% | 9.5% | at most 4.8% | $0.23 to $0.44 | $0.20 to $0.42 | 1.33 hours |
| Pacenote code repo, busiest day of file changes | 331% | 50% | 152% | 22% | at most 11% | $0.53 to $1.02 | $0.46 to $0.96 | 3.1 hours |
| Bench fixture, first read | 31% | 4% | 14% (measured) | 2% (measured) | under 1% (measured) | $0.04 to $0.09 | $0.04 to $0.08 | 0.24 hours |
| Bench fixture, a call day | 0.9% | 0.1% | 0.4% | 0.06% | at most 0.03% | under $0.01 | under $0.01 | under 1 minute |

The Claude Max weekly column is an upper bound (`pct_week_claude_max_at_most` in `summary.json`): the week did not
move a whole point in the bench's 61 requests, so each request is counted as 1/61 point. The real share may be much
lower; it is the most it can be at that run's rate. A rerun whose probe has no weekly reading prints "unknown" in
this column (`null` in `summary.json`), never 0.

The ChatGPT Plus measured columns scale the bench run's 0.23% a request by parts (`summarize.py` writes them as
`pct_5h_measured` and `pct_week_measured`). The bench's parts are small (178 characters
against 1,444 in the owner's folder), but the route's fixed text is most of each request, so by tokens the owner's
parts come to about 0.24% a request (about 4% more than the column).

For the two owner call-day rows, `calls_by_day` records the Claude text-token estimate (`27,260` and `8,822`); OpenAI
and local input tokens scale that text share by the same folder's measured route-to-Claude text ratio (`0.706` OpenAI,
`0.738` local) and add each route's exact per-part catalog and fixed instructions. Hours on this Mac use the speed
measured in section 3 (282 tokens a second, input and output together, on the bench's small parts), scaled by tokens.
That speed was measured on small parts with a large share of output; the owner's parts are mostly input, which a local
model reads faster than it writes, so the hours are likely too high, not too low.

All the plan columns say the same thing: the first read of the owner's Pacenote project folder does not fit inside a safe
daily share of a plan (86% to 615% of a 5-hour window, 283% measured on ChatGPT Plus, up to 20.2% of a Claude Max week), while daily calls alone are small
(0.8% measured on the 7-day average, 2.5% measured on a day with 1 call, and $0.01 to $0.02 on an API key).

## 3. The GraphRAG bench three ways

The prep gold of G0 (`gold_prep.yaml`, small set, variant C through `run.py`'s own build): **9 link-only facts** (found
only by following links, the hop facts) and **20 general facts** (v1 prep facts). Only the extraction source changes;
topic summaries are off in every row. Topic detection (free, no request) runs on every row, so the topic counts differ
by row with what was extracted: 1 without AI, 15 to 21 with extraction (`store_state`). Script:
`spikes/m0/bench/cost/three_ways.py`.

**Vectors.** The task asks for the no-AI row with bge-m3. The app's own bge-m3 folder is empty on this Mac (no
`model_quantized.onnx`), so the vectors come from **Ollama's `bge-m3`** on 127.0.0.1, which answers the same
`/api/embed` request the app's embed server answers. It is the same model family, not byte for byte the app's int8
build. Each way was also run without vectors, the way the published 12.4 gate numbers are measured.

C is the full read (extraction, links and search); B is the same project searched by words and vectors only, without
the links. The cloud rows use the two plan routes; the app's indexing runs on the PM's after-call AI by default
(`rules/ai.yaml`).

**Every way is searched on the same store state.** A real pass (this Mac, cloud) ends by marking the revisions it read
as done, applying the PM's logged state requests, detecting topics (free, no request) and writing a finished run row.
Before this update `none` and `current` skipped that end, so their store differed (no run row, revisions left pending,
no topics). `three_ways.py` now ends those two the same way (`finish_like_a_pass`) and writes a store fingerprint into
every result file (`store_state`): on all rows 54 revisions done, 4 not needed, 6 pending (the 6 of deleted, excluded
and revoked sources, which no pass reads), 1 finished run row, readiness `ready`. The rerun did not change any count of
`none` or `current`; the model on this Mac gave other counts than before, because its extraction differs from run to
run.

| Way | C link-only, with bge-m3 | B link-only, with bge-m3 | C general, with bge-m3 | C link-only, no vectors | B link-only, no vectors | C general, no vectors | Valid reason on C's found links | AI requests |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| No AI: deterministic ingest, words and bge-m3 | 1 of 9 | 5 of 9 | 20 of 20 | 0 of 9 | 0 of 9 | 20 of 20 | 0 of 1 | 0 |
| The model on this Mac (gemma4:26b) | 5 of 9 | 0 of 9 (see below) | 19 of 20 | 3 of 9 | 0 of 9 | 20 of 20 | 0 of 5, 0 of 3 | 62 each to 127.0.0.1, 109K to 112K in, 14K to 15K out, 7 to 8 minutes each |
| Cloud, measured: ChatGPT Plus, route `codex` (`codex/default`), 2026-12-02 | not run | not run | not run | **2 of 9** | 0 of 9 | **17 of 20** | 0 of 2 | 61 to the plan, 277,170 in plus 561,920 cached, 40,337 out, 17 minutes |
| Cloud, measured: ChatGPT Plus, route `codex`, 2026-12-01 (store before the state fix; same pass) | not run | not run | not run | 1 of 9 | 0 of 9 | 18 of 20 | 0 of 1 | 61 to the plan, 355,092 in, 41,322 out, 18 minutes |
| Cloud, measured: Claude Max, route `code` (`haiku`), 2026-12-02 | not run | not run | not run | **3 of 9** | 0 of 9 | **19 of 20** | 0 of 3 | 61 to the plan, 134,765 out, 12 minutes (input not kept, see below) |
| Ceiling: the checked-in extraction fixture (written by an agent, not a model run) | 9 of 9 | 5 of 9 | 19 of 20 | 9 of 9 | 0 of 9 | 19 of 20 | 9 of 9 | 0 (replay) |

Results (all with `store_state`): `results/three-ways-{none,current,local}-ollama-2026-12-02.json` (with bge-m3),
`results/three-ways-{none,current,local}-novec-2026-12-02.json` (without vectors),
`results/three-ways-cloud-{codex,code}-novec-2026-12-02.json` (the cloud runs, with `usage_probe`) and
`results/three-ways-cloud-codex-novec-2026-12-01.json` (the first cloud run). The older `none`, `current` and `local`
files of 2026-11-30 and 2026-12-01 are the runs before the state fix and are kept for reference only.

What to read into it:

- **No AI keeps every general fact, and bge-m3 alone already finds 5 of 9 link-only facts.** Without extraction there
  are no links between people, tasks and decisions (0 edges), but the vector search (B with bge-m3) finds
  `pw-security-thursdays`, `pw-cutover-window`, `pg-tax-rates`, `pg-countersign` and `pi-backups` by meaning, with no
  reason path ("linked to X through"). Without vectors B finds 0. C without AI finds only 1 (`pi-backups`) where B finds
  5; why C does not keep the other 4 was not traced. So the no-AI read is not
  "almost no links": with bge-m3 the facts are reachable, they come without a reason.
- **The model on this Mac finds 3 to 5 of 9** and none with a valid reason path. Its two runs gave 3 (without
  vectors) and 5 (with bge-m3), and the extraction itself differed (93 and 86 claims), so the two are not directly
  comparable. On the runs before the state fix it gave 3 and 2, so one run says little. In its bge-m3 runs B found 0
  of 9, while B with the same Ollama bge-m3 found 5 in the no-AI and ceiling runs; the cause was not traced, so treat
  its vector numbers with care.
- **The real cloud runs are far below the ceiling.** With no vectors and 0 blocked connections in the bench's own
  process: ChatGPT Plus found **1 and 2 of 9** link-only facts in two runs (`pi-tampa`; then `pg-ledger-paused` and
  `pi-tampa`) and **18 and 17 of 20** general facts (missed `w-freeze` and `g-net-30`; then also `t-item13-waiting`).
  Claude Max found **3 of 9** (`pg-tax-rates`, `pg-ledger-paused`, `pi-tampa`) and **19 of 20** (missed `w-freeze`). None
  had a valid reason path. The checked-in fixture's 9 of 9 was written by an agent session after the gold was read
  (manifest `route: authored`, `measured: false`), so it is the ceiling a good extraction can reach, not what a cloud
  model does today. The bench text is invented, so these runs sent no project data. A cloud run with bge-m3 was not
  made.
- **The cloud runs used more tokens than the estimate.** On ChatGPT Plus (2026-12-02) the run read 277,170 input
  tokens plus 561,920 cached (13,756 a request) against the engine's `codex` estimate of 3,436 a request; the catalog
  was smaller than assumed (34,959 tokens, 573 a request, against 2,000). So the route's own fixed text (most likely
  the `codex` CLI's instructions; not traced further) is about 10,300 tokens a request above the estimate (about
  11,750 against the estimate with the measured catalog), most of it cached. The first run's counter kept only the uncached part (5,821 a request): against the estimate
  with the measured catalog (3,436 minus 2,000 plus 595 = 2,031), that part alone is about 3,790 tokens a request more,
  about 6% of a 5-hour window per 100 parts at 62.5K tokens a point. Output was 40,337 (661 a part) against the 500
  assumed. Section 2 uses the measured share for this reason. On Claude Max the run's output was 134,765 tokens (2,209
  a part, above the 2,000 cap the estimate assumes; not traced) and the catalog 42,808 (702 a request); its input was
  counted only as 122 uncached tokens, because the script did not keep cached tokens on that run (it does now,
  `cached_tokens`).
- **Which general fact is lost.** With the fixture C misses `w-freeze` (Acme change freeze); the G3 S2B section of
  [g0-baseline.md](g0-baseline.md) traced it to the per-source cut: its transcript holds 3 extracted items ranked
  above it. The model on this Mac with bge-m3 misses `g-net-30` (Globex payment terms) instead, and the ChatGPT Plus
  runs miss both (the second also `t-item13-waiting`); those causes were not investigated. Without AI, words alone (B)
  miss `w-item13-blocks-sso` and C finds it.

Measured on the way (this Mac's model, the bench's small parts only): the catalog was 420 to 471 tokens a request (the
estimate assumes 2,000) and the answer 229 to 239 tokens a part (the estimate assumes 500). The bench's parts average
178 characters against 1,444 in the owner's Pacenote project folder and about 2,500 in the code repository, so these
are not used to rescale the Pacenote numbers.

## 4. What the after-call notes already give with no extra request

The notes Pacenote writes after each call (one AI request that already runs today) and the commitments register are
read without any further AI request. On the bench fixture (15 notes files), re-measured on this branch's HEAD after
PB-153 (`memory_cost.py notes`, `results/notes-2026-12-01.json`):

| From | Facts |
|---|---:|
| Decisions (notes, Decisions section) | 10, each with a claim |
| Risks (notes, Risks section) | 1, with a claim |
| Tasks (register, from the notes' action items) | 10 |
| Agreements (register, PB-153 fields) | 0: the fixture's register rows (10 added from the notes, 1 marked done by the PM) carry no agreement fields, so none are counted |
| Tasks (Tracker) | 1 |
| Links between them | 0 |

That is 22 facts and 11 claims a read gets for free. These are counted on the invented fixture only. On a real project
each call's notes add their own decisions and action items the same way, and agreements appear once the register rows
carry the PB-153 fields (notes written after PB-153). The owner's folder was not counted this way, so the share on a
real project is not measured. In section 3 the no-AI read finds all 20 general facts while
words alone find 19: C without AI finds `w-item13-blocks-sso` (item 13 blocks SSO) and words alone do not; the cause
was not traced. These facts do not give links, so a link-only fact with its reason path needs extraction.

## 5. Recommendation: the daily ceiling for AI reading

The owner's direction is about 2 to 3% of a limit a day. It is read here as **the 5-hour limit**, because that is the
unit the app's ceilings use. On ChatGPT Plus the week was measured at about one seventh of the 5-hour share, so 3% of
a 5-hour limit a day is about 0.4% of the week a day, about 3% of the week over 7 days. 3% of a 5-hour limit is
**6 requests** at the 0.5% a request the app counts, or **13 requests** at the measured 0.23% on ChatGPT Plus.

**What the app would actually do:** the `codex` route runs `--ephemeral` and reports no usage, so a pass on it counts
the assumed 0.5% a request (`rules/evidence.yaml`). With a 3% ceiling the app would stop after **6 requests a day**,
which on ChatGPT Plus spends about 1.4% of the 5-hour window (measured). On Claude Max the probe's readings held no 5-hour
window either, so the same 0.5% count applies.

| What would be read | Fits in 3% a day? (app's 0.5% count; measured ChatGPT Plus 0.23%) |
|---|---|
| Pacenote (owner's project folder), last 7 days mean of calls (3.6 parts/day) | 1.8%; 0.8%: fits |
| Pacenote (owner's project folder), a real call day (1 call, 10.8 parts) | 5.4%: about 2 days at the app's count; 2.5% measured: one day would fit if the app counted what it spends |
| Pacenote (owner's project folder), first read (1,230 parts, 94% `research/`) | 615%: 205 days; 283% measured: 94 days at 3% a day |
| Pacenote code repo, median day of file changes (288 parts) | 144%; 66%: 22 to 48 times over |
| Bench fixture, a call day (1.8 parts) | 0.9%; 0.4% |

Recommendation:

1. **Daily ceiling on a plan: 3% of the 5-hour limit a day, for all projects together**, 1% a pass. At the app's own
   0.5% count that is 6 requests a day: it covers the owner's real 7-day call average (1.8% counted, 0.8% measured)
   and reads a single call day (10.8 parts) in 1.8 days, while it really spends about 1.4% of a ChatGPT Plus 5-hour
   window a day and about 0.2% of its week (about 1.4% of the week over 7 days). In the app's project memory
   settings: pass 1%, project and day 3%, all projects a day 3%; today's defaults are 10%, 30% and 30%. No separate
   weekly ceiling is needed at this level. This needs no code change.

   **What starts a pass, and how many it takes.** A pass starts after each call's notes are written, 10 minutes
   after the last change in the project folder, and once an hour while the Mac is idle and on power
   (`EvidenceService.swift`: `notesWritten`, `folderChanged`, `tick`; `EvidenceSchedule.shouldRun` in `Evidence.swift`).
   Each pass stops at its own 1% (2 requests at the app's count), and the project-day and all-projects-day caps add up
   the earlier passes of the day (`check_ceiling` in `livetips_m0/evidence/worker.py`). So the day's 3% takes 3
   passes: one after the call's notes plus two more from folder changes or idle hours (idle means 5 minutes without
   input, on power). A day with only the after-call pass reads 2 of a call's 10.8 parts, and the rest waits for the
   next passes. The figures below assume the 3 passes happen; on a day with fewer, reading is slower still.

   **Where 3% falls behind.** One request reads one part, so 3% buys 6 requests a day at the app's count (13 at the
   measured 0.23%). One owner call is 10.8 parts, so the ceiling keeps up with **0.56 calls a day across all
   projects** at the app's count (**1.21** measured on ChatGPT Plus). The owner's Pacenote folder averages 3.6 call
   parts a day (about one call every 3 days), so it keeps up there. A client project with 2 to 3 calls a day (20 to 30
   parts) costs 10% to 15% a day at the app's count (4.6% to 6.9% measured), and with 3% the unread queue grows by
   **14 to 24 parts every day** (7 to 17 measured) and never catches up (`budget_3pct.keep_up` in `summary.json`).
   The trade-off: keep 3% and let extraction of the newest calls lag, or raise the ceiling to about 5.4% (counted)
   for each call a day. The recommendation stays at 3% for the owner's own account: the after-call notes already
   give every call's decisions and action items with no extra request (section 4), so a lagging queue delays links
   and claims, not the call's decisions and tasks. For a project with more than about one call every two days, either
   accept that lag or raise its ceiling knowingly (the project-day and the all-projects-day settings both, since the
   second caps every project together); that is the owner's choice, not a default. The measured 0.23% is a 14-point
   move over 61 requests read in whole percent, so it could be up to about 0.25% a request (14.99 / 61).
2. **Calls first, files without AI.** A pass already reads transcripts of the last 14 days first, then notes, then
   files. With a 3% ceiling alone, the new calls are read first and then the file backlog (1,187 non-call parts in the
   owner's Pacenote folder, 1,151 of them in `research/`) takes whatever is left every day. A switch "read files
   without AI" does not exist yet: **follow-up task**. Files read without AI keep every general fact (section 3), and
   with bge-m3 the vector search still reaches 5 of 9 link-only facts, only without a reason path; the real cloud
   reads found 1 to 3 of 9. On a client project with fewer research docs and more calls (say 2 to 3 calls a
   day, roughly 20 to 30 parts), the call stream itself becomes the main driver.
3. **The first read and file links on the model on this Mac, or not at all**: free and off the account. The owner's
   Pacenote project folder's first read is about 5.4 hours on this Mac at most (an overnight job; the code repo is
   about 13.2 hours). Its link quality is low today (3 to 5 of 9), and the three measured cloud reads (no vectors) found
   1 to 3 of 9, so on this bench the plans gave no better links than this Mac. Routing files to this Mac and calls to
   the plan is also a **follow-up task**.
4. **On an API key the cheapest model is cheap enough for everything**: the owner's Pacenote project folder's first
   read is **$0.91 to $1.83** on Haiku 5.5 (about $1.96 at 2,209 output tokens a part) (**$0.82 to $1.75** on GPT-6 Luna), a call day is **$0.01 to $0.02**, and
   the 7-day call average is **under $0.01** a day. Code-repo days of file edits cost $0.13 to $0.48 on 6 of the 7
   days, but the busiest day (2026-11-27, 662 parts) costs **$0.46 to $0.96** on GPT-6 Luna and **$0.53 to $1.02** on
   Haiku 5.5. A ceiling of **$0.50 a day** covers daily calls and most days of file edits (6 of 7 at the 2,000 cap, 5 of 7 at the
   2,209 output tokens a part the Claude Max run wrote), and stops a runaway pass;
   on a day as busy as 2026-11-27 it stops the pass part way and the rest is read the next day (calls are read
   first, so they are not held back). A ceiling of $1.10 would read even that day in one go at the
   2,000 cap, with no headroom at 2,209 a part ($1.09).
5. **The cheapest saving is in the engine, not the ceiling**: **85%** of input tokens in the owner's Pacenote folder
   (79% in the code repo) are the fixed instructions and the catalog repeated in each request. Fewer, larger parts or a
   smaller catalog cut every number above (a follow-up task, no product change here).

## 6. Not measured, and how to measure it

These parts remain unmeasured:

- **Project memory follow-up: measure daily file changes in the owner's project folder.** The owner's
  `size --root` run of 2026-12-01 measured the full first read and every dated call, not the files changed by day, and
  this agent cannot read the owner's folder. On the owner's Mac, from `spikes/m0`:
  `python3 bench/cost/memory_cost.py size --root <project folder> --save /tmp/owner-size.json`, then copy
  `given.files_changed_by_day` (numbers only: files, documents, parts, characters, text tokens and input tokens per
  day, and `read_max`, the busiest single day with its date) into a new file
  `results/owner-files-changed-<run date>.json`. Do not add it to `results/owner-size-2026-12-01.json`: that file's
  7-day call window ends on 2026-12-01 and `summarize.py` reads its date from the name. Until then the code
  repository's days stand in for it (a busy code repository, not a PM folder).
- **Claude Max's 5-hour window (criterion 2).** The probe's readings held only the week; the 5-hour share on Claude
  stays the assumed 0.5% a request. Its weekly move in 61 requests was under one point, so the Claude Max weekly
  column is an upper bound (1/61 point a request), not a measured share. `rules/ai.yaml` says Claude
  Code's rate_limit_event can carry the 5-hour window, so whether the account or the parser drops it was not checked; if
  it is the parser, that is a product follow-up.
- **Output above the cap (criterion 2).** The Claude Max run wrote 2,209 output tokens a part against the 2,000 cap the
  USD figures assume (section 2); how often an API answer would be cut and split was not measured.
- **The local row with bge-m3 found 0 of 9 link-only facts in column B** (section 3; 5 of 9 in column C) while the
  no-AI row found 5 with the same embedder; whether that pass used the vectors was not traced (follow-up).
- **A cloud run with bge-m3 (criterion 3).** Only runs without vectors were made on the plans.
- **The app's own bge-m3 build (criterion 3)**: Ollama's bge-m3 stood in for it (needs the folder with
  `model_quantized.onnx` and `tokenizer.json`, `G0_BGE_M3_DIR`).

## How to rerun

From `spikes/m0` (nothing is sent anywhere except the local rows to 127.0.0.1, and the `cloud` row, which sends the
invented bench text to the plan route):

```
python3 bench/cost/memory_cost.py size --root <project folder>               # 2026-12-01 counts: results/owner-size-2026-12-01.json; a new run goes to a new dated file
python3 bench/cost/memory_cost.py all --end 2026-11-30 --save bench/cost/results/size-daily-2026-11-30.json
python3 bench/cost/memory_cost.py bench --save bench/cost/results/bench-2026-12-01.json
python3 bench/cost/three_ways.py --mode none --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode current --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode local --ollama-embed --tag ollama     # gemma4:26b in Ollama, about 13 minutes
python3 bench/cost/three_ways.py --mode none --no-vectors --tag novec        # and current, local the same way
python3 bench/cost/three_ways.py --mode cloud --route codex --no-vectors --tag codex-novec   # about 17 minutes, 61 plan requests, usage read before and after
python3 bench/cost/three_ways.py --mode cloud --route code --no-vectors --tag code-novec     # about 12 minutes, 61 plan requests
python3 bench/cost/memory_cost.py notes --save bench/cost/results/notes-2026-12-01.json
python3 bench/cost/summarize.py
```

The full run takes about an hour and a half, most of it the 7-day replay of the repository.
