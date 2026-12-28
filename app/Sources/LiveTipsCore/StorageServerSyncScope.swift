import Foundation

// PB-331: the server answers the project mode per account, so the mode this Mac last agreed on (`pn.sx3.modeSynced`) and
// the waiting mode requests (`sx3.projectModeRequests`) are kept per account and project. Before this change they were
// kept per slug only: after a switch of accounts the second account's answer (M1 by default) met the first one's
// agreement and the app asked for a move at every sign-in. Pure model for CoreChecks; the service that reads and writes
// UserDefaults is LiveTips/StorageServerSyncService.swift.

public enum StorageModeScope {
    static let separator = "|"

    /// The key of one project for one account. An empty account is the old key (the slug alone).
    public static func key(account: String, slug: String) -> String {
        account.isEmpty ? slug : account + separator + slug
    }

    /// Old entries (the slug alone) move to the account signed in now, so nothing is lost; an entry that account already
    /// has wins. Entries of other accounts stay as they are. An empty account changes nothing.
    public static func migrate(_ all: [String: String], account: String) -> [String: String] {
        guard !account.isEmpty else { return all }
        var out = all.filter { $0.key.contains(separator) }
        for (slug, v) in all where !slug.contains(separator) {
            let k = key(account: account, slug: slug)
            if out[k] == nil { out[k] = v }
        }
        return out
    }

    /// slug -> value for this account only: an entry of another account is never read for this one.
    public static func forAccount(_ all: [String: String], account: String) -> [String: String] {
        guard !account.isEmpty else { return all.filter { !$0.key.contains(separator) } }
        let prefix = account + separator
        var out: [String: String] = [:]
        for (k, v) in all where k.hasPrefix(prefix) { out[String(k.dropFirst(prefix.count))] = v }
        return out
    }

    /// The whole dictionary with this account's value for the project set (nil removes it). Old entries are migrated first.
    public static func setting(_ all: [String: String], account: String, slug: String, _ value: String?) -> [String: String] {
        var out = migrate(all, account: account)
        out[key(account: account, slug: slug)] = value
        return out
    }
}

/// One project's pass after the server answered: the decision, the agreement and the requests to store, and whether the
/// waiting request changed (the only time "waits for the person to confirm" is logged, so a log line never repeats
/// without a change).
public struct ModeSyncPass: Equatable {
    public var decision: ModeSyncDecision
    /// The whole `pn.sx3.modeSynced` dictionary to store (keys per account and project).
    public var synced: [String: String]
    /// The whole `sx3.projectModeRequests` dictionary to store.
    public var requests: [String: String]
    public var requestChanged: Bool
}

public extension StorageServerSync {
    /// The pass for `slug` as `account`. `push` and the side effects of `adopt` (the registry) are the caller's; a push is
    /// remembered only after the server took it.
    static func pass(account: String, slug: String, local: StorageMode, answer: ServerProjectStorage, folderEmpty: Bool?,
                     switchRunning: Bool, synced: [String: String], requests: [String: String]) -> ModeSyncPass {
        var syn = StorageModeScope.migrate(synced, account: account)
        var req = StorageModeScope.migrate(requests, account: account)
        let k = StorageModeScope.key(account: account, slug: slug)
        let last = syn[k].flatMap { StorageMode(rawValue: $0) }
        let d = decide(local: local, server: answer.mode, orgMode: answer.orgMode, lastSynced: last, folderEmpty: folderEmpty,
                       switchRunning: switchRunning)
        var changed = false
        switch d {
        case .keep:
            // agreed: remembered, and a request this account was waiting on is no longer needed
            if !switchRunning, answer.effectiveMode == local { syn[k] = local.rawValue; req[k] = nil }
        case .adopt(let m):
            syn[k] = m.rawValue; req[k] = nil
        case .push:
            break
        case .askSwitch(let m):
            changed = req[k] != m.rawValue
            req[k] = m.rawValue
        }
        return ModeSyncPass(decision: d, synced: syn, requests: req, requestChanged: changed)
    }
}

/// PB-331: one row of "Waiting for you" in Settings > Storage: a project whose mode differs on the server and waits for
/// the person's choice, or whose last move stopped. One button each (Review the move, or Try again after a failure).
public struct StorageWaitRow: Equatable {
    public var slug: String
    public var name: String
    public var target: StorageMode
    public var failure: StorageSwitchFailure?

    public init(slug: String, name: String, target: StorageMode, failure: StorageSwitchFailure? = nil) {
        self.slug = slug; self.name = name; self.target = target; self.failure = failure
    }

    /// The i18n key of the button.
    public var buttonKey: String { failure == nil ? "storage.wait.review" : "storage.failed.retry" }

    /// `requests` are this account's (slug -> mode). A request or a failure already met by the project's mode is no row.
    public static func rows(projects: [Project], requests: [String: String], failures: [String: StorageSwitchFailure]) -> [StorageWaitRow] {
        projects.compactMap { p -> StorageWaitRow? in
            let asked = ProjectModeChoice.pending(requests, slug: p.slug, current: p.storageMode)
            let failed = failures[p.slug].flatMap { $0.target == p.storageMode ? nil : $0 }
            guard let target = asked ?? failed?.target else { return nil }
            return StorageWaitRow(slug: p.slug, name: p.name, target: target, failure: failed?.target == target ? failed : nil)
        }.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }
}

