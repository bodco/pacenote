import AppKit
import SwiftUI
import LiveTipsCore

// PB-379: the menu of Daybook. It has the shape of SwiftUI's Menu (`DayMenu { items } label: { ... }`), so a call site
// changes in one line and its items stay. It opens in its own borderless panel under its button: Daybook's ground and
// ink, rows of at least 32 pt, a soft hover, one soft shadow, no arrow and no blur. The items are a closure: nothing is
// built until the menu opens. A right-click contextMenu stays native.
//
// Rows are the items' own Buttons and Toggles, restyled from the list (a PrimitiveButtonStyle and a ToggleStyle), so a
// Button, a Toggle, a disabled row, a destructive row and a Divider need no change. A Picker or a system Menu inside
// the items cannot be restyled: use DayMenuPick and a nested DayMenu. A view that other styles draw too uses AppMenu
// (AppMenu.swift): DayMenu in Daybook, the system Menu elsewhere.

extension Notification.Name {
    /// ShotMode: draw the open menu of this name inside its window (a panel is not part of a window's picture).
    static let pnShotMenu = Notification.Name("pnShotDayMenu")
    /// PB-447: the sheet menu check presses the button whose anchor view is the object (no window is driven by hand).
    static let pnShotPress = Notification.Name("pnShotDayMenuPress")
    /// The menu closed because the keyboard went to another window; the object is the window it was opened from.
    static let pnDayMenuLeft = Notification.Name("pnDayMenuLeft")
}

// MARK: state of one open list

@MainActor final class DayMenuModel: ObservableObject {
    struct Entry { var enabled: Bool; var sub: Bool; var fire: () -> Void }
    @Published var current: UUID?
    var entries: [UUID: Entry] = [:]
    var ys: [UUID: CGFloat] = [:]
    var frames: [UUID: CGRect] = [:]        // PB-447: each row's frame in the list's own space (y down), for the sheet menu check
    var keyboard = false                    // the last move came from a key: the list scrolls to it
    var close: () -> Void = {}              // closes the whole tree of menus
    weak var controller: DayMenuController?
    nonisolated init() {}
    var openSub: (id: UUID, controller: DayMenuController)?

    var ordered: [UUID] {
        entries.keys.sorted { (ys[$0] ?? .greatestFiniteMagnitude, $0.uuidString) < (ys[$1] ?? .greatestFiniteMagnitude, $1.uuidString) }
    }

    func move(_ m: DayMenuPlan.Move) {
        let ids = ordered
        let from = current.flatMap { ids.firstIndex(of: $0) }
        guard let i = DayMenuPlan.move(ids.map { entries[$0]?.enabled ?? false }, from: from, m) else { return }
        keyboard = true
        current = ids[i]
        if let s = openSub, s.id != ids[i] { s.controller.close(); openSub = nil }
    }

    /// Return and Space; Right opens a submenu only.
    func activate(subOnly: Bool = false) {
        guard let id = current, let e = entries[id], e.enabled, !subOnly || e.sub else { return }
        run(id)
    }

    /// A choice closes the menu first and runs after it is gone, so a sheet or a popover the item starts opens reliably.
    func run(_ id: UUID) {
        guard let e = entries[id], e.enabled else { return }
        if e.sub { e.fire(); return }
        close()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) { e.fire() }
    }

    /// A submenu opens when the pointer rests on its row, and stays while the pointer crosses other rows on its way to it.
    func hover(_ id: UUID, _ inside: Bool) {
        guard inside else { if current == id { current = nil }; return }
        guard let e = entries[id], e.enabled else { return }
        keyboard = false
        current = id
        let other = openSub.map { $0.id != id } ?? false
        guard e.sub || other else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.current == id, self.controller?.isOpen == true else { return }
                if let s = self.openSub, s.id != id { s.controller.close(); self.openSub = nil }
                if e.sub, self.openSub == nil { self.entries[id]?.fire() }
            }
        }
    }
}

private struct DayMenuYKey: PreferenceKey {
    static let defaultValue: [UUID: CGFloat] = [:]
    static func reduce(value: inout [UUID: CGFloat], nextValue: () -> [UUID: CGFloat]) { value.merge(nextValue()) { $1 } }
}

private struct DayMenuFrameKey: PreferenceKey {
    static let defaultValue: [UUID: CGRect] = [:]
    static func reduce(value: inout [UUID: CGRect], nextValue: () -> [UUID: CGRect]) { value.merge(nextValue()) { $1 } }
}

