// What people do with one shared call: comments, "Who can open it" and edits of its items (style Daybook). One object holds
// the state of a call and talks to the server; the views are drawn from its plain values and hide themselves while the
// organization has no call_sharing or the server does not answer for it. The rules are CallSharing's (LiveTipsCore).

import LiveTipsCore
import SwiftUI

@MainActor
final class DayCallShare: ObservableObject {
    @Published private(set) var info = CallSharing.Info()
    /// nil: no comments here (not switched on, or an older server).
    @Published private(set) var comments: [CallSharing.Comment]?
    /// nil: no "Who can open it" here.
    @Published private(set) var access: CallSharing.Access?
    /// What was typed and is not sent yet, by its place ("call", an item's id, "re:" + a comment's id).
    @Published var drafts: [String: CallSharing.Draft] = [:]
    @Published private(set) var busy = Set<String>()
    /// What went wrong, by the place it went wrong in.
    @Published private(set) var trouble: [String: String] = [:]
    /// Items as the server answered an edit, over those the page was read with.
    @Published private(set) var lines: [String: TeamCalls.Line] = [:]
    @Published private(set) var added: [String: [TeamCalls.Line]] = [:]
    private var newIDs: [String: String] = [:]
    private(set) var org = "", call = ""
    private(set) var mine = false
    private var demo = false
    /// The server said in the middle of the work that it has no sharing (503): the controls go, typed text stays.
    @Published private(set) var off = false
    /// The author's own page: the call's items as the server has them, to find the item of a row.
    @Published private(set) var own: TeamCalls.Detail?
    /// Counts what was written here: a list that was asked for before that is not the newest any more.
    private var writes = 0

    var canComment: Bool { !off && comments != nil && info.canComment }
    var canEdit: Bool { !off && info.canEdit && (demo || DayTeamStore.shares(org)) }

    /// `data` is the answer of GET /v1/calls/{id}, read by the page. A private call of someone else has nothing to share.
    func start(org: String, call: String, data: Data) async {
        self.org = org; self.call = call
        guard let i = CallSharing.info(data) else { return }
        info = i
        mine = TeamCalendar.isMine(i.ownerID, me: PacenoteAccount.shared.me?.userID ?? "")
        guard DayTeamStore.shares(org), i.shared else { return }
        async let c: Void = loadComments()
        async let a: Void = loadAccess()
        _ = await (c, a)
    }

    /// The author's own page. The page is there already and does not wait: what the server has for the call comes on top of
    /// it. nil hides it again, and what was typed stays for the same call. No answer leaves the page as it is.
    func startOwn(_ p: CallSharing.Place?) async {
        if ShotDemo.active { if let s = DayTeamShots.own { own = TeamCalls.detail(s.call); mine = true; shotState(s.call, comments: s.comments, access: s.access) }; return }
        if p != CallSharing.Place(org: org, call: call), comments != nil || access != nil || own != nil {
            info = .init(); comments = nil; access = nil; own = nil
        }
        guard let p else { return }
        if p.call != call { drafts = [:]; trouble = [:] }
        org = p.org; call = p.call
        guard let r = await api("GET", "/v1/calls/" + p.call + "?" + TeamCalls.query([("org_id", p.org)])), r.1 == 200, !Task.isCancelled, p.call == call, p.org == org,
              let d = TeamCalls.detail(r.0), let i = CallSharing.info(r.0), TeamCalendar.isMine(i.ownerID, me: PacenoteAccount.shared.me?.userID ?? "") else { return }
        own = d; off = false
        await start(org: p.org, call: p.call, data: r.0)
    }

