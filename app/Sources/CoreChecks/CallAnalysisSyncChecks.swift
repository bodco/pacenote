import Foundation
import LiveTipsCore

/// PB-15 A14 (spec docs/specs/PB-15-call-analysis-presets.md, 6.1, 6.3, 6.5, 7.3, 9): the `analysis` half of
/// callAnalysisPayloadPB15 and callAnalysisOldServerPB15. The body the sync PUTs is built in Core (CallAnalysisSync), so
/// every byte that leaves is checked here; CallSyncService only reads the files and appends the part last.
/// Proves: at `off` no `analysis` PUT; at `scores` every string of the body is a key, enum, code, id or time (no 3-word
/// run of the call, no `explanation`, `evidence`, `better`, summary, went well, next time, hard flag or name); at
/// `evidence` the body adds only the three capped text fields, and only for a qualifying call: each non-qualifying case
/// of 6.1 (call before `evidence_since`, an unknown start, notice not confirmed or confirmed for an older
/// `evidence_since`, another person's confirmation, `apiAllowed = false`) sends the `scores` body byte for byte; a
/// private call and a call with only "For me only" runs send no part (6.3, 7.3); a "For me only" run never reaches a
/// body, the latest team-preset run does. Every other part is the same with and without the analysis. The sent body
/// carries the server's `rev` as `base_rev`, which is not part of the change hash.
func callAnalysisPayloadAnalysisPB15() {
    typealias Sync = CallAnalysisSync
    typealias Block = CallAnalysisTeamType.Block
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let text = try? String(contentsOf: repo.appendingPathComponent("rules/call-analysis.yaml"), encoding: .utf8) else {
        expect(false, "PB-15 A14: rules/call-analysis.yaml not found"); return
    }
    let rules = CallAnalysisPresets.parse(text)

    let transcript = [
        "[00:00:20] Mike: tell me about the last project where you had to lead a team through a hard deadline",
        "[00:03:05] Emily: we shipped the billing rewrite two weeks early by cutting the scope with the client",
        "[00:07:40] Mike: are you planning to have children soon because the role travels a lot",
        "[00:12:10] Mike: next step is a technical interview with our lead on Thursday",
    ]
    let words = transcript.flatMap { l -> [String] in
        String(l.split(separator: ":", maxSplits: 3).last ?? "").lowercased()
            .split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
    }
    let runs3 = Set((0..<max(0, words.count - 2)).map { words[$0...($0 + 2)].joined(separator: " ") })
    func hasRun(_ s: String) -> String? {
        let w = s.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
        return (0..<max(0, w.count - 2)).map { w[$0...($0 + 2)].joined(separator: " ") }.first(where: runs3.contains)
    }
    func strings(_ v: Any) -> [String] {
        if let s = v as? String { return [s] }
        if let o = v as? [String: Any] { return o.flatMap { [$0.key] + strings($0.value) } }
        if let a = v as? [Any] { return a.flatMap(strings) }
        return []
    }
    func keysDeep(_ v: Any) -> Set<String> {
        if let o = v as? [String: Any] { return Set(o.keys).union(o.values.flatMap(keysDeep)) }
        if let a = v as? [Any] { return Set(a.flatMap(keysDeep)) }
        return []
    }

    // the runs file of a Recruiting call (its preset has a hard flag): a team-preset run, then a newer "For me only" run;
    // the result carries what must never leave (summary, went well, next time, a raised flag, a stray field)
    let longExplanation = String(repeating: "The candidate described ownership with a clear example and numbers. ", count: 9)
    let teamRun: [String: Any] = [
        "id": "6a1f0d4e-2b7c-4c11-9a52-0e8f3b1d7c21", "at": "2026-12-03T10:30:00Z", "preset": "recruiting",
        "preset_source": "team", "route": "claude", "model": "m",
        "result": [
            "criteria": [
                ["criterion": "goal", "level": 2, "code": "", "explanation": longExplanation,
                 "evidence": [["quote": "tell me about the last project where you had to lead a team through a hard deadline", "t": "00:00:20"],
                              ["quote": "", "t": "00:01:00"],
                              ["quote": "we shipped the billing rewrite two weeks early", "t": "00:03:05"],
                              ["quote": "a third quote", "t": "00:04:00"]],
                 "better": "", "speaker": "Mike"],
                ["criterion": "unlawful_questions", "level": 0, "code": "",
                 "explanation": "Asked about children.",
                 "evidence": [["quote": "are you planning to have children soon", "t": "00:07:40"]], "better": "Ask about travel only."],
                ["criterion": "agenda", "level": "not_observed", "code": "no_evidence", "explanation": "", "evidence": [], "better":
                    "Open with the plan for the hour and the next step so the candidate knows what to expect from it today please and then confirm the time"],
                ["criterion": "recap", "level": "na", "code": "", "explanation": "Not needed.", "evidence": [], "better": ""],
            ],
            "summary": "Mike ran a solid interview with Emily about the billing rewrite.",
            "went_well": ["goal"], "next_time": ["agenda"], "state": "scored", "score": 71,
        ],
    ]
    let meRun: [String: Any] = [
        "id": "0b9e2c55-7d41-4f0a-8c3e-6a2d9f1e4b70", "at": "2026-12-03T11:00:00Z", "preset": "sales",
        "preset_source": "person_choice", "route": "claude", "model": "m",
        "result": [
            "criteria": [["criterion": "pain_value", "level": 1, "code": "", "explanation": "Private reading of the call.",
                          "evidence": [["quote": "next step is a technical interview with our lead", "t": "00:12:10"]],
                          "better": "Say the date."]],
            "summary": "For me only.", "went_well": [], "next_time": [], "state": "thin_evidence", "score": NSNull(),
        ],
    ]
    func runs(_ list: [[String: Any]]) -> [CallAnalysisRuns.Stored] {
        CallAnalysisRuns.decode(CallSync.json(["version": 1, "runs": list])) ?? []
    }
    let both = runs([meRun, teamRun])
    expect(both.count == 2 && both.first?.forMeOnly == true && both.last?.shareable == true, "PB-15 A14: the fixture runs read")

    let since = Date(timeIntervalSince1970: 1_796_000_000)          // 2026-11-30
    let after = since.addingTimeInterval(3 * 86400), before = since.addingTimeInterval(-86400)
    func block(_ p: CallAnalysisTeamType.Policy) -> Block { Block(preset: "recruiting", source: "team", policy: p, evidenceSince: since, epoch: 2) }
    func part(_ b: Block?, runs r: [CallAnalysisRuns.Stored] = both, isPrivate: Bool = false, apiAllowed: Bool = true,
              start: Date? = after, notice: Bool = true) -> [String: Any]? {
        Sync.part(runs: r, block: b, isPrivate: isPrivate, apiAllowed: apiAllowed, start: start, noticeConfirmed: notice, rules: rules)
    }

    // off, no block (an older server, a personal space): no part at all
    expect(part(block(.off)) == nil, "PB-15 A14: policy off sends no analysis part")
    expect(part(nil) == nil, "PB-15 A14: no analysis block sends no analysis part")

    // scores: keys, enums, codes, ids and times only
    guard let scores = part(block(.scores)) else { expect(false, "PB-15 A14: a scores body"); return }
    let scoresData = CallSync.json(scores)
    expect(Set(scores.keys) == ["run_id", "preset", "preset_source", "run_at", "state", "score", "criteria"],
           "PB-15 A14: the scores body's fields \(scores.keys.sorted())")
    expect(scores["run_id"] as? String == "6a1f0d4e-2b7c-4c11-9a52-0e8f3b1d7c21" && scores["preset"] as? String == "recruiting"
           && scores["preset_source"] as? String == "team" && scores["run_at"] as? String == "2026-12-03T10:30:00Z"
           && scores["state"] as? String == "scored" && scores["score"] as? Int == 71,
           "PB-15 A14: the latest team-preset run, never the newer For me only run")
    let crit = (scores["criteria"] as? [[String: Any]]) ?? []
    expect(crit.map { $0["criterion"] as? String ?? "" } == ["goal", "agenda", "recap"], "PB-15 A14: a hard flag is never in the part \(crit)")
    expect(crit.allSatisfy { Set($0.keys) == ["criterion", "level", "t", "code"] }, "PB-15 A14: scores criteria carry key, level, times, code only")
    expect((crit.first?["t"] as? [String]) == ["00:00:20", "00:03:05"], "PB-15 A14: the evidence times, at most 2, no empty quote")
    expect(crit.count == 3 && crit.first?["level"] as? Int == 2 && crit[1]["level"] as? String == "not_observed" && crit[1]["code"] as? String == "no_evidence"
           && crit[2]["level"] as? String == "na", "PB-15 A14: levels and codes as stored")
    let allowedScores: Set<String> = ["run_id", "preset", "preset_source", "run_at", "state", "score", "criteria", "criterion", "level", "t", "code",
                                      "6a1f0d4e-2b7c-4c11-9a52-0e8f3b1d7c21", "recruiting", "team", "2026-12-03T10:30:00Z", "scored",
                                      "goal", "agenda", "recap", "not_observed", "no_evidence", "na", "", "00:00:20", "00:03:05"]
    expect(strings(scores).allSatisfy(allowedScores.contains), "PB-15 A14: every string at scores is a key, enum, code, id or time \(Set(strings(scores)).subtracting(allowedScores))")
    let never: Set<String> = ["explanation", "evidence", "better", "quote", "summary", "went_well", "next_time", "speaker", "name", "unlawful_questions"]
    expect(keysDeep(scores).isDisjoint(with: never) && !strings(scores).contains("unlawful_questions"), "PB-15 A14: no text field at scores")
    expect(hasRun(String(data: scoresData, encoding: .utf8) ?? "") == nil, "PB-15 A14: no 3-word run of the call at scores")

    // evidence, qualifying: the scores body plus the three capped text fields, nothing else
    guard let ev = part(block(.evidence)) else { expect(false, "PB-15 A14: an evidence body"); return }
    var evNoText = ev
    evNoText["criteria"] = ((ev["criteria"] as? [[String: Any]]) ?? []).map { $0.filter { !["explanation", "evidence", "better"].contains($0.key) } }
    expect(CallSync.json(evNoText) == scoresData, "PB-15 A14: the evidence body is the scores body plus the text fields")
    let ec = (ev["criteria"] as? [[String: Any]]) ?? []
    expect(ec.allSatisfy { Set($0.keys) == ["criterion", "level", "t", "code", "explanation", "evidence", "better"] },
           "PB-15 A14: evidence criteria add only explanation, evidence and better")
    let exp = ec.first?["explanation"] as? String ?? ""
    expect(exp.unicodeScalars.count <= 400 && exp.split(whereSeparator: { ".!?".contains($0) }).count <= 3 && !exp.isEmpty,
           "PB-15 A14: the explanation is capped (3 sentences, 400 characters) \(exp.count)")
    let quotes = (ec.first?["evidence"] as? [[String: Any]]) ?? []
    expect(quotes.count == 2 && quotes.allSatisfy { Set($0.keys) == ["quote", "t"] && !(($0["quote"] as? String) ?? "").isEmpty
                                                    && (($0["quote"] as? String) ?? "").split(whereSeparator: \.isWhitespace).count <= 20 },
           "PB-15 A14: at most 2 quotes of at most 20 words, none empty \(quotes)")
    let better = ec.count > 1 ? ec[1]["better"] as? String ?? "" : ""
    expect(better.split(whereSeparator: \.isWhitespace).count == 25, "PB-15 A14: better is capped to 25 words (\(better))")
    expect(keysDeep(ev).isDisjoint(with: ["summary", "went_well", "next_time", "speaker", "name"])
           && !strings(ev).contains("unlawful_questions") && !strings(ev).contains { $0.contains("children") }
           && !strings(ev).contains { $0.contains("Private reading") || $0.contains("technical interview") },
           "PB-15 A14: no summary, highlight, name, hard flag or For me only text at evidence")

    // every non-qualifying case of 6.1 falls back to the scores body, byte for byte
    let fallbacks: [(String, [String: Any]?)] = [
        ("a call before evidence_since", part(block(.evidence), start: before)),
        ("a call at the same second as evidence_since", part(block(.evidence), start: since.addingTimeInterval(0.4))),
        ("an unknown start", part(block(.evidence), start: nil)),
        ("notice not confirmed", part(block(.evidence), notice: false)),
        ("apiAllowed = false", part(block(.evidence), apiAllowed: false)),
    ]
    for (what, b) in fallbacks {
        expect(b.map(CallSync.json) == scoresData, "PB-15 A14: \(what) sends the scores body")
    }
    // the notice-confirmed state on this Mac: per person, organization and exact evidence_since
    let org = "11111111-2222-3333-4444-555555555555"
    expect(!CallAnalysisNotice.confirmed(nil, userID: "u1", orgID: org, since: since), "PB-15 A14: no notice file: not confirmed")
    let file = CallAnalysisNotice.confirming(nil, userID: "u1", orgID: org, since: since)
    expect(CallAnalysisNotice.confirmed(file, userID: "u1", orgID: org, since: since), "PB-15 A14: confirmed for this evidence_since")
    expect(CallAnalysisNotice.confirmed(file, userID: "U1", orgID: org.uppercased(), since: since), "PB-15 A14: ids ignore case")
    expect(!CallAnalysisNotice.confirmed(file, userID: "u1", orgID: org, since: since.addingTimeInterval(3600)),
           "PB-15 A14: a new evidence_since needs a new confirmation")
    expect(!CallAnalysisNotice.confirmed(file, userID: "u2", orgID: org, since: since), "PB-15 A14: another person's confirmation does not count")
    expect(!CallAnalysisNotice.confirmed(file, userID: "u1", orgID: "99999999-2222-3333-4444-555555555555", since: since),
           "PB-15 A14: another organization's confirmation does not count")
    expect(!CallAnalysisNotice.confirmed(file, userID: "u1", orgID: org, since: nil), "PB-15 A14: no evidence_since: never confirmed")
    let two = CallAnalysisNotice.confirming(file, userID: "u1", orgID: "99999999-2222-3333-4444-555555555555", since: since)
    expect(CallAnalysisNotice.confirmed(two, userID: "u1", orgID: org, since: since), "PB-15 A14: a second organization keeps the first")
    expect(!CallAnalysisNotice.confirmed(CallAnalysisNotice.confirming(file, userID: "u2", orgID: org, since: since), userID: "u1", orgID: org, since: since),
           "PB-15 A14: another person's confirmation replaces the file, never adds to it")
    expect(!CallAnalysisNotice.confirmed(Data("not json".utf8), userID: "u1", orgID: org, since: since), "PB-15 A14: an unreadable file: not confirmed")

    // the stored state decides the body: a confirmation of an older evidence_since or of another person sends scores
    let older = CallAnalysisNotice.confirming(nil, userID: "u1", orgID: org, since: since.addingTimeInterval(-7 * 86400))
    for (what, data, uid) in [("an older evidence_since", older, "u1"), ("another person", file, "u2"), ("this person", file, "u1")] {
        let ok = CallAnalysisNotice.confirmed(data, userID: uid, orgID: org, since: since)
        let b = part(block(.evidence), notice: ok).map(CallSync.json)
        expect(uid == "u1" && what == "this person" ? b == CallSync.json(ev) : b == scoresData,
               "PB-15 A14: the stored confirmation of \(what) gives the \(what == "this person" ? "evidence" : "scores") body")
    }
    // the server's evidence_since has microseconds: confirmed once, it stays confirmed through the block and its cache
    if let sb = CallAnalysisTeamType.block(["policy": "evidence", "evidence_since": "2026-11-30T08:53:20.123456+00:00", "epoch": 3]),
       let s1 = sb.evidenceSince {
        let conf = CallAnalysisNotice.confirming(nil, userID: "u1", orgID: org, since: s1)
        let again = CallAnalysisTeamType.block(sb.json)?.evidenceSince
        expect(CallAnalysisNotice.confirmed(conf, userID: "u1", orgID: org, since: again), "PB-15 A14: a fractional evidence_since stays confirmed after the cache")
        expect(CallAnalysisNotice.confirmed(conf, userID: "u1", orgID: org,
                                            since: CallAnalysisTeamType.block(["policy": "evidence", "evidence_since": "2026-11-30T08:53:20.123+00:00"])?.evidenceSince),
               "PB-15 A14: the same moment in another form is the same confirmation")
        expect(!CallAnalysisNotice.confirmed(conf, userID: "u1", orgID: org,
                                             since: CallAnalysisTeamType.block(["policy": "evidence", "evidence_since": "2026-11-30T08:53:21.123456+00:00"])?.evidenceSince),
               "PB-15 A14: another evidence_since is not confirmed")
    } else {
        expect(false, "PB-15 A14: a server-shaped evidence_since reads")
    }

    // a Sales call with the longest method (4 preset criteria and 8 of GPCTBA: the server's 12) and a Regular call
    let salesKeys = (rules.preset("sales")?.criteria.map(\.key) ?? [])
        + ["goals", "plans", "challenges", "timeline", "budget", "authority", "negative_consequences", "positive_implications"]
    func run(_ preset: String, _ keys: [String]) -> [String: Any] {
        ["id": "3c2d1e0f-1111-4a2b-9c3d-4e5f6a7b8c9d", "at": "2026-12-04T09:00:00Z", "preset": preset, "preset_source": "project",
         "route": "claude", "model": "m",
         "result": ["criteria": keys.map { ["criterion": $0, "level": 1, "code": "", "explanation": "Covered in the call.",
                                           "evidence": [["quote": "if security signs off", "t": "00:04:12"]], "better": "Ask for the date."] },
                    "summary": "s", "went_well": [], "next_time": [], "state": "scored", "score": 50]]
    }
    let salesBody = part(block(.evidence), runs: runs([run("sales", salesKeys)]))
    expect(salesKeys.count == 12 && (salesBody?["criteria"] as? [[String: Any]])?.count == 12, "PB-15 A14: a Sales run with 12 criteria is sent whole")
    expect(part(block(.scores), runs: runs([run("sales", salesKeys + ["extra"])])) == nil, "PB-15 A14: more than the server's 12 criteria sends nothing")
    let odd = part(block(.scores), runs: runs([run("regular", ["goal", "Not a key", "goal", "agenda"])]))
    expect((odd?["criteria"] as? [[String: Any]])?.map { $0["criterion"] as? String ?? "" } == ["goal", "agenda"],
           "PB-15 A14: a key the server would refuse and a repeated key are dropped")

    // every part the sync PUTs, at off, scores and evidence: the other parts are byte-identical, analysis is last
    let sales: [String: Any] = ["method": "bant", "plan": ["budget"],
                                "criteria": [["criterion": "budget", "state": "known", "what": "Budget", "quote": "if security signs off", "t": "00:04:12"]]]
    var base: [(String, Data)] = []
    if let s = CallSync.summaryBody(notes: "Mike and Emily agreed on the pilot.") { base.append(("summary", CallSync.json(s))) }
    base.append(("decisions", CallSync.json([["text": "Start the pilot in January"]])))
    if let s = CallSync.sheetBody(CallSync.json(["goal": "Agree the pilot"])) { base.append(("sheet", CallSync.json(s))) }
    if let s = CallSync.salesBody(CallSync.json(sales), isPrivate: false) { base.append(("sales", CallSync.json(s))) }
    final class Box: @unchecked Sendable { var bodies: [(String, Data)] = [] }
    func capture(_ parts: [(String, Data)]) -> [(String, Data)] {
        let changed = CallSync.changed(parts, state: CallSync.State())
        let bodies = Dictionary(changed.map { ($0.0, $0.1) }, uniquingKeysWith: { a, _ in a })
        let sem = DispatchSemaphore(value: 0), box = Box()
        Task.detached {
            _ = await CallSync.sendInOrder(changed.map { $0.0 }, allowed: { true }) { n in box.bodies.append((n, bodies[n] ?? Data())); return true }
            sem.signal()
        }
        sem.wait()
        return box.bodies
    }
    let without = capture(base)
    for p in [CallAnalysisTeamType.Policy.off, .scores, .evidence] {
        let got = capture(Sync.appending(part(block(p)), to: base))
        let rest = got.filter { $0.0 != "analysis" }
        expect(rest.map(\.0) == without.map(\.0) && zip(rest, without).allSatisfy { $0.1 == $1.1 },
               "PB-15 A14: every other part is byte-identical with the analysis at \(p)")
        expect(p == .off ? !got.contains { $0.0 == "analysis" } : got.last?.0 == "analysis", "PB-15 A14: the analysis part at \(p)")
        if p == .scores, let a = got.last?.1 { expect(a == scoresData, "PB-15 A14: the captured scores body") }
        for (n, b) in got where n == "sales" {
            expect(!(String(data: b, encoding: .utf8) ?? "").contains("quote"), "PB-15 A14: no quote in the sales body at \(p)")
        }
    }

    // a private call and a call with only "For me only" runs send no part at any level (6.3, 7.3; the server says 409 analysis_off)
    for p in [CallAnalysisTeamType.Policy.scores, .evidence] {
        expect(part(block(p), isPrivate: true) == nil, "PB-15 A14: a private call sends no analysis part at \(p)")
        expect(part(block(p), runs: runs([meRun])) == nil, "PB-15 A14: only For me only runs: no analysis part at \(p)")
        expect(part(block(p), runs: []) == nil, "PB-15 A14: no runs: no analysis part at \(p)")
    }

    // fails closed on what the server's strict schema would refuse: an unknown preset, a run id that is not a UUID, a
    // state outside the four, a scored run without a score
    func broken(_ change: (inout [String: Any]) -> Void) -> [String: Any]? {
        var r = teamRun; change(&r); return part(block(.scores), runs: runs([r]))
    }
    expect(broken { $0["preset"] = "coaching" } == nil, "PB-15 A14: an unknown preset sends nothing")
    expect(broken { $0["id"] = "run-1" } == nil, "PB-15 A14: a run id that is not a UUID sends nothing")
    expect(broken { r in var x = r["result"] as! [String: Any]; x["state"] = "failed"; r["result"] = x } == nil, "PB-15 A14: an unknown state sends nothing")
    expect(broken { r in var x = r["result"] as! [String: Any]; x["score"] = NSNull(); r["result"] = x } == nil, "PB-15 A14: scored without a score sends nothing")
    let thin = broken { r in var x = r["result"] as! [String: Any]; x["state"] = "thin_evidence"; x["score"] = 40; r["result"] = x }
    expect(thin?["score"] is NSNull, "PB-15 A14: only a scored run sends a score")

    // what is sent: the body with the server's rev as base_rev; the hash is of the body without it
    let wire0 = (try? JSONSerialization.jsonObject(with: Sync.wire(scores, baseRev: nil))) as? [String: Any] ?? [:]
    let wire7 = (try? JSONSerialization.jsonObject(with: Sync.wire(scores, baseRev: 7))) as? [String: Any] ?? [:]
    expect(wire0["base_rev"] as? Int == 0 && wire7["base_rev"] as? Int == 7, "PB-15 A14: base_rev is the last rev the server answered")
    var w = wire7; w["base_rev"] = nil
    expect(CallSync.json(w) == scoresData, "PB-15 A14: the sent body is the hashed body plus base_rev")
    expect(Sync.answeredRev(Data(#"{"rev": 8}"#.utf8)) == 8 && Sync.answeredRev(Data("{}".utf8)) == nil, "PB-15 A14: the answered rev")
    var st = CallSync.State(); st.analysisRev = 8
    let tmp = NSTemporaryDirectory() + "pb15-a14-\(UUID().uuidString).sync.json"
    defer { try? FileManager.default.removeItem(atPath: tmp) }
    expect(st.save(tmp) && CallSync.State.load(tmp)?.analysisRev == 8, "PB-15 A14: the rev survives a save and load")
    expect(CallSync.afterDelete(st, status: 204).0.analysisRev == nil, "PB-15 A14: Delete from server forgets the rev")

    // the change hash: a changed level sends again, the same level does not
    var hs = CallSync.State()
    hs.hashes["analysis"] = CallSync.hash(scoresData)
    expect(CallSync.changed([("analysis", scoresData)], state: hs).isEmpty, "PB-15 A14: an unchanged scores body is not sent again")
    expect(CallSync.changed([("analysis", CallSync.json(ev))], state: hs).count == 1, "PB-15 A14: raising to evidence sends again")

    // every other part is the same with and without the analysis: the part is only appended, last
    let others: [(String, Data)] = [("summary", CallSync.json(["body_md": "Notes", "model": "claude-sonnet"])),
                                    ("sales", CallSync.json(["criteria": []]))]
    let with = Sync.appending(scores, to: others)
    expect(with.count == 3 && with.last?.0 == "analysis" && Array(with.prefix(2)).map { $0.0 } == others.map { $0.0 }
           && zip(with.prefix(2), others).allSatisfy { $0.1 == $1.1 }, "PB-15 A14: the other parts are untouched, analysis goes last")
    expect(Sync.appending(nil, to: others).map { $0.0 } == others.map { $0.0 }, "PB-15 A14: no body, no analysis part")
}

/// PB-15 A14 (9): a server without the `analysis` part (404 or 405) skips it and the rest syncs, like PB-113's sales.
func callAnalysisOldServerPB15() {
    expect(CallSync.partMissing("analysis", status: 404) && CallSync.partMissing("analysis", status: 405),
           "PB-15 A14: 404 and 405 on the analysis part mean an older server")
    expect(!CallSync.partMissing("analysis", status: 409) && !CallSync.partMissing("analysis", status: 500)
           && !CallSync.partMissing("summary", status: 404), "PB-15 A14: only 404 and 405, only the parts a server may lack")
    // the sync's own send order: the analysis part answers 404, the sync goes on and ends as sent, its hash not kept
    final class Box: @unchecked Sendable { var sent: [String] = []; var hashes: [String: String] = [:] }
    let parts: [(String, Data)] = CallAnalysisSync.appending(["state": "scored"], to: [("summary", Data("a".utf8)), ("sales", Data("b".utf8))])
    let box = Box(), sem = DispatchSemaphore(value: 0)
    Task.detached {
        let sent = await CallSync.sendInOrder(parts.map { $0.0 }, allowed: { true }) { name in
            let status = name == "analysis" ? 404 : 200
            if CallSync.partMissing(name, status: status) { return true }
            box.hashes[name] = "h"; return true
        }
        box.sent = sent
        sem.signal()
    }
    sem.wait()
    expect(box.sent == ["summary", "sales", "analysis"] && box.hashes.keys.sorted() == ["sales", "summary"],
           "PB-15 A14: an older server skips the analysis part, the rest is synced \(box.sent)")
}
