import Foundation
import PacenoteCallsCore

/// PB-15 A6 (spec docs/specs/PB-15-call-analysis-presets.md, 5.4, Decision 7 (b)): the route of the call analysis job.
/// The job is `call_analysis` (AIRouteAdapter.job) and follows the After the call AI and the user's switching order;
/// Pacenote's server is never a model route. The same rules for the automatic run after a call and every re-analysis,
/// in this order: the project's AI permission (`Project.apiAllowed`) first, so a project that keeps call text on this
/// Mac has every cloud route removed, including the ones switching would fall to; then the After the call AI and the
/// switching order over what is left; the model on this Mac only while `AIChain.allowed("local", job:)` is true. No
/// candidate left gives an explicit state and no request at all. Pure, for CoreChecks (callAnalysisRoutePB15).
public enum CallAnalysisRoute {
    public static let job = "call_analysis"

    /// What started the run. Both obey the same rules; the value is kept so the caller cannot skip the plan.
    public enum Trigger: String, Equatable, Sendable { case auto, rerun }

    public enum Plan: Equatable, Sendable {
        /// the AIs to try, in order
        case routes([String])
        /// no AI connected that the job may use: "Connect an AI to analyze this call."
        case noAI
        /// the project keeps call text on this Mac and no allowed local route is ready
        case localOnly

        /// The i18n key of the state shown on the call page (A8 adds the texts), nil when there are routes.
        public var stateKey: String? {
            switch self {
            case .routes: return nil
            case .noAI: return "analysis.no_ai"
            case .localOnly: return "analysis.local_only"
            }
        }
    }

    /// The routes of one run. `after`: the After the call AI (AppConfig.AIRoutes.route(job)); `connected`: the AIs that
    /// can run now; `apiAllowed`: the call's project permission, nil for a call without a project (allowed, as live
    /// tips); `localAllowed`: whether the model on this Mac may analyze (Decision 7 (b): not until the quality replay
    /// passes for a local model). With switching off only the After the call AI is a candidate.
    public static func plan(trigger: Trigger, after: String, chain: [AIChain.Entry], connected: Set<String>, auto: Bool,
                            apiAllowed: Bool?, localAllowed: Bool = AIChain.allowed("local", job: job)) -> Plan {
        let cloudOK = apiAllowed ?? true
        var order = [after]
        if auto {
            for e in AIChain.normalized(chain) where e.on && e.route != after && e.route != "local" { order.append(e.route) }
            if after != "local" && AIChain.normalized(chain).contains(where: { $0.route == "local" && $0.on }) { order.append("local") }
        }
        let out = order.filter { r in
            guard connected.contains(r), AIChain.defaultOrder.contains(r) else { return false }
            if AIRouteAdapter.kind(r) == .localModel { return localAllowed }
            return cloudOK
        }
        if !out.isEmpty { return .routes(out) }
        return cloudOK ? .noAI : .localOnly
    }

    /// Runs the plan: each route in turn until one answers (`attempt` is the caller's call of the AI). A state plan
    /// makes no request.
    public static func run(_ plan: Plan, attempt: (String) -> CallAIRouteReport.Outcome) -> CallAIRouteReport {
        guard case .routes(let ids) = plan else { return CallAIRouteReport(job: job) }
        return CallAIRouteReport.run(job: AIRouteAdapter.job(job), order: ids.map(AIRouteAdapter.route)) { attempt($0.id) }
    }
}
