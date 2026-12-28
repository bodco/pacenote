import Foundation
import LiveTipsCore

// PB-372 (owner's word 24.12): after "Use this for all my projects" a floating "Check before moving" window opened for
// each listed project at every start, with no reason, no count and no way to stop. Now ONE window asks once about all
// projects: every project ticked, the totals and per-project warnings from the dry runs, one button that moves the ticked
// projects one after another in the background (target frozen), the delete question once for all, and an older
// version's list asked about once.
// Failing first: on the base `StorageMoveList` does not exist (the checks below do not build there), and
// `showAtStart` opened a move window for the first listed project at every start.
func sx3CheckPB372() async {
    pb372Rows()
    pb372Checks()
    pb372AskOnce()
    pb372Batch()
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
    expect(rows.map(\.slug) == ["emily", "mike"], "PB-372: the window shows the listed projects once each, in the saved order")
    expect(rows.allSatisfy { $0.target == .server } && rows.map(\.from) == [.local, .local], "PB-372: each row has its target")
    expect(StorageMoveList.rows(pending: saved, projects: projects, target: nil).isEmpty, "PB-372: without a default there is nothing to list")
    // owner: every project is ticked when the window opens
    expect(StorageMoveList.initialTicked(rows) == ["emily", "mike"], "PB-372: all projects are ticked at the start")
}

private func pb372Screen(_ folder: CloudFolder.Verdict, files: Int = 10, synced: [String] = []) -> StorageMigrationScreen {
    let dry = MigrationDryRun(files: files, bytes: 1_000, recordingBytes: 600,
                              excluded: [MigrationExcludedRule(rule: "*.zip", files: 2, bytes: 50), MigrationExcludedRule(rule: "logs/", files: 3, bytes: 20)],
                              removeFiles: 8, removeBytes: 900, syncedFolders: synced)
    return StorageMigrationScreen(project: "Orbit", target: .server, folder: folder, dryRun: dry)
}

func pb372Checks() {
    // a plain local folder: counts, left out summed over the rules, the files to remove after the move, no warning
    let plain = StorageMoveList.Check.migration(pb372Screen(.notSynced))
    expect(plain.files == 10 && plain.bytes == 1_000 && plain.leftOutFiles == 5 && plain.leftOutBytes == 70, "PB-372: a row has its size and what is left out")
    expect(plain.removeFiles == 8 && plain.removeBytes == 900 && plain.warnings.isEmpty, "PB-372: a plain folder warns of nothing and counts what may be removed")
    // a folder synced by Google Drive: the warning, and nothing is ever removed there
    let drive = StorageMoveList.Check.migration(pb372Screen(.synced(.googleDrive), synced: ["Shared", "Docs"]))
    expect(drive.warnings.map(\.key) == ["storage.migrate.cloudFolder", "storage.moveList.syncedInside"] && drive.warnings[1].args["n"] == "2",
           "PB-372: a Google Drive folder and synced folders inside are warned about per project")
    expect(drive.removeFiles == 0 && drive.removeBytes == 0, "PB-372: nothing is counted for removal in a synced folder")
    // a switch to Local carries its confirmation text (what goes from the server), since no window asks later
    var f = StorageSwitchFlow(project: "Emily", facts: StorageSwitchFacts(current: .serverCopy, folder: .notSynced))
    _ = f.choose(.local, plan: StorageSwitchPlan(count: 4, bytes: 400, expired: ["", ""]))
    let toLocal = StorageMoveList.Check.switching(f)
    expect(toLocal.files == 4 && toLocal.bytes == 400 && toLocal.warnings.map(\.key) == ["storage.toLocal.m"], "PB-372: a move to Local warns what it removes from the server")

    let rows = [StorageMoveList.Row(slug: "a", name: "A", from: .local, target: .server),
                StorageMoveList.Row(slug: "b", name: "B", from: .local, target: .server),
                StorageMoveList.Row(slug: "c", name: "C", from: .local, target: .server)]
    var states: [String: StorageMoveList.State] = ["a": .ready(plain), "b": .checking, "c": .ready(drive)]
    let all = StorageMoveList.initialTicked(rows)
    expect(StorageMoveList.checking(states, rows: rows) == 1 && !StorageMoveList.canMove(rows, states: states, ticked: all),
           "PB-372: the button waits for every dry run")
    states["b"] = .cannot(MigrationText("storage.moveList.nothing"))
    expect(StorageMoveList.canMove(rows, states: states, ticked: all) && StorageMoveList.toMove(rows, states: states, ticked: all) == ["a", "c"],
           "PB-372: one button moves the ticked projects that can move, in list order")
    let t = StorageMoveList.totals(rows, states: states, ticked: all)
    expect(t.projects == 2 && t.files == 20 && t.bytes == 2_000 && t.leftOutFiles == 10 && t.leftOutBytes == 140 && t.removeFiles == 8 && t.warned == 1,
           "PB-372: the totals sum the ticked projects (size, count, left out, to remove, warned)")
    let one = StorageMoveList.totals(rows, states: states, ticked: ["c"])
    expect(one.projects == 1 && one.files == 10 && one.removeFiles == 0, "PB-372: an unticked project is not counted")
    expect(!StorageMoveList.canMove(rows, states: states, ticked: ["b"]), "PB-372: nothing that can move ticked, no move")
}

func pb372AskOnce() {
    // a list nobody was asked about (an older version's, or a Confirm a call kept from opening): asked once at a start
    expect(StorageMoveList.askAtStart(pending: ["mike"], asked: false), "PB-372: an older version's list is asked about once")
    expect(!StorageMoveList.askAtStart(pending: ["mike"], asked: true), "PB-372: a list that was shown is never asked again at a start")
    expect(!StorageMoveList.askAtStart(pending: [], asked: false), "PB-372: no list, no window")
}

