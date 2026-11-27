import Foundation

/// PB-132 (owner 26.11): an AI with no credit or quota left. The key is valid (so it is not a rejected key, PB-97) and
/// the AI is not just slow or offline (a passing error): every real request fails until the PM tops up or the quota
/// resets. state/ai-routes.json says so as `"down": true` with `"reason": "credit"` (an API: no credit, a billing
/// error), `"quota"` (fix round 8: a Gemini quota used up, shown as "quota reached") or `"limit"` (an account: the
/// plan's usage limit). All mean the same for the PM: this AI cannot make the notes or the tips now. Same rules as
/// livetips_m0.routing.out_reason. Pure, for CoreChecks.
public enum AICredit {
    /// The out reasons that mean no credit or quota.
    public static let reasons: Set<String> = ["credit", "quota", "limit"]

    /// The AI is out for credit or quota. Keyed on the state, not on whether its next check is due: the warning must
    /// not vanish every 15 minutes while the credit is still gone (only a passed check or request clears it). An
    /// account limit with a reset time that has passed (`now`) is not out any more, as the status icon shows it.
    public static func isOut(_ s: AIOut.State?, now: Double? = nil) -> Bool {
        guard let s, s.down, reasons.contains(s.reason) else { return false }
        if let u = s.until, let n = now, n >= u { return false }
        return true
    }