private struct DayMenuParentKey: EnvironmentKey { static let defaultValue: DayMenuModel? = nil }
extension EnvironmentValues {
    /// Set inside an open menu: a DayMenu there is a submenu row.
    var dayMenuParent: DayMenuModel? {
        get { self[DayMenuParentKey.self] }
        set { self[DayMenuParentKey.self] = newValue }
    }
}

// MARK: rows

/// One row: the tick column (Toggle and Picker rows), the label, the soft hover, 32 pt at least.
struct DayMenuRowFrame<Label: View>: View {
    var tick: Bool?
    var sub: Bool
    var danger: Bool
    let fire: (UUID) -> Void
    let label: () -> Label
    @EnvironmentObject private var menu: DayMenuModel
    @Environment(\.isEnabled) private var enabled
    @Environment(\.pnTheme) private var t
    @State private var id = UUID()
    @AccessibilityFocusState private var spoken: Bool

    init(tick: Bool? = nil, sub: Bool = false, danger: Bool = false, fire: @escaping (UUID) -> Void, @ViewBuilder label: @escaping () -> Label) {
        self.tick = tick; self.sub = sub; self.danger = danger; self.fire = fire; self.label = label
    }

    var body: some View {
        let hot = menu.current == id && enabled
        let ink: Color = !enabled ? PN.C.text3 : danger ? PN.C.danger : PN.C.text
        HStack(spacing: 8) {
            if let tick {
                Image(systemName: "checkmark").font(.system(size: 12, weight: .bold)).foregroundStyle(PN.C.accent)
                    .opacity(tick ? 1 : 0).frame(width: 14).accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) { label() }.multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
            if sub { Image(systemName: "chevron.right").font(.system(size: 11, weight: .semibold)).foregroundStyle(PN.C.text3).accessibilityHidden(true) }
        }
        .font(t.homeText(15)).foregroundStyle(ink)
        .padding(.vertical, 5)
        .frame(minHeight: 32, alignment: .leading).frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 10)
        .background(RoundedRectangle(cornerRadius: max(t.radiusField - 4, 6), style: .continuous).fill(hot ? PN.C.surface2 : Color.clear))
        .contentShape(Rectangle())
        .padding(.horizontal, -10)          // the hover reaches past the text; the text lines up with a plain line of text
        .id(id)
        .background(GeometryReader { g in
            let f = g.frame(in: .named("daymenu"))
            Color.clear.preference(key: DayMenuYKey.self, value: [id: f.minY]).preference(key: DayMenuFrameKey.self, value: [id: f])
        })
        .onHover { menu.hover(id, $0) }
        .onTapGesture { menu.run(id) }
        .onAppear { register() }
        .onChange(of: enabled) { register() }
        .onDisappear { menu.entries[id] = nil }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(tick == true ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction { menu.run(id) }           // VoiceOver presses the row, it does not tap it
        .accessibilityFocused($spoken)
        .onChange(of: menu.current) { if menu.keyboard && menu.current == id { spoken = true } }      // the arrows move what is read
    }

    private func register() {
        let id = id, fire = fire
        menu.entries[id] = .init(enabled: enabled, sub: sub, fire: { fire(id) })
    }
}

struct DayMenuRowStyle: PrimitiveButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        DayMenuRowFrame(danger: configuration.role == .destructive, fire: { _ in configuration.trigger() }) { configuration.label }
    }
}

/// A Toggle in a menu is a row with a tick when it is on.
struct DayMenuToggleStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        DayMenuRowFrame(tick: configuration.isOn, fire: { _ in configuration.isOn.toggle() }) { configuration.label }
    }
}

/// A Picker of a menu: the rows of the choices, the chosen one with a tick (the shape of `Picker(...).pickerStyle(.inline)`).
struct DayMenuPick<V: Hashable>: View {
    let selection: Binding<V>
    let options: [(V, String)]
    var body: some View {
        ForEach(Array(options.enumerated()), id: \.offset) { _, o in
            Toggle(o.1, isOn: Binding(get: { selection.wrappedValue == o.0 }, set: { _ in selection.wrappedValue = o.0 }))
        }
    }
}

// MARK: the list

/// The list as a view of its own: what the panel shows, and what ShotMode draws inline.
struct DayMenuSurface<Content: View>: View {
    @ObservedObject var menu: DayMenuModel
    let size: CGSize?
    let scrolls: Bool
    var width: CGFloat? = nil          // nil: as wide as the longest row; else long rows wrap
    let content: () -> Content
    @Environment(\.pnTheme) private var t

