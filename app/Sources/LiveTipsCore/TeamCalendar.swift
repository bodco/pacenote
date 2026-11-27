import CryptoKit
import Foundation

/// PB-115 (SX1, owner decision 25.11): the team calendar. A person chooses, calendar by calendar, what their team lead
/// sees (Settings > Integrations > Calendars > Team: every macOS calendar and every Google calendar connected in Pacenote
/// has its own "Show to my team lead" box, off until ticked; the master switch is on by default). A ticked calendar shares
/// all its events, an unticked one nothing. The lead sees the shared events and the team's calls on Home.
/// Pure parts here (CoreChecks `teamCalendarSX1`): which events go, the only fields that leave the Mac, when a request is
/// made at all, the request paths, the lead's answer and the Home filter. The lead's copy lives in memory only (D47.9).
public enum TeamCalendar {

    // MARK: the setting

    public static let enabledKey = "teamCalShareBy"        // [account email: Bool]: the master switch, on when missing
    public static let calendarsKey = "teamCalCalendars"    // [account email: [String]]: the ticked calendar keys (opt-in)
    public static let noticeKey = "teamCalNoticeSeen"      // String: the account email that answered the Home line

    /// The master switch of `me` (review r9: per account like the ticks, so another account turning it on on this Mac
    /// never undoes this account's off). On when never set; off when signed out (empty email), so nothing is shared.
    public static func enabled(_ stored: Any?, me: String) -> Bool {
        let m = owner(me)
        guard !m.isEmpty else { return false }
        return (stored as? [String: Bool])?[m] ?? true
    }

    /// The stored value after `me` set the master switch to `on`; other accounts' switches stay as they were.
    public static func storingEnabled(_ on: Bool, me: String, into stored: Any?) -> [String: Bool] {
        var d = (stored as? [String: Bool]) ?? [:]
        let m = owner(me)
        guard !m.isEmpty else { return d }
        d[m] = on ? nil : false
        return d
    }

    /// The key of the record of what the server holds from `email` (the same lowercased owner as the ticks).
    public static func sentKey(_ email: String) -> String { "teamCalSent." + owner(email) }

    /// The ticks and the notice belong to the Pacenote account, not the Mac: another account signing in on this Mac sees
    /// nothing ticked and the notice again, so nothing is shared for a person who never saw the list.
    static func owner(_ email: String) -> String { email.trimmingCharacters(in: .whitespaces).lowercased() }

    /// The calendars `me` ticked; none when never set, for another account, or signed out (empty email).
    public static func ticked(_ stored: Any?, me: String) -> Set<String> {
        let m = owner(me)
        guard !m.isEmpty, let d = stored as? [String: [String]] else { return [] }
        return Set(d[m] ?? [])
    }

    /// The stored value after `me` ticked `t`; other accounts' ticks stay as they were.
    public static func storing(_ t: Set<String>, me: String, into stored: Any?) -> [String: [String]] {
        var d = (stored as? [String: [String]]) ?? [:]
        let m = owner(me)
        guard !m.isEmpty else { return d }
        d[m] = t.isEmpty ? nil : t.sorted()
        return d
    }

    /// The Home line was answered by `me` (the stored value is that account's email).
    public static func noticeSeen(_ stored: Any?, me: String) -> Bool {
        let m = owner(me)
        return !m.isEmpty && (stored as? String).map(owner) == m
    }

    /// The key of a macOS calendar (EventKit `calendarIdentifier`) and of a Google calendar connected in Pacenote
    /// (`account|calendarID`). A calendar that shows up later has no key in the ticked set, so it starts off.
    public static func macKey(_ calendarIdentifier: String) -> String { "ek:" + calendarIdentifier }
    public static func googleKey(_ accountAndCalendar: String) -> String { "g:" + accountAndCalendar }

    /// The calendar keys of one meeting folded from several copies (a macOS copy of a Google event, the same invite in
    /// two accounts): all of them, in order, once.
    public static func keys(_ a: [String], _ b: [String]) -> [String] { a + b.filter { !a.contains($0) } }

    // MARK: which events go

    /// What the rules need to know about one calendar row.
    public struct Source: Equatable {
        public var title: String
        public var start: Date
        public var end: Date
        public var attendees: Int          // other people, the person left out
        public var link: String?           // Meet, Zoom or Teams
        public var calendars: [String]     // the keys of the calendars this meeting is in (its copies too)
        public var hidden: Bool            // "Not my call" on Home
        public init(title: String, start: Date, end: Date, attendees: Int, link: String?, calendars: [String], hidden: Bool = false) {
            self.title = title; self.start = start; self.end = end; self.attendees = attendees
            self.link = link; self.calendars = calendars; self.hidden = hidden
        }
        var hasLink: Bool { !(link ?? "").isEmpty }
    }

