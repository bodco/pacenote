# PB-16: HubSpot through OAuth (a Marketplace app), spec

Status: **draft for the owner, 04.12.2026.** Task PB-16 (Feature "HubSpot OAuth", priority P3; named INT3, after INT2).
Spec only: no product code, no change to CHANGELOG, PRIVACY, docs or i18n in this step. Those are listed as later tasks
in section 12. Nothing here changes the app, the server or HubSpot by itself.

Sources read (branch `team/PB-16-hubspot-oauth-spec`, base `ab81531`):

- Read: `app/Sources/LiveTipsCore/CRM.swift` (transport, `HubSpotConnector.call`, scopes, `testConnection`, `portalId`),
  `app/Sources/LiveTips/Integrations.swift` (`CRMService`, `HubSpotPage`, the Connection group),
  `app/Resources/i18n/uk.json` (`ntauth.*`), `PRIVACY.uk.md` line 13, `app/Sources/LiveTips/OnboardingTools.swift` (lines 112 to 130),
  `app/Sources/LiveTips/NotionAuth.swift` and `app/Sources/LiveTipsCore/NotionOAuthCore.swift` (the working OAuth
  precedent, INT S2), `app/Sources/LiveTips/IntegrationHealthView.swift` (the HubSpot "check again" path),
  `docs/specs/hubspot-crm-integration.md` (sections 1, 4, 5, 8, 9, 10), `rules/crm.yaml` (auth), `PRIVACY.md` lines 11 to
  13, the `ntauth.*` and `int.hubspot.*` i18n keys, `CHANGELOG.md` (INT S2 entry).
- Only grepped: `SettingsView.swift` (`test(_:)`), `OnboardingTools.swift`, `AnalyticsTracker.swift`,
  `HubSpotTasks.swift`, `CRMFlow.swift` (callers of `CRMService.connector()`), `GoogleService.swift` (`LoopbackReceiver`).
- Not available: the server repo (`bodco/pacenote-server`; every server statement is "per the Notion precedent in
  CHANGELOG and PRIVACY" and defines a contract, not a fact), the HubSpot developer documentation (no web access in this
  step: every HubSpot API behavior below is marked **not verified** and is checked in phase 0, section 9), a real
  HubSpot developer account.
- Numbers from the task text, not checked by me: 25 installs before listing, 3 independent installs and a HubSpot review
  for listing, an "unverified" banner until then, an access token that lives 30 minutes.

## 0. Summary

- **Shape.** "Connect with HubSpot" copies the shipped "Connect with Notion" (INT S2): the Pacenote server holds the
  HubSpot client secret and the callback; the app opens the browser, a one-shot loopback receiver on 127.0.0.1 gets a
  short handoff, the app claims the token pair from the server and keeps it in the Keychain.
- **Where the refresh token lives (privacy first): on the Mac, in the Keychain, never stored on the server.** The app
  sends it to the server only to renew (the server adds the client secret, returns the new pair, stores nothing). This
  is exactly Notion's rule. The server never has a second copy of a refresh token, so a server leak exposes no HubSpot
  access. Decision 1.
- **HubSpot differs from Notion in four ways that need their own design**: a 30 minute access token (Notion renews only
  after a 401; HubSpot must renew ahead of expiry, section 5), a real revoke on Disconnect (Notion only forgets locally,
  section 7), the Marketplace limits and the "unverified" banner (section 8) and the "App Marketplace Access" admin
  permission (section 6.4).
