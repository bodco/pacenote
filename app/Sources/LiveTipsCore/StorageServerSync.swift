import Foundation

// PB-282 (SX3 F4, spec 1A.2, 1A.3): the server keeps the mode of a project (per account and project) and the account
// default; the Mac keeps only a cache of them (projects.json and the UserDefaults keys). Pure model for CoreChecks:
// nothing here talks to the server or the disk. The service that does is LiveTips/StorageServerSyncService.swift.

/// `GET /v1/projects/{id}/storage` as the app reads it. A mode the server did not name (or a word the app does not
/// know) makes the answer unusable: a read never falls back to M1 on a guess.
public struct ServerProjectStorage: Equatable {
    public var mode: StorageMode
    /// nil = the server did not say (an old server).
    public var allowedModes: [StorageMode]?
    /// When the organization's grace period for This Mac only ends (`local_only_grace_ends_at`), if it runs for this project.
    public var graceEndsAt: Date?
    /// PB-331: the mode the organization set for this project (`org_mode`); nil = not set, a missing field or a word the
    /// app does not know. It wins over the member's own mode.
    public var orgMode: StorageMode?
    /// PB-331: this person may set `org_mode` (`may_set_org_mode`); false when the server did not say.
    public var maySetOrgMode: Bool

    public init(mode: StorageMode, allowedModes: [StorageMode]? = nil, graceEndsAt: Date? = nil, orgMode: StorageMode? = nil,
                maySetOrgMode: Bool = false) {
        self.mode = mode; self.allowedModes = allowedModes; self.graceEndsAt = graceEndsAt
        self.orgMode = orgMode; self.maySetOrgMode = maySetOrgMode
    }

    /// The mode this Mac compares with: the organization's when it set one, else the member's own.
    public var effectiveMode: StorageMode { orgMode ?? mode }
}

/// What the app does with one project after reading the server's mode.
public enum ModeSyncDecision: Equatable {
    /// Nothing changes (same mode, the read failed, a switch runs, or the facts do not allow a decision).
    case keep
    /// This Mac follows the server: the folder holds nothing to move, so only the registry changes.
    case adopt(StorageMode)
    /// The change was made on this Mac and the server did not hear (offline wizard): tell the server.
    case push(StorageMode)
    /// Another Mac moved the project and this Mac holds files: the person confirms the move in the switch window
    /// (kept as a request, nothing moves by itself).
    case askSwitch(StorageMode)
}

public enum StorageServerSync {
    // MARK: reading the server's answers

