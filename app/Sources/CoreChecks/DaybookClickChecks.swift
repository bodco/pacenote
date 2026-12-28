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

    // PB-435: Plan a call at the smallest window (648 pt, the form about 320 pt)
    let banner = part(read("Sources/LiveTips/HomeLayout.swift"), from: "struct HomeBanner: View", to: "/// A Recent calls row")
    expect(banner.contains("ViewThatFits(in: .horizontal)") && banner.contains("FlowLayout(spacing: 14, lineSpacing: 8) { actionItems }"), "PB-435: a Home banner puts its buttons under the words when the row does not fit")
    expect(banner.contains("words.frame(minWidth: Self.wordsMinWidth, idealWidth: Self.wordsMinWidth, maxWidth: .infinity, alignment: .leading)")
           && banner.contains("static let wordsMinWidth: CGFloat = 200") && banner.contains("HStack(spacing: 14) { actionItems }.fixedSize()"),
           "PB-435: the banner words keep a few words a line beside the buttons, and long titles still wrap beside them at the usual width")
    let meeting = part(read("Sources/LiveTips/Daybook/DayPrep.swift"), from: "struct DayMeetingPane", to: "// MARK: Sources")
    expect(meeting.contains("ViewThatFits(in: .horizontal)") && meeting.contains("nameField.frame(minWidth: Self.nameMinWidth)") && meeting.contains("static let nameMinWidth: CGFloat = 200"),
           "PB-435: Meeting name keeps a few words and When goes on its own row when the form is narrow")

    // PB-457: the same Prepare at the bottom of Quick
    let dayPrep = read("Sources/LiveTips/Daybook/DayPrep.swift")
    let quick = part(dayPrep, from: "struct DayQuick: View", to: "private func isOpen(")
    let runButton = part(dayPrep, from: "struct DayRunButton: View", to: "/// What stands in the way")
    expect(runButton.components(separatedBy: "L(\"day.prep.run\")").count == 2 && runButton.components(separatedBy: "draft.dayRun()").count == 2
           && runButton.components(separatedBy: ".disabled(draft.dayBlocked)").count == 2 && runButton.components(separatedBy: "sheet.ui.quick.prepareBrief").count == 2, "PB-457: one Prepare button (text, action, disabled rule, hint) shared by the head and the bottom")
    expect(part(dayPrep, from: "private func buttons(_ job", to: "/// The call stays").contains("DayRunButton(draft: draft, style: .hero)")
           && !part(dayPrep, from: "private func buttons(_ job", to: "/// The call stays").contains("L(\"day.prep.run\")"), "PB-457: the head uses the shared Prepare")
    expect(quick.contains("DayRunButton(draft: draft, style: .bottom") && quick.contains("form; last; DayRunButton"), "PB-457: Quick ends with Prepare after the form and the earlier-call blocks")
    expect(runButton.components(separatedBy: ".defaultAction").count == 2 && runButton.contains("if style == .hero"), "PB-457: only the head's Prepare is the default button")
    expect(quick.contains("ScrollViewReader") && quick.contains("proxy.scrollTo(") && quick.contains(".onChange(of: draft.note"), "PB-457: a message after the bottom Prepare is scrolled into view")

    let theme = read("../Packages/PacenoteDesign/Sources/PacenoteDesign/PacenoteTheme.swift")
    expect(theme.contains("t.style == .classic || t.style == .daybook ? nil : .uppercase"), "Daybook: no headings in capitals")

    let strip = read("Sources/LiveTips/FloatingCallControls.swift")
    expect(strip.contains("day ? PN.C.rule :") && strip.contains("day ? PN.C.ruleStrong :") && strip.contains("PN.isVolya || day ? PN.C.frame"), "Daybook: the floating strip has the lines of Daybook")
}
