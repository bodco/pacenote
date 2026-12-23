import Foundation

// PB-122 app-T5b (SX3, spec 1A.5, 1A.6): the model of Settings > Projects > the project > Storage. Pure, for CoreChecks.
// The matcher itself lives in the engine (spikes/m0/livetips_m0/sx3/exclusions.py, breakdown decision 1): this file
// never decides which file a pattern hits. It holds the list, says whether a change excludes more, and routes every
// such change through one question: "N files that match this are already on the server" (the count comes from the
// caller, who asks the engine). Cancel keeps the list as it was. Nothing here moves a project: a mode choice is a
// request that the switch flow (app-T9) carries out.

/// One project's exclusion list, in the shape of the engine's `Exclusions.to_dict` (spec 1A.5 `sync_exclude_defaults`).
/// A size limit of nil is off (stored as null); a key missing from the stored JSON is the default.
public struct SyncExclusions: Equatable, Codable {
    public static let defaultPatterns = ["logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"]
    public static let defaultArchiveExts = [".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".dmg", ".iso"]
    public static let defaultArchiveMB: Double = 50
    public static let defaultFileMB: Double = 200
    /// Copied into each new project; Restore defaults returns to it.
    public static let defaults = SyncExclusions(patterns: defaultPatterns)

    public var patterns: [String]
    public var archiveExts: [String]
    public var excludeArchiveMB: Double?
    public var excludeFileMB: Double?

    public init(patterns: [String], archiveExts: [String] = SyncExclusions.defaultArchiveExts,
                excludeArchiveMB: Double? = SyncExclusions.defaultArchiveMB, excludeFileMB: Double? = SyncExclusions.defaultFileMB) {
        self.patterns = patterns; self.archiveExts = archiveExts
        self.excludeArchiveMB = excludeArchiveMB; self.excludeFileMB = excludeFileMB
    }

    enum CodingKeys: String, CodingKey {
        case patterns, archiveExts = "archive_exts", excludeArchiveMB = "exclude_archive_mb", excludeFileMB = "exclude_file_mb"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        patterns = try c.decodeIfPresent([String].self, forKey: .patterns) ?? []
        archiveExts = try c.decodeIfPresent([String].self, forKey: .archiveExts) ?? Self.defaultArchiveExts
        excludeArchiveMB = c.contains(.excludeArchiveMB) ? try c.decodeIfPresent(Double.self, forKey: .excludeArchiveMB) : Self.defaultArchiveMB
        excludeFileMB = c.contains(.excludeFileMB) ? try c.decodeIfPresent(Double.self, forKey: .excludeFileMB) : Self.defaultFileMB
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(patterns, forKey: .patterns)
        try c.encode(archiveExts, forKey: .archiveExts)
        try c.encode(excludeArchiveMB, forKey: .excludeArchiveMB)       // nil is written as null: the limit is off
        try c.encode(excludeFileMB, forKey: .excludeFileMB)
    }

    /// The comparison the matcher uses (case-insensitive, `\` as `/`), so the same pattern is never listed twice.
    static func key(_ p: String) -> String {
        p.precomposedStringWithCanonicalMapping.lowercased().replacingOccurrences(of: "\\", with: "/")
    }

    /// The list with one more pattern at the end. A blank pattern, a `#` comment or one already listed changes nothing.
    public func adding(pattern raw: String) -> SyncExclusions {
        let p = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !p.isEmpty, !p.hasPrefix("#"), !patterns.contains(where: { Self.key($0) == Self.key(p) }) else { return self }
        var out = self; out.patterns.append(p); return out
    }

    public func removing(pattern: String) -> SyncExclusions {
        var out = self; out.patterns.removeAll { $0 == pattern }; return out
    }

    /// A folder picked inside the project folder as an anchored folder pattern (`/aws-logs/`); nil for the project folder
    /// itself or a folder outside it.
    public static func folderPattern(_ folder: String, root: String) -> String? {
        let f = URL(fileURLWithPath: folder).standardizedFileURL.pathComponents
        let r = URL(fileURLWithPath: root).standardizedFileURL.pathComponents
        guard r.count > 1, f.count > r.count, Array(f.prefix(r.count)) == r else { return nil }
        return "/" + f.dropFirst(r.count).joined(separator: "/") + "/"
    }

    /// Whether this list could exclude a file that `old` lets through: a pattern or an archive type `old` does not have,
    /// or a size limit lower than before or switched on. Only such a change can hit files already on the server.
    public func widens(_ old: SyncExclusions) -> Bool {
        let oldP = Set(old.patterns.map(Self.key)), oldE = Set(old.archiveExts.map(Self.key))
        if patterns.contains(where: { !oldP.contains(Self.key($0)) }) { return true }
        if excludeArchiveMB != nil && archiveExts.contains(where: { !oldE.contains(Self.key($0)) }) { return true }
        func lower(_ new: Double?, _ was: Double?) -> Bool {
            guard let new else { return false }
            guard let was else { return true }
            return new < was
        }
        return lower(excludeArchiveMB, old.excludeArchiveMB) || lower(excludeFileMB, old.excludeFileMB)
    }
}

/// The question before a change that matches files already on the server (spec 1A.5, `excl.removeUploaded.m`).
public struct ExclusionConfirmation: Equatable {
    public let previous: SyncExclusions
    public let proposed: SyncExclusions
    public let uploadedMatches: Int
    public init(previous: SyncExclusions, proposed: SyncExclusions, uploadedMatches: Int) {
        self.previous = previous; self.proposed = proposed; self.uploadedMatches = uploadedMatches
    }
    /// Cancel: the list as it was.
    public var cancelled: SyncExclusions { previous }
    /// Continue: the new list, and the matching files are removed from the server (the local files stay).
    public var confirmed: SyncExclusions { proposed }
}

/// What a change to the list does.
public enum ExclusionProposal: Equatable {
    /// The same list: nothing to do.
    case unchanged
    /// Apply now: it excludes less, the project keeps nothing on the server, or nothing there matches.
    case apply(SyncExclusions)
    /// Apply now, but the server count is not known (engine not wired yet, server down): nothing is removed from the
    /// server. Never read as "0 matches".
    case applyUncounted(SyncExclusions)
    /// Ask first, with the count.
    case confirm(ExclusionConfirmation)
}

public enum ExclusionEditor {
    /// Routes one change. `uploadedMatches(old, new)` returns how many files on the server the new list excludes and
    /// the old one did not (nil = not known); it is asked only for a change that excludes more in M2 or M3.
    public static func propose(current: SyncExclusions, proposed: SyncExclusions, mode: StorageMode,
                               uploadedMatches: (SyncExclusions, SyncExclusions) -> Int?) -> ExclusionProposal {
        guard proposed != current else { return .unchanged }
        guard mode.onServer, proposed.widens(current) else { return .apply(proposed) }
        guard let n = uploadedMatches(current, proposed) else { return .applyUncounted(proposed) }
        return n > 0 ? .confirm(ExclusionConfirmation(previous: current, proposed: proposed, uploadedMatches: n)) : .apply(proposed)
    }

