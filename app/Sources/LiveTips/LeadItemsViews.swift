import AppKit
import LiveTipsCore
import SwiftUI

/// PB-330 (owner 23.12, option B): a team lead's tasks and comments on a member's call. The rules (parse, rights, bodies,
/// outcomes, the outbox) are LiveTipsCore/LeadItems.swift (CoreChecks leadItemsPB330); this file asks the server and
/// draws. Nothing of it writes the member's notes, transcript or commitments file: the items are the server's, kept here
/// in memory for this session, and the lead's unsent drafts (their own text only) in Application Support.
@MainActor
final class LeadItemsStore: ObservableObject {
    static let shared = LeadItemsStore()

    /// Server call id -> the answer (nil: not asked yet, or no route, no right, an older server: nothing shows)
    @Published private(set) var lists: [String: LeadItems.List] = [:]
    @Published private(set) var outbox = LeadItems.Outbox()
    /// Server call id -> a plain line about the last send or change ("" when none)
    @Published var notes: [String: String] = [:]
    /// Server call id -> the member's call on this Mac (for Tracker > On you): its transcript, live folder and project
    struct Place: Equatable { var org: String; var file: String; var folder: String; var project: String }
    @Published private(set) var places: [String: Place] = [:]
    /// The lead's page asks for its call's org; the member's page names its file
    private var orgs: [String: String] = [:]
    /// Drafts the server refused or the right switched off: kept with the reason, never sent again by themselves
    @Published private(set) var held: [String: String] = [:]
    private var loading = Set<String>(), flushing = Set<String>()

    /// Shot mode only: fixed answers by call id, nothing is asked; `shotMemberCall` stands for the member page's call id.
    nonisolated(unsafe) static var shot: [String: LeadItems.List]?
    nonisolated(unsafe) static var shotMemberCall: String?

    private var outboxURL: URL { AppPaths.support.appendingPathComponent("lead-items-outbox.json") }