/// PB-331: a move or switch that ended failed, kept per project so Settings > Storage shows it with Try again. The step
/// code says which step stopped (never a file or a project name); nothing retries by itself. PB-438: `report` keeps the
/// counts of the stop and at most 5 call names (this Mac's UserDefaults only, never a log), so the line says the same words
/// as the window: how many, which calls, and what to do.
public struct StorageSwitchFailure: Codable, Equatable {
    public static let defaultsKey = "pn.sx3.switchFailures"

    public var target: StorageMode
    /// `StorageSwitchKind` raw value (`m1_to_m3`).
    public var kind: String
    /// The engine's word (`incomplete`, `download_failed`, `exited`).
    public var reason: String
    public var step: String
    public var at: Date
    /// PB-438: the counts of the stop (and at most 5 call names); nil in a row written before it.
    public var report: SX3Engine.StopReport?

    public init(target: StorageMode, kind: String, reason: String, at: Date, report: SX3Engine.StopReport? = nil) {
        self.target = target; self.kind = kind; self.reason = reason; step = Self.step(for: reason); self.at = at
        // the count stays whole; only the names the words show are kept (5, and a sixth so "..." still shows)
        self.report = report.map { var r = $0; r.callCount = max(r.callCount, r.calls.count); r.calls = Array(r.calls.prefix(6)); return r }
    }

    /// PB-438: why a move stopped, one text per cause with its count and what to fix: the folder, the calls not on the
    /// server yet (named when the report has their names), the files from Drive, the files that did not upload. With no
    /// count it is the step's words (the server could not be reached, the storage engine stopped). Never the bare code.
    public static func why(reason: String?, report r: SX3Engine.StopReport?) -> [MigrationText] {
        if let w = reason, w == "folder_missing" || w == "folder_unreadable" { return [MigrationText("storage.migrate.why." + w)] }
        var out: [MigrationText] = []
        if let r {
            let calls = r.callsWaiting
            if calls > 0 {
                let named = r.calls.prefix(5).joined(separator: ", ") + (r.calls.count > 5 ? ", ..." : "")
                out.append(MigrationText("storage.migrate.why.calls", ["n": "\(calls)", "calls": named.isEmpty ? "" : " (\(named))"]))
            }
            if r.fetch > 0 { out.append(MigrationText("storage.migrate.why.fetch", ["n": "\(r.fetch)"])) }
            if r.upload > 0 { out.append(MigrationText("storage.migrate.why.upload", ["n": "\(r.upload)"])) }
        }
        return out.isEmpty ? [MigrationText(textKey(for: reason))] : out
    }

    /// The texts of this stored failure: counts and the names of up to six calls not on the server yet, kept only in
    /// the app's own settings and never written to a log.
    public var why: [MigrationText] { Self.why(reason: reason, report: report) }

    /// PB-438: the line of files a move leaves on this computer (unknown names in `.work`); nil when there are none.
    public static func keptHere(_ r: SX3Engine.StopReport?) -> MigrationText? {
        guard let n = r?.keptHere, n > 0 else { return nil }
        return MigrationText("storage.migrate.keptHere", ["n": "\(n)"])
    }

    /// The step a reason word belongs to. Codes only, the end of the i18n key `storage.failed.step.<step>`.
    public static let steps = ["upload", "fetch", "verify", "download", "files", "mode", "memory", "offline", "worker", "calls", "folder", "other"]

    public static func step(for reason: String?) -> String {
        switch reason ?? "" {
        case "calls_not_synced", "call_not_synced":          // PB-438: calls not on the server yet, the call page sends one
            return "calls"
        case "folder_missing", "folder_unreadable":          // PB-438: an unmounted disk, an offline cloud folder
            return "folder"
        case "incomplete", "files_not_uploaded", "stopped", "server_error", "parts_incomplete", "invalid", "replaces_stale":
            return "upload"
        case "needs_fetch", "files_not_fetched", "source_missing":
            return "fetch"
        case "not_verified", "verification_pending", "verify_failed", "hmac_mismatch", "checksum_mismatch":
            return "verify"
        case "download_failed", "server_changed":
            return "download"
        case "kept_files", "conflict":      // local_file_missing is not here: that file is not on this Mac
            return "files"
        case "mode_not_set", "not_settled", "flip_failed", "plan_changed", "bad_switch":
            return "mode"
        case "graph_restore_missing", "graph_not_restored":
            return "memory"
        case "offline", "unauthorized", "not_enabled":
            return "offline"
        case "exited", "timeout", "not_running", "error", "unexpected":
            return "worker"
        default:
            return "other"
        }
    }

    public var textKey: String { "storage.failed.step." + step }

    /// PB-438: the words of a reason code (the step's text key), for every place that would show the bare code.
    public static func textKey(for reason: String?) -> String { "storage.failed.step." + step(for: reason) }

    /// The stored rows (slug -> one JSON string each); a row that does not read is skipped.
    public static func decode(_ all: [String: String]) -> [String: StorageSwitchFailure] {
        var out: [String: StorageSwitchFailure] = [:]
        for (slug, s) in all {
            if let f = try? JSONDecoder().decode(StorageSwitchFailure.self, from: Data(s.utf8)) { out[slug] = f }
        }
        return out
    }

    /// The stored rows with this project's failure set (nil clears it: the move ended done).
    public static func setting(_ all: [String: String], slug: String, _ f: StorageSwitchFailure?) -> [String: String] {
        var out = all
        out[slug] = f.flatMap { (try? JSONEncoder().encode($0)).flatMap { String(data: $0, encoding: .utf8) } }
        return out
    }
}