func pb372Batch() {
    var b = StorageMoveList.Batch(target: .server, slugs: ["a", "b", "a", "c"])
    expect(b.total == 3 && b.current == "a" && b.done == 0, "PB-372: a batch of three, one after another")
    expect(StorageMoveList.progressArgs(b, name: "A") == ["done": "0", "n": "3", "project": "A"], "PB-372: Settings shows 0 of 3, now A")
    b.finish("b", .moved)
    expect(b.current == "a" && b.done == 0, "PB-372: only the project on turn can finish")
    b.finish("a", .moved)
    b.finish("b", .failed(MigrationText("storage.migrate.failed", ["reason": "offline"])))
    expect(b.current == "c" && b.done == 2 && b.moved == ["a"] && b.failed["b"]?.text == MigrationText("storage.migrate.failed", ["reason": "offline"]),
           "PB-372: a failed project is recorded with its reason and the next one goes on")
    // the target is frozen: a later default never changes it, and the batch survives a quit as it was
    let saved = try? JSONEncoder().encode(b)
    let back = saved.flatMap { try? JSONDecoder().decode(StorageMoveList.Batch.self, from: $0) }
    expect(back == b && back?.target == .server, "PB-372: the batch is saved with its target and its progress")
    // a default change stops the rest; a project whose run goes on ends as usual
    var s = StorageMoveList.Batch(target: .server, slugs: ["x", "y", "z"])
    s.stop(keepingCurrent: true)
    expect(s.current == "x" && s.failed.keys.sorted() == ["y", "z"] && s.failed["y"]?.key == "storage.moveList.stopped", "PB-372: a stop drops the rest, the running one ends")
    s.finish("x", .moved)
    expect(s.finished && s.moved == ["x"], "PB-372: what moved stays moved")
    var n = StorageMoveList.Batch(target: .server, slugs: ["x"])
    n.stop()
    expect(n.finished && n.moved.isEmpty, "PB-372: a stop with nothing running ends the batch")
    // the delete question once for all moved projects: the offers summed; nothing to remove, no question
    let offers = [MigrationDeleteOffer(count: 3, bytes: 30, planId: "p1"), MigrationDeleteOffer(count: 5, bytes: 50, planId: "p2")]
    expect(StorageMoveList.deleteTotal(offers).map { [$0.count, Int($0.bytes)] } == [8, 80], "PB-372: one delete question with the sum of all moved projects")
    expect(StorageMoveList.deleteTotal([]) == nil, "PB-372: no offer, no question")
    expect(b.removeLocal == nil, "PB-372: the delete answer is not given before it is asked")
}

func pb372Sources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let first = src("StorageFirstRunView.swift"), win = src("StorageSwitchWindow.swift"), list = src("StorageMoveListWindow.swift"), batch = src("StorageMoveBatch.swift")
    expect(!list.isEmpty && !win.isEmpty && !first.isEmpty && !batch.isEmpty, "PB-372: the files are read")
    // no per-project window: the batch never opens a switch window, and the per-project chain is gone
    expect(!batch.contains("StorageSwitchWindow.open(") && !list.contains("StorageSwitchWindow.open(") && !win.contains("nextFirstRunMove")
           && !win.contains("firstRunHandled"), "PB-372: no project gets its own window or question in the batch")
    // the batch starts a project only through the guards of the window's buttons, and a batch host never offers the delete by itself
    expect(batch.contains("h.startChecked()") && win.contains("case .migration(let s, _) where s.phase == .dryRun: startMove()")
           && win.contains("guard screen.removesLocally, !firstRun else"), "PB-372: the batch uses startMove or startSwitch, the delete is asked once by the batch")
    // a closed window or Not now clears the list; a start opens it only when not asked yet
    expect(list.contains("removeObject(forKey: StorageFirstRunWindow.pendingMoveKey)") && list.contains("set(true, forKey: StorageFirstRunWindow.moveAskedKey)"),
           "PB-372: any answer clears the list and the window marks it asked")
    expect(first.contains("StorageMoveList.askAtStart(") && !first.contains("\u{2014}") && !list.contains("\u{2014}") && !batch.contains("\u{2014}"),
           "PB-372: a start asks only a list nobody was asked about; no em dash")
}

func pb372Texts() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    // PB-438: callsFirst says on the batch window that each project's calls go to the server before its files
    let keys = ["window", "title", "sub", "checking", "total", "warned", "callsFirst", "removeNote", "row", "row.left", "cannot", "syncedInside", "nothing",
                "gone", "stopped", "notNow", "move", "deleteAll", "progress", "waitCall", "stop", "interrupted", "ended", "failed",
                "blocked.account", "blocked.call", "blocked.busy"].map { "storage.moveList.\($0)" }
    for lang in ["en", "uk"] {
        let url = root.appendingPathComponent("Resources/i18n/\(lang).json")
        let d = (try? Data(contentsOf: url)).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: String] ?? [:]
        for k in keys { expect((d[k] ?? "").isEmpty == false, "PB-372: \(lang) has \(k)") }
        let ours = d.filter { $0.key.hasPrefix("storage.moveList.") }
        expect(Set(ours.keys) == Set(keys), "PB-372: \(lang) has no text of the old per-project flow")
        expect(!ours.values.contains { $0.contains("\u{2014}") }, "PB-372: \(lang) texts have no em dash")
    }
}
