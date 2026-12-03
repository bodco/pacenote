import Foundation

/// PB-161: `pacenote://start?project=<slug or name>` or `pacenote://start?meeting=<calendar event id or iCalendar UID>`, with an
/// optional `title=`. Another app (a planner, a task, a calendar note) opens Pacenote on the right call.
/// Any app or web page can open a pacenote:// link, so the link only ever opens the call form; recording starts with
/// the person's own click there. The link carries no secret: any other query key (a token, a key, `record=1`) makes the
/// whole link refused, it is never partly acted on. The same contract is the one the Windows client follows.
public enum StartLink {
    public static let host = "start"
    public static let allowedKeys: Set<String> = ["project", "meeting", "title"]
    public static let maxProject = 200
    public static let maxMeeting = 512
    public static let maxTitle = 200

    public enum Target: Equatable {
        case project(String)
        case meeting(String)
    }

    public struct Request: Equatable {
        public var target: Target
        public var title: String?
        public init(target: Target, title: String? = nil) { self.target = target; self.title = title }
    }

    /// Any `pacenote://start...` link, a malformed one too (it gets the start link notice, never the call one).
    public static func isStart(_ u: URL) -> Bool { CallLink.isPacenote(u) && u.host?.lowercased() == host }

    /// The request of a well-formed start link; nil for anything else (another host, a path, an unknown or repeated
    /// key, both or neither of project and meeting, an empty or too long value, control characters, a project with a
    /// path separator; the value is only ever compared with the known projects, never turned into a path).
    public static func parse(_ u: URL) -> Request? {
        guard isStart(u), let c = URLComponents(url: u, resolvingAgainstBaseURL: false) else { return nil }
        guard c.user == nil, c.password == nil, c.port == nil, c.fragment == nil else { return nil }
        let path = c.percentEncodedPath
        guard path.isEmpty || path == "/" else { return nil }
        guard let items = c.queryItems, !items.isEmpty else { return nil }
        var seen: [String: String] = [:]
        for i in items {
            let k = i.name.lowercased()
            guard allowedKeys.contains(k), seen[k] == nil, let v = i.value else { return nil }
            let t = v.trimmingCharacters(in: .whitespaces)
            guard !t.isEmpty, !t.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) }) else { return nil }
            seen[k] = t
        }
        let target: Target
        switch (seen["project"], seen["meeting"]) {
        case (let p?, nil):
            guard p.count <= maxProject, !p.contains("/"), !p.contains("\\"), p != ".", p != ".." else { return nil }
            target = .project(p)
        case (nil, let m?):
            guard m.count <= maxMeeting else { return nil }
            target = .meeting(m)
        default: return nil
        }
        if let t = seen["title"], t.count > maxTitle { return nil }
        return Request(target: target, title: seen["title"])
    }

    /// The start link among the opened URLs: its request, `.malformed` for a damaged start link, nil when none is one.
    public enum Pick: Equatable { case request(Request), malformed }
    public static func pick(_ urls: [URL]) -> Pick? {
        if let r = urls.lazy.compactMap({ parse($0) }).first { return .request(r) }
        return urls.contains(where: isStart) ? .malformed : nil
    }

    /// What the app opens for a request, from what this Mac knows.
    public enum Outcome: Equatable {
        /// the call form for this project (slug as in the registry)
        case project(String)
        /// the call form for this calendar occurrence (CalendarService event id)
        case meeting(String)
        /// Home with this notice (i18n key)
        case notice(String)
    }

    /// A project matches its slug, else its name (any case; pass only the projects a call can start for); a meeting matches an occurrence id exactly, or an iCalendar UID, where
    /// the occurrence that has not ended yet and starts first wins (else the latest one that ended).
    public static func resolve(_ r: Request, projects: [(slug: String, name: String)], events: [(id: String, uid: String?, start: Date, end: Date)],
                               now: Date) -> Outcome {
        switch r.target {
        case .project(let q):
            let k = q.lowercased()
            guard let p = projects.first(where: { $0.slug.lowercased() == k }) ?? projects.first(where: { $0.name.lowercased() == k })
            else { return .notice("startLink.noProject") }
            return .project(p.slug)
        case .meeting(let id):
            if let e = events.first(where: { $0.id == id }) { return .meeting(e.id) }
            let same = events.filter { $0.uid == id }
            if let e = same.filter({ $0.end > now }).min(by: { $0.start < $1.start }) ?? same.max(by: { $0.start < $1.start }) {
                return .meeting(e.id)
            }
            return .notice("startLink.noMeeting")
        }
    }

    /// Round 1 (review): what to do with a resolved link now. A meeting not found while the calendars are still on their
    /// first load after app start (the Google accounts are read in the background, their events come after a network
    /// request) waits for that load instead of being refused; it is resolved again once the load is done, still inside
    /// the 3 minutes a link may wait. Everything else acts at once.
    public enum Step: Equatable { case act(Outcome), wait }
    public static func step(_ o: Outcome, calendarsLoading: Bool) -> Step {
        o == .notice("startLink.noMeeting") && calendarsLoading ? .wait : .act(o)
    }

    /// The link as another app builds it (query values percent-encoded); "" for an empty value.
    public static func url(project: String? = nil, meeting: String? = nil, title: String? = nil) -> String {
        var c = URLComponents()
        c.scheme = CallLink.scheme
        c.host = host
        var q: [URLQueryItem] = []
        if let p = project, !p.isEmpty { q.append(URLQueryItem(name: "project", value: p)) }
        if let m = meeting, !m.isEmpty { q.append(URLQueryItem(name: "meeting", value: m)) }
        if let t = title, !t.isEmpty { q.append(URLQueryItem(name: "title", value: t)) }
        guard !q.isEmpty else { return "" }
        c.queryItems = q
        // URLComponents leaves "+", "&" inside values as is in some cases; encode them so the value parses back
        c.percentEncodedQuery = c.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        return c.string ?? ""
    }
}
