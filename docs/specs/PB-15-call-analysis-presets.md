# PB-15: Call analysis against a standard, with team-type presets (B17, D49)

Status: spec only, step 1 of PB-15. No product code, no rules file, no i18n keys until Bohdan answers the decisions
in section 12. Nothing here runs today. Fix round 1: no transcript text on the server at any level (6.1, 6.4), a
revocation contract (6.5), the project's AI permission before route choice (5.4), separate `na` and `not_observed`
in the score (4.1), and a defined source for the call's team (7.4).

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
5. Runs on the user's own AI route; transcript text never goes to the server.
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
5. **Sync to the server is a separate part** (`analysis`), governed by the organization's lead-view policy: `off`
   (the default for every organization until an owner, admin or C-level turns it on) or `scores`. At no level does
   transcript text or analysis text go to the server: the part holds keys, numbers, times and codes only, and the
   PB-113 `sales` part loses its quotes (section 6). Notes, decisions, tasks and the Meeting Sheet sync as today. Turning the policy off,
   making a call private, "for me only" and deleting all remove the server copy by a defined contract (6.5).
6. **The person sees their own analysis first**, on the call page, always in full. The lead sees the team's
   numbers through the Team tab when the organization allows it, and the person sees what their lead can see
   (section 7).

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

The 50% threshold is a first cut, checked in the quality replay (section 9) and part of Decision 16.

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
explanation: 1 to 3 sentences, why this level (in the call's language)
evidence:    [{ quote, t }]  at most 2; quote at most 20 words, t = HH:MM:SS from the transcript
better:      one phrase the person could say instead, in the call's language; empty at level 2 and at "na"
```

The run block: preset key, `preset_source` (7.4), route and model, state (4.1), score when `scored`, a one-line
summary, the top 2 things that went well, the top 2 things to say differently next time (taken from the criteria,
not new claims). Explanation, evidence, better phrase and summary stay on the Mac (6.1).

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
   - `better` is cut to 25 words and removed at level 2 and at `na`; names of people in `better` are replaced by
     roles unless they already occur in the transcript;
   - unknown criterion keys and extra fields are dropped; missing criteria become `not_observed`;
   - the run's state and overall score are computed by the app from the levels and weights (4.1), never read from
     the model.
6. The result is written to `<stem>.analysis.json` and the call page shows it.

### 5.2 Re-analyse

On the call page, **Analyse again with...** opens the six presets (the call's current one marked, with its source).
Choosing one adds a run (preset, `preset_source` = `person_choice` or the team source, time, AI route and model,
results). The page shows the latest run, with a small switcher for the earlier ones (up to 5 kept, oldest dropped).
The run that can be shared with the lead is the latest one whose preset is a team preset of this call (7.4) and that
is not marked "for me only" (7.3). Re-analysis costs one more AI call, is counted against the budget (5.4) and obeys
the same route rules, including the project's AI permission.

### 5.3 Sales keeps its live score

The Sales preset does not replace PB-113. During a Sales call the live tracker still fills `<stem>.sales.json`, and
the scorecard on the call page stays as it is. The Sales preset adds, on top of it, the analysis block: explanation,
evidence and better phrase per criterion, using the same method criteria from `rules/sales.yaml`. If both exist,
the level shown is the analysis's, and the PB-113 level is kept as "tracker said" in the detail (so a person can see
a disagreement). This avoids two competing scores for one call. Decision 4. The quotes of the `sales` part leave the
server copy (6.4).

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
   "call_analysis")` is true, which Decision 7 sets (recommended: refused until the replay passes for a local
   model).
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
ends the run at once with a clear message. Whether the person's own analysis runs after each call by default is
Decision 6 (a setting of the person, on the Mac). It is separate from the organization's lead-view policy (6.1),
which is `off` until switched on.

## 6. Data and privacy

### 6.1 What leaves the Mac, by level

The acceptance line says transcript text never goes to the server. This spec reads it strictly and without an
exception: **no level sends transcript text or analysis text**. Not the quote, and not the explanation, better
phrase or summary either, since each can repeat what was said word for word. The other parts of the call (summary,
decisions, tasks, risks, Meeting Sheet) are the PM's notes and sync exactly as today; this feature does not change
them. The organization's lead-view policy has two levels:

| Level (organization policy) | The server receives in the `analysis` part | The lead sees |
|---|---|---|
| **off** (the default for new and existing organizations, Decision 12) | nothing; a copy already there is removed (6.5) | nothing; the person still has their own analysis |
| **scores** (the setting an owner, admin or C-level turns on) | run id and `rev`, preset key, `preset_source` code, run time, state (`scored`, `too_short`, `thin_evidence`, `no_applicable`), score, per criterion: key, level (`0`, `1`, `2`, `na`, `not_observed`), the times of the evidence, the code (`no_evidence`, `na_not_allowed`) | numbers and the criterion names from the preset file; the overview and trends; no quote, no explanation, no better phrase |

Never in the part at any level: quotes, explanations, better phrases, summaries, names, hard flags (section 8). The
server checks it too: the `analysis` part has a fixed schema of keys, numbers, enums and times, and the server
refuses a string field outside its enums (server test, section 9).

A lead who wants to coach from evidence asks the person, who opens the call with them. If Bohdan wants evidence text
on the server for the lead, that is a change to acceptance line 5, not a policy level (Decision 1).

The transcript itself, audio and tips never go to the server at any level, as today.

### 6.2 Where text lives

- On the Mac: `<stem>.analysis.json` next to the call, readable by the person only. Included in the call's normal
  local lifecycle (deleted with the call; deleted by Settings > Data erase).
- The prompt and answer go only to the user's own AI provider allowed for the project (5.4), under the same
  disclosure line as the tip judge: "sends the transcript to your own AI" in Settings > AI and in the first-run note
  of this feature.
- On the server: the `analysis` part of the call (numbers and codes only), stored with the call and removed with it
  or by the contract in 6.5; follows the call's organization and moves with "Move a project".
- Never to Pacenote's author (Help improve Pacenote): the usage log gets only event names and counts
  (`call_analysis_run`, preset key, ok or failed code), no scores.

### 6.3 Private calls

A private call is analyzed for the person only. Nothing about it is synced, and the lead sees the usual "Private
call" row. A call made private after its analysis was synced loses its server copy (6.5). The person can also mark
one analysis "for me only" (7.3).

### 6.4 The Sales part carries quotes today

PB-113's `sales` part sends `quote` (at most 20 words) per criterion (`SalesScore.teamBody`, `CallSyncService.swift`
line 577). It is a separate part from `analysis`, so keeping text out of `analysis` alone would still leave
transcript text on the server for every Sales call. This spec changes it in P3: `teamBody` sends `key`, `score` and
`t` per criterion and no `quote`; the body's hash changes, so the next sync of each Sales call overwrites the server
copy that held quotes; the server drops the field on write and on read for older apps that still send it, and a one-time server migration removes `quote`
from every stored `sales` part, so calls that never sync again are cleaned too. The Team
tab's Sales card then shows times without quotes; the person's own Sales card on the Mac keeps them. Decision 15
(recommended: strip for all Sales calls, whether call analysis is on or not, since it is the same acceptance line).

