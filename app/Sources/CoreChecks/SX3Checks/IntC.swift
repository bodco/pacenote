import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, pipeline PB-122-int-C (docs/specs/PB-122-int-integration.md section 4). Only this
// pipeline fills this stub; the runner in SX3Checks.swift already calls it.
// Failing first: on the base a call written into the workspace has no project (no "kept on the server" line, Don't sync
// offered in M2), the banner waits 24 hours, a file rewritten after its confirm stays confirmed (and is wiped), and
// nothing uploads. The core checks run the real `livetips_m0.sx3.workspace` through the app's bridge.
func sx3CheckIntC() async {
    sx3IntCLookup()
    sx3IntCBanner()
    sx3IntCWipeRule()
    sx3IntCVoicePrintCounts()
    sx3IntCSources()
    let module = intcRepo.appendingPathComponent("spikes/m0/livetips_m0/sx3/workspace.py").path
    guard FileManager.default.fileExists(atPath: module) else {
        expect(false, "SX3 IntC: spikes/m0/livetips_m0/sx3/workspace.py is not in this tree; the core checks did not run")
        return
    }
    guard let bridge = intcBridge() else {
        expect(false, "SX3 IntC: no candidate Python could import livetips_m0.sx3.workspace; the core checks did not run")
        return
    }
    sx3IntCRepending(bridge)
    sx3IntCWipeOnlyConfirmed(bridge)
    sx3IntCVoicePrintCall(bridge)
}

/// Fix round 1: a voice print (`.voices.json`) never leaves the Mac, so it is never confirmed. Counted as waiting it
/// kept the Home banner up forever, Settings never said 0 and the 5-minute pass never stopped.
func sx3IntCVoicePrintCounts() {
    let t0 = 1_800_000_000.0
    let call = "orbit/live/2026-12-16-sync/sync.app.md"
    let e: [String: WorkspaceService.Entry] = [
        call: .init(state: "confirmed", call: call, preparedAt: t0, updatedAt: t0),
        "orbit/live/2026-12-16-sync/.work/sync.app.voices.json": .init(state: "pending", call: call, preparedAt: t0, updatedAt: t0),
        "orbit/live/2026-12-16-sync/.work/sync.VOICES.JSON": .init(state: "pending", call: call, preparedAt: t0, updatedAt: t0),
    ]
    let w = WorkspaceService.waiting(e)
    expect(w.files == 0 && w.calls == 0 && w.oldest == nil, "SX3 IntC: a pending voice print is not waiting for the server (\(w))")
    expect(WorkspaceService.pendingBanner(e, endedAt: [call: t0], active: [], serverReachable: true, now: Date(timeIntervalSince1970: t0 + 9000)) == nil
           && WorkspaceService.pendingBanner(e, endedAt: [:], active: [], serverReachable: false, now: Date(timeIntervalSince1970: t0)) == nil,
           "SX3 IntC: a voice print never shows the Home banner")
    expect(WorkspaceService.pendingLine(w).key == "storage.pending.zero", "SX3 IntC: Settings says Waiting for the server: 0 with only a voice print")
    expect(WorkspaceService.pendingFolders(e).isEmpty && WorkspaceService.pendingFiles(of: call, e) == 0
           && WorkspaceService.nextBannerCheck(e, endedAt: [call: t0], active: [], now: Date(timeIntervalSince1970: t0)) == nil,
           "SX3 IntC: no pass, no call page count and no banner timer for a voice print")
    expect(WorkspaceService.isVoicePrint("a/b/x.app.voices.json") && WorkspaceService.isVoicePrint("x.voices.json")
           && !WorkspaceService.isVoicePrint("x.speakers.json") && !WorkspaceService.isVoicePrint("voices.json.md"),
           "SX3 IntC: a voice print is told by its name, as the core's is_voice_print")
}

