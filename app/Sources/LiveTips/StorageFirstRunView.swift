import AppKit
import SwiftUI
import LiveTipsCore

// PB-122 app-T4 (SX3, spec 8.0, 1A.2): the first-start screen, the mode picker the project wizard uses, and the grace
// banner. The logic is in LiveTipsCore/StorageFirstRun.swift (checked by CoreChecks). Nothing here moves a project:
// Confirm hands a decision to `onConfirm`. The window opens from the first-start steps and from the app start (see
// StorageFirstRunWindow) and never while the flag `sx3` is off. The organization policy (PB-282) comes from /v1/me
// (`PacenoteServer.Org.storagePolicy`): the picker shows This Mac only disabled with the reason and the grace days, and
// the banner is mounted on the project page (ProjectStoragePageView.swift).

enum StorageModeText {
    static func name(_ m: StorageMode) -> String {
        L(m == .local ? "storage.m1.name" : m == .server ? "storage.m2.name" : "storage.m3.name")
    }
    static func sub(_ m: StorageMode) -> String {
        L(m == .local ? "storage.m1.sub" : m == .server ? "storage.m2.sub" : "storage.m3.sub")
    }
}

/// The modes as a radio list with the explanation under each one; `suggested` carries the "Suggested for you" tag.
/// With an organization `policy` that forbids M1, This Mac only stays in the list, disabled, with the reason and the
/// days of the grace period (`graceDays` overrides the policy's count with the server's own end date).
struct StorageModePicker: View {
    let offered: [StorageMode]
    var suggested: StorageMode?
    @Binding var selection: StorageMode
    var policy: OrgStoragePolicy?
    var graceDays: Int?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(StorageModeRows.make(offered: offered, policy: policy, graceDays: graceDays), id: \.mode) { row in
                let m = row.mode
                Button { if row.enabled { selection = m } } label: {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: selection == m ? "largecircle.fill.circle" : "circle")
                            .foregroundStyle(selection == m && row.enabled ? PN.C.accent : PN.C.text3)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(StorageModeText.name(m)).font(PN.sys(13, .semibold))
                                if m == suggested && row.enabled {
                                    Text(L("storage.firstRun.suggested")).font(PN.Font.caption.weight(.semibold))
                                        .padding(.horizontal, 6).padding(.vertical, 1)
                                        .background(Capsule().fill(PN.C.accent.opacity(0.2)))
                                }
                            }
                            Text(StorageModeText.sub(m)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                .fixedSize(horizontal: false, vertical: true)
                            if let key = row.reasonKey {
                                Text(L(key, ["days": "\(row.graceDays ?? OrgStoragePolicy.defaultGraceDays)"])).font(PN.Font.caption)
                                    .foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                    .opacity(row.enabled ? 1 : 0.55)
                }
                .buttonStyle(.plain)
                .disabled(!row.enabled)
                .accessibilityAddTraits(selection == m ? .isSelected : [])
            }
        }
    }
}

struct StorageFirstRunView: View {
    @State private var state: StorageFirstRun
    let projects: [StorageFirstRunProject]
    var onConfirm: (StorageFirstRunDecision) -> Void
    var onClose: () -> Void

    init(audience: StorageAudience, projects: [StorageFirstRunProject],
         onConfirm: @escaping (StorageFirstRunDecision) -> Void, onClose: @escaping () -> Void) {
        _state = State(initialValue: StorageFirstRun(audience: audience))
        self.projects = projects; self.onConfirm = onConfirm; self.onClose = onClose
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("storage.firstRun.title")).font(PN.sys(15, .semibold))
            Text(L("storage.firstRun.sub")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            StorageModePicker(offered: state.offered, suggested: state.suggestedMode,
                              selection: Binding(get: { state.selected }, set: { state.select($0) }))
            if StorageFirstRun.showsOrgNote(projects) {     // PB-282: some project's organization forbids M1; it stays as it is
                Text(L("storage.orgNoLocal.firstRun")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            if !projects.isEmpty {
                Toggle(L("storage.allSame"), isOn: $state.applyToAll).toggleStyle(.pnCheckbox)
            }
            Spacer(minLength: 0)
            HStack {
                Button(L("common.cancel")) { state.close(); onClose() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("common.continue")) { onConfirm(state.confirm(projects: projects)) }
                    .buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
            }
        }
        .padding(20).frame(width: 520, height: 430)
    }
}

/// The banner on a project that is in M1 while its organization forbids M1 (1A.2). Nothing for any other state.
struct OrgNoLocalBanner: View {
    let project: String
    let state: OrgNoLocalGrace

