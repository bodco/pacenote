// The Tasks screen in the style Daybook: tasks by the day they are due, decisions and risks one click away. A row is the
// tick, the project's colour and the text; the call it came from, who owes it and the day stand quietly on the right.
// Every filter is in one menu; where the list is kept, Refresh and Notion are in the menu with three dots.
// TrackerScreen keeps the data, the filters and the actions, as for the other layouts.

import SwiftUI
import LiveTipsCore

/// The white card a list screen of Daybook stands on.
struct DaySheet<Content: View>: View {
    var width: Binding<CGFloat>? = nil
    @ViewBuilder let content: () -> Content
    @Environment(\.pnTheme) private var t
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2, content: content).padding(20).frame(maxWidth: .infinity, alignment: .leading)
                .background(GeometryReader { g in
                    Color.clear.onAppear { width?.wrappedValue = g.size.width }.onChange(of: g.size.width) { _, w in width?.wrappedValue = w }
                })
        }
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        .background(PN.C.surface2)
    }
}

/// The heading of a group of rows.
struct DayGroupHead: View {
    let text: String
    var help = ""
    @Environment(\.pnTheme) private var t
    var body: some View {
        Text(text).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).padding(.horizontal, 14).padding(.top, 16).padding(.bottom, 4)
            .help(help).accessibilityAddTraits(.isHeader)
    }
}

/// The controls on top of a list screen: all of one height.
enum DayBar { static let height: CGFloat = 44 }

/// A menu of the top row: what is chosen and an arrow, or a sign alone.
struct DayBarMenu<Items: View>: View {
    var text = ""
    var symbol = ""
    let label: String
    @ViewBuilder let items: () -> Items
    @Environment(\.pnTheme) private var t
    var body: some View {
        Menu { items() } label: {
            HStack(spacing: 7) {
                if symbol.isEmpty {
                    Text(text).font(t.homeText(15)).foregroundStyle(PN.C.text).lineLimit(1).truncationMode(.tail).frame(maxWidth: 240).fixedSize(horizontal: true, vertical: false)
                    Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3)
                } else {
                    Image(systemName: symbol).font(.system(size: 15, weight: .semibold)).foregroundStyle(PN.C.text2)
                }
            }
            .padding(.horizontal, symbol.isEmpty ? 14 : 0).frame(width: symbol.isEmpty ? nil : DayBar.height, height: DayBar.height)
            .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
        .help(label).accessibilityLabel(text.isEmpty ? label : label + ": " + text)
    }
}

/// Two or three views of one screen, side by side; the chosen one stands on white.
struct DaySegments: View {
    let parts: [(key: String, title: String, count: Int?)]
    @Binding var selection: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(spacing: 2) {
            ForEach(parts, id: \.key) { p in
                let on = selection == p.key
                Button { selection = p.key } label: {
                    Text(p.title).font(t.homeText(15, on ? .semibold : .regular)).foregroundStyle(on ? PN.C.text : PN.C.text2).lineLimit(1).fixedSize()
                        .padding(.horizontal, 14).frame(height: DayBar.height - 8)
                        .background(on ? PN.C.bg : .clear, in: RoundedRectangle(cornerRadius: t.radiusField - 2)).contentShape(Rectangle())
                }
                .buttonStyle(.plain).help(p.count.map { p.title + ": \($0)" } ?? p.title)
                .accessibilityAddTraits(on ? [.isButton, .isSelected] : [.isButton])
            }
        }
        .padding(4).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }
}

/// A search field: the glass in front, a quiet hint, a cross when there is something to clear. As in Settings.
struct DaySearch: View {
    @Binding var text: String
    let hint: String
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").font(.system(size: 13, weight: .medium)).foregroundStyle(PN.C.text2).accessibilityHidden(true)
            TextField("", text: $text, prompt: Text("")).labelsHidden().textFieldStyle(.plain)
                .modifier(DaySetEmptyHint(text: hint, empty: text.isEmpty, side: .leading)).accessibilityLabel(hint)
            if !text.isEmpty {
                Button { text = "" } label: { Image(systemName: "xmark.circle.fill").font(.system(size: 13)).foregroundStyle(PN.C.text2).contentShape(Rectangle()) }
                    .buttonStyle(.plain).help(L("past.clear")).accessibilityLabel(L("past.clear"))
            }
        }
        .font(t.homeText(15)).foregroundStyle(PN.C.text).padding(.horizontal, 13).frame(maxWidth: .infinity).frame(height: DayBar.height)
        .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }
}

