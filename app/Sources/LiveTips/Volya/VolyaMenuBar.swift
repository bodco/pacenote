// Volya layout of the menu bar panel (PB-77, group 1 of Task 4: board MenuBar; handoff spec sections 4, 5 and 8).
// One model: MenuBarModel and the panel's own actions (openPage, start, prepare) run everything; this extension only
// places it. The live call: Recording as a state chip (no running time, as today), Show tips primary with the arrow,
// the recording menu a secondary button, End call a link and never red (4.5). The next call: when as a chip, the state
// chip, one main button and one more. The rows: an icon tile, the title, the shortcut. The menu icon is unchanged (spec 1).

import SwiftUI
import LiveTipsCore

/// Layout numbers of the Volya menu bar panel (spec 3.4, 3.6).
enum VMB {
    static let width: CGFloat = 340
    static let pad: CGFloat = 14
    static let mark: CGFloat = 18
    static let tile: CGFloat = 28
    static let laterLimit = 4
}

extension CallState {
    /// The state chip of a call (spec 4.3: Ready, Needs you, Recording, Off; never colour alone).
    var volyaChip: VChipState {
        switch self {
        case .notReady, .failed, .noBrief: return .needs
        case .ready: return .ready
        case .live: return .rec
        case .preparing, .queued: return .info
        case .recorded, .notTranscribed: return .off
        }
    }
}

extension MenuBarPanel {
    var volyaBody: some View {
        VolyaMenuPage {
            volyaPanelHeader
            AskPanelSection(relayout: { model.app?.panel?.place() })
            NoticePanelSection(relayout: { model.app?.panel?.place() })
            KeyRejectedPanelSection(relayout: { model.app?.panel?.place() })
            if !model.isLive { NoCreditWarnings(compact: true, relayout: { model.app?.panel?.place() }) }
            if model.micMissing {
                VBanner(kind: .warning, text: L("menubar.micMissing"), action: VBannerAction(L("menubar.allowMic")) { model.run { $0.requestMic() } })
            }
            if model.isLive { volyaLiveCard } else { volyaNextCard }
            let rows = model.isLive ? ([model.next].compactMap { $0 } + model.later) : model.later
            if !rows.isEmpty {
                VolyaLabel(text: model.isLive ? L("home.comingUp") : L("home.later"))
                ForEach(Array(rows.prefix(VMB.laterLimit))) { c in
                    Button { openPage(c) } label: {
                        VRow(title: c.title, sub: Self.time(c.startsAt)) { volyaState(c.state) }.contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).help(L("home.openCall.help"))
                }
            }
            VolyaLabel(text: L("app.name"))
            VStack(alignment: .leading, spacing: 0) {
                if model.isLive {
                    if model.isRecording {
                        volyaRow(L("menubar.helpNow"), model.helpKey, icon: "lifepreserver") { $0.helpNow() }
                        volyaRow(L("menubar.pause"), model.pauseKey, icon: "pause") { $0.togglePause() }
                        volyaRow(L("talk.prepareAgain") + "…", "", icon: "arrow.clockwise") { _ in
                            MainActor.assumeIsolated { if let e = LivePrep.openSheet() { CallEngine.shared.notify(e, level: .error) } }
                        }
                    }
                    volyaRow(L("menubar.planCall"), "⌘N", icon: "plus") { $0.startCall() }.keyboardShortcut("n")
                    volyaRow(L("menubar.home"), "⌘0", icon: "house") { $0.openHome() }.keyboardShortcut("0")
                } else {
                    volyaRow(L("menubar.startCall"), "⌘N", icon: "play") { $0.startCall() }.keyboardShortcut("n")
                    if let o = model.continueOffer {        // PB-130: Continue call, only when not live
                        volyaRow(Self.continueTitle(o), "", icon: "arrow.clockwise") { $0.continueCall() }
                            .disabled(!Self.continueReady(o)).help(model.continueTip)
                    }
                    volyaRow(L("menubar.home"), "⌘0", icon: "house") { $0.openHome() }.keyboardShortcut("0")
                    volyaRow(L("tr.window"), "", icon: "waveform") { $0.openTranscribe() }
                    if model.canSendNotion {
                        volyaRow(L("menubar.sendNotion"), "", icon: "arrow.up.doc") { $0.sendToNotion() }.help(model.notionResult)
                    }
                }
            }
            footer
        }
        .onExitCommand { model.close() }
    }

