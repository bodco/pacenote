import Foundation
import LiveTipsCore

/// PB-15 A15 (spec docs/specs/PB-15-call-analysis-presets.md, 6.5, 9): callAnalysisRevokePB15. The whole step of the
/// `analysis` part (what to do, the request, the answer applied to the call's sync state) is CallAnalysisRevoke in Core;
/// CallSyncService only gives it the transport. A stub transport records every request and answers from a script, and
/// each case runs the sync twice to prove the second pass sends nothing more.
/// Proves: from a synced `scores` or `evidence` state, the policy switched to `off`, the call made private and the analysis
/// deleted each send one DELETE with the stored server `rev` as `base_rev` and then nothing; 204 (rev from the ETag), 404,
/// 405 and 410 on DELETE count as done; a 409 `analysis_off` or `stale` is handled without a retry loop; a lowering from
/// `evidence` to `scores` sends one PUT of the `scores` body; a 409 `analysis_text_off` re-reads `/v1/me` once and sends the
/// `scores` body once; a changed epoch or `is_private` sends the part anew, an unchanged epoch sends nothing; and nothing is
/// removed when the Mac cannot tell (no `/v1/me`, a team organization without the block, a runs file that does not read).
func callAnalysisRevokePB15() {
    typealias R = CallAnalysisRevoke
    typealias Block = CallAnalysisTeamType.Block
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A15: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    func run(_ id: String, at: String, level: Int = 2, source: String = "team") -> [String: Any] {
        ["id": id, "at": at, "preset": "regular", "preset_source": source, "route": "claude", "model": "m",
         "result": ["criteria": [["criterion": "goal", "level": level, "code": "", "explanation": "Mike named the goal at the start.",
                                  "evidence": [["quote": "the goal today is to agree the pilot", "t": "00:00:20"]], "better": ""]],
                    "summary": "s", "went_well": [], "next_time": [], "state": "scored", "score": level == 2 ? 100 : 50]]
    }
    let runID = "22222222-2222-2222-2222-222222222222", runAt = "2026-12-03T10:30:00Z"
    let runs = CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": [run(runID, at: runAt)]])) ?? []
    expect(runs.count == 1 && runs.first?.shareable == true, "PB-15 A15: the fixture run reads")
    // a "For me only" re-analysis (person_choice) is never the shareable run (5.2, 7.3)
    let forMeOnly = CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": [run("33333333-3333-3333-3333-333333333333", at: "2026-12-04T11:00:00Z",
                                                                                       source: "person_choice")]])) ?? []
    expect(forMeOnly.count == 1 && forMeOnly.first?.shareable == false, "PB-15 A15: the For me only fixture run reads and is not shareable")
    let newer = CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": [run("44444444-4444-4444-4444-444444444444", at: "2026-12-05T09:00:00Z", level: 1)]])) ?? []

    let org = "11111111-1111-1111-1111-111111111111", callID = "55555555-5555-5555-5555-555555555555"
    let since = Date(timeIntervalSince1970: 1_796_000_000), start = since.addingTimeInterval(3 * 86400)
    func block(_ p: CallAnalysisTeamType.Policy, epoch: Int = 2) -> Block {
        Block(preset: "regular", source: "team", policy: p, evidenceSince: since, epoch: epoch)
    }
    func call(_ b: Block?, runs r: CallAnalysisRuns.Load = .runs(runs), isPrivate: Bool = false, meKnown: Bool = true,
              personal: Bool = false) -> R.Call {
        R.Call(runs: r, block: b, meKnown: meKnown, personal: personal, isPrivate: isPrivate, apiAllowed: true, start: start,
               noticeConfirmed: true, rules: rules)
    }
    func body(_ c: R.Call) -> Data? { if case .put(let d) = R.intent(c, scoresOnly: false) { return d }; return nil }
    guard let scoresBody = body(call(block(.scores))), let evidenceBody = body(call(block(.evidence))) else {
        expect(false, "PB-15 A15: the scores and evidence bodies build"); return
    }
    expect(scoresBody != evidenceBody && !(String(data: scoresBody, encoding: .utf8) ?? "").contains("explanation"),
           "PB-15 A15: the scores body has no text, the evidence body has")

    /// A synced state: the part was sent at `level` with the server's rev 3 at epoch 2.
    func synced(_ b: Data) -> CallSync.State {
        var s = CallSync.State(); s.callID = callID; s.orgID = org
        s.hashes["analysis"] = CallSync.hash(b); s.analysisRev = 3; s.analysisEpoch = 2
        return s
    }

    struct Req { let method: String, path: String, body: [String: Any]? }
    final class Stub: @unchecked Sendable {
        var answers: [(Int, String, [String: String])] = []
        var sent: [Req] = []
        var refreshes = 0
    }
    /// One sync of the part with the stub; the answers are used in order, then 500.
    func sync(_ c: R.Call, _ st: inout CallSync.State, _ stub: Stub, refreshed: R.Call? = nil) -> R.Result {
        final class Box: @unchecked Sendable { var st = CallSync.State(); var r: R.Result = .failed("not run") }
        let box = Box(); box.st = st
        let sem = DispatchSemaphore(value: 0)
        Task.detached {
            var s = box.st
            box.r = (try? await R.run(c, state: &s, callID: callID, orgID: org, send: { m, p, b in
                stub.sent.append(Req(method: m, path: p, body: b.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }))
                let a = stub.answers.isEmpty ? (500, "", [:]) : stub.answers.removeFirst()
                return (Data(a.1.utf8), a.0, a.2)
            }, refresh: { stub.refreshes += 1; return refreshed })) ?? .failed("threw")
            box.st = s
            sem.signal()
        }
        sem.wait()
        st = box.st
        return box.r
    }
    let base = "/v1/calls/\(callID)/analysis"

    // 1. revoke from a synced scores or evidence state: one DELETE with base_rev = the stored rev, then nothing
    for (lvl, b) in [("scores", scoresBody), ("evidence", evidenceBody)] {
        let cases: [(String, R.Call)] = [
            ("policy off", call(block(.off, epoch: 3))),
            ("call made private", call(block(lvl == "scores" ? .scores : .evidence), isPrivate: true)),
            ("analysis deleted", call(block(lvl == "scores" ? .scores : .evidence), runs: .missing)),
            ("only For me only runs left", call(block(.scores), runs: .runs(forMeOnly))),
            ("no runs left", call(block(.scores), runs: .runs([]))),
            ("call moved to the personal space", call(nil, personal: true)),
        ]
        for (what, c) in cases {
            var st = synced(b); let stub = Stub(); stub.answers = [(204, "", ["etag": "\"4\""])]
            let r = sync(c, &st, stub)
            expect(r == .done && stub.sent.count == 1 && stub.sent.first?.method == "DELETE"
                   && stub.sent.first?.path == base + "?org_id=\(org)&base_rev=3" && stub.sent.first?.body == nil,
                   "PB-15 A15 \(lvl): \(what) sends one DELETE with base_rev 3: \(stub.sent.map { $0.method + " " + $0.path })")
            expect(st.hashes["analysis"] == nil && st.analysisRev == 4, "PB-15 A15 \(lvl): \(what) forgets the hash and keeps the tombstone's rev")
            let again = Stub()
            expect(sync(c, &st, again) == .done && again.sent.isEmpty, "PB-15 A15 \(lvl): \(what) sends nothing more")
        }
    }
    // a 204 without an ETag keeps the rev it had
    do {
        var st = synced(scoresBody); let stub = Stub(); stub.answers = [(204, "", [:])]
        _ = sync(call(block(.off)), &st, stub)
        expect(st.hashes["analysis"] == nil && st.analysisRev == 3, "PB-15 A15: a 204 without an ETag keeps the stored rev")
    }

    // 2. 404, 405 and 410 on DELETE count as done; a server error keeps the hash for the next sync (one request a sync)
    for code in [404, 405, 410] {
        var st = synced(scoresBody); let stub = Stub(); stub.answers = [(code, "", [:])]
        let r = sync(call(block(.off, epoch: 3)), &st, stub)
        expect(r == .done && stub.sent.count == 1 && st.hashes["analysis"] == nil && !st.deletedElsewhere && st.callID == callID,
               "PB-15 A15: \(code) on DELETE counts as done, the call itself is untouched")
        let again = Stub()
        expect(sync(call(block(.off, epoch: 3)), &st, again) == .done && again.sent.isEmpty, "PB-15 A15: after \(code) nothing more")
    }
    do {
        var st = synced(scoresBody); let stub = Stub(); stub.answers = [(503, #"{"detail": "busy"}"#, [:])]
        let r = sync(call(block(.off, epoch: 3)), &st, stub)
        expect(r == .failed("busy") && stub.sent.count == 1 && st.hashes["analysis"] != nil, "PB-15 A15: a failed DELETE keeps the hash, one request")
        let next = Stub(); next.answers = [(204, "", ["etag": "\"4\""])]
        expect(sync(call(block(.off, epoch: 3)), &st, next) == .done && next.sent.count == 1 && st.hashes["analysis"] == nil,
               "PB-15 A15: the next sync sends the DELETE again")
    }

    // 3. 409 stale on DELETE: the server's rev from the answer, at most one more DELETE; a tombstone there is done
    do {
        var st = synced(scoresBody); let stub = Stub()
        stub.answers = [(409, #"{"detail": "stale", "rev": 6, "deleted": false, "run_id": "\#(runID)", "run_at": "2026-12-03T10:30:00+00:00"}"#, [:]),
                        (204, "", ["etag": "\"7\""])]
        let r = sync(call(block(.off, epoch: 3)), &st, stub)
        expect(r == .done && stub.sent.map(\.path) == [base + "?org_id=\(org)&base_rev=3", base + "?org_id=\(org)&base_rev=6"]
               && st.hashes["analysis"] == nil && st.analysisRev == 7, "PB-15 A15: stale on DELETE retries once with the server's rev")
        var st2 = synced(scoresBody); let twice = Stub()
        twice.answers = [(409, #"{"detail": "stale", "rev": 6, "deleted": false}"#, [:]), (409, #"{"detail": "stale", "rev": 8, "deleted": false}"#, [:])]
        let r2 = sync(call(block(.off, epoch: 3)), &st2, twice)
        expect(twice.sent.count == 2 && r2 != .done && st2.analysisRev == 8, "PB-15 A15: a second stale stops the sync, no loop")
        var st3 = synced(scoresBody); let gone = Stub()
        gone.answers = [(409, #"{"detail": "stale", "rev": 5, "deleted": true, "run_id": null, "run_at": null}"#, [:])]
        expect(sync(call(block(.off, epoch: 3)), &st3, gone) == .done && gone.sent.count == 1 && st3.hashes["analysis"] == nil
               && st3.analysisRev == 5, "PB-15 A15: stale on a tombstone: already removed, done")
    }

    // 4. 409 analysis_off on PUT: no retry, not now and not on the next sync with the same policy and call
    do {
        var st = CallSync.State(); st.callID = callID; st.orgID = org
        let stub = Stub(); stub.answers = [(409, #"{"detail": "analysis_off"}"#, [:])]
        let r = sync(call(block(.scores)), &st, stub)
        expect(r == .done && stub.sent.count == 1 && stub.sent.first?.method == "PUT" && st.hashes["analysis"] == nil,
               "PB-15 A15: analysis_off is handled, the hash forgotten, no error")
        let again = Stub()
        expect(sync(call(block(.scores)), &st, again) == .done && again.sent.isEmpty, "PB-15 A15: after analysis_off the same call and policy send nothing")
        let epochMoved = Stub(); epochMoved.answers = [(200, #"{"rev": 1}"#, [:])]
        expect(sync(call(block(.scores, epoch: 3)), &st, epochMoved) == .done && epochMoved.sent.count == 1 && st.analysisRev == 1,
               "PB-15 A15: a new epoch after analysis_off sends the part again")
    }

    // 5. 409 stale on PUT: the answer carries the server's state; resend once only when our run is newer, never a removed one
    do {
        func stale(_ deleted: Bool, _ id: String?, _ at: String?) -> String {
            let i = id.map { "\"\($0)\"" } ?? "null", a = at.map { "\"\($0)\"" } ?? "null"
            return #"{"detail": "stale", "rev": 9, "deleted": \#(deleted), "run_id": \#(i), "run_at": \#(a)}"#
        }
        let cases: [(String, String, [(Int, String, [String: String])], Int, Bool)] = [
            ("the server's run is newer", stale(false, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "2026-12-04T08:00:00+00:00"), [], 1, false),
            ("our run is newer", stale(false, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "2026-12-01T08:00:00+00:00"), [(200, #"{"rev": 10}"#, [:])], 2, true),
            ("the same run", stale(false, runID, "2026-12-03T10:30:00+00:00"), [(200, #"{"rev": 10}"#, [:])], 2, true),
            ("a tombstone", stale(true, nil, nil), [], 1, false),
        ]
        for (what, answer, more, count, stored) in cases {
            var st = synced(evidenceBody); st.analysisRev = 2
            let stub = Stub(); stub.answers = [(409, answer, [:])] + more
            let r = sync(call(block(.scores)), &st, stub)
            expect(r == .done && stub.sent.count == count && (stored ? st.hashes["analysis"] == CallSync.hash(scoresBody) : st.hashes["analysis"] != CallSync.hash(scoresBody)),
                   "PB-15 A15: stale on PUT, \(what): \(stub.sent.count) requests")
            if count == 2 { expect(stub.sent.last?.body?["base_rev"] as? Int == 9 && st.analysisRev == 10, "PB-15 A15: \(what) resends on the server's rev") }
            let again = Stub()
            expect(sync(call(block(.scores)), &st, again) == .done && again.sent.isEmpty, "PB-15 A15: stale on PUT, \(what): nothing more")
            if !stored {
                // a refused run stays refused: not with a new epoch, not at another level
                let epochMoved = Stub(), raised = Stub()
                expect(sync(call(block(.scores, epoch: 3)), &st, epochMoved) == .done && epochMoved.sent.isEmpty
                       && sync(call(block(.evidence, epoch: 4)), &st, raised) == .done && raised.sent.isEmpty,
                       "PB-15 A15: stale on PUT, \(what): the refused run never goes again")
            }
        }
        // a run made after the delete goes on the tombstone's rev
        var st = synced(evidenceBody); st.analysisRev = 2
        let stub = Stub(); stub.answers = [(409, stale(true, nil, nil), [:])]
        _ = sync(call(block(.scores)), &st, stub)
        let fresh = Stub(); fresh.answers = [(200, #"{"rev": 10}"#, [:])]
        expect(sync(call(block(.scores), runs: .runs(newer)), &st, fresh) == .done && fresh.sent.count == 1
               && fresh.sent.first?.body?["base_rev"] as? Int == 9 && st.analysisRev == 10, "PB-15 A15: a newer run goes on the tombstone's rev")
    }

    // 6. lowering from evidence to scores: one PUT of the scores body, no text, then nothing
    do {
        var st = synced(evidenceBody); let stub = Stub(); stub.answers = [(200, #"{"rev": 4}"#, [:])]
        let r = sync(call(block(.scores, epoch: 3)), &st, stub)
        let crit = (stub.sent.first?.body?["criteria"] as? [[String: Any]]) ?? []
        expect(r == .done && stub.sent.count == 1 && stub.sent.first?.method == "PUT" && stub.sent.first?.path == base + "?org_id=\(org)"
               && stub.sent.first?.body?["base_rev"] as? Int == 3 && !crit.isEmpty
               && crit.allSatisfy { $0["explanation"] == nil && $0["evidence"] == nil && $0["better"] == nil },
               "PB-15 A15: lowering to scores sends one PUT of the scores body")
        expect(st.hashes["analysis"] == CallSync.hash(scoresBody) && st.analysisRev == 4 && st.analysisEpoch == 3, "PB-15 A15: the scores body is remembered")
        let again = Stub()
        expect(sync(call(block(.scores, epoch: 3)), &st, again) == .done && again.sent.isEmpty, "PB-15 A15: after lowering nothing more")
    }

    // 7. 409 analysis_text_off: one re-read of /v1/me, one PUT of the scores body, and not again on the next sync
    do {
        var st = synced(scoresBody)
        st.hashes["analysis"] = nil
        let stub = Stub(); stub.answers = [(409, #"{"detail": "analysis_text_off"}"#, [:]), (200, #"{"rev": 4}"#, [:])]
        let r = sync(call(block(.evidence)), &st, stub, refreshed: call(block(.evidence)))
        let first = (stub.sent.first?.body?["criteria"] as? [[String: Any]]) ?? [], second = (stub.sent.last?.body?["criteria"] as? [[String: Any]]) ?? []
        expect(r == .done && stub.sent.count == 2 && stub.refreshes == 1 && first.first?["explanation"] != nil
               && second.allSatisfy { $0["explanation"] == nil && $0["evidence"] == nil && $0["better"] == nil },
               "PB-15 A15: analysis_text_off re-reads /v1/me once and sends the scores body once")
        let again = Stub()
        expect(sync(call(block(.evidence)), &st, again) == .done && again.sent.isEmpty && again.refreshes == 0,
               "PB-15 A15: the next sync keeps the scores body, no text PUT again")
        var st2 = synced(scoresBody); st2.hashes["analysis"] = nil
        let twice = Stub(); twice.answers = [(409, #"{"detail": "analysis_text_off"}"#, [:]), (409, #"{"detail": "analysis_text_off"}"#, [:])]
        _ = sync(call(block(.evidence)), &st2, twice, refreshed: call(block(.evidence)))
        expect(twice.sent.count == 2 && twice.refreshes == 1, "PB-15 A15: a second analysis_text_off stops, no loop")
        var st3 = synced(scoresBody); st3.hashes["analysis"] = nil
        let off = Stub(); off.answers = [(409, #"{"detail": "analysis_text_off"}"#, [:])]
        _ = sync(call(block(.evidence)), &st3, off, refreshed: call(block(.off, epoch: 3)))
        expect(off.sent.count == 1 && off.refreshes == 1, "PB-15 A15: the re-read says off: no scores PUT")
        var st4 = synced(scoresBody); st4.hashes["analysis"] = nil
        let none = Stub(); none.answers = [(409, #"{"detail": "analysis_text_off"}"#, [:])]
        _ = sync(call(block(.evidence)), &st4, none, refreshed: nil)
        expect(none.sent.count == 1 && none.refreshes == 1, "PB-15 A15: /v1/me not read again: nothing more now")
    }

    // 8. the epoch: unchanged sends nothing; changed (an off and on again missed by this Mac) sends the part anew
    do {
        var st = synced(scoresBody); let same = Stub()
        expect(sync(call(block(.scores)), &st, same) == .done && same.sent.isEmpty, "PB-15 A15: an unchanged epoch sends nothing")
        let moved = Stub(); moved.answers = [(200, #"{"rev": 1}"#, [:])]
        expect(sync(call(block(.scores, epoch: 4)), &st, moved) == .done && moved.sent.count == 1 && moved.sent.first?.method == "PUT"
               && moved.sent.first?.body?["base_rev"] as? Int == 3, "PB-15 A15: a changed epoch sends the part anew on the stored rev")
        let after = Stub()
        expect(sync(call(block(.scores, epoch: 4)), &st, after) == .done && after.sent.isEmpty, "PB-15 A15: then nothing more")
        // off and on again on this Mac: DELETE at off, PUT at on
        var st2 = synced(scoresBody)
        let offStub = Stub(); offStub.answers = [(204, "", ["etag": "\"4\""])]
        _ = sync(call(block(.off, epoch: 3)), &st2, offStub)
        let onStub = Stub(); onStub.answers = [(200, #"{"rev": 5}"#, [:])]
        expect(sync(call(block(.scores, epoch: 4)), &st2, onStub) == .done && onStub.sent.count == 1
               && onStub.sent.first?.body?["base_rev"] as? Int == 4 && st2.analysisRev == 5, "PB-15 A15: off then on again sends the part on the tombstone's rev")
    }

    // 9. is_private: a DELETE that failed while private still leaves the part to be sent anew once the call is not private
    do {
        var st = synced(scoresBody); let priv = Stub(); priv.answers = [(503, "", [:])]
        _ = sync(call(block(.scores), isPrivate: true), &st, priv)
        expect(priv.sent.count == 1 && priv.sent.first?.method == "DELETE" && st.hashes["analysis"] != nil, "PB-15 A15: private, the DELETE failed")
        let pub = Stub(); pub.answers = [(200, #"{"rev": 5}"#, [:])]
        expect(sync(call(block(.scores)), &st, pub) == .done && pub.sent.count == 1 && pub.sent.first?.method == "PUT",
               "PB-15 A15: not private again: the server removed it itself, the part is sent anew")
        let again = Stub()
        expect(sync(call(block(.scores)), &st, again) == .done && again.sent.isEmpty, "PB-15 A15: then nothing more")
    }

    // 10. the Mac cannot tell: no request, the hash stays
    let unknown: [(String, R.Call)] = [
        ("no /v1/me", call(nil, meKnown: false)),
        ("a team organization without the block", call(nil)),
        ("a runs file that does not read", call(block(.scores), runs: .unreadable)),
        ("a presets file that did not read", R.Call(runs: .runs(runs), block: block(.scores), meKnown: true, personal: false, isPrivate: false,
                                                   apiAllowed: true, start: start, noticeConfirmed: true, rules: CallAnalysisPresets.parse(""))),
    ]
    for (what, c) in unknown {
        var st = synced(scoresBody); let stub = Stub()
        expect(sync(c, &st, stub) == .done && stub.sent.isEmpty && st.hashes["analysis"] == CallSync.hash(scoresBody),
               "PB-15 A15: \(what): nothing is sent or removed")
    }

    // 11. a PUT answered 410 is the call deleted elsewhere; 404 and 405 an older server; the new fields save and load
    do {
        var st = CallSync.State(); st.callID = callID; st.orgID = org
        let gone = Stub(); gone.answers = [(410, "", [:])]
        expect(sync(call(block(.scores)), &st, gone) == .deletedElsewhere, "PB-15 A15: 410 on PUT is the call deleted elsewhere")
        for code in [404, 405] {
            var s = CallSync.State(); s.callID = callID; s.orgID = org
            let old = Stub(); old.answers = [(code, "", [:])]
            expect(sync(call(block(.scores)), &s, old) == .done && s.hashes["analysis"] == nil, "PB-15 A15: \(code) on PUT is an older server")
        }
        var s = synced(scoresBody); s.analysisPrivate = true; s.analysisHeld = "h"; s.analysisScoresOnly = true; s.analysisRefusedRun = runID
        let tmp = NSTemporaryDirectory() + "pb15-a15-\(UUID().uuidString).sync.json"
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        let back = s.save(tmp) ? CallSync.State.load(tmp) : nil
        expect(back?.analysisEpoch == 2 && back?.analysisPrivate == true && back?.analysisHeld == "h" && back?.analysisScoresOnly == true
               && back?.analysisRefusedRun == runID, "PB-15 A15: the part's state survives a save and load")
        let cleared = CallSync.afterDelete(s, status: 204).0
        expect(cleared.analysisRev == nil && cleared.analysisEpoch == nil && cleared.analysisHeld == nil && !cleared.analysisScoresOnly
               && cleared.analysisRefusedRun == nil, "PB-15 A15: Delete from server forgets the part's server state")
    }
}