    /// The page where the PM adds credit or sees the quota, per route. Fix round 8: the Claude API, OpenAI and Gemini
    /// links were verified by the orchestrator on 26.11 with web access (the Gemini one is also the page Google's own
    /// error body names: "go to AI Studio at https://ai.studio/projects"). The Claude account page is the one the installed Claude Code CLI links in its usage limit message, the ChatGPT one
    /// the page Codex names in its limit message (CoreChecks codexMsg).
    public static let billingURLs: [String: String] = [
        "api": "https://console.anthropic.com/settings/billing",
        "code": "https://claude.ai/settings/usage",
        "openai": "https://platform.openai.com/settings/organization/billing/overview",
        "codex": "https://chatgpt.com/settings/usage",
        "gemini": "https://ai.studio/projects",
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
    /// switching is off) that is not out for credit, not a rejected key and (fix round 8) not past its monthly spending
    /// limit (`capped`, AIStatus.cappedRoutes): the engine skips a capped AI, so the warning must not name it.
    public static func warnings(chosen: [String: String], chain: [AIChain.Entry], connected: Set<String>, auto: Bool,
                                out: [String: AIOut.State], rejected: Set<String>, capped: Set<String> = [],
                                now: Double? = nil) -> [Warning] {
        warnedJobs.compactMap { job in
            guard let r = chosen[job], isOut(out[r], now: now) else { return nil }
            let order = AIChain.order(job: job, chosen: r, chain: chain, connected: connected, auto: auto)
            let ok = order.dropFirst().filter { !isOut(out[$0], now: now) && !rejected.contains($0) && !capped.contains($0)
                && !(out[$0]?.down == true && out[$0]?.reason == "auth") }
            // fix round 1: an AI that answers comes first; one down for a passing error (offline, a timeout) only when
            // no other is left, as the chain still tries it
            return Warning(job: job, route: r, fallback: ok.first { out[$0]?.down != true } ?? ok.first)
        }
    }

    /// The cheap check (a one-word request through the engine, `routing ping --precheck`) runs at most once per 30
    /// minutes per route that got an answer and is working (keepChecked): at launch, when Get ready opens, when a preparation starts or is queued and when a call starts. Fix round 5: on an OpenAI or Gemini key it asks the model of each job that uses it (checkJobs).
    public static let checkEvery: Double = 1800

    /// Fix round 7 (review, 55): an AI that is out for credit or quota now (`out`, AICredit.isOut on the state) is
    /// always due, even when its last check passed less than 30 minutes ago: a real request (a switch during a call, a
    /// failed preparation) can mark it out after that check, and a top-up must be seen at the next trigger.
    public static func checkDue(last: Double?, now: Double, out: Bool = false) -> Bool {
        guard let l = last, !out else { return true }
        return now - l >= checkEvery || now < l
    }

    /// `routing ping --precheck` exits with this when the AI gave no answer (offline, a timeout, a rate limit).
    public static let precheckNoAnswer: Int32 = 3

    /// Fix round 2: the time a check is kept as done, from the exit status of `routing ping --precheck`. A check that
    /// got no answer (or did not run) learned nothing, so it is not kept and the next trigger checks again; an offline
    /// launch no longer waits 30 minutes. Fix round 4: an AI still out after the check (no credit or quota, a plan
    /// limit) is not kept either, so a top-up is seen at the next trigger (Get ready, a call start), not 30 minutes later.
    public static func keepChecked(status: Int32?, out: Bool, at: Double) -> Double? {
        status == 0 && !out ? at : nil
    }

    /// Fix round 3: the phrases of an account's plan limit (the recorded Claude Code texts "usage limit reached",
    /// "You've hit your limit", "5-hour limit reached", "Your limit will reset", plus the weekly limit; Codex's "usage
    /// limit reached"). Same list as livetips_m0.routing.PLAN_LIMIT_WORDS.
    /// Fix round 4: "session limit" and "out of usage" are texts of the installed Claude Code CLI 2.1.331.
    public static let planLimitWords = ["usage limit", "hit your limit", "limit will reset", "5-hour limit", "weekly limit",
                                        "session limit", "out of usage"]

    /// Fix round 5: Codex's (ChatGPT account) limit phrases, its own list as in livetips_m0.routing (OUT_REASONS, the
    /// "codex" "limit" row, CODEX_LIMIT_WORDS): Claude's plan-limit phrases never apply to Codex.
    public static let codexLimitWords = ["usage limit", "hit your limit", "purchase more credits"]

    /// Why an AI is out (worth switching), from an error text; nil for a passing error. The rules of
    /// livetips_m0.routing.out_reason for no credit, a plan limit and a bad key (fix round 2: here in LiveTipsCore so
    /// CoreChecks test them; fix round 5: both are run on spikes/m0/tests/fixtures/out_reason_cases_pb132.json).
    /// Narrower than Python on purpose, as before PB-132: the app also passes the last 1500 characters of a preparation log here (PrepRunner), so
    /// the broad words "insufficient", "login", "not installed" and "no api key" and the reasons "missing" and "no_key"
    /// are left out, and a few sign-in words differ.
    public static func outReason(_ r: String, _ text: String) -> String? {
        let e = text.lowercased()
        // fix round 6 (review, 65): Anthropic's error type "billing_error", not the bare word "billing" (a "billing
        // address" in a preparation log), as in Python
        // fix round 8: Anthropic's verified phrase "credit balance is too low" (a 400 without it is a request error)
        if e.contains("credit balance is too low") || e.contains("billing_error") || e.contains("out of credits") { return "credit" }
        // 0.9.3: Gemini: 401 and 403 a bad key or no permission, 402 the prepaid credit is gone, failed_precondition
        // billing is off; a plain 429 (rate_limit_exceeded) passes.
        if r == "gemini" {
            if e.contains("http 401") || e.contains("http 403") { return "auth" }
            // PB-132: the markers of gemini_provider.error_codes. No credit: "credit-depleted" (Google's "Your prepayment
            // credits are depleted", 429 or 402). Fix round 8: a used-up quota is its own reason, "quota" ("quota
            // reached"): "daily-quota", "zero-quota" ("limit: 0", Gemini CLI 0.58.0's rule) and "quota-reached"
            // ("exceeded your current quota" without a per-minute violation). Not "quota_exceeded": Google's reason
            // RESOURCE_QUOTA_EXCEEDED, a per-minute rate limit too, contains it (fix round 1).
            if e.contains("http 402") || e.contains("failed_precondition") || e.contains("credit-depleted") { return "credit" }
            return e.contains("daily-quota") || e.contains("zero-quota") || e.contains("quota-reached") ? "quota" : nil
        }
        // 0.9.3: 401 and 403 a bad key, insufficient_quota no credit (fix round 8: the error type, passed on by
        // openai_provider.api_error whatever the code: credit_balance_exhausted, organization_usage_limit_exceeded)
        if r == "openai" {
            if e.contains("http 401") || e.contains("http 403") { return "auth" }
            return e.contains("insufficient_quota") ? "credit" : nil
        }
        if r == "api" { return e.contains("invalid api key") || e.contains("x-api-key") || e.contains("authentication_error") ? "auth" : nil }
        // fix round 5 (review, 50): Codex by its own limit phrases only, as in Python; its sign-in words as before
        if r == "codex" {
            if codexLimitWords.contains(where: { e.contains($0) }) { return "limit" }
            return e.contains("/login") || e.contains("not logged in") || e.contains("oauth") || e.contains("authenticate") ? "auth" : nil
        }
        // fix round 3: an account's plan limit only by its own phrases; a rate, context, output, file size or max turns
        // limit is a passing error
        if planLimitWords.contains(where: { e.contains($0) }) { return "limit" }
        if e.contains("/login") || e.contains("not logged in") || e.contains("oauth") || e.contains("authenticate") { return "auth" }
        return nil
    }

    /// The routes to check: the AIs the preparation, the tips and the notes use, once each, connected, not a rejected
    /// key, never the model on this Mac (it has no credit). An account (Claude, ChatGPT) gets the same one-word request:
    /// its usage report alone does not write the out state the warnings read.
    /// Fix round 8 (review): also a backup of a job (`orders`, each job's AIChain.order) that is out for credit or quota
    /// now (`outNow`): no job uses it, so it was never checked again and its red row and the warning's "no AI can take
    /// over" stayed after a top-up until Check now. A backup that is not out gets no request.
    public static func checkRoutes(chosen: [String: String], connected: Set<String>, rejected: Set<String>,
                                   orders: [String: [String]] = [:], outNow: Set<String> = []) -> [String] {
        var out: [String] = []
        let backups = ["prep", "tips", "after"].flatMap { orders[$0] ?? [] }.filter { outNow.contains($0) }
        for r in ["prep", "tips", "after"].compactMap({ chosen[$0] }) + backups {
            guard r != "local", connected.contains(r), !rejected.contains(r), !out.contains(r) else { continue }
            out.append(r)
        }
        return out
    }

    /// Fix round 5: the jobs that use `route`, in check order; the check asks each one's model on an OpenAI or Gemini
    /// key (`routing ping --precheck --job <job>=<model>`, livetips_m0.routing.precheck_models).
    /// Fix round 6 (review, 50): also the jobs that have the route as a backup (`orders`: each job's AIChain.order), so
    /// a daily quota on the model a backup would run is seen too. No new route is checked, only more models of one.
    public static func checkJobs(route: String, chosen: [String: String], orders: [String: [String]] = [:]) -> [String] {
        ["prep", "tips", "after"].filter { chosen[$0] == route || (orders[$0] ?? []).contains(route) }
    }
}
