// Settings, a project's page, New project and first run in the style Daybook (owner 23.12.2026: too many texts of too many
// sizes at once). The settings, their order and their search stay the same; only the pieces they are drawn with change here:
// a name carries its explanation behind a "?", texts about money, privacy and consent stay on the screen, the menu has no
// signs. The other styles draw these pieces as before.

import SwiftUI
import LiveTipsCore

// MARK: the shared pieces of a pane

/// An explanation behind a sign: it shows on hover, and in a small window after a click.
struct DayHint: View {
    let text: String
    @State private var open = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        if !text.isEmpty {
            Button { open = true } label: {
                Image(systemName: "questionmark.circle").font(.system(size: 13)).foregroundStyle(PN.C.text3)
                    .frame(width: 20, height: 20).contentShape(Rectangle())
            }
            .buttonStyle(.plain).help(text).accessibilityLabel(L("day.set.hint")).accessibilityHint(text)
            .popover(isPresented: $open, arrowEdge: .bottom) {
                Text(text).font(t.homeText(14)).foregroundStyle(PN.C.text).multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true).frame(width: 300, alignment: .leading).padding(16)
            }
        }
    }
}

/// The "?" next to a text of an older layout: only Daybook draws it.
struct DaySetHint: View {
    let text: String
    @Environment(\.pnTheme) private var t
    init(_ text: String) { self.text = text }
    var body: some View { if t.style == .daybook { DayHint(text: text) } }
}

/// The name of a setting with what it does. `keep`: the text is about money, privacy or consent and stays visible.
struct DaySetLabel: View {
    let title: String
    let note: String
    let fixed: Bool
    let keep: Bool
    @Environment(\.pnTheme) private var t

    init(_ title: String, _ note: String, fixed: Bool = true, keep: Bool = false) {
        self.title = title; self.note = note; self.fixed = fixed; self.keep = keep
    }

    var body: some View {
        if t.style == .daybook && !keep {
            HStack(spacing: 4) { Text(title); DayHint(text: note) }
        } else {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                caption(note, fixed: fixed)
            }
        }
    }
}

/// The name of a group of settings; in Daybook it carries what the other styles write under the group.
struct DaySetHead: View {
    let title: String
    let note: String
    @Environment(\.pnTheme) private var t

    init(_ title: String, note: String = "") { self.title = title; self.note = note }

    var body: some View {
        if t.style == .daybook {
            HStack(spacing: 4) { Text(title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text); DayHint(text: note) }
        } else {
            Text(title)
        }
    }
}

/// The text under a group; Daybook has it at the group's name.
struct DaySetFoot: View {
    let text: String
    let fixed: Bool
    let keep: Bool
    @Environment(\.pnTheme) private var t

    init(_ text: String, fixed: Bool = true, keep: Bool = false) { self.text = text; self.fixed = fixed; self.keep = keep }

    var body: some View { if keep || t.style != .daybook { caption(text, fixed: fixed) } }
}

@ViewBuilder @MainActor private func caption(_ s: String, fixed: Bool) -> some View {
    let c = Text(s).font(PN.Font.caption).foregroundStyle(PN.C.text3)
    if fixed { c.fixedSize(horizontal: false, vertical: true) } else { c }
}

/// A field of New project: the system's frame in the other styles.
struct DaySetField: ViewModifier {
    var top = false
    @Environment(\.pnTheme) private var t
    func body(content: Content) -> some View {
        if t.style == .daybook { content.dayField(top: top) } else { content.textFieldStyle(.roundedBorder) }
    }
}

/// The hint inside an empty field; in Daybook in the quiet text colour, so it does not read as a value.
@MainActor func setPrompt(_ s: String) -> Text { PNThemeModel.shared.style == .daybook ? dayPrompt(s) : Text(s) }

