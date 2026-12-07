import Foundation

/// PB-162 T7 (docs/specs/PB-162-ai-routes-v1.md 5.1, 5.5): the request and the result of one ask from another app, Swift
/// side of livetips_m0.apps_ask, on the shared fixtures (Fixtures/pb162_ask_fixtures.json). Null fields stay null on
/// the way out (`routes` is under the proof and the hash of 5.6), so every optional is encoded explicitly.
public enum AppsAsk {
    /// The job name of an ask; it follows the `prep` order and rules (AIChain.order treats it like `prep`).
    public static let job = "ask"
    public static let fallbackModes = ["chosen_only", "free_only", "chain"]

    /// Any JSON, for the parts another task defines (`limits.routes`, 6.1, T12).
    public indirect enum JSONValue: Codable, Equatable, Sendable {
        case null, bool(Bool), number(Double), string(String), array([JSONValue]), object([String: JSONValue])
        public init(from decoder: Decoder) throws {
            let c = try decoder.singleValueContainer()
            if c.decodeNil() { self = .null }
            else if let b = try? c.decode(Bool.self) { self = .bool(b) }
            else if let n = try? c.decode(Double.self) { self = .number(n) }
            else if let s = try? c.decode(String.self) { self = .string(s) }
            else if let a = try? c.decode([JSONValue].self) { self = .array(a) }
            else { self = .object(try c.decode([String: JSONValue].self)) }
        }
        public func encode(to encoder: Encoder) throws {
            var c = encoder.singleValueContainer()
            switch self {
            case .null: try c.encodeNil()
            case .bool(let b): try c.encode(b)
            case .number(let n): try c.encode(n)
            case .string(let s): try c.encode(s)
            case .array(let a): try c.encode(a)
            case .object(let o): try c.encode(o)
            }
        }
    }

    public struct Message: Codable, Equatable, Sendable { public var role: String; public var content: String }
    public struct Fallback: Codable, Equatable, Sendable { public var mode: String }

    public struct Envelope: Codable, Equatable, Sendable {
        public var token_id: String, executor_id: String, sealed: String, stream: Bool
    }

    public struct Request: Codable, Equatable, Sendable {
        public var token_id: String, executor_id: String, client_request_id: String, issued_at: String, reply_key: String
        public var job: String
        public var messages: [Message]
        public var max_output_tokens: Int
        public var fallback: Fallback
        public var routes: [String]?
        public var proof: String

        enum CodingKeys: String, CodingKey {
            case token_id, executor_id, client_request_id, issued_at, reply_key, job, messages, max_output_tokens, fallback, routes, proof
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            token_id = try c.decode(String.self, forKey: .token_id); executor_id = try c.decode(String.self, forKey: .executor_id)
            client_request_id = try c.decode(String.self, forKey: .client_request_id)
            issued_at = try c.decode(String.self, forKey: .issued_at); reply_key = try c.decode(String.self, forKey: .reply_key)
            job = try c.decode(String.self, forKey: .job); messages = try c.decode([Message].self, forKey: .messages)
            max_output_tokens = try c.decode(Int.self, forKey: .max_output_tokens)
            fallback = try c.decodeIfPresent(Fallback.self, forKey: .fallback) ?? Fallback(mode: "free_only")
            routes = try c.decodeIfPresent([String].self, forKey: .routes); proof = try c.decode(String.self, forKey: .proof)
        }
        public func encode(to e: Encoder) throws {
            var c = e.container(keyedBy: CodingKeys.self)
            try c.encode(token_id, forKey: .token_id); try c.encode(executor_id, forKey: .executor_id)
            try c.encode(client_request_id, forKey: .client_request_id); try c.encode(issued_at, forKey: .issued_at)
            try c.encode(reply_key, forKey: .reply_key); try c.encode(job, forKey: .job); try c.encode(messages, forKey: .messages)
            try c.encode(max_output_tokens, forKey: .max_output_tokens); try c.encode(fallback, forKey: .fallback)
            try c.encode(routes, forKey: .routes); try c.encode(proof, forKey: .proof)   // null stays null
        }
        /// The checks of livetips_m0.apps_ask.parse_request beyond the types.
        public var valid: Bool {
            job == AppsAsk.job && !messages.isEmpty && messages.allSatisfy { ["system", "user", "assistant"].contains($0.role) }
                && max_output_tokens > 0 && fallbackModes.contains(fallback.mode)
                && (routes ?? []).allSatisfy { AIChain.defaultOrder.contains($0) }
        }
    }

