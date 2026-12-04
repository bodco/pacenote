# CQ6 judge calibration: golden set and judge-vs-human agreement (PB-95)

Status: tooling and report format done; agreement numbers not measured yet (no judge model was run in this step, and
the repository holds no owner labels). Task PB-95, feature Call quality, depends on CQ3 (PB-92, the selective judge v2).
Analysis and tooling only: no product behaviour changes.

## 1. Question

How far can the judge's scores be trusted, and can scores from different judge models (the user's own "After the
call" route: Haiku, Sonnet, OpenAI, Codex) be compared on the CQ5 console page?

## 2. What was built

| Piece | Where |
|---|---|
| Golden set, G0 part: 17 invented hints on the three G0 target calls, each with the score rubric v2 should give | `spikes/m0/bench/g0/judge_golden.yaml` |
| Golden set, owner part: loader for the app's `edits.jsonl` `tip_rating` rows and a manual labels file | `livetips_m0/judge_calibration.py > owner_items` |
| Judge run per model: the product judge itself (`quality_judge.SYSTEM_V2`, `system_v2`, `tip_user`, `parse_v2`, one request per hint), so calibration measures the prompt users run, not a copy | `judge_calibration.run` |
| Agreement report per judge model and rubric version | `judge_calibration.report`, `markdown` |
| Correction offsets or a comparability note per model | `judge_calibration.correction` |
| Recalibration rule, enforced by a test | `rules/quality.yaml > calibration`, `judge_calibration.check`, `tests/test_judge_calibration_pb95.py` |

### 2.1 Golden set

Two sources, never mixed in one number:

- **g0** (labeller `team`). The G0 benchmark has transcripts and gold answers (`bench/g0/gold.yaml > live`) but no
  tips, so the team wrote hints for its three target calls (Acme weekly status, Globex weekly, Acme technical sync)
  and labelled each with the rubric v2 score it should get. The set spreads the scale on purpose: correct early
  answers (5), a ready sentence (4), the right fact shown after the PM already answered (3, timely false), generic and
  redundant hints (2), a wrong fact and the other client's fact for the same "item 13" (1). These are the team's
  expectations, not the owner's: they check that a judge model reads the rubric the way it was written. The owner
  can confirm a row by setting `labeller: owner` on it; a changed label is a new golden version.
- **owner** (labeller `owner`). Built on the owner's Mac at run time, never committed (it holds call text):
  - `tip_rating` rows of the app's `edits.jsonl` (Application Support): the last row per call and tip key wins, as
    in the engine. The key (`tips.js cardKey`: card id, time, the first 60 characters of the gist) is matched to the
    call's `<stem>.tips.jsonl` by the gist, the time breaks a tie. The `late` reason sets timely false; `used` alone
    says nothing about timing.
  - A manual labels file, one JSON object per line: `{"md": "<call>.md", "uid": "<tip uid>", "useful": 1-5,
    "timely": true|false}` (optional `me_label`, `call_type`). This is the only source of exact 1 to 5 owner scores.
  - A rating or label whose call or tip is not found is skipped and counted (`owner_missing`).

What the repository holds today (commands run in this step):

```
$ python -m livetips_m0.judge_calibration golden --out /tmp/pb95-golden.jsonl
{"hints": 17, "owner_missing": 0, "by_source": {"g0": 17, "owner": 0}}
```

No `*.tips.jsonl`, `*.quality.json` or `tip_rating` row exists in `Fixtures/` or `spikes/m0/bench/` (glob and grep
in this step returned 0 files). **There are no owner labels in the repository.** The owner part has to be built on
the owner's Mac (section 5).

### 2.2 Metrics

Per judge model, rubric version and source, each with its n:

- **Exact**: judge `useful` equals the label (1 to 5 labels only: manual owner scores, G0).
- **Within 1**: `|judge - label| <= 1`.
- **Band**: `tip_rated` is three-level, so a 1 to 5 score is compared as a band (`rules/quality.yaml >
  calibration.bands`: 4 and 5 used, 3 partly, 1 and 2 not_useful). This is the only agreement a plain rating gives;
  it is reported apart from exact.
- **Timely**: judge `timely` equals the label (G0, a manual label, or the `late` rating reason).
- **Bias**: mean of judge minus label over 1 to 5 labels (positive: the judge is more generous).
- **Errors**: answers that failed `parse_v2` or the route; not counted in any share.

### 2.3 Correction factors and comparability (for CQ5)

- A model gets a correction offset (added to its `useful` before comparing with another model) only from at least
  `calibration.min_owner_scores` (30) owner 1 to 5 scores. G0 team labels never make a factor.
- Below that, the report gives the note "no factor: compare this model's numbers only with themselves".
- Until the offsets exist, the CQ5 page should keep its breakdown by judge provider and model (spec PB-90 section 11
  already asks for it) and not average `useful` across models. The timely share and the PM's own "used" share do not
  depend on the judge model's scale and can be read across models with less risk; the band agreement per model says
  how far.

## 3. Results

The report as the tool prints it today (`python -m livetips_m0.judge_calibration report --golden
/tmp/pb95-golden.jsonl`, no runs):

Rubric v2 (fingerprint 836e92dfeec0f5ea).

| Source | Hints | With a 1 to 5 score | With a rating | With timely (true) |
|---|---|---|---|---|
| g0 | 17 | 17 | 17 | 17 (14) |

