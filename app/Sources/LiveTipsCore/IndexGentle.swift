import Foundation

/// PB-166 (owner, 02.12): project memory builds in the background without slowing the Mac. During indexing the bge-m3
/// server ran at 184% CPU for 2.5 h, load average reached 35 on 10 cores and the app froze. The pure rules of the app
/// side; the numbers are a copy of rules/index.yaml > gentle (CoreChecks `gentleIndexPB166` pins them).
/// - Hold: a call, a preparation and a Meeting Sheet build hold indexing. `lt index` is stopped (SIGSTOP), no
///   evidence pass starts, and a running one stops embedding and waits before its next AI request (the hold file next
///   to call-active.json). Battery stops `lt index` (SIGTERM, as since 0.9.6); a running evidence pass stops
///   embedding on battery itself (livetips_m0.gentle.Pacer, pmset; `indexOnBattery` reaches it as LT_INDEX_ON_BATTERY)
///   and the missing vectors are filled on power.
/// - Band: the embedding server works in the macOS background band, lifted while a call, a preparation or a Meeting
///   Sheet build needs it (the index is held then, so only their own short queries reach it).
/// - Load and pacing (batch, pause, load per core) live on the Python side, before every batch.
/// - Budget: while a pass runs the app logs its own CPU once a minute (logs/index.log, "gentle:"); a main thread stall
///   over 250 ms is logged by MainThreadWatch (logs/app.log, "stall:").
public enum IndexGentle {
    public enum Reason: String, CaseIterable, Sendable {
        case call, preparation, meetingSheet = "meeting_sheet", battery
    }

    /// rules/index.yaml > gentle > hold_when, in this order.
    public static let holdWhen: [Reason] = [.call, .preparation, .meetingSheet, .battery]
    /// rules/index.yaml > gentle > embed_server > interactive_when.
    public static let interactiveWhen: [Reason] = [.call, .preparation, .meetingSheet]
    /// rules/index.yaml > gentle > hold_file.
    public static let holdFile = "index-hold.json"
    /// rules/index.yaml > gentle > budget.
    public static let appCPUBudgetPct = 15.0
    public static let stallBudgetMs = 250
    public static let logEvery: TimeInterval = 60

    /// The reasons that hold project memory now, in `holdWhen` order. `allowBattery` is the defaults key
    /// `indexOnBattery` (0.9.6).
    public static func reasons(call: Bool, preparation: Bool, meetingSheet: Bool, onPower: Bool,
                               allowBattery: Bool = false) -> [Reason] {
        var on = Set<Reason>()
        if call { on.insert(.call) }
        if preparation { on.insert(.preparation) }
        if meetingSheet { on.insert(.meetingSheet) }
        if !onPower && !allowBattery { on.insert(.battery) }
        return holdWhen.filter(on.contains)
    }

    /// The running `lt index` is stopped (SIGSTOP) for these; battery has its own way out (SIGTERM, runs again on power).
    public static func stopsIndexer(_ r: [Reason]) -> Bool { r.contains { $0 != .battery } }

    /// The embedding server leaves the background band while one of these needs it.
    public static func interactive(_ r: [Reason]) -> Bool { r.contains { interactiveWhen.contains($0) } }

    /// What to do when the reasons change; nil = no change. Signals go only on a change, so a call ending in the middle
    /// of a preparation does not continue the indexer, and the reverse.
    public struct Change: Equatable, Sendable {
        public var stop: Bool?             // true: SIGSTOP, false: SIGCONT
        public var interactive: Bool?      // the server's band
        public var holdFile: Bool?         // write (true) or remove (false) the hold file
        public var released: Bool          // every reason is gone: queued passes may start
        public init(stop: Bool?, interactive: Bool?, holdFile: Bool?, released: Bool) {
            self.stop = stop; self.interactive = interactive; self.holdFile = holdFile; self.released = released
        }
    }

    /// Project memory (the hold file, a queued evidence pass) is held by a call, a preparation or a Meeting Sheet
    /// build. Battery is not written here: the hourly idle pass needs power (EvidenceSchedule), and "Index now" or the
    /// pass after a call's notes still start on battery but skip embedding (the Python Pacer checks the power source).
    public static func holdsMemory(_ r: [Reason]) -> Bool { stopsIndexer(r) }

    public static func change(from old: [Reason], to new: [Reason]) -> Change {
        func diff(_ a: Bool, _ b: Bool) -> Bool? { a == b ? nil : b }
        return Change(stop: diff(stopsIndexer(old), stopsIndexer(new)),
                      interactive: diff(interactive(old), interactive(new)),
                      holdFile: diff(holdsMemory(old), holdsMemory(new)),
                      released: holdsMemory(old) && !holdsMemory(new))
    }

    /// The hold file: the writer's pid (a dead writer makes it stale, like call-active.json) and the reasons that hold
    /// project memory (battery is not one of them).
    public static func holdPayload(_ r: [Reason], pid: Int32, at: Date) -> Data {
        let o: [String: Any] = ["pid": Int(pid), "reasons": r.filter { $0 != .battery }.map(\.rawValue),
                                "since": ISO8601DateFormatter().string(from: at)]
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
    }

    public static func holdPath(statePath: String) -> String {
        ((statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent(holdFile)
    }

    /// The app's CPU in percent of one core over a stretch (getrusage user + system seconds over wall seconds).
    public static func cpuPercent(cpuSeconds: Double, wallSeconds: Double) -> Double {
        guard wallSeconds > 0 else { return 0 }
        return max(0, cpuSeconds) / wallSeconds * 100
    }

    /// One logs/index.log line while a pass runs, the numbers for the budget.
    public static func logLine(appCPU: Double, load1: Double, cores: Int, reasons: [Reason], interactive: Bool) -> String {
        let over = appCPU > appCPUBudgetPct ? " OVER" : ""
        let held = reasons.isEmpty ? "none" : reasons.map(\.rawValue).joined(separator: ",")
        return String(format: "gentle: app cpu %.1f%% (budget %.0f%%%@), load %.2f on %d cores, hold %@, server %@",
                      appCPU, appCPUBudgetPct, over, load1, cores, held, interactive ? "interactive" : "background")
    }

    /// "[120/800] notes/x.md (4 chunks, 31 s)" from `lt index`: (done, total).
    public static func progress(line: String) -> (done: Int, total: Int)? {
        guard let open = line.firstIndex(of: "["), let close = line[open...].firstIndex(of: "]") else { return nil }
        let parts = line[line.index(after: open)..<close].split(separator: "/")
        guard parts.count == 2, let d = Int(parts[0]), let t = Int(parts[1]), t > 0, d >= 0, d <= t else { return nil }
        return (d, t)
    }
}