    public struct Attempt: Codable, Equatable, Sendable {
        public var route: String, kind: String, result: String
        public var reason: String?
        public var at: String
        public var paid: Bool
        enum CodingKeys: String, CodingKey { case route, kind, result, reason, at, paid }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            route = try c.decode(String.self, forKey: .route); kind = try c.decode(String.self, forKey: .kind)
            result = try c.decode(String.self, forKey: .result); reason = try c.decode(String?.self, forKey: .reason)
            at = try c.decode(String.self, forKey: .at); paid = try c.decode(Bool.self, forKey: .paid)
        }
        public func encode(to e: Encoder) throws {
            var c = e.container(keyedBy: CodingKeys.self)
            try c.encode(route, forKey: .route); try c.encode(kind, forKey: .kind); try c.encode(result, forKey: .result)
            try c.encode(reason, forKey: .reason); try c.encode(at, forKey: .at); try c.encode(paid, forKey: .paid)
        }
        public var valid: Bool {
            AIChain.defaultOrder.contains(route) && ["answer", "probe", "quota_pass"].contains(kind)
                && ["answered", "out", "error", "refused"].contains(result)
        }
    }

    public struct Answer: Codable, Equatable, Sendable { public var text: String; public var finish: String }
    public struct Route: Codable, Equatable, Sendable {
        public var used: String?, model: String?, chosen: String?
        enum CodingKeys: String, CodingKey { case used, model, chosen }
        public func encode(to e: Encoder) throws {
            var c = e.container(keyedBy: CodingKeys.self)
            try c.encode(used, forKey: .used); try c.encode(model, forKey: .model); try c.encode(chosen, forKey: .chosen)
        }
    }
    public struct Usage: Codable, Equatable, Sendable {
        public var input_tokens: Int, output_tokens: Int
        public var cost_usd: Double?
        public var billed: Bool
        enum CodingKeys: String, CodingKey { case input_tokens, output_tokens, cost_usd, billed }
        public func encode(to e: Encoder) throws {
            var c = e.container(keyedBy: CodingKeys.self)
            try c.encode(input_tokens, forKey: .input_tokens); try c.encode(output_tokens, forKey: .output_tokens)
            try c.encode(cost_usd, forKey: .cost_usd); try c.encode(billed, forKey: .billed)
        }
    }
    public struct Limits: Codable, Equatable, Sendable { public var as_of: String; public var routes: [JSONValue] }
    public struct Executor: Codable, Equatable, Sendable { public var id: String, platform: String, app_version: String }

    public struct Result: Codable, Equatable, Sendable {
        public var ask_id: String, status: String
        public var answer: Answer?
        public var route: Route
        public var attempts: [Attempt]
        public var usage: Usage
        public var limits: Limits
        public var executor: Executor
        enum CodingKeys: String, CodingKey { case ask_id, status, answer, route, attempts, usage, limits, executor }
        public func encode(to e: Encoder) throws {
            var c = e.container(keyedBy: CodingKeys.self)
            try c.encode(ask_id, forKey: .ask_id); try c.encode(status, forKey: .status); try c.encode(answer, forKey: .answer)
            try c.encode(route, forKey: .route); try c.encode(attempts, forKey: .attempts); try c.encode(usage, forKey: .usage)
            try c.encode(limits, forKey: .limits); try c.encode(executor, forKey: .executor)
        }
    }
}