/// Fix round 1, through the core: a call with a voice print on disk registers without it, is wiped once its other files
/// are confirmed, and the voice print stays on the Mac.
func sx3IntCVoicePrintCall(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = intcTemp("voices")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let dir = (root as NSString).appendingPathComponent("orbit/live/2026-12-16-sync")
    let md = (dir as NSString).appendingPathComponent("sync.app.md")
    let tips = (dir as NSString).appendingPathComponent(".work/sync.app.tips.jsonl")
    let voices = [(dir as NSString).appendingPathComponent(".work/sync.app.voices.json"), (dir as NSString).appendingPathComponent(".work/sync.voices.json")]
    for f in [md, tips] + voices {
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: f, contents: Data("Mike and Emily, \((f as NSString).lastPathComponent)\n".utf8))
    }
    let files = WorkspaceService.callFiles(transcript: md)
    expect(Set(files) == Set([md, tips]), "SX3 IntC: a call's voice prints are not among its files (\(files.map { ($0 as NSString).lastPathComponent }))")
    let key = WorkspaceService.callKey(transcript: md, root: root) ?? ""
    let reg = WorkspaceService.register(files: files, call: key, root: root, bridge: bridge)
    expect(reg.error == nil && reg.entries.keys.allSatisfy { !WorkspaceService.isVoicePrint($0) }, "SX3 IntC: no voice print is registered (\(reg.error ?? ""))")
    // the worker confirmed the other files: the same manifest with them confirmed
    var doc: [String: Any] = ["version": 1]
    var ents: [String: Any] = [:]
    // PB-367: a recorded call is wiped only once its quality file is confirmed too
    let quality = (dir as NSString).appendingPathComponent(".work/sync.app.quality.json")
    fm.createFile(atPath: quality, contents: Data("{\"local\": {}, \"judge\": {\"state\": \"done\"}}\n".utf8))   // the judge is done
    expect(fm.fileExists(atPath: quality), "SX3 IntC: the quality file is there before the wipe (the check below is not empty)")
    for f in files + [quality] {
        let rel = WorkspaceService.relative(f, root: root) ?? f
        let size = ((try? fm.attributesOfItem(atPath: f))?[.size] as? NSNumber)?.intValue ?? 0
        ents[rel] = ["state": "confirmed", "hmac_plain": "h", "object_id": "o-1", "call": key, "prepared_at": Date().timeIntervalSince1970,
                     "updated_at": Date().timeIntervalSince1970, "rev": 1, "size": size, "mtime_ns": NSNull()] as [String: Any]
    }
    doc["entries"] = ents
    try? JSONSerialization.data(withJSONObject: doc).write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json")))
    let known = WorkspaceService.entries(root: root, bridge: bridge)
    expect(known.error == nil && WorkspaceService.confirmedCalls(known.entries) == [key] && WorkspaceService.waiting(known.entries).files == 0,
           "SX3 IntC: with its other files confirmed the call is fully confirmed and nothing waits")
    _ = WorkspaceService.wipeCall(key, root: root, bridge: bridge)
    expect(!fm.fileExists(atPath: md) && !fm.fileExists(atPath: tips) && !fm.fileExists(atPath: quality), "SX3 IntC: the confirmed call is wiped")
    expect(voices.allSatisfy { fm.fileExists(atPath: $0) }, "SX3 IntC: the voice prints stay on the Mac")
}

/// PB-122-int-F: shared with IntF.swift (the repo, a temp folder and a Python that imports the core).
let intcRepo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

func intcTemp(_ tag: String) -> URL {
    let d = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-intc-\(tag)-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
    return d.resolvingSymlinksInPath()
}

