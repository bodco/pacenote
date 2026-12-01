# Project memory: what reading costs (PB-157, 2026-12-01)

What project memory would send to an AI before it reads anything: the first read, a typical day of updates, and the
same project read without AI. Ukrainian version: [docs/uk/bench/memory-cost.md](../../uk/bench/memory-cost.md).

No cloud AI request was made for this page. Every count comes from the engine's own ingest and estimate (the code the
app runs before a pass), run on the texts that would be sent. Tokens are the engine's estimate (characters per token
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
  owner's Mac (numbers only, no text; `results/owner-size-2026-12-01.json`). It holds 213 active sources, of which 202
  documents are read by AI (193 files, 4 call transcripts, 4 call notes, 1 project state; the other 11 are the
  commitments register, briefs, sheets and link sidecars that are not sent to AI).
- **Pacenote code repository (changed files reference)**: the tracked files of this repository at `36ef850` exported
  with `git archive`, replayed day by day over 7 full days (2026-11-23 to 2026-11-29) from git history. The owner's
  project folder snapshot has dated calls (`calls_by_day`) but no day-by-day file edit history, so the code repository
  is kept as an upper bound for changed files per day. Note that it is a busy code repository (111 commits on main in
  those 7 days), not a typical PM folder.
- **Bench fixture**: the G0 prep project (gold v2 small set plus the prep overlay, as `run.py` builds it for the 9 of
  9 run): invented calls and documents of two clients. Its files do not change by day, so its day is the mean over the
  13 days that had a call.

