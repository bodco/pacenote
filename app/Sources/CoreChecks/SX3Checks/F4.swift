import Foundation
import LiveTipsCore

// PB-282 (SX3 F4): the server keeps the project mode and the account default, the organization policy reaches the
// pickers and the banner. Pure checks over LiveTipsCore/StorageServerSync.swift plus source checks of the wiring.
func sx3CheckF4() async {
    sx3F4Wire()
    sx3F4Decide()
    sx3F4Rows()
    sx3F4Policy()
    sx3F4Sources()
}

private func f4Data(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }

func sx3F4Wire() {
    let p = StorageServerSync.parseProject(f4Data(["mode": "m3", "exclusions": [], "allowed_modes": ["m2", "m3"], "other_mac_pending": false,
                                                  "local_only_grace_ends_at": "2026-12-31T00:00:00Z"]))
    expect(p?.mode == .serverCopy && p?.allowedModes == [.server, .serverCopy] && p?.graceEndsAt != nil, "SX3 F4: the project storage answer is read with the wire names")
    expect(StorageServerSync.parseProject(f4Data(["mode": "cloud"])) == nil && StorageServerSync.parseProject(f4Data(["mode": "server"])) == nil
           && StorageServerSync.parseProject(Data("x".utf8)) == nil, "SX3 F4: an unknown or missing mode is not read as M1")
    expect(StorageServerSync.parseProject(f4Data(["mode": "m1"]))?.allowedModes == nil, "SX3 F4: no allowed_modes means not told")
    expect(StorageServerSync.parseAccountDefault(f4Data(["default_mode": "m2"])) == .server && StorageServerSync.parseAccountDefault(f4Data([:])) == nil,
           "SX3 F4: the account default is read from default_mode")
    expect(String(data: StorageServerSync.projectBody(.serverCopy), encoding: .utf8) == "{\"mode\":\"m3\"}"
           && String(data: StorageServerSync.accountBody(.local), encoding: .utf8) == "{\"default_mode\":\"m1\"}", "SX3 F4: the writes use the wire names")
    expect(StorageServerSync.accountDefault(server: .server, cached: .local) == .server && StorageServerSync.accountDefault(server: nil, cached: .local) == .local
           && StorageServerSync.accountDefault(server: nil, cached: nil) == nil, "SX3 F4: the server's default wins, the cache stays when it said nothing")
}

func sx3F4Decide() {
    typealias S = StorageServerSync
    // a second Mac: the server says M2, this Mac says M1, the agreed mode is M1 (the server changed)
    expect(S.decide(local: .local, server: .server, lastSynced: .local, folderEmpty: true, switchRunning: false) == .adopt(.server), "SX3 F4: an empty folder follows the server")
    expect(S.decide(local: .local, server: .server, lastSynced: nil, folderEmpty: true, switchRunning: false) == .adopt(.server), "SX3 F4: no agreement yet, an empty M1 folder follows an M2 server")
    // never silent: M3 needs its copy built, M1 downloads, an M2 project's folder is normally empty
    expect(S.decide(local: .local, server: .serverCopy, lastSynced: .local, folderEmpty: true, switchRunning: false) == .askSwitch(.serverCopy), "SX3 F4: M3 is never adopted silently")
    expect(S.decide(local: .server, server: .local, lastSynced: nil, folderEmpty: true, switchRunning: false) == .askSwitch(.local), "SX3 F4: a project from before this change is never flipped to M1 silently")
    expect(S.decide(local: .server, server: .local, lastSynced: .server, folderEmpty: true, switchRunning: false) == .askSwitch(.local), "SX3 F4: another Mac moving a project home asks even with an empty folder")
    // a switch made here and remembered, then another Mac changes the server: ask, never push over it
    expect(S.decide(local: .serverCopy, server: .server, lastSynced: .serverCopy, folderEmpty: false, switchRunning: false) == .askSwitch(.server), "SX3 F4: a change from another Mac after a switch here is not overwritten")
    expect(S.decide(local: .local, server: .serverCopy, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.serverCopy), "SX3 F4: a folder with files asks, nothing moves alone")
    expect(S.decide(local: .server, server: .local, lastSynced: .server, folderEmpty: nil, switchRunning: false) == .askSwitch(.local), "SX3 F4: an unknown folder asks")
    // the wizard made an M2 project and the server did not hear (offline): push
    expect(S.decide(local: .server, server: .local, lastSynced: .local, folderEmpty: false, switchRunning: false) == .push(.server), "SX3 F4: a new M2 or M3 project the server never heard of is pushed")
    expect(S.decide(local: .local, server: .server, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.server), "SX3 F4: an M1 project is never pushed")
    expect(S.decide(local: .server, server: .serverCopy, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.serverCopy),
           "SX3 F4: a new project never overwrites a mode another Mac saved on the server")
    // nothing to do
    expect(S.decide(local: .server, server: .server, lastSynced: .local, folderEmpty: true, switchRunning: false) == .keep, "SX3 F4: the same mode keeps")
    expect(S.decide(local: .local, server: nil, lastSynced: .local, folderEmpty: true, switchRunning: false) == .keep, "SX3 F4: a failed read changes nothing")
    expect(S.decide(local: .local, server: .server, lastSynced: .local, folderEmpty: true, switchRunning: true) == .keep, "SX3 F4: a running switch is never overruled")
}

