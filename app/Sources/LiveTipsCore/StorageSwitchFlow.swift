import Foundation

// PB-122 app-T9 (SX3, spec 1A.3): the switch flows between storage modes. Pure model for CoreChecks: nothing here
// talks to the server, the engine or the disk. The engine (engine-T10 `sx3.switch`) moves the data and the host sets the
// mode; this file decides what is offered, what the confirmation says, what is refused, and how an engine answer reads.
//
// Rules this model keeps:
// - A refused switch changes nothing: the mode, the phase, the target and the plan stay as they were, no engine run is
//   handed out, and only the refusal text is set.
// - The mode is never guessed from the engine's status. The host reads it back after every run (in M2 or M3 > M1 the
//   flip comes before the server delete, so a `delete_pending` answer is already M1).
// - Refusals fail closed: an unknown organization policy or an unknown `pending` answer refuses the move to M1.

/// Which switch a move is (spec 1A.3). M1 > M2 and M1 > M3 are the migration of section 8 and use the migration screen
/// of app-T7 (`StorageMigrationScreen`); the other three are the engine's `to_copy`, `to_server` and `to_local`.
public enum StorageSwitchKind: String, Equatable, CaseIterable {
    case toServer = "m1_to_m2"
    case toCopy = "m1_to_m3"
    case copyFromServer = "m2_to_m3"
    case serverFromCopy = "m3_to_m2"
    case toLocal = "to_m1"

    public static func of(from: StorageMode, to: StorageMode) -> StorageSwitchKind? {
        switch (from, to) {
        case (.local, .server): return .toServer
        case (.local, .serverCopy): return .toCopy
        case (.server, .serverCopy): return .copyFromServer
        case (.serverCopy, .server): return .serverFromCopy
        case (.server, .local), (.serverCopy, .local): return .toLocal
        default: return nil
        }
    }

    /// The upload of section 8 (dry run, progress, pauses on the app-T7 screen).
    public var usesMigration: Bool { self == .toServer || self == .toCopy }

    public var target: StorageMode {
        switch self {
        case .toServer, .serverFromCopy: return .server
        case .toCopy, .copyFromServer: return .serverCopy
        case .toLocal: return .local
        }
    }
}

/// Whose project it is, as far as the M1 rule goes (spec 1A.2). `unknown`: an org project whose policy could not be read.
public enum StorageSwitchOrg: Equatable {
    case personal
    case org(OrgStoragePolicy)
    case unknown
}

/// What the host knows about the project before a switch.
public struct StorageSwitchFacts: Equatable {
    public var current: StorageMode
    /// Set when the project was moved to M1 on another Mac of the person (its name): this Mac holds nothing of it.
    public var keptOnMac: String?
    public var org: StorageSwitchOrg
    /// Names of the person's other Macs that still have `pending` files of the project. nil = the server did not answer.
    public var pendingElsewhere: [String]?
    /// Whether this Mac has `pending` files of the project. nil = not known.
    public var pendingHere: Bool?
    public var folder: CloudFolder.Verdict

    public init(current: StorageMode, keptOnMac: String? = nil, org: StorageSwitchOrg = .personal,
                pendingElsewhere: [String]? = [], pendingHere: Bool? = false, folder: CloudFolder.Verdict) {
        self.current = current; self.keptOnMac = keptOnMac; self.org = org
        self.pendingElsewhere = pendingElsewhere; self.pendingHere = pendingHere; self.folder = folder
    }
}

/// The engine's `SwitchPlan` reduced to plain values: what the switch moves, recordings included.
public struct StorageSwitchPlan: Equatable {
    public var count: Int
    public var bytes: Int64
    /// Recordings already gone by retention: they cannot come back (shown in the M1 confirmation).
    public var expired: [String]
    /// M3 > M2: copy files changed outside Pacenote, saved aside before they are removed.
    public var changed: [String]
    public var blockers: [String]
    public init(count: Int, bytes: Int64, expired: [String] = [], changed: [String] = [], blockers: [String] = []) {
        self.count = count; self.bytes = bytes; self.expired = expired; self.changed = changed; self.blockers = blockers
    }
}

