# PB-126: cost per call hour by model (Haiku-class vs Sonnet-class)

Research only, no product code. Written 2026-12-04. Question: what does one hour of a live call cost in Pacenote for
the prep brief, the live tips loop and the notes after the call, on a Haiku-class and a Sonnet-class model, so the
owner can pick defaults and plan pricing.

## 1. Summary

- **Typical 60-minute call on an API key: about $0.29 all on Haiku 5.5, about $1.5 with the Sonnet 5.5 prep and
  notes and Haiku live tips, about $2.4 if the live tip model is Sonnet.** Low to high: $0.09 to $0.77 (all Haiku),
  $0.96 to $2.72 (Sonnet prep and notes, Haiku live).
- **The live stage is the one that scales with the hour, and it is cheap on Haiku (about $0.21 typical) and very
  expensive on Sonnet (about $1.2 for the Sonnet tip model, about $4.0 if classify and the call picture also move to
  Sonnet).** Prep and notes are per call, not per hour, and are where Sonnet costs the most in absolute terms.
- **The live estimate is the weakest number**: no per-request live rows exist on disk (section 6). The typical
  scenario is fitted to one old measurement (section 4), so treat it as an order of magnitude, not a price list.
- By default the preparation and the after-call jobs run on the Claude account (plan limits, no dollars) and only
  live tips run on the API key. The dollar figures apply to an API-key user or to the plan-equivalent value.

## 2. Prices and where they come from

USD per 1M tokens, from `spikes/m0/livetips_m0/cost.py` (`PRICES`), which names the source
<https://platform.claude.com/docs/en/about-claude/pricing> and was last checked **2026-10-21**. **Not re-verified on
2026-12-04**: a web search was not available in this step. The owner should confirm the table before it goes into
public pricing.

| Model | Input | Cache write 5 min | Cache write 1 h | Cache read | Output |
|---|---:|---:|---:|---:|---:|
| `haiku-5-5` (prompts up to 100K tokens) | 0.10 | 0.125 | 0.20 | 0.01 | 0.50 |
| `sonnet-5-5` | 2.00 | 2.50 | 4.00 | 0.10 | 10.00 |
| `opus-5-5` | 4.00 | 5.00 | 8.00 | 0.20 | 20.00 |

Sonnet is 20x Haiku on input, output and writes, and 10x on cache reads. The live loop uses the 1 hour cache
(`cache_ttl: "1h"` in `CallEngine.swift` `startSidecar`), so writes are priced in the 1 h column.
The owner's ledger is consistent with these prices: an `after_notes` Sonnet pair (37,932 in, 10,000 out) is recorded as
$0.1759, and 37,932 x 2 + 10,000 x 10 per 1M is $0.1759.

## 3. What runs, and how often (from the code)

### Live tips loop (per hour of call)

Roles and models come from `Settings.swift` (`classify` and `tip` both default to `claude-haiku-5-5`) and the engine
(`livetips_m0/engine.py`). Three kinds of request run during a call:

| Role | Model | Trigger and hard bound | Prompt | Output |
|---|---|---|---|---|
| classify | classify model | a routed line (question, name, request), plus a periodic one every 20 s when the other side speaks and proactive is on (`periodic_classify_s`: at most 180 an hour from the periodic path) | cached prefix (rules + brief + fact book) and cached earlier lines, plus an uncached tail | max 60 tokens, thinking disabled |
| tip | tip model | after classify, or in parallel for a question to the PM; the non-red gap is 45 s (`rules/diet.yaml` `active_rate_seconds`, scaled by Tip frequency: 90 s fewer, 22.5 s more); red tips, answers and wrap checks have their own timing | same cached prefix, tail of 90 to 210 s (up to 60 lines), the tips already given | max 900 tokens, thinking `between_tools` |
| call picture (situation) | classify model | every 10 s at most when there are new lines (`situation_interval_s` 10, so at most 360 an hour), uncached (`cache_ttl=None`), merged when one is still running | state JSON + speech points + 12 earlier lines + up to 60 new lines + its own rules | max 900 tokens |

