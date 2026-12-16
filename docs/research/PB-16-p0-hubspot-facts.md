# PB-16 P0: HubSpot OAuth facts from public docs

Date: 2026-12-16. Source: public HubSpot documentation only (developers.hubspot.com, knowledge.hubspot.com).
No HubSpot account was used or created. Each answer lists the pages that were opened, one short quote, and a verdict.
Verdicts: **confirmed** (the docs say what the spec assumed), **contradicted** (the docs say something else),
**needs a live test portal** (the docs are silent or hedge).

Background that touches several answers: HubSpot has deprecated the v1 OAuth endpoints, and the v1 changelog sets
their full sunset for February 16, 2027. The replacements are dated paths on `https://api.hubapi.com`:
`POST /oauth/2026-03/token`, `POST /oauth/2026-03/token/introspect`, `POST /oauth/2026-03/token/revoke` (the latest
reference pages show the same calls under `/oauth/2026-09/...`). All take a form-encoded body with credentials in the
body, never in the URL. Source: https://developers.hubspot.com/changelog/v1-oauth-api-deprecation and
https://developers.hubspot.com/docs/api-reference/legacy/authentication/oauth-tokens/v1/migration-guide

## 1. Does the refresh token rotate on refresh?

- Answer: The official docs do not say. HubSpot's own developer blog says the refresh response may carry a new refresh
  token and tells apps to always keep the latest one. The reference pages show no refresh token in the refresh response.
  A community moderator post (July 2026, no doc cited) says HubSpot rotates; that is not documentation.
- URL: https://developers.hubspot.com/blog/oauth-token-management-hubspot-integrations
- Quote: "potentially a new refresh token - always use the latest one"
- Verdict: **needs a live test portal**. Reason: the docs hedge. Design for rotation (single flight, store the newest
  refresh token the server returns) until a test shows the old token still works after a refresh.

## 2. Access token lifetime and the renewal endpoint

- Answer: Access tokens live 30 minutes (`expires_in` is 1800 seconds). Renewal is a form-encoded POST with
  `grant_type=refresh_token`, `refresh_token`, `client_id`, `client_secret`. Use `POST https://api.hubapi.com/oauth/2026-03/token`
  (or the later dated version); `/oauth/v1/token` still works but stops on February 16, 2027.
- URLs: https://developers.hubspot.com/blog/oauth-token-management-hubspot-integrations,
  https://developers.hubspot.com/docs/api-reference/auth-oauth-v3/guide,
  https://developers.hubspot.com/docs/api-reference/legacy/authentication/oauth-tokens/v1/migration-guide
- Quote: "The access token is good for 30 minutes."
- Verdict: **confirmed** (30 minutes and the parameters). New fact: the server must call the dated endpoint, not v1.

## 3. Revoke: client secret, effect on access tokens, uninstall

- Answer: The v1 call `DELETE /oauth/v1/refresh-tokens/{token}` takes only the token, deletes only the refresh token,
  leaves the access tokens it issued valid, and does not uninstall the app. Its replacement
  `POST /oauth/2026-03/token/revoke` takes `client_id`, `client_secret`, `token`, `token_type_hint` in the body; the
  reference does not mark the secret required and does not say what happens to access tokens.
- URLs: https://developers.hubspot.com/docs/api/oauth/tokens,
  https://developers.hubspot.com/docs/api-reference/latest/authentication/oauth-tokens/revoke-token,
  https://developers.hubspot.com/docs/api-reference/legacy/authentication/oauth-tokens/v1/delete-refresh-token
- Quote: "Access tokens generated with the refresh token will not be deleted."
- Verdict: **contradicted** for the access tokens (they survive the revoke, up to 30 minutes) and for uninstall (revoke
  does not uninstall). Whether the new revoke call needs the secret: **needs a live test portal**. Keeping the revoke on
  the server is still right, because the new call sends the secret.

## 4. `optional_scope` and the scopes a portal without Leads reports

- Answer: The authorize URL supports an `optional_scope` parameter. Optional scopes are dropped when the chosen account
  has no access to that tool, and the app must read the token to learn which optional scopes were granted. The docs do
  not name the Leads scopes in this context.
- URL: https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/oauth/working-with-oauth
- Quote: "Optional scopes will be automatically dropped from the authorization request"
- Verdict: **confirmed** for the mechanism. The exact `scopes` list for a portal without Leads: **needs a live test
  portal**. Note: a scope listed in the URL but not in the app's auth settings is an error, and a scope that is required
  in the app settings must not also be in `optional_scope`.

