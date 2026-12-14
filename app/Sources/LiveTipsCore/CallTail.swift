import Foundation

/// PB-262: the tail of a call after End call. The recorder saves the call at once and transcribes what was still
/// queued in the background; its record `<app>/state/tails/<key>.json` says how far it is (state finishing, paused or
/// done, pending segments, lines, pid, file). No text and no audio in the record; the audio spool next to it is the
/// recorder's own and is deleted when the tail is done.
public enum CallTail {
    public struct Record: Equatable {
        public var file: String
        public var state: String
        public var pending: Int
        public var lines: Int
        public var pid: Int
        /// The recorder of this tail still runs (paused for a live call or transcribing).
        public var running: Bool { state != "done" && pid > 0 && CallTail.alive(pid) }
        /// What a quit or a crash left: a tail not done and no recorder running it (the next launch finishes it; with 0
        /// segments left it only writes the footer and marks the record done, review r1).
        public var leftover: Bool { state != "done" && !running }
    }

    public static func dir(appRoot: String) -> String {
        ((appRoot as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("tails")
    }

    /// Every record (never throws; a file that does not parse is skipped).
    public static func records(appRoot: String) -> [Record] {
        let d = dir(appRoot: appRoot)
        let names = (try? FileManager.default.contentsOfDirectory(atPath: d)) ?? []
        return names.filter { $0.hasSuffix(".json") }.sorted().compactMap { parse(path: (d as NSString).appendingPathComponent($0)) }
    }

    public static func parse(path: String) -> Record? {
        guard let data = FileManager.default.contents(atPath: path),
              let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let file = o["file"] as? String, !file.isEmpty else { return nil }
        return Record(file: file, state: (o["state"] as? String) ?? "", pending: (o["pending"] as? Int) ?? 0,
                      lines: (o["lines"] as? Int) ?? 0, pid: (o["pid"] as? Int) ?? 0)
    }

    /// The record of one call's transcript (by file name: the call folder may have moved since).
    public static func record(appRoot: String, file: String) -> Record? {
        let name = (file as NSString).lastPathComponent
        return records(appRoot: appRoot).first { ($0.file as NSString).lastPathComponent == name }
    }

    /// The call page and Continue: the transcript of this call is still being finished.
    public static func finishing(appRoot: String, file: String) -> Bool {
        record(appRoot: appRoot, file: file).map { $0.running || $0.leftover } ?? false
    }

    /// At launch: a quit left a tail to finish (`transcriber.py --finish-tails`).
    public static func leftAtLaunch(appRoot: String) -> Bool { records(appRoot: appRoot).contains { $0.leftover } }

    /// End call pressed again: the call is saved (status stopped, its tail may still run), so there is nothing to stop and
    /// the stop file is never written (left behind, it would stop the next call at its first loop).
    public static func secondStopIgnored(state: String) -> Bool { state == "stopped" }

    /// End call on a call the app does not own (restarted during it): the status says the call is saved and its tail
    /// runs in the background, so the call ends now.
    public static func savedWithTail(state: String, finishing: Bool) -> Bool { state == "stopped" && finishing }

    public enum OrphanNotes: Equatable { case wait, publish, skip }

    /// What the notes of such a call do, read from the tail record of its own transcript (never from status.json, which
    /// a next call owns by then): wait while the recorder runs, publish once done (or with no record), skip when the
    /// tail stopped early (the next launch finishes it).
    public static func orphanNotes(_ rec: Record?) -> OrphanNotes {
        guard let r = rec else { return .publish }
        if r.running { return .wait }
        return r.state == "done" ? .publish : .skip
    }

    static func alive(_ pid: Int) -> Bool { pid > 0 && kill(pid_t(pid), 0) == 0 }
}
