import AppKit
import Foundation
import SwiftUI
import LiveTipsCore

/// Pacenote 0.8.7 (E): the call page is edited row by row. A saved edit appends a new call picture ("situation") or
/// agenda line to the call's tips file, so the file keeps its history and every reader takes the last line; register
/// items change through the ops edit, drop and add. When the call has a Notion page, the changed sections are
/// rewritten on it 2 s after the last change (CallPageSync, notion_sections).
enum CallPageEdit {
    /// The tips file that holds the call picture: the app's <file>.tips.jsonl or the skill's <stem>.tips.jsonl.
    static func tipsFile(_ file: String) -> String {
        let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        return [CallLayout.sidecar(file, ".tips.jsonl"), CallLayout.sidecar(stem, ".tips.jsonl")].first { FileManager.default.fileExists(atPath: $0) } ?? CallLayout.sidecar(file, ".tips.jsonl")
    }

    static func lastSituation(_ path: String) -> [String: Any] {
        guard let s = try? String(contentsOfFile: path, encoding: .utf8) else { return [:] }
        for ln in s.split(separator: "\n").reversed() where ln.contains("situation") {
            if let o = (try? JSONSerialization.jsonObject(with: Data(ln.utf8))) as? [String: Any], (o["kind"] as? String) == "situation" { return o }
        }
        return [:]
    }

    /// Writes the edited lists as a new call picture line. Lines are trimmed, empty ones dropped, long dashes replaced.
    /// 0.12.2 (L1): `lists` names the lists the PM changed ("decisions", "open", "risks"); CallLists takes only those
    /// from this line, so editing risks does not freeze the decisions the notes bring later.
    /// Theme pass stage 2: `owners` (same order as `decisions`) is who made each decision; nil keeps the owner a
    /// decision with the same text has now (CallLists), so editing one decision or another list keeps the names.
    @discardableResult
    static func save(file: String, decisions: [String], open: [String], risks: [String], lists: [String]? = nil,
                     owners: [String]? = nil) -> Bool {
        let clean: ([String]) -> [String] = { $0.map { $0.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty } }
        let path = tipsFile(file)
        var o = lastSituation(path)
        o["kind"] = "situation"
        var known: [String: String] = [:]
        if owners == nil {
            for i in CallLists.read(transcript: file).decisionItems where !i.by.isEmpty { known[i.text.lowercased()] = i.by }
        }
        var decs: [String] = [], by: [String] = []
        for (k, d) in decisions.enumerated() {
            let t = d.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty else { continue }
            decs.append(t)
            by.append(owners.map { k < $0.count ? $0[k].trimmingCharacters(in: .whitespaces) : "" } ?? known[t.lowercased()] ?? "")
        }
        o["decisions"] = decs
        if by.contains(where: { !$0.isEmpty }) { o["decision_owners"] = by } else { o.removeValue(forKey: "decision_owners") }
        let kept = OpenAsks.kept((o["asks"] as? [[String: Any]]) ?? [])     // PB-104: unheard asks stay unheard
        o["asks"] = kept + clean(open).map { ["what": $0, "type": "question"] }
        o["risks"] = clean(risks).map { ["what": $0] }
        o["edited"] = ISO8601DateFormatter().string(from: Date())
        o["source"] = "call_page"
        if let lists { o["lists"] = lists } else { o.removeValue(forKey: "lists") }
        return appendLine(path, o)
    }

    /// 0.8.7 (E3): the PM changed the agenda on the call page: a new agenda line (the same shape as the call window's),
    /// so StartCallModel.agenda and the wrap-up read the last one. States: done (discussed), now (raised), todo.
    @discardableResult
    static func saveAgenda(file: String, items: [(text: String, state: String)]) -> Bool {
        let rows: [[String: Any]] = items.compactMap { it in
            let t = it.text.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty else { return nil }
            return ["text": t, "state": it.state, "done": it.state == "done", "cur": it.state == "now"]
        }
        return appendLine(tipsFile(file), ["kind": "agenda", "final": true, "items": rows, "source": "call_page",
                                           "edited": ISO8601DateFormatter().string(from: Date())])
    }

