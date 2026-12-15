import CoreServices
import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T8 M3 host (breakdown 2.5, 3.1). Failing first: a deleted own file is never
// deleted on the server by itself. A fake engine pass lists an own file as gone from the folder; a recording fake of
// the server delete port counts every call. No pass, trigger or watcher event may call it; only Delete from server,
// pressed for that one listed file, does. Demo paths only, nothing real is touched.
func sx3CheckT8() async {
    await sx3T8OwnFileNeverDeletedByItself()
    await sx3T8KeepAndDelete()
    await sx3T8PassesThatChangeNothing()
    await sx3T8Inert()
    await sx3T8Coalesced()
    await sx3T8Notices()
    sx3T8Decode()
    sx3T8ReadOnly()
    sx3T8WatcherFilter()
    await sx3T8WatcherLive()
}

/// A fake engine and a recording fake of the server delete.
private final class T8Fake: @unchecked Sendable {
    let lock = NSLock()
    var results: [M3Copy.PassResult?] = []
    var last: M3Copy.PassResult? = M3Copy.PassResult()
    var triggers: [M3Copy.Trigger] = []
    var deletes: [String] = []
    var deleteAnswer = true
    var notices: [M3Copy.Notice] = []
    var lists: [[String]] = []
    /// true: the next pass waits inside the engine until `hold` is false again (`entered` says it is in there)
    var hold = false
    var entered = false

    func ports() -> M3CopyService.Ports {
        M3CopyService.Ports(
            runPass: { t in
                let r = self.lock.withLock { () -> M3Copy.PassResult? in
                    self.triggers.append(t)
                    self.entered = true
                    if !self.results.isEmpty { self.last = self.results.removeFirst() }
                    return self.last
                }
                while self.lock.withLock({ self.hold }) { try? await Task.sleep(nanoseconds: 10_000_000) }
                return r
            },
            deleteOnServer: { rel in self.lock.withLock { self.deletes.append(rel); return self.deleteAnswer } },
            notify: { n in self.lock.withLock { self.notices.append(n) } },
            removedChanged: { l in self.lock.withLock { self.lists.append(l) } })
    }
    var deleteCount: Int { lock.withLock { deletes.count } }
    var passCount: Int { lock.withLock { triggers.count } }
}

private func t8Service(_ f: T8Fake, mode: StorageMode = .serverCopy, flag: Bool = true, file: URL? = nil, root: String = "/tmp/t8-none") -> M3CopyService {
    M3CopyService(projectID: "northwind", root: root, mode: mode, flagOn: flag, overwrittenFolder: "/tmp/t8-overwritten/northwind",
                  choicesFile: file, ports: f.ports())
}

private func t8Gone(_ rels: [String]) -> M3Copy.PassResult { M3Copy.PassResult(ownStillOnServer: rels) }

private func t8TempDir(_ tag: String) -> URL {
    let d = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t8-\(tag)-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
    return d
}

/// The row's failing-first check.
func sx3T8OwnFileNeverDeletedByItself() async {
    let f = T8Fake()
    f.last = t8Gone(["notes/plan-for-emily.md"])
    let s = t8Service(f)
    _ = await s.appStarted()
    _ = await s.pass(.watcher)
    _ = await s.beforePreparation()
    for _ in 0..<5 { _ = await s.pass(.watcher) }
    expect(f.passCount == 8, "SX3 T8: every trigger ran a pass")
    expect(f.deleteCount == 0, "SX3 T8: a locally removed own file is never deleted on the server by a pass, a watcher event or the app start")
    expect(s.removed == ["notes/plan-for-emily.md"], "SX3 T8: it is listed as still on the server")
    expect(f.lists.first == ["notes/plan-for-emily.md"] && f.lists.count == 1, "SX3 T8: the view hears about the list once")
    // Delete from server is the only way, for that one listed file
    let unlisted = await s.deleteFromServer("notes/other.md")
    expect(!unlisted && f.deleteCount == 0, "SX3 T8: a file that is not listed is never deleted")
    let ok = await s.deleteFromServer("notes/plan-for-emily.md")
    expect(ok && f.deletes == ["notes/plan-for-emily.md"], "SX3 T8: Delete from server calls the server once for that file")
    expect(s.removed.isEmpty, "SX3 T8: a deleted file leaves the list")
    _ = await s.pass(.watcher)       // the engine still lists it (its record says uploaded)
    expect(s.removed.isEmpty && f.deleteCount == 1, "SX3 T8: the next pass neither lists it again nor deletes again")
    let twice = await s.deleteFromServer("notes/plan-for-emily.md")
    expect(!twice && f.deleteCount == 1, "SX3 T8: a second press deletes nothing more")
}

