// Volya layout of All past calls (PB-77, group 1 of Task 4: board PastCalls; handoff spec sections 4, 5 and 8).
// One view: PastCallsView keeps the filters, the search and the grouping (shown, groups); PastCallRow.facts says what a
// row shows and PastCallRow.menuItems what its menu does, for both layouts. A group is a card, a call is a row with its
// state chip (Notes ready, Transcript only, Not transcribed: a dot and the word), the count of a group is a chip (4.2).

import SwiftUI
import LiveTipsCore

extension PastCallsView {
    var volyaBody: some View {
        let all = history.visible
        let since = all.map(\.start).min()
        return VolyaPage {
            VolyaPageBar(crumb: L("past.crumb"))
        } content: {
            VolyaTitleBlock(meta: since.map { L("past.meta", ["n": "\(all.count)", "date": HomeRecentRow.day($0)]) } ?? L("past.metaNone"),
                            title: VTitle("home.allPast", size: .m)) {
                CallFilters(org: $filterOrg, project: $filterProject, records: all)
                VField(text: $find, placeholder: L("past.find"), kind: .search).frame(width: VP.find)
            }
            if !filterOrg.isEmpty || !filterProject.isEmpty {
                HStack(spacing: VM.gap) {
                    VChip(text: L("past.showing", ["n": "\(shown.count)"]), small: true)
                    VButton(L("past.clear"), kind: .link, height: VM.buttonInline) { filterOrg = ""; filterProject = "" }
                }
            }
            if shown.isEmpty { VCard { VolyaCaption(text: L("past.none")) } }
            ForEach(groups, id: \.0) { g in
                VCard {
                    VolyaCardHead(title: g.0, count: "\(g.1.count)")
                    ForEach(g.1) { r in volyaPastRow(r) }
                }
            }
            VolyaCaption(text: L("past.foot"))
        }
    }

    private func volyaPastRow(_ r: CallHistory.Record) -> some View {
        let f = PastCallRow.facts(r)
        let when = CallPageView.fmt("EEEdMMMHHmm").string(from: r.start)
        let fromFile = r.source != nil ? L("past.fromFile") : ""
        let sub = [when, f.sub, fromFile, f.outcome].filter { !$0.isEmpty }.joined(separator: " · ")
        return Button { CallPageWindow.show(file: r.file) } label: {
            VRow(title: r.title, sub: sub) { VChip(text: f.tag, kind: f.kind.chipKind, small: true) }.contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("home.recent.help.page"))
        .contextMenu { PastCallRow.menuItems(r, series: f.series, onHide: { history.hide(r) }) }
    }
}
