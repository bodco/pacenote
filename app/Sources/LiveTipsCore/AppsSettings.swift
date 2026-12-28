import Foundation

/// PB-162 T16 (docs/specs/PB-162-ai-routes-v1.md 8.2, 11.2): the person's settings for apps on this executor (this Mac),
/// as pure logic. Everything is off by default, a missing or damaged file reads as everything off, and the pipe answers
/// of the link process (`plan_switches`, `token`) are built here, so the screen and the link never disagree.
///
/// Kept in `state/apps-settings.json` next to the other state of the engine. It holds switches, route names and a
/// dollar ceiling per token id: never a token, a secret, a key or any text of an ask.
public enum AppsSettings {
    /// 11.2: the plan routes an app may ever use, and nothing else. Gemini is not here and cannot be added by a setter.
    public static let planRoutes = AppsRoutes.planRoutes
    public static let keyRoutes = AppsRoutes.keyRoutes
    public static let allRoutes = ["code", "codex", "api", "openai", "gemini", "local"]
    public static let fileName = "apps-settings.json"
    public static let asksWindowSeconds: Double = 24 * 3600

    public struct TokenSetting: Codable, Equatable {
        public var routes: [String]
        /// `app_ceiling` (8.2): the monthly USD the token may spend on key routes; 0 = no paid use.
        public var appCeiling: Double
        public init(routes: [String] = ["local"], appCeiling: Double = 0) {
            self.routes = routes; self.appCeiling = appCeiling
        }
    }

    public struct State: Codable, Equatable {
        /// "Let apps use my AI routes" (decision 11: off).
        public var enabled = false
        /// The one-time explanation (decision 11) was shown and accepted.
        public var explanationSeen = false
        /// The person's switch per plan route (11.2), `code` and `codex` only; a missing entry is off.
        public var planRoutes: [String: Bool] = ["code": false, "codex": false]
        /// "Apps may use my API keys" (decision 2 (b)): off.
        public var appsMayUseKeys = false
        public var tokens: [String: TokenSetting] = [:]

        public init() {}

        public func planOn(_ route: String) -> Bool { AppsSettings.planRoutes.contains(route) && planRoutes[route] == true }

        /// The explanation comes up the first time the person opens the screen, and then never again.
        public var shouldExplain: Bool { !explanationSeen }

        public mutating func markExplained() { explanationSeen = true }

        /// false (and nothing changes) for any route that is not `code` or `codex`: there is no switch for Gemini.
        @discardableResult public mutating func setPlanRoute(_ route: String, on: Bool) -> Bool {
            guard AppsSettings.planRoutes.contains(route) else { return false }
            planRoutes[route] = on
            return true
        }

        /// A new token starts with the local model only and no money (8.2: the ceiling is 0 unless the person sets it).
        public mutating func addToken(_ id: String) {
            guard !id.isEmpty, tokens[id] == nil else { return }
            tokens[id] = TokenSetting()
        }

        public mutating func removeToken(_ id: String) { tokens[id] = nil }

        public mutating func setToken(_ id: String, routes: [String], appCeiling: Double) {
            guard !id.isEmpty else { return }
            tokens[id] = AppsSettings.normalized(TokenSetting(routes: routes, appCeiling: appCeiling))
        }

        /// A token that is gone on the server must not leave a setting behind.
        public mutating func prune(keeping ids: Set<String>) {
            tokens = tokens.filter { ids.contains($0.key) }
        }
    }

    /// Known routes only, once each, in the default order; a ceiling that is not a finite number of at least 0 is 0; a
    /// key route needs a ceiling above 0 (8.2: "a key route ticked for a token needs a ceiling too").
    public static func normalized(_ t: TokenSetting) -> TokenSetting {
        let c = t.appCeiling.isFinite && t.appCeiling > 0 ? (t.appCeiling * 100).rounded() / 100 : 0
        let keep = allRoutes.filter { r in t.routes.contains(r) && (c > 0 || !keyRoutes.contains(r)) }
        return TokenSetting(routes: keep, appCeiling: c)
    }

    public static func decode(_ data: Data?) -> State {
        guard let data, let s = try? JSONDecoder().decode(State.self, from: data) else { return State() }
        var out = State()
        out.enabled = s.enabled
        out.explanationSeen = s.explanationSeen
        out.appsMayUseKeys = s.appsMayUseKeys
        for r in planRoutes { out.planRoutes[r] = s.planRoutes[r] == true }       // an unknown entry (gemini) is dropped
        for (id, t) in s.tokens where !id.isEmpty { out.tokens[id] = normalized(t) }
        return out
    }

    public static func encode(_ s: State) -> Data {
        let e = JSONEncoder()
        e.outputFormatting = [.sortedKeys]
        return (try? e.encode(s)) ?? Data("{}".utf8)
    }