    private init() {
        let u = outboxURL
        if !SheetShots.active {          // read off the main thread; a draft added meanwhile is kept
            Task.detached(priority: .utility) {
                let box = LeadItems.Outbox.decode(try? Data(contentsOf: u))
                await MainActor.run {
                    let s = LeadItemsStore.shared
                    for d in box.drafts where !s.outbox.drafts.contains(where: { $0.id == d.id }) { s.outbox.keep(d) }
                }
            }
        }
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { LeadItemsStore.shared.lists = [:]; LeadItemsStore.shared.places = [:] }
        }
    }

    var me: String { PacenoteAccount.shared.me?.userID ?? "" }

    func list(_ call: String) -> LeadItems.List? { Self.shot?[call] ?? lists[call] }

    /// GET; then the drafts of this call still waiting are sent again (same ids). `place`: the member's own call.
    func load(call: String, org: String, place: Place? = nil) async {
        orgs[call] = org
        if let p = place { places[call] = p }
        if Self.shot != nil { return }
        guard let path = LeadItems.path(call: call, org: org), loading.insert(call).inserted else { return }
        defer { loading.remove(call) }
        guard let r = try? await PacenoteAccount.shared.api("GET", path) else { return }      // offline: what was shown stays
        if let l = LeadItems.list(r.0, status: r.1) { lists[call] = l } else if r.1 != 200 && r.1 < 500 { lists[call] = nil }
        if !outbox.pending(call: call, me: me).isEmpty { await flush(call: call) }
    }

    /// The lead drops a draft the server refused (the text was theirs only).
    func discard(_ id: String) {
        outbox.remove(id); held[id] = nil; saveOutbox()
    }

    private func saveOutbox() {
        let data = outbox.encode(), u = outboxURL
        BackgroundIO.saveQueue.async { try? data.write(to: u, options: .atomic) }
    }

    /// What a send from the form came to.
    enum Added: Equatable {
        /// The server has it: the form clears
        case sent
        /// Kept in the outbox and shown as "Send again": the form clears, the same id goes later (never a second draft)
        case waiting
        /// Not sent and not kept (switched off, refused): the form keeps its text, with the line
        case keep(String)
    }

    /// The lead adds a task or a comment. The draft is kept on disk first, so a failed send is sent again with the same id.
    func add(_ draft: LeadItems.Draft) async -> Added {
        var d = draft; d.by = me
        if Self.shot != nil { return .sent }
        outbox.keep(d); saveOutbox()
        switch await send(d) {
        case .done: return .sent
        case .later: return .waiting
        case .off, .stale, .refused:
            outbox.remove(d.id); held[d.id] = nil; saveOutbox()      // the form still has the text
            return .keep(notes[d.call] ?? L("lead.err.refused"))
        }
    }

    /// One POST of a kept draft. Refused or off: the draft stays, held with its reason (the page shows it with Discard),
    /// so no text is lost; only the automatic retry stops for it.
    @discardableResult
    private func send(_ d: LeadItems.Draft) async -> LeadItems.Sent {
        guard let path = LeadItems.path(call: d.call, org: d.org) else {
            held[d.id] = L("lead.err.refused"); notes[d.call] = L("lead.err.refused"); return .refused(0)
        }
        let out: LeadItems.Sent
        do {
            let r = try await PacenoteAccount.shared.api("POST", path, body: LeadItems.postBody(d))
            out = LeadItems.sent(post: r.0, status: r.1)
        } catch { out = .later }
        switch out {
        case .done(let it):
            outbox.remove(d.id); held[d.id] = nil; saveOutbox(); notes[d.call] = ""
            if let it { lists[d.call]?.put(it) } else { await reload(d.call) }
        case .later:
            notes[d.call] = L("lead.err.later")
        case .off:
            if var l = lists[d.call] { l.canAdd = false; lists[d.call] = l }      // earlier items stay shown
            held[d.id] = L("lead.err.off"); notes[d.call] = L("lead.err.off")
        case .stale, .refused:
            held[d.id] = L("lead.err.refused"); notes[d.call] = L("lead.err.refused")
        }
        return out
    }

    private func reload(_ call: String) async {
        guard let path = LeadItems.path(call: call, org: orgs[call] ?? ""), let r = try? await PacenoteAccount.shared.api("GET", path),
              let l = LeadItems.list(r.0, status: r.1) else { return }
        lists[call] = l
    }

    /// Sends this call's waiting drafts again (the page's Send again, and every load). A held draft is skipped unless
    /// the lead asks (`force`); the first one still not reached stops the round.
    func flush(call: String, force: Bool = false) async {
        guard flushing.insert(call).inserted else { return }
        defer { flushing.remove(call) }
        for d in outbox.pending(call: call, me: me) where force || held[d.id] == nil {
            if await send(d) == .later { break }
        }
    }

    /// A change of one item (text, owner, date, tick, decline or bring back). Only what the rights allow is sent
    /// (LeadItems.patchBody). Returns nil when done, else the line to show.
    @discardableResult
    func change(_ it: LeadItems.Item, call: String, _ c: LeadItems.Change) async -> String? {
        if Self.shot != nil {       // shot mode: the change shows at once, nothing is sent
            var x = it
            if let v = c.status { x.status = v }; if let v = c.state { x.state = v }; if let v = c.text { x.text = v }
            Self.shot?[call]?.put(x); objectWillChange.send(); return nil
        }
        guard let path = LeadItems.itemPath(call: call, item: it.id, org: orgs[call] ?? places[call]?.org ?? ""),
              let body = LeadItems.patchBody(it, c, me: me) else { return nil }
        let out: LeadItems.Sent
        do {
            let r = try await PacenoteAccount.shared.api("PATCH", path, body: body)
            out = LeadItems.sent(patch: r.0, status: r.1)
        } catch { out = .later }
        switch out {
        case .done(let x):
            notes[call] = ""
            if let x { lists[call]?.put(x) } else { await reload(call) }
            return nil
        case .stale(let x):
            if let x { lists[call]?.put(LeadItems.merged(stale: x, local: it)) }
            await reload(call)      // the 409 carries no text, owner or rights: read the item as it is now
            let s = L("lead.err.stale"); notes[call] = s; return s
        case .later:
            let s = L("lead.err.offline"); notes[call] = s; return s
        case .off:
            if var l = lists[call] { l.canAdd = false; lists[call] = l }      // earlier items stay shown
            let s = L("lead.err.off"); notes[call] = s; return s
        case .refused:
            let s = L("lead.err.refused"); notes[call] = s; return s
        }
    }

}

