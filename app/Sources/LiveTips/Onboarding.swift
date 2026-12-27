import AppKit
import AVFoundation
import LiveTipsCore
import SwiftUI

/// First-run onboarding (2026-10-26, owner: "like Fireflies"): one window, one question per screen,
/// a progress line on top, Back and Continue. Everything here can be changed later in Settings.
/// 0.16.0 (D3): seven steps. Welcome (the three moments of a call), Permissions, Folder, AI with the fallback chain,
/// What to install (required parts locked, optional ones unticked), Your calls (new: Quick or Expert, tips, recording,
/// consent; it only sets what Settings already has), Ready with a practice call.
/// INT S3: an optional "Connect your tools" step before Ready (Google calendars, Notion, HubSpot), with Skip.
@MainActor
final class OnboardingModel: ObservableObject {
    enum Step: Int, CaseIterable { case welcome, permissions, folder, ai, install, calls, tools, done }
    /// 0.24.1 (F2): the step is saved, so an unfinished onboarding opens where it was left after a restart.
    static let stepKey = "onboardingStep"
    @Published var step: Step = .welcome {
        didSet {
            UserDefaults.standard.set(step.rawValue, forKey: Self.stepKey)
            if step != oldValue { AppLog.app("onboarding: step \(step)") }
            // PB-206: only the permissions and calls steps ask for Screen Recording; leaving them ends the wait for a prompt
            if !ScreenGrantRelaunch.keepsArmed(stepRaw: step.rawValue, permissions: Step.permissions.rawValue, calls: Step.calls.rawValue) { ScreenGrantFlow.disarm() }
        }
    }
    // PB-2: the shot modes draw the permissions as granted, the same on every Mac and every run.
    @Published var micState = ShotDemo.active ? AVAuthorizationStatus.authorized : AVCaptureDevice.authorizationStatus(for: .audio)
    /// true granted, false denied, nil not asked yet (or macOS does not say).
    @Published var sysAudio: Bool? = ShotDemo.active ? true : SystemAudioPermission.granted()
    /// 0.9.5: Screen Recording, for call recordings with the screen (optional; asked here so a recording never asks mid-call)
    @Published var screen = ShotDemo.active ? true : ScreenPermission.granted()
    @Published var folderError = ""      // PB-208: why the default projects folder could not be made
    @Published var apiKey = ""
    @Published var notionToken = ""
    @Published var keyNote = ""
    @Published var notionNote = ""
    @Published var picked: Set<String> = []
    let settings = SettingsWindow.model
    let setup = SetupWindow.model

    var progress: Double { Double(step.rawValue) / Double(Step.allCases.count - 1) }

    func next() { UsageLog.log("onboarding_step", ["step": "\(step)", "skipped": false]); if let s = Step(rawValue: step.rawValue + 1) { step = s } }
    func skip() { UsageLog.log("onboarding_step", ["step": "\(step)", "skipped": true]); if let s = Step(rawValue: step.rawValue + 1) { step = s } }
    func back() { if let s = Step(rawValue: step.rawValue - 1) { step = s } }

    func askMic() {
        AVCaptureDevice.requestAccess(for: .audio) { _ in
            DispatchQueue.main.async { self.micState = AVCaptureDevice.authorizationStatus(for: .audio) }
        }
    }

    func refreshPermissions() {
        guard !ShotDemo.active else { return }
        micState = AVCaptureDevice.authorizationStatus(for: .audio)
        sysAudio = SystemAudioPermission.granted()
        screen = ScreenPermission.granted()
        if screen { ScreenGrantFlow.disarm() }      // PB-206: granted while the app is alive, nothing to relaunch
    }

    /// Asks macOS now (the same prompt as on the first call); when it was refused, opens System Settings.
    func askSystemAudio() {
        if sysAudio == false || !SystemAudioPermission.request({ _ in self.refreshPermissions() }) { openSystemAudioSettings() }
    }

    func openSystemAudioSettings() {
        for s in ["x-apple.systempreferences:com.apple.preference.security?Privacy_AudioCapture",
                  "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"] {
            if let u = URL(string: s), NSWorkspace.shared.open(u) { break }
        }
    }

    /// PB-208: an empty work folder becomes ~/work (when it exists) or a new "~/Pacenote Projects". Runs when the step
    /// is shown (also when onboarding reopens on it, where onChange(of: step) never fires) and again on Continue.
    func defaultWorkFolder() {
        guard !ShotDemo.active else { return }
        let fm = FileManager.default
        let o = DefaultProjectsFolder.resolve(current: settings.config.workRoot, home: NSHomeDirectory(),
                                              exists: { fm.fileExists(atPath: $0) },
                                              create: { try fm.createDirectory(atPath: $0, withIntermediateDirectories: true) })
        if !o.workRoot.isEmpty, o.workRoot != settings.config.workRoot { settings.config.workRoot = o.workRoot }
        folderError = o.error ?? ""
        if let e = o.error { AppLog.app("onboarding: default projects folder not created: \(e)") }
    }

