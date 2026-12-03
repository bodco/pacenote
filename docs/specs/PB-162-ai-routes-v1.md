# PB-162: AI routes of the Pacenote core reachable through /v1

Status: spec, step 1 of PB-162. No product code in this step, no code before the owner's OK (like PB-122). Nothing in
this document changes the app, the server, PRIVACY or TERMS until the decisions in section 15 are answered.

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
- Only grepped or listed, not read through: `Spending.swift`, `AIUsageCore.swift`, the rest of `routing.py`
  (`RoutedProvider` after line 700), `TERMS.md` (headings only), `rules/usage.yaml`.
- Not available: the server code (not in this repository; every server fact is taken from `docs/team/README.md` and
  `DEVELOPMENT.md` and is marked "per docs"), the current provider terms (section 11), a Windows client design.

## 0. Summary

- **Where the call runs.** On the person's own computer, in the Pacenote app that already holds the routes, never on the
  Pacenote server. The server is a rendezvous only: a client app sends a question to `/v1`, the server hands it to the
  person's signed-in executor over a connection that executor opened, the executor runs it on its AI routes and the
  answer goes back the same way. Plan accounts are managed by the vendors' command-line tools on that computer, API keys
  sit in its Keychain and the local model is on its disk. Running on the server is rejected (4.2).
- **Same routes, same order, same fallbacks, no silent switch to money.** The ask uses the existing chain rules and out
  rules. The answer says which route answered and lists every switch (from, to, reason, paid or not). A switch from a plan
  account to a per-token key is off by default for a /v1 ask (6.3, decision 2).
- **Limits and reset as data**: `GET /v1/ai/routes` (state, windows with percent and reset time, cap and spend, `retry_at`),
  and clear problem types for every exhausted state.
- **Additive only**: new paths under `/v1/ai/` and a new token scope; nothing existing changes (section 7).
- **Not "no code"**: the engine entry needs a small amount of new code (a job name, a per-request result with the
  switches), see 5.3. It is not a copy of provider logic.
- **Biggest risk**: whether the providers allow another app to use a person's plan account (section 11, decision 1).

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
  shares the Pacenote app's is not defined in what was read (`CallHost` has "user, org, server client"); decision 7.
- No AI on the server. Per docs the server never calls an AI provider (`docs/team/README.md` "Open questions").

## 4. How a /v1 client reaches the routes

### 4.1 Recommended: the person's executor runs it, the server only relays

```
client app --HTTPS /v1/ai/asks--> Pacenote server <--outbound connection-- executor (the person's Mac or PC)
                                   (queue, memory only)                      runs the chain on its own routes
client app <--result (poll)-------- Pacenote server <-------- answer ------- executor
```

- The executor opens one outbound connection to `/v1/ai/executor` while it is signed in, the person has switched "Let apps
  use my AI routes" on, and the computer is awake. No inbound port, no firewall change, no network-reachable local server.
- A client app calls `POST /v1/ai/asks` with its token. The server checks the token and consent, picks the person's
  executor (by `executor_id`, or the only one), puts the request in a short-lived in-memory queue and forwards it.
- The executor runs it through the engine entry of 5.3, enforces the person's limits, caps and consent locally and
  returns the answer.
- **What the server holds while relaying**: the question and the answer in server memory only, not in Postgres, object
  storage, logs or backups. A request not taken in 30 s is dropped, an answer not read in 120 s is dropped (named
  parameters). Logs hold time, token id, executor id, route used, states, status, byte sizes and duration, never a word of
  the question or the answer (as "logs without any call content" in `docs/team/README.md`, per docs, not checked against
  server code). Memory only is a promise of the server's behavior, not a technical guarantee, so decision 4 offers a
  payload sealed between client app and executor.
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
Faster and nothing leaves the computer, but only for client apps on that computer. Optional phase 4 (decision 6), same
payloads and states.

### 4.4 Executor offline, asleep, busy

- `executor_offline` (503): no connection from any executor of this person; `last_seen_at`, `retry_after`.
- `executor_busy` (503): a live call, a preparation or a Meeting Sheet build is running and the ask needs the `local` model
  (indexing already pauses for these, PB-166). A cloud-route ask is allowed during a call, but the app's live tips are served
  first and a /v1 ask never shares the tips' queue (5.3).
- `consent_revoked` (403): the switch is off or the token is revoked.

## 5. One ask

### 5.1 Request

