import Foundation

/// PB-165: how project memory starts its engine. The paths saved in config.json are not trusted as they are: a folder
/// moved while the app runs (30.11: the app folder moved from the old work folder to ~/code/Tools) left the saved Python
/// pointing at a folder that is gone, and every pass started `/usr/bin/nice` on it again. Before each run the saved
/// engine is resolved against the configured app folder (`<appRoot>/.venv/bin/python`) and the running app's own engine,
/// the same rule as the launch repair (`AppConfig.Engine.resolved`).
public enum EvidenceEngine {
    /// What one run starts, or the program that is missing.
    public enum Plan: Equatable {
        /// `engine` is what runs; `repaired` when it differs from the saved one (the app then saves it).
        case ready(engine: AppConfig.Engine, repaired: Bool)
        case missing(path: String)
    }

    /// The Python setup installs in the app folder.
    public static func defaultPython(appRoot: String) -> String {
        (appRoot as NSString).appendingPathComponent(".venv/bin/python")
    }

    /// The engine one run uses: the saved one when its Python and folder are there, otherwise the configured app
    /// folder's Python and the running app's engine. `.missing` names the first program or folder still not there.
    public static func plan(saved: AppConfig.Engine, appRoot: String, bundleEngine: String,
                            exists: (String) -> Bool, isExecutable: (String) -> Bool) -> Plan {
        let e = saved.resolved(defaultPython: defaultPython(appRoot: appRoot), bundleEngine: bundleEngine, exists: exists) ?? saved
        if e.sidecarPython.isEmpty || !isExecutable(e.sidecarPython) { return .missing(path: e.sidecarPython) }
        if e.sidecarDir.isEmpty || !exists(e.sidecarDir) { return .missing(path: e.sidecarDir) }
        return .ready(engine: e, repaired: e != saved)
    }

    /// The program and its arguments; a pass runs under `nice -n 10`.
    public static func command(python: String, args: [String], nice: Bool) -> (executable: String, arguments: [String]) {
        nice ? ("/usr/bin/nice", ["-n", "10", python] + args) : (python, args)
    }

    /// `nice` exits 127 when it cannot start the program (the 02.12 log line "nice: ...: No such file or directory").
    public static func niceMissedProgram(status: Int32, nice: Bool) -> Bool { nice && status == 127 }

    /// The answer a run gives when the engine is missing or waiting out its backoff. Not a pass (see
    /// `EvidenceSchedule.countsAsPass`) and not a status: the last known status stays on screen.
    public static let missingStatus = "engine_missing"
    public static var missingOutput: [String: Any] { ["ok": false, "status": missingStatus] }
    public static func isMissing(_ output: [String: Any]) -> Bool { (output["status"] as? String) == missingStatus }
}

/// PB-165: a missing engine program is reported once and tried again after minutes, not on every trigger. The waits
/// grow 2, 5, 15, 30 and then 60 minutes; a run that starts the engine again clears it.
public struct EvidenceEngineBackoff: Equatable {
    public static let delays: [TimeInterval] = [120, 300, 900, 1800, 3600]
    public private(set) var failures = 0
    public private(set) var nextTry: Date?
    /// The missing path last reported (log and Settings); a new path is reported again.
    public private(set) var reported: String?
    /// The saved engine whose run failed last (missing program, or a launch that failed); another one tries at once.
    public private(set) var failedEngine: AppConfig.Engine?
    public init() {}

    /// Whether a run may try the engine now (always when nothing failed).
    public func allows(now: Date) -> Bool { nextTry.map { now >= $0 } ?? true }

    /// The gate before each run: a saved engine other than the one that failed (Repair changed it) tries at once,
    /// the same one waits out the backoff.
    public mutating func mayTry(saved: AppConfig.Engine, now: Date) -> Bool {
        if failures > 0, saved != failedEngine { retryNow() }
        return allows(now: now)
    }

    public static func delay(afterFailures n: Int) -> TimeInterval { delays[min(max(n, 1), delays.count) - 1] }

    /// One more failed try of the saved engine `engine`; true when this path is to be reported (the first time it
    /// is missing). Every failure names its engine, so a failed launch waits like a missing program.
    @discardableResult
    public mutating func failed(path: String, engine: AppConfig.Engine, now: Date) -> Bool {
        failedEngine = engine
        failures += 1
        nextTry = now.addingTimeInterval(Self.delay(afterFailures: failures))
        let report = reported != path
        reported = path
        return report
    }

    /// The PM asked for a run (Index now) or the saved engine changed (Repair in Settings > Components): the next run
    /// tries at once. The count and the reported path stay, so the line clears only when the engine really starts.
    public mutating func retryNow() { nextTry = nil }

    /// Repair or Install in Setup finished (it may have put the engine back at the same path, so the saved engine does
    /// not change and `mayTry` alone would keep waiting): true when the engine had failed, then the next run tries at
    /// once. The failure count stays, so a repair that did not help waits the next, longer step, not a tight loop.
    @discardableResult
    public mutating func repaired() -> Bool {
        guard failures > 0 else { return false }
        retryNow()
        return true
    }

    /// The engine started; true when it had been missing (the app then logs that it is back and re-sends pending work).
    @discardableResult
    public mutating func succeeded() -> Bool {
        let was = failures > 0
        self = Self()
        return was
    }
}

/// PB-165: a project's store above this size warns the PM (Settings and app.log, once per store per launch). On 02.12
/// one store was 3.8 GB while the others were 28 to 235 MB.
public enum EvidenceStoreSize {
    public static let warnBytes: Int64 = 1_000_000_000    // 1 GB, as label() shows it

    /// The store file with its write-ahead log.
    public static func bytes(storePath: String, size: (String) -> Int64?) -> Int64 {
        (size(storePath) ?? 0) + (size(storePath + "-wal") ?? 0)
    }

    public static func warns(bytes: Int64, limit: Int64 = warnBytes) -> Bool { bytes > limit }

    /// "3.8 GB", "235 MB" (decimal units, as Finder shows them).
    public static func label(_ bytes: Int64) -> String {
        let gb = Double(bytes) / 1_000_000_000
        if gb >= 1 { return String(format: "%.1f GB", gb) }
        return "\(Int((Double(bytes) / 1_000_000).rounded())) MB"
    }
}
