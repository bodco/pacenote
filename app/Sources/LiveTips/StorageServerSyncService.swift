import Foundation
import LiveTipsCore

// PB-282 (SX3 F4): the server is the place that keeps the mode of a project (per account and project) and the account
// default; this Mac keeps a cache (projects.json, `pn.sx3.accountDefault`, `pn.sx3.modeSynced`). The decisions are
// pure (LiveTipsCore/StorageServerSync.swift, checked by CoreChecks); this file only reads and writes through
// PacenoteAccount.api and applies the decision. Nothing runs with the flag `sx3` off or signed out. A failed read or
// write changes nothing and is tried again at the next start. PB-331: the agreement and the waiting requests are kept per
// account and project (StorageModeScope; old keys go to the account signed in), the organization's `org_mode` wins over
// the member's mode, and the wait for a confirmation is logged once per change and shown in Settings > Storage.

@MainActor
enum StorageServerSyncService {
    /// account and slug -> the mode the server and this Mac last agreed on (the cache `decide` compares with).
    static let syncedKey = "pn.sx3.modeSynced"
    /// Set while the account default chosen on this Mac has not reached the server.
    static let defaultDirtyKey = "pn.sx3.accountDefaultDirty"
    /// Set once the account default on this Mac was agreed with the server (read from it or saved on it). PB-311: an
    /// unset key no longer sends the cache; only a confirmed, dirty default is sent (StorageServerSync.defaultToPush).
    static let defaultSyncedKey = "pn.sx3.accountDefaultSynced"
    private static var observer: NSObjectProtocol?
    /// The end of the grace period the server reports for a project in M1 whose organization forbids it (the banner).
    private(set) static var graceEnds: [String: Date] = [:]
    private static var running = false

    // MARK: the organization policy of a project (from the `/v1/me` the app already holds)