    private func api(_ method: String, _ path: String, _ body: Data? = nil) async -> (Data, Int)? {
        try? await PacenoteAccount.shared.api(method, path, body: body)
    }
    private func said(_ r: (Data, Int)?) -> String {
        guard let r else { return L("team.err.network") }
        if CallSharing.absent(r.1) && r.1 != 404 { off = true; access = nil; return L("day.team.err.off") }
        switch CallSharing.refusal(r.1, r.0) {
        case .commentsFull: return L("day.team.err.commentsFull")
        case .itemsFull: return L("day.team.err.itemsFull")
        case .hasReplies: return L("day.team.err.hasReplies")
        case .conflict: return L("day.team.err.conflict")
        case nil: break
        }
        if r.1 == 404 || r.1 == 410 { return L("day.team.err.gone") }
        return r.1 == 403 ? L("day.team.err.rights", ["text": PacenoteServer.problem(r.0, status: r.1)]) : r.1 == 429 ? L("day.team.err.slow") : L("team.err.server", ["text": PacenoteServer.problem(r.0, status: r.1)])
    }

    // MARK: comments

    func loadComments() async {
        let k = "load", asked = call, n = writes
        let got = await api("GET", CallSharing.commentsPath(org: org, call: call))
        guard asked == call, !Task.isCancelled else { return }
        if n != writes { await loadComments(); return }
        guard let r = got else { comments = comments ?? []; trouble[k] = said(nil); return }
        if r.1 == 200, let c = CallSharing.comments(r.0) { comments = c; trouble[k] = nil }
        else if CallSharing.absent(r.1) { comments = nil }
        else { comments = comments ?? []; trouble[k] = said(r) }
    }

    func draft(_ place: String, _ anchor: CallSharing.Anchor) -> CallSharing.Draft {
        drafts[place] ?? .init(audience: CallSharing.audiences(mine: mine)[0], anchor: anchor)
    }

    /// Sends what is in the box. The text stays there until the server has it, and a second try carries the same client_id.
    func send(_ place: String) async {
        guard let d = drafts[place], d.ready, !busy.contains(place) else { return }
        busy.insert(place); trouble[place] = nil
        defer { busy.remove(place) }
        let sent = await api("POST", CallSharing.commentsPath(org: org, call: call), d.body)
        guard let r = sent, r.1 == 200 || r.1 == 201 else { trouble[place] = L("day.team.c.notSent") + " " + said(sent); return }
        guard var c = CallSharing.comment(r.0) else { drafts[place] = nil; await loadComments(); return }
        // 200: the first try had arrived after all; what was changed since then goes as an edit
        if r.1 == 200, let change = d.change(from: c) {
            guard let e = await api("PATCH", CallSharing.commentsPath(org: org, call: call, comment: c.id), change), e.1 == 200 else {
                put(c); trouble[place] = L("day.team.c.notSaved"); return
            }
            if let n = CallSharing.comment(e.0) { c = n }
        }
        c.mine = true
        put(c)
        if drafts[place]?.clientID == d.clientID { drafts[place] = nil }
    }

    private func put(_ c: CallSharing.Comment) {
        writes += 1
        var all = comments ?? []
        if let i = all.firstIndex(where: { $0.id == c.id }) { all[i] = c } else { all.append(c) }
        comments = all
    }

    func edit(_ c: CallSharing.Comment, text: String) async -> Bool {
        let sent = await api("PATCH", CallSharing.commentsPath(org: org, call: call, comment: c.id), CallSharing.editBody(text: text))
        guard let r = sent, r.1 == 200 else { trouble[c.id] = L("day.team.c.notSaved") + " " + said(sent); return false }
        trouble[c.id] = nil
        if var n = CallSharing.comment(r.0) { n.mine = true; put(n) } else { await loadComments() }
        return true
    }

    func delete(_ c: CallSharing.Comment) async {
        let sent = await api("DELETE", CallSharing.commentsPath(org: org, call: call, comment: c.id))
        guard let r = sent, [200, 204, 404, 410].contains(r.1) else { trouble[c.id] = L("day.team.c.notDeleted") + " " + said(sent); return }
        writes += 1
        comments?.removeAll { $0.id == c.id || $0.parentID == c.id }
    }

    // MARK: who can open it

    func loadAccess() async {
        guard info.canSet, !demo else { return }
        let asked = call
        guard let r = await api("GET", CallSharing.accessPath(org: org, call: call)), asked == call, !Task.isCancelled else { return }
        access = r.1 == 200 ? CallSharing.access(r.0) : nil
    }

