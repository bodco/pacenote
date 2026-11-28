import Foundation

/// What opens when a call starts. Owner decision (PB-145): a call started from another app opens only the live tips
/// window; the meeting link and the app's own windows stay with the app that owns them.
public struct CallStartPlan: Equatable, Sendable {
    public enum Origin: Equatable, Sendable {
        /// Pacenote itself (Start call, Home, Get ready, Up next); `openMeeting` is the caller's choice
        case pacenote(openMeeting: Bool)
        /// a host app built on this package
        case hostApp
    }

    public let opensTipsWindow: Bool
    /// the call's meeting link (Meet, Zoom, Teams) opens in the place its series uses
    public let opensMeeting: Bool
    /// Pacenote's Home window closes when the tips window opens (the two are never open together)
    public let closesHome: Bool

    public static func plan(for origin: Origin) -> CallStartPlan {
        switch origin {
        case .pacenote(let openMeeting):
            return CallStartPlan(opensTipsWindow: true, opensMeeting: openMeeting, closesHome: true)
        case .hostApp:
            return CallStartPlan(opensTipsWindow: true, opensMeeting: false, closesHome: false)
        }
    }
}
