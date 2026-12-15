import Foundation

// PB-210 (0.32.0 S4 C2): Google Calendar offered in onboarding to a person who signed in to Pacenote with Google.
// Signing in asks Google for identity only (GoogleScopes.signIn, no refresh token), so the calendar is a second,
// separate consent: identity + the two read-only calendar scopes, nothing for Docs, Drive or Meet. The token stays in
// this Mac's Keychain like every Google account (GoogleService); the Pacenote server is not involved. Pure rules here
// (CoreChecks); the card is in the app (GoogleCalendarOfferCard).

public enum GoogleCalendarOffer {
    /// What the onboarding consent asks for: identity + calendarlist.readonly + events.readonly. Both calendar scopes
    /// are needed: the list of calendars and their events are two different Google calls.
    public static var scopes: [String] { GoogleScopes.identity + GoogleScopes.calendar }

    /// True when no scope here can change anything in Google (every one is identity or ends in ".readonly").
    public static func isReadOnly(_ s: [String]) -> Bool {
        s.allSatisfy { GoogleScopes.identity.contains($0) || $0.hasSuffix(".readonly") }
    }

    public enum State: Equatable {
        case hidden                         // not signed in with Google: the generic Google row is enough
        case offer(email: String)           // signed in with Google, no calendar yet
        case noCalendarScope(email: String) // connected, but the calendar box was unticked on Google's screen
        case connected(email: String)       // an account holds both calendar scopes
    }

    public static func state(signedInWithGoogle: Bool, sessionEmail: String?, accounts: [GoogleAccount]) -> State {
        // a password sign-in never sees the card, even with a Google account connected from Settings (its token may
        // hold drive.file, so "read only, Connected" would be wrong there)
        guard signedInWithGoogle else { return .hidden }
        if let a = accounts.first(where: { $0.has(GoogleScopes.calendar) }) { return .connected(email: a.email) }
        let mail = (sessionEmail ?? "").trimmingCharacters(in: .whitespaces)
        guard !mail.isEmpty else { return .hidden }
        if accounts.contains(where: { $0.email.lowercased() == mail.lowercased() }) { return .noCalendarScope(email: mail) }
        return .offer(email: mail)
    }
}

extension GoogleAccount {
    /// PB-210 fix round 1: what "Sign in again" (and any other renewal of a known account) asks Google for. The
    /// account's own scopes plus identity (the exchange needs the email), plus `adding` when the renewal is there to
    /// gain one scope (the Drive picker adds drive.file). A calendar-only account from the onboarding offer therefore
    /// stays read only after a renewal. No account, or one with no scopes recorded: the all-in-one set, as before.
    public static func renewScopes(_ a: GoogleAccount?, adding: [String] = []) -> [String] {
        guard let a, !a.scopes.isEmpty else { return GoogleScopes.all }
        var out: [String] = []
        for s in GoogleScopes.identity + a.scopes + adding where !out.contains(s) { out.append(s) }
        return out
    }
}
