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
            // the path lookup may be forced (so its `done` is never dropped); the sheet itself is never force-read here
            expect(!body.contains("doc?.reload()") && !body.contains("loadAsync") && body.contains("doc?.syncIfChanged()"),
                   "PB-270: syncDoc does not force a sheet reload")
        } else { expect(false, "PB-270: syncDoc is there") }
        expect(view.contains("SheetFileWatcher(path: path)") && view.contains("func syncIfChanged()"), "PB-270: SheetDoc watches its file")
        // review 1: cards and rows take values and are skipped when equal; they no longer observe the whole doc
        expect(view.contains("struct SheetBlockCard: View, Equatable") && view.contains("struct SheetFactRow: View, Equatable"),
               "PB-270: block cards and fact rows are Equatable")
        expect(view.contains(".equatable().id(\"sheet-block-\" + b.id)"), "PB-270: the sheet tab wraps each card in .equatable()")
        for name in ["SheetBlockCard", "SheetFactRow", "SheetUndoRow"] {
            if let r = view.range(of: "struct \(name):") {
                let head = String(view[r.lowerBound...].prefix(300))
                expect(!head.contains("@ObservedObject var doc"), "PB-270: \(name) does not observe the whole SheetDoc")
            } else { expect(false, "PB-270: \(name) is there") }
        }
        expect(view.contains("if SheetSync.changed(self.sheet, loaded)") && view.contains("SheetSync.versionsChanged(self.versions, vers)"),
               "PB-270: SheetDoc assigns only a different value")
        expect(svc.contains("stored?.mtime != (m ?? .distantPast)") && !svc.contains("prevMtime != m { self.version += 1 }"),
               "PB-270: SheetCache bumps its version only for a changed file")
    }

    // 4. Review 1: a changed sheet changes the card inputs of the changed blocks only (criterion 3)
    do {
        let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("spikes/m0/tests/fixtures/sheet")
        guard let base = try? MeetingSheetIO.load(dir.appendingPathComponent("sales-intro-lumenfield.sheet.json").path) else {
            expect(false, "PB-270: sheet fixture"); return
        }
        typealias Inputs = [String: (block: SheetBlock, ctx: [String: SheetFactContext])]
        func inputs(_ s: MeetingSheet) -> Inputs {
            var out: Inputs = [:]
            for b in s.blocks { out[b.id] = (b, SheetFactContext.of(s, block: b)) }
            return out
        }
        func changedBlocks(_ a: MeetingSheet, _ b: MeetingSheet) -> Set<String> {
            let x = inputs(a), y = inputs(b)
            return Set(x.keys.filter { k in guard let l = x[k], let r = y[k] else { return true }; return l.block != r.block || l.ctx != r.ctx })
        }
        func edit(_ s: inout MeetingSheet, fact id: String, _ f: (inout SheetFact) -> Void) {
            for bi in s.blocks.indices { for fi in s.blocks[bi].facts.indices where s.blocks[bi].facts[fi].id == id { f(&s.blocks[bi].facts[fi]) } }
        }
        expect(changedBlocks(base, base).isEmpty, "PB-270: an equal sheet changes no card")

        var one = base
        edit(&one, fact: "f-funding") { $0.text = "Series B, 40 M" }
        expect(changedBlocks(base, one) == ["b-signals"], "PB-270: one edited fact changes its card only (got \(changedBlocks(base, one).sorted()))")

        var src = base
        if let i = src.sources.firstIndex(where: { $0.id == "s4" }) { src.sources[i].title = "Northwind case study" }
        expect(changedBlocks(base, src) == ["b-fit"], "PB-270: a renamed source changes only the cards citing it (got \(changedBlocks(base, src).sorted()))")

        var cross = base     // f-funding (signals) in conflict with f-case (fit): a change of the partner redraws the other card too
        edit(&cross, fact: "f-funding") { $0.status = .conflict; $0.conflictWith = ["f-case"] }
        var crossEdited = cross
        edit(&crossEdited, fact: "f-case") { $0.text = "Northwind: 30 % faster onboarding" }
        expect(changedBlocks(cross, crossEdited) == ["b-signals", "b-fit"], "PB-270: a conflict partner in another block changes both cards (got \(changedBlocks(cross, crossEdited).sorted()))")

        var was = base       // "was X": the older fact sits in the same block; its text shows under the newer one
        edit(&was, fact: "f-size-site") { $0.supersededBy = "f-size-li" }
        let ctxWas = SheetFactContext.of(was, was.fact(id: "f-size-li")!)
        expect(ctxWas.was?.id == "f-size-site" && ctxWas.wasSourceTitle == "Lumenfield - About", "PB-270: the context carries the replaced value and its source")
        expect(SheetFactContext.of(nil, base.fact(id: "f-case")!) == .empty, "PB-270: no sheet, an empty context")
    }
}
