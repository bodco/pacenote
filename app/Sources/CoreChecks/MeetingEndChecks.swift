import Foundation
import LiveTipsCore

/// PB-269 (13.12: a webinar stopped by itself while it still played): the meeting-end decision against a fake holders
/// list and a fake system level. Pure rules in MeetingEndPolicy; no CoreAudio, no clock.
func meetingEndPB269() {
    typealias P = MeetingEndPolicy
    let t0 = Date(timeIntervalSince1970: 1_795_000_000)
    let meeting = ["zoom.us"]

    /// Runs `n` ticks of 2 s from `start`. `holders` and `silent` are asked per tick (seconds since start).
    func run(_ p: inout P, from start: TimeInterval, ticks n: Int, holders: (TimeInterval) -> [String]?, silent: (TimeInterval) -> Int?)
        -> (stopped: Bool, asked: Bool, notes: [P.Note], hid: Bool) {
        var stopped = false, asked = false, hid = false
        var notes: [P.Note] = []
        for i in 0..<n {
            let t = start + Double(i) * P.step
            let o = p.tick(holders: holders(t), callSilentS: silent(t), now: t0.addingTimeInterval(t))
            notes += o.notes
            hid = hid || o.hideAsk
            switch o.action {
            case .stop: stopped = true
            case .ask: asked = true
            case .none: break
            }
            if stopped { break }
        }
        return (stopped, asked, notes, hid)
    }

    // AC4 a: the meeting app held the microphone, then let go; the system level stays high: never stops, never asks
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let r = run(&p, from: 12, ticks: 400, holders: { _ in [] }, silent: { _ in 0 })      // 13 minutes of loud webinar
        expect(!r.stopped && !r.asked, "PB-269 a: holders empty, system sound high: never asks, never stops")
        expect(r.notes.filter { $0 == .systemPlaying }.count == 1, "PB-269 a: app.log names the reason once per episode")
        expect(!r.notes.contains(.released), "PB-269 a: it is not logged as a release while sound plays")
        expect(p.waitingOnSystem, "PB-269 a: End call by hand can say it was waiting on the system sound")
    }

    // AC4 b: both quiet: stops after the grace (20 s of quiet system sound, then 4 s ask delay + 5 s grace)
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let r = run(&p, from: 12, ticks: 100, holders: { _ in [] }, silent: { t in Int(t - 12) })   // silent_s counts up
        expect(r.stopped && r.asked, "PB-269 b: holders empty and system quiet 20 s: asks, then stops")
        var q = P()
        _ = run(&q, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 100 })
        let early = run(&q, from: 12, ticks: 3, holders: { _ in [] }, silent: { _ in 100 })       // quiet already: 2 s in
        expect(!early.stopped, "PB-269 b: not stopped before the ask delay and the grace")
        let late = run(&q, from: 18, ticks: 10, holders: { _ in [] }, silent: { _ in 100 })
        expect(late.stopped, "PB-269 b: stops once the ask delay and the grace passed")
    }

    // 19 s of quiet is not enough, 20 s is (18.12: was 60 s)
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let r = run(&p, from: 12, ticks: 100, holders: { _ in [] }, silent: { _ in 19 })
        expect(!r.stopped && !r.asked, "PB-269 c: 19 s of quiet system sound is not enough")
        expect(P.systemIsQuiet(callSilentS: 20) && !P.systemIsQuiet(callSilentS: 19), "PB-269 c: the threshold is 20 s")
        // the owner's call of 18.12: End call came 58 s after the release with 45 s of quiet; now it stops by itself
        var q = P()
        _ = run(&q, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let h = run(&q, from: 12, ticks: 30, holders: { _ in [] }, silent: { t in Int(t - 12) })
        expect(h.stopped, "PB-269 c: a hang-up with the system quiet stops within a minute")
    }

    // unknown never stops (missing field, stale status): like CoreAudio unknown
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let r = run(&p, from: 12, ticks: 100, holders: { _ in [] }, silent: { _ in nil })
        expect(!r.stopped && !r.asked, "PB-269 d: an unknown system level never stops the call")
        var q = P()
        _ = run(&q, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        let r2 = run(&q, from: 12, ticks: 100, holders: { _ in nil }, silent: { _ in 500 })
        expect(!r2.stopped, "PB-269 d: CoreAudio unknown never stops the call")
    }

    // sound comes back during the ask: the ask is hidden and the clock starts over
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        var quiet = run(&p, from: 12, ticks: 1, holders: { _ in [] }, silent: { _ in 100 })
        expect(!quiet.asked, "PB-269 e: first quiet tick only starts the clock")
        quiet = run(&p, from: 14, ticks: 2, holders: { _ in [] }, silent: { _ in 100 })     // 4 s: the ask
        expect(quiet.asked, "PB-269 e: the ask appears after 4 s")
        let back = run(&p, from: 18, ticks: 1, holders: { _ in [] }, silent: { _ in 0 })
        expect(back.hid && !back.stopped, "PB-269 e: sound returning hides the ask")
        let after = run(&p, from: 20, ticks: 3, holders: { _ in [] }, silent: { _ in 100 })
        expect(!after.stopped, "PB-269 e: the grace starts over after the sound")
    }

    // in-person call (no meeting app ever held the microphone): never stops
    do {
        var p = P()
        let r = run(&p, from: 0, ticks: 200, holders: { _ in [] }, silent: { _ in 500 })
        expect(!r.stopped && !r.asked, "PB-269 f: no meeting app: never stopped")
    }

    // Keep recording: no more questions
    do {
        var p = P()
        _ = run(&p, from: 0, ticks: 6, holders: { _ in meeting }, silent: { _ in 0 })
        _ = run(&p, from: 12, ticks: 4, holders: { _ in [] }, silent: { _ in 100 })
        p.done = true
        let r = run(&p, from: 20, ticks: 50, holders: { _ in [] }, silent: { _ in 100 })
        expect(!r.stopped && !r.asked, "PB-269 g: after Keep recording nothing more happens")
    }

    // status.json: call_silent_s is read; missing is nil
    do {
        let dir = NSTemporaryDirectory() + "pb269-" + UUID().uuidString
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let f = dir + "/status.json"
        try? Data(#"{"state":"recording","call_silent_s":75}"#.utf8).write(to: URL(fileURLWithPath: f))
        expect(EngineStatus.load(path: f).callSilentS == 75, "PB-269 h: status call_silent_s is read")
        try? Data(#"{"state":"recording"}"#.utf8).write(to: URL(fileURLWithPath: f))
        expect(EngineStatus.load(path: f).callSilentS == nil, "PB-269 h: a status without it is unknown")
        try? FileManager.default.removeItem(atPath: dir)
    }

    // system daemons are not meeting apps; real apps still are
    expect(P.isSystemDaemon(path: "/System/Library/PrivateFrameworks/CoreSpeech.framework/corespeechd"), "PB-269 i: corespeechd is no meeting app")
    expect(P.isSystemDaemon(path: "/usr/libexec/replayd"), "PB-269 i: replayd is no meeting app")
    expect(!P.isSystemDaemon(path: "/Applications/zoom.us.app/Contents/MacOS/zoom.us"), "PB-269 i: Zoom still counts")
    expect(!P.isSystemDaemon(path: "/System/Applications/FaceTime.app/Contents/MacOS/FaceTime"), "PB-269 i: FaceTime still counts")
}
