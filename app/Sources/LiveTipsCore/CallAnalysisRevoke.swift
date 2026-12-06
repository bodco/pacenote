import Foundation

/// PB-15 A15 (spec docs/specs/PB-15-call-analysis-presets.md, 6.5, 9): the whole lifecycle of a call's `analysis` part on
/// the Mac, for one sync: what to do (send the body, remove the server copy, or leave it), the request, and the answer
/// applied to the call's sync state. CallSyncService gives it the transport (CoreChecks callAnalysisRevokePB15 a stub).
///
/// - The body is CallAnalysisSync's (A14). When there is none for a positive reason (the policy is `off`, the call is
///   private, a personal space, the analysis deleted or only "For me only" runs left) and the part was sent before (its
///   hash is kept), the app sends `DELETE /v1/calls/{id}/analysis?base_rev=<rev>`. 204, 404, 405 and 410 count as done.
/// - When the Mac cannot tell (no `/v1/me`, a team organization without the block, a runs or presets file that does not
///   read, a run the server's schema would refuse) nothing is sent and nothing is removed.
/// - `rev` is the server's: an accepted PUT answers `{"rev": n}`, a DELETE `ETag: "n"` (the tombstone's rev), kept as the
///   base of the next write. A 409 `stale` carries the server's rev and run: a DELETE is sent once more on it (unless the
///   server already removed it); a PUT is sent once more only when this Mac's run is the same one or newer by run time,
///   never over a removal, and a run refused so is never sent again (`analysisRefusedRun`).
/// - The hash is forgotten, so the part is sent anew, after an accepted DELETE, after a 409 `analysis_off`, when the
///   policy epoch of the `/v1/me` block differs from the one seen with it, and when the call's `is_private` changes. On
///   a removal the hash stays until the DELETE is answered, so the epoch raised by "off" and a call made private still
///   send it.
/// - A 409 `analysis_off`, a `stale` the app may not override, and a second refusal in one sync mark the body as handled
///   (`analysisHeld`): not sent again until the body, the epoch or the privacy changes. A 409 `analysis_text_off`
///   re-reads `/v1/me` once and sends the `scores` body once; the call stays at `scores` until the epoch changes.
public enum CallAnalysisRevoke {
    /// What the part depends on for this call, read before the sync.
    public struct Call: @unchecked Sendable {
        public var runs: CallAnalysisRuns.Load
        /// The `analysis` block of the call's organization in `/v1/me`; nil for a personal space or a server without it.
        public var block: CallAnalysisTeamType.Block?
        /// `/v1/me` is known on this Mac (fetched or cached).
        public var meKnown: Bool
        /// The call's organization is the person's personal space.
        public var personal: Bool
        public var isPrivate: Bool, apiAllowed: Bool
        public var start: Date?
        public var noticeConfirmed: Bool
        public var rules: CallAnalysisPresets.File
        public init(runs: CallAnalysisRuns.Load, block: CallAnalysisTeamType.Block?, meKnown: Bool, personal: Bool, isPrivate: Bool,
                    apiAllowed: Bool, start: Date?, noticeConfirmed: Bool, rules: CallAnalysisPresets.File) {
            self.runs = runs; self.block = block; self.meKnown = meKnown; self.personal = personal; self.isPrivate = isPrivate
            self.apiAllowed = apiAllowed; self.start = start; self.noticeConfirmed = noticeConfirmed; self.rules = rules
        }
    }

    /// `put` with the body as hashed (without `base_rev`); `remove` the server copy if one was sent; `keep` as it is.
    public enum Intent: Equatable { case keep, remove, put(Data) }

    public enum Result: Equatable { case done, failed(String), deletedElsewhere }

    /// The transport: method, path with its query, body; answers the body, the status and the headers (lowercased names).
    public typealias Send = (_ method: String, _ path: String, _ body: Data?) async throws -> (Data, Int, [String: String])

