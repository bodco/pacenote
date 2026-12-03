// Volya layout of a series (PB-77, group 1 of Task 4: board Series; handoff spec sections 4, 5 and 8).
// One view: SeriesView.data computes the page (the calls, what changed, the open commitments, the questions that stay
// open, the decision register, the next call) for both layouts. What changed is a card of rows with a state chip
// (Closed ready, New info, Still open needs you, Decided off: a dot and the word, 4.3); the questions that stay open
// call after call are the one panel (4.1); the next call is a chip in the bar (4.2).

import SwiftUI
import LiveTipsCore

extension SeriesView {
    var volyaBody: some View {
        let d = data
        return VolyaPage {
            VolyaPageBar(crumb: L("series.crumb", ["project": record.project])) {
                if let n = d.next { VChip(text: L("series.next", ["date": d.df.string(from: n.start)]), kind: .state(.info), small: true) }
            }
        } content: {
            VolyaTitleBlock(meta: L("series.meta", ["n": "\(d.calls.count)", "project": record.project, "date": d.calls.last.map { d.df.string(from: $0.start) } ?? ""]),
                            title: VTitle(text: d.manualName.isEmpty ? record.title : d.manualName, size: .m)) { EmptyView() }
            VolyaCaption(text: L("series.explain"))
            VolyaColumns {
                VCard {
                    VolyaCardHead(title: L("series.sinceLast"),
                                  count: (d.prev.map { d.df.string(from: $0.start) + " → " } ?? "") + (d.latest.map { d.df.string(from: $0.start) } ?? ""))
                    if d.since.isEmpty { VolyaCaption(text: L("page.tasks.none")) }
                    ForEach(d.since) { r in VRow(title: r.text) { VChip(text: L("series.tag." + r.kind), kind: .state(volyaSinceChip(r.kind)), small: true) } }
                }
                VCard {
                    VolyaCardHead(title: L("series.commitments"), count: d.open.isEmpty ? "" : L("page.tasks.open", ["n": "\(d.open.count)"]),
                                  state: d.open.isEmpty ? .plain : .state(.needs))
                    if d.open.isEmpty { VolyaCaption(text: L("page.tasks.none")) }
                    ForEach(d.open.sorted { ($0.mine ? 0 : 1, $0.created) < ($1.mine ? 0 : 1, $1.created) }) { c in volyaCommitRow(c, d) }
                }
                if !d.lingering.isEmpty {
                    VPanel {
                        VolyaCardHead(title: L("series.lingering"), count: "\(d.lingering.count)")
                        ForEach(Array(d.lingering.enumerated()), id: \.offset) { _, q in
                            VRow(title: q.text, sub: q.calls > 1 ? L("series.age.openFor", ["n": "\(q.calls)", "date": d.df.string(from: q.since)])
                                                               : L("series.age.new", ["date": d.df.string(from: q.since)]))
                        }
                    }
                }
            } side: {
                VCard {
                    VolyaCardHead(title: L("series.timeline"))
                    ForEach(Array(d.calls.prefix(allCalls ? d.calls.count : 5))) { c in volyaTimelineRow(c, d) }
                    if d.calls.count > 5 && !allCalls {
                        VButton(L("ntask.showAll", ["n": "\(d.calls.count)"]), kind: .link, height: VM.buttonInline) { allCalls = true }
                    }
                }
                if !d.reg.isEmpty {
                    VCard {
                        VolyaCardHead(title: L("series.register"), count: L("series.regActive", ["n": "\(d.reg.count)"])) {
                            VButton(L("page.tasks.openTracker"), kind: .link, height: VM.buttonInline) { HomeNav.shared.open(.tracker) }
                        }
                        ForEach(Array(d.reg.prefix(10).enumerated()), id: \.offset) { _, x in
                            VRow(title: x.title, sub: x.date.isEmpty ? nil : L("series.sinceDate", ["date": x.date]))
                        }
                    }
                }
            }
        }
    }

    private func volyaSinceChip(_ kind: String) -> VChipState {
        kind == "closed" ? .ready : kind == "new" ? .info : kind == "still" ? .needs : .off
    }

    /// Who and what, how long it is open (needs you after more than one call), the call where it was promised.
    private func volyaCommitRow(_ c: Commitment, _ d: SeriesData) -> some View {
        let made = c.createdDate ?? ShotDemo.now
        let n = d.calls.filter { $0.start >= made.addingTimeInterval(-3600) }.count
        let fresh = CommitmentRegister.callKey(c.call) == d.newKey
        let callRec = d.calls.first { CommitmentRegister.callKey($0.file) == CommitmentRegister.callKey(c.call) }
        let who = c.mine ? L("series.you") : c.owner
        let age = fresh || n <= 1 ? L("series.age.new", ["date": d.df.string(from: made)]) : L("series.age.openFor", ["n": "\(n)", "date": d.df.string(from: made)])
        return VRow(title: c.text, sub: [who, age].filter { !$0.isEmpty }.joined(separator: " · ")) {
            if let r = callRec {
                VButton(CallPageView.fmt("dMMM").string(from: r.start), kind: .link, height: VM.buttonInline) { CallPageWindow.show(file: r.file) }
                    .help(L("page.mn.jump"))
            }
        }
    }

    /// One call of the series: its date (a link to it), the length and the count of decisions, the decisions.
    private func volyaTimelineRow(_ c: CallHistory.Record, _ d: SeriesData) -> some View {
        let ds = callDecisions(c)
        let mins = c.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        let meta = [mins, ds.isEmpty ? "" : L("series.nDecisions", ["n": "\(ds.count)"])].filter { !$0.isEmpty }.joined(separator: " · ")
        let body = ds.isEmpty ? L("series.noDecisions") : ds.joined(separator: "\n")
        return Button { CallPageWindow.show(file: c.file) } label: {
            VRow(title: d.df.string(from: c.start), sub: [meta, body].filter { !$0.isEmpty }.joined(separator: "\n"))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}
