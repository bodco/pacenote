import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T5a: the CoreChecks of Settings > Storage (spec 1A.2, 4.4, 1A.4, 7): the pane is in the list, the group
// and the switch; "Use this for all my projects" lists the counts, the sizes and the skipped projects; the copy rows, the
// voice store and the flagged files.
func sx3CheckT5a() async {
    let orbit = StorageSettingsProject(slug: "orbit", name: "Orbit", mode: .local, localBytes: 4_000_000)
    let beta = StorageSettingsProject(slug: "beta", name: "Beta", mode: .serverCopy, serverBytes: 9_000_000)
    let gamma = StorageSettingsProject(slug: "gamma", name: "Gamma", mode: .server, m1Allowed: false, orgName: "Northwind Sales", serverBytes: 2_000_000)
    let delta = StorageSettingsProject(slug: "delta", name: "Delta", mode: .local, m1Allowed: false, orgName: "Northwind Sales", localBytes: 1_000_000)
    let all = [orbit, beta, gamma, delta]

    // the pane exists in the list, in its group and in the switch, and only with the flag on (the source is read, as `d2` does for anchors)
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips")
    let settings = (try? String(contentsOf: src.appendingPathComponent("SettingsView.swift"), encoding: .utf8)) ?? ""
    expect(StorageSettingsNav.paneID == "storage" && StorageSettingsNav.groupKey == "settings.group.calls", "SX3 T5a: the pane id and its sidebar group")
    expect(settings.contains("Pane(id: \"storage\""), "SX3 T5a: the pane is in the pane list")
    expect(settings.contains("\"settings.group.calls\", [\"projects\", \"storage\""), "SX3 T5a: the pane is in the sidebar group Calls")
    expect(settings.contains("case \"storage\":") && settings.contains("StorageSettingsPane("), "SX3 T5a: the pane is in the switch")
    expect(settings.contains("\"storage.pane.title\""), "SX3 T5a: the title comes from storage.pane.title (there is no settings.tab.storage key)")
    expect(!StorageSettingsNav.visible(flagOn: false) && StorageSettingsNav.visible(flagOn: true), "SX3 T5a: the pane shows only with the flag on")
    expect(settings.contains("SX3Flag.on(model.config)"), "SX3 T5a: the sidebar and the switch read the flag")

    // search: the pane is found with the flag on (by its title, in English and Ukrainian words), never with it off
    let byTitle: (SettingsSearchEntry) -> [String] = { _ in ["Storage"] }
    expect(SettingsSearch.find("storage", in: SettingsSearch.entries(sx3: true), titles: byTitle).contains { $0.pane == "storage" },
           "SX3 T5a: search finds the Storage pane with the flag on")
    expect(SettingsSearch.find("сховище", in: SettingsSearch.entries(sx3: true), titles: byTitle).contains { $0.pane == "storage" },
           "SX3 T5a: search finds the Storage pane by a Ukrainian word")
    expect(!SettingsSearch.entries(sx3: false).contains { $0.pane == "storage" } && !SettingsSearch.entries.contains { $0.pane == "storage" },
           "SX3 T5a: search never lists the Storage pane with the flag off")
    expect(SettingsSearch.entries(sx3: true).filter { $0.pane == "storage" }.count == 1 && SettingsSearch.storageEntry.titleKey == "storage.pane.title",
           "SX3 T5a: one search entry, titled storage.pane.title")

    // all my projects to M2: the projects elsewhere move, the M1 ones upload, M3 only drops its copy
    let toServer = StorageApplyAllPlan.make(target: .server, projects: all)
    expect(toServer.moves.map(\.slug) == ["orbit", "beta", "delta"] && toServer.count == 3 && toServer.skipped.isEmpty,
           "SX3 T5a: to M2 three projects move (one is there already)")
    expect(toServer.uploads.map(\.slug) == ["orbit", "delta"] && toServer.uploadBytes == 5_000_000
           && toServer.downloads.isEmpty && toServer.downloadBytes == 0 && toServer.sizesKnown,
           "SX3 T5a: to M2 the M1 projects upload and nothing downloads (M3 only drops its copy)")
    // to M1: the projects on the server come down, and the ones whose organization forbids M1 are skipped and named
    let toLocal = StorageApplyAllPlan.make(target: .local, projects: all)
    expect(toLocal.moves.map(\.slug) == ["beta"] && toLocal.skipped.map(\.slug) == ["gamma"] && toLocal.skippedOrgs == ["Northwind Sales"],
           "SX3 T5a: to M1 the dialog lists the skipped project and its organization")
    expect(toLocal.downloads.map(\.slug) == ["beta"] && toLocal.downloadBytes == 9_000_000 && toLocal.uploads.isEmpty,
           "SX3 T5a: to M1 the server projects download")
    expect(toLocal.needsDialog && toLocal.decision.moveSlugs == ["beta"] && toLocal.decision.skippedSlugs == ["gamma"]
           && toLocal.decision.defaultMode == .local && toLocal.decision.applyToAll,
           "SX3 T5a: the decision carries the default, the slugs to move and the skipped ones")
    // to M3: M1 uploads, M2 downloads the copy
    let toCopy = StorageApplyAllPlan.make(target: .serverCopy, projects: all)
    expect(toCopy.uploads.map(\.slug) == ["orbit", "delta"] && toCopy.downloads.map(\.slug) == ["gamma"] && toCopy.downloadBytes == 2_000_000,
           "SX3 T5a: to M3 the M1 projects upload and the M2 project downloads its copy")
    // a size not known yet is said so, and the sum is a floor
    let unknown = StorageApplyAllPlan.make(target: .server, projects: [StorageSettingsProject(slug: "x", name: "X", mode: .local)])
    expect(!unknown.sizesKnown && unknown.uploadBytes == 0, "SX3 T5a: an unknown size is flagged, not guessed")
    // nothing to move and nothing skipped: no dialog
    let none = StorageApplyAllPlan.make(target: .server, projects: [gamma])
    expect(!none.needsDialog && none.moves.isEmpty, "SX3 T5a: all projects already there: no dialog")
    // the sample project is never listed, and the policy decides m1Allowed
    var sample = Project(name: "Sample", slug: "sample", root: "/p/sample"); sample.sample = true
    var north = Project(name: "Northwind Sales", slug: "northwind-sales", root: "/p/northwind-sales"); north.storageMode = .serverCopy
    let own = StorageSettingsProject.own([sample, north], policyFor: { _ in OrgStoragePolicy(["allow_local_only": false]) }, orgName: { _ in "Northwind" })
    expect(own.count == 1 && own[0].slug == "northwind-sales" && own[0].mode == .serverCopy && !own[0].m1Allowed && own[0].orgName == "Northwind",
           "SX3 T5a: own projects only, with their mode and the organization's M1 rule")

    // the dialog text: counts, sizes, and the skipped list; the skipped sentence is dropped when nothing is skipped
    let en = "{n} projects move to {mode}. To upload: {up}. To download: {down}. Skipped, because their organization keeps projects on the server: {list}."
    let uk = "Проєктів, що переходять у режим «{mode}»: {n}. Завантажити на сервер: {up}. Завантажити на Мак: {down}. Пропущено, бо їхня організація зберігає проєкти на сервері: {list}."
    func mb(_ b: Int64) -> String { "\(b / 1_000_000) MB" }
    let m = toLocal.message(template: en, modeName: "This Mac only", size: mb)
    expect(m == "1 projects move to This Mac only. To upload: 0 MB. To download: 9 MB. Skipped, because their organization keeps projects on the server: Gamma (Northwind Sales).", "SX3 T5a: the dialog text with a skipped project: \(m)")
    let m2 = toServer.message(template: en, modeName: "Pacenote server", size: mb)
    expect(m2 == "3 projects move to Pacenote server. To upload: 5 MB. To download: 0 MB." && !m2.contains("{") && !m2.contains("Skipped"), "SX3 T5a: no skipped sentence when nothing is skipped: \(m2)")
    let mu = toLocal.message(template: uk, modeName: "Лише цей Мак", size: mb)
    expect(mu.contains("Gamma (Northwind Sales)") && !mu.contains("{"), "SX3 T5a: the UK text fills every field")
    let mu2 = toServer.message(template: uk, modeName: "Сервер Pacenote", size: mb)
    expect(!mu2.contains("Пропущено") && !mu2.contains("{") && mu2.hasSuffix("."), "SX3 T5a: the UK text drops the skipped sentence too: \(mu2)")
    expect(unknown.message(template: en, modeName: "x", size: mb, partial: "≥ ").contains("To upload: ≥ 0 MB"), "SX3 T5a: an incomplete size reads as a floor")

    // copy rows: M3 only; the size is nil until counted
    let rows = StorageCopyRow.rows(projects: all, sizes: ["beta": 12_000])
    expect(rows == [StorageCopyRow(slug: "beta", name: "Beta", bytes: 12_000)] && StorageCopyRow.rows(projects: [orbit, gamma], sizes: [:]).isEmpty,
           "SX3 T5a: a copy row for each M3 project only")
    expect(StorageCopyRow.rows(projects: [beta], sizes: [:])[0].bytes == nil, "SX3 T5a: an uncounted copy has no size")

    // flagged files grouped by project (spec 7: third mismatch)
    let g = StorageFlaggedFile.grouped([StorageFlaggedFile(project: "Orbit", name: "a.md"), StorageFlaggedFile(project: "Beta", name: "b.md"), StorageFlaggedFile(project: "Orbit", name: "c.md")])
    expect(g.map(\.project) == ["Orbit", "Beta"] && g[0].names == ["a.md", "c.md"] && StorageFlaggedFile.grouped([]).isEmpty, "SX3 T5a: flagged files grouped by project")

    // the voice store: size and delete, only the `voices` folder, the overwritten folder is separate (spec 4.4, 1A.4)
    let fm = FileManager.default
    let support = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t5a-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: support) }
    let voices = StorageLocalStores.voices(in: support), over = StorageLocalStores.overwritten(in: support)
    expect(StorageLocalStores.size(of: voices) == 0, "SX3 T5a: a missing voice store is 0 bytes")
    try? fm.createDirectory(at: voices.appendingPathComponent("call-1"), withIntermediateDirectories: true)
    try? fm.createDirectory(at: over, withIntermediateDirectories: true)
    try? Data(count: 1500).write(to: voices.appendingPathComponent("call-1/.voices.json"))
    try? Data(count: 500).write(to: voices.appendingPathComponent("lib.json"))
    try? Data(count: 700).write(to: over.appendingPathComponent("old.md"))
    try? Data(count: 10).write(to: support.appendingPathComponent("config.json"))
    expect(StorageLocalStores.size(of: voices) == 2000 && StorageLocalStores.size(of: over) == 700, "SX3 T5a: the voice store and the overwritten folder are sized apart")
    expect(StorageLocalStores.deleteVoices(in: support) && !fm.fileExists(atPath: voices.path), "SX3 T5a: deleting the voice store removes the folder")
    expect(fm.fileExists(atPath: over.appendingPathComponent("old.md").path) && fm.fileExists(atPath: support.appendingPathComponent("config.json").path),
           "SX3 T5a: nothing but the voice store is deleted")
    expect(StorageLocalStores.deleteVoices(in: support), "SX3 T5a: deleting an already empty store is fine")
    // fix 1: never during a call (the recorder writes the library back), the Settings voice list reloads, the real folder is used
    expect(!StorageLocalStores.canDeleteVoices(callRunning: true, bytes: 2000) && StorageLocalStores.canDeleteVoices(callRunning: false, bytes: 2000)
           && !StorageLocalStores.canDeleteVoices(callRunning: false, bytes: 0) && !StorageLocalStores.canDeleteVoices(callRunning: false, bytes: nil),
           "SX3 T5a: the voice store is deleted only with something in it and no call running")
    let pane = (try? String(contentsOf: src.appendingPathComponent("StorageSettingsPane.swift"), encoding: .utf8)) ?? ""
    let del = pane.range(of: "private func deleteVoices()").map { String(pane[$0.lowerBound...].prefix(600)) } ?? ""
    expect(del.contains("guard !Self.callBusy") && del.contains("model.loadVoices()"),
           "SX3 T5a: the delete refuses during a call (checked when it runs) and reloads the Settings voice list")
    expect(pane.contains("canDeleteVoices(callRunning: Self.callBusy") && pane.contains("CallEngine.shared.isRunning || CallEngine.shared.isFinalizing"),
           "SX3 T5a: the delete button is off while a call records or finishes")
    expect(pane.contains("CallEngine.shared.appRoot") && !pane.contains("StorageLocalStores.voices(in: support)") && !del.contains("AppPaths.support"),
           "SX3 T5a: the voice store is the app folder's voices (as SettingsModel.voicesPath), not always Application Support")
    let setDef = pane.range(of: "private func setDefault(").map { String(pane[$0.lowerBound...].prefix(500)) } ?? ""
    expect(setDef.contains("removeObject(forKey: StorageFirstRunWindow.pendingMoveKey)"),
           "SX3 T5a: a new default drops the saved move list of the old one")
    expect(StorageLocalStores.overwrittenKeepDays == 30 && StorageLocalStores.voicesFolder == "voices" && StorageLocalStores.overwrittenFolder == "sx3/overwritten",
           "SX3 T5a: the folder names and the 30 days of the spec")
}
