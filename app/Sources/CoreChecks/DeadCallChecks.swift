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

    // PB-335: End call during the model load leaves no trace (not registered, not synced); audio or doubt keeps the call
    let live = dir.appendingPathComponent("live", isDirectory: true), video = dir.appendingPathComponent("video", isDirectory: true)
    try? fm.createDirectory(at: live, withIntermediateDirectories: true)
    try? fm.createDirectory(at: video, withIntermediateDirectories: true)
    func call(_ name: String, reason: String?) -> String {
        let t = live.appendingPathComponent(name + ".app.md").path
        fm.createFile(atPath: t, contents: Data("# Call\n".utf8))
        if let r = reason { fm.createFile(atPath: NothingRecorded.path(transcript: t), contents: try? JSONSerialization.data(withJSONObject: ["reason": r, "at": "2026-12-23T10:00:00Z"])) }
        return t
    }
    let loading = call("2026-12-23-1219-mike-sync", reason: "model_loading")
    let never = call("2026-12-23-1220-mike-sync", reason: "not_started")
    let silent = call("2026-12-23-1221-mike-sync", reason: "silence")
    let plain = call("2026-12-23-1222-mike-sync", reason: nil)
    let withAudio = call("2026-12-23-1223-mike-sync", reason: "model_loading")
    fm.createFile(atPath: video.appendingPathComponent("2026-12-23-1223-mike-sync.recording.m4a").path, contents: Data([0]))
    let later = call("2026-12-23-1224-mike-sync", reason: "model_loading")
    try? fm.setAttributes([.modificationDate: Date().addingTimeInterval(600)], ofItemAtPath: later)
    expect(DeadCall.leavesNoTrace(transcript: loading) && DeadCall.leavesNoTrace(transcript: never),
           "PB-335: a call ended in the model load (or never started) leaves no trace")
    expect(!DeadCall.leavesNoTrace(transcript: silent) && !DeadCall.leavesNoTrace(transcript: plain),
           "PB-335: audio with no speech, or no reason file, stays a call")
    expect(!DeadCall.leavesNoTrace(transcript: withAudio) && !DeadCall.leavesNoTrace(transcript: later),
           "PB-335: a recording file, or a transcript written after the reason, keeps the call")
    expect(fm.fileExists(atPath: loading) && fm.fileExists(atPath: NothingRecorded.path(transcript: loading)),
           "PB-335: the files of an empty call are never deleted")

    // round 1 review: End call during the model load registered the call at the start (pollStartSteps fired on
    // loading_model). The poll's state sequences: a start register only after `recording`, i.e. exactly when the
    // reason would be `silence` (audio exists); the model load, standby or never started register nothing.
    let sequences: [[String]] = [["loading_model", "stopped"], ["loading_model", "standby", "stopped"], ["stopped"],
                                 ["loading_model", "recording", "stopped"], ["standby", "recording", "recording", "stopped"]]
    for seq in sequences {
        var registers = 0, done = false
        for s in seq where !done && DeadCall.registersAtStart(state: s) { registers += 1; done = true }
        let why = NothingRecorded.reason(sawLoading: seq.contains("loading_model"), sawRecording: seq.contains("recording"))
        expect(registers == (why == "silence" ? 1 : 0),
               "PB-335: \(seq.joined(separator: " > ")) registers \(registers) time(s) at the start (reason \(why))")
    }
    expect(!DeadCall.registersAtStart(state: "loading_model") && !DeadCall.registersAtStart(state: "standby") && DeadCall.registersAtStart(state: "recording"),
           "PB-335: End call during the model load: nothing is registered at the start")

    // the doors are closed in the app: the start register, every register, the after-call register and the server sync
    let app0 = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    func src(_ rel: String) -> String { (try? String(contentsOf: app0.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let eng = src("LiveTips/CallEngine.swift"), svc = src("LiveTips/CallSyncService.swift")
    let start = eng.range(of: "func pollStartSteps(").map { String(eng[$0.lowerBound...].prefix(3200)) } ?? ""
    let firstBlock = start.range(of: "p.sidecarStarted = true").map { String(start[$0.lowerBound...].prefix(900)) } ?? "missing"
    expect(!firstBlock.contains("workspaceRegister(") && start.contains("DeadCall.registersAtStart(state: st.state)")
           && (start.range(of: "DeadCall.registersAtStart(state: st.state)")?.lowerBound ?? start.endIndex) < (start.range(of: "self.workspaceRegister(file: file)")?.lowerBound ?? start.startIndex),
           "PB-335: pollStartSteps registers the call behind registersAtStart, not on loading_model with the tips engine")
    let reg = eng.range(of: "func workspaceRegister(file: String)").map { String(eng[$0.lowerBound...].prefix(900)) } ?? ""
    expect((reg.range(of: "DeadCall.leavesNoTrace(transcript: file)")?.lowerBound ?? reg.endIndex) < (reg.range(of: "WorkspaceService.register(")?.lowerBound ?? reg.startIndex),
           "PB-335: workspaceRegister asks leavesNoTrace before it registers")
    let after = eng.range(of: "func workspaceAfterCall(file: String)").map { String(eng[$0.lowerBound...].prefix(1400)) } ?? ""
    expect((after.range(of: "DeadCall.leavesNoTrace(transcript: file)")?.lowerBound ?? after.endIndex) < (after.range(of: "WorkspaceService.afterCall(")?.lowerBound ?? after.startIndex),
           "PB-335: the after-call workspace register asks leavesNoTrace before it registers")
    let sync = svc.range(of: "    func sync(_ t: String) {").map { String(svc[$0.lowerBound...].prefix(2800)) } ?? ""
    expect((sync.range(of: "DeadCall.leavesNoTrace(transcript: t)")?.lowerBound ?? sync.endIndex) < (sync.range(of: "run(t, project: p)")?.lowerBound ?? sync.startIndex),
           "PB-335: CallSyncService.sync does not send a call that left no trace")
    let i18n = app0.deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let s = (try? String(contentsOf: i18n.appendingPathComponent(l + ".json"), encoding: .utf8)) ?? ""
        expect(s.contains("\"eng.nothingRecorded\""), "PB-335: i18n \(l) has eng.nothingRecorded")
    }
}
