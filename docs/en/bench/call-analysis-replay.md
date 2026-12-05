# Call analysis: quality replay

PB-15 A10 (spec `docs/specs/PB-15-call-analysis-presets.md`, section 9). Release 1 of call analysis ships only when
this replay meets its bar. Ukrainian version: [docs/uk/bench/call-analysis-replay.md](../../uk/bench/call-analysis-replay.md).

## What it does

The bench in `spikes/m0/bench/call_analysis/` analyzes synthetic calls with the app's own prompt and the app's own
answer validation, then checks each run against a human-written key and by two judges.

- The prompt is the one the app sends: `livetips_m0.call_analysis.prompt` is byte for byte `CallAnalysisJob.prompt`
  (table `Fixtures/call_analysis_prompt_cases.json`, checked by pytest and by CoreChecks `callAnalysisPromptPB15`).
- Calls are read only from `calls/` next to the bench, each marked synthetic in `key.yaml`. There is no option to read
  another file. Never put a recorded call of a real person there.
- The results (`results/replay-<date>.json`) hold ids, levels, codes, numbers and model names only: no line of a call,
  no explanation, quote or suggested phrase.

## Metrics and the bar

| Metric | How it is counted | Bar |
|---|---|---|
| Agreement | validated level within one step of the key's level, over every scored criterion; "not_observed" counts as 0, "na" agrees only with "na", a failed run disagrees on every criterion | at least 80% |
| `na` misuse | the model's own "na" (before validation) on a criterion where the key does not allow it | 0 |
| Invented quotes | the model's own quotes (before validation) that are not in the transcript | 0 |
| Better phrase usable | of the criteria where a phrase is due (level 0, 1 or not observed), the share both judges call usable; an empty phrase or a malformed judge answer is not usable | at least 70% |
| Failed runs | answers still malformed after the one retry | 0 |
| `thin_evidence` share | observed weight over applicable weight per run, the share under 50%, and the same at 30%, 40% and 60% | reported, to tune Decision 16 |
| Stability | with `--repeat 2`: the share of criteria whose levels stay within one step between runs | reported |
| Spend | the cost of each analysis run, for the monthly cap of the job | reported |

The bar is met only with 12 calls, 2 per preset, a key marked `approved` by Bohdan, and a run that finished.

## Budget guard

- A dry run is the default: it prints the plan (requests and worst-case cost) and sends nothing.
- `--live` sends. Before the first request, the worst case (each analysis twice, each judge once) is priced. Over
  `--max-usd` (default $3), over `--max-requests` (default 120), or a model with no known price on a paid route: the
  run is refused and nothing is sent.
- During the run, the spend counts what the route reports, and the run stops before a request that would pass the cap.
- The signed-in accounts (`code`, `codex`) have no spend; only the request cap guards them.
- Each route is pinned to its model, with no automatic switch. A route error (a rejected key, no credit, an outage),
  an answer from another route or, on a paid route, from another model stops the run at once: it is never counted as
  a quality failure.

```
python spikes/m0/bench/call_analysis/run.py                        # dry run
python spikes/m0/bench/call_analysis/run.py --live --max-usd 3     # the replay
python spikes/m0/bench/call_analysis/run.py --live --repeat 2      # also measures stability
```

Defaults: the analysis on `api:claude-sonnet-5-5` (the app's model), judges `api:claude-opus-5-5` and
`openai:gpt-6.1-sol` (`--analyzer`, `--judge` twice to change them). The key comes from the environment as for any
run of the core (`CLAUDE_API`, `OPENAI_API_KEY`), never from a file in the repo.

## State (05.12)

- Two synthetic calls: Regular (English) and Support (Ukrainian), with a draft key. The bar needs 10 more calls (2
  per preset) and Bohdan's review of the key.
- No live replay has run yet, so the prompt, the criteria wording, the 50% `thin_evidence` threshold and the
  monthly cap of the job are unchanged.