    private var volyaPanelHeader: some View {
        HStack(spacing: VM.gap) {
            PacenoteSymbol(height: VMB.mark).accessibilityLabel(L("app.name"))
            VTitle(text: L("app.name"), size: .section)
            Spacer()
            if CalendarService.shared.hasSource { CalendarRefreshButton(place: "menu_bar") }
            VButton(symbol: "gearshape", accessibilityLabel: L("menubar.settings"), kind: .quiet) { model.run { $0.openSettings() } }
                .keyboardShortcut(",").help(L("menubar.settings") + " ⌘,")
        }
    }

    private func volyaState(_ s: UpNext.PrepState) -> some View {
        let st = CallState.of(s, ai: HomeView.aiReadyNow())
        return VChip(text: st.text, kind: .state(st.volyaChip), small: true)
    }

    @ViewBuilder private var volyaNextCard: some View {
        if let n = model.next {
            VCard {
                HStack(spacing: VM.gap) {
                    VChip(text: L("menubar.upNext", ["relative": Self.relative(n.startsAt), "time": Self.time(n.startsAt)]), kind: .state(.info), small: true)
                    Spacer(minLength: VM.gap)
                    volyaState(n.state)
                }
                Button { openPage(n) } label: { VTitle(text: n.title, size: .section) }
                    .buttonStyle(.plain).help(L("home.openCall.help"))
                if !n.note.isEmpty { VolyaCaption(text: n.note) }
                // PB-163: the prep failure reason, as in the default menu bar and on Home
                if n.state == .failed, let why = n.ahead.model?.prepFailReason {
                    // 2 lines as in the default panel; the full reason in the help
                    VolyaCaption(text: why).lineLimit(2).help(L("home.prepFailedWhy", ["why": why]))
                }
                // the panel is narrow: the two buttons side by side when they fit, else one under the other
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: VM.gap) { volyaNextButtons(n) }
                    VStack(alignment: .leading, spacing: VM.gap) { volyaNextButtons(n) }
                }
            }
        } else {
            VCard {
                VolyaCaption(text: L("menubar.nothingAhead"))
                VButton(L("menubar.startCall"), kind: .primary, arrow: true, height: VM.buttonInline) { model.run { $0.startCall() } }
            }
        }
    }

    /// One main button and one more, by the call's state (the same rule as Home).
    @ViewBuilder private func volyaNextButtons(_ n: MenuBarModel.Call) -> some View {
                    switch CallState.of(n.state, ai: HomeView.aiReadyNow()) {
                    case .noBrief:
                        VButton(L("home.startCall"), kind: .primary, arrow: true, height: VM.buttonInline) { start(n) }.keyboardShortcut(.defaultAction)
                        VButton(L("home.connectClaude"), kind: .secondary, height: VM.buttonInline) { model.run { _ in SettingsWindow.show(tab: "ai") } }
                    case .ready:
                        VButton(L("home.startCall"), kind: .primary, arrow: true, height: VM.buttonInline) { start(n) }.keyboardShortcut(.defaultAction)
                        VButton(L("talk.prepareAgain"), kind: .secondary, height: VM.buttonInline) { prepare(n) }
                    case .preparing, .queued:
                        VButton(L("home.startCall"), kind: .primary, arrow: true, height: VM.buttonInline) { start(n) }.keyboardShortcut(.defaultAction)
                    default:
                        VButton(L("home.getReady"), kind: .primary, arrow: true, height: VM.buttonInline) { prepare(n) }.keyboardShortcut(.defaultAction)
                        VButton(L("home.startWithout"), kind: .secondary, height: VM.buttonInline) { start(n) }
                    }
    }

    private var volyaLiveCard: some View {
        let recOn = ["recording", "paused", "starting"].contains(recording.state)
        let (txt, chip): (String, VChipState) = model.warning ? (L("menubar.status.audioFailing"), .error)
            : !model.isRecording ? (model.statusLine.isEmpty ? L("floating.starting") : model.statusLine, .off)
            : recOn ? (RecordingMenu.label(recording), .rec) : (L("floating.transcribing"), .info)
        return VCard {
            VChip(text: txt, kind: .state(chip), small: true)
            VTitle(text: model.liveTitle, size: .section)
            if !model.warning, let f = model.liveFile, !model.liveProject.isEmpty {
                HStack(spacing: VM.tight) {
                    VButton(model.liveProject, kind: .link, symbol: "chevron.down", height: VM.buttonInline) { model.run { _ in ReassignPanel.show(file: f) } }
                        .help(L("reassign.help"))
                    if !model.liveCallLine.isEmpty { VolyaCaption(text: "· " + model.liveCallLine) }
                }
            } else if !model.warning, !model.liveLine.isEmpty {
                VolyaCaption(text: model.liveLine)
            }
            // three buttons in a 340 pt panel: one row when they fit, else Show tips and the recording above, End call under
            ViewThatFits(in: .horizontal) {
                HStack(spacing: VM.gap) { volyaLiveButtons(recOn); volyaEndCall }
                VStack(alignment: .leading, spacing: VM.gap) { HStack(spacing: VM.gap) { volyaLiveButtons(recOn) }; volyaEndCall }
            }
        }
    }

    @ViewBuilder private func volyaLiveButtons(_ recOn: Bool) -> some View {
        VButton(L("menubar.showTips"), kind: .primary, arrow: true, height: VM.buttonInline) { model.run { $0.showTips() } }
            .keyboardShortcut(.defaultAction)
        VButton(L(recOn ? "rec.short.on" : "rec.short.off"), kind: .secondary, symbol: recOn ? "record.circle.fill" : "record.circle",
                height: VM.buttonInline) { RecordingMenu.pop(app: model.app) }
            .disabled(recording.state == "choosing" || !model.isRecording && !recOn)
    }

    /// End call asks first, here in the panel (0.26.0: inline, no alert); a link, never red (spec 4.5).
    private var volyaEndCall: some View {
        VButton(L("menubar.endCall"), kind: .link, height: VM.buttonInline) { model.app?.askEndCall(from: .panel) }
    }

    private func volyaRow(_ title: String, _ key: String, icon: String, _ action: @escaping (AppDelegate) -> Void) -> some View {
        Button { model.run(action) } label: {
            HStack(spacing: VM.gap) {
                VTile(content: .icon(icon), size: VMB.tile)
                VRow(title: title, showsDivider: false) { if !key.isEmpty { VolyaCaption(text: key) } }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// The panel's ground: the page colour, the window radius, a 2 pt frame (spec 3.4), page padding.
struct VolyaMenuPage<Content: View>: View {
    @ViewBuilder var content: () -> Content
    @Environment(\.volya) private var v

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: v.t.radiusWindow, style: .continuous)
        VStack(alignment: .leading, spacing: VM.gap, content: content)
            .padding(VMB.pad)
            .frame(width: VMB.width)
            .background(shape.fill(Color(pnHex: v.t.bg)))
            .overlay(shape.strokeBorder(v.frame, lineWidth: v.t.border))
    }
}

/// A section label (spec 3.5: Inter 600, 12, tracking 0.06 em; the copy keeps its own case).
struct VolyaLabel: View {
    let text: String
    @Environment(\.volya) private var v

    var body: some View {
        Text(text).font(v.t.font(.text, VM.label, .semibold)).tracking(v.t.lblTrack * VM.label).foregroundStyle(v.ink3)
            .padding(.top, VM.gap).accessibilityAddTraits(.isHeader)
    }
}
