import Foundation
import LiveTipsCore

// PB-282 (SX3 F4): the server is the place that keeps the mode of a project (per account and project) and the account
// default; this Mac keeps a cache (projects.json, `pn.sx3.accountDefault`, `pn.sx3.modeSynced`). The decisions are
// pure (LiveTipsCore/StorageServerSync.swift, checked by CoreChecks); this file only reads and writes through
// PacenoteAccount.api and applies the decision. Nothing runs with the flag `sx3` off or signed out. A failed read or
// write changes nothing and is tried again at the next start.

@MainActor
enum StorageServerSyncService {
    /// slug -> the mode the server and this Mac last agreed on (the cache `decide` compares with).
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

    private static var synced: [String: String] {
        get { UserDefaults.standard.dictionary(forKey: syncedKey) as? [String: String] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: syncedKey) }
    }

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
    }

    private static func reconcile(_ p: Project) async {
        guard let id = try? await SX3Service.shared.serverProjectID(for: p),
              let (data, code) = try? await PacenoteAccount.shared.api("GET", serverPath(id)), code == 200,
              let s = StorageServerSync.parseProject(data) else { return }
        // read the registry again: the mode may have changed while the answer was on its way
        guard let now = SettingsWindow.model.registry.project(slug: p.slug) else { return }
        if s.graceEndsAt != nil, now.storageMode == .local { graceEnds[p.slug] = s.graceEndsAt } else { graceEnds[p.slug] = nil }
        let busy = StorageSwitchWindow.running == p.slug || StorageSwitchWindow.windows[p.slug] != nil
        let empty = StorageServerSync.decide(local: now.storageMode, server: s.mode, lastSynced: nil, folderEmpty: nil, switchRunning: busy) == .keep
            ? nil : await folderEmpty(now.root)
        let last = synced[p.slug].flatMap { StorageMode(rawValue: $0) }
        switch StorageServerSync.decide(local: now.storageMode, server: s.mode, lastSynced: last, folderEmpty: empty, switchRunning: busy) {
        case .keep:
            if !busy, s.mode == now.storageMode { remember(p.slug, s.mode) }
        case .adopt(let m):
            SettingsWindow.model.registry.update(slug: p.slug) { $0.storageMode = m }
            remember(p.slug, m)
            AppLog.app("sx3 mode sync: \(p.slug) follows the server to \(m.rawValue)")
            StorageSwitchWindow.tell(p.slug, mode: m)
            M3Host.shared.refresh(build: true)
        case .push(let m):
            await push(p, id: id, mode: m)
        case .askSwitch(let m):
            var all = UserDefaults.standard.dictionary(forKey: ProjectModeChoice.requestsKey) as? [String: String] ?? [:]
            all = ProjectModeChoice.requests(all, slug: p.slug, current: now.storageMode, chosen: m)
            UserDefaults.standard.set(all, forKey: ProjectModeChoice.requestsKey)
            AppLog.app("sx3 mode sync: \(p.slug) is \(m.rawValue) on the server, waits for the person to confirm the move")
        }
    }

    private static func knownSlug(_ slug: String) -> Bool { SettingsWindow.model.registry.project(slug: slug) != nil }

    private static func remember(_ slug: String, _ m: StorageMode) {
        var all = synced
        all[slug] = m.rawValue
        synced = all
    }

    private static func push(_ p: Project, id: String, mode m: StorageMode) async {
        let ok = ((try? await PacenoteAccount.shared.api("PUT", serverPath(id), body: StorageServerSync.projectBody(m)))?.1) == 200
        if ok { remember(p.slug, m) }
        AppLog.app("sx3 mode sync: \(p.slug) \(m.rawValue) \(ok ? "saved on the server" : "not saved, tried again at the next start")")
    }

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