    enum Saved { case ok, changed(CallSharing.Access), failed(String) }

    /// On 409 nothing is written: what is set there now comes back, and the person decides again.
    func save(_ a: CallSharing.Access) async -> Saved {
        if demo { return .changed(access ?? a) }
        guard let r = await api("PUT", CallSharing.accessPath(org: org, call: call), CallSharing.accessBody(a)) else { return .failed(said(nil)) }
        if r.1 == 200 || r.1 == 204 {
            if let n = CallSharing.access(r.0) { access = n } else { await loadAccess() }
            return .ok
        }
        if CallSharing.refusal(r.1, r.0) == .conflict {
            if let n = CallSharing.accessConflict(r.0) { access = n }
            await loadAccess()                                               // with the names, and what changed since
            if let n = access { return .changed(n) }
        }
        return .failed(said(r))
    }

    // MARK: items

    func shown(_ l: [TeamCalls.Line], _ kind: String) -> [TeamCalls.Line] { (l + (added[kind] ?? [])).map { lines[$0.id] ?? $0 } }
    func canEdit(_ id: String) -> Bool { canEdit && info.revs[id] != nil }

    enum Edited { case ok, changed(TeamCalls.Line), failed(String) }

    /// Sends what differs from `old`. On 409 the item as it is now comes back and nothing is written.
    func save(_ old: TeamCalls.Line, _ new: TeamCalls.Line, task: Bool) async -> Edited {
        guard let rev = info.revs[old.id], let body = CallSharing.itemBody(rev: rev, from: old, to: new, task: task) else { return .ok }
        busy.insert(old.id); defer { busy.remove(old.id) }
        guard let r = await api("PATCH", CallSharing.itemPath(org: org, call: call, item: old.id), body) else { return .failed(said(nil)) }
        if r.1 == 200 {
            if let i = CallSharing.item(r.0, over: new) { take(i) } else { lines[old.id] = new; info.revs[old.id] = nil }      // no revision, no second edit
            return .ok
        }
        if CallSharing.refusal(r.1, r.0) == .conflict {
            guard let now = await reread(old.id) else { return .failed(L("day.team.err.gone")) }
            return .changed(now)
        }
        return .failed(said(r))
    }

    /// The whole call as it is now: a stale item's answer has neither its text nor the names. nil: the item is not there.
    private func reread(_ id: String) async -> TeamCalls.Line? {
        guard let r = await api("GET", "/v1/calls/" + call + "?" + TeamCalls.query([("org_id", org)])), r.1 == 200, let d = TeamCalls.detail(r.0), let i = CallSharing.info(r.0) else { return nil }
        info = i
        let all = d.tasks + d.decisions + d.risks
        for l in all where i.items.contains(l.id) { lines[l.id] = l }
        return all.first { $0.id == id }
    }

    private func take(_ i: (line: TeamCalls.Line, rev: Int?)) { lines[i.line.id] = i.line; info.revs[i.line.id] = i.rev }

    /// nil when it is there; else what to say. The same client_id goes with a second try.
    func add(_ kind: String, _ text: String) async -> String? {
        let id = newIDs[kind] ?? UUID().uuidString.lowercased()
        newIDs[kind] = id
        let sent = await api("POST", CallSharing.itemPath(org: org, call: call), CallSharing.newItemBody(clientID: id, kind: kind, text: text))
        guard let r = sent, r.1 == 201 || r.1 == 200, let i = CallSharing.item(r.0, over: .init(id: "", text: text)) else {
            return L("day.team.c.notSaved") + " " + said(sent)
        }
        newIDs[kind] = nil
        info.items.insert(i.line.id); info.revs[i.line.id] = i.rev
        if added[kind]?.contains(where: { $0.id == i.line.id }) != true { added[kind, default: []].append(i.line) }
        return nil
    }

    /// The pictures only.
    func shotState(_ data: Data, comments c: Data, access a: Data) {
        guard ShotDemo.active, let i = CallSharing.info(data) else { return }
        demo = true; info = i; comments = CallSharing.comments(c); access = CallSharing.access(a)
    }
}

