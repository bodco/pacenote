// A colleague's call in the style Daybook, for the lead or a person it was opened to: the coloured head of the own call page,
// the next steps, decisions and risks with their comments, the notes next to them. The loading and the sections are
// TeamCallPage's (TeamTab.swift) and the notes are its blocks (CallNotesBlocks.swift); the sheet, sales and analysis
// stand behind "...".

import LiveTipsCore
import SwiftUI

extension TeamCallPage {
    /// The analysis is for the lead only; a person the call was opened to gets neither it nor the Meeting Sheet.
    private var granted: Bool { DayTeamStore.shared.isGranted(callID, org: orgID) }

    /// The sections that are not on the first screen, only those with something in them.
    private func places(_ d: TeamCalls.Detail) -> [String] {
        (d.sheet == nil || granted ? [] : ["sheet"]) + (d.sales == nil ? [] : ["sales"])
            + (sections(d).contains("analysis") && !granted ? ["analysis"] : [])
    }

    var dayTeamPage: some View {
        GeometryReader { g in
            VStack(alignment: .leading, spacing: 0) {
                back
                if let d = detail {
                    DayColoursWatch { dayTeamHead(d) }.padding(.horizontal, 12)      // a new colour of the project shows at once
                    if d.isPrivate && d.title == nil {
                        Text(L("team.private.page")).font(t.homeText(15)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: 560, alignment: .leading).padding(24)
                        Spacer(minLength: 0)
                    } else if places(d).contains(section) {
                        place(d)
                    } else {
                        dayNotes(d, wide: g.size.width >= 760)
                    }
                } else if let p = problem {
                    HStack(spacing: 12) {
                        Text(p).font(t.homeText(15)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true)
                        HomeLink(L("day.team.again")) { problem = nil; Task { await load() } }
                    }
                    .padding(24)
                } else {
                    PNSpinner(size: 22).padding(24)
                }
            }
            .frame(width: g.size.width, height: g.size.height, alignment: .topLeading)
        }
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        .background(PN.C.surface2)
    }

    // MARK: head

    private var back: some View {
        Button { nav.back() } label: {
            HStack(spacing: 5) {
                Image(systemName: "chevron.left").font(.system(size: 12, weight: .semibold))
                Text(nav.path.dropLast().last == .pastCalls ? L("day.nav.calls") : nav.backTitle(at: max(0, nav.path.count - 1))).font(t.homeText(14, .semibold)).lineLimit(1)
            }
            .foregroundStyle(PN.C.text2).padding(.horizontal, 12).frame(height: 40).contentShape(Rectangle())
        }
        .buttonStyle(.plain).keyboardShortcut("[", modifiers: .command).help(L("nav.back.help")).padding(.leading, 8)
    }

    private func dayTeamHead(_ d: TeamCalls.Detail) -> some View {
        let fill = DayInk.fill(d.isPrivate ? nil : DayTeamStore.shared.colour(share.info.projectName), t)
        let hours = d.start.map { L("day.page.to", ["from": HomeView.hhmm($0), "till": HomeView.hhmm($0.addingTimeInterval(Double(d.durationS)))]) } ?? ""
        let mins = L("call.page.minutes", ["n": "\(max(1, notes.minutes))"])
        let who = share.info.ownerName.isEmpty ? owner : share.info.ownerName, p = notes.people
        let when = [who, d.start.map(PastCallsView.dayName) ?? "", hours, mins].filter { !$0.isEmpty }.joined(separator: " · ")
        return VStack(alignment: .leading, spacing: 0) {
            DayHeadRow {
                Text(when).font(t.homeText(15, .semibold)).lineLimit(1).help(L(lead.list(callID)?.offersAdd == true ? "lead.readonlyExceptTasks" : "team.readonly") + (who.isEmpty ? "" : "\n" + L("team.page.voice", ["name": who])))
            } people: {
                DayPeople(names: d.isPrivate && d.title == nil ? [] : p.ours + p.theirs + p.other, ground: fill)
            }
            .frame(minHeight: 32)
            Text(d.title.map { $0.isEmpty ? L("team.untitled") : $0 } ?? L("team.private")).font(t.homeDisplay(28, .bold)).tracking(-0.5).lineLimit(2).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).padding(.top, 4).help(share.info.projectName).accessibilityAddTraits(.isHeader)
            if hasButtons(d) { DayButtons { buttons(d) }.padding(.top, 14) }
            if let n = remoteNote { Text(n).font(t.homeText(14)).padding(.top, 10) }
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 24).padding(.top, 14).padding(.bottom, 18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(fill, in: RoundedRectangle(cornerRadius: t.radiusCard - 4))
    }

