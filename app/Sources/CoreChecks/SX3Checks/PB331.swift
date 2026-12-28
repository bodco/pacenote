import Foundation
import LiveTipsCore

// PB-331 (bug): organization projects read "local on the server" after a switch of accounts and waited for a confirmation
// at every sign-in. The agreed mode and the open requests were kept per Mac and per slug while the server answers per
// account. Now they are kept per account and project, the organization's `org_mode` wins, the wait is logged once per
// change and shown in Settings > Storage, and a failed move names its step.

func sx3CheckPB331() async {
    pb331Wire()
    pb331Scope()
    pb331TwoAccounts()
    pb331NoOrgMode()
    pb331Decide()
    pb331Failure()
    pb331Rows()
    pb331Sources()
}

private func pbData(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }

private func answer(_ mode: String, org: Any? = nil, maySet: Bool? = nil) -> ServerProjectStorage? {
    var o: [String: Any] = ["mode": mode]
    if let org { o["org_mode"] = org }
    if let maySet { o["may_set_org_mode"] = maySet }
    return StorageServerSync.parseProject(pbData(o))
}

func pb331Wire() {
    expect(answer("m1", org: "m3", maySet: true)?.orgMode == .serverCopy && answer("m1", org: "m3", maySet: true)?.maySetOrgMode == true,
           "PB-331: org_mode and may_set_org_mode are read")
    expect(answer("m1")?.orgMode == nil && answer("m1")?.maySetOrgMode == false, "PB-331: a missing org_mode is null, may_set_org_mode false")
    expect(answer("m1", org: NSNull())?.orgMode == nil && answer("m2", org: "cloud")?.orgMode == nil && answer("m2", org: "cloud")?.mode == .server,
           "PB-331: a null or unknown org_mode is not set and keeps the member's mode readable")
    expect(answer("m1", org: "m2")?.effectiveMode == .server && answer("m3")?.effectiveMode == .serverCopy, "PB-331: org_mode wins over the member's mode")
    expect(String(data: StorageServerSync.projectBody(.serverCopy, orgMode: .serverCopy), encoding: .utf8) == "{\"mode\":\"m3\",\"org_mode\":\"m3\"}",
           "PB-331: a person who may set it sends org_mode with the same PUT")
}

func pb331Scope() {
    typealias K = StorageModeScope
    let old = ["orbit": "server_copy", "home": "local"]
    let moved = K.migrate(old, account: "u-a")
    expect(moved == ["u-a|orbit": "server_copy", "u-a|home": "local"], "PB-331: old keys move to the account signed in, nothing is lost (\(moved))")
    expect(K.migrate(moved, account: "u-b") == moved, "PB-331: a second account takes nothing of the first one's")
    expect(K.migrate(["orbit": "local", "u-a|orbit": "server"], account: "u-a") == ["u-a|orbit": "server"], "PB-331: an entry of the account wins over an old key")
    expect(K.migrate(old, account: "") == old, "PB-331: no account known, nothing is migrated")
    let both = ["u-a|orbit": "server_copy", "u-b|orbit": "local"]
    expect(K.forAccount(both, account: "u-a") == ["orbit": "server_copy"] && K.forAccount(both, account: "u-b") == ["orbit": "local"]
           && K.forAccount(both, account: "u-c").isEmpty, "PB-331: each account reads only its own entries")
    expect(K.setting(both, account: "u-b", slug: "orbit", nil) == ["u-a|orbit": "server_copy"], "PB-331: clearing one account's entry keeps the other's")
    // the requests: one account's request is never shown to another
    let req = K.setting([:], account: "u-b", slug: "orbit", "local")
    expect(ProjectModeChoice.pending(K.forAccount(req, account: "u-a"), slug: "orbit", current: .serverCopy) == nil
           && ProjectModeChoice.pending(K.forAccount(req, account: "u-b"), slug: "orbit", current: .serverCopy) == .local,
           "PB-331: a request of another account is never shown to this one")
}