func sx3F4Rows() {
    let forbid = OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 7])
    let rows = StorageModeRows.make(offered: StorageWizardDefault.offered(policy: forbid), policy: forbid)
    expect(rows.map(\.mode) == [.local, .server, .serverCopy], "SX3 F4: M1 stays in the list when the organization forbids it")
    expect(rows[0] == StorageModeRow(mode: .local, enabled: false, reasonKey: "storage.orgNoLocal.row", graceDays: 7) && rows[1].enabled && rows[2].enabled,
           "SX3 F4: M1 is disabled with the reason and the grace days, M2 and M3 stay on")
    expect(StorageModeRows.make(offered: StorageMode.allCases, policy: forbid, graceDays: 3)[0].graceDays == 3, "SX3 F4: the days left override the policy's period")
    let open = StorageModeRows.make(offered: StorageMode.allCases, policy: OrgStoragePolicy())
    expect(open.count == 3 && open.allSatisfy { $0.enabled && $0.reasonKey == nil }, "SX3 F4: an organization that allows M1 shows three enabled rows")
    expect(StorageModeRows.make(offered: StorageMode.allCases, policy: nil).allSatisfy(\.enabled), "SX3 F4: no policy, no restriction")
    // the first-start screen: M1 is skipped for the forbidding organization's projects and the screen says so
    let p1 = Project(name: "Orbit", slug: "orbit", root: "/p/orbit"), p2 = Project(name: "Home", slug: "home", root: "/p/home")
    let list = StorageFirstRun.own([p1, p2], policyFor: { $0.slug == "orbit" ? forbid : OrgStoragePolicy() })
    expect(list.map(\.m1Allowed) == [false, true] && StorageFirstRun.showsOrgNote(list) && !StorageFirstRun.showsOrgNote(StorageFirstRun.own([p2])),
           "SX3 F4: the first-start list carries the organization's M1 rule")
    var run = StorageFirstRun(audience: .existing)
    run.select(.local); run.applyToAll = true
    var moved = list
    moved[0].mode = .server; moved[1].mode = .server
    expect(run.confirm(projects: moved).skippedSlugs == ["orbit"], "SX3 F4: the first-start choice of M1 leaves the forbidding organization's project alone")
}

func sx3F4Policy() {
    let me = PacenoteServer.me(["user": ["id": "u1", "email": "mike@example.com", "name": "Mike"], "organizations": [
        ["id": "p1", "kind": "personal"],
        ["id": "acme", "kind": "team", "name": "Acme", "policy": ["allow_local_only": false, "org_local_grace_days": 7]]]])
    expect(me?.org("acme")?.storagePolicy.allowLocalOnly == false && me?.org("acme")?.storagePolicy.localGraceDays == 7
           && me?.org("p1")?.storagePolicy.allowLocalOnly == true, "SX3 F4: /v1/me carries the organization's M1 rule and grace days")
    // the banner: the server's end date gives the same count on every Mac, the local count is the fallback
    let cal = Calendar(identifier: .gregorian)
    let now = ISO8601DateFormatter().date(from: "2026-12-10T10:00:00Z") ?? Date()
    let policy = OrgStoragePolicy(["allow_local_only": false, "org_local_grace_days": 14])
    let end = cal.date(byAdding: .day, value: 5, to: now)
    expect(OrgNoLocalGrace.state(mode: .local, policy: policy, serverGraceEnds: end, since: nil, now: now) == .banner(daysLeft: 5), "SX3 F4: the banner counts to the server's end date")
    expect(OrgNoLocalGrace.state(mode: .local, policy: policy, serverGraceEnds: cal.date(byAdding: .day, value: -1, to: now), since: nil, now: now) == .mustChoose, "SX3 F4: after the end date the person must choose")
    expect(OrgNoLocalGrace.state(mode: .local, policy: policy, serverGraceEnds: nil, since: nil, now: now) == .banner(daysLeft: 14), "SX3 F4: without an end date the local count decides")
    expect(OrgNoLocalGrace.state(mode: .server, policy: policy, serverGraceEnds: end, since: nil, now: now) == .none
           && OrgNoLocalGrace.state(mode: .local, policy: OrgStoragePolicy(), serverGraceEnds: end, since: nil, now: now) == .none, "SX3 F4: no banner outside M1 or where M1 is allowed")
}

