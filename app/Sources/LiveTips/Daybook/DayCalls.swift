// The Calls screen in the style Daybook: a search field and the recorded calls by day. A row is the time, the project's
// colour and the name; the length, what came out of the call and the state of its notes are in the hover hint. A word stands
// in the row only where something is missing. PastCallsView keeps the filters and the search (shown), PastCallRow the facts.

import SwiftUI
import LiveTipsCore

extension PastCallsView {
    /// The calls by day, the newest first: Today, Yesterday, then the date.
    private var days: [(day: Date, calls: [CallHistory.Record])] {
        let cal = Calendar.current
        return Dictionary(grouping: shown) { cal.startOfDay(for: $0.start) }
            .map { (day: $0.key, calls: $0.value.sorted { $0.start > $1.start }) }
            .sorted { $0.day > $1.day }
    }

    static func dayName(_ d: Date) -> String {
        let cal = Calendar.current
        if ShotDemo.isToday(d) { return L("home.today") }
        if let y = cal.date(byAdding: .day, value: -1, to: ShotDemo.now), cal.isDate(d, inSameDayAs: y) { return L("home.yesterday") }
        let sameYear = cal.component(.year, from: d) == cal.component(.year, from: ShotDemo.now)
        let s = DayStrip.format(d, sameYear ? "EEEEdMMMM" : "EEEEdMMMMyyyy")
        return s.prefix(1).uppercased() + s.dropFirst()
    }

    /// Mine or, for a lead, the team's (DayTeam.swift).
    var dayBody: some View { DayCallsSides { dayMine } }

    private var dayMine: some View {
        let missed = filterOrg.isEmpty && filterProject.isEmpty && find.isEmpty ? upnext.missed : []
        return ScrollView {
            LazyVStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 10) {
                    DayCallsSwitch()
                    DaySearch(text: $find, hint: L("past.find"))
                    let projects = CallFilter.projects(in: history.visible)
                    if projects.count > 1 {
                        DayBarMenu(text: projects.first { $0.root == filterProject }.map(CallFilter.label) ?? L("proj.filter.all"), label: L("proj.filter.help")) {
                            Picker("", selection: $filterProject) {
                                Text(L("proj.filter.all")).tag("")
                                ForEach(projects, id: \.root) { p in Text(CallFilter.label(p)).tag(p.root) }
                            }
                            .pickerStyle(.inline).labelsHidden()
                        }
                    }
                    Button(L("day.stats.open")) { HomeNav.shared.open(.stats) }.buttonStyle(DayQuietButtonStyle()).help(L("home.week.detailsTitle"))
                }
                .padding(.bottom, 8)
                if !filterProject.isEmpty {
                    HomeLink(L("past.clear")) { filterProject = "" }.padding(.horizontal, 14).padding(.vertical, 6)
                }
                if shown.isEmpty && missed.isEmpty {
                    Text(L(history.visible.isEmpty ? "past.metaNone" : "past.none")).font(t.homeText(15)).foregroundStyle(PN.C.text2).padding(14)
                }
                if !missed.isEmpty {
                    head(L("home.tag.missed"))
                    ForEach(missed, id: \.id) { m in
                        DayCallRow(time: HomeRecentRow.day(m.callDate), title: m.effectiveTitle, colour: nil, hint: L("home.missed.help")) { UpcomingPages.open(m) }
                            .contextMenu {
                                Button(L("home.missed.open")) { UpcomingPages.open(m) }
                                Divider()
                                Button(L("home.missed.delete")) { upnext.remove(m) }
                            }
                    }
                }
                ForEach(days, id: \.day) { d in
                    head(Self.dayName(d.day))
                    ForEach(d.calls) { r in DayRecordRow(r: r) { history.hide(r) } }
                }
            }
            .padding(20).frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        .background(PN.C.surface2)
        .onAppear { DayModel.shared.colour(Array(Set(history.visible.compactMap { DayModel.projectKey($0) })).sorted()) }
    }

    private func head(_ s: String) -> some View {
        Text(s).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).padding(.horizontal, 14).padding(.top, 16).padding(.bottom, 4)
            .accessibilityAddTraits(.isHeader)
    }
}

/// A recorded call: opens its page; the menu has the rest (transcript, follow-up, series, hide, delete).
struct DayRecordRow: View {
    let r: CallHistory.Record
    let onHide: () -> Void
    @ObservedObject private var outcomes = OutcomeCache.shared
    @ObservedObject private var kept = ServerCallFacts.shared
    @ObservedObject private var m = DayModel.shared

    var body: some View {
        let f = PastCallRow.facts(r)
        let hint = [f.sub, r.source != nil ? L("past.fromFile") : "", f.outcome].filter { !$0.isEmpty }.joined(separator: "\n")
        DayCallRow(time: HomeView.hhmm(r.start), title: r.title, colour: m.colours.slot(DayModel.projectKey(r)),
                   note: f.transcribed ? "" : f.tag, hint: hint) { CallPageWindow.show(file: r.file) }
            .contextMenu { PastCallRow.menuItems(r, series: f.series, onHide: onHide) }
    }
}

/// One line of the Calls screen.
struct DayCallRow: View {
    let time: String
    let title: String
    let colour: Int?
    var note = ""
    let hint: String
    /// Wider where the day of the week stands before the hour, so the names start on one line.
    var timeWidth: CGFloat = 44
    let run: () -> Void
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        Button(action: run) {
            HStack(spacing: 12) {
                RoundedRectangle(cornerRadius: 3).fill(DayInk.line(colour, t)).frame(width: 10, height: 10)
                Text(time).font(t.homeText(14)).monospacedDigit().foregroundStyle(PN.C.text2).lineLimit(1).frame(minWidth: timeWidth, alignment: .leading)
                Text(title).font(t.homeText(15)).foregroundStyle(PN.C.text).lineLimit(1)
                Spacer(minLength: 8)
                if !note.isEmpty { Text(note).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).lineLimit(1) }
            }
            .padding(.horizontal, 14).frame(height: 44).frame(maxWidth: .infinity)
            .background(hover ? PN.C.surface2 : .clear, in: RoundedRectangle(cornerRadius: t.radiusField))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 }
        .help(hint)
        .accessibilityLabel([time, title, note].filter { !$0.isEmpty }.joined(separator: ", "))
    }
}
