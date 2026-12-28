# PB-162: AI routes of the Pacenote core reachable through /v1

Status: **approved spec, version of 05.12.2026.** The owner answered all 14 decisions on 04.12 as recommended; section 15
records each decision and what it changes, and the rest of the document is updated to match. Decision 1 was amended on 05.12
after the provider terms were read (section 11, tasks T0 and T0b in section 16). No product code in this step.
Code starts only after the phase 0 gate (section 11, tasks T0 and T0b in section 16).
Nothing in this document changes the app, the server, PRIVACY or TERMS by itself; the tasks of section 16 do.

Owner decision 30.11: the AI routes are reached through /v1 until the Mac app moves to Rust; a Windows client of
Pacenote starts in parallel.

Words used here (to avoid a clash with the repo's "host app", which is another Mac app built on
`Packages/PacenoteCalls`, `CallHost`):

- **Executor**: a Pacenote install of the person that holds the AI routes and runs a question on them (the macOS app
  today, the Windows client later, the Rust core after that).
- **Client app**: a program that asks a question through /v1. It can be a host app of `PacenoteCalls`, a Windows
  client that has no routes of its own, or any other program the person trusts with a token.

Sources read in full or in the parts named (main at `03fc8b4`):

- Read: `app/Sources/LiveTips/AIRoute.swift` (top 200 lines), `app/Sources/LiveTipsCore/AIChain.swift` (lines 1 to 125),
  `rules/ai.yaml` (routes, ask_model, fallback, chain, call_agent, provider_limits, economy), `docs/en/live-tips.md` section
  14.1y (first part), `spikes/m0/livetips_m0/routing.py` (`OUT_REASONS`, `out_reason`, `quota_error`, `RouteState`,
  `account_usage_claude`, `account_usage_codex`, `RoutedProvider` lines 632 to 700), `cost.py` `ProviderCaps` (start),
  `docs/team/README.md` (the API (version 1) table and the protection list), `DEVELOPMENT.md` (the Pacenote account rows
  and the PacenoteCalls section), `PRIVACY.md` lines 9 to 14 and 22 to 23, the PB-122 spec header
  (`research/pacenote-server-sot-spec-2026-11-25.md`).
- Read in review round 1: `routing.py` `spend_ledger` (lines 56 to 74), `RoutedProvider` lines 690 to 875 (`order`,
  `_try_now`, `_pick_chain`, `_complete_chain`, `pick`, `_ready`, `_recheck`, `probe`, `_run`), `cost.py` `ProviderCaps`
  (lines 120 to 182), `app/Package.swift` (platform `.macOS(.v14)`). Grepped: the writers of `spend-ledger.jsonl` (the
  Swift app and several Python modules, not one process).
- Only grepped or listed, not read through: `Spending.swift`, `AIUsageCore.swift`, `TERMS.md` (headings only),
  `rules/usage.yaml`.
- Not available: the server code (not in this repository; every server fact is taken from `docs/team/README.md` and
  `DEVELOPMENT.md` and is marked "per docs"), a Windows client design. The provider terms were read on 05.12 (section 11).

## 0. Summary

- **Where the call runs.** On the person's own computer, in the Pacenote app that already holds the routes, never on the
  Pacenote server. The server is a rendezvous only: a client app sends a question to `/v1`, the server hands it to the
  person's signed-in executor over a connection that executor opened, the executor runs it on its AI routes and the
  answer goes back the same way. Plan accounts are managed by the vendors' command-line tools on that computer, API keys
  sit in its Keychain and the local model is on its disk. Running on the server is rejected (4.2).
- **The relay cannot read or forge an ask, from phase 1.** The question is sealed to the executor and signed with a client
  secret the server never receives; the answer is sealed back to the client app (8.3). The server sees only routing
  metadata and ciphertext.
- **Same routes, same order, same fallbacks, no silent switch to money.** The ask uses the existing chain rules and out
  rules. One call gate (6.3) decides every provider call of an ask, rechecks and probes included. The answer lists every
  attempt (route, reason, paid or not). A switch from a free route to a per-token key is off by default (decision 2 (b)).
- **Plan accounts for apps only the way Pacenote already uses them** (decision 1, amended 05.12): the providers' terms do not
  allow routing other people's requests through a plan account, so a plan route is offered to an app only when the ask runs on
  the person's own Mac through the official, unmodified CLI that the person signed in to themselves, for asks the person makes
  from their own apps with tokens the person created. Pacenote never reads, copies, stores or forwards CLI credentials and the
  server never sees them. There is no plan route for Gemini. The plan routes are off by default and the person turns each on
  (`apps_plan_accounts`, 6.3); the owner accepted the remaining risk (11).
- **One spend authority**: the executor that owns the token reserves before every paid call and settles after (6.4); a
  retry never pays twice (5.6).
- **Limits and reset as data**: `GET /v1/ai/routes` (state, windows with percent and reset time, cap and spend, `retry_at`),
  and clear problem types for every exhausted state.
- **Additive only**: new paths under `/v1/ai/` and a new token scope; nothing existing changes (section 7).
- **Not "no code"**: the engine entry needs new code (a job name, a per-request list of attempts, the call gate, the spend
  book, the ask record, the seal and proof), see 5.3. It is not a copy of provider logic.
- **Biggest risk**: a provider objects to another app using a person's plan account (section 11, decision 1). The terms were
  read on 05.12 and say no for third parties; the owner accepted the risk for the narrow own-Mac pattern. It sits behind
  `apps_plan_accounts` (6.3), which a release can switch off, so both states are built and tested.

## 1. Problem

The AI routes live in the Mac app (`AIRoute`, the chain, the state files and the Python engine `livetips_m0` started by the
app). A client app or a Windows client cannot ask the person's routes a question. The person would connect the AI
accounts again in every app, and every app would count its own limits.

User story: a person who uses apps built on Pacenote connects AI accounts once in Pacenote, and every app respects the
same routes and limits.

## 2. Goals and not goals

Acceptance lines of PB-162: **AC1** a client app with the person's /v1 token asks a question and gets an answer through
the same routes (local model, signed-in Claude or ChatGPT account, API key with a monthly cap), in the same order and with
the same fallbacks; **AC2** limits and reset time come back as data, an exhausted route answers a clear state, never a
silent switch to paid credits; **AC3** the person's own rights only, nothing stored beyond what the app stores today;
**AC4** macOS now, Windows client later; **AC5** an additive-only /v1 change in the CHANGELOG.

Not goals: new AI providers, new limits or prices, a server that holds the person's keys or accounts, live tips through
/v1, a public developer program (decision 7), the person's call data or project memory as context.

## 3. What exists today

### 3.1 Routes

| Route | What it is | Paid how | Credential |
|---|---|---|---|
| `code` | the person's Claude account through Claude Code | plan limits | Claude Code's own store, never read by Pacenote |
| `codex` | the person's ChatGPT account through the Codex CLI (`forced_login_method=chatgpt`) | plan limits | the CLI's own store; Pacenote never reads or copies `auth.json` |
| `api` | a Claude API key | per token | macOS Keychain, child process only |
| `openai` | an OpenAI API key (Responses API, `store: false`) | per token | Keychain, `OPENAI_API_KEY` in the child process only |
| `gemini` | a Gemini API key, paid tier | per token | Keychain, `GEMINI_API_KEY` in the child process only |
| `local` | a model on this computer through Ollama (default gemma4:26b) | free | a model on disk |

### 3.2 Jobs, order, fallbacks

- Jobs: `tips`, `prep`, `after`, and `evidence` (behind a flag). Each has a chosen route in `config.ai`, kept in line with
  what is connected (`AIRoute.autoAssign`, `AIDefaults`).
- `AIChain.order(job:chosen:chain:connected:auto:)`: the chosen route first, then the connected routes switched on in the
  person's list, in the person's order. Default order `code, codex, api, openai, gemini, local`. `local` is always last;
  `tips` never uses `local`; `auto` off gives the chosen route only. For `evidence`: the chosen route, then only `local`.
- A switch happens on an outage, not on a passing error. `out_reason` (`OUT_REASONS`) gives the reason: `auth` (signed out,
  a rejected key 401 or 403), `limit` (plan limit), `credit`, `quota` (a used-up Gemini quota), `no_key`, `missing` (not
  installed). A short rate limit or a timeout never switches. `quota_error` lets one unknown 429 on an OpenAI or Gemini key
  go to the next route for that one request without marking the key out (PB-132).
- `RouteState` (state/ai-routes.json): `down`, `reason`, `since`, `checked`, `until` (the reset time when the error
  names it, else a recheck every 900 s, `AIOut.recheckS`), `rejected` (401 or 403 on a key route, PB-97).
- Every switch is a line in state/ai-switches.jsonl `{at, job, from, to, reason}` (`note_switch`), shown in the app.
- Typed questions (`ask_model` in `rules/ai.yaml`): answered by the preparation's route and model when that route answers in
  seconds (Claude API key, OpenAI API, Gemini API); Claude and ChatGPT accounts keep typed questions on the tips model;
  the preparation's route out: the tips model answers.

### 3.3 Limits

- **Plan accounts**: windows from Claude Code's `rate_limit_event` (`five_hour`, `seven_day`) and Codex's `rate_limits`
  (primary, secondary), stored per account in state/ai-accounts.json as `{at, limited, windows: [{name, used_percent,
  resets_at}], until?}` (`account_usage_claude`, `account_usage_codex`).
- **API keys**: a monthly limit per provider (0 = none) and an alert share (default 80%) against the month's sum of
  state/spend-ledger.jsonl (`ProviderCaps`, `ProviderLimits.level`: `ok`, `alert`, `capped`). A capped route is not usable
  for the job and is not marked down. The ledger is read at most every 30 s, so a request can pass the limit by one call.
  The month is the local calendar month. A provider gives no key balance, so "left" is the cap minus the ledger.
- **Local model**: no limit. **Economy mode** (a flag file) applies to any job.

### 3.4 What does not exist

- No endpoint that takes a question from another program. The loopback receivers (`GoogleService`, `PacenoteAccount`,
  `NotionAuth`) are for sign-in and close after one request.
- No client app token. Per docs, the Pacenote account gives a device a 15-minute access token and a 60-day rotated refresh
  token (`/v1/auth/google`, `/v1/auth/refresh`, `/v1/devices`). Whether a host app of `PacenoteCalls` has its own session or
  shares the Pacenote app's is not defined in what was read (`CallHost` has "user, org, server client"). Decision 7 (a): a
  client app gets a separate app token (8.1), never the Pacenote app's session.
- No AI on the server. Per docs the server never calls an AI provider (`docs/team/README.md` "Open questions").

## 4. How a /v1 client reaches the routes

### 4.1 Chosen: the person's executor runs it, the server only relays

```
client app --HTTPS /v1/ai/asks--> Pacenote server <--outbound connection-- executor (the person's Mac or PC)
  (sealed + signed ask)            (queue of ciphertext, memory only)        opens, checks, runs the chain on its routes
client app <--result (poll)-------- Pacenote server <---- sealed result ---- executor
```

- The executor opens one outbound connection to `/v1/ai/executor` while it is signed in, the person has switched "Let apps
  use my AI routes" on, and the computer is awake. No inbound port, no firewall change, no network-reachable local server.
- A client app calls `POST /v1/ai/asks` with its token's server bearer and a sealed, signed body (8.3). The server checks the
  bearer and consent, takes the executor the token is bound to (a token belongs to the executor that created it, 8.1),
  puts the ciphertext in a short-lived in-memory queue and forwards it.
- The executor opens the seal, checks the request proof and the replay record (8.3, 5.6), runs the ask through the engine
  entry of 5.3 behind the call gate (6.3) and the spend authority (6.4), and returns a sealed result.
- **What the server holds while relaying**: ciphertext only, in memory, not in Postgres, object storage, logs or backups. A
  request not taken in 30 s is dropped, a result not read in 120 s is dropped (named parameters). It cannot read the
  question or the answer, because it never holds a key that opens them (8.3); this holds from phase 1, so it does not rest
  on a promise of the server's behavior. **Clear to the server** (needed to route, limit and log): token id, executor id,
  the outer HTTP status, the problem `type` only for the problems listed as clear in 6.2, byte sizes, times and duration. Not clear to the server: the messages,
  the answer, `client_request_id`, the route used, switches, usage and cost (all inside the seal). Logs hold only the clear
  fields (as "logs without any call content" in `docs/team/README.md`, per docs, not checked against server code).
- **What never leaves the person's computer**: API keys, the Claude and ChatGPT sign-in files, Keychain items, transcripts,
  project folders, the evidence store, voice prints, the ledger lines (only the month's sum per provider goes out, as a
  limit figure), and the route state files.

### 4.2 Rejected: running on the server

The server would hold the person's API keys and call the providers. Rejected:

1. A plan account (`code`, `codex`) cannot run on a server: it is a CLI signed in on the person's machine and the app never
   reads its credentials (`rules/ai.yaml`: Pacenote "never reads or copies auth.json").
2. The local model is on the person's disk.
3. API keys would leave the Keychain for server storage: a custody the person has not agreed to, and a spendable secret of
   every user on the server.
4. The question would pass through a server-side provider call path, which fails "nothing stored beyond what the app stores
   today" by construction.
5. It would serve three of six routes, not "the same routes".

### 4.3 Also considered: the same computer, no server

A client app on the same computer talks to Pacenote over a user-owned local socket with a locally verifiable signed token.
Faster and nothing leaves the computer, but only for client apps on that computer. Decided for phase 4 (decision 6), same
payloads and states.

### 4.4 Executor offline, asleep, busy

- `executor_offline` (503): no connection from any executor of this person; `last_seen_at`, `retry_after`.
- `executor_busy` (503): a live call, a preparation or a Meeting Sheet build is running and the ask needs the `local` model
  (indexing already pauses for these, PB-166). A cloud-route ask is allowed during a call, but the app's live tips are served
  first and a /v1 ask never shares the tips' queue (5.3).
