import SwiftUI
import LiveTipsCore

/// PB-430: the app side of `ComponentsGate`. Every Python tool of the app asks `installed` before it starts; a missing
/// program becomes the one shared sentence, and the place that shows it adds `InstallComponentsButton` (the Setup
/// window, where Home, the menu and Settings > Components install them too). A failed launch is logged by its domain
/// and number only.
enum EngineGate {
    static var sentence: String { L("components.missing") }
    static func isSentence(_ text: String) -> Bool { !text.isEmpty && text == sentence }
    /// File access: call it off the main thread (PB-164); `PrepRunner.start` runs the same rule inline.
    static func installed(_ e: AppConfig.Engine) -> Bool { ComponentsGate.installedOnDisk(python: e.sidecarPython, dir: e.sidecarDir) }
    static var output: [String: Any] { ComponentsGate.output(sentence: sentence) }

    /// A launch that threw: the components sentence when the program is gone, otherwise `fallback`; the log gets the
    /// error's domain and number.
    static func launchFailed(_ what: String, _ error: Error, fallback: String) -> String {
        AppLog.app(ComponentsGate.logLine(what, error))
        return ComponentsGate.isMissingProgram(error) ? sentence : fallback
    }
}

/// PB-430 (part 2): the app side of `NoAIGate`: the components are there, no AI is signed in. One shared sentence; the
/// place that shows it adds `OpenAISettingsButton` (Settings > AI, where the PM signs in or adds a key).
enum AIGate {
    static var sentence: String { L(NoAIGate.textKey) }
    static func isSentence(_ text: String) -> Bool { !text.isEmpty && text == sentence }
    static var output: [String: Any] { NoAIGate.output(sentence: sentence) }
}

/// Opens Settings > AI.
struct OpenAISettingsButton: View {
    var body: some View {
        Button(L(NoAIGate.buttonKey)) { SettingsWindow.show(tab: NoAIGate.settingsTab) }.buttonStyle(.pnSecondary).fixedSize()
    }
}

/// PB-430 (part 2): the components install finished with every required part there; the screens that remember an
/// engine error (the Meeting Sheet's preparation form) check again.
enum ComponentsInstalled {
    static let note = Notification.Name("PacenoteComponentsInstalled")
    static func post() { NotificationCenter.default.post(name: note, object: nil) }
}

/// PB-444: what the demo window shows when its page did not load or its script did not start, instead of an empty
/// window. By the code the demo reads nothing from the components, so it does not offer to install them; the shared Copy diagnostics
/// button carries the app.log line with the reason to support.
struct DemoUnavailableView: View {
    var body: some View {
        VStack(spacing: 14) {
            Text(L("demo.unavailable")).multilineTextAlignment(.center)
            CopyDiagnosticsButton()
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .windowBackgroundColor))
    }
}

/// Opens the components' install (the Setup window).
struct InstallComponentsButton: View {
    var body: some View {
        Button(L("components.install")) { SetupWindow.show() }.buttonStyle(.pnSecondary).fixedSize()
    }
}
