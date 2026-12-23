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
        let off = LiveStatusStore.shared.micMutedFile
        if off != micOff { micOff = off }
    }
    func toggleMic() {
        guard status.state == "recording" else { return }
        micOff.toggle()
        micSentAt = Date()
        app?.toggleMute()
    }

    /// PB-268: Start now from the strip while the call waits in standby (the same control/go as the tips window's Start).
    func startNow() {
        guard status.state == "standby" else { return }
        let go = (CallEngine.shared.appRoot as NSString).appendingPathComponent("control/go")
        DispatchQueue.global(qos: .userInitiated).async { FileManager.default.createFile(atPath: go, contents: Data()) }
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
    /// PB-76: 60 pt in Volya (42 pt targets), 52 pt otherwise
    static var width: CGFloat { PN.isVolya ? 60 : 52 }
    /// a control's tap target and its corner radius (Volya: 42 pt, radius 12)
    private var side: CGFloat { PN.isVolya ? 42 : 36 }
    /// Daybook has its own line, hover and tile; every other style keeps the strip as it was.
    private var day: Bool { PNThemeModel.shared.style == .daybook }
    private var hoverFill: Color { Color.primary.opacity(day ? 0.08 : 0.07) }
    @ObservedObject var model: FloatingCallModel
    @ObservedObject private var recording = CallRecorder.shared
    @State private var hover: String?
    /// PB-137: false only in shot mode's control strip, which is main's strip (no grip) for the reproduction.
    let grip: Bool

    init(model: FloatingCallModel, grip: Bool = true) {
        _model = ObservedObject(wrappedValue: model)
        self.grip = grip
    }

    var body: some View {
        Group {
        VStack(spacing: 4) {
            if grip { gripBar }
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
            Group {     // one child of the VStack (the 10-view limit)
                tipsButton
                if model.status.state == "standby" {      // PB-268: Start now; it asks once the PM has spoken for 30 s
                    control("go", "play.fill", model.status.pmSpeakingInStandby ? "standby.askStart" : "standby.startNow",
                            tint: model.status.pmSpeakingInStandby ? PN.C.pending : PN.C.accent) { model.startNow() }
                }
            }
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
            control("end", "stop.fill", "menubar.endCall", tint: PN.isVolya ? PN.C.text : PN.C.danger) { model.app?.endCall() }
        }
        .padding(.vertical, 8)
        .frame(width: Self.width)
        .foregroundStyle(PN.C.text2)
        .background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.r(16, volya: 16)))
        .overlay(RoundedRectangle(cornerRadius: PN.r(16, volya: 16)).stroke(PN.isVolya || day ? PN.C.frame : Color.primary.opacity(0.12), lineWidth: PN.isVolya ? 2 : day ? 1 : 0.5))
    }
        .trackScreen("floating_controls", o: AnalyticsTracker.shared.callOrg)
    }

    /// PB-137: an explicit drag handle (an AppKit view, StripGripView), so the drag does not depend on SwiftUI letting a
    /// window-background drag through. It sits above the mark and overlaps no button.
    private var gripBar: some View {
        Capsule().fill(day ? PN.C.ruleStrong : Color.primary.opacity(0.25)).frame(width: 22, height: 3)
            .frame(width: Self.width, height: CardGrip.height)
            .overlay(StripGrip())
            .help(L("floating.drag")).accessibilityLabel(L("floating.drag"))
    }

    private var sep: some View { Rectangle().fill(day ? PN.C.rule : Color.primary.opacity(0.1)).frame(width: 26, height: 1).padding(.vertical, 3) }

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
                .frame(width: PN.isVolya ? 42 : day ? side : 38, height: PN.isVolya ? 42 : day ? side : 38)
                .background(RoundedRectangle(cornerRadius: day ? PN.r(10, volya: 12) : PN.r(11, volya: 12)).fill(PN.C.accentFill.opacity(hover == "tips" ? 0.85 : 1)))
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
            .frame(width: side, height: side)
            .background(RoundedRectangle(cornerRadius: PN.r(10, volya: 12)).fill(on ? PN.C.rec.opacity(0.13) : (hover == "rec" ? hoverFill : .clear)))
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
        case "standby": return L(model.status.pmSpeakingInStandby ? "standby.askStart" : "standby.waiting")   // PB-268
        default: return L("floating.starting")
        }
    }

    private func control(_ id: String, _ symbol: String, _ label: String, tint: Color? = nil, size: CGFloat = 14,
                         weight: Font.Weight = .medium, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(PN.sys(size, weight))
                .foregroundStyle(tint ?? PN.C.text2)
                .frame(width: side, height: side)
                .background(RoundedRectangle(cornerRadius: PN.r(10, volya: 12)).fill(tint == PN.C.pending ? PN.C.pendingFill.opacity(0.16) : (hover == id ? hoverFill : .clear)))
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
            if r.kind == "video" { add(L("rec.menu.sourceList"), enabled: r.state != "starting") { r.changeSource(list: true) } }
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
            if r.kind == "video" { Button(L("rec.menu.sourceList")) { r.changeSource(list: true) }.disabled(r.state == "starting") }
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
