import Foundation

/// What a host app gives the call parts of this package. The package never reads the state of the app it runs in
/// (no singletons, no `UserDefaults.standard`, no `Bundle.main`): everything it needs comes through this protocol.
public protocol CallHost: AnyObject {
    /// The folder where the host keeps call files (preparations, transcripts). The package writes only below it.
    var storageRoot: URL { get }
    /// The signed-in person, or nil when nobody is signed in.
    var currentUser: CallUser? { get }
    /// The organisation the person works in now, or nil.
    var currentOrg: CallOrg? { get }
    /// The client for the Pacenote server the host is signed in to, or nil when the host works without one.
    var server: CallServerClient? { get }
    /// The name shown to the person when another app holds a meeting's call ("already running in ...").
    var displayName: String { get }
    /// One line for the host's log. The package never logs a key, a token or a transcript line.
    func log(_ line: String)
}

public struct CallUser: Equatable, Sendable {
    public var id: String
    public var name: String
    public var email: String?

    public init(id: String, name: String, email: String? = nil) {
        self.id = id
        self.name = name
        self.email = email
    }
}

public struct CallOrg: Equatable, Sendable {
    public var id: String
    public var name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

/// The server calls the package makes go through the host, so the host's sign-in, base URL and retries apply. The
/// package never builds a server address of its own.
public protocol CallServerClient: AnyObject {
    var baseURL: URL { get }
    /// Sends a request signed in as the current user; `done` runs once, on any thread.
    func send(_ request: URLRequest, done: @escaping @Sendable (Data?, HTTPURLResponse?, Error?) -> Void)
}
