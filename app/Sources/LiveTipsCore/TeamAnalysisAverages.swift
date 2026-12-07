import Foundation

/// PB-15 A18 (spec docs/specs/PB-15-call-analysis-presets.md, 7.2, 8, 10.4, Decision 5 (b)): "Average score by person" in
/// the Team tab Overview, as pure data (CoreChecks callAnalysisVisibilityPB15, overview part). The view only looks the
/// texts up and draws.
///
/// The server computes the averages (`GET /v1/team/overview`, block `analysis`, PB-15 S6): per person and per preset the
/// whole percent of the `scored` runs of the period (`average`, null with none), `scored_calls` and `unscored_calls`.
/// Presets are never mixed: one column per standard. The card shows only at the level `TeamCallAnalysis.level` gives
/// (a lead or C-level, policy `scores` or `evidence`) and while the block's own policy is not `off`.
/// Order: people in name order, whatever order the answer has. The lead may sort by one standard's score; that order is a
/// value the view keeps while the Overview is open, never stored. The model has no rank, position, "top" or "best", and
/// no mark of the highest or lowest person.
extension TeamCallAnalysis {
    /// One person's numbers for one standard.
    public struct AverageCell: Equatable, Sendable {
        public var preset: String
        /// Whole percent 0 to 100 of the scored runs; nil: none scored.
        public var average: Int?
        public var scored: Int
        public var unscored: Int
        public init(preset: String, average: Int?, scored: Int, unscored: Int) {
            self.preset = preset; self.average = average; self.scored = scored; self.unscored = unscored
        }
        /// "74%, 9 calls", or "No score".
        public var value: Text {
            average.map { Text("teamtab.overview.average_value", ["n": "\($0)", "count": "\(scored)"]) } ?? Text("teamtab.analysis.no_score")
        }
        /// "3 without a score", nil when every run was scored.
        public var unscoredText: Text? { unscored > 0 ? Text("teamtab.overview.unscored", ["count": "\(unscored)"]) : nil }
    }

    /// One person: their cells by preset key.
    public struct AverageRow: Identifiable, Equatable, Sendable {
        public var id: String
        public var name: String
        public var cells: [String: AverageCell]
        public init(id: String, name: String, cells: [String: AverageCell]) { self.id = id; self.name = name; self.cells = cells }
        /// The cell's value, or "No score" for a standard the person has no run in.
        public func value(_ preset: String) -> Text { cells[preset]?.value ?? Text("teamtab.analysis.no_score") }
        public func unscoredText(_ preset: String) -> Text? { cells[preset]?.unscoredText }
    }

    /// One column per standard; the people in name order.
    public struct AverageColumn: Identifiable, Equatable, Sendable {
        public var id: String { preset }
        public var preset: String
        /// "preset.<key>" for a preset of the rules file, nil for a key it does not have (`preset` is shown).
        public var presetNameKey: String?
    }

    public struct Averages: Equatable, Sendable {
        public var columns: [AverageColumn]
        public var rows: [AverageRow]
    }

    /// The lead's order: name (the default) or one standard's average.
    public enum AverageSort: Equatable, Sendable {
        case name
        case score(preset: String, descending: Bool)
    }

    /// The card's data from the overview answer; nil: no card (no level, policy off, no block, an answer that does not
    /// read). `name`: the shown name for a person id whose answer name is empty.
    public static func averages(_ d: Data, level: Policy?, rules: CallAnalysisPresets.File,
                                name: (String) -> String = { _ in "" }) -> Averages? {
        guard let level, level != .off,
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let b = o["analysis"] as? [String: Any], let policy = b["policy"] as? String,
              policy == "scores" || policy == "evidence",
              let people = b["people"] as? [Any] else { return nil }
        func count(_ v: Any?) -> Int? { CallAnalysis.wholeNumber(v).flatMap { $0 >= 0 ? $0 : nil } }
        var rows: [AverageRow] = [], seenPeople = Set<String>(), presets = Set<String>()
        for case let p as [String: Any] in people {
            guard let id = p["user_id"] as? String, !id.isEmpty, seenPeople.insert(id).inserted else { continue }
            var cells: [String: AverageCell] = [:]
            for case let e as [String: Any] in (p["presets"] as? [Any]) ?? [] {
                guard let key = e["preset"] as? String, CallAnalysisSync.isKey(key), cells[key] == nil,
                      let scored = count(e["scored_calls"]), let unscored = count(e["unscored_calls"]) else { continue }
                var avg: Int?
                if let a = e["average"], !(a is NSNull) {
                    // a whole percent 0 to 100, and only over scored runs
                    guard let n = CallAnalysis.wholeNumber(a), (0...100).contains(n), scored > 0 else { continue }
                    avg = n
                }
                cells[key] = AverageCell(preset: key, average: avg, scored: scored, unscored: unscored)
                presets.insert(key)
            }
            let served = ((p["name"] as? String) ?? "").trimmingCharacters(in: .whitespaces)
            rows.append(AverageRow(id: id, name: served.isEmpty ? name(id) : served, cells: cells))
        }
        let order = rules.presets.map(\.key)
        func at(_ k: String) -> Int { order.firstIndex(of: k) ?? order.count }
        let columns = presets.sorted { (at($0), $0) < (at($1), $1) }
            .map { AverageColumn(preset: $0, presetNameKey: rules.preset($0) == nil ? nil : "preset." + $0) }
        return Averages(columns: columns, rows: rows.sorted(by: byName))
    }

    /// Name order: named people first, case ignored, then by id.
    static func byName(_ a: AverageRow, _ b: AverageRow) -> Bool {
        (a.name.isEmpty ? 1 : 0, a.name.lowercased(), a.id) < (b.name.isEmpty ? 1 : 0, b.name.lowercased(), b.id)
    }

    /// The rows in the given order. A score order is within one standard; people without an average there go last, in
    /// name order; ties are in name order. A standard that is not a column gives name order.
    public static func sorted(_ a: Averages, by s: AverageSort) -> [AverageRow] {
        let named = a.rows.sorted(by: byName)
        guard case let .score(preset, descending) = s, a.columns.contains(where: { $0.preset == preset }) else { return named }
        let with = named.filter { $0.cells[preset]?.average != nil }, without = named.filter { $0.cells[preset]?.average == nil }
        // a stable sort keeps name order between equal averages
        let ranked = with.enumerated().sorted { x, y in
            let l = x.element.cells[preset]?.average ?? 0, r = y.element.cells[preset]?.average ?? 0
            return l == r ? x.offset < y.offset : (descending ? l > r : l < r)
        }.map(\.element)
        return ranked + without
    }

    /// The lead's click on a standard's score header: name, then high to low, then low to high, then name again; a click
    /// on another standard starts at high to low.
    public static func nextSort(_ s: AverageSort, preset: String) -> AverageSort {
        switch s {
        case .score(preset, true): return .score(preset: preset, descending: false)
        case .score(preset, false): return .name
        default: return .score(preset: preset, descending: true)
        }
    }

    /// The keys of 10.4 the overview part shows (en.json and uk.json together).
    public static let averageKeys = ["teamtab.overview.average", "teamtab.overview.average_value", "teamtab.overview.unscored"]
}
