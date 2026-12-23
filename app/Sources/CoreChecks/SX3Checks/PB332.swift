import Foundation
import LiveTipsCore

// PB-332: one workspace file stayed "waiting" and the upload pass ran every 5 minutes without end. The core held some
// pending files without a word while every count (here and in the worker's pending_summary) still said waiting. Now the
// pass writes why on the file's entry (`upload` note): a file that must not go up is never counted, one that keeps failing
// backs off up to an hour and counts as not synced. Failing first: on the base the counts below say 8 waiting, the entry
// has no `upload`, and the pass has no retry kick. The Python side is spikes/m0/tests/test_sx3_waiting_pb332.py.
func sx3CheckPB332() async {
    pb332Parity()
    pb332Folders()
    pb332RetryAndLine()
    pb332LogItems()
    pb332Sources()
    pb332Texts()
    if let bridge = intcBridge() { pb332Bridge(bridge) }
    else { expect(false, "SX3 PB332: no candidate Python could import livetips_m0.sx3.workspace; the bridge check did not run") }
}

private func pbUp(_ reason: String?, retryAt: Double? = nil, kind: String? = nil, callID: String? = nil) -> WorkspaceService.Upload {
    WorkspaceService.Upload(kind: kind, callID: callID, reason: reason, retryAt: retryAt, tries: reason == nil ? 0 : 1)
}

/// The same entries as test_the_count_matches_the_swift_rule: 2 waiting, 2 not synced, the rest never counted.
func pb332Entries() -> [String: WorkspaceService.Entry] {
    [
        "orbit/live/a/x.app.md": .init(state: "pending", preparedAt: 1),
        "orbit/Budget/plan.csv": .init(state: "pending", preparedAt: 2, upload: pbUp(nil)),
        "orbit/live/a/x.app.notes.md": .init(state: "pending", upload: pbUp("call_not_synced", retryAt: 1)),
        "orbit/live/a/z.md": .init(state: "pending", upload: pbUp("not_found")),
        "orbit/live/a/.work/s.txt": .init(state: "pending", upload: pbUp("not_in_archive")),
        "orbit/live/a/.work/x.app.voices.json": .init(state: "pending"),
        "orbit/live/a/.work/x.app.prompts.json.lock": .init(state: "pending"),
        "orbit/gone.csv": .init(state: "pending", upload: pbUp("missing")),
        "orbit/.work/old.json": .init(state: "pending", upload: pbUp("no_call_folder")),
        "orbit/live/a/x.app.clean.md": .init(state: "confirmed"),
    ]
}

func pb332Parity() {
    let e = pb332Entries()
    let w = WorkspaceService.waiting(e)
    expect(WorkspaceService.waitingEntries(e, serverFolders: nil).count == 2 && w.files == 2,
           "SX3 PB332: the same waiting count as the core's pending_summary (2, got \(WorkspaceService.waitingEntries(e, serverFolders: nil).keys.sorted()))")
    expect(WorkspaceService.notSyncedEntries(e, serverFolders: nil).count == 2 && w.notSynced == 2, "SX3 PB332: 2 not synced, as the core")
    expect(WorkspaceService.isWorkLock("orbit/live/a/.work/x.lock") && !WorkspaceService.isWorkLock("orbit/.work/x.lock")
           && !WorkspaceService.isWorkLock("orbit/yarn.lock"), "SX3 PB332: a lock in a call's .work is never sent, as the core's is_work_lock on the project path")
    expect(WorkspaceService.pendingFolders(["orbit/gone.csv": .init(state: "pending", upload: pbUp("missing", retryAt: 1))], now: 10).isEmpty,
           "SX3 PB332: a project whose only pending file is gone is not asked for again")
    let held = ["orbit/a.md": WorkspaceService.Entry(state: "pending", upload: pbUp("not_found", retryAt: 100))]
    expect(WorkspaceService.pendingFolders(held, now: 99).isEmpty && WorkspaceService.pendingFolders(held, now: 100) == ["orbit"],
           "SX3 PB332: a project whose only file keeps failing is asked for again once its retry is due, not before")
    expect(WorkspaceService.pendingFiles(of: "c", ["orbit/a.md": .init(state: "pending", call: "c", upload: pbUp("not_found")),
                                                   "orbit/b.md": .init(state: "pending", call: "c"),
                                                   "orbit/g.md": .init(state: "pending", call: "c", upload: pbUp("missing"))]) == 2,
           "SX3 PB332: the call page counts its waiting and not synced files, so the call never reads as on the server")
    expect(WorkspaceService.pendingLine(WorkspaceService.Waiting(files: 1, notSynced: 2)).args == ["n": "3"],
           "SX3 PB332: Settings counts the not synced files among those only on this Mac")
}

