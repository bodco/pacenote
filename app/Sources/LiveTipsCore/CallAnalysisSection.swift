import Foundation

/// PB-15 A8 (spec docs/specs/PB-15-call-analysis-presets.md, 10.1, 4.1, 4.3, 7.1, 7.3, section 8): the Analysis section
/// of the call page as pure data, so CoreChecks callAnalysisSectionPB15 checks what the page shows without a window.
/// Texts are i18n keys of app/Resources/i18n with their arguments (`Text`); the view (CallPage, LiveTips) only looks
/// them up and draws.
///
/// What the page shows of a stored run (A4 `<stem>.analysis.json`, the A3 result as validated): the standard's name,
/// its source, the percent or the state text of 4.1; one row per criterion in the stored order with its level glyph;
/// hard flags (section 8) only when raised, as a note and never as a scored row; what went well and what to say
/// differently next time. A stored value that does not read fails closed: no percent unless the state is `scored` and
/// the score a whole percent, an unknown level is "Not observed".
public enum CallAnalysisSection {
    /// An i18n key and its arguments.
    public struct Text: Equatable, Sendable {
        public var key: String, args: [String: String]
        public init(_ key: String, _ args: [String: String] = [:]) { self.key = key; self.args = args }
    }

    /// The level marks of 10.1: filled (2), half (1), empty in the neutral tone (0), a dashed circle (not observed),
    /// a gray dash (did not apply). No red, no ranking words.
    public enum Glyph: String, CaseIterable, Sendable {
        case met, partly, notMet = "not_met", notObserved = "not_observed", na
        /// What VoiceOver and the tooltip say.
        public var labelKey: String {
            switch self {
            case .notObserved: return "analysis.not_observed"
            case .na: return "analysis.na"
            default: return "analysis.level." + rawValue
            }
        }
    }

    public static func glyph(_ l: CallAnalysis.Level) -> Glyph {
        switch l {
        case .two: return .met
        case .one: return .partly
        case .zero: return .notMet
        case .notObserved: return .notObserved
        case .na: return .na
        }
    }

    /// One quote of the evidence and its line time ("HH:MM:SS"), a link to the transcript there.
    public struct Quote: Equatable, Sendable {
        public var quote: String, t: String
        public init(quote: String, t: String) { self.quote = quote; self.t = t }
        /// "In the call, 00:10:00"
        public var label: Text { Text("analysis.evidence", ["t": t]) }
    }

    public struct Row: Equatable, Sendable {
        public var key = "", name = ""
        public var level = CallAnalysis.Level.notObserved
        public var glyph = Glyph.notObserved
        /// "" | "no_evidence" | "na_not_allowed" (set by the validator).
        public var code = ""
        public var explanation = ""
        public var evidence: [Quote] = []
        /// "You could say": empty at level 2 and at "na".
        public var better = ""
        public init() {}
    }

    /// One stored run as the page shows it.
    public struct Shown: Equatable, Sendable {
        public var id = "", preset = ""
        /// "preset.<key>" for a preset of 10.2, nil for a key the rules file does not have (the key is shown).
        public var presetNameKey: String?
        public var source: Text?
        /// The percent (`analysis.score`) or the state text of 4.1; nil when the stored state does not read.
        public var headline: Text?
        public var score: Int?
        public var summary = ""
        public var rows: [Row] = []
        /// Hard flags raised in the call (section 8): shown to the person only, as a note.
        public var flags: [Row] = []
        public var wentWell: [Row] = [], nextTime: [Row] = []
        public init() {}
    }