/// The same hint drawn over the empty field: the system field keeps its own, darker colour for a prompt. With it the
/// field's own prompt is empty in Daybook (`dayNoPrompt`).
struct DaySetEmptyHint: ViewModifier {
    let text: String
    let empty: Bool
    let side: Alignment
    @Environment(\.pnTheme) private var t
    func body(content: Content) -> some View {
        content.overlay(alignment: side) {
            if t.style == .daybook && empty { Text(text).foregroundStyle(PN.C.text3).lineLimit(1).truncationMode(.tail).allowsHitTesting(false) }
        }
    }
}

/// The prompt of a field that has a `DaySetEmptyHint`.
@MainActor func dayNoPrompt(_ s: String) -> Text { PNThemeModel.shared.style == .daybook ? Text("") : Text(s) }

/// A text that is written in capitals, as a sentence in Daybook ("STEP 3 OF 7", "BEFORE").
@MainActor func daySentence(_ s: String) -> String {
    guard PNThemeModel.shared.style == .daybook else { return s }
    let low = s.prefix(1).uppercased() + s.dropFirst().lowercased()
    return [("gb", "GB"), ("mb", "MB"), ("гб", "ГБ"), ("мб", "МБ")].reduce(low) { $0.replacingOccurrences(of: " " + $1.0, with: " " + $1.1) }
}

/// A field inside a row of a card: the plate of Daybook, the look it had in the other styles.
struct DaySetRowField<Old: View>: View {
    let field: AnyView
    @ViewBuilder let old: () -> Old
    @Environment(\.pnTheme) private var t
    var body: some View { if t.style == .daybook { field.dayField(height: 32, onPlate: true) } else { old() } }
}

extension View {
    /// The heading inside a card: capitals only where the style has them.
    func daySection() -> some View { modifier(DaySectionText()) }
}

private struct DaySectionText: ViewModifier {
    @Environment(\.pnTheme) private var t
    func body(content: Content) -> some View { if t.style == .daybook { content.font(t.homeText(14, .semibold)) } else { content.pnSection() } }
}

/// A value read from the disk off the main thread, for a view that shows it: hidden until read, read again when the key
/// changes or a window comes to the front (the cards are edited in a window of their own).
struct DiskValue<K: Equatable & Sendable, V: Sendable, Content: View>: View {
    let key: K
    let empty: V
    var hide = true
    let read: @Sendable (K) -> V
    @ViewBuilder let content: (V) -> Content
    @State private var value: V?
    @State private var tick = 0
    private struct Ask: Equatable { let key: K, tick: Int }

    var body: some View {
        ZStack { content(value ?? empty).opacity(hide && value == nil ? 0 : 1) }
            .task(id: Ask(key: key, tick: tick)) {
                let k = key, r = read
                let v = await Task.detached { r(k) }.value
                if !Task.isCancelled { value = v }
            }
            .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { _ in tick += 1 }
    }
}

// MARK: the window

extension SettingsView {
    /// The menu of groups on the ground, the open one on a card, as Home has it.
    var dayBody: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 2) {
                SettingsSearchField(model: model).padding(.bottom, 6)
                if !model.search.trimmingCharacters(in: .whitespaces).isEmpty {
                    SettingsSearchResults(model: model)
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 2) {
                            ForEach(Self.groups, id: \.key) { g in
                                ForEach(shownPanes(g.ids)) { p in
                                    DaySetRow(title: p.title, help: p.subtitle, on: model.tab == p.id) {
                                        model.tab = p.id; model.integration = nil; model.projectDetail = nil
                                    }
                                }
                                if g.key != Self.groups.last?.key { Color.clear.frame(height: 14) }
                            }
                        }
                    }
                    .scrollIndicators(.never)
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 12).padding(.top, 14).padding(.bottom, 12)
            .frame(width: 216)
            VStack(alignment: .leading, spacing: 0) {
                let p = Self.panes.first { $0.id == model.tab } ?? Self.panes[0]
                if !innerPage {
                    Text(p.title).font(t.homeText(24, .semibold)).foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                        .help(p.subtitle).padding(.horizontal, 28).padding(.top, 20).padding(.bottom, 4)
                }
                scrolledPane.buttonStyle(.pnSecondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .font(t.homeText(14)).tint(PN.C.accent)
            .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
            .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
            .padding(.vertical, 12).padding(.trailing, 12)
        }
        .background(PN.C.surface2)
    }
}