### 6.5 Revocation contract

Skipping a part is not removal: today a part not sent keeps its old server copy (section 2). So the `analysis` part
has an explicit lifecycle on both sides.

On the Mac (sync, P3):

- The shareable body of a call is the latest team-preset run not marked "for me only", while the call is not
  private and the organization's policy (read through `/v1/me`, 7.4) is `scores`. Otherwise the body is "none".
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
  `scores`, the call is not private, and the reader may see the call by `visibleTo`. A change of policy or of privacy
  takes effect on the next read, with no app involved.
- **Write gate.** A PUT is refused with 409 `analysis_off` when the policy is `off` or the call is private; the app
  marks the part as handled and does not retry until the policy or the call changes.
- **Policy turned off.** The server stops serving at once (read gate) and deletes the stored `analysis` parts of the
  organization within 24 hours. Turning it on again does not bring them back; the next sync of each call sends them
  anew.
- **Call made private.** When `is_private` becomes true, the server deletes the call's `analysis` part itself, so a
  person whose Mac is offline is still covered.
- **Tombstone.** A DELETE leaves a tombstone that holds the server's `rev`. A later PUT with an older base is
  refused with 409 `stale`, so an older run from a second Mac or an app restored from a backup cannot bring a
  removed analysis back. A PUT based on the tombstone's `rev`, with a run made after the delete, is accepted.
