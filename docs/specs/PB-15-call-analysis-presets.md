# PB-15: Call analysis against a standard, with team-type presets (B17, D49)

Status: spec only, step 1 of PB-15. No product code, no rules file, no i18n keys until Bohdan answers the decisions
in section 12. Nothing here runs today.

Read for this note: `app/Sources/LiveTipsCore/SalesScore.swift` (PB-113 scorecard), `CallSyncCore.swift` and
`LiveTips/CallSyncService.swift` (the sales part of the sync), `TeamCalls.swift` and `LiveTips/TeamTab.swift` (the
lead's view), `PacenoteServer.swift` (`visibleTo`), `Entitlements.swift` (`org_policy` module, analytics policy),
`AIRouteAdapter.swift` and `QualityJudge.swift` (jobs that run on the user's own AI), `rules/sales.yaml`,
`docs/en/live-tips.md` (sections on Sales scoring, Team tab, Who sees a call, Who viewed my calls, Setting up an
organization, Console tab), `docs/en/roadmap.md` line 37, `docs/specs/PB-90-cq1-call-quality.md` for the spec style.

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
| Sync of the score | `SalesScore.teamBody` goes as the `sales` part of the call sync: scores, quotes of at most 20 words, times, plan vs fact, risk kinds; never names, never "what is known". A server without the part answers 404 or 405 and the part is skipped. | `CallSyncCore.salesBody`, `CallSyncService` |
| Lead view | Team tab (team lead; C-level on Enterprise): list of colleagues' calls, read-only call page, Overview by person and week, **Sales calls: plan vs fact by rep**. Private calls show person, date, length only. "Who viewed my calls" logs openings, the overview (once a day) and searches. | `TeamTab.swift`, `TeamCalls.swift`, docs 14.1z-series |
| Visibility | `visibleTo` of a call: `team_lead` and/or `c_level`. A lead sees notes, decisions, tasks, Meeting Sheet; never the transcript, audio or tips. | `PacenoteServer.swift` |
| Roles | owner, admin, C-level, team lead, member. Console tab for the first four. Wizard step 5 sets organization policy (private calls, sharing sheets with managers). | docs "Setting up an organization", "Console tab" |
| Org policy pattern | Server-side modules and policies (`org_policy`: off, basic, full; analytics policy `on` or `member_choice`) read through entitlements; a policy of the organization wins over the plan. | `Entitlements.swift` |
| Own-AI jobs | A job runs on the route the user chose in Settings > AI, with automatic switching only in the order the user set; the judge of tip quality sends transcript text only to the After the call AI, with budget guards and a monthly cap. | `AIRouteAdapter.swift`, `AIChain.swift`, `QualityJudge.swift`, `quality.yaml` |
| Team types | None. No "preset", no "team type" in code, rules or i18n. A team has a name and a lead only. Settings has no Team page: organization settings live in Settings > Account and the console. | grep, 2026-12-03 |
| Roadmap | One line: "Call analysis against a standard. Presets by team type ... a score after the call and an overview for team leads." | `docs/en/roadmap.md:37` |

What this means for the design: the scorecard pattern, the "criteria as data" pattern, the own-AI job pattern, the
sync-a-part pattern and the lead's Team tab all exist. The new pieces are the preset data, the AI analysis that
fills a scorecard for any preset, the evidence-checking step, the policy for who sees what, and a team-type
setting. Sales keeps its live-tracker score as is (section 5.3).

## 3. Design in short

1. **Presets are data**: `rules/call-analysis.yaml`, six presets, each a list of criteria with a name, what good
   looks like (the standard), what counts as evidence, and a weight. EN and UK in the file, like `rules/sales.yaml`.
2. **One analysis per call and preset**, run on the user's own After the call AI after the call (or on demand). The
   input is the transcript of that call and the preset; the output is validated JSON: a score and, per criterion, a
   level, an explanation, evidence (quote and time) and a better phrase.
3. **Evidence is checked on the Mac.** A quote that is not found in the transcript is dropped, and a criterion
   without found evidence cannot score above "not observed". The time comes from the transcript line, not from the
   model.
4. **Results live next to the call** as `<stem>.analysis.json` (one file, up to 5 runs, latest first). Re-analysis
   adds a run; it never overwrites an older one silently.
5. **Sync to the server is a separate part** (`analysis`), governed by the organization's policy level. By default
   the server gets numbers and codes only, no text of the call (section 6).
6. **The person sees their own analysis first**, on the call page. The lead sees the team's through the Team tab, at
   the level the organization allows, and the person can see what their lead can see (section 7).

## 4. Presets

### 4.1 Scale and overall score

Per criterion: 0 not met, 1 partly, 2 met, or N/A (the preset's rule says it did not apply to this call, or the
person skipped it). This is the same scale as PB-113 so a Sales call reads the same everywhere. Overall score =
weighted points / (2 x weighted applicable criteria), rounded to a whole percent. N/A never counts as a miss.
Weights are 1, 2 or 3 in the preset file, so a preset says what matters most. A call too short or with too little of
the person's own speech (under 3 minutes or under 10 lines of the person) is "Too little to judge", with no score
(a number from a thin call would be noise).

Whose performance: the analysis is of the person who recorded the call (the "me" speaker), against the standard. The
other side's words are evidence, never judged.

### 4.2 The six presets (first cut of the criteria, final wording in the rules file after Bohdan's OK)

| Preset | For | Criteria (weight) |
|---|---|---|
| **Regular** | Any call, the default | Clear goal at the start (2); Agenda or structure kept (1); Everyone heard, no long monologues (2); Decisions stated out loud (3); Tasks with an owner and a date (3); Open questions parked, not dropped (1); Closing recap and next step (2) |
| **Sales** | Selling calls | The method's own criteria (BANT, SPICED, MEDDPICC and so on, from `rules/sales.yaml`) (3 each); Pain and value in the client's words (3); Objections answered (3); Talk share and listening (2); Next step with a date and an owner (3) |
| **Project and Product** | Stand-ups, planning, demos, stakeholder syncs | Status against plan stated (2); Blockers named with an owner (3); Scope or priority decisions explicit (3); Risks and dependencies surfaced (2); Estimates or dates committed and challenged (2); Stakeholder questions answered (2); Next step and owner (3) |
| **Customer success / Account management** | Check-ins, QBRs, renewals | Customer's goals restated (3); Value delivered shown with evidence (3); Health signals asked about (usage, people, budget) (2); Risks and complaints acknowledged (3); Expansion or renewal opened (2); Commitments to the customer written down (3); Next touchpoint dated (2) |
| **Recruiting** | Screens and interviews, from the interviewer's side | Role and process explained (1); Questions tied to the role's requirements (3); Follow-ups on thin answers (3); Candidate talks most of the call (2); Evidence for each requirement captured (3); Candidate's questions answered honestly (2); Next step and timeline given (2); No questions that are unlawful or off-topic (3, a hard flag, section 8) |
| **Support** | Customer problem calls | Problem restated and confirmed (3); Right clarifying questions (2); Empathy and tone (2); Cause or workaround given clearly (3); Customer confirmed it works or the next step (3); Expectations on time set (2); Escalation or follow-up recorded (2) |

Tone and empathy criteria are the most subjective ones: each has a stated test in the file ("the person
acknowledged the problem in their own words before explaining") so the model checks a behavior, not a feeling.

### 4.3 Per criterion output

```
criterion:   key of the preset's criterion
level:       0 | 1 | 2 | null (N/A or not observed)
explanation: 1 to 3 sentences, why this level (in the call's language)
evidence:    [{ quote, t }]  at most 2; quote at most 20 words, t = HH:MM:SS from the transcript
better:      one phrase the person could say instead, in the call's language; empty at level 2
```

The overall block: score, a one-line summary, the top 2 things that went well, the top 2 things to say differently
next time (taken from the criteria, not new claims).

## 5. How the analysis runs

### 5.1 Pipeline

1. After the call notes are written, if the call is long enough and not too short in the person's speech, the app
   queues one analysis job. Trigger is the same moment as after-call notes; it never blocks them.
2. The job reads the transcript and the preset, builds one prompt (preset criteria with their tests, the transcript
   with line times, the language of the call), and sends it to the user's After the call AI (section 5.4).
3. The answer must be JSON that matches the schema. A malformed answer is retried once, then the run is `failed`
   with a code; nothing partial is shown.
4. **Validation on the Mac** (pure logic, in `LiveTipsCore`, mirrored in Python like the Sales rule):
   - every quote is searched in the transcript after normalizing case, spaces and punctuation; a match anchors the
     time to that line; no match drops the quote;
   - a criterion scored 1 or 2 with no found quote is lowered to "not observed" (null) with the reason code
     `no_evidence`; a level 0 may stand without a quote (absence is the evidence) but says so;
   - `better` is cut to 25 words and removed at level 2; names of people in `better` are replaced by roles unless
     they already occur in the transcript;
   - unknown criterion keys and extra fields are dropped; missing criteria become "not observed";
   - the overall score is computed by the app from the levels and weights, never read from the model.
5. The result is written to `<stem>.analysis.json` and the call page shows it.

### 5.2 Re-analyse

On the call page, **Analyse again with...** opens the six presets (the call's current one marked). Choosing one
adds a run (preset, time, AI route and model, results). The page shows the latest run, with a small switcher for
the earlier ones (up to 5 kept, oldest dropped). The run that the lead sees is the latest one that is not marked
"for me only" (section 7.3). Re-analysis costs one more AI call and is counted against the budget (5.4).

### 5.3 Sales keeps its live score

The Sales preset does not replace PB-113. During a Sales call the live tracker still fills `<stem>.sales.json`, and
the scorecard on the call page stays as it is. The Sales preset adds, on top of it, the analysis block: explanation,
evidence and better phrase per criterion, using the same method criteria from `rules/sales.yaml`. If both exist,
the level shown is the analysis's, and the PB-113 level is kept as "tracker said" in the detail (so a person can see
a disagreement). This avoids two competing scores for one call. Decision 4.

### 5.4 Own AI route and cost

The job is named `call_analysis` in `AIRouteAdapter.job`, so it follows the user's After the call AI and the order
of automatic switching they set; no other AI is used and Pacenote's server is never a model route. If no AI is
connected the call page says "Connect an AI to analyze this call" and nothing is sent anywhere. A local model
(Ollama) is allowed only if the user's After the call AI is local; its quality is checked in the replay (section 9)
and, if too weak, the job refuses a local route with a clear message (Decision 7).

Cost guard in the style of `quality.yaml`: a call longer than the window the model handles is analyzed on its most
informative stretches (start, end, and the lines around each decision or task already found), at most about 24,000
characters like the tip judge; a monthly spend cap for the job shown in Settings > AI; a rejected key or no credit
ends the run at once with a clear message. Default on for people on a team preset, off for personal Regular until
they switch it on (Decision 6).

## 6. Data and privacy

### 6.1 What leaves the Mac, by level

The acceptance line says transcript text never goes to the server. The scorecard of PB-113 already sends quotes of
at most 20 words, and the docs admit "it may still hold a name". For this feature the strict reading is the default:

| Level (organization policy) | The server receives | The lead sees |
|---|---|---|
| **off** | nothing | nothing; the person still has their own analysis |
| **scores** (recommended default) | preset, run time, overall score, per criterion key and level (0, 1, 2, null), the timestamp of the evidence, the codes (`no_evidence`, `too_short`) | numbers and the criterion names; the overview and trends; no quote, no explanation, no better phrase |
| **full** | the above plus explanation, quote (at most 20 words) and better phrase | the whole analysis; the quote is a short excerpt of what was said, the same exposure as PB-113 today |

At the `scores` level no text derived from the transcript goes to the server at all, which meets the line without
exception. At `full`, the quote is transcript text by nature, so `full` is a deliberate, named, organization-level
choice with a warning in the console and in "Who sees a call", and it is Decision 1.

The transcript itself, audio and tips never go to the server at any level, as today.

### 6.2 Where text lives

- On the Mac: `<stem>.analysis.json` next to the call, readable by the person only. Included in the call's normal
  local lifecycle (deleted with the call; deleted by Settings > Data erase).
- The prompt and answer go only to the user's own AI provider, under the same disclosure line as the tip judge:
  "sends the transcript to your own AI" in Settings > AI and in the first-run note of this feature.
- On the server: the `analysis` part of the call, stored with the call and removed with it; follows the call's
  organization and moves with "Move a project".
- Never to Pacenote's author (Help improve Pacenote): the usage log gets only event names and counts
  (`call_analysis_run`, preset key, ok or failed code), no scores.

### 6.3 Private calls

A private call is analyzed for the person only. Nothing about it is synced, and the lead sees the usual "Private
call" row. The person can also mark one analysis "for me only" (section 7.3).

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

In the Team tab, per policy level:

- `scores`: a column **Score** and a call-row chip ("Support 78%"); on the colleague's call page an **Analysis**
  section with the overall score and the criteria as bars with names and levels only; **Overview** gets "Analysis
  score by person and week" and "Criteria most often missed in the team" (a count of level 0 per criterion), which is
  the lead's actual coaching signal.
- `full`: the same plus explanations, quotes and better phrases on the colleague's call page.

The lead's page is read-only and never shows a "grade" word or a rank of people. No leaderboard (Decision 5).

### 7.3 Transparency and control for the person

- The Analysis section says one line of who else sees it, in the same style as today's "Visible to your team lead":
  "Your team lead sees the score and criteria" or "... and the quotes".
- **Who viewed my calls** gets a line when a lead opens the analysis of a call, the same as opening the call.
- **For me only** on a run hides it from the lead (the person tries a preset for themselves without exposing it). The
  lead sees the previous shared run or nothing. Decision 2 asks whether to allow this (recommended: yes, for
  runs that are re-analyses with a non-team preset; the team's own preset run is always shared at the policy level,
  since hiding the standard's result defeats it).
- A person can delete an analysis on their Mac and from the server ("Delete for everyone" pattern from the Tracker).

### 7.4 Who chooses the preset

A team lead for their team, an admin, owner or C-level for the whole organization and for any team. The setting is
**team type** on a team, with an organization default (initially Regular). A project may override it (Decision 8).
Resolution for a call: project override, else the call's team type, else the organization default, else Regular.
Personal space (no organization): the person chooses their own preset in Settings > Team (shown as "Call analysis"
there). The setting lives on the server with the team (it is organization data, like the team's lead), and the app
reads it through the same channel as entitlements and caches it, so an offline Mac uses the last known preset.

## 8. The 0.8.7 principle and where it stops

0.8.7 said Pacenote never scores people, and tips say "Not done yet: Teach", never a grade of the seller. PB-113
already scored a call "against the method, not the person". This feature goes one step further and reads a call
against a standard for the person's role. The rule that keeps this honest:

- The score belongs to the call and the standard, not to the person. No cross-person ranking, no "best seller", no
  single "person score" over many calls on any screen. Trends are per person for the person and per team for the
  lead (the average of calls), as the Sales overview does today.
- Live tips never change: no scoring, no grading of the person during a call.
- The feature is a team setting that the person is told about at sign-up to a team and at the first analysis; it is
  off for personal spaces until the person turns it on.
- Hard flags (for example an unlawful interview question) are shown to the person only, as a note on that criterion,
  never counted into a lead's overview at `scores` level and never auto-reported. Decision 9.
- Docs and the privacy page (PRIVACY.md / PRIVACY.uk.md) get one sentence stating the change and its limits. The
  principle text in 0.8.7's section is amended: "never score people" becomes "tips never score people; the call
  analysis scores a call against a standard, only where the team turns it on".

## 9. Tests that will prove it

All pure logic unless noted; no model call in CI; no browser, no app launch (L33, L38).

| Test | Proves | Where |
|---|---|---|
| `callAnalysisPresetsPB15` | `rules/call-analysis.yaml` is valid: six presets, unique keys, weights 1 to 3, EN and UK for every name, test and phrase, no em dash, no long sentences over the cap, Sales preset references existing `sales.yaml` methods | CoreChecks + pytest on the rules file |
| `callAnalysisScorePB15` (table `Fixtures/call_analysis_score_cases.json`) | overall score from levels and weights; N/A not a miss; "too little to judge"; rounding; same result in Swift and Python | CoreChecks + `spikes/m0/tests/test_call_analysis_pb15.py` |
| `callAnalysisEvidencePB15` | a quote found with different case or spacing anchors to the right time; an invented quote is dropped; a level 1 or 2 without a quote becomes "not observed"; level 0 may stand; `better` cut to 25 words and empty at level 2; extra and unknown keys dropped | CoreChecks on a fixture transcript and canned model answers |
| `callAnalysisMalformedPB15` | invalid JSON retried once, then `failed` with a code and no file written; a partial answer never shown | CoreChecks |
| `callAnalysisRoutePB15` | the job uses only the After the call AI and the user's own switching order; no AI connected gives the "Connect an AI" state and no network request | CoreChecks with a stub route |
| `callAnalysisRerunPB15` | a rerun adds a run, keeps up to 5, the latest shared run is what sync takes, "for me only" is not synced | CoreChecks |
| `callAnalysisPolicyPB15` | the sync body at each level: `off` sends nothing, `scores` has no string field derived from the transcript (a test scans every string in the body against the transcript's words and allows only keys and codes), `full` has quotes of at most 20 words | CoreChecks, **the test that proves the privacy line** |
| `callAnalysisVisibilityPB15` | the lead sees only people they lead or the whole org for C-level; private calls absent; policy `off` hides it from the lead; the person always sees their own | CoreChecks on `TeamCalls` logic |
| `callAnalysisTeamTypePB15` | preset resolution: project, team, org default, Regular; roles that may set it (lead for own team, admin, owner, C-level; member not) | CoreChecks |
| `callAnalysisOldServerPB15` | a server without the `analysis` part (404 or 405) skips it and the rest syncs, like PB-113 | CoreChecks |
| Quality replay (not in CI; part of the gate's cost-guarded replay, like CQ) | 12 recorded or synthetic calls, 2 per preset, scored by the model and checked by two judges against a human-written key: agreement of levels within one step on at least 80% of criteria, no invented quotes, the better phrase is usable in at least 70% | `bench/` with a budget guard, run once before release |
| i18n + docs lint | every new key in `en.json` and `uk.json`, docs EN and UK synchronous, CHANGELOG (Unreleased), no long dashes, American names in examples (Mike, Emily) | existing lints |
| Server tests (server repo) | policy levels, role checks on team type, `analysis` part size cap, deletion with the call | server repo, same task family |

## 10. UI and texts (EN / UK)

Texts below are the first cut for review; final keys go to `app/Resources/i18n/en.json` and `uk.json` together.

### 10.1 Call page, section **Analysis**

| Key (draft) | EN | UK |
|---|---|---|
| `analysis.title` | Analysis | Аналіз |
| `analysis.preset` | Standard: {preset} | Стандарт: {preset} |
| `analysis.score` | {n}% of the standard | {n}% від стандарту |
| `analysis.too_short` | Too little of the call to judge. | Надто мало дзвінка для оцінки. |
| `analysis.not_observed` | Not observed | Не помічено |
| `analysis.evidence` | In the call, {t} | У дзвінку, {t} |
| `analysis.better` | You could say | Можна сказати |
| `analysis.went_well` | What went well | Що вдалося |
| `analysis.next_time` | Say differently next time | Що сказати інакше наступного разу |
| `analysis.again` | Analyse again with... | Проаналізувати ще раз за... |
| `analysis.for_me` | For me only | Лише для мене |
| `analysis.no_ai` | Connect an AI to analyze this call. | Підключіть AI, щоб проаналізувати цей дзвінок. |
| `analysis.sees_scores` | Your team lead sees the score and the criteria. | Ваш керівник команди бачить оцінку і критерії. |
| `analysis.sees_full` | Your team lead sees the score, the criteria and the quotes. | Ваш керівник команди бачить оцінку, критерії і цитати. |
| `analysis.sees_none` | Only you see this analysis. | Цей аналіз бачите лише ви. |
| `analysis.running` | Analyzing the call on your AI... | Аналізую дзвінок на вашому AI... |
| `analysis.failed` | The analysis did not finish. Your AI said: {why}. | Аналіз не завершився. Ваш AI відповів: {why}. |

Layout: a header with the standard's name and the percent; one row per criterion (name, level as ○ ◐ ●, one-line
explanation); a click on a row opens the evidence (time as a link to the transcript line, like PB-113) and the "You
could say" phrase with a copy button; the bottom has "What went well" and "Say differently next time" with two lines
each. No red, no ranking words; level 0 uses the neutral tone of the Sales chips. Design reviews it (the diff
touches Swift views, so `design` is in plan_steps).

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
one-line "when to use"), the organization default, and **Lead's view of call analysis** (off, scores, full) for
owner, admin and C-level only. A short note under it: "The analysis runs on each person's own AI. The transcript
never goes to Pacenote." The same controls appear in the console on the organization page (Teams and Policy).

| Key (draft) | EN | UK |
|---|---|---|
| `team.title` | Team | Команда |
| `team.type` | Team type | Тип команди |
| `team.type_hint` | Sets the standard each call of this team is analyzed against. | Задає стандарт, за яким аналізується кожен дзвінок цієї команди. |
| `team.org_default` | Organization default | Типово для організації |
| `team.lead_view` | Lead's view of call analysis | Що бачить керівник в аналізі дзвінків |
| `team.lead_view.off` | Nothing | Нічого |
| `team.lead_view.scores` | Scores and criteria | Оцінки і критерії |
| `team.lead_view.full` | Scores, criteria and quotes | Оцінки, критерії і цитати |
| `team.lead_view_note_full` | Quotes are short excerpts of what was said on a call. They are sent to Pacenote. | Цитати це короткі уривки з дзвінка. Вони надсилаються до Pacenote. |
| `team.privacy_note` | The analysis runs on each person's own AI. The transcript never goes to Pacenote. | Аналіз іде на власному AI кожної людини. Транскрипт ніколи не йде до Pacenote. |
| `team.only_leads` | Only team leads, admins, owners and C-level can change this. | Змінювати це можуть лише керівники команд, адміни, власники і C-level. |

### 10.4 Team tab

Column **Score**, call chip "{preset} {n}%", Overview rows "Analysis score by person and week" and "Criteria most
often missed". EN: "Most often missed"; UK: "Найчастіше пропущено". At `scores` level the call page shows bars
without text. At `off` the Team tab has no analysis columns.

### 10.5 Docs

`docs/en/live-tips.md` and `docs/uk/live-tips.md`: a new section after the Sales scorecard section and "Who sees a
call" and Team tab amendments; roadmap line 37 moves from "planned" to the version; `PRIVACY.md` and
`PRIVACY.uk.md` get the sentence from section 8; CHANGELOG (Unreleased) one entry; `rules/whatsnew.yaml` one note.
All EN and UK together.

## 11. Phases, effort, risks

### 11.1 Phases

| Phase | Content | Needs |
|---|---|---|
| **P0 Rules and core** | `rules/call-analysis.yaml` (six presets, EN and UK), `CallAnalysis.swift` in `LiveTipsCore` (schema, score, evidence validator), Python mirror, tests 1 to 4, 6 | no server |
| **P1 Local analysis and call page** | the `call_analysis` job on the own AI route, budget guard, **Analysis** section, re-analyse, "for me only", i18n | P0 |
| **P2 Quality replay** | 12-call replay with two judges against a key, adjust prompts and criteria wording until the bar in section 9 is met | P1; go/no-go for releasing P3 |
| **P3 Server, policy, lead view** | `analysis` part, org policy level, team type on a team, role checks, Team tab columns and overview, "Who viewed" line (server repo task plus app) | server work, PB task of its own |
| **P4 Settings > Team and console** | the Team settings page, console controls, Settings search entry | P3 |
| **P5 Docs and release** | docs EN/UK, privacy sentence, CHANGELOG, whatsnew | all |

P0 to P2 are useful alone (the person sees their own analysis on a team-less Mac) and carry no server risk; they can
ship first as a "personal" release if Bohdan prefers (Decision 10). P3 and P4 depend on a server release and must
keep working with an older server (the part is skipped on 404 or 405).

Rough size: P0 and P1 are the bulk of app work (similar to PB-113 plus the AI job of PB-92); P3 is comparable to the
Team tab's sales part; P2 is mostly prompt work and a bench.

### 11.2 Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| The model invents quotes or praise | A scorecard that is confidently wrong is worse than none | Evidence validator (5.1 step 4), no score without a found quote, replay with a judge against a key |
| People feel watched and stop using Pacenote | The 0.8.7 principle existed for a reason | Defaults at `scores`, the person always sees first and sees what the lead sees, "Who viewed" shows analysis opens, no ranking, off for personal spaces until the person turns it on |
| Quotes leak names or client data at `full` | The acceptance line says no transcript text to the server | `scores` is the default; `full` is a named choice with a warning and an audit line; the 20-word cap; Decision 1 |
| Cost surprise on the user's AI | Each analysis and each re-analysis is a long prompt | Character cap, monthly cap, shown estimate before a re-analysis, off by default for personal Regular |
| Preset criteria feel wrong for a real team | Six fixed presets cannot fit everyone | Criteria are data, so wording can change without code; later a team can edit weights (out of scope here, Decision 11) |
| Two scores for a Sales call | PB-113 tracker and the analysis may disagree | Analysis wins in the headline, "tracker said" shown in the detail (5.3) |
| Subjective criteria (tone, empathy) | Unstable results across runs | Behavior-based tests in the file, level 1 default on ambiguity, replay measures run-to-run stability (same call twice, levels within one step) |
| Weak local models | A small local model will score badly | Refuse a local route unless the replay passes for it |
| Older servers and apps | The lead's app and the server may lag the person's app | Part skipped on 404 or 405; the Team tab shows "needs a newer server" like PB-113 |
| Legal and works-council issues for scoring employees' calls in some countries | Employer scoring of staff is regulated (for example in the EU) | Policy default `off` for new organizations until the owner switches it on; docs say it is the employer's responsibility; privacy text states the purpose; Decision 9 for hard flags |

### 11.3 Out of scope

Real-time scoring in a call; ranking or a leaderboard; a score of the other side; editing presets or weights by a
team; a custom preset; scoring from a transcript the person did not record; HR use of the score (no export, no API);
a numeric "person score" across calls; changes to the live tips.

## 12. Decisions for Bohdan (each with a recommendation)

1. **What may reach the server for the lead's view.** (a) Scores and criterion codes only, strictly no transcript text;
   (b) the same plus explanations, quotes of at most 20 words and better phrases, as an organization choice; (c) only
   (a), never text. The acceptance line says text never goes; a lead still needs evidence to coach. **Recommend:
   levels `off` / `scores` (default) / `full`, with `full` a deliberate owner choice and a warning.** If you want the
   line absolute, drop `full` and the lead coaches from the criteria and the person shares evidence themselves.
2. **"For me only" on a re-analysis.** (a) Allowed for any re-analysis; (b) allowed only for a non-team preset;
   (c) not allowed. **Recommend (b):** the person can experiment without exposure, the team's own standard stays
   visible to the lead at the policy level.
3. **Do admin and owner see analyses, or only configure?** (a) Only configure presets and policy, see analyses only
   as team lead or C-level; (b) always see. **Recommend (a):** role by function, fewer people looking at employees'
   calls.
4. **Sales: one score or two.** (a) Analysis replaces the tracker's level in the headline, the tracker's shown as
   "tracker said"; (b) keep PB-113 only and add explanations to it; (c) both side by side. **Recommend (a).**
5. **A cross-team ranking or leaderboard.** (a) Never; (b) lead sees per-person average of calls. **Recommend (a)
   for the first release;** per-person trends stay per week as in the Sales overview, with no order by score.
6. **Default for the feature.** (a) On for people in a team with a preset set by their lead, off for personal spaces;
   (b) off for everyone until switched on; (c) on for everyone. **Recommend (a),** with a first-run note and the
   cost line shown once.
7. **Local models (Ollama) as the analysis route.** (a) Allowed; (b) refused until the replay shows quality; (c)
   refused always. **Recommend (b).**
8. **Where the preset is set.** (a) Team type, with an organization default; (b) plus a per-project override; (c)
   per person. **Recommend (b),** since one team often runs both internal and client calls; the call page shows
   which standard applied and why.
9. **Hard flags (an unlawful interview question, an abusive tone).** (a) Shown to the person only; (b) also counted
   for the lead; (c) not offered in the first release. **Recommend (a),** with the Recruiting flag as a text note and
   no number to the lead until legal advice says otherwise.
10. **Ship in two steps.** (a) P0 to P2 first as a release where only the person sees their analysis, lead view in a
    second release after the server work; (b) all together. **Recommend (a):** the person-side is safe to ship, gives
    real feedback on the quality bar, and keeps the privacy question for the lead view open until you decide Q1.
11. **Editing the presets by a team.** (a) Not in this feature, presets are ours; (b) teams may change weights;
    (c) teams may add criteria. **Recommend (a),** revisit after real use.
12. **Organization default policy for existing organizations at release.** (a) `off` until the owner switches it on;
    (b) `scores` automatically. **Recommend (a):** a change to what a lead sees should be a conscious act, and the
    owner gets a Home notice ("Call analysis is available. Set it up").
13. **Pricing and plan.** (a) The person's analysis in every plan, the lead view in plans with the Team tab; (b) the
    whole feature in the team plans only. **Recommend (a),** since the own-AI cost is the person's and the lead view
    is the team feature that already has an entitlement.
14. **Server work as a separate task.** The server repo needs team type, policy level and the `analysis` part.
    **Recommend** opening it as its own PB task under this feature once Q1 and Q12 are answered, so the app work in
    P0 to P2 is not blocked by it.

Once these are answered I split this into subtasks under the feature (P0 and P1 first), with the tests of section 9
written before the code, as the process asks.
