import AppKit
import AVFoundation
import LiveTipsCore
import PacenoteCallsCore
import SwiftUI
import Combine

/// Menu bar item and the main app delegate: live status, spending against limits, Start call,
/// tips window, settings. The Dock icon is on by default so the app is visible even when the
/// menu bar is full.
final class AppDelegate: NSObject, NSApplicationDelegate {
    var item: NSStatusItem?
    var tips: PrompterController?
    var timer: Timer?
    private var menuTimerEvery: TimeInterval = 0     // PB-274: the poll's current interval (armMenuTimer)
    var panel: MenuBarPanelController?      // Pacenote 0.8 (F1): the menu bar panel instead of an NSMenu
    var menuLang = L10n.lang
    var clock: Timer?               // the elapsed time next to the menu bar icon while recording
    /// PB-264: every new status also lands in `CallLiveState.polledStatusState`, so "is a call live" is a memory read anywhere.
    var lastStatus = EngineStatus() { didSet { CallLiveState.setPolled(state: lastStatus.state) } }
    private var menuIconKey = ""          // PB-264: the icon and notice dot last set; an unchanged one is not drawn again
    /// PB-164 (fix round 7): true once the background poll has filled `lastStatus`.
    var statusPolled = false
    var floatingControls: FloatingCallController?
    var launchedWindows = false     // 0.22.0 (D50): onboarding or Home opened once since launch
    var homeReady = false           // PB-117: the first screen is up (Home after the saved keys were read)
    var pendingCallLink: String?    // PB-117: a pacenote://call/<id> link waiting for sign-in and Home ("" = not a call link)
    var pendingCallLinkAt = Date.distantPast
    var pendingInviteLink: String?  // PB-14: a pacenote://invite/<id> link (the invitation email) waiting the same way
    var pendingStartLink: StartLink.Pick?   // PB-161: a pacenote://start?... link waiting the same way (never records by itself)
    var aiRouteWatch: AnyCancellable?     // 0.24.1 (F3): the AI of every job follows the accounts' sign-in

    var config: AppConfig {
        Thread.isMainThread
            ? MainActor.assumeIsolated { AppConfigStore.shared.config }
            : AppConfig.load(from: AppPaths.config)
    }
    var appRoot: String { config.effectiveAppRoot(appSupport: AppPaths.support.path) }

