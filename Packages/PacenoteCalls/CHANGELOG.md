# PacenoteCalls changelog

The version is in `VERSION` (semantic versioning; before 1.0.0 a MINOR may still change the API and says so here).
A release is tagged `calls-vMAJOR.MINOR.PATCH` in this repository.

## 0.2.0

- PB-145 stage 2. No removed or renamed API: a host written for 0.1.0 builds unchanged (the new `CallHost` members
  have defaults).
- Calendar of the day: `CallHost.calendar` (`CallCalendarSource`, default nil), `CallCalendarEvent`,
  `CallCalendarDay.events(on:from:)`, and `CallCalendarEventID` with the ids Pacenote uses (`mac`, the lock's id of a
  Mac calendar event; `google`, "g:" + the Google event id + "@" + the start in seconds), so a host locks the same
  meeting as Pacenote.
- Brief freshness: `CallBriefFreshness` (the rules of rules/freshness.json, the scan of changed files, the stale rule,
  and Home's "prepared" rules), moved from the Pacenote app without a change; the app uses it from here.
- After the call: `CallSession` (start takes the meeting's lock, `end` frees it and calls `CallHost.callEnded(_:)`
  once with a `CallEndedEvent`) and `CallServerSync` (requests only below the host client's base URL, sent only
  through `CallServerClient`; nothing without a client).
- AI routes: `CallAIRoute` (kinds: model on this Mac, signed-in account, API key), `CallHost.aiRoutes` (default
  empty; the account sign-in stays with the host), `CallAIRoutePlan.order(job:available:origin:)` (for a host app:
  model on this Mac when the job can run on it, then signed-in accounts, then API keys; Pacenote's own order kept as
  it is) and `CallAIRouteReport` (which route answered, what failed before it, one log line).
- Not yet: the preparation views, the tips window, the recorder and the tips engine.

## 0.1.0

- First version (PB-145 stage 1, first slice), the library `PacenoteCallsCore` (Foundation only).
- `CallHost`: what a host app provides (`storageRoot`, `currentUser`, `currentOrg`, `server`, `displayName`,
  `log(_:)`), with `CallUser`, `CallOrg` and `CallServerClient`. The package reads no state of the app it runs in.
- `MeetingCallLock`: one call per meeting on this Mac when Pacenote and a host app are both open. A `flock` per
  meeting (keyed by the calendar event id, `calendarEventID(eventIdentifier:start:)`) in one folder per user, freed
  when the holding app quits or crashes; a refused start gets the holder's name.
- `CallStartPlan`: a start from a host app opens only the live tips window; Pacenote's own starts are unchanged.
- Not yet: the preparation views, the tips window, the calendar, the after-call flow, the AI routes (next versions).