func sx3T8KeepAndDelete() async {
    let dir = t8TempDir("choices")
    defer { try? FileManager.default.removeItem(at: dir) }
    let file = dir.appendingPathComponent("own-removed.json")
    let f = T8Fake()
    f.last = t8Gone(["a/one.md", "b/two.pdf"])
    let s = t8Service(f, file: file)
    _ = await s.pass(.appStart)
    s.keep("a/one.md")
    expect(s.removed == ["b/two.pdf"] && f.deleteCount == 0, "SX3 T8: Keep removes the row and calls nothing on the server")
    s.keep("not/listed.md")
    expect(s.removed == ["b/two.pdf"], "SX3 T8: Keep of an unlisted file changes nothing")
    // a failed delete keeps the row
    f.deleteAnswer = false
    let failed = await s.deleteFromServer("b/two.pdf")
    expect(!failed && s.removed == ["b/two.pdf"], "SX3 T8: a failed delete keeps the row")
    // the choices survive a new start
    let s2 = t8Service(f, file: file)
    _ = await s2.pass(.appStart)
    expect(s2.removed == ["b/two.pdf"] && f.deleteCount == 1, "SX3 T8: Keep survives an app start")
    // the file is back in the folder: the old choice goes; removed again later, it is listed again
    f.last = t8Gone(["b/two.pdf"])
    _ = await s2.pass(.watcher)
    f.last = t8Gone(["a/one.md", "b/two.pdf"])
    _ = await s2.pass(.watcher)
    expect(s2.removed == ["a/one.md", "b/two.pdf"], "SX3 T8: a kept file that came back and was removed again is listed again")
    expect(f.deleteCount == 1, "SX3 T8: still no delete by itself")
}

/// A busy, refused or missing pass, and a pass with a bad path, change nothing.
func sx3T8PassesThatChangeNothing() async {
    let f = T8Fake()
    f.results = [t8Gone(["x/keep-me.md"]), M3Copy.PassResult(status: "busy"), M3Copy.PassResult(status: "refused", reason: "not_m3"), nil]
    let s = t8Service(f)
    _ = await s.pass(.appStart)
    for _ in 0..<3 { _ = await s.pass(.watcher) }
    expect(s.removed == ["x/keep-me.md"] && f.deleteCount == 0, "SX3 T8: busy, refused or no answer keep the list and delete nothing")
    f.last = t8Gone(["../outside.md", "/abs.md", "ok/file.md"])
    _ = await s.pass(.watcher)
    expect(s.removed == ["ok/file.md"], "SX3 T8: a path outside the folder never reaches a button")
    // a pass held by an unfinished switch to M1 lists no own file: the list and the choices stay
    let h = T8Fake()
    h.last = t8Gone(["k/kept.md", "d/deleted.md", "l/listed.md"])
    let hs = t8Service(h)
    _ = await hs.pass(.appStart)
    hs.keep("k/kept.md")
    _ = await hs.deleteFromServer("d/deleted.md")
    h.last = M3Copy.PassResult(reason: M3Copy.ownUploadHeld)
    _ = await hs.pass(.watcher)
    expect(hs.removed == ["l/listed.md"], "SX3 T8: a held pass keeps the list")
    h.last = t8Gone(["k/kept.md", "d/deleted.md", "l/listed.md"])
    _ = await hs.pass(.watcher)
    expect(hs.removed == ["l/listed.md"] && h.deleteCount == 1, "SX3 T8: after a held pass Keep and Delete still hold, no second delete")
}