- **The private key stays**, under Advanced, as for Notion: "Use a service key instead". The code calls it "Service key"
  (HubSpot's current name for what the task calls the private app key); the spec keeps the code's name.
- **Nothing about the data written changes.** The objects, the write rules, Undo and the portal checks of
  `hubspot-crm-integration.md` stay as they are. OAuth only changes where the bearer token comes from.
- **Phases:** P0 gate (HubSpot facts on a test portal; no estimate, it depends on the developer account), P1 server routes, P2 app connect and refresh, P3
  disconnect and the portal rules, P4 texts, docs, PRIVACY, P5 the 3 installs and the listing review (a human process).
  Section 10.
- **Fourteen decisions for Bohdan** with a recommendation each (section 13). The three that decide the design: where the
  refresh token lives (1), who sees the button before listing (4), and what Disconnect does to the other installs of the
  same portal (3).

## 1. Current state in the code

| Fact | Where |
|---|---|
| One credential: a service key in the Keychain, `SecretStore.Key.hubspotKey` (`hubspot_service_key`). Sent as `Authorization: Bearer <key>` to `https://api.hubapi.com`. | `SecretStore.swift:12`, `CRM.swift` (`URLSessionTransport`) |
| The transport captures a **static** key at creation: `URLSessionTransport(key:)`. `CRMService.connector()` reads the Keychain and builds a connector per job. The connector has no way to renew a token. | `CRM.swift:279`, `Integrations.swift:187` |
| "Connected" means "the key is present": `store.has(.hubspotKey)`. Hardcoded in: `Integrations.swift` (`CRMService.connected` and `connector()`, the card status at lines 29 and 50, `HubSpotPage`), `SettingsView.swift` (`test(_:)`), `OnboardingTools.swift` (the HubSpot row, lines 117 to 133), `AnalyticsTracker.swift` (`"hubspot": secrets.has(.hubspotKey)`) and `IntegrationHealthView.swift` (reads the key to re-test). | grep of `hubspotKey` in `app/Sources` |
| Errors are written for a key: 401 says "HubSpot did not accept the key (401). Check the service key."; 403 says "HubSpot needs the scope X on the key (403)." 429 waits and retries 3 times. | `CRM.swift` `HubSpotConnector.call` |
| Scopes: ten required (`CRM.swift` `scopes`), two Leads scopes only while "Propose a Lead" is on. Settings shows the list with Copy and a green or red tick per scope (`CRMScopeCheck`, a 403 on a read proves a missing scope). | `CRM.swift`, `Integrations.swift` |
| The portal is read from `GET /account-info/v3/details` (`portalId`), kept in every call link and checked before every write, deal preview and Undo (spec `hubspot-crm-integration.md` section 8). A key belongs to one portal. | `CRM.swift:383`, `CRMFlow.swift` |
| Callers of `CRMService.shared.connector()`: the call flow, Update HubSpot, deals, people, sync settings, HubSpot tasks (polling in the Tracker, `HubSpotTasks.swift`), `HubSpotTasksSettings`. Auto logging (`autoLogCall`) runs unattended after a call. | grep |
| **Precedent, shipped (INT S2, CHANGELOG entry dated 2026-11-19):** Connect with Notion. `NotionAuth`: `LoopbackReceiver` on 127.0.0.1, `POST /v1/integrations/notion/start {port}` returns `authorize_url` (opened only when `https` and a Notion host), the browser returns to `127.0.0.1:<port>/notion?handoff=...`, `POST .../claim {handoff}` returns the pair, `POST .../refresh {refresh_token}` renews (409 `notion_reconnect` means connect again). Needs a signed-in Pacenote account. The pair lives only in `SecretStore.Key.notionOAuth` as a JSON record. One refresh at a time (single flight). Disconnect only deletes the Keychain item. The pasted key moved under "Use an integration key instead". | `NotionAuth.swift`, `NotionOAuthCore.swift`, CHANGELOG, PRIVACY line 13 |
| PRIVACY already says: HubSpot "service key stays in the macOS Keychain" (0.8.7) and describes the Notion server hand-off in detail. | `PRIVACY.md` lines 12 and 13 |
| `docs/specs/hubspot-crm-integration.md` section 4 and decision 1 already sketch OAuth: "a small token broker on the Pacenote server; the client secret never ships in the Mac app; refresh tokens go to the Keychain like the key; to be confirmed". PB-16 is that plan made concrete. | spec section 4 |

What does not exist: any HubSpot OAuth code, a server route for HubSpot, a HubSpot developer app, a revoke call.

## 2. Goal and scope

In scope: Settings > Integrations > HubSpot gets **Connect with HubSpot**; token renewal through the server;
Disconnect that revokes; the "admin must grant App Marketplace Access" message; the service key under Advanced; EN and UK
texts, docs and PRIVACY (as later tasks).

Out of scope: several portals at once (decision 3 of the CRM spec stays "not now"); the HubSpot App Marketplace listing
copy and screenshots (a human task of P5); a Windows client (section 11 row, decision 12); new HubSpot objects or
scopes beyond the current ten plus the two Leads ones; Notion changes.

## 3. Design

### 3.1 The connect flow (same four steps as Notion)

1. The person presses **Connect with HubSpot**. The app needs a signed-in Pacenote account (same message as Notion when
   not signed in). It starts a `LoopbackReceiver` and gets a port.
2. `POST /v1/integrations/hubspot/start {port, leads}` (new, section 4). The server makes a one-time `state` bound to the
   account and the port, and returns `authorize_url`. The app opens it only when the scheme is `https` and the host is
   a HubSpot host (`app.hubspot.com`, confirmed from the docs; `app-eu1.hubspot.com` is not documented and EU accounts keep `app.hubspot.com`, see `docs/research/PB-16-p0-hubspot-facts.md`, question 8; the allow-list lives in a pure helper next to
   `NotionOAuthCore.authorizeURL`, with CoreChecks).
3. The person picks the portal and approves in HubSpot. HubSpot redirects to the **server's** callback
   (`https://<server>/v1/integrations/hubspot/callback`, the one HTTPS redirect URL registered in the app). The server
   checks `state`, exchanges the code (the client secret is used here), seals the pair with a server-only key into a
   handoff valid two minutes and bound to the account and this Mac, and sends the browser to
   `http://127.0.0.1:<port>/hubspot?handoff=...`. A token never travels in a URL in readable form.
4. The app claims it: `POST /v1/integrations/hubspot/claim {handoff}` returns the pair plus the portal id. The app
   writes the record to the Keychain (section 3.2), runs `testConnection()` and the scope check, and shows the portal
   name. The window is brought to the front (as Notion does).

Errors keep Notion's shape: `access_denied` (the person cancelled), `exchange` (the server could not finish), 503 (the
server has no HubSpot app configured). The marketplace permission case is section 6.4.

### 3.2 The record in the Keychain

`SecretStore.Key.hubspotOAuth = "hubspot_oauth"`, one JSON item like `NotionOAuthRecord`, in a new pure type
`HubSpotOAuthRecord` (in `LiveTipsCore`, so CoreChecks can test it):

```
accessToken, refreshToken, expiresAt (ISO 8601, absolute), portalId, portalName, hubDomain (optional),
userEmail (optional), scopes ([String], what HubSpot granted), leadsGranted (Bool), connected (date)
```

`expiresAt` is stored as an absolute time computed from the server's `expires_in` at the moment of claim or refresh
(per the task the lifetime is 30 minutes). Nothing is stored on the server. The record never goes to a log, a QA file, an
analytics event or a crash report (rule 3 of CLAUDE.md; the existing log rule "never logged" extends to the pair).

`portalId` is **in the record** and is the portal the token belongs to. It is what the existing `CRMPortal.verify` rules
compare (section 3.3). Before a write the portal is still read from `account-info` as today (the token's own portal is
the truth); the record's `portalId` serves display and the source-switch check without a network call, and a mismatch
between the two forces Reconnect.

### 3.3 One source of the token: `CRMAuth`

A new small object (`LiveTipsCore/CRMAuth.swift` for the pure part, an app part next to `CRMService`) replaces the six
`hubspotKey` checks. It answers: `connected`, `source` (`.oauth`, `.serviceKey`, `.none`), `viaOAuth`, and, for the
transport, `token() async -> String?`.

**Precedence when both exist: OAuth wins, the key is a spare** (as Notion, `NotionOAuthCore.pick`). The key row under
Advanced says "Not used while HubSpot is connected with Connect with HubSpot. Remove it, or keep it as a spare." Switching
source is a possible **portal switch** (the key may belong to another portal), so the existing portal rules apply
unchanged: links keep their `portalId`, a write on a mismatch is refused, Relink is offered, Undo checks the portal.
Connecting OAuth to a different portal than the key had does not delete the key; the card shows the portal in use.
Decision 5.

Every place listed in section 1 moves to `CRMAuth.connected` / `.source`. `IntegrationHealthView` "Check again" goes through the same
connector (no direct `URLSessionTransport(key:)`), so it also refreshes.

### 3.4 Transport with a token provider

`URLSessionTransport` gets a second initializer taking `tokenProvider: () async -> String?` beside the static `key:`
(the static form stays for tests and the service key). `HubSpotConnector.call` stays the single place for retries.
Sections 5 and 6.2 define what the provider does.

### 3.5 UI: the HubSpot card and the onboarding row

Settings > Integrations > HubSpot > Connection (`HubSpotPage`, group "conn"), states:

