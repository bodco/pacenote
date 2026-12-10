import Foundation
import LiveTipsCore

/// PB-210: the onboarding Google Calendar offer asks only for read-only scopes and shows up only for a person who
/// signed in with Google.
func googleCalendarOfferPB210() {
    let s = GoogleCalendarOffer.scopes
    expect(GoogleCalendarOffer.isReadOnly(s), "PB-210: the offer's scopes are identity and .readonly only")
    expect(!s.contains { $0.contains("drive") || $0.contains("meetings") || $0.contains("documents") },
           "PB-210: no Drive, Docs or Meet scope in the calendar offer")
    expect(s.contains("https://www.googleapis.com/auth/calendar.events.readonly")
           && s.contains("https://www.googleapis.com/auth/calendar.calendarlist.readonly"),
           "PB-210: both calendar scopes (the list and the events)")
    expect(!GoogleCalendarOffer.isReadOnly(["https://www.googleapis.com/auth/calendar"]), "PB-210: a write scope is not read only")
    expect(!GoogleCalendarOffer.isReadOnly(GoogleScopes.all), "PB-210: the all-in-one set is not the calendar offer (it has drive.file)")

    let url = GoogleOAuth.authURL(client: "c", redirect: "http://127.0.0.1:1", scopes: s, state: "s", challenge: "x", hint: "mike@example.com")
    let q = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
    expect(q.first { $0.name == "login_hint" }?.value == "mike@example.com", "PB-210: the consent opens for the signed-in address")
    expect(q.first { $0.name == "scope" }?.value == s.joined(separator: " "), "PB-210: the consent asks for exactly the offer's scopes")

    let mike = "mike@example.com"
    let cal = GoogleAccount(email: mike, refreshToken: "t", scopes: GoogleScopes.identity + GoogleScopes.calendar)
    let idOnly = GoogleAccount(email: mike, refreshToken: "t", scopes: GoogleScopes.identity)
    let other = GoogleAccount(email: "emily@example.com", refreshToken: "t", scopes: GoogleScopes.identity)
    expect(GoogleCalendarOffer.state(signedInWithGoogle: true, sessionEmail: mike, accounts: []) == .offer(email: mike),
           "PB-210: signed in with Google, no calendar: offered")
    expect(GoogleCalendarOffer.state(signedInWithGoogle: false, sessionEmail: mike, accounts: []) == .hidden,
           "PB-210: signed in with a password: no Google offer")
    expect(GoogleCalendarOffer.state(signedInWithGoogle: true, sessionEmail: nil, accounts: []) == .hidden, "PB-210: no address: no offer")
    expect(GoogleCalendarOffer.state(signedInWithGoogle: true, sessionEmail: mike, accounts: [cal]) == .connected(email: mike),
           "PB-210: both calendar scopes held: connected")
    expect(GoogleCalendarOffer.state(signedInWithGoogle: true, sessionEmail: "MIKE@example.com", accounts: [idOnly])
           == .noCalendarScope(email: "MIKE@example.com"), "PB-210: the calendar box unticked on Google's screen is not 'connected'")
    expect(GoogleCalendarOffer.state(signedInWithGoogle: true, sessionEmail: mike, accounts: [other]) == .offer(email: mike),
           "PB-210: another Google account does not hide the offer")
    let full = GoogleAccount(email: "emily@example.com", refreshToken: "t", scopes: GoogleScopes.all)
    expect(GoogleCalendarOffer.state(signedInWithGoogle: false, sessionEmail: "emily@example.com", accounts: [full]) == .hidden,
           "PB-210: a password sign-in with a full Google account connected does not see 'read only, Connected'")

    // fix round 1: renewing an account asks for its own scopes, never the all-in-one set
    let renew = GoogleAccount.renewScopes(cal)
    expect(Set(renew) == Set(GoogleCalendarOffer.scopes) && GoogleCalendarOffer.isReadOnly(renew),
           "PB-210: 'Sign in again' on a calendar-only account stays read only: \(renew)")
    expect(!renew.contains { $0.contains("drive") }, "PB-210: no drive.file on renewal of a calendar-only account")
    expect(Set(GoogleAccount.renewScopes(full)) == Set(GoogleScopes.all), "PB-210: a full account renews with everything it had")
    expect(GoogleAccount.renewScopes(nil) == GoogleScopes.all, "PB-210: no known account: the all-in-one set as before")
    let noRecord = GoogleAccount(email: mike, refreshToken: "t", scopes: [])
    expect(GoogleAccount.renewScopes(noRecord) == GoogleScopes.all, "PB-210: no scopes recorded: the all-in-one set")
    let pick = GoogleAccount.renewScopes(cal, adding: GoogleScopes.export)
    expect(Set(pick) == Set(GoogleCalendarOffer.scopes + GoogleScopes.export) && pick.count == Set(pick).count,
           "PB-210: the Drive picker adds drive.file only, not Docs or Meet: \(pick)")
    let calNoId = GoogleAccount(email: mike, refreshToken: "t", scopes: GoogleScopes.calendar)
    expect(GoogleAccount.renewScopes(calNoId).starts(with: GoogleScopes.identity), "PB-210: renewal always asks for identity (the email)")
}