/// Acceptance 4: two accounts, one organization project, three switches of accounts: the mode stays and no log line
/// repeats without a change.
func pb331TwoAccounts() {
    typealias S = StorageServerSync
    // the old build left the first account's agreement under the slug alone
    var synced: [String: String] = ["orbit": "server_copy"], requests: [String: String] = [:]
    var local = StorageMode.serverCopy
    // the organization set M3; the second account's own row is M1 (the default)
    let answers: [String: ServerProjectStorage] = [
        "u-a": ServerProjectStorage(mode: .serverCopy, orgMode: .serverCopy, maySetOrgMode: true),
        "u-b": ServerProjectStorage(mode: .local, orgMode: .serverCopy)]
    var logs = 0, decisions: [ModeSyncDecision] = []
    for account in ["u-a", "u-b", "u-a", "u-b"] {          // the first sign-in and three switches
        for _ in 0..<2 {                                     // two passes per sign-in (the start and Settings)
            let r = S.pass(account: account, slug: "orbit", local: local, answer: answers[account]!, folderEmpty: false,
                           switchRunning: false, synced: synced, requests: requests)
            synced = r.synced; requests = r.requests; decisions.append(r.decision)
            if r.requestChanged { logs += 1 }
            if case .adopt(let m) = r.decision { local = m }
        }
    }
    expect(decisions.allSatisfy { $0 == .keep } && local == .serverCopy, "PB-331: the organization's mode holds for both accounts over three switches (\(decisions))")
    expect(logs == 0 && requests.isEmpty, "PB-331: no request and no log line for a member when the organization set the mode")
    expect(synced == ["u-a|orbit": "server_copy", "u-b|orbit": "server_copy"], "PB-331: each account keeps its own agreement (\(synced))")
}

/// Without org_mode the second account's own M1 asks once, its own request; it is not repeated and not shown to the first.
func pb331NoOrgMode() {
    typealias S = StorageServerSync
    var synced: [String: String] = ["orbit": "server_copy"], requests: [String: String] = [:]
    let answers: [String: ServerProjectStorage] = ["u-a": ServerProjectStorage(mode: .serverCopy), "u-b": ServerProjectStorage(mode: .local)]
    var logs: [String] = []
    for account in ["u-a", "u-b", "u-a", "u-b", "u-a", "u-b"] {
        let r = S.pass(account: account, slug: "orbit", local: .serverCopy, answer: answers[account]!, folderEmpty: false,
                       switchRunning: false, synced: synced, requests: requests)
        synced = r.synced; requests = r.requests
        if r.requestChanged { logs.append(account) }
        if account == "u-a" {
            expect(r.decision == .keep && StorageModeScope.forAccount(requests, account: "u-a").isEmpty,
                   "PB-331: the first account agrees and sees no request after a switch back")
        } else {
            expect(r.decision == .askSwitch(.local), "PB-331: the second account's own M1 waits for that person's choice")
        }
    }
    expect(logs == ["u-b"], "PB-331: the wait is logged once, not at every sign-in (\(logs))")
    expect(StorageModeScope.forAccount(requests, account: "u-b") == ["orbit": "local"], "PB-331: the request is kept for its account only")
}

