import Foundation
import LiveTipsCore

// PB-372: after "Use this for all my projects" a floating "Check before moving" window opened for each listed project at
// every start, with no reason, no count and no way to stop. Now no move window opens by itself, Settings > Storage has
// one quiet line with the count, one list lets the person tick the projects to go on with, Stop asking clears the list,
// and a window opened from the list says "n of total" and goes back to the list when it is closed.
// Failing first: on the base `StorageMoveList` does not exist, and `showAtStart` calls `nextFirstRunMove()`.
func sx3CheckPB372() async {
    pb372Rows()
    pb372Run()
    pb372Sources()
    pb372Texts()
}

private func pb372Known(_ slug: String, _ mode: StorageMode = .local) -> StorageMoveList.Known {
    StorageMoveList.Known(slug: slug, name: slug.capitalized, mode: mode)
}

func pb372Rows() {
    let projects = [pb372Known("mike"), pb372Known("emily"), pb372Known("orbit", .server), pb372Known("north")]
    // an older version saved this array: kept in its order; a slug that is gone, already in the target or doubled is not listed
    let saved = ["emily", "gone", "orbit", "mike", "emily"]
    let rows = StorageMoveList.rows(pending: saved, projects: projects, target: .server)
    expect(rows.map(\.slug) == ["emily", "mike"], "PB-372: the list shows the waiting projects once each, in the saved order")
    expect(rows.allSatisfy { $0.target == .server } && rows.map(\.from) == [.local, .local], "PB-372: each row has its target")
    expect(StorageMoveList.rows(pending: saved, projects: projects, target: nil).isEmpty, "PB-372: without a default there is nothing to list")
    expect(StorageMoveList.rows(pending: [], projects: projects, target: .server).isEmpty, "PB-372: an empty list has no rows")
    // the count of the quiet line is the count of the list screen
    expect(rows.count == 2, "PB-372: the quiet line counts the rows")
    // ticking: only listed slugs, in list order
    expect(StorageMoveList.selected(rows, ticked: ["mike", "nobody"]) == ["mike"], "PB-372: a ticked slug that is not listed is ignored")
    expect(StorageMoveList.selected(rows, ticked: ["mike", "emily"]) == ["emily", "mike"], "PB-372: ticked projects keep the list order")
    expect(StorageMoveList.selected(rows, ticked: []).isEmpty, "PB-372: nothing ticked, nothing to go on with")
    // closing: a move that happened leaves the saved list, anything else keeps it
    expect(StorageMoveList.pending(saved, afterClosing: "mike", moved: true) == ["emily", "gone", "orbit", "emily"], "PB-372: a moved project leaves the saved list")
    expect(StorageMoveList.pending(saved, afterClosing: "mike", moved: false) == saved, "PB-372: Cancel or the title bar keeps the project listed")
}

func pb372Run() {
    var run = StorageMoveList.Run(selected: ["a", "b", "a", "c"])
    expect(run.total == 3 && run.current == "a", "PB-372: a run of three, the first on screen")
    expect(run.position(of: "a") == 1 && run.position(of: "b") == nil, "PB-372: only the open window has a place")
    expect(StorageMoveList.placeArgs(run, slug: "a") == ["n": "1", "total": "3"], "PB-372: the window says 1 of 3")
    expect(StorageMoveList.placeArgs(nil, slug: "a") == nil, "PB-372: no run, no line")
    expect(StorageMoveList.afterClose(&run, slug: "a", moved: true) == .next("b"), "PB-372: a moved project goes on to the next ticked one")
    expect(StorageMoveList.placeArgs(run, slug: "b") == ["n": "2", "total": "3"], "PB-372: the next window says 2 of 3")
    expect(StorageMoveList.afterClose(&run, slug: "b", moved: false) == .list && run.current == nil, "PB-372: a close without a move goes back to the list and ends the run")
    var one = StorageMoveList.Run(selected: ["x"])
    expect(StorageMoveList.afterClose(&one, slug: "x", moved: true) == .list, "PB-372: the last project returns to the list")
}

