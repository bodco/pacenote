import Foundation

/// One way to an AI that a job can use. The host says which ways it has (`CallHost.aiRoutes`); the package never
/// signs in, holds a key or calls an AI itself.
public struct CallAIRoute: Equatable, Hashable, Sendable {
    /// What kind of way it is, in the order the package tries them (owner: a job a model on this Mac can do runs there).
    public enum Kind: Int, Comparable, CaseIterable, Sendable {
        /// a model on this Mac
        case localModel
        /// an AI account the person signed in to in the host (a Claude or ChatGPT account); the sign-in stays with the host
        case signedInAccount
        /// an API key saved in the host
        case apiKey

        public static func < (a: Kind, b: Kind) -> Bool { a.rawValue < b.rawValue }

        public var name: String {
            switch self {
            case .localModel: return "model on this Mac"
            case .signedInAccount: return "signed-in account"
            case .apiKey: return "API key"
            }
        }
    }

    /// the host's own name of the way ("local", "claude-account", "openai-key"); shown in the route report
    public var id: String
    public var kind: Kind

    public init(id: String, kind: Kind) {
        self.id = id
        self.kind = kind
    }
}

/// A job the AI does for a call (the preparation, live tips, the notes after the call).
public struct CallAIJob: Equatable, Sendable {
    public var name: String
    /// a model on this Mac can do it (live tips cannot: too slow for a call)
    public var runsLocally: Bool

    public init(_ name: String, runsLocally: Bool) {
        self.name = name
        self.runsLocally = runsLocally
    }

    public static let prep = CallAIJob("prep", runsLocally: true)
    public static let tips = CallAIJob("tips", runsLocally: false)
    public static let after = CallAIJob("after", runsLocally: true)
}

/// The order a job tries its ways. Pure, so a host tests it like the start plan.
public enum CallAIRoutePlan {
    /// Whose order it is.
    public enum Origin: Equatable, Sendable {
        /// a host app: the package's order, a model on this Mac (when the job can run on it), then the signed-in
        /// accounts, then the API keys, each kind in the order the host listed them
        case hostApp
        /// Pacenote: its own order (Settings > AI, the chosen AI first, the model on this Mac last), kept as it is, so
        /// nothing changes for Pacenote's users; `available` is not used
        case pacenote(order: [CallAIRoute])
    }

    public static func order(job: CallAIJob, available: [CallAIRoute], origin: Origin = .hostApp) -> [CallAIRoute] {
        switch origin {
        case .hostApp:
            var seen = Set<String>()
            return available.filter { seen.insert($0.id).inserted }.enumerated()
                .filter { job.runsLocally || $0.element.kind != .localModel }
                .sorted { ($0.element.kind, $0.offset) < ($1.element.kind, $1.offset) }
                .map { $0.element }
        case .pacenote(let own):
            return own
        }
    }
}

/// Which way answered a job, and what happened on the ways tried before it. One report per job run.
public struct CallAIRouteReport: Equatable, Sendable {
    public enum Outcome: Equatable, Sendable {
        case answered
        /// it was tried and did not answer (a short reason: "limit", "credit", "auth", "error")
        case failed(String)
    }

    public struct Attempt: Equatable, Sendable {
        public var route: CallAIRoute
        public var outcome: Outcome
        public init(route: CallAIRoute, outcome: Outcome) {
            self.route = route
            self.outcome = outcome
        }
    }

    public var job: String
    public var attempts: [Attempt]

    public init(job: String, attempts: [Attempt] = []) {
        self.job = job
        self.attempts = attempts
    }

    /// The way that answered, nil when none did.
    public var answeredBy: CallAIRoute? { attempts.first { $0.outcome == .answered }?.route }

    /// One line for the host's log: "prep: answered by local (model on this Mac); tried before: claude-key (limit)".
    /// Only route names and short reasons, never a prompt, a key or an answer.
    public var line: String {
        let failed = attempts.compactMap { a -> String? in
            if case .failed(let why) = a.outcome { return a.route.id + " (" + why + ")" }
            return nil
        }
        let head = answeredBy.map { "answered by " + $0.id + " (" + $0.kind.name + ")" } ?? "no route answered"
        return job + ": " + head + (failed.isEmpty ? "" : "; tried before: " + failed.joined(separator: ", "))
    }

    /// Runs a job down `order`: each way in turn until one answers. `attempt` is the host's call of the AI.
    public static func run(job: CallAIJob, order: [CallAIRoute], attempt: (CallAIRoute) -> Outcome) -> CallAIRouteReport {
        var r = CallAIRouteReport(job: job.name)
        for route in order {
            let o = attempt(route)
            r.attempts.append(Attempt(route: route, outcome: o))
            if o == .answered { break }
        }
        return r
    }
}
