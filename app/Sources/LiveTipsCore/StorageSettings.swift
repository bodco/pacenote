import Foundation

// PB-122 app-T5a (SX3, spec 1A.2, 4.4, 1A.4, 7): the model of Settings > Storage. Pure, for CoreChecks. Nothing here
// reads the disk or the server, and nothing writes a project: "Use this for all my projects" returns a decision for the
// migration (app-T7), and a project keeps its old mode until a migration has succeeded (1A.3). Sizes come from the
// caller (nil = not known yet). The pane shows only with the flag `sx3` on.

/// Where the pane sits in Settings: the id, the sidebar group, and whether it is shown (never with the flag off).
public enum StorageSettingsNav {
    public static let paneID = "storage"
    /// The group of `SettingsView.groups` that holds it (next to Projects and Call recording).
    public static let groupKey = "settings.group.calls"
    public static func visible(flagOn: Bool) -> Bool { flagOn }
}

/// A project as the pane sees it. `localBytes` is what Pacenote keeps for it on this Mac (what an upload moves),
/// `serverBytes` what the server holds (what a download moves); nil = not known yet. `orgName` is empty for a personal project.
public struct StorageSettingsProject: Equatable {
    public var slug: String
    public var name: String
    public var mode: StorageMode
    public var m1Allowed: Bool
    public var orgName: String
    public var localBytes: Int64?
    public var serverBytes: Int64?

    public init(slug: String, name: String, mode: StorageMode, m1Allowed: Bool = true, orgName: String = "",
                localBytes: Int64? = nil, serverBytes: Int64? = nil) {
        self.slug = slug; self.name = name; self.mode = mode; self.m1Allowed = m1Allowed; self.orgName = orgName
        self.localBytes = localBytes; self.serverBytes = serverBytes
    }

    /// The person's own projects (the sample project is left out, as on the first-start screen).
    public static func own(_ projects: [Project], policyFor: (Project) -> OrgStoragePolicy = { _ in OrgStoragePolicy() },
                           orgName: (Project) -> String = { _ in "" }) -> [StorageSettingsProject] {
        projects.filter { !$0.sample }.map {
            StorageSettingsProject(slug: $0.slug, name: $0.name, mode: $0.storageMode, m1Allowed: policyFor($0).allowLocalOnly, orgName: orgName($0))
        }
    }
}

/// What "Use this for all my projects" would do, for the dialog that shows it before anything moves (1A.2).
public struct StorageApplyAllPlan: Equatable {
    public let mode: StorageMode
    /// Projects that would move: not already in `mode`, and allowed there.
    public let moves: [StorageSettingsProject]
    /// Projects left as they are because their organization forbids M1 (only when M1 is chosen).
    public let skipped: [StorageSettingsProject]
    /// Projects whose files go up to the server (from M1) and projects whose files come down to this Mac (to M1, or a new copy in M3).
    public let uploads: [StorageSettingsProject]
    public let downloads: [StorageSettingsProject]
    public let uploadBytes: Int64
    public let downloadBytes: Int64
    /// False while some project on the way has no size yet, so the dialog says the size is at least this.
    public let sizesKnown: Bool

    public var count: Int { moves.count }
    /// The organizations of the skipped projects, each once, in the order they appear.
    public var skippedOrgs: [String] {
        var seen: [String] = []
        for p in skipped where !p.orgName.isEmpty && !seen.contains(p.orgName) { seen.append(p.orgName) }
        return seen
    }
    /// Nothing to ask when no project would move and none is skipped: the default alone is saved.
    public var needsDialog: Bool { !moves.isEmpty || !skipped.isEmpty }

    /// The decision to hand on: the default, and the slugs to move. Not applied here.
    public var decision: StorageFirstRunDecision {
        StorageFirstRunDecision(defaultMode: mode, applyToAll: true, moveSlugs: moves.map(\.slug), skippedSlugs: skipped.map(\.slug))
    }

    public static func make(target: StorageMode, projects: [StorageSettingsProject]) -> StorageApplyAllPlan {
        let todo = projects.filter { $0.mode != target }
        let skipped = todo.filter { target == .local && !$0.m1Allowed }
        let moves = todo.filter { p in !skipped.contains(p) }
        // M1 to M2 or M3 uploads. To M1 the data comes down. M2 to M3 downloads the copy. M3 to M2 only removes the copy.
        let up = moves.filter { $0.mode == .local && target != .local }
        let down = moves.filter { $0.mode != .local && (target == .local || (target == .serverCopy && $0.mode == .server)) }
        let upBytes = up.reduce(Int64(0)) { $0 + ($1.localBytes ?? 0) }
        let downBytes = down.reduce(Int64(0)) { $0 + ($1.serverBytes ?? 0) }
        let known = up.allSatisfy { $0.localBytes != nil } && down.allSatisfy { $0.serverBytes != nil }
        return StorageApplyAllPlan(mode: target, moves: moves, skipped: skipped, uploads: up, downloads: down,
                                   uploadBytes: upBytes, downloadBytes: downBytes, sizesKnown: known)
    }