    /// The next agenda state on a click: not raised, raised, discussed, skipped (not relevant), then not raised again.
    static func nextAgendaState(_ s: String) -> String { s == "todo" ? "now" : (s == "now" || s == "raised") ? "done" : s == "done" ? "skip" : "todo" }   // 0.9.7: raised

    static func appendLine(_ path: String, _ o: [String: Any]) -> Bool {
        guard JSONSerialization.isValidJSONObject(o), let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return false }
        let fm = FileManager.default
        if !fm.fileExists(atPath: path) { fm.createFile(atPath: path, contents: nil) }
        guard let h = FileHandle(forWritingAtPath: path) else { return false }
        h.seekToEndOfFile(); h.write(d); h.write(Data([0x0A])); try? h.close()
        return true
    }

    /// The sections JSON for notion_sections (ids, the script finds the page's own headings).
    static func sectionsJSON(_ obj: [String: [String]]) -> String {
        let d = (try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])) ?? Data("{}".utf8)
        return String(data: d, encoding: .utf8) ?? "{}"
    }

    /// 0.8.7 (E5): the current lines of the edited sections, as the wrap-up wrote them (agenda "Item: discussed",
    /// action items "Who: what (due)"). Section ids: decisions, open, risks, actions, agenda.
    /// The call's action items as the Notion page writes them ("Who: what (due)"), from the register in memory (PB-164
    /// fix round 8: no file read, so a Notion run starts without one on the main thread).
    @MainActor
    static func actionLines(file: String) -> [String] {
        let folder = CallLayout.liveFolder(of: file)
        let me = PyTool.meLabel
        return Register.shared.items(in: folder)
            .filter { CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(file) && $0.status != "dropped" }
            .map { ($0.mine ? me : $0.owner) + ": " + $0.text + ($0.due.isEmpty ? "" : " (" + Register.dueText($0.due) + ")") }
    }

    static func sections(file: String, ids: Set<String>, actions: [String], agendaLabels: [String: String]) -> [String: [String]] {
        let o = CallOutcome.read(transcript: file) ?? CallOutcome()
        var out: [String: [String]] = [:]
        for id in ids {
            switch id {
            case "decisions": out[id] = o.decisions
            case "sales": out[id] = []          // 0.8.7 (H6.1): notion_sections reads <stem>.sales.json (--call-md)
            case "open": out[id] = o.openQuestions
            case "risks": out[id] = o.risks
            case "agenda":
                out[id] = StartCallModel.agenda(transcript: file).map { a in
                    a.text + ": " + (agendaLabels[a.state] ?? agendaLabels["todo"] ?? "")
                }
            case "onYou", "onThem", "actions": out["actions"] = actions
            default: break
            }
        }
        return out
    }
}

// MARK: - Notion sync of the call page (E5)

/// 0.8.7 (E5): edits on the call page go to the call's existing Notion page 2 s after the last change. Only the
/// sections changed since the last good sync are rewritten; a failed sync keeps them for Retry. One per call file, so
/// leaving the page does not drop a pending sync.
@MainActor
final class CallPageSync: ObservableObject {
    private static var all: [String: CallPageSync] = [:]
    static func of(_ file: String) -> CallPageSync {
        if let s = all[file] { return s }
        let s = CallPageSync(file: file); all[file] = s; return s
    }

    let file: String
    enum State: Equatable { case idle, pending, syncing, ok, failed(String) }
    @Published var state: State = .idle
    @Published var at: Date?
    @Published var appended: [String] = []
    private var dirty = Set<String>()
    private var work: DispatchWorkItem?
    private var inFlight = false     // 0.8.7.1: one sync per page at a time; two at once wrote the bullets twice

    init(file: String) { self.file = file }

    var notionURL: String? {
        guard SettingsWindow.model.notionConnected,
              let u = CallHistory.shared.records.first(where: { $0.file == file })?.notionURL, !u.isEmpty else { return nil }
        return u
    }

