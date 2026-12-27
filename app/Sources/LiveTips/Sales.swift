import AppKit
import SwiftUI
import LiveTipsCore

// 0.8.7 (H, rules/sales.yaml): the sales methods for the pickers, the answer cards file and its editor.
// The rules file is the single source: the app asks the engine for the methods in the interface language.

@MainActor
final class SalesMethods: ObservableObject {
    static let shared = SalesMethods()
    struct Criterion: Identifiable, Hashable { let key: String; let name: String; let explain: String; var id: String { key } }
    /// S1: kind = general, qualification, questioning or approach (the picker's groups); judge = client or seller.
    struct Method: Identifiable, Hashable {
        let key: String; let name: String; let desc: String; let chip: Bool; let criteria: [Criterion]
        var kind = "qualification"; var kindName = ""; var judge = "client"
        var tier = "more"; var when = ""; var recommended = false      // PB-111 (SX4): the picker's main list, line, badge
        var id: String { key }
    }
    @Published var methods: [Method] = [
        Method(key: "general", name: "Essentials", desc: "", chip: false, criteria: [], kind: "general", tier: "core"),
        Method(key: "spiced", name: "SPICED", desc: "", chip: true, criteria: [], tier: "core", recommended: true),
        Method(key: "bant", name: "BANT", desc: "", chip: true, criteria: [], tier: "core"),
        Method(key: "meddic", name: "MEDDIC", desc: "", chip: true, criteria: []),
        Method(key: "meddpicc", name: "MEDDPICC", desc: "", chip: true, criteria: [], tier: "core"),
        Method(key: "gpctba", name: "GPCTBA/C&I", desc: "", chip: true, criteria: []),
        Method(key: "spin", name: "SPIN", desc: "", chip: true, criteria: [], kind: "questioning"),
        Method(key: "sandler", name: "Sandler pain funnel", desc: "", chip: true, criteria: [], kind: "questioning"),
        Method(key: "challenger", name: "Challenger", desc: "", chip: true, criteria: [], kind: "approach", judge: "seller"),
    ]
    @Published var defaultKey = SalesMethod.defaultKey
    private var loadedLang = ""

    func load() {
        let lang = SettingsWindow.model.config.uiLanguage
        guard lang != loadedLang else { return }
        loadedLang = lang
        PyTool.run("sales", ["--methods", "--lang", lang], needsAI: false) { [weak self] r in
            guard let self, let ms = r["methods"] as? [[String: Any]], !ms.isEmpty else { return }
            self.defaultKey = r["default"] as? String ?? SalesMethod.defaultKey
            self.methods = ms.map { m in
                Method(key: m["key"] as? String ?? "", name: m["name"] as? String ?? "", desc: m["desc"] as? String ?? "",
                       chip: m["chip"] as? Bool ?? false,
                       criteria: ((m["criteria"] as? [[String: Any]]) ?? []).map {
                           Criterion(key: $0["key"] as? String ?? "", name: $0["name"] as? String ?? "", explain: $0["explain"] as? String ?? "") },
                       kind: m["kind"] as? String ?? "qualification", kindName: m["kind_name"] as? String ?? "",
                       judge: m["judge"] as? String ?? "client",
                       tier: m["tier"] as? String ?? "more", when: m["when"] as? String ?? "",
                       recommended: m["recommended"] as? Bool ?? false)
            }
        }
    }

    /// PB-111 (SX4): the main list of the picker (Essentials, SPICED, BANT, MEDDPICC) and the rest under More.
    var core: [Method] { methods.filter { $0.tier == "core" } }
    var more: [Method] { methods.filter { $0.tier != "core" } }

    func name(_ key: String) -> String { methods.first { $0.key == key }?.name ?? methods.first { $0.key == defaultKey }?.name ?? key }

    /// S1: the method's own name, or its key when the engine does not know it (never another method's name).
    func label(_ key: String) -> String { methods.first { $0.key == key }?.name ?? key.uppercased() }

