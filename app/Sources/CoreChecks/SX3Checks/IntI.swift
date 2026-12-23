import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, row PB-122-int-I: the bugs the GUI test saw on Pacenote Dev 5011, steps 6 and 7.
// M: after a switch the call history kept the old paths of the call files. N: Replaced versions showed 0 bytes and the
// wrong folder. O: no notice said a changed copy was restored. P (engine, tests in test_sx3_int_i.py): the app's own late
// writes were taken for outside edits. Small: Get ready stayed at "0% Starting" after a failed preparation; a double click
// on New call opened two Get ready windows.
// CoreChecks links LiveTipsCore only, so the app-side rules are pinned as source contracts (the sx3IntHPlayback pattern);
// the Core functions they lean on are run here against real folders.
func sx3CheckIntI() async {
    sx3IntIHistoryPlaces()
    sx3IntIReplacedVersions()
    sx3IntIRestoreNotice()
    sx3IntISmall()
}

private func srcI(_ name: String) -> String {
    (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/" + name), encoding: .utf8)) ?? ""
}

private func tmpFolder(_ tag: String) -> URL {
    let d = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-inti-\(tag)-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
    return d
}

private func touch(_ path: String, _ text: String = "x") {
    try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    try? Data(text.utf8).write(to: URL(fileURLWithPath: path))
}

/// BUG M: a record points at an existing file after each switch (and a server project's record at the workspace form).
func sx3IntIHistoryPlaces() {
    let base = tmpFolder("places")
    defer { try? FileManager.default.removeItem(at: base) }
    let ws = base.appendingPathComponent("support/workspace").path
    let root = base.appendingPathComponent("orbit").path
    let call = "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync"
    let wsFile = ws + "/orbit/" + call + ".app.md", rootFile = root + "/" + call + ".app.md"
    let exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
    func place(_ m: StorageMode) -> [CallHistoryPlaces.Place] { [.init(root: root, folder: "orbit", mode: m)] }

    // M2 > M1 and M3 > M1 (`to_m1`): the files came from the server into the project folder; the workspace copy is wiped
    touch(rootFile); touch(root + "/" + call + ".app.notes.md"); touch(root + "/video/2026-12-17-2008-weekly-sync.recording.m4a")
    for mode in [StorageMode.local] {
        let t = CallHistoryPlaces.target(wsFile, places: place(mode), workspaceRoot: ws, exists: exists)
        expect(t == rootFile && t.map(exists) == true, "SX3 IntI: after the switch to M1 the record points at the file in the project folder (\(String(describing: t)))")
        let n = CallHistoryPlaces.target(t ?? "", places: place(mode), workspaceRoot: ws, exists: exists)
        expect(n == nil, "SX3 IntI: a record that already points at its file is left alone")
    }
    // M2 > M3 (`m2_to_m3`): the copy landed in the project folder
    let toCopy = CallHistoryPlaces.target(wsFile, places: place(.serverCopy), workspaceRoot: ws, exists: exists)
    expect(toCopy == rootFile && toCopy.map(exists) == true, "SX3 IntI: after the switch to M3 the record points at the copy in the project folder")
    // the notes and the recording the call page reads are derived from the record's path: they are next to it
    expect(exists(root + "/" + call + ".app.notes.md") && exists(RecordingFiles.folder(transcript: rootFile) + "/2026-12-17-2008-weekly-sync.recording.m4a"),
           "SX3 IntI: the notes and the recording of the call lie where the moved record says")

    // M3 > M2 (`m3_to_m2`) and M1 > M2 (`m1_to_m2`): no call file stays on the Mac, the record sits at the workspace path
    try? FileManager.default.removeItem(atPath: rootFile)
    let toServer = CallHistoryPlaces.target(rootFile, places: place(.server), workspaceRoot: ws, exists: exists)
    expect(toServer == wsFile && WorkspaceService.relative(toServer ?? "", root: ws) == "orbit/" + call + ".app.md",
           "SX3 IntI: a record of a project that is now on the server only is at the workspace path (the form the remote open reads)")
    expect(CallHistoryPlaces.target(toServer ?? "", places: place(.server), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: the workspace form is stable in M2")

    // nothing moves when it would point at nothing, or at a file that is not there yet
    touch(wsFile)
    expect(CallHistoryPlaces.target(wsFile, places: place(.local), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: a workspace file that is still there keeps its record")
    try? FileManager.default.removeItem(atPath: wsFile)
    expect(CallHistoryPlaces.target(wsFile, places: place(.local), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: no file in the project folder yet (expired or not downloaded): the record stays")
    touch(rootFile)
    expect(CallHistoryPlaces.target(rootFile, places: place(.local), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: an M1 record in the project folder is never touched")
    expect(CallHistoryPlaces.target(rootFile, places: place(.server), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: a file that is on disk keeps its record in any mode")
    let other = "/Users/example/elsewhere/live/2026-12-17-x/2026-12-17-2008-x.app.md"
    expect(CallHistoryPlaces.target(other, places: place(.server), workspaceRoot: ws, exists: exists) == nil, "SX3 IntI: a path of no project is left alone")
    let moves = CallHistoryPlaces.moves(files: [wsFile, wsFile, other], places: place(.local), workspaceRoot: ws, exists: exists)
    expect(moves == [CallLayout.Move(from: wsFile, to: rootFile)], "SX3 IntI: one move per path (\(moves.count))")

    // the app side: the scan reconciles before it reads the disk, a switch asks for a scan, a duplicate gives way
    let home = srcI("LiveTips/HomeData.swift"), svc = srcI("LiveTips/SX3Service.swift"), win = srcI("LiveTips/StorageSwitchWindow.swift")
    expect(home.contains("CallHistoryPlaces.moves(files:") && home.contains("let moves = Self.placeMoves(records: snapshot, reg: reg)")
           && home.contains("self.relocate(moves)") && home.contains("scanAgain"), "SX3 IntI: CallHistory.scan moves the records first, off the main thread, and never drops a scan asked during a scan")
    expect(svc.contains("CallHistory.shared.scan()") && win.contains("CallHistory.shared.scan()"), "SX3 IntI: the switch (the mode write and the window's end) asks for the scan")
    // PB-328 reverses the PB-122-int-I drop: the Mac's registry can read another account's mode (M1) while the call
    // still has its server copy, so a workspace path is kept without its file in any mode and opens from the server.
    expect(!home.contains("!CallSync.mode(of: p, flagOn: flagOn).onServer { return false }"),
           "SX3 IntI: (PB-328) the history no longer drops a workspace path because this Mac reads the project as M1")
    expect(CallHistoryPlaces.keepsWithoutFile(wsFile, project: "Orbit", places: [("Orbit", .local)], workspaceRoot: ws),
           "SX3 IntI: (PB-328) a wiped workspace call of a project this Mac reads as M1 stays in the history")
}

/// BUG N: Replaced versions reads the folder the engine writes to.
func sx3IntIReplacedVersions() {
    let support = tmpFolder("replaced")
    defer { try? FileManager.default.removeItem(at: support) }
    let over = StorageLocalStores.overwritten(in: support)
    expect(over.path == support.appendingPathComponent("sx3/overwritten").path, "SX3 IntI: Replaced versions is <support>/sx3/overwritten (\(over.path))")
    touch(over.path + "/project-one/live/2026-12-17-weekly-sync/notes.md.0123456789abcdef", String(repeating: "n", count: 700))
    expect(StorageLocalStores.size(of: over) == 700, "SX3 IntI: the size counts the engine's per-project folders")
    let host = (try? String(contentsOf: intcRepo.appendingPathComponent("spikes/m0/livetips_m0/sx3/host.py"), encoding: .utf8)) ?? ""
    expect(host.contains("session.support / \"sx3\" / \"overwritten\" / self.project_id"), "SX3 IntI: the engine's folder is the one the app reads")
    let pane = srcI("LiveTips/StorageSettingsPane.swift")
    expect(pane.contains("storage.overwritten.openFolder") && pane.contains("openReplacedFolder(data.overwrittenPath)") && pane.contains("createDirectory(atPath: path"),
           "SX3 IntI: Open folder opens the real folder and makes it first when nothing was replaced yet")
}

/// BUG O: one in-app notice per restore, with an Open action; several restores in a batch are one notice.
func sx3IntIRestoreNotice() {
    let over = tmpFolder("notice")
    defer { try? FileManager.default.removeItem(at: over) }
    let rel = "live/2026-12-17-weekly-sync/2026-12-17-2008-weekly-sync.app.notes.md"
    let older = over.path + "/p1/" + rel + ".aaaaaaaaaaaaaaaa", newer = over.path + "/p1/" + rel + ".bbbbbbbbbbbbbbbb"
    touch(older); touch(newer)
    try? FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSinceNow: -3600)], ofItemAtPath: older)
    touch(over.path + "/p1/" + rel + ".cccccccccccccccc.part")      // a half-written copy is never the kept version
    expect(M3Copy.asideFile(rel: rel, in: over.path) == newer, "SX3 IntI: Open goes to the newest kept version of the file")
    expect(M3Copy.asideFile(rel: "../x", in: over.path) == nil && M3Copy.asideFile(rel: "live/none.md", in: over.path) == nil, "SX3 IntI: no kept version, no path")
    let one = M3Copy.restoredSummary([.restored(file: rel, folder: over.path, days: 30)], overwritten: over.path)
    expect(one == M3Copy.RestoreSummary(key: "storage.m3.restored.notice", args: ["file": "2026-12-17-2008-weekly-sync.app.notes.md", "days": "30"], openPath: newer),
           "SX3 IntI: one restore: its file name, the days, Open on the kept version")
    let two = M3Copy.restoredSummary([.restored(file: rel, folder: over.path, days: 30), .restored(file: "live/b.md", folder: over.path, days: 30),
                                      .restored(file: rel, folder: over.path, days: 30)], overwritten: over.path)
    expect(two == M3Copy.RestoreSummary(key: "storage.m3.restored.several", args: ["n": "2", "days": "30"], openPath: over.path),
           "SX3 IntI: several restores in a batch are one notice with the count, Open on the folder")
    expect(M3Copy.restoredSummary([.syncedFolder], overwritten: over.path) == nil && M3Copy.restoredSummary([], overwritten: over.path) == nil, "SX3 IntI: nothing restored, no notice")
    let host = srcI("LiveTips/M3Host.swift"), center = srcI("LiveTips/NoticeCenter.swift")
    expect(!host.contains("UNUserNotificationCenter") && host.contains("NoticeCenter.post(") && host.contains(".open(s.openPath) : .finder(s.openPath)")
           && host.contains("M3Copy.restoredSummary(batches.take(project)"), "SX3 IntI: the restore is the app's own notice (not a system notification that needs permission), with Open")
    expect(center.contains("case open(String)") && center.contains("L(\"notice.open\")") && center.contains("NSWorkspace.shared.open(URL(fileURLWithPath: p))"), "SX3 IntI: the notice action Open opens the file")
    for key in ["storage.m3.restored.several", "storage.overwritten.openFolder", "notice.open"] {
        for lang in ["en", "uk"] {
            let raw = (try? Data(contentsOf: intcRepo.appendingPathComponent("app/Resources/i18n/\(lang).json"))).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] } ?? [:]
            expect(!(raw[key] ?? "").isEmpty && !(raw[key] ?? "").contains("\u{2014}"), "SX3 IntI: \(key) in \(lang), no em dash")
        }
    }
}

/// Small: Get ready shows why the preparation failed; one window for a double click on New call.
func sx3IntISmall() {
    expect(SheetJobFailureText.line(failure: "The server cannot be reached.", result: "x") == "The server cannot be reached."
           && SheetJobFailureText.line(failure: nil, result: "Stopped.") == "Stopped."
           && SheetJobFailureText.line(failure: "", result: "") == nil, "SX3 IntI: the failed server step's own reason is the job's failure")
    let job = srcI("LiveTips/MeetingSheetService.swift"), setup = srcI("LiveTips/CallSetup.swift")
    expect(job.contains("PrepRunner.shared.objectWillChange.sink") && job.contains("sawPrepRunning") && job.contains("Self.serverStepFailure(failure: f, result: pr.result)"),
           "SX3 IntI: the Get ready job follows the server step and ends with its reason")
    expect(setup.contains("if prepared == nil, let m = freshCall") && setup.contains("SheetPrepWindow.opening[m.id] != nil"), "SX3 IntI: a second click on New call brings the first window forward")
}
