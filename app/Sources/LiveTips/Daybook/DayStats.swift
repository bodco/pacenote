// Statistics in the style Daybook: the numbers that matter, the minutes by day in the colours of the projects, the calls of
// the chosen time and the details as plain lines. What a number is compared with is in its hint. A click on a day shows that
// day. StatsScreen keeps the period, the projects and the numbers, as for the other layouts.

import SwiftUI
import LiveTipsCore

extension StatsScreen {
    /// PB-373: the colours are read when the body is drawn, so a colour chosen in Settings shows at once.
    var dayBody: some View { DayColoursWatch { dayContent } }

    private var dayContent: some View {
        let m = model()
        let q = quality(m), f = periodFacts(m, sales: daySales), ai = aiFacts
        let sales = m.this.filter { CallStats.isSales($0) }
        return DaySheet(width: $width) {
            dayTop.padding(.bottom, 8)
            if period == "custom" && day == nil { dayDates.padding(.bottom, 8) }
            if m.this.isEmpty && m.bars.allSatisfy({ $0.total == 0 }) {
                Text(L("stats.empty")).font(t.homeText(15)).foregroundStyle(PN.C.text2).padding(14)
            } else {
                dayNumbers(m)
                if width >= 860 {
                    HStack(alignment: .top, spacing: 28) {
                        VStack(alignment: .leading, spacing: 2) { dayChart(m); dayCalls(m) }.frame(maxWidth: .infinity, alignment: .leading)
                        dayDetails(m, q, f, ai).frame(width: 330)
                    }
                } else { dayChart(m); dayDetails(m, q, f, ai); dayCalls(m) }
            }
        }
        .task(id: sales.map(\.file)) {
            daySales = sales.isEmpty ? nil : await Task.detached(priority: .utility) { Self.salesKnown(sales) }.value
        }
        .onAppear { DayModel.shared.colour(Array(Set(history.visible.compactMap { DayModel.projectKey($0) })).sorted()) }
    }

    // MARK: the top row

    private var dayTop: some View {
        HStack(spacing: 10) {
            DayBack()
            DayBarMenu(text: day.map { DayStrip.format($0, "EEEEdMMMM") } ?? (WeekStats.periods.first { $0.0 == period }?.1 ?? period), label: L("stats.period")) {
                Picker(L("stats.period"), selection: Binding(get: { day == nil ? period : "" }, set: { period = $0; day = nil; allCalls = false })) {
                    ForEach(WeekStats.periods, id: \.0) { p in Text(p.1).tag(p.0) }
                }
                .pickerStyle(.inline).labelsHidden()
            }
            dayScope
            Spacer(minLength: 0)
            DayBarMenu(symbol: "ellipsis", label: L("home.more")) { Button(L("day.tasks.stats.ai")) { SettingsWindow.show(tab: "usage") } }
        }
    }

    private var dayScope: some View {
        let reg = ProjectRegistryStore.shared.registry
        let projects = reg.projects.filter { $0.status != "archived" }.map { ($0.slug, $0.name) }.sorted { $0.1.lowercased() < $1.1.lowercased() }
        let wss = reg.workspaces.map(\.name).sorted()
        return DayBarMenu(text: scopeName + (salesOnly ? ", " + L("stats.salesOnly") : ""), label: L("stats.scope")) {
            Button(L("stats.allProjects")) { scope = ""; day = nil }
            if !wss.isEmpty { Section(L("stats.workspaces")) { ForEach(wss, id: \.self) { w in Button(w) { scope = "w:" + w; day = nil } } } }
            Section(L("stats.projects")) { ForEach(projects, id: \.0) { p in Button(p.1) { scope = "p:" + p.0; day = nil } } }
            Divider()
            Toggle(L("stats.salesOnly"), isOn: $salesOnly)
        }
    }