    /// A section changed: (re)start the 2 s timer.
    func changed(_ section: String) {
        guard notionURL != nil else { return }
        dirty.insert(section)
        state = .pending
        work?.cancel()
        let w = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.run() } }
        work = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: w)
    }

    /// PB-6 T4a: a gate check of this page is out (one at a time; a run asked meanwhile is covered by it).
    private var gating = false

    /// PB-6 T4a: `pass` comes only from NotionWriteGate; without it the sync asks the gate first and runs again with it.
    func run(pass: NotionGatePass? = nil) {
        work?.cancel(); work = nil
        guard let url = notionURL else { state = .idle; return }
        guard !dirty.isEmpty else { return }
        if inFlight { state = .pending; return }      // 0.8.7.1: the running sync starts the next one when it ends
        guard let pass, pass.covers(file) else {
            if gating { return }
            gating = true
            NotionWriteGate.auto(file: file, what: "page edit sync") { [weak self] p, _ in
                guard let self else { return }
                self.gating = false
                // a call deleted from Notion gets no edits; they stay here and the line shows nothing
                if let p { self.run(pass: p) } else { self.state = .idle }
            }
            return
        }
        let ids = dirty
        dirty = []
        inFlight = true
        state = .syncing
        let file = file, lang = L10n.lang
        let actions = ids.isDisjoint(with: ["onYou", "onThem", "actions"]) ? [] : CallPageEdit.actionLines(file: file)
        let raised = L("call.page.raised")
        let agendaLabels = ["done": L("call.page.discussed"), "now": raised, "raised": raised, "todo": L("call.page.notRaised")]
        BackgroundIO.saveQueue.async { [weak self] in
            let payload = CallPageEdit.sectionsJSON(CallPageEdit.sections(file: file, ids: ids, actions: actions, agendaLabels: agendaLabels))
            DispatchQueue.main.async { [weak self] in
                PyTool.run("notion_sections", ["--page", url, "--sections", payload,
                                               "--todo", "actions", "--lang", lang, "--call-md", file], notion: true) { [weak self] r in
                    guard let self else { return }
                    self.inFlight = false
                    if (r["ok"] as? Bool) == true {
                        self.at = Date()
                        let added = (r["appended"] as? [String]) ?? []
                        if !added.isEmpty { self.appended = added }
                        self.state = self.dirty.isEmpty ? .ok : .pending
                        if !self.dirty.isEmpty { self.run() }      // 0.8.7.1: edits made while it was syncing
                    } else {
                        self.dirty.formUnion(ids)
                        self.state = .failed(Self.reason((r["error"] as? String) ?? L("py.failed")))
                    }
                }
            }
        }
    }
}

extension CallPageSync {
    /// 0.8.7.1: Notion's raw error (an URL and a JSON body) said in words for the two common cases.
    static func reason(_ e: String) -> String {
        if e.contains("object_not_found") || e.contains("-> 404") { return L("callEdit.err.noAccess") }
        if e.contains("unauthorized") || e.contains("-> 401") { return L("callEdit.err.token") }
        return e
    }
}

/// The status line under the call title: "Synced to Notion · 5 s ago" or "Not synced: <reason> · Retry". No line
/// when the call has no Notion page or Notion is not connected.
struct CallPageSyncLine: View {
    @ObservedObject var sync: CallPageSync

    // 0.25 (R2, board SL): the Notion status line under the call's title (synced and when, syncing, the error and Retry)
    var body: some View {
        if let url = sync.notionURL {
            TimelineView(.periodic(from: .now, by: 5)) { ctx in
                let (kind, value, err): (HomeTag, String, Bool) = {
                    switch sync.state {
                    case .pending, .syncing: return (.answer, L("callEdit.syncing"), false)
                    case .ok: return (.ready, L("callEdit.syncedAgo", ["ago": Self.ago(sync.at, ShotDemo.active ? ShotDemo.now : ctx.date)]), false)
                    case .failed(let e): return (.notReady, L("callEdit.notSynced", ["err": e]), true)
                    case .idle: return (.ready, L("callEdit.inNotion"), false)
                    }
                }()
                PageStatusLine(key: "Notion", kind: kind, value: value,
                               sub: sync.appended.isEmpty ? "" : L("callEdit.appended", ["list": sync.appended.joined(separator: ", ")])) {
                    if case .syncing = sync.state { PNSpinner(size: 14) }
                    if let u = URL(string: url) { PageLineLink(L("callEdit.openPage")) { NSWorkspace.shared.open(u) } }
                    if err { Button(L("callEdit.retry")) { sync.run() }.buttonStyle(.pnRow) }
                }
            }
        }
    }