`POST /v1/ai/asks`:

```json
{
  "client_request_id": "b3a0c1d2",
  "executor_id": null,
  "job": "ask",
  "messages": [
    {"role": "system", "content": "You answer in one sentence."},
    {"role": "user", "content": "What should I ask Emily Clark about the pilot?"}
  ],
  "max_output_tokens": 800,
  "fallback": {"mode": "free_only"},
  "routes": null,
  "stream": false
}
```

- `client_request_id` makes a retry safe: the same id returns the same result and never asks the model twice.
- `routes` (optional) narrows the person's routes; it never widens them.
- `fallback.mode` is `chosen_only` (the chosen route, no switch), `free_only` (the chain, but no switch to a per-token route)
  or `chain` (the whole chain, like the app). The default is `free_only`; see 6.3 for what it means for a person with only
  a key route.
- Text in, text out. No tools, files, images or sessions; the `call_agent` tools are not exposed.

### 5.2 Job mapping and order

A client question is neither a live tip nor the preparation. It is a new job name `ask`:

- first route: the person's chosen route for `prep`, the nearest existing meaning ("a question that must answer in
  seconds" is `ask_model`'s rule: key routes; a `code` or `codex` chosen route for `prep` is allowed for an ask because it is
  an explicit /v1 job, not a typed question on the tips model, so this differs from `ask_model` and is stated in decision 3);