    /// The text of the question from `excl.removeUploaded.m` (its `{n}`).
    public static func removeMessage(template: String, confirmation: ExclusionConfirmation) -> String {
        template.replacingOccurrences(of: "{n}", with: "\(confirmation.uploadedMatches)")
    }
}

/// "N files (size) are not uploaded" (`excl.count`), from the engine's dry run.
public struct ExclusionCount: Equatable {
    public var files: Int
    public var bytes: Int64
    public init(files: Int, bytes: Int64) { self.files = files; self.bytes = bytes }
    public func text(template: String, size: (Int64) -> String) -> String {
        template.replacingOccurrences(of: "{n}", with: "\(files)").replacingOccurrences(of: "{size}", with: size(bytes))
    }
}

/// The lists this Mac applies, per project slug, in one JSON file under the app's support folder (spec 1A.5: "the Mac
/// keeps the list it applies"; the server copy is server-T3). `remove_on_server` marks a confirmed removal the engine
/// still has to carry out; only the engine clears it, so a later edit never drops it.
public struct ProjectExclusionStore {
    public let file: URL
    public init(file: URL) { self.file = file }
    public static func file(in support: URL) -> URL {
        support.appendingPathComponent("sx3", isDirectory: true).appendingPathComponent("project-exclusions.json")
    }

