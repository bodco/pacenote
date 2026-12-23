import Foundation
import LiveTipsCore

/// What a pass with real clicks found in Daybook (23.12.2026). The views are not in LiveTipsCore, so the source is read.
func daybookClickChecks() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let read: (String) -> String = { (try? String(contentsOf: app.appendingPathComponent($0), encoding: .utf8)) ?? "" }
    func part(_ s: String, from: String, to: String) -> String {
        guard let a = s.range(of: from), let b = s.range(of: to, range: a.upperBound..<s.endIndex) else { return "" }
        return String(s[a.lowerBound..<b.lowerBound])
    }
    let page = read("Sources/LiveTips/Daybook/DayCallPage.swift"), team = read("Sources/LiveTips/Daybook/DayTeamCall.swift")
    expect(part(page, from: "private func dayLeft(", to: "private var dayNotices").contains(".id(tab)"), "Daybook: a place of a past call opens from its top")
    expect(part(team, from: "private func place(", to: "private func dayNotes(").contains(".id(section)"), "Daybook: a place of a colleague's call opens from its top")

    let hero = part(read("Sources/LiveTips/Daybook/DayStage.swift"), from: "struct DayHero<", to: "struct DayList")
    expect(hero.contains("DayHeadRow {") && team.contains("DayHeadRow {"), "Daybook: the people go under the time in a narrow window")
    expect(part(read("Sources/LiveTips/Daybook/DayHome.swift"), from: "private func when(", to: "// MARK: ahead").contains("ViewThatFits"), "Daybook: the time of a call is never cut")

    let theme = read("../Packages/PacenoteDesign/Sources/PacenoteDesign/PacenoteTheme.swift")
    expect(theme.contains("t.style == .classic || t.style == .daybook ? nil : .uppercase"), "Daybook: no headings in capitals")

    let strip = read("Sources/LiveTips/FloatingCallControls.swift")
    expect(strip.contains("day ? PN.C.rule :") && strip.contains("day ? PN.C.ruleStrong :") && strip.contains("PN.isVolya || day ? PN.C.frame"), "Daybook: the floating strip has the lines of Daybook")
}