## 5. A user without App Marketplace Access: redirect back or HubSpot's own page?

- Answer: HubSpot's knowledge base describes its own message and a "request access" flow that notifies Super Admins.
  It does not say that HubSpot redirects to the app's callback in this case. The developer page only says such a failed
  `AUTHORIZATION_REQUEST` is logged as an error, and shows a generic error redirect with `error` and `error_description`.
- URLs: https://knowledge.hubspot.com/integrations/manage-access-to-apps,
  https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/oauth/working-with-oauth
- Quote: "Please contact your super admin to request access."
- Verdict: **needs a live test portal**. Reason: the docs show HubSpot's own page and never mention a redirect, which
  supports the spec's "no redirect" branch (the waiting line hint and the five minute timeout stay).

## 6. A second authorization of the same portal

- Answer: The official blog says there is one refresh token per installation. Nothing official says whether a second
  authorization (another user or Mac) replaces or invalidates the first. The knowledge base shows apps installed per user
  in one account (an "Installed by" count, uninstall per user). Community posts disagree (same token on reinstall,
  token per user plus portal); they are not documentation.
- URLs: https://developers.hubspot.com/blog/oauth-token-management-hubspot-integrations,
  https://knowledge.hubspot.com/integrations/manage-access-to-apps
- Quote: "You get one refresh token per installation."
- Verdict: **needs a live test portal**. Reason: the docs are silent on a second authorization. If rotation (question 1)
  holds and two Macs share one token, one Mac's refresh would break the other, so the test must cover two Macs.

## 7. Reading the portal id and scopes from a token (introspection)

- Answer: `POST https://api.hubapi.com/oauth/2026-03/token/introspect` (latest reference: `/oauth/2026-09/...`) returns
  `active`, `hub_id`, `scopes`, `user`, `hub_domain`, `app_id`, `expires_in` and more, for an access or a refresh token.
  The body carries `client_id` and `client_secret`; the v3 guide calls the secret required. The old access-token-only
  call `GET /oauth/v1/access-tokens/{token}` ends on February 16, 2027.
- URLs: https://developers.hubspot.com/docs/api-reference/latest/authentication/oauth-tokens/token-introspect,
  https://developers.hubspot.com/docs/api-reference/auth-oauth-v3/guide
- Quote: "Returns validity and metadata for access and refresh tokens."
- Verdict: **confirmed** for the endpoint and fields. **Contradicted** for "with the access token alone": after
  February 2027 introspection needs the client secret, so it is a server call (the server already returns `hub_id`,
  `hub_domain`, `scopes`, `user` from `/claim`).

## 8. Regional hosts for the authorize URL

- Answer: All developer docs use `https://app.hubspot.com/oauth/authorize` and `https://api.hubapi.com` for tokens. The
  knowledge base says that for accounts moved to the EU data center, public app authorization is not affected and the
  authorization URL stays on `app.hubspot.com`. `app-eu1.hubspot.com` appears only in community posts, not in the docs.
  An account-specific form `https://app.hubspot.com/oauth/{accountId}/authorize` is documented.
- URLs: https://knowledge.hubspot.com/account-management/migrate-your-account-data-to-hubspots-eu-data-center,
  https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/oauth/working-with-oauth
- Quote: "Authorization URLs should still be shared at the app.hubspot.com URL."
- Verdict: **contradicted** for `app-eu1.hubspot.com` as a needed authorize host. `app.hubspot.com` is **confirmed**.
  Whether `app-eu1.hubspot.com` also works if HubSpot ever returns it: needs a live EU test portal.

## 9. Side effects of a request answered 401

- Answer: The docs only say 401 means the authentication is invalid. They do not say whether HubSpot does any work
  before it answers 401.
- URL: https://developers.hubspot.com/docs/api/error-handling
- Quote: "Returned when the authentication provided is invalid."
- Verdict: **needs a live test portal**. Reason: the docs are silent. HubSpot's blog recommends refreshing before the
  token ends rather than waiting for a 401, which lowers the risk either way.

## 10. Install caps before a Marketplace listing, unverified app

- Answer: A Marketplace (distribution) OAuth app built on the developer platform 2025.2 or later is capped at 25 accounts
  until it is reviewed and listed; developer test accounts do not count. Until verified, the install shows a warning
  banner and the user must type "I accept the risk" and click Connect. The docs do not say whether an uninstall frees a
  slot, or whether two users of one account count once.
