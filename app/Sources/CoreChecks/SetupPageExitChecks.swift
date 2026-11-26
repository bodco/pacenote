import Foundation
import LiveTipsCore

/// PB-134: Save and Cancel of a scheduled call's page respond: Save stores and closes, Cancel restores and closes,
/// a Save whose write failed stays open with the edits (review 1). The checks look at the state, not at a call order.
func setupPageExitPB134() {
    // A call page opened from the calendar: Home > Calendar > the call's page
    let home = ["home", "calendar"], page = "upcoming:mike-demo"
    struct Call { var stored = "Demo with Mike"; var onScreen = "Demo with Mike, Emily joins" }
    func exit(_ a: SetupPageExit.Action, path: [String], writes: Bool = true) -> (call: Call, path: [String], outcome: SetupPageExit.Outcome) {
        var c = Call()
        let r = SetupPageExit.run(a, path: path, page: page,
                                  persist: { if writes { c.stored = c.onScreen }; return writes },
                                  restore: { c.onScreen = c.stored })
        return (c, r.path, r.outcome)
    }
    let save = exit(.save, path: home + [page])
    expect(save.outcome == .closed && save.path == home, "PB-134 1: Save closes the call's page (back to the calendar)")
    expect(save.call.stored == "Demo with Mike, Emily joins" && save.call.onScreen == save.call.stored,
           "PB-134 1: Save stores the edits and never puts the old values back")
    let cancel = exit(.cancel, path: home + [page])
    expect(cancel.outcome == .closed && cancel.path == home, "PB-134 1: Cancel closes the call's page (back to the calendar)")
    expect(cancel.call.stored == "Demo with Mike" && cancel.call.onScreen == "Demo with Mike",
           "PB-134 1: Cancel stores nothing and puts the saved values back")
    let failed = exit(.save, path: home + [page], writes: false)
    expect(failed.outcome == .saveFailed && failed.path == home + [page], "PB-134 review 1: a Save that could not write stays on the page")
    expect(failed.call.onScreen == "Demo with Mike, Emily joins" && failed.call.stored == "Demo with Mike",
           "PB-134 review 1: a failed Save keeps the edits on the page, nothing restored")
    // Opened from Up next or Home (one level deep) it goes back the same way; another screen on top is left alone
    expect(exit(.save, path: [page]).path == [] && exit(.cancel, path: [page]).path == [], "PB-134 3: from Up next or Home, back to Home")
    expect(exit(.cancel, path: [page, "transcript"]).path == [page, "transcript"], "PB-134 3: only this call's page is closed")
    // The page's Setup tab runs both buttons through it and takes the returned path (one place for every entry point)
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let src = (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/UpcomingCallPage.swift"), encoding: .utf8)) ?? ""
    expect(src.contains("onCancel: { exitSetup(.cancel) }") && src.contains("onSave: { exitSetup(.save) }"),
           "PB-134 3: the Setup tab's Save and Cancel go through SetupPageExit")
    expect(src.contains("SetupPageExit.run(a, path: HomeNav.shared.path, page: HomeNav.Route.upcoming(model.id.uuidString)")
           && src.contains("HomeNav.shared.path = r.path") && src.contains("persist: { save() }"),
           "PB-134 1: the page takes the path SetupPageExit returns and saves through its own save()")
    expect(src.contains("guard upnext.save(model) else { return false }"), "PB-134 review 1: the page's save() reports a failed write")
}