- **Policy epoch.** Every policy change and every server-side purge raises the organization's analysis epoch,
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
(Enterprise), according to `visibleTo` on each call. Admin and owner see what the console already lets them see;
Decision 3 asks whether admin and owner should see analyses at all or only configure presets (recommended: only
configure, since an owner who is also a seller is a team member of their own team and sees nothing more by role).

In the Team tab, only at the `scores` level: a column **Score** and a call-row chip ("Support 78%"); on the
colleague's call page an **Analysis** section with the overall score (or the state when there is none) and the
criteria as bars with names and levels only; **Overview** gets "Analysis score by person and week" and "Most often
missed" (per criterion, the count of level 0, with `not_observed` counted apart as "Not observed"), which is the
lead's actual coaching signal. At `off` the Team tab has no analysis columns.

The lead's page is read-only and never shows a "grade" word or a rank of people. No leaderboard (Decision 5).

### 7.3 Transparency and control for the person

- The Analysis section says one line of who else sees it, in the same style as today's "Visible to your team lead":
  "Your team lead sees the score and the criteria, never quotes or explanations" or "Only you see this analysis".
- **Who viewed my calls** gets a line when a lead opens the analysis of a call, the same as opening the call.
- **For me only** on a run hides it from the lead (the person tries a preset for themselves without exposing it).
  The lead sees the previous shared run or nothing; a run already shared is removed from the server (6.5). Decision
  2 asks whether to allow this (recommended: yes, for re-analyses with a preset that is not a team preset of the
  call; the team's own preset run is always shared at the policy level, since hiding the standard's result defeats
  it).
- A person can delete an analysis on their Mac and from the server ("Delete for everyone" pattern from the Tracker,
  carried out by the DELETE of 6.5).

### 7.4 Who chooses the preset, and the call's team

A team lead for their team, an admin, owner or C-level for the whole organization and for any team. The setting is
**team type** on a team, with an organization default (initially Regular). An organization project may override it
(Decision 8). These are organization data and live on the server.

