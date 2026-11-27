import AppKit
import SwiftUI
import LiveTipsCore

/// Independent of the tips web view: pausing works even after its window was closed.
@MainActor
final class FloatingCallController {
    let model = FloatingCallModel()
    let window: NSPanel

    /// `autosave` is the saved-frame name; shot mode's PB-137 probe passes its own so the user's place is never touched.
    init(app: AppDelegate?, autosave: String = "PacenoteFloatingStrip") {
        model.app = app
        // 2026-11-05 (owner): a narrow vertical strip with the mark on top instead of a wide card with empty space.
        // a new name: the old card's saved frame (348 pt wide) must not size the strip
        window = Self.makePanel(NSHostingView(rootView: FloatingCallControls(model: model)), autosave: autosave)
    }

    static func makePanel(_ host: NSView, autosave: String) -> NSPanel {
        let window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: FloatingCallControls.width, height: 300),
                             styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        window.contentView = host
        window.level = .floating
        window.hidesOnDeactivate = false
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        window.isMovableByWindowBackground = true
        window.isReleasedWhenClosed = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = true
        window.setContentSize(host.fittingSize)
        if let screen = NSScreen.main?.visibleFrame {
            window.setFrameOrigin(NSPoint(x: screen.maxX - FloatingCallControls.width - 16, y: screen.midY - window.frame.height / 2))
        }
        _ = window.setFrameUsingName(autosave)
        _ = window.setFrameAutosaveName(autosave)
        return window
    }

    func refresh(_ status: EngineStatus, config: AppConfig) {
        let live = CallEngine.shared.isRunning || ["recording", "standby", "loading_model"].contains(status.state)
        guard config.floatingCallControls, live else { window.orderOut(nil); return }
        model.status = status
        model.syncMic()
        let fit = (window.contentView as? NSHostingView<FloatingCallControls>)?.fittingSize ?? window.frame.size
        let dragging = NSEvent.pressedMouseButtons & 1 != 0   // PB-137: never move the strip under the user's hand
        if abs(fit.height - window.frame.height) > 0.5, !dragging {      // keep the top edge where it is
            let top = window.frame.maxY
            window.setFrame(NSRect(x: window.frame.minX, y: top - fit.height, width: fit.width, height: fit.height), display: true)
        }
        model.title = CallEngine.shared.renamed ?? (CallEngine.shared.callRequest["title"] as? String) ?? status.project ?? L("app.name")
        // Follow the current call's sharing choice, including changes made in Call settings.
        window.sharingType = model.app?.tips?.window?.sharingType ?? (config.stealthDefault ? .none : .readOnly)
        // Recover a saved position after unplugging a display; a place the user chose on any display is kept.
        let origin = FloatingStripPlacement.origin(frame: window.frame, screens: NSScreen.screens.map(\.visibleFrame),
                                                   main: NSScreen.main?.visibleFrame,
                                                   dragging: dragging)
        if origin != window.frame.origin { window.setFrameOrigin(origin) }
        if !window.isVisible { window.orderFrontRegardless() }
    }
}

@MainActor
final class FloatingCallModel: ObservableObject {
    @Published var status = EngineStatus()
    @Published var title = ""
    weak var app: AppDelegate?
    private var awaitingPause: Bool?
    private var pauseSentAt = Date.distantPast

    var pausePending: Bool {
        awaitingPause != nil && awaitingPause != status.transcriptPaused && Date().timeIntervalSince(pauseSentAt) < 3
    }

    /// 2026-11-10 (owner): mute from the strip. The tips window owns the mic state and writes control/mic_muted,
    /// which the recorder reads; the strip shows that file and toggles through the same path as the menu.
    @Published var micOff = false
    private var micSentAt = Date.distantPast
    private var micFile: String { (CallEngine.shared.appRoot as NSString).appendingPathComponent("control/mic_muted") }
    func syncMic() {
        guard Date().timeIntervalSince(micSentAt) > 2 else { return }   // let the window write the file first
        let off = FileManager.default.fileExists(atPath: micFile)
        if off != micOff { micOff = off }
    }
    func toggleMic() {
        guard status.state == "recording" else { return }
        micOff.toggle()
        micSentAt = Date()
        app?.toggleMute()
    }

