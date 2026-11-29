// Volya layout of Statistics (PB-77, group 1 of Task 4: board Insights; handoff spec sections 4, 5 and 8).
// One view: StatsScreen keeps the period, the scope, the selected day and computes everything (model, kpiList, quality,
// shortFacts, aiFacts); its bars are drawn by the same function in both layouts. The four big numbers of the other
// styles are chips here (4.2: no big highlighted numbers), the period is one segmented group (4.4), How the calls went
// is the one panel of the screen (4.1), a narrow window puts the side column under the main one (4.8).

import SwiftUI
import LiveTipsCore

extension StatsScreen {
    var volyaBody: some View {
        let m = model()
        return VolyaPage {
            VolyaPageBar(crumb: L("home.week.detailsTitle"))
        } content: {
            VolyaTitleBlock(meta: metaLine(m), title: VTitle("home.week.detailsTitle", size: .m)) { EmptyView() }
            // the period as one segmented group when it fits; in a narrow window (or the longer Ukrainian names) a chip
            // with the chosen period and a menu, which fits by construction; the scope next to it
            ViewThatFits(in: .horizontal) {
                HStack(spacing: VM.gap) { volyaPeriods; scopeMenu; Spacer(minLength: 0) }
                HStack(spacing: VM.gap) { volyaPeriodMenu; scopeMenu; Spacer(minLength: 0) }
            }
            if period == "custom" && day == nil { customDates }
            volyaKPIs(m)
            VolyaColumns {
                volyaChart(m)
                volyaSelection(m)
            } side: {
                volyaQuality(m)
                volyaShort(m)
                volyaAI
            }
        }
    }

    private var periodBinding: Binding<String> { Binding(get: { period }, set: { period = $0; day = nil; allCalls = false }) }

    private var volyaPeriods: some View {
        VSegmented(options: WeekStats.periods.map { VOption($0.0, $0.1) }, selection: periodBinding)
            .fixedSize().accessibilityLabel(L("stats.period"))
    }

    private var volyaPeriodMenu: some View {
        let name = WeekStats.periods.first { $0.0 == period }?.1 ?? ""
        return Menu {
            ForEach(WeekStats.periods, id: \.0) { p in Button(p.1) { periodBinding.wrappedValue = p.0 } }
        } label: { VChip(text: name + " ▾", kind: .selected) }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .accessibilityLabel(L("stats.period") + ": " + name)
    }

    /// The scope menu's label: a chip.
    func volyaScopeLabel(_ text: String) -> some View { VChip(text: text + " ▾") }

    /// Calls, time on calls, prepared, the busiest day: a label, the value as a chip, what it is compared with.
    private func volyaKPIs(_ m: Model) -> some View {
        let ks = kpiList(m)
        return VCard {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: VH.gapCard) { ForEach(ks) { volyaKPI($0) } }
                VStack(alignment: .leading, spacing: VH.gapCard) {
                    HStack(alignment: .top, spacing: VH.gapCard) { ForEach(Array(ks.prefix(2))) { volyaKPI($0) } }
                    HStack(alignment: .top, spacing: VH.gapCard) { ForEach(Array(ks.dropFirst(2))) { volyaKPI($0) } }
                }
            }
        }
    }

    private func volyaKPI(_ k: KPI) -> some View {
        VStack(alignment: .leading, spacing: VM.tight) {
            VolyaLabel(text: k.label)
            VChip(text: k.n + k.unit, kind: .plain)
            if !k.sub.isEmpty { VolyaCaption(text: k.sub) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private func volyaChart(_ m: Model) -> some View {
        VCard {
            VolyaCardHead(title: L("stats.byDay")) {
                HStack(spacing: VM.gap) {
                    ForEach(m.legend, id: \.key) { l in
                        HStack(spacing: VM.tight) {
                            Circle().fill(color(l.key, m)).frame(width: VM.dot, height: VM.dot).accessibilityHidden(true)
                            VolyaCaption(text: l.name)
                        }
                    }
                }
            }
            if m.bars.allSatisfy({ $0.total == 0 }) {
                VolyaCaption(text: L("stats.empty"))
            } else {
                bars(m)
                VolyaCaption(text: day.map { L("stats.dayNote", ["day": short($0, "EEEE")]) } ?? L("stats.clickDay"))
            }
        }
    }

    private func volyaSelection(_ m: Model) -> some View {
        let rows = m.this.sorted { $0.start > $1.start }
        let oneDay = day != nil || period == "today"
        let shown = allCalls ? rows : Array(rows.prefix(VP.listLimit))
        return VCard {
            VolyaCardHead(title: L("stats.inSelection"), count: "\(rows.count)" + (day.map { " · " + short($0, "EEEdMMM") } ?? "")) {
                if day != nil { VButton(L("stats.backToTheWhole"), kind: .link, height: VM.buttonInline) { day = nil; allCalls = false } }
            }
            if rows.isEmpty { VolyaCaption(text: L("stats.empty")) }
            ForEach(shown) { r in
                let when = oneDay ? r.start.formatted(date: .omitted, time: .shortened)
                    : short(r.start, "EEEd") + " " + r.start.formatted(date: .omitted, time: .shortened)
                Button { HomeNav.shared.open(.call(r.file)) } label: {
                    VRow(title: r.title, sub: [when, r.project].filter { !$0.isEmpty }.joined(separator: " · ")) {
                        VChip(text: HomeView.hm(r.minutes ?? 0), small: true)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).help(L("stats.openCall"))
            }
            if rows.count > shown.count {
                VButton(L("ntask.showAll", ["n": "\(rows.count)"]), kind: .link, height: VM.buttonInline) { allCalls = true }
            }
        }
    }

    /// How the calls went: the one panel of the screen; each value is a chip next to what it means.
    private func volyaQuality(_ m: Model) -> some View {
        let q = quality(m)
        return VPanel {
            VTitle(text: L("stats.quality"), size: .section)
            if m.this.isEmpty { VolyaCaption(text: L("stats.empty")) } else {
                ForEach(q.items, id: \.1) { n, label, sub in
                    VRow(title: label, sub: sub) { VChip(text: n, small: true) }
                }
                VolyaCaption(text: q.perCall.replacingOccurrences(of: "**", with: ""))
            }
        }
    }

    private func volyaShort(_ m: Model) -> some View {
        let s = shortFacts(m)
        return VCard {
            VolyaCardHead(title: L(s.key))
            if s.facts.isEmpty { VolyaCaption(text: L("stats.empty")) }
            ForEach(s.facts, id: \.0) { f in VRow(title: f.0, sub: f.1) }
        }
    }

    private var volyaAI: some View {
        let f = aiFacts
        return VCard {
            VolyaCardHead(title: L("stats.aiMonth")) {
                VButton(L("stats.usage"), kind: .link, height: VM.buttonInline) { SettingsWindow.show(tab: "usage") }
            }
            VRow(title: L("stats.apiSpend"), sub: f.spend)
            if !f.accounts.isEmpty { VRow(title: L("stats.accounts"), sub: f.accounts) }
        }
    }
}
