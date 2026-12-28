import Foundation

// PB-122 (SX3) app-T7, spec 4.6 and 8.2: is a project folder synced by Google Drive for desktop, iCloud Drive, another
// File Provider (Dropbox, OneDrive, Box) or a shared Drive folder, and what the migration screen shows for it.
//
// The rule of 4.6: in a synced folder Pacenote uploads and verifies but never deletes, not even its own files in M2,
// because a delete would reach every person and Mac that syncs the folder. So the answer here fails closed: a local
// delete is offered only for `.notSynced`, which needs every check to come back clean. Anything unreadable or unknown is
// `.unknown`, and `.unknown` never offers a delete. The "this folder is synced" notice shows only on a positive find.
//
// Two ways to find a synced folder, both checked for the path as given and for its real path (a link into a cloud
// folder is synced, engine-T9 rule 5):
//   1. the known paths: `~/Library/CloudStorage/<provider>/...` (every File Provider domain, Google Drive for desktop
//      included, its "Shared drives" too), `~/Library/Mobile Documents/...` (iCloud Drive), `/Volumes/GoogleDrive...`
//      (the older Drive stream mount) and the classic home folders `~/Google Drive`, `~/My Drive`, `~/Dropbox`,
//      `~/OneDrive...`, `~/Box`;
//   2. the attribute of the folder or any folder above it: a File Provider extended attribute (a name that starts with
//      `com.apple.fileprovider` or `com.apple.file-provider`) or the iCloud flag `URLResourceKey.isUbiquitousItemKey`
//      (this is how iCloud "Desktop and Documents" is found: those folders sit at their usual paths).
//
// The screen model is here too (not in StorageMigrationView.swift) so CoreChecks can read it: the view target is not
// importable by CoreChecks. Nothing in this file deletes, moves or uploads anything.

public enum CloudFolder {
    public enum Kind: String, Equatable, CaseIterable {
        case googleDrive, iCloud, dropbox, oneDrive, fileProvider
    }

    public enum Verdict: Equatable {
        case synced(Kind)
        case notSynced
        /// Could not tell (a path that cannot be read or resolved): treated as synced for every delete.
        case unknown

        public var isSynced: Bool { if case .synced = self { return true }; return false }
        /// 4.6 and 8.2 step 5: only a folder known to be plain and local may lose Pacenote's originals.
        public var mayDeleteLocally: Bool { self == .notSynced }
    }

    /// What the attribute probe found on one folder.
    public enum Attribute: Equatable {
        case none, fileProvider, ubiquitous
        case unreadable
    }

    /// Normalized path components; nil for an empty or relative path.
    static func components(_ path: String) -> [String]? {
        guard path.hasPrefix("/") else { return nil }
        let std = (path as NSString).standardizingPath
        let parts = std.split(separator: "/", omittingEmptySubsequences: true).map(String.init)
        return parts
    }

    private static func lower(_ s: String) -> String { s.lowercased() }

    /// 1. The known cloud paths. Case-insensitive, as the default macOS volume is. Pure (CoreChecks).
    public static func knownKind(path: String, home: String) -> Kind? {
        guard let p = components(path)?.map(lower) else { return nil }
        // `/Volumes/GoogleDrive` and `/Volumes/GoogleDrive-<account>`: the older Drive for desktop stream mount
        if p.count >= 2, p[0] == "volumes", p[1].hasPrefix("googledrive") { return .googleDrive }
        guard let h = components(home)?.map(lower), !h.isEmpty, p.count > h.count, Array(p.prefix(h.count)) == h else { return nil }
        let rest = Array(p.dropFirst(h.count))
        if rest.count >= 3, rest[0] == "library", rest[1] == "cloudstorage" {
            let provider = rest[2]
            if provider.hasPrefix("googledrive") { return .googleDrive }
            if provider.hasPrefix("onedrive") { return .oneDrive }
            if provider.hasPrefix("dropbox") { return .dropbox }
            if provider.hasPrefix("icloud") { return .iCloud }
            return .fileProvider
        }
        if rest.count >= 3, rest[0] == "library", rest[1] == "mobile documents" { return .iCloud }
        switch rest[0] {
        case "google drive", "my drive": return .googleDrive
        case "dropbox": return .dropbox
        case "box": return .fileProvider
        default: break
        }
        if rest[0] == "onedrive" || rest[0].hasPrefix("onedrive -") { return .oneDrive }
        return nil
    }