/// A row of the menu of Settings: a word, the open one on a plate.
struct DaySetRow: View {
    let title: String
    let help: String
    let on: Bool
    let run: () -> Void
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        Button(action: run) {
            Text(title).font(t.homeText(14, on ? .semibold : .regular)).foregroundStyle(on || hover ? PN.C.text : PN.C.text2).lineLimit(1)
                .padding(.horizontal, 12).frame(maxWidth: .infinity, alignment: .leading).frame(height: 32)
                .background(on ? PN.C.bg : hover ? PN.C.text.opacity(0.06) : .clear, in: RoundedRectangle(cornerRadius: t.radiusField))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 }.help(help).accessibilityAddTraits(on ? .isSelected : [])
    }
}

// MARK: New project

/// A choice from every language the transcription knows, up to `limit`. The client has one: the follow-up offer reads one code.
struct DayLanguages: View {
    @Binding var value: String          // "uk+en", as a call keeps its languages
    /// What an empty choice means; with it the choice can be cleared.
    let empty: String
    let label: String
    let limit: Int
    @State private var open = false

    private var codes: Binding<[String]> {
        Binding(get: { value.split(separator: "+").map(String.init) }, set: { v in
            if limit == 1 { value = v.last ?? ""; open = false } else if v.count <= limit { value = v.joined(separator: "+") }
        })
    }

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 6) {
                Text(value.isEmpty ? empty : Languages.label(codes.wrappedValue)).lineLimit(1)
                Spacer(minLength: 4)
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3)
            }
            .dayField().contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityLabel(label + ": " + (value.isEmpty ? empty : Languages.label(codes.wrappedValue)))
        .popover(isPresented: $open, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 0) {
                LanguagePicker(codes: codes)
                if !value.isEmpty {
                    Button(empty) { value = ""; open = false }.buttonStyle(.pnTertiary).padding(.horizontal, 12).padding(.bottom, 12)
                }
            }
        }
    }
}

