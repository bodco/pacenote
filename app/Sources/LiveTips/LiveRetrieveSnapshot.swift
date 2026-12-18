import Foundation
import LiveTipsCore

// PB-280 (SX3 F2): the environment the call's engine gets for the live fallback (`LiveRetrieveEnv`), made ahead of the
// start from what the app already holds in memory (the account, the server project id the preparation registered, the
// access token in hand); the start itself is synchronous and waits for nothing. `CallEngine` reads the last snapshot for the call's project when it launches the tips engine (the process that asks).
// A snapshot is used only while its token is valid; with none, or after it, the call runs on the local material.
// Nothing here is logged or written to a file.

final class LiveRetrieveSnapshot: @unchecked Sendable {
    static let shared = LiveRetrieveSnapshot()
    private let lock = NSLock()
    private var bySlug: [String: [String: String]] = [:]
    private func set(_ slug: String, _ e: [String: String]?) { lock.lock(); bySlug[slug] = e; lock.unlock() }

    /// Fills the snapshot for a project (no-op when the live fallback does not apply to it).
    @MainActor func refresh(slug: String?) {
        guard let slug, !slug.isEmpty else { return }
        Task { @MainActor in
            let (project, flagOn) = await Task.detached(priority: .utility) { () -> (Project?, Bool) in
                (ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == slug },
                 SX3Flag.on(AppConfig.load(from: AppPaths.config)))
            }.value
            guard ServerPrep.applies(project, flagOn: flagOn, duringCall: false), let p = project else { self.set(slug, nil); return }
            // only what is already in memory: the account read, the server project id (an organization link, or one a
            // preparation, an earlier call's upload or the call page registered since launch) and a token still valid.
            // No /v1/me, no registration, no token refresh at the call start: they reach file writes on the main thread
            // (PB-164). Anything missing: no snapshot, the call runs on the local material.
            let acct = PacenoteAccount.shared
            let org = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: acct.me)
            let sid = [p.orgProjectID, SX3ProjectIDs.shared.id(slug: p.slug) ?? ""]
                .map { $0.trimmingCharacters(in: .whitespaces) }.first { UUID(uuidString: $0) != nil }
            let tok = acct.accessInHand
            self.set(slug, LiveRetrieveEnv.make(project: p, flagOn: flagOn, base: acct.base, orgID: org,
                                                serverProjectID: sid, token: tok?.token, tokenExpires: tok?.expires,
                                                logDir: (AppPaths.support.path as NSString).appendingPathComponent("sx3")))
        }
    }

    /// The environment to add to the tips engine for this project, `[:]` when none is ready.
    func env(slug: String?) -> [String: String] {
        guard let slug else { return [:] }
        lock.lock(); defer { lock.unlock() }
        guard let e = bySlug[slug] else { return [:] }
        if let exp = e[LiveRetrieveEnv.expires].flatMap({ Double($0) }), Date(timeIntervalSince1970: exp) <= Date() { bySlug[slug] = nil; return [:] }
        return e
    }
}