- `consent_revoked` (403): the switch is off or the token is revoked.

## 5. One ask

### 5.1 Request

`POST /v1/ai/asks`, the outer envelope the server sees (header `Authorization: Bearer <server bearer of the token>`):

```json
{"token_id": "tok_01", "executor_id": "ex_01", "sealed": "<base64 ciphertext, 8.3>", "stream": false}
```

The server checks that `executor_id` is the token's executor and that `sealed` is within `max_sealed_bytes` (a byte bound
derived from `max_input_chars`); characters are counted by the executor after opening. The plaintext inside the seal:

```json
{
  "token_id": "tok_01",
  "executor_id": "ex_01",
  "client_request_id": "b3a0c1d2",
  "issued_at": "2026-12-03T10:15:00Z",
  "reply_key": "<client app's one-time public key for the sealed result>",
  "job": "ask",
  "messages": [
    {"role": "system", "content": "You answer in one sentence."},
    {"role": "user", "content": "What should I ask Emily Clark about the pilot?"}
  ],
  "max_output_tokens": 800,
  "fallback": {"mode": "free_only"},
  "routes": null,
  "proof": "<MAC with the token's request key over all fields above, 8.3>"
}
```

- `client_request_id` makes a retry safe; what a retry returns is defined in 5.6 (never a second provider call).
- `routes` (optional) narrows the person's routes; it never widens them.
- `fallback.mode` is `chosen_only`, `free_only` or `chain`. The default is `free_only`. What each mode allows is defined
  in one place only, the call gate of 6.3.
- Text in, text out. No tools, files, images or sessions; the `call_agent` tools are not exposed.

### 5.2 Job mapping and order

A client question is neither a live tip nor the preparation. It is a new job name `ask`:

- first route: the person's chosen route for `prep`, the nearest existing meaning ("a question that must answer in
  seconds" is `ask_model`'s rule: key routes; a `code` or `codex` chosen route for `prep` is allowed for an ask because it is
  an explicit /v1 job, not a typed question on the tips model, so this differs from `ask_model`; decision 3 confirms it,
  with no new setting in phase 1). When the plan route is not offered to apps (`apps_plan_accounts` off for that route, decision 1, 6.3) and the `prep` route is
  `code` or `codex`, that route is refused by the gate and the ask goes on with the next allowed route of the order;