func pb372Sources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let first = src("StorageFirstRunView.swift"), win = src("StorageSwitchWindow.swift"), pane = src("StorageSettingsPane.swift"), list = src("StorageMoveListWindow.swift")
    func between(_ s: String, _ a: String, _ b: String) -> String {
        guard let i = s.range(of: a), let j = s.range(of: b, range: i.upperBound..<s.endIndex) else { return "" }
        return String(s[i.upperBound..<j.lowerBound])
    }
    expect(!list.isEmpty && !win.isEmpty && !first.isEmpty, "PB-372: the files are read")
    // 1: nothing opens by itself at start
    let atStart = between(first, "static func showAtStart()", "static func showIfNeeded(")
    expect(!atStart.isEmpty && !atStart.contains("nextFirstRunMove") && !atStart.contains("openMoveList") && !atStart.contains("StorageSwitchWindow."),
           "PB-372: showAtStart opens no move window and no list")
    expect(!win.contains("nextFirstRunMove") && !first.contains("nextFirstRunMove"), "PB-372: the self-opening chain is gone")
    let handled = between(win, "static func firstRunHandled(", "\n    }\n")
    expect(handled.contains("windowClosed") && handled.contains("guard windowClosed"), "PB-372: a window closed during a run opens nothing by itself")
    // 2: one list, one quiet line
    expect(pane.contains("storage.moveList.line") && pane.contains("storage.moveList.open") && pane.contains("StorageSwitchWindow.openMoveList()"),
           "PB-372: Settings > Storage has the count line with a button to the list")
    expect(list.contains("StorageMoveList.selected(") && list.contains("StorageSwitchWindow.goOn(slugs)"), "PB-372: the list goes on only with the ticked projects")
    expect(win.contains("guard SX3Flag.on(settings.config), PacenoteAccount.shared.signedIn, !CallEngine.shared.isRunning, running == nil, windows.isEmpty"),
           "PB-372: the list keeps the guards of the old chain (flag, signed in, no call, nothing running)")
    // 3: Stop asking clears the list and nothing else
    let stop = between(win, "static func stopAsking()", "\n    }\n")
    expect(stop.contains("removeObject(forKey: StorageFirstRunWindow.pendingMoveKey)") && !stop.contains("defaultKey") && !stop.contains("setFailure")
           && !stop.contains("storageMode") && !stop.contains("accountDefaultChosen") && stop.components(separatedBy: "removeObject").count == 2,
           "PB-372: Stop asking removes only the list key")
    // 4: the window says why it is open
    expect(win.contains("StorageMoveList.placeArgs(StorageSwitchWindow.run") && win.contains("storage.moveList.place"), "PB-372: a window from the list says n of total")
    expect(!between(win, "func cancel()", "func closedAtRest").contains("answered = true"), "PB-372: Cancel is not an answer, the project stays listed")
    // 5: nothing moves without the person's confirmation: the list opens windows only, the run starts in startMove or startSwitch
    expect(!list.contains(".migrate(") && !list.contains("startMove") && !list.contains("startSwitch") && !list.contains("launch("),
           "PB-372: the list moves nothing")
    expect(win.contains("guard case .migration(let s, _) = stage, s.phase == .dryRun, s.canStart else { return }") && win.contains("func startSwitch()"),
           "PB-372: a move still starts only from its own confirmation")
    expect(!first.contains("\u{2014}") && !win.contains("\u{2014}") && !pane.contains("\u{2014}") && !list.contains("\u{2014}"), "PB-372: no em dash")
}

func pb372Texts() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let keys = ["title", "sub", "row", "go", "all", "none", "stop", "line", "open", "place"].map { "storage.moveList.\($0)" }
    for lang in ["en", "uk"] {
        let url = root.appendingPathComponent("Resources/i18n/\(lang).json")
        let d = (try? Data(contentsOf: url)).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: String] ?? [:]
        for k in keys { expect((d[k] ?? "").isEmpty == false, "PB-372: \(lang) has \(k)") }
        expect(!(d.filter { $0.key.hasPrefix("storage.moveList") }.values.contains { $0.contains("\u{2014}") }), "PB-372: \(lang) texts have no em dash")
    }
}