/// The way back on a screen that was opened from another one.
struct DayBack: View {
    @ObservedObject private var nav = HomeNav.shared
    @Environment(\.pnTheme) private var t
    var body: some View {
        Button { nav.back() } label: {
            Image(systemName: "chevron.left").font(.system(size: 15, weight: .semibold)).foregroundStyle(PN.C.text2)
                .frame(width: DayBar.height, height: DayBar.height)
                .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).keyboardShortcut("[", modifiers: .command)
        .help(nav.backTitle(at: max(0, nav.path.count - 1))).accessibilityLabel(L("nav.back.help"))
    }
}

extension TrackerScreen {
    /// The stamp and the groups are read here, so that every change of the screen's own state reaches the list.
    var dayBody: some View {
        DayTasks(screen: self, groups: dayGroups, stamp: [tab, find, owner, status, project, ws, call, newText, newProject, newOpen ? "new" : ""])
    }

    var dayFiltered: Bool { !ws.isEmpty || !project.isEmpty || !call.isEmpty }
    func dayClear() { ws = ""; project = ""; call = "" }

    /// What the one filter shows now, in words.
    var dayFilterName: String {
        var out: [String] = []
        if tab == "tasks" { out.append(L(owner == "me" ? "day.tasks.mine" : owner == "others" ? "day.tasks.others" : "day.tasks.all")) }
        if status != "open" { out.append(L(status == "done" ? "page.tasks.done" : "day.tasks.anyState")) }
        if !project.isEmpty { out.append(project) } else if !ws.isEmpty { out.append(ws) } else if tab != "tasks" { out.append(L("proj.filter.all")) }
        if !call.isEmpty { out.append(call) }
        return out.joined(separator: ", ")
    }

    /// Owner, state, project, call and workspace in one menu; the chosen value has the tick.
    @ViewBuilder var dayFilterItems: some View {
        let rows = allItems
        let projects = Array(Set(rows.map(\.project).filter { !$0.isEmpty })).sorted()
        let wss = Array(Set(rows.flatMap { $0.workspace.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) } }.filter { !$0.isEmpty })).sorted()
        let calls = Array(Set(rows.map(\.callTitle).filter { !$0.isEmpty })).sorted()
        if tab == "tasks" {
            Picker(L("tracker.f.owner"), selection: $owner) {
                Text(L("day.tasks.mine")).tag("me"); Text(L("day.tasks.others")).tag("others"); Text(L("day.tasks.all")).tag("anyone")
            }
            .pickerStyle(.inline).labelsHidden()
        }
        Picker(L("tracker.f.status"), selection: $status) {
            Text(L("tracker.open")).tag("open"); Text(L("page.tasks.done")).tag("done"); Text(L("tracker.all")).tag("all")
        }
        .pickerStyle(.inline).labelsHidden()
        Divider()
        choice(L("call.project"), projects, $project)
        choice(L("tracker.f.call"), calls, $call)
        if wss.count > 1 || !ws.isEmpty { choice(L("tracker.f.workspace"), wss, $ws) }
    }

    @ViewBuilder private func choice(_ name: String, _ values: [String], _ on: Binding<String>) -> some View {
        if !values.isEmpty {
            Picker(name, selection: on) { Text(L("tracker.all")).tag(""); ForEach(values, id: \.self) { Text($0).tag($0) } }.pickerStyle(.menu)
        }
    }

    /// The groups of the open view: tasks by the day they are due, decisions and risks as on the other layouts.
    var dayGroups: [(title: String, rows: [TrackerItem], due: DayDue?)] {
        guard tab == "tasks" else {
            return groups.filter { !$0.rows.isEmpty }.map { g in
                let rows = tab == "risks" ? g.rows.sorted { (Self.weight($0), $0.title) < (Self.weight($1), $1.title) }
                    : g.rows.sorted { ($0.date, $1.title) > ($1.date, $0.title) }
                return (g.title, rows, nil)
            }
        }
        let by = Dictionary(grouping: list(.task)) { DayDue.of($0.dueDate, done: $0.done, now: ShotDemo.now) }
        return DayDue.allCases.compactMap { d in by[d].map { (L("day.tasks.g." + d.rawValue), sorted($0), d) } }
    }

    static func weight(_ r: TrackerItem) -> Int {
        let s = r.impact.lowercased()
        return s.hasPrefix("crit") || s.hasPrefix("крит") ? 0 : s.hasPrefix("high") || s.hasPrefix("висок") ? 1 : s.hasPrefix("med") || s.hasPrefix("серед") ? 2 : s.isEmpty ? 4 : 3
    }

    /// Opens a row where it lives: its page in Notion or HubSpot, else its call.
    func dayOpen(_ r: TrackerItem) {
        if !r.url.isEmpty, let u = URL(string: r.url) { NSWorkspace.shared.open(u) } else if !r.callFile.isEmpty { CallPageWindow.show(file: r.callFile) }
    }
}