    func chooseWorkFolder() {
        if let d = settings.chooseFolder(L("onboarding.folder.chooseMessage")) {
            settings.config.workRoot = d.replacingOccurrences(of: NSHomeDirectory(), with: "~")
            picked = []
        }
    }

    /// Adds the picked candidate workspaces, then scans: projects become every subfolder of a workspace.
    func applyFolders() {
        for d in picked { settings.addWorkspace(d) }
        settings.scanFolders()
    }

    func saveKey() {
        let v = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !v.isEmpty else { return }
        settings.save(.claudeAPIKey, v)
        apiKey = ""
        keyNote = L("onboarding.keySaved")
    }

    func saveNotion() {
        let v = notionToken.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !v.isEmpty else { return }
        settings.save(.notionToken, v)
        notionToken = ""
        notionNote = L("onboarding.keySaved")
    }
}

struct OnboardingView: View {
    @ObservedObject var m: OnboardingModel
    @State private var tree: [String] = []      // 0.8.7 (L3): the tree made by "Create the structure for me"
    @State private var provider = "claude"       // 0.9.0 (owner): Claude or ChatGPT, as in Settings > AI
    @StateObject private var installChoice = ChecklistChoice()      // PB-9 fix round 7: the list and its footer action
    @ObservedObject var settings: SettingsModel
    @ObservedObject var setup: SetupModel
    @ObservedObject var cal = CalendarService.shared
    @ObservedObject var sig = AppSignature.shared
    var close: () -> Void
    @Environment(\.pnTheme) private var t

    init(m: OnboardingModel, close: @escaping () -> Void) {
        self.m = m; self.settings = m.settings; self.setup = m.setup; self.close = close
    }