- order: the `prep` rules of `AIChain.order` (the person's list and order, `local` last and allowed);
- the monthly caps, rejected-key marks and Economy mode apply as for any job.

`tips` and `after` are not offered through /v1 (they depend on call state and the call's data).

### 5.3 What is new in the app

The engine has `RoutedProvider(job, preferred, legs, ..., caps, chain)`, `chain_order` and `RouteState`, and each takes a job
name. Checked in task T2 (06.12): `chain_order` and `chain_allowed` already accepted any job name, so `ask` got the `prep`
order without a change; T2 adds `ask` to `JOBS` and maps it to `prep` inside `chain_allowed`, so a later `prep` rule
reaches `ask` too (pytest `spikes/m0/tests/test_ask_route.py`). Read in round 1: `RoutedProvider` writes switches to `ai-switches.jsonl` only on the
outage path of `_complete_chain`; `_pick_chain` can start on a later route (only `switched_from` is set, no switch line),
the `quota_error` pass moves on with no switch line, and `_recheck` and `_probe_async` call `probe()`, which calls
`leg.complete` directly and writes no ledger row. So the per-request list of attempts cannot be read from `ai-switches.jsonl`.

The build needs: the job name `ask`; a function that runs one question through `RoutedProvider` and returns
`{answer, route used, attempts[], usage}`, where `attempts[]` is filled by a per-request recorder around every
`leg.complete` (answer calls, probes and the `quota_error` pass alike); the call gate of 6.3 in front of every
`leg.complete`; the spend authority of 6.4; the ask record of 5.6; the seal and proof of 8.3; and the server link. No new
provider, out rule or limit. Live tips stay on their own path, unchanged. An ask runs in a separate subprocess with
concurrency 1 per route and a queue of 5, so a call is never starved (decision 8, accepted as defaults the person can
lower). An ask never uses `background=True`, so
no async probe runs outside the gate.

**The call recorder (task T2, 06.12).** `RoutedProvider(..., recorder=CallRecorder())` sends both `leg.complete` sites
of `routing.py` (`_run` and `probe`) through one method, `_call(route, kind, leg, ...)`; the 6.3 gate goes into the same
method. Each call becomes one entry `{route, kind, result, reason, at, paid}` (5.5): `kind` is `answer`, `probe` or
`quota_pass` (the call made by the `quota_error` hop; the call before it is an `answer` with `result: "error"`);
`result` is `answered`, `out` (an `out_reason`) or `error`; `reason` is the engine's word only, never the error text,
the question or the answer. Without a recorder (every job of the app today) nothing changes. Findings that later tasks
must take in:

- `_recheck` probes the chosen route only. A later route of the order that is out with its check due gets the ask's
  real request directly (`_try_now`), with no probe first, so that request is an `answer` entry. For row (d) of the
  gate test (13) this means: a non-chosen paid route that is out and due is never probed, it gets the real request, so
  the gate (T9) must refuse it as an answer call; only the chosen route is ever probed.
- A route with no leg or a capped one is not usable, so `_pick_chain` skips it while another route is usable: no call,
  no entry, no mark, no switch line, only `switched_from` on the answer (pytest
  `test_a_route_without_a_leg_is_not_an_attempt`). `_run` reaches it only when no route is usable: a missing leg then
  gets a made-up `NoRoute: ...` completion and a `no_key` or `missing` mark with nothing to switch to; a capped route
  gets `Limit: ...`, which matches no `OUT_REASONS` phrase, so it is never marked (3.3). Neither is a `leg.complete`,
  so neither is an attempt. T9 filters the order before `_run`, so a refused route never reaches this path (6.3).
- One `leg.complete` can be more than one billed provider request: the Claude API key leg runs with `max_retries=1`
  (`providers.py`), OpenAI and Gemini ask once more with a larger limit (`retried = "longer"`) unless
  `extra.single_request` is set, and `HedgedProvider` sends up to two identical requests when a caller wraps a leg with
  it (the tips engine wraps `api`, `engine.py`; an ask must not). An ask's answer calls lose `extra` in `_run` for
  every route but `api`, and a recheck probe sets none (only `probe(precheck=True)` passes `single_request`). The
  spend book (6.4, T10) reserves per `leg.complete` and must count this worst case, or the ask entry must pass
  `single_request`.
- `openai_provider.job_model` and `gemini_provider.job_model` give `ask` the general default (`gpt-6-luna`,
  `gemini-3.5-flash-lite`), not the `prep` default (`gpt-6.1-sol`, `gemini-3.8-flash`), and `provider_from_cfg(job="ask")`
  reads `ai.routes["ask"]`, which the app does not write, so the chosen route falls back to `api`. The engine entry (T7)
  passes the `prep` route and the `prep` models for `ask` (5.2).

**The engine entry (task T7, 07.12).** `livetips_m0.apps_ask` parses and dumps the 5.1 plaintext, the outer envelope
and the 5.5 result; `AppsAsk.swift` holds the same types, with null fields kept null on the way out (`routes` is under
the proof and the 5.6 hash). Both sides read `Fixtures/pb162_ask_fixtures.json` and compare parsed objects, never bytes.
`ask_provider(cfg, secret_loader, recorder)` builds the ask's `RoutedProvider`: job `ask`, the `prep` route and the
`prep` OpenAI and Gemini models, `LT_AI_ROUTE` ignored, no background probe, no hedged leg. `run(...)` maps one
completion and its recorder to the result; the caller gives `ask_id`, `limits` (T12), `executor` and `cost_usd` (T10).
Swift `AIChain.jobs` stays the three Settings jobs; `AIChain.order` already gives `ask` the `prep` order. Notes for
later tasks: nothing calls these functions yet (no CLI, no server link) until the gate (T9) stands in front of every
call; T1 hashes `body_rest` as bytes but no canonical byte form of the ask fields is fixed yet (`ask_fields` gives the
5.6 field set), the seal step must fix one (fixed in T13, 8.3: `apps_seal.body_rest`); a result that did not answer has `status: "error"` and `answer: null`
for now, the problems of 6.2 replace it in T9 to T11.

### 5.4 Context

The ask carries its own messages only; the executor adds nothing from the person's data. The input limit is
`max_input_chars` (proposed 60,000), over it: 413 `input_too_large`.

### 5.5 Result

```json
{
  "ask_id": "ask_01",
  "status": "answered",
  "answer": {"text": "Ask whether the pilot accounts are open.", "finish": "stop"},
  "route": {"used": "codex", "model": "gpt-5", "chosen": "code"},
  "attempts": [
    {"route": "code", "kind": "answer", "result": "out", "reason": "limit", "at": "2026-12-03T10:15:01Z", "paid": false},
    {"route": "codex", "kind": "answer", "result": "answered", "reason": null, "at": "2026-12-03T10:15:02Z", "paid": false}
  ],
  "usage": {"input_tokens": 41, "output_tokens": 18, "cost_usd": 0.0, "billed": false},
  "limits": {"as_of": "2026-12-03T10:15:03Z", "routes": ["same object as GET /v1/ai/routes"]},
  "executor": {"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}
}
```

The whole result is sealed to the client app's `reply_key` (8.3); the poll answer the server returns is that ciphertext
plus the clear outer status. Two ids: the server gives each `POST` a `request_id` (the poll handle, new on every POST);
the executor gives the ask an `ask_id` inside the seal, the same for every retry of one `client_request_id` (5.6).
`route.used` and every `attempts[]` entry are data: one entry per provider call the ask made or the gate refused, with
`kind` `answer`, `probe` (a recheck of an out route) or `quota_pass` (the `quota_error` one-request hop), `result`
`answered`, `out`, `error` or `refused` (the gate said no, no call made), and `paid` true when the route is a per-token key
route. A switch is any two consecutive entries with different routes; nothing is hidden in a background probe.
`usage.billed` is true when any paid attempt was made (a paid probe included); `cost_usd` is the sum of this ask's ledger
rows (null when a model has no price, `AIUsage.Row.priced`). Streaming (`stream: true`, server-sent events `route`,
`delta`, `attempt`, `done`, each event sealed) is phase 3.

### 5.6 Retries and an unknown outcome

The executor, not the server, is the authority on whether an ask ran, because only it opens `client_request_id`.

- **A retry is a new request for the same ask**: the client app sends the same `client_request_id` and the same ask fields,
  with a fresh `issued_at`, a fresh `reply_key` and a new `proof`. So a retry is never refused for age, and a relay cannot
  replay an old copy (8.3).
- **Order of checks on the executor**: open the seal, check the proof, check `issued_at` against `ask_clock_skew`, then look
  up the record. Only a request that passes the first three reaches the record or a provider.
- **Record**: `state/ai-asks.jsonl` (no text) keyed by `(token_id, client_request_id)`, with the `ask_id` and a hash of the
  ask fields only (`job`, `messages`, `max_output_tokens`, `fallback`, `routes`; not `issued_at`, `reply_key` or `proof`). A
  `started` line is written and flushed to disk **before** the first provider call; a `finished` line with status, route,
  attempts, usage and billed after it. Kept for `ask_dedup_window` (proposed 24 h, named parameter) and surviving a
  restart.
- **The answer itself** is held only in executor memory (never on disk, AC3) for `ask_result_hold` (proposed 10 min), so it
  can be sealed again to the `reply_key` of a retry. It leaves memory when the hold ends, whether or not another ask comes.
- A retry with the same `(token_id, client_request_id)`:

| What the record says | The retry gets | Provider calls |
|---|---|---|
| `started`, still running | 202 with the new POST's `request_id`; it resolves when the running ask finishes, with the same `ask_id` | none new |
| `finished`, answer still held | the same result, sealed to the retry's `reply_key` | none new |
| `finished`, answer gone (hold over, or the executor restarted) | 409 `ask_result_gone` with `ask_status`, route, attempts, usage, `billed` | none |
| `started` with no `finished` after a restart or a crash | 409 `ask_outcome_unknown` with the route of the last attempt and `billed_possible` | none |
| same id, different ask fields (hash) | 422 `idempotency_conflict` | none |
| not in the record | a new ask | as 6.3 allows |

- **Built in T11 (09.12)**, `livetips_m0.ask_record.AskRecord`: besides `started` and `finished` the record has a `call`
  line (route, kind, paid; no text) written and flushed right before each `leg.complete` of the ask, after the gate and
  the reservation (`CallRecorder(on_call=...)`, `RoutedProvider._call`). It gives `ask_outcome_unknown` its last route and
  `billed_possible` (a paid `call` line exists); with no `call` line no call began. A write that fails makes no call.
  "Still running" means running in this executor process; a `started` with no `finished` that this process is not
  running is `ask_outcome_unknown`, and so is an ask whose run raised. In the problem bodies the ask's own status is
  `ask_status`, because `status` is the HTTP status of the problem. A 6.2 problem an ask ended with is a `finished` ask
  too: its retry gets the same problem within the hold. Lines of asks started more than `ask_dedup_window` ago are
  dropped from the file. The hash is SHA-256 of a local canonical JSON of the parsed ask fields (an omitted `fallback`
  equals `free_only`), not the byte form the T13 proof covers.
- To ask again after `ask_result_gone` or `ask_outcome_unknown` the client app sends a new `client_request_id`; that is a
  new, visible ask, never an automatic one.
- The server cannot read `client_request_id` (it is inside the seal), so it keeps no dedup map: every retry is relayed to
  the executor, which answers from its record. A server restart therefore changes nothing for a retry.
- The same record backs the replay check of 8.3: a byte-for-byte copy of a request inside the skew window is a retry of a
  known id and makes no provider call; outside the window it is `request_expired`.

## 6. Limits and reset as data (AC2)

### 6.1 `GET /v1/ai/routes`

```json
{
  "as_of": "2026-12-03T10:15:30Z",
  "executor": {"id": "ex_01", "platform": "macos", "online": true, "busy": null, "last_seen_at": "2026-12-03T10:15:29Z"},
  "chain": ["code", "codex", "api", "openai", "gemini", "local"],
  "chosen": {"ask": "code"},
  "routes": [
    {"route": "code", "kind": "plan_account", "connected": true, "usable": true, "state": "ok",
     "reason": null, "retry_at": null,
     "windows": [{"name": "five_hour", "used_percent": 62.0, "resets_at": "2026-12-03T13:00:00Z"},
                 {"name": "seven_day", "used_percent": 31.0, "resets_at": "2026-12-07T09:00:00Z"}],
     "cap": null},
    {"route": "api", "kind": "api_key", "connected": true, "usable": true, "state": "alert",
     "reason": null, "retry_at": null, "windows": [],
     "cap": {"scope": "executor", "monthly_usd": 50.0, "spent_usd": 41.2, "reserved_usd": 0.4, "left_usd": 8.4,
             "alert_percent": 80, "resets_at": "2026-12-31T22:00:00Z"},
     "app_ceiling": {"monthly_usd": 10.0, "spent_usd": 2.1, "reserved_usd": 0.0, "left_usd": 7.9}},
    {"route": "local", "kind": "local_model", "connected": true, "usable": true, "state": "ok",
     "model": "gemma4:26b", "windows": [], "cap": null}
  ]
}
```

- `state`: `ok`, `alert` (cap share reached, or an account at 95% or more), `capped`, `out`, `not_connected`, `key_rejected`,
  and `not_offered` (a plan account route while `apps_plan_accounts` is off for it, either the person's switch or the release
  value, decision 1; `usable: false`, no windows).
- `reason` reuses the engine's words, no new ones: `auth`, `limit`, `credit`, `quota`, `no_key`, `missing`, and `rejected`
  with 401 or 403 for a key route. Two additions: `unsupported_platform` for AC4 (section 9) and `provider_terms` for the
  `not_offered` state.
- `retry_at` is `RouteState.until` when the error named a reset, else `checked + 900 s` (`AIOut.nextCheck`); null when fine.
- `cap.resets_at` is the end of the local calendar month in the executor's time zone, written in UTC. `cap.scope` is
  `executor`: the cap counts the spend of this executor's ledger only (as the app does today, 6.4). `left_usd` is the cap
  minus spent minus reserved; the app's own jobs can still pass it a little (6.4). `app_ceiling` is the token's own monthly
  ceiling (8.2).
- Never in this answer: a key, a token, the provider account's email, a ledger line or any text.
- **Pinned in T12 (09.12, `Fixtures/pb162_routes_fixtures.json`).** All six routes are listed, the person's chain first and
  then the rest in the default order. Every route object has the same keys: `route`, `kind`, `connected`, `usable`,
  `state`, `reason`, `retry_at`, `windows`, `cap`, `app_ceiling` (the token's figures on the three key routes, never
  null there: a token with no ceiling set shows all four figures at 0; null elsewhere), `model` (the local model, null elsewhere) and `rejected_status` (401 or 403 with `key_rejected`, else
  null). The state is the first that holds: `not_connected` with `unsupported_platform` (a plan route that is not
  connected on an executor that is not the person's Mac, section 9), `not_offered` (also a connected plan route off the
  Mac, the same `provider_terms` the call gate gives, 11.2), `not_connected` (`no_key` for a key route, `missing` for
  the others), `key_rejected`, `out` from `RouteState` (a down entry whose `until` has passed counts as up, as in the app),
  `out` with `limit` from `ai-accounts.json` (limited, or a window at 100%; `retry_at` is the account's `until`, else the
  reset of the fullest window), `capped` (`left_usd` at 0, spent plus reserved, the same test as the spend book;
  `retry_at` is `cap.resets_at`), `alert`, `ok`. `usable` is true for `ok` and `alert`, and on a key route only while
  the token's `app_ceiling` has room (`left_usd` above 0; a new token's ceiling is 0, 8.2, and no ceiling given counts as 0, as
  `SpendBook` and the call gate read it), so the signed answer never
  says usable where the spend book refuses. A reason outside the engine's words is null. Windows past their reset are
  dropped (`AIAccountUsage.current`), and only the window names the engine writes (`five_hour`, `seven_day`, `<n>m`) pass.
  `cap` is null when the provider has no limit; a cap given as a bare number (the engine's `provider_caps` form) is a
  limit with `alert_percent` null. Money is rounded to 6 places. Times are UTC ISO 8601, whole seconds, `Z`.
- **The signed answer (T12).** `{"token_id", "executor_id", "body", "signature"}`: `body` is the JSON text of the routes
  object as a string, sent and verified as these exact bytes (never re-serialized); `signature` is Ed25519 (base64) over
  `pacenote/v1/ai/routes`, then `token_id`, `executor_id` and the UTF-8 body, each with a 4-byte length prefix. The
  token is bound because `app_ceiling` is per token. A verifier checks the signature before it parses the body and
  refuses a body whose `executor.id` is not the executor it asked.
- This answer carries no question text, so it is not sealed; it is signed with the executor's signing key from the token
  string (8.1) so a client app can tell the server did not change it. Being clear, it lets the server see route states and
  spend figures (numbers, no text); decision 4 (b) keeps it clear and signed on purpose. The server caches it for at most 30 s (`as_of`); `GET /v1/ai/routes` needs the token's
  server bearer only.

### 6.2 An ask that does not answer

A problem body like the ones the app already parses (`PacenoteServer`: `type`, `title`, `status`, extra fields):

| `type` | HTTP | Meaning | Extra fields |
|---|---|---|---|
| `route_exhausted` | 429 | every allowed route is out or capped | `routes`, `retry_at` (the earliest) |
| `paid_fallback_not_allowed` | 409 | the only route left is per-token and the mode or the person's setting forbids it | `would_use`, `cap`, `retry_at` of the free routes |
| `monthly_cap_reached` | 429 | the chosen key route is at its cap (spent plus reserved) and nothing else is allowed | `cap` |
| `app_ceiling_reached` | 429 | the token's monthly ceiling for key routes would be passed | `app_ceiling` |
| `ask_result_gone` | 409 | 5.6 | `ask_status`, route, attempts, usage, `billed` |
| `ask_outcome_unknown` | 409 | 5.6 | last route, `billed_possible` |
| `idempotency_conflict` | 422 | 5.6 | none |
| `request_unauthenticated` | 401 | the proof or the seal does not check out, or the token is unknown to the executor (8.3) | none |
| `request_expired` | 401 | `issued_at` outside `ask_clock_skew` | `executor_time` |
| `no_route_connected` | 409 | no route is connected | none |
| `executor_offline` | 503 | 4.4 | `last_seen_at`, `retry_after` |
| `executor_busy` | 503 | 4.4 | `retry_after` |
| `consent_revoked` | 403 | switch off or token revoked | none |
| `scope_missing` | 403 | the token has no `ai:ask` | `required` |
| `two_factor_enrollment_required` | 403 | as for any route of such an account today | none |
| `input_too_large` | 413 | over the input limit | `limit` |
| `rate_limited` | 429 | the token asked too often | `retry_after` |
| `route_timeout` | 504 | a passing error that did not clear | none |

A passing provider error is retried as the app does it; `route_exhausted` is answered only after the chain was tried.

**Which problems the server sees** (one rule, 4.1 points here):

- **Clear, made by the server**: `executor_offline`, `executor_busy`, `consent_revoked`, `scope_missing`,
  `two_factor_enrollment_required`, `rate_limited`, and `input_too_large` when the sealed body is over `max_sealed_bytes`.
- **Clear, made by the executor before it trusts the request**: `request_unauthenticated` and `request_expired`. There is no
  trusted `reply_key` yet, so they cannot be sealed; they carry no detail beyond the table.
- **Sealed, made by the executor after seal, proof and skew pass**: every other row, and `input_too_large` by characters.
  The server sees only the outer HTTP status. This includes `executor_busy` when the executor makes it (T15: a `local`
  ask during a call, a preparation or a Meeting Sheet build, a full ask queue, an ask record that cannot be written);
  the server's own `executor_busy` stays clear. The same holds for `rate_limited`: the server's own (T19 per token, and
  a full queue of one executor in the hub) is clear; the executor's daily number of asks per token (T20, PB-412) is
  sealed, with `scope: "day"` and `retry_after`.

### 6.3 The call gate: "same fallbacks" against "never a silent switch to paid credits"

The app's default chain goes `code, codex, api, ...`: from a plan account to a paid key automatically, because the person
chose that in Settings and sees every switch. For a /v1 ask an app is asking, not the person at the Settings screen. This section is the **only**
definition of what an ask may call; 5.1, 8.2 and the tests point here.

**One gate, before every provider call.** `gate(route, kind)` runs in front of every `leg.complete` of an ask, whatever
the path: the first route `_pick_chain` picks (which may already be a later route), the outage switch of `_complete_chain`,
the `quota_error` pass, a recheck `probe()` from `_recheck`, and any other call the engine adds later. A call the gate
refuses is not made; it is an `attempts[]` entry with `result: "refused"` and the route's `RouteState` is not touched (the
order is filtered, the legs are not removed, so no `no_key` or `missing` mark is written for a refused route).

A route is **paid** when it is `api`, `openai` or `gemini`; **free** when it is `code`, `codex` or `local`. The gate allows
a call when every line below holds:

| Check | Rule |
|---|---|
| Provider terms | a plan account route (`code`, `codex`) only when `apps_plan_accounts` is on for that route. It has two layers and both must be on: the release value in `rules/` (on for `code` and `codex`, so one release can switch it off if a provider objects; there is no value for `gemini`, it has no plan route) and the person's own switch per route, **off by default**. The call itself must run on the person's own Mac through the official, unmodified CLI the person signed in to (11.2); the gate never passes a credential |
| Token routes | the route is in the token's allowed routes (8.2) and in `routes` of the request, if given |
| Mode `chosen_only` | the route is the chosen route for `ask` |
| Mode `free_only` (default) | the route is free, or it is the chosen route for `ask` (the person picked it, so it is not a switch) |
| Mode `chain` | as `free_only`, plus a paid route that is not the chosen one only when the token has "Apps may use my API keys" on (off by default) |
| Kind `probe` on a paid route | allowed only on a route the call itself would be allowed on; a probe is a paid call and is reserved like one |
| Spend (paid routes) | a reservation under 6.4 succeeds for the provider cap and the token's `app_ceiling` |
| Economy mode, rejected key, consent | as for any job today |

The same table decides `paid_fallback_not_allowed`: when the order has no allowed route left and the next route the app
itself would use is a paid route the gate refused, the answer is 409 with that route as `would_use`. A person with only an
API key chosen for `ask` gets an answer under `free_only` within the cap, as AC1 requires; the token screen shows that the
chosen key route is in the token's allowed routes. Default allowed routes of a new token: the routes the person has not
marked "never for apps"; a key route is a separate tick. Decided: decision 2 (b).

With `apps_plan_accounts` off, "free" for an ask means `local` only, so under `free_only` an app gets the local model and the
chosen key route (within the cap and `app_ceiling`), and a plan route in the order is an `attempts[]` entry with `result:
"refused"`. When nothing allowed is left, the answer is `route_exhausted` or `paid_fallback_not_allowed` as above; a refused
plan route is never a `would_use`, because a plan route is never a paid switch target: the person turns it on in Settings, not per ask.

### 6.4 Spend authority (one executor, one book)

- **Where the remainder is reconciled.** A token belongs to one executor (8.1), and that executor's spend book is the only
  authority for every paid call of its asks: the provider cap (as today, scope `executor`) and the token's `app_ceiling`.
  The server holds no spend figure (AC3, and no new limit). A person who uses the same API key on a Mac and on a Windows
  executor has two caps, one per executor, as two Pacenote installs have today; `cap.scope` says so. Decision 13 (a) keeps
  this per executor in PB-162; an account-wide cap is its own task if people use one key on two computers.
- **How concurrent asks see each other.** Before a paid call the executor takes a file lock on the spend book, reads the
  ledger fresh (not the 30 s `ProviderCaps` snapshot, which is also dropped after every ledger write of this process),
  adds the open reservations, and reserves the call's worst case: the input tokens counted from the messages plus
  `max_output_tokens`, at the model's price. It refuses when `spent + reserved + worst > cap` (or the ceiling). After the
  call it writes the ledger row with the real cost and drops the reservation in the same lock. Reservations live in
  `state/ai-reservations.json` (numbers only) and one left by a crash counts at its worst case until the month ends or the
  person clears it in Settings > Usage, so a crash never lets spend pass the cap.
- **What still overshoots.** The app's own paid jobs (preparation, after-call, tips on a key) keep today's behavior: they
  check the cap against the `ProviderCaps` snapshot, up to 30 s old, and do not see reservations. So the cap can still be
  passed by the paid calls the app's own jobs make within that 30 s window, as today; asks alone never pass it. Bringing
  app jobs under the spend book would change today's behavior for every job and is left out of PB-162 (a follow-up if
  wanted). A probe of an ask on a paid route is reserved and gets a ledger row (today `probe()` writes none).
- `app_ceiling` of 0 means **no paid use by that app** (unlike a provider cap of 0, which means no limit).

## 7. API shape (additive /v1, AC5)

New paths only; no existing path, field or status changes:

