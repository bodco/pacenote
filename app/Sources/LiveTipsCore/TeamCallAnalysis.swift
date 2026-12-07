import Foundation

/// PB-15 A17 (spec docs/specs/PB-15-call-analysis-presets.md, 6.5 read gate, 7.2, 10.4, Decision 3 (a)): the call analysis
/// in the lead's Team tab, as pure data (CoreChecks callAnalysisVisibilityPB15, calls part). The view (TeamTab,
/// VolyaTeam) only looks the texts up and draws.
///
/// Who: a team lead or C-level of a team organization (`TeamCalls.managesSomeone`), while the organization's lead-view
/// policy in `/v1/me` is `scores` or `evidence`. An owner or admin by role, the policy `off`, or no block (an older server)
/// show nothing and send no request. A private call never shows its analysis.
/// The row: the server's list item may carry `call_analysis` {preset, state, score} (not served yet: the server's list has
/// no per-row score, see the server README); a scored part reads "Support 78%", another state "No score", none nothing.
/// The colleague's call page reads `GET /v1/calls/{id}/analysis` once (a served read is a "Who viewed my calls" line, so
/// never from the list): the score or the state and the criteria with their levels; the explanation, the quotes with
/// plain times (the lead has no transcript) and the better phrase only at `evidence` and only when the answer's `detail` is
/// `evidence`; "Scores only for this call" for a call read at `scores` under `evidence`. Never a summary, went well or
/// next time line, a name or a hard flag, also when an answer would hold one.
public enum TeamCallAnalysis {
    public typealias Text = CallAnalysisSection.Text
    public typealias Policy = CallAnalysisTeamType.Policy

    /// The level the Team tab shows the analysis at for this organization; nil: none at all.
    public static func level(_ o: PacenoteServer.Org?) -> Policy? {
        guard let o, TeamCalls.managesSomeone(o), let b = o.analysis, b.policy != .off else { return nil }
        return b.policy
    }

    // MARK: the row

    /// What a list item says of the call's shared analysis (numbers only).
    public struct Summary: Equatable, Sendable {
        public var preset: String, state: String
        public var score: Int?
        public init(preset: String, state: String, score: Int?) { self.preset = preset; self.state = state; self.score = score }
    }

    static let states: Set<String> = ["scored", "too_short", "thin_evidence", "no_applicable"]

    /// The list item's `call_analysis`, nil when it does not read: an unknown state, a score on a state without one, a
    /// score that is not a whole percent 0 to 100, a preset that is not a key.
    static func summary(_ v: Any?) -> Summary? {
        guard let o = v as? [String: Any], let p = o["preset"] as? String, CallAnalysisSync.isKey(p),
              let s = o["state"] as? String, states.contains(s) else { return nil }
        if s == "scored" {
            guard let n = CallAnalysis.wholeNumber(o["score"]), (0...100).contains(n) else { return nil }
            return Summary(preset: p, state: s, score: n)
        }
        guard o["score"] == nil || o["score"] is NSNull else { return nil }
        return Summary(preset: p, state: s, score: nil)
    }

    /// The chip of a row.
    public struct Chip: Equatable, Sendable {
        /// "preset.<key>" for a preset of the rules file, nil for a key it does not have (`preset` is shown).
        public var presetNameKey: String?
        public var preset: String
        public var score: Int?
        public init(presetNameKey: String?, preset: String, score: Int?) {
            self.presetNameKey = presetNameKey; self.preset = preset; self.score = score
        }
        /// "Support 78%", or "No score" for a part in another state. `name`: the standard's name in the interface language.
        public func text(name: String) -> Text {
            score.map { Text("teamtab.analysis.chip", ["preset": name, "n": "\($0)"]) } ?? Text("teamtab.analysis.no_score")
        }
    }

    public static func chip(_ i: TeamCalls.Item, level: Policy?, rules: CallAnalysisPresets.File) -> Chip? {
        guard let level, level != .off, !i.isPrivate, let s = i.analysis else { return nil }
        return Chip(presetNameKey: rules.preset(s.preset) == nil ? nil : "preset." + s.preset, preset: s.preset, score: s.score)
    }

