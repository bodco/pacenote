import AppKit
import AVFoundation
import LiveTipsCore
import SwiftUI

/// PB-207 (0.32.0 S3): the permissions step. One row per permission with its live status (read again every 2 s and when
/// the app comes back from System Settings) and, when it is not granted, the macOS prompt or the exact pane of System
/// Settings. The state lives in OnboardingModel, so the shot modes still draw everything as granted.
struct PermissionsStep: View {
    @ObservedObject var m: OnboardingModel
    @ObservedObject var cal: CalendarService = .shared
    @Environment(\.pnTheme) private var theme

    func state(_ k: PermissionKind) -> PermissionState {
        switch k {
        case .microphone:
            switch m.micState {
            case .authorized: return .granted
            case .notDetermined: return .notAsked
            default: return .denied
            }
        case .systemAudio: return PermissionState.from(m.sysAudio)
        case .screen: return m.screen ? .granted : .notAsked      // macOS does not tell "not asked" from "off" here
        case .calendars:
            switch cal.access {
            case .granted: return .granted
            case .denied: return .denied
            case .unknown: return .notAsked
            }
        }
    }

    func open(_ k: PermissionKind) {
        // PB-206: the switch flipped in System Settings makes macOS offer "Quit & Reopen" too, so the same marker and
        // relauncher cover this path (the step already says so above the button, no second alert)
        if k == .screen, state(k) != .granted { ScreenGrantFlow.arm() }
        if let u = URL(string: PermissionPlan.settingsURL(k)) { NSWorkspace.shared.open(u) }
    }

    func ask(_ k: PermissionKind) {
        switch k {
        case .microphone: m.askMic()
        case .systemAudio: m.askSystemAudio()
        case .screen:
            ScreenGrantFlow.request()      // PB-206: arms the relaunch safety net; the caption above the button is the warning
            m.refreshPermissions()
        case .calendars: cal.connect()
        }
    }

    func title(_ k: PermissionKind) -> String {
        switch k {
        case .microphone: return L("onboarding.permissions.mic")
        case .systemAudio: return L("onboarding.permissions.system")
        case .screen: return L("onboarding.permissions.screen")
        case .calendars: return L("onboarding.permissions.calendars")
        }
    }

    func icon(_ k: PermissionKind) -> String {
        switch k {
        case .microphone: return "mic"
        case .systemAudio: return "speaker.wave.2"
        case .screen: return "record.circle"
        case .calendars: return "calendar"
        }
    }

    func askLabel(_ k: PermissionKind) -> String {
        switch k {
        case .microphone: return L("onboarding.permissions.micButton")
        case .systemAudio: return L("onboarding.permissions.systemButton")
        case .screen: return L("onboarding.permissions.screenButton")
        case .calendars: return L("onboarding.permissions.calendarsButton")
        }
    }

    func note(_ k: PermissionKind, _ s: PermissionState) -> String {
        switch k {
        case .systemAudio: return s == .denied ? L("onboarding.permissions.systemNote") : ""
        case .screen: return L("onboarding.permissions.screenOptional")
        case .calendars: return L("onboarding.permissions.calendarsNote")
        case .microphone: return ""
        }
    }