    private var dayDates: some View {
        HStack(spacing: 10) {
            DatePicker(L("stats.from"), selection: $from, displayedComponents: .date).fixedSize()
            DatePicker(L("stats.to"), selection: $to, displayedComponents: .date).fixedSize()
        }
        .font(t.homeText(15)).padding(.horizontal, 14)
    }

    // MARK: the numbers

    private func dayNumbers(_ m: Model) -> some View {
        HStack(spacing: 10) {
            ForEach(kpiList(m).prefix(3)) { k in dayNumber(k.label, k.n, k.unit, k.sub) }
        }
    }

    private func dayNumber(_ label: String, _ n: String, _ unit: String, _ sub: String) -> some View {
        let spoken = [label, n + unit, sub].filter { !$0.isEmpty }.joined(separator: ", ")
        return VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(n).font(t.homeDisplay(28, .bold))
                if !unit.isEmpty { Text(unit).font(t.homeText(15, .semibold)) }
            }
            .monospacedDigit().foregroundStyle(PN.C.text).lineLimit(1)
            Text(label).font(t.homeText(15)).foregroundStyle(PN.C.text2).lineLimit(1)
        }
        .padding(.horizontal, 16).padding(.vertical, 12).frame(maxWidth: .infinity, alignment: .leading)
        .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
        .contentShape(Rectangle()).help(sub.isEmpty ? label : sub)
        .accessibilityElement(children: .ignore).accessibilityLabel(spoken)
    }

    // MARK: the days

    /// The colour a project has on the day; the rest and calls without a project are grey.
    private func dayInk(_ key: String) -> Color {
        guard let k = DayModel.colourKey(ofStatsKey: key) else { return DayInk.line(nil, t) }
        return DayInk.line(DayModel.shared.colours.slot(k), t)
    }

    private func dayChart(_ m: Model) -> some View {
        let most: Double = max(1, m.bars.map(\.total).max() ?? 1)
        let many = m.bars.count > 10
        return VStack(alignment: .leading, spacing: 0) {
            DayGroupHead(text: L("stats.byDay"), help: L("stats.clickDay"))
            HStack(alignment: .bottom, spacing: many ? 3 : 10) {
                ForEach(Array(m.bars.enumerated()), id: \.element.id) { i, b in dayColumn(b, dayBarName(b.date, i, many), most, m, says: !many) }
            }
            .frame(height: Self.dayPlot + 34 + (many ? 0 : 24)).padding(.horizontal, 14).padding(.top, 6)
            HStack(spacing: 16) { ForEach(m.legend, id: \.key) { l in dayLegend(l.key, l.name) } }
                .padding(.horizontal, 14).padding(.top, 10)
        }
    }

    private static var dayPlot: CGFloat { 150 }

    private func dayLegend(_ key: String, _ name: String) -> some View {
        HStack(spacing: 7) {
            RoundedRectangle(cornerRadius: 3).fill(dayInk(key)).frame(width: 10, height: 10)
            Text(name).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
        }
    }

    private func dayColumn(_ b: DayBar, _ name: String, _ most: Double, _ m: Model, says: Bool) -> some View {
        let sel: Bool = day.map { cal.isDate($0, inSameDayAs: b.date) } ?? false
        let hint = dayBarHint(b, m)
        return Button { day = sel ? nil : b.date; allCalls = false } label: {
            VStack(spacing: 8) {
                Spacer(minLength: 0)
                if says && b.total > 0 { Text("\(Int(b.total.rounded()))").font(t.homeText(13)).monospacedDigit().foregroundStyle(PN.C.text2).lineLimit(1).fixedSize() }
                VStack(spacing: 2) {
                    ForEach(Array(b.parts.reversed().enumerated()), id: \.offset) { _, p in
                        RoundedRectangle(cornerRadius: 4).fill(dayInk(p.key)).frame(height: dayTall(p.minutes, most))
                    }
                }
                .frame(maxWidth: 56).opacity(day == nil || sel ? 1 : 0.35)
                Text(name).font(t.homeText(13, sel ? .semibold : .regular)).foregroundStyle(sel ? PN.C.text : PN.C.text2).lineLimit(1).fixedSize()
            }
            .frame(maxWidth: .infinity).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(hint).accessibilityLabel(hint.replacingOccurrences(of: "\n", with: ", "))
        .accessibilityAddTraits(sel ? [.isSelected] : [])
    }

    private func dayTall(_ minutes: Double, _ most: Double) -> CGFloat { max(4, CGFloat(minutes / most) * Self.dayPlot) }

    private func dayBarHint(_ b: DayBar, _ m: Model) -> String {
        ([DayStrip.format(b.date, "EEEEdMMMM"), L("stats.barA11y", ["min": "\(Int(b.total.rounded()))", "n": "\(b.calls)"])]
            + b.parts.map { p in (m.legend.first { $0.key == p.key }?.name ?? "") + ": \(Int(p.minutes.rounded())) " + L("stats.unit.min") }).joined(separator: "\n")
    }

    private func dayBarName(_ d: Date, _ i: Int, _ many: Bool) -> String {
        guard many else { return DayStrip.format(d, "EEE") }
        let n = cal.component(.day, from: d)
        return i == 0 || n == 1 || n % 5 == 0 ? "\(n)" : " "
    }

    // MARK: the calls

    private func dayCalls(_ m: Model) -> some View {
        let rows = m.this.sorted { $0.start > $1.start }, one = day != nil || period == "today"
        let shown = allCalls ? rows : Array(rows.prefix(12))
        return VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .lastTextBaseline) {
                DayGroupHead(text: L("stats.calls"))
                Spacer(minLength: 0)
                if day != nil { HomeLink(L("stats.backToTheWhole")) { day = nil; allCalls = false } }
            }
            ForEach(shown) { r in
                let hour = HomeView.hhmm(r.start)
                DayCallRow(time: one ? hour : DayStrip.format(r.start, "EEE") + " " + hour, title: r.title, colour: DayModel.shared.colours.slot(DayModel.projectKey(r)),
                           hint: [r.project, HomeView.hm(r.minutes ?? 0)].filter { !$0.isEmpty }.joined(separator: "\n"), timeWidth: one ? 44 : 76) { HomeNav.shared.open(.call(r.file)) }
            }
            if rows.count > shown.count { HomeLink(L("ntask.showAll", ["n": "\(rows.count)"])) { allCalls = true }.padding(14) }
        }
    }

    // MARK: the details

    private func dayDetails(_ m: Model, _ q: (items: [(String, String, String)], perCall: String), _ f: (facts: [(String, String)], key: String), _ ai: (spend: String, accounts: String)) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            DayGroupHead(text: L("day.tasks.stats.details"), help: q.perCall.replacingOccurrences(of: "**", with: ""))
            if !m.this.isEmpty {
                ForEach(q.items.filter { $0.0 != "-" }, id: \.1) { n, label, sub in dayFact(label, n, help: sub) }
                ForEach(kpiList(m).dropFirst(3)) { k in if k.label != L("stats.average") && k.n != "-" { dayFact(k.label, k.n + k.unit, help: k.sub) } }
            }
            ForEach(f.facts, id: \.0) { x in dayFact(x.0, x.1, help: x.1) }
            dayFact(L("stats.apiSpend"), ai.spend, help: [L("stats.aiMonth"), ai.accounts].filter { !$0.isEmpty }.joined(separator: "\n"))
        }
    }

    private func dayFact(_ name: String, _ value: String, help: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(name).font(t.homeText(15)).foregroundStyle(PN.C.text2).lineLimit(1).layoutPriority(1)
            Spacer(minLength: 4)
            Text(value).font(t.homeText(15)).monospacedDigit().foregroundStyle(PN.C.text).lineLimit(1).truncationMode(.tail)
        }
        .padding(.leading, 14).frame(minHeight: 36).contentShape(Rectangle()).help(help)
        .accessibilityElement(children: .combine)
    }
}