    /// One row of the share: an event in a ticked calendar goes (if one copy of a meeting is in a ticked calendar, the
    /// meeting goes); an event hidden with Not my call does not.
    public static func shares(_ e: Source, ticked: Set<String>) -> Bool {
        !e.hidden && e.calendars.contains { ticked.contains($0) }
    }

    /// The rows to send: none when sharing is off.
    public static func select(_ rows: [Source], on: Bool, ticked: Set<String>) -> [Source] {
        on ? rows.filter { shares($0, ticked: ticked) } : []
    }

    // MARK: what leaves the Mac

    /// The only fields of a shared event, and the whole of them: title, start and end, the number of other people and the
    /// call link. No ids, emails, names, calendar or account, location, notes or attachments.
    public static let fields: Set<String> = ["title", "start", "end", "attendees", "link"]

    static let iso: ISO8601DateFormatter = { let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; return f }()

    public static func event(_ e: Source) -> [String: Any] {
        var o: [String: Any] = ["title": e.title, "start": iso.string(from: e.start), "end": iso.string(from: e.end),
                                "attendees": max(0, e.attendees)]
        o["link"] = sentLink(e.link).map { $0 as Any } ?? NSNull()   // only a Meet, Zoom or Teams https link leaves the Mac
        return o
    }

    /// Review r7: the call link as it leaves the Mac: https, the host and the path only. The query and the fragment
    /// (a Zoom `pwd=`, a Google `authuser=` email, a Teams `context` with tenant and organizer ids), a user name or a port
    /// never go. Nil for anything that is not a Meet, Zoom or Teams https link.
    public static func sentLink(_ s: String?) -> String? {
        guard let u = callURL(s), let host = u.host?.lowercased() else { return nil }
        var c = URLComponents()
        c.scheme = "https"; c.host = host
        c.percentEncodedPath = URLComponents(url: u, resolvingAgainstBaseURL: false)?.percentEncodedPath ?? ""
        return c.string
    }

    /// The body of `PUT /v1/calendar/shared`: the organization whose lead sees it and the whole set, which replaces what
    /// the server had for this person there (an empty list removes everything shared), so a change in Settings or
    /// switching off takes effect at the next sync. Sorted, so the same events make the same bytes.
    public static func body(_ rows: [Source], org: String) -> Data {
        let evs = rows.sorted { ($0.start, $0.title) < ($1.start, $1.title) }.map(event)
        let o: [String: Any] = ["org_id": org, "events": evs]
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
    }

