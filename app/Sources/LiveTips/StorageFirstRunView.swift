import AppKit
import SwiftUI
import LiveTipsCore

// PB-122 app-T4 (SX3, spec 8.0, 1A.2): the first-start screen, the mode picker the project wizard uses, and the grace
// banner. The logic is in LiveTipsCore/StorageFirstRun.swift (checked by CoreChecks). Nothing here moves a project:
// Confirm hands a decision to `onConfirm`; the window is mounted by the caller (see StorageFirstRunWindow) and is not
// shown while the flag `sx3` is off.

enum StorageModeText {
    static func name(_ m: StorageMode) -> String {
        L(m == .local ? "storage.m1.name" : m == .server ? "storage.m2.name" : "storage.m3.name")
    }
    static func sub(_ m: StorageMode) -> String {
        L(m == .local ? "storage.m1.sub" : m == .server ? "storage.m2.sub" : "storage.m3.sub")
    }
}

/// The modes as a radio list with the explanation under each one; `suggested` carries the "Suggested for you" tag.
struct StorageModePicker: View {
    let offered: [StorageMode]
    var suggested: StorageMode?
    @Binding var selection: StorageMode
    var showOrgNoLocalNote = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(offered, id: \.self) { m in
                Button { selection = m } label: {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: selection == m ? "largecircle.fill.circle" : "circle")
                            .foregroundStyle(selection == m ? PN.C.accent : PN.C.text3)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(StorageModeText.name(m)).font(PN.sys(13, .semibold))
                                if m == suggested {
                                    Text(L("storage.firstRun.suggested")).font(PN.Font.caption.weight(.semibold))
                                        .padding(.horizontal, 6).padding(.vertical, 1)
                                        .background(Capsule().fill(PN.C.accent.opacity(0.2)))
                                }
                            }
                            Text(StorageModeText.sub(m)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(selection == m ? .isSelected : [])
            }
            if showOrgNoLocalNote {
                Text(L("storage.orgNoLocal")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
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

/// Where the screen is opened from. `showIfNeeded` does nothing with the flag off, signed out, or after a confirmed
/// answer; closing the window is not an answer, so the screen comes back at the next start (8.0). The first audience is
/// kept, so a new account that closes the screen is not treated as an existing user next time (the first-start steps
/// set `onboardingDone`). The caller saves the decision and returns true; only then is the answer kept. The call site
/// (the start path in MenuBar.launchWindows, after sign-in) is not in this row and is not wired here.
@MainActor
enum StorageFirstRunWindow {
    static var window: NSWindow?
    static let confirmedKey = "pn.sx3.firstRunConfirmed"
    static let audienceKey = "pn.sx3.firstRunAudience"

    /// Keeps the first answer. Called by the first-start steps just before they set `onboardingDone`, so a new account
    /// stays new; `showIfNeeded` does the same for an existing user whose app updated.
    static func recordAudience(onboardedBefore: Bool, ownProjectCount: Int) {
        let d = UserDefaults.standard
        let a = StorageAudience.resolve(stored: d.string(forKey: audienceKey), onboardedBefore: onboardedBefore, ownProjectCount: ownProjectCount)
        d.set(a.rawValue, forKey: audienceKey)
    }

    /// `ownProjectCount` leaves out the sample project.
    static func showIfNeeded(config: AppConfig, signedIn: Bool, onboardedBefore: Bool, ownProjectCount: Int,
                             projects: [StorageFirstRunProject], onConfirm: @escaping (StorageFirstRunDecision) -> Bool) {
        let d = UserDefaults.standard
        guard StorageFirstRun.due(flagOn: SX3Flag.on(config), signedIn: signedIn, confirmedBefore: d.bool(forKey: confirmedKey)), window == nil else { return }
        recordAudience(onboardedBefore: onboardedBefore, ownProjectCount: ownProjectCount)
        let audience = StorageAudience.resolve(stored: d.string(forKey: audienceKey), onboardedBefore: onboardedBefore, ownProjectCount: ownProjectCount)
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized {
            StorageFirstRunView(audience: audience, projects: projects,
                                onConfirm: { dec in
                                    if onConfirm(dec) { UserDefaults.standard.set(true, forKey: confirmedKey); window?.close() }
                                },
                                onClose: { window?.close() })
        }))
        w.tabbingMode = .disallowed
        w.title = L("storage.firstRun.title")
        w.styleMask.remove(.resizable)
        w.isReleasedWhenClosed = false
        window = w
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}