func intcBridge() -> WorkspaceService.Bridge? {
    let core = intcRepo.appendingPathComponent("spikes/m0").path
    var cands: [String] = []
    if let p = ProcessInfo.processInfo.environment["SX3_TEST_PYTHON"] { cands.append(p) }
    cands += [intcRepo.appendingPathComponent(".venv/bin/python").path,
              intcRepo.appendingPathComponent("spikes/m0/.venv/bin/python").path,
              NSHomeDirectory() + "/Library/Application Support/Pacenote/.venv/bin/python",
              NSHomeDirectory() + "/Library/Application Support/Pacenote/python/bin/python3",
              "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
    let probe = intcTemp("probe")
    defer { try? FileManager.default.removeItem(at: probe) }
    for py in cands where FileManager.default.isExecutableFile(atPath: py) {
        let b = WorkspaceService.Bridge(python: py, coreDir: core, timeout: 30)
        if b.run(["op": "entries", "root": probe.path]).error == nil { return b }
    }
    return nil
}

/// (1) The project of a call in the workspace: the call page line, the skip offer and the notes config follow it.
func sx3IntCLookup() {
    let support = "/Users/example/Library/Application Support/Pacenote"
    var m2 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit"); m2.storageMode = .server
    var m3 = Project(name: "Atlas", slug: "atlas", root: "/Users/example/Projects/Atlas"); m3.storageMode = .serverCopy
    m3.evidenceUid = "a1b2-c3"
    let m1 = Project(name: "Harbor", slug: "harbor", root: "/Users/example/Projects/Harbor")
    let all = [m1, m2, m3]
    let ws = WorkspaceService.root(support: support)
    expect(WorkspaceService.project(ofDir: ws + "/orbit", projects: all, support: support)?.slug == "orbit",
           "SX3 IntC: a call in <support>/workspace/<projectID> belongs to its project")
    expect(WorkspaceService.project(ofDir: ws + "/a1b2-c3", projects: all, support: support)?.slug == "atlas",
           "SX3 IntC: the workspace folder named by the store id finds its project")
    expect(WorkspaceService.project(ofDir: "/Users/example/Projects/Harbor", projects: all, support: support)?.slug == "harbor",
           "SX3 IntC: a call in the project folder still finds its project")
    expect(WorkspaceService.project(ofDir: ws + "/atlas", projects: all, support: support) == nil,
           "SX3 IntC: the slug does not name a workspace folder of a project with a store id")
    expect(WorkspaceService.project(ofDir: ws + "/orbit/live", projects: all, support: support) == nil
           && WorkspaceService.project(ofDir: ws, projects: all, support: support) == nil
           && WorkspaceService.project(ofDir: "/Users/example/other/orbit", projects: all, support: support) == nil
           && WorkspaceService.project(ofDir: "", projects: all, support: support) == nil,
           "SX3 IntC: only a project folder directly in the workspace is a project")
    // the call page: M2 says kept on the server and offers no "Don't sync this call"
    let found = WorkspaceService.project(ofDir: ws + "/orbit", projects: all, support: support)
    expect(found.map { CallSync.offersSyncChoices($0.storageMode) } == false, "SX3 IntC: no Don't sync offer for an M2 call in the workspace")
    expect(found.map { CallSync.whereKey($0.storageMode) } == CallSync.whereKey(.server), "SX3 IntC: the call page says where an M2 call is kept")
    let m3found = WorkspaceService.project(ofDir: ws + "/a1b2-c3", projects: all, support: support)
    expect(m3found.map { CallSync.offersSyncChoices($0.storageMode) } == false, "SX3 IntC: no Don't sync offer for an M3 call in the workspace")
}

/// (3) D7: at once when the server cannot be reached, else 2 minutes after the call ended; never for a running call.
func sx3IntCBanner() {
    let t0 = 1_800_000_000.0
    let call = "orbit/live/2026-12-16-sync/sync.app.md"
    let e: [String: WorkspaceService.Entry] = [
        call: .init(state: "pending", call: call, preparedAt: t0, updatedAt: t0),
        "orbit/video/sync.recording.m4a": .init(state: "pending", call: call, preparedAt: t0 + 600, updatedAt: t0 + 600),
        "orbit/live/old/old.app.md": .init(state: "confirmed", call: "orbit/live/old/old.app.md", preparedAt: t0 - 9e5),
    ]
    let ended = [call: t0 + 1800]
    func b(_ s: Double, reach: Bool = true, active: Set<String> = []) -> (key: String, args: [String: String])? {
        WorkspaceService.pendingBanner(e, endedAt: ended, active: active, serverReachable: reach, now: Date(timeIntervalSince1970: s))
    }
    expect(b(t0 + 1800 + 119) == nil, "SX3 IntC: no banner during the first 2 minutes after the call (not 24 hours)")
    expect(b(t0 + 1800 + 120)?.key == "storage.pending.now" && b(t0 + 1800 + 120)?.args == ["n": "2"],
           "SX3 IntC: 2 minutes after the call the banner says Files waiting for the server: N")
    expect(b(t0 + 1800 + 5, reach: false)?.key == "storage.pending.now", "SX3 IntC: the server unreachable shows the banner at once")
    expect(b(t0 + 9000, active: [call]) == nil, "SX3 IntC: a call still recording shows no banner while the server answers")
    expect(b(t0 + 100, reach: false, active: [call])?.args == ["n": "2"], "SX3 IntC: unreachable, even a running call's files count")
    expect(WorkspaceService.pendingBanner([:], endedAt: [:], active: [], serverReachable: false, now: Date()) == nil,
           "SX3 IntC: nothing waits, no banner")
    // a call ended in an earlier app run waits from its entry's last change
    let earlier: [String: WorkspaceService.Entry] = ["orbit/live/x/x.md": .init(state: "pending", call: "orbit/live/x/x.md", preparedAt: t0, updatedAt: t0)]
    expect(WorkspaceService.pendingBanner(earlier, endedAt: [:], active: [], serverReachable: true, now: Date(timeIntervalSince1970: t0 + 121)) != nil,
           "SX3 IntC: a file left from an earlier run shows the banner")
    let next = WorkspaceService.nextBannerCheck(e, endedAt: ended, active: [], now: Date(timeIntervalSince1970: t0 + 1800 + 30))
    expect(next.map { $0.timeIntervalSince1970 >= t0 + 1920 && $0.timeIntervalSince1970 <= t0 + 1922 } == true,
           "SX3 IntC: the banner is checked again when the call's 2 minutes run out")
    // Settings > Storage: always a line, 0 included
    expect(WorkspaceService.pendingLine(.init()).key == "storage.pending.zero", "SX3 IntC: Settings says Waiting for the server: 0")
    let line = WorkspaceService.pendingLine(.init(files: 3, calls: 1))
    expect(line.key == "storage.pending.now" && line.args == ["n": "3"], "SX3 IntC: Settings names the waiting files")
    expect(WorkspaceService.pendingFiles(of: call, e) == 2, "SX3 IntC: the call page counts its own waiting files")
    expect(WorkspaceService.pendingFolders(e) == ["orbit"], "SX3 IntC: the pass asks only for the projects that have a pending file")
}

/// (2) wipe only a call whose every file is confirmed; prepared or reopened material is never swept.
func sx3IntCWipeRule() {
    let e: [String: WorkspaceService.Entry] = [
        "orbit/live/a/a.md": .init(state: "confirmed", call: "a"), "orbit/video/a.recording.m4a": .init(state: "confirmed", call: "a"),
        "orbit/live/b/b.md": .init(state: "confirmed", call: "b"), "orbit/live/b/b.notes.md": .init(state: "pending", call: "b"),
        "orbit/prep/next.md": .init(state: "downloaded", call: "next"),
        "orbit/live/c/c.md": .init(state: "confirmed", call: "c"), "orbit/live/c/c.x": .init(state: "flagged-by-newer-app", call: "c"),
        "orbit/live/d/d.md": .init(state: "confirmed", call: "d"), "orbit/live/d/d.notes.md": .init(state: "downloaded", call: "d"),
    ]
    expect(WorkspaceService.confirmedCalls(e) == ["a", "d"],
           "SX3 IntC: only calls with every file confirmed are wiped (\(WorkspaceService.confirmedCalls(e)))")
}

/// (2) a file rewritten after its confirm is pending again; a pending file is never marked again (its hash would go).
func sx3IntCRepending(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = intcTemp("repend")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let call = "orbit/live/2026-12-16-sync/sync.app.md", notes = "orbit/live/2026-12-16-sync/sync.app.notes.md"
    let other = "orbit/live/2026-12-15-intro/intro.app.md", waits = "orbit/live/2026-12-16-sync/.work/sync.app.tips.jsonl"
    var sizes: [String: Int] = [:]
    for rel in [call, notes, other, waits] {
        let f = (root as NSString).appendingPathComponent(rel)
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        let d = Data("Mike and Emily, \(rel)\n".utf8)
        fm.createFile(atPath: f, contents: d)
        sizes[rel] = d.count
    }
    func entry(_ state: String, _ c: String, _ rel: String) -> [String: Any] {
        ["state": state, "hmac_plain": state == "pending" ? NSNull() : "h-\(rel)" as Any, "object_id": state == "pending" ? NSNull() : "o-1" as Any,
         "call": c, "prepared_at": 1_800_000_000.0, "updated_at": 1_800_000_000.0, "rev": 1, "size": sizes[rel] ?? 0, "mtime_ns": NSNull()]
    }
    let doc: [String: Any] = ["version": 1, "entries": [call: entry("confirmed", call, call), notes: entry("confirmed", call, notes),
                                                        other: entry("confirmed", other, other), waits: entry("pending", call, waits)]]
    try? JSONSerialization.data(withJSONObject: doc).write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json")))
    let abs = { (rel: String) in (root as NSString).appendingPathComponent(rel) }
    let same = WorkspaceService.register(files: [abs(call), abs(notes), abs(waits)], call: call, root: root, bridge: bridge)
    expect(same.error == nil && same.added.isEmpty && same.reclaimed.isEmpty && same.entries[waits]?.state == "pending",
           "SX3 IntC: unchanged confirmed files and a pending file are not marked again (\(same.error ?? ""))")
    // the notes run rewrites the notes after the confirm: other bytes, other size
    fm.createFile(atPath: abs(notes), contents: Data("Mike and Emily, rewritten notes with more lines\n".utf8))
    let reg = WorkspaceService.register(files: [abs(call), abs(notes)], call: call, root: root, bridge: bridge)
    expect(reg.error == nil && reg.reclaimed == [notes] && reg.entries[notes]?.state == "pending" && reg.entries[call]?.state == "confirmed",
           "SX3 IntC: a file rewritten after its confirm is registered pending again (\(reg.reclaimed))")
    expect(reg.entries[notes]?.call == call, "SX3 IntC: the file pending again stays with its call")
    // an edit nobody registers (the call page) is found by the pass's refresh
    fm.createFile(atPath: abs(other), contents: Data("Mike and Emily, an edit on the call page\n".utf8))
    let ref = WorkspaceService.refresh(root: root, bridge: bridge)
    expect(ref.error == nil && ref.reclaimed == [other] && ref.entries[other]?.state == "pending",
           "SX3 IntC: the pass's refresh turns a rewritten confirmed file pending (\(ref.error ?? "") \(ref.reclaimed))")
    let wipe = WorkspaceService.wipeCall(other, root: root, bridge: bridge)
    expect(wipe.wiped.isEmpty && fm.fileExists(atPath: abs(other)), "SX3 IntC: the rewritten file is never wiped as confirmed")
    expect(WorkspaceService.refresh(root: support.appendingPathComponent("absent").path, bridge: bridge) == .init(),
           "SX3 IntC: no workspace yet, nothing to refresh")
}

/// (2) through the core: the app's wipe candidates, then `wipe_call`, remove only the fully confirmed call.
func sx3IntCWipeOnlyConfirmed(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = intcTemp("wipe")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let a = "orbit/live/2026-12-16-a/a.app.md", a2 = "orbit/video/a.recording.m4a"
    let aq = "orbit/live/2026-12-16-a/.work/a.app.quality.json"        // PB-367: the call's quality file, confirmed too
    let b = "orbit/live/2026-12-16-b/b.app.md", b2 = "orbit/live/2026-12-16-b/b.app.notes.md", prep = "orbit/prep/next.md"
    var sizes: [String: Int] = [:]
    for rel in [a, a2, aq, b, b2, prep] {
        let f = (root as NSString).appendingPathComponent(rel)
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        let d = Data(rel == aq ? "{\"judge\": {\"state\": \"done\"}}\n".utf8 : "text of \(rel)\n".utf8)   // PB-367: a final quality file
        fm.createFile(atPath: f, contents: d)
        sizes[rel] = d.count
    }
    func entry(_ state: String, _ c: String, _ rel: String) -> [String: Any] {
        ["state": state, "hmac_plain": state == "pending" ? NSNull() : "h" as Any, "object_id": NSNull(), "call": c,
         "prepared_at": Date().timeIntervalSince1970, "updated_at": Date().timeIntervalSince1970, "rev": 1, "size": sizes[rel] ?? 0, "mtime_ns": NSNull()]
    }
    let doc: [String: Any] = ["version": 1, "entries": [a: entry("confirmed", a, a), a2: entry("confirmed", a, a2), aq: entry("confirmed", a, aq),
                                                        b: entry("confirmed", b, b),
                                                        b2: entry("pending", b, b2), prep: entry("downloaded", "next", prep)]]
    try? JSONSerialization.data(withJSONObject: doc).write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json")))
    let known = WorkspaceService.entries(root: root, bridge: bridge)
    let calls = WorkspaceService.confirmedCalls(known.entries)
    expect(known.error == nil && calls == [a], "SX3 IntC: only the fully confirmed call is a wipe candidate (\(calls))")
    for c in calls { _ = WorkspaceService.wipeCall(c, root: root, bridge: bridge) }
    let abs = { (rel: String) in (root as NSString).appendingPathComponent(rel) }
    expect(!fm.fileExists(atPath: abs(a)) && !fm.fileExists(atPath: abs(a2)) && !fm.fileExists(atPath: abs(aq)), "SX3 IntC: the confirmed call is wiped")
    expect(fm.fileExists(atPath: abs(b)) && fm.fileExists(atPath: abs(b2)) && fm.fileExists(atPath: abs(prep)),
           "SX3 IntC: a call with a waiting file and prepared material stay")
    let w = WorkspaceService.waiting(WorkspaceService.entries(root: root, bridge: bridge).entries)
    expect(w.files == 1 && w.calls == 1, "SX3 IntC: one file of one call still waits")
}

/// The wiring sits where the row says (the views and the engine are in the app target, read as source).
func sx3IntCSources() {
    let src = intcRepo.appendingPathComponent("app/Sources/LiveTips")
    func read(_ n: String) -> String { (try? String(contentsOf: src.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let py = read("PyTool.swift"), engine = read("CallEngine.swift"), home = read("HomeWindow.swift"), banner = read("SX3PendingBanner.swift")
    let pane = read("StorageSettingsPane.swift"), page = read("CallPage.swift"), row = read("ServerSyncRow.swift")
    expect(py.contains("WorkspaceService.project(ofDir: dir"), "SX3 IntC: PyTool.project(of:) finds the project of a workspace call")
    expect(engine.contains(".uploadPending(id:") && engine.contains("WorkspaceService.confirmedCalls(") && engine.contains("WorkspaceService.refresh(root:"),
           "SX3 IntC: the pass refreshes, uploads and wipes only fully confirmed calls")
    expect(engine.contains("NWPathMonitor()") && engine.contains("WorkspaceService.uploadEvery"),
           "SX3 IntC: a pass runs when the network comes back and every 5 minutes while anything waits")
    expect(engine.contains("func workspaceAfterCallWork() -> Bool"), "SX3 IntC: no pass while a call or its after-call work runs")
    expect(engine.contains("timeout: WorkspaceUploads.passTimeout") && engine.contains("static let passTimeout: Double = 7200"),
           "SX3 IntC: an upload pass is not cut at 120 seconds")
    expect(home.contains("SX3PendingBanner()") && banner.contains("pending.banner") && engine.contains("WorkspaceService.pendingBanner("), "SX3 IntC: the Home banner follows D7")
    expect(pane.contains("WorkspaceService.pendingLine(") && pane.contains("storage.overwritten.open") && pane.contains("activateFileViewerSelecting"),
           "SX3 IntC: Settings > Storage shows the waiting line and the replaced versions with Show in Finder")
    expect(pane.contains("StorageCopyRow.rows(projects: projects, sizes: data.copySizes)") && pane.contains("copySizes[slug] = StorageLocalStores.size(of:"),
           "SX3 IntC: the copy sizes are filled")
    expect(page.contains("SX3Service.shared.serverProjectID(for: p)") && page.contains(".onDisappear { remoteClose() }")
           && page.contains("remoteClose(); remoteOpenOwn()"), "SX3 IntC: the call page opens an M2 or M3 call from the server by its server id")
    expect(row.contains("WorkspaceService.pendingFiles(of:") && row.contains("if sync.offersSkip(file)"),
           "SX3 IntC: the call line shows its waiting files in M2 and M3")
}
