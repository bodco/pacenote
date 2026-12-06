# PB-15: Call analysis against a standard, with team-type presets (B17, D49)

Status: **approved 04.12**. Bohdan's decisions of 04.12 are in section 12 and every part of the spec follows them;
the build is split into tasks in section 13. This document is the spec only: no product code, rules file or i18n
keys are part of it. Nothing here runs today. Earlier fix round: a revocation contract (6.5), the project's AI
permission before route choice (5.4), separate `na` and `not_observed` in the score (4.1), and a defined source for
the call's team (7.4). Decision 1 (b) changed the privacy model: an organization may opt in to sending evidence
text for the lead (6.1); scores only stays the default once the lead view is on.

Read for this note: `app/Sources/LiveTipsCore/SalesScore.swift` (PB-113 scorecard), `CallSyncCore.swift` and
`LiveTips/CallSyncService.swift` (the sales part of the sync), `TeamCalls.swift` and `LiveTips/TeamTab.swift` (the
lead's view), `PacenoteServer.swift` (`visibleTo`), `Entitlements.swift` (`org_policy` module, analytics policy),
`AIRouteAdapter.swift` and `QualityJudge.swift` (jobs that run on the user's own AI), `rules/sales.yaml`,
`docs/en/live-tips.md` (sections on Sales scoring, Team tab, Who sees a call, Who viewed my calls, Setting up an
organization, Console tab), `docs/en/roadmap.md` line 37, `docs/specs/PB-90-cq1-call-quality.md` for the spec style.
Fix round 1 also read `Projects.swift` (`apiAllowed`), `LiveTips/AIRoute.swift` (`canRun`), `/v1/me` per
organization in `PacenoteServer.swift` (`leadsTeams`, `visibleTo`), `TeamCalls.people` (`team_ids`) and the part loop
of `CallSyncService.swift` (around line 577).

## 1. Problem

A PM or team lead has no way to see whether a call went well against a standard for their kind of work. Pacenote
scores one thing today: a Sales call against its qualification method (PB-113), 0/1/2 per criterion, from what the
live tracker already found. Everything else (a stand-up, a support call, a recruiting interview, a customer
success check-in) gets notes, decisions and tasks but no judgement, and even the Sales score has no explanation of
why, no better phrase to say, and no view for a team beyond "plan vs fact by rep".

The acceptance lines of this task:

1. Six team-type presets: Regular, Sales, Project and Product, Customer success / Account management, Recruiting,
   Support. Chosen by a team lead, admin, owner or C-level in Settings > Team and in the console.
2. After a call: an overall score and every criterion separately, each with an explanation, evidence (a timestamped
   quote) and a better alternative phrase.
3. Re-analyse a call with another preset.
4. The person sees their own analysis; the lead sees the team's according to the organization's policy.
5. Runs on the user's own AI route. ~~Transcript text never goes to the server.~~ **Amended 04.12 (Decision 1):**
   the transcript never goes to the server. By default only scores and criterion levels reach it; an organization
   may choose to also send the analysis's explanations, quotes (at most 20 words each) and better phrases for the
   lead's view, with the consent steps of 6.1. Nothing else from the call's text is ever sent by this feature.
6. EN and UK, docs.

This changes one principle of 0.8.7 ("never score people"), for call analysis only (section 8).

## 2. Current state in the code

| Area | What exists | Where |
|---|---|---|
| Sales scorecard | Criteria of the chosen method scored 0 not covered, 1 partly, 2 covered, with a quote of at most 20 words and a time. Plan vs fact share, next step state, deal risks, "for the next call". Computed on every read from `<stem>.sales.json`, no model call. | `SalesScore.swift`, `rules/sales.yaml`, mirrored in `spikes/m0/livetips_m0/sales.py`, table `Fixtures/sales_score_cases.json` |
| Sales criteria as data | Methods, criteria with `name`, `explain`, `ask` in EN and UK. New method = data, no code. | `rules/sales.yaml` |
| Sync of the score | `SalesScore.teamBody` goes as the `sales` part of the call sync: scores, quotes of at most 20 words, times, plan vs fact, risk kinds; never names, never "what is known". A server without the part answers 404 or 405 and the part is skipped. **The `quote` field puts transcript text on the server today** (section 6.4). | `CallSyncCore.salesBody`, `SalesScore.teamBody`, `CallSyncService` |
| How a part leaves the server | Parts are sent only when their hash changed (`CallSync.changed`). `salesBody` returns nil for a private call, so the part is just not sent and **a copy already on the server stays**. Decisions, tasks and risks are the exception: they are sent also when the PM removed them all (`st.hashes[...] != nil`), so the server copy follows. | `CallSyncService.swift` around lines 556 to 580 |
| Project's AI permission | `Project.apiAllowed`: "may this project's call text go to the model API? Off = local layer only". Today such a project's live call does not start the tips sidecar, and the tip judge skips its calls entirely ("their calls only get the skip, no keys"); no job yet picks a local route for it. | `Projects.swift:27`, `CallEngine.swift` (`p.apiAllowed`, `aiOff`) |
| Local route | The route is called `local` (models from Ollama on this Mac); whether a job may use it is `AIChain.allowed("local", job:)`, and `AIRouteAdapter.job` sets `runsLocally` from it. | `AIChain.swift:35`, `AIRouteAdapter.swift:21` |
| Lead view | Team tab (team lead; C-level on Enterprise): list of colleagues' calls, read-only call page, Overview by person and week, **Sales calls: plan vs fact by rep**. Private calls show person, date, length only. "Who viewed my calls" logs openings, the overview (once a day) and searches. | `TeamTab.swift`, `TeamCalls.swift`, docs 14.1z-series |
| Visibility | `visibleTo` of a call: `team_lead` and/or `c_level`. A lead sees notes, decisions, tasks, Meeting Sheet; never the transcript, audio or tips. | `PacenoteServer.swift` |
| Roles | owner, admin, C-level, team lead, member. Console tab for the first four. Wizard step 5 sets organization policy (private calls, sharing sheets with managers). | docs "Setting up an organization", "Console tab" |
| Org policy pattern | Server-side modules and policies (`org_policy`: off, basic, full; analytics policy `on` or `member_choice`) read through entitlements; a policy of the organization wins over the plan. | `Entitlements.swift` |
| Own-AI jobs | A job runs on the route the user chose in Settings > AI, with automatic switching only in the order the user set; the judge of tip quality sends transcript text only to the After the call AI, with budget guards and a monthly cap. | `AIRouteAdapter.swift`, `AIChain.swift`, `QualityJudge.swift`, `quality.yaml` |
| Team types | None. No "preset", no "team type" in code, rules or i18n. A team has a name and a lead only. Settings has no Team page: organization settings live in Settings > Account and the console. | grep, 2026-12-03 |
| Team membership on the Mac | `/v1/me` per organization gives `leads_teams` (teams I lead) and `visible_to`, **not the teams I am a member of**. `team_ids` per person come only from `GET /v1/team/people`, which the app loads in the Team tab (team lead, C-level), not for a member. A local project has no team. | `PacenoteServer.swift` (Org), `TeamCalls.peoplePath`, `TeamTab.loadPeople` |
| Roadmap | One line: "Call analysis against a standard. Presets by team type ... a score after the call and an overview for team leads." | `docs/en/roadmap.md:37` |

What this means for the design: the scorecard pattern, the "criteria as data" pattern, the own-AI job pattern, the
sync-a-part pattern and the lead's Team tab all exist. The new pieces are the preset data, the AI analysis that
fills a scorecard for any preset, the evidence-checking step, the policy for who sees what with a removal contract,
and a team-type setting that the server resolves for the person. Sales keeps its live-tracker score as is (section
5.3), with its quotes removed from the server copy (section 6.4).

## 3. Design in short

1. **Presets are data**: `rules/call-analysis.yaml`, six presets, each a list of criteria with a name, what good
   looks like (the standard), what counts as evidence, a weight and whether it may be "not applicable". EN and UK in
   the file, like `rules/sales.yaml`.
2. **One analysis per call and preset**, run on the user's own After the call AI after the call (or on demand),
   only on routes the call's project allows (5.4). The input is the transcript of that call and the preset; the
   output is validated JSON: per criterion a level, an explanation, evidence (quote and time) and a better phrase.
   The app computes the score.
3. **Evidence is checked on the Mac.** A quote that is not found in the transcript is dropped, and a criterion
   without found evidence cannot score above `not_observed`. The time comes from the transcript line, not from the
   model.
4. **Results live next to the call** as `<stem>.analysis.json` (one file, up to 5 runs, latest first). Re-analysis
   adds a run; it never overwrites an older one silently.
5. **Sync to the server is a separate part** (`analysis`), governed by the organization's lead-view policy with
   three levels: `off` (the default for every organization until an owner, admin or C-level turns it on), `scores`
   (keys, numbers, times and codes only; the level chosen by default when the view is turned on) and `evidence`
   (also explanations, quotes and better phrases, an explicit opt-in with consent, 6.1). The transcript never goes
   to the server, and the PB-113 `sales` part loses its quotes at every level (6.4). Notes, decisions, tasks and the
   Meeting Sheet sync as today. Turning the policy off or down, making a call private and deleting all remove the
   server copy by a defined contract (6.5).
6. **The person sees their own analysis first**, on the call page, always in full. The lead sees the team's
   scores (and, at `evidence`, the evidence text) through the Team tab when the organization allows it, including a
   per-person average of scored calls (Decision 5); the person sees what their lead can see (section 7).

## 4. Presets

### 4.1 Scale and overall score

Per criterion, one of five levels. Two of them are not numbers, and they are kept apart on purpose:

| Level | Meaning | In the score |
|---|---|---|
| `2` met, `1` partly, `0` not met | judged, with evidence (section 5.1) | points = level x weight; weight in the denominator |
| `na` | the criterion did not apply to this call. Allowed only for a criterion marked `na_allowed: true` in the preset, with its condition stated (for example "Objections answered" when the client raised none). An `na` on any other criterion becomes `not_observed` with the code `na_not_allowed`. | out of the denominator |
| `not_observed` | it applied, but nothing in the call shows it (no quote, or the quote was not found: code `no_evidence`) | 0 points; the weight **stays** in the denominator |

This is the same 0/1/2 scale as PB-113 so a Sales call reads the same everywhere. Weights are 1, 2 or 3 in the
preset file, so a preset says what matters most. With:

- applicable weight A = sum of the weights of the criteria that are not `na`;
- observed weight O = sum of the weights of the criteria at 0, 1 or 2;
- points P = sum of level x weight over the criteria at 0, 1 or 2;

the run's state and score are computed by the app, never read from the model:

| State | When | Score |
|---|---|---|
| `too_short` | under 3 minutes, or under 10 lines of the person's own speech | none ("Too little to judge") |
| `no_applicable` | A = 0 (every criterion `na`) | none; never a division by zero |
| `thin_evidence` | O is under 50% of A (most of what applied left no trace) | none ("Too little evidence to judge"); the criteria are still shown |
| `scored` | otherwise | round(100 x P / (2 x A)), a whole percent |

Worked examples on the Regular preset (weights 2, 1, 2, 3, 3, 1, 2, so A is at most 14), computed with a short
script in this step:

1. Goal 2, Agenda `na`, Everyone heard 1, Decisions 2, Tasks 0, Open questions `na`, Recap `not_observed`:
   A = 12, O = 10 (83%), P = 12, score 12 / 24 = **50%**.
2. Decisions 2, the other six `not_observed` (one confirmed criterion only): A = 14, O = 3 (21%), so
   **`thin_evidence`, no score**. Had `not_observed` been dropped from the denominator like `na`, this call would
   have scored 100%; that is the hole this table closes.
3. Every criterion `na`: **`no_applicable`, no score**.
4. All seven observed: Goal 2, Agenda 1, Everyone heard 2, Decisions 2, Tasks 2, Open questions 1, Recap 2:
   A = 14, O = 14, P = 26, score 26 / 28 = **93%**.

The 50% threshold is a first cut, tuned by the quality replay (section 9), as decided (Decision 16 (a)).

Whose performance: the analysis is of the person who recorded the call (the "me" speaker), against the standard. The
other side's words are evidence, never judged.

### 4.2 The six presets (first cut of the criteria, final wording in the rules file after Bohdan's OK)

| Preset | For | Criteria (weight) |
|---|---|---|
| **Regular** | Any call, the default | Clear goal at the start (2); Agenda or structure kept (1, may be N/A for a short 1:1); Everyone heard, no long monologues (2); Decisions stated out loud (3); Tasks with an owner and a date (3); Open questions parked, not dropped (1, may be N/A when none were open); Closing recap and next step (2) |
| **Sales** | Selling calls | The method's own criteria (BANT, SPICED, MEDDPICC and so on, from `rules/sales.yaml`) (3 each); Pain and value in the client's words (3); Objections answered (3, may be N/A when the client raised none); Talk share and listening (2); Next step with a date and an owner (3) |
| **Project and Product** | Stand-ups, planning, demos, stakeholder syncs | Status against plan stated (2); Blockers named with an owner (3, may be N/A when none were raised); Scope or priority decisions explicit (3); Risks and dependencies surfaced (2); Estimates or dates committed and challenged (2, may be N/A); Stakeholder questions answered (2, may be N/A when none were asked); Next step and owner (3) |
| **Customer success / Account management** | Check-ins, QBRs, renewals | Customer's goals restated (3); Value delivered shown with evidence (3); Health signals asked about (usage, people, budget) (2); Risks and complaints acknowledged (3, may be N/A when none were raised); Expansion or renewal opened (2, may be N/A outside a renewal window); Commitments to the customer written down (3); Next touchpoint dated (2) |
| **Recruiting** | Screens and interviews, from the interviewer's side | Role and process explained (1); Questions tied to the role's requirements (3); Follow-ups on thin answers (3); Candidate talks most of the call (2); Evidence for each requirement captured (3); Candidate's questions answered honestly (2, may be N/A when none were asked); Next step and timeline given (2); No questions that are unlawful or off-topic (a hard flag, not scored, section 8) |
| **Support** | Customer problem calls | Problem restated and confirmed (3); Right clarifying questions (2); Empathy and tone (2); Cause or workaround given clearly (3); Customer confirmed it works or the next step (3); Expectations on time set (2); Escalation or follow-up recorded (2, may be N/A when solved on the call) |

Tone and empathy criteria are the most subjective ones: each has a stated test in the file ("the person
acknowledged the problem in their own words before explaining") so the model checks a behavior, not a feeling.

### 4.3 Per criterion output

```
criterion:   key of the preset's criterion
level:       0 | 1 | 2 | "na" | "not_observed"        (never null; section 4.1)
code:        "" | "no_evidence" | "na_not_allowed"     (set by the app, not the model)
explanation: 1 to 3 sentences and at most 400 characters, why this level (in the call's language)
evidence:    [{ quote, t }]  at most 2; quote at most 20 words, t = HH:MM:SS from the transcript
better:      one phrase the person could say instead, in the call's language; empty at level 2 and at "na"
```

The run block: preset key, `preset_source` (7.4), route and model, state (4.1), score when `scored`, a one-line
summary, the top 2 things that went well, the top 2 things to say differently next time (taken from the criteria,
not new claims). The summary and the went well / next time lines always stay on the Mac. Explanation, evidence
quotes and better phrase stay on the Mac too, unless the organization's policy is `evidence` and the call
qualifies for it (6.1).

## 5. How the analysis runs

### 5.1 Pipeline

1. After the call notes are written, if the call is not `too_short`, the app queues one analysis job with the
   call's resolved preset (7.4). Trigger is the same moment as after-call notes; it never blocks them.
2. The job picks a route by the rules of 5.4 (the project's AI permission first). No allowed route: the run ends in
   its explicit state with no request.
3. The job reads the transcript and the preset, builds one prompt (preset criteria with their tests and `na`
   conditions, the transcript with line times, the language of the call), and sends it to the chosen route.
4. The answer must be JSON that matches the schema. A malformed answer is retried once, then the run is `failed`
   with a code; nothing partial is shown.
5. **Validation on the Mac** (pure logic, in `LiveTipsCore`, mirrored in Python like the Sales rule):
   - every quote is searched in the transcript after normalizing case, spaces and punctuation; a match anchors the
     time to that line; no match drops the quote;
   - a criterion scored 1 or 2 with no found quote is lowered to `not_observed` with the code `no_evidence`; a
     level 0 may stand without a quote (absence is the evidence) but says so;
   - `na` stands only on a criterion with `na_allowed: true`; elsewhere it becomes `not_observed` with the code
     `na_not_allowed`;
   - `explanation` is cut to 3 sentences and 400 characters; `better` is cut to 25 words and removed at level 2
     and at `na`; names of people in `better` are replaced by
     roles unless they already occur in the transcript;
   - unknown criterion keys and extra fields are dropped; missing criteria become `not_observed`;
   - the run's state and overall score are computed by the app from the levels and weights (4.1), never read from
     the model.
6. The result is written to `<stem>.analysis.json` and the call page shows it.

### 5.2 Re-analyse

On the call page, **Analyse again with...** opens the six presets (the call's current one marked, with its source).
Choosing one adds a run (preset, `preset_source` = `person_choice` or the team source, time, AI route and model,
results). The page shows the latest run, with a small switcher for the earlier ones (up to 5 kept, oldest dropped).
The run that can be shared with the lead is the latest one whose preset is a team preset of this call (7.4). A
re-analysis with any other preset is "For me only" by rule (Decision 2 (b), 7.3): it is labelled so and never
shared, and there is no switch to hide a team-preset run. Re-analysis costs one more AI call, is counted against the budget (5.4) and obeys
the same route rules, including the project's AI permission.

### 5.3 Sales keeps its live score

The Sales preset does not replace PB-113. During a Sales call the live tracker still fills `<stem>.sales.json`, and
the scorecard on the call page stays as it is. The Sales preset adds, on top of it, the analysis block: explanation,
evidence and better phrase per criterion, using the same method criteria from `rules/sales.yaml`. If both exist,
the level shown is the analysis's, and the PB-113 level is kept as "tracker said" in the detail (so a person can see
a disagreement). This avoids two competing scores for one call (Decision 4 (a)). The quotes of the `sales` part
leave the server copy (6.4).

### 5.4 Own AI route, the project's AI permission and cost

The job is named `call_analysis` in `AIRouteAdapter.job`, so it follows the user's After the call AI and the order
of automatic switching they set; no other AI is used and Pacenote's server is never a model route.

Route selection, in this order, for the automatic run after a call **and** for every re-analysis:

1. **The project's AI permission first.** Before any route is chosen, the job reads `apiAllowed` of the call's
   project (`Projects.swift:27`). When it is false, only local routes stay candidates: every cloud route is removed
   from the list, including the ones automatic switching would fall to. A call without a project follows the same
   default as live tips (allowed).
2. Then the user's After the call AI and their switching order, over the candidates left.
3. The `local` route (Ollama models on this Mac) is a candidate only while `AIChain.allowed("local", job:
   "call_analysis")` is true. Decision 7 (b): it is refused until the quality replay passes for a local model.
4. No candidate left gives an explicit state on the call page and **no request at all**:
   - no AI connected: "Connect an AI to analyze this call.";
   - the project keeps call text on this Mac and no allowed local route exists: "This project keeps call text on
     this Mac. Analysis needs an AI that runs here, and none is ready." With Decision 7 (b), projects with the AI
     permission off get no analysis until a local model passes the replay, and the page says so instead of failing
     quietly.

The run records the route and model used, so it is visible afterwards that a cloud route was never used for such a
project.

Cost guard in the style of `quality.yaml`: a call longer than the window the model handles is analyzed on its most
informative stretches (start, end, and the lines around each decision or task already found), at most about 24,000
characters like the tip judge; a monthly spend cap for the job shown in Settings > AI; a rejected key or no credit
ends the run at once with a clear message. The person's own analysis after each call is a setting of the person,
on the Mac (Decision 6 (a)): on by default for people whose organization has set a team type or an organization
default, off in a personal space until the person turns it on; a first-run note with the cost line is shown once.
In release 1 (Decision 10 (a)) the `/v1/me` `analysis` block does not exist yet, so the app uses "the person is a
member of an organization" in place of "the organization has set a team type"; release 2 switches to the block's
answer. It is separate from the organization's lead-view policy (6.1), which is `off` until switched on.

## 6. Data and privacy

### 6.1 What leaves the Mac, by level

Acceptance line 5 as amended on 04.12 (Decision 1 (b)): the transcript never goes to the server; scores only is
the default; an organization may opt in to sending evidence text for the lead. The other parts of the call
(summary, decisions, tasks, risks, Meeting Sheet) are the PM's notes and sync exactly as today; this feature does
not change them. The organization's lead-view policy has three levels:

| Level (organization policy) | The server receives in the `analysis` part | The lead sees |
|---|---|---|
| **off** (the default for new and existing organizations, Decision 12 (a)) | nothing; a copy already there is removed (6.5) | nothing; the person still has their own analysis |
| **scores** (the level preselected when the view is turned on) | run id and `rev`, preset key, `preset_source` code, run time, state (`scored`, `too_short`, `thin_evidence`, `no_applicable`), score, per criterion: key, level (`0`, `1`, `2`, `na`, `not_observed`), the times of the evidence, the code (`no_evidence`, `na_not_allowed`) | numbers and the criterion names from the preset file; the overview, trends and per-person averages (7.2); no quote, no explanation, no better phrase |
| **evidence** (opt-in, with the consent steps below) | everything of `scores`, plus per criterion: `explanation` (at most 3 sentences and 400 characters), `evidence` quotes (at most 2, at most 20 words each, with their times) and `better` (at most 25 words); only for a qualifying call (below) | everything of `scores`, plus the explanation, the quotes with their times and the better phrase per criterion on the colleague's call page; never a link into the transcript, which the lead does not have |

Never in the part at any level: the transcript or any part of it beyond the capped quotes above, the run summary,
"What went well" and "Say differently next time", any field for a person's name, hard flags (section 8). At
`evidence` a quote is the call's own words and an explanation is model text about them, so either may contain what
other people on the call said, including names; the confirmation, the notice and the privacy text say so. The server checks it
too: the `analysis` part has a fixed schema per level; at `scores` it refuses any text field (409
`analysis_text_off`), at `evidence` it refuses text over the caps, and at every level it refuses a string field
outside the schema (server tests, section 9).

**A qualifying call for `evidence`.** Text is sent only when all of these hold, checked on the Mac, else the call
syncs at `scores`:

1. the organization's policy in the `/v1/me` `analysis` block is `evidence`;
2. the call started after `evidence_since` (the moment the level took effect, in the same block): earlier calls
   never get their text uploaded, even when re-analyzed later;
3. the person has seen and confirmed the notice of the level on this Mac (`analysis.evidence_notice`, 10.1); until
   then their calls sync at `scores`;
4. the call's project allows its call text to the model API (`apiAllowed`, 5.4): a project that keeps call text on
   this Mac never sends evidence text, at any level;
5. the call is not private and the run is the shareable team-preset run (5.2, 7.3).

**Who switches it.** The same roles as the lead view itself (Decision 12 (a)): owner, admin and C-level, in Settings
> Team and in the console. Each may turn the level up or down; under Decision 3 (a) owner and admin set it but see
analyses only if they are also a team lead or C-level. Every change is recorded on the server with who and when,
raises the policy epoch (6.5) and notifies every member at their next `/v1/me`.

**Consent, for the person who switches.** Choosing `evidence` opens a confirmation (keys in 10.3) with the text:
"Team leads will see quotes from calls, the explanations and the suggested phrases of each shared analysis, not
only scores. Quotes can include what other people on the call said. Each person is told before their calls are
shared this way, and calls made before today stay scores only. Turn this on only if your organization has told its
people and may use call content for coaching." and a
checkbox that must be ticked: "I confirm our people have been told and we may use call content for coaching." The
button "Share evidence" stays disabled until it is ticked. Going down to `scores` or `off` needs no confirmation.

**Notice, for each person.** At the first `/v1/me` with `evidence` after `evidence_since`, the person sees once, on
Home and on the next call page: "Your organization now shares the evidence of call analysis with your team lead:
quotes from the call, explanations and suggested phrases. Quotes can include what other people on the call said.
Private calls and your own re-analyses with other standards stay with you; for projects that keep call text on this
Mac only the scores are shared." with the button "Got it". There is no button to refuse: the notice stays on Home
and on each call page until confirmed, and until then that person's calls sync at `scores`. The Analysis section line
of 7.3 changes with the level.

The transcript itself, audio and tips never go to the server at any level, as today.

### 6.2 Where text lives

- On the Mac: `<stem>.analysis.json` next to the call, readable by the person only. Included in the call's normal
  local lifecycle (deleted with the call; deleted by Settings > Data erase).
- The prompt and answer go only to the user's own AI provider allowed for the project (5.4), under the same
  disclosure line as the tip judge: "sends the transcript to your own AI" in Settings > AI and in the first-run note
  of this feature.
- On the server: the `analysis` part of the call (numbers and codes at `scores`; plus the capped explanation,
  quotes and better phrase at `evidence` for a qualifying call, 6.1), stored with the call and removed with it or by
  the contract in 6.5; follows the call's organization and moves with "Move a project".
- Never to Pacenote's author (Help improve Pacenote): the usage log gets only event names and counts
  (`call_analysis_run`, preset key, ok or failed code), no scores.

### 6.3 Private calls

A private call is analyzed for the person only. Nothing about it is synced, and the lead sees the usual "Private
call" row. A call made private after its analysis was synced loses its server copy (6.5). A re-analysis with a
preset that is not a team preset of the call is "For me only" by rule (7.3).

### 6.4 The Sales part carries quotes today

PB-113's `sales` part sends `quote` (at most 20 words) per criterion (`SalesScore.teamBody`, `CallSyncService.swift`
line 577). It is a separate part from `analysis` with no level, no consent and no qualifying-call check, so it puts
transcript text on the server for every Sales call of every organization, whatever its lead-view policy. Decision
15 (a): the quotes leave it for all Sales calls; a lead sees quotes from a Sales call only through the `analysis`
part at `evidence`, with the consent steps of 6.1. This spec changes it in task A12 (may ship with release 1) and
on the server in S5: `teamBody` sends `key`, `score` and
`t` per criterion and no `quote`; the body's hash changes, so the next sync of each Sales call overwrites the server
copy that held quotes; the server drops the field on write and on read for older apps that still send it, and a one-time server migration removes `quote`
from every stored `sales` part, so calls that never sync again are cleaned too. The Team
tab's Sales card then shows times without quotes; the person's own Sales card on the Mac keeps them. This holds
whether call analysis is on or not and at every level.

### 6.5 Revocation contract

Skipping a part is not removal: today a part not sent keeps its old server copy (section 2). So the `analysis` part
has an explicit lifecycle on both sides.

On the Mac (sync, P3):

- The shareable body of a call is the latest team-preset run, while the call is not private and the organization's
  policy (read through `/v1/me`, 7.4) is `scores` or `evidence`. At `evidence` the body carries the text fields only
  for a qualifying call (6.1), else it is the `scores` body. Otherwise the body is "none". A change of level changes
  the body and so its hash, so the next sync replaces the server copy.
- When the body is "none" and the call's sync state holds a hash for `analysis` (it was sent before), the app sends
  `DELETE /v1/calls/{id}/analysis` with the next `rev`: the same "sent also when removed" rule decisions, tasks and
  risks follow. 204, 404 and 410 count as done; 405 (an older server) also, as it never stored the part.
- **`rev` is owned by the server**, as item revisions are today (`CallSync.withRevs`, `rememberItems`): every
  accepted PUT or DELETE answers with the part's new `rev`, the app keeps it in the sync state and sends it back as
  the base of the next write. A write whose base is older than the server's current `rev` (a second Mac, an app
  restored from a backup) is refused with 409 `stale`; the app then reads the current state and sends again only
  if its own run is newer by run time and shareable.
- **When the app forgets the `analysis` hash**, so the part is sent anew on the next sync: after a DELETE it sent
  is accepted; after a 409 `analysis_off`; when the policy epoch in the `/v1/me` `analysis` block (7.4) differs
  from the one stored with the hash (the server raises the epoch on every policy change and on its own purge); and
  when the call's `is_private` changes. Without this, a Mac that missed an off and on switch would keep a matching
  hash and never send the part again.

On the server (server task, Decision 14):

- **Read gate.** A lead's read returns the `analysis` part only when, at that moment, the organization's policy is
  `scores` or `evidence`, the call is not private, and the reader may see the call by `visibleTo`. The text fields
  are returned only while the policy is `evidence`. A change of policy or of privacy takes effect on the next read,
  with no app involved.
- **Write gate.** A PUT is refused with 409 `analysis_off` when the policy is `off` or the call is private, and with
  409 `analysis_text_off` when it carries a text field and the policy is not `evidence` or the call started before
  `evidence_since`. On `analysis_off` the app marks the part as handled and does not retry until the policy or the
  call changes; on `analysis_text_off` it re-reads `/v1/me` and sends the `scores` body.
- **Policy turned off.** The server stops serving at once (read gate) and deletes the stored `analysis` parts of the
  organization within 24 hours. Turning it on again does not bring them back; the next sync of each call sends them
  anew.
- **Policy lowered from `evidence` to `scores`.** The server stops serving the text at once (read gate) and removes
  the text fields from every stored `analysis` part of the organization within 24 hours, keeping the numbers.
  Raising it again sets a new `evidence_since`, so text of calls made before it never comes back.
- **Call made private.** When `is_private` becomes true, the server deletes the call's `analysis` part itself, so a
  person whose Mac is offline is still covered.
- **Tombstone.** A DELETE leaves a tombstone that holds the server's `rev`. A later PUT with an older base is
  refused with 409 `stale`, so an older run from a second Mac or an app restored from a backup cannot bring a
  removed analysis back. A PUT based on the tombstone's `rev`, with a run made after the delete, is accepted.
- **Policy epoch.** Every policy change (including a change between `scores` and `evidence`) and every server-side
  purge raises the organization's analysis epoch,
  returned in `/v1/me`; that is how each Mac learns to send again or to stop.
- **Older app.** An app without this feature never sends the part, and one that still sends `sales` quotes has them
  dropped by the server (6.4).
- **Call deleted.** The part goes with the call, as every part does today.

"Who viewed my calls" keeps its lines after a removal (it is the person's record of who looked).

## 7. Who sees what

### 7.1 The person

Their own analysis is on the call page (a new **Analysis** section, between Sales and the Meeting Sheet), for every
preset, always in full, whatever the organization policy. The organization policy limits what the lead sees, not
what the person sees.

### 7.2 The lead

Existing visibility is reused: team lead sees the people in the teams they lead, C-level sees the organization
(Enterprise), according to `visibleTo` on each call. Decision 3 (a): admin and owner configure presets and the
policy but see analyses only when they are also a team lead or C-level (an owner who is also a seller is a member of
their own team and sees nothing more by role).

In the Team tab, at `scores` and `evidence`: a column **Score** and a call-row chip ("Support 78%"); on the
colleague's call page an **Analysis** section with the overall score (or the state when there is none) and the
criteria as bars with names and levels; at `evidence`, for a call that carries it, a click on a criterion also shows
its explanation, the quotes with their times (plain text, no link to a transcript) and the better phrase. A call
synced at `scores` under an `evidence` policy (made before `evidence_since`, a project that keeps text on the Mac, a
person who has not confirmed the notice) shows "Scores only for this call". At `off` the Team tab has no analysis
columns.

**Overview** gets:

- **"Average score by person"** (Decision 5 (b)): per person and per preset, the average of their `scored` runs in
  the chosen period, with the number of calls next to it ("74%, 9 calls"); runs in another state are not averaged
  and are counted apart ("3 without a score"). A person with no scored run shows "No score". Averages are never
  mixed across presets.
- "Analysis score by person and week", as the Sales overview has today.
- "Most often missed" (per criterion, the count of level 0, with `not_observed` counted apart as "Not observed"),
  which is the lead's actual coaching signal.

**Order.** Every list of people (the averages, the weekly table, C-level's view across teams) is in name order by
default. The lead may sort by the score column; that sort lasts while the Overview is open and is never saved as the
default. No rank numbers, no "top" or "best" labels, no highlight of the highest or lowest person, no "grade" word,
no list across teams ordered by score unless the lead sorts it. The lead's pages are read-only. The averages are
computed by the server in `/v1/team/overview` from the parts the reader may see (read gate, 6.5).

### 7.3 Transparency and control for the person

- The Analysis section says one line of who else sees it, in the same style as today's "Visible to your team lead":
  at `scores` "Your team lead sees the score and the criteria, never quotes or explanations"; at `evidence` for a
  qualifying call "Your team lead sees the score, the criteria, the quotes, the explanations and the suggested
  phrases"; otherwise "Only you see this analysis".
- **Who viewed my calls** gets a line when a lead opens the analysis of a call, the same as opening the call.
- **For me only** (Decision 2 (b)): a re-analysis with a preset that is not a team preset of the call is never
  shared and is labelled "For me only", so the person can try another standard without exposure. A run with a team
  preset of the call is always shared at the policy level, since hiding the standard's result defeats it; there is
  no switch to hide it. Making the call private or deleting the analysis are the ways to remove it.
- A person can delete an analysis on their Mac and from the server ("Delete for everyone" pattern from the Tracker,
  carried out by the DELETE of 6.5).

### 7.4 Who chooses the preset, and the call's team

A team lead for their team, an admin, owner or C-level for the whole organization and for any team. The setting is
**team type** on a team, with an organization default (initially Regular). An organization project may override it
(Decision 8 (b)). These are organization data and live on the server.

**Where the call's team comes from.** The Mac does not know which teams a member belongs to (section 2), and a local
project has no team. So the server resolves it for the person: `/v1/me` per organization gains an `analysis` block
with `policy` (`off`, `scores` or `evidence`), `evidence_since` (6.1), the organization default preset and the person's resolved preset with its source.
The block also lists the team types of all the person's teams (for **Analyse again with...**), the team type of
each organization project (the `project` rule below; the org project gets a `team_type` field on the server) and the
policy epoch (6.5). The app caches it with the rest of `/v1/me`, so an offline Mac uses the last known values. The call belongs to the
organization its sync goes to (the project's `homeOrg`, else the default organization).

The resolution fields of the block (A5 reads them; S2 sends them; `policy`, `evidence_since` and the epoch come with
A13):

```json
"analysis": {"preset": {"key": "support", "source": "team"},
             "teams": [{"id": "t1", "team_type": "support"}],
             "projects": [{"id": "op1", "team_type": "sales"}]}
```

`preset` is the person's resolved preset and its source (rules 2 to 4), `teams` the team type of each of the person's
teams, `projects` the team type of each organization project that has one. The app takes `preset` only with a source
of rules 2 to 4 and a key of `rules/call-analysis.yaml`, else rule 6, and takes from `teams` only what agrees with the
source (none with `org_default_no_team`, only the resolved preset with `team`). With no account known on the Mac
(signed out, `/v1/me` never fetched), the call's organization id is taken by the same order as its sync (the stored
one, else the personal space for a call synced before 0.17.0, else the project's `homeOrg`); any non-empty id is
treated as rule 6, since a personal and a team organization cannot be told apart there.

Resolution for one call, first match wins, the source stored on the run as `preset_source`:

| Order | Rule | `preset_source` |
|---|---|---|
| 1 | The call's project is linked to an organization project that has a team type | `project` |
| 2 | The person is a member or the lead of exactly one team in that organization, or of several teams that all have the same team type | `team` |
| 3 | The person is in no team of that organization | `org_default_no_team` |
| 4 | The person is in several teams with different team types | `org_default_many_teams` |
| 5 | No organization (personal space): the person's own choice in Settings > Team ("Call analysis" there) | `personal` |
| 6 | An organization call, but no `analysis` block from the server yet (older server, never fetched) | `regular_fallback`, Regular; the person may re-analyse with any preset as `person_choice` |

Rules 2 to 4 run on the server, which knows membership; the app applies rules 1, 5 and 6 and takes the server's
answer for the rest. Never "the first team in the list". In cases 3 and 4 the call page shows the source ("Organization default: you
are in two teams with different standards") and **Analyse again with...** lists the presets of the person's teams
first; such a run counts as a team-preset run (shareable, `preset_source` = `team_choice`). A run with any other
preset is `person_choice`.

## 8. The 0.8.7 principle and where it stops

0.8.7 said Pacenote never scores people, and tips say "Not done yet: Teach", never a grade of the seller. PB-113
already scored a call "against the method, not the person". This feature goes one step further and reads a call
against a standard for the person's role. The rule that keeps this honest:

- The score belongs to the call and the standard, not to the person. Decision 5 (b): the lead sees, per person and
  per preset, the average of that person's scored calls with the number of calls, in the Team tab only. Lists are
  in name order unless the lead sorts by score; no rank numbers, no "best seller", no leaderboard, no person score
  outside the Team tab (no export, no API, no Home or digest line). Trends are per person for the person and per
  person and week for the lead, as the Sales overview does today.
- Live tips never change: no scoring, no grading of the person during a call.
- The feature is a team setting that the person is told about at sign-up to a team and at the first analysis; the
  lead's view is off for every organization until an owner, admin or C-level turns it on, and its `evidence` level
  needs the consent steps of 6.1.
- Hard flags (for example an unlawful interview question) are shown to the person only, as a note on that criterion,
  never scored, never synced (also not at `evidence`) and never auto-reported (Decision 9 (a)).
- Docs and the privacy page (PRIVACY.md / PRIVACY.uk.md) get the text of 10.5 stating the change and its limits. The
  principle text in 0.8.7's section is amended: "never score people" becomes "tips never score people; the call
  analysis scores a call against a standard, only where the team turns it on".

## 9. Tests that will prove it

All pure logic unless noted; no model call in CI; no browser, no app launch (L33, L38).

| Test | Proves | Where |
|---|---|---|
| `callAnalysisPresetsPB15` | `rules/call-analysis.yaml` is valid: six presets, unique keys, weights 1 to 3, `na_allowed` with a stated condition where set, EN and UK for every name, test and phrase, no em dash, no long sentences over the cap, Sales preset references existing `sales.yaml` methods | CoreChecks + pytest on the rules file |
| `callAnalysisScorePB15` (table `Fixtures/call_analysis_score_cases.json`) | state and score from levels and weights, with the four worked examples of 4.1 as rows: 50%; one confirmed criterion and six `not_observed` gives `thin_evidence` with no score (not 100%, not 21%); all `na` gives `no_applicable` with no division; 93%. Also: `not_observed` counts 0 in the denominator, `na` is out of it, the 50% edge exactly, `too_short`, rounding; same result in Swift and Python | CoreChecks + `spikes/m0/tests/test_call_analysis_pb15.py` |
| `callAnalysisEvidencePB15` | a quote found with different case or spacing anchors to the right time; an invented quote is dropped; a level 1 or 2 without a quote becomes `not_observed` / `no_evidence`; level 0 may stand; `na` on a criterion without `na_allowed` becomes `not_observed` / `na_not_allowed`; `explanation` cut to 3 sentences and 400 characters; `better` cut to 25 words and empty at level 2 and `na`; extra and unknown keys dropped | CoreChecks on a fixture transcript and canned model answers |
| `callAnalysisMalformedPB15` | invalid JSON retried once, then `failed` with a code and no file written; a partial answer never shown | CoreChecks |
| `callAnalysisRoutePB15` | with a stub route set: the job uses only the After the call AI and the user's switching order; no AI connected gives the "Connect an AI" state and no request. **With a cloud AI connected and `apiAllowed = false`**: no cloud request for the automatic run and for a re-analysis, also when automatic switching would fall to a cloud AI; with a local route allowed it is used; with none allowed the "keeps call text on this Mac" state shows and the stub records zero requests | CoreChecks with a stub route |
| `callAnalysisRerunPB15` | a rerun adds a run, keeps up to 5, records `preset_source`; the latest shareable run is what sync takes; a run with a preset that is not a team preset of the call is "For me only" and never shareable; a team-preset run cannot be made "For me only" | CoreChecks |
| `callAnalysisPayloadPB15` | **the test that proves the privacy line as amended.** A stub transport captures every body the sync actually PUTs for a call, all parts, at policy `off`, `scores` and `evidence`, for a Regular call and a Sales-preset call with a PB-113 scorecard. At `off` no `analysis` PUT. At `scores` every string of the `analysis` and `sales` bodies is only a key, enum, code, id or time: no 3-word run of the fixture transcript, no `quote`, no `explanation`, no `better`. At `evidence` the `analysis` body adds only `explanation`, `evidence` quotes and `better`, within their caps; no summary, went well or next time lines, no name field, no hard flag; and it falls back to the `scores` body for each non-qualifying case of 6.1: call before `evidence_since`, notice not confirmed, `apiAllowed = false`, private call, a "For me only" run. The `sales` body has no `quote` at every level. Every other part (summary, decisions, tasks, risks, sheet, assets) is byte-identical with and without an `.analysis.json` next to the call, at every level | CoreChecks |
| `callAnalysisRevokePB15` | from a synced `scores` or `evidence` state, each of these sends one DELETE with the stored server `rev` as base and then nothing more: policy switched to `off`, call made private, the analysis deleted; 404, 405 and 410 on DELETE count as done; a 409 `analysis_off` or `stale` is handled without a retry loop. A lowering from `evidence` to `scores` sends one PUT of the `scores` body (no text) and nothing more; a 409 `analysis_text_off` re-reads `/v1/me` and sends the `scores` body once. A changed policy epoch or `is_private` clears the hash, so after off and on again the part is sent anew; an unchanged epoch sends nothing | CoreChecks |
| `callAnalysisVisibilityPB15` | the lead sees only people they lead or the whole org for C-level; private calls absent; policy `off` hides it from the lead; text fields shown only at `evidence` and only on calls that carry them ("Scores only for this call" otherwise); admin or owner without a lead or C-level role sees no analysis (Decision 3 (a)); the person always sees their own. Averages (Decision 5 (b)): from a canned `/v1/team/overview`, the person list is in name order by default, changes order only on the lead's sort action, and that sort is not saved; no rank number or "top" label in the rendered model; a person with no scored run shows "No score" | CoreChecks on `TeamCalls` logic |
| `callAnalysisTeamTypePB15` | the app's side of 7.4: an org project with a team type wins; the server's resolved preset and source are taken as given, including **`org_default_no_team`** and **`org_default_many_teams`** from a canned `/v1/me`; personal space uses the person's choice; an organization call with no `analysis` block gives Regular with `regular_fallback`; "Analyse again" lists the person's team presets first and marks them `team_choice` | CoreChecks |
| `callAnalysisOldServerPB15` | a server without the `analysis` part (404 or 405) skips it and the rest syncs, like PB-113 | CoreChecks |
| Quality replay (not in CI; part of the gate's cost-guarded replay, like CQ) | 12 recorded or synthetic calls, 2 per preset, scored by the model and checked by two judges against a human-written key: agreement of levels within one step on at least 80% of criteria, `na` used only where the key allows it, no invented quotes, the better phrase is usable in at least 70%; the share of `thin_evidence` runs reported, to set the 50% threshold | `bench/` with a budget guard, run once before release |
| i18n + docs lint | every new key in `en.json` and `uk.json`, docs EN and UK synchronous, CHANGELOG (Unreleased), no long dashes, American names in examples (Mike, Emily) | existing lints |
| Server tests (server repo) | policy levels `off`, `scores`, `evidence` and the read gate (text fields served only at `evidence`); the write gate (409 `analysis_off` when off or private; 409 `analysis_text_off` for a text field at `scores` or for a call before `evidence_since`; text over the caps refused); deletion of the organization's parts when the policy turns off; text stripped from stored parts within 24 hours when lowered from `evidence` to `scores`, numbers kept; a new `evidence_since` on every raise to `evidence`; deletion on `is_private`; tombstone and 409 `stale` for a PUT with a lower or equal `rev`, accepted with a higher one; a string field outside the schema refused; `quote` dropped from `sales`; role checks on team type (lead for own team, admin, owner, C-level; member not) and on the policy (owner, admin, C-level; lead and member not); the policy change record (who, when) and the consent flag required to raise to `evidence`; **resolution of rules 2 to 4 of 7.4: one team, several teams with one type, no team gives `org_default_no_team`, several teams with different types gives `org_default_many_teams` and never the first team**; the policy epoch rising on every policy change and purge; server-issued `rev`; one-time removal of stored `sales` quotes; `/v1/team/overview` averages per person and preset over `scored` runs only, with call counts, in name order, honoring the read gate; deletion with the call | server repo, same task family |

## 10. UI and texts (EN / UK)

Texts below are the first cut for review; final keys go to `app/Resources/i18n/en.json` and `uk.json` together.

### 10.1 Call page, section **Analysis**

| Key (draft) | EN | UK |
|---|---|---|
| `analysis.title` | Analysis | Аналіз |
| `analysis.preset` | Standard: {preset} | Стандарт: {preset} |
| `analysis.score` | {n}% of the standard | {n}% від стандарту |
| `analysis.too_short` | Too little of the call to judge. | Надто мало дзвінка для оцінки. |
| `analysis.thin_evidence` | Too little evidence in the call to give a score. | У дзвінку замало доказів, щоб дати оцінку. |
| `analysis.no_applicable` | None of this standard's criteria applied to this call. | Жоден критерій цього стандарту не стосувався цього дзвінка. |
| `analysis.not_observed` | Not observed | Не помічено |
| `analysis.na` | Did not apply | Не стосується |
| `analysis.evidence` | In the call, {t} | У дзвінку, {t} |
| `analysis.better` | You could say | Можна сказати |
| `analysis.went_well` | What went well | Що вдалося |
| `analysis.next_time` | Say differently next time | Що сказати інакше наступного разу |
| `analysis.again` | Analyse again with... | Проаналізувати ще раз за... |
| `analysis.for_me` | For me only | Лише для мене |
| `analysis.no_ai` | Connect an AI to analyze this call. | Підключіть AI, щоб проаналізувати цей дзвінок. |
| `analysis.local_only` | This project keeps call text on this Mac. Analysis needs an AI that runs here, and none is ready. | Цей проєкт тримає текст дзвінків на цьому Mac. Для аналізу потрібен AI, що працює тут, а такого поки немає. |
| `analysis.sees_scores` | Your team lead sees the score and the criteria, never quotes or explanations. | Ваш керівник команди бачить оцінку і критерії, але ніколи не цитати чи пояснення. |
| `analysis.sees_evidence` | Your team lead sees the score, the criteria, the quotes, the explanations and the suggested phrases. | Ваш керівник команди бачить оцінку, критерії, цитати, пояснення і запропоновані фрази. |
| `analysis.sees_none` | Only you see this analysis. | Цей аналіз бачите лише ви. |
| `analysis.evidence_notice` | Your organization now shares the evidence of call analysis with your team lead: quotes from the call, explanations and suggested phrases. Quotes can include what other people on the call said. Private calls and your own re-analyses with other standards stay with you; for projects that keep call text on this Mac only the scores are shared. | Ваша організація тепер показує вашому керівнику команди докази з аналізу дзвінків: цитати з дзвінка, пояснення і запропоновані фрази. Цитати можуть містити слова інших учасників дзвінка. Приватні дзвінки і ваші повторні аналізи за іншими стандартами лишаються лише у вас; для проєктів, що тримають текст дзвінків на цьому Mac, показуються лише оцінки. |
| `analysis.evidence_notice.ok` | Got it | Зрозуміло |
| `analysis.source.project` | Set for this project | Задано для цього проєкту |
| `analysis.source.team` | Your team's standard | Стандарт вашої команди |
| `analysis.source.no_team` | Organization default: you are not in a team | Типово для організації: ви не в команді |
| `analysis.source.many_teams` | Organization default: your teams use different standards | Типово для організації: ваші команди мають різні стандарти |
| `analysis.source.personal` | Your choice | Ваш вибір |
| `analysis.running` | Analyzing the call on your AI... | Аналізую дзвінок на вашому AI... |
| `analysis.failed` | The analysis did not finish. Your AI said: {why}. | Аналіз не завершився. Ваш AI відповів: {why}. |
| `analysis.auto` | Analyze each call after it ends | Аналізувати кожен дзвінок після завершення |
| `analysis.first_run` | Pacenote now analyzes your calls against your team's standard. It sends the transcript to your own AI, about one request per call, and you can turn this off in Settings. | Pacenote тепер аналізує ваші дзвінки за стандартом вашої команди. Він надсилає транскрипт вашому власному AI, приблизно один запит на дзвінок, і це можна вимкнути в Налаштуваннях. |
| `home.analysis_available` | Call analysis is available. Set it up | Аналіз дзвінків доступний. Налаштуйте його |

Layout: a header with the standard's name, its source and the percent (or the state); one row per criterion (name,
level as ○ ◐ ●, a dashed ○ for "Not observed", a gray dash for "Did not apply", one-line explanation); a click on a
row opens the evidence (time as a link to the transcript line, like PB-113) and the "You could say" phrase with a
copy button; the bottom has "What went well" and "Say differently next time" with two lines each. No red, no ranking
words; level 0 uses the neutral tone of the Sales chips. Design reviews it (the diff touches Swift views, so `design`
is in plan_steps).

### 10.2 Presets' names

| Key | EN | UK |
|---|---|---|
| `preset.regular` | Regular | Звичайний |
| `preset.sales` | Sales | Продажі |
| `preset.project` | Project and Product | Проєкт і продукт |
| `preset.cs` | Customer success / Account management | Клієнтський успіх / акаунт-менеджмент |
| `preset.recruiting` | Recruiting | Рекрутинг |
| `preset.support` | Support | Підтримка |

### 10.3 Settings > Team (new page)

A new **Team** page in Settings, visible to team lead, admin, owner and C-level (Settings search finds it). It
holds: **Team type** per team (a list of teams the person may set, each with a menu of the six presets and a
one-line "when to use"), the organization default, and **Lead's view of call analysis** (off or scores) for owner,
admin and C-level only, with three choices (Nothing, Scores and criteria, Scores, criteria and evidence; Scores and
criteria is preselected when the view is first turned on, Decision 1 (b)); choosing evidence opens the confirmation
of 6.1. A short note under it: "The analysis runs on each person's own AI. The transcript never goes
to Pacenote." The same controls appear in the console on the organization page (Teams and Policy).

| Key (draft) | EN | UK |
|---|---|---|
| `team.title` | Team | Команда |
| `team.type` | Team type | Тип команди |
| `team.type_hint` | Sets the standard each call of this team is analyzed against. | Задає стандарт, за яким аналізується кожен дзвінок цієї команди. |
| `team.org_default` | Organization default | Типово для організації |
| `team.lead_view` | Lead's view of call analysis | Що бачить керівник в аналізі дзвінків |
| `team.lead_view.off` | Nothing | Нічого |
| `team.lead_view.scores` | Scores and criteria | Оцінки і критерії |
| `team.lead_view.evidence` | Scores, criteria and evidence | Оцінки, критерії і докази |
| `team.lead_view_note` | Scores and criteria: only numbers and criterion names are sent to Pacenote, quotes and explanations stay on each person's Mac. Scores, criteria and evidence: quotes, explanations and suggested phrases are sent too, for calls made after you turn it on. Turning it down or off removes them from Pacenote. | Оцінки і критерії: до Pacenote надсилаються лише числа і назви критеріїв, цитати і пояснення лишаються на Mac кожної людини. Оцінки, критерії і докази: надсилаються також цитати, пояснення і запропоновані фрази, для дзвінків після увімкнення. Зниження чи вимкнення видаляє їх із Pacenote. |
| `team.evidence_confirm.title` | Share the evidence with team leads? | Показувати докази керівникам команд? |
| `team.evidence_confirm.body` | Team leads will see quotes from calls, the explanations and the suggested phrases of each shared analysis, not only scores. Quotes can include what other people on the call said. Each person is told before their calls are shared this way, and calls made before today stay scores only. Turn this on only if your organization has told its people and may use call content for coaching. | Керівники команд бачитимуть цитати з дзвінків, пояснення і запропоновані фрази кожного спільного аналізу, а не лише оцінки. Цитати можуть містити слова інших учасників дзвінка. Кожну людину попередять, перш ніж її дзвінки почнуть показуватися так, а дзвінки до сьогодні лишаються лише з оцінками. Вмикайте це, лише якщо ваша організація повідомила своїх людей і може використовувати зміст дзвінків для коучингу. |
| `team.evidence_confirm.check` | I confirm our people have been told and we may use call content for coaching. | Підтверджую, що наших людей повідомлено і ми можемо використовувати зміст дзвінків для коучингу. |
| `team.evidence_confirm.ok` | Share evidence | Показувати докази |
| `team.privacy_note` | The analysis runs on each person's own AI. The transcript never goes to Pacenote. | Аналіз іде на власному AI кожної людини. Транскрипт ніколи не йде до Pacenote. |
| `team.only_leads` | Only team leads, admins, owners and C-level can change this. | Змінювати це можуть лише керівники команд, адміни, власники і C-level. |

### 10.4 Team tab

Shown at `scores` and `evidence`; at `off` the Team tab has no analysis columns or rows. At `scores` the colleague's
call page shows bars and levels without any text from the call; at `evidence` a criterion opens its explanation,
quotes with times and better phrase when the call carries them. The averages follow the order rule of 7.2.

| Key (draft) | EN | UK |
|---|---|---|
| `teamtab.analysis.score` | Score | Оцінка |
| `teamtab.analysis.chip` | {preset} {n}% | {preset} {n}% |
| `teamtab.analysis.no_score` | No score | Без оцінки |
| `teamtab.overview.analysis_by_week` | Analysis score by person and week | Оцінка аналізу за людиною і тижнем |
| `teamtab.overview.most_missed` | Most often missed | Найчастіше пропущено |
| `teamtab.overview.not_observed` | Not observed | Не помічено |
| `teamtab.overview.average` | Average score by person | Середня оцінка за людиною |
| `teamtab.overview.average_value` | {n}%, {count} calls | {n}%, дзвінків: {count} |
| `teamtab.overview.unscored` | {count} without a score | Без оцінки: {count} |
| `teamtab.analysis.scores_only` | Scores only for this call | Для цього дзвінка лише оцінки |

### 10.5 Docs

`docs/en/live-tips.md` and `docs/uk/live-tips.md`: a new section after the Sales scorecard section and "Who sees a
call" and Team tab amendments (including that the Team tab's Sales card no longer shows quotes); roadmap line 37
moves from "planned" to the version; `PRIVACY.md` and `PRIVACY.uk.md` get the sentence from section 8 and this
paragraph (amended 04.12, Decision 1 (b)):

- EN: "The transcript of a call never reaches Pacenote's server. When your organization turns on the lead's view of
  call analysis, the server receives the scores and criterion levels of your shared analyses. Only if an owner,
  admin or C-level of your organization also turns on evidence, and you have been told in the app, does it also
  receive the analysis's explanations, short quotes (at most 20 words) and suggested phrases, for calls made after
  that, except private calls and projects that keep call text on your Mac. Quotes can include what other people on
  the call said. The Sales scorecard sends no quotes."
- UK: "Транскрипт дзвінка ніколи не потрапляє на сервер Pacenote. Коли ваша організація вмикає для керівника перегляд
  аналізу дзвінків, сервер отримує оцінки і рівні критеріїв ваших спільних аналізів. Лише якщо власник, адмін чи
  C-level вашої організації вмикає ще й докази і вас попереджено в застосунку, сервер отримує також пояснення
  аналізу, короткі цитати (до 20 слів) і запропоновані фрази, для дзвінків після цього, крім приватних дзвінків і
  проєктів, що тримають текст дзвінків на вашому Mac. Цитати можуть містити слова інших учасників дзвінка.
  Скоркарта продажів не надсилає цитат."

CHANGELOG (Unreleased) one entry;
`rules/whatsnew.yaml` one note. All EN and UK together.

## 11. Phases, effort, risks

### 11.1 Phases

The phases group the tasks of section 13, which is the order of work; this table is the overview.

| Phase | Content | Needs |
|---|---|---|
| **P0 Rules and core** | `rules/call-analysis.yaml` (six presets, EN and UK, `na_allowed`), `CallAnalysis.swift` in `LiveTipsCore` (schema, state and score, evidence validator, preset resolution), Python mirror, tests presets, score, evidence, malformed, rerun, team type | no server |
| **P1 Local analysis and call page** | the `call_analysis` job on the own AI route with the `apiAllowed` gate, budget guard, **Analysis** section, re-analyse, "For me only" by rule (Decision 2 (b)), i18n, route test | P0 |
| **P2 Quality replay** | 12-call replay with two judges against a key, adjust prompts, criteria wording and the `thin_evidence` threshold until the bar in section 9 is met | P1; go/no-go for releasing P3 |
| **P3 Server, policy, lead view** | `analysis` part with `rev`, DELETE and the server contract of 6.5, `/v1/me` `analysis` block, org policy with `off`, `scores` and `evidence` (consent, `evidence_since`, text caps), team type on a team, role checks, `sales` without quotes, Team tab columns, evidence detail and overview with per-person averages, "Who viewed" line (server repo task plus app), payload and revoke tests | server work, PB task of its own (Decision 14) |
| **P4 Settings > Team and console** | the Team settings page, console controls, Settings search entry | P3 |
| **P5 Docs and release** | docs EN/UK, privacy sentence, CHANGELOG, whatsnew | all |

P0 to P2 are useful alone (the person sees their own analysis on a team-less Mac) and carry no server risk; they can
ship first as a "personal" release, as decided (Decision 10 (a)). In P0 to P2 a call in an organization without
the server's `/v1/me` block resolves to Regular (7.4, rule 6), and the person may re-analyse with any preset. P3 and P4 depend on a server release and must keep working with an older server (the
part is skipped on 404 or 405).

Rough size: P0 and P1 are the bulk of app work (similar to PB-113 plus the AI job of PB-92); P3 is comparable to the
Team tab's sales part plus the revocation contract; P2 is mostly prompt work and a bench.

### 11.2 Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| The model invents quotes or praise | A scorecard that is confidently wrong is worse than none | Evidence validator (5.1 step 5), no score above `not_observed` without a found quote, `thin_evidence` instead of a score, replay with a judge against a key |
| The model marks criteria N/A to look better | `na` leaves the denominator | `na` only where the preset allows it with a condition; replay checks `na` against the key |
| People feel watched and stop using Pacenote | The 0.8.7 principle existed for a reason; per-person averages (Decision 5 (b)) and evidence text (Decision 1 (b)) make the lead's view stronger | Lead view `off` until turned on, scores only by default, evidence only with the switcher's consent and each person's notice, never for earlier calls; the person always sees first and sees what the lead sees; "Who viewed" shows analysis opens; averages in name order, no rank numbers, no leaderboard |
| Transcript or evidence text reaching the server beyond what the organization chose | Acceptance line 5 as amended | No text at `off` and `scores`, capped text fields only at `evidence` for a qualifying call (6.1); `sales` quotes removed at every level (6.4); a payload test over every captured body at all three levels (section 9); the server refuses text at `scores`, text over the caps and string fields outside the schema, and strips text within 24 hours when the level is lowered |
| A removed analysis stays on or comes back to the server | Turning off, privatizing or deleting must actually remove | Revocation contract with read gate, write gate, server-side deletion on policy off and on private, tombstones with `rev` (6.5) |
| Call text sent to a cloud AI for a project that forbids it | `apiAllowed = false` means local only | The permission is checked before route choice for both automatic runs and re-analyses; explicit state, zero requests (5.4) |
| Cost surprise on the user's AI | Each analysis and each re-analysis is a long prompt | Character cap, monthly cap, shown estimate before a re-analysis, the person's default of Decision 6 (a) |
| Preset criteria feel wrong for a real team | Six fixed presets cannot fit everyone | Criteria are data, so wording can change without code; later a team can edit weights (out of scope here, Decision 11 (a)) |
| The wrong preset for a person in several teams | The Mac cannot see membership | Server resolves it with a fixed order and a stated source (7.4); the call page shows why; team presets listed first in re-analysis |
| Two scores for a Sales call | PB-113 tracker and the analysis may disagree | Analysis wins in the headline, "tracker said" shown in the detail (5.3) |
| Subjective criteria (tone, empathy) | Unstable results across runs | Behavior-based tests in the file, level 1 default on ambiguity, replay measures run-to-run stability (same call twice, levels within one step) |
| Weak local models | A small local model will score badly, and projects with the AI permission off depend on one | Refuse a local route unless the replay passes for it; such projects show the explicit "keeps call text on this Mac" state meanwhile |
| Older servers and apps | The lead's app and the server may lag the person's app | Part skipped on 404 or 405; the Team tab shows "needs a newer server" like PB-113; the server drops `sales` quotes from older apps |
| Legal and works-council issues for scoring employees' calls in some countries | Employer scoring of staff is regulated (for example in the EU) | Lead view `off` for every organization until an owner, admin or C-level turns it on (Decision 12 (a)); the `evidence` level only with the switcher's confirmation that people were told and that call content may be used for coaching, recorded on the server; docs say it is the employer's responsibility; privacy text states the purpose; hard flags never leave the Mac (Decision 9 (a)) |

### 11.3 Out of scope

Real-time scoring in a call; a leaderboard, rank numbers or a default order by score (the lead's own sort is
allowed, 7.2); a score of the other side; editing presets or weights by a team; a custom preset; scoring from a
transcript the person did not record; HR use of the score (no export, no API); a person score outside the Team tab
(the per-person average lives only there); changes to the live tips; the transcript on the server; analysis text on
the server other than the capped fields of the `evidence` level (6.1); a per-person switch to refuse the `evidence` level
(the person's controls are private calls, the project's AI permission and "For me only" re-analyses; until they
confirm the notice their calls sync at `scores`, 6.1).

## 12. Owner decisions 04.12

Bohdan answered all sixteen questions on 04.12. Two of them differ from the spec's recommendation (1 and 5); the
rest follow it. Each line says what was decided and what it changes in this spec.

1. **What may reach the server for the lead's view: (b), changed.** An organization may choose to also send the
   analysis's explanations, quotes and better phrases for the lead's view; scores only stays the default. Changes:
   acceptance line 5 amended (section 1); a third policy level `evidence` with text caps, qualifying calls,
   `evidence_since`, who switches it, the switcher's confirmation and each person's notice (6.1); write gate
   `analysis_text_off`, text stripped when lowered (6.5); the lead's evidence detail (7.2); the person's "who sees
   it" line (7.3); new keys and the PRIVACY.md / PRIVACY.uk.md paragraph (10.1, 10.3, 10.5); payload, revoke and
   server tests at three levels (section 9); risks and out of scope (11.2, 11.3); `/v1/me` block fields (7.4).
2. **"For me only" on a re-analysis: (b).** Allowed only for a preset that is not a team preset of the call; such a
   run is "For me only" by rule, and a team-preset run cannot be hidden. Changes: 5.2, 6.3, 6.5 (no "marked for me
   only" removal case), 7.3, the rerun and revoke tests.
3. **Admin and owner: (a).** They configure presets and the policy and see analyses only as team lead or C-level.
   Changes: 7.2, visibility test.
4. **Sales: (a).** The analysis's level is the headline, the PB-113 level is shown as "tracker said". Changes: none
   beyond 5.3 as written.
5. **Ranking: (b), changed.** The lead sees per-person average scores of calls; there is no order by score across
   people or teams unless the lead sorts. Changes: "Average score by person" per person and preset over scored runs
   with call counts, name order by default, the lead's sort not saved, no rank numbers or "top" labels (7.2);
   section 8's rule; new keys (10.4); visibility and server tests (section 9); risks and out of scope (11.2, 11.3);
   `/v1/team/overview` averages as server work (section 13).
6. **The person's own analysis after each call: (a).** On for people whose organization has a team type or default
   set, off in a personal space until turned on, with a first-run note and the cost line once. Changes: 5.4.
7. **The `local` route: (b).** Refused until the quality replay passes for a local model; projects with the AI
   permission off show the "keeps call text on this Mac" state meanwhile. Changes: 5.4 as written.
8. **Where the preset is set: (b).** Team type with an organization default, plus an override on an organization
   project, resolved in the order of 7.4. Changes: 7.4 as written.
9. **Hard flags: (a).** Shown to the person only, never scored or synced, also not at `evidence`. Changes: section
   8, 6.1 "never in the part".
10. **Two releases: (a).** P0 to P2 first as a release where only the person sees their analysis; the lead view
    after the server work. Changes: 11.1 and the order of section 13.
11. **Editing presets by a team: (a).** Not in this feature. Changes: none (11.3).
12. **Lead-view policy at release: (a).** `off` for new and existing organizations until an owner, admin or C-level
    switches it on; the owner gets a Home notice "Call analysis is available. Set it up". With Decision 1 the
    switch offers `scores` preselected and `evidence` as a separate, confirmed choice. Changes: 6.1, 10.3.
13. **Pricing: (a).** The person's analysis in every plan; the lead view, including `evidence`, in plans with the
    Team tab. Changes: the entitlement checks in tasks S1 and A19 (section 13).
14. **Server work: a separate task.** Opened as its own PB task under this feature (tasks S1 to S7 of section 13);
    the app tasks of release 1 do not wait for it.
15. **Quotes in the PB-113 `sales` part: (a).** Removed from the server copy for all Sales calls, at every level;
    with Decision 1 a lead sees quotes only through the `analysis` part at `evidence`. Changes: 6.4.
16. **No score for thin evidence: (a).** Under 50% of the applicable weight observed, tuned by the replay.
    Changes: none beyond 4.1 as written.

## 13. Implementation tasks

Each task is about one day or less, has its tests written first (they fail before the code, as the process asks),
and names its repo and what it needs. `app` is this repository (Swift app, rules, Python mirror, bench, docs);
`server` is the Pacenote server repository, which also serves the web console. Tasks A1 to A11 make release 1
(Decision 10 (a), the person only); S1 to S7 are the separate server task (Decision 14); A12 to A20 make release 2.
Tasks with no dependency on each other may run in parallel.

### Release 1: the person's analysis (app)

1. **A1 Presets file.** Tests first: `callAnalysisPresetsPB15` (CoreChecks and pytest). Then
   `rules/call-analysis.yaml` with the six presets of 4.2, weights, `na_allowed` with conditions, behavior tests for
   tone criteria, EN and UK. Repo: app. Needs: none.
2. **A2 Score and state.** Tests first: `callAnalysisScorePB15` with `Fixtures/call_analysis_score_cases.json` (the
   four worked examples of 4.1 and the edges). Then the score and state of 4.1 in `CallAnalysis.swift`
   (`LiveTipsCore`) and its Python mirror. Repo: app. Needs: none (fixture weights).
3. **A3 Evidence validator and answer schema.** Tests first: `callAnalysisEvidencePB15`, `callAnalysisMalformedPB15`.
   Then the validation of 5.1 step 5 (including the 400-character explanation cut) and the retry-once rule, Swift
   and Python. Repo: app. Needs: A2.
4. **A4 Runs file and re-analysis rules.** Tests first: `callAnalysisRerunPB15`. Then `<stem>.analysis.json` (up to
   5 runs), `preset_source`, the shareable-run rule and "For me only" by rule (Decision 2 (b)), deletion with the
   call and by Data erase. Repo: app. Needs: A3.
5. **A5 Preset resolution, app side.** Tests first: `callAnalysisTeamTypePB15` with a canned `/v1/me`. Then rules
   1, 5 and 6 of 7.4 and taking the server's answer for rules 2 to 4. Repo: app. Needs: A1.
6. **A6 Route selection.** Tests first: `callAnalysisRoutePB15` with a stub route. Then the `call_analysis` job in
   `AIRouteAdapter.job`, the `apiAllowed` gate before route choice, `local` refused (Decision 7 (b)), the explicit
   states with zero requests. Repo: app. Needs: none.
7. **A7 The job.** Tests first: a CoreChecks case with a stub route and a fixture transcript: the job writes a
   validated run, respects the character cap and the monthly cap, and ends at once on a rejected key; the default
   of Decision 6 (a) with the release-1 rule of 5.4 (member of an organization: on; personal space: off). Then the
   prompt build, the after-call trigger (never blocking notes), the `analysis.auto` setting. Repo: app. Needs: A4,
   A5, A6.
8. **A8 Analysis section on the call page.** Tests first: the view model's pure parts (state texts, level glyphs,
   the "Only you see this analysis" line) in CoreChecks; the i18n keys of 10.1 and 10.2 in `en.json` and `uk.json`
   together. Then the Swift view; Design reviews it (plan_steps design). Repo: app. Needs: A7.
9. **A9 Analyse again, switcher, delete.** Tests first: CoreChecks for the menu order (team presets first,
   `team_choice` and `person_choice` marking) and the "For me only" label. Then the menu, the run switcher, the
   first-run note `analysis.first_run`, local delete. Repo: app. Needs: A8.
10. **A10 Quality replay.** Tests first: the bench's budget guard and judge harness on two synthetic calls. Then the
    12-call replay of section 9, prompt and wording fixes, the `thin_evidence` threshold (Decision 16 (a)). Release 1
    ships only when the replay meets its bar. Repo: app (`bench/`). Needs: A7 (can run beside A8 and A9).
11. **A11 Release-1 docs.** Tests first: the existing i18n and docs lints on the new sections. Then docs EN/UK for
    the person's analysis, the 0.8.7 principle amendment, CHANGELOG (Unreleased), whatsnew. Repo: app. Needs: A9,
    A10.

### Server task (Decision 14, its own PB task)

12. **S1 Team type and policy.** Tests first: role checks on team type and on the policy, the three levels, the
    consent flag required to raise to `evidence`, the change record (who, when), `evidence_since` set on each raise,
    the policy epoch, the plan entitlement of Decision 13 (a). Then the data and endpoints, and the org project's
    `team_type`. Repo: server. Needs: none.
13. **S2 `/v1/me` analysis block.** Tests first: rules 2 to 4 of 7.4 (one team, same-type teams,
    `org_default_no_team`, `org_default_many_teams`, never the first team) and the block's fields. Then the block.
    Repo: server. Needs: S1.
14. **S3 The `analysis` part, write side.** Tests first: the schema per level, text caps, 409 `analysis_off`,
    `analysis_text_off` and `stale`, server-issued `rev`, tombstones, DELETE answers. Then PUT and DELETE.
    Repo: server. Needs: S1.
15. **S4 Read gate and purges.** Tests first: the read gate per level and privacy, purge within 24 hours on off,
    text strip on lowering to `scores`, delete on `is_private` and with the call, epoch raised on each purge, a "Who
    viewed" entry on a lead's analysis read. Then the gate, the scheduled purge and the view log. Repo: server.
    Needs: S3.
16. **S5 Sales quotes.** Tests first: `quote` dropped on write and on read; after the one-time migration no stored
    `sales` part holds a quote. Then both. Repo: server. Needs: none (can go first).
17. **S6 Overview averages.** Tests first: `/v1/team/overview` averages per person and preset over `scored` runs
    with counts and the unscored count, in name order, read gate honored. Then the overview fields. Repo: server.
    Needs: S2, S4.
18. **S7 Console controls.** Tests first: console role checks (team type: lead for own team, admin, owner, C-level;
    policy: owner, admin, C-level) and that `evidence` needs the ticked confirmation. Then the Teams and Policy
    controls with the texts of 10.3 and the owner's notice of Decision 12 (a) in the console. Repo: server. Needs:
    S1.

### Release 2: the lead's view (app)

19. **A12 Sales part without quotes.** Tests first: the `sales` half of `callAnalysisPayloadPB15` (no `quote` in any
    captured body). Then `SalesScore.teamBody` sends `key`, `score` and `t`; the Team tab Sales card without quotes.
    Repo: app. Needs: none (the server drops quotes anyway after S5). May ship with release 1.
20. **A13 `/v1/me` block in the app.** Tests first: parsing and cache of the block (`policy`, `evidence_since`,
    epoch, team types), offline use of the last values, `regular_fallback` when absent, the Decision 6 (a) default
    switching from the release-1 rule to the block's answer. Then the model and the cache. Repo: app. Needs: A5, S2
    (the contract; a canned answer is enough to start).
21. **A14 Analysis sync body.** Tests first: the `analysis` half of `callAnalysisPayloadPB15` at `off`, `scores` and
    `evidence`, with every non-qualifying case of 6.1 falling back to `scores`, including the stored "notice
    confirmed" state per `evidence_since`; `callAnalysisOldServerPB15`. Then the body builder, the notice-confirmed
    state on the Mac and the part in `CallSyncService`. Repo: app. Needs: A4, A13.
22. **A15 Revocation.** Tests first: `callAnalysisRevokePB15`. Then DELETE, `rev` handling, 409 handling, forgetting
    the hash on an epoch or `is_private` change, the lowering from `evidence`. Repo: app. Needs: A14, S3 (contract).
23. **A16 Evidence notice and "who sees it" lines.** Tests first: CoreChecks that the notice shows until confirmed
    and once per new `evidence_since`, and which 7.3 line shows per level and call. Then the notice on Home and on
    the call page, the lines of 7.3, i18n of 10.1. Repo: app. Needs: A14.
24. **A17 Team tab: calls and the colleague's call page.** Tests first: the calls part of
    `callAnalysisVisibilityPB15` (Decision 3 (a), policy `off`, the evidence detail, "Scores only for this call").
    Then the Score column, chips and the colleague's Analysis section with the evidence detail, i18n of 10.4.
    Design reviews it. Repo: app. Needs: A14, S4.
25. **A18 Team tab: Overview.** Tests first: the overview part of `callAnalysisVisibilityPB15` from a canned
    `/v1/team/overview` (averages with counts, name order, the lead's unsaved sort, no rank number or "top" label,
    "No score"). Then the Overview cards. Design reviews it. Repo: app. Needs: A17, S6.
26. **A19 Settings > Team.** Tests first: CoreChecks for who sees which control (lead, admin, owner, C-level,
    member), the plan entitlement, and that `evidence` cannot be chosen without the ticked confirmation. Then the
    Settings page of 10.3 with the confirmation dialog, the Settings search entry, the owner's Home notice
    `home.analysis_available`. Design reviews it. Repo: app. Needs: A13, S1.
27. **A20 Release-2 docs.** Tests first: the existing i18n and docs lints. Then docs EN/UK for the lead view, the
    PRIVACY.md and PRIVACY.uk.md paragraph of 10.5, roadmap line 37, CHANGELOG (Unreleased), whatsnew. Repo: app.
    Needs: A15 to A19.

Order in short: A1, A2, A6 and S5 first, in parallel; A3 to A11 for release 1; S1 to S7 alongside; then A12 to A20
for release 2. Every app task runs the gate's `steps_for_diff`; every Swift view task has Design in plan_steps.