func sx3F4Sources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let svc = src("StorageServerSyncService.swift"), wiz = src("ProjectWizard.swift"), page = src("ProjectStoragePageView.swift")
    let first = src("StorageFirstRunView.swift"), pane = src("StorageSettingsPane.swift")
    expect(svc.contains("\"/v1/me/storage\"") && svc.contains("\"PUT\"") && svc.contains("/v1/projects/\\(safe)/storage") && svc.contains("StorageServerSync.decide("),
           "SX3 F4: the service reads and writes the account default and the project mode on the server")
    expect(first.contains("StorageServerSyncService.start()") && first.contains("accountDefaultChosen(dec.defaultMode)") && pane.contains("accountDefaultChosen("),
           "SX3 F4: the start, the first-start answer and Settings > Storage use the server")
    expect(wiz.contains("StorageServerSyncService.projectCreated(p)") && wiz.contains("acct.me?.defaultOrg)?.storagePolicy")
           && wiz.contains("policy: m.storagePolicy"), "SX3 F4: the new-project wizard takes the policy of the chosen organization and tells the server the mode")
    expect(page.contains("StorageServerSyncService.policy(for: p)") && page.contains("OrgNoLocalBanner(") && page.contains("policy: data.policy"),
           "SX3 F4: the project page gets the policy and shows the banner")
    expect(wiz.contains("didSet { if sx3 { fixModeForPolicy() } }") && wiz.contains(".onAppear { m.fixModeForPolicy() }"), "SX3 F4: the wizard re-checks the mode when the organization changes and when the storage step opens")
    expect(svc.contains("defaultSyncedKey") && !svc.contains("!d.bool(forKey: defaultSyncedKey)") && svc.contains("StorageServerSync.defaultToPush(")
           && svc.contains("StorageSwitchWindow.changed"), "SX3 F4: only a confirmed unsent default is sent first (PB-311), a switch here updates the agreement")
    expect(first.contains("policyFor: StorageServerSyncService.policy(for:)") && !first.contains("showOrgNoLocalNote"), "SX3 F4: the first-start list gets the policy per project")
    sx3F4OwnFiles(page: page, own: src("OwnFilesView.swift"), shots: src("SheetShotsProjectStorage.swift"))
    sx3F4Races(svc: svc)
    sx3F4NoAutoDefault(svc: svc, first: first, pane: pane)
}

/// PB-311 (bug): with SX3 on and no default a person chose, the start sent a cached value (left by an earlier build or a
/// flag flip) with PUT /v1/me/storage. Only a confirmed choice is sent; a cache without the marker reads as M1.
func sx3F4NoAutoDefault(svc: String, first: String, pane: String) {
    typealias S = StorageServerSync
    // nothing chosen: zero PUTs, the default reads as This Mac only
    expect(S.defaultToPush(cached: nil, confirmed: false, dirty: false) == nil, "PB-311: no cached default, nothing is sent")
    expect(S.defaultToPush(cached: .serverCopy, confirmed: false, dirty: false) == nil, "PB-311: a stale cached default (never synced) is not sent")
    expect(S.defaultToPush(cached: .serverCopy, confirmed: false, dirty: true) == nil, "PB-311: a stale cached default marked dirty by a failed send is not sent")
    expect(S.trustedDefault(cached: .serverCopy, confirmed: false) == nil
           && StorageWizardDefault.mode(accountDefault: S.trustedDefault(cached: .serverCopy, confirmed: false)) == .local,
           "PB-311: a cached default nobody confirmed reads as This Mac only")
    // a confirmed choice is still sent once, and only until it reached the server
    expect(S.defaultToPush(cached: .serverCopy, confirmed: true, dirty: true) == .serverCopy, "PB-311: a confirmed choice not yet on the server is sent")
    expect(S.defaultToPush(cached: .server, confirmed: true, dirty: false) == nil, "PB-311: a confirmed choice already on the server is not sent again")
    expect(S.trustedDefault(cached: .server, confirmed: true) == .server, "PB-311: a confirmed or server-given default is kept")
    // wiring: the marker is set only by a choice (accountDefaultChosen) or the server's answer, the start drops an
    // unconfirmed cache, the push refuses a value without the marker, the screens read the gated default
    let refresh = svc.components(separatedBy: "static func refreshAccountDefault()").last?.components(separatedBy: "static func pushAccountDefault(").first ?? ""
    let push = svc.components(separatedBy: "static func pushAccountDefault(").last?.components(separatedBy: "static func accountDefaultChosen(").first ?? ""
    let chosen = svc.components(separatedBy: "static func accountDefaultChosen(").last?.components(separatedBy: "// MARK:").first ?? ""
    expect(refresh.contains("if !confirmed, StorageFirstRunWindow.cachedDefault != nil") && refresh.contains("d.removeObject(forKey: StorageFirstRunWindow.defaultKey)")
           && refresh.contains("StorageServerSync.defaultToPush(cached: StorageFirstRunWindow.cachedDefault, confirmed: confirmed"),
           "PB-311: the start drops an unconfirmed cache and sends only what defaultToPush allows")
    expect(refresh.components(separatedBy: "pushAccountDefault(").count == 2, "PB-311: the start has a single route to the PUT")
    expect(push.contains("UserDefaults.standard.bool(forKey: StorageFirstRunWindow.defaultConfirmedKey) else { return }"), "PB-311: the PUT refuses a default without the marker")
    expect(chosen.contains("set(true, forKey: StorageFirstRunWindow.defaultConfirmedKey)"), "PB-311: a choice made here sets the marker")
    expect(svc.components(separatedBy: "set(true, forKey: StorageFirstRunWindow.defaultConfirmedKey)").count == 3
           && !first.contains("set(true, forKey: defaultConfirmedKey)") && !pane.contains("defaultConfirmedKey"),
           "PB-311: only a choice and the server's answer set the marker")
    expect(svc.components(separatedBy: "pushAccountDefault(").count == 4, "PB-311: pushAccountDefault is called only from the start and from a choice")
    expect(first.contains("StorageServerSync.trustedDefault(cached: cachedDefault, confirmed: UserDefaults.standard.bool(forKey: defaultConfirmedKey))"),
           "PB-311: the saved default the wizard, Settings and the move list read is gated on the marker")
}

