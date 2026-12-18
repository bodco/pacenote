import Foundation

// PB-122 app-T4 (SX3, spec 8.0, 1A.2, owner answer 10): the first-start screen, the wizard default and the grace banner.
// Pure model for CoreChecks. Nothing here talks to the server or writes a project: confirming returns a decision for
// app-T5a (account default, "Use this for all my projects") and app-T7 (the migration), and a project keeps its old mode
// until a migration has succeeded (1A.3). Nothing shows while the flag `sx3` is off.

/// Who is looking at the screen: someone who used Pacenote before the switch release, or a new account.
public enum StorageAudience: String, Equatable {
    case existing, newAccount

    /// Existing = finished the first-start steps before, or already has a project of their own on this Mac. The sample
    /// project is not counted (the first-start steps make it), so a new account stays new. Callers keep the first answer.
    public static func of(onboardedBefore: Bool, ownProjectCount: Int) -> StorageAudience {
        onboardedBefore || ownProjectCount > 0 ? .existing : .newAccount
    }

    /// The first answer wins: a stored name is kept, so finishing the first-start steps (which sets `onboardingDone`)
    /// never turns a new account into an existing user. Without a stored name the live facts decide.
    public static func resolve(stored: String?, onboardedBefore: Bool, ownProjectCount: Int) -> StorageAudience {
        stored.flatMap(StorageAudience.init(rawValue:)) ?? of(onboardedBefore: onboardedBefore, ownProjectCount: ownProjectCount)
    }

    /// What to store as the first answer, or nil to store nothing. With the flag off nothing is ever stored (breakdown
    /// 7.2 item 4: the app behaves as today), so someone who finishes the first-start steps before the switch reads as
    /// an existing user once the flag turns on. A stored answer is never replaced.
    public static func toStore(flagOn: Bool, stored: String?, onboardedBefore: Bool, ownProjectCount: Int) -> String? {
        guard flagOn, stored.flatMap(StorageAudience.init(rawValue:)) == nil else { return nil }
        return of(onboardedBefore: onboardedBefore, ownProjectCount: ownProjectCount).rawValue
    }
}

/// A project as the screen sees it: its slug, its mode, and whether its organization allows M1 (a personal project: yes).
public struct StorageFirstRunProject: Equatable {
    public var slug: String
    public var mode: StorageMode
    public var m1Allowed: Bool
    public init(slug: String, mode: StorageMode, m1Allowed: Bool = true) { self.slug = slug; self.mode = mode; self.m1Allowed = m1Allowed }
}

/// What the first-start screen decided, for the code that moves projects (app-T5a, app-T7). Not applied here.
public struct StorageFirstRunDecision: Equatable {
    /// The mode saved as the account default.
    public var defaultMode: StorageMode
    /// "Use this for all my projects" was ticked: these slugs are to move to `defaultMode` (never one already there).
    public var applyToAll: Bool
    public var moveSlugs: [String]
    /// Projects left as they are because their organization forbids M1 (only when M1 was chosen).
    public var skippedSlugs: [String]
}

/// The screen's state: preselected, changed by the person, answered only by Confirm. Closing leaves everything as it was.
/// All three modes are offered: the organization policy applies per project (1A.2), never to the whole account.
public struct StorageFirstRun: Equatable {
    public let audience: StorageAudience
    public private(set) var selected: StorageMode
    public var applyToAll = false
    public private(set) var decision: StorageFirstRunDecision?
    public var answered: Bool { decision != nil }

    public init(audience: StorageAudience) {
        self.audience = audience
        selected = StorageFirstRun.suggested(audience)
    }

    /// Answer 10: M3 for existing users (the closest to today), M2 for new accounts.
    public static func suggested(_ a: StorageAudience) -> StorageMode { a == .existing ? .serverCopy : .server }
    public var offered: [StorageMode] { StorageMode.allCases }
    public var suggestedMode: StorageMode { StorageFirstRun.suggested(audience) }

    public mutating func select(_ m: StorageMode) { selected = m }

