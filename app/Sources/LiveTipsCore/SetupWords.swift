import Foundation

/// PB-207 (0.32.0 S3): the install step and the permissions step in plain words. Pure, so CoreChecks can test it.

/// The time left of an install run that never grows. The raw estimate (SetupPlan.eta) is elapsed / fraction, so a part
/// that stalls (pip resolving, a model loading) or a fraction that dips (a per-file total in a download) made the
/// number jump up. The shown value is the smaller of the new estimate and the one shown before. It moves on progress
/// events only (they come every second or two while something downloads), so it never counts down to zero by itself.
public struct EtaHold: Equatable {
    var shown: TimeInterval?
    public init() {}

    /// Feeds a new raw estimate (nil: none yet) and returns what to show.
    @discardableResult
    public mutating func feed(raw: TimeInterval?) -> TimeInterval? {
        if let r = raw { shown = max(0, shown.map { min($0, r) } ?? r) }
        return shown
    }

    public var value: TimeInterval? { shown }
}

extension ComponentCatalog {
    /// What the required parts take together, from the table (shown before anything is measured).
    public static func requiredEstimate() -> Int64 { required.reduce(0) { $0 + estimate($1) } }

    /// The total shown on the install step: measured sizes where known, the table otherwise.
    public static func requiredTotal(sizes: [String: Int64]) -> Int64 { required.reduce(0) { $0 + (sizes[$1] ?? estimate($1)) } }

    /// The install time said on the step: a range in minutes, not a promise (it depends on the connection).
    public static let installMinutes = "5-10"
}

/// The permissions a call needs, in the order the step shows them.
public enum PermissionKind: String, CaseIterable {
    case microphone, systemAudio, screen, calendars
}

/// What macOS says now. `notAsked`: not decided yet (or macOS does not say); `denied`: turned off.
public enum PermissionState: Equatable {
    case granted, notAsked, denied

    /// true granted, false denied, nil not asked (the TCC preflight and the calendar status say it this way).
    public static func from(_ granted: Bool?) -> PermissionState {
        guard let g = granted else { return .notAsked }
        return g ? .granted : .denied
    }
}

public enum PermissionAction: Equatable {
    case none, ask, openSettings
}

public enum PermissionPlan {
    /// The main button: nothing when granted, the macOS prompt when not asked yet, System Settings when turned off.
    /// The screen recording check cannot tell not asked from denied, so there a "no" is asked once, then Settings.
    public static func action(_ state: PermissionState) -> PermissionAction {
        switch state {
        case .granted: return .none
        case .notAsked: return .ask
        case .denied: return .openSettings
        }
    }

    /// The exact pane of System Settings for each permission (the Privacy & Security page that holds its switch).
    public static func settingsURL(_ kind: PermissionKind) -> String {
        let base = "x-apple.systempreferences:com.apple.preference.security?"
        switch kind {
        case .microphone: return base + "Privacy_Microphone"
        case .systemAudio: return base + "Privacy_AudioCapture"
        case .screen: return base + "Privacy_ScreenCapture"
        case .calendars: return base + "Privacy_Calendars"
        }
    }

    /// The i18n key of the status words.
    public static func statusKey(_ state: PermissionState) -> String {
        switch state {
        case .granted: return "perm.state.granted"
        case .notAsked: return "perm.state.notAsked"
        case .denied: return "perm.state.denied"
        }
    }
}