    public static func parseProject(_ d: Data) -> ServerProjectStorage? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let w = o["mode"] as? String, let mode = SX3Engine.mode(wire: w) else { return nil }
        let allowed = (o["allowed_modes"] as? [Any]).map { $0.compactMap { ($0 as? String).flatMap(SX3Engine.mode(wire:)) } }
        return ServerProjectStorage(mode: mode, allowedModes: allowed, graceEndsAt: (o["local_only_grace_ends_at"] as? String).flatMap(date),
                                    orgMode: (o["org_mode"] as? String).flatMap(SX3Engine.mode(wire:)),
                                    maySetOrgMode: (o["may_set_org_mode"] as? Bool) ?? false)
    }

    /// `GET /v1/me/storage`: nil when the answer names no known mode (the cached default stays).
    public static func parseAccountDefault(_ d: Data) -> StorageMode? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let w = o["default_mode"] as? String else { return nil }
        return SX3Engine.mode(wire: w)
    }

    public static func projectBody(_ m: StorageMode) -> Data { json(["mode": SX3Engine.wire(m)]) }
    /// PB-331: a person with `may_set_org_mode` sets the organization's mode with the same choice.
    public static func projectBody(_ m: StorageMode, orgMode: StorageMode) -> Data {
        json(["mode": SX3Engine.wire(m), "org_mode": SX3Engine.wire(orgMode)])
    }
    public static func accountBody(_ m: StorageMode) -> Data { json(["default_mode": SX3Engine.wire(m)]) }

    private static func json(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data() }

    private static func date(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: s)
    }

    /// The account default the Mac shows: the server's answer wins, the cache stays when the server said nothing.
    public static func accountDefault(server: StorageMode?, cached: StorageMode?) -> StorageMode? { server ?? cached }

    /// PB-285: the server's answer to `GET /v1/me/storage` may replace the cache only when nothing was chosen on this
    /// Mac while it was on its way (`asked` is the cache when the request left, `now` the cache when the answer came).
    public static func serverDefaultApplies(asked: StorageMode?, now: StorageMode?, dirty: Bool) -> Bool {
        !dirty && asked == now
    }

    /// PB-311: the cached account default counts only with the marker that a person chose it (a confirm in Settings >
    /// Storage or on the first-start screen) or that it came from the server (another Mac's choice). A value left by an
    /// earlier build, a preselected row or a flag flip has no marker and reads as nothing chosen (This Mac only).
    public static func trustedDefault(cached: StorageMode?, confirmed: Bool) -> StorageMode? { confirmed ? cached : nil }

    /// PB-311: what the start sends with `PUT /v1/me/storage`: only a default a person confirmed here that has not
    /// reached the server yet (`dirty`). Nothing for no cache, a cache without the marker, or a default already agreed.
    public static func defaultToPush(cached: StorageMode?, confirmed: Bool, dirty: Bool) -> StorageMode? {
        dirty ? trustedDefault(cached: cached, confirmed: confirmed) : nil
    }

    // MARK: the project mode

    /// Local mode `local`, the server's `server` and the mode the two last agreed on (`lastSynced`, the cache):
    /// - the server could not be read, or a switch of this project runs: keep;
    /// - they agree: keep;
    /// - a project made here in M2 or M3 that the server still has in M1 (`lastSynced` is M1, the new-project start): push
    ///   (never over another mode the server holds: another Mac may have chosen it);
    /// - the one silent case: this Mac says M1 with an empty folder and the server says M2 (nothing to build or remove);
    /// - every other difference is kept as a waiting request for the person to confirm in the switch window (M3 needs
    ///   its copy built, a move to M1 downloads, and a project from before this change has no agreement to compare with).
    /// PB-331: `orgMode` (the organization's mode, `org_mode`) wins over the member's `server` mode: it is the one compared,
    /// and nothing is pushed over it. Files on this Mac still move only after the person's choice (PB-311), and M1 is never
    /// adopted silently: an M2 folder is often empty because its calls were wiped after the upload.
    public static func decide(local: StorageMode, server: StorageMode?, orgMode: StorageMode? = nil, lastSynced: StorageMode?,
                              folderEmpty: Bool?, switchRunning: Bool) -> ModeSyncDecision {
        guard !switchRunning, let server else { return .keep }
        let target = orgMode ?? server
        guard target != local else { return .keep }
        if orgMode == nil, lastSynced == .local && local.onServer && server == .local { return .push(local) }
        if local == .local && target == .server && folderEmpty == true { return .adopt(.server) }
        return .askSwitch(target)
    }
}

// MARK: the mode picker rows

/// One row of the mode picker. A mode the organization forbids is still a row (disabled, with the reason and the days).
public struct StorageModeRow: Equatable {
    public var mode: StorageMode
    public var enabled: Bool
    /// The i18n key of the reason for a disabled row; nil for an enabled one.
    public var reasonKey: String?
    public var graceDays: Int?

    public init(mode: StorageMode, enabled: Bool, reasonKey: String? = nil, graceDays: Int? = nil) {
        self.mode = mode; self.enabled = enabled; self.reasonKey = reasonKey; self.graceDays = graceDays
    }
}

public enum StorageModeRows {
    public static let orgNoLocalKey = "storage.orgNoLocal.row"

    /// The rows in the order M1, M2, M3. `offered` is what the screen offers at all; a mode the policy forbids (M1)
    /// stays as a disabled row with the reason and the grace days, so the person sees why it is missing.
    public static func make(offered: [StorageMode], policy: OrgStoragePolicy?, graceDays: Int? = nil) -> [StorageModeRow] {
        StorageMode.allCases.compactMap { m in
            if let policy, !policy.allows(m) {
                return StorageModeRow(mode: m, enabled: false, reasonKey: orgNoLocalKey, graceDays: graceDays ?? policy.localGraceDays)
            }
            return offered.contains(m) ? StorageModeRow(mode: m, enabled: true, reasonKey: nil, graceDays: nil) : nil
        }
    }
}

public extension OrgNoLocalGrace {
    /// The state with the server's own end of the grace period (`local_only_grace_ends_at`) when it is given: the count
    /// is then the same on every Mac. Without it the local count (`since`) decides, as before.
    static func state(mode: StorageMode, policy: OrgStoragePolicy, serverGraceEnds: Date?, since: Date?, now: Date = Date(),
                      calendar: Calendar = Calendar(identifier: .gregorian)) -> OrgNoLocalGrace {
        guard mode == .local, !policy.allowLocalOnly else { return .none }
        guard let end = serverGraceEnds else { return state(mode: mode, policy: policy, since: since, now: now, calendar: calendar) }
        let left = calendar.dateComponents([.day], from: calendar.startOfDay(for: now), to: calendar.startOfDay(for: end)).day ?? 0
        return left > 0 ? .banner(daysLeft: left) : .mustChoose
    }
}