    /// S1: the methods grouped by kind in the order of rules/sales.yaml (General, Qualification, Questioning, Approach).
    var groups: [(kind: String, name: String, methods: [Method])] {
        var out: [(kind: String, name: String, methods: [Method])] = []
        for m in methods {
            if let i = out.firstIndex(where: { $0.kind == m.kind }) { out[i].methods.append(m) }
            else { out.append((m.kind, m.kindName.isEmpty ? L("sales.kind." + m.kind) : m.kindName, [m])) }
        }
        return out
    }
}

/// The method picker (Get ready, both layouts, and Settings > Projects). PB-111 (SX4): the four main methods, the
/// rest under More, each with its "when to use" line; SPICED carries the Recommended badge; the chosen method's line
/// sits under the picker.
struct SalesMethodPicker: View {
    @Binding var selection: String
    var showWhen = true
    @ObservedObject var sm = SalesMethods.shared
    var body: some View {
        let cur = sm.methods.first { $0.key == selection } ?? sm.methods.first { $0.key == sm.defaultKey }
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text(L("sales.method")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
                    .accessibilityHidden(true)
                AppMenu(name: L("sales.method"), arrow: true) {
                    ForEach(sm.core) { m in item(m) }
                    if !sm.more.isEmpty {
                        Divider()
                        AppSubMenu(L("sales.more")) { ForEach(sm.more) { m in item(m) } }
                    }
                } label: { Text(cur?.name ?? selection) }
                .fixedSize()
                .accessibilityLabel(L("sales.method"))
                .accessibilityValue(cur?.name ?? selection)
                if cur?.recommended == true { SalesRecommendedBadge() }
            }
            if showWhen, let w = cur?.when, !w.isEmpty {
                Text(w).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
        }
        .help(cur?.desc ?? "")
        .onAppear { sm.load(); if selection.isEmpty { selection = sm.defaultKey } }
    }

    /// One method in the menu: a tick on the chosen one, its name (with "recommended") and the "when to use" line.
    private func item(_ m: SalesMethods.Method) -> some View {
        Toggle(isOn: Binding(get: { selection == m.key }, set: { if $0 { selection = m.key } })) {
            Text(m.recommended ? L("sales.method.recommendedItem", ["m": m.name]) : m.name)
            if !m.when.isEmpty { Text(m.when) }
        }
    }
}

extension StartCallModel {
    /// PB-111: the call being recorded (its own setup, the calendar event or the same title, as Up next tells it).
    var isLiveCall: Bool {
        let ce = CallEngine.shared
        return (ce.isRunning && ce.currentCallID == id) || UpNext.shared.isLive(self)
    }

    /// PB-111 (SX4): a method picked in the Qualification header of a prepared sheet is the call's method while Sales
    /// is on (one value for prep, tips and summary); a call in Up next keeps it. Sales off or the call already
    /// running (the live tips keep the method they started with): the call does not change.
    func adoptSheetMethod(_ m: String) {
        guard SalesMethod.pickChangesCall(salesOn: salesActive, live: isLiveCall) else { return }
        salesMethod = m
        salesTouched = true
        if UpNext.shared.items.contains(where: { $0 === self }) { UpNext.shared.save(self) }
    }
}

/// PB-111 (SX4): the "Recommended" badge next to a method (SPICED, rules/sales.yaml > recommended).
struct SalesRecommendedBadge: View {
    var body: some View {
        Text(L("sales.recommended")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.readyText)
            .padding(.horizontal, 6).padding(.vertical, 1)
            .background(Capsule().fill(PN.C.ready.opacity(0.15)))
            .help(L("sales.recommended.help"))
            .accessibilityLabel(L("sales.recommended.help"))
    }
}

