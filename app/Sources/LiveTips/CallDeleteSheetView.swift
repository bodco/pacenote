import AppKit
import LiveTipsCore
import SwiftUI

/// PB-6 T10a: the window of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.2, 4.3 step 5). It draws
/// what `CallDeleteFlow` holds: the check, a refusal, the sheet or the result. Every word comes from the view model's
/// keys; nothing here reads a file or the network.
struct CallDeleteView: View {
    @ObservedObject var flow: CallDeleteFlow

    var body: some View {
        Group {
            switch flow.phase {
            case .loading:
                CallDeleteMessage(text: L("call.delete.loading"), busy: true, close: flow.onClose)
            case .refused(let why):
                CallDeleteMessage(text: why, busy: false, close: flow.onClose)
            case .sheet(let s):
                CallDeleteSheetView(sheet: s, toggle: { flow.toggle($0, on: $1) }, toggleExtras: { flow.toggleExtras($0, on: $1) },
                                    expand: { flow.expand($0) }, cancel: flow.onClose, confirm: flow.startDelete,
                                    exportFirst: flow.exportFirst, deleteEverywhere: flow.deleteEverywhere)
            case .result(let r, let running):
                CallDeleteResultView(result: r, running: running, retry: flow.retryDelete, cancelRetry: flow.stopRetry, done: flow.onClose)
            }
        }
        .frame(width: 540)
        .background(PN.C.bg)
    }
}

/// A `DeleteText` in the PM's language (a raw reason as it is).
func deleteText(_ d: DeleteText) -> String { d.isRaw ? (d.args["text"] ?? "") : L(d.key, d.args) }

/// Settings or the page, from a disabled row.
@MainActor func openDeleteLink(_ l: DeleteLink) {
    switch l {
    case .settings(let tab): SettingsWindow.show(tab: tab)
    case .url(let u): if let url = URL(string: u) { NSWorkspace.shared.open(url) }
    }
}

struct CallDeleteMessage: View {
    let text: String
    let busy: Bool
    let close: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                if busy { ProgressView().controlSize(.small) }
                Text(text).font(PN.Font.body).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button(L(busy ? "common.cancel" : "common.close"), action: close).buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
            }
        }
        .padding(22)
    }
}