| Method and path | Purpose |
|---|---|
| `GET /v1/ai/routes` | route states, windows, caps, reset times (6.1) |
| `POST /v1/ai/asks` | ask (5.1, 5.5) |
| `GET /v1/ai/asks/{request_id}` | the sealed result (poll, memory 120 s) |
| `DELETE /v1/ai/asks/{request_id}` | cancel; carries a proof over `request_id` and `cancel` that the executor checks (8.3) |
| `GET /v1/ai/executor` (WebSocket upgrade; T5 closed "or long poll") | the executor's connection; Pacenote installs only |
| `GET`, `POST /v1/ai/tokens`, `DELETE /v1/ai/tokens/{id}` | client app tokens (8.1) |
| `GET`, `PUT /v1/ai/consent` | the person's switch and settings (8.2) |

Proposed tests of additivity: a client that never calls these paths behaves as before; `/v1/me` gets no new required field
(an optional `ai.relay` object an old app ignores); `/v1/auth/*`, `/v1/devices` and the 15-minute and 60-day token rules are
unchanged; new problem `type` strings are new strings only.

Proposed CHANGELOG entry (Unreleased, written in the build step, not now):

> **Apps built on Pacenote can use your AI routes through /v1 (PB-162).** New, additive `/v1/ai/...` routes: ask a question
> through the AI routes of your Pacenote (the model on your computer, your Claude or ChatGPT account, an API key with a
> monthly limit), read each route's limits and reset times, and manage app tokens. The question runs on your own computer,
> never on the Pacenote server, which only passes it on encrypted and cannot read it. Nothing existing in /v1 changed. Off by default:
> Settings > Account > Apps.

## 8. Tokens, consent, rights (AC3)

### 8.1 Tokens

Today's tokens are bound to a device of the Pacenote app. Decided (decision 7 (a)): a separate **app token** the
person creates in Settings > Account > Apps of an executor (name, scopes, expiry), revocable one by one, with its last-used
time. Scopes `ai:ask` and `ai:read` only; nothing else in /v1 accepts it. Created and revoked only from a signed-in Pacenote
install after the person confirms (Touch ID where available, a 2FA code when the account has 2FA). It carries the person's
id and rights and never exceeds them.

**A token belongs to the executor that created it.** The executor makes a random token secret and shows the person, once,
a token string for the client app (copy or QR, on the screen of that computer, never sent through the server) holding:
`token_id`, `executor_id`, the token secret, the executor's long-term encryption public key (for the seal) and its
signing public key (for the routes answer, 6.1). From the secret two keys are derived
(HKDF with distinct labels): the **server bearer** (the server stores only its hash, registered by the executor over its
signed-in connection) and the **request key** (never sent to the server; the executor keeps it in the Keychain, the client
app keeps the secret). A Windows executor makes its own tokens; one token never spans two executors (decision 5 (a)). The
alternative, letting a host app of `PacenoteCalls` use the Pacenote app's own session, gives that app every scope of the
person's session (calls, delete data); rejected by decision 7.

**Pinned in T14 (24.12), `AppsTokens`.** The server bearer as the text a client app sends is the lowercase hex of its 32
bytes (64 characters: no dot, never `pna_`); the server stores the lowercase hex SHA-256 of that text (`bearer_hash`). The
token string is `pnat1.` (the prefix the phone's parser, server `phone/askcrypto.js`, already reads) followed by base64url (no padding) of a JSON object with exactly five members: `token_id`
(set by the server at registration), `executor_id`, `secret` (32 bytes), `enc_pk` and `sign_pk` (32 bytes each, base64url).
The executor makes its identity once (`ex_` and 16 hex characters, an X25519 key, an Ed25519 seed). Its private keys and the
request key of every token live in one dedicated Keychain item per Pacenote account (not the combined secrets item), read
at each use, never cached. Create: confirm, secret, split, register the hash, keep the request key under the server's id (when
that fails the token is revoked on the server and no string is returned), return the string once. Revoke: confirm, delete the
request key, then the server (a 404 counts as done).

### 8.2 Consent and per-token settings

- Off by default (decision 11). The first time the person opens Settings > Account > Apps, a one-time explanation says
  what leaves the computer (the question and the answer, through the server encrypted so it cannot read them, then to the
  provider of the answering route) and that an app can use the person's plan limits (only for a plan route the person turned on, `apps_plan_accounts`, off by
  default; it runs on this Mac through the official CLI the person signed in to, and Pacenote never reads or forwards that
  sign-in) or, when allowed, their API money. "Let apps use my AI routes" stays off until the person turns it on.
- Per token: allowed routes, whether a per-token route may be a switch target (default off), a daily number of asks, a
  monthly USD ceiling for key routes the app may spend (`app_ceiling`; default 0 unless the person sets it, so a key route
  ticked for a token needs a ceiling too). Kept on the executor and enforced by its spend book (6.4).
- Plan routes (decision 1, 11.2): one switch per plan route, `code` and `codex`, in the same screen. It is a setting of the
  person on this executor (not per token), off by default, kept on the executor and read by the call gate (6.3) together with
  the release value in `rules/`. There is no switch for Gemini. Turning it on shows the 11.2 text.
- A list of the last 24 hours in the app (token, time, route, switches, tokens, cost, status, never the text), from
  `state/ai-asks.jsonl` on the executor.
- Revoking a token or turning the switch off stops the next ask and closes the executor's connection to that token within 5 s.

### 8.3 Rights and trust

The server derives the person from the token's server bearer and a request never names another person. An organization's
rules (per docs, policy and quotas by role) may only narrow the feature: an organization admin can turn it off for members,
never on (decision 9); when off, the server answers `consent_revoked` and the executor's switch shows "turned off by your
organization". The threat model includes a relay
that is compromised or curious, so the executor never trusts the server's word that a request came from a client app:

- **Seal (confidentiality, phase 1).** The plaintext of 5.1 is sealed to the executor's public key from the token string;
  the result is sealed to the one-time `reply_key` the client app put inside the request. Required properties: public-key
  authenticated encryption with a fresh ephemeral key per message, the outer `token_id` and `executor_id` bound as
  associated data, and no key that opens a message ever held by the server. Candidate construction: HPKE (RFC 9180) base
  mode with X25519, HKDF-SHA256 and ChaCha20-Poly1305 (CryptoKit has HPKE on macOS 14, the app's minimum per
  `app/Package.swift`). Support on Windows and in client app languages is not checked in this step; it is the first item
  of the phase 1 spike. The executor's public keys come only from the token string, so a server cannot swap them.
  **Chosen in T1 (06.12):** HPKE base mode with X25519, HKDF-SHA256 and ChaCha20-Poly1305, single shot, wire `enc` (32 bytes)
  then the ciphertext, base64. The outer `token_id` and `executor_id` are bound through the HPKE `info` (a label for the
  purpose, `pacenote/v1/ai/ask` or `pacenote/v1/ai/result`, then each id with a 4-byte length prefix) and the AEAD
  associated data is empty, because the single-shot HPKE of the Python library takes no associated data; the effect is the
  same: a message re-addressed to another token, executor or purpose does not open. Swift: CryptoKit (macOS 14). Python
  reference client: `cryptography` 47.0.0 or later (pyca, its `hpke` module appears in 47.0.0), in
  `spikes/m0/livetips_m0/apps_crypto.py`. Token split: HKDF-SHA256, empty salt, labels
  `pacenote/v1/ai/token/server-bearer` and `pacenote/v1/ai/token/request-key`, 32 bytes each. Proof input: the label
  `pacenote/v1/ai/proof`, then `token_id`, `executor_id`, `client_request_id`, `issued_at`, `reply_key` and SHA-256 of the
  rest of the body, each with a 4-byte length prefix. **The rest of the body (T13, 10.12)**, `apps_seal.body_rest`: the
  ask fields of 5.6 of the parsed request, each string UTF-8 with the same 4-byte big-endian length prefix:
  `lp(job) || u32(count of messages) || lp(role) lp(content) per message || lp(max_output_tokens in ASCII decimal) ||
  lp(fallback.mode) || routes`, where routes is `0x00` for null, else `0x01 || u32(count) || lp(route)` per route. An
  omitted `fallback` is `free_only` and proves the same; `routes: null` and `[]` differ; no JSON form is hashed, so a
  client app in any language can rebuild it (a vector with non-ASCII text, a quote, a newline and a slash is in
  `test_apps_seal_pb162.py`). `reply_key` is base64 (standard, padded) of a 32-byte X25519 public key and enters the
  proof as that text; `proof` is base64 of the HMAC. CryptoKit
  Ed25519 signatures are randomized, so the two sides compare by verifying, not by bytes. The shared vectors are
  `Fixtures/pb162_crypto_vectors.json` (made by `spikes/m0/tests/pb162_vector_gen.py`, an RFC 9180 seal written by hand and
  checked against RFC 9180 A.2.1; the Swift part recorded from a CoreChecks run on the Mac).
- **Proof (origin of each request).** Inside the seal, `proof` is an HMAC-SHA256 with the token's request key over
  `token_id`, `executor_id`, `client_request_id`, `issued_at`, `reply_key` and a hash of the rest of the body. The server
  never holds the request key, so it cannot make a request, change one, or move one to another token or executor. The
  executor refuses with `request_unauthenticated` when the token is not one it made, the proof fails or the seal does not
  open.
- **Replay.** Checked in the order of 5.6: seal, proof, then `issued_at` within `ask_clock_skew` (5 min) of the executor's
  clock, then the ask record (24 h, far longer than the skew). A replayed copy is therefore either too old or a retry of a
  known id, and it never reaches a provider a second time.
- **Revoke.** Revoking a token deletes its request key on the executor first, so a revoked token is refused even if the
  server keeps relaying it.
- `GET /v1/ai/routes` carries no text and needs the server bearer only; the executor signs its body with its signing key
  (Ed25519 is the candidate), whose public half is in the token string.

Rate limit per token: 30 per minute and 500 per day (decision 8, defaults the person can lower), counted on the server
from clear metadata.

### 8.4 What is stored, and how AC3 is read

AC3 "nothing is stored beyond what the app stores today" is read as: **no text of a question or an answer is stored anywhere
new**, and the only new records are the token, consent and counter records needed to run the feature (decision 10: the owner
confirmed this reading on 04.12).

| Where | What | How long |
|---|---|---|
| Server memory | the sealed request and the sealed result (ciphertext only) | 30 s queued, 120 s unread, then dropped |
| Server Postgres | token record (hash of the server bearer, name, scopes, executor id, created, last used), consent flags, counters per token and day | until revoked or `DELETE /v1/me` |
| Server logs | time, token id, executor id, outer status, sizes, duration | the existing log rule |
| Executor memory | the sealed result, for a retry (5.6) | `ask_result_hold`, 10 min |
| The executor, on disk | `state/ai-asks.jsonl` (ids, hash of the ask fields, status, route, attempts, usage; no text) for 24 h, `state/ai-reservations.json` (numbers only), the token's request key in the Keychain, `ai-switches.jsonl`, and the ledger rows a billed ask gets, with `job: "ask"` | as the app keeps its state today; the ask record 24 h |
| The client app | whatever it does with the answer | outside Pacenote; the Apps screen says so |

## 9. Windows client (AC4)

- The contract is about an **executor**. It must: sign in to the person's Pacenote account, hold the routes, run the engine
  entry for `ask`, open the outbound connection, apply consent, caps and chain, write the ask log. Nothing in it names macOS.
  The Keychain, Application Support and the Claude Code and Codex CLIs have Windows counterparts to be confirmed in the Windows
  client's own spike.
- Per platform: `code` and `codex` need the vendors' CLIs on that OS; `local` needs Ollama on that OS; key routes work
  anywhere. A route the platform cannot run is `not_connected` with `reason: "unsupported_platform"`.
- **Decided (decision 5 (a)): the Windows client is its own executor** (own routes and limits, the same Pacenote account).
  Plan routes (`code`, `codex`) for apps on a Windows executor are not covered by the owner decision of 05.12 (11.2) and stay
  off until the owner says otherwise.
  Using the person's Mac as a second executor (option (b)) is a later task, only if people ask. A person signed in to one Claude account on both computers shares
  one plan limit; each executor reports the windows it saw with its `as_of`. An API key used on both has one cap per
  executor (`cap.scope: "executor"`, 6.4), as decided (decision 13 (a)).
- The seal and the proof (8.3) must be available on Windows before the Windows executor ships (phase 1 spike item).
- The engine is Python (`livetips_m0`) and Swift today. The entry's JSON of 5.1 and 5.5 is the only interface, so the Rust core
  can replace the entry without a /v1 change (owner decision 30.11).

## 10. Security and privacy

- **A token is stolen**: only `ai:ask` and `ai:read`, per-token ceilings, expiry and a revoke button; the worst case is the
  person's plan limits and, only if allowed, capped API money.
- **The server reads a question**: not possible, the server holds only ciphertext and no key that opens it (8.3, phase 1).
  Checked by a recording relay test and a canary test (13).
- **The server forges, changes or replays an ask**: refused by the executor (proof, `issued_at`, ask record; 8.3, 5.6).
- **A retry pays twice**: never; the executor's record answers a retry without a provider call (5.6).
- **Concurrent asks pass a cap**: reserved under one lock per executor (6.4); asks alone never pass it, the app's own jobs
  can as today (30 s snapshot).
- **A client app tries to reach files or data**: the ask is text in and text out, no tools, nothing added (5.4).
- **Prompt injection through the question**: the executor runs it like a typed question with no tools and no files, so there is
  nothing to exfiltrate beyond what the client app sent.
- **Another person's executor**: the server matches executor and token by person id; row-level security (per docs) on the new
  tables; an isolation test (token of Mike, executor of Emily) is a phase 1 test.