func sx3T8Inert() async {
    let f = T8Fake()
    f.last = t8Gone(["a.md"])
    let off = t8Service(f, flag: false)
    let r1 = await off.pass(.appStart)
    let m2 = t8Service(f, mode: .server)
    let r2 = await m2.beforePreparation()
    let m1 = t8Service(f, mode: .local)
    let r3 = await m1.pass(.watcher)
    expect(r1 == .inert("flag_off") && r2 == .inert("not_m3") && r3 == .inert("not_m3") && f.passCount == 0,
           "SX3 T8: flag off, M1 or M2: no pass runs")
    expect(!off.startWatching() && !m2.startWatching() && !off.watching, "SX3 T8: no watcher outside M3 or with the flag off")
    let s = t8Service(f)
    _ = await s.pass(.appStart)
    s.update(mode: .server, flagOn: true)
    let after = await s.pass(.watcher)
    expect(after == .inert("not_m3") && f.passCount == 1 && s.removed == ["a.md"], "SX3 T8: leaving M3 stops the passes, the list stays")
}

/// Passes never overlap; triggers during a pass give one more pass, not one each.
func sx3T8Coalesced() async {
    let f = T8Fake()
    f.hold = true
    let s = t8Service(f)
    async let a = s.pass(.appStart)
    let end = Date().addingTimeInterval(10)
    while Date() < end, !f.lock.withLock({ f.entered }) { try? await Task.sleep(nanoseconds: 10_000_000) }
    var co = 0
    for _ in 0..<6 { if await s.pass(.watcher) == .coalesced { co += 1 } }
    f.lock.withLock { f.hold = false }
    _ = await a
    expect(co == 6, "SX3 T8: a trigger during a pass waits for it")
    expect(f.passCount == 2 && f.lock.withLock({ f.triggers }) == [.appStart, .watcher], "SX3 T8: six triggers during a pass give one follow-up pass")
    _ = await s.pass(.watcher)
    expect(f.passCount == 3, "SX3 T8: a later trigger runs again")
}

func sx3T8Notices() async {
    let r = M3Copy.PassResult(restored: ["live/a/notes.md": "changed", "live/a/sheet.md": "deleted", "live/b/brief.md": "renamed",
                                         "live/c/x.md": "changed"],
                              aside: ["live/a/notes.md": "/tmp/t8-overwritten/live/a/notes.md.0123"])
    let n = M3Copy.notices(r, folder: "/tmp/t8-overwritten", days: 30)
    expect(n == [.restored(file: "live/a/notes.md", folder: "/tmp/t8-overwritten", days: 30)],
           "SX3 T8: only a changed file saved aside gets storage.m3.restored (its text says the changed version is kept)")
    expect(M3Copy.notices(M3Copy.PassResult(status: "busy", restored: r.restored, aside: r.aside), folder: "f", days: 30).isEmpty,
           "SX3 T8: no notice from a pass that did not run")
    expect(n.first?.textKey == "storage.m3.restored" && Set(n.first?.args.keys.map { $0 } ?? []) == ["file", "folder", "days"]
           && n.first?.args["days"] == "30", "SX3 T8: the notice fills the placeholders of storage.m3.restored")
    expect(M3Copy.Notice.syncedFolder.textKey == "storage.m3.syncedFolder", "SX3 T8: the synced-folder text key")
    expect(M3Copy.syncedFolderNotice(mode: .serverCopy, folderSynced: true, alreadyShown: false) == .syncedFolder
           && M3Copy.syncedFolderNotice(mode: .serverCopy, folderSynced: true, alreadyShown: true) == nil
           && M3Copy.syncedFolderNotice(mode: .server, folderSynced: true, alreadyShown: false) == nil
           && M3Copy.syncedFolderNotice(mode: .serverCopy, folderSynced: false, alreadyShown: false) == nil,
           "SX3 T8: the synced-folder notice once, only for M3 in a synced folder")
    // the service hands the notice to the view
    let f = T8Fake()
    f.last = r
    let s = t8Service(f)
    _ = await s.pass(.watcher)
    expect(f.lock.withLock({ f.notices }) == [.restored(file: "live/a/notes.md", folder: "/tmp/t8-overwritten/northwind", days: 30)],
           "SX3 T8: a pass with a restore tells the person once")
}

