import Foundation

/// PB-162 T15 (docs/specs/PB-162-ai-routes-v1.md 4.1, 8.2): when the Mac keeps its link to the server for asks, and
/// the pipe contract of the core's link process (`python -m livetips_m0.apps_link serve`, spikes/m0/livetips_m0/apps_link.py).
///
/// One outbound WebSocket to the server's `/v1/ai/executor` while the person is signed in, the computer is awake and
/// "Let apps use my AI routes" is on; no inbound port. Anything else stops it, within `stopWithinSeconds`. Pure logic: the supervisor that starts the
/// process, answers its needs from the Keychain (T14) and the Apps settings (T16) uses these.
public enum AppsLink {
    /// 8.2: switching off (or signing out, or sleep) closes the connection within 5 s.
    public static let stopWithinSeconds: Double = 5

    public struct Conditions: Equatable {
        public var signedIn: Bool
        public var switchOn: Bool
        public var awake: Bool
        /// The executor has its id and keys (T14); without them nothing could be opened.
        public var executorReady: Bool

        public init(signedIn: Bool, switchOn: Bool = false, awake: Bool, executorReady: Bool) {
            self.signedIn = signedIn
            self.switchOn = switchOn
            self.awake = awake
            self.executorReady = executorReady
        }
    }

    public enum Action: Equatable { case start, stop, stay }

    public static func shouldRun(_ c: Conditions) -> Bool {
        c.signedIn && c.switchOn && c.awake && c.executorReady
    }

    /// What the supervisor does now: start the link when it should run and does not, stop it when it runs and should not.
    public static func action(running: Bool, _ c: Conditions) -> Action {
        let want = shouldRun(c)
        if want && !running { return .start }
        if !want && running { return .stop }
        return .stay
    }

    /// The first stdin line of the link process. Ids, paths and the version only: never a key or a token.
    public static func startLine(serverURL: String, executorID: String, stateDir: String, appVersion: String,
                                 timeZone: String) -> [String: Any] {
        ["server_url": serverURL, "executor_id": executorID, "state_dir": stateDir, "platform": "macos",
         "app_version": appVersion, "tz": timeZone]
    }

    /// The stdin line that stops the link (closing stdin does the same).
    public static let stopLine: [String: Any] = ["stop": true]

    /// One stdout line of the link process.
    public enum Line: Equatable {
        case needAccess(stale: Bool)
        case needKeys
        case needRequestKey(tokenID: String)
        case needToken(tokenID: String)
        case needPlanSwitches
        case needAI
        case needSecret(name: String)
        case up
        case down(retryIn: Double)
        /// The server revoked this app token: the supervisor deletes its request key from the Keychain (T14).
        case revoked(tokenID: String)
        /// The link ended. `why` is set when the server ended it: `consent_revoked` (the switch is off there) or
        /// `replaced` (a newer socket of this executor); the supervisor does not restart it on its own then.
        case stopped(why: String?)
    }

    public static func parse(_ text: String) -> Line? {
        guard let o = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] else { return nil }
        if let need = o["need"] as? String {
            func id(_ k: String) -> String? { (o[k] as? String).flatMap { $0.isEmpty ? nil : $0 } }
            switch need {
            case "access": return .needAccess(stale: (o["stale"] as? Bool) ?? false)
            case "keys": return .needKeys
            case "request_key": return id("token_id").map { .needRequestKey(tokenID: $0) }
            case "token": return id("token_id").map { .needToken(tokenID: $0) }
            case "plan_switches": return .needPlanSwitches
            case "ai": return .needAI
            case "secret": return id("name").map { .needSecret(name: $0) }
            default: return nil
            }
        }
        switch o["event"] as? String {
        case "up": return .up
        case "down": return .down(retryIn: (o["retry_in"] as? Double) ?? Double((o["retry_in"] as? Int) ?? 0))
        case "revoked": return (o["token_id"] as? String).flatMap { $0.isEmpty ? nil : Line.revoked(tokenID: $0) }
        case "stopped": return .stopped(why: (o["why"] as? String).flatMap { $0.isEmpty ? nil : $0 })
        default: return nil
        }
    }
}