private struct DayTasks: View {
    let screen: TrackerScreen
    let groups: [(title: String, rows: [TrackerItem], due: DayDue?)]
    let stamp: [String]
    @State private var width: CGFloat = 1100
    @ObservedObject private var m = DayModel.shared
    @ObservedObject private var org = OrgRegisterStore.shared
    @ObservedObject private var acct = PacenoteAccount.shared
    @Environment(\.pnTheme) private var t
    private var wide: Bool { width >= 860 }
    private var canAdd: Bool { screen.tab == "tasks" || screen.notionOn }

    var body: some View {
        DaySheet(width: $width) {
            Group {
                if wide { HStack(spacing: 10) { segments; search; filter; more; add } }
                else { VStack(spacing: 10) { HStack(spacing: 10) { segments; Spacer(minLength: 0); more; add }; HStack(spacing: 10) { search; filter } } }
            }
            .padding(.bottom, 8)
            if screen.newOpen && screen.tab == "tasks" { newRow.padding(.bottom, 8) }
            if screen.dayFiltered { HomeLink(L("past.clear")) { screen.dayClear() }.padding(.horizontal, 14).padding(.vertical, 6) }
            if !org.note.isEmpty {
                Text(org.note).font(t.homeText(15)).foregroundStyle(org.noteIsError ? PN.C.recText : PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).padding(.horizontal, 14).padding(.vertical, 6)
            }
            if groups.isEmpty { nothing }
            ForEach(groups, id: \.title) { g in
                DayGroupHead(text: g.title)
                ForEach(g.rows) { r in DayTaskRow(screen: screen, r: r, due: g.due, wide: wide, colour: m.colours.slot(key(r))) }
            }
        }
        .onAppear(perform: colour)
        .onChange(of: screen.model.items.count) { colour() }
    }

    private func key(_ r: TrackerItem) -> String? {
        guard !r.project.isEmpty else { return nil }
        let reg = ProjectRegistryStore.shared.registry
        if let p = reg.projects.first(where: { $0.name == r.project }) { return "project:" + p.slug }
        return (reg.workspaces.contains { $0.name == r.project } ? "workspace:" : "name:") + r.project
    }

    private func colour() { m.colour(Array(Set(screen.allItems.compactMap(key))).sorted()) }

    // MARK: the top row

    private var segments: some View {
        DaySegments(parts: [("tasks", L("page.tab.tasks"), screen.list(.task).count), ("decisions", L("page.tab.decisions"), screen.list(.decision).count),
                            ("risks", L("page.tab.risks"), screen.list(.risk).count)], selection: screen.$tab)
    }

