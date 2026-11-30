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
- **Tokens in**: per request, the part's text plus the fixed instructions (about 1,800 tokens, the same in every
  request) plus the list of known people and things (the catalog, assumed 2,000 tokens until measured on a real
  model). **Tokens out**: the answer, assumed 500 per part (cap 2,000).

## 1. What a read sends

Two projects:

- **Pacenote** (the owner's real project): the tracked files of this repository at `36ef850`, exported with
  `git archive` (a rerun reads the newer HEAD, which holds this page and its results, so its counts come out a little
  higher). The owner's call transcripts are in the ignored `live/` folder, outside what the team may read, so
  **real calls are not in these numbers**; a call is shown separately below at an assumed length.
- **Bench fixture**: the G0 prep project (gold v2 small set plus the prep overlay, as `run.py` builds it for the 9 of
  9 run): invented calls and documents of two clients.

The "typical day" replays the repository's last 7 full days (2026-11-23 to 2026-11-29) from git history: each day's
changed files are ingested over the day before, with every earlier part already read, so only what changed that day
counts. This is a busy code repository (111 commits on main in those 7 days), not a typical PM folder. The bench
fixture's day is its calls: its files do not change by day, so its day is the mean over the 13 days that had a call.

| What | Sources | Parts | Tokens in / out (Claude estimate) |
|---|---:|---:|---:|
| Pacenote, first read | 389 files | 2,856 | 13,780,459 / 1,428,000 |
| Pacenote, median day (2026-11-23) | 40 files | 288 | 1,404,644 / 144,000 |
| Pacenote, busiest day (2026-11-27) | 58 files | 662 | 3,304,099 / 331,000 |
| Bench fixture, first read | 58 (28 files, 9 transcripts, 15 notes, 6 other) | 61 | 236,147 / 30,500 |
| Bench fixture, a call day (1.2 calls) | transcripts and notes | 1.8 | 6,968 / 900 |
| One new call, 45,000 characters (assumed length) | 1 transcript | 8 | 48,427 / 4,000 |
| One new call, 60,000 characters (assumed length) | 1 transcript | 11 | 65,837 / 5,500 |

Each of the 7 days (parts): 288, 218, 253, 309, 662, 295, 182; mean 315, median 288.

Where the Pacenote first read goes: `spikes/` 1,112 parts, `docs/` 631, `rules/` 405, top-level files 171, `skill/`
104, everything else 433. Of the 13.8M input tokens only **2.9M (21%) are project text**; 5.1M (37%) are the fixed
instructions repeated in every request and 5.7M (41%) the assumed catalog. The per-request overhead, not the text,
is most of the cost.

The call rows take `Fixtures/golden-call.md` (a recorder transcript) repeated to 45,000 and 60,000 characters (the
spec's assumed call and the follow-up's cap). They show the size of a call, not a measured real call.

## 2. As a share of plan limits and in USD

**The plan shares are assumptions, not measurements.** The repository has no measured reading of a plan for this
work, and the plans' own pages were not checked in this step (no web access). Two anchors already in the repository are used, both assumed:

- **0.5% of a 5-hour limit per request**: `pct_per_request_assumed` in `rules/evidence.yaml`, what a pass counts on a
  plan account that reports no usage. It applies to both Claude Max (route `code`) and ChatGPT Plus (route `codex`).
- **62,500 tokens per 1% of a 5-hour limit**: spec PB-52 section 9, one Codex preparation took 4% of a 5-hour window
  and is assumed to be 250K tokens. It is a ChatGPT figure; for Claude Max there is no token anchor.

There is **no anchor for a weekly limit** on either plan. The weekly share is: weekly % = 5-hour % x (size of a 5-hour
window / size of the week's limit), and that ratio is not known. It is measured by the calibration in section 6.

USD is on the cheapest API models in `cost.py` (Haiku 5.5 and GPT-6 Luna, both $0.10 in and $0.50 out per 1M
tokens), from typical output to the output cap. It does not include topic summaries.

| What | % of a 5-hour limit, 0.5% per request (Claude Max and ChatGPT Plus) | % of a 5-hour limit, 62.5K tokens per % (ChatGPT Plus) | Weekly limit | USD, Haiku 5.5 | USD, GPT-6 Luna | On this Mac (gemma4:26b) |
|---|---:|---:|---|---:|---:|---:|
| Pacenote, first read | 1,428% | 211% | no anchor | $2.22 to $4.36 | $1.99 to $4.13 | 13.4 hours |
| Pacenote, median day | 144% | 21% | no anchor | $0.23 to $0.44 | $0.20 to $0.42 | 1.35 hours |
| Pacenote, busiest day | 331% | 50% | no anchor | $0.53 to $1.02 | $0.46 to $0.96 | 3.2 hours |
| Bench fixture, first read | 31% | 4% | no anchor | $0.04 to $0.09 | $0.04 to $0.08 | 0.24 hours |
| Bench fixture, a call day | 0.9% | 0.1% | no anchor | under $0.01 | under $0.01 | under 1 minute |
| One call, 45,000 characters | 4% | 0.7% | no anchor | $0.01 | $0.01 | 3 minutes |
| One call, 60,000 characters | 5.5% | 1.0% | no anchor | $0.01 to $0.02 | $0.01 to $0.02 | 4 minutes |

Hours on this Mac use the speed measured in section 3 (277 tokens a second, input and output together, on the
bench's small parts), scaled by tokens.

The two anchors differ by about 7 times. Both say the same thing: the first read of this repository does not fit
any plan's day, and a typical day of its file changes alone is far above 3% of a 5-hour limit.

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
178 characters against about 2,500 in the repository, so these are not used to rescale the Pacenote numbers.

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
| A new call of 45,000 characters (8 parts) | 0.7% to 4%: under 1 call a day on the request anchor (0.75), about 4 on the token anchor |
| A typical day of this repository's file changes (288 parts) | 21% to 144%: 7 to 48 times over |
| The first read of this repository (2,856 parts) | 211% to 1,428%: 70 to 476 days at 3% a day |
| A call day of the bench fixture (1.8 parts) | 0.1% to 0.9% |

Recommendation:

1. **Daily ceiling on a plan: 3% of the 5-hour limit a day, for all projects together**, 1% a pass. In the app's
   project memory settings: pass 1%, project and day 3%, all projects a day 3%; today's defaults are 10%, 30% and
   30%. The weekly limit gets no ceiling until it is calibrated (section 6). This needs no code change.
2. **Calls first, files without AI.** A pass already reads transcripts of the last 14 days first, then notes, then
   files. With a 3% ceiling alone, the new calls are read first and then the file backlog (2,856 parts here) takes
   whatever is left every day. A switch "read files without AI" does not exist yet: **follow-up task**. Files read
   without AI keep every general fact (section 3); a link-only fact from files is lost.
3. **The first read and file links on the model on this Mac, or not at all**: free and off the account. This
   repository's first read is about 13 hours, its typical day about 1.4 hours, so it is an overnight job. Its link
   quality is low today (2 to 3 of 9). Routing files to this Mac and calls to the plan is also a **follow-up task**.
4. **On an API key the cheapest model is cheap enough for files too**: a typical repository day $0.23 to $0.44, the
   first read $2.22 to $4.36. A ceiling of **$0.50 a day** covers a typical day and stops the busiest.
5. **The cheapest saving is in the engine, not the ceiling**: 79% of input tokens are the fixed instructions and the
   catalog repeated in each request. Fewer, larger parts or a smaller catalog cut every number above (a follow-up
   task, no product change here).

## 6. Not measured, and how to measure it

These parts of the task are **not met** in this step:

- **Real calls (criterion 1).** The owner's transcripts are in the ignored `live/` folder. On the owner's Mac, from
  `spikes/m0`, run `python3 bench/cost/memory_cost.py size --root <project folder>`: it prints the same counts with
  the calls and the call parts per day of the last 7 days (`calls_by_day`), and sends nothing. The store goes to a
  temp folder when the project folder holds the script.
- **Plan shares and the weekly limit (criterion 2).** Both anchors are assumed and there is no weekly anchor.
  Calibration: one pass on route `code` and one on `codex` on a small project, then read tokens, `pct_before` and
  `pct_after` from the run row and the weekly percent the app shows. It sends project text to the plan, so it needs
  the owner's yes.
- **A real cloud extraction (criterion 3)** for the bench's third row (`run.py --extract <route>`, owner's yes).
- **The app's own bge-m3 build (criterion 3)**: Ollama's bge-m3 stood in for it (needs the folder with
  `model_quantized.onnx` and `tokenizer.json`, `G0_BGE_M3_DIR`).

## How to rerun

From `spikes/m0` (nothing is sent anywhere except the local rows to 127.0.0.1):

```
python3 bench/cost/memory_cost.py all --end 2026-11-30 --save bench/cost/results/size-daily-2026-11-30.json
python3 bench/cost/memory_cost.py bench --save bench/cost/results/bench-2026-12-01.json
python3 bench/cost/memory_cost.py call_size --save bench/cost/results/call-size-2026-12-01.json
python3 bench/cost/three_ways.py --mode none --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode current --ollama-embed --tag ollama
python3 bench/cost/three_ways.py --mode local --ollama-embed --tag ollama     # gemma4:26b in Ollama, about 13 minutes
python3 bench/cost/three_ways.py --mode none --no-vectors --tag novec        # and current, local the same way
python3 bench/cost/summarize.py
```

The full run takes about an hour and a half, most of it the 7-day replay of the repository.