func sx3T8Decode() {
    let json = #"{"status":"done","reason":null,"restored":{"live/a/notes.md":"changed","../x":"deleted"},"aside":{"live/a/notes.md":"/o/n.md.1"},"#
        + #""failed":{"live/b.md":"server_newer"},"uploaded":["notes/new.md",5],"own_failed":{"live/c.md":"pacenote_file_not_in_copy"},"#
        + #""own_still_on_server":["notes/gone.md","/etc/passwd","a/../b",""],"swept":[]}"#
    let r = M3Copy.PassResult.decode(Data(json.utf8))
    expect(r?.done == true && r?.restored == ["live/a/notes.md": "changed"] && r?.aside["live/a/notes.md"] == "/o/n.md.1"
           && r?.failed["live/b.md"] == "server_newer" && r?.uploaded == ["notes/new.md"] && r?.ownFailed.count == 1,
           "SX3 T8: the engine's result decodes, odd values dropped")
    expect(r?.ownStillOnServer == ["notes/gone.md"], "SX3 T8: only plain paths inside the folder are listed")
    expect(M3Copy.PassResult.decode(Data(#"{"restored":{}}"#.utf8)) == nil && M3Copy.PassResult.decode(Data("x".utf8)) == nil
           && M3Copy.PassResult.decode(Data(#"{"status":"busy"}"#.utf8))?.done == false, "SX3 T8: no status is no result; busy is not done")
    expect(M3Copy.safeRel("a/b.md") && !M3Copy.safeRel("a//b") && !M3Copy.safeRel("./a") && !M3Copy.safeRel("a\\b"), "SX3 T8: safe paths")
}

func sx3T8ReadOnly() {
    let dir = t8TempDir("ro")
    defer {
        if let e = FileManager.default.enumerator(atPath: dir.path) {
            for case let p as String in e { try? FileManager.default.setAttributes([.posixPermissions: 0o644], ofItemAtPath: dir.appendingPathComponent(p).path) }
        }
        try? FileManager.default.removeItem(at: dir)
    }
    let p = dir.appendingPathComponent("notes.md")
    try? Data("copy".utf8).write(to: p)
    expect(!M3Copy.isReadOnly(p.path), "SX3 T8: a new file is writable")
    expect(M3Copy.makeReadOnly(p.path) && M3Copy.isReadOnly(p.path), "SX3 T8: a copy file is made read-only")
    let h = FileHandle(forWritingAtPath: p.path)
    expect(h == nil, "SX3 T8: another app cannot open a read-only copy file for writing")
    try? h?.close()
    expect(!M3Copy.makeReadOnly(dir.appendingPathComponent("missing").path) && !M3Copy.isReadOnly(dir.appendingPathComponent("missing").path),
           "SX3 T8: a missing file is not read-only")
}

func sx3T8WatcherFilter() {
    typealias W = ProjectFolderWatcher
    let root = "/Users/example/Projects/Northwind"
    let created = UInt32(kFSEventStreamEventFlagItemCreated | kFSEventStreamEventFlagItemIsFile)
    let modified = UInt32(kFSEventStreamEventFlagItemModified | kFSEventStreamEventFlagItemIsFile)
    let removed = UInt32(kFSEventStreamEventFlagItemRemoved | kFSEventStreamEventFlagItemIsFile)
    let renamed = UInt32(kFSEventStreamEventFlagItemRenamed | kFSEventStreamEventFlagItemIsFile)
    let chmod = UInt32(kFSEventStreamEventFlagItemInodeMetaMod | kFSEventStreamEventFlagItemIsFile)
    let ro: (String) -> Bool = { _ in true }, rw: (String) -> Bool = { _ in false }
    expect(W.relevant(path: root + "/notes/new.md", flags: created, root: root, readOnlyNow: rw), "SX3 T8: a new own file asks for a pass")
    expect(W.relevant(path: root + "/live/2026-12-08-weekly/notes.md", flags: modified, root: root, readOnlyNow: ro), "SX3 T8: an edited copy file asks for a pass")
    expect(W.relevant(path: root + "/notes/gone.md", flags: removed, root: root, readOnlyNow: rw)
           && W.relevant(path: root + "/live/a.md", flags: renamed, root: root, readOnlyNow: rw), "SX3 T8: a removed or renamed file asks for a pass")
    expect(!W.relevant(path: root + "/.sx3-tmp/123-r.tmp", flags: created, root: root, readOnlyNow: rw), "SX3 T8: the engine's tmp folder is ignored")
    expect(W.relevant(path: root + "/live/.sx3-tmp-not/a.md", flags: created, root: root, readOnlyNow: rw), "SX3 T8: only the reserved folder itself is ignored")
    expect(!W.relevant(path: root + "/live/a.md", flags: chmod, root: root, readOnlyNow: ro), "SX3 T8: the engine making a file read-only is not a change (no loop)")
    expect(W.relevant(path: root + "/live/a.md", flags: chmod, root: root, readOnlyNow: rw), "SX3 T8: a copy file made writable again asks for a pass")
    expect(!W.relevant(path: "/Users/example/Projects/Northwind-old/a.md", flags: created, root: root, readOnlyNow: rw)
           && !W.relevant(path: root, flags: created, root: root, readOnlyNow: rw), "SX3 T8: outside the folder or the folder itself is not a file change")
    expect(W.relevant(path: "/", flags: UInt32(kFSEventStreamEventFlagMustScanSubDirs), root: root, readOnlyNow: rw), "SX3 T8: dropped events ask for a pass")
    expect(W.relevantPaths([root + "/.sx3-tmp/x", root + "/a.md"], flags: [created, created], root: root, readOnlyNow: rw) == [root + "/a.md"],
           "SX3 T8: a batch keeps only what asks for a pass")
    expect(W.rel(root + "/a/b.md", root: root + "/") == "a/b.md", "SX3 T8: a root with a trailing slash")
}

/// A real FSEvents stream on a temp folder: a new file is seen; the engine's tmp folder alone is not.
func sx3T8WatcherLive() async {
    let dir = t8TempDir("watch")
    defer { try? FileManager.default.removeItem(at: dir) }
    let lock = NSLock()
    var seen: [String] = []
    let w = ProjectFolderWatcher(root: dir.path, latency: 0.2) { paths in lock.withLock { seen += paths } }
    expect(w.start() && w.running, "SX3 T8: the watcher starts on the project folder")
    defer { w.stop() }
    try? await Task.sleep(nanoseconds: 500_000_000)
    try? FileManager.default.createDirectory(at: dir.appendingPathComponent(M3Copy.tmpDir), withIntermediateDirectories: true)
    try? Data("tmp".utf8).write(to: dir.appendingPathComponent(M3Copy.tmpDir + "/1-r.tmp"))
    try? await Task.sleep(nanoseconds: 1_500_000_000)
    expect(lock.withLock({ seen.isEmpty }), "SX3 T8: writes in the engine's tmp folder start no pass")
    try? Data("mine".utf8).write(to: dir.appendingPathComponent("notes-for-mike.md"))
    let end = Date().addingTimeInterval(10)
    while Date() < end, lock.withLock({ seen.isEmpty }) { try? await Task.sleep(nanoseconds: 50_000_000) }
    expect(lock.withLock({ seen.contains { $0.hasSuffix("/notes-for-mike.md") } }), "SX3 T8: a new file in the folder is seen")
    w.stop()
    expect(!w.running, "SX3 T8: the watcher stops")
    expect(!ProjectFolderWatcher(root: dir.appendingPathComponent("missing").path) { _ in }.start(), "SX3 T8: no folder, no watcher")
}