A second request goes out when Claude is slow (hedge, after 2 s for classify and 3 s for tip); the losing request is
billed too (`hedge_extra` in `_extra_usage`).

Size of the cached prefix, measured by rendering the real rules (no model call): the tip rules block is 7,349 characters
(about 1.8K tokens). The brief is read up to 40,000 characters (about 10K tokens at 4 characters a token; Ukrainian text
is more per character), the call header and fact book add a few thousand. The prefix is therefore about 5K tokens (low),
10.5K (typical), 22K (high). The earlier-lines block moves in 120 s buckets, so it is rewritten about 30 times an hour.

### Prep (per call, not per hour)

`rules/prep.yaml` and `rules/ai.yaml`: Claude Code headless (`claude -p`) or the API runner (`apiprep.py`, default
`claude-sonnet-5-5`). A chain of steps that read files and re-send a growing context: cache reads of 1 to 4 million
tokens and 25 to 35K output tokens per brief (`docs/en/live-tips.md` section 14.1g). On the API with tools or
parallel on there is a budget of $1.50 a preparation (`budget_usd_default`). The optional checker runs on Haiku
(`prepverify.py`).

### Wrap-up (per call)

`callnotes.py`: the transcript is cut into parts of 25,000 characters (`PART_CHARS`); one request per part (max 6,000
out), one merge request (max 10,000 to 12,000 out), one fix request when numbers or questions are missing (max 12,000
out), the readable meeting notes (one more request), then the follow-up email (`followup.py`, own request) and, when
switched on, the sheet check, agreements and quality judge. The default model of the engine modules is
`claude-sonnet-5-5`; the app passes the **Settings "After the call" model, whose code default is `claude-opus-5-5`**
(`Settings.swift` `models.analysis`; `CallEngine.swift` line 1169 passes it to `wrapup_notion --model`). Whether the AI
route rewrites that model before the run was not traced; the ledger shows Sonnet, Opus and Haiku after-call runs in
practice. The follow-up (`followup.py`) goes through `oneshot.ask_json`, one request; its size is assumed. Real call
sizes: `docs/en/bench/memory-cost.md` section 1 gives 22K to 45K tokens per call day, but that is the transcript **and**
the notes together (the 4 transcripts are 53,955 tokens in 22 parts, so a transcript is about half). The lengths of
those calls are not recorded, so none of them is called "an hour"; a one-hour call is assumed to be 2 to 4 parts.

## 4. Calibration data used (aggregates only)