    // MARK: what the link process is told

    /// The pipe answer of `{"need": "plan_switches"}`: `code` and `codex` only, never `gemini`.
    public static func planSwitchesAnswer(_ s: State) -> [String: Bool] {
        Dictionary(uniqueKeysWithValues: planRoutes.map { ($0, s.planOn($0)) })
    }

    /// The pipe answer of `{"need": "token", "token_id"}`. nil for a token with no setting: it may use no route.
    public static func tokenAnswer(_ s: State, tokenID: String) -> [String: Any]? {
        guard let t = s.tokens[tokenID] else { return nil }
        return ["routes": t.routes, "app_ceiling": t.appCeiling, "apps_may_use_keys": s.appsMayUseKeys]
    }

    /// The condition the supervisor reads from here (`AppsLink.Conditions.switchOn`).
    public static func linkConditions(_ s: State, signedIn: Bool, awake: Bool, executorReady: Bool) -> AppsLink.Conditions {
        AppsLink.Conditions(signedIn: signedIn, switchOn: s.enabled, awake: awake, executorReady: executorReady)
    }

    // MARK: what the screen shows for a plan route

    public enum PlanRouteState: Equatable {
        case notInThisVersion      // the release value in rules/apps.yaml is off: the switch is shown disabled
        case off
        case on
    }

    public static func planRouteState(_ s: State, route: String, release: [String: Bool]) -> PlanRouteState {
        guard planRoutes.contains(route), release[route] == true else { return .notInThisVersion }
        return s.planOn(route) ? .on : .off
    }

    // MARK: the last 24 hours of asks (8.2, state/ai-asks.jsonl)

    public struct AskRow: Equatable {
        public let askID, tokenID: String
        public let at: Double
        public let route: String?
        public let status: String
        public let inputTokens, outputTokens: Int?
        public let costUSD: Double?
        public let billed: Bool
        /// The ask tried more than one route (a switch, 6.3): `attempts` of the record names more than one.
        public let switched: Bool

        public init(askID: String, tokenID: String, at: Double, route: String?, status: String, inputTokens: Int?, outputTokens: Int?,
                    costUSD: Double?, billed: Bool, switched: Bool = false) {
            self.askID = askID; self.tokenID = tokenID; self.at = at; self.route = route; self.status = status
            self.inputTokens = inputTokens; self.outputTokens = outputTokens; self.costUSD = costUSD; self.billed = billed; self.switched = switched
        }
    }

    /// The asks that started in the last 24 hours, newest first, joined by `ask_id` from the record's `started` and
    /// `finished` lines. Never the text (the record holds none) and never the client's request id or the hash. A line
    /// that does not parse (a half-written last line) is skipped. An ask with no `finished` line shows as `unfinished`
    /// with the route of its last `call` line (a running ask and a crashed one are not told apart here).
    public static func askRows(jsonl: String, now: Double, limit: Int = 200) -> [AskRow] {
        var started: [String: (token: String, at: Double)] = [:]
        var order: [String] = []
        var finished: [String: [String: Any]] = [:]
        var lastCall: [String: String] = [:]
        for line in jsonl.split(separator: "\n") {
            guard let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any],
                  let id = o["ask_id"] as? String, !id.isEmpty else { continue }
            switch o["event"] as? String {
            case "started":
                guard let at = AppsRoutes.num(o["at"]) else { continue }
                if started[id] == nil { order.append(id) }
                started[id] = ((o["token"] as? String) ?? "", at)
            case "call": if let r = o["route"] as? String { lastCall[id] = r }
            case "finished": finished[id] = o
            default: break
            }
        }
        let since = now - asksWindowSeconds
        let rows: [AskRow] = order.compactMap { id in
            guard let s = started[id], s.at >= since, s.at <= now + 300 else { return nil }
            guard let f = finished[id] else {
                return AskRow(askID: id, tokenID: s.token, at: s.at, route: lastCall[id], status: "unfinished",
                              inputTokens: nil, outputTokens: nil, costUSD: nil, billed: false, switched: false)
            }
            let u = f["usage"] as? [String: Any]
            func int(_ k: String) -> Int? { AppsRoutes.num(u?[k]).map { Int($0) } }
            return AskRow(askID: id, tokenID: s.token, at: s.at, route: f["route"] as? String,
                          status: (f["status"] as? String) ?? "unknown", inputTokens: int("input_tokens"),
                          outputTokens: int("output_tokens"), costUSD: AppsRoutes.num(u?["cost_usd"]),
                          billed: AppsRoutes.isTrue(f["billed"]),
                          switched: Set(((f["attempts"] as? [[String: Any]]) ?? []).compactMap { $0["route"] as? String }).count > 1)
        }
        return Array(rows.sorted { $0.at > $1.at }.prefix(limit))
    }
}
