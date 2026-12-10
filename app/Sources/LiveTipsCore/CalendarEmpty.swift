import Foundation

/// PB-209: why Home has no calls although a calendar is "connected". Pure, so CoreChecks can pin every cause.
/// The causes a Mac can have (the Google meetings exist, Home is empty):
///  - macOS never asked, or the answer was No (notAsked, denied);
///  - macOS 14+ "Add events only" (write-only) access: Pacenote can add but not read events (writeOnly);
///  - full access, but no account source on the Mac: the Google account is not in System Settings > Internet Accounts
///    (noAccount; local, subscribed and Birthdays calendars do not count as accounts);
///  - accounts there, but every calendar is unticked in Pacenote (allOff).
/// Anything else (accounts, calendars ticked, no event in the next 36 h) is a real empty day or a sync that has not
/// arrived yet; Home then names the accounts it reads and offers Refresh.
public enum CalendarEmpty {
    public enum Auth: Equatable { case notAsked, denied, writeOnly, full }
    public enum SourceKind: Equatable { case account, local, subscribed, birthdays }
    public enum Cause: String, Equatable { case notAsked, denied, writeOnly, noAccount, allOff }
    public enum Action: Equatable { case requestAccess, openPrivacy, openInternetAccounts, openCalendarSettings }

    /// nil = nothing is wrong with the connection. `calendars` holds one source kind per calendar macOS returned,
    /// `enabled` how many of them are ticked in Pacenote. A Google account connected in Pacenote itself supplies
    /// events, so the Mac side is not a problem then.
    public static func cause(auth: Auth, calendars: [SourceKind], enabled: Int, googleConnected: Bool, demo: Bool = false) -> Cause? {
        if demo || googleConnected { return nil }
        switch auth {
        case .notAsked: return .notAsked
        case .denied: return .denied
        case .writeOnly: return .writeOnly
        case .full:
            if !calendars.contains(.account) { return .noAccount }
            if enabled <= 0 { return .allOff }
            return nil
        }
    }

    /// The button that goes to the right place for the cause.
    public static func action(_ c: Cause) -> Action {
        switch c {
        case .notAsked: return .requestAccess
        case .denied, .writeOnly: return .openPrivacy
        case .noAccount: return .openInternetAccounts
        case .allOff: return .openCalendarSettings
        }
    }

    /// i18n keys: "cal.empty.<cause>" (what is wrong and what to do) and "cal.empty.<cause>.button".
    public static func textKey(_ c: Cause) -> String { "cal.empty." + c.rawValue }
    public static func buttonKey(_ c: Cause) -> String { "cal.empty." + c.rawValue + ".button" }
}