    /// The dialog text from the interface string `storage.allSame.m` (its `{n}`, `{mode}`, `{up}`, `{down}`, `{list}`).
    /// With no skipped project the last sentence (the one holding `{list}`) is dropped, so it never says "Skipped: ".
    /// `size` turns a byte count into text; a size that is not complete reads with a leading "at least" mark via `partial`.
    public func message(template: String, modeName: String, size: (Int64) -> String, partial: String = "") -> String {
        var t = template
        if skipped.isEmpty, let r = t.range(of: "{list}"), let dot = t[..<r.lowerBound].range(of: ". ", options: .backwards) {
            t = String(t[..<dot.lowerBound]) + "."
        }
        let mark = sizesKnown ? "" : partial
        let list = skipped.map { $0.orgName.isEmpty ? $0.name : "\($0.name) (\($0.orgName))" }.joined(separator: ", ")
        return t.replacingOccurrences(of: "{n}", with: "\(count)")
            .replacingOccurrences(of: "{mode}", with: modeName)
            .replacingOccurrences(of: "{up}", with: mark + size(uploadBytes))
            .replacingOccurrences(of: "{down}", with: mark + size(downloadBytes))
            .replacingOccurrences(of: "{list}", with: list)
    }
}

/// One row of "Copy on this Mac": a project kept in M3 and the size of its read-only copy (nil = not counted yet).
public struct StorageCopyRow: Equatable {
    public var slug: String
    public var name: String
    public var bytes: Int64?
    public init(slug: String, name: String, bytes: Int64? = nil) { self.slug = slug; self.name = name; self.bytes = bytes }

    /// M3 projects only, in the order given (M1 has no copy, M2 only a temporary workspace).
    public static func rows(projects: [StorageSettingsProject], sizes: [String: Int64]) -> [StorageCopyRow] {
        projects.filter { $0.mode == .serverCopy }.map { StorageCopyRow(slug: $0.slug, name: $0.name, bytes: sizes[$0.slug]) }
    }
}

/// A file the server could not confirm after three tries (spec 7, checksum row). It is kept on this Mac, nothing was deleted.
public struct StorageFlaggedFile: Equatable {
    public var project: String
    public var name: String
    public init(project: String, name: String) { self.project = project; self.name = name }

    /// Grouped by project for the list: projects in first-seen order, files in the order given.
    public static func grouped(_ files: [StorageFlaggedFile]) -> [(project: String, names: [String])] {
        var out: [(project: String, names: [String])] = []
        for f in files {
            if let i = out.firstIndex(where: { $0.project == f.project }) { out[i].names.append(f.name) }
            else { out.append((f.project, [f.name])) }
        }
        return out
    }
}

/// Where the Mac-only stores live under the app's support folder (spec 4.4, 1A.4) and how long the replaced versions stay.
public enum StorageLocalStores {
    public static let voicesFolder = "voices"
    /// PB-122-int-I (BUG N): where the engine keeps replaced versions: `<support>/sx3/overwritten/<server project id>/`
    /// (`ProjectHost.overwritten_dir`). The folder of Settings, its size and the notice's Open all read this one.
    public static let overwrittenFolder = "sx3/overwritten"
    public static let overwrittenKeepDays = 30
    public static func voices(in support: URL) -> URL { support.appendingPathComponent(voicesFolder, isDirectory: true) }
    public static func overwritten(in support: URL) -> URL { support.appendingPathComponent(overwrittenFolder, isDirectory: true) }

    /// The total size of the files under `dir`; 0 for a missing folder. Reads the disk: call it off the main thread.
    public static func size(of dir: URL, fm: FileManager = .default) -> Int64 {
        guard let e = fm.enumerator(at: dir, includingPropertiesForKeys: [.fileSizeKey, .isRegularFileKey], options: []) else { return 0 }
        var total: Int64 = 0
        for case let u as URL in e {
            let v = try? u.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
            if v?.isRegularFile == true { total += Int64(v?.fileSize ?? 0) }
        }
        return total
    }

    /// The voice store can be deleted only when it holds something and no call is recording or finishing: the recorder
    /// keeps the library in memory during a call and writes every voice print back on its next save.
    public static func canDeleteVoices(callRunning: Bool, bytes: Int64?) -> Bool { !callRunning && (bytes ?? 0) > 0 }

    /// Deletes the whole voice store (spec 4.4). Only the `voices` folder under `support` (the app folder that holds
    /// `voices/voices.json`); false when `dir` is not that folder.
    @discardableResult
    public static func deleteVoices(in support: URL, fm: FileManager = .default) -> Bool {
        let dir = voices(in: support)
        guard dir.lastPathComponent == voicesFolder else { return false }
        guard fm.fileExists(atPath: dir.path) else { return true }
        return (try? fm.removeItem(at: dir)) != nil
    }
}