**Where the call's team comes from.** The Mac does not know which teams a member belongs to (section 2), and a local
project has no team. So the server resolves it for the person: `/v1/me` per organization gains an `analysis` block
with `policy` (`off` or `scores`), the organization default preset and the person's resolved preset with its source.
The block also lists the team types of all the person's teams (for **Analyse again with...**), the team type of
each organization project (the `project` rule below; the org project gets a `team_type` field on the server) and the
policy epoch (6.5). The app caches it with the rest of `/v1/me`, so an offline Mac uses the last known values. The call belongs to the
organization its sync goes to (the project's `homeOrg`, else the default organization).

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

- The score belongs to the call and the standard, not to the person. No cross-person ranking, no "best seller", no
  single "person score" over many calls on any screen. Trends are per person for the person and per team for the
  lead (the average of calls), as the Sales overview does today.
- Live tips never change: no scoring, no grading of the person during a call.
- The feature is a team setting that the person is told about at sign-up to a team and at the first analysis; the
  lead's view is off for every organization until an owner, admin or C-level turns it on.
- Hard flags (for example an unlawful interview question) are shown to the person only, as a note on that criterion,
  never scored, never synced and never auto-reported. Decision 9.
- Docs and the privacy page (PRIVACY.md / PRIVACY.uk.md) get one sentence stating the change and its limits. The
  principle text in 0.8.7's section is amended: "never score people" becomes "tips never score people; the call
  analysis scores a call against a standard, only where the team turns it on".

## 9. Tests that will prove it

All pure logic unless noted; no model call in CI; no browser, no app launch (L33, L38).

| Test | Proves | Where |
|---|---|---|
| `callAnalysisPresetsPB15` | `rules/call-analysis.yaml` is valid: six presets, unique keys, weights 1 to 3, `na_allowed` with a stated condition where set, EN and UK for every name, test and phrase, no em dash, no long sentences over the cap, Sales preset references existing `sales.yaml` methods | CoreChecks + pytest on the rules file |
| `callAnalysisScorePB15` (table `Fixtures/call_analysis_score_cases.json`) | state and score from levels and weights, with the four worked examples of 4.1 as rows: 50%; one confirmed criterion and six `not_observed` gives `thin_evidence` with no score (not 100%, not 21%); all `na` gives `no_applicable` with no division; 93%. Also: `not_observed` counts 0 in the denominator, `na` is out of it, the 50% edge exactly, `too_short`, rounding; same result in Swift and Python | CoreChecks + `spikes/m0/tests/test_call_analysis_pb15.py` |
| `callAnalysisEvidencePB15` | a quote found with different case or spacing anchors to the right time; an invented quote is dropped; a level 1 or 2 without a quote becomes `not_observed` / `no_evidence`; level 0 may stand; `na` on a criterion without `na_allowed` becomes `not_observed` / `na_not_allowed`; `better` cut to 25 words and empty at level 2 and `na`; extra and unknown keys dropped | CoreChecks on a fixture transcript and canned model answers |
| `callAnalysisMalformedPB15` | invalid JSON retried once, then `failed` with a code and no file written; a partial answer never shown | CoreChecks |
| `callAnalysisRoutePB15` | with a stub route set: the job uses only the After the call AI and the user's switching order; no AI connected gives the "Connect an AI" state and no request. **With a cloud AI connected and `apiAllowed = false`**: no cloud request for the automatic run and for a re-analysis, also when automatic switching would fall to a cloud AI; with a local route allowed it is used; with none allowed the "keeps call text on this Mac" state shows and the stub records zero requests | CoreChecks with a stub route |
| `callAnalysisRerunPB15` | a rerun adds a run, keeps up to 5, records `preset_source`; the latest shareable run is what sync takes; "for me only" is not shareable | CoreChecks |
| `callAnalysisPayloadPB15` | **the test that proves the privacy line.** A stub transport captures every body the sync actually PUTs for a call, all parts, at policy `off` and `scores`, for a Regular call and a Sales-preset call with a PB-113 scorecard. In the `analysis` and `sales` bodies every string is checked: only keys, enums, codes, ids and times; no 3-word run of the fixture transcript; no `quote`. `off` sends no `analysis` PUT. Every other part (summary, decisions, tasks, risks, sheet, assets) is byte-identical with and without an `.analysis.json` next to the call, so the analysis never leaks into them | CoreChecks |
| `callAnalysisRevokePB15` | from a synced `scores` state, each of these sends one DELETE with the stored server `rev` as base and then nothing more: policy switched to `off`, call made private, the shared run marked "for me only", the analysis deleted; 404, 405 and 410 on DELETE count as done; a 409 `analysis_off` or `stale` is handled without a retry loop. A changed policy epoch or `is_private` clears the hash, so after off and on again the part is sent anew; an unchanged epoch sends nothing | CoreChecks |
| `callAnalysisVisibilityPB15` | the lead sees only people they lead or the whole org for C-level; private calls absent; policy `off` hides it from the lead; the person always sees their own | CoreChecks on `TeamCalls` logic |
| `callAnalysisTeamTypePB15` | the app's side of 7.4: an org project with a team type wins; the server's resolved preset and source are taken as given, including **`org_default_no_team`** and **`org_default_many_teams`** from a canned `/v1/me`; personal space uses the person's choice; an organization call with no `analysis` block gives Regular with `regular_fallback`; "Analyse again" lists the person's team presets first and marks them `team_choice` | CoreChecks |
| `callAnalysisOldServerPB15` | a server without the `analysis` part (404 or 405) skips it and the rest syncs, like PB-113 | CoreChecks |
| Quality replay (not in CI; part of the gate's cost-guarded replay, like CQ) | 12 recorded or synthetic calls, 2 per preset, scored by the model and checked by two judges against a human-written key: agreement of levels within one step on at least 80% of criteria, `na` used only where the key allows it, no invented quotes, the better phrase is usable in at least 70%; the share of `thin_evidence` runs reported, to set the 50% threshold | `bench/` with a budget guard, run once before release |
| i18n + docs lint | every new key in `en.json` and `uk.json`, docs EN and UK synchronous, CHANGELOG (Unreleased), no long dashes, American names in examples (Mike, Emily) | existing lints |
| Server tests (server repo) | policy levels and the read gate; the write gate (409 `analysis_off` when off or private); deletion of the organization's parts when the policy turns off; deletion on `is_private`; tombstone and 409 `stale` for a PUT with a lower or equal `rev`, accepted with a higher one; a string field outside the schema refused; `quote` dropped from `sales`; role checks on team type (lead for own team, admin, owner, C-level; member not); **resolution of rules 2 to 4 of 7.4: one team, several teams with one type, no team gives `org_default_no_team`, several teams with different types gives `org_default_many_teams` and never the first team**; the policy epoch rising on every policy change and purge; server-issued `rev`; one-time removal of stored `sales` quotes; deletion with the call | server repo, same task family |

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
| `analysis.sees_none` | Only you see this analysis. | Цей аналіз бачите лише ви. |
| `analysis.source.project` | Set for this project | Задано для цього проєкту |
| `analysis.source.team` | Your team's standard | Стандарт вашої команди |
| `analysis.source.no_team` | Organization default: you are not in a team | Типово для організації: ви не в команді |
| `analysis.source.many_teams` | Organization default: your teams use different standards | Типово для організації: ваші команди мають різні стандарти |
| `analysis.source.personal` | Your choice | Ваш вибір |
| `analysis.running` | Analyzing the call on your AI... | Аналізую дзвінок на вашому AI... |
| `analysis.failed` | The analysis did not finish. Your AI said: {why}. | Аналіз не завершився. Ваш AI відповів: {why}. |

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
admin and C-level only. A short note under it: "The analysis runs on each person's own AI. The transcript never goes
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
| `team.lead_view_note` | Only numbers and criterion names are sent to Pacenote. Quotes and explanations stay on each person's Mac. Turning this off removes them from Pacenote. | До Pacenote надсилаються лише числа і назви критеріїв. Цитати і пояснення лишаються на Mac кожної людини. Вимкнення видаляє їх із Pacenote. |
| `team.privacy_note` | The analysis runs on each person's own AI. The transcript never goes to Pacenote. | Аналіз іде на власному AI кожної людини. Транскрипт ніколи не йде до Pacenote. |
| `team.only_leads` | Only team leads, admins, owners and C-level can change this. | Змінювати це можуть лише керівники команд, адміни, власники і C-level. |

### 10.4 Team tab

Shown only at the `scores` level; at `off` the Team tab has no analysis columns or rows. The colleague's call page
shows bars and levels without any text from the call.

| Key (draft) | EN | UK |
|---|---|---|
| `teamtab.analysis.score` | Score | Оцінка |
| `teamtab.analysis.chip` | {preset} {n}% | {preset} {n}% |
| `teamtab.analysis.no_score` | No score | Без оцінки |
| `teamtab.overview.analysis_by_week` | Analysis score by person and week | Оцінка аналізу за людиною і тижнем |
| `teamtab.overview.most_missed` | Most often missed | Найчастіше пропущено |
| `teamtab.overview.not_observed` | Not observed | Не помічено |

### 10.5 Docs

`docs/en/live-tips.md` and `docs/uk/live-tips.md`: a new section after the Sales scorecard section and "Who sees a
call" and Team tab amendments (including that the Team tab's Sales card no longer shows quotes); roadmap line 37
moves from "planned" to the version; `PRIVACY.md` and `PRIVACY.uk.md` get the sentence from section 8 and the line
"no transcript text and no text of the call analysis reaches Pacenote's server, including the Sales
scorecard"; CHANGELOG (Unreleased) one entry;
`rules/whatsnew.yaml` one note. All EN and UK together.

## 11. Phases, effort, risks

### 11.1 Phases

| Phase | Content | Needs |
|---|---|---|
| **P0 Rules and core** | `rules/call-analysis.yaml` (six presets, EN and UK, `na_allowed`), `CallAnalysis.swift` in `LiveTipsCore` (schema, state and score, evidence validator, preset resolution), Python mirror, tests presets, score, evidence, malformed, rerun, team type | no server |
| **P1 Local analysis and call page** | the `call_analysis` job on the own AI route with the `apiAllowed` gate, budget guard, **Analysis** section, re-analyse, "for me only", i18n, route test | P0 |
| **P2 Quality replay** | 12-call replay with two judges against a key, adjust prompts, criteria wording and the `thin_evidence` threshold until the bar in section 9 is met | P1; go/no-go for releasing P3 |
| **P3 Server, policy, lead view** | `analysis` part with `rev`, DELETE and the server contract of 6.5, `/v1/me` `analysis` block, org policy, team type on a team, role checks, `sales` without quotes, Team tab columns and overview, "Who viewed" line (server repo task plus app), payload and revoke tests | server work, PB task of its own |
| **P4 Settings > Team and console** | the Team settings page, console controls, Settings search entry | P3 |
| **P5 Docs and release** | docs EN/UK, privacy sentence, CHANGELOG, whatsnew | all |

P0 to P2 are useful alone (the person sees their own analysis on a team-less Mac) and carry no server risk; they can
ship first as a "personal" release if Bohdan prefers (Decision 10). In P0 to P2 a call in an organization without
the server's `/v1/me` block resolves to Regular (7.4, rule 6), and the person may re-analyse with any preset. P3 and P4 depend on a server release and must keep working with an older server (the
part is skipped on 404 or 405).

Rough size: P0 and P1 are the bulk of app work (similar to PB-113 plus the AI job of PB-92); P3 is comparable to the
Team tab's sales part plus the revocation contract; P2 is mostly prompt work and a bench.

### 11.2 Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| The model invents quotes or praise | A scorecard that is confidently wrong is worse than none | Evidence validator (5.1 step 5), no score above `not_observed` without a found quote, `thin_evidence` instead of a score, replay with a judge against a key |
| The model marks criteria N/A to look better | `na` leaves the denominator | `na` only where the preset allows it with a condition; replay checks `na` against the key |
| People feel watched and stop using Pacenote | The 0.8.7 principle existed for a reason | Lead view `off` until turned on, numbers only even then, the person always sees first and sees what the lead sees, "Who viewed" shows analysis opens, no ranking |
| Transcript text reaching the server | Acceptance line 5 | No text at any level (6.1); `sales` quotes removed (6.4); a payload test over every captured body (section 9); the server refuses string fields outside the schema |
| A removed analysis stays on or comes back to the server | Turning off, privatizing or deleting must actually remove | Revocation contract with read gate, write gate, server-side deletion on policy off and on private, tombstones with `rev` (6.5) |
| Call text sent to a cloud AI for a project that forbids it | `apiAllowed = false` means local only | The permission is checked before route choice for both automatic runs and re-analyses; explicit state, zero requests (5.4) |
| Cost surprise on the user's AI | Each analysis and each re-analysis is a long prompt | Character cap, monthly cap, shown estimate before a re-analysis, the person's default in Decision 6 |
| Preset criteria feel wrong for a real team | Six fixed presets cannot fit everyone | Criteria are data, so wording can change without code; later a team can edit weights (out of scope here, Decision 11) |
| The wrong preset for a person in several teams | The Mac cannot see membership | Server resolves it with a fixed order and a stated source (7.4); the call page shows why; team presets listed first in re-analysis |
| Two scores for a Sales call | PB-113 tracker and the analysis may disagree | Analysis wins in the headline, "tracker said" shown in the detail (5.3) |
| Subjective criteria (tone, empathy) | Unstable results across runs | Behavior-based tests in the file, level 1 default on ambiguity, replay measures run-to-run stability (same call twice, levels within one step) |
| Weak local models | A small local model will score badly, and projects with the AI permission off depend on one | Refuse a local route unless the replay passes for it; such projects show the explicit "keeps call text on this Mac" state meanwhile |
| Older servers and apps | The lead's app and the server may lag the person's app | Part skipped on 404 or 405; the Team tab shows "needs a newer server" like PB-113; the server drops `sales` quotes from older apps |
| Legal and works-council issues for scoring employees' calls in some countries | Employer scoring of staff is regulated (for example in the EU) | Lead view `off` for every organization until an owner, admin or C-level turns it on (Decision 12); docs say it is the employer's responsibility; privacy text states the purpose; Decision 9 for hard flags |

### 11.3 Out of scope

Real-time scoring in a call; ranking or a leaderboard; a score of the other side; editing presets or weights by a
team; a custom preset; scoring from a transcript the person did not record; HR use of the score (no export, no API);
a numeric "person score" across calls; changes to the live tips; transcript or analysis text on the server.

## 12. Decisions for Bohdan (each with a recommendation)

1. **What may reach the server for the lead's view.** (a) Keys, levels, scores, times and codes only, no transcript
   or analysis text at any level (policy `off` / `scores`); (b) also explanations, quotes and better phrases as an organization
   choice, which needs acceptance line 5 changed first. **Recommend (a),** as this spec is written: the line holds
   without exception, and a lead coaches from the criteria with the person, who opens the call with them.
2. **"For me only" on a re-analysis.** (a) Allowed for any re-analysis; (b) allowed only for a preset that is not a
   team preset of the call; (c) not allowed. **Recommend (b):** the person can experiment without exposure, the
   team's own standard stays visible to the lead at the policy level.
3. **Do admin and owner see analyses, or only configure?** (a) Only configure presets and policy, see analyses only
   as team lead or C-level; (b) always see. **Recommend (a):** role by function, fewer people looking at employees'
   calls.
4. **Sales: one score or two.** (a) Analysis replaces the tracker's level in the headline, the tracker's shown as
   "tracker said"; (b) keep PB-113 only and add explanations to it; (c) both side by side. **Recommend (a).**
5. **A cross-team ranking or leaderboard.** (a) Never; (b) lead sees per-person average of calls. **Recommend (a)
   for the first release;** per-person trends stay per week as in the Sales overview, with no order by score.
6. **The person's own analysis after each call, by default** (on the Mac; it does not decide what the lead sees,
   which is Decision 12). (a) On for people whose organization has a team type set, off in a personal space until
   the person turns it on; (b) off for everyone until switched on; (c) on for everyone. **Recommend (a),** with a
   first-run note and the cost line shown once.