    func pauseTranscript() {
        guard status.state == "recording", !pausePending,
              let inbox = status.inboxFile, !inbox.isEmpty else { return }
        let paused = !status.transcriptPaused
        appendLine(jsonLine(["t": nowHMS(), "kind": "setting", "key": "tips_paused", "value": paused ? "on" : "off"]), to: inbox)
        awaitingPause = paused
        pauseSentAt = Date()
        objectWillChange.send()
    }
}

struct FloatingCallControls: View {
    static let width: CGFloat = 52
    @ObservedObject var model: FloatingCallModel
    @ObservedObject private var recording = CallRecorder.shared
    @State private var hover: String?

    var body: some View {
        Group {
        VStack(spacing: 4) {
            grip
            PacenoteSymbol(height: 26, dot: dotColor)
                .frame(width: 36, height: 34)
                .help(model.title + " · " + stateLabel)
                .accessibilityLabel(model.title + ", " + stateLabel)
                .contextMenu {
                    Button(L("floating.disable")) { SettingsWindow.model.config.floatingCallControls = false; model.app?.refresh() }
                    Button(L("menubar.settings")) { model.app?.openSettings() }
                }
            sep
            // 2026-11-05 (owner): Home first but quiet; Tips is the one to find without looking (a filled blue tile)
            control("home", "house", "menubar.home", size: 13, weight: .regular) {
                HomeNav.shared.path = []; HomeNav.shared.followUp = nil
                model.app?.openHome()
            }
            tipsButton
            control("pause", model.status.transcriptPaused ? "play.fill" : "pause.fill",
                    model.status.transcriptPaused ? "floating.resume" : "floating.pause",
                    tint: model.status.transcriptPaused ? PN.C.pending : nil) { model.pauseTranscript() }
                .disabled(model.status.state != "recording" || model.status.inboxFile?.isEmpty != false || model.pausePending)
            control("mic", model.micOff ? "mic.slash.fill" : "mic.fill",
                    model.micOff ? "floating.unmute" : "floating.mute",
                    tint: model.micOff ? PN.C.danger : nil) { model.toggleMic() }
                .disabled(model.status.state != "recording")
            recordButton
            sep
            control("end", "stop.fill", "menubar.endCall", tint: PN.C.danger) { model.app?.endCall() }
        }
        .padding(.vertical, 8)
        .frame(width: Self.width)
        .foregroundStyle(PN.C.text2)
        .background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.r(16)))
        .overlay(RoundedRectangle(cornerRadius: PN.r(16)).stroke(Color.primary.opacity(0.12), lineWidth: 0.5))
    }
        .trackScreen("floating_controls", o: AnalyticsTracker.shared.callOrg)
    }

    /// PB-137: an explicit drag handle (an AppKit view, StripGripView), so the drag does not depend on SwiftUI letting a
    /// window-background drag through. It sits above the mark and overlaps no button.
    private var grip: some View {
        Capsule().fill(Color.primary.opacity(0.25)).frame(width: 22, height: 3)
            .frame(width: Self.width, height: CardGrip.height)
            .overlay(StripGrip())
            .help(L("floating.drag")).accessibilityLabel(L("floating.drag"))
    }

    private var sep: some View { Rectangle().fill(Color.primary.opacity(0.1)).frame(width: 26, height: 1).padding(.vertical, 3) }

    /// Redesign block 4 (handoff, section 3): the mark's dot says the state. Listening: the recording colour;
    /// tips paused: "not ready" orange; no call yet: the mark's own blue. The word is in the tooltip and the label.
    private var dotColor: Color {
        if model.status.transcriptPaused { return PN.C.notready }
        if ["recording", "paused", "starting"].contains(recording.state) || model.status.state == "recording" { return PN.C.rec }
        return PN.C.markDot
    }

    private var tipsButton: some View {
        Button { model.app?.showTips() } label: {
            Image(systemName: "text.bubble.fill").font(PN.sys(15, .semibold))
                .foregroundStyle(PN.C.onAccent)
                .frame(width: 38, height: 38)
                .background(RoundedRectangle(cornerRadius: PN.r(11)).fill(PN.C.accentFill.opacity(hover == "tips" ? 0.85 : 1)))
                .shadow(color: (PN.C.accentFill.opacity(0.35)).opacity(PN.depth), radius: 4, y: 1)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 ? "tips" : (hover == "tips" ? nil : hover) }
        .padding(.vertical, 2)
        .help(L("menubar.showTips")).accessibilityLabel(L("menubar.showTips"))
    }

    /// 2026-11-05 (owner): one button for the recording. Off: what to record. On: pause, another window, stop only the
    /// recording, or end the whole call. An AppKit menu at the pointer: a SwiftUI Menu drew no custom label in the strip.
    private var recordButton: some View {
        let on = ["recording", "paused", "starting"].contains(recording.state)
        return Button { RecordingMenu.pop(app: model.app) } label: {
            ZStack {
                Circle().stroke(on ? PN.C.rec : PN.C.text2, lineWidth: 1.8).frame(width: 15, height: 15)
                Circle().fill(on ? PN.C.rec : PN.C.text2).frame(width: on ? 8 : 6, height: on ? 8 : 6)
                    .opacity(recording.state == "paused" ? 0.4 : 1)
            }
            .frame(width: 36, height: 36)
            .background(RoundedRectangle(cornerRadius: PN.r(10)).fill(on ? PN.C.rec.opacity(0.13) : (hover == "rec" ? Color.primary.opacity(0.07) : .clear)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 ? "rec" : (hover == "rec" ? nil : hover) }
        .disabled(recording.state == "choosing" || model.status.state != "recording" && !on)
        .help(on ? RecordingMenu.label(recording) : L("rec.menu.start"))
        .accessibilityLabel(on ? RecordingMenu.label(recording) : L("rec.menu.start"))
    }

    private var stateLabel: String {
        if model.app?.panel?.model.warning == true { return L("menubar.status.audioFailing") }
        if model.status.transcriptPaused { return L("floating.paused") }
        switch model.status.state {
        case "recording": return L("floating.transcribing")
        case "standby": return L("menubar.status.waiting")
        default: return L("floating.starting")
        }
    }

    private func control(_ id: String, _ symbol: String, _ label: String, tint: Color? = nil, size: CGFloat = 14,
                         weight: Font.Weight = .medium, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(PN.sys(size, weight))
                .foregroundStyle(tint ?? PN.C.text2)
                .frame(width: 36, height: 36)
                .background(RoundedRectangle(cornerRadius: PN.r(10)).fill(tint == PN.C.pending ? PN.C.pendingFill.opacity(0.16) : (hover == id ? Color.primary.opacity(0.07) : .clear)))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).onHover { hover = $0 ? id : (hover == id ? nil : hover) }
        .help(L(label)).accessibilityLabel(L(label))
    }
}

