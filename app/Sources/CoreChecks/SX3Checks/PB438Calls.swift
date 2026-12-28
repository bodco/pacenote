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
           && svc.contains("MoveCallRegistration.choice("), "PB-438: the pass uses the usual push, the deletion gate and the pure choice")
    let body = svc.components(separatedBy: "func registerForMove(").dropFirst().first?.components(separatedBy: "/// After a move").first ?? ""
    expect(!body.contains("serverSync") && !body.contains("syncs = "), "PB-438: the pass never changes the project's Sync switch")
}

private func pb438cStrings(_ lang: String) -> [String: String] {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let url = root.appendingPathComponent("../Resources/i18n/\(lang).json").standardizedFileURL
    guard let d = try? Data(contentsOf: url), let o = try? JSONSerialization.jsonObject(with: d) as? [String: String] else { return [:] }
    return o
}
