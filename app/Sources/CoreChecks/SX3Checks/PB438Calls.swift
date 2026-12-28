import Foundation
import LiveTipsCore

// PB-438 (part 2): a move to the server registers the project's calls with no server row first. Found live by QA on
// 27.12: with Sync to Pacenote server off the calls had no row, the move never sent them and stopped "incomplete" at once.
// The pass is CallSyncService.registerForMove (network, not run here); these are its pure rules and the wiring in the
// sources. The core side (selection, order, failures, Continue, the fake server) is spikes/m0/tests/test_sx3_move_registers_pb438.py.

func sx3CheckPB438Calls() async {
    pb438cChoice()
    pb438cOrder()
    pb438cWords()
    pb438cReport()
    pb438cWiring()
    pb438cDisk()
    pb438cPlan()
    pb438cConfirm()
    pb438cLive()
}

private func state(_ change: (inout CallSync.State) -> Void) -> CallSync.State.ReadResult {
    var s = CallSync.State()
    change(&s)
    return .state(s)
}

func pb438cChoice() {
    expect(MoveCallRegistration.choice(.missing) == .send, "PB-438: a call with no sync record is sent by the move")
    expect(MoveCallRegistration.choice(state { _ in }) == .send, "PB-438: a record with no server id is sent by the move")
    expect(MoveCallRegistration.choice(state { $0.callID = "c1" }) == .synced, "PB-438: a call with its id is not sent again")
    expect(MoveCallRegistration.choice(state { $0.skip = true }) == .keptHere, "PB-438: Don't sync is never sent by the move")
    expect(MoveCallRegistration.choice(state { $0.removed = true }) == .keptHere
           && MoveCallRegistration.choice(state { $0.deletedElsewhere = true }) == .keptHere,
           "PB-438: a call removed from the server or deleted elsewhere is never sent by the move")
    expect(MoveCallRegistration.choice(.failed) == .waits, "PB-438: an unreadable record is never sent nor written over")
}

func pb438cOrder() {
    let root = "/Users/example/Pacenote/Orbit"
    let files = [root + "/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md",
                 root + "/live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md",
                 root + "/live/2026-01-02-1000-flat.app.md",
                 "/Users/example/Pacenote/Other/live/2026-01-01-x/2026-01-01-0900-x.app.md",
                 root + "/live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md"]
    let got = MoveCallRegistration.ordered(files, root: root).map { ($0 as NSString).lastPathComponent }
    expect(got == ["2026-01-02-1000-flat.app.md", "2026-08-03-0930-orbit-kickoff.app.md", "2026-12-17-1354-weekly-sync.app.md"],
           "PB-438: only this project's calls, any age, oldest first, each once: \(got)")
}

func pb438cWords() {
    for lang in ["en", "uk"] {
        let d = pb438cStrings(lang)
        for k in ["storage.migrate.callsFirst", "storage.migrate.registering", "storage.migrate.keptCalls", "storage.migrate.why.calls"] {
            expect(!(d[k] ?? "").isEmpty, "PB-438: \(lang) has \(k)")
        }
        expect(!(d["storage.migrate.why.calls"] ?? "").contains(lang == "en" ? "open the page" : "відкрийте сторінку"),
               "PB-438: the stop no longer sends the person to each call page (\(lang))")
        expect((d["storage.migrate.registering"] ?? "").contains("{done}") && (d["storage.migrate.registering"] ?? "").contains("{n}"),
               "PB-438: the progress line has its counts (\(lang))")
    }
    let p = MoveCallRegistration.progress(done: 2, total: 5)
    expect(p.key == "storage.migrate.registering" && p.args == ["done": "2", "n": "5"], "PB-438: the progress text")
    expect(MoveCallRegistration.keptCalls([]) == nil, "PB-438: no kept calls, no line")
    let six = (1...6).map { "2026-11-0\($0)-call" }
    expect(MoveCallRegistration.keptCalls(six)?.args["calls"] == " (2026-11-01-call, 2026-11-02-call, 2026-11-03-call, 2026-11-04-call, 2026-11-05-call, ...)"
           && MoveCallRegistration.keptCalls(six)?.args["n"] == "6", "PB-438: up to five kept calls are named")
}