    /// `methodNames`: the Sales method's criterion names by their run key ("method.<method>.<key>"), in the interface
    /// language; a key with no name anywhere is shown readable ("some_new_thing" -> "Some new thing").
    public static func shown(_ s: CallAnalysisRuns.Stored, rules: CallAnalysisPresets.File, lang: String,
                             methodNames: [String: String]) -> Shown {
        let preset = rules.preset(s.preset)
        let flags = Set((preset?.criteria ?? []).filter(\.isFlag).map(\.key))
        var v = Shown()
        v.id = s.id; v.preset = s.preset
        v.presetNameKey = preset == nil ? nil : "preset." + s.preset
        v.source = sourceText(s.source)
        (v.headline, v.score) = headline(state: s.result["state"], score: s.result["score"])
        v.summary = (s.result["summary"] as? String) ?? ""
        for o in (s.result["criteria"] as? [Any]) ?? [] {
            guard let c = o as? [String: Any], let key = c["criterion"] as? String, !key.isEmpty else { continue }
            var r = Row()
            r.key = key
            r.name = name(key, preset: preset, lang: lang, methodNames: methodNames)
            r.level = CallAnalysis.Level(json: c["level"])
            r.glyph = glyph(r.level)
            r.code = (c["code"] as? String) ?? ""
            r.explanation = (c["explanation"] as? String) ?? ""
            r.evidence = ((c["evidence"] as? [Any]) ?? []).compactMap { e in
                guard let e = e as? [String: Any], let q = e["quote"] as? String, !q.isEmpty else { return nil }
                return Quote(quote: q, t: (e["t"] as? String) ?? "")
            }
            r.better = r.level == .two || r.level == .na ? "" : ((c["better"] as? String) ?? "")
            if flags.contains(key) {
                // a flag is 0 when it happened; any other level (clean, or lowered for lack of a quote) shows nothing
                if r.level == .zero { v.flags.append(r) }
            } else {
                v.rows.append(r)
            }
        }
        func pick(_ field: String) -> [Row] {
            ((s.result[field] as? [Any]) ?? []).compactMap { k in v.rows.first { $0.key == (k as? String) } }
        }
        v.wentWell = pick("went_well"); v.nextTime = pick("next_time")
        return v
    }

    static func name(_ key: String, preset: CallAnalysisPresets.Preset?, lang: String, methodNames: [String: String]) -> String {
        if let c = preset?.criteria.first(where: { $0.key == key }) {
            let n = c.name.text(lang)
            if !n.isEmpty { return n }
        }
        if let n = methodNames[key], !n.isEmpty { return n }
        let last = key.split(separator: ".").last.map(String.init) ?? key
        let words = last.replacingOccurrences(of: "_", with: " ").trimmingCharacters(in: .whitespaces)
        return words.prefix(1).uppercased() + words.dropFirst()
    }

    /// The percent only for `scored` with a whole percent 0 to 100; the state text for the other states of 4.1.
    static func headline(state: Any?, score: Any?) -> (Text?, Int?) {
        switch (state as? String).flatMap(CallAnalysis.State.init(rawValue:)) {
        case .scored?:
            guard let n = CallAnalysis.wholeNumber(score), (0...100).contains(n) else { return (nil, nil) }
            return (Text("analysis.score", ["n": "\(n)"]), n)
        case .tooShort?: return (Text("analysis.too_short"), nil)
        case .thinEvidence?: return (Text("analysis.thin_evidence"), nil)
        case .noApplicable?: return (Text("analysis.no_applicable"), nil)
        case nil: return (nil, nil)
        }
    }

    /// The source line under the standard (7.4). A run with another standard than the call's is "For me only"
    /// (Decision 2 (b)); a team preset picked again (`team_choice`) and the Regular fallback say nothing more.
    public static func sourceText(_ s: CallAnalysisRuns.Source?) -> Text? {
        switch s {
        case .project?: return Text("analysis.source.project")
        case .team?: return Text("analysis.source.team")
        case .orgDefaultNoTeam?: return Text("analysis.source.no_team")
        case .orgDefaultManyTeams?: return Text("analysis.source.many_teams")
        case .personal?: return Text("analysis.source.personal")
        case .personChoice?: return Text("analysis.for_me")
        case .teamChoice?, .regularFallback?, nil: return nil
        }
    }

    /// The organization's lead view of call analysis (A13 brings it from `/v1/me`; release 1 has none: nil).
    public enum Policy: String, Sendable { case off, scores, evidence }

    /// "Who else sees it" (7.3). Only a team-preset run of a call that is not private reaches the lead, at the policy's
    /// level; `evidenceQualifies`: the call qualifies for the `evidence` level (6.1). Everything else: only you.
    public static func sees(policy: Policy?, run: CallAnalysisRuns.Stored, privateCall: Bool, evidenceQualifies: Bool) -> Text {
        guard let policy, policy != .off, run.shareable, !privateCall else { return Text("analysis.sees_none") }
        return Text(policy == .evidence && evidenceQualifies ? "analysis.sees_evidence" : "analysis.sees_scores")
    }