    /// Confirm: the only way to answer. Only projects not already in the chosen mode are listed to move, and only when
    /// "all" is ticked; with M1 chosen, projects whose organization forbids M1 are skipped and named.
    public mutating func confirm(projects: [StorageFirstRunProject]) -> StorageFirstRunDecision {
        let todo = applyToAll ? projects.filter { $0.mode != selected } : []
        let skipped = todo.filter { selected == .local && !$0.m1Allowed }
        let d = StorageFirstRunDecision(defaultMode: selected, applyToAll: applyToAll,
                                        moveSlugs: todo.filter { p in !skipped.contains(p) }.map(\.slug), skippedSlugs: skipped.map(\.slug))
        decision = d
        return d
    }

    /// Close without confirming: no decision, nothing changes, the screen comes back at the next start (8.0).
    public mutating func close() { decision = nil }

    /// Whether the screen is due: the flag is on, the person is signed in and has not confirmed yet.
    public static func due(flagOn: Bool, signedIn: Bool, confirmedBefore: Bool) -> Bool { flagOn && signedIn && !confirmedBefore }

    /// The projects the screen lists and counts: the person's own ones (the sample project the first-start steps make
    /// is left out, so it never makes someone an existing user).
    /// `policyFor` is the policy of the project's organization (PB-282): M1 is not allowed for the projects it forbids.
    public static func own(_ projects: [Project], policyFor: (Project) -> OrgStoragePolicy = { _ in OrgStoragePolicy() }) -> [StorageFirstRunProject] {
        projects.filter { !$0.sample }.map { StorageFirstRunProject(slug: $0.slug, mode: $0.storageMode, m1Allowed: policyFor($0).allowLocalOnly) }
    }

    /// Whether the screen says that some of the listed projects cannot be kept on This Mac only.
    public static func showsOrgNote(_ projects: [StorageFirstRunProject]) -> Bool { projects.contains { !$0.m1Allowed } }
}

/// The mode the new project wizard preselects (1A.2): the account default, never M1 where the organization forbids it.
/// An account default not known yet reads as M1, as `AccountStorageDefault` does (nothing is uploaded on a guess).
public enum StorageWizardDefault {
    public static func mode(accountDefault: StorageMode?, policy: OrgStoragePolicy = OrgStoragePolicy()) -> StorageMode {
        let m = accountDefault ?? .local
        return policy.allows(m) ? m : .server
    }

    public static func offered(policy: OrgStoragePolicy) -> [StorageMode] { StorageMode.allCases.filter { policy.allows($0) } }
}

/// The banner on a project that is in M1 while its organization forbids M1 (1A.2). The grace period counts from the
/// day the server first reported the policy as forbidding (`since`, given by the caller): counting from "now" at each
/// start would never end it. After it, preparation asks for M2 or M3 first (`storage.orgNoLocal.ask`).
public enum OrgNoLocalGrace: Equatable {
    case none
    case banner(daysLeft: Int)
    case mustChoose

    public static func state(mode: StorageMode, policy: OrgStoragePolicy, since: Date?, now: Date = Date(),
                             calendar: Calendar = Calendar(identifier: .gregorian)) -> OrgNoLocalGrace {
        guard mode == .local, !policy.allowLocalOnly else { return .none }
        guard let since else { return .banner(daysLeft: policy.localGraceDays) }   // not told yet: the whole period is left
        let gone = calendar.dateComponents([.day], from: calendar.startOfDay(for: since), to: calendar.startOfDay(for: now)).day ?? 0
        let left = policy.localGraceDays - max(gone, 0)
        return left > 0 ? .banner(daysLeft: left) : .mustChoose
    }

    /// The `since` to keep for a project: the first day the policy was seen forbidding M1 while the project is in M1.
    /// A stored day is kept (so the period ends); nil when there is nothing to count (M1 allowed, or the project left M1),
    /// so a later ban starts a fresh period.
    public static func since(stored: Date?, mode: StorageMode, policy: OrgStoragePolicy, now: Date = Date()) -> Date? {
        guard mode == .local, !policy.allowLocalOnly else { return nil }
        return stored ?? now
    }
}
