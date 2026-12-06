import Foundation

/// PB-15 A2 (spec docs/specs/PB-15-call-analysis-presets.md, 4.1): a run's state and overall score, computed by the app
/// from the per-criterion levels and the preset's weights, never read from the model. The same rule as
/// spikes/m0/livetips_m0/call_analysis.py (run_score); both run the table Fixtures/call_analysis_score_cases.json
/// (CoreChecks callAnalysisScorePB15, pytest test_call_analysis_pb15). Change the rule, both and the table together.
public enum CallAnalysis {
    /// `too_short`: under 3 minutes, or under 10 lines of the person's own speech.
    public static let minDurationS = 180.0
    public static let minOwnLines = 10
    /// `thin_evidence`: observed weight under this share of the applicable weight (Decision 16 (a), tuned by the A10
    /// replay). Kept as a fraction so the check stays in whole numbers: O x den < A x num.
    public static let thinNum = 1, thinDen = 2

    /// One criterion's level (4.1): judged 0, 1 or 2; `na` (out of the denominator); `not_observed` (0 points, the
    /// weight stays in the denominator).
    public enum Level: Equatable, Sendable {
        case zero, one, two, na, notObserved

        public var points: Int? {
            switch self { case .zero: return 0; case .one: return 1; case .two: return 2; case .na, .notObserved: return nil }
        }

        /// From a JSON value: the whole numbers 0, 1, 2 or the strings "na" and "not_observed". Anything else (a
        /// boolean, a decimal, a numeric string, null) is `not_observed`, so a stray value never raises a score.
        public init(json v: Any?) {
            if let s = v as? String { self = s == "na" ? .na : .notObserved; return }
            switch CallAnalysis.wholeNumber(v) { case 0: self = .zero; case 1: self = .one; case 2: self = .two; default: self = .notObserved }
        }
    }

    /// A JSON whole number, not a boolean or a decimal (JSONSerialization bridges both to Int otherwise), like
    /// Python's `type(x) is int`.
    static func wholeNumber(_ v: Any?) -> Int? {
        guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
              !["d", "f"].contains(String(cString: n.objCType)) else { return nil }
        return n.intValue
    }

    public enum State: String, Equatable, Sendable {
        case tooShort = "too_short", noApplicable = "no_applicable", thinEvidence = "thin_evidence", scored
    }

    public struct RunScore: Equatable, Sendable {
        public var state: State
        /// A whole percent, only when `scored`.
        public var score: Int?
        /// A: weights of the criteria that are not `na`. O: weights at 0, 1 or 2. P: level x weight over those.
        public var applicable: Int, observed: Int, points: Int
    }

    /// A weight 0 (a hard flag, section 8) is never scored. Order: too_short, no_applicable, thin_evidence, scored.
    public static func runScore(_ rows: [(weight: Int, level: Level)], durationS: Double, ownLines: Int) -> RunScore {
        var a = 0, o = 0, p = 0
        for r in rows where r.weight > 0 {
            if r.level != .na { a += r.weight }
            if let lv = r.level.points { o += r.weight; p += lv * r.weight }
        }
        let state: State
        if durationS < minDurationS || ownLines < minOwnLines { state = .tooShort }
        else if a == 0 { state = .noApplicable }
        else if o * thinDen < a * thinNum { state = .thinEvidence }
        else { state = .scored }
        // round(100 x P / (2 x A)) half up, in whole numbers so Swift and Python agree on .5
        let score = state == .scored ? (100 * p + a) / (2 * a) : nil
        return RunScore(state: state, score: score, applicable: a, observed: o, points: p)
    }

    /// The same from JSON criteria `[{weight, level, ...}]` (other fields ignored; a weight that is not a whole number
    /// is 0, never scored).
    public static func runScore(criteria: [[String: Any]], durationS: Double, ownLines: Int) -> RunScore {
        runScore(criteria.map { (weight: wholeNumber($0["weight"]) ?? 0, level: Level(json: $0["level"])) }, durationS: durationS, ownLines: ownLines)
    }
}