    /// A short hash of a body: the sync sends only when it differs from the last one the server took.
    public static func hash(_ d: Data) -> String {
        SHA256.hash(data: d).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    public static let sharePath = "/v1/calendar/shared"

    /// The one team organization where someone sees my calls (a team lead or C-level, D37). None, or more than one
    /// (which lead would see which calendar is not clear yet): nil, and nothing is shared.
    public static func leadOrg(_ orgs: [PacenoteServer.Org]) -> String? {
        let withLead = orgs.filter { $0.kind == "team" && !$0.visibleTo.isEmpty }
        return withLead.count == 1 ? withLead[0].id : nil
    }

    /// A server that does not have the endpoint yet answers 404, 405 or 501: nothing is shared, nothing to show, no error.
    public static func notThereYet(_ status: Int) -> Bool { [404, 405, 501].contains(status) }

    /// Review r5: a refused request is not repeated every 5 minutes. A server without the endpoint (404, 405, 501) holds
    /// every sync of this account for 6 hours; another refusal for good (4xx other than 401, 408 and 429) holds only that
    /// same body for an hour, so a change in Settings (another set, or the empty one) still goes at the next sync. The hold
    /// belongs to the account: another account signing in on this Mac is not held. Network errors, 401, 408, 429 and 5xx
    /// are tried again at the next sync.
    public struct Hold: Equatable {
        public var account: String
        public var hash: String?            // nil: every body
        public var until: Double
        public init(account: String, hash: String?, until: Double) { self.account = account; self.hash = hash; self.until = until }
    }

    public static func hold(after status: Int, body: Data = Data(), account: String, hash: String, now: Double) -> Hold? {
        if status == 403, twoFactorHold(body) { return nil }        // goes again right after the two-factor setup
        if notThereYet(status) { return Hold(account: owner(account), hash: nil, until: now + 6 * 3600) }
        if (400..<500).contains(status) && ![401, 408, 429].contains(status) {
            return Hold(account: owner(account), hash: hash, until: now + 3600)
        }
        return nil
    }

    public static func held(_ h: Hold?, account: String, hash: String, now: Double) -> Bool {
        guard let h, now < h.until, !h.account.isEmpty, h.account == owner(account) else { return false }
        return h.hash == nil || h.hash == hash
    }

    /// Review r3: from the moment a sign-out starts no sync goes for a minute, so no older set lands after the empty one.
    public static func maySync(signingOutAt: Date?, now: Date) -> Bool {
        guard let t = signingOutAt else { return true }
        return now.timeIntervalSince(t) >= 60
    }

    // MARK: when a request is made

    /// What the server holds from this person, as this Mac last left it: the hash of a non-empty set, when, and for which
    /// organization. Nil: the server holds nothing from here (never sent, or the last thing sent was an empty set).
    public struct Sent: Equatable {
        public var hash: String
        public var at: Double
        public var org: String
        public init(hash: String, at: Double, org: String) { self.hash = hash; self.at = at; self.org = org }
        public var stored: String { hash + "|" + String(Int(at)) + "|" + org }
        public static func read(_ s: String?) -> Sent? {
            let p = (s ?? "").split(separator: "|", maxSplits: 2, omittingEmptySubsequences: false).map(String.init)
            guard p.count == 3, !p[0].isEmpty, !p[2].isEmpty, let at = Double(p[1]) else { return nil }
            return Sent(hash: p[0], at: at, org: p[2])
        }
    }

    public enum Action: Equatable {
        case none
        case clear(org: String)                      // PUT an empty set for an organization that is no longer the one
        case send(org: String, empty: Bool)          // PUT the current set (empty: off or nothing ticked any more)
    }

    /// The one decision every sync path takes (the Settings change, the 5-minute timer, a calendar change, organizations
    /// changed). No request at all while nothing is shared and the server holds nothing from this person: nothing ticked,
    /// the notice only seen, the Settings button only opened, sharing off from the start. A set the server holds is
    /// removed when it is emptied, or when the lead's organization changed or became more than one. The same set is sent
    /// again only after 6 hours.
    public static func plan(rows: Int, hash: String, org: String?, last: Sent?, now: Double) -> Action {
        if let l = last, l.org != org { return .clear(org: l.org) }
        guard let org else { return .none }
        if rows == 0 { return last == nil ? .none : .send(org: org, empty: true) }
        if let l = last, l.hash == hash, now - l.at < 6 * 3600 { return .none }
        return .send(org: org, empty: false)
    }

    /// The answer to a `.clear`: the old organization's set is gone on success, and also when the server refuses for
    /// good (the person left that organization, it is gone, an older server: 4xx other than 401, 408 and 429), so a
    /// refusal there never holds back the new organization. A network error, 401, 408, 429 or 5xx: try again later.
    /// A 403 `two_factor_enrollment_required` (the organization requires two-factor sign-in and it is not on yet) is
    /// not a refusal for good: the set stays on the server, so it is tried again after the setup.
    public static func cleared(_ status: Int, body: Data = Data()) -> Bool {
        if status == 403, twoFactorHold(body) { return false }
        return (200..<300).contains(status) || ((400..<500).contains(status) && ![401, 408, 429].contains(status))
    }

    static func twoFactorHold(_ body: Data) -> Bool {
        guard let o = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] else { return false }
        let t = (o["type"] as? String) ?? (o["code"] as? String) ?? ""
        return t.split(separator: "/").last.map(String.init) == "two_factor_enrollment_required"
    }

    // MARK: the lead's side

    /// The lead's Home lists belong to the Pacenote account they were loaded for. Another account signed in on this Mac,
    /// or nobody: they are dropped before anything is shown or kept, also when a load for the old account ends late.
    public static func listsBelong(loadedFor: String?, me: String) -> Bool {
        guard let l = loadedFor else { return false }
        let m = owner(me)
        return !m.isEmpty && owner(l) == m
    }

    public static func teamPath(org: String, from: Date, to: Date) -> String {
        "/v1/team/calendar?" + TeamCalls.query([("org_id", org), ("from", iso.string(from: from)), ("to", iso.string(from: to))])
    }