| Judge model | Source | Scored | Exact | Within 1 | Band | Timely | Bias | Correction |
|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | all | not run | | | | | | not calibrated: do not compare with other models |
| claude-sonnet-5-5 | all | not run | | | | | | not calibrated: do not compare with other models |
| gpt-6.1-sol | all | not run | | | | | | not calibrated: do not compare with other models |
| codex/default | all | not run | | | | | | not calibrated: do not compare with other models |

No judge model was run in this step: a run spends the owner's AI routes (API credit or plan limits), which the team
does not do without the owner. The table rows fill in with the commands of section 5. A row of a run made with
another rubric fingerprint is marked `(stale)`.

Read the G0 timely agreement against its split: 14 of the 17 G0 labels are timely true, so a judge that always answers
true would agree on 82% (14 of 17). Only the share above that says the judge sees lateness.

## 4. The recalibration rule

Recorded in `rules/quality.yaml > calibration` and enforced by `tests/test_judge_calibration_pb95.py`:

1. Everything that decides a score has one fingerprint (`rubric_fingerprint`): `quality_judge.SYSTEM_V2`, the
   presentation and interview parts, the `rubric` block (without its version), the source of the code that builds
   the request and reads the answer (`judge.window`, which cuts the transcript with its own 90 s and 20 s,
   `quality_judge.tip_user`, `system_v2`, `parse_v2`), and `judge.window_before_s`, `window_after_s` and
   `max_output_tokens`. A pure refactor of that code also changes it; then the version is bumped all the same (the
   golden rerun shows whether the numbers moved).
2. `calibration.fingerprints` maps each rubric version to its fingerprint. The test fails when the current
   fingerprint is not the one recorded for the current version, and when a version is bumped while the fingerprint
   still belongs to the old version.
3. So any rubric change bumps `rubric.version` and adds a row (old rows stay). Then the golden set is run again on
   every judge model in `calibration.models` before the console compares numbers of the new version; scores of two
   rubric versions are never averaged together.
4. A run file carries the version and fingerprint it was made with; the report marks other fingerprints stale.

## 5. How the owner adds labels and fills the table

On the owner's Mac, from `spikes/m0` (the files under `/tmp` stay off the repository):

```
python -m livetips_m0.judge_calibration golden \
  --edits "$HOME/Library/Application Support/<app folder>/edits.jsonl" --me-label "<your transcript label>" \
  --labels /tmp/pb95-labels.jsonl --out /tmp/pb95-golden.jsonl
LT_AI_ROUTE=api python -m livetips_m0.judge_calibration run --golden /tmp/pb95-golden.jsonl \
  --model claude-haiku-5-5 --out /tmp/pb95-runs/haiku.json
LT_AI_ROUTE=api python -m livetips_m0.judge_calibration run --golden /tmp/pb95-golden.jsonl \
  --model claude-sonnet-5-5 --out /tmp/pb95-runs/sonnet.json
LT_AI_ROUTE=openai LT_OPENAI_MODEL=gpt-6.1-sol python -m livetips_m0.judge_calibration run --golden /tmp/pb95-golden.jsonl \
  --model gpt-6.1-sol --out /tmp/pb95-runs/openai.json
LT_AI_ROUTE=codex python -m livetips_m0.judge_calibration run --golden /tmp/pb95-golden.jsonl \
  --model codex/default --out /tmp/pb95-runs/codex.json
python -m livetips_m0.judge_calibration report --golden /tmp/pb95-golden.jsonl --runs /tmp/pb95-runs/*.json \
  --out /tmp/pb95-report.md
```

`run` pins one route as the app pins the judge (`LT_AI_AUTO=0`, `LT_AI_CHAIN` set to that route, no local or Gemini
fallback), refuses to start without `LT_AI_ROUTE` or on `local`, and turns an answer from another route into an error
row. Keys are read from the environment by their variable names: `CLAUDE_API` for `api`, `OPENAI_API_KEY` for
`openai` (the model comes from `LT_OPENAI_MODEL`, not from `--model`); `code` and `codex` use the CLIs as in the app.
What each route would run, checked without a request (`RoutedProvider.describe`): `api` sends the `--model` id
as given, `code` maps `claude-haiku-5-5` to `haiku`, `codex` always runs `codex/default`. `--source g0` limits a run to the invented calls (nothing of the owner's calls leaves the Mac).
Cost: 17 G0 hints are 17 short requests per model, each answer capped at 300 tokens (`judge.max_output_tokens`).

Suggested labelling: about 40 tips from 4 to 6 prepared calls, a mix of rated and unrated, each given a 1 to 5 score
and timely in the labels file. That passes `min_owner_scores` (30) after errors.

## 6. Not done, open

- Agreement numbers: no model run (section 3). The first next step is a G0-only run per model (`--source g0`), then
  the owner part.
- The `tip_rating` key match (section 2.1) is tested on fixture rows only; it has not met a real `edits.jsonl`.
- Owner labels: none in the repository; the owner part is empty until built on the owner's Mac.
- The replay of spec 4.5 (v1 against v2 on 5 recorded calls) and `judge.send_scores` stay with the CQ3 replay
  task; this tool can serve it (one run per rubric version on the same golden set).
- The CQ5 page (server repository) is not changed here; it reads the offsets or the note from this report once the
  runs exist.