| State | What the card shows |
|---|---|
| Nothing connected | `Connect with HubSpot` (primary) with `hsauth.hint` and the `hsauth.unverified` line before listing. Under **Advanced** (a disclosure, like Notion's "Use an integration key instead") the service key row with today's "how to create the key" steps and scope list. Not signed in to Pacenote: `hsauth.err.signIn`. |
| Waiting | `hsauth.waiting` with a spinner, `hsauth.waiting.admin` under it, **Cancel**; a five minute timeout back to "Nothing connected". |
| Connected (OAuth) | `Connected: <portal name>` (`int.connectedTo`), the granted scopes with ticks (decision 7), **Test**, **Manage access in HubSpot**, **Disconnect**. The four groups appear as today. |
| Reconnect | `hsauth.reconnect` and **Reconnect**; writes and polling paused; the integrations health icon shows the problem (`IntegrationIssues`). |
| Renewal failed, offline | `hsauth.err.renewOffline` as one line where the action was (CRM spec rule 5: one line, no modal); the record stays. |
| Connected and a key present | The OAuth state, and the Advanced key row says `hsauth.manual.unused`. |
| Key only (today) | Today's card unchanged, with `Connect with HubSpot` above it. A connect to another portal than the key's shows a one-line note that the portal in use changes and links need Relink. |
| Signed out of Pacenote while connected | Renewal goes through the Pacenote account, so HubSpot stops working within about 30 minutes. The card shows `hsauth.err.signIn` (a sign-in problem, not the offline line `hsauth.err.renewOffline`), the record stays, and signing in again resumes without reconnecting. |
| Disconnecting | a spinner, then `hsauth.disconnect.done`, or `hsauth.disconnect.local` with **Revoke now**. |

The onboarding "Connect your tools" HubSpot row (`OnboardingTools.swift:117`) is a `KeyRow` today. With OAuth it gets
**Connect with HubSpot** as the main button and "Use a service key instead" (the existing key row) as the secondary; its
"done" state uses `CRMAuth.connected`. During the 25 install phase it follows decision 4 (the button is hidden without
an invite; the key row stays as today). `SettingsSearch` gets entries for Connect, Disconnect and the Advanced key.

### 3.6 Data and privacy

Who holds or sees what, with OAuth:

| Place | What it holds or sees | How long | Notes |
|---|---|---|---|
| This Mac's Keychain | access token, refresh token, expiry, portal id and name, granted scopes | until Disconnect or Reconnect | the only stored copy of the tokens; never in a log, QA file, analytics, crash report or prompt |
| Pacenote server, in the connect | HubSpot's one-time code, then the pair, sealed into a two minute handoff bound to the account and this Mac; the account id and hub id | seconds, the request | uses the app's client secret; stores no token |
| Pacenote server, in a renewal or revoke | the refresh token in a request body, the new pair in the answer | seconds, the request | stores nothing; logs only that it happened, account id, hub id, result code, duration; a test proves no token or body is logged |
| Pacenote server, at rest | the app's client id and secret (server secrets file, by variable name); a count of connects by hub id for the install gate | permanent for the app secret | the secret belongs to the app, not to a person |
| HubSpot | the consent, the app installed in the person's portal, the CRM reads and writes the person approves | until the person removes the app | removable in HubSpot at any time (7.3) |
| Analytics | the existing `"hubspot": connected` flag and, new, `source` (oauth or key) as a count; never a token, portal id or name | | `AnalyticsCatalog` change in P2 |
| Call data | unchanged: transcripts never go to HubSpot except through the note switch (CRM spec rule 2); HubSpot data travels only between the Mac and HubSpot, never through the Pacenote server | | only the token hand-off touches the server |

Draft PRIVACY paragraph for P4 (the UK version says the same):

EN: "**HubSpot (Connect with HubSpot), optional.** If you connect HubSpot in Settings > Integrations > HubSpot, HubSpot asks
you in your browser which portal to use and what to allow; Pacenote then reads and writes only what you approve in Update
HubSpot. The Pacenote server finishes the connection because it holds the app's client secret: it exchanges HubSpot's
one-time code for the access and refresh tokens and seals them, with a key only the server has, into a code valid for two
minutes and bound to your account and this Mac; your browser passes that code to Pacenote on this Mac (127.0.0.1), and the
app hands it back to the server to receive the tokens, so they never appear in a link in readable form and are not stored
on the server. The HubSpot access token lasts about 30 minutes; before it ends the app sends the refresh token through the
server, which adds the secret, passes back the new pair and stores nothing, so Pacenote needs to reach the Pacenote server
about every half hour while you use HubSpot. The server notes only that a connection, a renewal or a revoke happened and
the HubSpot portal id, never a token. The tokens are kept only in this Mac's Keychain. Disconnect asks HubSpot to revoke
the access and removes the tokens from this Mac; HubSpot's own settings also remove Pacenote's access. Pacenote reads and
writes HubSpot only from this Mac, straight to HubSpot. A service key under Advanced works as before and never goes to the
Pacenote server."

UK: "**HubSpot («Підключити HubSpot»), необов'язково.** Якщо ви підключаєте HubSpot у Settings > Integrations > HubSpot,
HubSpot у браузері питає, який портал використати і що дозволити; далі Pacenote читає і пише лише те, що ви підтверджуєте в
Update HubSpot. Підключення завершує сервер Pacenote, бо він тримає секрет клієнта застосунку: він обмінює одноразовий код
HubSpot на токени доступу й оновлення і запечатує їх ключем, який є лише в сервера, у код, чинний дві хвилини й прив'язаний
до вашого акаунта та цього Мака; браузер передає цей код Pacenote на цьому Маку (127.0.0.1), а застосунок віддає його
серверу, щоб отримати токени, тож вони ніколи не з'являються в посиланні у відкритому вигляді і не зберігаються на
сервері. Токен доступу HubSpot живе близько 30 хвилин; перед його закінченням застосунок надсилає токен оновлення через
сервер, який додає секрет, віддає нову пару і нічого не зберігає, тому Pacenote має діставати до сервера Pacenote приблизно
раз на півгодини, поки ви працюєте з HubSpot. Сервер фіксує лише факт підключення, оновлення чи відкликання та id порталу
HubSpot, ніколи не токен. Токени лежать лише в Keychain цього Мака. «Відключити» просить HubSpot відкликати доступ і
прибирає токени з цього Мака; доступ Pacenote також прибирається в налаштуваннях самого HubSpot. Pacenote читає і пише в
HubSpot лише з цього Мака, напряму до HubSpot. Сервісний ключ у Advanced працює як раніше і ніколи не йде на сервер
Pacenote."

## 4. Server contract (new routes, defined here, built in the server repo)

Per the Notion precedent; the same auth as the Notion routes (the person's Pacenote account token), the same
`/v1/integrations/` prefix, the same rule that **no route stores a token**.

| Route | Body | Answer | Notes |
|---|---|---|---|
| `POST /v1/integrations/hubspot/start` | `{port, leads}` | `{authorize_url}` | `leads: true` adds the two Leads scopes to the optional scope list (section 6.3). `state` is one-time, 10 minute life, bound to the account and the port. |
| `GET /v1/integrations/hubspot/callback` | HubSpot's `code`, `state` (or `error`) | 302 to `http://127.0.0.1:<port>/hubspot?handoff=...` or `?error=...` | The only route HubSpot calls. The registered redirect URL. |
| `POST /v1/integrations/hubspot/claim` | `{handoff}` | `{access_token, refresh_token, expires_in, hub_id, hub_domain, scopes, user}` | The handoff is sealed, 2 minutes, one use, bound to account and Mac. |
| `POST /v1/integrations/hubspot/refresh` | `{refresh_token}` | the same pair fields | 409 `hubspot_reconnect` when HubSpot refuses the token (revoked, app uninstalled). 503 when the app is not configured. |
| `POST /v1/integrations/hubspot/revoke` | `{refresh_token}` | `{ok: true}` | Server side of Disconnect (section 7). Idempotent: an already revoked token is ok. |

The server logs only: a connection, a renewal or a revoke happened, the account id, the hub id, a result code and a
duration. **Never a token and never a request body** (the refresh token now passes through the server about twice a
connection-hour at most, section 5; the no-body-logging rule is a test on the server, section 9). A rate limit per account
on `/refresh` protects HubSpot's per-app limits.

Whether HubSpot rotates the refresh token on refresh decides what `/refresh` returns (section 9, P0 question 1): the
contract returns `refresh_token` always; the app keeps the one it is given.

## 5. Token lifetime and refresh (the part Notion did not need)

Notion renews only after a 401 (that is what `NotionAuth.refreshAfter401` does; whether Notion tokens also expire on a clock was not checked). HubSpot's access token lives 30 minutes (task text),
so a Mac that is on for a day renews about 48 times, and jobs that outlive a token must not fail.

5.1 **Renew ahead of expiry.** `CRMAuth.token()` returns the access token if `expiresAt - now > 120 s` (the margin
covers a request in flight); otherwise it renews first. The margin and the clock live in one place (testable with a fake
clock, section 9).

5.2 **Single flight.** One refresh at a time, shared by all callers (the same `refreshing` Task idea as `NotionAuth`).
Concurrent callers (the tasks poll, an Update HubSpot preview, an Auto log) wait for the one renewal and take its result.
If HubSpot rotates refresh tokens (P0), a second parallel refresh with the old token would fail, so single flight is a
correctness rule, not only an optimization.

5.3 **One 401 retry.** If HubSpot answers 401 with a token the app thought valid (clock skew, revoked early), the call
renews once and retries once. A second 401 means Reconnect (6.1). The retry is inside `HubSpotConnector.call`, so every
caller gets it; a retried write is only an auth failure that HubSpot rejected before doing anything, so no duplicate is
possible (to confirm, P0 question 9: that HubSpot does no work on a request it answers 401 to).

5.4 **Persist before use, never drop a new pair.** The new pair is written to the Keychain before the access token is
used. If the write fails, the new pair is **kept in memory** (if HubSpot rotates, the old refresh token is already dead
and dropping the new one would strand the connection), the call goes on with it, the write is retried on the next call
and at quit, and the card shows the existing `keys.err.keychain` line. Only a pair held in neither place counts as lost.

5.5 **Jobs that outlive a token, and offline.** Each HTTP request asks for the token again (the provider is per request,
not per connector), so a long job (many pages of owners, a sync-log Undo a day later, the tasks poll) renews in the
middle without a restart. If the renewal fails because the Mac is offline or the server is down, the call fails with the
**network** error, not "reconnect": the record stays, nothing is lost, the next call tries again. Only 409
`hubspot_reconnect` or a refused refresh sets `needsReconnect`.

5.6 **Auto logging.** Auto (`autoLogCall`) runs after a call, and the call page's notes take about 2.5 minutes. It needs
the server (to renew) only when the token is older than 28 minutes. If renewal fails, Auto does not retry in a loop: it
leaves the call as "not logged", records one line in the sync log with the reason ("HubSpot could not be reached to
renew the connection"), and the PM can press Update HubSpot later, where Apply runs the same renewal with a visible error
line. This is a new dependency the service key does not have: **HubSpot through OAuth needs the Pacenote server reachable
about every 30 minutes of use** (a risk, section 11; PRIVACY states it).

5.7 **Tasks polling.** `HubSpotTasks` polls in the Tracker; each poll goes through the same provider, so it renews like
any call and stops polling quietly (shows "Connect again") when `needsReconnect` is set.

## 6. Errors, scopes, the admin case

### 6.1 Reconnect

`needsReconnect` mirrors Notion: set only on 409 `hubspot_reconnect`, or a 401 after one renewal and retry. The card shows
"HubSpot asks to connect again: the access was removed or has expired." with a **Reconnect** button. While it is set, no
request is sent and Auto skips with a sync-log line.

### 6.2 401 and 403 wording by source

`HubSpotConnector.call` takes the source (a closure or flag) so the lines stay true: with the service key it keeps today's
text ("did not accept the key", "needs the scope X on the key"); with OAuth the 401 goes through renewal and Reconnect, and
the 403 says "HubSpot needs the permission X. Connect again to grant it." (re-consent, 6.3). The scope list in Settings
("Scopes the key needs", Copy list) is shown only for the service key; for OAuth the card shows the **granted** scopes
from the record, with the same green or red tick from `CRMScopeCheck`, and a red tick offers Reconnect, not "add it to the
key".

### 6.3 Required and optional scopes

Authorize with the ten current scopes as **required** (`oauth` and the ten `crm.*`), and the two Leads scopes as
**optional** (`optional_scope`, per the CRM spec section 4; confirmed from the docs, see `docs/research/PB-16-p0-hubspot-facts.md`, question 4; the granted list for a portal without Leads is still a live test). A portal whose tier has no
Leads then still installs. Turning on "Propose a Lead" after connecting when `leadsGranted` is false needs a re-consent:
the toggle shows "Connect again to allow Leads" and runs the same connect flow with `leads: true`; it never silently
fails on a 403 later. Decision 6 asks whether to keep Leads optional.

### 6.4 "App Marketplace Access" (a portal admin must allow it)

The task names the **App Marketplace Access** permission: a user without it needs an admin to grant it. What HubSpot
shows such a user is not verified. Two cases:

- **HubSpot redirects back with an error** (`error` in the callback, for example `access_denied` or an install error): the
  server maps it and the loopback carries `?error=...`; the app shows the clear message below.
- **HubSpot shows its own page and never redirects** (**not verified**, P0 question 5): then the app sits in "Waiting for
  HubSpot in your browser". So the waiting line itself carries the hint **from the start**: "If HubSpot says you cannot
  install the app, ask a Super Admin to give you App Marketplace Access, then try again", plus a **Cancel** button and a
  five minute timeout back to idle (Notion's waiting state has Cancel only).

The message text is in section 12 (`hsauth.err.admin`), a short link "How to ask your admin" opens a docs page (a later task) with a paste-
ready note for the admin.

## 7. Disconnect: revoke on both sides

Acceptance: "Disconnect revokes tokens on both sides". Notion's Disconnect only forgets locally; HubSpot's must do more.

7.1 **Order and what is called:**

1. The app sends `POST /v1/integrations/hubspot/revoke {refresh_token}` through the server (the server holds the client
   secret that the revoke needs, **not verified**, P0 question 3), which asks HubSpot to revoke the refresh token. The access tokens it issued stay valid until they expire (up to 30
   minutes) and the app is not uninstalled (contradicted by the docs, see `docs/research/PB-16-p0-hubspot-facts.md`, question 3).
2. On success or on "already revoked", the app deletes the Keychain item, clears `needsReconnect`, the portal card and
   `config.crm.account`; the connection health entry is dropped (`IntegrationIssues.dropDisconnected`).
3. Server side: the server holds nothing to delete (it stores no token), so "both sides" means **HubSpot's token and the
   Mac's copy**, which is what a person means. The server's own record is the log line "a revoke happened".

7.2 **Offline or revoke failure.** If the revoke cannot be done (offline, 5xx), Disconnect still disconnects **locally**
(the person asked to stop Pacenote using HubSpot now) and says honestly: "Disconnected on this Mac. HubSpot could not be
reached to revoke the access; remove Pacenote under Settings > Integrations > Connected apps in HubSpot." with the manage
link. The refresh token is kept in memory for **one retry** until the app quits, never written anywhere else (a retry
button "Revoke now"). Decision 3 asks whether a failed revoke should block the local disconnect instead.

7.3 **Does revoke affect other people?** A portal can have several Pacenote installs (two Macs, two colleagues). Each
authorization yields its own refresh token (**not verified**: whether HubSpot treats a second authorization of the same
portal as a replacement that invalidates the first, P0 question 6). If it does, Disconnect on one Mac would break the
other; the spec then shows a warning before Disconnect and the second Mac meets Reconnect. If it does not, Disconnect
touches only this token. Decision 3. **Uninstalling the app in HubSpot** (the portal's own Connected apps page) is expected to revoke
all of that portal's tokens (**not verified**, P0 question 3): every Mac meets 409 `hubspot_reconnect` and the card shows Reconnect (6.1).

7.4 **What Disconnect keeps.** Call links, snapshots, the sync log and settings are kept (the PM may reconnect to the same
portal and continue). The service key is untouched. After Disconnect with a service key present, the key becomes the
source again, which may be another portal, so the portal rules of 3.3 apply.

## 8. The Marketplace app: limits, banner, who sees the button

From the task: a Marketplace distribution app, **25 installs maximum before listing**; **3 independent installs and a
HubSpot review** are needed to be listed; until then HubSpot shows an **"unverified" banner** on the consent page. Facts
about the app itself that the spec needs are decisions, not guesses:

- **One HubSpot developer app**, owned by a Pacenote developer account (not a personal one: decision 9), distribution
  "Marketplace", with the one redirect URL of the server callback, the ten required and two optional scopes.
- **Before listing**, the cap of 25 installs is a hard product limit, so the button cannot be shown to everyone. Options
  and a recommendation are in decision 4. The installs are counted by HubSpot, not by Pacenote; the server can count
  `claim` successes by hub id for its own gate (a number, no names), so that "no new connects after 24" can be enforced
  without asking HubSpot.
- **The "unverified" banner** is HubSpot's and cannot be changed. The Settings card shows a short line before listing:
  "HubSpot shows an unverified notice until Pacenote is listed. It is expected." so a person does not stop at it.
- **The 3 independent installs and the review** are a human process (P5): who the three are, a test portal for the
  reviewer, the listing text, an icon, a privacy URL and a support URL. The listing cannot be requested before the product
  works end to end, so P1 to P4 come first.
- **After listing** the cap no longer applies; the gate in the server is removed by one switch.

## 9. Tests

CoreChecks (pure, in `app/Sources/CoreChecks`, no network):

1. `HubSpotOAuthRecord` encode and decode round trip, missing tokens give nil, an absolute `expiresAt`.
2. `CRMAuth.pick` precedence: OAuth only, key only, both (OAuth wins), neither; `connected` and `source` for each.
3. The authorize URL allow-list: `https` plus the HubSpot hosts confirmed in P0 question 8 (expected `app.hubspot.com`, `app-eu1.hubspot.com`), anything else (`http`, another
   host, `hubspot.com.evil.example`, no scheme) is refused.
4. Loopback parsing: `/hubspot?handoff=...` (length floor like Notion), `error=access_denied`, `error=<other>`, a wrong
   path, an empty query.
5. Expiry logic with a fake clock: fresh (more than 120 s left), within the margin, expired, clock set back.
6. Refresh single flight: 20 concurrent `token()` calls with an expired token make **one** refresh call (a counting fake
   server), all get the same new token; a failing refresh makes all fail with the same error and does not mark Reconnect on
   a network error, but does on 409.
7. 401 handling in `HubSpotConnector.call` with a fake transport: one 401 then 200 gives a renew and one retry; two 401s
   give Reconnect; with the service key a 401 keeps today's text and never renews.
8. Persist before use: a Keychain write failure keeps the new pair in memory, uses it, retries the write on the next
   call and surfaces the keychain error.
9. Portal rules with OAuth: a record for portal A and a link for portal B refuses a write (the existing `CRMPortal`
   checks compare the portal read from `account-info` before the write with the link's, and a record whose `portalId`
   differs from it forces Reconnect); switching from the key to OAuth on another portal asks for Relink.
10. Disconnect: success, "already revoked", offline (local disconnect, the retry flag set, the retry token held only in
    memory), the Keychain item removed in every case.
11. Error wording by source (6.2): the same 403 gives the key text for the key and the "connect again" text for OAuth.
12. The Leads re-consent: `leadsGranted == false` plus the Leads toggle on returns the "connect again" state, not a call.
13. No token in any log line, analytics event or error text: a scan of the strings the new code produces with a sentinel
    token in the fixtures.

Server tests (in the server repo): `state` one-time and bound to the account and port; handoff single use and 2 minute
life; a handoff from another account or Mac is refused; `/refresh` and `/revoke` call HubSpot with the secret and store
nothing; **no log line contains a token or a body** (a test that captures all log output during a full flow with sentinel
tokens); rate limit; 503 when not configured; the install gate (decision 4).

**Phase 0 gate: facts to confirm on a HubSpot developer test account** (every one is "not verified" above; web access was denied while writing this spec, so none was read from HubSpot's documentation):

1. Does the refresh token **rotate** on refresh? (decides single flight severity and the `/refresh` answer).
2. The real access token lifetime (`expires_in`) and the renewal endpoint and its parameters.
3. The revoke call: does it need the client secret, does revoking the refresh token also kill access tokens, and is the
   app uninstalled from the portal by it?
4. `optional_scope` support in the authorize URL, and what `scopes` the token reports for a portal without Leads.
5. What a user without **App Marketplace Access** sees: an error redirect to our callback, or only HubSpot's own page.
6. Does a second authorization of the same portal (another user or Mac) invalidate the first token?
7. A way to read the portal id and the granted scopes from a token (the token-info call), and whether it works with the
   access token alone.
8. The EU data center: the authorize host and the API base for an EU portal (the CRM spec says the API base is the same;
   confirm for the OAuth token endpoints).
9. Whether HubSpot answers 401 before doing any work on an expired token (for the retry rule in 5.3).
10. The consent page text and the "unverified" banner for a distribution app under the cap, and how HubSpot counts the 25
    installs (per portal or per user, whether an uninstall frees a slot, whether test portals count).
11. The exact HubSpot names in our texts: the permission "App Marketplace Access", the role "Super Admin", the menu
    path where an admin grants it and where a person removes a connected app. The UI strings of section 12 use
    "Settings > Users & Teams" and "Connected apps" until this is confirmed.

Manual checks (a real portal, after P2, by the owner or QA): connect, a call logged through Update HubSpot, Undo, wait 35
minutes and write again (renewal), kill the network during a renewal, Disconnect with the network on and off, uninstall
in HubSpot and see Reconnect, a user without App Marketplace Access, an EU portal, a portal without Leads.

## 10. Phases

| Phase | What | Gate to go on |
|---|---|---|
| P0 | The HubSpot developer account and app (distribution Marketplace, not listed), a test portal, the eleven facts of section 9, written into this spec as "verified on <date>". No code. | all eleven answered; decisions 1 to 4 and 9 taken |
| P1 | Server: the five routes of section 4, the install gate, the no-token-logging test, the server tests. | server tests green; a curl-level connect on the test portal |
| P2 | App: `HubSpotOAuthRecord`, `CRMAuth`, the token provider, single flight, the 401 retry, Connect with HubSpot, the Settings card, the `hubspotKey` places of section 1 moved, CoreChecks 1 to 9, 11 to 13. | CoreChecks green; manual connect and 35 minute renewal |
| P3 | Disconnect with revoke (CoreChecks 10), the portal rules for source switches, Reconnect, Auto and tasks behavior on a failed renewal. | manual: disconnect on and off line, uninstall in HubSpot |
| P4 | EN and UK texts, docs EN and UK, PRIVACY EN and UK, CHANGELOG, update `hubspot-crm-integration.md` sections 4, 8, 10, the "ask your admin" docs page. | docs lint, the UK mirror says the same |
| P5 | The 3 independent installs, the listing request and review, the banner copy, removing the install gate on listing. | HubSpot approves the listing |

P2 and P3 are Swift and need a Mac to build and check (`swift build`, `swift run CoreChecks`); the server work in P1 does
not. The release that ships P2 to P4 is a normal release by the owner's word.

## 11. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| The refresh token passes through the Pacenote server on every renewal (about 48 a day of use). | A server that logs bodies or is breached sees tokens in flight. It stores none. | No body logging as a tested rule; short-lived handoffs; the server never writes a token to disk or a log; PRIVACY says it plainly; decision 1 offers a server-side-storage alternative and recommends against it. |
| HubSpot through OAuth needs the Pacenote server reachable every 30 minutes of use. | An outage of the server stops HubSpot writes after the current token ends (Auto does not log, Update HubSpot shows an error). The service key has no such dependency. | The service key stays as a spare under Advanced; Auto leaves a clear sync-log line; the error says the server, not HubSpot, is the problem. |
| The 25 install cap before listing. | A 26th person cannot install. | The install gate and decision 4; the key stays for everyone else. |
| The listing review rejects or delays. | The cap stays. | Start the review preparation early (P5 prepares the three installs during P2); the key path is not removed. |
| Rotating refresh tokens plus two Macs on one portal. | One Mac's renewal could invalidate the other's. | P0 question 6; per-Mac tokens; a warning on Disconnect; Reconnect is a clean recovery. |
| A person has OAuth on portal A and an old key for portal B. | Writes could go to the wrong portal. | OAuth wins; portal stored in the record; existing portal refusal and Relink rules; the card names the portal in use. |
| A write interrupted by an expiring token. | A half-done Apply. | The token is asked per request; the existing Apply rules (association first, fields last, Undo) already tolerate a failure in the middle; the 401 retry is safe (5.3). |
| HubSpot API facts differ from the assumptions here. | Design changes. | Phase 0 gate; every unverified fact is marked. |
| The Keychain prompt on a new build (the 0.8.7.1 freeze) for a second Keychain item. | A frozen start. | Reads stay off the main thread, presence checks use `has`, as for `notionOAuth`. |
| Windows client later. | The loopback and Keychain parts are Mac only. | The server contract is client-neutral (section 4); decision 12. |

## 12. Texts, docs and the files that change later (not in this step)

Proposed UI texts, new keys under `hsauth.*` (same style and wording as the shipped `ntauth.*` keys, read in both
`en.json` and `uk.json`; the UK UI keeps "Update HubSpot" as the button name and writes "Мака" and "підключитись"), EN and UK, to be added together to
`app/Resources/i18n/en.json` and `uk.json` in P4. No em dash.

| Key | EN | UK |
|---|---|---|
| `hsauth.connect` | Connect with HubSpot | Підключити HubSpot |
| `hsauth.hint` | Opens HubSpot in your browser: pick your portal and approve. The token stays in this Mac's Keychain. | Відкриває HubSpot у браузері: оберіть портал і підтвердьте доступ. Токен лишається в Keychain цього Мака. |
| `hsauth.waiting` | Waiting for HubSpot in your browser… | Чекаємо на HubSpot у браузері… |
| `hsauth.waiting.admin` | If HubSpot says you cannot install the app, ask a Super Admin to give you App Marketplace Access, then try again. | Якщо HubSpot пише, що ви не можете встановити застосунок, попросіть Super Admin дати вам App Marketplace Access і спробуйте ще раз. |
| `hsauth.cancel` | Cancel | Скасувати |
| `hsauth.portal` | HubSpot: {name} | HubSpot: {name} |
| `hsauth.connected.hint` | Connected with HubSpot. Pacenote reads and writes only what you approve in Update HubSpot. | Підключено через HubSpot. Pacenote читає і пише лише те, що ви підтверджуєте в Update HubSpot. |
| `hsauth.unverified` | HubSpot shows an unverified notice until Pacenote is listed in the HubSpot App Marketplace. This is expected. | HubSpot показує позначку «не верифіковано», доки Pacenote не додано в HubSpot App Marketplace. Це очікувано. |
| `hsauth.reconnect` | HubSpot asks to connect again: the access was removed or has expired. | HubSpot просить підключитись знову: доступ прибрали або він застарів. |
| `hsauth.reconnect.button` | Reconnect | Підключити знову |
| `hsauth.disconnect` | Disconnect | Відключити |
| `hsauth.disconnect.done` | Disconnected. The access was revoked in HubSpot and removed from this Mac. | Відключено. Доступ відкликано в HubSpot і прибрано з цього Мака. |
| `hsauth.disconnect.local` | Disconnected on this Mac. HubSpot could not be reached to revoke the access; remove Pacenote under Connected apps in HubSpot. | Відключено на цьому Маку. HubSpot недосяжний, тому доступ не відкликано; приберіть Pacenote у розділі Connected apps у HubSpot. |
| `hsauth.disconnect.retry` | Revoke now | Відкликати зараз |
| `hsauth.disconnect.shared` | Other Macs or people may use the same HubSpot portal. Disconnecting here may disconnect them too. | Той самий портал HubSpot можуть використовувати інші Маки чи люди. Відключення тут може відключити і їх. |
| `hsauth.manage` | Manage access in HubSpot | Керувати доступом у HubSpot |
| `hsauth.manual` | Use a service key instead | Натомість сервісний ключ |
| `hsauth.manual.unused` | Not used while HubSpot is connected with Connect with HubSpot. Remove it, or keep it as a spare. | Не використовується, поки HubSpot підключено через «Підключити HubSpot». Видаліть його або лишіть про запас. |
| `hsauth.err.signIn` | Sign in to Pacenote first: Connect with HubSpot goes through your Pacenote account. | Спершу увійдіть у Pacenote: «Підключити HubSpot» іде через ваш акаунт Pacenote. |
| `hsauth.err.server` | The Pacenote server cannot connect HubSpot right now. Try again later, or use a service key. | Сервер Pacenote зараз не може підключити HubSpot. Спробуйте пізніше або скористайтесь сервісним ключем. |
| `hsauth.err.denied` | HubSpot was not connected: the access was cancelled in the browser. | HubSpot не підключено: доступ скасували в браузері. |
| `hsauth.err.exchange` | HubSpot did not finish the connection. Try Connect with HubSpot again. | HubSpot не завершив підключення. Спробуйте «Підключити HubSpot» ще раз. |
| `hsauth.err.admin` | Your HubSpot user cannot install apps. Ask a Super Admin of the portal to give you App Marketplace Access (Settings > Users & Teams), then connect again. | Ваш користувач HubSpot не може встановлювати застосунки. Попросіть Super Admin порталу дати вам App Marketplace Access (Settings > Users & Teams) і підключіться знову. |
| `hsauth.err.renewOffline` | Pacenote could not reach the server to renew the HubSpot connection. Try again in a minute. | Pacenote не зміг зв'язатися із сервером, щоб оновити підключення до HubSpot. Спробуйте за хвилину. |
| `hsauth.leads.again` | Connect again to allow Leads. | Підключіть знову, щоб дозволити Leads. |

The menu and role names in `hsauth.err.admin` and `hsauth.disconnect.local` (Settings > Users & Teams, Connected apps,
Super Admin) are confirmed from the docs (`docs/research/PB-16-p0-hubspot-facts.md`, question 11), with one fix: HubSpot writes "Integrations > Connected Apps"; the permission may appear as "App Marketplace access". Other changes, each its own later task: `PRIVACY.md` and `PRIVACY.uk.md` (a "HubSpot through OAuth" paragraph in the
style of the Notion one: the browser consent, the server finishes it with the app's client secret, the sealed two minute
handoff, tokens only in this Mac's Keychain, the server stores nothing and renews and revokes on request, logs no token,
HubSpot's own settings also remove access; the service key never goes to the server; and the line about the server being
needed about every 30 minutes); `docs/en/live-tips.md` and `docs/uk/` (the HubSpot section, the admin note, Disconnect);
`CHANGELOG.md` Unreleased (one entry); `docs/specs/hubspot-crm-integration.md` sections 1, 4 (scopes and OAuth), 8
(portal with OAuth) and 10 (decision 1 closed); `rules/crm.yaml` auth text; `SettingsSearch` entries for the new rows.

## 13. Decisions for Bohdan

Each: the question, why it arises, options, recommendation.

1. **Where does the refresh token live?** Why: the access token lasts 30 minutes, renewal needs the client secret, and
   the secret cannot ship in the Mac app, so the server is involved in every renewal; privacy comes first.
   (a) On the Mac, in the Keychain, sent to the server for each renewal, the server stores nothing (the Notion model).
   (b) Encrypted on the server, the Mac holds only a session handle (fewer transits, but the server holds a standing
   credential for every user's CRM and becomes a high-value target).
   **Recommend (a).** The server never holds a credential that outlives a request; a server leak gives no HubSpot access;
   it is consistent with the shipped Notion rule and PRIVACY. Cost: the server must be reachable every 30 minutes (risk
   in section 11).

2. **Renew ahead of expiry or only after a 401?** Why: Notion renews after a 401; HubSpot tokens expire on a clock and a
   renewal in the middle of an Apply is worse than one before it. (a) After a 401 only. (b) Ahead of expiry with a 120
   second margin, plus one 401 retry. **Recommend (b).** Fewer failed requests and no half-done Applies; a 401 retry
   still covers clock skew.

3. **What does Disconnect do?** Why: the task says it revokes both sides, yet a failed revoke or other installs of the
   same portal complicate it. (a) Always disconnect locally; revoke through the server; if the revoke fails say so and
   offer "Revoke now" once. (b) Block the local disconnect until the revoke works. (c) Local only like Notion.
   **Recommend (a).** The person asked to stop; blocking would trap them offline; (c) fails the acceptance. Add the
   "other Macs may be disconnected too" warning only if P0 question 6 says a second authorization invalidates the first.

4. **Who sees "Connect with HubSpot" before the listing (25 installs cap, unverified banner)?** Why: a hard cap of 25
   installs and a banner that may scare people. (a) Everyone, first come first served, the server stops new connects at
   the cap (25 by HubSpot's count, so a safety margin may be wanted; P0 question 10) and shows "full, use a service key". (b) Invite only: a hidden switch (a code or a plan flag) for the first 25,
   chosen by the owner, so the three independent installs for the review are people the owner picked. (c) Not shown until
   listed. **Recommend (b) for P2 to P5, then (a) after listing.** The three independent installs must be real and
   selected, a public button can burn the cap on strangers, and the key remains for everyone else.

5. **OAuth or the service key when both are present?** Why: both can sit in the Keychain, possibly for different portals.
   (a) OAuth wins, the key is a spare (Notion's rule). (b) The person picks the active one. (c) The newest connection
   wins. **Recommend (a).** The same as Notion, predictable; the card names the portal in use; existing portal checks
   protect the links.

6. **Are the Leads scopes required or optional in the consent?** Why: a portal without the Leads feature may not be able
   to grant them and the install would fail. (a) Optional, asked again only when "Propose a Lead" is turned on.
   (b) Required with the rest. (c) Never in OAuth (Leads stay key only). **Recommend (a),** if P0 question 4 confirms
   optional scopes; otherwise (c) until it does.

7. **Show the scope list for OAuth?** Why: with the key the person must add scopes by hand; with OAuth the consent shows
   them. (a) Show the granted scopes with ticks and a Reconnect on a red tick. (b) Hide the list. **Recommend (a),** it
   keeps the existing checker useful and explains a 403 after a partial grant.

8. **What does Auto logging do when renewal fails?** Why: Auto runs unattended and OAuth adds a server dependency.
   (a) Skip, one sync-log line, the PM uses Update HubSpot. (b) Retry for some minutes in the background. (c) Fall back to
   the service key if present. **Recommend (a).** No loops, no silent switch to another credential (it could be another
   portal); the line tells the PM what to do.

9. **Who owns the HubSpot developer account and the app?** Why: the app, its secret and its listing live under one
   account; the white-label line for Bohdan's employer is separate and must not share it. (a) A dedicated Pacenote
   developer account with a shared company mailbox. (b) Bohdan's personal HubSpot account. **Recommend (a),** so the
   product does not depend on a person's login; the secret goes to the server's secrets file by variable name only
   (names to be chosen in P1, for example `HUBSPOT_CLIENT_ID` and `HUBSPOT_CLIENT_SECRET`, values never in a document).

10. **Name of the card and the key.** Why: the task says "Private app key", the code and settings say "Service key", the
    PB-16 text on the board says Marketplace app. (a) Keep "Service key" in the UI and call the path "Use a service key
    instead". (b) Rename to "Private app key". **Recommend (a),** the UI already uses HubSpot's current name; the docs
    mention both once.

11. **The consent shows "unverified": do we wait for the listing before telling anyone?** Why: the banner is HubSpot's
    and may look untrustworthy. (a) Show the one-line explanation on the card before the button (`hsauth.unverified`).
    (b) Say nothing. **Recommend (a),** and put the same line in the docs page.

12. **Windows parity.** Why: a Windows client is in progress and OAuth is Mac code (Keychain, loopback receiver).
    (a) The server routes are client-neutral; the Windows client implements the same four steps later and is added to
    `docs/parity.md`. (b) Mac only and the key on Windows. **Recommend (a),** the contract costs nothing now; add the row
    to the parity checklist in P4.

13. **Two Macs or two people on one portal.** Why: renewal is per Mac; a second authorization may or may not invalidate
    the first. (a) Per-Mac tokens, a warning on Disconnect only if P0 says it is needed. (b) One shared connection per
    portal on the server (needs server storage, contradicts decision 1). **Recommend (a).**

14. **Order of work: P0 first, and the spend.** Why: P0 costs a day and a developer account but removes the unverified
    facts, and P5 needs real installs. (a) P0 now, P1 to P4 after the answers, P5 in parallel with P2. (b) Build first,
    verify later. **Recommend (a).** Eleven facts here are unverified; building on them risks rework in the server and the
    token logic. Priority stays P3 per the board; the owner can raise it.

## 14. Acceptance lines of PB-16 and where each is met

| Acceptance line (task) | Section |
|---|---|
| Marketplace app, max 25 installs, 3 independent installs and review, unverified banner | 8, decisions 4 and 11 |
| Token lives 30 min; refresh needs the secret, so refresh goes through the server | 4, 5 |
| Settings > Integrations > HubSpot > Connect with HubSpot, opens OAuth in the browser, returns to the app | 3.1, 3.5, 12 |
| Where the refresh token lives, decided in the spec, privacy first | 0, 3.6, decision 1 |
| A clear message when the portal needs App Marketplace Access from an admin | 6.4, `hsauth.err.admin`, `hsauth.waiting.admin` |
| The private key stays under Advanced | 3.3, `hsauth.manual`, decision 5 and 10 |
| Disconnect revokes on both sides | 7, decision 3 |
| EN and UK, docs, PRIVACY | 3.6, 12, phase P4 |
