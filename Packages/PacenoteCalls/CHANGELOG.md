# PacenoteCalls changelog

The version is in `VERSION` (semantic versioning; before 1.0.0 a MINOR may still change the API and says so here).
A release is tagged `calls-vMAJOR.MINOR.PATCH` in this repository.

## 0.1.0

- First version (PB-145 stage 1, first slice), the library `PacenoteCallsCore` (Foundation only).
- `CallHost`: what a host app provides (`storageRoot`, `currentUser`, `currentOrg`, `server`, `displayName`,
  `log(_:)`), with `CallUser`, `CallOrg` and `CallServerClient`. The package reads no state of the app it runs in.
- `MeetingCallLock`: one call per meeting on this Mac when Pacenote and a host app are both open. A `flock` per
  meeting (keyed by the calendar event id, `calendarEventID(eventIdentifier:start:)`) in one folder per user, freed
  when the holding app quits or crashes; a refused start gets the holder's name.
- `CallStartPlan`: a start from a host app opens only the live tips window; Pacenote's own starts are unchanged.
- Not yet: the preparation views, the tips window, the calendar, the after-call flow, the AI routes (next versions).