// MARK: comments

extension CallSharing.Audience {
    /// Who will see it, in words, before it is sent.
    @MainActor func says(_ author: String, mine: Bool) -> String {
        switch self {
        case .me: return L("day.team.c.onlyMe")
        case .author: return mine ? L("day.team.c.withLead") : L("day.team.c.author", ["name": author])
        case .all: return L("day.team.c.all")
        }
    }
    var symbol: String { self == .me ? "lock.fill" : self == .author ? "person.2.fill" : "globe" }
}

/// The threads under one place of the page.
struct DayThreads: View {
    @ObservedObject var share: DayCallShare
    let threads: [CallSharing.Thread]
    /// Names what a comment is about where it does not stand under it.
    var about: (CallSharing.Anchor) -> String = { _ in "" }

    var body: some View {
        ForEach(threads) { x in
            VStack(alignment: .leading, spacing: 2) {
                DayCommentRow(share: share, c: x.root, about: about(x.root.anchor))
                ForEach(x.replies) { r in DayCommentRow(share: share, c: r, reply: true).padding(.leading, 34) }
                if share.drafts["re:" + x.id] != nil {
                    DayCommentBox(share: share, place: "re:" + x.id, anchor: x.root.anchor, focus: true) { share.drafts["re:" + x.id] = nil }.padding(.leading, 34).padding(.top, 4)
                }
            }
        }
    }
}

private struct DayCommentRow: View {
    @ObservedObject var share: DayCallShare
    let c: CallSharing.Comment
    var about = ""
    var reply = false
    @State private var editing: String?
    @State private var asking = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let name = c.mine ? L("day.you") : c.authorName
        HStack(alignment: .top, spacing: 10) {
            DayAvatar(name: c.authorName, ground: PN.C.surface2).padding(.top, 1)
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(name).font(t.homeText(13, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                    Text([c.created.map(Self.when) ?? "", about].filter { !$0.isEmpty }.joined(separator: " · ")).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
                    if !reply {
                        let who = c.audience?.says(share.info.ownerName, mine: share.mine) ?? L("day.team.c.some")
                        Image(systemName: c.audience?.symbol ?? "questionmark.circle").font(.system(size: 10)).foregroundStyle(PN.C.text3).help(who).accessibilityLabel(who)
                    }
                    Spacer(minLength: 0)
                    menu
                }
                if let e = editing {
                    TextField("", text: Binding(get: { e }, set: { editing = $0 }), axis: .vertical).lineLimit(1...8).dayField(onPlate: false).accessibilityLabel(L("day.team.c.edit"))
                    HStack(spacing: 14) {
                        HomeLink(L("common.save")) { Task { if await share.edit(c, text: e) { editing = nil } } }.disabled(e.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        HomeLink(L("common.cancel"), color: PN.C.text2) { editing = nil }
                    }
                } else {
                    Text(c.text).font(t.homeText(14)).foregroundStyle(PN.C.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                }
                if let s = share.trouble[c.id] { Text(s).font(t.homeText(13)).foregroundStyle(PN.C.recText) }
            }
        }
        .padding(.leading, 6).padding(.vertical, 5)
        .confirmationDialog(L("day.team.c.askDelete"), isPresented: $asking) {
            Button(L("day.team.c.delete"), role: .destructive) { Task { await share.delete(c) } }
        }
    }

    @ViewBuilder private var menu: some View {
        let answers = !reply && share.canComment && CallSharing.Draft(reply: c) != nil, deletes = CallSharing.canDelete(c, myCall: share.mine)
        if answers || c.mine || deletes {
            DayMenu {
                if answers { Button(L("day.team.c.reply")) { if share.drafts["re:" + c.id] == nil { share.drafts["re:" + c.id] = .init(reply: c) } } }
                if c.mine { Button(L("day.team.c.edit")) { editing = c.text } }
                if deletes { Button(L("day.team.c.delete"), role: .destructive) { asking = true } }
            } label: { Image(systemName: "ellipsis").font(.system(size: 12, weight: .semibold)).foregroundStyle(PN.C.text2).frame(width: 28, height: 20).contentShape(Rectangle()) }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("day.team.more")).accessibilityLabel(L("day.team.more"))
        }
    }

