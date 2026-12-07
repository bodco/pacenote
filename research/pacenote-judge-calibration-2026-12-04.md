# CQ6 judge calibration: golden set and judge-vs-human agreement (PB-95)

Status: closed with first numbers (owner decision 07.12, option a). The owner labelled 48 tips of three real calls
plus or minus; 38 of them have a judge score per the key (37 confirmed in the call files), and section 3.2 compares the two. These scores come from the old quick
judge (rubric v1), not from rubric v2: rubric v2 is still not measured against the owner (section 7). Task PB-95,
feature Call quality, depends on CQ3 (PB-92, the selective judge v2). Analysis and tooling only: no product behaviour
changes.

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
| Owner binary labels (plus or minus, late) against a 1 to 5 judge score: loader and metrics | `judge_calibration.binary_items`, `binary_agreement`, CLI `binary` |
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

### 2.2.1 Binary owner labels

The owner's labels of 07.12 are binary: `+` (useful and in place) or `-` (would not help), plus `late` (only too
late). They are kept in two files off the repository (they hold call data): a labels file `{"labels": [{"n", "owner",
"late", "comment"}]}` and a key `[{"n", "day", "src", "kind", "judge": 1-5 or null, "timely"}]`. `binary_items` joins
them by `n` (two tips can share a source time) and skips and counts a mark other than `+` or `-`, a label without a key
row and a key row without a label; a null judge score is kept as not scored. Metrics (`binary_agreement`), each with
its n, over all tips and per call day:

- **+ scored >= threshold**: share of owner `+` tips the judge scores at or above the useful threshold. The threshold
  is the bottom of `calibration.bands.used` (4); `rules/quality.yaml` has no other useful threshold.
- **+ scored >= 3** (secondary): the same with `partly` counted as useful, since a binary `+` may be a lower bar than 4.
- **Score distribution and mean** on owner `+` tips.
- **Timely agrees**: judge `timely` equals "not late" per the owner.
- **- scored < threshold** and **late caught**: how well the judge catches bad and late tips. Without an owner `-` or
  `late` these are `n/a (n=0)` and the report states the limit.

A binary label is not a 1 to 5 score: it never counts toward `min_owner_scores` and never makes a correction offset.

### 2.3 Correction factors and comparability (for CQ5)

- A model gets a correction offset (added to its `useful` before comparing with another model) only from at least
  `calibration.min_owner_scores` (30) owner 1 to 5 scores. G0 team labels never make a factor.
- Below that, the report gives the note "no factor: compare this model's numbers only with themselves".
- Until the offsets exist, the CQ5 page should keep its breakdown by judge provider and model (spec PB-90 section 11
  already asks for it) and not average `useful` across models. The timely share and the PM's own "used" share do not
  depend on the judge model's scale and can be read across models with less risk; the band agreement per model says
  how far.
- Which judge scored the owner-labelled calls: the call files (`judge.summary.json > meta`) record model
  `claude-sonnet-5-5`, `quick: true`, i.e. the old `livetips_m0.judge --quick` prompt (rubric v1, field `score`), not
  `quality_judge` v2. The model is the one requested; the route and the model that actually answered are not recorded.
  The third call (02.12) has no judge files (a glob in this step found none): not judged. So the numbers of section 3.2 say how the v1 quick Sonnet judge
  reads against the owner; they are not rubric v2 numbers, do not sit under the v2 fingerprint and must not be mixed
  with v2 scores on the CQ5 page. For v2 there is still no owner comparison and no correction offset: keep the
  breakdown by judge model and rubric version.

## 3. Results

### 3.1 Agreement table (rubric v2, no run yet)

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

### 3.2 Owner binary labels against the judge (07.12)

