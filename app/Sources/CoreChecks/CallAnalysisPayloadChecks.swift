import Foundation
import LiveTipsCore

/// PB-15 A12 (spec docs/specs/PB-15-call-analysis-presets.md, 6.4, 9, Decision 15 (a)): the `sales` half of
/// callAnalysisPayloadPB15. The bodies are captured at the Core seam the sync uses for every part (salesBody, json,
/// changed, sendInOrder); the parts list itself is built in CallSyncService (app target). The all-parts capture with
/// the `analysis` part at `off`, `scores` and `evidence` is A14's half (callAnalysisPayloadAnalysisPB15, called below). The sales body takes no policy input: it is the
/// same at every level, so one capture covers all three. Proves: no `quote` key at any depth of any captured body, no
/// 3-word run of the call's words, each criterion carries exactly `key`, `score` and `t`; a Regular call sends no sales
/// part; a server copy that still holds quotes (an older app, before the server's S5 migration) reads back without
/// them on the Team tab; the changed body makes the next sync overwrite a server copy that held quotes.
func callAnalysisPayloadPB15() {
    // a fixture transcript and a Sales scorecard whose quotes are lines of it
    let transcript = [
        "[00:01:10] Mike: our budget for the pilot is approved by the board this quarter",
        "[00:02:30] Emily: the reporting takes two people a full day every week",
        "[00:04:12] Mike: if security signs off we can start in January",
    ]
    func line(_ i: Int) -> String { String(transcript[i].split(separator: ":", maxSplits: 3).last ?? "").trimmingCharacters(in: .whitespaces) }
    let sales: [String: Any] = [
        "method": "bant", "plan": ["budget", "need", "timeline"],
        "criteria": [["criterion": "budget", "state": "known", "what": "Pilot budget approved", "quote": line(0), "t": "00:01:10"],
                     ["criterion": "need", "state": "partial", "what": "Reporting is slow", "quote": line(1), "t": "00:02:30"],
                     ["criterion": "timeline", "state": "known", "what": "January start", "quote": line(2), "t": "00:04:12"],
                     ["criterion": "authority", "state": "unknown", "skip": true]],
        "next_step": ["what": "Security review with Emily", "due": "Friday", "owner": "Mike"],
    ]
    let words = transcript.flatMap { l -> [String] in
        let text = String(l.split(separator: ":", maxSplits: 3).last ?? "")
        return text.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
    }
    let runs = Set((0..<max(0, words.count - 2)).map { words[$0...($0 + 2)].joined(separator: " ") })

    func keysDeep(_ v: Any) -> [String] {
        if let o = v as? [String: Any] { return o.flatMap { [$0.key] + keysDeep($0.value) } }
        if let a = v as? [Any] { return a.flatMap(keysDeep) }
        return []
    }
    func hasRun(_ d: Data) -> String? {
        let w = (String(data: d, encoding: .utf8) ?? "").lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
        return (0..<max(0, w.count - 2)).map { w[$0...($0 + 2)].joined(separator: " ") }.first(where: runs.contains)
    }
    final class Box: @unchecked Sendable { var bodies: [String: Data] = [:] }
    /// The bodies a sync PUTs for these parts with this state, captured through the sync's own send order.
    func capture(_ parts: [(String, Data)], _ st: CallSync.State) -> [String: Data] {
        let changed = CallSync.changed(parts, state: st)
        let bodies = Dictionary(changed.map { ($0.0, $0.1) }, uniquingKeysWith: { a, _ in a })
        let sem = DispatchSemaphore(value: 0), box = Box()
        Task.detached {
            _ = await CallSync.sendInOrder(changed.map { $0.0 }, allowed: { true }) { name in box.bodies[name] = bodies[name]; return true }
            sem.signal()
        }
        sem.wait()
        return box.bodies
    }
    func salesParts(_ file: [String: Any]?, isPrivate: Bool = false) -> [(String, Data)] {
        CallSync.salesBody(file.map(CallSync.json), isPrivate: isPrivate).map { [("sales", CallSync.json($0))] } ?? []
    }

    // a Sales call: one sales PUT, no quote anywhere, no 3-word run of the call, criteria with key, score and t only
    let captured = capture(salesParts(sales), CallSync.State())
    expect(Array(captured.keys) == ["sales"], "PB-15 A12: a Sales call PUTs its sales part \(Array(captured.keys))")
    for (name, body) in captured {
        let o = ((try? JSONSerialization.jsonObject(with: body)) as? [String: Any]) ?? [:]
        expect(!keysDeep(o).contains("quote"), "PB-15 A12: no quote key in the \(name) body")
        expect(hasRun(body) == nil, "PB-15 A12: no 3-word run of the transcript in the \(name) body (\(hasRun(body) ?? ""))")
        let crit = (o["criteria"] as? [[String: Any]]) ?? []
        expect(crit.count == 4 && crit.allSatisfy { Set($0.keys) == ["key", "score", "t"] },
               "PB-15 A12: each criterion sends key, score and t only \(crit.map { $0.keys.sorted() })")
        expect(crit.map { $0["t"] as? String } == ["00:01:10", "00:02:30", "00:04:12", ""] && crit.last?["score"] is NSNull,
               "PB-15 A12: the times stay, N/A as null")
    }
    // a Regular call (no sales file) and a private Sales call: no sales part at all
    expect(capture(salesParts(nil), CallSync.State()).isEmpty, "PB-15 A12: a Regular call sends no sales part")
    expect(capture(salesParts(sales, isPrivate: true), CallSync.State()).isEmpty, "PB-15 A12: a private call sends no sales part")

    // the server copy that held quotes (what an app before A12 sent) is overwritten on the next sync: the hash differs
    guard let body = CallSync.salesBody(CallSync.json(sales), isPrivate: false) else { expect(false, "PB-15 A12: a sales body"); return }
    var old = body
    let quotes = SalesScore.card(sales).rows.map(\.quote)
    old["criteria"] = ((body["criteria"] as? [[String: Any]]) ?? []).enumerated().map { i, c -> [String: Any] in
        var c = c; c["quote"] = i < quotes.count ? quotes[i] : ""; return c
    }
    var st = CallSync.State()
    st.hashes["sales"] = CallSync.hash(CallSync.json(old))
    expect(Array(capture(salesParts(sales), st).keys) == ["sales"], "PB-15 A12: the next sync overwrites a server copy with quotes")
    st.hashes["sales"] = CallSync.hash(CallSync.json(body))
    expect(capture(salesParts(sales), st).isEmpty, "PB-15 A12: an unchanged body is not sent again")

    // the Team tab: a server copy that still holds quotes shows times without them; the person's own card keeps them
    let back = SalesScore.fromTeam(old)
    expect(back?.rows.allSatisfy { $0.quote.isEmpty } == true && back?.rows.map(\.t) == ["00:01:10", "00:02:30", "00:04:12", ""],
           "PB-15 A12: the Team tab's Sales card reads no quotes, keeps the times")
    expect(SalesScore.card(sales).rows.first?.quote == line(0), "PB-15 A12: the person's own Sales card keeps its quotes")

    // PB-15 A14: the `analysis` half (CallAnalysisSyncChecks.swift)
    callAnalysisPayloadAnalysisPB15()
}