/// The sheet: one row per place, the "Made from this call" blocks, Cancel (the default) and Delete in red (PB-398: a button that destroys must look like it; the first design said never red).
struct CallDeleteSheetView: View {
    let sheet: CallDeleteSheet
    var toggle: (DeletePlace, Bool) -> Void = { _, _ in }
    var toggleExtras: (ExtraSystem, Bool) -> Void = { _, _ in }
    var expand: (ExtraSystem) -> Void = { _ in }
    var cancel: () -> Void = {}
    var confirm: () -> Void = {}
    /// PB-122 app-T10 (spec 4.5): the two answers of an M2 or M3 dialog.
    var exportFirst: () -> Void = {}
    var deleteEverywhere: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("call.delete.title")).font(PN.Font.title).foregroundStyle(PN.C.text)
                Text(deleteText(sheet.subtitle)).font(PN.Font.body).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 22).padding(.top, 20).padding(.bottom, 12)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(sheet.rows, id: \.place) { r in placeRow(r) }
                    if sheet.trashNote {
                        Text(L("call.delete.trashNote")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                    if !sheet.blocks.isEmpty {
                        Divider().padding(.vertical, 4)
                        Text(L("call.delete.extras.title")).pnSection()
                        ForEach(sheet.blocks, id: \.system) { b in extrasBlock(b) }
                    }
                }
                .padding(.horizontal, 22).padding(.bottom, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // PB-428: a ScrollView with only a maximum may shrink to nothing in a self-sizing window; fixedSize makes it
            // take its content's height, and the frame keeps the 520 pt cap (longer lists scroll)
            .frame(maxHeight: 520).fixedSize(horizontal: false, vertical: true)
            Divider()
            footer.padding(.horizontal, 22).padding(.vertical, 14)
        }
    }

    /// M1: Cancel (the default) and Delete. M2 and M3 (PB-122 app-T10, spec 4.5): the server holds the only copy, so
    /// the dialog asks first; Export first is the default and deletes nothing, Delete everywhere runs the ticks.
    @ViewBuilder private var footer: some View {
        if sheet.needsChoice {
            VStack(alignment: .trailing, spacing: 10) {
                Text(L("storage.delete.choose")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 10) {
                    Spacer()
                    Button(L("common.cancel"), action: cancel).buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                    Button(L("storage.delete.everywhere"), action: deleteEverywhere).buttonStyle(.pnDanger).disabled(!sheet.hasPlan)
                        .help(deleteText(sheet.subtitle))
                    Button(L("storage.delete.exportFirst"), action: exportFirst).buttonStyle(.pnPrimary)
                        .keyboardShortcut(.defaultAction)
                }
            }
        } else {
            HStack(spacing: 10) {
                Spacer()
                Button(L("common.cancel"), action: cancel).buttonStyle(.pnSecondary).keyboardShortcut(.defaultAction)
                Button(L("call.delete.confirm"), action: confirm).buttonStyle(.pnDanger).disabled(!sheet.canConfirm)
                    .help(deleteText(sheet.subtitle))
            }
        }
    }

    private func placeRow(_ r: DeleteSheetRow) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Toggle(isOn: Binding(get: { r.on }, set: { toggle(r.place, $0) })) {
                HStack(spacing: 8) {
                    Text(deleteText(r.label)).font(PN.Font.body).foregroundStyle(r.enabled ? PN.C.text : PN.C.text3)
                        .fixedSize(horizontal: false, vertical: true)
                    if r.needsTick {
                        Text(L("call.delete.external")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                }
            }
            .toggleStyle(.checkbox)
            .disabled(!r.enabled)
            reason(r.why, link: r.link).padding(.leading, 20)
        }
    }

    @ViewBuilder private func reason(_ why: DeleteText?, link: DeleteLink?) -> some View {
        if let why {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(deleteText(why)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                if let link {
                    Button(L(Self.linkKey(link))) { openDeleteLink(link) }.buttonStyle(.link).font(PN.Font.caption)
                }
            }
        }
    }

    static func linkKey(_ l: DeleteLink) -> String {
        if case .url = l { return "home.recent.notion" }
        return "common.openSettings"
    }

    private func extrasBlock(_ b: DeleteSheetBlock) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Toggle(isOn: Binding(get: { b.on }, set: { toggleExtras(b.system, $0) })) {
                Text(deleteText(b.label)).font(PN.Font.body).foregroundStyle(b.enabled ? PN.C.text : PN.C.text3)
            }
            .toggleStyle(.checkbox)
            .disabled(!b.enabled)
            VStack(alignment: .leading, spacing: 3) {
                reason(b.why, link: nil)
                ForEach(Array(b.items.enumerated()), id: \.offset) { _, i in itemLine(i) }
                if let more = b.moreText {
                    Button(deleteText(more)) { expand(b.system) }.buttonStyle(.link).font(PN.Font.caption)
                }
                if b.contactsWarning {
                    Text(L("call.delete.extras.contacts")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                if let k = b.kept {
                    Text(deleteText(k)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
            .padding(.leading, 20)
        }
    }

    private func itemLine(_ i: DeleteSheetItem) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(deleteText(i.type)).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
                let name = CallDeleteResultView.itemName(i.name, at: i.at)
                if i.open == nil, let u = URL(string: i.url), !i.url.isEmpty {
                    Button(name) { NSWorkspace.shared.open(u) }.buttonStyle(.link).font(PN.Font.caption).lineLimit(1)
                } else {
                    Text(name).font(PN.Font.caption).foregroundStyle(i.enabled ? PN.C.text : PN.C.text3).lineLimit(1)
                }
                if let o = i.open, let u = URL(string: i.url) {
                    Button(deleteText(o)) { NSWorkspace.shared.open(u) }.buttonStyle(.link).font(PN.Font.caption)
                }
            }
            if let w = i.why {
                Text(deleteText(w)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
    }
}

/// PB-398: the button that deletes. The theme's danger colour as the fill. The danger colour is dark in Light (white
/// text, 6.1:1 or more in every style) and light in Dark (the style's near-black `edge`, 5.9:1 or more), so the text
/// does not follow `onSolid`, which is dark ink on the dark red of Roadbook Light. Shape and height of the primary button.
struct PNDangerButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.pnTheme) private var t
    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusButton)
        configuration.label
            .font(t.buttonFont).tracking(t.buttonTracking).textCase(t.caps ? .uppercase : nil)
            .foregroundStyle(t.dark ? Color(pnHex: t.edge) : Color.white)
            .padding(.horizontal, 14).frame(height: 32)
            .background(PN.C.danger.opacity(configuration.isPressed ? 0.85 : 1))
            .clipShape(shape)
            .contentShape(shape)
            .opacity(isEnabled ? 1 : 0.45)
    }
}

