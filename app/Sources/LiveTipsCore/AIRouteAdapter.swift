import Foundation
import PacenoteCallsCore

/// PB-145 stage 2: Pacenote's AI routing as the adapter of the calls package's AI routes (PacenoteCalls
/// `CallAIRoutePlan`, `CallAIRouteReport`). Pacenote keeps its own order (AIChain: the chosen AI first, the PM's
/// chain, the model on this Mac last), passed as `.pacenote(order:)`, so nothing changes for its users; a host app
/// uses the package's order (model on this Mac, signed-in account, API key). Pure, for CoreChecks.
public enum AIRouteAdapter {
    /// The package kind of one of Pacenote's routes: the model on this Mac, the Claude and ChatGPT accounts (signed in
    /// through the app, PB-98), the API keys. Any other id is treated as a key.
    public static func kind(_ id: String) -> CallAIRoute.Kind {
        switch id {
        case "local": return .localModel
        case "code", "codex": return .signedInAccount
        default: return .apiKey
        }
    }

    public static func route(_ id: String) -> CallAIRoute { CallAIRoute(id: id, kind: kind(id)) }

    public static func job(_ name: String) -> CallAIJob { CallAIJob(name, runsLocally: AIChain.allowed("local", job: name)) }

    /// The order a job tries its AIs, through the package with Pacenote's own order (AIChain.order, unchanged).
    public static func order(job: String, chosen: String, chain: [AIChain.Entry], connected: Set<String>, auto: Bool) -> [String] {
        let own = AIChain.order(job: job, chosen: chosen, chain: chain, connected: connected, auto: auto).map(route)
        return CallAIRoutePlan.order(job: self.job(job), available: connected.sorted().map(route), origin: .pacenote(order: own)).map(\.id)
    }

    /// The route report of one job run: the chosen AI, and the one the job switched to when it did (the last switch
    /// the engine wrote, AIRoute.switchedTo). `ok` is whether the job ended well.
    public static func report(job: String, chosen: String, switchedTo: String?, ok: Bool) -> CallAIRouteReport {
        let outcome: CallAIRouteReport.Outcome = ok ? .answered : .failed("error")
        guard let to = switchedTo, to != chosen else {
            return CallAIRouteReport(job: job, attempts: [.init(route: route(chosen), outcome: outcome)])
        }
        return CallAIRouteReport(job: job, attempts: [.init(route: route(chosen), outcome: .failed("switched")),
                                                      .init(route: route(to), outcome: outcome)])
    }
}