The owner labelled the 48 golden tips of three of the owner's own calls (24.11, 25.11 and 02.12; 46 tips and 2 answers): all
48 `+`, no `-`, no `late`, no comments. The 10 tips of 02.12 have no judge score; the other 38 were scored by the v1
quick judge (requested model `claude-sonnet-5-5`, section 2.3). Output of `python -m livetips_m0.judge_calibration
binary --labels <labels> --key <key>` in this step (the two files stay on the owner's drive):

| Set | Judged | Owner + | Owner - | Owner late | + scored >= 4 | + scored >= 3 | Mean on + | Scores 1/2/3/4/5 on + | Timely agrees | - scored < 4 |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 38 | 38 | 0 | 0 | 5.3% (n=38) | 28.9% (n=38) | 2.16 | 7/20/9/2/0 | 42.1% (n=38) | n/a (n=0) |
| call 1 (24.11) | 13 | 13 | 0 | 0 | 15.4% (n=13) | 53.8% (n=13) | 2.69 | 0/6/5/2/0 | 84.6% (n=13) | n/a (n=0) |
| call 2 (25.11) | 25 | 25 | 0 | 0 | 0.0% (n=25) | 16.0% (n=25) | 1.88 | 7/14/4/0/0 | 20.0% (n=25) | n/a (n=0) |

Skipped: 0 marks other than `+` or `-`, 0 labels without a key row, 0 key rows without a label.

Limits, stated by the tool: there is no owner `-`, so how well the judge catches bad tips is not measured; there is no
owner `late`, so timely agreement only shows how often the judge says "on time" on tips the owner found in place.

One key row does not check out. All 13 key rows of 24.11 match the call's judge file by source time, score and
timely. On 25.11 the judge file has 25 rows: 24 match key rows, the 25th has no score and sits at a source time no key
row has; key row 31 repeats the source time of row 30 and its score (2, not timely) has no counterpart in the file. So
38 judged tips is what the key says and 37 are confirmed; how the key builder produced row 31 needs a look. A
run without it (`--exclude 31`) gives 37 judged, 5.4% (n=37) at >= 4, 29.7% (n=37) at >= 3, mean 2.16, scores
7/19/9/2/0, timely agrees 43.2% (n=37). The conclusion does not change.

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

Binary labels (`+`/`-`, `late`) with a key of judge scores, as the owner gave on 07.12:

```
python -m livetips_m0.judge_calibration binary --labels <labels.json> --key <key.json> [--exclude N ...] --out /tmp/pb95-binary.md
```

Suggested labelling: about 40 tips from 4 to 6 prepared calls, a mix of rated and unrated, each given a 1 to 5 score
and timely in the labels file. That passes `min_owner_scores` (30) after errors.

## 6. Not done, open

- Rubric v2 agreement numbers: no v2 model run (section 3.1). The owner comparison of section 3.2 is the v1 quick
  judge only.
- The `tip_rating` key match (section 2.1) is tested on fixture rows only; it has not met a real `edits.jsonl`.
- Owner labels: none in the repository by design; the binary labels of 07.12 stay on the owner's drive.
- Follow-up: a bridge from the binary labels (by `n`) to golden items `run` accepts (call file and tip uid), and from
  a `run` result back to a key for `binary`, so rubric v2 can be compared with the same owner labels.
- Key row 31 (section 3.2): its score is not in the call's judge file; check the key builder.
- The replay of spec 4.5 (v1 against v2 on 5 recorded calls) and `judge.send_scores` stay with the CQ3 replay
  task; this tool can serve it (one run per rubric version on the same golden set).
- The CQ5 page (server repository) is not changed here; it reads the offsets or the note from this report once the
  runs exist.

## 7. Recommendation

**Verdict: the judge is not calibrated against the owner, and the evidence points to it being too harsh, but this set
cannot prove it.** On 38 tips the owner found useful and in place (per the key; 37 confirmed, same picture), the v1 quick judge scored 2 at the useful threshold
(5.3%, n=38), 11 at 3 or more (28.9%), with a mean of 2.16, and called 22 of them late (timely agrees 42.1%). Those are
large gaps. But a set where every label is `+` has no spread: it cannot tell "the judge is too harsh" apart from "a
binary `+` is a lower bar than a 4", and it says nothing about how well the judge catches bad or late tips. It is also
two calls only, and they differ a lot (call 1: 15.4% at >= 4, timely 84.6%; call 2: 0.0% at >= 4, timely 20.0%, 25
judged, the quick judge's cap), so one call drives most of the harshness. The v2 `useful` scale is worded almost as
v1's, so the same gap is plausible on v2, but it is not measured.

What follows from it:

1. **No correction offset and no rubric change yet.** An offset needs 1 to 5 owner scores (`min_owner_scores` 30);
   binary labels never make one. A rubric edit now would be tuned on the old v1 prompt that the app no longer runs.
2. **The timely gap is the first thing to look at.** The judge marked 58% of the owner's in-place tips late, almost
   all on call 2. If a v2 run shows the same, the rubric's timely rule (v2: "shown before the PM needed it (before the
   PM answered, before the topic moved on)") is the candidate for a change, with a version bump and a rerun of the golden set (section 4, the rule stays).
3. **Next step, on the owner's word (it spends an AI route):** run rubric v2 (`quality_judge`) on the same 48 tips
   with each judge model, then repeat the `binary` comparison. That is the first owner comparison of the judge the app
   actually runs. It needs a small follow-up first: `run` takes golden items with a call file and a tip uid, the
   binary labels have only `n`, and nothing yet turns a `run` result into a key for `binary` (section 6).
4. **Next golden set: balanced.** About 40 to 60 tips from 4 to 6 calls of different types, picked so that roughly
   half would get `-` or `late`: tips the owner ignored, rated "not useful" or "too late" in the app, plus the ones
   used. Give each a 1 to 5 score as well as `+`/`-` and `late` (section 5), so that at least 30 scores clear
   `min_owner_scores` after errors. Only such a set measures whether the judge catches bad tips and gives a
   correction offset per model.