// MARK: the lead's page

/// The lead's part of a team call's tasks block: the lead's tasks with their comments, the drafts waiting to be sent,
/// and Add task (text, owner, date). Drawn only when the server offers adding (`enabled` and `can_add`).
struct LeadTasksLeadView: View {
    let call: String
    let org: String
    @ObservedObject private var store = LeadItemsStore.shared
    @State private var adding = false
    @State private var text = ""
    @State private var owner = ""
    @State private var hasDate = false
    @State private var date = ShotDemo.now
    @State private var problem = ""
    @State private var sending = false
    @State private var showDeclined = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        // switched off later: what was added stays visible, only adding stops (an open form stays, with its text)
        if let l = store.list(call), l.enabled || !l.items.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(l.activeTasks) { it in LeadTaskRow(item: it, call: call, org: org) }
                ForEach(store.outbox.pending(call: call, me: store.me).filter { $0.kind == "task" }) { d in
                    LeadPendingRow(draft: d, reason: store.held[d.id]) { Task { await store.flush(call: call, force: true) } }
                }
                if !l.declinedTasks.isEmpty {     // the member declined it: folded, never gone
                    HomeLink(L(showDeclined ? "lead.declined.hide" : "lead.declined.show", ["n": "\(l.declinedTasks.count)"]), size: 12) { showDeclined.toggle() }
                        .padding(.top, 8)
                    if showDeclined { ForEach(l.declinedTasks) { it in LeadTaskRow(item: it, call: call, org: org) } }
                }
                if l.offersAdd || adding { addPart }
                let note = problem.isEmpty ? (store.notes[call] ?? "") : problem
                if !note.isEmpty { LeadNote(text: note) }
            }
        }
    }

    @ViewBuilder private var addPart: some View {
        if adding {
            VStack(alignment: .leading, spacing: 8) {
                TextField(L("lead.add.textPh"), text: $text, axis: .vertical).textFieldStyle(.roundedBorder).lineLimit(1...4)
                    .accessibilityLabel(L("lead.add.text"))
                HStack(spacing: 10) {
                    TextField(L("lead.add.ownerPh"), text: $owner).textFieldStyle(.roundedBorder).frame(maxWidth: 200)
                        .accessibilityLabel(L("lead.add.owner"))
                    Toggle(L("lead.add.date"), isOn: $hasDate).toggleStyle(.pnCheckbox)
                    if hasDate { DatePicker("", selection: $date, displayedComponents: .date).labelsHidden().fixedSize() }
                    Spacer()
                    Button(L("common.cancel")) { adding = false; problem = "" }.buttonStyle(.pnTertiary)
                    Button(L("lead.add.send")) { submit() }.buttonStyle(.pnPrimary)
                        .disabled(sending || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .padding(.vertical, 10)
        } else {
            HomeLink(L("lead.addTask")) { adding = true }.padding(.top, 10)
        }
    }

    private func submit() {
        guard !sending else { return }
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; f.locale = Locale(identifier: "en_US_POSIX")
        guard let d = LeadItems.draft(kind: "task", call: call, org: org, text: text, assignee: owner, dueDate: hasDate ? f.string(from: date) : "") else { return }
        sending = true
        Task {
            defer { sending = false }
            switch await store.add(d) {
            case .sent, .waiting:       // waiting: the pending row says so and sends the same id again
                text = ""; owner = ""; hasDate = false; adding = false; problem = ""
            case .keep(let line):
                problem = line          // the text stays in the field
            }
        }
    }
}

/// A draft of the lead not on the server yet: "Send again", or why it was refused and Discard (the text is theirs).
struct LeadPendingRow: View {
    let draft: LeadItems.Draft
    let reason: String?
    let resend: () -> Void
    @ObservedObject private var store = LeadItemsStore.shared
    @Environment(\.pnTheme) private var t
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(draft.text).font(t.homeText(draft.kind == "task" ? 16 : 14)).foregroundStyle(PN.C.text2)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                HomeLink(L("lead.sendAgain"), size: 12) { resend() }
                if reason != nil { HomeLink(L("lead.discard"), size: 12) { store.discard(draft.id) } }
            }
            Text(reason ?? L("lead.notSent")).font(t.homeText(12)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 6)
    }
}

