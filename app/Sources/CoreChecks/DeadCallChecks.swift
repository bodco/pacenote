import Foundation
import LiveTipsCore

/// PB-172: a recorder that dies while the speech model loads must not leave a running call behind (tester telemetry
/// 04.12: End call pressed three times, a force quit, then End call from Home after the relaunch).
func deadCallPB172() {
    let fm = FileManager.default
    let dir = fm.temporaryDirectory.appendingPathComponent("pb172-" + UUID().uuidString, isDirectory: true)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let status = dir.appendingPathComponent("status.json").path
    let pidFile = dir.appendingPathComponent("pid").path

    // a real process that has already exited: its pid is dead
    let gone = Process()
    gone.executableURL = URL(fileURLWithPath: "/usr/bin/true")
    try? gone.run(); gone.waitUntilExit()
    let deadPid = gone.processIdentifier

    func write(_ state: String) {
        let o: [String: Any] = ["state": state, "file": "/w/northwind/live/2026-12-04-1658-weekly-sync.app.md", "lines": 0,
                                "slug": "northwind", "title": "Weekly sync with Northwind"]
        try? JSONSerialization.data(withJSONObject: o).write(to: URL(fileURLWithPath: status))
    }
    func state() -> String { EngineStatus.load(path: status).state }

    // pure rule
    let alive: (Int32) -> Bool = { _ in true }, dead: (Int32) -> Bool = { _ in false }
    expect(DeadCall.isDead(statusState: "loading_model", engineRunning: false, recorderPid: 4242, pidAlive: dead),
           "PB-172: loading_model, no engine, dead pid: the call is dead")
    expect(DeadCall.isDead(statusState: "loading_model", engineRunning: false, recorderPid: nil, pidAlive: alive),
           "PB-172: a live status with no pid file is dead")
    expect(!DeadCall.isDead(statusState: "loading_model", engineRunning: false, recorderPid: 4242, pidAlive: alive),
           "PB-172: an orphan recorder with a live pid keeps its call (End call finishes it)")
    expect(!DeadCall.isDead(statusState: "loading_model", engineRunning: true, recorderPid: nil, pidAlive: dead),
           "PB-172: this app's own recorder is running: never dead")
    expect(!DeadCall.isDead(statusState: "stopped", engineRunning: false, recorderPid: nil, pidAlive: dead)
           && !DeadCall.isDead(statusState: "idle", engineRunning: false, recorderPid: nil, pidAlive: dead),
           "PB-172: a status that is not live is left alone")
    expect(DeadCall.isDead(statusState: "recording", engineRunning: false, recorderPid: 4242, pidAlive: alive, pidStartedAfterStatus: { _ in true }),
           "PB-172: a pid reused after a reboot (started after the status) is dead")

    // the recorder killed while loading: the status stays loading_model, so the call looks live until it is closed
    write("loading_model")
    try? "\(deadPid)".write(toFile: pidFile, atomically: true, encoding: .utf8)
    expect(CallLiveState.isLive(engineRunning: false, statusState: state()), "PB-172: before the fix the dead call looked live")
    expect(DeadCall.closeIfDead(statusPath: status, engineRunning: false), "PB-172: the dead call is closed")
    let st = EngineStatus.load(path: status)
    expect(st.state == "stopped" && !CallLiveState.isLive(engineRunning: false, statusState: st.state),
           "PB-172: Home and the menu see no running call (\(st.state))")
    expect(st.file == "/w/northwind/live/2026-12-04-1658-weekly-sync.app.md" && st.slug == "northwind",
           "PB-172: the call's file stays, so the page can show the NothingRecorded reason")
    expect(!DeadCall.closeIfDead(statusPath: status, engineRunning: false), "PB-172: a second End call changes nothing (closed once)")

    // orphan call state at launch: the app was force quit during the load, nothing runs after the relaunch
    write("loading_model")
    try? fm.removeItem(atPath: pidFile)
    expect(DeadCall.closeIfDead(statusPath: status, engineRunning: false) && state() == "stopped",
           "PB-172: after a relaunch a status with no recorder behind it is closed")

    // a recorder that is really alive (another process) keeps its call
    let sleeper = Process()
    sleeper.executableURL = URL(fileURLWithPath: "/bin/sleep"); sleeper.arguments = ["30"]
    try? sleeper.run()
    defer { sleeper.terminate() }
    write("loading_model")
    try? "\(sleeper.processIdentifier)".write(toFile: pidFile, atomically: true, encoding: .utf8)
    expect(!DeadCall.closeIfDead(statusPath: status, engineRunning: false) && state() == "loading_model",
           "PB-172: a live orphan recorder is not closed behind its back")
    expect(DeadCall.recorderPid(statusPath: status) == sleeper.processIdentifier && DeadCall.pidAlive(sleeper.processIdentifier),
           "PB-172: the recorder's pid is read from state/pid")

    // End call on an orphan recorder that is still loading the model (round 1 review, blocker 1): SIGTERM kills it
    // without a "stopped" status and no poll watches an orphan, so End call itself must close the status at once
    func setPid(_ pid: Int32?) {
        if let pid { try? "\(pid)".write(toFile: pidFile, atomically: true, encoding: .utf8) } else { try? fm.removeItem(atPath: pidFile) }
    }
    var signals: [Int32] = [], probes = 0, aliveFor = 3
    write("loading_model"); setPid(4242)
    let closed = DeadCall.stopOrphan(statusPath: status, signal: { signals.append($0) },
                                     pidAlive: { _ in probes += 1; return probes <= aliveFor }, sleep: { _ in })
    expect(closed && state() == "stopped" && signals == [4242],
           "PB-172: End call on a loading orphan sends one SIGTERM and closes the call on the first press (\(state()), \(signals))")
    signals = []; probes = 0; aliveFor = 1000
    var slept = 0.0
    write("loading_model"); setPid(4242)
    expect(!DeadCall.stopOrphan(statusPath: status, signal: { signals.append($0) },
                                pidAlive: { _ in probes += 1; return probes <= aliveFor }, sleep: { slept += $0 })
           && state() == "loading_model" && signals == [4242] && slept <= 1.6,
           "PB-172: a recorder still alive after the bounded wait (1.5 s) writes its own stop; its status is not touched")
    signals = []
    write("loading_model"); setPid(nil)
    expect(DeadCall.stopOrphan(statusPath: status, signal: { signals.append($0) }, sleep: { _ in }) && state() == "stopped" && signals.isEmpty,
           "PB-172: End call with no recorder pid closes the call without a signal")

    // no notes after the call on a call with no lines; a call with lines keeps them
    expect(DeadCall.skipsNotes(lines: 0) && !DeadCall.skipsNotes(lines: 1), "PB-172: no notes-after run on a call with 0 lines")
    expect(NothingRecorded.reason(sawLoading: true, sawRecording: false) == "model_loading",
           "PB-172: the reason shown for a recorder that ended in the model load")
}
