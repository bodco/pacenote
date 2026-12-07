import Foundation

/// PB-15 A3 (spec docs/specs/PB-15-call-analysis-presets.md, 5.1 steps 4 and 5, 4.3): the answer schema, the evidence
/// validator and the retry-once rule. The model's answer is never trusted: every field of the result is built here
/// from the preset's criteria and the transcript, nothing of the model's object is copied as is. The same rules as
/// spikes/m0/livetips_m0/call_analysis.py (validate, ask_validated); both run Fixtures/call_analysis_evidence_cases.json
/// (CoreChecks callAnalysisEvidencePB15 and callAnalysisMalformedPB15, pytest test_call_analysis_evidence_pb15).
/// Change the rule, both and the table together.
///
/// Answer schema (JSON object): `criteria`: [{criterion, level, explanation, evidence: [{quote, t}], better}],
/// `summary`: one line, `went_well` and `next_time`: up to 2 criterion keys each. Anything else is dropped.
extension CallAnalysis {
    public static let explanationMaxSentences = 3
    /// Counted in Unicode scalars, as the server counts its caps.
    public static let explanationMaxChars = 400
    public static let summaryMaxChars = 200
    public static let betterMaxWords = 25
    public static let quoteMaxWords = 20
    public static let maxEvidence = 2
    public static let maxHighlights = 2
    /// `failed` code of a run whose answer was malformed twice.
    public static let invalidAnswer = "invalid_answer"

    /// One criterion of the preset as the validator needs it (weight and `na_allowed` come only from here).
    public struct Spec: Equatable, Sendable {
        public var key: String, weight: Int, naAllowed: Bool
        public init(key: String, weight: Int, naAllowed: Bool) { self.key = key; self.weight = weight; self.naAllowed = naAllowed }
        public init(_ c: CallAnalysisPresets.Criterion) { self.init(key: c.key, weight: c.weight, naAllowed: c.naAllowed) }
    }

    /// One transcript line: its time (HH:MM:SS) and text.
    public struct Line: Equatable, Sendable {
        public var t: String, text: String
        public init(t: String, text: String) { self.t = t; self.text = text }
    }

    public struct Evidence: Equatable, Sendable {
        public var quote: String, t: String
    }

    public struct Criterion: Equatable, Sendable {
        public var key: String
        public var level: Level
        /// "" | "no_evidence" | "na_not_allowed", set here, never by the model.
        public var code: String
        public var explanation: String
        public var evidence: [Evidence]
        public var better: String
    }

    public struct Run: Equatable, Sendable {
        public var criteria: [Criterion]
        public var summary: String
        public var wentWell: [String], nextTime: [String]
        public var score: RunScore

        public var json: [String: Any] {
            [
                "criteria": criteria.map { c -> [String: Any] in
                    ["criterion": c.key, "level": c.level.json, "code": c.code, "explanation": c.explanation,
                     "evidence": c.evidence.map { ["quote": $0.quote, "t": $0.t] }, "better": c.better]
                },
                "summary": summary, "went_well": wentWell, "next_time": nextTime,
                "state": score.state.rawValue, "score": score.score.map { $0 as Any } ?? NSNull(),
            ]
        }
    }

    public enum Outcome: Equatable, Sendable {
        case run(Run, attempts: Int)
        /// No run at all, so nothing partial can be shown or written.
        case failed(code: String, attempts: Int)
    }

    // MARK: parsing

