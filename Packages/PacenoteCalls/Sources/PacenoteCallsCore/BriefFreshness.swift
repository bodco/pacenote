import Foundation

/// Is a call's preparation (brief) still fresh, and which call does it belong to. The rules of rules/freshness.json
/// (Pacenote 0.8, F5) and of Home's "prepared" (2026-10-28 and 10-29, owner), moved here from the Pacenote app in
/// PB-145 stage 2 without a change. The host gives the dates, the folders and the rules; the package reads only the
/// folders it is given (their file dates), never the app's state.
public enum CallBriefFreshness {
    // MARK: Fresh or stale (rules/freshness.json)

    /// rules/freshness.json: what the scan skips, how many files it reads at most, when an unchanged brief is old.
    public struct Rules: Equatable, Sendable {
        public var ignore: [String]
        public var hidden: Bool
        public var maxFiles: Int
        public var staleHours: Double

        public init(ignore: [String] = Rules.defaultIgnore, hidden: Bool = true, maxFiles: Int = 4000, staleHours: Double = 24) {
            self.ignore = ignore
            self.hidden = hidden
            self.maxFiles = maxFiles
            self.staleHours = staleHours
        }

        public static let defaultIgnore = ["live/", ".livetips-index/", ".git/", "node_modules/", ".DS_Store", "Tools/"]

        /// The rules from the JSON of rules/freshness.json (`ignore`, `ignore_hidden`, `max_files_scanned`,
        /// `stale_after_hours`); a missing value keeps its default.
        public init(json o: [String: Any]) {
            self.init(ignore: (o["ignore"] as? [String]) ?? Rules.defaultIgnore, hidden: (o["ignore_hidden"] as? Bool) ?? true,
                      maxFiles: (o["max_files_scanned"] as? Int) ?? 4000, staleHours: (o["stale_after_hours"] as? Double) ?? 24)
        }
    }

    /// The files in `roots` (folders, or single files added in the call form) changed after `preparedAt`, newest first.
    /// Skips the ignored folders and files, hidden ones when the rules say so, and stops after `maxFiles` files.
    public static func changes(since preparedAt: Date, roots: [String], rules: Rules, fm: FileManager = .default) -> [String] {
        let skipDirs = Set(rules.ignore.filter { $0.hasSuffix("/") }.map { String($0.dropLast()) })
        let skipFiles = Set(rules.ignore.filter { !$0.hasSuffix("/") })
        var changed: [(String, Date)] = [], scanned = 0, seen = Set<String>()
        for root in roots where !root.isEmpty && seen.insert(root).inserted {
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: root, isDirectory: &isDir) else { continue }
            if !isDir.boolValue {                               // a single file added in the call form
                if let m = (try? fm.attributesOfItem(atPath: root))?[.modificationDate] as? Date, m > preparedAt { changed.append((root, m)) }
                continue
            }
            let keys: [URLResourceKey] = [.contentModificationDateKey, .isDirectoryKey]
            guard let en = fm.enumerator(at: URL(fileURLWithPath: root), includingPropertiesForKeys: keys,
                                         options: rules.hidden ? [.skipsHiddenFiles, .skipsPackageDescendants] : [.skipsPackageDescendants]) else { continue }
            for case let u as URL in en {
                let v = try? u.resourceValues(forKeys: Set(keys))
                if v?.isDirectory == true {
                    if skipDirs.contains(u.lastPathComponent) { en.skipDescendants() }
                    continue
                }
                if skipFiles.contains(u.lastPathComponent) { continue }
                scanned += 1
                if scanned > rules.maxFiles { break }
                if let m = v?.contentModificationDate, m > preparedAt { changed.append((u.path, m)) }
            }
        }
        changed.sort { $0.1 > $1.1 }
        return changed.map { $0.0 }
    }

    /// A brief is stale when at least one file changed since it was made, or it is older than `staleHours` and the
    /// call is on another day.
    public static func isStale(preparedAt: Date, changes: [String], callDate: Date, rules: Rules, now: Date = Date(),
                               calendar: Calendar = .current) -> Bool {
        let old = now.timeIntervalSince(preparedAt) > rules.staleHours * 3600 && !calendar.isDate(preparedAt, inSameDayAs: callDate)
        return !changes.isEmpty || old
    }

    // MARK: Which call a preparation belongs to (Home's "prepared")

    /// A preparation made for an occurrence (the time in its file name) belongs to a call that starts within 3 hours.
    public static let occurrenceWindow: TimeInterval = 3 * 3600
    /// With no held call of the series yet, a preparation older than 3 days is old.
    public static let maxAgeWithoutHeldCall: TimeInterval = 3 * 86400

    /// A preparation is a held call's (not the next one's of the series) when that call started within 3 hours of the
    /// preparation's own time (its file name), or the preparation was finished before that call ended (and not more
    /// than 12 hours before it started): the PM started the call early and the preparation joined it late.
    public static func belongsToHeld(prepDate: Date, made: Date?, held: [(start: Date, end: Date)], before callDate: Date) -> Bool {
        held.contains { h in
            guard h.start < callDate.addingTimeInterval(-3600) else { return false }
            if abs(h.start.timeIntervalSince(prepDate)) < occurrenceWindow { return true }
            if let m = made, m <= h.end, m >= h.start.addingTimeInterval(-12 * 3600) { return true }
            return false
        }
    }

    /// What the date in a preparation's name says about the call at `callDate`: `.fits` within 3 hours of it,
    /// `.later` when it was made for a later occurrence, `.earlier` when the host must look further (held calls and
    /// earlier occurrences of the series).
    public enum Occurrence: Equatable, Sendable { case fits, later, earlier }

    public static func occurrence(prepDate: Date, callDate: Date) -> Occurrence {
        if abs(prepDate.timeIntervalSince(callDate)) < occurrenceWindow { return .fits }
        return prepDate > callDate ? .later : .earlier
    }

    /// A preparation written at `made` is still current for the coming call: written after the last held call of its
    /// series, or, with no held call, not older than 3 days.
    public static func isCurrent(made: Date, lastHeld: Date?, now: Date) -> Bool {
        if let h = lastHeld { return made > h }
        return now.timeIntervalSince(made) <= maxAgeWithoutHeldCall
    }
}
