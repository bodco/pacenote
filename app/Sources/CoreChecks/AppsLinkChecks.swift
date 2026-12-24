import Foundation
import LiveTipsCore

/// PB-162 T15: when the Mac keeps its link to the server (signed in, switch on, awake, executor ready; off by
/// default), the stop deadline of 8.2, and the pipe lines of the core's link process.
func appsLinkPB162() {
    typealias AL = AppsLink
    let all = AL.Conditions(signedIn: true, switchOn: true, awake: true, executorReady: true)
    expect(AL.shouldRun(all), "PB-162 T15: the link runs when signed in, switched on, awake and ready")
    expect(!AL.shouldRun(AL.Conditions(signedIn: true, awake: true, executorReady: true)),
           "PB-162 T15: the switch is off by default, so no link")
    for (name, c) in [("signed out", AL.Conditions(signedIn: false, switchOn: true, awake: true, executorReady: true)),
                      ("switch off", AL.Conditions(signedIn: true, switchOn: false, awake: true, executorReady: true)),
                      ("asleep", AL.Conditions(signedIn: true, switchOn: true, awake: false, executorReady: true)),
                      ("no executor keys", AL.Conditions(signedIn: true, switchOn: true, awake: true, executorReady: false))] {
        expect(!AL.shouldRun(c), "PB-162 T15: no link when \(name)")
        expect(AL.action(running: true, c) == .stop, "PB-162 T15: a running link stops when \(name)")
        expect(AL.action(running: false, c) == .stay, "PB-162 T15: nothing starts when \(name)")
    }
    expect(AL.action(running: false, all) == .start && AL.action(running: true, all) == .stay,
           "PB-162 T15: one link, started once")
    expect(AL.stopWithinSeconds == 5, "PB-162 T15: switching off closes the link within 5 s (8.2)")

    let start = AL.startLine(serverURL: "https://api.pacenote.example", executorID: "ex_01", stateDir: "/tmp/state",
                             appVersion: "0.36.1", timeZone: "America/New_York")
    expect(Set(start.keys) == ["server_url", "executor_id", "state_dir", "platform", "app_version", "tz"]
           && start["platform"] as? String == "macos", "PB-162 T15: the start line holds ids, paths and the version only")
    expect(AL.stopLine["stop"] as? Bool == true, "PB-162 T15: the stop line")

    let lines: [(String, AL.Line?)] = [
        (#"{"need": "access", "stale": false}"#, .needAccess(stale: false)),
        (#"{"need": "access", "stale": true}"#, .needAccess(stale: true)),
        (#"{"need": "keys"}"#, .needKeys),
        (#"{"need": "request_key", "token_id": "tok_01"}"#, .needRequestKey(tokenID: "tok_01")),
        (#"{"need": "request_key", "token_id": ""}"#, nil),
        (#"{"need": "token", "token_id": "tok_01"}"#, .needToken(tokenID: "tok_01")),
        (#"{"need": "plan_switches"}"#, .needPlanSwitches),
        (#"{"need": "ai"}"#, .needAI),
        (#"{"need": "secret", "name": "CLAUDE_API"}"#, .needSecret(name: "CLAUDE_API")),
        (#"{"need": "something else"}"#, nil),
        (#"{"event": "up"}"#, .up),
        (#"{"event": "down", "why": "offline", "retry_in": 4}"#, .down(retryIn: 4)),
        (#"{"event": "stopped"}"#, .stopped(why: nil)),
        (#"{"event": "stopped", "why": "consent_revoked"}"#, .stopped(why: "consent_revoked")),
        (#"{"event": "stopped", "why": "replaced"}"#, .stopped(why: "replaced")),
        (#"{"event": "revoked", "token_id": "tok_01"}"#, .revoked(tokenID: "tok_01")),
        (#"{"event": "revoked", "token_id": ""}"#, nil),
        (#"{"event": "revoked"}"#, nil),
        ("not json", nil),
    ]
    for (text, want) in lines {
        expect(AL.parse(text) == want, "PB-162 T15: the link line \(text)")
    }
}
