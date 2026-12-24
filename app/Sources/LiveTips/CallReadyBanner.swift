import LiveTipsCore
import SwiftUI

/// 0.24.1 (F6, decision 9): what a start button shows when a call cannot start yet, or only as a transcript: the
/// reason and one way out in place (Install with the loader, Connect AI). The answer is CallEngine.readiness(), the
/// same that AppDelegate.launch applies, so a start from the menu bar, the hot key or Up next behaves the same.
@MainActor
final class CallReadyState: ObservableObject {
    static let shared = CallReadyState()
    @Published var verdict: CallReadiness.Verdict = .ready
    @Published var degraded: [String] = []
    /// PB-343: this Mac's speech is over the bar and the person has not answered yet
    @Published var slow: SpeechModel.SlowNotice?
    private var inFlight = false
    func refresh() {
        guard !inFlight else { return }
        inFlight = true
        let ce = CallEngine.shared
        let speechFile = (SetupWindow.model.appRoot as NSString).appendingPathComponent(SpeechModel.fileName)
        BackgroundIO.pollQueue.async {
            let missing = ce.baseMissing
            let slow = SpeechModel.slowNotice(data: FileManager.default.contents(atPath: speechFile), onBattery: SpeechModelSection.onBattery)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.inFlight = false
                    let c = AIRoute.effective(AppConfigStore.shared.config)
                    let v = CallReadiness.check(missing: missing, connected: AIRoute.connected(), routes: [c.ai.prep, c.ai.tips, c.ai.after])
                    if v != self.verdict { self.verdict = v }
                    let d = CallReadiness.degraded(missing: missing)
                    if d != self.degraded { self.degraded = d }
                    if slow != self.slow { self.slow = slow }
                }
            }
        }
    }
    var blocked: Bool { if case .blocked = verdict { return true }; return false }
}

struct CallReadyBanner: View {
    @ObservedObject var state = CallReadyState.shared
    @ObservedObject var setup = SetupWindow.model

    var body: some View {
        Group {
            // PB-343: before every call that starts, a transcript-only one included (no AI is when speech matters most)
            if let n = SpeechModel.bannerNotice(state.slow, verdict: state.verdict) {
                SlowSpeechNotice(notice: n, setup: setup, duringCall: CallEngine.shared.isRunning) { state.refresh() }
            }
            switch state.verdict {
            case .blocked(let missing):
                card(icon: "exclamationmark.triangle.fill", tint: PN.C.onMe,
                     title: L("ready.blocked.title"),
                     text: L("ready.blocked", ["parts": names(missing)])) {
                    SetupLoader(model: setup, compact: true)
                    HStack(alignment: .top, spacing: 8) {
                        Button(L("preflight.fix")) { SettingsWindow.show(tab: "components") }.buttonStyle(.pnTertiary)     // PB-190
                        if !setup.failureShown { CopyDiagnosticsButton() }     // PB-243: a failed part's loader row has its own
                    }
                }
            case .transcriptOnly(let why):
                card(icon: "waveform", tint: PN.C.text3, title: L("ready.transcript.title"), text: L("ready.transcript.\(why)")) {
                    if why == "tips_missing" {     // PB-190: the Fix button
                        HStack(alignment: .top, spacing: 8) {
                            Button(L("preflight.fix")) { SettingsWindow.show(tab: "components") }.buttonStyle(.pnSecondary)
                            CopyDiagnosticsButton()     // PB-243
                        }
                    } else {
                        Button(L("ready.connectAI")) { SettingsWindow.show(tab: "ai") }.buttonStyle(.pnSecondary)
                    }
                }
            case .ready:
                if !state.degraded.isEmpty {
                    HStack(spacing: 8) {
                        Text(L("ready.degraded", ["parts": names(state.degraded)])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        if !setup.busy { Button(L("setup.installAll")) { Task { await setup.installMissing() } }.buttonStyle(.pnTertiary) }
                        else { SetupLoader(model: setup, showButton: false, compact: true).frame(maxWidth: 260) }
                    }
                }
            }
        }
        .onAppear { state.refresh() }
        .onChange(of: setup.busy) { state.refresh() }
        .periodicTick("call_ready_banner", every: 5) { state.refresh() }
    }

    func names(_ ids: [String]) -> String { ids.compactMap { setup.step($0)?.title }.joined(separator: ", ") }

    func card<A: View>(icon: String, tint: Color, title: String, text: String, @ViewBuilder action: () -> A) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon).foregroundStyle(tint).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                Text(text).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                action()
            }
            Spacer(minLength: 0)
        }
        .padding(12).background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))
    }
}

/// PB-343 (research P-5): the plain notice when the speech model is slower than the bar on this Mac, with one button for
/// the light model (PB-342's rule) and one that keeps the accurate one. Both write the choice to asr_model.json, so the
/// answer is remembered and the notice goes away. Shown in Settings > Components and before a call.
struct SlowSpeechNotice: View {
    let notice: SpeechModel.SlowNotice
    @ObservedObject var setup: SetupModel
    var duringCall: Bool
    var onAnswer: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "tortoise.fill").foregroundStyle(PN.C.onMe).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("cmp.speech.slow.title")).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                    Text(L(notice.key, notice.values)).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 8) {
                Button(L("cmp.speech.slow.useLight", notice.values)) { answer(notice.light) }.buttonStyle(.pnSecondary)
                Button(L("cmp.speech.slow.keep", notice.values)) { answer(notice.keep) }.buttonStyle(.pnTertiary)
            }
            .disabled(duringCall || setup.busy)
            if duringCall { Text(L("comp.afterCall")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
        }
        .padding(12).background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))
    }

    func answer(_ repo: String) {
        guard !CallEngine.shared.isRunning else { return }     // a download and speed test never start during a call
        let path = (setup.appRoot as NSString).appendingPathComponent(SpeechModel.fileName)
        let data = SpeechModel.writing(choice: repo, into: FileManager.default.contents(atPath: path))
        try? data.write(to: URL(fileURLWithPath: path), options: .atomic)
        AppLog.app("speech model choice: \(SpeechModel.label(repo)) (slow notice)")
        onAnswer()
        // a light model that is not on this Mac is downloaded now, a call never fetches it (as the Download button)
        if !SpeechModelSection.installed(repo) { Task { await setup.installOne("whisper"); onAnswer() } }
    }
}

/// PB-343: Settings > Components > Speech model with the notice above it. The section keeps its own copy of the file, so
/// an answer bumps `tick` and the section is rebuilt from the file.
struct SpeechModelBlock: View {
    @ObservedObject var setup: SetupModel
    var duringCall: Bool
    @State private var tick = 0
    @State private var notice: SpeechModel.SlowNotice?

    var body: some View {
        Group {
            if let n = notice {
                Section { SlowSpeechNotice(notice: n, setup: setup, duringCall: duringCall) { tick += 1; load() } }
            }
            SpeechModelSection(setup: setup, duringCall: duringCall).id(tick)     // PB-263
        }
        .onAppear { load() }
    }

    func load() {
        let path = (setup.appRoot as NSString).appendingPathComponent(SpeechModel.fileName)
        notice = SpeechModel.slowNotice(data: FileManager.default.contents(atPath: path), onBattery: SpeechModelSection.onBattery)
        CallReadyState.shared.refresh()
    }
}