    /// The answer as a JSON object with a `criteria` list, or nil. One surrounding code fence is accepted; text
    /// around the JSON is not (no extraction from the first brace, which could take a partial answer).
    public static func parseAnswer(_ text: String) -> [String: Any]? {
        var s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("```") {
            guard let nl = s.firstIndex(of: "\n") else { return nil }
            s = String(s[s.index(after: nl)...])
            if s.hasSuffix("```") { s = String(s.dropLast(3)) }
            s = s.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        guard let o = (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any], o["criteria"] is [Any] else { return nil }
        return o
    }

    /// Asks the model at most twice: a malformed answer (not the schema, no known criterion, or a level outside 4.3) is
    /// asked again once,
    /// the second answer replaces the first; still malformed gives `failed` with `invalid_answer`.
    public static func askValidated(criteria: [Spec], lines: [Line], roles: [String: String], durationS: Double, ownLines: Int,
                                    ask: () -> String) -> Outcome {
        for attempt in 1...2 {
            if let a = parseAnswer(ask()),
               let run = validate(a, criteria: criteria, lines: lines, roles: roles, durationS: durationS, ownLines: ownLines) {
                return .run(run, attempts: attempt)
            }
        }
        return .failed(code: invalidAnswer, attempts: 2)
    }

    // MARK: validation

    /// True for the five levels of 4.3 only: the whole numbers 0, 1, 2 or the strings "na" and "not_observed". A
    /// boolean, a decimal, a numeric string, null or a missing level is not the schema (5.1 step 4: asked again).
    public static func isSchemaLevel(_ v: Any?) -> Bool {
        if let s = v as? String { return s == "na" || s == "not_observed" }
        guard let n = wholeNumber(v) else { return false }
        return (0...2).contains(n)
    }

    /// The validated run, or nil when the answer is malformed: it names no criterion of the preset, or a kept
    /// criterion (the first entry of a known key) has a missing level or one outside the five of 4.3. Unknown keys and
    /// ignored duplicates are dropped unchecked. `roles`: names of
    /// people known to the call mapped to a role in the call's language; a name in `better` that does not occur in
    /// the transcript is replaced by its role.
    public static func validate(_ answer: [String: Any], criteria specs: [Spec], lines: [Line], roles: [String: String],
                                durationS: Double, ownLines: Int) -> Run? {
        let known = Set(specs.map(\.key))
        var given: [String: [String: Any]] = [:]
        for item in (answer["criteria"] as? [Any]) ?? [] {
            guard let o = item as? [String: Any], let k = o["criterion"] as? String, known.contains(k), given[k] == nil else { continue }
            given[k] = o
        }
        guard !given.isEmpty, given.values.allSatisfy({ isSchemaLevel($0["level"]) }) else { return nil }
        let normLines = lines.map { (t: $0.t, padded: " " + normalized($0.text) + " ") }
        let transcriptHas = { (s: String) -> Bool in
            let q = normalized(s)
            return !q.isEmpty && normLines.contains { $0.padded.contains(" " + q + " ") }
        }
        var out: [Criterion] = []
        for spec in specs {
            guard let o = given[spec.key] else {
                out.append(Criterion(key: spec.key, level: .notObserved, code: "", explanation: "", evidence: [], better: ""))
                continue
            }
            var evidence: [Evidence] = [], seen: Set<String> = []
            for e in (o["evidence"] as? [Any]) ?? [] {
                guard evidence.count < maxEvidence, let q = (e as? [String: Any])?["quote"] as? String else { continue }
                let quote = words(q, max: quoteMaxWords), n = normalized(quote)
                guard !n.isEmpty, !seen.contains(n), let line = normLines.first(where: { $0.padded.contains(" " + n + " ") }) else { continue }
                seen.insert(n)
                evidence.append(Evidence(quote: quote, t: line.t))
            }
            var level = Level(json: o["level"]), code = ""
            if level == .na && !spec.naAllowed { level = .notObserved; code = "na_not_allowed" }
            if (level == .one || level == .two) && evidence.isEmpty { level = .notObserved; code = "no_evidence" }
            var better = ""
            if level != .two && level != .na, let b = o["better"] as? String {
                better = words(replaceNames(b, roles: roles, keep: transcriptHas), max: betterMaxWords)
            }
            out.append(Criterion(key: spec.key, level: level, code: code, explanation: explanation((o["explanation"] as? String) ?? ""),
                                 evidence: evidence, better: better))
        }
        func pick(_ field: String, _ ok: (Level) -> Bool) -> [String] {
            var r: [String] = []
            for k in (answer[field] as? [Any]) ?? [] {
                guard r.count < maxHighlights, let k = k as? String, !r.contains(k),
                      let c = out.first(where: { $0.key == k }), let s = specs.first(where: { $0.key == k }), s.weight > 0, ok(c.level) else { continue }
                r.append(k)
            }
            return r
        }
        let wentWell = pick("went_well") { $0 == .one || $0 == .two }
        let nextTime = pick("next_time") { $0 == .zero || $0 == .one || $0 == .notObserved }
        let summary = cap(words((answer["summary"] as? String) ?? "", max: Int.max), summaryMaxChars)
        let score = runScore(zip(specs, out).map { (weight: $0.weight, level: $1.level) }, durationS: durationS, ownLines: ownLines)
        return Run(criteria: out, summary: summary, wentWell: wentWell, nextTime: nextTime, score: score)
    }

    /// For matching only: NFKC, lower case, every character that is not a letter or a number becomes a space, spaces
    /// collapsed.
    public static func normalized(_ s: String) -> String {
        var r = ""
        for u in s.precomposedStringWithCompatibilityMapping.lowercased().unicodeScalars {
            switch u.properties.generalCategory {
            case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
                 .decimalNumber, .letterNumber, .otherNumber:
                r.unicodeScalars.append(u)
            default:
                r.append(" ")
            }
        }
        return r.split(separator: " ").joined(separator: " ")
    }

    /// At most `max` words, counted both ways: the first `max` whitespace-separated words, joined by one space, then the
    /// longest of their prefixes whose normalized form also has at most `max` words (a word joined with "-", "/" or "."
    /// is several words there). Empty when even the first word is over the cap.
    static func words(_ s: String, max: Int) -> String {
        let toks = s.split(whereSeparator: \.isWhitespace).prefix(max)
        for k in stride(from: toks.count, to: 0, by: -1) {
            let cand = toks.prefix(k).joined(separator: " ")
            if normalized(cand).split(separator: " ").count <= max { return cand }
        }
        return ""
    }

    /// At most `max` Unicode scalars, cut at the last space before the cap when the cap falls inside a word.
    static func cap(_ s: String, _ max: Int) -> String {
        let sc = Array(s.unicodeScalars)
        guard sc.count > max else { return s }
        var end = max
        if !sc[max].properties.isWhitespace, let sp = sc[0..<max].lastIndex(where: { $0.properties.isWhitespace }), sp > 0 { end = sp }
        // built from the scalars directly (PB-15 A15: the PB-164 call graph reads an `append(contentsOf:` as file access)
        return String(String.UnicodeScalarView(sc[0..<end])).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// The first 3 sentences (the sentence rule of CallAnalysisPresets.longestSentence), then the 400 cap.
    static func explanation(_ s: String) -> String {
        let chars = Array(s)
        var ends = 0, cut = chars.count
        for (i, ch) in chars.enumerated() where ".!?".contains(ch) && (i + 1 == chars.count || chars[i + 1].isWhitespace) {
            ends += 1
            if ends == explanationMaxSentences { cut = i + 1; break }
        }
        return cap(String(chars[0..<cut]).trimmingCharacters(in: .whitespacesAndNewlines), explanationMaxChars)
    }

    /// Each name (longest first) that the transcript does not contain is replaced by its role, as a whole word and
    /// ignoring case.
    static func replaceNames(_ s: String, roles: [String: String], keep: (String) -> Bool) -> String {
        var r = s
        for name in roles.keys.sorted(by: { ($0.count, $0) > ($1.count, $1) }) where !name.isEmpty && !keep(name) {
            let pattern = "(?<!\\w)" + NSRegularExpression.escapedPattern(for: name) + "(?!\\w)"
            guard let rx = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { continue }
            r = rx.stringByReplacingMatches(in: r, range: NSRange(r.startIndex..., in: r),
                                            withTemplate: NSRegularExpression.escapedTemplate(for: roles[name] ?? ""))
        }
        return r
    }
}

extension CallAnalysis.Level {
    /// The JSON form of 4.3: 0, 1, 2, "na" or "not_observed".
    public var json: Any {
        switch self { case .zero: return 0; case .one: return 1; case .two: return 2; case .na: return "na"; case .notObserved: return "not_observed" }
    }
}