/// 2026-11-05: the recording menu of the floating strip and the menu bar panel (the tips window has its own in HTML).
struct RecordingMenu: View {
    weak var app: AppDelegate?
    @ObservedObject private var r = CallRecorder.shared

    static func label(_ r: CallRecorder) -> String {
        let kind = L(r.kind == "video" ? "rec.kind.video" : "rec.kind.audio")
        let src = r.sourceLabel.isEmpty ? "" : " · " + r.sourceLabel
        switch r.state {
        case "paused": return kind + " · " + L("floating.paused") + src
        case "starting": return kind + " · " + L("floating.starting")
        default: return L("rec.menu.recording", ["kind": kind]) + src
        }
    }

    /// The same items as an AppKit menu at the pointer (the strip and the menu bar panel).
    @MainActor static func pop(app: AppDelegate?) {
        let r = CallRecorder.shared
        let m = NSMenu(); m.autoenablesItems = false
        func add(_ t: String, enabled: Bool = true, _ f: @escaping () -> Void) {
            let i = NSMenuItem(title: t, action: #selector(MenuAction.run(_:)), keyEquivalent: "")
            let a = MenuAction(f); i.target = a; i.representedObject = a; i.isEnabled = enabled; m.addItem(i)
        }
        if ["recording", "paused", "starting"].contains(r.state) {
            let h = NSMenuItem(title: label(r), action: nil, keyEquivalent: ""); h.isEnabled = false; m.addItem(h)
            m.addItem(.separator())
            if r.state == "paused" { add(L("floating.recordingResume")) { r.resume() } }
            else { add(L("floating.recordingPause"), enabled: r.state == "recording") { r.pause() } }
            if r.kind == "video" { add(L("rec.menu.source"), enabled: r.state != "starting") { r.changeSource() } }
            m.addItem(.separator())
            add(L("rec.menu.stopOnly")) { r.stop() }
            add(L("rec.menu.endCall")) { app?.endCall() }
        } else {
            add(L("rec.screen.now")) { r.beginLive(kind: "video") }
            add(L("rec.sound.now")) { r.beginLive(kind: "audio") }
            m.addItem(.separator())
            add(L("rec.menu.settings")) { SettingsWindow.show(tab: "recording") }
        }
        m.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
    }

    var body: some View {
        if ["recording", "paused", "starting"].contains(r.state) {
            Text(Self.label(r))
            Divider()
            if r.state == "paused" { Button(L("floating.recordingResume")) { r.resume() } }
            else { Button(L("floating.recordingPause")) { r.pause() }.disabled(r.state != "recording") }
            if r.kind == "video" { Button(L("rec.menu.source")) { r.changeSource() }.disabled(r.state == "starting") }
            Divider()
            Button(L("rec.menu.stopOnly")) { r.stop() }
            Button(L("rec.menu.endCall")) { app?.endCall() }
        } else {
            Button(L("rec.screen.now")) { r.beginLive(kind: "video") }
            Button(L("rec.sound.now")) { r.beginLive(kind: "audio") }
            Divider()
            Button(L("rec.menu.settings")) { SettingsWindow.show(tab: "recording") }
        }
    }
}

/// A closure as an NSMenuItem target (kept alive by the item's representedObject).
final class MenuAction: NSObject {
    let f: () -> Void
    init(_ f: @escaping () -> Void) { self.f = f }
    @objc func run(_ sender: Any?) { f() }
}

/// The AppKit side of the strip's grip: a transparent view that moves the strip.
struct StripGrip: NSViewRepresentable {
    func makeNSView(context: Context) -> StripGripView { StripGripView() }
    func updateNSView(_ view: StripGripView, context: Context) {}
}

final class StripGripView: NSView {
    /// The grip moves the window itself from the mouse events it gets (no AppKit drag loop), so every drag is the same code
    /// path that shot mode's probe drives with real mouse events, and the buttons never see the drag.
    private var start: (mouse: NSPoint, origin: NSPoint)?
    override var mouseDownCanMoveWindow: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        guard let w = window else { return }
        start = (w.convertPoint(toScreen: event.locationInWindow), w.frame.origin)
    }
    override func mouseDragged(with event: NSEvent) {
        guard let w = window, let s = start else { return }
        let p = w.convertPoint(toScreen: event.locationInWindow)
        w.setFrameOrigin(NSPoint(x: s.origin.x + p.x - s.mouse.x, y: s.origin.y + p.y - s.mouse.y))
    }
    override func mouseUp(with event: NSEvent) {
        start = nil
        if let w = window, !w.frameAutosaveName.isEmpty { w.saveFrame(usingName: w.frameAutosaveName) }   // remembered for the next call
    }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
}