func pb331Decide() {
    typealias S = StorageServerSync
    // PB-311 holds: files on this Mac move only after the person's choice, whoever set the mode
    expect(S.decide(local: .local, server: .local, orgMode: .serverCopy, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.serverCopy),
           "PB-331: an organization M3 over a folder with files asks, nothing moves alone")
    expect(S.decide(local: .local, server: .local, orgMode: .server, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.server),
           "PB-331: an organization M2 over a folder with files asks")
    expect(S.decide(local: .local, server: .local, orgMode: .server, lastSynced: nil, folderEmpty: true, switchRunning: false) == .adopt(.server),
           "PB-331: an empty M1 folder follows the organization's M2 (new calls follow it)")
    // acceptance 5: an M2 folder is empty after its calls were wiped; M1 is never adopted silently
    expect(S.decide(local: .server, server: .server, orgMode: .local, lastSynced: .server, folderEmpty: true, switchRunning: false) == .askSwitch(.local),
           "PB-331: an organization M1 never flips an emptied M2 project silently (wiped calls stay reachable)")
    expect(S.decide(local: .server, server: .local, lastSynced: .server, folderEmpty: true, switchRunning: false) == .askSwitch(.local),
           "PB-331: a member's M1 never flips an emptied M2 project silently")
    // nothing is pushed over the organization's mode
    expect(S.decide(local: .server, server: .local, orgMode: .serverCopy, lastSynced: .local, folderEmpty: false, switchRunning: false) == .askSwitch(.serverCopy),
           "PB-331: a new project is not pushed over the organization's mode")
    expect(S.decide(local: .serverCopy, server: .local, orgMode: .serverCopy, lastSynced: nil, folderEmpty: false, switchRunning: false) == .keep,
           "PB-331: the organization's mode met here keeps, whatever the member's row says")
    expect(S.decide(local: .local, server: .serverCopy, orgMode: .serverCopy, lastSynced: nil, folderEmpty: false, switchRunning: true) == .keep,
           "PB-331: a running switch is never overruled")
    // an adopt is remembered for the account and drops its request
    let r = S.pass(account: "u-a", slug: "orbit", local: .local, answer: ServerProjectStorage(mode: .local, orgMode: .server), folderEmpty: true,
                   switchRunning: false, synced: [:], requests: ["u-a|orbit": "server"])
    expect(r.decision == .adopt(.server) && r.synced == ["u-a|orbit": "server"] && r.requests.isEmpty, "PB-331: an adopt is agreed and its request dropped")
    // a push is remembered only after the server took it (the caller's)
    let p = S.pass(account: "u-a", slug: "orbit", local: .server, answer: ServerProjectStorage(mode: .local), folderEmpty: false,
                   switchRunning: false, synced: ["u-a|orbit": "local"], requests: [:])
    expect(p.decision == .push(.server) && p.synced == ["u-a|orbit": "local"], "PB-331: a push changes the agreement only after the PUT")
}