    /// A16 (7.3): the line for the run `shown` on the call page, by the rules the sync applies (CallAnalysisSync), so it
    /// never says more or less than what is sent. Only the run the sync takes (the latest team-preset run, with a body
    /// the server accepts) of a call that syncs (`synced`: a project synced to the server, the call not skipped) reaches
    /// the lead, at the level `CallAnalysisSync.detail` gives; everything else, also an older team-preset run picked in
    /// the switcher, is "Only you see this analysis". `block` is nil in a personal space.
    public static func sees(shown: CallAnalysisRuns.Stored, runs: [CallAnalysisRuns.Stored], synced: Bool,
                            block: CallAnalysisTeamType.Block?, isPrivate: Bool, apiAllowed: Bool, start: Date?,
                            noticeConfirmed: Bool, rules: CallAnalysisPresets.File) -> Text {
        guard synced, CallAnalysisRuns.shareable(runs)?.id == shown.id,
              let d = CallAnalysisSync.detail(block: block, isPrivate: isPrivate, apiAllowed: apiAllowed, start: start,
                                              noticeConfirmed: noticeConfirmed),
              CallAnalysisSync.body(runs: runs, detail: d, rules: rules) != nil else { return Text("analysis.sees_none") }
        return sees(policy: d == .evidence ? .evidence : .scores, run: shown, privateCall: isPrivate, evidenceQualifies: d == .evidence)
    }

    /// The job's state line: running first, then the last outcome of this session (a run that ended without a
    /// result writes no file). Outcomes with no text of 10.1 (`auto_off`, `has_run`, `month_cap`,
    /// `no_method_criteria`, a written run) show nothing.
    /// A9: `rerun`, the last job was the person's "Analyse again with...": a run skipped by the monthly cap or for want
    /// of the Sales method's criteria says it did not finish, so the click never seems to do nothing.
    /// PB-336: which limit a call misses and its measured value ("This call is 2.4 min long; ..." or "Too few of your own
    /// lines: 7 of 10"), never a bare "too short" for a call of minutes.
    public static func limitNote(_ s: CallAnalysisJob.Transcript.Short?) -> Text? {
        switch s {
        case .duration(let sec)?:
            // floored, so 179 s reads 2.9 and never "3.0 of 3"
            return Text("analysis.too_short.duration", ["min": String(format: "%.1f", (sec / 6).rounded(.down) / 10), "limit": String(Int(CallAnalysis.minDurationS / 60))])
        case .ownLines(let n)?:
            return Text("analysis.too_short.own", ["n": "\(n)", "limit": "\(CallAnalysis.minOwnLines)"])
        case nil: return nil
        }
    }

    /// The click that runs the analysis anyway is offered for the own-lines limit only (the duration limit holds by hand).
    public static func canRunAnyway(_ s: CallAnalysisJob.Transcript.Short?, hasRuns: Bool) -> Bool {
        if case .ownLines? = s { return !hasRuns }
        return false
    }

    /// `short`: what the call misses for an automatic run (from its transcript); with no run yet it explains why, also
    /// in a later session, where `last` is gone.
    public static func status(running: Bool, last: CallAnalysisJob.Result?, rerun: Bool = false,
                              short: CallAnalysisJob.Transcript.Short? = nil, hasRuns: Bool = true) -> Text? {
        if running { return Text("analysis.running") }
        switch last {
        case .skipped(let c)? where rerun && rerunSkips.contains(c): return Text("analysis.failed_plain")
        default: break
        }
        switch last {
        case .failed(let code, let why)?:
            // only these carry the AI's own words; a local error (write_failed, no_preset, ...) is never quoted as the AI's
            var w = aiCodes.contains(code) ? why.trimmingCharacters(in: .whitespacesAndNewlines) : ""
            while w.hasSuffix(".") { w = String(w.dropLast()).trimmingCharacters(in: .whitespaces) }     // the text adds its own
            return w.isEmpty ? Text("analysis.failed_plain") : Text("analysis.failed", ["why": w])
        case .state(let p)?: return Text(p == .localOnly ? "analysis.local_only" : "analysis.no_ai")
        case .skipped(let c)? where c == "too_short": return limitNote(short) ?? Text("analysis.too_short")
        default: return hasRuns ? nil : limitNote(short)
        }
    }

    /// The section's own upgrade of the page's state line (the page passes `status` without the measured values): a bare
    /// "too short" names the missed limit, and a call with no run and no state says which limit kept it from a run.
    public static func withLimit(_ status: Text?, short: CallAnalysisJob.Transcript.Short?, hasRuns: Bool) -> Text? {
        if status?.key == "analysis.too_short" { return limitNote(short) ?? status }
        if status == nil && !hasRuns { return limitNote(short) }
        return status
    }

    /// Skips that end a rerun with no run and no text of their own.
    static let rerunSkips: Set<String> = ["month_cap", "no_method_criteria"]

    /// The failed codes of CallAnalysisJob whose `why` is the AI's own answer.
    static let aiCodes: Set<String> = ["key_rejected", "no_credit", "route_failed"]

    /// The section (a tab of the call page) shows with a stored run, a state line, or (A9) a call that can be analyzed,
    /// so "Analyse with..." is reachable before the first run and after a delete; else not at all.
    public static func visible(hasRuns: Bool, status: Text?, canAnalyse: Bool = false) -> Bool { hasRuns || status != nil || canAnalyse }