- **Abuse of the person's computer**: concurrency 1 per route, queue of 5, no `local` ask during a call, daily number.
- **Secrets**: variable names only in docs and rules (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` as the existing
  child-process names); never in an answer, a log, a problem body or the Apps screen. A provider's message is never forwarded
  raw: `type` and reasons are fixed codes.

### 10.1 Proposed PRIVACY and TERMS text (not applied in this step; EN and UK in the build step)

`PRIVACY.md` line 11 begins "Text leaves the Mac only to services you set up with your own keys or accounts". With this feature
the question and answer also pass through the Pacenote server, so that sentence is no longer true as written when Apps is
on, and line 23 ("Otherwise nothing is sent to the author") needs the same exception. Proposed: a new bullet after line 11 and
an edit of both lines:

> **Apps you allow (off by default).** If you turn on Settings > Account > Apps, an app you give a Pacenote app token to can
> send a question to your Pacenote, which answers it on your own computer with the AI route you set (the model on your
> computer, your Claude or ChatGPT account, or your API key). The question and the answer pass through the Pacenote server
> encrypted so that only the app and your computer can read them; the server cannot read them and does not store them. The
> question goes to the
> AI provider of the route that answers, under your own account or key. You see every request in Settings > Account > Apps and
> can turn it off or remove a token at any time.

Line 11 gets "...and, if you turn on Apps, the Pacenote server passes your apps' encrypted questions and answers on without
being able to read them (see below)". Line 23 gets the same words in its list of exceptions.

`TERMS.md`, a new short clause:

> **Apps and AI limits.** You are responsible for the apps you allow to use your AI routes, for their use of your accounts and
> API keys and for staying within the terms of those AI providers. Pacenote does not raise your providers' limits and does not
> use your accounts for anyone else. A plan account (Claude or ChatGPT) is used for an app's question only if you turned that
> route on, only on your own Mac and only through the official command-line tool you signed in to yourself; Pacenote never
> reads or passes on that sign-in.

## 11. Provider terms (a gate before any build)

`rules/ai.yaml` (`call_agent`) keeps the Claude account out of the Claude Agent SDK session and lets only the API key pay,
citing "Anthropic's terms for products built on the SDK". That shows providers draw a line between a person's own use of a
plan account and a product that uses it for others. Task T0 (04.12) could not read the pages; the pages were read on 05.12 and task T0b records the
result below. This was decision 1 and the first phase gate.

Decided 04.12 (decision 1) and amended 05.12 by the owner (client) on the verdicts of 11.1: the plan routes `code` and `codex`
are offered to apps only in the way of 11.2, behind `apps_plan_accounts` (6.3, defined in 11.2): per route, a release value
in `rules/` and the person's own switch, which is off by default.
Gemini has no plan route for apps. The build does not wait for a "yes": phase 1 is built and tested with the flag off and on.

### 11.1 Result of tasks T0 and T0b (pages read 05.12.2026)

The pages were fetched on 2026-12-05. The clause column states the clause in short; it is a paraphrase, not a quotation.

| Provider | Document (URL, document date) | Date read | Clause | Verdict | `apps_plan_accounts` |
|---|---|---|---|---|---|
| Anthropic | Claude Code docs, Legal and compliance, section Authentication and credential use (https://code.claude.com/docs/en/legal-and-compliance, no date); Consumer Terms, sections 2 and 3 (https://www.anthropic.com/legal/consumer-terms, effective Oct 8 2025) | 2026-12-05 | Third-party developers may not route requests through Free, Pro, Max or Ultra plan credentials on behalf of their users; products built on the Agent SDK should use API key authentication; no intermediating Claude.ai credentials. The Consumer Terms forbid automated access except through an API key and forbid making the account available to anyone else. | not allowed | `code`: off by default, the person turns it on (11.2) |
| OpenAI | Terms of Use (https://openai.com/policies/terms-of-use/, effective Jan 1 2026) | 2026-12-05 | Reusing the Codex CLI sign-in is not allowed: no sharing of credentials and no programmatic extraction of Output. An official route exists, Sign in with ChatGPT for participating apps (https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites, https://developers.openai.com/siwc/quickstart): a limited trial for selected partners, with the app's own client ID. | not allowed | `codex`: off by default, the person turns it on (11.2) |
| Google | Gemini CLI terms and privacy page (https://geminicli.com/docs/resources/tos-privacy, last updated Apr 10 2026) | 2026-12-05 | Reaching the services behind Gemini CLI from third-party software with the CLI's OAuth is a violation and can lead to suspension; the page names this use explicitly. | not allowed | no plan route for apps, off and not offered |

The verdicts say the providers' texts do not allow third parties to route requests through a person's plan account. They do not
say whether a person's own use of their own CLI, started from their own apps on their own Mac, is covered; that is what 11.2
accepts.

### 11.2 Owner decision 05.12 and the rule it sets

OWNER (client) DECISION 05.12, on the verdicts above: Pacenote itself already runs on the person's own plan accounts the same
way (`rules/ai.yaml` route `code`: the official, unmodified Claude Code CLI signed in by the person on their own Mac; ChatGPT
through the official Codex CLI with `forced_login_method=chatgpt`). The owner wants the AI routes for other apps to work
exactly like that and no other way. So a plan route is offered to an app only when all of these hold:

- the ask runs on the person's own Mac (the executor, 4.1) through the official, unmodified CLI that the person signed in to
  themselves;
- the ask is made by the person from their own apps, with a token the person created (8.1);
- Pacenote never reads, copies, stores or forwards CLI credentials or session tokens, and the server never sees them;
- `apps_plan_accounts` is on for that route (defined below);
- there is no plan route for Gemini: Google names this use a violation. API-key and local routes work as before.

**`apps_plan_accounts`, defined once.** Per plan route (`code`, `codex`; no entry for `gemini`) it has two layers:
the release value in `rules/` (on for `code`, on for `codex`; a release sets it off if a provider objects) and the
person's switch for that route (a setting of the executor, off by default, 8.2). The effective state is on only when both are
on; when either is off the route is `not_offered`, still with reason `provider_terms`.

Plan routes for apps on a Windows executor (section 9) are not covered by this decision and stay off until the owner says
otherwise.

**Risk accepted by the owner.** The Anthropic and OpenAI texts are aimed at developers who route their users' requests through
plan accounts. Pacenote's existing use is the same pattern as the one now offered to apps: the person's own CLI, on their own
Mac, signed in by them. The owner accepts the risk that a provider reads it differently. The plan routes stay behind
`apps_plan_accounts` (on per route by the person, off by default), so they can be switched off in one release if a provider
objects; the API-key and local routes are not affected.

**Later route.** OpenAI Sign in with ChatGPT (the participating-apps program, 11.1) is the official way for an app to use a
person's ChatGPT plan. It is a later route, not part of PB-162: it needs a partner trial and the app's own client ID.

Effect while a route's flag is off: `GET /v1/ai/routes` shows it as `not_offered` with reason `provider_terms` (6.1); a
`free_only` ask can use only `local` and the chosen key route (6.3). Pacenote's own jobs keep using the accounts as today. T8
takes the per-route values from this section.

## 12. Phases

| Phase | Scope | Gate |
|---|---|---|
| 0 | Decisions 1 to 14 answered (done 04.12, section 15); provider terms read (11, tasks T0 and T0b, done 05.12) and the `apps_plan_accounts` rule set (11.2) | the owner's decision of 05.12, recorded in 11.2 |
| 1 | In the order of decision 12, three blocks: (1a) spike: HPKE and HMAC on macOS 14 and in the reference client, a `RoutedProvider` call recorder; (1b) server with a fake executor; (1c) Mac executor. Server: tokens, consent, `GET /v1/ai/routes`, `POST /v1/ai/asks`, the in-memory queue of ciphertext, the executor connection, an OpenAPI file for the new paths. Mac executor: seal and proof (8.3), the engine entry for `ask` with the call gate (6.3), the spend book (6.4), the ask record (5.6), limits as data, Settings > Account > Apps, i18n en and uk, docs EN and UK, PRIVACY and TERMS EN and UK, CHANGELOG | tests of section 13 green; server isolation tests; security review (claude-security, Snyk per the team rules) |
| 2 | Rate limits, busy and offline states, organization off switch (decision 9), token screen polish | tests of 13 still green |
| 3 | Streaming (sealed events); a sample client in `Samples/` | a client app end to end on a real account |
| 4 | Windows executor with its own routes (decision 5 (a)); the same-computer fast path (4.3, decision 6) | the Windows client's own spike |

Task by task, with order and dependencies: section 16.

## 13. Test plan per acceptance line (nothing is run in this step)

No test was added or run for this spec: there is no code. For the build step:

| Line | Test | Where |
|---|---|---|
| AC1 | `AIChain.order` and `chain_order` for job `ask` equal those for `prep` on the same inputs (list, connected set, `local` last, `auto` off gives the chosen route only); both accept the job name `ask` | CoreChecks `aiRoutesPB162`, pytest |
| AC1 | One ask through `RoutedProvider` with a fake first provider failing with each `OUT_REASONS` phrase goes to the next route and returns `attempts` with that reason; a plain timeout and a short 429 do not switch | pytest `spikes/m0/tests/test_ask_route.py` |
| AC1 | The request and result JSON (5.1, 5.5) round-trips between the Swift and the Python entry from one fixtures file | CoreChecks and pytest |
| AC1 | A person with only a key route chosen for `ask`, ticked for the token with an `app_ceiling` above 0, gets an answer under `free_only` within the cap; with `app_ceiling` 0 the answer is `app_ceiling_reached` and the key leg gets 0 calls | pytest |
| AC2 | `GET /v1/ai/routes` built from `RouteState`, `ai-accounts.json` and `ProviderCaps` fixtures: windows, `retry_at` equal to `until` or `checked + 900`, `cap.left_usd`, `alert` at the share, `capped` at the cap, `resets_at` at the local month end (a month-end and a time zone fixture) | pytest and CoreChecks |
| AC2 | Call gate, counted on the calls themselves (fake legs that count `complete`, not an empty ledger): with `free_only` and `chosen_only`, a non-chosen paid leg gets **0** calls on each path: (a) the chosen route already marked out so `_pick_chain` starts later, (b) an outage switch in `_complete_chain`, (c) a `quota_error` pass, (d) a paid route out with its recheck due, so `_recheck` would `probe()`; the refused route's `RouteState` is unchanged; the answer is 409 `paid_fallback_not_allowed` with `would_use` | pytest `test_ask_gate.py` |
| AC1, AC2 | Provider terms flag (decision 1, 11.2): the person's switch is off by default; with `apps_plan_accounts` off (the person's switch or the release value), `code` and `codex` legs get **0** calls on every path of the row above, each is an `attempts[]` entry `refused`, `GET /v1/ai/routes` shows them `not_offered` with reason `provider_terms`, and an ask with `prep` on `code` is answered by `local` or the allowed key route; with the person's switch on for `code` only, `code` answers and `codex` stays refused; the release value off overrides the person's switch; there is no `gemini` plan route; no credential or session token appears in a request, a result, a log or the ask record; the app's own `prep` job is unchanged in every case | pytest `test_ask_gate.py`, CoreChecks |
| AC2 | With mode `chain` and the token setting on, the paid leg gets exactly the calls the app would make, each in `attempts[]` with `paid: true`; with the setting off, 0 calls | pytest |
| AC2 | All routes out gives 429 `route_exhausted` with each route's state; a capped key route gives `monthly_cap_reached`; a rejected key shows `rejected` 401 | pytest |
| AC2 | Spend book: two asks at once against a cap with room for one worst case: exactly one paid call, the other `monthly_cap_reached`; the same for `app_ceiling`; a ledger row written by another process is seen by the next reservation (no 30 s stale read); a reservation left by a killed process still counts | pytest `test_ask_spend.py` |
| AC2 | Retry, each retry a fresh request (new `issued_at`, `reply_key`, proof) with the same `client_request_id` and ask fields: within the hold it gets the same answer sealed to the new `reply_key`; after the hold (11 min, with a fake clock) and separately after an executor restart it gets 409 `ask_result_gone` with `billed`; a crash after `started` gives `ask_outcome_unknown`; in every case the provider call count stays 1 and the ledger has one row; the same id with other ask fields gives 422 | pytest `test_ask_retry.py` |
| AC3 | Isolation: a token of Mike cannot read or ask on the executor of Emily; an `ai:ask` token gets 403 on `/v1/me`, `/v1/calls`, `DELETE /v1/me` | server tests |
| AC3 | Relay blindness: an end-to-end test (reference client, a recording relay that keeps every byte both ways, a fixture executor) with a canary string in the question and a canary in the fake answer: neither canary, nor `client_request_id`, nor the route used appears in the recorded bytes, the relay's logs or its memory dump; the relay, given everything it stored plus the server bearer, cannot open the request or the result | pytest (reference client and fixture executor) and server test |
| AC3 | Canary: after an ask with a canary string, server logs, a Postgres dump and `ai-asks.jsonl` do not contain it | server test and pytest |
| AC3 | A dropped request (30 s) and an unread answer (120 s) leave the queue at length 0 | server test |
| AC3 | Request origin, each refused with `request_unauthenticated` and 0 provider calls: a token the executor never made; a request built by the relay with the right server bearer but no request key; a valid request with one byte changed by the relay; a valid request re-addressed to another `token_id` or `executor_id`; an `issued_at` 6 min old gives `request_expired`; a byte-for-byte replay of a valid request is a retry of a known id (5.6), 0 new calls | pytest |
| AC3 | Revoking a token or switching off refuses the next ask and closes the connection within 5 s | server test and CoreChecks |
| AC3 | Organization (decision 9): an admin setting can turn the feature off for a member (next ask `consent_revoked`), and no organization setting can turn it on for a member whose switch is off | server test |
| AC3 | Default off (decision 11): a new install and a new account have the switch off and no token; the one-time explanation shows once | CoreChecks |
| AC4 | The entry's JSON has no platform field except `executor.platform`; a fixture executor reporting `windows` without `code` shows `unsupported_platform` | CoreChecks and pytest |
| AC5 | A schema diff of the OpenAPI file (written in phase 1) against a snapshot of today's /v1 paths taken from the server at the start of phase 1 (no such file
was found in this repository): only added paths, no new required field in `/v1/me`; `CHANGELOG.md` Unreleased has the additive entry (grep in `tools/tests`) | pytest |
| Rules | The existing mechanical lint on added lines (no em dash, American example names, no key values) | existing step |

Manual after a build, by the owner or the harness appshots (never started from the agent sandbox): a real ask on each of the
six routes; a Claude account at its limit gives `limit` with its real reset time; a key at its cap gives `capped`.

## 14. Risks

| Risk | Effect | Handling |
|---|---|---|
| Provider terms forbid third-party use of a plan account | an account may be limited or blocked | terms read 05.12 (section 11, tasks T0 and T0b): not allowed for third parties; only the own-Mac pattern of 11.2, `apps_plan_accounts` off by default and per route, a release can switch it off; no Gemini plan route; risk accepted by the owner (decision 1) |
| The person's computer is off or asleep | asks fail often | clear states (4.4); decision 5 |
| A client app drains the plan limit the person needs for calls | the person's own preparation fails | per-token daily number, a visible log, the app's own jobs keep priority (separate queue) |
| HPKE or HMAC not available in a client app's language or on Windows | apps cannot ask | phase 1 spike; a reference client; RFC 9180 has several implementations, to be checked |
| The person loses the token string | the app cannot ask | make a new token; the string is never shown again by design |
| Executor clock wrong | asks refused as `request_expired` | `executor_time` in the problem; 5 min skew |
| Cap overshoot by the app's own jobs | a small overspend: their paid calls within the 30 s snapshot | same as today for app jobs; asks reserve and never pass it (6.4); bringing app jobs under the spend book is a follow-up |
| One API key on two executors has two caps | the person's real spend can reach the sum of both caps | `cap.scope: "executor"` in the data and on the Apps screen; decision 13 |
| One shared plan limit on two computers shows two figures | confusing numbers | each executor reports its own `as_of` |
| A retry after a lost answer cannot get the text back | the app must ask again | an explicit `ask_result_gone` with `billed`; never a silent second call |
| Windows CLIs behave differently | routes missing | per-platform route list; spike before phase 4 |
| Scope creep to the app's data (transcripts, memory) | privacy | out of scope, separate consent and spec |
| The `ask` job needs engine changes not yet checked (5.3) | more work than "thin" | phase 1 starts with a spike on `RoutedProvider` |
| The Rust move changes the engine | rework | the entry's JSON is the only interface |

## 15. Owner decisions 04.12

On 04.12.2026 the owner answered all 14 open questions, each as the spec recommended; decision 1 was amended on 05.12 (11.2).
Each line: the question, the decision, and what it changes in this spec. Every place that pointed to an open decision now states the decision.

| # | Question | Decision 04.12 | What it changes |
|---|---|---|---|
| 1 | Provider terms for third-party use of plan accounts (Claude, ChatGPT) | 04.12: read in phase 0; no or unclear means local and API keys only. **Amended 05.12** after the reading (all three "not allowed", 11.1): a plan route is offered only on the person's own Mac through the official unmodified CLI the person signed in to, for asks from the person's own apps; no credential is read, stored or forwarded; no Gemini plan route; the risk is accepted by the owner (11.2) | Rules flag `apps_plan_accounts` per plan route, off by default, the person turns it on, a release value can switch it off (6.3, 11.2); route state `not_offered` with reason `provider_terms` (6.1); a `free_only` ask with the flag off can use only `local` and the chosen key route (6.3, 5.2); a gate test for the flag off and on (13); tasks T0 and T0b before any code (16) |
| 2 | Paid fallback for a /v1 ask | (b): a paid route that is not the chosen one only when the token allows it and the request says `chain`; off by default. A key route that is itself the chosen route for `ask` is not a switch and answers within its cap | 5.1 default `free_only`; the gate table of 6.3 as written; the token setting "Apps may use my API keys" default off (8.2) |
| 3 | Job mapping | `ask` follows `prep` (chosen route and chain), no new setting in phase 1 | 5.2 as written; no Settings change for the chosen route of `ask`; with decision 1 a refused plan route is skipped, not replaced by a new setting |
| 4 | Server transit privacy | (b): the payload is sealed between client app and executor and every request carries a proof with a key the server never holds, from phase 1. Sub-choice: `GET /v1/ai/routes` stays clear and signed | 4.1, 5.1, 5.5, 8.3 as written; 6.1 stays clear and signed with the 30 s cache; relay blindness and request origin tests are phase 1 gates (13) |
| 5 | Where a Windows client's questions run | (a): its own routes only; (b) later if people ask | Section 9 states it; a token never spans two executors (8.1); the Windows executor in phase 4 has its own routes and caps |
| 6 | A same-computer fast path with no server | Yes, in phase 4, same payloads | 4.3 and the phase 4 row say "decided"; task T27 (16) |
| 7 | Who gets a token, and which token | (a): a separate app token made on the person's own Apps screen, scopes `ai:ask` and `ai:read`; no call data or project memory through it | 3.4 and 8.1 state it; reusing the Pacenote app's session is rejected; no public developer program (section 2) |
| 8 | Limits on asks | Accept the defaults as named parameters in `rules/`: 30 per minute and 500 per day per token, concurrency 1 per route, a queue of 5, 60,000 input characters, 800 default output tokens; the person can lower them | 5.3, 5.4, 8.3 state them as defaults; a `rules/` block for them (task T8) |
| 9 | Organizations | An organization admin can only turn the feature off for members, never on | 8.3 states it; the server answers `consent_revoked`; an organization test (13); task T21 in phase 2 |
| 10 | How AC3 is read | This reading: no question or answer text is stored anywhere new; token, consent and counter records are allowed | 8.4 says the reading is confirmed; the canary tests of 13 are the check |
| 11 | Default on or off | Off, with a one-time explanation when the person opens Settings > Account > Apps | 8.2 states it; a default-off test (13); the explanation text in the Apps screen task (T16) |
| 12 | Build order | Phase 1 in three blocks: the crypto and call-recorder spike, the server with a fake executor, then the Mac executor; the Windows executor after its own spike; each phase after the owner's OK | Phases table (12) and the task order of 16 |
| 13 | Monthly cap across executors | (a) per executor in PB-162, with `cap.scope: "executor"` visible; an account-wide cap as its own task if people use one key on two computers | 6.4 and 9 state it; the Apps screen shows the scope (T16) |
| 14 | Retry window and answer hold | Accept: ask record 24 h, sealed answer held in executor memory 10 min, clock skew 5 min, as named parameters in `rules/` | 5.6 and 8.3 as written; the `rules/` block of task T8 |

## 16. Implementation tasks

Each task is at most about one day of work for one executor. Rules for every task: the tests named in the task are written
first and fail on the code before the task; one task, one branch; docs EN and UK and i18n en and uk move together; the
task's own CHANGELOG line only when it changes something a person or a client app can see. **app** is this repository
(`app/`, `spikes/m0/`, `rules/`, `docs/`, `tools/tests`); **server** is the Pacenote server repository (not in this
repository; server tasks also get the Security role, per the team rules). No task starts before T0 and T0b are closed.

### Phase 0

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T0 | Read the current terms of Anthropic (Claude Code, consumer plans), OpenAI (Codex with a ChatGPT account) and Google for use of a plan account by another application on the person's behalf; write the result into section 11 (document, date, clause, verdict per provider) | app (docs only) | none | none (reading) | done 04.12 without web access (verdicts "unclear"); replaced by T0b |
| T0b | Record the verdicts read on 05.12 and the owner's decision of 05.12 in section 11 (table with document, URL, date read, clause, verdict; the own-Mac rule; risk accepted by the owner; Sign in with ChatGPT as a later route) and make the rest of this spec consistent | app (docs and `tools/tests/test_pb162_provider_terms.py` only) | T0 | the T0 test requires a read date and a non-empty clause per provider, and the risk paragraph | done 05.12; the owner's decision is recorded in 11.2 |

### Phase 1a: spike (decision 12, first block)

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T1 | Crypto spike: HPKE (X25519, HKDF-SHA256, ChaCha20-Poly1305) seal and open, HMAC-SHA256 proof, HKDF split of the token secret into server bearer and request key, Ed25519 signing; in Swift (CryptoKit, macOS 14) and in the Python reference client; one shared test-vector file | app | T0 | vectors: Swift seals, Python opens and the reverse; a changed byte fails; wrong associated data fails (the ids bound through the HPKE info, 8.3) | both directions green in CoreChecks and pytest; the chosen Python library named in this spec (done 06.12: `cryptography` 47 or later, 8.3) |
| T2 | Engine spike: `ask` accepted by `chain_order` and `chain_allowed` (or added to `JOBS`); a per-request recorder around every `leg.complete` (answer, probe, `quota_error` pass) | app (`spikes/m0`) | T0 | pytest `test_ask_route.py`: order for `ask` equals `prep`; each `OUT_REASONS` phrase moves on and is recorded; a timeout and a short 429 do not switch; a probe is recorded | green; findings that change 5.3 written back into this spec (done 06.12: `CallRecorder` and `RoutedProvider._call`, findings in 5.3) |

### Phase 1b: server with a fake executor (decision 12, second block)

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T3 | Snapshot of today's /v1 paths as an OpenAPI file, the new `/v1/ai/` paths added, a schema-diff test | server | T0 | schema diff: only added paths, no new required field in `/v1/me` | green; the OpenAPI file is the contract for T4 to T7 and T13 to T15 |
| T4 | Tokens and consent: tables (hash of the server bearer, name, scopes, executor id, created, last used), `GET`/`POST /v1/ai/tokens`, `DELETE /v1/ai/tokens/{id}`, `GET`/`PUT /v1/ai/consent`, row-level security | server | T3 | isolation (token of Mike, executor of Emily); an `ai:ask` token gets 403 on `/v1/me`, `/v1/calls`, `DELETE /v1/me`; `scope_missing`; consent off by default | green |
| T5 | Executor connection (`GET /v1/ai/executor`, WebSocket only, see the server's `openapi/v1-ai.yaml`) and the in-memory queue of ciphertext (30 s queued, 120 s unread), with a fake executor for tests | server | T4 | queue length 0 after 30 s and 120 s; nothing written to Postgres or logs but the clear fields; `executor_offline` with `last_seen_at` | green |
| T6 | Relay endpoints: `POST /v1/ai/asks`, `GET`/`DELETE /v1/ai/asks/{request_id}`, `GET /v1/ai/routes` with the 30 s cache; the clear problems of 6.2 (`consent_revoked`, `scope_missing`, `two_factor_enrollment_required`, `input_too_large` by `max_sealed_bytes`); revoke closes within 5 s | server | T5 | a canary in a fake sealed body never appears in logs or a Postgres dump; revoke test; executor id must match the token | green; security review of T3 to T6 (claude-security, Snyk) |

### Phase 1c: Mac executor (decision 12, third block)

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T7 | Engine entry for `ask`: request and result JSON of 5.1 and 5.5 as one fixtures file; Swift and Python round-trip; `AIChain.order` for `ask` equals `prep` | app | T2 | CoreChecks `aiRoutesPB162` and pytest on the fixtures | green (done 07.12: `Fixtures/pb162_ask_fixtures.json`, `livetips_m0.apps_ask`, `AppsAsk.swift`, findings in 5.3) |
| T8 | `rules/` block for the named parameters (decisions 8 and 14: 30 per minute, 500 per day, concurrency 1, queue 5, 60,000 characters, 800 output tokens, 24 h record, 10 min hold, 5 min skew, 30 s and 120 s relay times) and `apps_plan_accounts` per route from 11.2 (release value: on for `code` and `codex`, none for `gemini`; the person's switch defaults to off) | app | T0b, T7 | a test that reads the values and fails on a missing one; `input_too_large` over 60,000 characters | green (done 07.12: `rules/apps.yaml`, read strictly by `livetips_m0.apps_rules`, no default in code; `plan_account_offered` is the one place for the 11.2 rule, release value AND the person's switch, macOS only; `check_input` counts code points over all messages; pytest `test_apps_rules_pb162.py`; no Swift reader yet, T12 and T16 add one) |
| T9 | Call gate (6.3) in front of every `leg.complete` of an ask, with the `apps_plan_accounts` check (both layers: the release value and the person's switch) | app | T2, T8 | pytest `test_ask_gate.py`: paths (a) to (d) with 0 calls on a refused leg; `RouteState` unchanged; `paid_fallback_not_allowed`; the provider terms rows of 13 (default off, the person's switch on for one route, the release value off overriding it, no `gemini` plan route, no credential in any payload); mode `chain` with the setting on and off | green (done 07.12: `livetips_m0.ask_gate.AskGate`; `RoutedProvider(gate=...)` filters the order, gates `probe()` before any touch or mark, and `_call` fails closed; a gated provider always takes the chain path, never `other()`; a refused chosen route is not probed; when no allowed route is worth a request (not out, or out with its check due) and a refused paid route is, the ask makes no call at all, not even the last-resort call to an out route (paths (a) and (d), tested with `free_only` and `chosen_only` on `[code, api]`: 0 calls, the 409 problem, `would_use: "api"`, `RouteState` unchanged); one `refused` entry per route, once per ask, when the walk passes it (reason `provider_terms`, `paid_fallback_not_allowed` or `not_allowed`); `run()` returns the 409 problem with `would_use` (`cap` and `retry_at` null until T10 and T12); `ask_provider` and `run()` refuse an ask without a gate; Economy mode (`api_blocked`) is not wired for asks yet, as for `provider_from_cfg`) |
| T10 | Spend book (6.4): file lock, fresh ledger read, reservations in `state/ai-reservations.json`, `app_ceiling` (0 = no paid use), a ledger row for a paid probe | app | T9 | pytest `test_ask_spend.py`: two asks, one fits; same for `app_ceiling`; another process's row seen; a reservation from a killed process still counts | green (done 09.12: `livetips_m0.ask_spend.SpendBook` is the gate's `spend`; `AskGate.reason` takes a fresh look with no reservation (no book means no paid use, `app_ceiling_reached`), `RoutedProvider._call` reserves the worst case under `state/ai-reservations.lock` right before every paid `leg.complete` of an ask (answer, probe, `quota_error` pass) and settles in the same lock: one ledger row with `job: "ask"` and the token id, the reservation dropped, the `ProviderCaps` snapshot dropped; a refusal there is a `refused` attempt, no call, no mark, and the walk goes on to the next allowed route. Worst case: UTF-8 bytes of the prompt plus 64 as input tokens at the dearest input rate, the output limit the leg really sends (Gemini plus 512 thinking room), times 2 for `api` (SDK `max_retries=1`); the OpenAI and Gemini legs of an ask get `single_request`; an unpriced model is refused. For an ask `capped()` no longer reads the 30 s snapshot. `run()` returns the 429 `monthly_cap_reached` (with `cap`) or `app_ceiling_reached` (with `app_ceiling`), and the 409 `paid_fallback_not_allowed` carries `cap` of `would_use`; `would_use` is only a route refused as `paid_fallback_not_allowed`. A reservation left by a crash, a raising leg or a failed ledger write counts until the month ends or `clear_reservations` (the Settings > Usage button is T16, built 24.12: `python -m livetips_m0.ask_spend clear <state folder>`, the card `AppsReservationsCard`). The T7 and T9 tests that make a paid call now give the gate a book) |
| T11 | Ask record and answer hold (5.6): `started` flushed before the first call, `finished` after; 10 min memory hold; the retry table | app | T9 | pytest `test_ask_retry.py`: every row of the 5.6 table, provider call count 1, one ledger row; 422 on a changed hash | green (done 09.12: `livetips_m0.ask_record.AskRecord.ask(req, go)` after seal, proof and skew (T13 puts them in front); `started` on disk (fsync) before `go`, a `call` line before each `leg.complete`, `finished` after; the result held in memory only for `ask_result_hold` (a daemon timer per answer drops it even when no other ask comes; an ask also drops every answer past the hold; if the timer cannot be set the answer is not held); window and hold read from `rules/apps.yaml`; a retry while running gets `Pending` (status 202, `wait()` gives the same result; the server's `request_id` is T15); `ask_result_gone` with `ask_status`, route, attempts, usage, `billed`; `ask_outcome_unknown` with the last `call` route and `billed_possible`; 422 `idempotency_conflict` checked first, in any state; the key is `(token_id, client_request_id)`. Not wired to a server or a seal yet (T13, T15). Open: `run()` takes `cost_usd` before the call, so `usage.cost_usd` does not yet carry `SpendBook.cost_usd` (a paid ask shows null, which 5.5 reads as an unpriced model; no task row owns this yet: whoever builds `go` must pass the ask's ledger sum); a `call` line that fails to write leaves that call's reservation until the month ends or `clear_reservations` (safe, but it holds cap room; `SpendBook` has no release call); `route_exhausted` has no task row) |
| T12 | Limits as data (6.1): the routes object from `RouteState`, `ai-accounts.json` and `ProviderCaps`, `not_offered` for plan routes with `apps_plan_accounts` off (the person's switch or the release value), signed with the executor's Ed25519 key | app | T1, T8 | fixtures: windows, `retry_at`, `cap.left_usd`, `alert`, `capped`, `resets_at` at the local month end (month-end and time zone fixtures), `not_offered` with `provider_terms` | green in pytest and CoreChecks (done 09.12: `Fixtures/pb162_routes_fixtures.json` (9 cases and a signing vector), `livetips_m0.apps_routes` (`build`, `snapshot` from the state folder and the `SpendBook` figures, `sign_routes`, `verify_routes`, `free_retry_at`) and `AppsRoutes.swift` (`build`, `sign`, `verify`, `freeRetryAt`, `release(yaml:)`, the fail-closed Swift reader of the `apps_plan_accounts` release values), pytest `test_apps_routes_pb162.py`, CoreChecks `appsRoutesPB162`; the rules it pins are in 6.1. `run()` now fills `retry_at` of the 409 `paid_fallback_not_allowed` from the free routes of `limits`. Open: nothing calls `snapshot` or `sign_routes` yet (T15 answers `GET /v1/ai/routes` and passes `limits` to `run()`; `limits` is taken before the ask, so the problem's `retry_at` does not see an out the ask itself found); `alert_percent` lives only in the app's `ProviderBudget`, so the caller must pass it in `caps` (the engine's `provider_caps` carries no alert share); the person's plan route switches have no store yet (closed in T16, 24.12: `state/apps-settings.json`, `AppsSettings.planSwitchesAnswer` is the pipe's `plan_switches`); the signing seed comes from the Keychain (closed in T14, 24.12: `AppsKeyVault.withExecutorSecrets`); the answer is now the signed envelope of 6.1 (`body` as a string), so the server's OpenAPI (T3) and its 30 s cache (T6) must take the envelope and read `as_of` from the body; on native Windows Python the time zone database needs the `tzdata` package, else `month_end` uses the computer's zone; follow-ups from review (09.12, none owned by a task row yet): a corrupt `ai-routes.json` or `ai-accounts.json` reads as empty (every route up) instead of failing or marking the route, an `out` entry without `until` can show a `retry_at` already past (`checked` plus 900 s), `executor.busy` and `local_model` pass without an allow-list, and the Swift `release(yaml:)` keeps `true` when a later duplicate line says `false`) |
| T13 | Seal and proof on the executor (8.3): open, proof, `issued_at` skew, then the record; `request_unauthenticated` and `request_expired` in clear; results sealed to `reply_key` | app | T1, T11 | the request origin rows of 13: unknown token, no request key, one changed byte, re-addressed request, 6 min old, byte-for-byte replay; 0 provider calls in each | green (done 10.12: `livetips_m0.apps_seal.Executor.handle(envelope, go_for)` in front of `AskRecord.ask`; order: the outer `executor_id` is this executor and the outer `token_id` has a request key here, the seal opens (purpose `ask`, the outer ids), the plaintext is a 5.1 ask whose own `token_id` and `executor_id` equal the outer ones (HPKE base mode does not authenticate the sender, so this stops the holder of one token from speaking for another), the proof holds over `body_rest` (8.3), `reply_key` decodes to 32 bytes, then `issued_at` within `ask_clock_skew_s` both ways (an unreadable `issued_at` is `request_expired` too), then `input_too_large` by characters (sealed, before the record, no call), then the record. Fail closed: every failure before the skew check, a plaintext that is not JSON or not a 5.1 ask and an unusable `reply_key` included, gives the same clear 401 `request_unauthenticated` body; `request_expired` adds only `executor_time`. Every other answer (result, 6.2 problem, 5.6 row) is sealed to the request's `reply_key` (purpose `result`), and a 202 retry gets the running ask's result sealed to its own `reply_key` when it finishes. pytest `test_apps_seal_pb162.py`: each origin row with 0 calls and no `started` line, a replay inside the skew answered from the record with 1 call, the same bytes 6 min later `request_expired`. Open: the request key and the executor key are given by the caller (the Keychain vault of T14 holds them since 24.12; T15 hands them to `handle` over stdin); no Swift encoder of `body_rest` yet (the client side is the Python reference client; a Swift or other client must follow 8.3); nothing calls `handle` yet (T15); `handle` passes on what `AskRecord.ask` raises (a record that cannot be written, a raising `go`), so T15 must map it to an answer; the T11 open item on `usage.cost_usd` stays) |
| T14 | Token creation and revoke on the executor: random secret, HKDF split, request key in the Keychain, server bearer hash registered over the signed-in connection, token string shown once (copy or QR), Touch ID or 2FA confirm; revoke deletes the request key first | app | T4, T13 | CoreChecks: the string holds the five fields; the request key never leaves the Keychain call; a revoked token's request is refused even if relayed | green (done 24.12: `AppsTokens.swift` (`create`, `revoke`, `proofIsValid`, the string `encode`/`decode`, `AppsKeyVault`), CoreChecks `appsTokensPB162` on fakes; the Touch ID and the signed-in server adapters are `LiveTips/AppsTokenAdapters.swift`, the real Keychain item is `AppsKeyVault.KeychainItem`; the format is pinned in 8.1. Open: the real Keychain, Touch ID and server adapters are compiled but not run (no UI calls them until T16); AC3 is only partly met: the second factor is not asked (Touch ID or the Mac password only; the server has no step-up check a signed-in session can call and `AiTokenIn` has no 2FA field; needs a server task), a Mac with neither gives no token; the full reset (`SecretStore.removeEverything`) also deletes the tokens' item; the supervisor (PB-385) passes the executor's keys (`existingExecutorSecrets`, which never makes an executor) and a request key (`requestKeyLookup`: found, absent as `null`, unreadable as no answer) to the link process over its stdin, never argv, env or a file, and reads the item with no Keychain prompt during a call (`keychain(service:interactive: false)`, compiled, not run here); a revoke whose server call failed is thrown to the caller (T16 shows it and retries), no retry queue; no expiry picker; no `ai:read`-only default) |
| T15 | Server link: the executor's outbound connection while signed in, switch on and awake; `executor_busy` for a `local` ask during a call, a preparation or a Meeting Sheet build; a separate ask subprocess, concurrency 1 per route, queue of 5 | app | T5, T6, T13 | CoreChecks and pytest with the fake server of T5: connect, relay one ask end to end, busy during a fake call, switch off closes within 5 s | green (built 24.12: pytest, swift build and CoreChecks `appsLinkPB162` green; `livetips_m0.apps_link` is ONE long-lived process (`python -m livetips_m0.apps_link serve`), separate from the app and the tips engine, that owns `apps_seal.Executor` and `AskRecord`, so held answers and `Pending` live in it (5.6); one outbound WebSocket to `GET /v1/ai/executor?executor_id=` with the account's access token, the frames and close codes of the server's `openapi/v1-ai.yaml` (fix round 1: the first build assumed a long poll the server does not have), the client on the standard library (`WsTransport`: RFC 6455 handshake, masked frames, 16 and 64 bit lengths, fragments, protocol ping answered; no WebSocket package in the core's pins), the socket on one thread, the asks on one worker thread: one ask at a time on the executor, which keeps every route at `concurrency_per_route` 1 (the route an ask ends on is known only during its walk), behind a queue of `queue` 5; a queue slot is taken only after the seal, the proof and the skew (`Executor.admit`), so a full queue is `executor_busy` sealed with `retry_after` (`busy_retry_after_s` 60, new in `rules/apps.yaml`). Busy (4.4): the call gate refuses `local` with reason `executor_busy` while `state/call-active.json` or the PB-166 hold file (`rules/index.yaml > gentle > hold_file`) is live, read at every call (a call that starts during the ask makes the later `local` step a refused attempt in `RoutedProvider._call`, not an error); cloud routes still answer; when nothing answered and `local` was refused for it, `run()` answers 503 `executor_busy` (before the spend and paid fallback problems), sealed, as every executor-made problem after the seal, the proof and the skew (6.2); a retry of that `client_request_id` within the hold gets the same problem (it is a finished ask, 5.6), so a client asks again with a new id. `Executor.answer` maps what the record or the run raises: a run that raised after its `started` line is the sealed `ask_outcome_unknown` its retries get (`AskRecord.known`), a record that cannot be written or read (no call made) is `executor_busy`; only the two 401s of 8.3 go out clear. `GET /v1/ai/routes` is answered from `apps_routes.snapshot` per token and `sign_routes`; the same unsigned object is the ask's `limits`; `executor.busy` is `call`, `preparation` or null; the answer is a `routes` frame whose `body` is the JSON text of the T12 signed wire with an unsigned copy of `as_of` next to `signature` (the server takes only a body with both as strings; a client reads the signed one); a token the executor did not make, a revoked or empty one, or an app that did not answer sends nothing (the server takes only a signed body, anything else closes the socket with 1008; it answers `executor_offline` after 5 s), and at most 4 routes answers are in flight. Frames: a sealed reply is `result` (`outer_status`, `sealed`), the two clear 401s are `problem` (`executor_time` with `+00:00`); a `status` frame says the busy word after `hello` and whenever it changes; an app-level `ping` every 25 s, and 75 s with nothing read is a dead socket; `revoked` puts the token in a refused set of the process (asks, queued asks and routes) and tells the app (`{"event": "revoked"}`, it deletes the key); `cancel` is not acted on (8.3 defines no cancel proof bytes and the record has no cancel), so the ask's result says it ran, and the proof is never logged. `usage.cost_usd` is `SpendBook.cost_usd` after the run (the T11 open item is closed). Reconnect after a failed connect or a dropped socket: 1, 2, 4, 8, 16, 30, then 60 s, reset after `hello`; a refused upgrade (403) asks the app for a fresh access token once at once, a 4401 close for one before the next try; 4403 `consent_revoked` and 4409 `replaced` stop the link (`{"event": "stopped", "why"}`), since a reconnect would fight the switch or the newer socket; `stop()` sends a close (1000) and shuts the socket, so switching off ends it at once (pytest over the socket: under 5 s). The process never holds the refresh token or a key on disk: the app answers its needs over the pipes (`access` with `for` seconds, `keys`, `request_key`, `token`, `plan_switches`, `ai`, `secret`; `{"stop": true}` or a closed stdin stops it; answers carry no id, so a need not answered within 10 s stops the link, and an answer without its field is no answer; a key the app did not give is no verdict, so nothing is sent for that request, and the token's settings, the AI settings and the plan switches are asked before the `started` line, so a missing answer is a retryable `executor_busy`); a token whose settings have no list of routes may use no route; a start line without `platform` is no Mac, so plan routes are refused (11.2); the AI settings are asked once per ask and passed to the provider; `LiveTipsCore/AppsLink.swift` holds when it runs (signed in, switch on, awake, executor ready; off by default), the start line and the line parser (CoreChecks `appsLinkPB162`). Logs carry event names, counts, statuses and error type names only (pytest with canaries). pytest `test_apps_link_pb162.py` against a fake WebSocket server of the T5 frames that refuses unmasked client frames, with the RFC 6455 known values (47 cases). Open: the request key reaches the link process's memory over the pipe for the proof check (T14 says it never leaves the Keychain call: T14 reconciles it, or the proof moves into Swift); one ask at a time per executor is narrower than 1 per route; `busy_retry_after_s` is a new value, not an owner decision; the T12 item stays (`limits` is taken before the ask); the socket is tested against a fake of the frames and of the server's 1008 checks, and since PB-386 (T18) against the real server too, over `ws` and `wss` with a test certificate; the T12 signed wire (`token_id`, `executor_id`, `body`, `signature`) is not the server's `AiRoutes` schema (fields at the top level), so T12, T6 and T20 reconcile it; `cancel` needs the proof bytes of 8.3 and a cancel in the ask record (a later task); an answer of an ask whose socket closed is lost (the server drops it, the client retries, 5.6); the Mac supervisor is built (PB-385, 25.12: `LiveTipsCore/AppsLinkSupervisor.swift`, a pure `AppsLinkMachine` plus a driver on its own serial queue, and `LiveTips/AppsLinkService.swift`, which only forwards the session, the switch, sleep and wake and a call starting and ending; CoreChecks `appsLinkSupervisorPB385` on a fake process, pytest `test_apps_link_supervisor_pb385.py` drives the real `serve` over OS pipes with the fake server and the answers of the shared `Fixtures/pb385_link_answers.json`): exactly one `python -u -m livetips_m0.apps_link serve` with the engine's Python in the core's folder, the environment without the names of `routing.HIDDEN_ENV`; switch off, sign-out, an account change, sleep and quit send the stop line and close stdin, SIGTERM at 4 s, SIGKILL half a second later; a crash of the app closes stdin and `serve` also stops when its parent is gone; wake starts it; an exit nobody asked for is started again after 1, 2, 4 ... 60 s (reset after 30 s up); `stopped` with `consent_revoked` or `replaced`, and an exit 2 (a start it refused, no engine), hold until the switch goes off and on, the account changes or the app starts; `revoked` deletes the request key; needs are answered one at a time in order, `{}` (no answer) at 8 s for a slow store and for a need it cannot read, never a guess; the link waits for the call's end when the Keychain was not read yet in this run; the executor check is a lookup (absent: no executor yet, the line says so; unreadable: in a call it waits for the call's end, outside a call it holds like a refused start, so a refused Keychain is not asked again in a loop); during a call `secret` gives only what the launch already holds in memory (`SecretStore.cached`), never a Keychain read; the access token goes with its seconds left minus 60, and `stale` drops the cached one first; `secret` is a known `""` while "Apps may use my API keys" is off (no Keychain read), else the Claude key; the `ai` answer is the `prep` block the tips engine gets, with OpenAI and Gemini left out of `connected`, because `routing.make_legs` reads their keys from the environment, which the link never gets (a follow-up passes them as `secret` needs); `main` leaves with `os._exit` after `serve`, since the stdin reader can still block in readline when the server ended the link and a normal shutdown aborted (SIGABRT, found by the real-process test); Settings > Apps shows the link's state in one line; still open: the real Process, Keychain, sleep and wake are compiled, not run by a test; that the read with `LAContext.interactionNotAllowed` keeps the legacy "allow access" dialog of an item without access control away (after an update of a self-signed app) is not verified, so criterion 5 rests on it and on the rule that the first read of a run waits for the call's end (QA on the Mac); the busy word of the link reads `call-active.json`, which the app writes only with the flag `evidence_store` on, so without it a call does not make `local` busy (a follow-up); queued asks are dropped on stop (the server drops them after `relay_queued_s`); `route_exhausted` still has no task row) |
| T16 | Settings > Account > Apps: off by default, the one-time explanation (decision 11), token list and create and revoke, per-token routes and `app_ceiling`, a per-route switch for the plan routes `code` and `codex` (off by default, with the 11.2 text: runs on this Mac through the official CLI you signed in to, Pacenote never reads that sign-in; none for Gemini), "Apps may use my API keys" (off), the 24 h list, `cap.scope` shown; i18n en and uk | app | T12, T14, T15 | CoreChecks: default off (the switch and each plan route switch), explanation shown once, i18n keys in both files (the plan route text included); screenshots only through the harness appshots (Design role) | green; Design approve(built 24.12, PB-371: `LiveTipsCore/AppsSettings.swift` (state, defaults, the plan route rule, the token settings, the 24 h list, the pipe answers `plan_switches` and `token`), `LiveTips/AppsSettingsView.swift` (the screen in Settings > Account > Advanced, the real calls: `GET`, `POST`, `DELETE /v1/ai/tokens` and `GET`, `PUT /v1/ai/consent`, `state/apps-settings.json`, `ai-asks.jsonl`), CoreChecks `appsSettingsPB162`, 70 `apps.*` keys in en and uk. The first open shows the decision 11 explanation once (`explanationSeen`). "Let apps use my AI routes" is off, turning it on is a `PUT /v1/ai/consent` first (the server relays nothing without it) and turning it off is local first; `allowed_by_organization` false shows the 8.3 line and keeps it off. The plan route switch of `code` and `codex` is off by default, turning it on shows the 11.2 text and a confirm, it is greyed when the release value in `rules/apps.yaml` is off, and `setPlanRoute` refuses any other route, so there is no Gemini switch. "Apps may use my API keys" is one switch of the person, passed to the link as `apps_may_use_keys`. A token has its routes and `app_ceiling`; a key route is kept only with a ceiling above 0; a new token starts with `local` and 0; a token with no setting gets no answer, so it may use no route. Create asks Touch ID and shows the string once in a sheet (copy only, held in `@State`); revoke deletes the key first, shows a failed server call with a retry and drops the token's setting when it worked; the list shows this executor's tokens only and drops settings of tokens the server no longer lists. The 24 h list is read from `ai-asks.jsonl` (time, token, route, result, tokens, cost; the record holds no text). `cap.scope` is shown as the sentence that the limit counts this Mac. Settings > Usage has Clear holds. Open (follow-ups, none owned by a task row yet): the Mac supervisor that starts `livetips_m0.apps_link`, answers its needs from the Keychain and this store, and follows sleep, wake and sign-out is built (PB-385, T15), and the screen shows the link's state in one line under the switch (`apps.link.*`, en and uk); the daily ask count and "a per-token route may be a switch target" of 8.2 have no field here and the engine does not read them; the token string has no QR and no expiry or scope picker (a token gets `ai:ask` and `ai:read`); the second factor is not asked (T14); the 24 h list shows `switched route` when the record's `attempts` name more than one route, and the token's name from the server list; a token made on another computer is not listed here; screenshots by the harness appshots and the Design verdict are not done) | green; Design approve |
| T17 | Docs and texts: user docs EN and UK, PRIVACY EN and UK (10.1), TERMS EN and UK (the apps clause also says the plan routes run only on your own Mac through the official CLI you signed in to, and that you stay within your providers' terms), CHANGELOG Unreleased entry of section 7 | app | T16 | `tools/tests` grep: the CHANGELOG entry and both language files present; the existing lint (no em dash, American names, no key values) | green; Copy role closed |
| T18 | End to end: the reference client, a recording relay, the fixture executor; relay blindness and canary tests of 13 | app and server | T6, T15 | the relay blindness and canary rows of 13 | green; phase 1 gate: all of 13 green, security review (built 25.12, PB-386: pytest `test_ask_mac_e2e_pb386.py` runs the REAL server of `origin/team/server-next` (exported with `git archive` into the run's temporary folder; a throwaway Postgres made and migrated as the server's `tests/conftest.py`, uvicorn with the logging of `asgi.py`, `tests/pb386_server.py` run by the server's own Python), the phone's own `phone/ask.js` and `askcrypto.js` of that export in node (`tests/pb386_phone.js`) and the real `apps_link serve` answered over its pipes, with a fake Ollama behind `LT_OLLAMA_URL` as the fixture model; the token is made as `AppsTokens` makes it and the phone parses the `pnat1.` string. Green in WSL: one question out and its answer opened by the phone, over http and over TLS with a run-time test certificate (`SSL_CERT_FILE` for the link, `NODE_EXTRA_CA_CERTS` for node; `WsTransport` needed no change); two canaries (question, answer) never in the server's log or a `pg_dump` of its database (with positive controls: the relay's lines and the token row are there); revoked token `consent_revoked` (phone `pwa.ask.consentOff`, the link gets `revoked`), switch off `consent_revoked` (the link stops with `consent_revoked`), Mac away `executor_offline` with `last_seen_at` and `retry_after` 30 (`pwa.ask.macOffline`), Mac in a call the sealed `executor_busy` with no model call (`pwa.ask.noAnswer`), 6 min old `request_expired` in the clear (`pwa.ask.clock`, token kept), a byte-for-byte replay the held answer with no new model call; `GET /v1/ai/routes` returns the Mac's signed envelope unchanged (the signature verifies). No mismatch on the Mac side was found, so no Mac code changed. Server side, for a server card (export 9183d3a): (1) `openapi/v1-ai.yaml:317-336` `AiRoutes` requires `executor`, `chain`, `chosen`, `routes` at the top level; what is sent and relayed is the envelope of 6.1 (The signed answer) `{token_id, executor_id, body, signature}` plus an unsigned `as_of` (`relay.py:448` checks only those two): the schema must describe the envelope (an xfail in the test, removed when the server card lands); (2) `phone/ask.js:134-135` with `:275`: the sealed `executor_busy` of a Mac in a call shows `pwa.ask.noAnswer` ("for example because a route limit was reached"); expected a text that says the Mac is in a call and to try after it (`pwa.ask.busy` is only the relay's 429); (3) `phone/ask.js:107`: a revoked token is `consentOff` and stays on the phone, so every next ask is refused again; the spec allows the shared problem, a wipe is the server card's choice. The test skips with a reason when the server repository or ref, the server's Python, Postgres or node is missing.) |

### Phase 2

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T19 | Rate limits per token (30 per minute, 500 per day, from `rules/` defaults), `rate_limited` with `retry_after` | server | T18 | over the limit gives 429 with `retry_after`; counters per token and day only | green |
| T20 | Busy and offline states end to end, the executor's daily number of asks per token | app | T18 | `executor_busy`, `executor_offline` with `last_seen_at` and `retry_after`; the daily number refuses the next ask | green (built 27.12, PB-412: busy and offline were already end to end in PB-386; new here is the daily number. `AskRecord.ask(req, go, daily_limit)` counts the token's `started` lines of the last `ask_dedup_window_s` (24 h, rolling, survives a restart) under the record's lock, after the retry check, so a retry of a known id is never counted or refused; over the number a new ask is the sealed 429 `rate_limited` with `scope: "day"` and `retry_after` (seconds until the oldest counted ask leaves the window), with no `started` line, no call and no spend. The number is `min(rate_per_day, token setting daily_asks)`; a missing or malformed setting is `rate_per_day`, never no limit (`apps_link.daily_limit`); pytest `test_ask_daily_pb412.py`, the end of `test_apps_link_pb162.py` and two cases in `test_ask_mac_e2e_pb386.py` (real server and phone: the sealed daily refusal, and the server's clear 429 of a full executor queue). The sealed refusal is a `rate_limited` with an added `scope` and sealed instead of the clear server one of 6.2. The phone reads the server's clear 429 `rate_limited` as a limit (`phone/ask.js`: kind `busy`, text `pwa.ask.busy`), pinned by the e2e case. Open: the token's own smaller number has no screen field and no Swift setting yet (the link already reads `daily_asks` from the `token` answer; a Swift field and a Design row are a follow-up); the phone has no row for a sealed `rate_limited`, so the Mac's daily refusal shows its generic no-answer text (a server card for `phone/ask.js`; the e2e case pins today's text); an `executor_busy` ask writes a `started` line and so uses a daily place on each retry with a new id) |
| T21 | Organization off switch (decision 9) | server | T18 | the organization rows of 13: off works, on is impossible | green; security review |
| T22 | Token screen polish (from Design review of T16) | app | T16 | as named by Design | Design approve |

### Phase 3

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T23 | Streaming: sealed server-sent events `route`, `delta`, `attempt`, `done` on server and executor | app and server | phase 2 | each event opens only with the `reply_key`; the relay blindness test with streaming | green |
| T24 | A sample client in `Samples/` (Python reference client as a small program) | app | T23 | the sample runs against the fixture executor in CI | green; an ask end to end on a real account by the owner |

### Phase 4 (each after the Windows client's own spike and the owner's OK)

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| T25 | Windows client spike: Credential Manager for the Keychain, the CLIs and Ollama on Windows, HPKE and HMAC on Windows; its own spec with its task breakdown | app (Windows client) | phase 1 | the T1 test vectors pass on Windows | spike report; Windows executor tasks planned in their own spec (decision 5 (a)) |
| T26 | Windows executor: the engine entry, gate, spend book, record and seal as on the Mac, its own routes (plan routes for apps stay off, 11.2); `unsupported_platform` for routes it cannot run | app (Windows client) | T25 | AC4 rows of 13; the phase 1 fixtures pass on Windows | split into day-sized tasks in the T25 spec |
| T27 | Same-computer fast path (4.3, decision 6): a user-owned local socket and a locally verifiable token, same payloads and states | app | phase 1 | the same fixtures over the local socket; another OS user cannot connect | green; security review |