/// Why a switch does not start. Every case leaves the project as it was.
public enum StorageSwitchRefusal: Equatable {
    case sameMode
    /// The project is kept in M1 on another Mac (its name); a switch is made there.
    case keptOnAnotherMac(String)
    case orgForbidsLocal
    /// Another Mac (its name, may be empty) still has `pending` files of the project.
    case otherMacPending(String)
    case pendingHere
    /// The organization policy or a `pending` answer is not known.
    case unknown
    /// No plan, or the plan could not be made (the server's object list was not read).
    case noPlan
    /// Another run of the engine holds the project.
    case busy
    /// Any other engine word (`already_m1`, `not_m2`, `not_m3`, `bad_mode`, a word this app does not know).
    case engine(String)

    /// The engine's refusal word (`SwitchResult.reason` with status `refused`, or status `busy`).
    public static func engine(_ word: String?, facts: StorageSwitchFacts) -> StorageSwitchRefusal {
        switch word ?? "" {
        case "org_forbids_m1": return .orgForbidsLocal
        case "other_mac_pending": return .otherMacPending(StorageSwitchFlow.firstName(facts.pendingElsewhere))
        case "pending_here": return .pendingHere
        case "pending_unknown", "org_policy_unknown": return .unknown
        case "busy": return .busy
        case "server_unreadable": return .noPlan
        case let w: return .engine(w)
        }
    }

    public var text: MigrationText {
        switch self {
        case .orgForbidsLocal: return MigrationText("storage.orgNoLocal")
        case .otherMacPending(let mac) where !mac.isEmpty: return MigrationText("storage.switch.refused.otherMac", ["mac": mac])
        case .keptOnAnotherMac(let mac) where !mac.isEmpty: return MigrationText("storage.otherMac", ["mac": mac])
        case .pendingHere: return MigrationText("storage.switch.refused.pendingHere")
        // PB-438: the engine refuses a move whose project folder is missing (an unmounted disk): it says so in words
        case .engine(let w) where w == "folder_missing" || w == "folder_unreadable": return MigrationText("storage.switch.refused.folder")
        default: return MigrationText("storage.switch.refused")
        }
    }
}

/// Where the flow is. A refusal never changes it.
public enum StorageSwitchPhase: Equatable {
    /// The targets are offered.
    case choosing
    /// The confirmation of `kind` is shown.
    case confirming(StorageSwitchKind)
    /// The engine runs `kind` (the host's job).
    case running(StorageSwitchKind)
    /// Stopped before the flip: the project is still in its old mode and nothing was deleted. `reason` is the engine word.
    case interrupted(StorageSwitchKind, reason: String)
    /// The flip happened, a later step is left (the server delete, a missing local file). The project is in its new mode.
    case finishing(StorageSwitchKind, reason: String)
    case done(StorageSwitchKind)
}

public struct StorageSwitchFlow: Equatable {
    public var project: String
    public var facts: StorageSwitchFacts
    /// The mode as the host reports it. Only `finish(...)` changes it, and only to what the host read back.
    public private(set) var mode: StorageMode
    public private(set) var phase: StorageSwitchPhase = .choosing
    public private(set) var target: StorageMode?
    public private(set) var plan: StorageSwitchPlan?
    /// The last refusal, for its text. Set by a refused choice, confirm, resume or engine answer; cleared by the next step.
    public private(set) var refusal: StorageSwitchRefusal?

    /// Engine reasons that mean a downloaded file did not match the server.
    public static let checksumReasons: Set<String> = ["verify_failed", "hmac_mismatch"]

    public init(project: String, facts: StorageSwitchFacts) {
        self.project = project; self.facts = facts; self.mode = facts.current
    }

    static func firstName(_ macs: [String]?) -> String {
        (macs ?? []).map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.first { !$0.isEmpty } ?? ""
    }

    /// "Kept on another Mac (Mike's MacBook Air)" for a project another Mac moved to M1; nil otherwise.
    public var keptElsewhere: MigrationText? {
        guard let mac = facts.keptOnMac?.trimmingCharacters(in: .whitespacesAndNewlines), !mac.isEmpty else { return nil }
        return MigrationText("storage.otherMac", ["mac": mac])
    }