    struct Entry: Codable, Equatable {
        var exclusions: SyncExclusions
        var removeOnServer: Bool
        enum CodingKeys: String, CodingKey { case exclusions, removeOnServer = "remove_on_server" }
    }

    func load() -> [String: Entry] {
        guard let d = try? Data(contentsOf: file) else { return [:] }
        return (try? JSONDecoder().decode([String: Entry].self, from: d)) ?? [:]
    }

    /// The project's list; a project with none saved has the defaults.
    public func list(for slug: String) -> SyncExclusions { load()[slug]?.exclusions ?? .defaults }
    public func removeOnServer(for slug: String) -> Bool { load()[slug]?.removeOnServer ?? false }

    @discardableResult
    public func save(_ list: SyncExclusions, for slug: String, removeOnServer: Bool) -> Bool {
        var all = load()
        all[slug] = Entry(exclusions: list, removeOnServer: removeOnServer || (all[slug]?.removeOnServer ?? false))
        let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let d = try? enc.encode(all) else { return false }
        do {
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try d.write(to: file, options: .atomic)
            return true
        } catch { return false }
    }
}

/// The mode part of the page. Choosing a mode never sets `Project.storageMode`: a project keeps its mode until a switch
/// has succeeded (spec 1A.3), so the choice is kept as a request (slug to mode name) for the switch flow (app-T9).
public enum ProjectModeChoice {
    public static let requestsKey = "sx3.projectModeRequests"

    /// The modes the page offers: This Mac only only when the organization allows it.
    public static func offered(_ policy: OrgStoragePolicy) -> [StorageMode] { StorageMode.allCases.filter(policy.allows) }

    /// PB-331: with an organization mode set (`org_mode`) and no right to set it, the page offers that mode and the current
    /// one only. A person with `may_set_org_mode` gets every mode the policy allows: the choice sets it for everyone.
    public static func offered(_ policy: OrgStoragePolicy, orgMode: StorageMode?, maySet: Bool, current: StorageMode) -> [StorageMode] {
        let all = offered(policy)
        guard let orgMode, !maySet else { return all }
        return all.filter { $0 == orgMode || $0 == current }
    }

    /// PB-331: the line under the mode picker of an organization project: the choice applies to everyone, or the
    /// organization keeps this project in its mode (`modeName` gives the shown name of a mode). nil for a personal project
    /// or when neither is told.
    public static func orgLine(orgMode: StorageMode?, maySet: Bool, orgName: String,
                               modeName: (StorageMode) -> String) -> (key: String, args: [String: String])? {
        guard !orgName.isEmpty else { return nil }
        if maySet { return ("storage.org.setsForAll", ["org": orgName]) }
        guard let orgMode else { return nil }
        return ("storage.org.keeps", ["org": orgName, "mode": modeName(orgMode)])
    }

    /// The requests after a choice; choosing the current mode drops the project's request.
    public static func requests(_ all: [String: String], slug: String, current: StorageMode, chosen: StorageMode) -> [String: String] {
        var out = all
        out[slug] = chosen == current ? nil : chosen.rawValue
        return out
    }

    /// PB-285: the page shows the copy row (the read-only copy and the own files removed from the folder, opening the
    /// copy page) only for a project already in M3; a waiting request to M3 has no copy yet.
    public static func showsCopy(mode: StorageMode) -> Bool { mode == .serverCopy }

    /// The copy row's line about removed own files: nil when none wait for a choice (the key takes the count as `n`).
    public static func removedLine(count: Int) -> (key: String, args: [String: String])? {
        count > 0 ? ("storage.ownRemoved.waiting", ["n": "\(count)"]) : nil
    }

    /// The mode the project is waiting to move to; nil when there is none, it is already there, or the name is unknown.
    public static func pending(_ all: [String: String], slug: String, current: StorageMode) -> StorageMode? {
        guard let raw = all[slug], let m = StorageMode(rawValue: raw), m != current else { return nil }
        return m
    }
}