    // MARK: A9 "Analyse again with...", the run switcher, the first-run note

    /// One entry of "Analyse again with..." (5.2): the preset, the source its run gets, the current preset of the call
    /// marked with its source line, every run that is never shared labelled "For me only" (Decision 2 (b)).
    public struct MenuItem: Equatable, Sendable {
        public var preset: String, nameKey: String
        public var source: CallAnalysisRuns.Source
        public var current: Bool
        /// Under the name: the current preset's source (7.4), or "For me only".
        public var note: Text?
    }

    /// The person's team presets first (`team_choice`), then the rest of the file's presets; the sources are the ones
    /// `CallAnalysisRuns.source` stores (A5 `again`), so the menu and the stored run never disagree.
    public static func menu(resolved: CallAnalysisRuns.Resolved, teamPresets: [String], rules: CallAnalysisPresets.File) -> [MenuItem] {
        CallAnalysisTeamType.again(resolved: resolved, teamPresets: teamPresets, rules: rules).map { o in
            MenuItem(preset: o.preset, nameKey: "preset." + o.preset, source: o.source, current: o.current,
                     note: o.forMeOnly ? Text("analysis.for_me") : (o.current ? sourceText(o.source) : nil))
        }
    }

    /// "Analyse again with..." once the call has a run, "Analyse with..." before the first one.
    public static func menuTitle(hasRuns: Bool) -> Text { Text(hasRuns ? "analysis.again" : "analysis.run_with") }

    /// One entry of the run switcher.
    public struct SwitchItem: Equatable, Sendable {
        public var id: String, preset: String, nameKey: String
        public var at: Date
        public var forMeOnly: Bool, latest: Bool
        /// "Support, 10:30" (`name`: the standard's name in the interface language, `time`: the run's time as shown).
        public func label(name: String, time: String) -> Text {
            Text(forMeOnly ? "analysis.run_label.for_me" : "analysis.run_label", ["preset": name, "time": time])
        }
    }

    /// The runs of the call, latest first, as the file keeps them; empty with fewer than two (nothing to switch).
    public static func switcher(_ runs: [CallAnalysisRuns.Stored]) -> [SwitchItem] {
        guard runs.count > 1 else { return [] }
        return runs.enumerated().map { i, r in
            SwitchItem(id: r.id, preset: r.preset, nameKey: "preset." + r.preset, at: r.at, forMeOnly: r.forMeOnly, latest: i == 0)
        }
    }

    /// The run the page shows: the one picked by id, else (none picked, or it is gone) the latest.
    public static func selected(_ runs: [CallAnalysisRuns.Stored], id: String?) -> CallAnalysisRuns.Stored? {
        runs.first { $0.id == id } ?? runs.first
    }

    /// The first-run note of 5.4 (Decision 6 (a)): shown once, with the first run, only where analysis runs on its own
    /// after each call (its text says so).
    public static func firstRun(seen: Bool, autoOn: Bool, hasRuns: Bool) -> Text? {
        !seen && autoOn && hasRuns ? Text("analysis.first_run") : nil
    }

    /// The keys A9 shows (CoreChecks callAnalysisAgainPB15).
    public static let againKeys: [String] = [
        "analysis.again", "analysis.run_with", "analysis.run_label", "analysis.run_label.for_me", "analysis.runs",
        "analysis.first_run", "analysis.delete", "analysis.delete.confirm", "analysis.auto", "analysis.auto.help",
    ]

    /// Every key the section looks up (CoreChecks: in en.json and uk.json with the same placeholders).
    public static let keys: [String] = [
        "analysis.title", "analysis.preset", "analysis.score", "analysis.too_short", "analysis.too_short.duration", "analysis.too_short.own", "analysis.run_anyway", "analysis.thin_evidence", "analysis.no_applicable",
        "analysis.not_observed", "analysis.na", "analysis.level.met", "analysis.level.partly", "analysis.level.not_met",
        "analysis.evidence", "analysis.better", "analysis.copy", "analysis.went_well", "analysis.next_time", "analysis.for_me",
        "analysis.no_ai", "analysis.local_only", "analysis.sees_none", "analysis.sees_scores", "analysis.sees_evidence",
        "analysis.source.project", "analysis.source.team", "analysis.source.no_team", "analysis.source.many_teams",
        "analysis.source.personal", "analysis.running", "analysis.failed", "analysis.failed_plain", "analysis.flag",
        "preset.regular", "preset.sales", "preset.project", "preset.cs", "preset.recruiting", "preset.support",
    ] + againKeys
}