- order: the `prep` rules of `AIChain.order` (the person's list and order, `local` last and allowed);
- the monthly caps, rejected-key marks and Economy mode apply as for any job.

`tips` and `after` are not offered through /v1 (they depend on call state and the call's data).

### 5.3 What is new in the app

The engine has `RoutedProvider(job, preferred, legs, ..., caps, chain)`, `chain_order` and `RouteState`, and each takes a job
name. Not yet checked: that `chain_order` and `chain_allowed` accept a job outside `JOBS = ("prep","tips","after","evidence")`
(they must, or `ask` is added there), and `RoutedProvider` only writes switches to `ai-switches.jsonl` and `last_route`, it
does not return them per request. So the build needs: the job name `ask`, a function that runs one question through
`RoutedProvider` and returns `{answer, route used, switches[], usage}`, the `fallback.mode` filter, and the server link. No
new provider, out-rule or limit code. Live tips stay on their own path, unchanged. An ask runs in a separate subprocess
with concurrency 1 per route and a queue of 5, so a call is never starved (decision 8).

### 5.4 Context

The ask carries its own messages only; the executor adds nothing from the person's data. The input limit is
`max_input_chars` (proposed 60,000), over it: 413 `input_too_large`.

### 5.5 Result

```json
{
  "request_id": "req_01",
  "status": "answered",
  "answer": {"text": "Ask whether the pilot accounts are open.", "finish": "stop"},
  "route": {"used": "code", "model": "sonnet", "chosen": "code"},
  "switches": [
    {"from": "code", "to": "codex", "reason": "limit", "at": "2026-12-03T10:15:02Z", "paid": false}
  ],
  "usage": {"input_tokens": 41, "output_tokens": 18, "cost_usd": 0.0, "billed": false},
  "limits": {"as_of": "2026-12-03T10:15:03Z", "routes": ["same object as GET /v1/ai/routes"]},
  "executor": {"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}
}
```

`route.used` and every `switches[]` entry are data; `paid` is true when `to` is a per-token key route. `usage.billed` is true
only when a per-token route answered; `cost_usd` is the executor's ledger figure (null when the model has no price,
`AIUsage.Row.priced`). Streaming (`stream: true`, server-sent events `route`, `delta`, `switch`, `done`) is phase 3.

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
     "cap": {"monthly_usd": 50.0, "spent_usd": 41.2, "left_usd": 8.8, "alert_percent": 80,
             "resets_at": "2026-12-31T22:00:00Z", "ledger_lag_s": 30}},
    {"route": "local", "kind": "local_model", "connected": true, "usable": true, "state": "ok",
     "model": "gemma4:26b", "windows": [], "cap": null}
  ]
}
```

- `state`: `ok`, `alert` (cap share reached, or an account at 95% or more), `capped`, `out`, `not_connected`, `key_rejected`.
- `reason` reuses the engine's words, no new ones: `auth`, `limit`, `credit`, `quota`, `no_key`, `missing`, and `rejected`
  with 401 or 403 for a key route. One addition for AC4: `unsupported_platform` (section 9).
- `retry_at` is `RouteState.until` when the error named a reset, else `checked + 900 s` (`AIOut.nextCheck`); null when fine.
- `cap.resets_at` is the end of the local calendar month in the executor's time zone, written in UTC. `ledger_lag_s`
  says the figure may be 30 s old and one request can pass the cap by one call.
- Never in this answer: a key, a token, the provider account's email, a ledger line or any text.
- The server caches it for at most 30 s (`as_of`); with several executors each is listed with its `executor.id`.

### 6.2 An ask that does not answer

A problem body like the ones the app already parses (`PacenoteServer`: `type`, `title`, `status`, extra fields):

| `type` | HTTP | Meaning | Extra fields |
|---|---|---|---|
| `route_exhausted` | 429 | every allowed route is out or capped | `routes`, `retry_at` (the earliest) |
| `paid_fallback_not_allowed` | 409 | the only route left is per-token and the mode or the person's setting forbids it | `would_use`, `cap`, `retry_at` of the free routes |
| `monthly_cap_reached` | 429 | the chosen key route is at its cap and nothing else is allowed | `cap` |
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

### 6.3 "Same fallbacks" against "never a silent switch to paid credits"

The app's default chain goes `code, codex, api, ...`: from a plan account to a paid key automatically, because the person
chose that in Settings and sees every switch. For a /v1 ask a third-party app is asking, so:

- A **per-token route may answer in two ways only**: it is the route chosen for `ask` (the person picked it, so it is not a
  switch), or the person allowed it for apps (below). A switch from a free route (account or local) to a per-token route needs
  `fallback.mode: "chain"` in the request and "Apps may use my API keys" on that token (off by default, caps still apply).
- `free_only` is the default mode: the chain runs in the person's order but never switches from a free route to a per-token
  route. If the chosen route for `ask` is itself a key route (a person with only an API key), it answers under `free_only`
  within the cap, as AC1 requires; the token's allowed-routes list (8.2) must then include it, and the token screen says so
  next to the route. Default allowed routes of a new token: the routes the person has not marked "never for apps"; on first
  setup, the person picks per token, and a key route is a separate tick.
- Every switch, free or paid, is in `switches[]`. Recommendation: decision 2.

## 7. API shape (additive /v1, AC5)

New paths only; no existing path, field or status changes:

| Method and path | Purpose |
|---|---|
| `GET /v1/ai/routes` | route states, windows, caps, reset times (6.1) |
| `POST /v1/ai/asks` | ask (5.1, 5.5) |
| `GET /v1/ai/asks/{request_id}` | the result (poll, memory 120 s) |
| `DELETE /v1/ai/asks/{request_id}` | cancel |
| `GET /v1/ai/executor` (WebSocket upgrade or long poll) | the executor's connection; Pacenote installs only |
| `GET`, `POST /v1/ai/tokens`, `DELETE /v1/ai/tokens/{id}` | client app tokens (8.1) |
| `GET`, `PUT /v1/ai/consent` | the person's switch and settings (8.2) |

Proposed tests of additivity: a client that never calls these paths behaves as before; `/v1/me` gets no new required field
(an optional `ai.relay` object an old app ignores); `/v1/auth/*`, `/v1/devices` and the 15-minute and 60-day token rules are
unchanged; new problem `type` strings are new strings only.

Proposed CHANGELOG entry (Unreleased, written in the build step, not now):

> **Apps built on Pacenote can use your AI routes through /v1 (PB-162).** New, additive `/v1/ai/...` routes: ask a question
> through the AI routes of your Pacenote (the model on your computer, your Claude or ChatGPT account, an API key with a
> monthly limit), read each route's limits and reset times, and manage app tokens. The question runs on your own computer,
> never on the Pacenote server, which only passes it on in memory. Nothing existing in /v1 changed. Off by default:
> Settings > Account > Apps.

## 8. Tokens, consent, rights (AC3)

### 8.1 Tokens

Today's tokens are bound to a device of the Pacenote app. Proposed (not asserted: decision 7): a separate **app token** the
person creates in Settings > Account > Apps (name, scopes, expiry), shown once, stored hashed, revocable one by one, with its
last-used time. Scopes `ai:ask` and `ai:read` only; nothing else in /v1 accepts it. Created and revoked only from a signed-in
Pacenote install after the person confirms (Touch ID where available, a 2FA code when the account has 2FA). It carries the
person's id and rights and never exceeds them. The alternative, letting a host app of `PacenoteCalls` use the Pacenote app's
own session, is simpler but gives that app every scope of the person's session (calls, delete data); not recommended.

### 8.2 Consent and per-token settings

- Off by default. "Let apps use my AI routes" in Settings > Account > Apps says what leaves the computer (the question and
  the answer, through the server, in memory only, then to the provider of the answering route) and that an app can use the
  person's plan limits or, when allowed, their API money.
- Per token: allowed routes, whether a per-token route may be a switch target (default off), a daily number of asks, a
  monthly USD ceiling for key routes the app may spend (default 0 unless the person sets it).
- A list of the last 24 hours in the app (token, time, route, switches, tokens, cost, status, never the text), from
  `state/ai-asks.jsonl` on the executor.
- Revoking a token or turning the switch off stops the next ask and closes the executor's connection to that token within 5 s.

### 8.3 Rights and trust

The server derives the person from the token and a request never names another person. An organization's rules (per docs,
policy and quotas by role) may only narrow the feature (decision 9). A server-signed claim does not protect the person from a
compromised server, so: the executor keeps the token's verifier (a hash and its scopes and ceilings) from the moment the
person creates the token in the app, and checks every forwarded ask against it; the server cannot add a token the person
never made. A compromised server can still read an ask in memory, which is why decision 4 offers sealing. Rate limit per
token: proposed 30 per minute and 500 per day (decision 8).

### 8.4 What is stored, and how AC3 is read

AC3 "nothing is stored beyond what the app stores today" is read as: **no text of a question or an answer is stored anywhere
new**, and the only new records are the token, consent and counter records needed to run the feature (decision 10 asks the
owner to confirm this reading).

| Where | What | How long |
|---|---|---|
| Server memory | the question and answer in transit | 30 s queued, 120 s unread, then dropped |
| Server Postgres | token record (hash, name, scopes, created, last used), consent flags, counters per token and day | until revoked or `DELETE /v1/me` |
| Server logs | time, token id, executor id, route, states, status, sizes, duration | the existing log rule |
| The executor | `state/ai-asks.jsonl` (no text), `ai-switches.jsonl`, and the same ledger row a billed ask would get today, with `job: "ask"` | as the app keeps its state today |
| The client app | whatever it does with the answer | outside Pacenote; the Apps screen says so |

## 9. Windows client (AC4)

- The contract is about an **executor**. It must: sign in to the person's Pacenote account, hold the routes, run the engine
  entry for `ask`, open the outbound connection, apply consent, caps and chain, write the ask log. Nothing in it names macOS.
  The Keychain, Application Support and the Claude Code and Codex CLIs have Windows counterparts to be confirmed in the Windows
  client's own spike.
- Per platform: `code` and `codex` need the vendors' CLIs on that OS; `local` needs Ollama on that OS; key routes work
  anywhere. A route the platform cannot run is `not_connected` with `reason: "unsupported_platform"`.
- **Recommendation: the Windows client is its own executor** (own routes and limits, the same Pacenote account), and a
  consumer of the person's Mac only if decision 5 says so. A person signed in to one Claude account on both computers shares
  one plan limit; each executor reports the windows it saw with its `as_of`.
- The engine is Python (`livetips_m0`) and Swift today. The entry's JSON of 5.1 and 5.5 is the only interface, so the Rust core
  can replace the entry without a /v1 change (owner decision 30.11).

## 10. Security and privacy

- **A token is stolen**: only `ai:ask` and `ai:read`, per-token ceilings, expiry and a revoke button; the worst case is the
  person's plan limits and, only if allowed, capped API money.
- **The server reads a question**: possible in memory unless sealed. Mitigation: no storage, no content logging, a canary test,
  optional sealing (decision 4).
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
> computer, your Claude or ChatGPT account, or your API key). The question and the answer pass through the Pacenote server in
> memory only to reach your computer; they are not stored, not logged and not read by Pacenote staff. The question goes to the
> AI provider of the route that answers, under your own account or key. You see every request in Settings > Account > Apps and
> can turn it off or remove a token at any time.

Line 11 gets "...and, if you turn on Apps, the Pacenote server passes your apps' questions and answers on in memory (see
below)". Line 23 gets the same words in its list of exceptions.

`TERMS.md`, a new short clause:

> **Apps and AI limits.** You are responsible for the apps you allow to use your AI routes, for their use of your accounts and
> API keys and for staying within the terms of those AI providers. Pacenote does not raise your providers' limits and does not
> use your accounts for anyone else.

## 11. Provider terms (a gate before any build)

`rules/ai.yaml` (`call_agent`) keeps the Claude account out of the Claude Agent SDK session and lets only the API key pay,
citing "Anthropic's terms for products built on the SDK". That shows providers can draw a line between a person's own use of a
plan account and a product that uses it for others, and a client app asking the person's `code` or `codex` route may fall on
the wrong side. Nothing is quoted from the providers here: not read in this step.

Before any code, the owner or a named reviewer reads the current terms of Anthropic (Claude Code, consumer plans), OpenAI
(Codex with a ChatGPT account) and Google for use of a plan account by another application on the person's behalf. If a
provider forbids it or it is unclear, plan accounts are **not** offered to client apps through /v1: apps get the local model and
API keys with caps, and Pacenote's own jobs keep using accounts as today. This is decision 1 and the first phase gate.

## 12. Phases

| Phase | Scope | Gate |
|---|---|---|
| 0 | Provider terms read (11); decisions 1 to 10 answered | the owner's OK |
| 1 | Server: tokens, consent, `GET /v1/ai/routes`, `POST /v1/ai/asks`, the in-memory queue, the executor connection. Mac executor: the engine entry for `ask`, limits as data, the ask log, Settings > Account > Apps, i18n en and uk, docs EN and UK, PRIVACY and TERMS EN and UK, CHANGELOG | tests of section 13 green; server isolation tests |
| 2 | Sealed payload (if decision 4), rate limits, busy and offline states, token screen polish | security review (claude-security, Snyk per the team rules) |
| 3 | Streaming; an OpenAPI file for the new paths; a sample client in `Samples/` | a client app end to end on a real account |
| 4 | Windows executor; optional local fast path (4.3) | the Windows client's own spike |

## 13. Test plan per acceptance line (nothing is run in this step)

No test was added or run for this spec: there is no code. For the build step:

| Line | Test | Where |
|---|---|---|
| AC1 | `AIChain.order` and `chain_order` for job `ask` equal those for `prep` on the same inputs (list, connected set, `local` last, `auto` off gives the chosen route only); both accept the job name `ask` | CoreChecks `aiRoutesPB162`, pytest |
| AC1 | One ask through `RoutedProvider` with a fake first provider failing with each `OUT_REASONS` phrase goes to the next route and returns `switches` with that reason; a plain timeout and a short 429 do not switch | pytest `spikes/m0/tests/test_ask_route.py` |
| AC1 | The request and result JSON (5.1, 5.5) round-trips between the Swift and the Python entry from one fixtures file | CoreChecks and pytest |
| AC1 | A person with only a key route chosen for `ask` gets an answer under `free_only`, within the cap | pytest |
| AC2 | `GET /v1/ai/routes` built from `RouteState`, `ai-accounts.json` and `ProviderCaps` fixtures: windows, `retry_at` equal to `until` or `checked + 900`, `cap.left_usd`, `alert` at the share, `capped` at the cap, `resets_at` at the local month end (a month-end and a time zone fixture) | pytest and CoreChecks |
| AC2 | First route out and the only other route per-token: `free_only` gives 409 `paid_fallback_not_allowed` and the ledger has no new row | pytest |
| AC2 | All routes out gives 429 `route_exhausted` with each route's state; a capped key route gives `monthly_cap_reached`; a rejected key shows `rejected` 401 | pytest |
| AC2 | A paid switch appears in `switches[]` with `paid: true` only with mode `chain` and the token setting on | pytest |
| AC3 | Isolation: a token of Mike cannot read or ask on the executor of Emily; an `ai:ask` token gets 403 on `/v1/me`, `/v1/calls`, `DELETE /v1/me` | server tests |
| AC3 | Canary: after an ask with a canary string, server logs, a Postgres dump and `ai-asks.jsonl` do not contain it | server test and pytest |
| AC3 | A dropped request (30 s) and an unread answer (120 s) leave the queue at length 0 | server test |
| AC3 | The executor refuses an ask whose token its verifier does not know (a token the server added) | pytest |
| AC3 | Revoking a token or switching off refuses the next ask and closes the connection within 5 s | server test and CoreChecks |
| AC4 | The entry's JSON has no platform field except `executor.platform`; a fixture executor reporting `windows` without `code` shows `unsupported_platform` | CoreChecks and pytest |
| AC5 | A schema diff of the OpenAPI file: only added paths, no new required field in `/v1/me`; `CHANGELOG.md` Unreleased has the additive entry (grep in `tools/tests`) | pytest |
| Rules | The existing mechanical lint on added lines (no em dash, American example names, no key values) | existing step |

Manual after a build, by the owner or the harness appshots (never started from the agent sandbox): a real ask on each of the
six routes; a Claude account at its limit gives `limit` with its real reset time; a key at its cap gives `capped`.

## 14. Risks

| Risk | Effect | Handling |
|---|---|---|
| Provider terms forbid third-party use of a plan account | an account may be limited or blocked | section 11 gate; no accounts for client apps by default if unclear; decision 1 |
| The person's computer is off or asleep | asks fail often | clear states (4.4); decision 5 |
| A client app drains the plan limit the person needs for calls | the person's own preparation fails | per-token daily number, a visible log, the app's own jobs keep priority (separate queue) |
| The server sees the question in memory | against the spirit of AC3 | no storage, canary test, sealing (decision 4) |
| Cap overshoot by one call (30 s ledger lag) | a small overspend | in the data (`ledger_lag_s`); same as today |
| One shared plan limit on two computers shows two figures | confusing numbers | each executor reports its own `as_of` |
| Windows CLIs behave differently | routes missing | per-platform route list; spike before phase 4 |
| Scope creep to the app's data (transcripts, memory) | privacy | out of scope, separate consent and spec |
| The `ask` job needs engine changes not yet checked (5.3) | more work than "thin" | phase 1 starts with a spike on `RoutedProvider` |
| The Rust move changes the engine | rework | the entry's JSON is the only interface |

## 15. Decisions for the owner (each with a recommendation)

1. **Provider terms for third-party use of plan accounts (Claude, ChatGPT).** Who reads them and when, and what if they say
   no or are unclear. Recommendation: read them in phase 0; if no or unclear, client apps get only the local model and API
   keys, accounts stay for Pacenote's own jobs.
2. **Paid fallback for a /v1 ask.** (a) never, (b) only when the token allows it and the request says `chain`, off by default,
   (c) like the app, automatic. Recommendation: (b). A key route that is itself the chosen route for `ask` is not a switch and
   answers within its cap.
3. **Job mapping.** `ask` follows `prep` (chosen route and chain), or follows `after`, or has its own setting. It differs from
   `ask_model`, which keeps typed questions on the tips model for accounts. Recommendation: follows `prep`, no new setting in
   phase 1.
4. **Server transit privacy.** (a) memory only, no storage, no content logs; (b) (a) plus a payload sealed between client app
   and executor; (c) a signed claim only. Recommendation: (a) with the canary test in phase 1, (b) in phase 2, and always the
   executor-held token verifier (8.3).
5. **Where a Windows client's questions run.** (a) its own routes only; (b) its own plus the person's Mac as a second
   executor; (c) the Mac only. Recommendation: (a) first, (b) later if people ask.
6. **A same-computer fast path** with no server. Recommendation: yes, in phase 4, same payloads.
7. **Who gets a token, and which token.** (a) a separate app token made on the person's own Apps screen, scopes `ai:ask` and
   `ai:read`; (b) a host app of `PacenoteCalls` reuses the Pacenote app's session; (c) a public developer program.
   Recommendation: (a). No call data or project memory through this token.
8. **Limits on asks** (proposed named parameters in `rules/`, not "new limits" on the person's AI: they protect the person's
   computer and plan): 30 per minute and 500 per day per token, concurrency 1 per route, a queue of 5, 60,000 input characters,
   800 default output tokens. Recommendation: accept as defaults; the person can lower them.
9. **Organizations.** An organization admin can turn the feature off for members (never on), or no organization control.
   Recommendation: it can only be turned off.
10. **How AC3 is read.** "Nothing stored beyond what the app stores today" means no question or answer text is stored anywhere
    new; token, consent and counter records are allowed. Recommendation: this reading.
11. **Default on or off.** Recommendation: off, with a one-time explanation when the person opens Settings > Account > Apps.
12. **Build order.** Phase 1 in two tasks (server first with a fake executor, then the Mac executor), the Windows executor after
    its own spike, each phase after the owner's OK of this spec and of the provider terms. Recommendation: this order.