    var appVersion: String { Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0.8" }

    var body: some View {
        Group {
        VStack(spacing: 0) {
            // PB-9 (R6): the layout of the service windows (ServiceLayout.swift): the progress line, a left-aligned head
            // in the style's display face with the step as its meta line, flat blocks, the buttons on a footer rule.
            ServiceProgress(value: m.progress)
                .animation(.easeInOut(duration: 0.25), value: m.step)
            VStack(alignment: .leading, spacing: 14) {      // PB-9 fix round 7: one grid; What to install scrolls above the footer
                HStack {
                    if ![.welcome, .permissions, .done].contains(m.step) {
                        Button { m.back() } label: { Image(systemName: "arrow.left") }.buttonStyle(.borderless).accessibilityLabel(L("onboarding.back"))
                    } else { Color.clear.frame(width: 16, height: 16) }
                    Spacer()
                    if m.step != .done { Button(L("onb.later")) { close() }.buttonStyle(.pnTertiary) } else { Color.clear.frame(width: 16, height: 16) }
                }
                if m.step == .done {
                    Image(nsImage: Brand.appIcon).resizable().interpolation(.high).frame(width: 64, height: 64).accessibilityHidden(true)
                } else if let logo = logo {
                    IconTile(symbol: "sparkles", image: logo)
                }
                ServiceHead(meta: m.step == .welcome ? "" : L("onb.stepOf", ["n": "\(m.step.rawValue)", "total": "\(OnboardingModel.Step.allCases.count - 1)"]),
                            title: title, sub: subtitle, note: note)
                if m.step == .folder {      // smoke 15.11: What to install scrolls too, so a long language never clips the header
                    content.frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    ScrollView { content.frame(maxWidth: .infinity, alignment: .leading) }.scrollBounceBehavior(.basedOnSize)
                }
                Spacer(minLength: 0)
                // PB-9 fix round 7 (owner 04.12): an install error or the loader is a banner above the footer, so the
                // primary button keeps its slot on every step, in every style.
                footerBanner
                ServiceFooter {
                    HStack(spacing: 10) {
                        if m.step == .install {
                            // What to install: its summary and button fill the row (its own Spacer), the button in the
                            // same footer slot as Continue
                            ComponentsChecklistAction(provider: provider, choice: installChoice) { m.next() }
                        } else {
                            Spacer()
                            if m.step == .done {
                                Button(L("onb.done.home")) { finish(); (NSApp.delegate as? AppDelegate)?.openHome() }.buttonStyle(.pnSecondary)
                            }
                            Button { primary() } label: { Text(primaryLabel).frame(minWidth: 200) }
                                .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                        }
                    }
                    installFooter
                }
            }
            .padding(.horizontal, 32).padding(.vertical, 16)
        }
        .frame(width: 760, height: 680)
        .background(PN.C.bg)
        .onReceive(Timer.publish(every: 2, on: .main, in: .common).autoconnect()) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("onboarding_permissions")); defer { span.end() }
            if m.step == .permissions { m.refreshPermissions() }
        }
        .onAppear { if m.step.rawValue >= OnboardingModel.Step.permissions.rawValue { checkComponents() } }
        .onChange(of: m.step) {
            if m.step == .permissions { m.refreshPermissions(); checkComponents() }
            if m.step == .folder { m.defaultWorkFolder() }
            if m.step == .install { installChoice.reset() }      // PB-9 fix round 7: a fresh choice, as before
        }
    }
        .trackScreen("onboarding", sub: "\(m.step)")
    }

    func checkComponents() {
        guard !setup.busy else { return }
        Task { await setup.checkAll() }
    }

    /// PB-9 fix round 7: the install error (no Python, a part failed) or the loader, as a banner over the footer rule.
    /// Not on the welcome step (nothing is checked there yet), as before.
    @ViewBuilder var footerBanner: some View {
        let failed = setup.steps.contains { $0.state == .failed }
        if m.step == .welcome {
            EmptyView()
        } else if m.step == .install {
            // the loader the list had (Install all, Retry, cancelled), moved out of the list to the same banner place
            SetupLoader(model: setup, problemBlock: true)
        } else if setup.pythonMissing && !setup.busy {
            // 0.8.7 (L3.5): without Python nothing else installs; say how to get it. PB-9: on the error block.
            ServiceProblem {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(PN.C.onMe)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(L("setup.python.missing")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text)
                        PythonInstallHint()
                        Button(L("about.components.check")) { checkComponents() }.buttonStyle(.pnTertiary)
                    }
                }
            }
        } else if failed || setup.busy {
            // 0.24.1 (F1): the one loader (part, MB, percent, time left; what failed with Retry)
            HStack(alignment: .top, spacing: 8) {
                SetupLoader(model: setup, showButton: false, compact: true, problemBlock: true).frame(maxWidth: .infinity)
                if failed && !setup.busy { Button(L("onboarding.install.details")) { SetupWindow.show() }.buttonStyle(.pnTertiary) }
            }
        }
    }

    /// One line of progress at the bottom, on every step and in every style; the parts themselves are on step 5 and in
    /// Settings > Components. An error is the banner above (footerBanner), so the footer keeps its height.
    @ViewBuilder var installFooter: some View {
        let total = setup.steps.filter { !$0.optional }.count
        let done = setup.steps.filter { !$0.optional && $0.state == .ok }.count
        let banner = setup.busy || setup.pythonMissing || setup.steps.contains { $0.state == .failed }
        if m.step == .welcome {
            Text(L("onb.changeLater")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } else if banner {
            // the banner above says what is wrong or running; no second progress line under it
            Text(L("onboarding.changeLater")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } else if done < total && done > 0 {
            HStack(spacing: 8) {
                ProgressView(value: Double(done), total: Double(max(total, 1))).frame(width: 160).tint(PN.C.brand)
                Text(L("onboarding.install.progress", ["done": "\(done)", "total": "\(total)"])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        } else if total > 0 && done == total {
            Label(L("onboarding.install.ready"), systemImage: "checkmark.circle").font(PN.Font.caption).foregroundStyle(PN.C.text3)
        } else if t.style != .daybook {
            Text(L("onboarding.changeLater")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        }
    }

    /// The installed Claude app's own icon on the AI step (Claude chosen).
    var logo: NSImage? { m.step == .ai && provider == "claude" ? AppLogo.claude : nil }

    var title: String {
        switch m.step {
        case .welcome: return L("onb.welcome.title")
        case .permissions: return L("onboarding.permissions.title")
        case .folder: return L("onboarding.folder.title")
        case .ai: return L("onboarding.claude.title")
        case .install: return L("onb.install.title")
        case .calls: return L("onb.calls.title")
        case .tools: return L("onb.tools.title")
        case .done: return L("onboarding.done.title")
        }
    }

    /// The small print of a step that Daybook keeps behind the "?" of the title.
    var note: String {
        switch m.step {
        case .folder: return L("onboarding.folder.why")
        case .calls: return L("onb.calls.foot")
        case .tools: return L("onb.tools.foot")
        default: return ""
        }
    }

    var subtitle: String {
        switch m.step {
        case .welcome: return L("onb.welcome.body")
        case .permissions: return L("onboarding.permissions.body")
        case .folder: return L("onboarding.folder.body")
        case .ai: return L("onb.ai.body")
        case .install: return L("onb.install.body")
        case .calls: return L("onb.calls.body")
        case .tools: return L("onb.tools.body")
        case .done: return L("onb.done.body")
        }
    }

    @ViewBuilder var content: some View {
        switch m.step {
        case .welcome:
            VStack(alignment: t.style == .daybook ? .leading : .center, spacing: 12) {
                HStack(alignment: .top, spacing: 14) {
                    beat("doc.text", "before")
                    beat("waveform", "during")
                    beat("checklist", "after")
                }
                Text(L("onb.welcome.audio")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                SystemCheckView()      // PB-205: macOS, Apple Silicon and the helper probe before anything installs
                // 2026-10-29 (owner): while the beta is not notarized, say why macOS asked for "Open Anyway" and that an
                // update may ask again. Shown only when this copy is not notarized.
                if sig.kind == .developer || sig.kind == .unsigned {
                    ServiceCard(section: false) {
                        HStack(alignment: .top, spacing: 10) {
                            Image(systemName: "checkmark.shield").foregroundStyle(PN.C.onMe)
                            VStack(alignment: .leading, spacing: 4) {
                                Text(L("onboarding.unsigned.title")).font(PN.Font.body.weight(.semibold))
                                Text(L("onboarding.unsigned.body")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                            }
                            Spacer(minLength: 0)
                        }
                    }
                }
            }
            .onAppear { sig.check() }
        case .permissions:
            PermissionsStep(m: m)      // PB-207: live status per permission and the exact Settings pane
        case .folder:
            VStack(alignment: .leading, spacing: 10) {
                ServiceCard(section: false) {
                    HStack {
                        Image(systemName: "folder").foregroundStyle(PN.C.text3)
                        // PB-9 fix round 7: the shot modes show a neutral example folder, never the rendering Mac's own
                        Text(settings.config.workRoot.isEmpty ? L("onboarding.folder.none")
                             : ServiceLayoutRules.shownFolder(settings.config.workRoot, shot: ShotDemo.active)).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Button(settings.config.workRoot.isEmpty ? L("onboarding.folder.choose") : L("onboarding.folder.change")) { m.chooseWorkFolder() }
                            .buttonStyle(.pnSecondary)
                    }
                }
                // PB-208: one sentence on what this folder is; and the reason when it could not be made
                if t.style != .daybook {
                    Text(L("onboarding.folder.why")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !m.folderError.isEmpty {
                    Text(L("onboarding.folder.error", ["e": m.folderError])).font(PN.Font.caption).foregroundStyle(PN.C.pending)
                        .fixedSize(horizontal: false, vertical: true)
                }
                let cands = settings.folderCandidates
                if !cands.isEmpty {
                    Text(L("onboarding.folder.workspaces")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    ForEach(cands, id: \.dir) { c in
                        Toggle(isOn: Binding(get: { m.picked.contains(c.dir) },
                                             set: { if $0 { m.picked.insert(c.dir) } else { m.picked.remove(c.dir) }; m.applyFolders() })) {
                            Text((c.dir as NSString).lastPathComponent + "  ·  " + L("onboarding.folder.projectFolders", ["n": "\(c.projects)"]))
                        }
                        .toggleStyle(.pnCheckbox)
                    }
                }
                // Merged with the projects step (spec 7): the projects found, ticked = active.
                if !settings.registry.projects.isEmpty {
                    Text(L("onboarding.projects.title")).font(PN.Font.caption).foregroundStyle(PN.C.text3).padding(.top, 4)
                    ScrollView {
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(settings.registry.projects, id: \.slug) { p in projectToggle(p.slug) }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: 170)
                } else if !settings.config.workRoot.isEmpty {
                    Text(L("onboarding.folder.empty")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    // 0.8.7 (L3): one click makes work / workspace / project
                    HStack(alignment: .top, spacing: 14) {
                        Button(L("onb.tree.create")) {
                            if let t = try? WorkTree.create(root: settings.config.workRoot) { tree = t; settings.rescanWorkspaces(); m.applyFolders() }
                        }.buttonStyle(.pnSecondary)
                        Text((tree.isEmpty ? ["work/", "  My workspace/", "    First project/"] : tree).joined(separator: "\n"))
                            .font(PN.Font.caption.monospaced()).foregroundStyle(PN.C.text3)
                    }
                    Text(L("onb.tree.hint")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
            }
            .onAppear { m.defaultWorkFolder(); if !settings.config.workRoot.isEmpty { m.applyFolders() } }
            .onChange(of: settings.config.workRoot) { m.applyFolders() }
        case .ai:
            VStack(spacing: 10) {
                aiAccess
                OnboardingAIChain(provider: provider)
            }
        case .install:
            // PB-9 fix round 7: the action row is in the footer slot and the loader in the banner above it
            ComponentsChecklistList(provider: provider, choice: installChoice, footerAction: true) { m.next() }
        case .calls:
            OnboardingCallsStep(settings: settings)
        case .tools:
            OnboardingToolsStep(settings: settings)
        case .done:
            VStack(spacing: 10) {
                ServiceCard(padding: 0) {
                    HStack(spacing: 10) {
                        Image(nsImage: Brand.menuBarImage(recording: false))
                            .padding(6).background(RoundedRectangle(cornerRadius: PN.r(6)).fill(PN.C.surface2))
                        Text(L("onb.done.menubar")).font(PN.Font.body).foregroundStyle(PN.C.text)
                        Spacer()
                    }
                    .padding(.vertical, 10)
                    Divider()
                    keyRow(L("onb.done.keyHelp"), HotKeys.shared.combo(.help).display)
                    Divider()
                    keyRow(L("onb.done.keyTips"), HotKeys.shared.combo(.proactive).display)
                    Divider()
                    OnboardingTelemetryRow().padding(.vertical, 10)          // 0.10.1 (A6, D15): on by default, said here with the switch
                }
                Text(L("onb.done.practice")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// Claude or ChatGPT, as before 0.16 (the provider row, the API key behind a disclosure, ChatGPT through Codex).
    @ViewBuilder var aiAccess: some View {
        VStack(alignment: t.style == .daybook ? .leading : .center, spacing: 8) {
            PNSegmented(selection: $provider, options: [
                ("claude", "Claude"),
                ("chatgpt", "ChatGPT")
            ]).labelsHidden().frame(maxWidth: 280)
            if provider == "claude" {
            // 0.24.1 (F1, decision 10): Claude Code is installed when the account is connected, then the sign-in runs
            // from the app (no Terminal). With an API key nothing is installed: the app talks to the API itself.
            AccountConnectRow(kind: "claude")
            // 0.8.7 (L3): 1) the account (above), 2) an API key behind a disclosure, 3) continue without Claude, said honestly
            // PB-209: the key field is always visible (it was folded away and testers did not find it), one sentence says what to choose
            VStack(alignment: .leading, spacing: 6) {
            if t.style == .daybook {
                HStack(spacing: 4) { Text(L("onb.claude.haveKey")).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text); DayHint(text: L("onb.claude.keyChoose")) }
            } else {
                Text(L("onb.claude.haveKey")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
                Text(L("onb.claude.keyChoose")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                SecureField("", text: $m.apiKey, prompt: dayNoPrompt(settings.isSet(.claudeAPIKey) ? L("onboarding.claude.saved") : "sk-ant-…"))
                    .modifier(DaySetEmptyHint(text: settings.isSet(.claudeAPIKey) ? L("onboarding.claude.saved") : "sk-ant-…", empty: m.apiKey.isEmpty, side: .leading))
                    .serviceField()      // PB-9 (R6): the field frame of the service windows
                Button(L("common.save")) { m.saveKey() }.buttonStyle(.pnSecondary).disabled(m.apiKey.isEmpty)
            }
            keyState(settings.keyState[.claudeAPIKey], fallback: m.keyNote)
            Link(L("onboarding.claude.getKey"), destination: URL(string: "https://console.anthropic.com/settings/keys")!).font(PN.Font.caption)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            } else {
            // 0.24.1 (F3): what is connected becomes the default of every job; no "Use ChatGPT for everything" buttons.
            AccountConnectRow(kind: "codex")
            KeyRow(title: L("keys.openai.title"), hint: L("keys.openai.hint"), key: .openaiAPIKey, model: settings)
            }
            if AIRoute.connected().subtracting([AIRoute.local]).isEmpty {
                Text(L("onb.claude.without")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func beat(_ symbol: String, _ id: String) -> some View {
        ServiceCard(padding: 14) {
            VStack(alignment: .leading, spacing: 4) {
                Image(systemName: symbol).font(PN.sys(18)).foregroundStyle(PN.C.accent).accessibilityHidden(true)
                Text(daySentence(L("onb.beat.\(id).when"))).pnLabel().foregroundStyle(PN.C.text3).padding(.top, 4)
                Text(L("onb.beat.\(id).head")).daySection().foregroundStyle(PN.C.text)
                Text(L("onb.beat.\(id).body", ["help": HotKeys.shared.combo(.help).display])).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, minHeight: 130, alignment: .topLeading)
        }
        .accessibilityElement(children: .combine)
    }

    func keyRow(_ action: String, _ keys: String) -> some View {
        HStack {
            Text(action).foregroundStyle(PN.C.text)
            Spacer()
            Text(keys).font(PN.Font.caption.monospaced()).foregroundStyle(PN.C.text2)
                .padding(.horizontal, 6).padding(.vertical, 2).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: PN.r(6)))
        }
        .padding(.vertical, 10)
    }

    var primaryLabel: String {
        switch m.step {
        case .welcome: return L("onb.welcome.cta")
        case .ai: return AIRoute.connected().subtracting([AIRoute.local]).isEmpty ? L("onboarding.claude.continueNoKey") : L("common.continue")
        case .done: return L("onb.done.practiceCta")
        case .tools: return OnboardingToolsStep.anyConnected ? L("common.continue") : L("onb.tools.skip")
        default: return L("common.continue")
        }
    }

    func primary() {
        switch m.step {
        case .folder: m.defaultWorkFolder(); m.applyFolders(); SampleProjectMaker.makeOnce(settings); m.next()   // 0.17.0 (5.1)
        case .tools: OnboardingToolsStep.anyConnected ? m.next() : m.skip()               // INT S3: optional
        case .done:
            finish(storageScreen: false)
            UsageLog.log("practice_call", ["from": "onboarding"])
            (NSApp.delegate as? AppDelegate)?.showDemo()     // the tips window on a sample call, nothing recorded or saved
        default: m.next()
        }
    }

    /// Done: the onboarding never comes back by itself, and What's new for this version is not shown to a new person.
    func finish(storageScreen: Bool = true) {
        let wasOnboarded = StorageFirstRunWindow.onboarded      // PB-122 app-T4: read before "done" is set
        UserDefaults.standard.set(true, forKey: "onboardingDone")
        AppLog.app("onboarding: done")
        if !settings.config.workRoot.isEmpty { SampleProjectMaker.makeOnce(settings) }    // 0.17.0 (5.1)
        WhatsNewStore.markSeen()
        close()
        // PB-122 app-T4 (flag sx3 only): the storage first-start screen, M2 preselected for a new account; not over a practice call
        StorageFirstRunWindow.afterOnboarding(onboardedBefore: wasOnboarded, show: storageScreen)
    }

    func projectToggle(_ slug: String) -> some View {
        Group {
            if let i = settings.registry.projects.firstIndex(where: { $0.slug == slug }) {
                Toggle(isOn: Binding(get: { settings.registry.projects[i].status != "archived" },
                                     set: { settings.registry.projects[i].status = $0 ? "active" : "archived" })) {
                    Text(settings.registry.projects[i].name)
                }
                .toggleStyle(.pnCheckbox)
            }
        }
    }

    func permissionRow(_ icon: String, _ t: String, ok: Bool, button: String, note: String = "", action: @escaping () -> Void) -> some View {
        ServiceCard(section: false) {      // PB-9 (R6): a row of the list under a rule (a white card in Volya)
            HStack(spacing: 12) {
                Image(systemName: icon).frame(width: 22).foregroundStyle(PN.C.accent)
                VStack(alignment: .leading, spacing: 2) {
                    Text(t).foregroundStyle(PN.C.text)
                    if !note.isEmpty { Text(note).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                }
                Spacer()
                if ok { Image(systemName: "checkmark").foregroundStyle(PN.C.turn).accessibilityLabel(L("common.works")) }
                else { Button(button, action: action).buttonStyle(.pnSecondary) }
            }
        }
    }

    @ViewBuilder func keyState(_ s: KeyState?, fallback: String) -> some View {
        switch s ?? .notSet {
        case .ok(let msg): Label(msg.isEmpty ? L("common.works") : msg, systemImage: "checkmark.circle.fill").foregroundStyle(PN.C.turn).font(PN.Font.caption)
        case .failed(let msg): Label(msg, systemImage: "xmark.circle.fill").foregroundStyle(PN.C.danger).font(PN.Font.caption)
        case .testing: Label(L("common.checking"), systemImage: "hourglass").foregroundStyle(PN.C.text3).font(PN.Font.caption)
        default: Text(fallback).font(PN.Font.caption).foregroundStyle(PN.C.text3)
        }
    }
}

/// 0.16.0 (D3, step 4): "If your AI is out". The order Pacenote tries when the chosen AI is out of limit, offline or
/// too slow: 1 the chosen provider, 2 the other one, 3 the model on this Mac, 4 the rules only. What is not
/// connected is grey with the reason. The real order and the AI per job: Settings > AI.
struct OnboardingAIChain: View {
    let provider: String
    @ObservedObject var oc = OptionalComponents.shared

    struct Link: Identifiable { let id: String; let label: String; let note: String; let on: Bool }

    var links: [Link] {
        let c = AIRoute.connected()
        let claude = c.contains(AIRoute.code) || c.contains(AIRoute.api)
        let gpt = c.contains(AIRoute.codex) || c.contains(AIRoute.openai)
        let first = provider == "claude" ? ("Claude", claude) : ("ChatGPT", gpt)
        let second = provider == "claude" ? ("ChatGPT", gpt) : ("Claude", claude)
        let local = c.contains(AIRoute.local)
        return [Link(id: "1", label: first.0, note: L(first.1 ? "ai.chain.connected" : "ai.chain.notConnected"), on: first.1),
                Link(id: "2", label: second.0, note: L(second.1 ? "ai.chain.connected" : "ai.chain.notConnected"), on: second.1),
                Link(id: "3", label: L("onb.chain.local"), note: L(local ? "ai.chain.connected" : "onb.chain.notInstalled"), on: local),
                Link(id: "4", label: L("onb.chain.rules"), note: L("onb.chain.always"), on: true)]
    }

    var body: some View {
        ServiceCard(padding: 14) { chain }      // PB-9 (R6): a flat block (a white card in Volya)
    }

    var chain: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L("onb.chain.title")).daySection().foregroundStyle(PN.C.text)
            Text(L("onb.chain.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 6) {
                ForEach(links) { l in
                    VStack(alignment: .leading, spacing: 0) {
                        Text(l.id + "  " + l.label).font(PN.Font.caption.weight(.semibold)).lineLimit(1)
                        Text(l.note).font(PN.Font.caption).foregroundStyle(l.on && l.id != "4" ? PN.C.turn : PN.C.text3).lineLimit(1)
                    }
                    .fixedSize()
                    .foregroundStyle(l.on && l.id != "4" ? PN.C.turn : PN.C.text2)
                    .padding(.horizontal, 8).padding(.vertical, 5)
                    .background((l.on && l.id != "4" ? PN.C.turn.opacity(0.13) : PN.C.surface2), in: RoundedRectangle(cornerRadius: PN.r(6)))
                    .accessibilityElement(children: .combine)
                    if l.id != "4" { Text("›").foregroundStyle(PN.C.text3).accessibilityHidden(true) }
                }
            }
            Text(L("onb.chain.foot")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// 0.16.0 (D3, step 6): Your calls. Sets what Settings already has, nothing new: Quick or Expert for every call
/// (Settings > Meeting Sheet), tips when useful or only when asked (the tips window's own switch), recording off,
/// sound or sound and screen (Settings > Call recording), and the consent line to paste in the chat.
struct OnboardingCallsStep: View {
    @ObservedObject var settings: SettingsModel
    @ObservedObject var prefs = SheetPrefs.shared
    @State private var proactive = ((UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:])["proactive"] as? String) == "1"
    @State private var screenOK = ScreenPermission.granted()
    @Environment(\.pnTheme) private var t

    var sheetMode: Binding<String> {
        Binding(get: { prefs.forced.isEmpty ? "quick" : prefs.forced }, set: { prefs.forced = $0 })
    }
    var tips: Binding<String> {
        Binding(get: { proactive ? "useful" : "ask" }, set: { v in
            proactive = v == "useful"
            var p = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]; p["proactive"] = proactive ? "1" : "0"
            UserDefaults.standard.set(p, forKey: "prompterPrefs")
        })
    }
    var record: Binding<String> {
        Binding(get: { !settings.config.recording.auto ? "off" : settings.config.recording.kind == "audio" ? "sound" : "screen" },
                set: { v in
                    settings.config.recording.auto = v != "off"
                    if v != "off" { settings.config.recording.kind = v == "sound" ? "audio" : "video" }
                })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ServiceCard(padding: 0) {      // PB-9 (R6): a flat block (a white card in Volya)
                row(L("onb.calls.sheet"), dayMode(sheetMode.wrappedValue == "quick" ? L("onb.calls.sheet.quick") : L("onb.calls.sheet.expert"))) {
                    PNSegmented(selection: sheetMode, options: [("quick", dayMode(L("sheet.ui.quick"))), ("expert", dayMode(L("sheet.ui.expert")))])
                }
                Divider()
                row(L("onb.calls.tips"), proactive ? L("onb.calls.tips.useful.sub") : L("onb.calls.tips.ask.sub", ["help": HotKeys.shared.combo(.help).display])) {
                    PNSegmented(selection: tips, options: [("useful", L("onb.calls.tips.useful")), ("ask", L("onb.calls.tips.ask"))])
                }
                Divider()
                row(L("onb.calls.rec"), recordSub) {
                    PNSegmented(selection: record, options: [("off", L("onb.calls.rec.off")), ("sound", L("onb.calls.rec.sound")), ("screen", L("onb.calls.rec.screen"))])
                }
                if record.wrappedValue == "screen" && !screenOK {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(L("onb.calls.rec.needsScreen")).font(PN.Font.caption).foregroundStyle(PN.C.onMe)
                            Spacer()
                            Button(L("onboarding.permissions.screenButton")) {
                                ScreenGrantFlow.request()      // PB-206: the relaunch safety net; the warning is the caption below
                                screenOK = ScreenPermission.granted()
                            }.buttonStyle(.pnTertiary)
                        }
                        // PB-206 design r1: the same caption as on the permissions step, before the person presses the button
                        Text(L("onboarding.permissions.screenRelaunch", ["app": L("app.name")])).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.bottom, 8)
                }
                Divider()
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(L("onb.calls.consent"))
                        Text(settings.config.consentChat ? L("onb.calls.consent.on") : L("onb.calls.consent.off"))
                            .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer(minLength: 8)
                    Toggle("", isOn: $settings.config.consentChat).toggleStyle(.pnSwitch).labelsHidden()
                        .accessibilityLabel(L("onb.calls.consent"))
                }
                .padding(.vertical, 12)
            }
            DaySetFoot(L("onb.calls.foot"), fixed: false)
        }
    }

    var recordSub: String {
        switch record.wrappedValue {
        case "off": return L("onb.calls.rec.off.sub")
        case "sound": return L("onb.calls.rec.sound.sub")
        default: return L("onb.calls.rec.screen.sub")
        }
    }

    func row<P: View>(_ label: String, _ sub: String, @ViewBuilder picker: () -> P) -> some View {
        HStack(spacing: 12) {
            DaySetLabel(label, sub).foregroundStyle(PN.C.text)
            Spacer()
            picker().labelsHidden().fixedSize()
        }
        .padding(.vertical, 10)
    }
}

@MainActor
final class OnboardingWindow {
    static var window: NSWindow?
    static let model = OnboardingModel()

    static func show(resume: Bool = false) {
        guard SignInGate.pass("onboarding", again: { show(resume: resume) }) else { return }      // PB-443
        if window == nil {
            let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { OnboardingView(m: model, close: { window?.close() }) }))
            w.tabbingMode = .disallowed      // 0.8.7 (A1): never tabs
            w.title = L("onboarding.window.title")
            w.styleMask.remove(.resizable)
            w.isReleasedWhenClosed = false
            window = w
        }
        // 0.24.1 (F2): an unfinished onboarding goes on at its step; opened by hand after Done it starts over
        let d = UserDefaults.standard
        let saved = d.object(forKey: OnboardingModel.stepKey) as? Int
        model.step = resume && !d.bool(forKey: "onboardingDone")
            ? OnboardingModel.Step(rawValue: ScreenGrantFlow.resumeStep(saved: saved, count: OnboardingModel.Step.allCases.count)) ?? .welcome
            : .welcome
        WhatsNewStore.markSeen()     // 0.16.0 (D3): the onboarding covers this version; What's new does not follow it
        window?.title = L("onboarding.window.title")
        window?.center()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

/// 0.8.7 (L3.1): a small static drawing of System Settings > Privacy & Security > Screen & System Audio Recording with
/// Pacenote's switch highlighted. Drawn in SwiftUI with the app's colours, so it follows light and dark by itself.
struct SystemAudioSettingsPicture: View {
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 5) {
                ForEach(0..<3, id: \.self) { _ in Circle().fill(PN.C.text3.opacity(0.45)).frame(width: 7, height: 7) }
                Spacer()
            }
            .padding(.horizontal, 8).padding(.vertical, 6)
            HStack(alignment: .top, spacing: 0) {
                VStack(alignment: .leading, spacing: 3) {
                    sidebarRow("gearshape", L("onboarding.pic.general"), selected: false)
                    sidebarRow("hand.raised.fill", L("onboarding.pic.privacy"), selected: true)
                    sidebarRow("speaker.wave.2", L("onboarding.pic.sound"), selected: false)
                }
                .padding(6).frame(width: 150, alignment: .leading)
                .background(PN.C.surface2.opacity(0.6))
                VStack(alignment: .leading, spacing: 8) {
                    Text(L("onboarding.pic.pane")).font(PN.sys(11, .semibold)).foregroundStyle(PN.C.text)
                        .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        RoundedRectangle(cornerRadius: PN.r(4)).fill(PN.C.accent).frame(width: 16, height: 16)
                            .overlay(Image(systemName: "waveform").font(PN.sys(9, .bold)).foregroundStyle(.white))
                        Text("Pacenote").font(PN.sys(11)).foregroundStyle(PN.C.text)
                        Spacer()
                        // the switch, on, with a highlight ring
                        Capsule().fill(PN.C.accent).frame(width: 26, height: 15)
                            .overlay(Circle().fill(.white).frame(width: 12, height: 12).offset(x: 5.5))
                            .padding(3)
                            .overlay(Capsule().stroke(PN.C.onMe, lineWidth: 2))
                    }
                    .padding(6).background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.r(6)))
                    HStack(spacing: 8) {
                        RoundedRectangle(cornerRadius: PN.r(4)).fill(PN.C.text3.opacity(0.35)).frame(width: 16, height: 16)
                        RoundedRectangle(cornerRadius: PN.r(2)).fill(PN.C.text3.opacity(0.25)).frame(width: 60, height: 6)
                        Spacer()
                        Capsule().fill(PN.C.text3.opacity(0.3)).frame(width: 26, height: 15)
                            .overlay(Circle().fill(.white).frame(width: 12, height: 12).offset(x: -5.5)).padding(3)
                    }
                    .padding(6).background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.r(6)))
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(width: 400)
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: PN.r(10)))
        .overlay(RoundedRectangle(cornerRadius: PN.r(10)).stroke(PN.C.text3.opacity(0.25), lineWidth: 1))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(L("onboarding.pic.a11y"))
    }

    private func sidebarRow(_ icon: String, _ t: String, selected: Bool) -> some View {
        HStack(spacing: 5) {
            Image(systemName: icon).font(PN.sys(9)).frame(width: 12)
            Text(t).font(PN.sys(10)).lineLimit(1)
        }
        .foregroundStyle(selected ? Color.white : PN.C.text2)
        .padding(.horizontal, 5).padding(.vertical, 3)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(selected ? PN.C.accent : Color.clear, in: RoundedRectangle(cornerRadius: PN.r(4)))
    }
}

/// 0.10.1 (A6, owner decision D15): Help improve Pacenote is on from the first launch; onboarding says what goes and
/// lets the PM turn it off right there (the same switch as Settings > General > Privacy).
struct OnboardingTelemetryRow: View {
    @State private var on = AppConfig.load(from: AppPaths.config).shareUsage

    var body: some View {
        Toggle(isOn: $on) {
            VStack(alignment: .leading, spacing: 2) {
                Text(L("telemetry.toggle")).font(PN.Font.body.weight(.medium))
                Text(L("telemetry.onb.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        }
        .toggleStyle(.pnSwitch)
        .onChange(of: on) {
            var c = AppConfig.load(from: AppPaths.config)
            c.shareUsage = on
            if on { c.usageLog = true }
            try? c.save(to: AppPaths.config)
            SettingsWindow.model.config.shareUsage = on
            if on { SettingsWindow.model.config.usageLog = true }
            TelemetrySender.setOn(on)
        }
    }
}