    static func when(_ d: Date) -> String { ShotDemo.isToday(d) ? HomeView.hhmm(d) : DayStrip.format(d, "dMMM") + ", " + HomeView.hhmm(d) }
}

/// Where a comment is written. Who will see it stands under the field all the time, before anything is sent.
struct DayCommentBox: View {
    @ObservedObject var share: DayCallShare
    let place: String
    let anchor: CallSharing.Anchor
    var focus = false
    var close: (() -> Void)? = nil
    @FocusState private var typing: Bool
    @Environment(\.pnTheme) private var t

    var body: some View {
        let d = share.draft(place, anchor), busy = share.busy.contains(place), reply = d.parentID != nil
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .bottom, spacing: 8) {
                TextField("", text: Binding(get: { d.text }, set: { var n = share.draft(place, anchor); n.text = $0; share.drafts[place] = n }),
                          prompt: Text(""), axis: .vertical)
                    .modifier(DaySetEmptyHint(text: L(reply ? "day.team.c.reply" : "day.team.c.write"), empty: d.text.isEmpty, side: .leading))
                    .lineLimit(1...6).focused($typing).dayField().disabled(busy).accessibilityLabel(L(reply ? "day.team.c.reply" : "day.team.c.write"))
                Button { Task { await share.send(place) } } label: { Text(L(share.trouble[place] == nil ? "day.team.c.send" : "day.team.again")) }
                    .buttonStyle(PNSolidButtonStyle(height: 40)).disabled(!d.ready || busy).keyboardShortcut(typing ? KeyboardShortcut(.return, modifiers: .command) : nil)
            }
            HStack(spacing: 14) {
                HStack(spacing: 5) {
                    Image(systemName: d.audience.symbol).font(.system(size: 10))
                    Text(d.audience.says(share.info.ownerName, mine: share.mine)).font(t.homeText(13)).lineLimit(2)
                }
                .foregroundStyle(PN.C.text2).accessibilityElement(children: .combine)
                Spacer(minLength: 0)
                if !reply {
                    Toggle(isOn: Binding(get: { d.audience == .me }, set: { on in
                        var n = share.draft(place, anchor); n.audience = on ? .me : CallSharing.audiences(mine: share.mine)[0]; share.drafts[place] = n
                    })) { Text(L("day.team.c.private")).font(t.homeText(13)).foregroundStyle(PN.C.text) }
                        .toggleStyle(.pnCheckbox).disabled(busy).fixedSize()
                }
                if let close { HomeLink(L("common.cancel"), size: 13, color: PN.C.text2, run: close) }
            }
            if let s = share.trouble[place] { Text(s).font(t.homeText(13)).foregroundStyle(PN.C.recText) }
            if d.words.unicodeScalars.count > CallSharing.longest { Text(L("day.team.c.long", ["n": "\(CallSharing.longest)"])).font(t.homeText(13)).foregroundStyle(PN.C.recText) }
        }
        .onAppear { if focus { typing = true } }
    }
}

// MARK: who can open it

/// "Who can open it" on the head of a call; not there for someone who may not set it. The author's own page can use it too.
struct DayAccessButton: View {
    @ObservedObject var share: DayCallShare
    @State private var open = false
    var body: some View {
        if share.info.canSet, share.access != nil {
            Button(L("day.team.a.title")) { open = true }.buttonStyle(DayHeroButtonStyle())
                .sheet(isPresented: $open) { DayAccessSheet(share: share) }
                .onAppear { if ShotDemo.active, DayTeamShots.showAccess { open = true } }
        }
    }
}