    static func orgID(for p: Project) -> String {
        PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: PacenoteAccount.shared.me)
    }

    static func policy(for p: Project) -> OrgStoragePolicy { policy(forOrg: orgID(for: p)) }

    static func policy(forOrg id: String) -> OrgStoragePolicy {
        PacenoteAccount.shared.me?.org(id)?.storagePolicy ?? OrgStoragePolicy()
    }

    /// Empty for a personal project.
    static func orgName(for p: Project) -> String {
        guard let o = PacenoteAccount.shared.me?.org(orgID(for: p)), !o.isPersonal else { return "" }
        return o.name
    }

    // MARK: the pass

    /// From the app start (after Home opens). Flag on, signed in, no call running, one pass at a time.
    static func start() {
        if observer == nil {
            // a switch that ended on this Mac (or an adopt below) is the new agreement with the server
            observer = NotificationCenter.default.addObserver(forName: StorageSwitchWindow.changed, object: nil, queue: .main) { n in
                guard let slug = n.userInfo?["slug"] as? String, let raw = n.userInfo?["mode"] as? String, let m = StorageMode(rawValue: raw) else { return }
                MainActor.assumeIsolated { if knownSlug(slug) { remember(slug, m) } }
            }
        }
        guard SX3Flag.on(SettingsWindow.model.config), PacenoteAccount.shared.signedIn, !CallEngine.shared.isRunning, !running else { return }
        running = true
        Task { @MainActor in
            await refreshAccountDefault()
            await reconcileProjects()
            running = false
        }
    }

    // MARK: the account default (GET and PUT /v1/me/storage)

    static func refreshAccountDefault() async {
        let d = UserDefaults.standard
        let confirmed = d.bool(forKey: StorageFirstRunWindow.defaultConfirmedKey)
        // PB-311: a cached default nobody chose (an earlier build, a preselected row, a flag flip) is dropped, never sent
        if !confirmed, StorageFirstRunWindow.cachedDefault != nil || d.bool(forKey: defaultDirtyKey) {
            d.removeObject(forKey: StorageFirstRunWindow.defaultKey)
            d.removeObject(forKey: defaultDirtyKey)
            d.removeObject(forKey: defaultSyncedKey)
            AppLog.app("sx3 account default: a cached default nobody confirmed was dropped, not sent")
        }
        if let m = StorageServerSync.defaultToPush(cached: StorageFirstRunWindow.cachedDefault, confirmed: confirmed, dirty: d.bool(forKey: defaultDirtyKey)) {
            await pushAccountDefault(m); return          // chosen here and not agreed yet: the server does not replace it
        }
        let asked = StorageFirstRunWindow.savedDefault
        guard let (data, code) = try? await PacenoteAccount.shared.api("GET", "/v1/me/storage"), code == 200 else { return }
        // a default chosen here while the answer was on its way wins: its own PUT is running or already done
        guard StorageServerSync.serverDefaultApplies(asked: asked, now: StorageFirstRunWindow.savedDefault, dirty: d.bool(forKey: defaultDirtyKey))
        else { return }
        // the server said nothing (no one chose yet): nothing to agree on, the cache stays as it is
        guard let m = StorageServerSync.parseAccountDefault(data) else { return }
        if m != StorageFirstRunWindow.savedDefault { d.set(m.rawValue, forKey: StorageFirstRunWindow.defaultKey) }
        d.set(true, forKey: StorageFirstRunWindow.defaultConfirmedKey)      // another Mac's choice counts as chosen
        d.set(true, forKey: defaultSyncedKey)
    }

    /// The default chosen on this Mac goes to the server; until it got there the choice stays marked, so the next read
    /// does not replace it. PB-311: never a value without the marker that a person chose it.
    static func pushAccountDefault(_ m: StorageMode) async {
        guard SX3Flag.on(SettingsWindow.model.config), PacenoteAccount.shared.signedIn,
              UserDefaults.standard.bool(forKey: StorageFirstRunWindow.defaultConfirmedKey) else { return }
        let d = UserDefaults.standard
        let ok = ((try? await PacenoteAccount.shared.api("PUT", "/v1/me/storage", body: StorageServerSync.accountBody(m)))?.1) == 200
        if ok { d.removeObject(forKey: defaultDirtyKey); d.set(true, forKey: defaultSyncedKey) } else { d.set(true, forKey: defaultDirtyKey) }
        AppLog.app("sx3 account default: \(m.rawValue) \(ok ? "saved on the server" : "not saved, kept for the next start")")
    }

    /// A choice made here: the cache is already written by the caller. The only place (with the server read above) that
    /// sets the confirmed marker (PB-311): the first-start Confirm and Settings > Storage call it.
    static func accountDefaultChosen(_ m: StorageMode) {
        UserDefaults.standard.set(true, forKey: StorageFirstRunWindow.defaultConfirmedKey)
        UserDefaults.standard.set(true, forKey: defaultDirtyKey)
        Task { @MainActor in await pushAccountDefault(m) }
    }

    // MARK: the project mode (GET and PUT /v1/projects/{id}/storage)

    /// PB-331: the account signed in now (the server answers per account). Empty before the session is known: then no pass
    /// runs and nothing is migrated.
    static var account: String {
        [PacenoteAccount.shared.session?.userID, PacenoteAccount.shared.me?.userID].compactMap { $0 }.first { !$0.isEmpty } ?? ""
    }

    /// The whole stored dictionary (keys per account and project, `StorageModeScope`).
    private static var syncedAll: [String: String] {
        get { UserDefaults.standard.dictionary(forKey: syncedKey) as? [String: String] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: syncedKey) }
    }

    private static var requestsAll: [String: String] {
        get { UserDefaults.standard.dictionary(forKey: ProjectModeChoice.requestsKey) as? [String: String] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: ProjectModeChoice.requestsKey) }
    }

    /// slug -> the mode this account and this Mac last agreed on.
    private static var synced: [String: String] { StorageModeScope.forAccount(StorageModeScope.migrate(syncedAll, account: account), account: account) }

    /// PB-331: slug -> the mode this account waits to move to. A request of another account is never shown to this one.
    static var requests: [String: String] { StorageModeScope.forAccount(StorageModeScope.migrate(requestsAll, account: account), account: account) }

    /// The project page's choice or the switch window's end (nil drops it), for this account only.
    static func setRequest(_ slug: String, _ m: StorageMode?) {
        let next = StorageModeScope.setting(requestsAll, account: account, slug: slug, m?.rawValue)
        if next != requestsAll { requestsAll = next }
    }

    /// PB-331: what the server said about the organization's mode of each project (slug, for this account), for the
    /// project page and for a person who may set it: their switch sets it for everyone.
    struct OrgModeInfo: Equatable { var mode: StorageMode?; var maySet: Bool }
    private(set) static var orgModes: [String: OrgModeInfo] = [:]
    private static var orgModesAccount = ""

    /// Only a project the server can know about: linked to an organization project, synced, in M2 or M3, or once agreed.
    private static func knownToServer(_ p: Project) -> Bool {
        !p.sample && !p.root.isEmpty && (p.serverSync || !p.orgProjectID.isEmpty || p.storageMode.onServer || synced[p.slug] != nil)
    }

    private static func serverPath(_ id: String) -> String {
        let safe = id.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-_"))) ?? id
        return "/v1/projects/\(safe)/storage"
    }

    static func reconcileProjects() async {
        for p in SettingsWindow.model.registry.projects where knownToServer(p) { await reconcile(p) }
        NotificationCenter.default.post(name: requestsChanged, object: nil)
    }

    /// Posted after a pass: Settings > Storage shows the requests of this account that wait for the person.
    static let requestsChanged = Notification.Name("PacenoteStorageModeRequestsChanged")

    private static func reconcile(_ p: Project) async {
        let acct = account
        guard !acct.isEmpty, let id = try? await SX3Service.shared.serverProjectID(for: p),
              let (data, code) = try? await PacenoteAccount.shared.api("GET", serverPath(id)), code == 200,
              let s = StorageServerSync.parseProject(data) else { return }
        // read the registry and the account again: the mode or the account may have changed while the answer was on its way
        guard acct == account, let now = SettingsWindow.model.registry.project(slug: p.slug) else { return }
        if orgModesAccount != acct { orgModes = [:]; orgModesAccount = acct }
        orgModes[p.slug] = OrgModeInfo(mode: s.orgMode, maySet: s.maySetOrgMode)
        if s.graceEndsAt != nil, now.storageMode == .local { graceEnds[p.slug] = s.graceEndsAt } else { graceEnds[p.slug] = nil }
        let busy = StorageSwitchWindow.running == p.slug || StorageSwitchWindow.windows[p.slug] != nil
        let empty = StorageServerSync.decide(local: now.storageMode, server: s.mode, orgMode: s.orgMode, lastSynced: nil, folderEmpty: nil,
                                             switchRunning: busy) == .keep ? nil : await folderEmpty(now.root)
        guard acct == account else { return }
        let r = StorageServerSync.pass(account: acct, slug: p.slug, local: now.storageMode, answer: s, folderEmpty: empty,
                                       switchRunning: busy, synced: syncedAll, requests: requestsAll)
        if r.synced != syncedAll { syncedAll = r.synced }
        if r.requests != requestsAll { requestsAll = r.requests }
        switch r.decision {
        case .keep:
            break
        case .adopt(let m):
            SettingsWindow.model.registry.update(slug: p.slug) { $0.storageMode = m }
            AppLog.app("sx3 mode sync: \(p.slug) follows the server to \(m.rawValue)")
            StorageSwitchWindow.tell(p.slug, mode: m)
            M3Host.shared.refresh(build: true)
        case .push(let m):
            await push(p, id: id, mode: m)
        case .askSwitch(let m):
            // PB-331: logged once per change of the request, not at every pass or sign-in
            if r.requestChanged {
                let whose = s.orgMode != nil ? "the organization" : "this account"
                AppLog.app("sx3 mode sync: \(p.slug) is \(m.rawValue) for \(whose) on the server, waits for the person to confirm the move")
            }
        }
    }

    private static func knownSlug(_ slug: String) -> Bool { SettingsWindow.model.registry.project(slug: slug) != nil }

    /// The agreement of this account for the project. Not before the account is known (nothing is keyed to nobody).
    private static func remember(_ slug: String, _ m: StorageMode) {
        let acct = account
        guard !acct.isEmpty else { return }
        let next = StorageModeScope.setting(syncedAll, account: acct, slug: slug, m.rawValue)
        if next != syncedAll { syncedAll = next }
    }

    private static func push(_ p: Project, id: String, mode m: StorageMode, orgMode: StorageMode? = nil) async {
        let body = orgMode.map { StorageServerSync.projectBody(m, orgMode: $0) } ?? StorageServerSync.projectBody(m)
        let ok = ((try? await PacenoteAccount.shared.api("PUT", serverPath(id), body: body))?.1) == 200
        if ok {
            remember(p.slug, m)
            if orgMode != nil { orgModes[p.slug] = OrgModeInfo(mode: orgMode, maySet: true) }
        }
        if orgMode == nil {
            AppLog.app("sx3 mode sync: \(p.slug) \(m.rawValue) \(ok ? "saved on the server" : "not saved, tried again at the next start")")
        } else {
            AppLog.app("sx3 mode sync: \(p.slug) \(m.rawValue) for the organization \(ok ? "saved on the server" : "not saved, choose it again to retry")")
        }
    }

    /// PB-331: a person with `may_set_org_mode` picked the mode the project already has: it becomes the organization's
    /// mode at once (no switch is needed, so `switchDone` never runs for it).
    static func setOrgMode(_ slug: String, _ m: StorageMode) {
        guard let info = orgModes[slug], info.maySet, info.mode != m, orgModesAccount == account,
              SX3Flag.on(SettingsWindow.model.config), PacenoteAccount.shared.signedIn,
              let p = SettingsWindow.model.registry.project(slug: slug), p.storageMode == m else { return }
        Task { @MainActor in
            guard let id = try? await SX3Service.shared.serverProjectID(for: p) else { return }
            await push(p, id: id, mode: m, orgMode: m)
        }
    }

    /// PB-331: a switch that ended done here, made by a person who may set the organization's mode, sets it for everyone
    /// (the same control as the member's own mode). Only for a project the server named with `may_set_org_mode`, and only
    /// after a done switch: a window closed at rest never changes the organization's mode.
    /// The first-start list ("Use this for all my projects") never calls it: that is the person's own default.
    static func switchDone(_ slug: String, _ m: StorageMode) { setOrgMode(slug, m) }

    /// The wizard made a project in M2 or M3: a new project starts as agreed in M1. The mode is read from the server first
    /// (`reconcile`) and sent only while the server still has M1, so it never overwrites a mode another Mac saved for the
    /// same project. A project in M1 is not registered on the server and is not remembered at all.
    static func projectCreated(_ p: Project) {
        guard SX3Flag.on(SettingsWindow.model.config), PacenoteAccount.shared.signedIn, p.storageMode.onServer else { return }
        remember(p.slug, .local)
        // like start(): nothing goes to the server while a call runs; the next start sends the mode (lastSynced is M1)
        guard !CallEngine.shared.isRunning else { return }
        Task { @MainActor in await reconcile(p) }
    }

    /// True when the folder holds no visible file (nothing to move); nil when it cannot be read.
    private static func folderEmpty(_ root: String) async -> Bool? {
        await Task.detached(priority: .utility) { () -> Bool? in
            let fm = FileManager.default
            guard fm.fileExists(atPath: root) else { return true }
            guard let items = try? fm.contentsOfDirectory(atPath: root) else { return nil }
            return !items.contains { !$0.hasPrefix(".") }
        }.value
    }
}
