import Foundation

// PB-122 app-T1 (SX3, spec 1A.1, 1A.2): where a project is kept. Pure model for CoreChecks. Nothing here talks to the
// server or the disk, and nothing is shown while the flag `sx3` is off.

/// The three places a project can be kept (spec 1A.1). The raw values are the server's `storage_mode` names.
public enum StorageMode: String, Codable, CaseIterable {
    /// M1: this Mac only, as before the switch release.
    case local
    /// M2: the Pacenote server is the source of truth, the Mac holds a temporary workspace.
    case server
    /// M3: the server plus a read-only copy in the project folder.
    case serverCopy = "server_copy"

    /// A name the app does not know (a newer server, a damaged file) is M1: nothing is uploaded and nothing is removed.
    public static func parse(_ raw: String?) -> StorageMode {
        raw.flatMap { StorageMode(rawValue: $0) } ?? .local
    }

    /// Whether the server holds the project (M2 and M3).
    public var onServer: Bool { self != .local }
}

/// The flag `sx3` in config.json `features`. On by default (PB-285, SX3 F8) and nothing writes it: only an explicit `false`
/// (the user's choice, or an organization that turned storage modes off) is off. A project with no stored mode stays M1.
public enum SX3Flag {
    public static let key = "sx3"
    public static func on(_ c: AppConfig) -> Bool { c.features?[key] != false }
}

/// The organization policy fields SX3 reads (server `organizations.policy`, spec 1A.2, 3.2). A missing or odd value
/// takes the conservative reading: nothing is shared, M1 stays allowed, the grace period is 14 days. The plan-based
/// defaults live on the server only (breakdown decision 5); the client never copies them.
public struct OrgStoragePolicy: Equatable {
    public static let defaultGraceDays = 14

    public var shareTranscripts = false
    public var shareRecordings = false
    public var projectMemberSearch = false
    /// False = the organization forbids M1 (This Mac only) for its projects.
    public var allowLocalOnly = true
    public var localGraceDays = OrgStoragePolicy.defaultGraceDays

    public init() {}

    public init(_ policy: [String: Any]?) {
        let p = policy ?? [:]
        shareTranscripts = (p["share_transcripts"] as? Bool) ?? false
        shareRecordings = (p["share_recordings"] as? Bool) ?? false
        projectMemberSearch = (p["project_member_search"] as? Bool) ?? false
        allowLocalOnly = (p["allow_local_only"] as? Bool) ?? true
        if let n = p["org_local_grace_days"] as? Int, n >= 0, n < 36_500 { localGraceDays = n }
        else if let d = p["org_local_grace_days"] as? Double, d >= 0, d == d.rounded(), d < 36_500 { localGraceDays = Int(d) }
    }

    /// Whether `mode` may be chosen for a project of this organization.
    public func allows(_ mode: StorageMode) -> Bool { mode != .local || allowLocalOnly }
}

/// The account default (`default_storage_mode` in the server's answer, spec 1A.2). Not known = M1, as before the release.
public enum AccountStorageDefault {
    public static func mode(_ account: [String: Any]?) -> StorageMode {
        StorageMode.parse(account?["default_storage_mode"] as? String)
    }
}
