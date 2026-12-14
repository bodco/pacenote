import Foundation
import LiveTipsCore

/// PB-162 T7: the request and result JSON of one ask round-trip through the Swift types on the shared fixtures
/// (Fixtures/pb162_ask_fixtures.json, the same file spikes/m0/tests/test_apps_ask_pb162.py reads), and the order of
/// `ask` equals `prep`. Parsed objects are compared, never bytes (0.0 and "/" may be written differently).
func aiRoutesPB162() {
    typealias A = AppsAsk
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    guard let raw = try? Data(contentsOf: repo.appendingPathComponent("Fixtures/pb162_ask_fixtures.json")),
          let fix = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any] else {
        expect(false, "PB-162 T7: the ask fixtures read"); return
    }
    func roundTrip<T: Codable>(_ type: T.Type, _ obj: Any, _ what: String) -> T? {
        guard let data = try? JSONSerialization.data(withJSONObject: obj),
              let v = try? JSONDecoder().decode(T.self, from: data),
              let back = try? JSONEncoder().encode(v),
              let again = try? JSONSerialization.jsonObject(with: back) else {
            expect(false, "PB-162 T7: \(what) decodes and encodes"); return nil
        }
        expect(NSDictionary(dictionary: obj as? [String: Any] ?? [:]).isEqual(to: again as? [String: Any] ?? ["": 0]),
               "PB-162 T7: \(what) round-trips unchanged (null fields kept)")
        return v
    }
    _ = roundTrip(A.Envelope.self, fix["envelope"] ?? [:], "the envelope")
    let requests = fix["requests"] as? [[String: Any]] ?? []
    expect(requests.count == 3, "PB-162 T7: three requests")
    for (i, r) in requests.enumerated() {
        let v = roundTrip(A.Request.self, r, "request \(i)")
        expect(v?.valid == true, "PB-162 T7: request \(i) is valid")
    }
    // a request without fallback and routes: free_only and null
    var bare = requests.first ?? [:]
    bare.removeValue(forKey: "fallback"); bare.removeValue(forKey: "routes")
    if let d = try? JSONSerialization.data(withJSONObject: bare), let v = try? JSONDecoder().decode(A.Request.self, from: d),
       let back = try? JSONEncoder().encode(v), let o = (try? JSONSerialization.jsonObject(with: back)) as? [String: Any] {
        expect(v.fallback.mode == "free_only" && o["routes"] is NSNull, "PB-162 T7: fallback defaults to free_only, routes to null")
    } else { expect(false, "PB-162 T7: a bare request decodes") }
    // the invalid requests of the fixture: refused by the types, the checks or the field list
    let fields: Set<String> = ["token_id", "executor_id", "client_request_id", "issued_at", "reply_key", "job", "messages",
                               "max_output_tokens", "fallback", "routes", "proof"]
    for case_ in fix["invalid_requests"] as? [[String: Any]] ?? [] {
        var r = requests.first ?? [:]
        for (k, v) in case_["change"] as? [String: Any] ?? [:] { r[k] = v }
        if let drop = case_["drop"] as? String { r.removeValue(forKey: drop) }
        let decoded = (try? JSONSerialization.data(withJSONObject: r)).flatMap { try? JSONDecoder().decode(A.Request.self, from: $0) }
        let ok = decoded?.valid == true && Set(r.keys).isSubset(of: fields)
        expect(!ok, "PB-162 T7: invalid request refused (\(case_["why"] ?? ""))")
    }
    let results = fix["results"] as? [[String: Any]] ?? []
    expect(results.count == 3, "PB-162 T7: three results")
    for (i, r) in results.enumerated() {
        let v = roundTrip(A.Result.self, r, "result \(i)")
        expect(v?.attempts.allSatisfy { $0.valid } == true, "PB-162 T7: result \(i) attempts use known words")
        expect(v.map { ($0.status == "answered") == ($0.answer != nil) } == true,
               "PB-162 T7: result \(i) has an answer exactly when answered")
    }
    // an ask that did not answer: answer and route.used stay null on the way out
    if let r = results.last, let v = roundTrip(A.Result.self, r, "the unanswered result") {
        expect(v.answer == nil && v.route.used == nil && v.route.model == nil, "PB-162 T7: unanswered result keeps nulls")
    }
    // the order of an ask equals prep (and the fixture, which pytest checks against chain_order too)
    expect(!AIChain.jobs.contains(A.job), "PB-162 T7: ask is not a Settings job")
    for c in fix["order_cases"] as? [[String: Any]] ?? [] {
        let chain = (c["chain"] as? [String] ?? []).map { AIChain.Entry($0) }
        let connected = Set(c["connected"] as? [String] ?? [])
        let chosen = c["chosen"] as? String ?? "", auto = c["auto"] as? Bool ?? true
        let ask = AIChain.order(job: A.job, chosen: chosen, chain: chain, connected: connected, auto: auto)
        expect(ask == AIChain.order(job: "prep", chosen: chosen, chain: chain, connected: connected, auto: auto)
               && ask == c["expected"] as? [String], "PB-162 T7: order of ask equals prep (\(chosen))")
    }
}