    private func files(_ d: TeamCalls.Detail) -> Bool { d.recording != nil || d.transcript != nil || (!remotePicks.isEmpty && !remoteDown) }
    private func hasButtons(_ d: TeamCalls.Detail) -> Bool { files(d) || !places(d).isEmpty || share.info.canSet && share.access != nil }

    @ViewBuilder private func buttons(_ d: TeamCalls.Detail) -> some View {
        if let u = d.recording { Button(L("day.team.rec")) { drive(u, "open_drive_recording") }.buttonStyle(DayHeroButtonStyle(main: true)).help(L("team.drive.rec") + "\n" + L("team.drive.note")) }
        if let u = d.transcript { Button(L("day.team.transcript")) { drive(u, "open_drive_transcript") }.buttonStyle(DayHeroButtonStyle()).help(L("team.drive.transcript") + "\n" + L("team.drive.note")) }
        DayAccessButton(share: share)
        if !places(d).isEmpty || (!remotePicks.isEmpty && !remoteDown) {
            DayMenu {
                ForEach(places(d), id: \.self) { k in Button(L("team.sec." + k)) { section = k } }
                if !remotePicks.isEmpty && !remoteDown {
                    Section(L("day.team.files")) { ForEach(remotePicks) { p in Button(p.item.name) { remoteOpen(p) } } }
                }
            } label: {
                Image(systemName: "ellipsis").font(.system(size: 15, weight: .semibold))
                    .frame(width: DayHeroButtonStyle.height, height: DayHeroButtonStyle.height)
                    .background(Color.white.opacity(0.17), in: RoundedRectangle(cornerRadius: t.radiusButton)).contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("day.team.more")).accessibilityLabel(L("day.team.more"))
        }
    }

    private func drive(_ u: URL, _ action: String) {
        AnalyticsTracker.shared.action(action, scr: "team_call_page", o: orgID)
        NSWorkspace.shared.open(u)
    }

    // MARK: the rest