    /// The modes this Mac offers: none for a project kept on another Mac, M1 only when the organization allows it.
    public var targets: [StorageMode] {
        guard facts.keptOnMac == nil else { return [] }
        return StorageMode.allCases.filter { m in
            guard m != mode else { return false }
            if m == .local, case .org(let p) = facts.org { return p.allows(.local) }
            return m != .local || facts.org != .unknown
        }
    }

    /// Why a switch of this project to `to` would not start now; nil when it may.
    public func refusal(to: StorageMode, plan: StorageSwitchPlan?) -> StorageSwitchRefusal? {
        refusal(to: to, plan: plan, needPlan: true)
    }

    /// `needPlan` false: a resume of a switch confirmed before (after a restart there is no plan in memory).
    private func refusal(to: StorageMode, plan: StorageSwitchPlan?, needPlan: Bool) -> StorageSwitchRefusal? {
        if let mac = facts.keptOnMac { return .keptOnAnotherMac(mac.trimmingCharacters(in: .whitespacesAndNewlines)) }
        guard let kind = StorageSwitchKind.of(from: mode, to: to) else { return .sameMode }
        if kind == .toLocal {
            switch facts.org {
            case .personal: break
            case .unknown: return .unknown
            case .org(let p): if !p.allows(.local) { return .orgForbidsLocal }
            }
            guard let elsewhere = facts.pendingElsewhere else { return .unknown }
            if !elsewhere.isEmpty { return .otherMacPending(Self.firstName(elsewhere)) }
            guard let here = facts.pendingHere else { return .unknown }
            if here { return .pendingHere }
        }
        // server alone to server with a copy: a call still waiting here would be left out of the copy (24.12)
        if kind == .copyFromServer, facts.pendingHere == true { return .pendingHere }
        if needPlan && !kind.usesMigration {      // the migration kinds use the app-T7 dry run instead of a plan
            guard let plan, plan.blockers.isEmpty else { return .noPlan }
        }
        return nil
    }

    /// The person picks a mode. Allowed: the confirmation is shown. Refused: nothing changes but the refusal text.
    @discardableResult
    public mutating func choose(_ to: StorageMode, plan: StorageSwitchPlan?) -> StorageSwitchRefusal? {
        guard phase == .choosing || isConfirming else { refusal = .busy; return .busy }
        if let why = refusal(to: to, plan: plan) { refusal = why; return why }
        refusal = nil
        target = to
        self.plan = plan
        phase = .confirming(StorageSwitchKind.of(from: mode, to: to)!)
        return nil
    }

    /// Back to the choice from the confirmation; nothing ran.
    public mutating func cancel() {
        guard isConfirming else { return }
        phase = .choosing; target = nil; plan = nil; refusal = nil
    }

    private var isConfirming: Bool { if case .confirming = phase { return true }; return false }

    public var kind: StorageSwitchKind? {
        switch phase {
        case .confirming(let k), .running(let k), .interrupted(let k, _), .finishing(let k, _), .done(let k): return k
        case .choosing: return nil
        }
    }

    /// The confirmation text of the shown switch (spec 1A.6). The migration kinds take theirs from the app-T7 screen.
    public var confirmation: MigrationText? {
        guard case .confirming(let k) = phase, let plan else { return nil }
        let size = StorageMigrationScreen.size(plan.bytes)
        switch k {
        case .copyFromServer: return MigrationText("storage.toCopyFromServer.m", ["size": size])
        case .serverFromCopy: return MigrationText("storage.toServerFromCopy.m")
        case .toLocal: return MigrationText("storage.toLocal.m", ["size": size, "n": "\(plan.expired.count)"])
        case .toServer, .toCopy: return nil
        }
    }

    /// M2 > M3 into a Google Drive or iCloud folder: the copy is shared with everyone who syncs it (said once, 1A.4).
    public var notice: MigrationText? {
        guard case .confirming(.copyFromServer) = phase, facts.folder.isSynced else { return nil }
        return MigrationText("storage.m3.syncedFolder")
    }

