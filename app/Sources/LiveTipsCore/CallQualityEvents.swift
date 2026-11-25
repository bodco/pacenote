import Foundation

/// PB-93 (CQ4, spec docs/specs/PB-90-cq1-call-quality.md 5 and 8): the analytics events of a call's quality file
/// (`<stem>.quality.json`, written by CQ2 and the judge of CQ3). One `call_quality` per live call once its state is
/// final, and one `tip_scored` per judged tip (20 at most). Only numbers and fixed codes leave the Mac: never the
/// judge's reason text, a tip's text, its uid or its time. The `sent` section marks what went, so a call is sent once.
public enum CallQualityEvents {
    public static let suffix = ".quality.json"
    public static let maxTips = 20
    static let judgedStates: Set<String> = ["done", "partial"]
    static let finalStates: Set<String> = ["done", "partial", "failed", "expired", "not_eligible"]

    /// The quality file of a call, next to its other sidecars (the same stem as `<stem>.brief.md`).
    public static func path(transcript: String) -> String { CallLayout.sidecar(of: transcript, suffix) }

    /// What to send, in order. Empty while the state is not final (queued or running), when it was sent already, or
    /// when the file is not a quality file. `personalOn` is Help improve Pacenote and `qualityOn` Rate tips on some
    /// calls: without both, `call_quality` carries only the local numbers and no `tip_scored` goes (an organization's
    /// analytics policy covers usage events, not the judge; spec 8.3).
    public static func events(_ q: [String: Any], personalOn: Bool, qualityOn: Bool) -> [(e: String, p: [String: Any])] {
        guard int(q["format_version"]) == 1, isFinal(q), !alreadySent(q) else { return [] }
        let withJudge = personalOn && qualityOn
        var out: [(e: String, p: [String: Any])] = [("call_quality", callQuality(q, personalOn: personalOn, qualityOn: qualityOn))]
        if withJudge && judged(q) { out += tipScored(q).map { ("tip_scored", $0) } }
        return out
    }

    /// A queued event (as the queue keeps it: `e`, `p`) that only Help improve Pacenote allows: a `tip_scored`, or a
    /// `call_quality` with the judge's numbers (`judged`). An organization's analytics policy does not cover the judge
    /// (spec 8.3), so these go when the personal switch is turned off, even for an organization that keeps analytics on.
    public static func needsPersonal(_ ev: [String: Any]) -> Bool {
        switch ev["e"] as? String {
        case "tip_scored": return true
        case "call_quality": return bool((ev["p"] as? [String: Any])?["judged"]) == true
        default: return false
        }
    }

    /// The switch went off while an organization keeps analytics on (D45): a sealed event stays only when it is signed
    /// in, belongs to an organization in `on` (its own, else the default organization) and is not a judge event.
    public static func keptWhenSwitchedOff(route: String, _ ev: [String: Any], on: Set<String>, defaultOrg: String?) -> Bool {
        guard route == "events", !needsPersonal(ev) else { return false }
        let o = (ev["o"] as? String)?.lowercased() ?? defaultOrg?.lowercased()
        return o.map { on.contains($0) } ?? false
    }

    /// Final: not eligible (the decision of CQ2), or the judge ended (done, partial, failed, expired).
    public static func isFinal(_ q: [String: Any]) -> Bool {
        if let j = q["judge"] as? [String: Any], let s = j["state"] as? String { return finalStates.contains(s) }
        if let e = q["eligibility"] as? [String: Any], let ok = bool(e["eligible"]) { return !ok }
        return false
    }

    public static func alreadySent(_ q: [String: Any]) -> Bool { ((q["sent"] as? [String: Any])?["call_quality"]) != nil }

    static func judged(_ q: [String: Any]) -> Bool {
        ((q["judge"] as? [String: Any])?["state"] as? String).map(judgedStates.contains) ?? false
    }

    /// The `why` code: judged or partial when the judge scored, failed or expired when it did not, else the skip reason.
    static func why(_ q: [String: Any]) -> String? {
        if let s = (q["judge"] as? [String: Any])?["state"] as? String {
            switch s {
            case "done": return "judged"
            case "partial", "failed", "expired": return s
            default: break
            }
        }
        return (q["eligibility"] as? [String: Any])?["why"] as? String
    }