func pb331Failure() {
    typealias F = StorageSwitchFailure
    expect(F.step(for: "incomplete") == "upload" && F.step(for: "needs_fetch") == "fetch" && F.step(for: "download_failed") == "download"
           && F.step(for: "mode_not_set") == "mode" && F.step(for: "exited") == "worker" && F.step(for: "offline") == "offline"
           && F.step(for: "graph_not_restored") == "memory" && F.step(for: "kept_files") == "files" && F.step(for: "not_verified") == "verify"
           && F.step(for: nil) == "other" && F.step(for: "something_new") == "other" && F.step(for: "local_file_missing") == "other", "PB-331: a failed end names its step")
    expect(F.step(for: "calls_not_synced") == "calls" && F.step(for: "files_not_uploaded") == "upload" && F.step(for: "files_not_fetched") == "fetch"
           && F.step(for: "folder_missing") == "folder" && F.step(for: "folder_unreadable") == "folder", "PB-438: the engine's new reasons name their step")
    // PB-438: a move that ended has a done title and a done line with the count, never "Check before moving"
    var moved = StorageMigrationScreen(project: "Orbit", target: .server, folder: .notSynced,
                                       dryRun: MigrationDryRun(files: 12, bytes: 1_000, recordingBytes: 0, excluded: [], removeFiles: 0, removeBytes: 0))
    expect(moved.title.key == "storage.migrate.dryRun.title" && moved.doneLine == nil, "PB-438: before the move the check title, no done line")
    moved.phase = .done
    expect(moved.title.key == "storage.migrate.doneTitle" && moved.doneLine == MigrationText("storage.migrate.done", ["n": "12"]),
           "PB-438: the ended move says done with the number of files")
    let at = Date(timeIntervalSince1970: 1_766_400_000)
    let f = F(target: .serverCopy, kind: StorageSwitchKind.toCopy.rawValue, reason: "incomplete", at: at)
    expect(f.step == "upload" && f.textKey == "storage.failed.step.upload", "PB-331: the step and its text key")
    let stored = F.setting([:], slug: "orbit", f)
    expect(F.decode(stored)["orbit"] == f && F.decode(F.setting(stored, slug: "orbit", nil)).isEmpty && F.decode(["orbit": "x"]).isEmpty,
           "PB-331: a failure is stored per project and cleared by a done move")
    // every step has its text in en and uk
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    for lang in ["en", "uk"] {
        let file = repo.appendingPathComponent("app/Resources/i18n/\(lang).json")
        let o = ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: file)) ?? Data())) as? [String: Any]) ?? [:]
        let keys = F.steps.map { "storage.failed.step.\($0)" } + ["storage.failed.line", "storage.failed.retry", "storage.wait.title", "storage.wait.line",
                                                                   "storage.wait.review", "storage.org.setsForAll", "storage.org.keeps",
                                                                   "storage.migrate.doneTitle"]
        let missing = keys.filter { ((o[$0] as? String) ?? "").isEmpty }
        expect(missing.isEmpty, "PB-331: the texts are in \(lang).json (missing \(missing))")
        // PB-438: the line names the step in words; the engine's code is never shown
        expect(!((o["storage.failed.line"] as? String) ?? "").contains("{code}") && ((o["storage.failed.line"] as? String) ?? "").contains("{step}"),
               "PB-438: the failure line in \(lang) shows the step in words, never the code")
        expect(!keys.contains { ((o[$0] as? String) ?? "").contains("\u{2014}") }, "PB-331: no em dash in \(lang)")
        // PB-438: the stop's words with counts, and one sentence per place that names the button really there
        let why = ["calls", "upload", "fetch", "folder_missing", "folder_unreadable", "other"].map { "storage.migrate.why.\($0)" }
        let words = why + ["storage.migrate.keptHere", "storage.migrate.then", "storage.failed.then", "storage.switch.refused.folder"]
        let s = { (k: String) in (o[k] as? String) ?? "" }
        expect(words.allSatisfy { !s($0).isEmpty && !s($0).contains("\u{2014}") }, "PB-438: the stop's words are in \(lang).json")
        expect(s("storage.migrate.why.calls").contains("{n}") && s("storage.migrate.why.calls").contains("{calls}")
               && ["upload", "fetch"].allSatisfy { s("storage.migrate.why.\($0)").contains("{n}") } && s("storage.migrate.keptHere").contains("{n}"),
               "PB-438: the stop's words in \(lang) carry their counts")
        let cont = s("common.continue"), retry = s("storage.failed.retry")
        expect(s("storage.migrate.then").contains(cont) && s("storage.failed.then").contains(retry) && !s("storage.migrate.then").contains(retry),
               "PB-438: the window's sentence names Continue, the Settings line's names Try again (\(lang))")
        expect((why + F.steps.map { "storage.failed.step.\($0)" }).allSatisfy { !s($0).contains(cont) && !s($0).contains(retry) },
               "PB-438: the causes in \(lang) name no button, the place adds its own")
    }
    pb438Words()
}

