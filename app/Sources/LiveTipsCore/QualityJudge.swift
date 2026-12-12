import Foundation

/// PB-92 (CQ3 of docs/specs/PB-90-cq1-call-quality.md, sections 6 and 7): the app's part of the selective judge v2.
/// The app checks the rules only it can see (the Privacy switches, the saved After the call route, economy mode, the
/// provider's spend) and passes the first failing one to livetips_m0.quality_judge, which checks the call's own rules,
/// the cap slots and the budget in the order of rules/quality.yaml and records the skip reason. Pure, for CoreChecks.
public enum QualityJudge {
    /// The judge's exit code when a call started during the run: it goes back to the queue once (quality_judge.REQUEUE_EXIT).
    public static let requeueExit: Int32 = 75
    /// The after-call jobs (notes, follow-up, Notion tasks at 40 s) go first.
    public static let delayAfterCall = 60.0

    /// What the app knows about the saved After the call route (AppConfig.ai.after, never AIRoute.effective).
    public struct Route: Equatable {
        public var route: String
        public var available: Bool       // a key or the tool is there (AIRoute.available)
        public var due: Bool             // not out, or its reset time passed (AIRoute.due)
        public var rejected: Bool        // PB-97: its key was rejected (401 or 403)
        public var nearLimit: Bool       // a metered provider at its alert share or limit (ProviderLimits.level != ok)
        public init(route: String, available: Bool, due: Bool, rejected: Bool, nearLimit: Bool) {
            self.route = route; self.available = available; self.due = due; self.rejected = rejected; self.nearLimit = nearLimit
        }
    }

    /// The first failing app rule (spec section 6: 1, 2, 12 to 15) or "" when they all pass. The judge puts the call's
    /// own rules (3 to 11) between `off`/`analytics_off` and the rest.
    public static func appWhy(shareQuality: Bool, analytics: Bool, route r: Route, economy: Bool) -> String {
        if !shareQuality { return "off" }
        if !analytics { return "analytics_off" }
        if r.route == "local" { return "local_route" }
        if r.route.isEmpty || !r.available || !r.due || r.rejected { return "no_route" }
        if economy { return "economy" }
        if ["api", "openai", "gemini"].contains(r.route) && r.nearLimit { return "near_limit" }
        return ""
    }

    /// Help improve Pacenote is really on (the switch and the local usage log under it). The organization's analytics
    /// switch does not start the judge on a member's own AI route (spec Q1).
    public static func analyticsOn(shareUsage: Bool, usageLog: Bool) -> Bool { shareUsage && usageLog }

    /// The judge's environment pinned to the saved route (spec section 7): one route, no automatic switch, no fallback
    /// chain, never the model on this Mac or Gemini as plan B; the saved OpenAI or Gemini model of After the call.
    /// `base` is AIRoute.env (keys, the shared state, the tools), whose route values are replaced here.
    public static func pinEnv(_ base: [String: String], route: String, openaiModel: String, geminiModel: String) -> [String: String] {
        var env = base
        env["LT_AI_JOB"] = "after"
        env["LT_AI_STAGE"] = "judge"
        env["LT_AI_ROUTE"] = route
        env["LT_AI_AUTO"] = "0"
        env["LT_AI_CHAIN"] = "[\"\(route)\"]"
        env["LT_LOCAL_FALLBACK"] = "0"
        env["LT_GEMINI_FALLBACK"] = "0"
        env["LT_OPENAI_MODEL"] = openaiModel
        env["LT_GEMINI_MODEL"] = geminiModel
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env
    }

    /// One call waiting for the judge.
    public struct Pending: Equatable {
        public var file: String
        public var ended: Date
        public var facts: [String]       // --minutes, --brief, --type, --call-type, --role as call_ended knew them
        public var stops = 0
        /// A reason the app already knows for this call: "no_route" for a project with the AI off, so the judge only
        /// writes the skip (no keys, no request) and the call still gets a final state for CQ4.
        public var why = ""
        public init(file: String, ended: Date, facts: [String], why: String = "") {
            self.file = file; self.ended = ended; self.facts = facts; self.why = why
        }
    }

    /// The reason passed to the judge: the Privacy switches (rules 1 and 2) first, then the call's own reason, then
    /// the route rules. A queued call older than expire_hours is closed by the judge itself (`--ended`, why expired).
    public static func jobWhy(_ app: String, _ p: Pending) -> String {
        ["off", "analytics_off"].contains(app) || p.why.isEmpty ? app : p.why
    }

    /// The calls a quit app left without a final quality state (`quality_judge --leftover` prints a list of md and
    /// ended, with minutes, type and brief when CQ2 kept them), to queue again at launch with those facts. Rows with no
    /// file or no readable end time are left out. `aiOffRoots`: the roots of projects with the AI off, whose calls
    /// only get the skip (no_route), as at the end of the call.
    public static func leftovers(_ data: Data, aiOffRoots: [String] = []) -> [Pending] {
        guard let rows = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else { return [] }
        let iso = ISO8601DateFormatter()
        return rows.compactMap { r in
            guard let f = r["md"] as? String, !f.isEmpty, let e = (r["ended"] as? String).flatMap(iso.date) else { return nil }
            var facts: [String] = []
            if let m = r["minutes"] as? Int, !Analytics.isBool(r["minutes"] as Any) { facts += ["--minutes", String(m)] }
            for k in ["brief", "type"] { if let v = r[k] as? String, !v.isEmpty { facts += ["--" + k, v] } }
            let off = aiOffRoots.contains { !$0.isEmpty && f.hasPrefix(($0 as NSString).appendingPathComponent("live") + "/") }
            return Pending(file: f, ended: e, facts: facts, why: off ? "no_route" : "")
        }
    }

    /// The judge's arguments for one call. PB-257: `owner` (the hidden defaults key `ownerKey`) gives every call over
    /// 5 minutes the judge, and a capped call waits for the night (rules/quality.yaml > owner).
    public static func args(_ p: Pending, appWhy: String, meLabel: String, stateDir: String, owner: Bool = false) -> [String] {
        ["-m", "livetips_m0.quality_judge", "--md", p.file, "--me-label", meLabel, "--app-why", appWhy,
         "--ended", ISO8601DateFormatter().string(from: p.ended), "--state-dir", stateDir] + (owner ? ["--owner"] : []) + p.facts
    }

    /// PB-257: the hidden defaults key of the owner's Mac (no UI): `defaults write <app id> qualityEveryCall -bool YES`.
    public static let ownerKey = "qualityEveryCall"
    /// PB-257: rules/quality.yaml > owner > night > start_hour; the judge itself checks the window again.
    public static let nightStartHour = 1

    /// PB-257: when the night pass reads the queue again: the next `hour`:05 local time after `now`.
    public static func nextNight(after now: Date, hour: Int = nightStartHour, calendar: Calendar = .current) -> Date {
        let at = DateComponents(hour: hour, minute: 5, second: 0)
        return calendar.nextDate(after: now, matching: at, matchingPolicy: .nextTime) ?? now.addingTimeInterval(86_400)
    }

    /// After a run ended: put it back in the queue (a call started during it, the first time only).
    public static func requeue(_ p: Pending, status: Int32) -> Pending? {
        guard status == requeueExit, p.stops < 1 else { return nil }
        var n = p
        n.stops += 1
        return n
    }
}
