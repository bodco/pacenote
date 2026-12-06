import Foundation

/// PB-113 (SX6, rules/sales.yaml > after_call > method_score): the call scored by its method, from <stem>.sales.json
/// (the live tracker's own criteria; no second model call). The same rule as spikes/m0/livetips_m0/sales.py
/// (method_score, deal_risks, next_call); both run the table Fixtures/sales_score_cases.json (CoreChecks
/// salesScorePB113, pytest test_sales_score_pb113). Computed on every read, so the PM's edits on the call page count.
public enum SalesScore {
    /// D49: a quote that leaves the call page is at most 20 words.
    public static let quoteWords = 20
    static let deciderKeys = ["authority", "economic_buyer", "decision"]

    public static func shortQuote(_ s: String?, words n: Int = quoteWords) -> String {
        let w = (s ?? "").split(whereSeparator: { $0.isWhitespace }).map(String.init)
        return w.count <= n ? w.joined(separator: " ") : w.prefix(n).joined(separator: " ") + "..."
    }

    public struct Row: Equatable {
        public var key: String
        public var score: Int?          // 0 not covered, 1 partly, 2 covered; nil = skipped (N/A)
        public var quote: String        // at most 20 words
        public var t: String            // HH:MM:SS in the transcript, "" when unknown
    }

    public struct Plan: Equatable {
        public var has = false          // the prep made a plan (a visible Qualification block)
        public var planned = 0          // planned criteria, skipped ones left out
        public var points = 0
        public var covered = 0
        public var partly = 0
        public var bonus = 0            // criteria outside the plan that moved (never a minus)
        public var share: Double?       // points / (2 x planned); nil with nothing planned
    }

    public struct Card: Equatable {
        public var method: String
        public var rows: [Row]
        public var plan: Plan
        public var nextStep: String     // set, no_owner, no_date, none
        public var risks: [String] = [] // the Team tab's copy only: the kinds of the deal risks, once each
    }

    static func str(_ v: Any?) -> String { (v as? String) ?? "" }
    static func trimmed(_ v: Any?) -> String { str(v).trimmingCharacters(in: .whitespacesAndNewlines) }
    static func criteria(_ d: [String: Any]) -> [[String: Any]] { (d["criteria"] as? [[String: Any]]) ?? [] }
    static func key(_ c: [String: Any]) -> String { str(c["criterion"]).isEmpty ? str(c["key"]) : str(c["criterion"]) }
    static func level(_ s: String) -> Int { s == "known" ? 2 : s == "partial" ? 1 : 0 }

    /// The plan of the file: nil without the key or with null (no prep plan).
    public static func planKeys(_ d: [String: Any]) -> [String]? { (d["plan"] as? [Any])?.compactMap { $0 as? String } }

    public static func card(_ d: [String: Any]) -> Card {
        let rows = criteria(d).map { c in
            Row(key: key(c), score: (c["skip"] as? Bool) == true ? nil : level(str(c["state"])),
                quote: shortQuote(str(c["quote"])), t: str(c["t"]))
        }
        let keys = planKeys(d)
        var p = Plan()
        p.has = keys != nil
        let planned = (keys ?? []).compactMap { k in rows.first { $0.key == k } }.filter { $0.score != nil }
        p.planned = planned.count
        p.points = planned.reduce(0) { $0 + ($1.score ?? 0) }
        p.covered = planned.filter { $0.score == 2 }.count
        p.partly = planned.filter { $0.score == 1 }.count
        p.bonus = rows.filter { !(keys ?? []).contains($0.key) && ($0.score ?? 0) > 0 }.count
        p.share = planned.isEmpty ? nil : (Double(p.points) / Double(2 * planned.count) * 100).rounded() / 100
        return Card(method: str(d["method"]), rows: rows, plan: p, nextStep: nextStep(d))
    }

    public static func nextStep(_ d: [String: Any]) -> String {
        let n = (d["next_step"] as? [String: Any]) ?? [:]
        if trimmed(n["what"]).isEmpty { return "none" }
        if trimmed(n["due"]).isEmpty { return "no_date" }
        return trimmed(n["owner"]).isEmpty ? "no_owner" : "set"
    }

    public struct Item: Equatable {
        public var kind: String
        public var key: String
        public var what: String
        public init(kind: String, key: String, what: String) { self.kind = kind; self.key = key; self.what = what }
    }