    static func ago(_ d: Date?, _ now: Date) -> String {
        guard let d else { return "" }
        let s = max(0, Int(now.timeIntervalSince(d)))
        if s < 60 { return L("callEdit.agoS", ["n": "\(max(1, s / 5 * 5))"]) }
        let f = RelativeDateTimeFormatter()
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.unitsStyle = .abbreviated
        return f.localizedString(for: d, relativeTo: now)
    }
}

// MARK: - Rows (E1, E2)

/// One action of a row's menu or of its hover icons. `prompt` opens a small field (owner, due date) instead of running.
struct PageRowAction: Identifiable {
    enum Prompt { case text(title: String, value: String, placeholder: String), date(value: String) }
    let id = UUID()
    var title: String
    var icon = ""
    var enabled = true
    var note = ""              // shown greyed under a disabled item (why it is off)
    var destructive = false
    var divider = false
    var prompt: Prompt? = nil
    var run: (String) -> Void = { _ in }

    static var separator: PageRowAction { PageRowAction(title: "", divider: true) }
}

/// 0.8.7 (E1): a row of the call page. Double-click, or Return on the selected row, opens a field; Return saves, Esc
/// cancels. On hover: pencil (Edit), doc.on.doc (Copy text), ellipsis (the row's menu, also on right-click).
struct EditableRow<Leading: View, Trailing: View>: View {
    let text: String
    var sub: String = ""
    var subColor: Color = PN.C.text3
    var subTail = ""        // 0.8.7 (J4): when set, only this part (the due date) takes subColor; sub stays grey
    var done = false
    var copy: String? = nil
    var hoverActions: [PageRowAction] = []
    var menu: [PageRowAction] = []
    /// 0.25 (R2 tail, board CT): a bordered button shown while the pointer is on the row ("Add to Tracker").
    var hoverButton: PageRowAction? = nil
    let onSave: (String) -> Void
    @ViewBuilder var leading: () -> Leading
    @ViewBuilder var trailing: () -> Trailing

    @State private var editing = false
    @State private var draft = ""
    @State private var hover = false
    @State private var prompt: PageRowAction?
    @State private var promptValue = ""
    @State private var promptDate = Date()
    @FocusState private var rowFocus: Bool
    @FocusState private var fieldFocus: Bool
    @Environment(\.pageFlat) private var flat       // 0.25 (R2): a row of a flat section (boards CT, SL)
    @Environment(\.pageDay) private var day         // Daybook: the row is a plate, its actions stand over its end
    @Environment(\.pnTheme) private var t

