import Foundation

// PB-13 (owner 25.11): the health of Notion and HubSpot for this user, and the staff badge of the Platform health check.
// The app sees every answer Notion and HubSpot give it (NotionAPI.call, HubSpotConnector.call, the Notion writer after
// the call). A failed answer becomes a problem on the integrations status icon on Home, with a hover list and one
// action that helps; the next good answer from the same service takes it away. No token, key or answer text is kept:
// only the service, the kind of problem and when it was seen.

public enum IntegrationProblem: String, CaseIterable, Sendable {
    case token        // 401: the key or the connection expired or was revoked
    case rateLimit    // 429: the service asks to slow down
    case outage       // 5xx: the service itself is failing

    /// The one action the popup offers.
    public enum Fix: Equatable, Sendable { case reconnect, checkAgain, statusPage }
    public var fix: Fix {
        switch self {
        case .token: return .reconnect
        case .rateLimit: return .checkAgain
        case .outage: return .statusPage
        }
    }

    /// A rate limit or an outage nobody saw again fades by itself; an expired token stays until a good answer.
    public var fadesAfter: TimeInterval? {
        switch self {
        case .token: return nil
        case .rateLimit: return 10 * 60
        case .outage: return 30 * 60
        }
    }

    /// The HTTP status of a service's answer. Anything else (403 scope, 404 not shared, 400 layout) is not a service
    /// health problem: the existing messages of the feature that asked already say what to fix.
    public static func of(status: Int) -> IntegrationProblem? {
        switch status {
        case 401: return .token
        case 429: return .rateLimit
        case 500...599: return .outage
        default: return nil
        }
    }

    /// A Notion 401 whose renewal gave no new token: "expired" only for a pasted key (no renewal exists) or when
    /// Pacenote's server said the connection must be made again. A renewal that failed because the server was busy or
    /// unreachable leaves the icon alone: Reconnect would fail for the same reason.
    public static func notionExpiredAfterRenewal(viaOAuth: Bool, needsReconnect: Bool) -> Bool {
        !viaOAuth || needsReconnect
    }

    /// The Notion writer's cause (Notices.swift). A network error is this Mac's connection, not a Notion outage.
    public static func of(notion f: NotionFailure) -> IntegrationProblem? {
        switch f {
        case .token: return .token
        case .busy: return .rateLimit
        case .server: return .outage
        default: return nil
        }
    }

    /// What the after-call Notion writer's failure does to the icon. The writer gets its token once before it starts
    /// (NotionAuth.ensureFresh skips its check for a while after a good one, and a renewal the server could not do
    /// leaves the old token), so its 401 is not proof by itself: the app asks Notion once more through NotionAPI.call,
    /// which renews the token and records the answer by the same rule as every other Notion request.
    public enum WriterHealth: Equatable, Sendable { case report(IntegrationProblem), recheck, none }
    public static func afterWriter(_ f: NotionFailure) -> WriterHealth {
        guard let p = of(notion: f) else { return .none }
        return p == .token ? .recheck : .report(p)
    }

    /// The writer's raw error. The AI summary fails before any Notion request ("summary request failed: ...",
    /// wrapup_notion.py) and its text may carry the AI provider's own codes (a 429, "service_unavailable"): that is not
    /// a Notion problem, whatever the text says.
    public static func afterWriter(raw: String) -> WriterHealth {
        let s = raw.lowercased()
        if s.contains("summary request failed") || s.contains("summary json was invalid") { return .none }
        return afterWriter(NotionFailure.classify(raw))
    }
}

public enum IntegrationService: String, CaseIterable, Sendable {
    case notion, hubspot

    public var title: String { self == .notion ? "Notion" : "HubSpot" }
    /// The provider's public status page (the popup's action for an outage).
    public var statusPage: URL {
        URL(string: self == .notion ? "https://www.notion-status.com" : "https://status.hubspot.com")!
    }
}

