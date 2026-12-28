import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T1: the runner of the SX3 checks, and the checks of this pipeline. Each later app pipeline fills only
// its own stub in SX3Checks/<key>.swift and never edits this file (breakdown 2.5 and 3.1). Every function is async so a
// pipeline with a fake worker or a fake Drive client needs no change here.
func sx3Checks() async {
    sx3ModeModel()
    sx3ModeRegistry()
    sx3PolicyAndFlag()
    sx3Strings()
    await sx3CheckT2()
    await sx3CheckT3()
    await sx3CheckT4()
    await sx3CheckT5a()
    await sx3CheckT5b()
    await sx3CheckT6()
    await sx3CheckT7()
    await sx3CheckT8()
    await sx3CheckT9()
    await sx3CheckT10()
    await sx3CheckT11()
    await sx3CheckT12()
    await sx3CheckT14()
    await sx3CheckT15()
    await sx3CheckT16()
    await sx3CheckGraphT12b()
    await sx3CheckGraphT13()
    await sx3CheckIntP()
    await sx3CheckIntS()
    await sx3CheckIntC()
    await sx3CheckIntM()
    await sx3CheckIntF()
    await sx3CheckIntG()
    await sx3CheckIntH()
    await sx3CheckIntI()
    await sx3CheckPB280()
    await sx3CheckF4()
    await sx3CheckPb285()
    await sx3CheckPB308()
    await sx3CheckPB331()
    await sx3CheckPB438Calls()
    await sx3CheckPB332()
    await sx3CheckPB372()
}

private func decodeProject(_ json: String) -> Project? {
    try? JSONDecoder().decode(Project.self, from: Data(json.utf8))
}

private func encoded(_ p: Project) -> String {
    let e = JSONEncoder(); e.outputFormatting = [.sortedKeys]
    return String(data: (try? e.encode(p)) ?? Data(), encoding: .utf8) ?? ""
}

/// 1A.1, 1A.2: the mode names and how a stored value reads.
func sx3ModeModel() {
    expect(StorageMode.allCases.map(\.rawValue) == ["local", "server", "server_copy"], "SX3 T1: the three server names")
    expect(StorageMode.parse("server") == .server && StorageMode.parse("server_copy") == .serverCopy && StorageMode.parse("local") == .local,
           "SX3 T1: known names parse")
    expect(StorageMode.parse(nil) == .local && StorageMode.parse("") == .local && StorageMode.parse("cloud") == .local && StorageMode.parse("SERVER") == .local,
           "SX3 T1: nothing, empty or an unknown name is M1")
    expect(!StorageMode.local.onServer && StorageMode.server.onServer && StorageMode.serverCopy.onServer, "SX3 T1: only M2 and M3 are on the server")
}

