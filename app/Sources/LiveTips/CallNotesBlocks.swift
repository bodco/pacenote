import LiveTipsCore
import SwiftUI

/// PB-329: the blocks of a call's Meeting notes, one copy for the owner's call page (CallPageView.meetingTab) and the
/// lead's read-only page of a team call (TeamCallPage). Taken out of CallPage.swift as they were; what the owner's page
/// had in its own state (the transcript jump, the tab switch, Copy, the register's tasks) comes in as parameters.

/// A time of the notes: a link to the transcript when there is one (`onTime`), else the same text, not clickable.
struct CallNotesTime: View {
    let time: String
    var onTime: ((String) -> Void)? = nil
    @Environment(\.pnTheme) private var t
    var body: some View {
        if let onTime {
            PageTimeLink(time: time) { onTime(time) }
        } else {
            Text(String(time.prefix(5))).font(t.homeMono(12, .semibold)).monospacedDigit().foregroundStyle(PN.C.text3)
        }
    }
}

/// Theme pass stage 2: one row of Decisions, Next steps or Risks: the text, who (made it, owns it), then the time
/// or the due date. The owner column stays empty when nobody is named.
struct CallNotesOwnerLine<A: View, B: View>: View {
    let main: A
    let owner: String
    let tail: B
    @Environment(\.pnTheme) private var t
    init(main: A, owner: String, @ViewBuilder tail: () -> B) { self.main = main; self.owner = owner; self.tail = tail() }
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            main.foregroundStyle(PN.C.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(owner).font(t.homeText(15)).foregroundStyle(PN.C.text2).lineLimit(2).fixedSize(horizontal: false, vertical: true)
                .frame(width: 140, alignment: .leading)
                .accessibilityLabel(owner.isEmpty ? "" : L("page.owner.a11y", ["who": owner]))
            tail.frame(width: 84, alignment: .trailing)
        }
        .pageRow()
    }

    /// "you" from the notes reads "You"; a name stays as written.
    static func name(_ s: String) -> String { s.prefix(1).uppercased() + s.dropFirst() }
}

/// One line of a notes list: the text and its time.
struct CallNotesTimedRow: View {
    let it: MeetingNotes.Item
    var bold = false
    var onTime: ((String) -> Void)? = nil
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(CallNotes.md(it.text)).font(t.homeText(16, bold ? .semibold : .regular)).foregroundStyle(PN.C.text)
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if !it.t.isEmpty { CallNotesTime(time: it.t, onTime: onTime) }
        }
        .pageRow()
    }
}

/// In short, Recap, What changed, Topics, Unclear and who made the notes (the owner's right column).
struct CallNotesSummaryBlocks<CopyLink: View>: View {
    let m: MeetingNotes.Notes
    var onTime: ((String) -> Void)? = nil
    /// "See what was discussed" next to Topics (nil: no link)
    var onTopics: (() -> Void)? = nil
    /// The owner's Copy notes next to In short
    @ViewBuilder var copyLink: () -> CopyLink
    @Environment(\.pnTheme) private var t