    /// The folder and every folder above it, below `/` (the order does not matter).
    static func chain(_ path: String) -> [String] {
        guard var c = components(path), !c.isEmpty else { return [] }
        var out: [String] = []
        while !c.isEmpty { out.append("/" + c.joined(separator: "/")); c.removeLast() }
        return out
    }

    /// One path: synced when the known paths or the attribute of it or any folder above it say so, for the path as given
    /// and for `resolved` (its real path). `resolved == nil` means the real path could not be read: never `.notSynced`.
    /// `attribute` is the probe (the live one reads the file system; a check gives a table).
    public static func verdict(path: String, resolved: String?, home: String, attribute: (String) -> Attribute) -> Verdict {
        guard components(path) != nil else { return .unknown }
        var candidates = [path]
        if let r = resolved, r != path { candidates.append(r) }
        var unknown = resolved == nil || components(resolved ?? "") == nil
        for c in candidates where components(c) != nil {
            if let k = knownKind(path: c, home: home) { return .synced(k) }
            for folder in chain(c) {
                switch attribute(folder) {
                case .fileProvider: return .synced(knownKind(path: folder, home: home) ?? .fileProvider)
                case .ubiquitous: return .synced(.iCloud)
                case .unreadable: unknown = true
                case .none: break
                }
            }
        }
        return unknown ? .unknown : .notSynced
    }

    /// The project folder and, when given, one file in it: synced if either is, unknown if either is unknown.
    public static func combine(_ verdicts: [Verdict]) -> Verdict {
        if let s = verdicts.first(where: { $0.isSynced }) { return s }
        if verdicts.isEmpty || verdicts.contains(.unknown) { return .unknown }
        return .notSynced
    }

    // MARK: the live probe (reads the file system; call it off the main thread)

    static let fileProviderPrefixes = ["com.apple.fileprovider", "com.apple.file-provider"]

    /// The names of a folder's extended attributes, nil when they cannot be read. The link itself, never its target
    /// (the target is checked through the real path).
    static func xattrNames(_ path: String) -> [String]? {
        let size = listxattr(path, nil, 0, XATTR_NOFOLLOW)
        if size < 0 { return nil }
        if size == 0 { return [] }
        var buf = [CChar](repeating: 0, count: size)
        let got = listxattr(path, &buf, size, XATTR_NOFOLLOW)
        if got < 0 { return nil }
        return buf.prefix(got).split(separator: 0).map { String(decoding: $0.map { UInt8(bitPattern: $0) }, as: UTF8.self) }
    }

    /// The File Provider attribute or the iCloud flag of one folder.
    public static func liveAttribute(_ path: String) -> Attribute {
        guard let names = xattrNames(path) else { return .unreadable }
        if names.contains(where: { n in fileProviderPrefixes.contains { n.lowercased().hasPrefix($0) } }) { return .fileProvider }
        do {
            let v = try URL(fileURLWithPath: path).resourceValues(forKeys: [.isUbiquitousItemKey])
            return v.isUbiquitousItem == true ? .ubiquitous : .none
        } catch {
            return .unreadable
        }
    }

    /// The real path of an existing file or folder, nil when it cannot be resolved.
    public static func realPath(_ path: String) -> String? {
        guard let r = realpath(path, nil) else { return nil }
        defer { free(r) }
        return String(cString: r)
    }

    /// The verdict for a folder (and a file in it) on this Mac. File system work: never on the main thread.
    public static func live(folder: String, file: String? = nil, home: String = NSHomeDirectory()) -> Verdict {
        var v = [verdict(path: folder, resolved: realPath(folder), home: home, attribute: liveAttribute)]
        if let file { v.append(verdict(path: file, resolved: realPath(file), home: home, attribute: liveAttribute)) }
        return combine(v)
    }
}

// MARK: the migration screen (spec 8.2 steps 1 and 2, 4.6)

/// A text of the screen: an L10n key and its arguments, so a check reads the key and the view localizes it.
public struct MigrationText: Equatable {
    public var key: String
    public var args: [String: String]
    public init(_ key: String, _ args: [String: String] = [:]) { self.key = key; self.args = args }
}

