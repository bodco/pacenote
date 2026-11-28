import Foundation

/// What the package tells the host when a call ends. The host runs its after-call flow from it (notes, tasks, the
/// call's sync); the package keeps no state of the call after this.
public struct CallEndedEvent: Equatable, Sendable {
    /// the call's own id (the host's, or a new one the session made)
    public let callID: String
    /// the calendar event id of the meeting (`CallCalendarEventID`), nil for a call without one
    public let calendarEventID: String?
    public let startedAt: Date
    public let endedAt: Date
    /// the transcript file the call wrote, nil when nothing was recorded
    public let transcript: URL?

    public init(callID: String, calendarEventID: String?, startedAt: Date, endedAt: Date, transcript: URL?) {
        self.callID = callID
        self.calendarEventID = calendarEventID
        self.startedAt = startedAt
        self.endedAt = endedAt
        self.transcript = transcript
    }

    /// The call's length in whole seconds (never negative).
    public var durationS: Int { max(0, Int(endedAt.timeIntervalSince(startedAt))) }
}

/// One call from its start to its end in a host app: the meeting's lock is held while it runs, and `end` frees it and
/// gives the host one `callEnded` event (a second `end` does nothing).
public final class CallSession {
    public let callID: String
    public let calendarEventID: String?
    public let startedAt: Date
    private weak var host: CallHost?
    private var lock: MeetingCallLock?
    public private(set) var ended: CallEndedEvent?

    /// Starts a call for the meeting `calendarEventID` (nil: a call without a calendar event takes no lock). Refused
    /// with the holder's name when another app runs this meeting's call. `lockDirectory` is for tests.
    public static func start(host: CallHost, calendarEventID: String?, callID: String = UUID().uuidString, at: Date = Date(),
                             lockDirectory: URL = MeetingCallLock.directory) -> Result<CallSession, MeetingCallLock.Held> {
        var lock: MeetingCallLock?
        if let key = MeetingCallLock.key(calendarEventID: calendarEventID) {
            switch MeetingCallLock.acquire(key: key, holder: host.displayName, in: lockDirectory) {
            case .success(let l): lock = l
            case .failure(let held): return .failure(held)
            }
        }
        return .success(CallSession(host: host, lock: lock, callID: callID,
                                    calendarEventID: MeetingCallLock.key(calendarEventID: calendarEventID), startedAt: at))
    }

    private init(host: CallHost, lock: MeetingCallLock?, callID: String, calendarEventID: String?, startedAt: Date) {
        self.host = host
        self.lock = lock
        self.callID = callID
        self.calendarEventID = calendarEventID
        self.startedAt = startedAt
    }

    /// Whether the session holds its meeting's lock now.
    public var holdsMeeting: Bool { lock?.isHeld ?? false }

    /// Ends the call: the meeting is free for another app, then the host gets the event. Returns the event (the same
    /// one on a second call, which tells the host nothing new).
    @discardableResult
    public func end(at: Date = Date(), transcript: URL? = nil) -> CallEndedEvent {
        if let e = ended { return e }
        lock?.release()
        lock = nil
        let e = CallEndedEvent(callID: callID, calendarEventID: calendarEventID, startedAt: startedAt, endedAt: at, transcript: transcript)
        ended = e
        host?.callEnded(e)
        return e
    }

    deinit { lock?.release() }
}

/// The call's sync with the Pacenote server, only through the host's `CallServerClient` (its sign-in, its base URL):
/// the package never builds a server address of its own and sends nothing without a client.
public enum CallServerSync {
    public enum Refused: Error, Equatable {
        /// the host works without a server
        case noServer
        /// the path is not a relative path below the client's base URL (a full address, "//", "..", a query part)
        case badPath(String)
    }

    /// A request to `path` below the client's base URL ("v1/calls/ID"), with a JSON body when given.
    public static func request(_ path: String, method: String = "PUT", json: Data? = nil, server: CallServerClient?) -> Result<URLRequest, Refused> {
        guard let server else { return .failure(.noServer) }
        let p = path.hasPrefix("/") ? String(path.dropFirst()) : path
        let parts = p.split(separator: "/", omittingEmptySubsequences: false)
        guard !p.isEmpty, !p.contains("://"), !p.hasPrefix("/"), !p.contains("?"), !p.contains("#"), !p.contains("\\"),
              !parts.contains(where: { $0.isEmpty || $0 == ".." || $0 == "." }) else { return .failure(.badPath(path)) }
        let base = server.baseURL.absoluteString.hasSuffix("/") ? server.baseURL : server.baseURL.appendingPathComponent("")
        guard let url = URL(string: p, relativeTo: base)?.absoluteURL,
              url.host == server.baseURL.host, url.scheme == server.baseURL.scheme, url.port == server.baseURL.port else {
            return .failure(.badPath(path))
        }
        var r = URLRequest(url: url)
        r.httpMethod = method
        if let json {
            r.httpBody = json
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return .success(r)
    }

    /// Sends the request through the host's client. Without a client, or with a bad path, `done` gets the refusal at
    /// once and nothing is sent.
    public static func send(_ path: String, method: String = "PUT", json: Data? = nil, server: CallServerClient?,
                            done: @escaping @Sendable (Result<(Data?, HTTPURLResponse?), Error>) -> Void) {
        switch request(path, method: method, json: json, server: server) {
        case .failure(let why): done(.failure(why))
        case .success(let r):
            server?.send(r) { data, resp, err in done(err.map { .failure($0) } ?? .success((data, resp))) }
        }
    }
}