/// Answer cards: short ready answers to the questions clients ask (rules/sales.yaml > answer_cards). One file per
/// project, `<project>/pacenote/answer-cards.md`: "## question" then the answer. Pacenote shows the closest card
/// when a client asks something like it.
@MainActor
enum AnswerCards {
    nonisolated static func url(root: String) -> URL { URL(fileURLWithPath: root).appendingPathComponent("pacenote/answer-cards.md") }

    static let template = """
    # Answer cards

    One card per question: a heading with the question (or several ways to ask it, separated by " | "), then the short answer.

    ## How much does it cost? | What is the price?
    Pricing depends on the scope. A pilot for one team is the usual start; we send the numbers after this call.

    ## How long does it take to start?
    About two weeks from the signed order to the first working version.
    """

    nonisolated static func count(root: String) -> Int {
        guard !root.isEmpty, let t = try? String(contentsOf: url(root: root), encoding: .utf8) else { return 0 }
        return t.components(separatedBy: "\n").filter { $0.hasPrefix("## ") }.count
    }

    static func show(project: Project) {
        guard SignInGate.pass("answer cards", again: { show(project: project) }) else { return }      // PB-443
        guard !project.root.isEmpty else { return }
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { AnswerCardsEditor(root: project.root, name: project.name) }))
        w.tabbingMode = .disallowed
        w.title = L("cards.title", ["project": project.name])
        w.setContentSize(NSSize(width: 620, height: 520))
        w.isReleasedWhenClosed = false
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

