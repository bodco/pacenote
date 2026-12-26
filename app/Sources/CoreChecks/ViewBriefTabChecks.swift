import Foundation
import LiveTipsCore

/// PB-391: Home's View brief opens the call's page on the Meeting Sheet tab; opening the call by its name stays on Setup.
func viewBriefTabPB391() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    func read(_ p: String) -> String { (try? String(contentsOf: repo.appendingPathComponent(p), encoding: .utf8)) ?? "" }
    let home = read("app/Sources/LiveTips/HomeWindow.swift"), page = read("app/Sources/LiveTips/UpcomingCallPage.swift")
    expect(page.contains("static func open(_ m: StartCallModel, tab: String? = nil)")
           && page.contains("if let tab { UpcomingCallPage.openTab[m.id.uuidString] = tab }"),
           "PB-391 1: UpcomingPages.open can name the tab the page opens on")
    expect(home.contains("func openCall(_ r: Ahead, tab: String? = nil) { UpcomingPages.open(model(for: r), tab: tab) }"),
           "PB-391: Home's openCall passes the tab on")
    expect(home.contains("primary: L(\"home.viewBrief\"), run: { openCall(r, tab: \"sheet\") }"),
           "PB-391 1: View brief opens the Meeting Sheet tab")
    expect(!home.contains("run: { openCall(r) }, second: L(\"home.startCall\")"), "PB-391 1: no View brief is left on the plain openCall")
    expect(home.contains("heroTitle(r.title, help: L(\"home.openCall.help\"), size: 60) { openCall(r) }"),
           "PB-391 2: opening the call by its name still opens Setup (no tab)")
    expect(page.contains("@State private var tab = UpcomingCallPage.shotTab ?? \"setup\""), "PB-391 2: a page with no named tab starts on Setup")
}