| Source | What it gives |
|---|---|
| `docs/en/live-tips.md` 14.1f (owner decision of 29.10.2026) | A 14-minute recording: Haiku tips $0.05, Sonnet $0.27 (the page does not say what else was held equal; this document assumes classify and the call picture stayed on Haiku). Per hour: $0.21 and $1.16. Same page: a typical call "costs about $1.05 for 30 minutes and $1.15 for an hour" (Sonnet prep + Haiku tips), so the live hour is about $0.20 |
| `docs/en/live-tips.md` 14.1g | Prep measured once (15-minute stand-up, 3 earlier calls): Sonnet API $0.77 (25.5K out, 1.17M cache read, 31 steps); Sonnet with digest $0.99 (29.8K out, 1.89M read); Opus $2.57 (35.6K out, 4.25M read) |
| `~/Library/Application Support/LiveTips-pacenote/state/spend-ledger.jsonl` (owner's Mac, 2026-10-29 to 2026-11-21, 136 rows) | `after_notes`, Sonnet 5.5, API: 2 requests, 37,932 in, 10,000 out, $0.176 (so about $0.09 a request). `notes_test`, Sonnet 5.5: 18 requests, 97,305 in, 95,423 out, $1.149. Account route `after` rows (dollars as recorded, plan-equivalent), grouped by gaps of 10 minutes: Sonnet 17 runs of 3 to 4 requests at $0.11 to $0.28 (typical $0.19), Opus 6 runs at $0.36 to $0.69 (typical $0.50), Haiku 7 runs at $0.00 to $0.02; 3.8K to 5.7K output tokens a request. Call lengths are not in the ledger |
| `.../LiveTips/state/spend-ledger.jsonl` (2026-11-23 to 2026-12-02, 2,449 rows) | Only `evidence` and `usage_probe` rows (local, Codex and Claude plan); nothing about live tips |
| `CHANGELOG.md` around line 2903 | The meeting-notes request: "about $0.05 to $0.10 a call" |

How the numbers were derived:

- **Prep.** At the 5.5 prices the measured Sonnet run is $0.372 for output plus cache reads, so the other $0.40 is
  cache writes and input, about 160K write tokens at the 5-minute rate. That is the assumption behind every prep row.
  The Opus row ($2.57) fits the 5.5 table (and `opus-5-5` is the table's own row), so the old runs are consistent with
  the 5.5 prices; the `sonnet-5` row would fit the Sonnet run too.
- **Live.** The typical scenario was solved on the two 29.10 points: Haiku $0.214 an hour and Haiku classify with
  Sonnet tip $1.157 an hour. With classify, call picture and hedge about $0.16 and the tip share about $0.06 on Haiku
  (about 17 to 20 times more on Sonnet), the model gives $0.214 and $1.18. **This is a fit to two numbers from one
  recording, not an independent check**, and it assumes that only the tip model changed between those two runs.
  Low and high move request counts and sizes around that point; they are not measured.
- **Wrap-up.** Anchored on the ledger's real notes runs (3 to 4 requests, Sonnet $0.19 typical, Opus $0.50 typical,
  Haiku about $0.01, plan-equivalent) plus the follow-up and the optional passes (fix, agreements, sheet check), which
  are assumed at about $0.10 on Sonnet. Low is the cheapest notes run alone, high is 4 parts with every optional pass.

## 5. Results

### Assumptions per scenario

| | Low | Typical | High |
|---|---|---|---|
| Classify requests an hour (uncached tail in) | 40 (1.2K) | 150 (1.8K) | 300 (2.5K) |
| Tip requests an hour (uncached in / out) | 25 (1.5K / 400) | 65 (2.5K / 800) | 110 (3.5K / 1,200) |
| Call picture requests an hour (in / out) | 60 (1.5K / 200) | 220 (3K / 350) | 360 (4.5K / 600) |
| Cached prefix read per classify or tip | 5K | 10.5K | 22K |
| Cache write an hour (1 h rate) | 12K | 50K | 150K |
| Hedge extra | 0% | 5% | 15% |
| Prep (tokens out, cache read, 5 min write) | 25.5K, 1.17M, 160K | 29.8K, 1.89M, 190K | 60K, 4M, 400K |
| Wrap-up (Sonnet, USD, anchored on ledger runs, section 4) | 0.15 (one notes run plus follow-up) | 0.30 | 0.60 (4 parts, every optional pass) |

### Cost of a 60-minute call, USD, by stage and model

| Stage | Model | Low | Typical | High |
|---|---|---:|---:|---:|
| Prep (once per call) | Haiku 5.5 (unmeasured) | 0.04 | 0.06 | 0.12 |
| | Sonnet 5.5 | 0.77 | 0.96 | 1.50 (the $1.50 budget cap; uncapped 2.00) |
| | Opus 5.5 (one measured run: $2.57; low and typical use it, high is an estimate) | 2.57 | 2.57 | 4.00 |
| Live, tips and call picture, Haiku for all three roles (the default) | Haiku 5.5 | 0.04 | 0.21 | 0.62 |
| Live, Haiku classify and call picture, Sonnet tip | mixed | 0.23 | 1.18 | 3.33 |
| Live, Sonnet for all three roles (not a default) | Sonnet 5.5 | 0.66 | 4.04 | 11.39 |
| Wrap-up | Haiku 5.5 | 0.01 | 0.02 | 0.03 |
| | Sonnet 5.5 | 0.15 | 0.30 | 0.60 |
| | Opus 5.5 (the Settings code default; ledger notes runs alone: $0.36 to $0.69) | 0.30 | 0.60 | 1.20 |

Live split, typical scenario, Haiku for all three: classify $0.05, tips $0.05, call picture $0.10, hedge $0.005. The call
picture is the largest live line on Haiku because it is uncached and runs up to every 10 s; with Sonnet on it, it is
half of the live cost.

### Whole call, 60 minutes

| Choice | Low | Typical | High |
|---|---:|---:|---:|
| Everything on Haiku 5.5 | 0.09 | 0.29 | 0.77 |
| Sonnet prep and wrap-up, Haiku live (recommended mix) | 0.96 | 1.47 | 2.72 |
| Sonnet prep and wrap-up, Sonnet tip, Haiku classify and picture | 1.15 | 2.44 | 5.43 |
| Same as the recommended mix with an Opus wrap-up (the Settings code default) | 1.11 | 1.77 | 3.32 |

What the table does not include (all off by default or sampled): the call agent (up to $1 a call, `max_usd_per_call`,
$0.30 a question), deep lookups (up to 12 a call; no per-lookup cap of their own, only the spending limits; one
measured Claude Code search was $0.33, `CHANGELOG.md` near line 2815), HELP NOW and typed questions (they use the tips or prep model, a
few requests), the prep checker (Haiku, $0.25 cap), the quality judge (estimate $0.15 a rated call, at most 1 a day)
and project memory passes (see `docs/en/bench/memory-cost.md`).

## 6. Where the estimate is weakest, and how to measure it

1. **No live per-request data on disk.** Paths searched: `~/Library/Application Support/LiveTips`,
   `LiveTips-pacenote` and `LiveTips.before-split` (`state/spend-ledger.jsonl`: no live-tip rows; `usage/2026-11.jsonl`:
   7 events, no `call_ended`, `tip_shown` or `prepare_run`; `prep-runs/**/run.json`: none), and `~/work/Bodco`
   (`*.app.llm.jsonl`: none). The engine writes the per-request log to `<call stem>.app.llm.jsonl` in the call's
   folder (`engine.py` `out_llm`), which was not reachable from here. The live numbers are therefore code bounds plus
   one 14-minute recording from 29.10. Measure, from `spikes/m0` on a Mac that has the call folders:
   `python3 -m livetips_m0.report <run folder holding *.app.run.json> --calls-root <call folders> --md-out report.md`
   (it prints `usd_per_hour`, `cache_share` and latency per run), and sum `input`, `cache_read`, `cache_write_*`,
   `output` of `*.app.llm.jsonl` by `role`. Copy only the totals, never the lines (they hold `text_head`).
2. **The call picture (situation) is the biggest unknown.** It is 49% of typical live cost on Haiku and 52% on Sonnet,
   and its real frequency depends on how often `situation_due` fires. Telemetry to add: count of `situation` requests
   and their input and output tokens per call (the llm log has them; add them to the `call_ended` usage event as
   numbers).
3. **Cache hit rate in the loop.** The model assumes the prefix is a cache read. A miss (prefix under the model's
   minimum cacheable size, a rebuilt brief block after a correction, a TTL lapse) bills the 10K prefix at input or
   write price: on Sonnet that is about $0.02 (input) to $0.04 (1 h write) a request. The Gemini route already showed a cache that never hit.
   Telemetry: `cache_read / (cache_read + input + cache_write)` per role per call.
4. **Tip output size and thinking.** Tips are allowed 900 tokens with thinking `between_tools`; the fit puts the typical
   tip at 800 output tokens, which may include reasoning. The llm log has a `reasoning` field; log it as a number.
5. **The fit assumes equal request counts in both 29.10 runs.** The 5.4x Sonnet to Haiku ratio is below the 17x to 20x
   price ratio because classify and the call picture stayed on Haiku in the Sonnet run (that is how the tip share was
   solved). On 29.10 Sonnet also showed 100% of tips on time and Haiku 40%; if the two models produced different numbers
   of tips, the tip share is off. One recording is not enough; replay 3 to 5 real calls on both models and compare
   requests, tokens and tips shown.
6. **Prep on Haiku was never run.** Its row assumes the Sonnet token counts; a weaker model may take more steps or fail
   the brief. Measure with `tools/prep_compare.py` on 3 real calls and judge the brief, not only the price.
7. **Prices are from 2026-10-21.** Re-check the pricing page, and note that the table has an announced-rise mechanism only
   for Gemini.
8. **Wrap-up size** rests on 30 grouped ledger runs (Sonnet, Opus, Haiku; plan-equivalent dollars as recorded, call
   lengths unknown) and the follow-up and optional passes are assumed. Telemetry: call minutes next to the tokens in and
   out per wrap-up job (the ledger has the tokens; add `job` totals and minutes to the `call_ended` event).
9. **A Haiku prompt over 100K tokens costs more** (the 5.5 row is for prompts up to 100K); a very long brief plus a long
   transcript in wrap-up could cross it.

## 7. Recommendation: default model per stage

| Stage | Default | Why |
|---|---|---|
| Live classify | Haiku 5.5 | 60 output tokens, thinking off, a yes/no gate; Sonnet would multiply the cost 20x for no visible gain |
| Live call picture | Haiku 5.5 | Largest line of the live hour and uncached; on Sonnet it adds about $2 an hour |
| Live tips | Haiku 5.5, Sonnet offered for "late tips" | $0.05 vs about $1 an hour, and the owner decision of 29.10 already chose Haiku |
| Prep | Sonnet 5.5 | One call, $0.8 to $1.0 measured; the quality gap (Opus found a little more, local model about two thirds) is where the product value is; Haiku is a candidate only after a quality test |
| Wrap-up | Sonnet 5.5 | $0.15 to $0.60; Opus doubles it for a small gain. The Settings code default `analysis = claude-opus-5-5` is Opus (whether the route rewrites it was not traced) |

## 8. Decisions for Bohdan

1. **Live tip model default.** Keep Haiku 5.5 for classify, call picture and tips (about $0.21 an hour). Recommendation:
   keep. Option: Sonnet tip for $1.2 an hour, only as an opt-in "Better tips" mode.
2. **Prep default.** Sonnet 5.5 (about $1 a call). Recommendation: keep Sonnet; run a Haiku prep test (6 above) before
   any change, because the saving is about $0.9 a call but the brief is the product.
3. **After-call default.** Sonnet 5.5 instead of the Settings code default Opus 5.5 (check first which model the app
   really passes on a fresh install). Recommendation: switch the default to Sonnet (saves about $0.30 a call on an API
   key and a larger share of the plan), keep Opus as a choice.
4. **Pricing plan.** Plan on a cost of goods of about **$1.5 a 60-minute call at the recommended mix (typical $1.47,
   high $2.72)** for an API-key user, and about $0.3 if every stage ran on Haiku. Recommendation: price and size plan
   limits on the high case ($2.7 a call hour), not on the typical.
5. **Who pays.** Today only live tips use the API key by default; prep and wrap-up use the Claude account. Recommendation:
   keep that split, and say in pricing which stages are on the user's plan and which on a key.
6. **Measure before pricing publicly.** Approve a small telemetry task (section 6: per-role request, token and cache
   numbers in `call_ended`, no text) and a replay of 3 to 5 real calls on Haiku and Sonnet. Recommendation: do it
   before any public price; it takes the live estimate from an order of magnitude to a measured number.
7. **Re-check the price table.** The table in `cost.py` is dated 2026-10-21. Recommendation: confirm on the Anthropic
   pricing page before quoting any figure from this document.
8. **Economy mode.** It already moves tips to the cheapest model of the chosen way. Recommendation: no change, and show
   the hour estimate from this document next to the toggle once item 6 is done.
