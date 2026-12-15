import Foundation
import LiveTipsCore

/// PB-270: the upcoming call page does not publish or redraw for an unchanged Meeting Sheet file.
func sheetSyncPB270() {
    // 1. N syncs of an unchanged file publish nothing (before the fix every sync assigned: N publishes)
    do {
        var shown: String? = "sheet v1"
        var shownVersions: [(n: Int, path: String)] = [(1, "/tmp/example/v1.json")]
        var publishes = 0
        func sync(loaded: String?, versions: [(n: Int, path: String)]) {      // what SheetDoc.pull does
            if SheetSync.changed(shown, loaded) { shown = loaded; publishes += 1 }
            if SheetSync.versionsChanged(shownVersions, versions) { shownVersions = versions; publishes += 1 }
        }
        for _ in 0..<60 { sync(loaded: "sheet v1", versions: [(1, "/tmp/example/v1.json")]) }
        expect(publishes == 0, "PB-270: 60 syncs of an unchanged sheet publish 0 times (got \(publishes))")
        sync(loaded: "sheet v2", versions: [(1, "/tmp/example/v1.json")])
        expect(publishes == 1 && shown == "sheet v2", "PB-270: a changed sheet publishes once")
        sync(loaded: "sheet v2", versions: [(1, "/tmp/example/v1.json"), (2, "/tmp/example/v2.json")])
        expect(publishes == 2 && shownVersions.count == 2, "PB-270: a new version publishes once")
        sync(loaded: nil, versions: shownVersions)
        expect(publishes == 3 && shown == nil, "PB-270: a deleted sheet publishes once")
    }

    // 2. The stamp watch: baseline silent, then only a real move reports
    do {
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb270-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }
        let file = tmp.appendingPathComponent("sheet.json").path
        var w = SheetStampWatch()
        expect(!w.changed(FileStamp.probe(path: file)), "PB-270: the first look at a missing file is the baseline")
        expect(!w.changed(FileStamp.probe(path: file)), "PB-270: a file still missing reports nothing")
        try? Data("{}".utf8).write(to: URL(fileURLWithPath: file), options: .atomic)
        expect(w.changed(FileStamp.probe(path: file)), "PB-270: a file that appears reports once")
        var quiet = 0
        for _ in 0..<60 where w.changed(FileStamp.probe(path: file)) { quiet += 1 }
        expect(quiet == 0, "PB-270: 60 looks at an unchanged file report 0 changes (got \(quiet))")
        try? Data("{\"a\":1}".utf8).write(to: URL(fileURLWithPath: file), options: .atomic)
        expect(w.changed(FileStamp.probe(path: file)), "PB-270: an atomic rewrite reports")
        expect(!w.changed(.failed), "PB-270: a stat error reports nothing")
        try? FileManager.default.removeItem(atPath: file)
        expect(w.changed(FileStamp.probe(path: file)), "PB-270: a removed file reports")
    }

    // 3. Source guards: no 5 s forced sync, the watcher is wired, the cache does not bump for an unchanged file
    do {
        let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
        func src(_ n: String) -> String { (try? String(contentsOf: dir.appendingPathComponent(n), encoding: .utf8)) ?? "" }
        let page = src("UpcomingCallPage.swift"), view = src("MeetingSheetView.swift"), svc = src("MeetingSheetService.swift")
        expect(!page.contains("Timer.publish(every: 5,"), "PB-270: the page has no 5 s timer")
        if let r = page.range(of: "private func syncDoc()") {
            let body = String(page[r.lowerBound...].prefix(400))
            expect(!body.contains("force: true") && !body.contains("doc?.reload()"), "PB-270: syncDoc does not force a reload")
        } else { expect(false, "PB-270: syncDoc is there") }
        expect(view.contains("SheetFileWatcher(path: path)") && view.contains("func syncIfChanged()"), "PB-270: SheetDoc watches its file")
        expect(view.contains("if SheetSync.changed(self.sheet, loaded)") && view.contains("SheetSync.versionsChanged(self.versions, vers)"),
               "PB-270: SheetDoc assigns only a different value")
        expect(svc.contains("stored?.mtime != (m ?? .distantPast)") && !svc.contains("prevMtime != m { self.version += 1 }"),
               "PB-270: SheetCache bumps its version only for a changed file")
    }
}
