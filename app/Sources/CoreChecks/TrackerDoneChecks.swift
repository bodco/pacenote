import Foundation
import LiveTipsCore

/// PB-431: a ticked task kept on this computer (of a call or added by hand) is listed under Done and All, and the empty
/// Done does not say "No open tasks". Before the fix the Tracker read open items only (Register.open had no way to
/// ask for ticked ones), so these answers did not exist.
func trackerDoneChecksPB431() {
    let call = "2026-12-20-1000-budget-review.app.md"
    let byCall = CommitmentRegister.makeID(call: call, owner: "me", text: "Send the deck to Mike")
    let byHand = CommitmentRegister.makeID(call: "", owner: "me", text: "Call Emily about the budget")
    let dropped = CommitmentRegister.makeID(call: call, owner: "me", text: "Cancel the old plan")
    let gone = CommitmentRegister.makeID(call: "2026-12-21-1000-intro.app.md", owner: "me", text: "Item of a deleted call")
    let open = CommitmentRegister.makeID(call: call, owner: "me", text: "Book the room")
    func add(_ id: String, _ text: String, _ c: String) -> [String: Any] {
        ["op": "add", "id": id, "text": text, "owner": "me", "project": "demo", "call": c, "created": "2026-12-20T10:00:00Z"]
    }
    let events: [[String: Any]] = [
        add(byCall, "Send the deck to Mike", call), add(byHand, "Call Emily about the budget", ""),
        add(dropped, "Cancel the old plan", call), add(gone, "Item of a deleted call", "2026-12-21-1000-intro.app.md"),
        add(open, "Book the room", call),
        ["op": "done", "id": byCall, "at": "2026-12-22T09:00:00Z"], ["op": "done", "id": byHand, "at": "2026-12-22T09:01:00Z"],
        ["op": "done", "id": gone, "at": "2026-12-22T09:02:00Z"], ["op": "drop", "id": dropped],
        ["op": "move", "id": gone],                       // what removeCall writes for a deleted call
    ]
    let items = CommitmentRegister.fold(events)
    let all = items.filter { CommitmentRegister.listed($0, includeDone: true) }.map(\.id)
    let openOnly = items.filter { CommitmentRegister.listed($0, includeDone: false) }.map(\.id)
    expect(Set(all) == [byCall, byHand, open], "PB-431: Done and All list ticked tasks of a call and added by hand, not dropped or deleted-call ones: \(all)")
    expect(Set(openOnly) == [open], "PB-431: counts of open tasks elsewhere do not change (open only): \(openOnly)")
    // ticked back: the item is open again and leaves Done
    let back = CommitmentRegister.fold(events + [["op": "reopen", "id": byHand, "at": "2026-12-22T10:00:00Z"]])
    expect(Set(back.filter { CommitmentRegister.listed($0, includeDone: false) }.map(\.id)) == [byHand, open],
           "PB-431: a task ticked back is open again")
    // the wiring (these fail on the old sources): the Tracker asks for ticked items, ticking back reopens, the empty text follows the filter
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func text(_ rel: String) -> String { (try? String(contentsOf: src.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let tracker = text("Tracker.swift"), day = text("Daybook/DayTasks.swift"), register = text("Register.swift")
    expect(tracker.contains("Register.shared.open(mine: nil, includeDone: true)"), "PB-431: TrackerModel.reload reads ticked local tasks too")
    expect(tracker.contains("register.mark(c, on ? \"done\" : \"reopen\")"), "PB-431: unticking a local task writes reopen, not done")
    expect(day.contains("CommitmentRegister.emptyTasksKey(status: screen.status)") && !day.contains("? \"day.tasks.none\""),
           "PB-431: the empty text of Tasks follows the status filter")
    expect(register.contains("CommitmentRegister.listed(c, includeDone: includeDone)") && register.contains("includeDone: Bool = false"),
           "PB-431: Register.open lists open ones by default (counts elsewhere do not change)")
    expect(CommitmentRegister.emptyTasksKey(status: "open") == "day.tasks.none", "PB-431: empty Open keeps its words")
    expect(CommitmentRegister.emptyTasksKey(status: "done") != "day.tasks.none", "PB-431: empty Done does not say No open tasks")
    expect(CommitmentRegister.emptyTasksKey(status: "all") != "day.tasks.none", "PB-431: empty All does not say No open tasks")
}
