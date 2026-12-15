import Foundation
import LiveTipsCore

/// PB-216 QA: edge cases of the probe outcome, written from the task text (not from the developer's checks).
func helperProbeQAPB216() {
    typealias P = HelperProbe
    // a running helper wins over any status the caller may pass along (status of a live process is meaningless)
    let r1 = P.outcome(started: true, running: true, signaled: true, status: 9)
    expect(r1 == .stillRunning && !P.isHealthy(r1), "PB-216 QA: running beats a stale signal flag")
    let r2 = P.outcome(started: true, running: true, signaled: false, status: 64)
    expect(r2 == .stillRunning, "PB-216 QA: running beats a stale exit code")
    // not started wins over everything
    let r3 = P.outcome(started: false, running: true, signaled: true, status: 1)
    expect(r3 == .couldNotStart, "PB-216 QA: not started wins")
    // every non-zero exit code is a failure, including the helper's own codes
    for code: Int32 in [1, 2, 3, 5, 64, 127] {
        let o = P.outcome(started: true, running: false, signaled: false, status: code)
        expect(o == .exitedWithError(code: code) && !P.isHealthy(o) && P.failure(of: o) == .exited, "PB-216 QA: exit \(code) is a failure")
    }
    // only .answered is healthy
    let all: [P.Outcome] = [.answered, .exitedWithError(code: 1), .killed(signal: 9), .stillRunning, .couldNotStart]
    expect(all.filter { P.isHealthy($0) } == [.answered], "PB-216 QA: exactly one healthy outcome")
    // only the hang maps to the approval message
    expect(all.filter { P.failure(of: $0) == .blockedBySecurity } == [.stillRunning], "PB-216 QA: only a hang maps to blockedBySecurity")
    // the probe time is the 4 s the docs promise
    expect(P.probeSeconds == 4, "PB-216 QA: probe time is 4 s")
    // log notes: empty stderr adds no suffix; stderr is trimmed
    expect(!P.logNote(.stillRunning).contains("stderr"), "PB-216 QA: no stderr suffix when empty")
    expect(P.logNote(.killed(signal: 9), stderrTail: "\n dyld: x \n").hasSuffix("stderr: dyld: x"), "PB-216 QA: stderr tail trimmed")
    // no em dash (U+2014) in log notes
    let dash = String(UnicodeScalar(0x2014)!)
    expect(all.allSatisfy { !P.logNote($0).contains(dash) }, "PB-216 QA: no em dash in log notes")
}