struct DayAccessSheet: View {
    @ObservedObject var share: DayCallShare
    @State private var edit: CallSharing.Access?
    @State private var note = ""
    @State private var saving = false
    @Environment(\.dismiss) private var dismiss
    @Environment(\.pnTheme) private var t
    private static let tick: CGFloat = 92

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("day.team.a.title")).font(t.homeText(18, .semibold)).foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
            if let a = edit ?? share.access { rows(a) }
            if !note.isEmpty { Text(note).font(t.homeText(14)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true) }
            HStack(spacing: 10) {
                if let a = edit ?? share.access, a.editable, !a.candidates.isEmpty {
                    DayChipMenu(text: L("day.team.a.add"), label: L("day.team.a.add")) {
                        ForEach(a.candidates) { p in Button(p.name) { change { $0.add(p.id) } } }
                    }
                    .disabled(a.full || saving).help(a.full ? L("day.team.a.full", ["n": "\(CallSharing.Access.most)"]) : "")
                }
                Spacer(minLength: 12)
                if saving { PNSpinner(size: 16) }
                Button(L("common.cancel")) { dismiss() }.buttonStyle(DayQuietButtonStyle(height: DayChipLabel.height)).keyboardShortcut(.cancelAction)
                Button(L("common.save")) { Task { await save() } }.buttonStyle(PNSolidButtonStyle(height: DayChipLabel.height)).keyboardShortcut(.defaultAction)
                    .disabled(saving || edit.map { e in share.access.map { !e.differs(from: $0) } ?? true } ?? true)
            }
        }
        .padding(22).frame(width: 600).background(PN.C.bg)
        .task {
            await share.loadAccess()
            if ShotDemo.active, DayTeamShots.conflict { change { $0.tick("ann", .comment, true) }; await save() }
        }
    }

    private func rows(_ a: CallSharing.Access) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                Spacer(minLength: 0)
                ForEach([CallSharing.Level.open, .comment, .edit], id: \.self) { l in
                    Text(L("day.team.a." + l.wire)).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1).frame(width: Self.tick)
                }
            }
            .frame(height: 28)
            if a.isPrivate { Text(L("day.team.a.private")).font(t.homeText(14)).foregroundStyle(PN.C.text2).padding(.vertical, 8) }
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(a.people) { p in
                        let me = TeamCalendar.isMine(p.id, me: PacenoteAccount.shared.me?.userID ?? "")
                        let role = p.reason == "author" ? L("day.team.a.author") : p.reason == "lead" ? L("day.team.a.lead") : ""
                        row(p.name, me ? L("day.you") : p.name, role, p.level, help: p.locked ? L(p.reason == "author" ? "day.team.a.author.help" : "day.team.a.lead.help") : "",
                            on: { a.editable && p.editable($0) }) { l, on in change { $0.tick(p.id, l, on) } }
                    }
                    row("", L("day.team.a.rest"), "", a.team, help: L("day.team.a.rest.help"), on: { _ in a.editable && a.unknownTeam == nil }) { l, on in change { $0.tickTeam(l, on) } }
                }
            }
            .frame(maxHeight: 380).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func row(_ initials: String, _ name: String, _ role: String, _ level: CallSharing.Level, help: String, on can: @escaping (CallSharing.Level) -> Bool,
                     set: @escaping (CallSharing.Level, Bool) -> Void) -> some View {
        HStack(spacing: 0) {
            Group {
                if initials.isEmpty { Image(systemName: "person.2").font(.system(size: 12)).foregroundStyle(PN.C.text2).frame(width: 28, height: 28).background(PN.C.surface2, in: Circle()) }
                else { DayAvatar(name: initials, size: 28, ground: PN.C.surface2) }
            }
            .padding(.trailing, 10).accessibilityHidden(true)
            Text(name).font(t.homeText(14)).foregroundStyle(PN.C.text).lineLimit(1)
            if !role.isEmpty { Text(role).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1).padding(.leading, 8) }
            Spacer(minLength: 8)
            ForEach([CallSharing.Level.open, .comment, .edit], id: \.self) { l in
                Toggle("", isOn: Binding(get: { level.has(l) }, set: { set(l, $0) })).toggleStyle(.pnCheckbox).labelsHidden()
                    .disabled(saving || !can(l)).frame(width: Self.tick).accessibilityLabel(name + ", " + L("day.team.a." + l.wire))
            }
        }
        .frame(height: 44).help(help)
    }

    private func change(_ f: (inout CallSharing.Access) -> Void) {
        guard var a = edit ?? share.access else { return }
        f(&a); edit = a; note = ""
    }

    private func save() async {
        guard let e = edit, !saving else { return }
        saving = true; defer { saving = false }
        switch await share.save(e) {
        case .ok: dismiss()
        case .changed(let now): edit = now; note = L("day.team.a.changed")
        case .failed(let s): note = s
        }
    }
}