    // MARK: the colleague's call page

    public static func path(org: String, call: String) -> String {
        "/v1/calls/" + call + "/analysis?" + TeamCalls.query([("org_id", org)])
    }

    /// The page asks for the analysis (and so writes a "Who viewed" line) only at `scores` or `evidence`, never for a
    /// private call.
    public static func fetches(level: Policy?, isPrivate: Bool) -> Bool {
        guard let level, level != .off else { return false }
        return !isPrivate
    }

    /// The page has an Analysis tab exactly when it may read one.
    public static func tab(level: Policy?, isPrivate: Bool) -> Bool { fetches(level: level, isPrivate: isPrivate) }

    /// An answer that means "nothing to show" with no error text: 404 (not served: none, off, private, not visible), 403
    /// (the plan), 405 (an older server), 410 (the call is gone).
    public static func quietMiss(_ status: Int) -> Bool { [403, 404, 405, 410].contains(status) }

    /// The analysis as the lead's page shows it.
    public struct Shown: Equatable, Sendable {
        public var preset = ""
        public var presetNameKey: String?
        /// The percent (`analysis.score`) or the state text of 4.1.
        public var headline: Text?
        public var score: Int?
        public var rows: [CallAnalysisSection.Row] = []
        /// The explanation, quotes and better phrase are shown (`evidence` and the call carries them).
        public var withEvidence = false
        /// `evidence` policy, but this call was read at `scores`.
        public var scoresOnly = false
        public var note: Text? { scoresOnly ? Text("teamtab.analysis.scores_only") : nil }
        public init() {}
    }

    public static func shown(_ d: Data, level: Policy?, isPrivate: Bool, rules: CallAnalysisPresets.File, lang: String,
                             methodNames: [String: String]) -> Shown? {
        guard fetches(level: level, isPrivate: isPrivate),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let preset = o["preset"] as? String, CallAnalysisSync.isKey(preset) else { return nil }
        let p = rules.preset(preset)
        // a hard flag is never synced (section 8); any flag key of the file is dropped, also one the answer would hold
        let flags = Set(rules.presets.flatMap(\.criteria).filter(\.isFlag).map(\.key))
        let text = level == .evidence && (o["detail"] as? String) == "evidence"
        var v = Shown()
        v.preset = preset
        v.presetNameKey = p == nil ? nil : "preset." + preset
        (v.headline, v.score) = CallAnalysisSection.headline(state: o["state"], score: o["score"])
        v.withEvidence = text
        v.scoresOnly = level == .evidence && !text
        var seen = Set<String>()
        for case let c as [String: Any] in (o["criteria"] as? [Any]) ?? [] {
            guard let key = c["criterion"] as? String, CallAnalysisSync.isKey(key), !flags.contains(key),
                  seen.insert(key).inserted else { continue }
            var r = CallAnalysisSection.Row()
            r.key = key
            r.name = CallAnalysisSection.name(key, preset: p, lang: lang, methodNames: methodNames)
            r.level = CallAnalysis.Level(json: c["level"])
            r.glyph = CallAnalysisSection.glyph(r.level)
            r.code = (c["code"] as? String) ?? ""
            if text {
                r.explanation = (c["explanation"] as? String) ?? ""
                r.evidence = Array(((c["evidence"] as? [Any]) ?? []).compactMap { e -> CallAnalysisSection.Quote? in
                    guard let e = e as? [String: Any], let q = e["quote"] as? String,
                          !q.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
                    let t = (e["t"] as? String).flatMap { CallAnalysisSync.isTime($0) ? $0 : nil } ?? ""
                    return CallAnalysisSection.Quote(quote: q, t: t)
                }.prefix(CallAnalysis.maxEvidence))
                r.better = r.level == .two || r.level == .na ? "" : ((c["better"] as? String) ?? "")
            }
            v.rows.append(r)
        }
        return v
    }

    /// The keys of 10.4 the calls part shows, plus the page's tab (en.json and uk.json together).
    public static let keys = ["teamtab.analysis.score", "teamtab.analysis.chip", "teamtab.analysis.no_score",
                              "teamtab.analysis.scores_only", "team.sec.analysis"]
}
