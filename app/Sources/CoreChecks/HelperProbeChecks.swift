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
}