    func applicationDidFinishLaunching(_ notification: Notification) {
        // PB-206 (0.32.0 S3): first, before the engine paths and the updater look at this copy: offer to move it to
        // /Applications (disk image, Downloads, translocated); read the marker a Screen Recording prompt left
        MainActor.assumeIsolated { ScreenGrantFlow.consumeAtLaunch(); MoveToApplications.offerIfNeeded(); CarryOverRunner.announceIfNeeded() }
        NSWindow.allowsAutomaticWindowTabbing = false      // 0.8.7 (A1): "Prefer tabs" never glues the windows together
        _ = PNFonts.once                                    // redesign block 1: Barlow, Inter Tight, JetBrains Mono, IBM Plex Mono (Resources/Fonts)
        MainThreadWatch.start()                             // PB-99: a main-thread stall over 250 ms is a line in logs/app.log
        if !SheetShots.active {                             // 0.36.2: the performance log outside a call too, and one line per call
            PerfSampler.shared.setMainThread(pthread_mach_thread_np(pthread_self()))
            PerfSampler.shared.runInBackground(file: { (AppLog.logs as NSString).appendingPathComponent(PerfSampler.fileName) },
                                               calls: { (AppLog.logs as NSString).appendingPathComponent(PerfSampler.callsFileName) })
        }
        // 0.8.7 (M): the local usage log, on unless Settings > General > Privacy turned it off
        UsageLog.sink = LocalFileSink(dir: FeatureRegistry.usageDir)
        UsageLog.enabled = AppConfig.load(from: AppPaths.config).usageLog
        // 0.8.3: the engine follows the app after a rename or a move. PB-156: before any service below starts an engine
        // process (project memory, Notion fills), and also away from another app copy; its version is checked too.
        SetupModel.repairEnginePaths()
        SetupModel.checkEngineVersion()     // PB-156: a mismatch goes to app.log and Settings > Components
        MainActor.assumeIsolated { GoogleService.sweepDownloads() }  // PB-116: no Drive download outlives a quit or crash
        MainActor.assumeIsolated { AppSignature.shared.check() }     // 2026-10-29: onboarding and About show it
        MainActor.assumeIsolated { TelemetrySender.start() }         // 0.9.4: Help improve Pacenote (off by default)
        MainActor.assumeIsolated { EntitlementsStore.shared.start() } // 0.18.0 (B3): signed plan info, checked on every read
        MainActor.assumeIsolated { AnalyticsTracker.shared.start() }  // 0.19.0 (S4, D43): product analytics v2, hourly
        MainActor.assumeIsolated { AIStatusModel.shared.start() }    // 0.10.0 (status fix): limits known from launch
        MainActor.assumeIsolated { AIUsageProbe.shared.start() }     // 0.10.0 (owner 12.11): account usage numbers, 60 s after launch
        // PB-132: the AIs of the jobs checked for credit 60 s after launch (the accounts' sign-in is known by then)
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { MainActor.assumeIsolated { AIRoute.checkCredit("launch") } }
        MainActor.assumeIsolated { EvidenceService.shared.start() }  // PB-52 G2 (S5): project memory, only with the flag evidence_store
        // 0.9.5: recordings that were on their way to Google Drive when the app quit go on (after the accounts load)
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { MainActor.assumeIsolated { DriveRecordings.shared.resumeQueue(); CallSyncService.shared.start(); CRMCallLogger.start() } }
        // PB-127 (review 3): Notion pages left at "The meeting notes are being written" get their notes (or the failed line)
        DispatchQueue.main.asyncAfter(deadline: .now() + 25) { MainActor.assumeIsolated { CallEngine.shared.retryNotionFills() } }
        CallEngine.shared.closeDeadCallAtLaunch {}      // PB-172: Home never shows a dead call at launch (off the main thread)
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { CallEngine.shared.closeDeadCallAtLaunch { CallEngine.shared.continueAtLaunch() } }     // PB-130; PB-172: a dead call's status first
        // 0.26.2 (call folders, B6): flat calls move into their call folders, a few seconds after launch (move only)
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { CallMigration.runAtLaunch() }
        // PB-92: calls a quit app left waiting for the judge go back to its queue (after the call folders moved)
        DispatchQueue.main.asyncAfter(deadline: .now() + 120) { CallEngine.shared.queueJudgeLeftovers() }
        CallEngine.shared.scheduleNightJudge()      // PB-257: the owner's capped calls, judged at night
        // PB-115 (SX1): the team calendar sync, after the accounts load
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { MainActor.assumeIsolated { TeamCalendarSync.shared.start(); PhoneCalendarSync.shared.start(); PhonePrepSync.shared.start() } }
        // PB-385 (PB-162 T15): Ask your Mac; with "Let apps use my AI routes" off (the default) it starts nothing and reads nothing
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { MainActor.assumeIsolated { AppsLinkService.shared.start() } }
        SetupModel.healEnginePython()       // 0.26.3: and runs a Python that has the engine's modules
        // 0.24.1 (F3, owner 18.11): the AI of each job follows what is connected: keys now, accounts once their
        // sign-in is checked (and again whenever it changes)
        // PB-164 (fix round 2): the AI lookups (CLI paths, local models, routes) are read off the main thread first;
        // autoAssign waits for that read (AIRouteCache.whenPrimed), so it never decides on empty lookups.
        BackgroundIO.pollQueue.async { AIRouteCache.shared.prime() }
        MainActor.assumeIsolated {
            AIRoute.autoAssign()
            aiRouteWatch = PrepRunner.shared.$loggedIn.removeDuplicates()
                .combineLatest(CodexAccount.shared.$signedIn.removeDuplicates())
                .dropFirst()
                .debounce(for: .seconds(1), scheduler: RunLoop.main)
                .sink { _ in MainActor.assumeIsolated { AIRoute.autoAssign() } }
            PrepRunner.shared.refreshAuth()
            CodexAccount.shared.refresh()
            AccountWatch.shared.start()     // PB-98: a sign-in or sign-out made in Terminal shows without a restart
        }
        installMainMenu()
        NSApp.setActivationPolicy(config.showInDock ? .regular : .accessory)
        Self.applyAppearance(config.appearance)     // 0.9.6: Settings > General > Appearance (mode)
        Self.applyStyle(config.appearanceStyle)     // redesign block 1: and the style
        let it = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        it.button?.image = Brand.menuBarImage(recording: false)     // Pacenote 0.8: the brand template
        it.button?.imagePosition = .imageLeft
        it.button?.toolTip = L("menubar.tooltip")
        it.button?.target = self
        it.button?.action = #selector(statusItemClicked(_:))
        it.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        it.button?.setAccessibilityLabel(L("app.name"))
        item = it
        MainActor.assumeIsolated {
            panel = MenuBarPanelController(app: self, button: it.button)
            panel?.fillOnShow = { [weak self] in      // PB-346: fill from the last status when the panel opens
                MainActor.assumeIsolated {
                    guard let self, let f = self.lastPanelFill else { return }
                    self.fillPanel(f.st, isLive: f.live, month: f.month, cfg: f.cfg, opening: true)
                }
            }
            floatingControls = FloatingCallController(app: self)
            // 0.26.0 (block 1): the app's notices: the tips window shows them during a call, the icon gets a dot otherwise
            NoticeCenter.tipsVisible = { [weak self] in self?.tips?.window?.isVisible == true }
            // PB-346: the stall log names a screen only while it is on show; the tips window and Home are asked at that moment
            AnalyticsTracker.visibilityProbes["tips_window"] = { [weak self] in MainActor.assumeIsolated { self?.tips?.window?.isVisible == true } }
            AnalyticsTracker.visibilityProbes["home"] = { MainActor.assumeIsolated { HomeWindow.window?.isVisible == true } }
            // the floating controls are hidden with orderOut (no onDisappear), so they are asked too
            AnalyticsTracker.visibilityProbes["floating_controls"] = { [weak self] in MainActor.assumeIsolated { self?.floatingControls?.window.isVisible == true } }
            NoticeCenter.unmuteMic = { [weak self] in self?.unmuteMic() }
            NoticeCenter.changed = { [weak self] in
                self?.tips?.pushNotice()
                DispatchQueue.main.async { self?.refresh() }       // not inside the refresh that posted it
            }
            let settings = SettingsModel.live
            var migrated = settings?.config ?? config
            if migrated.ai.geminiAccountNoticePending {
                NoticeCenter.shared.post(L("notice.geminiAccountRemoved"), level: .warning, action: .geminiKey)
                migrated.ai.geminiAccountNoticePending = false
                if let settings {
                    settings.config = migrated
                } else {
                    do { try migrated.save(to: AppPaths.config) }
                    catch { AppLog.app("Gemini account migration: could not save settings") }
                }
            }
            // 0.26.0 (block 2): questions inline where the PM clicked; the panel opens when that place is not on screen
            AskCenter.tipsVisible = { [weak self] in self?.tips?.window?.isVisible == true }
            AskCenter.showPanel = { [weak self] in
                // PB-443: the panel shows Up next and the question's call or task: signed out it stays closed, and the
                // question is answered as Cancel instead of waiting where nobody sees it
                guard SignInGate.isOpen else { AskCenter.shared.cancel(); return }
                if self?.panel?.isOpen != true { self?.panel?.show() }
            }
            AskCenter.changed = { [weak self] in self?.tips?.pushAsk() }
        }
        refresh()
        MainActor.assumeIsolated { LocalAIService.shared.apply() }
        NotionMirrorService.shared.startSchedule()
        MainActor.assumeIsolated { AutoStart.shared.start() }      // Pacenote 0.8: offer to start tips when a call begins
        MainActor.assumeIsolated { MeetingEndWatch.shared.start() } // 2026-11-10 (owner): hanging up in the meeting ends the call
        MainActor.assumeIsolated { SheetReminder.shared.start() }   // 0.10.0 (Meeting Sheet, phase 5): N minutes before a call with gaps
        UpdateService.shared.start()      // 0.16.0 (D3): Sparkle 2, at launch and twice a day, never during a call
        MainActor.assumeIsolated { AppFolderMover.recoverStranded() }   // PB-187: parts left in the old app folder follow the settings
        MainActor.assumeIsolated { M3Host.shared.start() }   // PB-122-int-M (D9): one M3 copy service per M3 project, after each switch too
        updateCoreIfNeeded()
        MainActor.assumeIsolated { ComponentRefresher.shared.start() }   // PB-131: own Python and packages after an update
        // Up next (2026-10-27): the switch goes on when the old call's recorder has stopped.
        // PB-262: when the call is saved, not when its tail is transcribed: the next call starts at once
        NotificationCenter.default.addObserver(forName: CallEngine.callSaved, object: nil, queue: .main) { [weak self] n in
            MainActor.assumeIsolated {
                // Home's Recent calls (2026-10-27): recorded before a switch starts the next call.
                let ce = CallEngine.shared
                let file = n.userInfo?["file"] as? String ?? ""
                let root = ce.callRequest["project_dir"] as? String ?? ""
                CallHistory.shared.recordEnd(file: file, title: ce.renamed ?? (ce.callRequest["title"] as? String) ?? "Call",
                                             project: CallReassignService.shared.pendingName(for: file) ?? self?.lastStatus.project ?? (root as NSString).lastPathComponent,
                                             lines: n.userInfo?["lines"] as? Int ?? 0, cost: ce.lastCall["tips_usd"] as? Double,
                                             recordedSeconds: n.userInfo?["recorded_seconds"] as? Double,     // PB-130: a continued call
                                             resumed: n.userInfo?["resumed"] as? Int,
                                             meetCode: ce.liveEventID.flatMap { CalendarService.shared.event($0)?.meetCode })
                // PB-130: this part's spend only (a continued call's total already counted part 1)
                SpendDays.add(n.userInfo?["part_tips_usd"] as? Double ?? ce.lastCall["tips_usd"] as? Double ?? 0)
                self?.finishSwitch()
                self?.routeSignIn()      // 0.22.0 (D50): a session that ended during the call: the sign-in screen now
            }
        }
        HotKeys.shared.install(help: { [weak self] in self?.helpNow() }, pause: { [weak self] in self?.togglePause() },
                               mute: { [weak self] in self?.toggleMute() },
                               proactive: { [weak self] in self?.pushTips("window.LiveTips && LiveTips.toggleProactive()") },
                               present: { [weak self] k in self?.pushTips("window.LiveTips && LiveTips.presentKey('\(k)')") })
        // Review round 10: from here on a main-thread config or projects read is a memory read; the refresh in each tick
        // keeps both current off the main thread
        ConfigRefresh.start(config: AppPaths.config, projects: AppPaths.projects)
        PowerWatch.start()                  // PB-274: PowerState.onBattery for the UI timers and call_ended
        armMenuTimer()
        NotificationCenter.default.addObserver(forName: PowerState.changed, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.armMenuTimer() }
        }
        // 0.22.0 (D50, Bohdan 18.11): Pacenote needs an account. The sign-in screen comes first, then onboarding or Home;
        // it comes back when the session ends (signed out, revoked, deleted), but never cuts a live call.
        NotificationCenter.default.addObserver(forName: PacenoteAccount.sessionChanged, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.routeSignIn() }
        }
        MainActor.assumeIsolated { routeSignIn() }
        MainActor.assumeIsolated { _ = CalendarService.shared }
    }

    /// The first screen after launch (once signed in), and again after signing in on the sign-in screen.
    private func launchWindows() {
        // 2026-10-26: new users get the onboarding (permissions, folders, Claude, install, Notion optional).
        // 0.24.1 (F2, decision 5): "onboarded" is no longer set when the window shows; only Done ends the onboarding,
        // and an unfinished one comes back at its step after a restart.
        let d = UserDefaults.standard
        if OnboardingResume.shouldShow(done: d.bool(forKey: "onboardingDone"), legacyShown: d.bool(forKey: "onboarded"),
                                       baseLikelyReady: CallEngine.shared.baseLikelyReady) {
            AppLog.app("onboarding: shown (not finished, step \(d.integer(forKey: OnboardingModel.stepKey)))")
            MainActor.assumeIsolated { OnboardingWindow.show(resume: true) }
            homeReady = true
        } else if !CallEngine.shared.problems().isEmpty { MainActor.assumeIsolated { SetupWindow.show() }; homeReady = true }
        else if !callIsLive {
            // 0.8.7.1: Home opens once the saved keys are read off the main thread (an "allow access" prompt after an
            // update froze the whole app while Home read them); the menu bar item works meanwhile.
            SecretStore.warm(service: BuildVariant.appBundleID) { [weak self] in
                self?.openHome()
                self?.homeReady = true
                MainActor.assumeIsolated { self?.takePendingCallLink() }      // PB-117: a link that started the app
                // 0.16.0 (D3): What's new after an update, once, never during a call
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { MainActor.assumeIsolated { WhatsNewWindow.showIfNeeded(callIsLive: CallEngine.shared.isRunning) } }
                DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { MainActor.assumeIsolated { StorageFirstRunWindow.showAtStart() } }   // PB-122 app-T4: flag sx3 only
            }
        } else { homeReady = true }      // 2026-10-27 (owner): Home is the app's main window
    }

    /// 0.22.0 (D50): where the app is: still reading the Keychain, the sign-in screen, or in (onboarding or Home).
    @MainActor func routeSignIn() {
        defer { SignInGate.settle() }      // PB-443: a window asked for while the session was read opens now, or is dropped
        let a = PacenoteAccount.shared
        let onboarded = UserDefaults.standard.bool(forKey: "onboardingDone") || UserDefaults.standard.bool(forKey: "onboarded")
        // (the gate only tells onboarding from Home after sign-in; launchWindows decides whether onboarding opens)
        switch PacenoteServer.gate(sessionKnown: a.sessionKnown, signedIn: a.signedIn, onboarded: onboarded, callLive: callIsLive,
                                   twoFactorSetup: a.twoFactorGate) {
        case .loading, .afterCall:
            return      // after the call: CallEngine.callEnded routes again
        case .signIn, .twoFactorSetup:      // PB-12: a required two-factor setup holds the app on the sign-in window too
            SignInGate.closeAll()      // PB-443: every window that went through the gate, not only Home, Settings, Onboarding
            SignInWindow.show()
        case .onboarding, .home:
            let fromSignIn = SignInWindow.isVisible
            if fromSignIn { SignInWindow.close() }
            guard !launchedWindows || fromSignIn else { takePendingCallLink(); return }
            launchedWindows = true
            launchWindows()
        }
    }

    /// 0.22.0 (D50): without a session every way into the app opens the sign-in screen (a live call excepted).
    /// PB-443: the same decision as the windows' own gate (SignInGate); while the session is read the window's gate waits.
    @MainActor func gatedToSignIn() -> Bool {
        guard SignInGate.decision == .signIn else { return false }   // PB-12: or the required setup
        SignInWindow.show()
        return true
    }

    /// After an app update the recorder core in the app folder is refreshed from the app by itself
    /// (setup.sh install core keeps config.json, voices and models), so a new dmg needs no Setup run.
    /// PB-131: Python and the packages follow in the background (ComponentRefresher).
    func updateCoreIfNeeded() {
        guard let res = Bundle.main.resourcePath else { return }
        let root = appRoot
        let bundled = (try? String(contentsOfFile: (res as NSString).appendingPathComponent("core/VERSION"), encoding: .utf8)) ?? ""
        let installed = (try? String(contentsOfFile: (root as NSString).appendingPathComponent("core.version"), encoding: .utf8)) ?? ""
        guard !bundled.isEmpty, bundled != installed,
              FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent("src/transcriber.py")),
              !CallEngine.shared.isRunning else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [(res as NSString).appendingPathComponent("setup.sh"), "install", "core"]
        var env = ProcessInfo.processInfo.environment
        env["APPROOT"] = root
        env["BUNDLE"] = res
        p.environment = env
        try? p.run()
    }

    /// 0.8.6 (B): an audio or video file dropped on the Dock icon (or opened with Pacenote) opens Transcribe a recording.
    func application(_ application: NSApplication, open urls: [URL]) {
        // PB-14: the invitation email's pacenote://invite/<id> opens Settings > Account with the open invites (it waits
        // for sign-in and Home like a call link; the pending time is shared, the newest link wins)
        // (a damaged invite link waits the same way with an empty id and gets the invite notice, not the call one)
        if let invite = InviteLink.pick(urls) {
            pendingInviteLink = invite
            pendingCallLink = nil
            pendingStartLink = nil
            pendingCallLinkAt = Date()
            AppLog.app("invite link: received\(invite.isEmpty ? " (not an invite id)" : "")")
            MainActor.assumeIsolated { if !gatedToSignIn() { takePendingCallLink() } }
            return
        }
        // PB-161: pacenote://start?project=<slug> or ?meeting=<event id or UID> opens the call form for it once the app is
        // in and signed in; the person starts the recording there (a malformed link waits the same way for its notice)
        if let start = StartLink.pick(urls) {
            pendingStartLink = start
            pendingInviteLink = nil
            pendingCallLink = nil
            pendingCallLinkAt = Date()
            AppLog.app("start link: received (\(start == .malformed ? "malformed" : "request"))")
            MainActor.assumeIsolated { if !gatedToSignIn() { takePendingCallLink() } }
            return
        }
        // PB-117: a pacenote://call/<id> link opens that call page (never a recording to transcribe)
        if let link = urls.first(where: { CallLink.isPacenote($0) }) {
            pendingInviteLink = nil
            pendingStartLink = nil
            pendingCallLink = CallLink.id(of: link) ?? ""
            pendingCallLinkAt = Date()
            AppLog.app("call link: received (\(pendingCallLink?.isEmpty == true ? "not a call link" : "call"))")
            MainActor.assumeIsolated { if !gatedToSignIn() { takePendingCallLink() } }
            return
        }
        guard let u = urls.first(where: { TranscribeWindow.accepts($0) }) else { return }
        MainActor.assumeIsolated { TranscribeWindow.show(file: u) }
    }

    /// PB-117: opens the call page of a waiting link once the app is in (signed in, onboarded, first screen up).
    /// A call this Mac does not have (unknown id, removed file, a colleague's call) gets a notice on Home, no alert.
    @MainActor func takePendingCallLink() {
        if let invite = pendingInviteLink {
            let a = PacenoteAccount.shared
            // PB-14: the gate with the 2FA setup flag, like routeSignIn (the link waits through a required setup)
            let gate: () -> PacenoteServer.Gate = {
                let onboarded = UserDefaults.standard.bool(forKey: "onboardingDone") || UserDefaults.standard.bool(forKey: "onboarded")
                return PacenoteServer.gate(sessionKnown: a.sessionKnown, signedIn: a.signedIn, onboarded: onboarded,
                                           callLive: self.callIsLive, twoFactorSetup: a.twoFactorGate)
            }
            switch InviteLink.step(id: invite, receivedAt: pendingCallLinkAt, now: Date(), homeReady: homeReady, gate: gate()) {
            case .wait: return
            case .drop:
                pendingInviteLink = nil; AppLog.app("invite link: dropped (waited too long for sign-in or Home)"); return
            case .notice:
                pendingInviteLink = nil
                openHome()
                NoticeCenter.shared.post(L("org.invite.link.notOpen"), level: .warning)
                return
            case .fetch:
                pendingInviteLink = nil
            }
            let stamp = pendingCallLinkAt
            Task { @MainActor in
                // open: Settings > Account shows it on top with Join...; not open: Home with the notice (the
                // organizations section with no invites sits under Advanced, where the line would not be seen)
                let key = await a.inviteLinkProblem(invite)
                // a newer link came during the request: it wins; the app left Home (sign-out, a required 2FA setup): wait
                // again (routeSignIn takes it later, stillWanted still drops it after 3 minutes from the first arrival)
                switch InviteLink.after(sameLink: self.pendingCallLinkAt == stamp, homeReady: self.homeReady, gate: gate(), problem: key) {
                case .drop: AppLog.app("invite link: dropped (a newer link came during the request)")
                case .waitAgain:
                    self.pendingInviteLink = invite
                    AppLog.app("invite link: waiting again (left Home during the request)")
                case .notice(let k):
                    self.openHome()
                    NoticeCenter.shared.post(L(k), level: .warning)
                case .settings: SettingsWindow.show(tab: "account")
                }
            }
            return
        }
        if let start = pendingStartLink {
            guard CallLink.stillWanted(receivedAt: pendingCallLinkAt, now: Date()) else {
                pendingStartLink = nil; AppLog.app("start link: dropped (waited too long for sign-in or Home)"); return
            }
            guard homeReady else { return }
            let a = PacenoteAccount.shared
            let onboarded = UserDefaults.standard.bool(forKey: "onboardingDone") || UserDefaults.standard.bool(forKey: "onboarded")
            guard PacenoteServer.gate(sessionKnown: a.sessionKnown, signedIn: a.signedIn, onboarded: onboarded, callLive: callIsLive,
                                      twoFactorSetup: a.twoFactorGate) == .home else { return }
            // PB-161: the call form for the link's project or meeting. It only fills the form: the recording starts
            // with the person's Start there (Quick prep or the Meeting Sheet; during a live call the plan form, which
            // switches only after its own confirmation). Unknown projects and meetings, and malformed links, get a
            // notice on Home. Kept inside this entry point (no new main-thread root for the PB-164 call graph guard).
            guard case .request(let r) = start else {
                pendingStartLink = nil
                AppLog.app("start link: refused (malformed)")
                openHome()
                NoticeCenter.shared.post(L("startLink.bad"), level: .warning)
                return
            }
            let cal = CalendarService.shared
            let found = StartLink.resolve(r, projects: ProjectRegistryStore.shared.registry.projects.filter { $0.status != "archived" }.map { ($0.slug, $0.name) },
                                            events: cal.events.map { ($0.id, $0.uid, $0.start, $0.end) }, now: Date())
            // round 1: a meeting not found yet while the Google calendars are on their first load waits for that load
            // (GoogleService.loaded takes the link again); the 3 minutes still count from the link's arrival
            guard case .act(let outcome) = StartLink.step(found, calendarsLoading: GoogleService.shared.firstLoadPending) else {
                AppLog.app("start link: waiting for the calendars to load"); return
            }
            pendingStartLink = nil
            let m: StartCallModel
            switch outcome {
            case .notice(let key):
                AppLog.app("start link: refused (\(key))")
                openHome()
                NoticeCenter.shared.post(L(key), level: .warning)
                return
            case .project(let slug):
                m = StartCallModel()
                m.target = "project:" + slug
                if let t = r.title { m.title = t }      // before the defaults: Sales follows the series of this title
                m.applyProjectDefaults()
            case .meeting(let id):
                guard let e = cal.events.first(where: { $0.id == id }) else { return }
                if let saved = UpNext.shared.items.first(where: { $0.calEventID == e.id }) { m = saved } else {
                    m = StartCallModel()
                    m.applyEvent(e)
                }
            }
            AppLog.app("start link: opened the call form (\(m.calEventID == nil ? "project" : "meeting"))")
            if callIsLive { StartCallWindow.show(delegate: self, prepared: m); return }
            if m.calEventID != nil { StartCallWindow.getReady(m) } else { StartCallWindow.startNow(delegate: self, prepared: m) }
            return
        }
        guard let id = pendingCallLink else { return }
        guard CallLink.stillWanted(receivedAt: pendingCallLinkAt, now: Date()) else {
            pendingCallLink = nil; AppLog.app("call link: dropped (waited too long for sign-in or Home)"); return
        }
        guard homeReady else { return }
        let a = PacenoteAccount.shared
        let onboarded = UserDefaults.standard.bool(forKey: "onboardingDone") || UserDefaults.standard.bool(forKey: "onboarded")
        guard PacenoteServer.gate(sessionKnown: a.sessionKnown, signedIn: a.signedIn, onboarded: onboarded, callLive: callIsLive) == .home else { return }
        pendingCallLink = nil
        let exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
        let calls: () -> [(file: String, start: Date)] = { CallHistory.shared.records.map { ($0.file, $0.start) } }
        var file = id.isEmpty ? nil : CallLink.resolve(id, calls: calls(), exists: exists)
        if file == nil, !id.isEmpty { CallHistory.shared.scan(); file = CallLink.resolve(id, calls: calls(), exists: exists) }
        if let f = file {
            AppLog.app("call link: opened call=\(AppLog.stem(f))")
            CallPageWindow.show(file: f)
        } else {
            AppLog.app("call link: no such call on this Mac")
            openHome()
            NoticeCenter.shared.post(L(id.isEmpty ? "callLink.notACall" : "callLink.notFound"), level: .warning)
        }
    }
    @objc func openTranscribe() { MainActor.assumeIsolated { TranscribeWindow.show() } }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        // Dock icon: a call in progress (also while waiting for the other side) opens its tips window.
        if !flag { if CallEngine.shared.isRunning || ["recording", "standby", "loading_model"].contains(lastStatus.state) { showTips() } else { openHome() } }
        return true
    }

    @discardableResult
    func add(_ menu: NSMenu, _ title: String, _ sel: Selector, _ key: String) -> NSMenuItem {
        let m = NSMenuItem(title: title, action: sel, keyEquivalent: key)
        m.target = self
        menu.addItem(m)
        return m
    }

    /// Edit menu so ⌘C / ⌘V / ⌘A work in text fields (accessory apps have no menu by default).
    func installMainMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: L("menubar.about"), action: #selector(openAbout), keyEquivalent: "").target = self
        appMenu.addItem(withTitle: L("upd.menu"), action: #selector(checkForUpdates), keyEquivalent: "").target = self   // 0.16.0 (D3)
        appMenu.addItem(withTitle: L("menubar.settings"), action: #selector(openSettings), keyEquivalent: ",").target = self
        appMenu.addItem(.separator())
        // Pacenote 0.8 (F1): Home and Start a call are app commands too, not only rows of the menu bar panel.
        appMenu.addItem(withTitle: L("menubar.home"), action: #selector(openHome), keyEquivalent: "0").target = self
        appMenu.addItem(withTitle: L("menubar.startCall"), action: #selector(startCall), keyEquivalent: "n").target = self
        appMenu.addItem(.separator())
        // PB-206 QA F1: the person's own Quit clears the Screen Recording relaunch marker first
        appMenu.addItem(withTitle: L("menubar.quit"), action: #selector(quitByPerson), keyEquivalent: "q").target = self
        appItem.submenu = appMenu
        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: L("menu.edit"))
        edit.addItem(withTitle: L("menu.undo"), action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: L("menu.redo"), action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: L("menu.cut"), action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: L("menu.copy"), action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: L("menu.paste"), action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: L("menu.selectAll"), action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        let winItem = NSMenuItem()
        main.addItem(winItem)
        let win = NSMenu(title: L("menu.window"))
        win.addItem(withTitle: L("menu.minimize"), action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: L("menu.close"), action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = win
        // Pacenote 0.8 (F4): Help > How Pacenote works (it left Settings).
        let helpItem = NSMenuItem()
        main.addItem(helpItem)
        let help = NSMenu(title: L("menu.help"))
        help.addItem(withTitle: L("feat.title"), action: #selector(openFeatures), keyEquivalent: "").target = self   // 0.8.7 (L1): first
        help.addItem(withTitle: L("wn.menu"), action: #selector(openWhatsNew), keyEquivalent: "").target = self   // 0.16.0 (D3)
        help.addItem(withTitle: L("settings.how.title"), action: #selector(openHowItWorks), keyEquivalent: "").target = self
        help.addItem(withTitle: L("menubar.welcomeTour"), action: #selector(openOnboarding), keyEquivalent: "").target = self   // 0.8.7.1: also in Help
        help.addItem(withTitle: L("diag.menu"), action: #selector(exportDiagnostics), keyEquivalent: "").target = self   // 0.24.1 (F7)
        help.addItem(withTitle: L("diag.copy"), action: #selector(copyDiagnostics), keyEquivalent: "").target = self   // PB-205
        help.addItem(NSMenuItem.separator())
        help.addItem(withTitle: L("menubar.demo"), action: #selector(showDemo), keyEquivalent: "").target = self
        help.addItem(withTitle: L("menubar.demoPresentation"), action: #selector(showDemoPresentation), keyEquivalent: "").target = self
        helpItem.submenu = help
        NSApp.helpMenu = help
        NSApp.mainMenu = main
    }

    /// PB-274: the menu bar poll is also the app's status poll: every 2 s, every 10 s on battery while its panel is closed
    /// and no call is live, starting or ending (UITimerPolicy). Re-armed after each poll and on a power change.
    func armMenuTimer() {
        let ce = CallEngine.shared
        let live = ce.isRunning || ce.isFinalizing || CallLiveState.isLive(engineRunning: false, statusState: lastStatus.state)
        let (open, starting) = MainActor.assumeIsolated { (panel?.isOpen == true, CallStartState.shared.starting != nil) }
        let every = UITimerPolicy.menuBarInterval(base: 2, panelOpen: open, callActive: live || starting, onBattery: PowerState.onBattery)
        if timer != nil && every == menuTimerEvery { return }
        menuTimerEvery = every
        timer?.invalidate()
        let t = Timer.scheduledTimer(withTimeInterval: every, repeats: true) { [weak self] _ in
            let s = ActionTrail.span(UITimerPolicy.tickName("menu_bar")); self?.refresh(); s.end()
        }
        t.tolerance = UITimerPolicy.tolerance(every)
        timer = t
    }

    @objc func statusItemClicked(_ sender: Any?) {
        // PB-443: the panel lists calls: not before the session is known, not signed out
        guard MainActor.assumeIsolated({ SignInGate.pass("menu bar panel", again: { [weak self] in self?.statusItemClicked(nil) }) }) else { return }
        refresh()
        MainActor.assumeIsolated { panel?.toggle() }
        armMenuTimer()                      // PB-274: the 2 s poll while the panel is open
    }

    func refresh() {
        ConfigRefresh.refresh(config: AppPaths.config, projects: AppPaths.projects)
        MainActor.assumeIsolated {
            CallReassignService.shared.tick()     // 0.10.1 (A2): a live call's move waits for quiet
            let ce = CallEngine.shared
            let upNextBases = UpNext.shared.items.compactMap(\.prepBase)
            let liveFile = ce.isRunning ? ce.lastFile : lastStatus.file
            let needRestoreNotion = !ce.isRunning && ce.lastFile == nil
            LiveStatusStore.shared.poll(upNextBases: upNextBases, liveFile: liveFile,
                                        engineRunning: ce.isRunning, needRestoreNotion: needRestoreNotion) { [weak self] cfg, reg, st, isLive, month in
                guard let self else { return }
                let span = ActionTrail.span("menu_bar.refresh")       // PB-264: the stall line names the last busy step
                defer { span.end() }
                let root = cfg.effectiveAppRoot(appSupport: AppPaths.support.path)
                IndexService.shared.configure(projects: reg.projects, appRoot: root,
                                              python: cfg.engine.python, enabled: cfg.localAI.enabled)
                self.lastStatus = st
                self.statusPolled = true
                self.armMenuTimer()          // PB-274: a call that started or ended, or the panel, changes the interval
                MeetingEndWatch.shared.sync()      // PB-346: the meeting-end timer runs only while a call may be live
                self.warnIfNoAudio(st)
                self.warnIfMicMuted(st)
                if self.menuLang != L10n.lang { self.menuLang = L10n.lang; self.installMainMenu() }     // the app menu follows the language
                let fill = ActionTrail.span("menu_bar.fill_panel")
                self.fillPanel(st, isLive: isLive, month: month, cfg: cfg)
                fill.end()
                let strip = ActionTrail.span("floating_controls.refresh")
                self.floatingControls?.refresh(st, config: cfg)
                strip.end()
                let spend = ActionTrail.span("menu_bar.spend_watch")
                SpendWatch.check(config: cfg)
                let providerAlert = SpendWatch.anyAlert(config: cfg)
                spend.end()
                let nearLimit = st.callSpentUSD >= cfg.budget.callSoftUSD || month >= cfg.budget.monthlyHardUSD * 0.9 || providerAlert
                let icon: Brand.MenuIconState = st.state == "recording" ? .recording
                    : nearLimit ? .nearLimit
                    : UpdateService.shared.newVersion != nil ? .update
                    : st.state == "standby" ? .waiting : .idle
                let unread = NoticeCenter.shared.unread
                let muted: NoticeLevel? = self.mutedNotice.map { NoticeCenter.shared.isOpen($0) } == true ? .warning : nil
                let s = AIStatusModel.shared
                if AIStatusModel.shot == nil && AIRoute.rejected() != s.rejected { s.refresh(force: true) }
                let rejected: NoticeLevel? = s.rejected.isEmpty ? nil : .error
                let credit: NoticeLevel? = s.creditWarnings.isEmpty ? nil : s.creditWarnings.contains { $0.fallback == nil } ? .error : .warning
                let dot = [unread, muted, rejected, credit].compactMap { $0 }.max { $0.rank < $1.rank }
                // PB-264: a new image every 2 s made the status item redraw each time; set it only when the icon or dot changed
                let iconKey = "\(icon)|" + (dot.map { "\($0)" } ?? "-")
                if iconKey != self.menuIconKey || self.item?.button?.image == nil {
                    self.menuIconKey = iconKey
                    self.item?.button?.image = Brand.menuBarImage(icon, notice: dot)
                    self.item?.button?.contentTintColor = nil
                }
                self.setClock(st.state == "recording")      // ticks the panel's elapsed time; nothing is written next to the icon
            }
        }
    }

    /// PB-346: the last status the panel was offered; it is shown from this when it opens, before the next poll lands.
    var lastPanelFill: (st: EngineStatus, live: Bool, month: Double, cfg: AppConfig)?

    /// The menu bar panel's data (Pacenote 0.8, F1).
    @MainActor func fillPanel(_ st: EngineStatus, isLive: Bool? = nil, month: Double, cfg: AppConfig, opening: Bool = false) {
        guard let m = panel?.model else { return }
        let ce = CallEngine.shared
        let live = isLive ?? CallLiveState.isLive(engineRunning: ce.isRunning, statusState: st.state)
        // PB-346: a closed panel is not drawn, so its ~25 fields, the Up next list and the layout (fittingSize, setFrame)
        // are not worked out every 2 s. The floating controls read `warning` while it is closed, so that one stays current;
        // the panel is filled from this status when it opens (`fillOnShow`).
        lastPanelFill = (st, live, month, cfg)
        let failing = noAudioWarned != nil && noAudioWarned == st.file && st.lines == 0 && ["recording", "standby"].contains(st.state)
        guard opening || panel?.isOpen == true else {
            if m.warning != failing { m.warning = failing }
            return
        }
        m.isRecording = st.state == "recording"
        m.isLive = live
        m.elapsed = Self.elapsed(st)
        m.warning = failing
        m.statusLine = st.state == "standby" ? L("menubar.status.waiting") : ""
        m.liveTitle = ce.renamed ?? (ce.callRequest["title"] as? String) ?? st.project ?? L("app.name")
        let callLine = st.state == "recording"
            ? L("menubar.status.callLine", ["lines": "\(st.lines)", "tips": "\(st.tips)",
                                            "cost": String(format: "%.2f", st.callSpentUSD), "cap": String(format: "%.0f", cfg.budget.callHardUSD)])
            : ""
        let liveProj = ce.lastFile.flatMap { CallReassignService.shared.pendingName(for: $0) } ?? st.project ?? ""
        m.liveLine = failing ? L("menubar.status.audioFailing") : [liveProj, callLine].filter { !$0.isEmpty }.joined(separator: " · ")
        m.liveProject = liveProj           // 0.10.1 (A3)
        m.liveCallLine = callLine
        m.asrBehind = st.state == "recording" ? LoadMode.lagShown(st.asrLagS) : nil      // PB-354: over 10 s
        m.liveFile = ce.isRunning ? ce.lastFile : nil
        let calls = AheadCall.list(isLive: live).map { a -> MenuBarModel.Call in
            let target = a.model.map { $0.target.isEmpty ? "" : $0.targetName } ?? ""
            let note = [target, a.event?.timeRange ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
            return MenuBarModel.Call(id: a.id, title: a.title, startsAt: a.start,
                                     state: a.model.map { UpNext.shared.prepState($0) } ?? .none, note: note, ahead: a)
        }
        m.next = calls.first
        m.later = Array(calls.dropFirst().prefix(2))
        m.monthSpend = month
        m.monthCap = cfg.budget.monthlyHardUSD
        // 2026-10-26 (owner): the last call's cost. PB-92: the tip scores are not shown to the PM (spec Q8).
        m.lastCallLine = ce.lastCallLine
        m.lastCallDetail = ce.lastCallDetail
        m.thisCallSpend = st.callSpentUSD
        // 0.9.6 Б1: the economy switch shows when there is something to save: any API key (or the agent, or economy on)
        m.agentOn = cfg.callAgent.enabled || !SpendWatch.connected.isEmpty
        m.economy = SpendWatch.economyOn
        m.canSendNotion = !live && ce.canSendNotionCached
        // PB-130: Continue call, while the last ended call can be continued (no notice of any kind, only the row)
        m.continueOffer = ce.continueOffer(isLive: live)
        m.continueTip = m.continueOffer == nil ? "" : ce.continueTooltip()
        m.notionResult = ce.notionResult
        m.micMissing = AVCaptureDevice.authorizationStatus(for: .audio) != .authorized
        m.helpKey = HotKeys.shared.combo(.help).display
        m.pauseKey = HotKeys.shared.combo(.pause).display
        if !opening { panel?.place() }      // PB-346: on opening, show() places the panel once, right after this
    }

    @objc func startCall() { MainActor.assumeIsolated { if gatedToSignIn() { return }; StartCallWindow.startNow(delegate: self) } }      // A1: Meeting Sheet Quick

    /// 0.9.6 (owner): the app's theme, "system" follows the Mac. Every window, the tips window included, takes it at once.
    static func applyAppearance(_ v: String) {
        NSApp.appearance = v == "light" ? NSAppearance(named: .aqua) : v == "dark" ? NSAppearance(named: .darkAqua) : nil
    }
    /// Redesign block 1: the app's style (Classic, Roadbook, Broadsheet). Views that read a theme colour redraw at once;
    /// the tips window (a web view) hears PNStyleChanged and sets data-style.
    static func applyStyle(_ v: String) {
        // PB-152: an unknown value reads as this build's default (PNDefaultStyle), not the package's Roadbook
        PNThemeModel.shared.style = PNStyle(rawValue: v) ?? PNStyle(config: AppConfig.buildDefaultStyle)
    }
    @objc func openHome() {
        if MainActor.assumeIsolated({ gatedToSignIn() }) { return }
        MainActor.assumeIsolated {
            // 0.8.7.1: Home (menu, Dock, Command-0) on a closed window starts at Home, not on the call page left open
            if HomeWindow.window?.isVisible != true { HomeNav.shared.path = []; HomeNav.shared.followUp = nil }
            HomeWindow.show(delegate: self)
        }
    }
    @objc func sendToNotion() {
        guard !CallEngine.shared.isRunning, CallEngine.shared.restoreLastCall(), let f = CallEngine.shared.lastFile else { return }
        // PB-6 T4a: the PM's own Send to Notion: a page deleted from Notion asks "Send it again?" first
        MainActor.assumeIsolated { NotionWriteGate.manual(file: f, origin: .panel) { CallEngine.shared.writeToNotion(file: f) } }
    }
    @objc func openSetup() { MainActor.assumeIsolated { SetupWindow.show() } }
    @objc func exportDiagnostics() { MainActor.assumeIsolated { Diagnostics.export() } }
    @objc func copyDiagnostics() { MainActor.assumeIsolated { Diagnostics.copyText() } }
    @objc func openOnboarding() { MainActor.assumeIsolated { if gatedToSignIn() { return }; OnboardingWindow.show() } }
    @objc func openSettings() { MainActor.assumeIsolated { if gatedToSignIn() { return }; SettingsWindow.show() } }
    @objc func openHowItWorks() { MainActor.assumeIsolated { HowItWorksWindow.show() } }
    /// PB-443: signed out (or before the session is known) the standard macOS About panel with the version, no Settings.
    @objc func openAbout() {
        MainActor.assumeIsolated {
            guard SignInGate.isOpen else { NSApp.orderFrontStandardAboutPanel(nil); NSApp.activate(ignoringOtherApps: true); return }
            SettingsWindow.show(tab: "about")
        }
    }
    /// 0.16.0 (D3): Pacenote > Check for Updates…: a version waiting installs (after the call during a call),
    /// otherwise a check whose answer shows in About > Updates.
    @objc func checkForUpdates() {
        let up = UpdateService.shared
        if up.newVersion != nil { up.install() } else { up.checkNow() }
        openAbout()      // PB-443: signed out the standard About panel, not Settings
    }
    @objc func openSettingsTab() { MainActor.assumeIsolated { SettingsWindow.show() } }

    /// Same as the tips window's own controls (the window owns the pause and mic state). Pacenote 0.8 (F2).
    @objc func togglePause() { pushTips("window.LiveTips && LiveTips.togglePause()") }
    @objc func helpNow() { pushTips("window.LiveTips && LiveTips.help()") }
    @objc func toggleMute() { pushTips("window.LiveTips && LiveTips.toggleMute()") }
    func pushTips(_ js: String) {
        guard lastStatus.state == "recording" else { return }
        if tips == nil { showTips() }
        MainActor.assumeIsolated { tips?.push(js) }
    }

    /// 2026-10-23: the audio helper failed for a whole call and nothing said so. A red card in the window
    /// (once per call) and a menu line when the helper keeps exiting and no line has been written.
    var noAudioWarned: String?
    var noAudioSince: Date?
    func warnIfNoAudio(_ st: EngineStatus) {
        let failing = ["recording", "standby"].contains(st.state) && st.lines == 0 && st.errors.contains { $0.contains("audiocap") && $0.contains("exited") }
        if !failing { noAudioSince = nil; return }
        if noAudioSince == nil { noAudioSince = Date() }
        guard Date().timeIntervalSince(noAudioSince!) > 30, noAudioWarned != st.file else { return }
        noAudioWarned = st.file
        let uk = config.uiLanguage == "uk"
        _ = uk
        let item: [String: Any] = ["kind": "tip", "level": "red", "gist": L("tips.noAudio.title"),
                                   "items": [L("tips.noAudio.body")],
                                   "t": DateFormatter.localizedString(from: Date(), dateStyle: .none, timeStyle: .medium)]
        if let d = try? JSONSerialization.data(withJSONObject: [item]), let js = String(data: d, encoding: .utf8) {
            if tips == nil { showTips(status: st) }      // PB-164 (fix round 7): the status this tick just read
            MainActor.assumeIsolated { tips?.push("window.addItems && window.addItems(\(js))") }
        }
    }

    /// PB-104 (rules/recording.yaml > muted_mic): "Your mic is muted in Pacenote" with Unmute, an app notice (the tips
    /// window, the menu bar panel and the icon's dot), never the focus. The recorder decides when (mic_muted_warn).
    var mutedNotice: UUID?
    var mutedWarnSeen = 0
    var mutedWarnCall: String?
    func warnIfMicMuted(_ st: EngineStatus) {
        if mutedWarnCall != st.file { mutedWarnCall = st.file; mutedWarnSeen = 0 }     // every call counts from 0
        MainActor.assumeIsolated {
            let open = mutedNotice.map { NoticeCenter.shared.isOpen($0) } ?? false
            switch MutedMicNotice.step(recording: st.state == "recording", muted: st.mic == "muted",
                                       warn: st.micMutedWarn, seen: mutedWarnSeen, open: open) {
            case .post: mutedNotice = NoticeCenter.shared.post(L("notice.micMuted"), level: .warning, action: .unmute)
            case .dismiss: if let id = mutedNotice { NoticeCenter.shared.dismiss(id) }; mutedNotice = nil
            case .none: break
            }
        }
        mutedWarnSeen = max(mutedWarnSeen, st.micMutedWarn)
    }

    /// PB-104: Unmute from the notice: the mic goes on whether the tips window is open or not (a set, not a toggle).
    func unmuteMic() {
        CallRecorder.shared.micMuted = false
        try? FileManager.default.removeItem(atPath: (appRoot as NSString).appendingPathComponent("control/mic_muted"))
        MainActor.assumeIsolated { tips?.push("window.LiveTips && LiveTips.unmute && LiveTips.unmute()") }
    }

    /// End call from the hot key, the menu or the floating controls: asked in the tips when they are open, otherwise
    /// in an open Pacenote window or the menu bar panel.
    @objc func endCall() {
        MainActor.assumeIsolated {
            if let t = tips, t.window?.isVisible == true { t.window.orderFront(nil); askEndCall(from: .tips) }
            else { askEndCall(from: .window) }
        }
    }

    /// PB-164 (fix round 7): status.json is read on the poll queue; `then` runs on the main thread with it.
    @MainActor
    func readStatus(_ then: @escaping @MainActor (EngineStatus) -> Void) {
        let path = CallEngine.shared.statusPath
        BackgroundIO.pollQueue.async {
            let st = EngineStatus.load(path: path)
            DispatchQueue.main.async { MainActor.assumeIsolated { then(st) } }
        }
    }

    /// 0.26.0 (block 2): "End the call?" inline (no alert): End call, End and start <next> (Up next), Cancel.
    @MainActor
    func askEndCall(from origin: AskOrigin) {
        readStatus { [weak self] st in self?.askEndCall(from: origin, status: st) }
    }

    @MainActor
    private func askEndCall(from origin: AskOrigin, status st: EngineStatus) {
        guard AskRules.isLive(running: CallEngine.shared.isRunning, state: st.state) else {
            if origin == .tips { tips?.window?.close() }      // the call is over: End call only closes the window
            return
        }
        // 0.26.3 (beta report 20.11): End call pressed again while "End the call?" is open ends the call. Before, every
        // press replaced the question with a new one, so the call went on until the PM found the question elsewhere.
        if AskCenter.shared.current?.kind == "end-call" {
            AppLog.app("call: End call pressed again, ending")
            AskCenter.shared.cancel(kinds: ["end-call"])
            endCallNow()
            return
        }
        let next = UpNext.shared.first
        let choices: [Ask.Choice] = AskRules.endCallButtons(hasNext: next != nil).map { id in
            switch id {
            case "end": return Ask.Choice(id: id, title: L("menubar.endCall"), role: .danger)
            case "end-start": return Ask.Choice(id: id, title: L("tw.endAndStart", ["title": next?.effectiveTitle ?? ""]), role: .primary)
            default: return .cancel()
            }
        }
        AskCenter.shared.ask(kind: "end-call", origin: origin, title: L("tw.endQ"),
                             info: L(tips != nil ? "tw.endInfo" : "alert.endCall.body"), choices: choices) { [weak self] id in
            guard let self = self else { return }
            self.readStatus { [weak self] now in
                guard let self, AskRules.isLive(running: CallEngine.shared.isRunning, state: now.state) else { return }   // it ended meanwhile
                if id == "end-start", let n = next { self.performSwitch(to: n) } else { self.endCallNow() }
            }
        }
    }

    /// Ends the live call; a recorder the app does not own any more is finished as an orphan (the tips show Call ended).
    @MainActor
    func endCallNow() {
        MeetingEndWatch.shared.noteManualEnd()       // 0.27.2: why the call did not stop by itself, in app.log
        let owned = CallEngine.shared.isRunning
        CallEngine.shared.endReason = "end_call"        // PB-130: the call can be continued
        CallEngine.shared.stop()
        guard let t = tips else { return }
        t.markEnding()
        if !owned {
            CallEngine.shared.finishOrphan { [weak t] file, saved, lines in
                t?.showCallEnded(["saved": saved, "file": file, "lines": lines])
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        PerfSampler.shared.flush(end: "quit")          // a call cut by the quit still leaves its line in perf-calls.jsonl
        CallRecorder.shared.stopAndWait()              // 0.9.5: a recording is saved before the app quits
        EvidenceService.callEnded()                    // PB-52 S5: no call-active.json outlives the app
        MainActor.assumeIsolated { EvidenceService.shared.endForQuit() }   // PB-382: no memory pass outlives the app (an update installs on quit too)
        MainActor.assumeIsolated { AnalyticsTracker.shared.quit() }   // 0.19.0: app_quit, the queue sealed for next launch
        MainActor.assumeIsolated { LocalAIService.shared.stop() }
        NotionMirrorService.shared.stopForQuit()       // PB-167: a paused mirror never outlives the app holding its lock
        MainActor.assumeIsolated { AppsLinkService.shared.shutdown() }   // PB-385: the link process stops on the stop line (or the closed pipe)
        MainActor.assumeIsolated { GoogleService.sweepDownloads() }  // PB-116: a download cut by the quit is deleted
        tips?.setSplit(false, animate: false)          // keep the saved tips window at its normal width
        BackgroundIO.flushSaves()                      // PB-164 (fix round 7): queued saves (history, Up next, caches) land
    }

    /// 0.26.0 (block 3): Quit during a call asks in the menu bar panel (no alert) and answers later; every way the
    /// question closes (Cancel, the panel closed, another question) answers too, so Quit never hangs.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // 0.26.0 (review 5): a recorder the app no longer owns (an orphan after a restart) is a live call too
        let live = AskRules.isLive(running: CallEngine.shared.isRunning, state: EngineStatus.load(path: CallEngine.shared.statusPath).state)
        guard live else { return .terminateNow }
        MainActor.assumeIsolated {
            // PB-443: the sign-in gate reads the polled status; a fresh live one keeps it open, so a signed-out Quit
            // during a call (an orphan recorder too) still shows its question instead of being cancelled
            if !callIsLive { lastStatus = EngineStatus.load(path: CallEngine.shared.statusPath) }
            AskCenter.shared.ask(kind: "quit", origin: .panel, title: L("alert.quit.title"), info: L("alert.quit.body"),
                                 choices: [Ask.Choice(id: "quit", title: L("alert.quit.confirm"), role: .danger), .cancel()],
                                 cancelled: { NSApp.reply(toApplicationShouldTerminate: false) }) { _ in
                // the stop file ends an orphan recorder too; it saves its transcript on its own
                if AskRules.isLive(running: CallEngine.shared.isRunning, state: EngineStatus.load(path: CallEngine.shared.statusPath).state) {
                    CallEngine.shared.stop(quitting: true) {
                        NSApp.reply(toApplicationShouldTerminate: true)
                    }
                } else {
                    NSApp.reply(toApplicationShouldTerminate: true)
                }
            }
        }
        return .terminateLater
    }
    @objc func quitByPerson() { MainActor.assumeIsolated { ScreenGrantFlow.disarm(); NSApp.terminate(nil) } }
    @objc func requestMic() { AVCaptureDevice.requestAccess(for: .audio) { _ in } }

    @objc func showTips() { showTips(status: nil) }

    /// PB-164 (fix round 7): the status comes from the menu bar poll (or the caller's own fresh copy); status.json is
    /// read on a background queue only before the first poll has landed, and the window opens when it is read.
    func showTips(status given: EngineStatus?) {
        // a status that opens no window may be a tick old (a call that just started): read the file then
        if let st = given ?? (statusPolled ? lastStatus : nil), openTipsIfLive(st) { return }
        MainActor.assumeIsolated {
            readStatus { [weak self] st in
                guard let self else { return }
                self.lastStatus = st
                self.openTipsIfLive(st)
            }
        }
    }

    @discardableResult private func openTipsIfLive(_ st: EngineStatus) -> Bool {
        // 2026-10-27 (owner): reopens a closed tips window for the call in progress, also in standby.
        if ["recording", "standby", "loading_model"].contains(st.state) || CallEngine.shared.isRunning,
           let t = CallEngine.shared.appTipsFile ?? st.tipsFile {
            openTips(for: CallFiles(tips: t, inbox: st.inboxFile ?? "", status: CallEngine.shared.statusPath,
                                    control: (CallEngine.shared.appRoot as NSString).appendingPathComponent("control")))
            return true
        }
        return false
    }

    @objc func showDemo() { UsageLog.log("demo_opened", ["kind": "call"]); openDemo("--prompter-demo") }
    @objc func showDemoPresentation() { UsageLog.log("demo_opened", ["kind": "presentation"]); openDemo("--prompter-demo-presentation") }
    @objc func openFeatures() { MainActor.assumeIsolated { FeaturesWindow.show() } }
    // PB-443: signed out (or before the session is known) the What's New window, not Settings
    @objc func openWhatsNew() { MainActor.assumeIsolated { if !SignInGate.isOpen { WhatsNewWindow.show(); return }; SettingsWindow.show(tab: "help", anchor: SettingsSearch.whatsNewAnchor) } }
    func openDemo(_ flag: String) {
        MainActor.assumeIsolated {
            tips?.window?.close()
            let c = PrompterController(args: prompterArgs(["LiveTips", flag]))
            c.show()
            tips = c
        }
    }

    /// `fresh` (PB-130 Continue call): never reuse the open window of the same tips file. Part 1's window is in the
    /// ended state (End call, "New call", "Ending the call..." in the feed); a new window replays part 1's tips as history.
    func openTips(for call: CallFiles, fresh: Bool = false) {
        MainActor.assumeIsolated {
            // QA 26.10: one tips window per call; a second click brings the open one forward.
            // 2026-11-10 (owner): the tips window and Home are never open together: opening the tips closes Home.
            if !fresh, let t = tips, t.args.tips == call.tips, let w = t.window, w.isVisible {
                HomeWindow.window?.close()
                w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); return
            }
            tips?.window?.close()
            var a = PrompterArgs()
            a.tips = call.tips
            a.inbox = call.inbox
            a.status = call.status
            a.control = call.control
            a.html = Bundle.main.resourceURL?.appendingPathComponent("tips/index.html").path ?? ""
            // Pacenote 0.8: the window is titled with the call, the brand sits in the title bar.
            let ce = CallEngine.shared
            a.title = ce.renamed ?? (ce.callRequest["title"] as? String) ?? lastStatus.project ?? L("app.name")
            let c = PrompterController(args: a)
            c.show()
            tips = c
            HomeWindow.window?.close()
        }
    }
}

struct CallFiles {
    var tips: String
    var inbox: String
    var status: String
    var control: String
}

// MARK: - Start call

@MainActor
final class StartCallModel: ObservableObject {
    /// 2026-10-27 (owner, Up next): every call set up here has an id; its preparation is tied to it.
    var id = UUID()
    /// The base path of this call's finished preparation (<root>/live/prep-...), set when it is ready.
    @Published var prepBase: String?
    @Published var prepFailed = false
    /// PB-163: why the last preparation failed, one line without secrets (nil: unknown or not failed).
    var prepFailReason: String?
    /// PB-163: the calendar end of this call; nil for a call set up by hand (UpNextWindow takes a fallback length).
    var callEnd: Date?
    /// 2026-10-27 (owner, calendars): the calendar event this call is, its series, and where the settings came from.
    @Published var calEventID: String?
    var seriesKey: String?
    var calendarKey: String?          // "<account>|<calendar>": the project last used for this calendar is suggested
    @Published var appliedFrom: String?
    @Published var target = ""          // "project:<slug>" | "workspace:<name>"
    @Published var title = ""
    @Published var audience = "auto"
    @Published var callType = "auto"
    // 0.8.7 (H2): Sales mode on top of any type, with the method (rules/sales.yaml); remembered for the series
    @Published var salesEnabled = false
    @Published var salesMethod = ""
    @Published var salesTouched = false
    /// 0.25 (review 7): a Transcript call hides the Sales switch, so the saved choice stays but is not sent with it.
    var salesActive: Bool { salesEnabled && callType != "transcript" }
    /// 0.8.5 (P2): the deck of a Presentation call, its speakers, slide owners and timing.
    @Published var deck = DeckSetup()
    @Published var publicCall = false            // D3: a webinar or an event with strangers: new voices are not saved
    /// 0.9.5: record this call: "off", "audio" or "video" (Settings > Call recording gives the default)
    @Published var recording = AppConfigStore.shared.config.recording.defaultForCall
    @Published var hiringRole = "observer"      // interview: observer | interviewer | coach (as in the skill)
    @Published var tipModel = ""                // "" = the model from Settings > AI
    @Published var language = "uk" { didSet { languageAt = Date() } }
    /// PB-266: when `language` was set (a series entry or a saved Up Next call: when that was saved), so a later pick in
    /// the tips window for this project wins at the start.
    var languageAt = Date()
    /// PB-381: the brief language picked by hand for this call (nil: the call's first language); kept with the call in Up Next.
    var briefLanguage: String?
    @Published var note = ""
    /// 2026-10-26 (owner): a template instead of an empty field; empty lines of it are not sent.
    /// 2026-10-27 (owner): the template follows the interface language; no Ukrainian words in an English UI.
    nonisolated static let templates = ["en": "Goal: \nParticipants: \nOpen questions: \nWhere to look (document names, links): ",
                            "uk": "Мета: \nУчасники: \nВідкриті питання: \nДе дивитись (назви документів, посилання): "]
    static var uiLang: String { AppConfigStore.shared.config.uiLanguage == "uk" ? "uk" : "en" }
    static var contextTemplate: String { templates[uiLang]! }
    nonisolated static let allTemplates = templates.values.joined(separator: "\n") + "\nДе дивитись (документи, посилання): \nДе дивитись (папки, документи, посилання): "
    @Published var context = ""          // 0.8.7 (G1): empty; the hint is a placeholder
    /// An untouched template in the other language (or an older one) is replaced by this language's.
    func refreshTemplate() {
        let t = context.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty || StartCallModel.allTemplates.contains(t) { context = "" }
    }
    /// 2026-10-27 (owner): "Add folder" like in Cowork; the context then names only files or links.
    @Published var folders: [String] = []
    @Published var useProjectFolder = true     // 2026-10-27 (owner): the project folder can be left out of the preparation
    nonisolated static func isDir(_ path: String) -> Bool { var d: ObjCBool = false; return FileManager.default.fileExists(atPath: path, isDirectory: &d) && d.boolValue }

    /// 2026-10-28 (owner): folders or single files (one document from Downloads, not the whole folder).
    func addFolders() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true; p.canChooseFiles = true; p.allowsMultipleSelection = true
        p.message = L("call.pickMessage")
        p.prompt = "Add"
        if let r = root { p.directoryURL = URL(fileURLWithPath: r) }
        guard p.runModal() == .OK else { return }
        for u in p.urls where !folders.contains(u.path) { folders.append(u.path) }
    }
    /// When the call is: today, the next full hour (17:00). Goes into the Cowork request and the call request.
    @Published var callDate = StartCallModel.nextFullHour()

    static func nextFullHour(from now: Date = ShotDemo.now) -> Date {
        let cal = Calendar.current
        let start = cal.dateInterval(of: .hour, for: now)?.start ?? now
        return cal.date(byAdding: .hour, value: 1, to: start) ?? now
    }

    /// The call context without the template lines left empty ("Мета: " with nothing after it).
    var cleanContext: String { cleanContext(dirs: Set(folders.filter { Self.isDir($0) })) }

    /// Review round 10: the same text with the added folders already sorted into folders (`dirs`) and files, so a call
    /// start builds it on the main thread with no file check (the start looks the folders up in the background).
    func cleanContext(dirs: Set<String>) -> String {
        Self.cleanContext(context, folders: folders, dirs: dirs, uiLanguage: Self.uiLang)
    }

    nonisolated static func cleanContext(_ context: String, folders: [String], dirs: Set<String>, uiLanguage: String) -> String {
        let lines = context.split(separator: "\n", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        func isHeader(_ t: String) -> Bool { t.hasSuffix(":") && !t.dropLast().contains(":") }
        var out: [String] = []
        for (i, t) in lines.enumerated() where !t.isEmpty {
            if isHeader(t) {
                // An empty template line goes; a header with its list on the next lines stays (QA 26.10).
                let next = lines[(i + 1)...].first { !$0.isEmpty }
                if next == nil || isHeader(next!) || StartCallModel.allTemplates.contains(next!) { continue }
            }
            out.append(t)
        }
        let fl = folders.filter { dirs.contains($0) }, fi = folders.filter { !dirs.contains($0) }
        if !fl.isEmpty { out.append((uiLanguage == "uk" ? "Папки: " : "Folders: ") + fl.joined(separator: "; ")) }
        if !fi.isEmpty { out.append((uiLanguage == "uk" ? "Файли: " : "Files: ") + fi.joined(separator: "; ")) }
        return out.joined(separator: "\n")
    }

    /// The PM's own projects on this call: the project, or every project of the workspace that has a config here.
    var pmProjects: [String] {
        if let p = project { return [p.name] }
        if let w = workspace { return registry.projects.filter { w.projects.contains($0.slug) && $0.status != "archived" }.map(\.name) }
        return []
    }

    /// Names from the "Учасники:" / "Participants:" line: the only names the speaker cards offer.
    /// The PM's own names (Settings > General) are left out: the PM's voice is the microphone.
    var participants: [String] {
        let me = Set(AppConfigStore.shared.config.nameAliases.map { $0.lowercased() })
        let lines = context.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        guard let i = lines.firstIndex(where: { $0.range(of: "^(учасники|participants|attendees)\\s*:", options: [.regularExpression, .caseInsensitive]) != nil }) else { return [] }
        var text = String(lines[i].drop(while: { $0 != ":" }).dropFirst())
        for l in lines[(i + 1)...] {                // names may go on the next lines, until the next "Header:"
            if l.range(of: "^[^,;]{1,40}:", options: .regularExpression) != nil { break }
            text += "," + l
        }
        // QA 26.10: only the PM's own full name or a single-word alias is left out, not every namesake.
        return text.replacingOccurrences(of: " and ", with: ",").replacingOccurrences(of: " і ", with: ",")
            .split(whereSeparator: { ",;".contains($0) })
            .map { $0.trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "-•*"))) }
            .flatMap(PeopleSides.splitGlued)        // 0.14.0: "Inna B. Anton S." lost its comma: two people
            .map { n -> String in               // 0.25 (QA): "Sarah Lee." ends the sentence; "Sarah M." keeps its initial
                guard n.hasSuffix("."), let last = n.split(separator: " ").last, last.count > 2 else { return n }
                return String(n.dropLast())
            }
            .filter { n in !n.isEmpty && !me.contains(n.lowercased()) }
    }
    @Published var prep: PrepInfo?
    /// All preparations in the project's live folder (last 14 days), newest first, and the one chosen by hand.
    @Published var prepList: [PrepInfo] = []
    @Published var chosenPrep: String?           // file name in <root>/live; nil = automatic
    /// H2 (PB-58, fix round 7): the file the PM picked in the picker. Start call also fills chosenPrep by title and
    /// time, so only this says the choice was the PM's (crm_chosen).
    var pickedPrep: String?
    /// PB-89: where the PM pressed Start (call_started.from, a start_from value); "" = a place with no value, not sent.
    var startFrom = ""
    /// "default" | "builtin" | "uid:<UID>" (same values as the recorder's mic_device and the window's Mic menu).
    @Published var micDevice = UserDefaults.standard.string(forKey: "micDevice") ?? "default" {
        didSet { UserDefaults.standard.set(micDevice, forKey: "micDevice") }
    }
    @Published var micInputs: [MicInput] = []
    /// Open the window now and start recording when the call begins (the other side speaks, or Start).
    @Published var standby = UserDefaults.standard.object(forKey: "standby") as? Bool ?? true {
        didSet { UserDefaults.standard.set(standby, forKey: "standby") }
    }
    /// PB-268: this call is an online meeting (its calendar event has a Meet, Zoom or Teams link), so in standby the
    /// PM's own speech starts the recording too. An event with no link (in person) waits for the other side or Start.
    var meetingEvent: Bool {
        guard let id = calEventID, let e = CalendarService.shared.event(id) else { return false }
        return !(e.link ?? "").trimmingCharacters(in: .whitespaces).isEmpty
    }
    struct MicInput: Decodable, Hashable { var uid: String; var name: String; var builtin: Bool; var `default`: Bool }

    /// Inputs the Mac sees now, from the recorder's audiocap (--list-inputs). Empty with an older audiocap.
    func loadMicInputs() {
        let appRoot = config.effectiveAppRoot(appSupport: AppPaths.support.path)
        let bin = (appRoot as NSString).appendingPathComponent("bin/audiocap")
        DispatchQueue.global().async {
            guard FileManager.default.isExecutableFile(atPath: bin) else { return }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: bin)
            p.arguments = ["--list-inputs"]
            let pipe = Pipe()
            p.standardOutput = pipe
            p.standardError = FileHandle.nullDevice
            guard (try? p.run()) != nil else { return }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            let list = (try? JSONDecoder().decode([MicInput].self, from: data)) ?? []
            DispatchQueue.main.async { self.micInputs = list }
        }
    }
    var defaultInputName: String? { micInputs.first { $0.default }?.name }
    var registry: ProjectRegistry { ProjectRegistryStore.shared.registry }
    var config: AppConfig { AppConfigStore.shared.config }

    init() {
        target = registry.lastUsed
        applyProjectDefaults()
    }

    /// `matches` = the prep was made for this call's title; only such a prep is adopted on start.
    struct PrepInfo { var heading: String; var made: Date; var file: String; var matches: Bool }

    /// Same as `slugify` in live-transcriber `lt` and transcriber.py.
    nonisolated static func slugify(_ s: String) -> String {
        let cleaned = s.replacingOccurrences(of: "[^\\p{L}\\p{M}\\p{N}_\\s-]", with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let slug = cleaned.replacingOccurrences(of: "[\\s_]+", with: "-", options: .regularExpression)
        return slug.isEmpty ? "meeting" : String(slug.prefix(60))
    }

    /// Same as `title_match` in `lt`: equal, or one contains the other (4+ characters), hyphens ignored.
    nonisolated static func titleMatch(_ a: String, _ b: String) -> Bool {
        // Spaces and hyphens do not count: "Standup" = "stand-up", and a project prefix still matches.
        let a = slugify(a).replacingOccurrences(of: "-", with: ""), b = slugify(b).replacingOccurrences(of: "-", with: "")
        return a == b || (min(a.count, b.count) >= 4 && (a.contains(b) || b.contains(a)))
    }

    /// The title the call will get (the same fallback as `requestJSON`).
    var effectiveTitle: String { title.isEmpty ? (project?.name ?? workspace?.name ?? "Meeting") : title }

    private var scanPrepSeq = 0

    /// A prep made in Cowork (prep-*.brief.md in <project folder>/live, younger than 3 h). The recorder
    /// adopts only a prep whose name matches the call title (`lt prep-check --adopt-prep`). Runs off the main thread.
    func scanPrep() {
        guard let root = root else { prep = nil; prepList = []; return }
        let live = (root as NSString).appendingPathComponent("live")
        let callTitle = effectiveTitle
        let chosen = chosenPrep
        scanPrepSeq += 1
        let seq = scanPrepSeq
        BackgroundIO.workQueue.async { [weak self] in
            let fm = FileManager.default
            var best: PrepInfo?
            var all: [PrepInfo] = []
            for path in CallLayout.prepFiles(live: live, suffix: ".brief.md") {
                let n = (path as NSString).lastPathComponent
                guard let m0 = (try? fm.attributesOfItem(atPath: path))?[.modificationDate] as? Date,
                      ShotDemo.now.timeIntervalSince(m0) < 14 * 86400 else { continue }
                var m = m0
                if let r = n.range(of: "^prep-\\d{4}-\\d\\d-\\d\\d-\\d{4}", options: .regularExpression) {
                    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"
                    if let when = f.date(from: String(n[r].dropFirst(5))), when > m0, when.timeIntervalSince(ShotDemo.now) < 12 * 3600 {
                        m = min(ShotDemo.now, max(m0, when.addingTimeInterval(-2 * 3600)))
                    }
                }
                let core = String(n.dropFirst("prep-".count).dropLast(".brief.md".count))
                    .replacingOccurrences(of: "^(\\d{4}-\\d\\d-\\d\\d(-\\d{4})?-)+", with: "", options: .regularExpression)
                let first = (try? String(contentsOfFile: path, encoding: .utf8))?.split(separator: "\n").first.map(String.init) ?? n
                let heading = first.replacingOccurrences(of: "# Live Brief (prep):", with: "").replacingOccurrences(of: "# Live Brief:", with: "")
                    .replacingOccurrences(of: "#", with: "").trimmingCharacters(in: .whitespaces)
                let headTitle = heading.replacingOccurrences(of: "\\s*\\((prep|[^)]*\\d{4}-\\d\\d-\\d\\d)[^)]*\\)\\s*$", with: "", options: .regularExpression)
                let matches = Self.titleMatch(core, callTitle) || (!headTitle.isEmpty && Self.titleMatch(headTitle, callTitle))
                all.append(PrepInfo(heading: heading.isEmpty ? n : heading, made: m, file: n, matches: matches))
                if ShotDemo.now.timeIntervalSince(m) >= 3 * 3600 { continue }
                if let b = best, b.matches && !matches || (b.matches == matches && b.made > m) { continue }
                best = PrepInfo(heading: heading.isEmpty ? n : heading, made: m, file: n, matches: matches)
            }
            let sorted = all.sorted { $0.made > $1.made }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.scanPrepSeq == seq else { return }
                    self.prepList = sorted
                    if let c = chosen ?? self.chosenPrep, let p = sorted.first(where: { $0.file == c }) {
                        self.prep = PrepInfo(heading: p.heading, made: p.made, file: p.file, matches: true)
                    } else {
                        if self.chosenPrep != nil { self.chosenPrep = nil }
                        self.pickedPrep = nil
                        self.prep = best
                    }
                }
            }
        }
    }

    /// Full path of the chosen prep brief (nil = automatic).
    var chosenPrepPath: String? {
        guard let c = chosenPrep, let root = root else { return nil }
        return CallLayout.prepPath(live: (root as NSString).appendingPathComponent("live"), name: c)
    }

    var targetName: String { project?.name ?? workspace?.name ?? L("call.theProject") }

    /// "Prepare now": the request for Claude Code (PrepRunner).
    func prepRequest() -> PrepRunner.Request? {
        prepRequest(context: cleanContext)
    }

    func prepRequest(context: String) -> PrepRunner.Request? {
        guard let root = root, !root.isEmpty else { return nil }
        let ws = workspace ?? registry.workspaces.first { w in w.projects.contains(project?.slug ?? "\u{0}") }
        return PrepRunner.Request(title: effectiveTitle, date: callDate, projectName: targetName,
                                  slug: project?.slug ?? workspace?.name.lowercased() ?? "", root: root,
                                  config: project?.config ?? "", audience: audience, callType: callType, hiringRole: hiringRole,
                                  languages: startLanguages, briefLanguage: briefLanguage, context: context,   // PB-315: the ones the call starts with
                                  workspaceRoot: (ws?.root == root) ? "" : (ws?.root ?? ""), folders: folders,
                                  useProjectFolder: useProjectFolder && workspace?.name != ProjectRegistry.defaultWorkspaceName, callID: id,   // 0.9.0: never read the app folder
                                  deck: callType == "presentation" && deck.info != nil ? deck : nil,
                                  salesMethod: SalesMethod.forCall(enabled: salesActive, chosen: salesMethod),     // PB-111
                                  company: project?.crmCompanyName ?? "")
    }

    /// Phrase to paste into Cowork to make a prep for this call.
    var prepPhrase: String {
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd HH:mm"
        let t = title.isEmpty ? "the call" : "\"\(title)\""
        let ctx = cleanContext
        return "Prepare live tips for \(t) on \(f.string(from: callDate)), project \(targetName). Use this title exactly for the prep files" +
            (ctx.isEmpty ? "" : ". Context:\n\(ctx)")
    }

    var project: Project? { registry.projects.first { "project:" + $0.slug == target } }
    var workspace: Workspace? { registry.workspaces.first { "workspace:" + $0.name == target } }
    var root: String? { project?.root ?? workspace?.root }

    /// 0.9.0 (owner): no project or workspace chosen: the call goes to the app's own live folder ("My calls").
    func useDefaultTargetIfEmpty() {
        guard target.isEmpty else { return }
        target = "workspace:" + ProjectRegistry.defaultWorkspaceName
    }

    /// Two seconds to see the right project is chosen: people from its config, Claude on or off,
    /// the last call with it and how fresh the Notion mirror is.
    var details: String {
        var parts: [String] = []
        if let p = project {
            let team = p.people.filter { $0.side == "team" }.count, client = p.people.filter { $0.side == "client" }.count
            parts.append(L("call.det.people", ["team": "\(team)", "client": "\(client)"]))
            parts.append(p.apiAllowed ? L("call.det.claudeOn") : L("call.det.localOnly"))
        } else if let w = workspace {
            parts.append(L("call.det.projects") + w.projects.joined(separator: ", "))
        } else { return "" }
        let rel = RelativeDateTimeFormatter()
        if let s = registry.lastUsedAt[target], let d = ISO8601DateFormatter().date(from: s) {
            parts.append(L("call.det.lastCall") + rel.localizedString(for: d, relativeTo: ShotDemo.now))
        } else {
            parts.append(L("call.det.first"))
        }
        let cfg = AppConfigStore.shared.config
        if !cfg.workRoot.isEmpty {
            let st = LiveStatusStore.shared.mirrorStatus
            switch st.health() {
            case "ok", "stale": parts.append(L("call.det.mirror") + rel.localizedString(for: st.lastRunUTC ?? ShotDemo.now, relativeTo: ShotDemo.now) + (st.health() == "stale" ? L("call.det.stale") : ""))
            case "failed": parts.append(L("call.det.mirrorFailed"))
            default: parts.append(L("call.det.noMirror"))
            }
        }
        return parts.joined(separator: " · ")
    }

    var languagePicked = false                // the PM chose it on this call, before the start (the hint says so)
    var languageTouched = false               // the PM chose a language by hand: project changes keep it
    func applyProjectDefaults() {
        // 0.8.7 (H2): Sales follows the series (last choice for this title), else the project's default
        if !salesTouched {
            let key = "sales." + EditLog.seriesKey(title)
            if let saved = UserDefaults.standard.string(forKey: key), !title.isEmpty {
                salesEnabled = saved != "off"; salesMethod = saved == "off" ? "" : saved
            } else if let p = project {
                salesEnabled = p.salesEnabled; salesMethod = p.salesMethod
            }
        }
        // QA 26.10: the language follows the project (English client -> English) until the PM picks one.
        guard !languageTouched else { return }
        // 0.25 (R5): otherwise the languages of Settings > Transcription (Ukrainian and English when not set)
        // PB-266: the languages last picked in the tips window for this project come first; an English client puts
        // English first and keeps the other Settings languages (it used to drop them: English only)
        let own = AppConfigStore.shared.config.callLanguage
        language = CallLanguageDefaults.start(remembered: rememberedLanguage?.value, settings: own,
                                              englishClient: project?.clientLanguage.lowercased().hasPrefix("english") ?? false)
    }

    /// PB-266: the key the tips window remembers this call's languages under (the start request's slug).
    var languageSlug: String { project?.slug ?? workspace?.name.lowercased() ?? "" }
    var rememberedLanguage: (value: String, at: Date?)? { CallLanguageDefaults.remembered(slug: languageSlug, in: .standard) }
    /// PB-315 (PREP-59): the languages this call starts with (a pick in the tips window made after `language` was set
    /// wins, as in `requestJSON`). Prepare sent the form's older languages, so the brief was Ukrainian for an English call.
    var startLanguages: [String] {
        let r = rememberedLanguage
        return CallLanguage.prepLanguages(language, setAt: languageAt, remembered: r?.value, rememberedAt: r?.at)
    }
    /// PB-315: the Meeting Sheet reads `language` for its own request, so it takes a later tips window pick when it
    /// opens and before it builds (the same rule as `requestJSON`; nothing changes without a newer pick).
    func adoptStartLanguages() {
        let r = rememberedLanguage, chosen = CallLanguageDefaults.newer(language, setAt: languageAt, remembered: r?.value, rememberedAt: r?.at)
        if chosen != language { language = chosen }
    }

    /// `participants`: the people of this call and of the series' earlier calls (StartCallModel.lookUp, read off the main
    /// thread).
    /// Review round 10: everything it needs from files comes in `found` (looked up off the main thread by `lookUp`), so
    /// the start builds its request on the main thread with no file check.
    func requestJSON(participants people: [String], found: StartFound) -> [String: Any]? {
        guard let root = root, !root.isEmpty else { note = L("call.noFolder"); return nil }
        // PB-266: a pick in the tips window made after this form's languages were set wins (an Up Next call or an open
        // form made before it); any set is sent in its order (en+uk was sent as uk+en)
        let r = rememberedLanguage, chosen = CallLanguageDefaults.newer(language, setAt: languageAt, remembered: r?.value, rememberedAt: r?.at)
        if chosen != language { language = chosen }
        let langs = CallLanguageDefaults.request(language)
        // PB-164 (fix round 8): the last used project is written on the ordered save queue, as a change of these two
        // fields of the saved registry (never a whole older copy over a Settings save). A file that is there but cannot be
        // read (a cloud folder still syncing it) is left as it is; with no file yet, this window's registry is saved
        let used = target, at = ISO8601DateFormatter().string(from: Date()), mine = registry
        BackgroundIO.saveQueue.async {
            let url = AppPaths.projects
            var reg: ProjectRegistry
            if !FileManager.default.fileExists(atPath: url.path) { reg = mine }
            else if let d = try? Data(contentsOf: url), let r = try? JSONDecoder().decode(ProjectRegistry.self, from: d) { reg = r }
            else { return }
            reg.lastUsed = used
            reg.lastUsedAt[used] = at
            try? reg.save(to: url)
        }
        let sentTitle = title.isEmpty ? (project?.name ?? workspace?.name ?? "Meeting") : title
        var o: [String: Any] = ["project_dir": root, "title": sentTitle,
                "slug": project?.slug ?? workspace?.name.lowercased() ?? "", "call_type": callType, "audience": audience,
                // PB-250: the call type kept for this series in the tips window, else "auto" (the engine reads the calendar)
                "call_kind": CallModeDefaults.request(slug: languageSlug, title: sentTitle, in: .standard),
                "hiring_role": callType == "interview" ? hiringRole : "", "tip_model": tipModel,
                "me_lang": langs.me, "langs": langs.langs, "me_langs": langs.meLangs,
                "context": cleanContext(dirs: found.folderDirs), "participants": people, "pm_projects": pmProjects,
                "workspace": workspace?.name ?? registry.workspaces.first { w in w.projects.contains(project?.slug ?? "\u{0}") }?.name ?? "",
                "scheduled_at": ISO8601DateFormatter().string(from: callDate), "mic_device": micDevice, "standby": standby,
                // PB-268: the PM's own speech may start a standby call on an online meeting. The mic check runs before
                // the recorder opens the mic (afterwards it would always be busy).
                "meeting_event": meetingEvent, "meeting_app": standby && AutoStart.micInUse(),
                "project_config": project?.config ?? "", "people": people, "people_team": peopleTeam,
                "voices_remember": !publicCall, "prep_file": found.prepFile ?? "",
                "crm_base": crmBase(prepFile: found.prepFile, briefPath: found.briefPath) ?? "",       // H2 (PB-58): the HubSpot link this window showed goes with the call
                "crm_event": crmOccurrence, "crm_chosen": crmChosen(prepFile: found.prepFile),     // fix round 6: what proves the link is this call's
                "recording": recording,
                "folders": folders,
                "sales": { () -> [String: Any] in
                    // PB-111: the call's one method (SalesMethod), the same value the prep and the sheet get
                    if !title.isEmpty { UserDefaults.standard.set(SalesMethod.forCall(enabled: salesEnabled, chosen: salesMethod) ?? "off", forKey: "sales." + EditLog.seriesKey(title)) }
                    return ["enabled": salesActive, "method": SalesMethod.forCall(enabled: true, chosen: salesMethod) ?? SalesMethod.defaultKey] }(),
                "workspace_root": { let ws = workspace ?? registry.workspaces.first { w in w.projects.contains(project?.slug ?? "\u{0}") }; return (ws?.root == root) ? "" : (ws?.root ?? "") }()]
        // PB-388: the calendar event this call starts from, as the phone calendar upload keys it (uid and start, read now:
        // a later move or delete of the event never changes it); kept with the call's sync state when it ends
        let ev = calEventID.flatMap { CalendarService.shared.event($0) }
        for (k, v) in CallSync.eventMeta(uid: ev.map { $0.uid ?? $0.id }, start: ev?.start) { o[k] = v }
        return o
    }

    var tipModelChoices: [String] {
        let c = AppConfigStore.shared.config
        let base = c.knownModels.isEmpty ? AppConfig.fallbackModels : c.knownModels
        return base.filter { ($0.contains("haiku") || $0.contains("sonnet") || $0.contains("opus") || $0.contains("fable")) && $0 != c.models.tip }
    }

    /// Full names of the team and the client from the project config (all projects of a workspace):
    /// the "Who is speaking?" card offers them, as in the skill. Names are never set by themselves.
    var peopleTeam: [String] {
        let ps = project.map { [$0] } ?? registry.projects.filter { workspace?.projects.contains($0.slug) ?? false }
        var seen = Set<String>()
        return ps.flatMap { $0.people.filter { $0.side == "team" }.map(\.name) }.filter { !$0.isEmpty && seen.insert($0.lowercased()).inserted }
    }

    var people: [String] {
        let ps = project.map { [$0] } ?? registry.projects.filter { workspace?.projects.contains($0.slug) ?? false }
        var seen = Set<String>()
        return ps.flatMap { $0.people.map(\.name) }.filter { !$0.isEmpty && seen.insert($0.lowercased()).inserted }
    }
}

// StartCallView moved to CallSetup.swift as CallSetupView (Pacenote 0.8, F4).


// MARK: - Up next: start, switch (2026-10-27, owner)

extension AppDelegate {
    /// A call is being recorded or waits for the other side (also a call the app lost track of).
    var callIsLive: Bool {
        CallLiveState.isLive(engineRunning: CallEngine.shared.isRunning, statusState: lastStatus.state)
    }

    /// Starts a call set up in Start call or kept in Up next. Its finished preparation is used by name; one still
    /// being written joins the call when done. `done` gets the error line or nil, on the main thread.
    ///
    /// PB-99: the refusals answer at once and a second click meanwhile starts nothing (the button shows Starting).
    /// PB-164 (fix round 8): every start (Home, the call page, Get ready, Up next, the switch, the automatic start) goes
    /// this one way, in four steps, and only the two main-thread steps touch the app's state:
    /// 1. main: the gates that need no file (module, sign-in, the update), the model's values;
    /// 2. off main: the base set check, the preparation on disk, the people of earlier calls;
    /// 3. main: the readiness answer, the model's preparation, the request;
    /// 4. off main: the audio helper and Local AI (PB-99), the meeting lock, every file of the start (CallEngine.prepareStart);
    /// 5. main: the engine's state, the recorder's run, the windows (launchCommit).
    /// `busyAnswer`: a start already running answers with "Starting" (the switch and Up next; the buttons show it themselves).
    @MainActor
    func launchAsync(_ model: StartCallModel, openMeeting: Bool = true, busyAnswer: Bool = false, done: @escaping (String?) -> Void) {
        let state = CallStartState.shared
        guard state.begin(model.id) else { if busyAnswer { done(L("call.starting")) }; return }
        func finish(_ e: String?) { state.end(); done(e) }
        if let e = launchGate() { finish(e); return }
        model.useDefaultTargetIfEmpty()
        let engine = CallEngine.shared
        let look = model.startLookup
        BackgroundIO.workQueue.async {
            let missing = engine.baseMissing
            let found = StartCallModel.lookUp(look)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if let e = self.launchReadiness(model, missing: missing) { finish(e); return }
                    // H2 (PB-58, fix round 7): the prep picked here by title and time becomes chosenPrep too, but never
                    // pickedPrep, so crm_chosen stays false on this and every retry; a failed start gives the window back its
                    // own choice
                    let prepBefore = model.chosenPrep
                    model.adopt(found)
                    LiveRetrieveSnapshot.shared.refresh(slug: model.project?.slug)    // PB-280: ready before the tips engine starts
                    // PB-314: the names the PM added to (or took off) a side of the sheet go with the call too
                    SheetPeopleStore.seed(model, from: found.sheet)
                    let people = PeopleEdits.names(found.participants, theirs: SheetPeopleStore.edits[model.id], ours: SheetPeopleStore.oursEdits[model.id])
                    guard let req = model.requestJSON(participants: people, found: found) else {
                        model.chosenPrep = prepBefore
                        finish(model.note.isEmpty ? L("call.cannotStart") : model.note)
                        return
                    }
                    // a call already recording here: the answer start always gave (its usage event, then "already
                    // running"), and nothing of the running call's files is touched
                    if engine.isRunning { model.chosenPrep = prepBefore; finish(engine.beginOpen(request: req, resume: nil)); return }
                    // PB-145: one call per meeting on this Mac. With no call running here, a lock still kept from the last
                    // call is stale and never refuses our own start
                    let lockKey = MeetingCallLock.key(calendarEventID: model.calEventID)
                    let stale = engine.meetingLock
                    engine.meetingLock = nil
                    let apiAllowed = model.project?.apiAllowed ?? true
                    BackgroundIO.workQueue.async {
                        stale?.release()
                        // the order of the refusals is the one a start always had: the core and Python checks (after the
                        // usage event, prepareStart gives their line), then the audio helper and Local AI, then the
                        // meeting lock (these two before any usage event)
                        let problem = engine.problems().first
                        var early = problem == nil ? engine.preflight() : nil
                        var lock: MeetingCallLock?
                        if problem == nil, early == nil, let key = lockKey {
                            switch MeetingCallLock.acquire(key: key, holder: L("app.name")) {
                            case .success(let l): lock = l
                            case .failure(let h):
                                AppLog.app("call: not started, the meeting's call runs in another app")
                                early = h.holder.map { L("call.heldElsewhere", ["app": $0]) } ?? L("call.heldElsewhere.unnamed")
                            }
                        }
                        let prep: CallEngine.StartPrep? = early != nil ? nil : problem.map { .refused($0) }
                            ?? engine.prepareStart(request: req, apiAllowed: apiAllowed, preflighted: true, resume: nil)
                        let before = early
                        DispatchQueue.main.async {
                            MainActor.assumeIsolated {
                                let e = self.launchCommit(model, early: before, prep, request: req, lock: lock, openMeeting: openMeeting)
                                if e != nil { model.chosenPrep = prepBefore }
                                finish(e)
                            }
                        }
                    }
                }
            }
        }
    }

    /// The answers that stop a start before anything runs and need no file: the module, the sign-in, the update.
    @MainActor
    private func launchGate() -> String? {
        if CallEngine.shared.isFinalizing { return L("tw.ending") }
        guard ModuleGate.allow("live_tips") else { return L("lock.callClosed") }      // 0.18.0 (B3)
        if gatedToSignIn() { return L("gate.title") }      // 0.22.0 (D50): no new call without an account
        // PB-131 fix round 1: the background update after an app update installs a part of Python (pip half done or an
        // empty venv would fail the call): the call waits until that step is done; the update then gives way.
        if let hold = ComponentRefresher.shared.holdStart() { return hold }
        return nil
    }

    /// 0.24.1 (F6, decision 9): no call without the base set (no transcript, tips or notes would come); without any AI a
    /// call is recording and transcript only. The same answer for every start point. `missing`: the base set check, read
    /// off the main thread.
    @MainActor
    private func launchReadiness(_ model: StartCallModel, missing: [String]) -> String? {
        CallEngine.shared.tipsEngineBlocked = false
        switch CallEngine.shared.readiness(missing: missing) {
        case .blocked(let missing):
            AppLog.app("call: not started, missing " + missing.joined(separator: ","))
            AnalyticsTracker.shared.track("call_blocked", ["reason": "base_missing"])
            SetupWindow.show()
            return L("ready.blocked", ["parts": missing.compactMap { SetupWindow.model.step($0)?.title }.joined(separator: ", ")])
        case .transcriptOnly(let why):
            AppLog.app("call: transcript only (\(why))")
            AnalyticsTracker.shared.track("call_blocked", ["reason": why])
            if model.callType != "transcript" { model.callType = "transcript" }
            CallEngine.shared.startReady = false
            if why == "tips_missing" { CallEngine.shared.tipsEngineBlocked = true }      // PB-190: no tips engine to crash
        case .ready:
            CallEngine.shared.startReady = true
        }
        return nil
    }

    /// The last step of a start, on the main thread: the files are written (or the start was refused off the main thread).
    @MainActor
    private func launchCommit(_ model: StartCallModel, early: String?, _ prep: CallEngine.StartPrep?, request req: [String: Any],
                              lock: MeetingCallLock?, openMeeting: Bool) -> String? {
        let free = { if let lock { BackgroundIO.workQueue.async { lock.release() } } }     // the lock file, off the main thread
        if let early { free(); return early }          // the audio helper, Local AI or the meeting lock said no
        if let e = CallEngine.shared.beginOpen(request: req, resume: nil) { free(); return e }     // call_started, one call
        let files: CallEngine.StartFiles
        switch prep {
        case .refused(let e)?: free(); return e
        case .ready(let f)?: files = f
        case nil: free(); return L("call.cannotStart")
        }
        let before = CallEngine.shared.currentCallID
        CallEngine.shared.currentCallID = model.id
        CallEngine.shared.startFrom = model.startFrom          // PB-89: call_started.from, once (a kept model starts again
        model.startFrom = ""                                     // elsewhere without it)
        let err = CallEngine.shared.beginCommit(files, request: req, apiAllowed: model.project?.apiAllowed ?? true, resume: nil) { [weak self] st in
            self?.openTips(for: CallFiles(tips: st.tipsFile ?? "", inbox: st.inboxFile ?? "",
                                          status: CallEngine.shared.statusPath,
                                          control: (CallEngine.shared.appRoot as NSString).appendingPathComponent("control")))
        }
        if err != nil { free(); CallEngine.shared.currentCallID = before; return err }
        if let lock { CallEngine.shared.meetingLock = lock }     // the stale one was let go in step 4
        UpNext.shared.removeStarted(model)
        UpNext.shared.removeMatching(model)          // 2026-10-28: no second entry of the call just started
        CallEngine.shared.liveEventID = model.calEventID
        SeriesMemory.shared.remember(model)          // the next call of this series starts from these settings
        // 0.9.6 (owner): the call's meeting opens too, in the place this series uses (or Pacenote asks once)
        // PB-145: what opens comes from the shared start plan (a start from a host app opens only the tips window)
        let plan = CallStartPlan.plan(for: .pacenote(openMeeting: openMeeting))
        // 18.12 (owner): the panel stopped showing on Dev and nothing said why; app.log now names the branch
        if !plan.opensMeeting { AppLog.app("meeting open: not asked (\(openMeeting ? "host app start" : "auto start"))") }
        else if let id = model.calEventID {
            if let e = CalendarService.shared.event(id) { MeetingLauncher.shared.open(e) }
            else { AppLog.app("meeting open: the call's calendar event is not among the loaded events") }
        } else { AppLog.app("meeting open: the call has no calendar event") }
        return nil
    }

    /// "End current call and start this…": one question, inline in the window that asked (0.26.0), then the switch.
    @MainActor
    func confirmSwitch(to model: StartCallModel, on window: NSWindow?) {
        guard callIsLive else {
            launchAsync(model, busyAnswer: true) { e in if let e { model.note = e } else { StartCallWindow.window?.close() } }
            return
        }
        let cur = CallEngine.shared.renamed ?? (CallEngine.shared.callRequest["title"] as? String) ?? L("sw.current")
        let next = model.effectiveTitle
        var info = L("sw.stops")
        info += model.standby ? L("sw.standby", ["next": next]) : L("sw.now", ["next": next])
        switch UpNext.shared.prepState(model) {
        case .running: info += "\n\n" + L("sw.prepRunning", ["pct": "\(Int(PrepRunner.shared.progress * 100))"])
        case .queued: info += "\n\n" + L("sw.prepQueued")
        case .failed: info += "\n\n" + L("sw.prepFailed")
        case .none: info += "\n\n" + L("sw.prepNone")
        case .ready: break
        }
        let origin: AskOrigin = window != nil && window === tips?.window ? .tips : .window
        AskCenter.shared.ask(kind: "switch", origin: origin, title: L("sw.title", ["cur": cur, "next": next]), info: info,
                             choices: [Ask.Choice(id: "go", title: L("sw.endStart"), role: .primary), .cancel()]) { [weak self] _ in
            self?.performSwitch(to: model)
        }
    }

    /// Ends the live call properly and starts `model` as soon as the recorder has stopped.
    @MainActor
    func performSwitch(to model: StartCallModel) {
        StartCallWindow.window?.close()
        guard callIsLive else {
            launchAsync(model, busyAnswer: true) { [weak self] e in if let e { self?.notifySwitchFailed(e, model) } }
            return
        }
        UpNext.shared.switchingTo = model
        let owned = CallEngine.shared.isRunning
        CallEngine.shared.endReason = "up_next"         // PB-130: offered again only when the next call does not start
        CallEngine.shared.stop()
        tips?.markEnding()
        if !owned {
            CallEngine.shared.finishOrphan { [weak self] _, _, _ in MainActor.assumeIsolated { self?.finishSwitch() } }
        }
        // The recorder normally stops in a few seconds; if it does not, say so instead of waiting forever.
        DispatchQueue.main.asyncAfter(deadline: .now() + 45) { [weak self] in
            MainActor.assumeIsolated {
                guard let m = UpNext.shared.switchingTo, m === model else { return }
                UpNext.shared.switchingTo = nil
                self?.notifySwitchFailed(L("sw.stuck", ["next": model.effectiveTitle]), model)
            }
        }
    }

    /// Called when the recorder of the old call has stopped (CallEngine.callEnded or the orphan finish).
    @MainActor
    func finishSwitch() {
        guard let m = UpNext.shared.switchingTo else { return }
        UpNext.shared.switchingTo = nil
        // A moment for the old call's wrap-up (Notion summary, rating) to read that call's settings first.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            MainActor.assumeIsolated {
                guard let self = self else { return }
                self.launchAsync(m, busyAnswer: true) { [weak self] e in if let e { self?.notifySwitchFailed(e, m) } }
            }
        }
    }

    /// PB-130: Continue call (menu bar panel, call page): the same call goes on in the same tips window files.
    @MainActor
    func continueCall() {
        if let e = CallEngine.shared.continueCall(signInRequired: { self.gatedToSignIn() }, onReady: { [weak self] st in
            self?.openTips(for: CallFiles(tips: st.tipsFile ?? "", inbox: st.inboxFile ?? "",
                                          status: CallEngine.shared.statusPath,
                                          control: (CallEngine.shared.appRoot as NSString).appendingPathComponent("control")),
                          fresh: true)
        }) {
            NoticeCenter.shared.post(e, level: .error)
        }
        refresh()
    }

    @MainActor
    func notifySwitchFailed(_ text: String, _ model: StartCallModel) {
        UpNext.shared.save(model)
        // 0.26.0 (block 2): a notice, not an alert; the call stays in Up next
        NoticeCenter.shared.post(L("sw.failed", ["title": model.effectiveTitle, "why": text]), level: .error,
                                 action: SystemProbe.isHelperError(text) ? .copyDiagnostics : nil)     // PB-243: the helper error card
    }
}

// MARK: - Pacenote 0.8: the recording clock

extension AppDelegate {
    /// Time since the recording started, "32:14" or "1:02:05".
    static func elapsed(_ st: EngineStatus) -> String {
        guard let d = st.liveSince else { return "00:00" }     // PB-130: a continued call counts from its current part
        let t = max(0, Int(ShotDemo.now.timeIntervalSince(d)))
        return t >= 3600 ? String(format: "%d:%02d:%02d", t / 3600, t % 3600 / 60, t % 60)
                         : String(format: "%02d:%02d", t / 60, t % 60)
    }

    /// While recording, the panel's elapsed time ticks every second. (Redesign block 2: no clock next to the menu bar icon.)
    func setClock(_ on: Bool) {
        if on {
            if clock == nil {
                clock = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in let s = ActionTrail.span(UITimerPolicy.tickName("menu_bar_clock")); self?.tickClock(); s.end() }
            }
            tickClock()
        } else if clock != nil {
            clock?.invalidate()
            clock = nil
            item?.button?.title = ""
            item?.button?.attributedTitle = NSAttributedString(string: "")      // clears a clock left by an older version
        }
    }

    func tickClock() {
        MainActor.assumeIsolated { panel?.model.elapsed = Self.elapsed(lastStatus) }
    }
}