7. **The `local` route (Ollama models on this Mac, `AIChain.allowed("local", job: "call_analysis")`) for analysis.** (a) Allowed; (b) refused until the replay shows quality; (c)
   refused always. **Recommend (b).** Consequence: projects with the AI permission off get no analysis until a
   local model passes, and the call page says so (5.4).
8. **Where the preset is set.** (a) Team type, with an organization default; (b) plus an override on an organization
   project; (c) per person. **Recommend (b),** since one team often runs both internal and client calls; the server
   resolves the call's preset in the order of 7.4 and the call page shows which standard applied and why.
9. **Hard flags (an unlawful interview question, an abusive tone).** (a) Shown to the person only, never scored or
   synced; (b) also counted for the lead; (c) not offered in the first release. **Recommend (a),** with the
   Recruiting flag as a text note and nothing to the lead until legal advice says otherwise.
10. **Ship in two steps.** (a) P0 to P2 first as a release where only the person sees their analysis, lead view in a
    second release after the server work; (b) all together. **Recommend (a):** the person-side is safe to ship and
    gives real feedback on the quality bar before anything reaches a lead.
11. **Editing the presets by a team.** (a) Not in this feature, presets are ours; (b) teams may change weights;
    (c) teams may add criteria. **Recommend (a),** revisit after real use.