    var body: some View {
        if !m.tldr.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.sum.inShort")) { copyLink() }
                .padding(.bottom, 2)
                Text(CallNotes.md(m.tldr)).font(t.homeText(17)).lineSpacing(3).foregroundStyle(PN.C.text)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
        }
        if !m.recap.isEmpty {     // 0.26.1 (owner): "what happened on the call?", numbered, under In short
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.mn.recap")) { EmptyView() }
                ForEach(Array(m.recap.enumerated()), id: \.offset) { i, r in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text("\(i + 1).").font(t.homeMono(13)).foregroundStyle(PN.C.text3).frame(width: 24, alignment: .leading)
                        Text(CallNotes.md(r)).font(t.homeText(16)).lineSpacing(3).foregroundStyle(PN.C.text)
                            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .pageRow(10)
                }
                if !m.recapNote.isEmpty {
                    Text(CallNotes.md(m.recapNote)).font(t.homeText(16)).lineSpacing(3).foregroundStyle(PN.C.text2)
                        .textSelection(.enabled).fixedSize(horizontal: false, vertical: true).padding(.top, 10)
                }
            }
        }
        if !m.changed.isEmpty {   // PB-55 G5 (flag evidence_store only): this call against the project memory; text only, Design later
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.mn.changed")) { EmptyView() }
                ForEach(Array(m.changed.enumerated()), id: \.offset) { _, it in CallNotesTimedRow(it: it, onTime: onTime) }
            }
        }
        if !m.topics.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.mn.topics")) { if let onTopics { HomeLink(L("page.mn.seeDiscussed")) { onTopics() } } }
                ForEach(Array(m.topics.enumerated()), id: \.offset) { _, tp in
                    let text = tp.outcome.isEmpty ? tp.points.map { CallNotes.plain($0.text) }.joined(separator: " ") : tp.outcome.prefix(1).uppercased() + tp.outcome.dropFirst()
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text(CallNotes.md(tp.title)).font(t.homeDisplay(20, t.titleWeight)).tracking(t.dTrack * 20)
                                .foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, alignment: .leading)
                            if !tp.t.isEmpty { CallNotesTime(time: tp.t, onTime: onTime) }
                        }
                        if !text.isEmpty {
                            Text(CallNotes.md(text)).font(t.homeText(15)).lineSpacing(2).foregroundStyle(PN.C.text2)
                                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .pageRow(12)
                }
            }
        }
        if !m.unclear.isEmpty {
            Text(L("page.mn.unclear") + ": " + m.unclear.map { CallNotes.plain($0.text) }.joined(separator: "; "))
                .font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        // PB-132: which AI made the notes (another one than chosen after a switch, e.g. on no credit)
        if !m.madeVia.isEmpty {     // read with the notes (MeetingNotes.parse), not from the file again on each redraw
            Text(L("page.mn.madeBy", ["route": AIRoute.name(m.madeVia)])).font(t.homeText(13)).foregroundStyle(PN.C.text3)
        }
    }
}

extension CallNotesSummaryBlocks where CopyLink == EmptyView {
    init(m: MeetingNotes.Notes, onTime: ((String) -> Void)? = nil, onTopics: (() -> Void)? = nil) {
        self.init(m: m, onTime: onTime, onTopics: onTopics, copyLink: { EmptyView() })
    }
}

/// Decisions with who made them, Next steps with the owner and the date, Risks, Open questions and the questions asked
/// during the call (the owner's left column). `ownTasks`: the owner's register rows, which then stand for Next steps.
struct CallNotesListBlocks<OwnTasks: View>: View {
    let m: MeetingNotes.Notes?
    let lists: CallLists.Lists
    /// The register has this call's tasks: `ownTasks` draws them instead of the notes' tasks
    var hasOwnTasks = false
    /// Per task of `lists.tasks`: done (the lead's page, from the server)
    var taskDone: [Bool] = []
    var onTime: ((String) -> Void)? = nil
    /// The blocks to draw (a tab of the lead's page shows one of them)
    var parts: Set<String> = ["decisions", "tasks", "risks", "open", "threads"]
    /// The text when nothing of `parts` is there
    var emptyText: String? = nil
    /// PB-330: the lead's tasks (and Add task) at the end of the tasks block; with them the block shows even when the
    /// call has no task of its own
    var leadTasks: AnyView? = nil
    /// PB-330: under each task of `lists.tasks` (by its index): the lead's comments on it
    var taskFooter: ((Int) -> AnyView)? = nil
    @ViewBuilder var ownTasks: () -> OwnTasks
    @Environment(\.pnTheme) private var t
    @Environment(\.pageDay) private var day