public struct IntegrationIssue: Equatable, Sendable {
    public let service: IntegrationService
    public let problem: IntegrationProblem
    public let at: Date
    public init(service: IntegrationService, problem: IntegrationProblem, at: Date) {
        self.service = service; self.problem = problem; self.at = at
    }
}

/// The last problem per service. Thread safe: HubSpot and Notion answers arrive on any thread.
public final class IntegrationIssues: @unchecked Sendable {
    public static let shared = IntegrationIssues()
    private let lock = NSLock()
    private var last: [IntegrationService: IntegrationIssue] = [:]
    private var _onChange: (@Sendable () -> Void)?
    /// Called (on the reporting thread, outside the lock) when the set of problems changed; the app hops to the
    /// main thread. Set and read under the lock, so a reporting thread never sees a half-written value.
    public var onChange: (@Sendable () -> Void)? {
        get { lock.withLock { _onChange } }
        set { lock.withLock { _onChange = newValue } }
    }

    public init() {}

    /// One answer of a service: a good one clears its problem, a failed one sets it (a newer problem replaces an older).
    public func record(_ s: IntegrationService, status: Int, now: Date = Date()) {
        if (200..<300).contains(status) { clear(s); return }
        guard let p = IntegrationProblem.of(status: status) else { return }
        report(s, p, now: now)
    }

    public func report(_ s: IntegrationService, _ p: IntegrationProblem, now: Date = Date()) {
        let changed: Bool = lock.withLock {
            let was = last[s]
            last[s] = IntegrationIssue(service: s, problem: p, at: now)
            // a problem that had already faded and came back shows at once, not on Home's next timer tick
            return was?.problem != p || was.map { Self.visible([$0], now: now).isEmpty } == true
        }
        if changed { onChange?() }
    }

    public func clear(_ s: IntegrationService) {
        let changed: Bool = lock.withLock { last.removeValue(forKey: s) != nil }
        if changed { onChange?() }
    }

    /// A service that is no longer connected (Disconnect, the key removed) loses its row: no good answer would clear it.
    public func dropDisconnected(notion: Bool, hubspot: Bool) {
        if !notion { clear(.notion) }
        if !hubspot { clear(.hubspot) }
    }

    /// The problems to show now, Notion first; a rate limit or an outage older than its fade time is not shown.
    public func active(now: Date = ShotDemo.now) -> [IntegrationIssue] {
        let all = lock.withLock { Array(last.values) }
        return Self.visible(all, now: now)
    }

    public static func visible(_ all: [IntegrationIssue], now: Date) -> [IntegrationIssue] {
        all.filter { i in i.problem.fadesAfter.map { now.timeIntervalSince(i.at) < $0 } ?? true }
            .sorted { $0.service.rawValue > $1.service.rawValue }     // notion, hubspot
    }
}

/// PB-13: the staff badge on the app's Console tab. The server's health check (every 15 min) answers
/// GET /v1/console/health/summary for staff: {"level": "ok" | "warning" | "alarm", "alarms": n, "warnings": n}.
/// Anything else (an older server without it, 403 for someone who is not staff, a broken body) shows no badge, so
/// the badge never depends on the service that failed.
public enum PlatformHealth {
    public static let summaryPath = "/v1/console/health/summary"
    public static let pollSeconds: TimeInterval = 15 * 60

    public enum Level: String, Sendable { case ok, warning, alarm }

    public struct Summary: Equatable, Sendable {
        public let level: Level
        public let alarms: Int
        public let warnings: Int
        public init(level: Level, alarms: Int, warnings: Int) { self.level = level; self.alarms = alarms; self.warnings = warnings }
        /// The badge: nil when all is OK.
        public var badge: Level? { level == .ok ? nil : level }
    }

    public static func parse(_ d: Data, status: Int) -> Summary? {
        guard status == 200, let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let l = (o["level"] as? String).flatMap(Level.init(rawValue:)) else { return nil }
        return Summary(level: l, alarms: (o["alarms"] as? Int) ?? 0, warnings: (o["warnings"] as? Int) ?? 0)
    }
}