    /// The app-T7 migration screen for M1 > M2 or M1 > M3 while that switch is confirmed or runs.
    public func migrationScreen(dryRun: MigrationDryRun) -> StorageMigrationScreen? {
        guard let k = kind, k.usesMigration else { return nil }
        return StorageMigrationScreen(project: project, target: k.target, folder: facts.folder, dryRun: dryRun)
    }

    public var canConfirm: Bool {
        guard case .confirming(let k) = phase else { return false }
        return k.usesMigration || confirmation != nil
    }

    /// The person confirms. Returns the switch the host hands to the engine, or nil when it is refused (the facts are
    /// checked again: they may have changed while the dialog was open).
    public mutating func confirm() -> StorageSwitchKind? {
        guard case .confirming(let k) = phase else { return nil }
        if let why = refusal(to: k.target, plan: plan) { refusal = why; return nil }
        refusal = nil
        phase = .running(k)
        return k
    }

    /// Continue an interrupted or unfinished switch. Before the flip the facts are checked again; after it only the
    /// left step runs (the engine resumes it).
    public mutating func resume() -> StorageSwitchKind? {
        switch phase {
        case .interrupted(let k, _):
            if let why = refusal(to: k.target, plan: plan, needPlan: false) { refusal = why; return nil }
            refusal = nil; phase = .running(k); return k
        case .finishing(let k, _):
            refusal = nil; phase = .running(k); return k
        default: return nil
        }
    }

    /// After an app restart: the host found a switch of `kind` in the engine's saved state. `modeNow` is the mode it
    /// read. Already in the target mode: a step after the flip is left. Still in the old mode: interrupted before the
    /// flip. A mode that fits neither side of `kind` restores nothing (the flow starts at the choice).
    public static func restored(project: String, facts: StorageSwitchFacts, kind: StorageSwitchKind,
                                modeNow: StorageMode) -> StorageSwitchFlow {
        var f = StorageSwitchFlow(project: project, facts: facts)
        f.mode = modeNow
        if modeNow == kind.target {
            f.phase = .finishing(kind, reason: "restart")
        } else if StorageSwitchKind.of(from: modeNow, to: kind.target) == kind {
            f.phase = .interrupted(kind, reason: "restart")
        } else {
            return f
        }
        f.target = kind.target
        return f
    }

    /// The engine answered. `status` and `reason` are its `SwitchResult` words, `failed` the per-file reasons of its
    /// `failed` map (a hash mismatch shows only there); `modeNow` is the mode the host read back.
    public mutating func finish(status: String, reason: String?, failed: [String] = [], modeNow: StorageMode) {
        guard case .running(let k) = phase else { return }
        mode = modeNow
        let flipped = modeNow == k.target
        switch status {
        case "refused", "busy":
            let word = status == "busy" ? "busy" : reason
            if flipped {                          // a resume after the flip: the left step is still owed
                refusal = nil; phase = .finishing(k, reason: word ?? status)
            } else {                              // nothing flipped: back to where it was asked
                refusal = .engine(word, facts: facts)
                phase = .choosing; target = nil; plan = nil
            }
        case "done":
            refusal = nil
            phase = flipped ? .done(k) : .interrupted(k, reason: reason ?? "flip_failed")
        default:
            refusal = nil
            let why = failed.first { Self.checksumReasons.contains($0) } ?? reason ?? status
            phase = flipped ? .finishing(k, reason: why) : .interrupted(k, reason: why)
        }
    }

    /// What the screen says after a run, or the refusal. A step left after the flip has no text yet (app-i18n follow-up).
    public var message: MigrationText? {
        if let refusal { return refusal.text }
        guard case .interrupted(_, let why) = phase else { return nil }
        return MigrationText(Self.checksumReasons.contains(why) ? "storage.switch.checksumFailed" : "storage.switch.interrupted")
    }

    public var canContinue: Bool {
        switch phase {
        case .interrupted, .finishing: return true
        default: return false
        }
    }
}