/// PB-285 fix round 2: a default chosen here while the GET was on its way is not replaced by the server's answer, and a
/// project made during a call is not sent to the server until the next start.
func sx3F4Races(svc: String) {
    expect(StorageServerSync.serverDefaultApplies(asked: .local, now: .local, dirty: false), "SX3 F4: nothing chosen meanwhile, the server's default applies")
    expect(!StorageServerSync.serverDefaultApplies(asked: .local, now: .server, dirty: false), "SX3 F4: a default chosen during the GET (already saved) wins")
    expect(!StorageServerSync.serverDefaultApplies(asked: .local, now: .local, dirty: true), "SX3 F4: a default still being saved wins")
    expect(!StorageServerSync.serverDefaultApplies(asked: nil, now: .serverCopy, dirty: false), "SX3 F4: a first choice made during the GET wins")
    expect(svc.contains("StorageServerSync.serverDefaultApplies(asked: asked, now: StorageFirstRunWindow.savedDefault"),
           "SX3 F4: the account default read uses the race check")
    let created = svc.components(separatedBy: "static func projectCreated(").last ?? ""
    expect(created.contains("remember(p.slug, .local)") && created.contains("guard !CallEngine.shared.isRunning else { return }"),
           "SX3 F4: a project made during a call is remembered as M1 and sent at the next start, not during the call")
}

/// PB-285 fix round 1: "Removed from your folder, still on the server" was a view nobody opened. The page of an M3
/// project now carries the copy row (with the count of removed own files) and opens the copy page from it.
func sx3F4OwnFiles(page: String, own: String, shots: String) {
    expect(ProjectModeChoice.showsCopy(mode: .serverCopy) && !ProjectModeChoice.showsCopy(mode: .server) && !ProjectModeChoice.showsCopy(mode: .local),
           "SX3 F4: only a project already in M3 has the copy row")
    expect(ProjectModeChoice.removedLine(count: 0) == nil, "SX3 F4: no removed own files, no line")
    let line = ProjectModeChoice.removedLine(count: 2)
    expect(line?.key == "storage.ownRemoved.waiting" && line?.args == ["n": "2"], "SX3 F4: the removed own files are counted on the page")
    // the copy row texts in en and uk (the repo root is above app/Sources/CoreChecks/SX3Checks)
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    for lang in ["en", "uk"] {
        let f = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        let o = ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: f)) ?? Data())) as? [String: Any]) ?? [:]
        expect((o["storage.ownRemoved.waiting"] as? String)?.contains("{n}") == true && !((o["storage.copy.open"] as? String) ?? "").isEmpty,
               "SX3 F4: the copy row texts are in \(lang).json")
    }
    // the live wiring: the page holds M3Host's model and its button opens the copy window; the window is rebuilt per show
    expect(page.contains("OwnFilesWindow.show(slug: data.slug, name: data.name)") && page.contains("M3Host.shared.model(slug: slug)")
           && page.contains("ProjectCopyRow(model: copy)") && page.contains("data.copy = Self.copyModel(slug: data.slug, mode: m)"),
           "SX3 F4: the project's Storage page opens the own-files window of an M3 project")
    expect(own.contains("w.contentViewController = host"), "SX3 F4: a reopened own-files window shows the current model")
    expect(shots.contains("storage-project-copy-removed"), "SX3 F4: the appshots draw the page with removed own files")
}
