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
| `na` misuse | the model's own "na" (before validation) on a criterion where the key does not allow it, or on a hard flag | 0 |
| Invented quotes | the model's own quotes (before validation) that are not in the transcript, hard flags included | 0 |
| Better phrase usable | of the criteria where a phrase is due (level 0, 1 or not observed), the share both judges call usable; an empty phrase or a malformed judge answer is not usable | at least 70% |
| Failed runs | answers still malformed after the one retry | 0 |
| `thin_evidence` share | observed weight over applicable weight per run, the share of runs the app marks `thin_evidence` (its threshold, now 50%), and the share under 30%, 40%, 50% and 60% | reported, to tune Decision 16 |
| Stability | with `--repeat 2`: the share of criteria whose levels stay within one step between runs | reported |
| Spend | the cost of each analysis run, for the monthly cap of the job | reported |

The bar is met only with 12 calls, 2 per preset, a key marked `approved` by Bohdan, two judges (two different models,
neither the analyzer's model, on any route) and a run that finished. A run with one judge still works for a check, but
it never meets the bar.

## Budget guard

- A dry run is the default: it prints the plan (requests and worst-case cost) and sends nothing.
- `--live` sends. Before the first request, the worst case (each analysis twice, each judge once) is priced. Over
  `--max-usd` (default $3), over `--max-requests` (default 120), or a model with no known price on a paid route: the
  run is refused and nothing is sent.
- During the run, the spend counts what the route reports, and the run stops before a request that would pass the cap.
  The check uses the estimate of the next request, so one request that costs more than its estimate can end the run a
  little over the cap.
- The signed-in accounts (`code`, `codex`) have no spend; only the request cap guards them.
- Each route is pinned to its model, with no automatic switch. A route error (a rejected key, no credit, an outage),
  an answer from another route or, on a paid route, from another model stops the run at once: it is never counted as
  a quality failure.

```
python spikes/m0/bench/call_analysis/run.py                        # dry run
python spikes/m0/bench/call_analysis/run.py --live --max-usd 3     # the replay
python spikes/m0/bench/call_analysis/run.py --live --repeat 2 --max-usd 4   # also measures stability
```

Defaults: the analysis on `api:claude-sonnet-5-5` (the app's model), judges `api:claude-opus-5-5` and
`openai:gpt-6.1-sol` (`--analyzer`, and `--judge` twice to change them: two different models, neither the analyzer's).
The dry run of the 12 calls plans 48 requests with a worst case of $1.71, and $3.42 with `--repeat 2`. The key comes from the environment as for any
run of the core (`CLAUDE_API`, `OPENAI_API_KEY`), never from a file in the repo.

Exit code: 0 for a dry run or a live run that meets the bar, 1 for a live run that does not (stopped, or a check
failed), 2 when the run is refused before any request.

## State (05.12)

- 12 synthetic calls, 2 per preset (Sales with the General and SPICED methods), 7 in English and 5 in Ukrainian,
  strong and weak, with a draft key. One Recruiting call raises the hard flag.
- The key is approved by Bohdan: he reads the calls and the levels and sets `status: approved` in `key.yaml`.
- Proposed next step, the gate of release 1 (a board task under PB-15, not created yet): after the key is approved,
  the agent team runs the live replay with the default caps. It spends on the owner's API keys (worst case $1.71).
  Prompt and wording fixes and the `thin_evidence` threshold follow from its numbers.
- No live replay has run yet, so the prompt, the criteria wording, the 50% `thin_evidence` threshold and the
  monthly cap of the job are unchanged.
