import Foundation
import LiveTipsCore

/// PB-134: Save and Cancel of a scheduled call's page respond: Save stores and closes, Cancel restores and closes.
func setupPageExitPB134() {
    var log: [String] = []
    func run(_ a: SetupPageExit.Action) -> [String] {
        log = []
        SetupPageExit.run(a, persist: { log.append("save") }, restore: { log.append("restore") }, leave: { log.append("close") })
        return log
    }
    expect(run(.save) == ["save", "close"], "PB-134 1: Save stores (never restores), then the page closes")
    expect(run(.cancel) == ["restore", "close"], "PB-134 1: Cancel restores (never stores), then the page closes")
    // The page's Setup tab runs both buttons through it (one place for the calendar, Up next and Home)
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let page = (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/UpcomingCallPage.swift"), encoding: .utf8)) ?? ""
    expect(page.contains("onCancel: { exitSetup(.cancel) }") && page.contains("onSave: { exitSetup(.save) }"),
           "PB-134 3: the Setup tab's Save and Cancel go through SetupPageExit")
    expect(!page.contains("onCancel: { snap?.restore(model) }"), "PB-134 1: Cancel is not the bare restore any more")
}