// MARK: a line of the notes

/// The comments of one item under its row, and the field for a new one.
struct DayItemThreads: View {
    @ObservedObject var share: DayCallShare
    /// "task", "decision" or "risk"
    let kind: String
    let id: String
    let threads: [CallSharing.Thread]
    @Binding var writing: Bool

    var body: some View {
        DayThreads(share: share, threads: threads)
        if writing || share.drafts[id] != nil {
            DayCommentBox(share: share, place: id, anchor: .item(kind, id), focus: writing) { writing = false; share.drafts[id] = nil }.padding(.vertical, 4)
                .onChange(of: threads) { a, b in if b.count > a.count { writing = false } }
        }
    }
}

/// A next step, a decision or a risk: its comments under it, and for an editor the change in place.
struct DaySharedRow: View {
    @ObservedObject var share: DayCallShare
    let line: TeamCalls.Line
    /// "task", "decision" or "risk"
    let kind: String
    let threads: [CallSharing.Thread]
    @State private var editing: TeamCalls.Line?
    /// What the open edit started from, to send only what was changed.
    @State private var base: TeamCalls.Line?
    @State private var note = ""
    @State private var writing = false
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    private var done: Bool { line.status == "done" || line.status == "dropped" || line.status == "closed" }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let e = editing { editor(e) } else { row }
            if !note.isEmpty { Text(note).font(t.homeText(13)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true) }
            DayItemThreads(share: share, kind: kind, id: line.id, threads: threads, writing: $writing)
        }
    }

    private var row: some View {
        let late = !done && kind == "task" && line.due.range(of: "^\\d{4}-\\d{2}-\\d{2}$", options: .regularExpression) != nil && line.due < Self.today
        let comments = share.canComment && share.info.items.contains(line.id), edits = share.canEdit(line.id)
        return HStack(alignment: .firstTextBaseline, spacing: 10) {
            if kind == "task", edits {
                Toggle("", isOn: Binding(get: { done }, set: { on in var n = line; n.status = on ? "done" : "open"; Task { await send(line, n) } }))
                    .toggleStyle(.pnCheckbox).labelsHidden().disabled(share.busy.contains(line.id)).accessibilityLabel(L("reg.markDoneA11y", ["text": line.text]))
            }
            Text(kind == "task" && !line.who.isEmpty ? L("day.step", ["who": line.who, "what": line.text]) : line.text)
                .font(t.homeText(15)).foregroundStyle(done ? PN.C.text2 : PN.C.text).strikethrough(done && kind == "task")
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
            if !line.due.isEmpty { Text(Register.dueText(line.due)).font(t.homeText(13)).foregroundStyle(late ? PN.C.recText : PN.C.text2).lineLimit(1).fixedSize() }
            if comments || edits {
                HStack(spacing: 2) {
                    if edits { icon("pencil", L("day.team.i.edit")) { base = line; editing = line; note = "" } }
                    if comments { icon("text.bubble", L("day.team.c.write")) { writing = true } }
                }
                .opacity(hover ? 1 : 0.6)
            }
        }
        .padding(.vertical, 7)
        .background(RoundedRectangle(cornerRadius: t.radiusField).fill(hover && edits ? PN.C.surface2 : .clear).padding(.horizontal, -DayNotesEdge.air))
        .onHover { hover = $0 }
        .help(kind == "task" ? "" : line.who)
    }

    private func icon(_ symbol: String, _ name: String, _ run: @escaping () -> Void) -> some View {
        Button(action: run) { Image(systemName: symbol).font(.system(size: 13)).foregroundStyle(PN.C.text2).frame(width: 24, height: 18).contentShape(Rectangle()) }
            .buttonStyle(.plain).help(name).accessibilityLabel(name)
    }

    private func editor(_ e: TeamCalls.Line) -> some View {
        func bind(_ k: WritableKeyPath<TeamCalls.Line, String>) -> Binding<String> { Binding(get: { editing?[keyPath: k] ?? "" }, set: { editing?[keyPath: k] = $0 }) }
        let busy = share.busy.contains(line.id)
        return VStack(alignment: .leading, spacing: 8) {
            TextField("", text: bind(\.text), axis: .vertical).lineLimit(1...6).dayField(onPlate: true).accessibilityLabel(L("day.team.i.text"))
            if kind == "task" {
                HStack(spacing: 8) {
                    TextField("", text: bind(\.who), prompt: Text("")).modifier(DaySetEmptyHint(text: L("day.team.i.who"), empty: e.who.isEmpty, side: .leading)).dayField(onPlate: true).accessibilityLabel(L("day.team.i.who"))
                    if let d = Self.date(e.due) {
                        DatePicker("", selection: Binding(get: { d }, set: { editing?.due = Self.day($0) }), displayedComponents: .date).datePickerStyle(.field).labelsHidden()
                            .controlSize(.large).frame(height: 40).accessibilityLabel(L("day.team.i.due"))
                        HomeIconButton(symbol: "xmark", label: L("day.team.i.noDue")) { editing?.due = "" }
                    } else {
                        HomeLink(L("day.team.i.due")) { editing?.due = Self.today }.frame(height: 40)
                    }
                }
            }
            HStack(spacing: 14) {
                HomeLink(L("common.save")) { Task { if let b = base, let n = editing { await send(b, n) } } }.disabled(busy || e.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                HomeLink(L("common.cancel"), color: PN.C.text2) { editing = nil; note = "" }
                if busy { PNSpinner(size: 14) }
            }
        }
        .padding(12).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }

    private func send(_ old: TeamCalls.Line, _ new: TeamCalls.Line) async {
        switch await share.save(old, new, task: kind == "task") {
        case .ok: editing = nil; note = ""
        case .changed(let now):
            // the item as it is now stands in the note; the typed text stays, and a second Save is the person's own decision
            guard editing != nil else { note = L("day.team.err.conflict"); break }      // a tick: the row already shows it
            base = now
            note = L("day.team.i.changed", ["text": [now.who, now.text, now.due].filter { !$0.isEmpty }.joined(separator: ", ")])
        case .failed(let s): note = s
        }
    }

    private static var posix: DateFormatter {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd"; return f
    }
    static func day(_ d: Date) -> String { posix.string(from: d) }
    static var today: String { day(ShotDemo.now) }
    static func date(_ s: String) -> Date? { posix.date(from: s) }
}

/// A plus next to a heading, for an editor; then a field for the new line.
struct DayAddItem: View {
    @ObservedObject var share: DayCallShare
    let kind: String
    @Binding var open: Bool
    @State private var text = ""
    @State private var note = ""
    @State private var busy = false
    @FocusState private var typing: Bool
    @Environment(\.pnTheme) private var t

    var body: some View {
        if open {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    TextField("", text: $text, prompt: Text("")).modifier(DaySetEmptyHint(text: L("day.team.i.new"), empty: text.isEmpty, side: .leading)).focused($typing).dayField().onSubmit(add).accessibilityLabel(L("day.team.i.new"))
                    Button(L("sheet.ui.add"), action: add).buttonStyle(PNSolidButtonStyle(height: 40)).disabled(busy || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    HomeIconButton(symbol: "xmark", label: L("common.cancel")) { open = false; text = ""; note = "" }
                }
                if !note.isEmpty { Text(note).font(t.homeText(13)).foregroundStyle(PN.C.recText) }
            }
            .onAppear { typing = true }
        }
    }

    private func add() {
        let s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty, !busy else { return }
        busy = true
        Task {
            note = await share.add(kind, s) ?? ""
            busy = false
            if note.isEmpty { text = ""; open = false }
        }
    }
}
