import Foundation
import LiveTipsCore

/// PB-216: a helper that is still running when the probe ends is a failure, never healthy.
func helperProbePB216() {
    typealias P = HelperProbe
    let hung = P.outcome(started: true, running: true, signaled: false, status: 0)
    expect(hung == .stillRunning && !P.isHealthy(hung), "PB-216: a helper still running at the deadline is not healthy")
    expect(P.failure(of: hung) == .blockedBySecurity, "PB-216: still running maps to blockedBySecurity")
    let ok = P.outcome(started: true, running: false, signaled: false, status: 0)
    expect(ok == .answered && P.isHealthy(ok) && P.failure(of: ok) == nil, "PB-216: exit 0 is the only healthy outcome")
    let bad = P.outcome(started: true, running: false, signaled: false, status: 64)
    expect(bad == .exitedWithError(code: 64) && !P.isHealthy(bad) && P.failure(of: bad) == .exited, "PB-216: a non-zero exit is a failure")
    let kill = P.outcome(started: true, running: false, signaled: true, status: 9)
    expect(kill == .killed(signal: 9) && !P.isHealthy(kill) && P.failure(of: kill) == .killed, "PB-216: a kill is a failure")
    let none = P.outcome(started: false, running: false, signaled: false, status: 0)
    expect(none == .couldNotStart && !P.isHealthy(none) && P.failure(of: none) == .notStarted, "PB-216: no start is a failure")
    let note = P.logNote(hung, stderrTail: " dyld ")
    expect(note.contains("blocked by macOS security") && note.hasSuffix("stderr: dyld"), "PB-216: the log note names the cause and keeps stderr")
    helperProbeSourcePB216()
}

/// PB-216 (review round 1): the call start itself must decide helper health through HelperProbe. Reads CallEngine.swift,
/// so putting back a branch where a helper still running at the deadline counts as success fails here.
func helperProbeSourcePB216() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let call = (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    var body = ""
    if let start = call.range(of: "func ensureAudioHelper() -> String?") {
        let rest = call[start.upperBound...]
        body = String(rest[..<(rest.range(of: "\n    func ")?.lowerBound ?? rest.endIndex)])
    }
    let hint = "ensureAudioHelper must decide health through HelperProbe; if the probe moved (PB-205 SystemProbe.probeHelper), port the rule there"
    expect(!body.isEmpty && body.contains("func probe()"), "PB-216: CallEngine.ensureAudioHelper and its probe are found (\(hint))")
    expect(body.contains("HelperProbe.outcome(") && body.contains("HelperProbe.isHealthy("),
           "PB-216: the probe uses HelperProbe.outcome and isHealthy (\(hint))")
    expect(body.components(separatedBy: "return true").count == 2 && body.contains("if HelperProbe.isHealthy(o) { return true }"),
           "PB-216: the only success of the probe is a healthy HelperProbe outcome, a running helper never returns true (\(hint))")
    expect(body.contains("L(\"eng.helperWaitingApproval\")") && (body.contains("L(\"eng.helperBlocked\")") || body.contains("SystemProbe.helperMessage(")),
           "PB-216: a failed probe returns a message (waiting for approval or blocked)")
    expect(call.contains("if let err = ensureAudioHelper() { return err }")
           && call.contains("if let err = ensureAudioHelper() { return .refused(err) }"),
           "PB-216: both preflight and prepareStart refuse the start when the helper probe fails")
}