func pb438cReport() {
    let o: [String: Any] = ["event": "state", "state": "done", "kept_here": 1, "kept_calls": ["2026-11-10-orbit-private"]]
    let line = (try? JSONSerialization.data(withJSONObject: o)) ?? Data()
    if case .state(_, _, let rep)? = SX3Engine.event(line) {
        expect(rep.keptCalls == ["2026-11-10-orbit-private"] && rep.keptHere == 1, "PB-438: the done event names the kept calls")
    } else {
        expect(false, "PB-438: the done event decodes")
    }
    let old = Data(#"{"calls":[],"callCount":0,"callFiles":0,"upload":1,"fetch":0,"keptHere":0}"#.utf8)
    expect((try? JSONDecoder().decode(SX3Engine.StopReport.self, from: old))?.upload == 1, "PB-438: a failure stored before still decodes")
}

func pb438cWiring() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let win = src("StorageSwitchWindow.swift"), svc = src("CallSyncService.swift")
    let reg = win.range(of: "CallSyncService.shared.registerForMove("), run = win.range(of: "let res = await Self.result(op)")
    expect(reg != nil && run != nil && reg!.lowerBound < run!.lowerBound, "PB-438: the calls are registered before the move's op is sent")
    expect(svc.contains("func registerForMove(") && svc.contains("_ = await run(t, project: p)") && svc.contains("CallWriteGate.auto(file: t, place: .server")
           && svc.contains("MoveCallRegistration.plan(") && svc.contains("MoveCallRegistration.projectCalls(root:"),
           "PB-438: the pass takes the calls from disk and uses the usual push, the deletion gate and the pure plan")
    let body = svc.components(separatedBy: "func registerForMove(").dropFirst().first?.components(separatedBy: "/// After a move").first ?? ""
    expect(!body.contains("serverSync") && !body.contains("syncs = "), "PB-438: the pass never changes the project's Sync switch")
    expect(!body.contains("CallHistory.shared.records.filter { !$0.hidden }"), "PB-438 review: the calls are not taken from the history")
    expect(win.contains("MoveCallRegistration.callsLeft(left)"), "PB-438 review: the window names each call that waits")
}

/// PB-438 review: the calls come from the project's folder on disk, both layouts, also a call this Mac's history does
/// not know; a prep, a renamed folder and another project are left out; an app transcript wins over a plain one.
func pb438cDisk() {
    let fm = FileManager.default
    let root = fm.temporaryDirectory.appendingPathComponent("pb438-\(UUID().uuidString)/Orbit").path
    defer { try? fm.removeItem(atPath: (root as NSString).deletingLastPathComponent) }
    func put(_ rel: String) {
        let p = (root as NSString).appendingPathComponent(rel)
        try? fm.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: p, contents: Data("[00:00:01] Mike (en): hello Emily\n".utf8))
    }
    put("live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md")
    put("live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.md")
    put("live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md")     // recorded by another computer
    put("live/2026-01-02-1000-flat.app.md")
    put("live/2026-12-17-weekly-sync/prep-2026-12-17-1354-weekly-sync.sheet.md")
    put("live/renamed-folder/2026-02-01-0900-y.app.md")
    let got = MoveCallRegistration.projectCalls(root: root).map { ($0 as NSString).lastPathComponent }
    expect(got == ["2026-01-02-1000-flat.app.md", "2026-08-03-0930-orbit-kickoff.app.md", "2026-12-17-1354-weekly-sync.app.md"],
           "PB-438 review: the project's calls on disk, both layouts, oldest first, each once: \(got)")
}

/// PB-438 review: one rule with Windows: a hidden call with no row is kept here and named, never sent; an unreadable
/// record waits with its reason; each call that waits gets a line with what to do.
func pb438cPlan() {
    let a = "/p/live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md"
    let b = "/p/live/2026-11-10-orbit-private/2026-11-10-1100-orbit-private.app.md"
    let c = "/p/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md"
    let d = "/p/live/2026-12-18-retro/2026-12-18-1000-retro.app.md"
    let plan = MoveCallRegistration.plan([a, b, c, d], hidden: [a]) { t in
        let r: CallSync.State.ReadResult = t == b ? state({ $0.skip = true }) : t == d ? .failed : .missing
        return r
    }
    expect(plan.send == [c], "PB-438 review: only the call to send is sent: \(plan.send)")
    expect(plan.kept == ["2026-08-03-orbit-kickoff", "2026-11-10-orbit-private"], "PB-438 review: hidden and Don't sync are kept and named")
    expect(plan.waiting == [.init(call: "2026-12-18-retro", why: "state_unreadable")], "PB-438 review: an unreadable record waits, named")
    let lines = MoveCallRegistration.callsLeft((1...7).map { .init(call: "2026-11-0\($0)-call", why: $0 == 1 ? "offline" : "brand_new") })
    expect(lines.count == 6 && lines[0].key == "storage.migrate.callLeft.offline" && lines[1].key == "storage.migrate.callLeft.not_registered"
           && lines[5].key == "storage.migrate.callLeftMore" && lines[5].args["n"] == "2", "PB-438 review: up to five lines, then the count")
    for lang in ["en", "uk"] {
        let s = pb438cStrings(lang)
        for w in ["offline", "not_registered", "stopped", "empty", "no_file", "not_allowed", "state_unreadable"] {
            expect((s["storage.migrate.callLeft." + w] ?? "").contains("{call}"), "PB-438 review: \(lang) names the call for \(w)")
        }
        expect((s["storage.migrate.callLeftMore"] ?? "").contains("{n}"), "PB-438 review: \(lang) has the count of the rest")
        expect((s["storage.migrate.callLeft.error"] ?? "").contains("{text}"), "PB-438 review: \(lang) shows the sync's own words")
    }
    let own = MoveCallRegistration.callsLeft([.init(call: "2026-11-01-call", why: "not_registered", text: "Private calls are off")])
    expect(own.first?.key == "storage.migrate.callLeft.error" && own.first?.args["text"] == "Private calls are off",
           "PB-438 review: a call the server refused says the sync's own reason, not the connection")
    let list = (try? JSONSerialization.jsonObject(with: MoveCallRegistration.hiddenList(["/p/b.app.md", "/p/a.app.md", "/p/a.app.md"]))) as? [String: Any]
    expect(((list?["calls"] as? [[String: String]]) ?? []).map { $0["file"] ?? "" } == ["/p/a.app.md", "/p/b.app.md"],
           "PB-438 review: the hidden list the worker reads is the core's shape, each call once")
    let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let svc = (try? String(contentsOf: here.appendingPathComponent("LiveTips/CallSyncService.swift"), encoding: .utf8)) ?? ""
    expect(svc.contains("MoveCallRegistration.hiddenList(") && svc.contains("hidden-calls.json"),
           "PB-438 review: the Mac gives the worker its hidden calls before the move")
}

