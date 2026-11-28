# PacenoteCalls

The parts of a Pacenote call that another Mac app uses with the same implementation, so call preparation and live
tips exist once and improve everywhere at the same time. [Українською](README.uk.md).

Version 0.1.0 is the first slice of the package (PB-145 stage 1):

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

Not in this version yet (next versions): the call preparation views (Quick and Expert Meeting Sheet), the tips window
itself, the calendar of the day, the after-call flow and the AI routes. Until they move here a host app cannot run a
call on its own: the recorder and the tips engine are still in the Pacenote app.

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

The sample host app `Samples/HostSample` in this repository does exactly this and builds against the package by path:
`swift build --package-path Samples/HostSample`. It is a command line program, so building it opens no window.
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
   `.package(url: "<mirror URL>", from: "0.1.0")`.

Either way the host app never copies the package's files.