/// One exclusion rule of the dry run (1A.5) with what it leaves out.
public struct MigrationExcludedRule: Equatable {
    public var rule: String
    public var files: Int
    public var bytes: Int64
    public init(rule: String, files: Int, bytes: Int64) { self.rule = rule; self.files = files; self.bytes = bytes }
}

/// The dry run of 8.2 step 1: what would move, nothing uploaded yet.
public struct MigrationDryRun: Equatable {
    public var files: Int
    public var bytes: Int64
    public var recordingBytes: Int64
    public var excluded: [MigrationExcludedRule]
    /// The Pacenote files that would be removed afterwards (M2 only) and their size: the engine's `confirm_count` and
    /// `confirm_size` (what goes now plus what waits for the backup copy), never only what goes now.
    public var removeFiles: Int
    public var removeBytes: Int64
    /// Folders inside the project that are synced and are not touched (shown by name, relative to the project).
    public var syncedFolders: [String]
    public init(files: Int, bytes: Int64, recordingBytes: Int64, excluded: [MigrationExcludedRule] = [], removeFiles: Int = 0,
                removeBytes: Int64 = 0, syncedFolders: [String] = []) {
        self.files = files; self.bytes = bytes; self.recordingBytes = recordingBytes; self.excluded = excluded
        self.removeFiles = removeFiles; self.removeBytes = removeBytes; self.syncedFolders = syncedFolders
    }
}

/// The engine's local delete plan after the flip (engine-T9 `DeletePlan`): the one confirmation of 4.6.
public struct MigrationDeletePlan: Equatable {
    public var confirmCount: Int
    public var confirmBytes: Int64
    public var planId: String?
    public var blockers: [String]
    public init(confirmCount: Int, confirmBytes: Int64, planId: String?, blockers: [String] = []) {
        self.confirmCount = confirmCount; self.confirmBytes = confirmBytes; self.planId = planId; self.blockers = blockers
    }
}

/// What the person is asked to confirm before Pacenote's originals leave this Mac.
public struct MigrationDeleteOffer: Equatable {
    public var count: Int
    public var bytes: Int64
    public var planId: String
    public init(count: Int, bytes: Int64, planId: String) { self.count = count; self.bytes = bytes; self.planId = planId }
}

/// Where the run is (the bridge's status, app-T2, reduced to plain values so this file builds without it).
public enum MigrationPhase: Equatable {
    case dryRun
    case running(done: Int, total: Int, fraction: Double)
    /// `reason` is the protocol word: `call`, `battery` or `metered`.
    case paused(reason: String, done: Int, total: Int)
    case done
    case failed(String)
}

public struct StorageMigrationScreen: Equatable {
    public var project: String
    public var target: StorageMode
    public var folder: CloudFolder.Verdict
    public var dryRun: MigrationDryRun
    public var phase: MigrationPhase

    public init(project: String, target: StorageMode, folder: CloudFolder.Verdict, dryRun: MigrationDryRun, phase: MigrationPhase = .dryRun) {
        self.project = project; self.target = target; self.folder = folder; self.dryRun = dryRun; self.phase = phase
    }

    public static let pauseReasons = ["call", "battery", "metered"]

    /// "2.4 GB". Zero reads "Zero KB" in the system style, so it is turned off.
    public static func size(_ b: Int64) -> String {
        let f = ByteCountFormatter(); f.countStyle = .file
        f.allowsNonnumericFormatting = false
        return f.string(fromByteCount: max(0, b))
    }

    /// Local delete is part of this move only in M2 and only for a folder known to be plain and local (4.6, 8.2 step 5).
    public var removesLocally: Bool { target == .server && folder.mayDeleteLocally }

    /// PB-438: a move that ended says so in its title, never "Check before moving" again.
    public var title: MigrationText { MigrationText(phase == .done ? "storage.migrate.doneTitle" : "storage.migrate.dryRun.title") }
    /// PB-438: the done line with the number of files, shown with a check once the move ended; nil before.
    public var doneLine: MigrationText? {
        phase == .done ? MigrationText("storage.migrate.done", ["n": "\(dryRun.files)"]) : nil
    }
    public var subtitle: MigrationText { MigrationText("storage.migrate.dryRun.sub") }

    public var summary: MigrationText {
        MigrationText("storage.migrate.summary", ["size": Self.size(dryRun.bytes), "rec": Self.size(dryRun.recordingBytes), "n": "\(dryRun.files)"])
    }

