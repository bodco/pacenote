// A series in the style Daybook: the coloured head with the next call, what is left open, what changed since last time,
// then the past calls as rows. How long something has been open and what a call decided are in the hints. The outcomes come
// from the cache that reads off the main thread; the decision register is read in the background.

import SwiftUI
import LiveTipsCore

struct DaySeries: View {
    let record: CallHistory.Record
    @ObservedObject private var register = Register.shared
    @ObservedObject private var store = CallSeriesStore.shared
    @ObservedObject private var outcomes = OutcomeCache.shared
    @ObservedObject private var calendar = CalendarService.shared
    @ObservedObject private var m = DayModel.shared
    @State private var decided: [String] = []
    @State private var allCalls = false
    @State private var width: CGFloat = 1100
    @Environment(\.pnTheme) private var t

    private struct Line: Identifiable {
        let id: String
        let text: String
        var who = ""
        var hint = ""
        var struck = false
        var file: String? = nil
    }

    private var calls: [CallHistory.Record] { CallPageView.series(of: record) }     // newest first

    private var next: CalendarService.CalEvent? {
        let keys = store.book.titles(file: record.file, title: record.title, project: record.project)
        return calendar.events.first { $0.start > ShotDemo.now && keys.contains(EditLog.seriesKey($0.title)) }
    }

    var body: some View {
        let calls = calls, next = next, name = store.name(file: record.file, title: record.title, project: record.project)
        let left = left(calls), since = since(calls)
        DaySheet(width: $width) {
            HStack(spacing: 10) { DayBack(); Spacer(minLength: 0) }.padding(.bottom, 8)
            DayHero(fill: DayInk.fill(m.colours.slot(DayModel.projectKey(record)), t), title: name.isEmpty ? record.title : name,
                    titleHelp: L("series.explain"), lead: { lead(next, calls) }, actions: { buttons(next, calls) })
            if width >= 860 {
                HStack(alignment: .top, spacing: 28) {
                    VStack(alignment: .leading, spacing: 2) { open(left); changed(since) }.frame(maxWidth: .infinity, alignment: .leading)
                    VStack(alignment: .leading, spacing: 2) { past(calls); inForce }.frame(maxWidth: .infinity, alignment: .leading)
                }
            } else { open(left); changed(since); past(calls); inForce }
        }
        .onAppear { m.colour([DayModel.projectKey(record)].compactMap { $0 }) }
        .task(id: record.file) {
            let project = PyTool.project(of: record.file).project
            decided = await Task.detached(priority: .utility) {
                NotionAutoAdd.active(project).map { $0.title + ($0.date.isEmpty ? "" : "\n" + $0.date) }
            }.value
        }
    }

    // MARK: the head

    /// Today and tomorrow by their names, another day by its date.
    private func daySoon(_ d: Date) -> String {
        if ShotDemo.isToday(d) { return L("home.today").lowercased() }
        if let n = Calendar.current.date(byAdding: .day, value: 1, to: ShotDemo.now), Calendar.current.isDate(d, inSameDayAs: n) { return L("day.tomorrow") }
        return DayStrip.format(d, "EEEEdMMMM")
    }

    private func lead(_ next: CalendarService.CalEvent?, _ calls: [CallHistory.Record]) -> some View {
        let when = next.map { L("series.next", ["date": daySoon($0.start) + ", " + HomeView.hhmm($0.start)]) }
            ?? L("series.sub", ["n": "\(calls.count)", "project": record.project])
        return Text(when).monospacedDigit().help(L("series.meta", ["n": "\(calls.count)", "project": record.project,
                                                                  "date": calls.last.map { DayStrip.format($0.start, "dMMM") } ?? ""]))
    }

    private func buttons(_ next: CalendarService.CalEvent?, _ calls: [CallHistory.Record]) -> some View {
        DayButtons {
            if let e = next { Button(L("day.tasks.series.next")) { openNext(e) }.buttonStyle(DayHeroButtonStyle(main: true)) }
            if let l = calls.first {
                Button(L("day.tasks.series.last")) { CallPageWindow.show(file: l.file) }.buttonStyle(DayHeroButtonStyle(main: next == nil))
            }
        }
    }

    /// The page of the event; applyEvent takes over a preparation made for it (as Home does).
    private func openNext(_ e: CalendarService.CalEvent) {
        let model = StartCallModel()
        model.applyEvent(e)
        UpcomingPages.open(model)
    }

    // MARK: what is left and what changed

    private var items: [Commitment] {
        store.items(register.items(in: CallLayout.liveFolder(of: record.file)), of: record).filter { $0.status != "dropped" }
    }

    private func day(_ d: Date) -> String { DayStrip.format(d, "dMMM") }