    private var list: some View {
        let w = width ?? size?.width
        return VStack(alignment: .leading, spacing: 0) { content() }
            .padding(.horizontal, 16).padding(.vertical, 6)
            .frame(minWidth: w ?? 200, maxWidth: w, alignment: .leading)
            .fixedSize(horizontal: w == nil, vertical: true)
            .coordinateSpace(name: "daymenu")
            .onPreferenceChange(DayMenuYKey.self) { y in MainActor.assumeIsolated { menu.ys = y } }
            .onPreferenceChange(DayMenuFrameKey.self) { f in MainActor.assumeIsolated { menu.frames = f } }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusCard, style: .continuous)
        Group {
            if let size {
                if scrolls {
                    ScrollViewReader { proxy in
                        ScrollView(.vertical) { list }
                            .onChange(of: menu.current) { _, c in if menu.keyboard, let c { proxy.scrollTo(c) } }
                    }
                    .frame(width: size.width, height: size.height)
                } else { list.frame(width: size.width, height: size.height) }
            } else { list }
        }
        // the ink is set here: a popover over the coloured head inherits white (PB-374)
        .foregroundStyle(PN.C.text).font(t.homeText(15)).tint(PN.C.accent)
        .buttonStyle(DayMenuRowStyle()).toggleStyle(DayMenuToggleStyle())
        .environmentObject(menu).environment(\.dayMenuParent, menu)
        .background(PN.C.bg)
        .clipShape(shape)
        .overlay(shape.strokeBorder(PN.C.rule, lineWidth: 1))
    }
}

// MARK: the panel

private final class DayMenuPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// The popovers on screen. A popover closes by itself on a click outside it, and the panel of a menu is a window of its
/// own, so while a menu opened from a popover is on screen the popover waits (its behavior is given back at the close).
@MainActor private final class DayMenuPopovers {
    static let shared = DayMenuPopovers()
    private let shown = NSHashTable<NSPopover>.weakObjects()
    private init() {
        NotificationCenter.default.addObserver(forName: NSPopover.didShowNotification, object: nil, queue: .main) { [weak self] n in
            MainActor.assumeIsolated { if let p = n.object as? NSPopover { self?.shown.add(p) } }
        }
    }
    func holding(_ w: NSWindow) -> NSPopover? { shown.allObjects.first { $0.isShown && $0.contentViewController?.view.window === w } }
}

/// Opens and closes the panels of one button (and its submenus). The root holds the monitors: Esc, the arrows, a click
/// outside, the app going to the back, the window moving. Every panel watches the keyboard: when it goes to a window
/// that is not of this menu (Command-`, a notification), the menu closes.
@MainActor final class DayMenuController {
    private(set) static weak var opened: DayMenuController?
    /// True while a menu opened from this window has the keyboard: a panel that closes when it loses it must wait.
    static func holds(_ w: NSWindow) -> Bool { opened.map { $0.isOpen && $0.host === w } ?? false }
    /// Popovers are known from here on; called when a button of a menu appears.
    static func start() { _ = DayMenuPopovers.shared }

    private weak var popover: NSPopover?
    private var popoverWas = NSPopover.Behavior.transient
    private var panel: DayMenuPanel?
    private var model: DayMenuModel?
    private weak var parentController: DayMenuController?
    private var child: DayMenuController?
    private weak var host: NSWindow?
    private var anchorScreen: CGRect = .zero
    private var monitors: [Any] = []
    private var observers: [NSObjectProtocol] = []
    var isOpen: Bool { panel != nil }
    /// PB-447: what the sheet menu check reads: the panel's screen frame and the rows' frames (list space, top down).
    var panelFrame: CGRect? { panel?.frame }
    var rowFrames: [CGRect] { model.map { m in m.ordered.compactMap { m.frames[$0] } } ?? [] }
    nonisolated init() {}

    private var root: DayMenuController { parentController?.root ?? self }
    private var leaf: DayMenuController { child?.leaf ?? self }