struct AnswerCardsEditor: View {
    let root: String, name: String
    @State private var text = ""
    @State private var saved = true
    @State private var note = ""
    @State private var tab = "list"        // 0.8.7 (H5): the cards as a list, or the file by hand
    @State private var listID = UUID()

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            PNSegmented(selection: $tab, options: [
                ("list", L("cards.tab.list")),
                ("file", L("cards.tab.file"))
            ]).labelsHidden().fixedSize()
            .onChange(of: tab) {
                if tab == "file" { text = (try? String(contentsOf: AnswerCards.url(root: root), encoding: .utf8)) ?? AnswerCards.template; saved = FileManager.default.fileExists(atPath: AnswerCards.url(root: root).path) }
                else { listID = UUID() }
            }
            if tab == "list" { AnswerCardsList(root: root).id(listID) } else { fileEditor }
        }
        .padding(16)
    }

    @ViewBuilder private var fileEditor: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(L("cards.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            TextEditor(text: $text).font(.body.monospaced()).onChange(of: text) { saved = false }
                .scrollContentBackground(.hidden).padding(6)
                .background(RoundedRectangle(cornerRadius: PN.r(8)).fill(Color.secondary.opacity(0.06)))
            HStack {
                Text(note.isEmpty ? L("cards.count", ["n": "\(text.components(separatedBy: "\n").filter { $0.hasPrefix("## ") }.count)"]) : note)
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                Spacer()
                Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([AnswerCards.url(root: root)]) }.buttonStyle(.pnTertiary)
                Button(L("common.save")) { save() }.buttonStyle(.pnPrimary).disabled(saved).keyboardShortcut("s")
            }
        }
        .onAppear {
            text = (try? String(contentsOf: AnswerCards.url(root: root), encoding: .utf8)) ?? AnswerCards.template
            saved = FileManager.default.fileExists(atPath: AnswerCards.url(root: root).path)
        }
    }

    func save() {
        let u = AnswerCards.url(root: root)
        do {
            try FileManager.default.createDirectory(at: u.deletingLastPathComponent(), withIntermediateDirectories: true)
            try text.replacingOccurrences(of: "\u{2014}", with: "-").write(to: u, atomically: true, encoding: .utf8)
            saved = true; note = L("cards.saved"); UsageLog.log("answer_card_saved")
        } catch { note = error.localizedDescription }
    }
}

/// The (i) popover next to the method: what the method is and its criteria (rules/sales.yaml).
struct SalesMethodInfo: View {
    let key: String
    @ObservedObject var sm = SalesMethods.shared
    var body: some View {
        let m = sm.methods.first { $0.key == key } ?? sm.methods.first { $0.key == sm.defaultKey }
        VStack(alignment: .leading, spacing: 8) {
            Text(m?.name ?? "").pnSection()
            Text(m?.desc ?? "").font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            ForEach(m?.criteria ?? []) { c in
                VStack(alignment: .leading, spacing: 1) {
                    Text(c.name).font(PN.Font.body.weight(.semibold))
                    Text(c.explain).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(14).frame(width: 320)
        .onAppear { sm.load() }
    }
}

// MARK: - 0.8.7 (H6.1): the Sales section of the call page, edited like the other sections

/// <stem>.sales.json, written by the engine after a sales call; the call page edits it in place.
enum SalesFile {
    static func url(_ file: String) -> URL {
        URL(fileURLWithPath: CallLayout.sidecar((file.hasSuffix(".md") ? String(file.dropLast(3)) : file), ".sales.json"))
    }
    static func load(_ file: String) -> [String: Any]? {
        (try? Data(contentsOf: url(file))).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
    }
    @discardableResult
    static func save(_ file: String, _ d: [String: Any]) -> Bool {
        var d = d
        // the scorecard follows the edits: known criteria and a next step with a date
        let crit = (d["criteria"] as? [[String: Any]]) ?? []
        var sc = (d["scorecard"] as? [String: Any]) ?? [:]
        sc["known"] = crit.filter { ($0["state"] as? String) == "known" }.count
        sc["total"] = crit.count
        sc["next_step_with_date"] = !(((d["next_step"] as? [String: Any])?["due"] as? String) ?? "").isEmpty
        d["scorecard"] = sc
        guard let data = try? JSONSerialization.data(withJSONObject: d, options: [.prettyPrinted, .sortedKeys]),
              let s = String(data: data, encoding: .utf8) else { return false }
        return (try? s.replacingOccurrences(of: "\u{2014}", with: "-").write(to: url(file), atomically: true, encoding: .utf8)) != nil
    }
    /// unknown -> partial -> known -> unknown (a click on the state chip)
    static func nextState(_ s: String) -> String { s == "unknown" ? "partial" : s == "partial" ? "known" : "unknown" }
}

/// A criterion's state on the call page: known (green), partly (orange), unknown (grey). A click moves it on.
struct SalesStateChip: View {
    let state: String
    let next: () -> Void
    @Environment(\.pnTheme) private var t
    // 0.25 (R2, board SL): a 28 pt bordered chip in mono: known in the ready colour, partly on the not-ready plate
    var body: some View {
        let known = state == "known", partly = state == "partial"
        let fg: Color = known ? PN.C.readyText : partly ? PN.C.notreadyText : PN.C.text3
        let bd: Color = known ? PN.C.ready : partly ? PN.C.notready : PN.C.field
        let bg: Color = partly ? (t.nrBg.map { Color(pnHex: $0) } ?? .clear) : .clear
        let shape = PNRoundRect(radius: t.corner(6, .chip))
        Button(action: next) {
            Text(t.cased(L("sales.state." + (["known", "partial"].contains(state) ? state : "unknown"))))
                .font(t.homeMono(11, .semibold)).foregroundStyle(fg)
                .padding(.horizontal, 8).frame(height: 28)
                .background(bg, in: shape)
                .overlay(shape.strokeBorder(bd, lineWidth: 1.5))
                .fixedSize()
        }
        .buttonStyle(.plain)
        .help(L("sales.chip.help"))
        .accessibilityHint(L("sales.chip.help"))
    }
}

// MARK: - 0.8.7 (H5): Save as answer card, and the cards as a list in Settings > Projects

extension AnswerCards {
    /// Appends one card to <root>/pacenote/answer-cards.md (the file is created with a title when missing).
    static func add(_ card: AnswerCard, root: String) -> String? {
        guard !root.isEmpty else { return L("cards.noRoot") }
        let u = url(root: root)
        let old = (try? String(contentsOf: u, encoding: .utf8)) ?? ""
        do {
            try FileManager.default.createDirectory(at: u.deletingLastPathComponent(), withIntermediateDirectories: true)
            try AnswerCardsDoc.append(card, to: old).write(to: u, atomically: true, encoding: .utf8)
            UsageLog.log("answer_card_saved")
            return nil
        } catch { return error.localizedDescription }
    }

    static func load(root: String) -> (preamble: String, cards: [AnswerCard]) {
        AnswerCardsDoc.parse((try? String(contentsOf: url(root: root), encoding: .utf8)) ?? "")
    }

    static func write(root: String, preamble: String, cards: [AnswerCard]) -> String? {
        let u = url(root: root)
        do {
            try FileManager.default.createDirectory(at: u.deletingLastPathComponent(), withIntermediateDirectories: true)
            try AnswerCardsDoc.render(preamble: preamble.isEmpty ? "# Answer cards" : preamble, cards: cards).write(to: u, atomically: true, encoding: .utf8)
            return nil
        } catch { return error.localizedDescription }
    }
}

/// The form for one card: question or topic, the answer, tags, use when. Used by Save as answer card and the list.
struct AnswerCardForm: View {
    @State var card: AnswerCard
    let title: String
    let onSave: (AnswerCard) -> String?        // an error line, or nil when saved
    let onCancel: () -> Void
    @State private var err = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).pnSection()
            Text(L("cards.form.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            field(L("cards.form.question")) { TextField("", text: $card.title, prompt: Text(L("cards.form.questionPh"))).textFieldStyle(.roundedBorder) }
            field(L("cards.form.answer")) {
                TextEditor(text: $card.answer).font(PN.Font.body).frame(minHeight: 90)
                    .scrollContentBackground(.hidden).padding(4)
                    .background(RoundedRectangle(cornerRadius: PN.r(6)).fill(Color.secondary.opacity(0.06)))
            }
            // S1: the card's type; a competitor card is a battlecard, a price card holds a limit our side never crosses
            field(L("cards.form.type")) {
                PNSegmented(selection: Binding(get: { card.kind }, set: { card.type = $0 }),
                                options: AnswerCard.types.map { ($0, L("cards.type." + $0)) })
                    .labelsHidden()
            }
            if card.kind == "competitor" {
                field(L("cards.form.weWin")) { TextField("", text: $card.weWin, prompt: Text(L("cards.form.weWinPh"))).textFieldStyle(.roundedBorder) }
                field(L("cards.form.theyWin")) { TextField("", text: $card.theyWin, prompt: Text(L("cards.form.theyWinPh"))).textFieldStyle(.roundedBorder) }
                field(L("cards.form.trap")) { TextField("", text: $card.trap, prompt: Text(L("cards.form.trapPh"))).textFieldStyle(.roundedBorder) }
            } else if card.kind == "price" {
                field(L("cards.form.limit")) { TextField("", text: $card.limit, prompt: Text(L("cards.form.limitPh"))).textFieldStyle(.roundedBorder) }
            }
            field(L("cards.form.tags")) { TextField("", text: $card.tags, prompt: Text(L("cards.form.tagsPh"))).textFieldStyle(.roundedBorder) }
            field(L("cards.form.useWhen")) { TextField("", text: $card.useWhen, prompt: Text(L("cards.form.useWhenPh"))).textFieldStyle(.roundedBorder) }
            if !err.isEmpty { Text(err).font(PN.Font.caption).foregroundStyle(PN.C.danger) }
            HStack {
                Spacer()
                Button(L("common.cancel")) { onCancel() }.buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                Button(L("common.save")) { if let e = onSave(card) { err = e } }
                    .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                    .disabled(card.title.trimmingCharacters(in: .whitespaces).isEmpty || (card.answer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
                              (card.weWin + card.theyWin + card.trap + card.limit).trimmingCharacters(in: .whitespaces).isEmpty))
            }
        }
        .padding(18).frame(width: 460)
    }

    private func field<C: View>(_ label: String, @ViewBuilder _ c: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
            c()
        }
    }
}

/// Settings > Projects > Answer cards: the cards as a list (add, edit, delete with a confirmation). The file stays
/// hand-editable in the File tab; the list rewrites it from the cards and keeps the text above the first card.
struct AnswerCardsList: View {
    let root: String
    @State private var preamble = ""
    @State private var cards: [AnswerCard] = []
    @State private var editing: AnswerCard? = nil
    @State private var isNew = false
    @State private var deleting: AnswerCard? = nil
    @State private var note = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if cards.isEmpty {
                Text(L("cards.empty")).font(PN.Font.body).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(cards) { c in
                        HStack(alignment: .top, spacing: 8) {
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 6) {
                                    Text(c.title).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                                    if c.kind != "answer" {      // S1: battlecards and price limits are marked
                                        Text(L("cards.type." + c.kind)).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text3)
                                            .padding(.horizontal, 6).padding(.vertical, 1).background(Capsule().fill(Color.secondary.opacity(0.12)))
                                    }
                                }
                                Text(c.answer).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(2)
                                if c.kind == "competitor" && !c.weWin.isEmpty { Text(L("cards.weWinLine", ["v": c.weWin])).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1) }
                                if c.kind == "price" && !c.limit.isEmpty { Text(L("cards.limitLine", ["v": c.limit])).font(PN.Font.caption).foregroundStyle(PN.C.danger).lineLimit(1) }
                                if !c.tags.isEmpty { Text(L("cards.tags", ["tags": c.tags])).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                            }
                            Spacer()
                            Button { isNew = false; editing = c } label: { Image(systemName: "pencil") }
                                .buttonStyle(.borderless).help(L("callEdit.edit")).accessibilityLabel(L("callEdit.edit"))
                            Button { deleting = c } label: { Image(systemName: "trash") }
                                .buttonStyle(.borderless).help(L("callEdit.delete")).accessibilityLabel(L("callEdit.delete"))
                        }
                        .padding(8)
                        .background(RoundedRectangle(cornerRadius: PN.r(8)).fill(Color.secondary.opacity(0.06)))
                    }
                }
            }
            HStack {
                Text(note.isEmpty ? L("cards.count", ["n": "\(cards.count)"]) : note).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                Spacer()
                Button { isNew = true; editing = AnswerCard(title: "", answer: "") } label: { Label(L("cards.add"), systemImage: "plus") }
                    .buttonStyle(.pnSecondary)
            }
        }
        .onAppear { reload() }
        .sheet(item: $editing) { c in
            AnswerCardForm(card: c, title: isNew ? L("cards.add") : L("cards.edit"), onSave: { save($0, new: isNew) }, onCancel: { editing = nil })
        }
        .confirmationDialog(L("cards.delete.title", ["title": deleting?.title ?? ""]), isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
            Button(L("callEdit.delete"), role: .destructive) {
                if let d = deleting { var l = cards; l.removeAll { $0.id == d.id }; if let e = AnswerCards.write(root: root, preamble: preamble, cards: l) { note = e } else { cards = l; note = L("cards.saved") } }
                deleting = nil
            }
            Button(L("common.cancel"), role: .cancel) { deleting = nil }
        } message: { Text(L("cards.delete.body")) }
    }

    func reload() { let d = AnswerCards.load(root: root); preamble = d.preamble; cards = d.cards }

    private func save(_ c: AnswerCard, new: Bool) -> String? {
        var l = cards
        if new { l.append(c) } else if let i = l.firstIndex(where: { $0.id == c.id }) { l[i] = c }
        if let e = AnswerCards.write(root: root, preamble: preamble, cards: l) { return e }
        cards = l; editing = nil; note = L("cards.saved")
        if new { UsageLog.log("answer_card_saved") }
        return nil
    }
}
