// swift-tools-version:5.9
// PacenoteCalls: the parts of a Pacenote call that another Mac app uses with the same implementation. Version 0.2.0
// (PB-145 stage 2): the host protocol (what a host app provides), the meeting call lock (no call runs twice for one
// meeting when Pacenote and a host app are both open), the start plan (a start from a host app opens only the live
// tips window), the calendar of the day, the brief freshness rules, the call session with its call ended event and
// the sync through the host's server client, and the AI routes with a route report per job. The app depends on it
// by path; another Mac app depends on a released version (VERSION, CHANGELOG.md, tag scheme in README.md). The
// preparation views and the tips window come in the next versions.
import PackageDescription

let package = Package(
    name: "PacenoteCalls",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "PacenoteCallsCore", targets: ["PacenoteCallsCore"]),
    ],
    targets: [
        // Foundation only: no SwiftUI, no app state; the app and CoreChecks import it
        .target(name: "PacenoteCallsCore"),
    ]
)