    /// Promises not kept yet, the PM's first, then the questions the last call left open.
    private func left(_ calls: [CallHistory.Record]) -> [Line] {
        let promises = items.filter { $0.status == "open" }.sorted { ($0.mine ? 0 : 1, $0.created) < ($1.mine ? 0 : 1, $1.created) }.map { c -> Line in
            let made = c.createdDate ?? ShotDemo.now
            let n = calls.filter { $0.start >= made.addingTimeInterval(-3600) }.count
            let from = calls.first { CommitmentRegister.callKey($0.file) == CommitmentRegister.callKey(c.call) }
            return Line(id: "c" + c.id, text: c.text, who: c.mine ? L("series.you") : c.owner, hint: (c.due.isEmpty ? "" : L("tracker.h.due") + ": " + Register.dueText(c.due) + "\n") + age(n, made), file: from?.file)
        }
        let asked = (calls.first.flatMap { outcomes.outcome($0.file) }?.openQuestions ?? []).map { q -> Line in
            var n = 1, since = calls.first?.start ?? ShotDemo.now
            for c in calls.dropFirst() {
                guard let o = outcomes.outcome(c.file), o.openQuestions.contains(where: { CommitmentRegister.similar($0, q, share: 0.5) }) else { break }
                n += 1; since = c.start
            }
            return Line(id: "q" + q, text: q, hint: L("series.lingering") + "\n" + age(n, since), file: calls.first?.file)
        }
        return promises + asked
    }

    private func age(_ n: Int, _ d: Date) -> String {
        n > 1 ? L("series.age.openFor", ["n": "\(n)", "date": day(d)]) : L("series.age.new", ["date": day(d)])
    }

    /// The decisions of the last call and what was closed after the one before it.
    private func since(_ calls: [CallHistory.Record]) -> [Line] {
        guard let l = calls.first else { return [] }
        let made = (outcomes.outcome(l.file)?.decisions ?? []).map { Line(id: "d" + $0, text: $0, hint: L("series.tag.decided"), file: l.file) }
        guard let p = calls.dropFirst().first else { return made }
        return made + items.filter { $0.status == "done" && !$0.doneAt.isEmpty && (CommitmentRegister.iso($0.doneAt) ?? .distantPast) > p.start }
            .map { Line(id: "x" + $0.id, text: $0.text, who: $0.mine ? L("series.you") : $0.owner, hint: L("series.tag.closed"), struck: true) }
    }

    @ViewBuilder private func open(_ xs: [Line]) -> some View {
        DayGroupHead(text: L("day.tasks.series.left"))
        if xs.isEmpty { Text(L("day.tasks.series.none")).font(t.homeText(15)).foregroundStyle(PN.C.text2).padding(.horizontal, 14).padding(.vertical, 8) }
        ForEach(xs) { DaySeriesRow(text: $0.text, who: $0.who, hint: $0.hint, struck: false, file: $0.file) }
    }

    @ViewBuilder private func changed(_ xs: [Line]) -> some View {
        if !xs.isEmpty {
            DayGroupHead(text: L("day.tasks.series.since"))
            ForEach(xs) { DaySeriesRow(text: $0.text, who: $0.who, hint: $0.hint, struck: $0.struck, file: $0.file) }
        }
    }

    // MARK: the calls and the register

    @ViewBuilder private func past(_ calls: [CallHistory.Record]) -> some View {
        DayGroupHead(text: L("day.tasks.series.calls"))
        ForEach(allCalls ? calls : Array(calls.prefix(6))) { c in
            let d = outcomes.outcome(c.file)?.decisions ?? []
            let mins = c.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
            DaySeriesRow(text: PastCallsView.dayName(c.start), who: d.isEmpty ? mins : L("series.nDecisions", ["n": "\(d.count)"]),
                         hint: ([mins] + (d.isEmpty ? [L("series.noDecisions")] : d)).filter { !$0.isEmpty }.joined(separator: "\n"), struck: false, file: c.file)
        }
        if calls.count > 6 && !allCalls { HomeLink(L("ntask.showAll", ["n": "\(calls.count)"])) { allCalls = true }.padding(14) }
    }

    @ViewBuilder private var inForce: some View {
        if !decided.isEmpty {
            HStack(alignment: .lastTextBaseline) {
                DayGroupHead(text: L("day.tasks.series.register"))
                Spacer(minLength: 0)
                HomeLink(L("page.tasks.openTracker")) { HomeNav.shared.open(.tracker) }
            }
            ForEach(Array(decided.prefix(10).enumerated()), id: \.offset) { _, x in
                let parts = x.split(separator: "\n").map(String.init)
                DaySeriesRow(text: parts[0], hint: parts.count > 1 ? L("series.sinceDate", ["date": parts[1]]) : "", struck: false, file: nil)
            }
        }
    }
}

/// A line of the series page: the text, who or how much on the right; a click opens the call it belongs to.
private struct DaySeriesRow: View {
    let text: String
    var who = ""
    let hint: String
    let struck: Bool
    let file: String?
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        Button { if let file { CallPageWindow.show(file: file) } } label: {
            HStack(spacing: 12) {
                Text(text).font(t.homeText(15)).foregroundStyle(struck ? PN.C.text2 : PN.C.text).strikethrough(struck).multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                if !who.isEmpty { Text(who).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1).fixedSize() }
            }
            .padding(.leading, 14).padding(.vertical, 10).frame(minHeight: 44)
            .background(RoundedRectangle(cornerRadius: t.radiusField).fill(hover && file != nil ? PN.C.surface2 : .clear).padding(.trailing, -10))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 }.help(hint)
    }
}