extension ButtonStyle where Self == PNDangerButtonStyle { static var pnDanger: PNDangerButtonStyle { .init() } }

/// The result: a line per place and per extras system (with a line per item), Retry while something failed.
struct CallDeleteResultView: View {
    let result: CallDeleteResult
    let running: Bool
    var retry: () -> Void = {}
    var cancelRetry: () -> Void = {}
    var done: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("call.delete.result")).font(PN.Font.title).foregroundStyle(PN.C.text)
                Text(result.entry.title).font(PN.Font.body).foregroundStyle(PN.C.text2).lineLimit(2)
            }
            .padding(.horizontal, 22).padding(.top, 20).padding(.bottom, 12)
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(Array(result.rows.enumerated()), id: \.offset) { _, r in
                        VStack(alignment: .leading, spacing: 4) {
                            line(deleteText(r.label), r.state, bold: true)
                            ForEach(Array(r.items.enumerated()), id: \.offset) { _, i in
                                VStack(alignment: .leading, spacing: 2) {
                                    line(deleteText(i.type) + " · " + Self.itemName(i.name, at: i.at), i.state, bold: false)
                                    if let o = i.open, let u = URL(string: i.url) {
                                        Button(deleteText(o)) { NSWorkspace.shared.open(u) }.buttonStyle(.link).font(PN.Font.caption)
                                            .padding(.leading, 24)
                                    }
                                }
                                .padding(.leading, 22)
                            }
                        }
                    }
                    if result.trashNote {
                        Text(L("call.delete.trashNote")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    }
                }
                .padding(.horizontal, 22).padding(.bottom, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // PB-428: a ScrollView with only a maximum may shrink to nothing in a self-sizing window; fixedSize makes it
            // take its content's height, and the frame keeps the 520 pt cap (longer lists scroll)
            .frame(maxHeight: 520).fixedSize(horizontal: false, vertical: true)
            Divider()
            HStack(spacing: 10) {
                if running { ProgressView().controlSize(.small) }
                Spacer()
                if running {
                    // the run goes on after the window closes; its result opens again from the menu
                    Button(L("common.close"), action: done).buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                } else if result.canRetry {
                    Button(L("call.delete.cancelRetry"), action: cancelRetry).buttonStyle(.pnTertiary)
                    Button(L("call.delete.finish"), action: done).buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                    Button(L("call.delete.retry"), action: retry).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                } else {
                    Button(L("call.delete.finish"), action: done).buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                }
            }
            .padding(.horizontal, 22).padding(.vertical, 14)
        }
    }

    private func line(_ label: String, _ s: DeleteRowState, bold: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: Self.icon(s)).foregroundStyle(Self.tint(s)).frame(width: 16).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(bold ? PN.Font.body.weight(.medium) : PN.Font.caption).foregroundStyle(PN.C.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(Self.word(s)).font(PN.Font.caption).foregroundStyle(s.isFailed ? PN.C.danger : PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }

    static func word(_ s: DeleteRowState) -> String {
        switch s {
        case .waiting: return L("call.delete.running")
        case .done: return L("call.delete.done")
        case .gone: return L("call.delete.gone")
        case .skipped: return L("call.delete.skipped")
        case .failed(let why): return L("call.delete.failed", ["why": deleteText(why)])
        }
    }

    static func icon(_ s: DeleteRowState) -> String {
        switch s {
        case .waiting: return "clock"
        case .done: return "checkmark.circle.fill"
        case .gone: return "checkmark.circle"
        case .skipped: return "minus.circle"
        case .failed: return "xmark.circle.fill"
        }
    }

    static func tint(_ s: DeleteRowState) -> Color {
        switch s {
        case .done, .gone: return PN.C.accent
        case .failed: return PN.C.danger
        case .waiting, .skipped: return PN.C.text3
        }
    }

    /// An item's name, or (a note, an older line) its date.
    static func itemName(_ name: String, at: Date?) -> String {
        if !name.isEmpty { return name }
        guard let at else { return "" }
        let f = DateFormatter()
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.setLocalizedDateFormatFromTemplate("dMMMHHmm")
        return f.string(from: at)
    }
}

extension DeleteRowState {
    var isFailed: Bool { if case .failed = self { return true }; return false }
}