func pb332Folders() {
    var e = pb332Entries()
    e["local1/notes.md"] = .init(state: "pending", preparedAt: 3)          // a local project's (or another account's) folder
    expect(WorkspaceService.waitingEntries(e, serverFolders: ["orbit"]).count == 2 && WorkspaceService.waitingEntries(e, serverFolders: nil).count == 3,
           "SX3 PB332: a folder of no project kept on the server is never counted")
    let saved = WorkspaceService.serverFolders
    WorkspaceService.serverFolders = ["orbit"]
    expect(WorkspaceService.waiting(e).files == 2, "SX3 PB332: the counts follow the folders the pass set")
    WorkspaceService.serverFolders = saved
}

func pb332RetryAndLine() {
    let t0 = 1_800_000_000.0
    var e = pb332Entries()
    e["orbit/live/a/x.app.notes.md"]?.upload?.retryAt = t0 + 1200
    e["orbit/live/a/z.md"]?.upload?.retryAt = t0 + 600
    e["orbit/live/a/.work/s.txt"]?.upload?.retryAt = t0 + 60                 // not_in_archive never schedules a pass
    expect(WorkspaceService.nextRetry(e, serverFolders: nil) == t0 + 600, "SX3 PB332: the next pass is due at the earliest retry")
    let quiet = e.filter { $0.value.upload?.reason == nil ? false : true }
    expect(WorkspaceService.waiting(quiet).files == 0, "SX3 PB332: with only held files nothing waits, so the 5 minute pass ends")
    expect(WorkspaceService.nextRetry(["orbit/gone.csv": .init(state: "pending", upload: pbUp("missing", retryAt: t0))], serverFolders: nil) == nil,
           "SX3 PB332: a file that must not go up never schedules a pass")
    let line = WorkspaceService.notSyncedLine(e)
    expect(line?.key == "storage.notSynced.now" && line?.args == ["n": "2"] && line?.reasonKey == "storage.notSynced.reason.call_not_synced",
           "SX3 PB332: the banner says not synced with the reason (\(String(describing: line)))")
    let odd = ["orbit/a.md": WorkspaceService.Entry(state: "pending", upload: pbUp("storage_refused"))]
    expect(WorkspaceService.notSyncedLine(odd)?.reasonKey == "storage.notSynced.reason.other", "SX3 PB332: an unknown code reads as a generic reason")
    expect(WorkspaceService.notSyncedLine(["orbit/a.md": .init(state: "pending")]) == nil, "SX3 PB332: no line when nothing is held")
}

func pb332LogItems() {
    let t0 = 1_800_000_000.0, cid = "0f8fad5b-d9cb-469f-a165-70867728950e"
    var e = pb332Entries()
    e["orbit/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md"] = .init(state: "pending",
        upload: pbUp("call_not_synced", retryAt: t0 + 300, kind: "transcript_app", callID: cid))
    e["orbit/live/a/y.md"] = .init(state: "pending", upload: pbUp("checksum_mismatch", kind: "notes/../Emily weekly", callID: "live/2026 weekly"))
    let s = WorkspaceService.waitingItems(e, folder: "orbit", now: t0)
    expect(s.contains("transcript_app call=\(cid) call_not_synced retry_in=300s") && s.contains("file project queued")
           && s.contains("file project not_found") && s.contains("file project checksum_mismatch") && !s.contains("not_in_archive"),
           "SX3 PB332: each waiting or not synced item has its kind, its call or project and a reason code (\(s))")
    expect(!s.contains("weekly") && !s.contains("Emily") && !s.contains("/") && !s.contains("missing") && !s.contains("never_sent"),
           "SX3 PB332: no file name, title or path in the log items, and no file that must not go up (\(s))")
    expect(WorkspaceService.waitingItems(e, folder: "other", now: t0).isEmpty, "SX3 PB332: only the project's own items")
}

