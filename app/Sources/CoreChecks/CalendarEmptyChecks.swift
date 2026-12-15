import Foundation
import LiveTipsCore

/// PB-209: the reason Home is empty after the Mac calendar was connected.
func calendarEmptyPB209() {
    typealias C = CalendarEmpty
    let acct: [C.SourceKind] = [.account, .local, .birthdays]
    expect(C.cause(auth: .notAsked, calendars: [], enabled: 0, googleConnected: false) == .notAsked, "PB-209: never asked is named")
    expect(C.cause(auth: .denied, calendars: [], enabled: 0, googleConnected: false) == .denied, "PB-209: a No in Privacy is named")
    expect(C.cause(auth: .writeOnly, calendars: [], enabled: 0, googleConnected: false) == .writeOnly,
           "PB-209: write-only access (Add events only) is its own cause, not a plain No")
    expect(C.cause(auth: .full, calendars: [.local, .subscribed, .birthdays], enabled: 3, googleConnected: false) == .noAccount,
           "PB-209: full access with local calendars only means the Google account is not in Internet Accounts")
    expect(C.cause(auth: .full, calendars: [], enabled: 0, googleConnected: false) == .noAccount, "PB-209: no calendars at all is the same cause")
    expect(C.cause(auth: .full, calendars: acct, enabled: 0, googleConnected: false) == .allOff, "PB-209: every calendar unticked is named")
    expect(C.cause(auth: .full, calendars: acct, enabled: 2, googleConnected: false) == nil, "PB-209: accounts and ticked calendars: no cause, a sync or an empty day")
    for a in [C.Auth.notAsked, .denied, .writeOnly, .full] {
        expect(C.cause(auth: a, calendars: [], enabled: 0, googleConnected: true) == nil, "PB-209: a Google account connected in Pacenote needs no Mac cause")
        expect(C.cause(auth: a, calendars: [], enabled: 0, googleConnected: false, demo: true) == nil, "PB-209: demo mode never shows a cause")
    }
    expect(C.action(.notAsked) == .requestAccess && C.action(.denied) == .openPrivacy && C.action(.writeOnly) == .openPrivacy
           && C.action(.noAccount) == .openInternetAccounts && C.action(.allOff) == .openCalendarSettings, "PB-209: each cause has its button")
    expect(C.textKey(.writeOnly) == "cal.empty.writeOnly" && C.buttonKey(.noAccount) == "cal.empty.noAccount.button", "PB-209: i18n keys per cause")
}