/// A plain line under the block (a send that waits, the right switched off).
struct LeadNote: View {
    let text: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text(text).font(t.homeText(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true).padding(.top, 8)
    }
}

/// The comments under one task (a task of the call or a lead's task), and Comment for the lead. `taskID` nil: the
/// row has no server id, so there is nothing to comment on.
struct LeadCommentsView: View {
    let call: String
    let org: String
    let taskID: String?
    @ObservedObject private var store = LeadItemsStore.shared
    @State private var open = false
    @State private var text = ""
    @State private var problem = ""
    @State private var showDeclined = false
    @State private var sending = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        if let tid = taskID, let l = store.list(call) {
            let all = l.comments(on: tid)
            let active = all.filter { !$0.isDeclined }, declined = all.filter(\.isDeclined)
            let pending = store.outbox.pending(call: call, me: store.me).filter { $0.kind == "comment" && $0.taskID == tid }
            if !all.isEmpty || !pending.isEmpty || l.offersAdd || open {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(active) { c in LeadCommentRow(item: c, call: call) }
                    ForEach(pending) { d in
                        LeadPendingRow(draft: d, reason: store.held[d.id]) { Task { await store.flush(call: call, force: true) } }
                    }
                    if !declined.isEmpty {
                        HomeLink(L(showDeclined ? "lead.declined.hide" : "lead.declined.show", ["n": "\(declined.count)"]), size: 12) { showDeclined.toggle() }
                        if showDeclined { ForEach(declined) { c in LeadCommentRow(item: c, call: call) } }
                    }
                    if l.offersAdd || open { commentPart(tid) }
                    if !problem.isEmpty { LeadNote(text: problem) }
                }
                .padding(.leading, 24).padding(.bottom, 6)
            }
        }
    }

    @ViewBuilder private func commentPart(_ tid: String) -> some View {
        if open {
            HStack(spacing: 8) {
                TextField(L("lead.comment.ph"), text: $text).textFieldStyle(.roundedBorder).onSubmit { submit(tid) }
                    .accessibilityLabel(L("lead.comment"))
                Button(L("common.cancel")) { open = false; problem = "" }.buttonStyle(.pnTertiary)
                Button(L("lead.add.send")) { submit(tid) }.buttonStyle(.pnSecondary)
                    .disabled(sending || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        } else {
            HomeLink(L("lead.comment"), size: 12) { open = true }
        }
    }

    private func submit(_ tid: String) {
        guard !sending, let d = LeadItems.draft(kind: "comment", call: call, org: org, text: text, taskID: tid) else { return }
        sending = true
        Task {
            defer { sending = false }
            switch await store.add(d) {
            case .sent, .waiting: text = ""; open = false; problem = ""
            case .keep(let line): problem = line
            }
        }
    }
}

/// One comment: who wrote it, the text, and what this person may do with it (the server's rights).
struct LeadCommentRow: View {
    let item: LeadItems.Item
    let call: String
    @ObservedObject private var store = LeadItemsStore.shared
    @State private var editing = false
    @State private var text = ""
    @Environment(\.pnTheme) private var t

    var body: some View {
        let r = LeadItems.rights(item, me: store.me)
        VStack(alignment: .leading, spacing: 2) {
            if editing {
                HStack(spacing: 8) {
                    TextField("", text: $text).textFieldStyle(.roundedBorder).onSubmit { save() }
                    Button(L("common.cancel")) { editing = false }.buttonStyle(.pnTertiary)
                    Button(L("lead.save")) { save() }.buttonStyle(.pnSecondary)
                }
            } else {
                (Text(L("lead.commentBy", ["name": item.author.name.isEmpty ? L("team.someone") : item.author.name]) + " ").foregroundColor(PN.C.text3)
                 + Text(item.text).foregroundColor(item.isDeclined ? PN.C.text3 : PN.C.text))
                    .font(t.homeText(14)).strikethrough(item.isDeclined).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 10) {
                if r.text && !editing { HomeLink(L("lead.edit"), size: 12) { text = item.text; editing = true } }
                if r.decline {
                    HomeLink(L(item.isDeclined ? "lead.restore" : "lead.decline"), size: 12) {
                        Task { await store.change(item, call: call, .init(state: item.isDeclined ? "active" : "declined")) }
                    }
                }
            }
        }
    }

    private func save() {
        editing = false
        Task { await store.change(item, call: call, .init(text: text)) }
    }
}

/// One lead's task in the tasks block: the tick (the call's owner), the text, "Added by <name>", the owner and the date;
/// its comments under it. What may be changed comes from the server's rights only.
struct LeadTaskRow: View {
    let item: LeadItems.Item
    let call: String
    var org = ""
    @ObservedObject private var store = LeadItemsStore.shared
    @State private var editing = false
    @State private var text = ""
    @State private var owner = ""
    @State private var due = ""
    @Environment(\.pnTheme) private var t

    var body: some View {
        let r = LeadItems.rights(item, me: store.me)
        let day = item.isDone ? L("page.tasks.doneWord") : item.dueDate.isEmpty ? L("page.tasks.noDate") : Register.dueText(item.dueDate)
        VStack(alignment: .leading, spacing: 0) {
            if t.style == .daybook {      // a narrow column: the owner and the day stand in the quiet line under the text
                main(r).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 5)
            } else {
                CallNotesOwnerLine(main: main(r), owner: item.assignee) {
                    Text(day).font(t.homeMono(12)).foregroundStyle(PN.C.text3).lineLimit(1).fixedSize()
                }
            }
            if editing { editPart } else { actions(r) }
            LeadCommentsView(call: call, org: org, taskID: item.id)
        }
    }

    private func main(_ r: LeadItems.Rights) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            if r.tick {
                Toggle("", isOn: Binding(get: { item.isDone }, set: { on in
                    Task { await store.change(item, call: call, .init(status: on ? "done" : "open")) } }))
                    .toggleStyle(.pnCheckbox).labelsHidden().accessibilityLabel(L("reg.markDoneA11y", ["text": item.text]))
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(item.text).font(t.homeText(t.style == .daybook ? 15 : 16)).foregroundStyle(item.isDone || item.isDeclined ? PN.C.text3 : PN.C.text)
                    .strikethrough(item.isDone || item.isDeclined).fixedSize(horizontal: false, vertical: true)
                Text(([L("lead.addedBy", ["name": item.author.name.isEmpty ? L("team.someone") : item.author.name])]
                    + (t.style == .daybook ? [item.assignee, item.dueDate.isEmpty ? "" : Register.dueText(item.dueDate)].filter { !$0.isEmpty } : [])).joined(separator: " · "))
                    .font(t.homeText(12)).foregroundStyle(PN.C.text3)
            }
        }
    }

    @ViewBuilder private func actions(_ r: LeadItems.Rights) -> some View {
        if r.text || r.fields || r.decline {
            HStack(spacing: 10) {
                if r.text || r.fields {
                    HomeLink(L("lead.edit"), size: 12) { text = item.text; owner = item.assignee; due = item.dueDate; editing = true }
                }
                if r.decline {
                    HomeLink(L(item.isDeclined ? "lead.restore" : "lead.decline"), size: 12) {
                        Task { await store.change(item, call: call, .init(state: item.isDeclined ? "active" : "declined")) }
                    }
                }
            }
            .padding(.leading, t.style != .daybook ? 2 : r.tick ? 30 : 0).padding(.bottom, 4)       // Daybook: under the text, not under the box
        }
    }

    private var editPart: some View {
        let r = LeadItems.rights(item, me: store.me)
        return VStack(alignment: .leading, spacing: 6) {
            if r.text { TextField(L("lead.add.textPh"), text: $text, axis: .vertical).textFieldStyle(.roundedBorder).lineLimit(1...4) }
            HStack(spacing: 8) {
                if r.fields {
                    TextField(L("lead.add.ownerPh"), text: $owner).textFieldStyle(.roundedBorder).frame(maxWidth: 200)
                    TextField(L("lead.add.datePh"), text: $due).textFieldStyle(.roundedBorder).frame(maxWidth: 130)
                }
                Spacer()
                Button(L("common.cancel")) { editing = false }.buttonStyle(.pnTertiary)
                Button(L("lead.save")) {
                    editing = false
                    let c = LeadItems.Change(text: r.text ? text : nil, assignee: r.fields ? owner : nil,
                                             dueDate: r.fields && (due.isEmpty || LeadItems.isDay(due)) ? due : nil)
                    Task { await store.change(item, call: call, c) }
                }
                .buttonStyle(.pnPrimary)
            }
        }
        .padding(.vertical, 6)
    }
}