    private var search: some View {
        DaySearch(text: screen.$find, hint: L("tracker.find"))
    }

    private var filter: some View {
        DayBarMenu(text: screen.dayFilterName, label: L("day.tasks.filter")) { screen.dayFilterItems }
    }

    private var more: some View {
        DayBarMenu(symbol: "ellipsis", label: L("home.more")) {
            Text(screen.subline)
            if acct.signedIn { Button(L("tracker.refresh")) { screen.refreshFromServer() } }
            if !screen.notionOn { Button(L("export.connectNotion")) { SettingsWindow.show(tab: "notion") } }
        }
        .help(L(screen.notionOn ? screen.footKey : "tracker.localBanner"))
    }

    @ViewBuilder private var add: some View {
        if screen.tab == "tasks" && screen.newOpen {
            Button(L("common.cancel")) { screen.newItem() }.buttonStyle(DayQuietButtonStyle()).keyboardShortcut(.cancelAction)
        } else if canAdd {
            Button(L(screen.tab == "tasks" ? "tracker.newTask" : screen.tab == "decisions" ? "tracker.newDecision" : "tracker.newRisk")) { screen.newItem() }
                .buttonStyle(DayQuietButtonStyle())      // one accent on the screen: the plus of the side menu
        }
    }

    private var newRow: some View {
        let c = screen.newTaskChoices
        return HStack(spacing: 10) {
            TextField("", text: screen.$newText, prompt: Text("")).labelsHidden().modifier(DaySetEmptyHint(text: L("page.tasks.addPh"), empty: screen.newText.isEmpty, side: .leading)).dayField(height: DayBar.height).onSubmit { screen.addTask() }
            DayBarMenu(text: c.chosen, label: L("call.project")) { ForEach(c.projects, id: \.slug) { p in Button(p.name) { screen.newProject = p.slug } } }
            Button(L("page.tasks.add")) { screen.addTask() }.buttonStyle(PNSolidButtonStyle(height: DayBar.height)).fixedSize()
                .disabled(screen.newText.trimmingCharacters(in: .whitespaces).isEmpty || screen.newProject.isEmpty)
        }
    }

    private var nothing: some View {
        let needs = !screen.notionOn && screen.tab != "tasks"
        return VStack(alignment: .leading, spacing: 14) {
            Text(L(needs ? "tracker.foot.local" : screen.find.isEmpty ? "day.tasks.none" : "day.tasks.noMatch")).font(t.homeText(15)).foregroundStyle(PN.C.text2)
                .fixedSize(horizontal: false, vertical: true)
            if needs { Button(L("export.connectNotion")) { SettingsWindow.show(tab: "notion") }.buttonStyle(PNSolidButtonStyle(height: DayBar.height)) }
        }
        .padding(14)
    }
}

/// The second button of a top row: a plate of the same height as the main one.
struct DayQuietButtonStyle: ButtonStyle {
    var height = DayBar.height
    @Environment(\.pnTheme) private var t
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(1).fixedSize()
            .padding(.horizontal, 16).frame(height: height)
            .background(PN.C.text.opacity(configuration.isPressed ? 0.12 : 0.06), in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
    }
}