    /// The excluded files of all rules together; nil when no rule leaves anything out.
    public var excluded: MigrationText? {
        let n = dryRun.excluded.reduce(0) { $0 + $1.files }
        guard n > 0 else { return nil }
        let b = dryRun.excluded.reduce(Int64(0)) { $0 + $1.bytes }
        return MigrationText("storage.migrate.excluded", ["n": "\(n)", "size": Self.size(b)])
    }

    /// The "will be removed from this Mac" line: M2 in a plain local folder only, and only when there is something.
    public var removeAfter: MigrationText? {
        guard removesLocally, dryRun.removeFiles > 0 else { return nil }
        return MigrationText("storage.migrate.removeAfter", ["n": "\(dryRun.removeFiles)", "size": Self.size(dryRun.removeBytes)])
    }

    /// The synced-folder notice: only on a positive find (an unknown folder is not called synced, it only keeps its files).
    public var cloudNotice: MigrationText? {
        guard folder.isSynced else { return nil }
        return MigrationText(target == .serverCopy ? "storage.m3.syncedFolder" : "storage.migrate.cloudFolder")
    }

    /// PB-438 review: before the move is confirmed, every move to the server says that this project's calls go there
    /// first (their details and notes), whatever the folder (the M2 text is not shown in a synced folder, the calls go
    /// there too). Nil for a move back to this computer and once the move runs.
    public var callsFirst: MigrationText? {
        phase == .dryRun && target != .local ? MigrationText("storage.migrate.callsFirst") : nil
    }

    /// The confirmation text of the move. M3: `storage.toCopy.m` (nothing removed). M2 in a plain local folder:
    /// `storage.toServer.m` (removed after the server confirms). M2 in a synced or unknown folder: neither, since the M2
    /// text promises a removal that never happens there; the synced notice says what happens instead. An own text for
    /// M2 in an unknown folder is an app-i18n follow-up.
    public var confirmation: MigrationText? {
        let args = ["n": "\(dryRun.files)", "size": Self.size(dryRun.bytes)]
        switch target {
        case .serverCopy: return MigrationText("storage.toCopy.m", args)
        case .server: return removesLocally ? MigrationText("storage.toServer.m", args) : nil
        case .local: return nil
        }
    }

    /// The delete confirmation after the flip: offered only when this move removes locally, the engine has a plan id
    /// and something to remove, and nothing blocks it. Never in a synced or unknown folder, never in M3.
    public func deleteOffer(_ plan: MigrationDeletePlan) -> MigrationDeleteOffer? {
        guard removesLocally, plan.blockers.isEmpty, plan.confirmCount > 0, let id = plan.planId, !id.isEmpty else { return nil }
        return MigrationDeleteOffer(count: plan.confirmCount, bytes: plan.confirmBytes, planId: id)
    }

    /// The progress or pause line while the upload runs; nil before the start and at the end.
    public var progress: MigrationText? {
        switch phase {
        case .running(let d, let t, _): return MigrationText("storage.migrate.progress", ["done": "\(d)", "n": "\(t)"])
        case .paused(let r, _, _):
            // an unknown word still reads as paused (as the bridge does: a call)
            return MigrationText("storage.migrate.paused." + (Self.pauseReasons.contains(r) ? r : "call"))
        default: return nil
        }
    }

    /// The moved-files count under a pause line too.
    public var pausedProgress: MigrationText? {
        guard case .paused(_, let d, let t) = phase else { return nil }
        return MigrationText("storage.migrate.progress", ["done": "\(d)", "n": "\(t)"])
    }

    public var fraction: Double {
        switch phase {
        case .running(_, _, let f): return min(1, max(0, f))
        case .paused(_, let d, let t): return t > 0 ? min(1, max(0, Double(d) / Double(t))) : 0
        case .done: return 1
        default: return 0
        }
    }

    /// "Move this project" only on the dry run, and only when there is something to move.
    public var canStart: Bool { phase == .dryRun && dryRun.files > 0 && target != .local }

    /// Resume is offered for a metered network or a low battery (the person may accept them); never during a call,
    /// which always pauses the upload (8.2 step 2).
    public var canResume: Bool {
        guard case .paused(let r, _, _) = phase else { return false }
        return r == "battery" || r == "metered"
    }
}