extension ProjectWizardView {
    var dayBody: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(L("wiz.\(m.step).title")).font(t.homeText(22, .semibold)).foregroundStyle(PN.C.text)
                    .fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isHeader)
                DayHint(text: dayNote)
                Spacer(minLength: 12)
                Text("\(m.stepNumber) / \(m.steps.count)").font(t.homeText(14)).monospacedDigit().foregroundStyle(PN.C.text3)
                    .accessibilityLabel(L("onb.stepOf", ["n": "\(m.stepNumber)", "total": "\(m.steps.count)"]))
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 16) { dayStep }.frame(maxWidth: .infinity, alignment: .leading)
            }
            .scrollBounceBehavior(.basedOnSize)
            if !m.error.isEmpty { Text(m.error).font(t.homeText(14)).foregroundStyle(PN.C.danger).fixedSize(horizontal: false, vertical: true) }
            HStack(spacing: 10) {
                Button(L("common.cancel")) { done(nil) }.buttonStyle(DaySetButton()).keyboardShortcut(.cancelAction)
                Spacer()
                if m.busy { PNSpinner(size: 16) }
                if m.step != .name { Button(L("onboarding.back")) { m.back() }.buttonStyle(DaySetButton()) }
                if m.step != .name && !m.isLast { Button(L("wiz.skip")) { m.next() }.buttonStyle(DaySetButton()) }
                if m.isLast {
                    Button(L("wiz.create")) { Task { if let s = await m.finish() { done(s) } } }
                        .buttonStyle(DaySetButton(main: true)).keyboardShortcut(.defaultAction).disabled(m.busy || !m.nameOK)
                } else {
                    Button(L("common.continue")) { m.next() }
                        .buttonStyle(DaySetButton(main: true)).keyboardShortcut(.defaultAction).disabled(!m.nameOK || (m.step == .folder && !m.folderChosen))
                }
            }
        }
        .font(t.homeText(14)).tint(PN.C.accent)
        .padding(24).frame(width: 560, height: m.sx3 ? 660 : 540).background(PN.C.bg)
    }

    /// What the other styles write under the fields of the step.
    private var dayNote: String {
        switch m.step {
        case .name: return m.teamOrgs.isEmpty || m.isTeam ? "" : L("wiz.where.sub")
        case .folder: return L("wiz.folder.sub")
        case .card: return L("wiz.card.sub")
        case .sources: return L("wiz.sources.sub")
        case .people: return L("wiz.people.sub")
        }
    }

    @ViewBuilder private var dayStep: some View {
        switch m.step {
        case .card:
            if m.isTeam && m.orgMode == .join { Text(L("wiz.card.shared")).fixedSize(horizontal: false, vertical: true) }
            row(L("wiz.card.about")) {
                TextField("", text: $m.about, prompt: Text(""), axis: .vertical).lineLimit(2...5)
                    .modifier(DaySetEmptyHint(text: L("wiz.card.aboutPrompt"), empty: m.about.isEmpty, side: .topLeading)).dayField(height: 62, top: true)
                    .accessibilityLabel(L("wiz.card.about"))
            }
            HStack(alignment: .top, spacing: 12) {
                row(L("wiz.card.client")) { line($m.client, L("wiz.card.clientPrompt"), L("wiz.card.client")) }
                row(L("wiz.card.goal")) { line($m.goal, L("wiz.card.goalPrompt"), L("wiz.card.goal")) }
            }
            HStack(alignment: .top, spacing: 12) {
                row(L("wiz.card.lang"), L("day.set.langs.help")) {
                    DayLanguages(value: $m.language, empty: L("lang.choose"), label: L("wiz.card.lang"), limit: 5)
                }
                row(L("wiz.card.clientLang"), L("day.set.clientLang.help")) {
                    DayLanguages(value: $m.clientLanguage, empty: L("wiz.card.same"), label: L("wiz.card.clientLang"), limit: 1)
                }
            }
            row(L("wiz.card.glossary")) { line($m.glossary, L("wiz.card.glossaryPrompt"), L("wiz.card.glossary")) }
        case .name:
            if !(m.isTeam && m.orgMode == .join) { Text(L("wiz.name")).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text).padding(.bottom, -10) }
            nameStep
        case .folder: folderStep
        case .sources: sourcesStep
        case .people: peopleStep
        }
    }

    private func row<V: View>(_ name: String, _ note: String = "", @ViewBuilder _ field: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 4) { Text(name).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text); DayHint(text: note) }.frame(height: 20)
            field()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func line(_ v: Binding<String>, _ prompt: String, _ name: String) -> some View {
        TextField("", text: v, prompt: Text("")).modifier(DaySetEmptyHint(text: prompt, empty: v.wrappedValue.isEmpty, side: .leading)).dayField().accessibilityLabel(name)
    }
}

/// A button of New project and first run: one height, the main one filled.
struct DaySetButton: ButtonStyle {
    var main = false
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusButton)
        configuration.label.font(t.homeText(14, .semibold)).lineLimit(1).fixedSize()
            .foregroundStyle(main ? PN.C.onAccent : PN.C.text)
            .padding(.horizontal, 18).frame(height: 40)
            .background(main ? PN.C.accentFill : PN.C.surface2, in: shape).contentShape(shape)
            .opacity(!enabled ? 0.45 : configuration.isPressed ? 0.8 : 1)
    }
}