| What | Sources | Parts | Tokens in / out (Claude estimate) |
|---|---:|---:|---:|
| Pacenote (owner's project folder), first read | 202 documents (213 active sources) | 1,230 | 5,492,643 / 615,000 |
| Pacenote (owner's project folder), a call day (mean of 4 call days, 1 call) | 1 call (transcript + notes) | 10.8 | 68,121 / 5,375 (text: 27,260) |
| Pacenote (owner's project folder), last 7 days mean (calls, 0.3 calls/day) | 2 calls in 7 days (transcript + notes) | 3.6 | 22,397 / 1,786 (text: 8,822) |
| Pacenote code repo, first read | 389 files | 2,856 | 13,780,459 / 1,428,000 |
| Pacenote code repo, median day of file changes (2026-11-23) | 40 files | 288 | 1,404,644 / 144,000 |
| Pacenote code repo, busiest day of file changes (2026-11-27) | 58 files | 662 | 3,304,099 / 331,000 |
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

Each of the 7 code-repo days (parts): 288, 218, 253, 309, 662, 295, 182; mean 315, median 288.

## 2. As a share of plan limits and in USD

**The plan shares are assumptions, not measurements.** The repository has no measured reading of a plan for this
work, and the plans' own pages were not checked in this step (no web access). Two anchors already in the repository are
used, both assumed:

- **0.5% of a 5-hour limit per request**: `pct_per_request_assumed` in `rules/evidence.yaml`, what a pass counts on a
  plan account that reports no usage. It applies to both Claude Max (route `code`) and ChatGPT Plus (route `codex`).
- **62,500 tokens per 1% of a 5-hour limit**: spec PB-52 section 9, one Codex preparation took 4% of a 5-hour window
  and is assumed to be 250K tokens. It is a ChatGPT figure; for Claude Max there is no token anchor.

There is **no anchor for a weekly limit** on either plan. The weekly share is: weekly % = 5-hour % x (size of a 5-hour
window / size of the week's limit), and that ratio is not known. It is measured by the calibration in section 6.

USD is on the cheapest API models in `cost.py` (Haiku 5.5 and GPT-6 Luna, both $0.10 in and $0.50 out per 1M
tokens, with the fixed prompt prefix priced at the unseen-cache 5-minute write rate of $0.125 per 1M), from typical
output (500 tokens/part) to the output cap (2,000 tokens/part). It does not include topic summaries.

| What | % of a 5-hour limit, 0.5% per request (Claude Max and ChatGPT Plus) | % of a 5-hour limit, 62.5K tokens per % (ChatGPT Plus) | Weekly limit | USD, Haiku 5.5 | USD, GPT-6 Luna | On this Mac (gemma4:26b) |
|---|---:|---:|---|---:|---:|---:|
| Pacenote (owner's project folder), first read | 615% | 86% | no anchor | $0.91 to $1.83 | $0.82 to $1.75 | 5.4 hours |
| Pacenote (owner's project folder), a call day (1 call) | 5.4% | 1.0% | no anchor | $0.01 to $0.02 | $0.01 to $0.02 | 4 minutes |
| Pacenote (owner's project folder), last 7 days mean (calls) | 1.8% | 0.3% | no anchor | under $0.01 | under $0.01 | 1 minute |
| Pacenote code repo, first read | 1,428% | 211% | no anchor | $2.22 to $4.36 | $1.99 to $4.13 | 13.4 hours |
| Pacenote code repo, median day of file changes | 144% | 21% | no anchor | $0.23 to $0.44 | $0.20 to $0.42 | 1.35 hours |
| Pacenote code repo, busiest day of file changes | 331% | 50% | no anchor | $0.53 to $1.02 | $0.46 to $0.96 | 3.2 hours |
| Bench fixture, first read | 31% | 4% | no anchor | $0.04 to $0.09 | $0.04 to $0.08 | 0.24 hours |
| Bench fixture, a call day | 0.9% | 0.1% | no anchor | under $0.01 | under $0.01 | under 1 minute |

For the two owner call-day rows, `calls_by_day` records the Claude text-token estimate (`27,260` and `8,822`); OpenAI
and local input tokens scale that text share by the same folder's measured route-to-Claude text ratio (`0.706` OpenAI,
`0.738` local) and add each route's exact per-part catalog and fixed instructions. Hours on this Mac use the speed
measured in section 3 (277 tokens a second, input and output together, on the bench's small parts), scaled by tokens.

The two plan anchors differ by about 5 to 7 times. Both say the same thing: the first read of the owner's Pacenote
project folder does not fit inside a safe daily share of a plan (86% to 615% of a 5-hour window), while daily calls
alone are small (0.3% to 1.8% on the 7-day average, 1.0% to 5.4% on a day with 1 call, and $0.01 to $0.02 on an API
key).

## 3. The GraphRAG bench three ways

The prep gold of G0 (`gold_prep.yaml`, small set, variant C through `run.py`'s own build): **9 link-only facts** (found
only by following links, the hop facts) and **20 general facts** (v1 prep facts). Only the extraction source changes;
topics are off in every row (the current setup without vectors gives the same counts with topics on). Script:
`spikes/m0/bench/cost/three_ways.py`.

**Vectors.** The task asks for the no-AI row with bge-m3. The app's own bge-m3 folder is empty on this Mac (no
`model_quantized.onnx`), so the vectors come from **Ollama's `bge-m3`** on 127.0.0.1, which answers the same
`/api/embed` request the app's embed server answers. It is the same model family, not byte for byte the app's int8
build. Each way was also run without vectors, the way the published 12.4 gate numbers are measured.

| Way | Link-only facts, with bge-m3 | General facts, with bge-m3 | Link-only, no vectors | General, no vectors | Valid reason on found links | AI requests |
|---|---:|---:|---:|---:|---:|---|
| No AI: deterministic ingest, words and bge-m3 | 1 of 9 | 20 of 20 | 0 of 9 | 20 of 20 | 0 of 1 | 0 |
| The model on this Mac (gemma4:26b) | 2 of 9 | 19 of 20 | 3 of 9 | 20 of 20 | 0 of 2, 0 of 3 | 62 and 61 to 127.0.0.1, 106K to 110K in, 13K to 15K out, 7 to 8 minutes each |
| Current setup (checked-in extraction fixture) | 9 of 9 | 19 of 20 | 9 of 9 | 19 of 20 | 9 of 9 | 0 (replay) |

Results: `results/three-ways-{none,current,local}-ollama-2026-12-01.json` (with bge-m3),
`results/three-ways-{none,current}-novec-2026-12-01.json` and `results/three-ways-local-novec-2026-11-30.json`
(without vectors; the 2026-11-30 files of `none` and `current` give the same counts).

What to read into it:

- **No AI keeps every general fact and finds almost no links.** Without extraction there are no links between people,
  tasks and decisions (0 edges). The one link-only fact it finds (`pi-backups`) comes from bge-m3 matching by meaning,
  and it has no reason path. B (words only) is 0 of 9 in every row.
- **The model on this Mac finds 2 to 3 of 9 links** and none with a valid reason path (the "linked to X through"
  line). Its two runs gave 3 (without vectors) and 2 (with bge-m3), but the extraction itself also differed (61 and
  62 requests, 93 and 99 claims), so the two are not directly comparable.
- **The current setup is not a cloud model.** The checked-in fixture was written by an agent session (manifest
  `route: authored`, `measured: false`), and its instructions were written after the gold was read. 9 of 9 is the
  ceiling a good extraction can reach on this bench, not a measured cloud result. A real cloud run needs the owner's
  yes (`run.py --extract <route>`) and was not made.
- **Which general fact is lost.** With the fixture C misses `w-freeze` (Acme change freeze); the G3 S2B section of
  [g0-baseline.md](g0-baseline.md) traced it to the per-source cut: its transcript holds 3 extracted items ranked
  above it. The model on this Mac with bge-m3 misses `g-net-30` (Globex payment terms) instead; that cause was not
  investigated. Without AI, words alone (B) miss `w-item13-blocks-sso` and C finds it.

Measured on the way (this Mac's model, the bench's small parts only): the catalog was 399 to 416 tokens a request (the
estimate assumes 2,000) and the answer 216 to 239 tokens a part (the estimate assumes 500). The bench's parts average
178 characters against 1,444 in the owner's Pacenote project folder and about 2,500 in the code repository, so these
are not used to rescale the Pacenote numbers.

## 4. What the after-call notes already give with no extra request

The notes Pacenote writes after each call (one AI request that already runs today) and the commitments register are
read without any further AI request. On the bench fixture (15 notes files):

| From | Facts |
|---|---:|
| Decisions (notes, Decisions section) | 10, each with a claim |
| Risks (notes, Risks section) | 1, with a claim |
| Tasks (register, from the notes' action items) | 10: 9 commitments, 1 "we will try" proposal |
| Tasks (Tracker) | 1 |
| Links between them | 0 |

That is 22 facts and 11 claims a read gets for free. In section 3 the no-AI read finds all 20 general facts while
words alone find 19: C without AI finds `w-item13-blocks-sso` (item 13 blocks SSO) and words alone do not; the cause
was not traced. These facts do not give links, so the link-only facts need extraction.

## 5. Recommendation: the daily ceiling for AI reading

The owner's direction is about 2 to 3% of a limit a day. It is read here as **the 5-hour limit**, because that is the
unit the app's ceilings use and there is no anchor for the weekly one. 3% of a 5-hour limit is **6 requests** (0.5% a
request) or **187,500 tokens** (62.5K tokens a percent).

| What would be read | Fits in 3% a day? |
|---|---|
| Pacenote (owner's project folder), last 7 days mean of calls (3.6 parts/day) | 0.3% to 1.8%: fits inside 3% a day on both anchors |
| Pacenote (owner's project folder), a real call day (1 call, 10.8 parts) | 1.0% to 5.4%: fits on the token anchor (about 3 calls a day), takes about 2 days at 3% on the request anchor |
| Pacenote (owner's project folder), first read (1,230 parts, 94% `research/`) | 86% to 615%: 29 to 205 days at 3% a day |
| Pacenote code repo, median day of file changes (288 parts) | 21% to 144%: 7 to 48 times over |
| Bench fixture, a call day (1.8 parts) | 0.1% to 0.9% |

Recommendation:

1. **Daily ceiling on a plan: 3% of the 5-hour limit a day, for all projects together**, 1% a pass. That covers the
   owner's real 7-day call average (0.3% to 1.8% a day) and lets a single call day (10.8 parts, 1.0% to 5.4%) finish
   within 1 to 2 days without touching the owner's own work limit. In the app's project memory settings: pass 1%,
   project and day 3%, all projects a day 3%; today's defaults are 10%, 30% and 30%. The weekly limit gets no ceiling
   until it is calibrated (section 6). This needs no code change.
2. **Calls first, files without AI.** A pass already reads transcripts of the last 14 days first, then notes, then
   files. With a 3% ceiling alone, the new calls are read first and then the file backlog (1,187 non-call parts in the
   owner's Pacenote folder, 1,151 of them in `research/`) takes whatever is left every day. A switch "read files
   without AI" does not exist yet: **follow-up task**. Files read without AI keep every general fact (section 3); a
   link-only fact from files is lost. On a client project with fewer research docs and more calls (say 2 to 3 calls a
   day, roughly 20 to 30 parts), the call stream itself becomes the main driver.
3. **The first read and file links on the model on this Mac, or not at all**: free and off the account. The owner's
   Pacenote project folder's first read is about 5.4 hours on this Mac (an overnight job; the code repo is about 13.4
   hours). Its link quality is low today (2 to 3 of 9). Routing files to this Mac and calls to the plan is also a
   **follow-up task**.
4. **On an API key the cheapest model is cheap enough for everything**: the owner's Pacenote project folder's first
   read is **$0.91 to $1.83** on Haiku 5.5 (**$0.82 to $1.75** on GPT-6 Luna), a call day is **$0.01 to $0.02**, and
   the 7-day call average is **under $0.01** a day (even a busy code-repo day is $0.20 to $0.44). A ceiling of
   **$0.50 a day** easily covers daily calls and normal file edits and stops a runaway pass.
5. **The cheapest saving is in the engine, not the ceiling**: **85%** of input tokens in the owner's Pacenote folder
   (79% in the code repo) are the fixed instructions and the catalog repeated in each request. Fewer, larger parts or a
   smaller catalog cut every number above (a follow-up task, no product change here).

## 6. Not measured, and how to measure it

These parts remain unmeasured (no cloud AI calls were made in this task):

- **Daily file changes in the owner's project folder (criterion 1).** The owner's `size --root` run measured the full
  first read and every dated call (`calls_by_day`), not day-by-day file diffs inside that folder. Changed files per day
  are shown from the Pacenote code repository's 7-day git history instead.
- **Plan shares and the weekly limit (criterion 2).** Both anchors are assumed and there is no weekly anchor.
  Calibration requires one pass on route `code` and one on `codex` on a small project, then reading tokens,
  `pct_before` and `pct_after` from the run row and the weekly percent the app shows.
- **A real cloud extraction (criterion 3)** for the bench's third row (`run.py --extract <route>`).
- **The app's own bge-m3 build (criterion 3)**: Ollama's bge-m3 stood in for it (needs the folder with
  `model_quantized.onnx` and `tokenizer.json`, `G0_BGE_M3_DIR`).

## How to rerun

From `spikes/m0` (nothing is sent anywhere except the local rows to 127.0.0.1):

```
python3 bench/cost/memory_cost.py size --root <project folder>               # counts saved in results/owner-size-2026-12-01.json
python3 bench/cost/memory_cost.py all --end 2026-11-30 --save bench/cost/results/size-daily-2026-11-30.json
python3 bench/cost/memory_cost.py bench --save bench/cost/results/bench-2026-12-01.json
python3 bench/cost/three_ways.py --mode none --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode current --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode local --ollama-embed --tag ollama     # gemma4:26b in Ollama, about 13 minutes
python3 bench/cost/three_ways.py --mode none --no-vectors --tag novec        # and current, local the same way
python3 bench/cost/summarize.py
```

The full run takes about an hour and a half, most of it the 7-day replay of the repository.
