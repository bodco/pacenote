# PacenoteCalls

The parts of a Pacenote call that another Mac app uses with the same implementation, so call preparation and live
tips exist once and improve everywhere at the same time. [Українською](README.uk.md).

Version 0.2.0 (PB-145 stage 2) adds the calendar of the day, the brief freshness rules, the call ended event with the
call's sync, and the AI routes (see "New in 0.2.0" below). Version 0.1.0 was the first slice (PB-145 stage 1):

- `CallHost`: what a host app provides. The package never reads the state of the app it runs in (no singletons, no
  `UserDefaults.standard`, no `Bundle.main`); it gets everything from the host:
  - `storageRoot`: the folder where the host keeps call files,
  - `currentUser` (`CallUser`) and `currentOrg` (`CallOrg`): who works and where, nil when nobody is signed in,
  - `server` (`CallServerClient`): the client for the Pacenote server the host is signed in to, nil without one;
    the package never builds a server address of its own,
  - `displayName`: the name another app shows when this app holds a meeting's call,
  - `log(_:)`: one line for the host's log (never a key, a token or a transcript line).
- `MeetingCallLock`: one call per meeting on this Mac, whichever app starts it. Before a call starts the app takes the
  meeting's lock and keeps it until the call ends; a second app is refused with the name of the first. The key is the
  calendar event id (`MeetingCallLock.calendarEventID(eventIdentifier:start:)`, the event identifier of the Mac
  calendar and the start in whole seconds, the id Pacenote gives a Mac calendar event; an event Pacenote reads from
  Google directly has the id "g:" + the Google event id + "@" + the start in seconds); a call without a calendar event
  takes no lock. The lock is a `flock` on one file per meeting in `~/Library/Application Support/LiveTips/call-locks`
  under the real home folder, so the system frees it when the holding app quits or crashes. A sandboxed host cannot
  write there without an entitlement for that folder and then gets no guard (its starts are never refused).
- `CallStartPlan`: what opens when a call starts. A start from a host app (`.hostApp`) opens only the live tips window:
  no meeting link, no Pacenote window. Pacenote's own starts keep their behaviour (`.pacenote(openMeeting:)`).

### New in 0.2.0

`CallHost` has three more members, each with a default, so a host written for 0.1.0 builds unchanged:

- `calendar` (`CallCalendarSource`, default nil): the calendar the host reads. `events(from:to:)` gives
  `CallCalendarEvent`s (id, title, start, end, meeting link, attendees); `CallCalendarDay.events(on:from:)` gives the
  day's events in order (only those overlapping the day, no duplicate id, none without an id). The ids must be the
  ones Pacenote gives the same meeting, so both apps lock one meeting: `CallCalendarEventID.mac(eventIdentifier:start:)`
  for a Mac calendar event, `CallCalendarEventID.google(eventID:start:)` ("g:" + the Google event id + "@" + the start
  in seconds) for an event read from Google directly.
- `aiRoutes` (`[CallAIRoute]`, default empty): the ways to an AI the host has now, each with a kind: a model on this
  Mac (`.localModel`), an account the person signed in to in the host (`.signedInAccount`: Claude or ChatGPT; the
  sign-in stays with the host, the package only sees the route), an API key (`.apiKey`). The package never signs in,
  holds a key or calls an AI.
- `callEnded(_:)` (default: nothing): the host's after-call flow. `CallSession.start(host:calendarEventID:)` takes the
  meeting's lock (refused with the holder's name like `MeetingCallLock`); `session.end(transcript:)` frees it and
  gives the host one `CallEndedEvent` (call id, meeting id, start, end, length, transcript); a second `end` gives
  nothing new.

And these parts:

- `CallServerSync`: the call's sync with the Pacenote server, only through the host's `server` client. `request` and
  `send` take a path below the client's base URL ("v1/calls/ID"); a full address, "//", "..", "." or a query part is
  refused, and without a client nothing is sent (`.noServer`). The package never builds a server address.
- `CallAIRoutePlan.order(job:available:)`: the order a job tries the host's routes: a model on this Mac first (when
  the job can run on it; live tips cannot, `CallAIJob.tips`), then the signed-in accounts, then the API keys, each
  kind in the host's order. Pacenote passes its own order (`origin: .pacenote(order:)`: the AI chosen in Settings >
  AI first, the model on this Mac last), which the package keeps as it is, so nothing changes for Pacenote's users.
