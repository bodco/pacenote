import Foundation

/// PB-443: the one decision behind every window of the Mac app that shows calls, tasks, search, projects, people,
/// preparations or settings (`SignInGate.pass` in the app). The windows ask it themselves, so a menu item, a button, a
/// link, a shortcut, a notification, a Dock drop and Try it all get the same answer.
public enum WindowGate {
    public enum Decision: Equatable { case open, wait, signIn }
    /// What happens to a window asked for while the gate did not open.
    public enum Pending: Equatable { case run, hold, drop }

    /// A request is kept as long as a pacenote:// link waits for the sign-in (CallLink.stillWanted).
    public static let keepFor: TimeInterval = 180

    /// A live call is never cut (its windows work signed out, the gate applies after it); before the Keychain answers
    /// nothing with calls opens; signed out or with a required two-factor setup the sign-in window comes instead.
    public static func decide(sessionKnown: Bool, signedIn: Bool, twoFactorSetup: Bool, callLive: Bool) -> Decision {
        if callLive { return .open }
        guard sessionKnown else { return .wait }
        return signedIn && !twoFactorSetup ? .open : .signIn
    }

    /// The asked window once the gate answers again: it opens once when the gate opens, waits while the session is
    /// still read, and is dropped signed out unless it waits through the sign-in (a file dropped on the Dock).
    public static func pending(_ d: Decision, keepThroughSignIn: Bool, age: TimeInterval) -> Pending {
        guard age <= keepFor else { return .drop }
        switch d {
        case .open: return .run
        case .wait: return .hold
        case .signIn: return keepThroughSignIn ? .hold : .drop
        }
    }
}