    /// The deal's risks by rule: no next step with a date, nobody known who decides, a stakeholder against, an
    /// objection without an answer, a competitor named, a price over the limit. At most 8.
    public static func risks(_ d: [String: Any]) -> [Item] {
        var out: [Item] = []
        let n = (d["next_step"] as? [String: Any]) ?? [:]
        if trimmed(n["what"]).isEmpty || trimmed(n["due"]).isEmpty { out.append(Item(kind: "no_next_step", key: "", what: "")) }
        let people = (d["stakeholders"] as? [[String: Any]]) ?? []
        let known = Set(criteria(d).filter { str($0["state"]) == "known" }.map(key))
        if !people.contains(where: { str($0["role"]) == "decider" }) && deciderKeys.allSatisfy({ !known.contains($0) }) {
            out.append(Item(kind: "no_decider", key: "", what: ""))
        }
        out += people.filter { !str($0["name"]).isEmpty && (str($0["role"]) == "blocker" || str($0["stance"]) == "against") }
            .map { Item(kind: "against", key: "", what: str($0["name"])) }
        out += ((d["objections"] as? [[String: Any]]) ?? []).filter { !str($0["what"]).isEmpty && trimmed($0["answer"]).isEmpty }
            .map { Item(kind: "objection_open", key: "", what: str($0["what"])) }
        out += ((d["competitors"] as? [[String: Any]]) ?? []).filter { !str($0["name"]).isEmpty }
            .map { Item(kind: "competitor", key: "", what: str($0["name"])) }
        out += ((d["limit_breach"] as? [[String: Any]]) ?? []).filter { !str($0["what"]).isEmpty }
            .map { Item(kind: "over_limit", key: "", what: str($0["what"])) }
        return Array(out.prefix(8))
    }

    /// For the next call: planned criteria not covered yet (all without a plan; skipped never) with their question
    /// (d["asks"]), objections without an answer, then the next step when it has no date (never cut off). At most 5.
    public static func nextCall(_ d: [String: Any], limit: Int = 5) -> [Item] {
        let c = card(d), keys = planKeys(d), asks = (d["asks"] as? [String: Any]) ?? [:]
        var out = c.rows.filter { ($0.score ?? 2) < 2 && (keys == nil || keys!.contains($0.key)) && $0.key != "next_step" }
            .map { Item(kind: "criterion", key: $0.key, what: str(asks[$0.key])) }
        out += ((d["objections"] as? [[String: Any]]) ?? []).filter { !str($0["what"]).isEmpty && trimmed($0["answer"]).isEmpty }
            .map { Item(kind: "objection", key: "", what: str($0["what"])) }
        if c.nextStep == "none" || c.nextStep == "no_date" {
            return Array(out.prefix(limit - 1)) + [Item(kind: "next_step", key: "", what: "")]
        }
        return Array(out.prefix(limit))
    }

    /// The scorecard a team lead may see (PUT /v1/calls/{id}/sales, Team tab): the method, each criterion's key, score
    /// and time, plan vs fact, the next step's state (never its text, date or owner: free text that can hold a name),
    /// the kinds of the risks. Never a quote (PB-15 A12, Decision 15 (a): a lead sees quotes only through the
    /// `analysis` part at `evidence`), what is known, the objections or names. nil for a file without criteria.
    public static func teamBody(_ d: [String: Any]) -> [String: Any]? {
        let c = card(d)
        guard !c.rows.isEmpty else { return nil }
        var plan: [String: Any] = ["has": c.plan.has, "planned": c.plan.planned, "points": c.plan.points,
                                   "covered": c.plan.covered, "partly": c.plan.partly, "bonus": c.plan.bonus]
        if let s = c.plan.share { plan["share"] = s }
        return ["method": String(c.method.prefix(40)),
                "criteria": c.rows.prefix(20).map { r -> [String: Any] in
                    var o: [String: Any] = ["key": String(r.key.prefix(40)), "t": String(r.t.prefix(12))]
                    o["score"] = r.score.map { $0 as Any } ?? NSNull()
                    return o
                },
                "plan": plan, "next_step": ["status": c.nextStep],
                "risks": risks(d).map(\.kind)]
    }

    /// The kinds a team card can show (teamBody sends no names or texts with them).
    public static let riskKinds = ["no_next_step", "no_decider", "against", "objection_open", "competitor", "over_limit"]

    /// The Team tab's copy of a call's scorecard (the server returns what teamBody sent). Risk kinds: known ones only,
    /// once each, in the order they came. A quote is never read (PB-15 A12): a copy an older app sent may still hold one.
    public static func fromTeam(_ o: [String: Any]) -> Card? {
        guard let rows = o["criteria"] as? [[String: Any]], !rows.isEmpty else { return nil }
        let p = (o["plan"] as? [String: Any]) ?? [:]
        func i(_ k: String) -> Int { (p[k] as? Int) ?? 0 }
        var plan = Plan(has: (p["has"] as? Bool) == true, planned: i("planned"), points: i("points"), covered: i("covered"),
                        partly: i("partly"), bonus: i("bonus"))
        plan.share = (p["share"] as? Double) ?? (p["share"] as? Int).map(Double.init)
        return Card(method: str(o["method"]),
                    rows: rows.map { Row(key: str($0["key"]), score: $0["score"] as? Int, quote: "", t: str($0["t"])) },
                    plan: plan, nextStep: str(((o["next_step"] as? [String: Any]) ?? [:])["status"]),
                    risks: ((o["risks"] as? [Any]) ?? []).compactMap { $0 as? String }.filter(riskKinds.contains)
                        .reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } })
    }

    /// "50%" or "-".
    public static func percent(_ v: Double?) -> String { v.map { "\(Int(($0 * 100).rounded()))%" } ?? "-" }
}