    static func callQuality(_ q: [String: Any], personalOn: Bool, qualityOn: Bool) -> [String: Any] {
        let call = q["call"] as? [String: Any] ?? [:], local = q["local"] as? [String: Any] ?? [:]
        let isJudged = personalOn && qualityOn && judged(q)
        var p: [String: Any] = ["judged": isJudged]
        // a call judged while the switches were on, sent after one was turned off: no judge data, the switch as the why
        if judged(q) && !isJudged { p["why"] = personalOn ? "off" : "analytics_off" }
        else if let w = why(q) { p["why"] = w }
        if let t = call["type"] as? String { p["type"] = Analytics.callType(t) }
        if let b = call["brief"] as? String { p["brief"] = b }
        put(&p, "minutes", call["minutes"], max: 1440)
        for (k, src) in [("tips", "tips_shown"), ("late", "late"), ("retracted", "retracted"), ("rated", "rated"),
                         ("used", "used"), ("not_useful", "not_useful"), ("asks", "asks"), ("asks_open", "asks_open")] {
            put(&p, k, local[src], max: 100_000)
        }
        put(&p, "lag_p50", local["lag_p50_s"], max: 86_400)
        put(&p, "lag_p90", local["lag_p90_s"], max: 86_400)
        guard isJudged, let j = q["judge"] as? [String: Any] else { return p }
        let tips = (j["tips"] as? [[String: Any]] ?? []).filter(isScoredTip)
        put(&p, "scored", j["tips_judged"] ?? tips.count, max: 100_000)
        let s = j["summary"] as? [String: Any] ?? [:]
        if let u = num(s["useful_avg"]) { p["useful_avg"] = clamp(Int((u * 20).rounded()), 100) }
        for k in ["timely_pct", "correct_pct", "concrete_pct"] { put(&p, k, s[k], max: 100) }
        p["provider"] = Analytics.provider(route: j["route"] as? String)
        // codex names no model id the catalog takes (codex/default); a model outside the `model` type is not sent
        if let m = j["model"] as? String, Analytics.valid("call_quality", "model", "model", m, scr: nil) { p["model"] = m }
        put(&p, "judge_s", j["seconds"], max: 86_400)
        return p
    }

    static func isScoredTip(_ t: [String: Any]) -> Bool {
        ((t["kind"] as? String).map { (Analytics.catalog.enums["quality_tip_kind"] ?? []).contains($0) } ?? false) && int(t["useful"]) != nil
    }

    static func tipScored(_ q: [String: Any]) -> [[String: Any]] {
        guard let j = q["judge"] as? [String: Any] else { return [] }
        let call = q["call"] as? [String: Any] ?? [:]
        let provider = Analytics.provider(route: j["route"] as? String)
        return (j["tips"] as? [[String: Any]] ?? []).filter(isScoredTip).prefix(maxTips).map { t in
            var p: [String: Any] = ["kind": t["kind"] as? String ?? "", "provider": provider,
                                    "rated": (t["rated"] as? String) ?? "none"]
            if let ty = call["type"] as? String { p["type"] = Analytics.callType(ty) }
            if let b = call["brief"] as? String { p["brief"] = b }
            put(&p, "useful", t["useful"], max: 5)
            for k in ["timely", "concrete", "redundant"] { if let b = bool(t[k]) { p[k] = b } }
            if let c = t["correct"] as? String { p["correct"] = c }
            if let r = t["reason_code"] as? String { p["reason"] = r }   // the code only; `reason` (text) stays here
            put(&p, "lag", t["lag_s"], max: 86_400)
            return p
        }
    }

    /// The file with `sent` filled in (the other sections as they were).
    public static func markSent(_ q: [String: Any], tipScored: Int, now: Date) -> [String: Any] {
        var out = q
        out["sent"] = ["call_quality": ISO8601DateFormatter().string(from: now), "tip_scored": tipScored]
        return out
    }

    // MARK: values from JSON

    static func bool(_ v: Any?) -> Bool? { v.flatMap { Analytics.isBool($0) ? ($0 as? Bool) : nil } }
    static func num(_ v: Any?) -> Double? {
        guard let v, !Analytics.isBool(v), let n = v as? NSNumber else { return nil }
        return n.doubleValue
    }
    static func int(_ v: Any?) -> Int? { num(v).map { Int($0.rounded()) } }
    static func clamp(_ i: Int, _ hi: Int) -> Int { min(max(i, 0), hi) }
    static func put(_ p: inout [String: Any], _ k: String, _ v: Any?, max hi: Int) {
        if let i = int(v) { p[k] = clamp(i, hi) }
    }
}
