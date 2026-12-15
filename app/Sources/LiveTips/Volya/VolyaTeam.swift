// Volya layout of the Team tab (PB-77, group 1 of Task 4: board TeamTab; handoff spec sections 4, 5 and 8).
// One view: TeamView and TeamStore keep the organization, the mode, the filters (with their reloads), the search and
// open a colleague's call; the filters view and the overview table are the same in both layouts. Calls and overview
// are one segmented group (4.4), a colleague's call is a row with its marks, a load problem an error banner.

import SwiftUI
import LiveTipsCore

extension TeamView {
    var volyaBody: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: VH.gapCard) {
                VolyaTitleBlock(meta: L(store.people?.wholeOrg == true ? "team.note.org" : "team.note.lead"), title: VTitle("team.tab", size: .m)) {
                    if TeamStore.orgs.count > 1 {
                        Picker("", selection: Binding(get: { store.orgID }, set: { id in Task { await store.switchOrg(id) } })) {
                            ForEach(TeamStore.orgs, id: \.id) { Text($0.name).tag($0.id) }
                        }
                        .labelsHidden().fixedSize().accessibilityLabel(L("team.org"))
                    }
                    VSegmented(options: [VOption(TeamStore.Mode.calls, L("team.mode.calls")), VOption(TeamStore.Mode.overview, L("team.mode.overview"))],
                               selection: Binding(get: { store.mode }, set: { m in store.mode = m; reload() }))
                        .fixedSize().accessibilityLabel(L("team.mode"))
                    if store.loading { PNSpinner(size: VM.spinner) }
                }
                VCard { filters }
                if let p = store.problem { VBanner(kind: .error, text: p) }
                if store.people?.people.isEmpty == true {
                    VCard { VolyaCaption(text: L("team.nobody")) }
                } else if store.mode == .overview {
                    VCard { TeamOverviewView().frame(minHeight: VT.table) }
                } else if let hits = store.hits {
                    volyaSearch(hits)
                } else {
                    volyaCalls
                }
            }
            .padding(VH.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder private var volyaCalls: some View {
        if store.items.isEmpty && !store.loading {
            VCard { VolyaCaption(text: L("team.empty")) }
        } else {
            let trend = TeamCalls.salesTrend(store.items)
            if !trend.isEmpty { VCard { TeamSalesTrendView(trend: trend) } }      // PB-113 (SX6)
            VCard {
                ForEach(store.items) { i in
                    Button { open(i, section: "summary", from: "team_calls") } label: { volyaTeamRow(i).contentShape(Rectangle()) }
                        .buttonStyle(.plain)
                        .contextMenu {
                            if !i.seriesKey.isEmpty { Button(L("team.series.all")) { store.series = i.seriesKey; store.person = i.ownerID } }
                        }
                }
                if store.next != nil {
                    VButton(L("team.more"), kind: .link, height: VM.buttonInline) { Task { await store.loadCalls(more: true) } }
                }
            }
        }
    }

    @ViewBuilder private func volyaSearch(_ hits: [TeamCalls.Hit]) -> some View {
        if store.truncated { VBanner(kind: .warning, text: L("team.search.truncated")) }
        if hits.isEmpty {
            VCard { VolyaCaption(text: L("team.search.none")) }
        } else {
            VCard {
                ForEach(hits) { h in
                    Button { open(h.call, section: TeamCalls.section(forField: h.field), from: "team_search") } label: {
                        VStack(alignment: .leading, spacing: VM.subGap) {
                            volyaTeamRow(h.call)
                            VolyaCaption(text: L("team.field." + h.field) + ": " + h.snippet)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    /// A colleague's call: who and what, when, how long, the project and type; the marks (sheet, recording, summary,
    /// private) as small chips with their words, and the sales plan-vs-fact share.
    private func volyaTeamRow(_ i: TeamCalls.Item) -> some View {
        let who = i.ownerName.isEmpty ? L("team.someone") : i.ownerName
        let title = TeamCalls.title(i, privateLabel: L("team.private"), untitled: L("team.untitled"))
        let sub = [i.start.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "", TeamCalls.length(i.durationS), i.projectName, i.callType]
            .filter { !$0.isEmpty }.joined(separator: " · ")
        return VRow(title: who + " · " + title, sub: sub) {
            HStack(spacing: VM.tight) {
                if let c = store.chip(i) {        // PB-15 A17: the Score chip
                    let name = c.presetNameKey.map { L($0) } ?? c.preset
                    VChip(text: L(c.text(name: name)), small: true).help(L("analysis.preset", ["preset": name]))
                        .accessibilityLabel(L("teamtab.analysis.score") + ": " + L(c.text(name: name)))
                }
                if let s = i.salesShare { VChip(text: L("team.sales.share", ["share": SalesScore.percent(s)]), small: true).help(L("team.sales.share.help")) }
                if i.hasSheet { VChip(text: L("team.mark.sheet"), small: true) }
                if i.hasRecording { VChip(text: L("team.mark.rec"), small: true) }
                if i.hasSummary { VChip(text: L("team.mark.summary"), small: true) }
                if i.isPrivate { VChip(text: L("team.private"), kind: .state(.off), small: true).help(L("team.private.help")) }
            }
        }
    }
}

/// Layout numbers of the Volya Team tab.
enum VT {
    /// The overview table scrolls inside its card; this is its height.
    static let table: CGFloat = 420
}