    var body: some View {
        switch state {
        case .none: EmptyView()
        case .banner(let days):
            Text(L("storage.orgNoLocal.banner", ["project": project, "days": "\(days)"]))
                .font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
        case .mustChoose:
            Text(L("storage.orgNoLocal.ask", ["project": project]))
                .font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// Where the screen is opened from: `afterOnboarding` (a new account, from the first-start steps) and `showAtStart`
/// (every start, from MenuBar.launchWindows once Home opens). Both do nothing with the flag `sx3` off (breakdown 7.2
/// item 4: not even the audience is stored), signed out, during a call, or after a confirmed answer. Closing the window
/// is not an answer, so the screen comes back at the next start (8.0). The first audience is kept, so a new account
/// that closes the screen is not treated as an existing user next time (the first-start steps set `onboardingDone`).
/// Confirm keeps the chosen mode as the account default on this Mac (the new project wizard preselects it) and the
/// projects "all my projects" lists for the migration (app-T5a, app-T7); no project changes here. The listed projects
/// are asked about ONCE (PB-372, StorageMoveListWindow): one window with all of them right after Confirm, and one button
/// that moves the ticked ones in the background (StorageMoveBatch). Not now or a close ends the asking; a start opens the
/// window only for a list nobody was asked about yet (an older version's list), and only once.
@MainActor
enum StorageFirstRunWindow {
    static var window: NSWindow?
    static var closeObserver: NSObjectProtocol?
    static let confirmedKey = "pn.sx3.firstRunConfirmed"
    static let audienceKey = "pn.sx3.firstRunAudience"
    /// The confirmed default mode (raw `StorageMode`) until the server keeps the account default (app-T5a).
    static let defaultKey = "pn.sx3.accountDefault"
    /// PB-311: set only when a person chose the default (StorageServerSyncService.accountDefaultChosen) or the server
    /// gave it (another Mac's choice). Without it the cached `defaultKey` is not a choice and is never sent.
    static let defaultConfirmedKey = "pn.sx3.accountDefaultConfirmed"
    /// The slugs "Use this for all my projects" asked to move (PB-372: a plain array of slugs, as older versions saved it);
    /// the one window shows them and any answer (Move, Not now, a close) clears the key.
    static let pendingMoveKey = "pn.sx3.firstRunPendingMove"
    /// PB-372: set when the window for the saved list was shown; a start never opens it again. A new list clears it.
    static let moveAskedKey = "pn.sx3.moveListAsked"

    static var onboarded: Bool { UserDefaults.standard.bool(forKey: "onboardingDone") || UserDefaults.standard.bool(forKey: "onboarded") }
    /// The raw cache, whoever wrote it (PB-311: read it only to decide; everything else reads `savedDefault`).
    static var cachedDefault: StorageMode? { UserDefaults.standard.string(forKey: defaultKey).flatMap(StorageMode.init(rawValue:)) }
    /// The account default confirmed on this Mac or given by the server, nil before a person chose one (reads as M1).
    static var savedDefault: StorageMode? {
        StorageServerSync.trustedDefault(cached: cachedDefault, confirmed: UserDefaults.standard.bool(forKey: defaultConfirmedKey))
    }

    /// Keeps the first answer, only with the flag on.
    static func recordAudience(flagOn: Bool, onboardedBefore: Bool, ownProjectCount: Int) {
        let d = UserDefaults.standard
        if let a = StorageAudience.toStore(flagOn: flagOn, stored: d.string(forKey: audienceKey), onboardedBefore: onboardedBefore,
                                           ownProjectCount: ownProjectCount) { d.set(a, forKey: audienceKey) }
    }

    /// From the first-start steps, with `onboardingDone` read before they set it. `show` is false when a practice call
    /// opens next: the audience is kept and the screen comes at the next start.
    static func afterOnboarding(onboardedBefore: Bool, show: Bool) {
        let settings = SettingsWindow.model
        let flagOn = SX3Flag.on(settings.config)
        recordAudience(flagOn: flagOn, onboardedBefore: onboardedBefore, ownProjectCount: 0)   // folders found in these steps do not make someone existing
        // after Home, which the first-start steps open right after this call, so the screen is in front
        if show && flagOn { DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { MainActor.assumeIsolated { showAtStart() } } }
    }

    /// From every start once Home is open; `MenuBar.launchWindows` calls it after What's new.
    static func showAtStart() {
        StorageServerSyncService.start()      // PB-282: the account default and the project modes from the server (the cache follows it)
        // PB-372: a batch that a quit stopped is shown in Settings > Storage (Continue), never resumed by itself
        StorageMoveBatch.shared.loadSaved()
        askSavedListOnce()
        let settings = SettingsWindow.model
        let projects = StorageFirstRun.own(settings.registry.projects, policyFor: StorageServerSyncService.policy(for:))
        showIfNeeded(flagOn: SX3Flag.on(settings.config), signedIn: PacenoteAccount.shared.signedIn,
                     callIsLive: CallEngine.shared.isRunning, onboardedBefore: onboarded, projects: projects)
    }

    static func showIfNeeded(flagOn: Bool, signedIn: Bool, callIsLive: Bool, onboardedBefore: Bool, projects: [StorageFirstRunProject]) {
        guard SignInGate.pass("storage first run") else { return }      // PB-443
        let d = UserDefaults.standard
        guard StorageFirstRun.due(flagOn: flagOn, signedIn: signedIn, confirmedBefore: d.bool(forKey: confirmedKey)), !callIsLive, window == nil
        else { return }
        recordAudience(flagOn: flagOn, onboardedBefore: onboardedBefore, ownProjectCount: projects.count)
        let audience = StorageAudience.resolve(stored: d.string(forKey: audienceKey), onboardedBefore: onboardedBefore, ownProjectCount: projects.count)
        AppLog.app("sx3 first-start screen: shown (\(audience.rawValue))")
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized {
            StorageFirstRunView(audience: audience, projects: projects,
                                onConfirm: { dec in save(dec); window?.close() },
                                onClose: { window?.close() })
        }))
        w.tabbingMode = .disallowed
        w.title = L("storage.firstRun.title")
        w.styleMask.remove(.resizable)
        w.isReleasedWhenClosed = false
        window = w
        // closed by the title bar too: forget the window, so the screen can open again in this session
        closeObserver = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
            MainActor.assumeIsolated {
                if let o = closeObserver { NotificationCenter.default.removeObserver(o) }
                closeObserver = nil; window = nil
            }
        }
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Confirm: the default and the move list are kept, then the answer; no project is written.
    static func save(_ dec: StorageFirstRunDecision) {
        let d = UserDefaults.standard
        d.set(dec.defaultMode.rawValue, forKey: defaultKey)
        d.set(dec.moveSlugs, forKey: pendingMoveKey)
        d.set(true, forKey: confirmedKey)
        StorageServerSyncService.accountDefaultChosen(dec.defaultMode)      // PB-282: the server keeps the default, this key is a cache
        AppLog.app("sx3 first-start screen: confirmed \(dec.defaultMode.rawValue), \(dec.moveSlugs.count) to move, \(dec.skippedSlugs.count) skipped")
        // PB-372: a new list, asked about once in the one window, after this window has closed
        d.removeObject(forKey: moveAskedKey)
        if !dec.moveSlugs.isEmpty {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { MainActor.assumeIsolated { _ = StorageSwitchWindow.openMoveList() } }
        }
    }

    /// PB-372: at a start the saved list is asked about only when nobody was asked yet (an older version saved it, or a
    /// call kept the window from opening), and only once. An answered or shown list never opens again: it is cleared.
    static func askSavedListOnce() {
        let d = UserDefaults.standard
        let pending = d.stringArray(forKey: pendingMoveKey) ?? []
        guard !pending.isEmpty else { return }
        guard StorageMoveList.askAtStart(pending: pending, asked: d.bool(forKey: moveAskedKey)) else {
            d.removeObject(forKey: pendingMoveKey)      // shown before and not answered (a quit): the asking has ended
            return
        }
        // after Home and What's new; a call, signed out or the flag off keep it for the next start (still not asked)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { MainActor.assumeIsolated { _ = StorageSwitchWindow.openMoveList() } }
    }
}