- URLs: https://developers.hubspot.com/docs/apps/developer-platform/build-apps/manage-apps-in-hubspot,
  https://developers.hubspot.com/changelog/new-marketplace-distribution-app-install-limits,
  https://developers.hubspot.com/changelog/new-confirmation-step-for-unverified-third-party-app-installs
- Quote: "can be installed in up to 25 accounts (not including developer test accounts)"
- Verdict: **confirmed** for 25, counted per account, test accounts excluded, and the banner. New fact: a typed
  confirmation step. Uninstall freeing a slot: **needs a live test portal**.

## 11. Exact HubSpot UI names

- Answer: The role is "Super Admin". The permission is "App Marketplace access" (Account tab, under "Settings access" in
  user permissions; another article writes "App Marketplace Access"). Users are edited under the settings icon, then
  "Users & Teams". Connected apps live under the settings icon, then "Integrations > Connected Apps"; a Super Admin
  uninstalls per user from Manage access, the "Installed by" tab.
- URLs: https://knowledge.hubspot.com/user-management/hubspot-user-permissions-guide,
  https://knowledge.hubspot.com/integrations/manage-access-to-apps
- Quote: "App Marketplace access"
- Verdict: **confirmed**, with two corrections: HubSpot writes "Connected Apps" (capital A) under "Integrations", and
  "App Marketplace access" may appear with a lowercase "access". Uninstalls can take up to 30 minutes to take effect.

## Summary

| # | Question | Verdict |
|---|---|---|
| 1 | Refresh token rotation | needs a live test portal (docs hedge) |
| 2 | Access token lifetime, renewal endpoint | confirmed (30 min; use dated endpoint) |
| 3 | Revoke: secret, access tokens, uninstall | contradicted (access tokens survive, no uninstall); secret needs a live test |
| 4 | `optional_scope` for Leads | confirmed (mechanism); Leads scope list needs a live test |
| 5 | No App Marketplace Access: redirect? | needs a live test portal (docs show HubSpot's own page) |
| 6 | Second install on the same portal | needs a live test portal |
| 7 | Token introspection | confirmed; contradicted for "access token alone" |
| 8 | Regional authorize host | contradicted for app-eu1; app.hubspot.com confirmed |
| 9 | Side effects of a 401 | needs a live test portal |
| 10 | Install caps, unverified app | confirmed (25 accounts, test accounts excluded, typed confirm); uninstall slot needs a live test |
| 11 | Exact UI names | confirmed with small corrections |

## Spec impact

- Section 3.1 (connect flow, step 2) and section 9 (test 3, the allow-list): the authorize URL allow-list is
  `app.hubspot.com` only; `app-eu1.hubspot.com` is not documented (question 8). Marker in 3.1 replaced.
- Sections 4 and 5 (server contract, token renewal): the server should call `POST /oauth/2026-03/token` (or newer), not
  `/oauth/v1/token`, which ends on February 16, 2027 (question 2). Single flight stays, rotation is not ruled out
  (question 1).
- Section 5 (the retry after a 401): unchanged, still a live test (question 9).
- Section 6.3 (Leads as optional scopes): `optional_scope` confirmed (question 4). Marker replaced.
- Section 6.4 (App Marketplace Access): HubSpot shows its own "contact your super admin" page with a request flow; keep
  the waiting hint and the timeout (question 5).
- Section 7.1 (revoke): revoking the refresh token does not kill access tokens (they live up to 30 minutes) and does
  not uninstall the app; the server should call `POST /oauth/2026-03/token/revoke` (question 3). Marker on access tokens
  replaced; the secret marker stays.
- Section 7.3 (several installs, uninstall): still a live test (question 6). Per-user installs exist in one account.
- Section 8 (Marketplace limits): add the typed "I accept the risk" step to the consent description; 25 counts accounts,
  test accounts excluded (question 10).
- Section 9 (the Phase 0 gate list) and section 10 (phase P0): questions 2, 4, 7, 8, 11 are settled from the docs; 1, 5, 6, 9 and parts of 3 and 10 still need a
  test portal.
- Section 11 (risks): add the v1 sunset on February 16, 2027 as a dated constraint.
- Section 12 (UI strings): write "Connected Apps" under "Integrations" in `hsauth.disconnect.local` and 7.2; the
  role and permission names are confirmed (question 11). Marker replaced.
