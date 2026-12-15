import Foundation

/// PB-15 A14 (spec docs/specs/PB-15-call-analysis-presets.md, 6.1, 6.3, 6.5, 7.3): the `analysis` part of a call as the
/// sync PUTs it (`PUT /v1/calls/{id}/analysis`, server S3). Every byte of it is decided here, so CoreChecks
/// callAnalysisPayloadPB15 checks what really leaves; CallSyncService only reads the files and sends the part last,
/// through CallAnalysisRevoke (A15), which also removes a copy sent before.
///
/// The body is the latest team-preset run of the call (`CallAnalysisRuns.shareable`; a "For me only" run never), only
/// while the organization's policy is `scores` or `evidence` and the call is not private; otherwise there is no part.
/// At `scores` it carries the run id, preset, `preset_source`, run time, state, score and per criterion the key, level,
/// evidence times and code. At `evidence` it adds per criterion the capped `explanation`, `evidence` quotes and `better`,
/// only for a qualifying call (6.1): the call started after `evidence_since`, the person confirmed the notice of that
/// `evidence_since` on this Mac (CallAnalysisNotice), the project allows its call text to the model API. Any other
/// call gets the `scores` body. Never in it: the run's summary, went well and next time lines, names, hard flags.
/// The server's schema is strict, so anything it would refuse (an unknown preset or state, a run id that is not a
/// UUID) gives no part instead of a failed sync, and the caps are applied again here.
public enum CallAnalysisSync {
    /// What the part carries for this call.
    public enum Detail: String, Equatable, Sendable { case scores, evidence }

    static let states: Set<String> = ["scored", "too_short", "thin_evidence", "no_applicable"]
    static let codes: Set<String> = ["", "no_evidence", "na_not_allowed"]
    static let maxCriteria = 12
    /// The server's longest quote or better phrase in characters (a word cap alone lets one very long "word" through).
    static let maxPhraseChars = 600

    /// The level of the part for this call, nil for no part (6.1, 6.3). `start` is the call's start as known on this Mac
    /// (nil when unknown: never qualifies for text); `noticeConfirmed` whether the person confirmed the notice of the
    /// block's `evidence_since` on this Mac.
    public static func detail(block: CallAnalysisTeamType.Block?, isPrivate: Bool, apiAllowed: Bool, start: Date?,
                              noticeConfirmed: Bool) -> Detail? {
        guard let b = block, !isPrivate else { return nil }
        switch b.policy {
        case .off: return nil
        case .scores: return .scores
        case .evidence:
            // the server takes `started_at` in whole seconds and refuses text for a call that started before
            // `evidence_since`; here the call must start after it (fails closed on the same second and on no start)
            guard let since = b.evidenceSince, let s = start, s.timeIntervalSince1970.rounded(.down) > since.timeIntervalSince1970,
                  noticeConfirmed, apiAllowed else { return .scores }
            return .evidence
        }
    }

    /// The part's body for this call, nil for no part.
    public static func part(runs: [CallAnalysisRuns.Stored], block: CallAnalysisTeamType.Block?, isPrivate: Bool, apiAllowed: Bool,
                            start: Date?, noticeConfirmed: Bool, rules: CallAnalysisPresets.File) -> [String: Any]? {
        guard let d = detail(block: block, isPrivate: isPrivate, apiAllowed: apiAllowed, start: start, noticeConfirmed: noticeConfirmed)
        else { return nil }
        return body(runs: runs, detail: d, rules: rules)
    }

    /// The body of the latest team-preset run at `detail`; nil when there is none or the server would refuse it.
    public static func body(runs: [CallAnalysisRuns.Stored], detail: Detail, rules: CallAnalysisPresets.File) -> [String: Any]? {
        guard let run = CallAnalysisRuns.shareable(runs), let preset = rules.preset(run.preset),
              let source = run.source, source.isTeamPreset, UUID(uuidString: run.id) != nil,
              let state = run.result["state"] as? String, states.contains(state) else { return nil }
        let score: Any
        if state == "scored" {
            guard let s = CallAnalysis.wholeNumber(run.result["score"]), (0...100).contains(s) else { return nil }
            score = s
        } else {
            score = NSNull()
        }
        let flags = Set(preset.criteria.filter(\.isFlag).map(\.key))
        var seen = Set<String>(), criteria: [[String: Any]] = []
        for case let c as [String: Any] in (run.result["criteria"] as? [Any]) ?? [] {
            guard let key = c["criterion"] as? String, isKey(key), !flags.contains(key), seen.insert(key).inserted else { continue }
            let level = CallAnalysis.Level(json: c["level"]).json
            let code = (c["code"] as? String).flatMap { codes.contains($0) ? $0 : nil } ?? ""
            var quotes: [[String: Any]] = []
            for case let e as [String: Any] in (c["evidence"] as? [Any]) ?? [] where quotes.count < CallAnalysis.maxEvidence {
                guard let t = e["t"] as? String, isTime(t) else { continue }
                let q = CallAnalysis.cap(CallAnalysis.words((e["quote"] as? String) ?? "", max: CallAnalysis.quoteMaxWords), maxPhraseChars)
                guard !q.isEmpty else { continue }
                quotes.append(["quote": q, "t": t])
            }
            var o: [String: Any] = ["criterion": key, "level": level, "code": code, "t": quotes.map { $0["t"] as? String ?? "" }]
            if detail == .evidence {
                o["explanation"] = CallAnalysis.explanation((c["explanation"] as? String) ?? "")
                o["evidence"] = quotes
                o["better"] = CallAnalysis.cap(CallAnalysis.words((c["better"] as? String) ?? "", max: CallAnalysis.betterMaxWords), maxPhraseChars)
            }
            criteria.append(o)
        }
        // the server takes 1 to 12 criteria (the largest preset, Sales with the longest method, has 12)
        guard !criteria.isEmpty, criteria.count <= maxCriteria else { return nil }
        return ["run_id": run.id.lowercased(), "preset": preset.key, "preset_source": source.rawValue,
                "run_at": CallAnalysisRuns.stamp(run.at), "state": state, "score": score, "criteria": criteria]
    }