    /// What this call's part should be now. `scoresOnly`: the server refused text for this call (`analysis_text_off`).
    public static func intent(_ c: Call, scoresOnly: Bool) -> Intent {
        if c.isPrivate { return .remove }
        let runs: [CallAnalysisRuns.Stored]
        switch c.runs {
        case .unreadable: return .keep
        case .missing: runs = []
        case .runs(let r): runs = r
        }
        guard c.meKnown else { return .keep }
        guard let b = c.block else { return c.personal ? .remove : .keep }
        if b.policy == .off { return .remove }
        guard CallAnalysisRuns.shareable(runs) != nil else { return .remove }
        guard !c.rules.presets.isEmpty,
              var d = CallAnalysisSync.detail(block: b, isPrivate: false, apiAllowed: c.apiAllowed, start: c.start,
                                              noticeConfirmed: c.noticeConfirmed) else { return .keep }
        if scoresOnly { d = .scores }
        guard let body = CallAnalysisSync.body(runs: runs, detail: d, rules: c.rules) else { return .keep }
        return .put(CallSync.json(body))
    }

    /// The epoch or the privacy moved since the part's state was kept: what the server holds may be gone (an off and on
    /// again, a purge, a call made private), so a body is sent anew. On a removal the hash stays for the DELETE.
    static func reconcile(_ st: inout CallSync.State, epoch: Int?, isPrivate: Bool, hasBody: Bool) {
        let epochMoved = epoch != nil && st.analysisEpoch != nil && st.analysisEpoch != epoch
        if epochMoved || st.analysisPrivate != isPrivate {
            st.analysisHeld = nil; st.analysisScoresOnly = false
            if hasBody { st.hashes["analysis"] = nil }
        }
        if let epoch { st.analysisEpoch = epoch }
        st.analysisPrivate = isPrivate
    }

    /// One sync of the part. Throws only what `send` throws (no network, a held request).
    public static func run(_ c: Call, state st: inout CallSync.State, callID: String, orgID: String, send: Send,
                           refresh: () async -> Call?) async throws -> Result {
        let path = "/v1/calls/\(callID)/analysis"
        let first = intent(c, scoresOnly: st.analysisScoresOnly)
        if case .keep = first { return .done }
        var hasBody = false
        if case .put = first { hasBody = true }
        reconcile(&st, epoch: c.block?.epoch, isPrivate: c.isPrivate, hasBody: hasBody)
        switch intent(c, scoresOnly: st.analysisScoresOnly) {
        case .keep:
            return .done
        case .remove:
            guard st.hashes["analysis"] != nil else { return .done }
            return try await delete(&st, path: path, orgID: orgID, send: send, again: true)
        case .put(let body):
            let h = CallSync.hash(body)
            if st.hashes["analysis"] == h || st.analysisHeld == h { return .done }
            // a run the server refused as older (or removed there) never goes again, at any level or epoch
            if let refused = st.analysisRefusedRun, refused == runID(body) { return .done }
            return try await put(body, &st, call: c, path: path, orgID: orgID, send: send, refresh: refresh, staleAgain: true, textAgain: true)
        }
    }

