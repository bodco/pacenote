import Foundation
import LiveTipsCore

/// PB-262: End call ends the call at once; the recorder finishes the transcript's tail in the background. The status
/// says stopped + finishing at the saved moment, the record in state/tails says how far the tail is, and a second End
/// call never writes a stop file (it would end the next call).
func callTailPB262() {
    let fm = FileManager.default
    let root = fm.temporaryDirectory.appendingPathComponent("pb262-" + UUID().uuidString, isDirectory: true).path
    let tails = CallTail.dir(appRoot: root)
    try? fm.createDirectory(atPath: tails, withIntermediateDirectories: true)
    defer { try? fm.removeItem(atPath: root) }
    let status = (root as NSString).appendingPathComponent("state/status.json")
    let md = "/w/northwind/live/2026-12-14-1000-weekly-sync/2026-12-14-1000-weekly-sync.app.md"

    try? JSONSerialization.data(withJSONObject: ["state": "stopped", "finishing": true, "file": md, "lines": 12])
        .write(to: URL(fileURLWithPath: status))
    let st = EngineStatus.load(path: status)
    expect(st.state == "stopped" && st.finishing, "PB-262: the saved status reads stopped + finishing")
    expect(!CallLiveState.isLive(engineRunning: false, statusState: st.state), "PB-262: a saved call is not live (the next call may start)")
    expect(CallTail.secondStopIgnored(state: st.state), "PB-262: End call again on a saved call writes no stop file")
    expect(!CallTail.secondStopIgnored(state: "recording"), "PB-262: End call on a live call still stops it")

    func record(_ o: [String: Any]) {
        try? JSONSerialization.data(withJSONObject: o).write(to: URL(fileURLWithPath: (tails as NSString).appendingPathComponent("abc.json")))
    }
    let me = Int(ProcessInfo.processInfo.processIdentifier)
    record(["file": md, "state": "finishing", "pending": 7, "lines": 12, "pid": me])
    expect(CallTail.finishing(appRoot: root, file: "/moved/2026-12-14-1000-weekly-sync.app.md"),
           "PB-262: a running tail is found by the transcript's name (the folder may have moved)")
    expect(!CallTail.leftAtLaunch(appRoot: root), "PB-262: a tail whose recorder runs is not a leftover")

    let gone = Process()
    gone.executableURL = URL(fileURLWithPath: "/usr/bin/true")
    try? gone.run(); gone.waitUntilExit()
    record(["file": md, "state": "finishing", "pending": 3, "lines": 12, "pid": Int(gone.processIdentifier)])
    expect(CallTail.leftAtLaunch(appRoot: root), "PB-262: a quit left 3 segments: the launch finishes them")
    expect(CallTail.finishing(appRoot: root, file: md), "PB-262: the call page says Finishing transcript for a leftover too")

    // review r1: a crash with 0 segments left still needs its footer and the done record
    record(["file": md, "state": "finishing", "pending": 0, "lines": 12, "pid": Int(gone.processIdentifier)])
    expect(CallTail.leftAtLaunch(appRoot: root), "PB-262 r1: a tail stuck with 0 segments is finished at launch")

    // review r1: End call on an orphan call (app restarted during it) ends it at the saved moment; its notes follow its
    // own tail record, even when status.json belongs to a next call by then
    expect(CallTail.savedWithTail(state: "stopped", finishing: true), "PB-262 r1: orphan End call ends at the saved moment")
    expect(!CallTail.savedWithTail(state: "stopped", finishing: false) && !CallTail.savedWithTail(state: "stopping", finishing: true),
           "PB-262 r1: no tail or not saved yet is the old path")
    try? JSONSerialization.data(withJSONObject: ["state": "recording", "file": "/w/next.app.md", "pid": me])
        .write(to: URL(fileURLWithPath: status))
    record(["file": md, "state": "finishing", "pending": 2, "lines": 12, "pid": me])
    expect(CallTail.orphanNotes(CallTail.record(appRoot: root, file: md)) == .wait,
           "PB-262 r1: the orphan's notes wait for its own running tail while a next call records")
    record(["file": md, "state": "finishing", "pending": 2, "lines": 12, "pid": 0])
    expect(CallTail.orphanNotes(CallTail.record(appRoot: root, file: md)) == .skip, "PB-262 r1: a tail stopped early writes no notes now")
    expect(CallTail.orphanNotes(nil) == .publish, "PB-262 r1: no record, the notes run")

    record(["file": md, "state": "done", "pending": 0, "lines": 19, "pid": 0])
    expect(CallTail.orphanNotes(CallTail.record(appRoot: root, file: md)) == .publish, "PB-262 r1: a done tail publishes the notes")
    expect(!CallTail.finishing(appRoot: root, file: md) && !CallTail.leftAtLaunch(appRoot: root), "PB-262: a done tail is over")
    expect(CallTail.record(appRoot: root, file: md)?.lines == 19, "PB-262: the final line count comes from the record")
    expect(CallTail.records(appRoot: "/nonexistent-pb262").isEmpty, "PB-262: no tails folder, no records")
}