    /// A section from "...", with the way back to the notes.
    private func place(_ d: TeamCalls.Detail) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(spacing: 8) {
                    Button { section = "summary" } label: {
                        Image(systemName: "chevron.left").font(.system(size: 12, weight: .semibold)).foregroundStyle(PN.C.text2).frame(width: 28, height: 28).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).help(L("team.sec.summary")).accessibilityLabel(L("team.sec.summary"))
                    Text(L("team.sec." + section)).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                }
                content(d).frame(maxWidth: 760, alignment: .leading)
            }
            .padding(.horizontal, 16).padding(.vertical, 14).frame(maxWidth: .infinity, alignment: .leading)
        }
        .id(section)            // another place opens from its top, with its name and the way back
    }

    private func dayNotes(_ d: TeamCalls.Detail, wide: Bool) -> some View {
        let tasks = share.shown(d.tasks, "task"), decisions = share.shown(d.decisions, "decision"), risks = share.shown(d.risks, "risk")
        let extra = leadTasks       // PB-330: the lead's tasks and Add task, under the tasks wherever the page has them
        let lists = !(tasks.isEmpty && decisions.isEmpty && risks.isEmpty) || share.comments != nil || share.canEdit || (extra != nil && notes.lists.tasks.isEmpty)
        let threads = CallSharing.placed(CallSharing.threads(share.comments ?? []), items: Set((tasks + decisions + risks).map(\.id)))
        // what only the notes have: a list the server has no rows of, the open questions and the questions of the call
        let l = notes.lists, m = notes.notes
        let parts = Set((tasks.isEmpty && !l.tasks.isEmpty ? ["tasks"] : []) + (decisions.isEmpty && !l.decisionItems.isEmpty ? ["decisions"] : [])
            + (risks.isEmpty && !l.riskItems.isEmpty ? ["risks"] : []) + (m?.open.isEmpty == false ? ["open"] : []) + (m?.threads.isEmpty == false ? ["threads"] : []))
        let text = m != nil || !parts.isEmpty || !notes.rest.isEmpty
        let layout = wide && lists && text ? AnyLayout(HStackLayout(alignment: .top, spacing: 28)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 22))
        return ScrollView {
            layout {
                if lists {
                    VStack(alignment: .leading, spacing: 20) {
                        DaySharedList(share: share, title: L("page.tab.nextSteps"), kind: "task", lines: tasks, threads: threads.at, extra: parts.contains("tasks") ? nil : extra) { id in
                            lead.list(callID) == nil || id.hasPrefix("tasks-") || !LeadItems.safeID(id) ? nil : AnyView(LeadCommentsView(call: callID, org: orgID, taskID: id))
                        }
                        DaySharedList(share: share, title: L("day.page.decided"), kind: "decision", lines: decisions, threads: threads.at)
                        DaySharedList(share: share, title: L("team.sec.risks"), kind: "risk", lines: risks, threads: threads.at)
                        DayCallComments(share: share, threads: threads.rest)
                    }
                    .frame(maxWidth: wide ? .infinity : 760, alignment: .topLeading)
                }
                if text {
                    VStack(alignment: .leading, spacing: 26) {
                        if let m { CallNotesSummaryBlocks(m: m) }
                        if !parts.isEmpty { CallNotesListBlocks(m: m, lists: l, taskDone: notes.taskDone, parts: parts, leadTasks: extra) }
                        if !notes.rest.isEmpty { CallNotesTextBlocks(blocks: notes.rest) }
                    }
                    .environment(\.pageFlat, true).environment(\.pageDay, PageDay())
                    .frame(maxWidth: 760, alignment: .topLeading)
                } else if !lists {
                    Text(L("team.none")).font(t.homeText(15)).foregroundStyle(PN.C.text2)
                }
            }
            .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 24).frame(maxWidth: .infinity, alignment: .topLeading)
        }
    }
}

/// A heading with its lines; an editor also has a plus.
private struct DaySharedList: View {
    @ObservedObject var share: DayCallShare
    let title: String
    let kind: String
    let lines: [TeamCalls.Line]
    let threads: [String: [CallSharing.Thread]]
    /// PB-330: after the lines, and under one of them by its id
    var extra: AnyView? = nil
    var footer: (String) -> AnyView? = { _ in nil }
    @State private var adding = false

    var body: some View {
        if !lines.isEmpty || share.canEdit || extra != nil {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 4) {
                    DayHead(text: title)
                    if share.canEdit { HomeIconButton(symbol: "plus", label: L("day.team.i.new")) { adding = true } }
                }
                .frame(minHeight: 24)
                ForEach(lines) { l in
                    DaySharedRow(share: share, line: l, kind: kind, threads: threads[l.id] ?? [])
                    if let f = footer(l.id) { f }
                }
                if let extra { extra }
                DayAddItem(share: share, kind: kind, open: $adding)
            }
        }
    }
}

/// The comments on the call itself, and the field for a new one. The author's own page can use it too.
struct DayCallComments: View {
    @ObservedObject var share: DayCallShare
    let threads: [CallSharing.Thread]
    /// The items the page has no row of its own for, by id.
    var names: [String: String] = [:]
    @Environment(\.pnTheme) private var t

    var body: some View {
        if share.comments != nil, share.canComment || share.drafts["call"] != nil || !threads.isEmpty || share.trouble["load"] != nil {
            VStack(alignment: .leading, spacing: 6) {
                DayHead(text: L("day.team.c.title"))
                if let s = share.trouble["load"] {
                    HStack(spacing: 12) {
                        Text(s).font(t.homeText(14)).foregroundStyle(PN.C.recText)
                        HomeLink(L("day.team.again")) { Task { await share.loadComments() } }
                    }
                }
                DayThreads(share: share, threads: threads) { a in
                    switch a {
                    case .moment(let s): return String(format: "%d:%02d", s / 60, s % 60)
                    case .item(_, let id): return names[id] ?? L("day.team.c.gone")
                    case .call, .unknown: return ""
                    }
                }
                if share.canComment || share.drafts["call"] != nil { DayCommentBox(share: share, place: "call", anchor: .call).padding(.top, 4) }
            }
        }
    }
}