    static func put(_ body: Data, _ st: inout CallSync.State, call c: Call, path: String, orgID: String, send: Send,
                    refresh: () async -> Call?, staleAgain: Bool, textAgain: Bool) async throws -> Result {
        let h = CallSync.hash(body)
        let (d, code, headers) = try await send("PUT", path + CallSync.orgQuery(orgID), wire(body, baseRev: st.analysisRev))
        switch code {
        case 200, 201:
            st.hashes["analysis"] = h
            st.analysisRev = CallAnalysisSync.answeredRev(d) ?? etag(headers) ?? st.analysisRev
            st.analysisHeld = nil
            return .done
        case 404, 405: return .done                     // a server before S3 (CallSync.partMissing)
        case 410: return .deletedElsewhere
        case 409:
            let p = Problem(d)
            switch p.detail {
            case "analysis_off":
                // the server holds none and takes none: handled until the policy, the privacy or the body changes
                st.hashes["analysis"] = nil; st.analysisHeld = h
                return .done
            case "analysis_text_off":
                st.analysisScoresOnly = true
                guard textAgain, let again = await refresh() else { st.analysisHeld = h; return .done }
                if let e = again.block?.epoch { st.analysisEpoch = e }
                switch intent(again, scoresOnly: true) {
                case .put(let scores):
                    if st.hashes["analysis"] == CallSync.hash(scores) { return .done }
                    return try await put(scores, &st, call: again, path: path, orgID: orgID, send: send, refresh: refresh,
                                         staleAgain: staleAgain, textAgain: false)
                case .remove:
                    guard st.hashes["analysis"] != nil else { st.analysisHeld = h; return .done }
                    return try await delete(&st, path: path, orgID: orgID, send: send, again: true)
                case .keep:
                    st.analysisHeld = h; return .done
                }
            case "stale":
                guard let rev = p.rev else { return .failed(p.text(code)) }
                st.analysisRev = rev
                let mine = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] ?? [:]
                let myID = runID(body), myAt = CallAnalysisTeamType.serverDate(mine["run_at"])
                let theirAt = CallAnalysisTeamType.serverDate(p.runAt)
                let same = myID != nil && myID == p.runID?.lowercased()
                var newer = false
                if let a = myAt, let b = theirAt { newer = a > b }
                if staleAgain, !p.deleted, same || newer {
                    return try await put(body, &st, call: c, path: path, orgID: orgID, send: send, refresh: refresh,
                                         staleAgain: false, textAgain: textAgain)
                }
                // the server's run is newer, or the analysis was removed there: this run never brings it back (kept by run
                // id, so neither a new epoch nor another level sends it again)
                st.analysisHeld = h; st.analysisRefusedRun = myID
                return .done
            default:
                return .failed(p.text(code))
            }
        default:
            return .failed(Problem(d).text(code))
        }
    }

    static func delete(_ st: inout CallSync.State, path: String, orgID: String, send: Send, again: Bool) async throws -> Result {
        let q = CallSync.orgQuery(orgID)
        let base = max(0, st.analysisRev ?? 0)
        let (d, code, headers) = try await send("DELETE", path + (q.isEmpty ? "?" : q + "&") + "base_rev=\(base)", nil)
        func done() -> Result { st.hashes["analysis"] = nil; st.analysisHeld = nil; return .done }
        switch code {
        case 200, 204:
            st.analysisRev = etag(headers) ?? st.analysisRev
            return done()
        case 404, 405, 410: return done()       // never stored or purged, an older server, the call gone
        case 409:
            let p = Problem(d)
            guard p.detail == "stale", let rev = p.rev else { return .failed(p.text(code)) }
            st.analysisRev = rev
            if p.deleted { return done() }
            guard again else { return .failed(p.text(code)) }
            return try await delete(&st, path: path, orgID: orgID, send: send, again: false)
        default:
            return .failed(Problem(d).text(code))
        }
    }

    /// What is sent: the body with `base_rev` (CallAnalysisSync.wire); the hash stays of the body without it.
    static func wire(_ body: Data, baseRev: Int?) -> Data {
        let o = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] ?? [:]
        return CallAnalysisSync.wire(o, baseRev: baseRev)
    }

    /// The body's run id, lowercased.
    static func runID(_ body: Data) -> String? {
        (((try? JSONSerialization.jsonObject(with: body)) as? [String: Any])?["run_id"] as? String)?.lowercased()
    }

    /// The rev in an `ETag: "n"` (or `W/"n"`).
    static func etag(_ headers: [String: String]) -> Int? {
        guard let v = headers["etag"] else { return nil }
        let digits = v.replacingOccurrences(of: "W/", with: "").trimmingCharacters(in: CharacterSet(charactersIn: "\" "))
        guard let n = Int(digits), n >= 0 else { return nil }
        return n
    }

    /// A problem answer: its `detail` and, for `stale`, the server's rev and run (keys and times only).
    struct Problem {
        var detail = "", rev: Int?, deleted = false, runID: String?, runAt: String?
        init(_ d: Data) {
            guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return }
            detail = (o["detail"] as? String) ?? ""
            rev = CallAnalysis.wholeNumber(o["rev"]).flatMap { $0 >= 0 ? $0 : nil }
            deleted = (o["deleted"] as? Bool) ?? false
            runID = o["run_id"] as? String; runAt = o["run_at"] as? String
        }
        func text(_ code: Int) -> String { detail.isEmpty ? "HTTP \(code)" : String(detail.prefix(160)) }
    }
}
