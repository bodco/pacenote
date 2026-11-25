import CryptoKit
import Foundation

/// PB-115 (SX1, D58): the team calendar. A person shares their calendar with their team lead (on by default, Settings >
/// Integrations > Calendars) in one of three scopes; the lead sees the shared events and the team's calls on Home.
/// Pure parts here (CoreChecks `teamCalendarSX1`): which events a scope shares, the only fields that leave the Mac, the
/// request paths, the lead's answer and the Home filter. The lead's copy lives in memory only, like the Team tab (D47.9).
public enum TeamCalendar {

    // MARK: the setting

    public static let enabledKey = "teamCalShare"        // Bool, on when missing
    public static let scopeKey = "teamCalScope"          // Scope raw value, Pacenote calls when missing
    public static let noticeKey = "teamCalNoticeSeen"    // the person was told once (onboarding or the Home line)

    public enum Scope: String, CaseIterable, Identifiable {
        case pacenote            // calls with a Meet, Zoom or Teams link
        case work                // also meetings with other people and no link
        case allButPrivate       // every event, except private ones
        public var id: String { rawValue }
    }

    public static func enabled(_ stored: Any?) -> Bool { (stored as? Bool) ?? true }
    public static func scope(_ stored: Any?) -> Scope { (stored as? String).flatMap(Scope.init) ?? .pacenote }

    // MARK: which events go

    /// What the rules need to know about one calendar row. `privacy`: Google's visibility (`private` and `confidential`
    /// are private); nil when it cannot be read (a macOS calendar with no Google copy in Pacenote: EventKit has no
    /// public privacy flag).
    public struct Source: Equatable {
        public var title: String
        public var start: Date
        public var end: Date
        public var attendees: Int          // other people, the person left out
        public var link: String?           // Meet, Zoom or Teams
        public var privacy: Bool?          // true private, false not private, nil unknown
        public var hidden: Bool            // "Not my call" on Home
        public init(title: String, start: Date, end: Date, attendees: Int, link: String?, privacy: Bool?, hidden: Bool = false) {
            self.title = title; self.start = start; self.end = end; self.attendees = attendees
            self.link = link; self.privacy = privacy; self.hidden = hidden
        }
        var hasLink: Bool { !(link ?? "").isEmpty }
        var isWork: Bool { hasLink || attendees > 0 }
    }

    /// Google's `visibility`: private and confidential keep the event on the Mac; default and public do not.
    public static func isPrivate(visibility: String?) -> Bool {
        ["private", "confidential"].contains((visibility ?? "").lowercased())
    }

    /// Two copies of one meeting (folded rows): one copy private makes it private; otherwise a copy that knows it is not
    /// private wins over unknown.
    public static func privacy(_ a: Bool?, _ b: Bool?) -> Bool? {
        if a == true || b == true { return true }
        return (a == false || b == false) ? false : nil
    }

    /// One row of the share: a private event never goes, in any scope; a hidden one neither. Pacenote calls: a call
    /// link. Work events: a link or other people. Everything except private: any event; one whose privacy cannot be
    /// read goes only when it is a meeting with other people or a link, so a personal block on a macOS calendar
    /// ("Doctor", "School run") stays on the Mac.
    public static func shares(_ e: Source, scope: Scope) -> Bool {
        if e.privacy == true || e.hidden { return false }
        switch scope {
        case .pacenote: return e.hasLink
        case .work: return e.isWork
        case .allButPrivate: return e.privacy == false || e.isWork
        }
    }

    /// The rows to send: none when sharing is off.
    public static func select(_ rows: [Source], on: Bool, scope: Scope) -> [Source] {
        on ? rows.filter { shares($0, scope: scope) } : []
    }

    // MARK: what leaves the Mac

    /// The only fields of a shared event, and the whole of them: title, start and end, the number of other people and the
    /// call link. No ids, emails, names, calendar or account, location, notes or attachments.
    public static let fields: Set<String> = ["title", "start", "end", "attendees", "link"]

    static let iso: ISO8601DateFormatter = { let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; return f }()

    public static func event(_ e: Source) -> [String: Any] {
        var o: [String: Any] = ["title": e.title, "start": iso.string(from: e.start), "end": iso.string(from: e.end),
                                "attendees": max(0, e.attendees)]
        o["link"] = e.hasLink ? e.link! : NSNull()
        return o
    }

    /// The body of `PUT /v1/calendar/shared`: the whole set replaces what the server had (an empty list removes
    /// everything shared), so a scope change or switching off takes effect at the next sync. Sorted, so the same events
    /// make the same bytes.
    public static func body(_ rows: [Source]) -> Data {
        let evs = rows.sorted { ($0.start, $0.title) < ($1.start, $1.title) }.map(event)
        return (try? JSONSerialization.data(withJSONObject: ["events": evs], options: [.sortedKeys])) ?? Data("{\"events\":[]}".utf8)
    }

    /// A short hash of a body: the sync sends only when it differs from the last one the server took.
    public static func hash(_ d: Data) -> String {
        SHA256.hash(data: d).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    public static let sharePath = "/v1/calendar/shared"

    /// The person has someone who sees their calls in a team organization (a team lead or C-level, D37): only then is
    /// there a lead to share with.
    public static func hasLead(_ orgs: [PacenoteServer.Org]) -> Bool {
        orgs.contains { $0.kind == "team" && !$0.visibleTo.isEmpty }
    }

    /// A server that does not have the endpoint yet answers 404, 405 or 501: nothing is shared, nothing to show, no error.
    public static func notThereYet(_ status: Int) -> Bool { [404, 405, 501].contains(status) }

    // MARK: the lead's side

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