/// PB-438: a stopped move's counts reach the window and the Settings line: parsed from the engine's `state`, kept (counts
/// only, never a call name) in the stored failure, and said in words for each cause; old rows still read.
func pb438Words() {
    typealias F = StorageSwitchFailure
    let line = #"{"event":"state","id":"m1","state":"failed","reason":"calls_not_synced","calls":["Weekly sync","Kickoff"],"call_files":3,"upload":2,"fetch":1,"kept_here":4}"#
    guard case .state(let st, let rs, let rep)? = SX3Engine.event(Data(line.utf8)), st == "failed", rs == "calls_not_synced" else {
        expect(false, "PB-438: a stopped move's state line parses"); return
    }
    expect(rep.calls == ["Weekly sync", "Kickoff"] && rep.callCount == 2 && rep.callFiles == 3 && rep.upload == 2 && rep.fetch == 1 && rep.keptHere == 4,
           "PB-438: the state line's counts are read")
    expect(SX3Engine.event(Data(#"{"event":"state","state":"done"}"#.utf8)) == .state("done", reason: nil), "PB-438: a state line without counts is as before")
    let w = F.why(reason: "calls_not_synced", report: rep)
    expect(w == [MigrationText("storage.migrate.why.calls", ["n": "2", "calls": " (Weekly sync, Kickoff)"]),
                 MigrationText("storage.migrate.why.fetch", ["n": "1"]), MigrationText("storage.migrate.why.upload", ["n": "2"])],
           "PB-438: each cause with its count, the calls named: \(w)")
    expect(F.why(reason: "folder_missing", report: rep) == [MigrationText("storage.migrate.why.folder_missing")]
           && F.why(reason: "folder_unreadable", report: nil) == [MigrationText("storage.migrate.why.folder_unreadable")],
           "PB-438: a missing or unreadable folder is said first and alone")
    expect(F.why(reason: "exited", report: SX3Engine.StopReport()) == [MigrationText("storage.failed.step.worker")]
           && F.why(reason: "incomplete", report: nil) == [MigrationText("storage.failed.step.upload")],
           "PB-438: with no counts the step's words, never the code")
    expect(F.keptHere(rep) == MigrationText("storage.migrate.keptHere", ["n": "4"]) && F.keptHere(SX3Engine.StopReport()) == nil,
           "PB-438: the files kept here are counted, none is no line")
    // stored: the Settings line says the same words as the window (the counts and the names), and only the names it shows
    let f = F(target: .server, kind: StorageSwitchKind.toServer.rawValue, reason: "calls_not_synced", at: Date(timeIntervalSince1970: 1_766_400_000), report: rep)
    let back = F.decode(F.setting([:], slug: "orbit", f))["orbit"]
    expect(back?.why == w && F.keptHere(back?.report) == MigrationText("storage.migrate.keptHere", ["n": "4"]),
           "PB-438: the Settings line reads back the window's words: \(back?.why ?? [])")
    let many = SX3Engine.StopReport(calls: (1...9).map { "Call \($0)" }, callFiles: 9)
    let kept = F(target: .server, kind: StorageSwitchKind.toServer.rawValue, reason: "calls_not_synced", at: Date(timeIntervalSince1970: 0), report: many)
    expect(kept.report?.calls.count == 6 && kept.why.first == MigrationText("storage.migrate.why.calls", ["n": "9", "calls": " (Call 1, Call 2, Call 3, Call 4, Call 5, ...)"]),
           "PB-438: a stored failure keeps the whole count and only the names it shows: \(kept.why)")
    let old = #"{"target":"server","kind":"m1_to_m2","reason":"incomplete","step":"upload","at":0}"#
    expect(F.decode(["orbit": old])["orbit"]?.report == nil && F.decode(["orbit": old])["orbit"]?.why == [MigrationText("storage.failed.step.upload")],
           "PB-438: a row written before PB-438 still reads, with the step's words")
    // an engine refusal for the folder says it in words, not the general refusal
    expect(StorageSwitchRefusal.engine("folder_missing", facts: StorageSwitchFacts(current: .local, folder: .unknown)).text == MigrationText("storage.switch.refused.folder"),
           "PB-438: a move refused for a missing folder says why")
}

func pb331Rows() {
    let a = Project(name: "Orbit", slug: "orbit", root: "/p/orbit")
    var b = Project(name: "Atlas", slug: "atlas", root: "/p/atlas"); b.storageMode = .serverCopy
    let c = Project(name: "Home", slug: "home", root: "/p/home")
    let fail = StorageSwitchFailure(target: .serverCopy, kind: "m1_to_m3", reason: "incomplete", at: Date())
    let rows = StorageWaitRow.rows(projects: [a, b, c], requests: ["atlas": "local", "home": "server_copy"], failures: ["orbit": fail, "home": fail])
    expect(rows.map(\.slug) == ["atlas", "home", "orbit"], "PB-331: one row per waiting project (\(rows.map(\.slug)))")
    expect(rows[0].failure == nil && rows[0].target == .local && rows[0].buttonKey == "storage.wait.review", "PB-331: a waiting request has one button, Review the move")
    expect(rows[2].failure == fail && rows[2].buttonKey == "storage.failed.retry", "PB-331: a stopped move has one button, Try again")
    var done = a; done.storageMode = .serverCopy
    expect(StorageWaitRow.rows(projects: [done], requests: [:], failures: ["orbit": fail]).isEmpty, "PB-331: a failure the project already got past is no row")
    // the organization line and the picker
    expect(ProjectModeChoice.offered(OrgStoragePolicy(), orgMode: .serverCopy, maySet: false, current: .local) == [.local, .serverCopy],
           "PB-331: a member is offered the organization's mode and the current one")
    expect(ProjectModeChoice.offered(OrgStoragePolicy(), orgMode: .serverCopy, maySet: true, current: .local) == StorageMode.allCases,
           "PB-331: a person who may set it gets every allowed mode")
    expect(ProjectModeChoice.orgLine(orgMode: nil, maySet: true, orgName: "Acme", modeName: { $0.rawValue })?.key == "storage.org.setsForAll"
           && ProjectModeChoice.orgLine(orgMode: .server, maySet: false, orgName: "Acme", modeName: { $0.rawValue })?.args == ["org": "Acme", "mode": "server"]
           && ProjectModeChoice.orgLine(orgMode: .server, maySet: false, orgName: "", modeName: { $0.rawValue }) == nil,
           "PB-331: the line under the picker says who sets the mode")
}

func pb331Sources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let svc = src("StorageServerSyncService.swift"), win = src("StorageSwitchWindow.swift"), page = src("ProjectStoragePageView.swift")
    let pane = src("StorageSettingsPane.swift")
    expect(svc.contains("StorageServerSync.pass(account: acct") && svc.contains("if r.requestChanged {") && !svc.contains("synced[p.slug].flatMap"),
           "PB-331: the service runs the per-account pass and logs the wait only on a change")
    expect(svc.contains("guard !acct.isEmpty") && svc.contains("guard acct == account"), "PB-331: no pass before the account is known or after it changed")
    expect(!page.contains("UserDefaults.standard.set(next, forKey: ProjectModeChoice.requestsKey)") && page.contains("StorageServerSyncService.setRequest(")
           && page.contains("StorageServerSyncService.requests"), "PB-331: the page reads and writes the requests of this account only")
    expect(win.contains("StorageSwitchFailure.step(for: r.reason)") && win.contains("setFailure(slug, nil)") && win.contains("StorageServerSyncService.switchDone("),
           "PB-331: a failed end logs its step and is kept; a done one clears it and sets the organization's mode when allowed")
    expect(page.contains("StorageServerSyncService.setOrgMode(data.slug, m)") && svc.contains("static func setOrgMode(")
           && win.contains("if !firstRun { StorageServerSyncService.switchDone("),
           "PB-331: a person who may set it sets the organization's mode on the page; the first-start list never does")
    expect(win.contains("Button(L(\"common.continue\")) { host.resumeRun() }.buttonStyle(.pnPrimary)\n"),
           "PB-331: Continue after a stopped move is no default-key button (no restart within seconds)")
    expect(pane.contains("StorageWaitRow.rows(") && pane.contains("StorageSwitchWindow.open(project: p, target: r.target)"),
           "PB-331: Settings > Storage shows the waiting projects with one button that opens the switch window")
    expect(![svc, win, page, pane].contains { $0.contains("\u{2014}") }, "PB-331: no em dash")
}