    var body: some View {
        VStack(spacing: 10) {
            ForEach(PermissionKind.allCases, id: \.self) { k in
                row(k)
                // 0.8.7 (L3.1): where macOS keeps the switch, and why it says "screen" when Pacenote takes only sound
                if k == .systemAudio, state(k) != .granted {
                    VStack(alignment: .leading, spacing: 6) {
                        SystemAudioSettingsPicture()
                        Text(L("onboarding.permissions.screenNote")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: theme.style == .daybook ? .infinity : nil, alignment: .leading)
                    .padding(.horizontal, 12)
                }
                // PB-206 (A5): said on the step itself, before the person presses the button
                if k == .screen, state(k) != .granted {
                    Text(L("onboarding.permissions.screenRelaunch", ["app": L("app.name")])).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                        .fixedSize(horizontal: false, vertical: true).frame(maxWidth: theme.style == .daybook ? .infinity : nil, alignment: .leading).padding(.horizontal, 12)
                }
                if k == .screen, ScreenGrantFlow.reopened {
                    Label(L("onboarding.permissions.reopened", ["app": L("app.name")]), systemImage: "arrow.clockwise").font(PN.Font.caption).foregroundStyle(PN.C.turn)
                        .padding(.horizontal, 12)
                }
            }
            // PB-115 (SX1): said once here; in a team, the Home line then leads to the list of calendars
            if theme.style != .daybook {      // Daybook: behind the "?" of the calendars' row
                Text(L("onboarding.teamcal")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).padding(.horizontal, 12)
            }
        }
        .onAppear { m.refreshPermissions(); if !ShotDemo.active { cal.updateAccess() } }
        // the switch is flipped in System Settings: the status follows as soon as the app is in front again
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            m.refreshPermissions(); if !ShotDemo.active { cal.updateAccess() }
        }
        .onReceive(Timer.publish(every: 2, on: .main, in: .common).autoconnect()) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("permissions_calendar")); defer { span.end() }; if !ShotDemo.active { cal.updateAccess() } }
    }

    func row(_ k: PermissionKind) -> some View {
        let s = state(k)
        let n = note(k, s)
        return ServiceCard(section: false) {      // PB-9 (R6): a row of the list under a rule (a white card in Volya)
            if theme.style == .daybook {      // the buttons keep their whole text and go under the row when there is no room for them
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 12) { HStack(spacing: 12) { about(k, s, n) }.frame(minWidth: 180, idealWidth: 180, maxWidth: .infinity, alignment: .leading); PermissionStatePill(state: s).fixedSize(); buttons(k, s).fixedSize() }
                    VStack(alignment: .trailing, spacing: 8) {
                        HStack(spacing: 12) { about(k, s, n); Spacer(); PermissionStatePill(state: s).fixedSize() }
                        buttons(k, s).fixedSize()
                    }
                }
            } else {
                HStack(spacing: 12) { about(k, s, n); Spacer(); PermissionStatePill(state: s); buttons(k, s) }
            }
        }
        .accessibilityElement(children: .contain)
    }

    /// Two views, not a stack: in the other styles they stand straight in the row, as before.
    @ViewBuilder private func about(_ k: PermissionKind, _ s: PermissionState, _ n: String) -> some View {
        Image(systemName: icon(k)).frame(width: 22).foregroundStyle(PN.C.accent).accessibilityHidden(true)
        VStack(alignment: .leading, spacing: 2) {
            if k == .calendars, theme.style == .daybook {
                HStack(spacing: 6) { Text(title(k)).foregroundStyle(PN.C.text); DaySetHint(L("onboarding.teamcal")) }
            } else { Text(title(k)).foregroundStyle(PN.C.text) }
            if !n.isEmpty { Text(n).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
            if s != .granted {
                Text(L("perm.pane", ["pane": L("perm.pane.\(k.rawValue)")])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
    }

    @ViewBuilder private func buttons(_ k: PermissionKind, _ s: PermissionState) -> some View {
        if s != .granted {
            VStack(alignment: .trailing, spacing: 4) {
                if PermissionPlan.action(s) == .ask {
                    Button(askLabel(k)) { ask(k) }.buttonStyle(.pnSecondary)
                }
                if PermissionPlan.action(s) == .openSettings {
                    Button(L("perm.openSettings")) { open(k) }.buttonStyle(.pnSecondary)
                } else {
                    Button(L("perm.openSettings")) { open(k) }.buttonStyle(.pnTertiary)
                }
            }
        }
    }
}

/// The state of one permission: the tinted pill in Roadbook, Classic and Broadsheet; a Volya chip with its word in
/// Volya (PB-9, Volya/VolyaService.swift), like the states in What to install.
struct PermissionStatePill: View {
    let state: PermissionState
    @Environment(\.pnTheme) private var theme

    var body: some View {
        if theme.style == .volya { volyaBody } else { standardBody }
    }

    var label: String { L(PermissionPlan.statusKey(state)) }

    private var standardBody: some View {
        let c: Color = state == .granted ? PN.C.turn : state == .denied ? PN.C.danger : PN.C.onMe
        return HStack(spacing: 4) {
            Image(systemName: state == .granted ? "checkmark.circle.fill" : state == .denied ? "xmark.circle.fill" : "circle.dotted")
                .accessibilityHidden(true)
            Text(label).font(PN.Font.caption.weight(.semibold))
        }
        .foregroundStyle(c)
        .padding(.horizontal, 8).padding(.vertical, 2)
        .background(c.opacity(0.13), in: RoundedRectangle(cornerRadius: PN.r(6)))
    }
}