// MARK: the member's page

/// The member's part of the tasks block: the lead's tasks with "Added by <name>", their comments, the tick, Edit,
/// Decline; declined ones folded away (never deleted) and brought back from there.
struct LeadTasksMemberView: View {
    let call: String
    @ObservedObject private var store = LeadItemsStore.shared
    @State private var showDeclined = false

    var body: some View {
        if let l = store.list(call), !l.tasks.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(l.activeTasks) { it in LeadTaskRow(item: it, call: call) }
                if !l.declinedTasks.isEmpty {
                    HomeLink(L(showDeclined ? "lead.declined.hide" : "lead.declined.show", ["n": "\(l.declinedTasks.count)"]), size: 12) { showDeclined.toggle() }
                        .padding(.top, 8)
                    if showDeclined { ForEach(l.declinedTasks) { it in LeadTaskRow(item: it, call: call) } }
                }
                if let n = store.notes[call], !n.isEmpty { LeadNote(text: n) }
            }
        }
    }
}

/// Comments of the lead on tasks the member's page does not show (a task removed since): kept visible, never dropped.
struct LeadLooseCommentsView: View {
    let call: String
    let known: Set<String>
    @ObservedObject private var store = LeadItemsStore.shared
    @Environment(\.pnTheme) private var t
    var body: some View {
        if let l = store.list(call) {
            let loose = l.looseComments(known: known).filter { !$0.isDeclined }
            if !loose.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("lead.otherComments")).font(t.homeText(13, .semibold)).foregroundStyle(PN.C.text2)
                    ForEach(loose) { c in LeadCommentRow(item: c, call: call) }
                }
                .padding(.top, 10)
            }
        }
    }
}

// MARK: Settings > Team: the organization owner's switch

/// "Leads can add tasks and comments to members' calls": on by default, only the organization's owner sees it, and only
/// when the server's policy has the key (an older server: no row). The value is read by TeamSettingsModel.load.
struct LeadItemsPolicySection: View {
    let org: PacenoteServer.Org
    let on: Bool?
    let busy: Bool
    let change: (Bool) -> Void

    var body: some View {
        if LeadItems.ownsSwitch(org), let v = on {
            Section {
                Toggle(isOn: Binding(get: { v }, set: { change($0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(L("lead.policy"))
                        Text(L("lead.policy.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    }
                }
                .disabled(busy)
            } header: { Text(L("lead.policy.head")) }
        }
    }
}
