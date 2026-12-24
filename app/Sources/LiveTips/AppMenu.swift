import SwiftUI

// PB-379: a menu of a screen that every style draws. In Daybook it is DayMenu (its own rows, no system look), in the other
// styles the system Menu, as it was: `.menuStyle`, `.menuIndicator` and the rest are given at the call site and Daybook
// does not read them. A right-click contextMenu stays native everywhere. test_daybook_menu.py lists the places that may
// still open a system Menu.

struct AppMenu<Content: View, Face: View>: View {
    private let name: String
    private let arrow: Bool
    private let content: () -> Content
    private let face: Face
    @Environment(\.pnTheme) private var t

    /// `name`: what VoiceOver calls the open list. `arrow`: Daybook draws the arrow the system menu has by itself.
    init(name: String = "", arrow: Bool = false, @ViewBuilder content: @escaping () -> Content, @ViewBuilder label: () -> Face) {
        self.name = name; self.arrow = arrow; self.content = content; self.face = label()
    }

    var body: some View {
        if t.style == .daybook {
            DayMenu(content: content, label: {
                HStack(spacing: 5) {
                    face
                    if arrow { Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)).foregroundStyle(PN.C.text3).accessibilityHidden(true) }
                }
                .frame(minWidth: 24, minHeight: 24).contentShape(Rectangle())
            })
            .named(name).buttonStyle(.plain)
        } else {
            Menu { content() } label: { face }
        }
    }
}

extension AppMenu where Face == Text {
    /// `AppMenu("Title") { items }`: a word with an arrow.
    init(_ title: String, @ViewBuilder content: @escaping () -> Content) {
        self.init(name: title, arrow: true, content: content, label: { Text(title) })
    }
}

/// A menu inside a menu. The same items can stand in a DayMenu and in a native contextMenu, so the menu around them decides.
struct AppSubMenu<Content: View>: View {
    private let title: String
    private let content: () -> Content
    @Environment(\.dayMenuParent) private var parent

    init(_ title: String, @ViewBuilder content: @escaping () -> Content) { self.title = title; self.content = content }

    var body: some View {
        if parent != nil { DayMenu(title, content: content) } else { Menu(title) { content() } }
    }
}

/// A choice of a menu: a row with a tick in DayMenu; in a system menu the button with the label it had (`old`).
struct AppMenuTick<Old: View>: View {
    private let title: String
    private let on: Bool
    private let run: () -> Void
    private let old: () -> Old
    @Environment(\.dayMenuParent) private var parent

    init(_ title: String, on: Bool, run: @escaping () -> Void, @ViewBuilder old: @escaping () -> Old) {
        self.title = title; self.on = on; self.run = run; self.old = old
    }

    var body: some View {
        if parent != nil { Toggle(title, isOn: Binding(get: { on }, set: { _ in run() })) } else { Button(action: run) { old() } }
    }
}

/// A pop-up of a call screen: a chip with DayMenu in Daybook, the Picker it was (`old`) in the other styles. The plain
/// Pickers in the forms of Settings are not these.
struct AppPicker<V: Hashable, Old: View>: View {
    private let label: String
    private let selection: Binding<V>
    private let options: [(V, String)]
    private let old: () -> Old
    @Environment(\.pnTheme) private var t

    init(_ label: String, selection: Binding<V>, options: [(V, String)], @ViewBuilder old: @escaping () -> Old) {
        self.label = label; self.selection = selection; self.options = options; self.old = old
    }

    var body: some View {
        if t.style == .daybook {
            DayChipMenu(text: options.first { $0.0 == selection.wrappedValue }?.1 ?? "", label: label) {
                DayMenuPick(selection: selection, options: options)
            }
        } else { old() }
    }
}