func pb332Sources() {
    let engine = (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    let pass = engine.range(of: "func workspaceUploadPass").map { String(engine[$0.lowerBound...]) } ?? ""
    expect(pass.contains("WorkspaceService.serverFolders = Set(") && pass.contains("$0.storageMode.onServer"),
           "SX3 PB332: the pass names the folders of the projects kept on the server")
    expect(pass.contains("project=\\(sid)") && pass.contains("WorkspaceService.waitingItems(") && pass.contains("not_synced=\\(held)"),
           "SX3 PB332: the pass's log line names the project's server id and its items")
    expect(pass.contains("WorkspaceService.nextRetry(ended)") && pass.contains("min(3600, max(WorkspaceService.uploadEvery,"),
           "SX3 PB332: with nothing waiting the next pass is the earliest retry, never later than an hour")
    let banner = (try? String(contentsOf: intcRepo.appendingPathComponent("app/Sources/LiveTips/SX3PendingBanner.swift"), encoding: .utf8)) ?? ""
    expect(banner.contains("WorkspaceService.notSyncedLine(pending.entries)") && banner.contains("held.reasonKey"),
           "SX3 PB332: the Home banner shows the not synced files with their reason")
}

func pb332Texts() {
    let dir = intcRepo.appendingPathComponent("app/Resources/i18n")
    func load(_ l: String) -> [String: String] {
        guard let d = try? Data(contentsOf: dir.appendingPathComponent("\(l).json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    let en = load("en"), uk = load("uk")
    let keys = ["storage.notSynced.now"] + ["call_not_synced", "flagged", "voices_not_saved", "other"].map { "storage.notSynced.reason." + $0 }
    for k in keys {
        let a = en[k] ?? "", b = uk[k] ?? ""
        expect(!a.isEmpty && !b.isEmpty && !a.contains("\u{2014}") && !b.contains("\u{2014}"), "SX3 PB332: \(k) in EN and UK, no em dash")
    }
    expect(en["storage.notSynced.now"]?.contains("{n}") == true && uk["storage.notSynced.now"]?.contains("{n}") == true, "SX3 PB332: the count is in both")
}

/// Through the core: the `upload` note the pass writes reaches the app's entries as it is, and the counts follow it.
func pb332Bridge(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = intcTemp("pb332")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    try? fm.createDirectory(atPath: root, withIntermediateDirectories: true)
    let waitingNote: [String: Any] = ["state": "pending", "call": NSNull(), "prepared_at": 1.0]
    let failing: [String: Any] = ["kind": "notes_app", "call_id": NSNull(), "reason": "call_not_synced", "retry_at": 1_800_000_300.0, "tries": 1]
    let gone: [String: Any] = ["kind": NSNull(), "call_id": NSNull(), "reason": "missing", "retry_at": NSNull(), "tries": 0]
    let ents: [String: Any] = ["orbit/live/a/x.app.md": waitingNote,
                               "orbit/live/a/x.app.notes.md": ["state": "pending", "upload": failing] as [String: Any],
                               "orbit/gone.csv": ["state": "pending", "upload": gone] as [String: Any]]
    let doc: [String: Any] = ["version": 1, "entries": ents]
    if let d = try? JSONSerialization.data(withJSONObject: doc) {
        fm.createFile(atPath: (root as NSString).appendingPathComponent("manifest.json"), contents: d)
    }
    let r = WorkspaceService.entries(root: root, bridge: bridge)
    let note = r.entries["orbit/live/a/x.app.notes.md"]?.upload
    expect(r.error == nil && note == WorkspaceService.Upload(kind: "notes_app", reason: "call_not_synced", retryAt: 1_800_000_300, tries: 1),
           "SX3 PB332: the note reaches the app (\(String(describing: note)))")
    let w = WorkspaceService.waiting(r.entries)
    expect(w.files == 1 && w.notSynced == 1, "SX3 PB332: one waiting, one not synced, the gone file not counted (\(w))")
    // the gone file arrives (the recorder marks a path before its bytes): the refresh before the pass makes it wait again
    let gonePath = (root as NSString).appendingPathComponent("orbit/gone.csv")
    try? fm.createDirectory(atPath: (gonePath as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: gonePath, contents: Data("a,b\n".utf8))
    let after = WorkspaceService.refresh(root: root, bridge: bridge)
    expect(after.error == nil && after.entries["orbit/gone.csv"]?.upload == nil && WorkspaceService.waiting(after.entries).files == 2
           && WorkspaceService.pendingFolders(after.entries) == ["orbit"],
           "SX3 PB332: a held missing file that is there now waits again and its project is asked for (\(String(describing: after.error)))")
}