- `CallAIRouteReport`: which route answered a job and what failed before it. `CallAIRouteReport.run(job:order:attempt:)`
  tries each route until one answers; `line` is one log line with route names and short reasons only
  ("prep: answered by claude-account (signed-in account); tried before: local (error)").
- `CallBriefFreshness`: is a preparation (brief) still fresh, and which call it belongs to. The rules of
  `rules/freshness.json` (`Rules(json:)`; `changes(since:roots:rules:)` lists the files changed since the preparation,
  `isStale` is the stale rule: a change, or older than 24 hours with the call on another day) and Home's "prepared"
  rules (`occurrence`, `isCurrent`, `belongsToHeld`). Pacenote uses them from here; they did not change.

Not in the package yet (next versions): the call preparation views (Quick and Expert Meeting Sheet), the tips window
itself, the recorder and the tips engine. Until they move here a host app cannot run a call on its own.

## Using it in a host app

```swift
import PacenoteCallsCore

final class MyHost: CallHost {
    let storageRoot = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Calls")
    var currentUser: CallUser? { CallUser(id: "user-1", name: "Emily Carter") }
    var currentOrg: CallOrg? { nil }
    var server: CallServerClient? { nil }
    let displayName = "My app"
    func log(_ line: String) { print(line) }
}

let host = MyHost()
let id = MeetingCallLock.calendarEventID(eventIdentifier: event.eventIdentifier, start: event.startDate)
if let key = MeetingCallLock.key(calendarEventID: id) {
    switch MeetingCallLock.acquire(key: key, holder: host.displayName) {
    case .success(let lock): /* start the call; keep `lock` until it ends, then lock.release() */ _ = lock
    case .failure(let held): /* say "already running in \(held.holder ?? "another app")" */ _ = held
    }
}
let plan = CallStartPlan.plan(for: .hostApp)   // opensTipsWindow true, opensMeeting false
```

With 0.2.0 a host gives its calendar, routes and after-call handler, and runs a call through a session:

```swift
let meeting = CallCalendarDay.events(on: Date(), from: host.calendar).first
switch CallSession.start(host: host, calendarEventID: meeting?.id) {
case .success(let session):
    let order = CallAIRoutePlan.order(job: .prep, available: host.aiRoutes)
    let report = CallAIRouteReport.run(job: .prep, order: order) { route in /* call the AI */ .answered }
    host.log("AI route: " + report.line)
    session.end()                                  // the host's callEnded(_:) runs once
case .failure(let held): _ = held
}
// in callEnded(_:): CallServerSync.send("v1/calls/" + event.callID, json: body, server: server) { _ in }
```

The sample host app `Samples/HostSample` in this repository does exactly this and builds against the package by path:
`swift build --package-path Samples/HostSample`. It is a command line program, so building it opens no window. Since
0.2.0 it reads its calendar of the day, orders its AI routes for the preparation, logs the route report and handles
the call ended event (without a server, so it syncs nothing).
`tools/tests/test_calls_package.py` builds it on every run of the tools tests.

## Versions and tags

Semantic versioning: MAJOR for a removed or renamed public API, MINOR for a new part, PATCH for a fix. The version is
in `VERSION`, the changes in `CHANGELOG.md` (a section `## VERSION` for every version). Before 1.0.0 a MINOR may still
change the API; the change is named in `CHANGELOG.md`. A release of the package is marked by a tag
`calls-vMAJOR.MINOR.PATCH` in this repository (the app's own tags are `vX.Y.Z`, the design package's `design-v...`),
set together with the version bump, at release time.

SwiftPM fetches a package by URL only when its `Package.swift` is at the root of a repository and its tags are plain
versions, so a host app uses one of these:

1. **A pinned checkout.** Add this repository to the host app as a git submodule (or a checkout) at the tag, and
   depend on the packages by path, as `Samples/HostSample/Package.swift` does:

   ```swift
   .package(path: "Vendor/pacenote/Packages/PacenoteCalls"),
   // target: .product(name: "PacenoteCallsCore", package: "PacenoteCalls")
   ```

   The host app gets a new version when the submodule moves to a newer `calls-v` tag.

2. **A mirror repository.** `git subtree split --prefix Packages/PacenoteCalls` gives a history with the package at
   its root; push it to a separate repository and tag it `MAJOR.MINOR.PATCH`. The host app then uses
   `.package(url: "<mirror URL>", from: "0.2.0")`.

Either way the host app never copies the package's files.
