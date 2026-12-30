import Foundation
import LiveTipsCore

/// PB-164 fix round 11. Owner 03.12: a round 10 build logged "stall: main thread busy" of 3.3-3.8 s again and again on
/// upcoming_page, menu_bar_panel and home while the project memory index ran bge-m3 (load average 35). The guard looked
/// for file access only; a main thread that waits for other work (a semaphore, `queue.sync`, a process) stalls the same
/// way, and under load each such wait lasts seconds. Review finding 5: the poll's tick was let through as a whole.
func mainThreadRound11PB164() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    func read(_ rel: String) -> String { (try? String(contentsOf: src.appendingPathComponent(rel), encoding: .utf8)) ?? "" }

    // 1. The wait detector on made-up sources: a wait one helper away is caught, a wait inside a background closure is
    //    not, and `queue.sync` from the main thread counts (the main thread waits for that queue).
    func waits(_ code: String) -> Set<String> {
        let helper = """
        enum Ping {
            static func get() -> Bool {
                let sem = DispatchSemaphore(value: 0)
                _ = sem.wait(timeout: .now() + 1.0)
                return true
            }
            static func flush() { saveQueue.sync { } }
            static func run() { let p = Process(); try? p.run(); p.waitUntilExit() }
        }
        """
        let hits = MainThreadCallGraph.hits(sources: [("LiveTipsCore/Ping.swift", helper), ("LiveTips/HomeFixture.swift", code)],
                                            primitives: MainThreadCallGraph.blockingPrimitives)
        return Set(hits.map { String($0.root.split(separator: " ").first ?? "") })
    }
    expect(waits("@MainActor final class HomeW1 {\n    func tick() { _ = Ping.get() }\n}") == ["HomeW1.tick"],
           "PB-164 r11 guard: a semaphore wait one helper away on the main thread is caught")
    expect(waits("@MainActor final class HomeW2 {\n    func tick() { Ping.flush() }\n}") == ["HomeW2.tick"],
           "PB-164 r11 guard: queue.sync from the main thread is caught")
    expect(waits("@MainActor final class HomeW3 {\n    func tick() { Ping.run() }\n}") == ["HomeW3.tick"],
           "PB-164 r11 guard: a process waited for on the main thread is caught")
    expect(waits("@MainActor final class HomeW4 {\n    func tick() {\n        DispatchQueue.global().async { _ = Ping.get() }\n        startQueue.async { Ping.run() }\n    }\n}").isEmpty,
           "PB-164 r11 guard: waits inside background closures pass")

    // 2. The hold release (IndexService.holdReleased, a project memory pass may start) is cut from the start and the
    //    periodic roots. It is safe only if a call start never releases: `pause` adds the call reason, so from any hold
    //    state the change it makes has released == false. All 16 combinations of the other reasons.
    var startReleases = 0
    for mask in 0..<16 {
        let prep = mask & 1 != 0, sheet = mask & 2 != 0, power = mask & 4 != 0, allowBattery = mask & 8 != 0
        let before = IndexGentle.reasons(call: false, preparation: prep, meetingSheet: sheet, onPower: power, allowBattery: allowBattery)
        let after = IndexGentle.reasons(call: true, preparation: prep, meetingSheet: sheet, onPower: power, allowBattery: allowBattery)
        if IndexGentle.change(from: before, to: after).released { startReleases += 1 }
        // and a tick with nothing changed never releases either (the 15 s timer calls applyHold every time)
        if IndexGentle.change(from: after, to: after).released || IndexGentle.change(from: before, to: before).released { startReleases += 1 }
    }
    expect(startReleases == 0, "PB-164 r11: a call start or an unchanged tick never releases the index hold (\(startReleases) did)")
    let idx = read("LiveTips/IndexService.swift")
    expect(idx.contains("if c.released { holdReleased() }") && !idx.contains("if c.released { MainActor.assumeIsolated { EvidenceService"),
           "PB-164 r11: the hold release goes through the named step only")

    // 3. The index's tick: the lt check, the engine start (a ping that waits up to 1 s) and the log open run on the scan
    //    queue; the SIGCONT after a hold waits for the engine start off the main thread.
    expect(idx.contains("scanQueue.async { [weak self] in\n            guard FileManager.default.fileExists(atPath: lt)"),
           "PB-164 r11: IndexService.tick checks lt and starts the engine on its scan queue")
    expect(idx.contains("LocalAIService.startQueue.async {\n                    LocalAIService.shared.ensure()"),
           "PB-164 r11: the engine start before SIGCONT runs off the main thread")

    // 4. Review finding 5: the poll's tick is a clean root; only its two once-per-call steps are cut, each called behind
    //    its flags (first recording, consent, at most 5 restarts) or after the recorder ended.
    let ce = read("LiveTips/CallEngine.swift")
    expect(!MainThreadIOBaseline.startLater.contains("CallEngine.pollTick")
           && MainThreadIOBaseline.periodicRoots.contains("CallEngine.pollTick"), "PB-164 r11: pollTick is checked, not cut")
    expect(ce.contains("if firstReady || consentDue || restartDue || embedDue { pollStartSteps(st, p) }")   // PB-462: embedDue
           && ce.contains("if ended { pollEnded(t, st, p, saved: saved) }"),
           "PB-164 r11: pollTick calls its once-per-call steps only behind their flags")
    expect(ce.contains("&& self.sidecarRestarts < 5\n            if firstReady"), "PB-164 r11: tips engine restarts stay capped at 5")

    // 5. The stall logger stays (acceptance 5), and its heartbeat.
    let resp = read("LiveTips/Responsiveness.swift")
    // PB-264: the line now carries the last action before the stall too
    expect(resp.contains("enum MainThreadWatch") && resp.contains("StallMeter.line(ms: ms, screen: screen, action: action, cpuMs: cpu)"),
           "PB-164 r11: the stall logger is still there")
}
