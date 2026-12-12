import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T5b: the CoreChecks of the per-project Storage page (spec 1A.5, 1A.6): the mode choice, the exclusion
// list (defaults, patterns, folders, size limits, restore defaults), the counts, and the confirmation when a new exclusion
// matches files already on the server (the count shows before anything is removed; Cancel keeps the list).
func sx3CheckT5b() async {
    let defaults = SyncExclusions.defaults

    // failing first (breakdown row app-T5b): an exclusion that matches uploaded files shows the count before removal
    var asked: [(SyncExclusions, SyncExclusions)] = []
    let three: (SyncExclusions, SyncExclusions) -> Int? = { old, new in asked.append((old, new)); return 3 }
    let withAws = defaults.adding(pattern: "aws-logs/")
    let p = ExclusionEditor.propose(current: defaults, proposed: withAws, mode: .server, uploadedMatches: three)
    if case .confirm(let c) = p {
        expect(c.uploadedMatches == 3 && c.previous == defaults && c.proposed == withAws,
               "SX3 T5b: a new exclusion that matches 3 uploaded files asks first and carries the count")
        expect(ExclusionEditor.removeMessage(template: "{n} files that match this are already on the server.", confirmation: c)
               == "3 files that match this are already on the server.", "SX3 T5b: the confirmation text shows the count")
        expect(c.cancelled == defaults, "SX3 T5b: Cancel keeps the list as it was")
        expect(c.confirmed == withAws, "SX3 T5b: Continue applies the new list")
    } else { expect(false, "SX3 T5b: a new exclusion that matches uploaded files must ask first (got \(p))") }
    expect(asked.count == 1 && asked.first?.1.patterns.contains("aws-logs/") == true, "SX3 T5b: the server count is asked with the new list")

    // nothing on the server matches: the list applies at once, no question
    let none: (SyncExclusions, SyncExclusions) -> Int? = { _, _ in 0 }
    expect(ExclusionEditor.propose(current: defaults, proposed: withAws, mode: .server, uploadedMatches: none) == .apply(withAws),
           "SX3 T5b: no uploaded match, the exclusion applies without a question")
    // M1 keeps nothing on the server: no count is asked
    var askedM1 = false
    expect(ExclusionEditor.propose(current: defaults, proposed: withAws, mode: .local, uploadedMatches: { _, _ in askedM1 = true; return 9 }) == .apply(withAws)
           && !askedM1, "SX3 T5b: in M1 nothing is on the server, so nothing is asked")
    // removing an exclusion only uploads more on the next scan: never asked, never counted
    var askedNarrow = false
    let fewer = withAws.removing(pattern: "aws-logs/")
    expect(ExclusionEditor.propose(current: withAws, proposed: fewer, mode: .serverCopy, uploadedMatches: { _, _ in askedNarrow = true; return 5 }) == .apply(fewer)
           && !askedNarrow && fewer == defaults, "SX3 T5b: removing an exclusion applies at once")
    expect(ExclusionEditor.propose(current: defaults, proposed: defaults, mode: .server, uploadedMatches: three) == .unchanged,
           "SX3 T5b: the same list changes nothing")
    // a server count not known (engine not wired, server down) is not 0: the list still applies, nothing is removed
    if case .applyUncounted(let l) = ExclusionEditor.propose(current: defaults, proposed: withAws, mode: .server, uploadedMatches: { _, _ in nil }) {
        expect(l == withAws, "SX3 T5b: an unknown server count applies the list without removing anything")
    } else { expect(false, "SX3 T5b: an unknown server count is its own outcome, never 0") }

    // every change that excludes more goes the same way: Restore defaults, a lower size limit, a limit switched on
    var custom = defaults.removing(pattern: "*.log")
    custom.excludeFileMB = 500
    expect(defaults.widens(custom), "SX3 T5b: Restore defaults after removing a pattern excludes more")
    expect(ExclusionEditor.propose(current: custom, proposed: .defaults, mode: .server, uploadedMatches: three) == .confirm(.init(previous: custom, proposed: .defaults, uploadedMatches: 3)),
           "SX3 T5b: Restore defaults that matches uploaded files asks first")
    var lower = defaults; lower.excludeFileMB = 100
    var off = defaults; off.excludeFileMB = nil
    expect(lower.widens(defaults) && !off.widens(defaults) && defaults.widens(off), "SX3 T5b: a lower limit and a limit switched on exclude more")
    var higher = defaults; higher.excludeArchiveMB = 80
    expect(!higher.widens(defaults) && defaults.widens(higher), "SX3 T5b: a higher archive limit excludes less")

    // defaults (spec 1A.5): the same list as the engine (sx3/exclusions.py SYNC_EXCLUDE_DEFAULTS)
    expect(defaults.patterns == ["logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"]
           && defaults.archiveExts == [".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".dmg", ".iso"]
           && defaults.excludeArchiveMB == 50 && defaults.excludeFileMB == 200, "SX3 T5b: the defaults of spec 1A.5")
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
    if let py = try? String(contentsOf: repo.appendingPathComponent("spikes/m0/livetips_m0/sx3/exclusions.py"), encoding: .utf8) {
        let quoted = { (key: String) -> [String] in
            guard let r = py.range(of: "\"\(key)\": ("), let end = py[r.upperBound...].firstIndex(of: ")") else { return [] }
            return py[r.upperBound..<end].split(separator: ",").map { $0.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "\"")) }.filter { !$0.isEmpty }
        }
        expect(quoted("patterns") == defaults.patterns && quoted("archive_exts") == defaults.archiveExts
               && py.contains("\"exclude_archive_mb\": 50,") && py.contains("\"exclude_file_mb\": 200,"),
               "SX3 T5b: the app defaults match the engine defaults")
    } else { print("SX3 T5b: engine defaults file not in this snapshot, the drift check is skipped") }

    // the stored shape is the engine's `Exclusions.to_dict`: null switches a limit off, a missing key is the default
    let enc = JSONEncoder(); enc.outputFormatting = [.sortedKeys]
    let offJSON = String(data: (try? enc.encode(off)) ?? Data(), encoding: .utf8) ?? ""
    expect(offJSON.contains("\"exclude_file_mb\":null") && offJSON.contains("\"archive_exts\"") && offJSON.contains("\"patterns\""),
           "SX3 T5b: the list is stored with the engine's keys, an off limit as null (\(offJSON))")
    let back = try? JSONDecoder().decode(SyncExclusions.self, from: Data(offJSON.utf8))
    expect(back == off, "SX3 T5b: the stored list reads back as it was")
    let sparse = try? JSONDecoder().decode(SyncExclusions.self, from: Data("{\"patterns\":[\"a/\"]}".utf8))
    expect(sparse?.patterns == ["a/"] && sparse?.excludeFileMB == 200 && sparse?.archiveExts == defaults.archiveExts,
           "SX3 T5b: a missing key falls back to the default")

    // patterns: trimmed, never twice (case-insensitive, as the matcher), empty or a comment ignored
    expect(defaults.adding(pattern: "  presentments/*.csv ").patterns.last == "presentments/*.csv", "SX3 T5b: a pattern is trimmed")
    expect(defaults.adding(pattern: "LOGS/") == defaults && defaults.adding(pattern: "  ") == defaults && defaults.adding(pattern: "# note") == defaults,
           "SX3 T5b: a duplicate, an empty pattern or a comment is not added")
    // the folder picker: a folder inside the project becomes an anchored folder pattern; outside the project it is refused
    expect(SyncExclusions.folderPattern("/Users/mike/Orbit/aws-logs", root: "/Users/mike/Orbit") == "/aws-logs/"
           && SyncExclusions.folderPattern("/Users/mike/Orbit/data/raw/", root: "/Users/mike/Orbit/") == "/data/raw/",
           "SX3 T5b: a picked folder is stored relative to the project folder")
    expect(SyncExclusions.folderPattern("/Users/mike/Other/logs", root: "/Users/mike/Orbit") == nil
           && SyncExclusions.folderPattern("/Users/mike/Orbit", root: "/Users/mike/Orbit") == nil
           && SyncExclusions.folderPattern("/Users/mike/Orbit2/x", root: "/Users/mike/Orbit") == nil,
           "SX3 T5b: the project folder itself or a folder outside it is refused")

    // the count line: files and size, or nothing while the engine has not counted
    expect(ExclusionCount(files: 12, bytes: 3_000).text(template: "{n} files ({size}) are not uploaded", size: { "\($0) B" })
           == "12 files (3000 B) are not uploaded", "SX3 T5b: the count line")

    // the per-project store: a project with no saved list gets the defaults; a saved list and the removal request read back
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("sx3-t5b-\(UUID().uuidString)", isDirectory: true)
    let store = ProjectExclusionStore(file: dir.appendingPathComponent("project-exclusions.json"))
    expect(store.list(for: "orbit") == defaults && !store.removeOnServer(for: "orbit"), "SX3 T5b: a new project starts with the defaults")
    expect(store.save(withAws, for: "orbit", removeOnServer: true), "SX3 T5b: the list is saved")
    let again = ProjectExclusionStore(file: dir.appendingPathComponent("project-exclusions.json"))
    expect(again.list(for: "orbit") == withAws && again.removeOnServer(for: "orbit") && again.list(for: "beta") == defaults,
           "SX3 T5b: the saved list and the confirmed removal read back per project")
    _ = again.save(fewer, for: "orbit", removeOnServer: false)
    expect(ProjectExclusionStore(file: dir.appendingPathComponent("project-exclusions.json")).removeOnServer(for: "orbit"),
           "SX3 T5b: a later change never drops a confirmed removal the engine has not done yet")
    try? FileManager.default.removeItem(at: dir)

    // the mode choice: M1 only when the organization allows it; a choice is a request (app-T9 moves the project), never the mode
    var noLocal = OrgStoragePolicy(); noLocal.allowLocalOnly = false
    expect(ProjectModeChoice.offered(OrgStoragePolicy()) == [.local, .server, .serverCopy] && ProjectModeChoice.offered(noLocal) == [.server, .serverCopy],
           "SX3 T5b: This Mac only is offered only when the organization allows it")
    let req = ProjectModeChoice.requests([:], slug: "orbit", current: .local, chosen: .server)
    expect(req == ["orbit": "server"] && ProjectModeChoice.pending(req, slug: "orbit", current: .local) == .server,
           "SX3 T5b: choosing another mode keeps a request for the switch")
    expect(ProjectModeChoice.requests(req, slug: "orbit", current: .local, chosen: .local).isEmpty,
           "SX3 T5b: choosing the current mode again drops the request")
    expect(ProjectModeChoice.pending(["orbit": "server"], slug: "orbit", current: .server) == nil
           && ProjectModeChoice.pending(["orbit": "nonsense"], slug: "orbit", current: .local) == nil,
           "SX3 T5b: a request already done or not readable is no request")

    // the section link: on the project's page, only with the flag on (the source is read, as T5a does)
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips")
    let page = (try? String(contentsOf: src.appendingPathComponent("SettingsSearchUI.swift"), encoding: .utf8)) ?? ""
    expect(page.contains("if SX3Flag.on(model.config) { ProjectStorageSection(model: model, slug: slug) }"),
           "SX3 T5b: the project's page links its Storage page only with the flag on")
}