/// PB-438 review r3: the Mac's confirmation says that the calls go to the server first, for every move to the server and
/// whatever the folder (the M2 text is hidden in a synced or unknown folder), and the screen shows it.
func pb438cConfirm() {
    let dry = MigrationDryRun(files: 120, bytes: 2_400_000_000, recordingBytes: 2_100_000_000, excluded: [], removeFiles: 0, removeBytes: 0)
    for target in [StorageMode.server, .serverCopy] {
        for folder in [CloudFolder.Verdict.notSynced, .unknown, .synced(.googleDrive)] {
            let s = StorageMigrationScreen(project: "Orbit", target: target, folder: folder, dryRun: dry)
            expect(s.callsFirst == MigrationText("storage.migrate.callsFirst"),
                   "PB-438 review: the confirmation of a move to \(target) in \(folder) says the calls go first")
        }
        let running = StorageMigrationScreen(project: "Orbit", target: target, folder: .notSynced, dryRun: dry,
                                             phase: .running(done: 1, total: 120, fraction: 0.01))
        expect(running.callsFirst == nil, "PB-438 review: the line is part of the confirmation only")
    }
    expect(StorageMigrationScreen(project: "Orbit", target: .local, folder: .notSynced, dryRun: dry).callsFirst == nil,
           "PB-438 review: a move back to this computer sends no call")
    let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let view = (try? String(contentsOf: here.appendingPathComponent("LiveTips/StorageMigrationView.swift"), encoding: .utf8)) ?? ""
    expect(view.contains("screen.callsFirst"), "PB-438 review: the migration screen shows the calls line")
    let batch = (try? String(contentsOf: here.appendingPathComponent("LiveTips/StorageMoveListWindow.swift"), encoding: .utf8)) ?? ""
    expect(batch.contains("L(\"storage.moveList.callsFirst\")"), "PB-438 review: the window that moves all projects says the calls go first too")
    for lang in ["en", "uk"] {
        let s = pb438cStrings(lang)
        expect(!(s["storage.moveList.callsFirst"] ?? "").isEmpty, "PB-438 review: \(lang) has the batch window's calls line")
        expect(!(s["storage.failed.step.calls"] ?? "").contains(lang == "en" ? "open the page" : "відкрийте сторінку"),
               "PB-438 review: Settings no longer sends the person to each call page (\(lang))")
        expect((s["storage.migrate.callLeft.active"] ?? "").contains("{call}"), "PB-438 review: \(lang) names a call that is still written")
    }
}

/// PB-438 review r3: the Mac holds the call that is recorded or finished now, as Windows holds its active call.
func pb438cLive() {
    let app = "/p/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.app.md"
    let plain = "/p/live/2026-12-17-weekly-sync/2026-12-17-1354-weekly-sync.md"
    let other = "/p/live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md"
    expect(!MoveCallRegistration.isLive(app, callOn: false, lastFile: app), "PB-438 review: no call runs, nothing is held")
    expect(MoveCallRegistration.isLive(app, callOn: true, lastFile: plain) && MoveCallRegistration.isLive(app, callOn: true, lastFile: app),
           "PB-438 review: the call being written is held, also by its plain transcript")
    expect(!MoveCallRegistration.isLive(other, callOn: true, lastFile: plain), "PB-438 review: another call still goes")
    expect(MoveCallRegistration.isLive(other, callOn: true, lastFile: nil), "PB-438 review: a call runs, its file unknown: every call waits")
    expect(MoveCallRegistration.callsLeft([.init(call: "2026-12-17-weekly-sync", why: "active")]).first?.key == "storage.migrate.callLeft.active",
           "PB-438 review: a held call says to press Continue after it ends")
    let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let svc = (try? String(contentsOf: here.appendingPathComponent("LiveTips/CallSyncService.swift"), encoding: .utf8)) ?? ""
    expect(svc.contains("MoveCallRegistration.isLive(t, callOn:"), "PB-438 review: the pass asks before each call")
}

private func pb438cStrings(_ lang: String) -> [String: String] {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let url = root.appendingPathComponent("../Resources/i18n/\(lang).json").standardizedFileURL
    guard let d = try? Data(contentsOf: url), let o = try? JSONSerialization.jsonObject(with: d) as? [String: String] else { return [:] }
    return o
}