    var body: some View {
        HStack(alignment: flat ? .firstTextBaseline : .top, spacing: flat ? 10 : 8) {
            leading()
            if editing {
                TextField("", text: $draft, axis: .vertical)
                    .textFieldStyle(.roundedBorder).lineLimit(1...6).font(PN.Font.body)
                    .focused($fieldFocus)
                    .onSubmit { commit() }
                    .onExitCommand { cancel() }
                    .accessibilityLabel(L("callEdit.edit"))
            } else {
                VStack(alignment: .leading, spacing: 2) {
                    Text(text).font(day != nil ? t.homeText(14) : flat ? t.homeText(16) : PN.Font.body).foregroundStyle(done ? PN.C.text3 : PN.C.text).strikethrough(done)
                        .fixedSize(horizontal: false, vertical: true)
                    if !sub.isEmpty || !subTail.isEmpty {
                        (subTail.isEmpty ? Text(sub).foregroundColor(subColor)
                         : Text(sub).foregroundColor(PN.C.text3) + Text((sub.isEmpty ? "" : " · ") + subTail).foregroundColor(subColor))
                            .font(flat ? t.homeText(13) : PN.Font.caption)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
                .onTapGesture(count: 2) { begin() }
                .simultaneousGesture(TapGesture().onEnded { rowFocus = true })
                .overlay(alignment: .trailing) {
                    if day != nil, hover || rowFocus { HStack(spacing: 6) { actions }.padding(4).background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusButton)) }
                }
                if day == nil { actions }
                trailing()
            }
        }
        .padding(.vertical, day != nil ? 10 : flat ? 9 : 3).padding(.horizontal, day != nil ? 14 : flat ? 8 : 6)
        .background(day == nil ? nil : RoundedRectangle(cornerRadius: t.radiusField).fill(rowFocus && !editing ? PN.C.accent.opacity(0.16) : hover ? PN.C.surface2 : .clear))      // a plain row: only the field under the list is a plate
        .background(day != nil ? nil : PNRoundRect(radius: t.corner(PN.Radius.s, .field))
            .fill(rowFocus && !editing ? PN.C.accent.opacity(0.10) : (hover ? PN.C.surface2.opacity(flat ? 1 : 0.6) : Color.clear)))
        .overlay(alignment: .top) { if flat && day == nil { Rectangle().fill(PN.C.rule).frame(height: 1) } }
        .padding(.horizontal, flat && day == nil ? -8 : 0).padding(.bottom, day == nil ? 0 : 2)
        .focusable(!editing)
        .focused($rowFocus)
        .focusEffectDisabled()
        .onKeyPress(.return) { guard !editing else { return .ignored }; begin(); return .handled }
        .onHover { hover = $0 }
        .contextMenu { menuContent }
        .popover(isPresented: Binding(get: { prompt != nil }, set: { if !$0 { prompt = nil } }), arrowEdge: .bottom) { promptView }
    }

    @ViewBuilder private var actions: some View {
        HStack(spacing: 2) {
            ForEach(hoverActions) { a in icon(a) }
            icon(PageRowAction(title: L("callEdit.edit"), icon: "pencil", run: { _ in begin() }))
            if let c = copy { icon(PageRowAction(title: L("callEdit.copyText"), icon: "doc.on.doc", run: { _ in Self.copyText(c) })) }
            AppMenu(name: L("callEdit.more")) { menuContent } label: { Image(systemName: "ellipsis") }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .help(L("callEdit.more")).accessibilityLabel(L("callEdit.more"))
        }
        .foregroundStyle(PN.C.text3)
        .opacity(hover || rowFocus ? 1 : 0)
        if let hb = hoverButton {
            Button(hb.title) { trigger(hb) }.buttonStyle(.pnRow).disabled(!hb.enabled)
                .help(hb.enabled ? hb.title : (hb.note.isEmpty ? hb.title : hb.note))
                .opacity(hover || rowFocus ? 1 : 0).fixedSize()
        }
    }

    @ViewBuilder private func icon(_ a: PageRowAction) -> some View {
        Button { trigger(a) } label: { Image(systemName: a.icon).frame(width: 20, height: 18) }
            .buttonStyle(.borderless).disabled(!a.enabled)
            .help(a.enabled ? a.title : (a.note.isEmpty ? a.title : a.note)).accessibilityLabel(a.title)
    }

    @ViewBuilder private var menuContent: some View {
        Button(L("callEdit.edit")) { begin() }
        if let c = copy { Button(L("callEdit.copyText")) { Self.copyText(c) } }
        ForEach(menu) { a in
            if a.divider { Divider() } else {
                Button(role: a.destructive ? .destructive : nil) { trigger(a) } label: { Text(a.title) }.disabled(!a.enabled)
                if !a.enabled && !a.note.isEmpty { Text(a.note) }
            }
        }
    }

    @ViewBuilder private var promptView: some View {
        if let a = prompt {
            VStack(alignment: .leading, spacing: 10) {
                Text(a.title).pnSection()
                switch a.prompt {
                case .date?:
                    DatePicker("", selection: $promptDate, displayedComponents: .date).datePickerStyle(.graphical).labelsHidden()
                case .text(_, _, let ph)?:
                    TextField("", text: $promptValue, prompt: Text(ph)).textFieldStyle(.roundedBorder).frame(width: 240)
                        .onSubmit { finishPrompt(a) }
                case nil: EmptyView()
                }
                HStack {
                    if case .date(let v)? = a.prompt, !v.isEmpty {
                        Button(L("callEdit.clearDue")) { a.run(""); prompt = nil }.buttonStyle(.pnTertiary)
                    }
                    Spacer()
                    Button(L("common.cancel")) { prompt = nil }.buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                    Button(L("common.save")) { finishPrompt(a) }.buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                }
            }
            .padding(14)
        }
    }