    var body: some View {
        let open = parts.contains("open") ? (m?.open ?? []) : [], threads = parts.contains("threads") ? (m?.threads ?? []) : []
        let decisions = parts.contains("decisions") ? lists.decisionItems : [], risks = parts.contains("risks") ? lists.riskItems : []
        let tasks = parts.contains("tasks") ? lists.tasks : [], own = parts.contains("tasks") && hasOwnTasks
        let lead = parts.contains("tasks") ? leadTasks : nil
        if !decisions.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.tab.decisions"), count: "\(decisions.count)")
                ForEach(Array(decisions.enumerated()), id: \.offset) { _, it in
                    CallNotesOwnerLine(main: Text(CallNotes.md(it.text)).font(t.homeText(16, .semibold)), owner: CallNotesOwnerLine<Text, EmptyView>.name(it.by)) {
                        if !it.t.isEmpty { CallNotesTime(time: it.t, onTime: onTime) }
                    }
                }
            }
        }
        if own {
            ownTasks()
            if let lead { lead }
        } else if !tasks.isEmpty || lead != nil {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.tab.nextSteps"), count: tasks.isEmpty ? "" : "\(tasks.count)")
                ForEach(Array(tasks.enumerated()), id: \.offset) { i, tk in
                    let done = i < taskDone.count && taskDone[i]
                    CallNotesOwnerLine(main: Text(tk.text).font(t.homeText(16)).strikethrough(done),
                                       owner: tk.mine == true ? L("page.owner.you") : CallNotesOwnerLine<Text, EmptyView>.name(tk.owner)) {
                        Text(done ? L("page.tasks.doneWord") : tk.due.isEmpty ? L("page.tasks.noDate") : day == nil ? tk.due : Register.dueText(tk.due))
                            .font(t.homeMono(12)).foregroundStyle(PN.C.text3).lineLimit(1).fixedSize()
                    }
                    if let taskFooter { taskFooter(i) }
                }
                if let lead { lead }
            }
        }
        if !risks.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.tab.risks"), count: "\(risks.count)")
                ForEach(Array(risks.enumerated()), id: \.offset) { _, it in
                    CallNotesOwnerLine(main: Text(CallNotes.md(it.text)).font(t.homeText(16)), owner: "") {
                        if !it.t.isEmpty { CallNotesTime(time: it.t, onTime: onTime) }
                    }
                }
            }
        }
        if !open.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.mn.open"), count: "\(open.count)")
                ForEach(Array(open.enumerated()), id: \.offset) { _, it in CallNotesTimedRow(it: it, onTime: onTime) }
            }
        }
        if !threads.isEmpty {     // ask threads B4: the questions asked in the tips window during the call
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.mn.threads"), count: "\(threads.count)")
                ForEach(Array(threads.enumerated()), id: \.offset) { _, it in CallNotesTimedRow(it: it, onTime: onTime) }
            }
        }
        if decisions.isEmpty && tasks.isEmpty && !own && lead == nil && risks.isEmpty && open.isEmpty && threads.isEmpty {
            Text(emptyText ?? L("page.sum.nothingDecided")).font(t.homeText(15)).foregroundStyle(PN.C.text3)
        }
    }
}

extension CallNotesListBlocks where OwnTasks == EmptyView {
    init(m: MeetingNotes.Notes?, lists: CallLists.Lists, taskDone: [Bool] = [], onTime: ((String) -> Void)? = nil,
         parts: Set<String> = ["decisions", "tasks", "risks", "open", "threads"], emptyText: String? = nil,
         leadTasks: AnyView? = nil, taskFooter: ((Int) -> AnyView)? = nil) {
        self.init(m: m, lists: lists, hasOwnTasks: false, taskDone: taskDone, onTime: onTime, parts: parts, emptyText: emptyText,
                  leadTasks: leadTasks, taskFooter: taskFooter, ownTasks: { EmptyView() })
    }
}

/// PB-329: notes text that is not Meeting notes, as plain blocks (TeamCallNotes.blocks): headings, items, paragraphs.
struct CallNotesTextBlocks: View {
    let blocks: [TeamCallNotes.Block]
    @Environment(\.pnTheme) private var t
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { i, b in
                switch b.kind {
                case .heading:
                    PageSectionHead(title: b.text) { if !b.t.isEmpty { CallNotesTime(time: b.t) } }
                        .padding(.top, i == 0 ? 0 : 18)
                case .item:
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(CallNotes.md(b.text)).font(t.homeText(16)).lineSpacing(2).foregroundStyle(PN.C.text)
                            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        if !b.t.isEmpty { CallNotesTime(time: b.t) }
                    }
                    .pageRow()
                case .text:
                    Text(CallNotes.md(b.text)).font(t.homeText(16)).lineSpacing(3).foregroundStyle(PN.C.text2)
                        .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 6)
                }
            }
        }
    }
}