12. **The lead-view policy at release, for new and existing organizations.** (a) `off` until an owner, admin or
    C-level switches it to `scores`; (b) `scores` automatically. **Recommend (a):** a change to what a lead sees
    should be a conscious act, and the owner gets a Home notice ("Call analysis is available. Set it up").
13. **Pricing and plan.** (a) The person's analysis in every plan, the lead view in plans with the Team tab; (b) the
    whole feature in the team plans only. **Recommend (a),** since the own-AI cost is the person's and the lead view
    is the team feature that already has an entitlement.
14. **Server work as a separate task.** The server repo needs team type, the policy, the `/v1/me` `analysis` block,
    the `analysis` part with the contract of 6.5 and `sales` without quotes. **Recommend** opening it as its own PB
    task under this feature once Q1, Q12 and Q15 are answered, so the app work in P0 to P2 is not blocked by it.
15. **Quotes in the PB-113 `sales` part.** (a) Remove them from the server copy for all Sales calls (the Team tab's
    Sales card shows times without quotes; the person keeps them on the Mac); (b) remove them only for organizations
    with call analysis on; (c) keep them. **Recommend (a):** it is the same acceptance line, and (b) or (c) leave
    transcript text on the server.
16. **When a run gets no score for thin evidence.** (a) Under 50% of the applicable weight observed, tuned by the
    replay; (b) a fixed minimum count of observed criteria; (c) always show a score. **Recommend (a):** (c) lets one
    confirmed criterion read as a strong or a weak call depending on the rule, and (b) ignores weights.

Once these are answered I split this into subtasks under the feature (P0 and P1 first), with the tests of section 9
written before the code, as the process asks.