private struct DayTaskRow: View {
    let screen: TrackerScreen
    let r: TrackerItem
    let due: DayDue?
    let wide: Bool
    let colour: Int?
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let who = r.kind == .task && !screen.isMine(r) ? r.owner : ""
        HStack(spacing: 12) {
            if r.kind == .task {
                Toggle("", isOn: screen.doneBinding(r)).toggleStyle(DayTickStyle()).labelsHidden()
                    .accessibilityLabel(L("reg.markDoneA11y", ["text": r.title])).disabled(r.orgItem.map { !$0.canEdit } ?? false)
            }
            RoundedRectangle(cornerRadius: 3).fill(DayInk.line(colour, t)).frame(width: 10, height: 10).accessibilityHidden(true)
            Text(r.title).font(t.homeText(15)).foregroundStyle(r.done ? PN.C.text3 : PN.C.text).lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
            if wide { source.frame(width: 210, alignment: .leading) }
            if r.kind == .task && screen.owner != "me" { quiet(who).frame(width: wide ? 110 : 90, alignment: .leading) }
            Menu { screen.rowMenu(r) } label: {
                Image(systemName: "ellipsis").font(.system(size: 13, weight: .semibold)).foregroundStyle(PN.C.text2).frame(width: 28, height: 28).contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .opacity(hover ? 1 : 0.0001).help(L("home.more")).accessibilityLabel(L("home.more"))
            quiet(state, warn: warn).frame(width: 84, alignment: .trailing)
        }
        .padding(.leading, 14).padding(.vertical, 4).frame(minHeight: 44)
        .background(RoundedRectangle(cornerRadius: t.radiusField).fill(hover ? PN.C.surface2 : .clear).padding(.trailing, -10))
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture { screen.dayOpen(r) }
        .contextMenu { screen.rowMenu(r) }
        .help(hint)
        .accessibilityElement(children: .contain)
        .accessibilityAction(named: Text(L("reg.openCall"))) { screen.dayOpen(r) }
    }

    @ViewBuilder private var source: some View {
        if !r.callFile.isEmpty {
            Button { CallPageWindow.show(file: r.callFile) } label: { quiet(r.callTitle.isEmpty ? L("tracker.call") : r.callTitle).contentShape(Rectangle()) }
                .buttonStyle(.plain).help(L("reg.openCall"))
        } else { quiet(r.callTitle) }
    }

    private func quiet(_ s: String, warn: Bool = false) -> some View {
        Text(s).font(t.homeText(13)).monospacedDigit().foregroundStyle(warn ? PN.C.notreadyText : PN.C.text2).lineLimit(1).truncationMode(.tail)
    }

    private var warn: Bool {
        switch r.kind {
        case .task: return due == .overdue
        case .decision: return false      // the group says that it waits; a coloured date would read as overdue
        case .risk: return !r.done && TrackerScreen.weight(r) <= 1
        }
    }

    /// The one fact on the right: the day a task is due (not under Today), the date of a decision, the impact of a risk.
    private var state: String {
        if r.kind != .task { return screen.facts(r).third }
        if due == .today || r.due.isEmpty { return "" }
        if due == .week, let d = r.dueDate { let s = DayStrip.format(d, "EEEE"); return s.prefix(1).uppercased() + s.dropFirst() }
        return r.dueDate.map { DayStrip.format($0, "dMMM") } ?? r.due
    }

    private var hint: String {
        let f = screen.facts(r)
        let who = r.kind == .task ? f.third : r.owner
        return [r.title, r.project, r.callTitle, who, r.kind == .task ? f.fourth : f.fourth, f.note == r.callTitle ? "" : f.note]
            .filter { !$0.isEmpty }.joined(separator: "\n")
    }
}

/// The tick of a task: a circle big enough to hit.
private struct DayTickStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View { DayTick(configuration: configuration) }
}

private struct DayTick: View {
    let configuration: ToggleStyleConfiguration
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t
    var body: some View {
        let on = configuration.isOn
        Button { configuration.isOn.toggle() } label: {
            ZStack {
                RoundedRectangle(cornerRadius: t.radiusCheckbox).fill(on ? PN.C.accentFill : .clear)
                RoundedRectangle(cornerRadius: t.radiusCheckbox).strokeBorder(on ? .clear : PN.C.field, lineWidth: 1.5)
                if on { Image(systemName: "checkmark").font(.system(size: 10, weight: .heavy)).foregroundStyle(PN.C.onAccent) }
            }
            .frame(width: 18, height: 18).frame(width: 28, height: 32).contentShape(Rectangle())
        }
        .buttonStyle(.plain).opacity(enabled ? 1 : 0.45).padding(.leading, -5).padding(.trailing, -5)
        .accessibilityAddTraits(.isToggle).accessibilityValue(on ? "1" : "0")
    }
}