    /// The parts with the analysis part appended last (after `sales`), so a server without it, or one that answers
    /// otherwise, can never hold back the other parts; `body` nil adds nothing.
    public static func appending(_ body: [String: Any]?, to parts: [(String, Data)]) -> [(String, Data)] {
        guard let body else { return parts }
        return parts + [("analysis", CallSync.json(body))]
    }

    /// What is sent: the body with `base_rev`, the rev the server answered last (0 for the first write). The change hash
    /// is of the body without it, so a new rev alone never sends the part again.
    public static func wire(_ body: [String: Any], baseRev: Int?) -> Data {
        var o = body
        o["base_rev"] = max(0, baseRev ?? 0)
        return CallSync.json(o)
    }

    /// The `rev` of an accepted PUT's answer `{"rev": n}`.
    public static func answeredRev(_ d: Data) -> Int? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let r = CallAnalysis.wholeNumber(o["rev"]), r >= 0
        else { return nil }
        return r
    }

    static func isKey(_ s: String) -> Bool { s.range(of: "^[a-z0-9][a-z0-9_.-]{0,63}$", options: .regularExpression) != nil }
    static func isTime(_ s: String) -> Bool { s.range(of: "^[0-9]{2}:[0-5][0-9]:[0-5][0-9]$", options: .regularExpression) != nil }
}

/// PB-15 A14 (6.1 item 3, 10.1 `analysis.evidence_notice`): whether the person has seen and confirmed the notice of the
/// `evidence` level on this Mac. Kept per person, per organization and per exact `evidence_since`, so a new raise to
/// `evidence` (a new `evidence_since`) needs a new confirmation; until then the person's calls sync at `scores`. The app
/// keeps it at `<app root>/state/evidence-notice.json`; the "Got it" button of A16 writes it. A file of another
/// person is never read and is replaced, not added to.
public enum CallAnalysisNotice {
    public static let file = "evidence-notice.json"
    static let version = 1

    /// The person confirmed the notice of `since` in organization `orgID`.
    public static func confirmed(_ data: Data?, userID: String, orgID: String, since: Date?) -> Bool {
        guard let since, !orgID.isEmpty else { return false }
        return entries(data, userID: userID)[orgID.lowercased()] == CallAnalysisTeamType.isoString(since)
    }

    /// The file with the person's confirmation of `since` in `orgID` added (another person's file is replaced).
    public static func confirming(_ data: Data?, userID: String, orgID: String, since: Date) -> Data? {
        guard !userID.isEmpty, !orgID.isEmpty else { return nil }
        var e = entries(data, userID: userID)
        e[orgID.lowercased()] = CallAnalysisTeamType.isoString(since)
        let o: [String: Any] = ["v": version, "user_id": userID.lowercased(), "confirmed": e]
        return try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])
    }

    // MARK: A16 the notice on Home and on the call page (6.1 "Notice, for each person", CoreChecks callAnalysisNoticePB15)

    /// One team organization whose `evidence` level the person has not confirmed yet.
    public struct Pending: Equatable, Sendable {
        public var orgID: String, since: Date
        public init(orgID: String, since: Date) { self.orgID = orgID; self.since = since }
    }

    /// The organizations the notice shows for: a team organization of `/v1/me` at `evidence` (with its `evidence_since`)
    /// that `userID` has not confirmed on this Mac. There is no way to refuse it: it shows until confirmed, and once more
    /// for each new `evidence_since`. Empty without a known person (a confirmation could never be written).
    public static func pending(_ data: Data?, me: PacenoteServer.Me?, userID: String) -> [Pending] {
        guard let me, !userID.isEmpty else { return [] }
        return me.orgs.compactMap { o in
            guard !o.isPersonal, let b = o.analysis, b.policy == .evidence, let since = b.evidenceSince,
                  !confirmed(data, userID: userID, orgID: o.id, since: since) else { return nil }
            return Pending(orgID: o.id, since: since)
        }
    }

    /// "Got it": the file with every shown organization confirmed (the notice's text names none, so one click is for
    /// all of them). nil without a person; with nothing pending, the file as it is.
    public static func confirmingAll(_ data: Data?, userID: String, _ pending: [Pending]) -> Data? {
        guard !userID.isEmpty else { return nil }
        var d = data
        for p in pending { d = confirming(d, userID: userID, orgID: p.orgID, since: p.since) }
        return d
    }

    /// The keys the notice and the 7.3 lines show (en.json and uk.json together).
    public static let keys = ["analysis.evidence_notice", "analysis.evidence_notice.ok", "analysis.sees_none",
                              "analysis.sees_scores", "analysis.sees_evidence"]

    static func entries(_ data: Data?, userID: String) -> [String: String] {
        guard let data, !userID.isEmpty, let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              (o["v"] as? Int) == version, let uid = o["user_id"] as? String, uid.lowercased() == userID.lowercased(),
              let c = o["confirmed"] as? [String: String] else { return [:] }
        return c
    }
}