/// The registry: an old projects.json loads as M1, an unknown mode falls back to M1, M2 and M3 survive a save and load.
func sx3ModeRegistry() {
    // a project saved before SX3 (no storage_mode) loads as M1
    let old = decodeProject(#"{"name":"Orbit","slug":"orbit","root":"/p/orbit","serverSync":true}"#)
    expect(old?.storageMode == .local && old?.storageModeValue == nil, "SX3 T1: an old project loads as M1")
    let oldReg = try? JSONDecoder().decode(ProjectRegistry.self, from: Data(#"{"projects":[{"name":"Orbit","slug":"orbit","root":"/p/orbit"},{"name":"Beta","slug":"beta"}],"lastUsed":"project:orbit"}"#.utf8))
    expect(oldReg?.projects.count == 2 && oldReg?.projects.allSatisfy { $0.storageMode == .local } == true, "SX3 T1: an old projects.json loads as M1")
    // unknown, empty or mistyped values fall back to M1 and never drop the project
    for bad in [#""cloud""#, #""""#, "5", "true", "null", #"["server"]"#, #""Server""#] {
        let p = decodeProject(#"{"name":"Orbit","slug":"orbit","root":"/p/orbit","storage_mode":\#(bad)}"#)
        expect(p?.name == "Orbit" && p?.storageMode == .local, "SX3 T1: storage_mode \(bad) falls back to M1")
    }
    // a known value is read
    expect(decodeProject(#"{"name":"A","storage_mode":"server"}"#)?.storageMode == .server, "SX3 T1: server reads as M2")
    expect(decodeProject(#"{"name":"A","storage_mode":"server_copy"}"#)?.storageMode == .serverCopy, "SX3 T1: server_copy reads as M3")
    // M1 is not written, so projects.json does not change for a project that stays local (flag off)
    var p = Project(name: "Orbit", slug: "orbit", root: "/p/orbit")
    expect(!encoded(p).contains("storage_mode"), "SX3 T1: an M1 project writes no storage_mode")
    p.storageMode = .serverCopy
    expect(encoded(p).contains(#""storage_mode":"server_copy""#), "SX3 T1: M3 is written as server_copy")
    p.storageMode = .local
    expect(!encoded(p).contains("storage_mode") && p.storageModeValue == nil, "SX3 T1: back to M1 writes nothing again")
    // round trip through the registry file
    let url = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t1-\(UUID().uuidString)/projects.json")
    defer { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
    var reg = ProjectRegistry()
    var a = Project(name: "Orbit", slug: "orbit", root: "/p/orbit"); a.storageMode = .server
    reg.projects = [a, Project(name: "Beta", slug: "beta", root: "/p/beta")]
    try? reg.save(to: url)
    ProjectRegistry.resetCache()
    let back = ProjectRegistry.load(from: url)
    expect(back.project(slug: "orbit")?.storageMode == .server && back.project(slug: "beta")?.storageMode == .local, "SX3 T1: modes survive a save and load")
    // dedupe (one folder, two entries) and a config re-import keep the mode
    var d = ProjectRegistry()
    var x = Project(name: "Orbit", slug: "orbit", root: "/p/orbit/"); x.storageMode = .serverCopy
    var y = Project(name: "Orbit", slug: "orbit-2", root: "/p/orbit"); y.config = "orbit.md"   // the entry with a config wins, the mode of the other one stays
    d.projects = [x, y]
    d.dedupe()
    expect(d.projects.count == 1 && d.projects[0].storageMode == .serverCopy, "SX3 T1: dedupe keeps the mode")
    var m = ProjectRegistry(); m.projects = [a]
    m.merge(imported: [Project(name: "Orbit", slug: "orbit", root: "/p/orbit")])
    expect(m.project(slug: "orbit")?.storageMode == .server, "SX3 T1: a config re-import keeps the mode")
}

/// 1A.2: the org policy fields, the account default and the flag.
func sx3PolicyAndFlag() {
    let none = OrgStoragePolicy(nil)
    expect(!none.shareTranscripts && !none.shareRecordings && !none.projectMemberSearch && none.allowLocalOnly && none.localGraceDays == 14,
           "SX3 T1: no policy reads conservative (nothing shared, M1 allowed, 14 days)")
    expect(OrgStoragePolicy([:]) == none && OrgStoragePolicy(["allow_private_calls": false]) == none, "SX3 T1: a policy without the SX3 keys is the same")
    let p = OrgStoragePolicy(["share_transcripts": true, "share_recordings": true, "project_member_search": true,
                              "allow_local_only": false, "org_local_grace_days": 7])
    expect(p.shareTranscripts && p.shareRecordings && p.projectMemberSearch && !p.allowLocalOnly && p.localGraceDays == 7, "SX3 T1: the policy fields decode")
    expect(OrgStoragePolicy(["org_local_grace_days": 30.0]).localGraceDays == 30 && OrgStoragePolicy(["org_local_grace_days": -1]).localGraceDays == 14
           && OrgStoragePolicy(["org_local_grace_days": "x"]).localGraceDays == 14 && OrgStoragePolicy(["org_local_grace_days": 2.5]).localGraceDays == 14
           && OrgStoragePolicy(["org_local_grace_days": 36_500]).localGraceDays == 14 && OrgStoragePolicy(["org_local_grace_days": 36_500.0]).localGraceDays == 14,
           "SX3 T1: an odd grace value keeps 14")
    expect(!p.allows(.local) && p.allows(.server) && p.allows(.serverCopy) && none.allows(.local), "SX3 T1: a policy that forbids M1 allows M2 and M3 only")
    expect(AccountStorageDefault.mode(["default_storage_mode": "server_copy"]) == .serverCopy && AccountStorageDefault.mode(["default_storage_mode": "x"]) == .local
           && AccountStorageDefault.mode(nil) == .local && AccountStorageDefault.mode(["default_storage_mode": 3]) == .local, "SX3 T1: the account default decodes, unknown = M1")
    // the flag: on by default (PB-285), off only with an explicit false, never written by reading
    var cfg = AppConfig()
    expect(SX3Flag.on(cfg), "SX3 T1: the flag sx3 is on by default (PB-285)")
    cfg.features = ["evidence_store": true]
    expect(SX3Flag.on(cfg), "SX3 T1: another flag does not turn it off")
    cfg.features = ["sx3": false]
    expect(!SX3Flag.on(cfg), "SX3 T1: an explicit false is off")
    cfg.features = ["sx3": true]
    expect(SX3Flag.on(cfg), "SX3 T1: an explicit true is on")
    let json = String(data: (try? JSONEncoder().encode(AppConfig())) ?? Data(), encoding: .utf8) ?? ""
    expect(!json.contains("sx3"), "SX3 T1: a default config does not mention sx3")
}

/// Every key the SX3 spec (1A.6) and the rows of breakdown 2.5 name exists in EN and UK with the same placeholders.
/// (interfaceStrings() checks the whole catalog; this one pins the SX3 block, so a deleted key fails here by name.)
func sx3Strings() {
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    func load(_ l: String) -> [String: String] {
        guard let d = try? Data(contentsOf: dir.appendingPathComponent("\(l).json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    let en = load("en"), uk = load("uk")
    let keys = [
        // spec 1A.6
        "storage.title", "storage.m1.name", "storage.m1.sub", "storage.m2.name", "storage.m2.sub", "storage.m3.name", "storage.m3.sub",
        "storage.default", "storage.allSame", "storage.allSame.m", "storage.firstRun.title", "storage.firstRun.sub", "storage.orgNoLocal", "storage.orgNoLocal.row", "storage.orgNoLocal.firstRun",
        "storage.orgNoLocal.banner", "storage.toServer.m", "storage.toCopy.m", "storage.toLocal.m", "storage.m1.teamNote", "search.team.m1Note",
        "team.list.m1Note", "storage.m3.restored", "storage.m3.syncedFolder", "storage.ownRemoved.title", "storage.ownRemoved.delete",
        "storage.ownRemoved.keep", "storage.otherMac", "excl.title", "excl.sub", "excl.addFolder", "excl.addPattern", "excl.pattern.hint",
        "excl.maxFile", "excl.maxArchive", "excl.reset", "excl.count", "excl.removeUploaded.m", "excl.callsNote",
        // app-T5a: Settings > Storage, flagged files
        "settings.pane.storage", "storage.pane.title", "storage.copySize", "storage.voices.title", "storage.voices.sub", "storage.voices.delete",
        "storage.overwritten.title", "storage.overwritten.sub", "storage.flagged.title", "storage.flagged.sub", "storage.flagged.retry",
        // app-T3: waiting files, quota, server unreachable
        "storage.pending.banner", "storage.pending.title", "storage.pending.sub", "storage.pending.export", "storage.quota.hit", "storage.serverDown",
        "workspace.call.noServer", "workspace.needsServer", "workspace.firstLaunch.title", "workspace.firstLaunch.sub", "workspace.retry",
        // app-T6: sync by mode
        "call.where.local", "call.where.server", "call.where.copy", "sync.mode.always",
        // app-T7: migration; app-T14: Drive fetch
        "storage.migrate.dryRun.title", "storage.migrate.dryRun.sub", "storage.migrate.summary", "storage.migrate.excluded", "storage.migrate.removeAfter",
        "storage.migrate.cloudFolder", "storage.migrate.start", "storage.migrate.progress", "storage.migrate.paused.call",
        "storage.migrate.paused.battery", "storage.migrate.paused.metered", "storage.migrate.resume",
        "storage.driveFetch.title", "storage.driveFetch.m", "storage.driveFetch.failed",
        // app-T9: switch flows; app-T8: the M3 copy
        "storage.switch.refused.otherMac", "storage.switch.refused.pendingHere", "storage.switch.refused", "storage.switch.interrupted", "storage.switch.checksumFailed",
        "storage.copy.readOnly", "storage.ownRemoved.sub", "storage.toCopyFromServer.m", "storage.toServerFromCopy.m",
        "storage.orgNoLocal.ask", "storage.firstRun.suggested", "storage.fromServerSuffix",
        // app-T10: delete, export, retention
        "storage.delete.choose", "storage.delete.exportFirst", "storage.delete.everywhere", "storage.retention.notice", "storage.export.title",
        "storage.export.sub", "storage.export.missing",
        // app-T12, app-T16, app-T15
        "prep.needsServer", "remote.open.loading", "remote.open.serverDown", "views.reason.lead", "views.reason.member", "views.reason.prep",
    ]
    expect(Set(keys).count == keys.count, "SX3 T1: the key list has no duplicate")
    for k in keys {
        expect(!(en[k] ?? "").isEmpty, "SX3 T1: EN key missing or empty: \(k)")
        expect(!(uk[k] ?? "").isEmpty, "SX3 T1: UK key missing or empty: \(k)")
    }
    // the placeholders the spec text names
    func holes(_ s: String) -> Set<String> {
        var out = Set<String>(), cur: String?
        for ch in s { if ch == "{" { cur = "" } else if ch == "}" { if let c = cur { out.insert(c) }; cur = nil } else if cur != nil { cur!.append(ch) } }
        return out
    }
    expect(holes(en["storage.allSame.m"] ?? "") == ["n", "mode", "up", "down", "list"], "SX3 T1: storage.allSame.m placeholders")
    expect(holes(en["storage.orgNoLocal.banner"] ?? "") == ["project", "days"], "SX3 T1: storage.orgNoLocal.banner placeholders")
    expect(holes(en["storage.toLocal.m"] ?? "") == ["size", "n"], "SX3 T1: storage.toLocal.m placeholders")
    expect(holes(en["storage.m3.restored"] ?? "") == ["file", "folder", "days"], "SX3 T1: storage.m3.restored placeholders")
    // owner answer 8 (spec 14.1.2): M1 keeps the D30 summary sync, so the M1 notes say transcripts and recordings are not
    // shared and summaries follow the project's sync; they never claim the team sees nothing (1A.6 had the old wording)
    for k in ["storage.m1.sub", "storage.m1.teamNote", "team.list.m1Note"] {
        let e = (en[k] ?? "").lowercased(), u = (uk[k] ?? "").lowercased()
        expect(e.contains("transcript") && e.contains("recording") && e.contains("summar"), "SX3 T1: EN \(k) names transcripts, recordings and summaries")
        expect(u.contains("транскрипт") && u.contains("запис") && u.contains("підсум"), "SX3 T1: UK \(k) names transcripts, recordings and summaries")
        expect(!e.contains("do not see these calls") && !e.contains("not visible to your team") && !e.contains("and are not shown here"),
               "SX3 T1: EN \(k) does not say the team sees none of the call")
    }
}
