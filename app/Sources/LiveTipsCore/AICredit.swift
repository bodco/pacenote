import Foundation

/// PB-132 (owner 26.11): an AI with no credit or quota left. The key is valid (so it is not a rejected key, PB-97) and
/// the AI is not just slow or offline (a passing error): every real request fails until the PM tops up or the quota
/// resets. state/ai-routes.json says so as `"down": true` with `"reason": "credit"` (an API: no credit, a billing
/// error, a daily quota) or `"limit"` (an account: the plan's usage limit). Both mean the same for the PM: this AI
/// cannot make the notes or the tips now. Same rules as livetips_m0.routing.out_reason. Pure, for CoreChecks.
public enum AICredit {
    /// The out reasons that mean no credit or quota.
    public static let reasons: Set<String> = ["credit", "limit"]

    /// The AI is out for credit or quota. Keyed on the state, not on whether its next check is due: the warning must
    /// not vanish every 15 minutes while the credit is still gone (only a passed check or request clears it). An
    /// account limit with a reset time that has passed (`now`) is not out any more, as the status icon shows it.
    public static func isOut(_ s: AIOut.State?, now: Double? = nil) -> Bool {
        guard let s, s.down, reasons.contains(s.reason) else { return false }
        if let u = s.until, let n = now, n >= u { return false }
        return true
    }

    /// The page where the PM adds credit or sees the quota, per route. UNVERIFIED against the providers' docs in the
    /// PB-132 step (no web access there); the ChatGPT one is the page Codex itself names in its limit message
    /// (CoreChecks codexMsg). Check every URL before merge.
    public static let billingURLs: [String: String] = [
        "api": "https://console.anthropic.com/settings/billing",
        "code": "https://claude.ai/settings/usage",
        "openai": "https://platform.openai.com/settings/organization/billing/overview",
        "codex": "https://chatgpt.com/settings/usage",
        "gemini": "https://aistudio.google.com/billing",
    ]

    public static func billingURL(_ route: String) -> URL? { billingURLs[route].flatMap(URL.init(string:)) }

    /// The routes out for credit or quota, in `order`.
    public static func outRoutes(_ out: [String: AIOut.State], order: [String], now: Double? = nil) -> [String] {
        order.filter { isOut(out[$0], now: now) }
    }

    /// A warning before a call: the AI of `job` has no credit or quota; `fallback` takes over, or nil when none can
    /// (then the notes, or the tips, will not be made).
    public struct Warning: Equatable, Sendable {
        public var job: String
        public var route: String
        public var fallback: String?
        public init(job: String, route: String, fallback: String?) { self.job = job; self.route = route; self.fallback = fallback }
    }

    /// The jobs the warning is for: the notes after the call and the tips during it.
    public static let warnedJobs = ["after", "tips"]

    /// One warning per job of `warnedJobs` whose chosen AI is out for credit or quota. The fallback is the next AI of
    /// the job's chain order (AIChain.order: connected, on, allowed for the job; the chosen one only when automatic
    /// switching is off) that is not out for credit and not a rejected key.
    public static func warnings(chosen: [String: String], chain: [AIChain.Entry], connected: Set<String>, auto: Bool,
                                out: [String: AIOut.State], rejected: Set<String>, now: Double? = nil) -> [Warning] {
        warnedJobs.compactMap { job in
            guard let r = chosen[job], isOut(out[r], now: now) else { return nil }
            let order = AIChain.order(job: job, chosen: r, chain: chain, connected: connected, auto: auto)
            let ok = order.dropFirst().filter { !isOut(out[$0], now: now) && !rejected.contains($0) && !(out[$0]?.down == true && out[$0]?.reason == "auth") }
            // fix round 1: an AI that answers comes first; one down for a passing error (offline, a timeout) only when
            // no other is left, as the chain still tries it
            return Warning(job: job, route: r, fallback: ok.first { out[$0]?.down != true } ?? ok.first)
        }
    }

    /// The cheap check (a one-word request through the engine, `routing ping --precheck`) runs at most once per 30
    /// minutes per route: at launch, when Get ready opens and when a call starts.
    public static let checkEvery: Double = 1800

    public static func checkDue(last: Double?, now: Double) -> Bool {
        guard let l = last else { return true }
        return now - l >= checkEvery || now < l
    }

    /// The routes to check: the AIs the preparation, the tips and the notes use, once each, connected, not a rejected
    /// key, never the model on this Mac (it has no credit). An account (Claude, ChatGPT) gets the same one-word request:
    /// its usage report alone does not write the out state the warnings read.
    public static func checkRoutes(chosen: [String: String], connected: Set<String>, rejected: Set<String>) -> [String] {
        var out: [String] = []
        for job in ["prep", "tips", "after"] {
            guard let r = chosen[job], r != "local", connected.contains(r), !rejected.contains(r), !out.contains(r) else { continue }
            out.append(r)
        }
        return out
    }
}