    func show<C: View>(from view: NSView, label: String, scheme: ColorScheme, parent: DayMenuController? = nil, content: @escaping () -> C) {
        guard panel == nil, let win = view.window else { return }
        parentController = parent
        parent?.child = self
        host = win
        let m = DayMenuModel()
        m.controller = self
        m.close = { [weak self] in self?.root.close() }
        model = m
        let vis = (win.screen ?? NSScreen.main)?.visibleFrame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        // measured with the same look (again when a long row has to wrap); the list is built again for the panel
        func measure(_ w: CGFloat?) -> CGSize {
            NSHostingView(rootView: DayMenuSurface(menu: DayMenuModel(), size: nil, scrolls: false, width: w, content: content).environment(\.colorScheme, scheme)).fittingSize
        }
        let most = min(380, vis.width - 8)
        var fit = measure(nil)
        if fit.width > most { fit = CGSize(width: most, height: measure(most).height) }
        let h = DayMenuPlan.height(content: fit.height, screen: vis.height)
        let size = CGSize(width: max(fit.width, 160), height: h)
        let view0 = DayMenuSurface(menu: m, size: size, scrolls: fit.height > h + 0.5, content: content).environment(\.colorScheme, scheme)
        let hv = NSHostingView(rootView: view0)
        hv.setAccessibilityRole(.menu)
        hv.setAccessibilityLabel(label)
        let p = DayMenuPanel(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = true; p.isReleasedWhenClosed = false
        p.appearance = win.effectiveAppearance
        // the menu bar panel floats over other apps and can be open while this app is not the active one
        p.hidesOnDeactivate = false
        p.level = win.level
        p.collectionBehavior = win.collectionBehavior.intersection(.canJoinAllSpaces).union(.fullScreenAuxiliary)
        p.contentView = hv
        anchorScreen = win.convertToScreen(view.convert(view.bounds, to: nil))
        let o = DayMenuPlan.origin(size: size, anchor: anchorScreen, screen: vis, rightOf: parent != nil)
        p.setFrame(NSRect(x: o.x, y: o.y - size.height, width: size.width, height: size.height), display: true)
        win.addChildWindow(p, ordered: .above)
        panel = p
        if parent == nil {
            Self.opened = self
            if let pop = DayMenuPopovers.shared.holding(win) { popover = pop; popoverWas = pop.behavior; pop.behavior = .applicationDefined }
        }
        p.makeKeyAndOrderFront(nil)
        observers.append(NotificationCenter.default.addObserver(forName: NSWindow.didResignKeyNotification, object: p, queue: .main) { [weak self] _ in
            // the next key window (a submenu, the parent list) is known only after this event
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.keyLeft() } }
        })
        if parent == nil { watch(win) }
    }

    private func keyLeft() { if isOpen && !root.hasKey { root.close(focus: false) } }
    private var hasKey: Bool { panel?.isKeyWindow == true || child?.hasKey == true }

    private func watch(_ win: NSWindow) {
        let local = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] e in
            var out: NSEvent? = e
            MainActor.assumeIsolated { if let self { out = self.key(e) } }
            return out
        }
        let clicks = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] e in
            var out: NSEvent? = e
            MainActor.assumeIsolated { if let self { out = self.click(e) } }
            return out
        }
        let outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] _ in
            MainActor.assumeIsolated { self?.close(focus: false) }
        }
        for t in [local, clicks, outside] { if let t { monitors.append(t) } }
        let nc = NotificationCenter.default
        func observe(_ name: Notification.Name, _ object: NSWindow?, focus: Bool) {
            observers.append(nc.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.close(focus: focus) }
            })
        }
        observe(NSApplication.didResignActiveNotification, nil, focus: false)
        observe(NSWindow.willCloseNotification, win, focus: false)
        observe(NSWindow.didMoveNotification, win, focus: true)
        observe(NSWindow.didResizeNotification, win, focus: true)
    }

    private func owns(_ w: NSWindow) -> Bool { w === panel || child?.owns(w) == true }

    private func click(_ e: NSEvent) -> NSEvent? {
        if let w = e.window, owns(w) { return e }
        // a click on the button that opened it closes it and is not given to the button again
        close()
        return nil
    }

    private func key(_ e: NSEvent) -> NSEvent? {
        guard hasKey else { return e }
        let mods = e.modifierFlags.intersection(.deviceIndependentFlagsMask)
        if mods.contains(.command) || mods.contains([.control, .option]) { return e }      // shortcuts, and the keys of VoiceOver
        let leaf = self.leaf
        guard let m = leaf.model else { return e }
        switch e.keyCode {
        case 53: if leaf === self { close() } else { leaf.close() }       // Esc
        case 48: m.move(mods.contains(.shift) ? .up : .down)              // Tab
        case 125: m.move(.down)
        case 126: m.move(.up)
        case 115: m.move(.home)
        case 119: m.move(.end)
        case 36, 76, 49: m.activate()                                     // Return, Enter, Space
        case 124: m.activate(subOnly: true)                               // Right opens a submenu
        case 123: if leaf !== self { leaf.close() }                       // Left closes a submenu
        default: break
        }
        return nil
    }

    /// Closes this panel and the ones it opened; the root gives the focus back to its window (`focus`: not when another
    /// window or app has taken it).
    func close(focus: Bool = true) {
        child?.close(focus: false)
        child = nil
        guard let p = panel else { return }
        for m in monitors { NSEvent.removeMonitor(m) }
        monitors = []
        for o in observers { NotificationCenter.default.removeObserver(o) }
        observers = []
        host?.removeChildWindow(p)
        panel = nil; model = nil
        p.orderOut(nil)
        if let pop = popover { pop.behavior = popoverWas; popover = nil }
        if let par = parentController {
            par.child = nil; par.model?.openSub = nil
            if focus { par.panel?.makeKey() }
        } else if let h = host {
            if focus { if h.isVisible { h.makeKey() } } else { NotificationCenter.default.post(name: .pnDayMenuLeft, object: h) }
        }
    }
}