    public struct Shared: Identifiable, Equatable {
        public var id: String { orgID + "|" + ownerID + "|" + iso.string(from: start) + "|" + title }
        public var orgID: String
        public var ownerID: String
        public var ownerName: String
        public var title: String
        public var start: Date
        public var end: Date
        public var attendees: Int
        public var link: URL?
        public init(orgID: String, ownerID: String, ownerName: String, title: String, start: Date, end: Date, attendees: Int, link: URL?) {
            self.orgID = orgID; self.ownerID = ownerID; self.ownerName = ownerName; self.title = title
            self.start = start; self.end = end; self.attendees = attendees; self.link = link
        }
    }

    /// Only https call links of Meet, Zoom or Teams open from the lead's Home.
    public static func callURL(_ s: Any?) -> URL? {
        guard let s = s as? String, let u = URL(string: s), u.scheme == "https", let h = u.host?.lowercased() else { return nil }
        let ok = ["meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com"].contains { h == $0 || h.hasSuffix("." + $0) }
        return ok ? u : nil
    }

    public static func shared(_ d: Data, org: String) -> [Shared]? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let items = o["items"] as? [[String: Any]] else { return nil }
        return items.compactMap { x -> Shared? in
            guard let s = TeamCalls.date(x["start"]), let e = TeamCalls.date(x["end"]) else { return nil }
            return Shared(orgID: org, ownerID: (x["owner_id"] as? String) ?? "", ownerName: (x["owner_name"] as? String) ?? "",
                          title: (x["title"] as? String) ?? "", start: s, end: e, attendees: (x["attendees"] as? Int) ?? 0,
                          link: callURL(x["link"]))
        }
    }

    /// A row of the team list that is the lead's own (the server may list them): it stays under My calls only. An
    /// unknown id on either side is never mine.
    public static func isMine(_ ownerID: String, me: String) -> Bool { !me.isEmpty && ownerID.lowercased() == me.lowercased() }

    /// The team's shared events on the lead's Home without the lead's own (review r5), the ones still under way, by start.
    public static func teamShared(_ s: [Shared], me: String, now: Date) -> [Shared] {
        s.filter { !isMine($0.ownerID, me: me) && $0.end > now }.sorted { $0.start < $1.start }
    }

    /// Review r7: the line under an empty Team calendar. Not loaded yet for this account (just after the organizations
    /// changed, another account signed in, or the first load still running): "Loading", never "shared nothing". Nil while
    /// there are rows.
    public static func emptyNote(rows: Int, loaded: Bool, failed: Bool) -> String? {
        if rows > 0 { return nil }
        if failed { return "teamcal.home.failed" }
        return loaded ? "teamcal.home.empty" : "teamcal.home.loading"
    }

    /// Review r7: the lead's Home loads the team again 5 minutes after the last try, and at once when nothing was tried
    /// since the lists were cleared. Driven by Home's own clock, not a timer made in the view.
    public static func refreshDue(lastTry: Date?, now: Date) -> Bool {
        guard let t = lastTry else { return true }
        return now.timeIntervalSince(t) >= 300
    }

    /// "1 person" or "{n} people" (review r5).
    public static func peopleKey(_ n: Int) -> String { n == 1 ? "teamcal.people.one" : "teamcal.people" }

    // MARK: the Home filter

    public enum Filter: String, CaseIterable, Identifiable {
        case mine, team, all
        public var id: String { rawValue }
        public var showsMine: Bool { self != .team }
        public var showsTeam: Bool { self != .mine }
    }

    /// The filter Home uses: My calls for someone with no Team tab, whatever was stored before.
    public static func filter(_ stored: String, lead: Bool) -> Filter {
        lead ? (Filter(rawValue: stored) ?? .mine) : .mine
    }

    /// One Recent calls list from my calls and the team's, newest first, at most `limit`.
    public static func recent<A, B>(mine: [A], team: [B], filter: Filter, limit: Int,
                                   mineDate: (A) -> Date, teamDate: (B) -> Date?) -> [Either<A, B>] {
        var rows: [(Date, Either<A, B>)] = []
        if filter.showsMine { rows += mine.map { (mineDate($0), .left($0)) } }
        if filter.showsTeam { rows += team.map { (teamDate($0) ?? .distantPast, .right($0)) } }
        return Array(rows.enumerated().sorted { ($0.element.0, -$0.offset) > ($1.element.0, -$1.offset) }.prefix(limit).map { $0.element.1 })
    }

    public enum Either<A, B> { case left(A), right(B) }
}