    private func trigger(_ a: PageRowAction) {
        guard a.enabled else { return }
        switch a.prompt {
        case .text(_, let v, _)?: promptValue = v; prompt = a
        case .date(let v)?: promptDate = Self.isoDay.date(from: v) ?? Date(); prompt = a
        case nil: a.run("")
        }
    }

    private func finishPrompt(_ a: PageRowAction) {
        if case .date? = a.prompt { a.run(Self.isoDay.string(from: promptDate)) } else { a.run(promptValue.trimmingCharacters(in: .whitespaces)) }
        prompt = nil
    }

    private func begin() { draft = text; editing = true; DispatchQueue.main.async { fieldFocus = true } }
    private func cancel() { editing = false; rowFocus = true }
    private func commit() {
        let t = draft.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines)
        editing = false
        rowFocus = true
        if !t.isEmpty && t != text { onSave(t) }
    }

    static var isoDay: DateFormatter {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd"; return f
    }

    static func copyText(_ s: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
    }
}

extension EditableRow where Trailing == EmptyView {
    init(text: String, sub: String = "", subColor: Color = PN.C.text3, subTail: String = "", done: Bool = false, copy: String? = nil,
         hoverActions: [PageRowAction] = [], menu: [PageRowAction] = [], onSave: @escaping (String) -> Void,
         @ViewBuilder leading: @escaping () -> Leading) {
        self.init(text: text, sub: sub, subColor: subColor, subTail: subTail, done: done, copy: copy, hoverActions: hoverActions, menu: menu,
                  onSave: onSave, leading: leading, trailing: { EmptyView() })
    }
}

/// S1: a row with no leading label (the Sales blocks of the call page).
extension EditableRow where Leading == EmptyView, Trailing == EmptyView {
    init(text: String, sub: String = "", subColor: Color = PN.C.text3, copy: String? = nil, menu: [PageRowAction] = [],
         onSave: @escaping (String) -> Void) {
        self.init(text: text, sub: sub, subColor: subColor, subTail: "", done: false, copy: copy, hoverActions: [], menu: menu,
                  onSave: onSave, leading: { EmptyView() }, trailing: { EmptyView() })
    }
}

/// "+ Add" at the bottom of a section: a field opens; Return adds, Esc closes.
struct AddRowField: View {
    var placeholder = ""
    let onAdd: (String) -> Void
    @State private var open = false
    @State private var text = ""
    @FocusState private var focus: Bool
    @Environment(\.pageFlat) private var flat

    var body: some View {
        if flat {
            // 0.25 (R2, boards CT, SL): always there, a dashed field under the rows; Return adds the line
            PageAddField(placeholder: placeholder.isEmpty ? L("page.add.ph") : placeholder, text: $text) {
                let t = text.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines)
                if !t.isEmpty { onAdd(t) }
                text = ""
            }
            .pageRow(10)
        } else if open {
            TextField("", text: $text, prompt: Text(placeholder), axis: .vertical)
                .textFieldStyle(.roundedBorder).lineLimit(1...4).font(PN.Font.body)
                .focused($focus)
                .onSubmit {
                    let t = text.replacingOccurrences(of: "\u{2014}", with: "-").trimmingCharacters(in: .whitespacesAndNewlines)
                    if !t.isEmpty { onAdd(t) }
                    text = ""; open = false
                }
                .onExitCommand { text = ""; open = false }
                .padding(.horizontal, 6)
        } else {
            Button { open = true; DispatchQueue.main.async { focus = true } } label: { Label(L("callEdit.add"), systemImage: "plus") }
                .buttonStyle(.pnTertiary)
        }
    }
}