// MARK: the control

private final class DayMenuAnchorBox { weak var view: NSView? }

private struct DayMenuAnchor: NSViewRepresentable {
    let box: DayMenuAnchorBox
    func makeNSView(context: Context) -> NSView { let v = NSView(); box.view = v; return v }
    func updateNSView(_ v: NSView, context: Context) { box.view = v }
}

/// The menu: `DayMenu { items } label: { ... }` or `DayMenu("Title") { items }` (a submenu inside another DayMenu).
struct DayMenu<Content: View, Label: View>: View {
    let content: () -> Content
    let label: Label
    private var shotName = ""
    private var title = ""
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var enabled
    @Environment(\.dayMenuParent) private var parent
    @State private var controller = DayMenuController()
    @State private var anchor = DayMenuAnchorBox()
    @State private var inline = DayMenuModel()
    @State private var inlineOpen = false

    init(@ViewBuilder content: @escaping () -> Content, @ViewBuilder label: () -> Label) {
        self.content = content; self.label = label()
    }

    /// ShotMode draws this menu open, inside the window, when it is sent `.pnShotMenu` with this name.
    func shot(_ name: String) -> DayMenu { var c = self; c.shotName = name; return c }

    /// The name of the open list for VoiceOver (the button has its own label at the call site).
    func named(_ name: String) -> DayMenu { var c = self; c.title = name; return c }

    var body: some View {
        if let parent { submenu(parent) } else { button }
    }

    private var button: some View {
        Button { open() } label: { label }
            .background(DayMenuAnchor(box: anchor))
            .overlay(alignment: .bottomTrailing) {
                if inlineOpen {
                    DayMenuSurface(menu: inline, size: nil, scrolls: false, content: content)
                        .shadow(color: .black.opacity(0.18), radius: 14, y: 6)
                        .alignmentGuide(.bottom) { _ in -6 }.fixedSize().zIndex(10)
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: .pnShotMenu)) { n in
                if !shotName.isEmpty, n.object as? String == shotName { inlineOpen = true }
            }
            .onReceive(NotificationCenter.default.publisher(for: .pnShotTab)) { _ in inlineOpen = false }
            .onReceive(NotificationCenter.default.publisher(for: .pnShotPress)) { n in
                // SwiftUI wraps the anchor in a host view: the check names either
                if SheetShots.active, let v = n.object as? NSView, let mine = anchor.view, v === mine || mine.isDescendant(of: v) { open() }
            }
            .onAppear { DayMenuController.start() }
            .onDisappear { controller.close() }
    }

    private func open() {
        guard enabled, let v = anchor.view else { return }
        if controller.isOpen { controller.close(); return }
        controller.show(from: v, label: title.isEmpty ? L("home.more") : title, scheme: scheme, content: content)
    }

    /// Inside an open menu: a row with an arrow that opens the list on its right.
    private func submenu(_ parent: DayMenuModel) -> some View {
        DayMenuRowFrame(sub: true, fire: { id in openSub(id, parent) }) { label }
            .background(DayMenuAnchor(box: anchor))
            .onDisappear { controller.close() }
    }

    private func openSub(_ id: UUID, _ parent: DayMenuModel) {
        guard let v = anchor.view, let pc = parent.controller, !controller.isOpen else { return }
        parent.openSub?.controller.close()
        controller.show(from: v, label: title.isEmpty ? L("home.more") : title, scheme: scheme, parent: pc, content: content)
        parent.openSub = (id, controller)
    }
}

extension DayMenu where Label == Text {
    init(_ title: String, @ViewBuilder content: @escaping () -> Content) {
        self.init(content: content, label: { Text(title) })
        self.title = title
    }
}
